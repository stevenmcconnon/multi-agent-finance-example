"""The gate's comparison, a pure function of two scorecards (evals/gate.py)."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gate import compare  # noqa: E402

BASE = {
    "agent_version": "v1",
    "datasets": {"a.jsonl": {"rows": 2, "sha256": "x"}},
    "suites": {"s": {"entry": {"passed": 2, "total": 2}}},
    "passing": ["s.py::t[one]", "s.py::t[two]"],
}


def changed(**edits):
    cur = copy.deepcopy(BASE)
    cur.update(edits)
    return cur


def test_identical_is_clean():
    assert compare(BASE, copy.deepcopy(BASE)) == ([], [])


def test_pass_rate_drop_and_named_case_fail():
    bad, _ = compare(BASE, changed(suites={"s": {"entry": {"passed": 1, "total": 2}}}, passing=["s.py::t[one]"]))
    assert any("pass rate fell: 2/2 -> 1/2" in b for b in bad)
    assert any("s.py::t[two]" in b for b in bad)


def test_case_that_no_longer_runs_is_a_missing_case():
    bad, _ = compare(BASE, changed(passing=["s.py::t[one]"], suites={"s": {"entry": {"passed": 1, "total": 1}}}))
    assert bad == ["1 previously passing case(s) no longer pass: s.py::t[two]"]


def test_shrunk_dataset_fails_even_when_everything_passes():
    bad, _ = compare(BASE, changed(datasets={"a.jsonl": {"rows": 1, "sha256": "y"}}))
    assert len(bad) == 1 and "a.jsonl shrank" in bad[0]
    assert compare(BASE, changed(datasets={}))[0]  # a deleted dataset too


def test_improvement_and_new_rows_pass_with_notes():
    cur = changed(
        datasets={"a.jsonl": {"rows": 3, "sha256": "y"}},
        suites={"s": {"entry": {"passed": 3, "total": 3}}},
        passing=[*BASE["passing"], "s.py::t[three]"],
    )
    bad, notes = compare(BASE, cur)
    assert bad == [] and len(notes) == 3  # category count, new case, grown dataset


def test_new_category_is_a_note_not_a_failure():
    suites = {"s": {**BASE["suites"]["s"], "pii": {"passed": 0, "total": 1}}}
    bad, notes = compare(BASE, changed(suites=suites))
    assert bad == [] and "new category s/pii" in notes


def test_vanished_category_fails():
    assert compare(BASE, changed(suites={"s": {}}, passing=BASE["passing"]))[0]
