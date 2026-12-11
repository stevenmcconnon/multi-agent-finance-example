package main

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"github.com/golang-jwt/jwt/v5"
)

// identity is who a verified token speaks for; the tenant is always org.
type identity struct {
	Org    string
	Sub    string // the human
	Actor  string // the agent acting for the human
	Scopes []string
}

// claims is the JSON Web Token (JWT) payload this resource server requires.
type claims struct {
	Org   string `json:"org"`
	Scope string `json:"scope"`
	// Act is the RFC 8693 actor claim: present only on exchanged, delegated tokens.
	Act *struct {
		Sub string `json:"sub"`
	} `json:"act"`
	jwt.RegisteredClaims
}

func verifyToken(cfg config, raw string) (identity, error) {
	var c claims
	_, err := jwt.ParseWithClaims(raw, &c,
		func(*jwt.Token) (any, error) { return []byte(cfg.secret), nil },
		// Pinning the algorithm refuses "none" and any key-confusion downgrade.
		jwt.WithValidMethods([]string{"HS256"}),
		jwt.WithIssuer(cfg.issuer),
		jwt.WithAudience(cfg.resource),
		jwt.WithExpirationRequired(),
	)
	if err != nil {
		return identity{}, err
	}
	switch {
	case c.Subject == "":
		return identity{}, errors.New("token has no sub claim")
	case c.Org == "":
		return identity{}, errors.New("token has no org claim")
	case c.Act == nil || c.Act.Sub == "":
		// A user's session token passed through has no actor; only delegated tokens are accepted.
		return identity{}, errors.New("token has no act.sub claim: not a delegated token")
	}
	return identity{Org: c.Org, Sub: c.Subject, Actor: c.Act.Sub, Scopes: strings.Fields(c.Scope)}, nil
}

type identityKey struct{}

// requireScope verifies the bearer token and the route's scope before calling next.
func requireScope(cfg config, scope string, next func(http.ResponseWriter, *http.Request, identity)) http.HandlerFunc {
	metadata := cfg.resource + "/.well-known/oauth-protected-resource"
	return func(w http.ResponseWriter, r *http.Request) {
		// RFC 9110 makes the authorization scheme name case-insensitive.
		scheme, raw, _ := strings.Cut(r.Header.Get("Authorization"), " ")
		if !strings.EqualFold(scheme, "Bearer") || raw == "" {
			w.Header().Set("WWW-Authenticate", fmt.Sprintf(`Bearer error="invalid_token", resource_metadata="%s"`, metadata))
			writeError(w, http.StatusUnauthorized, "invalid_token", "missing bearer token")
			return
		}
		id, err := verifyToken(cfg, raw)
		if err != nil {
			w.Header().Set("WWW-Authenticate", fmt.Sprintf(`Bearer error="invalid_token", resource_metadata="%s"`, metadata))
			writeError(w, http.StatusUnauthorized, "invalid_token", err.Error())
			return
		}
		// Hand the verified identity to the request logger; it is never set from an unverified token.
		if logged, ok := r.Context().Value(identityKey{}).(*identity); ok {
			*logged = id
		}
		if !slices.Contains(id.Scopes, scope) {
			w.Header().Set("WWW-Authenticate", fmt.Sprintf(`Bearer error="insufficient_scope", scope="%s", resource_metadata="%s"`, scope, metadata))
			writeError(w, http.StatusForbidden, "insufficient_scope", "required scope: "+scope)
			return
		}
		next(w, r, id)
	}
}

// withIdentitySlot gives requireScope a place to record the identity for the request log.
func withIdentitySlot(r *http.Request) (*http.Request, *identity) {
	id := &identity{}
	return r.WithContext(context.WithValue(r.Context(), identityKey{}, id)), id
}
