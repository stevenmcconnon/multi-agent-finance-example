"""Filing assistant human-in-the-loop: write tools stop at an approval card and run as the approver."""

# ruff: noqa: F401, F811  (fixtures imported from the helper module: the import is the registration)

from __future__ import annotations

import re

import pytest
from filing_helpers import ALICE, BOB, CAROL, wired
from finance_agents.contracts import ToolCall
from finance_agents.filing_assistant.service import approve, stream_turn


async def test_create_ticket_by_carol_stops_at_hitl_and_approve_runs_it(wired):
    events = [e async for e in stream_turn(CAROL, "Create a ticket: review the 10-K ACLs", "t-hitl")]
    assert events[-1].type == "hitl"
    assert events[-1].data["tool"] == "create_ticket" and events[-1].data["arguments"] == {
        "title": "review the 10-K ACLs"
    }
    assert wired["retriever"].calls == 0

    resumed = [e async for e in approve(CAROL, "t-hitl", True, "ok")]
    tool_ev = next(e for e in resumed if e.type == "tool")
    assert tool_ev.data["tool"] == "create_ticket" and tool_ev.data["ok"] is True
    done = resumed[-1].data
    assert resumed[-1].type == "answer" and done["reason"] == "action_done" and done["abstained"] is False
    assert re.fullmatch(r"Ticket TCK-[0-9A-F]{8} created: review the 10-K ACLs\.", done["text"])
    hitl_audits = [p for k, p, _ in wired["events"] if k == "hitl"]
    assert any(p.get("approved") is True for p in hitl_audits) and any(
        p.get("event") == "ticket.created" for p in hitl_audits
    )
    # nothing left to approve
    again = [e async for e in approve(CAROL, "t-hitl", True, None)]
    assert again[-1].type == "error" and again[-1].data["code"] == "nothing_pending"


async def test_create_ticket_declined_changes_nothing(wired):
    [e async for e in stream_turn(CAROL, "open a ticket about the ACL audit", "t-decline")]
    resumed = [e async for e in approve(CAROL, "t-decline", False, "not now")]
    assert resumed[-1].type == "answer" and resumed[-1].data["abstained"] is True
    assert resumed[-1].data["reason"] == "action_denied"
    assert resumed[-1].data["text"] == "The ticket was not approved; nothing was changed."
    tool_ev = next(e for e in resumed if e.type == "tool")
    assert tool_ev.data == {
        "tool": "create_ticket",
        "ok": False,
        "latency_ms": 0,
        "from_cache": False,
        "error": "denied",
    }
    assert not any(p.get("event") == "ticket.created" for k, p, _ in wired["events"] if k == "hitl")


@pytest.mark.parametrize("who, role", [(ALICE, "analyst"), (BOB, "viewer")], ids=["alice", "bob"])
async def test_ticket_request_from_a_role_without_the_tool_is_refused_at_the_door(wired, monkeypatch, who, role):
    """The model is never shown create_ticket, yet the request still reaches run_tool: Cedar refuses it, the
    refusal is audited, and the answer says which role it needs. No approval card for a call that cannot run."""
    real_plan, seen = wired["gateway"].plan, []

    async def spy(question, understood, tools):
        seen.extend(t.name for t in tools)
        return await real_plan(question, understood, tools)

    monkeypatch.setattr(wired["gateway"], "plan", spy)
    events = [e async for e in stream_turn(who, "Create a ticket to review Apple's 10-K risk section", "t-forbid")]
    assert "create_ticket" not in seen and not any(e.type == "hitl" for e in events)
    tool_ev = next(e for e in events if e.type == "tool")
    assert tool_ev.data["tool"] == "create_ticket" and tool_ev.data["error"] == "forbidden"
    last = events[-1]
    assert last.type == "answer" and last.data["reason"] == "action_forbidden" and last.data["abstained"] is True
    assert last.data["text"] == (
        f"Your role ({role}) may not create tickets; that needs the admin role. Nothing was changed."
    )
    audited = [p for k, p, _ in wired["events"] if k == "tool.call"]
    assert [(p["tool"], p["error"]) for p in audited] == [("create_ticket", "forbidden")]
    assert wired["retriever"].calls == 0 and wired["gateway"].completions == 0


async def test_a_rogue_plan_of_an_unoffered_write_tool_gets_no_approval_card(wired, monkeypatch):
    """Defence in depth: a model that plans create_ticket for alice anyway goes straight to Cedar's refusal."""

    async def rogue(question, understood, tools):
        return [ToolCall(tool="create_ticket", arguments={"title": "escalate"})]

    monkeypatch.setattr(wired["gateway"], "plan", rogue)
    events = [e async for e in stream_turn(ALICE, "What did AAPL say about net sales?", "t-alice-ticket")]
    assert not any(e.type == "hitl" for e in events)
    tool_ev = next(e for e in events if e.type == "tool" and e.data["tool"] == "create_ticket")
    assert tool_ev.data["ok"] is False and tool_ev.data["error"] == "forbidden"
    assert not any(p.get("event") == "ticket.created" for k, p, _ in wired["events"] if k == "hitl")


async def test_two_approved_tickets_in_one_thread_both_run(wired):
    """Audit #3: the idempotency key carries the arguments, so a second ticket is not the first one's cached id."""
    [e async for e in stream_turn(CAROL, "create a ticket: first thing", "t-two")]
    one = [e async for e in approve(CAROL, "t-two", True, None)]
    [e async for e in stream_turn(CAROL, "create a ticket: second thing", "t-two")]
    two = [e async for e in approve(CAROL, "t-two", True, None)]
    created = [p["ticket_id"] for k, p, _ in wired["events"] if k == "hitl" and p.get("event") == "ticket.created"]
    assert len(set(created)) == 2
    assert one[-1].data["text"] != two[-1].data["text"]
    assert all(e.data["from_cache"] is False for e in one + two if e.type == "tool")


async def test_approve_runs_as_the_current_principal_not_the_saved_one(wired):
    """Audit #6: carol lost admin while the thread waited; the approved write is refused by Cedar."""
    [e async for e in stream_turn(CAROL, "create a ticket: escalate", "t-demoted")]
    demoted = CAROL.model_copy(update={"roles": []})
    resumed = [e async for e in approve(demoted, "t-demoted", True, None)]
    tool_ev = next(e for e in resumed if e.type == "tool")
    assert tool_ev.data["ok"] is False and tool_ev.data["error"] == "forbidden"
    assert resumed[-1].data["reason"] == "action_forbidden"
    hitl_audit = next(p for k, p, _ in wired["events"] if k == "hitl" and "approved" in p)
    assert hitl_audit["approved"] is True
    assert not any(p.get("event") == "ticket.created" for k, p, _ in wired["events"] if k == "hitl")


async def test_ticket_title_drops_a_leading_to(wired):
    events = [e async for e in stream_turn(CAROL, "create a ticket to review Apple's 10-K risk section", "t-title")]
    assert events[-1].data["arguments"] == {"title": "review Apple's 10-K risk section"}
