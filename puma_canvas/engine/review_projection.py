"""Read-only practitioner and independent verification summaries"""

from __future__ import annotations

import json
import workbench as wb


def _collect_reviews_for_run_ids(run_ids: list[str]) -> tuple[dict[str, int], str, str, dict[str, str]]:
    """Tally deduplicated practitioner review outcomes and return per-run-id outcomes."""
    counts = {
        "confirmed": 0,
        "contradicted": 0,
        "inconclusive": 0,
        "awaiting_review": 0,
        "independently_verified": 0,
        "unavailable_results": 0,
    }
    per_run: dict[str, str] = {}
    seen: set[str] = set()
    for raw in run_ids:
        rid = str(raw or "").strip()
        if not rid or rid in seen:
            continue
        seen.add(rid)
        try:
            run_obj = wb.get_run(rid)
        except LookupError:
            counts["unavailable_results"] += 1
            continue
        case_rows = list(run_obj.get("case_rows") or [])
        case_row = case_rows[0] if case_rows else None
        is_ind_ver = bool(case_row and (case_row.get("independent_corroboration") or {}).get("corroborated"))
        if is_ind_ver:
            counts["independently_verified"] += 1
        pract = case_row.get("operator_review") if case_row else None
        if isinstance(pract, dict):
            vo = str(pract.get("verification_outcome") or "")
            if vo in {"confirmed", "contradicted", "inconclusive"}:
                counts[vo] += 1
                per_run[rid] = "independently_verified" if (vo == "confirmed" and is_ind_ver) else vo
        elif bool(run_obj.get("operator_review_available")) and case_row and case_row.get("verification_subject_sha256"):
            counts["awaiting_review"] += 1
            per_run[rid] = "independently_verified" if is_ind_ver else "awaiting_review"
        elif is_ind_ver:
            per_run[rid] = "independently_verified"

    if counts["contradicted"] > 0:
        return counts, "contradicted", f"{counts['contradicted']} step(s) rejected by practitioner review", per_run
    if counts["inconclusive"] > 0:
        return counts, "inconclusive", f"{counts['inconclusive']} step(s) marked inconclusive by practitioner review", per_run
    if counts["awaiting_review"] > 0:
        return counts, "awaiting_review", f"{counts['awaiting_review']} step(s) awaiting practitioner review", per_run
    if counts["independently_verified"] > 0 and counts["confirmed"] == 0:
        return counts, "independently_verified", f"{counts['independently_verified']} step(s) independently verified", per_run
    if counts["confirmed"] > 0:
        return counts, "confirmed", f"{counts['confirmed']} step(s) practitioner confirmed", per_run
    return counts, "not_applicable", "No practitioner review records attached", per_run


def _aggregate_reviews_for_run_ids(run_ids: list[str]) -> tuple[dict[str, int], str, str]:
    """Tally deduplicated practitioner review outcomes and independent verification across run IDs."""
    counts, status, summary, _per_run = _collect_reviews_for_run_ids(run_ids)
    return counts, status, summary


def _summarize_node_review_outcomes(nid_to_rids: dict[str, list[str]], per_run: dict[str, str]) -> dict[str, str]:
    """Resolve the highest-severity practitioner/verification outcome per node ID."""
    rank = {"contradicted": 5, "inconclusive": 4, "awaiting_review": 3, "independently_verified": 2, "confirmed": 1}
    out: dict[str, str] = {}
    for nid, rids in nid_to_rids.items():
        best = ""
        best_r = 0
        for rid in rids:
            st = per_run.get(rid, "")
            r = rank.get(st, 0)
            if r > best_r:
                best = st
                best_r = r
        if best:
            out[nid] = best
    return out


def _reconcile_verification_status(
    run_state: str,
    review_status: str,
    review_counts: dict[str, int],
    *,
    stale: bool = False,
) -> str:
    """Reconcile runner execution state with practitioner review & independent verification."""
    if stale:
        return "stale_test"
    if review_status == "contradicted" or int(review_counts.get("contradicted") or 0) > 0:
        return "rejected"
    if run_state == "failed":
        return "failed"
    if (
        run_state in {"completed_with_review", "running", "cancelling", "cancelled", "paused", "aborted", "needs_review"}
        or review_status == "inconclusive"
        or int(review_counts.get("inconclusive") or 0) > 0
        or int(review_counts.get("unavailable_results") or 0) > 0
    ):
        return "needs_review"
    if run_state in {"completed", "passed"}:
        if review_status == "independently_verified" and int(review_counts.get("awaiting_review") or 0) == 0:
            return "verified_passed"
        if review_status == "confirmed" and int(review_counts.get("awaiting_review") or 0) == 0:
            return "confirmed_passed"
        if review_status == "awaiting_review" or int(review_counts.get("awaiting_review") or 0) > 0:
            return "returned_unconfirmed"
        return "checks_passed"
    return "untested"


def latest_test_for_scenario(scenario_id: str, current_fingerprint: str = "", *, db=None) -> dict | None:
    """Return the latest physical scenario test record with automatic material-change staleness flag."""
    if not scenario_id:
        return None
    if db is not None:
        row = db.execute(
            "SELECT * FROM scenario_tests WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (scenario_id,),
        ).fetchone()
    else:
        with wb.transaction() as tmp_db:
            row = tmp_db.execute(
                "SELECT * FROM scenario_tests WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (scenario_id,),
            ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["confirmed_real_artifacts"] = bool(item.pop("confirmed_real_artifacts", 0))
    item["step_plan"] = json.loads(item.pop("step_plan_json", "[]") or "[]")
    item["step_results"] = json.loads(item.pop("step_results_json", "[]") or "[]")
    item["observed_states"] = json.loads(item.pop("observed_states_json", "{}") or "{}")
    item["device_snapshots"] = json.loads(item.pop("device_snapshots_json", "{}") or "{}")
    item["stale"] = bool(current_fingerprint and item["fingerprint"] != current_fingerprint)
    run_ids = [str(r.get("run_id") or "") for r in item["step_results"] if isinstance(r, dict) and r.get("run_id")]
    rev_counts, rev_status, rev_summary = _aggregate_reviews_for_run_ids(run_ids)
    item["review_counts"] = rev_counts
    item["review_status"] = rev_status
    item["review_summary"] = rev_summary
    item["verification_status"] = _reconcile_verification_status(
        str(item.get("status") or ""), rev_status, rev_counts, stale=item["stale"],
    )
    return item


def latest_execution_for_scenario(scenario_id: str, current_fingerprint: str = "", *, db=None) -> dict | None:
    """Return latest execution summary across complete/repeat/selected/step runs, reconciled with reviews."""
    if not scenario_id:
        return None
    if db is not None:
        r_row = db.execute(
            "SELECT * FROM scenario_runs WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (scenario_id,),
        ).fetchone()
        r_node_rows = (
            db.execute(
                "SELECT node_id, state, run_id FROM scenario_node_runs WHERE scenario_run_id = ?",
                (r_row["id"],),
            ).fetchall()
            if r_row else []
        )
        t_item = latest_test_for_scenario(scenario_id, current_fingerprint=current_fingerprint, db=db)
    else:
        with wb.transaction() as tmp_db:
            r_row = tmp_db.execute(
                "SELECT * FROM scenario_runs WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (scenario_id,),
            ).fetchone()
            r_node_rows = (
                tmp_db.execute(
                    "SELECT node_id, state, run_id FROM scenario_node_runs WHERE scenario_run_id = ?",
                    (r_row["id"],),
                ).fetchall()
                if r_row else []
            )
            t_item = latest_test_for_scenario(scenario_id, current_fingerprint=current_fingerprint, db=tmp_db)

    candidates: list[dict] = []
    if t_item:
        steps = t_item.get("step_results") or []
        statuses = {s.get("status") for s in steps}
        t_rids = [str(s.get("run_id") or "") for s in steps if isinstance(s, dict) and s.get("run_id")]
        t_nid_rids = {
            str(s.get("node_id")): [str(s.get("run_id"))]
            for s in steps if isinstance(s, dict) and s.get("node_id") and s.get("run_id")
        }
        rev_counts, rev_status, rev_summary, per_run = _collect_reviews_for_run_ids(t_rids)
        node_review_outcomes = _summarize_node_review_outcomes(t_nid_rids, per_run)
        v_st = _reconcile_verification_status(
            "failed" if t_item["status"] == "failed" else (
                "completed_with_review" if ("inconclusive" in statuses or t_item["status"] != "passed") else "passed"
            ),
            rev_status,
            rev_counts,
            stale=bool(t_item.get("stale")),
        )
        node_states = {
            str(s.get("node_id")): str(s.get("status") or "")
            for s in steps
            if isinstance(s, dict) and s.get("node_id")
        }
        candidates.append({
            **t_item,
            "kind": "step",
            "state": t_item["status"],
            "verification_status": v_st,
            "review_status": rev_status,
            "review_counts": rev_counts,
            "review_summary": rev_summary,
            "node_states": node_states,
            "node_review_outcomes": node_review_outcomes,
            "timestamp": t_item.get("started_at", ""),
        })
    if r_row:
        fit = json.loads(r_row["fitness_json"] or "{}")
        val = json.loads(r_row["validation_json"] or "{}")
        fp_run = str(fit.get("fingerprint") or val.get("fingerprint") or "")
        # No fingerprint is not a match. Old/imported runs are still inspectable,
        # but their verdict must never appear on the current working graph.
        stale = bool(current_fingerprint and fp_run != current_fingerprint)
        st = r_row["state"]
        rids: list[str] = [str(x or "") for x in json.loads(r_row["run_ids_json"] or "[]")]
        nid_to_rids: dict[str, list[str]] = {}
        for nr in r_node_rows:
            if nr["node_id"] and nr["run_id"]:
                nid_to_rids.setdefault(str(nr["node_id"]), []).append(str(nr["run_id"]))
        for att in fit.get("attempt_history") or []:
            if isinstance(att, dict) and att.get("run_id"):
                rid_s = str(att["run_id"])
                rids.append(rid_s)
                if att.get("node_id"):
                    nid_to_rids.setdefault(str(att["node_id"]), []).append(rid_s)
        for rep_nid, rep_entries in (fit.get("node_repetition_outcomes") or {}).items():
            if isinstance(rep_entries, list):
                for rep in rep_entries:
                    if isinstance(rep, dict) and rep.get("run_id"):
                        rid_s = str(rep["run_id"])
                        rids.append(rid_s)
                        nid_to_rids.setdefault(str(rep_nid), []).append(rid_s)
        rev_counts, rev_status, rev_summary, per_run = _collect_reviews_for_run_ids(rids)
        node_review_outcomes = _summarize_node_review_outcomes(nid_to_rids, per_run)
        v_st = _reconcile_verification_status(st, rev_status, rev_counts, stale=stale)
        node_states = {str(nr["node_id"]): str(nr["state"] or "") for nr in r_node_rows}
        candidates.append({
            "id": r_row["id"],
            "scenario_id": r_row["scenario_id"],
            "scenario_revision": r_row["scenario_revision"],
            "mode": fit.get("execution_mode", "complete"),
            "status": "passed" if st == "completed" else ("failed" if st == "failed" else st),
            "state": st,
            "summary": r_row["summary"],
            **({"recovery_state": "interrupted"} if fit.get("recovery_state") == "interrupted" else {}),
            "stale": stale,
            "fingerprint": fp_run,
            "verification_status": v_st,
            "review_status": rev_status,
            "review_counts": rev_counts,
            "review_summary": rev_summary,
            "node_states": node_states,
            "node_review_outcomes": node_review_outcomes,
            "timestamp": r_row["started_at"],
        })
    if not candidates:
        return None
    candidates.sort(key=lambda c: (c.get("timestamp", ""), 1 if c.get("kind") != "step" else 0), reverse=True)
    return candidates[0]
