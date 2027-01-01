# Final release assurance (`0.9.0-rc.7`, Operation KEYSTONE)

Status: Consolidated release-assurance report for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`), pinned to official Netherlands Forensic Institute `pumapy==7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`; zero edits inside `puma/`).

## 1. Five separate readiness verdicts

| Scope | Verdict | Rationale |
| --- | --- | --- |
| 1. Engineering readiness | **`GO`** | Full exact-revision regression passed on code commit `e0a683362c2b49c58a4f357e33154a9596a67748` (`0` failures across detached, staged, Wave 1/10, parity audit, static checks, and all `7` browser E2E suites). Independent zero-authoring review returned `APPROVED-WITH-MINOR-FINDINGS` with `0` Critical, `0` High, and `0` Medium open (`KEY-M01` and `KEY-L01` closed; `5` non-blocking Low items `KEY-L02` to `KEY-L06` deferred). |
| 2. Android physical readiness | **`CONDITIONAL GO`** | Ready for Gate J physical acceptance on dedicated laboratory Android hardware (`tier1_android_baseline.json`, `tier3_intervention_recovery.json`); physical execution remains `PENDING`. |
| 3. macOS and iPhone physical readiness | **`CONDITIONAL GO`** | Ready for Gate J physical acceptance on dedicated Apple Silicon Mac and USB-connected iPhone (`tier2_ios_safari_maps_drift.json`); physical execution remains `PENDING`. |
| 4. Mixed-platform readiness | **`CONDITIONAL GO`** | Ready for Gate J mixed-platform, OBSERVER Case 12, and export parity checks (`tier4_mixed_observer_export.json`); physical execution remains `PENDING`. |
| 5. General availability readiness | **`NO-GO`** | Blocked strictly on Gate J physical hardware acceptance across dedicated laboratory Android, Apple Silicon Mac, and iPhone devices. Do not promote `0.9.0-rc.7` to GA. |

## 2. Release identity and final evidence

| Field | Value |
| --- | --- |
| Release version and stage | `0.9.0-rc.7` (`preliminary_v1_candidate`) |
| Operation KEYSTONE baseline commit | `6459b102c3a7429730de066a780eaf419142e7f0` (tree `a589f86f9dfa69878b5c0b81abda444ab90951de`) |
| Pinned upstream `puma/` commit | `2692ddc896c624d12ea8f8c877948992375cb877` (zero edits) |
| Final verified code commit SHA | `e0a683362c2b49c58a4f357e33154a9596a67748` |
| Final verified code Git tree hash | `75a920bce44b5e4c1e9e5f4249c7ae4e03ad756b` |
| Commit sequence from baseline | `3d6f25a`, `1872f98`, `c3fa69f`, `aef0936`, `e0a6833` (plus this docs-only closure commit) |
| Independent review verdict | `APPROVED-WITH-MINOR-FINDINGS` (`0` Critical, `0` High, `0` Medium open; `5` Low deferred; see [Final independent review](FINAL_INDEPENDENT_REVIEW.md)) |
| Baseline archive SHA-256 (`6459b10`, `428/428` members) | `d9169c4cc327fc51147f2bb8b864e8ca3e106ccef2b2c843a4fb10652888c159` |
| Final deterministic double-build archive SHA-256 | Recorded in the accompanying `.manifest.json` and release handover so no tracked file changes after packaging |

## 3. Final exact-revision regression summary (`e0a683362c2b49c58a4f357e33154a9596a67748`)

All suites ran serially on Python `3.12.6`, `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, with `0` failures and a clean working tree (`working_tree_clean: true`):

| Suite | Result | Elapsed |
| --- | --- | ---: |
| Static `py_compile` | `259/259` checked, `0` errors | `1.80 s` |
| Static `node --check` | `67/67` checked, `0` errors | `2.08 s` |
| Static shell LF and `bash -n` | `11/11` checked, `0` errors | `0.38 s` |
| Detached full offline `unittest discover -s tests` | `919` ran, `OK (skipped=29)`, `0` failures | `288.41 s` |
| `tests.test_wave1_exports_markers_ux22` (separate process) | `7/7 OK` | `0.83 s` |
| `tests.test_wave10_timeline_and_exports` (separate process) | `5/5 OK` | `0.43 s` |
| Staged parity audit (`generate_pumapy_parity_audit.py --check`) | Exit `0`, `0` unresolved entries | `1.83 s` |
| `20` staged unit suites (including `test_parity_contracts`, `test_keystone_policy_matrix`, `test_keystone_cache_equivalence`, `test_docs_integrity`) | `219` ran, `OK (skipped=2)`, `0` failures | `100.83 s` |
| `test_bastion_browser_e2e` | `4/4 OK` | `11.50 s` |
| `test_bridge_browser_e2e` | `1/1 OK` | `13.64 s` |
| `test_drift_browser_e2e` | `1/1 OK` | `24.88 s` |
| `test_intervention_browser_e2e` | `2/2 OK` | `27.63 s` |
| `test_observer_browser_e2e` | `1/1 OK` | `32.26 s` |
| `test_parity_browser_e2e` | `1/1 OK` | `19.76 s` |
| `test_clarity_visual_and_ux` | `1/1 OK` | `30.83 s` |
| Archive `-ReviewOnly` (`New-PUMA-Canvas-NativeArchive.ps1`) | Exit `0`, `439` files, `working_tree_clean: true` | `1.05 s` |

### Complete skip accounting

- **Detached suite (`29` skips, `0` unexplained):**
  - `25` skips due to missing staged pinned `puma/` checkout when detached (`test_bridge_browser_e2e`, `test_clarity_visual_and_ux`, `test_drift_browser_e2e`, `test_intervention_browser_e2e` class setup, `test_ios_action_matrix` x2, `test_observer_browser_e2e`, `test_parity_browser_e2e`, `test_parity_contracts` x13, `test_parity_inventory_gate` x3, `test_parity_packaging_and_stability` absent-ADB test). All of those executed and passed against the staged checkout or E2E runs above.
  - `1` skip due to unset `PUMA_PARITY_ARCHIVE_DIR` (`test_extracted_release_archive_smoke_and_parity_gate`, verified in final packaging check).
  - `3` skips due to Windows unprivileged symlink creation permissions (`test_installer_and_packaging` x2, `test_runtime_manager` x1).
- **Staged unit bundle (`2` skips, `0` unexplained):**
  - `test_strict_gate_flags_unresolved_pre_fix_gaps`: skipped because all parity gaps are already resolved.
  - `test_rejects_symlink_escape`: skipped due to Windows unprivileged symlink creation permissions.

## 4. Baseline `6459b10` metrics versus final Wave 2 to 4 results

- **BASTION Gate I (`0943106`):** `APPROVED-WITH-MINOR-FINDINGS` (`0` Critical, `0` High, `2` Medium closed in `6459b10`, `7` Low; `BAS-L07(a)` escalated to High in KEYSTONE Wave 1 and closed in `3d6f25a`).
- **Python module count:** `116` package modules under `puma_canvas/` plus `34` root Python modules (`README.md` corrected from `115` to `116`).
- **Lockfiles and live OSV scan (`2027-01-01T16:29:21Z`):** `33/33` Windows x64 wheels SHA-256 verified; exact `31/31` Darwin ARM64 subset (`cffi==2.1.1` and `pycparser==3.12` Windows-only). Five `pumapy==7.1.0`-pinned advisories triaged (`pillow==13.0.0`, `geopy==2.4.1`, `requests==2.32.5`, `urllib3==2.6.3`, `setuptools==80.9.0`), all unreachable or proxy/external-call conditioned; DevEnv-only `pip==24.2` disclosed (`6` CVEs, excluded from runtime lockfiles).
- **Performance (`6459b10` baseline and post-`deepcopy`):** Honest attribution recorded in [Performance and correctness](PERFORMANCE_CORRECTNESS.md). Post-`deepcopy` warm `action_catalog.definitions()` on the 24-app staged catalogue measures `13.002 ms` median (`p95 = 17.061 ms`, `min = 12.191 ms`, `max = 21.110 ms`) against `1,283.37 ms` cold parse, eliminating shared-object mutation hazards while staying well inside the `25 ms` budget.
- **Acceptance scenario JSONs:** All four files under `docs/keystone/acceptance_scenarios/` validated with `valid=True`, `logical_valid=True`, and `0` errors across semantic, configuration, and operational layers against the staged `pumapy==7.1.0` catalogue (`require_live_devices=False`).

### Operation KEYSTONE deliverables index

- [Execution policy matrix](EXECUTION_POLICY_MATRIX.md)
- [Dependency security report](DEPENDENCY_SECURITY_REPORT.md)
- [Performance and correctness](PERFORMANCE_CORRECTNESS.md)
- [Residual risk register](RESIDUAL_RISK_REGISTER.md)
- [Physical acceptance pack](PHYSICAL_ACCEPTANCE_PACK.md)
- [Final independent review](FINAL_INDEPENDENT_REVIEW.md)
- [Final release assurance](FINAL_RELEASE_ASSURANCE.md) (this document)

## 5. Open blocker and next gate

The single release blocker preventing General Availability is **Gate J physical acceptance** (`HW-01`) on dedicated laboratory hardware. Five non-blocking Low items (`KEY-L02` to `KEY-L06`) are documented in [Final independent review](FINAL_INDEPENDENT_REVIEW.md). Execute Tiers 1 to 4 from [Physical acceptance pack](PHYSICAL_ACCEPTANCE_PACK.md), record sanitised results in [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md), and retain laboratory evidence outside Git prior to tagging any GA release.
