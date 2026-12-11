# Temporal server on Fargate (single-binary auto-setup image, Postgres persistence on the shared RDS instance).

# In production: Temporal Cloud, or a multi-service Temporal cluster with its own Postgres.
# In this demo: the single-binary auto-setup image with `--db postgres12` persistence on the same
#   RDS instance (databases `temporal` / `temporal_visibility`), because one t4g.small carries both
#   and workflow history still survives a task restart, unlike the compose dev server.
resource "aws_ecs_task_definition" "temporal" {
  family                   = "${var.project}-temporal"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  container_definitions = jsonencode([{
    name         = "temporal"
    image        = "temporalio/auto-setup:1.25.2"
    essential    = true
    portMappings = [{ name = "grpc", containerPort = 7233, protocol = "tcp" }]
    environment = [
      { name = "DB", value = "postgres12" },
      { name = "DB_PORT", value = "5432" },
      { name = "POSTGRES_SEEDS", value = var.db_address },
      { name = "POSTGRES_USER", value = var.db_username },
      { name = "DBNAME", value = "temporal" },
      { name = "VISIBILITY_DBNAME", value = "temporal_visibility" },
      { name = "SQL_TLS_ENABLED", value = "true" }, # rds.force_ssl=1 in modules/database
      { name = "SQL_TLS", value = "true" },
      { name = "SQL_TLS_DISABLE_HOST_VERIFICATION", value = "true" },
      { name = "BIND_ON_IP", value = "0.0.0.0" },
      { name = "TEMPORAL_BROADCAST_ADDRESS", value = "temporal" },
    ]
    secrets          = [{ name = "POSTGRES_PWD", valueFrom = "${var.db_secret_arn}:password::" }]
    logConfiguration = local.log_config["temporal"]
  }])
}

resource "aws_ecs_service" "temporal" {
  name            = "temporal"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.temporal.arn
  desired_count   = 1
  launch_type     = "FARGATE"
  network_configuration {
    subnets          = var.subnet_ids
    security_groups  = [var.service_security_group_id]
    assign_public_ip = true
  }
  service_connect_configuration {
    enabled   = true
    namespace = aws_service_discovery_http_namespace.this.arn
    service {
      port_name      = "grpc"
      discovery_name = "temporal"
      client_alias {
        port     = 7233
        dns_name = "temporal"
      }
    }
  }
}
