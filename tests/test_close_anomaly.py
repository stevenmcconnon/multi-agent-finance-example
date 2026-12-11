"""Attention ranking: it orders a controller's look and changes nothing else.

All history here is SYNTHETIC (close/anomaly_synthetic.py, seeded). The floors in the evaluation test are loose on
purpose: they catch a broken scorer, they are not a performance claim. The measured table is printed (pytest -s).
"""

from __future__ import annotations

import json
import statistics
import sys
from datetime import date
from uuid import UUID

import pytest
from finance_agents.close import anomaly, graph
from finance_agents.close import books as bk
from finance_agents.close.anomaly import Line, by_attention, fit, strip_attention, usd
from finance_agents.close.anomaly_synthetic import K, demo_history, evaluate, generate, table
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry
from finance_agents.config import settings
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from langgraph.checkpoint.memory import MemorySaver

ORG = UUID("00000000-0000-0000-0000-000000000001")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
SEEDS = range(10)
HAS_SKLEARN = anomaly._isolation_forest() is not None
needs_sklearn = pytest.mark.skipif(not HAS_SKLEARN, reason="the optional `ml` extra is not installed")


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "")  # the default
    anomaly.configure()
    yield
    graph.configure()
    anomaly.configure()


def history() -> list[Line]:
    return [s.line for s in generate(1, date(2024, 1, 1), 16)]


# ---------- the scorer ----------
def test_a_tenfold_line_ranks_first_and_says_why_in_computed_figures():
    h = history()
    usual = next(x for x in h if x.vendor == "Lexa Legal")
    odd = Line("6200", date(2025, 6, 4), usual.amount_cents * 10, "Lexa Legal")
    model = fit(h, "baseline")
    scores = model.lines([usual, odd])
    assert scores[1]["score"] > scores[0]["score"]
    median = model.typical["6200", "Lexa Legal"].median_cents
    assert scores[1]["reasons"][0] == f"{odd.amount_cents / median:.1f}x Lexa Legal's typical line ({usd(median)})"


def test_each_planted_kind_gets_its_own_reason_in_words():
    h = history()
    model = fit(h, "baseline")
    legal = next(x for x in h if x.vendor == "Lexa Legal")
    cases = {
        "first payment to NewCo": Line("6200", date(2025, 6, 4), 600_000, "NewCo"),
        "covers 12 months but is expensed in one": Line("6100", date(2025, 6, 4), 150_000, "Seatly", 12),
        "just under the $5,000.00 approval limit": Line("6200", date(2025, 6, 4), 495_000, "Lexa Legal"),
        "posted on a Saturday": Line("6200", date(2025, 6, 7), legal.amount_cents, "Lexa Legal"),
    }
    for want, line in cases.items():
        assert want in model.lines([line])[0]["reasons"], want
    twin = Line(legal.account, date(2025, 6, 4), legal.amount_cents, legal.vendor)
    second = model.lines([twin, Line(legal.account, date(2025, 6, 6), legal.amount_cents, legal.vendor)])
    assert "same amount to the same payee as another line within 7 days" in second[1]["reasons"]
    assert "same amount to the same payee as another line within 7 days" not in second[0]["reasons"]


def test_an_account_with_no_history_gets_no_score():
    assert fit(history(), "baseline").lines([Line("9999", date(2025, 6, 4), 100)]) == [None]


def test_the_run_is_reproducible_and_names_what_it_was_fitted_on():
    a, b = fit(history(), "baseline", "synthetic"), fit(history(), "baseline", "synthetic")
    assert a.info == b.info and len(a.info.history_hash) == 16 and a.info.history_source == "synthetic"
    other = fit([s.line for s in generate(2, date(2024, 1, 1), 16)], "baseline")
    assert other.info.history_hash != a.info.history_hash
    assert [s.line for s in generate(3, date(2024, 1, 1), 6)] == [s.line for s in generate(3, date(2024, 1, 1), 6)]


def test_no_model_is_ever_loaded_from_disk():
    for name in ("anomaly.py", "anomaly_synthetic.py"):
        source = (__import__("pathlib").Path(anomaly.__file__).parent / name).read_text()
        assert not any(w in source for w in ("import pickle", "import joblib", "import dill", "torch.load"))


def test_by_attention_puts_scored_items_first_and_is_the_identity_without_scores():
    items = [
        {"id": "a"},
        {"id": "b", "attention": {"score": 1.0}},
        {"id": "c", "attention": {"score": 5.0}},
        {"id": "d"},
    ]
    assert [x["id"] for x in by_attention(items)] == ["c", "b", "a", "d"]
    plain = [{"id": "a"}, {"id": "b"}]
    assert by_attention(plain) == plain


# ---------- measured, on synthetic data ----------
@needs_sklearn
def test_measured_on_synthetic_history_and_the_default_is_the_better_scorer():
    """Fit on 16 synthetic months, score the next 8 one month at a time, top five a month, ten seeds."""
    print("\n" + table(SEEDS))
    base = [evaluate(s, "baseline") for s in SEEDS]
    forest = [evaluate(s, "isolation_forest") for s in SEEDS]
    random_p = statistics.mean(r.random_precision for r in base)
    # Floors are loose and justified: showing 5 random lines a month would find about `random_p` of them.
    assert statistics.mean(r.precision for r in base) > 2 * random_p
    assert statistics.mean(r.precision for r in forest) > 3 * random_p
    assert statistics.mean(r.recall for r in forest) > 0.6
    # Why the default is what it is: the forest beat the baseline on both measures, so the default stays the forest.
    # If this fails after a change, either fix the regression or change DEFAULT_SCORER and ADR 0013.
    assert statistics.mean(r.precision for r in forest) > statistics.mean(r.precision for r in base)
    assert statistics.mean(r.recall for r in forest) > statistics.mean(r.recall for r in base)
    assert anomaly.DEFAULT_SCORER == "isolation_forest"
    assert K == anomaly.WORTH_A_LOOK_N


def test_the_baseline_alone_clears_a_loose_floor_with_no_dependency():
    base = [evaluate(s, "baseline") for s in SEEDS]
    random_p = statistics.mean(r.random_precision for r in base)
    assert statistics.mean(r.precision for r in base) > 2 * random_p
    assert statistics.mean(r.recall for r in base) > 0.4


# ---------- the close: suggestions that change nothing ----------
async def run_close(thread: str, change=None) -> tuple[dict, dict]:
    def source(_p, _e, _per) -> bk.Books:
        b = bk.demo_books()
        if change:
            change(b)
        return b

    graph.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=source,
    )
    started = await graph.start_close(ALICE, "acme-us", "2026-11", thread)
    done = await graph.decide(CAROL, thread, [e["id"] for e in started["package"]["entries"]])
    return started["package"], done["report"]


def dumped(x: dict) -> str:
    return json.dumps(strip_attention(x), sort_keys=True)


async def test_entries_findings_and_statuses_are_identical_with_the_scorer_off_on_or_missing(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "off")
    package_off, report_off = await run_close("off")
    assert "attention" not in json.dumps(package_off) and "worth_a_look" not in json.dumps(package_off)
    assert "attention" not in json.dumps(report_off)

    runs = {"baseline": ("baseline", False)}
    if HAS_SKLEARN:
        runs["isolation_forest"] = ("isolation_forest", False)
        runs["missing"] = ("isolation_forest", True)
    for label, (scorer, hide_sklearn) in runs.items():
        monkeypatch.setattr(settings, "hr_attention_scorer", scorer)
        anomaly.configure()
        with monkeypatch.context() as m:
            if hide_sklearn:
                m.setitem(sys.modules, "sklearn.ensemble", None)  # `from sklearn.ensemble import ...` now fails
            package, report = await run_close(label)
        assert dumped(package) == dumped(package_off), label
        assert dumped(report) == dumped(report_off), label
        assert package["review"]["worth_a_look"]["label"].startswith("A model's suggestion"), label
        if hide_sklearn:
            assert package["review"]["worth_a_look"]["scorer"] is None
            assert "scikit-learn" in package["review"]["worth_a_look"]["note"]
            assert "attention" not in json.dumps(report)
        else:
            assert any("attention" in f for f in report["findings"]), label


async def test_flagged_variances_carry_attention_whose_figures_come_from_the_books(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "baseline")
    package, report = await run_close("variance")
    variance = next(f for f in report["findings"] if f["id"] == "variance:6100:2026-11")
    attention = variance["attention"]
    assert attention["reasons"][0].startswith("$8,100.00 is ")  # the account's November total, from the books
    assert "typical month" in attention["reasons"][0] and "history months" in attention["reasons"][0]
    assert variance["amount_cents"] == 310_000 and variance["treatment"] == "explain"  # the figures are unchanged
    reclass = next(f for f in report["findings"] if f["kind"] == "prepaid_reclass")
    assert "attention" in reclass and reclass["amount_cents"] == 330_000


async def test_worth_a_look_is_short_labelled_cites_its_history_and_skips_what_is_already_flagged(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "baseline")

    def many(b: bk.Books) -> None:
        for day in range(1, 9):  # eight Sunday/Saturday lines nobody flagged
            b.expense_detail.append(
                bk.ExpenseLine(
                    account="6100",
                    date=date(2026, 11, 7 if day % 2 else 8),
                    amount_cents=day * 10_000,
                    memo="Cloudhost",
                )
            )

    package, _ = await run_close("look", many)
    look = package["review"]["worth_a_look"]
    assert len(look["items"]) == anomaly.WORTH_A_LOOK_N
    assert look["scorer"]["history_source"].startswith("synthetic") and len(look["scorer"]["history_hash"]) == 16
    assert all("memo" not in i and i["attention"]["reasons"] for i in look["items"])  # untrusted text never rides along


def test_too_little_history_is_no_score_with_a_note_not_an_error(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "baseline")
    ranker = anomaly.ranker_for("other-entity", "2026-11")
    assert ranker and ranker.model is None and "history lines" in ranker.note
    assert ranker.worth_a_look([], set())["items"] == []


def test_demo_history_is_synthetic_and_only_for_the_demo_entity():
    lines, source = demo_history("acme-us", "2026-11")
    assert source.startswith("synthetic") and lines and max(x.date for x in lines) < date(2026, 11, 1)
    assert demo_history("someone-else", "2026-11") == ([], "none")


async def test_a_line_already_flagged_is_not_suggested_again(monkeypatch):
    monkeypatch.setattr(settings, "hr_attention_scorer", "baseline")
    package, _ = await run_close("flagged")
    ranker = anomaly.ranker_for("acme-us", "2026-11")
    assert ranker and ranker.model
    license_line = next(x for x in bk.demo_books().expense_detail if x.amount_cents == 360_000)
    assert ranker.line(license_line)["reasons"]  # on its own it would be suggested: 12 months expensed in one
    assert not any(i["amount_cents"] == 360_000 for i in package["review"]["worth_a_look"]["items"])
