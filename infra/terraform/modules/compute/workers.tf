# The ingest worker: a Temporal worker on task queue `ingest` (EDGAR discover/ingest workflows). The only worker deployed.

resource "aws_ecs_task_definition" "ingest_worker" {
  family                   = "${var.project}-ingest-worker"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.app.arn
  container_definitions = jsonencode([{
    name             = "ingest-worker"
    image            = local.api_image
    essential        = true
    command          = ["python", "-m", "finance_agents.ingest.cli", "worker"]
    environment      = local.app_environment
    secrets          = local.app_secrets
    logConfiguration = local.log_config["ingest-worker"]
  }])
}

resource "aws_ecs_service" "ingest_worker" {
  name            = "ingest-worker"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.ingest_worker.arn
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
  }
}
