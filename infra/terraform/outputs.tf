output "artifacts_bucket" {
  description = "Set S3_BUCKET to this."
  value       = aws_s3_bucket.artifacts.bucket
}

output "app_role" {
  value = aws_iam_role.app.name
}

output "instance_id" {
  value = one(aws_instance.app[*].id)
}

output "open_dashboard" {
  description = "Run this, then open http://localhost:5173"
  value = var.create_instance ? join(" ", [
    "aws ssm start-session --region ${var.region} --target ${aws_instance.app[0].id}",
    "--document-name AWS-StartPortForwardingSession --parameters portNumber=5173,localPortNumber=5173",
  ]) : null
}
