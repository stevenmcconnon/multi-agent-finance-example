"""Event envelope parsing and the in-memory queue: poison detection and Simple Queue Service (SQS) semantics."""

from __future__ import annotations

import json

import pytest
from events_helpers import Clock, event
from finance_agents.events.envelope import Poison, parse
from finance_agents.events.queue import MemoryQueue


def test_envelope_round_trips_and_carries_ids_only():
    ev = event()
    assert parse(ev.model_dump_json()) == ev
    assert set(json.loads(ev.model_dump_json())) == {
        "event_id", "type", "schema_version", "org_id", "entity", "period", "occurred_at", "requested_by"
    }  # fmt: skip


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(period="2026-13"),
        lambda d: d.update(amount_cents=5),  # an extra field: amounts never ride in the event
        lambda d: d.update(org_id="not-a-uuid"),
        lambda d: d.update(requested_by="alice smith; DROP"),
        lambda d: d.update(occurred_at="2026-12-01T06:00:00"),  # no timezone
        lambda d: d.update(type="close.something_else"),
        lambda d: d.pop("entity"),
    ],
)
def test_invalid_envelopes_are_poison(mutate):
    data = json.loads(event().model_dump_json())
    mutate(data)
    with pytest.raises(Poison) as exc:
        parse(json.dumps(data))
    assert exc.value.reason == "invalid_envelope"


def test_not_json_and_not_an_object_are_poison():
    for body in ("{oops", "[1, 2]", "null"):
        with pytest.raises(Poison):
            parse(body)


def test_unknown_schema_version_is_named_before_the_fields_are_checked():
    data = {**json.loads(event().model_dump_json()), "schema_version": 2, "a_new_field": 1}
    with pytest.raises(Poison) as exc:
        parse(json.dumps(data))
    assert exc.value.reason == "unknown_schema_version"


def test_a_received_message_is_invisible_until_its_timeout_then_comes_back_counted():
    clock = Clock()
    q = MemoryQueue(visibility_timeout=30, clock=clock)
    q.send("x")
    (first,) = q.receive()
    assert q.receive() == []
    clock.now += 31
    (second,) = q.receive()
    assert (first.receive_count, second.receive_count) == (1, 2) and first.id == second.id


def test_a_stale_receipt_cannot_ack_and_the_current_one_can():
    clock = Clock()
    q = MemoryQueue(visibility_timeout=30, clock=clock)
    q.send("x")
    (first,) = q.receive()
    clock.now += 31
    (second,) = q.receive()
    q.ack(first)  # the first delivery timed out: its receipt names nothing now
    assert q.depth() == 1
    q.ack(second)
    assert q.depth() == 0


def test_nack_makes_the_message_visible_after_the_delay_and_keeps_the_count():
    clock = Clock()
    q = MemoryQueue(clock=clock)
    q.send("x")
    (m,) = q.receive()
    q.nack(m, 20)
    assert q.receive() == []
    clock.now += 20
    assert q.receive()[0].receive_count == 2


def test_the_queue_itself_dead_letters_after_max_receives_and_redrive_returns_them():
    clock = Clock()
    dlq = MemoryQueue(clock=clock)
    q = MemoryQueue(visibility_timeout=10, max_receives=2, dead_letter=dlq, clock=clock)
    q.send("x")
    for _ in range(2):
        assert len(q.receive()) == 1
        clock.now += 11
    assert q.receive() == [] and q.depth() == 0 and dlq.depth() == 1  # moved by the queue, never delivered a third time
    assert dlq.redrive() == 1 and dlq.depth() == 0
    assert q.receive()[0].receive_count == 1  # a redriven message starts counting again


def test_only_a_dead_letter_queue_can_redrive():
    with pytest.raises(ValueError):
        MemoryQueue().redrive()
