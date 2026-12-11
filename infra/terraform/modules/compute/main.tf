# Shared pieces: the ECS cluster, Service Connect namespace, log groups, ECR repositories and the locals every service reads.
# The services themselves live in api.tf, workers.tf, temporal.tf and observability.tf.

locals {
  api_container = "api"
  log_groups    = toset(["api", "temporal", "phoenix", "ingest-worker"])
  log_config = { for g in local.log_groups : g => {
    logDriver = "awslogs"
    options = {
      awslogs-group         = aws_cloudwatch_log_group.svc[g].name
      awslogs-region        = var.region
      awslogs-stream-prefix = g
    }
  } }
  api_image = "${aws_ecr_repository.this["api"].repository_url}:${var.image_tag}"
}

resource "aws_ecs_cluster" "this" {
  name = var.project
  setting {
    name  = "containerInsights"
    value = "enabled"
  }
}

resource "aws_service_discovery_http_namespace" "this" {
  name = var.project
}

resource "aws_cloudwatch_log_group" "svc" {
  for_each          = local.log_groups
  name              = "/${var.project}/${each.value}"
  retention_in_days = 14
}

resource "aws_ecr_repository" "this" {
  for_each             = toset(["api", "web"])
  name                 = "${var.project}-${each.value}"
  image_tag_mutability = "MUTABLE"
  force_delete         = true # teardown.sh empties it first; this covers a plain `destroy`
  image_scanning_configuration {
    scan_on_push = true
  }
}
