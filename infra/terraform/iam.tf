# The only identity the application uses in AWS.

data "aws_iam_policy_document" "assume_ec2" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ec2.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "app" {
  # A cross-region profile needs two grants: the profile itself, and the model in every region it routes to.
  statement {
    sid     = "InvokeThroughEuProfiles"
    actions = ["bedrock:InvokeModel"]
    resources = [
      for model in var.bedrock_models : "arn:aws:bedrock:${var.region}:${var.account_id}:inference-profile/eu.${model}"
    ]
  }

  # The condition stops the role from calling the models directly, outside the EU profiles.
  statement {
    sid     = "ModelsBehindThoseProfiles"
    actions = ["bedrock:InvokeModel"]
    resources = [
      for pair in setproduct(var.bedrock_regions, var.bedrock_models) :
      "arn:aws:bedrock:${pair[0]}::foundation-model/${pair[1]}"
    ]
    condition {
      test     = "StringEquals"
      variable = "bedrock:InferenceProfileArn"
      values = [
        for model in var.bedrock_models :
        "arn:aws:bedrock:${var.region}:${var.account_id}:inference-profile/eu.${model}"
      ]
    }
  }

  # Bucket layout: raw/ (uploads and the benchmark), processed/ (fixed files), results/ (reports and metrics).
  # The app adds uploads, processed files and results. It never deletes or overwrites the benchmark.
  statement {
    sid     = "WritePipelineData"
    actions = ["s3:PutObject"]
    resources = [
      "${aws_s3_bucket.artifacts.arn}/raw/projects/*",
      "${aws_s3_bucket.artifacts.arn}/processed/*",
      "${aws_s3_bucket.artifacts.arn}/results/*",
    ]
  }

  # The benchmark for evaluations, and the application archive that each instance installs from.
  statement {
    sid     = "ReadDatasetAndRelease"
    actions = ["s3:GetObject"]
    resources = [
      "${aws_s3_bucket.artifacts.arn}/raw/datasets/*",
      "${aws_s3_bucket.artifacts.arn}/release/*",
    ]
  }

  statement {
    sid       = "ListDataset"
    actions   = ["s3:ListBucket"]
    resources = [aws_s3_bucket.artifacts.arn]
    condition {
      test     = "StringLike"
      variable = "s3:prefix"
      values   = ["raw/datasets/*"]
    }
  }


  # At boot: the RDS master password, which RDS manages in Secrets Manager.
  dynamic "statement" {
    for_each = aws_db_instance.app
    content {
      sid       = "ReadDatabaseSecret"
      actions   = ["secretsmanager:GetSecretValue"]
      resources = [statement.value.master_user_secret[0].secret_arn]
    }
  }

  # At boot: settings under /cloudguard/ (model provider, optional API key, the administrator password).
  statement {
    sid       = "ReadOwnParameters"
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${local.params}/*"]
  }

  # The first instance stores the administrator password it generated. Later ones only read it.
  statement {
    sid       = "StoreAdminPassword"
    actions   = ["ssm:PutParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${local.params}/admin-password"]
  }

  statement {
    sid       = "WriteLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.app.arn}:*"]
  }
}

resource "aws_iam_role" "app" {
  name               = "cloudguard-app"
  assume_role_policy = data.aws_iam_policy_document.assume_ec2.json
}

resource "aws_iam_role_policy" "app" {
  name   = "cloudguard-app"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}
