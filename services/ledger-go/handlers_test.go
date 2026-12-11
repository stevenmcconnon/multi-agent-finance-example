package main

import (
	"bytes"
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

func TestDraftThenPost(t *testing.T) {
	h := newTestHandler()
	alice, bob := mint(t, "acme", "alice", allScopes), mint(t, "acme", "bob", allScopes)

	draft := expect(t, call(h, "POST", "/v1/entries", alice, draftBody), 201, "")
	if draft["status"] != "draft" || draft["org"] != "acme" || draft["prepared_by"] != "alice" ||
		draft["prepared_via"] != "agent:close" || draft["approved_by"] != "" {
		t.Fatalf("draft: %v", draft)
	}

	// Idempotent draft: a replay by anyone returns the stored entry and keeps the first preparer.
	replay := expect(t, call(h, "POST", "/v1/entries", bob, draftBody), 200, "")
	if replay["prepared_by"] != "alice" {
		t.Fatalf("replay changed the preparer: %v", replay)
	}
	expect(t, call(h, "POST", "/v1/entries", alice, strings.Replace(draftBody, "2026-11", "2026-10", 1)), 409, "id_conflict")

	lower := httptest.NewRequest("GET", "/v1/entries", nil)
	lower.Header.Set("Authorization", "bearer "+alice)
	lowerRec := httptest.NewRecorder()
	h.ServeHTTP(lowerRec, lower)
	expect(t, lowerRec, 200, "")

	// Separation of duties is a business rule, so it carries no WWW-Authenticate challenge.
	own := call(h, "POST", "/v1/entries/je_1/post", alice, "")
	expect(t, own, 403, "separation_of_duties")
	if own.Header().Get("WWW-Authenticate") != "" {
		t.Fatal("separation_of_duties must not send WWW-Authenticate")
	}

	posted := expect(t, call(h, "POST", "/v1/entries/je_1/post", bob, ""), 200, "")
	if posted["status"] != "posted" || posted["approved_by"] != "bob" || posted["approved_via"] != "agent:close" {
		t.Fatalf("posted: %v", posted)
	}
	// Idempotent post: a second approver gets the stored entry and the first approver stays.
	again := expect(t, call(h, "POST", "/v1/entries/je_1/post", mint(t, "acme", "carol", allScopes), ""), 200, "")
	if again["approved_by"] != "bob" {
		t.Fatalf("second post changed the approver: %v", again)
	}
	// Already posted is answered before separation of duties, so the preparer's retry is safe too.
	expect(t, call(h, "POST", "/v1/entries/je_1/post", alice, ""), 200, "")
	expect(t, call(h, "POST", "/v1/entries/je_missing/post", bob, ""), 404, "not_found")
}

func TestInvalidBodies(t *testing.T) {
	h := newTestHandler()
	alice := mint(t, "acme", "alice", allScopes)
	bodies := map[string]string{
		"unbalanced":       strings.Replace(draftBody, `"debit_cents":3500`, `"debit_cents":3400`, 1),
		"fractional cents": strings.Replace(draftBody, `"debit_cents":3500`, `"debit_cents":35.5`, 1),
		"unknown field":    strings.Replace(draftBody, `"id":"je_1"`, `"id":"je_1","org":"other"`, 1),
		"not JSON":         "{",
		"trailing data":    draftBody + `{"id":"je_2"}`,
		"trailing garbage": draftBody + "}",
	}
	for name, body := range bodies {
		t.Run(name, func(t *testing.T) {
			expect(t, call(h, "POST", "/v1/entries", alice, body), 422, "invalid_entry")
		})
	}
	big := `{"memo":"` + strings.Repeat("x", maxBodyBytes) + `"}`
	expect(t, call(h, "POST", "/v1/entries", alice, big), 413, "body_too_large")
}

func TestTenantIsolation(t *testing.T) {
	h := newTestHandler()
	expect(t, call(h, "POST", "/v1/entries", mint(t, "acme", "alice", allScopes), draftBody), 201, "")

	other := mint(t, "globex", "mallory", allScopes)
	list := expect(t, call(h, "GET", "/v1/entries", other, ""), 200, "")
	if len(list["entries"].([]any)) != 0 {
		t.Fatalf("org globex sees org acme's entries: %v", list)
	}
	expect(t, call(h, "POST", "/v1/entries/je_1/post", other, ""), 404, "not_found")

	// The same id in another org is a separate entry, not a conflict.
	expect(t, call(h, "POST", "/v1/entries", other, strings.Replace(draftBody, "2026-11", "2026-10", 1)), 201, "")
	mine := expect(t, call(h, "GET", "/v1/entries", mint(t, "acme", "bob", allScopes), ""), 200, "")
	if entries := mine["entries"].([]any); len(entries) != 1 || entries[0].(map[string]any)["period"] != "2026-11" {
		t.Fatalf("org acme's entry changed: %v", mine)
	}
}

func TestListFiltersAndSorts(t *testing.T) {
	h := newTestHandler()
	alice := mint(t, "acme", "alice", allScopes)
	for _, body := range []string{
		strings.Replace(draftBody, "je_1", "je_b", 1),
		strings.Replace(draftBody, "je_1", "je_a", 1),
		strings.Replace(strings.Replace(draftBody, "je_1", "je_c", 1), "2026-11", "2026-10", 1),
	} {
		expect(t, call(h, "POST", "/v1/entries", alice, body), 201, "")
	}
	list := expect(t, call(h, "GET", "/v1/entries?entity=acme-us&period=2026-11", alice, ""), 200, "")
	entries := list["entries"].([]any)
	if len(entries) != 2 || entries[0].(map[string]any)["id"] != "je_a" || entries[1].(map[string]any)["id"] != "je_b" {
		t.Fatalf("list: %v", list)
	}
}

func TestClosePeriod(t *testing.T) {
	h := newTestHandler()
	alice, bob := mint(t, "acme", "alice", allScopes), mint(t, "acme", "bob", allScopes)
	const closePath = "/v1/periods/acme-us/2026-11/close"

	expect(t, call(h, "POST", "/v1/entries", alice, draftBody), 201, "")
	open := expect(t, call(h, "POST", closePath, bob, ""), 409, "open_drafts")
	if !strings.Contains(open["detail"].(string), "je_1") {
		t.Fatalf("open_drafts detail does not list the id: %v", open)
	}

	expect(t, call(h, "POST", "/v1/entries/je_1/post", bob, ""), 200, "")
	closed := expect(t, call(h, "POST", closePath, bob, ""), 200, "")
	if closed["status"] != "closed" || closed["entity"] != "acme-us" || closed["period"] != "2026-11" {
		t.Fatalf("close: %v", closed)
	}
	expect(t, call(h, "POST", closePath, bob, ""), 200, "")

	// Only a new entry is refused; a retry of a stored one stays safe after the close.
	expect(t, call(h, "POST", "/v1/entries", alice, strings.Replace(draftBody, "je_1", "je_2", 1)), 409, "period_closed")
	retry := expect(t, call(h, "POST", "/v1/entries", alice, draftBody), 200, "")
	if retry["status"] != "posted" || retry["approved_by"] != "bob" {
		t.Fatalf("draft retry after the close: %v", retry)
	}
	expect(t, call(h, "POST", "/v1/entries", alice, strings.Replace(draftBody, "3500", "3600", 2)), 409, "id_conflict")
	for _, token := range []string{alice, bob, mint(t, "acme", "carol", allScopes)} {
		again := expect(t, call(h, "POST", "/v1/entries/je_1/post", token, ""), 200, "")
		if again["approved_by"] != "bob" {
			t.Fatalf("post retry after the close: %v", again)
		}
	}

	// The close is scoped to one org, entity and period.
	expect(t, call(h, "POST", "/v1/entries", mint(t, "globex", "mallory", allScopes), draftBody), 201, "")
	expect(t, call(h, "POST", "/v1/periods/acme-us/2026-1/close", bob, ""), 422, "invalid_period")
}

func TestRequestLogNamesTheCallerAndNeverTheToken(t *testing.T) {
	var logs bytes.Buffer
	h := newHandler(testCfg, NewStore(12), slog.New(slog.NewJSONHandler(&logs, nil)))
	token := mint(t, "acme", "alice", allScopes)
	call(h, "GET", "/v1/entries?period=2026-11", token, "")

	var line map[string]any
	if err := json.Unmarshal(logs.Bytes(), &line); err != nil {
		t.Fatalf("want one JSON log line, got %q", logs.String())
	}
	if line["method"] != "GET" || line["path"] != "/v1/entries" || line["status"] != float64(200) ||
		line["org"] != "acme" || line["sub"] != "alice" || line["actor"] != "agent:close" {
		t.Fatalf("log line: %v", line)
	}
	if strings.Contains(logs.String(), token) {
		t.Fatal("the token was logged")
	}
}

func TestTraceIDIsTakenOnlyFromAWellFormedTraceparent(t *testing.T) {
	const id = "4bf92f3577b34da6a3ce929d0e0e4736"
	good := "00-" + id + "-00f067aa0ba902b7-01"
	for header, want := range map[string]string{
		good:                             id,
		"":                               "",
		"00-" + id + "-00f067aa0ba902b7": "", // no flags
		"00-" + strings.ToUpper(id) + "-00f067aa0ba902b7-01":     "", // uppercase hex
		"00-" + id + "-00f067aa0ba902b7-0g":                      "", // not hex
		"00_" + id + "-00f067aa0ba902b7-01":                      "", // wrong separator
		"00-" + strings.Repeat("0", 32) + "-00f067aa0ba902b7-01": "", // all-zero trace id
		"00-" + id + "-" + strings.Repeat("0", 16) + "-01":       "", // all-zero span id
		"ff-" + id + "-00f067aa0ba902b7-01":                      "", // version ff is invalid
		good + "-extra":                                          "", // not 55 characters
	} {
		if got := traceID(header); got != want {
			t.Errorf("traceID(%q) = %q, want %q", header, got, want)
		}
	}
}

func TestRequestLogCarriesTheTraceID(t *testing.T) {
	var logs bytes.Buffer
	h := newHandler(testCfg, NewStore(12), slog.New(slog.NewJSONHandler(&logs, nil)))
	req := httptest.NewRequest("GET", "/healthz", nil)
	req.Header.Set("traceparent", "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01")
	h.ServeHTTP(httptest.NewRecorder(), req)
	if !strings.Contains(logs.String(), `"trace_id":"4bf92f3577b34da6a3ce929d0e0e4736"`) {
		t.Fatalf("log line: %s", logs.String())
	}
	logs.Reset()
	h.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest("GET", "/healthz", nil))
	if strings.Contains(logs.String(), "trace_id") {
		t.Fatalf("a request without a traceparent logged a trace id: %s", logs.String())
	}
}

func TestYearEndCloseOverHTTP(t *testing.T) {
	h := newTestHandler()
	alice, bob := mint(t, "acme", "alice", "ledger:draft"), mint(t, "acme", "bob", "ledger:post")
	body := `{"id":"je_1","entity":"acme-us","period":"2026-12","memo":"m","source":"s","lines":[` +
		`{"account":"6900","debit_cents":3500},{"account":"1000","credit_cents":3500}]}`
	expect(t, call(h, "POST", "/v1/entries", alice, body), 201, "")
	expect(t, call(h, "POST", "/v1/entries/je_1/post", bob, ""), 200, "")
	expect(t, call(h, "POST", "/v1/periods/acme-us/2026-12/close", bob, ""), 409, "year_end_closing_required")
}
