# Storage

## S3 Block Public Access
source: https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html
controls: s3.public_access_block

Block Public Access overrides ACLs and bucket policies that would make objects public. It has four independent settings: block_public_acls and ignore_public_acls deal with ACLs, block_public_policy and restrict_public_buckets deal with policies. All four must be true for full protection; a resource that sets only some of them leaves a path open. In Terraform use aws_s3_bucket_public_access_block and reference the bucket id. Buckets created in recent years have it on by default at creation, but declaring it keeps the setting enforced and visible in review. Enabling it breaks static website hosting or anonymous downloads served directly from the bucket; serve those through CloudFront with origin access control instead.

## S3 access control lists
source: https://docs.aws.amazon.com/AmazonS3/latest/userguide/about-object-ownership.html
controls: s3.public_acl

ACLs are a legacy access mechanism. The recommended setting is object ownership BucketOwnerEnforced, which disables ACLs so that only policies grant access. ACLs such as public-read and public-read-write give every internet user read or write access, and authenticated-read covers any AWS account, not only yours. To fix a public ACL, set it to private, or remove the ACL together with switching ownership to BucketOwnerEnforced. Check whether another account uploads objects with ACLs before disabling them.

## S3 bucket policies and public principals
source: https://docs.aws.amazon.com/AmazonS3/latest/userguide/access-control-block-public-access.html#access-control-block-public-access-policy-status
controls: s3.public_policy

A bucket policy statement that allows Principal * is public unless a condition limits it to fixed values, for example aws:PrincipalOrgID, aws:SourceVpce, aws:SourceArn or a fixed aws:SourceIp range. Such a condition makes the statement non-public. Prefer naming the accounts or roles that need access. For public content, grant access to a CloudFront distribution only.

## S3 versioning
source: https://docs.aws.amazon.com/AmazonS3/latest/userguide/Versioning.html
controls: s3.versioning

Versioning keeps every version of an object, so overwrites and deletions can be undone. Status Suspended stops creating new versions and does not count as enabled. In Terraform use aws_s3_bucket_versioning with status Enabled. Versioning increases storage cost; add a lifecycle rule that expires noncurrent versions.

## S3 logging, encryption and TLS
source: https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html
controls: s3.logging, s3.customer_key, s3.tls_only

All new objects in S3 are encrypted with SSE-S3 by default, so the absence of an encryption block is not missing encryption; a customer managed KMS key adds control over who can decrypt and an audit trail. Server access logs or CloudTrail data events record object access; the log destination must be a different bucket. To require TLS, add a Deny statement for requests where aws:SecureTransport is false.

## EBS and EFS encryption
source: https://docs.aws.amazon.com/ebs/latest/userguide/ebs-encryption.html
controls: ebs.encryption, efs.encryption, ec2.root_volume_encryption

Set encrypted = true on aws_ebs_volume, on instance block devices and on aws_efs_file_system. Encryption cannot be switched on for an existing volume or file system: Terraform will replace the resource, which destroys its data unless it is first copied through an encrypted snapshot or a transfer. Account-level EBS encryption by default covers volumes that code forgets. Flag the replacement clearly to the owner.
