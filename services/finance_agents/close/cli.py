"""`uv run python -m finance_agents.close run [--period YYYY-MM]`: one full month-end close, offline, printed for a
person to read; `periods` lists the months there are books for (close/demo_data.py); `seed` puts the demo's earlier
months in their lived-in state (close/seed.py) in the checkpointer and ledger this process is configured for. A year-end
whose first approval posts adjusting entries is run a second time for the closing entry (close/year_end.py).

In production: a Principal is built only from a verified token (harness/identity.py).
In this demo: the three seeded identities are built in code, because the demo runs with the database down.

In production: every entry point exports traces.
In this demo: `--trace` turns the export on, because the demo must run with the stack down and a collector that is not
there costs seconds at exit and a screen of warnings.
"""

from __future__ import annotations

import asyncio
import textwrap
from typing import Annotated, Any
from uuid import UUID

import typer

from ..authz import audit
from ..contracts import Principal
from ..harness import runner
from ..observability.langsmith_tracing import setup_langsmith
from ..observability.otel import setup_tracing
from . import service
from .demo_data import listing
from .presentation import usd

app = typer.Typer(no_args_is_help=True, help="Month-end close demo")
ORG = UUID("00000000-0000-0000-0000-000000000001")  # acme (db/migrations/0002_seed_dev.sql)
ENTITY, PERIOD = "acme-us", "2026-11"
PEOPLE = {
    "alice": Principal(user_id="alice", org_id=ORG, org_slug="acme", groups=["finance", "analysts"], roles=["analyst"]),
    "bob": Principal(user_id="bob", org_id=ORG, org_slug="acme", groups=["engineering"], roles=["viewer"]),
    "carol": Principal(user_id="carol", org_id=ORG, org_slug="acme", groups=[], roles=["admin"]),
}


def _echo(text: str = "", indent: int = 0) -> None:
    hang = "  " if text.startswith("- ") else ""  # continuation lines of a bullet line up under its text
    typer.echo(textwrap.fill(text, width=108, initial_indent=" " * indent, subsequent_indent=" " * indent + hang))


def _print_findings(title: str, findings: list[dict[str, Any]]) -> None:
    _echo(f"{title} ({len(findings)})")
    for f in findings:
        _echo(f"- {f['summary']}", 2)


def _print_worth_a_look(w: dict[str, Any]) -> None:
    _echo()
    _echo("Worth a look (a model's suggestion; it changes nothing)")
    if not w["scorer"]:
        _echo(w["note"], 2)
        return
    for i in w["items"]:
        _echo(f"- {i['account']} {i['date']} {usd(i['amount_cents'])}: " + "; ".join(i["attention"]["reasons"]), 2)
    s = w["scorer"]
    _echo(f"Scorer {s['name']} {s['version']}", 2)
    _echo(f"History: {s['history_source']}, {s['history_lines']} lines, hash {s['history_hash']}", 2)


def _print_package(p: dict[str, Any]) -> None:
    _echo(f"CLOSE PACKAGE {p['entity']} {p['period']}, prepared by {p['prepared_by']}")
    if (source := p.get("books_source")) and source["kind"] == "generated":  # synthetic books say so
        _echo(source["note"])
    _echo()
    _echo(f"Entries proposed ({len(p['entries'])})")
    for e in p["entries"]:
        _echo(f"{e['id']}  {e['memo']}", 2)
        _echo(e["why"], 4)
        for line in e["lines"]:
            side = f"Dr {usd(line['debit_cents'])}" if line["debit_cents"] else f"Cr {usd(line['credit_cents'])}"
            _echo(f"{side:>16}  {line['account']}", 6)
    _echo()
    _print_findings("Timing items, no entry", p["timing"])
    _echo()
    _print_findings("Needs a person", p["needs_a_person"])
    _echo()
    _echo("Variance explanations")
    for c in p["commentary"]:
        if c["grounded"]:
            _echo(c["text"], 2)
            _echo("Sources: " + "; ".join(x["title"] for x in c["citations"]), 4)
        else:
            _echo(f"Account {c['account']}: explanation needed from a person.", 2)
    r = p["review"]
    _echo()
    _echo(
        f"Review: entries checked {r['entries_checked']}, trial balance sums to zero: {r['trial_balance_sums_to_zero']}"
    )
    for v in r["remaining_variances"]:
        _echo(
            f"Still flagged after these entries: {v['account']} {v['name']} {usd(v['change_cents'])} vs prior month", 2
        )
    if "worth_a_look" in r:  # absent when the scorer is switched off
        _print_worth_a_look(r["worth_a_look"])


def _print_report(r: dict[str, Any]) -> None:
    _echo(f"STATUS: {r['status']}" + (f" ({r['reason']})" if r.get("reason") else ""))
    for e in r["entries"]:
        _echo(f"{e['id']}  {e['memo']}: {e['status']}", 2)
    for p in r["posted"]:
        _echo(f"post {p['id']}: " + ("ok" if p["ok"] else f"REFUSED {p['error']}"), 2)
    _echo(f"Trial balance sums to zero: {r['trial_balance_sums_to_zero']}")
    if (rel := r.get("release")) and rel["cohort"] != "control":  # silent for the default, so the demo reads as before
        _echo(f"Version {rel['version']} ({rel['cohort']}, {rel['reason']})")
    if r["status"] == "closed" and r["carried_forward"]:
        _echo("Carried into next period, open with a person:")
        for item in r["carried_forward"]:
            _echo(f"- {item}", 2)
    if r["status"] in ("blocked", "failed"):
        _print_findings("Findings", r["findings"])
        for err in r["errors"]:
            _echo(f"error: {err}", 2)


async def _close_once(
    preparer: str, approver: str, approve: str, reject: list[str], period: str, thread: str
) -> dict[str, Any]:
    # checkpointer: this process's MemorySaver (the command line never calls startup()); table in close/wiring.py
    # what a start does with a thread that already exists: the `start_close` state table in close/service.py
    out = await service.start_close(PEOPLE[preparer], ENTITY, period, thread)
    if out["status"] == "awaiting_approval":
        package = out["package"]
        _print_package(package)
        ids = [e["id"] for e in package["entries"]]
        rejected = dict(item.split("=", 1) for item in reject)
        wanted = ids if approve == "all" else [] if approve == "none" else approve.split(",")
        _echo()
        _echo(f"{approver} decides: approve {len(wanted)}, reject {len(rejected)}")
        try:
            out = await service.decide(PEOPLE[approver], thread, wanted, rejected)
        except service.DecisionRefused as refusal:  # e.g. the preparer deciding; the package is still waiting
            _echo(f"Refused: {refusal}", 2)
            raise typer.Exit(1) from None
        _echo()
    _print_report(out["report"])
    if trace_id := out.get("trace_id"):  # find the run in Phoenix or the collector (docs/CLOSE.md, Monitoring)
        _echo(f"Trace: {trace_id}")
    return out


async def _run(preparer: str, approver: str, approve: str, reject: list[str], period: str = PERIOD) -> None:
    thread = "demo-close" if period == PERIOD else f"demo-close-{period}"
    out = await _close_once(preparer, approver, approve, reject, period, thread)
    if "year_end_closing_required" in out["report"]["reason"] and approve == "all" and not reject:
        _echo()
        _echo("The adjusting entries are posted; the year closes on a second run, which proposes the closing entry.")
        _echo()
        await _close_once(preparer, approver, approve, reject, period, f"{thread}-closing")


@app.callback()
def main() -> None:
    """Month-end close demo."""


@app.command()
def run(
    preparer: Annotated[str, typer.Option(help="alice | bob | carol")] = "alice",
    approver: Annotated[str, typer.Option(help="alice | bob | carol")] = "carol",
    approve: Annotated[
        str, typer.Option(help="all | none | <entry id>,<entry id>; every other entry needs --reject")
    ] = "all",
    reject: Annotated[list[str] | None, typer.Option(help="<entry id>=<note>, repeatable")] = None,
    trace: Annotated[bool, typer.Option(help="export the trace to the collector and Phoenix (docker compose)")] = False,
    period: Annotated[str, typer.Option(help="YYYY-MM; `periods` lists the committed months")] = PERIOD,
) -> None:
    async def sink(*_: Any) -> None:
        return None

    audit.AUDIT_SINK = sink
    if trace:
        setup_tracing(private=True)
        setup_langsmith(private=True)
    runner.IDEMPOTENCY = {}
    typer.echo("offline: audit and idempotency are in memory")
    asyncio.run(_run(preparer, approver, approve, reject or [], period))


@app.command()
def periods() -> None:
    """The months there are books for: the committed ones, and the range any other month is generated in."""
    found = listing(PEOPLE["alice"])
    for e in found["entities"]:
        _echo(f"{e['entity']} ({e['name']})")
        for p in e["periods"]:
            _echo(f"- {p['period']}  {p['label']}: {p['note']}", 2)
    g = found["generate"]
    _echo(f"Any other month from {g['from']} to {g['to']}: synthetic books generated from a fixed seed.")


@app.command()
def seed() -> None:
    """Close the demo's earlier months through the production path (close/seed.py), always with the offline stand-in
    model. With Postgres up the checkpoints persist; set HR_LEDGER_URL to the ledger the API uses, or the in-memory
    ledger this process holds is gone when it exits and the API will list those months as not started."""
    from ..config import settings
    from ..gateway import FakeGateway
    from . import seed as seeding
    from . import wiring

    async def sink(*_: Any) -> None:
        return None

    audit.AUDIT_SINK = sink
    runner.IDEMPOTENCY = {}

    async def go() -> list[tuple[str, str, str]]:
        wiring.configure(gateway=FakeGateway())  # zero cost whatever HR_MODEL_BACKEND says
        await wiring.startup()
        try:
            saver = type(wiring._checkpointer).__name__ if wiring._checkpointer else "MemorySaver (this process only)"
            ledger = settings.hr_ledger_url or "in memory (this process only)"
            typer.echo(f"offline stand-in model; checkpointer: {saver}; ledger: {ledger}")
            return await seeding.seed()
        finally:
            await wiring.shutdown()

    for entity, period, what in asyncio.run(go()):
        _echo(f"{entity} {period}: {what}")
