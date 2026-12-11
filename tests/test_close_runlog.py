"""The close run log: one redacted record per finished close, a failing sink never fails the close."""

# ruff: noqa: F401, F811  (the autouse fixture is imported)
from __future__ import annotations

import json
import logging

from close_versions_helpers import ALICE, CAROL, ENTITY, ORG, PERIOD, pin, reset, setup
from finance_agents.close import CLOSE_AGENT_VERSION, runlog, service
from finance_agents.close import books as bk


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
