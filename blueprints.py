"""Factorio-inspired modular, parameterised, versioned PUMA Blueprints and Blueprint Books."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import math
import re
import uuid
import zlib
from typing import Any

import action_catalog
import farm_domain
import workbench as wb

BLUEPRINT_SCHEMA_VERSION = "puma-blueprint-v1"
PORTABLE_STRING_PREFIX = "PUMABP1:"

BUILTIN_BOOKS: list[dict[str, Any]] = [
    {"id": "book-browser", "name": "Browser activity", "category": "Browser activity", "description": "Web navigation, runtime URL reuse, bookmarks, and history checks.", "icons": ["firefox"], "sort_order": 10},
    {"id": "book-files", "name": "File lifecycle", "category": "File lifecycle", "description": "Folder creation, file operations, and directory verification.", "icons": ["files_by_google"], "sort_order": 20},
    {"id": "book-location", "name": "Location and navigation", "category": "Location and navigation", "description": "Place searches, route calculation, and location verification.", "icons": ["google_maps"], "sort_order": 30},
    {"id": "book-messaging", "name": "Messaging lifecycle", "category": "Messaging lifecycle", "description": "Outbound messaging, delivery/read inspection, replies, and deletions.", "icons": ["whatsapp"], "sort_order": 40},
    {"id": "book-mail", "name": "Mail", "category": "Mail", "description": "Controlled Gmail drafts, sending, and mailbox inspection.", "icons": ["gmail"], "sort_order": 45},
    {"id": "book-multi-device", "name": "Multi-device communication", "category": "Multi-device communication", "description": "Two-phone sender/recipient/observer communication workflows.", "icons": ["whatsapp", "discord"], "sort_order": 50},
    {"id": "book-social", "name": "Social media activity", "category": "Social media activity", "description": "Profile inspection, feed browsing, and controlled social actions.", "icons": ["tiktok"], "sort_order": 60},
    {"id": "book-regression", "name": "Application version regression", "category": "Application version regression", "description": "Pinned verification suites across installed app versions.", "icons": ["book"], "sort_order": 70},
    {"id": "book-validation", "name": "Forensic validation experiments", "category": "Forensic validation experiments", "description": "Repeatable reference-dataset generation and controlled trials.", "icons": ["book"], "sort_order": 80},
]


def suggest_blueprint_icons(steps: list[dict[str, Any]]) -> list[str]:
    """Infer up to four deduplicated application icons from blueprint steps in execution order."""
    icons: list[str] = []
    for st in steps or []:
        aid = str(st.get("app_id") or "").strip()
        if aid and aid != "blueprint" and aid not in icons:
            icons.append(aid)
            if len(icons) >= 4:
                break
    return icons or ["blueprint"]


def normalize_icons(raw_icons: Any, *, fallback_icons: list[str] | None = None, default_icon: str = "blueprint") -> list[str]:
    """Normalize a 1..4 slot Factorio-style icon list without duplicates."""
    out: list[str] = []
    if isinstance(raw_icons, str):
        try:
            parsed = json.loads(raw_icons)
            raw_list = parsed if isinstance(parsed, list) else ([raw_icons] if raw_icons.strip() else [])
        except Exception:
            raw_list = [p.strip() for p in raw_icons.split(",") if p.strip()]
    elif isinstance(raw_icons, (list, tuple)):
        raw_list = list(raw_icons)
    else:
        raw_list = []

    for item in raw_list:
        val = str(item or "").strip()[:48]
        if val and val not in out:
            out.append(val)
            if len(out) >= 4:
                break
    if not out and fallback_icons:
        for item in fallback_icons:
            val = str(item or "").strip()[:48]
            if val and val not in out:
                out.append(val)
                if len(out) >= 4:
                    break
    return out or [default_icon]

_BP_IN_PATTERN = re.compile(r"\{\{bp_in\.([a-zA-Z0-9_.-]+)\}\}")
_STEP_OUT_PATTERN = re.compile(r"^step\.([a-zA-Z0-9_-]+)\.output(?:\.([a-zA-Z0-9_.-]+))?$")
_NODE_OUT_PATTERN = re.compile(r"^node\.([a-zA-Z0-9_-]+)\.output(?:\.([a-zA-Z0-9_.-]+))?$")


def _bump_semver(ver: str, mode: str) -> str:
    parts = [int(p) for p in re.findall(r"\d+", str(ver or "1.0"))[:2]]
    while len(parts) < 2:
        parts.append(0)
    maj, min_v = parts[0], parts[1]
    if mode == "major":
        return f"{maj + 1}.0"
    if mode == "minor":
        return f"{maj}.{min_v + 1}"
    return f"{maj}.{min_v}"


def _step_waves(steps: list[dict], edges: list[dict]) -> tuple[list[list[str]], list[str]]:
    ids = [s["id"] for s in steps]
    indeg = {sid: 0 for sid in ids}
    adj: dict[str, list[str]] = {sid: [] for sid in ids}
    for e in edges:
        if e["from"] in adj and e["to"] in indeg:
            adj[e["from"]].append(e["to"])
            indeg[e["to"]] += 1
    ready = [sid for sid in ids if indeg[sid] == 0]
    waves: list[list[str]] = []
    visited: set[str] = set()
    while ready:
        waves.append(list(ready))
        visited.update(ready)
        nxt = []
        for sid in ready:
            for dst in adj[sid]:
                indeg[dst] -= 1
                if indeg[dst] == 0:
                    nxt.append(dst)
        ready = nxt
    cycle = [sid for sid in ids if sid not in visited]
    return waves, cycle


def compute_content_hash(bp: dict[str, Any]) -> str:
    """Compute canonical SHA-256 content hash over structure, roles, parameters, outputs, and dependencies."""
    payload = {
        "schema_version": bp.get("schema_version", BLUEPRINT_SCHEMA_VERSION),
        "roles": sorted(
            [
                {
                    "id": r["id"],
                    "label": r.get("label", ""),
                    "capabilities": sorted(r.get("capabilities") or []),
                    "required_apps": sorted(
                        [
                            {
                                "app_id": a.get("app_id", ""),
                                "package": a.get("package", ""),
                                "pinned_version": a.get("pinned_version", ""),
                                "requires_writes_authorized": bool(a.get("requires_writes_authorized")),
                            }
                            for a in (r.get("required_apps") or [])
                        ],
                        key=lambda x: x["app_id"],
                    ),
                }
                for r in (bp.get("roles") or [])
            ],
            key=lambda x: x["id"],
        ),
        "steps": [
            {
                "id": s["id"],
                "kind": s.get("kind", "action"),
                "role_id": s.get("role_id", ""),
                "target_role_id": s.get("target_role_id", ""),
                "app_id": s.get("app_id", ""),
                "action_id": s.get("action_id", ""),
                "inputs": s.get("inputs", {}),
                "session_inputs": s.get("session_inputs", {}),
                "overrides": sorted(s.get("overrides") or []),
                "timing": s.get("timing", {}),
                "preconditions": s.get("preconditions", {}),
                "assertions": s.get("assertions", {}),
                "retry": s.get("retry", {}),
                **(
                    {"repeat": s["repeat"]}
                    if isinstance(s.get("repeat"), dict)
                    and (int(s["repeat"].get("count") or 1) > 1 or int(s["repeat"].get("delay_ms") or 0) > 0)
                    else {}
                ),
                "on_failure": s.get("on_failure", "stop"),
                "ground_truth": s.get("ground_truth", {}),
            }
            for s in (bp.get("steps") or [])
        ],
        "edges": sorted(
            [{"from": e["from"], "to": e["to"], "condition": e.get("condition", "always")} for e in (bp.get("edges") or [])],
            key=lambda x: (x["from"], x["to"]),
        ),
        "exposed_params": [
            {
                "name": p["name"],
                "kind": p.get("kind", "text"),
                "required": bool(p.get("required")),
                "default": str(p.get("default") or ""),
                "bindings": p.get("bindings", []),
            }
            for p in (bp.get("exposed_params") or [])
        ],
        "exposed_outputs": [
            {
                "name": o["name"],
                "step_id": o.get("step_id", ""),
                "field": o.get("field", ""),
                "type": o.get("type", "string"),
            }
            for o in (bp.get("exposed_outputs") or [])
        ],
        "action_dependencies": bp.get("action_dependencies", []),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _strip_silent_authorisations(bp: dict[str, Any]) -> bool:
    """Remove any embedded writes_authorized=true or secret-like fields from blueprint steps."""
    stripped = False
    for s in bp.get("steps") or []:
        sess = s.get("session_inputs")
        if isinstance(sess, dict) and str(sess.get("writes_authorized", "")).lower() == "true":
            sess.pop("writes_authorized", None)
            stripped = True
    return stripped


def normalize_blueprint(raw: dict[str, Any], *, defs: dict[str, dict] | None = None,
                        state_models: dict[str, dict] | None = None,
                        strip_authorisations: bool = True) -> dict[str, Any]:
    """Normalize and validate structural fields, dependencies, roles, and content hash of a blueprint."""
    if not isinstance(raw, dict):
        raise ValueError("Blueprint payload must be a JSON object.")
    farm_domain.reject_secrets(raw)

    defs = defs if defs is not None else action_catalog.definitions(wb.RESEARCH)
    state_models = state_models if state_models is not None else action_catalog.app_state_models(wb.RESEARCH)

    bp_id = str(raw.get("id") or f"bp-{uuid.uuid4().hex[:12]}").strip()
    name = str(raw.get("name") or "Untitled blueprint").strip()[:100] or "Untitled blueprint"
    book_id = str(raw.get("book_id") or "").strip()
    category = str(raw.get("category") or ("Main library" if not book_id else "Library")).strip()
    description = str(raw.get("description") or "").strip()[:500]
    version = str(raw.get("version") or "1.0").strip()
    revision = max(1, int(raw.get("revision") or 1))
    author = str(raw.get("author") or "operator").strip()[:60] or "operator"

    raw_steps = list(raw.get("steps") or [])
    if not raw_steps:
        raise ValueError("Blueprint must contain at least one action step.")

    steps: list[dict[str, Any]] = []
    seen_sids: set[str] = set()
    for idx, rs in enumerate(raw_steps, 1):
        if not isinstance(rs, dict):
            continue
        kind = str(rs.get("kind") or "action")
        if kind == "blueprint" or rs.get("blueprint_id") or rs.get("blueprint"):
            raise ValueError("Recursive blueprint references inside a blueprint are not permitted.")
        if kind not in {"action", "loop", "condition", "parallel"}:
            kind = "action"
        sid = str(rs.get("id") or f"s{idx}").strip()
        if sid in seen_sids:
            sid = f"{sid}-{idx}"
        seen_sids.add(sid)

        # Never preserve concrete physical device IDs or serials in reusable blueprint steps.
        role_id = str(rs.get("role_id") or "device_1").strip() or "device_1"
        target_role_id = str(rs.get("target_role_id") or "").strip()

        sess_in = dict(rs.get("session_inputs") or {})
        if strip_authorisations and str(sess_in.get("writes_authorized", "")).lower() == "true":
            sess_in.pop("writes_authorized", None)

        t_raw = rs.get("timing") or {}
        r_raw = rs.get("retry") or {}
        rep_raw = rs.get("repeat") if isinstance(rs.get("repeat"), dict) else {}
        gt_raw = rs.get("ground_truth") or {}
        pre_raw = rs.get("preconditions") or {}
        asr_raw = rs.get("assertions") or {}
        src_prov = rs.get("source_provenance")

        step_obj = {
            "id": sid,
            "kind": kind,
            "role_id": role_id,
            "target_role_id": target_role_id,
            "app_id": str(rs.get("app_id") or ""),
            "action_id": str(rs.get("action_id") or ""),
            "label": str(rs.get("label") or rs.get("action_id") or kind)[:90],
            "x": float(rs.get("x") if rs.get("x") is not None else (idx - 1) * 220),
            "y": float(rs.get("y") if rs.get("y") is not None else 0),
            "inputs": {str(k): copy.deepcopy(v) for k, v in (rs.get("inputs") or {}).items() if v is not None},
            "session_inputs": {str(k): copy.deepcopy(v) for k, v in sess_in.items() if v is not None},
            "overrides": [str(k) for k in (rs.get("overrides") or [])],
            "timing": {
                "delay_before_ms": max(0, int(t_raw.get("delay_before_ms") or 0)),
                "timeout_s": max(5, min(600, int(t_raw.get("timeout_s") or 120))),
            },
            "preconditions": dict(pre_raw or {"require_app_version": True, "require_logged_in": False}),
            "assertions": {
                "check": str(asr_raw.get("check") or "manual"),
                "target": str(asr_raw.get("target") or ""),
                "expected": str(asr_raw.get("expected") or ""),
            },
            "retry": {
                "max_attempts": max(1, min(5, int(r_raw.get("max_attempts") or 1))),
                "backoff_ms": max(0, int(r_raw.get("backoff_ms") or 500)),
            },
            "repeat": {
                "count": max(1, min(50, int(rep_raw.get("count") or 1))),
                "delay_ms": max(0, int(rep_raw.get("delay_ms") or 0)),
            },
            "on_failure": str(rs.get("on_failure") or "stop") if str(rs.get("on_failure") or "stop") in {"stop", "continue", "skip_dependents"} else "stop",
            "ground_truth": {
                "capture_screenshot": bool(gt_raw.get("capture_screenshot", True)),
                "record_gtl": bool(gt_raw.get("record_gtl", True)),
                "tag": str(gt_raw.get("tag") or "")[:60],
            },
        }
        if isinstance(src_prov, dict) and src_prov:
            step_obj["source_provenance"] = copy.deepcopy(src_prov)
        steps.append(step_obj)

    if not steps:
        raise ValueError("Blueprint must contain at least one valid step.")

    edges: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()
    for idx, re_item in enumerate(raw.get("edges") or [], 1):
        if not isinstance(re_item, dict):
            continue
        src = str(re_item.get("from") or "")
        dst = str(re_item.get("to") or "")
        if not src or not dst or src == dst or src not in seen_sids or dst not in seen_sids:
            continue
        if (src, dst) in seen_edges:
            continue
        seen_edges.add((src, dst))
        cond = str(re_item.get("condition") or "always")
        if cond not in {"always", "on_success", "on_failure"} and not cond.startswith("if_contains:"):
            cond = "always"
        edges.append({"id": str(re_item.get("id") or f"be-{idx}"), "from": src, "to": dst, "condition": cond})

    waves, cycle = _step_waves(steps, edges)
    if cycle:
        raise ValueError(f"Blueprint internal graph contains a cycle involving: {', '.join(cycle)}")

    has_in = {e["to"] for e in edges}
    has_out = {e["from"] for e in edges}
    entry_step_ids = [s["id"] for s in steps if s["id"] not in has_in] or [steps[0]["id"]]
    exit_step_ids = [s["id"] for s in steps if s["id"] not in has_out] or [steps[-1]["id"]]

    # Build/reconcile roles and required app dependencies
    role_meta_in = {str(r.get("id")): r for r in (raw.get("roles") or []) if isinstance(r, dict) and r.get("id")}
    role_apps: dict[str, dict[str, dict]] = {}
    for s in steps:
        for rid in filter(None, [s["role_id"], s["target_role_id"]]):
            role_apps.setdefault(rid, {})
        if s["kind"] == "action" and s["app_id"]:
            app_def = defs.get(s["app_id"]) or {}
            req_writes = any(sf.get("name") == "writes_authorized" for sf in app_def.get("session_fields", []))
            role_apps[s["role_id"]][s["app_id"]] = {
                "app_id": s["app_id"],
                "app_name": app_def.get("name", s["app_id"]),
                "package": app_def.get("package", ""),
                "pinned_version": app_def.get("version", ""),
                "commit": app_def.get("commit", ""),
                "requires_writes_authorized": req_writes,
            }

    roles: list[dict[str, Any]] = []
    for rid, apps_map in role_apps.items():
        rm = role_meta_in.get(rid, {})
        caps = sorted({str(c) for c in (rm.get("capabilities") or ["android"]) if c})
        if any(a.get("requires_writes_authorized") for a in apps_map.values()) and "write_authorized" not in caps:
            caps.append("write_authorized")
        roles.append({
            "id": rid,
            "label": str(rm.get("label") or rid.replace("_", " ").capitalize()),
            "description": str(rm.get("description") or ""),
            "capabilities": caps,
            "required_apps": list(apps_map.values()),
        })

    # Normalize exposed parameters
    def _norm_choices(raw_c: Any) -> list[dict[str, str]]:
        out_c: list[dict[str, str]] = []
        if isinstance(raw_c, list):
            for c in raw_c:
                if isinstance(c, dict) and c.get("value") is not None and str(c["value"]) != "":
                    out_c.append({"value": str(c["value"]), "label": str(c.get("label") or c["value"])})
                elif isinstance(c, str) and c.strip():
                    out_c.append({"value": c.strip(), "label": c.strip()})
        return out_c

    def _norm_bound(val: Any) -> int | float | None:
        if val is None or isinstance(val, bool) or val == "":
            return None
        if isinstance(val, int):
            return val
        if isinstance(val, float):
            return val if math.isfinite(val) else None
        try:
            s = str(val).strip()
            if re.fullmatch(r"-?\d+", s):
                return int(s)
            fval = float(s)
            return fval if math.isfinite(fval) else None
        except (ValueError, TypeError):
            return None

    exposed_params: list[dict[str, Any]] = []
    seen_pnames: set[str] = set()
    for rp in (raw.get("exposed_params") or []):
        if not isinstance(rp, dict):
            continue
        pname = re.sub(r"[^a-zA-Z0-9_.-]", "_", str(rp.get("name") or "").strip())
        if not pname or pname in seen_pnames:
            continue
        seen_pnames.add(pname)
        bindings = []
        for b in (rp.get("bindings") or []):
            if isinstance(b, dict) and str(b.get("step_id") or "") in seen_sids and b.get("field"):
                b_out: dict[str, Any] = {
                    "step_id": str(b["step_id"]),
                    "target": str(b.get("target") or "inputs") if b.get("target") in {"inputs", "session_inputs", "timing"} else "inputs",
                    "field": str(b["field"]),
                }
                if b.get("step_index") is not None:
                    b_out["step_index"] = max(1, int(b["step_index"]))
                for k in ("step_label", "app_id", "app_name", "action_id", "field_name", "scope_label", "unit", "help"):
                    if b.get(k):
                        b_out[k] = str(b[k])
                b_choices = _norm_choices(b.get("choices"))
                if b_choices:
                    b_out["choices"] = b_choices
                b_min = _norm_bound(b.get("minimum"))
                if b_min is not None:
                    b_out["minimum"] = b_min
                b_max = _norm_bound(b.get("maximum"))
                if b_max is not None:
                    b_out["maximum"] = b_max
                bindings.append(b_out)
        param_out: dict[str, Any] = {
            "name": pname,
            "label": str(rp.get("label") or pname.replace("_", " ").capitalize())[:80],
            "kind": str(rp.get("kind") or "text"),
            "required": bool(rp.get("required", False)),
            "default": str(rp.get("default") or ""),
            "placeholder": str(rp.get("placeholder") or ""),
            "description": str(rp.get("description") or "")[:240],
            "bindings": bindings,
            "picker": rp.get("picker") if isinstance(rp.get("picker"), dict) else None,
        }
        if rp.get("step_index") is not None:
            param_out["step_index"] = max(1, int(rp["step_index"]))
        for k in ("step_label", "app_id", "app_name", "action_id", "field_name", "scope_label", "unit", "help"):
            if rp.get(k):
                param_out[k] = str(rp[k])
        p_choices = _norm_choices(rp.get("choices"))
        if p_choices:
            param_out["choices"] = p_choices
        p_min = _norm_bound(rp.get("minimum"))
        if p_min is not None:
            param_out["minimum"] = p_min
        p_max = _norm_bound(rp.get("maximum"))
        if p_max is not None:
            param_out["maximum"] = p_max
        exposed_params.append(param_out)

    # Normalize exposed outputs
    exposed_outputs: list[dict[str, Any]] = []
    seen_onames: set[str] = set()
    for ro in (raw.get("exposed_outputs") or []):
        if not isinstance(ro, dict):
            continue
        oname = re.sub(r"[^a-zA-Z0-9_.-]", "_", str(ro.get("name") or "").strip())
        sid = str(ro.get("step_id") or "")
        if not oname or oname in seen_onames or sid not in seen_sids:
            continue
        seen_onames.add(oname)
        st_obj = next(s for s in steps if s["id"] == sid)
        app_def = defs.get(st_obj["app_id"]) or {}
        act_def = next((a for a in app_def.get("actions", []) if a["id"] == st_obj["action_id"]), None)
        out_spec = (act_def or {}).get("output") or action_catalog.action_output_spec(act_def or {})
        exposed_outputs.append({
            "name": oname,
            "label": str(ro.get("label") or out_spec.get("label") or oname.replace("_", " ").capitalize()),
            "step_id": sid,
            "field": str(ro.get("field") or ""),
            "type": str(ro.get("type") or out_spec.get("type") or "string"),
            "return_type": str(ro.get("return_type") or out_spec.get("return_type") or "unknown"),
            "device_local_file": bool(ro.get("device_local_file", out_spec.get("device_local_file", False))),
            "role_id": st_obj["role_id"],
        })
    if not exposed_outputs and raw.get("exposed_outputs") is None:
        # Auto-expose primary exit step output when available
        for exit_sid in reversed(exit_step_ids):
            st_obj = next(s for s in steps if s["id"] == exit_sid)
            app_def = defs.get(st_obj["app_id"]) or {}
            act_def = next((a for a in app_def.get("actions", []) if a["id"] == st_obj["action_id"]), None)
            out_spec = (act_def or {}).get("output") or action_catalog.action_output_spec(act_def or {})
            if out_spec.get("has_output"):
                exposed_outputs.append({
                    "name": "output",
                    "label": out_spec.get("label") or f"{st_obj['label']} output",
                    "step_id": exit_sid,
                    "field": "",
                    "type": out_spec.get("type", "string"),
                    "return_type": out_spec.get("return_type", "unknown"),
                    "device_local_file": bool(out_spec.get("device_local_file", False)),
                    "role_id": st_obj["role_id"],
                })
                break

    # Action dependencies & expected outcomes summary
    dep_map: dict[tuple[str, str], dict] = {}
    outcomes: list[dict[str, str]] = []
    requires_write_auth = False
    for s in steps:
        if s["kind"] != "action":
            continue
        app_def = defs.get(s["app_id"]) or {}
        act_def = next((a for a in app_def.get("actions", []) if a["id"] == s["action_id"]), None)
        if any(sf.get("name") == "writes_authorized" for sf in app_def.get("session_fields", [])):
            requires_write_auth = True
        dep_map[(s["app_id"], s["action_id"])] = {
            "app_id": s["app_id"],
            "app_name": app_def.get("name", s["app_id"]),
            "package": app_def.get("package", ""),
            "pinned_version": app_def.get("version", ""),
            "commit": app_def.get("commit", ""),
            "action_id": s["action_id"],
            "action_label": (act_def or {}).get("label", s["label"]),
        }
        asr = s.get("assertions") or {}
        if asr.get("expected") or asr.get("check", "manual") != "manual":
            outcomes.append({
                "step_id": s["id"],
                "label": s["label"],
                "check": asr.get("check", "manual"),
                "target": asr.get("target", ""),
                "expected": asr.get("expected", ""),
            })

    bp_out: dict[str, Any] = {
        "schema_version": BLUEPRINT_SCHEMA_VERSION,
        "id": bp_id,
        "book_id": book_id,
        "category": category,
        "name": name,
        "description": description,
        "icons": normalize_icons(raw.get("icons"), fallback_icons=suggest_blueprint_icons(steps)),
        "version": version,
        "revision": revision,
        "author": author,
        "builtin": bool(raw.get("builtin", False)),
        "requires_write_authorisation": requires_write_auth or bool(raw.get("requires_write_authorisation", False)),
        "import_status": str(raw.get("import_status") or "local"),
        "roles": roles,
        "steps": steps,
        "edges": edges,
        "entry_step_ids": entry_step_ids,
        "exit_step_ids": exit_step_ids,
        "exposed_params": exposed_params,
        "exposed_outputs": exposed_outputs,
        "supports_repetitions": bool(raw.get("supports_repetitions", True)),
        "default_repetitions": max(1, min(50, int(raw.get("default_repetitions") or 1))),
        "default_delay_between_ms": max(0, int(raw.get("default_delay_between_ms") or 0)),
        "action_dependencies": list(dep_map.values()),
        "expected_outcomes": outcomes,
        "prerequisites": list(raw.get("prerequisites") or []),
        "change_history": list(raw.get("change_history") or []),
    }
    bp_out["content_hash"] = compute_content_hash(bp_out)
    return bp_out


def validate_blueprint(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate a blueprint specification without mutating persistence."""
    errors: list[str] = []
    warnings: list[str] = []
    try:
        farm_domain.reject_secrets(raw)
        bp = normalize_blueprint(raw, strip_authorisations=False)
    except ValueError as err:
        return {"valid": False, "errors": [str(err)], "warnings": [], "blueprint": None}

    defs = action_catalog.definitions(wb.RESEARCH)
    role_ids = {r["id"] for r in bp["roles"]}
    step_map = {s["id"]: s for s in bp["steps"]}
    waves, _ = _step_waves(bp["steps"], bp["edges"])
    wave_pos = {sid: idx for idx, w in enumerate(waves) for sid in w}
    param_names = {p["name"] for p in bp["exposed_params"]}

    for s in bp["steps"]:
        if str(s.get("session_inputs", {}).get("writes_authorized", "")).lower() == "true":
            errors.append(f"Step '{s['label']}' contains embedded writes_authorized=true, which is forbidden in reusable blueprints.")
        if s["role_id"] not in role_ids:
            errors.append(f"Step '{s['label']}' references unknown role '{s['role_id']}'.")
        if s["kind"] == "action":
            app_def = defs.get(s["app_id"])
            if not app_def:
                errors.append(f"Step '{s['label']}' references unknown integration '{s['app_id']}'.")
            else:
                act_def = next((a for a in app_def.get("actions", []) if a["id"] == s["action_id"]), None)
                if not act_def:
                    errors.append(f"Step '{s['label']}' references unknown action '{s['app_id']}.{s['action_id']}'.")
        for raw_val in [*s["inputs"].values(), *s["session_inputs"].values()]:
            for tok in action_catalog.extract_template_vars(raw_val):
                if tok.startswith("bp_in."):
                    pname = tok[6:]
                    if pname not in param_names:
                        errors.append(f"Step '{s['label']}' references undeclared blueprint input '{{{{{tok}}}}}'.")
                else:
                    sm = _STEP_OUT_PATTERN.match(tok)
                    if sm:
                        src_sid = sm.group(1)
                        if src_sid not in step_map:
                            errors.append(f"Step '{s['label']}' references missing internal step '{src_sid}'.")
                        elif wave_pos.get(src_sid, 0) >= wave_pos.get(s["id"], 0):
                            errors.append(f"Step '{s['label']}' references step '{src_sid}' which does not execute strictly earlier.")

    if bp["requires_write_authorisation"]:
        warnings.append("Blueprint includes write/communication actions; target device profile must explicitly authorize writes before execution.")
    for eo in bp["exposed_outputs"]:
        st_obj = step_map.get(eo["step_id"])
        if st_obj and st_obj.get("kind") == "action":
            app_def = defs.get(st_obj["app_id"]) or {}
            act_def = next((a for a in app_def.get("actions", []) if a["id"] == st_obj["action_id"]), None)
            out_spec = (act_def or {}).get("output") or action_catalog.action_output_spec(act_def or {})
            if act_def and not out_spec.get("has_output"):
                errors.append(
                    f"Exposed output '{eo['name']}' targets step '{st_obj['label']}' "
                    f"({app_def.get('name', st_obj['app_id'])}.{act_def.get('label', st_obj['action_id'])}) "
                    "which does not return a typed output value."
                )
    for p in bp["exposed_params"]:
        if "writes_authorized" in p.get("name", "") and str(p.get("default", "")).lower() == "true":
            errors.append(f"Parameter '{p['name']}' cannot embed writes_authorized=true by default.")
    if bp["import_status"] == "imported_pending_review":
        warnings.append("Imported blueprint: inspect internal steps and dependencies before physical execution.")

    return {"valid": len(errors) == 0, "errors": errors, "warnings": warnings, "blueprint": bp}


def _builtin_blueprint_specs() -> list[dict[str, Any]]:
    defs = action_catalog.definitions(wb.RESEARCH)
    specs: list[dict[str, Any]] = []

    if "firefox" in defs:
        specs.append({
            "id": "bp-builtin-browser-activity",
            "book_id": "book-browser",
            "category": "Browser activity",
            "name": "Browser activity",
            "description": "Visit an initial URL, inspect its live site-info panel, then visit a follow-up URL in Firefox 160.0.1.",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "roles": [{"id": "browser", "label": "Browser phone", "capabilities": ["android", "network"]}],
            "steps": [
                {
                    "id": "visit_1", "kind": "action", "role_id": "browser",
                    "app_id": "firefox", "action_id": "visit_url", "label": "Visit URL",
                    "x": 0, "y": 0,
                    "inputs": {"url": "{{bp_in.url}}"},
                    "assertions": {"check": "contains", "target": "example", "expected": "Firefox address bar displays initial URL."},
                },
                {
                    "id": "site_info", "kind": "action", "role_id": "browser",
                    "app_id": "firefox", "action_id": "inspect_site_info", "label": "Inspect site info",
                    "x": 220, "y": 0,
                    "inputs": {},
                    "assertions": {"check": "manual", "target": "", "expected": "Site info panel records loaded URL and tracking status."},
                },
                {
                    "id": "visit_2", "kind": "action", "role_id": "browser",
                    "app_id": "firefox", "action_id": "visit_url", "label": "Visit follow-up URL",
                    "x": 440, "y": 0,
                    "inputs": {"url": "{{bp_in.second_url}}"},
                    "assertions": {"check": "manual", "target": "", "expected": "Firefox navigates to the second URL."},
                },
            ],
            "edges": [
                {"id": "be-1", "from": "visit_1", "to": "site_info", "condition": "always"},
                {"id": "be-2", "from": "site_info", "to": "visit_2", "condition": "always"},
            ],
            "exposed_params": [
                {
                    "name": "url", "label": "URL", "kind": "url", "required": True,
                    "default": "https://example.org", "placeholder": "https://example.org",
                    "description": "Initial destination visited by Firefox.",
                    "bindings": [{"step_id": "visit_1", "target": "inputs", "field": "url"}],
                },
                {
                    "name": "second_url", "label": "Second URL", "kind": "url", "required": True,
                    "default": "https://example.com", "placeholder": "https://example.com",
                    "description": "Follow-up URL or Magic Variable output.",
                    "bindings": [{"step_id": "visit_2", "target": "inputs", "field": "url"}],
                },
            ],
            "exposed_outputs": [
                {"name": "displayed_url", "label": "Displayed URL", "step_id": "visit_2", "type": "url", "return_type": "str"},
                {"name": "initial_url", "label": "Initial displayed URL", "step_id": "visit_1", "type": "url", "return_type": "str"},
            ],
        })

    if "files_by_google" in defs:
        specs.append({
            "id": "bp-builtin-file-lifecycle",
            "book_id": "book-files",
            "category": "File lifecycle",
            "name": "File lifecycle",
            "description": "Create a synthetic folder in Files by Google and verify its presence via directory listing.",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "roles": [{"id": "device", "label": "Target phone", "capabilities": ["android", "storage"]}],
            "steps": [
                {
                    "id": "create_dir", "kind": "action", "role_id": "device",
                    "app_id": "files_by_google", "action_id": "create_folder", "label": "Create folder",
                    "x": 0, "y": 0,
                    "inputs": {"folder_path": "{{bp_in.folder_path}}", "name": "{{bp_in.folder_name}}"},
                    "assertions": {"check": "contains", "target": "{{bp_in.folder_name}}", "expected": "New folder created inside target directory."},
                },
                {
                    "id": "list_dir", "kind": "action", "role_id": "device",
                    "app_id": "files_by_google", "action_id": "list_files", "label": "List files",
                    "x": 220, "y": 0,
                    "inputs": {"folder_path": "{{bp_in.folder_path}}"},
                    "assertions": {"check": "contains", "target": "{{bp_in.folder_name}}", "expected": "Directory listing contains the newly created folder."},
                },
            ],
            "edges": [{"id": "be-1", "from": "create_dir", "to": "list_dir", "condition": "always"}],
            "exposed_params": [
                {
                    "name": "folder_path", "label": "Parent folder", "kind": "text", "required": True,
                    "default": "Documents", "placeholder": "Documents",
                    "description": "Existing parent folder path.",
                    "bindings": [
                        {"step_id": "create_dir", "target": "inputs", "field": "folder_path"},
                        {"step_id": "list_dir", "target": "inputs", "field": "folder_path"},
                    ],
                },
                {
                    "name": "folder_name", "label": "Folder name", "kind": "text", "required": True,
                    "default": "PUMA_TEST_{{rand_int}}", "placeholder": "PUMA_TEST_001",
                    "description": "Synthetic folder name to create and verify.",
                    "bindings": [{"step_id": "create_dir", "target": "inputs", "field": "name"}],
                },
            ],
            "exposed_outputs": [
                {"name": "listing", "label": "Directory listing", "step_id": "list_dir", "type": "list", "return_type": "list[str]"},
                {"name": "created_folder", "label": "Created folder", "step_id": "create_dir", "type": "string", "return_type": "str"},
            ],
        })

    if "google_maps" in defs:
        specs.append({
            "id": "bp-builtin-maps-route",
            "book_id": "book-location",
            "category": "Location and navigation",
            "name": "Google Maps route calculation",
            "description": "Search a place and calculate a route in Google Maps (subject to installed version compatibility / repair).",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "prerequisites": ["Requires Google Maps integration version matching installed APK (or explicit exploratory override)."],
            "roles": [{"id": "navigator", "label": "Navigation phone", "capabilities": ["android", "location"]}],
            "steps": [
                {
                    "id": "search_dest", "kind": "action", "role_id": "navigator",
                    "app_id": "google_maps", "action_id": "search_place", "label": "Search place",
                    "x": 0, "y": 0,
                    "inputs": {"query": "{{bp_in.destination}}"},
                },
                {
                    "id": "calc_route", "kind": "action", "role_id": "navigator",
                    "app_id": "google_maps", "action_id": "calculate_route", "label": "Calculate route",
                    "x": 220, "y": 0,
                    "inputs": {
                        "origin": "{{bp_in.origin}}",
                        "destination": "{{bp_in.destination}}",
                        "origin_suggestion": "{{bp_in.origin}}",
                        "destination_suggestion": "{{bp_in.destination}}",
                        "expected_origin": "{{bp_in.origin}}",
                        "expected_destination": "{{bp_in.destination}}",
                        "mode": "drive",
                    },
                },
            ],
            "edges": [{"id": "be-1", "from": "search_dest", "to": "calc_route", "condition": "always"}],
            "exposed_params": [
                {
                    "name": "origin", "label": "Origin", "kind": "text", "required": True,
                    "default": "Amsterdam Centraal", "placeholder": "Start address or place",
                    "bindings": [{"step_id": "calc_route", "target": "inputs", "field": "origin"}],
                    "picker": {"type": "location_text", "label": "Pick origin"},
                },
                {
                    "name": "destination", "label": "Destination", "kind": "text", "required": True,
                    "default": "NFI Ypenburg", "placeholder": "Destination address or place",
                    "bindings": [
                        {"step_id": "search_dest", "target": "inputs", "field": "query"},
                        {"step_id": "calc_route", "target": "inputs", "field": "destination"},
                    ],
                    "picker": {"type": "location_text", "label": "Pick destination"},
                },
            ],
            "exposed_outputs": [
                {"name": "route_summary", "label": "Route details", "step_id": "calc_route", "type": "json", "return_type": "dict"},
            ],
        })

    if "discord" in defs:
        specs.append({
            "id": "bp-builtin-message-lifecycle",
            "book_id": "book-multi-device",
            "category": "Multi-device communication",
            "name": "Message lifecycle",
            "description": "Two-phone sender/recipient message send and verification lifecycle (requires explicit test account profiles & write authorisation).",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "prerequisites": ["Requires distinct authorised Sender and Recipient test accounts."],
            "roles": [
                {"id": "sender", "label": "Sender", "capabilities": ["android", "write_authorized"]},
                {"id": "recipient", "label": "Recipient", "capabilities": ["android"]},
            ],
            "steps": [
                {
                    "id": "send_msg", "kind": "action", "role_id": "sender", "target_role_id": "recipient",
                    "app_id": "discord", "action_id": "send_message", "label": "Send message",
                    "x": 0, "y": 0,
                    "inputs": {"peer_display": "{{bp_in.recipient_name}}", "body": "{{bp_in.message_body}}"},
                    "assertions": {"check": "contains", "target": "{{bp_in.message_body}}", "expected": "Sent message appears in Sender DM."},
                },
                {
                    "id": "recv_msg", "kind": "action", "role_id": "recipient", "target_role_id": "sender",
                    "app_id": "discord", "action_id": "get_messages", "label": "Read message",
                    "x": 220, "y": 0,
                    "inputs": {"peer_display": "{{bp_in.sender_name}}"},
                    "assertions": {"check": "contains", "target": "{{bp_in.message_body}}", "expected": "Recipient observes transmitted message body."},
                },
            ],
            "edges": [{"id": "be-1", "from": "send_msg", "to": "recv_msg", "condition": "on_success"}],
            "exposed_params": [
                {
                    "name": "message_body", "label": "Message content", "kind": "multiline", "required": True,
                    "default": "PUMA-BP-{{rand_text}}", "placeholder": "Synthetic test message",
                    "bindings": [{"step_id": "send_msg", "target": "inputs", "field": "body"}],
                },
                {
                    "name": "recipient_name", "label": "Recipient", "kind": "text", "required": True,
                    "default": "", "placeholder": "Approved recipient display name",
                    "bindings": [{"step_id": "send_msg", "target": "inputs", "field": "peer_display"}],
                },
                {
                    "name": "sender_name", "label": "Sender", "kind": "text", "required": True,
                    "default": "", "placeholder": "Approved sender display name",
                    "bindings": [{"step_id": "recv_msg", "target": "inputs", "field": "peer_display"}],
                },
            ],
            "exposed_outputs": [
                {"name": "sent_record", "label": "Sent message record", "step_id": "send_msg", "type": "json", "return_type": "dict"},
                {"name": "received_messages", "label": "Received messages", "step_id": "recv_msg", "type": "list", "return_type": "list"},
            ],
        })

    if "gmail" in defs:
        specs.append({
            "id": "bp-builtin-gmail-compose-and-send",
            "book_id": "book-mail",
            "category": "Mail",
            "name": "Compose and send Gmail draft",
            "description": (
                "Compose a new Gmail draft, then send that existing draft. "
                "The body must begin with the subject and a space. "
                "Send addresses the draft to the signed-in account and does not take a recipient."
            ),
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "roles": [{"id": "mailbox", "label": "Mailbox phone", "capabilities": ["android", "network"]}],
            "steps": [
                {
                    "id": "compose", "kind": "action", "role_id": "mailbox",
                    "app_id": "gmail", "action_id": "compose_draft", "label": "Compose new draft",
                    "x": 0, "y": 0,
                    "inputs": {"subject": "{{bp_in.subject}}", "body": "{{bp_in.body}}"},
                    "assertions": {"check": "manual", "target": "", "expected": "Gmail composer shows the new subject and body."},
                },
                {
                    "id": "send", "kind": "action", "role_id": "mailbox",
                    "app_id": "gmail", "action_id": "send_email", "label": "Send existing draft",
                    "x": 240, "y": 0,
                    "inputs": {"subject": "{{bp_in.subject}}"},
                    "assertions": {"check": "manual", "target": "", "expected": "Gmail submits the existing draft to the signed-in account."},
                },
            ],
            "edges": [
                {"id": "be-gmail-1", "from": "compose", "to": "send", "condition": "on_success"},
            ],
            "exposed_params": [
                {
                    "name": "subject", "label": "Draft subject", "kind": "text", "required": True,
                    "default": "", "placeholder": "PUMA-GTD-GMAIL-EXAMPLE-001",
                    "description": "Experiment subject. It identifies the draft. It is not a recipient.",
                    "bindings": [
                        {"step_id": "compose", "target": "inputs", "field": "subject"},
                        {"step_id": "send", "target": "inputs", "field": "subject"},
                    ],
                },
                {
                    "name": "body", "label": "Email body", "kind": "text", "required": True,
                    "default": "", "placeholder": "Subject, then a space, then the synthetic text",
                    "description": "Synthetic body. Gmail requires this text to begin with the subject and a space.",
                    "bindings": [{"step_id": "compose", "target": "inputs", "field": "body"}],
                },
            ],
            "exposed_outputs": [
                {"name": "draft", "label": "Draft metadata", "step_id": "compose", "type": "json", "return_type": "dict"},
                {"name": "submission", "label": "Submission record", "step_id": "send", "type": "json", "return_type": "dict"},
            ],
        })

    def _has_actions(aid: str, *act_ids: str) -> bool:
        avail = {a.get("id") for a in (defs.get(aid) or {}).get("actions", [])}
        return aid in defs and all(x in avail for x in act_ids)

    if "firefox" not in defs and _has_actions("google_chrome", "visit_url_new_tab", "visit_url"):
        specs.append({
            "id": "bp-builtin-browser-activity",
            "book_id": "book-browser",
            "category": "Browser activity",
            "name": "Browser activity (Chrome)",
            "description": "Open an initial URL in a new Google Chrome tab and navigate to a follow-up URL.",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "roles": [{"id": "browser", "label": "Browser phone", "capabilities": ["android", "network"]}],
            "steps": [
                {
                    "id": "visit_1", "kind": "action", "role_id": "browser",
                    "app_id": "google_chrome", "action_id": "visit_url_new_tab", "label": "Open initial URL",
                    "x": 0, "y": 0,
                    "inputs": {"url_string": "{{bp_in.url}}"},
                    "assertions": {"check": "manual", "target": "", "expected": "Google Chrome opens the initial URL in a new tab."},
                },
                {
                    "id": "visit_2", "kind": "action", "role_id": "browser",
                    "app_id": "google_chrome", "action_id": "visit_url", "label": "Visit follow-up URL",
                    "x": 240, "y": 0,
                    "inputs": {"url_string": "{{bp_in.second_url}}", "tab_index": "1"},
                    "assertions": {"check": "manual", "target": "", "expected": "Google Chrome navigates tab 1 to the follow-up URL."},
                },
            ],
            "edges": [{"id": "be-1", "from": "visit_1", "to": "visit_2", "condition": "on_success"}],
            "exposed_params": [
                {
                    "name": "url", "label": "URL", "kind": "url", "required": True,
                    "default": "https://example.org", "placeholder": "https://example.org",
                    "description": "Initial destination opened in a new Chrome tab.",
                    "bindings": [{"step_id": "visit_1", "target": "inputs", "field": "url_string"}],
                },
                {
                    "name": "second_url", "label": "Follow-up URL", "kind": "url", "required": True,
                    "default": "https://example.com", "placeholder": "https://example.com",
                    "description": "Follow-up destination loaded into tab 1.",
                    "bindings": [{"step_id": "visit_2", "target": "inputs", "field": "url_string"}],
                },
            ],
            "exposed_outputs": [],
        })

    if _has_actions("google_maps", "search_place", "start_route") and not _has_actions("google_maps", "calculate_route"):
        specs.append({
            "id": "bp-builtin-maps-route",
            "book_id": "book-location",
            "category": "Location and navigation",
            "name": "Google Maps search and route",
            "description": "Search a destination and start a simulated route in Google Maps.",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "prerequisites": ["Requires Google Maps integration version matching installed APK (or explicit exploratory override)."],
            "roles": [{"id": "navigator", "label": "Navigation phone", "capabilities": ["android", "location"]}],
            "steps": [
                {
                    "id": "search_dest", "kind": "action", "role_id": "navigator",
                    "app_id": "google_maps", "action_id": "search_place", "label": "Search place",
                    "x": 0, "y": 0,
                    "inputs": {"search_string": "{{bp_in.destination}}"},
                },
                {
                    "id": "start_rte", "kind": "action", "role_id": "navigator",
                    "app_id": "google_maps", "action_id": "start_route", "label": "Start route",
                    "x": 240, "y": 0,
                    "inputs": {
                        "from_query": "{{bp_in.origin}}",
                        "to_query": "{{bp_in.destination}}",
                        "transport_type": "CAR",
                        "speed": "1",
                    },
                },
            ],
            "edges": [{"id": "be-1", "from": "search_dest", "to": "start_rte", "condition": "on_success"}],
            "exposed_params": [
                {
                    "name": "origin", "label": "Origin", "kind": "text", "required": True,
                    "default": "Amsterdam Centraal", "placeholder": "Start address or place",
                    "bindings": [{"step_id": "start_rte", "target": "inputs", "field": "from_query"}],
                },
                {
                    "name": "destination", "label": "Destination", "kind": "text", "required": True,
                    "default": "Enderby", "placeholder": "Destination address or place",
                    "bindings": [
                        {"step_id": "search_dest", "target": "inputs", "field": "search_string"},
                        {"step_id": "start_rte", "target": "inputs", "field": "to_query"},
                    ],
                },
            ],
            "exposed_outputs": [],
        })

    if "discord" not in defs and _has_actions("whatsapp", "send_message", "is_message_marked_sent"):
        specs.append({
            "id": "bp-builtin-message-lifecycle",
            "book_id": "book-multi-device",
            "category": "Multi-device communication",
            "name": "WhatsApp message send and check",
            "description": "Send a synthetic WhatsApp message and verify the sent-state indicator on the active screen.",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "roles": [{"id": "sender", "label": "Sender phone", "capabilities": ["android"]}],
            "steps": [
                {
                    "id": "send_msg", "kind": "action", "role_id": "sender",
                    "app_id": "whatsapp", "action_id": "send_message", "label": "Send message",
                    "x": 0, "y": 0,
                    "inputs": {"conversation": "{{bp_in.recipient}}", "message_text": "{{bp_in.message_text}}"},
                },
                {
                    "id": "check_sent", "kind": "action", "role_id": "sender",
                    "app_id": "whatsapp", "action_id": "is_message_marked_sent", "label": "Confirm sent state",
                    "x": 240, "y": 0,
                    "inputs": {"message_text": "{{bp_in.message_text}}"},
                },
            ],
            "edges": [{"id": "be-1", "from": "send_msg", "to": "check_sent", "condition": "on_success"}],
            "exposed_params": [
                {
                    "name": "recipient", "label": "Recipient", "kind": "text", "required": True,
                    "default": "Test Contact", "placeholder": "Recipient conversation name",
                    "bindings": [{"step_id": "send_msg", "target": "inputs", "field": "conversation"}],
                },
                {
                    "name": "message_text", "label": "Message text", "kind": "multiline", "required": True,
                    "default": "Synthetic validation check", "placeholder": "Synthetic message body",
                    "bindings": [
                        {"step_id": "send_msg", "target": "inputs", "field": "message_text"},
                        {"step_id": "check_sent", "target": "inputs", "field": "message_text"},
                    ],
                },
            ],
            "exposed_outputs": [{"name": "sent_ok", "label": "Marked sent", "step_id": "check_sent", "type": "boolean", "return_type": "bool"}],
        })

    if _has_actions("settings", "get_brightness", "set_brightness"):
        specs.append({
            "id": "bp-builtin-device-settings",
            "book_id": "book-validation",
            "category": "Forensic validation experiments",
            "name": "Display brightness check and set",
            "description": "Read the current screen brightness and apply a target brightness level.",
            "version": "1.0",
            "author": "PUMA Research",
            "builtin": True,
            "roles": [{"id": "phone", "label": "Target phone", "capabilities": ["android"]}],
            "steps": [
                {
                    "id": "read_pct", "kind": "action", "role_id": "phone",
                    "app_id": "settings", "action_id": "get_brightness", "label": "Read brightness",
                    "x": 0, "y": 0, "inputs": {},
                },
                {
                    "id": "set_pct", "kind": "action", "role_id": "phone",
                    "app_id": "settings", "action_id": "set_brightness", "label": "Set brightness",
                    "x": 240, "y": 0, "inputs": {"percentage": "{{bp_in.percentage}}"},
                },
            ],
            "edges": [{"id": "be-1", "from": "read_pct", "to": "set_pct", "condition": "on_success"}],
            "exposed_params": [
                {
                    "name": "percentage", "label": "Target brightness (%)", "kind": "integer", "required": True,
                    "default": "50", "placeholder": "50",
                    "bindings": [{"step_id": "set_pct", "target": "inputs", "field": "percentage"}],
                },
            ],
            "exposed_outputs": [
                {"name": "measured_brightness", "label": "Initial brightness", "step_id": "read_pct", "type": "integer", "return_type": "int"},
            ],
        })

    return specs


_BUILTIN_SEEDED_CACHE: dict[str, tuple[tuple[int, int], tuple]] = {}


def clear_builtin_seed_cache() -> None:
    """Clear the process-local built-in blueprint seeding cache."""
    _BUILTIN_SEEDED_CACHE.clear()


def ensure_builtin_books_and_blueprints() -> None:
    """Idempotently seed standard Blueprint Books and verified demonstration blueprints."""
    import migrations

    db_file = wb.DATA / "workbench.sqlite3"
    cat_key = action_catalog.catalog_cache_key(wb.RESEARCH)
    if db_file.is_file():
        st = db_file.stat()
        if _BUILTIN_SEEDED_CACHE.get(str(db_file)) == ((st.st_ino, st.st_ctime_ns), cat_key):
            return

    ts = wb.now()
    defs = action_catalog.definitions(wb.RESEARCH)
    state_models = action_catalog.app_state_models(wb.RESEARCH)
    with wb.transaction() as db:
        has_tbl = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='blueprint_books'"
        ).fetchone()
        if not has_tbl:
            migrations.apply_migrations(db)
        for book in BUILTIN_BOOKS:
            bk_icons = json.dumps(normalize_icons(book.get("icons"), default_icon="book"))
            db.execute(
                """INSERT OR IGNORE INTO blueprint_books(id, name, category, description, parent_book_id, icons, sort_order, created_at, updated_at)
                   VALUES (?, ?, ?, ?, '', ?, ?, ?, ?)""",
                (book["id"], book["name"], book["category"], book["description"], bk_icons, book["sort_order"], ts, ts),
            )
            db.execute(
                """UPDATE blueprint_books SET icons = ? WHERE id = ? AND (icons IS NULL OR icons = '' OR icons = '[]')""",
                (bk_icons, book["id"]),
            )
        for raw_spec in _builtin_blueprint_specs():
            if any(
                not any(a["id"] == step.get("action_id") for a in defs.get(step.get("app_id"), {}).get("actions", []))
                for step in raw_spec["steps"]
            ):
                continue
            exists = db.execute("SELECT 1 FROM blueprints WHERE id = ?", (raw_spec["id"],)).fetchone()
            if exists:
                continue
            bp = normalize_blueprint(raw_spec, defs=defs, state_models=state_models)
            bp["change_history"] = [{"revision": 1, "version": bp["version"], "saved_at": ts, "note": "Initial built-in specification"}]
            payload = json.dumps(bp, ensure_ascii=False)
            db.execute(
                """INSERT INTO blueprints(id, book_id, name, version, revision, content_hash, description, author, body, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (bp["id"], bp["book_id"], bp["name"], bp["version"], bp["revision"], bp["content_hash"],
                 bp["description"], bp["author"], payload, ts, ts),
            )
            db.execute(
                """INSERT INTO blueprint_revisions(blueprint_id, revision, version, content_hash, body, saved_at, change_note)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (bp["id"], bp["revision"], bp["version"], bp["content_hash"], payload, ts, "Initial built-in specification"),
            )
    if db_file.is_file():
        st = db_file.stat()
        _BUILTIN_SEEDED_CACHE[str(db_file)] = ((st.st_ino, st.st_ctime_ns), cat_key)


def list_books_and_blueprints(*, search: str = "", book_id: str = "", category: str = "") -> dict[str, Any]:
    """Return all Blueprint Books and matching library blueprints."""
    ensure_builtin_books_and_blueprints()
    with wb.transaction() as db:
        raw_books = [dict(r) for r in db.execute("SELECT * FROM blueprint_books ORDER BY sort_order ASC, name ASC").fetchall()]
        rows = db.execute("SELECT id, book_id, name, version, revision, content_hash, description, author, body, created_at, updated_at FROM blueprints ORDER BY name ASC").fetchall()

    bp_counts: dict[str, int] = {}
    subbook_counts: dict[str, int] = {}
    for r in rows:
        bid = str(r["book_id"] or "")
        bp_counts[bid] = bp_counts.get(bid, 0) + 1
    for b in raw_books:
        pid = str(b.get("parent_book_id") or "")
        if pid:
            subbook_counts[pid] = subbook_counts.get(pid, 0) + 1

    books: list[dict[str, Any]] = []
    for b in raw_books:
        icons = normalize_icons(b.get("icons"), default_icon="book")
        books.append({
            **b,
            "parent_book_id": str(b.get("parent_book_id") or ""),
            "icons": icons,
            "blueprint_count": bp_counts.get(b["id"], 0),
            "subbook_count": subbook_counts.get(b["id"], 0),
        })

    q = search.strip().lower()
    items: list[dict[str, Any]] = []
    for r in rows:
        bp = json.loads(r["body"])
        if book_id and bp.get("book_id") != book_id:
            continue
        if category and bp.get("category") != category:
            continue
        if q:
            hay = " ".join([
                bp.get("name", ""),
                bp.get("description", ""),
                bp.get("category", ""),
                " ".join(s.get("label", "") + " " + s.get("app_id", "") for s in bp.get("steps", [])),
            ]).lower()
            if q not in hay:
                continue
        bp_summary = {
            **bp,
            "icons": normalize_icons(bp.get("icons"), fallback_icons=suggest_blueprint_icons(bp.get("steps") or [])),
            "step_count": len(bp.get("steps", [])),
            "role_count": len(bp.get("roles", [])),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        }
        items.append(bp_summary)
    return {"books": books, "blueprints": items}


def _book_would_cycle(db, book_id: str, target_parent_id: str) -> bool:
    cur = target_parent_id.strip()
    seen: set[str] = {book_id}
    while cur:
        if cur in seen:
            return True
        seen.add(cur)
        row = db.execute("SELECT parent_book_id FROM blueprint_books WHERE id = ?", (cur,)).fetchone()
        if not row:
            break
        cur = str(row["parent_book_id"] or "")
    return False


def save_book(raw: dict[str, Any]) -> dict[str, Any]:
    """Create or update a Factorio-style Blueprint Book (supports nested books and custom 1..4 icons)."""
    ensure_builtin_books_and_blueprints()
    if not isinstance(raw, dict):
        raise ValueError("Book payload must be an object.")
    farm_domain.reject_secrets(raw)
    name = str(raw.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Blueprint book name is required.")
    book_id = str(raw.get("id") or f"book-{uuid.uuid4().hex[:8]}").strip()
    parent_book_id = str(raw.get("parent_book_id") or "").strip()
    desc = str(raw.get("description") or "").strip()[:300]
    icons = normalize_icons(raw.get("icons"), default_icon="book")
    sort_order = int(raw.get("sort_order") if raw.get("sort_order") is not None else 95)
    ts = wb.now()

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if parent_book_id:
            p_row = db.execute("SELECT id FROM blueprint_books WHERE id = ?", (parent_book_id,)).fetchone()
            if not p_row:
                raise LookupError(f"Parent book '{parent_book_id}' not found.")
            if _book_would_cycle(db, book_id, parent_book_id):
                raise ValueError("Cannot move a blueprint book inside itself or one of its nested books.")
        existing = db.execute("SELECT created_at, sort_order FROM blueprint_books WHERE id = ?", (book_id,)).fetchone()
        created_at = existing["created_at"] if existing else ts
        if existing and raw.get("sort_order") is None:
            sort_order = existing["sort_order"]
        db.execute(
            """INSERT INTO blueprint_books(id, name, category, description, parent_book_id, icons, sort_order, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 name=excluded.name, category=excluded.category, description=excluded.description,
                 parent_book_id=excluded.parent_book_id, icons=excluded.icons, sort_order=excluded.sort_order,
                 updated_at=excluded.updated_at""",
            (book_id, name, name, desc, parent_book_id, json.dumps(icons), sort_order, created_at, ts),
        )
    lib = list_books_and_blueprints()
    return next(b for b in lib["books"] if b["id"] == book_id)


def move_book(book_id: str, parent_book_id: str = "") -> dict[str, Any]:
    """Move an existing Blueprint Book into another book or back to the main library without duplicating."""
    ensure_builtin_books_and_blueprints()
    bid = str(book_id or "").strip()
    pid = str(parent_book_id or "").strip()
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM blueprint_books WHERE id = ?", (bid,)).fetchone()
        if not row:
            raise LookupError("Blueprint book not found.")
        if pid:
            p_row = db.execute("SELECT id FROM blueprint_books WHERE id = ?", (pid,)).fetchone()
            if not p_row:
                raise LookupError("Target blueprint book not found.")
            if _book_would_cycle(db, bid, pid):
                raise ValueError("Cannot place a blueprint book inside itself or its nested child books.")
        db.execute("UPDATE blueprint_books SET parent_book_id = ?, updated_at = ? WHERE id = ?", (pid, ts, bid))
    lib = list_books_and_blueprints()
    return next(b for b in lib["books"] if b["id"] == bid)


def delete_book(book_id: str, *, mode: str = "move_children") -> dict[str, Any]:
    """Explicitly delete a Blueprint Book, preserving pinned scenario instances cleanly."""
    ensure_builtin_books_and_blueprints()
    bid = str(book_id or "").strip()
    if mode not in {"move_children", "delete_contents"}:
        mode = "move_children"
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM blueprint_books WHERE id = ?", (bid,)).fetchone()
        if not row:
            raise LookupError("Blueprint book not found.")
        parent_id = str(row["parent_book_id"] or "")
        parent_cat = "Main library"
        if parent_id:
            pr = db.execute("SELECT name FROM blueprint_books WHERE id = ?", (parent_id,)).fetchone()
            parent_cat = pr["name"] if pr else "Main library"
        if mode == "delete_contents":
            # Collect descendant books recursively inside this book
            to_del = [bid]
            idx = 0
            while idx < len(to_del):
                cur_id = to_del[idx]
                idx += 1
                for cr in db.execute("SELECT id FROM blueprint_books WHERE parent_book_id = ?", (cur_id,)).fetchall():
                    to_del.append(cr["id"])
            for target_bid in to_del:
                for bpr in db.execute("SELECT id FROM blueprints WHERE book_id = ?", (target_bid,)).fetchall():
                    db.execute("DELETE FROM blueprint_revisions WHERE blueprint_id = ?", (bpr["id"],))
                db.execute("DELETE FROM blueprints WHERE book_id = ?", (target_bid,))
                db.execute("DELETE FROM blueprint_books WHERE id = ?", (target_bid,))
        else:
            db.execute("UPDATE blueprint_books SET parent_book_id = ?, updated_at = ? WHERE parent_book_id = ?", (parent_id, ts, bid))
            for bpr in db.execute("SELECT id, body FROM blueprints WHERE book_id = ?", (bid,)).fetchall():
                bp_body = json.loads(bpr["body"])
                bp_body["book_id"] = parent_id
                bp_body["category"] = parent_cat
                db.execute(
                    "UPDATE blueprints SET book_id = ?, body = ?, updated_at = ? WHERE id = ?",
                    (parent_id, json.dumps(bp_body, ensure_ascii=False), ts, bpr["id"]),
                )
            db.execute("DELETE FROM blueprint_books WHERE id = ?", (bid,))
    return {"ok": True, "deleted_book_id": bid, "mode": mode}


def move_blueprint(bp_id: str, book_id: str = "") -> dict[str, Any]:
    """Move a blueprint in place between the library root and books without duplicating or altering behaviour."""
    ensure_builtin_books_and_blueprints()
    bid = str(book_id or "").strip()
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM blueprints WHERE id = ?", (bp_id,)).fetchone()
        if not row:
            raise LookupError("Blueprint not found.")
        if bid:
            b_row = db.execute("SELECT id, name FROM blueprint_books WHERE id = ?", (bid,)).fetchone()
            if not b_row:
                raise LookupError("Target blueprint book not found.")
            cat = b_row["name"]
        else:
            cat = "Main library"
        bp_body = json.loads(row["body"])
        bp_body["book_id"] = bid
        bp_body["category"] = cat
        bp_body["updated_at"] = ts
        db.execute(
            "UPDATE blueprints SET book_id = ?, body = ?, updated_at = ? WHERE id = ?",
            (bid, json.dumps(bp_body, ensure_ascii=False), ts, bp_id),
        )
    return get_blueprint(bp_id)


def update_blueprint_metadata(
    bp_id: str,
    *,
    name: str | None = None,
    description: str | None = None,
    icons: list[str] | None = None,
) -> dict[str, Any]:
    """Update visual library identifiers (name, description, icons) without modifying experimental logic or version."""
    ensure_builtin_books_and_blueprints()
    if name is not None or description is not None or icons is not None:
        farm_domain.reject_secrets({"name": name, "description": description, "icons": icons})
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM blueprints WHERE id = ?", (bp_id,)).fetchone()
        if not row:
            raise LookupError("Blueprint not found.")
        bp_body = json.loads(row["body"])
        if name is not None:
            clean_name = str(name).strip()[:100]
            if not clean_name:
                raise ValueError("Blueprint name is required.")
            bp_body["name"] = clean_name
        if description is not None:
            bp_body["description"] = str(description).strip()[:500]
        if icons is not None:
            bp_body["icons"] = normalize_icons(icons, fallback_icons=suggest_blueprint_icons(bp_body.get("steps") or []))
        bp_body["updated_at"] = ts
        db.execute(
            "UPDATE blueprints SET name = ?, description = ?, body = ?, updated_at = ? WHERE id = ?",
            (bp_body["name"], bp_body.get("description", ""), json.dumps(bp_body, ensure_ascii=False), ts, bp_id),
        )
    return get_blueprint(bp_id)


def get_blueprint(bp_id: str, revision: int = 0) -> dict[str, Any]:
    """Fetch a blueprint specification (latest or specific historical revision) plus its revision log."""
    ensure_builtin_books_and_blueprints()
    with wb.transaction() as db:
        if revision:
            rev_row = db.execute(
                "SELECT * FROM blueprint_revisions WHERE blueprint_id = ? AND revision = ?",
                (bp_id, int(revision)),
            ).fetchone()
            if not rev_row:
                raise LookupError(f"Blueprint '{bp_id}' revision {revision} not found.")
            bp = json.loads(rev_row["body"])
        else:
            row = db.execute("SELECT * FROM blueprints WHERE id = ?", (bp_id,)).fetchone()
            if not row:
                raise LookupError(f"Blueprint '{bp_id}' not found.")
            bp = json.loads(row["body"])
        revs = [
            {
                "revision": rr["revision"],
                "version": rr["version"],
                "content_hash": rr["content_hash"],
                "saved_at": rr["saved_at"],
                "change_note": rr["change_note"],
            }
            for rr in db.execute(
                "SELECT revision, version, content_hash, saved_at, change_note FROM blueprint_revisions WHERE blueprint_id = ? ORDER BY revision DESC",
                (bp_id,),
            ).fetchall()
        ]
    bp["revisions"] = revs
    return bp


def save_blueprint(raw: dict[str, Any], *, bump: str = "minor", change_note: str = "") -> dict[str, Any]:
    """Create or save a new immutable revision of a library blueprint."""
    ensure_builtin_books_and_blueprints()
    val = validate_blueprint(raw)
    if not val["valid"]:
        raise ValueError("; ".join(val["errors"]))
    bp = val["blueprint"]
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        book_row = db.execute("SELECT id, category FROM blueprint_books WHERE id = ?", (bp["book_id"],)).fetchone()
        if not book_row and raw.get("new_book_name"):
            bname = str(raw["new_book_name"]).strip()[:60]
            bp["book_id"] = f"book-{uuid.uuid4().hex[:8]}"
            bp["category"] = bname
            db.execute(
                "INSERT INTO blueprint_books(id, name, category, description, sort_order, created_at, updated_at) VALUES (?, ?, ?, ?, 90, ?, ?)",
                (bp["book_id"], bname, bname, "", ts, ts),
            )
        elif book_row:
            bp["category"] = book_row["category"]

        existing = db.execute("SELECT revision, version, created_at, body FROM blueprints WHERE id = ?", (bp["id"],)).fetchone()
        if existing:
            prev_bp = json.loads(existing["body"])
            rev = int(existing["revision"]) + 1
            ver = str(raw.get("version") or "").strip()
            if not ver or ver == existing["version"]:
                ver = _bump_semver(existing["version"], bump if bump in {"major", "minor"} else "minor")
            created_at = existing["created_at"]
            history = list(prev_bp.get("change_history") or [])
        else:
            rev = 1
            ver = str(raw.get("version") or "1.0").strip() or "1.0"
            created_at = ts
            history = []

        note = str(change_note or raw.get("change_note") or ("Updated blueprint" if existing else "Created blueprint")).strip()[:200]
        bp["revision"] = rev
        bp["version"] = ver
        bp["created_at"] = created_at
        bp["updated_at"] = ts
        history.append({"revision": rev, "version": ver, "saved_at": ts, "note": note})
        bp["change_history"] = history
        bp["content_hash"] = compute_content_hash(bp)
        payload = json.dumps(bp, ensure_ascii=False)
        db.execute(
            """INSERT INTO blueprints(id, book_id, name, version, revision, content_hash, description, author, body, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 book_id=excluded.book_id, name=excluded.name, version=excluded.version,
                 revision=excluded.revision, content_hash=excluded.content_hash,
                 description=excluded.description, author=excluded.author,
                 body=excluded.body, updated_at=excluded.updated_at""",
            (bp["id"], bp["book_id"], bp["name"], bp["version"], bp["revision"], bp["content_hash"],
             bp["description"], bp["author"], payload, created_at, ts),
        )
        db.execute(
            """INSERT OR REPLACE INTO blueprint_revisions(blueprint_id, revision, version, content_hash, body, saved_at, change_note)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (bp["id"], bp["revision"], bp["version"], bp["content_hash"], payload, ts, note),
        )
    return get_blueprint(bp["id"])


def duplicate_blueprint(bp_id: str, new_name: str = "") -> dict[str, Any]:
    """Create an independent library duplicate starting cleanly at version 1.0."""
    src = get_blueprint(bp_id)
    dup = copy.deepcopy(src)
    dup["id"] = f"bp-{uuid.uuid4().hex[:12]}"
    dup["name"] = (new_name.strip() or f"{src['name']} (Copy)")[:100]
    dup["version"] = "1.0"
    dup["revision"] = 1
    dup["builtin"] = False
    dup["change_history"] = []
    return save_blueprint(dup, bump="none", change_note=f"Duplicated from {src['name']} v{src['version']}")


def delete_blueprint(bp_id: str) -> None:
    with wb.transaction() as db:
        row = db.execute("SELECT body FROM blueprints WHERE id = ?", (bp_id,)).fetchone()
        if not row:
            raise LookupError("Blueprint not found.")
        db.execute("DELETE FROM blueprints WHERE id = ?", (bp_id,))
        db.execute("DELETE FROM blueprint_revisions WHERE blueprint_id = ?", (bp_id,))


def extract_blueprint_from_scenario(
    scenario: dict[str, Any],
    *,
    selected_node_ids: list[str] | None = None,
    name: str = "",
    book_id: str = "",
    description: str = "",
    icons: list[str] | None = None,
    version: str = "1.0",
    author: str = "operator",
    role_names: dict[str, str] | None = None,
    exposed_field_keys: list[str] | None = None,
    exposed_output_node_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Extract a reusable, device-abstracted blueprint from a selected subgraph or full scenario."""
    import scenario_engine

    scn = scenario_engine.normalize_scenario(scenario)
    all_nodes = scn.get("nodes") or []
    if not all_nodes:
        raise ValueError("Canvas has no actions to save as a blueprint.")

    sel_set = set(selected_node_ids or [])
    chosen_nodes = [n for n in all_nodes if (not sel_set or n["id"] in sel_set)]
    if not chosen_nodes:
        raise ValueError("Select at least one action box to save as a blueprint.")
    chosen_ids = {n["id"] for n in chosen_nodes}
    chosen_edges = [e for e in (scn.get("edges") or []) if e["from"] in chosen_ids and e["to"] in chosen_ids]
    _, top_cycle = scenario_engine._topological_waves(chosen_nodes, chosen_edges)
    if top_cycle:
        raise ValueError("Selected actions contain a cycle and cannot be saved as a blueprint.")

    if any(n.get("kind") == "blueprint" for n in chosen_nodes):
        expanded_sub = scenario_engine.expand_scenario_blueprints({
            **scn,
            "nodes": copy.deepcopy(chosen_nodes),
            "edges": copy.deepcopy(chosen_edges),
        })
        chosen_nodes = expanded_sub["nodes"]
        chosen_edges = expanded_sub["edges"]
        if not chosen_nodes:
            raise ValueError("Selected blueprint instances contain no executable actions.")

    waves, cycle = scenario_engine._topological_waves(chosen_nodes, chosen_edges)
    if cycle:
        raise ValueError("Selected actions contain a cycle and cannot be saved as a blueprint.")

    defs = action_catalog.definitions(wb.RESEARCH)
    devs = {d["id"]: d for d in wb.devices()}
    ordered_ids = [nid for w in waves for nid in w]
    node_map = {n["id"]: n for n in chosen_nodes}

    # Map distinct concrete device IDs in the subgraph to clean abstract role IDs.
    dev_to_role: dict[str, str] = {}
    role_counter = 0
    for nid in ordered_ids:
        n = node_map[nid]
        for did in filter(None, [n.get("device_id"), n.get("target_device_id")]):
            if did not in dev_to_role:
                role_counter += 1
                if role_names and did in role_names and role_names[did].strip():
                    cand = re.sub(r"[^a-zA-Z0-9_]", "_", role_names[did].strip().lower())
                elif n.get("target_device_id") == did:
                    cand = "recipient" if "recipient" not in dev_to_role.values() else f"device_{role_counter}"
                elif n.get("target_device_id") and n.get("device_id") == did:
                    cand = "sender" if "sender" not in dev_to_role.values() else f"device_{role_counter}"
                elif n.get("app_id") in {"firefox", "google_chrome", "duckduckgo", "opera"} and "browser" not in dev_to_role.values():
                    cand = "browser"
                else:
                    cand = f"phone_{role_counter}"
                while cand in dev_to_role.values():
                    cand = f"{cand}_{role_counter}"
                dev_to_role[did] = cand

    def _role_for(did: str) -> str:
        return dev_to_role.get(did) or "phone_1"

    # Normalize layout origin relative to top-left of selection
    min_x = min(float(node_map[nid].get("x") or 0) for nid in ordered_ids)
    min_y = min(float(node_map[nid].get("y") or 0) for nid in ordered_ids)
    nid_to_sid = {nid: f"s{idx}" for idx, nid in enumerate(ordered_ids, 1)}

    exposed_set = set(exposed_field_keys) if exposed_field_keys is not None else None
    exposed_params: list[dict[str, Any]] = []
    param_by_name: dict[str, dict[str, Any]] = {}
    extraction_warnings: list[str] = []
    steps: list[dict[str, Any]] = []

    def _register_param(
        pname: str,
        label: str,
        kind: str,
        default: str,
        step_id: str,
        field_name: str,
        *,
        picker: dict | None = None,
        required: bool = True,
        step_index: int = 1,
        step_label: str = "",
        app_id: str = "",
        app_name: str = "",
        action_id: str = "",
        scope_label: str = "",
        choices: list[dict[str, Any]] | None = None,
        minimum: int | float | None = None,
        maximum: int | float | None = None,
        unit: str = "",
        help_text: str = "",
        placeholder: str = "",
    ) -> str:
        base = re.sub(r"[^a-zA-Z0-9_]", "_", pname.lower()).strip("_") or "param"
        key = base
        idx = 2
        while key in param_by_name and (param_by_name[key]["kind"] != kind or any(b["step_id"] == step_id and b["field"] == field_name for b in param_by_name[key]["bindings"])):
            key = f"{base}_{idx}"
            idx += 1
        norm_choices = [
            {"value": str(c["value"]), "label": str(c.get("label") or c["value"])}
            for c in (choices or [])
            if isinstance(c, dict) and c.get("value") is not None and str(c["value"]) != ""
        ]
        if key not in param_by_name:
            entry: dict[str, Any] = {
                "name": key,
                "label": label,
                "kind": kind,
                "required": required,
                "default": default,
                "placeholder": placeholder or f"Enter {label.lower()}",
                "step_index": step_index,
                "step_label": step_label,
                "app_id": app_id,
                "app_name": app_name,
                "action_id": action_id,
                "field_name": field_name,
                "scope_label": scope_label,
                "bindings": [],
                "picker": picker,
            }
            if norm_choices:
                entry["choices"] = copy.deepcopy(norm_choices)
            if minimum is not None:
                entry["minimum"] = minimum
            if maximum is not None:
                entry["maximum"] = maximum
            if unit:
                entry["unit"] = unit
            if help_text:
                entry["help"] = help_text
            param_by_name[key] = entry
            exposed_params.append(entry)
        binding_entry: dict[str, Any] = {
            "step_id": step_id,
            "target": "inputs",
            "field": field_name,
            "step_index": step_index,
            "step_label": step_label,
            "app_id": app_id,
            "app_name": app_name,
            "action_id": action_id,
            "field_name": field_name,
            "scope_label": scope_label,
        }
        if norm_choices:
            binding_entry["choices"] = copy.deepcopy(norm_choices)
        if minimum is not None:
            binding_entry["minimum"] = minimum
        if maximum is not None:
            binding_entry["maximum"] = maximum
        if unit:
            binding_entry["unit"] = unit
        if help_text:
            binding_entry["help"] = help_text
        param_by_name[key]["bindings"].append(binding_entry)
        return key

    for step_idx, nid in enumerate(ordered_ids, 1):
        n = node_map[nid]
        sid = nid_to_sid[nid]
        app_id = str(n.get("app_id") or "")
        app_def = defs.get(app_id) or {}
        app_name = str(app_def.get("name") or app_id or "App")
        action_id = str(n.get("action_id") or "")
        step_label = str(n.get("label") or action_id or "Action")
        scope_label = f"Step {step_idx} · {app_name} · {step_label}"
        act_def = next((a for a in app_def.get("actions", []) if a["id"] == action_id), None)
        fmap = {f["name"]: f for f in (act_def or {}).get("fields", [])}

        new_inputs: dict[str, str] = {}
        for fn, raw_v in (n.get("inputs") or {}).items():
            val_str = str(raw_v)
            # Rewrite internal node references -> step references; external node references -> exposed blueprint input
            rewritten = val_str
            external_ref = False
            external_tokens: list[str] = []
            for tok in action_catalog.extract_template_vars(val_str):
                nm = _NODE_OUT_PATTERN.match(tok)
                if not nm:
                    continue
                src_nid, subf = nm.group(1), nm.group(2)
                if src_nid in nid_to_sid:
                    repl = f"step.{nid_to_sid[src_nid]}.output" + (f".{subf}" if subf else "")
                    rewritten = rewritten.replace(f"{{{{{tok}}}}}", f"{{{{{repl}}}}}")
                else:
                    external_ref = True
                    external_tokens.append(f"{{{{{tok}}}}}")

            fld_meta = fmap.get(fn, {})
            pm = fld_meta.get("presentation") or {}
            fkey = f"{nid}:{fn}"
            internal_magic = "{{step." in rewritten
            should_expose = external_ref or (
                not internal_magic
                and ((exposed_set is not None and fkey in exposed_set) or (exposed_set is None and fld_meta.get("required") and "{{" not in rewritten))
            )
            if should_expose:
                raw_choices = fld_meta.get("choices") or pm.get("choices") or None
                fld_min = fld_meta.get("minimum") if fld_meta.get("minimum") is not None else pm.get("minimum")
                fld_max = fld_meta.get("maximum") if fld_meta.get("maximum") is not None else pm.get("maximum")
                fld_unit = str(pm.get("unit") or fld_meta.get("unit") or "")
                fld_help = str(pm.get("help") or fld_meta.get("help") or "")
                pname = _register_param(
                    fn if len(ordered_ids) == 1 else f"{sid}_{fn}",
                    pm.get("display_name") or fld_meta.get("label") or fn.replace("_", " ").capitalize(),
                    fld_meta.get("kind", "text"),
                    "" if external_ref else rewritten,
                    sid,
                    fn,
                    picker=pm.get("picker"),
                    required=bool(fld_meta.get("required", True)),
                    step_index=step_idx,
                    step_label=step_label,
                    app_id=app_id,
                    app_name=app_name,
                    action_id=action_id,
                    scope_label=scope_label,
                    choices=raw_choices,
                    minimum=fld_min,
                    maximum=fld_max,
                    unit=fld_unit,
                    help_text=fld_help,
                    placeholder=str(pm.get("placeholder") or ""),
                )
                if external_ref:
                    refs_txt = ", ".join(external_tokens)
                    extraction_warnings.append(
                        f"Step '{step_label}' input '{fn}' referenced external node output {refs_txt}; converted to exposed blueprint parameter '{{{{bp_in.{pname}}}}}'."
                    )
                new_inputs[fn] = f"{{{{bp_in.{pname}}}}}"
            else:
                new_inputs[fn] = rewritten

        def _rewrite_internal_tokens(raw_txt: Any, context_label: str) -> Any:
            if raw_txt is None or not isinstance(raw_txt, str) or "{{" not in raw_txt:
                return raw_txt
            rewr = raw_txt
            for tok in action_catalog.extract_template_vars(raw_txt):
                nm = _NODE_OUT_PATTERN.match(tok)
                if not nm:
                    continue
                src_nid, subf = nm.group(1), nm.group(2)
                if src_nid in nid_to_sid:
                    repl = f"step.{nid_to_sid[src_nid]}.output" + (f".{subf}" if subf else "")
                    rewr = rewr.replace(f"{{{{{tok}}}}}", f"{{{{{repl}}}}}")
                else:
                    extraction_warnings.append(
                        f"Step '{step_label}' {context_label} references external node output '{{{{{tok}}}}}' outside the extracted blueprint."
                    )
            return rewr

        # Strip writes_authorized so blueprints never carry silent authorisation
        sess = {
            k: _rewrite_internal_tokens(v, f"session input '{k}'")
            for k, v in (n.get("session_inputs") or {}).items()
            if k != "writes_authorized"
        }
        asr_raw = n.get("assertions") if isinstance(n.get("assertions"), dict) else {}
        asr_dict = copy.deepcopy(asr_raw)
        for afn in ("target", "expected"):
            if afn in asr_dict and asr_dict[afn]:
                asr_dict[afn] = _rewrite_internal_tokens(str(asr_dict[afn]), f"assertion '{afn}'")

        rep_raw = n.get("repeat") if isinstance(n.get("repeat"), dict) else {}
        step_entry = {
            "id": sid,
            "kind": n.get("kind", "action"),
            "role_id": _role_for(n.get("device_id", "")),
            "target_role_id": _role_for(n["target_device_id"]) if n.get("target_device_id") else "",
            "app_id": app_id,
            "action_id": action_id,
            "label": step_label,
            "x": round(float(n.get("x") or 0) - min_x),
            "y": round(float(n.get("y") or 0) - min_y),
            "inputs": new_inputs,
            "session_inputs": sess,
            "overrides": list(n.get("overrides") or []),
            "timing": dict(n.get("timing") or {}),
            "preconditions": dict(n.get("preconditions") or {}),
            "assertions": asr_dict,
            "retry": dict(n.get("retry") or {}),
            "repeat": {
                "count": max(1, min(50, int(rep_raw.get("count") or 1))),
                "delay_ms": max(0, int(rep_raw.get("delay_ms") or 0)),
            },
            "on_failure": n.get("on_failure", "stop"),
            "ground_truth": dict(n.get("ground_truth") or {}),
        }
        if isinstance(n.get("blueprint_provenance"), dict) and n["blueprint_provenance"]:
            step_entry["source_provenance"] = copy.deepcopy(n["blueprint_provenance"])
        steps.append(step_entry)

    bp_edges = [
        {
            "id": f"be-{idx}",
            "from": nid_to_sid[e["from"]],
            "to": nid_to_sid[e["to"]],
            "condition": e.get("condition", "always"),
        }
        for idx, e in enumerate(chosen_edges, 1)
    ]

    roles = []
    seen_role_ids: set[str] = set()
    for did, rid in dev_to_role.items():
        dev = devs.get(did) or {}
        seen_role_ids.add(rid)
        roles.append({
            "id": rid,
            "label": (role_names or {}).get(did) or rid.replace("_", " ").capitalize(),
            "description": f"Abstracted from device slot ({dev.get('model') or 'Android device'})",
            "capabilities": ["android"],
        })
    for st in steps:
        for rk in filter(None, [st.get("role_id"), st.get("target_role_id")]):
            if rk not in seen_role_ids:
                seen_role_ids.add(rk)
                roles.append({
                    "id": rk,
                    "label": rk.replace("_", " ").capitalize(),
                    "description": "Abstracted device role",
                    "capabilities": ["android"],
                })

    exposed_outputs = []
    if exposed_output_node_ids:
        for onid in exposed_output_node_ids:
            if onid not in nid_to_sid:
                continue
            sid = nid_to_sid[onid]
            st_obj = next(s for s in steps if s["id"] == sid)
            exposed_outputs.append({
                "name": f"{sid}_output",
                "label": f"{st_obj['label']} output",
                "step_id": sid,
            })

    bp_result = normalize_blueprint({
        "name": name or f"{scn['name']} Blueprint",
        "book_id": book_id,
        "description": description or f"Extracted from {len(steps)} action(s) in '{scn['name']}'.",
        "icons": icons if icons else suggest_blueprint_icons(steps),
        "version": version,
        "author": author,
        "roles": roles,
        "steps": steps,
        "edges": bp_edges,
        "exposed_params": exposed_params,
        "exposed_outputs": exposed_outputs,
    }, defs=defs)
    bp_result["extraction_warnings"] = extraction_warnings
    return bp_result


def compare_blueprint_versions(pinned_bp: dict[str, Any], latest_bp: dict[str, Any]) -> dict[str, Any]:
    """Compare a pinned scenario snapshot against a library blueprint version."""
    p_steps = {s["id"]: s for s in (pinned_bp.get("steps") or [])}
    l_steps = {s["id"]: s for s in (latest_bp.get("steps") or [])}
    p_roles = {r["id"] for r in (pinned_bp.get("roles") or [])}
    l_roles = {r["id"] for r in (latest_bp.get("roles") or [])}
    p_params = {p["name"] for p in (pinned_bp.get("exposed_params") or [])}
    l_params = {p["name"] for p in (latest_bp.get("exposed_params") or [])}
    p_deps = {(d["app_id"], d["action_id"]): d.get("pinned_version", "") for d in (pinned_bp.get("action_dependencies") or [])}
    l_deps = {(d["app_id"], d["action_id"]): d.get("pinned_version", "") for d in (latest_bp.get("action_dependencies") or [])}

    added_steps = [l_steps[k].get("label") or l_steps[k].get("action_id") or k for k in l_steps if k not in p_steps]
    removed_steps = [p_steps[k].get("label") or p_steps[k].get("action_id") or k for k in p_steps if k not in l_steps]
    added_roles = sorted(l_roles - p_roles)
    removed_roles = sorted(p_roles - l_roles)
    added_params = sorted(l_params - p_params)
    removed_params = sorted(p_params - l_params)
    version_changes = [
        {"app_id": k[0], "action_id": k[1], "from": p_deps.get(k, ""), "to": l_deps[k]}
        for k in l_deps if k in p_deps and p_deps[k] != l_deps[k]
    ]
    same_hash = pinned_bp.get("content_hash") == latest_bp.get("content_hash")
    breaking = bool(added_roles or [p for p in (latest_bp.get("exposed_params") or []) if p["name"] in added_params and p.get("required")])
    summary = []
    if added_steps:
        summary.append(f"+{len(added_steps)} step(s): {', '.join(added_steps)}")
    if removed_steps:
        summary.append(f"-{len(removed_steps)} step(s): {', '.join(removed_steps)}")
    if added_params:
        summary.append(f"New parameter(s): {', '.join(added_params)}")
    if not summary and not same_hash:
        summary.append("Updated specification or step configuration.")
    return {
        "has_update": not same_hash,
        "from_version": pinned_bp.get("version", ""),
        "to_version": latest_bp.get("version", ""),
        "pinned_version": pinned_bp.get("version", ""),
        "latest_version": latest_bp.get("version", ""),
        "pinned_revision": int(pinned_bp.get("revision") or 1),
        "latest_revision": int(latest_bp.get("revision") or 1),
        "from_hash": pinned_bp.get("content_hash", ""),
        "to_hash": latest_bp.get("content_hash", ""),
        "pinned_hash": pinned_bp.get("content_hash", ""),
        "latest_hash": latest_bp.get("content_hash", ""),
        "breaking_changes": breaking,
        "summary": summary,
        "added_steps": added_steps,
        "removed_steps": removed_steps,
        "added_roles": added_roles,
        "removed_roles": removed_roles,
        "added_params": added_params,
        "removed_params": removed_params,
        "dependency_version_changes": version_changes,
    }


def export_blueprint_package(bp_id: str, revision: int = 0) -> dict[str, Any]:
    """Export a versioned, portable blueprint JSON document and Factorio-style encoded string."""
    bp = get_blueprint(bp_id, revision=revision)
    clean_bp = copy.deepcopy(bp)
    clean_bp.pop("revisions", None)
    clean_bp["builtin"] = False
    clean_bp["import_status"] = "portable_export"
    _strip_silent_authorisations(clean_bp)
    identity_fields = {"own_display", "own_username", "peer_display", "peer_username", "account_id", "account_login"}
    for step in clean_bp.get("steps", []):
        step["session_inputs"] = {}
        step["inputs"] = {key: val for key, val in (step.get("inputs") or {}).items()
                          if key not in identity_fields | action_catalog.TARGETS}
    for param in clean_bp.get("exposed_params", []):
        if any(binding.get("target") == "session_inputs"
               or binding.get("field") in identity_fields | action_catalog.TARGETS
               for binding in param.get("bindings", [])):
            param["default"] = ""
    package = {
        "format": BLUEPRINT_SCHEMA_VERSION,
        "exported_at": wb.now(),
        "security_notice": "Portable blueprint excludes device serials, credentials, and write authorisations.",
        "blueprint": clean_bp,
    }
    raw_bytes = json.dumps(package, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    encoded = PORTABLE_STRING_PREFIX + base64.urlsafe_b64encode(zlib.compress(raw_bytes, level=9)).decode("ascii")
    return {"package": package, "blueprint_string": encoded}


def decode_blueprint_payload(raw_or_string: dict[str, Any] | str) -> dict[str, Any]:
    """Decode either a JSON object/package or a PUMABP1:... Factorio-inspired portable string."""
    if isinstance(raw_or_string, str):
        txt = raw_or_string.strip()
        if txt.startswith(PORTABLE_STRING_PREFIX):
            b64 = txt[len(PORTABLE_STRING_PREFIX):].strip()
            try:
                max_bytes = 4 * 1024 * 1024
                if len(b64) > max_bytes:
                    raise ValueError("Encoded blueprint exceeds 4 MiB.")
                decoder = zlib.decompressobj()
                raw_json = decoder.decompress(base64.urlsafe_b64decode(b64), max_bytes + 1)
                if len(raw_json) > max_bytes or not decoder.eof or decoder.unused_data:
                    raise ValueError("Blueprint is incomplete or exceeds 4 MiB.")
                obj = json.loads(raw_json)
            except Exception as err:
                raise ValueError(f"Invalid PUMA blueprint string: {err}") from err
        else:
            try:
                obj = json.loads(txt)
            except Exception as err:
                raise ValueError(f"Invalid blueprint JSON: {err}") from err
    elif isinstance(raw_or_string, dict):
        obj = raw_or_string
    else:
        raise ValueError("Expected blueprint JSON object or PUMABP1 string.")

    if isinstance(obj, dict) and "blueprint" in obj and isinstance(obj["blueprint"], dict):
        return obj["blueprint"]
    return obj


def import_blueprint_package(payload: dict[str, Any] | str, *, book_id: str = "") -> dict[str, Any]:
    """Validate and import an external blueprint safely without silently authorising writes or permissions."""
    raw_bp = decode_blueprint_payload(payload.get("payload") if isinstance(payload, dict) and "payload" in payload else payload)
    if not isinstance(raw_bp, dict):
        raise ValueError("Blueprint payload must resolve to an object.")
    farm_domain.reject_secrets(raw_bp)

    # Reject or strip silent authorisations before normalisation
    stripped = _strip_silent_authorisations(raw_bp)
    val = validate_blueprint(raw_bp)
    if not val["valid"]:
        raise ValueError("Imported blueprint failed validation: " + "; ".join(val["errors"]))

    bp = copy.deepcopy(val["blueprint"])
    # Check local integration compatibility
    defs = action_catalog.definitions(wb.RESEARCH)
    compat_warnings = list(val["warnings"])
    for dep in bp.get("action_dependencies", []):
        local_app = defs.get(dep["app_id"])
        if not local_app:
            compat_warnings.append(f"Integration '{dep['app_id']}' is not installed locally.")
        elif dep.get("pinned_version") and local_app.get("version") != dep["pinned_version"]:
            compat_warnings.append(
                f"Integration version mismatch for {dep['app_id']}: blueprint pins {dep['pinned_version']}, local workbench has {local_app.get('version')}."
            )
    if stripped:
        compat_warnings.append("Embedded write authorisation was stripped during import; authorise explicitly on target device profiles.")

    # Assign clean local ID if colliding with built-in, and mark as imported pending review
    with wb.transaction() as db:
        existing = db.execute("SELECT id FROM blueprints WHERE id = ?", (bp["id"],)).fetchone()
    if existing or str(bp["id"]).startswith("bp-builtin-"):
        bp["id"] = f"bp-{uuid.uuid4().hex[:12]}"
    if book_id:
        bp["book_id"] = book_id
    bp["builtin"] = False
    bp["import_status"] = "imported_pending_review"
    saved = save_blueprint(bp, bump="none", change_note="Imported portable blueprint (review required)")
    return {"blueprint": saved, "warnings": compat_warnings, "stripped_authorisations": stripped}


def blueprint_campaign_contract(bp_id: str, revision: int = 0) -> dict[str, Any]:
    """Return the Rank 4 Postman-inspired campaign contract (roles, parameter columns, outputs, pinned hash)."""
    bp = get_blueprint(bp_id, revision=revision)
    return {
        "schema_version": "puma-campaign-contract-v1",
        "blueprint_id": bp["id"],
        "blueprint_name": bp["name"],
        "version": bp["version"],
        "revision": bp["revision"],
        "content_hash": bp["content_hash"],
        "requires_write_authorisation": bp["requires_write_authorisation"],
        "roles": [
            {
                "role_id": r["id"],
                "label": r["label"],
                "capabilities": r.get("capabilities", []),
                "required_apps": r.get("required_apps", []),
            }
            for r in bp.get("roles", [])
        ],
        "parameter_columns": [
            {
                "name": p["name"],
                "label": p["label"],
                "kind": p["kind"],
                "required": p["required"],
                "default": p["default"],
            }
            for p in bp.get("exposed_params", [])
        ],
        "outputs": bp.get("exposed_outputs", []),
        "action_dependencies": bp.get("action_dependencies", []),
        "step_count": len(bp.get("steps", [])),
    }


def expand_blueprint_for_campaign_row(
    bp_id: str,
    *,
    param_values: dict[str, Any],
    role_bindings: dict[str, str],
    trial_index: int = 1,
    seed: int = 1,
    revision: int = 0,
    repetitions: int = 1,
) -> dict[str, Any]:
    """Build a standalone scenario from one blueprint + one campaign data row + phone role bindings."""
    import scenario_engine

    bp = get_blueprint(bp_id, revision=revision)
    bp_snapshot = copy.deepcopy(bp)
    bp_snapshot.pop("revisions", None)
    raw_scn = {
        "id": f"scn-camp-{bp['id'][:8]}-t{trial_index}",
        "name": f"{bp['name']} — Trial {trial_index:03d}",
        "seed": int(seed) + int(trial_index),
        "nodes": [{
            "id": f"bp_trial_{trial_index}",
            "kind": "blueprint",
            "label": bp["name"],
            "x": 160,
            "y": 160,
            "blueprint": {
                "blueprint_id": bp["id"],
                "name": bp["name"],
                "version": bp["version"],
                "revision": bp["revision"],
                "content_hash": bp["content_hash"],
                "instance_mode": "linked",
                "expanded": False,
                "role_bindings": dict(role_bindings),
                "param_values": {str(k): str(v) for k, v in param_values.items()},
                "repetitions": max(1, min(50, int(repetitions or 1))),
                "delay_between_ms": bp.get("default_delay_between_ms", 0),
                "pinned_snapshot": bp_snapshot,
            },
        }],
        "edges": [],
    }
    return scenario_engine.expand_scenario_blueprints(raw_scn)
