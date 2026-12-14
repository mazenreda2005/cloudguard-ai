# Data protection, logging and resilience

## KMS key rotation
source: https://docs.aws.amazon.com/kms/latest/developerguide/rotate-keys.html
controls: kms.rotation

Automatic rotation is off by default for customer managed keys. enable_key_rotation = true creates new key material every year and keeps the old material for decryption, so no data needs re-encrypting. It applies to symmetric encryption keys only.

## RDS encryption, backups and deletion protection
source: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Overview.Encryption.html
controls: rds.encryption, rds.backup, rds.deletion_protection

storage_encrypted defaults to false in Terraform. It cannot be changed in place: Terraform replaces the instance, so an existing database must be migrated through an encrypted snapshot copy. backup_retention_period = 0 disables automated backups and point-in-time recovery; 7 to 35 days is typical for production. deletion_protection = true stops accidental deletion.

## CloudTrail configuration
source: https://docs.aws.amazon.com/awscloudtrail/latest/userguide/best-practices-security.html
controls: cloudtrail.multi_region, cloudtrail.log_validation, cloudtrail.customer_key

A trail should cover all regions, because attackers use regions nobody watches: is_multi_region_trail = true. enable_log_file_validation = true adds signed digests that show whether log files were changed or deleted. Both default to false in Terraform. A KMS key on the trail adds control over who can read the logs and needs a key policy that lets CloudTrail use it.

## SNS and SQS encryption
source: https://docs.aws.amazon.com/sns/latest/dg/sns-server-side-encryption.html
controls: sns.encryption, sqs.encryption

SNS topics are not encrypted at rest unless kms_master_key_id is set. The AWS managed key alias/aws/sns is the simplest choice, but AWS services such as CloudWatch alarms and S3 events cannot publish to a topic that uses it; those need a customer managed key whose policy allows the service. New SQS queues use SSE-SQS by default.

## DynamoDB recovery
source: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Point-in-time-recovery.html
controls: dynamodb.pitr

Point-in-time recovery keeps continuous backups for up to 35 days and is off by default. Add a point_in_time_recovery block with enabled = true. It adds cost per GB stored and has no performance impact.

## Container registry hygiene
source: https://docs.aws.amazon.com/AmazonECR/latest/userguide/image-tag-mutability.html
controls: ecr.scan_on_push, ecr.immutable_tags

Mutable tags let a pushed image replace one that was already reviewed. image_tag_mutability = "IMMUTABLE" prevents it, and breaks pipelines that re-push tags such as latest. scan_on_push = true in image_scanning_configuration checks images for known vulnerabilities.

## Log retention
source: https://docs.aws.amazon.com/AmazonCloudWatch/latest/logs/Working-with-log-groups-and-streams.html
controls: cloudwatch.retention

Log groups keep data forever by default, which adds cost and can conflict with data-retention rules. Set retention_in_days to the period your policy requires; security logs are commonly kept for at least a year. Lowering retention deletes older events.

## Scanner suppression comments
source: https://www.checkov.io/2.Basics/Suppressing%20and%20Skipping%20Policies.html
controls: scan.suppression

Inline comments can tell a scanner to skip a rule. They are legitimate for accepted risks with a stated reason, but they also hide problems from review. Check that each one names a specific rule, gives a reason and has an owner. Do not add a suppression as a way to fix a finding.
