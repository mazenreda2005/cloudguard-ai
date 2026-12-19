# One IAM user per team member, all in one group. Set team_members in terraform.tfvars.
#
# Terraform creates no passwords or access keys, so none end up in its state. Each person gets a console password
# from an administrator (IAM console, Security credentials, "Enable console access", "Require password reset"),
# then sets their own and adds MFA. For the AWS CLI they use `aws login` or create their own access key.

resource "aws_iam_group" "team" {
  name = "cloudguard-team"
}

resource "aws_iam_user" "member" {
  for_each = var.team_members
  name     = each.value
  tags     = { Project = "cloudguard" }
}

resource "aws_iam_user_group_membership" "member" {
  for_each = var.team_members
  user     = aws_iam_user.member[each.value].name
  groups   = [aws_iam_group.team.name]
}

# Lets people change their own password and manage their own MFA device and access keys.
resource "aws_iam_group_policy_attachment" "self_service" {
  group      = aws_iam_group.team.name
  policy_arn = "arn:aws:iam::aws:policy/IAMUserChangePassword"
}

data "aws_iam_policy_document" "team" {
  statement {
    sid = "OwnCredentials"
    actions = [
      "iam:GetUser", "iam:ListMFADevices", "iam:CreateVirtualMFADevice", "iam:EnableMFADevice",
      "iam:ResyncMFADevice", "iam:ListAccessKeys", "iam:CreateAccessKey", "iam:UpdateAccessKey", "iam:DeleteAccessKey",
    ]
    resources = [
      "arn:aws:iam::${var.account_id}:user/$${aws:username}",
      "arn:aws:iam::${var.account_id}:mfa/$${aws:username}",
    ]
  }

  # Open the dashboard: a Session Manager tunnel through a CloudGuard instance to the internal load balancer.
  statement {
    sid       = "TunnelThroughCloudGuardInstances"
    actions   = ["ssm:StartSession"]
    resources = ["arn:aws:ec2:${var.region}:${var.account_id}:instance/*"]
    condition {
      test     = "StringEquals"
      variable = "ssm:resourceTag/Project"
      values   = ["cloudguard"]
    }
  }

  statement {
    sid     = "TunnelDocuments"
    actions = ["ssm:StartSession"]
    resources = [
      "arn:aws:ssm:${var.region}::document/AWS-StartPortForwardingSession",
      "arn:aws:ssm:${var.region}::document/AWS-StartPortForwardingSessionToRemoteHost",
    ]
  }

  statement {
    sid       = "OwnSessions"
    actions   = ["ssm:TerminateSession", "ssm:ResumeSession"]
    resources = ["arn:aws:ssm:*:${var.account_id}:session/$${aws:username}-*"]
  }

  # Look at the deployment and its monitoring. These list and describe actions do not support resource-level
  # permissions, so they need "*". They return configuration and metrics, not data.
  statement {
    sid = "ReadOnlyViews"
    actions = [
      "ec2:DescribeInstances", "autoscaling:DescribeAutoScalingGroups", "autoscaling:DescribeScalingActivities",
      "elasticloadbalancing:DescribeLoadBalancers", "elasticloadbalancing:DescribeTargetHealth",
      "elasticloadbalancing:DescribeTargetGroups", "cloudwatch:ListDashboards", "cloudwatch:GetMetricData",
      "cloudwatch:ListMetrics",
    ]
    resources = ["*"]
  }

  # The views that can be limited to this project's database, dashboard and alarms.
  statement {
    sid     = "ReadProjectViews"
    actions = ["rds:DescribeDBInstances", "cloudwatch:GetDashboard", "cloudwatch:DescribeAlarms"]
    resources = [
      "arn:aws:rds:${var.region}:${var.account_id}:db:cloudguard",
      "arn:aws:cloudwatch::${var.account_id}:dashboard/CloudGuard",
      "arn:aws:cloudwatch:${var.region}:${var.account_id}:alarm:cloudguard-*",
    ]
  }

  statement {
    sid       = "FindLogGroups"
    actions   = ["logs:DescribeLogGroups", "logs:GetQueryResults"]
    resources = ["*"]
  }

  statement {
    sid       = "ReadProjectLogs"
    actions   = ["logs:StartQuery", "logs:FilterLogEvents", "logs:GetLogEvents", "logs:DescribeLogStreams"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*", "arn:aws:logs:${var.region}:${var.account_id}:log-group:/aws/lambda/cloudguard-*"]
  }

  # Results and reports in the bucket, read-only.
  statement {
    sid       = "ListResults"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.artifacts.arn]
  }

  statement {
    sid       = "ReadResults"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/results/*", "${aws_s3_bucket.artifacts.arn}/processed/*"]
  }
}

resource "aws_iam_group_policy" "team" {
  name   = "cloudguard-team"
  group  = aws_iam_group.team.name
  policy = data.aws_iam_policy_document.team.json
}
