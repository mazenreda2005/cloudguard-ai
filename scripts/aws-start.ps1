# Starts CloudGuard on AWS after the idle-stop Lambda scaled it to zero: the RDS database first, then one instance.
# Run before a demo. A new instance builds its containers and is ready after about 20 minutes.
$ErrorActionPreference = 'Stop'
$region = 'eu-north-1'

$state = aws rds describe-db-instances --region $region --db-instance-identifier cloudguard `
  --query 'DBInstances[0].DBInstanceStatus' --output text
if ($state -eq 'stopped') {
  aws rds start-db-instance --region $region --db-instance-identifier cloudguard | Out-Null
}
Write-Host "Database: $state. Waiting until it is available..."
aws rds wait db-instance-available --region $region --db-instance-identifier cloudguard

aws autoscaling update-auto-scaling-group --region $region --auto-scaling-group-name cloudguard `
  --min-size 1 --desired-capacity 1
# The idle-stop Lambda stops the database while the group is at zero. If it ran in the moment between the wait above
# and the group change, start the database again.
$state = aws rds describe-db-instances --region $region --db-instance-identifier cloudguard `
  --query 'DBInstances[0].DBInstanceStatus' --output text
if ($state -ne 'available') {
  Write-Host "Database is $state again; starting it."
  aws rds wait db-instance-stopped --region $region --db-instance-identifier cloudguard
  aws rds start-db-instance --region $region --db-instance-identifier cloudguard | Out-Null
}
Write-Host 'The group is starting one instance. Run scripts/open-dashboard.ps1 once it is in service.'
