# Development and contribution

This guide covers local development, automated testing, packaging, receipt auditing, and documentation maintenance for PUMA Canvas `0.8.0-beta.7`. See [Contributing](../CONTRIBUTING.md) for concise repository policy and pull-request expectations.

## Local environment

1. Install 64-bit Python `3.12`, Node.js `20+`, and Git for Windows.
2. Clone `https://github.com/DFBlackCat/puma-canvas.git` and create a virtual environment.
3. Install lightweight test dependencies (matching `.github/workflows/ci.yml`):

   ```powershell
   python -m pip install -r requirements-canvas.txt lxml
   ```

For live Android execution or full runtime dependency parity, install against a verified NFI PUMA `7.1.0` checkout using `requirements-canvas-native-win-amd64-py312.lock` (see [Installation and configuration](installation-and-configuration.md)).

## Automated verification suite

The repository includes 40 `tests/test_*.py` modules containing 438 `unittest` methods (plus 10 standalone tests in `research_prototypes/pairwise_coverage/test_pairwise_prototype.py`), 65 UI JavaScript files checked via `node --check`, and `tests/test_docs_integrity.py` covering links, assets, version alignment, feature-inventory consistency, and privacy hygiene.

Run the CI-equivalent suite locally:

```powershell
# UI JavaScript syntax checks
Get-ChildItem -Path ui -Recurse -Filter '*.js' | ForEach-Object {
  node --check $_.FullName
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# Python syntax compilation
$pyFiles = Get-ChildItem -Recurse -Filter '*.py' | Where-Object {
  $_.FullName -notmatch '\\(\.venv|__pycache__|research_prototypes)\\'
}
foreach ($f in $pyFiles) {
  python -m py_compile $f.FullName
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

# Unit and documentation integrity tests
$env:PUMA_MAP_OFFLINE = '1'
$env:PUMA_RUN_PHYSICAL_ACCEPTANCE = '0'
python -m unittest discover -s tests -p "test_*.py"
```

Additional specialist harnesses in `tests/` (not run automatically by CI):

- `tests/run_virtual_device_acceptance.py`: Virtual-device acceptance runner against a disposable AVD.
- `tests/run_virtual_regression_lab.py`: Autonomous regression lab runner using `puma_canvas/virtual_regression_lab.py`.
- `tests/Invoke-Candidate-Windows-QA.ps1` and `tests/windows_normal_candidate_qa.py`: Windows Normal candidate QA harness verifying installation integrity, port refusal, missing dependencies, and profile isolation.

## Deterministic packaging and receipt checks

`New-PUMA-Canvas-NativeArchive.ps1` produces a deterministic ZIP (fixed entry timestamp `2026-01-01T00:00:00Z`) and paired `canvas-native-source-manifest-v1` `.manifest.json`, excluding `.git`, `.github`, `tests`, `research_prototypes`, and local data directories:

```powershell
# Dry-run review
powershell -NoProfile -File .\New-PUMA-Canvas-NativeArchive.ps1 -OutputDir ..\tmp-archive -ReviewOnly

# Build archive and manifest
powershell -NoProfile -File .\New-PUMA-Canvas-NativeArchive.ps1 -OutputDir ..\tmp-archive
```

Audit an installed directory against its receipt with:

```powershell
powershell -NoProfile -File .\Review-PUMA-Canvas-Install.ps1 -Installation <install-root> -Mode Normal
```

## Documentation maintenance workflow

Follow [AGENTS.md](../AGENTS.md) on every change:

1. Update `README.md`, `docs/feature-reference.md`, and the relevant topic document in the same commit as any feature change, removal, or rename.
2. Recapture affected screenshots under `docs/media/` from Demo mode when UI layout or primary workflows change.
3. Run `python -m unittest tests/test_docs_integrity.py` before pushing.
4. Keep `docs/puma_app_capabilities.json`, `docs/research_notes/android_brightness_gamma_mapping.md`, `docs/upstream_contributions/UPSTREAM_CONTRIBUTION_CANDIDATES.md`, and `docs/upstream_contributions/nfi_puma_android15_settings_search_bar.patch` at their fixed paths (referenced by installer allowlists).

## Upstream NFI PUMA boundary

Keep `NetherlandsForensicInstitute/puma` (`7.1.0`) unmodified inside Canvas commits. Record selector bugs or Android-version compatibility findings as minimal patches in `docs/upstream_contributions/` or reversible in-memory overrides in `puma_canvas/compatibility/adapters.py`.
