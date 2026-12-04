package provider

import (
	"fmt"
	"net/http"
	"strings"

	"github.com/itsLeonB/cashback/internal/core/config"
	"github.com/itsLeonB/go-authkit/authgin"
)

func ProvideAuthCookieTransports(authCfg config.Auth) (*authgin.CookieTransport, []*authgin.CookieTransport, error) {
	cookieCfg := authgin.CookieConfig{
		Domain:     authCfg.CookieDomain,
		Secure:     authCfg.CookieSecure,
		SameSite:   authCfg.ParsedSameSite(),
		AccessTTL:  authCfg.TokenDuration,
		RefreshTTL: authCfg.RefreshTokenDuration,
	}
	transport, err := authgin.NewCookieTransport(cookieCfg)
	if err != nil {
		return nil, nil, fmt.Errorf("create current auth cookie transport for domain %q: %w", cookieCfg.Domain, err)
	}

	var previousTransports []*authgin.CookieTransport
	currentDomain := strings.ToLower(strings.TrimLeft(strings.TrimSpace(cookieCfg.Domain), "."))
	for _, domain := range authCfg.CookiePreviousDomains {
		domain = strings.ToLower(strings.TrimLeft(strings.TrimSpace(domain), "."))
		if domain == "" || domain == currentDomain {
			continue
		}
		// Invalid domains make net/http omit Domain, risking host-only cookies.
		if err := (&http.Cookie{Name: "domain", Domain: domain}).Valid(); err != nil { // #nosec G124 -- Validates the domain only; this cookie is never sent.
			return nil, nil, fmt.Errorf("invalid previous cookie domain %q: %w", domain, err)
		}
		previousCfg := cookieCfg
		previousCfg.Domain = domain
		previous, err := authgin.NewCookieTransport(previousCfg)
		if err != nil {
			return nil, nil, fmt.Errorf("create previous auth cookie transport for domain %q: %w", domain, err)
		}
		previousTransports = append(previousTransports, previous)
	}

	return transport, previousTransports, nil
}
