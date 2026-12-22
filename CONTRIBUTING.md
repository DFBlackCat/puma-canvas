# Contributing to PUMA Canvas

**PUMA Canvas** is an independent open-source visual workbench for mobile ground-truth and training data generation built on the Netherlands Forensic Institute [PUMA framework](https://github.com/NetherlandsForensicInstitute/puma). It is not an official NFI product.

PUMA Canvas (`0.8.0-beta.7`) is licensed under [`EUPL-1.2`](LICENSE) for compatibility with NFI PUMA. All contributors must follow the [Code of Conduct](CODE_OF_CONDUCT.md) and the documentation rules in [`AGENTS.md`](AGENTS.md). Schemas and interfaces may evolve before `1.0.0`.

## 1. Where changes belong

- **PUMA Canvas (`puma-canvas`):** Visual workflow authoring, blueprints, Magic Variables, Device Manager, Library, Datasets & Packs, Journal, Session Recorder, execution overlays, compatibility diagnostics, runtime adapters, and exports.
- **Upstream `NetherlandsForensicInstitute/puma`:** Android or iOS `StateGraph` models, UI selectors, and core action implementations. Keep the pinned `pumapy==7.1.0` checkout unmodified inside Canvas pull requests.

## 2. Asset and privacy hygiene

1. **Icons and media:** Archives ship 23 original PUMA Canvas SVG icons (`EUPL-1.2`), `android_settings.png`, three device SVGs, five workspace brand marks plus `mascot.png`, and 24 unmodified `CC0-1.0` audio cues (see [Third-party notices](THIRD_PARTY_NOTICES.md)). Any bundled library or media file requires an OSI-approved or `CC0-1.0` licence notice.
2. **Clean commits:** Keep handset serials, IMEIs, private LAN IP addresses (`192.168.x.x`, `10.x.x.x`), personal filesystem paths, internal document identifiers, credentials, and raw handset captures out of commits, tests, and documentation. Use synthetic identifiers and RFC 5737 addresses (`192.0.2.x`).

## 3. Documentation requirement

Every feature addition, modification, removal, or significant behavioural change must update `README.md`, `docs/feature-reference.md`, and the relevant topic guide in the same pull request, following [`AGENTS.md`](AGENTS.md). Recapture affected screenshots under `docs/media/` from Demo mode when UI layout or navigation changes.

## 4. Checks before submitting a pull request

Run JavaScript syntax checks, Python compilation, the unit and documentation-integrity test suite, and archive review locally (see [Development and contribution](docs/development-and-contribution.md)):

```powershell
Get-ChildItem -Path ui -Recurse -Filter '*.js' | ForEach-Object { node --check $_.FullName; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }
$pyFiles = Get-ChildItem -Recurse -Filter '*.py' | Where-Object { $_.FullName -notmatch '\\(\.venv|__pycache__|research_prototypes)\\' }
foreach ($f in $pyFiles) { python -m py_compile $f.FullName; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }
$env:PUMA_MAP_OFFLINE = '1'; $env:PUMA_RUN_PHYSICAL_ACCEPTANCE = '0'
python -m unittest discover -s tests -p "test_*.py"
powershell -NoProfile -File .\New-PUMA-Canvas-NativeArchive.ps1 -OutputDir ..\tmp-archive -ReviewOnly
```
