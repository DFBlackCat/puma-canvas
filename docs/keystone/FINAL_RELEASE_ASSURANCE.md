# Final release assurance (`0.9.0-rc.7`, Operation KEYSTONE and RC7 Final Defect Closure)

Status: Consolidated release-assurance report for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`), pinned to official Netherlands Forensic Institute `pumapy==7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`; zero edits inside `puma/`).

## 1. Five separate readiness verdicts

| Scope | Verdict | Rationale |
| --- | --- | --- |
| 1. Engineering readiness | **`GO`** | Full exact-revision regression passed on code commit `f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731` (`0` failures across detached, staged, Wave 1/10, parity audit, static checks, and all `7` browser E2E suites). Fresh zero-authoring Agent 5 review returned `APPROVED-WITH-MINOR-FINDINGS` with `0` internally correctable defects open (`KEY-M01`, `KEY-L01` to `KEY-L06`, `_KNOWN_APPS_CACHE`, `F-06`, `F-07`, `SC-01`, `SC-02`, and `SC-04` all verified closed; `SC-03` upstream-constrained; `BAS-L01`, `BAS-L02`, and `F-05` contract-pinned deferrals). |
| 2. Android physical readiness | **`CONDITIONAL GO`** | Ready for Gate J physical acceptance on dedicated laboratory Android hardware (`tier1_android_baseline.json`, `tier3_intervention_recovery.json`); physical execution remains `PENDING`. |
| 3. macOS and iPhone physical readiness | **`CONDITIONAL GO`** | Ready for Gate J physical acceptance on dedicated Apple Silicon Mac and USB-connected iPhone (`tier2_ios_safari_maps_drift.json`); physical execution remains `PENDING`. |
| 4. Mixed-platform readiness | **`CONDITIONAL GO`** | Ready for Gate J mixed-platform, OBSERVER Case 12, and export parity checks (`tier4_mixed_observer_export.json`); physical execution remains `PENDING`. |
| 5. General availability readiness | **`NO-GO`** | Blocked strictly on Gate J physical hardware acceptance across dedicated laboratory Android, Apple Silicon Mac, and iPhone devices. Do not promote `0.9.0-rc.7` to GA. |

## 2. Release identity and final evidence

| Field | Value |
| --- | --- |
| Release version and stage | `0.9.0-rc.7` (`preliminary_v1_candidate`) |
| Operation KEYSTONE baseline commit | `6459b102c3a7429730de066a780eaf419142e7f0` (tree `a589f86f9dfa69878b5c0b81abda444ab90951de`) |
| Prior KEYSTONE publication | `8cf39678de6614fd62c3fe067c679c933e60fde4` (archive SHA-256 `873ce09b0c6c1874fe157c6e6a128b9e379d65173127af04c6faaf208a38f261`) |
| Pinned upstream `puma/` commit | `2692ddc896c624d12ea8f8c877948992375cb877` (zero edits) |
| Final verified code commit SHA | `f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731` |
| Final verified code Git tree hash | `1f648dafcef16ffabda9217a20977e899d6091ff` |
| RC7 Final Defect Closure commits | `236300a`, `144dd94`, `3e4bf54`, `f4eeb7d` (plus this docs-only closure commit) |
| Independent review verdict (Agent 5) | `APPROVED-WITH-MINOR-FINDINGS` (`0` internally correctable defects open; `SC-03` upstream-constrained; `HW-01` hardware-blocked; see [Final independent review](FINAL_INDEPENDENT_REVIEW.md) Section 9) |
| Final deterministic double-build archive SHA-256 | Recorded in the accompanying `.manifest.json` and release handover so no tracked file changes after packaging |

## 3. Final exact-revision regression summary (`f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731`)

All suites ran serially on Python `3.12.6`, `PUMA_MAP_OFFLINE=1`, `PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, with `0` failures and a clean working tree (`working_tree_clean: true`):

| Suite | Result | Elapsed |
| --- | --- | ---: |
| Static `py_compile` | `259/259` checked, `0` errors | `1.83 s` |
| Static `node --check` | `67/67` checked, `0` errors | `1.98 s` |
| Static shell LF and `bash -n` | `11/11` checked, `0` errors | `0.38 s` |
| Detached full offline `unittest discover -s tests` (includes Wave 1 and Wave 10 post-`F-06`) | `927` ran, `OK (skipped=29)`, `0` failures | `279.62 s` |
| `tests.test_wave1_exports_markers_ux22` (separate process) | `7/7 OK` | `0.81 s` |
| `tests.test_wave10_timeline_and_exports` (separate process) | `5/5 OK` | `0.43 s` |
| Staged parity audit (`generate_pumapy_parity_audit.py --check`) | Exit `0`, `0` unresolved entries | `1.78 s` |
| `20` staged unit suites (including `test_parity_contracts`, `test_keystone_policy_matrix`, `test_keystone_cache_equivalence`, `test_runtime_manager`, `test_docs_integrity`) | `227` ran, `OK (skipped=2)`, `0` failures | `105.63 s` |
| `test_bastion_browser_e2e` | `4/4 OK` | `11.49 s` |
| `test_bridge_browser_e2e` | `1/1 OK` | `13.92 s` |
| `test_drift_browser_e2e` | `1/1 OK` | `24.82 s` |
| `test_intervention_browser_e2e` | `2/2 OK` | `27.94 s` |
| `test_observer_browser_e2e` | `1/1 OK` | `32.37 s` |
| `test_parity_browser_e2e` | `1/1 OK` | `19.84 s` |
| `test_clarity_visual_and_ux` | `1/1 OK` | `30.83 s` |
| Archive `-ReviewOnly` (`New-PUMA-Canvas-NativeArchive.ps1`) | Exit `0`, `439` files, `working_tree_clean: true` | `1.06 s` |

### Complete skip accounting

- **Detached suite (`29` skips, `0` unexplained):**
  - `25` skips due to missing staged pinned `puma/` checkout when detached (`test_bridge_browser_e2e`, `test_clarity_visual_and_ux`, `test_drift_browser_e2e`, `test_intervention_browser_e2e` class setup, `test_ios_action_matrix` x2, `test_observer_browser_e2e`, `test_parity_browser_e2e`, `test_parity_contracts` x13, `test_parity_inventory_gate` x3, `test_parity_packaging_and_stability` absent-ADB test). All executed and passed against the staged checkout or E2E runs above.
  - `1` skip due to unset `PUMA_PARITY_ARCHIVE_DIR` (`test_extracted_release_archive_smoke_and_parity_gate`, verified in final packaging check).
  - `3` skips due to Windows unprivileged symlink creation permissions (`test_installer_and_packaging` x2, `test_runtime_manager` x1).
- **Staged unit bundle (`2` skips, `0` unexplained):**
  - `test_strict_gate_flags_unresolved_pre_fix_gaps`: skipped because all parity gaps are already resolved.
  - `test_rejects_symlink_escape`: skipped due to Windows unprivileged symlink creation permissions.

## 4. Supply chain, performance, and closure summary

- **Lockfiles, live `pip-audit`, and OSV (`2027-01-01T18:10:18Z` / `18:10:27Z`):** `33/33` Windows x64 wheels and `31/31` Darwin ARM64 wheels hash-verified (`cffi==2.1.1` and `pycparser==3.12` Windows-only). DevEnv `pip` upgraded from `24.2` to `26.3.1` (`0` `pip` CVEs; `33/33` locked packages unchanged; `pip check` exit `0`). PyPI confirms `pumapy==7.1.0` is already latest and `0` compatible releases fix any of the `5` upstream-pinned advisories (`SC-03`).
- **CycloneDX 1.5 SBOM (`SC-04`):** `0` `unknown` licences across both Windows (`33/33`) and Darwin (`31/31`) lockfiles, emitting valid SPDX `id` and compound `expression` objects plus `setuptools` `canvas:vendored_copyleft_notice` (`autocommand==2.2.2`, `LGPL-3.0-only`). `scripts/build-offline-bundle.py` renders dual-licensed compound SPDX expressions cleanly in `LICENCE_REGISTER.md`.
- **Cache and policy performance:** Post-`deepcopy` warm `action_catalog.definitions()` on the 24-app staged catalogue measures `13.002 ms` median (`p95 = 17.061 ms`). Post-`KEY-L04` warm `_get_dataset_meta_cached()` measures `0.192 ms` at `N=500` WAL (`0.373 ms` / `8.25x` at `N=5000` WAL; independently reproduced by Agent 5 at `0.173 ms` vs `0.364 ms` / `2.10x` at `N=500` WAL).
- **Acceptance scenario JSONs:** All four files under `docs/keystone/acceptance_scenarios/` validated with `valid=True`, `logical_valid=True`, and `0` errors across semantic, configuration, and operational layers against the staged `pumapy==7.1.0` catalogue (`require_live_devices=False`).

### Operation KEYSTONE deliverables index

- [Execution policy matrix](EXECUTION_POLICY_MATRIX.md)
- [Dependency security report](DEPENDENCY_SECURITY_REPORT.md)
- [Performance and correctness](PERFORMANCE_CORRECTNESS.md)
- [Residual risk register](RESIDUAL_RISK_REGISTER.md)
- [Physical acceptance pack](PHYSICAL_ACCEPTANCE_PACK.md)
- [Final independent review](FINAL_INDEPENDENT_REVIEW.md)
- [Final release assurance](FINAL_RELEASE_ASSURANCE.md) (this document)

## 5. Remaining external constraints and next gate

Zero internally correctable defects remain open on `f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731`. Remaining items are strictly external or contract-pinned:

- **`HW-01` (`BLOCKED-HARDWARE` / `PENDING`):** Gate J physical acceptance on dedicated laboratory Android, Apple Silicon Mac, and USB-connected iPhone hardware. Mandatory blocker for General Availability.
- **`SC-03` (`UPSTREAM-CONSTRAINED`):** Five `pumapy==7.1.0`-pinned transitive advisories with zero compatible patch releases on PyPI as of `2027-01-01T18:10:27Z`; documented reachability and mitigations in [Dependency security report](DEPENDENCY_SECURITY_REPORT.md).
- **Contract-pinned / feature-freeze deferrals:** `BAS-L01` (strict bare `export-package.zip` contract), `BAS-L02` (single-step manual stepping boundary), and `F-05` (independent RC4 diagnostic-kit provenance).
