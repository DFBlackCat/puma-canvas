# Distributed execution and unified Journal architecture decision record

**Status:** Experimental (loopback-verified at Acceptance Ladder Level 5; macOS and iOS execution remain unverified)  
**Branch:** `feat/distributed-execution-spike`  
**Contract:** `canvas.remote-node/1`  
**Date:** 27 December 2026

## 1. Context and problem

PUMA Canvas coordinates Android experiments on a single Windows workstation. Future research requires one Canvas interface, one scenario scheduler, and one authoritative PUMA Journal spanning multiple execution hosts, specifically a Windows host controlling Android devices and a macOS host controlling iOS devices via Appium XCUITest and WebDriverAgent (WDA).

## 2. Options considered

| Dimension | Option A: Remote Appium from Windows | Option B: Portable remote execution node (selected) | Option C: Distributed Canvas instances |
| --- | --- | --- | --- |
| Upstream `pumapy==7.1.0` compatibility | Fails on simulator version lookup (`ios_driver.py:174-210` invokes local `xcrun simctl` and reads local `Info.plist`). Cannot discover USB devices (`xcrun xctrace list devices`) or control simulators (`simctl boot`, `addmedia`, `location`). | Full reuse without forking upstream `pumapy==7.1.0`. Apple tools, Appium, WDA signing, and local `Info.plist` checks stay on the macOS host. | Reuses PUMA per host, but duplicates scenario scheduling, leases, and SQLite state. |
| Security and exposure | Requires exposing unauthenticated Appium HTTP or remote ADB across the laboratory network, breaking the loopback-only model (`workbench.py:49`, `farm_service.py:3735`). | Appium and ADB remain loopback-only on each node. Only the narrow allowlisted `canvas.remote-node/1` job endpoint is exposed with Bearer authentication. | Exposes the full Canvas web server and management surface on every host. |
| Cancellation and failure handling | Local `.cancel` sentinels cannot stop a remote Appium session during a network partition. | Explicit `POST /v1/jobs/{job_id}/cancel` plus timeout escalation. Post-dispatch disconnect or exit yields `uncertain` with zero automatic retry. | Requires distributed stop coordination and cross-database reconciliation. |
| Journal ownership | Controller owns SQLite, but `action_runner.py:1937-1966` requires local `workbench.sqlite3` and `adb`. | Controller retains sole SQLite ownership. Remote nodes return structured observations and SHA-256-verified artefacts. | Introduces split-brain SQLite ownership, duplicate run identifiers, and manual merging. |
| Android regression risk | Medium, because loopback guards would need relaxation. | Very low, because `local` hosts keep the existing `_default_node_executor` unchanged. | High across scheduling, persistence, and UI polling. |

### Decision

Select **Option B: Lightweight portable remote execution node** behind a per-node executor hook in `puma_canvas/engine/scheduler.py`. The node runs as a standalone Python 3.12 standard-library process (`puma_canvas/remote_node.py`) with zero Canvas SQLite imports, zero Windows-only imports, and no fork of pinned `pumapy==7.1.0`.

## 3. Protocol and security boundaries (`canvas.remote-node/1`)

- **Endpoints:**
  - `GET /health` returns contract version, `node_id`, OS `pid`, `host_boot_id`, `platform`, `host_os`, UTC clock, and monotonic sequence count.
  - `GET /capabilities` probes local tools honestly without fabrication (`python`, `pumapy`, `node`, `appium`, `xcuitest`, `adb`, and on Darwin: `xcodebuild`, `xcode-select`, `xcrun`, `simctl` runtimes and devices, `xctrace` devices, and `security find-identity` code-signing identities).
  - `POST /v1/jobs` accepts allowlisted actions only (`synthetic.echo_observation`, `synthetic.delay`, `synthetic.write_artifact`, `synthetic.device_state`, `synthetic.controlled_failure`, `synthetic.exchange_send`, and `synthetic.exchange_observe`). Arbitrary fields (`script`, `command`, `cmd`, `shell`, `python_code`, `exec`) are rejected with HTTP 400.
  - `GET /v1/jobs/{job_id}` returns the structured result envelope and `payload_sha256`.
  - `POST /v1/jobs/{job_id}/cancel` requests cooperative cancellation.
  - `GET /v1/jobs/{job_id}/artifacts/{name}` serves files strictly by safe basename inside the job artefact directory.
- **Hardening controls:** Loopback bind by default (non-loopback bind requires both `--allow-non-loopback` and a Bearer token via `--token-env`), constant-time token comparison (`hmac.compare_digest`), 262,144-byte JSON request cap, and strict SHA-256 verification before persisting remote artefacts under `remote_evidence/` inside the controller data directory.
- **Known limits before LAN deployment:** TLS transport, mutual authentication, node revocation workflows, and live non-synthetic macOS/iOS dispatch are not yet implemented. Do not expose `remote_node.py` to untrusted networks.

## 4. Journal, forensic semantics, and clock ordering

Additive, non-destructive columns added to `journal_entries` (existing v13 rows and append-only triggers remain intact; `node_id` continues to mean scenario DAG step identifier):

- `execution_host_id`, `device_platform`, `correlation_id`
- `source_occurred_at` (preserved verbatim from the node; never overwritten)
- `controller_received_at` (stamped server-side on receipt)
- `source_monotonic_seq` (strictly monotonic per node work directory)
- `clock_offset_ms`, `clock_uncertainty_ms` (round-trip half-width estimate when measurable)
- `payload_sha256`

Guarantees enforced:

- Atomic `BEGIN IMMEDIATE` deduplication on `source_key`: identical redeliveries return the stored entry without appending duplicates to SQLite or `ledger.jsonl`; divergent `payload_sha256` values raise `ConflictError`.
- Remote nodes cannot assign `practitioner_outcome` or `truth_domain='reviewed'`. `journal_store.ingest_remote_observation()` forces `unreviewed` and `execution_reported`.
- Empty, unknown, disconnected, or timed-out remote outcomes map to `uncertain`, never `returned`.
- Sender success does not imply recipient observation: the six-step demo includes a negative control (`CORR-DROP-003`) where Alice returns `returned` while transport drops the payload and Bob records `failed`.

## 5. Known upstream `pumapy==7.1.0` iOS constraints

Inspected read-only against pinned commit `2692ddc896c624d12ea8f8c877948992375cb877`:

- `puma/apps/ios/` defines 10 iOS applications and 102 declared actions (94 `@action` methods plus eight undecorated public methods currently omitted by `action_catalog.py`). Canvas has zero live iOS execution evidence.
- `app_store.py` pins version `27.2`, while upstream `docs/setup-ios.md` references iOS `26` built-in applications.
- `action_runner.py` currently hardcodes `platform == "ios"` rejection, local `adb` preflight calls, and an Android-focused popup regex that misses `IOSAlertHandler.click_buttons` plain strings (`Allow While Using App`, `Allow Full Access`, `Allow`, `OK`). Those guards must be updated before live macOS iOS execution is enabled.
- `puma/state_graph/puma_driver.py` caches sessions globally in `__drivers` and calls `exit(1)` on `MaxRetryError`; run each remote live attempt inside an isolated child subprocess.
- `waitForIdleTimeout` expects seconds on iOS (XCUITest) versus milliseconds on Android (UiAutomator2).
- `requirements-canvas-native-win-amd64-py312.lock` is Windows x64 specific; macOS nodes require separate Darwin hash-locked dependency files.

## 6. Reproducible local two-process demo

Run the loopback cross-process demonstration (isolated temporary database, distinct OS process identifiers, negative control, restart persistence check, and SHA-256-verified `.zip` export):

```powershell
python scripts/run_distributed_demo.py
```

To inspect the resulting records in the Canvas web interface:

```powershell
python scripts/run_distributed_demo.py --data-dir .\tmp-dist-demo --serve-port 50461
```

## 7. Executable macOS setup and acceptance procedure

No physical macOS host was available during this Windows spike. Execute the following steps on an authorised laboratory Mac mini to progress beyond Level 5:

1. **Verify macOS host prerequisites (read-only):**

   ```bash
   uname -s
   sw_vers
   xcodebuild -version
   xcode-select -p
   xcrun --version
   xcrun simctl list runtimes
   xcrun simctl list devices
   xcrun xctrace list devices
   security find-identity -v -p codesigning
   ```

2. **Check Python and start the portable node (loopback first):**

   ```bash
   python3 --version
   export PUMA_NODE_TOKEN="<generated-lab-token>"
   python3 -m puma_canvas.remote_node \
     --host 127.0.0.1 \
     --port 8710 \
     --node-id mac-mini-lab-01 \
     --platform ios \
     --workdir "$HOME/puma-node-work"
   ```

3. **Register and probe from Canvas (Windows or local macOS controller):**

   Add `mac-mini-lab-01` under **Device Manager > Live operations > Hosts & nodes**, then select **Probe**. Confirm real reported status, `missing_prerequisites`, simulator runtimes, and physical device candidates from `xcrun xctrace list devices` (do not use `xcrun devicectl list devices` identifiers for Appium XCUITest).

4. **Physical iPhone signing prerequisites (when moving to Level 8):**

   - USB cable connection (Appium XCUITest requires USB rather than Wi-Fi-only pairing).
   - Developer Mode and UI Automation enabled on the dedicated test iPhone.
   - Valid `Apple Development` certificate in the login keychain, `appium:xcodeOrgId`, `appium:xcodeSigningId`, and a unique `appium:updatedWDABundleId` (free Apple IDs expire every seven days).
   - `ffmpeg` installed on the macOS host for screen recording.

## 8. Acceptance ladder status

| Level | Description | Status |
| --- | --- | --- |
| Level 0 | Architectural investigation | Complete (upstream `pumapy==7.1.0` and Canvas inspected) |
| Level 1 | Independent process | Complete (separate OS PIDs over loopback HTTP) |
| Level 2 | Unified Journal | Complete (single `scenario_run_id`, persistent SQLite, restart verified) |
| Level 3 | Distributed scenario | Complete (six-step Alice and Bob synthetic exchange with negative control) |
| Level 4 | Recovery and attribution | Complete (failure injection, dedup/conflict, clock offset, verdict strip, SHA-256 artefacts) |
| Level 5 | Portable node | Complete (pure-stdlib node, Darwin capability prober verified via parser tests) |
| Level 6 | Genuine macOS node | Not executed (no macOS host available) |
| Level 7 | iOS simulator control | Not executed (no macOS host available) |
| Level 8 | Physical iPhone control | Not executed (no macOS host or iPhone authorised) |
| Level 9 | Mixed physical execution | Not executed |
| Level 10 | Verified cross-platform dataset | Not executed |
