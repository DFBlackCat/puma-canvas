# Contributing to PUMA Canvas

**PUMA Canvas** is an independent open-source visual workbench for generating mobile ground-truth and training data on top of the Netherlands Forensic Institute's [PUMA framework](https://github.com/NetherlandsForensicInstitute/puma). It is not an official NFI product.

> **Note:** PUMA Canvas (`0.6.0-beta.2`) is licensed under [`EUPL-1.2`](LICENSE) for compatibility with NFI PUMA. Please follow our [Code of Conduct](CODE_OF_CONDUCT.md) in issues and pull requests. Schemas and interfaces may evolve before `1.0.0`.

---

## 1. Where changes belong

- **PUMA Canvas (`puma-canvas`):** Visual workflow authoring, blueprints, Magic Variables, execution overlays, review controls, run history, session recording, and exports.
- **Upstream `NetherlandsForensicInstitute/puma`:** Android or iOS `StateGraph` models, UI selectors, and core action implementations. Keep the pinned `pumapy 7.1.0` checkout unmodified inside Canvas pull requests.

---

## 2. Asset and privacy hygiene

1. **Icons and media:** Archives ship **23 original PUMA Canvas SVG icons** (`EUPL-1.2`) and exclude the 33 historical third-party PNGs (see [Third-party notices](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md)). Built-in monogram badges cover unmapped apps automatically. Every bundled library or media file needs an OSI-approved or `CC0-1.0` notice in [Third-party notices](THIRD_PARTY_NOTICES.md).
2. **Clean commits:** Keep handset serials, private LAN IPs (`192.168.x.x`), personal filesystem paths, credentials, and raw handset captures out of pull requests. Use `[SIMULATION]` fixtures and RFC 5737 addresses (`192.0.2.x`) in tests and docs.

---

## 3. Checks before submitting a pull request

Run JS syntax checks, Python compilation, the unit test suite, and archive assembly locally (mirrored in `.github/workflows/ci.yml`):

```powershell
Get-ChildItem -Path ui -Recurse -Filter '*.js' | ForEach-Object { node --check $_.FullName }
python -m py_compile (Get-ChildItem -Filter '*.py' -Name)
$env:PUMA_MAP_OFFLINE = '1'; $env:PUMA_RUN_PHYSICAL_ACCEPTANCE = '0'
python -m unittest discover -s tests -p "test_*.py"
powershell -NoProfile -File .\New-PUMA-Canvas-NativeArchive.ps1 -OutputDir .\tmp-archive
```
