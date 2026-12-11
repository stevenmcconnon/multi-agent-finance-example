"""Close memory store contract: configuration, provenance, erasure, bounds, org isolation, and the Postgres adapter."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from close_memory_helpers import ALICE, ALICE_B, CAROL, CAROL_B, FIELD, NOTE, ORG, OTHER, close, fresh, month
from finance_agents import db
from finance_agents.close import CLOSE_AGENT_VERSION, memory, presentation, wiring
from finance_agents.config import settings
from finance_agents.gateway import FakeGateway


def test_graph_configure_sets_and_resets_the_memory_store():
    mine = memory.InMemoryMemory()
    wiring.configure(memory=mine)
    assert memory.current() is mine
    wiring.configure(gateway=FakeGateway())  # wiring a close does not swap the store a sandbox chose
    assert memory.current() is mine
    wiring.configure()  # a bare reset puts everything back, memory included
    assert memory.current() is not mine


def test_the_memory_backend_comes_from_settings(monkeypatch):
    memory.configure()
    monkeypatch.setattr(settings, "hr_close_memory", "postgres")
    assert isinstance(memory.current(), memory.PostgresMemory)
    memory.configure()
    monkeypatch.setattr(settings, "hr_close_memory", "")
    assert isinstance(memory.current(), memory.InMemoryMemory)


async def test_memory_of_one_organization_is_never_visible_to_another():
    await close(month(3_500, "INV-1"), "2026-10", "o1", reject={"bank_fee": NOTE})
    package, _ = await close(month(4_200, "INV-2"), "2026-11", "o2", decide=False, preparer=ALICE_B, approver=CAROL_B)
    assert FIELD not in json.dumps(package)  # globex, same entity name, sees none of acme's decisions
    assert await memory.list_memory(CAROL_B) == [] and len(await memory.list_memory(CAROL)) == 2
    assert await memory.forget(CAROL_B) == 0 and len(await memory.list_memory(CAROL)) == 2
    assert not await memory.earlier_for_entry(
        OTHER,
        "acme-us",
        "2026-11",
        memory.Pattern(kind="bank_fee", vendor="monthly service fee", accounts="1000+6900", band="under $100"),
    )


async def test_memory_has_provenance_is_listed_and_can_be_erased(fresh):
    await close(month(3_500, "INV-1"), "2026-10", "f1", reject={"bank_fee": NOTE})
    rows = await memory.list_memory(CAROL)
    assert {(r.namespace, r.written_by, r.thread_id, r.agent_version) for r in rows} == {
        (memory.REJECTION, "carol", "f1", CLOSE_AGENT_VERSION),
        (memory.APPROVAL, "carol", "f1", CLOSE_AGENT_VERSION),
    }
    with pytest.raises(PermissionError):
        await memory.list_memory(ALICE)
    with pytest.raises(PermissionError):
        await memory.forget(ALICE)
    assert await memory.forget(CAROL, "another-entity") == 0 and len(await memory.list_memory(CAROL)) == 2
    assert await memory.forget(CAROL) == 2 and await memory.list_memory(CAROL) == []
    assert fresh[-1]["payload"] == {"stage": "close_memory_forget", "entity": None, "rows": 2}  # erasure is audited


async def test_memory_is_bounded_to_the_newest_rows_under_a_pattern():
    p = memory.Pattern(kind="unposted_invoice", vendor="dunn co", accounts="2000+6200", band="$1,000 to $10,000")
    for i in range(memory.KEEP + 4):
        await memory.remember(
            CAROL, "alice", "t", "acme-us", memory.APPROVAL, p.key, f"2026-{i + 1:02d}|e{i}",
            memory.decision_value(p, f"2026-{i + 1:02d}", f"e{i}"),
        )  # fmt: skip
    kept = [r for r in await memory.list_memory(CAROL) if r.namespace == memory.APPROVAL]
    assert len(kept) == memory.KEEP and "e0" not in {r.value["entry_id"] for r in kept}  # the oldest faded
    got = await memory.earlier_for_entry(ORG, "acme-us", "2027-01", p)
    assert got["approved_before"]["times"] == memory.KEEP and got["approved_before"]["or_more"]


async def test_an_unreadable_row_is_skipped_with_a_warning_and_the_close_goes_on(caplog):
    await close(month(3_500, "INV-1"), "2026-10", "c1", reject={"bank_fee": NOTE})
    store = memory.current()
    assert isinstance(store, memory.InMemoryMemory)
    store._rows[(ORG, "acme-us", memory.REJECTION, "bank_fee|junk")] = {"org_id": "not-a-uuid", "value": 7}
    for r in store._rows.values():
        if r.get("namespace") == memory.APPROVAL:
            r["value"] = {"period": 3}  # a row whose value no longer fits its type
    with caplog.at_level(logging.WARNING):
        package, _ = await close(month(4_200, "INV-2"), "2026-11", "c2", decide=False)
    fee = next(e for e in package["entries"] if e["source"].startswith("bank_fee"))
    assert fee[FIELD]["rejected_before"][0]["note"] == NOTE  # the good row still speaks
    assert any("skipped, unreadable" in m or "not read" in m for m in caplog.messages)
    assert FIELD not in next(e for e in package["entries"] if e["source"].startswith("unposted_invoice"))


def test_every_statement_filters_on_the_organization():
    for sql in (memory.store._ROWS_SQL, memory.store._DELETE_SQL, memory.store._ERASE_SQL):
        assert "org_id = %(org_id)s" in sql
    assert "org_id" in memory.store._PUT_SQL and "ON CONFLICT (org_id, entity, namespace, key)" in memory.store._PUT_SQL
    migration = (Path(__file__).resolve().parents[1] / "db" / "migrations" / "0003_close_memory.sql").read_text()
    assert "PRIMARY KEY (org_id, entity, namespace, key)" in migration and "org_id uuid NOT NULL" in migration


async def test_the_postgres_adapter_passes_the_organization_to_every_statement(monkeypatch):
    seen: list[tuple[str, dict]] = []

    async def fetch(sql, params=None, **_):
        seen.append((sql, params))
        return []

    async def execute(sql, params=None):
        seen.append((sql, params))
        return 0

    monkeypatch.setattr(db, "fetch", fetch)
    monkeypatch.setattr(db, "execute", execute)
    pg = memory.PostgresMemory()
    await pg.rows(ORG, "acme-us", memory.REJECTION, "bank_fee|")
    await pg.delete(ORG, "acme-us", memory.REJECTION, "k")
    await pg.erase(ORG)
    await pg.put(
        memory.Row(
            org_id=ORG,
            entity="e",
            namespace="approval",
            key="k",
            value={},
            written_by="carol",
            written_at=datetime.now(UTC),
            thread_id="t",
            agent_version="v",
        )  # fmt: skip
    )
    assert len(seen) == 4 and all(p["org_id"] == str(ORG) for _, p in seen)


def test_conventions_that_would_drift_are_pinned():
    assert memory.WITHHELD == presentation.WITHHELD
    cedar = (Path(__file__).resolve().parents[1] / "db" / "policies" / "tools.cedar").read_text()
    assert f'principal.roles.contains("{memory.CONTROLLER_ROLE}")' in cedar.split("write_tools_admin")[1]


def _db_reachable() -> bool:
    try:
        return asyncio.run(db.ping(os.environ.get("DATABASE_URL")))
    except Exception:
        return False


needs_db = pytest.mark.skipif(not _db_reachable(), reason="DATABASE_URL not reachable")


async def _stored(org: UUID) -> int:
    return int((await db.fetch("SELECT count(*) AS n FROM close_memory WHERE org_id = %s", (str(org),)))[0]["n"])


@pytest.fixture
async def postgres_memory(monkeypatch):
    """HR_CLOSE_MEMORY=postgres, two real organizations, and no close_memory rows for either before or after."""
    await db.run_migrations()
    await db.execute(
        "INSERT INTO orgs (id, slug, name) VALUES (%s, 'globex', 'Globex') ON CONFLICT DO NOTHING", (str(OTHER),)
    )
    monkeypatch.setattr(settings, "hr_close_memory", "postgres")
    memory.configure()
    assert isinstance(memory.current(), memory.PostgresMemory)
    erase = "DELETE FROM close_memory WHERE org_id = ANY(%s::uuid[])"
    await db.execute(erase, ([str(ORG), str(OTHER)],))
    yield
    await db.execute(erase, ([str(ORG), str(OTHER)],))
    await db.execute("DELETE FROM orgs WHERE id = %s", (str(OTHER),))
    await db.close_pool()


@needs_db
async def test_postgres_memory_writes_recalls_isolates_organizations_and_forgets(postgres_memory):
    await close(month(3_500, "INV-900"), "2026-10", "pg-oct", reject={"bank_fee": NOTE})
    assert await _stored(ORG) == 2 and await _stored(OTHER) == 0  # a rejection and an approval, in acme's rows only
    second, _ = await close(month(4_200, "INV-901"), "2026-11", "pg-nov", decide=False)
    fee = next(e for e in second["entries"] if e["source"].startswith("bank_fee"))
    assert (
        fee[FIELD]["rejected_before"][0]["note"] == NOTE and fee[FIELD]["rejected_before"][0]["decided_by"] == "carol"
    )
    rows = await memory.list_memory(CAROL)
    assert {(r.namespace, r.written_by, r.thread_id) for r in rows} == {
        (memory.REJECTION, "carol", "pg-oct"),
        (memory.APPROVAL, "carol", "pg-oct"),
    }
    # the same entity name in another organization: nothing recalled, nothing listed, nothing erased
    other, _ = await close(month(4_200, "INV-902"), "2026-11", "pg-other", decide=False, preparer=ALICE_B)
    assert FIELD not in json.dumps(other)
    assert await memory.list_memory(CAROL_B) == [] and await memory.forget(CAROL_B) == 0 and await _stored(ORG) == 2
    # right to erasure, for one organization only
    await close(
        month(4_200, "INV-903"), "2026-11", "pg-other-2", reject={"bank_fee": NOTE}, preparer=ALICE_B, approver=CAROL_B
    )
    assert await _stored(OTHER) == 2
    assert await memory.forget(CAROL) == 2 and await _stored(ORG) == 0 and await _stored(OTHER) == 2
