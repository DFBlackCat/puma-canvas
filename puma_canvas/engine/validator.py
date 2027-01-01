"""Graph validation with a narrow compatibility bridge to remaining engine services."""

import os
import random
import shutil
import sys
from typing import Any

import action_catalog
import farm_domain
import workbench as wb
from puma_canvas import ios_readiness, version_policy
from .blueprint_compiler import expand_scenario_blueprints
from .models import normalize_scenario
from .manual_checkpoint import RUN_BLOCKED as MANUAL_RUN_BLOCKED, is_manual
from .variable_resolver import _resolve_seeded_value


def _topological_waves(nodes: list[dict], edges: list[dict]) -> tuple[list[list[str]], list[str]]:
    """Compute topological execution waves and detect cycles."""
    node_ids = [n["id"] for n in nodes]
    indeg = {nid: 0 for nid in node_ids}
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    for e in edges:
        src = e.get("from")
        dst = e.get("to")
        if src not in adj or dst not in indeg:
            continue
        adj[src].append(dst)
        indeg[dst] += 1

    waves: list[list[str]] = []
    ready = [nid for nid in node_ids if indeg[nid] == 0]
    visited = set()
    while ready:
        waves.append(list(ready))
        visited.update(ready)
        next_ready = []
        for nid in ready:
            for nxt in adj[nid]:
                indeg[nxt] -= 1
                if indeg[nxt] == 0:
                    next_ready.append(nxt)
        ready = next_ready

    cycle_nodes = [nid for nid in node_ids if nid not in visited]
    return waves, cycle_nodes


def _project_run_review(graph, *, complete):
    """Presentation from the same expanded graph as execution_plan; no dispatch or checks here."""
    rows = []
    for node in graph["nodes"]:
        provenance = node.get("blueprint_provenance") or {}
        rows.append({
            "id": node["id"], "source_node_id": provenance.get("source_blueprint_node_id") or node["id"],
            "kind": node["kind"], "label": node["label"], "app_id": node["app_id"],
            "device_id": node["device_id"], "target_device_id": node.get("target_device_id", ""),
            "role_id": provenance.get("role_id", ""), "internal_step_id": provenance.get("internal_step_id", ""),
            "blueprint_pass": provenance.get("repetition"),
            "repeat": max(1, min(50, int((node.get("repeat") or {}).get("count") or 1))),
        })
    links = []
    for edge in graph["edges"]:
        condition = edge["condition"]
        rule = condition if condition in {"always", "on_success", "on_failure"} else (
            "if_contains" if condition.startswith("if_contains:") else "unknown")
        # The configured comparison text and action inputs are not review metadata.
        links.append({"from": edge["from"], "to": edge["to"], "rule": rule})
    return {"complete": complete, "nodes": rows, "links": links}


def validate_scenario(raw: dict, *, require_live_devices: bool = False, allow_version_drift: bool = False, local_binding_review: bool = False) -> dict:
    """Perform 3-layer static validation: semantic compatibility, configuration completeness, and operational readiness."""
    # Bootstrapping bridge: these services stay in the legacy engine until
    # their state/repository boundaries are migrated. Resolve only per call.
    from scenario_engine import (
        _derive_device_origin, _describe_planned_bindings,
        _pending_reconciliations_for_devices, _precheck_blueprint_nodes, _saved_app_version_finding,
        _simulate_scenario_states, _single_recipient_field, _validate_node_variables,
        get_simulation_executor, latest_execution_for_scenario, latest_test_for_scenario,
        scenario_fingerprint,
    )
    scn = normalize_scenario(raw)
    defs = action_catalog.definitions(wb.RESEARCH)
    state_models = action_catalog.app_state_models(wb.RESEARCH)
    devs = {d["id"]: d for d in wb.devices()}

    sem_errors: list[dict[str, Any]] = []
    draft_thread_nodes = [n for n in scn["nodes"] if (n.get("advanced") or {}).get("thread_review_only")]
    if draft_thread_nodes:
        sem_errors.append({"node_id":draft_thread_nodes[0]["id"],
                           "message":"This thread is a draft. Its receiving-phone checks need manual observation before execution can be planned."})
    sem_warnings: list[dict[str, Any]] = []
    cfg_errors: list[dict[str, Any]] = []
    cfg_warnings: list[dict[str, Any]] = []
    op_errors: list[dict[str, Any]] = []
    op_warnings: list[dict[str, Any]] = []

    node_issues: dict[str, list[str]] = {n["id"]: [] for n in scn["nodes"]}
    node_fixes: dict[str, dict[str, Any]] = {}

    from .phone_roles import unresolved
    for node_id, message in unresolved(scn, devs):
        issue = {"node_id": node_id, "message": message, "fix": {"kind": "configure_node", "node_id": node_id, "label": "Assign a phone role"}}
        cfg_errors.append(issue)
        node_issues[node_id].append(message)
        node_fixes.setdefault(node_id, issue["fix"])

    if not scn["nodes"]:
        sem_errors.append({
            "node_id": "",
            "message": "Add at least one action box to the canvas.",
            "fix": {"kind": "focus_inventory", "label": "Pick an action"},
        })
        return {
            "valid": False,
            "logical_valid": False,
            "operational_ready": True,
            "validation_summary_status": "empty",
            "errors": sem_errors,
            "warnings": [],
            "layers": {
                "semantic": {"valid": False, "status": "blocked", "errors": sem_errors, "warnings": []},
                "configuration": {"valid": True, "status": "valid", "errors": [], "warnings": []},
                "operational": {
                    "valid": True,
                    "ready": False,
                    "appium_ready": None,
                    "status": "not_checked",
                    "errors": [],
                    "warnings": [],
                    "devices": [],
                    "version_decisions": [],
                    "ios_readiness": {
                        "applicable": False,
                        "host_os": sys.platform,
                        "host_is_macos": ios_readiness.host_ios_executable(sys.platform),
                        "ready_for_dispatch": None,
                        "blocking_codes": [],
                        "warnings": [],
                        "nodes": {},
                    },
                },
            },
            "version_decisions": [],
            "execution_plan": [],
            "node_issues": node_issues,
            "node_fixes": node_fixes,
            "node_states": {},
            "suggestions": [],
            "resolved_configs": {},
            "blueprint_updates": {},
            "blueprint_step_states": {},
            "fingerprint": "",
            "quick_run_plan_digest": "",
            "test_status": "untested",
            "execution_status": "not_run",
            "verification_status": "untested",
            "latest_test": None,
            "latest_execution": None,
        }

    raw_waves, raw_cycles = _topological_waves(scn["nodes"], scn["edges"])
    if raw_cycles:
        for nid in raw_cycles:
            msg = "Cyclic dependency detected in connection graph."
            node_issues[nid].append(msg)
            fix = {"kind": "select_node", "node_id": nid, "label": "Break cycle"}
            node_fixes.setdefault(nid, fix)
            sem_errors.append({"node_id": nid, "message": f"{nid}: {msg}", "fix": fix})

    profile_cache: dict = {}
    bp_updates, bp_resolved, bp_node_map, bp_meta = _precheck_blueprint_nodes(
        scn, devs, sem_errors, cfg_errors, cfg_warnings, node_issues, node_fixes,
        defs=defs, profile_cache=profile_cache,
    )
    eval_scn = scn
    bp_expand_failed = False
    if bp_node_map:
        try:
            eval_scn = expand_scenario_blueprints(scn)
        except (ValueError, LookupError) as err:
            bp_expand_failed = True
            sem_errors.append({"node_id": "", "message": str(err), "fix": {"kind": "arrange_canvas", "label": "Inspect blueprint"}})
            for nid in bp_node_map:
                node_issues[nid].append(str(err))
                node_fixes.setdefault(nid, {"kind": "configure_node", "node_id": nid, "label": "Inspect blueprint"})
            kept_nodes = [n for n in scn["nodes"] if n.get("kind") != "blueprint"]
            kept_ids = {n["id"] for n in kept_nodes}
            kept_edges = [e for e in scn["edges"] if e.get("from") in kept_ids and e.get("to") in kept_ids]
            eval_scn = {**scn, "nodes": kept_nodes, "edges": kept_edges}

    waves, cycle_nodes = _topological_waves(eval_scn["nodes"], eval_scn["edges"])
    if cycle_nodes and not raw_cycles:
        for nid in cycle_nodes:
            src_bp = ((next((n for n in eval_scn["nodes"] if n["id"] == nid), {})).get("blueprint_provenance") or {}).get("source_blueprint_node_id") or nid
            msg = "Cyclic dependency detected in expanded graph."
            node_issues.setdefault(src_bp, []).append(msg)
            fix = {"kind": "select_node", "node_id": src_bp, "label": "Break cycle"}
            node_fixes.setdefault(src_bp, fix)
            sem_errors.append({"node_id": src_bp, "message": f"{src_bp}: {msg}", "fix": fix})

    edge_targets = {e["to"] for e in scn["edges"]}
    roots = [n["id"] for n in scn["nodes"] if n["id"] not in edge_targets]
    if len(roots) > 1 and len(scn["nodes"]) > 1:
        sem_warnings.append({
            "node_id": "",
            "message": f"Scenario has {len(roots)} independent sequences (run in parallel on distinct phones).",
            "fix": {"kind": "arrange_canvas", "label": "Auto-arrange"},
        })

    sim = _simulate_scenario_states(eval_scn, devs, defs, state_models, profile_cache=profile_cache)
    exp_node_states = sim["node_states"]
    suggestions = sim["suggestions"]
    exp_resolved = sim["resolved_configs"]
    raw_node_map = {n["id"]: n for n in scn["nodes"]}
    for e in eval_scn["edges"]:
        if e.get("condition") == "on_failure":
            src_rconf = exp_resolved.get(e["from"]) or {}
            src_on_fail = ((src_rconf.get("policies") or {}).get("on_failure")) or (raw_node_map.get(e["from"]) or {}).get("on_failure") or scn["defaults"].get("on_failure", "stop")
            if src_on_fail == "stop":
                src_lbl = (next((n for n in eval_scn["nodes"] if n["id"] == e["from"]), {})).get("label") or e["from"]
                sem_warnings.append({
                    "node_id": e["from"],
                    "message": f"'{src_lbl}': Branch 'on_failure' is unreachable while failure policy is set to 'stop' (run halts upstream).",
                    "fix": {"kind": "configure_node", "node_id": e["from"], "label": "Set on_failure=continue"},
                })

    def _surface_nid(exp_node: dict) -> str:
        return str((exp_node.get("blueprint_provenance") or {}).get("source_blueprint_node_id") or exp_node["id"])

    muted_devices = {
        str(did).strip()
        for did, ctrl in (scn.get("track_controls") or {}).items()
        if str(did).strip() and isinstance(ctrl, dict) and ctrl.get("muted")
    }
    if muted_devices:
        _control_kinds = {"group", "loop", "condition", "parallel"}
        eval_node_map = {n["id"]: n for n in eval_scn["nodes"]}
        muted_node_ids = {
            n["id"]
            for n in eval_scn["nodes"]
            if n.get("kind") not in _control_kinds
            and str(n.get("device_id") or "") in muted_devices
        }
        if muted_node_ids:
            for e in eval_scn["edges"]:
                cond = str(e.get("condition") or "always")
                if cond == "on_success" or cond.startswith("if_contains:"):
                    src_id = e.get("from", "")
                    dst_id = e.get("to", "")
                    if src_id in muted_node_ids and dst_id not in muted_node_ids:
                        dst_node = eval_node_map.get(dst_id) or {}
                        if dst_node.get("kind") in _control_kinds:
                            continue
                        src_node = eval_node_map.get(src_id) or {}
                        vis_dst = _surface_nid(dst_node)
                        src_lbl = src_node.get("label") or src_id
                        dst_lbl = dst_node.get("label") or dst_id
                        sem_warnings.append({
                            "node_id": vis_dst,
                            "message": (
                                f"'{dst_lbl}': Depends on '{cond}' from muted-track step '{src_lbl}', "
                                "so this step will be skipped while that phone track is muted."
                            ),
                            "fix": {"kind": "select_node", "node_id": vis_dst, "label": "Review edge"},
                        })
            seen_muted_var_warns: set[tuple[str, str]] = set()
            for node in eval_scn["nodes"]:
                nid = node["id"]
                if nid in muted_node_ids or node.get("kind") in _control_kinds:
                    continue
                rconf = exp_resolved.get(nid) or {}
                asr = node.get("assertions") if isinstance(node.get("assertions"), dict) else {}
                values_to_scan = [
                    *(rconf.get("inputs") or {}).values(),
                    *(rconf.get("session_inputs") or {}).values(),
                    asr.get("target") or "",
                    asr.get("expected") or "",
                ]
                vis_dst = _surface_nid(node)
                dst_lbl = node.get("label") or nid
                for raw_val in values_to_scan:
                    if not isinstance(raw_val, str) or not action_catalog.contains_template_var(raw_val):
                        continue
                    for tok in action_catalog.extract_template_vars(raw_val):
                        parsed = action_catalog.parse_node_output_var(tok)
                        src_id = parsed["source_node_id"] if parsed else ""
                        if src_id and src_id in muted_node_ids:
                            wkey = (vis_dst, src_id)
                            if wkey in seen_muted_var_warns:
                                continue
                            seen_muted_var_warns.add(wkey)
                            src_node = eval_node_map.get(src_id) or {}
                            src_lbl = src_node.get("label") or src_id
                            sem_warnings.append({
                                "node_id": vis_dst,
                                "message": (
                                    f"'{dst_lbl}': Variable '{{{{{tok}}}}}' references muted-track step '{src_lbl}', "
                                    "which will not produce output while that phone track is muted."
                                ),
                                "fix": {"kind": "configure_node", "node_id": vis_dst, "label": "Review variable"},
                            })

    exp_issues: dict[str, list[str]] = {n["id"]: [] for n in eval_scn["nodes"]}
    exp_fixes: dict[str, dict[str, Any]] = {}
    exp_badges: dict[str, str] = {}
    device_usage: dict[str, list[dict]] = {}
    linked_recipient_usage: dict[str, list[dict]] = {}
    device_app_usage: dict[tuple[str, str], dict] = {}

    rng = random.Random(eval_scn["seed"])
    for seq, node in enumerate(eval_scn["nodes"], 1):
        nid = node["id"]
        vis_nid = _surface_nid(node)
        node_issues.setdefault(vis_nid, [])
        if node["kind"] == "group":
            continue
        if node["kind"] in {"loop", "condition", "parallel"}:
            msg = (
                f"Control-flow block '{node.get('label') or node['kind']}' ({node['kind']}) "
                "is a deferred concept and cannot be executed yet; remove it or wire action cards directly."
            )
            exp_issues[nid].append(msg)
            node_issues[vis_nid].append(msg)
            fix = {"kind": "select_node", "node_id": vis_nid, "label": "Inspect deferred block"}
            node_fixes.setdefault(vis_nid, fix)
            sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {msg}", "fix": fix})
            continue

        nst = exp_node_states.get(nid, {})
        sug_for_node = next((s for s in suggestions if s.get("target_node_id") == nid or s.get("before_node_id") == nid), None)
        for sm_err in nst.get("errors", []):
            exp_issues[nid].append(sm_err)
            if sm_err not in node_issues[vis_nid]:
                node_issues[vis_nid].append(sm_err)
            fix = (
                {"kind": "insert_suggestion", "node_id": vis_nid, "suggestion": sug_for_node, "label": f"Insert {sug_for_node['insert_label']}"}
                if (sug_for_node and vis_nid == nid) else {"kind": "configure_node", "node_id": vis_nid, "label": "Fix box"}
            )
            node_fixes.setdefault(vis_nid, fix)
            sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {sm_err}", "fix": fix})
        for sm_warn in nst.get("warnings", []):
            fix = (
                {"kind": "insert_suggestion", "node_id": vis_nid, "suggestion": sug_for_node, "label": f"Insert {sug_for_node['insert_label']}"}
                if (sug_for_node and vis_nid == nid) else {"kind": "configure_node", "node_id": vis_nid, "label": "Review box"}
            )
            sem_warnings.append({"node_id": vis_nid, "message": f"{node['label']}: {sm_warn}", "fix": fix})

        if is_manual(node):
            # The manual card does not qualify an app, start a handset session or get
            # passed by recording a practitioner note. The whole automated plan is held.
            fix = {"kind": "configure_node", "node_id": vis_nid, "label": "Open manual activity"}
            exp_issues[nid].append(MANUAL_RUN_BLOCKED)
            node_fixes.setdefault(vis_nid, fix)
            sem_errors.append({"node_id": vis_nid, "message": MANUAL_RUN_BLOCKED, "fix": fix})
            continue

        if node.get("app_id") == "synthetic":
            from puma_canvas.remote_node import ALLOWLISTED_ACTIONS
            if str(node.get("action_id") or "").strip() not in ALLOWLISTED_ACTIONS:
                msg = f"Synthetic action '{node.get('action_id')}' is not in the allowlisted remote-node catalogue."
                exp_issues[nid].append(msg)
                node_issues[vis_nid].append(msg)
                fix = {"kind": "select_node", "node_id": vis_nid, "label": "Inspect box"}
                node_fixes.setdefault(vis_nid, fix)
                sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {msg}", "fix": fix})
                continue
            syn_dev = devs.get(node.get("device_id") or "")
            if syn_dev and not syn_dev.get("is_synthetic") and str(syn_dev.get("device_origin") or "").lower() != "synthetic":
                msg = f"Synthetic action '{node.get('action_id')}' cannot be assigned to non-synthetic device '{syn_dev.get('alias') or node.get('device_id')}'."
                exp_issues[nid].append(msg)
                node_issues[vis_nid].append(msg)
                fix = {"kind": "configure_node", "node_id": vis_nid, "label": "Assign synthetic fixture"}
                node_fixes.setdefault(vis_nid, fix)
                sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {msg}", "fix": fix})
            continue

        app_def = defs.get(node["app_id"])
        if not app_def:
            msg = f"Application '{node['app_id']}' is not in the local PUMA integration registry."
            exp_issues[nid].append(msg)
            node_issues[vis_nid].append(msg)
            fix = {"kind": "manage_apps", "label": "Open Integrations"}
            node_fixes.setdefault(vis_nid, fix)
            sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {msg}", "fix": fix})
            continue
        act_def = next((a for a in app_def["actions"] if a["id"] == node["action_id"]), None)
        if not act_def:
            msg = f"Action '{node['action_id']}' is not supported by {app_def['name']}."
            exp_issues[nid].append(msg)
            node_issues[vis_nid].append(msg)
            fix = {"kind": "select_node", "node_id": vis_nid, "label": "Inspect box"}
            node_fixes.setdefault(vis_nid, fix)
            sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {msg}", "fix": fix})
            continue

        # Layer 2 Configuration: device assignment & required parameters/safety
        did = node["device_id"]
        dev = devs.get(did)
        rconf = exp_resolved[nid]
        eff_policies = rconf["policies"]
        if not did or not dev:
            if vis_nid == nid:
                msg = "No phone assigned to this action."
                exp_issues[nid].append(msg)
                node_issues[vis_nid].append(msg)
                fix = (
                    {"kind": "assign_device", "node_id": nid, "label": "Assign phone"}
                    if devs else {"kind": "register_device", "node_id": nid, "label": "Register phone"}
                )
                node_fixes.setdefault(nid, fix)
                cfg_errors.append({"node_id": nid, "message": f"{node['label']}: {msg}", "fix": fix})
            else:
                exp_issues[nid].append("Unmapped role device")
        elif app_def.get("platform") != "ios":
            device_usage.setdefault(did, []).append(node)
            bucket = device_app_usage.setdefault((did, app_def["id"]), {
                "device": dev,
                "app_def": app_def,
                "require_app_version": eff_policies["require_app_version"],
                "node_ids": [],
            })
            bucket["node_ids"].append(nid)
            bucket["require_app_version"] |= eff_policies["require_app_version"]
        else:
            # Track iOS devices as participants for presence, origin, pledge,
            # cleanup, and Appium checks without running ADB package scans.
            device_usage.setdefault(did, []).append(node)

        linked_target = node.get("target_device_id")
        if linked_target in devs and _single_recipient_field(act_def) and linked_target != did:
            linked_recipient_usage.setdefault(linked_target, []).append(node)

        bindings = dict(rconf["bindings"])
        bindings.setdefault("run.id", "preview")
        resolved_inputs = {
            k: str(_resolve_seeded_value(v, rng, bindings, seq))
            for k, v in rconf["inputs"].items()
        }
        for ctx_k, ctx_v in (nst.get("inherited_context") or {}).items():
            if not str(resolved_inputs.get(ctx_k) or "").strip():
                resolved_inputs[ctx_k] = str(_resolve_seeded_value(ctx_v, rng, bindings, seq))
        resolved_session = {
            k: str(_resolve_seeded_value(v, rng, bindings, seq))
            for k, v in rconf["session_inputs"].items()
        }
        try:
            step_sem_err: list[dict[str, Any]] = []
            step_cfg_err: list[dict[str, Any]] = []
            child_fixes: dict[str, dict[str, Any]] = {}
            _validate_node_variables(
                node, eval_scn, devs, defs, rconf, act_def,
                step_sem_err, sem_warnings, step_cfg_err, exp_issues, child_fixes,
            )
            st_id = str((node.get("blueprint_provenance") or {}).get("internal_step_id") or "")
            fmap_bp = (bp_meta.get(vis_nid) or {}).get("field_to_param") or {}

            def _map_step_fix(raw_fix: dict | None, *, default_label: str = "") -> dict:
                fx = dict(raw_fix or {})
                raw_fld = str(fx.get("field") or "")
                if vis_nid != nid:
                    mapped = fmap_bp.get((st_id, "inputs", raw_fld)) or fmap_bp.get((st_id, "session_inputs", raw_fld))
                    fx["node_id"] = vis_nid
                    if mapped:
                        pname, plabel, _pk = mapped
                        fx["field"] = f"bp_param:{pname}"
                        fx["label"] = f"Fill {plabel}" if "Fill" in fx.get("label", "") else f"Fix {plabel}"
                    else:
                        fx.pop("field", None)
                        if default_label:
                            fx["label"] = default_label
                return fx

            for item in step_sem_err:
                m_fix = _map_step_fix(item.get("fix"))
                sem_errors.append({**item, "node_id": vis_nid, "fix": m_fix})
                node_fixes.setdefault(vis_nid, m_fix)
                exp_fixes.setdefault(nid, m_fix)
                exp_badges.setdefault(nid, m_fix.get("label") or "Fix variable")
                if vis_nid != nid and item["message"] not in node_issues[vis_nid]:
                    node_issues[vis_nid].append(item["message"])
            for item in step_cfg_err:
                m_fix = _map_step_fix(item.get("fix"))
                cfg_errors.append({**item, "node_id": vis_nid, "fix": m_fix})
                node_fixes.setdefault(vis_nid, m_fix)
                exp_fixes.setdefault(nid, m_fix)
                exp_badges.setdefault(nid, m_fix.get("label") or "Fix variable")
                if vis_nid != nid and item["message"] not in node_issues[vis_nid]:
                    node_issues[vis_nid].append(item["message"])
            farm_domain.reject_secrets(resolved_inputs)
            farm_domain.reject_secrets(resolved_session)
            action_catalog.validate_steps(app_def, [{
                "action": node["action_id"],
                "inputs": resolved_inputs,
                "expected": node["assertions"]["expected"],
                "check": node["assertions"]["check"],
                "target": node["assertions"]["target"],
                "screenshot": eff_policies["capture_screenshot"],
            }], allow_vars=True)
            session_fields = action_catalog.session_fields_for_action(app_def, node["action_id"])
            if any(f["name"] == "writes_authorized" for f in session_fields):
                if resolved_session.get("writes_authorized", "").lower() != "true":
                    auth_fix = {"kind": "authorize_writes", "node_id": vis_nid, "device_id": did, "app_id": app_def["id"], "label": "Allow data changes"}
                    node_fixes.setdefault(vis_nid, auth_fix)
                    exp_fixes.setdefault(nid, auth_fix)
                    exp_badges.setdefault(nid, "Allow data changes")
                    raise ValueError(f"{app_def['name']} sends messages or changes app data. Turn this on in Defaults and profiles.")
            if session_fields or resolved_session:
                action_catalog.validate_session({**app_def, "session_fields": session_fields}, resolved_session, allow_vars=True)
            if reason := (rconf.get("recipient_check") or {}).get("error"):
                raise ValueError(reason)
            if act_def.get("requires_recipient") and rconf["profile"].get("approved_contacts"):
                recip_val = next((resolved_inputs.get(k, "") for k in action_catalog.TARGETS if resolved_inputs.get(k)), "")
                if recip_val and not action_catalog.contains_template_var(recip_val):
                    approved = {c.casefold() for c in rconf["profile"]["approved_contacts"]}
                    if recip_val.casefold() not in approved:
                        cfg_warnings.append({
                            "node_id": vis_nid,
                            "message": f"{node['label']}: Recipient '{recip_val}' is not in {app_def['name']} approved contacts.",
                            "fix": {"kind": "edit_profile", "node_id": vis_nid, "device_id": did, "app_id": app_def["id"], "label": "Approve contact"},
                        })
        except ValueError as err:
            exp_issues[nid].append(str(err))
            missing_field = next(
                (f["name"] for f in act_def.get("fields", []) if f["required"] and not str(resolved_inputs.get(f["name"]) or "").strip()),
                "",
            )
            st_id = str((node.get("blueprint_provenance") or {}).get("internal_step_id") or "")
            fmap_bp = (bp_meta.get(vis_nid) or {}).get("field_to_param") or {}
            mapped = fmap_bp.get((st_id, "inputs", missing_field)) if vis_nid != nid and missing_field else None
            if vis_nid != nid and mapped:
                pname, plabel, _pk = mapped
                step_fix = {"kind": "configure_node", "node_id": vis_nid, "field": f"bp_param:{pname}", "label": f"Fill {plabel}"}
                exp_badges.setdefault(nid, f"Fill {plabel}")
            else:
                step_lbl = (f"Fill {missing_field.replace('_', ' ')}" if missing_field else "Configure box")
                step_fix = {
                    "kind": "configure_node",
                    "node_id": vis_nid,
                    "field": "" if vis_nid != nid else missing_field,
                    "label": f"Step: {step_lbl}" if (vis_nid != nid and missing_field) else step_lbl,
                }
                exp_badges.setdefault(nid, exp_badges.get(nid) or step_lbl)
            exp_fixes.setdefault(nid, step_fix)
            node_fixes.setdefault(vis_nid, step_fix)
            # Avoid pushing redundant message into top-level node_issues/cfg_errors when precheck already registered exact exposed param fix
            precheck_already = bool(vis_nid != nid and mapped and any(f"'{mapped[1]}'" in m for m in node_issues[vis_nid]))
            if not precheck_already:
                if str(err) not in node_issues[vis_nid]:
                    node_issues[vis_nid].append(str(err))
                cfg_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {err}", "fix": step_fix})

    # Layer 3 Operational Readiness: emit strictly ONCE per device and ONCE per (device, app) pair,
    # while tracking per-node operational status cleanly for ordinary actions & expanded blueprint steps.
    op_device_summaries: list[dict[str, Any]] = []
    node_op_status: dict[str, str] = {}
    node_op_issues: dict[str, list[str]] = {}
    node_op_fixes: dict[str, dict[str, Any]] = {}
    _op_rank = {"ios_host": 6, "offline": 5, "missing_app": 4, "appium_down": 3, "version_drift": 2, "unscanned": 1, "ready": 0}

    def _mark_node_op(target_nid: str, status: str, msg: str, fix_obj: dict | None = None) -> None:
        cur = node_op_status.get(target_nid, "ready")
        if _op_rank.get(status, 0) > _op_rank.get(cur, 0):
            node_op_status[target_nid] = status
        if msg and msg not in node_op_issues.setdefault(target_nid, []):
            node_op_issues[target_nid].append(msg)
        if fix_obj:
            node_op_fixes.setdefault(target_nid, fix_obj)

    participants = dict(device_usage)
    for did, uses in linked_recipient_usage.items():
        participants[did] = [*participants.get(did, []), *uses]

    for did, used_nodes in participants.items():
        dev = devs[did]
        online = dev.get("state") == "device"
        op_device_summaries.append({
            "device_id": did,
            "alias": dev["alias"],
            "online": online,
            "state": dev.get("state", "offline"),
            "node_count": len(used_nodes),
            "receiving_only": did not in device_usage,
        })
        if not online:
            msg = f"Phone '{dev['alias']}' is {dev.get('state', 'offline')} (used by {len(used_nodes)} action{'s' if len(used_nodes) != 1 else ''})."
            detail = f"Phone state: {dev.get('state', 'offline')} (used by {len(used_nodes)} actions)."
            fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Find connected phones"}
            item = {"node_id": "", "device_id": did, "message": msg, "display_message": detail, "fix": fix_obj}
            (op_errors if require_live_devices else op_warnings).append(item)
            for u in used_nodes:
                _mark_node_op(u["id"], "offline", msg, fix_obj)

    pending_ids: set[str] = set()
    if require_live_devices and participants:
        target_devs = {did: devs[did] for did in participants if did in devs}
        pending_ids = _pending_reconciliations_for_devices(target_devs)
        for did in sorted(pending_ids):
            dev = target_devs[did]
            msg = f"Phone '{dev['alias']}' has unresolved identity ambiguity. Reconcile before execution."
            detail = "Device identity is ambiguous. Reconcile it before execution."
            fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Match phone"}
            op_errors.append({"node_id": "", "device_id": did, "message": msg, "display_message": detail, "fix": fix_obj})
        origins = {did: _derive_device_origin(dev) for did, dev in target_devs.items()}
        for did, orig in origins.items():
            if orig == "unknown":
                dev = target_devs[did]
                msg = (
                    f"Phone '{dev['alias']}' has unknown origin provenance. "
                    "Physical execution requires live hardware discovery or explicit synthetic registration."
                )
                detail = "Device origin is not verified. Check the saved device identity before execution."
                fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Verify via discovery"}
                op_errors.append({"node_id": "", "device_id": did, "message": msg, "display_message": detail, "fix": fix_obj})
        if "synthetic" in origins.values() and any(o != "synthetic" for o in origins.values()):
            op_errors.append({
                "node_id": "",
                "message": "Mixed synthetic and physical execution is not permitted within one workflow.",
                "display_message": "This workflow mixes Demo fixtures and other device records.",
                "fix": {"kind": "discover_devices", "label": "Align device origins"},
            })
        elif origins and set(origins.values()) == {"synthetic"} and get_simulation_executor() is None:
            op_errors.append({
                "node_id": "",
                "message": "Synthetic fixture execution requires an explicitly configured deterministic simulation executor; physical runner dispatch is blocked.",
                "fix": {"kind": "discover_devices", "label": "Connect physical phone"},
            })

    recorded_app_pins = []
    # Separate presentation facts from the exact existing admission inputs.
    version_findings = {}
    for (did, aid), info in device_app_usage.items():
        dev = info["device"]
        app_def = info["app_def"]
        pkgs = dev.get("packages") or []
        inst = next((p for p in pkgs if p.get("package") == app_def["package"]), None)
        finding = version_findings[(did, aid)] = {
            "device_id": did, "app_id": aid, "app": app_def["name"], "package": app_def["package"],
            **_saved_app_version_finding(app_def, dev),
        }
        if _derive_device_origin(dev) == "physical":
            installed_version = str((inst or {}).get("app_version") or "")
            required_version = str(app_def.get("version") or "")
            own_provider = aid == "settings" and app_def.get("commit") == "2692ddc896c624d12ea8f8c877948992375cb877"
            manufacturer = str(dev.get("manufacturer") or "").casefold()
            model = str(dev.get("model") or "").casefold()
            outside_layout = own_provider and bool(manufacturer) and (manufacturer != "google" or (bool(model) and not model.startswith("pixel")))
            status = ("outside_provider_scope" if outside_layout else "not_recorded"
                      if not installed_version or not required_version else
                      "matches_pin_only" if installed_version == required_version else "version_mismatch")
            recorded_app_pins.append({
                "device_id": did, "phone": dev["alias"], "app": app_def["name"], "package": app_def["package"],
                "installed": installed_version, "required": required_version,
                "provider_commit": str(app_def.get("commit") or ""), "status": status,
                "provider_scope": "Provider documents Google Pixel Settings layout." if own_provider else "",
                "observed_at": str(dev.get("package_scan") or ""),
            })
            finding["provider_scope"] = recorded_app_pins[-1]["provider_scope"]
            finding["outside_provider_scope"] = outside_layout
        if not pkgs:
            msg = f"No package scan on '{dev['alias']}' to verify {app_def['name']}."
            detail = f"No saved app scan for {app_def['name']}."
            fix_obj = {"kind": "manage_apps", "device_id": did, "app_id": aid, "label": "Inspect phone apps"}
            op_warnings.append({"node_id": "", "device_id": did, "app_id": aid, "message": msg, "display_message": detail, "fix": fix_obj})
            for u_nid in info["node_ids"]:
                _mark_node_op(u_nid, "unscanned", msg, fix_obj)
            continue
        if not inst:
            msg = f"{app_def['name']} ({app_def['package']}) not observed on '{dev['alias']}' ({len(info['node_ids'])} action{'s' if len(info['node_ids']) != 1 else ''})."
            detail = f"{app_def['name']} was not observed in the saved inventory."
            fix_obj = {"kind": "manage_apps", "device_id": did, "app_id": aid, "label": "Check apps / switch phone"}
            (op_errors if require_live_devices else op_warnings).append({
                "node_id": "", "device_id": did, "app_id": aid, "message": msg, "display_message": detail, "fix": fix_obj,
            })
            for u_nid in info["node_ids"]:
                _mark_node_op(u_nid, "missing_app", msg, fix_obj)

    ios_nodes = [
        n for n in eval_scn["nodes"]
        if n.get("kind") == "action" and (defs.get(n.get("app_id") or "") or {}).get("platform") == "ios"
    ]
    host_is_macos = ios_readiness.host_ios_executable(sys.platform)
    ios_readiness_summary: dict[str, Any] = {
        "applicable": bool(ios_nodes),
        "host_os": sys.platform,
        "host_is_macos": host_is_macos,
        "ready_for_dispatch": False if ios_nodes else None,
        "blocking_codes": [],
        "warnings": [],
        "nodes": {},
    }

    physical_targets = [did for did in participants if _derive_device_origin(devs[did]) == "physical"]
    profile_configured = bool(os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256"))
    supervised_bench = False
    supervised_refusal = ""
    paired_targets = {}
    bench = None
    if physical_targets and not wb.PREVIEW_ONLY and not local_binding_review:
        from puma_canvas.normal_bench import check_plan, load_profile
        try:
            bench = load_profile(wb.DATA, project=wb.PROJECT)
            check_plan(eval_scn, devs, bench)
            supervised_bench = True
            paired_targets = bench.get("targets", {})
        except PermissionError as error:
            if profile_configured:
                supervised_refusal = str(error)
    from puma_canvas.normal_readiness import QUALIFICATION_PLACEHOLDER_ERROR
    for did in physical_targets:
        entry = {"node_id":"", "device_id":did, "message":supervised_refusal or QUALIFICATION_PLACEHOLDER_ERROR,
                 "fix":{"kind":"recheck_appium","label":"Review transport readiness"}}
        if not supervised_bench:
            (op_errors if require_live_devices else op_warnings).append(entry)
    cleanup_by_device = {}
    if supervised_bench:
        from puma_canvas.normal_bench import target_profile
        from puma_canvas.normal_lifecycle import review_status
        for did in physical_targets:
            target = target_profile(bench, did)
            try:
                result = review_status(wb.DATA, serial=target["target_serial"],
                                       hardware_sha256=target["hardware_serial_sha256"])
            except (ValueError, OSError, PermissionError):
                result = {"state":"conflicting_or_unreadable", "quarantine_pending":True, "reuse_authorized":False}
            cleanup_by_device[did] = {"state":result["state"], "quarantine_pending":result["quarantine_pending"]}
            if result["quarantine_pending"]:
                entry = {"node_id":"", "device_id":did,
                         "message":"Check the previous run's cleanup status on this phone before starting another run.",
                         "fix":{"kind":"focus_inventory","label":"Review test phone"}}
                (op_errors if require_live_devices else op_warnings).append(entry)
    elif not profile_configured and physical_targets and not wb.PREVIEW_ONLY and not local_binding_review:
        from puma_canvas.normal_owned_dispatch import direct_quarantine_status
        for did in physical_targets:
            try:
                result = direct_quarantine_status(wb.DATA, did, devs[did].get("serial") or "")
            except (ValueError, OSError, PermissionError):
                result = {"state": "conflicting_or_unreadable", "quarantine_pending": True, "reuse_authorized": False}
            cleanup_by_device[did] = {"state": result["state"], "quarantine_pending": result["quarantine_pending"]}
    pledge_status = {}
    saved_pledges = set()
    if physical_targets:
        from puma_canvas.test_device_registry import (
            has_saved_pledge, require_current_pledge, UnregisteredTestDeviceError,
        )
        with wb.transaction() as db:
            for did in physical_targets:
                if has_saved_pledge(db, did):
                    saved_pledges.add(did)
                try:
                    require_current_pledge(db, did, serial=devs[did].get("serial") or "")
                    pledge_status[did] = "recorded"
                except (LookupError, UnregisteredTestDeviceError):
                    pledge_status[did] = "not_current"
    configured_appium_url = (os.environ.get("PUMA_APPIUM_URL") or "").strip()
    effective_appium_url = configured_appium_url or wb.APPIUM
    appium_status = None
    paired_health = {}
    if require_live_devices and not local_binding_review and not wb.PREVIEW_ONLY and physical_targets:
        if supervised_bench:
            from puma_canvas.normal_bench import EXPECTED_VERSIONS, appium_url
            checked_targets = paired_targets or {bench["target_id"]: bench}
            for did, target in checked_targets.items():
                status = wb.appium_health(appium_url(target))
                paired_health[did] = {**status, "ready": status["ready"] and status["version"] == EXPECTED_VERSIONS["appium"]}
            appium_status = {
                "ready": all(item["ready"] for item in paired_health.values()),
                "reachable": all(item["reachable"] for item in paired_health.values()),
            }
        else:
            appium_status = wb.appium_health(configured_appium_url) if configured_appium_url else wb.appium_health()
    appium_ok = appium_status["ready"] if appium_status is not None else None

    if ios_nodes:
        xcrun_bin = shutil.which("xcrun") if host_is_macos else None
        xcodebuild_bin = shutil.which("xcodebuild") if host_is_macos else None
        all_pending_ids = pending_ids or (
            _pending_reconciliations_for_devices({did: devs[did] for did in participants if did in devs})
            if participants else set()
        )
        ios_node_evals: list[dict[str, Any]] = []
        emitted_ios_blockers: set[tuple[str, str]] = set()
        emitted_ios_warnings: set[tuple[str, str]] = set()
        for n in ios_nodes:
            nid = n["id"]
            did = str(n.get("device_id") or "")
            dev = devs.get(did)
            app_def = defs.get(n.get("app_id") or "")
            node_appium = paired_health.get(did) if paired_health else appium_status
            cleanup_entry = cleanup_by_device.get(did) or {} if did else {}
            node_run_state = (
                "quarantine"
                if cleanup_entry.get("quarantine_pending")
                and cleanup_entry.get("state") != "hardware_identity_missing"
                else "idle"
            )
            ev = ios_readiness.evaluate_ios_readiness(
                host_platform=sys.platform,
                appium_url=effective_appium_url,
                appium_status=node_appium,
                device=dev,
                app_def=app_def,
                action_id=str(n.get("action_id") or ""),
                require_consent=False,
                consent_recorded=bool(did and pledge_status.get(did) == "recorded"),
                run_state=node_run_state,
                xcrun_path=xcrun_bin,
                xcodebuild_path=xcodebuild_bin,
                active_python_ok=True,
                allow_simulator=False,
                device_ambiguous=bool(did and did in all_pending_ids),
            )
            ios_readiness_summary["nodes"][nid] = ev
            ios_node_evals.append(ev)
            for code in ev["blocking_codes"]:
                if code not in ios_readiness_summary["blocking_codes"]:
                    ios_readiness_summary["blocking_codes"].append(code)
            for warn in ev["warnings"]:
                wkey = (warn["code"], did)
                if wkey not in emitted_ios_warnings:
                    emitted_ios_warnings.add(wkey)
                    ios_readiness_summary["warnings"].append(warn)
                    op_warnings.append({
                        "node_id": "",
                        "device_id": did,
                        "code": warn["code"],
                        "message": warn["message"],
                        "fix": {"kind": "ios_host_guidance", "label": "View iOS requirements"},
                    })

        ios_readiness_summary["ready_for_dispatch"] = all(ev["ready_for_dispatch"] for ev in ios_node_evals)
        if not host_is_macos:
            msg_ios = action_catalog.IOS_HOST_MESSAGE
            fix_ios = {"kind": "ios_host_guidance", "label": "View iOS requirements"}
            (op_errors if require_live_devices else op_warnings).append({
                "node_id": "",
                "code": "ios_host",
                "message": msg_ios,
                "fix": fix_ios,
            })
            for n in ios_nodes:
                note = (defs.get(n.get("app_id") or "") or {}).get("device_note") or ""
                detail = f"{msg_ios} {note}".strip()
                _mark_node_op(n["id"], "ios_host", detail, fix_ios)
        else:
            for n in ios_nodes:
                nid = n["id"]
                did = str(n.get("device_id") or "")
                ev = ios_readiness_summary["nodes"][nid]
                for blk in ev["blockers"]:
                    code = blk["code"]
                    msg = blk["message"]
                    bkey = (code, did)
                    if code in {"ios_appium_unreachable", "ios_appium_not_ready"}:
                        fix_obj = {"kind": "recheck_appium", "label": "Retry Appium check"}
                        _mark_node_op(nid, "appium_down", msg, fix_obj)
                    elif code == "ios_device_offline":
                        fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Find connected phones"}
                        _mark_node_op(nid, "offline", msg, fix_obj)
                    else:
                        fix_obj = {"kind": "ios_host_guidance", "label": "View iOS requirements"}
                        _mark_node_op(nid, "ios_host", msg, fix_obj)
                    if code in {"ios_appium_unreachable", "ios_appium_not_ready"} and appium_ok is False:
                        continue
                    if bkey not in emitted_ios_blockers:
                        emitted_ios_blockers.add(bkey)
                        (op_errors if require_live_devices else op_warnings).append({
                            "node_id": "",
                            "device_id": did,
                            "code": code,
                            "message": msg,
                            "fix": fix_obj,
                        })
    for phone in op_device_summaries:
        dev = devs[phone["device_id"]]
        origin = _derive_device_origin(dev)
        phone["origin"] = origin
        phone["driver_session"] = "not_opened"
        if phone["device_id"] in cleanup_by_device:
            phone["cleanup_review"] = cleanup_by_device[phone["device_id"]]
        phone["test_device_pledge"] = pledge_status.get(phone["device_id"], "not_applicable")
        phone["has_saved_test_device_pledge"] = phone["device_id"] in saved_pledges
        recorded = devs.get(phone["device_id"], {})
        phone["recorded_device_kind"] = recorded.get("recorded_device_kind", wb.recorded_device_kind(recorded))
        phone["transport_qualification"] = ("not_applicable" if origin == "synthetic" else "supervised_bench" if supervised_bench else "not_qualified")
        host_status = paired_health.get(phone["device_id"]) if paired_health else appium_status
        phone["server_status"] = (
            "demo_no_driver" if origin == "synthetic" else
            "not_checked" if origin != "physical" or host_status is None else
            "not_reachable" if not host_status["reachable"] else
            "ready" if host_status["ready"] else "not_ready")
        phone["server_version"] = host_status["version"] if origin == "physical" and host_status else ""
        phone["server_checked_utc"] = host_status["checked"] if origin == "physical" and host_status else None
    if appium_ok is False:
        msg_ap = ("Appium status endpoint is unavailable." if not appium_status["reachable"]
                  else "Appium responded but is not ready for a session.")
        fix_ap = {"kind": "recheck_appium", "label": "Retry Appium check"}
        (op_errors if require_live_devices else op_warnings).append({"node_id": "", "message": msg_ap, "fix": fix_ap})
        for n in eval_scn["nodes"]:
            if (n.get("kind") == "action"
                    and _derive_device_origin(devs.get(n.get("device_id")) or {}) == "physical"
                    and ((defs.get(n.get("app_id") or "") or {}).get("platform") != "ios"
                         or host_is_macos)):
                _mark_node_op(n["id"], "appium_down", msg_ap, fix_ap)

    # Canonical cross-platform version decisions (Android + bundled/third-party iOS).
    strict_profile = bool(profile_configured or supervised_bench)
    discovery_scope = bool(os.environ.get("PUMA_NORMAL_PROBE_USB") or os.environ.get("PUMA_NORMAL_PROBE_WIFI"))
    part_origins_all = {_derive_device_origin(devs[d]) for d in participants if d in devs}
    has_mixed_origins = "synthetic" in part_origins_all and any(o != "synthetic" for o in part_origins_all)
    unrelated_blockers_by_node: dict[str, list[str]] = {}
    all_pending_for_ver = pending_ids or (
        _pending_reconciliations_for_devices({did: devs[did] for did in participants if did in devs})
        if participants else set()
    )
    for n in eval_scn["nodes"]:
        if n.get("kind") != "action":
            continue
        nid = n["id"]
        did = str(n.get("device_id") or "")
        dev = devs.get(did) or {}
        vis_nid = _surface_nid(n)
        blks: list[str] = []
        if sem_errors or cfg_errors:
            if node_issues.get(vis_nid) or node_issues.get(nid):
                blks.append("logical_error")
            elif any(not (e.get("node_id") or "") for e in sem_errors + cfg_errors):
                blks.append("logical_error")
        if did and did in devs:
            if dev.get("state") != "device":
                blks.append("offline")
            if did in all_pending_for_ver:
                blks.append("reconciliation_pending")
            if _derive_device_origin(dev) == "unknown":
                blks.append("origin_invalid")
            if has_mixed_origins:
                blks.append("mixed_origins")
            c_ent = cleanup_by_device.get(did) or {}
            if c_ent.get("state") == "hardware_identity_missing":
                blks.append("hardware_identity_missing")
            elif c_ent.get("quarantine_pending"):
                blks.append("cleanup_required")
            if discovery_scope and not profile_configured:
                blks.append("discovery_only")
            if appium_ok is False and (
                (defs.get(n.get("app_id") or "") or {}).get("platform") != "ios" or host_is_macos
            ):
                blks.append("appium_not_ready")
            if node_op_status.get(nid) == "missing_app":
                blks.append("missing_app")
            ios_ev = (ios_readiness_summary.get("nodes") or {}).get(nid)
            if isinstance(ios_ev, dict):
                for _bc in ios_ev.get("blocking_codes") or ():
                    if _bc not in blks:
                        blks.append(_bc)
        if blks:
            unrelated_blockers_by_node[nid] = blks

    with wb.transaction() as _vp_db:
        version_decisions = version_policy.evaluate_plan_versions(
            eval_scn,
            devs,
            defs,
            host_os=sys.platform,
            db=_vp_db,
            strict_profile=strict_profile,
            profile_scope=str(wb.DATA),
            unrelated_blockers_by_node=unrelated_blockers_by_node,
        )

    grouped_version_decisions = version_policy.group_version_decisions(version_decisions)
    for grp in grouped_version_decisions:
        did = str(grp.get("device_id") or "")
        aid = str(grp.get("app_id") or "")
        dev = devs.get(did)
        app_def = defs.get(aid)
        if not dev or not app_def:
            continue
        status = str(grp.get("status") or version_policy.STATUS_UNKNOWN)
        obs_ver = str(grp.get("observed_version") or "")
        pin_ver = str(grp.get("pinned_version") or "")
        obs_src = str(grp.get("observation_source") or "")
        obs_lbl = str(grp.get("observation_label") or "")
        is_os_der = bool(grp.get("is_os_derived"))
        rem_active = bool(grp.get("remembered_exception_active") and not strict_profile)
        rem_id = str(grp.get("remembered_exception_id") or "") if rem_active else ""
        exc_elig = bool(grp.get("exception_eligible") and not strict_profile)
        rem_elig = bool(grp.get("remember_eligible") and not strict_profile)
        grp_nids = list(grp.get("node_ids") or ())

        if (did, aid) in version_findings:
            version_findings[(did, aid)].update({
                "version_status": status,
                "observation_source": obs_src,
                "observation_label": obs_lbl,
                "is_os_derived": is_os_der,
                "remembered_exception_active": rem_active,
                "remembered_exception_id": rem_id,
                "exception_eligible": exc_elig,
                "remember_eligible": rem_elig,
            })
        elif _derive_device_origin(dev) == "physical":
            pin_status = (
                "version_mismatch" if status == version_policy.STATUS_KNOWN_MISMATCH else
                "matches_pin_only" if status == version_policy.STATUS_EXACT_MATCH else
                "not_recorded"
            )
            version_findings[(did, aid)] = {
                "device_id": did, "app_id": aid, "app": app_def["name"], "package": app_def["package"],
                "installed": obs_ver, "required": pin_ver,
                "provider_commit": str(app_def.get("commit") or ""),
                "version_status": status,
                "observation_source": obs_src,
                "observation_label": obs_lbl,
                "is_os_derived": is_os_der,
                "remembered_exception_active": rem_active,
                "remembered_exception_id": rem_id,
                "exception_eligible": exc_elig,
                "remember_eligible": rem_elig,
            }
            recorded_app_pins.append({
                "device_id": did, "phone": dev["alias"], "app": app_def["name"], "package": app_def["package"],
                "installed": obs_ver, "required": pin_ver,
                "provider_commit": str(app_def.get("commit") or ""), "status": pin_status,
                "provider_scope": "",
                "observed_at": str(grp.get("observed_at") or ""),
                "observation_source": obs_src,
                "observation_label": obs_lbl,
                "is_os_derived": is_os_der,
                "remembered_exception_active": rem_active,
                "remembered_exception_id": rem_id,
            })

        fix_obj = {"kind": "repair_commission", "device_id": did, "app_id": aid, "label": "Check version drift"}
        base_fields = {
            "node_id": "",
            "device_id": did,
            "app_id": aid,
            "code": "version_drift",
            "version_status": status,
            "observation_source": obs_src,
            "observation_label": obs_lbl,
            "is_os_derived": is_os_der,
            "exception_eligible": exc_elig,
            "remember_eligible": rem_elig,
            "pinned_version": pin_ver,
            "observed_version": obs_ver,
            "remembered_exception_active": rem_active,
            "remembered_exception_id": rem_id,
            "fix": fix_obj,
        }
        if status == version_policy.STATUS_KNOWN_MISMATCH:
            if rem_active:
                msg = (
                    f"Remembered version exception active on '{dev['alias']}' for {app_def['name']}: "
                    f"observed {obs_ver}, PUMA pins {pin_ver}."
                )
                detail = f"{obs_lbl or app_def['name']}: observed {obs_ver}, PUMA pins {pin_ver} (remembered exception {rem_id})."
                op_warnings.append({**base_fields, "message": msg, "display_message": detail})
                for u_nid in grp_nids:
                    _mark_node_op(u_nid, "version_drift", msg, fix_obj)
            else:
                msg = f"Version drift on '{dev['alias']}' for {app_def['name']}: installed {obs_ver}, PUMA pins {pin_ver}."
                detail = f"{obs_lbl or app_def['name']}: installed {obs_ver}, PUMA pins {pin_ver}."
                target = op_warnings if allow_version_drift else (op_errors if require_live_devices else op_warnings)
                target.append({**base_fields, "message": msg, "display_message": detail})
                for u_nid in grp_nids:
                    _mark_node_op(u_nid, "version_drift", msg, fix_obj)
        elif status == version_policy.STATUS_CONFLICTING:
            msg = f"Conflicting version readings on '{dev['alias']}' for {app_def['name']} (PUMA pins {pin_ver})."
            detail = f"Conflicting version readings for {app_def['name']}. Resolve before execution."
            (op_errors if require_live_devices else op_warnings).append({
                **base_fields, "exception_eligible": False, "remember_eligible": False,
                "message": msg, "display_message": detail,
            })
            for u_nid in grp_nids:
                _mark_node_op(u_nid, "version_drift", msg, fix_obj)
        elif status == version_policy.STATUS_STALE:
            msg = f"Stale version reading on '{dev['alias']}' for {app_def['name']}: last observed {obs_ver}, PUMA pins {pin_ver}."
            detail = f"Last recorded version for {app_def['name']} ({obs_ver}) is stale. Refresh before execution."
            (op_errors if require_live_devices else op_warnings).append({
                **base_fields, "exception_eligible": False, "remember_eligible": False,
                "message": msg, "display_message": detail,
            })
            for u_nid in grp_nids:
                _mark_node_op(u_nid, "version_drift", msg, fix_obj)
        elif status == version_policy.STATUS_UNKNOWN and app_def.get("platform") == "ios":
            msg = f"No trusted version reading on '{dev['alias']}' for {app_def['name']} (PUMA pins {pin_ver or 'unknown'})."
            detail = str(grp.get("consequence") or msg)
            op_warnings.append({
                **base_fields, "exception_eligible": False, "remember_eligible": False,
                "message": msg, "display_message": detail,
            })

    # Re-project expanded node state, step-level issues, and per-node operational readiness onto canvas nodes & blueprints
    node_states: dict[str, Any] = {}
    for k, v in exp_node_states.items():
        node_states[k] = {
            **v,
            "operational_status": node_op_status.get(k, "ready"),
            "operational_issues": list(node_op_issues.get(k, [])),
            "operational_fix": node_op_fixes.get(k),
        }
    resolved_configs: dict[str, Any] = {k: v for k, v in exp_resolved.items()} | bp_resolved
    blueprint_step_states: dict[str, list[dict[str, Any]]] = {}
    _sem_rank = {"incompatible": 3, "prerequisite": 2, "unknown": 1, "valid": 0}
    _op_badges = {
        "ios_host": "iOS prerequisite missing" if host_is_macos else "iOS environment unavailable",
        "offline": "Device offline",
        "missing_app": "Missing app",
        "version_drift": "Version drift",
        "appium_down": "Appium down",
        "unscanned": "Apps unscanned",
    }
    for bp_nid, bp_node in bp_node_map.items():
        child_nodes = [n for n in eval_scn["nodes"] if (n.get("blueprint_provenance") or {}).get("source_blueprint_node_id") == bp_nid]
        meta_bp = bp_meta.get(bp_nid) or {}
        step_summaries = []
        agg_op = "ready"
        agg_op_issues: list[str] = []
        agg_op_fix = None
        agg_sem = "valid"
        for ch in child_nodes:
            cst = exp_node_states.get(ch["id"], {})
            sid = (ch.get("blueprint_provenance") or {}).get("internal_step_id", "")
            ch_issues = list(dict.fromkeys(list(exp_issues.get(ch["id"], [])) + list((meta_bp.get("step_issues") or {}).get(sid, []))))
            ch_op = node_op_status.get(ch["id"], "ready")
            ch_op_issues = list(node_op_issues.get(ch["id"], []))
            ch_op_fix = node_op_fixes.get(ch["id"])
            ch_fix = exp_fixes.get(ch["id"]) or (meta_bp.get("step_fixes") or {}).get(sid) or ch_op_fix
            ch_badge = exp_badges.get(ch["id"]) or (meta_bp.get("step_badges") or {}).get(sid) or _op_badges.get(ch_op, "")
            if not ch_badge and cst.get("state_status") in {"incompatible", "prerequisite"}:
                ch_badge = "Incompatible" if cst["state_status"] == "incompatible" else "Prerequisite"
            if _op_rank.get(ch_op, 0) > _op_rank.get(agg_op, 0):
                agg_op = ch_op
            if ch_op_fix and not agg_op_fix:
                agg_op_fix = ch_op_fix
            for oim in ch_op_issues:
                if oim not in agg_op_issues:
                    agg_op_issues.append(oim)
            if _sem_rank.get(cst.get("state_status", "valid"), 0) > _sem_rank.get(agg_sem, 0):
                agg_sem = cst.get("state_status", "valid")
            step_summaries.append({
                "expanded_node_id": ch["id"],
                "internal_step_id": sid,
                "repetition": (ch.get("blueprint_provenance") or {}).get("repetition", 1),
                "label": ch["label"],
                "app_id": ch["app_id"],
                "action_id": ch["action_id"],
                "role_id": (ch.get("blueprint_provenance") or {}).get("role_id", ""),
                "device_id": ch["device_id"],
                "state_status": cst.get("state_status", "valid"),
                "entry_state": cst.get("entry_state", ""),
                "end_state": cst.get("end_state", ""),
                "issues": ch_issues,
                "fix": ch_fix,
                "short_badge": ch_badge,
                "operational_status": ch_op,
                "operational_issues": ch_op_issues,
            })
        blueprint_step_states[bp_nid] = step_summaries
        node_states[bp_nid] = {
            "state_status": agg_sem,
            "entry_state": step_summaries[0]["entry_state"] if step_summaries else "",
            "end_state": step_summaries[-1]["end_state"] if step_summaries else "",
            "steps": step_summaries,
            "errors": list(node_issues.get(bp_nid, [])),
            "warnings": [],
            "operational_status": agg_op,
            "operational_issues": agg_op_issues,
            "operational_fix": agg_op_fix,
        }

    # Surface Farm compatibility readiness issues as non-blocking warnings when Farm is active.
    compatibility_readiness: dict[str, Any] = {"checked_devices": 0, "issues": []}
    if not bp_expand_failed:
        try:
            from puma_canvas import farm_service as _farm_svc
            farm_ids = {row["id"] for row in _farm_svc.list_devices(include_archived=False)}
            actions_by_device: dict[str, dict[str, list[str]]] = {}
            for _node in eval_scn.get("nodes") or []:
                if _node.get("kind") != "action":
                    continue
                _did = str(_node.get("device_id") or "").strip()
                _aid = str(_node.get("app_id") or "").strip()
                _act = str(_node.get("action_id") or "").strip()
                if not _did or not _aid or _did not in farm_ids:
                    continue
                _bucket = actions_by_device.setdefault(_did, {}).setdefault(_aid, [])
                if _act and _act not in _bucket:
                    _bucket.append(_act)
            for _did, _amap in sorted(actions_by_device.items()):
                _compat_res = _farm_svc.get_compatibility_readiness_issues(
                    _did, list(_amap.keys()), action_map=_amap,
                )
                compatibility_readiness["checked_devices"] += 1
                for _iss in _compat_res.get("issues") or []:
                    _tech = str(_iss.get("technical_details") or "")
                    if "status=not_in_matrix" in _tech:
                        continue
                    _entry = {"device_id": _did, **_iss}
                    compatibility_readiness["issues"].append(_entry)
                    op_warnings.append({
                        "node_id": "",
                        "code": "compatibility_readiness",
                        "device_id": _did,
                        "app_id": _iss.get("app_id", ""),
                        "compatibility_classification": _iss.get("classification", ""),
                        "severity": _iss.get("severity", "warning"),
                        "message": f"Farm compatibility ({_iss.get('app_id', '')}): {_iss.get('summary', '')}",
                        "recommended_action": _iss.get("recommended_action", ""),
                        "technical_details": _tech,
                    })
        except Exception:
            compatibility_readiness = {"checked_devices": 0, "issues": []}

    if not bp_expand_failed:
        fp = scenario_fingerprint(eval_scn, devs=devs, defs=defs, resolved=exp_resolved, already_expanded=True)
    else:
        fp = scenario_fingerprint(scn, devs=devs, defs=defs, profile_cache=profile_cache)
    latest_exec = latest_execution_for_scenario(scn["id"], current_fingerprint=fp)
    latest_test = latest_test_for_scenario(scn["id"], current_fingerprint=fp)
    effective_latest = latest_exec or latest_test
    if not latest_test and latest_exec:
        latest_test = latest_exec

    if not latest_exec:
        exec_status = "not_run"
        verif_status = "untested"
    elif latest_exec.get("stale"):
        exec_status = "stale"
        verif_status = "stale_test"
    else:
        exec_status = latest_exec.get("state", "completed")
        verif_status = latest_exec.get("verification_status", "needs_review")

    test_status = (
        "untested" if not effective_latest else
        "stale_test" if effective_latest.get("stale") else
        "rejected" if effective_latest.get("verification_status") in {"rejected", "contradicted"} else
        "tested" if effective_latest.get("status") == "passed" or effective_latest.get("state") == "completed" else
        "failed" if effective_latest.get("status") == "failed" or effective_latest.get("state") == "failed" else
        effective_latest.get("status", "untested")
    )

    sem_valid = len(sem_errors) == 0
    cfg_valid = len(cfg_errors) == 0
    op_ready = bool(
        len(op_errors) == 0
        and (not physical_targets or (supervised_bench and all(pledge_status.get(did) == "recorded" for did in physical_targets)))
        and appium_ok
        and all(d["online"] for d in op_device_summaries)
        and not any("not observed" in w["message"] or "Version drift" in w["message"] for w in op_warnings)
    )
    logical_valid = sem_valid and cfg_valid
    overall_valid = logical_valid and (len(op_errors) == 0)

    if not logical_valid:
        summary_status = "blocked"
    elif sem_warnings or cfg_warnings or not op_ready:
        summary_status = "needs_review"
    else:
        summary_status = "ready"

    all_errors = sem_errors + cfg_errors + op_errors
    all_warnings = sem_warnings + cfg_warnings + op_warnings
    rehearsal_check = None
    if wb.PREVIEW_ONLY and action_catalog.native_distribution(wb.RESEARCH) and logical_valid:
        import rehearsal
        import session_recorder
        try:
            if session_recorder.active_session_id():
                raise ValueError("Stop the notes session before rehearsing this plan.")
            rehearsal.check_plan(eval_scn["nodes"], devs)
            rehearsal_check = {"supported": True, "reason": "Supported offline. No phone or website is used."}
        except (ValueError, PermissionError) as err:
            rehearsal_check = {"supported": False, "reason": str(err)}

    binding_review = (_describe_planned_bindings(eval_scn, devs, defs, exp_resolved, waves, logical_valid, version_findings)
                      if local_binding_review else None)
    normal_run = None
    quick_run_plan_digest = ""
    if not local_binding_review and not wb.PREVIEW_ONLY:
        from puma_canvas.normal_readiness import describe
        quick_extra_blockers: list[str] = []
        if physical_targets:
            for did in physical_targets:
                if (cleanup_by_device.get(did) or {}).get("state") == "hardware_identity_missing":
                    quick_extra_blockers.append("hardware_identity_missing")
            if ios_nodes:
                if not host_is_macos:
                    quick_extra_blockers.append("ios_host")
                else:
                    for _code in ios_readiness_summary["blocking_codes"]:
                        quick_extra_blockers.append(_code)
            target_part_devs = {did: devs[did] for did in participants if did in devs}
            if _pending_reconciliations_for_devices(target_part_devs):
                quick_extra_blockers.append("reconciliation_pending")
            part_origins = {_derive_device_origin(dev) for dev in target_part_devs.values()}
            if "unknown" in part_origins:
                quick_extra_blockers.append("origin_invalid")
            if "synthetic" in part_origins and any(o != "synthetic" for o in part_origins):
                quick_extra_blockers.append("mixed_origins")
            for (did, aid), info in device_app_usage.items():
                pkgs = info["device"].get("packages") or []
                if not pkgs:
                    quick_extra_blockers.append("unscanned")
                elif not any(p.get("package") == info["app_def"]["package"] for p in pkgs):
                    quick_extra_blockers.append("missing_app")
        normal_run = describe(
            logical_valid=logical_valid, errors=all_errors, physical_targets=physical_targets,
            reviewed=supervised_bench, rejected=supervised_refusal,
            discovery_scope=discovery_scope,
            profile_configured=profile_configured, health=appium_status,
            appium_command=bool(appium_status and not appium_status["reachable"] and (shutil.which("appium.cmd") or shutil.which("appium"))),
            pledges=pledge_status, pins=recorded_app_pins, cleanup=cleanup_by_device,
            online=all(d["online"] for d in op_device_summaries),
            exploratory_chrome=bool(supervised_bench and bench.get("exploratory_chrome") is True),
            extra_blockers=quick_extra_blockers,
            appium_url=effective_appium_url,
            version_decisions=version_decisions,
            strict_profile=strict_profile,
        )
        if (not profile_configured and physical_targets
                and normal_run.get("quick_run_available_with_pledge")
                and scn.get("id") and type(scn.get("revision")) is int and scn["revision"] >= 1
                and not bp_expand_failed and not cycle_nodes and fp):
            from puma_canvas.normal_saved_plan import describe as _describe_saved_plan
            try:
                _qr = _describe_saved_plan(scn, eval_scn, devs, fp, direct_local_run=True)
                if not _qr.get("blockers"):
                    quick_run_plan_digest = _qr["digest"]
            except (ValueError, LookupError):
                quick_run_plan_digest = ""
    return {
        **({"binding_review": binding_review} if local_binding_review else {}),
        "rehearsal": rehearsal_check,
        "normal_run_readiness": normal_run,
        "quick_run_plan_digest": quick_run_plan_digest,
        "valid": overall_valid,
        "logical_valid": logical_valid,
        "operational_ready": op_ready,
        "validation_summary_status": summary_status,
        "errors": all_errors,
        "warnings": all_warnings,
        "layers": {
            "semantic": {
                "valid": sem_valid,
                "status": "blocked" if not sem_valid else ("unverified" if sem_warnings else "valid"),
                "errors": sem_errors,
                "warnings": sem_warnings,
            },
            "configuration": {
                "valid": cfg_valid,
                "status": "blocked" if not cfg_valid else ("warnings" if cfg_warnings else "valid"),
                "errors": cfg_errors,
                "warnings": cfg_warnings,
            },
            "operational": {
                "valid": op_ready if require_live_devices else len(op_errors) == 0,
                "ready": op_ready,
                "appium_ready": appium_ok,
                "status": "ready" if op_ready else ("blocked" if op_errors else "offline_or_unverified"),
                "errors": op_errors,
                "warnings": op_warnings,
                "devices": op_device_summaries,
                "recorded_app_pins": recorded_app_pins,
                "saved_app_versions": list(version_findings.values()),
                "version_decisions": version_decisions,
                "compatibility_readiness": compatibility_readiness,
                "ios_readiness": ios_readiness_summary,
            },
        },
        "version_decisions": version_decisions,
        "compatibility_readiness": compatibility_readiness,
        "execution_plan": waves,
        "run_review": _project_run_review(eval_scn, complete=not bp_expand_failed and not cycle_nodes),
        "node_issues": node_issues,
        "node_fixes": node_fixes,
        "node_states": node_states,
        "suggestions": suggestions,
        "resolved_configs": resolved_configs,
        "confirmed_recipient_scopes": ({
            nid: config["recipient_check"] for nid, config in exp_resolved.items()
            if (config.get("recipient_check") or {}).get("binding", {}).get("selection") == "configured_contact"
        } if not bp_expand_failed else {}),
        "blueprint_updates": bp_updates,
        "blueprint_step_states": blueprint_step_states,
        "manual_boundaries": [
            {
                "node_id": n["id"],
                "label": n.get("label") or n["id"],
                "device_id": n.get("device_id") or "",
                "requires_human_boundary_verification": True,
            }
            for n in eval_scn.get("nodes", [])
            if is_manual(n)
        ],
        "fingerprint": fp,
        "test_status": test_status,
        "execution_status": exec_status,
        "verification_status": verif_status,
        "latest_test": latest_test,
        "latest_execution": latest_exec,
    }
