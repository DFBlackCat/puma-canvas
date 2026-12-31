"""Build the existing pinned scenario and offline Python validation contracts."""

import copy
import json
import os
import random
from typing import Any

IOS_WDA_COLD_START_TIMEOUT_S = 360.0

import action_catalog
import workbench as wb
from .blueprint_compiler import expand_scenario_blueprints
from .provenance import _redact_provenance
from . import test_markers
from .manual_checkpoint import refuse_automatic
from .validator import _topological_waves
from .variable_resolver import _resolve_seeded_value


def _match_produced_receipt(
    receipts_by_node: dict[str, list[dict[str, Any]]] | None,
    src_node_id: str,
    port: str = "output",
) -> dict[str, Any] | None:
    if not receipts_by_node or not src_node_id:
        return None
    candidates = receipts_by_node.get(src_node_id) or []
    if not candidates:
        return None
    want_port = str(port or "output").strip() or "output"
    for rec in candidates:
        if isinstance(rec, dict) and str(rec.get("port") or "output") == want_port:
            return rec
    if want_port == "output" and len(candidates) == 1 and isinstance(candidates[0], dict):
        return candidates[0]
    return None


def _parse_file_ref(ref_entry: dict[str, Any]) -> tuple[str, str, str]:
    src_id = str(ref_entry.get("from_step") or ref_entry.get("source_node_id") or "").strip()
    port = str(ref_entry.get("port") or "output").strip() or "output"
    raw_ref = str(ref_entry.get("produced_file_ref") or "").strip()
    if raw_ref and not src_id:
        if ":" in raw_ref:
            src_id, maybe_port = raw_ref.split(":", 1)
            src_id = src_id.strip()
            if maybe_port.strip() and not ref_entry.get("port"):
                port = maybe_port.strip()
        else:
            src_id = raw_ref
    return src_id, port, str(ref_entry.get("receipt_id") or "").strip()


def compile_node_config(node: dict, scenario: dict, device_map: dict[str, dict], seq: int, *,
                        runtime_outputs: dict[str, Any] | None = None,
                        runtime_states: dict[str, str] | None = None,
                        produced_file_receipts: dict[str, list[dict[str, Any]]] | None = None,
                        strict_runtime: bool = False, planned_markers=None,
                        marker_iteration: int = 1, marker_repetition: int = 1,
                        include_ios_signing_env: bool = True) -> dict:
    """Compile a single scenario node (applying 5-layer configuration inheritance & Magic Variables) into action_runner config."""
    from scenario_engine import (
        _build_intended_activity, _derive_device_origin, _peer_device_bindings,
        _recipient_check, _simulate_scenario_states, resolve_node_configuration,
    )
    refuse_automatic([node])
    if (node.get("advanced") or {}).get("thread_review_only"):
        raise ValueError("Review-only message thread actions cannot execute.")
    if node.get("app_id") == "synthetic":
        from puma_canvas.remote_node import ALLOWLISTED_ACTIONS
        act_id = str(node.get("action_id") or "").strip()
        if act_id not in ALLOWLISTED_ACTIONS:
            raise ValueError(f"Unsupported synthetic distributed action '{act_id}'.")
        dev_rec = device_map.get(node.get("device_id") or "") or {}
        if dev_rec and _derive_device_origin(dev_rec) != "synthetic":
            raise PermissionError(
                f"Containment violation: synthetic action '{act_id}' cannot compile for non-synthetic device "
                f"'{dev_rec.get('alias') or node.get('device_id')}'."
            )
        inputs_copy = dict(node.get("inputs") or {})
        exchange_file_val = str(inputs_copy.pop("exchange_file", "") or scenario.get("exchange_file") or "").strip()
        raw_corr = str(inputs_copy.get("correlation_id") or (node.get("advanced") or {}).get("correlation_id") or "").strip()
        cfg_syn = {
            "id": "synthetic",
            "name": "Synthetic Distributed Node",
            "package": "",
            "version": "synthetic-1",
            "commit": "synthetic",
            "revision": scenario.get("revision", 1),
            "session": {},
            "execution_channel": "synthetic",
            "device_origin": "synthetic",
            "epoch_id": str(dev_rec.get("active_epoch_id") or ""),
            "platform": str(dev_rec.get("platform") or node.get("platform") or "android").strip().lower(),
            "device_id": str(node.get("device_id") or ""),
            "node_id": str(node.get("id") or ""),
            "correlation_id": raw_corr,
            "policies": {
                "timeout_s": max(1.0, float((node.get("timing") or {}).get("timeout_s") or 30.0)),
                "retries": 0,
                "backoff_ms": 0,
                "on_failure": str(node.get("on_failure") or "continue"),
                "pre_delay_ms": 0,
                "post_delay_ms": 0,
                "capture_screenshot": False,
                "record_gtl": False,
                "require_app_version": False,
            },
            "repeat": dict(node.get("repeat") or {"count": 1, "delay_ms": 0}),
            "steps": [{
                "action": act_id,
                "label": str(node.get("label") or act_id),
                "inputs": inputs_copy,
                "expected": str((node.get("assertions") or {}).get("expected") or "Synthetic distributed action."),
                "check": str((node.get("assertions") or {}).get("check") or "manual"),
                "screenshot": False,
            }],
            "provenance": {
                "intended_activity": str(node.get("label") or act_id),
                "synthetic_distributed": True,
                "correlation_id": raw_corr,
            },
        }
        if exchange_file_val:
            cfg_syn["exchange_file"] = exchange_file_val
        return cfg_syn
    defs = action_catalog.definitions(wb.RESEARCH)
    app_def = defs.get(node["app_id"])
    if not app_def:
        if not defs:
            raise ValueError(
                f"Unsupported application '{node['app_id']}': no PUMA action catalogue is loaded "
                f"(verify PUMA_RESEARCH_ROOT or the pinned sibling puma/ checkout under '{wb.RESEARCH}')."
            )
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
    resolved_df_bindings: list[dict[str, Any]] = []
    seen_df_keys: set[tuple[str, str]] = set()

    def _add_df_binding(field_name: str, receipt_id_val: str, *, producer_node_id: str = "", port: str = "output") -> None:
        key = (field_name, receipt_id_val)
        if field_name and receipt_id_val and key not in seen_df_keys:
            seen_df_keys.add(key)
            item: dict[str, Any] = {"field": field_name, "receipt_id": receipt_id_val, "port": port}
            if producer_node_id:
                item["producer_node_id"] = producer_node_id
            resolved_df_bindings.append(item)

    for ctx_k, ctx_v in ((sim_states.get(node["id"]) or {}).get("inherited_context") or {}).items():
        if not str(raw_inputs.get(ctx_k) or "").strip():
            raw_inputs[ctx_k] = str(ctx_v)

    # Resolve explicit dict file-chain references declared inside inputs
    for fname, raw_v in list(raw_inputs.items()):
        if not isinstance(raw_v, dict):
            continue
        if any(k in raw_v for k in ("from_step", "source_node_id", "produced_file_ref", "receipt_id")):
            src_id, port, explicit_rid = _parse_file_ref(raw_v)
            if explicit_rid:
                _add_df_binding(fname, explicit_rid, producer_node_id=src_id, port=port)
                if raw_v.get("value"):
                    raw_inputs[fname] = str(raw_v["value"])
                elif strict_runtime and src_id:
                    matched = _match_produced_receipt(produced_file_receipts, src_id, port)
                    if matched:
                        raw_inputs[fname] = str(matched.get("device_path") or matched.get("content_uri") or "")
            else:
                matched = _match_produced_receipt(produced_file_receipts, src_id, port)
                if matched:
                    _add_df_binding(fname, str(matched["receipt_id"]), producer_node_id=src_id, port=port)
                    raw_inputs[fname] = str(matched.get("device_path") or matched.get("content_uri") or "")
                elif strict_runtime:
                    raise ValueError(
                        f"Upstream step '{src_id}' produced no recorded device-file receipt on port '{port}' for input '{fname}'."
                    )

    # Resolve explicit device_file_bindings declared on the node
    for raw_b in (node.get("device_file_bindings") or []):
        if not isinstance(raw_b, dict):
            continue
        bfield = str(raw_b.get("field") or "").strip()
        if not bfield:
            continue
        src_id, port, explicit_rid = _parse_file_ref(raw_b)
        if explicit_rid:
            _add_df_binding(bfield, explicit_rid, producer_node_id=src_id, port=port)
            continue
        matched = _match_produced_receipt(produced_file_receipts, src_id, port)
        if matched:
            _add_df_binding(bfield, str(matched["receipt_id"]), producer_node_id=src_id, port=port)
            if not str(raw_inputs.get(bfield) or "").strip():
                raw_inputs[bfield] = str(matched.get("device_path") or matched.get("content_uri") or "")
        elif strict_runtime:
            raise ValueError(
                f"Upstream step '{src_id}' produced no recorded device-file receipt on port '{port}' for binding '{bfield}'."
            )

    # Retain only an explicitly chosen, allowlisted marker in an action input.
    # Compile without a reservation (e.g. standalone Python export) must fail closed.
    authored_inputs = dict(raw_inputs)
    raw_inputs = test_markers.bind_inputs(node, raw_inputs, planned_markers, marker_iteration, marker_repetition)
    if any("{{marker." in str(v) for v in [*rconf["session_inputs"].values(), *(node.get("assertions") or {}).values()]):
        raise ValueError("Test markers are not session settings or assertions. Choose a supported activity input.")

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
            if src_out.get("device_local_file") and fname in raw_inputs:
                from .file_input_contract import gallery_input_notes
                if fname in gallery_input_notes(node, app_def):
                    raise ValueError(f"This gallery input accepts a position, not an exact file from '{src_node['label']}'.")
            if fname != "assertion.target" and action_catalog.is_file_like_field(fname) and src_out.get("device_local_file"):
                if node.get("device_id") and src_node.get("device_id") and node["device_id"] != src_node["device_id"]:
                    raise ValueError(f"Cross-device file reference blocked for '{{{{{tok}}}}}'.")
            if fname != "assertion.target" and fname in raw_inputs and produced_file_receipts:
                matched_rec = _match_produced_receipt(produced_file_receipts, src_id, "output")
                if matched_rec and (
                    action_catalog.is_file_like_field(fname, node.get("app_id", ""))
                    or subfield in {"device_path", "content_uri", "path", "uri", "output_path", "file_path"}
                ):
                    from .file_input_contract import gallery_input_notes
                    if fname not in gallery_input_notes(node, app_def):
                        _add_df_binding(fname, str(matched_rec["receipt_id"]), producer_node_id=src_id, port=str(matched_rec.get("port") or "output"))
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
    recip_scope = _recipient_check(node, app_def, act_def, resolved_inputs)
    if recip_scope.get("error"):
        raise ValueError(recip_scope["error"])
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
        **({"recipient_binding": recip_scope["binding"]} if recip_scope else {}),
        "app_id": node.get("app_id", ""),
        "app_package": str(app_def.get("package") or ""),
        "app_version_installed": str(installed_pkg.get("app_version") or "") if dev_origin != "synthetic" else "",
        "fixture_version": str(installed_pkg.get("app_version") or "") if dev_origin == "synthetic" else "",
        "supported_version": str(app_def.get("version") or ""),
        "platform": str(dev_obj.get("platform") or ""),
        "android": str(dev_obj.get("android") or ""),
        "epoch_id": str(dev_obj.get("active_epoch_id") or ""),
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
        "raw_inputs": authored_inputs,
        "resolved_inputs": resolved_inputs,
        "bindings_used": trace_bindings,
        "configuration_snapshot": config_snapshot,
    }
    if node.get("blueprint_provenance"):
        provenance_payload["blueprint"] = node["blueprint_provenance"]
    if isinstance(scenario.get("synthetic_provenance"), dict) and scenario["synthetic_provenance"].get("is_synthetic") is True:
        provenance_payload["synthetic_provenance"] = copy.deepcopy(scenario["synthetic_provenance"])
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
    policies = dict(rconf["policies"])
    effective_platform = str(app_def.get("platform") or dev_obj.get("platform") or "").strip().lower()
    if effective_platform == "ios":
        raw_timeout = policies.get("timeout_s")
        try:
            eff_timeout = float(raw_timeout) if raw_timeout is not None else 0.0
        except (TypeError, ValueError):
            eff_timeout = 0.0
        if eff_timeout < IOS_WDA_COLD_START_TIMEOUT_S:
            policies["timeout_s"] = IOS_WDA_COLD_START_TIMEOUT_S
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
    runner_meta = {k: copy.deepcopy(v) for k, v in app_def.items() if k not in {"actions", "session_fields"}}
    if effective_platform:
        runner_meta["platform"] = effective_platform
    if effective_platform == "ios" and include_ios_signing_env:
        ios_caps: dict[str, str] = {}
        for env_key, cap_key in (
            ("PUMA_IOS_XCODE_ORG_ID", "appium:xcodeOrgId"),
            ("PUMA_IOS_XCODE_SIGNING_ID", "appium:xcodeSigningId"),
            ("PUMA_IOS_UPDATED_WDA_BUNDLE_ID", "appium:updatedWDABundleId"),
        ):
            env_val = str(os.environ.get(env_key) or "").strip()
            if env_val:
                ios_caps[cap_key] = env_val
        if ios_caps:
            ns_defaults = dict(runner_meta.get("native_session_defaults") or {})
            existing_caps = dict(ns_defaults.get("desired_capabilities") or {})
            for cap_k, cap_v in ios_caps.items():
                existing_caps.setdefault(cap_k, cap_v)
            ns_defaults["desired_capabilities"] = existing_caps
            runner_meta["native_session_defaults"] = ns_defaults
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
        **({"recipient_scope": recip_scope} if recip_scope else {}),
        **({"device_file_bindings": resolved_df_bindings} if resolved_df_bindings else {}),
        **({"producer_outputs": copy.deepcopy(node["produced_file_output"])} if node.get("produced_file_output") else {}),
        **({"synthetic_provenance": copy.deepcopy(scenario["synthetic_provenance"])}
           if isinstance(scenario.get("synthetic_provenance"), dict) and scenario["synthetic_provenance"].get("is_synthetic") is True
           else {}),
        "blueprint_provenance": node.get("blueprint_provenance"),
        "device_id": node.get("device_id", ""),
        "epoch_id": str(dev_obj.get("active_epoch_id") or ""),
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
    from scenario_engine import get_scenario
    scn = expand_scenario_blueprints(get_scenario(scenario_id))
    refuse_automatic(scn["nodes"])
    if any((n.get("advanced") or {}).get("thread_review_only") for n in scn["nodes"]):
        raise ValueError("Review-only message threads cannot export executable Python.")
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
                "config": compile_node_config(node, scn, devs, seq, include_ios_signing_env=False),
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
