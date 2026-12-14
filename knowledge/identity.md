# Identity

## IAM least privilege
source: https://docs.aws.amazon.com/IAM/latest/UserGuide/best-practices.html
controls: iam.admin_policy, iam.broad_permissions

Grant only the actions and resources a workload needs. A statement with Effect Allow, Action * and Resource * is full administrator access. Allow combined with NotAction grants everything except the listed actions and is almost as broad. Statements with Effect Deny restrict access and are not a problem, whatever wildcards they contain. The right replacement actions depend on what the workload does; if the code does not show it, ask the owner and use IAM Access Analyzer, which can generate a policy from CloudTrail activity.

## Role trust policies
source: https://docs.aws.amazon.com/IAM/latest/UserGuide/id_roles_create_for-user_externalid.html
controls: iam.public_trust

The assume_role_policy decides who can use a role. Principal { AWS = "*" } lets any AWS account try to assume it. Name specific account or role ARNs, or a service principal. For third parties add an sts:ExternalId condition. The correct account ID must come from the owner.

## Instance metadata service
source: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-service.html
controls: ec2.imdsv2

IMDSv1 answers simple GET requests, so a server-side request forgery bug in an application can leak the instance role credentials. Requiring IMDSv2 adds a session token. In Terraform add metadata_options with http_tokens = "required". Very old SDKs that only support IMDSv1 stop working; containers on the instance may need http_put_response_hop_limit = 2.

## Database IAM authentication
source: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.IAMDBAuth.html
controls: rds.iam_auth

IAM database authentication replaces long-lived passwords with short-lived tokens. Enabling it does not disable password login and needs database users configured for it.

## Hardcoded secrets
source: https://docs.aws.amazon.com/secretsmanager/latest/userguide/best-practices.html
controls: secrets.hardcoded

Secrets in code end up in version control, plan output and Terraform state. Store them in AWS Secrets Manager or SSM Parameter Store and pass a reference. For RDS, manage_master_user_password = true lets RDS create and rotate the password, and password must then be removed. For other uses, take the value from a variable marked sensitive with no default. A secret that was ever committed must be rotated; removing it from the code is not enough. A variable reference is not a hardcoded secret.
