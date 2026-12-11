# Phoenix (trace viewer) task and service; reachable inside the cluster only as phoenix:6006.

resource "aws_ecs_task_definition" "phoenix" {
  family                   = "${var.project}-phoenix"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 512
  memory                   = 1024
  execution_role_arn       = aws_iam_role.execution.arn
  container_definitions = jsonencode([{
    name             = "phoenix"
    image            = "arizephoenix/phoenix:latest"
    essential        = true
    portMappings     = [{ name = "http", containerPort = 6006, protocol = "tcp" }]
    logConfiguration = local.log_config["phoenix"]
  }])
}

resource "aws_ecs_service" "phoenix" {
  name            = "phoenix"
  cluster         = aws_ecs_cluster.this.id
  task_definition = aws_ecs_task_definition.phoenix.arn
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
      port_name      = "http"
      discovery_name = "phoenix"
      client_alias {
        port     = 6006
        dns_name = "phoenix"
      }
    }
  }
}
