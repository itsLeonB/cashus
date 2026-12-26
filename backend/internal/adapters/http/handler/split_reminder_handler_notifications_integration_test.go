//go:build integration

package handler

import (
	"context"
	"encoding/json"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	natsqueue "github.com/itsLeonB/cashback/internal/adapters/core/service/queue"
	"github.com/itsLeonB/cashback/internal/core/logger"
	"github.com/itsLeonB/cashback/internal/core/service/webpush"
	"github.com/itsLeonB/cashback/internal/domain/dto"
	"github.com/itsLeonB/cashback/internal/domain/message"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/provider"
	"github.com/nats-io/nats.go/jetstream"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"gorm.io/gorm"
)

type reminderPush struct {
	sent []webpush.Subscription
	err  error
}

func (p *reminderPush) Send(sub webpush.Subscription) error {
	p.sent = append(p.sent, sub)
	return p.err
}

func testRejectedPushClaims(t *testing.T, db *gorm.DB, delivery service.PushNotificationService, push message.NotificationCreated, client *reminderPush) {
	t.Helper()
	db = db.WithContext(t.Context())
	// Reject pushed_at first on UPDATE, then at COMMIT in the disposable database.
	require.NoError(t, db.Exec("CREATE TABLE allowed_pushes(at_time timestamptz PRIMARY KEY)").Error)
	for _, constraint := range []string{
		"ALTER TABLE notifications ADD CONSTRAINT reject_push CHECK (pushed_at IS NULL) NOT VALID",
		"ALTER TABLE notifications ADD CONSTRAINT reject_push FOREIGN KEY (pushed_at) REFERENCES allowed_pushes(at_time) DEFERRABLE INITIALLY DEFERRED NOT VALID",
	} {
		require.NoError(t, db.Exec(constraint).Error)
		assert.Error(t, delivery.Deliver(t.Context(), push))
		assert.Empty(t, client.sent)
		require.NoError(t, db.Exec("ALTER TABLE notifications DROP CONSTRAINT reject_push").Error)
	}
	require.NoError(t, db.Exec("DROP TABLE allowed_pushes").Error)
}

func unreadAlerts(t *testing.T, router *gin.Engine, actor string) []dto.NotificationResponse {
	t.Helper()
	resp := reminderRequest(router, "GET", "/api/v1/notifications", "", actor)
	require.Equal(t, 200, resp.Code, resp.Body.String())
	var body struct{ Data []dto.NotificationResponse }
	require.NoError(t, json.Unmarshal(resp.Body.Bytes(), &body))
	return body.Data
}

func testReminderAlerts(t *testing.T, db *gorm.DB, path, actor, recipient string) {
	logger.Init("reminder-alert-test")
	const meal = `{"description":"Private details","mealDate":"2026-02-01T00:00:00Z"}`
	r := provider.ProvideRepositories(db, provider.ProvideTransactor(db))
	t.Run("commit failure publishes nothing", func(t *testing.T) {
		tasks := &reminderQueue{}
		router := reminderFinanceRouter(db, tasks)
		// Reject the inserted ID at COMMIT, after the insert succeeds.
		require.NoError(t, db.WithContext(t.Context()).Exec("CREATE TABLE allowed_reminders(id uuid PRIMARY KEY)").Error)
		require.NoError(t, db.WithContext(t.Context()).Exec("ALTER TABLE split_reminders ADD CONSTRAINT commit_blocker FOREIGN KEY (id) REFERENCES allowed_reminders(id) DEFERRABLE INITIALLY DEFERRED NOT VALID").Error)
		resp := reminderRequest(router, "POST", path, meal, actor)
		require.NoError(t, db.WithContext(t.Context()).Exec("DROP TABLE allowed_reminders CASCADE").Error)
		assert.Equal(t, 500, resp.Code, resp.Body.String())
		assert.Empty(t, tasks.messages)
		assert.Empty(t, unreadAlerts(t, router, recipient))
		assert.NotContains(t, reminderRequest(router, "GET", path, "", recipient).Body.String(), "Private details")
	})
	t.Run("failed publication leaves committed meal and alert", func(t *testing.T) {
		attempted := make(chan struct{})
		q := natsqueue.NewPerCallNATSTaskQueue(func(context.Context) (jetstream.JetStream, func(), error) {
			close(attempted)
			return nil, nil, errors.New("offline")
		})
		router := reminderFinanceRouter(db, q)
		resp := reminderRequest(router, "POST", path, meal, actor)
		require.Equal(t, 201, resp.Code, resp.Body.String())
		select {
		case <-attempted:
		case <-time.After(5 * time.Second):
			t.Fatal("no publication attempt")
		}
		var sent struct{ Data dto.SplitReminderResponse }
		require.NoError(t, json.Unmarshal(resp.Body.Bytes(), &sent))
		item := "/api/v1/split-reminders/" + sent.Data.ID.String()
		assert.Equal(t, 200, reminderRequest(router, "GET", item, "", recipient).Code)
		alerts := unreadAlerts(t, router, recipient)
		require.Len(t, alerts, 1)
		assert.Equal(t, sent.Data.ID, alerts[0].EntityID)
		require.Equal(t, 204, reminderRequest(router, "PATCH", "/api/v1/notifications/"+alerts[0].ID.String(), "", recipient).Code)
		require.Equal(t, 204, reminderRequest(router, "DELETE", item, "", actor).Code)
	})
	for _, mode := range []string{"unsubscribed", "enabled", "disabled", "failed"} {
		t.Run(mode, func(t *testing.T) {
			if mode != "unsubscribed" {
				require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO push_subscriptions(profile_id, endpoint, keys) VALUES (?, 'https://example.test/push', '{}')`, recipient).Error)
				t.Cleanup(func() {
					assert.NoError(t, db.WithContext(context.WithoutCancel(t.Context())).Exec("DELETE FROM push_subscriptions WHERE profile_id=?", recipient).Error)
				})
			}
			tasks := &reminderQueue{}
			router := reminderFinanceRouter(db, tasks)
			resp := reminderRequest(router, "POST", path, meal, actor)
			require.Equal(t, 201, resp.Code, resp.Body.String())
			require.Len(t, tasks.messages, 1)
			event := tasks.messages[0].(message.SplitReminderCreated)
			item := "/api/v1/split-reminders/" + event.ID.String()
			alerts := service.NewNotificationService(r.Notification, nil, nil, nil, nil, tasks)
			if mode == "unsubscribed" {
				// Simulate an event queued by the old API before alert creation.
				require.NoError(t, db.WithContext(t.Context()).Exec("DELETE FROM notifications WHERE entity_id=?", event.ID).Error)
				require.NoError(t, alerts.HandleSplitReminderCreated(t.Context(), event))
				require.Len(t, unreadAlerts(t, router, recipient), 1)
			}
			var wg sync.WaitGroup
			for range 4 {
				wg.Go(func() { assert.NoError(t, alerts.HandleSplitReminderCreated(t.Context(), event)) })
			}
			wg.Wait()
			require.Greater(t, len(tasks.messages), 1)
			queued := len(tasks.messages)
			push := tasks.messages[1].(message.NotificationCreated)
			client := &reminderPush{}
			var sender webpush.Client = client
			if mode == "disabled" {
				sender = nil
			}
			if mode == "failed" {
				client.err = errors.New("push unavailable")
			}
			delivery := service.NewPushNotificationService(r.PushSubscription, r.Notification, r.Transactor, sender)
			if mode == "enabled" {
				testRejectedPushClaims(t, db, delivery, push, client)
			}
			for _, job := range tasks.messages[1:] {
				require.Equal(t, push, job)
				wg.Go(func() { assert.NoError(t, delivery.Deliver(t.Context(), push)) })
			}
			wg.Wait()
			require.NoError(t, delivery.Deliver(t.Context(), push))
			if mode == "enabled" || mode == "failed" {
				require.Len(t, client.sent, 1)
				assert.JSONEq(t, `{"title":"New split reminder","data":{"notification_id":"`+push.ID.String()+`","reminder_id":"`+event.ID.String()+`"}}`, string(client.sent[0].Payload))
			} else {
				assert.Empty(t, client.sent)
			}
			assert.Empty(t, unreadAlerts(t, router, actor))
			list := unreadAlerts(t, router, recipient)
			require.Len(t, list, 1)
			alert := list[0]
			assert.Equal(t, push.ID, alert.ID)
			assert.Equal(t, event.ID, alert.EntityID)
			assert.Equal(t, "split-reminder", alert.EntityType)
			assert.Equal(t, "split-reminder-created", alert.Type)
			assert.Equal(t, "New split reminder", alert.Title)
			assert.JSONEq(t, "{}", string(alert.Metadata))
			assert.Equal(t, 204, reminderRequest(router, "PATCH", "/api/v1/notifications/"+alert.ID.String(), "", recipient).Code)
			require.NoError(t, alerts.HandleSplitReminderCreated(t.Context(), event))
			assert.Empty(t, unreadAlerts(t, router, recipient))
			assert.Equal(t, 200, reminderRequest(router, "GET", item, "", recipient).Code)
			deleter := actor
			if mode == "enabled" {
				deleter = recipient
			}
			require.Equal(t, 204, reminderRequest(router, "DELETE", item, "", deleter).Code)
			stale := reminderRequest(router, "GET", item, "", recipient)
			assert.Equal(t, 404, stale.Code)
			assert.NotContains(t, stale.Body.String(), "Private details")
			assert.Len(t, tasks.messages, queued)
		})
	}
}
