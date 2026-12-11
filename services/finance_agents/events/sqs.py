"""The Amazon Simple Queue Service (SQS) adapter. Redrive to the dead-letter queue is the queue's own policy
(`maxReceiveCount`, infra/terraform/modules/queue); nothing here moves a message there.

In production: this adapter against the queue the Terraform module creates, with the worker's IAM role (receive,
    delete, change visibility only).
In this demo: tests drive it with a stubbed boto3 client (tests/test_events_sqs.py) and the demo uses MemoryQueue,
    because no AWS call may be made from this repository's tests.
"""

from __future__ import annotations

import logging
from typing import Any

from botocore.exceptions import ClientError

from .queue import Message

log = logging.getLogger(__name__)
# A receipt that no longer names a delivery: the message was delivered again or already deleted. Harmless here,
# because the next delivery is handled idempotently.
STALE = {"ReceiptHandleIsInvalid", "InvalidParameterValue", "MessageNotInflight"}


class SqsQueue:
    def __init__(self, url: str, client: Any = None, region: str | None = None):
        if client is None:
            import boto3

            client = boto3.client("sqs", region_name=region)
        self.url, self.client = url, client

    def send(self, body: str, attributes: dict[str, str] | None = None) -> str:
        sent = self.client.send_message(
            QueueUrl=self.url,
            MessageBody=body,
            MessageAttributes={k: {"DataType": "String", "StringValue": v} for k, v in (attributes or {}).items()},
        )
        return str(sent["MessageId"])

    def receive(self, max_messages: int = 10, wait_seconds: int = 20) -> list[Message]:
        """Long polling (up to 20 s) so an idle worker does not spin. A batch is returned whole; the worker acks or
        nacks each message by itself, so one failure never returns the messages that succeeded."""
        got = self.client.receive_message(
            QueueUrl=self.url,
            MaxNumberOfMessages=min(max_messages, 10),
            WaitTimeSeconds=wait_seconds,
            AttributeNames=["ApproximateReceiveCount"],
            MessageAttributeNames=["All"],
        )
        return [
            Message(
                id=m["MessageId"],
                body=m["Body"],
                attributes={k: v["StringValue"] for k, v in m.get("MessageAttributes", {}).items()},
                receive_count=int(m["Attributes"]["ApproximateReceiveCount"]),
                receipt=m["ReceiptHandle"],
            )
            for m in got.get("Messages", [])
        ]

    def ack(self, message: Message) -> None:
        self._tolerate_stale(self.client.delete_message, QueueUrl=self.url, ReceiptHandle=message.receipt)

    def nack(self, message: Message, delay_seconds: int) -> None:
        self._tolerate_stale(
            self.client.change_message_visibility,
            QueueUrl=self.url,
            ReceiptHandle=message.receipt,
            VisibilityTimeout=min(delay_seconds, 43200),  # 12 hours is SQS's maximum
        )

    def redrive(self) -> int:
        """Called on the dead-letter queue: SQS's own message move task sends everything back to the source queue."""
        arn = self.client.get_queue_attributes(QueueUrl=self.url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        count = int(
            self.client.get_queue_attributes(QueueUrl=self.url, AttributeNames=["ApproximateNumberOfMessages"])[
                "Attributes"
            ]["ApproximateNumberOfMessages"]
        )
        self.client.start_message_move_task(SourceArn=arn)  # no destination: back to each message's source queue
        return count  # approximate, as SQS counts are

    @staticmethod
    def _tolerate_stale(call: Any, **kwargs: Any) -> None:
        try:
            call(**kwargs)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in STALE:
                raise
            log.warning("sqs.stale_receipt code=%s", exc.response["Error"]["Code"])
