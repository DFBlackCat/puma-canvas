"""Ordered execution scheduling, retaining the tested legacy ownership bridge."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from hashlib import sha256
import copy
import json
import logging
import secrets
import threading
import time
from typing import Any

import action_catalog
import workbench as wb
from .blueprint_compiler import expand_scenario_blueprints
from .intervention import (
    DEFAULT_MAX_RETRIES,
    UNCERTAIN_OUTCOME_STATUSES,
    _UNCERTAIN_STAGES,
    _UNCERTAIN_TERMINATION_REASONS,
    best_effort_block_reason,
    classify_step_failure,
)
from .validator import _topological_waves
from .recovery import prepare

_LOG = logging.getLogger(__name__)


_CONTROL_KINDS = frozenset({"group", "loop", "condition", "parallel"})
_EDGE_BLOCKED_OUTCOME_STATUSES = UNCERTAIN_OUTCOME_STATUSES | {"cancelled"}


def _is_uncertain_hard_block_state(
    block_reason: str,
    *,
    final_state: str,
    outcome_status: str,
    diag: dict[str, Any] | None,
    classification: dict[str, Any] | None,
) -> bool:
    """Return True when an uncertain_physical_effect block must persist as 'inconclusive'.

    Preserves 'failed' strictly for deterministic post-condition assertion failures
    where the activity was observed completed with no uncertain/transport/forensic flags.
    """
    if block_reason != "uncertain_physical_effect":
        return False
    diag_dict = diag if isinstance(diag, dict) else {}
    cls_dict = classification if isinstance(classification, dict) else {}
    stage = str(diag_dict.get("execution_stage") or "").strip().lower()
    is_deterministic_post_assertion = (
        str(final_state or "").strip().lower() == "failed"
        and str(outcome_status or "").strip().lower() == "activity_failed"
        and stage == "activity_observed_completed"
        and diag_dict.get("uncertain_physical_effect") is not True
        and diag_dict.get("transport_failure") is not True
        and cls_dict.get("failure_category") != "forensic_interpretation"
    )
    return not is_deterministic_post_assertion


def _evaluate_step_policy_outcome(
    *,
    node: dict[str, Any],
    diag: dict[str, Any] | None,
    error: str,
    outcome: str,
    outcome_status: str,
    state: str,
    pol: dict[str, Any],
    has_failure_fallback: bool,
    cancel_requested: bool,
    dispatched: bool = True,
    elapsed_ms: int | None = None,
    app_name: str = "",
    action_label: str = "",
    retry_count: int = 0,
    max_retries: int = DEFAULT_MAX_RETRIES,
) -> tuple[str, bool, dict[str, Any] | None]:
    """Evaluate hard safety stops BEFORE authored on_failure or fallback routing.

    Returns ``(block_reason, failure_eligible_for_policy, classification)``.
    """
    if cancel_requested:
        return "", False, None
    diag_dict = diag if isinstance(diag, dict) else {}
    stage_low = str(diag_dict.get("execution_stage") or "").strip().lower()
    term_low = str(diag_dict.get("termination_reason") or "").strip().lower()
    out_low = str(outcome_status or diag_dict.get("outcome_status") or "").strip().lower()
    has_diag_uncertainty = bool(
        diag_dict.get("uncertain_physical_effect") is True
        or diag_dict.get("transport_failure") is True
        or stage_low in _UNCERTAIN_STAGES
        or term_low in _UNCERTAIN_TERMINATION_REASONS
        or out_low in UNCERTAIN_OUTCOME_STATUSES
    )
    is_failure_or_uncertain = (
        state == "failed"
        or out_low in UNCERTAIN_OUTCOME_STATUSES
        or (state == "inconclusive" and has_diag_uncertainty)
    )
    if not is_failure_or_uncertain:
        return "", False, None
    classification = classify_step_failure(
        node=node,
        diag=diag,
        error=error,
        outcome=outcome,
        outcome_status=outcome_status,
        state=state,
        elapsed_ms=elapsed_ms,
        app_name=app_name,
        action_label=action_label,
        retry_count=retry_count,
        max_retries=max_retries,
    )
    block_reason = best_effort_block_reason(
        node=node,
        diag=diag,
        error=error,
        outcome=outcome,
        outcome_status=outcome_status,
        state=state,
        classification=classification,
        dispatched=dispatched,
    )
    if block_reason:
        return block_reason, True, classification
    eligible = (
        (state == "failed" and pol.get("on_failure") != "continue" and not has_failure_fallback)
        or (state == "inconclusive" and outcome_status in UNCERTAIN_OUTCOME_STATUSES)
    )
    return "", eligible, classification


def _required_edge_eligible(edge: dict, predecessor: dict, edge_is_eligible,
                            predecessor_completed_without_error) -> bool:
    if predecessor.get("hard_blocked_reason") or predecessor.get("best_effort_blocked_reason"):
        return False
    cond = str(edge.get("condition") or "always")
    state = str(predecessor.get("state") or "")
    out_st = str(predecessor.get("outcome_status") or "")
    if state == "skipped" and predecessor.get("muted_track") is True and cond == "always":
        return True
    if state in {"skipped", "cancelled", "pending", ""}:
        return False
    if cond == "on_success":
        return bool(predecessor_completed_without_error(predecessor) and edge_is_eligible(edge, predecessor))
    if cond.startswith("if_contains:"):
        if state == "failed":
            return False
        if state == "inconclusive" and not predecessor_completed_without_error(predecessor):
            return False
        if out_st in _EDGE_BLOCKED_OUTCOME_STATUSES:
            return False
        return bool(edge_is_eligible(edge, predecessor))
    # Default/explicit "always": block hard stop/skip_dependents failures and uncertain outcomes,
    # while preserving explicit on_failure="continue" with an "always" edge.
    if state == "failed" and predecessor.get("on_failure") in {"stop", "skip_dependents"}:
        return False
    if state == "inconclusive" and not predecessor_completed_without_error(predecessor):
        return False
    if out_st in _EDGE_BLOCKED_OUTCOME_STATUSES:
        return False
    return bool(edge_is_eligible(edge, predecessor))


def _incoming_join_satisfied(incoming: list[dict], results_snapshot: dict[str, dict],
                             edge_is_eligible, predecessor_completed_without_error) -> bool:
    """AND-join across all required incoming edges; honor explicit on_failure fallback branches."""
    if not incoming:
        return True
    failure_edges = [e for e in incoming if str(e.get("condition") or "always") == "on_failure"]
    required_edges = [e for e in incoming if str(e.get("condition") or "always") != "on_failure"]
    required_ok = all(
        _required_edge_eligible(
            e, results_snapshot.get(e["from"], {}), edge_is_eligible, predecessor_completed_without_error,
        )
        for e in required_edges
    )
    if not failure_edges:
        return required_ok
    failure_triggered = any(edge_is_eligible(e, results_snapshot.get(e["from"], {})) for e in failure_edges)
    if not required_edges:
        return failure_triggered
    if required_ok:
        return True
    if failure_triggered:
        return all(
            _required_edge_eligible(
                e, results_snapshot.get(e["from"], {}), edge_is_eligible, predecessor_completed_without_error,
            )
            or str(results_snapshot.get(e["from"], {}).get("state") or "") == "skipped"
            for e in required_edges
        )
    return False


def _execute_scenario_worker(srun_id: str, scn: dict, cancel_event: threading.Event,
                               node_executor=None, *, mode: str = "complete",
                               iterations: int = 1, selected_node_ids: list[str] | None = None,
                               fingerprint: str = "", exploratory_scope: str = "", exploratory_bindings=None,
                               devices=None, skip_live_check: bool = False,
                               confirmed_recipient_scopes=None, normal_bench_sha256="", planned_markers=None,
                               owns_worker_tickets=False, normal_plan_digest="", direct_local_run: bool = False,
                               device_snapshots: dict[str, dict] | None = None,
                               device_epochs: dict[str, str] | None = None,
                               synthetic_provenance: dict | None = None,
                               parent_scenario_run_id: str = "",
                               interactive_recovery: bool | None = None,
                               execution_policy: str | None = None) -> None:
    from scenario_engine import (
        DispatchPrevented, _ACTIVE_SCENARIO_RUNS, _REAL_PHYSICAL_NODE_EXECUTOR, _SCENARIO_LOCK,
        _admit_dispatch, _apply_exploratory_policy, _assert_admitted_recipient, _capture_recording,
        _default_node_executor, _derive_device_origin, _edge_is_eligible, _execution_summary,
        _expand_selected_node_ids, _get_device_lock, _grant_binding, _pending_reconciliations_for_devices,
        _persist_partial_evidence_on_exception, _predecessor_completed_without_error, _recording_evidence,
        _reserve_recording_attempt, _resolve_execution_channel_and_executor, _result_for_execution,
        _update_node_db, compile_node_config, evaluate_fitness, resolve_node_configuration,
        scenario_fingerprint, transport_failure,
    )
    from . import intervention as _int_mod
    effective_policy = _int_mod.resolve_execution_policy(
        execution_policy=execution_policy,
        interactive_recovery=interactive_recovery,
        scenario_defaults=scn.get("defaults") if isinstance(scn.get("defaults"), dict) else None,
    )
    interactive_recovery = effective_policy == "assisted"
    defs = action_catalog.definitions(wb.RESEARCH)
    halt_all_phones = scn.get("halt_all_phones") is True
    scn = expand_scenario_blueprints(scn)
    muted_devices = {
        str(did).strip()
        for did, ctrl in (scn.get("track_controls") or {}).items()
        if str(did).strip() and isinstance(ctrl, dict) and ctrl.get("muted")
    }
    if exploratory_scope:
        current_fingerprint = scenario_fingerprint(scn, devs=devices, defs=defs)
        binding, _ = _grant_binding(scn, current_fingerprint, mode=mode, iterations=iterations,
                                    selected_node_ids=selected_node_ids, direct_local_run=direct_local_run)
        if binding != exploratory_scope:
            raise PermissionError("The exploratory execution scope changed before acquiring dispatch authority.")
    devs = devices
    if mode == "selected" and selected_node_ids:
        sel_set = set(_expand_selected_node_ids(scn, selected_node_ids))
        active_nodes = [n for n in scn["nodes"] if n["id"] in sel_set]
        active_edges = [e for e in scn["edges"] if e["from"] in sel_set and e["to"] in sel_set]
    else:
        active_nodes = list(scn["nodes"])
        active_edges = list(scn["edges"])
    active_id_set = {n["id"] for n in active_nodes}
    excluded_nodes = [
        {
            "id": n["id"],
            "node_id": n["id"],
            "label": str(n.get("label") or n.get("action_id") or n["id"]),
            "app_id": str(n.get("app_id") or ""),
            "action_id": str(n.get("action_id") or ""),
            "device_id": str(n.get("device_id") or ""),
            "reason": "excluded_by_selection",
        }
        for n in scn["nodes"]
        if n["id"] not in active_id_set
    ]
    excluded_node_ids = [item["id"] for item in excluded_nodes]
    if normal_bench_sha256 and direct_local_run:
        raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    exec_cls, exec_fn = _resolve_execution_channel_and_executor(
        active_nodes, devs or {}, node_executor=node_executor, skip_live_check=skip_live_check,
        normal_bench_sha256=normal_bench_sha256, plan_edges=active_edges,
        normal_plan_digest=normal_plan_digest, direct_local_run=direct_local_run,
    )
    independent_reviewed_pair = False
    if normal_bench_sha256:
        from puma_canvas.normal_saved_plan import recheck_worker as current_owned_plan
        if not normal_plan_digest:
            raise PermissionError("No saved physical plan was reviewed for this worker.")
        current_owned_plan(scn["id"], scn["revision"], expected=normal_plan_digest)
        from puma_canvas.normal_bench import load_profile
        scope = load_profile(wb.DATA, project=wb.PROJECT)
        if scope["profile_sha256"] != normal_bench_sha256:
            raise PermissionError("The exact supervised bench profile changed.")
        independent_reviewed_pair = "targets" in scope
    elif direct_local_run:
        from puma_canvas.normal_saved_plan import recheck_worker as current_owned_plan
        if not normal_plan_digest:
            raise PermissionError("No saved physical plan was reviewed for this worker.")
        current_owned_plan(scn["id"], scn["revision"], expected=normal_plan_digest, direct_local_run=True)
    execution_channel = exec_cls["execution_channel"]
    if execution_channel == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
        raise PermissionError("Containment violation: synthetic execution cannot use physical runner.")
    run_scn = {**scn, "nodes": active_nodes, "edges": active_edges}
    node_map = {n["id"]: n for n in active_nodes}
    waves, _ = _topological_waves(active_nodes, active_edges)
    ordered_ids = [nid for wave in waves for nid in wave]
    order_rank = {nid: idx for idx, nid in enumerate(ordered_ids)}
    edges_to: dict[str, list[dict]] = {n["id"]: [] for n in active_nodes}
    for e in active_edges:
        edges_to[e["to"]].append(e)

    node_results: dict[str, dict] = {
        n["id"]: {"state": "pending", "outcome": "", "error": "", "run_id": ""}
        for n in active_nodes
    }
    runtime_outputs: dict[str, Any] = {}
    produced_file_receipts_by_node: dict[str, list[dict[str, Any]]] = {}
    eff_device_snapshots = copy.deepcopy(device_snapshots) if isinstance(device_snapshots, dict) else {}
    eff_device_epochs = {str(k): str(v) for k, v in (device_epochs or {}).items() if str(k) and str(v)}
    eff_syn_prov = (
        copy.deepcopy(synthetic_provenance)
        if isinstance(synthetic_provenance, dict) and synthetic_provenance.get("is_synthetic") is True
        else (
            copy.deepcopy(scn["synthetic_provenance"])
            if isinstance(scn.get("synthetic_provenance"), dict) and scn["synthetic_provenance"].get("is_synthetic") is True
            else None
        )
    )
    provenance_map: dict[str, dict] = {}
    state_lock = threading.Lock()
    imported_run_ids: list[str] = []
    attempt_history: list[dict] = []
    node_repetition_outcomes: dict[str, list[dict]] = {}
    recorded_unattempted: set[tuple[int, str]] = set()
    per_device_run_ids: dict[str, list[str]] = {}
    per_device_receipt_ids: dict[str, list[str]] = {}
    dependency_skipped: dict[str, dict[str, Any]] = {}
    intervention_node_meta: dict[str, dict[str, Any]] = {}
    best_effort_halted_reasons: dict[str, str] = {}
    total_iters = max(1, min(50, int(iterations or 1))) if mode == "repeat" else 1
    logs: list[str] = [
        f"[{wb.now()}] Starting scenario '{scn['name']}' (r{scn.get('revision', 1)}, mode={mode}, iterations={total_iters}, seed={scn['seed']})"
    ]
    global_halted = False
    global_halt_reason = ""
    device_halted: dict[str, str] = {}
    device_transport_failed: dict[str, bool] = {}
    completed_iters = 0
    recording_session_id = ""
    try:
        import session_recorder
        recording_session_id = session_recorder.bound_session("scenario_run", srun_id)
    except Exception:
        recording_session_id = ""

    def _global_transport_failed() -> bool:
        return bool(getattr(cancel_event, "transport_failed", False))

    def _append_log(message: str, device_id: str = "") -> None:
        if device_id:
            lines = message.splitlines() or [""]
            tagged = "\n".join(f"[device={device_id}] {line}" for line in lines)
        else:
            tagged = message
        with state_lock:
            logs.append(tagged)

    def _device_slot(nid: str) -> str | None:
        node = node_map[nid]
        if node["kind"] in _CONTROL_KINDS:
            return None
        did = str(node.get("device_id") or "")
        serial = str((devs or {}).get(did, {}).get("serial") or "")
        return serial or did or "unassigned"

    def _device_halt_reason_locked(did: str) -> str:
        if device_transport_failed.get(did):
            return device_halted.get(did) or "transport_failure"
        return device_halted.get(did) or ""

    def _mark_device_transport_failed(did: str, reason: str = "transport_failure") -> None:
        nonlocal global_halted, global_halt_reason
        with state_lock:
            device_transport_failed[did] = True
            device_halted.setdefault(did, reason)
            if halt_all_phones:
                global_halted = True
                if not global_halt_reason:
                    global_halt_reason = f"{reason}:{did}"
        block_dev = getattr(cancel_event, "block_device_transport", None)
        if callable(block_dev):
            block_dev(did)
        if halt_all_phones:
            block_all = getattr(cancel_event, "block_transport", None)
            if callable(block_all):
                block_all()

    def _mark_device_halted(did: str, reason: str) -> None:
        nonlocal global_halted, global_halt_reason
        with state_lock:
            device_halted.setdefault(did, reason)
            if halt_all_phones:
                global_halted = True
                if not global_halt_reason:
                    global_halt_reason = f"{reason}:{did}"

    def _capture_recording_safe(session_id: str, _log_device_id: str, **kwargs) -> None:
        rec_logs: list[str] = []
        _capture_recording(session_id, rec_logs, **kwargs)
        for msg in rec_logs:
            _append_log(msg, _log_device_id)

    def _record_rep_outcome(nid: str, entry: dict) -> None:
        with state_lock:
            node_repetition_outcomes.setdefault(nid, []).append(entry)

    def _record_unattempted(it_idx: int, seq: int, nid: str, state: str, reason: str,
                            *, stage: str = "pre_dispatch", termination_reason: str = "") -> None:
        n = node_map.get(nid)
        if not n:
            return
        did = str(n.get("device_id") or "")
        with state_lock:
            if (it_idx, nid) in recorded_unattempted:
                return
            recorded_unattempted.add((it_idx, nid))
            now_ts = wb.now()
            rep_total = max(1, int((n.get("repeat") or {}).get("count") or 1))
            out_st = "cancelled" if state == "cancelled" else "pre_activity_not_started"
            attempt_history.append({
                "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                "action_iteration": 1, "action_iteration_total": rep_total,
                "action_iteration_id": f"{nid}:iter-1",
                "attempt": 0, "state": state, "attempted": False,
                "outcome_status": out_st, "stage": stage,
                "termination_reason": termination_reason or state,
                "reason": reason,
                "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                "run_id": "", "evidence_persisted": False,
            })
        if recording_session_id:
            dev_obj = (devs or {}).get(did, {})
            dispatch_id = _reserve_recording_attempt(recording_session_id, srun_id, nid, it_idx, 0)
            rec_details = f"[Synthetic simulation] {reason}".strip() if execution_channel == "synthetic" else reason
            _capture_recording_safe(
                recording_session_id, did, occurred_at=now_ts,
                device_id=did, device_label=dev_obj.get("alias", ""),
                app_id=n.get("app_id", ""), application=n.get("label", ""),
                activity=n.get("label") or n.get("action_id") or "Action",
                details=rec_details, state=state, execution_outcome=out_st, error="",
                exit_code=None, run_id="", scenario_run_id=srun_id, node_id=nid,
                attempted=False, dispatch_id=dispatch_id,
            )
        try:
            import journal_store
            dev_obj = (devs or {}).get(did, {})
            app_id = n.get("app_id", "")
            app_meta = defs.get(app_id) if isinstance(defs, dict) else None
            app_meta = app_meta if isinstance(app_meta, dict) else {}
            act_label = n.get("label") or n.get("action_id") or "Action"
            rec_details = f"[Synthetic simulation] {reason}".strip() if execution_channel == "synthetic" else reason
            nb = (exploratory_bindings or {}).get(nid) if isinstance(exploratory_bindings, dict) else None
            nb = nb if isinstance(nb, dict) else {}
            nb_mode = str(nb.get("version_decision_mode") or "").strip()
            nb_rem = str(nb.get("remembered_exception_id") or "").strip()
            nb_scope = str(nb.get("exploratory_exception_scope") or "").strip()
            nb_pin = str(nb.get("pinned_version") or app_meta.get("version") or "").strip()
            _unatt_params = dict(n.get("inputs")) if isinstance(n.get("inputs"), dict) else {}
            if nb_pin:
                _unatt_params.setdefault("pinned_version", nb_pin)
            journal_store.record_automated_action(
                scenario_run_id=srun_id,
                run_id="",
                node_id=nid,
                attempt_index=0,
                source_key=f"snode:{srun_id}:{nid}:i{it_idx}:unatt:{seq}",
                device_id=did,
                device_label=dev_obj.get("alias", ""),
                device_epoch_id=str(eff_device_epochs.get(did) or dev_obj.get("active_epoch_id") or ""),
                **({"device_snapshot": copy.deepcopy(eff_device_snapshots[did])} if did in eff_device_snapshots else {}),
                **({"synthetic_provenance": copy.deepcopy(eff_syn_prov)} if eff_syn_prov is not None else {}),
                target_device_id=n.get("target_device_id", ""),
                scenario_id=scn.get("id", ""),
                scenario_name=scn.get("name", ""),
                scenario_revision=int(scn.get("revision") or 0),
                session_id=recording_session_id,
                app_id=app_id,
                app_name=app_meta.get("name") or n.get("label", ""),
                app_package=app_meta.get("package", ""),
                app_version="",
                action_id=n.get("action_id", ""),
                action_label=act_label,
                intended_activity=act_label,
                parameters=_unatt_params,
                started_at=now_ts,
                finished_at=now_ts,
                state=state,
                execution_outcome=out_st,
                exit_code=None,
                evidence_refs=[],
                error=rec_details,
                version_decision_mode=nb_mode,
                observation_label=str(nb.get("observation_label") or ""),
                is_os_derived=bool(nb["is_os_derived"]) if "is_os_derived" in nb else None,
                remembered_exception_id=nb_rem,
                parent_scenario_run_id=str(parent_scenario_run_id or ""),
                exploratory_exception_scope=nb_scope,
            )
        except Exception:
            pass

    def _update_node_intervention_cols(
        target_nid: str,
        *,
        skip_reason: str = "",
        skipped_by_node_id: str = "",
        intervention_id: str = "",
    ) -> None:
        try:
            from . import intervention as _int_mod
            with wb.transaction() as db:
                _int_mod.ensure_schema(db)
                db.execute(
                    """UPDATE scenario_node_runs
                          SET skip_reason = CASE WHEN ? != '' THEN ? ELSE skip_reason END,
                              skipped_by_node_id = CASE WHEN ? != '' THEN ? ELSE skipped_by_node_id END,
                              intervention_id = CASE WHEN ? != '' THEN ? ELSE intervention_id END
                        WHERE scenario_run_id = ? AND node_id = ?""",
                    (
                        skip_reason, skip_reason,
                        skipped_by_node_id, skipped_by_node_id,
                        intervention_id, intervention_id,
                        srun_id, target_nid,
                    ),
                )
        except Exception:
            pass

    def _settle_unstarted(it_idx: int, seq: int, nid: str, state: str, reason: str,
                          *, stage: str, termination_reason: str) -> None:
        did = str(node_map[nid].get("device_id") or "")
        with state_lock:
            node_results[nid]["state"] = state
        _update_node_db(srun_id, nid, did, 1, state, "", wb.now(), reason)
        _record_unattempted(it_idx, seq, nid, state, reason, stage=stage, termination_reason=termination_reason)

    def _run_one(it_idx: int, seq: int, nid: str) -> None:
        node = node_map[nid]
        did = str(node.get("device_id") or "")
        if owns_worker_tickets:
            from .continuation import enter_worker
            enter_worker(srun_id, node)
        with state_lock:
            cancel_now = cancel_event.is_set()
            global_tr_fail = _global_transport_failed()
            g_halted = global_halted
            dev_halt_reason = _device_halt_reason_locked(did)
            results_snap = {k: dict(v) for k, v in node_results.items()}
        if cancel_now or global_tr_fail or g_halted or dev_halt_reason:
            st = "cancelled" if cancel_now else "skipped"
            if cancel_now:
                term_reason = "cancelled"
                msg = "Stopped before dispatch"
            elif global_tr_fail:
                term_reason = "transport_failure"
                msg = "Skipped before dispatch"
            elif g_halted:
                term_reason = "halted"
                msg = "Skipped before dispatch"
            else:
                term_reason = "device_halted"
                msg = f"Skipped before dispatch (device halted: {dev_halt_reason})"
            _settle_unstarted(it_idx, seq, nid, st, msg, stage="pre_dispatch", termination_reason=term_reason)
            return

        incoming = edges_to.get(nid, [])
        if incoming and not _incoming_join_satisfied(
            incoming, results_snap, _edge_is_eligible, _predecessor_completed_without_error,
        ):
            _settle_unstarted(
                it_idx, seq, nid, "skipped", "Predecessor condition not met",
                stage="predecessor_gate", termination_reason="predecessor_not_met",
            )
            return

        if node["kind"] in _CONTROL_KINDS:
            with state_lock:
                node_results[nid]["state"] = "passed"
            _update_node_db(srun_id, nid, did, 1, "passed", wb.now(), wb.now(), f"Control node ({node['kind']})")
            return

        if did in muted_devices:
            now_ts = wb.now()
            skip_msg = "Skipped (phone track muted)"
            rep_total = max(1, int((node.get("repeat") or {}).get("count") or 1))
            action_iter_id = f"{nid}:iter-1"
            with state_lock:
                node_results[nid] = {
                    "state": "skipped",
                    "outcome": skip_msg,
                    "error": "",
                    "run_id": "",
                    "muted_track": True,
                    "outcome_status": "skipped_muted_track",
                }
                attempt_history.append({
                    "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                    "action_iteration": 1, "action_iteration_total": rep_total,
                    "action_iteration_id": action_iter_id,
                    "attempt": 0, "state": "skipped", "attempted": False,
                    "outcome_status": "skipped_muted_track", "stage": "pre_dispatch",
                    "termination_reason": "muted_track",
                    "muted_track": True,
                    "reason": skip_msg,
                    "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                    "run_id": "", "evidence_persisted": False,
                })
            _record_rep_outcome(nid, {
                "iteration": it_idx, "action_iteration": 1,
                "action_iteration_total": rep_total, "action_iteration_id": action_iter_id,
                "attempt": 0, "state": "skipped",
                "outcome_status": "skipped_muted_track",
                "outcome": skip_msg, "error": "", "run_id": "",
                "started_at": now_ts, "ended_at": now_ts,
                "evidence_persisted": False, "exit_code": None,
            })
            _update_node_db(srun_id, nid, did, 1, "skipped", now_ts, now_ts, skip_msg)
            try:
                import journal_store
                dev_obj = (devs or {}).get(did, {})
                app_id = node.get("app_id", "")
                app_meta = defs.get(app_id) if isinstance(defs, dict) else None
                app_meta = app_meta if isinstance(app_meta, dict) else {}
                act_label = node.get("label") or node.get("action_id") or "Action"
                journal_store.record_automated_action(
                    scenario_run_id=srun_id,
                    run_id="",
                    node_id=nid,
                    attempt_index=0,
                    source_key=f"snode:{srun_id}:{nid}:i{it_idx}:muted:{seq}",
                    device_id=did,
                    device_label=dev_obj.get("alias", ""),
                    device_epoch_id=str(eff_device_epochs.get(did) or dev_obj.get("active_epoch_id") or ""),
                    **({"device_snapshot": copy.deepcopy(eff_device_snapshots[did])} if did in eff_device_snapshots else {}),
                    **({"synthetic_provenance": copy.deepcopy(eff_syn_prov)} if eff_syn_prov is not None else {}),
                    target_device_id=node.get("target_device_id", ""),
                    scenario_id=scn.get("id", ""),
                    scenario_name=scn.get("name", ""),
                    scenario_revision=int(scn.get("revision") or 0),
                    session_id=recording_session_id,
                    app_id=app_id,
                    app_name=app_meta.get("name") or node.get("label", ""),
                    app_package=app_meta.get("package", ""),
                    app_version="",
                    action_id=node.get("action_id", ""),
                    action_label=act_label,
                    intended_activity=act_label,
                    parameters=node.get("inputs") if isinstance(node.get("inputs"), dict) else {},
                    started_at=now_ts,
                    finished_at=now_ts,
                    state="skipped",
                    execution_outcome="skipped_muted_track",
                    exit_code=None,
                    evidence_refs=[],
                    error=skip_msg,
                    parent_scenario_run_id=str(parent_scenario_run_id or ""),
                )
            except Exception:
                pass
            return

        dev = (devs or {}).get(did, {})
        serial = dev.get("serial", "")
        rconf = resolve_node_configuration(node, scn, devs, defs=defs)
        pol = rconf["policies"]
        repeat_count = max(1, min(50, int((node.get("repeat") or {}).get("count") or 1)))
        repeat_delay_ms = max(0, int((node.get("repeat") or {}).get("delay_ms") or 0))
        lock = _get_device_lock(serial or did or "unassigned")
        with lock:
            if pol["delay_before_ms"] > 0:
                cancel_event.wait(pol["delay_before_ms"] / 1000.0)
            max_att = 1 if (normal_bench_sha256 or direct_local_run) else pol["max_attempts"]
            for action_iter in range(1, repeat_count + 1):
                action_iter_id = f"{nid}:iter-{action_iter}"
                if action_iter > 1:
                    if repeat_delay_ms > 0:
                        cancel_event.wait(repeat_delay_ms / 1000.0)
                    with state_lock:
                        cancel_now = cancel_event.is_set()
                        global_tr_fail = _global_transport_failed()
                        g_halted = global_halted
                        dev_halt_reason = _device_halt_reason_locked(did)
                        prev_res = dict(node_results.get(nid) or {})
                    if cancel_now or global_tr_fail or g_halted or dev_halt_reason:
                        state = "cancelled" if cancel_now else "skipped"
                        term_reason = (
                            "cancelled" if cancel_now else
                            "transport_failure" if global_tr_fail else
                            "device_halted" if dev_halt_reason else
                            "halted"
                        )
                        now_ts = wb.now()
                        with state_lock:
                            attempt_history.append({
                                "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                                "attempt": 1, "state": state,
                                "outcome_status": "cancelled" if state == "cancelled" else "pre_activity_not_started",
                                "stage": "repeat_delay",
                                "termination_reason": term_reason,
                                "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                "run_id": "", "evidence_persisted": False,
                            })
                            if action_iter == 1 or not prev_res.get("run_id"):
                                node_results[nid]["state"] = state
                            else:
                                partial_msg = f"Completed repeat {action_iter - 1}/{repeat_count}; cancelled before repeat {action_iter}"
                                node_results[nid]["action_iteration_cancelled"] = action_iter
                                node_results[nid]["outcome"] = partial_msg
                        if action_iter == 1 or not prev_res.get("run_id"):
                            _update_node_db(srun_id, nid, did, 1, state, "", now_ts, "Stopped before dispatch")
                        else:
                            partial_msg = f"Completed repeat {action_iter - 1}/{repeat_count}; cancelled before repeat {action_iter}"
                            _update_node_db(
                                srun_id, nid, did, action_iter,
                                prev_res.get("state", "passed"), "", now_ts,
                                partial_msg, run_id=prev_res.get("run_id", ""),
                            )
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": 1, "state": state,
                            "outcome_status": "cancelled" if state == "cancelled" else "pre_activity_not_started",
                            "outcome": "Stopped before dispatch", "error": "", "run_id": "",
                            "started_at": now_ts, "ended_at": now_ts,
                            "evidence_persisted": False, "exit_code": None,
                        })
                        return
                attempt = 1
                intervention_retry_count = 0
                active_input_overrides: dict[str, Any] | None = None
                active_intervention_meta: dict[str, Any] | None = None
                active_execution_method = ""
                orig_failed_journal_id = ""
                while True:
                    with state_lock:
                        cancel_now = cancel_event.is_set()
                        global_tr_fail = _global_transport_failed()
                        g_halted = global_halted
                        dev_halt_reason = _device_halt_reason_locked(did)
                    if cancel_now or global_tr_fail or g_halted or dev_halt_reason:
                        state = "cancelled" if cancel_now else "skipped"
                        term_reason = (
                            "cancelled" if cancel_now else
                            "transport_failure" if global_tr_fail else
                            "device_halted" if dev_halt_reason else
                            "halted"
                        )
                        _settle_unstarted(
                            it_idx, seq, nid, state, "Stopped before dispatch",
                            stage="pre_dispatch", termination_reason=term_reason,
                        )
                        return
                    started_at = wb.now()
                    _update_node_db(
                        srun_id, nid, did, attempt, "running", started_at, "",
                        f"Executing iter {it_idx}/{total_iters}, action rep {action_iter}/{repeat_count}, attempt {attempt}/{max(max_att, attempt)}",
                    )
                    dispatched = False
                    receipt_id = ""
                    elapsed_ms = None
                    capture_session = recording_session_id
                    dispatch_id = ""
                    cfg = None
                    node_out = None
                    prov: dict = {}
                    step_final_state = ""
                    step_pre_promotion_state = ""
                    step_out_st = ""
                    step_outcome_msg = ""
                    step_err_msg = ""
                    step_run_id = ""
                    step_shot_path = ""
                    step_diag: dict = {}
                    step_journal_id = ""
                    step_dispatched = False
                    exec_node = node
                    if active_input_overrides:
                        exec_node = copy.deepcopy(node)
                        merged_inputs = dict(exec_node.get("inputs") or {})
                        merged_inputs.update(active_input_overrides)
                        exec_node["inputs"] = merged_inputs
                    try:
                        with state_lock:
                            out_snap = dict(runtime_outputs)
                            st_snap = {k: v["state"] for k, v in node_results.items()}
                            receipts_snap = copy.deepcopy(produced_file_receipts_by_node)
                        iter_seq = seq if repeat_count == 1 else (seq * 100 + action_iter)
                        cfg = compile_node_config(
                            exec_node, scn, devs, iter_seq,
                            runtime_outputs=out_snap, runtime_states=st_snap, strict_runtime=True,
                            produced_file_receipts=receipts_snap,
                            planned_markers=planned_markers, marker_iteration=it_idx, marker_repetition=action_iter,
                        )
                        cfg.setdefault("provenance", {})["scenario_run_id"] = srun_id
                        if parent_scenario_run_id:
                            cfg["parent_scenario_run_id"] = str(parent_scenario_run_id)
                            cfg["provenance"]["parent_scenario_run_id"] = str(parent_scenario_run_id)
                        if eff_device_epochs.get(did):
                            cfg["epoch_id"] = eff_device_epochs[did]
                        elif not cfg.get("epoch_id") and dev.get("active_epoch_id"):
                            cfg["epoch_id"] = str(dev["active_epoch_id"])
                        if normal_bench_sha256:
                            # Fresh saved facts at each owned boundary. This does not open a new session.
                            current_owned_plan(scn["id"], scn["revision"], expected=normal_plan_digest)
                            from puma_canvas.normal_bench import bind_compiled
                            bind_compiled(cfg, normal_bench_sha256, wb.DATA, wb.PROJECT)
                            if independent_reviewed_pair:
                                cfg["supervised_clock_scope"] = srun_id
                        elif direct_local_run:
                            current_owned_plan(scn["id"], scn["revision"], expected=normal_plan_digest, direct_local_run=True)
                            cfg["direct_local_run"] = True
                            cfg["appium"] = cfg.get("appium") or wb.APPIUM
                            from puma_canvas.normal_owned_dispatch import direct_quarantine_status
                            from puma_canvas.test_device_registry import require_current_pledge
                            with wb.transaction() as db:
                                require_current_pledge(db, did, serial=serial)
                                if direct_quarantine_status(
                                    wb.DATA, did, serial, db=db,
                                    scenario_run_id=srun_id, owned_plan_digest=normal_plan_digest,
                                )["quarantine_pending"]:
                                    raise PermissionError("A selected test phone needs independent cleanup review before reuse.")
                        _assert_admitted_recipient((confirmed_recipient_scopes or {}).get(nid), cfg)
                        cfg["action_iteration"] = action_iter
                        cfg["action_iteration_total"] = repeat_count
                        cfg["action_iteration_id"] = action_iter_id
                        cfg["attempt"] = attempt
                        _apply_exploratory_policy(
                            cfg, nid, exploratory_bindings or {}, enforce_pin=node_executor is None,
                            parent_scenario_run_id=str(parent_scenario_run_id or ""),
                        )
                        prov = cfg.get("provenance") or {}
                        with state_lock:
                            provenance_map[nid] = prov
                        out_name = (
                            f"{srun_id}_it{it_idx}_{nid}_a{attempt}"
                            if repeat_count == 1
                            else f"{srun_id}_it{it_idx}_{nid}_r{action_iter}_a{attempt}"
                        )
                        node_out = wb.DATA / "executions" / out_name
                        _admit_dispatch(cancel_event, device_id=did)
                        with state_lock:
                            if _device_halt_reason_locked(did) or global_halted:
                                raise DispatchPrevented("Stopped before runner dispatch.")
                        if _pending_reconciliations_for_devices({did: dev}) or (_derive_device_origin(dev) == "unknown" and not (skip_live_check and node_executor is not None)):
                            raise PermissionError(f"Execution containment blocked dispatch for device '{dev.get('alias', did)}'.")
                        node_is_syn = _derive_device_origin(dev) == "synthetic"
                        if (node_is_syn and execution_channel != "synthetic") or ((not node_is_syn) and execution_channel == "synthetic"):
                            raise PermissionError("Containment violation: node origin mismatched run execution channel.")
                        if execution_channel == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
                            raise PermissionError("Containment violation: synthetic dispatch blocked from physical runner.")
                        rec_iter = it_idx if repeat_count == 1 else (it_idx * 1000 + action_iter)
                        dispatch_id = _reserve_recording_attempt(capture_session, srun_id, nid, rec_iter, attempt)
                        if not dispatch_id:
                            capture_session = ""
                        # Commit the exact host admission before contacting any runner.
                        # Use a redacted identity snapshot; never hash actual user parameters or credentials here.
                        target_did = str(node.get("target_device_id") or "")
                        identity = [nid, did, target_did, cfg.get("id"), cfg.get("commit"), cfg.get("package"),
                                    cfg.get("version"), [step.get("action") for step in cfg.get("steps") or []],
                                    cfg.get("normal_target_profile_sha256")]
                        with wb.transaction() as db:
                            db.execute("BEGIN IMMEDIATE")
                            admission = prepare(
                                db, srun_id=srun_id, node_id=nid, iteration=it_idx, repetition=action_iter,
                                attempt=attempt, actor_device_id=did, target_device_id=target_did, admitted_at=wb.now(),
                                configuration_sha256=sha256(json.dumps(identity, separators=(",", ":")).encode()).hexdigest(),
                                execution_channel=execution_channel, sequence=seq,
                                actor_epoch_id=str(dev.get("active_epoch_id") or ""),
                                target_epoch_id=str(((devs or {}).get(target_did) or {}).get("active_epoch_id") or ""),
                                output_key=node_out.name,
                            )
                            if (normal_bench_sha256 or direct_local_run) and admission.created:
                                from puma_canvas.normal_owned_dispatch import issue as bind_owned_dispatch
                                bind_owned_dispatch(db, run_id=srun_id, scenario_id=scn["id"], revision=scn["revision"],
                                    node_id=nid, receipt_id=admission.receipt_id, digest=normal_plan_digest,
                                    config=cfg, serial=serial)
                        if not admission.created:
                            raise PermissionError("This exact attempt was already admitted. Review the saved run; no action was started.")
                        receipt_id = admission.receipt_id
                        cfg["attempt_receipt_id"] = receipt_id
                        with state_lock:
                            per_device_receipt_ids.setdefault(did, []).append(receipt_id)
                        t0 = time.monotonic()
                        dispatched = True
                        step_exec_fn = exec_fn
                        if node.get("app_id") == "synthetic":
                            if execution_channel != "synthetic" or _derive_device_origin(dev) != "synthetic":
                                raise PermissionError(
                                    f"Containment violation: synthetic action cannot run on non-synthetic device '{did}'."
                                )
                            cfg["scenario_run_id"] = srun_id
                            cfg["node_id"] = nid
                            cfg["attempt_index"] = attempt
                            cfg["device_id"] = did
                            cfg["platform"] = str(dev.get("platform") or node.get("platform") or "android").strip().lower()
                            if not cfg.get("exchange_file"):
                                _ev = (node.get("inputs") or {}).get("exchange_file") or scn.get("exchange_file")
                                if _ev:
                                    cfg["exchange_file"] = str(_ev)
                            dev_host_id = str(dev.get("host_id") or (dev.get("details") or {}).get("host_id") or "").strip()
                            if not dev_host_id:
                                try:
                                    from puma_canvas import farm_service as _fs_lookup
                                    _fd_match = next((_d for _d in _fs_lookup.list_devices() if _d.get("id") == did), None)
                                    if _fd_match and _fd_match.get("host_id"):
                                        dev_host_id = str(_fd_match["host_id"]).strip()
                                except Exception:
                                    pass
                            dev_host_id = dev_host_id or "local"
                            if node_executor is None:
                                if dev_host_id != "local":
                                    from puma_canvas import farm_service as _fs
                                    from puma_canvas.remote_client import make_remote_node_executor
                                    _host_rec = next((h for h in _fs.list_hosts() if h.get("id") == dev_host_id), None)
                                    if _host_rec is None:
                                        raise ValueError(f"Execution host '{dev_host_id}' for device '{did}' is not registered.")
                                    step_exec_fn = make_remote_node_executor(_host_rec)
                                else:
                                    from pathlib import Path as _Path
                                    from puma_canvas.remote_client import execute_local_synthetic_step
                                    _exch_val = cfg.get("exchange_file") or (node.get("inputs") or {}).get("exchange_file") or scn.get("exchange_file")
                                    _exch_path = _Path(str(_exch_val)) if _exch_val else None
                                    def step_exec_fn(_c, _s, _o, _t, _ce, _ep=_exch_path):  # noqa: E731
                                        return execute_local_synthetic_step(_c, _s, _o, _t, _ce, exchange_file=_ep)
                        completion = step_exec_fn(cfg, serial, node_out, pol["timeout_s"], cancel_event)
                        rc, out_log = completion
                        elapsed_ms = int((time.monotonic() - t0) * 1000)
                        rep_tag = f" rep={action_iter}/{repeat_count}" if repeat_count > 1 else ""
                        _append_log(f"[it={it_idx}{rep_tag} {nid}@{dev.get('alias', did)}] exit={rc}\n{out_log[-1000:]}", did)
                        if prov.get("bindings_used"):
                            _append_log(f"[provenance {nid}] {json.dumps(prov, ensure_ascii=False)}", did)
                        result = _result_for_execution(
                            node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms,
                            cancelled=cancel_event.is_set(),
                            termination_reason=getattr(completion, "termination_reason", ""),
                        )
                        run_id, shot_path = result.run_id, result.screenshot_path
                        final_state, resolution, outcome_msg = result.verdict, result.disposition, result.message
                        diag = result.diagnostics
                        if diag["transport_failure"]:
                            _mark_device_transport_failed(did, "transport_failure")
                        if run_id:
                            with state_lock:
                                imported_run_ids.append(run_id)
                                per_device_run_ids.setdefault(did, []).append(run_id)
                        step_produced_receipts: list[dict[str, Any]] = []
                        seen_rec_ids: set[str] = set()
                        for rec_item in (diag.get("produced_file_receipts") or []):
                            if isinstance(rec_item, dict) and rec_item.get("receipt_id"):
                                rid_val = str(rec_item["receipt_id"])
                                if rid_val not in seen_rec_ids:
                                    seen_rec_ids.add(rid_val)
                                    step_produced_receipts.append(dict(rec_item))
                        try:
                            from .device_file_chain import list_produced_files
                            with wb.transaction() as _df_db:
                                for rec_item in list_produced_files(_df_db, srun_id, nid):
                                    rid_val = str(rec_item.get("receipt_id") or "")
                                    if rid_val and rid_val not in seen_rec_ids:
                                        seen_rec_ids.add(rid_val)
                                        step_produced_receipts.append(rec_item)
                        except Exception:
                            pass
                        if step_produced_receipts:
                            with state_lock:
                                produced_file_receipts_by_node[nid] = list(step_produced_receipts)
                            diag["produced_file_receipts"] = list(step_produced_receipts)
                        step_consumed_verifications = [
                            dict(v) for v in (diag.get("consumed_file_verifications") or [])
                            if isinstance(v, dict) and v.get("receipt_id")
                        ]
                        out_st = resolution if final_state != "failed" else diag["outcome_status"] or resolution
                        err_msg = outcome_msg if final_state == "failed" else diag["exception_message"] if final_state == "inconclusive" else ""
                        if final_state == "passed" and result.verification_step_id:
                            with state_lock:
                                runtime_outputs[nid] = result.returned
                        if final_state == "failed" and diag.get("exception_message") and diag["exception_message"] not in err_msg:
                            err_msg = f"{err_msg} — {diag['exception_type']}: {diag['exception_message']}" if err_msg else f"{diag['exception_type']}: {diag['exception_message']}"
                        app_meta_disp = defs.get(node.get("app_id") or "") if isinstance(defs, dict) else None
                        app_disp_name = str(
                            (app_meta_disp.get("name") if isinstance(app_meta_disp, dict) else "")
                            or (cfg or {}).get("name")
                            or node.get("app_id")
                            or ""
                        )
                        has_failure_fallback = any(
                            str(e.get("condition") or "") == "on_failure"
                            for e in active_edges
                            if str(e.get("from") or "") == nid
                        )
                        site_a_block_reason, _site_a_eligible, site_a_cls = _evaluate_step_policy_outcome(
                            node=node,
                            diag=diag,
                            error=err_msg,
                            outcome=outcome_msg,
                            outcome_status=out_st,
                            state=final_state,
                            pol=pol,
                            has_failure_fallback=has_failure_fallback,
                            cancel_requested=cancel_event.is_set(),
                            dispatched=dispatched,
                            elapsed_ms=elapsed_ms,
                            app_name=app_disp_name,
                            action_label=str(node.get("label") or node.get("action_id") or nid),
                            retry_count=intervention_retry_count,
                            max_retries=_int_mod.DEFAULT_MAX_RETRIES,
                        )
                        if _is_uncertain_hard_block_state(
                            site_a_block_reason,
                            final_state=final_state,
                            outcome_status=out_st,
                            diag=diag,
                            classification=site_a_cls,
                        ):
                            step_pre_promotion_state = final_state
                            final_state = "inconclusive"
                        retry_prevented = bool(
                            site_a_block_reason == "uncertain_physical_effect"
                            or (
                                not diag.get("retry_eligible", False)
                                and (out_st in (UNCERTAIN_OUTCOME_STATUSES | {"interruption_blocked", "cancelled"})
                                     or (final_state == "failed" and diag.get("execution_stage") == "activity_observed_completed"))
                            )
                        )
                        active_prior_hb = (
                            {"prior_hard_blocked_reason": str(active_intervention_meta["prior_hard_blocked_reason"])}
                            if isinstance(active_intervention_meta, dict) and active_intervention_meta.get("prior_hard_blocked_reason")
                            else {}
                        )
                        result_entry = {
                            "state": final_state,
                            "outcome_status": out_st,
                            "retry_prevented": retry_prevented,
                            "outcome": outcome_msg,
                            "error": err_msg,
                            "run_id": run_id,
                            "diagnostics": diag,
                            "on_failure": pol["on_failure"],
                            "action_iteration": action_iter,
                            "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            **active_prior_hb,
                        }
                        with state_lock:
                            node_results[nid] = result_entry
                        will_retry = (
                            active_intervention_meta is None
                            and attempt < max_att
                            and final_state == "failed"
                            and out_st == "pre_activity_not_started"
                            and bool(diag.get("retry_eligible"))
                            and site_a_block_reason != "uncertain_physical_effect"
                        )
                        if not will_retry and effective_policy != "assisted":
                            if site_a_block_reason:
                                halt_tag = (
                                    out_st
                                    if site_a_block_reason == "uncertain_physical_effect" and out_st in UNCERTAIN_OUTCOME_STATUSES
                                    else f"node_failed ({site_a_block_reason})"
                                    if effective_policy == "strict" and final_state == "failed"
                                    else site_a_block_reason
                                )
                                _mark_device_halted(did, halt_tag)
                            elif (
                                effective_policy == "strict"
                                and final_state == "failed"
                                and pol["on_failure"] == "stop"
                            ):
                                _mark_device_halted(did, "node_failed")
                        ended_at = wb.now()
                        _update_node_db(srun_id, nid, did, attempt, final_state, started_at, ended_at,
                                        outcome_msg, err_msg, run_id, out_log[-4000:], shot_path,
                                        receipt=(receipt_id, {
                                            "disposition": "uncertain_outcome" if (out_st or final_state) == "outcome_unknown" else (out_st or final_state),
                                            "finished_at": ended_at, "run_id": run_id,
                                            "native_attempt_id": result.attempt_id if run_id else "",
                                            "runner_duration_ms": elapsed_ms, "stage": diag.get("execution_stage") or "",
                                            "termination_reason": diag.get("termination_reason") or "",
                                            "outcome_unknown": (final_state == "inconclusive" or out_st in UNCERTAIN_OUTCOME_STATUSES),
                                        }))
                        receipt_id = ""
                        att_entry = {
                            "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                            "action_iteration": action_iter, "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state, "attempted": True,
                            "outcome_status": out_st, "stage": diag["execution_stage"],
                            "termination_reason": diag["termination_reason"],
                            "started_at": started_at, "ended_at": ended_at, "exit_code": rc, "run_id": run_id,
                            "evidence_persisted": bool(run_id),
                            **(
                                {
                                    "intervention_id": str(active_intervention_meta.get("intervention_id") or ""),
                                    "intervention_kind": str(active_intervention_meta.get("intervention_kind") or ""),
                                    "intervention_operator": str(active_intervention_meta.get("operator") or ""),
                                    "intervention_note": str(active_intervention_meta.get("note") or ""),
                                    "recovery_of_node_id": str(active_intervention_meta.get("recovery_of_node_id") or nid),
                                    "operator_reported": bool(active_intervention_meta.get("operator_reported", True)),
                                    "independently_verified": bool(active_intervention_meta.get("independently_verified", False)),
                                    **active_prior_hb,
                                }
                                if isinstance(active_intervention_meta, dict) else {}
                            ),
                        }
                        with state_lock:
                            attempt_history.append(att_entry)
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state,
                            "outcome_status": out_st,
                            "outcome": outcome_msg, "error": err_msg, "run_id": run_id,
                            "started_at": started_at, "ended_at": ended_at,
                            "evidence_persisted": bool(run_id), "exit_code": rc,
                            "intended_activity": copy.deepcopy(prov.get("intended_activity")) if isinstance(prov.get("intended_activity"), dict) else None,
                            **(
                                {
                                    "intervention_id": str(active_intervention_meta.get("intervention_id") or ""),
                                    "intervention_kind": str(active_intervention_meta.get("intervention_kind") or ""),
                                    "intervention_operator": str(active_intervention_meta.get("operator") or ""),
                                    "intervention_note": str(active_intervention_meta.get("note") or ""),
                                    "recovery_of_node_id": str(active_intervention_meta.get("recovery_of_node_id") or nid),
                                    "operator_reported": bool(active_intervention_meta.get("operator_reported", True)),
                                    "independently_verified": bool(active_intervention_meta.get("independently_verified", False)),
                                    **active_prior_hb,
                                }
                                if isinstance(active_intervention_meta, dict) else {}
                            ),
                        })
                        evidence_refs, detail, app_version, supported_version = _recording_evidence(diag, shot_path, run_id)
                        for rec_item in step_produced_receipts:
                            evidence_refs.append({
                                "kind": "device_file_receipt",
                                "receipt_id": str(rec_item.get("receipt_id") or ""),
                                "device_path": str(rec_item.get("device_path") or ""),
                                "content_uri": str(rec_item.get("content_uri") or ""),
                                "sha256": str(rec_item.get("sha256") or ""),
                                "size_bytes": rec_item.get("size_bytes"),
                                "port": str(rec_item.get("port") or "output"),
                                "source": str(rec_item.get("source") or "device_produced_action"),
                                "label": f"Produced file ({rec_item.get('port') or 'output'})",
                            })
                        for ver_item in step_consumed_verifications:
                            evidence_refs.append({
                                "kind": "verified_file_binding",
                                "receipt_id": str(ver_item.get("receipt_id") or ""),
                                "producer_node_id": str(ver_item.get("producer_node_id") or ""),
                                "consumer_field": str(ver_item.get("consumer_field") or ""),
                                "sha256": str(ver_item.get("sha256") or ""),
                                "size_bytes": ver_item.get("size_bytes"),
                                "live_probe_verified": bool(ver_item.get("live_probe_verified")),
                                "label": f"Verified input ({ver_item.get('consumer_field') or ''})",
                            })
                        if execution_channel == "synthetic":
                            detail = f"[Synthetic simulation] {detail}".strip()
                        _capture_recording_safe(
                            capture_session, did,
                            occurred_at=started_at, device_id=did, device_label=dev.get("alias", ""),
                            app_id=node.get("app_id", ""), application=cfg.get("name") or node.get("label", ""),
                            app_package=cfg.get("package", ""), app_version=app_version,
                            supported_version=supported_version, activity=node.get("label") or node.get("action_id") or "Action",
                            details=detail, state=final_state, execution_outcome=out_st or outcome_msg or final_state,
                            attempted=out_st not in {"pre_activity_not_started", "transport_unavailable", "interruption_blocked", "manual_checkpoint"},
                            parameters=diag["parameters"], runner_timing=diag.get("timing"),
                            error=err_msg, exit_code=rc, run_id=run_id, scenario_run_id=srun_id,
                            node_id=nid, evidence_refs=evidence_refs,
                            attempt_id=result.attempt_id, verification_step_id=result.verification_step_id,
                            verification_subject_sha256=result.verification_subject_sha256,
                            dispatch_id=dispatch_id,
                        )
                        try:
                            import journal_store
                            _act_label = node.get("label") or node.get("action_id") or "Action"
                            _ia = prov.get("intended_activity")
                            _intended = (
                                str(_ia.get("summary") or _ia.get("compact") or "")
                                if isinstance(_ia, dict)
                                else str(_ia or "")
                            ) or _act_label
                            _rm = result.remote_meta if isinstance(result.remote_meta, dict) else {}
                            _j_params = dict(diag.get("parameters") if isinstance(diag.get("parameters"), dict) else {})
                            if _rm.get("remote_pid") is not None:
                                _j_params["remote_pid"] = _rm["remote_pid"]
                            if _rm.get("controller_pid") is not None:
                                _j_params["controller_pid"] = _rm["controller_pid"]
                            if _rm.get("host_boot_id"):
                                _j_params["host_boot_id"] = _rm["host_boot_id"]
                            if _rm.get("remote_job_id"):
                                _j_params["remote_job_id"] = _rm["remote_job_id"]
                            if _rm.get("execution_host_id") and _rm["execution_host_id"] != "local":
                                _j_params["remote_execution"] = True
                            if _rm.get("deduplicated"):
                                _j_params["deduplicated"] = True
                            _syn_prov_eff = copy.deepcopy(eff_syn_prov) if eff_syn_prov is not None else None
                            if _syn_prov_eff is None and (node.get("app_id") == "synthetic" or _rm.get("is_synthetic_simulation")):
                                _syn_prov_eff = {
                                    "is_synthetic": True,
                                    "generator": "puma_canvas.remote_node",
                                    "provenance_stage": "distributed_synthetic",
                                }
                            if node.get("app_id") == "synthetic":
                                _j_params.setdefault("channel", "farm")
                            _j_ev_refs = list(evidence_refs)
                            for _va in (_rm.get("verified_artifacts") or []):
                                if isinstance(_va, dict) and _va.get("path"):
                                    if not any(isinstance(r, dict) and r.get("path") == _va["path"] for r in _j_ev_refs):
                                        _j_ev_refs.append(dict(_va))
                            # Keep started_at & finished_at on the same clock (node clock when both exist).
                            _j_start = str(_rm.get("source_occurred_at") or started_at)
                            _j_finish = str(_rm.get("source_finished_at") or ended_at) if _rm.get("source_occurred_at") else ended_at
                            _nb = (exploratory_bindings or {}).get(nid) if isinstance(exploratory_bindings, dict) else None
                            _nb = _nb if isinstance(_nb, dict) else {}
                            _vd_mode = str(diag.get("version_decision_mode") or _nb.get("version_decision_mode") or "").strip()
                            _pin_ver = str(supported_version or cfg.get("version") or _nb.get("pinned_version") or "").strip()
                            if _pin_ver:
                                _j_params.setdefault("pinned_version", _pin_ver)
                            _obs_lbl = str(diag.get("observation_label") or _nb.get("observation_label") or "").strip()
                            _is_os_der = (
                                bool(diag["is_os_derived"])
                                if "is_os_derived" in diag
                                else (bool(_nb["is_os_derived"]) if "is_os_derived" in _nb else None)
                            )
                            _rem_id = str(diag.get("remembered_exception_id") or _nb.get("remembered_exception_id") or "").strip()
                            _par_srun = str(diag.get("parent_scenario_run_id") or parent_scenario_run_id or "").strip()
                            _exp_scope = str(
                                _nb.get("exploratory_exception_scope")
                                or ("remembered" if _rem_id else ("once" if _vd_mode == "exploratory_once" else ""))
                            ).strip()
                            _je_rec = journal_store.record_automated_action(
                                scenario_run_id=srun_id,
                                run_id=run_id,
                                node_id=nid,
                                attempt_index=attempt,
                                source_key=f"snode:{srun_id}:{nid}:i{it_idx}:r{action_iter}:a{attempt}",
                                device_id=did,
                                device_label=dev.get("alias", ""),
                                device_epoch_id=str(eff_device_epochs.get(did) or dev.get("active_epoch_id") or ""),
                                **({"device_snapshot": copy.deepcopy(eff_device_snapshots[did])} if did in eff_device_snapshots else {}),
                                **({"synthetic_provenance": _syn_prov_eff} if _syn_prov_eff is not None else {}),
                                target_device_id=node.get("target_device_id", ""),
                                scenario_id=scn.get("id", ""),
                                scenario_name=scn.get("name", ""),
                                scenario_revision=int(scn.get("revision") or 0),
                                session_id=capture_session,
                                app_id=node.get("app_id", ""),
                                app_name=cfg.get("name") or node.get("label", ""),
                                app_package=cfg.get("package", ""),
                                app_version=app_version,
                                action_id=node.get("action_id", ""),
                                action_label=_act_label,
                                intended_activity=_intended,
                                parameters=_j_params,
                                started_at=_j_start,
                                finished_at=_j_finish,
                                state=final_state,
                                execution_outcome=out_st or outcome_msg or final_state,
                                exit_code=rc,
                                evidence_refs=_j_ev_refs,
                                error=err_msg,
                                execution_host_id=str(_rm.get("execution_host_id") or ""),
                                device_platform=str(_rm.get("device_platform") or dev.get("platform") or ""),
                                correlation_id=str(_rm.get("correlation_id") or cfg.get("correlation_id") or ""),
                                source_occurred_at=str(_rm.get("source_occurred_at") or ""),
                                controller_received_at=str(_rm.get("controller_received_at") or ""),
                                source_monotonic_seq=_rm.get("source_monotonic_seq"),
                                clock_offset_ms=_rm.get("clock_offset_ms"),
                                clock_uncertainty_ms=_rm.get("clock_uncertainty_ms"),
                                payload_sha256=str(_rm.get("payload_sha256") or ""),
                                version_decision_mode=_vd_mode,
                                observation_label=_obs_lbl,
                                is_os_derived=_is_os_der,
                                remembered_exception_id=_rem_id,
                                parent_scenario_run_id=_par_srun,
                                exploratory_exception_scope=_exp_scope,
                                **({"provenance_dimensions": {"execution_method": active_execution_method}} if active_execution_method else {}),
                                **({"intervention": copy.deepcopy(active_intervention_meta)} if active_intervention_meta else {}),
                            )
                            if isinstance(_je_rec, dict) and _je_rec.get("id"):
                                step_journal_id = str(_je_rec["id"])
                        except Exception as j_exc:
                            _LOG.warning(
                                "Failed to record automated action in journal for %s/%s: %s",
                                srun_id, nid, j_exc,
                            )
                        step_final_state = final_state
                        step_out_st = out_st
                        step_outcome_msg = outcome_msg
                        step_err_msg = err_msg
                        step_run_id = run_id
                        step_shot_path = shot_path
                        step_diag = diag
                        step_dispatched = dispatched
                        if will_retry:
                            if pol["backoff_ms"] > 0:
                                cancel_event.wait(pol["backoff_ms"] / 1000.0)
                            attempt += 1
                            continue
                    except DispatchPrevented:
                        with state_lock:
                            cancel_now = cancel_event.is_set()
                            dev_halt_reason = _device_halt_reason_locked(did)
                            state = "cancelled" if cancel_now else "skipped"
                            node_results[nid]["state"] = state
                        term_reason = (
                            "cancelled" if cancel_now else
                            "device_halted" if dev_halt_reason else
                            "dispatch_prevented"
                        )
                        ended_at = wb.now()
                        _update_node_db(srun_id, nid, did, attempt, state, started_at, ended_at, "Stopped before dispatch",
                                        receipt=(receipt_id, {"disposition": "pre_activity_not_started",
                                                              "finished_at": ended_at, "stage": "dispatch_gate"})
                                        if receipt_id else None)
                        _record_unattempted(
                            it_idx, seq, nid, state, "Stopped before dispatch",
                            stage="dispatch_gate", termination_reason=term_reason,
                        )
                        break
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        if transport_failure(err_msg):
                            _mark_device_transport_failed(did, "transport_failure")
                        final_state = "inconclusive" if dispatched else "failed"
                        outcome_status = "uncertain_outcome" if dispatched else "pre_activity_not_started"
                        outcome = "Activity may have occurred. Review the device evidence." if dispatched else "Action could not start."
                        ended_at = wb.now()
                        partial_run_id = ""
                        partial_shot_path = ""
                        partial_diag: dict = {}
                        partial_att_id = ""
                        partial_step_id = ""
                        partial_subj = ""
                        if dispatched and node_out is not None:
                            try:
                                (
                                    partial_run_id,
                                    partial_shot_path,
                                    _partial_arts,
                                    partial_diag,
                                    partial_att_id,
                                    partial_step_id,
                                    partial_subj,
                                ) = _persist_partial_evidence_on_exception(
                                    node_out, node, cfg, dev, serial, prov, err_msg, started_at, ended_at,
                                )
                            except Exception as p_exc:
                                _append_log(f"[{nid}] WARNING: failed preserving partial evidence: {type(p_exc).__name__}: {p_exc}", did)
                        if partial_run_id:
                            with state_lock:
                                imported_run_ids.append(partial_run_id)
                                per_device_run_ids.setdefault(did, []).append(partial_run_id)
                        with state_lock:
                            node_results[nid] = {
                                "state": final_state, "outcome_status": outcome_status,
                                "outcome": outcome, "error": err_msg, "run_id": partial_run_id,
                                "diagnostics": partial_diag,
                                "retry_prevented": bool(dispatched),
                                "on_failure": pol["on_failure"],
                                "action_iteration": action_iter,
                                "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                            }
                        _update_node_db(
                            srun_id, nid, did, attempt, final_state, started_at, ended_at,
                            outcome, err_msg, run_id=partial_run_id, shot_path=partial_shot_path,
                            receipt=(receipt_id, {
                                "disposition": outcome_status, "finished_at": ended_at, "run_id": partial_run_id,
                                "native_attempt_id": partial_att_id if partial_run_id else "",
                                "runner_duration_ms": elapsed_ms, "stage": "dispatched" if dispatched else "compile",
                                "outcome_unknown": bool(dispatched),
                            }) if receipt_id else None,
                        )
                        receipt_id = ""
                        with state_lock:
                            attempt_history.append({
                                "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                                "attempt": attempt, "state": final_state, "attempted": bool(dispatched),
                                "outcome_status": outcome_status, "stage": "dispatched" if dispatched else "compile",
                                "started_at": started_at, "ended_at": ended_at, "exit_code": None,
                                "run_id": partial_run_id,
                                "evidence_persisted": bool(partial_run_id),
                            })
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state, "outcome_status": outcome_status,
                            "outcome": outcome, "error": err_msg, "run_id": partial_run_id,
                            "started_at": started_at, "ended_at": ended_at,
                            "evidence_persisted": bool(partial_run_id), "exit_code": None,
                            "intended_activity": copy.deepcopy(prov.get("intended_activity")) if isinstance(prov.get("intended_activity"), dict) else None,
                        })
                        _append_log(f"[{nid}] ERROR: {err_msg}", did)
                        evidence_refs, detail, app_version, supported_version = _recording_evidence(
                            partial_diag, partial_shot_path, partial_run_id,
                        )
                        if execution_channel == "synthetic":
                            detail = f"[Synthetic simulation] {detail or outcome}".strip()
                        _capture_recording_safe(
                            capture_session, did,
                            occurred_at=started_at, device_id=did, device_label=dev.get("alias", ""),
                            app_id=node.get("app_id", ""), application=(cfg or {}).get("name") or node.get("label", ""),
                            app_package=(cfg or {}).get("package", ""), app_version=app_version,
                            supported_version=supported_version,
                            activity=node.get("label") or node.get("action_id") or "Action",
                            details=detail, state=final_state, execution_outcome=outcome_status, error=err_msg,
                            exit_code=None, run_id=partial_run_id, scenario_run_id=srun_id, node_id=nid,
                            attempted=dispatched, evidence_refs=evidence_refs,
                            attempt_id=partial_att_id, verification_step_id=partial_step_id,
                            verification_subject_sha256=partial_subj,
                            dispatch_id=dispatch_id,
                        )
                        try:
                            import journal_store
                            _act_label = node.get("label") or node.get("action_id") or "Action"
                            _ia = prov.get("intended_activity")
                            _intended = (
                                str(_ia.get("summary") or _ia.get("compact") or "")
                                if isinstance(_ia, dict)
                                else str(_ia or "")
                            ) or _act_label
                            _params = dict(
                                partial_diag.get("parameters")
                                if isinstance(partial_diag.get("parameters"), dict)
                                else (node.get("inputs") if isinstance(node.get("inputs"), dict) else {})
                            )
                            _nb_err = (exploratory_bindings or {}).get(nid) if isinstance(exploratory_bindings, dict) else None
                            _nb_err = _nb_err if isinstance(_nb_err, dict) else {}
                            _pin_ver_err = str(supported_version or (cfg or {}).get("version") or _nb_err.get("pinned_version") or "").strip()
                            if _pin_ver_err:
                                _params.setdefault("pinned_version", _pin_ver_err)
                            _vd_mode_err = str(partial_diag.get("version_decision_mode") or _nb_err.get("version_decision_mode") or "").strip()
                            _rem_id_err = str(partial_diag.get("remembered_exception_id") or _nb_err.get("remembered_exception_id") or "").strip()
                            _je_err = journal_store.record_automated_action(
                                scenario_run_id=srun_id,
                                run_id=partial_run_id,
                                node_id=nid,
                                attempt_index=attempt,
                                source_key=f"snode:{srun_id}:{nid}:i{it_idx}:r{action_iter}:a{attempt}:err",
                                device_id=did,
                                device_label=dev.get("alias", ""),
                                device_epoch_id=str(eff_device_epochs.get(did) or dev.get("active_epoch_id") or ""),
                                **({"device_snapshot": copy.deepcopy(eff_device_snapshots[did])} if did in eff_device_snapshots else {}),
                                **({"synthetic_provenance": copy.deepcopy(eff_syn_prov)} if eff_syn_prov is not None else {}),
                                target_device_id=node.get("target_device_id", ""),
                                scenario_id=scn.get("id", ""),
                                scenario_name=scn.get("name", ""),
                                scenario_revision=int(scn.get("revision") or 0),
                                session_id=capture_session,
                                app_id=node.get("app_id", ""),
                                app_name=(cfg or {}).get("name") or node.get("label", ""),
                                app_package=(cfg or {}).get("package", ""),
                                app_version=app_version,
                                action_id=node.get("action_id", ""),
                                action_label=_act_label,
                                intended_activity=_intended,
                                parameters=_params,
                                started_at=started_at,
                                finished_at=ended_at,
                                state=final_state,
                                execution_outcome=outcome_status,
                                exit_code=None,
                                evidence_refs=evidence_refs,
                                error=err_msg,
                                version_decision_mode=_vd_mode_err,
                                observation_label=str(partial_diag.get("observation_label") or _nb_err.get("observation_label") or ""),
                                is_os_derived=(
                                    bool(partial_diag["is_os_derived"])
                                    if "is_os_derived" in partial_diag
                                    else (bool(_nb_err["is_os_derived"]) if "is_os_derived" in _nb_err else None)
                                ),
                                remembered_exception_id=_rem_id_err,
                                parent_scenario_run_id=str(partial_diag.get("parent_scenario_run_id") or parent_scenario_run_id or ""),
                                exploratory_exception_scope=str(
                                    _nb_err.get("exploratory_exception_scope")
                                    or ("remembered" if _rem_id_err else ("once" if _vd_mode_err == "exploratory_once" else ""))
                                ),
                                **({"provenance_dimensions": {"execution_method": active_execution_method}} if active_execution_method else {}),
                                **({"intervention": copy.deepcopy(active_intervention_meta)} if active_intervention_meta else {}),
                            )
                            if isinstance(_je_err, dict) and _je_err.get("id"):
                                step_journal_id = str(_je_err["id"])
                        except Exception as j_exc:
                            _LOG.warning(
                                "Failed to record failed automated action in journal for %s/%s: %s",
                                srun_id, nid, j_exc,
                            )
                        step_final_state = final_state
                        step_out_st = outcome_status
                        step_outcome_msg = outcome
                        step_err_msg = err_msg
                        step_run_id = partial_run_id
                        step_shot_path = partial_shot_path
                        step_diag = partial_diag
                        step_dispatched = dispatched

                    has_failure_fallback = any(
                        str(e.get("condition") or "") == "on_failure"
                        for e in active_edges
                        if str(e.get("from") or "") == nid
                    )
                    app_meta_disp = defs.get(node.get("app_id") or "") if isinstance(defs, dict) else None
                    app_disp_name = str(
                        (app_meta_disp.get("name") if isinstance(app_meta_disp, dict) else "")
                        or (cfg or {}).get("name")
                        or node.get("app_id")
                        or ""
                    )
                    node_label = str(node.get("label") or node.get("action_id") or nid)
                    block_reason, failure_eligible_for_policy, classification = _evaluate_step_policy_outcome(
                        node=node,
                        diag=step_diag,
                        error=step_err_msg,
                        outcome=step_outcome_msg,
                        outcome_status=step_out_st,
                        state=step_pre_promotion_state or step_final_state,
                        pol=pol,
                        has_failure_fallback=has_failure_fallback,
                        cancel_requested=cancel_event.is_set(),
                        dispatched=step_dispatched,
                        elapsed_ms=elapsed_ms,
                        app_name=app_disp_name,
                        action_label=node_label,
                        retry_count=intervention_retry_count,
                        max_retries=_int_mod.DEFAULT_MAX_RETRIES,
                    )

                    if block_reason and not cancel_event.is_set():
                        halt_tag = (
                            step_out_st
                            if block_reason == "uncertain_physical_effect" and step_out_st in UNCERTAIN_OUTCOME_STATUSES
                            else f"node_failed ({block_reason})"
                            if effective_policy == "strict" and step_final_state == "failed"
                            else block_reason
                        )
                        is_hard_uncertain_state = _is_uncertain_hard_block_state(
                            block_reason,
                            final_state=step_final_state,
                            outcome_status=step_out_st,
                            diag=step_diag,
                            classification=classification,
                        )
                        if effective_policy == "best_effort":
                            _mark_device_halted(did, halt_tag)
                            now_ts = wb.now()
                            blocked_msg = (
                                f"best_effort halted device track ({block_reason}): "
                                f"{step_outcome_msg or step_err_msg or 'needs review'}"
                            )
                            with state_lock:
                                best_effort_halted_reasons[nid] = block_reason
                                node_results[nid] = {
                                    **dict(node_results.get(nid) or {}),
                                    "state": "inconclusive",
                                    "outcome_status": step_out_st or "needs_review",
                                    "outcome": blocked_msg,
                                    "error": step_err_msg,
                                    "run_id": step_run_id,
                                    "diagnostics": step_diag,
                                    "best_effort_blocked_reason": block_reason,
                                    "hard_blocked_reason": block_reason,
                                    "execution_policy": "best_effort",
                                }
                                attempt_history.append({
                                    "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                    "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                    "action_iteration_id": action_iter_id,
                                    "attempt": attempt, "state": "inconclusive", "attempted": bool(step_dispatched),
                                    "outcome_status": step_out_st or "needs_review",
                                    "stage": "best_effort_blocked",
                                    "termination_reason": block_reason,
                                    "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                    "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                    "best_effort_blocked_reason": block_reason,
                                    "execution_policy": "best_effort",
                                })
                                intervention_node_meta[nid] = {
                                    "intervention_kind": "best_effort_halted",
                                    "best_effort_blocked_reason": block_reason,
                                    "execution_policy": "best_effort",
                                    "operator_reported": False,
                                    "independently_verified": False,
                                }
                            _update_node_db(
                                srun_id, nid, did, attempt, "inconclusive", started_at, now_ts,
                                blocked_msg, step_err_msg, step_run_id, shot_path=step_shot_path,
                            )
                            _append_log(f"[{nid}] best_effort refused auto-skip ({block_reason}); halted device track.", did)
                            break
                        if effective_policy == "strict":
                            _mark_device_halted(did, halt_tag)
                            hard_state = "inconclusive" if is_hard_uncertain_state else (step_final_state or "failed")
                            now_ts = wb.now()
                            with state_lock:
                                node_results[nid] = {
                                    **dict(node_results.get(nid) or {}),
                                    "state": hard_state,
                                    "outcome_status": step_out_st or hard_state,
                                    "error": step_err_msg,
                                    "run_id": step_run_id,
                                    "diagnostics": step_diag,
                                    "hard_blocked_reason": block_reason,
                                    "execution_policy": "strict",
                                }
                                if hard_state == "inconclusive" and step_final_state != "inconclusive":
                                    attempt_history.append({
                                        "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                        "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                        "action_iteration_id": action_iter_id,
                                        "attempt": attempt, "state": "inconclusive", "attempted": bool(step_dispatched),
                                        "outcome_status": step_out_st or "needs_review",
                                        "stage": "safety_blocked",
                                        "termination_reason": block_reason,
                                        "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                        "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                        "hard_blocked_reason": block_reason,
                                        "execution_policy": "strict",
                                    })
                            if hard_state == "inconclusive" and step_final_state != "inconclusive":
                                _update_node_db(
                                    srun_id, nid, did, attempt, "inconclusive", started_at, now_ts,
                                    step_outcome_msg, step_err_msg, step_run_id, shot_path=step_shot_path,
                                )
                            _append_log(f"[{nid}] Hard safety stop ({block_reason}); halted device track under strict policy.", did)
                            break
                        with state_lock:
                            node_results[nid]["hard_blocked_reason"] = block_reason

                    if effective_policy == "best_effort" and failure_eligible_for_policy:
                        if not orig_failed_journal_id and step_journal_id:
                            orig_failed_journal_id = step_journal_id
                        assert classification is not None

                        with state_lock:
                            completed_ids = {
                                k for k, v in node_results.items()
                                if k != nid and (
                                    v.get("state") == "passed"
                                    or (v.get("state") == "inconclusive" and _predecessor_completed_without_error(v))
                                )
                            }
                            already_terminal_ids = {
                                k for k, v in node_results.items()
                                if k != nid and (
                                    v.get("state") in {"failed", "skipped", "cancelled"}
                                    or k in dependency_skipped
                                )
                            }
                        blast_radius = _int_mod.compute_dependency_blast_radius(
                            run_scn,
                            nid,
                            completed_ids=completed_ids,
                            already_terminal_ids=already_terminal_ids,
                        )
                        dep_nodes = list(blast_radius.get("dependent_nodes") or [])
                        dep_ids = [str(d["node_id"]) for d in dep_nodes if isinstance(d, dict) and d.get("node_id")]
                        be_int_id = f"int-be-{secrets.token_hex(6)}"
                        skip_note = f"Automatically skipped under best_effort policy: {classification['headline']}"
                        be_journal_id = ""
                        try:
                            import journal_store
                            with wb.transaction() as jdb:
                                journal_store.ensure_schema(jdb)
                                je_be = journal_store.record_intervention_event(
                                    scenario_run_id=srun_id,
                                    node_id=nid,
                                    device_id=did,
                                    intervention_id=be_int_id,
                                    intervention_kind="best_effort_skipped",
                                    recovery_of_node_id=nid,
                                    related_entry_id=orig_failed_journal_id,
                                    operator="",
                                    note=skip_note,
                                    reason="best_effort_skipped",
                                    skip_reason="best_effort_skipped",
                                    app_id=str(node.get("app_id") or ""),
                                    app_name=app_disp_name,
                                    action_id=str(node.get("action_id") or ""),
                                    action_label=node_label,
                                    independently_verified=False,
                                    operator_reported=False,
                                    execution_policy="best_effort",
                                    source_key=f"int:{srun_id}:{be_int_id}:beskip:{nid}",
                                    db=jdb,
                                )
                                be_journal_id = str(je_be.get("id") or "") if isinstance(je_be, dict) else ""
                                for dep_node in dep_nodes:
                                    dep_nid = str(dep_node.get("node_id") or "")
                                    if not dep_nid:
                                        continue
                                    dep_app_id = str(dep_node.get("app_id") or "")
                                    dep_app_name = _int_mod._resolve_app_name(dep_app_id, defs)
                                    journal_store.record_intervention_event(
                                        scenario_run_id=srun_id,
                                        node_id=dep_nid,
                                        device_id=str(dep_node.get("device_id") or ""),
                                        intervention_id=be_int_id,
                                        intervention_kind="dependency_skipped",
                                        recovery_of_node_id=nid,
                                        related_entry_id=be_journal_id or orig_failed_journal_id,
                                        operator="",
                                        note=f"Skipped because prerequisite step '{node_label}' was auto-skipped under best_effort policy.",
                                        reason="dependency_skipped",
                                        skip_reason="dependency_skipped",
                                        skipped_by_node_id=nid,
                                        app_id=dep_app_id,
                                        app_name=dep_app_name,
                                        action_id=str(dep_node.get("action_id") or ""),
                                        action_label=str(dep_node.get("label") or dep_nid),
                                        independently_verified=False,
                                        operator_reported=False,
                                        execution_policy="best_effort",
                                        source_key=f"int:{srun_id}:{be_int_id}:depskip:{dep_nid}",
                                        db=jdb,
                                    )
                        except Exception as j_exc:
                            _LOG.warning(
                                "best_effort provenance write failed for %s/%s; halting device track: %s",
                                srun_id, nid, j_exc,
                            )
                            _mark_device_halted(did, "provenance_write_failed")
                            now_ts = wb.now()
                            with state_lock:
                                best_effort_halted_reasons[nid] = "provenance_write_failed"
                                node_results[nid] = {
                                    **dict(node_results.get(nid) or {}),
                                    "state": "inconclusive",
                                    "outcome_status": "needs_review",
                                    "outcome": f"best_effort halted because Journal provenance could not be recorded: {j_exc}",
                                    "error": step_err_msg,
                                    "run_id": step_run_id,
                                    "diagnostics": step_diag,
                                    "best_effort_blocked_reason": "provenance_write_failed",
                                    "hard_blocked_reason": "provenance_write_failed",
                                    "execution_policy": "best_effort",
                                }
                                attempt_history.append({
                                    "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                    "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                    "action_iteration_id": action_iter_id,
                                    "attempt": attempt, "state": "inconclusive", "attempted": bool(step_dispatched),
                                    "outcome_status": "needs_review",
                                    "stage": "best_effort_blocked",
                                    "termination_reason": "provenance_write_failed",
                                    "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                    "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                    "best_effort_blocked_reason": "provenance_write_failed",
                                    "hard_blocked_reason": "provenance_write_failed",
                                    "execution_policy": "best_effort",
                                })
                            _update_node_db(
                                srun_id, nid, did, attempt, "inconclusive", started_at, now_ts,
                                f"best_effort halted because Journal provenance could not be recorded: {j_exc}",
                                step_err_msg, step_run_id, shot_path=step_shot_path,
                            )
                            break

                        now_ts = wb.now()
                        with state_lock:
                            node_results[nid] = {
                                "state": "skipped",
                                "outcome_status": "best_effort_skipped",
                                "skip_reason": "best_effort_skipped",
                                "outcome": skip_note,
                                "error": step_err_msg,
                                "run_id": step_run_id,
                                "diagnostics": step_diag,
                                "on_failure": pol["on_failure"],
                                "action_iteration": action_iter,
                                "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                                "intervention_id": be_int_id,
                                "intervention_kind": "best_effort_skipped",
                                "operator_reported": False,
                                "independently_verified": False,
                                "execution_policy": "best_effort",
                            }
                            attempt_history.append({
                                "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                                "attempt": attempt, "state": "skipped", "attempted": True,
                                "outcome_status": "best_effort_skipped", "stage": "best_effort_policy",
                                "termination_reason": "best_effort_skipped",
                                "skip_reason": "best_effort_skipped",
                                "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                "intervention_id": be_int_id, "intervention_kind": "best_effort_skipped",
                                "intervention_operator": "", "intervention_note": skip_note,
                                "recovery_of_node_id": nid, "operator_reported": False,
                                "independently_verified": False,
                                "execution_policy": "best_effort",
                            })
                            intervention_node_meta[nid] = {
                                "intervention_id": be_int_id,
                                "intervention_kind": "best_effort_skipped",
                                "skip_reason": "best_effort_skipped",
                                "recovery_of_node_id": nid,
                                "intervention_operator": "",
                                "intervention_note": skip_note,
                                "operator_reported": False,
                                "independently_verified": False,
                                "execution_policy": "best_effort",
                            }
                            for dep_nid in dep_ids:
                                dep_note = f"Skipped because prerequisite step '{node_label}' was auto-skipped under best_effort policy."
                                dependency_skipped[dep_nid] = {
                                    "skipped_by_node_id": nid,
                                    "intervention_id": be_int_id,
                                    "skip_reason": "dependency_skipped",
                                    "operator": "",
                                    "note": dep_note,
                                    "operator_reported": False,
                                    "execution_policy": "best_effort",
                                }
                                intervention_node_meta[dep_nid] = {
                                    "intervention_id": be_int_id,
                                    "intervention_kind": "dependency_skipped",
                                    "skip_reason": "dependency_skipped",
                                    "skipped_by_node_id": nid,
                                    "recovery_of_node_id": nid,
                                    "intervention_operator": "",
                                    "intervention_note": dep_note,
                                    "operator_reported": False,
                                    "independently_verified": False,
                                    "execution_policy": "best_effort",
                                }
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": "skipped",
                            "outcome_status": "best_effort_skipped",
                            "skip_reason": "best_effort_skipped",
                            "outcome": skip_note, "error": step_err_msg, "run_id": step_run_id,
                            "started_at": now_ts, "ended_at": now_ts,
                            "evidence_persisted": bool(step_run_id), "exit_code": None,
                            "intervention_id": be_int_id, "intervention_kind": "best_effort_skipped",
                            "intervention_operator": "", "intervention_note": skip_note,
                            "recovery_of_node_id": nid, "operator_reported": False,
                            "independently_verified": False,
                            "execution_policy": "best_effort",
                        })
                        _update_node_db(
                            srun_id, nid, did, attempt, "skipped", started_at, now_ts,
                            skip_note, step_err_msg, step_run_id, shot_path=step_shot_path,
                        )
                        _update_node_intervention_cols(nid, skip_reason="best_effort_skipped", intervention_id=be_int_id)
                        _append_log(f"[{nid}] best_effort skipped step and {len(dep_ids)} dependent step(s); continuing independent branches.", did)
                        break

                    should_pause = effective_policy == "assisted" and failure_eligible_for_policy
                    if not should_pause:
                        break

                    if not orig_failed_journal_id and step_journal_id:
                        orig_failed_journal_id = step_journal_id

                    with state_lock:
                        completed_ids = {
                            k for k, v in node_results.items()
                            if k != nid and (
                                v.get("state") == "passed"
                                or (v.get("state") == "inconclusive" and _predecessor_completed_without_error(v))
                            )
                        }
                        already_terminal_ids = {
                            k for k, v in node_results.items()
                            if k != nid and (
                                v.get("state") in {"failed", "skipped", "cancelled"}
                                or k in dependency_skipped
                            )
                        }
                        progress_snap = {
                            "total": len(ordered_ids),
                            "completed": len(completed_ids),
                            "failed": sum(1 for v in node_results.values() if v.get("state") == "failed"),
                            "skipped": sum(1 for v in node_results.values() if v.get("state") == "skipped"),
                            "pending": sum(1 for v in node_results.values() if v.get("state") == "pending"),
                            "current_node_id": nid,
                            "current_step_index": order_rank.get(nid, 0) + 1,
                        }
                    blast_radius = _int_mod.compute_dependency_blast_radius(
                        run_scn,
                        nid,
                        completed_ids=completed_ids,
                        already_terminal_ids=already_terminal_ids,
                    )
                    param_specs = _int_mod.build_parameter_specs(node, defs=defs)
                    if classification is None:
                        classification = _int_mod.classify_step_failure(
                            node=node,
                            diag=step_diag,
                            error=step_err_msg,
                            outcome=step_outcome_msg,
                            outcome_status=step_out_st,
                            state=step_final_state,
                            elapsed_ms=elapsed_ms,
                            app_name=app_disp_name,
                            action_label=node_label,
                            retry_count=intervention_retry_count,
                            max_retries=_int_mod.DEFAULT_MAX_RETRIES,
                        )
                    with state_lock:
                        orig_hard_blocked = str((node_results.get(nid) or {}).get("hard_blocked_reason") or block_reason or "").strip()
                    prior_hb_fields = {"prior_hard_blocked_reason": orig_hard_blocked} if orig_hard_blocked else {}
                    int_rec = _int_mod.create_intervention(
                        scenario_run_id=srun_id,
                        node=node,
                        device_id=did,
                        attempt_number=attempt,
                        retry_count=intervention_retry_count,
                        max_retries=_int_mod.DEFAULT_MAX_RETRIES,
                        classification=classification,
                        screenshot_path=step_shot_path,
                        progress=progress_snap,
                        blast_radius=blast_radius,
                        parameter_specs=param_specs,
                        related_journal_entry_id=orig_failed_journal_id,
                        app_name=app_disp_name,
                        prior_hard_blocked_reason=orig_hard_blocked,
                    )
                    int_id = int_rec["intervention_id"]
                    with state_lock:
                        node_results[nid]["state"] = "awaiting_intervention"
                        node_results[nid]["intervention_id"] = int_id
                    _append_log(f"[{nid}] Paused awaiting operator intervention ({int_id}): {classification['headline']}", did)
                    try:
                        import journal_store
                        journal_store.append_environment_lifecycle_event(
                            event_type="manual_intervention",
                            run_id=srun_id,
                            device_id=did,
                            details={
                                "phase": "paused",
                                "intervention_id": int_id,
                                "node_id": nid,
                                "failure_category": classification["failure_category"],
                                "fast_missing_element": classification["fast_missing_element"],
                                "uncertain_physical_effect": classification["uncertain_physical_effect"],
                                "headline": classification["headline"],
                            },
                        )
                    except Exception:
                        pass

                    decision_payload = _int_mod.wait_for_decision(srun_id, int_id, cancel_event)
                    dec_kind = str((decision_payload or {}).get("decision") or "")
                    dec_op = str((decision_payload or {}).get("operator") or "operator")
                    dec_note = str((decision_payload or {}).get("note") or "")

                    if cancel_event.is_set() or decision_payload is None or dec_kind == "stop_run":
                        cancel_event.set()
                        stop_state = (
                            "inconclusive"
                            if _is_uncertain_hard_block_state(
                                block_reason,
                                final_state=step_final_state,
                                outcome_status=step_out_st,
                                diag=step_diag,
                                classification=classification,
                            )
                            else (step_final_state or "failed")
                        )
                        with state_lock:
                            node_results[nid]["state"] = stop_state
                            node_results[nid]["intervention_id"] = int_id
                            if block_reason:
                                node_results[nid]["hard_blocked_reason"] = block_reason
                            if orig_hard_blocked:
                                node_results[nid]["prior_hard_blocked_reason"] = orig_hard_blocked
                            intervention_node_meta[nid] = {
                                "intervention_id": int_id,
                                "intervention_kind": "stop_run",
                                "recovery_of_node_id": nid,
                                "intervention_operator": dec_op,
                                "intervention_note": dec_note,
                                "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            }
                        _update_node_db(
                            srun_id, nid, did, attempt, stop_state, started_at, wb.now(),
                            step_outcome_msg, step_err_msg, step_run_id, shot_path=step_shot_path,
                        )
                        _update_node_intervention_cols(nid, intervention_id=int_id)
                        break

                    if dec_kind == "retry_step":
                        intervention_retry_count += 1
                        attempt += 1
                        active_input_overrides = None
                        active_execution_method = "puma_behavioural"
                        active_intervention_meta = {
                            "intervention_id": int_id,
                            "intervention_kind": "retry_attempt",
                            "recovery_of_node_id": nid,
                            "related_entry_id": orig_failed_journal_id,
                            "operator": dec_op,
                            "note": dec_note,
                            "operator_reported": True,
                            "independently_verified": False,
                            **prior_hb_fields,
                        }
                        with state_lock:
                            if orig_hard_blocked:
                                node_results[nid]["prior_hard_blocked_reason"] = orig_hard_blocked
                            intervention_node_meta[nid] = {
                                "intervention_id": int_id,
                                "intervention_kind": "retry_attempt",
                                "recovery_of_node_id": nid,
                                "intervention_operator": dec_op,
                                "intervention_note": dec_note,
                                "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            }
                        _append_log(f"[{nid}] Operator chose retry_step ({intervention_retry_count}/{_int_mod.DEFAULT_MAX_RETRIES})", did)
                        continue

                    if dec_kind == "assisted_execute":
                        attempt += 1
                        active_input_overrides = dict(decision_payload.get("input_overrides") or {})
                        active_execution_method = "assisted_hybrid"
                        active_intervention_meta = {
                            "intervention_id": int_id,
                            "intervention_kind": "assisted_recovery",
                            "recovery_of_node_id": nid,
                            "related_entry_id": orig_failed_journal_id,
                            "operator": dec_op,
                            "note": dec_note,
                            "input_overrides": copy.deepcopy(active_input_overrides),
                            "operator_reported": True,
                            "independently_verified": False,
                            **prior_hb_fields,
                        }
                        with state_lock:
                            if orig_hard_blocked:
                                node_results[nid]["prior_hard_blocked_reason"] = orig_hard_blocked
                            intervention_node_meta[nid] = {
                                "intervention_id": int_id,
                                "intervention_kind": "assisted_recovery",
                                "recovery_of_node_id": nid,
                                "intervention_operator": dec_op,
                                "intervention_note": dec_note,
                                "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            }
                        _append_log(f"[{nid}] Operator chose assisted_execute (operator={dec_op})", did)
                        continue

                    if dec_kind == "manual_substitute":
                        sub_outcome = str(decision_payload.get("outcome") or "").strip().lower()
                        now_ts = wb.now()
                        if sub_outcome == "observed":
                            sub_msg = f"Manual substitution (operator-reported by {dec_op}): {dec_note}"
                            with state_lock:
                                node_results[nid] = {
                                    "state": "inconclusive",
                                    "outcome_status": "reported_result",
                                    "retry_prevented": False,
                                    "outcome": sub_msg,
                                    "error": step_err_msg,
                                    "run_id": step_run_id,
                                    "diagnostics": step_diag,
                                    "on_failure": pol["on_failure"],
                                    "action_iteration": action_iter,
                                    "action_iteration_total": repeat_count,
                                    "action_iteration_id": action_iter_id,
                                    "intervention_id": int_id,
                                    "intervention_kind": "manual_substitution",
                                    "operator_reported": True,
                                    "independently_verified": False,
                                    **prior_hb_fields,
                                }
                                attempt_history.append({
                                    "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                    "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                    "action_iteration_id": action_iter_id,
                                    "attempt": attempt, "state": "inconclusive", "attempted": True,
                                    "outcome_status": "reported_result", "stage": "manual_substitution",
                                    "termination_reason": "manual_substitution",
                                    "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                    "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                    "intervention_id": int_id, "intervention_kind": "manual_substitution",
                                    "intervention_operator": dec_op, "intervention_note": dec_note,
                                    "recovery_of_node_id": nid, "operator_reported": True,
                                    "independently_verified": False,
                                    **prior_hb_fields,
                                })
                                intervention_node_meta[nid] = {
                                    "intervention_id": int_id,
                                    "intervention_kind": "manual_substitution",
                                    "recovery_of_node_id": nid,
                                    "intervention_operator": dec_op,
                                    "intervention_note": dec_note,
                                    "operator_reported": True,
                                    "independently_verified": False,
                                    **prior_hb_fields,
                                }
                            _record_rep_outcome(nid, {
                                "iteration": it_idx, "action_iteration": action_iter,
                                "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                                "attempt": attempt, "state": "inconclusive",
                                "outcome_status": "reported_result",
                                "outcome": sub_msg, "error": step_err_msg, "run_id": step_run_id,
                                "started_at": now_ts, "ended_at": now_ts,
                                "evidence_persisted": bool(step_run_id), "exit_code": None,
                                "intervention_id": int_id, "intervention_kind": "manual_substitution",
                                "intervention_operator": dec_op, "intervention_note": dec_note,
                                "recovery_of_node_id": nid, "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            })
                            _update_node_db(
                                srun_id, nid, did, attempt, "inconclusive", started_at, now_ts,
                                sub_msg, step_err_msg, step_run_id, shot_path=step_shot_path,
                            )
                            _update_node_intervention_cols(nid, intervention_id=int_id)
                            _append_log(f"[{nid}] Operator recorded manual substitution (observed, operator-reported)", did)
                        else:
                            sub_msg = f"Manual substitution unresolved (operator-reported by {dec_op}): {dec_note}"
                            dep_ids = list(decision_payload.get("dependency_skipped_node_ids") or [])
                            with state_lock:
                                node_results[nid] = {
                                    "state": "skipped",
                                    "outcome_status": "operator_unresolved",
                                    "skip_reason": "operator_unresolved",
                                    "outcome": sub_msg,
                                    "error": step_err_msg,
                                    "run_id": step_run_id,
                                    "diagnostics": step_diag,
                                    "on_failure": pol["on_failure"],
                                    "action_iteration": action_iter,
                                    "action_iteration_total": repeat_count,
                                    "action_iteration_id": action_iter_id,
                                    "intervention_id": int_id,
                                    **prior_hb_fields,
                                }
                                attempt_history.append({
                                    "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                    "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                    "action_iteration_id": action_iter_id,
                                    "attempt": attempt, "state": "skipped", "attempted": True,
                                    "outcome_status": "operator_unresolved", "stage": "manual_substitution",
                                    "termination_reason": "operator_unresolved",
                                    "skip_reason": "operator_unresolved",
                                    "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                    "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                    "intervention_id": int_id, "intervention_kind": "manual_substitution",
                                    "intervention_operator": dec_op, "intervention_note": dec_note,
                                    "recovery_of_node_id": nid, "operator_reported": True,
                                    "independently_verified": False,
                                    **prior_hb_fields,
                                })
                                intervention_node_meta[nid] = {
                                    "intervention_id": int_id,
                                    "intervention_kind": "manual_substitution",
                                    "skip_reason": "operator_unresolved",
                                    "recovery_of_node_id": nid,
                                    "intervention_operator": dec_op,
                                    "intervention_note": dec_note,
                                    "operator_reported": True,
                                    "independently_verified": False,
                                    **prior_hb_fields,
                                }
                                for dep_nid in dep_ids:
                                    dependency_skipped[dep_nid] = {
                                        "skipped_by_node_id": nid,
                                        "intervention_id": int_id,
                                        "skip_reason": "dependency_skipped",
                                        "operator": dec_op,
                                        "note": dec_note,
                                        **prior_hb_fields,
                                    }
                                    intervention_node_meta[dep_nid] = {
                                        "intervention_id": int_id,
                                        "intervention_kind": "dependency_skipped",
                                        "skip_reason": "dependency_skipped",
                                        "skipped_by_node_id": nid,
                                        "recovery_of_node_id": nid,
                                        "intervention_operator": dec_op,
                                        "intervention_note": dec_note,
                                        "operator_reported": True,
                                        "independently_verified": False,
                                        **prior_hb_fields,
                                    }
                            _record_rep_outcome(nid, {
                                "iteration": it_idx, "action_iteration": action_iter,
                                "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                                "attempt": attempt, "state": "skipped",
                                "outcome_status": "operator_unresolved",
                                "skip_reason": "operator_unresolved",
                                "outcome": sub_msg, "error": step_err_msg, "run_id": step_run_id,
                                "started_at": now_ts, "ended_at": now_ts,
                                "evidence_persisted": bool(step_run_id), "exit_code": None,
                                "intervention_id": int_id, "intervention_kind": "manual_substitution",
                                "intervention_operator": dec_op, "intervention_note": dec_note,
                                "recovery_of_node_id": nid, "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            })
                            _update_node_db(
                                srun_id, nid, did, attempt, "skipped", started_at, now_ts,
                                sub_msg, step_err_msg, step_run_id, shot_path=step_shot_path,
                            )
                            _update_node_intervention_cols(nid, skip_reason="operator_unresolved", intervention_id=int_id)
                            _append_log(f"[{nid}] Manual substitution unresolved; {len(dep_ids)} dependent step(s) marked dependency_skipped", did)
                        break

                    if dec_kind == "skip_with_dependents":
                        now_ts = wb.now()
                        dep_ids = list(decision_payload.get("dependency_skipped_node_ids") or [])
                        sk_msg = f"Skipped by operator ({dec_op})" + (f": {dec_note}" if dec_note else "")
                        with state_lock:
                            node_results[nid] = {
                                "state": "skipped",
                                "outcome_status": "operator_skipped",
                                "skip_reason": "operator_skipped",
                                "outcome": sk_msg,
                                "error": step_err_msg,
                                "run_id": step_run_id,
                                "diagnostics": step_diag,
                                "on_failure": pol["on_failure"],
                                "action_iteration": action_iter,
                                "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                                "intervention_id": int_id,
                                **prior_hb_fields,
                            }
                            attempt_history.append({
                                "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq,
                                "action_iteration": action_iter, "action_iteration_total": repeat_count,
                                "action_iteration_id": action_iter_id,
                                "attempt": attempt, "state": "skipped", "attempted": True,
                                "outcome_status": "operator_skipped", "stage": "operator_intervention",
                                "termination_reason": "operator_skipped",
                                "skip_reason": "operator_skipped",
                                "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                "run_id": step_run_id, "evidence_persisted": bool(step_run_id),
                                "intervention_id": int_id, "intervention_kind": "operator_skipped",
                                "intervention_operator": dec_op, "intervention_note": dec_note,
                                "recovery_of_node_id": nid, "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            })
                            intervention_node_meta[nid] = {
                                "intervention_id": int_id,
                                "intervention_kind": "operator_skipped",
                                "skip_reason": "operator_skipped",
                                "recovery_of_node_id": nid,
                                "intervention_operator": dec_op,
                                "intervention_note": dec_note,
                                "operator_reported": True,
                                "independently_verified": False,
                                **prior_hb_fields,
                            }
                            for dep_nid in dep_ids:
                                dependency_skipped[dep_nid] = {
                                    "skipped_by_node_id": nid,
                                    "intervention_id": int_id,
                                    "skip_reason": "dependency_skipped",
                                    "operator": dec_op,
                                    "note": dec_note,
                                    **prior_hb_fields,
                                }
                                intervention_node_meta[dep_nid] = {
                                    "intervention_id": int_id,
                                    "intervention_kind": "dependency_skipped",
                                    "skip_reason": "dependency_skipped",
                                    "skipped_by_node_id": nid,
                                    "recovery_of_node_id": nid,
                                    "intervention_operator": dec_op,
                                    "intervention_note": dec_note,
                                    "operator_reported": True,
                                    "independently_verified": False,
                                    **prior_hb_fields,
                                }
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": "skipped",
                            "outcome_status": "operator_skipped",
                            "skip_reason": "operator_skipped",
                            "outcome": sk_msg, "error": step_err_msg, "run_id": step_run_id,
                            "started_at": now_ts, "ended_at": now_ts,
                            "evidence_persisted": bool(step_run_id), "exit_code": None,
                            "intervention_id": int_id, "intervention_kind": "operator_skipped",
                            "intervention_operator": dec_op, "intervention_note": dec_note,
                            "recovery_of_node_id": nid, "operator_reported": True,
                            "independently_verified": False,
                            **prior_hb_fields,
                        })
                        _update_node_db(
                            srun_id, nid, did, attempt, "skipped", started_at, now_ts,
                            sk_msg, step_err_msg, step_run_id, shot_path=step_shot_path,
                        )
                        _update_node_intervention_cols(nid, skip_reason="operator_skipped", intervention_id=int_id)
                        _append_log(f"[{nid}] Operator skipped failed step and {len(dep_ids)} dependent step(s)", did)
                        break

                    break
                with state_lock:
                    res_snap = dict(node_results[nid])
                    dev_stopped = bool(_device_halt_reason_locked(did))
                    g_halted = global_halted
                iter_state = res_snap.get("state", "")
                iter_out_st = res_snap.get("outcome_status", "")
                if (
                    cancel_event.is_set()
                    or _global_transport_failed()
                    or g_halted
                    or dev_stopped
                    or bool(res_snap.get("hard_blocked_reason"))
                    or iter_state in {"cancelled", "skipped"}
                    or (iter_state == "inconclusive" and not _predecessor_completed_without_error(res_snap))
                    or iter_out_st in _EDGE_BLOCKED_OUTCOME_STATUSES
                    or (iter_state == "failed" and pol["on_failure"] != "continue")
                ):
                    break
            with state_lock:
                final_res = dict(node_results[nid])
            final_st = final_res.get("state", "")
            final_out_st = final_res.get("outcome_status", "")
            if final_res.get("hard_blocked_reason"):
                _mark_device_halted(did, str(final_res["hard_blocked_reason"]))
            elif final_out_st in UNCERTAIN_OUTCOME_STATUSES:
                _mark_device_halted(did, final_out_st)
            elif final_st == "failed" and pol["on_failure"] == "stop":
                _mark_device_halted(did, "node_failed")

    seq_counter = 0
    try:
        distinct_slots = {slot for nid in ordered_ids if (slot := _device_slot(nid)) is not None}
        max_workers = max(1, min(32, len(distinct_slots) or 1))
        for it_idx in range(1, total_iters + 1):
            with state_lock:
                all_devs_halted = bool(active_nodes) and all(
                    bool(_device_halt_reason_locked(str(n.get("device_id") or "")))
                    for n in active_nodes
                )
                stop_iter = cancel_event.is_set() or _global_transport_failed() or global_halted or all_devs_halted
            if stop_iter:
                break
            completed_iters = it_idx
            if total_iters > 1:
                _append_log(f"[{wb.now()}] Iteration {it_idx}/{total_iters}")
            if it_idx > 1:
                # The node rows project the current iteration. Earlier evidence remains in attempt history.
                with wb.transaction() as db:
                    node_cols = {r[1] for r in db.execute("PRAGMA table_info(scenario_node_runs)").fetchall()}
                    if {"skip_reason", "skipped_by_node_id", "intervention_id"}.issubset(node_cols):
                        db.execute(
                            """UPDATE scenario_node_runs SET state='pending', attempt=1, started_at='', ended_at='',
                               outcome='', error='', run_id='', gtl_log='', screenshot_path='',
                               skip_reason='', skipped_by_node_id='', intervention_id=''
                               WHERE scenario_run_id=?""",
                            (srun_id,),
                        )
                    else:
                        db.execute(
                            """UPDATE scenario_node_runs SET state='pending', attempt=1, started_at='', ended_at='',
                               outcome='', error='', run_id='', gtl_log='', screenshot_path=''
                               WHERE scenario_run_id=?""",
                            (srun_id,),
                        )
            with state_lock:
                for nid in node_results:
                    node_results[nid] = {"state": "pending", "outcome": "", "error": "", "run_id": ""}
                runtime_outputs.clear()
                provenance_map.clear()
                if it_idx > 1:
                    dependency_skipped.clear()

            pending = set(ordered_ids)
            settled: set[str] = set()
            in_flight: dict[Any, tuple[str, str | None]] = {}
            busy_devices: set[str] = set()
            first_error: BaseException | None = None
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                while pending or in_flight:
                    made_progress = True
                    while made_progress and first_error is None:
                        made_progress = False
                        ready = sorted(
                            (nid for nid in pending if all(e["from"] in settled for e in edges_to[nid])),
                            key=lambda nid: order_rank[nid],
                        )
                        for nid in ready:
                            did = str(node_map[nid].get("device_id") or "")
                            with state_lock:
                                cancel_now = cancel_event.is_set()
                                global_tr_fail = _global_transport_failed()
                                g_halted = global_halted
                                dev_halt_reason = _device_halt_reason_locked(did)
                                dep_skip_info = dependency_skipped.get(nid)
                                results_snap = {k: dict(v) for k, v in node_results.items()}
                            if cancel_now:
                                seq_counter += 1
                                pending.remove(nid)
                                _settle_unstarted(
                                    it_idx, seq_counter, nid, "cancelled", "Stopped before dispatch",
                                    stage="pre_dispatch", termination_reason="cancelled",
                                )
                                settled.add(nid)
                                made_progress = True
                                continue
                            if dep_skip_info is not None:
                                seq_counter += 1
                                pending.remove(nid)
                                by_nid = str(dep_skip_info.get("skipped_by_node_id") or "")
                                by_lbl = str((node_map.get(by_nid) or {}).get("label") or by_nid)
                                dep_msg = f"Skipped because prerequisite '{by_lbl}' was skipped."
                                dep_int_id = str(dep_skip_info.get("intervention_id") or "")
                                now_ts = wb.now()
                                with state_lock:
                                    node_results[nid] = {
                                        "state": "skipped",
                                        "outcome_status": "dependency_skipped",
                                        "skip_reason": "dependency_skipped",
                                        "skipped_by_node_id": by_nid,
                                        "intervention_id": dep_int_id,
                                        "outcome": dep_msg,
                                        "error": "",
                                        "run_id": "",
                                        **({"prior_hard_blocked_reason": str(dep_skip_info["prior_hard_blocked_reason"])} if dep_skip_info.get("prior_hard_blocked_reason") else {}),
                                    }
                                    attempt_history.append({
                                        "node_id": nid, "device_id": did, "iteration": it_idx, "sequence": seq_counter,
                                        "action_iteration": 1, "action_iteration_total": max(1, int((node_map[nid].get("repeat") or {}).get("count") or 1)),
                                        "action_iteration_id": f"{nid}:iter-1",
                                        "attempt": 0, "state": "skipped", "attempted": False,
                                        "outcome_status": "dependency_skipped", "stage": "dependency_skip",
                                        "termination_reason": "dependency_skipped",
                                        "skip_reason": "dependency_skipped",
                                        "skipped_by_node_id": by_nid,
                                        "intervention_id": dep_int_id,
                                        "intervention_kind": "dependency_skipped",
                                        "intervention_operator": str(
                                            dep_skip_info.get("operator")
                                            if dep_skip_info.get("operator_reported") is False
                                            else (dep_skip_info.get("operator") or "operator")
                                        ),
                                        "intervention_note": str(dep_skip_info.get("note") or ""),
                                        "recovery_of_node_id": by_nid,
                                        "operator_reported": bool(dep_skip_info.get("operator_reported", True)),
                                        "independently_verified": False,
                                        **({"execution_policy": str(dep_skip_info["execution_policy"])} if dep_skip_info.get("execution_policy") else {}),
                                        **({"prior_hard_blocked_reason": str(dep_skip_info["prior_hard_blocked_reason"])} if dep_skip_info.get("prior_hard_blocked_reason") else {}),
                                        "reason": dep_msg,
                                        "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                                        "run_id": "", "evidence_persisted": False,
                                    })
                                _update_node_db(srun_id, nid, did, 1, "skipped", "", now_ts, dep_msg)
                                _update_node_intervention_cols(
                                    nid,
                                    skip_reason="dependency_skipped",
                                    skipped_by_node_id=by_nid,
                                    intervention_id=dep_int_id,
                                )
                                settled.add(nid)
                                made_progress = True
                                continue
                            if global_tr_fail or g_halted:
                                seq_counter += 1
                                pending.remove(nid)
                                _settle_unstarted(
                                    it_idx, seq_counter, nid, "skipped", "Halted by upstream status",
                                    stage="pre_dispatch",
                                    termination_reason="transport_failure" if global_tr_fail else "halted",
                                )
                                settled.add(nid)
                                made_progress = True
                                continue
                            if dev_halt_reason:
                                seq_counter += 1
                                pending.remove(nid)
                                _settle_unstarted(
                                    it_idx, seq_counter, nid, "skipped",
                                    f"Skipped before dispatch (device halted: {dev_halt_reason})",
                                    stage="pre_dispatch", termination_reason="device_halted",
                                )
                                settled.add(nid)
                                made_progress = True
                                continue
                            incoming = edges_to.get(nid, [])
                            if incoming and not _incoming_join_satisfied(
                                incoming, results_snap, _edge_is_eligible, _predecessor_completed_without_error,
                            ):
                                seq_counter += 1
                                pending.remove(nid)
                                _settle_unstarted(
                                    it_idx, seq_counter, nid, "skipped", "Predecessor condition not met",
                                    stage="predecessor_gate", termination_reason="predecessor_not_met",
                                )
                                settled.add(nid)
                                made_progress = True
                                continue
                            if node_map[nid]["kind"] in _CONTROL_KINDS:
                                seq_counter += 1
                                pending.remove(nid)
                                with state_lock:
                                    node_results[nid]["state"] = "passed"
                                _update_node_db(
                                    srun_id, nid, did, 1, "passed", wb.now(), wb.now(),
                                    f"Control node ({node_map[nid]['kind']})",
                                )
                                settled.add(nid)
                                made_progress = True
                                continue
                            slot = _device_slot(nid)
                            if slot is not None and slot in busy_devices:
                                continue
                            pending.remove(nid)
                            if slot is not None:
                                busy_devices.add(slot)
                            seq_counter += 1
                            fut = pool.submit(_run_one, it_idx, seq_counter, nid)
                            in_flight[fut] = (nid, slot)
                            made_progress = True
                    if first_error is not None:
                        break
                    if not in_flight:
                        break
                    done, _ = wait(list(in_flight.keys()), return_when=FIRST_COMPLETED)
                    for fut in done:
                        done_nid, done_slot = in_flight.pop(fut)
                        if done_slot is not None:
                            busy_devices.discard(done_slot)
                        settled.add(done_nid)
                        try:
                            fut.result()
                        except BaseException as exc:
                            cancel_event.set()
                            if first_error is None:
                                first_error = exc
            if first_error is not None:
                raise first_error
    finally:
        if interactive_recovery:
            try:
                from . import intervention as _int_mod
                _int_mod.wake_run_waiters(srun_id, reason="cancelled" if cancel_event.is_set() else "expired")
            except Exception:
                pass
        try:
            for nid, result in node_results.items():
                if cancel_event.is_set() and result["state"] == "pending":
                    seq_counter += 1
                    result["state"] = "cancelled"
                    _update_node_db(srun_id, nid, node_map[nid]["device_id"], 1, "cancelled", "", wb.now(), "Stopped before dispatch")
                    _record_unattempted(
                        max(1, completed_iters), seq_counter, nid, "cancelled", "Stopped before dispatch",
                        stage="pre_dispatch", termination_reason="cancelled",
                    )
            existing_fit_pre: dict[str, Any] = {}
            persisted_node_states: dict[str, str] = {}
            consumed_manual_ids: set[str] = set()
            with wb.transaction() as db:
                r_pre = db.execute(
                    "SELECT fitness_json FROM scenario_runs WHERE id=?", (srun_id,)
                ).fetchone()
                if r_pre and r_pre["fitness_json"]:
                    parsed_fit = json.loads(r_pre["fitness_json"] or "{}")
                    if isinstance(parsed_fit, dict):
                        existing_fit_pre = parsed_fit
                for nr_row in db.execute(
                    "SELECT node_id, state FROM scenario_node_runs WHERE scenario_run_id=?",
                    (srun_id,),
                ).fetchall():
                    persisted_node_states[str(nr_row["node_id"])] = str(nr_row["state"] or "")
                has_boundaries_tbl = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='canvas_manual_boundaries'"
                ).fetchone()
                if has_boundaries_tbl:
                    for b_row in db.execute(
                        "SELECT node_id FROM canvas_manual_boundaries "
                        "WHERE scenario_run_id=? AND token_consumed=1 AND state='resuming_remaining'",
                        (srun_id,),
                    ).fetchall():
                        consumed_manual_ids.add(str(b_row["node_id"]))
            merged_halted_reasons = dict(existing_fit_pre.get("best_effort_halted_reasons") or {})
            if isinstance(best_effort_halted_reasons, dict):
                merged_halted_reasons.update(best_effort_halted_reasons)
            all_node_actions = {
                str(n.get("id") or ""): str(n.get("action_id") or "")
                for n in (scn.get("nodes") or [])
                if isinstance(n, dict)
            }
            states = {nr["state"] for nr in node_results.values()}
            for p_nid, p_st in persisted_node_states.items():
                # Exclude only verified, consumed manual_checkpoint boundary rows still marked 'pending'.
                if p_nid in node_results or not p_st:
                    continue
                if (
                    p_st == "pending"
                    and p_nid in consumed_manual_ids
                    and all_node_actions.get(p_nid) == "manual_checkpoint"
                ):
                    continue
                states.add(p_st)
            latest_iter_states: dict[tuple[str, int, int], str] = {}
            for entry in attempt_history:
                ikey = (
                    str(entry.get("node_id") or ""),
                    int(entry.get("iteration") or 1),
                    int(entry.get("action_iteration") or 1),
                )
                latest_iter_states[ikey] = str(entry.get("state") or "")
            any_rep_failed = "failed" in latest_iter_states.values()
            any_rep_inconclusive = "inconclusive" in latest_iter_states.values()
            any_rep_cancelled = "cancelled" in latest_iter_states.values()
            if cancel_event.is_set() and (
                any(entry.get("outcome_status") in UNCERTAIN_OUTCOME_STATUSES for entry in attempt_history)
                or any(
                    str(result.get("state") or "") == "inconclusive"
                    and (
                        str(result.get("hard_blocked_reason") or result.get("prior_hard_blocked_reason") or "") == "uncertain_physical_effect"
                        or str((result.get("diagnostics") or {}).get("execution_stage") or "").strip().lower() in _UNCERTAIN_STAGES
                    )
                    for result in node_results.values()
                )
            ):
                overall = "completed_with_review"
            elif cancel_event.is_set() or "cancelled" in states or any_rep_cancelled:
                overall = "cancelled"
            elif merged_halted_reasons and "failed" not in states and not any_rep_failed:
                overall = "completed_with_review"
            elif "failed" in states or any_rep_failed or any(
                result.get("outcome_status") in UNCERTAIN_OUTCOME_STATUSES
                and (result.get("diagnostics") or {}).get("exception_type") == "InterruptionError"
                for result in node_results.values()
            ):
                overall = "failed"
            elif _global_transport_failed() or any(device_transport_failed.values()) or "inconclusive" in states or any_rep_inconclusive:
                overall = "completed_with_review"
            elif "skipped" in states or not states:
                # An unattempted branch is not a passed check, even when intentional.
                overall = "completed_with_review"
            elif states == {"passed"}:
                overall = "completed"
            else:
                overall = "failed"
            verif_status = (
                "needs_review" if merged_halted_reasons else
                "failed" if overall == "failed" else
                "needs_review" if overall in {"completed_with_review", "cancelled"} else
                "checks_passed"
            )
            from .evolution import _outcome_counts
            per_device_summary: dict[str, dict[str, Any]] = {}
            device_nodes: dict[str, list[str]] = {}
            for nid in [*ordered_ids, *(n["id"] for n in active_nodes if n["id"] not in order_rank)]:
                did = str(node_map[nid].get("device_id") or "")
                device_nodes.setdefault(did, []).append(nid)
            for did, nids in device_nodes.items():
                per_device_summary[did] = {
                    "device_id": did,
                    "node_ids": list(nids),
                    "outcome_counts": _outcome_counts(node_results[nid]["state"] for nid in nids if nid in node_results),
                    "transport_failed": bool(device_transport_failed.get(did)),
                    "halted_reason": str(
                        device_halted.get(did) or (global_halt_reason if global_halted else "")
                    ),
                    "run_ids": list(dict.fromkeys(per_device_run_ids.get(did, ()))),
                    "receipt_ids": list(dict.fromkeys(per_device_receipt_ids.get(did, ()))),
                }
            import rehearsal
            fitness = evaluate_fitness(run_scn, node_results) | {
                "canvas_build": wb.CANVAS_BUILD,
                "canvas_source_commit": wb.CANVAS_SOURCE_COMMIT,
                "rehearsal_fixture": rehearsal.FIXTURE if exec_fn is rehearsal.execute else "",
                "execution_mode": mode,
                "execution_channel": execution_channel,
                "is_synthetic_simulation": execution_channel == "synthetic",
                "iterations_requested": total_iters,
                "shared_transport_failed": _global_transport_failed(),
                "per_device_summary": per_device_summary,
                "stop_requested": cancel_event.is_set(),
                "iterations_completed": completed_iters,
                "selected_node_ids": list(selected_node_ids or []),
                "excluded_node_ids": excluded_node_ids,
                "excluded_nodes": excluded_nodes,
                "fingerprint": fingerprint,
                "exploratory_version_drift": bool(exploratory_scope),
                "authorised_fingerprint": fingerprint if exploratory_scope else "",
                "exploratory_scope": exploratory_scope,
                **({"parent_scenario_run_id": str(parent_scenario_run_id)} if parent_scenario_run_id else {}),
                "verification_status": verif_status,
                "unconditional_pass": False,
                "blueprint_nodes": {
                    n["id"]: n["blueprint_provenance"]
                    for n in run_scn["nodes"]
                    if isinstance(n.get("blueprint_provenance"), dict)
                },
                "node_descriptors": {
                    n["id"]: {
                        "label": str(n.get("label") or ""),
                        "app_id": str(n.get("app_id") or ""),
                        "action_id": str(n.get("action_id") or ""),
                    }
                    for n in run_scn["nodes"]
                    if isinstance(n, dict) and n.get("id")
                },
                "provenance": provenance_map,
                "recording_session_id": recording_session_id,
                "ordered_node_ids": ordered_ids,
                "attempt_history": sorted(
                    attempt_history,
                    key=lambda item: (item["iteration"], item["started_at"], item["sequence"], item.get("action_iteration", 1), item["attempt"]),
                ),
                "node_repetition_outcomes": node_repetition_outcomes,
                "node_diagnostics": {nid: result["diagnostics"] for nid, result in node_results.items()
                                     if result.get("diagnostics")},
                **({"device_snapshots": eff_device_snapshots} if eff_device_snapshots else {}),
                **({"device_epochs": eff_device_epochs} if eff_device_epochs else {}),
                **({"synthetic_provenance": eff_syn_prov} if eff_syn_prov is not None else {}),
                **({"produced_file_receipts": produced_file_receipts_by_node} if produced_file_receipts_by_node else {}),
                **({"direct_local_run": True} if direct_local_run else {}),
                "execution_policy": effective_policy,
                "interactive_recovery": bool(interactive_recovery),
                **({"best_effort_halted_reasons": merged_halted_reasons} if merged_halted_reasons else {}),
                **({"intervention_node_meta": intervention_node_meta} if intervention_node_meta else {}),
            }
            if independent_reviewed_pair:
                from .parallel_timing import compare_intervals
                fitness["parallel_timing"] = compare_intervals(srun_id, {
                    nid: (result.get("diagnostics") or {}).get("supervised_interval") for nid, result in node_results.items()
                })
            iter_note = f" ({completed_iters}/{total_iters} iters)" if total_iters > 1 else ""
            with wb.transaction() as db:
                row = db.execute(
                    "SELECT fitness_json, validation_json FROM scenario_runs WHERE id=?", (srun_id,)
                ).fetchone()
                existing_fit = json.loads(row["fitness_json"] or "{}") if row and row["fitness_json"] else {}
                if not isinstance(existing_fit, dict):
                    existing_fit = {}
                merged_fit = {**existing_fit, **fitness}
                if (
                    isinstance(existing_fit.get("synthetic_provenance"), dict)
                    and isinstance(existing_fit["synthetic_provenance"].get("device_claims"), dict)
                    and isinstance(merged_fit.get("synthetic_provenance"), dict)
                    and "device_claims" not in merged_fit["synthetic_provenance"]
                ):
                    sp_merged = dict(merged_fit["synthetic_provenance"])
                    sp_merged["device_claims"] = copy.deepcopy(existing_fit["synthetic_provenance"]["device_claims"])
                    merged_fit["synthetic_provenance"] = sp_merged
                validation = json.loads(row["validation_json"] or "{}") if row and row["validation_json"] else {}
                validation["execution_status"] = overall
                db.execute(
                    """UPDATE scenario_runs SET state=?, ended_at=?, summary=?, log_text=?, fitness_json=?, run_ids_json=?, validation_json=?
                       WHERE id=?""",
                    (overall, wb.now(),
                     _execution_summary(merged_fit["outcome_counts"]) + iter_note,
                     "\n".join(logs)[-32000:], json.dumps(merged_fit), json.dumps(imported_run_ids), json.dumps(validation), srun_id),
                )
        finally:
            with _SCENARIO_LOCK:
                _ACTIVE_SCENARIO_RUNS.pop(srun_id, None)
