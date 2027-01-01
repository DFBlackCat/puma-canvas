"""Graph payload normalisation; scenario_engine retains its public import."""

import copy
import uuid


def normalize_scenario(raw: dict) -> dict:
    """Normalize and validate structural fields of a serialisable scenario graph."""
    if not isinstance(raw, dict):
        raise ValueError("Scenario payload must be a JSON object.")
    name = str(raw.get("name") or "Untitled scenario").strip()[:120]
    if not name:
        name = "Untitled scenario"
    scn_id = str(raw.get("id") or f"scn-{uuid.uuid4().hex[:12]}")
    seed = int(raw.get("seed") if raw.get("seed") is not None else 1)

    raw_def = raw.get("defaults") if isinstance(raw.get("defaults"), dict) else {}
    def_fail = str(raw_def.get("on_failure") or "stop")
    raw_int = raw_def.get("interruption_policy") if isinstance(raw_def.get("interruption_policy"), dict) else {}
    def _norm_int(cat: str, val: object, default: str) -> str:
        req = str(val or default).strip().lower()
        if cat == "permissions":
            return req if req in {"stop", "deny", "manual"} else "stop"
        if cat == "session":
            return req if req in {"stop", "manual"} else "stop"
        if cat == "notifications":
            return req if req in {"dismiss", "deny", "stop"} else default
        return req if req in {"dismiss", "stop"} else default

    interruption_policy = {
        "default_app": _norm_int("default_app", raw_int.get("default_app"), "dismiss"),
        "notifications": _norm_int("notifications", raw_int.get("notifications"), "dismiss"),
        "permissions": _norm_int("permissions", raw_int.get("permissions"), "stop"),
        "whats_new": _norm_int("whats_new", raw_int.get("whats_new"), "dismiss"),
        "onboarding": _norm_int("onboarding", raw_int.get("onboarding"), "dismiss"),
        "updates": _norm_int("updates", raw_int.get("updates"), "dismiss"),
        "session": _norm_int("session", raw_int.get("session"), "stop"),
    }
    defaults = {
        "timeout_s": max(5, min(1800, int(raw_def.get("timeout_s") or 120))),
        "delay_before_ms": max(0, int(raw_def.get("delay_before_ms") or 0)),
        "max_attempts": max(1, min(5, int(raw_def.get("max_attempts") or 1))),
        "backoff_ms": max(0, int(raw_def.get("backoff_ms") or 500)),
        "on_failure": def_fail if def_fail in {"stop", "continue", "skip_dependents"} else "stop",
        "capture_screenshot": bool(raw_def.get("capture_screenshot", True)),
        "record_gtl": bool(raw_def.get("record_gtl", True)),
        "require_app_version": bool(raw_def.get("require_app_version", True)),
        "writes_authorized": bool(raw_def.get("writes_authorized", False)),
        "interruption_policy": interruption_policy,
    }
    if "execution_policy" in raw_def and raw_def["execution_policy"] is not None:
        raw_ep = raw_def["execution_policy"]
        if not isinstance(raw_ep, str):
            raise ValueError(
                f"Invalid defaults.execution_policy type {type(raw_ep).__name__}. Expected a string."
            )
        ep_norm = raw_ep.strip().lower()
        if not ep_norm:
            raise ValueError(
                "Invalid defaults.execution_policy: cannot be empty or whitespace-only."
            )
        from .intervention import VALID_EXECUTION_POLICIES
        if ep_norm not in VALID_EXECUTION_POLICIES:
            raise ValueError(
                f"Invalid defaults.execution_policy {raw_ep!r}. "
                f"Choose one of: {', '.join(VALID_EXECUTION_POLICIES)}."
            )
        defaults["execution_policy"] = ep_norm

    nodes = []
    seen_ids = set()
    for idx, n in enumerate(raw.get("nodes") or [], 1):
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or f"n-{idx}")
        if nid in seen_ids:
            nid = f"{nid}-{idx}"
        seen_ids.add(nid)
        kind = str(n.get("kind") or "action")
        if kind not in {"action", "blueprint", "group", "loop", "condition", "parallel"}:
            kind = "action"
        raw_ovr = list(n.get("overrides")) if isinstance(n.get("overrides"), list) else None
        t_raw = n.get("timing") or {}
        r_raw = n.get("retry") or {}
        gt_raw = n.get("ground_truth") or {}
        pre_raw = n.get("preconditions") or {}
        delay_val = max(0, int(t_raw.get("delay_before_ms") if t_raw.get("delay_before_ms") is not None else defaults["delay_before_ms"]))
        to_val = max(5, min(1800, int(t_raw.get("timeout_s") or defaults["timeout_s"])))
        att_val = max(1, min(5, int(r_raw.get("max_attempts") or defaults["max_attempts"])))
        back_val = max(0, int(r_raw.get("backoff_ms") if r_raw.get("backoff_ms") is not None else defaults["backoff_ms"]))
        fail_val = str(n.get("on_failure") or defaults["on_failure"])
        if fail_val not in {"stop", "continue", "skip_dependents"}:
            fail_val = defaults["on_failure"]
        shot_val = bool(gt_raw.get("capture_screenshot", defaults["capture_screenshot"]))
        gtl_val = bool(gt_raw.get("record_gtl", defaults["record_gtl"]))
        req_ver_val = bool(pre_raw.get("require_app_version", defaults["require_app_version"]))
        rep_raw = n.get("repeat") if isinstance(n.get("repeat"), dict) else {}
        repeat_val = {
            "count": max(1, min(50, int(rep_raw.get("count") or 1))),
            "delay_ms": max(0, int(rep_raw.get("delay_ms") or 0)),
        }
        if raw_ovr is None:
            raw_ovr = []
            if "timeout_s" in t_raw and to_val != defaults["timeout_s"]:
                raw_ovr.append("timeout_s")
            if "delay_before_ms" in t_raw and delay_val != defaults["delay_before_ms"]:
                raw_ovr.append("delay_before_ms")
            if "max_attempts" in r_raw and att_val != defaults["max_attempts"]:
                raw_ovr.append("max_attempts")
            if "backoff_ms" in r_raw and back_val != defaults["backoff_ms"]:
                raw_ovr.append("backoff_ms")
            if "on_failure" in n and fail_val != defaults["on_failure"]:
                raw_ovr.append("on_failure")
            if "capture_screenshot" in gt_raw and shot_val != defaults["capture_screenshot"]:
                raw_ovr.append("capture_screenshot")
            if "record_gtl" in gt_raw and gtl_val != defaults["record_gtl"]:
                raw_ovr.append("record_gtl")
            if "require_app_version" in pre_raw and req_ver_val != defaults["require_app_version"]:
                raw_ovr.append("require_app_version")
        if (repeat_val["count"] > 1 or repeat_val["delay_ms"] > 0) and "repeat" not in raw_ovr:
            raw_ovr.append("repeat")
        bp_cfg = None
        if kind == "blueprint":
            raw_bp = n.get("blueprint") if isinstance(n.get("blueprint"), dict) else {}
            snap = raw_bp.get("pinned_snapshot") if isinstance(raw_bp.get("pinned_snapshot"), dict) else None
            bp_id = str(raw_bp.get("blueprint_id") or (snap or {}).get("id") or "")
            try:
                raw_rev = int(raw_bp.get("revision") or 0)
            except (TypeError, ValueError):
                raw_rev = 0
            if snap is None and bp_id:
                try:
                    import blueprints
                    fetched = blueprints.get_blueprint(bp_id, revision=raw_rev)
                    snap = {k: v for k, v in fetched.items() if k != "revisions"}
                except Exception:
                    snap = None
            inst_mode = str(raw_bp.get("instance_mode") or "linked")
            if inst_mode not in {"linked", "independent"}:
                inst_mode = "linked"
            reps_raw = raw_bp.get("repetitions")
            if reps_raw in (None, 1) and raw_bp.get("requested_repetitions") and (snap or {}).get("supports_repetitions") is False:
                reps_raw = raw_bp.get("requested_repetitions")
            try:
                reps_val = int(reps_raw or (snap or {}).get("default_repetitions") or 1)
            except (TypeError, ValueError):
                reps_val = 1
            reps_requested = max(1, min(50, reps_val))
            reps_clamped = 1 if (snap or {}).get("supports_repetitions") is False else reps_requested
            try:
                snap_rev = int((snap or {}).get("revision") or 1)
            except (TypeError, ValueError):
                snap_rev = 1
            bp_cfg = {
                "blueprint_id": bp_id,
                "name": str(raw_bp.get("name") or (snap or {}).get("name") or n.get("label") or "Blueprint"),
                "version": str(raw_bp.get("version") or (snap or {}).get("version") or "1.0"),
                "revision": raw_rev or snap_rev,
                "content_hash": str(raw_bp.get("content_hash") or (snap or {}).get("content_hash") or ""),
                "instance_mode": inst_mode,
                "expanded": bool(raw_bp.get("expanded", False)),
                "role_bindings": {str(k): str(v) for k, v in (raw_bp.get("role_bindings") or {}).items() if k},
                "param_values": {str(k): copy.deepcopy(v) for k, v in (raw_bp.get("param_values") or {}).items() if v is not None},
                "repetitions": reps_clamped,
                "delay_between_ms": max(0, int(raw_bp.get("delay_between_ms") if raw_bp.get("delay_between_ms") is not None else ((snap or {}).get("default_delay_between_ms") or 0))),
                "pinned_snapshot": snap,
            }
            if raw_bp.get("scenario_role_ids"):
                if not isinstance(raw_bp["scenario_role_ids"], dict):
                    raise ValueError("Blueprint phone roles must be mapped by slot.")
                bp_cfg["scenario_role_ids"] = dict(raw_bp["scenario_role_ids"])
            if reps_clamped != reps_requested:
                bp_cfg["requested_repetitions"] = reps_requested
        raw_inputs = dict(n.get("inputs") or {})
        if (n.get("app_id"),n.get("action_id")) == ("ios_settings","set_auto_lock") and (
                "seconds" in raw_inputs and raw_inputs["seconds"] is None):
            raw_inputs["seconds"] = "null"  # Explicit Never; omission remains unspecified.
        node_entry = {
            "id": nid,
            "kind": kind,
            "app_id": str(n.get("app_id") or ""),
            "action_id": str(n.get("action_id") or ""),
            "label": str(n.get("label") or (bp_cfg["name"] if bp_cfg else "") or n.get("action_id") or kind)[:90],
            "device_id": str(n.get("device_id") or ""),
            "target_device_id": str(n.get("target_device_id") or ""),
            "x": float(n.get("x") or (120 + idx * 40)),
            "y": float(n.get("y") or (120 + idx * 20)),
            "inputs": raw_inputs,
            "session_inputs": dict(n.get("session_inputs") or {}),
            "overrides": [str(k) for k in raw_ovr],
            "timing": {"delay_before_ms": delay_val, "timeout_s": to_val},
            "preconditions": dict(pre_raw or {"require_app_version": defaults["require_app_version"], "require_logged_in": False}),
            "assertions": {
                "check": str((n.get("assertions") or {}).get("check") or "manual"),
                "target": str((n.get("assertions") or {}).get("target") or ""),
                "expected": str((n.get("assertions") or {}).get("expected") or ""),
            },
            "retry": {"max_attempts": att_val, "backoff_ms": back_val},
            "repeat": repeat_val,
            "on_failure": fail_val,
            "ground_truth": {"capture_screenshot": shot_val, "record_gtl": gtl_val, "tag": str(gt_raw.get("tag") or "")[:60]},
            "advanced": dict(n.get("advanced") or {}),
            "control": dict(n.get("control") or {}),
        }
        if bp_cfg is not None:
            node_entry["blueprint"] = bp_cfg
        if isinstance(n.get("blueprint_provenance"), dict):
            node_entry["blueprint_provenance"] = dict(n["blueprint_provenance"])
        if isinstance(n.get("device_file_bindings"), list) and n["device_file_bindings"]:
            node_entry["device_file_bindings"] = [
                copy.deepcopy(item) for item in n["device_file_bindings"] if isinstance(item, dict)
            ]
        if isinstance(n.get("produced_file_output"), (dict, list)) and n["produced_file_output"]:
            node_entry["produced_file_output"] = copy.deepcopy(n["produced_file_output"])
        if str(n.get("device_role_id") or "").strip():
            node_entry["device_role_id"] = str(n.get("device_role_id")).strip()
        if str(n.get("target_device_role_id") or "").strip():
            node_entry["target_device_role_id"] = str(n.get("target_device_role_id")).strip()
        if isinstance(n.get("operator_notes"), list) and n["operator_notes"]:
            clean_notes = []
            for note in n["operator_notes"][-200:]:
                if not isinstance(note, dict):
                    continue
                clean_notes.append({
                    "id": str(note.get("id") or "")[:64],
                    "recorded_utc": str(note.get("recorded_utc") or "")[:64],
                    "prompt_kind": str(note.get("prompt_kind") or "Other")[:80],
                    "prompt_text": str(note.get("prompt_text") or "")[:500],
                    "action_taken": str(note.get("action_taken") or "")[:300],
                    "operator_reported": True,
                    "independently_observed": False,
                })
            if clean_notes:
                node_entry["operator_notes"] = clean_notes
        nodes.append(node_entry)

    edges = []
    seen_edges = set()
    for idx, e in enumerate(raw.get("edges") or [], 1):
        if not isinstance(e, dict):
            continue
        src = str(e.get("from") or "")
        dst = str(e.get("to") or "")
        if not src or not dst or src == dst:
            continue
        if src not in seen_ids or dst not in seen_ids:
            continue
        key = (src, dst)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        cond = str(e.get("condition") or "always")
        if cond not in {"always", "on_success", "on_failure"} and not cond.startswith("if_contains:"):
            cond = "always"
        edges.append({
            "id": str(e.get("id") or f"e-{idx}"),
            "from": src,
            "to": dst,
            "condition": cond,
        })

    groups = []
    for idx, g in enumerate(raw.get("groups") or [], 1):
        if not isinstance(g, dict):
            continue
        nids = [str(nid) for nid in (g.get("node_ids") or []) if str(nid) in seen_ids]
        if nids:
            groups.append({
                "id": str(g.get("id") or f"grp-{idx}"),
                "name": str(g.get("name") or g.get("label") or g.get("title") or f"Group {idx}")[:60],
                "node_ids": nids,
                "collapsed": bool(g.get("collapsed", False)),
            })

    meta = dict(raw.get("metadata") or {})
    meta.setdefault("generation", 0)
    meta.setdefault("parent_ids", [])

    raw_syn_prov = raw.get("synthetic_provenance") if "synthetic_provenance" in raw else meta.get("synthetic_provenance")
    syn_prov = None
    if raw_syn_prov is not None:
        from .provenance import normalize_synthetic_provenance
        syn_prov = normalize_synthetic_provenance(raw_syn_prov)
        meta["synthetic_provenance"] = copy.deepcopy(syn_prov)

    try:
        scn_rev = max(1, int(raw.get("revision") or 1))
    except (TypeError, ValueError):
        scn_rev = 1
    out_scn = {
        "schema_version": "puma-scenario-v1",
        "id": scn_id,
        "name": name,
        "revision": scn_rev,
        "seed": seed,
        "defaults": defaults,
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "metadata": meta,
    }
    if syn_prov is not None:
        out_scn["synthetic_provenance"] = copy.deepcopy(syn_prov)
    if "halt_all_phones" in raw and raw["halt_all_phones"] is not None:
        raw_hap = raw["halt_all_phones"]
        if not isinstance(raw_hap, bool):
            raise ValueError(
                f"Invalid halt_all_phones value {raw_hap!r}. Expected a boolean (true or false)."
            )
        if raw_hap is True:
            out_scn["halt_all_phones"] = True
    if isinstance(raw.get("defaults_overrides"), list):
        out_scn["defaults_overrides"] = [str(k) for k in raw["defaults_overrides"] if k]
    if "phone_roles" in raw:
        from .phone_roles import normalise_slots, apply_to_nodes
        out_scn["phone_roles"] = normalise_slots(raw["phone_roles"])
        apply_to_nodes(out_scn["phone_roles"], nodes)
    elif any((n.get("blueprint") or {}).get("scenario_role_ids") for n in nodes):
        raise ValueError("The Blueprint refers to missing plan phone roles.")
    raw_tc = raw.get("track_controls")
    if isinstance(raw_tc, dict):
        clean_tc = {}
        for k, v in raw_tc.items():
            key = str(k or "").strip()
            if not key or not isinstance(v, dict):
                continue
            locked = bool(v.get("locked", False))
            muted = bool(v.get("muted", False))
            if locked or muted:
                clean_tc[key] = {"locked": locked, "muted": muted}
        if clean_tc:
            out_scn["track_controls"] = clean_tc
    return out_scn
