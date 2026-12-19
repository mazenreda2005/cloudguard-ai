output "artifacts_bucket" {
  description = "Set S3_BUCKET to this."
  value       = aws_s3_bucket.artifacts.bucket
}

output "app_role" {
  value = aws_iam_role.app.name
}

output "autoscaling_group" {
  value = one(aws_autoscaling_group.app[*].name)
}

output "load_balancer" {
  description = "Internal address; reachable only through a Session Manager tunnel (scripts/open-dashboard.ps1)."
  value       = one(aws_lb.app[*].dns_name)
}

output "database" {
  description = "RDS identifier. The password is in Secrets Manager, managed by RDS."
  value       = one(aws_db_instance.app[*].identifier)
}

output "team_group" {
  value = aws_iam_group.team.name
}
