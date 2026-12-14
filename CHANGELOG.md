# Changelog

## `0.1.0-alpha.0` — Experimental Alpha Publication Release Candidate (2026-12-14)

### Stage 4 — Cold-Start Packaging, Launchers & Documentation
- Added dedicated **Normal practitioner mode** (`Start-PUMA-Canvas.ps1`, port `8642`, `--native-only`, `native-data`) and isolated **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1`, port `8643`, `--native-only --preview`, `demo-data` with synthetic `[SIMULATION]` Native fixtures via `preview_seed.ensure_native_demo_db()`).
- Updated `Start-PUMA-Canvas-Native.ps1` with `-Live` / `-Mode` while keeping preview as the safe default when invoked without arguments.
- Updated `Install-PUMA-Canvas-Native.ps1` to support paths with spaces, offline (`-PumaBundle`, `-Wheelhouse`) or verified `-Online` NFI PUMA `7.1.0` installation, and archive (`-CanvasArchive`) or extracted directory (`-CanvasDir`) inputs.
- Added subtle toolbar **`Device execution disabled`** badge when preview mode is active and **About & compatibility** modal exposing Canvas version, Native PUMA pin, active mode, supported platforms, and known limitations.
- Updated `New-PUMA-Canvas-NativeArchive.ps1` and produced sanitised British English recipient documentation (`README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `KNOWN_LIMITATIONS.md`, `TROUBLESHOOTING.md`, `CONTRIBUTING.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `LICENSE` under `EUPL-1.2`).

### Stage 3 — Essential Product Safeguards (`PC-005` / `PC-007`)
- Visible dirty indicator (`Save •`, document title `• ` prefix), `Ctrl+S` / `Cmd+S` save handler, `beforeunload` browser prompt, Save / Discard / Cancel guard across scenario switches, and `#node-card` unapplied-edit protection bar.
- Device profile unsaved-edit preservation across workspace reloads and inline deletion confirmations for Clearing the canvas, Accounts, Recipients, and Personas.
- Disabled unsupported control-flow chips (`Loop`, `Condition`, `Parallel`), fail-closed blocking of mixed physical + synthetic workflows, explicit Native-only restrictions, and nested popover `Escape` focus restoration.

### Stage 2 — Execution History & Recorder-Independent Exports
- Always-accessible cross-scenario `Runs` execution history persisting across restarts and scenario edits/deletions.
- Read-only historical scenario inspection, pending review completion, scenario duplication from preserved revisions, and recorder-independent exports (`CSV`, `XLSX`, `JSONL`, `JSON`, `ZIP` with `SHA256SUMS.txt`, individual native artefacts).

### Stage 1 — Forensic Integrity & Attribution Corrections
- Strict run selection isolation (`run_ids: []` / malformed payloads return `HTTP 400`), synthetic attribution across JSON/XLSX/ZIP manifests, preservation of earlier repetition failures and practitioner rejections, partial-evidence retention on exceptions, distinct `Returned` / `Confirmed` / `Rejected` / `Independently verified` semantics, and protected recording/manual evidence preservation directories.
