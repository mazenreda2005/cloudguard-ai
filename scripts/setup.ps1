<#
.SYNOPSIS
  Create .env with random secrets. Does not overwrite an existing file.
#>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$target = Join-Path $root '.env'
if (Test-Path $target) {
    Write-Host '.env already exists; nothing was changed.'
    exit 0
}

function New-Secret {
    $bytes = New-Object byte[] 24
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    # URL-safe, because the database password becomes part of a connection URL.
    return [Convert]::ToBase64String($bytes).Replace('+', '-').Replace('/', '_')
}

$lines = Get-Content (Join-Path $root '.env.example') -Encoding UTF8 | ForEach-Object {
    if ($_ -match '^(POSTGRES_PASSWORD|BOOTSTRAP_ADMIN_PASSWORD)=$') { "$($Matches[1])=$(New-Secret)" } else { $_ }
}
[System.IO.File]::WriteAllLines($target, $lines)

# Only the current user may read the file.
icacls $target /inheritance:r /grant:r "$($env:USERNAME):(F)" | Out-Null
Write-Host 'Created .env. The administrator sign-in is under BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD.'
Write-Host 'Next: docker compose up -d --build'
