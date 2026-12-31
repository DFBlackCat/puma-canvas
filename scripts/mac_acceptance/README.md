# PUMA Canvas macOS acceptance kit (`0.9.0-rc.4`)

This kit provides a reproducible, non-destructive workflow for diagnosing an Apple Silicon macOS host, provisioning the isolated PUMA Canvas managed Python 3.12 runtime, comparing native pinned `pumapy==7.1.0` Safari execution against Canvas execution, and exporting a sanitised evidence packet.

## Contents and stages

Every stage can be executed individually or orchestrated in order by `Start.command`.

| File | Purpose | Requires Python |
| --- | --- | --- |
| `Start.command` | Runs stages 01 to 05 in order, stops dependent stages on failure, and triggers automatic sanitised export | No |
| `01-Diagnose.command` | Records read-only host checks in pure shell before running `puma_canvas/macos_diag.py` when Python is available | No |
| `02-Provision.command` | Displays a dry-run plan, requests consent, installs the managed runtime into `~/.local/share/puma-canvas-node`, and exports a doctor bundle | Yes (CPython 3.12) |
| `03-Test-Native-PUMA.command` | Auto-discovers connected iPhones via `xcrun xctrace list devices` and executes Safari smoke outside Canvas with a `PUMA-NATIVE-` marker | Yes (managed runtime) |
| `04-Test-Canvas.command` | Runs the equivalent local Canvas comparison with a distinct `PUMA-CANVAS-` marker and optional HTTPS or loopback remote health check | Yes (managed runtime) |
| `05-Export-Evidence.command` | Scrubs identifiers and credentials using Portable Operating System Interface (POSIX) shell tools and writes shareable outputs and checksums | No |

## Quick start

1. Extract `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip` using Archive Utility or `ditto -x -k` so executable permission bits are preserved.
2. Open the extracted folder in Finder and double-click `Start.command`, or run `./Start.command` from Terminal.
3. Review the dry-run plan in stage 02 and enter `y` to authorise managed runtime installation.
4. Select your connected iPhone by number in stages 03 and 04 when prompted, then confirm before Safari opens.
5. Share only the files inside `evidence/shareable/` when reporting results.

If macOS Gatekeeper blocks a `.command` script, open System Settings > Privacy & Security and select Open Anyway, or right-click the file in Finder and select Open. Do not disable Gatekeeper, System Integrity Protection, Developer Mode checks, or Transport Layer Security (TLS) verification.

## Common options

- Resume from a later stage: `./Start.command --from-stage 3`
- Skip specific stages: `./Start.command --skip-stage 3,4`
- Repeat an already completed device test: `./03-Test-Native-PUMA.command --force-replay` or `./04-Test-Canvas.command --force-replay`
- Supply an optional remote Windows Canvas controller health target: `./04-Test-Canvas.command --controller-url https://192.0.2.10:8765`
- Store outputs in a custom folder: pass `--kit-state-dir <path>` to any script

## Privacy and output separation

- `evidence/raw/` holds local diagnostic logs, raw outcomes, and tool output. Keep this folder local and never share it directly.
- `evidence/state/` stores completion markers (`03-completed.marker` and `04-completed.marker`) so resuming never replays completed device actions without `--force-replay`.
- `evidence/shareable/` holds `SUMMARY.md`, `evidence_report.json`, `SHA256SUMS.txt`, optional `doctor-bundle.json`, scrubbed text logs under `logs/`, and a shareable archive.

Stage 05 runs with zero Python dependency and scrubs user home paths, raw iOS Universal Device Identifiers (UDIDs), 15-digit International Mobile Equipment Identity (IMEI) numbers, bearer tokens, inline credentials, Apple Team IDs, signing identities, and private local area network addresses while preserving 64-character Secure Hash Algorithm 256 (SHA-256) digests.

## Safety guarantees

- Never runs `sudo` or requests elevated privileges.
- Never modifies `SYSTEM_VERSION_COMPAT`, personal Python installations, Homebrew packages, or Xcode settings.
- Never passes `--trusted-host` or `--break-system-packages`.
- Rejects non-loopback plain HTTP controller URLs and URLs carrying embedded credentials.
- Stops dependent stages immediately when a prerequisite or execution stage fails and exports sanitised diagnostics automatically.

## Verification status

Released on 31 December 2026 as a candidate kit (`0.9.0-rc.4`). Script syntax, failure orchestration, replay prevention, and pure-shell redaction have been verified in Git Bash on Windows. Physical end-to-end execution on Apple Silicon macOS with a trusted iPhone remains required for hardware qualification.
