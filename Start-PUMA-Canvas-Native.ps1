[CmdletBinding()]
param(
    [ValidateRange(0, 65535)][int]$Port = 0,
    [switch]$NoBrowser,
    [switch]$Live,
    [ValidateSet('Demo', 'Normal')][string]$Mode = 'Demo',
    [string]$DataDir = ''
)
$ErrorActionPreference = 'Stop'
$canvasDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$version = [IO.File]::ReadAllText((Join-Path $canvasDir 'VERSION')).Trim()
$useLive = $Live.IsPresent -or ($Mode -eq 'Normal')
if ($useLive -and $version -notmatch '-(?:beta|rc)\.') { throw "Canvas $version is offline only. Use Start-PUMA-Canvas-Demo.ps1." }
$resolvedPort = if ($PSBoundParameters.ContainsKey('Port')) { $Port } elseif ($useLive) { 8642 } else { 8643 }
$target = if ($useLive) {
    Join-Path $canvasDir 'Start-PUMA-Canvas.ps1'
} else {
    Write-Host 'Starting the isolated Demo. Prefer Start-PUMA-Canvas-Demo.ps1.' -ForegroundColor Yellow
    Join-Path $canvasDir 'Start-PUMA-Canvas-Demo.ps1'
}
$passArgs = @{ Port = $resolvedPort }
if ($NoBrowser) { $passArgs['NoBrowser'] = $true }
if ($DataDir) { $passArgs['DataDir'] = $DataDir }
& $target @passArgs
exit $LASTEXITCODE
