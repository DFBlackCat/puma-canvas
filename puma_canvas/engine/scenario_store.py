"""Revision-preserving scenario repository"""

from __future__ import annotations

import action_catalog
import farm_domain
import json
import workbench as wb


def save_scenario(raw: dict) -> dict:
    """Persist a scenario graph and create an immutable revision snapshot."""
    from scenario_engine import (
        normalize_scenario,
    )
    farm_domain.reject_secrets(raw)
    scn = normalize_scenario(raw)
    check_name_collision = bool(raw.get("check_name_collision", False))
    confirm_overwrite = bool(raw.get("confirm_overwrite", False))
    overwrite_existing_id = str(raw.get("overwrite_existing_id") or "").strip()
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if confirm_overwrite and overwrite_existing_id:
            overwrite_row = db.execute(
                "SELECT id FROM scenarios WHERE id = ?",
                (overwrite_existing_id,),
            ).fetchone()
            if overwrite_row is None:
                raise wb.ConflictError(
                    "The existing scenario was removed before overwrite. Save again to create it."
                )
            scn["id"] = overwrite_existing_id
        elif check_name_collision and not confirm_overwrite:
            dup = db.execute(
                """SELECT id, name, revision, updated_at
                   FROM scenarios
                   WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) AND id != ?
                   ORDER BY updated_at DESC
                   LIMIT 1""",
                (scn["name"], scn["id"]),
            ).fetchone()
            if dup is not None:
                raise wb.ConflictError(
                    f"A scenario named '{dup['name']}' already exists in Library. Are you sure you want to overwrite it?",
                    current={
                        "conflict_type": "name_collision",
                        "kind": "scenario",
                        "existing": {
                            "id": dup["id"],
                            "name": dup["name"],
                            "revision": int(dup["revision"]),
                            "updated_at": dup["updated_at"],
                        },
                    },
                )
        existing = db.execute("SELECT revision, body, created_at FROM scenarios WHERE id = ?", (scn["id"],)).fetchone()
        max_rev_row = db.execute(
            "SELECT COALESCE(MAX(revision), 0) AS max_rev FROM scenario_revisions WHERE scenario_id = ?",
            (scn["id"],),
        ).fetchone()
        expected_rev = raw.get("expected_revision")
        if expected_rev is not None:
            if existing is None:
                raise wb.ConflictError("This scenario is no longer saved. Save a copy instead of restoring a deleted plan.")
            if type(expected_rev) is not int or expected_rev != existing["revision"]:
                cur_body = json.loads(existing["body"]) if existing["body"] else None
                raise wb.ConflictError(
                    f"Scenario '{scn['name']}' was updated to revision r{existing['revision']} elsewhere. Reload before overwriting.",
                    current=cur_body,
                )
        cur_rev = int(existing["revision"]) if existing else 0
        hist_rev = int(max_rev_row["max_rev"] or 0) if max_rev_row else 0
        rev = max(cur_rev, hist_rev) + 1
        created_at = existing["created_at"] if existing else ts
        scn["revision"] = rev
        scn["updated_at"] = ts
        scn["created_at"] = created_at
        payload = json.dumps(scn, ensure_ascii=False)
        db.execute(
            """INSERT INTO scenarios(id, name, revision, seed, body, updated_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, revision=excluded.revision, seed=excluded.seed,
                 body=excluded.body, updated_at=excluded.updated_at""",
            (scn["id"], scn["name"], rev, scn["seed"], payload, ts, created_at),
        )
        db.execute(
            "INSERT INTO scenario_revisions(scenario_id, revision, name, body, saved_at) VALUES (?, ?, ?, ?, ?)",
            (scn["id"], rev, scn["name"], payload, ts),
        )
    return scn


def list_scenarios(devs: dict[str, dict] | None = None) -> list[dict]:
    from scenario_engine import (
        latest_execution_for_scenario,
        scenario_fingerprint,
    )
    if devs is None:
        devs = {d["id"]: d for d in wb.devices()}
    defs = action_catalog.definitions(wb.RESEARCH)
    out = []
    profile_cache: dict = {}
    with wb.transaction() as db:
        rows = db.execute("SELECT id, name, revision, seed, body, updated_at, created_at FROM scenarios ORDER BY updated_at DESC").fetchall()
        for r in rows:
            body = json.loads(r["body"])
            try:
                fp = scenario_fingerprint(body, devs=devs, defs=defs, db=db, profile_cache=profile_cache) if body.get("nodes") else ""
            except (ValueError, LookupError):
                fp = ""
            le = latest_execution_for_scenario(r["id"], current_fingerprint=fp, db=db)
            if le and le.get("stale"):
                list_t_st = "stale_test"
            elif le and le.get("verification_status") in {"rejected", "contradicted"}:
                list_t_st = "rejected"
            elif le and (le.get("status") == "failed" or le.get("state") == "failed"):
                list_t_st = "failed"
            elif le and (le.get("status") == "passed" or le.get("state") == "completed"):
                list_t_st = "tested"
            elif le:
                list_t_st = str(le.get("status") or le.get("state") or "untested")
            else:
                list_t_st = "untested"
            out.append({
                "id": r["id"],
                "name": r["name"],
                "revision": r["revision"],
                "seed": r["seed"],
                "node_count": len(body.get("nodes", [])),
                "edge_count": len(body.get("edges", [])),
                "test_status": list_t_st,
                "updated_at": r["updated_at"],
                "created_at": r["created_at"],
            })
    return out


def get_scenario(scenario_id: str) -> dict:
    from scenario_engine import (
        latest_test_for_scenario,
        normalize_scenario,
        scenario_fingerprint,
    )
    with wb.transaction() as db:
        row = db.execute("SELECT body FROM scenarios WHERE id = ?", (scenario_id,)).fetchone()
    if not row:
        raise LookupError("Scenario not found.")
    scn = normalize_scenario(json.loads(row["body"]))
    if scn["nodes"]:
        devs = {d["id"]: d for d in wb.devices()}
        defs = action_catalog.definitions(wb.RESEARCH)
        profile_cache: dict = {}
        with wb.transaction() as db:
            fp = scenario_fingerprint(scn, devs=devs, defs=defs, db=db, profile_cache=profile_cache)
            scn["fingerprint"] = fp
            scn["latest_test"] = latest_test_for_scenario(scn["id"], current_fingerprint=fp, db=db)
    return scn


def rename_scenario(scenario_id: str, new_name: str) -> dict:
    """Rename a saved scenario in place while preserving its revision history."""
    sid = str(scenario_id or "").strip()
    if not sid:
        raise ValueError("Scenario ID is required.")
    clean_name = str(new_name or "").strip()
    if not clean_name:
        raise ValueError("Scenario name cannot be empty.")
    if len(clean_name) > 120:
        raise ValueError("Scenario name must be 120 characters or fewer.")
    farm_domain.reject_secrets({"name": clean_name})
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT id, name, revision, body FROM scenarios WHERE id = ?",
            (sid,),
        ).fetchone()
        if row is None:
            raise LookupError("Scenario not found.")
        dup = db.execute(
            """SELECT id, name FROM scenarios
               WHERE LOWER(TRIM(name)) = LOWER(TRIM(?)) AND id != ?
               LIMIT 1""",
            (clean_name, sid),
        ).fetchone()
        if dup is not None:
            raise wb.ConflictError(f"A scenario named '{dup['name']}' already exists in Library.")
        old_name = str(row["name"] or "")
        body = json.loads(row["body"]) if row["body"] else {}
        body["name"] = clean_name
        body["updated_at"] = ts
        payload = json.dumps(body, ensure_ascii=False)
        db.execute(
            "UPDATE scenarios SET name = ?, body = ?, updated_at = ? WHERE id = ?",
            (clean_name, payload, ts, sid),
        )
        return {
            "id": sid,
            "name": clean_name,
            "previous_name": old_name,
            "revision": int(row["revision"]),
            "updated_at": ts,
        }


def delete_scenario(scenario_id: str) -> None:
    with wb.transaction() as db:
        if not db.execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,)).rowcount:
            raise LookupError("Scenario not found.")


def template_to_scenario(template_id: str, revision: int = 0) -> dict:
    """Convert an existing Workbench template into an Infinite Canvas scenario graph."""
    from scenario_engine import (
        normalize_scenario,
    )
    if not revision:
        tlist = [t for t in wb.templates() if t["id"] == template_id]
        if not tlist:
            raise LookupError("Template not found.")
        tpl = tlist[0]
    else:
        tpl = wb.get_template(template_id, revision)
    defs = action_catalog.definitions(wb.RESEARCH)
    app_id = tpl.get("app_id", "firefox")
    nodes, edges = [], []
    for idx, step in enumerate(tpl.get("steps", []), 1):
        nid = f"n-{idx}"
        if isinstance(step, str):
            action_id = step
            label = wb.CASE_LABELS.get(step, step)
            inputs = {}
            expected = wb.CASES.get(step, ("", ""))[1]
            check = "manual"
            target = ""
            screenshot = True
        else:
            action_id = step.get("action", "")
            label = step.get("label", action_id)
            inputs = dict(step.get("inputs") or {})
            expected = step.get("expected", "")
            check = step.get("check", "manual")
            target = step.get("target", "")
            screenshot = bool(step.get("screenshot", True))
        nodes.append({
            "id": nid, "kind": "action", "app_id": app_id, "action_id": action_id,
            "label": label, "device_id": "", "x": 120 + (idx - 1) * 230, "y": 220,
            "inputs": inputs, "session_inputs": dict(tpl.get("session_inputs") or {}),
            "assertions": {"check": check, "target": target, "expected": expected},
            "ground_truth": {"capture_screenshot": screenshot, "record_gtl": True, "tag": ""},
        })
        if idx > 1:
            edges.append({"id": f"e-{idx-1}", "from": f"n-{idx-1}", "to": nid, "condition": "always"})
    return normalize_scenario({"name": tpl["name"], "nodes": nodes, "edges": edges})
