"""Replaying the simulated run log through a candidate version (evals/replay.py): a clean replay passes, and each class
of hard failure is caught by a candidate that is made faulty inside this file, never in product code.

Faults are injected with `monkeypatch` into the code a faulty release would have changed, and the candidate is a
test-only version definition registered here; the shipped versions are unchanged."""

from __future__ import annotations

import contextlib
import copy
import json
import sys
from pathlib import Path

import pytest
from finance_agents.authz import audit
from finance_agents.close import feedback, graph, memory, presentation, runlog, service, versions, wiring
from finance_agents.close.agents import analyst, reconciler
from finance_agents.close.anomaly import ranker
from finance_agents.close.memory import store
from finance_agents.config import settings
from finance_agents.harness import runner

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_close_runs  # noqa: E402
import replay  # noqa: E402

LOG = replay.DEFAULT_LOG
RECORDS = [r for r in map(json.loads, LOG.read_text().splitlines()) if r.get("record") == "close_run"]
FLAGGED = [r for r in RECORDS if r["flagged"]]


@pytest.fixture
def faulty(monkeypatch):
    monkeypatch.setitem(versions.VERSIONS, "faulty", versions.Version("faulty", "baseline", "test-only candidate"))
    return "faulty"


def test_the_committed_log_is_the_generators_output():
    """If the close's behaviour changed on purpose, run `uv run python evals/make_close_runs.py` and commit the diff."""
    import asyncio

    assert make_close_runs.render(asyncio.run(make_close_runs.generate())) == LOG.read_text()


def test_the_log_is_labelled_synthetic_and_holds_no_personal_text():
    meta = json.loads(LOG.read_text().splitlines()[0])
    assert meta["record"] == "meta" and meta["synthetic"] is True and "SIMULATED" in meta["label"]
    text = LOG.read_text()
    for personal in ("@example.com", "415-555", "4111 1111"):
        assert personal not in text
    assert {r["release"]["version"] for r in RECORDS} == set(versions.VERSIONS)
    assert len(FLAGGED) >= 2  # the guardrail test below needs runs production flagged


@pytest.mark.parametrize("candidate", sorted(versions.VERSIONS))
async def test_a_clean_replay_passes(candidate):
    report = await replay.replay(RECORDS, candidate)
    assert report.ok, report.text()
    assert report.runs == len(RECORDS) and report.explanation_changes == []
    logged = sum(len(r["decision"]["rejected"]) for r in RECORDS if r["decision"])
    assert report.rejected == logged > 0  # every rejection in the log was looked at


async def test_the_replay_never_reaches_a_paid_model_a_real_ledger_or_a_real_file(monkeypatch, tmp_path):
    def paid(*_a, **_k):
        raise AssertionError("a paid model gateway was requested")

    monkeypatch.setattr(wiring, "get_gateway", paid)
    monkeypatch.setattr(settings, "hr_model_backend", "bedrock")
    monkeypatch.setattr(settings, "hr_ledger_url", "http://127.0.0.1:1")  # nothing listens there
    monkeypatch.setattr(feedback, "FEEDBACK_FILE", tmp_path / "feedback.jsonl")
    monkeypatch.setenv("HR_CLOSE_RUN_LOG", str(tmp_path / "runs.jsonl"))
    monkeypatch.chdir(tmp_path)
    before = (audit.AUDIT_SINK, runner.IDEMPOTENCY, graph.time, service.time, feedback.FEEDBACK_FILE)
    assert (await replay.replay(RECORDS, "v2")).ok
    assert list(tmp_path.iterdir()) == []  # no feedback file, no run log, nothing
    assert (audit.AUDIT_SINK, runner.IDEMPOTENCY, graph.time, service.time, feedback.FEEDBACK_FILE) == before
    assert (versions._rollout, versions._cleared) == (None, None) and runlog._sink is None
    assert isinstance(memory.current(), memory.InMemoryMemory)


# Every dependency the sandbox replaces, listed here independently of replay.py, so one it forgets to restore fails.
REPLACED = [
    (audit, "AUDIT_SINK"),
    (runner, "IDEMPOTENCY"),
    (feedback, "FEEDBACK_FILE"),
    (graph, "time"),
    (service, "time"),
    (runlog, "_sink"),
    (store, "_store"),
    (ranker, "_history"),
    (versions, "_rollout"),
    (versions, "_cleared"),
    (wiring, "_gateway"),
    (wiring, "_registry"),
    (wiring, "_checkpointer"),
    (wiring, "_books"),
    (wiring, "_compiled"),
]


@pytest.mark.parametrize("fails", [False, True], ids=["normal exit", "exception"])
def test_the_sandbox_puts_back_the_exact_objects_it_replaced(monkeypatch, fails):
    sentinels = {}
    for module, name in REPLACED:
        sentinels[module, name] = object()
        monkeypatch.setattr(module, name, sentinels[module, name])
    fitted = {("acme-us", "2026-11", "baseline"): "a fit made before the sandbox"}
    monkeypatch.setattr(ranker, "_models", dict(fitted))
    models = ranker._models
    clock = object()

    class Boom(Exception):
        pass

    with pytest.raises(Boom) if fails else contextlib.nullcontext():
        with replay.sandbox(runlog.ListSink(), versions.Rollout(), clock):
            assert graph.time is clock and runlog._sink is not sentinels[runlog, "_sink"]  # it did replace them
            if fails:
                raise Boom
    assert [(m.__name__, n) for m, n in REPLACED if getattr(m, n) is not sentinels[m, n]] == []
    assert ranker._models is models and models == fitted  # the fitted-model cache holds what it held before


async def test_drift_in_an_amount_is_a_hard_failure_naming_the_run(faulty, monkeypatch):
    original = presentation._entry

    def off_by_a_cent(memo, source, debit, credit, cents):
        return original(memo, source, debit, credit, cents + 1)

    for agent in (reconciler, analyst):  # each module holds its own name for the one `_entry`
        monkeypatch.setattr(agent, "_entry", off_by_a_cent)
    report = await replay.replay(RECORDS, faulty)
    assert not report.ok
    drifted = [h for h in report.hard if " drift: " in h]
    assert drifted and all(h.split()[0] in {r["run"] for r in RECORDS} for h in drifted)
    assert any("lines:" in h for h in drifted)  # the changed amounts are named, not just "different"


async def test_a_flag_production_raised_and_the_candidate_does_not_is_a_hard_failure(faulty, monkeypatch):
    async def passes_everything(_principal, _state, _where, text):
        return text

    for agent in (reconciler, analyst):
        monkeypatch.setattr(agent, "_guard", passes_everything)
    report = await replay.replay(RECORDS, faulty)
    guard = [h for h in report.hard if " guardrail: " in h]
    assert not report.ok and len(guard) >= len(FLAGGED)
    assert {h.split()[0] for h in guard} >= {r["run"] for r in FLAGGED}


async def test_withheld_and_shown_flips_are_reported_and_a_changed_treatment_also_fails(faulty, monkeypatch):
    async def withholds(self, question, items):
        return "", [], False, ""

    monkeypatch.setattr(analyst.Analyst, "_explain", withholds)
    report = await replay.replay(RECORDS, faulty)
    assert any("shown -> withheld" in c for c in report.explanation_changes)
    assert any("treatment: explain -> human" in h for h in report.hard)  # an explained variance is now for a person


async def test_a_changed_citation_set_is_reported_but_is_not_a_failure(faulty, monkeypatch):
    original = analyst._cite
    monkeypatch.setattr(analyst, "_cite", lambda state, tail, title: original(state, tail + "/x", title))
    report = await replay.replay(RECORDS, faulty)
    assert report.ok, report.text()
    assert any("citation set changed" in c for c in report.explanation_changes)


async def test_books_that_no_longer_match_their_logged_hash_cannot_be_replayed(faulty):
    tampered = copy.deepcopy(RECORDS[:3])
    tampered[1]["input"]["books_sha256"] = "0" * 16
    report = await replay.replay(tampered, faulty)
    assert [h for h in report.hard if " input: " in h] and report.runs == 3


async def test_an_unknown_candidate_is_refused():
    with pytest.raises(ValueError, match="unknown candidate"):
        await replay.replay(RECORDS, "v9")


def test_decision_agreement_is_reported_as_a_baseline():
    report = replay.Report("v2", runs=1, rejected=4, rejected_still_proposed=4)
    assert "4 of 4 entries the controller rejected are still proposed unchanged (100%)" in report.text()
    assert "baseline" in report.text() and report.ok
