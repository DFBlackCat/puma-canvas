"""Ordered execution scheduling, retaining the tested legacy ownership bridge."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import copy
import json
import threading
import time
from typing import Any

import action_catalog
import workbench as wb
from .blueprint_compiler import expand_scenario_blueprints
from .validator import _topological_waves
from .recovery import prepare


def _execute_scenario_worker(srun_id: str, scn: dict, cancel_event: threading.Event,
                              node_executor=None, *, mode: str = "complete",
                              iterations: int = 1, selected_node_ids: list[str] | None = None,
                              fingerprint: str = "", exploratory_scope: str = "", exploratory_bindings=None,
                              devices=None, skip_live_check: bool = False,
                              confirmed_recipient_scopes=None, normal_bench_sha256="", planned_markers=None,
                              owns_worker_tickets=False, normal_plan_digest="") -> None:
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
    defs = action_catalog.definitions(wb.RESEARCH)
    scn = expand_scenario_blueprints(scn)
    if exploratory_scope:
        current_fingerprint = scenario_fingerprint(scn, devs=devices, defs=defs)
        binding, _ = _grant_binding(scn, current_fingerprint, mode=mode, iterations=iterations,
                                    selected_node_ids=selected_node_ids)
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
    exec_cls, exec_fn = _resolve_execution_channel_and_executor(
        active_nodes, devs or {}, node_executor=node_executor, skip_live_check=skip_live_check,
        normal_bench_sha256=normal_bench_sha256, plan_edges=active_edges,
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
    execution_channel = exec_cls["execution_channel"]
    if execution_channel == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
        raise PermissionError("Containment violation: synthetic execution cannot use physical runner.")
    run_scn = {**scn, "nodes": active_nodes, "edges": active_edges}
    node_map = {n["id"]: n for n in active_nodes}
    waves, _ = _topological_waves(active_nodes, active_edges)
    edges_to: dict[str, list[dict]] = {n["id"]: [] for n in active_nodes}
    for e in active_edges:
        edges_to[e["to"]].append(e)

    node_results: dict[str, dict] = {
        n["id"]: {"state": "pending", "outcome": "", "error": "", "run_id": ""}
        for n in active_nodes
    }
    runtime_outputs: dict[str, Any] = {}
    provenance_map: dict[str, dict] = {}
    state_lock = threading.Lock()
    imported_run_ids: list[str] = []
    attempt_history: list[dict] = []
    node_repetition_outcomes: dict[str, list[dict]] = {}
    recorded_unattempted: set[tuple[int, str]] = set()
    total_iters = max(1, min(50, int(iterations or 1))) if mode == "repeat" else 1
    logs: list[str] = [
        f"[{wb.now()}] Starting scenario '{scn['name']}' (r{scn.get('revision', 1)}, mode={mode}, iterations={total_iters}, seed={scn['seed']})"
    ]
    halted = False
    completed_iters = 0
    recording_session_id = ""
    try:
        import session_recorder
        recording_session_id = session_recorder.bound_session("scenario_run", srun_id)
    except Exception:
        recording_session_id = ""

    def _record_rep_outcome(nid: str, entry: dict) -> None:
        with state_lock:
            node_repetition_outcomes.setdefault(nid, []).append(entry)

    def _record_unattempted(it_idx: int, seq: int, nid: str, state: str, reason: str,
                            *, stage: str = "pre_dispatch", termination_reason: str = "") -> None:
        n = node_map.get(nid)
        if not n:
            return
        with state_lock:
            if (it_idx, nid) in recorded_unattempted:
                return
            recorded_unattempted.add((it_idx, nid))
            now_ts = wb.now()
            rep_total = max(1, int((n.get("repeat") or {}).get("count") or 1))
            out_st = "cancelled" if state == "cancelled" else "pre_activity_not_started"
            attempt_history.append({
                "node_id": nid, "iteration": it_idx, "sequence": seq,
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
            dev_obj = devs.get(n.get("device_id", ""), {})
            dispatch_id = _reserve_recording_attempt(recording_session_id, srun_id, nid, it_idx, 0)
            rec_details = f"[Synthetic simulation] {reason}".strip() if execution_channel == "synthetic" else reason
            _capture_recording(
                recording_session_id, logs, occurred_at=now_ts,
                device_id=n.get("device_id", ""), device_label=dev_obj.get("alias", ""),
                app_id=n.get("app_id", ""), application=n.get("label", ""),
                activity=n.get("label") or n.get("action_id") or "Action",
                details=rec_details, state=state, execution_outcome=out_st, error="",
                exit_code=None, run_id="", scenario_run_id=srun_id, node_id=nid,
                attempted=False, dispatch_id=dispatch_id,
            )

    def _run_one(it_idx: int, seq: int, nid: str) -> None:
        nonlocal halted
        node = node_map[nid]
        if owns_worker_tickets:
            from .continuation import enter_worker
            enter_worker(srun_id, node)
        if cancel_event.is_set() or cancel_event.transport_failed or halted:
            st = "cancelled" if cancel_event.is_set() else "skipped"
            node_results[nid]["state"] = st
            _update_node_db(srun_id, nid, node["device_id"], 1, st, "", wb.now(), "Skipped")
            _record_unattempted(
                it_idx, seq, nid, st, "Skipped before dispatch",
                stage="pre_dispatch", termination_reason="cancelled" if st == "cancelled" else "halted",
            )
            return

        incoming = edges_to.get(nid, [])
        if incoming and not any(_edge_is_eligible(edge, node_results.get(edge["from"], {})) for edge in incoming):
            node_results[nid]["state"] = "skipped"
            _update_node_db(srun_id, nid, node["device_id"], 1, "skipped", "", wb.now(), "Predecessor condition not met")
            _record_unattempted(
                it_idx, seq, nid, "skipped", "Predecessor condition not met",
                stage="predecessor_gate", termination_reason="predecessor_not_met",
            )
            return

        if node["kind"] in {"group", "loop", "condition", "parallel"}:
            node_results[nid]["state"] = "passed"
            _update_node_db(srun_id, nid, node["device_id"], 1, "passed", wb.now(), wb.now(), f"Control node ({node['kind']})")
            return

        did = node["device_id"]
        dev = devs.get(did, {})
        serial = dev.get("serial", "")
        rconf = resolve_node_configuration(node, scn, devs, defs=defs)
        pol = rconf["policies"]
        repeat_count = max(1, min(50, int((node.get("repeat") or {}).get("count") or 1)))
        repeat_delay_ms = max(0, int((node.get("repeat") or {}).get("delay_ms") or 0))
        lock = _get_device_lock(serial or did or "unassigned")
        with lock:
            if pol["delay_before_ms"] > 0:
                cancel_event.wait(pol["delay_before_ms"] / 1000.0)
            max_att = 1 if normal_bench_sha256 else pol["max_attempts"]
            for action_iter in range(1, repeat_count + 1):
                action_iter_id = f"{nid}:iter-{action_iter}"
                if action_iter > 1:
                    if repeat_delay_ms > 0:
                        cancel_event.wait(repeat_delay_ms / 1000.0)
                    if cancel_event.is_set() or cancel_event.transport_failed:
                        state = "cancelled" if cancel_event.is_set() else "skipped"
                        prev_res = dict(node_results.get(nid) or {})
                        attempt_history.append({
                            "node_id": nid, "iteration": it_idx, "sequence": seq,
                            "action_iteration": action_iter, "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            "attempt": 1, "state": state,
                            "outcome_status": "cancelled" if state == "cancelled" else "pre_activity_not_started",
                            "stage": "repeat_delay",
                            "termination_reason": "cancelled" if state == "cancelled" else "transport_failure",
                            "started_at": wb.now(), "ended_at": wb.now(), "exit_code": None,
                            "run_id": "", "evidence_persisted": False,
                        })
                        if action_iter == 1 or not prev_res.get("run_id"):
                            node_results[nid]["state"] = state
                            _update_node_db(srun_id, nid, did, 1, state, "", wb.now(), "Stopped before dispatch")
                        else:
                            partial_msg = f"Completed repeat {action_iter - 1}/{repeat_count}; cancelled before repeat {action_iter}"
                            node_results[nid]["action_iteration_cancelled"] = action_iter
                            node_results[nid]["outcome"] = partial_msg
                            _update_node_db(
                                srun_id, nid, did, action_iter,
                                prev_res.get("state", "passed"), "", wb.now(),
                                partial_msg, run_id=prev_res.get("run_id", ""),
                            )
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": 1, "state": state,
                            "outcome_status": "cancelled" if state == "cancelled" else "pre_activity_not_started",
                            "outcome": "Stopped before dispatch", "error": "", "run_id": "",
                            "started_at": wb.now(), "ended_at": wb.now(),
                            "evidence_persisted": False, "exit_code": None,
                        })
                        return
                for attempt in range(1, max_att + 1):
                    if cancel_event.is_set() or cancel_event.transport_failed:
                        state = "cancelled" if cancel_event.is_set() else "skipped"
                        node_results[nid]["state"] = state
                        _update_node_db(srun_id, nid, did, attempt, state, "", wb.now(), "Stopped before dispatch")
                        _record_unattempted(
                            it_idx, seq, nid, state, "Stopped before dispatch",
                            stage="pre_dispatch", termination_reason="cancelled" if state == "cancelled" else "transport_failure",
                        )
                        return
                    started_at = wb.now()
                    _update_node_db(
                        srun_id, nid, did, attempt, "running", started_at, "",
                        f"Executing iter {it_idx}/{total_iters}, action rep {action_iter}/{repeat_count}, attempt {attempt}/{max_att}",
                    )
                    dispatched = False
                    receipt_id = ""
                    elapsed_ms = None
                    capture_session = recording_session_id
                    dispatch_id = ""
                    cfg = None
                    node_out = None
                    prov: dict = {}
                    try:
                        with state_lock:
                            out_snap = dict(runtime_outputs)
                            st_snap = {k: v["state"] for k, v in node_results.items()}
                        iter_seq = seq if repeat_count == 1 else (seq * 100 + action_iter)
                        cfg = compile_node_config(
                            node, scn, devs, iter_seq,
                            runtime_outputs=out_snap, runtime_states=st_snap, strict_runtime=True,
                            planned_markers=planned_markers, marker_iteration=it_idx, marker_repetition=action_iter,
                        )
                        if normal_bench_sha256:
                            # Fresh saved facts at each owned boundary. This does not open a new session.
                            current_owned_plan(scn["id"], scn["revision"], expected=normal_plan_digest)
                            from puma_canvas.normal_bench import bind_compiled
                            bind_compiled(cfg, normal_bench_sha256, wb.DATA, wb.PROJECT)
                            if independent_reviewed_pair:
                                cfg["supervised_clock_scope"] = srun_id
                        _assert_admitted_recipient((confirmed_recipient_scopes or {}).get(nid), cfg)
                        cfg["action_iteration"] = action_iter
                        cfg["action_iteration_total"] = repeat_count
                        cfg["action_iteration_id"] = action_iter_id
                        cfg["attempt"] = attempt
                        _apply_exploratory_policy(cfg, nid, exploratory_bindings or {}, enforce_pin=node_executor is None)
                        prov = cfg.get("provenance") or {}
                        with state_lock:
                            provenance_map[nid] = prov
                        out_name = (
                            f"{srun_id}_it{it_idx}_{nid}_a{attempt}"
                            if repeat_count == 1
                            else f"{srun_id}_it{it_idx}_{nid}_r{action_iter}_a{attempt}"
                        )
                        node_out = wb.DATA / "executions" / out_name
                        _admit_dispatch(cancel_event)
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
                                target_epoch_id=str((devs.get(target_did) or {}).get("active_epoch_id") or ""),
                                output_key=node_out.name,
                            )
                            if normal_bench_sha256 and admission.created:
                                from puma_canvas.normal_owned_dispatch import issue as bind_owned_dispatch
                                bind_owned_dispatch(db, run_id=srun_id, scenario_id=scn["id"], revision=scn["revision"],
                                    node_id=nid, receipt_id=admission.receipt_id, digest=normal_plan_digest,
                                    config=cfg, serial=serial)
                        if not admission.created:
                            raise PermissionError("This exact attempt was already admitted. Review the saved run; no action was started.")
                        receipt_id = admission.receipt_id
                        t0 = time.monotonic()
                        dispatched = True
                        completion = exec_fn(cfg, serial, node_out, pol["timeout_s"], cancel_event)
                        rc, out_log = completion
                        elapsed_ms = int((time.monotonic() - t0) * 1000)
                        rep_tag = f" rep={action_iter}/{repeat_count}" if repeat_count > 1 else ""
                        logs.append(f"[it={it_idx}{rep_tag} {nid}@{dev.get('alias', did)}] exit={rc}\n{out_log[-1000:]}")
                        if prov.get("bindings_used"):
                            logs.append(f"[provenance {nid}] {json.dumps(prov, ensure_ascii=False)}")
                        result = _result_for_execution(
                            node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms,
                            cancelled=cancel_event.is_set(),
                            termination_reason=getattr(completion, "termination_reason", ""),
                        )
                        run_id, shot_path = result.run_id, result.screenshot_path
                        final_state, resolution, outcome_msg = result.verdict, result.disposition, result.message
                        diag = result.diagnostics
                        if diag["transport_failure"]:
                            if not independent_reviewed_pair:
                                cancel_event.block_transport()
                        if run_id:
                            imported_run_ids.append(run_id)
                        out_st = resolution if final_state != "failed" else diag["outcome_status"] or resolution
                        err_msg = outcome_msg if final_state == "failed" else diag["exception_message"] if final_state == "inconclusive" else ""
                        if final_state == "passed" and result.verification_step_id:
                            with state_lock:
                                runtime_outputs[nid] = result.returned
                        if final_state == "failed" and diag.get("exception_message") and diag["exception_message"] not in err_msg:
                            err_msg = f"{err_msg} — {diag['exception_type']}: {diag['exception_message']}" if err_msg else f"{diag['exception_type']}: {diag['exception_message']}"
                        retry_prevented = bool(
                            not diag.get("retry_eligible", False)
                            and (out_st in {"uncertain_outcome", "partial_completion", "interruption_blocked", "cancelled"}
                                 or (final_state == "failed" and diag.get("execution_stage") == "activity_observed_completed"))
                        )
                        node_results[nid] = {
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
                        }
                        ended_at = wb.now()
                        _update_node_db(srun_id, nid, did, attempt, final_state, started_at, ended_at,
                                        outcome_msg, err_msg, run_id, out_log[-4000:], shot_path,
                                        receipt=(receipt_id, {
                                            "disposition": out_st or final_state,
                                            "finished_at": ended_at, "run_id": run_id,
                                            "native_attempt_id": result.attempt_id if run_id else "",
                                            "runner_duration_ms": elapsed_ms, "stage": diag.get("execution_stage") or "",
                                            "termination_reason": diag.get("termination_reason") or "",
                                            "outcome_unknown": final_state == "inconclusive",
                                        }))
                        receipt_id = ""
                        att_entry = {
                            "node_id": nid, "iteration": it_idx, "sequence": seq,
                            "action_iteration": action_iter, "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state, "attempted": True,
                            "outcome_status": node_results[nid]["outcome_status"], "stage": diag["execution_stage"],
                            "termination_reason": diag["termination_reason"],
                            "started_at": started_at, "ended_at": ended_at, "exit_code": rc, "run_id": run_id,
                            "evidence_persisted": bool(run_id),
                        }
                        attempt_history.append(att_entry)
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state,
                            "outcome_status": node_results[nid]["outcome_status"],
                            "outcome": outcome_msg, "error": err_msg, "run_id": run_id,
                            "started_at": started_at, "ended_at": ended_at,
                            "evidence_persisted": bool(run_id), "exit_code": rc,
                            "intended_activity": copy.deepcopy(prov.get("intended_activity")) if isinstance(prov.get("intended_activity"), dict) else None,
                        })
                        evidence_refs, detail, app_version, supported_version = _recording_evidence(diag, shot_path, run_id)
                        if execution_channel == "synthetic":
                            detail = f"[Synthetic simulation] {detail}".strip()
                        _capture_recording(
                            capture_session, logs,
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
                        if final_state != "failed" or out_st != "pre_activity_not_started" or not diag.get("retry_eligible"):
                            break
                        if attempt < max_att and pol["backoff_ms"] > 0:
                            cancel_event.wait(pol["backoff_ms"] / 1000.0)
                    except DispatchPrevented:
                        state = "cancelled" if cancel_event.is_set() else "skipped"
                        node_results[nid]["state"] = state
                        ended_at = wb.now()
                        _update_node_db(srun_id, nid, did, attempt, state, started_at, ended_at, "Stopped before dispatch",
                                        receipt=(receipt_id, {"disposition": "pre_activity_not_started",
                                                              "finished_at": ended_at, "stage": "dispatch_gate"})
                                        if receipt_id else None)
                        _record_unattempted(
                            it_idx, seq, nid, state, "Stopped before dispatch",
                            stage="dispatch_gate", termination_reason="cancelled" if state == "cancelled" else "dispatch_prevented",
                        )
                        break
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        if transport_failure(err_msg):
                            if not independent_reviewed_pair:
                                cancel_event.block_transport()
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
                                logs.append(f"[{nid}] WARNING: failed preserving partial evidence: {type(p_exc).__name__}: {p_exc}")
                        if partial_run_id:
                            imported_run_ids.append(partial_run_id)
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
                        attempt_history.append({
                            "node_id": nid, "iteration": it_idx, "sequence": seq,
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
                        logs.append(f"[{nid}] ERROR: {err_msg}")
                        evidence_refs, detail, app_version, supported_version = _recording_evidence(
                            partial_diag, partial_shot_path, partial_run_id,
                        )
                        if execution_channel == "synthetic":
                            detail = f"[Synthetic simulation] {detail or outcome}".strip()
                        _capture_recording(
                            capture_session, logs,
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
                        break
                iter_state = node_results[nid].get("state", "")
                iter_out_st = node_results[nid].get("outcome_status", "")
                if (
                    cancel_event.is_set()
                    or cancel_event.transport_failed
                    or iter_state in {"cancelled", "skipped"}
                    or (iter_state == "inconclusive" and not _predecessor_completed_without_error(node_results[nid]))
                    or iter_out_st in {"uncertain_outcome", "partial_completion", "transport_unavailable", "cancelled"}
                    or (iter_state == "failed" and pol["on_failure"] != "continue")
                ):
                    break
            if (
                node_results[nid]["state"] == "failed"
                or node_results[nid].get("outcome_status") in {"uncertain_outcome", "partial_completion"}
            ) and pol["on_failure"] == "stop" and not independent_reviewed_pair:
                halted = True

    seq_counter = 0
    try:
        for it_idx in range(1, total_iters + 1):
            if cancel_event.is_set() or cancel_event.transport_failed or halted:
                break
            completed_iters = it_idx
            if total_iters > 1:
                logs.append(f"[{wb.now()}] Iteration {it_idx}/{total_iters}")
            if it_idx > 1:
                # The node rows project the current iteration. Earlier evidence remains in attempt history.
                with wb.transaction() as db:
                    db.execute(
                        """UPDATE scenario_node_runs SET state='pending', attempt=1, started_at='', ended_at='',
                           outcome='', error='', run_id='', gtl_log='', screenshot_path=''
                           WHERE scenario_run_id=?""",
                        (srun_id,),
                    )
            for nid in node_results:
                node_results[nid] = {"state": "pending", "outcome": "", "error": "", "run_id": ""}
            runtime_outputs.clear()
            provenance_map.clear()
            for wave in waves:
                if cancel_event.is_set() or cancel_event.transport_failed or halted:
                    for nid in wave:
                        seq_counter += 1
                        st = "cancelled" if cancel_event.is_set() else "skipped"
                        node_results[nid]["state"] = st
                        _update_node_db(srun_id, nid, node_map[nid]["device_id"], 1, st, "", wb.now(), "Halted by upstream status")
                        _record_unattempted(
                            it_idx, seq_counter, nid, st, "Halted by upstream status",
                            stage="wave_gate", termination_reason="cancelled" if st == "cancelled" else "halted",
                        )
                    continue
                tasks = []
                with ThreadPoolExecutor(max_workers=min(8, max(1, len(wave)))) as pool:
                    for nid in wave:
                        seq_counter += 1
                        tasks.append(pool.submit(_run_one, it_idx, seq_counter, nid))
                    for t in tasks:
                        t.result()
    finally:
        for nid, result in node_results.items():
            if cancel_event.is_set() and result["state"] == "pending":
                seq_counter += 1
                result["state"] = "cancelled"
                _update_node_db(srun_id, nid, node_map[nid]["device_id"], 1, "cancelled", "", wb.now(), "Stopped before dispatch")
                _record_unattempted(
                    max(1, completed_iters), seq_counter, nid, "cancelled", "Stopped before dispatch",
                    stage="pre_dispatch", termination_reason="cancelled",
                )
        states = {nr["state"] for nr in node_results.values()}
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
        if cancel_event.is_set() and any(
            entry["outcome_status"] in {"uncertain_outcome", "partial_completion"} for entry in attempt_history
        ):
            overall = "completed_with_review"
        elif cancel_event.is_set() or "cancelled" in states or any_rep_cancelled:
            overall = "cancelled"
        elif "failed" in states or any_rep_failed or any(
            result.get("outcome_status") == "uncertain_outcome"
            and (result.get("diagnostics") or {}).get("exception_type") == "InterruptionError"
            for result in node_results.values()
        ):
            overall = "failed"
        elif cancel_event.transport_failed or "inconclusive" in states or any_rep_inconclusive:
            overall = "completed_with_review"
        elif "skipped" in states or not states:
            # An unattempted branch is not a passed check, even when intentional.
            overall = "completed_with_review"
        elif states == {"passed"}:
            overall = "completed"
        else:
            overall = "failed"
        verif_status = (
            "failed" if overall == "failed" else
            "needs_review" if overall in {"completed_with_review", "cancelled"} else
            "checks_passed"
        )
        import rehearsal
        fitness = evaluate_fitness(run_scn, node_results) | {
            "canvas_build": wb.CANVAS_BUILD,
            "canvas_source_commit": wb.CANVAS_SOURCE_COMMIT,
            "rehearsal_fixture": rehearsal.FIXTURE if exec_fn is rehearsal.execute else "",
            "execution_mode": mode,
            "execution_channel": execution_channel,
            "is_synthetic_simulation": execution_channel == "synthetic",
            "iterations_requested": total_iters,
            "shared_transport_failed": cancel_event.transport_failed,
            "stop_requested": cancel_event.is_set(),
            "iterations_completed": completed_iters,
            "selected_node_ids": list(selected_node_ids or []),
            "excluded_node_ids": excluded_node_ids,
            "excluded_nodes": excluded_nodes,
            "fingerprint": fingerprint,
            "exploratory_version_drift": bool(exploratory_scope),
            "authorised_fingerprint": fingerprint if exploratory_scope else "",
            "exploratory_scope": exploratory_scope,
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
            "ordered_node_ids": [nid for wave in waves for nid in wave],
            "attempt_history": sorted(
                attempt_history,
                key=lambda item: (item["iteration"], item["started_at"], item["sequence"], item.get("action_iteration", 1), item["attempt"]),
            ),
            "node_repetition_outcomes": node_repetition_outcomes,
            "node_diagnostics": {nid: result["diagnostics"] for nid, result in node_results.items()
                                 if result.get("diagnostics")},
        }
        if independent_reviewed_pair:
            from .parallel_timing import compare_intervals
            fitness["parallel_timing"] = compare_intervals(srun_id, {
                nid: (result.get("diagnostics") or {}).get("supervised_interval") for nid, result in node_results.items()
            })
        iter_note = f" ({completed_iters}/{total_iters} iters)" if total_iters > 1 else ""
        with wb.transaction() as db:
            validation = json.loads(db.execute(
                "SELECT validation_json FROM scenario_runs WHERE id=?", (srun_id,)
            ).fetchone()[0])
            validation["execution_status"] = overall
            db.execute(
                """UPDATE scenario_runs SET state=?, ended_at=?, summary=?, log_text=?, fitness_json=?, run_ids_json=?, validation_json=?
                   WHERE id=?""",
                (overall, wb.now(),
                 _execution_summary(fitness["outcome_counts"]) + iter_note,
                 "\n".join(logs)[-32000:], json.dumps(fitness), json.dumps(imported_run_ids), json.dumps(validation), srun_id),
            )
        with _SCENARIO_LOCK:
            _ACTIVE_SCENARIO_RUNS.pop(srun_id, None)
