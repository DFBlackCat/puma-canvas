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


def describe(saved, expanded, devices, fingerprint, bench_profile=None, *, now=None, direct_local_run=False):
    """Pure projection. Return no raw serial, session, input value or condition text."""
    from puma_canvas.engine.models import normalize_scenario
    from puma_canvas.engine.validator import _topological_waves
    from puma_canvas.normal_bench import ACTION, CHROME, SUPPORTED, check_plan, is_v2_profile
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
    sealed_rules = []
    for e in edges:
        cond = e.get("condition", "")
        rule = _RULE.get(cond, "returned_text_condition" if cond.startswith("if_contains:") else "unsupported_condition")
        cond_digest = _sha(cond) if cond else ""
        deps.append({"from": e["from"], "to": e["to"], "requires": rule})
        sealed_rules.append({"from": e["from"], "to": e["to"], "requires": rule, "condition_digest": cond_digest})
        if rule == "unsupported_condition":
            problems.append("unsupported_edge_condition")
    has_v2_profile = is_v2_profile(bench_profile)
    facts, action_kinds, node_policies = {}, [], {}
    v2_actions = (bench_profile.get("allowed_actions") or []) if has_v2_profile else []
    for n in nodes:
        aid = (n.get("app_id"), n.get("action_id"))
        did = n.get("device_id") or ""
        tdid = n.get("target_device_id") or ""
        p = devices.get(did) or {}
        if did:
            actors.add(did)
        bp = n.get("blueprint_provenance")
        gt = n.get("ground_truth") or {}
        inputs = n.get("inputs") or {}
        session_inputs = n.get("session_inputs") or {}
        rscope = n.get("recipient_scope")
        shape = "outside_current_driver"
        if n.get("kind") == "action" and aid in SUPPORTED and not tdid:
            args = SUPPORTED[aid][2]
            if inputs == args and (n.get("repeat") or {}).get("count", 1) == 1:
                if aid == CHROME and gt.get("capture_screenshot") is False:
                    shape = "owned_chrome_blank_tab"
                elif aid == ACTION:
                    shape = "owned_settings_brightness"
        if not did or not p:
            problems.append("unassigned_phone")
        elif p.get("device_origin") != "physical" or p.get("is_synthetic"):
            problems.append("not_registered_physical")
        if tdid:
            tp = devices.get(tdid)
            if not isinstance(tp, dict):
                problems.append("unassigned_phone")
            elif tp.get("device_origin") != "physical" or tp.get("is_synthetic"):
                problems.append("not_registered_physical")
        action_kinds.append(shape)
        pkg = SUPPORTED[aid][0] if aid in SUPPORTED else ""
        if not pkg and v2_actions:
            for entry in v2_actions:
                if isinstance(entry, dict) and (entry.get("app_id"), entry.get("action_id")) == aid:
                    pkg = entry.get("package", "")
                    break
                if isinstance(entry, (list, tuple)) and len(entry) == 5 and (entry[0], entry[1]) == aid:
                    pkg = entry[2]
                    break
        versions = sorted((str(x.get("app_version") or ""), str(x.get("app_build") or ""))
                          for x in p.get("packages", []) if pkg and x.get("package") == pkg)
        rphone = devices.get(tdid) if tdid else None
        rfacts = ([tdid, rphone.get("serial"), rphone.get("active_epoch_id"), rphone.get("device_origin")]
                  if isinstance(rphone, dict) else ([tdid] if tdid else None))
        facts[n["id"]] = [did, p.get("serial"), p.get("active_epoch_id"), p.get("device_origin"), versions, rfacts]
        bp_ref = _ref(bp)
        capture_policy = {
            "capture_screenshot": bool(gt.get("capture_screenshot", False)),
            "record_gtl": bool(gt.get("record_gtl", False)),
            "tag_digest": _sha(gt.get("tag", "")) if gt.get("tag") else "",
        }
        input_policy = {
            "saved": bool(inputs),
            "keys": sorted(str(k) for k in inputs.keys()),
            "digest": _sha(inputs) if inputs else "",
            "session_inputs": _ref(session_inputs),
            "recipient_scope": _ref(rscope),
        }
        node_policies[n["id"]] = {
            "blueprint_provenance_digest": bp_ref["digest"],
            "device_binding": {
                "device": _ref(did),
                "target_device": _ref(tdid),
            },
            "capture_policy": capture_policy,
            "input_policy": input_policy,
            "repeat": n.get("repeat") or {},
        }
        rows.append({
            "id": n["id"],
            "role": n.get("device_role_id") or (bp or {}).get("role_id") or "",
            "target": _ref(did),
            "target_device": _ref(tdid),
            "provider_shape": shape,
            "blueprint_provenance": bp_ref,
            "capture_policy": {
                "capture_screenshot": capture_policy["capture_screenshot"],
                "record_gtl": capture_policy["record_gtl"],
            },
            "input_policy": {
                "saved": input_policy["saved"],
                "keys": input_policy["keys"],
                "digest": input_policy["digest"],
                "recipient_scope": input_policy["recipient_scope"],
            },
            "dependencies": [d for d in deps if d["to"] == n["id"]],
        })
    if not nodes:
        problems.append("empty_plan")
    content = {
        "schema": SCHEMA,
        "saved": normalize_scenario(saved),
        "expanded": expanded,
        "fingerprint": fingerprint,
        "local_phone_facts": facts,
        "rules": sealed_rules,
        "node_policies": node_policies,
    }
    plan_digest = _sha(content)
    v2_covers_plan = False
    if has_v2_profile:
        try:
            check_plan(expanded, devices, bench_profile, plan_digest=plan_digest, now=now)
        except PermissionError:
            problems.append("v2_bench_profile_does_not_cover_plan")
        else:
            v2_covers_plan = bool(nodes) and "unassigned_phone" not in problems and "not_registered_physical" not in problems
    is_direct = bool(direct_local_run and bench_profile is None)
    if v2_covers_plan:
        for row in rows:
            if row["provider_shape"] == "outside_current_driver":
                row["provider_shape"] = "v2_bench_covered"
    elif is_direct:
        for row in rows:
            if row["provider_shape"] == "outside_current_driver":
                row["provider_shape"] = "direct_local_android"
    else:
        for n, shape in zip(nodes, action_kinds):
            if shape == "outside_current_driver":
                problems.append("unsupported_action_or_inputs")
            if n.get("blueprint_provenance"):
                problems.append("blueprint_not_reviewed_by_current_driver")
        if edges:
            problems.append("linked_physical_actions_not_qualified")
        if len(nodes) > 1 and (len(nodes) != 2 or len(actors) != 2 or set(action_kinds) != {"owned_chrome_blank_tab"}):
            problems.append("additional_physical_operation_not_qualified")
    problems = list(dict.fromkeys(problems))
    driver_shape = "outside_scope" if problems else ("direct_local_android" if is_direct else "requires_existing_bench")
    return {"schema": SCHEMA, "scenario_id": saved["id"], "revision": saved["revision"],
            "digest": plan_digest, "steps": rows, "dependencies": deps, "waves": waves,
            "blockers": problems, "driver_shape": driver_shape,
            "execution_authorized": False, "observation": "not_checked"}


def require_match(received, fresh):
    if not isinstance(received, str) or not _HEX.fullmatch(received) or received != fresh["digest"]:
        raise OwnedPlanChanged("The saved plan, its dependencies or the assigned phone changed. Review it again.")
    return fresh


def current(scenario_id, revision, *, expected=None, candidate=None, checked_fingerprint=None, bench_profile=None, direct_local_run=False):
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
    manifest = describe(saved, graph, devices, stamp, bench_profile=bench_profile, direct_local_run=direct_local_run)
    return require_match(expected, manifest) if expected is not None else manifest


def recheck_worker(scenario_id, revision, expected, *, bench_profile=None, direct_local_run=False):
    """No changed revision/phone can be silently adopted by a queued or waiting worker."""
    import workbench as wb
    try:
        return current(scenario_id, revision, expected=expected, bench_profile=bench_profile, direct_local_run=direct_local_run)
    except (LookupError, ValueError, wb.ConflictError) as error:
        raise OwnedPlanChanged("The saved plan changed before the next action. Review the latest revision; no action was retried.") from error
