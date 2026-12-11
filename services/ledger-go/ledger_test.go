package main

import (
	"errors"
	"fmt"
	"math"
	"strings"
	"sync"
	"testing"
)

func balanced(id string) Entry {
	return Entry{
		ID: id, Entity: "acme-us", Period: "2026-11", Memo: "bank fee", Source: "bank_fee:1",
		Lines: []Line{{Account: "6900", DebitCents: 3500}, {Account: "1000", CreditCents: 3500}},
	}
}

func TestValidate(t *testing.T) {
	cases := map[string]struct {
		edit func(*Entry)
		want string // substring of the detail; empty means valid
	}{
		"valid":            {func(*Entry) {}, ""},
		"no id":            {func(e *Entry) { e.ID = "" }, "id is required"},
		"no entity":        {func(e *Entry) { e.Entity = "" }, "entity is required"},
		"month 13":         {func(e *Entry) { e.Period = "2026-13" }, "period"},
		"period with day":  {func(e *Entry) { e.Period = "2026-11-01" }, "period"},
		"one line":         {func(e *Entry) { e.Lines = e.Lines[:1] }, "at least 2 lines"},
		"no account":       {func(e *Entry) { e.Lines[0].Account = "" }, "account is required"},
		"negative cents":   {func(e *Entry) { e.Lines[0].DebitCents = -3500 }, "negative"},
		"debit and credit": {func(e *Entry) { e.Lines[0].CreditCents = 1 }, "exactly one"},
		"zero line":        {func(e *Entry) { e.Lines[0].DebitCents = 0 }, "exactly one"},
		"unbalanced":       {func(e *Entry) { e.Lines[0].DebitCents = 3501 }, "unbalanced"},
		"overflow wraps to balanced": {func(e *Entry) {
			e.Lines = nil
			for _, c := range []int64{math.MaxInt64, math.MaxInt64, 2} {
				e.Lines = append(e.Lines, Line{Account: "6900", DebitCents: c}, Line{Account: "1000", CreditCents: c})
			}
		}, "too large"},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			e := balanced("je_1")
			tc.edit(&e)
			err := validate(e)
			if tc.want == "" {
				if err != nil {
					t.Fatalf("want valid, got %v", err)
				}
				return
			}
			var rule *ruleError
			if !errors.As(err, &rule) || rule.Code != "invalid_entry" || !strings.Contains(rule.Detail, tc.want) {
				t.Fatalf("want invalid_entry containing %q, got %v", tc.want, err)
			}
		})
	}
}

func TestConcurrentPostRecordsExactlyOneApprover(t *testing.T) {
	store := NewStore(12)
	if _, _, err := store.Draft("acme", "alice", "agent:preparer", balanced("je_1")); err != nil {
		t.Fatal(err)
	}

	const approvers = 50
	seen := make([]string, approvers)
	var wg sync.WaitGroup
	for i := range approvers {
		wg.Add(1)
		go func() {
			defer wg.Done()
			e, err := store.Post("acme", "je_1", fmt.Sprintf("approver-%d", i), "agent:approver")
			if err != nil {
				t.Errorf("post %d: %v", i, err)
				return
			}
			seen[i] = e.ApprovedBy
		}()
	}
	wg.Wait()

	stored := store.List("acme", "", "")[0]
	if stored.Status != "posted" || !strings.HasPrefix(stored.ApprovedBy, "approver-") {
		t.Fatalf("stored entry not posted by an approver: %+v", stored)
	}
	for i, got := range seen {
		if got != stored.ApprovedBy {
			t.Fatalf("goroutine %d saw approver %q, stored approver is %q", i, got, stored.ApprovedBy)
		}
	}
}

func yearEntry(id, period, source string, lines ...Line) Entry {
	return Entry{ID: id, Entity: "acme-us", Period: period, Memo: "m", Source: source, Lines: lines}
}

func postAs(t *testing.T, s *Store, e Entry) {
	t.Helper()
	if _, _, err := s.Draft("acme", "alice", "agent:preparer", e); err != nil {
		t.Fatal(err)
	}
	if _, err := s.Post("acme", e.ID, "carol", "agent:controller-desk"); err != nil {
		t.Fatal(err)
	}
}

func wantCode(t *testing.T, err error, code string) {
	t.Helper()
	var rule *ruleError
	if !errors.As(err, &rule) || rule.Code != code {
		t.Fatalf("want %s, got %v", code, err)
	}
}

func TestAccountType(t *testing.T) {
	for account, want := range map[string]string{
		"1000": "asset", "2000": "liability", "3100": "equity", "4000": "revenue", "6900": "expense", "9999": "expense",
	} {
		if got := accountType(account); got != want {
			t.Errorf("%s: got %s want %s", account, got, want)
		}
	}
}

func TestInFiscalYear(t *testing.T) {
	for _, tc := range []struct {
		period, end string
		want        bool
	}{
		{"2026-12", "2026-12", true}, {"2026-01", "2026-12", true}, {"2025-12", "2026-12", false},
		{"2027-01", "2026-12", false}, {"2025-12", "2026-11", true}, {"2025-11", "2026-11", false},
	} {
		if got := inFiscalYear(tc.period, tc.end); got != tc.want {
			t.Errorf("%s in year ending %s: got %v", tc.period, tc.end, got)
		}
	}
}

func TestYearEndCloseNeedsTheClosingEntry(t *testing.T) {
	s := NewStore(12)
	adjust := yearEntry("je_adj", "2026-12", "bank_fee:1", Line{Account: "6900", DebitCents: 3500}, Line{Account: "1000", CreditCents: 3500})
	postAs(t, s, adjust)
	wantCode(t, s.Close("acme", "acme-us", "2026-12"), "year_end_closing_required")
	// Another month of the same year is not the year-end, and another org is untouched.
	if err := s.Close("acme", "acme-us", "2026-11"); err != nil {
		t.Fatal(err)
	}
	if err := s.Close("globex", "acme-us", "2026-12"); err != nil {
		t.Fatal(err)
	}
	// A look-alike that is not sourced as a closing entry does not count.
	closing := yearEntry("je_close", "2026-12", "year_end_closing:2026-12", Line{Account: "6900", CreditCents: 3500}, Line{Account: "3100", DebitCents: 3500})
	if _, _, err := s.Draft("acme", "alice", "agent:preparer", closing); err != nil {
		t.Fatal(err)
	}
	wantCode(t, s.Close("acme", "acme-us", "2026-12"), "open_drafts")
	if _, err := s.Post("acme", "je_close", "carol", "agent:controller-desk"); err != nil {
		t.Fatal(err)
	}
	if err := s.Close("acme", "acme-us", "2026-12"); err != nil {
		t.Fatal(err)
	}
}

func TestAnAdjustmentPostedAfterTheClosingEntryReopensTheAccount(t *testing.T) {
	s := NewStore(12)
	postAs(t, s, yearEntry("je_a", "2026-12", "x", Line{Account: "6900", DebitCents: 5}, Line{Account: "1000", CreditCents: 5}))
	postAs(t, s, yearEntry("je_c", "2026-12", "year_end_closing:2026-12", Line{Account: "6900", CreditCents: 5}, Line{Account: "3100", DebitCents: 5}))
	postAs(t, s, yearEntry("je_late", "2026-12", "x", Line{Account: "6900", DebitCents: 7}, Line{Account: "1000", CreditCents: 7}))
	wantCode(t, s.Close("acme", "acme-us", "2026-12"), "year_end_closing_required")
}

func TestYearEndMonthIsASetting(t *testing.T) {
	s := NewStore(11)
	postAs(t, s, yearEntry("je_a", "2026-11", "x", Line{Account: "6900", DebitCents: 5}, Line{Account: "1000", CreditCents: 5}))
	wantCode(t, s.Close("acme", "acme-us", "2026-11"), "year_end_closing_required")
	if err := s.Close("acme", "acme-us", "2026-12"); err != nil { // an ordinary month for this entity
		t.Fatal(err)
	}
}

func TestAClosingEntryMayTouchOnlyIncomeStatementAndRetainedEarnings(t *testing.T) {
	s := NewStore(12)
	src := "year_end_closing:2026-12"
	// The reviewer's scenario: revenue against cash, closing prefix, nothing to retained earnings.
	forged := yearEntry("je_forged", "2026-12", src, Line{Account: "4000", DebitCents: 100}, Line{Account: "1000", CreditCents: 100})
	_, _, err := s.Draft("acme", "alice", "agent:preparer", forged)
	wantCode(t, err, "invalid_closing_entry")
	other := yearEntry("je_eq", "2026-12", src, Line{Account: "6900", CreditCents: 100}, Line{Account: "3200", DebitCents: 100})
	_, _, err = s.Draft("acme", "alice", "agent:preparer", other)
	wantCode(t, err, "invalid_closing_entry")
	// A profit, a loss and a break-even close (no retained-earnings line) all pass.
	for i, lines := range [][]Line{
		{{Account: "4000", DebitCents: 100}, {Account: "3100", CreditCents: 100}},
		{{Account: "6900", CreditCents: 100}, {Account: "3100", DebitCents: 100}},
		{{Account: "4000", DebitCents: 100}, {Account: "6900", CreditCents: 100}},
	} {
		e := yearEntry(fmt.Sprintf("je_ok%d", i), "2026-12", src, lines...)
		if _, _, err := s.Draft("acme", "alice", "agent:preparer", e); err != nil {
			t.Fatal(err)
		}
	}
	// The same lines without the closing source are an ordinary entry.
	plain := yearEntry("je_plain", "2026-12", "x", Line{Account: "4000", DebitCents: 100}, Line{Account: "1000", CreditCents: 100})
	if _, _, err := s.Draft("acme", "alice", "agent:preparer", plain); err != nil {
		t.Fatal(err)
	}
}

func TestAReplayWithADifferentSourceOrMemoIsAnIDConflict(t *testing.T) {
	s := NewStore(12)
	e := yearEntry("je_x", "2026-12", "adjustment:1", Line{Account: "6900", CreditCents: 5}, Line{Account: "3100", DebitCents: 5})
	if _, _, err := s.Draft("acme", "alice", "agent:preparer", e); err != nil {
		t.Fatal(err)
	}
	for name, edit := range map[string]func(*Entry){
		"source": func(e *Entry) { e.Source = "year_end_closing:2026-12" },
		"memo":   func(e *Entry) { e.Memo = "a different memo" },
	} {
		replay := e
		edit(&replay)
		_, _, err := s.Draft("acme", "alice", "agent:preparer", replay)
		if code := func() string {
			var r *ruleError
			if errors.As(err, &r) {
				return r.Code
			}
			return ""
		}(); code != "id_conflict" {
			t.Fatalf("%s: want id_conflict, got %v", name, err)
		}
	}
	if _, created, err := s.Draft("acme", "alice", "agent:preparer", e); err != nil || created {
		t.Fatalf("an identical replay must return the stored entry: created=%v err=%v", created, err)
	}
}
