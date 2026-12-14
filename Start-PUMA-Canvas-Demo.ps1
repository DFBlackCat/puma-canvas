[CmdletBinding()]
param(
    [int]$Port = 8643,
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
$liveData = [IO.Path]::GetFullPath((Join-Path $root 'native-data'))
$resolvedData = if ($DataDir) { [IO.Path]::GetFullPath($DataDir) } else { Join-Path $root 'demo-data' }
if ($resolvedData.TrimEnd('\') -ieq $liveData.TrimEnd('\')) {
    throw 'Demonstration mode must use an isolated data directory, not native-data.'
}

Get-ChildItem Env: | Where-Object Name -Match '^(GIT_|PYTHON|PUMA_)' |
    ForEach-Object { Remove-Item -LiteralPath "Env:$($_.Name)" }
$env:PUMA_RESEARCH_ROOT = $root
$env:PUMA_MAP_OFFLINE = '1'
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_CONFIG_GLOBAL = 'NUL'
$env:GIT_TERMINAL_PROMPT = '0'
$env:PYTHONNOUSERSITE = '1'

Write-Host 'Starting PUMA Canvas — Demonstration Mode (isolated synthetic fixtures; physical execution disabled).' -ForegroundColor Yellow
Write-Host "Demo data directory: $resolvedData"

$serverArgs = @('--native-only', '--preview', '--port', "$Port", '--data-dir', $resolvedData)
if ($NoBrowser) { $serverArgs += '--no-browser' }
& $python (Join-Path $canvasDir 'server.py') @serverArgs
exit $LASTEXITCODE
