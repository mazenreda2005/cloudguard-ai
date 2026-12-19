# CloudWatch: metrics taken from the application's JSON logs, alarms, and one dashboard.
# The containers send their logs to /cloudguard/app (docker-compose.aws.yml).

locals {
  namespace = "CloudGuard"
  # name => [filter pattern, value, unit]
  log_metrics = {
    ApiRequests  = ["{ $.event = \"http_request\" }", "1", "Count"]
    ApiLatency   = ["{ $.event = \"http_request\" }", "$.duration_ms", "Milliseconds"]
    JobsFinished = ["{ $.event = \"job_finished\" }", "1", "Count"]
    JobsFailed   = ["{ $.event = \"job_failed\" }", "1", "Count"]
    AppErrors    = ["{ $.level = \"ERROR\" }", "1", "Count"]
  }
  instance_dimension = { InstanceId = one(aws_instance.app[*].id) }
}

resource "aws_cloudwatch_log_metric_filter" "app" {
  for_each       = local.log_metrics
  name           = each.key
  log_group_name = aws_cloudwatch_log_group.app.name
  pattern        = each.value[0]

  metric_transformation {
    name      = each.key
    namespace = local.namespace
    value     = each.value[1]
    unit      = each.value[2]
  }
}

resource "aws_cloudwatch_metric_alarm" "app_errors" {
  alarm_name          = "cloudguard-app-errors"
  alarm_description   = "The application logged an error. Read /cloudguard/app for the details."
  namespace           = local.namespace
  metric_name         = "AppErrors"
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  depends_on          = [aws_cloudwatch_log_metric_filter.app]
}

resource "aws_cloudwatch_metric_alarm" "high_cpu" {
  count               = local.instances
  alarm_name          = "cloudguard-high-cpu"
  alarm_description   = "CPU above 80% for 15 minutes: scans are queueing up. Consider a larger instance."
  namespace           = "AWS/EC2"
  metric_name         = "CPUUtilization"
  dimensions          = local.instance_dimension
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

# A failed host check moves the instance to healthy hardware, keeping its disk, IP and ID.
resource "aws_cloudwatch_metric_alarm" "recover" {
  count               = local.instances
  alarm_name          = "cloudguard-system-check-recover"
  alarm_description   = "The AWS host failed its status check. The instance is recovered automatically."
  namespace           = "AWS/EC2"
  metric_name         = "StatusCheckFailed_System"
  dimensions          = local.instance_dimension
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 2
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = ["arn:aws:automate:${var.region}:ec2:recover"]
}

resource "aws_cloudwatch_dashboard" "main" {
  count          = local.instances
  dashboard_name = "CloudGuard"
  dashboard_body = jsonencode({
    widgets = [
      {
        type = "alarm", x = 0, y = 0, width = 24, height = 2
        properties = {
          title = "Alarms"
          alarms = concat(
            [aws_cloudwatch_metric_alarm.app_errors.arn, aws_cloudwatch_metric_alarm.high_cpu[0].arn],
            [aws_cloudwatch_metric_alarm.recover[0].arn, aws_cloudwatch_metric_alarm.idle_stop_errors[0].arn],
          )
        }
      },
      {
        type = "metric", x = 0, y = 2, width = 8, height = 6
        properties = {
          title = "EC2 CPU (%)", region = var.region, view = "timeSeries", stat = "Average", period = 300
          yAxis = { left = { min = 0, max = 100 } }
          metrics = [
            ["AWS/EC2", "CPUUtilization", "InstanceId", local.instance_dimension.InstanceId, { label = "Average" }],
            ["...", { stat = "Maximum", label = "Peak" }],
          ]
        }
      },
      {
        type = "metric", x = 8, y = 2, width = 8, height = 6
        properties = {
          title = "API requests and finished jobs", region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            [local.namespace, "ApiRequests", { label = "API requests" }],
            [local.namespace, "JobsFinished", { label = "Jobs finished (scans, fixes, evaluations)" }],
          ]
        }
      },
      {
        type = "metric", x = 16, y = 2, width = 8, height = 6
        properties = {
          title = "Errors and failed jobs", region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            [local.namespace, "AppErrors", { label = "Logged errors" }],
            [local.namespace, "JobsFailed", { label = "Failed jobs" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 8, width = 8, height = 6
        properties = {
          title = "API response time (ms)", region = var.region, view = "timeSeries", period = 300
          metrics = [
            [local.namespace, "ApiLatency", { stat = "p50", label = "Median" }],
            [local.namespace, "ApiLatency", { stat = "p90", label = "90th percentile" }],
          ]
        }
      },
      {
        type = "metric", x = 8, y = 8, width = 8, height = 6
        properties = {
          title = "EC2 network (bytes)", region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            ["AWS/EC2", "NetworkIn", "InstanceId", local.instance_dimension.InstanceId, { label = "In" }],
            ["AWS/EC2", "NetworkOut", "InstanceId", local.instance_dimension.InstanceId, { label = "Out" }],
          ]
        }
      },
      {
        type = "metric", x = 16, y = 8, width = 8, height = 6
        properties = {
          title = "Idle-stop Lambda", region = var.region, view = "timeSeries", stat = "Sum", period = 900
          metrics = [
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.idle_stop[0].function_name, { label = "Runs" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.idle_stop[0].function_name, { label = "Errors" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 14, width = 8, height = 6
        properties = {
          title = "S3 bucket size (bytes, daily)", region = var.region, view = "timeSeries", stat = "Average", period = 86400
          metrics = [
            ["AWS/S3", "BucketSizeBytes", "BucketName", aws_s3_bucket.artifacts.bucket, "StorageType", "StandardStorage"],
          ]
        }
      },
      {
        type = "log", x = 8, y = 14, width = 16, height = 6
        properties = {
          title  = "Latest errors and failed jobs"
          region = var.region
          view   = "table"
          query  = "SOURCE '${aws_cloudwatch_log_group.app.name}' | fields @timestamp, @logStream, event, message | filter level = 'ERROR' or event = 'job_failed' | sort @timestamp desc | limit 20"
        }
      },
    ]
  })
}
