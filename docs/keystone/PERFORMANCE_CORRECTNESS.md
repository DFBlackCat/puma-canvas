# Performance and cache correctness (`0.9.0-rc.7`)

Status: Operation KEYSTONE cache inventory, baseline `6459b10` benchmark audit, and hazard matrix for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`). Measurements below come from baseline `6459b102c3a7429730de066a780eaf419142e7f0` prior to Wave 2 `deepcopy` and cache hardening edits.

Related documents: [BASTION release evidence](../bastion/BASTION_RELEASE_EVIDENCE.md), [Residual risk register](RESIDUAL_RISK_REGISTER.md), and [Final release assurance](FINAL_RELEASE_ASSURANCE.md).

## 1. Complete cache and memoisation inventory (19 entries)

| # | Location | Cache / query structure | Key / eviction | Primary risk and Wave 2 disposition |
| --- | --- | --- | --- | --- |
| 1 | `action_catalog.py:135` | `_DEF_CACHE` | `OrderedDict`, cap `16`, `catalog_cache_key(research)` | **Remediated in Wave 2**: `_CACHE_LOCK` around write, FIFO cap `16`, `copy.deepcopy` on store/return, `(st_mtime_ns, st_size)` + non-native manifest signatures |
| 2 | `action_catalog.py:136` | `_REG_CACHE` | `OrderedDict`, cap `16`, `catalog_cache_key(research)` | **Remediated in Wave 2**: FIFO cap `16`, `copy.deepcopy` on store/return |
| 3 | `action_catalog.py:137` | `_STATE_CACHE` | `OrderedDict`, cap `16`, `catalog_cache_key(research)` | **Remediated in Wave 2**: FIFO cap `16`, `copy.deepcopy` on store/return |
| 4 | `action_catalog.py:297` | `catalog_cache_key()` | Research path, capabilities mtime, `puma` HEAD | Skips missing-`.git` subprocess spawn cleanly; caches `{}` on empty research roots |
| 5 | `action_catalog.py:682, 697, 951, 1043` | Per-call `files_cache` | `(repo, commit, item_path)` | Request-local AST cache; garbage-collected after call completes |
| 6 | `blueprints.py:765` | `_BUILTIN_SEEDED_CACHE` | `_BUILTIN_SEEDED_LOCK`, `normcase(abspath)`, cap `256` | **Remediated in Wave 2**: locked, normalised key, verifies `blueprint_books` and `blueprints` in `sqlite_master` on hit, FIFO cap `256` |
| 7 | `journal_store.py:38` | `_SCHEMA_READY` | `(normcase_path, st_ino, st_ctime_ns)`, cap `256` | Validates required tables, `column_order_json`, `root_entry_id` + all v13/v14 columns (including `execution_host_id`; note `execution_policy` is stored inside JSON `intervention_meta` / `parameters_json`, not as a SQL column), and all 4 append-only triggers on every cache hit |
| 8 | `journal_store.py` (removed) | `_KNOWN_APPS_CACHE` | Replaced by `clear_dataset_meta_cache()` (`journal_store.py:5979`) | **Removed in RC7 final closure sprint**: unused legacy dictionary deleted and replaced by explicit locked `clear_dataset_meta_cache()` helper |
| 9 | `journal_store.py:5972` | `_DATASET_META_CACHE` | `_DATASET_META_LOCK` (`5971`), FIFO cap `12`, `_schema_cache_key(db)` + file/header/WAL/`PRAGMA data_version`/endpoint fingerprint | **Remediated in Wave 2 and RC7 final closure (`KEY-L04`, `144dd94`)**: locked, bypasses cache when `sup_ids is not None` or `_schema_cache_key(db) is None`, invalidates on `os.replace()`, in-place `backup()`, and external SQLite commits (`0.192 ms` warm at `N=500` WAL, `0.373 ms` / `8.25x` at `N=5000` WAL; Agent 5 confirmed `0.173 ms` vs `0.364 ms` / `2.10x` at `N=500` WAL), returns fresh shallow copies |
| 10 | `journal_store.py:3263` | `get_expected_outcomes_batch()` | Batched SQL `IN (...)` chunks of 500 | Replaces per-row N+1 lookup; real `220.6x` algorithmic speedup |
| 11 | `puma_canvas/engine/intervention.py:137` | `_SCHEMA_READY_KEYS` | `(normcase_path, st_ino, st_ctime_ns)`, cap `256` | **Remediated in Wave 2**: capped at `256`, hit verifies `sqlite_master`, all 3 `scenario_node_runs` columns (`intervention_id`, `skip_reason`, `skipped_by_node_id`), and both triggers (`trg_scenario_run_interventions_no_delete`, `trg_scenario_run_interventions_monotonic`) |
| 12 | `location_provider.py:30` | `_GEO_CACHE` | `(kind, query)` with `600.0 s` TTL, cap `256` | **Remediated in Wave 2**: FIFO cap `256`, `copy.deepcopy` on store/hit; offline mode avoids outbound calls |
| 13 | `location_provider.py:31` | `_TILE_CACHE` | `(z, x, y, ...)` with `600.0 s` TTL, cap `256` | Bounded eviction on size cap |
| 14 | `server.py:100` | `_STATIC_CACHE` | `Path` -> bytes, media type, `hash10` | In-process static asset cache; keyed by resolved path and mtime |
| 15 | `workbench.py:688` | `_DISCOVER_CACHE` | Data key, `2.5 s` TTL, cap `64` | **Remediated in Wave 2**: expired-entry pruning and FIFO cap `64` (`_LAST_DISCOVERY_STATUS` also capped at `64`) |
| 16 | `workbench.py:1049` | `_ICON_REGISTRY_CACHE` | Singleton `dict[str, str] | None` | **Remediated in Wave 2**: `_ICON_REGISTRY_LOCK` and `dict(...)` copy on return |
| 17 | `puma_canvas/farm_service.py:54` | `_CAPABILITIES_REGISTER_CACHE` | Atomic tuple `(path_str, mtime_ns, size, index)` | **Remediated in Wave 2**: `_CAPABILITIES_REGISTER_LOCK`, single-tuple swap, resolves via `action_catalog.resolve_capability_register(wb.RESEARCH)` with repo fallback, `copy.deepcopy` on return |
| 18 | `puma_canvas/farm_service.py:2720` | `_REFRESH_CACHE` | `(key, bool)`, `2.5 s` TTL, cap `64` | **Remediated in Wave 2**: expired-entry pruning and FIFO cap `64` |
| 19 | `puma_canvas/timezones.py:28` | `_load_tz_data` | `@lru_cache(maxsize=1)` | Bundled read-only 419-zone IANA snapshot (`iana_tz_data.json`) |

Per-export and per-request transient caches (`export.py` `badge_cache`, `badge_fmt_cache`, `scrubbed_entries_cache`; `session_recorder.py` `run_cache`, `badge_cache`; `scenario_engine.py` `profile_cache`) live only for the duration of a single export or validation call.

## 2. Baseline `6459b10` cold and warm benchmark attribution

Speedup claims from earlier Operation BASTION summaries are broken down honestly here so practitioners and reviewers distinguish genuine algorithmic wins from skipped I/O on unconfigured hosts:

| Workload | Baseline `6459b10` speedup | Honest root-cause attribution |
| --- | --- | --- |
| `action_catalog.definitions()` (missing `.git`, offline) | `44.9x` to `62.5x` | Primarily **skipped missing-`.git` subprocess spawn** (returning cached `{}` instead of repeatedly invoking `git`) |
| `action_catalog.definitions()` (staged `puma/`, warm cache) | `1,662.9x` | Real warm dictionary hit bypassing AST/Git parsing (baseline returned shared mutable dicts prior to Wave 2 `deepcopy`) |
| `validate_scenario()` (8-step, closed-port Windows) | `47.5x` | Primarily **skipped Windows TCP timeout** on closed `127.0.0.1:4723` Appium socket when `require_live_devices=False` |
| `validate_scenario()` (8-step, mocked ready Appium) | `0.79x` | Slight regression / noise when Appium health responds instantly without TCP timeout |
| `get_expected_outcomes_batch()` (500-entry export) | `220.6x` | **Genuine algorithmic win** eliminating N+1 per-row SQLite lookups via 500-ID chunked queries |
| `ensure_schema()` (in-connection warm hit) | `1.5x` to `6.3x` | **Real DDL elimination** avoiding repeated `CREATE TABLE IF NOT EXISTS` / `PRAGMA` sweeps (still validates table existence) |

## 3. Hazard audit matrix and Wave 2 fixes

| Hazard | Affected cache | Impact | Wave 2 status |
| --- | --- | --- | --- |
| Shared mutable nested return values | `action_catalog._DEF_CACHE` / `_REG_CACHE` / `_STATE_CACHE` | Caller mutating returned dict or field list could silently corrupt subsequent validations across the process | Remediated in Wave 2 via defensive copying (pending Wave 3 regression and Wave 4 independent review) |
| Stale schema cache after in-place table drop on NTFS | `intervention._SCHEMA_READY_KEYS` | NTFS keeps `st_ino` and `st_ctime_ns` unchanged after `DROP TABLE` | Closed in `6459b10` (`BAS-M01`): hit now verifies `sqlite_master` and `PRAGMA table_info(scenario_node_runs)` |
| Unbounded cache growth and caller `sup_ids` mismatch | `journal_store._DATASET_META_CACHE` | Memory growth over long write streams; potential stale `sup_ids` reuse if caller supplies custom set; stale reads on in-place `sqlite3.Connection.backup()` (`KEY-L04`) | Remediated in Wave 2 and RC7 final closure (`KEY-L04` in-place restore / external-write invalidation and `clear_dataset_meta_cache()`, pending final regression and Agent 5 verification) |
| Unused dead cache dictionary | `journal_store._KNOWN_APPS_CACHE` | Dead code confusion during maintenance | Closed in RC7 final closure sprint: removed unused `_KNOWN_APPS_CACHE` and replaced with `clear_dataset_meta_cache()` (pending final regression and Agent 5 verification) |
| Process-local discovery TTL mismatch | `workbench._DISCOVER_CACHE`, `farm_service._REFRESH_CACHE` | Rapid consecutive polls within `2.5 s` return cached snapshot | Acceptable by design for UI deduplication; live execution re-checks device identity outside cache |
| Multi-process orphan expiry race | `intervention._WAITERS` | In-process dictionary cannot see waiters owned by another server process | Closed in `6459b10` (`BAS-M02`): startup orphan recovery guarded by `claim_scenario_owner()` |

## 4. Post-Wave 2 measurement results

- **Post-`deepcopy` warm `action_catalog.definitions()` latency (staged catalogue, 24 apps, 50 warm calls):** cold `1,283.37 ms`; warm median **`13.002 ms`** (`p95 = 17.061 ms`, `min = 12.191 ms`, `max = 21.110 ms`; ~`98.7x` faster than cold parse while isolating callers against shared-object mutation, well below the `25 ms` acceptance budget).
- **Post-Wave 2 `journal_store._DATASET_META_CACHE` isolation and bounds verification:** verified in `tests/test_keystone_cache_equivalence.py` (`15/15` passing; covers `sup_ids` bypass, DB replacement with identical `(count, max_seq, tail_id)`, mutation isolation, concurrent threads, FIFO cap `12`, trigger/column rebuilds on `ensure_schema()`, and `validator` `require_live_devices=False` versus mocked-live equivalence).
