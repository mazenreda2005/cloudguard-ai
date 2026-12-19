# A Lambda function that scales the application to zero instances and stops the database when nobody has used it
# for an hour. Code and tests: infra/lambda/idle_stop. Start again with scripts/aws-start.ps1.

variable "idle_stop_minutes" {
  description = "Scale to zero after this many minutes without API requests, jobs or CPU load."
  type        = number
  default     = 60
}

variable "idle_stop_dry_run" {
  description = "true only logs what the function would do."
  type        = bool
  default     = false
}

data "archive_file" "idle_stop" {
  type        = "zip"
  source_file = "${path.module}/../lambda/idle_stop/handler.py"
  output_path = "${path.module}/.build/idle_stop.zip"
}

data "aws_iam_policy_document" "assume_lambda" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "idle_stop" {
  count              = local.instances
  name               = "cloudguard-idle-stop"
  assume_role_policy = data.aws_iam_policy_document.assume_lambda.json
}

data "aws_iam_policy_document" "idle_stop" {
  count = local.instances

  # Describe and GetMetricData do not support resource-level permissions.
  statement {
    sid       = "ReadState"
    actions   = ["autoscaling:DescribeAutoScalingGroups", "ec2:DescribeInstances", "cloudwatch:GetMetricData"]
    resources = ["*"]
  }

  statement {
    sid       = "ScaleOnlyThisGroup"
    actions   = ["autoscaling:UpdateAutoScalingGroup"]
    resources = [aws_autoscaling_group.app[0].arn]
  }

  statement {
    sid       = "StopOnlyThisDatabase"
    actions   = ["rds:StopDBInstance"]
    resources = [aws_db_instance.app[0].arn]
  }

  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.idle_stop[0].arn}:*"]
  }
}

resource "aws_iam_role_policy" "idle_stop" {
  count  = local.instances
  name   = "stop-when-idle"
  role   = aws_iam_role.idle_stop[0].id
  policy = data.aws_iam_policy_document.idle_stop[0].json
}

resource "aws_cloudwatch_log_group" "idle_stop" {
  count             = local.instances
  name              = "/aws/lambda/cloudguard-idle-stop"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "idle_stop" {
  count            = local.instances
  function_name    = "cloudguard-idle-stop"
  description      = "Scales CloudGuard to zero after ${var.idle_stop_minutes} idle minutes."
  role             = aws_iam_role.idle_stop[0].arn
  runtime          = "python3.13"
  architectures    = ["arm64"]
  handler          = "handler.handler"
  filename         = data.archive_file.idle_stop.output_path
  source_code_hash = data.archive_file.idle_stop.output_base64sha256
  timeout          = 30
  memory_size      = 128

  environment {
    variables = {
      ASG_NAME         = aws_autoscaling_group.app[0].name
      DB_INSTANCE_ID   = aws_db_instance.app[0].identifier
      METRIC_NAMESPACE = local.namespace
      IDLE_MINUTES     = tostring(var.idle_stop_minutes)
      CPU_LIMIT        = "20"
      DRY_RUN          = tostring(var.idle_stop_dry_run)
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.idle_stop[0].name
  }

  depends_on = [aws_iam_role_policy.idle_stop]
}

resource "aws_cloudwatch_event_rule" "idle_stop" {
  count               = local.instances
  name                = "cloudguard-idle-check"
  description         = "Checks every 15 minutes whether CloudGuard is idle."
  schedule_expression = "rate(15 minutes)"
}

resource "aws_cloudwatch_event_target" "idle_stop" {
  count = local.instances
  rule  = aws_cloudwatch_event_rule.idle_stop[0].name
  arn   = aws_lambda_function.idle_stop[0].arn
}

resource "aws_lambda_permission" "idle_stop" {
  count         = local.instances
  statement_id  = "AllowEventBridge"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.idle_stop[0].function_name
  principal     = "events.amazonaws.com"
  source_arn    = aws_cloudwatch_event_rule.idle_stop[0].arn
}

resource "aws_cloudwatch_metric_alarm" "idle_stop_errors" {
  count               = local.instances
  alarm_name          = "cloudguard-idle-stop-errors"
  alarm_description   = "The idle-stop function failed, so CloudGuard will not be scaled to zero automatically."
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = aws_lambda_function.idle_stop[0].function_name }
  statistic           = "Sum"
  period              = 900
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
}
