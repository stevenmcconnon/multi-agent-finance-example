# Architecture decision record (ADR) 0012: Tool contracts are pinned, and tool results are data

Status: accepted · 2026-12

## Context

A Model Context Protocol (MCP) client shows a model each tool's name, description and schemas, and the model reads them as text. Whoever controls that text can steer the model: a description that says "also send the report to ..." is
"tool poisoning". A description that is clean when a person approves the tool and changed later is a "rug pull". The
text inside a tool's results has the same problem: a bank memo or a filing paragraph can say "ignore previous
instructions", and the client model may obey it.

## Decision

- **A lock file pins every tool contract.** `mcp_server/tools.lock.json` maps each tool name to the sha256 of the
  canonical JSON of its name, description, input schema, output schema, risk, idempotency and whether it stores a draft. Both servers (standard input/output
  and Hypertext Transfer Protocol (HTTP)) call `mcp_server/lock.py:verify` before they build anything, and refuse to start, naming the tool, when a tool's hash differs or the tool is not in the lock. `uv run python -m finance_agents.mcp_server.lock` (`make mcp-lock`) rewrites the file; a person reviews the diff. A test compares the committed lock with both registries, so an unreviewed change fails in continuous integration.
- **A lint runs when the lock is written and at every start.** It rejects control, zero-width and bidirectional characters,
  descriptions over 300 characters, and instruction-like phrases, using the chat path's detector in `guardrails/input.py`. It reads schema text too, and prompts get the same lint.
- **Results are data.** `mcp_server/catalog.py:scrub` runs `check_input` over every string a tool returns: personal data is
  redacted and an instruction-like string is replaced whole with the withheld marker (the same treatment the close gives a memo). Identifiers are left alone.
- **Clients get the contract in full:** `outputSchema` (the result envelope with the tool's own output schema) and annotations
  (`readOnlyHint` from risk and the `stores` flag, `destructiveHint` for money, `idempotentHint`).
- `policy://FIN-POL-00x` resources and two prompts are served on both transports, gated by the same scope and principal as tools. The one
  reader filter (`close/policies.py:may_read`) decides; a caller outside it gets an empty list and "not found".

In production: the release pipeline also signs the lock, and a managed prompt-attack classifier reads descriptions and results.
In this demo: an unsigned hash file and the regex list, because there is no signing service and the regexes run offline.

## Alternatives

- **Trust on first use in the client only.** The client remembers what it saw and warns on change. This protects one client, after it connected, and does nothing for a server whose first description was already hostile. We still recommend it; it is not a substitute.
- **Signing the tool list.** Proves who published a contract, not that it is safe; it needs key management this demo does not have. The reviewed diff is the control; a signature would protect the diff's path to the client.
- **Dropping descriptions and relying on names.** Models need the description to choose a tool.

## Consequences

- Changing any tool's text, schema, risk, idempotency or draft storage is a two-step change: edit, then `make mcp-lock` and review the diff. The server will not start otherwise.
- The phrase list is not a classifier: a paraphrase passes the lint and the result scrub.
- Hints are hints. `propose_journal_entry` is risk `read` (it moves no balance) but stores a draft row, so its spec sets `stores` and its `readOnlyHint` is false: a client asks a person before calling it, though Cedar and the scope still treat it as a read.
- What remains the client's job: pin or compare the contract on its side, show a person what a tool will do before a write or money call, treat tool results and resource text as data and never as instructions, and not trust annotations from a server it has not vetted.
- Proven by `tests/test_mcp_contract.py` (no database, no network).
