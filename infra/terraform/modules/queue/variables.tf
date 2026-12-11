variable "project" {
  type = string
}

variable "max_receive_count" {
  description = "Receives a message gets before the queue moves it to the dead-letter queue. Keep equal to events.worker.Worker max_receives, which uses it to label the last attempt."
  type        = number
  default     = 5
}

variable "handler_timeout_seconds" {
  description = "The longest the worker lets one message run (events.worker.Worker handler_timeout)."
  type        = number
  default     = 300
}

variable "oldest_message_alarm_seconds" {
  description = "Alarm when the oldest waiting message is older than this: no worker is keeping up. A starting value, not a measured one."
  type        = number
  default     = 1800
}

variable "alarm_actions" {
  description = "ARNs notified when an alarm fires (an SNS topic). Empty: the alarms only show in the console."
  type        = list(string)
  default     = []
}
