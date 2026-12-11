"""What close memory means: remembering, recalling, listing, erasing, permissions. Nothing else.

Owns the three namespaces and their `Decision` / `Explanation` values, who may write (a controller's decision only) and
who may list or erase (an administrator), and the deterministic recall of earlier periods. It calls the cleaning and
pattern rules in `patterns.py` on the way in and out. It deliberately does not know how rows are stored (`store.py`),
and memory informs and never decides: it adds labels and quoted context beside an entry or an explanation; it never
changes which entries are proposed, their amounts, a finding's treatment or level, or whether approval is required
(docs/adr/0015-memory-informs-never-decides.md).

Three namespaces, one row per decision, keyed `kind|vendor|accounts|period|entry id` (explanations: `account|period`):
  rejection    an entry the controller rejected, with the redacted note (remembered as a note, never promoted to a rule)
  approval     an entry that was approved and posted; the count of rows under one pattern is "approved N times before"
  explanation  a grounded variance explanation in a package the controller approved in full, figures masked

Recall is a keyed lookup by organization, entity, namespace and key prefix, from strictly earlier periods only.
shortcut: no embedding search, a close has dozens of decisions a month and the keys carry the match; add vector search
when an entity has thousands of rows and a vendor is spelled many ways.
"""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from ...authz import audit
from ...contracts import Principal
from .. import CLOSE_AGENT_VERSION
from .patterns import WITHHELD, Pattern, clean
from .store import Row, current, parse_rows

log = logging.getLogger(__name__)

REJECTION, APPROVAL, EXPLANATION = "rejection", "approval", "explanation"
# Keep the newest KEEP rows under one pattern: old decisions fade (a controller's view changes, a vendor is replaced)
# and a key cannot grow without bound. "Approved N times" therefore reads "KEEP or more" at the cap.
KEEP = 6
SHOWN = 3  # rejections or explanations shown beside one item
# The role the Cedar policy (db/policies/tools.cedar, write_tools_admin) lets post a journal entry. A decision by anyone
# else, or by the preparer, is not a controller decision and teaches nothing.
CONTROLLER_ROLE = "admin"
_RULE = re.compile(
    r"\b(always|never|from now on|going forward|in future|every time|each month|whenever|must|do not)\b", re.I
)


class Decision(BaseModel):  # the value of a rejection or approval row
    period: str
    entry_id: str
    kind: str
    vendor: str
    accounts: str
    band: str
    note: str = ""
    reads_like_a_rule: bool = False


class Explanation(BaseModel):  # the value of an explanation row
    period: str
    account: str
    name: str
    text: str


# ---------- writing: only from a controller's decision ----------
def is_controller_decision(approver: Principal, prepared_by: str) -> bool:
    return approver.user_id != prepared_by and CONTROLLER_ROLE in approver.roles


async def remember(
    approver: Principal,
    prepared_by: str,
    thread_id: str,
    entity: str,
    namespace: str,
    group: str,
    tail: str,
    value: BaseModel,
) -> None:
    """One row under `group` (the pattern); the newest KEEP rows of a group stay."""
    if not is_controller_decision(approver, prepared_by):
        raise PermissionError("memory is written from a controller's decision, not from the preparer or anyone else")
    store = current()
    await store.put(
        Row(
            org_id=approver.org_id,
            entity=entity,
            namespace=namespace,
            key=f"{group}|{tail}",
            value=value.model_dump(),
            written_by=approver.user_id,
            written_at=datetime.now(UTC),
            thread_id=thread_id,
            agent_version=CLOSE_AGENT_VERSION,
        )
    )
    rows = parse_rows(await store.rows(approver.org_id, entity, namespace, f"{group}|"))
    for old in rows[KEEP:]:
        await store.delete(approver.org_id, entity, namespace, old.key)


def decision_value(pattern: Pattern, period: str, entry_id: str, note: str = "") -> Decision:
    note = clean(note)
    return Decision(
        period=period,
        entry_id=entry_id,
        note=note,
        reads_like_a_rule=bool(_RULE.search(note)),
        **pattern.model_dump(),
    )


# ---------- reading: deterministic, earlier periods only, never raises ----------
def _on(row: Row) -> str:
    return row.written_at.date().isoformat()


async def earlier_for_entry(org_id: UUID, entity: str, period: str, pattern: Pattern) -> dict[str, Any]:
    """{} when memory is empty, unreadable or down; otherwise `rejected_before` and/or `approved_before`."""
    try:
        store = current()
        rejected: list[dict[str, Any]] = []
        out: dict[str, Any] = {}
        for r in parse_rows(await store.rows(org_id, entity, REJECTION, f"{pattern.kind}|")):
            d = Decision.model_validate(r.value)
            if d.period < period and d.accounts == pattern.accounts:
                rejected.append(
                    {
                        "period": d.period,
                        "decided_by": r.written_by,
                        "decided_on": _on(r),
                        "note": clean(d.note),  # untrusted again on the way out
                        # a note that reads like a rule is still a note: it may be a mistake, a person promotes rules
                        "remembered_as": "a note, not a rule" if d.reads_like_a_rule else "a note",
                        "same_vendor": d.vendor == pattern.vendor,
                        "same_amount_band": d.band == pattern.band,
                    }
                )
        if rejected:
            out["rejected_before"] = rejected[:SHOWN]
        approved = [
            r
            for r in parse_rows(await store.rows(org_id, entity, APPROVAL, f"{pattern.key}|"))
            if Decision.model_validate(r.value).period < period
        ]
        if approved:
            n = len(approved)
            out["approved_before"] = {
                "times": n,
                "or_more": n >= KEEP,
                "label": f"approved {n}{' or more' if n >= KEEP else ''} time{'s' if n > 1 else ''} before",
                "last_period": Decision.model_validate(approved[0].value).period,
                "last_decided_by": approved[0].written_by,
                "last_decided_on": _on(approved[0]),
            }
        return out
    except Exception as exc:  # a failing store or a corrupt value: the close goes on without memory
        log.warning("close memory not read: %s", type(exc).__name__)
        return {}


async def earlier_explanations(org_id: UUID, entity: str, period: str, account: str) -> list[dict[str, Any]]:
    try:
        out = []
        for r in parse_rows(await current().rows(org_id, entity, EXPLANATION, f"{account}|")):
            x = Explanation.model_validate(r.value)
            if x.period < period and (text := clean(x.text)) != WITHHELD:
                out.append(
                    {"period": x.period, "name": x.name, "decided_by": r.written_by, "decided_on": _on(r), "text": text}
                )
        return out[:SHOWN]
    except Exception as exc:
        log.warning("close memory not read: %s", type(exc).__name__)
        return []


# ---------- listing and erasure, per organization ----------
def _admin(principal: Principal) -> None:
    if CONTROLLER_ROLE not in principal.roles:
        raise PermissionError("only an administrator lists or erases close memory")


async def list_memory(principal: Principal, entity: str | None = None) -> list[Row]:
    """Every readable row of the caller's organization, newest first, with who wrote it, when, in which thread."""
    _admin(principal)
    return parse_rows(await current().rows(principal.org_id, entity))


async def forget(principal: Principal, entity: str | None = None) -> int:
    """Right to erasure: delete the organization's rows (one entity's, or all). Returns the number deleted."""
    _admin(principal)
    n = await current().erase(principal.org_id, entity)
    await audit.record("hitl", principal, {"stage": "close_memory_forget", "entity": entity, "rows": n})
    return n
