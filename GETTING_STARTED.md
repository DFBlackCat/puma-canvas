# Open PUMA Canvas 1.0.0-rc.2 on Windows

**Private qualification build · Windows x64 · authorised test material only**

## Open the Normal workspace

If this exact reviewed build is already installed, do not rerun setup. Open the installed Normal launcher and use a new, separate profile:

```powershell
$root = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Standalone-RC2'
$profile = Join-Path $root 'normal-review-data'
powershell -NoProfile -File "$root\canvas\Start-PUMA-Canvas.ps1" -Port 0 -DataDir $profile
```

Keep the launcher window open. On a cold launch it prepares the local action catalogue before printing the address. This does not check any phone. Use only the URL it prints; an earlier tab remains a different build or profile. `-Port 0` asks Windows for a free local port. Add `-NoBrowser` to open that URL yourself. Confirm **1.0.0-rc.2** in Settings and that the launch output says **Normal**.

1. Choose **Actions** to add real PUMA actions to a plan, connect their steps and set their inputs.
2. Open **Phones** to review saved test-device context. In **Run options**, choose **Run complete scenario**. In the run review, choose **Inspect saved assignments and app versions** to see the targets recorded in the plan. A binding is not permission to start a driver.
3. **Save** the revision. **Review run** checks the plan; an ordinary Normal or discovery-only launch cannot start a handset session. Live start requires a separately reviewed setup and a supported plan. Normal never silently rehearses instead.
4. Use **Run records** to review actual recorded results or **Export plan → Canvas draft** to save an editable plan. Drafts do not contain run evidence.

This is Normal authoring and readiness review, **not a live qualification**. The physical PUMA path, two-handset ordering, and device-side recovery remain open requirements. See [Windows release eligibility](docs/WINDOWS-NORMAL-ELIGIBILITY.md) for the exact basis.

## First install only

Set the full folder containing the ZIP and manifest, then compare **both** hashes to the independently supplied values. The commands work from a separate staging directory:

```powershell
$download = 'C:\Path\To\Canvas Downloads'
$archive = Join-Path $download 'PUMA-Canvas-1.0.0-rc.2-Windows.zip'
$manifest = "$archive.manifest.json"
Get-FileHash -LiteralPath $archive,$manifest -Algorithm SHA256
py -3.12 -c "import platform, struct; print(platform.machine(), struct.calcsize('P')*8)"
git --version
```

Stop on a hash mismatch. Expect AMD64 CPython 3.12 (64 bits) and Git for Windows. Extract to a new staging folder, then set its full path below. Keep the archive and manifest in the download folder. If local policy blocks it, follow the site's approval process.

For private qualification, use the reviewed archive, its paired source manifest and both retained hashes. The online choice pulls pinned NFI PUMA and hash-checked wheels; use the [offline procedure](docs/CANVAS_NATIVE_INSTALL.md) if required. Never overwrite Candidate 3 or other installations.

```powershell
$root = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Standalone-RC2'
$staging = 'C:\Path\To\Extracted Canvas'
$installer = Join-Path $staging 'Install-PUMA-Canvas-Native.ps1'
& $installer -Online -Destination $root `
  -CanvasArchive $archive -CanvasArchiveSha256 '<retained-zip-sha256>' `
  -SourceManifest $manifest -SourceManifestSha256 '<retained-manifest-sha256>'
```

Continue only if the installer succeeds, prints the launcher paths and creates `install-evidence.json`. Then follow the Normal launch command at the top of this page. See [installation and recovery](docs/CANVAS_NATIVE_INSTALL.md) for approved offline inputs and separate Windows acceptance.

## Optional: archived no-phone regression exercise

Run `Start-PUMA-Canvas-Demo.ps1 -Port 0` only for the isolated software test below. This is not Normal and cannot establish a physical result. Without a port argument, Demo uses 8643; Normal uses 8642. If a fixed port is occupied, the launch stops rather than opening another app's address. Keep the other program open and rerun your chosen launch mode with `-Port 0`.

## Make two records without sending anything

| Do this | Look for this |
| --- | --- |
| **Open → Open example → Rehearse** | A synthetic brightness value and test URL outcome. No device action or website visit is confirmed. |
| **Inspect run → Export** and choose the full ZIP | Retain the displayed ZIP SHA-256. Check the extracted `OPEN-FIRST.html` for the run ID, plan revision and exact URL. |
| Return to editing. Double-click **Try a test URL**. Enter `https://example.test/missing`, **Apply**, then **Save**. | The old result no longer describes the edit. |
| **Rehearse** again | The second step fails once by design. Inspect/export it separately. |
| **Run records** or **Open → Check a saved package…** | The earlier ID and URL remain intact. A matching hash is accepted; a different hash is refused. |

Physical PUMA and actual multi-device handset ordering are not satisfied by this exercise. Publication approval is separate.
