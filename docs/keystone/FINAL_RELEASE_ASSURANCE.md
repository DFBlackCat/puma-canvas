# Final release assurance (`0.9.0-rc.7`, Operation KEYSTONE)

Status: Consolidated release-assurance report for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`), pinned to official Netherlands Forensic Institute `pumapy==7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`; zero edits inside `puma/`).

## 1. Five separate readiness verdicts

| Scope | Verdict | Rationale |
| --- | --- | --- |
| 1. Engineering readiness | **`GO`** (pending final Wave 3 regression and Wave 4 independent review) | Baseline `6459b10` passes BASTION Gate I (`APPROVED-WITH-MINOR-FINDINGS`); Operation KEYSTONE Wave 2 remediates `BAS-L07(a)` (High), `CE1` to `CE19`, cache mutation/growth hazards, launcher isolation, Windows `$runtimeFiles`, and documentation defects; live OSV scan completed. |
| 2. Android physical readiness | **`CONDITIONAL GO`** | Ready for Gate J physical acceptance on dedicated laboratory Android hardware (`tier1_android_baseline.json`, `tier3_intervention_recovery.json`); physical execution remains `PENDING`. |
| 3. macOS and iPhone physical readiness | **`CONDITIONAL GO`** | Ready for Gate J physical acceptance on dedicated Apple Silicon Mac and USB-connected iPhone (`tier2_ios_safari_maps_drift.json`); physical execution remains `PENDING`. |
| 4. Mixed-platform readiness | **`CONDITIONAL GO`** | Ready for Gate J mixed-platform, OBSERVER Case 12, and export parity checks (`tier4_mixed_observer_export.json`); physical execution remains `PENDING`. |
| 5. General availability readiness | **`NO-GO`** | Blocked strictly on Gate J physical hardware acceptance across dedicated laboratory Android, Apple Silicon Mac, and iPhone devices. Do not promote `0.9.0-rc.7` to GA. |

## 2. Release identity and Wave 3/4 tracking placeholders

| Field | Value |
| --- | --- |
| Release version and stage | `0.9.0-rc.7` (`preliminary_v1_candidate`) |
| Operation KEYSTONE baseline commit | `6459b102c3a7429730de066a780eaf419142e7f0` |
| Pinned upstream `puma/` commit | `2692ddc896c624d12ea8f8c877948992375cb877` (zero edits) |
| Final Wave 2/3 commit SHA | `[TO BE UPDATED IN WAVE 3/4]` |
| Final Wave 2/3 Git tree hash | `[TO BE UPDATED IN WAVE 3/4]` |
| Wave 3 full regression counts and `29/29` skip enumeration | `[TO BE UPDATED IN WAVE 3/4]` |
| Wave 4 `FINAL_INDEPENDENT_REVIEW.md` verdict | `[TO BE UPDATED IN WAVE 3/4]` |
| Baseline archive SHA-256 (`6459b10`, `428/428` members) | `d9169c4cc327fc51147f2bb8b864e8ca3e106ccef2b2c843a4fb10652888c159` |
| Final double-build archive SHA-256 | `[TO BE UPDATED IN WAVE 3/4]` |

## 3. Baseline `6459b10` metrics versus Wave 2 remediation

### Baseline metrics (clearly labelled as baseline `6459b10`)

- **BASTION Gate I (`0943106`):** `APPROVED-WITH-MINOR-FINDINGS` (`0` Critical, `0` High, `2` Medium closed in `6459b10`, `7` Low; `BAS-L07(a)` escalated to High in KEYSTONE Wave 1 and closed in Wave 2).
- **Combined BASTION reviewer suite (`6459b10` prior to KEYSTONE Wave 2):** `84/84 OK` (`tests.test_bastion_policy_and_crash`, `tests.test_bastion_export_parity`, `tests.test_intervention_backend`, `tests.test_voice_batch_fixes`, `tests.test_v062_hybrid_journal`, `tests.test_docs_integrity`).
- **Python module count:** `116` package modules under `puma_canvas/` plus `34` root Python modules (`README.md` corrected from `115` to `116`).
- **Lockfiles and live OSV scan (`2027-01-01T16:29:21Z`):** `33/33` Windows x64 wheels SHA-256 verified; exact `31/31` Darwin ARM64 subset (`cffi==2.1.1` and `pycparser==3.12` Windows-only). Five `pumapy==7.1.0`-pinned advisories triaged (`pillow==13.0.0`, `geopy==2.4.1`, `requests==2.32.5`, `urllib3==2.6.3`, `setuptools==80.9.0`), all unreachable or proxy/external-call conditioned; DevEnv-only `pip==24.2` disclosed (`6` CVEs, excluded from runtime lockfiles).
- **Baseline performance (`6459b10`):** Honest attribution recorded in [Performance and correctness](PERFORMANCE_CORRECTNESS.md) (`action_catalog` `44.9x` to `62.5x` missing-`.git` skip, `1,662.9x` staged warm; `validate_scenario` `47.5x` closed-port Windows timeout skip versus `0.79x` mocked ready; `get_expected_outcomes_batch` `220.6x` real win; `ensure_schema` `1.5x` to `6.3x` DDL elimination). Post-`deepcopy` warm measurement: `[TO BE UPDATED IN WAVE 3/4]`.
- **Acceptance scenario JSONs:** All four files under `docs/keystone/acceptance_scenarios/` validated with `valid=True`, `logical_valid=True`, and `0` errors across semantic, configuration, and operational layers against the staged `pumapy==7.1.0` catalogue (`require_live_devices=False`).

### Operation KEYSTONE deliverables index

- [Execution policy matrix](EXECUTION_POLICY_MATRIX.md)
- [Dependency security report](DEPENDENCY_SECURITY_REPORT.md)
- [Performance and correctness](PERFORMANCE_CORRECTNESS.md)
- [Residual risk register](RESIDUAL_RISK_REGISTER.md)
- [Physical acceptance pack](PHYSICAL_ACCEPTANCE_PACK.md)
- [Final release assurance](FINAL_RELEASE_ASSURANCE.md) (this document)

## 4. Open blocker and next gate

The single release blocker preventing General Availability is **Gate J physical acceptance** (`HW-01`) on dedicated laboratory hardware. Execute Tiers 1 to 4 from [Physical acceptance pack](PHYSICAL_ACCEPTANCE_PACK.md), record sanitised results in [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md), and retain laboratory evidence outside Git prior to tagging any GA release.
