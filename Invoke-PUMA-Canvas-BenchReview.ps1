# Explicit operator tools for an existing isolated Windows Normal installation.
# No argument opens help only. No default tool probes or starts anything.
[CmdletBinding()]
param(
    [ValidateSet('Help','InspectRuntime','StageReviewedInputs','ObservePhone','ComposeObservation','CompareReadbacks','ReviewCleanup')]
    [string]$Tool = 'Help',
    [Parameter(ValueFromRemainingArguments=$true)]
    [string[]]$ToolArguments = @()
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'puma\.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'The pinned Python is not present. Run the verified Canvas native installer in this isolated installation first.'
}
$commands = @{
    InspectRuntime = 'inspect-normal-runtime'
    StageReviewedInputs = 'stage-normal-launch-inputs'
    ObservePhone = 'observe-normal-phone'
    ComposeObservation = 'compose-normal-observation'
    CompareReadbacks = 'compare-normal-readbacks'
    ReviewCleanup = 'review-normal-cleanup'
}
Push-Location -LiteralPath $PSScriptRoot
try {
    if ($Tool -eq 'Help') {
        & $python -m puma_canvas.cli --help
    } elseif (!$ToolArguments.Count) {
        & $python -m puma_canvas.cli $commands[$Tool] --help
    } else {
        & $python -m puma_canvas.cli $commands[$Tool] @ToolArguments
    }
    $code = $LASTEXITCODE
} finally { Pop-Location }
exit $code
