# Residual risk register (`0.9.0-rc.7`)

Status: Consolidated Operation KEYSTONE risk and finding register for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`). Tracks prior BASTION findings (`BAS-L01` to `BAS-L07`), KEYSTONE findings (`CE1` to `CE19`, cache defects), and deployment/supply-chain findings (`F-01` to `F-07` and companion items). Baseline commit: `6459b102c3a7429730de066a780eaf419142e7f0`.

Related documents: [BASTION assurance review](../bastion/BASTION_ASSURANCE_REVIEW.md), [Execution policy matrix](EXECUTION_POLICY_MATRIX.md), [Dependency security report](DEPENDENCY_SECURITY_REPORT.md), [Performance and correctness](PERFORMANCE_CORRECTNESS.md), and [Final release assurance](FINAL_RELEASE_ASSURANCE.md).

## 1. BASTION findings (`BAS-M01`, `BAS-M02`, `BAS-L01` to `BAS-L07`)

| ID | Original severity | Current severity | Area | Status | Resolution or deferral rationale |
| --- | --- | --- | --- | --- | --- |
| `BAS-M01` | Medium | Medium | `intervention.ensure_schema()` NTFS cache-hit check | `CLOSED` (`6459b10`) | Verifies `scenario_run_interventions` in `sqlite_master` and `intervention_id` column in `PRAGMA table_info(scenario_node_runs)` on every cache hit. |
| `BAS-M02` | Medium | Medium | Startup `expire_orphaned_interventions()` ownership guard | `CLOSED` (`6459b10`) | Routed through `claim_scenario_owner()` guard so a second listener does not expire a live run owned by another process. |
| `BAS-L01` | Low | Low | Scenario `package` ZIP omits `gtd-dossier.html`, `gtd-provenance.jsonld`, and `interventions.csv` by default | `DEFERRED` | Preserves existing single-format `export-package.zip` contract under feature freeze; Journal ZIP bundles already include `interventions.csv`, and multi-format scenario bundles emit them when `html_dossier` or `jsonld` is selected. |
| `BAS-L02` | Low | Low | `mode="step"` persists `execution_policy` metadata only (`step_execution.py` is purely manual) | `CLOSED` (Wave 2 / doc clarification) | Documented explicitly in [Execution policy matrix](EXECUTION_POLICY_MATRIX.md) (pending Wave 3/4 UI/doc check). |
| `BAS-L03` | Low | Low | Unused `qrPolicyCtl` binding in `ui/modules/run-controls.js:1914` | `CLOSED` (`1872f98`) | Dead binding removed in `1872f98` and verified cleanly by independent review. |
| `BAS-L04` | Low | Low | Duplicate `version_decision_mode` and `exploratory_exception_scope` rows in Inspector Details | `CLOSED` (`6459b10`) | Remediated prior to KEYSTONE baseline `6459b10`. |
| `BAS-L05` | Low | Low | `_LOCAL_PATH_RE` missing `/Volumes/`, `/Applications/`, and UNC prefixes in `server.py:61` | `CLOSED` (`6459b10`) | Remediated prior to KEYSTONE baseline `6459b10`. |
| `BAS-L06` | Low | Low | Release-notes count (`nine` versus `eleven`), banner state clear, save policy on cancel | `CLOSED` (`6459b10` / Wave 2) | Docs count and banner clear closed in `6459b10`; save-on-cancel UI behaviour addressed in Wave 2 (pending Wave 3/4 verification). |
| `BAS-L07(a)` | Low | **High** (KEYSTONE Wave 1 escalation) | `scheduler.py:1362` allowed `on_failure="continue"` / `on_failure` edges to bypass `best_effort_block_reason()` | `CLOSED` (Wave 2) | Remediated in Wave 2 (pending Wave 3 regression and Wave 4 independent review) so Rule 1 hard safety stops always win before authored fallback handling. |
| `BAS-L07(b)` | Low | Low | Remaining Unicode em dashes inside `_render_journal_gtd_dossier_html()` fallback cells (`export.py`) | `CLOSED` (`1872f98`) | All 56 empty-cell `U+2014` characters (across 54 lines) inside `_render_journal_gtd_dossier_html()` replaced with ASCII `-` in `1872f98` (`0` remaining). |

## 2. KEYSTONE policy and cache findings

| ID / group | Severity | Area | Status | Rationale |
| --- | --- | --- | --- | --- |
| `CE1` to `CE19` | Mixed (High/Medium/Low) | Execution policy, retries, safety refusals, fallback edges, per-iteration isolation, resumed verdict | `CLOSED` (`3d6f25a`, `aef0936`) | Remediated under authoritative Rules 1 to 6; exact per-ID crosswalk in [Execution policy matrix](EXECUTION_POLICY_MATRIX.md#6-ce1-through-ce19-closure-table). |
| `KEY-M01` | Medium | `scheduler.py` resumed verdict excluded non-consumed `pending` automated nodes | `CLOSED` (KEYSTONE final fix) | Restricted exclusion strictly to `manual_checkpoint` rows with `token_consumed=1` and `state='resuming_remaining'` in `canvas_manual_boundaries`. |
| Cache mutation hazard | Medium | `action_catalog._DEF_CACHE` (plus `_REG_CACHE`, `_STATE_CACHE`) | `CLOSED` (Wave 2) | Defensive copying prevents callers mutating shared cached dicts/lists (pending Wave 3 post-`deepcopy` benchmark and Wave 4 review). |
| Cache growth / key hazard | Medium | `journal_store._DATASET_META_CACHE` | `CLOSED` (Wave 2) | Bounded retention and `sup_ids` isolation (pending Wave 3/4 verification). |
| Legacy unused cache | Low | `journal_store._KNOWN_APPS_CACHE` | `DEFERRED` | Unreferenced legacy dictionary; zero runtime impact under feature freeze. |

## 3. Deployment, documentation, and supply-chain findings (`F-01` to `F-07` and companion items)

| ID | Area | Status | Rationale and Wave 2 notes |
| --- | --- | --- | --- |
| `F-01` | `Start-Canvas-Mac.command` versioned `--data-dir` isolation | `CLOSED` (Wave 2) | **Architectural rationale:** `Start-Canvas-Mac.command` continues invoking `scripts/mac_launch_rc4.sh` deliberately to preserve rollback compatibility with existing RC4 helper logic, `scripts/mac_launch_rc3.sh`, and existing RC4 unit tests. Under Wave 2, `Start-Canvas-Mac.command` now injects version-isolated `--data-dir ../canvas-rc7-data` so Finder launches never collide with `../canvas-rc4-data`. |
| `F-02` | `scripts/mac_launch_rc4.sh` virtual environment discovery | `CLOSED` (Wave 2) | Checks `venv/bin/python` as well as `.venv/bin/python` (pending Wave 3/4 verification). |
| `F-03` | Windows installer `$runtimeFiles` completeness | `CLOSED` (Wave 2) | Updated `$runtimeFiles` coverage in `Install-PUMA-Canvas-Native.ps1` (pending Wave 3/4 verification). |
| `F-04` | Existing doc defects (`SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `README.md`, `PHYSICAL_ACCEPTANCE_CARD.md`, `IOS_MACOS_SETUP.md`, `ios-setup.md`, `PRACTITIONER_PARITY_SUMMARY.md`) | `CLOSED` (Wave 2) | All seven existing docs updated in Worker 2C; verified by `tests.test_docs_integrity`. |
| `F-05` | `docs/macos-acceptance-kit.md` carries `0.9.0-rc.4` stamp | `DEFERRED` | Kit archive `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip` is an independent RC4-built diagnostic kit referenced by exact filename; updating its stamp without rebuilding the kit archive would misrepresent provenance. |
| `F-06` | `test_parity_contracts` / module-level `wb.DATA` test isolation quirk | `DEFERRED` | Pre-existing test-harness isolation issue outside production runtime behaviour; tracked for post-freeze test cleanup. |
| `F-07` | Archive baseline hygiene (`docs/bastion/BASTION_RELEASE_EVIDENCE.md:5` internal path reference) | `DEFERRED` | Names an internal offline reference directory (zero secrets, zero user home paths, zero UDIDs, zero LAN IPs). Left intact outside Worker 2C exclusive file ownership; safe for internal candidate review, consider redacting before public tag. |
| `SC-01` | `pip-audit`, `safety`, and `osv-scanner` absent in DevEnv | `DEFERRED` | Mitigated for `0.9.0-rc.7` by live OSV API (`querybatch` + `/v1/vulns`) and PyPI JSON API scan at `2027-01-01T16:29:21Z`. |
| `SC-02` | `pip==24.2` in DevEnv (6 CVEs) | `DEFERRED` | Affects developer virtual environment only; not bundled in `requirements-canvas-native-*.lock`. |
| `SC-03` | `pumapy==7.1.0`-pinned transitive CVEs (`pillow==13.0.0`, `geopy==2.4.1`, `requests==2.32.5`, `urllib3==2.6.3`, `setuptools==80.9.0`) | `DEFERRED` (accepted with mitigations) | Documented reachability in [Dependency security report](DEPENDENCY_SECURITY_REPORT.md); cannot bump independently without breaking `pumapy==7.1.0` pins. |
| `SC-04` | CycloneDX 1.5 SBOM `unknown` licence gap (`30/33` WIN, `28/31` DAR without `wheelhouse_dir`) | `DEFERRED` | Full 33-package licence register (including vendored `autocommand==2.2.2` `LGPLv3`) is verified from installed `.dist-info` METADATA in `THIRD_PARTY_NOTICES.md` and `DEPENDENCY_SECURITY_REPORT.md`. |
| `HW-01` | Gate J physical hardware acceptance (Android, Apple Silicon Mac + iPhone, mixed-platform, OBSERVER Case 12) | **OPEN (`BLOCKED-HARDWARE`)** | Mandatory blocker for General Availability. See [Physical acceptance pack](PHYSICAL_ACCEPTANCE_PACK.md). |
