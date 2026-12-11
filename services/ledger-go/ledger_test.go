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
	store := NewStore()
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
