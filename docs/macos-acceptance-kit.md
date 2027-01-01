# macOS acceptance kit (`0.9.0-rc.4`)

This guide covers verifying, extracting, and running the `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip` kit on Apple Silicon macOS. The kit runs read-only diagnostics, provisions an isolated Python `3.12` runtime from the bundled Darwin ARM64 wheelhouse, compares native pinned `pumapy==7.1.0` Safari execution against Canvas execution, and exports a sanitised evidence packet.

The kit is currently experimental until physical Apple Silicon and iPhone verification completes.

> **Version provenance note (`F-05`):** This guide intentionally retains `0.9.0-rc.4` because the standalone diagnostic kit archive (`PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip`) is an RC4-built artefact whose filename and manifest contract are pinned by `tests/test_macos_acceptance_kit.py`. Renaming or restamping this document without rebuilding the kit archive would misrepresent provenance.

## Prerequisites

- Apple Silicon Mac with Xcode Command Line Tools (`xcode-select --install` if absent).
- For iPhone stages (`03` and `04`): USB-connected iPhone, unlocked, trusted by the Mac, with Developer Mode and UI Automation turned on, plus Appium with `xcuitest` running on `http://127.0.0.1:4723`. You can stop after stage `02` if you only want diagnostics and runtime setup.
- Do not disable Gatekeeper, System Integrity Protection, Developer Mode, or Transport Layer Security (TLS) verification.
- Do not set `SYSTEM_VERSION_COMPAT`.

## Quick start

1. Verify the archive checksum against `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip.sha256`:
   ```sh
   shasum -a 256 PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip
   ```
2. Extract with Archive Utility or `ditto -x -k` so executable permission bits stay intact:
   ```sh
   ditto -x -k PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip puma-mac-acceptance
   cd puma-mac-acceptance
   ```
3. Double-click `Start.command` in Finder, or run `./Start.command` in Terminal.
4. If macOS Gatekeeper blocks a `.command` file, open **System Settings > Privacy & Security** and choose **Open Anyway**, or right-click `Start.command` and choose **Open**.

## Stages

| Stage | Script | Requires Python | Action |
| --- | --- | --- | --- |
| `01` | `01-Diagnose.command` | No | Records read-only macOS metadata (`sw_vers`, `SystemVersion.plist`, `SYSTEM_VERSION_COMPAT`, and interpreter paths) before invoking Python. |
| `02` | `02-Provision.command` | CPython `3.12` | Shows a dry-run plan, waits for `y` confirmation, installs or reuses `~/.local/share/puma-canvas-node` from the bundled `darwin-arm64` wheelhouse, and runs Doctor. |
| `03` | `03-Test-Native-PUMA.command` | Managed runtime | Discovers iPhones via `xcrun xctrace list devices`, checks reachability of a local test page, asks for confirmation, and runs native pinned `pumapy==7.1.0` Safari smoke (`PUMA-NATIVE-` marker). |
| `04` | `04-Test-Canvas.command` | Managed runtime | Repeats the equivalent action locally through Canvas (`PUMA-CANVAS-` marker). Optionally checks an `https://` or loopback controller URL. |
| `05` | `05-Export-Evidence.command` | No | Runs automatically on success, interruption, or failure. Scrubs user paths, UDIDs, IMEIs, Team IDs, signing identities, private LAN addresses, and tokens using POSIX shell tools. |

## Resuming and options

- Resume from a later stage: `./Start.command --from-stage 3`
- Skip device stages when testing host setup only: `./Start.command --skip-stage 3,4`
- Repeat a completed device action intentionally: `./03-Test-Native-PUMA.command --force-replay` or `./04-Test-Canvas.command --force-replay`
- Test an optional trusted Windows Canvas controller: `./04-Test-Canvas.command --controller-url https://192.0.2.10:8765`

Completed device actions record markers under `evidence/state/` (`03-completed.marker` and `04-completed.marker`), so resuming never replays a completed phone action silently.

## Output separation

- `evidence/raw/` contains local diagnostic logs and tool output. Keep this folder local.
- `evidence/shareable/` contains `SUMMARY.md`, `evidence_report.json`, `SHA256SUMS.txt`, optional `doctor-bundle.json`, and scrubbed `logs/`. Share only this folder.
