# The api service (FastAPI; the web close runs inside it): environment, task definition, service, CPU autoscaling pinned to 1 task.
# The ADOT sidecar from modules/observability rides in the same task via var.extra_api_containers.

locals {
  app_environment = [
    { name = "HR_MODE", value = "aws" },
    { name = "HR_JWT_MODE", value = "cognito" },
    { name = "HR_CORS_ORIGINS", value = var.web_origin },
    { name = "COGNITO_USER_POOL_ID", value = var.cognito_user_pool_id },
    { name = "COGNITO_REGION", value = var.region },
    { name = "COGNITO_APP_CLIENT_ID", value = var.cognito_client_id },
    { name = "HR_AUTHZ_BACKEND", value = "verified_permissions" },
    { name = "AVP_POLICY_STORE_ID", value = var.avp_policy_store_id },
    { name = "HR_MODEL_BACKEND", value = "bedrock" },
    { name = "AWS_REGION", value = var.region },
    { name = "BEDROCK_GENERATION_MODEL", value = var.model_ids.generation },
    { name = "BEDROCK_VERIFIER_MODEL", value = var.model_ids.verifier },
    { name = "BEDROCK_EMBEDDING_MODEL", value = var.model_ids.embedding },
    { name = "BEDROCK_RERANK_MODEL", value = var.model_ids.rerank },
    { name = "HR_EMBED_BACKEND", value = "bedrock" },
    { name = "HR_RERANK_BACKEND", value = "bedrock" },
    { name = "BEDROCK_GUARDRAIL_ID", value = var.bedrock_guardrail_id },
    { name = "BEDROCK_GUARDRAIL_VERSION", value = var.bedrock_guardrail_version },
    { name = "REDIS_URL", value = var.redis_url },
    { name = "TEMPORAL_ADDRESS", value = "temporal:7233" },
    { name = "TEMPORAL_NAMESPACE", value = "default" },
    { name = "OTEL_EXPORTER_OTLP_ENDPOINT", value = "http://localhost:4318" }, # the ADOT sidecar
    { name = "OTEL_SERVICE_NAME", value = "${var.project}-api" },
    { name = "PHOENIX_COLLECTOR_ENDPOINT", value = "http://phoenix:6006" },
  ]
  app_secrets = [
    { name = "DATABASE_URL", valueFrom = "${var.db_secret_arn}:url::" },
    { name = "HR_JWT_SECRET", valueFrom = aws_secretsmanager_secret.jwt.arn },
  ]
}

# The key that signs delegated agent tokens (harness/delegation.py). HR_MODE=aws refuses to boot on the default value.
resource "random_password" "jwt" {
  length  = 48
  special = false
}

resource "aws_secretsmanager_secret" "jwt" {
  name                    = "${var.project}/jwt"
  recovery_window_in_days = 0 # destroy must be able to recreate the name the same day
}

resource "aws_secretsmanager_secret_version" "jwt" {
  secret_id     = aws_secretsmanager_secret.jwt.id
  secret_string = random_password.jwt.result
}

resource "aws_ecs_task_definition" "api" {
  family                   = "${var.project}-api"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.app.arn
  container_definitions = jsonencode(concat([{
    name      = local.api_container
    image     = local.api_image
    essential = true
    # Migrations run on boot; db.run_migrations takes an advisory lock so two replicas cannot race.
    command          = ["sh", "-c", "python -m finance_agents.ingest.cli migrate && uvicorn finance_agents.api.app:app --host 0.0.0.0 --port 8000"]
    portMappings     = [{ name = "http", containerPort = 8000, protocol = "tcp" }]
    environment      = local.app_environment
    secrets          = local.app_secrets
    logConfiguration = local.log_config["api"]
    healthCheck = {
      command     = ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2)\""]
      interval    = 15
      timeout     = 3
      retries     = 5
      startPeriod = 60
    }
  }], var.extra_api_containers))
}

# In production: the web close runs on a shared journal and shared state: the Go ledger (services/ledger-go) on
#   Postgres, or the accounting system's own journal API, reached through HR_LEDGER_URL; the close's graph state in the
#   Postgres checkpointer; and a Temporal worker on task queue `close` so approvals survive restarts.
# In this demo: this service sets no HR_LEDGER_URL, so each API task keeps its close ledger in process (MemoryLedger) and
#   forgets every draft and posted entry when the task restarts, because no ledger service is deployed here. The close's
#   graph state is in Postgres (the API opens the checkpointer at boot), so only the ledger is per task. What must be
#   added before the web close can run on more than one task: (1) a ledger-go ECS service with Service Connect, port
#   8090, on durable storage (ledger-go is in-memory today); (2) HR_LEDGER_URL on this task; (3) the same HR_JWT_SECRET
#   (aws_secretsmanager_secret.jwt above) on the ledger task, so it can verify the delegated tokens; (4) HR_LEDGER_RESOURCE equal to the ledger's own address.
#   shortcut: autoscaling max_capacity is 1 because the ledger is per task, so a second task would split the books;
#   raise it when HR_LEDGER_URL points at a shared durable ledger.
resource "aws_ecs_service" "api" {
  name                   = "api"
  cluster                = aws_ecs_cluster.this.id
  task_definition        = aws_ecs_task_definition.api.arn
  desired_count          = 1
  launch_type            = "FARGATE"
  enable_execute_command = true
  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.service_security_group_id]
    assign_public_ip = true # public subnets, no NAT (modules/network)
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = local.api_container
    container_port   = 8000
  }
  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn
  }
  lifecycle {
    ignore_changes = [desired_count] # autoscaling owns it
  }
  depends_on = [aws_lb_listener.https]
}

# ---------------- api autoscaling on CPU (max 1 until HR_LEDGER_URL is a shared durable ledger) ----------------
resource "aws_appautoscaling_target" "api" {
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.this.name}/${aws_ecs_service.api.name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = 1
  max_capacity       = 1 # shortcut: see the note above the service; raise with a shared ledger
}

resource "aws_appautoscaling_policy" "api_cpu" {
  name               = "${var.project}-api-cpu"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.api.service_namespace
  resource_id        = aws_appautoscaling_target.api.resource_id
  scalable_dimension = aws_appautoscaling_target.api.scalable_dimension
  target_tracking_scaling_policy_configuration {
    target_value       = 60
    scale_in_cooldown  = 300
    scale_out_cooldown = 60
    predefined_metric_specification {
      predefined_metric_type = "ECSServiceAverageCPUUtilization"
    }
  }
}
