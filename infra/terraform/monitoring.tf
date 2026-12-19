# CloudWatch: metrics taken from the application's JSON logs, alarms, and one dashboard.
# The containers on every instance send their logs to /cloudguard/app (docker-compose.aws.yml).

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
  group_name = one(aws_autoscaling_group.app[*].name)
  alb        = one(aws_lb.app[*].arn_suffix)
  target     = one(aws_lb_target_group.web[*].arn_suffix)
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
  alarm_description   = "Average CPU of the group above 80% for 15 minutes. Scaling adds instances; if the group is at its maximum, scans are queueing up."
  namespace           = "AWS/EC2"
  metric_name         = "CPUUtilization"
  dimensions          = { AutoScalingGroupName = local.group_name }
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"
}

# Requests that the load balancer itself answered with an error: no healthy instance, or one failed to answer.
resource "aws_cloudwatch_metric_alarm" "alb_errors" {
  count               = local.instances
  alarm_name          = "cloudguard-load-balancer-errors"
  alarm_description   = "The load balancer returned 5 or more errors in 5 minutes. Check the target health and the setup log of new instances."
  namespace           = "AWS/ApplicationELB"
  metric_name         = "HTTPCode_ELB_5XX_Count"
  dimensions          = { LoadBalancer = local.alb }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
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
          alarms = [
            aws_cloudwatch_metric_alarm.app_errors.arn, aws_cloudwatch_metric_alarm.high_cpu[0].arn,
            aws_cloudwatch_metric_alarm.alb_errors[0].arn, aws_cloudwatch_metric_alarm.idle_stop_errors[0].arn,
          ]
        }
      },
      {
        type = "metric", x = 0, y = 2, width = 8, height = 6
        properties = {
          title       = "CPU of the Auto Scaling group (%)", region = var.region, view = "timeSeries", period = 60
          yAxis       = { left = { min = 0, max = 100 } }
          annotations = { horizontal = [{ value = var.scale_cpu_target, label = "Scaling target" }] }
          metrics = [
            ["AWS/EC2", "CPUUtilization", "AutoScalingGroupName", local.group_name, { stat = "Average", label = "Average" }],
            ["...", { stat = "Maximum", label = "Busiest instance" }],
          ]
        }
      },
      {
        type = "metric", x = 8, y = 2, width = 8, height = 6
        properties = {
          title = "Instances in the group", region = var.region, view = "timeSeries", stat = "Maximum", period = 60
          metrics = [
            ["AWS/AutoScaling", "GroupDesiredCapacity", "AutoScalingGroupName", local.group_name, { label = "Desired" }],
            ["AWS/AutoScaling", "GroupInServiceInstances", "AutoScalingGroupName", local.group_name, { label = "In service" }],
            ["AWS/ApplicationELB", "HealthyHostCount", "TargetGroup", local.target, "LoadBalancer", local.alb, { label = "Healthy behind the load balancer" }],
          ]
        }
      },
      {
        type = "metric", x = 16, y = 2, width = 8, height = 6
        properties = {
          title = "Load balancer", region = var.region, view = "timeSeries", period = 60
          metrics = [
            ["AWS/ApplicationELB", "RequestCount", "LoadBalancer", local.alb, { stat = "Sum", label = "Requests" }],
            ["AWS/ApplicationELB", "HTTPCode_ELB_5XX_Count", "LoadBalancer", local.alb, { stat = "Sum", label = "Errors from the load balancer" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 8, width = 8, height = 6
        properties = {
          title = "API requests and finished jobs", region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            [local.namespace, "ApiRequests", { label = "API requests" }],
            [local.namespace, "JobsFinished", { label = "Jobs finished (scans, fixes, evaluations)" }],
          ]
        }
      },
      {
        type = "metric", x = 8, y = 8, width = 8, height = 6
        properties = {
          title = "API response time (ms)", region = var.region, view = "timeSeries", period = 300
          metrics = [
            [local.namespace, "ApiLatency", { stat = "p50", label = "Median" }],
            [local.namespace, "ApiLatency", { stat = "p90", label = "90th percentile" }],
          ]
        }
      },
      {
        type = "metric", x = 16, y = 8, width = 8, height = 6
        properties = {
          title = "Errors and failed jobs", region = var.region, view = "timeSeries", stat = "Sum", period = 300
          metrics = [
            [local.namespace, "AppErrors", { label = "Logged errors" }],
            [local.namespace, "JobsFailed", { label = "Failed jobs" }],
          ]
        }
      },
      {
        type = "metric", x = 0, y = 14, width = 8, height = 6
        properties = {
          title = "RDS database", region = var.region, view = "timeSeries", stat = "Average", period = 300
          metrics = [
            ["AWS/RDS", "CPUUtilization", "DBInstanceIdentifier", aws_db_instance.app[0].identifier, { label = "CPU (%)" }],
            ["AWS/RDS", "DatabaseConnections", "DBInstanceIdentifier", aws_db_instance.app[0].identifier, { label = "Connections", yAxis = "right" }],
          ]
        }
      },
      {
        type = "metric", x = 8, y = 14, width = 8, height = 6
        properties = {
          title = "Idle-stop Lambda", region = var.region, view = "timeSeries", stat = "Sum", period = 900
          metrics = [
            ["AWS/Lambda", "Invocations", "FunctionName", aws_lambda_function.idle_stop[0].function_name, { label = "Runs" }],
            ["AWS/Lambda", "Errors", "FunctionName", aws_lambda_function.idle_stop[0].function_name, { label = "Errors" }],
          ]
        }
      },
      {
        type = "metric", x = 16, y = 14, width = 8, height = 6
        properties = {
          title = "S3 bucket size (bytes, daily)", region = var.region, view = "timeSeries", stat = "Average", period = 86400
          metrics = [
            ["AWS/S3", "BucketSizeBytes", "BucketName", aws_s3_bucket.artifacts.bucket, "StorageType", "StandardStorage"],
          ]
        }
      },
      {
        type = "log", x = 0, y = 20, width = 24, height = 6
        properties = {
          title  = "Latest errors and failed jobs, from every instance"
          region = var.region
          view   = "table"
          query  = "SOURCE '${aws_cloudwatch_log_group.app.name}' | fields @timestamp, @logStream, event, message | filter level = 'ERROR' or event = 'job_failed' | sort @timestamp desc | limit 20"
        }
      },
    ]
  })
}
