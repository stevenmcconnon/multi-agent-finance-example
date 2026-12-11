# IAM: the two ECS task roles (execution, app) and the model ARNs the app role may invoke.
# Every service in this module picks one of these roles; nothing here deploys a service.

locals {
  # A Claude id is an inference profile ("us.anthropic..."): invoking it needs the profile in this account
  # AND the foundation model in whichever region the profile routes the call to. Titan and Cohere ids are
  # plain foundation models in this region.
  geo_prefix = "^(us|eu|apac|global)\\."
  model_arns = flatten([for id in values(var.model_ids) :
    length(regexall(local.geo_prefix, id)) > 0 ? [
      "arn:aws:bedrock:${var.region}:${data.aws_caller_identity.current.account_id}:inference-profile/${id}",
      "arn:aws:bedrock:*::foundation-model/${replace(id, "/${local.geo_prefix}/", "")}",
    ] : ["arn:aws:bedrock:${var.region}::foundation-model/${id}"]
  ])
}


data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "ecs_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

# Execution role: pull images, write logs, inject the DB secret into containers.
resource "aws_iam_role" "execution" {
  name               = "${var.project}-ecs-execution"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy_attachment" "execution" {
  role       = aws_iam_role.execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

resource "aws_iam_role_policy" "execution_secret" {
  role = aws_iam_role.execution.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "secretsmanager:GetSecretValue"
      Resource = [var.db_secret_arn, aws_secretsmanager_secret.jwt.arn]
    }]
  })
}

# Task role for api + ingest-worker: only the four models (reranking goes through InvokeModel, so no bedrock:Rerank), the one guardrail, the one policy store, the one secret.
resource "aws_iam_role" "app" {
  name               = "${var.project}-app"
  assume_role_policy = data.aws_iam_policy_document.ecs_assume.json
}

resource "aws_iam_role_policy" "app" {
  role = aws_iam_role.app.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
        Resource = local.model_arns
      },
      {
        Effect   = "Allow"
        Action   = "bedrock:ApplyGuardrail" # Converse with guardrailConfig needs it too
        Resource = var.bedrock_guardrail_arn
      },
      {
        Effect   = "Allow"
        Action   = ["verifiedpermissions:IsAuthorized", "verifiedpermissions:IsAuthorizedWithToken"]
        Resource = var.avp_policy_store_arn
      },
      {
        Effect   = "Allow"
        Action   = "secretsmanager:GetSecretValue"
        Resource = var.db_secret_arn
      },
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
        Resource = "arn:aws:logs:${var.region}:*:log-group:/${var.project}/*"
      },
      {
        Effect    = "Allow"
        Action    = "cloudwatch:PutMetricData" # the ADOT sidecar's EMF exporter
        Resource  = "*"
        Condition = { StringEquals = { "cloudwatch:namespace" = var.project } }
      },
    ]
  })
}
