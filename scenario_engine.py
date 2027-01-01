"""Graph-based multi-device PUMA scenario compiler, validator, executor, and evolutionary engine."""

import copy
import hashlib
import json
import logging
import os
import sqlite3
import re
import sys
import threading
import time
import uuid
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from functools import wraps
from typing import Any

import action_catalog
import evidence
from device_ownership import DeviceBusy, claim_devices, claim_scenario_owner, runner_activity_gate
import farm_domain
from puma_canvas.engine.bindings import (
    RECIPIENT_WARNING_FIELDS,
    _BASELINE_SCENARIO_DEFAULTS,
    _extract_persona_handle,
    list_recipient_suggestions,
    _merge_assigned_contacts,
    _profile_bundle_for_device_app,
    _copy_profile_bundle,
    _cached_profile_bundle,
    _cached_recipient_suggestions,
    _count_magic_variables,
    _resolve_policies,
    _build_account_context,
    _check_recipient_warning,
    _resolve_blueprint_node_configuration,
    _single_recipient_field,
    _recipient_check,
    _whatsapp_follow_up_scope,
    reciprocal_message_draft,
    resolve_node_configuration,
    _upstream_edge_paths,
)
from puma_canvas.engine.blueprint_compiler import expand_scenario_blueprints, unlink_blueprint_node, upgrade_blueprint_node
from puma_canvas.engine.compiler import compile_node_config as _base_compile_node_config, compile_scenario_to_python
from puma_canvas.engine.diagnostics import (
    _STAGE_LABELS, _TIMESTAMP_PROVENANCE_LABELS, _TIMING_BOUNDARIES_NOTE,
    _artifact_timestamp_entry, _build_attempt_timing, _build_evidence_items,
    _detect_known_compatibility_issue, _elapsed_ms, _execution_stage_label, _extract_action_id_from_case_id,
    _load_corroborating_ui_xml, _parse_utc_dt, _resolve_app_name, build_node_diagnostic_summary,
)
from puma_canvas.engine.evolution import (
    _sample_inputs, crossover_scenarios, generate_seeded_scenario, mutate_scenario,
    _OUTCOME_LABELS, _outcome_counts, _execution_summary, evaluate_fitness,
)
from puma_canvas.engine.portable import (
    _PORTABLE_SENSITIVE_SESSION_KEYS, _sanitize_portable_text, export_portable_scenario, import_portable_scenario,
)
from puma_canvas.engine.executor import (
    _REAL_PHYSICAL_NODE_EXECUTOR, _RunnerCompletion, _assert_admitted_recipient,
    _default_node_executor, _verify_recipient_scope,
)
from puma_canvas.engine.models import normalize_scenario
from puma_canvas.engine.planning import (
    _HAZARDOUS_PREREQ_TOKENS, _SAFE_NAV_PREFIXES, _SENDER_INDICATOR_ACTIONS, _SENDER_INDICATOR_APPS,
    _ctx_satisfied_by_action, _find_recovery_action_for_state, _find_state_changing_helper,
    _is_safe_navigation_prerequisite, _simulate_scenario_states, _verification_plan_gate,
    classify_blueprints_next, classify_next_actions, classify_placed_blueprint_link,
)
from puma_canvas import device_provider, version_policy
from puma_canvas.engine.provenance import _SENSITIVE_BINDING_KEYS, _is_sensitive_param, _redact_mapping, _redact_provenance, normalize_synthetic_provenance
from puma_canvas.engine.result_recording import (
    _ExecutionResult, _extract_step_diagnostics, _persist_partial_evidence_on_exception,
    _resolve_runner_outcome, _result_for_execution as _base_result_for_execution,
)
from puma_canvas.engine.run_history import (
    _recorded_execution_channel, duplicate_historical_scenario, get_scenario_run as _base_get_scenario_run,
    list_all_scenario_runs,
)
from puma_canvas.engine.scheduler import _execute_scenario_worker
from puma_canvas.engine.step_execution import (
    _claim_and_step,
    _flush_unattempted_step_recordings,
    _hydrate_test_row,
    _record_abort_unattempted_nodes,
    _start_scenario_test,
    _step_scenario_test,
    abort_scenario_test,
    get_scenario_test,
    pause_scenario_test,
)
from puma_canvas.engine.variable_context import (
    _peer_device_bindings,
    _validate_node_variables,
    available_node_variables,
)
from puma_canvas.engine.review_projection import (
    _aggregate_reviews_for_run_ids,
    _collect_reviews_for_run_ids,
    _reconcile_verification_status,
    _summarize_node_review_outcomes,
    latest_execution_for_scenario,
    latest_test_for_scenario,
)
from puma_canvas.engine.scenario_store import (
    delete_scenario,
    get_scenario,
    list_scenarios,
    rename_scenario,
    save_scenario,
    template_to_scenario,
)
from puma_canvas.engine.blueprint_readiness import (
    _precheck_blueprint_nodes,
)
from puma_canvas.engine.validator import _topological_waves, validate_scenario
from puma_canvas.engine.variable_resolver import _resolve_seeded_value
import workbench as wb
from puma_canvas.engine import test_markers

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
    if raw_origin in {"simulator", "virtual"} or dev.get("is_simulator") is True:
        return "unknown"
    if origin_prov in {"adb_discovery", "ios_discovery"} or raw_origin == "physical" or (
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
    normal_bench_sha256: str = "",
    plan_edges: list[dict] | None = None,
    normal_plan_digest: str = "",
    direct_local_run: bool = False,
) -> tuple[dict[str, Any], Any]:
    """Fail-closed selection of execution channel and executor before admission or dispatch."""
    device_ids = [
        str(n.get(field))
        for n in active_nodes
        if isinstance(n, dict) and n.get("kind") == "action"
        for field in ("device_id", "target_device_id")
        if n.get(field)
    ]
    is_persistent_dispatcher = getattr(node_executor, "_is_persistent_run_dispatcher", False) is True
    explicit_arg = (
        node_executor
        if node_executor is not None
        and not is_persistent_dispatcher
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
    if explicit_arg is not None:
        import rehearsal
        if explicit_arg is rehearsal.execute:
            if channel != "synthetic":
                raise PermissionError("A rehearsal cannot be assigned to a real or unknown device.")
            rehearsal.check_plan(active_nodes, devs)
    if channel == "synthetic":
        sim_exec = explicit_arg or get_simulation_executor()
        if sim_exec is None and active_nodes and all(
            n.get("app_id") == "synthetic"
            for n in active_nodes
            if isinstance(n, dict) and n.get("kind") == "action"
        ):
            from puma_canvas.remote_client import execute_local_synthetic_step
            sim_exec = execute_local_synthetic_step
        if sim_exec is None:
            raise PermissionError(
                "Synthetic fixture execution requires an explicitly configured deterministic simulation executor; "
                "physical runner dispatch is blocked."
            )
        return classification, sim_exec
    if explicit_arg is None and not (for_step_start and skip_live_check):
        if normal_bench_sha256 and direct_local_run:
            raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
        if normal_bench_sha256:
            from puma_canvas.normal_bench import check_plan, load_profile
            bench = load_profile(wb.DATA, project=wb.PROJECT)
            if bench["profile_sha256"] != normal_bench_sha256:
                raise PermissionError("The exact supervised bench profile changed.")
            if plan_edges is None:
                raise PermissionError("Review the complete saved dependency graph before running.")
            check_plan({"nodes": active_nodes, "edges": plan_edges}, devs, bench,
                       plan_digest=normal_plan_digest or None)
        elif direct_local_run:
            if wb.PREVIEW_ONLY:
                raise PermissionError("Direct local run is not available in Demo mode.")
            if not normal_plan_digest:
                raise PermissionError("No saved physical plan was reviewed for this worker.")
            if plan_edges is None:
                raise PermissionError("Review the complete saved dependency graph before running.")
            from puma_canvas.normal_owned_dispatch import direct_quarantine_status
            from puma_canvas.test_device_registry import require_current_pledge
            target_ids = {
                str(n.get(field))
                for n in active_nodes
                if isinstance(n, dict) and n.get("kind") == "action"
                for field in ("device_id", "target_device_id")
                if n.get(field)
            }
            if not target_ids:
                raise PermissionError("Every active action needs its exact registered physical phone.")
            with wb.transaction() as db:
                for did in sorted(target_ids):
                    phone = devs.get(did)
                    if not phone or phone.get("is_synthetic") or _derive_device_origin(phone) != "physical":
                        raise PermissionError("Direct local run requires registered physical test phones.")
                    if phone.get("state") != "device":
                        raise PermissionError(f"Phone '{phone.get('alias', did)}' is offline.")
                    serial = phone.get("serial") or ""
                    require_current_pledge(db, did, serial=serial)
                    if direct_quarantine_status(wb.DATA, did, serial, db=db)["quarantine_pending"]:
                        raise PermissionError("A selected test phone needs independent cleanup review before reuse.")
            if not wb.appium_health().get("ready"):
                raise PermissionError(f"Appium is not ready on {wb.APPIUM}.")
        else:
            wb.require_qualified_physical_transport()
    phys_exec = explicit_arg or (node_executor if is_persistent_dispatcher else _default_node_executor)
    return classification, phys_exec


class DispatchPrevented(Exception):
    pass


class ExecutionStop(threading.Event):
    """Serialize stop acknowledgement with admission and local runner creation."""

    def __init__(self):
        super().__init__()
        self.dispatch_lock = threading.Lock()
        self.transport_failed = False
        self.device_transport_failed = set()
        self.runner_directories = set()
        self._cancel_hooks = []

    def register_cancel_hook(self, fn):
        with self.dispatch_lock:
            if fn not in self._cancel_hooks:
                self._cancel_hooks.append(fn)
            already_set = self.is_set()
        if already_set:
            try:
                fn()
            except Exception:
                pass

    def unregister_cancel_hook(self, fn):
        with self.dispatch_lock:
            try:
                self._cancel_hooks.remove(fn)
            except ValueError:
                pass

    def set(self):
        with self.dispatch_lock:
            super().set()
            for output_dir in self.runner_directories:
                with runner_activity_gate(output_dir):
                    (output_dir / ".cancel").write_text("cancelled", encoding="utf-8")
            hooks = list(self._cancel_hooks)
        for fn in hooks:
            try:
                fn()
            except Exception:
                pass

    def block_transport(self):
        with self.dispatch_lock:
            self.transport_failed = True

    def block_device_transport(self, device_id: str):
        with self.dispatch_lock:
            if device_id:
                self.device_transport_failed.add(str(device_id))
            else:
                self.transport_failed = True

    def check_dispatch(self, device_id: str | None = None):
        if self.is_set() or self.transport_failed or (device_id and str(device_id) in self.device_transport_failed):
            raise DispatchPrevented("Stopped before runner dispatch.")


def _admit_dispatch(stop, device_id: str | None = None):
    with stop.dispatch_lock:
        stop.check_dispatch(device_id=device_id)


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
        **({"phone_roles": sorted(scn["phone_roles"], key=lambda row: row["role_id"])}
           if scn.get("phone_roles") else {}),
        "defaults": scn.get("defaults", {}),
        "nodes": [
            {
                "id": n["id"], "kind": n["kind"], "app_id": n["app_id"], "action_id": n["action_id"],
                "device_id": n["device_id"], "target_device_id": n["target_device_id"],
                **({key: n[key] for key in ("device_role_id", "target_device_role_id") if n.get(key)}
                   if scn.get("phone_roles") else {}),
                "inputs": resolved[n["id"]]["inputs"],
                "session_inputs": resolved[n["id"]]["session_inputs"],
                "policies": resolved[n["id"]]["policies"],
                **({"recipient_check": resolved[n["id"]]["recipient_check"]}
                   if resolved[n["id"]].get("recipient_check") else {}),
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


def _saved_app_version_finding(app, device):
    """Describe saved inventory only; never establish live compatibility or admission."""
    expected = str(app.get("version") or "")
    package = app.get("package")
    entry = next((p for p in (device.get("packages") or []) if package and p.get("package") == package), {})
    observed = str(entry.get("app_version") or "")
    origin = _derive_device_origin(device) if device else "unknown"
    source = {"physical": "stored_phone_inventory", "synthetic": "demo_fixture"}.get(origin, "unknown")
    comparison = ("not_established" if not expected or not observed else
                  "matches_pin" if expected == observed else "differs_from_pin")
    return {
        "comparison": comparison, "source": source, "recorded_version": observed, "pinned_version": expected,
        "observed_at": str(device.get("package_scan") or "") if observed or device.get("package_inventory_complete") is True else "",
        "latest_scan_failed": bool(device.get("package_scan_error")),
    }


def _planned_app_compatibility(node, app, device):
    """Compare exact catalogue and stored inventory facts, never probe or qualify a phone."""
    action = next((a for a in app.get("actions", []) if a.get("id") == node.get("action_id")), None)
    expected = str(app.get("version") or "")
    platform = str(app.get("platform") or "")
    device_os = str(device.get("platform") or device.get("platform_family") or "").lower()
    installed = next((p for p in (device.get("packages") or []) if p.get("package") == app.get("package")), {})
    observed = str(installed.get("app_version") or "")
    origin = _derive_device_origin(device) if device else "unknown"
    source = {"synthetic": "demo_fixture", "physical": "stored_phone_inventory"}.get(origin,"unknown")
    if not action:
        status = "action_not_declared"
    elif device_os and platform and platform != device_os:
        status = "platform_mismatch"
    elif not device_os or not platform or not expected or not observed or source == "unknown":
        status = "version_not_established"
    elif expected != observed:
        status = "differs_from_pin"
    else:
        status = "matches_pin"
    return {"status":status, "source":source, "app_platform":platform,
            "expected_version":expected,"inventory_version":observed,"action_declared":bool(action),
            "physical_qualified":False}


def _describe_planned_bindings(scn, devs, defs, resolved, waves, configured, version_findings=None):
    """Read-only projection. A binding and a declared graph are not device readiness or approval."""
    nodes = {n["id"]: n for n in scn["nodes"] if n["kind"] == "action"}
    ordered = [nid for wave in waves for nid in wave if nid in nodes]
    ordered.extend(nid for nid in nodes if nid not in ordered)
    ids = [nodes[nid][field] for nid in ordered for field in ("device_id", "target_device_id")
           if nodes[nid].get(field)]
    channel, issue = "unassigned", ""
    if ids:
        try:
            channel = classify_execution_devices(ids, devs)["execution_channel"]
        except (ValueError, PermissionError) as err:
            channel, issue = "blocked", str(err)
    def phone(did):
        dev = devs.get(did, {})
        return {"id": did, "label": dev.get("alias", ""),
                "origin": dev.get("recorded_device_kind", wb.recorded_device_kind(dev)),
                "transport": dev.get("transport", "")} if did else None
    kinds = sorted({phone(did)["origin"] for did in ids})
    if issue == "Mixed synthetic and physical execution is not permitted within a single workflow.":
        issue = "These recorded device types cannot share one execution channel. Review the assignments."
    rows = []
    for nid in ordered[:32]:
        n = nodes[nid]
        binding = (resolved.get(nid, {}).get("recipient_check") or {}).get("binding") or {}
        app = defs.get(n["app_id"]) or {}
        did = n.get("device_id")
        dev = devs.get(did) or {}
        version = (version_findings or {}).get((did, n["app_id"]))
        rows.append({"id":nid, "label":n["label"], "app":app.get("name") or n["app_id"],
                     "phone":phone(did), "peer":phone(n.get("target_device_id")),
                     "compatibility":_planned_app_compatibility(n, app, dev),
                     "app_version":version if version is not None else _saved_app_version_finding(app, dev),
                     "recipient": "saved_contact_match" if binding.get("selection") == "configured_contact" else "not_established"})
    return {"status":"review_only", "channel":channel, "channel_issue":issue, "plan_configured":bool(configured),
            "total_steps":len(ordered), "steps":rows, "recorded_device_kinds":kinds, "live_checked":False, "execution_authorized":False,
            "scope":"Local plan bindings only. No command was issued."}


def preview_run_bindings(raw: dict) -> dict:
    validated = validate_scenario(raw, local_binding_review=True)
    review = validated.get("binding_review") or {
        "status":"review_only", "channel":"unassigned", "channel_issue":"", "plan_configured":False,
        "total_steps":0, "steps":[], "live_checked":False, "execution_authorized":False,
        "scope":"Local plan bindings only. No command was issued.",
    }
    return review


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
    if diag.get("gtl_log_url"):
        evidence.append({"kind": "gtl", "url": diag.get("gtl_log_url")})
    from session_recorder import parameter_description
    detail = parameter_description(diag.get("parameters") or {})
    return evidence, detail, str(diag.get("app_version") or ""), str(diag.get("supported_version") or "")


def _infer_device_environment_safe(dev: dict[str, Any] | None = None, serial: str = "") -> str:
    """Resolve ``device_environment`` safely so ``emulator-*`` is always ``virtual``."""
    d = dev if isinstance(dev, dict) else {}
    eff_serial = str(serial or d.get("serial") or "").strip()
    try:
        import journal_store
        return journal_store.infer_device_environment(
            serial=eff_serial,
            explicit=str(d.get("device_environment") or d.get("environment_kind") or "").strip(),
            device_id=str(d.get("id") or "").strip(),
            model=str(d.get("model") or "").strip(),
            device_snapshot=d,
        )
    except Exception:
        if eff_serial.lower().startswith("emulator-"):
            return "virtual"
        raw_kind = str(d.get("device_environment") or d.get("environment_kind") or "").strip().lower()
        if raw_kind in {"virtual", "physical", "none", "unknown"}:
            return raw_kind
        origin = _derive_device_origin(d)
        if origin in {"virtual", "synthetic"}:
            return "virtual"
        if origin == "physical":
            return "physical"
        return "unknown"


def _step_check_mode(node: dict[str, Any]) -> str:
    """Determine declared check mode for an expected-outcomes step without silent manual downgrade."""
    explicit = str(node.get("check_mode") or node.get("expected_check_mode") or "").strip().lower()
    if explicit in {"automated_state", "witness_http", "evidence_hash", "manual_review", "negative_control"}:
        return explicit
    assertions = node.get("assertions") if isinstance(node.get("assertions"), dict) else {}
    if node.get("is_negative_control") is True or str(assertions.get("check") or "").strip().lower() == "negative_control":
        return "negative_control"
    if str(assertions.get("expected_sha256") or node.get("expected_sha256") or "").strip():
        return "evidence_hash"
    if str(assertions.get("check") or "").strip().lower() == "witness_http" or str(node.get("witness_url") or assertions.get("target_url") or "").strip():
        return "witness_http"
    a_mode = str(assertions.get("check_mode") or "").strip().lower()
    if a_mode in {"automated_state", "witness_http", "evidence_hash", "manual_review", "negative_control"}:
        return a_mode
    if str(assertions.get("check") or "").strip().lower() == "manual":
        return "manual_review"
    return "automated_state"


def _run_artifacts_dir(srun_id: str) -> Path:
    safe_id = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(srun_id or "").strip()) or "unknown_run"
    return wb.DATA / "runs" / safe_id


def update_device_claims(
    target: dict[str, Any] | str,
    *,
    provisioned: bool | None = None,
    read_back_confirmed: bool | None = None,
    executed: bool | None = None,
    verified: bool | None = None,
    extracted_or_parsed: bool | None = None,
    source_event: str = "",
    persist: bool = True,
) -> dict[str, Any]:
    """Update ``synthetic_provenance.device_claims`` accurately without fabricating unverified claims.

    Refuses to mark ``read_back_confirmed`` or ``verified_on_device`` as True when
    ``provisioned`` is False.
    """
    if isinstance(target, dict):
        existing_sp = target.get("synthetic_provenance") if isinstance(target.get("synthetic_provenance"), dict) else None
        raw_claims = (
            target.get("device_claims")
            if isinstance(target.get("device_claims"), dict)
            else (
                existing_sp.get("device_claims")
                if existing_sp is not None and isinstance(existing_sp.get("device_claims"), dict)
                else {}
            )
        )
        claims = dict(raw_claims or {})
        srun_id = ""
        scn_id = str(target.get("id") or "").strip()
    else:
        clean_id = str(target or "").strip()
        if not clean_id:
            raise ValueError("target must be a scenario dict, scenario_id, or scenario_run_id.")
        claims = {}
        srun_id = clean_id if clean_id.startswith("srun-") else ""
        scn_id = "" if srun_id else clean_id
        with wb.transaction() as db:
            if srun_id:
                row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
                if row is None:
                    raise LookupError(f"Scenario run '{srun_id}' not found.")
                fit = json.loads(row["fitness_json"] or "{}")
                existing_sp = fit.get("synthetic_provenance") if isinstance(fit.get("synthetic_provenance"), dict) else None
                raw_claims = (
                    fit.get("device_claims")
                    if isinstance(fit.get("device_claims"), dict)
                    else (
                        existing_sp.get("device_claims")
                        if existing_sp is not None and isinstance(existing_sp.get("device_claims"), dict)
                        else {}
                    )
                )
                claims = dict(raw_claims or {})
            else:
                row = db.execute("SELECT body FROM scenarios WHERE id = ?", (scn_id,)).fetchone()
                if row is None:
                    raise LookupError(f"Scenario '{scn_id}' not found.")
                body_obj = json.loads(row["body"] or "{}")
                existing_sp = body_obj.get("synthetic_provenance") if isinstance(body_obj.get("synthetic_provenance"), dict) else None
                raw_claims = (
                    body_obj.get("device_claims")
                    if isinstance(body_obj.get("device_claims"), dict)
                    else (
                        existing_sp.get("device_claims")
                        if existing_sp is not None and isinstance(existing_sp.get("device_claims"), dict)
                        else {}
                    )
                )
                claims = dict(raw_claims or {})

    current_prov = bool(claims.get("provisioned") or claims.get("provisioned_on_device"))
    if provisioned is not None:
        new_prov = bool(provisioned)
        claims["provisioned"] = new_prov
        claims["provisioned_on_device"] = new_prov
    else:
        new_prov = current_prov
        claims.setdefault("provisioned", new_prov)
        claims.setdefault("provisioned_on_device", new_prov)

    if read_back_confirmed is True and not new_prov:
        raise ValueError("Cannot mark read_back_confirmed=True before provisioning is verified.")
    if verified is True and not (new_prov or executed is True or claims.get("executed_on_device") is True):
        raise ValueError("Cannot mark verified_on_device=True before provisioning or execution is verified.")

    if read_back_confirmed is not None:
        claims["read_back_confirmed"] = bool(read_back_confirmed)
    else:
        claims.setdefault("read_back_confirmed", False)
    if executed is not None:
        claims["executed_on_device"] = bool(executed)
    else:
        claims.setdefault("executed_on_device", False)
    if verified is not None:
        claims["verified_on_device"] = bool(verified)
    else:
        claims.setdefault("verified_on_device", False)
    if extracted_or_parsed is not None:
        claims["extracted_or_parsed"] = bool(extracted_or_parsed)
    else:
        claims.setdefault("extracted_or_parsed", False)
    if source_event:
        claims["last_claim_event"] = str(source_event).strip()[:120]
    claims["updated_at"] = wb.now()

    if isinstance(target, dict):
        target["device_claims"] = copy.deepcopy(claims)
        existing_sp = target.get("synthetic_provenance")
        if isinstance(existing_sp, dict) and existing_sp.get("is_synthetic") is True:
            existing_sp["device_claims"] = copy.deepcopy(claims)
        if isinstance(target.get("metadata"), dict):
            meta_sp = target["metadata"].get("synthetic_provenance")
            if isinstance(meta_sp, dict) and meta_sp.get("is_synthetic") is True:
                meta_sp["device_claims"] = copy.deepcopy(claims)
    if persist:
        with wb.transaction() as db:
            if srun_id:
                row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
                if row is not None:
                    fit = json.loads(row["fitness_json"] or "{}")
                    fit["device_claims"] = copy.deepcopy(claims)
                    existing_sp = fit.get("synthetic_provenance")
                    if isinstance(existing_sp, dict) and existing_sp.get("is_synthetic") is True:
                        existing_sp["device_claims"] = copy.deepcopy(claims)
                        fit["synthetic_provenance"] = existing_sp
                    db.execute("UPDATE scenario_runs SET fitness_json = ? WHERE id = ?", (json.dumps(fit), srun_id))
            elif scn_id:
                row = db.execute("SELECT body FROM scenarios WHERE id = ?", (scn_id,)).fetchone()
                if row is not None:
                    body_obj = json.loads(row["body"] or "{}")
                    body_obj["device_claims"] = copy.deepcopy(claims)
                    existing_sp = body_obj.get("synthetic_provenance")
                    if isinstance(existing_sp, dict) and existing_sp.get("is_synthetic") is True:
                        existing_sp["device_claims"] = copy.deepcopy(claims)
                        body_obj["synthetic_provenance"] = existing_sp
                    meta = body_obj.get("metadata") if isinstance(body_obj.get("metadata"), dict) else {}
                    meta_sp = meta.get("synthetic_provenance")
                    if isinstance(meta_sp, dict) and meta_sp.get("is_synthetic") is True:
                        meta_sp["device_claims"] = copy.deepcopy(claims)
                        body_obj["metadata"] = meta
                    db.execute("UPDATE scenarios SET body = ? WHERE id = ?", (json.dumps(body_obj, ensure_ascii=False), scn_id))
    return claims


def apply_disposable_emulator_route_config(
    cfg: dict[str, Any],
    serial: str,
    *,
    allow_disposable_emulator: bool = False,
    disposable_emulator_authorised: bool = False,
    avd_name: str = "",
    disposable_avd_name: str = "",
    persistent_appium_session: Any = None,
) -> dict[str, Any]:
    """Attach and validate explicit disposable-emulator route and persistent session options."""
    out = dict(cfg)
    want_disp = bool(
        allow_disposable_emulator
        or disposable_emulator_authorised
        or out.get("allow_disposable_emulator") is True
        or out.get("disposable_emulator_authorised") is True
    )
    if want_disp:
        eff_avd = str(
            disposable_avd_name
            or avd_name
            or out.get("disposable_avd_name")
            or out.get("avd_name")
            or ""
        ).strip()
        candidate = dict(out)
        candidate["allow_disposable_emulator"] = True
        candidate["disposable_emulator_authorised"] = True
        candidate["device_environment"] = "virtual"
        if eff_avd:
            candidate["avd_name"] = eff_avd
            candidate["disposable_avd_name"] = eff_avd
        import action_runner
        route_info = action_runner.validate_disposable_emulator_route(candidate, serial)
        candidate.update(route_info)
        out = candidate
    if persistent_appium_session is not None and persistent_appium_session is not False:
        out["persistent_appium_session"] = copy.deepcopy(persistent_appium_session)
    return out


def compile_node_config(
    node: dict,
    scenario: dict,
    device_map: dict[str, dict],
    seq: int,
    *,
    runtime_outputs: dict[str, Any] | None = None,
    runtime_states: dict[str, str] | None = None,
    produced_file_receipts: dict[str, list[dict[str, Any]]] | None = None,
    strict_runtime: bool = False,
    planned_markers=None,
    marker_iteration: int = 1,
    marker_repetition: int = 1,
    allow_disposable_emulator: bool = False,
    disposable_emulator_authorised: bool = False,
    avd_name: str = "",
    disposable_avd_name: str = "",
    persistent_appium_session: Any = None,
) -> dict:
    """Compile a node config and wire authorised disposable-AVD / persistent Appium metadata."""
    cfg = _base_compile_node_config(
        node,
        scenario,
        device_map,
        seq,
        runtime_outputs=runtime_outputs,
        runtime_states=runtime_states,
        produced_file_receipts=produced_file_receipts,
        strict_runtime=strict_runtime,
        planned_markers=planned_markers,
        marker_iteration=marker_iteration,
        marker_repetition=marker_repetition,
    )
    did = str(node.get("device_id") or "")
    dev_obj = device_map.get(did) or {}
    serial = str(dev_obj.get("serial") or "").strip()
    scn_allow = bool(
        allow_disposable_emulator
        or disposable_emulator_authorised
        or scenario.get("allow_disposable_emulator") is True
        or scenario.get("disposable_emulator_authorised") is True
        or str(scenario.get("execution_route") or "").strip().lower() == "disposable_emulator"
    )
    eff_avd = str(
        disposable_avd_name
        or avd_name
        or scenario.get("disposable_avd_name")
        or scenario.get("avd_name")
        or (dev_obj.get("details") or {}).get("avd_name")
        or ""
    ).strip()
    eff_persist = (
        persistent_appium_session
        if persistent_appium_session is not None
        else scenario.get("persistent_appium_session")
    )
    cfg = apply_disposable_emulator_route_config(
        cfg,
        serial,
        allow_disposable_emulator=scn_allow,
        disposable_emulator_authorised=bool(
            disposable_emulator_authorised
            or scenario.get("disposable_emulator_authorised") is True
            or scn_allow
        ),
        avd_name=eff_avd,
        disposable_avd_name=eff_avd,
        persistent_appium_session=eff_persist,
    )
    if serial and "device_environment" not in cfg:
        cfg["device_environment"] = _infer_device_environment_safe(dev_obj, serial)
    cfg["expected_check_mode"] = _step_check_mode(node)
    return cfg


def enforce_no_automated_downgrade(
    check_mode: str,
    observed: dict[str, Any] | None,
) -> dict[str, Any]:
    """Ensure a failed automated check is never silently downgraded to ``manual`` or ``passed``."""
    obs = dict(observed) if isinstance(observed, dict) else {}
    mode = str(check_mode or "automated_state").strip().lower()
    if mode not in {"automated_state", "witness_http", "evidence_hash"}:
        return obs
    raw_check = str(obs.get("check") or "").strip().lower()
    raw_mode = str(obs.get("check_mode") or "").strip().lower()
    raw_state = str(obs.get("state") or "").strip().lower()
    failed = bool(obs.get("passed") is False or obs.get("error") or raw_state in {"failed", "error"})
    if failed and (raw_check == "manual" or raw_mode == "manual_review" or obs.get("fallback_to_manual") is True):
        obs["check"] = mode
        obs["check_mode"] = mode
        obs["state"] = "failed"
        obs["passed"] = False
        obs["downgrade_prevented"] = True
    return obs


def _result_for_execution(node_out, node, cfg, *args: Any, **kwargs: Any):
    res = _base_result_for_execution(node_out, node, cfg, *args, **kwargs)
    mode = str((cfg if isinstance(cfg, dict) else {}).get("expected_check_mode") or "").strip().lower()
    if mode in {"automated_state", "witness_http", "evidence_hash"}:
        if res.verdict == "failed" and isinstance(res.diagnostics, dict):
            if str(res.diagnostics.get("check") or "").strip().lower() == "manual":
                res.diagnostics["check"] = mode
                res.diagnostics["downgrade_prevented"] = True
    return res


def record_automated_action_with_provenance(
    *,
    device: dict[str, Any] | None = None,
    device_serial: str = "",
    device_environment: str = "",
    provenance_dimensions: dict[str, Any] | None = None,
    device_platform: str = "",
    device_os_version: str = "",
    device_os_version_source: str = "",
    observed_app_version: str = "",
    observed_app_version_source: str = "",
    observed_at_utc: str = "",
    android_release: str = "",
    **kwargs: Any,
) -> dict[str, Any]:
    """Record an automated Journal entry with explicit environment, serial, and provenance dimensions."""
    import journal_store
    dev = device if isinstance(device, dict) else {}
    snap = kwargs.get("device_snapshot") if isinstance(kwargs.get("device_snapshot"), dict) else {}
    eff_serial = str(device_serial or dev.get("serial") or "").strip()
    eff_env = _infer_device_environment_safe(
        {**dev, **({"device_environment": device_environment} if device_environment else {})},
        eff_serial,
    )
    eff_dims = journal_store.normalise_provenance_dimensions(
        {
            "entry_kind": "automated_action",
            "device_id": str(kwargs.get("device_id") or dev.get("id") or ""),
            "device_snapshot": snap,
            "synthetic_provenance": kwargs.get("synthetic_provenance"),
            "parameters": kwargs.get("parameters") or {},
        },
        raw_dimensions=provenance_dimensions,
        device_serial=eff_serial,
        device_environment_hint=eff_env,
    )
    params = dict(kwargs.get("parameters") or {}) if isinstance(kwargs.get("parameters"), dict) else {}
    if eff_serial and "device_serial" not in params:
        params["device_serial"] = eff_serial
    eff_platform = str(
        device_platform or dev.get("platform") or snap.get("platform") or ""
    ).strip().lower()
    eff_os_ver = str(
        device_os_version or params.get("device_os_version") or snap.get("device_os_version") or ""
    ).strip()
    eff_os_src = str(
        device_os_version_source or params.get("device_os_version_source") or snap.get("device_os_version_source") or ""
    ).strip()
    eff_obs_app = str(
        observed_app_version or params.get("observed_app_version") or snap.get("observed_app_version") or ""
    ).strip()
    eff_obs_app_src = str(
        observed_app_version_source or params.get("observed_app_version_source") or snap.get("observed_app_version_source") or ""
    ).strip()
    eff_obs_at = str(
        observed_at_utc or params.get("observed_at_utc") or snap.get("observed_at_utc") or ""
    ).strip()
    if eff_platform == "ios":
        eff_android_release = ""
        params["android_release"] = ""
    else:
        eff_android_release = str(
            android_release or params.get("android_release") or snap.get("android_release") or ""
        ).strip()
    kwargs["parameters"] = params
    return journal_store.record_automated_action(
        device_environment=eff_env,
        device_serial=eff_serial,
        device_platform=eff_platform,
        device_os_version=eff_os_ver,
        device_os_version_source=eff_os_src,
        observed_app_version=eff_obs_app,
        observed_app_version_source=eff_obs_app_src,
        observed_at_utc=eff_obs_at,
        android_release=eff_android_release,
        provenance_dimensions=eff_dims,
        **kwargs,
    )


def build_run_expected_outcomes(
    srun_id: str,
    scn: dict[str, Any],
    active_nodes: list[dict[str, Any]],
    *,
    devices: dict[str, dict[str, Any]] | None = None,
    created_at: str | None = None,
    author: str = "",
    persist_to_journal: bool = True,
    metadata: dict[str, Any] | None = None,
) -> tuple[Any, Path]:
    """Build, hash-lock, write ``expected_outcomes.json``, and attach it to Journal."""
    from puma_canvas.expected_outcomes import (
        ExpectedOutcome,
        build_expected_outcomes_manifest,
        write_expected_outcomes_json,
    )

    steps: list[ExpectedOutcome] = []
    seen_ids: set[str] = set()
    for node in active_nodes:
        if not isinstance(node, dict) or node.get("kind") != "action":
            continue
        nid = str(node.get("id") or "").strip()
        if not nid or nid in seen_ids:
            continue
        seen_ids.add(nid)
        assertions = node.get("assertions") if isinstance(node.get("assertions"), dict) else {}
        mode = _step_check_mode(node)
        is_neg = mode == "negative_control" or node.get("is_negative_control") is True
        exp_state = str(assertions.get("expected_state") or ("absent" if is_neg else ("manual_review" if mode == "manual_review" else "passed"))).strip()
        raw_http = assertions.get("expected_http_status")
        http_status = raw_http if (isinstance(raw_http, int) and not isinstance(raw_http, bool)) else None
        steps.append(
            ExpectedOutcome(
                step_id=nid,
                action_id=str(node.get("action_id") or "").strip(),
                label=str(node.get("label") or node.get("action_id") or nid).strip(),
                check_mode=mode,
                expected_state=exp_state,
                expected_value=assertions.get("expected_value"),
                expected_sha256=str(assertions.get("expected_sha256") or node.get("expected_sha256") or "").strip(),
                expected_http_status=http_status,
                target_url=str(assertions.get("target_url") or node.get("witness_url") or "").strip(),
                device_id=str(node.get("device_id") or "").strip(),
                app_id=str(node.get("app_id") or "").strip(),
                is_negative_control=is_neg,
                description=str(assertions.get("description") or assertions.get("expected") or node.get("expected") or "").strip(),
                parameters=dict(node.get("inputs") or {}) if isinstance(node.get("inputs"), dict) else {},
            )
        )

    for idx, neg in enumerate(scn.get("negative_controls") or [], start=1):
        if not isinstance(neg, dict):
            continue
        nid = str(neg.get("step_id") or neg.get("id") or f"negative_control_{idx}").strip()
        if not nid or nid in seen_ids:
            continue
        seen_ids.add(nid)
        steps.append(
            ExpectedOutcome(
                step_id=nid,
                action_id=str(neg.get("action_id") or "negative_control").strip(),
                label=str(neg.get("label") or neg.get("target") or nid).strip(),
                check_mode="negative_control",
                expected_state="absent",
                device_id=str(neg.get("device_id") or "").strip(),
                is_negative_control=True,
                description=str(neg.get("description") or f"Expected absent: {neg.get('target') or nid}").strip(),
                metadata={"target": str(neg.get("target") or nid)},
            )
        )

    dev_envs = {}
    for did, d in (devices or {}).items():
        if isinstance(d, dict):
            dev_envs[did] = _infer_device_environment_safe(d, str(d.get("serial") or ""))
    meta = dict(metadata or {})
    if dev_envs:
        meta["device_environments"] = dev_envs

    manifest = build_expected_outcomes_manifest(
        srun_id,
        str(scn.get("id") or "scenario"),
        steps,
        created_at=created_at,
        author=author,
        metadata=meta,
    )
    eo_path = _run_artifacts_dir(srun_id) / "expected_outcomes.json"
    write_expected_outcomes_json(manifest, eo_path)

    if persist_to_journal:
        import journal_store
        journal_store.attach_expected_outcomes(
            srun_id,
            manifest_sha256=manifest.manifest_sha256,
            scenario_id=str(scn.get("id") or ""),
            expected_outcomes_path=str(eo_path),
            expected_outcomes_json=manifest.to_dict(),
        )
    return manifest, eo_path


def finalize_run_outcomes(
    srun_id: str,
    manifest: Any,
    *,
    node_observations: dict[str, dict[str, Any]] | None = None,
    negative_controls: list[dict[str, Any]] | None = None,
    persist_to_journal: bool = True,
) -> dict[str, Any]:
    """Evaluate run outcomes strictly, populate ``NegativeSpaceLedger``, and persist both."""
    from puma_canvas.expected_outcomes import (
        NegativeSpaceLedger,
        evaluate_outcome,
        summarize_expected_outcomes,
    )

    node_rows: dict[str, dict[str, Any]] = {}
    try:
        with wb.transaction() as db:
            rows = db.execute(
                "SELECT node_id, device_id, state, outcome, error, run_id, started_at, ended_at "
                "FROM scenario_node_runs WHERE scenario_run_id = ?",
                (srun_id,),
            ).fetchall()
        for r in rows:
            node_rows[str(r["node_id"])] = dict(r)
    except Exception:
        node_rows = {}

    obs_map = node_observations if isinstance(node_observations, dict) else {}
    ledger = NegativeSpaceLedger(srun_id)
    evaluations: list[dict[str, Any]] = []

    for step in manifest.steps:
        explicit_obs = obs_map.get(step.step_id)
        if isinstance(explicit_obs, dict):
            obs = enforce_no_automated_downgrade(step.check_mode, explicit_obs)
        else:
            nr = node_rows.get(step.step_id)
            if nr is None:
                obs = {"attempted": False, "state": "not_attempted"}
            else:
                nr_state = str(nr.get("state") or "").strip().lower()
                if nr_state in {"pending", "skipped", "cancelled", "not_attempted", ""}:
                    obs = {"attempted": False, "state": nr_state or "not_attempted"}
                elif nr_state == "passed":
                    obs = {"attempted": True, "state": "passed", "passed": True}
                elif nr_state == "failed":
                    obs = {
                        "attempted": True,
                        "state": "failed",
                        "passed": False,
                        "error": str(nr.get("error") or nr.get("outcome") or "failed"),
                    }
                else:
                    obs = {
                        "attempted": True,
                        "state": nr_state,
                        "passed": False,
                        "error": str(nr.get("error") or "") if nr_state == "error" else "",
                    }
            obs = enforce_no_automated_downgrade(step.check_mode, obs)

        ev = evaluate_outcome(step, obs)
        evaluations.append(ev)

        if step.is_negative_control or step.check_mode == "negative_control":
            if ev["status"] == "negative_control_absent":
                ledger.record_negative_control(
                    str(step.metadata.get("target") or step.label or step.step_id),
                    absent=True,
                    step_id=step.step_id,
                    device_id=step.device_id,
                    reason=ev["reason"],
                    observed_evidence=ev.get("observed") or {},
                )
            elif ev["status"] == "negative_control_violated":
                ledger.record_negative_control(
                    str(step.metadata.get("target") or step.label or step.step_id),
                    absent=False,
                    step_id=step.step_id,
                    device_id=step.device_id,
                    reason=ev["reason"],
                    observed_evidence=ev.get("observed") or {},
                )
            elif ev["status"] == "not_attempted":
                ledger.record_not_attempted(
                    str(step.metadata.get("target") or step.label or step.step_id),
                    step_id=step.step_id,
                    device_id=step.device_id,
                    category="negative_control_unverified",
                    reason=ev["reason"],
                )
        elif ev["status"] == "not_attempted":
            ledger.record_not_attempted(
                step.label or step.step_id,
                step_id=step.step_id,
                device_id=step.device_id,
                reason=ev["reason"],
            )
        elif ev["status"] == "failed":
            ledger.record_attempted_failure(
                step.label or step.step_id,
                step_id=step.step_id,
                device_id=step.device_id,
                reason=ev["reason"],
                observed_evidence=ev.get("observed") or {},
            )

    for neg in negative_controls or []:
        if not isinstance(neg, dict):
            continue
        target = str(neg.get("target") or neg.get("step_id") or "").strip()
        if not target:
            continue
        if neg.get("checked") is False:
            ledger.record_not_attempted(
                target,
                step_id=str(neg.get("step_id") or ""),
                device_id=str(neg.get("device_id") or ""),
                category="negative_control_unverified",
                reason=str(neg.get("reason") or "Negative control was not checked."),
            )
        else:
            ledger.record_negative_control(
                target,
                absent=bool(neg.get("absent", False)),
                step_id=str(neg.get("step_id") or ""),
                device_id=str(neg.get("device_id") or ""),
                reason=str(neg.get("reason") or ""),
                observed_evidence=neg.get("observed_evidence") if isinstance(neg.get("observed_evidence"), dict) else {},
            )

    ns_payload = ledger.to_dict()
    ns_path = _run_artifacts_dir(srun_id) / "negative_space.json"
    ns_path.parent.mkdir(parents=True, exist_ok=True)
    ns_path.write_text(json.dumps(ns_payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = summarize_expected_outcomes(
        manifest,
        evaluations=evaluations,
        negative_space=ledger,
    )
    if persist_to_journal:
        import journal_store
        journal_store.attach_expected_outcomes(
            srun_id,
            manifest_sha256=manifest.manifest_sha256,
            scenario_id=manifest.scenario_id,
            expected_outcomes_path=str(_run_artifacts_dir(srun_id) / "expected_outcomes.json"),
            expected_outcomes_json=manifest.to_dict(),
            negative_space_json=ns_payload,
        )
    try:
        with wb.transaction() as db:
            row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
            if row is not None:
                fit = json.loads(row["fitness_json"] or "{}")
                fit["expected_outcomes_manifest_sha256"] = manifest.manifest_sha256
                fit["expected_outcomes_summary"] = summary
                fit["negative_space_summary"] = ledger.summary()
                fit["negative_space_path"] = str(ns_path)
                db.execute("UPDATE scenario_runs SET fitness_json = ? WHERE id = ?", (json.dumps(fit), srun_id))
    except Exception:
        pass
    return {
        "manifest_sha256": manifest.manifest_sha256,
        "evaluations": evaluations,
        "negative_space": ns_payload,
        "negative_space_path": str(ns_path),
        "summary": summary,
    }


def _append_lifecycle_safe(
    *,
    event_type: str,
    run_id: str = "",
    device_id: str = "",
    device_serial: str = "",
    device_environment: str = "",
    previous_epoch_id: str = "",
    environment_epoch_id: str = "",
    clock_offset_ms: int | None = None,
    device_time_utc: str = "",
    host_time_utc: str = "",
    snapshot_name: str = "",
    details: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    try:
        import journal_store
        return journal_store.append_environment_lifecycle_event(
            event_type=event_type,
            run_id=run_id,
            device_id=device_id,
            device_serial=device_serial,
            device_environment=device_environment,
            previous_epoch_id=previous_epoch_id,
            environment_epoch_id=environment_epoch_id,
            clock_offset_ms=clock_offset_ms,
            device_time_utc=device_time_utc,
            host_time_utc=host_time_utc,
            snapshot_name=snapshot_name,
            details=details,
        )
    except Exception:
        return None


class _PersistentRunDispatcher:
    """Routes stateful devices to scoped per-(run, device) persistent workers; others stay on legacy path."""

    _is_persistent_run_dispatcher = True

    def __init__(
        self,
        *,
        srun_id: str,
        stateful_device_ids: set[str],
        devices: dict[str, dict[str, Any]],
        device_serials: dict[str, str],
        artifacts_dir: Path,
        normal_bench_sha256: str = "",
        direct_local_run: bool = False,
        cancel_event: ExecutionStop | None = None,
    ) -> None:
        self.srun_id = str(srun_id or "")
        self.stateful_device_ids = {str(d) for d in stateful_device_ids if d}
        self.devices = dict(devices or {})
        self.device_serials = dict(device_serials or {})
        self.artifacts_dir = Path(artifacts_dir)
        self.normal_bench_sha256 = str(normal_bench_sha256 or "")
        self.direct_local_run = bool(direct_local_run)
        self.cancel_event = cancel_event
        self._lock = threading.Lock()
        self._device_locks: dict[str, threading.Lock] = {}
        self._clients: dict[str, Any] = {}
        self._port_stacks: dict[str, ExitStack] = {}
        self._cancel_hooks: dict[str, Any] = {}
        self._cleanup_evidence: dict[str, dict[str, Any]] = {}
        self._cleaned = False

    def _get_or_create_client(self, device_id: str, serial: str, config: dict[str, Any]):
        from puma_canvas.engine.executor import _ios_wda_port
        from puma_canvas.engine.persistent_session_worker import PersistentSessionWorkerClient
        from puma_canvas.normal_owned_dispatch import direct_hardware_sha256

        with self._lock:
            existing = self._clients.get(device_id)
            if existing is not None:
                return existing
            if self._cleaned:
                raise RuntimeError("Persistent run dispatcher already cleaned up.")
            dev_obj = self.devices.get(device_id) or {}
            platform = str(config.get("platform") or dev_obj.get("platform") or "android").strip().lower()
            hw_sha = ""
            port_stack = ExitStack()
            if self.normal_bench_sha256:
                try:
                    from puma_canvas.normal_bench import load_profile, target_profile
                    outer = load_profile(wb.DATA, project=wb.PROJECT)
                    tgt = target_profile(outer, device_id)
                    hw_sha = str(tgt.get("hardware_serial_sha256") or "")
                    if platform != "ios" and tgt.get("system_port"):
                        port_stack.enter_context(claim_devices([f"PUMA-UIA2-PORT-{tgt['system_port']}"]))
                except Exception:
                    port_stack.close()
                    raise
            if not hw_sha:
                hw_sha = direct_hardware_sha256(device_id) or hashlib.sha256(serial.encode("utf-8")).hexdigest()
            if platform == "ios":
                try:
                    port_stack.enter_context(claim_devices([f"PUMA-IOS-WDA-PORT-{_ios_wda_port(serial)}"]))
                except Exception:
                    port_stack.close()
                    raise
            dev_env = _infer_device_environment_safe(dev_obj, serial)
            client = PersistentSessionWorkerClient(
                scenario_run_id=self.srun_id,
                device_id=device_id,
                serial=serial,
                hardware_serial_sha256=hw_sha,
                platform=platform,
                appium_server=str(config.get("appium") or wb.APPIUM or ""),
                device_environment=dev_env,
                python_executable=wb.PYTHON,
                project_root=wb.PROJECT,
                log_dir=self.artifacts_dir / "persistent-workers" / device_id[:12],
                env_overrides={"PUMA_WORKBENCH_DATA": str(wb.DATA)},
            )
            self._clients[device_id] = client
            self._port_stacks[device_id] = port_stack
            if isinstance(self.cancel_event, ExecutionStop):
                hook = client.cancel_active
                self._cancel_hooks[device_id] = hook
                self.cancel_event.register_cancel_hook(hook)
            return client

    def __call__(self, config: dict, serial: str, output_dir: Path, timeout_s: int,
                 cancel_event: threading.Event) -> _RunnerCompletion:
        did = str(config.get("device_id") or "").strip()
        if did not in self.stateful_device_ids:
            return _default_node_executor(config, serial, output_dir, timeout_s, cancel_event)
        from puma_canvas.engine.executor import execute_step_via_persistent_worker
        with self._lock:
            dlock = self._device_locks.setdefault(did, threading.Lock())
        with dlock:
            client = self._get_or_create_client(did, serial, config)
            return execute_step_via_persistent_worker(client, config, serial, output_dir, timeout_s, cancel_event)

    def cleanup_all(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            if self._cleaned:
                return dict(self._cleanup_evidence)
            self._cleaned = True
            items = list(self._clients.items())
            stacks = dict(self._port_stacks)
            hooks = dict(self._cancel_hooks)
            self._clients.clear()
            self._port_stacks.clear()
            self._cancel_hooks.clear()
        evidence: dict[str, dict[str, Any]] = {}
        for did, client in items:
            if isinstance(self.cancel_event, ExecutionStop) and did in hooks:
                self.cancel_event.unregister_cancel_hook(hooks[did])
            try:
                evidence[did] = client.cleanup_and_close()
            except Exception as exc:
                evidence[did] = {
                    "route_active_at_end": False,
                    "route_stopped": False,
                    "location_reset_attempted": False,
                    "location_reset_confirmed": False,
                    "residual_location_state_possible": True,
                    "worker_pid": getattr(client, "worker_pid", None),
                    "session_uid": getattr(client, "session_uid", ""),
                    "driver_quit_attempted": False,
                    "driver_quit_returned": False,
                    "error": f"cleanup_exception:{type(exc).__name__}",
                    "note": str(exc)[:240],
                }
            finally:
                stack = stacks.pop(did, None)
                if stack is not None:
                    try:
                        stack.close()
                    except Exception:
                        pass
        for stack in stacks.values():
            try:
                stack.close()
            except Exception:
                pass
        self._cleanup_evidence = evidence
        return dict(evidence)


def _run_with_device_ownership(srun_id: str, scn: dict, cancel_event: ExecutionStop, device_serials: dict,
                               *, owner: ExitStack, synthetic_profile=None, **kwargs):
    provider = device_provider.get_device_provider()
    lease = None
    device_snapshots: dict[str, dict[str, Any]] = {}
    device_epochs: dict[str, str] = {}
    devs: dict[str, dict[str, Any]] = {}
    eo_manifest = None
    run_errored = False
    persistent_dispatcher: _PersistentRunDispatcher | None = None
    _obs_enabled = False
    _obs_collector = None
    _obs_targets_by_device: dict[str, list[dict[str, Any]]] = {}
    passed_transitions = kwargs.pop("environment_transition", None)
    provisioning_manifest = kwargs.pop("provisioning_manifest", None)
    allow_disp = kwargs.pop("allow_disposable_emulator", False)
    disp_auth = kwargs.pop("disposable_emulator_authorised", False)
    disp_avd_name = str(kwargs.pop("disposable_avd_name", "") or kwargs.pop("avd_name", "") or "").strip()
    persist_appium = kwargs.pop("persistent_appium_session", None)
    try:
        device_ids = [str(did) for did in device_serials.keys() if str(did).strip()]
        if device_ids:
            lease = provider.acquire_reservation(device_ids, owner=srun_id)
        devs = {d["id"]: d for d in wb.devices()}
        if any(devs.get(did, {}).get("serial", "") != serial for did, serial in device_serials.items()):
            raise DeviceBusy("A device assignment changed while waiting to acquire execution ownership.")
        if synthetic_profile is not None and any(
            _derive_device_origin(devs.get(did, {})) != "synthetic" for did in device_serials
        ):
            raise DeviceBusy("The synthetic device origin changed after confirmation.")

        trans_list: list[dict[str, Any]] = []
        if isinstance(passed_transitions, dict):
            trans_list.append(passed_transitions)
        elif isinstance(passed_transitions, list):
            trans_list.extend(t for t in passed_transitions if isinstance(t, dict))

        for did in device_ids:
            dev_obj = devs.get(did) or {}
            serial = str(dev_obj.get("serial") or device_serials.get(did) or "").strip()
            dev_env = _infer_device_environment_safe(dev_obj, serial)
            snap = None
            try:
                snap = provider.capture_environment_snapshot(did)
            except (LookupError, ValueError):
                snap = None
            if isinstance(snap, dict):
                snap_copy = copy.deepcopy(snap)
            else:
                snap_copy = {"device_id": did}
            snap_copy["serial"] = serial
            snap_copy["device_environment"] = dev_env
            device_snapshots[did] = snap_copy
            ep = str(
                snap_copy.get("device_epoch_id")
                or snap_copy.get("epoch_id")
                or dev_obj.get("active_epoch_id")
                or ""
            )
            if ep:
                device_epochs[did] = ep

            # Propagate fresh Farm environment transitions (e.g. snapshot_restored) into lifecycle ledger.
            try:
                from puma_canvas import farm_service as _fs
                farm_trans = _fs.list_environment_transitions(did, limit=1)
                if farm_trans:
                    trans_list.append(farm_trans[0])
            except Exception:
                pass

        # Record any fresh snapshot_restored transitions without duplicating epochs.
        seen_recorded_epochs: set[tuple[str, str]] = set()
        for tr in trans_list:
            tr_did = str(tr.get("device_id") or (device_ids[0] if device_ids else "")).strip()
            tr_ep = str(tr.get("environment_epoch_id") or "").strip()
            tr_type = str(tr.get("event_type") or "").strip().lower()
            if not tr_did or not tr_ep or (tr_did, tr_ep) in seen_recorded_epochs:
                continue
            seen_recorded_epochs.add((tr_did, tr_ep))
            tr_dev = devs.get(tr_did) or {}
            tr_serial = str(tr.get("device_serial") or tr_dev.get("serial") or device_serials.get(tr_did) or "").strip()
            tr_env = _infer_device_environment_safe(tr_dev, tr_serial)
            device_epochs[tr_did] = tr_ep
            if tr_did in device_snapshots:
                device_snapshots[tr_did]["device_epoch_id"] = tr_ep
                if tr.get("clock_offset_ms") is not None:
                    device_snapshots[tr_did]["clock_offset_ms"] = tr["clock_offset_ms"]
            already_logged = False
            try:
                import journal_store
                existing = journal_store.list_environment_lifecycle_events(
                    device_id=tr_did,
                    environment_epoch_id=tr_ep,
                )
                already_logged = any(ev.get("event_type") == tr_type for ev in existing)
            except Exception:
                pass
            if not already_logged and tr_type in {"snapshot_restored", "epoch_started", "clock_measured"}:
                _append_lifecycle_safe(
                    event_type=tr_type,
                    run_id=srun_id,
                    device_id=tr_did,
                    device_serial=tr_serial,
                    device_environment=tr_env,
                    previous_epoch_id=str(tr.get("previous_epoch_id") or ""),
                    environment_epoch_id=tr_ep,
                    clock_offset_ms=tr.get("clock_offset_ms"),
                    device_time_utc=str(tr.get("device_time_utc") or ""),
                    host_time_utc=str(tr.get("host_time_utc") or ""),
                    snapshot_name=str(tr.get("snapshot_name") or ""),
                    details={
                        "fresh_clock_measurement": tr.get("clock_offset_ms") is not None,
                        "source": "farm_environment_transition",
                    },
                )

        # Update device_claims accurately when verified provisioning manifest is present.
        if isinstance(provisioning_manifest, dict):
            sc = provisioning_manifest.get("summary_counts") if isinstance(provisioning_manifest.get("summary_counts"), dict) else {}
            prov_verified = bool(
                provisioning_manifest.get("transfer_verified") is True
                or (isinstance(sc.get("verified"), int) and sc["verified"] > 0)
            )
            readback_ok = bool(
                provisioning_manifest.get("read_back_confirmed") is True
                or provisioning_manifest.get("app_db_visibility") == "observed_in_app_db"
            )
            update_device_claims(
                srun_id,
                provisioned=prov_verified,
                read_back_confirmed=readback_ok if prov_verified else False,
                source_event="provisioning_manifest_attached",
                persist=True,
            )

        # Wire authorised disposable emulator / persistent Appium settings onto execution scenario copy.
        exec_scn = scn
        if allow_disp or disp_auth or persist_appium is not None:
            exec_scn = copy.deepcopy(scn)
            if allow_disp or disp_auth:
                exec_scn["allow_disposable_emulator"] = True
                exec_scn["disposable_emulator_authorised"] = True
                exec_scn["execution_route"] = "disposable_emulator"
            if disp_avd_name:
                exec_scn["avd_name"] = disp_avd_name
                exec_scn["disposable_avd_name"] = disp_avd_name
            if persist_appium is not None:
                exec_scn["persistent_appium_session"] = copy.deepcopy(persist_appium)

        # Build & hash-lock expected_outcomes.json before execution starts.
        active_nodes_eo = [
            n for n in (exec_scn.get("nodes") or [])
            if isinstance(n, dict) and n.get("kind") == "action"
        ]
        try:
            eo_manifest, eo_path = build_run_expected_outcomes(
                srun_id, exec_scn, active_nodes_eo, devices=devs, persist_to_journal=True,
            )
            with wb.transaction() as db:
                row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
                if row is not None:
                    fit = json.loads(row["fitness_json"] or "{}")
                    fit["expected_outcomes_manifest_sha256"] = eo_manifest.manifest_sha256
                    fit["expected_outcomes_path"] = str(eo_path)
                    db.execute("UPDATE scenario_runs SET fitness_json = ? WHERE id = ?", (json.dumps(fit), srun_id))
        except Exception:
            _LOG.exception("Failed to build expected_outcomes.json for run %s", srun_id)

        # Append run_started lifecycle event per assigned device (or run-level if no devices).
        if device_ids:
            for did in device_ids:
                dev_obj = devs.get(did) or {}
                serial = str(dev_obj.get("serial") or device_serials.get(did) or "").strip()
                _append_lifecycle_safe(
                    event_type="run_started",
                    run_id=srun_id,
                    device_id=did,
                    device_serial=serial,
                    device_environment=_infer_device_environment_safe(dev_obj, serial),
                    environment_epoch_id=device_epochs.get(did, ""),
                    clock_offset_ms=device_snapshots.get(did, {}).get("clock_offset_ms"),
                    details={"scenario_id": str(exec_scn.get("id") or "")},
                )
        else:
            _append_lifecycle_safe(
                event_type="run_started",
                run_id=srun_id,
                device_environment="none",
                details={"scenario_id": str(exec_scn.get("id") or "")},
            )

        # Opt-in Observer checkpoints (zero collector/ADB/iOS calls when disabled).
        if device_ids:
            try:
                from puma_canvas import observer_store as _obs_store
                _obs_enabled = bool(_obs_store.is_checkpoint_collection_enabled())
            except Exception:
                _obs_enabled = False
            if _obs_enabled:
                try:
                    from puma_canvas import observer_collector as _obs_collector
                    try:
                        _obs_defs = action_catalog.definitions(wb.RESEARCH)
                    except Exception:
                        _obs_defs = {}
                    _obs_seen: dict[str, set[str]] = {did: set() for did in device_ids}
                    for _node in (exec_scn.get("nodes") or []):
                        if not isinstance(_node, dict) or _node.get("kind") != "action":
                            continue
                        _aid = str(_node.get("app_id") or "").strip()
                        if not _aid or _aid == "synthetic":
                            continue
                        _ndid = str(_node.get("device_id") or "").strip()
                        if not _ndid and len(device_ids) == 1:
                            _ndid = device_ids[0]
                        if _ndid not in _obs_seen:
                            continue
                        _adef = _obs_defs.get(_aid) if isinstance(_obs_defs, dict) else None
                        _pkg = str((_adef or {}).get("package") or "").strip() if isinstance(_adef, dict) else ""
                        _tkey = _pkg or _aid
                        if _tkey in _obs_seen[_ndid]:
                            continue
                        _obs_seen[_ndid].add(_tkey)
                        _obs_targets_by_device.setdefault(_ndid, []).append({
                            "app_id": _aid,
                            "package": _pkg,
                        })
                    for did in device_ids:
                        _dev_obs = dict(devs.get(did) or {"id": did})
                        _dev_obs.setdefault("id", did)
                        _dev_obs["serial"] = str(_dev_obs.get("serial") or device_serials.get(did) or "").strip()
                        if device_epochs.get(did):
                            _dev_obs["active_epoch_id"] = device_epochs[did]
                        _obs_collector.collect_checkpoint_safe(
                            _dev_obs,
                            _obs_targets_by_device.get(did, ()),
                            checkpoint_kind="before_run",
                            scenario_run_id=srun_id,
                        )
                except Exception:
                    _LOG.exception("Observer before_run checkpoint failed for run %s", srun_id)

        worker_kwargs = dict(kwargs)
        if worker_kwargs.get("node_executor") is None and synthetic_profile is None and not wb.PREVIEW_ONLY and device_ids:
            try:
                from puma_canvas.engine.persistent_session_worker import scenario_device_needs_persistent_worker
                _sel_ids = worker_kwargs.get("selected_node_ids")
                if worker_kwargs.get("mode") == "selected" and _sel_ids:
                    _sel_set = set(_expand_selected_node_ids(exec_scn, _sel_ids))
                    _nodes_for_stateful = [n for n in active_nodes_eo if n.get("id") in _sel_set]
                else:
                    _nodes_for_stateful = active_nodes_eo
                _stateful_dids = {
                    did for did in device_ids
                    if scenario_device_needs_persistent_worker(_nodes_for_stateful, did)
                    and _derive_device_origin(devs.get(did) or {}) != "synthetic"
                }
                if _stateful_dids:
                    persistent_dispatcher = _PersistentRunDispatcher(
                        srun_id=srun_id,
                        stateful_device_ids=_stateful_dids,
                        devices=devs,
                        device_serials=device_serials,
                        artifacts_dir=_run_artifacts_dir(srun_id),
                        normal_bench_sha256=str(worker_kwargs.get("normal_bench_sha256") or ""),
                        direct_local_run=bool(worker_kwargs.get("direct_local_run")),
                        cancel_event=cancel_event,
                    )
                    worker_kwargs["node_executor"] = persistent_dispatcher
            except Exception:
                _LOG.exception("Failed initializing persistent session worker dispatcher for run %s", srun_id)
                raise

        _execute_scenario_worker(
            srun_id,
            exec_scn,
            cancel_event,
            devices=devs,
            device_snapshots=device_snapshots,
            device_epochs=device_epochs,
            **worker_kwargs,
        )
    except Exception as err:
        run_errored = True
        from puma_canvas.normal_saved_plan import OwnedPlanChanged
        message = str(err) if isinstance(err, (DeviceBusy, OwnedPlanChanged)) else "Execution ended unexpectedly. Inspect the run log and device."
        with wb.transaction() as db:
            db.execute("""UPDATE scenario_runs SET state='failed', ended_at=?, summary=?, log_text=?
                          WHERE id=? AND state IN ('running', 'cancelling', 'awaiting_intervention')""", (wb.now(), message, str(err), srun_id))
            db.execute("""UPDATE scenario_node_runs SET state='skipped', outcome=?
                          WHERE scenario_run_id=? AND state='pending'""", (message, srun_id))
            db.execute("""UPDATE scenario_node_runs SET state='inconclusive', ended_at=?, outcome=?
                          WHERE scenario_run_id=? AND state IN ('running', 'awaiting_intervention')""", (wb.now(), message, srun_id))
    finally:
        try:
            from puma_canvas.engine import intervention as _int_mod
            _int_mod.wake_run_waiters(srun_id, reason="cancelled" if cancel_event.is_set() else "expired")
        except Exception:
            pass
        if persistent_dispatcher is not None:
            try:
                cleanup_by_device = persistent_dispatcher.cleanup_all()
            except Exception as _c_err:
                _LOG.exception("Persistent worker cleanup raised unexpectedly for run %s", srun_id)
                cleanup_by_device = {
                    did: {
                        "route_active_at_end": False,
                        "route_stopped": False,
                        "location_reset_attempted": False,
                        "location_reset_confirmed": False,
                        "residual_location_state_possible": True,
                        "worker_pid": None,
                        "session_uid": "",
                        "error": f"dispatcher_cleanup_failed:{type(_c_err).__name__}",
                        "note": str(_c_err)[:240],
                    }
                    for did in persistent_dispatcher.stateful_device_ids
                }
            if cleanup_by_device:
                any_residual = any(
                    bool(ev.get("residual_location_state_possible"))
                    for ev in cleanup_by_device.values()
                    if isinstance(ev, dict)
                )
                try:
                    _lc_path = _run_artifacts_dir(srun_id) / "location_cleanup.json"
                    _lc_path.parent.mkdir(parents=True, exist_ok=True)
                    _lc_path.write_text(
                        json.dumps(
                            {
                                "scenario_run_id": srun_id,
                                "residual_location_state_possible": any_residual,
                                "devices": cleanup_by_device,
                            },
                            indent=2,
                            sort_keys=True,
                            ensure_ascii=False,
                        ) + "\n",
                        encoding="utf-8",
                    )
                except OSError:
                    pass
                try:
                    with wb.transaction() as db:
                        row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
                        if row is not None:
                            fit = json.loads(row["fitness_json"] or "{}")
                            if not isinstance(fit, dict):
                                fit = {}
                            fit["persistent_session_cleanup"] = cleanup_by_device
                            fit["location_cleanup_evidence"] = cleanup_by_device
                            fit["residual_location_state_possible"] = any_residual
                            if any_residual:
                                fit["location_cleanup_warning"] = (
                                    "One or more simulated-location workers did not confirm route stop and location reset. "
                                    "Verify the device location before reusing it."
                                )
                            db.execute("UPDATE scenario_runs SET fitness_json = ? WHERE id = ?", (json.dumps(fit), srun_id))
                except Exception:
                    _LOG.exception("Failed persisting location cleanup evidence for run %s", srun_id)
                for _cdid, _cev in cleanup_by_device.items():
                    _cdev = devs.get(_cdid) or {}
                    _cser = str(_cdev.get("serial") or device_serials.get(_cdid, "") or "").strip()
                    _append_lifecycle_safe(
                        event_type=(
                            "location_cleanup_unverified"
                            if _cev.get("residual_location_state_possible")
                            else "location_cleanup_completed"
                        ),
                        run_id=srun_id,
                        device_id=str(_cdid),
                        device_serial=_cser,
                        device_environment=_infer_device_environment_safe(_cdev, _cser),
                        environment_epoch_id=device_epochs.get(str(_cdid), ""),
                        details=_cev,
                    )

        final_state = "failed" if run_errored else "completed"
        try:
            with wb.transaction() as db:
                row = db.execute("SELECT state FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
                if row and row["state"]:
                    final_state = str(row["state"]).strip().lower()
        except Exception:
            pass

        # Evaluate expected outcomes + persist NegativeSpaceLedger.
        if eo_manifest is not None:
            try:
                finalize_run_outcomes(srun_id, eo_manifest, persist_to_journal=True)
            except Exception:
                _LOG.exception("Failed to finalize expected outcomes for run %s", srun_id)

        # Update executed_on_device honestly only when at least one non-synthetic node executed.
        try:
            with wb.transaction() as db:
                exec_cnt = db.execute(
                    "SELECT COUNT(*) FROM scenario_node_runs WHERE scenario_run_id = ? AND state IN ('passed', 'failed', 'inconclusive')",
                    (srun_id,),
                ).fetchone()
            if exec_cnt and int(exec_cnt[0] or 0) > 0 and synthetic_profile is None:
                update_device_claims(
                    srun_id,
                    executed=True,
                    source_event="scenario_execution_observed",
                    persist=True,
                )
        except Exception:
            pass

        end_ev_type = (
            "run_interrupted"
            if (run_errored or cancel_event.is_set() or final_state in {"failed", "cancelled", "cancelling"})
            else "run_completed"
        )
        end_targets = list(device_serials.keys()) if device_serials else [""]
        for did in end_targets:
            dev_obj = devs.get(did) or {}
            serial = str(dev_obj.get("serial") or device_serials.get(did, "") or "").strip()
            _append_lifecycle_safe(
                event_type=end_ev_type,
                run_id=srun_id,
                device_id=str(did or ""),
                device_serial=serial,
                device_environment=_infer_device_environment_safe(dev_obj, serial) if did else "none",
                environment_epoch_id=device_epochs.get(str(did or ""), ""),
                clock_offset_ms=device_snapshots.get(str(did or ""), {}).get("clock_offset_ms"),
                details={"final_state": final_state},
            )

        if _obs_enabled and _obs_collector is not None and device_ids:
            for did in device_ids:
                try:
                    _dev_obs = dict(devs.get(did) or {"id": did})
                    _dev_obs.setdefault("id", did)
                    _dev_obs["serial"] = str(_dev_obs.get("serial") or device_serials.get(did, "") or "").strip()
                    if device_epochs.get(did):
                        _dev_obs["active_epoch_id"] = device_epochs[did]
                    _obs_collector.collect_checkpoint_safe(
                        _dev_obs,
                        _obs_targets_by_device.get(did, ()),
                        checkpoint_kind="after_run",
                        scenario_run_id=srun_id,
                    )
                except Exception:
                    _LOG.exception("Observer after_run checkpoint failed for run %s", srun_id)

        if lease is not None:
            try:
                provider.release_reservation(lease)
            except Exception:
                _LOG.exception("Failed to release device reservation lease %s", getattr(lease, "lease_id", ""))
        try:
            import journal_store
            journal_store.sync_from_existing_history()
        except Exception:
            pass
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
    if predecessor.get("hard_blocked_reason") or predecessor.get("best_effort_blocked_reason"):
        return False
    state = predecessor.get("state", "")
    if state not in {"passed", "inconclusive", "failed"}:
        return False
    if state == "failed" and predecessor.get("on_failure") == "skip_dependents" and edge.get("condition") != "on_failure":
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
    from puma_canvas.engine.scheduler import _incoming_join_satisfied
    for wave in waves:
        for nid in wave:
            edges = incoming[nid]
            selected = _incoming_join_satisfied(
                edges, outcomes, _edge_is_eligible, _predecessor_completed_without_error,
            )
            if nid == node_id:
                return selected
            if nid in controls:
                outcomes[nid] = {"state": "passed" if selected else "skipped", "outcome": "Control node"}
    return False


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
                    run_id: str = "", gtl_log: str = "", shot_path: str = "", *, receipt=None) -> None:
    with wb.transaction() as db:
        _write_node_db(db, srun_id, nid, device_id, attempt, state, started_at, ended_at,
                       outcome, error, run_id, gtl_log, shot_path)
        if receipt:
            from puma_canvas.engine.recovery import finish
            receipt_id, terminal = receipt
            finish(db, receipt_id, **terminal)
            if run_id:
                row = db.execute("SELECT run_ids_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
                links = json.loads(row["run_ids_json"] or "[]")
                if run_id not in links:
                    db.execute("UPDATE scenario_runs SET run_ids_json = ? WHERE id = ?",
                               (json.dumps([*links, run_id]), srun_id))


def _is_strict_bench_active() -> bool:
    if os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256"):
        return True
    if wb.PREVIEW_ONLY:
        return False
    try:
        from puma_canvas.normal_bench import load_profile as _load_bench
        _load_bench(wb.DATA, project=wb.PROJECT)
        return True
    except PermissionError:
        return False


def _sha256_text_or_empty(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _resolve_runtime_lock_path() -> Path:
    candidates = (
        (
            wb.PROJECT / "requirements-canvas-native-darwin-arm64-py312.lock",
            wb.PROJECT / "requirements-canvas-native-win-amd64-py312.lock",
        )
        if sys.platform == "darwin"
        else (wb.PROJECT / "requirements-canvas-native-win-amd64-py312.lock",)
    )
    return next((p for p in candidates if p.is_file()), candidates[0])


def _grant_binding(scn, fingerprint, *, mode, iterations=1, selected_node_ids=None,
                   direct_local_run=False, require_known_mismatch=False):
    expanded = expand_scenario_blueprints(scn)
    selected = set(_expand_selected_node_ids(expanded, selected_node_ids)) if mode == "selected" else None
    devices = {d["id"]: d for d in wb.devices()}
    definitions = action_catalog.definitions(wb.RESEARCH)
    strict_profile = _is_strict_bench_active()
    profile_scope = str(wb.DATA)
    with wb.transaction() as db:
        decisions = version_policy.evaluate_plan_versions(
            expanded,
            devices,
            definitions,
            host_os=sys.platform,
            db=db,
            strict_profile=strict_profile,
            profile_scope=profile_scope,
            selected_node_ids=selected,
        )
    dec_by_nid = {str(d.get("node_id") or ""): d for d in decisions}
    bindings = {}
    hashed_bindings = {}
    for node in expanded["nodes"]:
        nid = node["id"]
        if node["kind"] != "action" or (selected is not None and nid not in selected):
            continue
        app_id = node["app_id"]
        if app_id == "synthetic":
            continue
        app = definitions[app_id]
        device = devices.get(node["device_id"], {})
        target_did = str(node.get("target_device_id") or "")
        target = devices.get(target_did, {}) if target_did else {}
        dec = dec_by_nid.get(nid) or version_policy.evaluate_node_version_decision(
            app_def=app,
            device=device,
            action_id=str(node.get("action_id") or ""),
            host_os=sys.platform,
            strict_profile=strict_profile,
            profile_scope=profile_scope,
        )
        status = str(dec.get("status") or version_policy.STATUS_UNKNOWN)
        if require_known_mismatch and status not in {
            version_policy.STATUS_EXACT_MATCH,
            version_policy.STATUS_KNOWN_MISMATCH,
        }:
            raise PermissionError(
                f"Exploratory authorisation refuses non-confirmed version status '{status}' "
                f"for {app.get('name') or app_id}."
            )
        drift = bool(status == version_policy.STATUS_KNOWN_MISMATCH)
        if drift and (app.get("bundle_path") or not re.fullmatch(r"[a-f0-9]{40}", app.get("commit", ""))):
            raise PermissionError("Exploratory execution needs an immutable Git-backed integration revision.")
        target_installed = (
            next((p for p in target.get("packages") or [] if p.get("package") == app["package"]), {})
            if target else {}
        )
        _src_hw = str(device.get("hardware_serial") or "").strip()
        if not _src_hw and not version_policy.is_non_hardware_serial(device.get("serial")):
            _src_hw = str(device.get("serial") or "").strip()
        _tgt_hw = str(target.get("hardware_serial") or "").strip()
        if target and not _tgt_hw and not version_policy.is_non_hardware_serial(target.get("serial")):
            _tgt_hw = str(target.get("serial") or "").strip()
        src_serial_sha = _sha256_text_or_empty(_src_hw)
        tgt_serial_sha = _sha256_text_or_empty(_tgt_hw)
        src_os = str(device.get("os_version") or device.get("android") or "")
        tgt_os = str(target.get("os_version") or target.get("android") or "")
        inputs_sha = hashlib.sha256(
            json.dumps(node.get("inputs") or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        obs_ver = str(dec.get("observed_version") or "")
        obs_build = str(dec.get("observed_build") or "")
        entry = {
            "action_id": str(node.get("action_id") or ""),
            "inputs_sha256": inputs_sha,
            "commit": str(app.get("commit") or ""),
            "package": str(app.get("package") or ""),
            "pinned": str(app.get("version") or ""),
            "pinned_version": str(app.get("version") or ""),
            "version": obs_ver,
            "observed_version": obs_ver,
            "build": obs_build,
            "observed_build": obs_build,
            "observation_source": str(dec.get("observation_source") or ""),
            "observation_label": str(dec.get("observation_label") or ""),
            "is_os_derived": bool(dec.get("is_os_derived")),
            "status": status,
            "device_id": str(node.get("device_id") or ""),
            "device": [src_serial_sha, str(device.get("active_epoch_id") or ""), src_os],
            "target_device_id": target_did,
            "target": [
                tgt_serial_sha,
                str(target.get("active_epoch_id") or ""),
                tgt_os,
                str(target_installed.get("app_version") or ""),
                str(target_installed.get("app_build") or ""),
            ],
            "drift": drift,
            "exception_eligible": bool(dec.get("exception_eligible") and not strict_profile),
            "remember_eligible": bool(dec.get("remember_eligible") and not strict_profile),
            "remembered_exception_active": bool(dec.get("remembered_exception_active") and not strict_profile),
            "remembered_exception_id": str(dec.get("remembered_exception_id") or "") if (dec.get("remembered_exception_active") and not strict_profile) else "",
        }
        bindings[nid] = entry
        hashed_bindings[nid] = entry
    runtime = {}
    for path in (wb.PYTHON, wb.PYTHON.parent.parent / "pyvenv.cfg", _resolve_runtime_lock_path()):
        runtime[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
    payload_list = [
        profile_scope,
        sys.platform,
        fingerprint,
        mode,
        iterations,
        sorted(str(x) for x in (selected_node_ids or ())),
        hashed_bindings,
        runtime,
    ]
    if direct_local_run:
        payload_list.append({"direct_local_run": True})
    digest = hashlib.sha256(json.dumps(
        payload_list, sort_keys=True,
    ).encode()).hexdigest()
    return digest, bindings


def _drift_validation(scn, skip_live_check, *, direct_local_run=False):
    val = validate_scenario(scn, require_live_devices=not skip_live_check)
    decisions = val.get("version_decisions") or []
    unapproved = [
        d for d in decisions
        if d.get("status") == version_policy.STATUS_KNOWN_MISMATCH
        and not d.get("remembered_exception_active")
    ]
    bad_status = [
        d for d in decisions
        if d.get("status") in {version_policy.STATUS_STALE, version_policy.STATUS_CONFLICTING}
    ]
    if bad_status:
        statuses = ", ".join(sorted({str(d.get("status")) for d in bad_status}))
        raise PermissionError(f"Version status ({statuses}) cannot be authorised for exploratory execution. Resolve or refresh readings first.")
    drift_msgs = [item for item in val["errors"] + val["warnings"] if item.get("code") == "version_drift"]
    if not unapproved and not drift_msgs:
        raise PermissionError("Exploratory authorisation requires a current version-drift blocker.")
    from puma_canvas.normal_readiness import QUALIFICATION_PLACEHOLDER_ERROR
    other = [
        item for item in val["errors"]
        if item.get("code") != "version_drift"
        and not (direct_local_run and item.get("message") == QUALIFICATION_PLACEHOLDER_ERROR)
    ]
    if other:
        raise ValueError("; ".join(item["message"] for item in other))
    if direct_local_run:
        readiness = val.get("normal_run_readiness") or {}
        if not readiness.get("quick_run_eligible"):
            reasons = list(readiness.get("quick_run_blockers") or [])
            if readiness.get("quick_run_missing_pledges"):
                reasons.append("Confirm the dedicated test phone pledge in Phones before running.")
            raise PermissionError("; ".join(reasons) or "Direct local drift run is not eligible.")
    return val


def authorise_exploratory_execution(raw, fingerprint, *, mode="complete", iterations=1,
                                    selected_node_ids=None, skip_live_check=False,
                                    direct_local_run: bool = False, exception_scope: str = "once"):
    if exception_scope != "once":
        raise ValueError("One-time exploratory authorisation requires exception_scope='once'. Use create_version_exception for remembered exceptions.")
    if wb.PREVIEW_ONLY:
        raise PermissionError("Exploratory drift authorisation is not available in Demo mode.")
    if direct_local_run:
        if (os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256")
                or os.environ.get("PUMA_NORMAL_PROBE_USB")
                or os.environ.get("PUMA_NORMAL_PROBE_WIFI")):
            raise PermissionError("Direct local run is unavailable under a discovery-only or bench-pinned launch.")
        from puma_canvas.normal_bench import load_profile as _load_bench
        try:
            _load_bench(wb.DATA, project=wb.PROJECT)
        except PermissionError:
            pass
        else:
            raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    scn = normalize_scenario(raw)
    val = _drift_validation(scn, skip_live_check, direct_local_run=direct_local_run)
    if not fingerprint or fingerprint != val["fingerprint"]:
        raise PermissionError("The scenario or observed app installation changed. Review the drift again.")
    if mode not in {"complete", "selected", "repeat", "step"}:
        raise ValueError("Invalid exploratory execution mode.")
    if mode == "selected" and (not selected_node_ids or not validate_selected_subset(scn, selected_node_ids)["valid"]):
        raise ValueError("Select a valid action subset before authorising drift.")
    binding, nodes = _grant_binding(
        scn, fingerprint, mode=mode, iterations=iterations, selected_node_ids=selected_node_ids,
        direct_local_run=direct_local_run, require_known_mismatch=True,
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


def _validation_for_execution(scn, grant, skip_live_check, *, mode, iterations=1, selected_node_ids=None,
                              direct_local_run: bool = False, remembered_exception_ids=None,
                              parent_scenario_run_id: str = ""):
    supplied_rem_ids = sorted({str(x).strip() for x in (remembered_exception_ids or ()) if str(x).strip()})
    strict_profile = _is_strict_bench_active()
    if grant:
        with _GRANT_LOCK:
            issued = _EXPLORATORY_GRANTS.pop(grant, None)
        if not issued or issued[0] <= time.monotonic():
            raise PermissionError("Exploratory authorisation is expired, unknown, or already used.")
        val = _drift_validation(scn, skip_live_check, direct_local_run=direct_local_run)
        binding, nodes = _grant_binding(
            scn, val["fingerprint"], mode=mode, iterations=iterations, selected_node_ids=selected_node_ids,
            direct_local_run=direct_local_run, require_known_mismatch=True,
        )
        if binding != issued[1]:
            raise PermissionError("The approved execution scope, app, device, or environment changed.")
        matched_ids = {
            str(n.get("remembered_exception_id") or "")
            for n in nodes.values()
            if n.get("remembered_exception_active") and n.get("remembered_exception_id")
        }
        if supplied_rem_ids and not set(supplied_rem_ids) <= matched_ids:
            raise PermissionError("Supplied remembered version exception is no longer valid for this scope.")
        for n in nodes.values():
            if n.get("drift"):
                if n.get("remembered_exception_active") and n.get("remembered_exception_id") and not strict_profile:
                    n["version_decision_mode"] = "exploratory_remembered"
                    n["exploratory_exception_scope"] = "remembered"
                else:
                    n["version_decision_mode"] = "exploratory_once"
                    n["exploratory_exception_scope"] = "once"
            else:
                n["version_decision_mode"] = "strict_match"
                n["exploratory_exception_scope"] = ""
        authorised = validate_scenario(scn, require_live_devices=not skip_live_check, allow_version_drift=True)
        if authorised["fingerprint"] != val["fingerprint"]:
            raise PermissionError("The approved execution changed during validation.")
        return authorised, binding, nodes

    val = validate_scenario(scn, require_live_devices=not skip_live_check)
    expanded = expand_scenario_blueprints(scn)
    selected = set(_expand_selected_node_ids(expanded, selected_node_ids)) if mode == "selected" else None
    active_decs = [
        d for d in (val.get("version_decisions") or [])
        if selected is None or str(d.get("node_id") or "") in selected
    ]
    if strict_profile:
        if supplied_rem_ids:
            raise PermissionError("Strict bench profiles do not allow remembered version exceptions.")
        return val, "", {}

    # Re-verify remembered exceptions directly against SQLite right before dispatch.
    devices = {d["id"]: d for d in wb.devices()}
    definitions = action_catalog.definitions(wb.RESEARCH)
    profile_scope = str(wb.DATA)
    now_iso = wb.now()
    matched_exc_ids: set[str] = set()
    rem_nodes: list[dict] = []
    unapproved_drift_present = False
    from puma_canvas.normal_readiness import QUALIFICATION_PLACEHOLDER_ERROR
    unrelated_blockers_by_node: dict[str, list[str]] = {}
    has_plan_other_blocker = False
    for err in (val.get("errors") or []):
        if not isinstance(err, dict):
            continue
        code = str(err.get("code") or "")
        msg = str(err.get("message") or code or "blocking_issue")
        if code == "version_drift":
            continue
        if direct_local_run and msg == QUALIFICATION_PLACEHOLDER_ERROR:
            continue
        err_nid = str(err.get("node_id") or "").strip()
        if err_nid:
            unrelated_blockers_by_node.setdefault(err_nid, []).append(msg)
        else:
            has_plan_other_blocker = True
    with wb.transaction() as db:
        fresh_decs = version_policy.evaluate_plan_versions(
            expanded,
            devices,
            definitions,
            host_os=sys.platform,
            db=db,
            strict_profile=False,
            profile_scope=profile_scope,
            selected_node_ids=selected,
            unrelated_blockers_by_node=unrelated_blockers_by_node,
        )
        for dec in fresh_decs:
            st = str(dec.get("status") or "")
            if st == version_policy.STATUS_KNOWN_MISMATCH:
                if dec.get("remembered_exception_active") and dec.get("remembered_exception_id"):
                    verified_exc = version_policy.find_matching_exception(db, dec, profile_scope=profile_scope)
                    if verified_exc and verified_exc.get("id") == dec.get("remembered_exception_id"):
                        matched_exc_ids.add(str(verified_exc["id"]))
                        rem_nodes.append(dec)
                    else:
                        unapproved_drift_present = True
                else:
                    unapproved_drift_present = True
            elif st in {version_policy.STATUS_STALE, version_policy.STATUS_CONFLICTING}:
                unapproved_drift_present = True
        if supplied_rem_ids and not set(supplied_rem_ids) <= matched_exc_ids:
            raise PermissionError(
                "One or more remembered version exceptions are expired, revoked, or no longer match this device/app/action scope."
            )
        has_unrelated_blocker = has_plan_other_blocker or any(
            unrelated_blockers_by_node.get(str(d.get("node_id") or ""))
            for d in fresh_decs
        )
        if rem_nodes and not unapproved_drift_present and not has_unrelated_blocker and active_decs is not None:
            for eid in sorted(matched_exc_ids):
                db.execute(
                    "UPDATE local_version_exceptions SET last_used_at = ? WHERE id = ? AND revoked_at = ''",
                    (now_iso, eid),
                )
    if rem_nodes and not unapproved_drift_present and not has_unrelated_blocker:
        binding, nodes = _grant_binding(
            scn, val["fingerprint"], mode=mode, iterations=iterations, selected_node_ids=selected_node_ids,
            direct_local_run=direct_local_run, require_known_mismatch=False,
        )
        for n in nodes.values():
            if n.get("drift") and n.get("remembered_exception_active") and n.get("remembered_exception_id"):
                n["version_decision_mode"] = "exploratory_remembered"
                n["exploratory_exception_scope"] = "remembered"
            else:
                n["version_decision_mode"] = "strict_match"
                n["exploratory_exception_scope"] = ""
        return val, binding, nodes
    return val, "", {}


def _apply_exploratory_policy(cfg, node_id, bindings, *, enforce_pin, parent_scenario_run_id: str = ""):
    expected = bindings.get(node_id, {})
    if parent_scenario_run_id:
        cfg["parent_scenario_run_id"] = str(parent_scenario_run_id)
        cfg.setdefault("provenance", {})["parent_scenario_run_id"] = str(parent_scenario_run_id)
    if enforce_pin or bindings:
        cfg["policies"]["require_app_version"] = True
        if bindings and "version_decision_mode" not in cfg:
            cfg["version_decision_mode"] = str(expected.get("version_decision_mode") or "strict_match")
    if expected.get("drift"):
        if (cfg["commit"], cfg["package"], cfg["version"]) != (expected["commit"], expected["package"], expected["pinned"]):
            raise PermissionError("The authorised integration changed before dispatch.")
        vd_mode = str(expected.get("version_decision_mode") or "").strip()
        if not vd_mode:
            vd_mode = "exploratory_remembered" if expected.get("remembered_exception_id") else "exploratory_once"
        cfg["policies"]["require_app_version"] = False
        cfg["version_decision_mode"] = vd_mode
        cfg["remembered_exception_id"] = str(expected.get("remembered_exception_id") or "")
        if expected.get("observation_source"):
            cfg["observation_source"] = str(expected["observation_source"])
        if expected.get("observation_label"):
            cfg["observation_label"] = str(expected["observation_label"])
        if "is_os_derived" in expected:
            cfg["is_os_derived"] = bool(expected["is_os_derived"])
        cfg["exploratory_installation"] = {
            "version": expected["version"],
            "build": expected["build"],
            "observation_source": str(expected.get("observation_source") or ""),
        }
        tgt_raw = expected.get("target") or ()
        tgt_did = str(expected.get("target_device_id") or "")
        if tgt_did:
            tgt_dev = next((d for d in wb.devices() if d.get("id") == tgt_did), None)
            if not tgt_dev:
                raise PermissionError("Target device is no longer registered for exploratory execution.")
            expected_sha = str(tgt_raw[0]) if tgt_raw else ""
            actual_sha = _sha256_text_or_empty(tgt_dev.get("hardware_serial") or tgt_dev.get("serial") or "")
            if expected_sha and actual_sha != expected_sha:
                raise PermissionError("Target device identity changed before exploratory execution.")
            tgt_ver = str(tgt_raw[3]) if len(tgt_raw) >= 5 else str(tgt_raw[2] if len(tgt_raw) >= 3 else "")
            tgt_bld = str(tgt_raw[4]) if len(tgt_raw) >= 5 else str(tgt_raw[3] if len(tgt_raw) >= 4 else "")
            if not tgt_ver:
                raise PermissionError("Observe the target device installation before exploratory execution.")
            cfg["exploratory_target_installation"] = {
                "serial": str(tgt_dev.get("serial") or ""),
                "version": tgt_ver,
                "build": tgt_bld,
            }
        elif len(tgt_raw) >= 4 and tgt_raw[0]:
            serial, _, version, build = tgt_raw[:4]
            if serial:
                if not version:
                    raise PermissionError("Observe the target device installation before exploratory execution.")
                cfg["exploratory_target_installation"] = {"serial": serial, "version": version, "build": build}


def create_version_exception(
    raw_scn: dict,
    *,
    node_ids: list[str] | None = None,
    device_id: str = "",
    app_id: str = "",
    action_ids: list[str] | None = None,
    ttl_days: int = 30,
    direct_local_run: bool = False,
) -> dict:
    """Persist device-scoped remembered version exceptions when strictly eligible."""
    if wb.PREVIEW_ONLY:
        raise PermissionError("Remembered version exceptions are not available in Demo mode.")
    if _is_strict_bench_active():
        raise PermissionError("Strict bench profiles do not allow remembered version exceptions.")
    if isinstance(ttl_days, bool) or not isinstance(ttl_days, int) or not 1 <= ttl_days <= 365:
        raise ValueError("ttl_days must be an integer between 1 and 365.")
    scn = normalize_scenario(raw_scn)
    val = validate_scenario(scn, require_live_devices=True)
    decisions = list(val.get("version_decisions") or [])
    nid_filter = {str(x).strip() for x in (node_ids or ()) if str(x).strip()}
    act_filter = {str(x).strip() for x in (action_ids or ()) if str(x).strip()}
    did_filter = str(device_id or "").strip()
    aid_filter = str(app_id or "").strip()

    matched = [
        d for d in decisions
        if (not nid_filter or str(d.get("node_id") or "") in nid_filter)
        and (not did_filter or str(d.get("device_id") or "") == did_filter)
        and (not aid_filter or str(d.get("app_id") or "") == aid_filter)
        and (not act_filter or str(d.get("action_id") or "") in act_filter)
    ]
    if not matched:
        raise ValueError("No matching scenario actions found for the requested version exception scope.")
    grouped = version_policy.group_version_decisions(matched)
    for grp in grouped:
        if grp.get("status") != version_policy.STATUS_KNOWN_MISMATCH:
            raise PermissionError(
                f"Cannot remember version exception for status '{grp.get('status')}' on {grp.get('app_name') or grp.get('app_id')}."
            )
        if not grp.get("remember_eligible"):
            raise PermissionError(
                str(grp.get("remember_ineligible_reason") or "Version mismatch is not eligible to be remembered.")
            )
    created: list[dict] = []
    profile_scope = str(wb.DATA)
    with wb.transaction() as db:
        for grp in grouped:
            grp_actions = list(grp.get("action_ids") or ())
            if act_filter:
                grp_actions = sorted(set(grp_actions) & act_filter)
            exc = version_policy.create_local_version_exception(
                db,
                grp,
                profile_scope=profile_scope,
                action_ids=grp_actions,
                ttl_days=ttl_days,
            )
            created.append(exc)
    return {
        "ok": True,
        "exception": created[0],
        "exceptions": created,
        "direct_local_run": bool(direct_local_run),
    }


def list_version_exceptions(*, include_inactive: bool = False) -> list[dict]:
    """Return local remembered version exceptions without raw device serials."""
    with wb.transaction() as db:
        return version_policy.list_local_version_exceptions(
            db,
            profile_scope=str(wb.DATA),
            include_inactive=bool(include_inactive),
        )


def forget_version_exception(exception_id: str, *, reason: str = "operator_forgot") -> dict:
    """Revoke a local remembered version exception immediately."""
    eid = str(exception_id or "").strip()
    if not eid:
        raise ValueError("exception_id is required.")
    with wb.transaction() as db:
        revoked = version_policy.forget_local_version_exception(db, eid, reason=reason)
    return {"ok": True, "id": eid, "revoked": bool(revoked)}


def prepare_mismatch_recovery(*, scenario_run_id: str = "", journal_entry_id: str = "") -> dict:
    """Read-only recovery plan for a mismatch-halted run without modifying historical rows."""
    srun_id = str(scenario_run_id or "").strip()
    je_id = str(journal_entry_id or "").strip()
    if not srun_id and not je_id:
        raise ValueError("Provide scenario_run_id or journal_entry_id.")
    with wb.transaction() as db:
        if not srun_id and je_id:
            jrow = db.execute(
                "SELECT scenario_run_id FROM journal_entries WHERE id = ?",
                (je_id,),
            ).fetchone()
            if not jrow or not str(jrow["scenario_run_id"] or "").strip():
                raise LookupError(f"Journal entry '{je_id}' has no associated scenario run.")
            srun_id = str(jrow["scenario_run_id"]).strip()
        run_row = db.execute(
            """SELECT id, scenario_id, scenario_revision, state, fitness_json, validation_json
               FROM scenario_runs WHERE id = ?""",
            (srun_id,),
        ).fetchone()
        if not run_row:
            raise LookupError(f"Scenario run '{srun_id}' not found.")
        scenario_id = str(run_row["scenario_id"] or "")
        scenario_revision = int(run_row["scenario_revision"] or 0)
        rev_row = db.execute(
            "SELECT body FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
            (scenario_id, scenario_revision),
        ).fetchone()
        if rev_row and rev_row["body"]:
            saved_scn = normalize_scenario(json.loads(rev_row["body"]))
        else:
            scn_row = db.execute("SELECT body FROM scenarios WHERE id = ?", (scenario_id,)).fetchone()
            if not scn_row or not scn_row["body"]:
                raise LookupError(f"Saved scenario '{scenario_id}' revision {scenario_revision} was not found.")
            saved_scn = normalize_scenario(json.loads(scn_row["body"]))
        node_rows = [
            dict(r)
            for r in db.execute(
                "SELECT node_id, device_id, attempt, state, outcome, error, run_id FROM scenario_node_runs WHERE scenario_run_id = ?",
                (srun_id,),
            ).fetchall()
        ]
    fit = json.loads(run_row["fitness_json"] or "{}") if run_row["fitness_json"] else {}
    if not isinstance(fit, dict):
        fit = {}
    expanded = expand_scenario_blueprints(saved_scn)
    waves, _ = _topological_waves(expanded["nodes"], expanded["edges"])
    action_ids_set = {n["id"] for n in expanded["nodes"] if n.get("kind") == "action"}
    ordered_nodes = [nid for wave in waves for nid in wave if nid in action_ids_set]
    for nid in action_ids_set:
        if nid not in ordered_nodes:
            ordered_nodes.append(nid)

    node_row_map = {str(r["node_id"]): r for r in node_rows}
    attempt_by_node: dict[str, list[dict]] = defaultdict(list)
    for att in (fit.get("attempt_history") or ()):
        if isinstance(att, dict) and att.get("node_id"):
            attempt_by_node[str(att["node_id"])].append(att)
    rep_by_node = fit.get("node_repetition_outcomes") if isinstance(fit.get("node_repetition_outcomes"), dict) else {}
    diag_by_node = fit.get("node_diagnostics") if isinstance(fit.get("node_diagnostics"), dict) else {}

    _safe_pre_activity = {"pre_activity_not_started", "approval_version_changed"}
    _uncertain_statuses = {"uncertain_outcome", "partial_completion", "transport_unavailable"}

    completed_node_ids: list[str] = []
    failed_node_ids: list[str] = []
    uncertain_node_ids: list[str] = []
    skipped_node_ids: list[str] = []
    safe_recommended_node_ids: list[str] = []
    has_partial_repeats = False

    for nid in ordered_nodes:
        nrow = node_row_map.get(nid) or {}
        st = str(nrow.get("state") or "").strip().lower()
        atts = attempt_by_node.get(nid) or []
        reps = rep_by_node.get(nid) if isinstance(rep_by_node.get(nid), list) else []
        diag = diag_by_node.get(nid) if isinstance(diag_by_node.get(nid), dict) else {}
        diag_out_st = str(diag.get("outcome_status") or "").strip().lower()
        att_statuses = {str(a.get("outcome_status") or "").strip().lower() for a in atts if isinstance(a, dict)}
        rep_passed = any(isinstance(r, dict) and str(r.get("state") or "").lower() == "passed" for r in reps)
        att_passed = any(isinstance(a, dict) and str(a.get("state") or "").lower() == "passed" for a in atts)
        is_uncertain = (
            st == "inconclusive"
            or diag_out_st in _uncertain_statuses
            or bool(att_statuses & _uncertain_statuses)
        )
        if is_uncertain:
            uncertain_node_ids.append(nid)
            continue
        if st == "passed":
            completed_node_ids.append(nid)
            continue
        if st == "failed":
            failed_node_ids.append(nid)
            if rep_passed or att_passed:
                has_partial_repeats = True
                continue
            # Only recommend re-running a failed node when every recorded attempt stopped before activity.
            if atts:
                all_pre_activity = all(
                    str(a.get("outcome_status") or "").strip().lower() in _safe_pre_activity
                    for a in atts
                    if isinstance(a, dict)
                )
            elif diag_out_st:
                all_pre_activity = diag_out_st in _safe_pre_activity
            else:
                all_pre_activity = False
            if all_pre_activity:
                safe_recommended_node_ids.append(nid)
            else:
                uncertain_node_ids.append(nid)
                failed_node_ids.remove(nid)
            continue
        if st in {"skipped", "cancelled", "pending", ""}:
            if rep_passed or att_passed:
                has_partial_repeats = True
                completed_node_ids.append(nid)
            else:
                skipped_node_ids.append(nid)
                safe_recommended_node_ids.append(nid)

    val = validate_scenario(saved_scn, require_live_devices=True)
    fresh_decisions = list(val.get("version_decisions") or [])
    grouped = version_policy.group_version_decisions(fresh_decisions)
    readiness = val.get("normal_run_readiness") or {}
    drift_summary = readiness.get("version_drift_summary") or {
        "status": "none",
        "has_drift": False,
        "has_unapproved_drift": False,
        "has_unknown_or_conflicting": False,
        "has_stale": False,
        "decisions": fresh_decisions,
        "grouped_items": grouped,
        "exception_eligible": False,
        "remember_eligible": False,
        "remember_ineligible_reason": "",
        "active_remembered_exceptions": [],
        "blocking_other_reasons": [],
    }
    has_uncertain = bool(uncertain_node_ids)
    can_resume_safely = bool(safe_recommended_node_ids and not has_uncertain and not has_partial_repeats)
    if has_uncertain:
        message = (
            "One or more steps have an uncertain or already-attempted outcome. "
            "Review device evidence before starting any new run; automatic replay is disabled."
        )
    elif has_partial_repeats:
        message = (
            "Earlier iterations of a repeated step already completed. "
            "Review completed iterations before choosing what to run next."
        )
    elif completed_node_ids and safe_recommended_node_ids:
        message = (
            f"{len(completed_node_ids)} completed step(s) will not be replayed. "
            f"Recommended unstarted subset: {', '.join(safe_recommended_node_ids)}."
        )
    elif safe_recommended_node_ids:
        message = f"No activity started on: {', '.join(safe_recommended_node_ids)}. Review version drift before starting a new linked run."
    else:
        message = "No unstarted steps remain for linked recovery."
    node_meta_by_id = {
        str(n.get("id") or ""): n
        for n in (saved_scn.get("nodes") or [])
        if isinstance(n, dict) and n.get("id")
    }

    def _step_summary_rows(ids: list[str], fallback_status: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for sid in ids:
            meta = node_meta_by_id.get(sid) or {}
            nrow = node_row_map.get(sid) or {}
            rows.append({
                "node_id": sid,
                "label": str(meta.get("label") or meta.get("action_id") or sid),
                "app_id": str(meta.get("app_id") or ""),
                "action_id": str(meta.get("action_id") or ""),
                "status": str(nrow.get("state") or fallback_status),
                "outcome": str(nrow.get("outcome") or ""),
                "error": str(nrow.get("error") or ""),
            })
        return rows

    completed_steps = _step_summary_rows(completed_node_ids, "passed")
    failed_steps = _step_summary_rows(failed_node_ids, "failed")
    uncertain_steps = _step_summary_rows(uncertain_node_ids, "inconclusive")
    skipped_steps = _step_summary_rows(skipped_node_ids, "skipped")
    blocking_other = list(drift_summary.get("blocking_other_reasons") or [])

    return {
        "ok": True,
        "scenario_run_id": srun_id,
        "parent_scenario_run_id": srun_id,
        "scenario_id": scenario_id,
        "scenario_revision": scenario_revision,
        "completed_node_ids": completed_node_ids,
        "failed_node_ids": failed_node_ids,
        "uncertain_node_ids": uncertain_node_ids,
        "skipped_node_ids": skipped_node_ids,
        "safe_recommended_node_ids": safe_recommended_node_ids,
        "completed_steps": completed_steps,
        "failed_steps": failed_steps,
        "uncertain_steps": uncertain_steps,
        "skipped_steps": skipped_steps,
        "safe_node_ids": list(safe_recommended_node_ids),
        "counts": {
            "completed": len(completed_steps),
            "failed": len(failed_steps),
            "uncertain": len(uncertain_steps),
            "skipped": len(skipped_steps),
        },
        "has_uncertain": has_uncertain,
        "has_partial_repeats": has_partial_repeats,
        "can_resume_safely": can_resume_safely,
        "version_decisions": fresh_decisions,
        "grouped_version_drift": grouped,
        "grouped_items": grouped,
        "blocking_other_reasons": blocking_other,
        "version_drift_summary": drift_summary,
        "fingerprint": str(val.get("fingerprint") or ""),
        "message": message,
    }


def _catalogue_admission(fn):
    @wraps(fn)
    def protected(*args, **kwargs):
        from integration_hub import integration_catalogue_lock
        with integration_catalogue_lock():
            return fn(*args, **kwargs)
    return protected


def _scenario_body_matches_existing(cand: dict, stored_body: str, raw_cand: dict | None = None) -> bool:
    try:
        stored_raw = json.loads(stored_body)
        stored = normalize_scenario(stored_raw)
    except (ValueError, TypeError):
        return False
    keys = (
        "name", "seed", "device_id", "defaults", "defaults_overrides", "params",
        "nodes", "edges", "groups", "metadata", "synthetic_provenance",
        "phone_roles", "track_controls",
    )
    if not all(cand.get(k) == stored.get(k) for k in keys):
        return False
    for k in ("halt_all_phones", "negative_controls", "allow_disposable_emulator"):
        cand_val = raw_cand.get(k) if isinstance(raw_cand, dict) and k in raw_cand else cand.get(k)
        stored_val = stored_raw.get(k) if isinstance(stored_raw, dict) and k in stored_raw else stored.get(k)
        if cand_val != stored_val:
            return False
    return True


def _ensure_scenario_saved_for_execution(raw_or_id: dict | str) -> dict:
    if isinstance(raw_or_id, str):
        return get_scenario(raw_or_id)
    cand = normalize_scenario(raw_or_id)
    if cand.get("id"):
        with wb.transaction() as db:
            row = db.execute("SELECT revision, body FROM scenarios WHERE id = ?", (cand["id"],)).fetchone()
        if row:
            revision = raw_or_id.get("expected_revision", raw_or_id.get("revision"))
            if type(revision) is not int or revision != row["revision"]:
                raise wb.ConflictError("Another tab changed this plan. Reload the current revision or save a copy.")
            if _scenario_body_matches_existing(cand, row["body"], raw_cand=raw_or_id):
                # The checked snapshot is authoritative. A second read by ID might
                # return another tab's new revision after the comparison.
                return normalize_scenario(json.loads(row["body"]))
            return save_scenario(raw_or_id | {"expected_revision": revision})
        if raw_or_id.get("id") and raw_or_id.get("revision"):
            with wb.transaction() as db:
                if db.execute("SELECT 1 FROM scenario_revisions WHERE scenario_id = ?", (cand["id"],)).fetchone():
                    raise wb.ConflictError("This plan was deleted. Save a new copy before continuing.")
    return save_scenario(raw_or_id)


def rehearse_saved_plan(payload: dict, *, synchronous: bool = False) -> dict:
    """Admit only an exact, inspected revision, never a supplied graph or callback."""
    if not wb.PREVIEW_ONLY or not action_catalog.native_distribution(wb.RESEARCH):
        raise PermissionError("Rehearsal requires a separate Native demonstration profile.")
    if (set(payload) != {"scenario_id", "revision", "fingerprint"}
            or type(payload["revision"]) is not int or not isinstance(payload["scenario_id"], str)
            or not isinstance(payload["fingerprint"], str) or not payload["fingerprint"]):
        raise ValueError("Check a saved plan before rehearsing it.")
    scn = get_scenario(payload["scenario_id"])
    if scn.get("revision") != payload["revision"] or scn.get("fingerprint") != payload["fingerprint"]:
        raise wb.ConflictError("The checked plan has changed. Reload and check it again.")
    if any((n.get("advanced") or {}).get("thread_review_only") for n in scn["nodes"]):
        raise ValueError("This thread is a draft. Rehearsal cannot verify the receiving phone.")
    return start_scenario_execution(
        scn, rehearsal_fingerprint=payload["fingerprint"],
        confirmed_physical_artifacts=False, synchronous=synchronous,
        execution_policy="strict",
    )


@_catalogue_admission
def start_scenario_execution(raw_or_id: dict | str, *, mode: str = "complete", iterations: int = 1,
                             selected_node_ids: list[str] | None = None,
                             confirmed_physical_artifacts: bool = True,
                             synchronous: bool = False, node_executor=None,
                             skip_live_check: bool = False,
                             recording_session_id: str = "", exploratory_grant: str = "",
                             rehearsal_fingerprint: str = "", checked_fingerprint: str = "", normal_bench_sha256: str = "",
                             normal_plan_digest: str = "", normal_device_permissions=None,
                             direct_local_run: bool = False, marker_replay=None,
                             allow_disposable_emulator: bool = False,
                             disposable_emulator_authorised: bool = False,
                             avd_name: str = "",
                             disposable_avd_name: str = "",
                             persistent_appium_session: Any = None,
                             environment_transition: Any = None,
                             provisioning_manifest: dict | None = None,
                             parent_scenario_run_id: str = "",
                             remembered_exception_ids: list[str] | None = None,
                             interactive_recovery: bool | None = None,
                             execution_policy: str | None = None) -> dict:
    """Native physical execution and bounded, opt-in demonstration rehearsal."""
    from puma_canvas.engine import intervention as _int_mod
    if execution_policy is not None and str(execution_policy).strip():
        _int_mod.resolve_execution_policy(execution_policy=execution_policy)
    if normal_bench_sha256 and direct_local_run:
        raise PermissionError("Direct local run cannot be combined with a supervised bench profile.")
    if direct_local_run and rehearsal_fingerprint:
        raise PermissionError("Direct local run cannot be combined with rehearsal.")
    if direct_local_run and (wb.PREVIEW_ONLY or not confirmed_physical_artifacts):
        raise PermissionError("Direct local run requires Normal mode and physical artifact confirmation.")
    if direct_local_run and (
            os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256")
            or os.environ.get("PUMA_NORMAL_PROBE_USB")
            or os.environ.get("PUMA_NORMAL_PROBE_WIFI")):
        raise PermissionError("Direct local run is unavailable under a discovery-only or bench-pinned launch.")
    if (normal_bench_sha256 or direct_local_run) and not normal_plan_digest:
        raise PermissionError("Review the exact saved plan and its assigned phones before confirming this run.")
    if normal_plan_digest and not normal_bench_sha256 and not direct_local_run:
        raise PermissionError("A saved-plan seal is not physical execution authority.")
    if normal_bench_sha256:
        from puma_canvas.normal_bench import is_v2_profile, load_profile as _load_bench
        _loaded_bench = _load_bench(wb.DATA, project=wb.PROJECT)
        _allow_v2_modes = is_v2_profile(_loaded_bench)
        if (rehearsal_fingerprint
                or (not _allow_v2_modes and (mode != "complete" or iterations != 1 or selected_node_ids))
                or (_allow_v2_modes and (mode not in {"complete", "selected"} or iterations != 1))):
            raise PermissionError("The supervised Normal bench is only for one complete approved action.")
    if rehearsal_fingerprint:
        import rehearsal
        import session_recorder
        if (not wb.PREVIEW_ONLY or confirmed_physical_artifacts or node_executor is not None
                or mode != "complete" or selected_node_ids or iterations != 1
                or recording_session_id or exploratory_grant or session_recorder.active_session_id()):
            raise PermissionError("Use a separate demonstration profile with no recording in progress.")
        node_executor, skip_live_check = rehearsal.execute, True
    elif not confirmed_physical_artifacts or wb.PREVIEW_ONLY:
        raise PermissionError("Confirm that scenario execution may create real artefacts before starting.")
    exec_mode = mode if mode in {"complete", "step", "repeat", "selected"} else "complete"
    if exec_mode == "step":
        if direct_local_run:
            raise PermissionError("Direct local Quick Run supports complete, selected, and repeat modes.")
        return _start_scenario_test_with_lineage(
            raw_or_id,
            confirmed_physical_artifacts=confirmed_physical_artifacts,
            node_executor=node_executor,
            skip_live_check=skip_live_check,
            recording_session_id=recording_session_id,
            exploratory_grant=exploratory_grant,
            checked_fingerprint=checked_fingerprint, marker_replay=marker_replay,
            parent_scenario_run_id=parent_scenario_run_id,
            remembered_exception_ids=remembered_exception_ids,
            interactive_recovery=interactive_recovery,
            execution_policy=execution_policy,
        )

    scn = _ensure_scenario_saved_for_execution(raw_or_id)
    effective_policy = _int_mod.resolve_execution_policy(
        execution_policy=execution_policy,
        interactive_recovery=interactive_recovery,
        scenario_defaults=scn.get("defaults") if isinstance(scn.get("defaults"), dict) else None,
    )
    effective_interactive = effective_policy == "assisted"
    exec_scn_pre = expand_scenario_blueprints(scn)
    from puma_canvas.engine.manual_checkpoint import refuse_automatic
    refuse_automatic(exec_scn_pre["nodes"])
    if exec_mode == "selected":
        sub = validate_selected_subset(scn, list(selected_node_ids or []))
        if not sub["valid"]:
            raise ValueError(sub["message"])

    expanded_sel = _expand_selected_node_ids(exec_scn_pre, selected_node_ids)
    active_nodes_pre = [n for n in exec_scn_pre["nodes"] if (exec_mode != "selected" or n["id"] in set(expanded_sel))]
    devs_now = {d["id"]: d for d in wb.devices()}
    exec_cls, _ = _resolve_execution_channel_and_executor(
        active_nodes_pre, devs_now, node_executor=node_executor, skip_live_check=skip_live_check,
        normal_bench_sha256=normal_bench_sha256, plan_edges=exec_scn_pre["edges"],
        normal_plan_digest=normal_plan_digest, direct_local_run=direct_local_run,
    )

    val, binding, bindings = _validation_for_execution(
        scn, exploratory_grant, skip_live_check, mode=exec_mode, iterations=iterations,
        selected_node_ids=selected_node_ids, direct_local_run=direct_local_run,
        remembered_exception_ids=remembered_exception_ids,
        parent_scenario_run_id=parent_scenario_run_id,
    )
    if direct_local_run:
        from puma_canvas.normal_readiness import QUALIFICATION_PLACEHOLDER_ERROR
        blocking = [e for e in val["errors"] if e.get("message") != QUALIFICATION_PLACEHOLDER_ERROR]
        if blocking:
            raise ValueError("; ".join(e["message"] for e in blocking))
        readiness = val.get("normal_run_readiness") or {}
        if not readiness.get("quick_run_eligible"):
            reasons = list(readiness.get("quick_run_blockers") or [])
            if readiness.get("quick_run_missing_pledges"):
                reasons.append("Confirm the dedicated test phone pledge in Phones before running.")
            raise PermissionError("; ".join(reasons) or "This saved plan is not eligible for Quick Run.")
    elif not val["valid"]:
        raise ValueError("; ".join(e["message"] for e in val["errors"]))
    if normal_bench_sha256 or direct_local_run:
        from puma_canvas.normal_owned_dispatch import reviewed_run_evidence
        _bprof = None
        if normal_bench_sha256:
            from puma_canvas.normal_bench import load_profile as _load_bench
            _bprof = _load_bench(wb.DATA, project=wb.PROJECT)
        val.update(reviewed_run_evidence(
            scn, exec_scn_pre, devs_now, val["fingerprint"],
            normal_plan_digest, normal_device_permissions,
            bench_profile=_bprof, direct_local_run=direct_local_run,
            selected_node_ids=(selected_node_ids if exec_mode == "selected" else None),
        ))
        if direct_local_run:
            val["direct_local_run"] = True

    if checked_fingerprint and checked_fingerprint != val["fingerprint"]:
        raise wb.ConflictError("The plan, device or app changed after confirmation. Check the plan again.")
    if rehearsal_fingerprint and (val["fingerprint"] != rehearsal_fingerprint
                                  or exec_cls["execution_channel"] != "synthetic"):
        raise wb.ConflictError("The rehearsal target changed. Reload and check the plan again.")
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
    syn_prov = (
        copy.deepcopy(scn["synthetic_provenance"])
        if isinstance(scn.get("synthetic_provenance"), dict) and scn["synthetic_provenance"].get("is_synthetic") is True
        else None
    )
    init_fit = {
        "execution_mode": exec_mode,
        "canvas_build": wb.CANVAS_BUILD,
        "canvas_source_commit": wb.CANVAS_SOURCE_COMMIT,
        "rehearsal_fixture": rehearsal.FIXTURE if rehearsal_fingerprint else "",
        "execution_channel": exec_cls["execution_channel"],
        "is_synthetic_simulation": exec_cls["is_synthetic_simulation"],
        **({"synthetic_provenance": syn_prov} if syn_prov is not None else {}),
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
        **({"parent_scenario_run_id": str(parent_scenario_run_id)} if parent_scenario_run_id else {}),
        **({
            "remembered_exception_ids": sorted({
                str(b.get("remembered_exception_id") or "")
                for b in bindings.values()
                if b.get("remembered_exception_id")
            })
        } if any(b.get("remembered_exception_id") for b in bindings.values()) else {}),
        **({"direct_local_run": True} if direct_local_run else {}),
        "execution_policy": effective_policy,
        "interactive_recovery": effective_interactive,
    }
    with ExitStack() as owner:
        owner.enter_context(claim_scenario_owner(wb.DATA, srun_id))
        try:
            import session_recorder
            bound_recording = "" if rehearsal_fingerprint else session_recorder.attach_execution(
                "scenario_run", srun_id, recording_session_id,
            )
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
            from puma_canvas.engine.continuation import enroll
            owns_worker_tickets = enroll(db, srun_id, scn, init_fit, active_nodes)
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, ?, 'running', ?, 'Executing scenario...', ?, ?)""",
                (srun_id, scn["id"], scn.get("revision", 1), ts, json.dumps(val), json.dumps(init_fit)),
            )
            reserved_markers = test_markers.reserve(
                db, srun_id, val["fingerprint"],
                test_markers.plan(active_nodes, init_fit["iterations_requested"]),
                replay=marker_replay,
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
            "owns_worker_tickets": owns_worker_tickets,
            "synthetic_profile": wb.DATA if exec_cls["execution_channel"] == "synthetic" else None,
            "planned_markers": test_markers.lookup(reserved_markers),
            "mode": exec_mode,
            "iterations": iterations,
            "selected_node_ids": selected_node_ids,
            "fingerprint": val["fingerprint"],
            "exploratory_scope": binding,
            "exploratory_bindings": bindings,
            "skip_live_check": skip_live_check,
            "confirmed_recipient_scopes": val.get("confirmed_recipient_scopes", {}),
            "normal_bench_sha256": normal_bench_sha256,
            "normal_plan_digest": normal_plan_digest,
            "direct_local_run": direct_local_run,
            "synthetic_provenance": syn_prov,
            "allow_disposable_emulator": allow_disposable_emulator,
            "disposable_emulator_authorised": disposable_emulator_authorised,
            "avd_name": avd_name,
            "disposable_avd_name": disposable_avd_name,
            "persistent_appium_session": persistent_appium_session,
            "environment_transition": environment_transition,
            "provisioning_manifest": provisioning_manifest,
            "parent_scenario_run_id": str(parent_scenario_run_id or ""),
            "interactive_recovery": effective_interactive,
            "execution_policy": effective_policy,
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
                       node_executor=None, skip_live_check: bool = False,
                       execution_policy: str | None = None,
                       interactive_recovery: bool | None = None) -> dict:
    """Validate, persist, and execute a scenario across its assigned devices."""
    return start_scenario_execution(
        raw_or_id,
        mode="complete",
        synchronous=synchronous,
        node_executor=node_executor,
        skip_live_check=skip_live_check,
        execution_policy=execution_policy,
        interactive_recovery=interactive_recovery,
    )


def resume_mixed_plan(
    srun_id: str,
    node_id: str,
    resume_token: str,
    *,
    entered_or_completed_node_ids: list[str] | None = None,
    fresh_state_sha256: str | None = None,
    device_epoch_id: str | None = None,
    node_executor=None,
    skip_live_check: bool = False,
    synchronous: bool = False,
) -> dict:
    """Resume only unentered downstream steps of a paused mixed plan after human boundary verification.

    Strictly consumes a single-use resume authorization bound to unentered canvas_recovery_tickets.
    Already-entered or executed upstream nodes cannot replay.
    """
    from puma_canvas.engine.manual_checkpoint import consume_resume_authorization

    with ExitStack() as owner:
        owner.enter_context(claim_scenario_owner(wb.DATA, srun_id))
        with wb.transaction() as db:
            run_row = db.execute(
                "SELECT id, scenario_id, scenario_revision, state, validation_json, fitness_json FROM scenario_runs WHERE id = ?",
                (srun_id,),
            ).fetchone()
            if not run_row:
                raise LookupError(f"Scenario run '{srun_id}' not found.")
            rev_row = db.execute(
                "SELECT body FROM scenario_revisions WHERE scenario_id = ? AND revision = ?",
                (run_row["scenario_id"], run_row["scenario_revision"]),
            ).fetchone()
            if not rev_row:
                raise LookupError("Frozen scenario revision for this run is missing.")
            saved_scn = json.loads(rev_row["body"])
            val = json.loads(run_row["validation_json"] or "{}")
            fit = json.loads(run_row["fitness_json"] or "{}")
            exec_scn = expand_scenario_blueprints(saved_scn)
            allowed_remaining = consume_resume_authorization(
                db,
                scenario_run_id=srun_id,
                node_id=node_id,
                resume_token=resume_token,
                entered_or_completed_node_ids=list(entered_or_completed_node_ids or []),
                fresh_state_sha256=fresh_state_sha256,
                device_epoch_id=device_epoch_id,
            )
            retained_markers = test_markers.retained(db, srun_id)
            if not allowed_remaining:
                db.execute(
                    "UPDATE scenario_runs SET state = 'completed', ended_at = ?, summary = 'Completed at verified manual boundary (no remaining steps).' WHERE id = ?",
                    (wb.now(), srun_id),
                )
            else:
                db.execute(
                    "UPDATE scenario_runs SET state = 'running', summary = 'Resuming remaining steps after verified manual boundary...' WHERE id = ?",
                    (srun_id,),
                )
        if not allowed_remaining:
            return get_scenario_run(srun_id)
        remaining_set = set(allowed_remaining)
        active_nodes = [n for n in exec_scn["nodes"] if n["id"] in remaining_set]
        devs_now = {d["id"]: d for d in wb.devices()}
        assigned = {n.get(f) for n in active_nodes for f in ("device_id", "target_device_id")} - {"", None}
        device_serials = {d["id"]: d.get("serial", "") for d in devs_now.values() if d["id"] in assigned}
        cancel_ev = ExecutionStop()
        with _SCENARIO_LOCK:
            _ACTIVE_SCENARIO_RUNS[srun_id] = {"cancel": cancel_ev}
        from puma_canvas.engine import intervention as _int_mod
        resumed_policy = _int_mod._policy_from_fitness(fit)
        normal_bench_sha256 = str(val.get("normal_bench_sha256") or fit.get("normal_bench_sha256") or "")
        normal_plan_digest = str((val.get("owned_plan") or {}).get("digest") or "")
        direct_local_run = bool(val.get("direct_local_run") or fit.get("direct_local_run"))
        kwargs = {
            "node_executor": node_executor,
            "owns_worker_tickets": bool(fit.get("continuation_protocol")),
            "synthetic_profile": wb.DATA if fit.get("execution_channel") == "synthetic" else None,
            "planned_markers": test_markers.lookup(retained_markers) if retained_markers else None,
            "mode": "selected",
            "selected_node_ids": list(allowed_remaining),
            "fingerprint": str(val.get("fingerprint") or fit.get("fingerprint") or ""),
            "skip_live_check": skip_live_check,
            "confirmed_recipient_scopes": val.get("confirmed_recipient_scopes", {}),
            "normal_bench_sha256": normal_bench_sha256,
            "normal_plan_digest": normal_plan_digest,
            "direct_local_run": direct_local_run,
            "execution_policy": resumed_policy,
            "interactive_recovery": (resumed_policy == "assisted"),
            "synthetic_provenance": (
                copy.deepcopy(fit["synthetic_provenance"])
                if isinstance(fit.get("synthetic_provenance"), dict) and fit["synthetic_provenance"].get("is_synthetic") is True
                else (
                    copy.deepcopy(saved_scn["synthetic_provenance"])
                    if isinstance(saved_scn.get("synthetic_provenance"), dict) and saved_scn["synthetic_provenance"].get("is_synthetic") is True
                    else None
                )
            ),
        }
        args = (srun_id, exec_scn, cancel_ev, device_serials)
        worker_owner = owner.pop_all()
        if synchronous:
            _run_with_device_ownership(*args, owner=worker_owner, **kwargs)
        else:
            try:
                threading.Thread(
                    target=_run_with_device_ownership,
                    args=args,
                    kwargs=kwargs | {"owner": worker_owner},
                    daemon=True,
                ).start()
            except Exception:
                worker_owner.close()
                with _SCENARIO_LOCK:
                    _ACTIVE_SCENARIO_RUNS.pop(srun_id, None)
                wb.recover_scenario_owners()
                raise
    return get_scenario_run(srun_id)


def import_synthetic_bundle(payload: dict) -> dict:
    """Validate explicit synthetic attribution from a generated bundle and save an editable scenario."""
    import hmac

    if not isinstance(payload, dict):
        raise ValueError("Synthetic bundle payload must be a JSON object.")
    farm_domain.reject_secrets(payload)
    manifest = payload.get("manifest")
    if not isinstance(manifest, dict):
        raise ValueError("Synthetic bundle must include a 'manifest' JSON object.")

    nested_sp = manifest.get("synthetic_provenance") if isinstance(manifest.get("synthetic_provenance"), dict) else {}
    has_explicit_flag = manifest.get("is_synthetic") is True or nested_sp.get("is_synthetic") is True
    if manifest.get("is_synthetic") is False or nested_sp.get("is_synthetic") is False or not has_explicit_flag:
        raise ValueError(
            "Synthetic bundle manifest must explicitly declare is_synthetic: true. "
            "Bundles without explicit synthetic attribution are rejected."
        )

    computed_sha = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    supplied_sha = str(payload.get("manifest_sha256") or "").strip().lower()
    if supplied_sha:
        if not re.fullmatch(r"[0-9a-f]{64}", supplied_sha):
            raise ValueError("manifest_sha256 must be a 64-character lowercase hex SHA-256 digest.")
        if not hmac.compare_digest(supplied_sha, computed_sha):
            raise ValueError("manifest_sha256 mismatch: synthetic bundle manifest digest does not match.")

    merged_sp = {
        "is_synthetic": True,
        "generator": nested_sp.get("generator") or manifest.get("generator") or "puma-synthetic-090",
        "version": nested_sp.get("version") or manifest.get("version") or manifest.get("generator_version") or "",
        "seed": nested_sp.get("seed") if "seed" in nested_sp else manifest.get("seed"),
        "manifest_sha256": computed_sha,
        "provenance_stage": nested_sp.get("provenance_stage") or manifest.get("provenance_stage") or "generated",
        "device_claims": nested_sp.get("device_claims") or manifest.get("device_claims") or {},
        "bundle_name": manifest.get("bundle_name") or manifest.get("name") or "",
        "bundle_id": manifest.get("bundle_id") or manifest.get("id") or "",
        "created_at": manifest.get("created_at") or manifest.get("generated_at") or "",
        "blueprint_id": manifest.get("blueprint_id") or payload.get("blueprint_id") or "",
    }
    syn_prov = normalize_synthetic_provenance(merged_sp, require_explicit=True)

    raw_scn = payload.get("scenario")
    overrides = payload.get("blueprint_parameter_overrides") if isinstance(payload.get("blueprint_parameter_overrides"), dict) else {}
    if isinstance(raw_scn, dict):
        scn_input = copy.deepcopy(raw_scn)
        # Always force a fresh editable scenario ID when importing unless explicitly supplied with revision=1?
        # Keep ID unset so importing never silently overwrites an existing non-synthetic scenario.
        scn_input.pop("id", None)
        scn_input.pop("revision", None)
        scn_input.pop("expected_revision", None)
        if overrides:
            for node in scn_input.get("nodes") or []:
                if isinstance(node, dict) and node.get("kind") == "blueprint":
                    bp = node.setdefault("blueprint", {})
                    if isinstance(bp, dict):
                        pv = dict(bp.get("param_values") or {})
                        pv.update(copy.deepcopy(overrides))
                        bp["param_values"] = pv
    elif str(manifest.get("blueprint_id") or payload.get("blueprint_id") or "").strip():
        import blueprints
        bp_id = str(manifest.get("blueprint_id") or payload.get("blueprint_id")).strip()
        bp_obj = blueprints.get_blueprint(bp_id, revision=int(manifest.get("blueprint_revision") or 0))
        param_vals = dict(manifest.get("blueprint_parameters") or {})
        param_vals.update(copy.deepcopy(overrides))
        scn_name = str(manifest.get("name") or manifest.get("bundle_name") or f"Synthetic: {bp_obj.get('name') or bp_id}")
        scn_input = {
            "name": scn_name[:120],
            "seed": int(syn_prov["seed"]) if isinstance(syn_prov["seed"], int) else 1,
            "nodes": [
                {
                    "id": "bp-synthetic-1",
                    "kind": "blueprint",
                    "label": str(bp_obj.get("name") or bp_id)[:90],
                    "x": 160,
                    "y": 160,
                    "blueprint": {
                        "blueprint_id": bp_id,
                        "name": bp_obj.get("name") or bp_id,
                        "version": bp_obj.get("version") or "1.0",
                        "revision": int(bp_obj.get("revision") or 1),
                        "param_values": param_vals,
                        "role_bindings": dict(manifest.get("role_bindings") or {}),
                        "pinned_snapshot": {k: v for k, v in bp_obj.items() if k != "revisions"},
                    },
                }
            ],
            "edges": [],
        }
    else:
        scn_name = str(manifest.get("name") or manifest.get("bundle_name") or "Synthetic Imported Scenario")
        scn_input = {
            "name": scn_name[:120],
            "seed": int(syn_prov["seed"]) if isinstance(syn_prov["seed"], int) else 1,
            "nodes": copy.deepcopy(manifest.get("nodes")) if isinstance(manifest.get("nodes"), list) else [],
            "edges": copy.deepcopy(manifest.get("edges")) if isinstance(manifest.get("edges"), list) else [],
        }

    scn_input["synthetic_provenance"] = copy.deepcopy(syn_prov)
    meta = dict(scn_input.get("metadata") or {})
    meta["synthetic_provenance"] = copy.deepcopy(syn_prov)
    meta["origin"] = "synthetic_bundle_import"
    scn_input["metadata"] = meta
    saved = save_scenario(scn_input)
    return {
        "scenario": saved,
        "synthetic_provenance": saved["synthetic_provenance"],
        "manifest_sha256": computed_sha,
    }


def list_scenario_runs(scenario_id: str) -> list[dict]:
    with wb.transaction() as db:
        rows = db.execute(
            """SELECT id, scenario_revision, state, started_at, ended_at, summary, fitness_json
               FROM scenario_runs WHERE scenario_id = ? ORDER BY started_at DESC, id DESC LIMIT 100""",
            (scenario_id,),
        ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        fit = json.loads(item.pop("fitness_json") or "{}")
        if isinstance(fit, dict) and fit.get("recovery_state") == "interrupted":
            item.update(recovery_state="interrupted", recovery_detected_at=item["ended_at"], ended_at="")
        out.append(item)
    return out


def get_scenario_run(srun_id: str) -> dict:
    """Return persisted scenario run projection enriched with interactive intervention state."""
    res = _base_get_scenario_run(srun_id)
    fit = res.get("fitness") if isinstance(res.get("fitness"), dict) else {}
    int_node_meta = fit.get("intervention_node_meta") if isinstance(fit.get("intervention_node_meta"), dict) else {}
    history: list[dict[str, Any]] = []
    try:
        from puma_canvas.engine import intervention as _int_mod
        with wb.transaction() as db:
            history = _int_mod.list_interventions(db, srun_id, include_live_token=True)
    except Exception:
        history = []

    pending = next((item for item in reversed(history) if item.get("status") == "pending"), None)
    by_node_history: dict[str, list[dict[str, Any]]] = {}
    for item in history:
        nid = str(item.get("node_id") or "")
        if nid:
            by_node_history.setdefault(nid, []).append(item)
        for dep_nid in item.get("dependency_skipped_node_ids") or []:
            dn = str(dep_nid or "")
            if dn:
                by_node_history.setdefault(dn, []).append(item)

    nodes_map = res.get("nodes") if isinstance(res.get("nodes"), dict) else {}
    for nid, node in nodes_map.items():
        if not isinstance(node, dict):
            continue
        meta_m = int_node_meta.get(nid) if isinstance(int_node_meta.get(nid), dict) else {}
        node_ints = by_node_history.get(nid) or []
        latest_int = node_ints[-1] if node_ints else None
        node_state = str(node.get("state") or "")
        if node_state == "passed":
            skip_reason = ""
            skipped_by = ""
        else:
            skip_reason = str(node.get("skip_reason") or meta_m.get("skip_reason") or "")
            skipped_by = str(node.get("skipped_by_node_id") or meta_m.get("skipped_by_node_id") or "")
        int_id = str(node.get("intervention_id") or meta_m.get("intervention_id") or (latest_int.get("intervention_id") if latest_int else "") or "")
        node["skip_reason"] = skip_reason
        node["skipped_by_node_id"] = skipped_by
        node["intervention_id"] = int_id
        if node_ints or meta_m:
            node["intervention_summary"] = {
                "count": len(node_ints),
                "latest_intervention_id": int_id,
                "latest_status": str((latest_int or {}).get("status") or ""),
                "latest_decision": str((latest_int or {}).get("decision") or ""),
                "intervention_kind": str(meta_m.get("intervention_kind") or ""),
                "operator": str(meta_m.get("intervention_operator") or (latest_int or {}).get("operator") or ""),
                "note": str(meta_m.get("intervention_note") or (latest_int or {}).get("note") or ""),
                "skip_reason": skip_reason,
                "skipped_by_node_id": skipped_by,
                "recovery_of_node_id": str(meta_m.get("recovery_of_node_id") or (latest_int or {}).get("node_id") or ""),
                "operator_reported": bool(meta_m.get("operator_reported", True)),
                "independently_verified": bool(meta_m.get("independently_verified", False)),
            }
        else:
            node["intervention_summary"] = None

    res["pending_intervention"] = pending
    res["interventions"] = history
    res["execution_policy"] = str(
        fit.get("execution_policy") or ("assisted" if fit.get("interactive_recovery") else "strict")
    )
    res["interactive_recovery"] = bool(fit.get("interactive_recovery", False))
    res["run_state"] = "awaiting_intervention" if pending is not None else str(res.get("state") or "")
    return res


def get_run_intervention_state(srun_id: str) -> dict:
    """Return current pending intervention and full decision history for a scenario run."""
    from puma_canvas.engine import intervention as _int_mod
    return _int_mod.get_run_intervention_state(srun_id)


def decide_run_intervention(srun_id: str, payload: dict) -> dict:
    """Validate and apply an operator intervention decision for a paused scenario run."""
    from puma_canvas.engine import intervention as _int_mod
    return _int_mod.decide_intervention(srun_id, payload)


def list_active_scenario_runs() -> list[dict]:
    """Return actively running, awaiting_intervention, or cancelling scenario runs tracked in memory."""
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
            if row and row["state"] in {"running", "cancelling", "awaiting_intervention"}:
                out.append(dict(row))
    return out


def cancel_scenario_run(srun_id: str) -> dict:
    with _SCENARIO_LOCK:
        entry = _ACTIVE_SCENARIO_RUNS.get(srun_id)
    if entry:
        entry["cancel"].set()
        try:
            from puma_canvas.engine import intervention as _int_mod
            _int_mod.wake_run_waiters(srun_id, reason="cancelled")
        except Exception:
            pass
        with wb.transaction() as db:
            db.execute(
                "UPDATE scenario_runs SET state = 'cancelling' WHERE id = ? AND state IN ('running', 'awaiting_intervention')",
                (srun_id,),
            )
    elif get_scenario_run(srun_id)["state"] in {"running", "cancelling", "awaiting_intervention"}:
        raise PermissionError("This listener does not own the run. Reconcile the execution owner before stopping it.")
    return get_scenario_run(srun_id)


# --- Controlled Physical Device Test (Single-Step / Observed State & Staleness) ---

def _start_scenario_test_with_lineage(
    raw_or_id: dict | str,
    *,
    parent_scenario_run_id: str = "",
    remembered_exception_ids: list[str] | None = None,
    interactive_recovery: bool | None = None,
    execution_policy: str | None = None,
    **kwargs,
) -> dict:
    """Internal helper adding backward-compatible lineage and execution_policy persistence."""
    from puma_canvas.engine import intervention as _int_mod
    scn_defaults: dict[str, Any] | None = None
    if execution_policy is not None and str(execution_policy).strip():
        _int_mod.resolve_execution_policy(execution_policy=execution_policy)
    if isinstance(raw_or_id, dict) and isinstance(raw_or_id.get("defaults"), dict):
        scn_defaults = raw_or_id["defaults"]
    elif isinstance(raw_or_id, str):
        try:
            loaded_scn = get_scenario(raw_or_id)
            if isinstance(loaded_scn.get("defaults"), dict):
                scn_defaults = loaded_scn["defaults"]
        except LookupError:
            scn_defaults = None
    effective_policy = _int_mod.resolve_execution_policy(
        execution_policy=execution_policy,
        interactive_recovery=interactive_recovery,
        scenario_defaults=scn_defaults,
    )
    effective_interactive = effective_policy == "assisted"
    if remembered_exception_ids and not kwargs.get("exploratory_grant"):
        scn_check = _ensure_scenario_saved_for_execution(raw_or_id) if isinstance(raw_or_id, dict) else get_scenario(raw_or_id)
        _validation_for_execution(
            scn_check,
            "",
            bool(kwargs.get("skip_live_check", False)),
            mode="step",
            remembered_exception_ids=remembered_exception_ids,
            parent_scenario_run_id=parent_scenario_run_id,
        )
    elif remembered_exception_ids and _is_strict_bench_active():
        raise PermissionError("Strict bench profiles do not allow remembered version exceptions.")
    res = _start_scenario_test(raw_or_id, **kwargs)
    if isinstance(res, dict) and res.get("id"):
        srun_id = f"srun-{res['id']}"
        with wb.transaction() as db:
            row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone()
            if row:
                fit = json.loads(row["fitness_json"] or "{}") if row["fitness_json"] else {}
                if isinstance(fit, dict):
                    fit["execution_policy"] = effective_policy
                    fit["interactive_recovery"] = effective_interactive
                    if parent_scenario_run_id:
                        fit["parent_scenario_run_id"] = str(parent_scenario_run_id)
                    db.execute("UPDATE scenario_runs SET fitness_json = ? WHERE id = ?", (json.dumps(fit), srun_id))
        res["execution_policy"] = effective_policy
        res["interactive_recovery"] = effective_interactive
    return res


@_catalogue_admission
def start_scenario_test(raw_or_id: dict | str, *, parent_scenario_run_id: str = "",
                        remembered_exception_ids: list[str] | None = None,
                        interactive_recovery: bool | None = None,
                        execution_policy: str | None = None, **kwargs) -> dict:
    """Wrapper adding backward-compatible lineage and execution_policy persistence."""
    return _start_scenario_test_with_lineage(
        raw_or_id,
        parent_scenario_run_id=parent_scenario_run_id,
        remembered_exception_ids=remembered_exception_ids,
        interactive_recovery=interactive_recovery,
        execution_policy=execution_policy,
        **kwargs,
    )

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


# --- Evolutionary & Seeded Extensibility Operators ---
