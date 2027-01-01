# Independent final review (`0.9.0-rc.7`, Operation KEYSTONE)

## 1. Review identity and zero-authoring attestation

| Field | Value |
| --- | --- |
| Release version and stage | `0.9.0-rc.7` (`preliminary_v1_candidate`) |
| Branch | `feat/keystone-0.9.0-rc7` |
| Reviewed HEAD commit | `aef0936583ec825ad1f7ed10b733680b4960d5f1` |
| Reviewed Git tree | `a8d8c2740ed43a58b7c6ebd6d1fa296974c33fed` |
| Baseline commit | `6459b102c3a7429730de066a780eaf419142e7f0` |
| Baseline Git tree | `a589f86f9dfa69878b5c0b81abda444ab90951de` |
| Pinned upstream `puma/` commit | `2692ddc896c624d12ea8f8c877948992375cb877` (zero edits in diff) |
| Changed files (`6459b10..aef0936`) | `41` files (`3,768` insertions, `395` deletions); zero lockfile or `puma/` changes |
| Review posture | Fresh, zero-authoring adversarial assurance reviewer |
| Gate J physical hardware status | **`BLOCKED-HARDWARE` / `PENDING`** (must not promote to General Availability) |

**Zero-authoring attestation:** This review was executed by a fresh independent reviewer with zero involvement in Operation KEYSTONE Waves 1 to 3 authoring, commits, or regression runs. No repository file was modified except creating this report (`docs/keystone/FINAL_INDEPENDENT_REVIEW.md`). No commit, push, merge, tag, `puma/` modification, or physical device access occurred, and every temporary directory created during adversarial probing was removed (no `local-data/` directory remains in the worktree).

## 2. Verdict

**Verdict: `APPROVED-WITH-MINOR-FINDINGS`**

| Severity | Count | Finding IDs |
| --- | ---: | --- |
| Critical | 0 | None |
| High | 0 | None |
| Medium | 1 | `KEY-M01` |
| Low | 6 | `KEY-L01`, `KEY-L02`, `KEY-L03`, `KEY-L04`, `KEY-L05`, `KEY-L06` |
| Hardware blocker (external) | 1 | `HW-01` (Gate J physical acceptance remains `BLOCKED-HARDWARE` / `PENDING`) |

Engineering changes across `3d6f25a`, `1872f98`, `c3fa69f`, and `aef0936` close the escalated `BAS-L07(a)` High policy bypass, bind execution policy into single-use approval tokens, enforce strict HTTP `400` validation across launch routes, unify all seven `UNCERTAIN_OUTCOME_STATUSES`, harden the in-process caches, fix the targeted UI residuals, remove all `U+2014` em dashes from `_render_journal_gtd_dossier_html()`, isolate macOS Finder launches onto `../canvas-rc7-data`, and align Windows installer `$runtimeFiles`. One genuine Medium counter-example (`KEY-M01`) was reproduced against commit `aef0936`: the `finally` verdict check in `puma_canvas/engine/scheduler.py` drops all non-terminal `scenario_node_runs` rows outside `node_results` instead of only verified consumed `manual_checkpoint` rows. `KEY-M01` does not block Gate J physical acceptance on Tiers 1 to 4 (none of which contain `manual_checkpoint` nodes), and it should be fixed before General Availability alongside `HW-01`.

**Release boundary statement:** Physical hardware acceptance (Gate J, `HW-01`) remains **`BLOCKED-HARDWARE` / `PENDING`**. Do not tag or declare `0.9.0-rc.7` generally available until Tiers 1 to 4 pass on dedicated laboratory Android, Apple Silicon Mac, and iPhone hardware with sanitised evidence retained outside Git.

## 3. Git history and Wave 3 regression verification

### 3.1 Commit chain and scope hygiene

Verified via `git log --oneline -8`, `git rev-parse`, `git status --short`, and `git diff 6459b10..aef0936 --stat`:

- `aef0936` `fix(policy): keep node_failed prefix in strict halt reasons and ignore pending resume rows`
- `c3fa69f` `docs(keystone): add RC7 assurance deliverables, scenarios, and setup fixes`
- `1872f98` `fix(keystone): harden caches, UI residuals, and Mac/Windows deployment scripts`
- `3d6f25a` `fix(policy): enforce hard safety stops, policy binding, and resume integrity`
- `6459b10` `fix(bastion): close Gate I findings BAS-M01, BAS-M02, BAS-L04, BAS-L05, and BAS-L06` (baseline)
- Exact HEAD SHA matches `aef0936583ec825ad1f7ed10b733680b4960d5f1`; tree matches `a8d8c2740ed43a58b7c6ebd6d1fa296974c33fed`.
- Working tree was clean prior to writing this report. Zero edits match `^puma/`, lockfiles, `requirements*.in/.txt/.lock`, `pyproject.toml`, or `package*.json`.

### 3.2 Wave 3 regression logs (independently inspected)

Inspected `SUMMARY.txt`, `ALL_SKIPS.txt`, `wave1_separate.log`, `wave10_separate.log`, `staged_parity_audit.log`, `archive_review_only.log`, `static_py_compile.log`, `static_node_check.log`, `static_shell.log`, and tails of `detached_full.log`, `staged_unit_suites.log`, and all seven `e2e_*.log` files:

| Step | Verified result |
| --- | --- |
| `STATIC_PY_COMPILE` | `exit=0`, `checked=259`, `errors=0` |
| `STATIC_NODE_CHECK` | `exit=0`, `checked=67`, `errors=0` |
| `STATIC_SHELL_LF_BASHN` | `exit=0`, `checked=11`, `errors=0` |
| `DETACHED_FULL_SUITE` | `exit=0`, `Ran 918 tests in 276.568s`, `OK (skipped=29)` (all 29 skips enumerated in `ALL_SKIPS.txt`: 26 absent staged `puma/` or archive dir, 3 OS symlink permission skips) |
| `WAVE1_SEPARATE` | `exit=0`, `Ran 7 tests in 0.825s`, `OK` |
| `WAVE10_SEPARATE` | `exit=0`, `Ran 5 tests in 0.433s`, `OK` |
| `STAGED_PARITY_AUDIT` | `exit=0`, `total_failures: 0`, `unresolved_entries: 0`, `allow_unresolved: false` |
| `STAGED_UNIT_SUITES` | `exit=0`, `Ran 218 tests in 99.580s`, `OK (skipped=2)` (1 pre-fix gap gate skipped because all gaps resolved; 1 OS symlink permission skip) |
| Browser E2E (7 suites) | `7/7` `exit=0` (`test_bastion_browser_e2e` 4 tests, `test_bridge_browser_e2e` 1, `test_drift_browser_e2e` 1, `test_intervention_browser_e2e` 2, `test_observer_browser_e2e` 1, `test_parity_browser_e2e` 1, `test_clarity_visual_and_ux` 1) |
| `ARCHIVE_REVIEW_ONLY` | `exit=0`, `total_files: 438` (`ui_file_count: 144`, `non_ui_file_count: 294`), `version: 0.9.0-rc.7`, `working_tree_clean: true` |

Note on `DETACHED_FULL_SUITE`: `SUMMARY.txt` transparently records that discovery mutated `docs/convergence/convergence_adversarial_report.json` and restored it afterward, leaving `WORKTREE_STATUS_AFTER: CLEAN`.

## 4. Executable adversarial probes and outcomes

Every probe below was executed independently against `aef0936583ec825ad1f7ed10b733680b4960d5f1` using the development CPython `3.12` interpreter (`-B`), Node.js, Git Bash, and the Windows PowerShell AST parser against isolated temporary directories.

| Probe | Target | Outcome |
| --- | --- | --- |
| 1 | `intervention.parse_execution_policy_request()` (30 cases: valid, whitespace, uppercase, `""`, `"\t\n"`, `0`/`1`, `True`/`False`, list, string `"true"`/`"false"`, contradictory pairs, invalid `defaults["execution_policy"]`) | **PASS** (note `KEY-L03`: `defaults={"execution_policy": ""}` / `"   "` silently fall back to `("strict", False)` while explicit payload `""` / `"   "` raise `ValueError`; `interactive_recovery=True` overrides `defaults.execution_policy="strict"`, `False` overrides `"best_effort"`) |
| 2 | `models.normalize_scenario()` (11 cases: `execution_policy` string/case/type/empty, `halt_all_phones` bool/string/int) | **PASS** with `KEY-L03`: valid policies and `halt_all_phones=True` preserved; invalid strings/int/bool `execution_policy` raise `ValueError`; empty/whitespace `execution_policy` and non-`True` `halt_all_phones` (`"false"`, `"true"`, `1`, `False`) silently dropped |
| 3 | `_edge_is_eligible()` and `_required_edge_eligible()` with `skip_dependents` + `on_failure` edge and `hard_blocked_reason` / `best_effort_blocked_reason` | **PASS**: `skip_dependents` allows `on_failure` edge (`True`), blocks `always` (`False`), and blocks both `on_failure` and `always` when `hard_blocked_reason` or `best_effort_blocked_reason` is set (`False`) |
| 4 | `UNCERTAIN_OUTCOME_STATUSES` identity and `_evaluate_step_policy_outcome()` across all 7 statuses plus `VersionMismatchError`, `ForensicError`, `ValueError`, `PermissionError` | **PASS**: exact 7-status `frozenset` shared by identity in `intervention.py`, `scheduler.py`, and `step_execution.py`; every status and hard blocker returns its block reason with `eligible=True` even with `on_failure="continue"` and outgoing fallback edge |
| 5 | `resume_mixed_plan()` with an **unattempted automated node** (`a3_forgotten`, `action_id="search_place"`) left `'pending'` in `scenario_node_runs` outside `allowed_remaining` | **FAIL (`KEY-M01`)**: returned `state="completed"`, `verification_status="checks_passed"` while `a3_forgotten` remained `'pending'` (`{'a1': 'passed', 'mc1': 'pending', 'a2': 'passed', 'a3_forgotten': 'pending'}`) |
| 6a | `strict` + `on_failure="continue"` + `post_activity` `ForensicError` (`outcome_status="post_activity_error"`) | **PASS (minor note `KEY-L02`)**: `b` skipped, device halted with `node_failed (uncertain_physical_effect)`, run `failed`; node `a` recorded as `failed` rather than `inconclusive` |
| 6b | `best_effort` + `repeat.count=2` + `VersionMismatchError` | **PASS**: `a` called once (`calls=['a']`), no repeat, `b` skipped, `state="completed_with_review"`, `best_effort_halted_reasons={'a': 'version_drift_blocker'}` |
| 6c / 6c2 | `strict` and `best_effort` + Site A `VersionMismatchError` + `retry=2` + `retry_eligible=True` + `on_failure="continue"` | **PASS**: `a` called once (`calls=['a']`), `b` skipped; `strict` halted with `node_failed (version_drift_blocker)`, `best_effort` halted with `version_drift_blocker` |
| 6d | `assisted` + `on_failure="continue"` + `on_failure` fallback edge + compile `ValueError` (`stop_run`) | **PASS**: paused once (`paused=1`), run `cancelled`, `a='failed'`, `fb='cancelled'` |
| 6e / 6f | `assisted` + `uncertain_physical_effect=True` + `skip_with_dependents` and `manual_substitute(observed)` with fallback edge | **PASS (note `KEY-L06`)**: `skip_with_dependents` yielded `a='skipped'`, `fb='skipped'`, `sib='skipped'`; `manual_substitute(observed)` yielded `a='inconclusive'`, `fb='skipped'`, `sib='passed'` (`halted=''`) |
| 6g | `strict` + `halt_all_phones=False` versus `True` | **PASS**: `False` ran `phone-b` (`{'a': 'failed', 'b': 'passed'}`); `True` halted `phone-b` (`{'a': 'failed', 'b': 'skipped'}`, `halted_reason='node_failed:phone-a'`) |
| 6h | `strict` + `VersionMismatchError` at Site A versus Site B | **PASS**: both sites record `node_failed (version_drift_blocker)` and skip `b` |
| 6i | `best_effort` + all 7 `UNCERTAIN_OUTCOME_STATUSES` | **PASS**: all 7 produced `state="completed_with_review"`, `a='inconclusive'`, `b='skipped'`, `halted=<exact status>` |
| 6j | `strict` + `on_failure="skip_dependents"` (with `overrides=["on_failure"]`) + `on_failure` fallback edge + non-safety `NoSuchElementException` | **PASS**: `a='failed'`, `req='skipped'`, `fb='passed'`, `halted=''` (without `"overrides": ["on_failure"]`, `bindings._resolve_policies()` inherits `defaults.on_failure="stop"` by design; all 4 acceptance scenario JSONs correctly set `"overrides": ["on_failure"]` on every non-`stop` node) |
| 7a | `normal_admission.issue()` (`strict`, `saved.defaults.execution_policy="best_effort"`) consumed with fresh tokens | **PASS**: `best_effort`, `assisted`, omitted (defaults to `best_effort`), and `interactive_recovery=True` all rejected with `PermissionError`; replay of consumed token rejected with `PermissionError`; matched `strict` passed policy binding (stopped only by `direct_local_run` endpoint guard on `consume()` versus `consume_execution_scope_v2()`) |
| 7b | Live loopback `server.py` HTTP `POST` across launch routes (9 invalid payloads each) | **PASS**: all `27/27` requests to `/api/scenarios/normal-approval`, `/api/scenarios/test/start`, and `/api/scenarios/execute` returned HTTP `400`; `/api/scenarios/rehearse` returned `403` in Normal mode; `/api/scenario-runs/srun-fake/resume` returned `404` |
| 8 | `step_execution._step_scenario_test()` compile `ValueError` + all 7 `UNCERTAIN_OUTCOME_STATUSES` with `on_failure="continue"` | **PASS**: compile error settled `status="failed"`, `step0="failed"`; all 7 uncertain statuses forced `status="needs_review"`; `outcome_unknown` mapped to `canvas_execution_receipts` `disposition="uncertain_outcome"`, `outcome_unknown=1` |
| 9a | `journal_store._DATASET_META_CACHE` and `ensure_schema()` | **PASS (minor note `KEY-L04`)**: mutation isolation, `sup_ids` override bypass, `os.replace()` DB swap with identical `(count, max_seq, tail_id)`, FIFO cap `12` (16 DBs -> `len=12`), 12-thread stress, dropped-trigger rebuild (all 4 triggers), and dropped `root_entry_id` + `execution_host_id` rebuild all passed; in-place `sqlite3.Connection.backup()` preserving inode and `(count, max_seq, tail_id)` stayed stale (`KEY-L04`) |
| 9b | `intervention.ensure_schema()` dropped triggers rebuild | **PASS**: both `trg_scenario_run_interventions_no_delete` and `trg_scenario_run_interventions_monotonic` rebuilt cleanly |
| 9c | `action_catalog` empty `{}` mutation safety, cap `16`, non-native invalidation | **PASS**: empty `{}` isolated, 20 roots capped at `len=16`, `_disabled_builtins.json`, new `manifest.json`, edited `manifest.json`, and `active/manifest.json` all changed `catalog_cache_key()` |
| 9d | `farm_service._CAPABILITIES_REGISTER_CACHE` root switch and mutation isolation | **PASS**: switching `wb.RESEARCH` between `reg1` and `reg2` invalidated cleanly; mutating `i1` did not pollute subsequent read `i3` |
| 9e | `blueprints.ensure_builtin_books_and_blueprints()` dropped table rebuild | **PASS**: dropped `blueprints` table rebuilt on cache hit |
| 9f / 9g | `location_provider._GEO_CACHE` and `workbench._ICON_REGISTRY_CACHE` / `_LAST_DISCOVERY_STATUS` | **PASS**: `_GEO_CACHE` mutation-isolated and capped at `256`; `_ICON_REGISTRY_CACHE` mutation-isolated; `_LAST_DISCOVERY_STATUS` capped at `64` |
| 10 | UI inspection (`ui/modules/run-controls.js`, `dialog-interactions.js`) and `export.py` | **PASS**: `qrPolicyCtl` appears twice only (bind line 2126, read line 2296; dead binding removed); all 3 `bindExecutionPolicySelector` calls pass `{ persistOnChange: false }`; `confirmPhysicalRun` saves only when `accepted` is true; `BAS-L02` metadata-only note and clarified `Strict` copy present; `0` leftover `test-begin-btn` references in `dialog-interactions.js`; `0` `U+2014` and `0` `U+2013` in `_render_journal_gtd_dossier_html()` (`56,035` chars) |
| 11 | Git Bash (`bash -n`, Bash 3.2 scan, CR bytes, 12 argv/VERSION cases with spaces) | **PASS**: `0` CR bytes in all 5 `.sh`/`.command` files; `bash -n` OK; zero Bash 4+ constructs; `Start-Canvas-Mac.command` injects `--data-dir ../canvas-rc7-data` with spaces in path and CRLF `VERSION`, respects `--data-dir=...`, `--data-dir <val>`, `--` separator, non-RC tags, plain versions, missing `VERSION`, and dangling `--data-dir`; `scripts/mac_launch_rc4.sh:226-227` checks `venv/bin/python` before `.venv/bin/python` |
| 12 | PowerShell AST and `$runtimeFiles` check (`Install-PUMA-Canvas-Native.ps1`, `Review-PUMA-Canvas-Install.ps1`) | **PASS**: `0` AST parse errors in both scripts; all 7 newly added `$runtimeFiles` entries match identically across both scripts and exist on disk |

## 5. Findings table

| ID | Severity | Location | Reproduction evidence | Recommended fix |
| --- | --- | --- | --- | --- |
| `KEY-M01` | **Medium** | `puma_canvas/engine/scheduler.py:2470-2473` (`aef0936`) | Probe 5: `resume_mixed_plan()` with `a1='passed'`, `mc1='pending'`, `a2='passed'` (in `allowed_remaining`), and unattempted automated node `a3_forgotten='pending'` (outside `allowed_remaining`) finalised as `state='completed'`, `verification_status='checks_passed'`. Any non-terminal row (`pending`, `running`, `awaiting_intervention`) outside `node_results` is silently skipped rather than only verified consumed `manual_checkpoint` rows. | Exclude a `pending` row only when `node_map.get(p_nid, {}).get("action_id") == "manual_checkpoint"` and it corresponds to a consumed boundary record in `canvas_manual_boundaries` (with `token_consumed=1`). Treat any other non-terminal row (`pending`, `running`, `awaiting_intervention`) outside `node_results` as non-passed (`completed_with_review` / `needs_review`). |
| `KEY-L01` | Low | `docs/keystone/RESIDUAL_RISK_REGISTER.md:14, 20, 26` | Rows for `BAS-L03` (dead `qrPolicyCtl` binding) and `BAS-L07(b)` (em dashes in `_render_journal_gtd_dossier_html()`) still say `DEFERRED`, contradicting Wave 2 commit `1872f98` where both were removed and verified (`2` remaining `qrPolicyCtl` references; `0` `U+2014` in `export.py` dossier renderer). Line 26 also retains placeholder `[UPDATED IN WAVE 3/4]` for the `CE1` to `CE19` crosswalk even though `EXECUTION_POLICY_MATRIX.md` already lists all 19 items. | Update `BAS-L03` and `BAS-L07(b)` to `CLOSED` (`1872f98`), and replace the line 26 placeholder with a direct pointer to `EXECUTION_POLICY_MATRIX.md` Section 6. |
| `KEY-L02` | Low | `puma_canvas/engine/scheduler.py:1461-1467, 1517-1521` | Probe 6a: under `strict` with `on_failure="continue"` and a `post_activity` `ForensicError` whose `outcome_status` is `"post_activity_error"` and `failure_category` is `"automation_failure"`, the track halts fail-closed (`node_failed (uncertain_physical_effect)`, `b='skipped'`), yet node `a` stays `failed` instead of `inconclusive` (whereas `best_effort` unconditionally records `inconclusive` / `completed_with_review`). | Record `inconclusive` whenever `block_reason == "uncertain_physical_effect"` under both `strict` and `best_effort`, or document the intentional difference in `EXECUTION_POLICY_MATRIX.md`. |
| `KEY-L03` | Low | `puma_canvas/engine/models.py:51-65, 301-302`; `puma_canvas/engine/intervention.py:259-271` | Probes 1 and 2: `defaults={"execution_policy": ""}` / `"   "` silently fall back to `"strict"` (whereas explicit request payloads reject empty/whitespace strings with `ValueError`), and `normalize_scenario()` silently drops non-`True` `halt_all_phones` values such as `"true"` or `1` without raising `ValueError` (`"false"` fails closed). | Reject empty/whitespace `defaults["execution_policy"]` strings and non-boolean `halt_all_phones` values (when present and not `None`) with `ValueError`. |
| `KEY-L04` | Low | `journal_store.py:6010-6018` | Probe 9a: overwriting a database file in place via `sqlite3.Connection.backup()` (preserving `st_ino`, `st_ctime_ns`, and `(count=1, max_seq=1, tail_id='e-1')`) returned stale cached `Original` metadata instead of `ReplacedInPlace`. File replacement via `os.replace()` invalidated correctly. | Include `PRAGMA data_version` or `(st_mtime_ns, st_size)` in the cache key if live in-place restores are supported, or document that DB restores require replacement or server restart. |
| `KEY-L05` | Low | `docs/keystone/PERFORMANCE_CORRECTNESS.md`, `docs/keystone/DEPENDENCY_SECURITY_REPORT.md:28`, `scripts/mac_launch_rc4.sh:43`, `puma_canvas/engine/scheduler.py:977` | Several line references in `PERFORMANCE_CORRECTNESS.md` drifted by 1 to 40 lines after Wave 2 edits (`action_catalog.py:133/134/135/257` -> `135/136/137/297`; `blueprints.py:761` -> `765`; `journal_store.py:3246/5954/5957` -> `3263/5971/5975`; `workbench.py:1043` -> `1050`; `farm_service.py:54/2720` -> `55/2721`; `timezones.py:27` -> `28`). `DEPENDENCY_SECURITY_REPORT.md:28` omits the `-r requirements-canvas.txt` indirection inside `requirements-canvas-native.in` (all three pins are real and verified in `pyproject.toml`). `scripts/mac_launch_rc4.sh:43` help text still says `default: ../canvas-rc4-data` (accurate on direct RC4 invocation, slightly confusing when wrapped by `Start-Canvas-Mac.command`). `scheduler.py:977` omits `app_name=app_disp_name` at Site A (harmless). | Refresh shifted line citations when updating docs post-review, note `-r requirements-canvas.txt` in `DEPENDENCY_SECURITY_REPORT.md:28`, and optionally pass `app_name` at Site A for parity with Site B. |
| `KEY-L06` | Low | `puma_canvas/engine/scheduler.py:1968-2160` | Probes 6e and 6f: `manual_substitute(observed)` and `skip_with_dependents` replace `node_results[nid]` without preserving `hard_blocked_reason`. Under `manual_substitute(observed)`, downstream `always` edge `sib` runs and passes (`run_state='completed_with_review'`, `halted=''`), matching operator-attestation design, though the original hard-block reason is no longer carried on `node_results[nid]`. | Preserve `prior_hard_blocked_reason` on the rewritten `node_results[nid]` dictionary for post-run audit clarity. |

## 6. Documentation, style, privacy, and scenario audit

Audited all 6 KEYSTONE documents, 4 scenario JSONs, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `README.md`, `docs/README.md`, `docs/IOS_MACOS_SETUP.md`, `docs/ios-setup.md`, `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md`, and `docs/parity/PRACTITIONER_PARITY_SUMMARY.md`:

- **KEYSTONE docs (all 6), `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `docs/IOS_MACOS_SETUP.md`, `docs/ios-setup.md`:** `0` `U+2014`, `0` `U+2013`, `0` Latin abbreviations, `0` prose exclamation marks, `0` personal home paths, `0` real UDIDs, `0` real LAN IP addresses, `0` credentials, and `0` broken relative Markdown links. (`THIRD_PARTY_NOTICES.md` uses `licensed` as a verb/adjective, which is standard British English alongside noun `licence`.)
- **Pre-existing non-KEYSTONE residuals (outside Wave 2/3 prose rewrites):** `README.md` retains `9` `U+2013` en dashes and `center` once; `docs/README.md`, `docs/parity/PHYSICAL_ACCEPTANCE_CARD.md`, and `docs/parity/PRACTITIONER_PARITY_SUMMARY.md` each retain `1` `U+2013` en dash.
- **Acceptance scenario JSONs (all 4):** Valid JSON, `0` privacy matches, `0` em/en dashes; `tier1` (`6` nodes, `5` edges), `tier2` (`6` nodes, `5` edges), `tier3` (`5` nodes, `3` edges), `tier4` (`8` nodes, `6` edges). Every node with `on_failure != "stop"` explicitly sets `"overrides": ["on_failure"]`.
- **Module and lockfile counts independently verified:** `116` `.py` modules under `puma_canvas/` and `34` root `.py` modules; `33` packages in `requirements-canvas-native-win-amd64-py312.lock` and `31` in `requirements-canvas-native-darwin-arm64-py312.lock`; `pyproject.toml` declares `pumapy==7.1.0`, `lxml==6.2.1`, `openpyxl==3.1.5`, and `XlsxWriter==3.3.5`.
- **Expected Wave 3/4 placeholders:** `docs/keystone/FINAL_RELEASE_ASSURANCE.md` intentionally retains `[TO BE UPDATED IN WAVE 3/4]` placeholders for final commit SHA, tree hash, Wave 3 regression counts, `FINAL_INDEPENDENT_REVIEW.md` verdict, post-`deepcopy` warm latency, and final double-build archive SHA-256 (to be populated by the coordinator after this review). `docs/keystone/DEPENDENCY_SECURITY_REPORT.md:86` also retains its post-Wave-2 archive SHA-256 placeholder.
- **Disclosed baseline archive note confirmed:** `docs/bastion/BASTION_RELEASE_EVIDENCE.md:5` does indeed contain the internal orchestration directory reference disclosed in `DEPENDENCY_SECURITY_REPORT.md` (zero personal home paths, credentials, UDIDs, or LAN IPs).

## 7. Next actions before General Availability

1. Fix `KEY-M01` in `puma_canvas/engine/scheduler.py:2470-2473` and add a targeted regression test covering an unattempted automated `pending` row during `resume_mixed_plan()`.
2. Update `KEY-L01` stale statuses in `docs/keystone/RESIDUAL_RISK_REGISTER.md` and populate the Wave 3/4 placeholders in `docs/keystone/FINAL_RELEASE_ASSURANCE.md` and `docs/keystone/DEPENDENCY_SECURITY_REPORT.md:86`.
3. Optionally resolve `KEY-L02` to `KEY-L06` or retain them transparently as accepted Low items in `RESIDUAL_RISK_REGISTER.md`.
4. Complete **Gate J (`HW-01`)** on dedicated laboratory Android, Apple Silicon Mac, and USB-connected iPhone hardware using `docs/keystone/PHYSICAL_ACCEPTANCE_PACK.md` before promoting any release beyond `preliminary_v1_candidate`.

## 8. Post-remediation closure addendum (`e0a6833`)

An independent post-remediation closure check was executed against commit `e0a683362c2b49c58a4f357e33154a9596a67748` (tree `75a920bce44b5e4c1e9e5f4249c7ae4e03ad756b`). Only the diff between `aef0936` and `e0a6833` (`docs/README.md`, `docs/keystone/FINAL_INDEPENDENT_REVIEW.md`, `docs/keystone/RESIDUAL_RISK_REGISTER.md`, `puma_canvas/engine/scheduler.py`, and `tests/test_keystone_policy_matrix.py`), `SUMMARY.txt` in the final regression log directory, and targeted executable closure probes were examined.

### 8.1 Verified final regression summary (`e0a6833`)

- `STATIC_PY_COMPILE`: `exit=0`, `checked=259`, `errors=0`
- `STATIC_NODE_CHECK`: `exit=0`, `checked=67`, `errors=0`
- `STATIC_SHELL_LF_BASHN`: `exit=0`, `checked=11`, `errors=0`
- `DETACHED_FULL_SUITE`: `exit=0`, `Ran 919 tests in 288.410s`, `OK (skipped=29)` (up from `918` with the new `KEY-M01` regression test; `docs/convergence/convergence_adversarial_report.json` restored after discovery)
- `WAVE1_SEPARATE`: `exit=0`, `Ran 7 tests in 0.831s`, `OK`
- `WAVE10_SEPARATE`: `exit=0`, `Ran 5 tests in 0.430s`, `OK`
- `STAGED_PARITY_AUDIT`: `exit=0`, `unresolved_entries: 0`, `allow_unresolved: false`
- `STAGED_UNIT_SUITES`: `exit=0`, `Ran 219 tests in 100.827s`, `OK (skipped=2)` (up from `218`)
- Browser E2E (7 suites): `7/7` `exit=0`
- `ARCHIVE_REVIEW_ONLY`: `exit=0`, `total_files: 439`, `working_tree_clean: true`
- `TOTAL_FAILING_STEPS: 0`, `WORKTREE_STATUS_AFTER: CLEAN`

### 8.2 Independent `KEY-M01` closure probes

Executed five isolated `resume_mixed_plan()` probes against `e0a683362c2b49c58a4f357e33154a9596a67748` (disposable temporary directory removed afterward):

| Case | Scenario setup | Observed result | Verdict |
| --- | --- | --- | --- |
| `forgotten_auto_pending` | `a1='passed'`, `mc1='pending'` (`token_consumed=1`, `resuming_remaining`), `a2='passed'`, unattempted automated `a3_forgotten='pending'` omitted from `allowed_remaining` | `state='failed'`, `verification_status='failed'` | **PASS** (not excluded) |
| `consumed_mc_only` | `a1='passed'`, `mc1='pending'` (`action_id='manual_checkpoint'`, `token_consumed=1`, `resuming_remaining`), `a2='passed'` | `state='completed'`, `verification_status='checks_passed'` | **PASS** (excluded) |
| `unconsumed_mc` | Same as above with `token_consumed=0`, `state='post_manual_verified'` | `state='failed'`, `verification_status='failed'` | **PASS** (not excluded) |
| `consumed_non_mc_action` | Same as `consumed_mc_only` with `mc1` `action_id='search_place'` | `state='failed'`, `verification_status='failed'` | **PASS** (not excluded) |
| `consumed_mc_wrong_state` | Same as `consumed_mc_only` with boundary `state='post_manual_verified'` | `state='failed'`, `verification_status='failed'` | **PASS** (not excluded) |

### 8.3 `KEY-L01` closure check

Verified `docs/keystone/RESIDUAL_RISK_REGISTER.md` on `e0a6833`:

- `BAS-L03` is now `CLOSED` (`1872f98`).
- `BAS-L07(b)` is now `CLOSED` (`1872f98`). Minor precision note: `git diff 6459b10..e0a6833 -- export.py` removed `56` `U+2014` characters (`0` added; `0` remaining in `_render_journal_gtd_dossier_html()`), whereas the register text says `54` because two lines held two em dashes each.
- `CE1` to `CE19` is now `CLOSED` (`3d6f25a`, `aef0936`) with a direct link to `EXECUTION_POLICY_MATRIX.md` Section 6 (placeholder removed).
- `KEY-M01` is recorded as `CLOSED`.

### 8.4 Updated closure summary and final verdict

| Severity | Open count on `e0a6833` | Items |
| --- | ---: | --- |
| Critical | 0 | None |
| High | 0 | None |
| Medium | 0 | `KEY-M01` **CLOSED** (`e0a6833`) |
| Low | 5 deferred | `KEY-L02` to `KEY-L06` (non-blocking; `KEY-L01` **CLOSED** in `e0a6833`) |
| Hardware blocker (external) | 1 open | `HW-01` (Gate J physical acceptance remains **`BLOCKED-HARDWARE` / `PENDING`**) |

**Final verdict on `e0a683362c2b49c58a4f357e33154a9596a67748`: `APPROVED-WITH-MINOR-FINDINGS`**

Both `KEY-M01` and `KEY-L01` are verified closed. Five non-blocking Low items (`KEY-L02` to `KEY-L06`) remain deferred transparently. General Availability remains strictly blocked on Gate J (`HW-01`) physical hardware acceptance across dedicated laboratory Android, Apple Silicon Mac, and iPhone devices.

## 9. RC7 final defect closure independent assurance (`f4eeb7d`)

A fresh, zero-authoring independent assurance review was executed against the final defect closure commit chain starting from `8cf39678de6614fd62c3fe067c679c933e60fde4` and ending at `f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731` (Git tree `1f648dafcef16ffabda9217a20977e899d6091ff`). No file was authored or modified during this review apart from appending this section (`Section 9`) to `docs/keystone/FINAL_INDEPENDENT_REVIEW.md`. No commit, push, lockfile edit, pinned `puma/` edit, or live handset action occurred, and every temporary directory created during probing was removed cleanly.

### 9.1 Git hygiene and final regression evidence (`f4eeb7d`)

- **Commit chain verified:** `236300a` (policy closure), `144dd94` (cache invalidation, dead-cache removal, and `F-06`), `3e4bf54` (supply-chain SBOM and `SC-01` to `SC-04`), `f4eeb7d` (docs, `KEY-L05`, `F-07`, en-dash cleanup, and dead stdlib imports).
- **Exact identities:** `HEAD` matches `f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731`; `HEAD^{tree}` matches `1f648dafcef16ffabda9217a20977e899d6091ff`.
- **Scope check (`8cf3967..f4eeb7d`):** `41` files changed (`1,640` insertions, `281` deletions); zero edits under `puma/` (not tracked in `HEAD`, staged externally only); zero lockfile modifications; worktree clean prior to appending this section.
- **Dead-cache reference check:** `git grep -n "_KNOWN_APPS_CACHE"` returned zero live code references (only `tests/test_keystone_cache_equivalence.py:113` asserting `not hasattr(journal_store, "_KNOWN_APPS_CACHE")`, plus documentation entries).
- **Final regression logs verified (`SUMMARY.txt`, `ALL_SKIPS.txt`, and log tails):** `STATIC_PY_COMPILE` (`259`, `0` errors), `STATIC_NODE_CHECK` (`67`, `0` errors), `STATIC_SHELL_LF_BASHN` (`11`, `0` errors), `DETACHED_FULL_SUITE` (`927` tests, `29` skips, `0` failures; `docs/convergence/convergence_adversarial_report.json` restored after discovery), `WAVE1_SEPARATE` (`7/7` OK), `WAVE10_SEPARATE` (`5/5` OK), `STAGED_PARITY_AUDIT` (`0` unresolved, `allow_unresolved: false`), `STAGED_UNIT_SUITES` (`227` tests, `2` skips, `0` failures), Browser E2E (`7/7` suites exit `0`), and `ARCHIVE_REVIEW_ONLY` (`439` total files, `working_tree_clean: true`, `TOTAL_FAILING_STEPS: 0`).

### 9.2 Per-finding independent verification matrix

| Item | Verified status | Independent evidence summary |
| --- | --- | --- |
| `KEY-L02` | `CLOSED` | `post_activity_error` (`ForensicError`) under `strict`, `assisted` (`stop_run`), and `best_effort` all returned node `a='inconclusive'`, `overall='completed_with_review'`, `verif='needs_review'`. Deterministic `AssertionError` (`activity_failed` at `activity_observed_completed` with zero uncertainty, transport, or forensic flags) stayed `failed` / `failed` / `failed` under `strict`. |
| Site A `app_name` | `CLOSED` | `assisted` intervention headline returned `'The outcome of a in Apple Maps could not be confirmed.'` with zero raw `'ios_apple_maps'` string in headline or explanation. |
| `KEY-L03` | `CLOSED` | `normalize_scenario()` rejected malformed `defaults["execution_policy"]` (`""`, `"   "`, `"\t\n"`, `123`, `True`, `False`, `"bogus"`, `[]`, `{}`) and non-boolean `halt_all_phones` (`"true"`, `"false"`, `1`, `0`, `[]`, `{}`), while preserving identical legacy fingerprint (`720bba9768884dc1`) for omitted, `None`, and `False`. `parse_execution_policy_request()` and `resolve_execution_policy()` rejected malformed defaults even when explicit `"strict"` was supplied, and rejected non-boolean `interactive_recovery`. |
| `KEY-L04` | `CLOSED` | In-place `sqlite3.Connection.backup()` preserving inode, ctime, mtime, size, row count, sequence, ID, and string length invalidated cleanly on both the same connection and a fresh connection. External middle-row commits with frozen `os.utime()` invalidated cleanly in both `WAL` and `DELETE` modes. `os.replace()` invalidated cleanly. At `N=500` WAL rows, warm median latency was `0.173 ms` versus `0.364 ms` uncached (`2.10x` faster). |
| `_KNOWN_APPS_CACHE` | `CLOSED` | Removed from `journal_store.py` (`hasattr` is `False`) and replaced by locked `clear_dataset_meta_cache()`. |
| `F-06` | `CLOSED` | `tests/test_wave1_exports_markers_ux22.py` and `tests/test_wave10_timeline_and_exports.py` contain zero module-level `PUMA_WORKBENCH_DATA` mutation; both isolate data dirs and caches inside `setUpClass` / `tearDownClass`. |
| `KEY-L06` | `CLOSED` | End-to-end probes confirmed `prior_hard_blocked_reason` persists across `manual_substitute(observed)` (downstream `b` ran and passed), `skip_with_dependents` (recorded on both `search_place` and `get_directions` Journal entries), `stop_run`, `fitness_json` (`attempt_history` and `node_repetition_outcomes`), `scenario_run_interventions.technical_details_json`, and `journal_entries.parameters_json`. Zero `UPDATE journal_entries` statements exist in `intervention.py`. `execution_ledger.verify_ledger()` returned `valid: True`, `errors: []` in every case. Real exports all verified `True` (`scenario CSV`, `scenario interventions.csv`, `journal CSV`, `journal interventions.csv`, `journal JSONL`, `journal JSON-LD` `puma:priorHardBlockedReason`, `journal HTML dossier`, `journal XLSX` `[Journal Activities]` and `[Interventions]` column `13/16`, `scenario XLSX` `[Activities & attempts]` and `[Interventions]` column `16/19`). |
| `SC-01` | `CLOSED` | Live `uvx pip-audit 2.10.1`, OSV API, and PyPI JSON API methodology documented in `docs/keystone/DEPENDENCY_SECURITY_REPORT.md` without polluting lockfiles. |
| `SC-02` | `CLOSED` | Development environment verified at `pip 26.3.1`, `pip check` exit `0` (`No broken requirements found.`), and `33/33` locked Windows packages match exact installed versions. |
| `SC-03` | `OPEN (UPSTREAM-CONSTRAINED)` | Accepted upstream constraint: `pumapy==7.1.0` pins cannot be broken independently without violating `pip check`. Documented reachability and mitigations remain transparent. |
| `SC-04` | `CLOSED` | `generate_sbom()` returned `33` Windows components and `31` Darwin ARM64 components with `0` `unknown` licences, `0` invalid SPDX entries, `setuptools` property `canvas:vendored_copyleft_notice` set to `'autocommand==2.2.2 (LGPL-3.0-only; EUPL-1.2 Appendix-compatible)'`, and `('unknown', 'unverified')` for `'mystery-pkg'`. `_format_licence_register()` rendered `MIT OR Apache-2.0` and `Apache-2.0 OR BSD-2-Clause` cleanly with zero `| \`unknown\` |` rows. `pyproject.toml` `requires-python = ">=3.12,<3.13"` matches `runtime_manager.py:47-48`. `DEPENDENCY_SECURITY_REPORT.md` includes the `-r requirements-canvas.txt` indirection note and zero wave placeholders. |
| `KEY-L05` and `F-07` | `CLOSED` (one 1-line citation note below) | `scripts/mac_launch_rc4.sh` is LF-only (`0` CR bytes), passes `bash -n`, and carries the clarified `--data-dir` help text. `docs/bastion/BASTION_RELEASE_EVIDENCE.md:5` uses generic `Local BEDE` wording with zero local drive path. `21/22` line citations in `docs/keystone/PERFORMANCE_CORRECTNESS.md` match exactly (see `REV-N01`). Zero `U+2014` or `U+2013` characters remain across `README.md`, `docs/README.md`, `PHYSICAL_ACCEPTANCE_CARD.md`, `PRACTITIONER_PARITY_SUMMARY.md`, `SECURITY.md`, `THIRD_PARTY_NOTICES.md`, `docs/bastion/BASTION_RELEASE_EVIDENCE.md`, `docs/macos-acceptance-kit.md`, and all `7` `docs/keystone/*.md` files. |

### 9.3 Adjacent-code adversarial probes and minor observations

| Probe | Target | Outcome |
| --- | --- | --- |
| Adjacent uncertain states (`KEY-L02`) | `outcome_status="transport_failure"`, `termination_reason="host_timeout"`, and `ForensicError` (`forensic_interpretation`) across `strict`, `assisted` (`stop_run`), and `best_effort` | **PASS (`9/9`)**: all nine runs produced `a='inconclusive'`, `overall='completed_with_review'`, `verif='needs_review'`. |
| Adjacent `KEY-L06` recovery paths | `retry_step` and `assisted_execute` (`preview_confirmed=True`, `input_overrides`) triggered from non-uncertain hard-blocked `ValueError` (`validation_or_missing_input`) | **PASS (`2/2`)**: both completed downstream (`calls=['a', 'b']`, `overall='completed'`, `verif='checks_passed'`), preserved `'validation_or_missing_input'` in `fitness.attempt_history`, `fitness.node_repetition_outcomes`, `technical_details_json`, and `journal_entries.parameters_json`, with `verify_ledger()['valid'] == True`. |
| Adjacent `_record_journal_intervention_event()` parity | Side-by-side append via `journal_store.record_intervention_event()` and `intervention._record_journal_intervention_event()` | **PASS**: both produced non-empty `ledger_hash` entries via `journal_store._insert_entry_row()` and passed `verify_ledger()` (`valid=True`, `entry_count=2`). Note: the fallback wrapper duplicates `record_intervention_event()` (using `secrets.token_hex(6)` rather than `uuid.uuid4().hex[:12]` for `jrel-` IDs and lowercased `outcome` in `intended_text`) behind an `inspect.signature` guard. |
| Adjacent HTTP validation (`KEY-L03`) | Live loopback `server.py` with `X-PUMA-Token` across `/api/scenarios/normal-approval`, `/api/scenarios/test/start`, `/api/scenarios/execute` (`27` requests) plus `resolve-node`, `variables`, and `validate` | **PASS (note `REV-N02`)**: `21/27` launch-route checks returned HTTP `400`; `6/27` unconfirmed non-boolean `scenario.halt_all_phones` requests failed closed with HTTP `403` before `normalize_scenario()` ran (zero HTTP `500`). `/api/scenarios/resolve-node` and `/api/scenarios/variables` returned HTTP `400` on both bad `defaults.execution_policy` and bad `halt_all_phones`; `/api/scenarios/validate` returned HTTP `200` with `valid: false`. |
| Adjacent `KEY-L04` raw-page tamper | Out-of-band raw-byte edit to a middle page bypassing SQLite entirely, with `os.utime()` freezing `mtime_ns` and unchanged size, SQLite header change counter, WAL, and `PRAGMA data_version` | **Confirmed theoretical boundary:** returned stale `['AppAlpha']`. Expected, because full-file hashing on every cache hit would negate caching and any genuine SQLite write bumps file change counters, WAL frames, or `PRAGMA data_version`. |

**New minor informational observations (non-blocking):**

- **`REV-N01` (Low / doc precision):** `docs/keystone/PERFORMANCE_CORRECTNESS.md` cites `journal_store.py:5971` for `_DATASET_META_CACHE`; line `5971` is `_DATASET_META_LOCK = threading.Lock()`, while `_DATASET_META_CACHE` is at line `5972` (off by `1`).
- **`REV-N02` (Informational):** On unconfirmed launch-route requests (`/api/scenarios/normal-approval`, `/api/scenarios/test/start`, `/api/scenarios/execute`), non-boolean `scenario.halt_all_phones` returns HTTP `403` (confirmation gate precedes `normalize_scenario()`), failing closed without HTTP `500`.
- **`REV-N03` (Informational):** Calling `intervention.resolve_execution_policy(execution_policy="strict", interactive_recovery="false")` directly in Python returns `'strict'` without raising `ValueError`, because `execution_policy is not None` returns before checking `isinstance(interactive_recovery, bool)`. HTTP routes are unaffected because `parse_execution_policy_request()` validates `interactive_recovery` strictly first.
- **`REV-N04` (Doc housekeeping, expected pre-publication):** `docs/keystone/RESIDUAL_RISK_REGISTER.md` and `docs/keystone/PERFORMANCE_CORRECTNESS.md` retain `(pending final regression and Agent 5 verification)` text on closed rows for coordinator refresh after this review.

### 9.4 Deferred-item challenge table

| Item | Current status | Challenge assessment | Genuine deferral? |
| --- | --- | --- | --- |
| `BAS-L01` | `DEFERRED` | Default single-format `export-package.zip` contract omits `gtd-dossier.html`, `gtd-provenance.jsonld`, and `interventions.csv`; Journal ZIPs already include them and multi-format scenario bundles emit them on selection. | Yes (pinned archive contract under feature freeze) |
| `BAS-L02` | `CLOSED` (doc clarification) | `mode="step"` persists `execution_policy` metadata only because `step_execution.py` is manual operator stepping by design. | Yes (architectural boundary; interactive stepping would be a new feature) |
| `F-05` | `DEFERRED` | Confirmed `tests/test_macos_acceptance_kit.py` pins `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4` and `PUMA-Canvas-Mac-Evidence-0.9.0-rc.4.*` at lines `205`, `221`, `241`, `267`, `455`, and `456`. | Yes (pinned external RC4 kit provenance contract) |
| `SC-03` | `OPEN (UPSTREAM-CONSTRAINED)` | Five transitive packages are constrained by upstream `pumapy==7.1.0`; upgrading independently breaks `pip check`. | Yes (external upstream constraint) |
| `HW-01` | `OPEN (BLOCKED-HARDWARE)` | Gate J Tiers 1 to 4 require dedicated laboratory Android, Apple Silicon Mac, and USB-connected iPhone hardware. | Yes (external hardware blocker) |
| Raw-middle-page byte tamper (`KEY-L04`) | Accepted boundary | Requires bypassing SQLite APIs directly while freezing `mtime_ns`, size, header change counter, WAL, and `PRAGMA data_version`. | Yes (theoretical non-SQLite threat; full-file hashing defeats caching) |
| Legacy `models.py` `bool(...)` coercions | Out of scope | Non-safety booleans (`capture_screenshot`, `record_gtl`, `require_app_version`, `writes_authorized`, `locked`, `muted`) retain `bool(...)` defaults; `writes_authorized` defaults to `False` and physical writes remain gated independently by `normal_admission`. | Yes (backwards-compatibility contract under feature freeze) |

### 9.5 Final verdict and open counts (`f4eeb7d`)

| Category | Open count on `f4eeb7d` | Items |
| --- | ---: | --- |
| Internally correctable defects (Critical / High / Medium) | `0` | None (`KEY-M01` closed at `e0a6833`) |
| Internally correctable defects (Low, prior backlog) | `0` | `KEY-L01` to `KEY-L06`, `_KNOWN_APPS_CACHE`, `F-06`, `F-07`, `SC-01`, `SC-02`, and `SC-04` all verified `CLOSED` |
| Minor informational / doc precision notes (new) | `4` | `REV-N01` (`PERFORMANCE_CORRECTNESS.md` 1-line drift), `REV-N02` (`403` before `400` on unconfirmed bad `halt_all_phones`), `REV-N03` (direct `resolve_execution_policy` argument order), `REV-N04` (coordinator status-text refresh) |
| Pinned contract / feature-freeze deferrals | `2` | `BAS-L01`, `F-05` (plus documented architectural boundary `BAS-L02`) |
| External upstream constraint | `1` | `SC-03` (`pumapy==7.1.0`-pinned transitive advisories) |
| External hardware blocker | `1` | `HW-01` (Gate J physical acceptance remains **`BLOCKED-HARDWARE` / `PENDING`**) |

**Verdict on `f4eeb7df4ac348e73b8e7afb458f9fa3bcdf0731`: `APPROVED-WITH-MINOR-FINDINGS`**

All prior internally correctable RC7 findings (`KEY-L02` to `KEY-L06`, `_KNOWN_APPS_CACHE`, `F-06`, `F-07`, `SC-01`, `SC-02`, and `SC-04`) are independently verified closed with zero regression across execution policies, evidence integrity, ledger hash chaining, caches, exports, or supply-chain metadata. Only four non-blocking minor precision notes (`REV-N01` to `REV-N04`), two pinned contracts (`BAS-L01`, `F-05`), upstream constraint `SC-03`, and mandatory external hardware blocker `HW-01` remain. Do not promote `0.9.0-rc.7` to General Availability until Gate J (`HW-01`) passes on dedicated laboratory hardware.
