"""`score_anomalies`: the trained attention model as an agent tool. A read-only ranking; it changes no entry.

All history is SYNTHETIC (close/anomaly/synthetic.py). The default scorer needs scikit-learn (the optional `ml`
extra), so the tests that need ranked items pin the dependency-free baseline through settings.
"""

from __future__ import annotations

import json
import re
from uuid import UUID

import pytest
from finance_agents.close import anomaly, service, wiring
from finance_agents.close import books as bk
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tool_contracts import ScoreInput, ScoreOutput
from finance_agents.close.tools import close_registry
from finance_agents.config import settings
from finance_agents.contracts import Principal, RiskLevel, ToolCall
from finance_agents.gateway import FakeGateway
from finance_agents.harness.devtoken import mint
from finance_agents.harness.langchain_tools import as_langchain_tools
from finance_agents.harness.runner import run_tool
from finance_agents.mcp_server import lock
from finance_agents.mcp_server.catalog import tool_annotations
from finance_agents.mcp_server.http import build_app
from finance_agents.mcp_server.server import build_server
from langgraph.checkpoint.memory import MemorySaver
from pydantic import ValidationError
from starlette.testclient import TestClient

ORG, OTHER = UUID("00000000-0000-0000-0000-000000000001"), UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance"], roles=["analyst"])
BOB = Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
DAVE = Principal(user_id="dave", org_id=OTHER, org_slug="other", groups=[], roles=["admin"])
ARGS = {"entity": "acme-us", "period": "2026-11"}
RESOURCE = settings.hr_mcp_resource
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture(autouse=True)
def baseline_scorer(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "baseline")
    anomaly.configure()
    yield
    anomaly.configure()
    wiring.configure()


def score(principal=ALICE, **extra):
    registry = close_registry(ledger=MemoryLedger())
    return run_tool(principal, ToolCall(tool="score_anomalies", arguments={**ARGS, **extra}), "t-score", registry)


async def test_an_analyst_gets_a_typed_audited_ranking(offline):
    res = await score()
    assert res.ok, res.error
    out = ScoreOutput(**res.output)  # the typed shape
    spec = close_registry(ledger=MemoryLedger()).get("score_anomalies").spec
    assert spec.output_schema == ScoreOutput.model_json_schema()  # the contract is the typed model
    assert out.scorer and out.scorer.name == "baseline" and out.scorer.history_source.startswith("synthetic")
    assert len(out.scorer.history_hash) == 16 and out.scorer.version
    assert {i.kind for i in out.items} == {"variance", "line"} and all(i.reasons for i in out.items)
    assert "changes no entry" in out.label
    assert [(k, p["tool"], p["ok"]) for k, _, p, _ in offline if k == "tool.call"] == [
        ("tool.call", "score_anomalies", True)
    ]


async def test_top_n_is_bounded_and_limits_the_lines():
    assert len([i for i in ScoreOutput(**(await score(top_n=2)).output).items if i.kind == "line"]) <= 2
    with pytest.raises(ValidationError):  # the tool validates its own input, as the others do
        ScoreInput(**ARGS, top_n=21)


async def test_every_figure_comes_from_the_books_or_the_fitted_history():
    books = bk.demo_books()
    out = ScoreOutput(**(await score()).output)
    model = anomaly.ranker_for("acme-us", "2026-11").model
    books_cents = {x.amount_cents for x in books.expense_detail} | set(books.activity.values())
    typical = {t.median_cents for t in model.typical.values()} | {m.median_cents for m in model.monthly.values()}
    allowed = books_cents | typical | {anomaly.APPROVAL_LIMIT_CENTS}
    for item in out.items:
        assert item.amount_cents in books_cents
        for figure in re.findall(r"\$([\d,]+\.\d\d)", " ".join(item.reasons)):
            assert round(float(figure.replace(",", "")) * 100) in allowed, (figure, item)


async def test_off_or_missing_scikit_learn_degrades_to_no_score_with_a_note(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "off")
    anomaly.configure()
    off = ScoreOutput(**(await score()).output)
    assert off.items == [] and off.scorer is None and "switched off" in off.note
    monkeypatch.setattr(settings, "hr_attention_scorer", "isolation_forest")
    monkeypatch.setattr(anomaly.model, "_isolation_forest", lambda: None)
    anomaly.configure()
    missing = ScoreOutput(**(await score()).output)
    assert missing.items == [] and missing.scorer is None and "scikit-learn" in missing.note


async def test_a_viewer_is_refused_and_another_org_sees_nothing_of_these_books(offline):
    viewer = await score(BOB)
    assert (viewer.ok, viewer.error) == (False, "forbidden")
    other = await score(DAVE)  # an admin, but of another organization: the books are not theirs
    assert (other.ok, other.error, other.output) == (False, "books_not_found", None)
    assert "variance" not in json.dumps([p for _, _, p, _ in offline])


async def test_it_has_no_side_effects_the_ledger_books_and_package_are_unchanged():
    ledger, books = MemoryLedger(), bk.demo_books()
    before = books.model_dump_json()

    def source(_p, _e, _per):
        return books

    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )
    first = await service.start_close(ALICE, "acme-us", "2026-11", "a")
    drafts = await ledger.entries(CAROL, "t", "acme-us", "2026-11")
    res = await run_tool(ALICE, ToolCall(tool="score_anomalies", arguments=ARGS), "a", wiring._reg())
    assert res.ok
    second = await service.start_close(ALICE, "acme-us", "2026-11", "b")
    assert await ledger.entries(CAROL, "t", "acme-us", "2026-11") == drafts
    assert books.model_dump_json() == before
    assert json.dumps(first["package"], sort_keys=True) == json.dumps(second["package"], sort_keys=True)


def test_it_is_in_the_lock_and_annotated_read_only_on_every_transport():
    assert "score_anomalies" in lock.current() and "score_anomalies" in json.loads(lock.LOCK_PATH.read_text())
    spec = close_registry(ledger=MemoryLedger()).get("score_anomalies").spec
    assert spec.risk == RiskLevel.read and not spec.stores and "changes no entry" in spec.description
    hint = tool_annotations(spec)
    assert hint.read_only_hint is True and hint.destructive_hint is False
    listed = {t.name: t for t in _run(build_server(ALICE, close_registry(ledger=MemoryLedger())).list_tools())}
    assert listed["score_anomalies"].annotations.read_only_hint is True
    assert "score_anomalies" in {
        t.name for t in as_langchain_tools(close_registry(ledger=MemoryLedger()), ALICE, thread_id="x")
    }


def _run(coro):
    import asyncio

    return asyncio.run(coro)


async def _resolve(access):
    return {"alice": ALICE, "bob": BOB}[access.subject]


def _post(client, user, scope):
    token = mint(user, audience=RESOURCE, scope=scope)
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "score_anomalies", "arguments": ARGS}}
    return client.post("/mcp", headers={**HEADERS, "Authorization": f"Bearer {token}"}, content=json.dumps(body))


def test_over_http_a_close_read_token_scores_and_one_without_the_scope_is_refused():
    with TestClient(build_app(close_registry(ledger=MemoryLedger()), resolve=_resolve), base_url=RESOURCE) as client:
        ok = _post(client, "alice", "close:read")
        assert ok.status_code == 200
        result = ok.json()["result"]
        out = result.get("structuredContent") or json.loads(result["content"][0]["text"])
        assert out["ok"] is True and out["output"]["scorer"]["name"] == "baseline" and out["output"]["items"]
        assert _post(client, "alice", "ledger:read").status_code == 403  # no close:read: not even connected
