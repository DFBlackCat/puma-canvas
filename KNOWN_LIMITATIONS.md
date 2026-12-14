# Known Limitations & Forensic Positioning

PUMA Canvas (`0.1.0-alpha.0`) is an **experimental alpha companion workbench** for structured forensic testbench experimentation. Practitioners and peer reviewers should read these boundaries carefully before relying on Canvas outputs in validation workflows.

---

## 1. Explicit Non-Claims

PUMA Canvas does **not** claim or confer:

- **ISO/IEC 17025 accreditation** of workflows, methods, tools, or laboratory records.
- **Forensic Science Regulator (FSR) approval** or statutory compliance sign-off.
- **Universal Android or iOS device compatibility** across OEM customisations, security patches, or OS updates.
- **Complete or error-free application support** beyond the specific package versions pinned and tested by NFI PUMA `7.1.0`.
- **Independent verification merely because automation succeeded:** A runner exit code of `0` means only that the script finished without raising a Python/Appium error.
- **Formal validation beyond actual tested scope:** Synthetic fixtures exercise Canvas logic, UI contracts, persistence, and export formatting; they never prove physical handset behaviour.

---

## 2. Forensic Truth Model (7 Distinct Dimensions)

Canvas separates seven distinct stages in its records, inspector, and exports so automated execution results cannot be mistaken for validated ground truth:

1. **Planned activity:** What the practitioner authored on the canvas at the snapshotted scenario revision.
2. **Attempted activity:** Which steps and repetitions were actually dispatched (including `not_attempted` / `skipped` / `cancelled` records when execution halted early).
3. **Runner return:** Whether the PUMA / Appium step script returned exit code `0` (`Returned`) or raised an error (`Failed` / `Uncertain`).
4. **Observed outcome:** Evidence captured at step completion or partial failure (screenshots, XML hierarchy, `puma_gtl.log`, console output) and machine assertions, recorded explicitly as *not confirmed* when unverified.
5. **Practitioner confirmation:** Human judgement recorded against a specific attempt hash (`Confirmed` — *I observed the intended activity*; `Rejected` — *The intended activity did not occur*; or `Unable to confirm`). Batch review excludes failed, earlier-failed, and earlier-rejected attempts from bulk confirmation.
6. **Independent verification:** External assurance / secondary validation (`Independently verified` vs `Not independently verified`). Neither runner return (`0`) nor practitioner confirmation promotes a step to independently verified.
7. **Evidence integrity:** File-level `SHA-256` digests are computed locally when artefacts are indexed or exported (`verified`, `hash_mismatch`, `missing`, `unhashed`, `degraded`) and written into `SHA256SUMS.txt` ZIP manifests (alongside optional local hash-chained `ledger.jsonl` execution logs). Matching digests confirm byte-for-byte consistency against the locally recorded digest since indexing/export — detecting accidental corruption or post-indexing modification when the database record or `SHA256SUMS.txt` remains intact. Because hashes are computed unkeyed on the workstation after device capture rather than signed on-device or anchored to external write-once storage, integrity checks do **not** cryptographically prove non-tampering prior to indexing or against local filesystem + database co-modification, and never prove that an underlying physical action occurred as intended.

---

## 3. Application & Platform Limitations

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.
- **Google Maps (`26.49.00` vs `26.47.00` pin):** Official NFI PUMA `7.1.0` pins `google_maps` at `26.47.00`. On newer Google Maps builds (`26.49.00`), rotating search prompts replaced `@content-desc="Search here"`, causing `home_state` recognition failures unless the matching APK version is installed or upstream PUMA is updated.
- **Motorola Android 13 Settings (`COMPAT-SETTINGS-A13-MOTO`):** System Settings layouts and Wi-Fi / Display sub-screens vary across OEM Android skins; Settings automation may fail state detection on hardware outside PUMA `7.1.0`'s reference device environment.
- **Messaging applications (`WhatsApp`, `Telegram`, `Messaging`):** Automated messaging tests depend on active authenticated sessions, registered accounts, and approved recipient contacts. Where synthetic or dedicated lab test accounts are absent or restricted, messaging steps cannot be qualified on physical devices.
- **Physically unqualified integrations:** Presence of an action inside `docs/puma_app_capabilities.json` indicates that Canvas extracted its contract from NFI PUMA `7.1.0` source code. Catalogue availability does not imply tested execution capability; unless separately verified on your target handset build, physical compatibility remains `not_verified`.

---

## 4. Architectural & Alpha Workflow Boundaries

- **Sequential worker queue only:** Normal execution runs one active job/scenario at a time in a sequential worker queue (`wb.worker()`). Concurrent multi-device parallel runner dispatch is excluded.
- **No dynamic `Loop`, `Condition`, or `Parallel` nodes:** Control-flow block nodes are intentionally disabled (`Evolution & control flow`) in this experimental alpha; use per-action `Repeat`, scenario `Repeat ×N`, and directional edges (`on_success` / `on_failure`).
- **Step-through repetition:** Single-step mode (`mode="step"`) executes one attempt per step by design; per-action `repeat.count > 1` executes under `complete`, `selected`, and `repeat` modes.
- **Manual checkpoints during automation:** Actions representing manual intervention breakpoints record `Uncertain` / review pending cleanly rather than pausing a live Appium WebDriver session indefinitely.
- **Third-party application icons (`ui/assets/app-icons/`):** Application-specific and platform icons (`35` third-party PNGs) are retained in `0.1.0-alpha.0` for usability and application identification, are **explicitly excluded from the PUMA Canvas `EUPL-1.2` licensing grant**, and carry unresolved redistribution rights — attribution in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md) does not constitute permission. Canvas falls back automatically to built-in monogram badges if any third-party icon is absent.
- **Known UI parameter preservation defect (`alpha.1` fix planned):** Where a saved scenario references an action or parameter missing from the active catalogue, backend normalisation retains the stored inputs and blocks execution cleanly; however, opening that step's configuration card in `ui/canvas.js` and clicking Apply rebuilds `node.inputs` (and `node.session_inputs` / blueprint parameter values) purely from currently rendered form fields, silently discarding previously entered values for unavailable actions or removed parameters.
- **Offline `pumapy 7.1.0` advisories:** Locked dependencies preserve strict compatibility with `pumapy 7.1.0` compatible-release (`~=`) bounds and carry upstream PyPI advisories with code-path reachability assessed in [`SECURITY.md`](SECURITY.md).
