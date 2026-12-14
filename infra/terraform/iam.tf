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

  statement {
    sid       = "WriteReports"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/cloudguard/*"]
  }

  # The application archive that the setup script on the instance installs from.
  statement {
    sid       = "ReadRelease"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.artifacts.arn}/release/*"]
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
