# Repository guidance for contributors and agents

This file defines mandatory repository-level rules for **PUMA Canvas**, including the permanent documentation maintenance policy, technical writing standards, architectural boundaries, and verification checks.

## 1. Repository boundaries

- **PUMA Canvas (`puma-canvas`)** owns visual workflow authoring, blueprints, variable resolution, execution orchestration, Device Manager, Library, Datasets & Packs, Journal, Session Recorder, exports, compatibility diagnostics, and runtime adapters.
- **Upstream `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`)** owns Android and iOS `StateGraph` models, UI selectors, and core action implementations. Do not modify pinned upstream `puma/` files inside Canvas commits or pull requests. Keep compatibility patches in `docs/upstream_contributions/` and non-invasive runtime overrides in `puma_canvas/compatibility/adapters.py`.
- **Packaging allowlists:** `Install-PUMA-Canvas-Native.ps1` and `Review-PUMA-Canvas-Install.ps1` explicitly reference:
  - `docs/puma_app_capabilities.json`
  - `docs/research_notes/android_brightness_gamma_mapping.md`
  - `docs/upstream_contributions/UPSTREAM_CONTRIBUTION_CANDIDATES.md`
  - `docs/upstream_contributions/nfi_puma_android15_settings_search_bar.patch`
  Keep these paths valid unless both scripts and their tests are updated in the same commit.
- **UI-referenced documentation paths:** `ui/modules/workbench-settings.js` and `ui/canvas.html` reference `README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `KNOWN_LIMITATIONS.md`, `TROUBLESHOOTING.md`, `SECURITY.md`, `docs/CANVAS_NATIVE_INSTALL.md`, and `docs/WINDOWS-NORMAL-ELIGIBILITY.md`. Do not rename or delete these files without updating the UI references.

## 2. Permanent documentation maintenance policy

Every feature addition, modification, removal, or significant behavioural change requires a corresponding documentation review in the same change set.

1. **`README.md` completeness:** `README.md` must always describe the complete current feature set of PUMA Canvas. Do not hide major capabilities solely inside subordinate documents.
2. **Definition of done:** A new feature is not complete until it is documented in `README.md`, the relevant topic guide under `docs/`, and `docs/feature-reference.md` (plus `CHANGELOG.md` for released changes).
3. **Removals and renames:** When removing, deprecating, or renaming a feature, UI control, CLI flag, script, or configuration variable, update or delete every corresponding reference across `README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `docs/`, and `.github/` templates.
4. **Screenshot accuracy:** Screenshots under `docs/media/` must represent the current interface, version badge, and navigation shell. Recapture affected screenshots from the running application in Demo mode using synthetic fixtures whenever UI layout, navigation, or primary workflows change. Never fabricate interfaces, execution outputs, or device states.
5. **Reproducible installation instructions:** Installation commands, version pins, prerequisite versions, PowerShell script flags, and verification commands must remain reproducible against the current repository state.
6. **Accurate status labelling:** Identify experimental functionality explicitly as experimental, partially implemented or gated capabilities as partial or gated, and unimplemented capabilities as not implemented. Never describe planned roadmap items as released functionality.
7. **Single source of truth:** Place detailed procedures, parameter tables, and specifications in one authoritative document and cross-link from `README.md` and related guides rather than duplicating prose.
8. **Release version alignment:** When bumping `VERSION` and `pyproject.toml`, update current-version references across `README.md`, `GETTING_STARTED.md`, `USER_GUIDE.md`, `TROUBLESHOOTING.md`, `KNOWN_LIMITATIONS.md`, `CONTRIBUTING.md`, `THIRD_PARTY_NOTICES.md`, `docs/CANVAS_NATIVE_INSTALL.md`, and `.github/ISSUE_TEMPLATE/bug_report.yml`.

## 3. Technical writing standards

Apply these rules to all maintained documentation (`README.md`, root Markdown guides, `docs/**/*.md`, and `.github/` templates). Historical entries in `CHANGELOG.md` and verbatim legal texts (`LICENSE`, `THIRD_PARTY_NOTICES.md` upstream quotes) retain their original wording.

- **British English:** Use `-ise`, `-yse`, `-isation`, `-our`, `-re`, doubled `-l-` (`cancelled`, `labelled`), `acknowledgement`, and UK noun/verb pairs (`licence`/`license`, `practice`/`practise`, `defence`/`defend`). Retain verbatim spelling inside code identifiers, UI labels, API fields, CLI flags, filenames, and proper nouns.
- **Audience and tone:** Write for experienced digital forensic practitioners, researchers, and technical professionals. Use calm, direct, concise language. Describe capabilities factually without marketing adjectives, exclamation marks, filler, patronising phrasing, or repeated disclaimers.
- **Punctuation and grammar:** Use the serial comma in lists of three or more items. Avoid em dashes; prefer commas, parentheses, or colons, or spaced en dashes (` – `) where a dash is warranted. Use closed en dashes (`–`) for ranges with full concluding numbers (`2020–2035`). Avoid contractions in formal, procedural, and reference documentation. Use sentence case for headings, table headers, and captions, with no trailing punctuation on headings.
- **Dates, times, and numbers:** Use `DD Month YYYY` in prose (`21 December 2026`) and ISO 8601 (`YYYY-MM-DD`, `HH:MM:SSZ`) for machine timestamps, logs, and metadata. Use the 24-hour clock. Spell out whole numbers one to nine in prose; use numerals for 10 and above, measurements, percentages, steps, and versions.
- **Abbreviations and Latin phrases:** Expand non-universal abbreviations on first use in a document. Replace Latin abbreviations (`e.g.`, `i.e.`, `etc.`) with `for example`, `that is`, and `and so on` in prose.
- **UI interaction verbs:** Use `select` for buttons, links, tabs, menus, radio options, and checkboxes; `clear` for deselecting checkboxes; `enter` for text-field values; `type` for literal keystrokes; `press` for keys and shortcuts; `open` and `close` for views and dialogues; `drag` for pointer drags; and `turn on` or `turn off` for toggle switches. Separate menu paths with unbolded ` > `.
- **Tables and blanks:** Do not leave table cells blank; write `None` or `Not applicable` where no value applies.
- **Privacy and hygiene:** Never commit handset serial numbers, IMEIs, private LAN IP addresses (`192.168.x.x`, `10.x.x.x`), personal filesystem paths (Windows user-profile directories or developer worktree paths), internal document IDs, credentials, or raw handset captures. Use synthetic identifiers and RFC 5737 addresses (`192.0.2.x`) in examples and tests.

## 4. Verification commands

Run these checks before committing changes:

```powershell
# 1. UI JavaScript syntax checks
Get-ChildItem -Path ui -Recurse -Filter '*.js' | ForEach-Object { node --check $_.FullName; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }

# 2. Python syntax compilation
$pyFiles = Get-ChildItem -Recurse -Filter '*.py' | Where-Object { $_.FullName -notmatch '\\(\.venv|__pycache__|research_prototypes)\\' }
foreach ($f in $pyFiles) { python -m py_compile $f.FullName; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } }

# 3. Unit tests (includes tests/test_docs_integrity.py)
$env:PUMA_MAP_OFFLINE = '1'
$env:PUMA_RUN_PHYSICAL_ACCEPTANCE = '0'
python -m unittest discover -s tests -p "test_*.py"
```

When changing installer scripts, runtime modules, or packaged assets, also review deterministic archive assembly:

```powershell
powershell -NoProfile -File .\New-PUMA-Canvas-NativeArchive.ps1 -OutputDir ..\tmp-archive -ReviewOnly
```

## 5. Git workflow

- Work on a scoped branch (`feat/...`, `fix/...`, `docs/...`) branched from `main`.
- Keep commits cohesive and verify CI checks pass on the target revision.
- Preserve `LICENSE` (`EUPL-1.2`), copyright notices, and `THIRD_PARTY_NOTICES.md` attributions.
