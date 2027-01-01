[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Installation,
    [string]$ExpectedReceiptSha256 = '',
    [ValidateSet('Demo','Normal')][string]$Mode = 'Demo'
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Installation).ProviderPath
function Read-LocalFile {
    param([string]$Relative)
    $path = $root
    foreach ($part in ($Relative -split '/')) {
        $path = Join-Path $path $part
        $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if (!$item) { throw "Incomplete installation: missing $Relative." }
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Installation file is linked or redirected: $Relative."
        }
    }
    if ($item.PSIsContainer) { throw "Expected an installed file: $Relative." }
    return $item.FullName
}
if ((Get-Item -LiteralPath $root -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'Choose a non-linked installation directory.'
}
$receiptPath = Read-LocalFile 'install-evidence.json'
$receiptBytes = [IO.File]::ReadAllBytes($receiptPath)
$sha = [Security.Cryptography.SHA256]::Create()
try { $receiptDigest = [BitConverter]::ToString($sha.ComputeHash($receiptBytes)).Replace('-','').ToLowerInvariant() }
finally { $sha.Dispose() }
if ($ExpectedReceiptSha256) {
    if ($ExpectedReceiptSha256 -notmatch '^[a-fA-F0-9]{64}$' -or $receiptDigest -ine $ExpectedReceiptSha256) {
        throw 'The selected installation receipt no longer matches the reviewed receipt. Stop and review again.'
    }
}
$evidence = [Text.Encoding]::UTF8.GetString($receiptBytes).TrimStart([char]0xFEFF) | ConvertFrom-Json
if (!$evidence.canvas_version -or $evidence.puma_version -cne '7.1.0' -or
    $evidence.puma_revision -cne '2692ddc896c624d12ea8f8c877948992375cb877' -or
    $evidence.puma_tree -cne '8336f526e5e216a666745e0f697bad457e2009ef') {
    throw 'The receipt does not identify the supported pinned PUMA installation.'
}
$launcher = if ($Mode -eq 'Demo') { 'canvas/Start-PUMA-Canvas-Demo.ps1' } else { 'canvas/Start-PUMA-Canvas.ps1' }
$runtime = @($launcher, 'canvas/server.py','canvas/requirements-canvas-native-win-amd64-py312.lock','puma/.venv/Scripts/python.exe')
if ([IO.File]::ReadAllText((Read-LocalFile $launcher)) -match 'puma_canvas\.cli') {
    if (!($evidence.PSObject.Properties.Name -contains 'runtime_files')) { throw 'CLI launcher requires a versioned runtime file receipt.' }
    $runtime += @('canvas/puma_canvas/__init__.py','canvas/puma_canvas/cli.py','canvas/puma_canvas/doctor.py','canvas/puma_canvas/pumax.py',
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
if ($evidence.canvas_source_receipt_scope -ceq 'source_manifest_all_canvas_files') {
    $runtime += 'docs/puma_app_capabilities.json'
}
foreach ($entry in $runtime) { $null = Read-LocalFile $entry }
$lockHash = (Get-FileHash -Algorithm SHA256 -LiteralPath (Read-LocalFile $runtime[2])).Hash
$recordedLock = @($evidence.inputs | Where-Object file -CEQ 'requirements-canvas-native-win-amd64-py312.lock')
if ($recordedLock.Count -ne 1 -or $lockHash -ine $recordedLock[0].sha256) {
    throw 'The installed dependency lock differs from its receipt. Keep the existing profile untouched.'
}

$coverage = 'legacy_receipt_lock_checked'
if ($evidence.PSObject.Properties.Name -contains 'runtime_files') {
    foreach ($entry in $runtime) {
        $saved = @($evidence.runtime_files | Where-Object file -CEQ $entry)
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath (Read-LocalFile $entry)).Hash
        if ($saved.Count -ne 1 -or $actual -ine $saved[0].sha256) {
            throw "An installed file differs from its receipt: $entry."
        }
    }
    $coverage = 'selected_launcher_server_lock_runtime_bytes'
}
$source = $null
$verifiedStage = $null
$versionFile = Join-Path $root 'canvas/VERSION'
if ((Test-Path -LiteralPath $versionFile) -or $evidence.canvas_version -cmatch '^\d+\.\d+\.\d+(?:-(?:beta|rc)\.\d+)?$') {
    $v = Read-LocalFile 'canvas/VERSION'
    $installedVersion = [IO.File]::ReadAllText($v).Trim()
    $saved = @($evidence.runtime_files | Where-Object file -CEQ 'canvas/VERSION')
    if ($saved.Count -ne 1 -or
        (Get-FileHash -Algorithm SHA256 -LiteralPath $v).Hash -ine $saved[0].sha256 -or
        $installedVersion -cnotmatch '^\d+\.\d+\.\d+(?:-(?:beta|rc)\.\d+)?$' -or
        $installedVersion -cne $evidence.canvas_version) {
        throw 'The installed version differs from its receipt.'
    }
    $verifiedStage = if ($installedVersion.Contains('-beta.')) { 'public_beta' } elseif ($installedVersion.Contains('-rc.')) { 'preliminary_v1_candidate' } else { 'offline_v1' }
    if ($evidence.release_stage -cne $verifiedStage) { throw 'The installation receipt release stage differs from the installed version.' }
    if ($evidence.source_git_commit -or $evidence.source_manifest_sha256) {
        if ($evidence.source_git_commit -cnotmatch '^[a-f0-9]{40}$' -or
            $evidence.source_manifest_sha256 -cnotmatch '^[a-f0-9]{64}$') {
            throw 'The source identity in the installation receipt is incomplete.'
        }
        $source = [string]$evidence.source_git_commit
    }
}
$uiFileCount = 0
if ($evidence.ui_receipt_scope -and $evidence.ui_receipt_scope -cnotin @('selected_runtime','source_manifest_ui_all')) {
    throw 'Unrecognised installation UI receipt scope.'
}
if ($evidence.ui_receipt_scope -ceq 'source_manifest_ui_all') {
    $installedManifest = Read-LocalFile 'canvas-source-manifest.json'
    if (!$source -or (Get-FileHash -Algorithm SHA256 -LiteralPath $installedManifest).Hash -ine $evidence.source_manifest_sha256) {
        throw 'The installed source manifest differs from the installation receipt.'
    }
    $manifest = [IO.File]::ReadAllText($installedManifest) | ConvertFrom-Json
    if ($manifest.format -cne 'canvas-native-source-manifest-v1' -or $manifest.version -cne $installedVersion -or
        $manifest.stage -cne $verifiedStage -or $manifest.source_git_commit -cne $source -or
        $manifest.archive_sha256 -cnotmatch '^[a-f0-9]{64}$' -or
        $manifest.archive_sha256 -ine $evidence.canvas_expected_sha256) {
        throw 'The installed source manifest names a different version or archive.'
    }
    $uiFiles = @($manifest.ui_files)
    if (!$uiFiles.Count -or $uiFiles.Count -gt 2000 -or $uiFiles.Count -ne $evidence.ui_receipt_file_count) {
        throw 'The installed UI inventory is incomplete or out of bounds.'
    }
    $uiPaths = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in $uiFiles) {
        $name = [string]$entry.file
        if ($name -cnotmatch '^ui/[A-Za-z0-9._/-]+$' -or @($name -split '/' | Where-Object { $_ -in @('', '.', '..') }).Count -or
            !$uiPaths.Add($name) -or $entry.sha256 -cnotmatch '^[a-f0-9]{64}$') {
            throw 'Invalid or duplicate installed source UI path or SHA-256.'
        }
        $file = Read-LocalFile ("canvas/" + $name)
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ine $entry.sha256) {
            throw "An installed UI file differs from its source manifest: $name."
        }
    }
    foreach ($essential in @('ui/canvas.html','ui/canvas.js','ui/canvas.css','ui/concept-shell.css')) {
        if ($essential -cnotin $uiFiles.file) { throw "Required UI file missing from installed source manifest: $essential." }
    }
    $uiFileCount = $uiFiles.Count
    $coverage = 'selected_runtime_and_all_manifest_ui_bytes'
}
$canvasFileCount = 0
if ($evidence.canvas_source_receipt_scope -and $evidence.canvas_source_receipt_scope -cnotin @('selected_runtime','source_manifest_all_canvas_files')) {
    throw 'Unrecognised Canvas source receipt scope.'
}
if ($evidence.canvas_source_receipt_scope -ceq 'source_manifest_all_canvas_files') {
    if ($coverage -cne 'selected_runtime_and_all_manifest_ui_bytes') {throw 'Full source review requires the anchored UI manifest.'}
    $sourceList = @($manifest.canvas_non_ui_files)
    if (!$sourceList.Count -or $sourceList.Count -gt 2000 -or
        ($sourceList.Count + $uiFileCount) -ne $evidence.canvas_source_receipt_file_count) {
        throw 'The installed Canvas source inventory is incomplete or out of bounds.'
    }
    $sourceFiles = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    foreach ($entry in $sourceList) {
        $name = [string]$entry.file
        if ($name -cnotmatch '^[A-Za-z0-9._/-]+$' -or $name -imatch '^ui/' -or
            @($name -split '/' | Where-Object { $_ -in @('', '.', '..') }).Count -or
            !$sourceFiles.Add($name) -or $entry.sha256 -cnotmatch '^[a-f0-9]{64}$') {
            throw 'Invalid or duplicate installed Canvas source path or SHA-256.'
        }
        $file = Read-LocalFile ("canvas/" + $name)
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ine $entry.sha256) {
            throw "Installed Canvas source file differs from its manifest: $name."
        }
    }
    foreach ($essential in @('VERSION','server.py','scenario_engine.py','Start-PUMA-Canvas-Demo.ps1',
        'Start-PUMA-Canvas.ps1','puma_canvas/cli.py','puma_canvas/verification/core.py','requirements-canvas-native-win-amd64-py312.lock')) {
        if ($essential -cnotin $sourceList.file) { throw "Required application source missing from installed manifest: $essential." }
    }
    $canvasFileCount = $sourceList.Count + $uiFileCount
    $coverage = 'selected_runtime_and_all_manifest_canvas_bytes'
}
if ($verifiedStage -eq 'offline_v1' -and $Mode -ne 'Demo') { throw 'This Canvas release is offline only. Select Demo.' }
$target = Read-LocalFile $launcher
$data = Join-Path $root $(if ($Mode -eq 'Demo') { 'demo-data' } else { 'native-data' })
$profile = Get-Item -LiteralPath $data -Force -ErrorAction SilentlyContinue
if ($profile -and (!$profile.PSIsContainer -or ($profile.Attributes -band [IO.FileAttributes]::ReparsePoint))) {
    throw 'The selected mode data directory is not a local directory. Do not launch until this is resolved.'
}
$quote = $target.Replace("'","''")
[ordered]@{
    status = if ($ExpectedReceiptSha256) { 'reviewed_receipt_rechecked' } else { 'review_only' }
    qualification = 'not_performed'
    installation = $root
    recorded_version = [string]$evidence.canvas_version
    release_stage = $verifiedStage
    source_git_commit = $source
    receipt_sha256 = $receiptDigest
    coverage = $coverage
    checked_ui_file_count = $uiFileCount
    checked_canvas_source_file_count = $canvasFileCount
    planned_mode = $Mode
    planned_data_directory = $data
    data_changed = $false
    started = $false
    launch_command = if ($ExpectedReceiptSha256) { "& '$quote' -Port 0" } else { $null }
} | ConvertTo-Json
