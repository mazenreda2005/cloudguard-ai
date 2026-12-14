resource "aws_iam_policy" "operators" {
  name   = "operators"
  policy = <<-POLICY
    {
      "Version": "2012-10-17",
      "Statement": [
        {
          "Effect": "Allow",
          "NotAction": "organizations:LeaveOrganization",
          "Resource": "*"
        }
      ]
    }
  POLICY
}

resource "aws_iam_policy" "reader" {
  name = "reader"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["s3:GetObject"]
      Resource = "arn:aws:s3:::example-records-bucket/*"
    }]
  })
}
