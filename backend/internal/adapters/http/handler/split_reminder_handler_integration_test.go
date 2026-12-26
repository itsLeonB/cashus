//go:build integration

package handler

import (
	"context"
	"encoding/json"
	"os"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	"github.com/itsLeonB/cashback/internal/adapters/job/migrate"
	"github.com/itsLeonB/cashback/internal/core/service/queue"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/domain/service/monetization"
	"github.com/itsLeonB/cashback/internal/provider"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"gorm.io/driver/postgres"
	"gorm.io/gorm"
)

type reminderQueue struct {
	queue.TaskQueue
	mu       sync.Mutex
	messages []queue.TaskMessage
}

func (q *reminderQueue) AsyncEnqueue(_ context.Context, msg queue.TaskMessage) {
	q.mu.Lock()
	defer q.mu.Unlock()
	q.messages = append(q.messages, msg)
}

func reminderFinanceRouter(db *gorm.DB, tasks queue.TaskQueue) *gin.Engine {
	r := provider.ProvideRepositories(db, provider.ProvideTransactor(db))
	subs := monetization.NewSubscriptionService(r.Transactor, r.Subscription, r.PlanVersion, nil)
	limits := service.NewSubscriptionLimitService(subs, r.ExpenseBill)
	balances := service.NewFriendshipBalanceService(r.DebtTransaction, r.Friendship, r.FriendshipBalance)
	profiles := service.NewProfileService(r.Transactor, r.Profile, r.User, r.Friendship, r.FriendshipRequest,
		r.DebtTransaction, r.ProfileTransferMethod, r.GroupExpense, r.ExpenseItem, r.OtherFee, r.Notification,
		r.PushSubscription, subs, limits, balances)
	friends := service.NewFriendshipService(r.Transactor, r.Friendship, profiles)
	expenses := service.NewGroupExpenseService(friends, r.GroupExpense, r.Transactor, nil, r.OtherFee, r.ExpenseBill, nil, nil, nil, nil, profiles)
	debts := service.NewDebtService(r.DebtTransaction, nil, friends, profiles, expenses, nil, r.Transactor, balances)
	alerts := service.NewNotificationService(r.Notification, debts, nil, friends, expenses, tasks)
	return reminderRouter(&SplitReminderHandler{Repository: service.NewSplitReminderService(r.SplitReminder, tasks)},
		NewNotificationHandler(alerts).Routes(), newGroupExpenseHandler(expenses).Routes(), NewDebtHandler(debts).Routes(), NewFriendshipHandler(friends, nil, balances).Routes(), NewProfileHandler(profiles).Routes())
}

func reminderFinancialState(t *testing.T, router *gin.Engine, actor string) map[string]string {
	t.Helper()
	state := map[string]string{}
	for _, resource := range []string{"group-expenses", "debts", "friendships"} {
		resp := reminderRequest(router, "GET", "/api/v1/"+resource, "", actor)
		require.Equal(t, 200, resp.Code, resp.Body.String())
		var envelope struct {
			Data json.RawMessage `json:"data"`
		}
		require.NoError(t, json.Unmarshal(resp.Body.Bytes(), &envelope))
		state[resource] = string(envelope.Data)
	}
	return state
}

func newFinanceTestDB(t *testing.T) *gorm.DB {
	t.Helper()
	dsn := os.Getenv("SPLIT_REMINDER_TEST_DSN")
	if dsn == "" {
		t.Skip("set SPLIT_REMINDER_TEST_DSN to run real Postgres HTTP tests")
	}
	db, err := gorm.Open(postgres.Open(dsn), &gorm.Config{})
	require.NoError(t, err)
	schema := "sr_" + strings.ReplaceAll(uuid.NewString(), "-", "")
	sqlDB, err := db.DB()
	require.NoError(t, err)
	t.Cleanup(func() { assert.NoError(t, sqlDB.Close()) })
	require.NoError(t, db.WithContext(t.Context()).Exec("CREATE SCHEMA "+schema).Error)
	schemaDB := db
	t.Cleanup(func() {
		ctx, cancel := context.WithTimeout(context.WithoutCancel(t.Context()), 5*time.Second)
		defer cancel()
		assert.NoError(t, schemaDB.WithContext(ctx).Exec("DROP SCHEMA "+schema+" CASCADE").Error)
	})
	db, err = gorm.Open(postgres.Open(dsn+" search_path="+schema), &gorm.Config{})
	require.NoError(t, err)
	scopedSQLDB, err := db.DB()
	require.NoError(t, err)
	t.Cleanup(func() { assert.NoError(t, scopedSQLDB.Close()) })
	migrations, err := migrate.Setup(scopedSQLDB, 5*time.Second)
	require.NoError(t, err)
	_, _, err = migrations.Run(t.Context())
	require.NoError(t, err)
	return db
}

func TestSplitRemindersHTTPPostgres(t *testing.T) {
	db := newFinanceTestDB(t)
	t.Run("concurrent linking", func(t *testing.T) { testReminderConcurrentLinking(t, db) })
	t.Run("slug linking", func(t *testing.T) { testReminderSlugLinking(t, db) })
	const actor = "11111111-1111-4111-8111-111111111111"
	const recipient = "22222222-2222-4222-8222-222222222222"
	const anonProfile = "33333333-3333-4333-8333-333333333333"
	outsider, friendship := uuid.NewString(), uuid.NewString()
	require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO users(id, email, password) VALUES (?, 'a@example.org', 'test'), (?, 'b@example.org', 'test')`, actor, recipient).Error)
	require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO user_profiles(id, user_id, name) VALUES (?, ?, 'A'), (?, ?, 'B'), (?, NULL, 'Guest')`, actor, actor, recipient, recipient, anonProfile).Error)
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,?,?,'REAL')", friendship, actor, recipient).Error)
	require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO group_expenses(creator_profile_id, description, status, total_amount)
		VALUES (?, 'Breakfast', 'DRAFT', 12), (?, 'Lunch', 'CONFIRMED', 30)`, actor, actor).Error)
	require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO debt_transactions(lender_profile_id, borrower_profile_id, amount, transfer_method_id, transaction_date)
		SELECT ?, ?, 15, id, '2026-01-01' FROM transfer_methods WHERE name = 'cash'`, actor, recipient).Error)
	require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO friendship_balances(friendship_id, currency, net_balance) VALUES (?, 'IDR', 15)`, friendship).Error)
	tasks := &reminderQueue{}
	router := reminderFinanceRouter(db, tasks)
	path := "/api/v1/friendships/" + friendship + "/split-reminders"
	t.Run("anonymous meals persist privately until permanently removed", func(t *testing.T) {
		privateFriendship := uuid.NewString()
		require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,?,?,'ANON')", privateFriendship, actor, anonProfile).Error)
		privatePath := "/api/v1/friendships/" + privateFriendship + "/split-reminders"
		before := reminderFinancialState(t, router, actor)
		const body = `{"description":"  Private\u2003meal  ","mealDate":"2026-01-01T02:00:00+02:00"}`
		created := reminderRequest(router, "POST", privatePath, body, actor)
		require.Equal(t, 201, created.Code, created.Body.String())
		var sent struct {
			Data map[string]any `json:"data"`
		}
		require.NoError(t, json.Unmarshal(created.Body.Bytes(), &sent))
		assert.Equal(t, actor, sent.Data["senderProfileId"])
		assert.Equal(t, anonProfile, sent.Data["recipientProfileId"])
		assert.Equal(t, "Private meal", sent.Data["description"])
		assert.Equal(t, "2026-01-01T00:00:00Z", sent.Data["mealDate"])
		id := sent.Data["id"].(string)
		itemPath := "/api/v1/split-reminders/" + id
		assert.Equal(t, before, reminderFinancialState(t, router, actor))
		reloaded := reminderFinanceRouter(db, tasks)
		assert.Equal(t, 200, reminderRequest(reloaded, "GET", itemPath, "", actor).Code)
		assert.Contains(t, reminderRequest(reloaded, "GET", privatePath, "", actor).Body.String(), id)
		assert.Equal(t, 409, reminderRequest(reloaded, "POST", privatePath, body, actor).Code)
		for _, other := range []string{recipient, outsider, anonProfile} {
			for _, method := range []string{"GET", "DELETE"} {
				assert.Equal(t, 404, reminderRequest(reloaded, method, itemPath, "", other).Code)
			}
			assert.Equal(t, 404, reminderRequest(reloaded, "GET", privatePath, "", other).Code)
			assert.Equal(t, 404, reminderRequest(reloaded, "POST", privatePath, body, other).Code)
		}
		assert.Equal(t, 204, reminderRequest(reloaded, "DELETE", itemPath, "", actor).Code)
		assert.Equal(t, 404, reminderRequest(reloaded, "DELETE", itemPath, "", actor).Code)
		assert.Equal(t, 404, reminderRequest(reloaded, "GET", itemPath, "", actor).Code)
		assert.Equal(t, before, reminderFinancialState(t, reloaded, actor))
		require.NoError(t, db.WithContext(t.Context()).Exec("DELETE FROM friendships WHERE id=?", privateFriendship).Error)
	})
	assert.Empty(t, tasks.messages)
	assert.Empty(t, unreadAlerts(t, router, anonProfile))
	t.Run("sending and marking done leave finances unchanged", func(t *testing.T) {
		financialState := func() map[string]string { return reminderFinancialState(t, router, actor) }
		before := financialState()
		require.Contains(t, before["group-expenses"], `"status":"DRAFT"`)
		require.Contains(t, before["group-expenses"], `"status":"CONFIRMED"`)
		require.Contains(t, before["debts"], `"amount":"15"`)
		require.Contains(t, before["friendships"], `"balancesPerCurrency":{"IDR":"15"}`)
		const meal = `{"description":"Breakfast","mealDate":"2026-01-01T00:00:00Z"}`
		created := reminderRequest(router, "POST", path, meal, actor)
		require.Equal(t, 201, created.Code, created.Body.String())
		assert.Equal(t, before, financialState())
		var sent struct {
			Data struct {
				ID string `json:"id"`
			} `json:"data"`
		}
		require.NoError(t, json.Unmarshal(created.Body.Bytes(), &sent))
		require.Equal(t, 204, reminderRequest(router, "DELETE", "/api/v1/split-reminders/"+sent.Data.ID, "", actor).Code)
		assert.Equal(t, before, financialState())
		require.Len(t, tasks.messages, 1)
		assert.Equal(t, "split-reminder-created", tasks.messages[0].Type())
		payload, err := json.Marshal(tasks.messages[0])
		require.NoError(t, err)
		assert.JSONEq(t, `{"id":"`+sent.Data.ID+`","recipientProfileId":"`+recipient+`"}`, string(payload))
		alerts := unreadAlerts(t, router, recipient)
		require.Len(t, alerts, 1)
		require.Equal(t, 204, reminderRequest(router, "PATCH", "/api/v1/notifications/"+alerts[0].ID.String(), "", recipient).Code)
	})

	t.Run("creation alerts", func(t *testing.T) { testReminderAlerts(t, db, path, actor, recipient) })
	t.Run("only outstanding legacy reminders remain available", func(t *testing.T) {
		legacy, terminal := uuid.NewString(), uuid.NewString()
		require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO split_reminders(id, friendship_id, sender_profile_id, recipient_profile_id, description, status)
			VALUES (?, ?, ?, ?, 'undated', 'OPEN'), (?, ?, ?, ?, 'past', 'COMPLETED')`,
			legacy, friendship, actor, recipient, terminal, friendship, actor, recipient).Error)
		legacyPath := "/api/v1/split-reminders/" + legacy
		terminalPath := "/api/v1/split-reminders/" + terminal
		list := reminderRequest(router, "GET", path, "", recipient)
		require.Equal(t, 200, list.Code, list.Body.String())
		assert.Contains(t, list.Body.String(), legacy)
		assert.NotContains(t, list.Body.String(), terminal)
		assert.Contains(t, reminderRequest(router, "GET", legacyPath, "", actor).Body.String(), `"mealDate":null`)
		assert.Equal(t, 404, reminderRequest(router, "GET", terminalPath, "", recipient).Code)
		assert.Equal(t, 404, reminderRequest(router, "DELETE", terminalPath, "", actor).Code)
		assert.Equal(t, 404, reminderRequest(router, "DELETE", legacyPath, "", outsider).Code)
		assert.Equal(t, 404, reminderRequest(router, "DELETE", "/api/v1/split-reminders/"+uuid.NewString(), "", actor).Code)
		assert.Equal(t, 422, reminderRequest(router, "DELETE", "/api/v1/split-reminders/invalid", "", actor).Code)
		done := reminderRequest(router, "DELETE", legacyPath, "", recipient)
		require.Equal(t, 204, done.Code, done.Body.String())
		assert.Empty(t, done.Body.String())
		for _, participant := range []string{actor, recipient} {
			assert.Equal(t, 404, reminderRequest(router, "GET", legacyPath, "", participant).Code)
			assert.Equal(t, 404, reminderRequest(router, "DELETE", legacyPath, "", participant).Code)
			empty := reminderRequest(router, "GET", path, "", participant)
			require.Equal(t, 200, empty.Code)
			assert.Contains(t, empty.Body.String(), `"data":[]`)
		}
	})

	t.Run("outstanding meals sort by creation time then descending ID", func(t *testing.T) {
		const newest = "00000000-0000-4000-8000-000000000001"
		const olderLowID = "00000000-0000-4000-8000-000000000002"
		const olderHighID = "00000000-0000-4000-8000-000000000003"
		require.NoError(t, db.WithContext(t.Context()).Exec(`INSERT INTO split_reminders(id, friendship_id, sender_profile_id, recipient_profile_id, description, status, created_at)
			VALUES (?, ?, ?, ?, 'newest', 'OPEN', '2026-01-02T00:00:00Z'),
			       (?, ?, ?, ?, 'older low ID', 'OPEN', '2026-01-01T00:00:00Z'),
			       (?, ?, ?, ?, 'older high ID', 'OPEN', '2026-01-01T00:00:00Z')`,
			newest, friendship, actor, recipient, olderLowID, friendship, actor, recipient, olderHighID, friendship, recipient, actor).Error)
		for _, participant := range []string{actor, recipient} {
			list := reminderRequest(router, "GET", path, "", participant)
			require.Equal(t, 200, list.Code, list.Body.String())
			var envelope struct {
				Data []struct {
					ID string `json:"id"`
				} `json:"data"`
			}
			require.NoError(t, json.Unmarshal(list.Body.Bytes(), &envelope))
			require.Len(t, envelope.Data, 3)
			assert.Equal(t, []string{newest, olderHighID, olderLowID}, []string{envelope.Data[0].ID, envelope.Data[1].ID, envelope.Data[2].ID})
		}
		for _, id := range []string{newest, olderLowID, olderHighID} {
			require.Equal(t, 204, reminderRequest(router, "DELETE", "/api/v1/split-reminders/"+id, "", actor).Code)
		}
	})

	for _, tc := range []struct{ name, body string }{
		{"missing meal date", `{"description":"meal"}`},
		{"null meal date", `{"description":"meal","mealDate":null}`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			assert.Equal(t, 422, reminderRequest(router, "POST", path, tc.body, actor).Code)
		})
	}
	send := reminderRequest(router, "POST", path, `{"description":"  Shared\t meal  ","mealDate":"2026-01-01T00:00:00Z"}`, actor)
	require.Equal(t, 201, send.Code, send.Body.String())
	var envelope struct {
		Data map[string]any `json:"data"`
	}
	require.NoError(t, json.Unmarshal(send.Body.Bytes(), &envelope))
	require.Len(t, envelope.Data, 8)
	assert.Equal(t, friendship, envelope.Data["friendshipId"])
	assert.Equal(t, actor, envelope.Data["senderProfileId"])
	assert.Equal(t, recipient, envelope.Data["recipientProfileId"])
	assert.Equal(t, "Shared meal", envelope.Data["description"])
	assert.Equal(t, "2026-01-01T00:00:00Z", envelope.Data["mealDate"])
	assert.NotEmpty(t, envelope.Data["createdAt"])
	assert.NotEmpty(t, envelope.Data["updatedAt"])
	value, ok := envelope.Data["id"].(string)
	require.True(t, ok)
	id, err := uuid.Parse(value)
	require.NoError(t, err)
	assert.Equal(t, uuid.Version(7), id.Version())
	replay := reminderRequest(router, "POST", path, `{"description":"Shared meal","mealDate":"2026-01-01T00:00:00Z"}`, actor)
	assert.Equal(t, 409, replay.Code, replay.Body.String())
	assert.Equal(t, 201, reminderRequest(router, "POST", path, `{"description":"other","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 409, reminderRequest(router, "POST", path, `{"description":"SHARED\u2003meal","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 200, reminderRequest(router, "GET", path, "", recipient).Code)
	assert.Equal(t, 404, reminderRequest(router, "GET", path, "", outsider).Code)
	retrieve := "/api/v1/split-reminders/" + id.String()
	assert.Equal(t, 200, reminderRequest(router, "GET", retrieve, "", recipient).Code)
	assert.Equal(t, 404, reminderRequest(router, "GET", retrieve, "", outsider).Code)
	assert.Equal(t, 201, reminderRequest(router, "POST", path, `{"description":"meal","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	var wg sync.WaitGroup
	beforeConcurrent := len(tasks.messages)
	codes := make(chan int, 8)
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			codes <- reminderRequest(router, "POST", path, `{"description":"concurrent meal","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code
		}()
	}
	wg.Wait()
	close(codes)
	created := 0
	for code := range codes {
		if code == 201 {
			created++
		} else {
			assert.Equal(t, 409, code)
		}
	}
	assert.Equal(t, 1, created)
	require.Len(t, tasks.messages, beforeConcurrent+1)
	beforeMerge := len(tasks.messages)
	// A matching private reminder must survive linking without creation checks.
	mergeFriendship := uuid.NewString()
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,?,?,'ANON')", mergeFriendship, actor, anonProfile).Error)
	mergePath := "/api/v1/friendships/" + mergeFriendship + "/split-reminders"
	private := reminderRequest(router, "POST", mergePath, `{"description":"Shared meal","mealDate":"2026-01-01T00:00:00Z"}`, actor)
	require.Equal(t, 201, private.Code, private.Body.String())
	var privateEnvelope struct {
		Data map[string]any `json:"data"`
	}
	require.NoError(t, json.Unmarshal(private.Body.Bytes(), &privateEnvelope))
	privateID := privateEnvelope.Data["id"].(string)
	privateItem := "/api/v1/split-reminders/" + privateID
	mergeBody := `{"realProfileId":"` + recipient + `","anonProfileId":"` + anonProfile + `"}`
	// Force the final profile deletion to fail, after reminder transfer.
	require.NoError(t, db.WithContext(t.Context()).Exec("CREATE TABLE merge_blocker(profile_id uuid REFERENCES user_profiles(id))").Error)
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO merge_blocker VALUES (?)", anonProfile).Error)
	failed := reminderRequest(router, "POST", "/api/v1/profile/associate", mergeBody, actor)
	require.Equal(t, 500, failed.Code, failed.Body.String())
	assert.Equal(t, 200, reminderRequest(router, "GET", privateItem, "", actor).Code)
	assert.Equal(t, 404, reminderRequest(router, "GET", privateItem, "", recipient).Code)
	assert.Contains(t, reminderRequest(router, "GET", mergePath, "", actor).Body.String(), privateID)
	require.NoError(t, db.WithContext(t.Context()).Exec("DROP TABLE merge_blocker").Error)
	merged := reminderRequest(router, "POST", "/api/v1/profile/associate", mergeBody, actor)
	require.Equal(t, 204, merged.Code, merged.Body.String())
	privateEnvelope.Data["friendshipId"] = friendship
	privateEnvelope.Data["recipientProfileId"] = recipient
	for _, participant := range []string{actor, recipient} {
		response := reminderRequest(router, "GET", privateItem, "", participant)
		require.Equal(t, 200, response.Code, response.Body.String())
		var transferred struct {
			Data map[string]any `json:"data"`
		}
		require.NoError(t, json.Unmarshal(response.Body.Bytes(), &transferred))
		assert.Equal(t, privateEnvelope.Data, transferred.Data)
		assert.Contains(t, reminderRequest(router, "GET", path, "", participant).Body.String(), privateID)
	}
	assert.Equal(t, 404, reminderRequest(router, "GET", mergePath, "", actor).Code)
	assert.Equal(t, 204, reminderRequest(router, "DELETE", privateItem, "", recipient).Code)
	assert.Equal(t, 200, reminderRequest(router, "GET", retrieve, "", actor).Code)
	assert.Equal(t, 409, reminderRequest(router, "POST", path, `{"description":"Shared meal","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Len(t, tasks.messages, beforeMerge)
	dated := reminderRequest(router, "POST", path, `{"description":"Shared meal","mealDate":"2026-01-01T02:00:00.123456789+02:00"}`, actor)
	require.Equal(t, 201, dated.Code, dated.Body.String())
	assert.Contains(t, dated.Body.String(), "2026-01-01T00:00:00.123456Z")
	var datedEnvelope struct {
		Data struct {
			ID string `json:"id"`
		} `json:"data"`
	}
	require.NoError(t, json.Unmarshal(dated.Body.Bytes(), &datedEnvelope))
	assert.Contains(t, reminderRequest(router, "GET", "/api/v1/split-reminders/"+datedEnvelope.Data.ID, "", recipient).Body.String(), "2026-01-01T00:00:00.123456Z")
	assert.Contains(t, reminderRequest(router, "GET", path, "", actor).Body.String(), "2026-01-01T00:00:00.123456Z")
	assert.Equal(t, 201, reminderRequest(router, "POST", path, `{"description":"Σ","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 201, reminderRequest(router, "POST", path, `{"description":"ς","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 409, reminderRequest(router, "POST", path, `{"description":"σ","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 409, reminderRequest(router, "POST", path, `{"description":"shared meal","mealDate":"2025-12-31T19:00:00.123456-05:00"}`, actor).Code)
	assert.Equal(t, 201, reminderRequest(router, "POST", path, `{"description":"Shared meal","mealDate":"2026-01-02T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 201, reminderRequest(router, "POST", path, `{"description":"Shared meal","mealDate":"2026-01-01T00:00:00Z"}`, recipient).Code)
	datedPath := "/api/v1/split-reminders/" + datedEnvelope.Data.ID
	results := make(chan int, 2)
	for _, participant := range []string{actor, recipient} {
		go func() {
			results <- reminderRequest(router, "DELETE", datedPath, "", participant).Code
		}()
	}
	assert.ElementsMatch(t, []int{204, 404}, []int{<-results, <-results})
	assert.Equal(t, 404, reminderRequest(router, "GET", datedPath, "", actor).Code)
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO user_profiles(id, name) VALUES (?, 'Guest')", anonProfile).Error)
	anonID := uuid.NewString()
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,?,?,'ANON')", anonID, actor, anonProfile).Error)
	anonPath := "/api/v1/friendships/" + anonID + "/split-reminders"
	assert.Equal(t, 201, reminderRequest(router, "POST", anonPath, `{"description":"meal","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	assert.Equal(t, 404, reminderRequest(router, "POST", anonPath, `{"description":"meal","mealDate":"2026-01-01T00:00:00Z"}`, outsider).Code)
	require.NoError(t, db.WithContext(t.Context()).Exec("UPDATE friendships SET type='ANON' WHERE id=?", friendship).Error)
	assert.Equal(t, 404, reminderRequest(router, "GET", path, "", recipient).Code)
	assert.Equal(t, 404, reminderRequest(router, "GET", retrieve, "", actor).Code)
	assert.Equal(t, 404, reminderRequest(router, "DELETE", retrieve, "", actor).Code)
	require.NoError(t, db.WithContext(t.Context()).Exec("DELETE FROM friendships WHERE id=?", friendship).Error)
	assert.Equal(t, 404, reminderRequest(router, "DELETE", retrieve, "", recipient).Code)
	assert.Equal(t, 404, reminderRequest(router, "GET", retrieve, "", actor).Code)
	assert.Equal(t, 404, reminderRequest(router, "POST", path, `{"description":"Shared meal","mealDate":"2026-01-01T00:00:00Z"}`, actor).Code)
	// Recreating a pair must not restore access to the old friendship ID.
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,?,?,'REAL')", uuid.NewString(), actor, recipient).Error)
	assert.Equal(t, 404, reminderRequest(router, "GET", retrieve, "", actor).Code)
}
