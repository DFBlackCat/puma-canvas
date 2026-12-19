"""Describe and seal the exact saved graph around the existing owned handset adapter.

A shape match is not transport qualification, operator consent, an observation or
authority to dispatch any node. The original bench and one-use checks remain required.
"""
import hashlib
import json
import re

SCHEMA = "canvas.owned-saved-plan/1"
_HEX = re.compile(r"[0-9a-f]{64}")
_RULE = {"always": "predecessor_finished", "on_success": "success_condition",
         "on_failure": "failure_condition"}


class OwnedPlanChanged(PermissionError):
    """Visible, scope-limited reason for stopping before another owned action."""


def _sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _ref(value):
    return {"saved": bool(value), "digest": _sha(value) if value else ""}


def describe(saved, expanded, devices, fingerprint):
    """Pure projection. Return no raw serial, session, input value or condition text."""
    from puma_canvas.engine.models import normalize_scenario
    from puma_canvas.engine.validator import _topological_waves
    from puma_canvas.normal_bench import ACTION, CHROME, SUPPORTED
    if (not isinstance(saved, dict) or not isinstance(saved.get("id"), str)
            or type(saved.get("revision")) is not int or saved["revision"] < 1
            or not isinstance(fingerprint, str) or not _HEX.fullmatch(fingerprint)):
        raise ValueError("Review a saved plan revision with a checked fingerprint.")
    if (expanded.get("id"), expanded.get("revision")) != (saved["id"], saved["revision"]):
        raise ValueError("The expanded plan does not belong to this saved revision.")
    nodes = expanded.get("nodes") or []
    edges = expanded.get("edges") or []
    actors, problems, rows, deps = set(), [], [], []
    keys = [n["id"] for n in nodes]
    if len(keys) != len(set(keys)) or any(e["from"] not in keys or e["to"] not in keys for e in edges):
        raise ValueError("The saved plan has an unresolved step or link.")
    waves, cycle = _topological_waves(nodes, edges)
    if cycle:
        raise ValueError("A circular plan cannot define an execution order.")
    for e in edges:
        cond = e.get("condition", "")
        rule = _RULE.get(cond, "returned_text_condition" if cond.startswith("if_contains:") else "unsupported_condition")
        deps.append({"from": e["from"], "to": e["to"], "requires": rule})
    facts, action_kinds = {}, []
    for n in nodes:
        aid = (n.get("app_id"), n.get("action_id"))
        did = n.get("device_id") or ""
        p = devices.get(did) or {}
        if did:
            actors.add(did)
        shape = "outside_current_driver"
        if n.get("kind") == "action" and aid in SUPPORTED and not n.get("target_device_id"):
            args = SUPPORTED[aid][2]
            if (n.get("inputs") or {}) == args and (n.get("repeat") or {}).get("count", 1) == 1:
                if aid == CHROME and (n.get("ground_truth") or {}).get("capture_screenshot") is False:
                    shape = "owned_chrome_blank_tab"
                elif aid == ACTION:
                    shape = "owned_settings_brightness"
        if shape == "outside_current_driver":
            problems.append("unsupported_action_or_inputs")
        if not did or not p:
            problems.append("unassigned_phone")
        elif p.get("device_origin") != "physical" or p.get("is_synthetic"):
            problems.append("not_registered_physical")
        if n.get("blueprint_provenance"):
            problems.append("blueprint_not_reviewed_by_current_driver")
        action_kinds.append(shape)
        pkg = SUPPORTED[aid][0] if aid in SUPPORTED else ""
        versions = sorted((str(x.get("app_version") or ""), str(x.get("app_build") or ""))
                          for x in p.get("packages", []) if pkg and x.get("package") == pkg)
        facts[n["id"]] = [did, p.get("serial"), p.get("active_epoch_id"), p.get("device_origin"), versions]
        rows.append({"id": n["id"], "role": n.get("device_role_id") or
                     (n.get("blueprint_provenance") or {}).get("role_id") or "",
                     "target": _ref(did), "provider_shape": shape,
                     "dependencies": [d for d in deps if d["to"] == n["id"]]})
    if edges:
        problems.append("linked_physical_actions_not_qualified")
    if not nodes:
        problems.append("empty_plan")
    if len(nodes) > 1 and (len(nodes) != 2 or len(actors) != 2 or set(action_kinds) != {"owned_chrome_blank_tab"}):
        problems.append("additional_physical_operation_not_qualified")
    problems = list(dict.fromkeys(problems))
    content = {"schema": SCHEMA, "saved": normalize_scenario(saved), "expanded": expanded,
               "fingerprint": fingerprint, "local_phone_facts": facts, "rules": deps}
    return {"schema": SCHEMA, "scenario_id": saved["id"], "revision": saved["revision"],
            "digest": _sha(content), "steps": rows, "dependencies": deps, "waves": waves,
            "blockers": problems, "driver_shape": "outside_scope" if problems else "requires_existing_bench",
            "execution_authorized": False, "observation": "not_checked"}


def require_match(received, fresh):
    if not isinstance(received, str) or not _HEX.fullmatch(received) or received != fresh["digest"]:
        raise OwnedPlanChanged("The saved plan, its dependencies or the assigned phone changed. Review it again.")
    return fresh


def current(scenario_id, revision, *, expected=None, candidate=None, checked_fingerprint=None):
    """Refresh using stored local data only; never call ADB, Appium, a device or an action."""
    import scenario_engine as engine
    import workbench as wb
    if not isinstance(scenario_id, str) or not scenario_id or type(revision) is not int:
        raise ValueError("Choose the exact saved plan and revision.")
    with wb.transaction() as db:
        row = db.execute("SELECT revision,body FROM scenarios WHERE id=?", (scenario_id,)).fetchone()
    if not row:
        raise LookupError("The saved plan was not found.")
    if row["revision"] != revision:
        raise wb.ConflictError("The saved plan revision changed. Open it again.")
    saved = engine.normalize_scenario(json.loads(row["body"]))
    if candidate is not None and engine.normalize_scenario(saved) != engine.normalize_scenario(candidate):
        raise wb.ConflictError("The draft differs from the saved plan. Save before reviewing it.")
    devices = {d["id"]: d for d in wb.devices()}
    graph = engine.expand_scenario_blueprints(saved)
    # Use the same captured inventory for the checked fingerprint and the seal.
    stamp = checked_fingerprint or engine.scenario_fingerprint(graph, devs=devices, already_expanded=True)
    manifest = describe(saved, graph, devices, stamp)
    return require_match(expected, manifest) if expected is not None else manifest


def recheck_worker(scenario_id, revision, expected):
    """No changed revision/phone can be silently adopted by a queued or waiting worker."""
    import workbench as wb
    try:
        return current(scenario_id, revision, expected=expected)
    except (LookupError, ValueError, wb.ConflictError) as error:
        raise OwnedPlanChanged("The saved plan changed before the next action. Review the latest revision; no action was retried.") from error
