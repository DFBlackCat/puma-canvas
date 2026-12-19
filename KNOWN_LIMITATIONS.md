# Known Limitations and Forensic Positioning

This private PUMA Canvas qualification build supports authoring and isolated rehearsal. Physical dispatch is blocked pending admission and current hardware qualification. Do not use it for operational casework or rely on it as a validated method.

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

- **Android:** An earlier alpha reported use of a Moto G32 running Android 13. Physical acceptance is deferred and was not run for this release.
- **iOS:** Action catalogue included. Physical-device execution has not been tested for this release.
- **Google Maps (`26.49.00` vs `26.47.00` pin):** Official NFI PUMA `7.1.0` pins `google_maps` at `26.47.00`. On Google Maps `26.49.00`, rotating search prompts replaced `@content-desc="Search here"`, causing `home_state` detection failures unless the matching APK version is installed or upstream PUMA is updated.
- **Motorola Android 13 Settings (`COMPAT-SETTINGS-A13-MOTO`):** System settings layouts and Wi-Fi or Display sub-screens vary across OEM Android builds. Settings automation may fail state detection outside PUMA `7.1.0`'s reference device environment.
- **Messaging applications (`WhatsApp`, `Telegram`, `Messaging`):** Automated messaging tests require active authenticated sessions, registered accounts, and approved recipient contacts. Where dedicated lab test accounts are absent or restricted, messaging steps cannot be qualified on physical devices.
- **Catalogue availability vs tested compatibility:** Presence of an action in `docs/puma_app_capabilities.json` shows only that Canvas extracted its contract from NFI PUMA `7.1.0` source code. Catalogue availability does not imply tested execution capability; unless separately verified on your target handset build, physical compatibility remains `not_verified`.

---

## 4. Architectural and alpha workflow boundaries

- **Physical execution is not qualified:** Demo fixtures are isolated. Real handset execution, live ordering and concurrent handset dispatch are open release gates.
- **No dynamic `Loop`, `Condition`, or `Parallel` blocks:** Control-flow block nodes are disabled under **...** → **Evolution & control flow** in this alpha. Use per-action **Repeat**, scenario **Repeat ×N**, and directional edges (`on_success` / `on_failure`).
- **Single-step repetition:** Single-step mode (`mode="step"`) runs one attempt per step by design. Per-action `repeat.count > 1` runs under `complete`, `selected`, and `repeat` modes.
- **Manual breakpoints:** Actions representing manual intervention checkpoints record `Uncertain` / review pending rather than pausing a live Appium WebDriver session indefinitely.
- **Third-party application icons (`ui/assets/app-icons/`):** Application-specific and platform icons (`33` third-party PNGs alongside locally drawn `android_settings.png`) were present in the alpha. This candidate’s source and recipient archives exclude the 33 third-party PNGs; a full historical checkout may still contain them. They are **explicitly excluded from the PUMA Canvas `EUPL-1.2` licensing grant** and carry unresolved redistribution rights; attribution in [Third-party notices](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md) does not constitute permission. Canvas falls back automatically to built-in monogram badges if any third-party icon is absent.
- **Unavailable scenario parameters (remediated in `0.1.0-alpha.1`):** When a saved scenario or blueprint references an action or parameter absent from the active catalogue, Canvas preserves the stored parameter names, original JSON types, nested structures, and Magic Variable bindings across **Apply**, save/reload, export/reimport, and blueprint expansion, and displays them in an **Unavailable parameters** section with explicit confirmation-gated removal. Incompatible actions remain blocked from execution until a compatible catalogue is restored or the unavailable parameters are explicitly removed.
- **Upstream `pumapy 7.1.0` dependency advisories:** Locked dependencies preserve strict compatibility with `pumapy 7.1.0` compatible-release (`~=`) bounds and carry upstream PyPI advisories. Code-path reachability for every advisory is documented in [Security policy](SECURITY.md).


## 5. Current qualification boundaries

- **Forward testing only.** Native data directories are mode- and pin-specific. There is no qualified migration; keep earlier evidence and software untouched. The installer is not a transaction. A partial installation needs a new destination.
- **Limited simulation.** The offline exercise substitutes a deterministic final action. A simulated page miss is not a DNS test, a browser failure or an observation from a phone. The example's versions describe fixtures. No physical version check is inferred.
- **Independent observation required.** A returned command may not have achieved its aim. An error after an action may still have affected a test phone. Inspect before retrying. Neither a failed run nor a missing child record means nothing happened.
- **Partial integrity, not completeness.** The offline checker is not a signature or a comprehensive verifier for non-demo adapters. Keep independent digests and observations. It does not discover unrecorded actions or check acquisition and decoding.
- **Sensitive data.** Portable scenarios, screenshots, logs and exported files may retain private text. Redaction is not guaranteed. Use only invented test data and review the complete package before sharing.
- **Approval remains external.** A successful script, accessibility sample or browser journey is not human acceptance. Earlier Windows x64 install and fallback receipts apply only to the exact builds named in them. This build needs its own platform proof, physical execution and independent examiner acceptance.
