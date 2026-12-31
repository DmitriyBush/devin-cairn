param(
    [Parameter(Position = 0)]
    [string]$Command,

    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Arguments
)

$ErrorActionPreference = 'Stop'
$python = $env:DEVIN_PYTHON
if (-not $python) {
    $python = (Get-Command python -ErrorAction SilentlyContinue).Source
}
if (-not $python) {
    $python = (Get-Command python3 -ErrorAction SilentlyContinue).Source
}
$browserScript = Join-Path $PSScriptRoot 'browser.py'

if ([string]::IsNullOrWhiteSpace($Command)) {
    Write-Host "Usage: browser.ps1 <command> [args]  (see browser.py --help)"
    exit 1
}
if (-not $python) {
    Write-Host "[browser error] python not found on PATH (set DEVIN_PYTHON)"
    exit 1
}

& $python $browserScript $Command @Arguments
exit $LASTEXITCODE
