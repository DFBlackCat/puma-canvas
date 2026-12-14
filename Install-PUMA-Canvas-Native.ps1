[CmdletBinding()]
param(
    [string]$CanvasArchive = '',
    [string]$CanvasDir = '',
    [string]$PumaBundle = '',
    [string]$Wheelhouse = '',
    [switch]$Online,
    [Parameter(Mandatory)][string]$Destination
)
$ErrorActionPreference = 'Stop'
function Invoke-Checked {
    param([scriptblock]$Command)
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "Installer command failed with exit code $LASTEXITCODE." }
}

$ExpectedRevision = '2692ddc896c624d12ea8f8c877948992375cb877'
$ExpectedTree = '8336f526e5e216a666745e0f697bad457e2009ef'
$OfficialPumaRepo = 'https://github.com/NetherlandsForensicInstitute/puma.git'

if (-not $CanvasArchive -and -not $CanvasDir) {
    $CanvasDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
if ($CanvasArchive -and $CanvasDir) {
    throw 'Specify either -CanvasArchive or -CanvasDir, not both.'
}
if ($CanvasArchive) {
    $CanvasArchive = (Resolve-Path -LiteralPath $CanvasArchive).Path
} else {
    $CanvasDir = (Resolve-Path -LiteralPath $CanvasDir).Path
}

if (-not $Online) {
    if (-not $PumaBundle -or -not $Wheelhouse) {
        throw 'Offline install requires -PumaBundle and -Wheelhouse (or pass -Online to clone NFI PUMA 7.1.0 and install hash-checked packages from PyPI).'
    }
    $PumaBundle = (Resolve-Path -LiteralPath $PumaBundle).Path
    $Wheelhouse = (Resolve-Path -LiteralPath $Wheelhouse).Path
}

$Destination = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $Destination) { throw "Choose a new installation directory (already exists: $Destination)." }

Get-ChildItem Env: | Where-Object Name -Match '^(GIT_|PIP_|PYTHON|PUMA_)' |
    ForEach-Object { Remove-Item -LiteralPath "Env:$($_.Name)" }
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_CONFIG_GLOBAL = 'NUL'
$env:GIT_TERMINAL_PROMPT = '0'
$env:PYTHONNOUSERSITE = '1'
if ($Online) {
    $env:GIT_ALLOW_PROTOCOL = 'https'
} else {
    $env:GIT_ALLOW_PROTOCOL = 'file'
}

Invoke-Checked { py -3.12 -c "import platform,struct,sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)" }

New-Item -ItemType Directory -Path $Destination | Out-Null
$canvas = Join-Path $Destination 'canvas'
$puma = Join-Path $Destination 'puma'

if ($CanvasArchive) {
    Expand-Archive -LiteralPath $CanvasArchive -DestinationPath $canvas
} else {
    New-Item -ItemType Directory -Path $canvas | Out-Null
    Get-ChildItem -LiteralPath $CanvasDir -Force | Where-Object {
        $_.Name -notin @('.git', '.github', '__pycache__', 'local-data', 'native-data', 'demo-data')
    } | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $canvas $_.Name) -Recurse -Force
    }
}

$cloneSource = if ($Online) { $OfficialPumaRepo } else { $PumaBundle }
Invoke-Checked { git -c advice.detachedHead=false clone --quiet --no-hardlinks --single-branch --branch 7.1.0 "$cloneSource" "$puma" }

$revision = (& git -C "$puma" rev-parse 'HEAD^{commit}').Trim()
$tree = (& git -C "$puma" rev-parse 'HEAD^{tree}').Trim()
if ($revision -ne $ExpectedRevision -or $tree -ne $ExpectedTree) {
    throw "The supplied PUMA source ($revision / $tree) does not match the verified NFI PUMA 7.1.0 release pin ($ExpectedRevision / $ExpectedTree)."
}
if (Test-Path -LiteralPath (Join-Path $puma '.git/objects/info/alternates')) {
    throw 'The PUMA clone must be self-contained.'
}

$venv = Join-Path $puma '.venv'
Invoke-Checked { py -3.12 -m venv "$venv" }
$python = Join-Path $venv 'Scripts\python.exe'
$lock = Join-Path $canvas 'requirements-canvas-native-win-amd64-py312.lock'

if ($Online) {
    Invoke-Checked { & "$python" -m pip --isolated install --disable-pip-version-check --only-binary ':all:' --require-hashes -r "$lock" }
} else {
    Invoke-Checked { & "$python" -m pip --isolated install --disable-pip-version-check --no-index --find-links "$Wheelhouse" --only-binary ':all:' --require-hashes -r "$lock" }
}
Invoke-Checked { & "$python" -m pip --isolated check }
Invoke-Checked { & "$python" (Join-Path $canvas 'native_catalogue.py') "$Destination" }

$inputPaths = @($lock)
if ($CanvasArchive) { $inputPaths += $CanvasArchive }
if ($PumaBundle) { $inputPaths += $PumaBundle }
$evidence = [ordered]@{
    canvas_version = '0.1.0-alpha.1'
    install_mode = if ($Online) { 'online' } else { 'offline' }
    puma_version = '7.1.0'
    puma_revision = $revision
    puma_tree = $tree
    python = ((& "$python" --version) -join ' ').Trim()
    installed_distributions = @((& "$python" -m pip --isolated list --disable-pip-version-check --format=json | ConvertFrom-Json))
    inputs = @(Get-FileHash -LiteralPath $inputPaths | ForEach-Object {
        [ordered]@{ file = (Split-Path $_.Path -Leaf); sha256 = $_.Hash.ToLowerInvariant() }
    })
}
[IO.File]::WriteAllText((Join-Path $Destination 'install-evidence.json'), (($evidence | ConvertTo-Json -Depth 5) + [Environment]::NewLine), [Text.UTF8Encoding]::new($false))

$normalLauncher = Join-Path $canvas 'Start-PUMA-Canvas.ps1'
$demoLauncher = Join-Path $canvas 'Start-PUMA-Canvas-Demo.ps1'
Write-Output "Normal launcher: $normalLauncher"
Write-Output "Demo launcher:   $demoLauncher"
