// Token validation over HTTP: public routes, every refused token, audience forms and scope.

package main

import (
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

func TestPublicRoutes(t *testing.T) {
	h := newTestHandler()
	if body := expect(t, call(h, "GET", "/healthz", "", ""), 200, ""); body["ok"] != true {
		t.Fatalf("healthz: %v", body)
	}
	body := expect(t, call(h, "GET", "/.well-known/oauth-protected-resource", "", ""), 200, "")
	if body["resource"] != testCfg.resource || body["authorization_servers"].([]any)[0] != testCfg.issuer {
		t.Fatalf("metadata: %v", body)
	}
}

func TestTokenRefusals(t *testing.T) {
	edited := func(edit func(jwt.MapClaims)) string {
		c := validClaims("acme", "alice", allScopes)
		edit(c)
		return sign(t, c)
	}
	wrongKey, err := jwt.NewWithClaims(jwt.SigningMethodHS256, validClaims("acme", "alice", allScopes)).SignedString([]byte("other-secret"))
	if err != nil {
		t.Fatal(err)
	}
	algNone, err := jwt.NewWithClaims(jwt.SigningMethodNone, validClaims("acme", "alice", allScopes)).SignedString(jwt.UnsafeAllowNoneSignatureType)
	if err != nil {
		t.Fatal(err)
	}
	algHS512, err := jwt.NewWithClaims(jwt.SigningMethodHS512, validClaims("acme", "alice", allScopes)).SignedString([]byte(testCfg.secret))
	if err != nil {
		t.Fatal(err)
	}

	tokens := map[string]string{
		"missing":        "",
		"not a token":    "garbage",
		"bad signature":  wrongKey,
		"alg none":       algNone,
		"alg HS512":      algHS512,
		"expired":        edited(func(c jwt.MapClaims) { c["exp"] = time.Now().Add(-time.Minute).Unix() }),
		"no exp":         edited(func(c jwt.MapClaims) { delete(c, "exp") }),
		"wrong audience": edited(func(c jwt.MapClaims) { c["aud"] = "http://other.test" }),
		"wrong issuer":   edited(func(c jwt.MapClaims) { c["iss"] = "someone-else" }),
		"no act claim":   edited(func(c jwt.MapClaims) { delete(c, "act") }),
		"empty act.sub":  edited(func(c jwt.MapClaims) { c["act"] = map[string]any{"sub": ""} }),
		"no sub":         edited(func(c jwt.MapClaims) { delete(c, "sub") }),
		"no org":         edited(func(c jwt.MapClaims) { delete(c, "org") }),
	}
	h := newTestHandler()
	for name, token := range tokens {
		t.Run(name, func(t *testing.T) {
			rec := call(h, "GET", "/v1/entries", token, "")
			expect(t, rec, 401, "invalid_token")
			if got := rec.Header().Get("WWW-Authenticate"); got != `Bearer error="invalid_token", `+metadata {
				t.Fatalf("WWW-Authenticate: %s", got)
			}
		})
	}
}

func TestAudienceMayBeAnArray(t *testing.T) {
	c := validClaims("acme", "alice", allScopes)
	c["aud"] = []string{"http://other.test", testCfg.resource}
	expect(t, call(newTestHandler(), "GET", "/v1/entries", sign(t, c), ""), 200, "")
}

func TestInsufficientScope(t *testing.T) {
	rec := call(newTestHandler(), "POST", "/v1/entries", mint(t, "acme", "alice", "ledger:read"), draftBody)
	body := expect(t, rec, 403, "insufficient_scope")
	if body["detail"] != "required scope: ledger:draft" {
		t.Fatalf("detail: %v", body["detail"])
	}
	want := `Bearer error="insufficient_scope", scope="ledger:draft", ` + metadata
	if got := rec.Header().Get("WWW-Authenticate"); got != want {
		t.Fatalf("WWW-Authenticate: %s", got)
	}
}
