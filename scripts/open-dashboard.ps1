# Opens the dashboard at http://localhost:5173 through an encrypted Session Manager tunnel. The tunnel runs through
# one CloudGuard instance to the internal load balancer, which nothing on the internet can reach.
# Needs the AWS CLI and the Session Manager plugin. Team members can run it with their own IAM user.
param([int]$LocalPort = 5173)
$ErrorActionPreference = 'Stop'
$region = 'eu-north-1'

$instance = aws autoscaling describe-auto-scaling-groups --region $region --auto-scaling-group-names cloudguard `
  --query "AutoScalingGroups[0].Instances[?LifecycleState=='InService'].InstanceId | [0]" --output text
if (-not $instance -or $instance -eq 'None') {
  throw 'No instance is in service. Run scripts/aws-start.ps1, or wait until the new instance has finished building.'
}
$balancer = aws elbv2 describe-load-balancers --region $region --names cloudguard `
  --query 'LoadBalancers[0].DNSName' --output text

Write-Host "Tunnel through $instance. Open http://localhost:$LocalPort and keep this window open."
aws ssm start-session --region $region --target $instance --document-name AWS-StartPortForwardingSessionToRemoteHost `
  --parameters "host=$balancer,portNumber=80,localPortNumber=$LocalPort"
