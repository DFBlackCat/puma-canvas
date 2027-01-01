# Dependency security report (`0.9.0-rc.7`)

Status: Operation KEYSTONE live supply-chain and licence audit for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`). Live advisory scan timestamp: **`2027-01-01T16:29:21Z`**. Baseline commit: `6459b102c3a7429730de066a780eaf419142e7f0`.

Related documents: [Security policy](../../SECURITY.md), [Third-party notices](../../THIRD_PARTY_NOTICES.md), [Residual risk register](RESIDUAL_RISK_REGISTER.md), and [Final release assurance](FINAL_RELEASE_ASSURANCE.md).

## 1. Tooling disclosure and scan methodology

An inventory of security scanning tools in the development virtual environment confirmed:

- **Present:** `uv` (package resolution and lock compilation).
- **Absent:** `pip-audit`, `safety`, and `osv-scanner` are not installed in the development virtual environment.

To close the prior offline-scan gap documented before `0.9.0-rc.7`, Operation KEYSTONE executed a live online vulnerability and release-metadata audit at `2027-01-01T16:29:21Z` directly against:

1. **OSV API (`querybatch` and `/v1/vulns`):** Queried every locked package and version across both Windows x64 (`33` wheels) and Darwin ARM64 (`31` wheels), plus the development environment `pip==24.2`.
2. **PyPI JSON API:** Verified wheel hashes, latest release dates, Python `3.12` classifiers, and staleness indicators.

## 2. Wheel lockfile parity and SHA-256 verification

| Target lockfile | Locked packages | SHA-256 verification | Platform delta |
| --- | ---: | --- | --- |
| `requirements-canvas-native-win-amd64-py312.lock` | `33` | `33/33` exact wheel SHA-256 matches verified | Includes `cffi==2.1.1` and `pycparser==3.12` (Windows-only transitive dependencies of `trio==0.35.0`) |
| `requirements-canvas-native-darwin-arm64-py312.lock` | `31` | Exact `31/31` subset match against the Windows lockfile | Omits Windows-only `cffi==2.1.1` and `pycparser==3.12` |

Both `pyproject.toml` and `requirements-canvas-native.in` pin `lxml==6.2.1` explicitly alongside direct spreadsheet dependencies `openpyxl==3.1.5` and `xlsxwriter==3.3.5`.

## 3. Upstream `pumapy==7.1.0`-pinned advisories and reachability

Canvas pins official NFI `pumapy==7.1.0` (commit `2692ddc896c624d12ea8f8c877948992375cb877`). Upstream declares `pillow==13.0.0` and compatible-release (`~=`) bounds on `geopy`, `requests`, `setuptools`, and `urllib3`, so those transitive packages cannot be upgraded independently without violating `pip check` compatibility.

| Package | Advisories and fix version | Mechanism | Reachability in PUMA Canvas |
| --- | --- | --- | --- |
| `pillow==13.0.0` | `GHSA-rr9w-vmjp-9cg9` / `CVE-2026-137940` (published `2026-12-22`, MODERATE; no fixed PyPI release yet) | Signed integer overflow / crash (`INT32_MIN / -1`) in `ImageMath` | **Unreachable:** Neither Canvas nor pinned `pumapy==7.1.0` calls `PIL.ImageMath`. Track upstream Pillow releases for a future patch compatible with `pumapy`. |
| `geopy==2.4.1` | `GHSA-mhvh-fq92-pfmr` / `PYSEC-2026-4218` (`CVE-2026-77387`; fixed `2.5.0`); `CVE-2026-144574` (`<=2.5.0`, Git-range mapping caveat) | Catastrophic regex backtracking (ReDoS) in `geopy.Point.from_string()` parsing malformed coordinate strings | **Unreachable:** `action_runner.py:941` executes `from geopy import Point` and constructs `Point(lat, lon, alt)` using validated numeric `float(...)` values only, never coordinate strings. `location_provider.py` uses numeric floats and stdlib `urllib.request`. Upstream `pumapy==7.1.0` calls `Point(...)` only in `puma/utils/route_simulator.py` with numeric floats or tuples. `CVE-2026-144574` exhibits an OSV Git-range mapping caveat overlapping `2.4.1` without a separate PyPI fixed-release marker. |
| `requests==2.32.5` | `GHSA-gc5v-m9x4-r6x2` / `PYSEC-2026-2275` (`CVE-2026-25645`; fixed `2.33.0`) | CWE-377 insecure temporary file reuse in `requests.utils.extract_zipped_paths()` when `DEFAULT_CA_BUNDLE_PATH` is inside a zip archive | **Not reachable in supported `.venv` installs:** Canvas never imports `requests`. `pumapy` calls `requests.get()` only in `utils/route_simulator.py` and `apps/ios/app_store/app_store.py`. `certifi/cacert.pem` is unpacked as a normal file inside `.venv`. |
| `urllib3==2.6.3` | `CVE-2026-44431` (`2.7.0`), `CVE-2026-44432` (`2.7.0`), `CVE-2026-97687` (`2.8.0`), `CVE-2026-97688` (`2.8.0`), `CVE-2026-97689` (`2.8.0`) | Cross-origin redirect auth leak (`44431`), Brotli decompression bomb (`44432`), proxy TLS leak (`97687`), chunked Deflate loop or unbounded buffering (`97688`, `97689`) | **Conditioned on proxy or external PUMA calls:** Canvas backend does not import `urllib3`. Appium uses direct loopback HTTP (`127.0.0.1:4723`, no redirects or proxies). External calls occur only on explicit online route or App Store lookup paths. |
| `setuptools==80.9.0` (vendored `jaraco.context==5.3.0`, `wheel==0.45.1`) | `CVE-2026-59890` (`83.0.0`), `GHSA-xmj3-9gf7-h52w` (`84.1.0`), `CVE-2026-23949` (`6.1.0`), `CVE-2026-24049` (`0.46.2`) | `MANIFEST.in` exclusion bypass (`59890`), legacy `namespace_packages.txt` traversal (`xmj3`), Zip-Slip in `jaraco.context.tarball()` (`23949`), `wheel unpack` permission issue (`24049`) | **Unreachable at install and runtime:** Canvas enforces `pip install --only-binary ':all:' --require-hashes` and never runs `sdist`, legacy wheel installers, `jaraco.context.tarball()`, or `wheel unpack`. |

Direct Canvas packages (`lxml==6.2.1`, `openpyxl==3.1.5`, `et-xmlfile==2.0.0`, `xlsxwriter==3.3.5`) returned zero known advisories in the `2027-01-01T16:29:21Z` OSV scan.

## 4. Development-environment-only finding (`pip==24.2`)

The Windows development virtual environment ships `pip==24.2` (not included in either runtime lockfile). The `2027-01-01T16:29:21Z` OSV query returned **6 CVEs** against `pip==24.2`. Recipient runtime installs use hash-locked binary wheels without shipping the developer environment's `pip` build. Upgrading `pip` inside the developer environment is tracked as a deferred maintenance item in [Residual risk register](RESIDUAL_RISK_REGISTER.md).

## 5. CycloneDX 1.5 SBOM licence metadata gap

CycloneDX 1.5 SBOM generation without a populated `wheelhouse_dir` reports `unknown` licence strings on **`30/33` Windows components** and **`28/31` Darwin ARM64 components** because lockfiles record package names, versions, and SHA-256 digests rather than full `.dist-info/METADATA` licence fields. Passing a local offline `wheelhouse_dir` resolves wheel metadata directly. This metadata gap is documented honestly as deferred under feature freeze; see [Residual risk register](RESIDUAL_RISK_REGISTER.md).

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
- **Post-Wave 2 archive SHA-256:** `[UPDATED IN WAVE 3/4: final double-build archive SHA-256]`
