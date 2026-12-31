"""Device, app, account and plan bindings without execution side effects."""

from collections import defaultdict
import copy
import json
from typing import Any

import action_catalog
import farm_domain
import workbench as wb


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

    accounts = farm_domain.recipient_accounts(db, pkg, assigned)
    owners: dict[str, set[str]] = defaultdict(set)
    for account in accounts:
        for key in ("display_name", "login_identifier"):
            identifier = str(account[key] or "").strip().casefold()
            if identifier:
                owners[identifier].add(account["id"])

    def add(value: str, *, device_id: str, device_alias: str, kind: str, account_id: str = "") -> None:
        text = str(value or "").strip()
        if not text or len(out) >= limit:
            return
        key = text.casefold()
        if len(owners.get(key, ())) > 1 or key in seen:
            return
        seen.add(key)
        out.append({
            "value": text,
            "device_id": device_id,
            "device_alias": device_alias or "Configured phone",
            "kind": kind,
            "account_id": account_id,
        })

    for row in accounts:
        alias = row["alias"] or ""
        add(row["display_name"], device_id=row["device_id"], device_alias=alias,
            kind="display_name", account_id=row["id"])
        add(row["login_identifier"], device_id=row["device_id"], device_alias=alias,
            kind="login", account_id=row["id"])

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
        explicit = action_catalog.blueprint_parameter_text(raw_inputs.get(fn)) if fn in raw_inputs else ""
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
        bp_default = action_catalog.blueprint_parameter_text(pdef.get("default"))
        if pname in raw_params:
            explicit = action_catalog.blueprint_parameter_text(raw_params.get(pname))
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
            eff_inputs[k] = action_catalog.blueprint_parameter_text(v)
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


def _single_recipient_field(action: dict | None) -> str:
    """Guard concrete send/call/share contacts, not e.g. map coordinates or IDs."""
    act = action or {}
    if not act.get("requires_recipient") or not action_catalog.REQUIRES_TARGET.match(str(act.get("id") or "")):
        return ""
    fields = [f["name"] for f in act.get("fields") or []
              if f["name"] in action_catalog.RECIPIENT_INPUTS and f.get("required")]
    return fields[0] if len(fields) == 1 and fields[0] not in {"receivers","recipients","members"} else ""


def _recipient_check(node, app_def, act_def, inputs, *, db=None):
    field = _single_recipient_field(act_def)
    if not field:
        return {}
    pkg = str((app_def or {}).get("package") or "")
    sender = str(node.get("device_id") or "")
    target = str(node.get("target_device_id") or "")
    if not sender:
        return {"error": "Assign the sender's test phone before resolving this contact."}
    try:
        if db is None:
            with wb.transaction() as conn:
                binding = farm_domain.configured_recipient(conn, pkg, sender, target, inputs.get(field))
        else:
            binding = farm_domain.configured_recipient(db, pkg, sender, target, inputs.get(field))
    except (LookupError, ValueError) as err:
        return {"error": str(err)}
    return {"field": field, "package": pkg, "target_device_id": target, "binding": binding}


def _whatsapp_follow_up_scope(app: dict) -> dict:
    """Catalogue descriptions of sender indicators are not a receiver predicate."""
    present = {a.get("id") for a in app.get("actions", []) if isinstance(a, dict)}
    known_sender_checks = ("is_message_marked_sent", "is_message_marked_delivered", "is_message_marked_read")
    return {
        "sender_indicators_available": [name for name in known_sender_checks if name in present],
        "verified_recipient_observation_supported": False,
        "automatic_thread_execution_supported": False,
    }


def reciprocal_message_draft(body):
    """Prepare one unsent reply using two exact, inverted saved contacts."""
    sender = str(body.get("sender") or "")
    target = str(body.get("target") or "")
    app = action_catalog.definitions(wb.RESEARCH).get("whatsapp") or {}
    act = next((a for a in app.get("actions", []) if a.get("id") == "send_message"), {})
    if app.get("package") != "com.whatsapp" or _single_recipient_field(act) != "conversation":
        raise ValueError("This pinned WhatsApp action does not support a reply draft.")
    if not sender or not target or sender == target:
        raise ValueError("Choose two distinct test phones.")
    with wb.transaction() as db:
        db.execute("BEGIN")
        forward = farm_domain.configured_recipient(db, app["package"], sender, target, body.get("forward"))
        reverse = farm_domain.configured_recipient(db, app["package"], target, sender, body.get("reverse"))
        for suffix in ("account_id", "account_version", "device_id", "epoch_id"):
            if (forward["owner_" + suffix] != reverse["target_" + suffix]
                    or forward["target_" + suffix] != reverse["owner_" + suffix]):
                raise ValueError("The saved contacts do not link the same test identities in both directions.")
    return {"app_id": "whatsapp", "action_id": "send_message", "device_id": target,
            "target_device_id": sender, "inputs": {"conversation": str(body["reverse"]).strip(),
            "message_text": ""}, "follow_up_scope": _whatsapp_follow_up_scope(app),
            "identity_revision": [reverse[side + "_" + key] for side in ("owner","target")
                                  for key in ("device_id","epoch_id","account_id","account_version")]}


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
        raw_sess_map = node.get("session_inputs") or {}
        explicit = action_catalog.blueprint_parameter_text(raw_sess_map.get(fn)) if fn in raw_sess_map else ""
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

    raw_node_inputs = node.get("inputs") or {}
    for fld in (act_def or {}).get("fields", []):
        fn = fld["name"]
        explicit = action_catalog.blueprint_parameter_text(raw_node_inputs.get(fn)) if fn in raw_node_inputs else ""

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
    for k, v in raw_node_inputs.items():
        text_v = action_catalog.blueprint_parameter_text(v)
        if k not in eff_inputs and text_v != "":
            eff_inputs[k] = text_v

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
        "recipient_check": _recipient_check(node, app_def, act_def, eff_inputs, db=db),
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
