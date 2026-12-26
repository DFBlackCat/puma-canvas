# PUMA Canvas & Quest — Non-Destructive Physical Handset Acceptance Protocol

**Protocol ID:** `PUMA-PHYS-ACC-v1.0`  
**Applies To:** PUMA Canvas (`0.8.0-beta.7` / `feat/operation-convergence`) & PUMA Quest Companion (`v3`/`v4`)  
**Current Execution Status:** **NOT EXECUTED** (strictly held during Christmas hardware freeze — zero physical handset mutations performed).

---

## 1. Pre-Execution Authorization & Safety Gates (HARD BLOCKERS)

Do **NOT** begin physical acceptance until a human operator verifies ALL 6 prerequisites:

1. **Exclusive Device Lease:** Target handset (e.g., dedicated Moto G32 `ZY22H6FWVS` or `ZY22HKPKHL`) is explicitly released from any other campaign and NOT on the active blocklist (`QuestVisible33`, port `5596`, or personal phones).
2. **No Personal Accounts / Data:** Confirm handset runs a clean research profile with zero personal SIM/carrier SMS messaging, zero personal cloud sync, and zero production forensic case data.
3. **Shared ADB Non-Disruption:** Never run `adb kill-server` or `adb start-server` while any other local campaign holds an ADB transport.
4. **NTP / Time Reference Check:** Record whether the Windows host clock is NTP-synchronized (`host_ntp_verified: true|false`) and capture 3 RTT-bracketed `adb -s <SERIAL> shell date +%s%3N` samples before and after the test run.
5. **Operation Janitor Preflight:** Run `powershell -File C:\Dev\operation-janitor\coordinator\janitor_coord.ps1 status` and verify `>= 4 GB` free RAM and zero conflicting emulator leases.
6. **Non-Destructive Scope Confirmation:** No factory wipes, no APK uninstalls of system/user apps, no OS setting mutations unless explicitly testing an isolated test profile.

---

## 2. 10-Step Physical Acceptance Checklist

| Step | Component | Action | Objective Pass Criterion | Abort / Fail Trigger |
|---:|---|---|---|---|
| 1 | **Hardware Identity** | Read `ro.serialno`, `ro.build.fingerprint`, Android SDK, battery, `/data` free space via read-only `adb shell getprop` | Single canonical `PhysicalDevice` created; wireless/USB aliases deduplicated | Generic serial (`unknown`) or unapproved serial detected |
| 2 | **Clock Baseline** | Measure 3 RTT-bracketed device-vs-host clock offset samples | Min-RTT offset recorded with uncertainty `±(RTT/2)` and `host_ntp_verified` flag | RTT `> 2000 ms` or unreadable clock |
| 3 | **Appium Session** | Attach Appium `3.6.0` UiAutomator2 session (`noReset: true`) to target test app | `session_created: true`, valid XML hierarchy dump (`> 0` elements), clean `quit()` | Session hangs `> 30s` or leaves zombie UiAutomator2 process |
| 4 | **Quest Pairing (ECDH v2)** | Pair Quest v4 Companion using zero-plaintext ECDH P-256 + `device_code_proof` mutual auth | Mutual auth verified; `pair-*.req.json` & `pair-*.resp.json` cleaned in `finally`; zero plaintext secrets on disk | Missing/mismatched `device_code_proof` or leaked secret |
| 5 | **Canvas Blueprint Replay** | Compile & replay 1 bounded blueprint (`browser_activity` or `file_lifecycle` on synthetic test profile) | Every step transitions cleanly; Journal records `intended`, `execution_reported`, and `observed` rows separately | Unhandled exception or blind retry after `activity_attempted` |
| 6 | **Candidate Adapter Probe** | Exercise 1 read-only inspection action on a candidate adapter (`android_files` / `contacts` / `calendar`) | Selector hit verified on real UI hierarchy; exact app `versionName`/`versionCode` pinned | Brittle selector miss -> capture reproducible failure bundle `.zip` |
| 7 | **Failure Bundle & 3-Way Triage** | Deliberately trigger 1 safe negative control (e.g., missing test element timeout) | Diagnostics classifies as `automation_failure` (not `forensic_interpretation`); failure bundle `.zip` passes SHA-256 check with zero leaked secrets | Secret leaked in bundle or wrong failure category |
| 8 | **OpenVAL Lifecycle Ingest** | Ingest run artifacts into isolated OpenVAL temp DB (`mode=ro` on Canvas DB) | Canvas DB SHA-256 unchanged; OpenVAL exports valid CASE/UCO 1.3 + `verify_evidence_bundle_zip() == true`; 31 triggers intact | Any mutation to source Canvas DB or broken ZIP manifest |
| 9 | **SYNOD Provenance Receipt** | Emit `examination_manifest` + run standalone `synod-hash-verify` | `verified: true`, `semantic_correctness: NOT_ESTABLISHED_BY_HASH`, `double_counted_bytes: 0` | Path traversal, digest mismatch, or overclaimed semantic status |
| 10 | **Cleanup & Signed Receipt** | Release device lease, verify handset returned to idle state, write JSON acceptance receipt | Receipt records `hardware_serial`, `android_sdk`, `app_versions`, `clock_offset_ms`, `host_ntp_verified`, `record_sha256` | Any residual lock, orphan process, or unverified cleanup |

---

## 3. Promotion Rules (Strict Honesty)

- Completing Steps 1–10 on **one** handset upgrades only the **tested app version + Android API pair** from `compiled` to `replayed`.
- Upgrading to `independently_verified` additionally requires **independent forensic acquisition + independent parser reconciliation** (e.g., OpenVAL + SYNOD `reconciliation_result` + licensed commercial or independent open-source parser) confirming the expected artefact was actually written and parsed accurately on storage.
- **No synthetic test, emulator run, or unit test may ever set `physically_verified: true`.**
