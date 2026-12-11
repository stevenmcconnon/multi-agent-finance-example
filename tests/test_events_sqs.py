"""The SQS queue adapter against a stubbed boto3 client: attributes, long polling, ack, backoff, redrive."""

from __future__ import annotations

import pytest
from botocore.exceptions import ClientError
from finance_agents.events.queue import Message
from finance_agents.events.sqs import SqsQueue


class StubSqs:
    def __init__(self, **errors: str) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.errors = errors
        self.to_receive: list[dict] = []

    def _call(self, name: str, kw: dict) -> None:
        self.calls.append((name, kw))
        if code := self.errors.get(name):
            raise ClientError({"Error": {"Code": code, "Message": "no"}}, name)

    def send_message(self, **kw):
        self._call("send_message", kw)
        return {"MessageId": "m-1"}

    def receive_message(self, **kw):
        self._call("receive_message", kw)
        return {"Messages": self.to_receive}

    def delete_message(self, **kw):
        self._call("delete_message", kw)

    def change_message_visibility(self, **kw):
        self._call("change_message_visibility", kw)

    def get_queue_attributes(self, **kw):
        self._call("get_queue_attributes", kw)
        return {"Attributes": {"QueueArn": "arn:dlq", "ApproximateNumberOfMessages": "4"}}

    def start_message_move_task(self, **kw):
        self._call("start_message_move_task", kw)
        return {"TaskHandle": "t"}


def test_sqs_send_puts_attributes_as_strings():
    stub = StubSqs()
    assert SqsQueue("u", stub).send("body", {"traceparent": "00-a-b-01"}) == "m-1"
    assert stub.calls[0][1]["MessageAttributes"] == {"traceparent": {"DataType": "String", "StringValue": "00-a-b-01"}}


def test_sqs_receive_long_polls_asks_for_the_receive_count_and_maps_the_batch():
    stub = StubSqs()
    stub.to_receive = [
        {
            "MessageId": "a",
            "Body": "b",
            "ReceiptHandle": "r",
            "Attributes": {"ApproximateReceiveCount": "3"},
            "MessageAttributes": {"traceparent": {"DataType": "String", "StringValue": "tp"}},
        },
        {"MessageId": "c", "Body": "d", "ReceiptHandle": "s", "Attributes": {"ApproximateReceiveCount": "1"}},
    ]
    got = SqsQueue("u", stub).receive(25, 20)
    kw = stub.calls[0][1]
    assert kw["WaitTimeSeconds"] == 20 and kw["MaxNumberOfMessages"] == 10  # SQS allows at most 10
    assert kw["AttributeNames"] == ["ApproximateReceiveCount"]
    assert [(m.id, m.receive_count, m.attributes) for m in got] == [("a", 3, {"traceparent": "tp"}), ("c", 1, {})]
    assert SqsQueue("u", StubSqs()).receive() == []  # an empty poll has no "Messages" worth reading


def test_sqs_ack_deletes_and_nack_changes_visibility_for_backoff():
    stub = StubSqs()
    q, msg = SqsQueue("u", stub), Message("a", "b", {}, 2, "rh")
    q.ack(msg)
    q.nack(msg, 90)
    q.nack(msg, 10**6)
    assert stub.calls[0] == ("delete_message", {"QueueUrl": "u", "ReceiptHandle": "rh"})
    assert stub.calls[1][1]["VisibilityTimeout"] == 90
    assert stub.calls[2][1]["VisibilityTimeout"] == 43200  # clamped to the SQS maximum


def test_sqs_stale_receipt_is_tolerated_but_other_errors_are_not():
    msg = Message("a", "b", {}, 1, "rh")
    SqsQueue("u", StubSqs(delete_message="ReceiptHandleIsInvalid")).ack(msg)
    with pytest.raises(ClientError):
        SqsQueue("u", StubSqs(delete_message="AccessDenied")).ack(msg)


def test_sqs_redrive_uses_the_queues_own_move_task_and_reports_the_count():
    stub = StubSqs()
    assert SqsQueue("dlq-url", stub).redrive() == 4
    assert stub.calls[-1] == ("start_message_move_task", {"SourceArn": "arn:dlq"})  # no destination: the source queue
