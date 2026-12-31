# Operation PARITY Gate I independent assurance review (`0.9.0-rc.5`)

Review date: 31 December 2026
Reviewer role: Fresh zero-authoring independent assurance reviewer (Gate I)
Target branch: `feat/parity-0.9.0-rc5`
Target commit: `16702cc3114030e97a5e26e3b07b31c61258e92f`
Baseline commit: `cb0be0c1a1bc09d79a8c272966c8bd0ffa078b1a`
Reviewed commits: `5023b13`, `e465181`, `f992bca`, and `16702cc`
Pinned upstream source: `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`)
Source archive: `PUMA-Canvas-0.9.0-rc.5-Source-16702cc31140.zip` (`SHA-256 ec8128db1eb631fae5e3beabb683af254272b5b7f6187cbb14fddbe07ac42dc1`)
Source manifest: `PUMA-Canvas-0.9.0-rc.5-Source-16702cc31140.zip.manifest.json` (`SHA-256 054dcf8b14a087cd450dbf4e7639bd0cfe6de74d835fe82331e1a6132ff28781`)

## Formal verdict

**Verdict: `CHANGES-REQUESTED` (Gate I)**

Release candidate `0.9.0-rc.5` (`preliminary_v1_candidate`) demonstrates strong core parity engineering, clean scope control against pinned `pumapy==7.1.0`, sound HTML escaping and CSV formula neutralisation, zero hidden user-facing inventory exclusions, and passing offline/double verification suites. However, this independent review identified zero Critical findings, zero High findings, three Medium findings, and four Low findings.

Remediate the three Medium findings (`PAR-M01`, `PAR-M02`, and `PAR-M03`) before advancing to Gate J physical execution or sharing the Git branch externally:

- **`PAR-M01` (Medium):** Conservative forensic location-reset status (`residual_location_state_possible`) can flip prematurely to `False` on Android emulators, on partial `cleanup_evidence` dictionaries containing `verified: True`, and when `is_route_finished()` is unavailable.
- **`PAR-M02` (Medium):** On Windows, `_terminate_owned_child()` terminates only the virtual-environment launcher process handle (`self._proc`) rather than the authenticated grandchild worker PID (`self._worker_pid`).
- **`PAR-M03` (Medium):** Three committed test modules under `tests/` contain hardcoded developer staging paths, a developer artefacts path, and a personal Windows user-profile path with an internal session UUID, violating repository privacy and hygiene rules in `AGENTS.md` section 3.

**General availability (GA) status:** **Blocked.** Independently of Gate I remediation, `0.9.0-rc.5` remains a Release Candidate (`preliminary_v1_candidate`) and must not be marked physically accepted or GA until Gate J is executed on dedicated Apple Silicon macOS, iPhone, and Android test hardware and recorded with sanitised evidence.

## Scope, commit hygiene, and archive verification

| Check | Result | Evidence |
| --- | --- | --- |
| Working tree cleanliness | Pass | `git status --short` returned empty output on `16702cc3114030e97a5e26e3b07b31c61258e92f` |
| Commit series scope | Pass | `git diff --stat cb0be0c..16702cc` spans 55 files (41,577 insertions, 258 deletions) across `5023b13`, `e465181`, `f992bca`, and `16702cc` |
| Prior RC preservation | Pass | `refs/remotes/origin/rc/puma-canvas-0.9.0-rc4` resolves to `3e24fd0e358b1cfa8b3903b236f14af057b85be3` |
| Pinned upstream `puma/` immutability | Pass | Zero files under `puma/` appear in `git diff --name-only cb0be0c..16702cc`; read-only upstream checkout sits at `2692ddc896c624d12ea8f8c877948992375cb877` with clean status |
| Scope freeze (no synthetic or remote expansion) | Pass | Diff scan confirmed zero SYN, SYNOD, persona-generation, synthetic-dataset, or remote-orchestration feature additions |
| Diff privacy and hygiene scan | Fail (`PAR-M03`) | Five hardcoded developer or personal filesystem path literals detected across three committed `tests/test_parity_*.py` files; zero private LAN IP addresses, credentials, or private keys found (three `10.3.183.x` matches were Google Camera version strings) |
| Release archive and manifest SHA-256 | Pass | Both computed SHA-256 digests match expected values byte for byte |
| Release archive entry audit | Pass | Archive contains 415 entries including all seven `docs/parity/` artefacts, `puma_canvas/engine/persistent_session_worker.py`, `puma_canvas/parity/*`, and `scripts/generate_pumapy_parity_audit.py`; `tests/test_parity_*` files are excluded from the archive |
| Installer `-ReviewOnly` verification | Pass | `Install-PUMA-Canvas-Native.ps1 -ReviewOnly` exited `0` with `canvas_archive_sha256_matched: true`, `source_manifest_sha256_verified: true`, `expected_puma_version: "7.1.0"`, `expected_puma_revision: "2692ddc896c624d12ea8f8c877948992375cb877"`, `qualification: "not_performed"`, and `active_profile_changed: false` |
| Release-candidate labelling honesty | Pass | `VERSION` (`0.9.0-rc.5`), `pyproject.toml` (`0.9.0rc5`), `README.md`, `KNOWN_LIMITATIONS.md`, `docs/release-notes.md`, `docs/parity/PRACTITIONER_PARITY_SUMMARY.md`, and `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md` consistently label `0.9.0-rc.5` as a release candidate pending Gate J |

## Findings register

| Finding ID | Severity | Area | Location | Summary |
| --- | --- | --- | --- | --- |
| `PAR-M01` | Medium | Forensic and lifecycle integrity | `journal_store.py:1070-1079`, `action_runner.py:2275-2314`, `puma_canvas/engine/persistent_session_worker.py:503-566` | `residual_location_state_possible` flips prematurely to `False` on Android emulators, on generic `verified: True` cleanup dictionaries, and when `is_route_finished()` is unavailable |
| `PAR-M02` | Medium | Worker lifecycle on Windows | `puma_canvas/engine/persistent_session_worker.py:789-795`, `958-979` | `_terminate_owned_child()` kills only the launcher stub handle (`self._proc`) instead of terminating the authenticated grandchild worker PID (`self._worker_pid`) |
| `PAR-M03` | Medium | Privacy, hygiene, and test portability | `tests/test_parity_browser_e2e.py:52-55`, `tests/test_parity_contracts.py:44`, `100`, `tests/test_parity_packaging_and_stability.py:43-44` | Personal Windows user-profile path with internal session UUID, developer staging paths, and developer artefacts path are committed in test files; `test_parity_contracts.py` falls back to the staging path even when `PUMA_RESEARCH_ROOT=""` |
| `PAR-L01` | Low | Path validation hardening | `action_catalog.py:1681-1685`, `action_runner.py:882-905` | Preflight `validate_steps()` accepts `..` segments in `gpx_file`; live validation omits base-directory containment, symlink target checks, and a file-size ceiling |
| `PAR-L02` | Low | Journal amendment hydration | `journal_store.py:5079-5080` | `_hydrate_with_amendments()` drops amended `residual_location_state_possible` updates when `cleanup_evidence` is omitted from the amendment |
| `PAR-L03` | Low | Worker allowlist and locking | `puma_canvas/engine/persistent_session_worker.py:217-240`, `298`, `1149-1154` | App worker module check verifies only `mod_name.startswith("puma.")` rather than an explicit class allowlist; out-of-band `cancel` calls `_validate_and_bind()` without holding `self._lock` |
| `PAR-L04` | Low | Documentation, CSV ordering, and copy | `README.md:198`, `docs/parity/PUMAPY_WORKFLOW_MATRIX.csv`, `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md:20`, `scripts/mac_launch_rc4.sh:20`, `export.py:4312-4314`, `tests/test_parity_packaging_and_stability.py:323`, `action_runner.py:2873-2900`, `ui/modules/journal-workspace.js:151`, `207` | Test file count drift (`85` documented versus `87` present), pre-fix statuses retained in workflow CSV, shared default RC4 macOS data profile, mid-row CSV column insertion, stale skip wording, omitted required-speed check inside `_native_parameter_bounds_error`, and em dashes in two UI alert strings |

### Detailed findings and executed counterexamples

#### `PAR-M01` (Medium): Premature clearance of `residual_location_state_possible` and unverified `location_reset_confirmed`

- **Locations:** `journal_store.py:1070-1079`, `action_runner.py:2275-2314`, and `puma_canvas/engine/persistent_session_worker.py:503-566`.
- **Executed counterexamples:**
  1. Calling `journal_store._normalise_location_provenance(app_id="device_location", action_id="stop_route", diagnostics={"driver_lifecycle": {"location_reset_verified": True, "independent_cleanup_verified": False}}, row_data={"device_environment": "virtual"})` returned `simulated_location=True` and **`residual_location_state_possible=False`**. Line 1073 (`or cleanup_ev.get("location_reset_verified") is True`) matches before line 1078 (`elif isinstance(dl, dict) and dl.get("independent_cleanup_verified") is False:`), so the conservative branch is unreachable whenever `location_reset_verified` is `True`.
  2. Calling `journal_store._normalise_location_provenance(app_id="device_location", action_id="set_location", diagnostics={"cleanup_evidence": {"verified": True, "location_reset_attempted": False, "location_reset_confirmed": False}})` returned **`residual_location_state_possible=False`**, despite explicit evidence that reset was neither attempted nor confirmed.
  3. Calling `journal_store._normalise_location_provenance(app_id="device_location", action_id="stop_route", diagnostics={"cleanup_evidence": {"location_reset_attempted": True, "location_reset_confirmed": True, "note": "emulator retains"}})` returned **`residual_location_state_possible=False`**.
- **Source-verified upstream mismatch:** Upstream `puma/utils/route_simulator.py:147-152` documents that `is_route_finished()` returns `True` whenever `_next_locations` is empty, including when a route finishes naturally while leaving the device at the final spoofed coordinates. In addition:
  - `action_runner.py:2275` and `2299` initialise `_fin_ok = True`, so missing or uncallable `is_route_finished()` still reports `location_reset_verified = True` and `location_reset_confirmed = True`.
  - `action_runner.py:2077` appends `_EMULATOR_RESET_CAVEAT` on Android emulators without preventing `_reset_verified = True`.
  - `puma_canvas/engine/persistent_session_worker.py:548-555` sets `location_reset_confirmed = True` and `residual = False` after `reset_location()` even when `is_route_finished()` returns `None` and even on Android emulators.
  - `puma_canvas/engine/persistent_session_worker.py:506-526` invokes `stop_fn()` without `reset_location=True` when an app's `stop_route` signature omits `reset_location`, yet still sets `location_reset_confirmed = True` if `is_route_finished()` returns `True`.
- **Impact:** Physical travel is never claimed (`physical_travel_claim` stays `False`), and the worker `note` honestly states confirmation is driver-side rather than physical GPS verification. Nevertheless, flipping `residual_location_state_possible` to `False` suppresses residual-state warnings precisely when emulators or incomplete cleanup objects require operator verification.
- **Recommended fix:** Remove the broad `cleanup_ev.get("verified") is True` alias in `journal_store.py:1072`; evaluate `independent_cleanup_verified is False` and emulator environment indicators before clearing `residual_location_state_possible`; default `_fin_ok` to `False` when `is_route_finished()` is unavailable; and keep `residual_location_state_possible = True` unconditionally for Android emulators until an operator verifies reset externally. Require explicit `reset_location` execution (not merely `stop_fn()` lacking that argument) before setting `location_reset_confirmed = True`.

#### `PAR-M02` (Medium): Windows trampoline launcher PID vs grandchild worker PID on forced termination

- **Location:** `puma_canvas/engine/persistent_session_worker.py:789-795` and `958-979`.
- **Evidence:** Lines 790–791 explicitly acknowledge that a Windows virtual-environment `python.exe` can act as a trampoline stub whose `Popen.pid` differs from the child worker's `os.getpid()`, and the client locks onto the authenticated `self._worker_pid` during handshake. However, `_terminate_owned_child()` calls only `proc.terminate()` and `proc.kill()` on `self._proc`.
- **Impact:** On IPC timeout, malformed IPC, or an unresponsive `cancel` during `wait_until_route_finished`, terminating the stub handle on Windows does not guarantee termination of the grandchild Python worker holding the Appium session and daemon `RouteSimulator` threads, creating orphan-process and lingering-spoofing risk.
- **Recommended fix:** On Windows, assign spawned worker subprocesses to a kill-on-close Job Object (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`), or terminate only the verified process tree rooted at `self._proc.pid` matching the handshake-recorded `self._worker_pid` and creation time (never killing by process name). On POSIX, use `start_new_session=True` and terminate the dedicated process group.

#### `PAR-M03` (Medium): Committed personal and developer filesystem paths in test modules (`AGENTS.md` section 3)

- **Locations:**
  - `tests/test_parity_browser_e2e.py:52-55` (embeds a developer staging root path and a personal Windows user-profile path containing an internal session UUID as `DEFAULT_SCREENSHOT_DIR`).
  - `tests/test_parity_contracts.py:44` and `100` (embeds a developer staging root path as `DEFAULT_STAGING_ROOT` and unconditionally appends it to candidate roots).
  - `tests/test_parity_packaging_and_stability.py:43-44` (embeds a developer staging root path and a developer artefacts directory path).
- **Executed evidence:**
  - `tests/test_parity_browser_e2e.py:469` writes screenshots to `DEFAULT_SCREENSHOT_DIR` whenever `PUMA_PARITY_SCREENSHOT_DIR` is unset.
  - Running `tests.test_parity_contracts` with `PUMA_RESEARCH_ROOT=""` still located the pinned checkout through `DEFAULT_STAGING_ROOT` at line 100 and ran all 13 tests instead of exercising a detached environment without a local staging directory.
  - Inspection of the 415-entry recipient archive verified that none of `tests/test_parity_*` are shipped in the release ZIP; the exposure affects the committed Git branch and external portability only.
- **Recommended fix:** Delete all personal user-profile paths, session UUIDs, and developer staging or artefacts path literals from all three test files. Read optional roots exclusively from environment variables (`PUMA_RESEARCH_ROOT`, `PUMA_PARITY_ARTIFACTS_DIR`, and `PUMA_PARITY_SCREENSHOT_DIR`), default screenshot output to a `tempfile.TemporaryDirectory()`, and call `self.skipTest(...)` cleanly when an optional directory variable is unset.

#### `PAR-L01` (Low): `gpx_file` preflight traversal check and live path containment hardening

- **Locations:** `action_catalog.py:1681-1685` and `action_runner.py:882-905`.
- **Executed counterexample:** `action_catalog.validate_steps(defs["device_location"], [{"action": "start_route_with_gpx", "inputs": {"gpx_file": "../../etc/evil.gpx", "speed": "10"}}], allow_vars=False)` returned `ACCEPTED: {'gpx_file': '../../etc/evil.gpx', 'speed': 10}`. Live validation (`_validate_live_gpx_file`) does reject `..` segments, non-`.gpx` extensions, missing files, and non-files, and `Path.exists()` safely returned `False` for embedded NUL bytes on Python 3.12/3.13 in our test.
- **Gap:** `_validate_live_gpx_file()` permits any host-readable absolute `.gpx` path, does not reject symlinks whose resolved target lacks a `.gpx` suffix, and applies no file-size cap before `gpxpy.parse()`.
- **Recommended fix:** Reject `..` segments and NUL bytes inside `action_catalog.py` preflight validation; in `_validate_live_gpx_file()`, resolve symlinks via `Path.resolve(strict=True)`, reject non-`.gpx` targets or symlinks if disallowed, enforce a maximum byte size before parsing, and consider an optional allowlisted routes directory.

#### `PAR-L02` (Low): `residual_location_state_possible` amendment hydration condition

- **Location:** `journal_store.py:5079-5080`.
- **Evidence:** `amend_entry()` (`journal_store.py:4002-4003`) records an explicit `residual_location_state_possible` update onto the amendment row even when `cleanup_evidence` is absent, yet `_hydrate_with_amendments()` copies `latest["residual_location_state_possible"]` only when `am_lp.get("cleanup_evidence") is not None`.
- **Recommended fix:** Propagate `latest["residual_location_state_possible"]` whenever the amendment row explicitly provides a non-`None` boolean value.

#### `PAR-L03` (Low): Worker app-module allowlist and out-of-band `cancel` locking

- **Locations:** `puma_canvas/engine/persistent_session_worker.py:217-240`, `298`, and `1149-1154`.
- **Evidence:** Driver capabilities restrict `mod_name` to three explicit driver modules (lines 292–296), whereas app capabilities check only `mod_name.startswith("puma.")` (line 298). Separately, `run_stdio_worker()` dispatches `cmd == "cancel"` on the stdin reader thread while the main thread executes `handle_command()` for other commands; `_validate_and_bind()` reads and initialises `self._binding` without holding `self._lock`.
- **Recommended fix:** Protect `_validate_and_bind()` with `self._lock` and verify app `(mod_name, cls_name)` pairs against an explicit allowlist derived from `action_catalog`.

#### `PAR-L04` (Low): Documentation drift, CSV column ordering, and minor copy details

- `README.md:198` reports `85` `tests/test_*.py` files; actual count on `16702cc` is `87`.
- `docs/parity/PUMAPY_WORKFLOW_MATRIX.csv` preserves pre-fix `cb0be0c` statuses (`exposed_partial`, `missing_from_catalog`, `missing_from_runner`, and `canvas_preset_id=None`), while `docs/parity/PUMAPY_API_INVENTORY.json` records post-fix `0.9.0-rc.5` coverage (`207/207`). Document clearly at the top of the gap register or README parity section that the workflow CSV is a pre-fix baseline snapshot.
- `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md:20` states `isolated data directory active`, while `scripts/mac_launch_rc4.sh:20` defaults to `../canvas-rc4-data`. Operators running `0.9.0-rc.5` on macOS after RC4 must pass `--data-dir` explicitly to isolate RC5 from RC4.
- `export.py:4312-4314` inserts `Simulated Location`, `Simulated Location Label`, `Residual Location State Possible`, and `Location Provenance` before `Origin`, `Truth Domain`, `Expected Artefact`, `Media Descriptor`, and `Retracted` instead of appending them as trailing columns. Header-keyed readers are unaffected; positional CSV readers would shift.
- `tests/test_parity_packaging_and_stability.py:323` contains a stale drafting skip message referencing `(Wave 5 will run with archive present)`.
- `action_runner.py:2873-2900` (`_native_parameter_bounds_error`) returns `""` when `ios_apple_maps.start_route` omits required `speed` (the omission is still safely blocked by `_bind_action_signature()` before dispatch).
- `ui/modules/journal-workspace.js:151` and `207` contain em dashes inside residual-location warning copy; replacing them with colons or commas aligns UI prose with `AGENTS.md` section 3 style.

## Inventory integrity and upstream contract spot-checks

### Non-eligible denominator audit (`docs/parity/PUMAPY_API_INVENTORY.json`)

All 578 raw operations were accounted for and challenged directly against pinned `pumapy==7.1.0` sources:

| Denominator class | Count | Disposition | Independent audit conclusion |
| --- | ---: | --- | --- |
| `eligible_app_action` | 184 | `covered` (`exposed_complete`) | Verified; includes all eight newly exposed undecorated iOS public methods |
| `eligible_verification_predicate` | 14 | `covered` (`exposed_complete`) | Verified |
| `eligible_driver_location_route` | 9 | `covered` (`exposed_complete`) | Verified (`device_location` and `ios_device_location`) |
| `eligible_constructor_option` | 21 | `covered` (`exposed_complete`) | Verified separately from the 207 operation denominator |
| `alias_deduplicated` | 35 | `alias_traced` | Verified (`telegram_web` aliases `telegram`; platform driver entries alias `PumaDriver`) |
| `private_backing_deduplicated` | 4 | `alias_traced` | Verified (`settings._set_brightness`, `settings._set_screen_timeout`, `slack._send_picture`, and `slack._get_messages` back public wrappers) |
| `legacy_deprecated_excluded` | 50 | `deferred_legacy` | Verified (`WhatsAppCommon`: 29, `AndroidAppiumActions`: 16, `WhatsappBusinessActions`: 5; deprecated since PUMA 3.0.0) |
| `driver_plumbing_excluded` | 63 | `internal_non_user_facing` | Verified; includes `execute_script` (correctly excluded), raw UI gestures, keycodes, XPath queries, and recording hooks |
| `framework_internal_excluded` | 195 | `internal_non_user_facing` | Verified; inspected all `puma/apps/` rows (`State` validators, popup handlers, locators, `Message.sent_by_me`, `GooglePlayStore.is_supported_version`, and `WhatsApp.open_more_options`, which only clicks `HAMBURGER_MENU`) |
| `unsafe_or_dev_only_excluded` | 3 | `internal_non_user_facing` | Verified (`TemplateApp.action_1`, `supported_version`, and `show_elements_as_picture_popups`) |

**Conclusion:** Zero genuinely user-facing upstream actions were hidden inside excluded or deferred buckets to inflate the `207/207` eligible parity denominator.

### Upstream contract and security verification

| Operation or control | Upstream `pumapy==7.1.0` reference | Independent verification outcome |
| --- | --- | --- |
| `ios_apple_maps.start_route` | `apple_maps.py:23-27`, `164-200` | Pass: `speed` requires `integer >= 0` (`30.5` and `True` rejected); `TRANSIT` rejected; `CAR`, `WALK`, and `BIKE` accepted |
| `google_maps.start_route` | `google_maps.py:11-24`, `156-182` | Pass: `speed` accepts `float >= 0.0` (`30.5` accepted, `-5` rejected); `TRANSIT` rejected (`CAR` and `BIKE` only) |
| `open_camera.take_picture` and `take_video` | `open_camera.py:46-80` | Pass: `zoom_amount` enforces `0.0–1.0` slider contract (`0.0`, `0.5`, and `1.0` accepted; `-0.1`, `1.5`, and `NaN` rejected); summary renders `at zoom 0.7` |
| `google_camera.take_picture` and `record_video` | `google_camera.py:98-135` | Pass: omitted and `None` `front_camera` preserve current camera (`Take a photo using the current camera`); `duration` requires `integer >= 1` (`-3`, `0`, and `True` rejected) |
| `telegram.create_group` (`auto_delete`) | `telegram.py:298-318` | Pass: accepts `{1, 2, 3}` only (`0`, `999`, `True`, and `1.0` rejected) |
| `telegram.send_live_location` (`duration_option`) | `telegram.py:258-282` | Pass: accepts positive integer (`99`) and non-empty label (`"15 min"`); rejects `0`, whitespace, `True`, and `1.5` |
| `telegram.send_media_from_gallery` (`media_index`, `folder`) | `telegram.py:156-206` | Pass: accepts `media_index=1` and bare `folder="Camera"`; rejects `0`, `[]`, `True`, `1.5`, and `folder="0"` |
| `snapchat.send_snap` | `snapchat.py:237-253` | Pass: rejects empty target (`{}`) and simultaneous `my_story=true` with `public_story=true` |
| `whatsapp.send_broadcast` and `create_group` | `whatsapp.py:212-265` | Pass: `send_broadcast` enforces `min_items=2`; `create_group` and `group_exists` accept `str_or_str_list`; `implicit_wait >= 0` enforced across Android and iOS |
| `ios_app_store.uninstall_app` and `ios_whatsapp` undecorated methods | `app_store.py:305`, `whatsapp.py:1029`, `1185`, `1211`, `1220` | Pass: all exposed; `answer_call` and `decline_call` enforce `timeout >= 0`; `group_exists` enforces `str_or_str_list` |
| `device_location` and `ios_device_location` | `puma_driver.py:737-850`, `route_simulator.py:100-152` | Pass with minor delta: `speed=0`, `variance_absolute >= 0`, `variance_relative 0.0–1.0`, and `timeout > 0` match upstream; Canvas enforces `>= 2` waypoints on `start_route_with_points` while upstream accepts `>= 1` (stricter, reasonable for routes) |
| `export.py` HTML escaping (XSS) | `export.py:5661-6060` | Pass: injected `<script>`, `<img onerror>`, `<svg onload>`, and `<b>` payloads across `id`, `simulated_location_label`, `planned_source`, `observed_driver_status`, and `cleanup_evidence` were all escaped (`False` for raw unescaped presence in rendered HTML) |
| `export.py` CSV formula injection | `export.py:501-528`, `4312-4376` | Pass: `=CMD|...`, `+1+1`, `-2+3`, `@SUM(A1:A2)`, and `\t=1+1` were all prefixed with `'` |
| `export.py` `xlsxwriter` fallback | `export.py:579-810` | Pass: disables `strings_to_formulas`, `strings_to_urls`, and `strings_to_numbers`; covered by `test_excel_independent_exports_and_xlsxwriter_fallback_without_openpyxl` |
| `ui/` XSS safety | `ui/modules/action-catalogue.js`, `journal-workspace.js`, `node-editor.js` | Pass: all newly rendered dynamic fields in `innerHTML` pass through `esc(...)` |
| Arbitrary method / shell / script execution | `action_runner.py:925-946`, `1037-1038`, `1353-1354` | Pass: `_DriverCapabilityApp` and `_bind_action_signature()` restrict driver calls strictly to `ALLOWLISTED_DRIVER_LOCATION_METHODS` |
| `docs/bridge/IOS_ACTION_MATRIX.csv` | 111 rows | Pass: all 111 rows show `signature_bind_ok=true`, `double_dispatch_status=ok_inert_double`, and `physically_observed=false` |

## Independently executed verification suites

All commands were executed with the configured Windows development virtual-environment interpreter (never bare `python`), `PUMA_MAP_OFFLINE=1`, and `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`.

| Command or suite | `PUMA_RESEARCH_ROOT` | Result | Duration | Notes |
| --- | --- | --- | ---: | --- |
| `scripts/generate_pumapy_parity_audit.py --check` | Staged pinned root | Exit `0` | Not recorded | `total_failures: 0`, `unresolved_entries: 0` |
| `tests.test_parity_inventory_gate` | Staged pinned root | `Ran 11 tests`, `OK (skipped=1)` | 6.700 s | `test_strict_gate_flags_unresolved_pre_fix_gaps` skipped because all gaps are resolved |
| `tests.test_parity_contracts` | Staged pinned root | `Ran 13 tests`, `OK` | 10.867 s | Exit `0` |
| `tests.test_parity_route_lifecycle` | Staged pinned root | `Ran 7 tests`, `OK` | 5.765 s | Exit `0` |
| `tests.test_parity_packaging_and_stability` | Staged pinned root | `Ran 4 tests`, `OK` | 13.523 s | Exit `0`; exercised extracted release archive and `xlsxwriter` fallback |
| `tests.test_parity_browser_e2e` | Staged pinned root | `Ran 1 test`, `OK` | 45.078 s | Exit `0`; real Chromium E2E at 1366 by 768 |
| `tests.test_ios_action_matrix` | Staged pinned root | `Ran 3 tests`, `OK` | 8.591 s | Exit `0`; all 111 rows checked |
| `tests.test_docs_integrity` | Staged pinned root | `Ran 10 tests`, `OK` | 0.247 s | Exit `0` |
| `tests.test_parity_contracts` | `""` (empty string) | `Ran 13 tests`, `OK` | 11.170 s | Caveat (`PAR-M03`): silently fell back to hardcoded `DEFAULT_STAGING_ROOT` inside `test_parity_contracts.py:100` |
| `node --check` on six modified UI JS files | Not applicable | 6 of 6 passed | Not recorded | Zero syntax errors |
| `py_compile` on 24 modified Python files | Not applicable | 24 of 24 passed | Not recorded | Zero compilation errors |
| `Install-PUMA-Canvas-Native.ps1 -ReviewOnly` | Not applicable | Exit `0` | Not recorded | Verified archive SHA-256, manifest SHA-256, pinned commit, and read-only behaviour |

Total executed unit-test runs across the primary pass: 49 tests executed (48 passed, one expected skip, zero failures, zero errors).

## Foundation gate scoring (A–J)

| Gate | Scope | Score | Rationale |
| --- | --- | --- | --- |
| A | Baseline and upstream pin | `PASS` | Clean branch from `cb0be0c`, RC4 preserved at `3e24fd0`, zero edits under pinned `puma/` (`2692ddc896c624d12ea8f8c877948992375cb877`), deterministic archive and manifest verified |
| B | Runtime and host tooling | `PASS` | Windows dev venv, `node --check` (6 of 6), `py_compile` (24 of 24), and `Install-PUMA-Canvas-Native.ps1 -ReviewOnly` all passed offline; macOS helper default data directory noted under `PAR-L04` |
| C | Capability and contract qualification | `PASS-WITH-NOTES` | 207 of 207 eligible `pumapy==7.1.0` operations verified with zero hidden exclusions; minor `gpx_file` preflight and `start_route` bounds notes recorded (`PAR-L01`, `PAR-L04`) |
| D | Native execution layer | `PASS-WITH-NOTES` | Thin allowlisted `_DriverCapabilityApp`, `_bind_action_signature()`, and parameter guards verified against doubles; Windows grandchild termination gap (`PAR-M02`) and emulator reset flags (`PAR-M01`) require remediation |
| E | Canvas execution and UI layer | `PASS-WITH-NOTES` | Persistent run dispatcher, Chromium E2E, **More options** drawer, zoom slider, tri-state toggles, follow-on chips, and Journal simulated-location badges passed offline; two UI em dashes noted (`PAR-L04`) |
| F | Remote execution | `UNCHANGED-OUT-OF-SCOPE` | Reported separately; Operation PARITY adds zero remote-orchestration capabilities |
| G | Forensic assurance and exports | `CHANGES-REQUESTED` | HTML escaping, CSV formula neutralisation, `xlsxwriter` fallback, and `physical_travel_claim: false` passed; `PAR-M01` (premature `residual_location_state_possible=False` on emulators and generic `verified: True` dicts) and `PAR-L02` (amendment hydration) must be fixed |
| H | Practitioner onboarding and documentation | `PASS-WITH-NOTES` | `PRACTITIONER_PARITY_SUMMARY.md`, `PHYSICAL_ACCEPTANCE_CARD.md`, and `UPSTREAM_RELEASE_DELTA.md` are honest and well-scoped, with `test_docs_integrity` passing 10 of 10; `PAR-L04` records minor count and baseline-note drift |
| I | Independent assurance review | `CHANGES-REQUESTED` | Zero Critical, zero High, three Medium (`PAR-M01`, `PAR-M02`, `PAR-M03`), and four Low findings (`PAR-L01`–`PAR-L04`); re-review affected fixes once remediated |
| J | Physical acceptance on dedicated hardware | `BLOCKED-HARDWARE` | Pending dedicated Apple Silicon Mac with iPhone and dedicated Android device execution per `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md`; all 111 iOS matrix rows remain `physically_observed: false` |

## Post-Remediation Closure Addendum (commit `b390528`)

Review date: 31 December 2026
Reviewer role: Fresh zero-authoring independent delta re-verification reviewer (Gate I)
Prior reviewed commit: `16702cc3114030e97a5e26e3b07b31c61258e92f` (`CHANGES-REQUESTED`)
Remediation commit verified: `b3905289bc5ccceaf2cbb33c90ed4358666944d7`
Baseline commit: `cb0be0c1a1bc09d79a8c272966c8bd0ffa078b1a`
Pinned upstream source: `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`)

### Updated formal verdict

**Verdict: `APPROVED-WITH-MINOR-FINDINGS` (Gate I)**

All three Medium findings (`PAR-M01`, `PAR-M02`, and `PAR-M03`) are closed with zero new Critical, High, or Medium regressions introduced in `16702cc..b390528`. All four Low findings (`PAR-L01` to `PAR-L04`) are closed or closed with accepted/hardening notes. `git diff --name-only cb0be0c..b390528 -- puma/` returned empty output, confirming zero edits to pinned upstream `puma/`. The delta spans 13 files (322 insertions, 84 deletions).

**General availability (GA) status:** **Blocked.** Gate J physical acceptance on dedicated Apple Silicon macOS, iPhone, and Android test hardware remains `BLOCKED-HARDWARE`.

**Archive rebuild note:** `docs/parity/PARITY_ASSURANCE_REVIEW.md` was untracked at the start of this re-verification and receives this addendum without modifying code or test files. The recipient source archive and manifest must be rebuilt after committing this addendum so `source_git_commit` and `working_tree_clean: true` match final `HEAD`.

### Per-finding remediation status

| Finding ID | Prior severity | Status | Verification evidence and residual notes |
| --- | --- | --- | --- |
| `PAR-M01` | Medium | Closed with note | Direct probes confirmed: (a) `device_environment="virtual"` keeps `residual_location_state_possible=True` even with `location_reset_verified=True` and `independent_cleanup_verified=False`, and even when `explicit_residual_possible=False` is passed; (b) `cleanup_evidence={"verified": True, "location_reset_attempted": False, "location_reset_confirmed": False}` and `{"verified": True}` both return `residual_location_state_possible=True`; (c) `action_runner.py` has zero `_fin_ok = True` occurrences and defaults `_fin_ok = False` on both `stop_route` and `reset_location` (four occurrences); (d) `WorkerRuntime.cleanup()` keeps `location_reset_confirmed=False` and `residual_location_state_possible=True` when an app's `stop_route()` lacks `reset_location` and no driver `reset_location()` exists, when `is_route_finished()` is unavailable after `stop_route()` or `reset_location()`, and when the target is an emulator (`device_environment="virtual"` or `emulator-` serial prefix), and executes `driver.reset_location()` before confirming when available alongside `is_route_finished() == True`. Minor residual notes: `journal_store.py:1050` uses `rdata.get("device_environment") or diag.get("device_environment")`, so a truthy `"unknown"` value on `row_data` shadows `"virtual"` inside `diagnostics` (and non-canonical `"emulator"` strings or note-only mentions are not matched, although `infer_device_environment` normalises emulators to `"virtual"`); on `device_environment="physical"`, explicit `cleanup_evidence.location_reset_confirmed=True` clears `residual_location_state_possible` to `False` despite `driver_lifecycle.independent_cleanup_verified=False` (expected for driver-side confirmation, with note clarifying it is not physical GPS verification). |
| `PAR-M02` | Medium | Closed with note | Source inspection of `_terminate_owned_child()` (`puma_canvas/engine/persistent_session_worker.py:974-1025`) confirmed Windows tree termination (`taskkill /PID <proc.pid> /T /F`) plus explicit follow-up termination of any distinct authenticated `self._worker_pid` (`taskkill /PID <worker_pid> /F` on Windows; `os.kill(worker_pid, signal.SIGKILL)` on POSIX), resolving the launcher-stub versus grandchild gap. Residual optional hardening notes: the follow-up `taskkill /PID <worker_pid> /F` omits `/T` and creation-time identity verification (leaving a narrow theoretical PID-reuse race window if the OS recycles `worker_pid` immediately after tree termination or grandchild exit); Windows does not yet attach a kill-on-close Job Object for abrupt host crashes; POSIX `Popen` does not pass `start_new_session=True` or use `killpg`. |
| `PAR-M03` | Medium | Closed | Regex scans across all added lines of `git diff cb0be0c..b390528` and full contents of `tests/test_parity_*.py` and `docs/parity/` detected zero Windows or POSIX user-profile paths, zero developer staging or workspace root paths, zero internal output paths, zero private LAN IP addresses, and zero credentials or private keys. Only two benign non-session constants matched the UUID pattern (the RFC 6455 WebSocket magic GUID and a synthetic test fixture identifier). Running `tests.test_parity_contracts` with `PUMA_RESEARCH_ROOT=""` cleanly skipped all 13 tests, confirming zero fallback to local checkouts. |
| `PAR-L01` | Low | Closed with note | Direct probes confirmed `action_catalog.validate_steps()` rejects `../../etc/evil.gpx`, `a\..\b.gpx`, and embedded NUL bytes; `action_runner._validate_live_gpx_file()` enforces `base_dir` and `PUMA_GPX_ROOT` containment, symlink resolution, target `.gpx` suffix checks, and the 16 MiB size ceiling before parsing. Note: unprivileged symlink creation raises `OSError` on this Windows host, so symlink branches were verified by source inspection rather than live symlink execution; existing call sites omit `base_dir` and rely on `PUMA_GPX_ROOT` when directory confinement is configured. |
| `PAR-L02` | Low | Closed | Direct probes confirmed `amend_entry()` updating `residual_location_state_possible=False` without `cleanup_evidence` hydrates to `False`, while amendments supplying `cleanup_evidence` with `location_reset_confirmed=False` or `location_reset_attempted=False` preserve `residual_location_state_possible=True`. |
| `PAR-L03` | Low | Closed with note | Direct probes confirmed `WorkerRuntime._resolve_target_class()` rejects `puma.utils.debug`, `puma.state_graph.puma_driver`, `puma.apps.android.appium_actions`, `os`, and `puma.apps.android.whatsapp.a.b`; zero `eligible_app_action` entries in `docs/parity/PUMAPY_API_INVENTORY.json` fail the regex pattern (44 of 46 upstream Android/iOS files match; only `appium_actions` and `date_picker` do not). `_validate_and_bind()` executes under `self._lock` (`threading.RLock`), and neither `_handle_run_step()` nor `_handle_cancel()` holds `self._lock` while blocking, so no deadlock or lock-order inversion exists with out-of-band `cancel`. Note: the regex filter is narrower than the prior prefix check, though still coarser than an explicit `(module, class_name)` allowlist derived from `action_catalog`. |
| `PAR-L04` | Low | Closed with note | Verified `README.md:198` reports `87` `tests/test_*.py` files (actual directory count: `87`); `docs/parity/PUMAPY_GAP_REGISTER.md:7` and `docs/README.md:58` explicitly label `PUMAPY_WORKFLOW_MATRIX.csv` as the pre-fix `cb0be0c` baseline snapshot; `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md:20` (PF-04) specifies `--data-dir ../canvas-rc5-data` and notes the RC4 default (`../canvas-rc4-data`); `tests/test_parity_packaging_and_stability.py:323` removes stale drafting copy; `action_runner._native_parameter_bounds_error()` rejects missing `speed` on `ios_apple_maps.start_route`; `ui/modules/journal-workspace.js:3397` and `3453` replace both warning em dashes with colons (the only remaining added `U+2014` character in the full diff at line `3407` is a null-value display placeholder inside `formatLocationProvValue`, not prose copy; earlier citations `151` and `207` reflected hunk offsets). `export.py:4312-4314` mid-row CSV column placement remains an accepted compatibility note (header-keyed readers are unaffected; existing tests pin the trailing five columns). |

### Reviewer-executed verification checks (commit `b390528`)

All reviewer commands ran with the configured Windows development virtual-environment interpreter (never bare `python`), `PUMA_MAP_OFFLINE=1`, and `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`.

| Command or suite | `PUMA_RESEARCH_ROOT` | Result | Duration | Notes |
| --- | --- | --- | ---: | --- |
| `tests.test_parity_route_lifecycle`, `tests.test_parity_inventory_gate`, `tests.test_docs_integrity` | Staged pinned root | `Ran 29 tests`, `OK (skipped=1)` | 12.912 s | Exit `0`; includes `test_no_private_paths_or_ids` and `test_gate_i_remediations_residual_flags_gpx_allowlist_and_amendments` |
| `tests.test_parity_contracts`, `tests.test_parity_packaging_and_stability` | `""` (empty string) | `Ran 17 tests`, `OK (skipped=15)` | 2.015 s | Exit `0`; all 13 contract tests and 2 optional root/archive tests skipped cleanly; 2 standalone tests passed |
| Targeted counterexample probe script (`PAR-M01`, `PAR-L01`, `PAR-L02`, `PAR-L03`, `PAR-L04`) | Not applicable | Exit `0` | Not recorded | All assertions passed; residual nuances logged above |
| Privacy and hygiene regex scan (`cb0be0c..b390528`, `tests/test_parity_*.py`, `docs/parity/`) | Not applicable | Pass | Not recorded | Zero personal paths, staging paths, LAN IPs, or credentials |
| `node --check ui/modules/journal-workspace.js` | Not applicable | Exit `0` | Not recorded | Zero syntax errors |
| `py_compile` on eight modified Python files | Not applicable | Exit `0` | Not recorded | Zero compilation errors |
| `git diff --name-only cb0be0c..b390528 -- puma/` | Not applicable | Empty output | Not recorded | Zero upstream `puma/` modifications |

Reviewer-executed unit-test total in this delta pass: 46 tests run (30 passed, 16 expected skips, zero failures, zero errors).

**Separately reported orchestrator run (not re-executed by this reviewer):** The orchestrator reported completing the full detached offline suite on `b390528` with `Ran 844 tests in 459.698s`, `OK (skipped=27)`, exit `0`.

### Updated Gate A–J summary rows

Only rows whose score or rationale changed relative to commit `16702cc` are listed below; unaffected rows (`A`, `F`) remain as recorded above.

| Gate | Scope | Updated score | Rationale |
| --- | --- | --- | --- |
| B | Runtime and host tooling | `PASS` | Unchanged pass; `node --check`, `py_compile` (8 of 8 delta files), and detached skip hygiene verified on `b390528` |
| C | Capability and contract qualification | `PASS-WITH-NOTES` | `PAR-L01` and `PAR-L04` missing-speed bounds guard closed with note; 207 of 207 eligible operations intact |
| D | Native execution layer | `PASS-WITH-NOTES` | `PAR-M01` (`_fin_ok` default, `WorkerRuntime.cleanup()` reset verification, emulator residual lock), `PAR-M02` (Windows tree kill and distinct `worker_pid` termination), and `PAR-L03` (regex module restriction and `RLock` binding guard) closed with note; Job Object and creation-time guard remain optional hardening |
| E | Canvas execution and UI layer | `PASS` | Both residual-location warning em dashes in `ui/modules/journal-workspace.js` replaced with colons; `node --check` passed |
| G | Forensic assurance and exports | `PASS-WITH-NOTES` | `PAR-M01` (premature residual clearance) and `PAR-L02` (amendment hydration) closed; `export.py` mid-row CSV column placement accepted as compatibility note, and truthy `"unknown"` shadowing inside `journal_store.py:1050` noted for optional hardening |
| H | Practitioner onboarding and documentation | `PASS` | `README.md` count (`87`), workflow CSV baseline notes, PF-04 `--data-dir ../canvas-rc5-data`, and skip copy all corrected; `test_docs_integrity` passed 10 of 10 |
| I | Independent assurance review | `APPROVED-WITH-MINOR-FINDINGS` | Zero Critical, zero High, zero open Medium findings; `PAR-M01` to `PAR-M03` and `PAR-L01` to `PAR-L04` resolved or accepted with minor optional hardening notes |
| J | Physical acceptance on dedicated hardware | `BLOCKED-HARDWARE` | Unchanged: pending dedicated Apple Silicon Mac with iPhone and dedicated Android device execution per `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md`; all 111 iOS matrix rows remain `physically_observed: false` |
