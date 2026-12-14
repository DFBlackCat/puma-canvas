[CmdletBinding()]
param(
    [int]$Port = 0,
    [switch]$NoBrowser,
    [switch]$Live,
    [ValidateSet('Demo', 'Normal')][string]$Mode = 'Demo',
    [string]$DataDir = ''
)
$ErrorActionPreference = 'Stop'
$canvasDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$useLive = $Live.IsPresent -or ($Mode -eq 'Normal')
$resolvedPort = if ($Port -gt 0) { $Port } elseif ($useLive) { 8642 } else { 8643 }
$target = if ($useLive) {
    Join-Path $canvasDir 'Start-PUMA-Canvas.ps1'
} else {
    Write-Host 'Note: Start-PUMA-Canvas-Native.ps1 without -Live starts Demonstration mode (--preview). Run Start-PUMA-Canvas.ps1 or pass -Live for Normal Practitioner Mode.' -ForegroundColor Yellow
    Join-Path $canvasDir 'Start-PUMA-Canvas-Demo.ps1'
}
$passArgs = @{ Port = $resolvedPort }
if ($NoBrowser) { $passArgs['NoBrowser'] = $true }
if ($DataDir) { $passArgs['DataDir'] = $DataDir }
& $target @passArgs
exit $LASTEXITCODE
