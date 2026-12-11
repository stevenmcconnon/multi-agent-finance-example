"""What a caller outside the server may be told when something unexpected fails: a stable code and a fixed message.

Owns `TransientError` (the retryable failure a tool raises), `public_code` (exception -> code) and `PUBLIC_MESSAGES`
(code -> the one plain sentence a client may read). It deliberately never formats an exception's text into either: a
transport error names an internal host, a Bedrock error names the provider message and the model id. That detail goes
to the server log and the `tool.call` audit row (harness/runner.py), nowhere a client reads. Business refusals
(`separation_of_duties`, `books_not_found`, ...) are returned results, not exceptions, and never pass through here.

  exception                                  code                 message
  TransientError, ConnectionError            tool_unavailable     A service this step depends on is unavailable.
  TimeoutError                               tool_timeout         This step took too long to answer.
  ModelCallFailed                            model_call_failed    The language model could not be reached.
  anything else                              tool_failed          This step could not be completed.

shortcut: a transient failure is not told apart by dependency (ledger, vendor), so there is no `ledger_unavailable`;
upgrade by raising a TransientError subclass that carries its own code.
"""

from __future__ import annotations

from ..interfaces import ModelCallFailed


class TransientError(Exception):
    """Raise from a tool for a retryable failure (vendor 5xx, connection reset)."""


PUBLIC_MESSAGES = {
    "tool_unavailable": "A service this step depends on is unavailable. Try again shortly.",
    "tool_timeout": "This step took too long to answer.",
    "model_call_failed": "The language model could not be reached.",
    "tool_failed": "This step could not be completed.",
    "turn_failed": "The request could not be completed.",
}


def public_code(exc: BaseException, default: str = "tool_failed") -> str:
    """The stable code a client sees for an unexpected exception."""
    if isinstance(exc, (TransientError, ConnectionError)):
        return "tool_unavailable"
    if isinstance(exc, TimeoutError):
        return "tool_timeout"
    if isinstance(exc, ModelCallFailed):
        return "model_call_failed"
    return default
