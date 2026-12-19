# Platform Support and Known Limitations

**PUMA Canvas `0.5.0-beta.1`** runs on Windows x64 and generates realistic mobile ground-truth and training data on Android devices over ADB and Appium, built on NFI PUMA `7.1.0`. This page lists current platform support, known app and OS quirks, and beta boundaries so you can plan your workflows smoothly.

---

## Platform support

- **Windows x64 + Android:** Supported via USB or Wireless ADB and loopback Appium (`127.0.0.1:4723`). Solo and concurrent two-phone runs work on Moto G32 (Android 13), and broader OEM/OS coverage continues to expand.
- **iOS:** Action catalogue metadata is bundled, but physical iOS execution requires macOS, Xcode, and WebDriverAgent (`XCUITest`) and is unavailable on Windows.

---

## Known app and device quirks (NFI PUMA `7.1.0`)

- **App-version drift:** When an installed app on your phone differs from the version pinned in NFI PUMA `7.1.0`, Canvas flags the difference clearly and lets you continue in one click while recording the actual installed version in the run output.
- **Google Maps (`26.49.00` vs `26.47.00`):** Official NFI PUMA `7.1.0` pins `google_maps` at `26.47.00`. On `26.49.00`, rotating search prompts replaced `@content-desc="Search here"`, which can trigger `home_state` failures until you install `26.47.00` or upstream PUMA updates the selector.
- **OEM Android Settings layouts:** System settings screens (such as Wi-Fi and Display) differ across OEM skins like Motorola Android 13, so some Settings steps may behave differently outside PUMA `7.1.0`'s reference layouts.
- **Messaging apps (`WhatsApp`, `Telegram`, `Messaging`):** Automated messaging flows need signed-in accounts and existing contacts configured on the target handsets.
- **Catalogue entries:** `docs/puma_app_capabilities.json` lists every action contract extracted from NFI PUMA `7.1.0`. Behaviour on any specific OS build or app version depends on that device's UI layout.

---

## Current beta boundaries

- **Quick Run and optional strict bench profiles:** Quick Run lets you connect Android handsets and run straight from a saved plan while keeping device locks, exact saved-plan approval, single-use receipts, no automatic retry, and post-interruption hold recovery active. Strict bench profiles (`-ReviewedBenchProfileSha256`) remain available as an option when you want locked run configurations.
- **Phone Lanes timeline (`0.5.0-beta.1`):** Supports sequential `Phone × Stage` ordering, SVG cross-track links, **`+ Next on [Phone]`** chaining, and drop-to-chain in `+ Next stage`. Interactive drag-to-retime, ripple delete, and track mute/lock are planned for `0.6-beta`.
- **Control-flow blocks:** **Loop**, **Condition**, and **Parallel** blocks are disabled in this beta. Use per-action **Repeat**, scenario **Repeat ×N**, and directional edges (`always`, `on_success`, `on_failure`).
- **Single-step mode:** Single-step runs execute one attempt per step. Per-action `repeat.count > 1` applies under **Run complete scenario**, **Run selected actions**, and **Repeat scenario**.
- **Manual checkpoints:** Manual checkpoint steps record your note and mark the step for review instead of holding an Appium session open indefinitely.
- **Unavailable parameters:** If a saved scenario or blueprint uses an action or parameter absent from the active catalogue, Canvas keeps the parameter name, JSON type, nested structure, and Magic Variable bindings intact across **Apply**, save/reload, export/import, and blueprint expansion. You can review or remove them explicitly under **Unavailable parameters**.
- **Application icons (`ui/assets/app-icons/`):** Source and recipient archives ship **23 original PUMA Canvas SVG icons** (`EUPL-1.2`) plus `android_settings.png`, excluding the 33 historical third-party PNGs. Built-in monogram badges cover any unmapped app automatically. See [Third-party notices](THIRD_PARTY_NOTICES.md).
- **Upstream `pumapy 7.1.0` dependencies:** Locked dependencies keep strict compatibility with `pumapy 7.1.0` version bounds. Code-path reachability for upstream PyPI advisories is documented in [Security policy](SECURITY.md).
- **Install isolation:** Install each new beta release into a fresh destination folder. Data directories are tied to a specific mode and Native pin, and interrupted installs should be re-run into a new empty folder.
- **UI test refresh:** The automated suite includes 151 Python tests and 46 JS syntax checks. Ten older rows in `tests/windows_normal_candidate_qa.py` target pre-Wave-6 selectors and are scheduled for update before `1.0`.
