# Pairwise Coverage Prototype — Feasibility Report (Pod C5-12)

**Cycle:** Cycle 5 (`0.8.0-beta.4`)  
**Worktree:** `C:\Dev\Canvas-v080-b4-Cycle5-Worktree` (`feature/0.8.0-beta.4-cycle5`)  
**Location:** `research_prototypes/pairwise_coverage/` (isolated; zero runtime dependencies)  
**Runtime:** Python `3.12.6` (standard library only; zero imports from `puma_canvas` or third-party packages)

## Executive Summary

This isolated prototype implements a deterministic, pure-stdlib constrained pairwise (`t=2`) covering-array generator (`seeded-aetg-mrv`) with exact valid-pair universe calculation (including unary, binary, and higher-order constraint propagation via forward-checking MRV backtracking), independent verification, JSON/CSV export, a realistic controlled browser campaign mapper compatible with `/s/<nonce>/ok|redir|missing|download`, and an independent 17-dimension forensic benchmark preset.

The prototype confirms in pure Python that the Strategic Research `R10-11` order of magnitude is reproducible and practical:

- **Controlled browser campaign (8 dimensions, 7 constraints):** `1,152` Cartesian combinations compressed to **`14` rows** (**`82.29x`** compression), covering **`166/166`** valid pairs (`7` impossible pairs excluded), **`0`** constraint violations, in **`17.868 ms`**.
- **17-dimension forensic benchmark preset (17 dimensions, 28 constraints):** `22,394,880,000` Cartesian combinations compressed to **`51` rows** (**`439,115,294.12x`** compression), covering **`2,308/2,308`** valid pairs (`56` impossible pairs excluded), **`0`** constraint violations, in **`976.558 ms`** (CLI run; `894.14 ms` inside `unittest`).

> **Note on benchmark provenance:** The Strategic Research `R10-11` table itself is not present in this worktree, so `build_forensic_17d_benchmark_spec()` is an independent 17-dimension mobile-browser and forensic-acquisition model (`6^2 × 5^4 × 4^6 × 3^5 = 22,394,880,000`) created to reproduce and verify the same compression regime (`>10^9` combinations → `<60` constrained rows, `100%` valid-pair coverage, `0` violations) rather than claiming identity with the `R10-11` `14.16 billion → 43 rows` (`2,105/2,105` pairs) input schema.

## Measured Results (This Run)

Command executed with `C:\Dev\Canvas-v1-Candidate-Staging\Clean-Recipient-Beta080-b3\puma\.venv\Scripts\python.exe`:

- `python -m unittest research_prototypes.pairwise_coverage.test_pairwise_prototype -v` → **`10` tests passed in `1.077 s`** (`OK`).
- `python -m research_prototypes.pairwise_coverage.browser_campaign --seed 42 --candidates 24 --json` → exit code `0`.

| Suite | Dimensions | Constraints | Full Cartesian | Rows | Compression Ratio | Raw Pairs | Excluded Pairs | Valid Pairs Covered | Violations | Runtime (ms) | Verification |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Controlled browser campaign (`seed=42`) | 8 | 7 | `1,152` | `14` | `82.29x` | `173` | `7` | `166/166` | `0` | `17.868` | `True` |
| 17D forensic benchmark (`seed=42`, CLI) | 17 | 28 | `22,394,880,000` | `51` | `439,115,294.12x` | `2,364` | `56` | `2,308/2,308` | `0` | `976.558` | `True` |
| 17D forensic benchmark (`seed=42`, `unittest`) | 17 | 28 | `22,394,880,000` | `51` | `439,115,294.12x` | `2,364` | `56` | `2,308/2,308` | `0` | `894.14` | `True` |

### Seed Stability Check (Earlier Diagnostic Sweep, `candidates=24`)

| Suite | Seed `0` | Seed `1` | Seed `7` | Seed `42` | Seed `99` |
| --- | --- | --- | --- | --- | --- |
| Controlled browser campaign (rows / ms) | `14` / `23.7` | `14` / `26.0` | `14` / `23.9` | `14` / `23.1` | `14` / `24.0` |
| 17D forensic benchmark (rows / ms) | `52` / `724.9` | `52` / `663.5` | `52` / `797.4` | `51` / `675.3` | `51` / `716.8` |

Every run achieved `100%` valid-pair coverage (`166/166` and `2,308/2,308` respectively) with `0` constraint violations.

*(Timing variation between the sweep and the final CLI run reflects Python process load/scheduling; all runs completed in `< 1 s`.)*

### Controlled Browser Harness Route Mapping

`map_row_to_harness_spec()` converts each generated row into a plain, JSON-serialisable declarative dictionary without importing `puma_canvas` or `controlled_browser_harness.py`:

- `direct_ok` → route `/s/<nonce>/ok` (HTTP `200`, witness `/s/<nonce>/ok`)
- `redirect_302` → route `/s/<nonce>/redir` (HTTP `302`, witness `/s/<nonce>/ok`)
- `http_404` → route `/s/<nonce>/missing` (HTTP `404`, witness `/s/<nonce>/missing`)
- `download` → route `/s/<nonce>/download` (HTTP `200`, `attachment`, witness `/s/<nonce>/download`)

`expected_witness_route` is derived deterministically from `navigation` instead of inflating the factor space as an independent dimension.

## Strengths

1. **High combinatorial efficiency with zero external dependencies:** Covers every valid 2-way interaction across billions of raw combinations in ~50 rows and `< 1 s` using pure Python stdlib.
2. **Exact constraint handling, including implicit exclusions:** The generator checks unary, binary, and higher-order (`arity >= 3`) predicates via forward-checking MRV DFS, catching both directly forbidden pairs and pairs made unextendable by multi-way interactions (verified in `test_download_mime_and_implicit_ternary_exclusion`).
3. **Deterministic and auditable:** Fixed seeds reproduce identical row sets; `verify_covering_array()` independently validates domains, constraints, and missing pairs; JSON and CSV exporters let practitioners inspect every case before execution.
4. **Drop-in negative-test safety:** Removing rows breaks `verify_covering_array()` and is caught explicitly in unit tests, guarding against accidental truncation during suite maintenance.

## Explicit Limitations

1. **Misses 3-way and higher-order interaction faults:** Pairwise (`t=2`) coverage guarantees every valid pair of parameter values appears together at least once, *not* every triple or quadruple (for example, a bug triggered only when `incognito` + `redirect_302` + `twice` + `no_store` coincide on a specific Android API level).
2. **Not a substitute for longitudinal user journeys or device quirks:** Synthetic single-case rows do not reproduce multi-hour state drift, SQLite WAL checkpointing, background process kills, thermal throttling, vendor ROM customisations, or physical device storage wear.
3. **Constraint quality governs forensic validity:** If a practitioner omits a real impossibility (producing wasted or crashing rows) or adds an overly strict rule (for example, wrongly assuming incognito mode never sends `Cache-Control`-governed requests or never retains in-session cookies), coverage metrics will look green while hiding real blind spots. All constraints require practitioner review against empirical browser/OS behaviour.
4. **Heuristic minimality and runtime scaling:** Seeded AETG-style greedy set-cover is fast and compact but not mathematically guaranteed minimum (e.g. `51–52` rows vs potential lower bounds near `36–43`). For larger domains or dense higher-order constraints, per-step `is_extendable()` DFS calls will dominate runtime and may warrant caching or incremental propagation before scaling beyond ~20–25 dimensions.
5. **Declarative specs only:** The prototype does *not* execute browser actions, drive ADB/Appium, parse acquired artefacts, or validate `controlled_browser_harness.py` server internals directly.

## Packaging Exclusion Warning (`0.8.0-beta.4`)

Inspection of `New-PUMA-Canvas-NativeArchive.ps1` (read-only; left unmodified per Pod C5-12 boundaries) shows:

- Line 145 enumerates files with `git ls-files --cached --others --exclude-standard` (meaning **untracked** files are also candidates unless excluded).
- `Test-ExcludedPath` (lines 29–52) does **not** currently list `'research_prototypes'` in `$excludedDirs`.

**Action required by release coordinator before building any `0.8.0-beta.4` native archive from this worktree:** Add `'research_prototypes'` to `$excludedDirs` in `New-PUMA-Canvas-NativeArchive.ps1` (or move/exclude the directory outside archive enumeration) so this prototype is guaranteed absent from shipped installers and archives. `pyproject.toml` only packages explicit `puma_canvas.*` packages and is unaffected.

## Recommendation: **Keep-Isolated** (Revisit for Cycle 6 Opt-In Offline Planning)

- **For `0.8.0-beta.4` (Cycle 5):** **Keep-Isolated.** Do **not** integrate into `puma_canvas/`, `ui/`, `server.py`, or any shipped installer/archive.
- **For Cycle 6:** Consider **Defer / Keep-Isolated as an opt-in developer/QA planning utility** rather than a core product feature. Pairwise generation adds clear value when designing small, reproducible browser-harness regression sweeps (such as the `14`-row campaign above), *provided* it remains complemented by realistic longitudinal journeys, targeted 3-way risk scenarios, and physical-device spot checks, and every constraint table is practitioner-reviewed.
