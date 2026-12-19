"""Predict compatible next steps without asserting execution or observation."""

from copy import deepcopy
from typing import Any

import action_catalog
import workbench as wb
from .blueprint_compiler import expand_scenario_blueprints
from .models import normalize_scenario
from .validator import _topological_waves


_HAZARDOUS_PREREQ_TOKENS = (
    "delete", "remove", "restore", "clear", "leave", "bin", "drop",
    "send", "reply", "react", "forward", "edit", "create", "rename",
    "copy", "move", "compress", "extract", "mute", "end_", "stop_",
    "activate", "deactivate", "uninstall", "reset", "download", "post_",
)
_SAFE_NAV_PREFIXES = ("browse_", "open_", "view_", "list_", "get_", "search_", "select_")


def _is_safe_navigation_prerequisite(act: dict, sp: dict) -> bool:
    aid = str(act.get("id") or "")
    if not sp.get("self_navigating"):
        return False
    if any(tok in aid for tok in _HAZARDOUS_PREREQ_TOKENS):
        return False
    if sp.get("effect") == "read_only":
        return True
    return sp.get("effect") == "unclassified" and aid.startswith(_SAFE_NAV_PREFIXES)


def _find_state_changing_helper(app_def: dict, model: dict) -> dict | None:
    """Select the simplest non-destructive self-navigating state-changing helper when verifying state."""
    specs = model.get("actions", {})
    cands = []
    for a in app_def.get("actions", []):
        sp = specs.get(a["id"], {})
        aid = a["id"]
        if any(tok in aid for tok in ("delete", "remove", "restore", "clear", "leave", "bin", "uninstall", "reset")):
            continue
        if sp.get("self_navigating") and sp.get("effect") == "state_changing":
            cands.append((0 if sp.get("entry_contextual") else 1, len(a.get("fields", [])), aid, a))
    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], x[1], x[2]))
    return cands[0][3]


def _find_recovery_action_for_state(app_def: dict, app_model: dict, target_state: str, current_state: str = "") -> dict | None:
    """Find a deterministic, non-destructive navigation action on the same app that enters target_state."""
    specs = app_model.get("actions", {})
    init_state = app_model.get("initial_state", "")
    cands = []
    for act in app_def.get("actions", []):
        sp = specs.get(act["id"], {})
        if not _is_safe_navigation_prerequisite(act, sp):
            continue
        if target_state and (sp.get("end_state") == target_state or sp.get("entry_state") == target_state):
            aid = act["id"]
            nav_rank = 0 if aid.startswith(("browse_", "open_", "view_", "select_")) else (1 if aid.startswith(("list_", "get_", "search_")) else 2)
            eff_rank = 0 if sp.get("effect") == "read_only" else 1
            cands.append((eff_rank, nav_rank, len(act.get("fields", [])), aid, act))
    if cands:
        cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
        return cands[0][4]
    if target_state == init_state:
        for act in app_def.get("actions", []):
            sp = specs.get(act["id"], {})
            if sp.get("navigation_mode") == "session_startup":
                return act
    return None


_SENDER_INDICATOR_ACTIONS = {"is_message_marked_sent", "is_message_marked_delivered", "is_message_marked_read"}
_SENDER_INDICATOR_APPS = {"whatsapp", "ios_whatsapp", "ios_messages"}


def _verification_plan_gate(app_id: str, action_id: str, source: dict | None) -> tuple[str, str]:
    """Only qualified predicates can inherit a direct predecessor's planned state."""
    if source is None or source.get("app_id") != app_id:
        return "incompatible", "Needs a direct preceding action on the same app and phone."
    if app_id in _SENDER_INDICATOR_APPS and action_id in _SENDER_INDICATOR_ACTIONS:
        if source.get("action_id") != "send_message":
            return "prerequisite", "Needs a directly linked send-message step. This checks the sender’s UI only."
        return "valid", "Can check the sender’s indicator after that send. This is not an observation on the receiving phone."
    return "unknown", "No pinned preceding-action contract establishes what this check needs."


def _simulate_scenario_states(
    scn: dict,
    devs: dict[str, dict],
    defs: dict[str, dict],
    state_models: dict[str, dict],
    *,
    profile_cache: dict | None = None,
    strict_projection: bool = False,
) -> dict:
    """Simulate independent per-(device, app) UI states, transitions, context memory, and cross-device links."""
    from scenario_engine import resolve_node_configuration
    waves, cycle_nodes = _topological_waves(scn["nodes"], scn["edges"])
    node_map = {n["id"]: n for n in scn["nodes"]}
    # Track state independently per (device_id, app_id), foreground app per device, and resolved node configs
    app_sessions: dict[tuple[str, str], dict] = {}
    fg_app: dict[str, str] = {}
    sent_events: dict[tuple[str, str], str] = {}
    node_states: dict[str, dict] = {}
    suggestions: list[dict] = []
    resolved_cache: dict[str, dict] = {}
    pcache = profile_cache if profile_cache is not None else {}

    with wb.transaction() as db:
        for n in scn["nodes"]:
            resolved_cache[n["id"]] = resolve_node_configuration(n, scn, devs, db=db, defs=defs, profile_cache=pcache)

    # The primary projection assumes actions return. Explore failure edges in
    # isolated projections so they never overwrite the primary device state.
    primary = (app_sessions, fg_app, sent_events)
    projections = {(): primary}
    node_paths = {}
    states_before = {}
    failure_sources = {e["from"] for e in scn["edges"] if e["condition"] == "on_failure"}
    incoming = {nid: [] for nid in node_map}
    for edge in scn["edges"]:
        if edge["to"] in incoming:
            incoming[edge["to"]].append(edge)
    ordered_ids = [nid for w in waves for nid in w] + [n["id"] for n in scn["nodes"] if n["id"] in cycle_nodes]
    for nid in ordered_ids:
        node = node_map[nid]
        paths = []
        for edge in incoming[nid]:
            predecessor = edge["from"]
            parent_path = node_paths.get(predecessor, ())
            condition = edge["condition"]
            if condition == "on_failure" or condition.startswith("if_contains:"):
                path = (*parent_path, f"{condition}:{predecessor}")
                if path not in projections:
                    base = states_before.get(predecessor, projections[parent_path]) if condition == "on_failure" else projections[parent_path]
                    projections[path] = deepcopy(base)
                paths.append(path)
            else:
                paths.append(parent_path)
        # At an OR-join, prefer the primary path and expose ambiguity to the caller.
        path = min(paths, key=len) if paths else ()
        node_paths[nid] = path
        app_sessions, fg_app, sent_events = projections[path]
        if nid in failure_sources:
            states_before[nid] = deepcopy(projections[path])
        if node["kind"] in {"group", "loop", "condition", "parallel"}:
            node_states[nid] = {"state_status": "control", "entry_state": "", "end_state": "", "warnings": [], "errors": []}
            continue

        did = node["device_id"]
        app_id = node["app_id"]
        app_def = defs.get(app_id)
        act_def = next((a for a in (app_def or {}).get("actions", []) if a["id"] == node["action_id"]), None)
        act_fields = {f["name"]: f for f in (act_def or {}).get("fields", [])}
        model = state_models.get(app_id, {})
        spec = (model.get("actions") or {}).get(node["action_id"], {})
        rconf = resolved_cache[nid]
        eff_in = rconf["inputs"]
        n_errs: list[str] = []
        n_warns: list[str] = []
        if len(set(paths)) > 1:
            n_warns.append("Alternative predecessors may leave different device states. Review the branch conditions.")
        if any(edge["condition"].startswith("if_contains:") for edge in incoming[nid]):
            n_warns.append("This branch depends on recorded execution text and is projected separately.")

        if node["action_id"] == "manual_checkpoint":
            prev_fg = fg_app.get(did, "")
            node_states[nid] = {
                "state_status": "valid",
                "entry_state": "manual",
                "end_state": "manual",
                "app_switched_from": prev_fg if (prev_fg and prev_fg != app_id) else "",
                "warnings": [],
                "errors": [],
            }
            continue

        sess_key = (did or "_unassigned", app_id)
        sess = app_sessions.setdefault(sess_key, {
            "current_state": model.get("initial_state", ""),
            "started": False,
            "context": {},
            "had_action": False,
            "had_state_change": False,
        })
        prev_fg = fg_app.get(did, "")
        switched = bool(prev_fg and prev_fg != app_id)
        if switched and sess["started"]:
            # Switching apps means we cannot assume non-self-navigating screen remained active
            sess["active_surface_lost"] = True
        else:
            sess["active_surface_lost"] = False

        nav_mode = spec.get("navigation_mode", "unknown")
        req_state = spec.get("entry_state", "")
        end_state = spec.get("end_state", "") or req_state
        req_ctx = list(spec.get("required_context_params") or [])
        state_status = "valid"

        if nav_mode == "post_action_verification":
            direct = [node_map[e["from"]] for e in incoming[nid]
                      if e["condition"] in {"always","on_success"} and e["from"] in node_map
                      and node_map[e["from"]]["device_id"] == did]
            source = direct[0] if len(direct) == 1 else None
            state_status, note = _verification_plan_gate(app_id, node["action_id"], source)
            if state_status == "valid" and (
                prev_fg != app_id or node_states.get(source["id"], {}).get("state_status") != "valid"
            ):
                state_status, note = "prerequisite", "The linked send does not establish the needed app state."
            if state_status == "valid":
                observed_text = str(eff_in.get("message_text", ""))
                sent_text = str(resolved_cache[source["id"]]["inputs"].get("message_text", ""))
                if not sent_text or not observed_text or sent_text != observed_text or "{{" in sent_text:
                    state_status, note = "prerequisite", "Use the same known message text as the directly linked send."
            if state_status == "incompatible":
                n_errs.append(note)
            elif state_status != "valid":
                n_warns.append(note)
        elif nav_mode == "unknown" or not model.get("is_state_graph"):
            state_status = "unknown"
            n_warns.append(f"No verified PUMA StateGraph metadata for {app_id}.{node['action_id']} — physical test required to verify entry state.")
        else:
            # Verify StateGraph transition reachability from sess["current_state"] -> req_state
            start_st = sess["current_state"] or model.get("initial_state", "")
            paths = model.get("shortest_paths", {})
            if req_state and start_st and start_st in paths and req_state not in paths[start_st]:
                state_status = "incompatible"
                n_errs.append(f"No StateGraph path from '{start_st}' to required state '{req_state}' in {app_def['name']}.")
            # Distinguish missing action parameters vs missing optional navigation context cleanly:
            # 1) When an action itself requires parameter `p`, supply `p` directly (configuration issue), NEVER recommend inserting a side-effecting action.
            # 2) Only optional/omitted context parameters (`not fld.get("required")`) outside `req_state` suggest a safe navigation prerequisite.
            missing_ctx = (
                [] if spec.get("delegates_action") else
                [p for p in req_ctx if p != "tab_index" and not str(eff_in.get(p) or "").strip() and not sess["context"].get(p)]
            )
            missing_opt_ctx = [p for p in missing_ctx if not act_fields.get(p, {}).get("required")]
            missing_req_ctx = [p for p in missing_ctx if act_fields.get(p, {}).get("required")]
            if missing_opt_ctx:
                already_there = (sess["started"] and not sess["active_surface_lost"] and sess["current_state"] == req_state)
                if not already_there:
                    state_status = "prerequisite"
                    n_warns.append(
                        f"'{node['label']}' enters '{req_state}' which needs active {', '.join(missing_opt_ctx)} navigation context from a prior step."
                    )
                    if app_def:
                        helper = _find_recovery_action_for_state(app_def, model, req_state, start_st)
                        if helper and helper["id"] != node["action_id"]:
                            suggestions.append({
                                "target_node_id": nid,
                                "before_node_id": nid,
                                "insert_app_id": app_id,
                                "insert_action_id": helper["id"],
                                "insert_label": helper["label"],
                                "reason": f"Missing navigation context ({', '.join(missing_opt_ctx)}): insert '{helper['label']}' first or configure it.",
                            })
            elif missing_req_ctx and app_def:
                already_there = (sess["started"] and not sess["active_surface_lost"] and sess["current_state"] == req_state)
                if not already_there:
                    state_status = "prerequisite"
                    lbls = [((act_fields.get(p) or {}).get("presentation") or {}).get("display_name") or (act_fields.get(p) or {}).get("label") or p for p in missing_req_ctx]
                    n_warns.append(
                        f"Configure {', '.join(lbls)} on '{node['label']}' to establish '{req_state}' ({', '.join(missing_req_ctx)})."
                    )

        # Flag semantic missing optional context (e.g. delete_message_for_everyone outside chat_state)
        if nav_mode not in {"unknown", "post_action_verification"} and model.get("is_state_graph") and req_ctx and not spec.get("delegates_action"):
            already_there = (not switched and any(
                node_states[p]["end_state"] == req_state
                for p in [e["from"] for e in scn["edges"] if e["to"] == nid]
                if p in node_states
            ))
            for p in req_ctx:
                fld = act_fields.get(p)
                if fld and not fld.get("required") and not str(eff_in.get(p) or "").strip() and not sess["context"].get(p) and not already_there:
                    if state_status == "valid":
                        state_status = "prerequisite"
                    n_warns.append(
                        f"'{node['label']}' enters '{req_state}' which needs '{p}' context or a preceding {app_def['name']} navigation action."
                    )

        projection_status = state_status
        projection_reason = n_errs[0] if n_errs else (n_warns[0] if n_warns else "")
        if strict_projection and state_status == "valid":
            if nid in cycle_nodes or len(incoming[nid]) > 1 or any(
                edge["condition"] not in {"always", "on_success"} for edge in incoming[nid]
            ):
                projection_status = "unknown"
                projection_reason = "The preceding branch outcome is not established."
            elif any(node_states.get(edge["from"], {}).get("projection_status") != "valid"
                     for edge in incoming[nid]):
                projection_status = "prerequisite"
                projection_reason = "An earlier step has no qualified planning state."
            elif any("{{" in str(value) for value in eff_in.values()):
                projection_status = "unknown"
                projection_reason = "An earlier step depends on unresolved runtime input."
            elif act_def and app_def:
                # Check the same pinned declaration used by the compiler. Inherited
                # context can qualify only if an earlier step actually projected it.
                resolved = {**{p:sess["context"][p] for p in req_ctx if p in sess["context"]}, **eff_in}
                try:
                    action_catalog.validate_steps(app_def, [{"action":node["action_id"], "inputs":resolved,
                        **{k:node["assertions"][k] for k in ("expected", "check", "target")}}], allow_vars=False)
                except (ValueError, OverflowError) as err:
                    projection_status = "prerequisite"
                    projection_reason = str(err)
        if (strict_projection and projection_status == "valid") or (
            not strict_projection and state_status in {"valid", "unknown"}
        ):
            fg_app[did] = app_id
            sess["started"] = True
            sess["had_action"] = True
            if spec.get("effect") == "state_changing" or node.get("target_device_id"):
                sess["had_state_change"] = True
            if end_state:
                sess["current_state"] = end_state
            for p in req_ctx:
                if str(eff_in.get(p) or "").strip():
                    sess["context"][p] = eff_in[p]

            # Cross-device communication pairing check
            if node.get("target_device_id"):
                sent_events[(node["target_device_id"], app_id)] = nid
            if (did, app_id) in sent_events and spec.get("effect") == "read_only":
                # Verify causal edge connects sender -> receiver when both exist in scenario
                sender_id = sent_events[(did, app_id)]
                has_path = any(e["from"] == sender_id and e["to"] == nid for e in scn["edges"])
                if not has_path:
                    n_warns.append(f"Runs on target phone for '{node_map[sender_id]['label']}' without a sequential wire from sender.")


        prev_ctx = dict(sess["context"])
        node_states[nid] = {
            "state_status": state_status,
            "projection_status": projection_status,
            "projection_reason": projection_reason,
            "entry_state": req_state,
            "end_state": end_state,
            "navigation_mode": nav_mode,
            "effect": spec.get("effect", "unclassified"),
            "app_switched_from": prev_fg if switched else "",
            "inherited_context": {p: prev_ctx[p] for p in req_ctx if p in prev_ctx and not str(eff_in.get(p) or "").strip()},
            "device_app_state": deepcopy(sess),
            "warnings": n_warns,
            "errors": n_errs,
        }

    app_sessions, fg_app, _ = primary
    return {
        "node_states": node_states,
        "app_sessions": {f"{k[0]}::{k[1]}": v for k, v in app_sessions.items()},
        "fg_app": fg_app,
        "suggestions": suggestions,
        "resolved_configs": resolved_cache,
    }


def _ctx_satisfied_by_action(param: str, act_fields: dict[str, dict], spec: dict) -> bool:
    """True when an action parameter has a required input or non-None default (including delegated @action calls)."""
    if spec.get("delegates_action"):
        return any(f.get("required") for f in act_fields.values())
    fld = act_fields.get(param)
    if not fld:
        return False
    if fld.get("required"):
        return True
    default_val = fld.get("default")
    if default_val not in (None, "", "None"):
        return True
    # Optional selector index defaults to current active tab/surface when omitted
    return param == "tab_index"


def classify_next_actions(raw: dict, selected_node_id: str) -> dict:
    """Classify every inventory action strictly on Layer 1 Semantic Compatibility after selected_node_id."""
    scn = normalize_scenario(raw)
    defs = action_catalog.definitions(wb.RESEARCH)
    state_models = action_catalog.app_state_models(wb.RESEARCH)
    devs = {d["id"]: d for d in wb.devices()}

    sel = next((n for n in scn["nodes"] if n["id"] == selected_node_id), None)
    if not sel:
        return {"selected_node_id": "", "apps": {}, "suggestions": [], "device_readiness": None}

    try:
        exp_scn = expand_scenario_blueprints(scn)
    except (ValueError, LookupError):
        exp_scn = scn
    sim = _simulate_scenario_states(exp_scn, devs, defs, state_models, strict_projection=True)

    if sel["kind"] == "blueprint":
        exp_matches = [
            n for n in exp_scn["nodes"]
            if (n.get("blueprint_provenance") or {}).get("source_blueprint_node_id") == selected_node_id
        ]
        if not exp_matches:
            return {"selected_node_id": selected_node_id, "apps": {}, "suggestions": [], "device_readiness": None}
        child_id_set = {n["id"] for n in exp_matches}
        internal_from = {e["from"] for e in exp_scn["edges"] if e["from"] in child_id_set and e["to"] in child_id_set}
        exit_candidates = [n for n in exp_matches if n["id"] not in internal_from] or exp_matches
        eff_sel = exit_candidates[-1]
        effective_sel_id = eff_sel["id"]
        sel_did = eff_sel["device_id"]
        sel_app = eff_sel["app_id"]
    else:
        child_id_set = {selected_node_id}
        effective_sel_id = selected_node_id
        eff_sel = sel
        sel_did = sel["device_id"]
        sel_app = sel["app_id"]

    sel_state_info = sim["node_states"].get(effective_sel_id, {})
    projection = sel_state_info.get("projection_status", "unknown")
    projection_reason = sel_state_info.get("projection_reason", "")
    if sel["kind"] == "blueprint" and len(exit_candidates) != 1:
        projection = "unknown"
        projection_reason = "The blueprint has no single qualified exit."
    cur_sess = (sel_state_info.get("device_app_state") or {}) if sel_did else (
        sim["app_sessions"].get(f"_unassigned::{sel_app}") or {}
    )
    cur_st = sel_state_info.get("end_state") or cur_sess.get("current_state", "")
    cur_ctx = cur_sess.get("context", {})

    # Summarize device-level operational readiness once rather than flagging every action row.
    dev = devs.get(sel_did)
    dev_readiness = None
    if sel_did and dev:
        pkgs = dev.get("packages") or []
        missing_pkgs = [
            {"app_id": aid, "name": ad["name"], "package": ad["package"]}
            for aid, ad in defs.items()
            if pkgs and not any(p.get("package") == ad["package"] for p in pkgs)
        ]
        dev_readiness = {
            "device_id": dev["id"],
            "alias": dev["alias"],
            "online": dev.get("state") == "device",
            "state": dev.get("state", "offline"),
            "missing_package_count": len(missing_pkgs),
        }

    out_apps: dict[str, dict[str, dict]] = {}
    for aid, app_def in defs.items():
        model = state_models.get(aid, {})
        paths = model.get("shortest_paths", {})
        init_st = model.get("initial_state", "")
        act_map: dict[str, dict] = {}
        for act in app_def["actions"]:
            sp = (model.get("actions") or {}).get(act["id"], {})
            nav = sp.get("navigation_mode", "unknown")
            req_st = sp.get("entry_state", "")
            end_st = sp.get("end_state", "") or req_st
            req_ctx = list(sp.get("required_context_params") or [])
            act_fields = {f["name"]: f for f in act.get("fields", [])}

            status = "compatible"
            reason = f"Starts cleanly on {app_def['name']} ({req_st or 'initial'})."
            suggestion = None
            auto_navigates = bool(sp.get("self_navigating"))

            if nav == "unknown" or not model.get("is_state_graph"):
                status = "unknown"
                reason = "Unverified StateGraph contract — physical verification required."
            elif nav == "post_action_verification":
                pref_status, reason = _verification_plan_gate(aid, act["id"], eff_sel if aid == sel_app else None)
                status = "compatible" if pref_status == "valid" else pref_status
            elif aid == sel_app:
                if req_st and cur_st and cur_st in paths and req_st not in paths[cur_st]:
                    status = "incompatible"
                    reason = f"Incompatible: unreachable from '{cur_st}' to '{req_st}' in {app_def['name']} StateGraph."
                else:
                    already_at_state = bool(req_st and cur_st == req_st)
                    # @action methods automatically invoke go_to_state() using supplied parameters;
                    # only optional/unset contextual parameters when outside req_st require a prerequisite step.
                    missing_ctx = [
                        p for p in req_ctx
                        if not cur_ctx.get(p) and not already_at_state and not _ctx_satisfied_by_action(p, act_fields, sp)
                    ]
                    if missing_ctx:
                        status = "prerequisite"
                        reason = f"Prerequisite: needs active {', '.join(missing_ctx)} context or an earlier {app_def['name']} navigation step."
                        helper = _find_recovery_action_for_state(app_def, model, req_st, cur_st)
                        if helper and helper["id"] != act["id"]:
                            suggestion = {"app_id": aid, "action_id": helper["id"], "label": helper["label"]}
                    else:
                        status = "compatible"
                        hops = max(0, len((paths.get(cur_st or init_st, {}) or {}).get(req_st, [])) - 1) if req_st else 0
                        if already_at_state:
                            reason = f"Compatible: already in '{req_st}' → '{end_st}' (0 hops)."
                        elif hops > 0:
                            reason = f"Compatible: auto-navigates '{cur_st or init_st}' → '{req_st}' ({hops} StateGraph step{'s' if hops != 1 else ''})."
                        else:
                            reason = f"Compatible from '{cur_st or init_st or 'initial'}' → '{end_st or 'initial'}'."
            else:
                if req_st and init_st and init_st in paths and req_st not in paths[init_st]:
                    status = "incompatible"
                    reason = f"Incompatible: '{req_st}' is not reachable from {app_def['name']} initial state '{init_st}'."
                else:
                    missing_switch_ctx = [
                        p for p in req_ctx
                        if not _ctx_satisfied_by_action(p, act_fields, sp)
                    ]
                    if missing_switch_ctx:
                        status = "prerequisite"
                        reason = f"Prerequisite on app switch: enter active {', '.join(missing_switch_ctx)} in {app_def['name']} first."
                        helper = _find_recovery_action_for_state(app_def, model, req_st, init_st)
                        if helper and helper["id"] != act["id"]:
                            suggestion = {"app_id": aid, "action_id": helper["id"], "label": helper["label"]}
                    else:
                        status = "compatible"
                        hops = max(0, len((paths.get(init_st, {}) or {}).get(req_st, [])) - 1) if req_st and init_st else 0
                        reason = (
                            f"Compatible: switches cleanly to {app_def['name']}"
                            + (f" and auto-navigates ({init_st} → {req_st}, {hops} step{'s' if hops != 1 else ''})." if hops > 0 else f" ({req_st or init_st or 'initial'}).")
                        )

            if status == "compatible" and projection != "valid":
                status = "prerequisite" if projection in {"prerequisite","incompatible"} else "unknown"
                reason = "Previous state not established. " + projection_reason
                suggestion = None
            tone = {"compatible": "green", "prerequisite": "amber", "unknown": "amber", "incompatible": "grey"}[status]
            act_map[act["id"]] = {
                "status": status,
                "tone": tone,
                "reason": reason,
                "effect": sp.get("effect", "unclassified"),
                "entry_state": req_st,
                "end_state": end_st,
                "auto_navigates": auto_navigates,
                "continuation": status == "compatible" and aid == sel_app,
                "suggestion": suggestion,
            }
        out_apps[aid] = act_map

    return {
        "selected_node_id": selected_node_id,
        "selected_app_id": sel_app,
        "prior_projection":{"status":projection,"reason":projection_reason},
        "apps": out_apps,
        "suggestions": [s for s in sim["suggestions"] if s.get("target_node_id") in (child_id_set | {selected_node_id})],
        "device_readiness": dev_readiness,
    }


def classify_placed_blueprint_link(raw: dict, selected_node_id: str, target_node_id: str) -> dict:
    """Assess a proposed wire against the placed, pinned instance, never a library preview."""
    scenario = normalize_scenario(raw)
    target = next((n for n in scenario["nodes"] if n["id"] == target_node_id and n["kind"] == "blueprint"), None)
    if not target or target_node_id == selected_node_id or not any(n["id"] == selected_node_id for n in scenario["nodes"]):
        raise ValueError("Choose an existing source and a different placed blueprint.")
    config = target.get("blueprint") or {}
    base = {"target_node_id":target_node_id,"revision":config.get("revision"),"content_hash":config.get("content_hash"),
            "assessment_scope":"placed_blueprint"}
    def result(status, reason):
        return {**base,"status":status,"reason":reason,
                "tone":{"compatible":"green","prerequisite":"amber","unknown":"amber","incompatible":"grey"}[status]}
    if not config.get("pinned_snapshot") and not config.get("revision"):
        return result("unknown","The placed group has no pinned revision; current library contents are not used for this check.")
    defs = action_catalog.definitions(wb.RESEARCH)
    models = action_catalog.app_state_models(wb.RESEARCH)
    devs = {d["id"]:d for d in wb.devices()}
    scenario["edges"].append({"id":"proposed-wire","from":selected_node_id,"to":target_node_id,"condition":"always"})
    try:
        expanded = expand_scenario_blueprints(scenario)
        _,cycles = _topological_waves(expanded["nodes"],expanded["edges"])
        if cycles:
            return result("incompatible","The proposed connection creates a cycle.")
        projected = _simulate_scenario_states(expanded,devs,defs,models,strict_projection=True)
    except (LookupError,ValueError) as error:
        return result("unknown",f"The pinned instance could not be checked: {error}")
    ids = [n["id"] for n in expanded["nodes"]
           if (n.get("blueprint_provenance") or {}).get("source_blueprint_node_id") == target_node_id]
    states = [projected["node_states"].get(nid,{}) for nid in ids]
    for bad in ("incompatible","unknown","prerequisite"):
        found = next((state for state in states if state.get("projection_status","unknown") == bad),None)
        if found is not None:
            return result(bad,found.get("projection_reason") or "Review the placed group’s steps, parameters and phone roles.")
    if not states or not all(config.get("role_bindings",{}).get(role.get("id")) for role in (config.get("pinned_snapshot") or {}).get("roles",[])):
        return result("prerequisite","Review phone roles assigned on the placed blueprint before interpreting this plan.")
    return result("compatible","The pinned steps and roles can follow in the plan. This does not check a device or establish an outcome.")


def classify_blueprints_next(raw: dict, selected_node_id: str) -> dict:
    """Classify every saved blueprint on Lichess-style entry-step semantic compatibility after selected_node_id."""
    import blueprints as bp_mod

    lib = bp_mod.list_books_and_blueprints()
    bps = lib["blueprints"]
    action_cls = classify_next_actions(raw, selected_node_id) if selected_node_id else {}
    apps_cls = action_cls.get("apps") or {}
    defs = action_catalog.definitions(wb.RESEARCH)
    models = action_catalog.app_state_models(wb.RESEARCH)
    out: dict[str, dict[str, Any]] = {}
    for bp in bps:
        steps = list(bp.get("steps") or [])
        in_set = {e["to"] for e in (bp.get("edges") or [])}
        entries = [st for st in steps if st["id"] not in in_set]
        candidates = [(apps_cls.get(st.get("app_id", "")) or {}).get(st.get("action_id", ""))
                      for st in entries]
        statuses = {c["status"] if c else "unknown" for c in candidates} or {"unknown"}
        st = next(k for k in ("incompatible", "unknown", "prerequisite", "compatible") if k in statuses)
        issue = next((c["reason"] for c in candidates if c and c["status"] == st), "")
        if st == "unknown" and not issue:
            issue = "At least one starting action has no established planning context."
        # Inspect the internal plan separately. Roles are distinct placeholders;
        # this never assumes their actual bindings or observes any device.
        internal = normalize_scenario({"nodes":[
            {**step,"device_id":step.get("role_id") or "unbound-role",
             "target_device_id":step.get("target_role_id") or ""} for step in steps],
            "edges":bp.get("edges") or []})
        projection = _simulate_scenario_states(internal, {}, defs, models, strict_projection=True)
        later = {nid:v for nid,v in projection["node_states"].items()
                 if nid not in {e["id"] for e in entries} and v.get("projection_status") != "valid"}
        if st == "compatible" and later:
            issues = {v.get("projection_status") or "unknown" for v in later.values()}
            st = next(k for k in ("incompatible","unknown","prerequisite") if k in issues or k == "unknown" and "control" in issues)
            issue = "Later step needs review: " + next((v.get("projection_reason","") for v in later.values()
                                                         if v.get("projection_status") == st), "")
        scope = "Entry compatibility and internal steps checked against saved inputs only; actual phone bindings and outcomes are not checked."
        out[bp["id"]] = {
            "status":st, "tone":{"compatible":"green","prerequisite":"amber","unknown":"amber","incompatible":"grey"}[st],
            "reason":f"{issue} {scope}".strip(), "assessment_scope":"blueprint_template",
            "entry_action_count":len(entries), "later_steps_needing_review":len(later),
        }
    return {"selected_node_id": selected_node_id, "blueprints": out}
