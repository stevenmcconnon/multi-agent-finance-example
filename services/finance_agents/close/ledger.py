"""The journal door: where a draft entry is recorded and where an approved one is posted.

Two adapters behind one port, chosen by HR_LEDGER_URL:

  MemoryLedger  in process; the default, so the close and its tests run with nothing else started
  HttpLedger    the Go ledger service (services/ledger-go), reached with a delegated, audience-bound token
                (harness/delegation.py); the service verifies the token and enforces the rules itself

Both enforce the same rules, and tests/test_ledger_contract.py runs one set of cases against each:
an entry's id is its idempotency key (the same id with the same entity, period, source, memo and lines is the same
entry; the same id with any of them different is a conflict), the tenant is the caller's org and nothing else, and
the person who prepared an entry cannot post it (separation of duties).

In production: the accounting system's journal API, or a service like services/ledger-go on Postgres.
In this demo: MemoryLedger unless HR_LEDGER_URL is set, because the close must run with the stack down.
"""

from __future__ import annotations

from typing import Protocol
from urllib.parse import quote

import httpx
from opentelemetry.propagate import inject

from ..config import settings
from ..contracts import Principal
from ..harness.delegation import exchange
from ..harness.runner import TransientError
from .books import FISCAL_YEAR_END_MONTH, RETAINED_EARNINGS, account_type
from .checks import JournalEntry

# A posted entry with this source prefix closes the accounts it touches (close/year_end.py CLOSING; the Go ledger
# holds the same string). Not imported from year_end, which imports the tools that import this module.
CLOSING_SOURCE = "year_end_closing:"


class LedgerError(Exception):
    """A refusal by the ledger. `code` is stable (separation_of_duties, id_conflict, not_found, ...)."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


class Ledger(Protocol):
    async def draft(self, principal: Principal, actor: str, entry: JournalEntry) -> JournalEntry: ...
    async def post(self, principal: Principal, actor: str, entry_id: str) -> JournalEntry: ...
    async def entries(self, principal: Principal, actor: str, entity: str, period: str) -> list[JournalEntry]: ...
    async def close_period(self, principal: Principal, actor: str, entity: str, period: str) -> None: ...


def _same(a: JournalEntry, b: JournalEntry) -> bool:
    # `source` decides whether an entry counts as a year-end closing entry, so a replay may not change it.
    return (a.entity, a.period, a.source, a.memo, a.lines) == (b.entity, b.period, b.source, b.memo, b.lines)


def _closing_shape(entry: JournalEntry) -> None:
    """A closing entry may touch only revenue accounts, expense accounts and retained earnings (a break-even year has
    no retained-earnings line, so that line is optional)."""
    if not entry.source.startswith(CLOSING_SOURCE):
        return
    for line in entry.lines:
        if account_type(line.account) not in ("revenue", "expense") and line.account != RETAINED_EARNINGS:
            raise LedgerError(
                "invalid_closing_entry",
                f"a closing entry may touch only revenue, expense and {RETAINED_EARNINGS}, not {line.account}",
            )


def _in_fiscal_year(period: str, year_end: str) -> bool:
    """Whether `period` is one of the twelve months ending at `year_end` (both YYYY-MM)."""

    def index(p: str) -> int:
        return int(p[:4]) * 12 + int(p[5:7])

    return 0 <= index(year_end) - index(period) < 12


class MemoryLedger:
    def __init__(self, fiscal_year_end_month: int = FISCAL_YEAR_END_MONTH) -> None:
        # shortcut: one year-end month for every entity, as in the Go service; upgrade to a per-entity setting.
        self._fiscal_year_end_month = fiscal_year_end_month
        self._posted_order: dict[tuple[str, str], int] = {}  # (org slug, entry id) -> posting sequence
        self._entries: dict[tuple[str, str], JournalEntry] = {}  # (org slug, entry id)
        self._closed: set[tuple[str, str, str]] = set()  # (org slug, entity, period)

    def _check_open(self, org: str, entity: str, period: str) -> None:
        if (org, entity, period) in self._closed:
            raise LedgerError("period_closed", f"{entity} {period} is closed")

    async def draft(self, principal: Principal, actor: str, entry: JournalEntry) -> JournalEntry:
        _closing_shape(entry)  # first, as the Go service validates before it looks the id up
        key = (principal.org_slug, entry.id)
        if (stored := self._entries.get(key)) is not None:
            if not _same(stored, entry):
                raise LedgerError("id_conflict", f"{entry.id} already exists with different content")
            return stored
        self._check_open(principal.org_slug, entry.entity, entry.period)
        stored = entry.model_copy(
            update={"status": "draft", "prepared_by": principal.user_id, "prepared_via": actor, "approved_by": ""}
        )
        self._entries[key] = stored
        return stored

    async def post(self, principal: Principal, actor: str, entry_id: str) -> JournalEntry:
        key = (principal.org_slug, entry_id)
        if (stored := self._entries.get(key)) is None:  # another org's entry is as absent as a missing one
            raise LedgerError("not_found", entry_id)
        if stored.status == "posted":
            return stored
        if stored.prepared_by == principal.user_id:
            raise LedgerError("separation_of_duties", f"{principal.user_id} prepared {entry_id} and cannot approve it")
        self._check_open(principal.org_slug, stored.entity, stored.period)
        self._posted_order[key] = len(self._posted_order) + 1
        self._entries[key] = stored.model_copy(
            update={"status": "posted", "approved_by": principal.user_id, "approved_via": actor}
        )
        return self._entries[key]

    async def entries(self, principal: Principal, actor: str, entity: str, period: str) -> list[JournalEntry]:
        return sorted(
            (
                e
                for (org, _), e in self._entries.items()
                if org == principal.org_slug and e.entity == entity and e.period == period
            ),
            key=lambda e: e.id,
        )

    async def close_period(self, principal: Principal, actor: str, entity: str, period: str) -> None:
        drafts = [e.id for e in await self.entries(principal, actor, entity, period) if e.status == "draft"]
        if drafts:
            raise LedgerError("open_drafts", ", ".join(drafts))
        if int(period[5:7]) == self._fiscal_year_end_month and (
            open_ := self.accounts_not_latest_touched_by_shaped_closing_entry(principal, entity, period)
        ):
            raise LedgerError(
                "year_end_closing_required", "income and expense accounts not closed: " + ", ".join(open_)
            )
        self._closed.add((principal.org_slug, entity, period))

    def accounts_not_latest_touched_by_shaped_closing_entry(
        self, principal: Principal, entity: str, period: str
    ) -> list[str]:
        """Income and expense accounts the year's posted entries touched whose latest posting is not an entry with the
        closing source. "Closed" here means only "latest touched by a shaped closing-source entry", never "proven zero".
        A closing entry is shaped when drafted (`_closing_shape`), so its source prefix alone no longer decides.

        In production: each account's balance from the accounting system's trial balance, opening balances included;
        the ledger refuses to close the year while any income or expense balance is non-zero.
        In this demo: a shape-and-order rule, not a balance proof: each touched account's latest posting must be an
        entry that touches only revenue, expense and retained earnings. The ledger holds postings but not opening
        balances (the opening trial balance lives in the books), so it cannot check that the closing entry clears the
        account or posts the right amount to retained earnings. A year with no posted income or expense activity
        passes (the close tool still checks it), and an account whose postings net to zero but which a closing entry
        omits stays open until one names it.

        Example, revenue account 4000, three posted entries in the order shown:
          1. a sale: credit 4000 for $3,000.00 (ordinary source)         -> 4000 is listed (no closing entry yet)
          2. a closing-source entry: debit 4000 $1,000.00, credit 3100   -> 4000 is NOT listed, though $2,000.00 is
             (retained earnings) $1,000.00; the shape is valid               still on the account
          3. an adjusting entry: credit 4000 for $500.00                 -> 4000 is listed again (a later posting)
        The rule proves order (a closing-source entry was the last to touch the account, so a later posting reopens
        it) and shape (no other account type). It cannot prove the balance is zero: after entry 2 it passes with
        $2,000.00 still there, so the close tool and the books, not this rule, must show the amounts.
        """
        last: dict[str, int] = {}
        closed_at: dict[str, int] = {}
        for key, e in self._entries.items():
            if key[0] != principal.org_slug or e.entity != entity or e.status != "posted":
                continue
            if not _in_fiscal_year(e.period, period):
                continue
            n = self._posted_order[key]
            for line in e.lines:
                if account_type(line.account) in ("revenue", "expense"):
                    last[line.account] = max(last.get(line.account, 0), n)
                    if e.source.startswith(CLOSING_SOURCE):
                        closed_at[line.account] = max(closed_at.get(line.account, 0), n)
        return sorted(a for a, n in last.items() if closed_at.get(a) != n)


class HttpLedger:
    """The Go ledger service. Each call carries a fresh five-minute token for that one scope."""

    def __init__(self, base_url: str, *, client: httpx.AsyncClient | None = None) -> None:
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=10)

    async def _call(
        self, principal: Principal, actor: str, scope: str, method: str, path: str, **kwargs: object
    ) -> dict:
        token = exchange(principal, actor=actor, audience=settings.hr_ledger_resource, scopes=[scope])
        headers = {"authorization": f"Bearer {token}"}
        inject(headers)  # `traceparent`: the ledger's request log names the close trace it belongs to
        try:
            response = await self._client.request(method, path, headers=headers, **kwargs)  # type: ignore[arg-type]
        except httpx.TransportError as exc:  # the runner retries TransientError (and not httpx's own errors)
            raise TransientError(f"ledger unreachable: {exc!r}") from exc
        if response.status_code >= 500:  # a server fault is retried by the tool runner; a refusal below is not
            raise TransientError(f"ledger answered {response.status_code}")
        body = response.json()
        if response.status_code >= 400:
            raise LedgerError(str(body.get("error", response.status_code)), str(body.get("detail", "")))
        return body

    async def draft(self, principal: Principal, actor: str, entry: JournalEntry) -> JournalEntry:
        payload = entry.model_dump(include={"id", "entity", "period", "memo", "source", "lines"})
        return JournalEntry(
            **_entry(await self._call(principal, actor, "ledger:draft", "POST", "/v1/entries", json=payload))
        )

    async def post(self, principal: Principal, actor: str, entry_id: str) -> JournalEntry:
        return JournalEntry(
            **_entry(
                await self._call(
                    principal, actor, "ledger:post", "POST", f"/v1/entries/{quote(entry_id, safe='')}/post"
                )
            )
        )

    async def entries(self, principal: Principal, actor: str, entity: str, period: str) -> list[JournalEntry]:
        body = await self._call(
            principal, actor, "ledger:read", "GET", "/v1/entries", params={"entity": entity, "period": period}
        )
        return [JournalEntry(**_entry(e)) for e in body["entries"]]

    async def close_period(self, principal: Principal, actor: str, entity: str, period: str) -> None:
        await self._call(
            principal,
            actor,
            "ledger:post",
            "POST",
            f"/v1/periods/{quote(entity, safe='')}/{quote(period, safe='')}/close",
        )


def _entry(body: dict) -> dict:
    """The service names the tenant `org`; JournalEntry has no such field (the tenant is the caller's)."""
    return {k: v for k, v in body.items() if k != "org"}


_ledger: Ledger | None = None


def get_ledger() -> Ledger:
    """One ledger per process: MemoryLedger's entries must outlive a single tool call."""
    global _ledger
    if _ledger is None:
        _ledger = HttpLedger(settings.hr_ledger_url) if settings.hr_ledger_url else MemoryLedger()
    return _ledger
