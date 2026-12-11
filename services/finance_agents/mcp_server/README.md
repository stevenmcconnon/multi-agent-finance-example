# mcp_server/

An L7 entry point that calls into L5: the harness tools offered over the Model Context Protocol (MCP) on standard input and output, so an outside client can use them.

## Files

| File | What it owns |
|---|---|
| `server.py` | Builds one MCP tool per `ToolSpec` the caller's roles may use; every call goes to `run_tool`. |
| `http.py` | The same tools over Streamable HTTP as an OAuth 2.1 resource server (ADR 0011). |
| `catalog.py` | Shared by both: tool annotations and output schema, result scrubbing, `policy://` resources, prompts. |
| `lock.py`, `tools.lock.json` | The pinned tool contracts and the description lint; both servers verify them at start (ADR 0012). |
| `__init__.py` | Package marker. |

## How it is used

```sh
HR_TOKEN=$(uv run python -m finance_agents.harness.devtoken alice) uv run python -m finance_agents.mcp_server.server
```

The token is verified by `harness/identity.py`, so a client never names its own roles.

## Rules that hold here

- Every call goes through `harness.runner.run_tool`; the server has no second path to a tool.
- A tool the principal's roles cannot use is not listed, and Cedar still decides inside `run_tool`.
- A tool whose contract differs from `tools.lock.json` stops the server; after a reviewed change run `uv run python -m finance_agents.mcp_server.lock`.
- Tool results are scrubbed (personal data redacted, instruction-like text withheld) and are still data, not instructions.
- Write tools (`create_ticket`) are listed for an admin but answer `approval_required`: only the agent's human-approval path passes `approved=True`. Tested by `test_carol_write_tool_over_mcp_needs_approval` and `test_bob_is_restricted` in `tests/test_mcp.py` (skipped without a database).

## Read next

- [`../harness/README.md`](../harness/README.md).
