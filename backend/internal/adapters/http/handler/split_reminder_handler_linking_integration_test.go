//go:build integration

package handler

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/danielgtaylor/huma/v2/adapters/humagin"
	"github.com/gin-gonic/gin"
	"github.com/google/uuid"
	httpapi "github.com/itsLeonB/cashback/internal/adapters/http/huma"
	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/itsLeonB/cashback/internal/core/service/mail"
	"github.com/itsLeonB/cashback/internal/domain/dto"
	"github.com/itsLeonB/cashback/internal/endpoint"
	"github.com/itsLeonB/cashback/internal/provider"
	"github.com/itsLeonB/ezutil/v2/simple"
	"github.com/itsLeonB/ginkgo/pkg/middleware"
	"github.com/itsLeonB/go-authkit"
	"github.com/itsLeonB/go-authkit/authgin"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"gorm.io/gorm"
)

type reminderMailbox struct{ messages []mail.MailMessage }

func (m *reminderMailbox) Send(_ context.Context, message mail.MailMessage) error {
	m.messages = append(m.messages, message)
	return nil
}

func reminderLinkingRouter(t *testing.T, db *gorm.DB, tasks *reminderQueue) (*gin.Engine, *gin.Engine, *reminderMailbox) {
	t.Helper()
	previous := config.Global
	config.Global = &config.Config{
		Auth:    config.Auth{SecretKey: strings.Repeat("s", 32), Issuer: "cashus-test", TokenDuration: time.Hour, RefreshTokenDuration: 24 * time.Hour},
		App:     config.App{RegisterVerificationUrl: "https://example.test/verify"},
		Payment: config.Payment{Gateway: "midtrans", Env: "sandbox"},
	}
	t.Cleanup(func() { config.Global = previous })
	mailbox := &reminderMailbox{}
	repos := provider.ProvideRepositories(db, provider.ProvideTransactor(db))
	services, cleanup, err := provider.ProvideServices(repos, &provider.CoreServices{Mail: mailbox, Queue: tasks})
	require.NoError(t, err)
	t.Cleanup(cleanup)
	transport, previousTransports, err := provider.ProvideAuthCookieTransports(config.Global.Auth)
	require.NoError(t, err)
	router := reminderRouter(&SplitReminderHandler{Repository: services.SplitReminder},
		NewAuthHandler(services.AuthKit, transport, nil, nil, previousTransports).Routes(),
		NewProfileHandler(services.Profile).Routes(),
		NewFriendshipHandler(services.Friendship, nil, services.FriendshipBalance).Routes(),
		NewNotificationHandler(services.Notification).Routes())
	protected := gin.New()
	protected.Use(middleware.NewMiddlewareProvider(simple.NewLogger("reminder-test", false, 0)).NewErrorMiddleware())
	api := humagin.New(protected, httpapi.NewConfig())
	authMiddleware := httpapi.Bridge(authgin.AuthMiddleware(services.AuthKit, transport, authkit.RequireAuth))
	endpoint.RegisterAll(api, (&SplitReminderHandler{Repository: services.SplitReminder}).Routes(), authMiddleware)
	endpoint.RegisterAll(api, NewProfileHandler(services.Profile).Routes(), authMiddleware)
	endpoint.RegisterAll(api, newGroupExpenseHandler(services.GroupExpense).Routes(), authMiddleware)
	for _, request := range []struct{ method, path string }{
		{"POST", "/api/v1/group-expenses"},
		{"PUT", "/api/v1/group-expenses/" + uuid.NewString() + "/expense-date"},
		{"POST", "/api/v1/friendships/" + uuid.NewString() + "/split-reminders"},
		{"GET", "/api/v1/friendships/" + uuid.NewString() + "/split-reminders"},
		{"GET", "/api/v1/split-reminders/" + uuid.NewString()},
		{"DELETE", "/api/v1/split-reminders/" + uuid.NewString()},
	} {
		assert.Equal(t, 401, reminderRequest(protected, request.method, request.path, "", "").Code)
	}
	return router, protected, mailbox
}

func testReminderConcurrentLinking(t *testing.T, db *gorm.DB) {
	tasks := &reminderQueue{}
	router := reminderFinanceRouter(db, tasks)
	t.Cleanup(func() { assert.Empty(t, tasks.messages) })
	owner, real, anonymous := uuid.NewString(), uuid.NewString(), uuid.NewString()
	realFriendship, privateFriendship := uuid.NewString(), uuid.NewString()
	for _, id := range []string{owner, real} {
		require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO users(id,email,password) VALUES(?,?,'test')", id, id+"@example.org").Error)
		require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO user_profiles(id,user_id,name) VALUES(?,?,'Friend')", id, id).Error)
	}
	require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO user_profiles(id,name) VALUES(?,'Guest')", anonymous).Error)
	for _, f := range []struct{ id, recipient, kind string }{{realFriendship, real, "REAL"}, {privateFriendship, anonymous, "ANON"}} {
		require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,LEAST(?::uuid,?::uuid),GREATEST(?::uuid,?::uuid),?)", f.id, owner, f.recipient, owner, f.recipient, f.kind).Error)
	}
	privatePath := "/api/v1/friendships/" + privateFriendship + "/split-reminders"
	initial := reminderRequest(router, "POST", privatePath, `{"description":"Before linking","mealDate":"2026-01-01T00:00:00Z"}`, owner)
	require.Equal(t, 201, initial.Code, initial.Body.String())
	var first struct {
		Data dto.SplitReminderResponse `json:"data"`
	}
	require.NoError(t, json.Unmarshal(initial.Body.Bytes(), &first))
	type result struct {
		code int
		body string
	}
	start := make(chan struct{})
	results := make(chan result, 8)
	var wg sync.WaitGroup
	for i := range 8 {
		wg.Add(1)
		go func() {
			defer wg.Done()
			<-start
			response := reminderRequest(router, "POST", privatePath, fmt.Sprintf(`{"description":"Concurrent meal %d","mealDate":"2026-01-01T00:00:00Z"}`, i), owner)
			results <- result{response.Code, response.Body.String()}
		}()
	}
	close(start)
	merged := reminderRequest(router, "POST", "/api/v1/profile/associate", `{"realProfileId":"`+real+`","anonProfileId":"`+anonymous+`"}`, owner)
	wg.Wait()
	close(results)
	require.Equal(t, 204, merged.Code, merged.Body.String())
	ids := []string{first.Data.ID.String()}
	for response := range results {
		if response.code == 201 {
			var saved struct {
				Data dto.SplitReminderResponse `json:"data"`
			}
			require.NoError(t, json.Unmarshal([]byte(response.body), &saved))
			ids = append(ids, saved.Data.ID.String())
		} else {
			assert.Equal(t, 404, response.code, response.body)
		}
	}
	for _, participant := range []string{owner, real} {
		list := reminderRequest(router, "GET", "/api/v1/friendships/"+realFriendship+"/split-reminders", "", participant)
		require.Equal(t, 200, list.Code, list.Body.String())
		var meals struct {
			Data []dto.SplitReminderResponse `json:"data"`
		}
		require.NoError(t, json.Unmarshal(list.Body.Bytes(), &meals))
		require.Len(t, meals.Data, len(ids))
		for _, id := range ids {
			response := reminderRequest(router, "GET", "/api/v1/split-reminders/"+id, "", participant)
			assert.Equal(t, 200, response.Code, response.Body.String())
		}
	}
	itemPath := "/api/v1/split-reminders/" + first.Data.ID.String()
	for _, participant := range []string{owner, real} {
		stale := reminderRequest(router, "DELETE", itemPath+"?friendshipId="+privateFriendship, "", participant)
		assert.Equal(t, 404, stale.Code, stale.Body.String())
		assert.Equal(t, 200, reminderRequest(router, "GET", itemPath, "", participant).Code)
	}
	for _, invalid := range []string{"invalid", ""} {
		assert.Equal(t, 422, reminderRequest(router, "DELETE", itemPath+"?friendshipId="+invalid, "", owner).Code)
	}
	assert.Equal(t, 200, reminderRequest(router, "GET", itemPath, "", real).Code)
	assert.Equal(t, 204, reminderRequest(router, "DELETE", itemPath+"?friendshipId="+realFriendship, "", real).Code)
	assert.Equal(t, 404, reminderRequest(router, "GET", itemPath, "", owner).Code)
}

func testReminderSlugLinking(t *testing.T, db *gorm.DB) {
	tasks := &reminderQueue{}
	router, authenticated, mailbox := reminderLinkingRouter(t, db, tasks)
	for _, tc := range []struct {
		name string
		link bool
	}{
		{"registration without slug leaves meals private", false},
		{"slug verification transfers meals atomically and silently", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			owner, anonymous, friendship := uuid.NewString(), uuid.NewString(), uuid.NewString()
			slug := "guest-" + anonymous
			require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO users(id,email,password) VALUES(?,?,'test')", owner, owner+"@example.org").Error)
			require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO user_profiles(id,user_id,name) VALUES(?,?,'Owner')", owner, owner).Error)
			require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO user_profiles(id,name,slug) VALUES(?,'Guest',?)", anonymous, slug).Error)
			require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO friendships(id,profile_id1,profile_id2,type) VALUES(?,LEAST(?::uuid,?::uuid),GREATEST(?::uuid,?::uuid),'ANON')", friendship, owner, anonymous, owner, anonymous).Error)
			path := "/api/v1/friendships/" + friendship + "/split-reminders"
			var originals []dto.SplitReminderResponse
			for _, description := range []string{"Lunch", "Dinner"} {
				created := reminderRequest(router, "POST", path, `{"description":"`+description+`","mealDate":"2026-01-01T00:00:00Z"}`, owner)
				require.Equal(t, 201, created.Code, created.Body.String())
				var sent struct {
					Data dto.SplitReminderResponse `json:"data"`
				}
				require.NoError(t, json.Unmarshal(created.Body.Bytes(), &sent))
				originals = append(originals, sent.Data)
			}
			email := uuid.NewString() + "@example.org"
			body := map[string]string{"email": email, "password": "Test-password-123!", "passwordConfirmation": "Test-password-123!"}
			if tc.link {
				body["slug"] = slug
			}
			encoded, err := json.Marshal(body)
			require.NoError(t, err)
			registered := reminderRequest(router, "POST", "/api/v1/auth/register", string(encoded), "")
			require.Equal(t, 201, registered.Code, registered.Body.String())
			require.NotEmpty(t, mailbox.messages)
			message := mailbox.messages[len(mailbox.messages)-1]
			verificationURL, err := url.Parse(strings.Fields(message.TextContent)[len(strings.Fields(message.TextContent))-1])
			require.NoError(t, err)
			verifyPath := "/api/v1/auth/verify-registration?" + verificationURL.RawQuery
			assert.Contains(t, reminderRequest(router, "GET", path, "", owner).Body.String(), originals[0].ID.String())
			if tc.link {
				// Fail the final merge step, not the transfer itself.
				require.NoError(t, db.WithContext(t.Context()).Exec("CREATE TABLE slug_merge_blocker(profile_id uuid REFERENCES user_profiles(id))").Error)
				require.NoError(t, db.WithContext(t.Context()).Exec("INSERT INTO slug_merge_blocker VALUES(?)", anonymous).Error)
				failed := reminderRequest(router, "GET", verifyPath, "", "")
				require.Equal(t, 500, failed.Code, failed.Body.String())
				for _, original := range originals {
					assert.Equal(t, 200, reminderRequest(router, "GET", "/api/v1/split-reminders/"+original.ID.String(), "", owner).Code)
				}
				require.NoError(t, db.WithContext(t.Context()).Exec("DROP TABLE slug_merge_blocker").Error)
			}
			verified := reminderRequest(router, "GET", verifyPath, "", "")
			require.Equal(t, 200, verified.Code, verified.Body.String())
			assert.Empty(t, tasks.messages)
			if !tc.link {
				assert.Equal(t, 200, reminderRequest(router, "GET", path, "", owner).Code)
				for _, original := range originals {
					var got struct {
						Data dto.SplitReminderResponse `json:"data"`
					}
					response := reminderRequest(router, "GET", "/api/v1/split-reminders/"+original.ID.String(), "", owner)
					require.Equal(t, 200, response.Code)
					require.NoError(t, json.Unmarshal(response.Body.Bytes(), &got))
					assert.Equal(t, original, got.Data)
				}
				return
			}
			profileRequest := httptest.NewRequest("GET", "/api/v1/profile", nil)
			for _, cookie := range verified.Result().Cookies() {
				profileRequest.AddCookie(cookie)
			}
			profileResponse := httptest.NewRecorder()
			authenticated.ServeHTTP(profileResponse, profileRequest)
			require.Equal(t, 200, profileResponse.Code, profileResponse.Body.String())
			var profile struct {
				Data dto.ProfileResponse `json:"data"`
			}
			require.NoError(t, json.Unmarshal(profileResponse.Body.Bytes(), &profile))
			require.NotEqual(t, uuid.Nil, profile.Data.ID)
			real := profile.Data.ID.String()
			var transferred struct {
				Data dto.SplitReminderResponse `json:"data"`
			}
			response := reminderRequest(router, "GET", "/api/v1/split-reminders/"+originals[0].ID.String(), "", owner)
			require.Equal(t, 200, response.Code, response.Body.String())
			require.NoError(t, json.Unmarshal(response.Body.Bytes(), &transferred))
			assert.Equal(t, profile.Data.ID, transferred.Data.RecipientProfileID)
			newPath := "/api/v1/friendships/" + transferred.Data.FriendshipID.String() + "/split-reminders"
			for _, participant := range []string{owner, real} {
				list := reminderRequest(router, "GET", newPath, "", participant)
				require.Equal(t, 200, list.Code, list.Body.String())
				var meals struct {
					Data []dto.SplitReminderResponse `json:"data"`
				}
				require.NoError(t, json.Unmarshal(list.Body.Bytes(), &meals))
				require.Len(t, meals.Data, 2)
				for i, original := range originals {
					original.FriendshipID = transferred.Data.FriendshipID
					original.RecipientProfileID = profile.Data.ID
					assert.Equal(t, original, meals.Data[1-i])
				}
				notifications := reminderRequest(router, "GET", "/api/v1/notifications", "", participant)
				require.Equal(t, 200, notifications.Code, notifications.Body.String())
				assert.Contains(t, notifications.Body.String(), `"data":[]`)
			}
			assert.Equal(t, 404, reminderRequest(router, "GET", path, "", owner).Code)
			assert.Equal(t, 201, reminderRequest(router, "POST", newPath, `{"description":"Direct meal","mealDate":"2026-01-01T00:00:00Z"}`, real).Code)
			for _, original := range originals {
				assert.Equal(t, 204, reminderRequest(router, "DELETE", "/api/v1/split-reminders/"+original.ID.String(), "", real).Code)
			}
			require.Len(t, tasks.messages, 1)
			assert.Equal(t, "split-reminder-created", tasks.messages[0].Type())
		})
	}
}
