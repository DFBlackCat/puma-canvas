[CmdletBinding()]
param(
    [string]$CanvasArchive = '',
    [string]$CanvasDir = '',
    [string]$PumaBundle = '',
    [string]$Wheelhouse = '',
    [string]$PythonExe = '',
    [switch]$Online,
    [Parameter(Mandatory)][string]$Destination,
    [string]$CanvasArchiveSha256 = '',
    [string]$SourceManifest = '',
    [string]$SourceManifestSha256 = '',
    [switch]$ReviewOnly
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
if ($PSBoundParameters.ContainsKey('CanvasArchiveSha256') -or $CanvasArchive) {
    if (!$CanvasArchive -or $CanvasArchiveSha256 -notmatch '^[a-fA-F0-9]{64}$') {
        throw 'Pass -CanvasArchive and its separately retained 64-character SHA-256 value.'
    }
}
if ($CanvasArchive) {
    $CanvasArchive = (Resolve-Path -LiteralPath $CanvasArchive).Path
    if ($CanvasArchiveSha256 -and (Get-FileHash -LiteralPath $CanvasArchive -Algorithm SHA256).Hash -ine $CanvasArchiveSha256) {
        throw 'Canvas archive SHA-256 mismatch. Stop and check the source before installing.'
    }
} else {
    $CanvasDir = (Resolve-Path -LiteralPath $CanvasDir).Path
}

$sourceIdentity = $null
if ($SourceManifest -or $SourceManifestSha256) {
    if (!$CanvasArchive -or !$SourceManifest -or $SourceManifestSha256 -notmatch '^[a-fA-F0-9]{64}$') {
        throw 'Review a paired archive, source manifest and separately retained manifest SHA-256.'
    }
    $SourceManifest = (Resolve-Path -LiteralPath $SourceManifest).ProviderPath
    $manifestBytes = [IO.File]::ReadAllBytes($SourceManifest)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $manifestHash = [BitConverter]::ToString($sha.ComputeHash($manifestBytes)).Replace('-','').ToLowerInvariant() }
    finally { $sha.Dispose() }
    if ($manifestHash -ine $SourceManifestSha256) { throw 'Source manifest SHA-256 mismatch.' }
    $sourceIdentity = [Text.Encoding]::UTF8.GetString($manifestBytes) | ConvertFrom-Json
    if ($sourceIdentity.format -cne 'canvas-native-source-manifest-v1' -or
        $sourceIdentity.stage -cne $(if ($sourceIdentity.version -cmatch '-beta\.') { 'public_beta' } elseif ($sourceIdentity.version -cmatch '-rc\.') { 'preliminary_v1_candidate' } else { 'offline_v1' }) -or
        $sourceIdentity.version -cnotmatch '^\d+\.\d+\.\d+(?:-(?:beta|rc)\.\d+)?$' -or
        $sourceIdentity.source_git_commit -cnotmatch '^[a-f0-9]{40}$' -or
        $sourceIdentity.archive_sha256 -ine $CanvasArchiveSha256 -or
        $sourceIdentity.archive_bytes -ne (Get-Item -LiteralPath $CanvasArchive).Length) {
        throw 'The reviewed source manifest does not match this archive and release version.'
    }
}

if (-not $Online) {
    if (-not $PumaBundle -or -not $Wheelhouse) {
        throw 'Offline install requires -PumaBundle and -Wheelhouse (or pass -Online to clone NFI PUMA 7.1.0 and install hash-checked packages from PyPI).'
    }
    $PumaBundle = (Resolve-Path -LiteralPath $PumaBundle).Path
    $Wheelhouse = (Resolve-Path -LiteralPath $Wheelhouse).Path
}

if ($PythonExe) {
    $PythonExe = (Resolve-Path -LiteralPath $PythonExe).ProviderPath
    if (!(Test-Path -LiteralPath $PythonExe -PathType Leaf)) { throw 'Choose an existing CPython 3.12 x64 executable.' }
}
$Destination = [IO.Path]::GetFullPath($Destination)
if (Test-Path -LiteralPath $Destination) { throw "Choose a new installation directory (already exists: $Destination)." }
if ($CanvasArchive -and !$ReviewOnly -and !$sourceIdentity) {
    throw 'Archive installation requires the paired source manifest and its separately retained SHA-256.'
}

# Review must exit before tools, network, environment changes or creating folders.
if ($ReviewOnly) {
    [ordered]@{
        status = 'review_only'
        destination = $Destination
        input_type = if ($CanvasArchive) { 'archive' } else { 'source_directory' }
        canvas_archive_sha256_matched = [bool]($CanvasArchive -and $CanvasArchiveSha256)
        canvas_version = if ($sourceIdentity) { $sourceIdentity.version } else { $null }
        source_git_commit = if ($sourceIdentity) { $sourceIdentity.source_git_commit } else { $null }
        source_manifest_sha256_verified = [bool]$sourceIdentity
        install_mode = if ($Online) { 'online_if_later_installed' } else { 'offline_if_later_installed' }
        expected_puma_version = '7.1.0'
        expected_puma_revision = $ExpectedRevision
        expected_puma_tree = $ExpectedTree
        python_input = if ($PythonExe) { 'explicit_executable_not_run' } else { 'registered_launcher_not_run' }
        qualification = 'not_performed'
        active_profile_changed = $false
    } | ConvertTo-Json
    return
}

if (!(Get-Command git -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Cannot find Git for Windows on PATH.'
}
if ($PythonExe) {
    $pythonCommand = $PythonExe
    $pythonArguments = @()
} else {
    $launcher = Get-Command py -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (!$launcher) { throw 'Install CPython 3.12 x64, or pass -PythonExe for an existing approved interpreter.' }
    $pythonCommand = $launcher.Source
    $pythonArguments = @('-3.12')
}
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

& $pythonCommand @pythonArguments -I -c "import platform,struct,sys; assert platform.system()=='Windows' and platform.machine().upper()=='AMD64' and struct.calcsize('P')==8 and sys.version_info[:2]==(3,12)"
if ($LASTEXITCODE -ne 0) {
    throw 'Cannot start Windows x64 CPython 3.12 with this Python input. Stop or select an existing approved interpreter with -PythonExe.'
}

New-Item -ItemType Directory -Path $Destination | Out-Null
$canvas = Join-Path $Destination 'canvas'
$puma = Join-Path $Destination 'puma'

if ($CanvasArchive) {
    Expand-Archive -LiteralPath $CanvasArchive -DestinationPath $canvas
} else {
    New-Item -ItemType Directory -Path $canvas | Out-Null
    $excludedCopyNames = @(
        '.git', '.github', 'tests', '__pycache__',
        'local-data', 'native-data', 'demo-data', 'research_prototypes',
        '.venv', 'venv', 'node_modules',
        '.pytest_cache', '.mypy_cache', '.ruff_cache',
        'scratch', 'tmp', 'temp', 'convergence'
    )
    Get-ChildItem -LiteralPath $CanvasDir -Force | Where-Object {
        $lowerName = $_.Name.ToLowerInvariant()
        ($lowerName -notin $excludedCopyNames) -and
        ($lowerName -notin @('.ds_store', 'thumbs.db', 'convergence_start_here.html', 'start_here.html')) -and
        ($lowerName -notmatch '(\.pyc|\.pyo|\.tmp|\.temp|\.bak|\.swp|\.orig|\.rej|\.log|\.zip|\.manifest\.json)$')
    } | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $canvas $_.Name) -Recurse -Force
    }
}

$canvasVersion = [IO.File]::ReadAllText((Join-Path $canvas 'VERSION')).Trim()
if ($canvasVersion -cnotmatch '^\d+\.\d+\.\d+(?:-(?:beta|rc)\.\d+)?$' -or
    ($sourceIdentity -and $sourceIdentity.version -cne $canvasVersion)) {
    throw 'The extracted version does not match the versioned source manifest.'
}
$uiScope = 'selected_runtime'
$uiFileCount = 0
if ($sourceIdentity -and $sourceIdentity.PSObject.Properties.Name -contains 'ui_files') {
    $uiPaths = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    $uiList = @($sourceIdentity.ui_files)
    if (!$uiList.Count -or $uiList.Count -gt 2000) { throw 'Invalid source UI manifest length.' }
    foreach ($entry in $uiList) {
        $name = [string]$entry.file
        if ($name -cnotmatch '^ui/[A-Za-z0-9._/-]+$' -or @($name -split '/' | Where-Object { $_ -in @('', '.', '..') }).Count -or
            !$uiPaths.Add($name) -or $entry.sha256 -cnotmatch '^[a-f0-9]{64}$') {
            throw 'Invalid or duplicate source UI manifest path or SHA-256.'
        }
        $file = Get-Item -LiteralPath (Join-Path $canvas $name)
        if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-FileHash -Algorithm SHA256 -LiteralPath $file.FullName).Hash -ine $entry.sha256) {
            throw "The extracted UI file differs from its paired source manifest: $name."
        }
    }
    foreach ($essential in @('ui/canvas.html','ui/canvas.js','ui/canvas.css','ui/concept-shell.css')) {
        if ($essential -cnotin $uiList.file) { throw "Required UI file missing from source manifest: $essential." }
    }
    [IO.File]::WriteAllBytes((Join-Path $Destination 'canvas-source-manifest.json'), $manifestBytes)
    $uiScope = 'source_manifest_ui_all'
    $uiFileCount = $uiList.Count
}
$canvasScope = 'selected_runtime'
$canvasFileCount = 0
if ($sourceIdentity -and $sourceIdentity.PSObject.Properties.Name -contains 'canvas_non_ui_files') {
    if ($uiScope -cne 'source_manifest_ui_all') { throw 'The source file scope requires the full UI inventory.' }
    $sourceList = @($sourceIdentity.canvas_non_ui_files)
    if (!$sourceList.Count -or $sourceList.Count -gt 2000) { throw 'Invalid Canvas source manifest length.' }
    $sourceFiles = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in $sourceList) {
        $name = [string]$entry.file
        if ($name -cnotmatch '^[A-Za-z0-9._/-]+$' -or $name -imatch '^ui/' -or
            @($name -split '/' | Where-Object { $_ -in @('', '.', '..') }).Count -or
            !$sourceFiles.Add($name) -or $entry.sha256 -cnotmatch '^[a-f0-9]{64}$') {
            throw 'Invalid or duplicate Canvas source path or SHA-256.'
        }
        $file = Get-Item -LiteralPath (Join-Path $canvas $name)
        if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-FileHash -Algorithm SHA256 -LiteralPath $file.FullName).Hash -ine $entry.sha256) {
            throw "The extracted Canvas source file differs from its paired manifest: $name."
        }
    }
    foreach ($essential in @('VERSION','server.py','scenario_engine.py','Start-PUMA-Canvas-Demo.ps1',
        'Start-PUMA-Canvas.ps1','puma_canvas/cli.py','puma_canvas/verification/core.py','requirements-canvas-native-win-amd64-py312.lock')) {
        if ($essential -cnotin $sourceList.file) { throw "Required application source missing from the paired manifest: $essential." }
    }
    $canvasFileCount = $sourceList.Count + $uiFileCount
    $canvasScope = 'source_manifest_all_canvas_files'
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
Invoke-Checked { & $pythonCommand @pythonArguments -I -m venv "$venv" }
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
    canvas_version = $canvasVersion
    release_stage = if ($canvasVersion.Contains('-beta.')) { 'public_beta' } elseif ($canvasVersion.Contains('-rc.')) { 'preliminary_v1_candidate' } else { 'offline_v1' }
    source_git_commit = if ($sourceIdentity) { $sourceIdentity.source_git_commit } else { $null }
    source_manifest_sha256 = if ($sourceIdentity) { $manifestHash } else { $null }
    ui_receipt_scope = $uiScope
    ui_receipt_file_count = $uiFileCount
    canvas_source_receipt_scope = $canvasScope
    canvas_source_receipt_file_count = $canvasFileCount
    canvas_expected_sha256 = $CanvasArchiveSha256.ToLowerInvariant()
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
$runtimeFiles = @('canvas/VERSION','canvas/Start-PUMA-Canvas.ps1','canvas/Start-PUMA-Canvas-Demo.ps1',
    'canvas/server.py','canvas/requirements-canvas-native-win-amd64-py312.lock','puma/.venv/Scripts/python.exe')
if ($canvasScope -ceq 'source_manifest_all_canvas_files') {
    $runtimeFiles += 'docs/puma_app_capabilities.json'
    if ('Invoke-PUMA-Canvas-BenchReview.ps1' -cin $sourceList.file) {
        $runtimeFiles += 'canvas/Invoke-PUMA-Canvas-BenchReview.ps1'
    }
}
$demoSource = [IO.File]::ReadAllText((Join-Path $canvas 'Start-PUMA-Canvas-Demo.ps1'))
if ($demoSource -match 'puma_canvas\.cli') {
    $runtimeFiles += @('canvas/puma_canvas/__init__.py','canvas/puma_canvas/cli.py','canvas/puma_canvas/doctor.py','canvas/puma_canvas/pumax.py',
        'canvas/puma_canvas/catalog/__init__.py','canvas/puma_canvas/catalog/introspector.py','canvas/puma_canvas/test_device_registry.py',
        'canvas/puma_canvas/app_artwork.py','canvas/ui/assets/app-icons/registry.json',
        'canvas/puma_canvas/engine/__init__.py','canvas/puma_canvas/engine/models.py','canvas/puma_canvas/engine/phone_roles.py',
        'canvas/puma_canvas/engine/validator.py','canvas/puma_canvas/engine/variable_resolver.py',
        'canvas/puma_canvas/engine/blueprint_compiler.py','canvas/puma_canvas/engine/provenance.py','canvas/puma_canvas/engine/diagnostics.py','canvas/puma_canvas/engine/executor.py','canvas/puma_canvas/engine/scheduler.py','canvas/puma_canvas/engine/compiler.py','canvas/puma_canvas/engine/planning.py','canvas/puma_canvas/engine/run_history.py','canvas/puma_canvas/engine/bindings.py','canvas/puma_canvas/engine/result_recording.py','canvas/puma_canvas/engine/step_execution.py',
        'canvas/puma_canvas/engine/evolution.py','canvas/puma_canvas/engine/portable.py',
        'canvas/puma_canvas/engine/variable_context.py','canvas/puma_canvas/engine/file_input_contract.py',
        'canvas/puma_canvas/engine/device_file_chain.py',
        'canvas/puma_canvas/engine/parallel_timing.py',
        'canvas/puma_canvas/engine/recovery.py',
        'canvas/puma_canvas/engine/recovery_view.py',
        'canvas/puma_canvas/engine/test_markers.py',
        'canvas/puma_canvas/ledger/__init__.py',
        'canvas/puma_canvas/ledger/kdl_bridge.py',
        'canvas/puma_canvas/normal_admission.py',
        'canvas/puma_canvas/normal_bench.py',
        'canvas/puma_canvas/normal_cleanup_operator.py',
        'canvas/puma_canvas/normal_launch_inputs.py',
        'canvas/puma_canvas/normal_lifecycle.py',
        'canvas/puma_canvas/normal_observation.py',
        'canvas/puma_canvas/normal_owned_dispatch.py',
        'canvas/puma_canvas/normal_readiness.py',
        'canvas/puma_canvas/normal_reuse.py',
        'canvas/puma_canvas/normal_saved_plan.py',
        'canvas/puma_canvas/normal_session_cleanup.py',
        'canvas/puma_canvas/normal_setup.py',
        'canvas/puma_canvas/normal_trust.py',
        'canvas/puma_canvas/pumax_run.py',
        'canvas/puma_canvas/regression/__init__.py',
        'canvas/puma_canvas/regression/diff.py',
        'canvas/puma_canvas/verification/__init__.py',
        'canvas/puma_canvas/verification/adapters/__init__.py',
        'canvas/puma_canvas/verification/adapters/csv_generic.py',
        'canvas/puma_canvas/verification/adapters/json_generic.py',
        'canvas/puma_canvas/verification/core.py',
        'canvas/puma_canvas/verification/models.py',
        'canvas/puma_canvas/verification/report.py',
        'canvas/puma_canvas/engine/review_projection.py',
        'canvas/puma_canvas/engine/scenario_store.py',
        'canvas/puma_canvas/engine/blueprint_readiness.py',
        'canvas/puma_canvas/engine/manual_checkpoint.py','canvas/ui/modules/manual-activity.js',
        'canvas/pumax_selected.py','canvas/ui/modules/package-inspector.js','canvas/ui/modules/readiness-panel.js',
        'canvas/ui/modules/blueprint-glyph.js','canvas/ui/modules/prepared-file-chain.js',
        'canvas/puma_canvas/prepared_file_chain.py','canvas/puma_canvas/engine/continuation.py',
        'canvas/ui/modules/run-review.js',
        'canvas/ui/modules/settings-dock.js',
        'canvas/ui/modules/text.js','canvas/ui/modules/phone-roles.js','canvas/ui/modules/trace-inspector.js','canvas/ui/modules/recording-clock.js',
        'canvas/ui/modules/recorder-panel.js','canvas/ui/modules/graph-renderer.js',
        'canvas/ui/modules/blueprint-library.js','canvas/ui/modules/node-editor.js',
        'canvas/ui/modules/board-interactions.js','canvas/ui/modules/execution-diagnostics.js',
        'canvas/ui/modules/run-inspector.js','canvas/ui/modules/run-history.js',
        'canvas/ui/modules/action-catalogue.js','canvas/ui/modules/device-workspace.js',
        'canvas/ui/modules/device-workspace-actions.js',
        'canvas/ui/modules/inventory-interactions.js','canvas/ui/modules/node-editor-interactions.js',
        'canvas/ui/modules/toolbar-interactions.js','canvas/ui/modules/dialog-interactions.js','canvas/ui/modules/run-controls.js',
        'canvas/ui/modules/recorder-controls.js',
        'canvas/ui/modules/node-draft-and-variables.js','canvas/ui/modules/workbench-settings.js','canvas/ui/modules/run-overlay.js',
        'canvas/ui/modules/plan-authoring.js','canvas/ui/modules/run-status.js','canvas/ui/modules/verify-workspace.js',
        'canvas/puma_canvas/timezones.py','canvas/puma_canvas/iana_tz_data.json',
        'canvas/puma_canvas/device_provider.py',
        'canvas/puma_canvas/farm_provider.py',
        'canvas/puma_canvas/farm_service.py',
        'canvas/puma_canvas/farm_routes.py',
        'canvas/puma_canvas/avd_manager.py',
        'canvas/puma_canvas/virtual_regression_lab.py',
        'canvas/puma_canvas/expected_outcomes.py',
        'canvas/puma_canvas/persistent_appium.py',
        'canvas/puma_canvas/controlled_browser_harness.py',
        'canvas/puma_canvas/synthetic_core/__init__.py',
        'canvas/puma_canvas/synthetic_core/__main__.py',
        'canvas/puma_canvas/synthetic_core/spec.py',
        'canvas/puma_canvas/synthetic_core/generator.py',
        'canvas/puma_canvas/synthetic_core/media.py',
        'canvas/puma_canvas/synthetic_core/importers.py',
        'canvas/puma_canvas/synthetic_core/cli.py',
        'canvas/puma_canvas/synthetic_studio.py','canvas/puma_canvas/synthetic_provisioner.py',
        'canvas/puma_canvas/compatibility/__init__.py','canvas/puma_canvas/compatibility/adapters.py',
        'canvas/puma_canvas/compatibility/diagnostics.py','canvas/puma_canvas/compatibility/matrix.py',
        'canvas/ui/modules/synthetic-drawer.js',
        'canvas/docs/upstream_contributions/UPSTREAM_CONTRIBUTION_CANDIDATES.md',
        'canvas/docs/upstream_contributions/nfi_puma_android15_settings_search_bar.patch',
        'canvas/docs/research_notes/android_brightness_gamma_mapping.md',
        'canvas/journal_store.py','canvas/journal_query.py','canvas/ui/modules/journal-workspace.js',
        'canvas/ui/modules/journal-where.js','canvas/ui/modules/journal-evidence.js',
        'canvas/ui/journal/journal-ui-contract.json','canvas/ui/journal/tokens.css',
        'canvas/ui/journal/shell.js','canvas/ui/journal/toolbar.js',
        'canvas/ui/journal/grid.js','canvas/ui/journal/row.js','canvas/ui/journal/batch-bar.js',
        'canvas/ui/journal/session-tree.js','canvas/ui/journal/session-bind.js',
        'canvas/ui/journal/hover-peek.js','canvas/ui/journal/lightbox.js',
        'canvas/ui/journal/inspector.js','canvas/ui/journal/shortcuts.js','canvas/ui/journal/quick-record.js',
        'canvas/ui/modules/app-colors.js','canvas/ui/modules/plan-sequence.js','canvas/ui/help.html',
        'canvas/ui/design-tokens.css','canvas/ui/modules/home-launchpad.js',(@('canvas','ui','home','home.css') -join '/'),
        'canvas/ui/modules/farm-workspace.js','canvas/ui/farm/farm.css',
        'canvas/puma_canvas/library_service.py','canvas/ui/modules/library-workspace.js','canvas/ui/library/library.css',
        'canvas/puma_canvas/ecosystem/__init__.py','canvas/puma_canvas/ecosystem/app_catalogue.py',
        'canvas/puma_canvas/ecosystem/blueprint_library.py','canvas/puma_canvas/ecosystem/candidate_integrations.py',
        'canvas/puma_canvas/interop/__init__.py','canvas/puma_canvas/interop/quest_v3.py',
        'canvas/puma_canvas/engine/authoring_advanced.py','canvas/puma_canvas/engine/diagnostics_bundle.py',
        'canvas/puma_canvas/platform_boundaries.py','canvas/puma_canvas/scientific_integrity.py',
        'canvas/puma_canvas/runtime_manager.py','canvas/puma_canvas/doctor_remediation.py',
        'canvas/puma_canvas/remote_node.py','canvas/puma_canvas/remote_client.py',
        'canvas/puma_canvas/ios_smoke.py','canvas/puma_canvas/capability_model.py',
        'canvas/puma_canvas/macos_diag.py','canvas/puma_canvas/local_test_page.py',
        'canvas/puma_canvas/ios_discovery.py','canvas/puma_canvas/ios_readiness.py',
        'canvas/puma_canvas/version_policy.py',
        'canvas/puma_canvas/observer_store.py','canvas/puma_canvas/observer_collector.py','canvas/ui/modules/observer-panel.js',
        'canvas/puma_canvas/engine/intervention.py','canvas/puma_canvas/engine/persistent_session_worker.py',
        'canvas/puma_canvas/parity/__init__.py','canvas/puma_canvas/parity/audit.py','canvas/puma_canvas/parity/presets.py',
        'canvas/ui/modules/intervention-panel.js','canvas/ui/intervention.css',
        'canvas/ui/assets/devices/android-phone.svg','canvas/ui/assets/devices/ios-phone.svg','canvas/ui/assets/devices/virtual-phone.svg')
}
$evidence.runtime_files = @($runtimeFiles | ForEach-Object {
    [ordered]@{ file = $_; sha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Destination $_)).Hash.ToLowerInvariant() }
})
# Publish the completion receipt only when the installer has no remaining work.
$tempReceipt = Join-Path $Destination 'install-evidence.json.pending'
[IO.File]::WriteAllText($tempReceipt, (($evidence | ConvertTo-Json -Depth 5) + [Environment]::NewLine), [Text.UTF8Encoding]::new($false))
Move-Item -LiteralPath $tempReceipt -Destination (Join-Path $Destination 'install-evidence.json')

$normalLauncher = Join-Path $canvas 'Start-PUMA-Canvas.ps1'
$demoLauncher = Join-Path $canvas 'Start-PUMA-Canvas-Demo.ps1'
Write-Output "Canvas $canvasVersion ($($evidence.release_stage)) · source: $($evidence.source_git_commit)"
if ($evidence.release_stage -in @('public_beta', 'preliminary_v1_candidate')) { Write-Output "Normal launcher: $normalLauncher" }
Write-Output "Demo launcher:   $demoLauncher"
