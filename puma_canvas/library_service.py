"""Single-source Library facade over Scenarios, Blueprints, Farm devices, Runs, and Datasets.

Reads live authoritative records directly from Canvas SQLite tables and the
``DATA/synthetic_studio`` and ``DATA/synthetic_imports`` directories without
duplicating scenario, blueprint, device, run, or dataset payloads. Only
lightweight organisational metadata (collections, membership, favourites, notes,
tags, and UI state) is persisted in SQLite.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import blueprints
import farm_domain
import workbench as wb
from puma_canvas import farm_service
from puma_canvas import synthetic_studio

BUILTIN_LIBRARY_COLLECTIONS: tuple[tuple[str, str, str, dict[str, Any], int], ...] = (
    ("COL-DYN-FAV", "Favourites", "dynamic", {"favorite": True}, 1),
    ("COL-DYN-RECENT", "Recently Executed", "dynamic", {"has_executions": True}, 2),
    ("COL-DYN-SCENARIOS", "Scenarios", "dynamic", {"kind": "scenario"}, 3),
    ("COL-DYN-BLUEPRINTS", "Blueprints", "dynamic", {"kind": "blueprint"}, 4),
    ("COL-DYN-DATASETS", "Datasets & Packs", "dynamic", {"kind": "dataset"}, 5),
    ("COL-DYN-READY", "Ready on available devices", "dynamic", {"compat_ready": True}, 6),
)

_SAFE_IMPORT_DIR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

_LIBRARY_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS library_collections (
  collection_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL,
  rule_json TEXT NOT NULL DEFAULT '{}',
  sort_order INTEGER NOT NULL DEFAULT 100,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS library_collection_items (
  collection_id TEXT NOT NULL,
  item_key TEXT NOT NULL,
  added_at TEXT NOT NULL,
  PRIMARY KEY(collection_id, item_key)
);
CREATE TABLE IF NOT EXISTS library_item_meta (
  item_key TEXT PRIMARY KEY,
  is_favorite INTEGER NOT NULL DEFAULT 0,
  notes TEXT NOT NULL DEFAULT '',
  tags_json TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS library_ui_state (
  id INTEGER PRIMARY KEY CHECK(id=1),
  state_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);
"""

_DEFAULT_UI_STATE: dict[str, Any] = {
    "selected_collection_id": "COL-DYN-SCENARIOS",
    "selected_item_key": "",
    "view_mode": "grid",
    "grid_density": "medium",
    "sort_by": "recent_desc",
    "search_text": "",
    "kind_filter": "all",
    "ready_only": False,
    "sidebar_collapsed": False,
    "sidebar_width": 268,
}

# Maps canonical Canvas app IDs to recognisable package/display tokens for inventory matching.
_APP_MATCH_TOKENS: dict[str, tuple[str, ...]] = {
    "google_chrome": ("com.android.chrome", "chrome", "google chrome"),
    "chrome": ("com.android.chrome", "chrome", "google chrome"),
    "settings": ("com.android.settings", "settings", "android settings"),
    "open_camera": ("net.sourceforge.opencamera", "open camera", "open_camera", "opencamera"),
    "whatsapp": ("com.whatsapp", "whatsapp"),
    "whatsapp_business": ("com.whatsapp.w4b", "whatsapp business"),
    "signal": ("org.thoughtcrime.securesms", "signal"),
    "telegram": ("org.telegram.messenger", "telegram"),
    "firefox": ("org.mozilla.firefox", "firefox", "mozilla firefox"),
    "gmail": ("com.google.android.gm", "gmail"),
    "messages": ("com.google.android.apps.messaging", "messages", "google messages"),
    "google_maps": ("com.google.android.apps.maps", "google maps", "maps"),
    "discord": ("com.discord", "discord"),
    "youtube": ("com.google.android.youtube", "youtube"),
    "contacts": ("com.google.android.contacts", "com.android.contacts", "contacts"),
    "calendar": ("com.google.android.calendar", "calendar"),
    "photos": ("com.google.android.apps.photos", "photos"),
    "files": ("com.google.android.apps.nbu.files", "files"),
    "notes": ("com.google.android.keep", "keep notes", "notes"),
    "clock": ("com.google.android.deskclock", "clock"),
    "phone": ("com.google.android.dialer", "com.android.dialer", "phone"),
    "camera": ("com.android.camera", "net.sourceforge.opencamera", "camera"),
}

_FENCED_OPERATIONAL_STATES = frozenset({"quarantined", "maintenance"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def ensure_schema(db: sqlite3.Connection | None = None) -> None:
    """Create Library metadata tables and seed built-in smart collections idempotently."""
    owns = db is None
    if owns:
        wb.DATA.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(wb.DATA / "workbench.sqlite3", timeout=15, isolation_level="IMMEDIATE")
        conn.row_factory = sqlite3.Row
    else:
        conn = db
    try:
        conn.executescript(_LIBRARY_SCHEMA_SQL)
        now = _utc_now()
        for cid, name, kind, rule, sort_order in BUILTIN_LIBRARY_COLLECTIONS:
            conn.execute(
                """INSERT OR IGNORE INTO library_collections(
                     collection_id, name, kind, rule_json, sort_order, created_at
                   ) VALUES (?, ?, ?, ?, ?, ?)""",
                (cid, name, kind, json.dumps(rule), sort_order, now),
            )
        if owns:
            conn.commit()
    finally:
        if owns:
            conn.close()


def _art_props(seed_key: str, title: str) -> dict[str, Any]:
    """Build deterministic geometric artwork metadata from an item key and title."""
    digest = hashlib.sha256(seed_key.encode("utf-8", errors="replace")).digest()
    words = [w for w in re.split(r"[^A-Za-z0-9]+", str(title or "").strip()) if w]
    if len(words) >= 2:
        monogram = (words[0][0] + words[1][0]).upper()
    elif words:
        monogram = words[0][:2].upper()
    else:
        monogram = "PC"
    hue = int.from_bytes(digest[0:2], "big") % 360
    accent = (hue + 52 + (digest[2] % 90)) % 360
    return {
        "hue": hue,
        "accent": accent,
        "pattern": digest[3] % 6,
        "monogram": monogram,
    }


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _parse_json_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(str(raw or "{}"))
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _parse_json_list(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    try:
        parsed = json.loads(str(raw or "[]"))
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _extract_required_apps_and_platforms(
    entries: list[dict[str, Any]],
    *,
    roles: list[dict[str, Any]] | None = None,
) -> tuple[list[str], set[str]]:
    apps: list[str] = []
    seen_apps: set[str] = set()
    platforms: set[str] = set()

    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("kind") or "").strip().lower() == "note":
            continue
        raw_app = str(entry.get("app_id") or entry.get("app") or entry.get("package") or "").strip()
        if raw_app:
            norm = raw_app.lower()
            if norm not in seen_apps:
                seen_apps.add(norm)
                apps.append(raw_app)
        plat = str(entry.get("platform") or "").strip().lower()
        if plat in {"android", "ios"}:
            platforms.add(plat)

    for role in roles or []:
        if not isinstance(role, dict):
            continue
        plat = str(role.get("platform") or "").strip().lower()
        if plat in {"android", "ios"}:
            platforms.add(plat)

    return apps, platforms


def _candidate_tokens(app_token: str) -> set[str]:
    low = app_token.strip().lower()
    tokens = {low, low.replace("_", " "), low.replace("-", " ")}
    for alias in _APP_MATCH_TOKENS.get(low, ()):
        tokens.add(alias.lower())
    return {t for t in tokens if t}


def _match_package(app_token: str, packages: list[dict[str, Any]]) -> dict[str, Any] | None:
    tokens = _candidate_tokens(app_token)
    for pkg in packages:
        pkg_name = str(pkg.get("package") or "").strip().lower()
        disp_name = str(pkg.get("name") or "").strip().lower()
        if not pkg_name and not disp_name:
            continue
        if pkg_name in tokens or disp_name in tokens:
            return pkg
        if any(tok in pkg_name or tok == disp_name for tok in tokens if len(tok) >= 4):
            return pkg
    return None


def _load_compat_records(db: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    by_device: dict[str, list[dict[str, Any]]] = {}
    if not _table_exists(db, "farm_app_compatibility"):
        return by_device
    rows = db.execute(
        """SELECT device_id, app_id, package_name, installed_version, reference_version, classification
             FROM farm_app_compatibility"""
    ).fetchall()
    for r in rows:
        by_device.setdefault(str(r["device_id"]), []).append(dict(r))
    return by_device


def _load_active_lease_device_ids(db: sqlite3.Connection) -> set[str]:
    if not _table_exists(db, "farm_leases"):
        return set()
    rows = db.execute("SELECT DISTINCT device_id FROM farm_leases WHERE status = 'active'").fetchall()
    return {str(r["device_id"]) for r in rows}


def _evaluate_compatibility(
    required_apps: list[str],
    required_platforms: set[str],
    devices: list[dict[str, Any]],
    active_lease_dev_ids: set[str],
    compat_by_device: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    counts = {
        "ready": 0,
        "ready_with_drift": 0,
        "busy_or_fenced": 0,
        "incompatible": 0,
        "offline_or_unscanned": 0,
    }
    device_matrix: list[dict[str, Any]] = []

    for dev in devices:
        dev_id = str(dev.get("id") or "")
        disp_name = str(dev.get("friendly_name") or dev_id)
        avail = str(dev.get("availability") or "offline").strip().lower()
        op_state = str(dev.get("operational_state") or "available").strip().lower()
        active_lease_id = str(dev.get("active_lease_id") or "")
        has_lease = bool(active_lease_id) or (dev_id in active_lease_dev_ids)
        profile = dev.get("profile") if isinstance(dev.get("profile"), dict) else {}
        dev_plat = str(profile.get("platform") or "").strip().lower()
        env_kind = str(dev.get("environment_kind") or "unknown").strip().lower()
        effective_plat = "android" if (dev_plat == "virtual" or (not dev_plat and env_kind == "virtual")) else dev_plat
        dev_pkgs = dev.get("packages") if isinstance(dev.get("packages"), list) else []
        dev_compat_rows = compat_by_device.get(dev_id, [])

        matched_apps: list[dict[str, Any]] = []
        missing_apps: list[str] = []
        drift_details: list[dict[str, Any]] = []
        compat_blocked = False

        for app_tok in required_apps:
            tok_low = app_tok.strip().lower()
            pkg_match = _match_package(app_tok, dev_pkgs)
            compat_row = next(
                (
                    cr for cr in dev_compat_rows
                    if str(cr.get("app_id") or "").strip().lower() == tok_low
                    or str(cr.get("package_name") or "").strip().lower() in _candidate_tokens(app_tok)
                ),
                None,
            )
            if pkg_match is not None:
                installed_ver = str(pkg_match.get("app_version") or "")
                classification = str((compat_row or {}).get("classification") or "")
                if classification == "version_difference":
                    drift_details.append(
                        {
                            "app": app_tok,
                            "package": str(pkg_match.get("package") or ""),
                            "installed_version": installed_ver,
                            "reference_version": str((compat_row or {}).get("reference_version") or ""),
                            "classification": classification,
                        }
                    )
                elif classification == "known_incompatible":
                    compat_blocked = True
                matched_apps.append(
                    {
                        "app": app_tok,
                        "package": str(pkg_match.get("package") or ""),
                        "name": str(pkg_match.get("name") or ""),
                        "installed_version": installed_ver,
                        "classification": classification or "installed",
                    }
                )
            else:
                missing_apps.append(app_tok)

        platform_mismatch = bool(
            required_platforms
            and effective_plat in {"android", "ios"}
            and effective_plat not in required_platforms
        )

        reasons: list[str] = []
        if has_lease:
            status = "busy_or_fenced"
            reasons.append(
                f"Device holds active lease '{active_lease_id}'."
                if active_lease_id
                else "Device holds an active lease."
            )
        elif op_state in _FENCED_OPERATIONAL_STATES:
            status = "busy_or_fenced"
            reasons.append(f"Operational state is '{op_state}'.")
        elif avail == "busy":
            status = "busy_or_fenced"
            reasons.append("Device is currently marked busy.")
        elif avail == "offline":
            status = "offline_or_unscanned"
            reasons.append("Device is offline.")
        elif platform_mismatch:
            status = "incompatible"
            wanted = ", ".join(sorted(required_platforms))
            reasons.append(f"Platform mismatch: device is '{effective_plat}', scenario targets '{wanted}'.")
        elif compat_blocked:
            status = "incompatible"
            reasons.append("Compatibility record marks a required app as known incompatible.")
        elif missing_apps:
            if not dev_pkgs:
                status = "offline_or_unscanned"
                reasons.append(
                    f"No scanned package inventory yet; cannot verify {', '.join(missing_apps)}."
                )
            else:
                status = "incompatible"
                reasons.append(f"Required app(s) not installed: {', '.join(missing_apps)}.")
        elif drift_details:
            status = "ready_with_drift"
            reasons.append("Required app(s) installed with recorded version drift.")
        elif avail == "needs_prep":
            status = "ready_with_drift"
            reasons.append("Device is online and unleased, but marked needs_prep.")
        else:
            status = "ready"
            reasons.append("Device is available, online, unleased, and meets current checks.")

        counts[status] += 1
        device_matrix.append(
            {
                "device_id": dev_id,
                "display_name": disp_name,
                "environment_kind": env_kind,
                "platform": effective_plat or "unknown",
                "availability": avail,
                "operational_state": op_state,
                "active_lease_id": active_lease_id,
                "status": status,
                "eligible": status in {"ready", "ready_with_drift"},
                "reasons": reasons,
                "matched_apps": matched_apps,
                "missing_apps": missing_apps,
                "drift_details": drift_details,
            }
        )

    eligible_count = counts["ready"] + counts["ready_with_drift"]
    if counts["ready"] > 0:
        overall = "ready"
    elif counts["ready_with_drift"] > 0:
        overall = "ready_with_drift"
    elif counts["busy_or_fenced"] > 0:
        overall = "busy_or_fenced"
    elif counts["incompatible"] > 0:
        overall = "incompatible"
    elif counts["offline_or_unscanned"] > 0:
        overall = "offline_or_unscanned"
    else:
        overall = "untested"

    return {
        "required_apps": required_apps,
        "device_matrix": device_matrix,
        "counts": counts,
        "eligible_count": eligible_count,
        "overall_status": overall,
        "compat_ready": eligible_count > 0,
    }


def _discover_generated_datasets() -> list[dict[str, Any]]:
    studio_root = (wb.DATA / "synthetic_studio").resolve()
    if not studio_root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(studio_root.iterdir()):
        try:
            if child.is_symlink() or not child.is_dir():
                continue
            if not synthetic_studio.SAFE_BUNDLE_ID_RE.fullmatch(child.name):
                continue
            resolved = child.resolve()
            if not resolved.is_relative_to(studio_root):
                continue
            mf_path = resolved / synthetic_studio.MANIFEST_FILENAME
            if not mf_path.is_file() or mf_path.is_symlink():
                continue
            mf_bytes = mf_path.read_bytes()
            manifest = json.loads(mf_bytes.decode("utf-8"))
            if not isinstance(manifest, dict):
                continue
            manifest_sha = hashlib.sha256(mf_bytes).hexdigest()
            raw_counts = manifest.get("summary_counts") if isinstance(manifest.get("summary_counts"), dict) else {}
            cfg_data: dict[str, Any] = {}
            cfg_path = resolved / "studio_config.json"
            if cfg_path.is_file() and not cfg_path.is_symlink():
                try:
                    loaded_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
                    if isinstance(loaded_cfg, dict):
                        cfg_data = loaded_cfg
                except (OSError, ValueError):
                    cfg_data = {}
            counts = {
                "personas": int(raw_counts.get("participants") or len(cfg_data.get("participants") or [])),
                "messages": int(raw_counts.get("messages") or 0),
                "images": int(raw_counts.get("images") or 0),
                "videos": int(raw_counts.get("videos") or 0),
                "docs": int(raw_counts.get("documents") or 0) + int(raw_counts.get("notes") or 0),
                "documents": int(raw_counts.get("documents") or 0),
                "notes": int(raw_counts.get("notes") or 0),
                "threads": int(raw_counts.get("threads") or 0),
                "relationships": int(raw_counts.get("relationships") or 0),
            }
            seed = manifest.get("seed")
            title = str(manifest.get("name") or f"Synthetic Bundle {child.name}")
            created_at = str(manifest.get("generation_time") or "")
            if not created_at:
                created_at = datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
            bundle_id = child.name
            item_key = f"dataset:{bundle_id}"
            out.append(
                {
                    "item_key": item_key,
                    "kind": "dataset",
                    "entity_id": bundle_id,
                    "title": title,
                    "subtitle": f"Generated · Seed {seed} · {counts['messages']} msgs · {counts['images']} images",
                    "description": (
                        f"Offline deterministic synthetic bundle generated from seed {seed}."
                        if seed is not None
                        else "Offline deterministic synthetic bundle."
                    ),
                    "source_kind": "synthetic_studio_bundle",
                    "content_origin": "generated",
                    "is_synthetic": True,
                    "seed": seed,
                    "counts": counts,
                    "manifest_sha256": manifest_sha,
                    "content_digest_sha256": str(manifest.get("content_digest_sha256") or ""),
                    "local_path": str(resolved),
                    "preview_url": f"/api/synthetic-studio/preview/{bundle_id}/preview.html",
                    "case_brief_local_url": f"/api/synthetic-studio/preview/{bundle_id}/case_brief.html",
                    "download_url": f"/api/synthetic-studio/bundles/{bundle_id}/download",
                    "case_brief_url": str(manifest.get("case_brief_url") or ""),
                    "created_at": created_at,
                    "updated_at": created_at,
                    "art": _art_props(item_key, title),
                }
            )
        except (OSError, ValueError, TypeError):
            continue
    return out


def _discover_user_supplied_datasets() -> list[dict[str, Any]]:
    imports_root = (wb.DATA / "synthetic_imports").resolve()
    if not imports_root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for child in sorted(imports_root.iterdir()):
        try:
            if child.is_symlink() or not child.is_dir():
                continue
            if not _SAFE_IMPORT_DIR_RE.fullmatch(child.name):
                continue
            resolved = child.resolve()
            if not resolved.is_relative_to(imports_root):
                continue
            summary_path = resolved / synthetic_studio.IMPORT_SUMMARY_FILENAME
            if not summary_path.is_file() or summary_path.is_symlink():
                continue
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            if not isinstance(summary, dict):
                continue
            import_id = child.name
            item_key = f"dataset:{import_id}"
            detected_kind = str(summary.get("detected_kind") or "unknown")
            raw_counts = summary.get("counts") if isinstance(summary.get("counts"), dict) else {}
            counts = {
                "items": int(raw_counts.get("items") or summary.get("items_total") or 0),
                "suggested_actions": int(raw_counts.get("suggested_actions") or 0),
                "files": int(raw_counts.get("files") or 0),
                "warnings": int(raw_counts.get("warnings") or 0),
            }
            items_preview = list(summary.get("items") or [])[:12]
            warnings = list(summary.get("warnings") or [])
            suggested_actions = list(summary.get("suggested_actions") or [])
            source_names = [str(n) for n in (summary.get("source_filenames") or []) if str(n).strip()]
            title = str(summary.get("title") or (source_names[0] if source_names else f"Imported Pack {import_id}"))
            created_at = str(summary.get("created_at") or "")
            if not created_at:
                created_at = datetime.fromtimestamp(resolved.stat().st_mtime, tz=timezone.utc).isoformat(timespec="milliseconds")
            can_dl = bool(synthetic_studio.SAFE_IMPORT_ID_RE.fullmatch(import_id))
            out.append(
                {
                    "item_key": item_key,
                    "kind": "dataset",
                    "entity_id": import_id,
                    "title": title,
                    "subtitle": f"User-supplied · {detected_kind.upper()} · {counts['items']} item(s)",
                    "description": (
                        f"User-supplied {detected_kind} dataset import"
                        + (f" ({', '.join(source_names[:3])})." if source_names else ".")
                    ),
                    "source_kind": "user_dataset_import",
                    "content_origin": "user_supplied",
                    "is_synthetic": False,
                    "detected_kind": detected_kind,
                    "source_filenames": source_names,
                    "counts": counts,
                    "manifest_sha256": str(summary.get("manifest_sha256") or ""),
                    "content_digest_sha256": str(summary.get("content_digest_sha256") or ""),
                    "local_path": str(resolved),
                    "items_preview": items_preview,
                    "warnings": warnings,
                    "suggested_actions": suggested_actions,
                    "preview_url": "",
                    "case_brief_local_url": "",
                    "download_url": f"/api/synthetic-studio/imports/{import_id}/download" if can_dl else "",
                    "created_at": created_at,
                    "updated_at": created_at,
                    "art": _art_props(item_key, title),
                }
            )
        except (OSError, ValueError, TypeError):
            continue
    return out


def _build_all_items() -> list[dict[str, Any]]:
    devices = farm_service.list_devices(include_archived=False)
    with wb.transaction() as db:
        ensure_schema(db)
        meta_by_key = {
            str(r["item_key"]): dict(r)
            for r in db.execute("SELECT * FROM library_item_meta").fetchall()
        }
        manual_cols_by_key: dict[str, list[str]] = {}
        for cr in db.execute("SELECT collection_id, item_key FROM library_collection_items").fetchall():
            manual_cols_by_key.setdefault(str(cr["item_key"]), []).append(str(cr["collection_id"]))

        scn_rows = (
            [dict(r) for r in db.execute("SELECT * FROM scenarios ORDER BY updated_at DESC").fetchall()]
            if _table_exists(db, "scenarios")
            else []
        )
        run_stats_by_scn: dict[str, dict[str, Any]] = {}
        if _table_exists(db, "scenario_runs"):
            for rr in db.execute(
                """SELECT scenario_id, id, state, started_at
                     FROM scenario_runs
                    ORDER BY started_at DESC, rowid DESC"""
            ).fetchall():
                sid = str(rr["scenario_id"] or "")
                st = run_stats_by_scn.setdefault(
                    sid,
                    {
                        "count": 0,
                        "last_executed_at": "",
                        "last_execution_status": "",
                        "last_execution_id": "",
                    },
                )
                st["count"] += 1
                if not st["last_executed_at"]:
                    st["last_executed_at"] = str(rr["started_at"] or "")
                    st["last_execution_status"] = str(rr["state"] or "")
                    st["last_execution_id"] = str(rr["id"] or "")

        active_lease_dev_ids = _load_active_lease_device_ids(db)
        compat_by_device = _load_compat_records(db)

    items: list[dict[str, Any]] = []

    def _meta_fields(item_key: str) -> dict[str, Any]:
        mrow = meta_by_key.get(item_key)
        tags = _parse_json_list(mrow.get("tags_json")) if mrow else []
        return {
            "is_favorite": bool(mrow and mrow.get("is_favorite")),
            "favorite": bool(mrow and mrow.get("is_favorite")),
            "notes": str(mrow.get("notes") or "") if mrow else "",
            "tags": [str(t) for t in tags if str(t).strip()],
            "manual_collection_ids": sorted(manual_cols_by_key.get(item_key, [])),
        }

    # 1. Live Scenarios
    for sr in scn_rows:
        scn_id = str(sr["id"])
        item_key = f"scenario:{scn_id}"
        body = _parse_json_dict(sr.get("body"))
        nodes = [n for n in (body.get("nodes") or []) if isinstance(n, dict)]
        edges = [e for e in (body.get("edges") or []) if isinstance(e, dict)]
        roles = [r for r in (body.get("roles") or []) if isinstance(r, dict)]
        req_apps, req_plats = _extract_required_apps_and_platforms(nodes, roles=roles)
        compat = _evaluate_compatibility(req_apps, req_plats, devices, active_lease_dev_ids, compat_by_device)
        rstat = run_stats_by_scn.get(scn_id, {})
        title = str(sr.get("name") or scn_id)
        rev = int(sr.get("revision") or 1)
        desc = str(body.get("description") or "").strip()
        mf = _meta_fields(item_key)
        items.append(
            {
                "item_key": item_key,
                "kind": "scenario",
                "entity_id": scn_id,
                "title": title,
                "subtitle": f"Rev {rev} · {len(nodes)} node(s) · {len(edges)} edge(s)",
                "description": desc or f"Canvas scenario with {len(nodes)} node(s) across {len(roles) or 1} role(s).",
                "revision": rev,
                "seed": sr.get("seed"),
                "node_count": len(nodes),
                "edge_count": len(edges),
                "required_apps": compat["required_apps"],
                "device_matrix": compat["device_matrix"],
                "compatibility_counts": compat["counts"],
                "compatibility_status": compat["overall_status"],
                "eligible_count": compat["eligible_count"],
                "compat_ready": compat["compat_ready"],
                "execution_count": int(rstat.get("count") or 0),
                "last_executed_at": str(rstat.get("last_executed_at") or ""),
                "last_execution_status": str(rstat.get("last_execution_status") or ""),
                "last_execution_id": str(rstat.get("last_execution_id") or ""),
                "created_at": str(sr.get("created_at") or ""),
                "updated_at": str(sr.get("updated_at") or ""),
                "art": _art_props(item_key, title),
                **mf,
            }
        )

    # 2. Live Blueprints
    bp_listing = blueprints.list_books_and_blueprints()
    books_by_id = {str(b["id"]): b for b in (bp_listing.get("books") or [])}
    for bp in (bp_listing.get("blueprints") or []):
        bp_id = str(bp.get("id") or "")
        if not bp_id:
            continue
        item_key = f"blueprint:{bp_id}"
        steps = [s for s in (bp.get("steps") or []) if isinstance(s, dict)]
        roles = [r for r in (bp.get("roles") or []) if isinstance(r, dict)]
        req_apps, req_plats = _extract_required_apps_and_platforms(steps, roles=roles)
        compat = _evaluate_compatibility(req_apps, req_plats, devices, active_lease_dev_ids, compat_by_device)
        book_obj = books_by_id.get(str(bp.get("book_id") or "")) or {}
        title = str(bp.get("name") or bp_id)
        mf = _meta_fields(item_key)
        items.append(
            {
                "item_key": item_key,
                "kind": "blueprint",
                "entity_id": bp_id,
                "title": title,
                "subtitle": f"v{bp.get('version') or '1.0'} · {len(steps)} step(s) · {book_obj.get('name') or 'Blueprints'}",
                "description": str(bp.get("description") or "").strip(),
                "book_id": str(bp.get("book_id") or ""),
                "book_name": str(book_obj.get("name") or ""),
                "category": str(bp.get("category") or ""),
                "version": str(bp.get("version") or "1.0"),
                "revision": int(bp.get("revision") or 1),
                "step_count": len(steps),
                "role_count": len(roles),
                "required_apps": compat["required_apps"],
                "device_matrix": compat["device_matrix"],
                "compatibility_counts": compat["counts"],
                "compatibility_status": compat["overall_status"],
                "eligible_count": compat["eligible_count"],
                "compat_ready": compat["compat_ready"],
                "execution_count": 0,
                "last_executed_at": "",
                "last_execution_status": "",
                "last_execution_id": "",
                "created_at": str(bp.get("created_at") or ""),
                "updated_at": str(bp.get("updated_at") or ""),
                "art": _art_props(item_key, title),
                **mf,
            }
        )

    # 3. Read-time Datasets & Packs (generated bundles + user-supplied imports)
    for ds in _discover_generated_datasets() + _discover_user_supplied_datasets():
        mf = _meta_fields(ds["item_key"])
        items.append(
            {
                **ds,
                "required_apps": [],
                "device_matrix": [],
                "compatibility_counts": {},
                "compatibility_status": "not_applicable",
                "eligible_count": 0,
                "compat_ready": False,
                "execution_count": 0,
                "last_executed_at": "",
                "last_execution_status": "",
                "last_execution_id": "",
                **mf,
            }
        )

    return items


def _eval_rule(item: dict[str, Any], rule: dict[str, Any]) -> bool:
    if rule.get("favorite") and not item.get("is_favorite"):
        return False
    if rule.get("has_executions") and int(item.get("execution_count") or 0) <= 0:
        return False
    if rule.get("kind") and item.get("kind") != rule["kind"]:
        return False
    if rule.get("compat_ready") and not item.get("compat_ready"):
        return False
    return True


def _build_collections(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    with wb.transaction() as db:
        ensure_schema(db)
        rows = db.execute(
            "SELECT collection_id, name, kind, rule_json, sort_order, created_at FROM library_collections ORDER BY sort_order ASC, created_at ASC"
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        cid = str(r["collection_id"])
        kind = str(r["kind"])
        rule = _parse_json_dict(r["rule_json"]) if r["rule_json"] else {}
        if kind == "manual":
            item_keys = [i["item_key"] for i in items if cid in (i.get("manual_collection_ids") or [])]
        else:
            item_keys = [i["item_key"] for i in items if _eval_rule(i, rule)]
        out.append(
            {
                "collection_id": cid,
                "name": str(r["name"]),
                "kind": kind,
                "rule": rule,
                "is_builtin": cid.startswith("COL-DYN-"),
                "sort_order": int(r["sort_order"] or 0),
                "created_at": str(r["created_at"] or ""),
                "item_keys": item_keys,
                "count": len(item_keys),
            }
        )
    return out


def get_ui_state() -> dict[str, Any]:
    """Return persisted Library workspace UI state merged with defaults."""
    state = dict(_DEFAULT_UI_STATE)
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT state_json FROM library_ui_state WHERE id = 1").fetchone()
    if row and row["state_json"]:
        loaded = _parse_json_dict(row["state_json"])
        for k, v in loaded.items():
            if k in state:
                state[k] = v
    return state


def update_ui_state(patch: dict[str, Any]) -> dict[str, Any]:
    """Merge a validated partial UI-state patch into ``library_ui_state`` atomically."""
    if not isinstance(patch, dict):
        raise ValueError("UI state patch must be a JSON object.")
    farm_domain.reject_secrets(patch)
    with wb.transaction() as db:
        ensure_schema(db)
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        cur = dict(_DEFAULT_UI_STATE)
        row = db.execute("SELECT state_json FROM library_ui_state WHERE id = 1").fetchone()
        if row and row["state_json"]:
            loaded = _parse_json_dict(row["state_json"])
            for k, v in loaded.items():
                if k in cur:
                    cur[k] = v
        for k, v in patch.items():
            if k in cur:
                cur[k] = v
        db.execute(
            "INSERT OR REPLACE INTO library_ui_state(id, state_json, updated_at) VALUES (1, ?, ?)",
            (json.dumps(cur), _utc_now()),
        )
    return cur


def query_items(
    *,
    collection_id: str = "",
    kind: str = "",
    q: str = "",
    ready_only: bool = False,
    sort: str = "recent_desc",
) -> dict[str, Any]:
    """Return live filtered Library items and evaluated collections."""
    all_items = _build_all_items()
    collections = _build_collections(all_items)

    filtered = list(all_items)
    col_id = str(collection_id or "").strip()
    if col_id and col_id.lower() != "all":
        col = next((c for c in collections if c["collection_id"] == col_id), None)
        if col is None:
            filtered = []
        else:
            key_set = set(col["item_keys"])
            filtered = [i for i in filtered if i["item_key"] in key_set]

    kind_filt = str(kind or "").strip().lower()
    if kind_filt and kind_filt != "all":
        filtered = [i for i in filtered if i["kind"] == kind_filt]

    needle = str(q or "").strip().lower()
    if needle:
        filtered = [
            i for i in filtered
            if needle in str(i.get("title") or "").lower()
            or needle in str(i.get("description") or "").lower()
            or needle in str(i.get("entity_id") or "").lower()
            or needle in str(i.get("notes") or "").lower()
            or any(needle in str(a).lower() for a in (i.get("required_apps") or []))
            or any(needle in str(t).lower() for t in (i.get("tags") or []))
        ]

    if ready_only:
        filtered = [i for i in filtered if bool(i.get("compat_ready"))]

    sort_key = str(sort or "recent_desc").strip().lower()
    if sort_key == "title_asc":
        filtered.sort(key=lambda i: str(i.get("title") or "").lower())
    elif sort_key == "title_desc":
        filtered.sort(key=lambda i: str(i.get("title") or "").lower(), reverse=True)
    elif sort_key == "compat_asc":
        order = {
            "ready": 0,
            "ready_with_drift": 1,
            "busy_or_fenced": 2,
            "incompatible": 3,
            "offline_or_unscanned": 4,
            "untested": 5,
            "not_applicable": 6,
        }
        filtered.sort(key=lambda i: (order.get(str(i.get("compatibility_status")), 9), str(i.get("title") or "").lower()))
    else:
        filtered.sort(
            key=lambda i: (
                str(i.get("last_executed_at") or i.get("updated_at") or i.get("created_at") or ""),
                str(i.get("title") or "").lower(),
            ),
            reverse=True,
        )

    return {
        "total": len(all_items),
        "filtered_total": len(filtered),
        "items": filtered,
        "collections": collections,
    }


def get_item_detail(item_key: str) -> dict[str, Any]:
    """Return full read-time detail for one ``scenario:``, ``blueprint:``, or ``dataset:`` item."""
    key = str(item_key or "").strip()
    if ":" not in key:
        raise ValueError(f"Invalid Library item_key '{key}'; expected '<kind>:<id>'.")
    kind, entity_id = key.split(":", 1)
    if not entity_id:
        raise ValueError(f"Invalid Library item_key '{key}'; missing identifier.")

    all_items = _build_all_items()
    base = next((i for i in all_items if i["item_key"] == key), None)
    if base is None:
        raise LookupError(f"Library item '{key}' was not found.")

    if kind == "scenario":
        from scenario_engine import get_scenario, list_scenario_runs
        scn = get_scenario(entity_id)
        runs = list_scenario_runs(entity_id)
        return {"item": base, "kind": "scenario", "scenario": scn, "runs": runs}

    if kind == "blueprint":
        bp = blueprints.get_blueprint(entity_id)
        return {"item": base, "kind": "blueprint", "blueprint": bp}

    if kind == "dataset":
        return {"item": base, "kind": "dataset", "dataset": base}

    raise ValueError(f"Unsupported Library item kind '{kind}'.")


def get_operations(*, limit: int = 50) -> dict[str, Any]:
    """Return live and recent ``scenario_runs`` with per-node summaries."""
    bounded = max(1, min(200, int(limit or 50)))
    runs_out: list[dict[str, Any]] = []
    state_counts = {"running": 0, "cancelling": 0, "paused": 0, "completed": 0, "failed": 0, "other": 0}
    with wb.transaction() as db:
        ensure_schema(db)
        if _table_exists(db, "scenario_runs"):
            rows = db.execute(
                """SELECT r.id, r.scenario_id, r.scenario_revision, r.state, r.started_at, r.ended_at, r.summary,
                          s.name AS scenario_name
                     FROM scenario_runs r
                     LEFT JOIN scenarios s ON s.id = r.scenario_id
                    ORDER BY CASE WHEN r.state IN ('running', 'cancelling') THEN 0 ELSE 1 END,
                             r.started_at DESC, r.rowid DESC
                    LIMIT ?""",
                (bounded,),
            ).fetchall()
            run_ids = [str(r["id"]) for r in rows]
            nodes_by_run: dict[str, list[dict[str, Any]]] = {}
            if run_ids and _table_exists(db, "scenario_node_runs"):
                placeholders = ",".join("?" for _ in run_ids)
                for nr in db.execute(
                    f"""SELECT scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, error, run_id
                          FROM scenario_node_runs
                         WHERE scenario_run_id IN ({placeholders})
                         ORDER BY rowid ASC""",
                    tuple(run_ids),
                ).fetchall():
                    nodes_by_run.setdefault(str(nr["scenario_run_id"]), []).append(dict(nr))
            for r in rows:
                srun_id = str(r["id"])
                state = str(r["state"] or "")
                if state in state_counts:
                    state_counts[state] += 1
                else:
                    state_counts["other"] += 1
                nodes = nodes_by_run.get(srun_id, [])
                runs_out.append(
                    {
                        "id": srun_id,
                        "scenario_id": str(r["scenario_id"] or ""),
                        "scenario_name": str(r["scenario_name"] or r["scenario_id"] or "Scenario"),
                        "scenario_revision": int(r["scenario_revision"] or 1),
                        "item_key": f"scenario:{r['scenario_id']}" if r["scenario_id"] else "",
                        "state": state,
                        "started_at": str(r["started_at"] or ""),
                        "ended_at": str(r["ended_at"] or ""),
                        "summary": str(r["summary"] or ""),
                        "node_count": len(nodes),
                        "nodes": nodes,
                    }
                )
    return {
        "summary": {
            "total": len(runs_out),
            **state_counts,
        },
        "runs": runs_out,
    }


def _require_item_meta(db: sqlite3.Connection, item_key: str) -> dict[str, Any]:
    row = db.execute("SELECT * FROM library_item_meta WHERE item_key = ?", (item_key,)).fetchone()
    if not row:
        return {"item_key": item_key, "is_favorite": False, "notes": "", "tags": [], "updated_at": ""}
    return {
        "item_key": str(row["item_key"]),
        "is_favorite": bool(row["is_favorite"]),
        "notes": str(row["notes"] or ""),
        "tags": [str(t) for t in _parse_json_list(row["tags_json"]) if str(t).strip()],
        "updated_at": str(row["updated_at"] or ""),
    }


def set_favorite(item_key: str, *, is_favorite: bool | None = None) -> dict[str, Any]:
    """Set or toggle the favourite flag on a Library item."""
    key = str(item_key or "").strip()
    if ":" not in key:
        raise ValueError("Invalid Library item_key; expected '<kind>:<id>'.")
    now = _utc_now()
    with wb.transaction() as db:
        ensure_schema(db)
        cur = _require_item_meta(db, key)
        next_fav = (not cur["is_favorite"]) if is_favorite is None else bool(is_favorite)
        db.execute(
            """INSERT INTO library_item_meta(item_key, is_favorite, notes, tags_json, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(item_key) DO UPDATE SET
                 is_favorite = excluded.is_favorite,
                 updated_at = excluded.updated_at""",
            (key, 1 if next_fav else 0, cur["notes"], json.dumps(cur["tags"]), now),
        )
        return _require_item_meta(db, key)


def save_notes(
    item_key: str,
    *,
    notes: str | None = None,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    """Persist practitioner notes and tags for a Library item after secret-key checks."""
    key = str(item_key or "").strip()
    if ":" not in key:
        raise ValueError("Invalid Library item_key; expected '<kind>:<id>'.")
    farm_domain.reject_secrets({"notes": notes, "tags": tags})
    if tags is not None and not isinstance(tags, list):
        raise ValueError("tags must be a list of strings.")
    now = _utc_now()
    with wb.transaction() as db:
        ensure_schema(db)
        cur = _require_item_meta(db, key)
        new_notes = str(notes if notes is not None else cur["notes"])[:4000]
        if tags is not None:
            new_tags = sorted({str(t).strip()[:48] for t in tags if str(t).strip()})[:30]
        else:
            new_tags = cur["tags"]
        db.execute(
            """INSERT INTO library_item_meta(item_key, is_favorite, notes, tags_json, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(item_key) DO UPDATE SET
                 notes = excluded.notes,
                 tags_json = excluded.tags_json,
                 updated_at = excluded.updated_at""",
            (key, 1 if cur["is_favorite"] else 0, new_notes, json.dumps(new_tags), now),
        )
        return _require_item_meta(db, key)


def create_collection(name: str) -> dict[str, Any]:
    """Create a custom manual Library collection."""
    clean = str(name or "").strip()[:80]
    if not clean:
        raise ValueError("Collection name is required.")
    now = _utc_now()
    with wb.transaction() as db:
        ensure_schema(db)
        existing = {str(r[0]) for r in db.execute("SELECT collection_id FROM library_collections").fetchall()}
        seq = 1
        while f"COL-MAN-{seq:02d}" in existing:
            seq += 1
        cid = f"COL-MAN-{seq:02d}"
        max_ord = db.execute("SELECT COALESCE(MAX(sort_order), 20) FROM library_collections").fetchone()[0]
        db.execute(
            """INSERT INTO library_collections(collection_id, name, kind, rule_json, sort_order, created_at)
               VALUES (?, ?, 'manual', '{}', ?, ?)""",
            (cid, clean, int(max_ord) + 1, now),
        )
    all_items = _build_all_items()
    cols = _build_collections(all_items)
    created = next(c for c in cols if c["collection_id"] == cid)
    return {"collection": created, "collections": cols}


def delete_collection(collection_id: str) -> dict[str, Any]:
    """Delete a custom manual collection. Built-in ``COL-DYN-*`` collections cannot be deleted."""
    cid = str(collection_id or "").strip()
    if not cid:
        raise ValueError("Collection ID is required.")
    if cid.startswith("COL-DYN-"):
        raise ValueError("Built-in smart collections cannot be deleted.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT collection_id FROM library_collections WHERE collection_id = ?", (cid,)).fetchone()
        if not row:
            raise LookupError(f"Collection '{cid}' was not found.")
        db.execute("DELETE FROM library_collection_items WHERE collection_id = ?", (cid,))
        db.execute("DELETE FROM library_collections WHERE collection_id = ?", (cid,))
    all_items = _build_all_items()
    return {"deleted": True, "collection_id": cid, "collections": _build_collections(all_items)}


def add_item_to_collection(collection_id: str, item_key: str) -> dict[str, Any]:
    """Add an item key to a custom manual collection."""
    cid = str(collection_id or "").strip()
    key = str(item_key or "").strip()
    if not cid:
        raise ValueError("Collection ID is required.")
    if ":" not in key:
        raise ValueError("Invalid Library item_key; expected '<kind>:<id>'.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT kind FROM library_collections WHERE collection_id = ?", (cid,)).fetchone()
        if not row:
            raise LookupError(f"Collection '{cid}' was not found.")
        if cid.startswith("COL-DYN-") or str(row["kind"]) != "manual":
            raise ValueError("Only manual collections accept direct item membership changes.")
        db.execute(
            "INSERT OR IGNORE INTO library_collection_items(collection_id, item_key, added_at) VALUES (?, ?, ?)",
            (cid, key, _utc_now()),
        )
    all_items = _build_all_items()
    return {"added": True, "collection_id": cid, "item_key": key, "collections": _build_collections(all_items)}


def remove_item_from_collection(collection_id: str, item_key: str) -> dict[str, Any]:
    """Remove an item key from a custom manual collection."""
    cid = str(collection_id or "").strip()
    key = str(item_key or "").strip()
    if not cid:
        raise ValueError("Collection ID is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT kind FROM library_collections WHERE collection_id = ?", (cid,)).fetchone()
        if not row:
            raise LookupError(f"Collection '{cid}' was not found.")
        if cid.startswith("COL-DYN-") or str(row["kind"]) != "manual":
            raise ValueError("Only manual collections accept direct item membership changes.")
        db.execute(
            "DELETE FROM library_collection_items WHERE collection_id = ? AND item_key = ?",
            (cid, key),
        )
    all_items = _build_all_items()
    return {"removed": True, "collection_id": cid, "item_key": key, "collections": _build_collections(all_items)}


def build_bootstrap() -> dict[str, Any]:
    """Return initial Library payload: collections, items, counts, UI state, and operations."""
    qres = query_items()
    items = qres["items"]
    counts = {
        "total": len(items),
        "scenarios": sum(1 for i in items if i["kind"] == "scenario"),
        "blueprints": sum(1 for i in items if i["kind"] == "blueprint"),
        "datasets": sum(1 for i in items if i["kind"] == "dataset"),
        "datasets_generated": sum(1 for i in items if i["kind"] == "dataset" and i.get("content_origin") == "generated"),
        "datasets_user_supplied": sum(1 for i in items if i["kind"] == "dataset" and i.get("content_origin") == "user_supplied"),
        "favourites": sum(1 for i in items if i.get("is_favorite")),
        "ready": sum(1 for i in items if i.get("compat_ready")),
    }
    return {
        "collections": qres["collections"],
        "items": items,
        "counts": counts,
        "ui_state": get_ui_state(),
        "operations": get_operations(limit=30),
        "generated_at": _utc_now(),
    }
