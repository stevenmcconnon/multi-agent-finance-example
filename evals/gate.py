"""Regression gate for the offline evaluation suites.

    uv run --extra dev python evals/gate.py          # run the suites, compare with evals/baseline.json, exit 1 if worse
    uv run --extra dev python evals/gate.py --write  # run the suites, rewrite evals/baseline.json (a person commits it)

It runs `evals/` (the close and rag suites and test_gate.py) in process, records every case's outcome, and builds a
scorecard: pass counts per suite and category, the row count and content hash of each dataset, and every passing
case id. `compare` is a pure function of two
scorecards. See evals/README.md, "Regression gate".
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest
from finance_agents.close import CLOSE_AGENT_VERSION

ROOT = Path(__file__).resolve().parents[1]
DATASETS = [ROOT / "evals" / "close" / "datasets", ROOT / "evals" / "rag" / "datasets"]
BASELINE = ROOT / "evals" / "baseline.json"
SCORECARD = ROOT / "data" / "eval-scorecard.json"  # data/ is git-ignored: a run's output, never committed


class _Collector:
    """pytest plugin: case id -> "pass" | "gap" (strict xfail, a known gap) | "fail" | "skip"."""

    def __init__(self) -> None:
        self.outcomes: dict[str, str] = {}

    def pytest_runtest_logreport(self, report: Any) -> None:
        if report.when == "call":
            state = "gap" if hasattr(report, "wasxfail") else {"passed": "pass", "failed": "fail"}.get(report.outcome)
        elif report.outcome == "failed":
            state = "fail"  # a fixture or setup error
        elif report.when == "setup" and report.outcome == "skipped":
            state = "skip"
        else:
            return
        self.outcomes[report.nodeid.rsplit("/", 1)[-1]] = state or "skip"


def _categories() -> dict[str, str]:
    """Scenario id -> its dataset category; every other test is its own category (the test function's name)."""
    rows = (
        json.loads(x)
        for x in (ROOT / "evals" / "close" / "datasets" / "close_scenarios.jsonl").read_text().splitlines()
        if x.strip()
    )
    return {r["id"]: r["category"] for r in rows}


def scorecard(outcomes: dict[str, str]) -> dict[str, Any]:
    cats = _categories()
    suites: dict[str, dict[str, dict[str, int]]] = {}
    for node, state in sorted(outcomes.items()):
        file, _, test = node.partition("::")
        name, _, case = test.partition("[")
        category = cats.get(case.rstrip("]"), name) if file == "test_close_scenarios.py" else name
        cell = suites.setdefault(file.removesuffix(".py"), {}).setdefault(category, {"passed": 0, "total": 0})
        cell["total"] += 1
        cell["passed"] += state == "pass"
    datasets = {
        p.name: {"rows": len([x for x in p.read_text().splitlines() if x.strip()]), "sha256": _sha(p)}
        for p in sorted(f for d in DATASETS for f in d.glob("*.jsonl"))
    }
    return {
        "agent_version": CLOSE_AGENT_VERSION,
        "datasets": datasets,
        "suites": suites,
        "passing": sorted(n for n, s in outcomes.items() if s == "pass"),
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def compare(baseline: dict[str, Any], current: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(regressions, notes). Any regression fails the gate; notes are improvements to record with the baseline."""
    bad: list[str] = []
    notes: list[str] = []
    for suite, cats in baseline["suites"].items():
        for cat, b in cats.items():
            c = current["suites"].get(suite, {}).get(cat)
            if c is None:
                bad.append(f"category {suite}/{cat} is gone ({b['passed']}/{b['total']} before)")
            elif c["passed"] * b["total"] < b["passed"] * c["total"]:  # compared as fractions, no float
                bad.append(
                    f"category {suite}/{cat} pass rate fell: {b['passed']}/{b['total']} -> {c['passed']}/{c['total']}"
                )
            elif (c["passed"], c["total"]) != (b["passed"], b["total"]):
                notes.append(f"category {suite}/{cat}: {b['passed']}/{b['total']} -> {c['passed']}/{c['total']}")
    lost = sorted(set(baseline["passing"]) - set(current["passing"]))
    if lost:
        bad.append(f"{len(lost)} previously passing case(s) no longer pass: " + ", ".join(lost))
    gained = sorted(set(current["passing"]) - set(baseline["passing"]))
    if gained:
        notes.append(f"{len(gained)} case(s) pass that the baseline does not list: " + ", ".join(gained))
    for name, b in baseline["datasets"].items():
        c = current["datasets"].get(name)
        if c is None or c["rows"] < b["rows"]:
            bad.append(
                f"dataset {name} shrank or is gone ({b['rows']} -> {c['rows'] if c else 0} rows) without a new baseline"
            )
        elif c != b:
            notes.append(f"dataset {name}: {b['rows']} -> {c['rows']} rows, content changed")
    notes += [f"new dataset {n}" for n in sorted(set(current["datasets"]) - set(baseline["datasets"]))]
    notes += [
        f"new category {s}/{k}"
        for s, cats in current["suites"].items()
        for k in cats
        if k not in baseline["suites"].get(s, {})
    ]
    if baseline["agent_version"] != current["agent_version"]:
        notes.append(f"agent version {baseline['agent_version']} -> {current['agent_version']}")
    return bad, notes


def table(card: dict[str, Any]) -> str:
    rows = [f"agent version {card['agent_version']}", f"{'suite / category':52} pass"]
    for suite, cats in card["suites"].items():
        rows += [f"{suite + ' / ' + cat:52} {v['passed']}/{v['total']}" for cat, v in cats.items()]
    rows += [f"dataset {n:28} {d['rows']} rows  {d['sha256']}" for n, d in card["datasets"].items()]
    return "\n".join(rows)


def main(argv: list[str]) -> int:
    collector = _Collector()
    pytest.main([str(ROOT / "evals"), "-q", "-p", "no:cacheprovider", "--no-header", "-rN"], plugins=[collector])
    card = scorecard(collector.outcomes)
    SCORECARD.parent.mkdir(exist_ok=True)
    SCORECARD.write_text(json.dumps(card, indent=2) + "\n")
    print("\n" + table(card))
    if "--write" in argv:
        BASELINE.write_text(json.dumps(card, indent=2) + "\n")
        print(f"\nwrote {BASELINE.relative_to(ROOT)}; review the diff and commit it")
        return 0
    bad, notes = compare(json.loads(BASELINE.read_text()), card)
    for n in notes:
        print(f"note: {n}")
    if notes and not bad:
        print("improvements or new rows: run `make eval-baseline` and commit evals/baseline.json")
    for b in bad:
        print(f"REGRESSION: {b}")
    print("eval gate: " + ("FAILED" if bad else "ok"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
