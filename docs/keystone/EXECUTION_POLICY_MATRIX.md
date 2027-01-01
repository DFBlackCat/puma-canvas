# Execution policy matrix (`0.9.0-rc.7`)

Status: Operation KEYSTONE authoritative specification for PUMA Canvas `0.9.0-rc.7` (`preliminary_v1_candidate`). Baseline analysed against commit `6459b102c3a7429730de066a780eaf419142e7f0` (prior to Wave 2 edits). Remediations noted below are marked **Remediated in Wave 2 (pending Wave 3 regression and Wave 4 independent review verification)**.

Related documents: [INTERVENTION design and audit](../intervention/INTERVENTION_DESIGN_AND_AUDIT.md), [BASTION assurance review](../bastion/BASTION_ASSURANCE_REVIEW.md), [Residual risk register](RESIDUAL_RISK_REGISTER.md), and [Final release assurance](FINAL_RELEASE_ASSURANCE.md).

## 1. Authoritative numbered precedence rules

When a step finishes, fails, times out, or becomes uncertain, runtime control evaluates these rules strictly in numerical order:

1. **Rule 1 (Hard safety stops always win):** Cancellation (`cancel_event`), `uncertain_physical_effect` (or `inconclusive` outcome statuses including `uncertain_outcome`, `partial_completion`, `digest_mismatch`, `outcome_unknown`, `transport_unavailable`, `host_timeout`, `execution_interrupted`), version-drift blockers (`VersionMismatchError`, `approval_version_changed`), security or admission blockers (`PermissionError`, `DeviceBusy`, `ReceiptConflict`), validation or missing mandatory input errors (`ValueError`, `TypeError`, `KeyError`, or `not dispatched and out_st == "pre_activity_not_started"`), and Journal provenance write failures (`provenance_write_failed`) always block automatic retry and automatic `best_effort` skipping. In baseline `6459b10`, `scheduler.py:1362` checked `on_failure != "continue"` and `not has_failure_fallback` before `best_effort_block_reason()`, which allowed authored graph fallbacks to bypass safety checks (`BAS-L07(a)` escalated to High). **Remediated in Wave 2** so hard safety stops evaluate before authored `on_failure` handling and fallback edges. In the RC7 final defect closure sprint (`KEY-L02`), `uncertain_physical_effect` classifies the affected step as `inconclusive` across `strict`, `assisted`, and `best_effort`, while preserving deterministic `activity_failed` post-condition assertions as `failed` under `strict`.
2. **Rule 2 (Execution policy resolution order):** `resolve_execution_policy()` (`puma_canvas/engine/intervention.py`) resolves the run-level policy strictly as:
   1. Explicit non-empty `execution_policy` parameter (`strict`, `assisted`, or `best_effort`; invalid strings raise `ValueError`).
   2. `interactive_recovery=True` maps to `assisted`; `interactive_recovery=False` maps to `strict`.
   3. `scenario_defaults["execution_policy"]` when present and not `None` (validated strictly and preserved by `normalize_scenario()` in `puma_canvas/engine/models.py`). In the RC7 final defect closure sprint (`KEY-L03`), empty or whitespace-only `defaults["execution_policy"]` values and non-boolean `halt_all_phones` values (when present and not `None`) raise `ValueError`; omitted or `None` preserves legacy scenarios.
   4. Default fallback: `strict`.
   5. API routes (`/api/scenarios/normal-approval`, `/api/scenarios/test/start`, `/api/scenarios/execute`) and `normal_admission.describe_request()` validate through `intervention.parse_execution_policy_request()`, rejecting string booleans, whitespace-only policies, and contradictory pairs (`CE14`), and binding `execution_policy` into the one-use approval token (`CE13`).
3. **Rule 3 (Automatic retry order):** Automatic retries run only when no intervention decision is active, `attempt < max_attempts`, `final_state == "failed"`, `outcome_status == "pre_activity_not_started"`, and `diag["retry_eligible"]` is true. Strict reviewed bench profiles and direct local Quick Run force `max_attempts = 1` regardless of authored `retry.max_attempts`. Post-activity failures never auto-retry.
4. **Rule 4 (Node `on_failure` resolution):** Per-node `on_failure` accepts `stop`, `continue`, or `skip_dependents`. If absent or unrecognised, `normalize_scenario()` falls back to `defaults.on_failure` (default `stop`).
5. **Rule 5 (Run-level policy versus graph-level handling):** Only after Rules 1 and 3 clear does control arbitrate between run-level `execution_policy` (`strict`, `assisted`, `best_effort`) and authored graph control (`on_failure` setting and outgoing `on_failure` edge):
   - In `strict` mode, no interactive pause or automatic `best_effort` skip occurs; authored `on_failure` and outgoing `on_failure` edges govern track continuation or halting.
   - In `assisted` mode, eligible failures pause in `awaiting_intervention` for operator decision (`retry_step`, `assisted_execute`, `manual_substitute`, `skip_with_dependents`, or `stop_run`) unless an explicit authored `on_failure` fallback edge or `on_failure="continue"` governs non-safety failures.
   - In `best_effort` mode, eligible non-safety failures auto-skip as `best_effort_skipped`, cascade `dependency_skipped` to downstream dependents atomically with Journal provenance, and continue independent branches. Any `best_effort_block_reason()` or provenance write failure halts the device track immediately and records `best_effort_halted_reasons`.
6. **Rule 6 (Per-iteration isolation and holistic resumed verdict):** Repeated actions (`repeat.count` from 1 to 50) and scenario repeats (`mode="repeat"`, `iterations` from 1 to 50) track outcomes per `(node_id, iteration, action_iteration)` key in `attempt_history` and `node_repetition_outcomes`. A final holistic verdict computes `completed` only when every node and latest iteration state equals `passed`. Skipped, cancelled, inconclusive, muted, or `best_effort_halted_reasons` outcomes resolve to `completed_with_review` / `needs_review` (or `failed` when failed states remain), never false `completed` / `checks_passed`.

## 2. Policy by `on_failure` by fallback edge matrix

| Run policy | Node `on_failure` | Outgoing `on_failure` edge | Hard safety blocker (Rule 1) | Eligible non-safety failure (after Rule 3) |
| --- | --- | --- | --- | --- |
| `strict` | `stop` | Absent | Halt device track (and all tracks if `halt_all_phones=true`); verdict `failed` or `completed_with_review` | Halt device track; no pause |
| `strict` | `stop` | Present | Halt device track; validator warns fallback is unreachable while `on_failure=stop` | Halt device track; fallback unreachable unless overridden |
| `strict` | `continue` | Absent | Halt device track on uncertain, version-drift, security, or validation blocker (Wave 2 Rule 1) | Continue independent/always-edge work; record failure |
| `strict` | `continue` | Present | Halt device track on hard safety blocker (Wave 2 Rule 1) | Trigger `on_failure` edge; preserve failure record |
| `strict` | `skip_dependents` | Absent | Halt device track on hard safety blocker | Block required outgoing edges; independent branches continue |
| `strict` | `skip_dependents` | Present | Halt device track on hard safety blocker | Trigger `on_failure` edge; required dependents blocked |
| `assisted` | `stop` | Absent | Pause or halt safely; `retry_step` and `assisted_execute` blocked (`409`) on `uncertain_physical_effect` | Pause in `awaiting_intervention`; open Focal Recovery Panel |
| `assisted` | `stop` | Present | Hard safety blocker enforced first (Wave 2 Rule 1) | Authored fallback governs after Rule 1 (no pause; validator warns if `on_failure=stop`) |
| `assisted` | `continue` | Absent | Hard safety blocker enforced first (Wave 2 Rule 1) | Continue per authored `on_failure=continue` (no pause) |
| `assisted` | `continue` | Present | Hard safety blocker enforced first (Wave 2 Rule 1) | Trigger `on_failure` edge (no pause) |
| `assisted` | `skip_dependents` | Absent | Hard safety blocker enforced first (Wave 2 Rule 1) | Pause in `awaiting_intervention` with blast-radius preview |
| `assisted` | `skip_dependents` | Present | Hard safety blocker enforced first (Wave 2 Rule 1) | Trigger `on_failure` edge; required dependents blocked |
| `best_effort` | `stop` | Absent | Refuse auto-skip; halt track with `best_effort_blocked_reason`; verdict `completed_with_review` | Auto-skip (`best_effort_skipped`), cascade `dependency_skipped`, continue independent work |
| `best_effort` | `stop` | Present | Refuse auto-skip and halt track on hard safety blocker (Wave 2 Rule 1; `BAS-L07(a)`) | Authored fallback governs for eligible non-safety failure |
| `best_effort` | `continue` | Absent | Refuse auto-skip and halt track on hard safety blocker (Wave 2 Rule 1; `BAS-L07(a)`) | Continue per authored `on_failure=continue` |
| `best_effort` | `continue` | Present | Refuse auto-skip and halt track on hard safety blocker (Wave 2 Rule 1; `BAS-L07(a)`) | Trigger `on_failure` edge for eligible non-safety failure |
| `best_effort` | `skip_dependents` | Absent | Refuse auto-skip and halt track | Auto-skip (`best_effort_skipped`), cascade `dependency_skipped`, continue independent work |
| `best_effort` | `skip_dependents` | Present | Refuse auto-skip and halt track (Wave 2 Rule 1; `BAS-L07(a)`) | Trigger `on_failure` edge for eligible non-safety failure |

## 3. Overrides and launch paths matrix

| Launch path | Route / entry point | `execution_policy` accepted and persisted | Auto-retry cap (`max_attempts`) | Interactive pause behaviour | Notes |
| --- | --- | --- | --- | --- | --- |
| Complete run | `POST /api/scenarios/execute` (`mode="complete"`) | Yes (`strict`, `assisted`, `best_effort`) | `1` on Quick Run or strict bench; authored `1` to `5` otherwise | Active when policy is `assisted` | Persists `fitness_json["execution_policy"]` |
| Repeat run | `POST /api/scenarios/execute` (`mode="repeat"`, 2 to 50) | Yes | `1` on Quick Run or strict bench | Active when policy is `assisted` | Per-iteration keys isolate failures |
| Selected subset | `POST /api/scenarios/execute` (`mode="selected"`) | Yes | `1` on Quick Run or strict bench | Active when policy is `assisted` | Excluded nodes recorded in `excluded_nodes` |
| Step-through | `POST /api/scenarios/test/start` (`mode="step"`) | Yes (metadata persisted in `fitness_json`) | `1` per manual step | Manual operator stepping only (`step_execution.py` does not invoke intervention pause) | Clarified under `BAS-L02` |
| Normal approval | `POST /api/scenarios/normal-approval` | Validates strictly and binds `execution_policy` into approval material (`CE13`) | Enforces exact saved-plan digest and policy match on consume | Governed by subsequent launch call | Blocks unknown policy values, string booleans, and contradictory pairs (`HTTP 400`) |
| Strict reviewed bench | `Start-PUMA-Canvas.ps1 -ReviewedBenchProfileSha256 <hex>` | Yes | Forced `1` | Governed by policy; zero automatic replay | Remembered version exceptions excluded |
| Demo rehearsal | `Start-PUMA-Canvas-Demo.ps1` (`--preview`) | Blocked from physical mutation (`HTTP 403`) | Synthetic fixture only | Static rehearsal (`rehearsal.py`) | No ADB, Appium, or handset access |
| Planned manual checkpoint | `action_id == "manual_checkpoint"` | Automated run blocked (`MANUAL_RUN_BLOCKED`) | Not applicable | Boundary-paused token verification | Separate from automated failure recovery |

## 4. Execution conditions matrix

| Condition / modifier | Eligible predecessor state | Blocked predecessor states | Behaviour |
| --- | --- | --- | --- |
| `always` | `passed`, `inconclusive` (without error), `skipped` with `muted_track=true`, or `failed` with `on_failure="continue"` | `failed` with `on_failure` in `{stop, skip_dependents}`, non-muted `skipped`, `cancelled`, `pending`, uncertain statuses | Runs downstream step once AND-join clears |
| `on_success` | `passed` (or error-free `inconclusive`) matching edge eligibility | `failed`, `skipped`, `cancelled`, `pending`, uncertain statuses | Strict success continuation |
| `on_failure` | Failure matching edge eligibility (after Rule 1 safety gate) | Hard safety blockers (Wave 2 Rule 1) and unattempted nodes | Runs designated fallback branch |
| `if_contains:<text>` | Non-failed, non-uncertain result whose output contains `<text>` | `failed`, `skipped`, `cancelled`, `pending`, error-bearing `inconclusive`, uncertain statuses | Case-sensitive substring gate |
| Muted phone track | `track_controls[device_id].muted == true` | None (never dispatches) | Records `skipped_muted_track`; `always` edges pass through; `on_success` and `if_contains:` block downstream |
| AND-join (multiple incoming edges) | All required incoming edges eligible (or `on_failure` triggered plus remaining required edges eligible or skipped) | Any unsatisfied required incoming edge without fallback trigger | Prevents premature execution before concurrent branches settle |
| `halt_all_phones: true` | Any node stops or fails fatally | Applies across all tracks in the scenario | Marks remaining tracks halted rather than running partial peer actions |
| Per-action `repeat` (2 to 50) | Previous iteration completed cleanly without halt/cancel/skip | `cancel_event`, transport failure, `global_halted`, device halt, `skipped`, `cancelled`, uncertain, or `failed` with `on_failure != "continue"` | Stops subsequent iterations on first non-continuing outcome |

## 5. `BAS-L07(a)` escalation to High

In Operation BASTION (`docs/bastion/BASTION_ASSURANCE_REVIEW.md`), `BAS-L07(a)` was originally rated Low because authored `on_failure="continue"` and outgoing `on_failure` edges intentionally took precedence over run-level `assisted` and `best_effort` handling. During Operation KEYSTONE Wave 1, `BAS-L07(a)` was **escalated to High** because checking `pol["on_failure"] != "continue" and not has_failure_fallback` prior to `best_effort_block_reason()` (`scheduler.py:1362` at baseline `6459b10`) allowed an authored fallback edge or `on_failure="continue"` to bypass hard safety refusal on `uncertain_physical_effect`, `version_drift_blocker`, `security_or_admission_blocker`, or `validation_or_missing_input`.

**Wave 2 disposition:** Remediated in Wave 2 (pending Wave 3 regression and Wave 4 independent review verification) by enforcing Rule 1 before evaluating authored `on_failure` settings or fallback edges.

## 6. `CE1` through `CE19` closure table

All 19 Operation KEYSTONE Wave 1 counter-examples executed against baseline `6459b10` and their Wave 2 dispositions (regression verified in `tests/test_keystone_policy_matrix.py`):

| ID | Baseline `6459b10` failure | Wave 2 fix and location |
| --- | --- | --- |
| `CE1` | `best_effort`, `on_failure="continue"`: compile `ValueError` (missing mandatory input) bypassed `best_effort_block_reason()` and ran downstream step `b` | `_evaluate_step_policy_outcome()` evaluates hard blockers before `on_failure` / fallback edges (`scheduler.py`) |
| `CE2` | `best_effort`, `on_failure="continue"`: compile `VersionMismatchError` bypassed `best_effort_block_reason()` and ran `b` | Same Rule 1 hard-blocker gate halts device track (`scheduler.py`) |
| `CE3` | `best_effort`, `on_failure="continue"`: `post_activity` `ForensicError` (`uncertain_physical_effect=True`) bypassed `best_effort_block_reason()` and ran `b` | Rule 1 hard-blocker gate halts track and marks `inconclusive` (`scheduler.py`) |
| `CE4` | `best_effort`, `on_failure="skip_dependents"` with `on_failure` fallback edge: compile `ValueError` bypassed `best_effort_block_reason()`, ran sibling `sib`, and killed fallback `fb` | Rule 1 halts track before fallback logic; `CE19` restricts `skip_dependents` block to non-fallback edges (`scheduler.py`, `scenario_engine.py`) |
| `CE5` | `best_effort`, `on_failure="continue"` with `on_failure` edge: `ForensicError` ran both main branch `b` and fallback `fb` | Rule 1 sets `hard_blocked_reason`, blocking both `always` and `on_failure` edges (`scheduler.py`, `scenario_engine.py`) |
| `CE6` | `best_effort`: `inconclusive` with `digest_mismatch` missed `scheduler.py` uncertain list and executed sibling `sib` | Unified `UNCERTAIN_OUTCOME_STATUSES` (all 7 statuses) imported from `intervention.py` into `scheduler.py` and `step_execution.py` |
| `CE7` | `normalize_scenario()` silently stripped `defaults["execution_policy"]` and `halt_all_phones` | Preserved validated `defaults["execution_policy"]` and `"halt_all_phones": True` (`puma_canvas/engine/models.py`) |
| `CE8` | `mode="repeat"` failed to clear `dependency_skipped` between iterations, leaving stale `skip_reason` on iteration 2 pass | Clears `dependency_skipped` and resets skip columns on `it_idx > 1` (`scheduler.py`); suppresses stale `skip_reason` on `passed` projection in `get_scenario_run()` (`scenario_engine.py`) |
| `CE9` | `strict` with `on_failure="stop"` halted only failing `phone-a`, allowing `phone-b` to proceed despite UI copy claiming immediate global stop | UI copy in `ui/modules/run-controls.js` clarified to per-phone halt (cross-device halt requires `halt_all_phones: true`, now preserved by `CE7`) |
| `CE10` | `strict` with `on_failure="continue"` ran downstream `always` step `b` | Hard blockers halt under Rule 1; eligible non-blocked failures honour authored `on_failure="continue"` by documented Rule 5 contract |
| `CE11` | `assisted` with `on_failure="continue"`: compile `ValueError` never paused for operator intervention | Rule 1 pauses for intervention under `assisted` even when `on_failure="continue"` or fallback edge is present (`scheduler.py`) |
| `CE12` | `best_effort`, `on_failure="continue"`, `repeat.count=2`: node repeated after `VersionMismatchError` | Rule 1 breaks out of repeat loops immediately on hard blockers (`scheduler.py`) |
| `CE13` | `normal_admission.describe_request()` omitted `execution_policy` / `interactive_recovery`, allowing `strict` approval consumption as `best_effort` | Binds resolved `execution_policy` into approval `material` (`puma_canvas/normal_admission.py`) |
| `CE14` | `server.py` parsed `interactive_recovery` with `bool(...)`, turning JSON string `"false"` into `True` (`assisted`) | Uses strict `intervention.parse_execution_policy_request()` returning HTTP `400` on invalid types, whitespace-only policy, or contradictory pairs (`server.py`) |
| `CE15` | `step_execution.py` left `compile_node_config()` uncaught, stranding step-through `paused` with no recorded failure | Initialised `pol = {}` and wrapped compile/exploratory policy calls to record a clean step failure (`puma_canvas/engine/step_execution.py`) |
| `CE16` | `step_execution.py` kept test `paused` on `uncertain_outcome` when `on_failure != "stop"` | Uses all 7 `UNCERTAIN_OUTCOME_STATUSES` without `on_failure == "stop"` gate; maps `outcome_unknown` to `uncertain_outcome` for `recovery.finish()` (`puma_canvas/engine/step_execution.py`) |
| `CE17` | `resume_mixed_plan()` reset `best_effort` to `strict` and reported unearned `completed` / `checks_passed` over pre-pause `inconclusive` nodes | Preserves `resumed_policy` (`scenario_engine.py`); unions `states` across all persisted `scenario_node_runs` and preserves prior `best_effort_halted_reasons` (`scheduler.py`) |
| `CE18` | `strict` with `on_failure="skip_dependents"`: compile-time `VersionMismatchError` did not halt `phone-a`, executing sibling `sib` | Rule 1 halts device track on pre-dispatch `VersionMismatchError` / `ValueError` / `PermissionError` regardless of `on_failure` (`scheduler.py`) |
| `CE19` | `_edge_is_eligible()` blocked outgoing `on_failure` fallback edges when `predecessor["on_failure"] == "skip_dependents"` | Restricted `skip_dependents` block to non-fallback edges (`edge.get("condition") != "on_failure"`) in `scenario_engine.py` (while Rule 1 still blocks fallback edges on hard blockers) |

## 7. RC7 final defect closure notes (`KEY-L02`, `KEY-L03`, `KEY-L05`, `KEY-L06`)

- **`KEY-L02` (Rule 1 classification parity):** `uncertain_physical_effect` classifies as `inconclusive` across `strict`, `assisted`, and `best_effort`. Deterministic `activity_failed` post-condition assertions continue to classify as `failed` under `strict`.
- **`KEY-L03` (Rule 2 strict defaults validation):** Empty or whitespace-only `defaults["execution_policy"]` values and non-boolean `halt_all_phones` values (when present and not `None`) raise `ValueError` in `intervention.py` and `models.py`. Omitted or `None` values preserve legacy scenarios.
- **`KEY-L05` (Site A `app_name` parity):** Site A in `puma_canvas/engine/scheduler.py` now passes `app_name=app_disp_name` to match Site B intervention context metadata.
- **`KEY-L06` (Hard-block audit preservation):** `prior_hard_blocked_reason` is preserved through manual substitution, skipping, recovery, `fitness_json`, Journal `intervention_meta`, and all export formats including JSON-LD `puma:priorHardBlockedReason`.
