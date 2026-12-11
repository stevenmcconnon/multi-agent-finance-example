package main

import (
	"fmt"
	"math"
	"regexp"
	"slices"
	"strconv"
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
	return closingShape(e)
}

// closingShape refuses an entry sourced as a year-end closing entry that touches anything but revenue accounts,
// expense accounts and retained earnings. A break-even year has no retained-earnings line, so that line is optional.
func closingShape(e Entry) error {
	if !strings.HasPrefix(e.Source, closingSource) {
		return nil
	}
	for i, l := range e.Lines {
		if t := accountType(l.Account); t != "revenue" && t != "expense" && l.Account != retainedEarnings {
			return &ruleError{"invalid_closing_entry", fmt.Sprintf(
				"line %d: a closing entry may touch only revenue, expense and %s, not %s", i, retainedEarnings, l.Account)}
		}
	}
	return nil
}

// retainedEarnings is where a year's result lands when its revenue and expense accounts are closed.
const retainedEarnings = "3100"

// closingSource prefixes the source of the entry that closes a fiscal year's revenue and expense accounts
// (finance_agents/close/year_end.py CLOSING).
const closingSource = "year_end_closing:"

// accountType is the ledger's own chart: 1 asset, 2 liability, 3 equity, 4 revenue, 5 to 9 expense. The caller never
// supplies a type, so it cannot relabel an expense account to slip past the year-end rule.
// shortcut: reads the account number, as the demo chart is numbered; upgrade to a type on each chart row when a
// customer's numbering differs.
func accountType(account string) string {
	switch {
	case account == "":
		return "expense"
	case account[0] == '1':
		return "asset"
	case account[0] == '2':
		return "liability"
	case account[0] == '3':
		return "equity"
	case account[0] == '4':
		return "revenue"
	}
	return "expense"
}

// inFiscalYear reports whether period (YYYY-MM) is one of the twelve months ending at yearEnd (also YYYY-MM).
func inFiscalYear(period, yearEnd string) bool {
	index := func(p string) int {
		y, _ := strconv.Atoi(p[:4])
		m, _ := strconv.Atoi(p[5:])
		return y*12 + m
	}
	d := index(yearEnd) - index(period)
	return d >= 0 && d < 12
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
	postSeq map[entryKey]int // the order entries were posted in: the last entry to touch an account decides if it is closed
	seq     int
	// fiscalYearEndMonth (1 to 12) names the period whose close needs the year's closing entry.
	// shortcut: one month for every entity in the service; upgrade to a per-entity setting when entities differ.
	fiscalYearEndMonth int
}

func NewStore(fiscalYearEndMonth int) *Store {
	return &Store{
		entries: map[entryKey]Entry{}, closed: map[periodKey]bool{}, postSeq: map[entryKey]int{},
		fiscalYearEndMonth: fiscalYearEndMonth,
	}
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
		if old.Entity != e.Entity || old.Period != e.Period || old.Source != e.Source || old.Memo != e.Memo ||
			!slices.Equal(old.Lines, e.Lines) {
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
	s.seq++
	s.postSeq[key] = s.seq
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

// accountsNotLatestTouchedByShapedClosingEntry returns the revenue and expense accounts the year's posted entries
// touched whose latest posting is not an entry with the closing source, sorted. "Closed" here means only "latest
// touched by a shaped closing-source entry", never "proven zero". A closing entry is shaped when drafted (closingShape), so its
// source prefix alone no longer decides. Caller holds the lock.
//
// In production: the balance of each account from the accounting system's trial balance, opening balances included;
// the ledger refuses to close the year while any income or expense balance is non-zero.
// In this demo: a shape-and-order rule, not a balance proof: each touched account's latest posting must be an entry
// that touches only revenue, expense and retained earnings. The ledger holds postings but not opening balances (the
// opening trial balance lives in the Python books), so it cannot check that the closing entry clears the account or
// posts the right amount to retained earnings; a year with no posted income or expense activity passes (the Python
// close tool still checks it), and an account whose postings net to zero but whose closing entry omits it is refused
// until a closing entry names it.
func (s *Store) accountsNotLatestTouchedByShapedClosingEntry(org, entity, period string) []string {
	last := map[string]int{} // account -> post sequence of the latest posted entry touching it
	closedAt := map[string]int{}
	for key, e := range s.entries {
		if key.org != org || e.Entity != entity || e.Status != "posted" || !inFiscalYear(e.Period, period) {
			continue
		}
		n := s.postSeq[key]
		for _, l := range e.Lines {
			if t := accountType(l.Account); t != "revenue" && t != "expense" {
				continue
			}
			last[l.Account] = max(last[l.Account], n)
			if strings.HasPrefix(e.Source, closingSource) {
				closedAt[l.Account] = max(closedAt[l.Account], n)
			}
		}
	}
	var open []string
	for account, n := range last {
		if closedAt[account] != n {
			open = append(open, account)
		}
	}
	slices.Sort(open)
	return open
}

// Close closes a period; it refuses while any draft remains, so nothing unapproved is locked in, and at the fiscal
// year-end while a revenue or expense account has not been closed to retained earnings.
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
	if period[5:] == fmt.Sprintf("%02d", s.fiscalYearEndMonth) {
		if open := s.accountsNotLatestTouchedByShapedClosingEntry(org, entity, period); len(open) > 0 {
			return &ruleError{"year_end_closing_required", "income and expense accounts not closed: " + strings.Join(open, ", ")}
		}
	}
	s.closed[periodKey{org, entity, period}] = true
	return nil
}
