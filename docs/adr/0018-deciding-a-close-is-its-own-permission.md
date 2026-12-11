# Architecture decision record (ADR) 0018: Deciding a close is its own permission, checked before the approval resumes

Status: accepted · 2026-12

## Context

The close stops at an approval interrupt (ADR 0010). Before this record, any caller who reached `decide` resumed the
graph, and the only rule was the ledger's: the preparer of an entry cannot post it. That rule fires at posting, after
the approval was consumed. A preparer approving their own package therefore ended as a finished run whose posts all
failed with `separation_of_duties`, and a person who may not decide (a viewer, an analyst) could end the run by
rejecting every entry, because a rejection posts nothing and so never reaches the ledger. An application programming
interface (API) caller could also send an entry id that the package does not hold, or one entry both approved and
rejected, or decide only some of the entries.

## Decision

Deciding is a Cedar action of its own, `tool:close_decide`, and `close/service.py` `decide` refuses a bad decision
before the graph resumes.

- **Policy.** `db/policies/tools.cedar` rule `close_decide_admin` permits an admin of the same organization. The
  action is named under `tool:` only because `authz/entities.py` admits no other prefix besides retrieve and answer (a
  `shortcut:` comment marks it). A rejection is a decision, so it is covered too.
- **Three refusals, in order.** `not_permitted_to_decide` (Cedar does not allow the caller), `preparer_cannot_decide`
  (the caller prepared the package; Cedar's request holds no context for this, so the service checks it), and
  `invalid_decision` (`decision_problem`: an entry approved twice, approved and rejected at once, named but not in
  the package, or left out: when the package has entries, approved and rejected together must equal its entry ids).
- **A decision answers every entry.** One decision answers the one approval interrupt, so a partial one would post
  some entries and strand the rest as drafts on a finished thread. An empty package (a clean month, or a year-end
  second run whose entries all posted earlier) is confirmed with `approved=[]` and `rejected={}`; the web screen's
  button then reads "Confirm close with no entries". On the command line, `--approve none` or a list of ids needs
  `--reject <id>=<note>` for every other entry. The API body model checks only the first two shapes, because it does
  not hold the package.
- **A refusal does not consume the approval.** `decide` raises `DecisionRefused(code, message)` and writes a `hitl`
  audit row carrying the code. The interrupt stays, the entries stay drafts and a permitted person can still decide.
- **Each caller shows it in its own terms.** The API answers 403 (the first two codes) or 422 (`invalid_decision`)
  with `{"detail": {"code", "message"}}`. The Agent-to-Agent server answers error -32010 with Hypertext Transfer
  Protocol (HTTP) status 403, or -32602, and the task stays `input-required`. The Temporal workflow does not retry the
  activity: its stage becomes `approval_refused` and it keeps waiting. The command line prints `Refused: ...` and
  exits 1.
- **The ledger rule stays.** `separation_of_duties` in the ledger is a second defence for any path that reaches a post
  without `decide` (Studio, a direct tool call).

Owners: `close/service.py` (`DecisionRefused`, `decision_problem`, `DECIDE_ACTION`), `api/routes/close.py`,
`a2a/app.py`, `close/workflow.py`, `close/cli.py`. Tests: `tests/test_close_decide_authz.py`,
`evals/close/datasets/close_permissions.jsonl` (16 cases, including `other_org_cannot_approve`).

    In production: the action is a Verified Permissions action with its own schema entry, and the approval request
    names the thread so a policy can hold an amount threshold or a second approver.
    In this demo: one Cedar rule evaluated in process (admin, same organization), because the demo has one approver
    role and no approval thresholds to model.

## Alternatives

- **Rely on the ledger alone.** Simplest and already there, but it fires only on a post, so it cannot stop a
  rejection by someone who may not decide, and a preparer's attempt consumed the approval.
- **Put the check in the Cedar policy only.** Cedar cannot know who prepared the package without a context the
  authorization request does not carry; the preparer rule stays in code beside the policy.
- **Let any admin decide, including the preparer, and rely on the ledger's refusal.** That is the behaviour this record
  replaces: the refusal came after the approval was spent.

## Consequences

- A decision can be refused without anything having run, so callers must treat the refusal as "still waiting", not as a
  finished close. The web screen still disables the controls for the preparer and shows any other refusal as an error.
- One more Cedar rule to keep in step with the schema (`db/policies/schema.cedarschema`, the Terraform copy in
  `infra/terraform/modules/policy/schema.json`).
- The admin-only rule is blunt: a "controller" role distinct from `admin` is future work, and nothing here models a
  second approver.
- Not measured: no load or latency figure is claimed for the extra check.
