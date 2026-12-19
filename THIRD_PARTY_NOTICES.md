# Notices, Licensing & Third-Party Attributions

**PUMA Canvas (`0.5.0-beta.1`)**  
Copyright (c) 2026 DFBlackCat  
Licensed under the **European Union Public Licence v. 1.2 (`EUPL-1.2`)** — see [`LICENSE`](LICENSE).

PUMA Canvas is an **independent companion tool** interfacing with the Netherlands Forensic Institute's PUMA framework. It is **not** an official NFI product, endorsement, or validated forensic service (`EUPL-1.2` Article 5 — Legal Protection). When redistributing packaged binaries, archives, or derivative works, retain [`LICENSE`](LICENSE), this notice file, and corresponding source access (`EUPL-1.2` Articles 3 & 5).

---

**Beta packaging note (`0.5.0-beta.1`).** Source and recipient archives of `0.5.0-beta.1` use the 23 original PUMA Canvas SVG application cues, the original local Settings gear drawing, and monogram fallbacks. They omit the 33 historical publisher PNGs and older alpha screenshots. The original historical icon notices remain below solely for attribution and historical checkouts. No additional rights are claimed.

## 1. Vendored Frontend Libraries

### Leaflet (`1.9.4`)
- **Location:** `ui/vendor/leaflet/` (`leaflet.js`, `leaflet.css`, `LICENSE`)
- **Licence:** BSD 2-Clause Licence (`BSD-2-Clause`)
- **Copyright:** Copyright (c) 2010–2023 Volodymyr Agafonkin; Copyright (c) 2010–2011 CloudMade
- **Licence text:** [`ui/vendor/leaflet/LICENSE`](ui/vendor/leaflet/LICENSE)

---

## 2. Bundled Audio Assets

### UI SFX Soft Pack (`uisfx.com`)
- **Location:** `ui/assets/sounds/soft/*.mp3` (24 unmodified `.mp3` cues)
- **Upstream Source:** `https://uisfx.com/` (`https://github.com/romainsimon/uisfx` @ `9950fe66f993a6660dab9c2651dcbcd899ffd83b`)
- **Licence:** Creative Commons CC0 1.0 Universal Public Domain Dedication (`CC0-1.0`)
- **Manifest & Licence:** [`ui/assets/sounds/LICENSE-AUDIO`](ui/assets/sounds/LICENSE-AUDIO), [`ui/assets/sounds/NOTICE.md`](ui/assets/sounds/NOTICE.md)

---

## 3. UI Iconography & Brand Marks

- `ui/assets/app-icons/android_settings.png`: Locally drawn generic gear artwork (`SHA-256: 962556b28ad841768be3a61809fa17d1b29da360077d5d114d963a7f66b20897`), licensed under `EUPL-1.2` alongside PUMA Canvas.
- `ui/assets/canvas-mark.png` (`745×401`, `214,731` B) and `ui/assets/mascot.png` (`128×128`, `14,574` B): Original pixel-art Canvas brand marks created for PUMA Canvas (independent of NFI PUMA's `Logo.svg`), licensed under `EUPL-1.2` alongside the repository.
- **Current original application cues:** `0.5.0-beta.1` includes 23 original PUMA Canvas SVG icons, not publisher artwork, licensed under `EUPL-1.2`. They use generic geometric/symbolic cues for quick recognition and do not imply device compatibility, affiliation, or endorsement.

- **Third-Party Application & Platform Icons (`ui/assets/app-icons/*.png`, `33` third-party PNG files out of `34` total PNGs alongside `android_settings.png`, historically catalogued for the alpha release):** Retained in `0.1.0-alpha.1` solely for usability and application identification. **These third-party icons are explicitly excluded from the PUMA Canvas `EUPL-1.2` licensing grant.** All copyrights, trademarks, and brand assets belong exclusively to their respective rights holders (including Google LLC, Apple Inc., Meta Platforms / WhatsApp, Telegram, Snap Inc., Slack / Salesforce, Mozilla, Opera, DuckDuckGo, ByteDance / TikTok, Discord, Swisscows / TeleGuard, Open Camera, and Wikimedia Commons contributors as recorded in [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md)). Inclusion does **not** imply endorsement by or affiliation with any publisher. **Redistribution rights for these third-party icons remain unresolved — attribution in this notice does not constitute redistribution permission.** Where any icon file is absent or removed, Canvas falls back cleanly to built-in two-letter monogram badges.

---

## 4. External Companion Runtime (`requirements-canvas-native-win-amd64-py312.lock`)

NFI PUMA source is cloned separately during installation from `https://github.com/NetherlandsForensicInstitute/puma.git` (`7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`, licence `EUPL-1.2`). Canvas is not an official NFI release.

All `33` locked binary wheels in `requirements-canvas-native-win-amd64-py312.lock` (excluding virtualenv `pip`) carry `EUPL-1.2` (`pumapy`, `adb_pywrapper`), permissive OSI licences (`Apache-2.0`, `MIT`, `MIT-0`, `MIT-CMU`, `BSD-2-Clause`, `BSD-3-Clause`, `PSF-2.0`), or the `EUPL-1.2` Appendix-compatible `MPL-2.0` (`certifi`). Any redistributed offline wheelhouse or bundle archive must retain each wheel's `.dist-info` licence metadata alongside upstream `EUPL-1.2` notice and source provenance for `pumapy` and `adb_pywrapper`.

---

## 5. Offline Timezone Transition Data

### IANA Time Zone Database (`puma_canvas/iana_tz_data.json`)
- **Location:** `puma_canvas/iana_tz_data.json` (419 IANA zones, 4,132 DST transitions covering 2020–2035)
- **Upstream Source:** IANA Time Zone Database (`tzdata`) via ECMAScript `Intl` transition snapshot
- **Licence:** Public Domain (`CC0` / IANA TZ Database public-domain notice)
- **Purpose:** Enables offline Windows Python 3.12 timezone conversion and UK day-first export formatting (`Europe/London` default) without installing external `tzdata` wheels.
