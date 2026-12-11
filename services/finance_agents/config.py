import re

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    hr_mode: str = "local"
    hr_log_level: str = "INFO"
    hr_cors_origins: str = "http://localhost:3000"  # comma-separated
    database_url: str = "postgresql://harness:harness@localhost:5432/harness"
    redis_url: str = "redis://localhost:6379/0"

    hr_jwt_mode: str = "local"
    hr_jwt_secret: str = "dev-only-change-me"
    cognito_user_pool_id: str = ""
    cognito_region: str = "us-east-1"
    cognito_app_client_id: str = ""

    hr_authz_backend: str = "cedar_local"
    avp_policy_store_id: str = ""

    hr_model_backend: str = "fake"
    aws_region: str = "us-east-1"
    # Inference profile ids: the bare model ids cannot be invoked on demand.
    bedrock_generation_model: str = "us.anthropic.claude-sonnet-5-5"
    bedrock_verifier_model: str = "us.anthropic.claude-haiku-5-5"
    # The same two tiers on the Anthropic API directly (HR_MODEL_BACKEND=anthropic); the key is ANTHROPIC_API_KEY in
    # the environment, read by the SDK, never by this file.
    anthropic_generation_model: str = "claude-sonnet-5-5"
    anthropic_verifier_model: str = "claude-haiku-5-5"
    bedrock_embedding_model: str = "amazon.titan-embed-text-v2:0"
    bedrock_rerank_model: str = "cohere.rerank-v3-5:0"
    # Dollars per million tokens, by model id: {"<model id>": {"input": x, "output": y}}. Empty = unset, and a cost is
    # then omitted from usage rows, never reported as 0. The operator fills these from the provider's current price
    # sheet (env MODEL_PRICE_USD_PER_MILLION_TOKENS as JSON); this repo does not hard-code prices it cannot verify.
    model_price_usd_per_million_tokens: dict[str, dict[str, float]] = {}
    hr_embed_backend: str = "fastembed"
    hr_rerank_backend: str = "fastembed"

    edgar_user_agent: str = "multi-agent-finance-example contact@example.com"
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    s3_raw_bucket: str = ""

    otel_exporter_otlp_endpoint: str = "http://localhost:4318"
    otel_service_name: str = "multi-agent-finance-api"
    phoenix_collector_endpoint: str = "http://localhost:6006"

    # LangSmith, a second, opt-in trace sink (observability/langsmith_tracing.py). Off unless BOTH are set.
    langsmith_tracing: bool = False
    langsmith_api_key: str = ""
    langsmith_project: str = "multi-agent-finance"

    hr_turn_token_budget: int = 40000
    hr_rerank_min_score: float | None = None  # overrides the reranker's own floor (its score scale differs per backend)
    hr_turn_tool_call_budget: int = 8
    hr_turn_timeout_seconds: int = 60

    bedrock_guardrail_id: str = ""  # empty = Bedrock Guardrails off (local demo)
    bedrock_guardrail_version: str = "DRAFT"

    @field_validator("bedrock_guardrail_id")
    @classmethod
    def _guardrail_id_is_an_id(cls, v: str) -> str:
        """Refuse to start on anything that is not a guardrail id or ARN. An env file line such as
        `BEDROCK_GUARDRAIL_ID=   # comment` hands the comment over as the value, which once switched the
        content filter on with a nonsense id and failed every question."""
        v = v.strip()
        if v and not re.fullmatch(r"[a-z0-9]+|arn:aws[a-z-]*:bedrock:[a-z0-9-]+:\d{12}:guardrail/[a-z0-9]+", v):
            raise ValueError(f"BEDROCK_GUARDRAIL_ID {v!r} is not a guardrail id; leave it empty to turn it off")
        return v

    hr_rate_limit_per_minute: int = 30

    # Month-end close (docs/CLOSE.md). Empty ledger URL = the in-process ledger; "rust" needs `make recon`.
    hr_ledger_url: str = ""
    hr_ledger_resource: str = "http://localhost:8090"  # the ledger's OAuth resource identifier (token audience)
    hr_recon_engine: str = "python"  # python | rust
    hr_recon_bin: str = "services/recon-rs/target/release/recon"
    hr_mcp_resource: str = "http://localhost:8765"  # this MCP server's OAuth resource identifier
    # Attention ranking (close/anomaly/, ADR 0013): baseline | isolation_forest | off. Empty = the measured default,
    # isolation_forest, which needs the optional `ml` extra; without it there is no score and a note, never an error.
    hr_attention_scorer: str = ""
    # Where the close's `search_documents` reads the finance policies (close/policies.py, ADR 0017): offline = the
    # in-code keyword adapter, database = the hybrid retriever over the `policies` source (`ingest.cli policies`).
    hr_policy_retriever: str = "offline"
    # Agent-version rollout table (close/versions.py, ADR 0016), JSON:
    # {"percent": {"v2": 20}, "pins": {"<org id>": "v1"}, "kill_switch": false}. Empty = no experiment.
    hr_close_rollout: str = ""
    # Close memory (close/memory/, ADR 0015): "postgres" stores what controllers decided in `close_memory`;
    # anything else keeps it in this process only.
    hr_close_memory: str = ""
    # Close event intake (events/, ADR 0014): the SQS queue URLs `events serve` and `events redrive` use. Empty = unset.
    hr_events_queue_url: str = ""
    hr_events_dlq_url: str = ""


settings = Settings()
