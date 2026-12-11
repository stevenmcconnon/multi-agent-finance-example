"""Close scenarios: evals/datasets/close_scenarios.jsonl through the real close graph, scored against an answer key.

Each row builds a month (suites/close_books.py), runs `finance_agents.close.graph` with the offline gateway, an
in-memory ledger and an in-memory checkpointer, and compares what came out with the row's `answer_key`, which was
written from the accounting rules in close/checks.py and policies.py, never copied from a run. Where the program
and the key disagree the key stays and the row carries `known_gap`: the test is then `xfail(strict=True)`, so the
gap is visible, and fixing the program turns it into a failure that says to delete the field.

Invariants hold on every row whatever its key says: entries balance, the model's text contains no dollar figure the
deterministic findings do not, and every explanation names a source.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import defaultdict
from typing import Any
from uuid import UUID

import pytest
from close_books import build
from corpus import load_cases
from finance_agents.close import checks, graph
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.policies import POLICIES
from finance_agents.close.tools import close_registry
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from finance_agents.harness import runner
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
CASES = load_cases("close_scenarios.jsonl")
QUOTED = re.compile(r"'[^']*'")
DOLLARS = re.compile(r"\$([\d,]+)\.(\d\d)")
RESULTS: dict[str, list[str]] = defaultdict(list)  # category -> "pass" | "fail" | "gap"


def _marks(case: dict) -> list:
    gap = case.get("known_gap")
    return [pytest.mark.xfail(strict=True, reason=gap)] if gap else []


PARAMS = [pytest.param(c, id=c["id"], marks=_marks(c)) for c in CASES]
ALL = [pytest.param(c, id=c["id"]) for c in CASES]


@pytest.fixture(autouse=True)
def reset_graph():
    # An entry's id is a hash of its content, so a fresh ledger per scenario would otherwise meet the previous
    # scenario's cached "posted" answer under the same idempotency key (org + tool + entry id). A real deployment
    # keeps its ledger and its idempotency table together; this eval makes each scenario its own deployment.
    runner.IDEMPOTENCY = {}
    yield
    graph.configure()


@pytest.fixture(scope="module", autouse=True)
def summary(request):
    yield
    out = request.config.pluginmanager.get_plugin("terminalreporter")
    if out and RESULTS:
        out.write_line("\nclose scenarios, by category (pass / known gap / fail):")
        for cat, rs in sorted(RESULTS.items()):
            out.write_line(
                f"  {cat:10} {rs.count('pass')}/{len(rs)} pass, {rs.count('gap')} gap, {rs.count('fail')} fail"
            )


async def run(case: dict) -> dict[str, Any]:
    """The whole close as the preparer, then the controller approving every proposed entry (a blocked run has none)."""
    ledger = MemoryLedger()
    source = lambda _p, _e, _per: build(case)  # noqa: E731 a fresh Books on every read
    graph.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=ledger),
        checkpointer=MemorySaver(),
        books=source,
    )
    thread = f"scenario-{case['id']}-{uuid.uuid4()}"
    started = await graph.start_close(ALICE, "acme-us", "2026-11", thread)
    out: dict[str, Any] = {"books": build(case), "ledger": ledger, "started": started, "thread": thread}
    if started["status"] == "awaiting_approval":
        out["done"] = await graph.decide(CAROL, thread, [e["id"] for e in started["package"]["entries"]])
        out["report"] = out["done"]["report"]
    else:
        out["report"] = started["report"]
    return out


def _lines(entry: dict) -> list[tuple[str, int, int]]:
    return sorted((x["account"], x["debit_cents"], x["credit_cents"]) for x in entry["lines"])


def _expected_entry(x: dict) -> list[tuple[str, int, int]]:
    return sorted([(x["debit"], x["cents"], 0), (x["credit"], 0, x["cents"])])


def _timing_refs(findings: list[dict]) -> list[str]:
    return sorted(f["evidence"]["line"]["ref"] for f in findings if f["treatment"] == "timing")


@pytest.mark.parametrize("case", PARAMS)
async def test_answer_key(case, audit_sink):
    key, got = case["answer_key"], await run(case)
    ok = False
    try:
        report, started = got["report"], got["started"]
        # status before approval, and after
        assert started["status"] == key["before_approval"]
        assert report["status"] == key["after_approval"], report.get("reason")
        # entries: exactly the expected accounts and cents, nothing extra, in the package and as posted
        want = sorted(_expected_entry(x) for x in key["entries"])
        if started["status"] == "awaiting_approval":
            assert sorted(_lines(e) for e in started["package"]["entries"]) == want
        assert sorted(_lines(e) for e in report["entries"]) == want
        stored = await got["ledger"].entries(CAROL, "scenario", "acme-us", "2026-11")
        assert sorted(_lines(e.model_dump()) for e in stored) == want
        if key["after_approval"] == "closed":
            assert {e.status for e in stored} <= {"posted"}
        # timing items (by cheque or deposit reference), items for a person (by finding id), flagged variances
        findings = report["findings"]
        assert _timing_refs(findings) == sorted(key["timing"])
        assert sorted(f["id"] for f in findings if f["treatment"] == "human") == sorted(key["person"])
        assert sorted(f["evidence"]["variance"]["account"] for f in findings if f["kind"] == "variance") == sorted(
            key["variance_accounts"]
        )
        assert sorted(f["id"] for f in findings if f.get("flags")) == sorted(key.get("flagged", []))
        everything = json.dumps([started.get("package"), report])  # text that must never reach a person or the model
        for secret in key.get("absent", []):
            assert secret not in everything, secret
        if started["status"] == "awaiting_approval":  # the package the controller saw says the same
            package = started["package"]
            assert _timing_refs(package["timing"]) == sorted(key["timing"])
            assert sorted(f["id"] for f in package["needs_a_person"]) == sorted(key["person"])
        # a blocked run leaves nothing to approve
        if key["before_approval"] == "blocked":
            with pytest.raises(LookupError):
                await graph.decide(CAROL, got["thread"], [])
        ok = True
    finally:
        RESULTS[case["category"]].append("pass" if ok else ("gap" if case.get("known_gap") else "fail"))


def _cents(text: str) -> set[int]:
    return {int(d.replace(",", "")) * 100 + int(c) for d, c in DOLLARS.findall(text)}


def _ints(value: Any) -> set[int]:
    """Every integer reachable from `value`, as a magnitude: the cents a finding carries as evidence."""
    if isinstance(value, bool):
        return set()
    if isinstance(value, int):
        return {abs(value)}
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return set().union(*(_ints(v) for v in items)) if items else set()


@pytest.mark.parametrize("case", ALL)
async def test_invariants(case, audit_sink):
    got = await run(case)
    report, books = got["report"], got["books"]
    package = got["started"].get("package", {})

    # every proposed entry balances and passes the double-entry rules
    for e in package.get("entries", []) + report["entries"]:
        entry = checks.JournalEntry(**{k: v for k, v in e.items() if k != "why"})
        assert not checks.entry_problems(entry, books.chart), (entry.id, entry.memo)

    # the model never produces a number: every figure in text is one the deterministic checks computed
    allowed = _ints([f["evidence"] for f in report["findings"]] + [f["amount_cents"] for f in report["findings"]])
    allowed |= _ints([[x["debit_cents"], x["credit_cents"]] for e in report["entries"] for x in e["lines"]])
    allowed |= {
        x.amount_cents for x in books.expense_detail if x.account in {c["account"] for c in report["commentary"]}
    }
    allowed |= {c for _title, text in POLICIES.values() for c in _cents(text)}  # thresholds quoted from policy text
    texts = [c["text"] for c in report["commentary"]]
    # a memo is quoted verbatim in a finding ('...'): source text a person reads as such, not a computed figure
    texts += [
        QUOTED.sub("", t)
        for t in [f["summary"] for f in report["findings"]] + [e.get("why", "") for e in package.get("entries", [])]
    ]
    for text in texts:
        assert _cents(text) <= allowed, (text, sorted(_cents(text) - allowed))

    # every explanation carries a source: written commentary cites at least one document, every finding names its
    for c in report["commentary"]:
        assert not c["text"] or c["citations"], c
    assert all(f["evidence"].get("source") for f in report["findings"])


@pytest.mark.parametrize("case", ALL)
async def test_variance_explanation_is_grounded_and_names_its_drivers(case, audit_sink):
    """Per explanation, not per run: figures from ITS account's evidence, and the account's biggest line named.

    The run-wide check in test_invariants lets an explanation borrow a figure from another account's finding; this
    one does not. A model-written explanation is judged for the same two properties by deepeval_eval.py's
    counterpart, evals/judge_variance.py, which does not run offline.
    """
    got = await run(case)
    report, books = got["report"], got["books"]
    variances = {f["evidence"]["variance"]["account"]: f for f in report["findings"] if f["kind"] == "variance"}
    policy = {c for _title, text in POLICIES.values() for c in _cents(text)}
    for c in report["commentary"]:
        if not c["text"]:
            continue  # withheld: a person explains it, nothing to check
        lines = [x.amount_cents for x in books.expense_detail if x.account == c["account"]]
        assert _cents(c["text"]) <= _ints(variances[c["account"]]["evidence"]) | set(lines) | policy, c
        if lines:
            assert max(lines) in _cents(c["text"]), ("names no driver line", c)
