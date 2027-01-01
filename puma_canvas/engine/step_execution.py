"""Operator-stepped execution and its previously persisted pause/recovery semantics."""

from __future__ import annotations

import copy
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
import uuid

import action_catalog
import evidence
import observations
import workbench as wb
from . import test_markers
from .intervention import UNCERTAIN_OUTCOME_STATUSES


def _hydrate_test_row(row, current_fingerprint: str = "") -> dict:
    item = dict(row)
    item["confirmed_real_artifacts"] = bool(item.pop("confirmed_real_artifacts", 0))
    item["step_plan"] = json.loads(item.pop("step_plan_json", "[]") or "[]")
    item["step_results"] = json.loads(item.pop("step_results_json", "[]") or "[]")
    item["observed_states"] = json.loads(item.pop("observed_states_json", "{}") or "{}")
    item["device_snapshots"] = json.loads(item.pop("device_snapshots_json", "{}") or "{}")
    item["ownership_fences"] = json.loads(item.pop("ownership_fences_json", "{}") or "{}")
    item["stale"] = bool(current_fingerprint and item["fingerprint"] != current_fingerprint)
    return item


def get_scenario_test(test_id: str) -> dict:
    from scenario_engine import (
        _recorded_execution_channel,
        _resolve_app_name,
        build_node_diagnostic_summary,
        normalize_scenario,
        scenario_fingerprint,
    )
    with wb.transaction() as db:
        row = db.execute("SELECT * FROM scenario_tests WHERE id = ?", (test_id,)).fetchone()
        if not row:
            raise LookupError("Scenario test session not found.")
        scn_row = db.execute("SELECT body FROM scenarios WHERE id = ?", (row["scenario_id"],)).fetchone()
        srun_row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (f"srun-{test_id}",)).fetchone()
    fp = scenario_fingerprint(normalize_scenario(json.loads(scn_row["body"]))) if scn_row else ""
    item = _hydrate_test_row(row, current_fingerprint=fp)
    srun_fit = json.loads(srun_row["fitness_json"] or "{}") if srun_row else {}
    snaps = item.get("device_snapshots") if isinstance(item.get("device_snapshots"), dict) else {}
    fit_for_origin = dict(srun_fit)
    provenance = dict(srun_fit.get("provenance") or {}) if isinstance(srun_fit.get("provenance"), dict) else {}
    for did, snapshot in snaps.items():
        provenance[f"step-snapshot:{did}"] = {"configuration_snapshot": snapshot}
    fit_for_origin["provenance"] = provenance
    channel = _recorded_execution_channel(fit_for_origin)
    item["is_synthetic_simulation"] = channel == "synthetic"
    item["execution_channel"] = channel
    try:
        defs = action_catalog.definitions(wb.RESEARCH)
    except Exception:
        defs = {}
    plan_by_nid = {
        p["node_id"]: p for p in (item.get("step_plan") or []) if isinstance(p, dict) and p.get("node_id")
    }
    step_total = len(item.get("step_plan") or []) or len(item.get("step_results") or [])
    for idx_s, step in enumerate(item.get("step_results") or [], 1):
        if not isinstance(step, dict):
            continue
        nid = str(step.get("node_id") or "")
        plan_entry = plan_by_nid.get(nid) or {}
        diag = step.get("diagnostics") if isinstance(step.get("diagnostics"), dict) else {}
        rid = str(step.get("run_id") or "")
        run_obj = None
        if rid:
            try:
                run_obj = wb.get_run(rid)
            except (ValueError, LookupError):
                run_obj = None
        app_id = str(step.get("app_id") or plan_entry.get("app_id") or (run_obj.get("app_id") if run_obj else "") or "")
        action_id = str(step.get("action_id") or plan_entry.get("action_id") or "")
        bp_prov = plan_entry.get("blueprint_provenance") if isinstance(plan_entry.get("blueprint_provenance"), dict) else {}
        meta = {
            "node_id": nid,
            "label": str(step.get("label") or plan_entry.get("label") or action_id or nid),
            "app_id": app_id,
            "app_name": _resolve_app_name(app_id, defs, fallback_name=str(run_obj.get("app_name") or "") if run_obj else ""),
            "action_id": action_id,
            "blueprint_node_id": str(bp_prov.get("source_blueprint_node_id") or ""),
            "blueprint_label": str(bp_prov.get("blueprint_name") or ""),
            "step_index": int(step.get("step_index", idx_s - 1)) + 1,
            "step_total": step_total,
        }
        step["diagnostic_summary"] = build_node_diagnostic_summary(
            step, diag, meta,
            artifacts=(run_obj.get("artifacts") if run_obj else None),
            run_id=rid,
        )
    return item


def _start_scenario_test(raw_or_id: dict | str, *, confirmed_physical_artifacts: bool = False,
                        skip_live_check: bool = False, recording_session_id: str = "",
                        exploratory_grant: str = "", node_executor=None, checked_fingerprint: str = "", marker_replay=None) -> dict:
    """Create a controlled single-stepping device test session bound to the exact scenario fingerprint."""
    from scenario_engine import (
        _LOG,
        _ensure_scenario_saved_for_execution,
        _resolve_execution_channel_and_executor,
        _validation_for_execution,
        expand_scenario_blueprints,
    )
    if not confirmed_physical_artifacts:
        raise ValueError("Confirm that physical device testing executes real actions and creates real artifacts before starting.")
    scn = _ensure_scenario_saved_for_execution(raw_or_id)
    exec_scn_pre = expand_scenario_blueprints(scn)
    from .manual_checkpoint import refuse_automatic
    refuse_automatic(exec_scn_pre["nodes"])
    devs_pre = {d["id"]: d for d in wb.devices()}
    exec_cls, _ = _resolve_execution_channel_and_executor(
        exec_scn_pre["nodes"], devs_pre, node_executor=node_executor,
        skip_live_check=skip_live_check, for_step_start=True,
    )
    val, binding, bindings = _validation_for_execution(scn, exploratory_grant, skip_live_check, mode="step")
    if checked_fingerprint and checked_fingerprint != val["fingerprint"]:
        raise wb.ConflictError("The plan, device or app changed after confirmation. Check the plan again.")
    if not val["valid"]:
        raise ValueError("; ".join(e["message"] for e in val["errors"]))

    exec_scn = expand_scenario_blueprints(scn)
    devs = {d["id"]: d for d in wb.devices()}
    defs = action_catalog.definitions(wb.RESEARCH)
    node_map = {n["id"]: n for n in exec_scn["nodes"]}
    step_plan = []
    for wave_idx, wave in enumerate(val["execution_plan"]):
        for nid in wave:
            n = node_map[nid]
            if n["kind"] == "action":
                st_info = (val["node_states"] or {}).get(nid, {})
                step_plan.append({
                    "node_id": nid,
                    "wave": wave_idx + 1,
                    "label": n["label"],
                    "app_id": n["app_id"],
                    "action_id": n["action_id"],
                    "device_id": n["device_id"],
                    "target_device_id": n.get("target_device_id", ""),
                    "blueprint_provenance": n.get("blueprint_provenance"),
                    "exploratory_scope": binding,
                    "expected_entry_state": st_info.get("entry_state", ""),
                    "expected_end_state": st_info.get("end_state", ""),
                })
    dev_snaps = {
        n["device_id"]: {
            "alias": devs.get(n["device_id"], {}).get("alias", ""),
            "serial": devs.get(n["device_id"], {}).get("serial", ""),
            "android": devs.get(n["device_id"], {}).get("android", ""),
            "epoch_id": devs.get(n["device_id"], {}).get("active_epoch_id", ""),
        }
        for n in exec_scn["nodes"] if n.get("device_id")
    }
    test_id = f"stest-{uuid.uuid4().hex[:12]}"
    ts = wb.now()
    with wb.transaction() as db:
        db.execute(
            """INSERT OR IGNORE INTO scenario_revisions(scenario_id, revision, name, body, saved_at)
               VALUES (?, ?, ?, ?, ?)""",
            (scn["id"], scn.get("revision", 1), scn.get("name", "Untitled scenario"), json.dumps(scn, ensure_ascii=False), ts),
        )
        db.execute(
            """INSERT INTO scenario_tests
               (id, scenario_id, scenario_revision, fingerprint, mode, status, current_step_index,
                step_plan_json, step_results_json, observed_states_json, device_snapshots_json,
                confirmed_real_artifacts, started_at)
               VALUES (?, ?, ?, ?, 'step', 'paused', 0, ?, '[]', '{}', ?, 1, ?)""",
            (test_id, scn["id"], scn.get("revision", 1), val["fingerprint"],
             json.dumps(step_plan), json.dumps(dev_snaps), ts),
        )
        fitness = {"execution_mode": "step", "execution_channel": exec_cls["execution_channel"],
                   "is_synthetic_simulation": exec_cls["is_synthetic_simulation"],
                   "fingerprint": val["fingerprint"],
                   "exploratory_scope": binding, "exploratory_version_drift": bool(binding),
                   "ordered_node_ids": [step["node_id"] for step in step_plan],
                   "steps_completed": 0, "steps_total": len(step_plan)}
        db.execute(
            """INSERT INTO scenario_runs (id, scenario_id, scenario_revision, state, started_at, summary, fitness_json)
               VALUES (?, ?, ?, 'paused', ?, 'Waiting for operator to dispatch the first step.', ?)""",
            (f"srun-{test_id}", scn["id"], scn.get("revision", 1), ts, json.dumps(fitness)),
        )
        test_markers.reserve(db, f"srun-{test_id}", val["fingerprint"],
                             test_markers.plan([node_map[p["node_id"]] for p in step_plan], stepped=True),
                             replay=marker_replay)
    try:
        import session_recorder
        session_recorder.attach_execution("scenario_test", test_id, recording_session_id)
    except Exception as exc:
        _LOG.debug("Session recorder attachment skipped for %s: %s", test_id, exc)
    return get_scenario_test(test_id)


def _claim_and_step(test_id, cancel, *, node_executor=None, skip_live_check=False):
    from scenario_engine import (
        DeviceBusy,
        _derive_device_origin,
        _resolve_execution_channel_and_executor,
        claim_devices,
    )
    test = get_scenario_test(test_id)
    snapshot_ids = {
        step.get(field) for step in test["step_plan"] for field in ("device_id", "target_device_id")
    }
    if test["status"] != "paused":
        raise ValueError(f"Cannot step test in '{test['status']}' state.")
    pre_devs = {d["id"]: d for d in wb.devices()}
    pre_nodes = [{"kind": "action", "device_id": s.get("device_id", ""), "target_device_id": s.get("target_device_id", "")} for s in test["step_plan"]]
    pre_cls, _ = _resolve_execution_channel_and_executor(
        pre_nodes, pre_devs, node_executor=node_executor, skip_live_check=skip_live_check,
    )
    if not skip_live_check and pre_cls["execution_channel"] == "physical" and not wb.appium_ready():
        raise ValueError(f"Appium UiAutomator2 server is not reachable/ready at {wb.APPIUM}.")
    serials = {device["id"]: device.get("serial", "") for device in wb.devices() if device["id"] in snapshot_ids}
    synthetic_profile = wb.DATA if pre_cls["execution_channel"] == "synthetic" else None
    with claim_devices(serials.values(), synthetic_profile=synthetic_profile) as claims:
        devs = {d["id"]: d for d in wb.devices()}
        if any(devs.get(did, {}).get("serial", "") != serial for did, serial in serials.items()):
            raise DeviceBusy("A device assignment changed while waiting to acquire step ownership.")
        if synthetic_profile is not None and any(
            _derive_device_origin(devs.get(did, {})) != "synthetic" for did in serials
        ):
            raise DeviceBusy("The synthetic device origin changed after confirmation.")
        test = get_scenario_test(test_id)
        previous = {key: value["previous"] for key, value in claims.items()}
        if test["status"] in {"paused", "in_progress"} and test["current_step_index"] and (
            previous != test["ownership_fences"]
        ):
            message = "Device ownership changed while the test was paused. Revalidate the handset before starting a new test."
            ts = wb.now()
            rec_unattempted: list[dict] = []
            with wb.transaction() as db:
                db.execute("UPDATE scenario_tests SET status='aborted',ended_at=? WHERE id=?", (ts, test_id))
                db.execute(
                    "UPDATE scenario_runs SET state='completed_with_review',ended_at=?,summary=? WHERE id=?",
                    (ts, message, f"srun-{test_id}"),
                )
                rec_unattempted = _record_abort_unattempted_nodes(db, test_id, ts)
            _flush_unattempted_step_recordings(test_id, rec_unattempted)
            raise DeviceBusy(message)
        fences = {key: value["current"] for key, value in claims.items()}
        return _step_scenario_test(test_id, node_executor=node_executor, skip_live_check=skip_live_check,
                                   fences=fences, cancel_ev=cancel, devices=devs)


def _step_scenario_test(test_id: str, *, node_executor=None, skip_live_check: bool = False,
                        fences: dict | None = None, cancel_ev: ExecutionStop | None = None, devices=None) -> dict:
    """Execute exactly one step in a paused physical test session and capture observed states/screenshots."""
    from scenario_engine import (
        DispatchPrevented,
        ExecutionStop,
        _ExecutionResult,
        _REAL_PHYSICAL_NODE_EXECUTOR,
        _apply_exploratory_policy,
        _capture_recording,
        _default_node_executor,
        _extract_step_diagnostics,
        _grant_binding,
        _persist_partial_evidence_on_exception,
        _recording_evidence,
        _reserve_recording_attempt,
        _resolve_execution_channel_and_executor,
        _result_for_execution,
        _step_branch_selected,
        _write_node_db,
        compile_node_config,
        expand_scenario_blueprints,
        get_scenario,
        scenario_fingerprint,
    )
    test = get_scenario_test(test_id)
    if test["status"] != "paused":
        raise ValueError(f"Cannot step test in '{test['status']}' state.")
    idx = test["current_step_index"]
    plan = test["step_plan"]
    if idx >= len(plan):
        raise ValueError("All test steps have already completed.")

    source_scenario = get_scenario(test["scenario_id"])
    if scenario_fingerprint(source_scenario) != test["fingerprint"]:
        now_ts = wb.now()
        rec_unattempted: list[dict] = []
        with wb.transaction() as db:
            db.execute("UPDATE scenario_tests SET status = 'aborted', ended_at = ? WHERE id = ?", (now_ts, test_id))
            db.execute(
                "UPDATE scenario_runs SET state = 'cancelled', ended_at = ?, summary = ? WHERE id = ? AND state IN ('running', 'paused', 'cancelling')",
                (now_ts, "Step test aborted: scenario changed during test.", f"srun-{test_id}"),
            )
            rec_unattempted = _record_abort_unattempted_nodes(db, test_id, now_ts)
        _flush_unattempted_step_recordings(test_id, rec_unattempted)
        raise ValueError("Scenario changed materially during test; previous test session aborted as stale.")

    scn = expand_scenario_blueprints(source_scenario)
    devs = devices
    step_meta = plan[idx]
    bindings = {}
    if step_meta.get("exploratory_fingerprint"):
        raise PermissionError("This legacy exploratory grant cannot resume. Reconcile the previous test before authorising a new one.")
    if step_meta.get("exploratory_scope"):
        binding, bindings = _grant_binding(source_scenario, test["fingerprint"], mode="step")
        if binding != step_meta["exploratory_scope"]:
            raise PermissionError("The authorised step execution scope changed. Reconcile before starting a new test.")
    nid = step_meta["node_id"]
    node = next((n for n in scn["nodes"] if n["id"] == nid), None)
    if not node:
        raise LookupError(f"Node '{nid}' missing from scenario.")

    dev = devs.get(node["device_id"], {})
    serial = dev.get("serial", "")
    step_cls, exec_fn = _resolve_execution_channel_and_executor(
        [node], devs or {}, node_executor=node_executor, skip_live_check=skip_live_check,
    )
    if step_cls["execution_channel"] == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
        raise PermissionError("Containment violation: synthetic step execution cannot use physical runner.")
    cancel_ev = cancel_ev or ExecutionStop()
    started_at = wb.now()
    t0 = time.monotonic()
    receipt_id = ""
    step_outputs = {r["node_id"]: r.get("returned") for r in test["step_results"] if r.get("status") == "passed"}
    step_states = {r["node_id"]: r.get("status", "failed") for r in test["step_results"]}
    cfg, prov, pol = {}, {}, {}
    bound, dispatch_id, out_log, rc = "", "", "", None
    if _step_branch_selected(scn, nid, test["step_results"]):
        with wb.transaction() as db:
            marker_map = test_markers.lookup(test_markers.retained(db, f"srun-{test_id}"))
        try:
            cfg = compile_node_config(
                node, scn, devs, idx + 1,
                runtime_outputs=step_outputs, runtime_states=step_states, strict_runtime=True, planned_markers=marker_map,
            )
            _apply_exploratory_policy(cfg, nid, bindings, enforce_pin=node_executor is None)
            prov = cfg.get("provenance") or {}
            pol = cfg.get("policies") or {}
        except Exception as compile_err:
            rc, out_log = None, f"{type(compile_err).__name__}: {compile_err}"
            result = _ExecutionResult(
                "failed",
                "pre_activity_not_started",
                f"Step could not start: {compile_err}",
                _extract_step_diagnostics(None, cfg, prov, out_log, 0),
            )
        else:
            node_out = wb.DATA / "executions" / f"{test_id}_s{idx+1}_{nid}"
            import session_recorder

            bound = session_recorder.bound_session("scenario_test", test_id)
            dispatch_id = ""
            try:
                with cancel_ev.dispatch_lock:
                    cancel_ev.check_dispatch()
                    with wb.transaction() as db:
                        db.execute("BEGIN IMMEDIATE")
                        changed = db.execute(
                            "UPDATE scenario_tests SET status='in_progress' WHERE id=? AND status='paused' AND current_step_index=?",
                            (test_id, idx),
                        ).rowcount
                        if changed != 1:
                            raise PermissionError("The step changed before admission. No action was started.")
                        db.execute("UPDATE scenario_runs SET state='running' WHERE id=?", (f"srun-{test_id}",))
                        _write_node_db(db, f"srun-{test_id}", nid, node["device_id"], 1, "running", "", "",
                                       "Host admission pending an action result.")
                        from .recovery import prepare
                        target_did = str(node.get("target_device_id") or "")
                        receipt = prepare(
                            db, srun_id=f"srun-{test_id}", node_id=nid, iteration=1, repetition=1, attempt=1,
                            actor_device_id=node["device_id"], target_device_id=target_did, admitted_at=wb.now(),
                            execution_channel=step_cls["execution_channel"], sequence=idx + 1,
                            actor_epoch_id=str(dev.get("active_epoch_id") or ""),
                            target_epoch_id=str((devs.get(target_did) or {}).get("active_epoch_id") or ""),
                            output_key=node_out.name,
                        )
                        if not receipt.created:
                            raise PermissionError("This exact step was already admitted. No action was restarted.")
                    receipt_id = receipt.receipt_id
                dispatch_id = _reserve_recording_attempt(bound, f"srun-{test_id}", nid, 1, 1)
                completion = exec_fn(cfg, serial, node_out, int(pol.get("timeout_s", 120)), cancel_ev)
                rc, out_log = completion
            except DispatchPrevented:
                rc, out_log = None, ""
                result = _ExecutionResult("cancelled", "pre_activity_not_started", "Stopped before dispatch.",
                                          _extract_step_diagnostics(None, cfg, prov, "", 0))
            except Exception as err:
                rc, out_log = None, f"{type(err).__name__}: {err}"
                p_run_id = ""
                if node_out.is_dir():
                    try:
                        (
                            p_run_id,
                            p_shot_path,
                            _p_arts,
                            p_diag,
                            p_att_id,
                            p_step_id,
                            p_subj,
                        ) = _persist_partial_evidence_on_exception(
                            node_out, node, cfg, dev, serial, prov, out_log, started_at, wb.now(),
                        )
                    except Exception:
                        p_run_id = ""
                if p_run_id:
                    result = _ExecutionResult(
                        "inconclusive",
                        "uncertain_outcome",
                        "Activity may have occurred. Review the device evidence.",
                        p_diag,
                        run_id=p_run_id,
                        attempt_id=p_att_id,
                        verification_step_id=p_step_id,
                        verification_subject_sha256=p_subj,
                        screenshot_path=p_shot_path,
                    )
                else:
                    result = _result_for_execution(node_out, node, cfg, dev, serial, prov, rc, out_log,
                                                   int((time.monotonic() - t0) * 1000), cancelled=cancel_ev.is_set())
            else:
                result = _result_for_execution(
                    node_out, node, cfg, dev, serial, prov, rc, out_log, int((time.monotonic() - t0) * 1000),
                    cancelled=cancel_ev.is_set(), termination_reason=getattr(completion, "termination_reason", ""),
                )
    else:
        cfg, prov, pol = {}, {}, {}
        bound, dispatch_id, out_log = "", "", ""
        rc = None
        result = _ExecutionResult(
            "skipped", "branch_not_selected", "Predecessor condition not met.",
            _extract_step_diagnostics(None, cfg, prov, out_log, 0),
        )
    run_id, shot_path = result.run_id, result.screenshot_path
    diag = result.diagnostics
    shot_url = diag["screenshot_url"]
    gtl_excerpt = out_log[-3000:]
    verdict, resolution, observation = result.verdict, result.disposition, result.message
    out_st = resolution if verdict != "failed" else diag["outcome_status"] or resolution
    observed_resolution = {"cancelled", "interruption_blocked", "runtime_state_mismatch",
                           "uncertain_outcome", "partial_completion", "branch_not_selected"}
    observed_states = diag.get("observed_states") or []
    obs_state = (
        resolution if resolution in observed_resolution else
        step_meta["expected_end_state"] if verdict == "passed" else "error_or_unexpected_state"
    )
    reported_observed_state = ", ".join(str(state) for state in observed_states) if observed_states else ""

    results = list(test["step_results"])
    results.append({
        "step_index": idx,
        "node_id": nid,
        "label": node["label"],
        "app_id": node["app_id"],
        "device_id": node["device_id"],
        "device_alias": dev.get("alias", ""),
        "status": verdict,
        "on_failure": pol.get("on_failure"),
        "expected_entry_state": step_meta["expected_entry_state"],
        "expected_end_state": step_meta["expected_end_state"],
        "observed_state": obs_state,
        "reported_observed_state": reported_observed_state,
        "returned": result.returned if verdict == "passed" else None,
        "reported_returned": result.returned,
        "provenance": prov,
        "observation": observation,
        "diagnostics": diag,
        "run_id": run_id,
        "result_attempt_id": result.attempt_id,
        "result_case_id": result.verification_step_id,
        "result_subject_sha256": result.verification_subject_sha256,
        "execution_disposition": resolution,
        "operator_review_state": "awaiting_review" if result.verification_subject_sha256 else "unavailable",
        "screenshot_path": shot_path,
        "screenshot_url": shot_url,
        "gtl_log": gtl_excerpt,
        "started_at": started_at,
        "ended_at": wb.now(),
    })
    obs_states = dict(test["observed_states"])
    obs_states[f"{node['device_id']}::{node['app_id']}"] = {
        "node_id": nid,
        "observed_state": obs_state,
        "verdict": verdict,
        "updated_at": wb.now(),
    }

    next_idx = idx + 1
    if verdict == "cancelled" or cancel_ev.is_set():
        new_status = "needs_review" if resolution in UNCERTAIN_OUTCOME_STATUSES else "aborted"
        ended_at = wb.now()
    elif diag.get("transport_failure") or resolution in UNCERTAIN_OUTCOME_STATUSES:
        new_status = "needs_review"
        ended_at = wb.now()
    elif (verdict == "failed" and pol.get("on_failure", "stop") == "stop") or (
        next_idx >= len(plan) and any(r.get("status") == "failed" for r in results)
    ):
        new_status = "failed"
        ended_at = wb.now()
    elif next_idx >= len(plan):
        new_status = "passed" if all(r.get("status") in {"passed", "skipped"} for r in results) else "needs_review"
        ended_at = wb.now()
    else:
        new_status = "paused"
        ended_at = ""

    run_state = (
        "completed" if new_status == "passed" else
        "completed_with_review" if new_status == "needs_review" else
        "cancelled" if new_status == "aborted" else
        "failed" if new_status == "failed" else
        "paused"
    )
    verif_st = (
        "checks_passed" if run_state == "completed" else
        "failed" if run_state == "failed" else
        "needs_review"
    )
    step_attempt_history = [
        {
            "node_id": entry["node_id"],
            "iteration": 1,
            "sequence": idx_s + 1,
            "action_iteration": 1,
            "action_iteration_total": 1,
            "action_iteration_id": f"{entry['node_id']}:iter-1",
            "attempt": 1,
            "state": entry["status"],
            "attempted": entry.get("execution_disposition") not in {"pre_activity_not_started", "branch_not_selected"},
            "outcome_status": entry.get("execution_disposition") or entry["status"],
            "stage": (entry.get("diagnostics") or {}).get("execution_stage") or "",
            "started_at": entry.get("started_at", ""),
            "ended_at": entry.get("ended_at", ""),
            "exit_code": None,
            "run_id": entry.get("run_id", ""),
            "evidence_persisted": bool(entry.get("run_id")),
        }
        for idx_s, entry in enumerate(results)
    ]
    unattempted_steps: list[dict] = []
    step_fit = {
        "execution_mode": "step",
        "execution_channel": step_cls["execution_channel"],
        "is_synthetic_simulation": step_cls["is_synthetic_simulation"],
        "fingerprint": test["fingerprint"],
        "exploratory_version_drift": bool(step_meta.get("exploratory_scope")),
        "exploratory_scope": step_meta.get("exploratory_scope", ""),
        "verification_status": verif_st,
        "ordered_node_ids": [step["node_id"] for step in plan],
        "attempt_history": step_attempt_history,
        "node_diagnostics": {entry["node_id"]: entry["diagnostics"] for entry in results},
        "provenance": {entry["node_id"]: entry["provenance"] for entry in results if isinstance(entry.get("provenance"), dict)},
        "steps_completed": len(results),
        "steps_total": len(plan),
    }
    step_run_ids = [r["run_id"] for r in results if r.get("run_id")]
    step_logs = "\n".join(f"[{r['node_id']}@{r['device_alias']}] {r['status']}: {r['observation']}" for r in results)
    with cancel_ev.dispatch_lock, wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if receipt_id:
            from .recovery import finish
            receipt_disp = (
                "uncertain_outcome"
                if (out_st or verdict) == "outcome_unknown"
                else (out_st or verdict)
            )
            finish(db, receipt_id, disposition=receipt_disp, finished_at=results[-1]["ended_at"],
                   run_id=run_id, native_attempt_id=result.attempt_id if run_id else "",
                   runner_duration_ms=int((time.monotonic() - t0) * 1000),
                   stage=diag.get("execution_stage") or "", termination_reason=diag.get("termination_reason") or "",
                   outcome_unknown=(verdict == "inconclusive" or out_st in UNCERTAIN_OUTCOME_STATUSES))
        if cancel_ev.is_set() and new_status == "paused":
            ended_at = wb.now()
            if resolution in UNCERTAIN_OUTCOME_STATUSES:
                new_status, run_state = "needs_review", "completed_with_review"
            else:
                new_status, run_state = "aborted", "cancelled"
            step_fit["verification_status"] = "needs_review" if run_state == "completed_with_review" else verif_st
        terminal_early = new_status in {"failed", "aborted", "needs_review"} and next_idx < len(plan)
        if terminal_early:
            rem_state = "not_attempted"
            is_cancelled = new_status == "aborted"
            rem_reason = (
                "Operator aborted scenario test before dispatch."
                if is_cancelled
                else f"Not executed after upstream step ended in '{new_status}'."
            )
            ts_rem = wb.now()
            for rem_idx, rem_step in enumerate(plan[next_idx:], start=next_idx + 1):
                rem_nid = str(rem_step.get("node_id") or "")
                if not rem_nid:
                    continue
                unattempted_steps.append({**rem_step, "state": rem_state, "is_cancelled": is_cancelled, "reason": rem_reason, "sequence": rem_idx, "ts": ts_rem})
                step_attempt_history.append({
                    "node_id": rem_nid,
                    "iteration": 1,
                    "sequence": rem_idx,
                    "action_iteration": 1,
                    "action_iteration_total": 1,
                    "action_iteration_id": f"{rem_nid}:iter-1",
                    "attempt": 0,
                    "state": rem_state,
                    "attempted": False,
                    "outcome_status": "cancelled" if is_cancelled else "pre_activity_not_started",
                    "stage": "pre_dispatch",
                    "termination_reason": "cancelled" if is_cancelled else "halted",
                    "reason": rem_reason,
                    "started_at": ts_rem,
                    "ended_at": ts_rem,
                    "exit_code": None,
                    "run_id": "",
                    "evidence_persisted": False,
                })
            step_fit["attempt_history"] = step_attempt_history
        db.execute(
            """UPDATE scenario_tests SET status=?, current_step_index=?, step_results_json=?,
               observed_states_json=?, ended_at=?, ownership_fences_json=? WHERE id=?""",
            (new_status, next_idx, json.dumps(results), json.dumps(obs_states), ended_at,
             json.dumps(fences or {}), test_id),
        )
        db.execute(
            """INSERT INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, log_text, fitness_json, run_ids_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 state=excluded.state, ended_at=excluded.ended_at, summary=excluded.summary,
                 log_text=excluded.log_text, fitness_json=excluded.fitness_json, run_ids_json=excluded.run_ids_json""",
            (
                f"srun-{test_id}", test["scenario_id"], test["scenario_revision"],
                run_state, test["started_at"], ended_at,
                f"Step {len(results)}/{len(plan)}: {verdict} ({observation})",
                step_logs[-32000:], json.dumps(step_fit), json.dumps(step_run_ids),
            ),
        )
        _write_node_db(
            db, f"srun-{test_id}", nid, node["device_id"], 1, verdict,
            started_at if verdict != "skipped" and resolution != "pre_activity_not_started" else "", wb.now(),
            observation, "" if verdict != "failed" else observation, run_id, gtl_excerpt, shot_path,
        )
        for rem in unattempted_steps:
            _write_node_db(
                db, f"srun-{test_id}", rem["node_id"], rem.get("device_id", ""), 1, rem["state"],
                "", rem["ts"], rem["reason"],
            )
    evidence_refs, detail, app_version, supported_version = _recording_evidence(diag, shot_path, run_id)
    if step_cls["is_synthetic_simulation"]:
        detail = f"[Synthetic simulation] {detail or observation}".strip()
    _capture_recording(
        bound if dispatch_id else "", None,
        occurred_at=started_at, device_id=node.get("device_id", ""),
        device_label=dev.get("alias", ""), app_id=node.get("app_id", ""),
        application=cfg.get("name") or node.get("label", ""), app_package=cfg.get("package", ""),
        app_version=app_version, supported_version=supported_version,
        activity=node.get("label") or node.get("action_id") or "Action",
        details=detail, state=verdict, execution_outcome=out_st or obs_state or observation or verdict,
        attempted=out_st not in {"pre_activity_not_started", "transport_unavailable", "interruption_blocked", "manual_checkpoint"},
        parameters=diag["parameters"], runner_timing=diag.get("timing"),
        error="" if verdict != "failed" else observation, exit_code=rc, run_id=run_id,
        scenario_run_id=f"srun-{test_id}", node_id=nid, evidence_refs=evidence_refs,
        attempt_id=result.attempt_id, verification_step_id=result.verification_step_id,
        verification_subject_sha256=result.verification_subject_sha256,
        dispatch_id=dispatch_id,
    )
    if bound and unattempted_steps:
        for rem in unattempted_steps:
            rem_did = _reserve_recording_attempt(bound, f"srun-{test_id}", rem["node_id"], 1, 0)
            rem_det = f"[Synthetic simulation] {rem['reason']}".strip() if step_cls["is_synthetic_simulation"] else rem["reason"]
            _capture_recording(
                bound, [], occurred_at=rem["ts"],
                device_id=rem.get("device_id", ""), device_label=(test.get("device_snapshots") or {}).get(rem.get("device_id", ""), {}).get("alias", ""),
                app_id=rem.get("app_id", ""), application=rem.get("label", ""),
                activity=rem.get("label") or rem.get("action_id") or "Action",
                details=rem_det, state=rem["state"],
                execution_outcome="cancelled" if rem.get("is_cancelled") else "pre_activity_not_started",
                error="", exit_code=None, run_id="", scenario_run_id=f"srun-{test_id}",
                node_id=rem["node_id"], attempted=False, dispatch_id=rem_did,
            )
    return get_scenario_test(test_id)


def pause_scenario_test(test_id: str) -> dict:
    # An in-flight step owns the transport until it settles. It pauses between steps.
    return get_scenario_test(test_id)


def _record_abort_unattempted_nodes(db, test_id: str, ts: str) -> list[dict]:
    """Record unexecuted downstream steps when a paused scenario_test is aborted."""
    from scenario_engine import (
        _write_node_db,
    )
    t_row = db.execute(
        "SELECT step_plan_json, current_step_index, device_snapshots_json FROM scenario_tests WHERE id=?",
        (test_id,),
    ).fetchone()
    r_row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id=?", (f"srun-{test_id}",)).fetchone()
    if not t_row or not r_row:
        return []
    plan = json.loads(t_row["step_plan_json"] or "[]")
    cur_idx = int(t_row["current_step_index"] or 0)
    dev_snaps = json.loads(t_row["device_snapshots_json"] or "{}")
    fit = json.loads(r_row["fitness_json"] or "{}")
    att_hist = list(fit.get("attempt_history") or [])
    existing_nids = {
        str(nr["node_id"])
        for nr in db.execute("SELECT node_id FROM scenario_node_runs WHERE scenario_run_id=?", (f"srun-{test_id}",)).fetchall()
    }
    recorded: list[dict] = []
    reason = "Operator stopped before the next step was dispatched."
    for rem_idx, step in enumerate(plan[cur_idx:], start=cur_idx + 1):
        rnid = str(step.get("node_id") or "")
        if not rnid or rnid in existing_nids:
            continue
        _write_node_db(
            db, f"srun-{test_id}", rnid, step.get("device_id", ""), 1, "not_attempted", "", ts, reason,
        )
        att_hist.append({
            "node_id": rnid, "iteration": 1, "sequence": rem_idx,
            "action_iteration": 1, "action_iteration_total": 1,
            "action_iteration_id": f"{rnid}:iter-1",
            "attempt": 0, "state": "not_attempted", "attempted": False,
            "outcome_status": "cancelled", "stage": "pre_dispatch",
            "termination_reason": "cancelled", "reason": reason,
            "started_at": ts, "ended_at": ts, "exit_code": None,
            "run_id": "", "evidence_persisted": False,
        })
        recorded.append({
            **step,
            "device_label": (dev_snaps.get(step.get("device_id", ""), {}) or {}).get("alias", ""),
            "is_synthetic": bool(fit.get("is_synthetic_simulation")),
            "reason": reason,
            "ts": ts,
        })
    fit["attempt_history"] = att_hist
    db.execute("UPDATE scenario_runs SET fitness_json=? WHERE id=?", (json.dumps(fit), f"srun-{test_id}"))
    return recorded


def _flush_unattempted_step_recordings(test_id: str, recorded_unattempted: list[dict]) -> None:
    """Write unattempted step entries to the bound recording session outside DB transaction."""
    from scenario_engine import (
        _capture_recording,
        _reserve_recording_attempt,
    )
    if not recorded_unattempted:
        return
    import session_recorder
    bound = session_recorder.bound_session("scenario_test", test_id)
    if not bound:
        return
    for rem in recorded_unattempted:
        did = _reserve_recording_attempt(bound, f"srun-{test_id}", rem["node_id"], 1, 0)
        det = f"[Synthetic simulation] {rem['reason']}".strip() if rem.get("is_synthetic") else rem["reason"]
        _capture_recording(
            bound, [], occurred_at=rem["ts"],
            device_id=rem.get("device_id", ""), device_label=rem.get("device_label", ""),
            app_id=rem.get("app_id", ""), application=rem.get("label", ""),
            activity=rem.get("label") or rem.get("action_id") or "Action",
            details=det, state="cancelled", execution_outcome="cancelled",
            error="", exit_code=None, run_id="", scenario_run_id=f"srun-{test_id}",
            node_id=rem["node_id"], attempted=False, dispatch_id=did,
        )


def abort_scenario_test(test_id: str) -> dict:
    from scenario_engine import (
        _ACTIVE_STEPS,
        _SCENARIO_LOCK,
        claim_scenario_owner,
    )
    with _SCENARIO_LOCK:
        cancel = _ACTIVE_STEPS.get(test_id)
    recorded_unattempted: list[dict] = []
    if cancel is not None:
        cancel.set()
        with wb.transaction() as db:
            db.execute("UPDATE scenario_tests SET status='cancelling' WHERE id=? AND status='in_progress'", (test_id,))
            db.execute("UPDATE scenario_runs SET state='cancelling' WHERE id=? AND state='running'", (f"srun-{test_id}",))
            ts = wb.now()
            result = db.execute("UPDATE scenario_tests SET status='aborted',ended_at=? WHERE id=? AND status='paused'", (ts, test_id))
            if result.rowcount:
                db.execute("UPDATE scenario_runs SET state='cancelled',ended_at=? WHERE id=? AND state='paused'", (ts, f"srun-{test_id}"))
                recorded_unattempted = _record_abort_unattempted_nodes(db, test_id, ts)
    else:
        with claim_scenario_owner(wb.DATA, f"srun-{test_id}"), wb.transaction() as db:
            ts = wb.now()
            updated = db.execute(
                "UPDATE scenario_tests SET status='aborted', ended_at=? WHERE id=? AND status='paused'", (ts, test_id),
            )
            if updated.rowcount:
                db.execute(
                    """UPDATE scenario_runs SET state='cancelled', ended_at=?, summary=?
                       WHERE id=? AND state IN ('paused','running')""",
                    (ts, "Operator stopped before the next step was dispatched.", f"srun-{test_id}"),
                )
                recorded_unattempted = _record_abort_unattempted_nodes(db, test_id, ts)
    _flush_unattempted_step_recordings(test_id, recorded_unattempted)
    return get_scenario_test(test_id)
