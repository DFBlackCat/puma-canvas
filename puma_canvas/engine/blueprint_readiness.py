"""Pinned blueprint readiness checks"""

from __future__ import annotations

from typing import Any
import action_catalog
import workbench as wb


def _precheck_blueprint_nodes(
    scn: dict,
    devs: dict[str, dict],
    sem_errors: list[dict[str, Any]],
    cfg_errors: list[dict[str, Any]],
    cfg_warnings: list[dict[str, Any]],
    node_issues: dict[str, list[str]],
    node_fixes: dict[str, dict[str, Any]],
    *,
    defs: dict[str, dict] | None = None,
    profile_cache: dict | None = None,
) -> tuple[dict, dict, dict[str, dict], dict]:
    """Validate blueprint role bindings, exposed params, and check linked library updates before expansion."""
    from scenario_engine import (
        resolve_node_configuration,
    )
    import blueprints as bp_mod

    bp_updates: dict[str, dict] = {}
    bp_resolved: dict[str, dict] = {}
    bp_meta: dict[str, dict[str, Any]] = {}
    if not any(n.get("kind") == "blueprint" for n in scn["nodes"]):
        return bp_updates, bp_resolved, {}, bp_meta
    pcache = profile_cache if profile_cache is not None else {}
    with wb.transaction() as db:
        lib = {b["id"]: b for b in bp_mod.list_books_and_blueprints()["blueprints"]}
        for node in scn["nodes"]:
            if node.get("kind") != "blueprint":
                continue
            nid = node["id"]
            bp_resolved[nid] = resolve_node_configuration(node, scn, devs, db=db, defs=defs, profile_cache=pcache)
            bp_cfg = node.get("blueprint") or {}
            bp_id = str(bp_cfg.get("blueprint_id") or "")
            snap = bp_cfg.get("pinned_snapshot") if isinstance(bp_cfg.get("pinned_snapshot"), dict) else None
            meta_entry: dict[str, Any] = {
                "field_to_param": {},
                "step_issues": {},
                "step_fixes": {},
                "step_badges": {},
            }
            bp_meta[nid] = meta_entry
            if not snap or not snap.get("steps"):
                msg = "Blueprint node is missing its pinned snapshot specification."
                node_issues[nid].append(msg)
                fix = {"kind": "configure_node", "node_id": nid, "label": "Inspect blueprint"}
                node_fixes.setdefault(nid, fix)
                cfg_errors.append({"node_id": nid, "message": f"{node['label']}: {msg}", "fix": fix})
                continue

            req_reps = max(1, int(bp_cfg.get("requested_repetitions") or bp_cfg.get("repetitions") or 1))
            if snap.get("supports_repetitions") is False and req_reps > 1:
                msg = f"Blueprint '{snap.get('name', node['label'])}' does not support repetitions (requested {req_reps})."
                node_issues[nid].append(msg)
                fix = {"kind": "configure_node", "node_id": nid, "field": "bp_repetitions", "label": "Set repetitions to 1"}
                node_fixes.setdefault(nid, fix)
                cfg_errors.append({"node_id": nid, "message": f"{node['label']}: {msg}", "fix": fix})

            role_bindings = dict(bp_cfg.get("role_bindings") or {})
            distinct_roles: dict[str, list[str]] = {}
            missing_role_ids: dict[str, dict[str, Any]] = {}
            for role in (snap.get("roles") or []):
                rid = role["id"]
                did = str(role_bindings.get(rid) or "")
                if role.get("required", True) and (not did or did not in devs):
                    msg = f"Assign a physical device to role '{role.get('label', rid)}'."
                    node_issues[nid].append(msg)
                    fix = {
                        "kind": "assign_device",
                        "node_id": nid,
                        "role_id": rid,
                        "field": f"bp_role:{rid}",
                        "label": f"Map {role.get('label', rid)}",
                    }
                    node_fixes.setdefault(nid, fix)
                    cfg_errors.append({"node_id": nid, "message": f"{node['label']}: {msg}", "fix": fix})
                    missing_role_ids[rid] = {"msg": msg, "fix": fix, "badge": f"Map {role.get('label', rid)}"}
                elif did and role.get("distinct_from"):
                    for other_rid in role["distinct_from"]:
                        if str(role_bindings.get(other_rid) or "") == did:
                            msg = f"Roles '{role.get('label', rid)}' and '{other_rid}' should normally map to different phones."
                            cfg_warnings.append({
                                "node_id": nid,
                                "message": f"{node['label']}: {msg}",
                                "fix": {"kind": "configure_node", "node_id": nid, "field": f"bp_role:{rid}", "label": "Review role mapping"},
                            })
                            distinct_roles.setdefault(did, []).append(rid)

            pvals = bp_resolved[nid]["inputs"]
            for pdef in (snap.get("exposed_params") or []):
                pname = pdef["name"]
                plabel = str(pdef.get("label") or pname)
                for b in (pdef.get("bindings") or []):
                    b_key = (str(b.get("step_id") or ""), str(b.get("target") or "inputs"), str(b.get("field") or ""))
                    if b_key[0] and b_key[2]:
                        meta_entry["field_to_param"][b_key] = (pname, plabel, pdef.get("kind", "text"))
                raw_pval = str(pvals.get(pname) or "").strip()
                if pdef.get("required") and not raw_pval:
                    msg = f"Missing required parameter '{plabel}'."
                    node_issues[nid].append(msg)
                    fix = {
                        "kind": "configure_node",
                        "node_id": nid,
                        "field": f"bp_param:{pname}",
                        "label": f"Fill {plabel}",
                    }
                    node_fixes.setdefault(nid, fix)
                    cfg_errors.append({"node_id": nid, "message": f"{node['label']}: {msg}", "fix": fix})
                    for b in (pdef.get("bindings") or []):
                        sid = str(b.get("step_id") or "")
                        if sid:
                            meta_entry["step_issues"].setdefault(sid, []).append(msg)
                            meta_entry["step_fixes"].setdefault(sid, fix)
                            meta_entry["step_badges"].setdefault(sid, f"Fill {plabel}")
                elif raw_pval and not action_catalog.contains_template_var(raw_pval):
                    val_err = ""
                    try:
                        action_catalog.blueprint_parameter_literal(pdef, raw_pval)
                    except (ValueError, TypeError) as err:
                        val_err = f"Parameter '{plabel}': {err}"
                    if val_err:
                        node_issues[nid].append(val_err)
                        fix = {
                            "kind": "configure_node",
                            "node_id": nid,
                            "field": f"bp_param:{pname}",
                            "label": f"Fix {plabel}",
                        }
                        node_fixes.setdefault(nid, fix)
                        cfg_errors.append({"node_id": nid, "message": f"{node['label']}: {val_err}", "fix": fix})
                        for b in (pdef.get("bindings") or []):
                            sid = str(b.get("step_id") or "")
                            if sid:
                                meta_entry["step_issues"].setdefault(sid, []).append(val_err)
                                meta_entry["step_fixes"].setdefault(sid, fix)
                                meta_entry["step_badges"].setdefault(sid, f"Fix {plabel}")

            for st in (snap.get("steps") or []):
                sid = str(st.get("id") or "")
                rid = str(st.get("role_id") or "")
                if rid and rid in missing_role_ids and sid:
                    rinfo = missing_role_ids[rid]
                    meta_entry["step_issues"].setdefault(sid, []).append(rinfo["msg"])
                    meta_entry["step_fixes"].setdefault(sid, rinfo["fix"])
                    meta_entry["step_badges"].setdefault(sid, rinfo["badge"])

            if bp_cfg.get("instance_mode", "linked") == "linked" and bp_id in lib:
                diff = bp_mod.compare_blueprint_versions(snap, lib[bp_id])
                if diff["has_update"]:
                    bp_updates[nid] = diff

            if (snap.get("imported_warnings") or snap.get("stripped_authorisations")):
                cfg_warnings.append({
                    "node_id": nid,
                    "message": f"{node['label']}: Imported blueprint requires review of device roles and write authorisations before execution.",
                    "fix": {"kind": "configure_node", "node_id": nid, "label": "Review blueprint"},
                })
    return bp_updates, bp_resolved, {n["id"]: n for n in scn["nodes"] if n.get("kind") == "blueprint"}, bp_meta
