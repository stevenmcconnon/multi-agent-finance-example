package main

import (
	"fmt"
	"math"
	"regexp"
	"slices"
	"strings"
	"sync"
)

type Line struct {
	Account     string `json:"account"`
	DebitCents  int64  `json:"debit_cents"`
	CreditCents int64  `json:"credit_cents"`
}

type Entry struct {
	ID          string `json:"id"`
	Org         string `json:"org"`
	Entity      string `json:"entity"`
	Period      string `json:"period"`
	Memo        string `json:"memo"`
	Source      string `json:"source"`
	Lines       []Line `json:"lines"`
	Status      string `json:"status"`
	PreparedBy  string `json:"prepared_by"`
	PreparedVia string `json:"prepared_via"`
	ApprovedBy  string `json:"approved_by"`
	ApprovedVia string `json:"approved_via"`
}

// ruleError is a refused ledger operation; Code is the wire error code.
type ruleError struct{ Code, Detail string }

func (e *ruleError) Error() string { return e.Code + ": " + e.Detail }

var periodPattern = regexp.MustCompile(`^\d{4}-(0[1-9]|1[0-2])$`)

// validate returns the first problem with a drafted entry, or nil.
func validate(e Entry) error {
	invalid := func(format string, args ...any) error {
		return &ruleError{"invalid_entry", fmt.Sprintf(format, args...)}
	}
	switch {
	case e.ID == "":
		return invalid("id is required")
	case e.Entity == "":
		return invalid("entity is required")
	case !periodPattern.MatchString(e.Period):
		return invalid("period must be YYYY-MM")
	case len(e.Lines) < 2:
		return invalid("at least 2 lines are required")
	}
	var debits, credits int64
	for i, l := range e.Lines {
		switch {
		case l.Account == "":
			return invalid("line %d: account is required", i)
		case l.DebitCents < 0 || l.CreditCents < 0:
			return invalid("line %d: cents must not be negative", i)
		case (l.DebitCents > 0) == (l.CreditCents > 0):
			return invalid("line %d: exactly one of debit_cents and credit_cents must be greater than zero", i)
		case l.DebitCents > math.MaxInt64-debits || l.CreditCents > math.MaxInt64-credits:
			// An overflowing sum could wrap around and make an unbalanced entry look balanced.
			return invalid("line %d: total is too large", i)
		}
		debits += l.DebitCents
		credits += l.CreditCents
	}
	if debits != credits {
		return invalid("unbalanced: debits %d != credits %d", debits, credits)
	}
	return nil
}

type entryKey struct{ org, id string }
type periodKey struct{ org, entity, period string }

// Store holds every org's journal; each key starts with the org, so one tenant cannot address another's rows.
//
// In production: Postgres with row-level security, or the accounting system itself.
// In this demo: an in-memory map behind a mutex, because the demo needs no durability.
type Store struct {
	mu      sync.Mutex
	entries map[entryKey]Entry
	closed  map[periodKey]bool
}

func NewStore() *Store {
	return &Store{entries: map[entryKey]Entry{}, closed: map[periodKey]bool{}}
}

// Draft creates a draft entry; created is false when an identical entry with this id already existed.
func (s *Store) Draft(org, sub, actor string, e Entry) (stored Entry, created bool, err error) {
	if err := validate(e); err != nil {
		return Entry{}, false, err
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	key := entryKey{org, e.ID}
	// The id is checked before the period so a retry after the close still gets its stored entry.
	if old, ok := s.entries[key]; ok {
		if old.Entity != e.Entity || old.Period != e.Period || !slices.Equal(old.Lines, e.Lines) {
			return Entry{}, false, &ruleError{"id_conflict", "entry " + e.ID + " already exists with different content"}
		}
		return old, false, nil
	}
	if s.closed[periodKey{org, e.Entity, e.Period}] {
		return Entry{}, false, &ruleError{"period_closed", e.Entity + " " + e.Period + " is closed"}
	}
	e.Org, e.Status = org, "draft"
	e.PreparedBy, e.PreparedVia = sub, actor
	e.ApprovedBy, e.ApprovedVia = "", ""
	s.entries[key] = e
	return e, true, nil
}

// Post approves a draft; posting an already posted entry returns it unchanged.
func (s *Store) Post(org, id, sub, actor string) (Entry, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	key := entryKey{org, id}
	e, ok := s.entries[key]
	if !ok {
		return Entry{}, &ruleError{"not_found", "no entry " + id}
	}
	// A posted entry is answered before any rule so a retry is safe for every caller, even after the close.
	if e.Status == "posted" {
		return e, nil
	}
	if sub == e.PreparedBy {
		return Entry{}, &ruleError{"separation_of_duties", "the preparer cannot approve their own entry"}
	}
	if s.closed[periodKey{org, e.Entity, e.Period}] {
		return Entry{}, &ruleError{"period_closed", e.Entity + " " + e.Period + " is closed"}
	}
	e.Status, e.ApprovedBy, e.ApprovedVia = "posted", sub, actor
	s.entries[key] = e
	return e, nil
}

// List returns the org's entries sorted by id; empty entity or period means no filter.
func (s *Store) List(org, entity, period string) []Entry {
	s.mu.Lock()
	defer s.mu.Unlock()
	out := []Entry{}
	for key, e := range s.entries {
		if key.org == org && (entity == "" || e.Entity == entity) && (period == "" || e.Period == period) {
			out = append(out, e)
		}
	}
	slices.SortFunc(out, func(a, b Entry) int { return strings.Compare(a.ID, b.ID) })
	return out
}

// Close closes a period; it refuses while any draft remains, so nothing unapproved is locked in.
func (s *Store) Close(org, entity, period string) error {
	if !periodPattern.MatchString(period) {
		return &ruleError{"invalid_period", "period must be YYYY-MM"}
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	var drafts []string
	for key, e := range s.entries {
		if key.org == org && e.Entity == entity && e.Period == period && e.Status == "draft" {
			drafts = append(drafts, e.ID)
		}
	}
	if len(drafts) > 0 {
		slices.Sort(drafts)
		return &ruleError{"open_drafts", "draft entries: " + strings.Join(drafts, ", ")}
	}
	s.closed[periodKey{org, entity, period}] = true
	return nil
}
