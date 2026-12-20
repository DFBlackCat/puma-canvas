"""Pinned blueprint expansion and revision-preserving graph editing."""

import copy
import random
import uuid
from typing import Any

import action_catalog
from .models import normalize_scenario
from .provenance import _SENSITIVE_BINDING_KEYS
from .variable_resolver import _resolve_seeded_value


def expand_scenario_blueprints(raw_or_scn: dict, *, _visited: frozenset[str] = frozenset()) -> dict:
    """Deterministically compile all blueprint nodes into standard PUMA action nodes and edges."""
    import blueprints as bp_mod

    scn = normalize_scenario(raw_or_scn)
    if not any(n.get("kind") == "blueprint" for n in scn["nodes"]):
        return scn

    bp_output_map: dict[str, dict[str, tuple[str, str]]] = {}
    bp_name_map: dict[str, str] = {}
    entry_map: dict[str, list[str]] = {}
    exit_map: dict[str, list[str]] = {}
    expanded_nodes: list[dict[str, Any]] = []
    new_edges: list[dict[str, Any]] = []

    for node in scn["nodes"]:
        if node.get("kind") != "blueprint":
            expanded_nodes.append(copy.deepcopy(node))
            continue

        nid = node["id"]
        bp_cfg = node.get("blueprint") or {}
        bp_id = str(bp_cfg.get("blueprint_id") or "")
        if bp_id and bp_id in _visited:
            raise ValueError(f"Recursive blueprint reference detected for '{bp_id}'.")

        snap = bp_cfg.get("pinned_snapshot")
        if not snap and bp_id:
            try:
                snap = bp_mod.get_blueprint(bp_id, revision=int(bp_cfg.get("revision") or 0))
            except LookupError as err:
                raise ValueError(str(err)) from err
        if not isinstance(snap, dict) or not snap.get("steps"):
            raise ValueError(f"Blueprint '{node['label']}' has no pinned specification snapshot.")

        steps = list(snap.get("steps") or [])
        bp_edges = list(snap.get("edges") or [])
        waves, cycle = bp_mod._step_waves(steps, bp_edges)
        if cycle:
            raise ValueError(f"Blueprint '{node['label']}' contains a cycle: {', '.join(cycle)}.")

        ordered_steps = [next(s for s in steps if s["id"] == sid) for w in waves for sid in w]
        in_set = {e["to"] for e in bp_edges}
        out_set = {e["from"] for e in bp_edges}
        bp_entries = [s["id"] for s in ordered_steps if s["id"] not in in_set] or [ordered_steps[0]["id"]]
        bp_exits = [s["id"] for s in ordered_steps if s["id"] not in out_set] or [ordered_steps[-1]["id"]]

        bp_name_map[nid] = str(snap.get("name") or bp_cfg.get("name") or node.get("label") or nid)
        reps = 1 if snap.get("supports_repetitions") is False else max(1, min(50, int(bp_cfg.get("repetitions") or 1)))
        delay_between = max(0, int(bp_cfg.get("delay_between_ms") or 0))
        role_bindings = dict(bp_cfg.get("role_bindings") or {})
        param_defs = {p["name"]: p for p in (snap.get("exposed_params") or [])}
        raw_param_vals = dict(bp_cfg.get("param_values") or {})
        eff_params = {
            pname: action_catalog.blueprint_parameter_text(raw_param_vals[pname] if pname in raw_param_vals else pdef.get("default"))
            for pname, pdef in param_defs.items()
        }
        for k, v in raw_param_vals.items():
            if k not in eff_params:
                eff_params[k] = action_catalog.blueprint_parameter_text(v)

        bp_ovr = set(node.get("overrides") or [])
        prev_rep_exits: list[str] = []
        last_rep_sid_map: dict[str, str] = {}

        for rep in range(1, reps + 1):
            rep_rng = random.Random(f"{scn.get('seed', 1)}::{nid}::{rep}")
            rep_params = {
                pname: str(_resolve_seeded_value(
                    pval,
                    rep_rng,
                    {},
                    rep,
                    strict=False,
                )) if any(tok in str(pval) for tok in ("{{rand_int}}", "{{rand_text}}", "{{seed}}")) else pval
                for pname, pval in eff_params.items()
            }
            sid_to_nid: dict[str, str] = {}
            for st in ordered_steps:
                if st.get("kind") == "blueprint" or st.get("blueprint_id"):
                    raise ValueError(f"Recursive blueprint reference inside '{snap.get('name', bp_id)}' is forbidden.")
                exp_id = f"{nid}__{st['id']}" if reps == 1 else f"{nid}__r{rep}__{st['id']}"
                sid_to_nid[st["id"]] = exp_id

            for idx_st, st in enumerate(ordered_steps):
                exp_id = sid_to_nid[st["id"]]
                st_inputs = copy.deepcopy(st.get("inputs") or {})
                st_sess = copy.deepcopy(st.get("session_inputs") or {})
                # Strip any unexpected embedded authorisation
                st_sess.pop("writes_authorized", None)

                # Apply exposed parameter bindings targeting this step
                bp_bound_planned: dict[str, str] = {}
                for pname, pdef in param_defs.items():
                    pval = rep_params.get(pname, "")
                    for b in (pdef.get("bindings") or []):
                        if b.get("step_id") == st["id"]:
                            tgt_bucket = b.get("target", "inputs")
                            fld = b.get("field", "")
                            if tgt_bucket == "inputs" and fld:
                                st_inputs[fld] = pval
                                bp_bound_planned[fld] = f"{{{{bp_in.{pname}}}}}"
                            elif tgt_bucket == "session_inputs" and fld and fld != "writes_authorized":
                                st_sess[fld] = pval

                def _subst(val: Any) -> Any:
                    if not isinstance(val, str):
                        return copy.deepcopy(val)
                    s = val
                    for m in list(bp_mod._BP_IN_PATTERN.finditer(s)):
                        pn = m.group(1)
                        if pn in rep_params:
                            rv = rep_params[pn]
                            if s == m.group(0) and not isinstance(rv, str):
                                return copy.deepcopy(rv)
                            s = s.replace(m.group(0), str(rv))
                    for tok in action_catalog.extract_template_vars(s):
                        sm = bp_mod._STEP_OUT_PATTERN.match(tok)
                        if sm and sm.group(1) in sid_to_nid:
                            subf = sm.group(2)
                            rep_tok = f"node.{sid_to_nid[sm.group(1)]}.output" + (f".{subf}" if subf else "")
                            s = s.replace(f"{{{{{tok}}}}}", f"{{{{{rep_tok}}}}}")
                    return s

                resolved_in = {k: _subst(v) for k, v in st_inputs.items()}
                resolved_sess = {k: _subst(v) for k, v in st_sess.items()}
                st_asr = copy.deepcopy(st.get("assertions") or {"check": "manual", "target": "", "expected": ""})
                st_asr["target"] = str(_subst(st_asr.get("target") or ""))
                st_asr["expected"] = str(_subst(st_asr.get("expected") or ""))

                st_ovr = list(st.get("overrides") or [])
                st_timing = copy.deepcopy(st.get("timing") or dict(node.get("timing") or {}))
                st_retry = copy.deepcopy(st.get("retry") or dict(node.get("retry") or {}))
                st_rep_raw = st.get("repeat") if isinstance(st.get("repeat"), dict) else {}
                st_repeat = {
                    "count": max(1, min(50, int(st_rep_raw.get("count") or 1))),
                    "delay_ms": max(0, int(st_rep_raw.get("delay_ms") or 0)),
                }
                st_gt = copy.deepcopy(st.get("ground_truth") or dict(node.get("ground_truth") or {}))
                st_pre = copy.deepcopy(st.get("preconditions") or dict(node.get("preconditions") or {}))
                st_fail = st.get("on_failure") or node.get("on_failure") or "stop"

                # Preserve explicit non-default step-level policies unless the parent blueprint node overrides them
                # (normalize_blueprint fills defaults: on_failure="stop", timeout_s=120, delay_before_ms=0, capture_screenshot=True, record_gtl=True)
                raw_st_fail = st.get("on_failure")
                if isinstance(raw_st_fail, str) and raw_st_fail.strip() and raw_st_fail.strip() != "stop":
                    if "on_failure" not in bp_ovr and "on_failure" not in st_ovr:
                        st_ovr.append("on_failure")
                raw_st_timing = st.get("timing")
                if isinstance(raw_st_timing, dict):
                    if raw_st_timing.get("timeout_s") is not None and int(raw_st_timing["timeout_s"]) != 120 and "timeout_s" not in bp_ovr and "timeout_s" not in st_ovr:
                        st_ovr.append("timeout_s")
                    if raw_st_timing.get("delay_before_ms") is not None and int(raw_st_timing["delay_before_ms"]) != 0 and "delay_before_ms" not in bp_ovr and "delay_before_ms" not in st_ovr:
                        st_ovr.append("delay_before_ms")
                raw_st_gt = st.get("ground_truth")
                if isinstance(raw_st_gt, dict):
                    if raw_st_gt.get("capture_screenshot") is False and "capture_screenshot" not in bp_ovr and "capture_screenshot" not in st_ovr:
                        st_ovr.append("capture_screenshot")
                    if raw_st_gt.get("record_gtl") is False and "record_gtl" not in bp_ovr and "record_gtl" not in st_ovr:
                        st_ovr.append("record_gtl")

                # Parent blueprint-node overrides always win when explicitly set in bp_ovr
                for ok in bp_ovr:
                    if ok not in st_ovr:
                        st_ovr.append(ok)
                    if ok == "timeout_s":
                        st_timing["timeout_s"] = node["timing"]["timeout_s"]
                    elif ok == "delay_before_ms":
                        st_timing["delay_before_ms"] = node["timing"]["delay_before_ms"]
                    elif ok == "max_attempts":
                        st_retry["max_attempts"] = node["retry"]["max_attempts"]
                    elif ok == "backoff_ms":
                        st_retry["backoff_ms"] = node["retry"]["backoff_ms"]
                    elif ok == "on_failure":
                        st_fail = node["on_failure"]
                    elif ok == "capture_screenshot":
                        st_gt["capture_screenshot"] = node["ground_truth"]["capture_screenshot"]
                    elif ok == "record_gtl":
                        st_gt["record_gtl"] = node["ground_truth"]["record_gtl"]
                    elif ok == "require_app_version":
                        st_pre["require_app_version"] = node["preconditions"].get("require_app_version", True)

                if rep > 1 and delay_between > 0 and st["id"] in bp_entries:
                    st_timing["delay_before_ms"] = int(st_timing.get("delay_before_ms") or 0) + delay_between
                    if "delay_before_ms" not in st_ovr:
                        st_ovr.append("delay_before_ms")

                role_id = st.get("role_id", "")
                tgt_role_id = st.get("target_role_id", "")
                expanded_nodes.append({
                    "id": exp_id,
                    "kind": st.get("kind", "action"),
                    "app_id": st.get("app_id", ""),
                    "action_id": st.get("action_id", ""),
                    "label": st.get("label", st.get("action_id", "Action")),
                    **({"device_role_id": bp_cfg["scenario_role_ids"][role_id]}
                       if role_id in bp_cfg.get("scenario_role_ids", {}) else {}),
                    **({"target_device_role_id": bp_cfg["scenario_role_ids"][tgt_role_id]}
                       if tgt_role_id in bp_cfg.get("scenario_role_ids", {}) else {}),
                    "device_id": role_bindings.get(role_id, ""),
                    "target_device_id": role_bindings.get(tgt_role_id, "") if tgt_role_id else "",
                    "x": float(node["x"]) + float(st.get("x") if st.get("x") is not None else idx_st * 210),
                    "y": float(node["y"]) + float(st.get("y") or 0) + (rep - 1) * 110,
                    "inputs": resolved_in,
                    "session_inputs": resolved_sess,
                    "overrides": st_ovr,
                    "timing": st_timing,
                    "preconditions": st_pre,
                    "assertions": st_asr,
                    "retry": st_retry,
                    "repeat": st_repeat,
                    "on_failure": st_fail,
                    "ground_truth": st_gt,
                    "advanced": {},
                    "control": {},
                    "blueprint_provenance": {
                        "source_blueprint_node_id": nid,
                        "blueprint_id": bp_id or snap.get("id", ""),
                        "blueprint_name": snap.get("name", node["label"]),
                        "blueprint_version": bp_cfg.get("version") or snap.get("version", "1.0"),
                        "blueprint_revision": bp_cfg.get("revision") or snap.get("revision", 1),
                        "blueprint_content_hash": bp_cfg.get("content_hash") or snap.get("content_hash", ""),
                        "instance_mode": bp_cfg.get("instance_mode", "linked"),
                        "internal_step_id": st["id"],
                        "role_id": role_id,
                        "repetition": rep,
                        "total_repetitions": reps,
                        **(
                            {
                                "planned_inputs": {
                                    **{
                                        k: ("[REDACTED]" if _SENSITIVE_BINDING_KEYS.search(str(k)) else str(v))
                                        for k, v in bp_bound_planned.items()
                                    },
                                    **{
                                        k: ("[REDACTED]" if _SENSITIVE_BINDING_KEYS.search(str(k)) else str(v))
                                        for k, v in (st.get("inputs") or {}).items()
                                        if isinstance(v, str) and "{{" in v
                                    },
                                }
                            }
                            if bp_bound_planned
                            or (
                                isinstance(st.get("inputs"), dict)
                                and any(isinstance(v, str) and "{{" in v for v in (st.get("inputs") or {}).values())
                            )
                            else {}
                        ),
                        **({"source_blueprint": copy.deepcopy(st["source_provenance"])} if isinstance(st.get("source_provenance"), dict) and st["source_provenance"] else {}),
                    },
                })

            for be in bp_edges:
                new_edges.append({
                    "id": f"e-{nid}-r{rep}-{be['id']}",
                    "from": sid_to_nid[be["from"]],
                    "to": sid_to_nid[be["to"]],
                    "condition": be.get("condition", "always"),
                })

            cur_entries = [sid_to_nid[s] for s in bp_entries]
            cur_exits = [sid_to_nid[s] for s in bp_exits]
            if rep == 1:
                entry_map[nid] = cur_entries
            else:
                for px in prev_rep_exits:
                    for ce in cur_entries:
                        new_edges.append({"id": f"e-{nid}-rep{rep}-{px}-{ce}", "from": px, "to": ce, "condition": "always"})
            prev_rep_exits = cur_exits
            last_rep_sid_map = sid_to_nid

        exit_map[nid] = prev_rep_exits
        out_lookup: dict[str, tuple[str, str]] = {}
        for idx_o, eo in enumerate(snap.get("exposed_outputs") or []):
            target_sid = last_rep_sid_map.get(eo.get("step_id", ""), "")
            if target_sid:
                out_lookup[eo["name"]] = (target_sid, eo.get("field", ""))
                if idx_o == 0:
                    out_lookup[""] = (target_sid, eo.get("field", ""))
        if "" not in out_lookup and prev_rep_exits and snap.get("exposed_outputs") is None:
            out_lookup[""] = (prev_rep_exits[-1], "")
        bp_output_map[nid] = out_lookup

    # Rewire external edges targeting or departing blueprint nodes
    for e in scn["edges"]:
        srcs = exit_map.get(e["from"], [e["from"]])
        dsts = entry_map.get(e["to"], [e["to"]])
        for s in srcs:
            for d in dsts:
                if s != d:
                    new_edges.append({
                        "id": f"{e['id']}-{s}-{d}" if (e["from"] in exit_map or e["to"] in entry_map) else e["id"],
                        "from": s,
                        "to": d,
                        "condition": e["condition"],
                    })

    # Rewrite downstream {{node.<bp_nid>.output...}} tokens to concrete exit step outputs
    def _rewrite_bp_refs(val: Any) -> Any:
        if not isinstance(val, str) or not action_catalog.contains_template_var(val):
            return val
        out_s = val
        for tok in action_catalog.extract_template_vars(val):
            parsed = action_catalog.parse_node_output_var(tok)
            if not parsed:
                continue
            src_id = parsed["source_node_id"]
            subf = parsed["field"]
            if src_id not in bp_output_map:
                continue
            om = bp_output_map[src_id]
            if subf:
                if subf in om:
                    target_sid, mapped_field = om[subf]
                    final_field = mapped_field
                else:
                    head, _, rest = subf.partition(".")
                    if rest and head in om:
                        target_sid, mapped_field = om[head]
                        final_field = f"{mapped_field}.{rest}" if mapped_field else rest
                    else:
                        bp_name = bp_name_map.get(src_id, src_id)
                        raise ValueError(f"Blueprint '{bp_name}' does not expose output '{subf}'.")
            else:
                target_sid, mapped_field = om.get("", ("", ""))
                final_field = mapped_field
            if not target_sid:
                continue
            repl = f"node.{target_sid}.output" + (f".{final_field}" if final_field else "")
            out_s = out_s.replace(f"{{{{{tok}}}}}", f"{{{{{repl}}}}}")
        return out_s

    for n in expanded_nodes:
        n["inputs"] = {k: _rewrite_bp_refs(v) for k, v in (n.get("inputs") or {}).items()}
        n["session_inputs"] = {k: _rewrite_bp_refs(v) for k, v in (n.get("session_inputs") or {}).items()}
        asr = n.get("assertions")
        if isinstance(asr, dict):
            asr["target"] = _rewrite_bp_refs(asr.get("target") or "")
            asr["expected"] = _rewrite_bp_refs(asr.get("expected") or "")

    out_scn = dict(scn)
    out_scn["nodes"] = expanded_nodes
    out_scn["edges"] = new_edges
    return normalize_scenario(out_scn)


def unlink_blueprint_node(raw_or_scn: dict, node_id: str) -> dict:
    """Convert a blueprint node into independent editable action nodes inside the scenario."""
    scn = normalize_scenario(raw_or_scn)
    target = next((n for n in scn["nodes"] if n["id"] == node_id and n["kind"] == "blueprint"), None)
    if not target:
        raise LookupError("Blueprint node not found.")
    # Expand ONLY the targeted blueprint node cleanly
    sub = expand_scenario_blueprints({**scn, "nodes": [target], "edges": []})
    new_nodes = [n for n in scn["nodes"] if n["id"] != node_id] + sub["nodes"]
    # Rewire edges connected to node_id
    entry_ids = [n["id"] for n in sub["nodes"] if not any(e["to"] == n["id"] for e in sub["edges"])] or [sub["nodes"][0]["id"]]
    exit_ids = [n["id"] for n in sub["nodes"] if not any(e["from"] == n["id"] for e in sub["edges"])] or [sub["nodes"][-1]["id"]]
    new_edges = []
    for e in scn["edges"]:
        if e["from"] != node_id and e["to"] != node_id:
            new_edges.append(e)
        else:
            srcs = exit_ids if e["from"] == node_id else [e["from"]]
            dsts = entry_ids if e["to"] == node_id else [e["to"]]
            for s in srcs:
                for d in dsts:
                    new_edges.append({"id": f"e-{uuid.uuid4().hex[:6]}", "from": s, "to": d, "condition": e["condition"]})
    new_edges.extend(sub["edges"])
    return normalize_scenario({**scn, "nodes": new_nodes, "edges": new_edges})


def upgrade_blueprint_node(raw_or_scn: dict, node_id: str) -> dict:
    """Explicitly upgrade a linked blueprint node to the latest library version while preserving compatible inputs/roles."""
    import blueprints as bp_mod

    scn = normalize_scenario(raw_or_scn)
    node = next((n for n in scn["nodes"] if n["id"] == node_id and n["kind"] == "blueprint"), None)
    if not node:
        raise LookupError("Blueprint node not found.")
    bp_cfg = node["blueprint"]
    latest = bp_mod.get_blueprint(bp_cfg["blueprint_id"])
    snap = {k: v for k, v in latest.items() if k != "revisions"}
    valid_roles = {r["id"] for r in snap.get("roles", [])}
    valid_params = {p["name"]: p for p in snap.get("exposed_params", [])}
    new_roles = {k: v for k, v in (bp_cfg.get("role_bindings") or {}).items() if k in valid_roles}
    new_params = {str(k): copy.deepcopy(v) for k, v in (bp_cfg.get("param_values") or {}).items() if v is not None}
    for pname, pdef in valid_params.items():
        if pname not in new_params and pdef.get("default"):
            new_params[pname] = str(pdef["default"])

    node["label"] = snap["name"]
    node["blueprint"] = {
        **bp_cfg,
        "name": snap["name"],
        "version": snap["version"],
        "revision": snap["revision"],
        "content_hash": snap["content_hash"],
        "instance_mode": "linked",
        **({"scenario_role_ids": {k:v for k,v in bp_cfg["scenario_role_ids"].items() if k in valid_roles}}
           if bp_cfg.get("scenario_role_ids") else {}),
        "role_bindings": new_roles,
        "param_values": new_params,
        "pinned_snapshot": snap,
    }
    return normalize_scenario(scn)
