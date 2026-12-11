output "queue_url" {
  value = aws_sqs_queue.main.id
}

output "dead_letter_queue_url" {
  value = aws_sqs_queue.dead_letter.id
}

output "producer_policy_arn" {
  value = aws_iam_policy.producer.arn
}

output "worker_policy_arn" {
  value = aws_iam_policy.worker.arn
}

output "redrive_policy_arn" {
  value = aws_iam_policy.redrive.arn
}
