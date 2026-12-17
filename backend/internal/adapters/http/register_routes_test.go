package http

import (
	"context"
	"errors"
	"net/http"
	"net/http/cookiejar"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/itsLeonB/cashback/internal/core/logger"
	"github.com/itsLeonB/cashback/internal/provider"
	"github.com/itsLeonB/cashback/internal/provider/admin"
	"github.com/itsLeonB/go-authkit"
	"github.com/itsLeonB/go-authkit/authgin"
	"github.com/itsLeonB/go-authkit/authkittest"
	"github.com/kelseyhightower/envconfig"
	"github.com/markbates/goth/providers/faux"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
	"golang.org/x/net/publicsuffix"
)

func TestSplitReminderRoutesRequireSession(t *testing.T) {
	router, jar, _ := migrationRouter(t, "")
	const list = "/api/v1/friendships/11111111-1111-1111-1111-111111111111/split-reminders"
	const single = "/api/v1/split-reminders/22222222-2222-2222-2222-222222222222"
	for _, route := range []struct{ name, method, path string }{
		{"list reminders", http.MethodGet, list},
		{"send reminder", http.MethodPost, list},
		{"get reminder", http.MethodGet, single},
		{"delete reminder", http.MethodDelete, single},
	} {
		t.Run(route.name, func(t *testing.T) {
			response := migrationServe(router, jar, route.method, route.path, "")
			assert.Equal(t, http.StatusUnauthorized, response.Code, "%s %s", route.method, route.path)
		})
	}
}

func TestAuthCookieMigration_Login(t *testing.T) {
	router, jar, transport := migrationRouter(t, "cashus.online")
	seedMigrationCookies(t, jar, "cashus.online", "old")
	seedMigrationCookies(t, jar, "api.cashus.online", "current")

	// Both domains coexist; net/http selects the older parent-domain value.
	before := migrationRequest(jar, http.MethodGet, "/api/v1/auth/refresh", "")
	access, err := transport.ReadAccessToken(before)
	require.NoError(t, err)
	require.Equal(t, "old-access", access)

	rec := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/login", `{"email":"user@example.com","password":"password123"}`)
	require.Equal(t, http.StatusOK, rec.Code, rec.Body.String())
	assertMigrationSession(t, jar, rec)
}

func TestAuthCookieMigration_FailedLogin(t *testing.T) {
	router, jar, _ := migrationRouter(t, "cashus.online")
	seedMigrationCookies(t, jar, "cashus.online", "old")
	seedMigrationCookies(t, jar, "api.cashus.online", "current")
	rec := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/login", `{"email":"user@example.com","password":"wrong-password"}`)
	require.Equal(t, http.StatusUnauthorized, rec.Code, rec.Body.String())
	assert.JSONEq(t, `{"title":"Unauthorized","status":401,"detail":"authkit: invalid credentials"}`, rec.Body.String())
	assert.NotContains(t, rec.Body.String(), `"csrfToken"`)
	assert.Len(t, rec.Result().Cookies(), 4)
	for _, cookie := range rec.Result().Cookies() {
		assert.Equal(t, "cashus.online", cookie.Domain)
		assert.Equal(t, -1, cookie.MaxAge)
	}
	req := migrationRequest(jar, http.MethodGet, "/api/v1/auth/refresh", "")
	require.Len(t, req.Cookies(), 4)
	for _, cookie := range req.Cookies() {
		assert.True(t, strings.HasPrefix(cookie.Value, "current-"))
	}
	login := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/login", `{"email":"user@example.com","password":"password123"}`)
	require.Equal(t, http.StatusOK, login.Code, login.Body.String())
	assertMigrationSession(t, jar, login)
}

func TestAuthCookieMigration_PreviousDomains(t *testing.T) {
	for _, tc := range []struct {
		name    string
		domains string
		removed bool
	}{
		{"disabled by default", "", false},
		{"current domain excluded", "api.cashus.online,.API.CASHUS.ONLINE,..api.cashus.online, ,", false},
		{"multiple previous domains", ".CASHUS.ONLINE, auth.api.cashus.online, .API.CASHUS.ONLINE, ,", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			router, jar, _ := migrationRouter(t, tc.domains)
			seedMigrationCookies(t, jar, "cashus.online", "old-parent")
			seedMigrationCookies(t, jar, "auth.api.cashus.online", "old-host")
			seedMigrationCookies(t, jar, "api.cashus.online", "current")
			rec := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/login", `{"email":"user@example.com","password":"wrong-password"}`)
			require.Equal(t, http.StatusUnauthorized, rec.Code, rec.Body.String())
			assert.JSONEq(t, `{"title":"Unauthorized","status":401,"detail":"authkit: invalid credentials"}`, rec.Body.String())
			cookies := migrationRequest(jar, http.MethodGet, "/api/v1/auth/refresh", "").Cookies()
			if tc.removed {
				assert.Len(t, rec.Result().Cookies(), 8)
				require.Len(t, cookies, 4)
				for _, cookie := range cookies {
					assert.True(t, strings.HasPrefix(cookie.Value, "current-"))
				}
			} else {
				assert.Empty(t, rec.Result().Cookies())
				assert.Len(t, cookies, 12)
			}
			for _, cookie := range rec.Result().Cookies() {
				assert.NotEqual(t, "api.cashus.online", cookie.Domain)
				assert.Equal(t, -1, cookie.MaxAge)
				assert.True(t, cookie.Secure)
			}
		})
	}
}

func TestAuthCookieMigration_InvalidPreviousDomain(t *testing.T) {
	// net/http drops invalid Domain attributes, which would clear host-only cookies.
	shutdown, err := RegisterRoutes(gin.New(), config.Config{Auth: config.Auth{
		CookieDomain: "api.cashus.online", CookieSecure: true, CookiePreviousDomains: []string{"bad/domain"},
	}, App: config.App{Env: "release"}}, &provider.Services{}, &admin.Services{}, &admin.Repositories{})
	if shutdown != nil {
		shutdown()
	}
	require.ErrorContains(t, err, `invalid previous cookie domain "bad/domain"`)
	assert.NotNil(t, errors.Unwrap(err), "keep the domain validation error in the startup error chain")
}

func TestAuthCookieMigration_Refresh(t *testing.T) {
	router, jar, _ := migrationRouter(t, "cashus.online")
	login := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/login", `{"email":"user@example.com","password":"password123"}`)
	require.Equal(t, http.StatusOK, login.Code, login.Body.String())
	seedMigrationCookies(t, jar, "cashus.online", "old")
	// Keep the old refresh token valid so this tests successful refresh, not re-login.
	for _, cookie := range login.Result().Cookies() {
		if cookie.Name == "refresh_token" {
			cookie.Domain = "cashus.online"
			jar.SetCookies(migrationURL("/api/v1/auth/refresh"), []*http.Cookie{cookie})
		}
	}
	rec := migrationServe(router, jar, http.MethodPut, "/api/v1/auth/refresh", "")
	require.Equal(t, http.StatusOK, rec.Code, rec.Body.String())
	assertMigrationSession(t, jar, rec)
}

func TestAuthCookieMigration_Verification(t *testing.T) {
	mail := &migrationMail{}
	router, jar, _ := migrationRouter(t, "cashus.online", func(cfg *authkit.Config, deps *authkit.Deps) {
		cfg.VerificationURL = "https://cashus.online/verify"
		deps.Mail = mail
	})
	link, err := url.Parse(mail.verification)
	require.NoError(t, err)
	require.NotEmpty(t, link.Query().Get("token"))
	seedMigrationCookies(t, jar, "cashus.online", "old")
	rec := migrationServe(router, jar, http.MethodGet, "/api/v1/auth/verify-registration?"+link.RawQuery, "")
	require.Equal(t, http.StatusOK, rec.Code, rec.Body.String())
	assertMigrationSession(t, jar, rec)
}

func TestAuthCookieMigration_PasswordReset(t *testing.T) {
	mail := &migrationMail{}
	router, jar, _ := migrationRouter(t, "cashus.online", func(_ *authkit.Config, deps *authkit.Deps) { deps.Mail = mail })
	sent := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/password-reset", `{"email":"user@example.com"}`)
	require.Equal(t, http.StatusCreated, sent.Code, sent.Body.String())
	link, err := url.Parse(mail.reset)
	require.NoError(t, err)
	token := link.Query().Get("token")
	require.NotEmpty(t, token)
	seedMigrationCookies(t, jar, "cashus.online", "old")
	rec := migrationServe(router, jar, http.MethodPatch, "/api/v1/auth/reset-password", `{"token":"`+token+`","password":"new-password123","passwordConfirmation":"new-password123"}`)
	require.Equal(t, http.StatusOK, rec.Code, rec.Body.String())
	assertMigrationSession(t, jar, rec)
}

func TestAuthCookieMigration_OAuthCallback(t *testing.T) {
	router, jar, _ := migrationRouter(t, "cashus.online", func(_ *authkit.Config, deps *authkit.Deps) {
		deps.Providers = []authkit.ProviderConfig{{Provider: &faux.Provider{}, Trusted: true}}
	})
	redirect := migrationServe(router, jar, http.MethodGet, "/api/v1/auth/faux", "")
	require.Equal(t, http.StatusTemporaryRedirect, redirect.Code, redirect.Body.String())
	link, err := url.Parse(redirect.Header().Get("Location"))
	require.NoError(t, err)
	state := link.Query().Get("state")
	require.NotEmpty(t, state)
	seedMigrationCookies(t, jar, "cashus.online", "old")
	rec := migrationServe(router, jar, http.MethodGet, "/api/v1/auth/faux/callback?code=valid-code&state="+url.QueryEscape(state), "")
	require.Equal(t, http.StatusOK, rec.Code, rec.Body.String())
	assertMigrationSession(t, jar, rec)
}

// Capture links at the mail boundary, without replacing AuthKit operations.
type migrationMail struct{ verification, reset string }

func (m *migrationMail) SendVerification(_ context.Context, _, _, link string) error {
	m.verification = link
	return nil
}
func (m *migrationMail) SendPasswordReset(_ context.Context, _, _, link string) error {
	m.reset = link
	return nil
}

func TestAuthCookieMigration_Logout(t *testing.T) {
	sessions := &migrationSessions{}
	router, jar, _ := migrationRouter(t, "cashus.online", func(_ *authkit.Config, deps *authkit.Deps) { deps.Sessions = sessions })
	login := migrationServe(router, jar, http.MethodPost, "/api/v1/auth/login", `{"email":"user@example.com","password":"password123"}`)
	require.Equal(t, http.StatusOK, login.Code, login.Body.String())
	// Add old cookies after current ones; authorization still uses the current session.
	seedMigrationCookies(t, jar, "cashus.online", "old")
	req := migrationRequest(jar, http.MethodDelete, "/api/v1/auth/logout", "")
	csrf, err := req.Cookie("csrf_token")
	require.NoError(t, err)
	// Missing CSRF must still reject logout and must not clear cookies.
	rejected := httptest.NewRecorder()
	router.ServeHTTP(rejected, req)
	require.Equal(t, http.StatusForbidden, rejected.Code, rejected.Body.String())
	assert.Empty(t, rejected.Result().Cookies())
	assert.False(t, sessions.deleted)

	req = migrationRequest(jar, http.MethodDelete, "/api/v1/auth/logout", "")
	req.Header.Set("X-CSRF-Token", csrf.Value)
	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, req)
	require.Equal(t, http.StatusNoContent, rec.Code, rec.Body.String())
	jar.SetCookies(req.URL, rec.Result().Cookies())
	assert.True(t, sessions.deleted, "logout revokes the authorized session")
	assert.Len(t, rec.Result().Cookies(), 8)
	assert.Empty(t, jar.Cookies(migrationURL("/api/v1/auth/refresh")))
}

// AuthKit's in-memory test store uses non-UUID IDs; this boundary fixture
// supplies the UUID session IDs required by the application's HTTP resolver.
type migrationSessions struct {
	session authkit.Session
	deleted bool
}

func (s *migrationSessions) Create(_ context.Context, userID string) (authkit.Session, error) {
	s.session = authkit.Session{ID: "550e8400-e29b-41d4-a716-446655440000", UserID: userID}
	return s.session, nil
}

func (s *migrationSessions) GetByID(_ context.Context, id string) (authkit.Session, error) {
	if s.deleted || id != s.session.ID {
		return authkit.Session{}, authkit.ErrSessionNotFound
	}
	return s.session, nil
}

func (s *migrationSessions) Delete(_ context.Context, _ string) error { s.deleted = true; return nil }
func (s *migrationSessions) Touch(_ context.Context, _ string) error  { return nil }

func migrationRouter(t *testing.T, previousDomains string, opts ...authkittest.Option) (*gin.Engine, http.CookieJar, *authgin.CookieTransport) {
	t.Helper()
	t.Setenv("AUTH_COOKIE_DOMAIN", "api.cashus.online")
	t.Setenv("AUTH_COOKIE_PREVIOUS_DOMAINS", previousDomains)
	t.Setenv("AUTH_COOKIE_SECURE", "true")
	var authCfg config.Auth
	require.NoError(t, envconfig.Process("AUTH", &authCfg))
	options := append([]authkittest.Option{func(cfg *authkit.Config, _ *authkit.Deps) { cfg.VerificationURL = "" }}, opts...)
	kit := authkittest.NewKit(options...)
	t.Cleanup(func() { assert.NoError(t, kit.Shutdown()) })
	_, err := kit.Register(t.Context(), "user@example.com", "password123", "")
	require.NoError(t, err)
	logger.Init("cookie-migration-test")
	router := gin.New()
	shutdown, err := RegisterRoutes(router, config.Config{Auth: authCfg, App: config.App{Env: "release"}}, &provider.Services{AuthKit: kit}, &admin.Services{}, &admin.Repositories{})
	require.NoError(t, err)
	t.Cleanup(shutdown)
	jar, err := cookiejar.New(&cookiejar.Options{PublicSuffixList: publicsuffix.List})
	require.NoError(t, err)
	transport, err := authgin.NewCookieTransport(authgin.CookieConfig{Domain: authCfg.CookieDomain, Secure: true})
	require.NoError(t, err)
	return router, jar, transport
}

func seedMigrationCookies(t *testing.T, jar http.CookieJar, domain, value string) {
	t.Helper()
	transport, err := authgin.NewCookieTransport(authgin.CookieConfig{Domain: domain, Secure: true, SameSite: http.SameSiteStrictMode, AccessTTL: time.Hour, RefreshTTL: time.Hour})
	require.NoError(t, err)
	rec := httptest.NewRecorder()
	transport.SetTokens(rec, value+"-access", value+"-refresh", value+"-fingerprint")
	transport.SetCSRFCookie(rec, value+"-csrf")
	jar.SetCookies(migrationURL("/api/v1/auth/login"), rec.Result().Cookies())
}

func migrationURL(path string) *url.URL {
	path, query, _ := strings.Cut(path, "?")
	return &url.URL{Scheme: "https", Host: "auth.api.cashus.online", Path: path, RawQuery: query}
}

func migrationRequest(jar http.CookieJar, method, path, body string) *http.Request {
	req := httptest.NewRequest(method, migrationURL(path).String(), strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	for _, cookie := range jar.Cookies(req.URL) {
		req.AddCookie(cookie)
	}
	return req
}

func migrationServe(router http.Handler, jar http.CookieJar, method, path, body string) *httptest.ResponseRecorder {
	req := migrationRequest(jar, method, path, body)
	rec := httptest.NewRecorder()
	router.ServeHTTP(rec, req)
	jar.SetCookies(req.URL, rec.Result().Cookies())
	return rec
}

func assertMigrationSession(t *testing.T, jar http.CookieJar, rec *httptest.ResponseRecorder) {
	t.Helper()
	want := map[string]string{}
	paths := map[string]string{"access_token": "/api", "refresh_token": "/api/v1/auth", "__Secure-Fgp": "/api", "csrf_token": "/api"}
	deleted := map[string]bool{}
	for _, cookie := range rec.Result().Cookies() {
		assert.Equal(t, paths[cookie.Name], cookie.Path)
		assert.NoError(t, cookie.Valid())
		assert.True(t, cookie.Secure)
		assert.Equal(t, http.SameSiteStrictMode, cookie.SameSite)
		assert.Equal(t, cookie.Name != "csrf_token", cookie.HttpOnly)
		if cookie.Domain == "cashus.online" {
			assert.Equal(t, -1, cookie.MaxAge)
			deleted[cookie.Name] = true
		} else if cookie.Domain == "api.cashus.online" && cookie.MaxAge >= 0 {
			want[cookie.Name] = cookie.Value
		}
	}
	assert.Len(t, deleted, 4, "expire all four parent-domain cookies")
	require.Len(t, want, 4)
	req := migrationRequest(jar, http.MethodGet, "/api/v1/auth/refresh", "")
	assert.Len(t, req.Cookies(), 4, "only current-domain cookies remain")
	for name, value := range want {
		cookie, err := req.Cookie(name)
		require.NoError(t, err)
		assert.Equal(t, value, cookie.Value, name)
	}
	// Parent-domain copies must also disappear outside the new cookie domain.
	sibling := &url.URL{Scheme: "https", Host: "cashus.online", Path: "/api/v1/auth/refresh"}
	assert.Empty(t, jar.Cookies(sibling))
	assert.Len(t, jar.Cookies(migrationURL("/api/v1/profile")), 3, "refresh stays on its auth path")
}
