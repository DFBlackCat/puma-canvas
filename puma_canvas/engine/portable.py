"""Portable plan input/output; nothing executes during import."""

import copy
from typing import Any

import action_catalog
import farm_domain
import workbench as wb
from .models import normalize_scenario
from .provenance import _SENSITIVE_BINDING_KEYS


_PORTABLE_SENSITIVE_SESSION_KEYS = frozenset({
    "own_username", "own_display", "peer_username", "peer_display", "approved_username",
})


def _sanitize_portable_text(val: Any) -> Any:
    """Rewrite direct peer references without flattening typed or unavailable parameters."""
    if isinstance(val, list):
        return [_sanitize_portable_text(item) for item in val]
    if isinstance(val, dict):
        return {k: _sanitize_portable_text(v) for k,v in val.items()}
    if not isinstance(val, str):
        return copy.deepcopy(val)
    txt = val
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
    from scenario_engine import get_scenario
    scn = normalize_scenario(get_scenario(raw_or_id) if isinstance(raw_or_id, str) else raw_or_id)
    devs = {d["id"]: d for d in wb.devices()}
    role_map: dict[str, str] = {}
    roles: list[dict[str, Any]] = []
    redacted_fields: list[str] = []

    import portable_plan

    # Reuse the published envelope. Local identity, transport, and unused account
    # data are not part of a portable role. Keep practitioner-supplied role names.
    named = {}
    def _new_role(label, platform):
        role_id = f"role_{len(roles) + 1}"
        roles.append({"role_id": role_id, "label": label, "platform": platform, "required_apps": []})
        return role_id

    for role in scn.get("phone_roles", []):
        rid = _new_role(role["label"], role["platform"])
        named[role["role_id"]] = rid
        if role["device_id"]:
            role_map[role["device_id"]] = rid

    def _ensure_role(did: str, app_id: str = "", explicit: str = "") -> str:
        did = str(did or "").strip()
        if explicit and explicit in named:
            rid = named[explicit]
        elif did:
            if did not in role_map:
                label, num = "", len(roles) + 1
                taken = {r["label"].casefold() for r in roles}
                while not label or label.casefold() in taken:
                    label, num = f"Role {num}", num + 1
                role_map[did] = _new_role(label, str((devs.get(did) or {}).get("platform") or "android"))
            rid = role_map[did]
        else:
            return ""
        role = next(r for r in roles if r["role_id"] == rid)
        if app_id and app_id not in role["required_apps"]:
            role["required_apps"].append(app_id)
        return rid

    portable_scn = copy.deepcopy(scn)
    portable_scn.pop("phone_roles", None)
    redacted_fields.extend(portable_plan.strip_authority(portable_scn))
    for node in portable_scn["nodes"]:
        nid = node.get("id", "")
        for field, ref, portable_ref in (("device_id", "device_role_id", "role_id"),
                                         ("target_device_id", "target_device_role_id", "target_role_id")):
            role = _ensure_role(node.get(field), node.get("app_id", ""), node.pop(ref, ""))
            if role:
                node[portable_ref] = role
                node[field] = ""
                redacted_fields.append(f"{nid}.{field}")
        if isinstance(node.get("blueprint"), dict):
            bp = node["blueprint"]
            refs = bp.pop("scenario_role_ids", {})
            bp_roles = {}
            for key in dict.fromkeys([*bp.get("role_bindings", {}), *refs]):
                role = _ensure_role(bp["role_bindings"].get(key), explicit=refs.get(key, ""))
                if role:
                    bp_roles[key] = role
                    redacted_fields.append(f"{nid}.blueprint.role_bindings.{key}")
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
            clean_sess[k] = _sanitize_portable_text(v)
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
    from scenario_engine import resolve_node_configuration, save_scenario, validate_scenario
    import portable_plan

    if role_bindings is not None and not isinstance(role_bindings, dict):
        raise ValueError("Choose local devices by role.")
    bindings = dict(role_bindings or {})
    devs = {d["id"]: d for d in wb.devices()}
    imported, role_labels, stripped = portable_plan.prepare_import(payload, bindings, devs)
    imported["phone_roles"] = [
        {"role_id": r["role_id"], "label": role_labels[r["role_id"]],
         "platform": str(r.get("platform") or "").lower(), "device_id": bindings.get(r["role_id"], "")}
        for r in payload["roles"]]
    defs = action_catalog.definitions(wb.RESEARCH)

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
            n["device_role_id"] = rid
            n["device_id"] = _resolve_role(rid, nid)
        elif not n.get("device_id") or str(n.get("device_id")) not in devs:
            n["device_id"] = ""
        if trid:
            n["target_device_role_id"] = trid
            n["target_device_id"] = _resolve_role(trid, nid)
        if isinstance(n.get("blueprint"), dict):
            bp = n["blueprint"]
            bp["scenario_role_ids"] = dict(bp.get("role_bindings") or {})
            new_bp_rb = {}
            for rk, ref_role in (bp.get("role_bindings") or {}).items():
                resolved_did = _resolve_role(str(ref_role), nid)
                if resolved_did:
                    new_bp_rb[rk] = resolved_did
            bp["role_bindings"] = new_bp_rb

    try:
        scn = normalize_scenario(imported)
        farm_domain.reject_secrets(scn)
        validation = validate_scenario(scn)
    except (ArithmeticError, TypeError, AttributeError, KeyError, IndexError) as exc:
        raise ValueError("The steps could not be read without changing this portable plan.") from exc
    if len(scn["nodes"]) != len(imported["nodes"]) or len(scn["edges"]) != len(imported.get("edges", [])):
        raise ValueError("The number of steps or links changed. Check the source file.")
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
    else:
        # No local ID or revision exists until the first Save.
        scn.update(id="", revision=0)

    resolved = not unresolved_roles and not unresolved_accounts and not unresolved_parameters
    return {
        "scenario": scn,
        "unresolved_roles": unresolved_roles,
        "unresolved_accounts": unresolved_accounts,
        "unresolved_parameters": unresolved_parameters,
        "removed_authorisations": stripped,
        "configuration_ready": resolved and bool(validation["valid"]),
        "check_errors": validation.get("errors") or [],
        # Mapping roles is not approval or a live preflight.
        "ready_to_run": False,
        "saved": bool(save),
    }
