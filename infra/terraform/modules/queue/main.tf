# Intake queue for "books ready" events that start a month-end close (docs/adr/0014-events-start-the-close.md).
# Standard queue, not FIFO: the start is idempotent per period, so order and exactly-once delivery are not needed.

locals {
  name = "${var.project}-close-events"
}

resource "aws_sqs_queue" "dead_letter" {
  name = "${local.name}-dlq"
  # A message keeps its original enqueue time, so the dead-letter queue must retain at least as long as the main
  # queue or a message can expire the moment it arrives. 14 days is the SQS maximum.
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "main" {
  name = local.name
  # In production: the visibility timeout is longer than the handler timeout plus the time to receive and settle a
  #   message. Shorter, and a message still being handled becomes visible and a second worker starts it too.
  # In this demo: twice the handler timeout (default 300 s), because the handler is the in-process start of the close;
  #   with the Temporal start (a few seconds) it could be much shorter. Not measured.
  visibility_timeout_seconds = var.handler_timeout_seconds * 2
  message_retention_seconds  = 345600 # four days (the SQS default): a weekend of no worker is survivable
  receive_wait_time_seconds  = 20     # long polling by default: an idle worker costs few requests
  sqs_managed_sse_enabled    = true   # In production: a customer-managed KMS key if policy requires one; this adds KMS cost.
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dead_letter.arn
    maxReceiveCount     = var.max_receive_count
  })
}

# Only the main queue may dead-letter into this one.
resource "aws_sqs_queue_redrive_allow_policy" "dead_letter" {
  queue_url = aws_sqs_queue.dead_letter.id
  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.main.arn]
  })
}

# Refuse any request that is not over TLS, on both queues.
resource "aws_sqs_queue_policy" "tls_only" {
  for_each  = { main = aws_sqs_queue.main, dead_letter = aws_sqs_queue.dead_letter }
  queue_url = each.value.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "sqs:*"
      Resource  = each.value.arn
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
}

# ---------- least-privilege policies; attach each to exactly one role ----------
resource "aws_iam_policy" "producer" {
  name        = "${local.name}-producer"
  description = "Send close events and nothing else."
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [{ Effect = "Allow", Action = "sqs:SendMessage", Resource = aws_sqs_queue.main.arn }]
  })
}

resource "aws_iam_policy" "worker" {
  name        = "${local.name}-worker"
  description = "Receive, delete and change visibility on the main queue. It cannot send, purge or touch the dead-letter queue."
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:ChangeMessageVisibility"]
      Resource = aws_sqs_queue.main.arn
    }]
  })
}

# For the person who runs `events redrive` after a fix: SQS's message move task reads the dead-letter queue and
# sends to the source queue. Attach to an operator role, never to the worker.
resource "aws_iam_policy" "redrive" {
  name        = "${local.name}-redrive"
  description = "Move dead-lettered messages back to the main queue."
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["sqs:StartMessageMoveTask", "sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        Resource = aws_sqs_queue.dead_letter.arn
      },
      { Effect = "Allow", Action = "sqs:SendMessage", Resource = aws_sqs_queue.main.arn },
      { Effect = "Allow", Action = "sqs:ListMessageMoveTasks", Resource = "*" },
    ]
  })
}

# ---------- alarms ----------
resource "aws_cloudwatch_metric_alarm" "dead_letter_not_empty" {
  alarm_name          = "${local.name}-dlq-not-empty"
  alarm_description   = "A close event could not be handled and sits in the dead-letter queue. Read its reason in the worker log, fix, then `events redrive`."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.dead_letter.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  comparison_operator = "GreaterThanThreshold"
  threshold           = 0
  treat_missing_data  = "notBreaching" # SQS publishes nothing while a queue is idle
  alarm_actions       = var.alarm_actions
}

resource "aws_cloudwatch_metric_alarm" "oldest_message_age" {
  alarm_name          = "${local.name}-oldest-message-age"
  alarm_description   = "The oldest close event has waited too long: the worker is down or behind."
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = aws_sqs_queue.main.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 5
  comparison_operator = "GreaterThanThreshold"
  threshold           = var.oldest_message_alarm_seconds
  treat_missing_data  = "notBreaching"
  alarm_actions       = var.alarm_actions
}
