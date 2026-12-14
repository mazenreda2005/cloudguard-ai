resource "aws_iam_policy" "deploy" {
  name = "shop-deploy"
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "*"
      Resource = "*"
    }]
  })
}

resource "aws_kms_key" "shop" {
  description         = "Shop data"
  enable_key_rotation = false
}
