# Notices, licensing, and third-party attributions

**PUMA Canvas (`0.9.0-rc.7`)**  
Copyright (c) 2026 DFBlackCat  
Licensed under the **European Union Public Licence v. 1.2 (`EUPL-1.2`)**: see [`LICENSE`](LICENSE).

PUMA Canvas is an independent companion workbench interfacing with the Netherlands Forensic Institute PUMA framework. It is not an official NFI product or endorsement (`EUPL-1.2` Article 5, Legal Protection). When redistributing packaged archives or derivative works, retain [`LICENSE`](LICENSE), this notice file, and corresponding source access (`EUPL-1.2` Articles 3 and 5).

**Packaging note (`0.9.0-rc.7`).** Source and recipient archives ship 23 SVG application cues (22 refreshed from the supplied `PUMA-App-Icons` pack plus the preserved `puma-app-v2-whatsapp-business.svg`, LF pinned via `.gitattributes`), the locally drawn Settings gear (`android_settings.png`), three device SVGs, six brand mark PNGs, and monogram fallbacks. Historical third-party publisher PNGs are omitted. The historical icon attribution note remains below solely for archival traceability.

## 1. Vendored frontend libraries

### Leaflet (`1.9.4`)

- **Location:** `ui/vendor/leaflet/` (`leaflet.js`, `leaflet.css`, `LICENSE`)
- **Licence:** BSD 2-Clause Licence (`BSD-2-Clause`)
- **Copyright:** Copyright (c) 2010-2023 Volodymyr Agafonkin; Copyright (c) 2010-2011 CloudMade
- **Licence text:** [`ui/vendor/leaflet/LICENSE`](ui/vendor/leaflet/LICENSE)

## 2. Bundled audio assets

### UI SFX Soft Pack (`uisfx.com`)

- **Location:** `ui/assets/sounds/soft/*.mp3` (24 unmodified `.mp3` cues)
- **Upstream source:** `https://uisfx.com/` (`https://github.com/romainsimon/uisfx` at commit `9950fe66f993a6660dab9c2651dcbcd899ffd83b`)
- **Licence:** Creative Commons CC0 1.0 Universal Public Domain Dedication (`CC0-1.0`)
- **Manifest and licence:** [`ui/assets/sounds/LICENSE-AUDIO`](ui/assets/sounds/LICENSE-AUDIO), [`ui/assets/sounds/NOTICE.md`](ui/assets/sounds/NOTICE.md)

## 3. UI iconography and brand marks

- `ui/assets/app-icons/android_settings.png`: Locally drawn generic gear artwork (`SHA-256: 962556b28ad841768be3a61809fa17d1b29da360077d5d114d963a7f66b20897`), licensed under `EUPL-1.2` alongside PUMA Canvas.
- `ui/assets/canvas-mark.png` (745x401, 214,731 bytes, `SHA-256: c543ee7f2a0708badf5e3ec275572d1b351061384be36ce93047184ad3e1be0e`), `ui/assets/journal-mark.png` (1,590x666, 61,749 bytes, `SHA-256: 8b37f19b84fb3f114dbd1a16f41b502fa7956731f4382a5473e20aa4f4b57204`), `ui/assets/home-mark.png` (1,590x665, 432,846 bytes, `SHA-256: 1a59ecdeb87562df286a99d6e4924a3d4beae1ef78c768837e795bb421e2bc58`), `ui/assets/library-mark.png` (1,590x663, 542,312 bytes, `SHA-256: aaedf8f2fae85c8d01b89e6976d07cf9287631f228ee8ecd048c741b21128778`), `ui/assets/device-manager-mark.png` (1,590x660, 501,321 bytes, `SHA-256: 96618fccb2532acc63d9dfe63263c75572d4746cb2c0a8ea3b10a7f5e5bb60b0`), and `ui/assets/mascot.png` (128x128, 14,574 bytes, `SHA-256: bf2f806e472dff5e0f1f03184ca79af730f0d9d7d59815908d0d095e36c4e672`): Original pixel-art brand marks created for the PUMA Canvas suite (independent of NFI PUMA's `Logo.svg`), licensed under `EUPL-1.2`.
- `ui/assets/app-icons/*.svg` (23 files: 13 Android, 10 iOS; 22 refreshed from the supplied `PUMA-App-Icons` pack plus the preserved `puma-app-v2-whatsapp-business.svg`) and `ui/assets/devices/*.svg` (three files: `android-phone.svg`, `ios-phone.svg`, `virtual-phone.svg`): Original unofficial cues with no embedded vendor artwork or fonts. Third-party names identify corresponding applications only and do not imply compatibility, affiliation, or endorsement. Pinned LF-byte hashes are recorded in [`ui/assets/app-icons/registry.json`](ui/assets/app-icons/registry.json) and `puma_canvas/app_artwork.py` (enforced via `.gitattributes`).
- **Historical third-party PNGs (not included in `0.9.0-rc.7`):** Thirty-three third-party application PNGs catalogued in `0.1.0-alpha.0` to `0.1.0-alpha.1` were explicitly excluded from `EUPL-1.2` and omitted from subsequent releases. Historical provenance remains documented in [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md).

## 4. External companion runtime (`requirements-canvas-native-win-amd64-py312.lock`)

NFI PUMA source is cloned separately during installation from `https://github.com/NetherlandsForensicInstitute/puma.git` (tag `7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`, tree `8336f526e5e216a666745e0f697bad457e2009ef`, licence `EUPL-1.2`).

All 33 locked binary wheels in `requirements-canvas-native-win-amd64-py312.lock` (31 in `requirements-canvas-native-darwin-arm64-py312.lock`, excluding virtualenv `pip`) carry `EUPL-1.2`, permissive OSI licences, or `EUPL-1.2` Appendix-compatible licences (`MPL-2.0` on `certifi`, and vendored `autocommand==2.2.2` under `LGPLv3` inside `setuptools==80.9.0`). Note that `cffi==2.1.1` and `pycparser==3.12` are Windows-only transitive wheels pulled by `trio==0.35.0`. Direct spreadsheet dependencies declared in `pyproject.toml` and `requirements-canvas.txt` include `openpyxl==3.1.5` (`MIT`) and `XlsxWriter==3.3.5` (`BSD-2-Clause`); XML support is pinned at `lxml==6.2.1` to match both `win-amd64` and `darwin-arm64` lockfiles.

A live online `uvx pip-audit` (`2.10.1`), OSV (`querybatch` and `/v1/vulns`), and PyPI JSON API vulnerability audit completed at `2027-01-01T18:10:18Z` (compatibility check at `2027-01-01T18:10:27Z`); see [`SECURITY.md`](SECURITY.md) and [`docs/keystone/DEPENDENCY_SECURITY_REPORT.md`](docs/keystone/DEPENDENCY_SECURITY_REPORT.md) for the full reachability register and `pip==26.3.1` development-environment upgrade verification. Machine-readable CycloneDX 1.5 SBOM generation in `puma_canvas/runtime_manager.py` now resolves `33/33` Windows components and `31/31` Darwin ARM64 components with `0` `unknown` licences, emits SPDX compound `expression` objects where dual-licensed (`MIT OR Apache-2.0` and `Apache-2.0 OR BSD-2-Clause`), and records the `canvas:vendored_copyleft_notice` property (`autocommand==2.2.2 (LGPL-3.0-only; EUPL-1.2 Appendix-compatible)`) on `setuptools==80.9.0`. Redistributed offline wheelhouses or bundle archives must retain each wheel's `.dist-info` licence metadata alongside upstream `EUPL-1.2` notices and source provenance for `pumapy` and `adb-pywrapper`.

### Complete 33-package licence register

| Licence (SPDX / declared) | Count | Packages (`win-amd64` lock; DAR subset noted) |
| --- | ---: | --- |
| `EUPL-1.2` | 2 | `adb-pywrapper==1.3.0`, `pumapy==7.1.0` |
| `MPL-2.0` | 1 | `certifi==2026.11.20` |
| `Apache-2.0` | 7 | `appium-python-client==5.2.7`, `gpxpy==1.6.2`, `pytesseract==0.3.13`, `requests==2.32.5`, `selenium==4.55.0`, `sortedcontainers==2.4.0`, `websocket-client==1.9.2` |
| `MIT` | 11 | `attrs==26.1.0`, `charset-normalizer==3.5.3`, `et-xmlfile==2.0.0`, `geographiclib==2.1`, `geopy==2.4.1`, `h11==0.16.0`, `openpyxl==3.1.5`, `setuptools==80.9.0` (vendors `autocommand==2.2.2` under `LGPLv3`, `EUPL-1.2` Appendix-compatible, plus 15 permissive packages), `trio-websocket==0.12.2`, `urllib3==2.6.3`, `wsproto==1.3.2` |
| `MIT-0` | 1 (WIN only) | `cffi==2.1.1` (Windows only) |
| `MIT-CMU` | 1 | `pillow==13.0.0` |
| `BSD-3-Clause` | 4 WIN / 3 DAR | `idna==3.22`, `lxml==6.2.1`, `pycparser==3.12` (Windows only), `pysocks==1.7.1` |
| `BSD-2-Clause` | 1 | `xlsxwriter==3.3.5` |
| `MIT OR Apache-2.0` | 3 | `outcome==1.3.0.post0`, `sniffio==1.3.1`, `trio==0.35.0` |
| `Apache-2.0 OR BSD-2-Clause` | 1 | `packaging==26.4` |
| `PSF-2.0` | 1 | `typing-extensions==4.15.0` |

## 5. Offline timezone transition data

### IANA Time Zone Database (`puma_canvas/iana_tz_data.json`)

- **Location:** `puma_canvas/iana_tz_data.json` (419 IANA zones covering 2020-2035)
- **Upstream source:** IANA Time Zone Database (`tzdata`) via ECMAScript `Intl` transition snapshot
- **Licence:** Public Domain (`CC0` / IANA TZ Database public-domain notice)
- **Purpose:** Enables offline Windows Python `3.12` timezone conversion and UK day-first export formatting (`Europe/London` default) without installing external `tzdata` wheels.
