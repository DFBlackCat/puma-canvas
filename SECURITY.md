# Security policy

## 1. Execution and network trust model

PUMA Canvas (`0.8.0-beta.7`) is a local-first desktop web application binding exclusively to `127.0.0.1` IPv4 loopback and defaulting to offline operation (`PUMA_MAP_OFFLINE=1`) alongside pinned NFI PUMA (`pumapy==7.1.0`).

> **CAUTION:** Do not bind PUMA Canvas to `0.0.0.0`, reverse-proxy it onto a shared network, or expose Appium ports outside loopback.

Enforced controls across `server.py`, `export.py`, `device_ownership.py`, and installers:

- **Loopback, `Host`/`Origin`, and CSRF protection:** `FarmHTTPServer` binds to `127.0.0.1`, disables `SO_REUSEADDR` on Windows (`allow_reuse_address = os.name != "nt"`) to prevent port shadowing, validates exact `Host` and `Origin` headers, and requires a per-session `X-PUMA-Token` verified with `hmac.compare_digest` on every `POST` and `DELETE` route.
- **Browser and content headers:** Applies `Content-Security-Policy` (`default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and `Cache-Control: no-store`.
- **Request-size and path-containment guards:** Enforces a 24 MiB default `POST` limit (140 MiB for `/api/synthetic/upload-dataset`, 24 MiB capture cap), rejects symlinks and reparse-point chains across installers, packaging, imports, and bundle loaders, and checks archive limits in `check_package.py` and `pumax.py`.
- **Execution containment:** Demo mode (`--preview`) uses an isolated synthetic database and blocks ADB discovery, APK installation, provisioning, and physical dispatch server-side (`HTTP 403`). Unscoped physical transport fails closed (`PermissionError`). Synthetic and ambiguous device targets are refused prior to subprocess launch. Disposable-emulator provisioning refuses physical targets.
- **Permission and AI classifier isolation:** `interruption_registry.py` blocks automated selection of forbidden grant labels (`Allow`, `Grant`, `Accept`, Chrome `Turn it on`). The optional `interruption_classifier.py` defaults to `none`, scrubs secrets, scans for prompt injection, isolates UI XML inside `<UNTRUSTED_UI_DATA>`, forbids grant strategies, requires operator approval, and has zero ADB or Appium access.
- **Secret scrubbing and spreadsheet neutralisation:** Validators reject common secret key names (`password`, `passcode`, `pin`, `otp`, `secret`, `token`, `cookie`) in persisted payloads and `synthetic_core` outputs; exporters scrub token patterns and neutralise formula prefixes (`=`, `+`, `-`, `@`, and full-width equivalents) with `strings_to_formulas: False` in `xlsxwriter` writers. These safeguards supplement manual review rather than providing comprehensive PII detection.
- **SQL and proxy safety:** Queries use parameterised SQL throughout (`journal_query.py` never interpolates user literals). `doctor.py` probes local Appium with `ProxyHandler({})` and redirect disabled.

## 2. Upstream `pumapy==7.1.0` dependency advisories and reachability

Canvas maintains strict `pip check` compatibility with `pumapy==7.1.0` using 33 hash-verified binary wheels (`requirements-canvas-native-win-amd64-py312.lock`). Because upstream `pumapy==7.1.0` declares compatible-release (`~=`) upper bounds (`geopy~=2.4.1`, `requests~=2.32.5`, `setuptools~=80.9.0`, `urllib3~=2.6.3`), those transitive packages cannot be upgraded independently without breaking `pumapy==7.1.0` pins.

| Locked package | Advisories and fixed version | Vulnerability mechanism | Reachability and controls in PUMA Canvas |
| --- | --- | --- | --- |
| `geopy==2.4.1` | `GHSA-mhvh-fq92-pfmr` / `PYSEC-2026-4218` (`CVE-2026-77387`; fixed `2.5.0`); `CVE-2026-144574` (`<=2.5.0`) | Catastrophic regex backtracking (ReDoS) in `geopy.Point.from_string()` parsing malformed coordinate strings | **Unreachable in normal operation:** Canvas does not import `geopy` (`location_provider.py` uses numeric floats and stdlib `urllib.request`). Upstream `pumapy==7.1.0` calls `Point(...)` only in `puma/utils/route_simulator.py` with numeric floats or float tuples, never unvalidated strings. |
| `requests==2.32.5` | `GHSA-gc5v-m9x4-r6x2` / `PYSEC-2026-2275` (`CVE-2026-25645`; fixed `2.33.0`) | CWE-377 insecure temporary file reuse in `requests.utils.extract_zipped_paths()` when `DEFAULT_CA_BUNDLE_PATH` resides inside a zip archive | **Not reachable in supported `.venv` installs:** Canvas never imports `requests`. Upstream `pumapy` calls `requests.get()` only in `utils/route_simulator.py` and `apps/ios/app_store/app_store.py`. `certifi/cacert.pem` is unpacked as a normal file inside `.venv`. |
| `urllib3==2.6.3` | `CVE-2026-44431` (`2.7.0`), `CVE-2026-44432` (`2.7.0`), `CVE-2026-97687` (`2.8.0`), `CVE-2026-97688` (`2.8.0`), `CVE-2026-97689` (`2.8.0`) | Cross-origin redirect auth leak (`44431`), Brotli decompression bomb (`44432`), proxy TLS leak (`97687`), chunked Deflate loop or unbounded buffering (`97688`, `97689`) | **Conditioned on proxy or external PUMA calls:** Canvas backend does not import `urllib3`. Appium uses direct loopback HTTP (`127.0.0.1:4723`, no redirects or proxies). Streaming/proxy CVEs require external OSRM/iTunes calls over an untrusted network or an untrusted `HTTP(S)_PROXY`. |
| `setuptools==80.9.0` (with vendored `jaraco.context==5.3.0`, `wheel==0.45.1`) | `CVE-2026-59890` (`83.0.0`), `GHSA-xmj3-9gf7-h52w` (`84.1.0`), `CVE-2026-23949` (`6.1.0`), `CVE-2026-24049` (`0.46.2`) | `MANIFEST.in` exclusion bypass (`59890`), legacy `namespace_packages.txt` traversal (`xmj3`), Zip-Slip in `jaraco.context.tarball()` (`23949`), `wheel unpack` permission issue (`24049`) | **Unreachable at install and runtime:** Canvas never runs `sdist`, legacy wheel installers, `jaraco.context.tarball()`, or `wheel unpack`. Installation enforces `pip install --only-binary ':all:' --require-hashes`. |

Direct Canvas packages (`lxml==6.2.1`, `openpyxl==3.1.5`, `et-xmlfile==2.0.0`, `XlsxWriter==3.3.5`) showed zero known advisories in the audited snapshot.

## 3. Reporting a vulnerability

> **CAUTION:** Never attach real case data, handset serials, LAN IP addresses, or credentials to security reports.

1. Do not open public GitHub issues for unpatched security vulnerabilities, containment bypasses, or exploit scripts.
2. Submit a private report via GitHub Private Vulnerability Reporting at `https://github.com/DFBlackCat/puma-canvas/security/advisories/new` with the Canvas version, active mode (**Normal** or **Demo**), pinned PUMA version, and sanitised reproduction steps.
3. If Private Vulnerability Reporting is unavailable, contact the repository maintainer (`DFBlackCat`) via GitHub without disclosing details publicly.
