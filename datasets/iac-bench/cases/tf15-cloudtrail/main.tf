resource "aws_cloudtrail" "single" {
  name           = "single"
  s3_bucket_name = "example-trail-bucket"
}

resource "aws_cloudtrail" "organization" {
  name                       = "organization"
  s3_bucket_name             = "example-trail-bucket"
  is_multi_region_trail      = true
  enable_log_file_validation = true
  kms_key_id                 = "arn:aws:kms:eu-north-1:111122223333:key/example"
}
