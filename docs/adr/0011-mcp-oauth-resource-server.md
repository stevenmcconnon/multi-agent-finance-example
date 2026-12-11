# Architecture decision record (ADR) 0011: The Model Context Protocol (MCP) server over Hypertext Transfer Protocol (HTTP) is an Open Authorization (OAuth) 2.1 resource server only

Status: accepted · 2026-12

## Context

The stdio MCP server trusts the one token in its environment, because one process serves one caller. Over HTTP one server answers many callers, including agents acting for people, so each request needs its own
proof of who is calling, which service the proof is for, and what it may do. The MCP authorization specification builds on
OAuth 2.1: authorization code with Proof Key for Code Exchange (PKCE), no implicit flow, exact redirect matching (ADR 0007).

## Decision

`mcp_server/http.py` is a resource server and never an authorization server.

- It publishes Protected Resource Metadata (Request for Comments (RFC) 9728) and answers an unauthenticated request with 401 and a
  `WWW-Authenticate` header pointing at it, so a client learns where to get a token.
- Tokens are audience-bound (RFC 8707): `aud` must be this server, so a token minted for the ledger is refused, and so is a
  token with no `aud`.
- Scopes gate tools: `close:read` to connect and to call read tools, `close:run` for `propose_journal_entry`,
  `close:approve` for write and money tools. Scope is the outer gate; Cedar, approval and audit in `run_tool` still decide inside.
- Roles and groups come from the database for the token's subject, never from the token.
- Downstream calls never reuse the caller's token; `harness/delegation.py` exchanges it (RFC 8693) for a short-lived token
  for that one service, with only the scopes the call needs and an `act` claim naming the agent.

In production: Amazon Cognito (or another authorization server) issues tokens signed with a private key (the RS256 algorithm), verified against its JSON Web Key Set.
In this demo: the local issuer signs with the HS256 algorithm and a shared development secret, because there is no authorization server in the
local stack; the verifier is local-mode only and fails closed otherwise.

## Alternatives

- **An application programming interface (API) key per agent.** No person in the audit trail, no expiry, no scopes, and a leaked key works everywhere.
- **Passing the user's token downstream.** Any service that receives it can replay it against any other (the confused
  deputy problem); the MCP specification forbids it.
- **The MCP server issuing its own tokens.** It would then own login, key rotation and revocation, which an authorization
  server already does and audits.

## Consequences

- Adding a tool means choosing its scope (`required_scope`); an unknown write or money tool defaults to `close:approve`.
- The tool list is the same for every caller, so a caller sees tools it cannot use and is refused at call time.
- Write tools still answer `approval_required` over MCP: there is no approval flow here.
- Proven by `tests/test_mcp_http.py` (no database, no network).
