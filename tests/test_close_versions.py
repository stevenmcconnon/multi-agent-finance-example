"""Agent versions as cohort experiments (close/versions.py) and the run log (close/runlog.py), offline."""

from __future__ import annotations

import asyncio
import json
import logging
from uuid import UUID

import pytest
from finance_agents.close import CLOSE_AGENT_VERSION, anomaly, cli, graph, runlog, service, versions, wiring
from finance_agents.close import books as bk
from finance_agents.close.ledger import MemoryLedger
from finance_agents.close.tools import close_registry, demo_source
from finance_agents.config import settings
from finance_agents.contracts import Principal
from finance_agents.gateway import FakeGateway
from finance_agents.observability import otel
from langgraph.checkpoint.memory import MemorySaver
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

ORG = UUID("00000000-0000-0000-0000-000000000001")
OTHER = UUID("00000000-0000-0000-0000-000000000002")
ALICE = Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"])
CAROL = Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"])
ENTITY, PERIOD = "acme-us", "2026-11"
ALL = lambda: set(versions.VERSIONS)  # noqa: E731 the regression gate cleared everything


def setup(source=demo_source) -> None:
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=source,
    )


@pytest.fixture(autouse=True)
def reset():
    yield
    wiring.configure()
    versions.configure()
    runlog.configure()
    anomaly.configure()


def pin(version: str, org: UUID = ORG) -> None:
    versions.configure(versions.Rollout(pins={str(org): version}), ALL)


# ---------- the two versions ----------
def test_the_control_is_todays_default_so_an_unconfigured_close_is_unchanged():
    assert versions.VERSIONS[versions.CONTROL].attention_scorer == anomaly.DEFAULT_SCORER
    assert versions.release_for(str(ORG), ENTITY).state() == {
        "version": "v1",
        "cohort": "control",
        "reason": "no_experiment",
        "bucket": versions.bucket(str(ORG), ENTITY),
    }


# ---------- assignment ----------
def test_assignment_is_a_pure_function_of_organization_and_entity():
    table = versions.Rollout(percent={"v2": 20})
    assert versions.assign("o", "e", table, {"v1", "v2"}) == versions.assign("o", "e", table, {"v1", "v2"})
    assert versions.bucket("o", "e") == versions.bucket("o", "e") != versions.bucket("o", "f")


def test_the_share_in_the_challenger_matches_the_table():
    # a hash of 1,000 invented pairs, so this checks the hash spreads evenly, not anything about real organizations
    table = versions.Rollout(percent={"v2": 20})
    got = sum(versions.assign(f"org{i}", "e", table, {"v1", "v2"}).version == "v2" for i in range(1000))
    assert 150 <= got <= 250


def test_ramping_up_never_moves_an_entity_back_to_the_control():
    pairs = [(f"org{i}", "acme-us") for i in range(300)]
    seen: set[tuple[str, str]] = set()
    for pct in (0, 10, 20, 50, 100):
        table = versions.Rollout(percent={"v2": pct})
        now = {p for p in pairs if versions.assign(*p, table, {"v1", "v2"}).version == "v2"}
        assert seen <= now
        seen = now
    assert len(seen) == 300


def test_a_pin_beats_the_rollout_and_the_kill_switch_beats_the_pin():
    org = next(o for o in (f"org{i}" for i in range(100)) if versions.bucket(o, "e") < 20)  # in the challenger's range
    both = {"v1", "v2"}
    assert versions.assign(org, "e", versions.Rollout(percent={"v2": 20}), both).reason == "rollout"
    pinned_control = versions.Rollout(percent={"v2": 20}, pins={org: "v1"})
    assert versions.assign(org, "e", pinned_control, both) == versions.Assignment(
        "v1", "control", "pinned", versions.bucket(org, "e")
    )
    pinned_challenger = versions.Rollout(pins={org: "v2"})
    assert versions.assign("other", "e", pinned_challenger, both).version == "v1"  # only that organization
    assert versions.assign(org, "e", pinned_challenger, both).version == "v2"
    killed = versions.Rollout(percent={"v2": 100}, pins={org: "v2"}, kill_switch=True)
    assert versions.assign(org, "e", killed, both) == versions.Assignment(
        "v1", "control", "kill_switch", versions.bucket(org, "e")
    )


def test_a_version_the_gate_has_not_cleared_is_never_assigned():
    table = versions.Rollout(percent={"v2": 100}, pins={"p": "v2"})
    assert versions.assign("o", "e", table, {"v1"}).reason == "not_cleared"
    assert versions.assign("p", "e", table, {"v1"}).version == "v1"


def test_a_bad_table_is_refused():
    for bad in ({"percent": {"v9": 5}}, {"percent": {"v1": 5}}, {"percent": {"v2": 101}}, {"pins": {"o": "v9"}}):
        with pytest.raises(ValueError):
            versions.Rollout(**bad)


def test_the_settings_table_fails_closed(monkeypatch, caplog):
    monkeypatch.setattr(settings, "hr_close_rollout", '{"percent": {"v2": 20}}')
    assert versions.rollout_from_env().percent == {"v2": 20}
    monkeypatch.setattr(settings, "hr_close_rollout", "{not json")
    with caplog.at_level(logging.WARNING):
        assert versions.rollout_from_env().kill_switch
    assert "every close runs the control" in caplog.text


# ---------- what the regression gate's baseline must say ----------
def baseline(agent_version: str = CLOSE_AGENT_VERSION, rows: int = 2, **listed: int) -> dict:
    passing = [f"test_cohorts.py::test_accounting_identical[{v}-case{i}]" for v, n in listed.items() for i in range(n)]
    return {"agent_version": agent_version, "datasets": {"close_scenarios.jsonl": {"rows": rows}}, "passing": passing}


def test_a_version_is_cleared_only_when_every_scenario_passes_for_it():
    assert versions.cleared(baseline(v2=2)) == {"v1", "v2"}
    assert versions.cleared(baseline(v2=1)) == {"v1"}  # one scenario missing
    assert versions.cleared(baseline()) == {"v1"}
    assert versions.cleared(baseline("older-agent", v2=2)) == {"v1"}  # a baseline for other code clears nothing new
    assert versions.cleared({}) == {"v1"}  # no baseline: fail closed
    assert versions.cleared(baseline(rows=0, v2=0)) == {"v1"}


def test_the_committed_baseline_is_read_and_the_default_is_fail_closed(tmp_path):
    assert versions.load_baseline(tmp_path / "missing.json") == {}
    assert versions.load_baseline(versions.BASELINE).get("agent_version") == CLOSE_AGENT_VERSION
    assert "v1" in versions.cleared(versions.load_baseline())


def test_the_challenger_is_assignable_under_a_rollout_when_the_committed_baseline_clears_it():
    assert versions.cleared(versions.load_baseline()) == {"v1", "v2"}  # `make eval-baseline` after a reviewed change
    versions.configure(versions.Rollout(pins={str(ORG): "v2"}))  # no injected "cleared": the real baseline decides
    assert versions.release_for(str(ORG), ENTITY).state()["version"] == "v2"
    assert versions.release_for(str(ORG), ENTITY).reason == "pinned"


# ---------- one assignment per run, kept through the decision ----------
async def test_the_assignment_is_stored_and_the_decision_uses_it_after_the_table_changed():
    setup()
    pin("v2")
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-sticky")
    assigned = (await graph._graph().aget_state(service._config("t-sticky"))).values["release"]
    assert assigned["version"] == "v2" and assigned["cohort"] == "challenger" and assigned["reason"] == "pinned"
    versions.configure(versions.Rollout(kill_switch=True), ALL)  # days later the table sends everyone to the control
    done = await service.decide(CAROL, "t-sticky", [e["id"] for e in started["package"]["entries"]])
    assert done["report"]["release"] == assigned
    # a retried start is idempotent and does not ask the table again either
    again = await service.start_close(ALICE, ENTITY, PERIOD, "t-sticky")
    assert again["report"]["release"] == assigned


async def test_the_scorer_follows_the_version_and_a_set_environment_value_still_wins(monkeypatch):
    seen = {}
    for version in ("v1", "v2"):
        setup()
        pin(version)
        out = await service.start_close(ALICE, ENTITY, PERIOD, f"t-{version}")
        seen[version] = out["package"]["review"]["worth_a_look"]["scorer"]["name"]
    assert seen == {"v1": "isolation_forest", "v2": "baseline"}
    monkeypatch.setattr(settings, "hr_attention_scorer", "off")
    setup()
    pin("v2")
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t-off")
    assert "worth_a_look" not in out["package"]["review"]


async def test_two_closes_of_different_versions_in_one_process_do_not_share_a_scorer():
    setup(lambda *_: bk.demo_books())  # the default source answers to the demo organization only
    versions.configure(versions.Rollout(pins={str(ORG): "v2", str(OTHER): "v1"}), ALL)
    bob = ALICE.model_copy(update={"org_id": OTHER, "org_slug": "other"})
    a, b = await asyncio.gather(
        service.start_close(ALICE, ENTITY, PERIOD, "t-a"), service.start_close(bob, ENTITY, PERIOD, "t-b")
    )
    names = [x["package"]["review"]["worth_a_look"]["scorer"]["name"] for x in (a, b)]
    assert names == ["baseline", "isolation_forest"]


async def test_the_root_span_names_the_version_and_cohort(monkeypatch):
    monkeypatch.setenv("OTEL_SDK_DISABLED", "false")
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(otel.privacy_processor())
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(otel, "_provider", provider)
    setup()
    pin("v2")
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-span")
    await service.decide(CAROL, "t-span", [e["id"] for e in started["package"]["entries"]])
    for name in ("close.prepare", "close.decide"):
        span = next(s for s in exporter.get_finished_spans() if s.name == name)
        assert span.attributes["close.release_version"] == "v2"
        assert span.attributes["close.release_cohort"] == "challenger"


async def test_the_package_carries_the_release_the_run_was_assigned():
    setup()
    pin("v2")
    out = await service.start_close(ALICE, ENTITY, PERIOD, "t-pkg")
    assert out["package"]["release"] == {
        "version": "v2",
        "cohort": "challenger",
        "reason": "pinned",
        "bucket": bucket(),
    }


def bucket() -> int:
    return versions.bucket(str(ORG), ENTITY)


def test_the_report_names_a_version_only_when_a_rollout_assigned_one(capsys):
    base = {"status": "closed", "entries": [], "posted": [], "trial_balance_sums_to_zero": True, "carried_forward": []}
    cli._print_report({**base, "release": versions.assign(str(ORG), ENTITY, versions.Rollout(), ALL()).state()})
    assert "Version" not in capsys.readouterr().out  # the control, no experiment: the demo output is unchanged
    pinned = versions.assign(str(ORG), ENTITY, versions.Rollout(pins={str(ORG): "v2"}), ALL())
    cli._print_report({**base, "release": pinned.state()})
    assert "Version v2 (challenger, pinned)" in capsys.readouterr().out


# ---------- the run log ----------
async def test_a_finished_close_leaves_one_record_with_no_memo_and_a_redacted_note():
    memo = "Refund J Smith card 4111 1111 1111 1111 jo@example.com"
    source = lambda *_: _books_with(memo)  # noqa: E731
    setup(source)
    sink = runlog.ListSink()
    runlog.configure(sink)
    pin("v2")
    ref = {"base": "demo", "mutations": [{"name": "add_bank_line", "memo": "recipe only"}]}
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-log", books_ref=ref)
    assert sink.records == []  # nothing is logged until the close finishes
    entry, *others = (e["id"] for e in started["package"]["entries"])  # every entry must be decided
    await service.decide(CAROL, "t-log", others, {entry: "ask jo@example.com or call 415-555-0134"})
    (rec,) = sink.records
    assert rec["record"] == "close_run" and rec["organization"] == str(ORG) and rec["entity"] == ENTITY
    assert rec["agent_version"] == CLOSE_AGENT_VERSION and rec["release"]["version"] == "v2"
    assert rec["input"]["books_ref"] == ref and rec["input"]["books_sha256"] == runlog.books_hash(_books_with(memo))
    assert rec["decision"]["rejected"] == {entry: "ask [redacted-email] or call [redacted-phone]"}
    assert rec["timings"]["decision_seconds"] >= 0
    by_id = {e["id"]: e["status"] for e in rec["outcome"]["entries"]}
    assert by_id[entry] == "draft" and {by_id[i] for i in others} == {"posted"}  # the rejected one never posts
    text = json.dumps(rec)
    for secret in (memo, "4111", "jo@example.com", "J Smith"):
        assert secret not in text


async def test_a_sink_that_raises_does_not_fail_the_close(caplog):
    class Broken:
        def write(self, record):
            raise OSError("disk full")

    setup()
    runlog.configure(Broken())
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-broken")
    with caplog.at_level(logging.WARNING):
        done = await service.decide(CAROL, "t-broken", [e["id"] for e in started["package"]["entries"]])
    assert done["status"] == "closed"
    assert "close run log write failed (OSError)" in caplog.text


async def test_no_sink_configured_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("HR_CLOSE_RUN_LOG", raising=False)
    monkeypatch.chdir(tmp_path)
    setup()
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-none")
    await service.decide(CAROL, "t-none", [e["id"] for e in started["package"]["entries"]])
    assert list(tmp_path.iterdir()) == []


async def test_the_file_sink_appends_json_lines(tmp_path, monkeypatch):
    path = tmp_path / "runs.jsonl"
    monkeypatch.setenv("HR_CLOSE_RUN_LOG", str(path))
    setup()
    started = await service.start_close(ALICE, ENTITY, PERIOD, "t-file")
    await service.decide(CAROL, "t-file", [e["id"] for e in started["package"]["entries"]])
    (line,) = path.read_text().splitlines()
    assert json.loads(line)["release"]["version"] == "v1"


def _books_with(memo: str) -> bk.Books:
    b = bk.demo_books()
    b.bank_lines.append(bk.CashLine(date="2026-11-30", amount_cents=-3500, memo=memo))  # type: ignore[arg-type]
    return b
