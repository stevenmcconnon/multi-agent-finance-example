# gateway/

The L3 Models layer: the only place the answer-writing models are spoken to.

## Files

| File | What it owns |
|---|---|
| `__init__.py` | `get_gateway()`, chosen by `HR_MODEL_BACKEND` (`fake` or `bedrock`); re-exports `FakeGateway`, `format_evidence`. |
| `bedrock.py` | `BedrockGateway`: Bedrock Converse `complete`, `understand`, and `plan` using native tool use; attaches the configured Bedrock Guardrail to every call. |
| `routes.py` | `ROUTES`: the one table from a task kind to a model tier, with the reason on each row; `model_for(task)` resolves it against settings at call time and raises `UnroutedTask` for an unknown task or one no model may answer. |
| `fake.py` | `FakeGateway`, the offline stub (it reports itself as `offline-stub`): deterministic; understands and plans with rules and builds answers only from the evidence in the prompt. |

## Model routing

Every gateway method names a task kind and `routes.model_for` returns the model id; nothing else picks one. The `complete` method uses its role (`generate`, `verify`, `understand`) as the task kind.

| Task kind | Tier (setting) | Why |
|---|---|---|
| `understand` | small (`BEDROCK_VERIFIER_MODEL`) | Classifying a question into intent, entities and concepts is short and structured. |
| `verify` | small (`BEDROCK_VERIFIER_MODEL`) | Checking a draft against its evidence is a narrow yes/no with a short JSON reply. |
| `plan` | large (`BEDROCK_GENERATION_MODEL`) | Choosing tools needs the writer's tool-use quality; no mid-size model id is configured, so it runs where it always ran. |
| `generate` | large (`BEDROCK_GENERATION_MODEL`) | The text a controller or analyst reads and cites is the one place quality is bought. |
| `decide_money` | none | An amount, a rate or an approval is computed by code and checked by a person; asking for its model raises. |

An unknown task kind raises `UnroutedTask`; it never falls back to the large model. `tests/test_gateway_routing.py` pins every resolved id to what the adapter used before the table existed.

In production: a mid tier for planning and a per-row quality-versus-cost evaluation.
In this demo: two tiers, because `config.py` holds two model ids.

## How it is used

`filing_assistant/wiring.py` calls `get_gateway()` once, then `understand()`, `plan()` and `complete()` for the Planner, Writer and Judge roles. Evidence reaches both adapters as numbered `[n] text` lines.

## Rules that hold here

- Only this folder imports `boto3` for chat models. Embedding and rerank calls to Bedrock live in `retrieval/embed.py` and `retrieval/rerank.py` and are named in the allowlist of `test_boto3_only_behind_the_doors` (`tests/test_architecture.py`).
- The model proposes tool calls; it never runs them. The harness decides.
- Tool planning is tested offline for both adapters in `tests/test_gateway.py`.
- Every model call is recorded through `observability/usage.py` (tokens, latency, outcome); the offline stub's counts are estimates and say so.
- The Judge is a second model role, so a draft is checked by a separate call.
- `guardrailConfig` is present only when `BEDROCK_GUARDRAIL_ID` is configured; the adapter is tested with a stubbed Bedrock client.

## Production vs this demo

In production: Bedrock with a Claude model per role: Claude Sonnet 5.5 (`us.anthropic.claude-sonnet-5-5`) generates and plans, Claude Haiku 5.5 (`us.anthropic.claude-haiku-5-5`) verifies and classifies. Both are inference profile ids.
In this demo: the offline stub is the default, because tests and the local stack must run offline at no cost. `make up-bedrock` runs the local stack with the Claude models; that mode costs money per question and has not been run live yet (the adapter is tested with a stubbed client).

## Read next

- [`../filing_assistant/README.md`](../filing_assistant/README.md).
- [`../../docs/adr/0008-model-driven-tool-selection.md`](../../../docs/adr/0008-model-driven-tool-selection.md).
- [`../../../docs/GUARDRAILS.md`](../../../docs/GUARDRAILS.md).
