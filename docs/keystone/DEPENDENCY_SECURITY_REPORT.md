# Dependency security report (`0.9.0-rc.7`)

Status: Operation KEYSTONE final dependency and supply-chain hardening report for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`). Live `pip-audit` and OSV advisory scan timestamp: **`2027-01-01T18:10:18Z`** (PyPI release-compatibility check: **`2027-01-01T18:10:27Z`**; prior baseline OSV scan: `2027-01-01T16:29:21Z`). Baseline commit: `6459b102c3a7429730de066a780eaf419142e7f0`; closure sprint branch base: `8cf39678de6614fd62c3fe067c679c933e60fde4`.

Related documents: [Security policy](../../SECURITY.md), [Third-party notices](../../THIRD_PARTY_NOTICES.md), [Residual risk register](RESIDUAL_RISK_REGISTER.md), and [Final release assurance](FINAL_RELEASE_ASSURANCE.md).

## 1. Tooling disclosure and scan methodology (`SC-01`)

Security scanning in the final closure sprint ran without polluting runtime lockfiles or installing extra packages into the development virtual environment:

- **Present on host:** `uv` (package resolution, lock compilation, and ephemeral tool execution).
- **Isolated scanner:** `pip-audit 2.10.1` executed via `uvx` (using a temporary cache directory cleaned after verification) against `requirements-canvas-native-win-amd64-py312.lock` (`33` packages), `requirements-canvas-native-darwin-arm64-py312.lock` (`31` packages), and the Windows development virtual environment before and after upgrading `pip`.
- **Direct API cross-checks:** `safety` and `osv-scanner` were not installed, so live API calls supplemented `pip-audit` directly:
  1. **OSV API (`querybatch` and `/v1/vulns`, `2027-01-01T18:10:18Z`):** Queried all `33` locked Windows packages (covering the `31`-wheel Darwin ARM64 subset) plus `pip==24.2`, and verified Git-range advisories (`CVE-2026-144574`, `CVE-2026-23949`, `CVE-2026-24049`).
  2. **PyPI JSON API (`2027-01-01T18:10:27Z`):** Enumerated all published releases of `pillow`, `geopy`, `requests`, `urllib3`, `setuptools`, and `pumapy` against `pumapy==7.1.0` dependency specifiers.

`SC-01` status: **CLOSED** (executed live `uvx pip-audit 2.10.1` plus OSV and PyPI JSON API verification without modifying runtime lockfiles).

## 2. Wheel lockfile parity and SHA-256 verification

| Target lockfile | Locked packages | SHA-256 verification | Lockfile SHA-256 | Platform delta |
| --- | ---: | --- | --- | --- |
| `requirements-canvas-native-win-amd64-py312.lock` | `33` | `33/33` exact wheel SHA-256 matches verified (`33` hashes) | `d7a64c75e7f69c787808d23352f031e5009d9bc0a7f08c13845b3d0adf47b75b` | Includes `cffi==2.1.1` and `pycparser==3.12` (Windows-only transitive dependencies of `trio==0.35.0`) |
| `requirements-canvas-native-darwin-arm64-py312.lock` | `31` | Exact `31/31` subset parity with Windows (`476` hashes) | `4c1ec9f78025dd36021c642c83b6a20ddce414044020eaf6ea72cef09135be21` | Omits Windows-only `cffi==2.1.1` and `pycparser==3.12` |

`pyproject.toml` declares `requires-python = ">=3.12,<3.13"` (aligned with `puma_canvas/runtime_manager.py`) and pins `pumapy==7.1.0`, `lxml==6.2.1`, `openpyxl==3.1.5`, and `XlsxWriter==3.3.5`. `requirements-canvas-native.in` pulls `openpyxl==3.1.5` and `XlsxWriter==3.3.5` indirectly via `-r requirements-canvas.txt` and pins `pumapy==7.1.0` and `lxml==6.2.1` directly (closing `KEY-L05`).

## 3. Upstream `pumapy==7.1.0`-pinned advisories, PyPI compatibility proof, and reachability (`SC-03`)

Canvas pins official NFI `pumapy==7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`), which is also the latest published release on PyPI (`29` total releases, uploaded `2026-11-23`). Live `uvx pip-audit 2.10.1` returned **`14` advisory entries across `5` packages** (`10` unique direct advisories due to duplicate PyPI and OSV source reporting) on both the `33`-package Windows lockfile and the `31`-package Darwin ARM64 lockfile.

PyPI JSON API checks (`2027-01-01T18:10:27Z`) confirmed **zero compatible patched releases** exist under `pumapy==7.1.0` dependency specifiers:

| Package | `pumapy==7.1.0` spec | Published PyPI releases matching spec | Total releases | Latest stable (date) | Compatible fix available |
| --- | --- | --- | ---: | --- | --- |
| `pillow` | `==13.0.0` | `13.0.0` only | `108` | `13.0.0` (`2026-10-16`) | No (no fixed release on PyPI) |
| `geopy` | `~=2.4.1` (`>=2.4.1,<2.5.0`) | `2.4.1` only | `61` | `2.5.0` (`2026-07-12`) | No (`2.5.0` violates `~=2.4.1`) |
| `requests` | `~=2.32.5` (`>=2.32.5,<2.33.0`) | `2.32.5` only | `160` | `2.34.2` (`2026-05-14`) | No (first fix `2.33.0` violates `~=2.32.5`) |
| `urllib3` | `~=2.6.3` (`>=2.6.3,<2.7.0`) | `2.6.3` only | `106` | `2.8.1` (`2026-12-15`) | No (`2.7.0` and `2.8.0` violate `~=2.6.3`) |
| `setuptools` | `~=80.9.0` (`>=80.9.0,<80.10.0`) | `80.9.0` only | `627` | `84.2.1` (`2026-10-20`) | No (next release `80.10.1` and fixes `83.0.0` / `84.1.0` violate `~=80.9.0`) |

`SC-03` status: **ACCEPTED (unavoidable upstream constraints verified on PyPI)** with documented reachability and mitigations below. Do not upgrade these transitive wheels independently without an upstream `pumapy` release.

| Package | Advisories (`pip-audit` entries) and fix version | Mechanism | Reachability and mitigation in PUMA Canvas |
| --- | --- | --- | --- |
| `pillow==13.0.0` | `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940` (`1` entry; published `2026-12-22`, MODERATE; no fixed PyPI release yet) | Signed integer overflow / crash (`INT32_MIN / -1`) in `ImageMath` | **Unreachable:** Neither Canvas nor pinned `pumapy==7.1.0` calls `PIL.ImageMath`. Track upstream Pillow releases for a future patch compatible with `pumapy`. |
| `geopy==2.4.1` | `GHSA-mhvh-fq92-pfmr` / `PYSEC-2026-4218` (`CVE-2026-77387`; `1` entry; fixed `2.5.0`); Git-range `CVE-2026-144574` (`<=2.5.0`, OSV commit-range only) | Catastrophic regex backtracking (ReDoS) in `geopy.Point.from_string()` parsing malformed coordinate strings | **Unreachable:** `action_runner.py:941` executes `from geopy import Point` and constructs `Point(lat, lon, alt)` using validated numeric `float(...)` values only, never coordinate strings. `location_provider.py` uses numeric floats and stdlib `urllib.request`. Upstream `pumapy==7.1.0` calls `Point(...)` only in `puma/utils/route_simulator.py` with numeric floats or tuples. |
| `requests==2.32.5` | `GHSA-gc5v-m9x4-r6x2` / `PYSEC-2026-2275` (`CVE-2026-25645`; `2` duplicate entries; fixed `2.33.0`) | CWE-377 insecure temporary file reuse in `requests.utils.extract_zipped_paths()` when `DEFAULT_CA_BUNDLE_PATH` is inside a zip archive | **Not reachable in supported `.venv` installs:** Canvas never imports `requests`. `pumapy` calls `requests.get()` only in `utils/route_simulator.py` and `apps/ios/app_store/app_store.py`. `certifi/cacert.pem` is unpacked as a normal file inside `.venv`. |
| `urllib3==2.6.3` | `PYSEC-2026-141` / `CVE-2026-44431` (`2.7.0`), `PYSEC-2026-142` / `CVE-2026-44432` (`2.7.0`), `PYSEC-2026-4175` / `CVE-2026-97687` (`2.8.0`), `PYSEC-2026-4176` / `CVE-2026-97688` (`2.8.0`), `PYSEC-2026-4177` / `CVE-2026-97689` (`2.8.0`) (`7` entries: `141` and `142` duplicated) | Cross-origin redirect auth leak (`44431`), Brotli decompression bomb (`44432`), proxy TLS leak (`97687`), chunked Deflate loop or unbounded buffering (`97688`, `97689`) | **Conditioned on proxy or external PUMA calls:** Canvas backend does not import `urllib3`. Appium uses direct loopback HTTP (`127.0.0.1:4723`, no redirects or proxies). External calls occur only on explicit online route or App Store lookup paths. |
| `setuptools==80.9.0` (vendored `jaraco.context==5.3.0`, `wheel==0.45.1`) | `PYSEC-2026-3447` / `GHSA-h35f-9h28-mq5c` / `CVE-2026-59890` (`83.0.0`), `GHSA-xmj3-9gf7-h52w` (`84.1.0`) (`3` entries: `3447` duplicated); Git-range vendored `CVE-2026-23949` (`jaraco.context`, `6.1.0`), `CVE-2026-24049` (`wheel`, `0.46.2`) | `MANIFEST.in` exclusion bypass (`59890`), legacy `namespace_packages.txt` traversal (`xmj3`), Zip-Slip in `jaraco.context.tarball()` (`23949`), `wheel unpack` permission issue (`24049`) | **Unreachable at install and runtime:** Canvas enforces `pip install --only-binary ':all:' --require-hashes` and never runs `sdist`, legacy wheel installers, `jaraco.context.tarball()`, or `wheel unpack`. |

Direct Canvas packages (`lxml==6.2.1`, `openpyxl==3.1.5`, `et-xmlfile==2.0.0`, `xlsxwriter==3.3.5`) returned zero known advisories in the `2027-01-01T18:10:18Z` `pip-audit` and OSV scans.

## 4. Development-environment `pip` upgrade (`SC-02`)

Before remediation, the Windows development virtual environment carried `pip==24.2` (not included in either runtime lockfile). The pre-upgrade `uvx pip-audit 2.10.1` scan reported **`26` advisory entries across `6` packages** (`12` entries covering **`6` unique CVEs** on `pip==24.2`: `CVE-2025-8869`, `CVE-2026-1703`, `CVE-2026-3219`, `CVE-2026-6357`, `CVE-2026-8643`, and `CVE-2026-13346`, plus the `14` entries across `5` locked packages above).

Remediation upgraded **only** `pip` in the development virtual environment to **`pip==26.3.1`**:

- **Post-upgrade `pip-audit`:** `14` advisory entries across `5` locked packages (`0` advisories on `pip==26.3.1`).
- **Package diff check:** Zero packages added, zero packages removed, and only `pip` changed (`24.2` to `26.3.1`).
- **Lockfile integrity check:** `33/33` locked Windows runtime packages remain installed at exact locked versions; `pip check` exited `0` (`No broken requirements found.`).

`SC-02` status: **CLOSED**.

## 5. CycloneDX 1.5 SBOM licence metadata closure (`SC-04`)

`puma_canvas/runtime_manager.py` now populates `ATTESTED_LICENCES` with all `33` locked packages (verified directly from installed `.dist-info/METADATA` and `THIRD_PARTY_NOTICES.md`) plus `puma-canvas`:

- **Windows lockfile SBOM (`33` components):** `0` `unknown` licences (down from `30/33`).
- **Darwin ARM64 lockfile SBOM (`31` components):** `0` `unknown` licences (down from `28/31`).
- **SPDX compound expressions:** `generate_sbom()` emits `{"expression": "..."}` for dual-licensed components (`outcome`, `sniffio`, `trio` as `MIT OR Apache-2.0`; `packaging` as `Apache-2.0 OR BSD-2-Clause`) and `{"license": {"id": "..."}}` for single valid SPDX identifiers. Wheel `.dist-info/METADATA` remains the highest-precedence source when `wheelhouse_dir` is supplied, falling back to `repository_attested`, while genuinely unknown packages remain `("unknown", "unverified")`.
- **Vendored copyleft property:** `setuptools==80.9.0` emits SBOM property `canvas:vendored_copyleft_notice` = `autocommand==2.2.2 (LGPL-3.0-only; EUPL-1.2 Appendix-compatible)`.

Note: `scripts/build-offline-bundle.py` (`_format_licence_register()`) now reads `licenses[0]["expression"]` ahead of `licenses[0]["license"]`, so dual-licensed compound SPDX expressions render accurately in `LICENCE_REGISTER.md` for offline bundles.

`SC-04` status: **CLOSED** in `puma_canvas/runtime_manager.py` and verified by `tests/test_runtime_manager.py`.

## 6. Complete 33-package licence register (plus vendored `setuptools` notice)

Every wheel licence below was verified from installed `.dist-info` METADATA against the `win-amd64` lockfile (with Darwin ARM64 delta noted). Note that `setuptools==80.9.0` vendors **`autocommand==2.2.2`** under **`LGPLv3`** (compatible under the `EUPL-1.2` Appendix), plus 15 permissive vendored packages.

| Licence (SPDX / declared) | Count | Packages |
| --- | ---: | --- |
| `EUPL-1.2` | 2 | `adb-pywrapper==1.3.0`, `pumapy==7.1.0` |
| `MPL-2.0` | 1 | `certifi==2026.11.20` |
| `Apache-2.0` | 7 | `appium-python-client==5.2.7`, `gpxpy==1.6.2`, `pytesseract==0.3.13`, `requests==2.32.5`, `selenium==4.55.0`, `sortedcontainers==2.4.0`, `websocket-client==1.9.2` |
| `MIT` | 11 | `attrs==26.1.0`, `charset-normalizer==3.5.3`, `et-xmlfile==2.0.0`, `geographiclib==2.1`, `geopy==2.4.1`, `h11==0.16.0`, `openpyxl==3.1.5`, `setuptools==80.9.0` (vendors `autocommand==2.2.2` `LGPLv3` plus 15 permissive packages), `trio-websocket==0.12.2`, `urllib3==2.6.3`, `wsproto==1.3.2` |
| `MIT-0` | 1 (WIN only) | `cffi==2.1.1` (Windows only) |
| `MIT-CMU` | 1 | `pillow==13.0.0` |
| `BSD-3-Clause` | 4 WIN / 3 DAR | `idna==3.22`, `lxml==6.2.1`, `pycparser==3.12` (Windows only), `pysocks==1.7.1` |
| `BSD-2-Clause` | 1 | `xlsxwriter==3.3.5` |
| `MIT OR Apache-2.0` | 3 | `outcome==1.3.0.post0`, `sniffio==1.3.1`, `trio==0.35.0` |
| `Apache-2.0 OR BSD-2-Clause` | 1 | `packaging==26.4` |
| `PSF-2.0` | 1 | `typing-extensions==4.15.0` |

## 7. Python `3.12` compatibility and staleness flags

All 33 locked wheels install and import cleanly on CPython `3.12`. Five mature or slowly updated upstream packages are flagged for ongoing watch:

- `pysocks==1.7.1` (long-lived stable SOCKS helper; no Python `3.12` runtime issue observed)
- `sortedcontainers==2.4.0` (pure-Python mature library; zero advisories)
- `outcome==1.3.0.post0` (low-churn `trio` dependency; zero advisories)
- `gpxpy==1.6.2` (stable GPX parser; zero advisories)
- `geopy==2.4.1` (held by `pumapy==7.1.0` `~=2.4.1`; ReDoS advisories unreachable via numeric `Point(...)` calls)

## 8. Baseline recipient archive hygiene (`6459b10`)

The baseline `0.9.0-rc.7` source archive produced from `6459b10` was audited for contents, checksums, and privacy hygiene:

- **Member count:** `428/428` expected repository entries verified; zero forbidden files (`.git`, `.venv`, `local-data`, `native-data`, `demo-data`, `.pyc`, `.tmp`, `.log`, or nested `.zip`).
- **Baseline archive SHA-256:** `d9169c4cc327fc51147f2bb8b864e8ca3e106ccef2b2c843a4fb10652888c159`
- **Secret scan:** Zero credentials, API keys, private keys, real device UDIDs, or real LAN IP addresses.
- **Minor hygiene note:** `docs/bastion/BASTION_RELEASE_EVIDENCE.md:5` contains an internal tooling path reference naming the offline orchestration reference directory; preserved untouched in this branch outside exclusive file ownership and tracked in [Residual risk register](RESIDUAL_RISK_REGISTER.md).
- **Final archive SHA-256:** The deterministic double-build SHA-256 for the final `0.9.0-rc.7` recipient archive is recorded in the accompanying `.manifest.json` and release handover documentation.
