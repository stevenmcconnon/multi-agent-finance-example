"""Pinned tool contracts: the defence against a poisoned or swapped tool description.

A Model Context Protocol (MCP) client trusts the names, descriptions and schemas a server gives it, and a model reads
them as text, so a changed description can carry instructions ("tool poisoning"), and a description changed after a
person approved the tool is a "rug pull". This module hashes each tool's contract and refuses to start a server whose
tools differ from the committed lock, so a contract change is a reviewed diff, not a deploy side effect.

    uv run python -m finance_agents.mcp_server.lock          # rewrite tools.lock.json; a person reviews the diff

In production: the lock is checked in CI and the contract is also signed by the release pipeline, so a client can
    verify who vouches for it.
In this demo: an unsigned hash file in the repository, because there is no signing service and the same review
    (a pull request diff) is what a signature would gate.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..contracts import ToolSpec
from ..guardrails.input import check_input
from ..harness.registry import ToolRegistry

LOCK_PATH = Path(__file__).with_name("tools.lock.json")
MAX_DESCRIPTION = 300
UPDATE_HINT = "review the change, then run `make mcp-lock` and commit the new tools.lock.json"


class ToolContractError(RuntimeError):
    """A tool's contract is not the one a person reviewed. Servers do not start."""


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def lint_text(text: str, *, limit: int = MAX_DESCRIPTION) -> list[str]:
    """Reasons `text` may not be shown to a model as a tool or prompt description; empty when it is fine.
    Category C covers control, zero-width, bidirectional and tag characters (a newline is control too: one line).
    shortcut: the instruction patterns are the chat path's list in guardrails/input.py, so a paraphrase passes;
    upgrade with the managed prompt-attack classifier (guardrails/bedrock.py)."""
    reasons = []
    if len(text) > limit:
        reasons.append(f"longer than {limit} characters")
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        reasons.append("control, zero-width or bidirectional character")
    if check_input(text).injection_suspected:
        reasons.append("instruction-like phrase")
    return reasons


def lint_spec(spec: ToolSpec) -> list[str]:
    problems = [f"description: {r}" for r in lint_text(spec.description)]
    for where, schema in (("input_schema", spec.input_schema), ("output_schema", spec.output_schema)):
        for text in _strings(schema):  # property descriptions and titles reach the model too
            problems += [f"{where} text {text[:40]!r}: {r}" for r in lint_text(text)]
    return problems


def tool_hash(spec: ToolSpec) -> str:
    """sha256 of the canonical JSON of everything a client or model reads or relies on. `idempotent` is included
    and `stores` because they become the idempotentHint and readOnlyHint annotations."""
    contract = spec.model_dump(mode="json", include={"name", "description", "input_schema", "output_schema", "risk"})
    contract["idempotent"], contract["stores"] = spec.idempotent, spec.stores
    return hashlib.sha256(
        json.dumps(contract, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def registries() -> list[ToolRegistry]:
    """Both servers' registries: stdio serves the first, HTTP the second. Imported here, not at module top, so
    that importing the lock never builds a retriever."""
    from ..close.tools import close_registry
    from ..harness.tools import default_registry

    return [default_registry(), close_registry()]


def current() -> dict[str, str]:
    hashes: dict[str, str] = {}
    for registry in registries():
        for name in registry.names():
            spec = registry.get(name).spec
            if problems := lint_spec(spec):
                raise ToolContractError(f"tool {name!r} fails the description lint: {'; '.join(problems)}")
            if hashes.setdefault(name, tool_hash(spec)) != tool_hash(spec):
                raise ToolContractError(f"tool {name!r} has two different contracts across the registries")
    return dict(sorted(hashes.items()))


def verify(registry: ToolRegistry, lock_path: Path | None = None) -> None:
    """Fail closed: every registered tool must be in the lock with the same hash and pass the lint.
    A tool that is only in the lock (removed, or not served by this registry) is harmless here; the test that
    compares the lock with `current()` catches a stale entry in CI."""
    lock_path = lock_path or LOCK_PATH
    if not lock_path.exists():
        raise ToolContractError(f"{lock_path.name} is missing; {UPDATE_HINT}")
    locked = json.loads(lock_path.read_text())
    for name in registry.names():
        spec = registry.get(name).spec
        if problems := lint_spec(spec):
            raise ToolContractError(f"tool {name!r} fails the description lint: {'; '.join(problems)}")
        if name not in locked:
            raise ToolContractError(f"tool {name!r} is not in {lock_path.name}; {UPDATE_HINT}")
        if locked[name] != tool_hash(spec):
            raise ToolContractError(
                f"tool {name!r} differs from {lock_path.name} (description, schema or risk); {UPDATE_HINT}"
            )


def main() -> None:
    LOCK_PATH.write_text(json.dumps(current(), indent=2) + "\n")
    print(f"wrote {LOCK_PATH}")


if __name__ == "__main__":
    main()
