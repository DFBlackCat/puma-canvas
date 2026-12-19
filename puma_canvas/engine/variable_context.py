"""Typed variable and upstream evidence availability"""

from __future__ import annotations

from typing import Any
import action_catalog
import workbench as wb
from . import test_markers

from .file_input_contract import REVIEWED_COMMIT, gallery_input_notes


def _blueprint_file_targets(node: dict, devices: dict) -> dict[str, list[str]]:
    """Actual target steps for a file-bound blueprint input, not the blueprint's first role."""
    if node.get("kind") != "blueprint":
        return {}
    cfg = node.get("blueprint") or {}
    snap = cfg.get("pinned_snapshot") or {}
    steps = {step.get("id"): step for step in snap.get("steps", ()) if isinstance(step, dict)}
    roles = cfg.get("role_bindings") or {}
    result = {}
    for param in snap.get("exposed_params", ()):
        if not isinstance(param, dict) or not param.get("name"):
            continue
        owners, unresolved = [], False
        for binding in param.get("bindings", ()):
            if not isinstance(binding, dict):
                unresolved = True
                continue
            step = steps.get(binding.get("step_id"))
            if not step:
                unresolved = True
            elif binding.get("target", "inputs") == "inputs" and action_catalog.is_file_like_field(
                    str(binding.get("field", "")), str(step.get("app_id", ""))):
                owner = roles.get(step.get("role_id"), "")
                owners.append(owner if owner in devices else "")
        if owners or unresolved:
            result[param["name"]] = list(dict.fromkeys(owners + ([""] if unresolved else [])))
    return result


def _peer_device_bindings(
    db,
    devs: dict[str, dict],
    app_def: dict | None,
    *,
    profile_cache: dict | None = None,
) -> dict[str, dict[str, Any]]:
    """Build per-device resolved bindings (`peer.<device_id>.*`) across registered devices."""
    from scenario_engine import (
        _cached_profile_bundle,
    )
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
    from scenario_engine import (
        _topological_waves,
        _upstream_edge_paths,
        normalize_scenario,
        resolve_node_configuration,
    )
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
            def exposed_file_meta(output):
                # Imported metadata is not evidence that the real source can return a file.
                # Each output belongs to its own producing step, never to the first role.
                steps = [step for step in snap.get("steps", ()) if isinstance(step, dict)
                         and step.get("id") == output.get("step_id")]
                source = steps[0] if len(steps) == 1 else {}
                claimed_role = str(output.get("role_id") or "")
                role = str(source.get("role_id") or claimed_role)
                owner = (bp_cfg.get("role_bindings") or {}).get(role, "") if role else ""
                owner = owner if owner in devs and (not claimed_role or role == claimed_role) else ""
                actual = next((act for act in defs.get(source.get("app_id"), {}).get("actions", ())
                               if act.get("id") == source.get("action_id")), {})
                contract = actual.get("output") or action_catalog.action_output_spec(actual)
                local = bool(output.get("device_local_file") or contract.get("device_local_file"))
                notice = ""
                if local and (len(steps)!=1 or not contract.get("has_output") or not contract.get("device_local_file")):
                    notice = "This blueprint declares a local file, but its source action does not expose a supported file output."
                return {"device_id":owner,"device_alias":devs.get(owner, {}).get("alias", ""),
                        "device_local_file":local,"file_source_notice":notice}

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
                        **exposed_file_meta(eo),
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
            if (app_def.get("platform") == "android" and app_def.get("commit") == REVIEWED_COMMIT
                    and src_node.get("app_id") in {"google_camera", "open_camera"}
                    and src_node.get("action_id") == "take_picture"):
                base_entry["reason"] = ("This camera action does not return the file it created. "
                                        "Its result cannot identify an exact photo for a later step.")
            unavailable_upstream.append(base_entry)
        elif branch_status == "failure_only":
            base_entry["reason"] = "Only connected via an on_failure edge (upstream output will not exist on failure)."
            unavailable_upstream.append(base_entry)
        else:
            upstream_outputs.append(base_entry)

    context_vars = []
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
        online = dev_row.get("state") == "device"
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
                "connection_record_only": True,
                "device_origin": dev_row.get("device_origin", "unknown"),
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
        "file_input_notes": gallery_input_notes(target_node, defs.get(target_node.get("app_id"), {})),
        "file_target_device": target_node.get("device_id") if target_node.get("device_id") in devs else "",
        "file_blueprint_targets": _blueprint_file_targets(target_node, devs),
        "context_variables": context_vars,
        "test_marker_slots": test_markers.options(target_node, next((a.get("fields", []) for a in (app_def_for_target or {}).get("actions", []) if a.get("id") == target_node.get("action_id")), [])),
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
    from scenario_engine import (
        _upstream_edge_paths,
    )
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
        if isinstance(raw_val, str) and "{{marker." in raw_val:
            if not is_session and field_kind in {"text", "multiline"}:
                try:
                    test_markers.marker_input(node, field_name, raw_val)
                    return
                except ValueError as exc:
                    _add_err(cfg_errors, str(exc), field_name)
                    return
            _add_err(cfg_errors, "Test markers must be chosen in a supported activity input.", field_name)
            return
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
                if (not is_session and src_out.get("device_local_file")
                        and field_name in gallery_input_notes(node, defs.get(node["app_id"], {}))):
                    _add_err(sem_errors, f"This gallery input accepts a position, not an exact file from '{src_node['label']}'.", field_name)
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
