"""Read-only persisted run projections and explicit copy of an immutable revision."""

import copy
import json
from pathlib import Path
from typing import Any

import action_catalog
import workbench as wb
from .recovery_view import LABELS, frozen_graph, id_order, project as project_recovery, summarize
from .diagnostics import (
    _TIMING_BOUNDARIES_NOTE, _build_attempt_timing, _build_evidence_items,
    _elapsed_ms, _execution_stage_label, _extract_action_id_from_case_id,
    _resolve_app_name, build_node_diagnostic_summary,
)


def _recorded_execution_channel(fitness: dict) -> str:
    """Interpret persisted source claims without treating missing provenance as physical."""
    declared = str(fitness.get("execution_channel") or "").strip().lower()
    provenance = fitness.get("provenance")
    snapshots = [row.get("configuration_snapshot") for row in provenance.values() if isinstance(row, dict)] \
        if isinstance(provenance, dict) else []
    synthetic = fitness.get("is_synthetic_simulation") is True or any(
        isinstance(snap, dict) and (snap.get("is_synthetic") is True or snap.get("device_origin") == "synthetic")
        for snap in snapshots
    )
    physical = any(isinstance(snap, dict) and snap.get("device_origin") == "physical" for snap in snapshots)
    if (synthetic and (declared == "physical" or physical)) or (physical and declared == "synthetic"):
        return "unknown"
    if declared in ("physical", "synthetic"):
        return declared
    return "synthetic" if synthetic else "unknown"


def list_all_scenario_runs(
    *,
    q: str = "",
    status: str = "",
    review: str = "",
    channel: str = "",
    scenario_id: str = "",
    limit: int = 200,
) -> dict:
    """Return cross-scenario execution history with practitioner review and revision status."""
    from scenario_engine import _collect_reviews_for_run_ids, _outcome_counts, _reconcile_verification_status
    with wb.transaction() as db:
        rows = db.execute(
            """SELECT r.id, r.scenario_id, r.scenario_revision, r.state, r.started_at, r.ended_at,
                      r.summary, r.fitness_json, r.validation_json, r.run_ids_json,
                      rev.name AS rev_name, rev.body AS rev_body,
                      scn.name AS cur_name, scn.revision AS cur_revision
               FROM scenario_runs r
               LEFT JOIN scenario_revisions rev
                 ON rev.scenario_id = r.scenario_id AND rev.revision = r.scenario_revision
               LEFT JOIN scenarios scn
                 ON scn.id = r.scenario_id
               ORDER BY r.started_at DESC, r.rowid DESC"""
        ).fetchall()
        srun_ids = [str(r["id"]) for r in rows]
        node_rows_by_srun: dict[str, list[dict]] = {}
        for offset in range(0, len(srun_ids), 400):
            group = srun_ids[offset:offset + 400]
            placeholders = ",".join("?" for _ in group)
            for nr in db.execute(
                f"""SELECT scenario_run_id, node_id, device_id, state, run_id, screenshot_path, gtl_log
                    FROM scenario_node_runs WHERE scenario_run_id IN ({placeholders}) ORDER BY rowid""",
                tuple(group),
            ).fetchall():
                node_rows_by_srun.setdefault(str(nr["scenario_run_id"]), []).append(dict(nr))

    devs_by_id = {d["id"]: d for d in wb.devices()}
    items: list[dict] = []
    summary_counts = {
        "all": 0,
        "needs_review": 0,
        "failed": 0,
        "cancelled": 0,
        "incomplete": 0,
        "confirmed": 0,
        "rejected": 0,
        "synthetic": 0,
    }
    for r in rows:
        sid = str(r["id"])
        fit = json.loads(r["fitness_json"] or "{}")
        val = json.loads(r["validation_json"] or "{}")
        st = str(r["state"] or "")
        exec_mode = str(fit.get("execution_mode") or "complete")
        r_nodes = node_rows_by_srun.get(sid, [])
        fit_prov = fit.get("provenance") if isinstance(fit.get("provenance"), dict) else {}
        fit_ch = _recorded_execution_channel(fit)
        is_syn = fit_ch == "synthetic"

        all_rids: list[str] = [str(x or "") for x in json.loads(r["run_ids_json"] or "[]")]
        for nr in r_nodes:
            if nr.get("run_id"):
                all_rids.append(str(nr["run_id"]))
        for att in fit.get("attempt_history") or []:
            if isinstance(att, dict) and att.get("run_id"):
                all_rids.append(str(att["run_id"]))
        for rep_entries in (fit.get("node_repetition_outcomes") or {}).values():
            if isinstance(rep_entries, list):
                for rep in rep_entries:
                    if isinstance(rep, dict) and rep.get("run_id"):
                        all_rids.append(str(rep["run_id"]))
        rev_counts, rev_status, rev_summary, _ = _collect_reviews_for_run_ids(all_rids)
        verif_st = _reconcile_verification_status(st, rev_status, rev_counts)
        outstanding = int(rev_counts.get("awaiting_review", 0) + rev_counts.get("inconclusive", 0))

        rev_body_name = ""
        if r["rev_body"]:
            try:
                rev_body_name = str(json.loads(r["rev_body"]).get("name") or "")
            except (ValueError, TypeError, AttributeError, RecursionError):
                rev_body_name = ""
        scn_name = str(
            (r["rev_name"] or "")
            or rev_body_name
            or (fit.get("scenario_name") or "")
            or "Untitled scenario"
        )
        cur_rev = int(r["cur_revision"]) if r["cur_revision"] is not None else None
        run_rev = int(r["scenario_revision"]) if r["scenario_revision"] is not None else None
        scn_deleted = r["cur_revision"] is None
        scn_modified = bool(not scn_deleted and cur_rev is not None and run_rev is not None and cur_rev != run_rev)

        dev_labels: list[str] = []
        seen_devs: set[str] = set()
        for nr in r_nodes:
            nid = str(nr.get("node_id") or "")
            snap = (fit_prov.get(nid) or {}).get("configuration_snapshot") if isinstance(fit_prov.get(nid), dict) else None
            did = str(nr.get("device_id") or (snap.get("device_id") if isinstance(snap, dict) else "") or "")
            lbl = str(
                (snap.get("device_alias") if isinstance(snap, dict) else "")
                or (snap.get("device_label") if isinstance(snap, dict) else "")
                or (devs_by_id.get(did, {}).get("alias") if did and fit.get("recovery_state") != "interrupted" else "")
                or did
            ).strip()
            if lbl and lbl not in seen_devs:
                seen_devs.add(lbl)
                dev_labels.append(lbl)
        if not dev_labels and isinstance(val.get("role_bindings"), dict):
            for did in val["role_bindings"].values():
                lbl = str((devs_by_id.get(str(did), {}).get("alias") if fit.get("recovery_state") != "interrupted" else "") or did or "").strip()
                if lbl and lbl not in seen_devs:
                    seen_devs.add(lbl)
                    dev_labels.append(lbl)

        interrupted = fit.get("recovery_state") == "interrupted"
        # Legacy count keys remain compatible. On interrupted runs they carry
        # no verdict: the owner closed bookkeeping rows, not execution slots.
        outcome_counts = _outcome_counts(() if interrupted else (nr["state"] for nr in r_nodes))
        if not interrupted and exec_mode == "step":
            rem = max(0, int(fit.get("steps_total", len(r_nodes)) or len(r_nodes)) - len(r_nodes))
            if rem:
                outcome_counts["pending" if st in {"paused", "running", "cancelling"} else "not_attempted"] += rem
        planned_total = None if interrupted else max(
            len(id_order(fit.get("ordered_node_ids")) or []), len(r_nodes), sum(outcome_counts.values()))
        run_active = st in {"running", "cancelling", "paused"}
        end = "" if interrupted else str(r["ended_at"] or "")
        elapsed_ms = None if interrupted else _elapsed_ms(str(r["started_at"] or ""), end, active=run_active)
        has_partial = any(
            bool(nr.get("screenshot_path") or nr.get("gtl_log"))
            for nr in r_nodes
        ) or any(
            isinstance(att, dict) and bool(att.get("evidence_persisted"))
            for att in (fit.get("attempt_history") or [])
        )

        is_incomplete = st in {"running", "cancelling", "paused", "completed_with_review"}
        is_cancelled = st == "cancelled"
        is_failed = not interrupted and (st == "failed" or outcome_counts.get("failed", 0) > 0)
        is_needs_review = outstanding > 0 or st in {"completed_with_review", "paused"} or verif_st in {"needs_review", "returned_unconfirmed"}
        is_confirmed = verif_st in {"confirmed_passed", "verified_passed"} and not is_needs_review and rev_counts.get("contradicted", 0) == 0
        is_rejected = verif_st == "rejected" or rev_counts.get("contradicted", 0) > 0

        summary_counts["all"] += 1
        if is_needs_review:
            summary_counts["needs_review"] += 1
        if is_failed:
            summary_counts["failed"] += 1
        if is_cancelled:
            summary_counts["cancelled"] += 1
        if is_incomplete:
            summary_counts["incomplete"] += 1
        if is_confirmed:
            summary_counts["confirmed"] += 1
        if is_rejected:
            summary_counts["rejected"] += 1
        if is_syn:
            summary_counts["synthetic"] += 1

        items.append({
            "id": sid,
            "scenario_id": str(r["scenario_id"]),
            "scenario_name": scn_name,
            "scenario_revision": run_rev or 1,
            "scenario_current_revision": cur_rev,
            "scenario_deleted": scn_deleted,
            "scenario_modified": scn_modified,
            "scenario_revision_available": bool(r["rev_body"] is not None),
            "state": st,
            "execution_mode": exec_mode,
            "execution_channel": fit_ch,
            "is_synthetic_simulation": is_syn,
            "started_at": str(r["started_at"] or ""),
            "ended_at": end,
            "recovery_detected_at": str(r["ended_at"] or "") if interrupted else "",
            "elapsed_ms": elapsed_ms,
            "summary": str(r["summary"] or ""),
            "devices": dev_labels,
            "planned_total": planned_total,
            "step_count": len(r_nodes),
            "outcome_counts": outcome_counts,
            "per_device_summary": (
                copy.deepcopy(fit["per_device_summary"])
                if not interrupted and isinstance(fit.get("per_device_summary"), dict)
                else {}
            ),
            **({"outcome_counts_scope": "not_a_verdict_after_interruption", "recovery_state": "interrupted"}
               if interrupted else {}),
            "review_counts": rev_counts,
            "review_status": rev_status,
            "review_summary": rev_summary,
            "verification_status": verif_st,
            "outstanding_reviews": outstanding,
            "unavailable_results": rev_counts["unavailable_results"],
            "has_partial_evidence": has_partial,
            "run_ids": list(dict.fromkeys(x for x in all_rids if x)),
        })

    scn_filter = str(scenario_id or "").strip()
    ch_filter = str(channel or "").strip().lower()
    st_filter = str(status or "").strip().lower()
    rev_filter = str(review or "").strip().lower()
    q_filter = str(q or "").strip().lower()
    max_items = max(1, min(500, int(limit or 200)))

    filtered: list[dict] = []
    for item in items:
        if scn_filter and item["scenario_id"] != scn_filter:
            continue
        if ch_filter in {"physical", "synthetic", "unknown"} and item["execution_channel"] != ch_filter:
            continue
        if st_filter == "completed" and item["state"] != "completed":
            continue
        elif st_filter == "failed" and not (item["state"] == "failed" or item["outcome_counts"].get("failed", 0) > 0):
            continue
        elif st_filter == "cancelled" and item["state"] != "cancelled":
            continue
        elif st_filter == "incomplete" and item["state"] not in {"running", "cancelling", "paused", "completed_with_review"}:
            continue
        elif st_filter == "needs_review" and not (
            item["outstanding_reviews"] > 0
            or item["state"] in {"completed_with_review", "paused"}
            or item["verification_status"] in {"needs_review", "returned_unconfirmed"}
        ):
            continue
        elif st_filter == "confirmed" and not (
            item["verification_status"] in {"confirmed_passed", "verified_passed"}
            and item["outstanding_reviews"] == 0
            and item["review_counts"].get("contradicted", 0) == 0
        ):
            continue
        elif st_filter == "rejected" and not (
            item["verification_status"] == "rejected" or item["review_counts"].get("contradicted", 0) > 0
        ):
            continue

        if rev_filter == "pending" and item["outstanding_reviews"] <= 0:
            continue
        elif rev_filter == "rejected" and item["review_counts"].get("contradicted", 0) <= 0:
            continue
        elif rev_filter == "confirmed" and item["review_counts"].get("confirmed", 0) <= 0:
            continue
        elif rev_filter == "verified" and item["review_counts"].get("independently_verified", 0) <= 0:
            continue

        if q_filter:
            hay = " ".join([
                item["scenario_name"],
                " ".join(item["devices"]),
                item["summary"],
                item["execution_mode"],
                item["state"],
                item["verification_status"],
                item["id"],
            ]).lower()
            if q_filter not in hay:
                continue
        filtered.append(item)

    return {
        "items": filtered[:max_items],
        "total": len(items),
        "filtered_total": len(filtered),
        "summary_counts": summary_counts,
    }


def duplicate_historical_scenario(srun_id: str, *, new_name: str = "") -> dict:
    """Create a new editable scenario cloned strictly from a run's preserved scenario revision."""
    from scenario_engine import save_scenario
    if not str(srun_id or "").strip():
        raise ValueError("Execution run ID is required.")
    with wb.transaction() as db:
        row = db.execute(
            "SELECT id, scenario_id, scenario_revision FROM scenario_runs WHERE id = ?",
            (srun_id,),
        ).fetchone()
        if not row:
            raise LookupError("Scenario execution record not found.")
        rev_row = db.execute(
            "SELECT name, body, saved_at FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
            (row["scenario_id"], row["scenario_revision"]),
        ).fetchone()
        if not rev_row or not rev_row["body"]:
            raise LookupError(
                f"Historical scenario revision r{row['scenario_revision']} snapshot is not available for duplication."
            )
    try:
        snapshot = json.loads(rev_row["body"])
    except (ValueError, TypeError) as err:
        raise ValueError("Preserved scenario revision snapshot is corrupted.") from err
    if not isinstance(snapshot, dict):
        raise ValueError("Preserved scenario revision snapshot is invalid.")
    clone = dict(snapshot)
    orig_name = str(clone.get("name") or rev_row["name"] or "Untitled scenario").strip()
    run_rev = int(row["scenario_revision"] or 1)
    for k in ("id", "revision", "created_at", "updated_at"):
        clone.pop(k, None)
    desired_name = str(new_name or "").strip() or f"{orig_name} (copy from r{run_rev})"
    clone["name"] = desired_name[:120]
    saved = save_scenario(clone)
    return {
        **saved,
        "source_run_id": row["id"],
        "source_scenario_id": row["scenario_id"],
        "source_scenario_revision": run_rev,
    }


def get_scenario_run(srun_id: str) -> dict:
    from scenario_engine import _outcome_counts, _reconcile_verification_status
    with wb.transaction() as db:
        row = db.execute("SELECT * FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
        if not row:
            raise LookupError("Scenario run not found.")
        nodes = [dict(r) for r in db.execute(
            "SELECT * FROM scenario_node_runs WHERE scenario_run_id = ? ORDER BY rowid", (srun_id,),
        )]
        from .recovery import read_attempts
        attempt_receipts = read_attempts(db, srun_id)
        from observations import phone_checks
        phone_checks(db, srun_id, attempt_receipts, _recorded_execution_channel(json.loads(row["fitness_json"] or "{}")))
        scn_cur_row = db.execute(
            "SELECT name, revision FROM scenarios WHERE id = ?", (row["scenario_id"],),
        ).fetchone()
        scn_rev_row = db.execute(
            "SELECT name, body, saved_at FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
            (row["scenario_id"], row["scenario_revision"]),
        ).fetchone()
        step_test_row = None
        if srun_id.startswith("srun-"):
            step_test_row = db.execute(
                "SELECT step_plan_json, fingerprint FROM scenario_tests WHERE id = ? AND scenario_id = ? AND scenario_revision = ?",
                (srun_id[5:], row["scenario_id"], row["scenario_revision"]),
            ).fetchone()
    res = dict(row)
    res["validation"] = json.loads(res.pop("validation_json", "{}") or "{}")
    res["validation"]["execution_status"] = res["state"]
    fit = json.loads(res.pop("fitness_json", "{}") or "{}")
    res["fitness"] = fit
    res["execution_mode"] = fit.get("execution_mode", "complete")
    fit_channel = _recorded_execution_channel(fit)
    res["execution_channel"] = fit_channel
    res["is_synthetic_simulation"] = fit_channel == "synthetic"
    res["iterations_requested"] = fit.get("iterations_requested", 1)
    res["iterations_completed"] = fit.get("iterations_completed", 0)
    res["verification_status"] = fit.get("verification_status", "")
    res["per_device_summary"] = (
        copy.deepcopy(fit["per_device_summary"])
        if isinstance(fit.get("per_device_summary"), dict)
        else {}
    )
    res["run_ids"] = json.loads(res.pop("run_ids_json", "[]") or "[]")
    res["attempt_receipts"] = attempt_receipts
    res["attempt_receipt_scope"] = "Host execution admission and returned dispositions, not independent action observation."
    by_id = {node["node_id"]: node for node in nodes}
    interrupted = fit.get("recovery_state") == "interrupted"
    planned = id_order(fit.get("ordered_node_ids"))
    if not planned:
        planned = [node["node_id"] for node in sorted(
            nodes, key=lambda node: (not node["started_at"], node["started_at"]),
        )]
    res["ordered_node_ids"] = list(dict.fromkeys([*planned, *by_id]))
    res["nodes"] = {nid: by_id[nid] for nid in res["ordered_node_ids"] if nid in by_id}
    counts = _outcome_counts(() if interrupted else (node["state"] for node in nodes))
    if not interrupted and res["execution_mode"] == "step":
        remaining = max(0, fit.get("steps_total", len(nodes)) - len(nodes))
        counts["pending" if res["state"] in {"paused", "running", "cancelling"} else "not_attempted"] += remaining
    res["outcome_counts"] = counts
    res["planned_total"] = max(len(res["ordered_node_ids"]), sum(counts.values()))
    all_device_aliases = {} if interrupted else {
        d["id"]: d.get("alias") or d["id"] for d in wb.devices()}
    cur_rev_num = int(scn_cur_row["revision"]) if scn_cur_row else None
    run_rev_num = int(res["scenario_revision"]) if res.get("scenario_revision") is not None else None
    res["scenario_current_revision"] = cur_rev_num
    res["scenario_deleted"] = bool(scn_cur_row is None)
    res["scenario_revision_available"] = bool(scn_rev_row is not None)
    res["scenario_revision_saved_at"] = str(scn_rev_row["saved_at"]) if scn_rev_row else ""
    res["is_historical_revision"] = bool(
        scn_cur_row is None or (cur_rev_num is not None and run_rev_num is not None and cur_rev_num != run_rev_num)
    )
    res["scenario_name"] = str(
        (scn_rev_row["name"] if scn_rev_row and scn_rev_row["name"] else "")
        or fit.get("scenario_name")
        or "Untitled scenario"
    )

    try:
        defs = action_catalog.definitions(wb.RESEARCH)
    except Exception:
        defs = {}

    raw_node_map: dict[str, dict] = {}
    exp_node_map: dict[str, dict] = {}
    frozen, expanded = frozen_graph(scn_rev_row["body"] if scn_rev_row else None, res["scenario_id"], run_rev_num)
    res["scenario_revision_available"] = frozen is not None
    if frozen:
        raw_node_map = {n["id"]: n for n in frozen["nodes"]}
        if res["scenario_name"] == "Untitled scenario" and frozen.get("name"):
            res["scenario_name"] = str(frozen["name"])
    if expanded:
        exp_node_map = {n["id"]: n for n in expanded["nodes"]}

    step_plan_map: dict[str, dict] = {}
    if step_test_row and step_test_row["fingerprint"] and step_test_row["fingerprint"] == fit.get("fingerprint"):
        try:
            step_plan = json.loads(step_test_row["step_plan_json"] or "[]")
            if (isinstance(step_plan, list) and all(isinstance(n, dict) for n in step_plan)
                    and id_order([n.get("node_id") for n in step_plan]) is not None
                    and all(isinstance(n.get(k, ""), str) for n in step_plan
                            for k in ("label", "device_id", "target_device_id", "action_id", "device_role_id"))
                    and all(n.get("blueprint_provenance") is None or isinstance(n["blueprint_provenance"], dict)
                            for n in step_plan)):
                step_plan_map = {n["node_id"]: n for n in step_plan}
        except (ValueError, TypeError):
            pass

    by_node_review: dict[str, list[dict]] = {}
    if interrupted:
        # The owner-reconciliation code closes its bookkeeping at detection time.
        # Preserve that fact without presenting it as a runner end or duration.
        detected = res.get("ended_at") or ""
        res["recovery_detected_at"], res["ended_at"] = detected, ""
        val_fp = res["validation"].get("fingerprint")
        matching = not val_fp or not fit.get("fingerprint") or val_fp == fit["fingerprint"]
        if res["execution_mode"] == "step" and step_test_row is not None and not step_plan_map:
            matching = False
        view = res["interruption_review"] = project_recovery(
            fitness=fit, graph=expanded if matching else None, steps=step_plan_map if matching else {},
            receipts=attempt_receipts, detected_at=detected, execution_channel=fit_channel)
        from .continuation import status as continuation_status
        with wb.transaction() as db:
            db.execute("BEGIN")
            res["continuation"] = continuation_status(db, srun_id)
            if checkpoint := res["continuation"].get("worker_queue"):
                view["worker_queue"] = checkpoint
        for group in view["groups"]:
            for entry in group["entries"]:
                by_node_review.setdefault(entry["node_id"], []).append(entry)
        res["outcome_counts_scope"] = "not_a_verdict_after_interruption"
        view["summary"] = summarize(view)
        # Do not expose historical scheduler aggregates as an alternative outcome
        # or infer overlap from records without exact host interval scope.
        for key in ("outcome_counts", "parallel_timing", "per_device_summary"):
            fit.pop(key, None)
        res["per_device_summary"] = {}
        if view["plan_scope"] == "not_established":
            res["planned_total"] = None
            exp_node_map, raw_node_map, step_plan_map = {}, {}, {}
        for n in nodes:
            entries = by_node_review.get(n["node_id"], [])
            states = {e["status"] for e in entries}
            n["recovery_label"] = LABELS[next(iter(states))] if len(states) == 1 else (
                "See individual attempts" if states else LABELS["unknown"])
            n["stored_state"] = n["state"]
            if states == {"stopped"}:
                n["state"] = "not_attempted"
            elif states != {"returned"}:
                n["state"] = "inconclusive"
            # Bookkeeping/legacy timestamps, even on a prior returned node,
            # are not precise per-attempt records; the receipt view owns these.
            if len(entries) != 1 or states != {"returned"}:
                n["ended_at"] = ""

    val_bp_steps: dict[str, dict] = {}
    for bp_nid, st_list in (res["validation"].get("blueprint_step_states") or {}).items():
        if isinstance(st_list, list):
            for st in st_list:
                if isinstance(st, dict) and st.get("expanded_node_id"):
                    val_bp_steps[st["expanded_node_id"]] = {**st, "source_blueprint_node_id": bp_nid}

    runs_by_id: dict[str, dict] = {}
    all_candidate_rids: list[str] = [str(node.get("run_id") or "") for node in nodes]
    all_candidate_rids.extend(str(rid or "") for rid in (res.get("run_ids") or []))
    for att in fit.get("attempt_history") or []:
        if isinstance(att, dict) and att.get("run_id"):
            all_candidate_rids.append(str(att["run_id"]))
    fit_rep_outcomes = fit.get("node_repetition_outcomes") if isinstance(fit.get("node_repetition_outcomes"), dict) else {}
    for rep_entries in fit_rep_outcomes.values():
        if isinstance(rep_entries, list):
            for rep_entry in rep_entries:
                if isinstance(rep_entry, dict) and rep_entry.get("run_id"):
                    all_candidate_rids.append(str(rep_entry["run_id"]))
    for rid in all_candidate_rids:
        if rid and rid not in runs_by_id:
            try:
                runs_by_id[rid] = wb.get_run(rid)
            except (ValueError, LookupError):
                pass

    fit_bp_nodes = fit.get("blueprint_nodes") if isinstance(fit.get("blueprint_nodes"), dict) else {}
    fit_node_descs = fit.get("node_descriptors") if isinstance(fit.get("node_descriptors"), dict) else {}
    fit_provenance = fit.get("provenance") if isinstance(fit.get("provenance"), dict) else {}
    node_diags = fit.get("node_diagnostics") if isinstance(fit.get("node_diagnostics"), dict) else {}
    historical_labels: dict[str, str] = {}
    participating_ids: list[str] = []
    seen_p_ids: set[str] = set()

    def _add_participating_device(did: Any) -> None:
        s = str(did or "").strip()
        if s and s not in seen_p_ids:
            seen_p_ids.add(s)
            participating_ids.append(s)

    for nid in res["ordered_node_ids"]:
        nr = res["nodes"].get(nid) or {}
        if nr.get("device_id"):
            _add_participating_device(nr.get("device_id"))
        _prov = fit_provenance.get(nid)
        if isinstance(_prov, dict):
            snap = _prov.get("configuration_snapshot")
            if isinstance(snap, dict) and snap.get("device_id"):
                sdid = str(snap["device_id"])
                _add_participating_device(sdid)
                if snap.get("device_alias"):
                    historical_labels[sdid] = str(snap["device_alias"])
        src_exp = exp_node_map.get(nid) or fit_node_descs.get(nid) or raw_node_map.get(nid) or step_plan_map.get(nid) or {}
        if isinstance(src_exp, dict) and src_exp.get("device_id"):
            _add_participating_device(src_exp.get("device_id"))

    # The intended receiving phone is part of the original run context. This does
    # not mean it performed an action or that anything was received there.
    for receipt in attempt_receipts:
        _add_participating_device(receipt.get("actor_device_id"))
        _add_participating_device(receipt.get("target_device_id"))

    for _nid, _prov in fit_provenance.items():
        if isinstance(_prov, dict):
            snap = _prov.get("configuration_snapshot")
            if isinstance(snap, dict) and snap.get("device_id"):
                sdid = str(snap["device_id"])
                _add_participating_device(sdid)
                if snap.get("device_alias"):
                    historical_labels.setdefault(sdid, str(snap["device_alias"]))

    res["historical_device_labels"] = historical_labels
    res["device_labels"] = {
        did: historical_labels.get(did) or all_device_aliases.get(did) or did
        for did in participating_ids
    }
    res["participating_devices"] = [
        {
            "id": did,
            "alias": res["device_labels"][did],
            "historical": did in historical_labels,
        }
        for did in participating_ids
    ]
    ordered_ids = res["ordered_node_ids"]
    step_total = len(ordered_ids)
    node_meta: dict[str, dict] = {}
    for idx, nid in enumerate(ordered_ids, 1):
        node_row = res["nodes"].get(nid) or {}
        rid = str(node_row.get("run_id") or "")
        run_obj = runs_by_id.get(rid)
        case_rows = list(run_obj.get("case_rows") or []) if run_obj else []
        case_row = case_rows[0] if case_rows else None
        src_node = (
            exp_node_map.get(nid)
            or fit_node_descs.get(nid)
            or raw_node_map.get(nid)
            or step_plan_map.get(nid)
            or val_bp_steps.get(nid)
            or {}
        )
        bp_prov = (
            fit_bp_nodes.get(nid)
            or (src_node.get("blueprint_provenance") if isinstance(src_node.get("blueprint_provenance"), dict) else None)
            or {}
        )
        app_id = str(src_node.get("app_id") or (run_obj.get("app_id") if run_obj else "") or "")
        action_id = str(
            src_node.get("action_id")
            or (_extract_action_id_from_case_id(case_row.get("id", "")) if case_row else "")
            or ""
        )
        label = str(
            src_node.get("label")
            or (case_row.get("action") if case_row else "")
            or action_id
            or nid
        )
        bp_node_id = str(bp_prov.get("source_blueprint_node_id") or src_node.get("source_blueprint_node_id") or "")
        bp_label = str(
            bp_prov.get("blueprint_name")
            or (raw_node_map.get(bp_node_id, {}).get("label") if bp_node_id else "")
            or ""
        )
        node_meta[nid] = {
            "node_id": nid,
            "label": label,
            "app_id": app_id,
            "app_name": _resolve_app_name(app_id, defs, fallback_name=str(run_obj.get("app_name") or "") if run_obj else ""),
            "action_id": action_id,
            "blueprint_node_id": bp_node_id,
            "blueprint_label": bp_label,
            "step_index": idx,
            "step_total": step_total,
        }
    res["node_meta"] = node_meta

    run_active = not interrupted and res.get("state") in {"running", "cancelling", "paused"}
    run_elapsed_ms = _elapsed_ms(res.get("started_at") or "", res.get("ended_at") or "", active=run_active)
    res["total_elapsed_ms"] = run_elapsed_ms
    res["timing_summary"] = {
        "recovery_detected_at": res.get("recovery_detected_at", ""),
        "total_elapsed_ms": run_elapsed_ms,
        "timestamp_source": "host_utc",
        "started_at": res.get("started_at") or "",
        "ended_at": res.get("ended_at") or "",
        "boundaries_note": _TIMING_BOUNDARIES_NOTE,
    }

    review_counts = {
        "confirmed": 0,
        "contradicted": 0,
        "inconclusive": 0,
        "awaiting_review": 0,
        "independently_verified": 0,
    }
    counted_review_rids: set[str] = set()
    current_node_id = ""
    current_stage = ""
    att_history_list = fit.get("attempt_history") if isinstance(fit.get("attempt_history"), list) else []

    def _build_review_obj(rid: str, run_obj: dict | None, *, node_state: str, diag_obj: dict,
                          expected_end: str, evidence_present: bool) -> dict | None:
        if not (rid and run_obj):
            return None
        case_rows = list(run_obj.get("case_rows") or [])
        case_row = case_rows[0] if case_rows else None
        obs_states = diag_obj.get("observed_states") or []
        # A failure or missing state observation does not prove the opposite.
        expected_state_observed = True if expected_end and expected_end in obs_states else None
        pract_review = case_row.get("operator_review") if case_row else None
        indep_verified = bool(
            case_row and (case_row.get("independent_corroboration") or {}).get("corroborated")
        )
        return {
            "available": fit_channel == "physical" and bool(run_obj.get("operator_review_available")),
            "run_id": rid,
            "attempt_id": str(run_obj.get("attempt_id") or ""),
            "step_id": str(case_row["id"]) if case_row else "",
            "subject_sha256": str(case_row.get("verification_subject_sha256") or "") if case_row else "",
            "execution_returned": bool(
                node_state == "passed" or (
                    diag_obj.get("execution_stage") in {"activity_returned", "activity_observed_completed"}
                    and node_state != "failed"
                    and diag_obj.get("outcome_status") not in {"uncertain_outcome", "partial_completion", "digest_mismatch"}
                )
            ),
            "expected_state_observed": expected_state_observed,
            "evidence_captured": bool(evidence_present),
            "practitioner_review": dict(pract_review) if isinstance(pract_review, dict) else None,
            "independently_verified": indep_verified,
        }

    def _tally_review_obj(rev_obj: dict | None) -> None:
        if not isinstance(rev_obj, dict):
            return
        rid = str(rev_obj.get("run_id") or "")
        if not rid or rid in counted_review_rids:
            return
        counted_review_rids.add(rid)
        if rev_obj.get("independently_verified"):
            review_counts["independently_verified"] += 1
        pract_review = rev_obj.get("practitioner_review")
        if isinstance(pract_review, dict):
            vo = str(pract_review.get("verification_outcome") or "")
            if vo in {"confirmed", "contradicted", "inconclusive"}:
                review_counts[vo] += 1
        elif rev_obj.get("available") and rev_obj.get("subject_sha256"):
            review_counts["awaiting_review"] += 1

    for nid in ordered_ids:
        node = res["nodes"].get(nid)
        if node is None:
            continue
        diag = node_diags.get(nid) if isinstance(node_diags.get(nid), dict) else {}
        meta = node_meta[nid]
        rid = str(node.get("run_id") or "")
        run_obj = runs_by_id.get(rid)
        artifacts = list(run_obj.get("artifacts") or []) if run_obj else []

        if not current_node_id and node.get("state") == "running":
            current_node_id = nid
            st = str(diag.get("execution_stage") or "")
            current_stage = _execution_stage_label(st, "running") if st else (str(node.get("outcome") or "") or "Running")

        diag_timing = diag.get("timing") if isinstance(diag.get("timing"), dict) else {}
        node["timing"] = _build_attempt_timing(
            started_at=str(node.get("started_at") or ""),
            ended_at=str(node.get("ended_at") or ""),
            state=str(node.get("state") or ""),
            run_id=rid,
            attempt_id=str((run_obj or {}).get("attempt_id") or ""),
            run_obj=run_obj,
            artifacts=artifacts,
            diag_timing=diag_timing,
            diag=diag,
            screenshot_path=str(node.get("screenshot_path") or ""),
        )

        diag_summary = build_node_diagnostic_summary(node, diag, meta, artifacts=artifacts, run_id=rid)
        if interrupted:
            # Keep the raw diagnostic inputs available as raw facts. Only one
            # exact confirmed report can provide a node-level host time.
            entry = by_node_review.get(nid, [])
            single_return = entry[0] if len(entry) == 1 and entry[0]["status"] == "returned" else None
            diag_summary.update(
                headline=node["recovery_label"], execution_stage="", execution_stage_label="",
                activity_started=None, activity_started_text="See scoped host receipts in the interruption review.",
                known_compatibility_issue=None, retry_allowed_safely=False, recovery_guidance=None,
            )
            node["timing"].update(
                started_at=single_return["admitted_at"] if single_return else "",
                ended_at=single_return["reported_at"] if single_return else "",
                total_elapsed_ms=None, runner_duration_ms=single_return["runner_duration_ms"] if single_return else None,
                navigation_ms=None, activity_ms=None, evidence_ms=None,
            )
        node["diagnostic_summary"] = diag_summary
        prov_entry = fit_provenance.get(nid) if isinstance(fit_provenance.get(nid), dict) else {}
        snap_entry = prov_entry.get("configuration_snapshot") if isinstance(prov_entry.get("configuration_snapshot"), dict) else None
        node["configuration_snapshot"] = snap_entry
        if isinstance(prov_entry.get("intended_activity"), dict) and prov_entry["intended_activity"].get("available"):
            node["intended_activity"] = copy.deepcopy(prov_entry["intended_activity"])
        else:
            node["intended_activity"] = {
                "available": False,
                "summary": "",
                "compact": "",
                "unavailable_reason": "Intended activity details are unavailable for this historical execution.",
                "scenario_revision": run_rev_num,
                "source": "unavailable",
            }
        if snap_entry and snap_entry.get("device_alias"):
            node["device_label_snapshot"] = str(snap_entry["device_alias"])
        evidence_list = diag_summary["evidence"]
        node["evidence"] = evidence_list
        node["native_artifacts"] = [
            {
                "run_id": rid,
                "index": idx_a,
                "kind": str(art.get("kind") or "Artifact"),
                "name": str(art.get("name") or (Path(art["path"]).name if art.get("path") else f"artefact-{idx_a}")),
                "bytes": art.get("size") if art.get("size") is not None else art.get("bytes"),
                "sha256": str(art.get("sha256") or ""),
                "download_url": f"/api/runs/{rid}/artifacts/{idx_a}/download",
            }
            for idx_a, art in enumerate(artifacts)
            if isinstance(art, dict) and rid
        ]

        expected_end = (
            node.get("expected_end_state")
            or diag.get("predicted_end_state")
            or (step_plan_map.get(nid) or {}).get("expected_end_state")
            or ""
        )
        review_obj = _build_review_obj(
            rid, run_obj,
            node_state=str(node.get("state") or ""),
            diag_obj=diag,
            expected_end=expected_end,
            evidence_present=bool(evidence_list or node.get("screenshot_path")),
        )
        node["review"] = review_obj
        _tally_review_obj(review_obj)

        raw_reps = fit_rep_outcomes.get(nid)
        if not isinstance(raw_reps, list) or not raw_reps:
            raw_reps = [
                {
                    "iteration": att.get("iteration", 1),
                    "action_iteration": att.get("action_iteration", 1),
                    "action_iteration_total": att.get("action_iteration_total", 1),
                    "action_iteration_id": att.get("action_iteration_id", ""),
                    "attempt": att.get("attempt", 1),
                    "state": att.get("state", ""),
                    "outcome_status": att.get("outcome_status", ""),
                    "outcome": att.get("reason", ""),
                    "error": "",
                    "run_id": att.get("run_id", ""),
                    "started_at": att.get("started_at", ""),
                    "ended_at": att.get("ended_at", ""),
                    "evidence_persisted": bool(att.get("evidence_persisted")),
                    "exit_code": att.get("exit_code"),
                }
                for att in att_history_list
                if isinstance(att, dict) and att.get("node_id") == nid and att.get("attempted", True) is not False
            ]
        hydrated_reps: list[dict] = []
        for rep in raw_reps:
            if not isinstance(rep, dict):
                continue
            rep_entry = dict(rep)
            rep_rid = str(rep_entry.get("run_id") or "")
            rep_run_obj = runs_by_id.get(rep_rid)
            rep_rev = _build_review_obj(
                rep_rid, rep_run_obj,
                node_state=str(rep_entry.get("state") or ""),
                diag_obj={},
                expected_end=expected_end,
                evidence_present=bool(rep_run_obj and (rep_run_obj.get("artifacts") or rep_entry.get("evidence_persisted"))),
            )
            rep_entry["review"] = rep_rev
            rep_artifacts = (rep_run_obj or {}).get("artifacts") if rep_run_obj else None
            rep_entry["evidence"] = _build_evidence_items({}, {}, artifacts=rep_artifacts, run_id=rep_rid)
            rep_entry["timing"] = _build_attempt_timing(
                started_at=str(rep_entry.get("started_at") or ""),
                ended_at=str(rep_entry.get("ended_at") or ""),
                state=str(rep_entry.get("state") or ""),
                run_id=rep_rid,
                attempt_id=str(rep_entry.get("action_iteration_id") or (rep_run_obj or {}).get("attempt_id") or ""),
                run_obj=rep_run_obj,
                artifacts=list(rep_artifacts or []),
                diag_timing=diag_timing if (len(raw_reps) == 1 and rep_rid and rep_rid == rid) else None,
                diag=diag if (len(raw_reps) == 1 and rep_rid and rep_rid == rid) else None,
                screenshot_path=str(node.get("screenshot_path") or "") if (len(raw_reps) == 1 and rep_rid == rid) else "",
            )
            _tally_review_obj(rep_rev)
            hydrated_reps.append(rep_entry)
        node["repetition_outcomes"] = hydrated_reps
        node["attempts"] = hydrated_reps
        earlier_reps = hydrated_reps[:-1]

        def _rep_verdict(r: dict) -> str:
            return str((((r.get("review") or {}).get("practitioner_review") or {}).get("verification_outcome") or ""))

        node["repetition_summary"] = {
            "total": len(hydrated_reps),
            "passed": sum(1 for r in hydrated_reps if r.get("state") == "passed"),
            "failed": sum(1 for r in hydrated_reps if r.get("state") == "failed"),
            "inconclusive": sum(1 for r in hydrated_reps if r.get("state") == "inconclusive"),
            "cancelled": sum(1 for r in hydrated_reps if r.get("state") == "cancelled"),
            "skipped": sum(1 for r in hydrated_reps if r.get("state") == "skipped"),
            "contradicted": sum(1 for r in hydrated_reps if _rep_verdict(r) == "contradicted"),
            "has_earlier_failure": any(r.get("state") == "failed" for r in earlier_reps),
            "has_earlier_review": any(r.get("state") == "inconclusive" for r in earlier_reps),
            "has_earlier_rejection": any(_rep_verdict(r) == "contradicted" for r in earlier_reps),
            "has_earlier_inconclusive_review": any(_rep_verdict(r) == "inconclusive" for r in earlier_reps),
            "has_any_failure": any(r.get("state") == "failed" for r in hydrated_reps),
            "has_any_review": any(r.get("state") == "inconclusive" for r in hydrated_reps),
            "has_any_rejection": any(_rep_verdict(r) == "contradicted" for r in hydrated_reps),
        }

    if interrupted:
        # Only describe selection scope if the saved selection is independently
        # established, and never put a raw admission or legacy record outside it.
        exclusions = []
        if res["execution_mode"] == "selected" and view["plan_scope"] == "frozen_revision":
            protected = set(res["ordered_node_ids"]) | set(by_node_review) | set(fit_rep_outcomes)
            protected.update(att["node_id"] for att in att_history_list
                             if isinstance(att, dict) and isinstance(att.get("node_id"), str))
            recorded = set(id_order(fit.get("excluded_node_ids")) or [])
            for n in frozen["nodes"]:
                nid = n["id"]
                # No claim about omitted blueprint containers or their children.
                if n.get("kind", "action") == "action" and nid in recorded and nid not in protected:
                    exclusions.append({**{k: n.get(k, "") for k in ("id", "label", "app_id", "action_id", "device_id")},
                                       "node_id": nid, "reason": "excluded_by_selection"})
        res["excluded_nodes"] = fit["excluded_nodes"] = exclusions
        res["excluded_node_ids"] = fit["excluded_node_ids"] = [x["id"] for x in exclusions]
    else:
        res["excluded_nodes"] = [
            {**x, "node_id": str(x.get("node_id") or x.get("id") or "")}
            if isinstance(x, dict) else x
            for x in (fit.get("excluded_nodes") or [])
        ]
        res["excluded_node_ids"] = list(fit.get("excluded_node_ids") or [
            x["id"] for x in res["excluded_nodes"] if isinstance(x, dict) and x.get("id")])
    unattempted_set = {
        str(att.get("node_id"))
        for att in att_history_list
        if isinstance(att, dict) and att.get("node_id") and att.get("attempted") is False
    }
    res["unattempted_node_ids"] = [
        nid for nid in ordered_ids
        if (res["nodes"].get(nid) or {}).get("state") in {"skipped", "cancelled", "pending", "not_attempted"}
        or nid in unattempted_set
    ]
    if interrupted:
        # Missing receipts and scheduler bookkeeping never prove non-dispatch.
        res["unattempted_node_ids"] = [nid for nid in ordered_ids if nid in by_node_review
                                       and {e["status"] for e in by_node_review[nid]} == {"stopped"}]
    res["current_node_id"] = current_node_id
    res["current_stage"] = current_stage
    res["review_counts"] = review_counts
    if review_counts["contradicted"] > 0:
        review_status = "contradicted"
        review_summary = f"{review_counts['contradicted']} step(s) rejected by practitioner review"
    elif review_counts["inconclusive"] > 0:
        review_status = "inconclusive"
        review_summary = f"{review_counts['inconclusive']} step(s) marked inconclusive by practitioner review"
    elif review_counts["awaiting_review"] > 0:
        review_status = "awaiting_review"
        review_summary = f"{review_counts['awaiting_review']} step(s) awaiting practitioner review"
    elif review_counts["independently_verified"] > 0 and review_counts["confirmed"] == 0:
        review_status = "independently_verified"
        review_summary = f"{review_counts['independently_verified']} step(s) independently verified"
    elif review_counts["confirmed"] > 0:
        review_status = "confirmed"
        review_summary = f"{review_counts['confirmed']} step(s) practitioner confirmed"
    else:
        review_status = "not_applicable"
        review_summary = "No practitioner review records attached"
    res["review_status"] = review_status
    res["review_summary"] = review_summary
    res["verification_status"] = _reconcile_verification_status(str(res.get("state") or ""), review_status, review_counts)
    if isinstance(res.get("fitness"), dict):
        res["fitness"]["verification_status"] = res["verification_status"]
    return res
