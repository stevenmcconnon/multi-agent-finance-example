"""The close reads policy through the same retrieval as the chat path (docs/adr/0017).

Four groups:
  1. wiring (offline): the selector, and the query the close path sends carries the access predicate and the source.
  2. quality, offline adapter: a labelled question set, recall@k and "no answer" correctness, measured.
  3. quality, database adapter: the same set through hybrid retrieval in Postgres. Skipped unless DATABASE_URL answers.
  4. access control, database: a reader outside the policy's access list gets nothing from the SQL.

Measured figures and the commands are in docs/adr/0017-the-close-reads-policy-through-the-same-retrieval.md.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from uuid import UUID

import pytest
from finance_agents import db
from finance_agents.authz import audit
from finance_agents.close import policies
from finance_agents.close.policies import POLICIES, PolicyRetriever, SourceScoped, get_policy_retriever
from finance_agents.config import settings
from finance_agents.contracts import Principal, QueryIntent, RetrievalRequest, UnderstoodQuery
from finance_agents.ingest import policies as policy_ingest
from finance_agents.retrieval import PgHybridRetriever, sql
from finance_agents.retrieval.rerank import NoopReranker

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
K = 2  # the chunks a caller keeps; the corpus is four policies, so recall@4 would be 1.0 for any retriever

# (question, the one policy that answers it, or None when no policy does). Written from the policy text, in words a
# controller or an agent would use; the first group repeats the policies' own vocabulary, the others paraphrase it.
LABELLED: list[tuple[str, str | None]] = [
    ("check cleared for a different amount", "FIN-POL-002"),
    ("the bank charged a fee we have not recorded", "FIN-POL-002"),
    ("deposit on the statement we cannot identify", "FIN-POL-002"),
    ("annual license paid up front", "FIN-POL-004"),
    ("software subscription paid for twelve months in advance", "FIN-POL-004"),
    ("how do we book a payment that covers several months", "FIN-POL-004"),
    ("unexplained variance over threshold", "FIN-POL-007"),
    ("expense account jumped compared with last month", "FIN-POL-007"),
    ("when must a written explanation be given before closing the period", "FIN-POL-007"),
    ("who can approve a journal entry", "FIN-POL-009"),
    ("can the preparer sign off their own entry", "FIN-POL-009"),
    ("controller approval before posting", "FIN-POL-009"),
    ("employee travel reimbursement limits", None),
    ("how many vacation days do new staff get", None),
    ("which month does the annual bonus get paid", None),  # shares the word "month" with a policy and answers nothing
]


def _req(who: Principal, question: str) -> RetrievalRequest:
    query = UnderstoodQuery(original=question, rewritten=question, intent=QueryIntent.lookup)
    return RetrievalRequest(principal=who, query=query, rerank_top_n=K)


async def measure(retriever, who: Principal = ALICE) -> dict[str, float]:
    """recall@1 and recall@K over the answerable questions; the share of unanswerable ones that returned nothing."""
    hits1 = hitsk = answerable = none_ok = unanswerable = 0
    for question, expected in LABELLED:
        got = [c.section for c in (await retriever.retrieve(_req(who, question))).chunks]
        if expected is None:
            unanswerable += 1
            none_ok += not got
        else:
            answerable += 1
            hits1 += got[:1] == [expected]
            hitsk += expected in got[:K]
    return {"recall@1": hits1 / answerable, f"recall@{K}": hitsk / answerable, "no_answer": none_ok / unanswerable}


@pytest.fixture(autouse=True)
def audit_to_list(monkeypatch):
    async def sink(kind, principal, payload, thread_id):
        pass

    monkeypatch.setattr(audit, "AUDIT_SINK", sink)


# ---- 1. wiring, offline ----
def test_selector_defaults_to_the_offline_adapter(monkeypatch):
    monkeypatch.setattr(settings, "hr_policy_retriever", "offline")
    assert isinstance(get_policy_retriever(), PolicyRetriever)


def test_selector_database_scopes_the_hybrid_retriever_to_the_policies_source(monkeypatch):
    monkeypatch.setattr(settings, "hr_policy_retriever", "database")
    r = get_policy_retriever()
    assert isinstance(r, SourceScoped) and r._source == policies.SOURCE and isinstance(r._inner, PgHybridRetriever)


def test_selector_refuses_an_unknown_name(monkeypatch):
    monkeypatch.setattr(settings, "hr_policy_retriever", "sharepoint")
    with pytest.raises(ValueError, match="offline | database"):
        get_policy_retriever()


class _Embedder:
    model_name = "fake"

    async def embed(self, texts):
        return [[0.0] * 512 for _ in texts]


async def test_the_query_the_close_path_runs_carries_the_access_predicate_and_the_source_filter():
    """The close's retriever is the chat path's, so the predicate pinned by tests/test_architecture.py is in what it
    sends, ahead of ORDER BY and LIMIT, and the source is a parameter of both candidate queries."""
    seen: list[tuple[str, dict]] = []

    async def fetch(query, params, **_):
        seen.append((query, params))
        return []

    close_path = SourceScoped(PgHybridRetriever(_Embedder(), NoopReranker(), fetch=fetch), policies.SOURCE)
    await close_path.retrieve(_req(BOB, "annual license"))
    assert len(seen) == 2  # dense and sparse
    for query, params in seen:
        assert sql.ACL_PREDICATE in query and sql.SOURCE_FILTER in query
        assert query.index(sql.ACL_PREDICATE) < query.index("ORDER BY") < query.index("LIMIT")
        assert params["source"] == policies.SOURCE and params["user"] == "bob" and params["groups"] == ["engineering"]


async def test_the_chat_path_leaves_the_source_unset():
    seen: list[dict] = []

    async def fetch(query, params, **_):
        seen.append(params)
        return []

    await PgHybridRetriever(_Embedder(), NoopReranker(), fetch=fetch).retrieve(_req(ALICE, "revenue"))
    assert [p["source"] for p in seen] == [None, None]


def test_policy_documents_match_the_policies_in_code():
    msgs = policy_ingest.messages(str(ORG))
    assert [m["source_id"] for m in msgs] == list(POLICIES) and {m["form"] for m in msgs} == {"policy"}
    assert all(m["uri"] == f"policy://{m['source_id']}" for m in msgs)
    for pid, (_, text) in POLICIES.items():
        assert policy_ingest.chunk_of(pid)[1].endswith(text)


# ---- 2. quality, offline adapter ----
async def test_offline_adapter_quality_is_measured_and_pinned():
    """The numbers this adapter has today, pinned so a change to it is a visible edit. Its `no_answer` figure is the gap
    the database adapter closes: any shared word returns a policy."""
    got = await measure(PolicyRetriever())
    assert got == pytest.approx(OFFLINE), got


OFFLINE = {"recall@1": 9 / 12, "recall@2": 11 / 12, "no_answer": 2 / 3}  # measured 2026-12-10


# ---- 3 and 4. database ----
def _db_reachable() -> bool:
    try:
        return asyncio.run(db.ping(os.environ.get("DATABASE_URL")))
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_reachable(), reason="DATABASE_URL not reachable")


@pytest.fixture
async def ingested():
    """The policies in the dev organization, written through the ordinary ingest writer. Left in place afterwards: they
    are the same four rows `ingest.cli policies` writes, and a second run is a no-op."""
    await db.run_migrations()
    await policy_ingest.ingest(str(ORG))
    yield
    await db.close_pool()


# Measured 2026-12-10 on this corpus (4 policies, 4 chunks), reranker Xenova/ms-marco-MiniLM-L-12-v2, embedder
# jinaai/jina-embeddings-v2-small-en. The ranking is the same in both rows; only the relevance floor differs. The floor
# (a logit, 0.0 by default) was set on the annual reports: here it drops 7 of 12 right answers, because a short policy
# paragraph scores below zero against a short question ("annual license paid up front" scores -10.8), and the best wrong
# answer scores -8.0, so no floor separates the two on this set. Raising recall means accepting answers to unanswerable
# questions, and the close keeps the default: an unanswered variance goes to a person, a wrong citation does not.
HYBRID = {"recall@1": 5 / 12, "recall@2": 5 / 12, "no_answer": 1.0}
HYBRID_NO_FLOOR = {"recall@1": 11 / 12, "recall@2": 12 / 12, "no_answer": 0.0}


@needs_db
@pytest.mark.parametrize(
    ("floor", "want"), [(None, HYBRID), (-100.0, HYBRID_NO_FLOOR)], ids=["default floor", "no floor"]
)
async def test_database_adapter_quality_is_measured_and_pinned(ingested, monkeypatch, floor, want):
    monkeypatch.setattr(settings, "hr_policy_retriever", "database")
    monkeypatch.setattr(settings, "hr_rerank_min_score", floor)
    got = await measure(get_policy_retriever())
    assert got == pytest.approx(want), got


@needs_db
async def test_a_reader_outside_the_policy_access_list_gets_nothing_from_the_database(ingested, monkeypatch):
    monkeypatch.setattr(settings, "hr_policy_retriever", "database")
    retriever = get_policy_retriever()
    for question, expected in LABELLED:
        if expected:
            res = await retriever.retrieve(_req(BOB, question))
            assert res.chunks == [] and res.acl_filtered is True and res.candidate_count == 0, question
    assert (await retriever.retrieve(_req(ALICE, "who can approve a journal entry"))).chunks  # a finance reader does


@needs_db
async def test_database_chunks_have_the_offline_citation_shape(ingested, monkeypatch):
    from finance_agents.contracts import ToolCall
    from finance_agents.harness.tools.search_documents import SearchDocumentsTool

    monkeypatch.setattr(settings, "hr_policy_retriever", "database")
    args = {"query": "who can approve a journal entry", "rerank_top_n": 1}
    out = {}
    for name, retriever in (("database", get_policy_retriever()), ("offline", PolicyRetriever())):
        out[name] = await SearchDocumentsTool(retriever).run(ALICE, ToolCall(tool="search_documents", arguments=args))
        assert out[name].ok and out[name].citations
    a, b = out["database"].citations[0], out["offline"].citations[0]
    assert (a.uri, a.title, a.section, a.version) == (b.uri, b.title, b.section, b.version)
    assert uuid.UUID(str(a.document_id))


@needs_db
async def test_ingesting_the_policies_again_writes_nothing(ingested):
    again = await policy_ingest.ingest(str(ORG))
    assert again == dict.fromkeys(POLICIES, False)
    rows = await db.fetch(
        "SELECT count(*) AS n FROM documents d JOIN chunks c ON c.document_id = d.id "
        "WHERE d.source = %s AND d.org_id = %s",
        (policies.SOURCE, str(ORG)),
    )
    assert rows[0]["n"] == len(POLICIES)  # one chunk each, no duplicates
