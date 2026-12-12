# Store the Stage 20 API key in .env without showing it on screen or in history.
#   powershell -ExecutionPolicy Bypass -File scripts\env_set_key.ps1
# Use a key made for this stage only, with its own spend limit set in the Anthropic Console.
# The key is typed into a hidden prompt. Nothing is printed except set / unchanged; no value is ever shown.
# Also sets S20_MODEL_MODE=live and S20_SPEND_CAP_USD=0.25 (the owner's approved cap for the dev classifier run,
# 2026-12-09). The code refuses any cap above the $10 stage cap. Writes .env as UTF-8 without a BOM.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'

$secure = Read-Host -Prompt 'Paste the Stage 20 API key (hidden)' -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
}
if (-not $key) { Write-Host 'Nothing entered; .env unchanged.'; exit 1 }

$lines = @()
if (Test-Path $envFile) {
    $lines = @(Get-Content $envFile -Encoding UTF8 |
        Where-Object { $_ -notmatch '^\s*(ANTHROPIC_API_KEY|S20_MODEL_MODE|S20_SPEND_CAP_USD)\s*=' })
}
$lines += "ANTHROPIC_API_KEY=$key"
$lines += 'S20_MODEL_MODE=live'
$lines += 'S20_SPEND_CAP_USD=0.25'

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[IO.File]::WriteAllLines($envFile, [string[]]$lines, $utf8NoBom)
Remove-Variable key
Write-Host 'ANTHROPIC_API_KEY: set (in .env, which git ignores)'
Write-Host 'S20_MODEL_MODE: set'
Write-Host 'S20_SPEND_CAP_USD: set'
Write-Host 'Check with: python -m voicedesk.live   (prints set / missing / invalid only)'
