# Security Policy

## 1. Execution and network trust model

PUMA Canvas is a **local-first desktop web application** (`127.0.0.1` IPv4 loopback HTTP server) designed to run **offline** (`PUMA_MAP_OFFLINE=1`) alongside a pinned installation of NFI PUMA (`pumapy 7.1.0`).

> **Warning — Loopback boundary only:** Do **not** bind PUMA Canvas to `0.0.0.0`, reverse-proxy it onto a shared network, or expose Appium ports outside loopback.

Canvas enforces three core security controls:

- **Loopback and request validation:** The server binds to `127.0.0.1`, validates `Host` and `Origin` headers, and requires a per-session `X-PUMA-Token` on all mutating endpoints.
- **Physical execution containment:** Demonstration mode (`Start-PUMA-Canvas-Demo.ps1` / `--preview`) uses an isolated synthetic database and blocks live ADB discovery and physical dispatch server-side (`HTTP 403`). In Normal mode, mixed physical-and-synthetic workflows are blocked, and CSV/XLSX formula cells are neutralised against spreadsheet formula injection.
- **Limited credential checks and token scrubbing:** Validators reject common secret key names (`password`, `passcode`, `pin`, `otp`, `secret`, `token`, `cookie`) in persisted scenario and blueprint payloads and scrub matching token patterns from tabular and log exports. These are targeted defence-in-depth safeguards, not comprehensive sensitive-data or PII detection and removal; practitioners remain responsible for reviewing and sanitising inputs, scenarios, logs, and screenshots before sharing.

---

## 2. Upstream `pumapy==7.1.0` dependency advisories and reachability

Canvas maintains strict `pip check` compatibility with `pumapy==7.1.0` using hash-verified binary wheels (`requirements-canvas-native-win-amd64-py312.lock`). Because upstream `pumapy==7.1.0` declares compatible-release (`~=`) upper bounds (`geopy~=2.4.1`, `requests~=2.32.5`, `setuptools~=80.9.0`, `urllib3~=2.6.3`), those transitive packages cannot be upgraded without breaking `pumapy==7.1.0` version pins.

The table below records each authoritative advisory and its actual code-path reachability in Canvas (`puma-workbench`) and pinned `pumapy==7.1.0`:

| Locked package | Advisories and fixed version | Authoritative vulnerability mechanism | Actual code-path reachability and controls |
| --- | --- | --- | --- |
| `geopy==2.4.1` | `GHSA-mhvh-fq92-pfmr` / `PYSEC-2026-4218` (`CVE-2026-77387`; fixed `2.5.0`) | ReDoS via catastrophic regex backtracking in `geopy.Point.from_string()` when parsing malformed coordinate strings via single-string `Point(str)`. *(Follow-on `CVE-2026-144574` also affects `<=2.5.0`.)* | **Unreachable in normal operation:** Canvas (`puma-workbench`) does not import or call `geopy` (`location_provider.py` uses numeric floats and stdlib `urllib.request`). Upstream `pumapy==7.1.0` calls `Point(...)` only in `puma/utils/route_simulator.py` with numeric floats or tuples (`Point(lat, lon)`, `Point(lat, lon, 0)`, and `Nominatim._parse_code()` passing float `(lat, lon)` tuples to `Point.from_sequence()`). Neither Canvas nor PUMA passes unvalidated strings to `Point(str)` or `Point.from_string()`. |
| `requests==2.32.5` | `GHSA-gc5v-m9x4-r6x2` / `PYSEC-2026-2275` (`CVE-2026-25645`; fixed `2.33.0`) | CWE-377 insecure temporary file reuse in `requests.utils.extract_zipped_paths()`, which extracts `.zip`/`.egg`-resident paths to predictable names in the system temp directory (called internally by `requests/adapters.py` only when `DEFAULT_CA_BUNDLE_PATH` resides inside a zip archive). | **Not reachable in supported `.venv` installs:** Canvas never imports `requests`. Upstream `pumapy` calls `requests.get()` only in `utils/route_simulator.py` (OSRM) and `apps/ios/app_store/app_store.py` (iOS lookup); neither Canvas nor PUMA calls `extract_zipped_paths()`. Because `Install-PUMA-Canvas-Native.ps1` unpacks `certifi/cacert.pem` as a normal file on disk inside `.venv`, `extract_zipped_paths()` returns at `os.path.exists(path)` without touching `%TEMP%`. Reachable only if manually repackaged into a zipped `.egg` or single-file archive on a shared multi-user host. |
| `urllib3==2.6.3` | `CVE-2026-44431` (`2.7.0`), `CVE-2026-44432` (`2.7.0`), `CVE-2026-97687` (`2.8.0`), `CVE-2026-97688` (`2.8.0`), `CVE-2026-97689` (`2.8.0`) | **44431:** Auth header leak on cross-origin redirect in `ProxyManager.connection_from_url().urlopen(..., assert_same_host=False)`. **44432:** Brotli decompression bomb during streaming `read(amt=N)`/`drain_conn()`. **97687:** Target TLS settings leaking to an HTTPS proxy connection. **97688 / 97689:** Chunked Deflate infinite loop or unbounded chunk-size buffering in `HTTPResponse.stream()`/`read_chunked()`. | **Conditioned on proxy or external PUMA calls:** Canvas backend does not import `urllib3`. `.venv` callers are `selenium`/`Appium-Python-Client` (`remote_connection.py`) and `requests` (in PUMA `route_simulator.py` / `app_store.py`). Appium uses direct loopback HTTP (`127.0.0.1:4723`, no redirects or proxies). `44431` is further avoided because `requests` sets `redirect=False` at `urllib3` level. Streaming and proxy CVEs (`44432`, `97687`, `97688`, `97689`) require either invoking PUMA's optional OSRM/iTunes lookups over an untrusted or MITM'd network or configuring an untrusted `HTTP(S)_PROXY`. |
| `setuptools==80.9.0` *(+ vendored `jaraco.context==5.3.0`, `wheel==0.45.1`)* | `CVE-2026-59890` (`83.0.0`), `GHSA-xmj3-9gf7-h52w` (`84.1.0`), `CVE-2026-23949` (`6.1.0`), `CVE-2026-24049` (`0.46.2`) | **59890:** NFD/NFC `MANIFEST.in` exclusion bypass when building `sdist`. **xmj3:** Windows `namespace_packages.txt` traversal in legacy wheel installation. **23949:** Zip-Slip in `jaraco.context.tarball()`. **24049:** Arbitrary permission change in `wheel unpack` CLI. | **Unreachable at install and runtime:** Canvas never invokes `sdist`, legacy `setuptools`/`easy_install` wheel installers, `jaraco.context.tarball()`, or `wheel unpack`. Installation enforces `pip install --only-binary ':all:' --require-hashes` against `requirements-canvas-native-win-amd64-py312.lock`. |

Direct Canvas packages (`lxml==6.2.1`, `openpyxl==3.1.5`, `et-xmlfile==2.0.0`, `XlsxWriter==3.3.5`) show `0` known advisories in the audited snapshot.

---

## 3. Reporting a vulnerability

> **Warning:** Never attach real forensic case data, handset serials, LAN IP addresses, or credentials to security reports.

1. **Do not open public GitHub issues** for unpatched security vulnerabilities, evidence-integrity bypasses, or exploit scripts.
2. Submit a private security report using GitHub Private Vulnerability Reporting at `https://github.com/DFBlackCat/puma-canvas/security/advisories/new`. Include the Canvas version, active mode (**Normal** or **Demonstration**), pinned PUMA version, and sanitised reproduction steps.
3. If Private Vulnerability Reporting is unavailable, contact the repository maintainer (`DFBlackCat`) via GitHub without disclosing vulnerability details in a public issue.
