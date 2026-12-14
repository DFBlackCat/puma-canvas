# Known Limitations and Forensic Positioning

PUMA Canvas (`0.1.0-alpha.0`) is an **experimental alpha** companion workbench for structured forensic testbench experimentation. Review these boundaries before relying on Canvas outputs in validation or case-support workflows.

---

## 1. Explicit non-claims

PUMA Canvas does **not** claim or confer:

- **ISO/IEC 17025 accreditation** of workflows, methods, tools, or laboratory records.
- **Forensic Science Regulator (FSR) approval** or statutory compliance sign-off.
- **Universal Android or iOS device compatibility** across OEM customisations, security patches, or OS updates.
- **Complete or error-free application support** beyond the package versions pinned and tested by NFI PUMA `7.1.0`.
- **Independent verification based on script completion:** Exit code `0` indicates only reported successful runner completion (the script finished without raising an unhandled Python or Appium error), not proof that the intended activity occurred on the device.
- **Formal validation beyond tested scope:** Synthetic fixtures exercise Canvas logic, UI contracts, persistence, and export formatting. They never prove physical handset behaviour.

---

## 2. Forensic truth model

Canvas records seven distinct dimensions in its database, Execution Inspector, and exports so automated execution status is never mistaken for validated ground truth:

| Dimension | Definition |
| --- | --- |
| **1. Planned activity** | The scenario authored on the canvas at the snapshotted revision. |
| **2. Attempted activity** | The steps and repetitions actually dispatched, including `not_attempted`, `skipped`, and `cancelled` records when a run stops early. |
| **3. Runner return** | Whether the PUMA/Appium script reported successful runner completion with exit code `0` (`Returned`) or raised an error (`Failed` / `Uncertain`). Exit code `0` is not proof of successful device activity. |
| **4. Observed outcome** | Artefacts captured at completion or partial failure (screenshots, XML hierarchy, `puma_gtl.log`, console output) and machine assertions, recorded explicitly as *not confirmed* when unverified. |
| **5. Practitioner confirmation** | Human judgement bound to a specific attempt hash: **Confirmed** (*I observed the intended activity*), **Rejected** (*The intended activity did not occur*), or **Unable to confirm**. Batch review excludes failed, earlier-failed, and earlier-rejected attempts. |
| **6. Independent verification** | External assurance or secondary validation (**Independently verified** vs **Not independently verified**). Neither runner return (`0`) nor practitioner confirmation promotes a step to independently verified. |
| **7. Evidence integrity** | Local file-level `SHA-256` digests computed when artefacts are indexed or exported (`verified`, `hash_mismatch`, `missing`, `unhashed`, `degraded`) and written into `SHA256SUMS.txt` ZIP manifests (alongside optional local hash-chained `ledger.jsonl` execution logs). |

> **Caution — Scope of local SHA-256 checks:** Matching digests confirm byte-for-byte consistency against the locally recorded digest since indexing or export, detecting accidental corruption or post-indexing modification when the database record or `SHA256SUMS.txt` remains intact. Because hashes are computed unkeyed on the workstation after device capture — rather than signed on-device or anchored to external write-once storage — they do **not** cryptographically prove non-tampering prior to indexing, do **not** detect co-modification of the local filesystem and database, and never prove that an underlying physical action occurred as intended.

---

## 3. Platform and application limitations

- **Android:** Physical-device execution tested on a Motorola Moto G32 running Android 13. Wider device and application compatibility has not been established.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.
- **Google Maps (`26.49.00` vs `26.47.00` pin):** Official NFI PUMA `7.1.0` pins `google_maps` at `26.47.00`. On Google Maps `26.49.00`, rotating search prompts replaced `@content-desc="Search here"`, causing `home_state` detection failures unless the matching APK version is installed or upstream PUMA is updated.
- **Motorola Android 13 Settings (`COMPAT-SETTINGS-A13-MOTO`):** System settings layouts and Wi-Fi or Display sub-screens vary across OEM Android builds. Settings automation may fail state detection outside PUMA `7.1.0`'s reference device environment.
- **Messaging applications (`WhatsApp`, `Telegram`, `Messaging`):** Automated messaging tests require active authenticated sessions, registered accounts, and approved recipient contacts. Where dedicated lab test accounts are absent or restricted, messaging steps cannot be qualified on physical devices.
- **Catalogue availability vs tested compatibility:** Presence of an action in `docs/puma_app_capabilities.json` shows only that Canvas extracted its contract from NFI PUMA `7.1.0` source code. Catalogue availability does not imply tested execution capability; unless separately verified on your target handset build, physical compatibility remains `not_verified`.

---

## 4. Architectural and alpha workflow boundaries

- **Sequential execution only:** Normal execution runs one active job at a time in a single sequential worker queue (`wb.worker()`). Concurrent multi-device parallel dispatch is excluded.
- **No dynamic `Loop`, `Condition`, or `Parallel` blocks:** Control-flow block nodes are disabled under **...** → **Evolution & control flow** in this alpha. Use per-action **Repeat**, scenario **Repeat ×N**, and directional edges (`on_success` / `on_failure`).
- **Single-step repetition:** Single-step mode (`mode="step"`) runs one attempt per step by design. Per-action `repeat.count > 1` runs under `complete`, `selected`, and `repeat` modes.
- **Manual breakpoints:** Actions representing manual intervention checkpoints record `Uncertain` / review pending rather than pausing a live Appium WebDriver session indefinitely.
- **Third-party application icons (`ui/assets/app-icons/`):** Application-specific and platform icons (`33` third-party PNGs alongside locally drawn `android_settings.png`) are retained in `0.1.0-alpha.0` for usability and application identification. They are **explicitly excluded from the PUMA Canvas `EUPL-1.2` licensing grant** and carry unresolved redistribution rights; attribution in [Third-party notices](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md) does not constitute permission. Canvas falls back automatically to built-in monogram badges if any third-party icon is absent.
- **Known UI parameter preservation defect (`0.1.0-alpha.1` fix planned):** When a saved scenario references an action or parameter missing from the active catalogue, backend normalisation retains the stored inputs and blocks execution cleanly. However, opening that step's configuration card in `ui/canvas.js` and selecting **Apply** rebuilds `node.inputs` (and `node.session_inputs` or blueprint parameter values) strictly from currently rendered form fields, silently discarding previously saved values for unavailable actions or removed parameters.
- **Upstream `pumapy 7.1.0` dependency advisories:** Locked dependencies preserve strict compatibility with `pumapy 7.1.0` compatible-release (`~=`) bounds and carry upstream PyPI advisories. Code-path reachability for every advisory is documented in [Security policy](SECURITY.md).
