# Changelog

## `0.1.0-alpha.1` — Experimental Alpha (`2026-12-14`)

### Bug fixes

- **Prevented silent parameter loss on Apply (P0):** Updated `ui/canvas.js`, `blueprints.py`, `scenario_engine.py`, and `action_catalog.py` so opening and applying a configuration card preserves unrecognised action inputs (`node.inputs`), session inputs (`session_inputs`), blueprint parameters (`param_values`), nested blueprint step parameters, and Magic Variable bindings with their original JSON types and structure.
- Added a compact **Unavailable parameters** section in affected configuration cards showing the parameter name, preserved value (with existing sensitive-value redaction), explanation, and explicit confirmation-gated removal, while keeping backend compatibility validation fail-closed for incompatible actions.

### Practitioner review and usability improvements

- Added **Intended activity** summaries and absolute execution timing (`DD/MM/YYYY HH:mm:ss` with explicit timezone and timestamp provenance) in the Execution Inspector and evidence exports, sourced strictly from preserved executed scenario revisions and recorded attempt inputs.
- Removed inappropriate platform and origin filter controls from the Blueprints library tab while retaining them in the Actions tab and preserving underlying platform compatibility metadata.

## `0.1.0-alpha.0` — Experimental Alpha (`2026-12-14`)

### Packaging, launchers, and documentation

- Added dedicated **Normal practitioner mode** (`Start-PUMA-Canvas.ps1`, port `8642`, `--native-only`, `native-data`) and isolated **Demonstration mode** (`Start-PUMA-Canvas-Demo.ps1`, port `8643`, `--native-only --preview`, `demo-data` seeded with synthetic `[SIMULATION]` Native fixtures via `preview_seed.ensure_native_demo_db()`).
- Updated `Start-PUMA-Canvas-Native.ps1` with `-Live` and `-Mode` parameters while retaining Demonstration mode as the safe default when run without arguments.
- Updated `Install-PUMA-Canvas-Native.ps1` to support destination paths with spaces, offline (`-PumaBundle`, `-Wheelhouse`) or verified `-Online` NFI PUMA `7.1.0` installation, and archive (`-CanvasArchive`) or extracted directory (`-CanvasDir`) sources.
- Added the toolbar **Device execution disabled** badge in Demonstration mode and the **About & compatibility** dialogue displaying Canvas version, Native PUMA pin, active mode, tested platform scope, and known limitations.
- Updated `New-PUMA-Canvas-NativeArchive.ps1` to assemble clean, sanitised recipient ZIP archives from a pinned commit.
- Licensed PUMA Canvas under `EUPL-1.2` (`LICENSE`, `Copyright (c) 2026 DFBlackCat`) and published complete British English documentation (`README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `KNOWN_LIMITATIONS.md`, `TROUBLESHOOTING.md`, `CONTRIBUTING.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`).

### Product safeguards

- Added visible unsaved-state indicators (**Save •**, browser tab `• ` prefix), `Ctrl+S` / `Cmd+S` save interception, `beforeunload` warning, Save / Discard / Cancel prompts across scenario switches, and `#node-card` unapplied-edit protection.
- Preserved unsaved device-profile edits across workspace reloads and added inline confirmations before clearing the canvas or deleting accounts, recipients, or personas.
- Disabled unsupported control-flow blocks (**Loop**, **Condition**, **Parallel**), blocked mixed physical-and-synthetic workflows fail-closed, enforced Native-only pack restrictions, and restored nested popover focus on `Escape`.

### Execution history and recorder-independent exports

- Added persistent cross-scenario **Runs** execution history that survives restarts and edits or deletions of the original scenario.
- Added read-only historical scenario inspection, deferred practitioner review completion, scenario duplication from preserved revisions, and recorder-independent exports (`CSV`, formula-neutralised `XLSX`, `JSONL`, `JSON` manifest, individual native artefacts, and `.zip` packages with `SHA256SUMS.txt`).

### Forensic integrity and attribution

- Enforced strict run-selection isolation (`run_ids: []` and malformed payloads return `HTTP 400`).
- Added explicit synthetic attribution (`[SIMULATION]` / `is_synthetic_simulation`) across JSON, XLSX, and ZIP manifests.
- Preserved earlier repetition failures, practitioner rejections, and partial evidence on exceptions.
- Separated `Returned`, `Confirmed`, `Rejected`, and `Independently verified` semantics and protected recording and manual evidence directories.
