variable "payment_api_token" {
  type      = string
  sensitive = true
}

resource "aws_lambda_function" "notify" {
  function_name = "notify"
  role          = "arn:aws:iam::111122223333:role/notify"
  handler       = "main.handler"
  runtime       = "python3.13"
  filename      = "notify.zip"

  environment {
    variables = {
      DB_PASSWORD = "tr0ub4dor-and-3-horses"
    }
  }
}

resource "aws_lambda_function" "charge" {
  function_name = "charge"
  role          = "arn:aws:iam::111122223333:role/charge"
  handler       = "main.handler"
  runtime       = "python3.13"
  filename      = "charge.zip"

  environment {
    variables = {
      PAYMENT_API_TOKEN = var.payment_api_token
    }
  }
}
