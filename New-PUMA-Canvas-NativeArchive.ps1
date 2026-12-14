[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Commit,
    [Parameter(Mandatory)][string]$OutputArchive
)
$ErrorActionPreference = 'Stop'
$OutputArchive = [IO.Path]::GetFullPath($OutputArchive)
if (Test-Path -LiteralPath $OutputArchive) { throw 'Choose a new archive filename.' }
$OutParent = Split-Path -Parent $OutputArchive
if ($OutParent -and !(Test-Path -LiteralPath $OutParent)) {
    New-Item -ItemType Directory -Force -Path $OutParent | Out-Null
}

# 1. Runtime Python modules (exclude all tests and internal harness/regression runners)
$paths = @(git -C $PSScriptRoot ls-tree --name-only $Commit | Where-Object {
    $_ -match '^[a-z][a-z0-9_]*\.py$' -and $_ -notmatch '^(test_|measure_canvas_browser|run_r02_offline_tests|regression_profiles|verify_native_recipient)'
})
if ($LASTEXITCODE -ne 0 -or $paths.Count -eq 0) { throw 'Cannot enumerate Canvas runtime files at the requested commit.' }

# 2. Required root configuration, lockfile, launchers, docs & legal notices
$allowCandidates = @(
    'excel.mjs',
    'integration.schema.json',
    'requirements-canvas-native.in',
    'requirements-canvas.txt',
    'requirements-canvas-native-win-amd64-py312.lock',
    'Install-PUMA-Canvas-Native.ps1',
    'Start-PUMA-Canvas.ps1',
    'Start-PUMA-Canvas-Demo.ps1',
    'Start-PUMA-Canvas-Native.ps1',
    'README.md',
    'GETTING_STARTED.md',
    'USER_GUIDE.md',
    'KNOWN_LIMITATIONS.md',
    'TROUBLESHOOTING.md',
    'CONTRIBUTING.md',
    'SECURITY.md',
    'CHANGELOG.md',
    'THIRD_PARTY_NOTICES.md',
    'LICENSE',
    'docs/CANVAS_NATIVE_INSTALL.md'
)
foreach ($cand in $allowCandidates) {
    $null = git -C $PSScriptRoot cat-file -e "${Commit}:${cand}" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $paths += $cand
    } elseif ($cand -in @('excel.mjs', 'integration.schema.json', 'requirements-canvas-native-win-amd64-py312.lock', 'Install-PUMA-Canvas-Native.ps1', 'Start-PUMA-Canvas.ps1', 'Start-PUMA-Canvas-Demo.ps1', 'README.md', 'LICENSE', 'THIRD_PARTY_NOTICES.md')) {
        throw "Required recipient file missing at commit ${Commit}: $cand"
    }
}

# 3. Cleared distribution screenshots (if committed under docs/media)
$mediaPaths = @(git -C $PSScriptRoot ls-tree -r --name-only $Commit -- docs/media 2>$null | Where-Object {
    $_ -match '\.(png|gif)$'
})
if ($mediaPaths.Count -gt 0) {
    $paths += $mediaPaths
}

# 4. UI assets (including retained application-specific icons, NOTICE.md, and full registry.json)
# Note: Third-party application/platform icons under ui/assets/app-icons/ are explicitly excluded from
# the PUMA Canvas EUPL-1.2 licensing grant; see THIRD_PARTY_NOTICES.md and ui/assets/app-icons/NOTICE.md.
$paths += @(git -C $PSScriptRoot ls-tree -r --name-only $Commit -- ui)
if ($LASTEXITCODE -ne 0) { throw 'Cannot enumerate Canvas interface files.' }

# 5. Verify original Settings gear digest integrity in the retained icon catalogue
$iconPath = 'ui/assets/app-icons'
$catalogue = (git -C $PSScriptRoot show "${Commit}:$iconPath/registry.json" | Out-String) | ConvertFrom-Json
$originalGear = $catalogue.packages.PSObject.Properties['com.android.settings'].Value
if ($LASTEXITCODE -ne 0 -or $originalGear.file -ne 'android_settings.png' -or
    $originalGear.sha256_128 -ne '962556b28ad841768be3a61809fa17d1b29da360077d5d114d963a7f66b20897') {
    throw 'The original artwork no longer matches the recorded provenance.'
}

& git -C $PSScriptRoot archive --format=zip -o "$OutputArchive" $Commit -- @paths
if ($LASTEXITCODE -ne 0) { throw 'Failed to archive the native Canvas runtime.' }

Get-FileHash -LiteralPath $OutputArchive
