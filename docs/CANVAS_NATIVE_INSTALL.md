# Installation, isolation and recovery · `0.5.0-beta.1` on Windows

**Default route:** [First run](../GETTING_STARTED.md). This is editable source for a Windows x64 test installation, not a self-contained executable. A fresh destination is mandatory. A previous alpha, operational records and other products must remain separate.

## Verify before executing

Check the SHA-256 of the delivered ZIP against a separately supplied value before extracting or running any script. For direct archive installation put a verified copy of the installer in an empty staging folder next to the original ZIP. This option also logs the Canvas archive hash in `install-evidence.json`.

```powershell
$downloads = 'C:\Path\To\Canvas Downloads'
$staging = 'C:\Path\To\Extracted Canvas'
$root = Join-Path $env:LOCALAPPDATA 'PumaCanvas-Beta05'
$archive = Join-Path $downloads 'PUMA-Canvas-0.5.0-beta.1-Source-<commit>.zip'
$manifest = "$archive.manifest.json"
$installer = Join-Path $staging 'Install-PUMA-Canvas-Native.ps1'
$expected = Read-Host 'Paste the independently retained archive SHA-256'
$expectedManifest = Read-Host 'Paste the independently retained source manifest SHA-256'
& $installer -CanvasArchive $archive -CanvasArchiveSha256 $expected `
  -SourceManifest $manifest -SourceManifestSha256 $expectedManifest `
  -Online -Destination $root
```

A wrong digest, a digest without an archive, an existing destination or both a source directory and archive must stop setup. Do not trust a digest calculated solely from a suspect download. The optional installer check does not authenticate the installer itself.

## Rehearse a separate installation without applying it

Choose a **new** directory, never your existing installation. For the archive method, run the same command above with `-ReviewOnly` added. For offline staging, add `-ReviewOnly` to the offline command below instead. Review checks that the target folder does not exist and that the archive matches the separately retained SHA-256. A source-directory review is not an integrity check. Review does not check that Windows tools or the proposed PUMA source and wheels are usable, create a folder, install, transfer records, or activate a profile. Its JSON includes the expected upstream revision/tree, not an observed installation.

Only after explicitly choosing to stage, run without `-ReviewOnly` with the same inputs. Separately open Normal with a new profile from the new folder and retain its installation and test receipts. Do not migrate databases or consider successful staging to be laboratory approval. To revert, close the staged copy and use the original launcher and original records.

## Install without network access

Normal authoring and the optional Demo regression can run locally without network access. Real PUMA still needs a supported qualified device connection. For an offline installation, obtain the complete verified PUMA 7.1.0 Git bundle and the folder of 33 SHA-256-pinned Windows wheels before starting. A shallow bundle cannot be used.

With an approved complete upstream Git bundle containing the `7.1.0` tag and a pre-populated Windows wheelhouse, use `-PumaBundle` and `-Wheelhouse` **instead of** `-Online`. They are not included. The Canvas **recovery** bundle contains only local Canvas changes and cannot replace the upstream bundle.

```powershell
$bundle = Join-Path $downloads 'puma-7.1.0-full.bundle'
$wheels = Join-Path $downloads 'wheelhouse'
& $installer -CanvasArchive $archive -CanvasArchiveSha256 $expected `
  -SourceManifest $manifest -SourceManifestSha256 $expectedManifest `
  -PumaBundle $bundle -Wheelhouse $wheels -Destination $root
```

## Check the installation

The installer requires Git for Windows and AMD64 CPython 3.12 x64 (`py -3.12`). It checks the cloned [NFI PUMA 7.1.0](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef` before creating the isolated Python environment. It installs hash-checked binary wheels from `requirements-canvas-native-win-amd64-py312.lock`, runs pip check and generates `docs\puma_app_capabilities.json` in the installation root. Keep the installation record next to the original delivery receipt.

| Mode | Installed launcher | Default location |
| --- | --- | --- |
| Normal | `canvas\Start-PUMA-Canvas.ps1` | `http://127.0.0.1:8642/` · `native-data`; choose a separate `-DataDir` for review |
| Optional Demo regression | `canvas\Start-PUMA-Canvas-Demo.ps1` | `http://127.0.0.1:8643/` · `demo-data` |

Both launchers accept `-Port 0` to request an OS-selected port. When a port cannot be bound, the launcher prints the failure, not a stale address. Use only the newly printed URL. The [earlier startup evidence](CANDIDATE_3_STARTUP_GATE.md) concerns an older build.

Prefer the explicit Normal launcher and its own profile for Windows + Android execution (Quick Run enabled; optional strict bench profiles supported). Do not interpret a Demo receipt as a physical phone run.

## Platform scope & app version notes

Android physical execution is functional on Windows x64 via ADB and loopback Appium (`127.0.0.1:4723`). Physical iOS execution requires macOS, Xcode, and WebDriverAgent and is unsupported on Windows. When an installed app version differs from NFI PUMA `7.1.0`'s pin (for example Chrome or Settings on Android 13), Canvas surfaces the drift explicitly and requires one-time confirmation before dispatching. Do not update a handset or alter its security settings merely to satisfy a pin.

To qualify Normal, choose an authorised clean test app/device at the exact
provider version and applicable device state, or qualify a separately built
provider against that device/app with pinned source and independent acceptance.
Start with one low-impact action, then independently check both the app outcome
and the post-session baseline. A returned action does not end reconciliation
approval for the next run. Keep the original source and verification records.
Two-device ordering and interruption/recovery need their own tests.

## Recovery

- A missing install record or a failed script is not a complete install. Retain diagnostic output privately. Resolve the error and retry in a **different new folder**.
- A profile is tied to a native catalogue, a Canvas build/source, and a mode. Do not edit `.canvas-native-profile.json`, move databases between profiles, or reuse historical data. Use reviewed portable definitions to transfer work. An imported plan is not a migration of its history.
- If a run stops unexpectedly, preserve the whole test folder and inspect records before considering another attempt. A failed command may already have changed state. Retrying is not rollback.
- To return to the earlier alpha, stop the candidate and use the original launcher's original data. Do not copy the candidate database backwards. Keep each ZIP and receipt with its matching package checker.

## Try a staged install without switching your current profile

Keep the installed folder you already trust. Stage the new version into a
*different empty installation root* with its own runtime. An archive requires
a separately retained SHA-256; never use a digest calculated from the same
download as your only source of trust.

1. Run the installer with `-ReviewOnly` and the intended installer arguments.
   Check the destination and pin. No files or runtime change in this step.
2. If you approve that input, rerun without `-ReviewOnly`. A failed install
   may leave a partial folder: don't point an old profile at it. Keep it if
   needed for troubleshooting and choose another empty destination for a retry.
3. Review an installation and retain the **receipt SHA-256** separately:

   ```powershell
   .\Review-PUMA-Canvas-Install.ps1 -Installation 'C:\Canvas\Staged' -Mode Normal
   ```

   The review reads the completion receipt and compares selected local files.
   It does not run Python, install updates, start a server, inspect handsets,
   move profiles, or qualify the runtime. Older receipts verify the lock, not
   launcher or executable content.
4. Recheck the exact receipt before selecting that installation:

   ```powershell
   .\Review-PUMA-Canvas-Install.ps1 -Installation 'C:\Canvas\Staged' -Mode Demo -ExpectedReceiptSha256 '<retained-receipt-sha256>'
   ```

   If it passes, run the returned **launch_command** yourself. It uses an
   OS-assigned port and the selected install's default mode-specific folder.
   Check the newly printed address; don't reuse an old tab. In Demo, try the
   example and inspect its exported rehearsal record. Review **Settings** for
   dependency deltas before switching isolated installations. Unqualified changes
   should stay in Demo.
5. To fall back, stop the staged server *from its own PowerShell window*, then
   run steps 3–4 against the previous installation and its own retained
   receipt. No global pointer, shortcuts, or live profile is modified. Move
   only intentionally selected portable plans or blueprint books; the new
   install's run records and the original profile remain separate.

The receipt is local evidence, not a publisher signature and not a checksum
of all installed dependencies. Use the Windows x64 clean-qualification
checklist before marking a native installation or fallback as passed.

If `py -3.12` cannot see an existing approved Windows x64 interpreter,
pass its full executable path with `-PythonExe`. The installer checks the
version and architecture before creating the destination; it does not
register or install Python for the machine. Review-only does not run it.

For a versioned archive include both `-CanvasArchiveSha256` and
`-SourceManifestSha256` with their corresponding file arguments. The
source manifest records the version, exact Git revision and archive
digest. Its verified digest is retained independently in the install
receipt. Neither a checksum nor a source-directory install is a publisher
signature or a physical qualification.
