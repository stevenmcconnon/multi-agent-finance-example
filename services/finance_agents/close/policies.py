"""The written accounting policies the close cites, and a retriever over them.

The code below is the source of the policies. Two adapters read them behind the one Retriever port:

  database  `ingest.cli policies` writes each policy as a document with an access list through the ordinary ingest
            writer; the close then finds it with the hybrid retriever (dense + sparse, access control in SQL, rerank
            relevance floor), limited to the `policies` source. Chosen by HR_POLICY_RETRIEVER=database.
  offline   `PolicyRetriever`, a keyword match over the same text, so the close runs with the stack down. This is the
            default, and the only adapter the offline eval suites and `make close-demo` use.

In production: policies are documents like any other, ingested by the Temporal pipeline, found by the hybrid retriever.
In this demo: the offline adapter is the default and the database one is opt-in, because the close must run with the
    stack down and its demo output must be the same on every machine.

The dollar and percent thresholds in these sentences are the ones close/checks.py computes with;
tests/test_close_tools.py reads them back out of this text so the two cannot drift.
"""

from __future__ import annotations

import re
from uuid import UUID, uuid5

from ..config import settings
from ..contracts import Chunk, Principal, RetrievalRequest, RetrievalResult
from ..interfaces import Retriever

SOURCE = "policies"  # documents.source of an ingested policy
VERSION = "2026-01"  # documents.version; the offline chunks carry the same string
READERS = {"group:finance", "role:admin"}
_NS = UUID("6f0f0c7e-4b7e-4f43-9a51-2c1f6f1d0a11")

POLICIES: dict[str, tuple[str, str]] = {
    "FIN-POL-002": (
        "Bank reconciliation",
        "A bank fee is recorded in the month the bank charges it. A difference between a recorded payment and "
        "the amount the bank cleared is investigated by a person before any correction is posted. A receipt "
        "the books cannot identify is never recorded as income until accounts receivable confirms its source.",
    ),
    "FIN-POL-004": (
        "Prepaid expenses",
        "A payment of $1,000.00 or more that covers more than one month is recorded as a prepaid expense and "
        "charged to expense evenly over the months it covers.",
    ),
    "FIN-POL-007": (
        "Variance review",
        "An income statement account that moves by $1,000.00 or more and by 10% or more from the prior month "
        "needs a written explanation before the period is closed.",
    ),
    "FIN-POL-009": (
        "Journal entry approval",
        "The person who prepares a journal entry cannot approve it. Every entry is approved by a controller "
        "before it is posted.",
    ),
}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3}


class PolicyRetriever:
    """The offline adapter: words longer than three letters shared with a policy, no relevance floor.
    shortcut: any shared word returns the policy, so an unanswerable question can still get an answer (measured in
    tests/test_close_retrieval.py), upgrade by running the database adapter."""

    async def retrieve(self, req: RetrievalRequest) -> RetrievalResult:
        chunks: list[Chunk] = []
        if may_read(req.principal):
            wanted = _words(req.query.rewritten)
            scored = [(len(wanted & _words(f"{title} {text}")), pid) for pid, (title, text) in POLICIES.items()]
            for score, pid in sorted((s for s in scored if s[0] > 0), key=lambda s: (-s[0], s[1])):
                title, text = POLICIES[pid]
                doc = uuid5(_NS, pid)
                chunks.append(
                    Chunk(
                        id=uuid5(doc, "0"),
                        document_id=doc,
                        org_id=req.principal.org_id,
                        ordinal=0,
                        section=pid,
                        content=text,
                        score=float(score),
                        uri=f"policy://{pid}",
                        title=f"{pid} {title}",
                        version=VERSION,
                    )
                )
        chunks = chunks[: req.rerank_top_n]
        return RetrievalResult(chunks=chunks, candidate_count=len(chunks), acl_filtered=True, latency_ms=0)


def may_read(principal: Principal) -> bool:
    """The one reader filter: the retriever and the MCP `policy://` resources both ask it."""
    return bool(_acl_ids(principal) & READERS)


def _acl_ids(principal: Principal) -> set[str]:
    return {f"group:{g}" for g in principal.groups} | {f"role:{r}" for r in principal.roles}


class SourceScoped:
    """Limits another retriever to one `documents.source`. The source filter goes into the same SQL as the access
    predicate (retrieval/sql.py), so a policy question is never answered from a filing, and a filing never crowds
    a policy out of the candidate lists."""

    def __init__(self, inner: Retriever, source: str) -> None:
        self._inner, self._source = inner, source

    async def retrieve(self, req: RetrievalRequest) -> RetrievalResult:
        return await self._inner.retrieve(req.model_copy(update={"filters": {**req.filters, "source": self._source}}))


def get_policy_retriever() -> Retriever:
    """The close's policy search: offline unless HR_POLICY_RETRIEVER=database (same switch style as HR_LEDGER_URL)."""
    name = settings.hr_policy_retriever.lower()
    if name == "offline":
        return PolicyRetriever()
    if name == "database":
        from ..retrieval import get_retriever  # deferred: the offline path must not import the database stack

        return SourceScoped(get_retriever(), SOURCE)
    raise ValueError(f"unknown HR_POLICY_RETRIEVER {name!r} (offline | database)")
