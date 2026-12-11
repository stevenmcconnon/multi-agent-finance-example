# infra/terraform/

The L1 Cloud layer as code: one `dev` environment built from eleven small modules. Terraform is a tool that creates cloud resources from text files.

## Files

| Path | What it owns |
|---|---|
| `COST.md` | Monthly cost estimate and the teardown steps. Read it before `apply`. |
| `envs/dev/` | The one environment: `main.tf` wires modules, plus `variables.tf`, `outputs.tf`, `versions.tf`, `backend.tf`, `.terraform.lock.hcl`. |
| `modules/network` | Virtual Private Cloud (VPC), two public subnets, security groups. |
| `modules/database` | RDS Postgres 16 with pgvector; random master password. |
| `modules/cache` | One-node ElastiCache Valkey (group cache and per-principal rate-limit counters). |
| `modules/identity` | Cognito user pool: authorization code with PKCE only; `role:*` and `org:<slug>` groups. |
| `modules/policy` | Verified Permissions policy store holding the Cedar policies. |
| `modules/guardrails` | Bedrock Guardrail: content and prompt-attack filters, personal-data anonymization, and the denied investment-advice topic. |
| `modules/observability` | ADOT sidecar definition: metrics to CloudWatch, traces to Phoenix. |
| `modules/compute` | ECS cluster, Fargate services (api, temporal, phoenix, ingest-worker), load balancer, Elastic Container Registry (ECR). Split by component: `main.tf` (cluster, logs, ECR), `iam.tf`, `load_balancer.tf`, `api.tf`, `workers.tf`, `temporal.tf`, `observability.tf`. |
| `modules/schedule` | EventBridge Scheduler: daily EDGAR refresh at 06:00 UTC using the ingest CLI (`run`, the newest filing per form per ticker). |
| `modules/queue` | Simple Queue Service (SQS) queue for close events plus its dead-letter queue (redrive after 5 receives, encryption at rest, TLS only), producer, worker and redrive policies, and CloudWatch alarms on dead-letter depth and oldest-message age. No worker service is deployed (ADR 0014). |
| `modules/web` | S3 bucket and CloudFront for the web build. |

Each module has `main.tf`, `variables.tf` and `outputs.tf`; `modules/compute` adds the per-component files named above.

## Deployment matrix

What each code component maps to in Terraform. Read from `services/`, `docker-compose.yml` and `modules/`; nothing here has been applied to an account.

| Code component | Terraform resource | Note |
|---|---|---|
| API (`finance_agents.api.app`, runs the web close) | `modules/compute/api.tf`: `aws_ecs_task_definition.api`, `aws_ecs_service.api`, processor-load autoscaling pinned to one task (minimum 1, maximum 1) | Postgres checkpointer for the close graph. The close ledger is in process (see Ledger row), so autoscaling stays at one task until a shared durable ledger exists: a second task would split the books. The task reads `HR_JWT_SECRET` (the key that signs delegated agent tokens) from Secrets Manager. |
| Web (Vite single-page app) | `modules/web`: S3 bucket and CloudFront | The `web` ECR repository exists but no service runs that image. |
| Ingest worker (Temporal task queue `ingest`) | `modules/compute/workers.tf`: `aws_ecs_task_definition.ingest_worker`, `aws_ecs_service.ingest_worker` | Same image as the API. Daily refresh: `modules/schedule`. |
| Temporal server | `modules/compute/temporal.tf`: `aws_ecs_task_definition.temporal`, `aws_ecs_service.temporal` | Postgres persistence on the shared RDS instance. |
| Close Temporal worker (`close.workflow`, task queue `close`) | Not deployed: no worker entry point exists in the code; only tests build it | The web close does not call the workflow today. |
| Events queue worker (`finance_agents.events serve`) | Queue only: `modules/queue`. Worker: not deployed | Never run against AWS (ADR 0014). |
| Go ledger (`services/ledger-go`) | Not deployed: runs in-process (the API falls back to `MemoryLedger`); Docker Compose only | Needs a service, `HR_LEDGER_URL`, a shared `HR_JWT_SECRET`; see the callout in `modules/compute/api.tf`. |
| Rust reconciliation engine (`services/recon-rs`) | Not deployed: local only | Opt-in with `HR_RECON_ENGINE=rust`; the API image uses the Python engine. |
| Phoenix and collector | Phoenix: `modules/compute/observability.tf`. Collector: the ADOT sidecar in the API task (`modules/observability`) | Phoenix is reachable only inside the cluster. |
| Model Context Protocol (MCP) HTTP server (`finance_agents.mcp_server.http`) | Not deployed: local only | |
| Agent-to-Agent (A2A) endpoint (`finance_agents.a2a.app`) | Not deployed: local only | |

In production: the close ledger, the close worker and the events worker are services of their own with durable storage.
In this demo: they are absent or in process, because no AWS call may be made from this repository and the close must run offline.

## Validate, plan, destroy

```sh
make tf-validate   # terraform fmt -check, init -backend=false, validate; no AWS account needed
make tf-plan       # init + plan in envs/dev; needs AWS credentials
make tf-destroy    # scripts/teardown.sh: empties ECR repos, then terraform destroy
```

`apply` is run by hand: `cd envs/dev && terraform apply`. It has not been run for this repository: the modules pass `fmt` and `validate` only. Cost and what the destroy removes: [`COST.md`](COST.md).

## Rules that hold here

- `terraform fmt -check -recursive` and `validate` must pass (`make tf-validate`).
- The policy module uploads the same Cedar text the API evaluates locally.
- The guardrails module passes its identifier and version into the API task; it is off in the $0 local stack.
- Identity: no implicit flow, no client secret (ADR 0007).

## Production vs this demo

In production: remote state in S3 with locking, private subnets with network address translation (NAT), multi-AZ database with deletion protection and backups, Temporal Cloud, CloudFront with a custom domain and WAF.
In this demo: local state, public subnets with no NAT, a single-AZ database that skips its final snapshot, Temporal on Fargate, and the default CloudFront certificate, because each production choice adds recurring cost.

## Read next

- [`COST.md`](COST.md).
- [`../../docs/diagrams/aws.svg`](../../docs/diagrams/aws.svg).
- [`../../docs/GUARDRAILS.md`](../../docs/GUARDRAILS.md).
