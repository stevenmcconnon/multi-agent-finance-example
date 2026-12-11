// Journal entries over HTTP: draft then post, invalid bodies, tenant isolation, list filters.

package main

import (
	"net/http/httptest"
	"strings"
	"testing"
)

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
