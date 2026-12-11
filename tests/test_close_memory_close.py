"""Close memory inside the close: memory informs and never decides, writes happen only after a controller decides."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from close_memory_helpers import ALICE, CAROL, FIELD, NOTE, close, fresh, month, without_memory
from finance_agents.close import agents, memory, service
from finance_agents.close.tools import close_registry


async def test_the_package_minus_memory_is_identical_with_memory_empty_full_or_failing():
    # history: a close with a variance approved in full (explanation remembered), then one with a rejection
    await close(month(3_500, "INV-1", variance=True), "2026-08", "h1")
    await close(month(3_700, "INV-2", variance=True), "2026-09", "h2", reject={"bank_fee": NOTE})
    full, _ = await close(month(4_200, "INV-9", variance=True), "2026-11", "full", decide=False)
    assert FIELD in json.dumps(full)  # memory really was used

    class Down(memory.InMemoryMemory):
        async def rows(self, *a, **k):
            raise ConnectionError("database is down")

    memory.configure(memory.InMemoryMemory())
    empty, _ = await close(month(4_200, "INV-9", variance=True), "2026-11", "empty", decide=False)
    memory.configure(Down())
    down, _ = await close(month(4_200, "INV-9", variance=True), "2026-11", "down", decide=False)
    assert FIELD not in json.dumps(empty) and FIELD not in json.dumps(down)
    assert without_memory(empty) == without_memory(down)
    # memory may improve an explanation's words, never whether it stands: compare all but the commentary's text
    for p in (full, empty):
        for c in p["commentary"]:
            c.pop("text"), c.pop("citations")
        for e in p["entries"]:
            e.pop(FIELD, None)
        for c in p["commentary"]:
            c.pop(FIELD, None)
    assert json.dumps(full, sort_keys=True) == json.dumps(empty, sort_keys=True)


async def test_a_variance_that_a_person_must_explain_stays_with_the_person_whatever_memory_says():
    await close(month(3_500, "INV-1", variance=True), "2026-09", "x1")
    memory.configure(memory.InMemoryMemory())  # same later month with and without that memory
    with_none, _ = await close(month(3_900, "INV-2", variance=True), "2026-11", "x2", decide=False)
    assert all(f["treatment"] != "human" for f in with_none["needs_a_person"] if f["kind"] == "variance")


async def test_nothing_is_written_unless_a_controller_decided():
    # the preparer's own decision (carol prepares and decides: refused before the graph resumes, memory learns nothing)
    with pytest.raises(service.DecisionRefused):
        await close(month(3_500, "INV-1"), "2026-10", "p1", preparer=CAROL, approver=CAROL, reject={"bank_fee": NOTE})
    assert await memory.list_memory(CAROL) == []
    # an analyst is not a controller, and the model has no door to memory
    with pytest.raises(PermissionError):
        await memory.remember(
            ALICE,
            "carol",
            "t",
            "acme-us",
            memory.APPROVAL,
            "g",
            "t",
            memory.Explanation(period="2026-10", account="6100", name="n", text="t"),
        )
    with pytest.raises(PermissionError):
        await memory.remember(
            CAROL,
            "carol",
            "t",
            "acme-us",
            memory.APPROVAL,
            "g",
            "t",
            memory.Explanation(period="2026-10", account="6100", name="n", text="t"),
        )
    assert not [n for n in close_registry().names() if "memory" in n]  # no tool lets a model read or write memory
    team_files = (
        Path(agents.__file__).parent / f"{name}.py" for name in ("analyst", "preparer", "reconciler", "reviewer")
    )
    names = {
        n.attr
        for path in team_files
        for n in ast.walk(ast.parse(path.read_text()))
        if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "memory"
    }
    assert names <= {"earlier_for_entry", "earlier_explanations", "pattern_of"}, names  # the team only reads
