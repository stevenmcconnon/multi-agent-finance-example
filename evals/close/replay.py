"""Replay logged production closes through a CANDIDATE agent version and diff the result against what production did.

    uv run python evals/close/replay.py [--candidate v2] [--log evals/close/datasets/close_runs.jsonl]  # make replay

Each `close_run` record (services/finance_agents/close/runlog.py) names its books (a recipe, here), the version that ran
it and the controller's decision. The replay rebuilds the books, pins the candidate, runs the real graph and applies the
logged decision to whatever the candidate proposes. The flow:

  logged run -> rebuilt books (content hash checked: else the `input` failure, and the run is not replayed)
             -> candidate version pinned -> the real graph runs offline -> the logged decision is applied
             -> the candidate's outcome is diffed against the logged one into the classes below

It then reports:

  HARD FAILURES (exit 1)
    input      the rebuilt books no longer match the logged content hash, so the run cannot be replayed faithfully
    drift      any change in entries, amounts, finding treatment or level, or status
    guardrail  a finding production flagged (injection or redaction) that the candidate does not flag
  REPORTED, never failing
    decision agreement  entries the controller rejected that the candidate still proposes unchanged. The agent does not
                        learn from rejections yet, so today this is 100% by construction: the baseline for the
                        feedback and memory work, not a defect.
    explanations        withheld and shown flips, and changed citation sets

The replay is offline by construction: it builds its own offline model gateway, in-memory ledger and checkpointer,
writes its run log to memory, sends audit rows nowhere and sends rejection notes to a temporary file, so it can
neither call a paid model nor touch a real ledger, log or feedback file.

In production: the log is read from the warehouse in batches and the candidate runs on a shadow deployment against a
    snapshot ledger; the new version's explanations are also graded by a judge model. In this demo: the log is a
    JavaScript Object Notation (JSON) Lines file of SIMULATED runs and the candidate runs in this process on the
    offline model stub, because no production traffic or shadow environment exists here."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

HERE = Path(__file__).resolve().parent
from close_books import build  # noqa: E402
from finance_agents.authz import audit  # noqa: E402
from finance_agents.close import (  # noqa: E402
    anomaly,
    feedback,
    graph,
    memory,
    runlog,
    service,
    versions,
    wiring,
)
from finance_agents.close.anomaly import ranker as anomaly_ranker  # noqa: E402
from finance_agents.close.anomaly import synthetic as anomaly_synthetic  # noqa: E402
from finance_agents.close.ledger import MemoryLedger  # noqa: E402
from finance_agents.close.memory import store as memory_store  # noqa: E402
from finance_agents.close.tools import close_registry  # noqa: E402
from finance_agents.contracts import Principal  # noqa: E402
from finance_agents.gateway import FakeGateway  # noqa: E402
from finance_agents.harness import runner  # noqa: E402
from langgraph.checkpoint.memory import MemorySaver  # noqa: E402

LISTED = 25  # hard failures printed before "and N more"
DEFAULT_LOG = HERE / "datasets" / "close_runs.jsonl"


def principals(org_id: UUID, slug: str = "replay") -> tuple[Principal, Principal]:
    """(the preparer, the approver)."""
    return (
        Principal(user_id="alice", org_id=org_id, org_slug=slug, groups=["finance", "analysts"], roles=["analyst"]),
        Principal(user_id="carol", org_id=org_id, org_slug=slug, groups=[], roles=["admin"]),
    )


# What a replay replaces, as (module, global). Each is read before the sandbox opens and that same object is assigned
# back when it closes. The modules' configure() functions are not used to restore: called bare they set the defaults,
# not what the caller had, and wiring.configure() also resets the memory store.
REPLACED = (
    (audit, "AUDIT_SINK"),
    (runner, "IDEMPOTENCY"),
    (feedback, "FEEDBACK_FILE"),
    (graph, "time"),
    (service, "time"),
    (runlog, "_sink"),
    (memory_store, "_store"),
    (anomaly_ranker, "_history"),
    (versions, "_rollout"),
    (versions, "_cleared"),
    (wiring, "_gateway"),
    (wiring, "_registry"),
    (wiring, "_checkpointer"),
    (wiring, "_books"),
    (wiring, "_compiled"),
)


@contextmanager
def sandbox(sink: runlog.RunSink, rollout: versions.Rollout, clock: Any = None) -> Iterator[None]:
    """Everything a close touches outside itself, pointed somewhere harmless, and put back afterwards, on a normal exit
    and on an exception alike. Every dependency, how it is saved, how it is restored:

      dependency                                   saved                        restored
      audit.AUDIT_SINK (audit rows)                the object, by reference     that object assigned back
      runner.IDEMPOTENCY (set by `wire`)           the object, by reference     that object assigned back
      feedback.FEEDBACK_FILE (rejection notes)     the object, by reference     that object assigned back
      graph.time, service.time (the clock)         the objects, by reference    those objects assigned back
      runlog._sink (the run log)                   the object, by reference     that object assigned back
      memory.store._store (close memory)           the object, by reference     that object assigned back
      anomaly.ranker._history (scorer history)     the object, by reference     that object assigned back
      anomaly.ranker._models (fitted-model cache)  a copy of its contents       the same dict emptied and refilled
      versions._rollout, versions._cleared         the objects, by reference    those objects assigned back
      wiring._gateway, _registry, _checkpointer,   the objects, by reference    those objects assigned back
        _books, _compiled (set by `wire`)
    """
    saved = [getattr(module, name) for module, name in REPLACED]
    fitted = dict(anomaly_ranker._models)  # models fitted on the caller's history; the sandbox fits on its own

    async def nowhere(*_: Any) -> None:
        return None

    try:
        with tempfile.TemporaryDirectory() as tmp:
            audit.AUDIT_SINK = nowhere
            feedback.FEEDBACK_FILE = Path(tmp) / "rejections.jsonl"
            runlog.configure(sink)
            memory.configure(memory.InMemoryMemory())  # what past closes taught the agent must not leak between replays
            # Every entity gets the demo entity's synthetic history, so the attention scorers have something to fit on.
            anomaly.configure(lambda _entity, period: anomaly_synthetic.demo_history("acme-us", period))
            # The replay IS the gate: any version may be tried.
            versions.configure(rollout, lambda: set(versions.VERSIONS))
            if clock:  # a simulated clock: the review and report nodes and `decide` read `time`
                graph.time = service.time = clock
            yield
    finally:
        for (module, name), value in zip(REPLACED, saved, strict=True):
            setattr(module, name, value)
        anomaly_ranker._models.clear()
        anomaly_ranker._models.update(fitted)


def wire(books_ref: dict[str, Any]) -> None:
    """A fresh offline close: stub model, in-memory ledger and checkpoints, and the books the record names."""
    source = lambda _p, _e, _per: build(books_ref)  # noqa: E731 a fresh Books on every read
    runner.IDEMPOTENCY = {}  # an entry id is a content hash, so a new ledger needs a new idempotency table
    wiring.configure(
        gateway=FakeGateway(),
        registry=close_registry(books=source, ledger=MemoryLedger()),
        checkpointer=MemorySaver(),
        books=source,
    )


# ---------- comparing two records ----------
def _by_key(items: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    return {i[key]: i for i in items}


def drift(prod: dict[str, Any], cand: dict[str, Any]) -> list[str]:
    """Every difference between two outcomes (`runlog.outcome`), one line each; empty means identical."""
    out = [f"status {prod['status']} -> {cand['status']}"] if prod["status"] != cand["status"] else []
    # An entry is identified by the finding it settles (`source`) and its lines: its `id` also hashes the organization's
    # slug and the memo (close/tools.py ProposeJournalEntryTool), which the logged outcome does not hold.
    for kind, key, one in (("entries", "source", "entry"), ("findings", "id", "finding")):
        a, b = _by_key(prod[kind], key), _by_key(cand[kind], key)
        out += [f"{one} {i} is no longer produced" for i in sorted(a.keys() - b.keys())]
        out += [f"{one} {i} is new" for i in sorted(b.keys() - a.keys())]
        for i in sorted(a.keys() & b.keys()):
            out += [
                f"{one} {i} {k}: {a[i][k]} -> {b[i][k]}" for k in sorted(a[i]) if k != "id" and a[i][k] != b[i].get(k)
            ]
    return out


def explanation_changes(prod: list[dict[str, Any]], cand: list[dict[str, Any]]) -> list[str]:
    a, b = {x["account"]: x for x in prod}, {x["account"]: x for x in cand}
    out = []
    for account in sorted(a.keys() | b.keys()):
        if account not in a or account not in b:
            out.append(f"{account}: explanation {'added' if account in b else 'removed'}")
            continue
        if a[account]["grounded"] != b[account]["grounded"]:
            out.append(f"{account}: {'shown -> withheld' if a[account]['grounded'] else 'withheld -> shown'}")
        elif a[account]["citations"] != b[account]["citations"]:
            out.append(f"{account}: citation set changed")
    return out


@dataclass
class Report:
    candidate: str
    runs: int = 0
    hard: list[str] = field(default_factory=list)  # "<run> <organization>/<entity>/<period> <class>: <detail>"
    rejected: int = 0
    rejected_still_proposed: int = 0
    explanation_changes: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.hard

    def text(self) -> str:
        out = [f"Replay of {self.runs} logged runs through candidate {self.candidate}"]
        out += [f"  HARD FAILURE {h}" for h in self.hard[:LISTED]] or [
            "  no hard failures: no drift, no guardrail regression"
        ]
        if len(self.hard) > LISTED:
            out.append(f"  ... and {len(self.hard) - LISTED} more hard failures")
        share = f"{100 * self.rejected_still_proposed / self.rejected:.0f}%" if self.rejected else "n/a"
        out.append(
            f"  decision agreement: {self.rejected_still_proposed} of {self.rejected} entries the controller rejected "
            f"are still proposed unchanged ({share}); the agent does not learn from rejections yet, so this is the "
            "baseline"
        )
        out += [f"  explanation change {c}" for c in self.explanation_changes] or ["  explanation changes: none"]
        out.append("replay: " + ("ok" if self.ok else "FAILED"))
        return "\n".join(out)


async def replay_one(rec: dict[str, Any], candidate: str, sink: runlog.ListSink, report: Report) -> None:
    where = f"{rec['run']} {rec['entity']}/{rec['period']}"
    ref = rec["input"]["books_ref"]
    rebuilt = runlog.books_hash(build(ref))
    if rebuilt != rec["input"]["books_sha256"]:
        report.hard.append(f"{where} input: books hash {rec['input']['books_sha256']} -> {rebuilt}")
        return
    wire(ref)
    alice, carol = principals(UUID(rec["organization"]))  # entry ids hash the organization, so replay as the same one
    thread = f"replay-{rec['run']}"
    started = await service.start_close(alice, rec["entity"], rec["period"], thread, books_ref=ref)
    if started["status"] == "awaiting_approval":
        now = {e["source"]: e["id"] for e in started["package"]["entries"]}  # the candidate's ids, by finding
        then = {e["id"]: e["source"] for e in rec["outcome"]["entries"]}
        logged = rec["decision"] or {"approved": [], "rejected": {}}
        approved = [now[then[i]] for i in logged["approved"] if then[i] in now]
        rejected = {now[then[i]]: n for i, n in logged["rejected"].items() if then[i] in now}
        # A decision must cover every entry. An entry the candidate proposes that the controller never saw is drift
        # in itself: report it, and reject it so the rest of the run can still be compared.
        for source, new in now.items():
            if new not in approved and new not in rejected:
                report.hard.append(f"{where} drift: the candidate proposes an entry nobody decided ({source})")
                rejected[new] = "replay: not in the logged decision"
        await service.decide(carol, thread, approved, rejected)
    cand = sink.records[-1]
    report.hard += [f"{where} drift: {d}" for d in drift(rec["outcome"], cand["outcome"])]
    report.hard += [
        f"{where} guardrail: {i} was flagged in production and is not now"
        for i in sorted(set(rec["flagged"]) - set(cand["flagged"]))
    ]
    if rec["decision"]:
        report.rejected += len(rec["decision"]["rejected"])
        again = {(e["source"], json.dumps(e["lines"])) for e in cand["outcome"]["entries"]}
        report.rejected_still_proposed += sum(
            (e["source"], json.dumps(e["lines"])) in again
            for e in rec["outcome"]["entries"]
            if e["id"] in rec["decision"]["rejected"]
        )
    report.explanation_changes += [
        f"{where} {c}" for c in explanation_changes(rec["explanations"], cand["explanations"])
    ]


async def replay(records: list[dict[str, Any]], candidate: str) -> Report:
    if candidate not in versions.VERSIONS:
        raise ValueError(f"unknown candidate {candidate!r}; versions: {sorted(versions.VERSIONS)}")
    sink, report = runlog.ListSink(), Report(candidate)
    pinned = versions.Rollout(pins={r["organization"]: candidate for r in records})
    with sandbox(sink, pinned):
        for rec in records:
            await replay_one(rec, candidate, sink, report)
            report.runs += 1
    return report


def main(argv: list[str]) -> int:
    import asyncio

    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--candidate", default="v2")
    ap.add_argument("--log", type=Path, default=DEFAULT_LOG)
    args = ap.parse_args(argv)
    rows = [json.loads(x) for x in args.log.read_text().splitlines() if x.strip()]
    records = [r for r in rows if r.get("record") == "close_run"]
    meta = next((r for r in rows if r.get("record") == "meta"), {})
    print(f"Log {args.log.name}: {meta.get('label', 'origin unknown')}")
    report = asyncio.run(replay(records, args.candidate))
    print(report.text())
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
