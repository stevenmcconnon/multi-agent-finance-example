// Period closure over HTTP: open drafts, retries after the close, and the year-end rule.

package main

import (
	"strings"
	"testing"
)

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

func TestYearEndCloseOverHTTP(t *testing.T) {
	h := newTestHandler()
	alice, bob := mint(t, "acme", "alice", "ledger:draft"), mint(t, "acme", "bob", "ledger:post")
	body := `{"id":"je_1","entity":"acme-us","period":"2026-12","memo":"m","source":"s","lines":[` +
		`{"account":"6900","debit_cents":3500},{"account":"1000","credit_cents":3500}]}`
	expect(t, call(h, "POST", "/v1/entries", alice, body), 201, "")
	expect(t, call(h, "POST", "/v1/entries/je_1/post", bob, ""), 200, "")
	expect(t, call(h, "POST", "/v1/periods/acme-us/2026-12/close", bob, ""), 409, "year_end_closing_required")
}
