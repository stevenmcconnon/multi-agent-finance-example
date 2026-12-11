"""Version experiments: the guardrail (accounting identical across versions on every scenario book) and the cohort
report's arithmetic and rollback rule (evals/cohorts.py). The first test's case ids are what
`close/versions.py cleared()` reads from the regression gate's baseline to allow a version to be assigned."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from finance_agents.close import graph, runlog, versions
from finance_agents.harness import runner
from test_close_scenarios import CASES, ORG, run

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cohorts  # noqa: E402


@pytest.fixture(autouse=True)
def reset():
    runner.IDEMPOTENCY = {}
    yield
    graph.configure()
    versions.configure()


async def under(version: str, case: dict) -> dict:
    versions.configure(versions.Rollout(pins={str(ORG): version}), lambda: set(versions.VERSIONS))
    return await run(case)


def accounting(got: dict) -> dict:
    """Everything that is accounting, and the explanations: what a version may never change."""
    pkg = got["started"].get("package", {})
    return {
        "before": got["started"]["status"],
        "outcome": runlog.outcome(got["report"]),
        "package_entries": sorted((e["source"], str(e["lines"])) for e in pkg.get("entries", [])),
        "package_people": sorted(f["id"] for f in pkg.get("needs_a_person", [])),
        "package_timing": sorted(f["id"] for f in pkg.get("timing", [])),
        "commentary": sorted((c["account"], c["text"], c["grounded"]) for c in got["report"]["commentary"]),
    }


@pytest.mark.parametrize(
    "version,case", [pytest.param(v, c, id=f"{v}-{c['id']}") for v in versions.VERSIONS for c in CASES]
)
async def test_accounting_identical(version, case, audit_sink):
    """The experiment's guardrail. For the control this compares a run with itself; for a challenger a failure here is a
    bug in the version definition, never a result."""
    control, candidate = await under(versions.CONTROL, case), await under(version, case)
    assert candidate["report"]["release"]["version"] == version
    assert accounting(candidate) == accounting(control)


async def test_the_versions_differ_in_something_a_person_can_see(audit_sink):
    """Otherwise the experiment is vacuous: the same accounting could mean nothing differed at all."""
    case = next(c for c in CASES if c["id"] == "full_demo_month")
    names = {}
    for v in versions.VERSIONS:
        got = await under(v, case)
        names[v] = got["started"]["package"]["review"]["worth_a_look"]["scorer"]["name"]
    assert len(set(names.values())) == len(versions.VERSIONS), names


# ---------- the interval ----------
def test_wilson_matches_the_published_values():
    lo, hi = cohorts.wilson(0, 10)
    assert (round(lo, 4), round(hi, 4)) == (0.0, 0.2775)
    lo, hi = cohorts.wilson(5, 10)
    assert (round(lo, 4), round(hi, 4)) == (0.2366, 0.7634)


def test_newcombe_matches_the_worked_example_from_the_paper():
    # Newcombe (1998), Statistics in Medicine 17:873, example 1: 56/70 against 48/80, method 10
    d, lo, hi = cohorts.newcombe(56, 70, 48, 80)
    assert (round(d, 4), round(lo, 4), round(hi, 4)) == (0.2, 0.0524, 0.3339)


def test_a_verdict_says_when_the_sample_is_too_small_whatever_the_gap():
    assert "too few pairs" in cohorts.verdict((0, 20), (20, 20), (9, 3))  # a huge gap, a tiny sample
    assert cohorts.verdict((50, 100), (51, 100), (40, 40)).startswith("not distinguishable")
    assert cohorts.verdict((10, 100), (50, 100), (40, 40)).startswith("distinguishable")
    assert cohorts.verdict((0, 0), (1, 2), (40, 40)) == "no data on one side"


# ---------- the numbers from a log ----------
def record(version, status="closed", approved=(), rejected=None, grounded=(), human=(), ranked=(), entries=()):
    return {
        "organization": "o", "entity": version, "release": {"version": version},
        "outcome": {
            "status": status,
            "entries": [{"id": i, "source": s, "lines": [], "status": "x"} for i, s in entries],
            "findings": [{"id": h, "treatment": "human"} for h in human],
        },
        "decision": {"approved": list(approved), "rejected": rejected or {}},
        "explanations": [{"grounded": g} for g in grounded],
        "attention_ranked": list(ranked),
        "timings": {"decision_seconds": 3600.0},
    }  # fmt: skip


def test_stats_count_what_the_report_prints():
    rows = [
        record("v1", approved=["a"], rejected={"b": "no"}, entries=[("a", "f:a"), ("b", "f:b")], grounded=[True, False],
               human=["h"], ranked=["f:x", "f:y", "f:z", "f:b", "h"]),
        record("v1", status="failed"),
    ]  # fmt: skip
    s = cohorts.stats(rows)["v1"]
    assert (s.runs, s.failed, s.proposed, s.approved, s.rejected) == (2, 1, 2, 1, 1)
    assert (s.explanations, s.withheld, s.needs_a_person) == (2, 1, 1)
    assert dict(s.reasons) == {"no": 1}
    # f:b (rejected) is ranked 4th, outside the top 3; "h" (needs a person) is 5th: neither is a hit, both are scored
    assert (s.attention_items, s.attention_hits) == (2, 0)


# ---------- the rollback rule ----------
def stat(runs, withheld=0, explanations=20, failed=0):
    return cohorts.Stats("x", runs=runs, withheld=withheld, explanations=explanations, failed=failed)


def test_the_rule_waits_for_enough_runs():
    assert cohorts.rollback_recommendation(stat(100), stat(29, withheld=20)).action == "insufficient_data"


def test_the_rule_recommends_the_kill_switch_on_withheld_explanations_or_failed_runs():
    ok = cohorts.rollback_recommendation(stat(100, withheld=2), stat(100, withheld=4))
    assert ok.action == "keep"
    bad = cohorts.rollback_recommendation(stat(100, withheld=2), stat(100, withheld=8))  # 10% -> 40% of explanations
    assert bad.action == "kill_switch" and "withheld explanations" in bad.reasons[0]
    failing = cohorts.rollback_recommendation(stat(100), stat(100, failed=12))
    assert failing.action == "kill_switch" and "failed runs" in failing.reasons[0]
    assert cohorts.rollback_recommendation(stat(100), stat(100, failed=10)).action == "keep"  # at the margin, not over


def test_the_rule_only_recommends():
    """A pure function of two Stats: it returns a value and changes no table, so a person flips the switch."""
    versions.configure(versions.Rollout(percent={"v2": 20}))
    before = versions._rollout
    assert cohorts.rollback_recommendation(stat(100), stat(100, failed=50)).action == "kill_switch"
    assert versions._rollout is before and not before.kill_switch


def test_the_committed_report_is_labelled_simulated_and_refuses_to_conclude():
    meta, records = cohorts.load()
    text = cohorts.report(meta, records)
    assert "SIMULATED" in text and "not on real traffic" in text and "too few pairs to conclude anything" in text
    assert "distinguishable:" not in text.replace("not distinguishable:", "")
