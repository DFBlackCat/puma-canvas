# Known Limitations and Forensic Positioning

**PUMA Canvas `0.5.0-beta.1` (Windows x64 + Android Beta)** supports scenario authoring, isolated local rehearsal, and direct Android execution via ADB and Appium on authorised test handsets. It is a **functional practitioner beta**, not a formally validated forensic method or `1.0` release. Always verify outcomes independently before relying on them in operational reporting.

---

## 1. Explicit non-claims

PUMA Canvas does **not** claim or confer:

- **Universal Android or iOS device compatibility** across OEM customisations, security patches, or OS updates.
- **Complete or error-free application support** beyond the package versions pinned and tested by NFI PUMA `7.1.0`.
- **Independent verification based on script completion:** Exit code `0` indicates only reported successful runner completion (the script finished without raising an unhandled Python or Appium error), not proof that the intended activity occurred on the device.
- **Formal validation beyond tested scope:** Synthetic fixtures exercise Canvas logic, UI contracts, persistence, and export formatting. They never prove physical handset behaviour.

---

## 2. Forensic truth model

Keep these dimensions distinct. Records may be absent or incomplete. Rehearsals cannot be signed off as handset observations:

| Dimension | Definition |
| --- | --- |
| **1. Planned activity** | The scenario authored on the canvas at the snapshotted revision. |
| **2. Attempted activity** | The steps and repetitions actually dispatched, including `not_attempted`, `skipped`, and `cancelled` records when a run stops early. Skipped and unattempted records are context, not attempts. |
| **3. Runner return** | Whether the PUMA/Appium script reported successful runner completion with exit code `0` (`Returned`) or raised an error (`Failed` / `Uncertain`). Exit code `0` is not proof of successful device activity. |
| **4. Observed outcome** | Artefacts captured at completion or partial failure (screenshots, XML hierarchy, `puma_gtl.log`, console output) and machine assertions, recorded explicitly as *not confirmed* when unverified. |
| **5. Practitioner confirmation** | Human judgement bound to a specific attempt hash: **Confirmed** (*I observed the intended activity*), **Rejected** (*The intended activity did not occur*), or **Unable to confirm**. Batch review excludes failed, earlier-failed, and earlier-rejected attempts. |
| **6. Independent verification** | External assurance or secondary validation (**Independently verified** vs **Not independently verified**). Neither runner return (`0`) nor practitioner confirmation promotes a step to independently verified. |
| **7. Evidence integrity** | Local file-level `SHA-256` digests computed when artefacts are indexed or exported (`verified`, `hash_mismatch`, `missing`, `unhashed`, `degraded`) and written into `SHA256SUMS.txt` ZIP manifests (alongside optional local hash-chained `ledger.jsonl` execution logs). |

> **Caution — Scope of local SHA-256 checks:** Matching digests confirm byte-for-byte consistency against the locally recorded digest since indexing or export, detecting accidental corruption or post-indexing modification when the database record or `SHA256SUMS.txt` remains intact. Because hashes are computed unkeyed on the workstation after device capture — rather than signed on-device or anchored to external write-once storage — they do **not** cryptographically prove non-tampering prior to indexing, do **not** detect co-modification of the local filesystem and database, and never prove that an underlying physical action occurred as intended.

---

## 3. Platform and application limitations

- **Android (Windows x64):** Functional via Quick Run (and optional strict bench profiles) over USB/Wireless ADB + Appium on dedicated test handsets. Observed live in solo and concurrent 2-phone runs on Moto G32 (Android 13); broader OEM/OS matrix testing remains ongoing.
- **iOS:** Action catalogue metadata is included, but physical iOS execution requires macOS, Xcode, and WebDriverAgent (`XCUITest`) and is **not supported on Windows**.
- **Google Maps (`26.49.00` vs `26.47.00` pin):** Official NFI PUMA `7.1.0` pins `google_maps` at `26.47.00`. On Google Maps `26.49.00`, rotating search prompts replaced `@content-desc="Search here"`, causing `home_state` detection failures unless the matching APK version is installed or upstream PUMA is updated.
- **Motorola Android 13 Settings (`COMPAT-SETTINGS-A13-MOTO`):** System settings layouts and Wi-Fi or Display sub-screens vary across OEM Android builds. Settings automation may fail state detection outside PUMA `7.1.0`'s reference device environment.
- **Messaging applications (`WhatsApp`, `Telegram`, `Messaging`):** Automated messaging tests require active authenticated sessions, registered accounts, and approved recipient contacts. Cross-app messaging soak testing beyond Chrome blueprints remains part of ongoing beta acceptance.
- **Catalogue availability vs tested compatibility:** Presence of an action in `docs/puma_app_capabilities.json` shows only that Canvas extracted its contract from NFI PUMA `7.1.0` source code. Catalogue availability does not imply tested execution capability; unless separately verified on your target handset build, physical compatibility remains `not_verified`.

---

## 4. Architectural and beta workflow boundaries

- **Quick Run & strict bench modes:** Windows Normal supports direct Quick Run for connected Android test handsets (requiring explicit `TEST DEVICE ONLY` confirmation and keeping cooperative locks, exact saved-plan SHA approval, single-use receipts, no automatic retry, and sticky quarantine active). Optional strict bench profiles remain available for lab-controlled environments.
- **Timeline editing scope (`0.5.0-beta.1`):** Phone Lanes supports sequential `Phone × Stage` ordering, SVG cross-track links, **`+ Next on [Phone]`** chaining, and drop-to-chain in `+ Next stage`. Interactive drag-to-retime, ripple delete, and track mute/lock are planned for `0.6-beta`.
- **No dynamic `Loop`, `Condition`, or `Parallel` blocks:** Control-flow block nodes remain disabled in this beta. Use per-action **Repeat**, scenario **Repeat ×N**, and directional edges (`on_success` / `on_failure`).
- **Single-step repetition:** Single-step mode (`mode="step"`) runs one attempt per step by design. Per-action `repeat.count > 1` runs under `complete`, `selected`, and `repeat` modes.
- **Manual breakpoints:** Actions representing manual intervention checkpoints record `Uncertain` / review pending rather than pausing a live Appium WebDriver session indefinitely.
- **Application icons (`ui/assets/app-icons/`):** `0.5.0-beta.1` source and recipient archives ship **23 original PUMA Canvas SVG cues** (`EUPL-1.2`) and the locally drawn `android_settings.png`, excluding the 33 historical third-party PNGs. Historical checkouts may still contain those PNGs; see [Third-party notices](THIRD_PARTY_NOTICES.md). Canvas falls back automatically to built-in monogram badges if any icon is absent.
- **Unavailable scenario parameters (remediated in `0.1.0-alpha.1`):** When a saved scenario or blueprint references an action or parameter absent from the active catalogue, Canvas preserves the stored parameter names, original JSON types, nested structures, and Magic Variable bindings across **Apply**, save/reload, export/reimport, and blueprint expansion, and displays them in an **Unavailable parameters** section with explicit confirmation-gated removal. Incompatible actions remain blocked from execution until a compatible catalogue is restored or the unavailable parameters are explicitly removed.
- **Upstream `pumapy 7.1.0` dependency advisories:** Locked dependencies preserve strict compatibility with `pumapy 7.1.0` compatible-release (`~=`) bounds and carry upstream PyPI advisories. Code-path reachability for every advisory is documented in [Security policy](SECURITY.md).
- **Playwright E2E QA refresh pending for `v1.0`:** Automated unit, invariant, export, and JS syntax checks run in CI (`151` tests + `46` JS checks). Ten legacy rows in `tests/windows_normal_candidate_qa.py` target pre-Wave-6 UI selectors and are scheduled to be refreshed before the `v1.0` freeze.


## 5. Beta verification boundaries

- **Forward testing only.** Native data directories are mode- and pin-specific. There is no automatic migration between major profile formats; keep earlier evidence and software untouched. The installer is not a transaction — if interrupted, install to a fresh destination.
- **Offline rehearsal vs physical execution.** Demonstration mode (`Start-PUMA-Canvas-Demo.ps1`) substitutes deterministic fixtures for local regression checks and never proves handset behaviour. Only Normal runs against physical Android devices produce handset evidence.
- **Independent observation required.** A returned command may not have achieved its aim. An error after an action may still have affected a test phone. Inspect before retrying (no automatic retry is performed). Neither a failed run nor a missing child record means nothing happened.
- **Partial integrity, not completeness.** `check_package.py` verifies archive digests, hashes, and consistency of recorded files. It does not cryptographically sign exports, prove the absence of missing events, or validate forensic parser outputs.
- **Sensitive data.** Portable scenarios, screenshots, logs and exported files may retain private text. Redaction is not guaranteed. Use only invented test data on dedicated test handsets and review the complete package before sharing.
- **Approval remains external.** Automated unit tests, CI checks, or browser smoke checks are not formal laboratory validation or independent examiner acceptance.
