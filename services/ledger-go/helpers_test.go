// Shared test wiring: the config, token minting, request calls and the status/error check.

package main

import (
	"encoding/json"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

var testCfg = config{resource: "http://ledger.test", secret: "test-secret", issuer: "test-issuer"}

const (
	allScopes = "ledger:read ledger:draft ledger:post"
	metadata  = `resource_metadata="http://ledger.test/.well-known/oauth-protected-resource"`
	draftBody = `{"id":"je_1","entity":"acme-us","period":"2026-11","memo":"bank fee","source":"bank_fee:1",
		"lines":[{"account":"6900","debit_cents":3500,"credit_cents":0},{"account":"1000","debit_cents":0,"credit_cents":3500}]}`
)

func newTestHandler() http.Handler {
	return newHandler(testCfg, NewStore(12), slog.New(slog.DiscardHandler))
}

func validClaims(org, sub, scope string) jwt.MapClaims {
	return jwt.MapClaims{
		"iss": testCfg.issuer, "aud": testCfg.resource, "exp": time.Now().Add(time.Hour).Unix(),
		"sub": sub, "org": org, "scope": scope, "act": map[string]any{"sub": "agent:close"},
	}
}

func sign(t *testing.T, c jwt.MapClaims) string {
	t.Helper()
	token, err := jwt.NewWithClaims(jwt.SigningMethodHS256, c).SignedString([]byte(testCfg.secret))
	if err != nil {
		t.Fatal(err)
	}
	return token
}

func mint(t *testing.T, org, sub, scope string) string {
	t.Helper()
	return sign(t, validClaims(org, sub, scope))
}

func call(h http.Handler, method, path, token, body string) *httptest.ResponseRecorder {
	req := httptest.NewRequest(method, path, strings.NewReader(body))
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	return rec
}

// expect checks the status and, for errors, the error code; it returns the decoded body.
func expect(t *testing.T, rec *httptest.ResponseRecorder, status int, code string) map[string]any {
	t.Helper()
	var body map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatalf("body is not JSON: %v: %s", err, rec.Body)
	}
	got, _ := body["error"].(string)
	if rec.Code != status || got != code {
		t.Fatalf("want %d %q, got %d %s", status, code, rec.Code, rec.Body)
	}
	return body
}
