[CmdletBinding()]
param(
    [string]$SourceDir = '',
    [Parameter(Mandatory)][string]$OutputDir,
    [string]$ArchiveName = '',
    [ValidateSet('', 'public_beta', 'preliminary_v1_candidate', 'offline_v1')][string]$Stage = '',
    [switch]$ReviewOnly
)
$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem

function Get-BytesSha256Hex {
    param([byte[]]$Bytes)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash($Bytes)).Replace('-', '').ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Get-FileSha256Hex {
    param([string]$LiteralPath)
    return (Get-FileHash -LiteralPath $LiteralPath -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Test-ExcludedPath {
    param([string]$RelativePosixPath)
    $excludedDirs = @(
        '.git', '.github', 'tests', '__pycache__',
        'native-data', 'demo-data', 'local-data',
        '.venv', 'venv', 'node_modules',
        '.pytest_cache', '.mypy_cache', '.ruff_cache',
        'scratch', 'tmp', 'temp',
        'research_prototypes', 'convergence'
    )
    $segments = $RelativePosixPath -split '/'
    foreach ($seg in $segments) {
        if ($excludedDirs -contains $seg.ToLowerInvariant()) {
            return $true
        }
    }
    $leaf = $segments[$segments.Length - 1].ToLowerInvariant()
    if ($leaf -in @('.ds_store', 'thumbs.db', 'convergence_start_here.html', 'start_here.html')) {
        return $true
    }
    if ($leaf -match '(\.pyc|\.pyo|\.tmp|\.temp|\.bak|\.swp|\.orig|\.rej|\.log|\.zip|\.manifest\.json)$') {
        return $true
    }
    return $false
}

function Test-NoReparseChain {
    param(
        [string]$RootPath,
        [string]$RelativePosixPath
    )
    $current = $RootPath
    foreach ($part in ($RelativePosixPath -split '/')) {
        $current = Join-Path $current $part
        $item = Get-Item -LiteralPath $current -Force -ErrorAction Stop
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to package linked or redirected path: $RelativePosixPath."
        }
    }
    if ($item.PSIsContainer) {
        throw "Expected a regular file to package: $RelativePosixPath."
    }
    return $item.FullName
}

if (-not $SourceDir) {
    $SourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path
}
$resolvedSourceItem = Get-Item -LiteralPath (Resolve-Path -LiteralPath $SourceDir).ProviderPath -Force
if (-not $resolvedSourceItem.PSIsContainer -or ($resolvedSourceItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
    throw "SourceDir must be a non-linked local directory: $SourceDir"
}
$SourceDir = $resolvedSourceItem.FullName

if (-not [IO.Path]::IsPathRooted($OutputDir)) {
    $OutputDir = Join-Path $PWD.ProviderPath $OutputDir
}
$OutputDir = [IO.Path]::GetFullPath($OutputDir)
$srcPrefix = $SourceDir.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
$outPrefix = $OutputDir.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
if ($outPrefix.StartsWith($srcPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw "OutputDir must be outside SourceDir (SourceDir: $SourceDir, OutputDir: $OutputDir)."
}
if (Test-Path -LiteralPath $OutputDir) {
    $outItem = Get-Item -LiteralPath $OutputDir -Force
    if (-not $outItem.PSIsContainer -or ($outItem.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "OutputDir must be a non-linked local directory: $OutputDir"
    }
}

$versionPath = Join-Path $SourceDir 'VERSION'
if (-not (Test-Path -LiteralPath $versionPath -PathType Leaf)) {
    throw "Missing VERSION file in SourceDir: $SourceDir"
}
$version = [IO.File]::ReadAllText((Test-NoReparseChain -RootPath $SourceDir -RelativePosixPath 'VERSION')).Trim()
if ($version -cnotmatch '^\d+\.\d+\.\d+(?:-(?:beta|rc)\.\d+)?$') {
    throw "Invalid VERSION value '$version'."
}
$expectedStage = if ($version -cmatch '-beta\.') { 'public_beta' } elseif ($version -cmatch '-rc\.') { 'preliminary_v1_candidate' } else { 'offline_v1' }
if (-not $Stage) {
    $Stage = $expectedStage
}
if ($Stage -cne $expectedStage) {
    throw "Stage '$Stage' does not match VERSION '$version' (expected '$expectedStage')."
}

if (-not (Get-Command git -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Cannot find Git for Windows on PATH.'
}

$savedEnv = @{
    GIT_CONFIG_NOSYSTEM = $env:GIT_CONFIG_NOSYSTEM
    GIT_CONFIG_GLOBAL = $env:GIT_CONFIG_GLOBAL
    GIT_TERMINAL_PROMPT = $env:GIT_TERMINAL_PROMPT
}
$env:GIT_CONFIG_NOSYSTEM = '1'
$env:GIT_CONFIG_GLOBAL = 'NUL'
$env:GIT_TERMINAL_PROMPT = '0'
try {
    $inside = (& git -C $SourceDir rev-parse --is-inside-work-tree 2>$null)
    if ($LASTEXITCODE -ne 0 -or ([string]$inside).Trim() -ne 'true') {
        throw "SourceDir must be a valid git working tree: $SourceDir"
    }
    $sourceGitCommit = ([string](& git -C $SourceDir rev-parse 'HEAD^{commit}')).Trim()
    if ($LASTEXITCODE -ne 0 -or $sourceGitCommit -cnotmatch '^[a-f0-9]{40}$') {
        throw 'Cannot resolve 40-character HEAD commit SHA for SourceDir.'
    }
    $sourceGitTree = ([string](& git -C $SourceDir rev-parse 'HEAD^{tree}')).Trim()
    if ($LASTEXITCODE -ne 0 -or $sourceGitTree -cnotmatch '^[a-f0-9]{40}$') {
        throw 'Cannot resolve 40-character HEAD tree SHA for SourceDir.'
    }
    $statusOutput = @(& git -C $SourceDir -c core.quotepath=false status --porcelain)
    if ($LASTEXITCODE -ne 0) {
        throw 'Failed to query git working-tree status.'
    }
    $workingTreeClean = ($statusOutput.Count -eq 0)

    $rawList = @(& git -C $SourceDir -c core.quotepath=false ls-files --cached --others --exclude-standard)
    if ($LASTEXITCODE -ne 0) {
        throw 'Failed to enumerate source files with git ls-files.'
    }
} finally {
    foreach ($key in $savedEnv.Keys) {
        if ($null -eq $savedEnv[$key]) {
            Remove-Item -LiteralPath "Env:$key" -ErrorAction SilentlyContinue
        } else {
            Set-Item -LiteralPath "Env:$key" -Value $savedEnv[$key]
        }
    }
}

$seen = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
$uiList = [System.Collections.Generic.List[string]]::new()
$nonUiList = [System.Collections.Generic.List[string]]::new()

foreach ($raw in $rawList) {
    $rel = ([string]$raw).Replace('\', '/')
    if (-not $rel) { continue }
    $segments = $rel -split '/'
    if (@($segments | Where-Object { $_ -in @('', '.', '..') }).Count -gt 0) {
        throw "Invalid relative path returned from source tree: $rel"
    }
    if (Test-ExcludedPath -RelativePosixPath $rel) { continue }
    $candidateFull = Join-Path $SourceDir $rel
    if (-not (Test-Path -LiteralPath $candidateFull -PathType Leaf)) { continue }
    $null = Test-NoReparseChain -RootPath $SourceDir -RelativePosixPath $rel
    if (-not $seen.Add($rel)) {
        throw "Duplicate case-insensitive path detected: $rel"
    }
    if ($rel -imatch '^ui/') {
        if ($rel -cnotmatch '^ui/[A-Za-z0-9._/-]+$') {
            throw "UI path contains characters disallowed by canvas-native-source-manifest-v1: $rel"
        }
        $uiList.Add($rel)
    } else {
        if ($rel -cnotmatch '^[A-Za-z0-9._/-]+$') {
            throw "Source path contains characters disallowed by canvas-native-source-manifest-v1: $rel"
        }
        $nonUiList.Add($rel)
    }
}

[string[]]$uiPaths = $uiList.ToArray()
[string[]]$nonUiPaths = $nonUiList.ToArray()
[Array]::Sort($uiPaths, [StringComparer]::Ordinal)
[Array]::Sort($nonUiPaths, [StringComparer]::Ordinal)

if ($uiPaths.Count -eq 0 -or $uiPaths.Count -gt 2000) {
    throw "UI file count ($($uiPaths.Count)) is outside allowed bounds (1..2000)."
}
if ($nonUiPaths.Count -eq 0 -or $nonUiPaths.Count -gt 2000) {
    throw "Non-UI source file count ($($nonUiPaths.Count)) is outside allowed bounds (1..2000)."
}

$requiredUi = @('ui/canvas.html', 'ui/canvas.js', 'ui/canvas.css', 'ui/concept-shell.css')
foreach ($essential in $requiredUi) {
    if ($essential -cnotin $uiPaths) {
        throw "Required UI file missing from archive inputs: $essential."
    }
}
$requiredNonUi = @(
    'VERSION', 'server.py', 'scenario_engine.py', 'Start-PUMA-Canvas-Demo.ps1',
    'Start-PUMA-Canvas.ps1', 'puma_canvas/cli.py', 'puma_canvas/verification/core.py',
    'requirements-canvas-native-win-amd64-py312.lock'
)
foreach ($essential in $requiredNonUi) {
    if ($essential -cnotin $nonUiPaths) {
        throw "Required application source missing from archive inputs: $essential."
    }
}

if (-not $ArchiveName) {
    $ArchiveName = "PUMA-Canvas-$version-Source-$($sourceGitCommit.Substring(0, 12)).zip"
}
if ($ArchiveName -cnotmatch '^[A-Za-z0-9._-]+\.zip$' -or $ArchiveName -match '\.\.') {
    throw "ArchiveName must be a simple .zip filename without path separators: $ArchiveName"
}
$archivePath = Join-Path $OutputDir $ArchiveName
$manifestPath = $archivePath + '.manifest.json'

if ($ReviewOnly) {
    [ordered]@{
        status = 'review_only'
        archive_path = $archivePath
        archive_sha256 = $null
        manifest_path = $manifestPath
        manifest_sha256 = $null
        source_git_commit = $sourceGitCommit
        source_git_tree = $sourceGitTree
        ui_file_count = $uiPaths.Count
        non_ui_file_count = $nonUiPaths.Count
        total_files = $uiPaths.Count + $nonUiPaths.Count
        version = $version
        stage = $Stage
        working_tree_clean = $workingTreeClean
    } | ConvertTo-Json -Depth 3
    return
}

if (-not (Test-Path -LiteralPath $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
}

[string[]]$allPaths = New-Object string[] ($uiPaths.Count + $nonUiPaths.Count)
[Array]::Copy($uiPaths, 0, $allPaths, 0, $uiPaths.Count)
[Array]::Copy($nonUiPaths, 0, $allPaths, $uiPaths.Count, $nonUiPaths.Count)
[Array]::Sort($allPaths, [StringComparer]::Ordinal)

$nonce = [Guid]::NewGuid().ToString('N')
$pendingArchive = "$archivePath.pending.$nonce"
$pendingManifest = "$manifestPath.pending.$nonce"
$fixedTimestamp = [DateTimeOffset]::new(2026, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
$hashByPath = @{}

try {
    $fileStream = [IO.File]::Open($pendingArchive, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $zip = [IO.Compression.ZipArchive]::new($fileStream, [IO.Compression.ZipArchiveMode]::Create, $false)
        try {
            foreach ($rel in $allPaths) {
                $fullPath = Test-NoReparseChain -RootPath $SourceDir -RelativePosixPath $rel
                $bytes = [IO.File]::ReadAllBytes($fullPath)
                $hashByPath[$rel] = Get-BytesSha256Hex -Bytes $bytes
                $entry = $zip.CreateEntry($rel, [IO.Compression.CompressionLevel]::Optimal)
                $entry.LastWriteTime = $fixedTimestamp
                $entryStream = $entry.Open()
                try {
                    if ($bytes.Length -gt 0) {
                        $entryStream.Write($bytes, 0, $bytes.Length)
                    }
                } finally {
                    $entryStream.Dispose()
                }
            }
        } finally {
            $zip.Dispose()
        }
    } finally {
        $fileStream.Dispose()
    }

    # Stamp POSIX create_system=3 and file mode bits (0755 on .sh/.command, 0644 on regular files)
    # in the ZIP central directory so macOS ditto/unzip preserve executable permissions.
    $zipBytes = [IO.File]::ReadAllBytes($pendingArchive)
    $eocdPos = -1
    $searchStart = [Math]::Max(0, $zipBytes.Length - 65557)
    for ($i = $zipBytes.Length - 22; $i -ge $searchStart; $i--) {
        if ($zipBytes[$i] -eq 0x50 -and $zipBytes[$i + 1] -eq 0x4B -and $zipBytes[$i + 2] -eq 0x05 -and $zipBytes[$i + 3] -eq 0x06) {
            $eocdPos = $i
            break
        }
    }
    if ($eocdPos -lt 0) {
        throw 'Archive missing ZIP End of Central Directory record.'
    }
    $totalEntries = [BitConverter]::ToUInt16($zipBytes, $eocdPos + 10)
    $cdOffset = [BitConverter]::ToUInt32($zipBytes, $eocdPos + 16)
    $pos = [int]$cdOffset
    for ($n = 0; $n -lt $totalEntries; $n++) {
        if ($zipBytes[$pos] -ne 0x50 -or $zipBytes[$pos + 1] -ne 0x4B -or $zipBytes[$pos + 2] -ne 0x01 -or $zipBytes[$pos + 3] -ne 0x02) {
            throw "Invalid ZIP central directory signature at offset $pos."
        }
        $fnLen = [BitConverter]::ToUInt16($zipBytes, $pos + 28)
        $exLen = [BitConverter]::ToUInt16($zipBytes, $pos + 30)
        $cmLen = [BitConverter]::ToUInt16($zipBytes, $pos + 32)
        $entryName = [Text.Encoding]::UTF8.GetString($zipBytes, $pos + 46, $fnLen)
        $zipBytes[$pos + 5] = 3
        $isExec = $entryName.EndsWith('.sh', [StringComparison]::OrdinalIgnoreCase) -or $entryName.EndsWith('.command', [StringComparison]::OrdinalIgnoreCase)
        $attrBytes = if ($isExec) { [byte[]]@(0x00, 0x00, 0xED, 0x81) } else { [byte[]]@(0x00, 0x00, 0xA4, 0x81) }
        [Array]::Copy($attrBytes, 0, $zipBytes, $pos + 38, 4)
        $pos += 46 + $fnLen + $exLen + $cmLen
    }
    [IO.File]::WriteAllBytes($pendingArchive, $zipBytes)

    $archiveBytes = [int64](Get-Item -LiteralPath $pendingArchive).Length
    $archiveSha256 = Get-FileSha256Hex -LiteralPath $pendingArchive

    $uiEntries = @(foreach ($rel in $uiPaths) {
        [ordered]@{
            file = $rel
            sha256 = $hashByPath[$rel]
        }
    })
    $nonUiEntries = @(foreach ($rel in $nonUiPaths) {
        [ordered]@{
            file = $rel
            sha256 = $hashByPath[$rel]
        }
    })

    $manifest = [ordered]@{
        format = 'canvas-native-source-manifest-v1'
        stage = $Stage
        version = $version
        source_git_commit = $sourceGitCommit
        archive_sha256 = $archiveSha256
        archive_bytes = $archiveBytes
        ui_files = $uiEntries
        canvas_non_ui_files = $nonUiEntries
    }

    $manifestJson = ($manifest | ConvertTo-Json -Depth 5).Replace("`r`n", "`n") + "`n"
    $manifestBytes = [Text.UTF8Encoding]::new($false).GetBytes($manifestJson)
    $manifestSha256 = Get-BytesSha256Hex -Bytes $manifestBytes
    [IO.File]::WriteAllBytes($pendingManifest, $manifestBytes)

    Move-Item -LiteralPath $pendingArchive -Destination $archivePath -Force
    Move-Item -LiteralPath $pendingManifest -Destination $manifestPath -Force
} finally {
    if (Test-Path -LiteralPath $pendingArchive) {
        Remove-Item -LiteralPath $pendingArchive -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $pendingManifest) {
        Remove-Item -LiteralPath $pendingManifest -Force -ErrorAction SilentlyContinue
    }
}

[ordered]@{
    archive_path = $archivePath
    archive_sha256 = $archiveSha256
    manifest_path = $manifestPath
    manifest_sha256 = $manifestSha256
    source_git_commit = $sourceGitCommit
    source_git_tree = $sourceGitTree
    ui_file_count = $uiEntries.Count
    non_ui_file_count = $nonUiEntries.Count
    total_files = $uiEntries.Count + $nonUiEntries.Count
    version = $version
    stage = $Stage
    working_tree_clean = $workingTreeClean
} | ConvertTo-Json -Depth 3
