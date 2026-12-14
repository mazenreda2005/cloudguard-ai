<#
.SYNOPSIS
  Start CloudGuard on this computer with Amazon Bedrock. Model calls cost money.
.DESCRIPTION
  Your own AWS credentials never enter a container. This script asks AWS for temporary
  credentials that can only call the two configured models, and gives them to the AI worker.
  They expire after 8 hours; run the script again to renew them.
#>
param([int]$Hours = 8)
$ErrorActionPreference = 'Stop'
$region = 'eu-north-1'
$models = 'anthropic.claude-haiku-5-5', 'anthropic.claude-sonnet-5-5'
$root = Split-Path $PSScriptRoot -Parent

$account = aws sts get-caller-identity --query Account --output text --region $region
if ($LASTEXITCODE) { throw 'AWS sign-in failed. Check it with: aws sts get-caller-identity' }

$profiles = @($models | ForEach-Object { "arn:aws:bedrock:${region}:${account}:inference-profile/eu.$_" })
$policy = @{
    Version   = '2012-10-17'
    Statement = @(
        @{ Effect = 'Allow'; Action = 'bedrock:InvokeModel'; Resource = $profiles }
        # The EU profiles choose the region, and the condition stops calls that bypass them.
        @{
            Effect    = 'Allow'
            Action    = 'bedrock:InvokeModel'
            Resource  = @($models | ForEach-Object { "arn:aws:bedrock:eu-*::foundation-model/$_" })
            Condition = @{ StringEquals = @{ 'bedrock:InferenceProfileArn' = $profiles } }
        }
    )
}
$policyFile = New-TemporaryFile
$names = 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN', 'LLM_PROVIDER'
$previous = @{}
foreach ($name in $names) { $previous[$name] = [Environment]::GetEnvironmentVariable($name) }
try {
    [IO.File]::WriteAllText($policyFile, ($policy | ConvertTo-Json -Depth 6 -Compress))
    $answer = aws sts get-federation-token --name cloudguard-local --duration-seconds ($Hours * 3600) `
        --policy "file://$policyFile" --region $region --output json
    if ($LASTEXITCODE) { throw 'AWS did not issue temporary credentials. This needs an IAM user, not a role.' }
    $credentials = ($answer | Out-String | ConvertFrom-Json).Credentials
    $env:AWS_ACCESS_KEY_ID = $credentials.AccessKeyId
    $env:AWS_SECRET_ACCESS_KEY = $credentials.SecretAccessKey
    $env:AWS_SESSION_TOKEN = $credentials.SessionToken
    $env:LLM_PROVIDER = 'bedrock'
    Push-Location $root
    docker compose -f docker-compose.yml -f docker-compose.bedrock.yml up -d --build
    if ($LASTEXITCODE) { throw 'Docker Compose failed.' }
    Write-Host "Started with Bedrock. The credentials expire in $Hours hours."
    Write-Host 'Back to mock mode: docker compose up -d'
}
finally {
    Remove-Item $policyFile -Force
    foreach ($name in $names) { [Environment]::SetEnvironmentVariable($name, $previous[$name]) }
    if ((Get-Location).Path -eq $root) { Pop-Location }
}
