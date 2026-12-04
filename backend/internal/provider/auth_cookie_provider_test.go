package provider

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/itsLeonB/go-authkit/authgin"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/require"
)

func TestProvideAuthCookieTransportsSecurity(t *testing.T) {
	for _, tt := range []struct {
		name     string
		secure   bool
		sameSite string
		wantSite http.SameSite
	}{
		{name: "strict", secure: true, sameSite: "strict", wantSite: http.SameSiteStrictMode},
		{name: "lax", secure: true, sameSite: "lax", wantSite: http.SameSiteLaxMode},
		{name: "cross site", secure: true, sameSite: "none", wantSite: http.SameSiteNoneMode},
		{name: "local HTTP", sameSite: "strict", wantSite: http.SameSiteStrictMode},
	} {
		t.Run(tt.name, func(t *testing.T) {
			current, previous, err := ProvideAuthCookieTransports(config.Auth{
				CookieDomain: "api.cashus.online", CookiePreviousDomains: []string{"", ".API.CASHUS.ONLINE", " .CASHUS.ONLINE "},
				CookieSecure: tt.secure, CookieSameSite: tt.sameSite,
				TokenDuration: time.Hour, RefreshTokenDuration: 24 * time.Hour,
			})
			require.NoError(t, err)
			require.Len(t, previous, 1)
			for _, transport := range []struct {
				value  *authgin.CookieTransport
				domain string
			}{{current, "api.cashus.online"}, {previous[0], "cashus.online"}} {
				for _, clear := range []bool{false, true} {
					rec := httptest.NewRecorder()
					if clear {
						transport.value.ClearTokens(rec)
					} else {
						transport.value.SetTokens(rec, "access", "refresh", "fingerprint")
						transport.value.SetCSRFCookie(rec, "csrf")
					}
					cookies := rec.Result().Cookies()
					require.Len(t, cookies, 4)
					for _, cookie := range cookies {
						assert.NoError(t, cookie.Valid())
						assert.Equal(t, transport.domain, cookie.Domain)
						assert.Equal(t, tt.secure || clear && cookie.Name == "__Secure-Fgp", cookie.Secure)
						assert.Equal(t, cookie.Name != "csrf_token", cookie.HttpOnly)
						assert.Equal(t, tt.wantSite, cookie.SameSite)
						if clear {
							assert.Equal(t, -1, cookie.MaxAge)
						}
					}
				}
			}
		})
	}
}

func TestProvideAuthCookieTransportsRejectsInvalidConfiguration(t *testing.T) {
	for _, tt := range []struct {
		name string
		cfg  config.Auth
	}{
		{name: "invalid previous domain", cfg: config.Auth{CookieSecure: true, CookiePreviousDomains: []string{"bad/domain"}}},
		{name: "insecure cross site", cfg: config.Auth{CookieSameSite: "none"}},
	} {
		t.Run(tt.name, func(t *testing.T) {
			current, previous, err := ProvideAuthCookieTransports(tt.cfg)
			assert.Error(t, err)
			assert.Nil(t, current)
			assert.Nil(t, previous)
		})
	}
}
