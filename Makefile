# Local loop: make up → make ingest → open http://localhost:3000
TF_DEV  := infra/terraform/envs/dev
CLI     := docker compose exec api python -m finance_agents.ingest.cli
API_URL := http://localhost:$(or $(API_PORT),8000)
# pytest, ruff and mypy live in the `dev` extra
UV      := uv run --extra dev

.PHONY: close-demo-live close-seed up up-bedrock down logs migrate seed ingest ingest-rebuild ingest-latest warm test lint web tf-validate tf-plan tf-destroy \
        close-demo recon ledger test-ledger-months test-go test-rust test-all policies eval-gate eval-baseline mcp-lock replay cohort-report events-demo studio

up:
	docker compose up -d --build

# In production: Claude on Amazon Bedrock with Bedrock embeddings, reranking and guardrails (infra/terraform).
# In this demo: `make up` answers from an offline stub; `make up-bedrock` swaps in the real Claude models and
#   keeps everything else local (embeddings and reranking stay fastembed, because the index was built with it).
# This mode calls AWS and costs money per question. Credentials come from the host: AWS_PROFILE (~/.aws is
# mounted read-only) or AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_SESSION_TOKEN; AWS_REGION and
# BEDROCK_GENERATION_MODEL / BEDROCK_VERIFIER_MODEL pass through when set.
up-bedrock:
	HR_MODEL_BACKEND=bedrock docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100

migrate:          ## applies db/migrations in order (0002 is the dev seed)
	$(CLI) migrate

seed: migrate

ingest:           ## the five pinned demo filings (ingest/demo_corpus.py); fails unless all five are ready
	$(CLI) demo
	@$(MAKE) --no-print-directory warm

ingest-rebuild:   ## the same five, parsed and embedded again (after a parser or embedding change)
	$(CLI) demo --rebuild
	@$(MAKE) --no-print-directory warm

ingest-latest:    ## the newest 10-K and 8-K per ticker, whatever they are this week
	$(CLI) run --tickers AAPL,MSFT --forms 10-K,8-K --limit 1

warm:             ## one real question as alice, so the embedding and reranking models are loaded before a demo
	@start=$$(date +%s); \
	token=$$(curl -fsS -X POST $(API_URL)/auth/dev-token -H 'content-type: application/json' -d '{"user":"alice"}' \
	  | sed 's/.*"token":"\([^"]*\)".*/\1/') && \
	curl -fsS -N -o /dev/null -X POST $(API_URL)/chat -H "authorization: Bearer $$token" \
	  -H 'content-type: application/json' -d '{"question":"What risks does Apple describe about its supply chain?"}' && \
	echo "warm: first answer took $$(( $$(date +%s) - start ))s; the models are loaded"

test:             ## works with the stack down: database-gated tests skip
	$(UV) pytest

lint:
	$(UV) ruff format --check services tests evals && $(UV) ruff check . && $(UV) mypy services/finance_agents
	cd apps/web && pnpm install --frozen-lockfile --silent && pnpm lint

web:
	cd apps/web && pnpm dev

# ---------- month-end close (docs/CLOSE.md); none of these need the stack up ----------
close-demo:       ## one month-end close, offline: alice prepares, carol approves every entry
	uv run python -m finance_agents.close run

close-demo-live:  ## the same close with real Claude models on the Anthropic API; needs ANTHROPIC_API_KEY and costs a few cents
	HR_MODEL_BACKEND=anthropic uv run python -m finance_agents.close run

close-seed:       ## earlier months closed, one rejected, one waiting, through the real close with the offline model; idempotent (close/seed.py)
	uv run python -m finance_agents.close seed

recon:            ## build the Rust reconciliation engine; HR_RECON_ENGINE=rust then uses it
	cd services/recon-rs && cargo build --release

policies:         ## the four finance policies, embedded into Postgres for HR_POLICY_RETRIEVER=database (needs `make up`; idempotent)
	$(CLI) policies

ledger:           ## run the Go ledger service on :8090; HR_LEDGER_URL=http://localhost:8090 then uses it
	cd services/ledger-go && go run .

test-ledger-months: ## build and start the Go ledger on :8090, close the demo months through it, stop it (needs Go and port 8090 free)
	cd services/ledger-go && go build -o /tmp/ledger-months .
	@/tmp/ledger-months & pid=$$!; trap 'kill $$pid' EXIT; sleep 1; \
	LEDGER_TEST_URL=http://localhost:8090 $(UV) pytest -q tests/test_ledger_contract.py tests/test_close_months_go_ledger.py

test-go:
	cd services/ledger-go && go vet ./... && go test -race ./...

test-rust:
	cd services/recon-rs && cargo fmt --check && cargo clippy --all-targets -- -D warnings && cargo test

test-all: recon test test-go test-rust eval-gate replay   ## every language, then the regression gate and replay; `recon` first so the parity test runs instead of skipping

tf-validate:
	terraform fmt -check -recursive infra/terraform
	cd $(TF_DEV) && terraform init -backend=false -input=false && terraform validate

tf-plan:
	cd $(TF_DEV) && terraform init -input=false && terraform plan

tf-destroy:
	scripts/teardown.sh

# ---------- regression gate for the offline evals (evals/README.md, "Regression gate") ----------
eval-gate:        ## run the eval suites and fail if any category, passing case or dataset got worse than evals/baseline.json
	$(UV) python evals/gate.py

eval-baseline:    ## rewrite evals/baseline.json from a fresh run; a person reviews the diff and commits it
	$(UV) python evals/gate.py --write

mcp-lock:         ## rewrite the pinned tool contracts after a reviewed change; commit the diff
	$(UV) python -m finance_agents.mcp_server.lock

studio:           ## LangGraph Studio's local server on :2024 (chat and close graphs, offline); a developer tool, never expose it
	LANGGRAPH_CLI_NO_ANALYTICS=1 uv run --extra studio langgraph dev --no-browser --port 2024

events-demo:      ## a simulated queue: good event, duplicate, poison, a viewer, a ledger outage; then a redrive
	$(UV) python -m finance_agents.events demo

# ---------- versions as cohorts and replay of the run log (docs/adr/0016, evals/README.md); offline, no stack ----------
CANDIDATE ?= v2
replay:           ## replay the SIMULATED run log through CANDIDATE (default v2); exits 1 on drift or a guardrail regression
	$(UV) python evals/close/replay.py --candidate $(CANDIDATE)

cohort-report:    ## per-version table and a plain verdict, from the SIMULATED run log
	$(UV) python evals/close/cohorts.py
