# Platform Support and Known Limitations

**PUMA Canvas `0.6.0-beta.2`** runs on Windows x64 and drives real Android phones over ADB and Appium, built on NFI PUMA `7.1.0`. This page lists platform support, known app quirks, and current beta boundaries so you can plan your runs smoothly.

---

## Platform support

- **Windows x64 + Android:** Supported via USB or Wireless ADB and loopback Appium (`127.0.0.1:4723`). Solo and concurrent two-phone runs work on Moto G32 (Android 13), and broader OEM/OS coverage continues to expand.
- **iOS:** Action catalogue metadata is bundled, but physical iOS execution requires macOS, Xcode, and WebDriverAgent (`XCUITest`) and is unavailable on Windows.

---

## Known app and device quirks (NFI PUMA `7.1.0`)

- **Google Maps `en-GB` cycling directions:** On UK English (`en-GB`) handsets, Google Maps labels the bicycle tab `Cycling mode` rather than US English `Bicycling mode`. An upstream fix is open at [NetherlandsForensicInstitute/puma#362](https://github.com/NetherlandsForensicInstitute/puma/pull/362). Until NFI merges it and Canvas bumps its pinned PUMA version, switch the handset to **English (United States)** or skip cycling-direction steps on `en-GB` phones.
- **Google Maps (`26.49.00` vs `26.47.00`):** Pinned NFI PUMA `7.1.0` targets `google_maps` `26.47.00`. On newer versions, rotating search prompts replaced `@content-desc="Search here"`, which can affect `home_state` matching.
- **App-version drift:** When an installed app version differs from NFI PUMA `7.1.0`'s pin, Canvas highlights the difference clearly and lets you continue in one click while recording the actual installed version in **Journal** and exports.
- **OEM Android Settings layouts:** System settings screens vary across OEM skins (such as Motorola Android 13), so some Settings actions may behave differently outside PUMA `7.1.0`'s reference layouts.
- **Messaging apps (`WhatsApp`, `Telegram`, `Snapchat`, `Messaging`):** Automated messaging flows need signed-in accounts and existing contacts configured on the target phones.

---

## Current beta boundaries

- **Quick Run and optional strict profiles:** Quick Run runs straight from a saved plan with cooperative device locks, saved-plan approval, no automatic retry, always-visible **Stop**, and logged Phase-1 app-restart recovery when an app opens on an unrecognised screen before an action begins. Teardown anomalies surface as non-blocking notices unless you explicitly opt into a strict bench profile (`-ReviewedBenchProfileSha256`).
- **Build theme toggle:** **PUMA Journal** includes a manual Light/Dark/Auto switcher under **View ▾**. **Build** currently follows your OS `prefers-color-scheme` preference.
- **Journal fixed-width density at `1366×768`:** **Clean** view fits comfortably at `1366px` with no truncation. **Detailed** and **Technical** fit all 10–11 columns on screen with zero horizontal scrollbar, which trims long inner labels (such as `PHONE` or long session pills) until you drag those column headers wider.
- **Control-flow blocks:** **Loop**, **Condition**, and **Parallel** blocks are disabled in this beta. Use per-action **Repeat**, scenario **Repeat ×N**, and directional edges (`always`, `on_success`, `on_failure`).
- **Single-step mode:** Single-step runs execute one attempt per step. Per-action `repeat.count > 1` applies under **Run complete scenario**, **Run selected actions**, and **Repeat scenario**.
- **Manual checkpoints:** Manual checkpoint steps record your note and mark the step for review instead of holding an Appium session open indefinitely.
- **Application icons (`ui/assets/app-icons/`):** Source and recipient archives ship **23 original PUMA Canvas SVG icons** (`EUPL-1.2`) plus `android_settings.png`. Built-in monogram badges cover any unmapped app automatically. See [Third-party notices](THIRD_PARTY_NOTICES.md).
- **Upstream `pumapy 7.1.0` dependencies:** Locked dependencies keep strict compatibility with `pumapy 7.1.0` version bounds. See [Security policy](SECURITY.md) for reachability notes.
- **Install isolation:** Install each new beta release into a fresh empty folder. Data directories are tied to a specific build and mode so older histories stay safely untouched.
- **Automated suite:** `218` Python tests and `60` JS syntax checks pass locally in the pinned Python `3.12` virtual environment.
