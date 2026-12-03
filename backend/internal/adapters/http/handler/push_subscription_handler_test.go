package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/danielgtaylor/huma/v2/adapters/humagin"
	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	httpapi "github.com/itsLeonB/cashback/internal/adapters/http/huma"
	"github.com/itsLeonB/cashback/internal/appconstant"
	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/itsLeonB/cashback/internal/core/service/webpush"
	"github.com/itsLeonB/cashback/internal/domain/entity"
	"github.com/itsLeonB/cashback/internal/domain/repository"
	"github.com/itsLeonB/cashback/internal/domain/service"
	"github.com/itsLeonB/cashback/internal/endpoint"
	"github.com/itsLeonB/go-crud"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

type pushHTTPRepository struct {
	repository.PushSubscriptionRepository
	subscription entity.PushSubscription
}

func (r *pushHTTPRepository) Upsert(_ context.Context, sub entity.PushSubscription) error {
	sub.ID = uuid.New()
	r.subscription = sub
	return nil
}

func (r *pushHTTPRepository) FindFirst(_ context.Context, spec crud.Specification[entity.PushSubscription]) (entity.PushSubscription, error) {
	if r.subscription.ProfileID == spec.Model.ProfileID && r.subscription.Endpoint == spec.Model.Endpoint {
		return r.subscription, nil
	}
	return entity.PushSubscription{}, nil
}

func (r *pushHTTPRepository) Delete(_ context.Context, _ entity.PushSubscription) error {
	r.subscription = entity.PushSubscription{}
	return nil
}

func TestPushSubscribeEnabledAndDisabledCleanupHTTP(t *testing.T) {
	router := gin.New()
	profileID, sessionID := uuid.New(), uuid.New()
	router.Use(func(c *gin.Context) {
		c.Set(appconstant.ContextProfileID.String(), profileID.String())
		c.Set(appconstant.ContextSessionID.String(), sessionID.String())
		c.Next()
	})
	api := humagin.New(router, httpapi.NewConfig())
	repo := &pushHTTPRepository{}
	client := webpush.NewWebPush(config.Push{VapidPublicKey: "public", VapidPrivateKey: "private", VapidSubject: "mailto:push@example.com"})
	enabled := service.NewPushNotificationService(repo, nil, nil, client)
	endpoint.RegisterAll(api, NewPushSubscriptionHandler(enabled).Routes())
	post := func(path, body string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(http.MethodPost, path, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		resp := httptest.NewRecorder()
		router.ServeHTTP(resp, req)
		return resp
	}
	resp := post("/api/v1/push/subscribe", `{"endpoint":"https://push.example/sub","keys":{"p256dh":"key","auth":"auth"},"userAgent":"test browser"}`)
	require.Equal(t, http.StatusNoContent, resp.Code, resp.Body.String())
	assert.Empty(t, resp.Body.String())
	assert.Equal(t, profileID, repo.subscription.ProfileID)
	assert.Equal(t, sessionID, repo.subscription.SessionID.UUID)
	assert.Equal(t, "test browser", repo.subscription.UserAgent.String)

	// A new process with push disabled must still remove an old subscription.
	router = gin.New()
	router.Use(func(c *gin.Context) {
		c.Set(appconstant.ContextProfileID.String(), profileID.String())
		c.Next()
	})
	api = humagin.New(router, httpapi.NewConfig())
	disabled := service.NewPushNotificationService(repo, nil, nil, nil)
	endpoint.RegisterAll(api, NewPushSubscriptionHandler(disabled).Routes())
	resp = post("/api/v1/push/unsubscribe", `{"endpoint":"https://push.example/sub"}`)
	assert.Equal(t, http.StatusNoContent, resp.Code, resp.Body.String())
	assert.Empty(t, resp.Body.String())
	assert.True(t, repo.subscription.IsZero())
	resp = post("/api/v1/push/unsubscribe", `{"endpoint":"https://push.example/sub"}`)
	assert.Equal(t, http.StatusNoContent, resp.Code, resp.Body.String())
}

func TestPushSubscribeDisabledHTTP(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		status     int
	}{
		{"authenticated", `{"endpoint":"https://push.example/sub","keys":{"p256dh":"key","auth":"auth"}}`, http.StatusServiceUnavailable},
		{"invalid body", `{"endpoint":42}`, http.StatusUnprocessableEntity},
	} {
		t.Run(tc.name, func(t *testing.T) {
			router := gin.New()
			router.Use(func(c *gin.Context) {
				c.Set(appconstant.ContextProfileID.String(), uuid.NewString())
				c.Set(appconstant.ContextSessionID.String(), uuid.NewString())
				c.Next()
			})
			api := humagin.New(router, httpapi.NewConfig())
			svc := service.NewPushNotificationService(nil, nil, nil, nil)
			endpoint.RegisterAll(api, NewPushSubscriptionHandler(svc).Routes())
			req := httptest.NewRequest(http.MethodPost, "/api/v1/push/subscribe", strings.NewReader(tc.body))
			req.Header.Set("Content-Type", "application/json")
			resp := httptest.NewRecorder()
			require.NotPanics(t, func() { router.ServeHTTP(resp, req) })
			assert.Equal(t, tc.status, resp.Code, resp.Body.String())
			if tc.status == http.StatusServiceUnavailable {
				var body struct {
					Status int    `json:"status"`
					Title  string `json:"title"`
					Detail string `json:"detail"`
				}
				require.NoError(t, json.Unmarshal(resp.Body.Bytes(), &body))
				assert.Equal(t, 503, body.Status)
				assert.Equal(t, "Service Unavailable", body.Title)
				assert.Equal(t, "Push notifications are disabled", body.Detail)
			}
		})
	}
}
