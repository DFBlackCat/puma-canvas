# Operation INTERVENTION design rationale and audit (`0.9.0-rc.7`)

This document records the honest pre-implementation baseline audit, requirement-by-requirement mapping, state-machine and HTTP API contract, human-computer interaction (HCI) rationale, and verification boundary for Operation INTERVENTION in PUMA Canvas `0.9.0-rc.7`.

- **Target release candidate:** `0.9.0-rc.7` (`preliminary_v1_candidate`, branch `feat/intervention-0.9.0-rc7`, based on RC6 `0.9.0-rc.6`)
- **Pinned upstream source:** `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`; zero edits under `puma/`)
- **Physical acceptance status:** `BLOCKED-HARDWARE` (Gate J pending on dedicated Apple Silicon Mac, iPhone, and Android devices)

## 1. Honest baseline discovery

A direct inspection of the repository, local Git branches, remote refs, and operator workspace prior to RC7 confirmed:

- **No standalone `OPERATION_INTERVENTION.md` specification file** exists in the repository or operator workspace.
- **No pre-existing `feat/intervention-*` branch** existed locally or on `origin` prior to `feat/intervention-0.9.0-rc7` (consistent with the Priority 10 audit in [CLARITY assurance review](../clarity/CLARITY_ASSURANCE_REVIEW.md)).

Rather than fabricating a missing specification, `0.9.0-rc.7` audits and implements the practitioner-specified Operation INTERVENTION scope grounded in `OPERATION_PARITY.md` Section 4 ("Stability first") and the verified RC6 engineering foundations already present in this repository:

| RC6 foundation module | Verified existing capability |
| --- | --- |
| `puma_canvas/engine/manual_checkpoint.py` | Planned `manual_checkpoint` pause, immutable `canvas_manual_boundaries` and `canvas_manual_boundary_verifications` SQLite tables, monotonic transition triggers, and SHA-256 single-use resume tokens verified in constant time (`hmac.compare_digest`) against `fresh_state_sha256` and `device_epoch_id`. |
| `puma_canvas/engine/recovery.py` | Crash-safe `canvas_execution_receipts` admission log with explicit `_UNCERTAIN` disposition set (`uncertain_outcome`, `partial_completion`, `digest_mismatch`, `outcome_unknown`, `transport_unavailable`, `interruption_blocked`, `cancelled`, `host_timeout`, `execution_interrupted`). |
| `puma_canvas/engine/recovery_view.py` | Read-only projection from frozen plan revisions and host admission receipts (`Runner returned`, `Stopped before dispatch`, `Activity may have happened`, `Outcome unknown`, `Held for predecessor/phone review`). |
| `puma_canvas/engine/continuation.py` | Immutable `canvas_recovery_tickets` (`queued` to `entered`) and safe `untouched-draft` creation strictly for direct actions proven never entered by a lost worker. |
| `puma_canvas/engine/diagnostics_bundle.py` | Three-way forensic failure classification (`automation_failure`, `application_behaviour`, `forensic_interpretation`), selector diagnostics, screenshot SHA-256 delta comparison, and redacted failure-bundle export. |
| `journal_store.py` | Append-only Journal with `VALID_ORIGIN_CLASSES` (`manual_observation`, `automated_synthesis`, `system_audit`, `imported_artifact`), `VALID_EXECUTION_METHODS` (`manual_user`, `assisted_hybrid`, `puma_behavioural`, `not_executed`), `VALID_ACTIVITY_OUTCOMES` (`succeeded`, `failed`, `partial`, `uncertain`, `skipped`, `not_attempted`), `VALID_TRUTH_DOMAINS` (`intended`, `execution_reported`, `observed`, `reviewed`), and `manual_intervention` lifecycle events. |
| `export.py` | Excel-independent `.csv`, `.jsonl`, `.jsonld`, `gtd-dossier.html`, `manifest.json`, and deterministic `.zip` evidence packages with `SHA256SUMS.txt`, plus automatic `_render_sheets_to_xlsx_xlsxwriter()` fallback when `openpyxl` is absent. |
| `ui/modules/run-overlay.js` and `ui/modules/manual-activity.js` | Live execution overlay with 60-second warning and 120-second critical long-running prompt (`?` / `? Slow`), plus standalone manual-activity recording card. |

## 2. Requirement-by-requirement audit matrix

| Requirement | RC6 baseline status | RC6 verified baseline behaviour | RC7 target implementation and verification path |
| --- | --- | --- | --- |
| Unexpected mid-run failure recovery | Partially implemented | `manual_checkpoint.py` handles planned checkpoints only; unexpected step failures halt the device track and mark remaining steps skipped as `node_failed`. | Pause the run cleanly in `awaiting_intervention` (`scenario_run_interventions`) with grounded diagnosis and operator-controlled resolution (`retry_step`, `assisted_execute`, `manual_substitute`, `skip_with_dependents`, or `stop_run`), verified via unit and Chromium E2E tests. |
| Fast missing-element failure (`SearchCell`) versus long-running stall distinction | Partially implemented | `diagnostics_bundle.py` classifies `automation_failure` offline and `run-overlay.js` shows a 60 s/120 s stall prompt, but the live UI does not separate fast missing-element locator failures (such as Apple Maps `ResultsViewTable` / `SearchCell` `NoSuchElementException`) from long-running stalls. | Classify failure explicitly in `classify_step_failure()` (`fast_missing_element`, `selector_hint`, `failure_category`, `uncertain_physical_effect`, and `duration_ms`); render distinct calm badges (`Fast missing-element failure` versus `Long-running stall` versus `Uncertain physical effect`). |
| Uncertain-effect replay refusal | Partially implemented | No automatic post-activity retry exists and `recovery.py` flags `_UNCERTAIN` outcomes, but no interactive mid-run intervention gate refuses operator-requested replay on uncertain receipts. | Enforce fail-closed server-side refusal (`uncertain_physical_effect: true`, omitting `retry_step` and `assisted_execute` from `allowed_decisions` with `retry_blocked_reason`) and reject disallowed replay with HTTP `409 Conflict` inside `decide_intervention()`. |
| Assisted execution two-step preview | Missing | No dry-run preview-then-confirm workflow exists for mid-run recovery actions. | Enforce two-step edit-then-preview confirmation in `ui/modules/intervention-panel.js` (`preview_confirmed: true`), validating `input_overrides` strictly against `action_catalog.definitions()` (`validate_input_overrides()`) or requiring `screen_ready_confirmed: true`, bound by a single-use SHA-256 `decision_token`. |
| Dependency-aware skipping with blast-radius preview | Partially implemented | Scheduler cascades `node_failed` skips after a track halt without previewing affected downstream nodes or allowing unaffected branches to continue cleanly. | Compute authoritative graph blast radius (`dependent_nodes` and `unaffected_pending_nodes`) via `compute_dependency_blast_radius()` on the frozen graph and require `confirmed_blast_radius_node_ids` to match the server set before skipping. |
| Manual substitution with operator-reported provenance | Partially implemented | `journal_store.py` and `manual-activity.js` record standalone manual activities, but cannot substitute an unexpectedly failed automated node mid-run and continue remaining steps with linked provenance. | Allow the operator to submit `manual_substitute` bound to `scenario_run_id` and `node_id` with mandatory `operator`, `note`, and `outcome` (`"observed"` or `"unresolved"`); record via `journal_store.record_intervention_event()` with `independently_verified=False` and `operator_reported=True`. |
| Append-only Journal provenance | Partially implemented | Append-only Journal and `AppendOnlyLedger` exist with `manual_intervention` event type, but lack structured mid-run intervention linkage records. | Append immutable intervention records linking the failed automated attempt, failure classification, blast-radius summary, operator identity, and chosen resolution without overwriting or deleting prior failed attempt rows. |
| Excel-independent reporting | Implemented | `export.py` generates `.csv`, `.jsonl`, `.jsonld`, `gtd-dossier.html`, `manifest.json`, and `.zip` without Excel libraries, and falls back to `xlsxwriter` when `openpyxl` is absent (`test_excel_independent_exports_and_xlsxwriter_fallback_without_openpyxl`). | Preserve full Excel-independent export coverage while ensuring intervention provenance fields appear cleanly across CSV, JSONL, JSON-LD, HTML dossier, and optional XLSX workbooks. |
| GitHub-ready iOS and macOS setup guide | Missing | Explicitly noted as absent in RC5/RC6 docs (`PRACTITIONER_PARITY_SUMMARY.md`, `KNOWN_LIMITATIONS.md`). | Delivered in [macOS and physical iPhone setup guide](../IOS_MACOS_SETUP.md) and verified by `tests/test_docs_integrity.py`. |
| Operation CLARITY `CLR-L01` to `CLR-L07` closure | Missing | Logged as seven Low non-blocking findings in [CLARITY assurance review](../clarity/CLARITY_ASSURANCE_REVIEW.md). | Close all seven findings in RC7: responsive inspector CSS specificity (`CLR-L01`), CLARITY doc precision (`CLR-L02`), Build lane header labels/truncation (`CLR-L03`), node editor punctuation (`CLR-L04`), Library detail single-scroll container (`CLR-L05`), residual pill-radius sweep (`CLR-L06`), and `aria-live` resizer announcements / narrow-column truncation (`CLR-L07`). |
| Physical hardware acceptance (Gate J) | Unverified | All `111` iOS matrix rows remain `physically_observed: false`; Android and Mac physical checks pending. | Remains `BLOCKED-HARDWARE` until executed on dedicated Apple Silicon Mac, iPhone, and Android test devices per [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md). |

## 3. State machine and API contract

### Intervention lifecycle state machine

Operation INTERVENTION (`puma_canvas/engine/intervention.py` and `ui/modules/intervention-panel.js`) preserves the same fail-closed, monotonic, non-destructive guarantees established by `puma_canvas/engine/manual_checkpoint.py` and `puma_canvas/engine/recovery.py`: historical failure rows are never overwritten, uncertain physical effects block replay, and every resolution requires a matching single-use `decision_token` verified in constant time (`hmac.compare_digest`).

```mermaid
stateDiagram-v2
    [*] --> running: Scenario run active
    running --> awaiting_intervention: Unexpected failure creates pending intervention
    awaiting_intervention --> running: Resolved via retry_step, assisted_execute, manual_substitute, or skip_with_dependents
    awaiting_intervention --> cancelling: Resolved via stop_run
    awaiting_intervention --> completed_with_review: Pending intervention expired after listener restart
    cancelling --> [*]
    running --> completed_with_review: Run ends with recorded interventions or skips
    running --> completed: Remaining steps finish cleanly
    completed_with_review --> [*]
    completed --> [*]
```

Inside SQLite (`scenario_run_interventions`), each intervention row transitions monotonically from `pending` to exactly one terminal status (`resolved`, `cancelled`, or `expired`). Database triggers `trg_scenario_run_interventions_no_delete` and `trg_scenario_run_interventions_monotonic` forbid row deletion and forbid modifying any immutable diagnosis field (`failure_category`, `fast_missing_element`, `selector_hint`, `uncertain_physical_effect`, `headline`, `plain_explanation`, `technical_details_json`, `blast_radius_json`, `allowed_decisions_json`, `retry_blocked_reason`, `parameter_specs_json`, `decision_token_sha256`, or `created_at`). Additive columns `skip_reason`, `skipped_by_node_id`, and `intervention_id` on `scenario_node_runs` link skipped nodes back to the exact triggering intervention.

### State invariants

| Invariant | Enforcement rule |
| --- | --- |
| No blind replay on uncertain effects | When `uncertain_physical_effect` is true (flagged via `diagnostics`, `_UNCERTAIN_OUTCOME_STATUSES`, `_UNCERTAIN_STAGES`, `_UNCERTAIN_TERMINATION_REASONS`, `state == "inconclusive"`, or `failure_category == "forensic_interpretation"`), `retry_step` and `assisted_execute` are excluded from `allowed_decisions`, `retry_blocked_reason` explains why, and `decide_intervention()` raises HTTP `409 Conflict` if either is submitted. |
| Bounded retries | `retry_step` enforces `retry_count < max_retries` (default `DEFAULT_MAX_RETRIES = 3`); reaching the cap removes `retry_step` from `allowed_decisions` and raises `409 Conflict` on overflow. |
| Single-use token verification | Each pending intervention generates a 32-byte `decision_token`, stores only its SHA-256 digest (`decision_token_sha256`), exposes the live token strictly while `status == "pending"`, and verifies it with `hmac.compare_digest` inside a `BEGIN IMMEDIATE` transaction. |
| Two-step assisted execution validation | `assisted_execute` requires `preview_confirmed: true`, non-empty `operator`, non-empty `note`, and either at least one parameter override validated strictly against `action_catalog.definitions()` (`validate_input_overrides()`) or `screen_ready_confirmed: true`. |
| Authoritative blast-radius confirmation | `compute_dependency_blast_radius()` traverses outgoing required edges (`always`, `on_success`, `if_contains:*`, excluding `on_failure`) recursively and cycle-safely on the frozen graph. Submitting `skip_with_dependents` requires `confirmed_blast_radius_node_ids` to match the exact server-computed `dependent_nodes` set, returning `409 Conflict` on mismatch. |
| Safe restart expiry | `expire_orphaned_interventions()` transitions pending rows with no live in-process waiter to `expired` and sets `scenario_runs.state` to `completed_with_review`, never auto-replaying an interrupted step after listener restart. |
| Append-only Journal provenance | Every resolved decision calls `journal_store.record_intervention_event()` (`independently_verified=False`, `operator_reported=True`, linked via `recovery_of_node_id` and `related_entry_id`) and `journal_store.append_environment_lifecycle_event("manual_intervention")`, leaving the original failed attempt row immutable. |
| Existing RC6 boundary compatibility | Planned `manual_checkpoint` endpoints (`/api/scenario-runs/<srun_id>/manual-boundary/verify`, `/api/scenario-runs/<srun_id>/resume`), `/api/scenario-runs/<srun_id>/untouched-draft`, `/api/scenario-runs/<srun_id>/cancel`, and `/api/journal/manual` remain intact and unchanged in semantics. |

### HTTP API and JSON contract

All endpoints are local loopback (`127.0.0.1`) routes authenticated by the standard session CSRF token.

#### 1. Inspect pending intervention and history

- **Endpoint:** `GET /api/scenario-runs/<srun_id>/intervention` (backed by `intervention.get_run_intervention_state(srun_id)`)
- **Response (`200 OK`):**

```json
{
  "scenario_run_id": "srun-000000000001",
  "run_state": "awaiting_intervention",
  "pending": {
    "intervention_id": "int-0000000000000001",
    "scenario_run_id": "srun-000000000001",
    "node_id": "step-02-search",
    "device_id": "dev-ios-01",
    "status": "pending",
    "attempt_number": 1,
    "retry_count": 0,
    "max_retries": 3,
    "failure_category": "automation_failure",
    "fast_missing_element": true,
    "selector_hint": "SearchCell",
    "uncertain_physical_effect": false,
    "headline": "Apple Maps could not find the expected SearchCell result on screen.",
    "plain_explanation": "Automation stopped in 4.2 seconds because the expected interface element was not present on screen, rather than stalling on a 60-second wait.",
    "technical_details": {
      "exception_type": "NoSuchElementException",
      "duration_ms": 4200,
      "app_id": "ios_apple_maps",
      "action_id": "search_place"
    },
    "screenshot_path": "",
    "progress": {
      "completed": 1,
      "total": 4
    },
    "blast_radius": {
      "dependent_nodes": [
        {
          "node_id": "step-03-directions",
          "label": "Get directions",
          "app_id": "ios_apple_maps",
          "action_id": "get_directions",
          "device_id": "dev-ios-01",
          "edge_condition": "on_success"
        }
      ],
      "unaffected_pending_nodes": [
        {
          "node_id": "step-04-safari",
          "label": "Visit URL in new tab",
          "app_id": "ios_safari",
          "action_id": "visit_url_new_tab",
          "device_id": "dev-ios-01"
        }
      ]
    },
    "allowed_decisions": [
      "retry_step",
      "assisted_execute",
      "manual_substitute",
      "skip_with_dependents",
      "stop_run"
    ],
    "retry_blocked_reason": "",
    "parameter_specs": [
      {
        "name": "search_string",
        "label": "Search string",
        "type": "string",
        "required": true,
        "current_value": "Enderby",
        "sensitive": false
      }
    ],
    "decision_token": "<single-use-token>",
    "created_at": "2027-01-01T00:00:00.000+00:00"
  },
  "history": []
}
```

When `uncertain_physical_effect` is `true`, `allowed_decisions` narrows strictly to `["manual_substitute", "skip_with_dependents", "stop_run"]` and `retry_blocked_reason` explains why replay is disabled.

#### 2. Submit an operator recovery decision

- **Endpoint:** `POST /api/scenario-runs/<srun_id>/intervention/decide` (backed by `intervention.decide_intervention(srun_id, payload)`)
- **Valid `decision` values:** `"retry_step"`, `"assisted_execute"`, `"manual_substitute"`, `"skip_with_dependents"`, and `"stop_run"`.
- **Decision-specific request requirements:**

| `decision` | Required payload fields | Journal `intervention_kind` recorded |
| --- | --- | --- |
| `retry_step` | `intervention_id`, `decision_token`, `decision`; optional `operator`, `note` | `retry_attempt` |
| `assisted_execute` | `intervention_id`, `decision_token`, `decision`, `preview_confirmed: true`, non-empty `operator`, non-empty `note`, plus validated `input_overrides` or `screen_ready_confirmed: true` | `assisted_recovery` |
| `manual_substitute` | `intervention_id`, `decision_token`, `decision`, non-empty `operator`, non-empty `note`, `outcome` (`"observed"` or `"unresolved"`); optional `evidence_ref` | `manual_substitution` (plus `dependency_skipped` for each dependent node when `outcome == "unresolved"`) |
| `skip_with_dependents` | `intervention_id`, `decision_token`, `decision`, `confirmed_blast_radius_node_ids` matching `blast_radius.dependent_nodes`; optional `operator`, `note` | `operator_skipped` plus `dependency_skipped` for each dependent node |
| `stop_run` | `intervention_id`, `decision_token`, `decision`; optional `operator`, `note` | `stop_run` |

- **Example request (`manual_substitute`):**

```json
{
  "intervention_id": "int-0000000000000001",
  "decision_token": "<single-use-token>",
  "decision": "manual_substitute",
  "operator": "practitioner-alias",
  "note": "Entered Enderby manually in Apple Maps after SearchCell locator miss; confirmed results list opened on handset.",
  "outcome": "observed",
  "evidence_ref": ""
}
```

- **Response (`200 OK`):**

```json
{
  "ok": true,
  "intervention_id": "int-0000000000000001",
  "decision": "manual_substitute",
  "status": "resolved",
  "run_state": "running",
  "journal_entry_id": "je-000000000001",
  "skipped_node_ids": [],
  "dependency_skipped_node_ids": []
}
```

Invalid or stale `decision_token` values, disallowed decisions on uncertain physical effects, retry-limit exhaustion, already-resolved interventions, and mismatched `confirmed_blast_radius_node_ids` all fail closed with HTTP `409 Conflict`.

## 4. HCI and forensic-safety design rationale

Every user-interface decision in the Focal Recovery Panel (`ui/modules/intervention-panel.js` and `ui/intervention.css`) maps to a documented human-computer interaction or forensic-engineering principle:

| Principle | Operational risk addressed | Exact PUMA Canvas UI decision |
| --- | --- | --- |
| **Calm Technology** | Loud error modals, flashing banners, and red full-screen alerts induce operator haste and accidental retries during lab runs. | Mount `#intervention-panel-root` only when `isRunAwaitingIntervention(run)` is true, using quiet neutral surfaces, Sanzo Wada 179 restrained accents, a non-destructive minimise toggle preserving draft text, and zero flashing animations or alarmist exclamation marks. |
| **Parnas Information Hiding** | Dumping raw Appium stack traces, XML hierarchies, and SHA-256 digests into the primary recovery panel hides the actual decision the operator must make. | Show a concise plain-English `headline`, `plain_explanation`, failure badge (`Fast missing-element failure`, `Long-running stall`, or `Uncertain physical effect`), elapsed duration, and decision tabs at top level; keep raw XPath selectors (`SearchCell`), exception payloads, and `technical_details` behind an expandable disclosure, and sanitise screenshot URLs via `sanitizeScreenshotUrl()`. |
| **Grounded Failure Diagnosis** | Treating a 4-second missing-element crash identically to a 60-second UI stall causes practitioners to wait unnecessarily or misdiagnose app changes as system popups. | Derive every badge, lead sentence, and permitted decision strictly from `classify_step_failure()` (`failure_category`, `fast_missing_element`, `selector_hint`, `uncertain_physical_effect`, `allowed_decisions`, and `retry_blocked_reason`), never guessing whether an on-device change occurred. |
| **Single-CTA Hierarchy** | Presenting five equally weighted buttons encourages habitual clicking of retry even when replay is forensically unsafe. | Organise recovery options into five focused tabs (`Retry step`, `Assisted retry`, `Manual substitution`, `Skip step & dependents`, `Stop run`) with one primary submit button inside the active tab, default-select the safest permitted tab (`chooseDefaultTab()`), disable disallowed replay tabs with inline `retry_blocked_reason` copy, and isolate `Stop run` as a distinct danger tab. |
| **Useful Awkwardness** | One-click recovery actions let operators skip critical downstream steps or claim manual completion without reading the consequences. | Enforce deliberate two-step friction: `assisted_execute` transitions from `"edit"` to `"preview"` (`preview_confirmed: true`) displaying before/after parameter diffs and screen-readiness confirmation before submission; `skip_with_dependents` displays `dependent_nodes` and `unaffected_pending_nodes` and requires explicit blast-radius confirmation matching the server set; `manual_substitute` requires operator name, note, outcome (`observed` or `unresolved`), and operator-reported acknowledgement. |
| **Epistemic Provenance** | Blurring human hand-fixes into automated green checkmarks corrupts forensic ground-truth records and misleads downstream reviewers. | Record every decision via `journal_store.record_intervention_event()` with `independently_verified=False` and `operator_reported=True` plus a `manual_intervention` lifecycle event, preserving the failed automated attempt row untouched and exposing distinct provenance badges in Build, Journal, and exports. |
| **Hotkey Guarding** | Single-key canvas shortcuts (`Delete`, `Backspace`, `Space`, `Enter`, arrow keys) firing while an operator types a recovery note can delete nodes, dismiss previews, or trigger unintended actions. | Guard keyboard events via `isEditableTarget()` whenever focus is inside `INPUT`, `TEXTAREA`, `SELECT`, or `contentEditable` elements or within `#intervention-panel-root`, preventing global canvas shortcuts from hijacking operator input and never auto-resuming a device on `Escape`. |

## 5. Offline verification versus pending physical Gate J acceptance

PUMA Canvas keeps automated offline proof strictly separate from physical laboratory acceptance:

### Verified offline and under controlled doubles (Waves 1 and 2)

- **State-machine and safety invariants:** Unit tests verify monotonic SQLite trigger enforcement, uncertain-effect replay refusal (`uncertain_physical_effect: true` rejecting `retry_step` and `assisted_execute` with `409 Conflict`), single-use `decision_token` constant-time verification, retry-limit enforcement (`DEFAULT_MAX_RETRIES = 3`), parameter override validation (`validate_input_overrides()`), authoritative blast-radius graph traversal (`compute_dependency_blast_radius()` including `always`, `on_success`, `if_contains:*`, and excluding `on_failure`), safe listener-restart expiry (`expire_orphaned_interventions()`), and append-only Journal / `AppendOnlyLedger` provenance.
- **Fast missing-element versus stall classification:** Controlled test doubles reproduce an Apple Maps `SearchCell` `NoSuchElementException` completing in seconds (`fast_missing_element: true`, `selector_hint: "SearchCell"`) alongside a long-running stall exceeding 60 seconds, verifying distinct classification outputs and UI badges.
- **Browser end-to-end verification:** Headless Chromium E2E tests exercise the Focal Recovery Panel (`ui/modules/intervention-panel.js`), two-step `assisted_execute` preview confirmation, `skip_with_dependents` blast-radius acknowledgement, `manual_substitute` provenance in Journal, hotkey guarding inside note textareas (`isEditableTarget()`), and `CLR-L01` to `CLR-L07` layout fixes across viewports and Light/Dark themes with zero uncaught console or page errors.
- **Documentation and export integrity:** `tests/test_docs_integrity.py` verifies all relative links, heading anchors, code fences, and privacy rules; `tests/test_parity_packaging_and_stability.py` verifies Excel-independent exports (`.csv`, `.jsonl`, `.jsonld`, HTML dossier, `.zip`) and `xlsxwriter` fallback without `openpyxl`.

### Pending physical hardware acceptance (`BLOCKED-HARDWARE`, Gate J)

The following items are **not** proven by offline tests or inert doubles and remain pending until Gate J executes on dedicated laboratory Apple Silicon Mac, iPhone, and Android hardware with sanitised evidence:

- Real physical iPhone USB discovery, WDA code signing, Safari execution, and Apple Maps `search_place` / `get_directions` / `start_route` behaviour (including live observation of whether Apple Maps triggers the `SearchCell` selector failure on the target iOS build).
- Live mid-run operator intervention on a physical handset (verifying clean Appium session release before physical screen interaction, accurate operator-reported Journal provenance, and clean resumption of remaining automated steps).
- Physical Android and iOS simulated-route cancellation and independent location-reset verification (`T2-01` to `T2-06` in [Physical acceptance card](../parity/PHYSICAL_ACCEPTANCE_CARD.md)).
