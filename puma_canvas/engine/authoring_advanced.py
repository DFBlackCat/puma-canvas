"""Advanced Scenario Authoring Engine for PUMA Canvas.

Provides deterministic, offline authoring intelligence without duplicating existing
Canvas graph normalization:
  - Typed variable validation (string, integer, number, boolean, url, json, device_ref, file_ref, secret_ref)
  - Control-flow validation (bounded loops <= 50, conditional predicates, checkpoints, multi-device barriers)
  - Structural scenario revision comparison (`diff_scenario_revisions`)
  - Offline execution rehearsal / dry-run simulator (`rehearse_scenario`)
  - Dependency graph & wave visualization metadata
"""

from __future__ import annotations

import copy
import json
import re
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlsplit

import farm_domain

SUPPORTED_VARIABLE_TYPES = frozenset({
    "string", "integer", "number", "boolean", "url", "json", "device_ref", "file_ref", "secret_ref",
})
ALLOWED_EDGE_CONDITIONS = frozenset({"always", "on_success", "on_failure"})
_IF_CONTAINS_RE = re.compile(r"^if_contains:(.{1,200})$")
MAX_BOUNDED_LOOP_ITERATIONS = 50


def validate_typed_variables(
    variable_specs: list[dict[str, Any]],
    values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate typed scenario variables and reject plaintext secrets in non-secret_ref fields."""
    supplied = dict(values or {})
    farm_domain.reject_secrets(supplied)
    resolved: dict[str, Any] = {}
    errors: list[str] = []

    for spec in variable_specs or []:
        name = str((spec or {}).get("name") or "").strip()
        vtype = str((spec or {}).get("type") or "string").strip().lower()
        if not name:
            errors.append("Variable declaration missing 'name'.")
            continue
        if vtype not in SUPPORTED_VARIABLE_TYPES:
            errors.append(f"Variable '{name}' has unsupported type '{vtype}'.")
            continue
        raw_val = supplied.get(name, spec.get("default"))
        if raw_val in (None, ""):
            if spec.get("required"):
                errors.append(f"Missing required variable '{name}' ({vtype}).")
            continue

        if vtype == "integer":
            if isinstance(raw_val, bool) or not isinstance(raw_val, int):
                errors.append(f"Variable '{name}' must be an integer.")
                continue
            if spec.get("minimum") is not None and raw_val < spec["minimum"]:
                errors.append(f"Variable '{name}' must be >= {spec['minimum']}.")
                continue
            if spec.get("maximum") is not None and raw_val > spec["maximum"]:
                errors.append(f"Variable '{name}' must be <= {spec['maximum']}.")
                continue
        elif vtype == "number":
            if isinstance(raw_val, bool) or not isinstance(raw_val, (int, float)):
                errors.append(f"Variable '{name}' must be a number.")
                continue
        elif vtype == "boolean":
            if not isinstance(raw_val, bool):
                errors.append(f"Variable '{name}' must be a boolean.")
                continue
        elif vtype == "url":
            parts = urlsplit(str(raw_val).strip())
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                errors.append(f"Variable '{name}' must be an HTTP(S) URL.")
                continue
        elif vtype == "json":
            if isinstance(raw_val, str):
                try:
                    raw_val = json.loads(raw_val)
                except json.JSONDecodeError:
                    errors.append(f"Variable '{name}' contains invalid JSON.")
                    continue
        elif vtype == "secret_ref":
            if not str(raw_val).startswith(("env:", "keychain:", "vault:")):
                errors.append(f"Variable '{name}' of type secret_ref must use an indirect reference (env:/keychain:/vault:), never a plaintext secret.")
                continue

        resolved[name] = raw_val

    return {"ok": len(errors) == 0, "resolved": resolved, "errors": errors}


def validate_control_flow(scenario: dict[str, Any]) -> dict[str, Any]:
    """Validate DAG acyclicity, bounded loops, conditional edges, assertions, and multi-device barriers."""
    nodes = list(scenario.get("nodes") or [])
    edges = list(scenario.get("edges") or [])
    node_map = {str(n.get("id")): n for n in nodes if isinstance(n, dict) and n.get("id")}
    errors: list[str] = []
    warnings: list[str] = []

    # Validate node control-flow fields
    barriers: list[str] = []
    checkpoints: list[str] = []
    for nid, n in node_map.items():
        kind = str(n.get("kind") or "action")
        if kind == "barrier":
            barriers.append(nid)
        if kind == "manual_checkpoint":
            checkpoints.append(nid)
        rep = n.get("repeat") if isinstance(n.get("repeat"), dict) else {}
        if rep:
            cnt = rep.get("count", 1)
            if isinstance(cnt, bool) or not isinstance(cnt, int) or cnt < 1 or cnt > MAX_BOUNDED_LOOP_ITERATIONS:
                errors.append(f"Node '{nid}' loop count must be an integer between 1 and {MAX_BOUNDED_LOOP_ITERATIONS}.")
        if kind == "loop":
            max_iter = n.get("max_iterations")
            if max_iter is None or isinstance(max_iter, bool) or not isinstance(max_iter, int) or not (1 <= max_iter <= MAX_BOUNDED_LOOP_ITERATIONS):
                errors.append(f"Loop node '{nid}' must declare bounded 'max_iterations' between 1 and {MAX_BOUNDED_LOOP_ITERATIONS}.")

    # Validate edges & build adjacency for topological cycle detection
    indeg: dict[str, int] = {nid: 0 for nid in node_map}
    adj: dict[str, list[str]] = defaultdict(list)
    for idx, e in enumerate(edges, 1):
        src = str((e or {}).get("from") or "")
        dst = str((e or {}).get("to") or "")
        cond = str((e or {}).get("condition") or "always")
        if src not in node_map or dst not in node_map:
            errors.append(f"Edge #{idx} references unknown node ({src!r} -> {dst!r}).")
            continue
        if src == dst:
            errors.append(f"Edge #{idx} creates a self-loop on node '{src}'.")
            continue
        if cond not in ALLOWED_EDGE_CONDITIONS and not _IF_CONTAINS_RE.match(cond):
            errors.append(f"Edge #{idx} has unsupported condition '{cond}'.")
        adj[src].append(dst)
        indeg[dst] += 1

    # Kahn topological sort into execution waves
    waves: list[list[str]] = []
    q = deque(sorted(nid for nid, deg in indeg.items() if deg == 0))
    visited = 0
    while q:
        wave = list(q)
        q.clear()
        waves.append(wave)
        next_ready: list[str] = []
        for u in wave:
            visited += 1
            for v in adj.get(u, []):
                indeg[v] -= 1
                if indeg[v] == 0:
                    next_ready.append(v)
        for nxt in sorted(next_ready):
            q.append(nxt)

    if visited != len(node_map):
        errors.append("Scenario graph contains a dependency cycle; execution order is undefined.")

    # Multi-device barrier validation
    for bid in barriers:
        bnode = node_map[bid]
        in_edges = [e for e in edges if str((e or {}).get("to") or "") == bid]
        if not in_edges:
            warnings.append(f"Barrier node '{bid}' has no upstream dependency edges.")
        participants = {
            str(node_map[str(e["from"])].get("device_id") or node_map[str(e["from"])].get("role_id") or "")
            for e in in_edges
            if str(e.get("from") or "") in node_map
        }
        participants.add(str(bnode.get("device_id") or bnode.get("role_id") or ""))
        participants.discard("")
        if len(participants) < 2:
            warnings.append(f"Barrier '{bid}' currently spans fewer than 2 distinct devices/roles.")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "waves": waves,
        "barrier_nodes": barriers,
        "checkpoint_nodes": checkpoints,
    }


def diff_scenario_revisions(rev_a: dict[str, Any], rev_b: dict[str, Any]) -> dict[str, Any]:
    """Compute a deterministic structural diff between two scenario revisions."""
    a_nodes = {str(n["id"]): n for n in (rev_a.get("nodes") or []) if isinstance(n, dict) and n.get("id")}
    b_nodes = {str(n["id"]): n for n in (rev_b.get("nodes") or []) if isinstance(n, dict) and n.get("id")}

    nodes_added = sorted(set(b_nodes) - set(a_nodes))
    nodes_removed = sorted(set(a_nodes) - set(b_nodes))
    nodes_modified: list[dict[str, Any]] = []
    for nid in sorted(set(a_nodes) & set(b_nodes)):
        changed_fields: list[str] = []
        for field in ("app_id", "action_id", "label", "device_id", "role_id", "inputs", "timing", "retry", "repeat", "on_failure", "assertions"):
            if a_nodes[nid].get(field) != b_nodes[nid].get(field):
                changed_fields.append(field)
        if changed_fields:
            nodes_modified.append({"id": nid, "changed_fields": changed_fields})

    def _edge_sig(e: dict[str, Any]) -> tuple[str, str, str]:
        return (str(e.get("from") or ""), str(e.get("to") or ""), str(e.get("condition") or "always"))

    a_edges = {_edge_sig(e) for e in (rev_a.get("edges") or []) if isinstance(e, dict)}
    b_edges = {_edge_sig(e) for e in (rev_b.get("edges") or []) if isinstance(e, dict)}
    edges_added = [{"from": s, "to": t, "condition": c} for (s, t, c) in sorted(b_edges - a_edges)]
    edges_removed = [{"from": s, "to": t, "condition": c} for (s, t, c) in sorted(a_edges - b_edges)]

    roles_changed = (rev_a.get("phone_roles") or []) != (rev_b.get("phone_roles") or [])
    defaults_changed = (rev_a.get("defaults") or {}) != (rev_b.get("defaults") or {})
    params_changed = (rev_a.get("variables") or rev_a.get("parameters") or []) != (rev_b.get("variables") or rev_b.get("parameters") or [])

    has_structural_change = bool(nodes_added or nodes_removed or edges_added or edges_removed or roles_changed)
    risk = "high" if (nodes_removed or roles_changed) else ("medium" if has_structural_change or nodes_modified else "none")

    return {
        "schema_version": "puma-scenario-diff-v1",
        "from_revision": rev_a.get("revision"),
        "to_revision": rev_b.get("revision"),
        "identical": not (has_structural_change or nodes_modified or defaults_changed or params_changed),
        "risk_level": risk,
        "nodes_added": nodes_added,
        "nodes_removed": nodes_removed,
        "nodes_modified": nodes_modified,
        "edges_added": edges_added,
        "edges_removed": edges_removed,
        "roles_changed": roles_changed,
        "defaults_changed": defaults_changed,
        "parameters_changed": params_changed,
    }


def rehearse_scenario(
    scenario: dict[str, Any],
    *,
    param_values: dict[str, Any] | None = None,
    device_map: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run a deterministic offline rehearsal (dry-run) without touching any physical or virtual device."""
    var_specs = list(scenario.get("variables") or scenario.get("parameters") or [])
    var_check = validate_typed_variables(var_specs, param_values)
    cf = validate_control_flow(scenario)

    nodes = {str(n["id"]): n for n in (scenario.get("nodes") or []) if isinstance(n, dict) and n.get("id")}
    edges = list(scenario.get("edges") or [])
    devices = dict(device_map or {})

    planned_waves: list[dict[str, Any]] = []
    blockers: list[str] = list(var_check["errors"]) + list(cf["errors"])
    warnings: list[str] = list(cf["warnings"])
    estimated_total_ms = 0

    for w_idx, wave_ids in enumerate(cf["waves"], 1):
        wave_steps: list[dict[str, Any]] = []
        wave_max_ms = 0
        for nid in wave_ids:
            n = nodes[nid]
            dev_id = str(n.get("device_id") or n.get("role_id") or "")
            dev_info = devices.get(dev_id)
            if dev_id and devices and not dev_info and not dev_id.startswith("role:"):
                warnings.append(f"Step '{nid}' references unregistered device '{dev_id}'.")
            delay_ms = int((n.get("timing") or {}).get("delay_before_ms") or 0)
            rep_count = int((n.get("repeat") or {}).get("count") or 1)
            est_step_ms = (delay_ms + 1500) * rep_count
            wave_max_ms = max(wave_max_ms, est_step_ms)
            wave_steps.append({
                "node_id": nid,
                "label": str(n.get("label") or n.get("action_id") or nid),
                "kind": str(n.get("kind") or "action"),
                "app_id": str(n.get("app_id") or ""),
                "action_id": str(n.get("action_id") or ""),
                "device_id": dev_id,
                "repeat_count": rep_count,
                "estimated_ms": est_step_ms,
                "is_barrier": n.get("kind") == "barrier",
                "is_checkpoint": n.get("kind") == "manual_checkpoint",
            })
        estimated_total_ms += wave_max_ms
        planned_waves.append({
            "wave_index": w_idx,
            "parallel_count": len(wave_steps),
            "estimated_wave_ms": wave_max_ms,
            "steps": wave_steps,
        })

    dependency_graph = {
        "nodes": sorted(nodes.keys()),
        "edges": [
            {
                "from": str(e.get("from") or ""),
                "to": str(e.get("to") or ""),
                "condition": str(e.get("condition") or "always"),
            }
            for e in edges
            if isinstance(e, dict)
        ],
    }

    return {
        "schema_version": "puma-execution-rehearsal-v1",
        "dry_run_only": True,
        "physical_device_touched": False,
        "ready_to_execute": len(blockers) == 0,
        "scenario_name": str(scenario.get("name") or "Untitled scenario"),
        "wave_count": len(planned_waves),
        "step_count": len(nodes),
        "estimated_total_ms": estimated_total_ms,
        "resolved_variables": var_check["resolved"],
        "planned_waves": planned_waves,
        "barrier_nodes": cf["barrier_nodes"],
        "checkpoint_nodes": cf["checkpoint_nodes"],
        "dependency_graph": dependency_graph,
        "blockers": blockers,
        "warnings": warnings,
    }
