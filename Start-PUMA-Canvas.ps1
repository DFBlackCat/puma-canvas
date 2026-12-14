[CmdletBinding()]
param(
    [int]$Port = 8642,
    [switch]$NoBrowser,
    [string]$DataDir = ''
)
$ErrorActionPreference = 'Stop'
$canvasDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$root = Split-Path -Parent $canvasDir
$python = Join-Path $root 'puma\.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'Run Install-PUMA-Canvas-Native.ps1 first to provision the isolated PUMA runtime.'
}
$resolvedData = if ($DataDir) { [IO.Path]::GetFullPath($DataDir) } else { Join-Path $root 'native-data' }
Get-ChildItem Env: | Where-Object Name -Match '^(GIT_|PYTHON|PUMA_)' |
    ForEach-Object { Remove-Item -LiteralPath "Env:$($_.Name)" }
$env:PUMA_RESEARCH_ROOT = $root
$env:PUMA_MAP_OFFLINE = '1'
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_CONFIG_GLOBAL = 'NUL'
$env:GIT_TERMINAL_PROMPT = '0'
$env:PYTHONNOUSERSITE = '1'

Write-Host 'Starting PUMA Canvas — Normal Practitioner Mode (authorised device discovery & execution enabled).' -ForegroundColor Cyan
Write-Host "Data directory: $resolvedData"
Write-Host 'Tip: For isolated exploration with physical execution disabled, run Start-PUMA-Canvas-Demo.ps1 instead.'

$serverArgs = @('--native-only', '--port', "$Port", '--data-dir', $resolvedData)
if ($NoBrowser) { $serverArgs += '--no-browser' }
& $python (Join-Path $canvasDir 'server.py') @serverArgs
exit $LASTEXITCODE
