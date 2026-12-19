[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$InstallDir,
    [Parameter(Mandatory)][string]$OutputDir,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{40}$')][string]$SourceCommit,
    [string]$ChromePath = 'C:\Program Files\Google\Chrome\Application\chrome.exe',
    [ValidateSet('headless', 'offscreen')][string]$ChromeMode = 'headless',
    [string]$Targets = 'all'
)

$ErrorActionPreference = 'Stop'

# Windows PowerShell 5.1 safe launcher for unified zero-mock-API Candidate Windows Normal QA.
$resolvedInstall = [IO.Path]::GetFullPath($InstallDir)
$resolvedOutput = [IO.Path]::GetFullPath($OutputDir)
$ps5 = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$harnessPy = Join-Path $PSScriptRoot 'windows_normal_candidate_qa.py'
$launcher = Join-Path $resolvedInstall 'canvas\Start-PUMA-Canvas.ps1'
$versionFile = Join-Path $resolvedInstall 'canvas\VERSION'
$installEvidence = Join-Path $resolvedInstall 'install-evidence.json'
$manifestFile = Join-Path $resolvedInstall 'canvas-source-manifest.json'
$venvPython = Join-Path $resolvedInstall 'puma\.venv\Scripts\python.exe'

if (!(Test-Path -LiteralPath $harnessPy -PathType Leaf)) {
    throw "Missing Python QA harness: $harnessPy"
}
if (!(Test-Path -LiteralPath $ChromePath -PathType Leaf)) {
    throw "Chrome executable not found: $ChromePath"
}
if (Test-Path -LiteralPath $resolvedOutput) {
    throw "OutputDir must be a fresh directory that does not already exist: $resolvedOutput"
}
New-Item -ItemType Directory -Path $resolvedOutput | Out-Null

function Get-LowerSha256([string]$Path) {
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Get-ProfileSnapshot([string]$InstallRoot) {
    $candidates = @(
        (Join-Path $InstallRoot 'native-data'),
        (Join-Path $env:LOCALAPPDATA 'PUMA'),
        (Join-Path $env:LOCALAPPDATA 'PUMA Canvas'),
        (Join-Path $env:USERPROFILE '.puma-canvas')
    )
    $rows = @()
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c) {
            $item = Get-Item -LiteralPath $c
            $sqlitePath = Join-Path $c 'workbench.sqlite3'
            $sqliteHash = ''
            $sqliteLen = 0
            if (Test-Path -LiteralPath $sqlitePath -PathType Leaf) {
                $sf = Get-Item -LiteralPath $sqlitePath
                $sqliteLen = [int64]$sf.Length
                $sqliteHash = Get-LowerSha256 $sqlitePath
            }
            $rows += [ordered]@{
                path = $c
                exists = $true
                last_write_utc = $item.LastWriteTimeUtc.ToString('o')
                sqlite_length = $sqliteLen
                sqlite_sha256 = $sqliteHash
            }
        } else {
            $rows += [ordered]@{
                path = $c
                exists = $false
                last_write_utc = ''
                sqlite_length = 0
                sqlite_sha256 = ''
            }
        }
    }
    return $rows
}

function Get-TempIsolatedEnv([string]$Root) {
    $localApp = Join-Path $Root 'LocalAppData'
    $appData = Join-Path $Root 'AppData'
    $tempDir = Join-Path $Root 'Temp'
    $homeDir = Join-Path $Root 'Home'
    New-Item -ItemType Directory -Path $localApp, $appData, $tempDir, $homeDir -Force | Out-Null
    $safePathParts = @("$env:WINDIR\System32", "$env:WINDIR", "$env:WINDIR\System32\WindowsPowerShell\v1.0")
    $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    if ($gitCmd -and $gitCmd.Source) {
        $gitDir = Split-Path -Parent $gitCmd.Source
        if (!(Test-Path (Join-Path $gitDir 'adb.exe')) -and !(Test-Path (Join-Path $gitDir 'appium.cmd'))) {
            $safePathParts += $gitDir
        }
    }
    return [ordered]@{
        LOCALAPPDATA = $localApp
        APPDATA = $appData
        TEMP = $tempDir
        TMP = $tempDir
        USERPROFILE = $homeDir
        HOME = $homeDir
        PATH = ($safePathParts -join ';')
    }
}

$profileBefore = @(Get-ProfileSnapshot $resolvedInstall)
$savedEnv = @{}
foreach ($name in @('LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP', 'USERPROFILE', 'HOME', 'PATH')) {
    $savedEnv[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$removedEnv = @{}
Get-ChildItem Env: | Where-Object { $_.Name -match '^(ADB|ANDROID|APPIUM|HTTP_PROXY|HTTPS_PROXY|ALL_PROXY|NO_PROXY|PUMA_|PYTHON|GIT_)' } | ForEach-Object {
    $removedEnv[$_.Name] = $_.Value
    Remove-Item -LiteralPath "Env:$($_.Name)"
}

$m1Dir = Join-Path $resolvedOutput 'm1-checks'
New-Item -ItemType Directory -Path $m1Dir | Out-Null
$m1ReceiptPath = Join-Path $m1Dir 'm1-receipt.json'
$m1 = [ordered]@{
    source_commit = $SourceCommit
    install_dir = $resolvedInstall
    integrity_ok = $false
    ui_files_checked = 0
    non_ui_files_checked = 0
    integrity_mismatches = @()
    install_evidence_sha256 = ''
    manifest_sha256 = ''
    occupied_port_refused = $false
    occupied_port = 0
    occupied_exit_code = $null
    occupied_error_excerpt = ''
    missing_dependency_refused = $false
    missing_dep_exit_code = $null
    missing_dep_error_excerpt = ''
    adb_absent_in_sanitized_path = $false
    appium_absent_in_sanitized_path = $false
    existing_profile_untouched = 'pending_postflight'
}

$exitCode = 0
try {
    # Capture host Chrome path env for IsCustomUserDataDir check strictly on chrome.exe (never passed to Canvas server).
    [Environment]::SetEnvironmentVariable('QA_CHROME_HOST_LOCALAPPDATA', $env:LOCALAPPDATA, 'Process')
    [Environment]::SetEnvironmentVariable('QA_CHROME_HOST_USERPROFILE', $env:USERPROFILE, 'Process')
    # Isolate process environment before any child launch; ensure zero ADB/Appium in PATH.
    $iso = Get-TempIsolatedEnv (Join-Path $resolvedOutput 'ps-isolated-env')
    foreach ($k in $iso.Keys) {
        [Environment]::SetEnvironmentVariable($k, $iso[$k], 'Process')
    }
    $m1.adb_absent_in_sanitized_path = !(Get-Command adb.exe -ErrorAction SilentlyContinue)
    $m1.appium_absent_in_sanitized_path = !(Get-Command appium -ErrorAction SilentlyContinue)
    if (!$m1.adb_absent_in_sanitized_path) {
        throw 'Sanitized PATH unexpectedly contains adb.exe.'
    }
    if (!$m1.appium_absent_in_sanitized_path) {
        throw 'Sanitized PATH unexpectedly contains appium.'
    }

    # --- M1.1: Verify install-evidence.json + canvas-source-manifest.json integrity ---
    foreach ($req in @($launcher, $versionFile, $installEvidence, $manifestFile, $venvPython)) {
        if (!(Test-Path -LiteralPath $req -PathType Leaf)) {
            throw "Required installed candidate artifact missing: $req"
        }
    }
    $m1.install_evidence_sha256 = Get-LowerSha256 $installEvidence
    $m1.manifest_sha256 = Get-LowerSha256 $manifestFile
    $evObj = Get-Content -LiteralPath $installEvidence -Raw -Encoding UTF8 | ConvertFrom-Json
    $mfObj = Get-Content -LiteralPath $manifestFile -Raw -Encoding UTF8 | ConvertFrom-Json
    $mismatches = @()
    if ($evObj.source_git_commit -cne $SourceCommit) {
        $mismatches += "install-evidence.json source_git_commit=$($evObj.source_git_commit)"
    }
    if ($mfObj.source_git_commit -cne $SourceCommit) {
        $mismatches += "canvas-source-manifest.json source_git_commit=$($mfObj.source_git_commit)"
    }
    $canvasRoot = Join-Path $resolvedInstall 'canvas'
    foreach ($entry in @($mfObj.ui_files)) {
        $rel = [string]$entry.file
        $full = Join-Path $canvasRoot ($rel -replace '/', '\')
        if (!(Test-Path -LiteralPath $full -PathType Leaf)) {
            $mismatches += "missing:$rel"
        } elseif ((Get-LowerSha256 $full) -cne ([string]$entry.sha256).ToLowerInvariant()) {
            $mismatches += "hash_mismatch:$rel"
        }
        $m1.ui_files_checked++
    }
    foreach ($entry in @($mfObj.canvas_non_ui_files)) {
        $rel = [string]$entry.file
        $full = Join-Path $canvasRoot ($rel -replace '/', '\')
        if (!(Test-Path -LiteralPath $full -PathType Leaf)) {
            $mismatches += "missing:$rel"
        } elseif ((Get-LowerSha256 $full) -cne ([string]$entry.sha256).ToLowerInvariant()) {
            $mismatches += "hash_mismatch:$rel"
        }
        $m1.non_ui_files_checked++
    }
    $m1.integrity_mismatches = $mismatches
    $m1.integrity_ok = ($mismatches.Count -eq 0)

    # --- M1.2: Occupied-port refusal check ---
    $tcp = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 0)
    try {
        $tcp.Start()
        $occPort = ([System.Net.IPEndPoint]$tcp.LocalEndpoint).Port
        $m1.occupied_port = $occPort
        $occData = Join-Path $m1Dir 'occupied-port-data'
        $occOut = Join-Path $m1Dir 'occupied-port.stdout.log'
        $occErr = Join-Path $m1Dir 'occupied-port.stderr.log'
        $occArgs = '-NoLogo -NoProfile -NonInteractive -File "' + $launcher + '" -NoBrowser -Port ' + $occPort + ' -DataDir "' + $occData + '"'
        $occProc = Start-Process -FilePath $ps5 -ArgumentList $occArgs -WorkingDirectory $m1Dir -WindowStyle Hidden -PassThru -RedirectStandardOutput $occOut -RedirectStandardError $occErr
        $finished = $occProc.WaitForExit(25000)
        if (!$finished) {
            Stop-Process -Id $occProc.Id -Force -ErrorAction SilentlyContinue
            throw "Occupied-port negative check hung beyond 25s on port $occPort."
        }
        $m1.occupied_exit_code = $occProc.ExitCode
        $occErrText = (Get-Content -LiteralPath $occErr -Raw -ErrorAction SilentlyContinue)
        $occOutText = (Get-Content -LiteralPath $occOut -Raw -ErrorAction SilentlyContinue)
        $combined = ("$occErrText`n$occOutText").Trim()
        $m1.occupied_error_excerpt = if ($combined.Length -gt 400) { $combined.Substring(0, 400) } else { $combined }
        $m1.occupied_port_refused = ($occProc.ExitCode -ne 0 -and $combined -match '(?i)port|in use|already|bind|address')
    } finally {
        $tcp.Stop()
    }

    # --- M1.3: Missing-dependency negative check (temp copy without modifying InstallDir) ---
    $missRoot = Join-Path $m1Dir 'missing-dep-stage'
    $missCanvas = Join-Path $missRoot 'canvas'
    $missData = Join-Path $m1Dir 'missing-dep-data'
    New-Item -ItemType Directory -Path $missCanvas | Out-Null
    Copy-Item -LiteralPath $launcher -Destination (Join-Path $missCanvas 'Start-PUMA-Canvas.ps1')
    Copy-Item -LiteralPath $versionFile -Destination (Join-Path $missCanvas 'VERSION')
    $missOut = Join-Path $m1Dir 'missing-dep.stdout.log'
    $missErr = Join-Path $m1Dir 'missing-dep.stderr.log'
    $missArgs = '-NoLogo -NoProfile -NonInteractive -File "' + (Join-Path $missCanvas 'Start-PUMA-Canvas.ps1') + '" -NoBrowser -Port 0 -DataDir "' + $missData + '"'
    $missProc = Start-Process -FilePath $ps5 -ArgumentList $missArgs -WorkingDirectory $missRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $missOut -RedirectStandardError $missErr
    $missFinished = $missProc.WaitForExit(15000)
    if (!$missFinished) {
        Stop-Process -Id $missProc.Id -Force -ErrorAction SilentlyContinue
        throw 'Missing-dependency negative check hung beyond 15s.'
    }
    $m1.missing_dep_exit_code = $missProc.ExitCode
    $missCombined = ((Get-Content -LiteralPath $missErr -Raw -ErrorAction SilentlyContinue) + "`n" + (Get-Content -LiteralPath $missOut -Raw -ErrorAction SilentlyContinue)).Trim()
    $m1.missing_dep_error_excerpt = if ($missCombined.Length -gt 400) { $missCombined.Substring(0, 400) } else { $missCombined }
    $m1.missing_dependency_refused = ($missProc.ExitCode -ne 0 -and $missCombined -match '(?i)Install-PUMA-Canvas-Native|runtime|provision')

    $m1 | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $m1ReceiptPath -Encoding UTF8

    # --- Execute unified live Windows Normal Python QA harness (M1-M5 + UX-01..UX-27) ---
    & $venvPython -I -B $harnessPy `
        --install-dir $resolvedInstall `
        --output-dir $resolvedOutput `
        --source-commit $SourceCommit `
        --chrome-path $ChromePath `
        --chrome-mode $ChromeMode `
        --m1-receipt $m1ReceiptPath `
        --targets $Targets
    if ($LASTEXITCODE -ne 0) {
        $exitCode = $LASTEXITCODE
    }
} catch {
    Write-Warning $_.Exception.Message
    $exitCode = 1
} finally {
    # Restore process environment before checking existing user profile snapshot.
    foreach ($k in $savedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($k, $savedEnv[$k], 'Process')
    }
    foreach ($k in $removedEnv.Keys) {
        [Environment]::SetEnvironmentVariable($k, $removedEnv[$k], 'Process')
    }
    $profileAfter = @(Get-ProfileSnapshot $resolvedInstall)
    $beforeJson = ($profileBefore | ConvertTo-Json -Depth 5 -Compress)
    $afterJson = ($profileAfter | ConvertTo-Json -Depth 5 -Compress)
    $m1.existing_profile_untouched = ($beforeJson -ceq $afterJson)
    if (!$m1.existing_profile_untouched) {
        $exitCode = 1
        Write-Warning 'Existing user profile snapshot changed during QA run.'
    }
    $m1 | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $m1ReceiptPath -Encoding UTF8
    $summaryOut = [ordered]@{
        exit_code = $exitCode
        m1_receipt = $m1ReceiptPath
        m1_receipt_sha256 = Get-LowerSha256 $m1ReceiptPath
        existing_profile_untouched = $m1.existing_profile_untouched
        profile_before = $profileBefore
        profile_after = $profileAfter
    }
    $summaryPath = Join-Path $resolvedOutput 'ps-launcher-closure.json'
    $summaryOut | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $summaryPath -Encoding UTF8
    Write-Host ("CANDIDATE_QA_PS_CLOSURE $summaryPath " + (Get-LowerSha256 $summaryPath))
}

exit $exitCode
