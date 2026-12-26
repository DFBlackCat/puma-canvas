# PUMA Canvas `0.8.0-beta.7` — Community Release Notes & Practitioner Readiness

**Status:** Local Pre-Release Candidate (NOT published remotely)  
**Preserved Maturity Release Candidate:** `rc/wada-179-maturity-candidate` (`8f79f3cbd77aa4cf206e6418663b4733e7c53ec4`)  
**Ecosystem Expansion Branch:** `feat/operation-ecosystem` (`3af3b65`)  
**Portfolio Convergence Branch:** `feat/operation-convergence`  
**Licence & Offline Guarantee:** Local-first, zero external CDNs, zero cloud telemetry, zero forced accounts.

---

## 1. What PUMA Canvas Delivers Today

PUMA Canvas is an open, local-first mobile scenario authoring, execution diagnostics, and ground-truth generation workbench built for digital forensic practitioners and researchers.

| Capability Area | Verified Tier | Executable Evidence |
|---|---|---|
| **Sanzo Wada 179 Visual Architecture** | Tested (UI + Playwright) | All 5 workspaces (Home, Device Manager, Library, Build, Journal) + full modal/dialogue coverage; WCAG AA contrast verified; `0` console errors |
| **Core Regression Suite (`rc/wada-179-maturity-candidate`)** | Tested (`458/458 PASS`) | Detached `.venv` `unittest` directly against `8f79f3c`; verified source ZIP + SHA-256 manifest + `-ReviewOnly` installer receipt |
| **21-App Capability Audit & 6 Candidate Adapters** | Tested (`candidate_unverified_physically`) | `6` Upstream NFI PUMA 7.1.0 + `9` Local Research + `6` documented candidate adapters (`android_files`, `contacts`, `calendar`, `google_messages`, `google_photos`, `signal`) |
| **18-Domain Forensic Blueprint Library** | Compiled & Tested (`authored`/`compiled`) | All 18 forensic research domains with prerequisites, typed params, expected observations, limitations, cleanup, verification requirements, and `PUMABP1:` wire export |
| **Advanced Authoring & 3-Way Diagnostics** | Tested (Unit + Live HTTP) | Typed variables (`secret_ref` guard), bounded loops (`<= 50`), multi-device barriers, structural scenario diff, zero-device rehearsal (`POST /api/ecosystem/scenarios/rehearse`), strict 3-way failure classification (`automation_failure`, `application_behaviour`, `forensic_interpretation`), redacted SHA-256 failure bundle `.zip` |
| **Portfolio Interoperability** | Tested Offline | `PUMA Quest v3/v4` (`hybrid-gt-v1` rev 1.0/1.1, `quest-bridge-v2`, `PUMABP1:`), `SYNOD 1.0.0` (`experiment_definition`, `finding_lineage`, `verification_receipt`, `reconciliation_result`), `OpenVAL`, `VERDICT`, `Ten-Heads` |
| **Physical Handset Acceptance (v0.8.0-beta.7)** | **NOT YET EXECUTED** | Strictly hands-off during Christmas freeze; gated by [`PHYSICAL_ACCEPTANCE_PROTOCOL.md`](PHYSICAL_ACCEPTANCE_PROTOCOL.md) |

---

## 2. Explicit Scientific & Epistemic Boundaries

1. **Execution Success ≠ Forensic Artefact Verification:** A passing PUMA Canvas scenario run proves only that automation commands completed without UI error. Independent acquisition and parser reconciliation (OpenVAL / SYNOD / VERDICT) are mandatory before claiming any artefact was created, persisted, or decoded accurately.
2. **Candidate Adapters Are Not Physically Accepted:** The `6` newly documented candidate adapters remain tagged `candidate_unverified_physically`. Carrier SMS sends and unauthorized Signal writes are blocked by default.
3. **Desktop Platforms Belong to OpenVAL:** PUMA Canvas remains mobile-first (`android`, experimental `ios`). Windows, macOS, and Linux automation boundaries intentionally fail closed in Canvas and defer cross-platform validation to OpenVAL.

---

## 3. Clean Local Quickstart (Windows)

```powershell
# 1. Verify archive integrity (if installing from RC-8f79f3c-Verified)
.\Install-PUMA-Canvas-Native.ps1 -ReviewOnly

# 2. Run the full detached regression suite (no live devices required)
$env:PUMA_RESEARCH_ROOT = ""
& .venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"

# 3. Launch local loopback server
& .venv\Scripts\python.exe server.py --port 50450 --no-browser
```

---

## 4. Known Limitations & Remaining Human Gates Before Public Tagging

- **Physical Handset Acceptance:** Execute [`PHYSICAL_ACCEPTANCE_PROTOCOL.md`](PHYSICAL_ACCEPTANCE_PROTOCOL.md) on an exclusively leased Android handset (e.g. Moto G32) before upgrading any candidate adapter or blueprint past `compiled`.
- **Upstream Licence Sign-Off:** Confirm repository licence headers and third-party notices prior to any public GitHub push.
- **Commercial Tool Comparison:** Commercial parser fixtures (`Cellebrite PA`, `Magnet AXIOM`, `MSAB XRY`) require licensed practitioner runs; synthetic fixtures are strictly marked `vendor_verified: false`.
