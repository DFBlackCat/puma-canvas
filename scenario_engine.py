"""Graph-based multi-device PUMA scenario compiler, validator, executor, and evolutionary engine."""

import copy
import hashlib
import json
import logging
import sqlite3
from copy import deepcopy
from dataclasses import dataclass
import random
import re
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from functools import wraps
from typing import Any

import action_catalog
import evidence
from device_ownership import DeviceBusy, claim_devices, claim_scenario_owner, runner_activity_gate
import farm_domain
import observations
import workbench as wb

_LOG = logging.getLogger(__name__)

DEVICE_PALETTE = [
    "#2563eb",  # blue
    "#059669",  # emerald
    "#d97706",  # amber
    "#7c3aed",  # violet
    "#db2777",  # pink
    "#0891b2",  # cyan
    "#4f46e5",  # indigo
    "#b45309",  # ochre
]

_ACTIVE_SCENARIO_RUNS: dict[str, dict[str, Any]] = {}
_SCENARIO_LOCK = threading.Lock()
_DEVICE_LOCKS: dict[str, threading.Lock] = {}
_ACTIVE_STEPS: dict[str, "ExecutionStop"] = {}
_EXPLORATORY_GRANTS: dict[str, tuple[float, str]] = {}
_GRANT_LOCK = threading.Lock()
_SIMULATION_EXECUTOR: Any = None
_SIM_EXEC_LOCK = threading.Lock()


def set_simulation_executor(executor: Any) -> None:
    """Explicitly register or clear the deterministic simulation executor (defaults to None in production)."""
    global _SIMULATION_EXECUTOR
    with _SIM_EXEC_LOCK:
        _SIMULATION_EXECUTOR = executor


def get_simulation_executor() -> Any:
    """Return the explicitly registered deterministic simulation executor, or None."""
    with _SIM_EXEC_LOCK:
        return _SIMULATION_EXECUTOR


def _pending_reconciliations_for_devices(target_devs: dict[str, dict]) -> set[str]:
    """Check SQLite directly for any pending identity reconciliation affecting target devices."""
    pending: set[str] = {
        did for did, dev in target_devs.items()
        if int(dev.get("pending_reconciliation_count") or 0) > 0
    }
    serial_to_ids: dict[str, list[str]] = {}
    for did, dev in target_devs.items():
        ser = str(dev.get("serial") or "").strip()
        if ser:
            serial_to_ids.setdefault(ser, []).append(did)
    try:
        with wb.transaction() as db:
            rows = db.execute(
                "SELECT candidate_serial, matched_device_ids_json FROM device_reconciliations WHERE status = 'pending'"
            ).fetchall()
    except (OSError, sqlite3.Error):
        rows = []
    for row in rows:
        cser = str(row["candidate_serial"] or "").strip()
        for did in serial_to_ids.get(cser, []):
            pending.add(did)
        try:
            mids = json.loads(row["matched_device_ids_json"] or "[]")
        except (ValueError, TypeError):
            mids = []
        for mid in mids:
            if mid in target_devs:
                pending.add(mid)
    return pending


def _derive_device_origin(dev: dict) -> str:
    raw_origin = str(dev.get("device_origin") or "").strip().lower()
    origin_prov = str(dev.get("origin_provenance") or "").strip().lower()
    transport = str(dev.get("transport") or "").strip()
    serial = str(dev.get("serial") or "").strip()
    if bool(dev.get("is_synthetic") or raw_origin == "synthetic" or transport == "Simulated fixture"):
        return "synthetic"
    if origin_prov == "manual_registration" or raw_origin == "unknown":
        return "unknown"
    if origin_prov == "adb_discovery" or raw_origin == "physical" or (
        transport in {"USB", "USB ADB", "Wireless ADB", "adb"}
        and bool(serial)
        and serial.casefold() not in getattr(wb, "GENERIC_SERIALS", {"", "unknown"})
    ):
        return "physical"
    return "unknown"


def classify_execution_devices(
    device_ids: list[str],
    devs: dict[str, dict],
    *,
    allow_unknown_for_mock_test: bool = False,
) -> dict[str, Any]:
    """Classify participating devices fail-closed across synthetic, physical, and unknown origins."""
    unique_ids = list(dict.fromkeys(str(did) for did in device_ids if did))
    if not unique_ids:
        raise ValueError("At least one assigned device is required for execution.")
    target_devs: dict[str, dict] = {}
    for did in unique_ids:
        dev = devs.get(did)
        if not dev:
            raise ValueError(f"Assigned device '{did}' is no longer registered.")
        target_devs[did] = dev
    pending_ids = _pending_reconciliations_for_devices(target_devs)
    if pending_ids:
        aliases = ", ".join(str(target_devs[d].get("alias") or d) for d in sorted(pending_ids))
        raise PermissionError(
            f"Device identity ambiguity is unresolved ({aliases}). Reconcile the identity before executing."
        )
    origins: dict[str, str] = {did: _derive_device_origin(dev) for did, dev in target_devs.items()}
    origin_set = set(origins.values())
    if "synthetic" in origin_set and any(o != "synthetic" for o in origin_set):
        raise PermissionError(
            "Mixed synthetic and physical execution is not permitted within a single workflow."
        )
    if "unknown" in origin_set and not allow_unknown_for_mock_test:
        bad = ", ".join(str(target_devs[d].get("alias") or d) for d, o in origins.items() if o == "unknown")
        raise PermissionError(
            f"Device '{bad}' has unknown or unverified origin provenance. "
            "Physical execution requires live hardware discovery; simulated runs require explicit synthetic fixtures."
        )
    channel = "synthetic" if origin_set == {"synthetic"} else "physical"
    return {
        "execution_channel": channel,
        "is_synthetic_simulation": channel == "synthetic",
        "device_origins": origins,
    }


def _resolve_execution_channel_and_executor(
    active_nodes: list[dict],
    devs: dict[str, dict],
    *,
    node_executor: Any = None,
    skip_live_check: bool = False,
    for_step_start: bool = False,
) -> tuple[dict[str, Any], Any]:
    """Fail-closed selection of execution channel and executor before admission or dispatch."""
    device_ids = [
        str(n.get(field))
        for n in active_nodes
        if isinstance(n, dict) and n.get("kind") == "action"
        for field in ("device_id", "target_device_id")
        if n.get(field)
    ]
    explicit_arg = (
        node_executor
        if node_executor is not None
        and node_executor is not _default_node_executor
        and node_executor is not _REAL_PHYSICAL_NODE_EXECUTOR
        else None
    )
    classification = classify_execution_devices(
        device_ids,
        devs,
        allow_unknown_for_mock_test=bool(skip_live_check and (explicit_arg is not None or for_step_start)),
    )
    channel = classification["execution_channel"]
    if channel == "synthetic":
        sim_exec = explicit_arg or get_simulation_executor()
        if sim_exec is None:
            raise PermissionError(
                "Synthetic fixture execution requires an explicitly configured deterministic simulation executor; "
                "physical runner dispatch is blocked."
            )
        return classification, sim_exec
    phys_exec = explicit_arg or _default_node_executor
    return classification, phys_exec


class DispatchPrevented(Exception):
    pass


class ExecutionStop(threading.Event):
    """Serialize stop acknowledgement with admission and local runner creation."""

    def __init__(self):
        super().__init__()
        self.dispatch_lock = threading.Lock()
        self.transport_failed = False
        self.runner_directories = set()

    def set(self):
        with self.dispatch_lock:
            super().set()
            for output_dir in self.runner_directories:
                with runner_activity_gate(output_dir):
                    (output_dir / ".cancel").write_text("cancelled", encoding="utf-8")

    def block_transport(self):
        with self.dispatch_lock:
            self.transport_failed = True

    def check_dispatch(self):
        if self.is_set() or self.transport_failed:
            raise DispatchPrevented("Stopped before runner dispatch.")


def _admit_dispatch(stop):
    with stop.dispatch_lock:
        stop.check_dispatch()


def transport_failure(*diagnostic_values):
    messages = "\n".join(str(value or "").casefold() for value in diagnostic_values)
    return any(fragment in messages for fragment in (
        "socket hang up", "econnreset", "econnrefused", "connection refused",
        "connection reset", "connection aborted", "broken pipe", "device offline",
        "instrumentation process is not running", "could not proxy command to the remote server",
        "failed to establish a new connection", "remote end closed connection",
        "appium server is not reachable", "unable to connect to the appium server",
    ))


def device_color(device_id: str) -> str:
    """Return a deterministic subtle accent color for a device identifier."""
    if not device_id:
        return "#94a3b8"
    idx = int(hashlib.sha256(device_id.encode("utf-8")).hexdigest()[:8], 16) % len(DEVICE_PALETTE)
    return DEVICE_PALETTE[idx]


def _get_device_lock(device_id: str) -> threading.Lock:
    with _SCENARIO_LOCK:
        if device_id not in _DEVICE_LOCKS:
            _DEVICE_LOCKS[device_id] = threading.Lock()
        return _DEVICE_LOCKS[device_id]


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
            if reps_clamped != reps_requested:
                bp_cfg["requested_repetitions"] = reps_requested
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
            "inputs": dict(n.get("inputs") or {}),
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
        if str(n.get("device_role_id") or "").strip():
            node_entry["device_role_id"] = str(n.get("device_role_id")).strip()
        if str(n.get("target_device_role_id") or "").strip():
            node_entry["target_device_role_id"] = str(n.get("target_device_role_id")).strip()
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
                "name": str(g.get("name") or f"Group {idx}")[:60],
                "node_ids": nids,
                "collapsed": bool(g.get("collapsed", False)),
            })

    meta = dict(raw.get("metadata") or {})
    meta.setdefault("generation", 0)
    meta.setdefault("parent_ids", [])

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
    if isinstance(raw.get("defaults_overrides"), list):
        out_scn["defaults_overrides"] = [str(k) for k in raw["defaults_overrides"] if k]
    return out_scn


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
            pname: (str(raw_param_vals[pname]) if pname in raw_param_vals else str(pdef.get("default") or ""))
            for pname, pdef in param_defs.items()
        }
        for k, v in raw_param_vals.items():
            if k not in eff_params:
                eff_params[k] = str(v)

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

                # Cascade blueprint-node overrides where step didn't already override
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
        "role_bindings": new_roles,
        "param_values": new_params,
        "pinned_snapshot": snap,
    }
    return normalize_scenario(scn)


def save_scenario(raw: dict) -> dict:
    """Persist a scenario graph and create an immutable revision snapshot."""
    farm_domain.reject_secrets(raw)
    scn = normalize_scenario(raw)
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT revision, body, created_at FROM scenarios WHERE id = ?", (scn["id"],)).fetchone()
        max_rev_row = db.execute(
            "SELECT COALESCE(MAX(revision), 0) AS max_rev FROM scenario_revisions WHERE scenario_id = ?",
            (scn["id"],),
        ).fetchone()
        expected_rev = raw.get("expected_revision")
        if expected_rev is not None and existing is not None:
            try:
                exp_int = int(expected_rev)
            except (TypeError, ValueError):
                exp_int = -1
            if exp_int != int(existing["revision"]):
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


def delete_scenario(scenario_id: str) -> None:
    with wb.transaction() as db:
        if not db.execute("DELETE FROM scenarios WHERE id = ?", (scenario_id,)).rowcount:
            raise LookupError("Scenario not found.")


def template_to_scenario(template_id: str, revision: int = 0) -> dict:
    """Convert an existing Workbench template into an Infinite Canvas scenario graph."""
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


def _resolve_seeded_value(raw: Any, rng: random.Random, bindings: dict[str, str], seq: int, *,
                          strict: bool = False, trace: dict[str, dict] | None = None) -> Any:
    if not isinstance(raw, str):
        return raw
    out = raw
    seed_tokens = {
        "seed": lambda: str(rng.randint(1000, 999999)),
        "seq": lambda: str(seq),
        "rand_int": lambda: str(rng.randint(1, 10000)),
        "rand_text": lambda: f"{rng.choice(['alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'forensic', 'truth'])}-{rng.randint(10, 99)}",
    }
    for tok, gen_fn in seed_tokens.items():
        needle = f"{{{{{tok}}}}}"
        if needle in out:
            val = gen_fn()
            out = out.replace(needle, val)
            if trace is not None:
                trace[tok] = {"source": "seed", "value": val}
    if action_catalog.contains_template_var(out):
        used_keys = [k for k in action_catalog.extract_template_vars(out)]
        try:
            out = action_catalog.resolve_bindings(out, bindings)
        except ValueError:
            if strict:
                raise
        else:
            if trace is not None:
                for k in used_keys:
                    if k in bindings:
                        parsed = action_catalog.parse_node_output_var(k)
                        if parsed:
                            trace[k] = {
                                "source": "upstream_output",
                                "source_node_id": parsed["source_node_id"],
                                "source_field": parsed["field"],
                                "value": str(bindings[k]),
                            }
                        else:
                            trace[k] = {"source": "context", "value": str(bindings[k])}
    return out


_SENSITIVE_BINDING_KEYS = re.compile(r"(password|secret|token|pin|cookie|credential|api_key)", re.I)


def _redact_mapping(data: dict) -> dict:
    cleaned = {}
    for k, v in data.items():
        if _SENSITIVE_BINDING_KEYS.search(str(k)):
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = _redact_mapping(v)
        else:
            cleaned[k] = v
    return cleaned


def _redact_provenance(prov: dict) -> dict:
    """Redact credential-like values if present in variable provenance before persisting."""
    out = dict(prov)
    clean_bindings = {}
    for k, meta in (prov.get("bindings_used") or {}).items():
        entry = dict(meta)
        if _SENSITIVE_BINDING_KEYS.search(k):
            entry["value"] = "[REDACTED]"
        clean_bindings[k] = entry
    out["bindings_used"] = clean_bindings
    for bucket in ("raw_inputs", "resolved_inputs", "effective_inputs"):
        if isinstance(prov.get(bucket), dict):
            out[bucket] = {
                k: ("[REDACTED]" if _SENSITIVE_BINDING_KEYS.search(str(k)) else v)
                for k, v in prov[bucket].items()
            }
    if isinstance(prov.get("configured_account"), dict):
        out["configured_account"] = {
            k: ("[REDACTED]" if _SENSITIVE_BINDING_KEYS.search(str(k)) else v)
            for k, v in prov["configured_account"].items()
        }
    if isinstance(prov.get("configuration_snapshot"), dict):
        out["configuration_snapshot"] = _redact_mapping(prov["configuration_snapshot"])
    if isinstance(prov.get("intended_activity"), dict):
        out["intended_activity"] = _redact_mapping(prov["intended_activity"])
    return out


def _is_sensitive_param(field_name: str, field_def: dict | None = None) -> bool:
    if _SENSITIVE_BINDING_KEYS.search(str(field_name or "")):
        return True
    pm = (field_def or {}).get("presentation") if isinstance((field_def or {}).get("presentation"), dict) else {}
    if pm.get("secret") or pm.get("masked"):
        return True
    try:
        import presentation_catalog
        return bool(presentation_catalog._is_secret_field(str(field_name or "")))
    except Exception:
        return False


def _build_intended_activity(
    app_def: dict | None,
    act_def: dict | None,
    provenance: dict,
    *,
    session_inputs: dict[str, Any] | None = None,
    scenario_revision: int | None = None,
    blueprint_provenance: dict | None = None,
) -> dict[str, Any]:
    """Build deterministic, redacted intended-activity metadata reusing Canvas block summaries."""
    if not isinstance(act_def, dict) or not act_def.get("id"):
        return {
            "available": False,
            "summary": "",
            "compact": "",
            "unavailable_reason": "Intended activity details are unavailable for this historical execution.",
            "scenario_revision": scenario_revision,
            "source": "unavailable",
        }

    snap = provenance.get("configuration_snapshot") if isinstance(provenance.get("configuration_snapshot"), dict) else {}
    raw_inputs = dict(provenance.get("raw_inputs") or {})
    resolved_inputs = dict(provenance.get("resolved_inputs") or {})
    bindings_used = provenance.get("bindings_used") if isinstance(provenance.get("bindings_used"), dict) else {}
    param_sources = snap.get("parameter_sources") if isinstance(snap.get("parameter_sources"), dict) else {}
    input_sources = {
        k: str(v.get("source") or "")
        for k, v in param_sources.items()
        if isinstance(v, dict)
    }

    fields = list(act_def.get("fields") or [])
    fmap = {f["name"]: f for f in fields if isinstance(f, dict) and f.get("name")}
    safe_resolved = {
        k: ("[REDACTED]" if _is_sensitive_param(k, fmap.get(k)) else v)
        for k, v in resolved_inputs.items()
    }
    safe_raw = {
        k: ("[REDACTED]" if _is_sensitive_param(k, fmap.get(k)) else v)
        for k, v in raw_inputs.items()
    }
    safe_session = {
        k: ("[REDACTED]" if _is_sensitive_param(k) else v)
        for k, v in (session_inputs or {}).items()
    }

    bp_prov = blueprint_provenance if isinstance(blueprint_provenance, dict) else {}
    bp_planned = bp_prov.get("planned_inputs") if isinstance(bp_prov.get("planned_inputs"), dict) else {}
    combined_planned = dict(safe_raw)
    for k, v in bp_planned.items():
        if k not in combined_planned or "{{" not in str(combined_planned.get(k) or ""):
            combined_planned[k] = "[REDACTED]" if _is_sensitive_param(k, fmap.get(k)) else str(v)

    device_alias = str(snap.get("device_alias") or "")
    persona_name = str(((snap.get("assigned_persona") or {}).get("name")) or "")
    app_name = str((app_def or {}).get("name") or (app_def or {}).get("id") or "")

    summary_obj = action_catalog.build_node_instruction_summary(
        app_def,
        act_def,
        safe_resolved,
        safe_session,
        device_alias=device_alias,
        persona_name=persona_name,
        mask_secrets=True,
        input_sources=input_sources,
    )
    detailed = str(summary_obj.get("detailed_instruction") or summary_obj.get("instruction") or "").strip()
    compact = str(summary_obj.get("compact_instruction") or detailed or act_def.get("label") or "").strip()

    # Preserve full non-secret URL in the inspector detail sentence when Canvas card summary truncated it
    if detailed:
        for url_field in ("url_string", "url"):
            full_url = str(safe_resolved.get(url_field) or "").strip()
            if full_url and full_url != "[REDACTED]" and full_url not in detailed:
                for seg in summary_obj.get("segments") or []:
                    if isinstance(seg, dict) and seg.get("field") == url_field and seg.get("text"):
                        seg_txt = str(seg["text"])
                        if seg_txt and seg_txt in detailed:
                            detailed = detailed.replace(seg_txt, full_url, 1)
                            break

    base_sentence = detailed or str(act_def.get("label") or act_def.get("id") or "Action").strip()
    sentence = base_sentence.rstrip(".")
    if app_name and app_name.lower() not in sentence.lower():
        sentence = f"{sentence} using {app_name}"
    if device_alias and device_alias.lower() not in sentence.lower():
        sentence = f"{sentence} on {device_alias}"
    sentence = f"{sentence}."

    # Distinguish planned Magic Variable / blueprint expressions from resolved values
    parameter_resolutions: list[dict[str, str]] = []
    all_keys = list(dict.fromkeys([*combined_planned.keys(), *safe_resolved.keys()]))
    for fn in all_keys:
        if _is_sensitive_param(fn, fmap.get(fn)):
            continue
        planned_val = str(combined_planned.get(fn) or "")
        resolved_val = str(safe_resolved.get(fn) or "")
        has_expr = "{{" in planned_val and "}}" in planned_val
        if not has_expr and planned_val == resolved_val:
            continue
        if not planned_val or not resolved_val or planned_val == resolved_val:
            continue
        fdef = fmap.get(fn) or {}
        pm = fdef.get("presentation") if isinstance(fdef.get("presentation"), dict) else {}
        label = str(pm.get("display_name") or fdef.get("label") or fn)
        if fn in bp_planned:
            src_kind = "blueprint_parameter"
        elif any(tok in planned_val for tok in bindings_used):
            src_kind = "magic_variable"
        elif has_expr:
            src_kind = "magic_variable"
        else:
            src_kind = "resolved"
        parameter_resolutions.append({
            "field": fn,
            "label": label,
            "planned": planned_val,
            "resolved": resolved_val,
            "source": src_kind,
        })

    planned_summary = ""
    if parameter_resolutions:
        planned_obj = action_catalog.build_node_instruction_summary(
            app_def,
            act_def,
            combined_planned,
            safe_session,
            device_alias=device_alias,
            persona_name=persona_name,
            mask_secrets=True,
            input_sources=input_sources,
        )
        planned_summary = str(planned_obj.get("detailed_instruction") or planned_obj.get("instruction") or "").strip()

    acct = snap.get("configured_account") if isinstance(snap.get("configured_account"), dict) else {}
    acct_display = ""
    if str(acct.get("status") or "") not in {"", "not_configured"}:
        d_txt = str(acct.get("display") or "").strip()
        i_txt = str(acct.get("identifier") or "").strip()
        if d_txt and i_txt and d_txt != i_txt:
            acct_display = f"{d_txt} ({i_txt})"
        else:
            acct_display = d_txt or i_txt

    recipient = ""
    for rf in (*action_catalog.TARGETS, *RECIPIENT_WARNING_FIELDS):
        if _is_sensitive_param(rf, fmap.get(rf)):
            continue
        rv = str(safe_resolved.get(rf) or "").strip()
        if rv and rv != "[REDACTED]":
            recipient = rv
            break

    return _redact_mapping({
        "available": True,
        "summary": sentence,
        "instruction": base_sentence,
        "compact": compact,
        "planned_summary": planned_summary,
        "parameter_resolutions": parameter_resolutions,
        "app_name": app_name,
        "device_alias": device_alias,
        "account_display": acct_display,
        "recipient": recipient if (recipient and recipient.lower() not in sentence.lower()) else "",
        "scenario_revision": scenario_revision,
        "blueprint_name": str(bp_prov.get("blueprint_name") or ""),
        "blueprint_revision": bp_prov.get("blueprint_revision"),
        "source": "recorded_attempt",
    })


RECIPIENT_WARNING_FIELDS = frozenset({
    "conversation", "peer_display", "contact_name", "receivers",
    "members", "to_chat", "recipients", "teleguard_id",
})

_BASELINE_SCENARIO_DEFAULTS: dict[str, Any] = {
    "timeout_s": 120,
    "delay_before_ms": 0,
    "max_attempts": 1,
    "backoff_ms": 500,
    "on_failure": "stop",
    "capture_screenshot": True,
    "record_gtl": True,
    "require_app_version": True,
    "interruption_policy": {
        "default_app": "dismiss",
        "notifications": "dismiss",
        "permissions": "stop",
        "whats_new": "dismiss",
        "onboarding": "dismiss",
        "updates": "dismiss",
        "session": "stop",
    },
}


def _extract_persona_handle(persona: dict | None, app_def: dict | None) -> tuple[str, str]:
    """Extract fallback (login_identifier, display_name) from persona handles for an app package/id/platform."""
    if not isinstance(persona, dict):
        return "", ""
    handles = persona.get("handles")
    if not isinstance(handles, dict) or not handles:
        return "", ""
    pkg = str((app_def or {}).get("package") or "").strip()
    app_id = str((app_def or {}).get("id") or "").strip()
    platform = str((app_def or {}).get("platform") or "android").strip()
    matched = None
    for key in (pkg, app_id, platform):
        if key and key in handles and handles[key]:
            matched = handles[key]
            break
    if matched is None:
        return "", ""
    pname = str(persona.get("name") or "").strip()
    if isinstance(matched, str):
        val = matched.strip()
        return val, pname or val
    if isinstance(matched, dict):
        login_val = str(
            matched.get("login_identifier")
            or matched.get("handle")
            or matched.get("account")
            or matched.get("username")
            or ""
        ).strip()
        disp_val = str(
            matched.get("display_name")
            or matched.get("display")
            or pname
            or login_val
        ).strip()
        return login_val, disp_val
    return "", ""


def list_recipient_suggestions(db, package: str, assigned_device_id: str = "", *, limit: int = 40) -> list[dict]:
    """Offer account and contact identifiers already stored for other configured devices.

    The list is a convenience for recipient, contact, username, email, and telephone
    inputs. It does not add a required field or a new account record.
    """
    pkg = str(package or "").strip()
    if not pkg:
        return []
    assigned = str(assigned_device_id or "")
    out: list[dict] = []
    seen: set[str] = set()

    def add(value: str, *, device_id: str, device_alias: str, kind: str) -> None:
        text = str(value or "").strip()
        if not text or len(out) >= limit:
            return
        key = text.casefold()
        if key in seen:
            return
        seen.add(key)
        out.append({
            "value": text,
            "device_id": device_id,
            "device_alias": device_alias or "Configured phone",
            "kind": kind,
        })

    for row in db.execute(
        """SELECT a.id, a.device_id, a.display_name, a.login_identifier, d.alias
           FROM accounts a
           LEFT JOIN devices d ON d.id = a.device_id
           WHERE a.app_package = ? AND a.device_id != ?""",
        (pkg, assigned),
    ).fetchall():
        alias = row["alias"] or ""
        add(row["display_name"], device_id=row["device_id"], device_alias=alias, kind="display_name")
        add(row["login_identifier"], device_id=row["device_id"], device_alias=alias, kind="login")

    for cb in db.execute(
        """SELECT cb.exact_display_name, cb.target_identifier, a.device_id, d.alias
           FROM contact_bindings cb
           JOIN accounts a ON a.id = cb.owner_account_id
           LEFT JOIN devices d ON d.id = a.device_id
           WHERE cb.app_package = ? AND a.device_id != ?""",
        (pkg, assigned),
    ).fetchall():
        alias = cb["alias"] or ""
        add(cb["exact_display_name"], device_id=cb["device_id"], device_alias=alias, kind="contact")
        add(cb["target_identifier"], device_id=cb["device_id"], device_alias=alias, kind="contact")

    for prof in db.execute(
        "SELECT device_id, data FROM device_app_profiles WHERE package = ? AND device_id != ?",
        (pkg, assigned),
    ).fetchall():
        alias_row = db.execute("SELECT alias FROM devices WHERE id = ?", (prof["device_id"],)).fetchone()
        alias = alias_row["alias"] if alias_row else ""
        try:
            data = json.loads(prof["data"] or "{}")
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            continue
        add(str(data.get("display") or ""), device_id=prof["device_id"], device_alias=alias, kind="display_name")
        add(str(data.get("account") or ""), device_id=prof["device_id"], device_alias=alias, kind="login")
        for line in str(data.get("contacts") or "").splitlines():
            add(line, device_id=prof["device_id"], device_alias=alias, kind="contact")
    return out


def _merge_assigned_contacts(suggestions: list[dict], contacts: list, dev: dict | None, *, limit: int = 40) -> list[dict]:
    """Keep this phone's approved contacts in the same suggestion list."""
    out = list(suggestions)
    seen = {str(item.get("value") or "").casefold() for item in out}
    alias = dev.get("alias", "") if dev else ""
    device_id = dev.get("id", "") if dev else ""
    for contact in contacts or []:
        text = str(contact or "").strip()
        if not text or text.casefold() in seen or len(out) >= limit:
            continue
        seen.add(text.casefold())
        out.append({
            "value": text,
            "device_id": device_id,
            "device_alias": alias or "This phone",
            "kind": "approved_contact",
        })
    return out


def _profile_bundle_for_device_app(db, dev: dict | None, app_def: dict | None, target_dev: dict | None = None) -> dict:
    """Read hierarchical device, persona, & app/account/contact profile data without side effects."""
    out: dict[str, Any] = {
        "bindings": {},
        "session_defaults": {},
        "session_sources": {},
        "approved_contacts": [],
        "configured_recipients": [],
        "account_id": "",
        "account_login": "",
        "account_display": "",
        "account_status": "not_configured",
        "account_source": "",
        "persona": None,
        "device_defaults": {},
        "app_defaults": {},
        "device_profile_revision": 1,
        "device_config": {},
    }
    if not dev:
        return out
    ep = dev.get("active_epoch_id") or ""
    app_id = app_def.get("id", "") if app_def else ""
    pkg = app_def.get("package", "") if app_def else ""
    out["bindings"] = farm_domain.device_binding_context(db, dev, ep, app_id) if ep else {"device.alias": dev.get("alias", "")}
    if dev.get("serial") and not out["bindings"].get("device.serial"):
        out["bindings"]["device.serial"] = dev["serial"]
    cfg_rows = db.execute(
        "SELECT field_key, manual_value, observed_value FROM device_config_fields WHERE device_id = ? AND epoch_id = ?",
        (dev["id"], ep),
    ).fetchall() if ep else []
    for cr in cfg_rows:
        out["device_config"][cr["field_key"]] = cr["manual_value"] or cr["observed_value"] or ""

    # Device profile defaults, assigned persona, and profile revision
    ver_row = db.execute(
        "SELECT version FROM entity_versions WHERE entity_type = 'device' AND entity_id = ?",
        (dev["id"],),
    ).fetchone()
    out["device_profile_revision"] = int(ver_row["version"]) if ver_row else int(dev.get("profile_revision") or dev.get("version") or 1)
    dev_prof_row = db.execute("SELECT data FROM device_profiles WHERE device_id = ?", (dev["id"],)).fetchone()
    dev_prof = json.loads(dev_prof_row["data"] or "{}") if dev_prof_row else (dev.get("profile") if isinstance(dev.get("profile"), dict) else {})
    if not isinstance(dev_prof, dict):
        dev_prof = {}
    dev_purpose = str(dev_prof.get("purpose") or out["device_config"].get("purpose") or "").strip()
    if dev_purpose:
        out["bindings"].setdefault("device.purpose", dev_purpose)
    dev_defaults = dev_prof.get("defaults") if isinstance(dev_prof.get("defaults"), dict) else {}
    out["device_defaults"] = dict(dev_defaults)
    raw_app_defs = dev_defaults.get("app_defaults") if isinstance(dev_defaults.get("app_defaults"), dict) else {}
    merged_app_defs: dict[str, Any] = {}
    if pkg and isinstance(raw_app_defs.get(pkg), dict):
        merged_app_defs.update(raw_app_defs[pkg])
    if app_id and isinstance(raw_app_defs.get(app_id), dict):
        merged_app_defs.update(raw_app_defs[app_id])
    out["app_defaults"] = merged_app_defs

    persona_id = str(dev_prof.get("persona_id") or "").strip()
    persona_obj = None
    if persona_id:
        prow = db.execute("SELECT * FROM test_personas WHERE id = ?", (persona_id,)).fetchone()
        if prow:
            try:
                phandles = json.loads(prow["handles_json"] or "{}")
            except ValueError:
                phandles = {}
            persona_obj = {
                "id": prow["id"],
                "name": prow["name"],
                "notes": prow["notes"],
                "default_device_id": prow["default_device_id"],
                "handles": phandles if isinstance(phandles, dict) else {},
                "version": prow["version"],
            }
            out["persona"] = persona_obj
            out["bindings"]["persona.name"] = prow["name"]

    persona_login, persona_display = _extract_persona_handle(persona_obj, app_def)

    if pkg:
        prof_row = db.execute(
            "SELECT data FROM device_app_profiles WHERE device_id = ? AND package = ?",
            (dev["id"], pkg),
        ).fetchone()
        prof = json.loads(prof_row["data"] or "{}") if prof_row else {}
        acct_row = db.execute(
            "SELECT * FROM accounts WHERE device_id = ? AND epoch_id = ? AND app_package = ? LIMIT 1",
            (dev["id"], ep, pkg),
        ).fetchone() if ep else None
        app_login = (acct_row["login_identifier"] if acct_row else "") or str(prof.get("account") or "").strip()
        app_disp = (acct_row["display_name"] if acct_row else "") or str(prof.get("display") or "").strip()

        login_id = app_login or persona_login
        disp_name = app_disp or persona_display
        out["account_id"] = acct_row["id"] if acct_row else ""
        out["account_login"] = login_id
        out["account_display"] = disp_name
        if acct_row:
            out["account_status"] = str(acct_row["status"] or "not_checked")
            out["account_source"] = "app_profile"
        elif app_login or app_disp:
            out["account_status"] = "configured"
            out["account_source"] = "app_profile"
        elif persona_login or persona_display:
            out["account_status"] = "persona_fallback"
            out["account_source"] = "persona"

        if login_id:
            out["session_defaults"]["own_username"] = login_id
            out["session_sources"]["own_username"] = "app_profile" if app_login else "persona"
            out["bindings"].setdefault("account.login", login_id)
        if disp_name:
            out["session_defaults"]["own_display"] = disp_name
            out["session_sources"]["own_display"] = "app_profile" if app_disp else "persona"
            out["bindings"].setdefault("account.display", disp_name)
        if prof.get("writes_authorized") is True or str(prof.get("writes_authorized", "")).lower() == "true":
            out["session_defaults"]["writes_authorized"] = "true"
            out["session_sources"]["writes_authorized"] = "app_profile"
        contacts: list[str] = []
        first_contact_ident = ""
        if acct_row:
            for cb in db.execute(
                """SELECT cb.exact_display_name, cb.target_identifier, COALESCE(tp.name, '') AS target_persona_name
                   FROM contact_bindings cb
                   LEFT JOIN test_personas tp ON tp.id = cb.target_persona_id
                   WHERE cb.owner_account_id = ? AND cb.app_package = ?""",
                (acct_row["id"], pkg),
            ).fetchall():
                if not first_contact_ident and str(cb["target_identifier"] or cb["exact_display_name"] or "").strip():
                    first_contact_ident = str(cb["target_identifier"] or cb["exact_display_name"]).strip()
                for val in (cb["exact_display_name"], cb["target_identifier"]):
                    if val and val not in contacts:
                        contacts.append(val)
                if cb["target_persona_name"] and cb["target_persona_name"] not in out["configured_recipients"]:
                    out["configured_recipients"].append(cb["target_persona_name"])
        for line in str(prof.get("contacts") or "").splitlines():
            c = line.strip()
            if c and c not in contacts:
                contacts.append(c)
        out["approved_contacts"] = contacts
        for c in contacts:
            if c not in out["configured_recipients"]:
                out["configured_recipients"].append(c)
        if first_contact_ident or contacts:
            out["bindings"].setdefault("contact.identifier", first_contact_ident or contacts[0])
        if contacts:
            out["session_defaults"].setdefault("approved_username", contacts[0])
            out["session_defaults"].setdefault("peer_username", contacts[0])
            out["session_defaults"].setdefault("peer_display", contacts[0])
            out["session_sources"].setdefault("approved_username", "app_profile")
            out["session_sources"].setdefault("peer_username", "app_profile")
            out["session_sources"].setdefault("peer_display", "app_profile")
    elif persona_login or persona_display:
        out["account_login"] = persona_login
        out["account_display"] = persona_display
        out["account_status"] = "persona_fallback"
        out["account_source"] = "persona"

    if target_dev:
        t_alias = str(target_dev.get("alias") or "").strip()
        if t_alias:
            out["bindings"].setdefault("target.device.alias", t_alias)
        tep = target_dev.get("active_epoch_id") or ""
        t_acct = (
            db.execute(
                "SELECT login_identifier, display_name FROM accounts WHERE device_id = ? AND epoch_id = ? AND app_package = ? LIMIT 1",
                (target_dev["id"], tep, pkg),
            ).fetchone()
            if (tep and pkg)
            else None
        )
        t_persona_name = ""
        t_persona_login, t_persona_display = "", ""
        t_prof_row = db.execute("SELECT data FROM device_profiles WHERE device_id = ?", (target_dev["id"],)).fetchone()
        t_prof = json.loads(t_prof_row["data"] or "{}") if t_prof_row else {}
        t_pid = str(t_prof.get("persona_id") or "").strip() if isinstance(t_prof, dict) else ""
        if t_pid:
            t_prow = db.execute("SELECT * FROM test_personas WHERE id = ?", (t_pid,)).fetchone()
            if t_prow:
                t_persona_name = str(t_prow["name"] or "").strip()
                if t_persona_name:
                    out["bindings"].setdefault("target.persona.name", t_persona_name)
                if not t_acct and app_def:
                    try:
                        t_handles = json.loads(t_prow["handles_json"] or "{}")
                    except ValueError:
                        t_handles = {}
                    t_persona_login, t_persona_display = _extract_persona_handle(
                        {"name": t_prow["name"], "handles": t_handles if isinstance(t_handles, dict) else {}},
                        app_def,
                    )
        target_label = ""
        target_login = ""
        if t_acct:
            target_label = t_acct["display_name"] or t_acct["login_identifier"] or ""
            target_login = t_acct["login_identifier"] or target_label
        elif t_persona_display or t_persona_login:
            target_label = t_persona_display or t_persona_login
            target_login = t_persona_login or target_label
        if not target_label:
            target_label = t_alias
            target_login = target_label
        if target_label:
            out["bindings"].setdefault("contact.display", target_label)
            out["bindings"].setdefault("target.account.display", target_label)
        if target_login:
            out["bindings"].setdefault("target.account.login", target_login)
            out["bindings"].setdefault("contact.identifier", target_login)
        if pkg and target_label:
            out["session_defaults"].setdefault("peer_display", target_label)
            out["session_defaults"].setdefault("peer_username", target_login)
            for tval in (target_label, target_login):
                if tval and tval not in out["configured_recipients"]:
                    out["configured_recipients"].append(tval)
    out["has_account_profile"] = bool(out["account_login"])
    out["writes_authorized"] = out["session_defaults"].get("writes_authorized", "").lower() == "true"
    return out


def _copy_profile_bundle(info: dict) -> dict:
    """Return an isolated shallow copy of a cached profile bundle so callers cannot mutate cached dicts/lists."""
    return {
        **info,
        "bindings": dict(info.get("bindings") or {}),
        "session_defaults": dict(info.get("session_defaults") or {}),
        "session_sources": dict(info.get("session_sources") or {}),
        "approved_contacts": list(info.get("approved_contacts") or []),
        "configured_recipients": list(info.get("configured_recipients") or []),
        "persona": dict(info["persona"]) if isinstance(info.get("persona"), dict) else None,
        "device_defaults": copy.deepcopy(info.get("device_defaults") or {}),
        "app_defaults": dict(info.get("app_defaults") or {}),
        "device_config": dict(info.get("device_config") or {}),
    }


def _cached_profile_bundle(
    conn,
    dev: dict | None,
    app_def: dict | None,
    target_dev: dict | None,
    profile_cache: dict | None,
) -> dict:
    if profile_cache is None:
        return _profile_bundle_for_device_app(conn, dev, app_def, target_dev)
    key = (
        "profile",
        dev["id"] if dev else "",
        (dev.get("active_epoch_id") or "") if dev else "",
        (dev.get("profile_revision") or dev.get("version") or 1) if dev else 0,
        (dev.get("persona_id") or "") if dev else "",
        target_dev["id"] if target_dev else "",
        (target_dev.get("active_epoch_id") or "") if target_dev else "",
        (app_def or {}).get("id", ""),
        (app_def or {}).get("package", ""),
    )
    cached = profile_cache.get(key)
    if cached is None:
        cached = _profile_bundle_for_device_app(conn, dev, app_def, target_dev)
        profile_cache[key] = cached
    return _copy_profile_bundle(cached)


def _cached_recipient_suggestions(
    conn,
    package: str,
    assigned_device_id: str,
    profile_cache: dict | None,
) -> list[dict]:
    if profile_cache is None:
        return list_recipient_suggestions(conn, package, assigned_device_id)
    key = ("suggestions", str(package or "").strip(), str(assigned_device_id or ""))
    cached = profile_cache.get(key)
    if cached is None:
        cached = list_recipient_suggestions(conn, package, assigned_device_id)
        profile_cache[key] = cached
    return [dict(item) for item in cached]


def _count_magic_variables(scenario: dict, node: dict, defs: dict[str, dict]) -> int:
    """Count available magic variables (upstream outputs + context variables) without recursion."""
    nodes = scenario.get("nodes") or []
    edges = scenario.get("edges") or []
    nid = str(node.get("id") or "")
    node_map = {n["id"]: n for n in nodes if isinstance(n, dict) and n.get("id")}
    count = len(action_catalog.SUPPORTED_CONTEXT_VARS)
    if not nid or nid not in node_map:
        return count
    anc = _upstream_edge_paths({"nodes": nodes, "edges": edges}, nid)
    for src_id, info in anc.items():
        if not info.get("has_success_path"):
            continue
        src = node_map.get(src_id)
        if not src:
            continue
        if src.get("kind") == "blueprint":
            snap = (src.get("blueprint") or {}).get("pinned_snapshot") or {}
            eos = snap.get("exposed_outputs") or []
            if eos:
                count += len(eos)
        elif src.get("kind", "action") == "action":
            app_def = defs.get(src.get("app_id", "")) or {}
            act_def = next((a for a in app_def.get("actions", []) if a["id"] == src.get("action_id")), None)
            out_spec = (act_def or {}).get("output") or action_catalog.action_output_spec(act_def or {})
            if out_spec.get("has_output"):
                count += 1
    return count


def _resolve_policies(
    node: dict,
    scenario: dict,
    dev: dict | None,
    pinfo: dict,
    *,
    is_blueprint: bool = False,
) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
    """Resolve operational policies with precedence: Node override > Scenario default > Device default > Baseline."""
    ovr = set(node.get("overrides") or [])
    scn_def = scenario.get("defaults") or {}
    raw_explicit = scenario.get("defaults_overrides")
    explicit_scn_keys = set(raw_explicit) if isinstance(raw_explicit, list) else None
    dev_defaults = pinfo.get("device_defaults") if isinstance(pinfo.get("device_defaults"), dict) else {}
    dev_alias = str(dev.get("alias") or "") if dev else ""

    timing = dict(node.get("timing") or {})
    retry = dict(node.get("retry") or {})
    gt = dict(node.get("ground_truth") or {})
    pre = dict(node.get("preconditions") or {})

    node_vals: dict[str, Any] = {
        "timeout_s": timing.get("timeout_s"),
        "delay_before_ms": timing.get("delay_before_ms") if "delay_before_ms" in timing else None,
        "max_attempts": retry.get("max_attempts"),
        "backoff_ms": retry.get("backoff_ms") if "backoff_ms" in retry else None,
        "on_failure": node.get("on_failure"),
        "capture_screenshot": gt.get("capture_screenshot") if "capture_screenshot" in gt else None,
        "record_gtl": gt.get("record_gtl") if "record_gtl" in gt else None,
        "require_app_version": pre.get("require_app_version") if "require_app_version" in pre else None,
    }
    coercers = {
        "timeout_s": int,
        "delay_before_ms": int,
        "max_attempts": int,
        "backoff_ms": int,
        "on_failure": str,
        "capture_screenshot": bool,
        "record_gtl": bool,
        "require_app_version": bool,
    }

    eff_policies: dict[str, Any] = {}
    pol_sources: dict[str, dict[str, str]] = {}
    ovr_label = "Blueprint override" if is_blueprint else "Node override"
    dev_label = f"Device default ({dev_alias})" if dev_alias else "Device default"

    for pk, coerce in coercers.items():
        base_val = _BASELINE_SCENARIO_DEFAULTS[pk]
        nval = node_vals.get(pk)
        if pk in ovr and (nval is not None and (pk not in {"timeout_s", "max_attempts", "on_failure"} or bool(nval))):
            eff_policies[pk] = coerce(nval)
            pol_sources[pk] = {"source": "override", "label": ovr_label}
            continue
        scn_has = pk in scn_def and scn_def[pk] is not None
        scn_is_explicit = (
            (pk in explicit_scn_keys) if explicit_scn_keys is not None
            else (scn_has and coerce(scn_def[pk]) != base_val)
        )
        if scn_is_explicit and scn_has:
            eff_policies[pk] = coerce(scn_def[pk])
            pol_sources[pk] = {"source": "scenario_default", "label": "Scenario default"}
        elif pk in dev_defaults and dev_defaults[pk] is not None:
            eff_policies[pk] = coerce(dev_defaults[pk])
            pol_sources[pk] = {"source": "device_default", "label": dev_label}
        elif scn_has:
            eff_policies[pk] = coerce(scn_def[pk])
            pol_sources[pk] = {"source": "scenario_default", "label": "Scenario default"}
        elif nval is not None:
            eff_policies[pk] = coerce(nval)
            pol_sources[pk] = {"source": "scenario_default", "label": "Scenario default"}
        else:
            eff_policies[pk] = coerce(base_val)
            pol_sources[pk] = {"source": "scenario_default", "label": "Scenario default"}

    # Interruption policy merges baseline < device default < scenario default < node override
    base_ip = dict(_BASELINE_SCENARIO_DEFAULTS["interruption_policy"])
    dev_ip = dev_defaults.get("interruption_policy") if isinstance(dev_defaults.get("interruption_policy"), dict) else {}
    scn_ip = scn_def.get("interruption_policy") if isinstance(scn_def.get("interruption_policy"), dict) else {}
    if "interruption_policy" in ovr:
        eff_policies["interruption_policy"] = {
            **base_ip,
            **dev_ip,
            **scn_ip,
            **(dict(pre.get("interruption_policy") or {}) if isinstance(pre.get("interruption_policy"), dict) else {}),
        }
        pol_sources["interruption_policy"] = {"source": "override", "label": ovr_label}
    else:
        merged_ip = dict(base_ip)
        used_dev_ip = False
        used_scn_custom_ip = False
        for cat, val in dev_ip.items():
            if val is not None and val != "":
                merged_ip[cat] = val
                used_dev_ip = True
        for cat, val in scn_ip.items():
            if val is None or val == "":
                continue
            scn_cat_explicit = (
                ("interruption_policy" in explicit_scn_keys) if explicit_scn_keys is not None
                else (val != base_ip.get(cat))
            )
            if scn_cat_explicit:
                merged_ip[cat] = val
                used_scn_custom_ip = True
        eff_policies["interruption_policy"] = merged_ip
        if used_scn_custom_ip:
            pol_sources["interruption_policy"] = {"source": "scenario_default", "label": "Scenario default"}
        elif used_dev_ip:
            pol_sources["interruption_policy"] = {"source": "device_default", "label": dev_label}
        else:
            pol_sources["interruption_policy"] = {"source": "scenario_default", "label": "Scenario default"}

    return eff_policies, pol_sources


def _build_account_context(dev: dict | None, pinfo: dict, eff_session: dict[str, str]) -> dict[str, Any]:
    persona = pinfo.get("persona") if isinstance(pinfo.get("persona"), dict) else None
    acct_id = str(pinfo.get("account_id") or "")
    acct_disp = str(pinfo.get("account_display") or eff_session.get("own_display") or "")
    acct_ident = str(pinfo.get("account_login") or eff_session.get("own_username") or "")
    acct_status = str(pinfo.get("account_status") or "not_configured")
    is_confirmed = acct_status == "login_confirmed"
    if is_confirmed:
        notice = (
            "Configured test account metadata only (login manually confirmed on device). "
            "PUMA does not store credentials or authenticate automatically."
        )
    elif acct_ident or acct_disp:
        notice = (
            "Configured test account metadata only (login not yet confirmed on device). "
            "Sign in manually on the handset; PUMA does not store credentials or authenticate automatically."
        )
    else:
        notice = (
            "No test account configured for this app on the assigned device. "
            "PUMA does not store credentials or authenticate automatically."
        )
    return {
        "device_alias": str(dev.get("alias") or "") if dev else "",
        "device_profile_revision": int(pinfo.get("device_profile_revision") or (dev.get("profile_revision") if dev else 1) or 1),
        "persona_id": str(persona.get("id") or "") if persona else "",
        "persona_name": str(persona.get("name") or "") if persona else "",
        "account_id": acct_id,
        "account_display": acct_disp,
        "account_identifier": acct_ident,
        "account_status": acct_status,
        "is_login_confirmed": is_confirmed,
        "non_auth_notice": notice,
    }


def _check_recipient_warning(node: dict, act_def: dict | None, dev: dict | None, pinfo: dict) -> dict[str, str] | None:
    """Return a non-blocking warning if an explicit literal recipient does not match configured recipients."""
    raw_inputs = node.get("inputs") or {}
    configured = {
        str(val).strip().casefold()
        for val in (pinfo.get("configured_recipients") or pinfo.get("approved_contacts") or [])
        if str(val).strip()
    }
    dev_label = str(dev.get("alias") or "the active device") if dev else "the active device"
    field_names = [f["name"] for f in (act_def or {}).get("fields", []) if f["name"] in RECIPIENT_WARNING_FIELDS]
    for fn in field_names:
        explicit = str(raw_inputs.get(fn) or "")
        trimmed = explicit.strip()
        if not trimmed or action_catalog.contains_template_var(trimmed):
            continue
        if fn in {"receivers", "recipients", "members"} and trimmed.startswith("["):
            try:
                parsed = json.loads(trimmed)
            except ValueError:
                parsed = None
            if isinstance(parsed, list):
                unmatched = [
                    str(item).strip()
                    for item in parsed
                    if str(item).strip()
                    and not action_catalog.contains_template_var(str(item))
                    and str(item).strip().casefold() not in configured
                ]
                if unmatched:
                    return {
                        "field": fn,
                        "value": explicit,
                        "message": (
                            f"Manual recipient(s) {', '.join(unmatched)} in '{fn}' do not match any configured "
                            f"recipient on {dev_label}. Manual values are kept as entered."
                        ),
                    }
                continue
        if trimmed.casefold() not in configured:
            return {
                "field": fn,
                "value": explicit,
                "message": (
                    f"Manual recipient '{trimmed}' in '{fn}' does not match any configured recipient on "
                    f"{dev_label}. The manual value is kept as entered."
                ),
            }
    return None


def _resolve_blueprint_node_configuration(
    node: dict,
    scenario: dict,
    device_map: dict[str, dict],
    db=None,
    *,
    defs: dict[str, dict] | None = None,
    profile_cache: dict | None = None,
) -> dict:
    """Resolve parameter values, abstract role device bindings, and policies for a blueprint node."""
    bp = node.get("blueprint") or {}
    snap = bp.get("pinned_snapshot") if isinstance(bp.get("pinned_snapshot"), dict) else {}
    defs = defs if defs is not None else action_catalog.definitions(wb.RESEARCH)

    role_bindings = dict(bp.get("role_bindings") or {})
    role_devices: dict[str, dict] = {}
    role_profiles: dict[str, dict] = {}
    first_profile: dict[str, Any] = {"session_defaults": {}, "approved_contacts": [], "bindings": {}, "device_defaults": {}}
    first_device = None
    recipient_suggestions: list[dict] = []

    def _lookup_role(conn) -> None:
        nonlocal first_device, first_profile, recipient_suggestions
        packages: list[str] = []
        for role in (snap.get("roles") or []):
            rid = role["id"]
            did = str(role_bindings.get(rid) or "")
            dev = device_map.get(did)
            if dev:
                role_devices[rid] = {"id": did, "alias": dev.get("alias", did), "state": dev.get("state", "offline")}
                if first_device is None:
                    first_device = dev
            req_apps: list[dict] = []
            for item in (role.get("required_apps") or []):
                aid = item.get("app_id", "") if isinstance(item, dict) else str(item)
                if aid in defs:
                    req_apps.append(defs[aid])
                    pkg = str(defs[aid].get("package") or "")
                    if pkg and pkg not in packages:
                        packages.append(pkg)
            pinfo = _cached_profile_bundle(conn, dev, req_apps[0] if req_apps else None, None, profile_cache)
            role_profiles[rid] = pinfo
            if did and not first_profile["bindings"]:
                first_profile = pinfo
        seen: set[str] = set()
        excludes = [item["id"] for item in role_devices.values()] or [""]
        for excluded in excludes:
            for pkg in packages:
                for item in _cached_recipient_suggestions(conn, pkg, excluded, profile_cache):
                    key = str(item.get("value") or "").casefold()
                    if not key or key in seen:
                        continue
                    seen.add(key)
                    recipient_suggestions.append(item)
                    if len(recipient_suggestions) >= 40:
                        return
        for rid, pinfo in role_profiles.items():
            dev_info = role_devices.get(rid) or {}
            recipient_suggestions[:] = _merge_assigned_contacts(
                recipient_suggestions, pinfo.get("approved_contacts") or [],
                {"id": dev_info.get("id", ""), "alias": dev_info.get("alias", "")},
            )

    if db is not None:
        _lookup_role(db)
    else:
        with wb.transaction() as tmp_db:
            _lookup_role(tmp_db)

    sources: dict[str, dict[str, str]] = {}
    eff_inputs: dict[str, str] = {}
    available_sources: dict[str, dict[str, Any]] = {}
    magic_var_count = _count_magic_variables(scenario, node, defs)
    raw_params = dict(bp.get("param_values") or {})
    for pdef in (snap.get("exposed_params") or []):
        pname = pdef["name"]
        bp_default = str(pdef.get("default") or "")
        if pname in raw_params:
            explicit = str(raw_params.get(pname) or "")
            eff_inputs[pname] = explicit
            sources[f"in:{pname}"] = {"source": "action" if explicit else "unset", "label": "Blueprint parameter" if explicit else "Cleared"}
        elif bp_default != "":
            eff_inputs[pname] = bp_default
            sources[f"in:{pname}"] = {"source": "schema_default", "label": "Blueprint default"}
        else:
            eff_inputs[pname] = ""
            sources[f"in:{pname}"] = {"source": "unset", "label": "Unset"}
        available_sources[pname] = {
            "fixed": {"available": True, "label": "Fixed value"},
            "inherited": {
                "available": bool(bp_default),
                "preview": bp_default,
                "source": "schema_default" if bp_default else "none",
                "source_label": "Blueprint default" if bp_default else "No inherited default",
            },
            "scenario_input": {"available": True, "label": "Scenario variable / input"},
            "blueprint_input": {"available": True, "label": "Blueprint parameter"},
            "magic_variable": {"available": magic_var_count > 0, "count": magic_var_count},
        }
    for k, v in raw_params.items():
        if k not in eff_inputs and str(v) != "":
            eff_inputs[k] = str(v)
            sources[f"in:{k}"] = {"source": "action", "label": "Blueprint parameter"}

    eff_policies, pol_sources = _resolve_policies(node, scenario, first_device, first_profile, is_blueprint=True)
    sources.update(pol_sources)

    bp_name = str(node.get("label") or snap.get("name") or bp.get("blueprint_id") or "Blueprint")
    bp_rev = int(bp.get("revision") or snap.get("revision") or 1)
    step_count = len(snap.get("steps") or [])
    bp_segments: list[dict[str, Any]] = [
        {"kind": "text", "text": f"{bp_name} (rev {bp_rev} · {step_count} steps)", "field": "", "source": "", "missing": False},
    ]
    bp_missing: list[str] = []
    for pdef in (snap.get("exposed_params") or []):
        pname = pdef["name"]
        pval = str(eff_inputs.get(pname) or "")
        if pval:
            bp_segments.append({"kind": "text", "text": f"· {pdef.get('label') or pname}:", "field": "", "source": "", "missing": False})
            bp_segments.append({"kind": "var" if action_catalog.contains_template_var(pval) else "value", "text": pval[:28], "field": pname, "source": sources.get(f"in:{pname}", {}).get("source", "input"), "missing": False})
        elif pdef.get("required"):
            bp_missing.append(pname)
            bp_segments.append({"kind": "placeholder", "text": f"Enter {str(pdef.get('label') or pname).lower()}", "placeholder": f"Enter {str(pdef.get('label') or pname).lower()}", "field": pname, "source": "input", "missing": True})
    bp_detailed = " ".join(s["text"] for s in bp_segments if s.get("text"))
    bp_summary = {
        "compact_label": f"{bp_name} ({step_count} steps)",
        "compact_instruction": f"{bp_name} · r{bp_rev} ({step_count} actions)",
        "detailed_instruction": bp_detailed,
        "instruction": bp_detailed,
        "segments": bp_segments,
        "compact_segments": [{"kind": "text", "text": f"{bp_name} · r{bp_rev}", "field": "", "source": "", "missing": False}],
        "missing_fields": bp_missing,
        "has_missing": bool(bp_missing),
        "template_kind": "blueprint",
    }

    return {
        "kind": "blueprint",
        "blueprint_id": str(bp.get("blueprint_id") or snap.get("id") or ""),
        "inputs": eff_inputs,
        "session_inputs": {},
        "policies": eff_policies,
        "role_bindings": role_bindings,
        "role_devices": role_devices,
        "role_profiles": role_profiles,
        "sources": sources,
        "profile": first_profile,
        "bindings": first_profile.get("bindings") or {"device.alias": first_device.get("alias", "") if first_device else "", "device.serial": first_device.get("serial", "") if first_device else ""},
        "recipient_suggestions": recipient_suggestions,
        "account_context": _build_account_context(first_device, first_profile, {}),
        "recipient_warning": None,
        "available_sources": available_sources,
        "instruction_summary": bp_summary,
    }


def resolve_node_configuration(
    node: dict,
    scenario: dict,
    device_map: dict[str, dict],
    db=None,
    *,
    defs: dict[str, dict] | None = None,
    profile_cache: dict | None = None,
) -> dict:
    """Resolve hierarchical config (node override > blueprint > scenario > app/persona > device defaults > contract)."""
    if node.get("kind") == "blueprint":
        return _resolve_blueprint_node_configuration(
            node, scenario, device_map, db=db, defs=defs, profile_cache=profile_cache,
        )
    defs = defs if defs is not None else action_catalog.definitions(wb.RESEARCH)
    app_def = defs.get(node.get("app_id", ""))
    act_def = next((a for a in (app_def or {}).get("actions", []) if a["id"] == node.get("action_id")), None)
    dev = device_map.get(node.get("device_id", ""))
    tdev = device_map.get(node.get("target_device_id", ""))
    scn_def = scenario.get("defaults") or {}
    ovr = set(node.get("overrides") or [])

    def _load_profile(conn):
        info = _cached_profile_bundle(conn, dev, app_def, tdev, profile_cache)
        pkg = (app_def or {}).get("package", "")
        suggestions = _cached_recipient_suggestions(conn, pkg, dev["id"] if dev else "", profile_cache)
        suggestions = _merge_assigned_contacts(suggestions, info.get("approved_contacts") or [], dev)
        return info, suggestions

    if db is not None:
        pinfo, recipient_suggestions = _load_profile(db)
    else:
        with wb.transaction() as tmp_db:
            pinfo, recipient_suggestions = _load_profile(tmp_db)

    persona_info = pinfo.get("persona") if isinstance(pinfo.get("persona"), dict) else None
    persona_name = str(persona_info.get("name") or "") if persona_info else ""
    dev_alias = str(dev.get("alias") or "") if dev else ""
    app_defaults = pinfo.get("app_defaults") if isinstance(pinfo.get("app_defaults"), dict) else {}

    sources: dict[str, dict[str, str]] = {}
    eff_session: dict[str, str] = {}
    sess_srcs = pinfo.get("session_sources") or {}
    for sf in action_catalog.session_fields_for_action(app_def or {}, node["action_id"]):
        fn = sf["name"]
        explicit = str((node.get("session_inputs") or {}).get(fn) or "")
        inherited = str(pinfo["session_defaults"].get(fn) or "")
        if fn == "writes_authorized" and not inherited and scn_def.get("writes_authorized"):
            inherited = "true"
        if explicit != "":
            eff_session[fn] = explicit
            sources[f"session:{fn}"] = {"source": "override" if f"session:{fn}" in ovr else "action", "label": "Action / override"}
        elif inherited != "":
            eff_session[fn] = inherited
            if fn == "writes_authorized" and not pinfo["session_defaults"].get(fn):
                src_kind, src_label = "scenario_default", "Scenario default"
            elif sess_srcs.get(fn) == "persona":
                src_kind, src_label = "persona", f"Persona ({persona_name})" if persona_name else "Persona handle"
            else:
                src_kind, src_label = "app_profile", f"App profile ({dev_alias})"
            sources[f"session:{fn}"] = {"source": src_kind, "label": src_label}
        elif sf.get("default") and str(sf["default"]) != "None":
            dval = str(sf["default"]).strip("'\"")
            if sf.get("kind") == "boolean" and dval in {"True", "False"}:
                dval = dval.lower()
            eff_session[fn] = dval
            sources[f"session:{fn}"] = {"source": "schema_default", "label": "PUMA default"}
        else:
            eff_session[fn] = ""
            sources[f"session:{fn}"] = {"source": "unset", "label": "Unset"}

    for raw_sk, raw_sv in (node.get("session_inputs") or {}).items():
        if raw_sk not in eff_session and raw_sv is not None and raw_sv != "":
            eff_session[raw_sk] = raw_sv
            sources[f"session:{raw_sk}"] = {"source": "unavailable", "label": "Unavailable parameter (preserved)"}

    if node["app_id"] == "discord" and node["action_id"] not in action_catalog.DISCORD_PEER_FREE:
        peer = (node.get("inputs") or {}).get("peer_display")
        if peer and not (node.get("session_inputs") or {}).get("peer_display"):
            eff_session["peer_display"] = peer
            sources["session:peer_display"] = {"source": "action", "label": "Recipient on action"}
        elif eff_session.get("peer_display") and not (node.get("inputs") or {}).get("peer_display"):
            # Use the approved account's recipient as the action default.
            peer = eff_session["peer_display"]
    else:
        peer = ""

    eff_inputs: dict[str, str] = {}
    available_sources: dict[str, dict[str, Any]] = {}
    magic_var_count = _count_magic_variables(scenario, node, defs)
    is_in_blueprint = bool(node.get("blueprint_provenance"))
    target_names = set(action_catalog.TARGETS)

    for fld in (act_def or {}).get("fields", []):
        fn = fld["name"]
        explicit = str((node.get("inputs") or {}).get(fn) or "")

        # Compute inherited candidate & provenance even when overridden, for available_sources preview
        inherited = ""
        src_kind = ""
        src_label = ""
        if fn in {"own_username", "own_display"} and fn in pinfo["session_defaults"]:
            inherited = pinfo["session_defaults"][fn]
            if sess_srcs.get(fn) == "persona":
                src_kind, src_label = "persona", f"Persona ({persona_name})" if persona_name else "Persona handle"
            else:
                src_kind, src_label = "app_profile", f"App profile ({dev_alias})"
        elif fn == "peer_display" and peer:
            inherited = peer
            src_kind, src_label = "app_profile", "Approved recipient"
        elif fn in target_names:
            if tdev:
                inherited = pinfo["bindings"].get("contact.display") or tdev.get("alias", "")
                src_kind, src_label = "device_profile", f"Target phone ({tdev.get('alias', '')})"
            elif pinfo["approved_contacts"]:
                inherited = pinfo["approved_contacts"][0]
                src_kind, src_label = "app_profile", "Approved contact profile"
        if not inherited and fn in app_defaults and app_defaults[fn] not in (None, ""):
            ad_val = app_defaults[fn]
            inherited = ("true" if ad_val else "false") if isinstance(ad_val, bool) else str(ad_val)
            src_kind = "device_default"
            src_label = f"Device default ({dev_alias})" if dev_alias else "Device default"

        schema_default = ""
        if fld.get("default") and str(fld["default"]) != "None":
            dval = str(fld["default"]).strip("'\"")
            if fld.get("kind") == "boolean" and dval in {"True", "False"}:
                dval = dval.lower()
            schema_default = dval

        preview_inherited = inherited or schema_default
        preview_src = src_kind if inherited else ("schema_default" if schema_default else "none")
        preview_label = src_label if inherited else ("PUMA default" if schema_default else "No inherited default")

        avail_entry: dict[str, Any] = {
            "fixed": {"available": True, "label": "Fixed value"},
            "inherited": {
                "available": bool(preview_inherited),
                "preview": preview_inherited,
                "source": preview_src,
                "source_label": preview_label,
            },
            "scenario_input": {"available": True, "label": "Scenario variable / input"},
            "magic_variable": {"available": magic_var_count > 0, "count": magic_var_count},
        }
        if is_in_blueprint:
            avail_entry["blueprint_input"] = {"available": True, "label": "Blueprint parameter"}
        available_sources[fn] = avail_entry

        if explicit != "":
            eff_inputs[fn] = explicit
            sources[f"in:{fn}"] = {"source": "override" if f"in:{fn}" in ovr else "action", "label": "Action setting"}
            continue
        if inherited:
            eff_inputs[fn] = inherited
            sources[f"in:{fn}"] = {"source": src_kind, "label": src_label}
        elif schema_default != "":
            eff_inputs[fn] = schema_default
            sources[f"in:{fn}"] = {"source": "schema_default", "label": "PUMA default"}

    # Preserve unrecognized explicit keys so validation still catches bad input cleanly
    for k, v in (node.get("inputs") or {}).items():
        if k not in eff_inputs and str(v) != "":
            eff_inputs[k] = str(v)

    eff_policies, pol_sources = _resolve_policies(node, scenario, dev, pinfo, is_blueprint=False)
    sources.update(pol_sources)

    account_context = _build_account_context(dev, pinfo, eff_session)
    recipient_warning = _check_recipient_warning(node, act_def, dev, pinfo)
    raw_input_sources = {
        k[3:]: (v.get("source") if isinstance(v, dict) else str(v))
        for k, v in sources.items()
        if k.startswith("in:")
    }
    instruction_summary = action_catalog.build_node_instruction_summary(
        app_def,
        act_def,
        eff_inputs,
        eff_session,
        device_alias=dev_alias,
        persona_name=persona_name,
        mask_secrets=True,
        input_sources=raw_input_sources,
    )

    return {
        "inputs": eff_inputs,
        "session_inputs": eff_session,
        "policies": eff_policies,
        "sources": sources,
        "profile": pinfo,
        "bindings": pinfo["bindings"],
        "recipient_suggestions": recipient_suggestions,
        "account_context": account_context,
        "recipient_warning": recipient_warning,
        "available_sources": available_sources,
        "instruction_summary": instruction_summary,
    }


def _upstream_edge_paths(scn: dict, target_nid: str) -> dict[str, dict]:
    """Enumerate strictly upstream ancestor nodes of target_nid and characterize connecting edge conditions."""
    inc: dict[str, list[dict]] = {n["id"]: [] for n in scn["nodes"]}
    for e in scn["edges"]:
        if e["to"] in inc:
            inc[e["to"]].append(e)

    # Reverse walk along all paths ending at target_nid: track (has_ok_path, has_failure_edge, has_conditional_edge)
    ancestors: dict[str, dict] = {}
    seen_pairs: set[tuple[str, str, bool, bool]] = set()
    stack: list[tuple[str, bool, bool, list[str]]] = [(target_nid, False, False, [])]
    while stack:
        cur, via_fail, via_cond, conds = stack.pop()
        for e in inc.get(cur, []):
            src = e["from"]
            if src == target_nid:
                continue
            cond = str(e.get("condition") or "always")
            nxt_fail = via_fail or (cond == "on_failure")
            nxt_cond = via_cond or cond.startswith("if_contains:") or cond == "on_failure"
            nxt_conds = conds + ([cond] if cond not in {"always", "on_success"} else [])
            info = ancestors.setdefault(src, {
                "has_success_path": False,
                "has_failure_edge": False,
                "has_conditional_edge": False,
                "conditions": set(),
            })
            if not nxt_fail:
                info["has_success_path"] = True
            if nxt_fail:
                info["has_failure_edge"] = True
            if nxt_cond:
                info["has_conditional_edge"] = True
            info["conditions"].update(nxt_conds)
            sig = (src, cur, nxt_fail, nxt_cond)
            if sig not in seen_pairs:
                seen_pairs.add(sig)
                stack.append((src, nxt_fail, nxt_cond, nxt_conds))
    return ancestors


def _peer_device_bindings(
    db,
    devs: dict[str, dict],
    app_def: dict | None,
    *,
    profile_cache: dict | None = None,
) -> dict[str, dict[str, Any]]:
    """Build per-device resolved bindings (`peer.<device_id>.*`) across registered devices."""
    out: dict[str, dict[str, Any]] = {}
    for did, dev in devs.items():
        pinfo = _cached_profile_bundle(db, dev, app_def, None, profile_cache)
        bindings = dict(pinfo.get("bindings") or {})
        persona = pinfo.get("persona") if isinstance(pinfo.get("persona"), dict) else None
        persona_name = str(persona.get("name") or "") if persona else ""
        alias = str(dev.get("alias") or bindings.get("device.alias") or did)
        acct_disp = str(pinfo.get("account_display") or bindings.get("account.display") or "")
        acct_login = str(pinfo.get("account_login") or bindings.get("account.login") or "")
        recips = list(pinfo.get("configured_recipients") or pinfo.get("approved_contacts") or [])
        c_disp = str(bindings.get("contact.display") or (recips[0] if recips else ""))
        c_id = str(bindings.get("contact.identifier") or (recips[0] if recips else ""))
        fields = {
            "alias": alias,
            "persona.name": persona_name,
            "account.display": acct_disp,
            "account.login": acct_login,
            "contact.display": c_disp,
            "contact.identifier": c_id,
        }
        out[did] = {
            "device": dev,
            "persona_name": persona_name,
            "account_display": acct_disp,
            "account_login": acct_login,
            "fields": fields,
        }
    return out


def available_node_variables(raw: dict, node_id: str) -> dict:
    """Inspect real scenario/upstream variable bindings available cleanly to `node_id`."""
    scn = normalize_scenario(raw)
    defs = action_catalog.definitions(wb.RESEARCH)
    devs = {d["id"]: d for d in wb.devices()}
    node_map = {n["id"]: n for n in scn["nodes"]}
    target_node = node_map.get(node_id)
    if not target_node:
        raise LookupError("Node not found.")
    rconf = resolve_node_configuration(target_node, scn, devs, defs=defs)
    anc = _upstream_edge_paths(scn, node_id)

    waves, _ = _topological_waves(scn["nodes"], scn["edges"])
    wave_pos = {nid: idx for idx, wave in enumerate(waves) for nid in wave for nid in [nid]}

    upstream_outputs: list[dict[str, Any]] = []
    unavailable_upstream: list[dict[str, Any]] = []
    ordered_anc = sorted(anc.keys(), key=lambda x: wave_pos.get(x, 0))
    for src_id in ordered_anc:
        src_node = node_map.get(src_id)
        if not src_node:
            continue
        anc_info = anc[src_id]
        branch_status = (
            "failure_only" if not anc_info["has_success_path"] else
            "conditional" if anc_info["has_conditional_edge"] else
            "guaranteed_upstream"
        )
        if src_node.get("kind") == "blueprint":
            bp_cfg = src_node.get("blueprint") or {}
            snap = bp_cfg.get("pinned_snapshot") if isinstance(bp_cfg.get("pinned_snapshot"), dict) else {}
            eos = list(snap.get("exposed_outputs") or [])
            first_eo = eos[0] if eos else {}
            first_role = str(first_eo.get("role_id") or "")
            src_did = str((bp_cfg.get("role_bindings") or {}).get(first_role) or src_node.get("device_id") or "")
            src_dev = devs.get(src_did, {})
            tgt_did = target_node.get("device_id") or str(((target_node.get("blueprint") or {}).get("role_bindings") or {}).get(first_role) or "")
            out_fields = [eo["name"] for eo in eos if eo.get("name")]
            base_entry = {
                "node_id": src_id,
                "label": src_node["label"],
                "app_id": "blueprint",
                "app_name": f"Blueprint v{bp_cfg.get('version') or snap.get('version', '1.0')}",
                "action_id": str(bp_cfg.get("blueprint_id") or snap.get("id") or "blueprint"),
                "device_id": src_did,
                "device_alias": src_dev.get("alias", ""),
                "return_type": str(first_eo.get("return_type") or ("dict" if eos else "none")),
                "output_type": str(first_eo.get("type") or ("string" if eos else "none")),
                "output_label": str(first_eo.get("label") or "Blueprint output"),
                "output_description": f"Exposed output from {src_node['label']}",
                "output_fields": out_fields,
                "exposed_outputs": [
                    {
                        "name": eo["name"],
                        "label": eo.get("label") or eo["name"],
                        "type": eo.get("type", "string"),
                        "return_type": eo.get("return_type", "unknown"),
                        "nullable": bool(eo.get("nullable")),
                        "token": f"node.{src_id}.output.{eo['name']}",
                    }
                    for eo in eos
                    if eo.get("name")
                ],
                "nullable": any(bool(eo.get("nullable")) for eo in eos),
                "subfields_allowed": len(out_fields) > 0,
                "device_local_file": any(bool(eo.get("device_local_file")) for eo in eos),
                "cross_device": bool(tgt_did and src_did and tgt_did != src_did),
                "branch_status": branch_status,
                "token": f"node.{src_id}.output",
            }
            if not eos:
                base_entry["reason"] = "Blueprint exposes no outputs."
                unavailable_upstream.append(base_entry)
            elif branch_status == "failure_only":
                base_entry["reason"] = "Only connected via an on_failure edge (upstream output will not exist on failure)."
                unavailable_upstream.append(base_entry)
            else:
                upstream_outputs.append(base_entry)
            continue
        if src_node.get("kind") != "action":
            continue
        app_def = defs.get(src_node["app_id"], {})
        act_def = next((a for a in app_def.get("actions", []) if a["id"] == src_node["action_id"]), None)
        out_spec = (act_def or {}).get("output") or action_catalog.action_output_spec(act_def or {})
        src_dev = devs.get(src_node.get("device_id", ""), {})
        anc_info = anc[src_id]
        branch_status = (
            "failure_only" if not anc_info["has_success_path"] else
            "conditional" if anc_info["has_conditional_edge"] else
            "guaranteed_upstream"
        )
        base_entry = {
            "node_id": src_id,
            "label": src_node["label"],
            "app_id": src_node["app_id"],
            "app_name": app_def.get("name", src_node["app_id"]),
            "action_id": src_node["action_id"],
            "device_id": src_node.get("device_id", ""),
            "device_alias": src_dev.get("alias", ""),
            "return_type": out_spec.get("return_type", "unknown"),
            "output_type": out_spec.get("type", "none"),
            "output_label": out_spec.get("label") or out_spec.get("type", "output"),
            "output_description": out_spec.get("description", ""),
            "output_fields": list(out_spec.get("fields") or []),
            "nullable": bool(out_spec.get("nullable")),
            "subfields_allowed": bool(out_spec.get("subfields_allowed")),
            "device_local_file": bool(out_spec.get("device_local_file")),
            "cross_device": bool(target_node.get("device_id") and src_node.get("device_id") and target_node.get("device_id") != src_node.get("device_id")),
            "branch_status": branch_status,
            "token": f"node.{src_id}.output",
        }
        if not out_spec.get("has_output"):
            base_entry["reason"] = out_spec.get("reason") or "Does not expose a programmatic output."
            unavailable_upstream.append(base_entry)
        elif branch_status == "failure_only":
            base_entry["reason"] = "Only connected via an on_failure edge (upstream output will not exist on failure)."
            unavailable_upstream.append(base_entry)
        else:
            upstream_outputs.append(base_entry)

    context_vars = []
    rng_preview = random.Random(int(scn.get("seed") or 1))
    preview_bindings = dict(rconf["bindings"])
    preview_bindings["run.id"] = f"SC-{scn['id'][:8]}-preview"
    for key, meta in action_catalog.SUPPORTED_CONTEXT_VARS.items():
        if key in {"seed", "seq", "rand_int", "rand_text"}:
            preview_val = f"({meta['type']})"
            configured = True
        else:
            preview_val = str(preview_bindings.get(key) or "")
            configured = bool(preview_val.strip())
        src_grp = meta.get("source_group") or (
            "generated" if key in {"rand_int", "rand_text"} else
            ("profile" if key.startswith(("device.", "persona.", "account.", "contact.", "target.")) else "scenario")
        )
        context_vars.append({
            "key": key,
            "token": key,
            "type": meta["type"],
            "source_group": src_grp,
            "label": meta["label"],
            "description": meta["description"],
            "preview": preview_val,
            "configured": configured,
        })

    app_def_for_target = defs.get(target_node.get("app_id", ""))
    target_did = str(target_node.get("device_id") or "")
    connected_device_vars: list[dict[str, Any]] = []
    with wb.transaction() as tmp_db:
        peer_map = _peer_device_bindings(tmp_db, devs, app_def_for_target)
    peer_field_labels = [
        ("account.display", "Account display name"),
        ("account.login", "Account identifier / handle"),
        ("persona.name", "Assigned persona"),
        ("alias", "Device name"),
    ]
    for did, pentry in peer_map.items():
        dev_row = pentry["device"]
        dev_alias = str(dev_row.get("alias") or did)
        online = dev_row.get("state") == "online"
        is_other = did != target_did
        for fld_key, fld_lbl in peer_field_labels:
            val = str(pentry["fields"].get(fld_key) or "").strip()
            if not val:
                continue
            tok = f"peer.{did}.{fld_key}"
            connected_device_vars.append({
                "key": tok,
                "token": tok,
                "type": "string",
                "source_group": "profile",
                "device_id": did,
                "device_alias": dev_alias,
                "online": online,
                "is_other_device": is_other,
                "persona_name": pentry["persona_name"],
                "app_id": target_node.get("app_id", ""),
                "account_display": pentry["account_display"],
                "account_identifier": pentry["account_login"],
                "label": f"{dev_alias} · {fld_lbl}",
                "description": f"{fld_lbl} from {dev_alias}" + (f" ({pentry['persona_name']})" if pentry["persona_name"] else ""),
                "preview": val,
                "configured": True,
            })

    return {
        "node_id": node_id,
        "upstream_outputs": upstream_outputs,
        "unavailable_upstream": unavailable_upstream,
        "context_variables": context_vars,
        "connected_device_variables": connected_device_vars,
        "unsupported_sources": [],
    }


def _validate_node_variables(
    node: dict,
    scn: dict,
    devs: dict[str, dict],
    defs: dict[str, dict],
    rconf: dict,
    act_def: dict,
    sem_errors: list[dict],
    sem_warnings: list[dict],
    cfg_errors: list[dict],
    node_issues: dict[str, list[str]],
    node_fixes: dict[str, dict],
) -> None:
    """Validate all template & Magic Variable references on a single scenario node."""
    inputs = rconf.get("inputs") or {}
    session_inputs = rconf.get("session_inputs") or {}
    assertions = node.get("assertions") if isinstance(node.get("assertions"), dict) else {}
    asr_vals = [str(assertions.get(k) or "") for k in ("target", "expected")]
    if (
        not any(isinstance(v, str) and "{{" in v for v in inputs.values())
        and not any(isinstance(v, str) and "{{" in v for v in session_inputs.values())
        and not any("{{" in v for v in asr_vals)
    ):
        return
    nid = node["id"]
    node_map = {n["id"]: n for n in scn["nodes"]}
    anc = _upstream_edge_paths(scn, nid)
    fmap = {f["name"]: f for f in act_def.get("fields", [])}
    smap = {f["name"]: f for f in (defs.get(node["app_id"]) or {}).get("session_fields", [])}

    def _add_err(bucket: list[dict], msg: str, field_name: str = "") -> None:
        node_issues[nid].append(msg)
        fix = {"kind": "configure_node", "node_id": nid, "field": field_name, "label": "Fix variable"}
        node_fixes.setdefault(nid, fix)
        bucket.append({"node_id": nid, "message": f"{node['label']}: {msg}", "fix": fix})

    def _check_value(raw_val: str, field_name: str, field_kind: str, *, is_session: bool = False) -> None:
        if not isinstance(raw_val, str) or not action_catalog.contains_template_var(raw_val):
            return
        tokens = action_catalog.extract_template_vars(raw_val)
        full_only = len(tokens) == 1 and raw_val.strip() == f"{{{{{tokens[0]}}}}}"
        for tok in tokens:
            parsed = action_catalog.parse_node_output_var(tok)
            if parsed:
                src_id = parsed["source_node_id"]
                subfield = parsed["field"]
                src_node = node_map.get(src_id)
                if not src_node:
                    _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}' references deleted or missing action box '{src_id}'.", field_name)
                    continue
                if src_id == nid or src_id not in anc:
                    _add_err(sem_errors, f"Variable '{{{{{tok}}}}}' references '{src_node['label']}', which does not run strictly before this action.", field_name)
                    continue
                anc_info = anc[src_id]
                if not anc_info["has_success_path"]:
                    _add_err(sem_errors, f"Variable '{{{{{tok}}}}}' references '{src_node['label']}', which only connects via an 'on_failure' branch.", field_name)
                    continue
                src_app = defs.get(src_node["app_id"], {})
                src_act = next((a for a in src_app.get("actions", []) if a["id"] == src_node["action_id"]), None)
                src_out = (src_act or {}).get("output") or action_catalog.action_output_spec(src_act or {})
                if not src_out.get("has_output"):
                    _add_err(sem_errors, f"'{src_node['label']}' returns '{src_out.get('return_type', 'unknown')}' and exposes no usable output.", field_name)
                    continue
                if subfield and not src_out.get("subfields_allowed"):
                    _add_err(cfg_errors, f"Output of '{src_node['label']}' ({src_out.get('return_type')}) does not support '.{subfield}' field extraction.", field_name)
                    continue
                eff_type = "scalar_field" if subfield else src_out.get("type", "string")
                ok, reason = action_catalog.is_variable_type_compatible(eff_type, field_kind, full_token_only=full_only)
                if not ok:
                    _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}': {reason}", field_name)
                    continue
                if not is_session and action_catalog.is_file_like_field(field_name, node["app_id"]) and src_out.get("device_local_file"):
                    if node.get("device_id") and src_node.get("device_id") and node["device_id"] != src_node["device_id"]:
                        src_alias = devs.get(src_node["device_id"], {}).get("alias", src_node["device_id"])
                        dst_alias = devs.get(node["device_id"], {}).get("alias", node["device_id"])
                        _add_err(
                            sem_errors,
                            f"Cross-device file reference blocked: output from '{src_node['label']}' on '{src_alias}' is local to that phone and cannot be transferred to '{dst_alias}'.",
                            field_name,
                        )
                        continue
                if anc_info["has_conditional_edge"] or src_out.get("nullable"):
                    cond_txt = ", ".join(sorted(anc_info["conditions"])) or "nullable return"
                    sem_warnings.append({
                        "node_id": nid,
                        "message": f"{node['label']}: Variable '{{{{{tok}}}}}' depends on '{cond_txt}'; execution fails explicitly if absent.",
                        "fix": {"kind": "configure_node", "node_id": nid, "field": field_name, "label": "Review condition"},
                    })
            else:
                parsed_peer = action_catalog.parse_peer_device_var(tok)
                if parsed_peer:
                    peer_did = parsed_peer["device_id"]
                    peer_fld = parsed_peer["field"]
                    peer_dev = devs.get(peer_did)
                    if not peer_dev:
                        _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}' references unknown or unregistered device '{peer_did}'.", field_name)
                        continue
                    ok, reason = action_catalog.is_variable_type_compatible("string", field_kind, full_token_only=full_only)
                    if not ok:
                        _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}': {reason}", field_name)
                        continue
                    with wb.transaction() as tmp_db:
                        pmap = _peer_device_bindings(tmp_db, {peer_did: peer_dev}, defs.get(node.get("app_id", "")))
                    pval = str((pmap.get(peer_did) or {}).get("fields", {}).get(peer_fld) or "").strip()
                    if not pval:
                        _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}' is empty on peer device '{peer_dev.get('alias', peer_did)}'.", field_name)
                    continue
                meta = action_catalog.SUPPORTED_CONTEXT_VARS.get(tok)
                if not meta:
                    _add_err(cfg_errors, f"Unknown variable '{{{{{tok}}}}}'. Only supported context tokens or upstream node outputs are allowed.", field_name)
                    continue
                ok, reason = action_catalog.is_variable_type_compatible(meta["type"], field_kind, full_token_only=full_only)
                if not ok:
                    _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}': {reason}", field_name)
                    continue
                if tok in {
                    "account.login", "account.display", "contact.display", "contact.identifier",
                    "device.alias", "device.serial", "device.purpose", "persona.name",
                    "target.device.alias", "target.persona.name", "target.account.display", "target.account.login",
                }:
                    if not str(rconf["bindings"].get(tok) or "").strip():
                        _add_err(cfg_errors, f"Variable '{{{{{tok}}}}}' is empty for the assigned phone/app profile.", field_name)

    for fn, raw_v in (rconf.get("inputs") or {}).items():
        if fn in fmap:
            _check_value(raw_v, fn, fmap[fn]["kind"], is_session=False)
    for fn, raw_v in (rconf.get("session_inputs") or {}).items():
        if fn in smap:
            _check_value(raw_v, fn, smap[fn]["kind"], is_session=True)
    for afn in ("target", "expected"):
        raw_av = assertions.get(afn)
        if isinstance(raw_av, str) and "{{" in raw_av:
            _check_value(raw_av, f"assertions.{afn}", "text", is_session=False)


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


def _simulate_scenario_states(
    scn: dict,
    devs: dict[str, dict],
    defs: dict[str, dict],
    state_models: dict[str, dict],
    *,
    profile_cache: dict | None = None,
) -> dict:
    """Simulate independent per-(device, app) UI states, transitions, context memory, and cross-device links."""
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
            # Verification predicates (e.g. is_message_marked_sent) must immediately follow compatible same-app activity without switching away
            if not sess["started"] or sess["active_surface_lost"] or not sess["had_action"]:
                state_status = "incompatible"
                n_errs.append(
                    f"'{node['label']}' checks post-action UI state without an active {app_def['name'] if app_def else app_id} action on this phone."
                )
                # Deterministically find a self-navigating state-changing action on this app via StateGraph/AST metadata
                if app_def:
                    helper = _find_state_changing_helper(app_def, model)
                    if helper:
                        suggestions.append({
                            "target_node_id": nid,
                            "before_node_id": nid,
                            "insert_app_id": app_id,
                            "insert_action_id": helper["id"],
                            "insert_label": helper["label"],
                            "reason": f"Run '{helper['label']}' before checking '{node['label']}'.",
                        })
            elif not sess["had_state_change"]:
                state_status = "prerequisite"
                n_warns.append(f"'{node['label']}' normally verifies a preceding state-changing action (currently only read-only actions preceded it).")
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

        if state_status in {"valid", "unknown"}:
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
    except ValueError:
        exp_scn = scn
    sim = _simulate_scenario_states(exp_scn, devs, defs, state_models)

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
        sel_did = sel["device_id"]
        sel_app = sel["app_id"]

    sel_state_info = sim["node_states"].get(effective_sel_id, {})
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
                if aid != sel_app:
                    status = "incompatible"
                    reason = f"Incompatible direct successor: requires active {app_def['name']} UI state first."
                    helper = _find_state_changing_helper(app_def, model)
                    if helper:
                        suggestion = {"app_id": aid, "action_id": helper["id"], "label": helper["label"]}
                elif sel_state_info.get("effect") != "state_changing" and not cur_sess.get("had_state_change"):
                    status = "prerequisite"
                    reason = "Prerequisite: run a state-changing action on this app before verifying state."
                    helper = _find_state_changing_helper(app_def, model)
                    if helper:
                        suggestion = {"app_id": aid, "action_id": helper["id"], "label": helper["label"]}
                else:
                    status = "compatible"
                    reason = f"Compatible: verifies active {app_def['name']} UI state directly."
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

            tone = {"compatible": "green", "prerequisite": "amber", "unknown": "amber", "incompatible": "grey"}[status]
            act_map[act["id"]] = {
                "status": status,
                "tone": tone,
                "reason": reason,
                "effect": sp.get("effect", "unclassified"),
                "entry_state": req_st,
                "end_state": end_st,
                "auto_navigates": auto_navigates,
                "suggestion": suggestion,
            }
        out_apps[aid] = act_map

    return {
        "selected_node_id": selected_node_id,
        "apps": out_apps,
        "suggestions": [s for s in sim["suggestions"] if s.get("target_node_id") in (child_id_set | {selected_node_id})],
        "device_readiness": dev_readiness,
    }


def classify_blueprints_next(raw: dict, selected_node_id: str) -> dict:
    """Classify every saved blueprint on Lichess-style entry-step semantic compatibility after selected_node_id."""
    import blueprints as bp_mod

    lib = bp_mod.list_books_and_blueprints()
    bps = lib["blueprints"]
    if not selected_node_id:
        return {
            "selected_node_id": "",
            "blueprints": {
                bp["id"]: {
                    "status": "compatible",
                    "tone": "green",
                    "reason": f"Starts cleanly on {bp['name']} ({len(bp.get('steps') or [])} actions).",
                }
                for bp in bps
            },
        }
    action_cls = classify_next_actions(raw, selected_node_id)
    apps_cls = action_cls.get("apps") or {}
    out: dict[str, dict[str, Any]] = {}
    for bp in bps:
        steps = list(bp.get("steps") or [])
        edges = list(bp.get("edges") or [])
        in_set = {e["to"] for e in edges}
        entries = [s for s in steps if s["id"] not in in_set] or (steps[:1] if steps else [])
        statuses = []
        reasons = []
        for est in entries:
            c = (apps_cls.get(est.get("app_id", "")) or {}).get(est.get("action_id", ""))
            if c:
                statuses.append(c["status"])
                reasons.append(c["reason"])
        if "incompatible" in statuses:
            st = "incompatible"
        elif "prerequisite" in statuses:
            st = "prerequisite"
        elif "unknown" in statuses:
            st = "unknown"
        else:
            st = "compatible"
        tone = {"compatible": "green", "prerequisite": "amber", "unknown": "amber", "incompatible": "grey"}[st]
        out[bp["id"]] = {
            "status": st,
            "tone": tone,
            "reason": reasons[0] if reasons else f"Ready to append ({len(steps)} actions).",
        }
    return {"selected_node_id": selected_node_id, "blueprints": out}


def scenario_fingerprint(
    scn: dict,
    devs: dict[str, dict] | None = None,
    defs: dict[str, dict] | None = None,
    *,
    db=None,
    profile_cache: dict | None = None,
    resolved: dict[str, dict] | None = None,
    already_expanded: bool = False,
) -> str:
    """Compute canonical SHA-256 fingerprint covering graph, effective configs, versions, and devices."""
    devs = devs if devs is not None else {d["id"]: d for d in wb.devices()}
    defs = defs if defs is not None else action_catalog.definitions(wb.RESEARCH)
    if not already_expanded:
        try:
            scn = expand_scenario_blueprints(scn)
        except (ValueError, LookupError):
            pass
    if resolved is None:
        pcache = profile_cache if profile_cache is not None else {}
        if db is not None:
            resolved = {
                n["id"]: resolve_node_configuration(n, scn, devs, db=db, defs=defs, profile_cache=pcache)
                for n in scn["nodes"]
            }
        else:
            with wb.transaction() as tmp_db:
                resolved = {
                    n["id"]: resolve_node_configuration(n, scn, devs, db=tmp_db, defs=defs, profile_cache=pcache)
                    for n in scn["nodes"]
                }
    payload = {
        "seed": scn["seed"],
        "defaults": scn.get("defaults", {}),
        "nodes": [
            {
                "id": n["id"], "kind": n["kind"], "app_id": n["app_id"], "action_id": n["action_id"],
                "device_id": n["device_id"], "target_device_id": n["target_device_id"],
                "inputs": resolved[n["id"]]["inputs"],
                "session_inputs": resolved[n["id"]]["session_inputs"],
                "policies": resolved[n["id"]]["policies"],
                **(
                    {"repeat": n["repeat"]}
                    if isinstance(n.get("repeat"), dict)
                    and (int(n["repeat"].get("count") or 1) > 1 or int(n["repeat"].get("delay_ms") or 0) > 0)
                    else {}
                ),
                "assertions": n["assertions"],
                "blueprint_provenance": n.get("blueprint_provenance", {}),
                "app_commit": (defs.get(n["app_id"]) or {}).get("commit", ""),
                "app_version": (defs.get(n["app_id"]) or {}).get("version", ""),
                "device_serial": (devs.get(n["device_id"]) or {}).get("serial", ""),
                "device_epoch": (devs.get(n["device_id"]) or {}).get("active_epoch_id", ""),
                "installed_ver": next(
                    (p.get("app_version", "") for p in ((devs.get(n["device_id"]) or {}).get("packages") or [])
                     if p.get("package") == (defs.get(n["app_id"]) or {}).get("package")),
                    "",
                ),
            }
            for n in sorted(scn["nodes"], key=lambda x: x["id"])
        ],
        "edges": sorted(
            [{"from": e["from"], "to": e["to"], "condition": e["condition"]} for e in scn["edges"]],
            key=lambda x: (x["from"], x["to"]),
        ),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _collect_reviews_for_run_ids(run_ids: list[str]) -> tuple[dict[str, int], str, str, dict[str, str]]:
    """Tally deduplicated practitioner review outcomes and return per-run-id outcomes."""
    counts = {
        "confirmed": 0,
        "contradicted": 0,
        "inconclusive": 0,
        "awaiting_review": 0,
        "independently_verified": 0,
    }
    per_run: dict[str, str] = {}
    seen: set[str] = set()
    for raw in run_ids:
        rid = str(raw or "").strip()
        if not rid or rid in seen:
            continue
        seen.add(rid)
        try:
            run_obj = wb.get_run(rid)
        except LookupError:
            continue
        case_rows = list(run_obj.get("case_rows") or [])
        case_row = case_rows[0] if case_rows else None
        is_ind_ver = bool(case_row and (case_row.get("independent_corroboration") or {}).get("corroborated"))
        if is_ind_ver:
            counts["independently_verified"] += 1
        pract = case_row.get("operator_review") if case_row else None
        if isinstance(pract, dict):
            vo = str(pract.get("verification_outcome") or "")
            if vo in {"confirmed", "contradicted", "inconclusive"}:
                counts[vo] += 1
                per_run[rid] = "independently_verified" if (vo == "confirmed" and is_ind_ver) else vo
        elif bool(run_obj.get("operator_review_available")) and case_row and case_row.get("verification_subject_sha256"):
            counts["awaiting_review"] += 1
            per_run[rid] = "independently_verified" if is_ind_ver else "awaiting_review"
        elif is_ind_ver:
            per_run[rid] = "independently_verified"

    if counts["contradicted"] > 0:
        return counts, "contradicted", f"{counts['contradicted']} step(s) rejected by practitioner review", per_run
    if counts["inconclusive"] > 0:
        return counts, "inconclusive", f"{counts['inconclusive']} step(s) marked inconclusive by practitioner review", per_run
    if counts["awaiting_review"] > 0:
        return counts, "awaiting_review", f"{counts['awaiting_review']} step(s) awaiting practitioner review", per_run
    if counts["independently_verified"] > 0 and counts["confirmed"] == 0:
        return counts, "independently_verified", f"{counts['independently_verified']} step(s) independently verified", per_run
    if counts["confirmed"] > 0:
        return counts, "confirmed", f"{counts['confirmed']} step(s) practitioner confirmed", per_run
    return counts, "not_applicable", "No practitioner review records attached", per_run


def _aggregate_reviews_for_run_ids(run_ids: list[str]) -> tuple[dict[str, int], str, str]:
    """Tally deduplicated practitioner review outcomes and independent verification across run IDs."""
    counts, status, summary, _per_run = _collect_reviews_for_run_ids(run_ids)
    return counts, status, summary


def _summarize_node_review_outcomes(nid_to_rids: dict[str, list[str]], per_run: dict[str, str]) -> dict[str, str]:
    """Resolve the highest-severity practitioner/verification outcome per node ID."""
    rank = {"contradicted": 5, "inconclusive": 4, "awaiting_review": 3, "independently_verified": 2, "confirmed": 1}
    out: dict[str, str] = {}
    for nid, rids in nid_to_rids.items():
        best = ""
        best_r = 0
        for rid in rids:
            st = per_run.get(rid, "")
            r = rank.get(st, 0)
            if r > best_r:
                best = st
                best_r = r
        if best:
            out[nid] = best
    return out


def _reconcile_verification_status(
    run_state: str,
    review_status: str,
    review_counts: dict[str, int],
    *,
    stale: bool = False,
) -> str:
    """Reconcile runner execution state with practitioner review & independent verification."""
    if stale:
        return "stale_test"
    if review_status == "contradicted" or int(review_counts.get("contradicted") or 0) > 0:
        return "rejected"
    if run_state == "failed":
        return "failed"
    if (
        run_state in {"completed_with_review", "running", "cancelling", "cancelled", "paused", "aborted", "needs_review"}
        or review_status == "inconclusive"
        or int(review_counts.get("inconclusive") or 0) > 0
    ):
        return "needs_review"
    if run_state in {"completed", "passed"}:
        if review_status == "independently_verified" and int(review_counts.get("awaiting_review") or 0) == 0:
            return "verified_passed"
        if review_status == "confirmed" and int(review_counts.get("awaiting_review") or 0) == 0:
            return "confirmed_passed"
        if review_status == "awaiting_review" or int(review_counts.get("awaiting_review") or 0) > 0:
            return "returned_unconfirmed"
        return "checks_passed"
    return "untested"


def latest_test_for_scenario(scenario_id: str, current_fingerprint: str = "", *, db=None) -> dict | None:
    """Return the latest physical scenario test record with automatic material-change staleness flag."""
    if not scenario_id:
        return None
    if db is not None:
        row = db.execute(
            "SELECT * FROM scenario_tests WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (scenario_id,),
        ).fetchone()
    else:
        with wb.transaction() as tmp_db:
            row = tmp_db.execute(
                "SELECT * FROM scenario_tests WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (scenario_id,),
            ).fetchone()
    if not row:
        return None
    item = dict(row)
    item["confirmed_real_artifacts"] = bool(item.pop("confirmed_real_artifacts", 0))
    item["step_plan"] = json.loads(item.pop("step_plan_json", "[]") or "[]")
    item["step_results"] = json.loads(item.pop("step_results_json", "[]") or "[]")
    item["observed_states"] = json.loads(item.pop("observed_states_json", "{}") or "{}")
    item["device_snapshots"] = json.loads(item.pop("device_snapshots_json", "{}") or "{}")
    item["stale"] = bool(current_fingerprint and item["fingerprint"] != current_fingerprint)
    run_ids = [str(r.get("run_id") or "") for r in item["step_results"] if isinstance(r, dict) and r.get("run_id")]
    rev_counts, rev_status, rev_summary = _aggregate_reviews_for_run_ids(run_ids)
    item["review_counts"] = rev_counts
    item["review_status"] = rev_status
    item["review_summary"] = rev_summary
    item["verification_status"] = _reconcile_verification_status(
        str(item.get("status") or ""), rev_status, rev_counts, stale=item["stale"],
    )
    return item


def latest_execution_for_scenario(scenario_id: str, current_fingerprint: str = "", *, db=None) -> dict | None:
    """Return latest execution summary across complete/repeat/selected/step runs, reconciled with reviews."""
    if not scenario_id:
        return None
    if db is not None:
        r_row = db.execute(
            "SELECT * FROM scenario_runs WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
            (scenario_id,),
        ).fetchone()
        r_node_rows = (
            db.execute(
                "SELECT node_id, state, run_id FROM scenario_node_runs WHERE scenario_run_id = ?",
                (r_row["id"],),
            ).fetchall()
            if r_row else []
        )
        t_item = latest_test_for_scenario(scenario_id, current_fingerprint=current_fingerprint, db=db)
    else:
        with wb.transaction() as tmp_db:
            r_row = tmp_db.execute(
                "SELECT * FROM scenario_runs WHERE scenario_id = ? ORDER BY started_at DESC, rowid DESC LIMIT 1",
                (scenario_id,),
            ).fetchone()
            r_node_rows = (
                tmp_db.execute(
                    "SELECT node_id, state, run_id FROM scenario_node_runs WHERE scenario_run_id = ?",
                    (r_row["id"],),
                ).fetchall()
                if r_row else []
            )
            t_item = latest_test_for_scenario(scenario_id, current_fingerprint=current_fingerprint, db=tmp_db)

    candidates: list[dict] = []
    if t_item:
        steps = t_item.get("step_results") or []
        statuses = {s.get("status") for s in steps}
        t_rids = [str(s.get("run_id") or "") for s in steps if isinstance(s, dict) and s.get("run_id")]
        t_nid_rids = {
            str(s.get("node_id")): [str(s.get("run_id"))]
            for s in steps if isinstance(s, dict) and s.get("node_id") and s.get("run_id")
        }
        rev_counts, rev_status, rev_summary, per_run = _collect_reviews_for_run_ids(t_rids)
        node_review_outcomes = _summarize_node_review_outcomes(t_nid_rids, per_run)
        v_st = _reconcile_verification_status(
            "failed" if t_item["status"] == "failed" else (
                "completed_with_review" if ("inconclusive" in statuses or t_item["status"] != "passed") else "passed"
            ),
            rev_status,
            rev_counts,
            stale=bool(t_item.get("stale")),
        )
        node_states = {
            str(s.get("node_id")): str(s.get("status") or "")
            for s in steps
            if isinstance(s, dict) and s.get("node_id")
        }
        candidates.append({
            **t_item,
            "kind": "step",
            "state": t_item["status"],
            "verification_status": v_st,
            "review_status": rev_status,
            "review_counts": rev_counts,
            "review_summary": rev_summary,
            "node_states": node_states,
            "node_review_outcomes": node_review_outcomes,
            "timestamp": t_item.get("started_at", ""),
        })
    if r_row:
        fit = json.loads(r_row["fitness_json"] or "{}")
        val = json.loads(r_row["validation_json"] or "{}")
        fp_run = str(fit.get("fingerprint") or val.get("fingerprint") or "")
        stale = bool(current_fingerprint and fp_run and fp_run != current_fingerprint)
        st = r_row["state"]
        rids: list[str] = [str(x or "") for x in json.loads(r_row["run_ids_json"] or "[]")]
        nid_to_rids: dict[str, list[str]] = {}
        for nr in r_node_rows:
            if nr["node_id"] and nr["run_id"]:
                nid_to_rids.setdefault(str(nr["node_id"]), []).append(str(nr["run_id"]))
        for att in fit.get("attempt_history") or []:
            if isinstance(att, dict) and att.get("run_id"):
                rid_s = str(att["run_id"])
                rids.append(rid_s)
                if att.get("node_id"):
                    nid_to_rids.setdefault(str(att["node_id"]), []).append(rid_s)
        for rep_nid, rep_entries in (fit.get("node_repetition_outcomes") or {}).items():
            if isinstance(rep_entries, list):
                for rep in rep_entries:
                    if isinstance(rep, dict) and rep.get("run_id"):
                        rid_s = str(rep["run_id"])
                        rids.append(rid_s)
                        nid_to_rids.setdefault(str(rep_nid), []).append(rid_s)
        rev_counts, rev_status, rev_summary, per_run = _collect_reviews_for_run_ids(rids)
        node_review_outcomes = _summarize_node_review_outcomes(nid_to_rids, per_run)
        v_st = _reconcile_verification_status(st, rev_status, rev_counts, stale=stale)
        node_states = {str(nr["node_id"]): str(nr["state"] or "") for nr in r_node_rows}
        candidates.append({
            "id": r_row["id"],
            "scenario_id": r_row["scenario_id"],
            "scenario_revision": r_row["scenario_revision"],
            "mode": fit.get("execution_mode", "complete"),
            "status": "passed" if st == "completed" else ("failed" if st == "failed" else st),
            "state": st,
            "summary": r_row["summary"],
            "stale": stale,
            "fingerprint": fp_run,
            "verification_status": v_st,
            "review_status": rev_status,
            "review_counts": rev_counts,
            "review_summary": rev_summary,
            "node_states": node_states,
            "node_review_outcomes": node_review_outcomes,
            "timestamp": r_row["started_at"],
        })
    if not candidates:
        return None
    candidates.sort(key=lambda c: (c.get("timestamp", ""), 1 if c.get("kind") != "step" else 0), reverse=True)
    return candidates[0]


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
                    pkind = str(pdef.get("kind") or "text")
                    p_choices = pdef.get("choices") or []
                    p_min = pdef.get("minimum")
                    p_max = pdef.get("maximum")
                    val_err = ""
                    if pkind == "choice" or p_choices:
                        allowed = [
                            str(c["value"]) if isinstance(c, dict) else str(c)
                            for c in p_choices
                            if (isinstance(c, dict) and c.get("value") is not None and str(c["value"]) != "")
                            or (isinstance(c, str) and c.strip())
                        ]
                        if allowed and raw_pval not in allowed:
                            val_err = f"Parameter '{plabel}' must be one of: {', '.join(allowed)}."
                    elif pkind in {"integer", "number"}:
                        wording = "a whole number" if pkind == "integer" else "a number"
                        try:
                            parsed_num = json.loads(raw_pval, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("non-finite")))
                        except (ValueError, TypeError):
                            val_err = f"Parameter '{plabel}' must be {wording}."
                        else:
                            if pkind == "integer" and type(parsed_num) is not int:
                                val_err = f"Parameter '{plabel}' must be {wording}."
                            elif pkind == "number" and type(parsed_num) not in {int, float}:
                                val_err = f"Parameter '{plabel}' must be {wording}."
                            else:
                                if p_min is not None and p_max is not None:
                                    if parsed_num < p_min or parsed_num > p_max:
                                        val_err = f"Parameter '{plabel}' must be between {p_min} and {p_max}."
                                elif p_min is not None:
                                    if parsed_num < p_min:
                                        val_err = f"Parameter '{plabel}' must be at least {p_min}."
                                elif p_max is not None:
                                    if parsed_num > p_max:
                                        val_err = f"Parameter '{plabel}' must be at most {p_max}."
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


def validate_scenario(raw: dict, *, require_live_devices: bool = False, allow_version_drift: bool = False) -> dict:
    """Perform 3-layer static validation: semantic compatibility, configuration completeness, and operational readiness."""
    scn = normalize_scenario(raw)
    defs = action_catalog.definitions(wb.RESEARCH)
    state_models = action_catalog.app_state_models(wb.RESEARCH)
    devs = {d["id"]: d for d in wb.devices()}

    sem_errors: list[dict[str, Any]] = []
    sem_warnings: list[dict[str, Any]] = []
    cfg_errors: list[dict[str, Any]] = []
    cfg_warnings: list[dict[str, Any]] = []
    op_errors: list[dict[str, Any]] = []
    op_warnings: list[dict[str, Any]] = []

    node_issues: dict[str, list[str]] = {n["id"]: [] for n in scn["nodes"]}
    node_fixes: dict[str, dict[str, Any]] = {}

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
                "operational": {"valid": True, "ready": True, "appium_ready": True, "status": "ready", "errors": [], "warnings": [], "devices": []},
            },
            "execution_plan": [],
            "node_issues": node_issues,
            "node_fixes": node_fixes,
            "node_states": {},
            "suggestions": [],
            "resolved_configs": {},
            "blueprint_updates": {},
            "blueprint_step_states": {},
            "fingerprint": "",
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

    exp_issues: dict[str, list[str]] = {n["id"]: [] for n in eval_scn["nodes"]}
    exp_fixes: dict[str, dict[str, Any]] = {}
    exp_badges: dict[str, str] = {}
    device_usage: dict[str, list[dict]] = {}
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

        app_def = defs.get(node["app_id"])
        if not app_def:
            msg = f"Application '{node['app_id']}' is not in the local PUMA integration registry."
            exp_issues[nid].append(msg)
            node_issues[vis_nid].append(msg)
            fix = {"kind": "manage_apps", "label": "Open Integrations"}
            node_fixes.setdefault(vis_nid, fix)
            sem_errors.append({"node_id": vis_nid, "message": f"{node['label']}: {msg}", "fix": fix})
            continue
        if node["action_id"] == "manual_checkpoint":
            did = node["device_id"]
            if did and did in devs:
                device_usage.setdefault(did, []).append(node)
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
                    auth_fix = {"kind": "authorize_writes", "node_id": vis_nid, "device_id": did, "app_id": app_def["id"], "label": "Authorize writes"}
                    node_fixes.setdefault(vis_nid, auth_fix)
                    exp_fixes.setdefault(nid, auth_fix)
                    exp_badges.setdefault(nid, "Auth writes")
                    raise ValueError(f"{app_def['name']} requires 'writes_authorized = true' in account profile or scenario defaults.")
            if session_fields or resolved_session:
                action_catalog.validate_session({**app_def, "session_fields": session_fields}, resolved_session, allow_vars=True)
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
    _op_rank = {"ios_host": 6, "offline": 5, "missing_app": 4, "version_drift": 3, "appium_down": 2, "unscanned": 1, "ready": 0}

    def _mark_node_op(target_nid: str, status: str, msg: str, fix_obj: dict | None = None) -> None:
        cur = node_op_status.get(target_nid, "ready")
        if _op_rank.get(status, 0) > _op_rank.get(cur, 0):
            node_op_status[target_nid] = status
        if msg and msg not in node_op_issues.setdefault(target_nid, []):
            node_op_issues[target_nid].append(msg)
        if fix_obj:
            node_op_fixes.setdefault(target_nid, fix_obj)

    for did, used_nodes in device_usage.items():
        dev = devs[did]
        online = dev.get("state") == "device"
        op_device_summaries.append({
            "device_id": did,
            "alias": dev["alias"],
            "online": online,
            "state": dev.get("state", "offline"),
            "node_count": len(used_nodes),
        })
        if not online:
            msg = f"Phone '{dev['alias']}' is {dev.get('state', 'offline')} (used by {len(used_nodes)} action{'s' if len(used_nodes) != 1 else ''})."
            fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Discover ADB"}
            item = {"node_id": "", "device_id": did, "message": msg, "fix": fix_obj}
            (op_errors if require_live_devices else op_warnings).append(item)
            for u in used_nodes:
                _mark_node_op(u["id"], "offline", msg, fix_obj)

    if require_live_devices and device_usage:
        target_devs = {did: devs[did] for did in device_usage if did in devs}
        pending_ids = _pending_reconciliations_for_devices(target_devs)
        for did in sorted(pending_ids):
            dev = target_devs[did]
            msg = f"Phone '{dev['alias']}' has unresolved identity ambiguity. Reconcile before execution."
            fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Reconcile identity"}
            op_errors.append({"node_id": "", "device_id": did, "message": msg, "fix": fix_obj})
        origins = {did: _derive_device_origin(dev) for did, dev in target_devs.items()}
        for did, orig in origins.items():
            if orig == "unknown":
                dev = target_devs[did]
                msg = (
                    f"Phone '{dev['alias']}' has unknown origin provenance. "
                    "Physical execution requires live hardware discovery or explicit synthetic registration."
                )
                fix_obj = {"kind": "discover_devices", "device_id": did, "label": "Verify via discovery"}
                op_errors.append({"node_id": "", "device_id": did, "message": msg, "fix": fix_obj})
        if "synthetic" in origins.values() and any(o != "synthetic" for o in origins.values()):
            op_errors.append({
                "node_id": "",
                "message": "Mixed synthetic and physical execution is not permitted within one workflow.",
                "fix": {"kind": "discover_devices", "label": "Align device origins"},
            })
        elif origins and set(origins.values()) == {"synthetic"} and get_simulation_executor() is None:
            op_errors.append({
                "node_id": "",
                "message": "Synthetic fixture execution requires an explicitly configured deterministic simulation executor; physical runner dispatch is blocked.",
                "fix": {"kind": "discover_devices", "label": "Connect physical phone"},
            })

    for (did, aid), info in device_app_usage.items():
        dev = info["device"]
        app_def = info["app_def"]
        pkgs = dev.get("packages") or []
        if not pkgs:
            msg = f"No package scan on '{dev['alias']}' to verify {app_def['name']}."
            fix_obj = {"kind": "manage_apps", "device_id": did, "app_id": aid, "label": "Inspect phone apps"}
            op_warnings.append({"node_id": "", "device_id": did, "app_id": aid, "message": msg, "fix": fix_obj})
            for u_nid in info["node_ids"]:
                _mark_node_op(u_nid, "unscanned", msg, fix_obj)
            continue
        inst = next((p for p in pkgs if p.get("package") == app_def["package"]), None)
        if not inst:
            msg = f"{app_def['name']} ({app_def['package']}) not observed on '{dev['alias']}' ({len(info['node_ids'])} action{'s' if len(info['node_ids']) != 1 else ''})."
            fix_obj = {"kind": "manage_apps", "device_id": did, "app_id": aid, "label": "Check apps / switch phone"}
            (op_errors if require_live_devices else op_warnings).append({
                "node_id": "", "device_id": did, "app_id": aid, "message": msg, "fix": fix_obj,
            })
            for u_nid in info["node_ids"]:
                _mark_node_op(u_nid, "missing_app", msg, fix_obj)
        elif inst.get("app_version") and inst["app_version"] != app_def["version"] and (require_live_devices or allow_version_drift or info["require_app_version"]):
            msg = f"Version drift on '{dev['alias']}' for {app_def['name']}: installed {inst['app_version']}, PUMA pins {app_def['version']}."
            fix_obj = {"kind": "repair_commission", "device_id": did, "app_id": aid, "label": "Check version drift"}
            target = op_warnings if allow_version_drift else (op_errors if require_live_devices else op_warnings)
            target.append({
                "node_id": "", "device_id": did, "app_id": aid, "message": msg, "fix": fix_obj, "code": "version_drift",
            })
            for u_nid in info["node_ids"]:
                _mark_node_op(u_nid, "version_drift", msg, fix_obj)

    ios_nodes = [
        n for n in eval_scn["nodes"]
        if n.get("kind") == "action" and (defs.get(n.get("app_id") or "") or {}).get("platform") == "ios"
    ]
    if ios_nodes:
        msg_ios = action_catalog.IOS_HOST_MESSAGE
        fix_ios = {"kind": "focus_inventory", "label": "iOS environment unavailable"}
        (op_errors if require_live_devices else op_warnings).append({"node_id": "", "message": msg_ios, "fix": fix_ios})
        for n in ios_nodes:
            note = (defs.get(n.get("app_id") or "") or {}).get("device_note") or ""
            detail = f"{msg_ios} {note}".strip()
            _mark_node_op(n["id"], "ios_host", detail, fix_ios)

    appium_ok = wb.appium_ready()
    if not appium_ok:
        msg_ap = f"Appium UiAutomator2 server not reachable at {wb.APPIUM}."
        fix_ap = {"kind": "recheck_appium", "label": "Retry Appium check"}
        (op_errors if require_live_devices else op_warnings).append({"node_id": "", "message": msg_ap, "fix": fix_ap})
        for n in eval_scn["nodes"]:
            if n.get("kind") == "action" and (defs.get(n.get("app_id") or "") or {}).get("platform") != "ios":
                _mark_node_op(n["id"], "appium_down", msg_ap, fix_ap)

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
        "ios_host": "iOS environment unavailable",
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
    op_ready = (
        len(op_errors) == 0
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

    return {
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
            },
        },
        "execution_plan": waves,
        "node_issues": node_issues,
        "node_fixes": node_fixes,
        "node_states": node_states,
        "suggestions": suggestions,
        "resolved_configs": resolved_configs,
        "blueprint_updates": bp_updates,
        "blueprint_step_states": blueprint_step_states,
        "fingerprint": fp,
        "test_status": test_status,
        "execution_status": exec_status,
        "verification_status": verif_status,
        "latest_test": latest_test,
        "latest_execution": latest_exec,
    }


def compile_node_config(node: dict, scenario: dict, device_map: dict[str, dict], seq: int, *,
                        runtime_outputs: dict[str, Any] | None = None,
                        runtime_states: dict[str, str] | None = None,
                        strict_runtime: bool = False) -> dict:
    """Compile a single scenario node (applying 5-layer configuration inheritance & Magic Variables) into action_runner config."""
    defs = action_catalog.definitions(wb.RESEARCH)
    app_def = defs.get(node["app_id"])
    if not app_def:
        raise ValueError(f"Unsupported application '{node['app_id']}'.")
    rng = random.Random(int(scenario.get("seed") or 1) + seq)
    profile_cache: dict = {}
    rconf = resolve_node_configuration(node, scenario, device_map, defs=defs, profile_cache=profile_cache)
    bindings = dict(rconf["bindings"])
    bindings["run.id"] = f"SC-{scenario['id'][:8]}-{seq}"

    sim_states = _simulate_scenario_states(
        scenario, device_map, defs, action_catalog.app_state_models(wb.RESEARCH), profile_cache=profile_cache,
    )["node_states"]
    raw_inputs = dict(rconf["inputs"])
    for ctx_k, ctx_v in ((sim_states.get(node["id"]) or {}).get("inherited_context") or {}).items():
        if not str(raw_inputs.get(ctx_k) or "").strip():
            raw_inputs[ctx_k] = str(ctx_v)

    # Resolve strictly validated upstream node output variables when executing
    node_map = {n["id"]: n for n in scenario.get("nodes", [])}
    act_def = next((a for a in app_def["actions"] if a["id"] == node["action_id"]), None)
    uses_node_var = False
    asr_cfg = node.get("assertions") or {}
    peer_cache: dict[str, dict[str, Any]] | None = None
    for fname, raw_v in [*raw_inputs.items(), *rconf["session_inputs"].items(), ("assertion.target", asr_cfg.get("target", ""))]:
        if not isinstance(raw_v, str):
            continue
        for tok in action_catalog.extract_template_vars(raw_v):
            parsed_peer = action_catalog.parse_peer_device_var(tok)
            if parsed_peer:
                peer_did = parsed_peer["device_id"]
                peer_fld = parsed_peer["field"]
                peer_dev = device_map.get(peer_did)
                if not peer_dev:
                    raise ValueError(f"Unknown peer device '{peer_did}' referenced in '{{{{{tok}}}}}'.")
                if peer_cache is None or peer_did not in peer_cache:
                    with wb.transaction() as tmp_db:
                        peer_cache = (peer_cache or {}) | _peer_device_bindings(tmp_db, {peer_did: peer_dev}, app_def, profile_cache=profile_cache)
                pval = str((peer_cache.get(peer_did) or {}).get("fields", {}).get(peer_fld) or "").strip()
                if not pval and strict_runtime:
                    raise ValueError(f"Peer variable '{{{{{tok}}}}}' is empty for device '{peer_dev.get('alias', peer_did)}'.")
                if pval:
                    bindings[tok] = pval
                continue
            parsed = action_catalog.parse_node_output_var(tok)
            if not parsed:
                continue
            uses_node_var = True
            src_id = parsed["source_node_id"]
            subfield = parsed["field"]
            src_node = node_map.get(src_id)
            if not src_node:
                raise ValueError(f"Missing or deleted source node '{src_id}' referenced by '{{{{{tok}}}}}'.")
            src_app = defs.get(src_node["app_id"], {})
            src_act = next((a for a in src_app.get("actions", []) if a["id"] == src_node["action_id"]), None)
            src_out = (src_act or {}).get("output") or action_catalog.action_output_spec(src_act or {})
            if fname != "assertion.target" and action_catalog.is_file_like_field(fname) and src_out.get("device_local_file"):
                if node.get("device_id") and src_node.get("device_id") and node["device_id"] != src_node["device_id"]:
                    raise ValueError(f"Cross-device file reference blocked for '{{{{{tok}}}}}'.")
            if strict_runtime:
                if runtime_states is not None and runtime_states.get(src_id) != "passed":
                    raise ValueError(f"Upstream action '{src_node['label']}' ended with status '{runtime_states.get(src_id)}'; output for '{{{{{tok}}}}}' is unavailable.")
                if runtime_outputs is None or src_id not in runtime_outputs or runtime_outputs[src_id] is None:
                    raise ValueError(f"Upstream action '{src_node['label']}' produced no return value for '{{{{{tok}}}}}' (execution will not substitute a fallback).")
                val = runtime_outputs[src_id]
                if subfield:
                    cur = val
                    for part in subfield.split("."):
                        if not isinstance(cur, dict) or part not in cur or cur[part] is None:
                            cur = None
                            break
                        cur = cur[part]
                    if cur is None:
                        raise ValueError(f"Field '.{subfield}' missing in runtime output of '{src_node['label']}' for '{{{{{tok}}}}}'.")
                    val = cur
                bindings[tok] = action_catalog.serialize_runtime_output(val)

    trace_bindings: dict[str, dict] = {}
    resolved_inputs = {
        k: str(_resolve_seeded_value(v, rng, bindings, seq, strict=strict_runtime, trace=trace_bindings))
        for k, v in raw_inputs.items()
    }
    resolved_session = {
        k: str(_resolve_seeded_value(v, rng, bindings, seq, strict=strict_runtime, trace=trace_bindings))
        for k, v in rconf["session_inputs"].items()
    }
    dev_obj = device_map.get(node.get("device_id", "")) or {}
    dev_origin = _derive_device_origin(dev_obj)
    exec_channel = "synthetic" if dev_origin == "synthetic" else "physical"
    installed_pkg = next(
        (p for p in (dev_obj.get("packages") or []) if p.get("package") == app_def.get("package")),
        {},
    )
    prof = rconf.get("profile") or {}
    acct_ctx = rconf.get("account_context") or {}
    config_snapshot = {
        "device_id": node.get("device_id", ""),
        "device_alias": str(dev_obj.get("alias") or ""),
        "device_origin": dev_origin,
        "is_synthetic": dev_origin == "synthetic",
        "execution_channel": exec_channel,
        "device_profile_revision": int(prof.get("device_profile_revision") or acct_ctx.get("device_profile_revision") or 1),
        "assigned_persona": (
            {"id": str(acct_ctx.get("persona_id") or ""), "name": str(acct_ctx.get("persona_name") or "")}
            if acct_ctx.get("persona_name")
            else None
        ),
        "configured_account": {
            "account_id": str(acct_ctx.get("account_id") or ""),
            "display": str(acct_ctx.get("account_display") or ""),
            "identifier": str(acct_ctx.get("account_identifier") or ""),
            "status": str(acct_ctx.get("account_status") or "not_configured"),
            "is_login_confirmed": bool(acct_ctx.get("is_login_confirmed")),
            "non_auth_notice": str(acct_ctx.get("non_auth_notice") or ""),
        },
        "effective_inputs": dict(resolved_inputs),
        "parameter_sources": copy.deepcopy(rconf.get("sources") or {}),
        "app_id": node.get("app_id", ""),
        "app_package": str(app_def.get("package") or ""),
        "app_version_installed": str(installed_pkg.get("app_version") or ""),
        "integration_revision": str(app_def.get("commit") or ""),
        "captured_at": wb.now(),
    }
    provenance_payload = {
        "node_id": node["id"],
        "scenario_seed": int(scenario.get("seed") or 1),
        "seq": seq,
        "device_origin": dev_origin,
        "is_synthetic": dev_origin == "synthetic",
        "execution_channel": exec_channel,
        "raw_inputs": raw_inputs,
        "resolved_inputs": resolved_inputs,
        "bindings_used": trace_bindings,
        "configuration_snapshot": config_snapshot,
    }
    if node.get("blueprint_provenance"):
        provenance_payload["blueprint"] = node["blueprint_provenance"]
    provenance = _redact_provenance(provenance_payload)
    provenance["intended_activity"] = _build_intended_activity(
        app_def,
        act_def,
        provenance,
        session_inputs=resolved_session,
        scenario_revision=scenario.get("revision", 1),
        blueprint_provenance=node.get("blueprint_provenance"),
    )
    assert_bindings = dict(bindings) | {
        k: str(v["value"]) for k, v in trace_bindings.items() if isinstance(v, dict) and "value" in v
    }
    resolved_assert_target = str(_resolve_seeded_value(
        node["assertions"]["target"], rng, assert_bindings, seq, strict=strict_runtime
    ))
    resolved_assert_expected = str(_resolve_seeded_value(
        node["assertions"]["expected"], rng, assert_bindings, seq, strict=False
    ))
    policies = rconf["policies"]
    allow_static_node_vars = uses_node_var and not strict_runtime
    steps = action_catalog.validate_steps(app_def, [{
        "action": node["action_id"],
        "inputs": resolved_inputs,
        "expected": resolved_assert_expected,
        "check": node["assertions"]["check"],
        "target": resolved_assert_target,
        "screenshot": policies["capture_screenshot"],
    }], allow_vars=allow_static_node_vars)
    session_fields = action_catalog.session_fields_for_action(app_def, node["action_id"])
    sess = action_catalog.validate_session({**app_def, "session_fields": session_fields}, resolved_session,
                                           allow_vars=allow_static_node_vars)
    runner_meta = {k: v for k, v in app_def.items() if k not in {"actions", "session_fields"}}
    sim_entry = sim_states.get(node["id"]) or {}
    prof = rconf.get("profile") or {}
    auth_ref = str((prof.get("session_defaults") or {}).get("authorisation_ref") or prof.get("authorisation_ref") or "")
    import interruption_registry
    reg = interruption_registry.load_registry()
    return runner_meta | {
        "steps": steps,
        "revision": scenario.get("revision", 1),
        "session": sess["session"],
        "research": str(wb.RESEARCH),
        "workbench_dir": str(wb.PROJECT),
        "journal_root": str(wb.DATA / "runner-journals"),
        "appium": wb.APPIUM,
        "policies": policies,
        "repeat": dict(node.get("repeat") or {"count": 1, "delay_ms": 0}),
        "provenance": provenance,
        "blueprint_provenance": node.get("blueprint_provenance"),
        "device_id": node.get("device_id", ""),
        "device_origin": dev_origin,
        "is_synthetic": dev_origin == "synthetic",
        "execution_channel": exec_channel,
        "account_id": prof.get("account_login", ""),
        "authorisation_ref": auth_ref,
        "predicted_entry_state": sim_entry.get("entry_state", ""),
        "predicted_end_state": sim_entry.get("end_state", ""),
        "interruption_registry_snapshot": {
            "registry_version": reg.get("registry_version", 1),
            "rules": reg.get("rules", []),
        },
    }


def compile_scenario_to_python(scenario_id: str) -> str:
    """Compile a scenario into a standalone reproducible multi-device Python runner script."""
    scn = expand_scenario_blueprints(get_scenario(scenario_id))
    devs = {d["id"]: d for d in wb.devices()}
    waves, cycle_nodes = _topological_waves(scn["nodes"], scn["edges"])
    if cycle_nodes:
        raise ValueError("Cannot export cyclic scenario without resolving cycle.")
    node_map = {n["id"]: n for n in scn["nodes"]}
    compiled_nodes = {}
    for seq, node in enumerate(scn["nodes"], 1):
        if node["kind"] == "action":
            compiled_nodes[node["id"]] = {
                "device_id": node["device_id"],
                "serial_hint": devs.get(node["device_id"], {}).get("serial", ""),
                "repeat": dict(node.get("repeat") or {"count": 1, "delay_ms": 0}),
                "config": compile_node_config(node, scn, devs, seq),
            }
    runner_src = (wb.PROJECT / "action_runner.py").read_text(encoding="utf-8")
    bundle = {
        "scenario_id": scn["id"],
        "name": scn["name"],
        "seed": scn["seed"],
        "waves": waves,
        "edges": scn["edges"],
        "nodes": compiled_nodes,
    }
    return "\n".join([
        '"""Compiled reproducible PUMA Infinite Canvas scenario script."""',
        "import json",
        "import sys",
        "",
        runner_src,
        "",
        "SCENARIO_BUNDLE = json.loads(" + repr(json.dumps(bundle, ensure_ascii=False)) + ")",
        "",
        "if __name__ == '__main__':",
        "    if '--validate' in sys.argv:",
        "        base_path = list(sys.path)",
        "        for nid, entry in SCENARIO_BUNDLE['nodes'].items():",
        "            for mod in [m for m in list(sys.modules) if m == 'puma' or m.startswith('puma.')]:",
        "                sys.modules.pop(mod, None)",
        "            sys.path[:] = list(base_path)",
        "            print(f'Validating node {nid}...')",
        "            rc = main(entry['config'])",
        "            if rc != 0:",
        "                raise SystemExit(rc)",
        "        raise SystemExit(0)",
        "    print('Run via PUMA Canvas scenario engine or pass --validate for offline signature check.')",
        "",
    ])


@dataclass
class _RunnerCompletion:
    exit_code: int
    output: str
    termination_reason: str = ""

    def __iter__(self):
        # The compatibility batch and synthetic executors share the original two-value contract.
        return iter((self.exit_code, self.output))


def _default_node_executor(config: dict, serial: str, output_dir: Path, timeout_s: int,
                           cancel_event: threading.Event) -> _RunnerCompletion:
    """Execute one compiled node config via action_runner.py inside puma .venv."""
    # Final physical dispatch containment boundary: refuse synthetic, unknown, or ambiguous targets BEFORE subprocess.Popen.
    prov = config.get("provenance") if isinstance(config.get("provenance"), dict) else {}
    snap = prov.get("configuration_snapshot") if isinstance(prov.get("configuration_snapshot"), dict) else {}
    channels = {
        str(obj.get("execution_channel") or "").strip().lower()
        for obj in (config, prov, snap)
        if obj.get("execution_channel") is not None
    }
    origins = {
        str(obj.get("device_origin") or "").strip().lower()
        for obj in (config, prov, snap)
        if obj.get("device_origin") is not None
    }
    if "synthetic" in channels or any(bool(obj.get("is_synthetic")) for obj in (config, prov, snap)):
        raise PermissionError("Physical runner dispatch blocked: synthetic fixtures cannot invoke action_runner.py.")
    if str(serial or "").strip().upper().startswith("SYNTH"):
        raise PermissionError("Physical runner dispatch blocked: synthetic serial cannot invoke action_runner.py.")
    if origins & {"synthetic", "unknown"}:
        bad = sorted(origins & {"synthetic", "unknown"})[0]
        raise PermissionError(f"Physical runner dispatch blocked: ineligible device origin '{bad}'.")
    target_did = str(config.get("device_id") or snap.get("device_id") or "").strip()
    live_devs = wb.devices()
    live_by_id = {d["id"]: d for d in live_devs}
    matched_devs = [
        d for d in live_devs
        if (target_did and d["id"] == target_did) or (serial and d.get("serial") == serial)
    ]
    for matched in matched_devs:
        if _derive_device_origin(matched) != "physical":
            raise PermissionError(
                f"Physical runner dispatch blocked for non-physical device '{matched.get('alias', matched['id'])}'."
            )
    if target_did in live_by_id and _pending_reconciliations_for_devices({target_did: live_by_id[target_did]}):
        raise PermissionError("Physical runner dispatch blocked: target device has unresolved identity ambiguity.")
    if serial:
        try:
            with wb.transaction() as db:
                pend = db.execute(
                    "SELECT 1 FROM device_reconciliations WHERE status = 'pending' AND candidate_serial = ? LIMIT 1",
                    (serial,),
                ).fetchone()
            if pend:
                raise PermissionError(f"Physical runner dispatch blocked: pending reconciliation for serial '{serial}'.")
        except (OSError, sqlite3.Error):
            pass

    output_dir.mkdir(parents=True, exist_ok=True)
    script = output_dir / "node_runner.py"
    runner_src = (wb.PROJECT / "action_runner.py").read_text(encoding="utf-8")
    script.write_text(
        runner_src + "\n\nif __name__ == '__main__':\n    raise SystemExit(main(json.loads(" +
        repr(json.dumps(config, ensure_ascii=False)) + ")))\n",
        encoding="utf-8",
    )
    cmd = [str(wb.PYTHON), "-X", "utf8", "-u", str(script), "--device", serial,
           "--output", str(output_dir), "--confirm-synthetic"]
    log_path = output_dir / "console.log"
    termination_reason = ""
    with log_path.open("wb") as log_file:
        if isinstance(cancel_event, ExecutionStop):
            with cancel_event.dispatch_lock:
                cancel_event.check_dispatch()
                proc = subprocess.Popen(cmd, cwd=wb.PROJECT, stdout=log_file, stderr=subprocess.STDOUT)
                cancel_event.runner_directories.add(output_dir)
        else:
            proc = subprocess.Popen(cmd, cwd=wb.PROJECT, stdout=log_file, stderr=subprocess.STDOUT)
        deadline = time.monotonic() + timeout_s
        while proc.poll() is None:
            if cancel_event.is_set():
                termination_reason = "stop_requested"
                try:
                    with runner_activity_gate(output_dir):
                        (output_dir / ".cancel").write_text("cancelled", encoding="utf-8")
                except (OSError, DeviceBusy):
                    pass
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    pass
                if proc.poll() is None:
                    proc.terminate()
                break
            if time.monotonic() >= deadline:
                termination_reason = "host_timeout"
                proc.terminate()
                break
            time.sleep(0.25)
        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            rc = proc.wait()
    if isinstance(cancel_event, ExecutionStop):
        with cancel_event.dispatch_lock:
            cancel_event.runner_directories.discard(output_dir)
    log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
    return _RunnerCompletion(rc, log_text, termination_reason)


_REAL_PHYSICAL_NODE_EXECUTOR = _default_node_executor


_OUTCOME_LABELS = {
    "passed": "passed",
    "failed": "failed",
    "inconclusive": "needs review",
    "skipped": "skipped",
    "cancelled": "cancelled",
    "not_attempted": "not attempted",
    "running": "running",
    "pending": "pending",
    "other": "unclassified",
}


def _outcome_counts(states) -> dict[str, int]:
    counts = dict.fromkeys(_OUTCOME_LABELS, 0)
    for state in states:
        counts[state if state in counts else "other"] += 1
    return counts


def _execution_summary(counts: dict[str, int]) -> str:
    parts = [f"{count} {_OUTCOME_LABELS[state]}" for state, count in counts.items() if count]
    return f"{sum(counts.values())} nodes — " + (", ".join(parts) if parts else "no activity")


def evaluate_fitness(scn: dict, node_runs: dict[str, dict]) -> dict:
    """Compute evolutionary fitness metrics from a completed scenario execution."""
    total = max(1, len(scn["nodes"]))
    executed = sum(1 for nr in node_runs.values() if nr["state"] in {"passed", "failed", "inconclusive"})
    counts = _outcome_counts(nr["state"] for nr in node_runs.values())
    passed, failed = counts["passed"], counts["failed"]
    uncertain = sum(1 for nr in node_runs.values() if nr.get("outcome_status") in {"uncertain_outcome", "partial_completion"})
    retry_prevented = sum(1 for nr in node_runs.values() if nr.get("retry_prevented"))
    manual_review = sum(1 for nr in node_runs.values() if nr["state"] == "inconclusive" and nr.get("outcome_status") not in {"uncertain_outcome", "partial_completion"})
    distinct_apps = len({n["app_id"] for n in scn["nodes"] if n.get("app_id")})
    distinct_devices = len({n["device_id"] for n in scn["nodes"] if n.get("device_id")})
    # Reward coverage + discrepancy discovery + compactness
    score = round((executed / total) * 40 + distinct_apps * 12 + distinct_devices * 15 + failed * 10 - len(scn["nodes"]) * 0.5, 2)
    return {
        "score": score,
        "total_nodes": len(scn["nodes"]),
        "executed_nodes": executed,
        "outcome_counts": counts,
        "passed_nodes": passed,
        "failed_nodes": failed,
        "uncertain_nodes": uncertain,
        "retry_prevented_nodes": retry_prevented,
        "manual_review_nodes": manual_review,
        "distinct_apps": distinct_apps,
        "distinct_devices": distinct_devices,
        "fitness_score": score,
    }


def validate_selected_subset(raw: dict, selected_node_ids: list[str]) -> dict:
    """Verify selected nodes for subset execution against DAG upstream prerequisites."""
    scn = normalize_scenario(raw)
    sel_set = [str(nid) for nid in selected_node_ids if nid]
    if not sel_set:
        raise ValueError("Select at least one action box to run.")
    node_map = {n["id"]: n for n in scn["nodes"]}
    missing = [nid for nid in sel_set if nid not in node_map]
    if missing:
        raise ValueError(f"Unknown selected node(s): {', '.join(missing)}")

    preds_map: dict[str, list[str]] = {n["id"]: [] for n in scn["nodes"]}
    for e in scn["edges"]:
        preds_map[e["to"]].append(e["from"])

    ancestors: list[str] = []
    seen = set()
    stack = list(sel_set)
    while stack:
        cur = stack.pop()
        for p in preds_map.get(cur, []):
            if p not in seen:
                seen.add(p)
                ancestors.append(p)
                stack.append(p)

    excluded_prereqs = [aid for aid in ancestors if aid not in set(sel_set)]
    if excluded_prereqs:
        labels = ", ".join(node_map[aid]["label"] for aid in excluded_prereqs)
        return {
            "valid": False,
            "selected_node_ids": sel_set,
            "missing_prerequisite_ids": excluded_prereqs,
            "expanded_node_ids": list(dict.fromkeys(excluded_prereqs + sel_set)),
            "message": f"Selected action(s) depend on excluded upstream prerequisite(s): {labels}.",
        }
    return {
        "valid": True,
        "selected_node_ids": sel_set,
        "missing_prerequisite_ids": [],
        "expanded_node_ids": sel_set,
        "message": "Selected action subgraph has all upstream prerequisites included.",
    }


def _expand_selected_node_ids(expanded_scn: dict, selected_node_ids: list[str] | None) -> list[str]:
    """Expand any blueprint node ID in selected_node_ids into its constituent expanded action node IDs."""
    raw_sel = [str(nid) for nid in (selected_node_ids or []) if nid]
    sel_set = set(raw_sel)
    expanded_sel: list[str] = []
    for n in expanded_scn["nodes"]:
        bp_src = (n.get("blueprint_provenance") or {}).get("source_blueprint_node_id", "")
        if n["id"] in sel_set or (bp_src and bp_src in sel_set):
            expanded_sel.append(n["id"])
    return expanded_sel or raw_sel


def _capture_recording(session_id: str, logs: list | None = None, **kwargs) -> None:
    """Append one attempted activity to the open Canvas recording. Never changes the run result."""
    if not session_id:
        return
    try:
        import session_recorder
        session_recorder.record_automated_attempt(session_id=session_id, **kwargs)
    except Exception as exc:
        if logs is not None:
            logs.append(f"[recording] {type(exc).__name__}: {exc}")


def _reserve_recording_attempt(session_id: str, srun_id: str, node_id: str, iteration: int, attempt: int) -> str:
    if not session_id:
        return ""
    import session_recorder

    return session_recorder.begin_attempt(
        session_id, scenario_run_id=srun_id, node_id=node_id, iteration=iteration, attempt=attempt,
    )


def _recording_evidence(diag: dict | None, shot_path: str, run_id: str) -> tuple[list, str, str, str]:
    diag = diag or {}
    evidence = []
    if shot_path:
        evidence.append({"kind": "screenshot", "path": shot_path})
    if run_id:
        evidence.append({"kind": "run", "run_id": run_id})
    if diag.get("gtl_log_url"):
        evidence.append({"kind": "gtl", "url": diag.get("gtl_log_url")})
    ledger = diag.get("ledger_integrity") or {}
    if isinstance(ledger, dict) and ledger.get("present"):
        evidence.append({"kind": "ledger", "head": ledger.get("head_sha256", ""), "valid": bool(ledger.get("valid"))})
    from session_recorder import parameter_description
    detail = parameter_description(diag.get("parameters") or {})
    return evidence, detail, str(diag.get("app_version") or ""), str(diag.get("supported_version") or "")


def _run_with_device_ownership(srun_id: str, scn: dict, cancel_event: ExecutionStop, device_serials: dict,
                               *, owner: ExitStack, **kwargs):
    try:
        with claim_devices(device_serials.values()):
            devs = {d["id"]: d for d in wb.devices()}
            if any(devs.get(did, {}).get("serial", "") != serial for did, serial in device_serials.items()):
                raise DeviceBusy("A device assignment changed while waiting to acquire execution ownership.")
            _execute_scenario_worker(srun_id, scn, cancel_event, devices=devs, **kwargs)
    except Exception as err:
        message = str(err) if isinstance(err, DeviceBusy) else "Execution ended unexpectedly. Inspect the run log and device."
        with wb.transaction() as db:
            db.execute("""UPDATE scenario_runs SET state='failed', ended_at=?, summary=?, log_text=?
                          WHERE id=? AND state IN ('running', 'cancelling')""", (wb.now(), message, str(err), srun_id))
            db.execute("""UPDATE scenario_node_runs SET state='skipped', outcome=?
                          WHERE scenario_run_id=? AND state='pending'""", (message, srun_id))
            db.execute("""UPDATE scenario_node_runs SET state='inconclusive', ended_at=?, outcome=?
                          WHERE scenario_run_id=? AND state='running'""", (wb.now(), message, srun_id))
    finally:
        with _SCENARIO_LOCK:
            _ACTIVE_SCENARIO_RUNS.pop(srun_id, None)
        owner.close()


def _predecessor_completed_without_error(predecessor: dict) -> bool:
    """Return True when predecessor passed or returned cleanly pending manual review."""
    state = predecessor.get("state", "")
    if state == "passed":
        return True
    if state == "inconclusive":
        out_st = predecessor.get("outcome_status") or predecessor.get("execution_disposition") or ""
        return (
            out_st in {"reported_result", "activity_returned"}
            and not predecessor.get("retry_prevented")
        )
    return False


def _edge_is_eligible(edge: dict, predecessor: dict) -> bool:
    state = predecessor.get("state", "")
    if state not in {"passed", "inconclusive", "failed"}:
        return False
    if state == "failed" and predecessor.get("on_failure") == "skip_dependents":
        return False
    condition = edge["condition"]
    return (
        condition == "always"
        or condition == "on_success" and _predecessor_completed_without_error(predecessor)
        or condition == "on_failure" and state == "failed"
        or condition.startswith("if_contains:") and condition[12:] in predecessor.get("outcome", "")
    )


def _step_branch_selected(scn: dict, node_id: str, prior_steps: list[dict]) -> bool:
    incoming = {node["id"]: [] for node in scn["nodes"]}
    for edge in scn["edges"]:
        incoming[edge["to"]].append(edge)
    outcomes = {
        step["node_id"]: {
            "state": step["status"],
            "outcome": step.get("observation", ""),
            "on_failure": step.get("on_failure"),
            "outcome_status": step.get("outcome_status") or step.get("execution_disposition", ""),
            "retry_prevented": bool(
                step.get("retry_prevented")
                or (step.get("execution_disposition") in {"uncertain_outcome", "partial_completion", "interruption_blocked", "cancelled"})
            ),
        }
        for step in prior_steps
    }
    controls = {node["id"] for node in scn["nodes"] if node["kind"] in {"group", "loop", "condition", "parallel"}}
    waves, _ = _topological_waves(scn["nodes"], scn["edges"])
    for wave in waves:
        for nid in wave:
            edges = incoming[nid]
            selected = not edges or any(_edge_is_eligible(edge, outcomes.get(edge["from"], {})) for edge in edges)
            if nid == node_id:
                return selected
            if nid in controls:
                outcomes[nid] = {"state": "passed" if selected else "skipped", "outcome": "Control node"}
    return False


def _execute_scenario_worker(srun_id: str, scn: dict, cancel_event: threading.Event,
                              node_executor=None, *, mode: str = "complete",
                              iterations: int = 1, selected_node_ids: list[str] | None = None,
                              fingerprint: str = "", exploratory_scope: str = "", exploratory_bindings=None,
                              devices=None, skip_live_check: bool = False) -> None:
    defs = action_catalog.definitions(wb.RESEARCH)
    scn = expand_scenario_blueprints(scn)
    if exploratory_scope:
        current_fingerprint = scenario_fingerprint(scn, devs=devices, defs=defs)
        binding, _ = _grant_binding(scn, current_fingerprint, mode=mode, iterations=iterations,
                                    selected_node_ids=selected_node_ids)
        if binding != exploratory_scope:
            raise PermissionError("The exploratory execution scope changed before acquiring dispatch authority.")
    devs = devices
    if mode == "selected" and selected_node_ids:
        sel_set = set(_expand_selected_node_ids(scn, selected_node_ids))
        active_nodes = [n for n in scn["nodes"] if n["id"] in sel_set]
        active_edges = [e for e in scn["edges"] if e["from"] in sel_set and e["to"] in sel_set]
    else:
        active_nodes = list(scn["nodes"])
        active_edges = list(scn["edges"])
    active_id_set = {n["id"] for n in active_nodes}
    excluded_nodes = [
        {
            "id": n["id"],
            "node_id": n["id"],
            "label": str(n.get("label") or n.get("action_id") or n["id"]),
            "app_id": str(n.get("app_id") or ""),
            "action_id": str(n.get("action_id") or ""),
            "device_id": str(n.get("device_id") or ""),
            "reason": "excluded_by_selection",
        }
        for n in scn["nodes"]
        if n["id"] not in active_id_set
    ]
    excluded_node_ids = [item["id"] for item in excluded_nodes]
    exec_cls, exec_fn = _resolve_execution_channel_and_executor(
        active_nodes, devs or {}, node_executor=node_executor, skip_live_check=skip_live_check,
    )
    execution_channel = exec_cls["execution_channel"]
    if execution_channel == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
        raise PermissionError("Containment violation: synthetic execution cannot use physical runner.")
    run_scn = {**scn, "nodes": active_nodes, "edges": active_edges}
    node_map = {n["id"]: n for n in active_nodes}
    waves, _ = _topological_waves(active_nodes, active_edges)
    edges_to: dict[str, list[dict]] = {n["id"]: [] for n in active_nodes}
    for e in active_edges:
        edges_to[e["to"]].append(e)

    node_results: dict[str, dict] = {
        n["id"]: {"state": "pending", "outcome": "", "error": "", "run_id": ""}
        for n in active_nodes
    }
    runtime_outputs: dict[str, Any] = {}
    provenance_map: dict[str, dict] = {}
    state_lock = threading.Lock()
    imported_run_ids: list[str] = []
    attempt_history: list[dict] = []
    node_repetition_outcomes: dict[str, list[dict]] = {}
    recorded_unattempted: set[tuple[int, str]] = set()
    total_iters = max(1, min(50, int(iterations or 1))) if mode == "repeat" else 1
    logs: list[str] = [
        f"[{wb.now()}] Starting scenario '{scn['name']}' (r{scn.get('revision', 1)}, mode={mode}, iterations={total_iters}, seed={scn['seed']})"
    ]
    halted = False
    completed_iters = 0
    recording_session_id = ""
    try:
        import session_recorder
        recording_session_id = session_recorder.bound_session("scenario_run", srun_id)
    except Exception:
        recording_session_id = ""

    def _record_rep_outcome(nid: str, entry: dict) -> None:
        with state_lock:
            node_repetition_outcomes.setdefault(nid, []).append(entry)

    def _record_unattempted(it_idx: int, seq: int, nid: str, state: str, reason: str,
                            *, stage: str = "pre_dispatch", termination_reason: str = "") -> None:
        n = node_map.get(nid)
        if not n:
            return
        with state_lock:
            if (it_idx, nid) in recorded_unattempted:
                return
            recorded_unattempted.add((it_idx, nid))
            now_ts = wb.now()
            rep_total = max(1, int((n.get("repeat") or {}).get("count") or 1))
            out_st = "cancelled" if state == "cancelled" else "pre_activity_not_started"
            attempt_history.append({
                "node_id": nid, "iteration": it_idx, "sequence": seq,
                "action_iteration": 1, "action_iteration_total": rep_total,
                "action_iteration_id": f"{nid}:iter-1",
                "attempt": 0, "state": state, "attempted": False,
                "outcome_status": out_st, "stage": stage,
                "termination_reason": termination_reason or state,
                "reason": reason,
                "started_at": now_ts, "ended_at": now_ts, "exit_code": None,
                "run_id": "", "evidence_persisted": False,
            })
        if recording_session_id:
            dev_obj = devs.get(n.get("device_id", ""), {})
            dispatch_id = _reserve_recording_attempt(recording_session_id, srun_id, nid, it_idx, 0)
            rec_details = f"[Synthetic simulation] {reason}".strip() if execution_channel == "synthetic" else reason
            _capture_recording(
                recording_session_id, logs, occurred_at=now_ts,
                device_id=n.get("device_id", ""), device_label=dev_obj.get("alias", ""),
                app_id=n.get("app_id", ""), application=n.get("label", ""),
                activity=n.get("label") or n.get("action_id") or "Action",
                details=rec_details, state=state, execution_outcome=out_st, error="",
                exit_code=None, run_id="", scenario_run_id=srun_id, node_id=nid,
                attempted=False, dispatch_id=dispatch_id,
            )

    def _run_one(it_idx: int, seq: int, nid: str) -> None:
        nonlocal halted
        node = node_map[nid]
        if cancel_event.is_set() or cancel_event.transport_failed or halted:
            st = "cancelled" if cancel_event.is_set() else "skipped"
            node_results[nid]["state"] = st
            _update_node_db(srun_id, nid, node["device_id"], 1, st, "", wb.now(), "Skipped")
            _record_unattempted(
                it_idx, seq, nid, st, "Skipped before dispatch",
                stage="pre_dispatch", termination_reason="cancelled" if st == "cancelled" else "halted",
            )
            return

        incoming = edges_to.get(nid, [])
        if incoming and not any(_edge_is_eligible(edge, node_results.get(edge["from"], {})) for edge in incoming):
            node_results[nid]["state"] = "skipped"
            _update_node_db(srun_id, nid, node["device_id"], 1, "skipped", "", wb.now(), "Predecessor condition not met")
            _record_unattempted(
                it_idx, seq, nid, "skipped", "Predecessor condition not met",
                stage="predecessor_gate", termination_reason="predecessor_not_met",
            )
            return

        if node["kind"] in {"group", "loop", "condition", "parallel"}:
            node_results[nid]["state"] = "passed"
            _update_node_db(srun_id, nid, node["device_id"], 1, "passed", wb.now(), wb.now(), f"Control node ({node['kind']})")
            return

        did = node["device_id"]
        dev = devs.get(did, {})
        serial = dev.get("serial", "")
        rconf = resolve_node_configuration(node, scn, devs, defs=defs)
        pol = rconf["policies"]
        repeat_count = max(1, min(50, int((node.get("repeat") or {}).get("count") or 1)))
        repeat_delay_ms = max(0, int((node.get("repeat") or {}).get("delay_ms") or 0))
        lock = _get_device_lock(serial or did or "unassigned")
        with lock:
            if pol["delay_before_ms"] > 0:
                cancel_event.wait(pol["delay_before_ms"] / 1000.0)
            max_att = pol["max_attempts"]
            for action_iter in range(1, repeat_count + 1):
                action_iter_id = f"{nid}:iter-{action_iter}"
                if action_iter > 1:
                    if repeat_delay_ms > 0:
                        cancel_event.wait(repeat_delay_ms / 1000.0)
                    if cancel_event.is_set() or cancel_event.transport_failed:
                        state = "cancelled" if cancel_event.is_set() else "skipped"
                        prev_res = dict(node_results.get(nid) or {})
                        attempt_history.append({
                            "node_id": nid, "iteration": it_idx, "sequence": seq,
                            "action_iteration": action_iter, "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            "attempt": 1, "state": state,
                            "outcome_status": "cancelled" if state == "cancelled" else "pre_activity_not_started",
                            "stage": "repeat_delay",
                            "termination_reason": "cancelled" if state == "cancelled" else "transport_failure",
                            "started_at": wb.now(), "ended_at": wb.now(), "exit_code": None,
                            "run_id": "", "evidence_persisted": False,
                        })
                        if action_iter == 1 or not prev_res.get("run_id"):
                            node_results[nid]["state"] = state
                            _update_node_db(srun_id, nid, did, 1, state, "", wb.now(), "Stopped before dispatch")
                        else:
                            partial_msg = f"Completed repeat {action_iter - 1}/{repeat_count}; cancelled before repeat {action_iter}"
                            node_results[nid]["action_iteration_cancelled"] = action_iter
                            node_results[nid]["outcome"] = partial_msg
                            _update_node_db(
                                srun_id, nid, did, action_iter,
                                prev_res.get("state", "passed"), "", wb.now(),
                                partial_msg, run_id=prev_res.get("run_id", ""),
                            )
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": 1, "state": state,
                            "outcome_status": "cancelled" if state == "cancelled" else "pre_activity_not_started",
                            "outcome": "Stopped before dispatch", "error": "", "run_id": "",
                            "started_at": wb.now(), "ended_at": wb.now(),
                            "evidence_persisted": False, "exit_code": None,
                        })
                        return
                for attempt in range(1, max_att + 1):
                    if cancel_event.is_set() or cancel_event.transport_failed:
                        state = "cancelled" if cancel_event.is_set() else "skipped"
                        node_results[nid]["state"] = state
                        _update_node_db(srun_id, nid, did, attempt, state, "", wb.now(), "Stopped before dispatch")
                        _record_unattempted(
                            it_idx, seq, nid, state, "Stopped before dispatch",
                            stage="pre_dispatch", termination_reason="cancelled" if state == "cancelled" else "transport_failure",
                        )
                        return
                    started_at = wb.now()
                    _update_node_db(
                        srun_id, nid, did, attempt, "running", started_at, "",
                        f"Executing iter {it_idx}/{total_iters}, action rep {action_iter}/{repeat_count}, attempt {attempt}/{max_att}",
                    )
                    dispatched = False
                    capture_session = recording_session_id
                    dispatch_id = ""
                    cfg = None
                    node_out = None
                    prov: dict = {}
                    try:
                        with state_lock:
                            out_snap = dict(runtime_outputs)
                            st_snap = {k: v["state"] for k, v in node_results.items()}
                        iter_seq = seq if repeat_count == 1 else (seq * 100 + action_iter)
                        cfg = compile_node_config(
                            node, scn, devs, iter_seq,
                            runtime_outputs=out_snap, runtime_states=st_snap, strict_runtime=True,
                        )
                        cfg["action_iteration"] = action_iter
                        cfg["action_iteration_total"] = repeat_count
                        cfg["action_iteration_id"] = action_iter_id
                        cfg["attempt"] = attempt
                        _apply_exploratory_policy(cfg, nid, exploratory_bindings or {}, enforce_pin=node_executor is None)
                        prov = cfg.get("provenance") or {}
                        with state_lock:
                            provenance_map[nid] = prov
                        out_name = (
                            f"{srun_id}_it{it_idx}_{nid}_a{attempt}"
                            if repeat_count == 1
                            else f"{srun_id}_it{it_idx}_{nid}_r{action_iter}_a{attempt}"
                        )
                        node_out = wb.DATA / "executions" / out_name
                        _admit_dispatch(cancel_event)
                        if _pending_reconciliations_for_devices({did: dev}) or (_derive_device_origin(dev) == "unknown" and not (skip_live_check and node_executor is not None)):
                            raise PermissionError(f"Execution containment blocked dispatch for device '{dev.get('alias', did)}'.")
                        node_is_syn = _derive_device_origin(dev) == "synthetic"
                        if (node_is_syn and execution_channel != "synthetic") or ((not node_is_syn) and execution_channel == "synthetic"):
                            raise PermissionError("Containment violation: node origin mismatched run execution channel.")
                        if execution_channel == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
                            raise PermissionError("Containment violation: synthetic dispatch blocked from physical runner.")
                        rec_iter = it_idx if repeat_count == 1 else (it_idx * 1000 + action_iter)
                        dispatch_id = _reserve_recording_attempt(capture_session, srun_id, nid, rec_iter, attempt)
                        if not dispatch_id:
                            capture_session = ""
                        t0 = time.monotonic()
                        dispatched = True
                        completion = exec_fn(cfg, serial, node_out, pol["timeout_s"], cancel_event)
                        rc, out_log = completion
                        elapsed_ms = int((time.monotonic() - t0) * 1000)
                        rep_tag = f" rep={action_iter}/{repeat_count}" if repeat_count > 1 else ""
                        logs.append(f"[it={it_idx}{rep_tag} {nid}@{dev.get('alias', did)}] exit={rc}\n{out_log[-1000:]}")
                        if prov.get("bindings_used"):
                            logs.append(f"[provenance {nid}] {json.dumps(prov, ensure_ascii=False)}")
                        result = _result_for_execution(
                            node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms,
                            cancelled=cancel_event.is_set(),
                            termination_reason=getattr(completion, "termination_reason", ""),
                        )
                        run_id, shot_path = result.run_id, result.screenshot_path
                        final_state, resolution, outcome_msg = result.verdict, result.disposition, result.message
                        diag = result.diagnostics
                        if diag["transport_failure"]:
                            cancel_event.block_transport()
                        if run_id:
                            imported_run_ids.append(run_id)
                        out_st = resolution if final_state != "failed" else diag["outcome_status"] or resolution
                        err_msg = outcome_msg if final_state == "failed" else diag["exception_message"] if final_state == "inconclusive" else ""
                        if final_state == "passed" and result.verification_step_id:
                            with state_lock:
                                runtime_outputs[nid] = result.returned
                        if final_state == "failed" and diag.get("exception_message") and diag["exception_message"] not in err_msg:
                            err_msg = f"{err_msg} — {diag['exception_type']}: {diag['exception_message']}" if err_msg else f"{diag['exception_type']}: {diag['exception_message']}"
                        retry_prevented = bool(
                            not diag.get("retry_eligible", False)
                            and (out_st in {"uncertain_outcome", "partial_completion", "interruption_blocked", "cancelled"}
                                 or (final_state == "failed" and diag.get("execution_stage") == "activity_observed_completed"))
                        )
                        node_results[nid] = {
                            "state": final_state,
                            "outcome_status": out_st,
                            "retry_prevented": retry_prevented,
                            "outcome": outcome_msg,
                            "error": err_msg,
                            "run_id": run_id,
                            "diagnostics": diag,
                            "on_failure": pol["on_failure"],
                            "action_iteration": action_iter,
                            "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                        }
                        ended_at = wb.now()
                        _update_node_db(srun_id, nid, did, attempt, final_state, started_at, ended_at,
                                        outcome_msg, err_msg, run_id, out_log[-4000:], shot_path)
                        att_entry = {
                            "node_id": nid, "iteration": it_idx, "sequence": seq,
                            "action_iteration": action_iter, "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state, "attempted": True,
                            "outcome_status": node_results[nid]["outcome_status"], "stage": diag["execution_stage"],
                            "termination_reason": diag["termination_reason"],
                            "started_at": started_at, "ended_at": ended_at, "exit_code": rc, "run_id": run_id,
                            "evidence_persisted": bool(run_id),
                        }
                        attempt_history.append(att_entry)
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state,
                            "outcome_status": node_results[nid]["outcome_status"],
                            "outcome": outcome_msg, "error": err_msg, "run_id": run_id,
                            "started_at": started_at, "ended_at": ended_at,
                            "evidence_persisted": bool(run_id), "exit_code": rc,
                            "intended_activity": copy.deepcopy(prov.get("intended_activity")) if isinstance(prov.get("intended_activity"), dict) else None,
                        })
                        evidence_refs, detail, app_version, supported_version = _recording_evidence(diag, shot_path, run_id)
                        if execution_channel == "synthetic":
                            detail = f"[Synthetic simulation] {detail}".strip()
                        _capture_recording(
                            capture_session, logs,
                            occurred_at=started_at, device_id=did, device_label=dev.get("alias", ""),
                            app_id=node.get("app_id", ""), application=cfg.get("name") or node.get("label", ""),
                            app_package=cfg.get("package", ""), app_version=app_version,
                            supported_version=supported_version, activity=node.get("label") or node.get("action_id") or "Action",
                            details=detail, state=final_state, execution_outcome=out_st or outcome_msg or final_state,
                            attempted=out_st not in {"pre_activity_not_started", "transport_unavailable", "interruption_blocked", "manual_checkpoint"},
                            parameters=diag["parameters"],
                            error=err_msg, exit_code=rc, run_id=run_id, scenario_run_id=srun_id,
                            node_id=nid, evidence_refs=evidence_refs,
                            attempt_id=result.attempt_id, verification_step_id=result.verification_step_id,
                            verification_subject_sha256=result.verification_subject_sha256,
                            dispatch_id=dispatch_id,
                        )
                        if final_state != "failed" or out_st != "pre_activity_not_started" or not diag.get("retry_eligible"):
                            break
                        if attempt < max_att and pol["backoff_ms"] > 0:
                            cancel_event.wait(pol["backoff_ms"] / 1000.0)
                    except DispatchPrevented:
                        state = "cancelled" if cancel_event.is_set() else "skipped"
                        node_results[nid]["state"] = state
                        _update_node_db(srun_id, nid, did, attempt, state, started_at, wb.now(), "Stopped before dispatch")
                        _record_unattempted(
                            it_idx, seq, nid, state, "Stopped before dispatch",
                            stage="dispatch_gate", termination_reason="cancelled" if state == "cancelled" else "dispatch_prevented",
                        )
                        break
                    except Exception as exc:
                        err_msg = f"{type(exc).__name__}: {exc}"
                        if transport_failure(err_msg):
                            cancel_event.block_transport()
                        final_state = "inconclusive" if dispatched else "failed"
                        outcome_status = "uncertain_outcome" if dispatched else "pre_activity_not_started"
                        outcome = "Activity may have occurred. Review the device evidence." if dispatched else "Action could not start."
                        ended_at = wb.now()
                        partial_run_id = ""
                        partial_shot_path = ""
                        partial_diag: dict = {}
                        partial_att_id = ""
                        partial_step_id = ""
                        partial_subj = ""
                        if dispatched and node_out is not None:
                            try:
                                (
                                    partial_run_id,
                                    partial_shot_path,
                                    _partial_arts,
                                    partial_diag,
                                    partial_att_id,
                                    partial_step_id,
                                    partial_subj,
                                ) = _persist_partial_evidence_on_exception(
                                    node_out, node, cfg, dev, serial, prov, err_msg, started_at, ended_at,
                                )
                            except Exception as p_exc:
                                logs.append(f"[{nid}] WARNING: failed preserving partial evidence: {type(p_exc).__name__}: {p_exc}")
                        if partial_run_id:
                            imported_run_ids.append(partial_run_id)
                        node_results[nid] = {
                            "state": final_state, "outcome_status": outcome_status,
                            "outcome": outcome, "error": err_msg, "run_id": partial_run_id,
                            "diagnostics": partial_diag,
                            "retry_prevented": bool(dispatched),
                            "on_failure": pol["on_failure"],
                            "action_iteration": action_iter,
                            "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                        }
                        _update_node_db(
                            srun_id, nid, did, attempt, final_state, started_at, ended_at,
                            outcome, err_msg, run_id=partial_run_id, shot_path=partial_shot_path,
                        )
                        attempt_history.append({
                            "node_id": nid, "iteration": it_idx, "sequence": seq,
                            "action_iteration": action_iter, "action_iteration_total": repeat_count,
                            "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state, "attempted": bool(dispatched),
                            "outcome_status": outcome_status, "stage": "dispatched" if dispatched else "compile",
                            "started_at": started_at, "ended_at": ended_at, "exit_code": None,
                            "run_id": partial_run_id,
                            "evidence_persisted": bool(partial_run_id),
                        })
                        _record_rep_outcome(nid, {
                            "iteration": it_idx, "action_iteration": action_iter,
                            "action_iteration_total": repeat_count, "action_iteration_id": action_iter_id,
                            "attempt": attempt, "state": final_state, "outcome_status": outcome_status,
                            "outcome": outcome, "error": err_msg, "run_id": partial_run_id,
                            "started_at": started_at, "ended_at": ended_at,
                            "evidence_persisted": bool(partial_run_id), "exit_code": None,
                            "intended_activity": copy.deepcopy(prov.get("intended_activity")) if isinstance(prov.get("intended_activity"), dict) else None,
                        })
                        logs.append(f"[{nid}] ERROR: {err_msg}")
                        evidence_refs, detail, app_version, supported_version = _recording_evidence(
                            partial_diag, partial_shot_path, partial_run_id,
                        )
                        if execution_channel == "synthetic":
                            detail = f"[Synthetic simulation] {detail or outcome}".strip()
                        _capture_recording(
                            capture_session, logs,
                            occurred_at=started_at, device_id=did, device_label=dev.get("alias", ""),
                            app_id=node.get("app_id", ""), application=(cfg or {}).get("name") or node.get("label", ""),
                            app_package=(cfg or {}).get("package", ""), app_version=app_version,
                            supported_version=supported_version,
                            activity=node.get("label") or node.get("action_id") or "Action",
                            details=detail, state=final_state, execution_outcome=outcome_status, error=err_msg,
                            exit_code=None, run_id=partial_run_id, scenario_run_id=srun_id, node_id=nid,
                            attempted=dispatched, evidence_refs=evidence_refs,
                            attempt_id=partial_att_id, verification_step_id=partial_step_id,
                            verification_subject_sha256=partial_subj,
                            dispatch_id=dispatch_id,
                        )
                        break
                iter_state = node_results[nid].get("state", "")
                iter_out_st = node_results[nid].get("outcome_status", "")
                if (
                    cancel_event.is_set()
                    or cancel_event.transport_failed
                    or iter_state in {"cancelled", "skipped"}
                    or (iter_state == "inconclusive" and not _predecessor_completed_without_error(node_results[nid]))
                    or iter_out_st in {"uncertain_outcome", "partial_completion", "transport_unavailable", "cancelled"}
                    or (iter_state == "failed" and pol["on_failure"] != "continue")
                ):
                    break
            if (
                node_results[nid]["state"] == "failed"
                or node_results[nid].get("outcome_status") in {"uncertain_outcome", "partial_completion"}
            ) and pol["on_failure"] == "stop":
                halted = True

    seq_counter = 0
    try:
        for it_idx in range(1, total_iters + 1):
            if cancel_event.is_set() or cancel_event.transport_failed or halted:
                break
            completed_iters = it_idx
            if total_iters > 1:
                logs.append(f"[{wb.now()}] Iteration {it_idx}/{total_iters}")
            if it_idx > 1:
                # The node rows project the current iteration. Earlier evidence remains in attempt history.
                with wb.transaction() as db:
                    db.execute(
                        """UPDATE scenario_node_runs SET state='pending', attempt=1, started_at='', ended_at='',
                           outcome='', error='', run_id='', gtl_log='', screenshot_path=''
                           WHERE scenario_run_id=?""",
                        (srun_id,),
                    )
            for nid in node_results:
                node_results[nid] = {"state": "pending", "outcome": "", "error": "", "run_id": ""}
            runtime_outputs.clear()
            provenance_map.clear()
            for wave in waves:
                if cancel_event.is_set() or cancel_event.transport_failed or halted:
                    for nid in wave:
                        seq_counter += 1
                        st = "cancelled" if cancel_event.is_set() else "skipped"
                        node_results[nid]["state"] = st
                        _update_node_db(srun_id, nid, node_map[nid]["device_id"], 1, st, "", wb.now(), "Halted by upstream status")
                        _record_unattempted(
                            it_idx, seq_counter, nid, st, "Halted by upstream status",
                            stage="wave_gate", termination_reason="cancelled" if st == "cancelled" else "halted",
                        )
                    continue
                tasks = []
                with ThreadPoolExecutor(max_workers=min(8, max(1, len(wave)))) as pool:
                    for nid in wave:
                        seq_counter += 1
                        tasks.append(pool.submit(_run_one, it_idx, seq_counter, nid))
                    for t in tasks:
                        t.result()
    finally:
        for nid, result in node_results.items():
            if cancel_event.is_set() and result["state"] == "pending":
                seq_counter += 1
                result["state"] = "cancelled"
                _update_node_db(srun_id, nid, node_map[nid]["device_id"], 1, "cancelled", "", wb.now(), "Stopped before dispatch")
                _record_unattempted(
                    max(1, completed_iters), seq_counter, nid, "cancelled", "Stopped before dispatch",
                    stage="pre_dispatch", termination_reason="cancelled",
                )
        states = {nr["state"] for nr in node_results.values()}
        latest_iter_states: dict[tuple[str, int, int], str] = {}
        for entry in attempt_history:
            ikey = (
                str(entry.get("node_id") or ""),
                int(entry.get("iteration") or 1),
                int(entry.get("action_iteration") or 1),
            )
            latest_iter_states[ikey] = str(entry.get("state") or "")
        any_rep_failed = "failed" in latest_iter_states.values()
        any_rep_inconclusive = "inconclusive" in latest_iter_states.values()
        any_rep_cancelled = "cancelled" in latest_iter_states.values()
        if cancel_event.is_set() and any(
            entry["outcome_status"] in {"uncertain_outcome", "partial_completion"} for entry in attempt_history
        ):
            overall = "completed_with_review"
        elif cancel_event.is_set() or "cancelled" in states or any_rep_cancelled:
            overall = "cancelled"
        elif "failed" in states or any_rep_failed or any(
            result.get("outcome_status") == "uncertain_outcome"
            and (result.get("diagnostics") or {}).get("exception_type") == "InterruptionError"
            for result in node_results.values()
        ):
            overall = "failed"
        elif cancel_event.transport_failed or "inconclusive" in states or any_rep_inconclusive:
            overall = "completed_with_review"
        elif states <= {"passed", "skipped"}:
            overall = "completed"
        else:
            overall = "failed"
        verif_status = (
            "failed" if overall == "failed" else
            "needs_review" if overall in {"completed_with_review", "cancelled"} else
            "checks_passed"
        )
        fitness = evaluate_fitness(run_scn, node_results) | {
            "execution_mode": mode,
            "execution_channel": execution_channel,
            "is_synthetic_simulation": execution_channel == "synthetic",
            "iterations_requested": total_iters,
            "shared_transport_failed": cancel_event.transport_failed,
            "stop_requested": cancel_event.is_set(),
            "iterations_completed": completed_iters,
            "selected_node_ids": list(selected_node_ids or []),
            "excluded_node_ids": excluded_node_ids,
            "excluded_nodes": excluded_nodes,
            "fingerprint": fingerprint,
            "exploratory_version_drift": bool(exploratory_scope),
            "authorised_fingerprint": fingerprint if exploratory_scope else "",
            "exploratory_scope": exploratory_scope,
            "verification_status": verif_status,
            "unconditional_pass": False,
            "blueprint_nodes": {
                n["id"]: n["blueprint_provenance"]
                for n in run_scn["nodes"]
                if isinstance(n.get("blueprint_provenance"), dict)
            },
            "node_descriptors": {
                n["id"]: {
                    "label": str(n.get("label") or ""),
                    "app_id": str(n.get("app_id") or ""),
                    "action_id": str(n.get("action_id") or ""),
                }
                for n in run_scn["nodes"]
                if isinstance(n, dict) and n.get("id")
            },
            "provenance": provenance_map,
            "recording_session_id": recording_session_id,
            "ordered_node_ids": [nid for wave in waves for nid in wave],
            "attempt_history": sorted(
                attempt_history,
                key=lambda item: (item["iteration"], item["started_at"], item["sequence"], item.get("action_iteration", 1), item["attempt"]),
            ),
            "node_repetition_outcomes": node_repetition_outcomes,
            "node_diagnostics": {nid: result["diagnostics"] for nid, result in node_results.items()
                                 if result.get("diagnostics")},
        }
        iter_note = f" ({completed_iters}/{total_iters} iters)" if total_iters > 1 else ""
        with wb.transaction() as db:
            validation = json.loads(db.execute(
                "SELECT validation_json FROM scenario_runs WHERE id=?", (srun_id,)
            ).fetchone()[0])
            validation["execution_status"] = overall
            db.execute(
                """UPDATE scenario_runs SET state=?, ended_at=?, summary=?, log_text=?, fitness_json=?, run_ids_json=?, validation_json=?
                   WHERE id=?""",
                (overall, wb.now(),
                 _execution_summary(fitness["outcome_counts"]) + iter_note,
                 "\n".join(logs)[-32000:], json.dumps(fitness), json.dumps(imported_run_ids), json.dumps(validation), srun_id),
            )
        with _SCENARIO_LOCK:
            _ACTIVE_SCENARIO_RUNS.pop(srun_id, None)


def _write_node_db(db, srun_id: str, nid: str, device_id: str, attempt: int, state: str,
                   started_at: str, ended_at: str, outcome: str = "", error: str = "",
                   run_id: str = "", gtl_log: str = "", shot_path: str = "") -> None:
    db.execute(
        """INSERT INTO scenario_node_runs
           (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at,
            outcome, error, run_id, gtl_log, screenshot_path)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(scenario_run_id, node_id) DO UPDATE SET
             attempt=excluded.attempt, state=excluded.state,
             started_at=COALESCE(NULLIF(excluded.started_at, ''), scenario_node_runs.started_at),
             ended_at=excluded.ended_at, outcome=excluded.outcome, error=excluded.error,
             run_id=COALESCE(NULLIF(excluded.run_id, ''), scenario_node_runs.run_id),
             gtl_log=CASE WHEN excluded.gtl_log != '' THEN excluded.gtl_log ELSE scenario_node_runs.gtl_log END,
             screenshot_path=COALESCE(NULLIF(excluded.screenshot_path, ''), scenario_node_runs.screenshot_path)""",
        (srun_id, nid, device_id, attempt, state, started_at, ended_at, outcome, error, run_id, gtl_log, shot_path),
    )


def _update_node_db(srun_id: str, nid: str, device_id: str, attempt: int, state: str,
                    started_at: str, ended_at: str, outcome: str = "", error: str = "",
                    run_id: str = "", gtl_log: str = "", shot_path: str = "") -> None:
    with wb.transaction() as db:
        _write_node_db(db, srun_id, nid, device_id, attempt, state, started_at, ended_at,
                       outcome, error, run_id, gtl_log, shot_path)


def _grant_binding(scn, fingerprint, *, mode, iterations=1, selected_node_ids=None):
    expanded = expand_scenario_blueprints(scn)
    selected = set(_expand_selected_node_ids(expanded, selected_node_ids)) if mode == "selected" else None
    devices = {d["id"]: d for d in wb.devices()}
    definitions = action_catalog.definitions(wb.RESEARCH)
    bindings = {}
    for node in expanded["nodes"]:
        nid = node["id"]
        if node["kind"] != "action" or (selected is not None and nid not in selected):
            continue
        app = definitions[node["app_id"]]
        device = devices.get(node["device_id"], {})
        target = devices.get(node["target_device_id"], {})
        installed = next((p for p in device.get("packages") or [] if p["package"] == app["package"]), {})
        target_installed = next((p for p in target.get("packages") or [] if p["package"] == app["package"]), {})
        version = installed.get("app_version", "")
        drift = bool(version and version != app["version"])
        if drift and (app.get("bundle_path") or not re.fullmatch(r"[a-f0-9]{40}", app.get("commit", ""))):
            raise PermissionError("Exploratory execution needs an immutable Git-backed integration revision.")
        bindings[nid] = {
            "commit": app["commit"], "package": app["package"], "pinned": app["version"],
            "version": version, "build": installed.get("app_build", ""),
            "device": [device.get("serial"), device.get("active_epoch_id")],
            "target": [target.get("serial"), target.get("active_epoch_id"),
                       target_installed.get("app_version"), target_installed.get("app_build")],
            "drift": drift,
        }
    runtime = {}
    for path in (wb.PYTHON, wb.PYTHON.parent.parent / "pyvenv.cfg",
                 wb.PROJECT / "requirements-canvas-runtime-win-amd64-py312.lock"):
        runtime[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
    digest = hashlib.sha256(json.dumps(
        [str(wb.DATA), fingerprint, mode, iterations, bindings, runtime], sort_keys=True,
    ).encode()).hexdigest()
    return digest, bindings


def _drift_validation(scn, skip_live_check):
    val = validate_scenario(scn, require_live_devices=not skip_live_check)
    drift = [item for item in val["errors"] + val["warnings"] if item.get("code") == "version_drift"]
    if not drift:
        raise PermissionError("Exploratory authorisation requires a current version-drift blocker.")
    other = [item for item in val["errors"] if item.get("code") != "version_drift"]
    if other:
        raise ValueError("; ".join(item["message"] for item in other))
    return val


def authorise_exploratory_execution(raw, fingerprint, *, mode="complete", iterations=1,
                                    selected_node_ids=None, skip_live_check=False):
    scn = normalize_scenario(raw)
    val = _drift_validation(scn, skip_live_check)
    if not fingerprint or fingerprint != val["fingerprint"]:
        raise PermissionError("The scenario or observed app installation changed. Review the drift again.")
    if mode not in {"complete", "selected", "repeat", "step"}:
        raise ValueError("Invalid exploratory execution mode.")
    if mode == "selected" and (not selected_node_ids or not validate_selected_subset(scn, selected_node_ids)["valid"]):
        raise ValueError("Select a valid action subset before authorising drift.")
    binding, nodes = _grant_binding(
        scn, fingerprint, mode=mode, iterations=iterations, selected_node_ids=selected_node_ids,
    )
    if not any(node["drift"] for node in nodes.values()):
        raise PermissionError("There are no drifted actions in the approved scope.")
    grant = uuid.uuid4().hex + uuid.uuid4().hex
    now = time.monotonic()
    with _GRANT_LOCK:
        for key, (expiry, _) in list(_EXPLORATORY_GRANTS.items()):
            if expiry <= now:
                del _EXPLORATORY_GRANTS[key]
        if len(_EXPLORATORY_GRANTS) >= 128:
            raise ValueError("Too many pending exploratory authorisations. Wait for earlier grants to expire.")
        _EXPLORATORY_GRANTS[grant] = (now + 120, binding)
    return grant


def _validation_for_execution(scn, grant, skip_live_check, *, mode, iterations=1, selected_node_ids=None):
    if not grant:
        return validate_scenario(scn, require_live_devices=not skip_live_check), "", {}
    with _GRANT_LOCK:
        issued = _EXPLORATORY_GRANTS.pop(grant, None)
    if not issued or issued[0] <= time.monotonic():
        raise PermissionError("Exploratory authorisation is expired, unknown, or already used.")
    val = _drift_validation(scn, skip_live_check)
    binding, nodes = _grant_binding(
        scn, val["fingerprint"], mode=mode, iterations=iterations, selected_node_ids=selected_node_ids,
    )
    if binding != issued[1]:
        raise PermissionError("The approved execution scope, app, device, or environment changed.")
    authorised = validate_scenario(scn, require_live_devices=not skip_live_check, allow_version_drift=True)
    if authorised["fingerprint"] != val["fingerprint"]:
        raise PermissionError("The approved execution changed during validation.")
    return authorised, binding, nodes


def _apply_exploratory_policy(cfg, node_id, bindings, *, enforce_pin):
    expected = bindings.get(node_id, {})
    if enforce_pin or bindings:
        cfg["policies"]["require_app_version"] = True
    if expected.get("drift"):
        if (cfg["commit"], cfg["package"], cfg["version"]) != (expected["commit"], expected["package"], expected["pinned"]):
            raise PermissionError("The authorised integration changed before dispatch.")
        cfg["policies"]["require_app_version"] = False
        cfg["exploratory_installation"] = {"version": expected["version"], "build": expected["build"]}
        serial, _, version, build = expected["target"]
        if serial:
            if not version:
                raise PermissionError("Observe the target device installation before exploratory execution.")
            cfg["exploratory_target_installation"] = {"serial": serial, "version": version, "build": build}


def _catalogue_admission(fn):
    @wraps(fn)
    def protected(*args, **kwargs):
        from integration_hub import integration_catalogue_lock
        with integration_catalogue_lock():
            return fn(*args, **kwargs)
    return protected


def _scenario_body_matches_existing(cand: dict, stored_body: str) -> bool:
    try:
        stored = normalize_scenario(json.loads(stored_body))
    except (ValueError, TypeError):
        return False
    keys = ("name", "seed", "device_id", "defaults", "params", "nodes", "edges")
    return all(cand.get(k) == stored.get(k) for k in keys)


def _ensure_scenario_saved_for_execution(raw_or_id: dict | str) -> dict:
    if isinstance(raw_or_id, str):
        return get_scenario(raw_or_id)
    cand = normalize_scenario(raw_or_id)
    if cand.get("id"):
        with wb.transaction() as db:
            row = db.execute("SELECT body FROM scenarios WHERE id = ?", (cand["id"],)).fetchone()
        if row and _scenario_body_matches_existing(cand, row["body"]):
            return get_scenario(cand["id"])
    return save_scenario(raw_or_id)


@_catalogue_admission
def start_scenario_execution(raw_or_id: dict | str, *, mode: str = "complete", iterations: int = 1,
                             selected_node_ids: list[str] | None = None,
                             confirmed_physical_artifacts: bool = True,
                             synchronous: bool = False, node_executor=None,
                             skip_live_check: bool = False,
                             recording_session_id: str = "", exploratory_grant: str = "") -> dict:
    """Unified physical execution entry point supporting complete, step, repeat, and selected modes."""
    if not confirmed_physical_artifacts:
        raise PermissionError("Confirm that scenario execution may create real artefacts before starting.")
    exec_mode = mode if mode in {"complete", "step", "repeat", "selected"} else "complete"
    if exec_mode == "step":
        return _start_scenario_test(
            raw_or_id,
            confirmed_physical_artifacts=confirmed_physical_artifacts,
            node_executor=node_executor,
            skip_live_check=skip_live_check,
            recording_session_id=recording_session_id,
            exploratory_grant=exploratory_grant,
        )

    scn = _ensure_scenario_saved_for_execution(raw_or_id)
    if exec_mode == "selected":
        sub = validate_selected_subset(scn, list(selected_node_ids or []))
        if not sub["valid"]:
            raise ValueError(sub["message"])

    exec_scn_pre = expand_scenario_blueprints(scn)
    expanded_sel = _expand_selected_node_ids(exec_scn_pre, selected_node_ids)
    active_nodes_pre = [n for n in exec_scn_pre["nodes"] if (exec_mode != "selected" or n["id"] in set(expanded_sel))]
    devs_now = {d["id"]: d for d in wb.devices()}
    exec_cls, _ = _resolve_execution_channel_and_executor(
        active_nodes_pre, devs_now, node_executor=node_executor, skip_live_check=skip_live_check,
    )

    val, binding, bindings = _validation_for_execution(
        scn, exploratory_grant, skip_live_check, mode=exec_mode, iterations=iterations,
        selected_node_ids=selected_node_ids,
    )
    if not val["valid"]:
        raise ValueError("; ".join(e["message"] for e in val["errors"]))

    exec_scn = expand_scenario_blueprints(scn)
    expanded_sel = _expand_selected_node_ids(exec_scn, selected_node_ids)
    srun_id = f"srun-{uuid.uuid4().hex[:12]}"
    ts = wb.now()
    active_nodes = [n for n in exec_scn["nodes"] if (exec_mode != "selected" or n["id"] in set(expanded_sel))]
    bp_used = {
        n["id"]: n["blueprint_provenance"]
        for n in active_nodes
        if isinstance(n.get("blueprint_provenance"), dict)
    }
    active_ids = {node["id"] for node in active_nodes}
    active_edges = [edge for edge in exec_scn["edges"] if edge["from"] in active_ids and edge["to"] in active_ids]
    waves, _ = _topological_waves(active_nodes, active_edges)
    init_excluded = [
        {
            "id": n["id"],
            "node_id": n["id"],
            "label": str(n.get("label") or n.get("action_id") or n["id"]),
            "app_id": str(n.get("app_id") or ""),
            "action_id": str(n.get("action_id") or ""),
            "device_id": str(n.get("device_id") or ""),
            "reason": "excluded_by_selection",
        }
        for n in scn["nodes"]
        if n["id"] not in {nid for wave in waves for nid in wave}
    ]
    init_fit = {
        "execution_mode": exec_mode,
        "execution_channel": exec_cls["execution_channel"],
        "is_synthetic_simulation": exec_cls["is_synthetic_simulation"],
        "ordered_node_ids": [nid for wave in waves for nid in wave],
        "owner_protocol": 1,
        "iterations_requested": max(1, min(50, int(iterations or 1))) if exec_mode == "repeat" else 1,
        "selected_node_ids": list(selected_node_ids or []),
        "expanded_selected_node_ids": expanded_sel if exec_mode == "selected" else [],
        "excluded_node_ids": [x["id"] for x in init_excluded],
        "excluded_nodes": init_excluded,
        "blueprint_nodes": bp_used,
        "fingerprint": val["fingerprint"],
        "exploratory_version_drift": bool(binding),
        "authorised_fingerprint": val["fingerprint"] if binding else "",
        "exploratory_scope": binding,
    }
    with ExitStack() as owner:
        owner.enter_context(claim_scenario_owner(wb.DATA, srun_id))
        try:
            import session_recorder
            bound_recording = session_recorder.attach_execution("scenario_run", srun_id, recording_session_id)
        except Exception:
            bound_recording = ""
        if bound_recording:
            init_fit["recording_session_id"] = bound_recording
        with wb.transaction() as db:
            db.execute(
                """INSERT OR IGNORE INTO scenario_revisions(scenario_id, revision, name, body, saved_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (scn["id"], scn.get("revision", 1), scn.get("name", "Untitled scenario"), json.dumps(scn, ensure_ascii=False), ts),
            )
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, ?, 'running', ?, 'Executing scenario...', ?, ?)""",
                (srun_id, scn["id"], scn.get("revision", 1), ts, json.dumps(val), json.dumps(init_fit)),
            )
            for n in active_nodes:
                db.execute(
                    "INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state) VALUES (?, ?, ?, 1, 'pending')",
                    (srun_id, n["id"], n["device_id"]),
                )
        cancel_ev = ExecutionStop()
        with _SCENARIO_LOCK:
            _ACTIVE_SCENARIO_RUNS[srun_id] = {"cancel": cancel_ev}

        kwargs = {
            "node_executor": node_executor,
            "mode": exec_mode,
            "iterations": iterations,
            "selected_node_ids": selected_node_ids,
            "fingerprint": val["fingerprint"],
            "exploratory_scope": binding,
            "exploratory_bindings": bindings,
            "skip_live_check": skip_live_check,
        }
        assigned = {n.get(field) for n in active_nodes for field in ("device_id", "target_device_id")} - {"", None}
        device_serials = {d["id"]: d.get("serial", "") for d in wb.devices() if d["id"] in assigned}
        args = (srun_id, exec_scn, cancel_ev, device_serials)
        worker_owner = owner.pop_all()
        if synchronous:
            _run_with_device_ownership(*args, owner=worker_owner, **kwargs)
        else:
            try:
                thread = threading.Thread(target=_run_with_device_ownership, args=args,
                                          kwargs=kwargs | {"owner": worker_owner}, daemon=True)
                thread.start()
            except Exception:
                worker_owner.close()
                with _SCENARIO_LOCK:
                    _ACTIVE_SCENARIO_RUNS.pop(srun_id, None)
                wb.recover_scenario_owners()
                raise
    return get_scenario_run(srun_id)


def start_scenario_run(raw_or_id: dict | str, *, synchronous: bool = False,
                       node_executor=None, skip_live_check: bool = False) -> dict:
    """Validate, persist, and execute a scenario across its assigned devices."""
    return start_scenario_execution(
        raw_or_id,
        mode="complete",
        synchronous=synchronous,
        node_executor=node_executor,
        skip_live_check=skip_live_check,
    )


def list_scenario_runs(scenario_id: str) -> list[dict]:
    with wb.transaction() as db:
        return [dict(row) for row in db.execute(
            """SELECT id, scenario_revision, state, started_at, ended_at, summary
               FROM scenario_runs WHERE scenario_id = ? ORDER BY started_at DESC, id DESC LIMIT 100""",
            (scenario_id,),
        )]


def list_all_scenario_runs(
    *,
    q: str = "",
    status: str = "",
    review: str = "",
    channel: str = "",
    scenario_id: str = "",
    limit: int = 200,
) -> dict:
    """Return cross-scenario execution history with practitioner review and revision status."""
    with wb.transaction() as db:
        rows = db.execute(
            """SELECT r.id, r.scenario_id, r.scenario_revision, r.state, r.started_at, r.ended_at,
                      r.summary, r.fitness_json, r.validation_json, r.run_ids_json,
                      rev.name AS rev_name, rev.body AS rev_body,
                      scn.name AS cur_name, scn.revision AS cur_revision
               FROM scenario_runs r
               LEFT JOIN scenario_revisions rev
                 ON rev.scenario_id = r.scenario_id AND rev.revision = r.scenario_revision
               LEFT JOIN scenarios scn
                 ON scn.id = r.scenario_id
               ORDER BY r.started_at DESC, r.rowid DESC"""
        ).fetchall()
        srun_ids = [str(r["id"]) for r in rows]
        node_rows_by_srun: dict[str, list[dict]] = {}
        if srun_ids:
            placeholders = ",".join("?" for _ in srun_ids)
            for nr in db.execute(
                f"""SELECT scenario_run_id, node_id, device_id, state, run_id, screenshot_path, gtl_log
                    FROM scenario_node_runs WHERE scenario_run_id IN ({placeholders}) ORDER BY rowid""",
                tuple(srun_ids),
            ).fetchall():
                node_rows_by_srun.setdefault(str(nr["scenario_run_id"]), []).append(dict(nr))

    devs_by_id = {d["id"]: d for d in wb.devices()}
    items: list[dict] = []
    summary_counts = {
        "all": 0,
        "needs_review": 0,
        "failed": 0,
        "cancelled": 0,
        "incomplete": 0,
        "confirmed": 0,
        "rejected": 0,
        "synthetic": 0,
    }
    for r in rows:
        sid = str(r["id"])
        fit = json.loads(r["fitness_json"] or "{}")
        val = json.loads(r["validation_json"] or "{}")
        st = str(r["state"] or "")
        exec_mode = str(fit.get("execution_mode") or "complete")
        r_nodes = node_rows_by_srun.get(sid, [])
        fit_prov = fit.get("provenance") if isinstance(fit.get("provenance"), dict) else {}
        fit_ch = str(fit.get("execution_channel") or "").strip().lower()
        if fit_ch not in {"synthetic", "physical"}:
            inferred_syn = any(
                isinstance((fit_prov.get(nid) or {}).get("configuration_snapshot"), dict)
                and bool((fit_prov.get(nid) or {})["configuration_snapshot"].get("is_synthetic"))
                for nid in (fit.get("ordered_node_ids") or [])
            )
            fit_ch = "synthetic" if inferred_syn else "physical"
        is_syn = bool(fit.get("is_synthetic_simulation") or fit_ch == "synthetic")

        all_rids: list[str] = [str(x or "") for x in json.loads(r["run_ids_json"] or "[]")]
        for nr in r_nodes:
            if nr.get("run_id"):
                all_rids.append(str(nr["run_id"]))
        for att in fit.get("attempt_history") or []:
            if isinstance(att, dict) and att.get("run_id"):
                all_rids.append(str(att["run_id"]))
        for rep_entries in (fit.get("node_repetition_outcomes") or {}).values():
            if isinstance(rep_entries, list):
                for rep in rep_entries:
                    if isinstance(rep, dict) and rep.get("run_id"):
                        all_rids.append(str(rep["run_id"]))
        rev_counts, rev_status, rev_summary, _ = _collect_reviews_for_run_ids(all_rids)
        verif_st = _reconcile_verification_status(st, rev_status, rev_counts)
        outstanding = int(rev_counts.get("awaiting_review", 0) + rev_counts.get("inconclusive", 0))

        rev_body_name = ""
        if r["rev_body"]:
            try:
                rev_body_name = str(json.loads(r["rev_body"]).get("name") or "")
            except (ValueError, TypeError):
                rev_body_name = ""
        scn_name = str(
            (r["rev_name"] or "")
            or rev_body_name
            or (r["cur_name"] or "")
            or (fit.get("scenario_name") or "")
            or "Untitled scenario"
        )
        cur_rev = int(r["cur_revision"]) if r["cur_revision"] is not None else None
        run_rev = int(r["scenario_revision"]) if r["scenario_revision"] is not None else None
        scn_deleted = r["cur_revision"] is None
        scn_modified = bool(not scn_deleted and cur_rev is not None and run_rev is not None and cur_rev != run_rev)

        dev_labels: list[str] = []
        seen_devs: set[str] = set()
        for nr in r_nodes:
            nid = str(nr.get("node_id") or "")
            snap = (fit_prov.get(nid) or {}).get("configuration_snapshot") if isinstance(fit_prov.get(nid), dict) else None
            did = str(nr.get("device_id") or (snap.get("device_id") if isinstance(snap, dict) else "") or "")
            lbl = str(
                (snap.get("device_alias") if isinstance(snap, dict) else "")
                or (snap.get("device_label") if isinstance(snap, dict) else "")
                or (devs_by_id.get(did, {}).get("alias") if did else "")
                or did
            ).strip()
            if lbl and lbl not in seen_devs:
                seen_devs.add(lbl)
                dev_labels.append(lbl)
        if not dev_labels and isinstance(val.get("role_bindings"), dict):
            for did in val["role_bindings"].values():
                lbl = str(devs_by_id.get(str(did), {}).get("alias") or did or "").strip()
                if lbl and lbl not in seen_devs:
                    seen_devs.add(lbl)
                    dev_labels.append(lbl)

        outcome_counts = _outcome_counts(nr["state"] for nr in r_nodes)
        if exec_mode == "step":
            rem = max(0, int(fit.get("steps_total", len(r_nodes)) or len(r_nodes)) - len(r_nodes))
            if rem:
                outcome_counts["pending" if st in {"paused", "running", "cancelling"} else "not_attempted"] += rem
        planned_total = max(len(fit.get("ordered_node_ids") or []), len(r_nodes), sum(outcome_counts.values()))
        run_active = st in {"running", "cancelling", "paused"}
        elapsed_ms = _elapsed_ms(str(r["started_at"] or ""), str(r["ended_at"] or ""), active=run_active)
        has_partial = any(
            bool(nr.get("screenshot_path") or nr.get("gtl_log"))
            for nr in r_nodes
        ) or any(
            isinstance(att, dict) and bool(att.get("evidence_persisted"))
            for att in (fit.get("attempt_history") or [])
        )

        is_incomplete = st in {"running", "cancelling", "paused", "completed_with_review"}
        is_cancelled = st == "cancelled"
        is_failed = st == "failed" or outcome_counts.get("failed", 0) > 0
        is_needs_review = outstanding > 0 or st in {"completed_with_review", "paused"} or verif_st in {"needs_review", "returned_unconfirmed"}
        is_confirmed = verif_st in {"confirmed_passed", "verified_passed"} and not is_needs_review and rev_counts.get("contradicted", 0) == 0
        is_rejected = verif_st == "rejected" or rev_counts.get("contradicted", 0) > 0

        summary_counts["all"] += 1
        if is_needs_review:
            summary_counts["needs_review"] += 1
        if is_failed:
            summary_counts["failed"] += 1
        if is_cancelled:
            summary_counts["cancelled"] += 1
        if is_incomplete:
            summary_counts["incomplete"] += 1
        if is_confirmed:
            summary_counts["confirmed"] += 1
        if is_rejected:
            summary_counts["rejected"] += 1
        if is_syn:
            summary_counts["synthetic"] += 1

        items.append({
            "id": sid,
            "scenario_id": str(r["scenario_id"]),
            "scenario_name": scn_name,
            "scenario_revision": run_rev or 1,
            "scenario_current_revision": cur_rev,
            "scenario_deleted": scn_deleted,
            "scenario_modified": scn_modified,
            "scenario_revision_available": bool(r["rev_body"] is not None),
            "state": st,
            "execution_mode": exec_mode,
            "execution_channel": fit_ch,
            "is_synthetic_simulation": is_syn,
            "started_at": str(r["started_at"] or ""),
            "ended_at": str(r["ended_at"] or ""),
            "elapsed_ms": elapsed_ms,
            "summary": str(r["summary"] or ""),
            "devices": dev_labels,
            "planned_total": planned_total,
            "step_count": len(r_nodes),
            "outcome_counts": outcome_counts,
            "review_counts": rev_counts,
            "review_status": rev_status,
            "review_summary": rev_summary,
            "verification_status": verif_st,
            "outstanding_reviews": outstanding,
            "has_partial_evidence": has_partial,
            "run_ids": list(dict.fromkeys(x for x in all_rids if x)),
        })

    scn_filter = str(scenario_id or "").strip()
    ch_filter = str(channel or "").strip().lower()
    st_filter = str(status or "").strip().lower()
    rev_filter = str(review or "").strip().lower()
    q_filter = str(q or "").strip().lower()
    max_items = max(1, min(500, int(limit or 200)))

    filtered: list[dict] = []
    for item in items:
        if scn_filter and item["scenario_id"] != scn_filter:
            continue
        if ch_filter in {"physical", "synthetic"} and item["execution_channel"] != ch_filter:
            continue
        if st_filter == "completed" and item["state"] != "completed":
            continue
        elif st_filter == "failed" and not (item["state"] == "failed" or item["outcome_counts"].get("failed", 0) > 0):
            continue
        elif st_filter == "cancelled" and item["state"] != "cancelled":
            continue
        elif st_filter == "incomplete" and item["state"] not in {"running", "cancelling", "paused", "completed_with_review"}:
            continue
        elif st_filter == "needs_review" and not (
            item["outstanding_reviews"] > 0
            or item["state"] in {"completed_with_review", "paused"}
            or item["verification_status"] in {"needs_review", "returned_unconfirmed"}
        ):
            continue
        elif st_filter == "confirmed" and not (
            item["verification_status"] in {"confirmed_passed", "verified_passed"}
            and item["outstanding_reviews"] == 0
            and item["review_counts"].get("contradicted", 0) == 0
        ):
            continue
        elif st_filter == "rejected" and not (
            item["verification_status"] == "rejected" or item["review_counts"].get("contradicted", 0) > 0
        ):
            continue

        if rev_filter == "pending" and item["outstanding_reviews"] <= 0:
            continue
        elif rev_filter == "rejected" and item["review_counts"].get("contradicted", 0) <= 0:
            continue
        elif rev_filter == "confirmed" and item["review_counts"].get("confirmed", 0) <= 0:
            continue
        elif rev_filter == "verified" and item["review_counts"].get("independently_verified", 0) <= 0:
            continue

        if q_filter:
            hay = " ".join([
                item["scenario_name"],
                " ".join(item["devices"]),
                item["summary"],
                item["execution_mode"],
                item["state"],
                item["verification_status"],
                item["id"],
            ]).lower()
            if q_filter not in hay:
                continue
        filtered.append(item)

    return {
        "items": filtered[:max_items],
        "total": len(items),
        "filtered_total": len(filtered),
        "summary_counts": summary_counts,
    }


def duplicate_historical_scenario(srun_id: str, *, new_name: str = "") -> dict:
    """Create a new editable scenario cloned strictly from a run's preserved scenario revision."""
    if not str(srun_id or "").strip():
        raise ValueError("Execution run ID is required.")
    with wb.transaction() as db:
        row = db.execute(
            "SELECT id, scenario_id, scenario_revision FROM scenario_runs WHERE id = ?",
            (srun_id,),
        ).fetchone()
        if not row:
            raise LookupError("Scenario execution record not found.")
        rev_row = db.execute(
            "SELECT name, body, saved_at FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
            (row["scenario_id"], row["scenario_revision"]),
        ).fetchone()
        if not rev_row or not rev_row["body"]:
            raise LookupError(
                f"Historical scenario revision r{row['scenario_revision']} snapshot is not available for duplication."
            )
    try:
        snapshot = json.loads(rev_row["body"])
    except (ValueError, TypeError) as err:
        raise ValueError("Preserved scenario revision snapshot is corrupted.") from err
    if not isinstance(snapshot, dict):
        raise ValueError("Preserved scenario revision snapshot is invalid.")
    clone = dict(snapshot)
    orig_name = str(clone.get("name") or rev_row["name"] or "Untitled scenario").strip()
    run_rev = int(row["scenario_revision"] or 1)
    for k in ("id", "revision", "created_at", "updated_at"):
        clone.pop(k, None)
    desired_name = str(new_name or "").strip() or f"{orig_name} (copy from r{run_rev})"
    clone["name"] = desired_name[:120]
    saved = save_scenario(clone)
    return {
        **saved,
        "source_run_id": row["id"],
        "source_scenario_id": row["scenario_id"],
        "source_scenario_revision": run_rev,
    }


_TIMING_BOUNDARIES_NOTE = (
    "Host start and runner return timestamps reflect the workstation clock and do not prove "
    "the exact moment an on-device activity occurred. total_elapsed_ms measures host step "
    "start-to-finish (including setup/import); runner_duration_ms measures in-runner execution; "
    "unmeasured phases stay null."
)

_TIMESTAMP_PROVENANCE_LABELS = {
    "host_utc": "Host workstation clock (UTC)",
    "host_filesystem_mtime": "File modification time (host filesystem)",
    "native_puma_utc": "Native PUMA recorded timestamp",
    "device_reported_utc": "Device-reported clock",
    "unavailable": "Not recorded",
}


def _artifact_timestamp_entry(art: dict) -> dict:
    name = str(art.get("name") or (Path(art["path"]).name if art.get("path") else "artefact"))
    kind = str(art.get("kind") or "Artifact")
    captured = str(art.get("captured_at") or "").strip()
    prov = str(art.get("timestamp_provenance") or "").strip()
    if captured:
        if not prov:
            prov = "native_puma_utc"
    else:
        mtime_rec = str(art.get("mtime_utc") or "").strip()
        if mtime_rec:
            captured = mtime_rec
            prov = prov or "host_filesystem_mtime"
        elif art.get("path"):
            try:
                p = Path(str(art["path"]))
                if p.is_file():
                    captured = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
                    prov = "host_filesystem_mtime"
            except OSError:
                pass
    if not captured:
        prov = "unavailable"
    return {
        "name": name,
        "kind": kind,
        "captured_at": captured,
        "provenance": prov,
        "provenance_label": _TIMESTAMP_PROVENANCE_LABELS.get(prov, prov or "Not recorded"),
    }


def _build_attempt_timing(
    *,
    started_at: str,
    ended_at: str,
    state: str,
    run_id: str = "",
    attempt_id: str = "",
    run_obj: dict | None = None,
    artifacts: list | None = None,
    diag_timing: dict | None = None,
    diag: dict | None = None,
    screenshot_path: str = "",
) -> dict:
    dt_map = diag_timing if isinstance(diag_timing, dict) else {}
    d_map = diag if isinstance(diag, dict) else {}
    raw_runner_dur = dt_map.get("runner_duration_ms")
    if type(raw_runner_dur) is not int:
        raw_runner_dur = d_map.get("duration_ms") if type(d_map.get("duration_ms")) is int else None

    art_ts_list: list[dict] = []
    seen_art_names: set[str] = set()
    for art in artifacts or []:
        if not isinstance(art, dict):
            continue
        entry = _artifact_timestamp_entry(art)
        art_ts_list.append(entry)
        seen_art_names.add(entry["name"])

    if screenshot_path and not any(a["kind"] == "Screenshot" and a["captured_at"] for a in art_ts_list):
        p = Path(str(screenshot_path))
        if p.name not in seen_art_names:
            try:
                if p.is_file():
                    captured = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
                    art_ts_list.append({
                        "name": p.name,
                        "kind": "Screenshot",
                        "captured_at": captured,
                        "provenance": "host_filesystem_mtime",
                        "provenance_label": _TIMESTAMP_PROVENANCE_LABELS["host_filesystem_mtime"],
                    })
            except OSError:
                pass

    shot_entry = next((a for a in art_ts_list if a["kind"] == "Screenshot" and a["captured_at"]), None)
    r_meta = (run_obj.get("metadata") if isinstance(run_obj, dict) and isinstance(run_obj.get("metadata"), dict) else {})
    native_started = str((run_obj or {}).get("started") or "").strip()
    native_ended = str((run_obj or {}).get("ended") or "").strip()
    device_reported = str(r_meta.get("device_reported_utc") or "").strip()
    resolved_attempt_id = str(attempt_id or (run_obj or {}).get("attempt_id") or "").strip()

    s_at = str(started_at or "").strip()
    e_at = str(ended_at or "").strip()
    return {
        "started_at": s_at,
        "ended_at": e_at,
        "total_elapsed_ms": _elapsed_ms(s_at, e_at, active=(state == "running")),
        "runner_duration_ms": raw_runner_dur,
        "navigation_ms": dt_map.get("navigation_ms") if type(dt_map.get("navigation_ms")) is int else None,
        "activity_ms": dt_map.get("activity_ms") if type(dt_map.get("activity_ms")) is int else None,
        "evidence_ms": dt_map.get("evidence_ms") if type(dt_map.get("evidence_ms")) is int else None,
        "timestamp_source": "host_utc",
        "timestamp_source_label": _TIMESTAMP_PROVENANCE_LABELS["host_utc"],
        "timing_boundaries": _TIMING_BOUNDARIES_NOTE,
        "run_id": str(run_id or "").strip(),
        "attempt_id": resolved_attempt_id,
        "native_puma_started_at": native_started,
        "native_puma_ended_at": native_ended,
        "native_puma_provenance_label": _TIMESTAMP_PROVENANCE_LABELS["native_puma_utc"] if (native_started or native_ended) else "",
        "device_reported_at": device_reported,
        "device_reported_provenance_label": _TIMESTAMP_PROVENANCE_LABELS["device_reported_utc"] if device_reported else "",
        "screenshot_captured_at": shot_entry["captured_at"] if shot_entry else "",
        "screenshot_timestamp_provenance": shot_entry["provenance"] if shot_entry else "",
        "screenshot_timestamp_provenance_label": shot_entry["provenance_label"] if shot_entry else "",
        "artifact_timestamps": art_ts_list,
    }

_STAGE_LABELS = {
    "pre_activity_navigation": "Pre-activity navigation",
    "pre_activity_not_started": "Pre-activity (not started)",
    "activity_attempted": "Activity attempted",
    "activity_returned": "Activity returned",
    "activity_observed_completed": "Completed",
    "compile": "Compilation",
    "dispatched": "Dispatched",
}


def _execution_stage_label(stage: str, state: str = "") -> str:
    st = str(stage or "").strip()
    if st in _STAGE_LABELS:
        return _STAGE_LABELS[st]
    if st:
        return st.replace("_", " ").capitalize()
    s = str(state or "").strip().lower()
    if s in {"pending", "running", "skipped", "cancelled"}:
        return s.capitalize()
    if s == "passed":
        return "Completed"
    return "Unknown"


def _parse_utc_dt(value: str) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _elapsed_ms(started_at: str, ended_at: str = "", *, active: bool = False) -> int | None:
    start_dt = _parse_utc_dt(started_at)
    if start_dt is None:
        return None
    if ended_at:
        end_dt = _parse_utc_dt(ended_at)
        if end_dt is None:
            return None
    elif active:
        end_dt = datetime.now(timezone.utc)
    else:
        return None
    return max(0, int((end_dt - start_dt).total_seconds() * 1000))


def _resolve_app_name(app_id: str, defs: dict, fallback_name: str = "") -> str:
    aid = str(app_id or "").strip()
    if aid and isinstance(defs, dict) and aid in defs and defs[aid].get("name"):
        return str(defs[aid]["name"])
    wb_apps = getattr(wb, "APPS", None)
    if aid and isinstance(wb_apps, dict) and aid in wb_apps:
        entry = wb_apps[aid]
        if isinstance(entry, (tuple, list)) and entry:
            return str(entry[0])
        if isinstance(entry, dict) and entry.get("name"):
            return str(entry["name"])
        if isinstance(entry, str) and entry:
            return entry
    if aid and aid in evidence.APPS:
        return str(evidence.APPS[aid][0])
    if fallback_name:
        return str(fallback_name)
    if aid:
        return aid.replace("_", " ").title()
    return ""


def _build_evidence_items(diag: dict, node: dict, artifacts: list | None = None, run_id: str = "") -> list[dict]:
    items: list[dict] = []
    seen_urls: set[str] = set()

    def _add(kind: str, label: str, url: str) -> None:
        if not url or url in seen_urls:
            return
        seen_urls.add(url)
        sep = "&" if "?" in url else "?"
        items.append({
            "kind": kind,
            "label": label,
            "url": url,
            "download_url": f"{url}{sep}download=1",
        })

    if run_id and artifacts:
        for index, art in enumerate(artifacts):
            if not isinstance(art, dict):
                continue
            art_kind = str(art.get("kind") or "")
            name = str(art.get("name") or (Path(art["path"]).name if art.get("path") else ""))
            suffix = Path(name).suffix.lower() if name else ""
            url = f"/api/capture/{run_id}/{index}"
            if art_kind == "Screenshot" and suffix in {".png", ".jpg", ".jpeg"}:
                _add("screenshot", f"Screenshot ({name})" if name else "Screenshot", url)
            elif art_kind == "UI hierarchy" and suffix == ".xml":
                _add("ui_hierarchy", f"UI hierarchy ({name})" if name else "UI hierarchy", url)
            elif art_kind == "Log" and name in {"puma_gtl.log", "puma_native_gtl.log"}:
                _add("gtl", f"GTL log ({name})", url)

    shot_url = str(diag.get("screenshot_url") or node.get("screenshot_url") or "")
    if shot_url:
        _add("screenshot", "Screenshot", shot_url)
    xml_url = str(diag.get("ui_hierarchy_url") or "")
    if xml_url:
        _add("ui_hierarchy", "UI hierarchy", xml_url)
    gtl_url = str(diag.get("gtl_log_url") or "")
    if gtl_url:
        _add("gtl", "GTL log", gtl_url)
    return items


def _load_corroborating_ui_xml(artifacts: list | None, diag: dict) -> str:
    raw_xml = str(diag.get("ui_xml") or "")
    if raw_xml:
        return raw_xml[:2_000_000]
    candidates: list[Path] = []
    if diag.get("ui_hierarchy_path"):
        candidates.append(Path(str(diag["ui_hierarchy_path"])))
    for art in artifacts or []:
        if not isinstance(art, dict):
            continue
        p_str = str(art.get("path") or "")
        if not p_str:
            continue
        if Path(p_str).suffix.lower() == ".xml" or art.get("kind") == "UI hierarchy":
            candidates.append(Path(p_str))
    for path in candidates:
        try:
            if path.is_file() and path.stat().st_size <= 2_500_000:
                return path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
    return ""


def _detect_known_compatibility_issue(
    app_id: str,
    exec_stage: str,
    is_runtime_state_mismatch: bool,
    artifacts: list | None,
    diag: dict,
) -> dict | None:
    """Identify a known selector incompatibility ONLY when captured UI hierarchy corroborates it."""
    pkg = str(diag.get("package") or diag.get("foreground_package") or "")
    is_maps = (app_id == "google_maps") or (pkg == "com.google.android.apps.maps")
    if not is_maps or not is_runtime_state_mismatch:
        return None
    if exec_stage not in {"pre_activity_navigation", "pre_activity_not_started"}:
        return None

    xml_text = _load_corroborating_ui_xml(artifacts, diag)
    if not xml_text or "<!ENTITY" in xml_text:
        return None

    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(xml_text)
    except Exception:
        return None

    has_explore_tab = False
    omnibox_nodes: list[Any] = []
    for elem in root.iter():
        rid = str(elem.attrib.get("resource-id") or "")
        if rid == "com.google.android.apps.maps:id/explore_tab_strip_button":
            has_explore_tab = True
        if rid == "com.google.android.apps.maps:id/search_omnibox_text_box":
            omnibox_nodes.append(elem)

    if not (has_explore_tab and omnibox_nodes):
        return None
    if any(str(n.attrib.get("content-desc") or "").strip() == "Search here" for n in omnibox_nodes):
        return None

    return {
        "id": "UAT-DEF-001",
        "title": "Matches known compatibility issue",
        "summary": (
            "Captured UI hierarchy confirms the Maps home search box "
            "(search_omnibox_text_box) is present without the pinned 'Search here' label."
        ),
        "detail": (
            "Automatic retry will not resolve this selector mismatch on this Google Maps build. "
            "The official Native PUMA integration remains unmodified pending candidate patch qualification."
        ),
        "retry_will_not_resolve": True,
        "corroborated_by_hierarchy": True,
    }


def build_node_diagnostic_summary(
    node: dict,
    diag: dict,
    meta: dict,
    *,
    artifacts: list | None = None,
    run_id: str = "",
) -> dict:
    """Build practitioner-oriented structured diagnostics and safe recovery guidance for a node or step."""
    node = node if isinstance(node, dict) else {}
    diag = diag if isinstance(diag, dict) else {}
    meta = meta if isinstance(meta, dict) else {}

    state = str(node.get("state") or node.get("status") or "").strip().lower()
    exec_stage = str(diag.get("execution_stage") or "").strip()
    outcome_status = str(
        diag.get("outcome_status")
        or node.get("outcome_status")
        or node.get("execution_disposition")
        or ""
    ).strip()
    exc_type = str(diag.get("exception_type") or "")
    exc_msg = str(diag.get("exception_message") or "")
    err_blob = " ".join(
        str(v or "") for v in (
            exc_type, exc_msg, node.get("error"), node.get("outcome"), node.get("observation"),
        )
    )
    err_low = err_blob.lower()
    transport_failed = bool(diag.get("transport_failure"))
    term_reason = str(diag.get("termination_reason") or "").strip().lower()

    if exec_stage in {"activity_attempted", "activity_returned", "activity_observed_completed"}:
        activity_started: bool | None = True
    elif (
        exec_stage in {"pre_activity_navigation", "pre_activity_not_started"}
        or outcome_status in {"pre_activity_not_started", "interruption_blocked", "branch_not_selected"}
        or state in {"skipped", "pending"}
    ):
        activity_started = False
    else:
        activity_started = None

    if activity_started is False:
        if state == "cancelled" or outcome_status == "cancelled":
            activity_started_text = "The intended action was not started before cancellation."
        elif state == "skipped":
            activity_started_text = "The intended action was skipped and did not start."
        elif state == "pending":
            activity_started_text = "The intended action has not started yet."
        else:
            activity_started_text = "The intended action was not started before failure."
    elif activity_started is True:
        expected_end_chk = str(diag.get("predicted_end_state") or meta.get("expected_end_state") or "").strip()
        obs_states_chk = diag.get("observed_states") or []
        has_evidence_chk = bool(
            any(
                isinstance(a, dict) and (
                    a.get("kind") in {"Screenshot", "UI hierarchy"}
                    or (a.get("kind") == "Log" and "gtl" in str(a.get("name") or "").lower())
                )
                for a in (artifacts or ())
            )
            or diag.get("screenshot_url")
            or diag.get("ui_hierarchy_url")
            or diag.get("gtl_log_url")
            or node.get("screenshot_path")
        )
        if state == "failed" or outcome_status in {"uncertain_outcome", "partial_completion"}:
            activity_started_text = "Runner dispatched the activity step, but device outcome is unconfirmed."
        elif expected_end_chk and expected_end_chk in obs_states_chk:
            activity_started_text = (
                "Runner returned from the activity step and observed the expected UI state "
                "(awaiting practitioner confirmation)."
            )
        elif has_evidence_chk:
            activity_started_text = "Runner returned from the activity step with captured artefacts (awaiting practitioner review)."
        else:
            activity_started_text = "Runner returned from the activity step; device effect not yet verified."
    else:
        activity_started_text = "Whether the intended activity started cannot be established."

    is_uncertain = outcome_status in {"uncertain_outcome", "partial_completion"} or term_reason == "host_timeout"
    is_runtime_state_mismatch = (
        outcome_status == "runtime_state_mismatch"
        or "unknown state" in err_low
        or "state mismatch" in err_low
    )

    if state == "pending":
        headline = "Pending execution"
    elif state == "running":
        headline = "Executing on device"
    elif state == "skipped":
        headline = "Skipped (predecessor condition not met)"
    elif state == "cancelled" or outcome_status == "cancelled":
        headline = (
            "Cancelled after action started; reconciliation required"
            if activity_started is True else "Cancelled before action started"
        )
    elif transport_failed or outcome_status == "transport_unavailable":
        headline = (
            "Device connection lost before action started"
            if activity_started is False else "Device connection lost; outcome uncertain"
        )
    elif outcome_status == "interruption_blocked" or exc_type == "InterruptionError":
        headline = (
            "Interrupted before action started"
            if activity_started is False else "Interrupted during action; outcome uncertain"
        )
    elif is_runtime_state_mismatch:
        headline = "Could not recognise application state"
    elif outcome_status == "manual_checkpoint":
        headline = "Manual checkpoint awaiting practitioner confirmation"
    elif is_uncertain:
        headline = (
            "Timed out before runner reported a final result"
            if term_reason == "host_timeout"
            else "Action outcome uncertain; review evidence before retrying"
        )
    elif outcome_status == "pre_activity_not_started" or (state == "failed" and activity_started is False):
        if "install" in err_low or "version" in err_low:
            headline = "Preflight installation or version check failed"
        else:
            headline = "Failed before intended action started"
    elif state == "passed":
        headline = "Action returned; return check passed"
    elif state == "inconclusive":
        headline = "Action returned; confirmation pending"
    elif state == "failed":
        headline = "Action failed"
    else:
        headline = "Execution status recorded"

    installed_version = str(diag.get("app_version") or "")
    supported_version = str(diag.get("supported_version") or "")
    version_drift = bool(installed_version and supported_version and installed_version != supported_version)

    retry_allowed_safely = bool(
        activity_started is False
        and not is_uncertain
        and not transport_failed
        and not (is_runtime_state_mismatch and version_drift)
        and outcome_status not in {
            "interruption_blocked", "transport_unavailable", "manual_checkpoint", "cancelled", "branch_not_selected",
        }
        and state == "failed"
        and diag.get("retry_eligible") is not False
    )

    guidance_steps: list[str] = []
    if activity_started is True or activity_started is None or is_uncertain:
        retry_allowed_safely = False
        if state in {"passed", "inconclusive"} and not is_uncertain and not transport_failed:
            guidance_summary = (
                "Do not blindly retry: the action ran on the device. Review the captured evidence and record a practitioner verdict."
            )
            guidance_steps = [
                "Inspect the captured screenshot, UI hierarchy, or GTL log to confirm what occurred on the device.",
                "Record a practitioner review verdict (confirmed, contradicted, or inconclusive) rather than re-running.",
                "Only schedule a new attempt if you have confirmed a repeat will not duplicate ground-truth artefacts.",
            ]
        else:
            guidance_summary = (
                "Do not blindly retry: device effects may have already occurred. Reconcile handset state and captured evidence first."
            )
            guidance_steps = [
                "Check the physical device screen and captured screenshot/UI hierarchy to establish whether the action took effect.",
                "Inspect the GTL log and execution ledger for partial execution, timeouts, or transport errors.",
                "Record what you observed before deciding whether a fresh attempt is safe.",
            ]
    elif is_runtime_state_mismatch or exec_stage == "pre_activity_navigation":
        guidance_summary = (
            "Navigation failed before the intended action started. Inspect the captured screen and return the app to the expected screen manually rather than relying on blind automated retries."
        )
        guidance_steps = [
            "Open the captured screenshot and UI hierarchy XML to inspect the actual screen state.",
            "Return the application on the handset manually to the expected entry screen and dismiss any unexpected overlay.",
            "If the screen layout differs from the supported build, open Appium Inspector to compare selectors instead of blindly retrying.",
        ]
        if version_drift:
            guidance_steps.append(
                f"Installed version ({installed_version}) differs from supported version ({supported_version}); verify selector compatibility."
            )
    elif outcome_status == "interruption_blocked" or exc_type == "InterruptionError":
        guidance_summary = (
            "Execution halted safely before the action started due to a prompt or interruption policy gate."
        )
        guidance_steps = [
            "Inspect the captured screenshot and pending interruption details.",
            "Resolve the prompt manually on the device or review the interruption rule policy.",
            "Start a new run once the device is back on the expected screen.",
        ]
    elif transport_failed or outcome_status == "transport_unavailable":
        guidance_summary = (
            "Device or Appium transport failed before the intended action started."
        )
        guidance_steps = [
            "Verify the USB or wireless ADB connection and confirm the device is unlocked.",
            "Confirm the Appium UiAutomator2 server is reachable and ready.",
            "Re-run device discovery before starting a fresh attempt.",
        ]
    elif state in {"cancelled", "skipped", "pending"}:
        guidance_summary = "No action was started on the device for this step."
        guidance_steps = [
            "Review upstream step outcomes or cancellation details before scheduling a new run.",
        ]
    else:
        guidance_summary = "The step stopped before the intended action started."
        guidance_steps = [
            "Review the preflight or startup error details and confirm the expected app version is installed.",
            "Verify the device is ready before starting a new attempt.",
        ]

    app_id = str(meta.get("app_id") or node.get("app_id") or "")
    app_name = str(meta.get("app_name") or _resolve_app_name(app_id, {}) or "")
    action_id = str(meta.get("action_id") or node.get("action_id") or "")
    action_label = str(meta.get("label") or node.get("label") or action_id or node.get("node_id") or "")

    known_issue = _detect_known_compatibility_issue(
        app_id,
        exec_stage,
        is_runtime_state_mismatch,
        artifacts,
        diag,
    )
    if known_issue:
        retry_allowed_safely = False
        guidance_summary = (
            "Matches known compatibility issue (UAT-DEF-001). Automatic retry or returning to the home screen "
            "will not resolve this selector incompatibility on this Google Maps build."
        )
        guidance_steps = [
            "Open the captured UI hierarchy XML and screenshot to confirm the Explore home search box selector drift.",
            "Do not blindly retry against the unmodified Native integration.",
            "Consult the isolated Google Maps candidate qualification plan or test on a supported pinned build.",
        ]

    eff_run_id = str(run_id or node.get("run_id") or "")
    evidence_items = _build_evidence_items(diag, node, artifacts=artifacts, run_id=eff_run_id)
    params = dict(diag.get("parameters") or {}) if isinstance(diag.get("parameters"), dict) else {}

    return {
        "headline": headline,
        "app_id": app_id,
        "app_name": app_name,
        "action_id": action_id,
        "action_label": action_label,
        "execution_stage": exec_stage,
        "execution_stage_label": _execution_stage_label(exec_stage, state),
        "activity_started": activity_started,
        "activity_started_text": activity_started_text,
        "installed_version": installed_version,
        "supported_version": supported_version,
        "version_drift": version_drift,
        "known_compatibility_issue": known_issue,
        "parameters": params,
        "retry_allowed_safely": retry_allowed_safely,
        "recovery_guidance": {
            "retry_allowed_safely": retry_allowed_safely,
            "summary": guidance_summary,
            "steps": guidance_steps,
        },
        "evidence": evidence_items,
        "technical": {
            "exception_type": exc_type,
            "exception_message": exc_msg,
            "appium_error": str(diag.get("appium_error") or ""),
            "traceback": str(diag.get("traceback") or ""),
            "foreground_package": str(diag.get("foreground_package") or ""),
            "observed_states": list(diag.get("observed_states") or []),
            "expected_entry_state": str(node.get("expected_entry_state") or diag.get("predicted_entry_state") or ""),
            "expected_end_state": str(node.get("expected_end_state") or diag.get("predicted_end_state") or ""),
        },
    }


def _extract_action_id_from_case_id(case_id: str) -> str:
    m = re.match(r"^step-\d+-(.+)$", str(case_id or ""))
    return m.group(1) if m else ""


def get_scenario_run(srun_id: str) -> dict:
    with wb.transaction() as db:
        row = db.execute("SELECT * FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
        if not row:
            raise LookupError("Scenario run not found.")
        nodes = [dict(r) for r in db.execute(
            "SELECT * FROM scenario_node_runs WHERE scenario_run_id = ? ORDER BY rowid", (srun_id,),
        )]
        scn_cur_row = db.execute(
            "SELECT name, revision, body FROM scenarios WHERE id = ?", (row["scenario_id"],),
        ).fetchone()
        scn_rev_row = db.execute(
            "SELECT name, body, saved_at FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
            (row["scenario_id"], row["scenario_revision"]),
        ).fetchone()
        step_test_row = None
        if srun_id.startswith("srun-"):
            step_test_row = db.execute(
                "SELECT step_plan_json FROM scenario_tests WHERE id = ?", (srun_id[5:],),
            ).fetchone()
    res = dict(row)
    res["validation"] = json.loads(res.pop("validation_json", "{}") or "{}")
    res["validation"]["execution_status"] = res["state"]
    fit = json.loads(res.pop("fitness_json", "{}") or "{}")
    res["fitness"] = fit
    res["execution_mode"] = fit.get("execution_mode", "complete")
    fit_prov_tmp = fit.get("provenance") if isinstance(fit.get("provenance"), dict) else {}
    fit_channel = str(fit.get("execution_channel") or "").strip().lower()
    if fit_channel not in {"synthetic", "physical"}:
        inferred_syn = any(
            isinstance((fit_prov_tmp.get(nid) or {}).get("configuration_snapshot"), dict)
            and bool((fit_prov_tmp.get(nid) or {})["configuration_snapshot"].get("is_synthetic"))
            for nid in (fit.get("ordered_node_ids") or [])
        )
        fit_channel = "synthetic" if inferred_syn else "physical"
    res["execution_channel"] = fit_channel
    res["is_synthetic_simulation"] = bool(fit.get("is_synthetic_simulation") or fit_channel == "synthetic")
    res["iterations_requested"] = fit.get("iterations_requested", 1)
    res["iterations_completed"] = fit.get("iterations_completed", 0)
    res["verification_status"] = fit.get("verification_status", "")
    res["run_ids"] = json.loads(res.pop("run_ids_json", "[]") or "[]")
    by_id = {node["node_id"]: node for node in nodes}
    planned = fit.get("ordered_node_ids") or []
    if not planned:
        planned = [node["node_id"] for node in sorted(
            nodes, key=lambda node: (not node["started_at"], node["started_at"]),
        )]
    res["ordered_node_ids"] = list(dict.fromkeys([*planned, *by_id]))
    res["nodes"] = {nid: by_id[nid] for nid in res["ordered_node_ids"] if nid in by_id}
    counts = _outcome_counts(node["state"] for node in nodes)
    if res["execution_mode"] == "step":
        remaining = max(0, fit.get("steps_total", len(nodes)) - len(nodes))
        counts["pending" if res["state"] in {"paused", "running", "cancelling"} else "not_attempted"] += remaining
    res["outcome_counts"] = counts
    res["planned_total"] = max(len(res["ordered_node_ids"]), sum(counts.values()))
    all_device_aliases = {d["id"]: d.get("alias") or d["id"] for d in wb.devices()}
    cur_rev_num = int(scn_cur_row["revision"]) if scn_cur_row else None
    run_rev_num = int(res["scenario_revision"]) if res.get("scenario_revision") is not None else None
    res["scenario_current_revision"] = cur_rev_num
    res["scenario_deleted"] = bool(scn_cur_row is None)
    res["scenario_revision_available"] = bool(scn_rev_row is not None)
    res["scenario_revision_saved_at"] = str(scn_rev_row["saved_at"]) if scn_rev_row else ""
    res["is_historical_revision"] = bool(
        scn_cur_row is None or (cur_rev_num is not None and run_rev_num is not None and cur_rev_num != run_rev_num)
    )
    res["scenario_name"] = str(
        (scn_rev_row["name"] if scn_rev_row and scn_rev_row["name"] else "")
        or (scn_cur_row["name"] if scn_cur_row and scn_cur_row["name"] else "")
        or fit.get("scenario_name")
        or "Untitled scenario"
    )

    try:
        defs = action_catalog.definitions(wb.RESEARCH)
    except Exception:
        defs = {}

    raw_node_map: dict[str, dict] = {}
    exp_node_map: dict[str, dict] = {}
    scn_body_text = (scn_rev_row["body"] if scn_rev_row else None) or (scn_cur_row["body"] if scn_cur_row else None)
    if scn_body_text:
        try:
            scn_body = json.loads(scn_body_text)
            if not res.get("scenario_name") or res["scenario_name"] == "Untitled scenario":
                if scn_body.get("name"):
                    res["scenario_name"] = str(scn_body["name"])
            for n in scn_body.get("nodes") or []:
                if isinstance(n, dict) and n.get("id"):
                    raw_node_map[n["id"]] = n
            try:
                exp_body = expand_scenario_blueprints(scn_body)
            except Exception:
                exp_body = scn_body
            for n in exp_body.get("nodes") or []:
                if isinstance(n, dict) and n.get("id"):
                    exp_node_map[n["id"]] = n
        except (ValueError, TypeError):
            pass

    step_plan_map: dict[str, dict] = {}
    if step_test_row:
        try:
            for item in json.loads(step_test_row["step_plan_json"] or "[]"):
                if isinstance(item, dict) and item.get("node_id"):
                    step_plan_map[item["node_id"]] = item
        except (ValueError, TypeError):
            pass

    val_bp_steps: dict[str, dict] = {}
    for bp_nid, st_list in (res["validation"].get("blueprint_step_states") or {}).items():
        if isinstance(st_list, list):
            for st in st_list:
                if isinstance(st, dict) and st.get("expanded_node_id"):
                    val_bp_steps[st["expanded_node_id"]] = {**st, "source_blueprint_node_id": bp_nid}

    runs_by_id: dict[str, dict] = {}
    all_candidate_rids: list[str] = [str(node.get("run_id") or "") for node in nodes]
    all_candidate_rids.extend(str(rid or "") for rid in (res.get("run_ids") or []))
    for att in fit.get("attempt_history") or []:
        if isinstance(att, dict) and att.get("run_id"):
            all_candidate_rids.append(str(att["run_id"]))
    fit_rep_outcomes = fit.get("node_repetition_outcomes") if isinstance(fit.get("node_repetition_outcomes"), dict) else {}
    for rep_entries in fit_rep_outcomes.values():
        if isinstance(rep_entries, list):
            for rep_entry in rep_entries:
                if isinstance(rep_entry, dict) and rep_entry.get("run_id"):
                    all_candidate_rids.append(str(rep_entry["run_id"]))
    for rid in all_candidate_rids:
        if rid and rid not in runs_by_id:
            try:
                runs_by_id[rid] = wb.get_run(rid)
            except (ValueError, LookupError):
                pass

    fit_bp_nodes = fit.get("blueprint_nodes") if isinstance(fit.get("blueprint_nodes"), dict) else {}
    fit_node_descs = fit.get("node_descriptors") if isinstance(fit.get("node_descriptors"), dict) else {}
    fit_provenance = fit.get("provenance") if isinstance(fit.get("provenance"), dict) else {}
    node_diags = fit.get("node_diagnostics") if isinstance(fit.get("node_diagnostics"), dict) else {}
    historical_labels: dict[str, str] = {}
    participating_ids: list[str] = []
    seen_p_ids: set[str] = set()

    def _add_participating_device(did: Any) -> None:
        s = str(did or "").strip()
        if s and s not in seen_p_ids:
            seen_p_ids.add(s)
            participating_ids.append(s)

    for nid in res["ordered_node_ids"]:
        nr = res["nodes"].get(nid) or {}
        if nr.get("device_id"):
            _add_participating_device(nr.get("device_id"))
        _prov = fit_provenance.get(nid)
        if isinstance(_prov, dict):
            snap = _prov.get("configuration_snapshot")
            if isinstance(snap, dict) and snap.get("device_id"):
                sdid = str(snap["device_id"])
                _add_participating_device(sdid)
                if snap.get("device_alias"):
                    historical_labels[sdid] = str(snap["device_alias"])
        src_exp = exp_node_map.get(nid) or fit_node_descs.get(nid) or raw_node_map.get(nid) or step_plan_map.get(nid) or {}
        if isinstance(src_exp, dict) and src_exp.get("device_id"):
            _add_participating_device(src_exp.get("device_id"))

    for _nid, _prov in fit_provenance.items():
        if isinstance(_prov, dict):
            snap = _prov.get("configuration_snapshot")
            if isinstance(snap, dict) and snap.get("device_id"):
                sdid = str(snap["device_id"])
                _add_participating_device(sdid)
                if snap.get("device_alias"):
                    historical_labels.setdefault(sdid, str(snap["device_alias"]))

    res["historical_device_labels"] = historical_labels
    res["device_labels"] = {
        did: historical_labels.get(did) or all_device_aliases.get(did) or did
        for did in participating_ids
    }
    res["participating_devices"] = [
        {
            "id": did,
            "alias": res["device_labels"][did],
            "historical": did in historical_labels,
        }
        for did in participating_ids
    ]
    ordered_ids = res["ordered_node_ids"]
    step_total = len(ordered_ids)
    node_meta: dict[str, dict] = {}
    for idx, nid in enumerate(ordered_ids, 1):
        node_row = res["nodes"].get(nid) or {}
        rid = str(node_row.get("run_id") or "")
        run_obj = runs_by_id.get(rid)
        case_rows = list(run_obj.get("case_rows") or []) if run_obj else []
        case_row = case_rows[0] if case_rows else None
        src_node = (
            exp_node_map.get(nid)
            or fit_node_descs.get(nid)
            or raw_node_map.get(nid)
            or step_plan_map.get(nid)
            or val_bp_steps.get(nid)
            or {}
        )
        bp_prov = (
            fit_bp_nodes.get(nid)
            or (src_node.get("blueprint_provenance") if isinstance(src_node.get("blueprint_provenance"), dict) else None)
            or {}
        )
        app_id = str(src_node.get("app_id") or (run_obj.get("app_id") if run_obj else "") or "")
        action_id = str(
            src_node.get("action_id")
            or (_extract_action_id_from_case_id(case_row.get("id", "")) if case_row else "")
            or ""
        )
        label = str(
            src_node.get("label")
            or (case_row.get("action") if case_row else "")
            or action_id
            or nid
        )
        bp_node_id = str(bp_prov.get("source_blueprint_node_id") or src_node.get("source_blueprint_node_id") or "")
        bp_label = str(
            bp_prov.get("blueprint_name")
            or (raw_node_map.get(bp_node_id, {}).get("label") if bp_node_id else "")
            or ""
        )
        node_meta[nid] = {
            "node_id": nid,
            "label": label,
            "app_id": app_id,
            "app_name": _resolve_app_name(app_id, defs, fallback_name=str(run_obj.get("app_name") or "") if run_obj else ""),
            "action_id": action_id,
            "blueprint_node_id": bp_node_id,
            "blueprint_label": bp_label,
            "step_index": idx,
            "step_total": step_total,
        }
    res["node_meta"] = node_meta

    run_active = res.get("state") in {"running", "cancelling", "paused"}
    run_elapsed_ms = _elapsed_ms(res.get("started_at") or "", res.get("ended_at") or "", active=run_active)
    res["total_elapsed_ms"] = run_elapsed_ms
    res["timing_summary"] = {
        "total_elapsed_ms": run_elapsed_ms,
        "timestamp_source": "host_utc",
        "started_at": res.get("started_at") or "",
        "ended_at": res.get("ended_at") or "",
        "boundaries_note": _TIMING_BOUNDARIES_NOTE,
    }

    review_counts = {
        "confirmed": 0,
        "contradicted": 0,
        "inconclusive": 0,
        "awaiting_review": 0,
        "independently_verified": 0,
    }
    counted_review_rids: set[str] = set()
    current_node_id = ""
    current_stage = ""
    att_history_list = fit.get("attempt_history") if isinstance(fit.get("attempt_history"), list) else []

    def _build_review_obj(rid: str, run_obj: dict | None, *, node_state: str, diag_obj: dict,
                          expected_end: str, evidence_present: bool) -> dict | None:
        if not (rid and run_obj):
            return None
        case_rows = list(run_obj.get("case_rows") or [])
        case_row = case_rows[0] if case_rows else None
        obs_states = diag_obj.get("observed_states") or []
        if expected_end and expected_end in obs_states:
            expected_state_observed: bool | None = True
        elif node_state == "failed":
            expected_state_observed = False
        else:
            expected_state_observed = None
        pract_review = case_row.get("operator_review") if case_row else None
        indep_verified = bool(
            case_row and (case_row.get("independent_corroboration") or {}).get("corroborated")
        )
        return {
            "available": bool(run_obj.get("operator_review_available")),
            "run_id": rid,
            "attempt_id": str(run_obj.get("attempt_id") or ""),
            "step_id": str(case_row["id"]) if case_row else "",
            "subject_sha256": str(case_row.get("verification_subject_sha256") or "") if case_row else "",
            "execution_returned": bool(
                node_state in {"passed", "inconclusive"}
                or diag_obj.get("execution_stage") in {"activity_returned", "activity_observed_completed"}
            ),
            "expected_state_observed": expected_state_observed,
            "evidence_captured": bool(evidence_present),
            "practitioner_review": dict(pract_review) if isinstance(pract_review, dict) else None,
            "independently_verified": indep_verified,
        }

    def _tally_review_obj(rev_obj: dict | None) -> None:
        if not isinstance(rev_obj, dict):
            return
        rid = str(rev_obj.get("run_id") or "")
        if not rid or rid in counted_review_rids:
            return
        counted_review_rids.add(rid)
        if rev_obj.get("independently_verified"):
            review_counts["independently_verified"] += 1
        pract_review = rev_obj.get("practitioner_review")
        if isinstance(pract_review, dict):
            vo = str(pract_review.get("verification_outcome") or "")
            if vo in {"confirmed", "contradicted", "inconclusive"}:
                review_counts[vo] += 1
        elif rev_obj.get("available") and rev_obj.get("subject_sha256"):
            review_counts["awaiting_review"] += 1

    for nid in ordered_ids:
        node = res["nodes"].get(nid)
        if node is None:
            continue
        diag = node_diags.get(nid) if isinstance(node_diags.get(nid), dict) else {}
        meta = node_meta[nid]
        rid = str(node.get("run_id") or "")
        run_obj = runs_by_id.get(rid)
        artifacts = list(run_obj.get("artifacts") or []) if run_obj else []

        if not current_node_id and node.get("state") == "running":
            current_node_id = nid
            st = str(diag.get("execution_stage") or "")
            current_stage = _execution_stage_label(st, "running") if st else (str(node.get("outcome") or "") or "Running")

        diag_timing = diag.get("timing") if isinstance(diag.get("timing"), dict) else {}
        node["timing"] = _build_attempt_timing(
            started_at=str(node.get("started_at") or ""),
            ended_at=str(node.get("ended_at") or ""),
            state=str(node.get("state") or ""),
            run_id=rid,
            attempt_id=str((run_obj or {}).get("attempt_id") or ""),
            run_obj=run_obj,
            artifacts=artifacts,
            diag_timing=diag_timing,
            diag=diag,
            screenshot_path=str(node.get("screenshot_path") or ""),
        )

        diag_summary = build_node_diagnostic_summary(node, diag, meta, artifacts=artifacts, run_id=rid)
        node["diagnostic_summary"] = diag_summary
        prov_entry = fit_provenance.get(nid) if isinstance(fit_provenance.get(nid), dict) else {}
        snap_entry = prov_entry.get("configuration_snapshot") if isinstance(prov_entry.get("configuration_snapshot"), dict) else None
        node["configuration_snapshot"] = snap_entry
        if isinstance(prov_entry.get("intended_activity"), dict) and prov_entry["intended_activity"].get("available"):
            node["intended_activity"] = copy.deepcopy(prov_entry["intended_activity"])
        else:
            node["intended_activity"] = {
                "available": False,
                "summary": "",
                "compact": "",
                "unavailable_reason": "Intended activity details are unavailable for this historical execution.",
                "scenario_revision": run_rev_num,
                "source": "unavailable",
            }
        if snap_entry and snap_entry.get("device_alias"):
            node["device_label_snapshot"] = str(snap_entry["device_alias"])
        evidence_list = diag_summary["evidence"]
        node["evidence"] = evidence_list
        node["native_artifacts"] = [
            {
                "run_id": rid,
                "index": idx_a,
                "kind": str(art.get("kind") or "Artifact"),
                "name": str(art.get("name") or (Path(art["path"]).name if art.get("path") else f"artefact-{idx_a}")),
                "bytes": art.get("size") if art.get("size") is not None else art.get("bytes"),
                "sha256": str(art.get("sha256") or ""),
                "download_url": f"/api/runs/{rid}/artifacts/{idx_a}/download",
            }
            for idx_a, art in enumerate(artifacts)
            if isinstance(art, dict) and rid
        ]

        expected_end = (
            node.get("expected_end_state")
            or diag.get("predicted_end_state")
            or (step_plan_map.get(nid) or {}).get("expected_end_state")
            or ""
        )
        review_obj = _build_review_obj(
            rid, run_obj,
            node_state=str(node.get("state") or ""),
            diag_obj=diag,
            expected_end=expected_end,
            evidence_present=bool(evidence_list or node.get("screenshot_path")),
        )
        node["review"] = review_obj
        _tally_review_obj(review_obj)

        raw_reps = fit_rep_outcomes.get(nid)
        if not isinstance(raw_reps, list) or not raw_reps:
            raw_reps = [
                {
                    "iteration": att.get("iteration", 1),
                    "action_iteration": att.get("action_iteration", 1),
                    "action_iteration_total": att.get("action_iteration_total", 1),
                    "action_iteration_id": att.get("action_iteration_id", ""),
                    "attempt": att.get("attempt", 1),
                    "state": att.get("state", ""),
                    "outcome_status": att.get("outcome_status", ""),
                    "outcome": att.get("reason", ""),
                    "error": "",
                    "run_id": att.get("run_id", ""),
                    "started_at": att.get("started_at", ""),
                    "ended_at": att.get("ended_at", ""),
                    "evidence_persisted": bool(att.get("evidence_persisted")),
                    "exit_code": att.get("exit_code"),
                }
                for att in att_history_list
                if isinstance(att, dict) and att.get("node_id") == nid and att.get("attempted", True) is not False
            ]
        hydrated_reps: list[dict] = []
        for rep in raw_reps:
            if not isinstance(rep, dict):
                continue
            rep_entry = dict(rep)
            rep_rid = str(rep_entry.get("run_id") or "")
            rep_run_obj = runs_by_id.get(rep_rid)
            rep_rev = _build_review_obj(
                rep_rid, rep_run_obj,
                node_state=str(rep_entry.get("state") or ""),
                diag_obj={},
                expected_end=expected_end,
                evidence_present=bool(rep_run_obj and (rep_run_obj.get("artifacts") or rep_entry.get("evidence_persisted"))),
            )
            rep_entry["review"] = rep_rev
            rep_artifacts = (rep_run_obj or {}).get("artifacts") if rep_run_obj else None
            rep_entry["evidence"] = _build_evidence_items({}, {}, artifacts=rep_artifacts, run_id=rep_rid)
            rep_entry["timing"] = _build_attempt_timing(
                started_at=str(rep_entry.get("started_at") or ""),
                ended_at=str(rep_entry.get("ended_at") or ""),
                state=str(rep_entry.get("state") or ""),
                run_id=rep_rid,
                attempt_id=str(rep_entry.get("action_iteration_id") or (rep_run_obj or {}).get("attempt_id") or ""),
                run_obj=rep_run_obj,
                artifacts=list(rep_artifacts or []),
                diag_timing=diag_timing if (len(raw_reps) == 1 and rep_rid and rep_rid == rid) else None,
                diag=diag if (len(raw_reps) == 1 and rep_rid and rep_rid == rid) else None,
                screenshot_path=str(node.get("screenshot_path") or "") if (len(raw_reps) == 1 and rep_rid == rid) else "",
            )
            _tally_review_obj(rep_rev)
            hydrated_reps.append(rep_entry)
        node["repetition_outcomes"] = hydrated_reps
        node["attempts"] = hydrated_reps
        earlier_reps = hydrated_reps[:-1]

        def _rep_verdict(r: dict) -> str:
            return str((((r.get("review") or {}).get("practitioner_review") or {}).get("verification_outcome") or ""))

        node["repetition_summary"] = {
            "total": len(hydrated_reps),
            "passed": sum(1 for r in hydrated_reps if r.get("state") == "passed"),
            "failed": sum(1 for r in hydrated_reps if r.get("state") == "failed"),
            "inconclusive": sum(1 for r in hydrated_reps if r.get("state") == "inconclusive"),
            "cancelled": sum(1 for r in hydrated_reps if r.get("state") == "cancelled"),
            "skipped": sum(1 for r in hydrated_reps if r.get("state") == "skipped"),
            "contradicted": sum(1 for r in hydrated_reps if _rep_verdict(r) == "contradicted"),
            "has_earlier_failure": any(r.get("state") == "failed" for r in earlier_reps),
            "has_earlier_review": any(r.get("state") == "inconclusive" for r in earlier_reps),
            "has_earlier_rejection": any(_rep_verdict(r) == "contradicted" for r in earlier_reps),
            "has_earlier_inconclusive_review": any(_rep_verdict(r) == "inconclusive" for r in earlier_reps),
            "has_any_failure": any(r.get("state") == "failed" for r in hydrated_reps),
            "has_any_review": any(r.get("state") == "inconclusive" for r in hydrated_reps),
            "has_any_rejection": any(_rep_verdict(r) == "contradicted" for r in hydrated_reps),
        }

    res["excluded_nodes"] = [
        {**x, "node_id": str(x.get("node_id") or x.get("id") or "")}
        if isinstance(x, dict) else x
        for x in (fit.get("excluded_nodes") or [])
    ]
    res["excluded_node_ids"] = list(fit.get("excluded_node_ids") or [x["id"] for x in res["excluded_nodes"] if isinstance(x, dict) and x.get("id")])
    unattempted_set = {
        str(att.get("node_id"))
        for att in att_history_list
        if isinstance(att, dict) and att.get("node_id") and att.get("attempted") is False
    }
    res["unattempted_node_ids"] = [
        nid for nid in ordered_ids
        if (res["nodes"].get(nid) or {}).get("state") in {"skipped", "cancelled", "pending", "not_attempted"}
        or nid in unattempted_set
    ]
    res["current_node_id"] = current_node_id
    res["current_stage"] = current_stage
    res["review_counts"] = review_counts
    if review_counts["contradicted"] > 0:
        review_status = "contradicted"
        review_summary = f"{review_counts['contradicted']} step(s) rejected by practitioner review"
    elif review_counts["inconclusive"] > 0:
        review_status = "inconclusive"
        review_summary = f"{review_counts['inconclusive']} step(s) marked inconclusive by practitioner review"
    elif review_counts["awaiting_review"] > 0:
        review_status = "awaiting_review"
        review_summary = f"{review_counts['awaiting_review']} step(s) awaiting practitioner review"
    elif review_counts["independently_verified"] > 0 and review_counts["confirmed"] == 0:
        review_status = "independently_verified"
        review_summary = f"{review_counts['independently_verified']} step(s) independently verified"
    elif review_counts["confirmed"] > 0:
        review_status = "confirmed"
        review_summary = f"{review_counts['confirmed']} step(s) practitioner confirmed"
    else:
        review_status = "not_applicable"
        review_summary = "No practitioner review records attached"
    res["review_status"] = review_status
    res["review_summary"] = review_summary
    res["verification_status"] = _reconcile_verification_status(str(res.get("state") or ""), review_status, review_counts)
    if isinstance(res.get("fitness"), dict):
        res["fitness"]["verification_status"] = res["verification_status"]
    return res


def list_active_scenario_runs() -> list[dict]:
    """Return actively running or cancelling scenario runs tracked in memory."""
    with _SCENARIO_LOCK:
        active_ids = list(_ACTIVE_SCENARIO_RUNS.keys())
    if not active_ids:
        return []
    out: list[dict] = []
    with wb.transaction() as db:
        for srun_id in active_ids:
            row = db.execute(
                "SELECT id, scenario_id, scenario_revision, state, started_at, summary FROM scenario_runs WHERE id = ?",
                (srun_id,),
            ).fetchone()
            if row and row["state"] in {"running", "cancelling"}:
                out.append(dict(row))
    return out


def cancel_scenario_run(srun_id: str) -> dict:
    with _SCENARIO_LOCK:
        entry = _ACTIVE_SCENARIO_RUNS.get(srun_id)
    if entry:
        entry["cancel"].set()
        with wb.transaction() as db:
            db.execute("UPDATE scenario_runs SET state = 'cancelling' WHERE id = ? AND state = 'running'", (srun_id,))
    elif get_scenario_run(srun_id)["state"] in {"running", "cancelling"}:
        raise PermissionError("This listener does not own the run. Reconcile the execution owner before stopping it.")
    return get_scenario_run(srun_id)


# --- Controlled Physical Device Test (Single-Step / Observed State & Staleness) ---

def _hydrate_test_row(row, current_fingerprint: str = "") -> dict:
    item = dict(row)
    item["confirmed_real_artifacts"] = bool(item.pop("confirmed_real_artifacts", 0))
    item["step_plan"] = json.loads(item.pop("step_plan_json", "[]") or "[]")
    item["step_results"] = json.loads(item.pop("step_results_json", "[]") or "[]")
    item["observed_states"] = json.loads(item.pop("observed_states_json", "{}") or "{}")
    item["device_snapshots"] = json.loads(item.pop("device_snapshots_json", "{}") or "{}")
    item["ownership_fences"] = json.loads(item.pop("ownership_fences_json", "{}") or "{}")
    item["stale"] = bool(current_fingerprint and item["fingerprint"] != current_fingerprint)
    return item


def get_scenario_test(test_id: str) -> dict:
    with wb.transaction() as db:
        row = db.execute("SELECT * FROM scenario_tests WHERE id = ?", (test_id,)).fetchone()
        if not row:
            raise LookupError("Scenario test session not found.")
        scn_row = db.execute("SELECT body FROM scenarios WHERE id = ?", (row["scenario_id"],)).fetchone()
        srun_row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (f"srun-{test_id}",)).fetchone()
    fp = scenario_fingerprint(normalize_scenario(json.loads(scn_row["body"]))) if scn_row else ""
    item = _hydrate_test_row(row, current_fingerprint=fp)
    srun_fit = json.loads(srun_row["fitness_json"] or "{}") if srun_row else {}
    snaps = item.get("device_snapshots") if isinstance(item.get("device_snapshots"), dict) else {}
    syn_from_snap = any(isinstance(s, dict) and s.get("device_origin") == "synthetic" for s in snaps.values())
    is_syn = bool(srun_fit.get("is_synthetic_simulation")) or syn_from_snap
    item["is_synthetic_simulation"] = is_syn
    item["execution_channel"] = str(srun_fit.get("execution_channel") or ("synthetic" if is_syn else "physical"))
    try:
        defs = action_catalog.definitions(wb.RESEARCH)
    except Exception:
        defs = {}
    plan_by_nid = {
        p["node_id"]: p for p in (item.get("step_plan") or []) if isinstance(p, dict) and p.get("node_id")
    }
    step_total = len(item.get("step_plan") or []) or len(item.get("step_results") or [])
    for idx_s, step in enumerate(item.get("step_results") or [], 1):
        if not isinstance(step, dict):
            continue
        nid = str(step.get("node_id") or "")
        plan_entry = plan_by_nid.get(nid) or {}
        diag = step.get("diagnostics") if isinstance(step.get("diagnostics"), dict) else {}
        rid = str(step.get("run_id") or "")
        run_obj = None
        if rid:
            try:
                run_obj = wb.get_run(rid)
            except (ValueError, LookupError):
                run_obj = None
        app_id = str(step.get("app_id") or plan_entry.get("app_id") or (run_obj.get("app_id") if run_obj else "") or "")
        action_id = str(step.get("action_id") or plan_entry.get("action_id") or "")
        bp_prov = plan_entry.get("blueprint_provenance") if isinstance(plan_entry.get("blueprint_provenance"), dict) else {}
        meta = {
            "node_id": nid,
            "label": str(step.get("label") or plan_entry.get("label") or action_id or nid),
            "app_id": app_id,
            "app_name": _resolve_app_name(app_id, defs, fallback_name=str(run_obj.get("app_name") or "") if run_obj else ""),
            "action_id": action_id,
            "blueprint_node_id": str(bp_prov.get("source_blueprint_node_id") or ""),
            "blueprint_label": str(bp_prov.get("blueprint_name") or ""),
            "step_index": int(step.get("step_index", idx_s - 1)) + 1,
            "step_total": step_total,
        }
        step["diagnostic_summary"] = build_node_diagnostic_summary(
            step, diag, meta,
            artifacts=(run_obj.get("artifacts") if run_obj else None),
            run_id=rid,
        )
    return item


def _start_scenario_test(raw_or_id: dict | str, *, confirmed_physical_artifacts: bool = False,
                        skip_live_check: bool = False, recording_session_id: str = "",
                        exploratory_grant: str = "", node_executor=None) -> dict:
    """Create a controlled single-stepping device test session bound to the exact scenario fingerprint."""
    if not confirmed_physical_artifacts:
        raise ValueError("Confirm that physical device testing executes real actions and creates real artifacts before starting.")
    scn = _ensure_scenario_saved_for_execution(raw_or_id)
    exec_scn_pre = expand_scenario_blueprints(scn)
    devs_pre = {d["id"]: d for d in wb.devices()}
    exec_cls, _ = _resolve_execution_channel_and_executor(
        exec_scn_pre["nodes"], devs_pre, node_executor=node_executor,
        skip_live_check=skip_live_check, for_step_start=True,
    )
    val, binding, bindings = _validation_for_execution(scn, exploratory_grant, skip_live_check, mode="step")
    if not val["valid"]:
        raise ValueError("; ".join(e["message"] for e in val["errors"]))

    exec_scn = expand_scenario_blueprints(scn)
    devs = {d["id"]: d for d in wb.devices()}
    defs = action_catalog.definitions(wb.RESEARCH)
    node_map = {n["id"]: n for n in exec_scn["nodes"]}
    step_plan = []
    for wave_idx, wave in enumerate(val["execution_plan"]):
        for nid in wave:
            n = node_map[nid]
            if n["kind"] == "action":
                st_info = (val["node_states"] or {}).get(nid, {})
                step_plan.append({
                    "node_id": nid,
                    "wave": wave_idx + 1,
                    "label": n["label"],
                    "app_id": n["app_id"],
                    "action_id": n["action_id"],
                    "device_id": n["device_id"],
                    "target_device_id": n.get("target_device_id", ""),
                    "blueprint_provenance": n.get("blueprint_provenance"),
                    "exploratory_scope": binding,
                    "expected_entry_state": st_info.get("entry_state", ""),
                    "expected_end_state": st_info.get("end_state", ""),
                })
    dev_snaps = {
        n["device_id"]: {
            "alias": devs.get(n["device_id"], {}).get("alias", ""),
            "serial": devs.get(n["device_id"], {}).get("serial", ""),
            "android": devs.get(n["device_id"], {}).get("android", ""),
            "epoch_id": devs.get(n["device_id"], {}).get("active_epoch_id", ""),
        }
        for n in exec_scn["nodes"] if n.get("device_id")
    }
    test_id = f"stest-{uuid.uuid4().hex[:12]}"
    ts = wb.now()
    with wb.transaction() as db:
        db.execute(
            """INSERT OR IGNORE INTO scenario_revisions(scenario_id, revision, name, body, saved_at)
               VALUES (?, ?, ?, ?, ?)""",
            (scn["id"], scn.get("revision", 1), scn.get("name", "Untitled scenario"), json.dumps(scn, ensure_ascii=False), ts),
        )
        db.execute(
            """INSERT INTO scenario_tests
               (id, scenario_id, scenario_revision, fingerprint, mode, status, current_step_index,
                step_plan_json, step_results_json, observed_states_json, device_snapshots_json,
                confirmed_real_artifacts, started_at)
               VALUES (?, ?, ?, ?, 'step', 'paused', 0, ?, '[]', '{}', ?, 1, ?)""",
            (test_id, scn["id"], scn.get("revision", 1), val["fingerprint"],
             json.dumps(step_plan), json.dumps(dev_snaps), ts),
        )
        fitness = {"execution_mode": "step", "execution_channel": exec_cls["execution_channel"],
                   "is_synthetic_simulation": exec_cls["is_synthetic_simulation"],
                   "fingerprint": val["fingerprint"],
                   "exploratory_scope": binding, "exploratory_version_drift": bool(binding),
                   "ordered_node_ids": [step["node_id"] for step in step_plan],
                   "steps_completed": 0, "steps_total": len(step_plan)}
        db.execute(
            """INSERT INTO scenario_runs (id, scenario_id, scenario_revision, state, started_at, summary, fitness_json)
               VALUES (?, ?, ?, 'paused', ?, 'Waiting for operator to dispatch the first step.', ?)""",
            (f"srun-{test_id}", scn["id"], scn.get("revision", 1), ts, json.dumps(fitness)),
        )
    try:
        import session_recorder
        session_recorder.attach_execution("scenario_test", test_id, recording_session_id)
    except Exception as exc:
        _LOG.debug("Session recorder attachment skipped for %s: %s", test_id, exc)
    return get_scenario_test(test_id)


start_scenario_test = _catalogue_admission(_start_scenario_test)

def _extract_step_diagnostics(report_path: Path | None, cfg: dict, prov: dict,
                              out_log: str, elapsed_ms: int) -> dict:
    """Assemble redacted failure/execution diagnostics from results.json, artifacts, and compiler provenance."""
    raw_row: dict = {}
    meta: dict = {}
    if report_path and report_path.is_file():
        try:
            payload = json.loads(report_path.read_text(encoding="utf-8", errors="replace"))
            meta = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
            sc = payload.get("scenarios") if isinstance(payload.get("scenarios"), dict) else {}
            if len(sc) == 1:
                row = next(iter(sc.values()))
                if isinstance(row, dict):
                    raw_row = row
        except (OSError, ValueError, AttributeError):
            pass
    diag = dict(raw_row.get("diagnostics") or {}) if isinstance(raw_row.get("diagnostics"), dict) else {}
    exc_type = str(diag.get("exception_type") or "")
    exc_msg = str(diag.get("exception_message") or "")
    if not exc_msg and raw_row.get("error"):
        err_s = str(raw_row["error"])
        if ":" in err_s:
            exc_type = exc_type or err_s.split(":", 1)[0].strip()
            exc_msg = err_s.split(":", 1)[1].strip()
        else:
            exc_msg = err_s
    appium_err = str(diag.get("appium_error") or "")
    if not appium_err and out_log:
        lines = [ln.strip() for ln in out_log.splitlines() if any(k in ln.lower() for k in ("webdriver", "error:", "exception", "appium", "timeout"))]
        appium_err = "\n".join(lines[-5:])[:800]
    reported_parameters = raw_row.get("parameters")
    parameters = reported_parameters if isinstance(reported_parameters, dict) else prov.get("resolved_inputs", {})
    redacted_params = _redact_provenance({"resolved_inputs": parameters}).get("resolved_inputs", {})
    ledger_info = {}
    if report_path and report_path.parent.is_dir():
        try:
            import execution_ledger
            ledger_info = execution_ledger.verify_ledger(report_path.parent)
        except Exception:
            ledger_info = {}
    duration = raw_row.get("duration_ms")
    raw_timing = raw_row.get("timing") if isinstance(raw_row.get("timing"), dict) else (
        diag.get("timing") if isinstance(diag.get("timing"), dict) else {}
    )
    timing = {
        "runner_duration_ms": (
            raw_timing["runner_duration_ms"] if type(raw_timing.get("runner_duration_ms")) is int
            else (duration if type(duration) is int else None)
        ),
        "navigation_ms": raw_timing["navigation_ms"] if type(raw_timing.get("navigation_ms")) is int else None,
        "activity_ms": raw_timing["activity_ms"] if type(raw_timing.get("activity_ms")) is int else None,
        "evidence_ms": raw_timing["evidence_ms"] if type(raw_timing.get("evidence_ms")) is int else None,
        "timing_source": str(raw_timing.get("timing_source") or ("monotonic_runner" if raw_timing else "")),
        "timestamp_source": str(raw_timing.get("timestamp_source") or "host_utc"),
    }
    registry_version = raw_row.get("registry_version", meta.get("registry_version"))
    observed_states = diag.get("observed_states", raw_row.get("observed_states"))
    interruptions = raw_row.get("interruptions", diag.get("interruptions"))
    return {
        "exception_type": exc_type,
        "exception_message": exc_msg,
        "appium_error": appium_err,
        "traceback": str(diag.get("traceback") or ""),
        "duration_ms": duration if type(duration) is int else elapsed_ms,
        "timing": timing,
        "parameters": redacted_params,
        "app_version": str(raw_row.get("app_version") or meta.get("observed_app_version") or ""),
        "supported_version": str(raw_row.get("supported_version") or meta.get("supported_version") or cfg.get("version") or ""),
        "commit": str(raw_row.get("commit") or meta.get("commit") or cfg.get("commit") or ""),
        "registry_version": registry_version if type(registry_version) is int else 1,
        "version_mode": str(meta.get("version_mode") or ""),
        "execution_stage": str(diag.get("execution_stage") or raw_row.get("execution_stage") or ""),
        "outcome_status": str(diag.get("outcome_status") or raw_row.get("outcome_status") or ""),
        "retry_eligible": diag.get("retry_eligible", raw_row.get("retry_eligible")) is True,
        "reconciliation_reason": str(diag.get("reconciliation_reason") or raw_row.get("reconciliation_reason") or ""),
        "predicted_entry_state": str(diag.get("predicted_entry_state") or raw_row.get("predicted_entry_state") or cfg.get("predicted_entry_state") or ""),
        "predicted_end_state": str(diag.get("predicted_end_state") or raw_row.get("predicted_end_state") or cfg.get("predicted_end_state") or ""),
        "observed_states": observed_states if isinstance(observed_states, list) else [],
        "foreground_package": str(diag.get("foreground_package") or raw_row.get("foreground_package") or ""),
        "pending_interruption": diag.get("pending_interruption") or raw_row.get("pending_interruption"),
        "interruptions": interruptions if isinstance(interruptions, list) else [],
        "ui_hierarchy_xml": str(diag.get("ui_hierarchy_xml") or "")[:12000],
        "ui_hierarchy_url": "",
        "screenshot_url": "",
        "gtl_log_url": "",
        "ledger_integrity": ledger_info,
        "termination_reason": "",
    }


def _resolve_runner_outcome(
    rc: int | None, cases: list[dict], diagnostics: dict, output: str, *, cancelled: bool = False,
) -> tuple[str, str, str]:
    """Return the final check verdict, execution disposition, and explanation."""
    disposition = diagnostics["outcome_status"]
    reason = diagnostics["reconciliation_reason"]
    error = diagnostics["exception_message"]
    stage = diagnostics["execution_stage"]
    host_termination = diagnostics.get("termination_reason")
    if diagnostics.get("transport_failure"):
        if disposition == "pre_activity_not_started" or stage == "pre_activity_not_started":
            return "inconclusive", "transport_unavailable", "Shared device transport failed before activity. Reconcile before restarting."
        return "inconclusive", "uncertain_outcome", "Shared device transport failed. Activity may have occurred."
    if disposition == "cancelled" and stage not in {"activity_attempted", "activity_returned", "activity_observed_completed"}:
        return "cancelled", "cancelled", reason or "Stopped before activity."
    if host_termination == "host_timeout" and not cases:
        duration = (diagnostics.get("duration_ms") or 0) / 1000
        elapsed = f" after {duration:.1f}s" if duration else ""
        return "inconclusive", "uncertain_outcome", f"Canvas timed out{elapsed} before a conclusive runner result. Activity may have occurred. Review the runner evidence before repeating."
    if disposition == "cancelled" or ((cancelled or host_termination == "stop_requested") and not cases):
        return "inconclusive", "uncertain_outcome", "Stop was requested after runner dispatch. Activity may have occurred."
    if disposition in {"uncertain_outcome", "partial_completion"}:
        return "inconclusive", disposition, reason or error or "Completion requires review."
    if disposition == "interruption_blocked" or diagnostics["exception_type"] == "InterruptionError":
        return "failed", "interruption_blocked", error or "Execution blocked by an interruption."
    if "unknown state" in error.lower() or (rc != 0 and (
        "unknown state" in output.lower() or "state mismatch" in output.lower()
    )):
        return "failed", "runtime_state_mismatch", f"Runtime UI state mismatch observed ({error or 'see runner log'})."
    if disposition == "pre_activity_not_started":
        return "failed", disposition, error or reason or "Action could not start."
    if not cases:
        return "inconclusive", "uncertain_outcome", reason or error or f"No usable runner results (exit {rc})."

    statuses = [evidence.status(case.get("status")) for case in cases]
    observation = "; ".join(case.get("observation") or status for case, status in zip(cases, statuses))
    disposition = disposition or "reported_result"
    if (rc != 0 and not host_termination) or any(status in {"FAIL", "BLOCKED", "SKIPPED"} for status in statuses):
        return "failed", disposition, observation
    if all(status == "PASS" for status in statuses):
        return "passed", disposition, observation
    return "inconclusive", disposition, observation


@dataclass
class _ExecutionResult:
    verdict: str
    disposition: str
    message: str
    diagnostics: dict
    run_id: str = ""
    attempt_id: str = ""
    verification_step_id: str = ""
    verification_subject_sha256: str = ""
    returned: Any = None
    screenshot_path: str = ""


def _persist_partial_evidence_on_exception(
    node_out: Path,
    node: dict,
    cfg: dict | None,
    dev: dict,
    serial: str,
    prov: dict,
    err_msg: str,
    started_at: str,
    ended_at: str,
) -> tuple[str, str, list[dict], dict, str, str, str]:
    """Persist any partial runner artifacts under node_out when an exception interrupts execution."""
    if not node_out or not node_out.is_dir():
        return "", "", [], {}, "", "", ""
    norm = None
    report_file = None
    reports = evidence.discover(node_out)
    if len(reports) == 1:
        report = reports[0]
        report_file = report / "results.json" if report.is_dir() else report
        try:
            norm = evidence.normalize(
                report,
                node["app_id"],
                active={
                    "app_name": (cfg or {}).get("name") or node.get("label") or "",
                    "device_model": dev.get("model", ""),
                    "serial": serial,
                    "commit": (cfg or {}).get("commit", ""),
                    "device_id": node.get("device_id", ""),
                    "device_label": dev.get("alias", ""),
                    "epoch_id": dev.get("active_epoch_id", ""),
                },
            )
        except (OSError, ValueError, TypeError, AttributeError):
            norm = None

    if norm is None:
        files = sorted(
            (p for p in node_out.rglob("*") if p.is_file()),
            key=lambda p: p.relative_to(node_out).as_posix(),
        )
        artifacts: list[dict] = []
        for p in files:
            try:
                artifacts.append({
                    "name": p.relative_to(node_out).as_posix(),
                    "kind": evidence.SUFFIX_KINDS.get(p.suffix.lower(), "File"),
                    "path": str(p),
                    "size": p.stat().st_size,
                    "sha256": evidence.digest(p),
                })
            except OSError:
                continue
        if not artifacts:
            return "", "", [], {}, "", "", ""
        try:
            import execution_ledger as _ex_ledger
            ledger_int = _ex_ledger.verify_ledger(node_out)
        except Exception:
            ledger_int = {}
        norm = {
            "source": str(node_out.resolve()),
            "app_id": str(node.get("app_id") or ""),
            "app_name": str((cfg or {}).get("name") or node.get("label") or node.get("app_id") or "Action"),
            "app_package": str((cfg or {}).get("package") or ""),
            "ledger_integrity": ledger_int,
            "run_label": evidence.safe_id(node_out.name) or node_out.name[:80],
            "started": started_at,
            "ended": ended_at,
            "app_version": "",
            "app_build": "",
            "pinned_version": str((cfg or {}).get("version") or (cfg or {}).get("supported_version") or ""),
            "android": str(dev.get("android") or ""),
            "api": str(dev.get("api") or ""),
            "model": str(dev.get("model") or "")[:100],
            "locale": "",
            "serial": str(serial or "")[:200],
            "device_id": str(node.get("device_id") or ""),
            "device_label": str(dev.get("alias") or ""),
            "epoch_id": str(dev.get("active_epoch_id") or ""),
            "template_id": "",
            "template_revision": 0,
            "scope": "Partial evidence preserved after execution exception",
            "commit": str((cfg or {}).get("commit") or ""),
            "case_rows": [
                {
                    "id": f"{node['id']}_partial",
                    "action": str(node.get("action_id") or node.get("label") or "action"),
                    "status": "INCONCLUSIVE",
                    "raw_status": "EXCEPTION",
                    "source": "partial_exception",
                    "source_ref": "1",
                    "observation": f"Partial evidence preserved after exception: {err_msg}",
                }
            ],
            "events": [],
            "artifacts": artifacts,
            "warnings": [
                f"Execution raised an exception after dispatch; partial artefacts preserved ({len(artifacts)} file(s))."
            ],
        }
    elif not norm.get("case_rows"):
        norm["case_rows"] = [
            {
                "id": f"{node['id']}_partial",
                "action": str(node.get("action_id") or node.get("label") or "action"),
                "status": "INCONCLUSIVE",
                "raw_status": "EXCEPTION",
                "source": "partial_exception",
                "source_ref": "1",
                "observation": f"Partial evidence preserved after exception: {err_msg}",
            }
        ]

    if not norm.get("artifacts"):
        return "", "", [], {}, "", "", ""

    exec_ch = str((cfg or {}).get("execution_channel") or "physical")
    norm.setdefault("metadata", {})
    norm["metadata"]["variable_provenance"] = prov or {}
    norm["metadata"]["execution_channel"] = exec_ch
    norm["metadata"]["is_synthetic_simulation"] = exec_ch == "synthetic"
    norm["metadata"]["partial_exception"] = True
    norm["metadata"]["exception_error"] = err_msg

    details = norm | {"case_rows": [dict(case) for case in norm.get("case_rows", ())]}
    evidence.populate_observations(details)
    norm["case_rows"] = details["case_rows"]
    run_id = wb._save_run(norm, execution_state="inconclusive")
    attempt_id = str(norm.get("attempt_id") or "")
    step_id = str(norm["case_rows"][0]["id"]) if norm.get("case_rows") else ""
    subj = observations.result_subject(norm, step_id) if (attempt_id and step_id) else ""

    elapsed = _elapsed_ms(started_at, ended_at, active=False) or 0
    diag = _extract_step_diagnostics(report_file, cfg or {}, prov or {}, err_msg, elapsed)
    diag["execution_stage"] = "activity_attempted"
    diag["outcome_status"] = "uncertain_outcome"
    diag["exception_message"] = err_msg
    diag["exception_type"] = err_msg.split(":", 1)[0].strip() if ":" in err_msg else "Exception"
    diag["retry_eligible"] = False
    shot_path = ""
    for index, artifact in enumerate(norm.get("artifacts", ())):
        url = f"/api/capture/{run_id}/{index}"
        if artifact["kind"] == "Screenshot" and not diag["screenshot_url"]:
            diag["screenshot_url"] = url
            shot_path = artifact["path"]
        elif artifact["kind"] == "UI hierarchy" and not diag["ui_hierarchy_url"]:
            diag["ui_hierarchy_url"] = url
        elif artifact["kind"] == "Log" and "gtl" in artifact["name"].lower() and not diag["gtl_log_url"]:
            diag["gtl_log_url"] = url
    return run_id, shot_path, list(norm.get("artifacts") or []), diag, attempt_id, step_id, subj


def _result_for_execution(node_out, node, cfg, dev, serial, prov, rc, output, elapsed_ms, *,
                          cancelled, termination_reason=""):
    """Interpret and persist the runner's result before making output consumable."""
    norm = None
    report_file = None
    problem = ""
    try:
        reports = evidence.discover(node_out) if node_out.is_dir() else []
        if len(reports) == 1:
            report = reports[0]
            report_file = report / "results.json" if report.is_dir() else report
            norm = evidence.normalize(report, node["app_id"], active={
                "app_name": cfg["name"], "device_model": dev.get("model", ""),
                "serial": serial, "commit": cfg["commit"], "device_id": node["device_id"],
                "device_label": dev.get("alias", ""), "epoch_id": dev.get("active_epoch_id", ""),
            })
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        problem = f"Runner evidence could not be read ({type(exc).__name__})."
    diag = _extract_step_diagnostics(report_file, cfg, prov, output, elapsed_ms)
    diag["termination_reason"] = termination_reason
    cases = (norm or {}).get("case_rows", [])
    diag["transport_failure"] = bool((rc != 0 or not cases) and transport_failure(
        diag["appium_error"], diag["exception_message"], output if not cases else "",
    ))
    if diag["transport_failure"]:
        diag["retry_eligible"] = False
    verdict, disposition, message = _resolve_runner_outcome(rc, cases, diag, output, cancelled=cancelled)
    if not diag.get("outcome_status") and disposition:
        diag["outcome_status"] = disposition
    result = _ExecutionResult(verdict, disposition, message, diag)
    if norm is not None:
        try:
            norm.setdefault("metadata", {})["variable_provenance"] = prov
            exec_ch = str(cfg.get("execution_channel") or "physical")
            norm["metadata"]["execution_channel"] = exec_ch
            norm["metadata"]["is_synthetic_simulation"] = exec_ch == "synthetic"
            details = norm | {"case_rows": [dict(case) for case in cases]}
            evidence.populate_observations(details)
            execution_state = "completed" if verdict == "passed" else verdict
            result.run_id = wb._save_run(norm, execution_state=execution_state)
            result.attempt_id = norm.get("attempt_id", "")
            cases = details["case_rows"]
        except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError) as exc:
            problem = f"Runner evidence could not be published ({type(exc).__name__})."
    if problem:
        diag.update(exception_message=problem, reconciliation_reason=problem, retry_eligible=False)
        if verdict != "cancelled":
            result.verdict, result.disposition, result.message = "inconclusive", "uncertain_outcome", problem
        return result
    if result.attempt_id and len(cases) == 1:
        case = cases[0]
        result.verification_step_id = case["id"]
        result.verification_subject_sha256 = observations.result_subject(norm, case["id"])
        result.returned = (case.get("recorded_details") or {}).get("returned")
    if result.run_id:
        for index, artifact in enumerate(norm.get("artifacts", ())):
            url = f"/api/capture/{result.run_id}/{index}"
            if artifact["kind"] == "Screenshot" and not diag["screenshot_url"]:
                diag["screenshot_url"], result.screenshot_path = url, artifact["path"]
            elif artifact["kind"] == "UI hierarchy" and not diag["ui_hierarchy_url"]:
                diag["ui_hierarchy_url"] = url
            elif artifact["kind"] == "Log" and "gtl" in artifact["name"].lower() and not diag["gtl_log_url"]:
                diag["gtl_log_url"] = url
    return result


@_catalogue_admission
def step_scenario_test(test_id: str, *, node_executor=None, skip_live_check: bool = False) -> dict:
    cancel = ExecutionStop()
    with claim_scenario_owner(wb.DATA, f"srun-{test_id}"):
        with _SCENARIO_LOCK:
            _ACTIVE_STEPS[test_id] = cancel
        try:
            return _claim_and_step(test_id, cancel, node_executor=node_executor, skip_live_check=skip_live_check)
        finally:
            with _SCENARIO_LOCK:
                _ACTIVE_STEPS.pop(test_id, None)


def _claim_and_step(test_id, cancel, *, node_executor=None, skip_live_check=False):
    test = get_scenario_test(test_id)
    snapshot_ids = {
        step.get(field) for step in test["step_plan"] for field in ("device_id", "target_device_id")
    }
    if test["status"] != "paused":
        raise ValueError(f"Cannot step test in '{test['status']}' state.")
    pre_devs = {d["id"]: d for d in wb.devices()}
    pre_nodes = [{"kind": "action", "device_id": s.get("device_id", ""), "target_device_id": s.get("target_device_id", "")} for s in test["step_plan"]]
    pre_cls, _ = _resolve_execution_channel_and_executor(
        pre_nodes, pre_devs, node_executor=node_executor, skip_live_check=skip_live_check,
    )
    if not skip_live_check and pre_cls["execution_channel"] == "physical" and not wb.appium_ready():
        raise ValueError(f"Appium UiAutomator2 server is not reachable/ready at {wb.APPIUM}.")
    serials = {device["id"]: device.get("serial", "") for device in wb.devices() if device["id"] in snapshot_ids}
    with claim_devices(serials.values()) as claims:
        devs = {d["id"]: d for d in wb.devices()}
        if any(devs.get(did, {}).get("serial", "") != serial for did, serial in serials.items()):
            raise DeviceBusy("A device assignment changed while waiting to acquire step ownership.")
        test = get_scenario_test(test_id)
        previous = {key: value["previous"] for key, value in claims.items()}
        if test["status"] in {"paused", "in_progress"} and test["current_step_index"] and (
            previous != test["ownership_fences"]
        ):
            message = "Device ownership changed while the test was paused. Revalidate the handset before starting a new test."
            ts = wb.now()
            rec_unattempted: list[dict] = []
            with wb.transaction() as db:
                db.execute("UPDATE scenario_tests SET status='aborted',ended_at=? WHERE id=?", (ts, test_id))
                db.execute(
                    "UPDATE scenario_runs SET state='completed_with_review',ended_at=?,summary=? WHERE id=?",
                    (ts, message, f"srun-{test_id}"),
                )
                rec_unattempted = _record_abort_unattempted_nodes(db, test_id, ts)
            _flush_unattempted_step_recordings(test_id, rec_unattempted)
            raise DeviceBusy(message)
        fences = {key: value["current"] for key, value in claims.items()}
        return _step_scenario_test(test_id, node_executor=node_executor, skip_live_check=skip_live_check,
                                   fences=fences, cancel_ev=cancel, devices=devs)


def _step_scenario_test(test_id: str, *, node_executor=None, skip_live_check: bool = False,
                        fences: dict | None = None, cancel_ev: ExecutionStop | None = None, devices=None) -> dict:
    """Execute exactly one step in a paused physical test session and capture observed states/screenshots."""
    test = get_scenario_test(test_id)
    if test["status"] != "paused":
        raise ValueError(f"Cannot step test in '{test['status']}' state.")
    idx = test["current_step_index"]
    plan = test["step_plan"]
    if idx >= len(plan):
        raise ValueError("All test steps have already completed.")

    source_scenario = get_scenario(test["scenario_id"])
    if scenario_fingerprint(source_scenario) != test["fingerprint"]:
        now_ts = wb.now()
        rec_unattempted: list[dict] = []
        with wb.transaction() as db:
            db.execute("UPDATE scenario_tests SET status = 'aborted', ended_at = ? WHERE id = ?", (now_ts, test_id))
            db.execute(
                "UPDATE scenario_runs SET state = 'cancelled', ended_at = ?, summary = ? WHERE id = ? AND state IN ('running', 'paused', 'cancelling')",
                (now_ts, "Step test aborted: scenario changed during test.", f"srun-{test_id}"),
            )
            rec_unattempted = _record_abort_unattempted_nodes(db, test_id, now_ts)
        _flush_unattempted_step_recordings(test_id, rec_unattempted)
        raise ValueError("Scenario changed materially during test; previous test session aborted as stale.")

    scn = expand_scenario_blueprints(source_scenario)
    devs = devices
    step_meta = plan[idx]
    bindings = {}
    if step_meta.get("exploratory_fingerprint"):
        raise PermissionError("This legacy exploratory grant cannot resume. Reconcile the previous test before authorising a new one.")
    if step_meta.get("exploratory_scope"):
        binding, bindings = _grant_binding(source_scenario, test["fingerprint"], mode="step")
        if binding != step_meta["exploratory_scope"]:
            raise PermissionError("The authorised step execution scope changed. Reconcile before starting a new test.")
    nid = step_meta["node_id"]
    node = next((n for n in scn["nodes"] if n["id"] == nid), None)
    if not node:
        raise LookupError(f"Node '{nid}' missing from scenario.")

    dev = devs.get(node["device_id"], {})
    serial = dev.get("serial", "")
    step_cls, exec_fn = _resolve_execution_channel_and_executor(
        [node], devs or {}, node_executor=node_executor, skip_live_check=skip_live_check,
    )
    if step_cls["execution_channel"] == "synthetic" and (exec_fn is _default_node_executor or exec_fn is _REAL_PHYSICAL_NODE_EXECUTOR):
        raise PermissionError("Containment violation: synthetic step execution cannot use physical runner.")
    cancel_ev = cancel_ev or ExecutionStop()
    started_at = wb.now()
    t0 = time.monotonic()
    step_outputs = {r["node_id"]: r.get("returned") for r in test["step_results"] if r.get("status") == "passed"}
    step_states = {r["node_id"]: r.get("status", "failed") for r in test["step_results"]}
    if _step_branch_selected(scn, nid, test["step_results"]):
        cfg = compile_node_config(
            node, scn, devs, idx + 1,
            runtime_outputs=step_outputs, runtime_states=step_states, strict_runtime=True,
        )
        _apply_exploratory_policy(cfg, nid, bindings, enforce_pin=node_executor is None)
        prov = cfg.get("provenance") or {}
        pol = cfg.get("policies") or {}
        node_out = wb.DATA / "executions" / f"{test_id}_s{idx+1}_{nid}"
        import session_recorder

        bound = session_recorder.bound_session("scenario_test", test_id)
        dispatch_id = ""
        try:
            with cancel_ev.dispatch_lock:
                cancel_ev.check_dispatch()
                with wb.transaction() as db:
                    db.execute("UPDATE scenario_tests SET status='in_progress' WHERE id=? AND status='paused'", (test_id,))
                    db.execute("UPDATE scenario_runs SET state='running' WHERE id=?", (f"srun-{test_id}",))
            dispatch_id = _reserve_recording_attempt(bound, f"srun-{test_id}", nid, 1, 1)
            completion = exec_fn(cfg, serial, node_out, int(pol.get("timeout_s", 120)), cancel_ev)
            rc, out_log = completion
        except DispatchPrevented:
            rc, out_log = None, ""
            result = _ExecutionResult("cancelled", "pre_activity_not_started", "Stopped before dispatch.",
                                      _extract_step_diagnostics(None, cfg, prov, "", 0))
        except Exception as err:
            rc, out_log = None, f"{type(err).__name__}: {err}"
            p_run_id = ""
            if node_out.is_dir():
                try:
                    (
                        p_run_id,
                        p_shot_path,
                        _p_arts,
                        p_diag,
                        p_att_id,
                        p_step_id,
                        p_subj,
                    ) = _persist_partial_evidence_on_exception(
                        node_out, node, cfg, dev, serial, prov, out_log, started_at, wb.now(),
                    )
                except Exception:
                    p_run_id = ""
            if p_run_id:
                result = _ExecutionResult(
                    "inconclusive",
                    "uncertain_outcome",
                    "Activity may have occurred. Review the device evidence.",
                    p_diag,
                    run_id=p_run_id,
                    attempt_id=p_att_id,
                    verification_step_id=p_step_id,
                    verification_subject_sha256=p_subj,
                    screenshot_path=p_shot_path,
                )
            else:
                result = _result_for_execution(node_out, node, cfg, dev, serial, prov, rc, out_log,
                                               int((time.monotonic() - t0) * 1000), cancelled=cancel_ev.is_set())
        else:
            result = _result_for_execution(
                node_out, node, cfg, dev, serial, prov, rc, out_log, int((time.monotonic() - t0) * 1000),
                cancelled=cancel_ev.is_set(), termination_reason=getattr(completion, "termination_reason", ""),
            )
    else:
        cfg, prov, pol = {}, {}, {}
        bound, dispatch_id, out_log = "", "", ""
        rc = None
        result = _ExecutionResult(
            "skipped", "branch_not_selected", "Predecessor condition not met.",
            _extract_step_diagnostics(None, cfg, prov, out_log, 0),
        )
    run_id, shot_path = result.run_id, result.screenshot_path
    diag = result.diagnostics
    shot_url = diag["screenshot_url"]
    gtl_excerpt = out_log[-3000:]
    verdict, resolution, observation = result.verdict, result.disposition, result.message
    out_st = resolution if verdict != "failed" else diag["outcome_status"] or resolution
    observed_resolution = {"cancelled", "interruption_blocked", "runtime_state_mismatch",
                           "uncertain_outcome", "partial_completion", "branch_not_selected"}
    observed_states = diag.get("observed_states") or []
    obs_state = (
        resolution if resolution in observed_resolution else
        step_meta["expected_end_state"] if verdict == "passed" else "error_or_unexpected_state"
    )
    reported_observed_state = ", ".join(str(state) for state in observed_states) if observed_states else ""

    results = list(test["step_results"])
    results.append({
        "step_index": idx,
        "node_id": nid,
        "label": node["label"],
        "app_id": node["app_id"],
        "device_id": node["device_id"],
        "device_alias": dev.get("alias", ""),
        "status": verdict,
        "on_failure": pol.get("on_failure"),
        "expected_entry_state": step_meta["expected_entry_state"],
        "expected_end_state": step_meta["expected_end_state"],
        "observed_state": obs_state,
        "reported_observed_state": reported_observed_state,
        "returned": result.returned if verdict == "passed" else None,
        "reported_returned": result.returned,
        "provenance": prov,
        "observation": observation,
        "diagnostics": diag,
        "run_id": run_id,
        "result_attempt_id": result.attempt_id,
        "result_case_id": result.verification_step_id,
        "result_subject_sha256": result.verification_subject_sha256,
        "execution_disposition": resolution,
        "operator_review_state": "awaiting_review" if result.verification_subject_sha256 else "unavailable",
        "screenshot_path": shot_path,
        "screenshot_url": shot_url,
        "gtl_log": gtl_excerpt,
        "started_at": started_at,
        "ended_at": wb.now(),
    })
    obs_states = dict(test["observed_states"])
    obs_states[f"{node['device_id']}::{node['app_id']}"] = {
        "node_id": nid,
        "observed_state": obs_state,
        "verdict": verdict,
        "updated_at": wb.now(),
    }

    next_idx = idx + 1
    if verdict == "cancelled" or cancel_ev.is_set():
        new_status = "needs_review" if resolution in {"uncertain_outcome", "partial_completion"} else "aborted"
        ended_at = wb.now()
    elif diag.get("transport_failure") or (
        resolution in {"uncertain_outcome", "partial_completion"} and pol.get("on_failure", "stop") == "stop"
    ):
        new_status = "needs_review"
        ended_at = wb.now()
    elif (verdict == "failed" and pol.get("on_failure", "stop") == "stop") or (
        next_idx >= len(plan) and any(r.get("status") == "failed" for r in results)
    ):
        new_status = "failed"
        ended_at = wb.now()
    elif next_idx >= len(plan):
        new_status = "passed" if all(r.get("status") in {"passed", "skipped"} for r in results) else "needs_review"
        ended_at = wb.now()
    else:
        new_status = "paused"
        ended_at = ""

    run_state = (
        "completed" if new_status == "passed" else
        "completed_with_review" if new_status == "needs_review" else
        "cancelled" if new_status == "aborted" else
        "failed" if new_status == "failed" else
        "paused"
    )
    verif_st = (
        "checks_passed" if run_state == "completed" else
        "failed" if run_state == "failed" else
        "needs_review"
    )
    step_attempt_history = [
        {
            "node_id": entry["node_id"],
            "iteration": 1,
            "sequence": idx_s + 1,
            "action_iteration": 1,
            "action_iteration_total": 1,
            "action_iteration_id": f"{entry['node_id']}:iter-1",
            "attempt": 1,
            "state": entry["status"],
            "attempted": entry.get("execution_disposition") not in {"pre_activity_not_started", "branch_not_selected"},
            "outcome_status": entry.get("execution_disposition") or entry["status"],
            "stage": (entry.get("diagnostics") or {}).get("execution_stage") or "",
            "started_at": entry.get("started_at", ""),
            "ended_at": entry.get("ended_at", ""),
            "exit_code": None,
            "run_id": entry.get("run_id", ""),
            "evidence_persisted": bool(entry.get("run_id")),
        }
        for idx_s, entry in enumerate(results)
    ]
    unattempted_steps: list[dict] = []
    step_fit = {
        "execution_mode": "step",
        "execution_channel": step_cls["execution_channel"],
        "is_synthetic_simulation": step_cls["is_synthetic_simulation"],
        "fingerprint": test["fingerprint"],
        "exploratory_version_drift": bool(step_meta.get("exploratory_scope")),
        "exploratory_scope": step_meta.get("exploratory_scope", ""),
        "verification_status": verif_st,
        "ordered_node_ids": [step["node_id"] for step in plan],
        "attempt_history": step_attempt_history,
        "node_diagnostics": {entry["node_id"]: entry["diagnostics"] for entry in results},
        "provenance": {entry["node_id"]: entry["provenance"] for entry in results if isinstance(entry.get("provenance"), dict)},
        "steps_completed": len(results),
        "steps_total": len(plan),
    }
    step_run_ids = [r["run_id"] for r in results if r.get("run_id")]
    step_logs = "\n".join(f"[{r['node_id']}@{r['device_alias']}] {r['status']}: {r['observation']}" for r in results)
    with cancel_ev.dispatch_lock, wb.transaction() as db:
        if cancel_ev.is_set() and new_status == "paused":
            ended_at = wb.now()
            if resolution in {"uncertain_outcome", "partial_completion"}:
                new_status, run_state = "needs_review", "completed_with_review"
            else:
                new_status, run_state = "aborted", "cancelled"
            step_fit["verification_status"] = "needs_review" if run_state == "completed_with_review" else verif_st
        terminal_early = new_status in {"failed", "aborted", "needs_review"} and next_idx < len(plan)
        if terminal_early:
            rem_state = "not_attempted"
            is_cancelled = new_status == "aborted"
            rem_reason = (
                "Operator aborted scenario test before dispatch."
                if is_cancelled
                else f"Not executed after upstream step ended in '{new_status}'."
            )
            ts_rem = wb.now()
            for rem_idx, rem_step in enumerate(plan[next_idx:], start=next_idx + 1):
                rem_nid = str(rem_step.get("node_id") or "")
                if not rem_nid:
                    continue
                unattempted_steps.append({**rem_step, "state": rem_state, "is_cancelled": is_cancelled, "reason": rem_reason, "sequence": rem_idx, "ts": ts_rem})
                step_attempt_history.append({
                    "node_id": rem_nid,
                    "iteration": 1,
                    "sequence": rem_idx,
                    "action_iteration": 1,
                    "action_iteration_total": 1,
                    "action_iteration_id": f"{rem_nid}:iter-1",
                    "attempt": 0,
                    "state": rem_state,
                    "attempted": False,
                    "outcome_status": "cancelled" if is_cancelled else "pre_activity_not_started",
                    "stage": "pre_dispatch",
                    "termination_reason": "cancelled" if is_cancelled else "halted",
                    "reason": rem_reason,
                    "started_at": ts_rem,
                    "ended_at": ts_rem,
                    "exit_code": None,
                    "run_id": "",
                    "evidence_persisted": False,
                })
            step_fit["attempt_history"] = step_attempt_history
        db.execute(
            """UPDATE scenario_tests SET status=?, current_step_index=?, step_results_json=?,
               observed_states_json=?, ended_at=?, ownership_fences_json=? WHERE id=?""",
            (new_status, next_idx, json.dumps(results), json.dumps(obs_states), ended_at,
             json.dumps(fences or {}), test_id),
        )
        db.execute(
            """INSERT INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, log_text, fitness_json, run_ids_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 state=excluded.state, ended_at=excluded.ended_at, summary=excluded.summary,
                 log_text=excluded.log_text, fitness_json=excluded.fitness_json, run_ids_json=excluded.run_ids_json""",
            (
                f"srun-{test_id}", test["scenario_id"], test["scenario_revision"],
                run_state, test["started_at"], ended_at,
                f"Step {len(results)}/{len(plan)}: {verdict} ({observation})",
                step_logs[-32000:], json.dumps(step_fit), json.dumps(step_run_ids),
            ),
        )
        _write_node_db(
            db, f"srun-{test_id}", nid, node["device_id"], 1, verdict,
            started_at if verdict != "skipped" and resolution != "pre_activity_not_started" else "", wb.now(),
            observation, "" if verdict != "failed" else observation, run_id, gtl_excerpt, shot_path,
        )
        for rem in unattempted_steps:
            _write_node_db(
                db, f"srun-{test_id}", rem["node_id"], rem.get("device_id", ""), 1, rem["state"],
                "", rem["ts"], rem["reason"],
            )
    evidence_refs, detail, app_version, supported_version = _recording_evidence(diag, shot_path, run_id)
    if step_cls["is_synthetic_simulation"]:
        detail = f"[Synthetic simulation] {detail or observation}".strip()
    _capture_recording(
        bound if dispatch_id else "", None,
        occurred_at=started_at, device_id=node.get("device_id", ""),
        device_label=dev.get("alias", ""), app_id=node.get("app_id", ""),
        application=cfg.get("name") or node.get("label", ""), app_package=cfg.get("package", ""),
        app_version=app_version, supported_version=supported_version,
        activity=node.get("label") or node.get("action_id") or "Action",
        details=detail, state=verdict, execution_outcome=out_st or obs_state or observation or verdict,
        attempted=out_st not in {"pre_activity_not_started", "transport_unavailable", "interruption_blocked", "manual_checkpoint"},
        parameters=diag["parameters"],
        error="" if verdict != "failed" else observation, exit_code=rc, run_id=run_id,
        scenario_run_id=f"srun-{test_id}", node_id=nid, evidence_refs=evidence_refs,
        attempt_id=result.attempt_id, verification_step_id=result.verification_step_id,
        verification_subject_sha256=result.verification_subject_sha256,
        dispatch_id=dispatch_id,
    )
    if bound and unattempted_steps:
        for rem in unattempted_steps:
            rem_did = _reserve_recording_attempt(bound, f"srun-{test_id}", rem["node_id"], 1, 0)
            rem_det = f"[Synthetic simulation] {rem['reason']}".strip() if step_cls["is_synthetic_simulation"] else rem["reason"]
            _capture_recording(
                bound, [], occurred_at=rem["ts"],
                device_id=rem.get("device_id", ""), device_label=(test.get("device_snapshots") or {}).get(rem.get("device_id", ""), {}).get("alias", ""),
                app_id=rem.get("app_id", ""), application=rem.get("label", ""),
                activity=rem.get("label") or rem.get("action_id") or "Action",
                details=rem_det, state=rem["state"],
                execution_outcome="cancelled" if rem.get("is_cancelled") else "pre_activity_not_started",
                error="", exit_code=None, run_id="", scenario_run_id=f"srun-{test_id}",
                node_id=rem["node_id"], attempted=False, dispatch_id=rem_did,
            )
    return get_scenario_test(test_id)


def pause_scenario_test(test_id: str) -> dict:
    # An in-flight step owns the transport until it settles. It pauses between steps.
    return get_scenario_test(test_id)


def _record_abort_unattempted_nodes(db, test_id: str, ts: str) -> list[dict]:
    """Record unexecuted downstream steps when a paused scenario_test is aborted."""
    t_row = db.execute(
        "SELECT step_plan_json, current_step_index, device_snapshots_json FROM scenario_tests WHERE id=?",
        (test_id,),
    ).fetchone()
    r_row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id=?", (f"srun-{test_id}",)).fetchone()
    if not t_row or not r_row:
        return []
    plan = json.loads(t_row["step_plan_json"] or "[]")
    cur_idx = int(t_row["current_step_index"] or 0)
    dev_snaps = json.loads(t_row["device_snapshots_json"] or "{}")
    fit = json.loads(r_row["fitness_json"] or "{}")
    att_hist = list(fit.get("attempt_history") or [])
    existing_nids = {
        str(nr["node_id"])
        for nr in db.execute("SELECT node_id FROM scenario_node_runs WHERE scenario_run_id=?", (f"srun-{test_id}",)).fetchall()
    }
    recorded: list[dict] = []
    reason = "Operator stopped before the next step was dispatched."
    for rem_idx, step in enumerate(plan[cur_idx:], start=cur_idx + 1):
        rnid = str(step.get("node_id") or "")
        if not rnid or rnid in existing_nids:
            continue
        _write_node_db(
            db, f"srun-{test_id}", rnid, step.get("device_id", ""), 1, "not_attempted", "", ts, reason,
        )
        att_hist.append({
            "node_id": rnid, "iteration": 1, "sequence": rem_idx,
            "action_iteration": 1, "action_iteration_total": 1,
            "action_iteration_id": f"{rnid}:iter-1",
            "attempt": 0, "state": "not_attempted", "attempted": False,
            "outcome_status": "cancelled", "stage": "pre_dispatch",
            "termination_reason": "cancelled", "reason": reason,
            "started_at": ts, "ended_at": ts, "exit_code": None,
            "run_id": "", "evidence_persisted": False,
        })
        recorded.append({
            **step,
            "device_label": (dev_snaps.get(step.get("device_id", ""), {}) or {}).get("alias", ""),
            "is_synthetic": bool(fit.get("is_synthetic_simulation")),
            "reason": reason,
            "ts": ts,
        })
    fit["attempt_history"] = att_hist
    db.execute("UPDATE scenario_runs SET fitness_json=? WHERE id=?", (json.dumps(fit), f"srun-{test_id}"))
    return recorded


def _flush_unattempted_step_recordings(test_id: str, recorded_unattempted: list[dict]) -> None:
    """Write unattempted step entries to the bound recording session outside DB transaction."""
    if not recorded_unattempted:
        return
    import session_recorder
    bound = session_recorder.bound_session("scenario_test", test_id)
    if not bound:
        return
    for rem in recorded_unattempted:
        did = _reserve_recording_attempt(bound, f"srun-{test_id}", rem["node_id"], 1, 0)
        det = f"[Synthetic simulation] {rem['reason']}".strip() if rem.get("is_synthetic") else rem["reason"]
        _capture_recording(
            bound, [], occurred_at=rem["ts"],
            device_id=rem.get("device_id", ""), device_label=rem.get("device_label", ""),
            app_id=rem.get("app_id", ""), application=rem.get("label", ""),
            activity=rem.get("label") or rem.get("action_id") or "Action",
            details=det, state="cancelled", execution_outcome="cancelled",
            error="", exit_code=None, run_id="", scenario_run_id=f"srun-{test_id}",
            node_id=rem["node_id"], attempted=False, dispatch_id=did,
        )


def abort_scenario_test(test_id: str) -> dict:
    with _SCENARIO_LOCK:
        cancel = _ACTIVE_STEPS.get(test_id)
    recorded_unattempted: list[dict] = []
    if cancel is not None:
        cancel.set()
        with wb.transaction() as db:
            db.execute("UPDATE scenario_tests SET status='cancelling' WHERE id=? AND status='in_progress'", (test_id,))
            db.execute("UPDATE scenario_runs SET state='cancelling' WHERE id=? AND state='running'", (f"srun-{test_id}",))
            ts = wb.now()
            result = db.execute("UPDATE scenario_tests SET status='aborted',ended_at=? WHERE id=? AND status='paused'", (ts, test_id))
            if result.rowcount:
                db.execute("UPDATE scenario_runs SET state='cancelled',ended_at=? WHERE id=? AND state='paused'", (ts, f"srun-{test_id}"))
                recorded_unattempted = _record_abort_unattempted_nodes(db, test_id, ts)
    else:
        with claim_scenario_owner(wb.DATA, f"srun-{test_id}"), wb.transaction() as db:
            ts = wb.now()
            updated = db.execute(
                "UPDATE scenario_tests SET status='aborted', ended_at=? WHERE id=? AND status='paused'", (ts, test_id),
            )
            if updated.rowcount:
                db.execute(
                    """UPDATE scenario_runs SET state='cancelled', ended_at=?, summary=?
                       WHERE id=? AND state IN ('paused','running')""",
                    (ts, "Operator stopped before the next step was dispatched.", f"srun-{test_id}"),
                )
                recorded_unattempted = _record_abort_unattempted_nodes(db, test_id, ts)
    _flush_unattempted_step_recordings(test_id, recorded_unattempted)
    return get_scenario_test(test_id)


# --- Evolutionary & Seeded Extensibility Operators ---

def _sample_inputs(act_def: dict, rng: random.Random) -> dict[str, str]:
    words = ["forensic", "synthetic", "alpha", "evidence", "check", "timeline"]
    out = {}
    for f in act_def.get("fields", []):
        if not f["required"]:
            continue
        k = f["kind"]
        if k == "url":
            out[f["name"]] = f"https://example.test/{rng.choice(words)}/{rng.randint(1, 99)}"
        elif k == "boolean":
            out[f["name"]] = rng.choice(["true", "false"])
        elif k == "integer":
            out[f["name"]] = str(rng.randint(1, 5))
        elif k == "number":
            out[f["name"]] = str(round(rng.uniform(1.0, 5.0), 1))
        elif k == "json":
            out[f["name"]] = json.dumps([f"{rng.choice(words)}-{rng.randint(1, 9)}"])
        else:
            out[f["name"]] = f"PUMA-{rng.choice(words)}-{rng.randint(100, 999)}"
    return out


def generate_seeded_scenario(app_ids: list[str], device_ids: list[str], seed: int = 1, length: int = 3) -> dict:
    """Synthesize a valid reproducible scenario graph from real local PUMA action definitions."""
    defs = action_catalog.definitions(wb.RESEARCH)
    rng = random.Random(seed)
    chosen_apps = [aid for aid in app_ids if aid in defs] or sorted(defs)[:1]
    devs = device_ids or [""]
    nodes, edges = [], []
    for idx in range(1, max(1, min(12, length)) + 1):
        aid = rng.choice(chosen_apps)
        app_def = defs[aid]
        candidates = [a for a in app_def["actions"] if a.get("kind", "action") == "action"] or app_def["actions"]
        act = rng.choice(candidates)
        nid = f"n-{idx}"
        nodes.append({
            "id": nid, "kind": "action", "app_id": aid, "action_id": act["id"],
            "label": act["label"], "device_id": rng.choice(devs),
            "x": 140 + (idx - 1) * 230, "y": 240,
            "inputs": _sample_inputs(act, rng),
            "session_inputs": {f["name"]: ("false" if f["kind"] == "boolean" else "synthetic-user") for f in app_def.get("session_fields", [])},
        })
        if idx > 1:
            edges.append({"id": f"e-{idx-1}", "from": f"n-{idx-1}", "to": nid, "condition": "always"})
    return normalize_scenario({
        "name": f"Seeded Scenario #{seed}",
        "seed": seed,
        "nodes": nodes,
        "edges": edges,
        "metadata": {"generation": 1, "parent_ids": []},
    })


def mutate_scenario(raw: dict, seed: int | None = None) -> dict:
    """Produce a mutated descendant scenario using verified local PUMA actions."""
    scn = normalize_scenario(copy.deepcopy(raw))
    rng = random.Random(seed if seed is not None else int(scn["seed"]) + 101)
    defs = action_catalog.definitions(wb.RESEARCH)
    scn["id"] = f"scn-{uuid.uuid4().hex[:12]}"
    scn["seed"] = rng.randint(1, 999999)
    gen = int(scn["metadata"].get("generation") or 0) + 1
    scn["metadata"] = {"generation": gen, "parent_ids": [raw.get("id", "")]}
    scn["name"] = f"{scn['name']} (Gen {gen})"[:120]

    op = rng.choice(["insert_action", "mutate_inputs", "toggle_timing"])
    if op == "insert_action" and scn["nodes"]:
        anchor = rng.choice(scn["nodes"])
        app_def = defs.get(anchor["app_id"]) or next(iter(defs.values()))
        candidates = [a for a in app_def["actions"] if a.get("kind", "action") == "action"] or app_def["actions"]
        act = rng.choice(candidates)
        new_id = f"n-{uuid.uuid4().hex[:6]}"
        new_node = {
            "id": new_id, "kind": "action", "app_id": app_def["id"], "action_id": act["id"],
            "label": act["label"], "device_id": anchor["device_id"],
            "x": anchor["x"] + 210, "y": anchor["y"] + rng.choice([-70, 70]),
            "inputs": _sample_inputs(act, rng),
            "session_inputs": {f["name"]: ("false" if f["kind"] == "boolean" else "synthetic-user") for f in app_def.get("session_fields", [])},
        }
        scn["nodes"].append(new_node)
        scn["edges"].append({"id": f"e-{uuid.uuid4().hex[:6]}", "from": anchor["id"], "to": new_id, "condition": "always"})
    elif op == "mutate_inputs" and scn["nodes"]:
        target = rng.choice(scn["nodes"])
        app_def = defs.get(target["app_id"])
        act = next((a for a in (app_def or {}).get("actions", []) if a["id"] == target["action_id"]), None)
        if act:
            target["inputs"] = _sample_inputs(act, rng)
    elif scn["nodes"]:
        target = rng.choice(scn["nodes"])
        target["timing"]["delay_before_ms"] = rng.choice([500, 1000, 2500])

    return normalize_scenario(scn)


def crossover_scenarios(raw_a: dict, raw_b: dict, seed: int = 1) -> dict:
    """Splice prefix subgraph of scenario A with suffix subgraph of scenario B."""
    a = normalize_scenario(raw_a)
    b = normalize_scenario(raw_b)
    rng = random.Random(seed)
    waves_a, _ = _topological_waves(a["nodes"], a["edges"])
    waves_b, _ = _topological_waves(b["nodes"], b["edges"])
    cut_a = max(1, len(waves_a) // 2)
    cut_b = max(0, len(waves_b) // 2)
    keep_a = {nid for w in waves_a[:cut_a] for nid in w}
    keep_b = {nid for w in waves_b[cut_b:] for nid in w}

    nodes = []
    remap_b = {}
    for n in a["nodes"]:
        if n["id"] in keep_a:
            nodes.append(copy.deepcopy(n))
    for n in b["nodes"]:
        if n["id"] in keep_b:
            new_id = f"xb-{n['id']}-{uuid.uuid4().hex[:4]}"
            remap_b[n["id"]] = new_id
            nb = copy.deepcopy(n)
            nb["id"] = new_id
            nb["x"] += 260
            nodes.append(nb)

    edges = [copy.deepcopy(e) for e in a["edges"] if e["from"] in keep_a and e["to"] in keep_a]
    for e in b["edges"]:
        if e["from"] in remap_b and e["to"] in remap_b:
            eb = copy.deepcopy(e)
            eb["id"] = f"xe-{uuid.uuid4().hex[:6]}"
            eb["from"] = remap_b[e["from"]]
            eb["to"] = remap_b[e["to"]]
            edges.append(eb)

    if waves_a[:cut_a] and waves_b[cut_b:]:
        tail_a = waves_a[cut_a - 1][-1]
        head_b = remap_b.get(waves_b[cut_b][0])
        if tail_a and head_b:
            edges.append({"id": f"xbridge-{uuid.uuid4().hex[:6]}", "from": tail_a, "to": head_b, "condition": "always"})

    gen = max(int(a["metadata"].get("generation") or 0), int(b["metadata"].get("generation") or 0)) + 1
    return normalize_scenario({
        "name": f"{a['name'][:25]} × {b['name'][:25]} (Gen {gen})",
        "seed": rng.randint(1, 999999),
        "nodes": nodes,
        "edges": edges,
        "metadata": {"generation": gen, "parent_ids": [a["id"], b["id"]]},
    })


_PORTABLE_SENSITIVE_SESSION_KEYS = frozenset({
    "own_username", "own_display", "peer_username", "peer_display", "approved_username",
})


def _sanitize_portable_text(val: Any) -> str:
    txt = str(val or "")
    if not txt:
        return ""
    if action_catalog.contains_template_var(txt):
        out = txt
        for tok in action_catalog.extract_template_vars(txt):
            parsed_peer = action_catalog.parse_peer_device_var(tok)
            if parsed_peer:
                out = out.replace(f"{{{{{tok}}}}}", "{{contact.display}}" if "display" in parsed_peer["field"] else "{{contact.identifier}}")
        return out
    return txt


def export_portable_scenario(raw_or_id: dict | str) -> dict[str, Any]:
    """Export a minimised, privacy-preserving scenario using abstract device roles rather than local identifiers."""
    scn = normalize_scenario(get_scenario(raw_or_id) if isinstance(raw_or_id, str) else raw_or_id)
    devs = {d["id"]: d for d in wb.devices()}
    role_map: dict[str, str] = {}
    roles: list[dict[str, Any]] = []
    redacted_fields: list[str] = []

    persona_names: dict[str, str] = {}
    with wb.transaction() as db:
        for did in {
            val
            for n in scn["nodes"]
            for val in (n.get("device_id"), n.get("target_device_id"))
            if val
        }:
            row = db.execute("SELECT data FROM device_profiles WHERE device_id = ?", (did,)).fetchone()
            pdata = json.loads(row["data"] or "{}") if row else {}
            pid = str(pdata.get("persona_id") or "") if isinstance(pdata, dict) else ""
            if pid:
                prow = db.execute("SELECT name FROM test_personas WHERE id = ?", (pid,)).fetchone()
                if prow:
                    persona_names[did] = str(prow["name"] or "")

    def _ensure_role(did: str, app_id: str = "") -> str:
        did = str(did or "").strip()
        if not did:
            return ""
        if did not in role_map:
            role_id = f"role_{len(role_map) + 1}"
            role_map[did] = role_id
            dev = devs.get(did) or {}
            roles.append({
                "role_id": role_id,
                "label": persona_names.get(did) or f"Role {len(role_map)}",
                "platform": str(dev.get("platform") or "android"),
                "required_apps": [app_id] if app_id else [],
            })
        elif app_id:
            r = next((item for item in roles if item["role_id"] == role_map[did]), None)
            if r and app_id not in r["required_apps"]:
                r["required_apps"].append(app_id)
        return role_map[did]

    portable_scn = copy.deepcopy(scn)
    if portable_scn.get("device_id"):
        portable_scn["device_id"] = _ensure_role(portable_scn["device_id"])
    for node in portable_scn["nodes"]:
        nid = node.get("id", "")
        did = str(node.get("device_id") or "")
        tdid = str(node.get("target_device_id") or "")
        if did:
            node["role_id"] = _ensure_role(did, node.get("app_id", ""))
            node["device_id"] = ""
            redacted_fields.append(f"{nid}.device_id")
        if tdid:
            node["target_role_id"] = _ensure_role(tdid, node.get("app_id", ""))
            node["target_device_id"] = ""
            redacted_fields.append(f"{nid}.target_device_id")
        if isinstance(node.get("blueprint"), dict):
            bp = node["blueprint"]
            bp_roles = {}
            for rk, bdid in (bp.get("role_bindings") or {}).items():
                if bdid:
                    bp_roles[rk] = _ensure_role(str(bdid))
                    redacted_fields.append(f"{nid}.blueprint.role_bindings.{rk}")
            bp["role_bindings"] = bp_roles
            clean_bp_inputs = {}
            for k, v in (bp.get("param_values") or {}).items():
                if _SENSITIVE_BINDING_KEYS.search(str(k)) or k in action_catalog.RECIPIENT_INPUTS or k in action_catalog.ACCOUNT_INPUTS:
                    redacted_fields.append(f"{nid}.blueprint.param_values.{k}")
                    continue
                clean_bp_inputs[k] = _sanitize_portable_text(v)
            bp["param_values"] = clean_bp_inputs
        clean_inputs = {}
        for k, v in (node.get("inputs") or {}).items():
            if _SENSITIVE_BINDING_KEYS.search(str(k)):
                redacted_fields.append(f"{nid}.inputs.{k}")
                continue
            if k in action_catalog.RECIPIENT_INPUTS or k in action_catalog.ACCOUNT_INPUTS:
                if action_catalog.contains_template_var(str(v)):
                    clean_inputs[k] = _sanitize_portable_text(v)
                else:
                    redacted_fields.append(f"{nid}.inputs.{k}")
                continue
            clean_inputs[k] = _sanitize_portable_text(v)
        node["inputs"] = clean_inputs
        clean_sess = {}
        for k, v in (node.get("session_inputs") or {}).items():
            if k in _PORTABLE_SENSITIVE_SESSION_KEYS or _SENSITIVE_BINDING_KEYS.search(str(k)):
                redacted_fields.append(f"{nid}.session_inputs.{k}")
                continue
            clean_sess[k] = v
        node["session_inputs"] = clean_sess

    if isinstance(portable_scn.get("metadata"), dict):
        for mk in ("device_serials", "local_paths", "operator_notes"):
            if mk in portable_scn["metadata"]:
                portable_scn["metadata"].pop(mk, None)
                redacted_fields.append(f"metadata.{mk}")

    return {
        "schema_version": "1.0",
        "portable": True,
        "policy": "minimised_abstract_roles",
        "exported_at": wb.now(),
        "source_scenario_id": scn["id"],
        "roles": roles,
        "scenario": portable_scn,
        "redacted_fields": sorted(set(redacted_fields)),
    }


def import_portable_scenario(
    payload: dict,
    *,
    role_bindings: dict[str, str] | None = None,
    save: bool = False,
) -> dict[str, Any]:
    """Import a portable scenario without silently binding abstract roles or missing account mappings."""
    if not isinstance(payload, dict):
        raise ValueError("Portable scenario payload must be a JSON object.")
    raw_scn = payload.get("scenario") if isinstance(payload.get("scenario"), dict) else payload
    roles = list(payload.get("roles") or [])
    bindings = {str(k): str(v).strip() for k, v in (role_bindings or {}).items() if str(k).strip() and str(v).strip()}
    devs = {d["id"]: d for d in wb.devices()}
    defs = action_catalog.definitions(wb.RESEARCH)

    imported = copy.deepcopy(raw_scn)
    imported.pop("id", None)
    role_labels = {str(r.get("role_id") or ""): str(r.get("label") or r.get("role_id") or "") for r in roles if isinstance(r, dict)}

    unresolved_roles: list[dict[str, str]] = []
    seen_unres_roles: set[str] = set()

    def _resolve_role(rid: str, node_id: str) -> str:
        did = bindings.get(rid, "")
        if did and did in devs:
            return did
        if rid and rid not in seen_unres_roles:
            seen_unres_roles.add(rid)
            unresolved_roles.append({
                "role_id": rid,
                "label": role_labels.get(rid) or rid,
                "node_id": node_id,
                "reason": "Device mapping not provided (Canvas will not guess a local handset).",
            })
        return ""

    for n in imported.get("nodes") or []:
        if not isinstance(n, dict):
            continue
        nid = str(n.get("id") or "")
        rid = str(n.pop("role_id", "") or "")
        trid = str(n.pop("target_role_id", "") or "")
        if rid:
            n["device_id"] = _resolve_role(rid, nid)
        elif not n.get("device_id") or str(n.get("device_id")) not in devs:
            n["device_id"] = ""
        if trid:
            n["target_device_id"] = _resolve_role(trid, nid)
        if isinstance(n.get("blueprint"), dict):
            bp = n["blueprint"]
            new_bp_rb = {}
            for rk, ref_role in (bp.get("role_bindings") or {}).items():
                resolved_did = _resolve_role(str(ref_role), nid)
                if resolved_did:
                    new_bp_rb[rk] = resolved_did
            bp["role_bindings"] = new_bp_rb

    scn = normalize_scenario(imported)
    unresolved_accounts: list[dict[str, str]] = []
    unresolved_parameters: list[dict[str, str]] = []
    with wb.transaction() as db:
        for n in scn["nodes"]:
            if n.get("kind") != "action":
                continue
            rconf = resolve_node_configuration(n, scn, devs, db=db, defs=defs)
            app_def = defs.get(n.get("app_id", "")) or {}
            act_def = next((a for a in app_def.get("actions", []) if a["id"] == n.get("action_id")), None)
            if (app_def.get("requires_account") or any(f.get("required") for f in action_catalog.session_fields_for_action(app_def, n["action_id"]))):
                if not rconf["account_context"].get("account_identifier") and not rconf["account_context"].get("account_display"):
                    unresolved_accounts.append({
                        "node_id": n["id"],
                        "label": n["label"],
                        "app_id": n["app_id"],
                        "device_id": n.get("device_id", ""),
                        "reason": "No local test account mapping resolved for this app/role.",
                    })
            if not n.get("device_id"):
                unresolved_parameters.append({
                    "node_id": n["id"],
                    "label": n["label"],
                    "field": "device_id",
                    "reason": "Assign a local device for this role.",
                })
            for fld in (act_def or {}).get("fields", []):
                if fld.get("required") and not str((rconf.get("inputs") or {}).get(fld["name"]) or "").strip():
                    unresolved_parameters.append({
                        "node_id": n["id"],
                        "label": n["label"],
                        "field": fld["name"],
                        "reason": f"Required parameter '{fld['name']}' must be supplied or mapped after import.",
                    })

    if save:
        scn = save_scenario(scn)

    return {
        "scenario": scn,
        "unresolved_roles": unresolved_roles,
        "unresolved_accounts": unresolved_accounts,
        "unresolved_parameters": unresolved_parameters,
        "ready_to_run": not unresolved_roles and not unresolved_accounts and not unresolved_parameters,
        "saved": bool(save),
    }
