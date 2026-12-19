"""Handoff checks for Canvas v1 role-based plans. No device discovery or execution."""

import copy
import math


def validate_envelope(payload, bindings, devices):
    """Accept the published .portable.json contract, not an unlabelled local graph."""
    if isinstance(payload, dict) and payload.get("schema_version") in (
        "puma-canvas-execution-manifest-v1", "puma-canvas-execution-record-v1"
    ):
        raise ValueError("This is a run record, not a plan. Review the original report separately; this file cannot add editable steps or establish an outcome.")
    if (not isinstance(payload, dict) or payload.get("portable") is not True
            or payload.get("schema_version") != "1.0"
            or not isinstance(payload.get("scenario"), dict)
            or payload["scenario"].get("schema_version") != "puma-scenario-v1"):
        raise ValueError("Choose a Canvas .portable.json file (version 1.0). A local scenario is not a portable plan.")
    roles = payload.get("roles")
    if not isinstance(roles, list) or not isinstance(bindings, dict):
        raise ValueError("Supply a list of roles and a mapping of local devices.")
    labels = {}
    for r in roles:
        if not isinstance(r, dict) or not isinstance(r.get("role_id"), str):
            raise ValueError("Each role needs a unique text identifier.")
        rid = r["role_id"]
        if not rid.strip() or rid != rid.strip() or rid in labels:
            raise ValueError("Each role needs a unique text identifier.")
        labels[rid] = str(r.get("label") or rid)
        if rid in bindings:
            dev = devices.get(bindings[rid])
            if not dev:
                raise ValueError(f"Choose a current local device for {rid}.")
            expected = str(r.get("platform") or "").lower()
            if expected and str(dev.get("platform") or "android").lower() != expected:
                raise ValueError(f"Choose a {expected} device for {rid}.")
    if set(bindings) - set(labels):
        raise ValueError("A mapping names an unknown role. Inspect this file again.")
    if len(set(bindings.values())) != len(bindings):
        raise ValueError("Different source devices need different local roles.")
    graph = payload["scenario"]
    if "phone_roles" in graph:
        raise ValueError("Export this plan again: local role assignments do not belong in a portable file.")
    nodes = graph.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("The portable plan has no steps.")
    ids = set()
    for n in nodes:
        nid = n.get("id") if isinstance(n, dict) else None
        if not isinstance(nid, str) or not nid or nid in ids:
            raise ValueError("Each step needs a unique identifier.")
        ids.add(nid)
        if n.get("kind", "action") not in {"action", "blueprint", "group", "loop", "condition", "parallel"}:
            raise ValueError(f"{nid}: unknown step type.")
        for k in ("inputs", "session_inputs", "blueprint", "timing", "retry", "ground_truth",
                  "preconditions", "assertions", "advanced", "control"):
            if k in n and not isinstance(n[k], dict):
                raise ValueError(f"{nid}: {k} must be an object.")
        for k in ("x", "y"):
            if k in n and (type(n[k]) not in (int, float) or not math.isfinite(n[k])):
                raise ValueError(f"{nid}: invalid position.")
        # Never match by raw ID, even if another workspace has the same device key.
        if n.get("device_role_id") or n.get("target_device_role_id") or (n.get("blueprint") or {}).get("scenario_role_ids"):
            raise ValueError(f"{nid}: use only the exported portable role references.")
        if n.get("device_id") or n.get("target_device_id"):
            raise ValueError(f"{nid}: remove local device IDs by exporting the portable plan again.")
        bp = n.get("blueprint") or {}
        bp_roles = bp.get("role_bindings", {})
        if not isinstance(bp_roles, dict) or not isinstance(bp.get("param_values", {}), dict):
            raise ValueError(f"{nid}: invalid blueprint parameters or role bindings.")
        for ref in (n.get("role_id"), n.get("target_role_id"), *bp_roles.values()):
            if ref and (not isinstance(ref, str) or ref not in labels):
                raise ValueError(f"{nid}: unknown device role. Export all referenced roles.")
    if not isinstance(graph.get("defaults", {}), dict):
        raise ValueError("Expected scenario defaults.")
    edges = graph.get("edges", [])
    if not isinstance(edges, list):
        raise ValueError("Expected a list of links.")
    seen = set()
    for edge in edges:
        if not isinstance(edge, dict):
            raise ValueError("Expected an object for each link.")
        src, dst = edge.get("from"), edge.get("to")
        cond = edge.get("condition", "always")
        if (not isinstance(src, str) or not isinstance(dst, str) or src not in ids or dst not in ids
                or src == dst or (src, dst) in seen):
            raise ValueError("The plan contains a broken or duplicate link.")
        if not isinstance(cond, str) or (cond not in ("always", "on_success", "on_failure")
                                          and not cond.startswith("if_contains:")):
            raise ValueError("The plan contains an unsupported link condition.")
        seen.add((src, dst))
    return labels


def strip_authority(graph):
    """Remove write permissions from the copy. Timing and ordinary parameters survive."""
    changed = []
    defaults = graph.setdefault("defaults", {})
    if defaults.get("writes_authorized"):
        changed.append("defaults.writes_authorized")
    defaults["writes_authorized"] = False
    for n in graph["nodes"]:
        tag = str(n["id"])
        for field in ("session_inputs", "inputs"):
            target = n.get(field, {})
            if "writes_authorized" in target:
                target.pop("writes_authorized")
                changed.append(f"{tag}.{field}.writes_authorized")
        bp = n.get("blueprint") or {}
        snapshot = bp.get("pinned_snapshot") or {}
        if not isinstance(snapshot, dict):
            raise ValueError(f"{tag}: malformed blueprint snapshot.")
        # A portable handoff must not silently rewrite a pinned definition.
        # Require a clean blueprint instead of leaving a stale content hash.
        if any("writes_authorized" in (step.get("session_inputs") or {})
               for step in snapshot.get("steps", []) if isinstance(step, dict)):
            raise ValueError(f"{tag}: remove write permission from the original blueprint before export.")
        if any(b.get("field") == "writes_authorized" for p in snapshot.get("exposed_params", [])
               for b in p.get("bindings", [])):
            raise ValueError(f"{tag}: a blueprint parameter cannot supply write permission.")
        if "writes_authorized" in bp.get("param_values", {}):
            bp["param_values"].pop("writes_authorized")
            changed.append(f"{tag}.blueprint.param_values.writes_authorized")
    return changed


def prepare_import(payload, bindings, devices):
    try:
        labels = validate_envelope(payload, bindings, devices)
        raw = copy.deepcopy(payload["scenario"])
        raw.pop("id", None)
        raw.pop("revision", None)
        changes = strip_authority(raw)
    except (TypeError, AttributeError, KeyError, OverflowError, IndexError) as exc:
        raise ValueError("This portable file has invalid step or blueprint settings.") from exc
    return raw, labels, changes
