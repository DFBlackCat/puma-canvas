"""Persistent device farm inventory, prep profiles, snapshots, leases, and Appium pool.

All tables live inside ``workbench.DATA / "workbench.sqlite3"`` and are created
idempotently with ``ensure_schema()``. No external Appium process is ever stopped
by this module.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import uuid
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

import action_catalog
import workbench as wb

APPIUM_PORT_START = 4723
APPIUM_PORT_END = 4799
DEFAULT_LEASE_TTL_SECONDS = 900
VALID_ENV_KINDS = ("physical", "virtual", "unknown")
VALID_AVAILABILITIES = ("ready", "busy", "offline", "archived", "needs_prep")

_BUILTIN_PROFILES: tuple[dict[str, Any], ...] = (
    {
        "id": "android-messaging-lab",
        "name": "Android Messaging Lab",
        "description": (
            "Checks online state, battery headroom, free storage, clock alignment, "
            "English locale, timezone metadata, and installed messaging apps."
        ),
        "requirements": {
            "require_known_kind": True,
            "require_online": True,
            "min_battery_pct": 20,
            "min_storage_free_mb": 1024,
            "max_clock_offset_ms": 5000,
            "require_locale_prefix": "en",
            "require_timezone": True,
            "recommended_packages_any": [
                "org.thoughtcrime.securesms",
                "com.whatsapp",
                "com.whatsapp.w4b",
                "org.telegram.messenger",
                "com.google.android.apps.messaging",
            ],
            "required_packages_any": [],
        },
    },
    {
        "id": "clean-browser-capture",
        "name": "Clean Browser Capture",
        "description": (
            "Checks online state, battery headroom, storage capacity, tight clock alignment, "
            "locale, timezone, and availability of a supported mobile browser."
        ),
        "requirements": {
            "require_known_kind": True,
            "require_online": True,
            "min_battery_pct": 30,
            "min_storage_free_mb": 2048,
            "max_clock_offset_ms": 2000,
            "require_locale_prefix": "en",
            "require_timezone": True,
            "recommended_packages_any": [],
            "required_packages_any": [
                "org.mozilla.firefox",
                "com.android.chrome",
            ],
        },
    },
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS farm_devices (
    id TEXT PRIMARY KEY,
    friendly_name TEXT NOT NULL DEFAULT '',
    environment_kind TEXT NOT NULL DEFAULT 'unknown'
        CHECK (environment_kind IN ('physical', 'virtual', 'unknown')),
    serial TEXT NOT NULL DEFAULT '',
    manufacturer TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    android_version TEXT NOT NULL DEFAULT '',
    build_fingerprint TEXT NOT NULL DEFAULT '',
    connection_type TEXT NOT NULL DEFAULT '',
    availability TEXT NOT NULL DEFAULT 'offline'
        CHECK (availability IN ('ready', 'busy', 'offline', 'archived', 'needs_prep')),
    battery_pct INTEGER,
    charging INTEGER,
    storage_free_mb INTEGER,
    resolution TEXT NOT NULL DEFAULT '',
    locale TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT '',
    clock_offset_ms INTEGER,
    prep_profile_id TEXT NOT NULL DEFAULT '',
    appium_port INTEGER,
    active_lease_id TEXT NOT NULL DEFAULT '',
    last_seen_at TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    packages_json TEXT NOT NULL DEFAULT '[]',
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS farm_env_snapshots (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT 'manual',
    captured_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    sha256 TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_farm_env_snapshots_device
    ON farm_env_snapshots (device_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS farm_prep_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    requirements_json TEXT NOT NULL,
    builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS farm_leases (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    owner TEXT NOT NULL,
    appium_port INTEGER,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'released', 'expired')),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    released_at TEXT NOT NULL DEFAULT '',
    release_reason TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_farm_leases_device_status
    ON farm_leases (device_id, status);

CREATE TABLE IF NOT EXISTS farm_appium_pool (
    port INTEGER PRIMARY KEY,
    state TEXT NOT NULL DEFAULT 'free'
        CHECK (state IN ('free', 'allocated', 'managed', 'external')),
    device_id TEXT NOT NULL DEFAULT '',
    lease_id TEXT NOT NULL DEFAULT '',
    managed_pid INTEGER,
    endpoint_url TEXT NOT NULL,
    last_status_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
"""


class LeaseConflictError(wb.ConflictError):
    """Raised when a requested device or Appium port already has an active lease."""


_MANAGED_APPIUM_PROCS: dict[int, subprocess.Popen[bytes]] = {}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    value = dt if dt is not None else _utc_now()
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _parse_iso(value: str) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _open_db(db: sqlite3.Connection | None = None) -> tuple[sqlite3.Connection, bool]:
    if db is not None:
        return db, False
    wb.DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(wb.DATA / "workbench.sqlite3", timeout=15, isolation_level="IMMEDIATE")
    conn.row_factory = sqlite3.Row
    return conn, True


def ensure_schema(db: sqlite3.Connection | None = None) -> None:
    """Create all ``farm_*`` tables and seed built-in prep profiles idempotently."""
    conn, owns = _open_db(db)
    try:
        conn.executescript(_SCHEMA_SQL)
        ts = _iso_utc()
        for profile in _BUILTIN_PROFILES:
            conn.execute(
                """INSERT OR IGNORE INTO farm_prep_profiles
                   (id, name, description, requirements_json, builtin, created_at, updated_at)
                   VALUES (?, ?, ?, ?, 1, ?, ?)""",
                (
                    profile["id"],
                    profile["name"],
                    profile["description"],
                    _canonical_json(profile["requirements"]),
                    ts,
                    ts,
                ),
            )
        if owns:
            conn.commit()
    finally:
        if owns:
            conn.close()


def _safe_int(value: Any, *, field: str, minimum: int | None = None, maximum: int | None = None) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be an integer.")
    try:
        num = int(value)
    except (TypeError, ValueError) as err:
        raise ValueError(f"{field} must be an integer.") from err
    if minimum is not None and num < minimum:
        raise ValueError(f"{field} must be at least {minimum}.")
    if maximum is not None and num > maximum:
        raise ValueError(f"{field} must be at most {maximum}.")
    return num


def _safe_bool_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int) and value in (0, 1):
        return value
    raw = str(value).strip().lower()
    if raw in {"1", "true", "yes"}:
        return 1
    if raw in {"0", "false", "no"}:
        return 0
    raise ValueError("Expected a boolean value.")


def _normalize_packages(raw: Any) -> list[dict[str, Any]]:
    if not raw:
        return []
    if not isinstance(raw, list):
        raise ValueError("packages must be a list of package records.")
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        pkg = str(item.get("package") or "").strip()
        if not pkg:
            continue
        entry: dict[str, Any] = {
            "package": pkg,
            "name": str(item.get("name") or pkg).strip(),
            "app_version": str(item.get("app_version") or item.get("version") or "").strip(),
            "app_build": str(item.get("app_build") or item.get("build") or "").strip(),
        }
        if item.get("kind") is not None:
            entry["kind"] = str(item.get("kind") or "")
        out.append(entry)
    return out


def _infer_environment_kind(raw: dict[str, Any]) -> str:
    explicit = str(raw.get("environment_kind") or "").strip().lower()
    if explicit in VALID_ENV_KINDS:
        return explicit
    serial_low = str(raw.get("serial") or "").strip().casefold()
    transport_low = str(raw.get("transport") or raw.get("connection_type") or "").strip().casefold()
    origin_low = str(raw.get("device_origin") or "").strip().casefold()
    recorded_low = str(raw.get("recorded_device_kind") or "").strip().casefold()
    form_low = str(raw.get("form_factor") or "").strip().casefold()
    qemu = str(raw.get("ro.kernel.qemu") or raw.get("kernel_qemu") or "").strip()
    is_synthetic = bool(
        raw.get("is_synthetic")
        or origin_low == "synthetic"
        or recorded_low == "synthetic"
        or transport_low == "simulated fixture"
    )
    if (
        serial_low.startswith("emulator-")
        or transport_low == "emulator"
        or recorded_low == "emulator"
        or form_low == "virtual"
        or is_synthetic
        or qemu == "1"
    ):
        return "virtual"
    if (
        origin_low == "physical"
        or recorded_low == "physical"
        or raw.get("physical_identity_observed") is True
    ):
        return "physical"
    return "unknown"


def _row_to_device(row: sqlite3.Row) -> dict[str, Any]:
    packages = json.loads(row["packages_json"] or "[]")
    details = json.loads(row["details_json"] or "{}")
    charging_val = row["charging"]
    return {
        "id": str(row["id"]),
        "friendly_name": str(row["friendly_name"] or ""),
        "environment_kind": str(row["environment_kind"] or "unknown"),
        "serial": str(row["serial"] or ""),
        "manufacturer": str(row["manufacturer"] or ""),
        "model": str(row["model"] or ""),
        "android_version": str(row["android_version"] or ""),
        "build_fingerprint": str(row["build_fingerprint"] or ""),
        "connection_type": str(row["connection_type"] or ""),
        "availability": str(row["availability"] or "offline"),
        "battery_pct": row["battery_pct"],
        "charging": None if charging_val is None else bool(charging_val),
        "storage_free_mb": row["storage_free_mb"],
        "resolution": str(row["resolution"] or ""),
        "locale": str(row["locale"] or ""),
        "timezone": str(row["timezone"] or ""),
        "clock_offset_ms": row["clock_offset_ms"],
        "prep_profile_id": str(row["prep_profile_id"] or ""),
        "appium_port": row["appium_port"],
        "active_lease_id": str(row["active_lease_id"] or ""),
        "last_seen_at": str(row["last_seen_at"] or ""),
        "notes": str(row["notes"] or ""),
        "archived": bool(row["archived"]),
        "packages": copy.deepcopy(packages),
        "details": copy.deepcopy(details),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _row_to_profile(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "description": str(row["description"] or ""),
        "requirements": json.loads(row["requirements_json"] or "{}"),
        "builtin": bool(row["builtin"]),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _row_to_lease(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "owner": str(row["owner"]),
        "appium_port": row["appium_port"],
        "status": str(row["status"]),
        "created_at": str(row["created_at"] or ""),
        "expires_at": str(row["expires_at"] or ""),
        "released_at": str(row["released_at"] or ""),
        "release_reason": str(row["release_reason"] or ""),
    }


def _row_to_snapshot(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "reason": str(row["reason"] or "manual"),
        "captured_at": str(row["captured_at"] or ""),
        "sha256": str(row["sha256"] or ""),
        "snapshot": copy.deepcopy(json.loads(row["snapshot_json"] or "{}")),
    }


def _build_snapshot_payload(device: dict[str, Any], *, reason: str, captured_at: str) -> dict[str, Any]:
    return copy.deepcopy({
        "device_id": device["id"],
        "friendly_name": device["friendly_name"],
        "environment_kind": device["environment_kind"],
        "serial": device["serial"],
        "manufacturer": device["manufacturer"],
        "model": device["model"],
        "android_version": device["android_version"],
        "build_fingerprint": device["build_fingerprint"],
        "connection_type": device["connection_type"],
        "availability": device["availability"],
        "battery_pct": device["battery_pct"],
        "charging": device["charging"],
        "storage_free_mb": device["storage_free_mb"],
        "resolution": device["resolution"],
        "locale": device["locale"],
        "timezone": device["timezone"],
        "clock_offset_ms": device["clock_offset_ms"],
        "prep_profile_id": device["prep_profile_id"],
        "appium_port": device["appium_port"],
        "active_lease_id": device["active_lease_id"],
        "last_seen_at": device["last_seen_at"],
        "archived": device["archived"],
        "packages": device["packages"],
        "reason": reason,
        "captured_at": captured_at,
    })


def _insert_snapshot_locked(db: sqlite3.Connection, device: dict[str, Any], *, reason: str) -> dict[str, Any]:
    snap_id = f"fsnap-{uuid.uuid4().hex[:12]}"
    captured_at = _iso_utc()
    payload = _build_snapshot_payload(device, reason=reason, captured_at=captured_at)
    canonical = _canonical_json(payload)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    db.execute(
        """INSERT INTO farm_env_snapshots
           (id, device_id, reason, captured_at, snapshot_json, sha256)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (snap_id, device["id"], reason, captured_at, canonical, digest),
    )
    return {
        "id": snap_id,
        "device_id": device["id"],
        "reason": reason,
        "captured_at": captured_at,
        "sha256": digest,
        "snapshot": copy.deepcopy(payload),
    }


def _require_device_row(db: sqlite3.Connection, device_id: str) -> sqlite3.Row:
    did = str(device_id or "").strip()
    if not did:
        raise ValueError("Device ID is required.")
    row = db.execute("SELECT * FROM farm_devices WHERE id = ?", (did,)).fetchone()
    if not row:
        raise LookupError(f"Farm device '{did}' was not found.")
    return row


def list_profiles() -> list[dict[str, Any]]:
    with wb.transaction() as db:
        ensure_schema(db)
        rows = db.execute(
            "SELECT * FROM farm_prep_profiles ORDER BY builtin DESC, name ASC"
        ).fetchall()
    return [_row_to_profile(r) for r in rows]


def list_devices(
    *,
    include_archived: bool = False,
    environment_kind: str = "",
    availability: str = "",
    search: str = "",
) -> list[dict[str, Any]]:
    reap_stale_leases()
    clauses: list[str] = []
    params: list[Any] = []
    if not include_archived:
        clauses.append("archived = 0")
    kind = str(environment_kind or "").strip().lower()
    if kind and kind != "all":
        if kind not in VALID_ENV_KINDS:
            raise ValueError(f"Unsupported environment_kind: {kind!r}.")
        clauses.append("environment_kind = ?")
        params.append(kind)
    avail = str(availability or "").strip().lower()
    if avail and avail != "all":
        if avail not in VALID_AVAILABILITIES:
            raise ValueError(f"Unsupported availability: {avail!r}.")
        clauses.append("availability = ?")
        params.append(avail)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with wb.transaction() as db:
        ensure_schema(db)
        rows = db.execute(
            f"SELECT * FROM farm_devices {where_sql} ORDER BY archived ASC, last_seen_at DESC, friendly_name ASC",
            params,
        ).fetchall()
    items = [_row_to_device(r) for r in rows]
    needle = str(search or "").strip().casefold()
    if needle:
        items = [
            d for d in items
            if any(
                needle in str(d.get(k) or "").casefold()
                for k in ("id", "friendly_name", "serial", "manufacturer", "model", "android_version", "connection_type", "notes")
            )
        ]
    return items


def get_device(device_id: str) -> dict[str, Any]:
    with wb.transaction() as db:
        ensure_schema(db)
        return _row_to_device(_require_device_row(db, device_id))


def register_device(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Device payload must be a JSON object.")
    raw_id = str(payload.get("id") or "").strip()
    dev_id = raw_id or f"farm-{uuid.uuid4().hex[:12]}"
    if len(dev_id) > 80 or not re.fullmatch(r"[A-Za-z0-9._:-]+", dev_id):
        raise ValueError("Device ID must contain only letters, numbers, '.', '_', ':', or '-'.")
    friendly_name = str(payload.get("friendly_name") or payload.get("alias") or payload.get("model") or dev_id).strip()
    if not friendly_name or len(friendly_name) > 100:
        raise ValueError("Enter a friendly name between 1 and 100 characters.")
    env_kind = _infer_environment_kind(payload)
    availability = str(payload.get("availability") or "offline").strip().lower()
    if availability not in VALID_AVAILABILITIES:
        raise ValueError(f"Unsupported availability: {availability!r}.")
    if availability == "busy":
        raise ValueError("New devices cannot be registered directly as busy.")
    archived = 1 if (payload.get("archived") is True or availability == "archived") else 0
    if archived:
        availability = "archived"
    battery_pct = _safe_int(payload.get("battery_pct"), field="battery_pct", minimum=0, maximum=100)
    charging = _safe_bool_int(payload.get("charging"))
    storage_free_mb = _safe_int(payload.get("storage_free_mb"), field="storage_free_mb", minimum=0)
    clock_offset_ms = _safe_int(payload.get("clock_offset_ms"), field="clock_offset_ms")
    packages = _normalize_packages(payload.get("packages"))
    details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    prep_profile_id = str(payload.get("prep_profile_id") or "").strip()
    ts = _iso_utc()
    last_seen_at = str(payload.get("last_seen_at") or (ts if availability == "ready" else "")).strip()

    with wb.transaction() as db:
        ensure_schema(db)
        if db.execute("SELECT 1 FROM farm_devices WHERE id = ?", (dev_id,)).fetchone():
            raise wb.ConflictError(f"Farm device '{dev_id}' already exists.")
        if prep_profile_id and not db.execute("SELECT 1 FROM farm_prep_profiles WHERE id = ?", (prep_profile_id,)).fetchone():
            raise ValueError(f"Prep profile '{prep_profile_id}' was not found.")
        db.execute(
            """INSERT INTO farm_devices (
                id, friendly_name, environment_kind, serial, manufacturer, model,
                android_version, build_fingerprint, connection_type, availability,
                battery_pct, charging, storage_free_mb, resolution, locale, timezone,
                clock_offset_ms, prep_profile_id, appium_port, active_lease_id,
                last_seen_at, notes, archived, packages_json, details_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '', ?, ?, ?, ?, ?, ?, ?)""",
            (
                dev_id,
                friendly_name,
                env_kind,
                str(payload.get("serial") or "").strip()[:120],
                str(payload.get("manufacturer") or "").strip()[:80],
                str(payload.get("model") or "").strip()[:120],
                str(payload.get("android_version") or payload.get("android") or "").strip()[:40],
                str(payload.get("build_fingerprint") or payload.get("android_build") or "").strip()[:240],
                str(payload.get("connection_type") or payload.get("transport") or "").strip()[:60],
                availability,
                battery_pct,
                charging,
                storage_free_mb,
                str(payload.get("resolution") or "").strip()[:40],
                str(payload.get("locale") or "").strip()[:40],
                str(payload.get("timezone") or "").strip()[:80],
                clock_offset_ms,
                prep_profile_id,
                last_seen_at,
                str(payload.get("notes") or "").strip()[:1200],
                archived,
                _canonical_json(packages),
                _canonical_json(details),
                ts,
                ts,
            ),
        )
        device = _row_to_device(_require_device_row(db, dev_id))
        _insert_snapshot_locked(db, device, reason="register")
    return device


def update_device(device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Update payload must be a JSON object.")
    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        updates: dict[str, Any] = {}
        if "friendly_name" in payload or "alias" in payload:
            raw_name = payload.get("friendly_name") if "friendly_name" in payload else payload.get("alias")
            name = str(raw_name or "").strip()
            if not name or len(name) > 100:
                raise ValueError("Enter a friendly name between 1 and 100 characters.")
            updates["friendly_name"] = name
        if "environment_kind" in payload:
            kind = str(payload.get("environment_kind") or "").strip().lower()
            if kind not in VALID_ENV_KINDS:
                raise ValueError(f"Unsupported environment_kind: {kind!r}.")
            updates["environment_kind"] = kind
        if "availability" in payload:
            avail = str(payload.get("availability") or "").strip().lower()
            if avail not in VALID_AVAILABILITIES:
                raise ValueError(f"Unsupported availability: {avail!r}.")
            updates["availability"] = avail
            if avail == "archived":
                updates["archived"] = 1
        if "serial" in payload:
            updates["serial"] = str(payload.get("serial") or "").strip()[:120]
        if "manufacturer" in payload:
            updates["manufacturer"] = str(payload.get("manufacturer") or "").strip()[:80]
        if "model" in payload:
            updates["model"] = str(payload.get("model") or "").strip()[:120]
        if "android_version" in payload:
            updates["android_version"] = str(payload.get("android_version") or "").strip()[:40]
        if "build_fingerprint" in payload:
            updates["build_fingerprint"] = str(payload.get("build_fingerprint") or "").strip()[:240]
        if "connection_type" in payload:
            updates["connection_type"] = str(payload.get("connection_type") or "").strip()[:60]
        if "battery_pct" in payload:
            updates["battery_pct"] = _safe_int(payload.get("battery_pct"), field="battery_pct", minimum=0, maximum=100)
        if "charging" in payload:
            updates["charging"] = _safe_bool_int(payload.get("charging"))
        if "storage_free_mb" in payload:
            updates["storage_free_mb"] = _safe_int(payload.get("storage_free_mb"), field="storage_free_mb", minimum=0)
        if "resolution" in payload:
            updates["resolution"] = str(payload.get("resolution") or "").strip()[:40]
        if "locale" in payload:
            updates["locale"] = str(payload.get("locale") or "").strip()[:40]
        if "timezone" in payload:
            updates["timezone"] = str(payload.get("timezone") or "").strip()[:80]
        if "clock_offset_ms" in payload:
            updates["clock_offset_ms"] = _safe_int(payload.get("clock_offset_ms"), field="clock_offset_ms")
        if "prep_profile_id" in payload:
            pid = str(payload.get("prep_profile_id") or "").strip()
            if pid and not db.execute("SELECT 1 FROM farm_prep_profiles WHERE id = ?", (pid,)).fetchone():
                raise ValueError(f"Prep profile '{pid}' was not found.")
            updates["prep_profile_id"] = pid
        if "notes" in payload:
            notes = str(payload.get("notes") or "").strip()
            if len(notes) > 1200:
                raise ValueError("Keep notes within 1,200 characters.")
            updates["notes"] = notes
        if "packages" in payload:
            updates["packages_json"] = _canonical_json(_normalize_packages(payload.get("packages")))
        if "details" in payload:
            if not isinstance(payload.get("details"), dict):
                raise ValueError("details must be a JSON object.")
            merged = {**current["details"], **payload["details"]}
            updates["details_json"] = _canonical_json(merged)
        if "archived" in payload:
            arch = 1 if payload.get("archived") else 0
            updates["archived"] = arch
            if arch:
                updates["availability"] = "archived"
            elif current["archived"] and "availability" not in updates:
                updates["availability"] = "offline"
        if updates:
            updates["updated_at"] = _iso_utc()
            cols = ", ".join(f"{k} = ?" for k in updates)
            db.execute(
                f"UPDATE farm_devices SET {cols} WHERE id = ?",
                [*updates.values(), device_id],
            )
        updated = _row_to_device(_require_device_row(db, device_id))
        if payload.get("capture_snapshot") is True:
            _insert_snapshot_locked(db, updated, reason=str(payload.get("snapshot_reason") or "manual"))
    return updated


def archive_device(device_id: str, *, archived: bool = True, force: bool = False) -> dict[str, Any]:
    reap_stale_leases()
    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        if archived and current["active_lease_id"]:
            if not force:
                raise LeaseConflictError(
                    f"Device '{current['friendly_name'] or device_id}' holds active lease '{current['active_lease_id']}'. "
                    "Release the lease before archiving."
                )
            ts_rel = _iso_utc()
            db.execute(
                """UPDATE farm_leases
                      SET status = 'released', released_at = ?, release_reason = 'device_archived'
                    WHERE id = ? AND status = 'active'""",
                (ts_rel, current["active_lease_id"]),
            )
            _free_pool_port_locked(db, current["appium_port"], lease_id=current["active_lease_id"], ts=ts_rel)
        ts = _iso_utc()
        if archived:
            db.execute(
                """UPDATE farm_devices
                      SET archived = 1, availability = 'archived', active_lease_id = '', appium_port = NULL, updated_at = ?
                    WHERE id = ?""",
                (ts, device_id),
            )
        else:
            restored_avail = "offline"
            if current["details"].get("last_state") == "device":
                restored_avail = "ready"
            db.execute(
                """UPDATE farm_devices
                      SET archived = 0, availability = ?, updated_at = ?
                    WHERE id = ?""",
                (restored_avail, ts, device_id),
            )
        updated = _row_to_device(_require_device_row(db, device_id))
        _insert_snapshot_locked(db, updated, reason="archive" if archived else "restore")
    return updated


def _parse_dumpsys_battery(text: str) -> dict[str, Any]:
    level: int | None = None
    ac = usb = wireless = False
    status_code = ""
    for line in (text or "").splitlines():
        s = line.strip()
        if ":" not in s:
            continue
        key, val = (part.strip() for part in s.split(":", 1))
        key_low = key.lower()
        if key_low == "level":
            try:
                parsed = int(val)
                if 0 <= parsed <= 100:
                    level = parsed
            except ValueError:
                pass
        elif key_low == "ac powered":
            ac = val.lower() == "true"
        elif key_low == "usb powered":
            usb = val.lower() == "true"
        elif key_low == "wireless powered":
            wireless = val.lower() == "true"
        elif key_low == "status":
            status_code = val
    if ac or usb or wireless or status_code in {"2", "5"}:
        charging: bool | None = True
    elif status_code in {"3", "4"}:
        charging = False
    else:
        charging = None
    return {"battery_pct": level, "charging": charging}


def _parse_df_free_mb(text: str) -> int | None:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(lines) < 2:
        return None
    header = lines[0].lower()
    row = lines[-1].split()
    if len(row) < 4:
        return None
    divisor = 1024 if ("1k-blocks" in header or "1024-blocks" in header) else 1
    digits = re.sub(r"[^0-9]", "", row[3])
    if not digits:
        return None
    return max(0, int(digits) // divisor)


def _probe_battery(serial: str) -> dict[str, Any]:
    if not serial:
        return {"battery_pct": None, "charging": None}
    try:
        output = wb._adb("-s", serial, "shell", "dumpsys", "battery", timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"battery_pct": None, "charging": None}
    return _parse_dumpsys_battery(output)


def _probe_storage_free_mb(serial: str) -> int | None:
    if not serial:
        return None
    try:
        output = wb._adb("-s", serial, "shell", "df", "-k", "/data", timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return _parse_df_free_mb(output)


def _probe_resolution(serial: str) -> str:
    if not serial:
        return ""
    try:
        output = wb._adb("-s", serial, "shell", "wm", "size", timeout=5)
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    match = re.search(r"(\d{3,5}x\d{3,5})", output)
    return match.group(1) if match else ""


def _probe_build_fingerprint(serial: str) -> str:
    if not serial:
        return ""
    for prop in ("ro.build.fingerprint", "ro.system.build.fingerprint"):
        try:
            value = str(wb._adb("-s", serial, "shell", "getprop", prop, timeout=5) or "").strip()
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
        if value:
            return value[:240]
    return ""


def refresh_inventory(*, probe_adb: bool = True, create_snapshots: bool = True) -> dict[str, Any]:
    """Sync device inventory from workbench/ADB safely, capturing snapshots when requested."""
    reap_stale_leases()
    warnings: list[str] = []
    adb_probed = False
    discovered: list[dict[str, Any]] = []

    if probe_adb and not wb.PREVIEW_ONLY:
        if not shutil.which("adb"):
            warnings.append("ADB was not found on PATH; showing saved inventory only.")
        else:
            adb_probed = True
            try:
                discovered = list(wb.discover_devices() or [])
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
                warnings.append(f"ADB discovery did not complete: {err}")

    if not discovered:
        try:
            discovered = list(wb.devices() or [])
        except (OSError, ValueError, sqlite3.Error) as err:
            warnings.append(f"Saved workbench inventory could not be read: {err}")
            discovered = []

    ts = _iso_utc()
    seen_ids: set[str] = set()
    refreshed_count = 0

    with wb.transaction() as db:
        ensure_schema(db)
        existing_rows = {
            str(r["id"]): _row_to_device(r)
            for r in db.execute("SELECT * FROM farm_devices").fetchall()
        }

        for raw in discovered:
            did = str(raw.get("id") or "").strip()
            if not did:
                continue
            seen_ids.add(did)
            existing = existing_rows.get(did)
            serial = str(raw.get("serial") or (existing["serial"] if existing else "")).strip()
            state = str(raw.get("state") or "offline").strip().lower()
            is_online = state == "device"
            is_synthetic = bool(
                raw.get("is_synthetic")
                or str(raw.get("device_origin") or "").strip().lower() == "synthetic"
                or str(raw.get("transport") or "").strip().casefold() == "simulated fixture"
            )
            env_kind = _infer_environment_kind(raw)
            if existing and existing["environment_kind"] != "unknown" and env_kind == "unknown":
                env_kind = existing["environment_kind"]

            battery_val = raw.get("battery")
            if battery_val is None and existing:
                battery_val = existing["battery_pct"]
            battery_pct = None
            if isinstance(battery_val, int) and 0 <= battery_val <= 100:
                battery_pct = battery_val

            charging_val = existing["charging"] if existing else None
            storage_free_mb = existing["storage_free_mb"] if existing else None
            resolution = existing["resolution"] if existing else ""
            probed_fp = ""
            if adb_probed and is_online and serial and not is_synthetic:
                batt_probe = _probe_battery(serial)
                if batt_probe["battery_pct"] is not None:
                    battery_pct = batt_probe["battery_pct"]
                if batt_probe["charging"] is not None:
                    charging_val = batt_probe["charging"]
                probed_storage = _probe_storage_free_mb(serial)
                if probed_storage is not None:
                    storage_free_mb = probed_storage
                probed_res = _probe_resolution(serial)
                if probed_res:
                    resolution = probed_res
                if not raw.get("build_fingerprint"):
                    probed_fp = _probe_build_fingerprint(serial)

            raw_offset = raw.get("manual_clock_offset_ms")
            if raw_offset is None:
                raw_offset = raw.get("clock_offset_ms")
            clock_offset_ms = (
                int(raw_offset)
                if isinstance(raw_offset, (int, float)) and not isinstance(raw_offset, bool)
                else (existing["clock_offset_ms"] if existing else None)
            )
            timezone_val = str(
                raw.get("manual_timezone")
                or raw.get("timezone")
                or (existing["timezone"] if existing else "")
            ).strip()
            locale_val = str(raw.get("locale") or (existing["locale"] if existing else "")).strip()
            packages = _normalize_packages(raw.get("packages")) if isinstance(raw.get("packages"), list) else (
                existing["packages"] if existing else []
            )
            friendly_name = (
                existing["friendly_name"]
                if existing and existing["friendly_name"]
                else str(raw.get("alias") or raw.get("model") or did).strip()
            )
            notes = existing["notes"] if existing else str(raw.get("notes") or "").strip()
            prep_profile_id = existing["prep_profile_id"] if existing else ""
            archived = existing["archived"] if existing else False
            active_lease_id = existing["active_lease_id"] if existing else ""
            appium_port = existing["appium_port"] if existing else None

            if archived:
                availability = "archived"
            elif active_lease_id:
                availability = "busy"
            elif is_online:
                availability = "ready"
            else:
                availability = "offline"

            details = {
                **(existing["details"] if existing else {}),
                "last_state": state,
                "device_origin": str(raw.get("device_origin") or ""),
                "recorded_device_kind": str(raw.get("recorded_device_kind") or ""),
                "is_synthetic": is_synthetic,
                "origin_provenance": str(raw.get("origin_provenance") or ""),
                "source": "workbench_sync",
            }
            build_fp = str(
                raw.get("build_fingerprint")
                or probed_fp
                or raw.get("android_build")
                or raw.get("os_build")
                or (existing["build_fingerprint"] if existing else "")
            ).strip()
            android_ver = str(
                raw.get("android")
                or raw.get("os_version")
                or (existing["android_version"] if existing else "")
            ).strip()
            connection_type = str(
                raw.get("transport") or (existing["connection_type"] if existing else "")
            ).strip()
            last_seen = str(raw.get("last_seen") or (ts if is_online else (existing["last_seen_at"] if existing else "")))

            if existing:
                db.execute(
                    """UPDATE farm_devices SET
                        friendly_name = ?, environment_kind = ?, serial = ?, manufacturer = ?,
                        model = ?, android_version = ?, build_fingerprint = ?, connection_type = ?,
                        availability = ?, battery_pct = ?, charging = ?, storage_free_mb = ?,
                        resolution = ?, locale = ?, timezone = ?, clock_offset_ms = ?,
                        last_seen_at = ?, packages_json = ?, details_json = ?, updated_at = ?
                       WHERE id = ?""",
                    (
                        friendly_name,
                        env_kind,
                        serial,
                        str(raw.get("manufacturer") or existing["manufacturer"]).strip(),
                        str(raw.get("model") or existing["model"]).strip(),
                        android_ver,
                        build_fp,
                        connection_type,
                        availability,
                        battery_pct,
                        None if charging_val is None else (1 if charging_val else 0),
                        storage_free_mb,
                        resolution,
                        locale_val,
                        timezone_val,
                        clock_offset_ms,
                        last_seen,
                        _canonical_json(packages),
                        _canonical_json(details),
                        ts,
                        did,
                    ),
                )
            else:
                db.execute(
                    """INSERT INTO farm_devices (
                        id, friendly_name, environment_kind, serial, manufacturer, model,
                        android_version, build_fingerprint, connection_type, availability,
                        battery_pct, charging, storage_free_mb, resolution, locale, timezone,
                        clock_offset_ms, prep_profile_id, appium_port, active_lease_id,
                        last_seen_at, notes, archived, packages_json, details_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '', ?, ?, 0, ?, ?, ?, ?)""",
                    (
                        did,
                        friendly_name,
                        env_kind,
                        serial,
                        str(raw.get("manufacturer") or "").strip(),
                        str(raw.get("model") or "").strip(),
                        android_ver,
                        build_fp,
                        connection_type,
                        availability,
                        battery_pct,
                        None if charging_val is None else (1 if charging_val else 0),
                        storage_free_mb,
                        resolution,
                        locale_val,
                        timezone_val,
                        clock_offset_ms,
                        prep_profile_id,
                        last_seen,
                        notes,
                        _canonical_json(packages),
                        _canonical_json(details),
                        ts,
                        ts,
                    ),
                )
            refreshed_count += 1
            if create_snapshots:
                updated_dev = _row_to_device(_require_device_row(db, did))
                _insert_snapshot_locked(db, updated_dev, reason="refresh")

        # Mark previously workbench-synced devices offline if ADB discovery ran and did not return them.
        if adb_probed:
            for did, existing in existing_rows.items():
                if did in seen_ids or existing["archived"] or existing["active_lease_id"]:
                    continue
                if existing["details"].get("source") == "workbench_sync" and existing["availability"] != "offline":
                    new_details = {**existing["details"], "last_state": "offline"}
                    db.execute(
                        """UPDATE farm_devices
                              SET availability = 'offline', details_json = ?, updated_at = ?
                            WHERE id = ?""",
                        (_canonical_json(new_details), ts, did),
                    )
                    if create_snapshots:
                        updated_dev = _row_to_device(_require_device_row(db, did))
                        _insert_snapshot_locked(db, updated_dev, reason="refresh")

    return {
        "devices": list_devices(include_archived=True),
        "refreshed_count": refreshed_count,
        "adb_probed": adb_probed,
        "warnings": warnings,
        "refreshed_at": ts,
    }


def _load_catalog_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        rows = list(wb.catalog() or [])
    except (OSError, ValueError, KeyError, TypeError):
        rows = []
    if rows:
        return rows
    try:
        defs = action_catalog.definitions(wb.RESEARCH) or {}
    except (OSError, ValueError, KeyError, TypeError):
        return []
    fallback: list[dict[str, Any]] = []
    for app_id, definition in defs.items():
        if not isinstance(definition, dict):
            continue
        version_pin = str(definition.get("version") or "").strip()
        fallback.append({
            "id": str(app_id),
            "name": str(definition.get("name") or app_id),
            "package": str(definition.get("package") or "").strip(),
            "pins": [version_pin] if version_pin else [],
            "tested_version": str(definition.get("tested_version") or "").strip(),
            "builder_version": version_pin,
            "action_count": len(definition.get("actions") or []),
        })
    return sorted(fallback, key=lambda r: r["name"].casefold())


def get_app_compatibility(device_id: str) -> dict[str, Any]:
    """Compare installed apps on a device against catalog pins."""
    device = get_device(device_id)
    installed_by_pkg = {
        str(app.get("package") or "").strip(): app
        for app in device["packages"]
        if str(app.get("package") or "").strip()
    }
    catalog_rows = _load_catalog_rows()
    catalog_pkgs = {str(r.get("package") or "").strip() for r in catalog_rows if r.get("package")}
    apps_out: list[dict[str, Any]] = []
    summary = {
        "installed": 0,
        "version_difference": 0,
        "untested": 0,
        "unavailable": 0,
    }

    for entry in catalog_rows:
        pkg = str(entry.get("package") or "").strip()
        pins = [str(p).strip() for p in (entry.get("pins") or []) if str(p).strip()]
        builder_ver = str(entry.get("builder_version") or "").strip()
        tested_ver = str(entry.get("tested_version") or "").strip()
        installed = installed_by_pkg.get(pkg) if pkg else None
        installed_ver = str((installed or {}).get("app_version") or "").strip()
        installed_build = str((installed or {}).get("app_build") or "").strip()

        if not installed:
            status = "Unavailable"
            pin_match: bool | None = False
            detail = "Not present in this device's saved package inventory."
            summary["unavailable"] += 1
        elif pins:
            if installed_ver and installed_ver in pins:
                status = "Installed"
                pin_match = True
                detail = f"Matches declared pin ({installed_ver})."
                summary["installed"] += 1
            elif installed_ver:
                status = "Version difference"
                pin_match = False
                detail = f"Installed {installed_ver}; pinned {', '.join(pins)}."
                summary["version_difference"] += 1
            else:
                status = "Untested"
                pin_match = None
                detail = "Installed, but app version is not recorded."
                summary["untested"] += 1
        else:
            status = "Untested"
            pin_match = None
            detail = (
                f"Installed ({installed_ver}); no declared pin in catalogue."
                if installed_ver
                else "Installed; no declared pin or version recorded."
            )
            summary["untested"] += 1

        apps_out.append({
            "app_id": str(entry.get("id") or ""),
            "name": str(entry.get("name") or pkg or entry.get("id") or ""),
            "package": pkg,
            "status": status,
            "pin_match": pin_match,
            "installed_version": installed_ver,
            "installed_build": installed_build,
            "pins": pins,
            "tested_version": tested_ver,
            "builder_version": builder_ver,
            "action_count": int(entry.get("action_count") or 0),
            "detail": detail,
        })

    other_installed = [
        copy.deepcopy(app)
        for pkg, app in sorted(installed_by_pkg.items())
        if pkg not in catalog_pkgs
    ]

    return {
        "device_id": device["id"],
        "device_name": device["friendly_name"] or device["model"] or device["id"],
        "checked_at": _iso_utc(),
        "total_catalog": len(apps_out),
        "summary": summary,
        "apps": apps_out,
        "other_installed": other_installed,
    }


def evaluate_prep_profile(device_id: str, profile_id: str = "") -> dict[str, Any]:
    """Compare live farm device state against a named prep profile."""
    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        chosen_id = str(profile_id or device["prep_profile_id"] or _BUILTIN_PROFILES[0]["id"]).strip()
        prow = db.execute("SELECT * FROM farm_prep_profiles WHERE id = ?", (chosen_id,)).fetchone()
        if not prow:
            raise LookupError(f"Prep profile '{chosen_id}' was not found.")
        profile = _row_to_profile(prow)

    req = profile["requirements"]
    installed_pkgs = {str(p.get("package") or "").strip() for p in device["packages"] if p.get("package")}
    checks: list[dict[str, Any]] = []

    def add_check(check_id: str, label: str, required: bool, status: str, expected: str, actual: str, detail: str) -> None:
        checks.append({
            "id": check_id,
            "label": label,
            "required": required,
            "status": status,
            "expected": expected,
            "actual": actual,
            "detail": detail,
        })

    kind = device["environment_kind"]
    if req.get("require_known_kind"):
        add_check(
            "environment_kind",
            "Device kind identified",
            True,
            "pass" if kind in {"physical", "virtual"} else "fail",
            "physical or virtual",
            kind,
            "Environment kind confirmed." if kind in {"physical", "virtual"} else "Set kind to Physical or Virtual.",
        )

    avail = device["availability"]
    if req.get("require_online"):
        if avail == "archived":
            add_check("online", "Device availability", True, "fail", "ready", avail, "Restore this device from archive first.")
        elif avail in {"ready", "busy"}:
            add_check("online", "Device availability", True, "pass", "ready or busy", avail, "Device is reachable.")
        else:
            add_check("online", "Device availability", True, "fail", "ready", avail, "Device is offline or needs preparation.")

    min_batt = req.get("min_battery_pct")
    if isinstance(min_batt, int):
        batt = device["battery_pct"]
        charging = bool(device["charging"])
        if batt is None:
            is_virtual = kind == "virtual"
            add_check(
                "battery",
                "Battery headroom",
                not is_virtual,
                "warn" if is_virtual else "unknown",
                f">= {min_batt}% or charging",
                "Not reported",
                "Emulators often omit battery reporting." if is_virtual else "Refresh device while connected to read battery level.",
            )
        elif batt >= min_batt or charging:
            add_check(
                "battery",
                "Battery headroom",
                True,
                "pass",
                f">= {min_batt}% or charging",
                f"{batt}%{' (charging)' if charging else ''}",
                "Power headroom meets profile threshold.",
            )
        else:
            add_check(
                "battery",
                "Battery headroom",
                True,
                "fail",
                f">= {min_batt}% or charging",
                f"{batt}%",
                "Charge the handset before starting a session.",
            )

    min_storage = req.get("min_storage_free_mb")
    if isinstance(min_storage, int):
        free_mb = device["storage_free_mb"]
        if free_mb is None:
            add_check(
                "storage",
                "Free storage",
                False,
                "unknown",
                f">= {min_storage} MB",
                "Not reported",
                "Connect over ADB and refresh to measure /data free space.",
            )
        elif free_mb >= min_storage:
            add_check(
                "storage",
                "Free storage",
                True,
                "pass",
                f">= {min_storage} MB",
                f"{free_mb} MB",
                "Storage headroom is sufficient.",
            )
        else:
            add_check(
                "storage",
                "Free storage",
                True,
                "fail",
                f">= {min_storage} MB",
                f"{free_mb} MB",
                "Free up device storage before running captures.",
            )

    max_offset = req.get("max_clock_offset_ms")
    if isinstance(max_offset, int):
        offset = device["clock_offset_ms"]
        if offset is None:
            add_check(
                "clock_offset",
                "Clock alignment",
                True,
                "unknown",
                f"within ±{max_offset} ms",
                "Not measured",
                "Refresh while connected to measure clock offset against host.",
            )
        elif abs(offset) <= max_offset:
            add_check(
                "clock_offset",
                "Clock alignment",
                True,
                "pass",
                f"within ±{max_offset} ms",
                f"{offset:+d} ms",
                "Clock offset is within tolerance.",
            )
        else:
            add_check(
                "clock_offset",
                "Clock alignment",
                True,
                "fail",
                f"within ±{max_offset} ms",
                f"{offset:+d} ms",
                "Clock offset exceeds profile limit; resync or record override.",
            )

    loc_prefix = str(req.get("require_locale_prefix") or "").strip().lower()
    if loc_prefix:
        locale = device["locale"]
        if not locale:
            add_check("locale", "Device locale", False, "unknown", f"{loc_prefix}*", "Not reported", "Refresh to read persist.sys.locale.")
        elif locale.lower().startswith(loc_prefix):
            add_check("locale", "Device locale", True, "pass", f"{loc_prefix}*", locale, "Locale matches profile requirement.")
        else:
            add_check("locale", "Device locale", True, "fail", f"{loc_prefix}*", locale, f"Set device locale starting with '{loc_prefix}'.")

    if req.get("require_timezone"):
        tz = device["timezone"]
        add_check(
            "timezone",
            "Timezone recorded",
            False,
            "pass" if tz else "warn",
            "IANA timezone",
            tz or "Not recorded",
            "Timezone is recorded." if tz else "Record or refresh the device timezone.",
        )

    req_any = [str(p) for p in (req.get("required_packages_any") or []) if p]
    if req_any:
        found = sorted(installed_pkgs.intersection(req_any))
        add_check(
            "required_apps",
            "Required app present",
            True,
            "pass" if found else "fail",
            "Any of: " + ", ".join(req_any),
            ", ".join(found) if found else "None installed",
            "Required application is present." if found else "Install a supported browser before capture.",
        )

    rec_any = [str(p) for p in (req.get("recommended_packages_any") or []) if p]
    if rec_any:
        found = sorted(installed_pkgs.intersection(rec_any))
        add_check(
            "recommended_apps",
            "Recommended messaging app",
            False,
            "pass" if found else "warn",
            "Any of: " + ", ".join(rec_any),
            ", ".join(found) if found else "None installed",
            "Messaging app detected." if found else "No lab messaging app detected in saved inventory.",
        )

    required_checks = [c for c in checks if c["required"]]
    all_required_pass = bool(required_checks) and all(c["status"] == "pass" for c in required_checks)
    if device["archived"]:
        overall = "archived"
    elif avail == "offline":
        overall = "offline"
    elif all_required_pass:
        overall = "ready"
    else:
        overall = "needs_prep"

    return {
        "device_id": device["id"],
        "device_name": device["friendly_name"] or device["model"] or device["id"],
        "profile_id": profile["id"],
        "profile_name": profile["name"],
        "profile_description": profile["description"],
        "checked_at": _iso_utc(),
        "ready": all_required_pass and not device["archived"],
        "overall": overall,
        "checks": checks,
    }


def _is_port_busy(port: int) -> bool:
    """Return True if a loopback listener is currently bound on ``port``."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.25)
        try:
            sock.connect(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _probe_appium_http(port: int, timeout: float = 0.6) -> dict[str, Any]:
    url = f"http://127.0.0.1:{port}/status"
    try:
        with urlopen(url, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
        value = body.get("value") if isinstance(body, dict) else {}
        if not isinstance(value, dict):
            value = {}
        build = value.get("build") if isinstance(value.get("build"), dict) else {}
        return {
            "reachable": True,
            "ready": value.get("ready") is True,
            "version": str(build.get("version") or "")[:80],
            "message": str(value.get("message") or "")[:240],
        }
    except (URLError, OSError, ValueError, TypeError):
        return {"reachable": False, "ready": False, "version": "", "message": ""}


def _free_pool_port_locked(db: sqlite3.Connection, port: int | None, *, lease_id: str = "", ts: str = "") -> None:
    if port is None:
        return
    stamp = ts or _iso_utc()
    row = db.execute("SELECT state, lease_id, managed_pid FROM farm_appium_pool WHERE port = ?", (port,)).fetchone()
    if not row:
        return
    if lease_id and row["lease_id"] and row["lease_id"] != lease_id:
        return
    if row["state"] == "external":
        return
    if row["state"] == "managed" and row["managed_pid"] and wb.process_exists(row["managed_pid"]):
        db.execute(
            "UPDATE farm_appium_pool SET device_id = '', lease_id = '', updated_at = ? WHERE port = ?",
            (stamp, port),
        )
        return
    db.execute(
        """UPDATE farm_appium_pool
              SET state = 'free', device_id = '', lease_id = '', managed_pid = NULL, updated_at = ?
            WHERE port = ?""",
        (stamp, port),
    )


def _allocate_appium_port_locked(
    db: sqlite3.Connection,
    *,
    device_id: str = "",
    lease_id: str = "",
    preferred_port: int | None = None,
) -> int:
    ts = _iso_utc()
    existing_rows = {
        int(r["port"]): r
        for r in db.execute("SELECT * FROM farm_appium_pool").fetchall()
    }
    candidates = list(range(APPIUM_PORT_START, APPIUM_PORT_END + 1))
    if preferred_port is not None:
        if not APPIUM_PORT_START <= preferred_port <= APPIUM_PORT_END:
            raise ValueError(f"Appium port must be between {APPIUM_PORT_START} and {APPIUM_PORT_END}.")
        candidates = [preferred_port] + [p for p in candidates if p != preferred_port]

    for port in candidates:
        row = existing_rows.get(port)
        if row is not None and row["state"] in {"allocated", "managed", "external"}:
            if row["lease_id"] and row["lease_id"] != lease_id:
                continue
            if row["state"] == "external" or (row["state"] == "allocated" and row["lease_id"]):
                continue
            if row["state"] == "managed" and row["device_id"] and row["device_id"] != device_id:
                continue
        if _is_port_busy(port):
            status = _probe_appium_http(port)
            db.execute(
                """INSERT INTO farm_appium_pool
                   (port, state, device_id, lease_id, managed_pid, endpoint_url, last_status_json, updated_at)
                   VALUES (?, 'external', '', '', NULL, ?, ?, ?)
                   ON CONFLICT(port) DO UPDATE SET
                     state = CASE WHEN farm_appium_pool.state = 'managed' THEN 'managed' ELSE 'external' END,
                     last_status_json = excluded.last_status_json,
                     updated_at = excluded.updated_at""",
                (port, f"http://127.0.0.1:{port}", _canonical_json(status), ts),
            )
            continue

        db.execute(
            """INSERT INTO farm_appium_pool
               (port, state, device_id, lease_id, managed_pid, endpoint_url, last_status_json, updated_at)
               VALUES (?, 'allocated', ?, ?, NULL, ?, '{}', ?)
               ON CONFLICT(port) DO UPDATE SET
                 state = 'allocated',
                 device_id = excluded.device_id,
                 lease_id = excluded.lease_id,
                 updated_at = excluded.updated_at""",
            (port, device_id, lease_id, f"http://127.0.0.1:{port}", ts),
        )
        return port

    raise LeaseConflictError(f"No free Appium port is available in range {APPIUM_PORT_START}–{APPIUM_PORT_END}.")


def allocate_appium_port(*, device_id: str = "", lease_id: str = "", preferred_port: int | None = None) -> int:
    """Allocate a non-colliding Appium port in ``4723–4799``."""
    with wb.transaction() as db:
        ensure_schema(db)
        return _allocate_appium_port_locked(
            db,
            device_id=device_id,
            lease_id=lease_id,
            preferred_port=preferred_port,
        )


def start_managed_appium(port: int | None = None) -> dict[str, Any]:
    """Optional managed Appium launcher that tracks its own PID without touching external servers."""
    if wb.PREVIEW_ONLY:
        raise PermissionError("Managed Appium servers cannot be started in demonstration mode.")
    appium_bin = shutil.which("appium")
    if not appium_bin:
        raise ValueError("Appium executable was not found on PATH.")
    chosen = allocate_appium_port(preferred_port=port)
    if _is_port_busy(chosen):
        raise LeaseConflictError(f"Port {chosen} is already occupied by another process.")
    proc = subprocess.Popen(
        [appium_bin, "--address", "127.0.0.1", "--port", str(chosen)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
    )
    _MANAGED_APPIUM_PROCS[chosen] = proc
    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        db.execute(
            """UPDATE farm_appium_pool
                  SET state = 'managed', managed_pid = ?, updated_at = ?
                WHERE port = ?""",
            (proc.pid, ts, chosen),
        )
    return {
        "port": chosen,
        "endpoint_url": f"http://127.0.0.1:{chosen}",
        "state": "managed",
        "managed_pid": proc.pid,
        "started_at": ts,
    }


def stop_managed_appium(port: int) -> dict[str, Any]:
    """Stop only a Farm-managed Appium process; refuse to touch external servers."""
    target = _safe_int(port, field="port", minimum=APPIUM_PORT_START, maximum=APPIUM_PORT_END)
    if target is None:
        raise ValueError("Port is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_appium_pool WHERE port = ?", (target,)).fetchone()
        if not row or row["state"] != "managed" or not row["managed_pid"]:
            raise PermissionError(f"Port {target} is not a Farm-managed Appium process; refusing to stop it.")
        pid = int(row["managed_pid"])
        proc = _MANAGED_APPIUM_PROCS.pop(target, None)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        elif wb.process_exists(pid):
            raise PermissionError(f"Managed Appium PID {pid} is not owned by this process handle.")
        ts = _iso_utc()
        db.execute(
            """UPDATE farm_appium_pool
                  SET state = 'free', managed_pid = NULL, device_id = '', lease_id = '', updated_at = ?
                WHERE port = ?""",
            (ts, target),
        )
    return {"port": target, "stopped": True, "stopped_at": ts}


def appium_status(*, probe: bool = True) -> dict[str, Any]:
    """Return Appium pool allocations and optional live HTTP ``/status`` probe."""
    checked_at = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        rows = [dict(r) for r in db.execute("SELECT * FROM farm_appium_pool ORDER BY port ASC").fetchall()]

    ports_out: list[dict[str, Any]] = []
    seen_ports: set[int] = set()
    any_reachable = False

    if probe and not wb.PREVIEW_ONLY:
        probe_ports = sorted({APPIUM_PORT_START, *[int(r["port"]) for r in rows]})
        probed_map: dict[int, dict[str, Any]] = {}
        for p in probe_ports:
            st = _probe_appium_http(p)
            if st["reachable"]:
                any_reachable = True
            probed_map[p] = st
    else:
        probed_map = {}

    for row in rows:
        port = int(row["port"])
        seen_ports.add(port)
        stored_status = json.loads(row.get("last_status_json") or "{}")
        live_status = probed_map.get(port, stored_status)
        if live_status.get("reachable"):
            any_reachable = True
        ports_out.append({
            "port": port,
            "endpoint_url": str(row.get("endpoint_url") or f"http://127.0.0.1:{port}"),
            "state": str(row.get("state") or "free"),
            "device_id": str(row.get("device_id") or ""),
            "lease_id": str(row.get("lease_id") or ""),
            "managed_pid": row.get("managed_pid"),
            "reachable": bool(live_status.get("reachable")),
            "ready": bool(live_status.get("ready")),
            "version": str(live_status.get("version") or ""),
            "message": str(live_status.get("message") or ""),
            "updated_at": str(row.get("updated_at") or ""),
        })

    if APPIUM_PORT_START not in seen_ports:
        default_status = probed_map.get(APPIUM_PORT_START, {"reachable": False, "ready": False, "version": "", "message": ""})
        ports_out.insert(0, {
            "port": APPIUM_PORT_START,
            "endpoint_url": f"http://127.0.0.1:{APPIUM_PORT_START}",
            "state": "external" if default_status.get("reachable") else "free",
            "device_id": "",
            "lease_id": "",
            "managed_pid": None,
            "reachable": bool(default_status.get("reachable")),
            "ready": bool(default_status.get("ready")),
            "version": str(default_status.get("version") or ""),
            "message": (
                "Probing disabled in demonstration mode."
                if wb.PREVIEW_ONLY
                else str(default_status.get("message") or "")
            ),
            "updated_at": checked_at,
        })

    return {
        "checked_at": checked_at,
        "port_range": {"start": APPIUM_PORT_START, "end": APPIUM_PORT_END},
        "appium_on_path": bool(shutil.which("appium")),
        "preview_mode": bool(wb.PREVIEW_ONLY),
        "any_reachable": any_reachable,
        "ports": ports_out,
    }


def _restore_availability_after_lease(current: dict[str, Any]) -> str:
    if current["archived"]:
        return "archived"
    last_state = str(current["details"].get("last_state") or "").lower()
    if last_state == "device":
        return "ready"
    if current["details"].get("pre_lease_availability") in {"ready", "needs_prep", "offline"}:
        return str(current["details"]["pre_lease_availability"])
    return "offline"


def reap_stale_leases(*, now_iso: str = "") -> dict[str, Any]:
    """Expire leases past their ``expires_at`` timestamp and free their ports/devices."""
    now_dt = _parse_iso(now_iso) if now_iso else _utc_now()
    if now_dt is None:
        raise ValueError("Invalid now_iso timestamp.")
    now_str = _iso_utc(now_dt)
    reaped_ids: list[str] = []

    with wb.transaction() as db:
        ensure_schema(db)
        rows = db.execute("SELECT * FROM farm_leases WHERE status = 'active'").fetchall()
        for row in rows:
            expires_dt = _parse_iso(row["expires_at"])
            if expires_dt is None or expires_dt <= now_dt:
                lease_id = str(row["id"])
                device_id = str(row["device_id"])
                db.execute(
                    """UPDATE farm_leases
                          SET status = 'expired', released_at = ?, release_reason = 'stale_lease_reaped'
                        WHERE id = ?""",
                    (now_str, lease_id),
                )
                drow = db.execute("SELECT * FROM farm_devices WHERE id = ?", (device_id,)).fetchone()
                if drow and str(drow["active_lease_id"] or "") == lease_id:
                    dev = _row_to_device(drow)
                    restored = _restore_availability_after_lease(dev)
                    db.execute(
                        """UPDATE farm_devices
                              SET active_lease_id = '', appium_port = NULL, availability = ?, updated_at = ?
                            WHERE id = ?""",
                        (restored, now_str, device_id),
                    )
                _free_pool_port_locked(db, row["appium_port"], lease_id=lease_id, ts=now_str)
                reaped_ids.append(lease_id)

    return {
        "reaped_count": len(reaped_ids),
        "reaped_lease_ids": reaped_ids,
        "checked_at": now_str,
    }


def list_leases(*, status: str = "active") -> list[dict[str, Any]]:
    reap_stale_leases()
    filt = str(status or "active").strip().lower()
    with wb.transaction() as db:
        ensure_schema(db)
        if filt == "all":
            rows = db.execute("SELECT * FROM farm_leases ORDER BY created_at DESC").fetchall()
        else:
            if filt not in {"active", "released", "expired"}:
                raise ValueError(f"Unsupported lease status filter: {filt!r}.")
            rows = db.execute(
                "SELECT * FROM farm_leases WHERE status = ? ORDER BY created_at DESC",
                (filt,),
            ).fetchall()
    return [_row_to_lease(r) for r in rows]


def acquire_lease(
    device_id: str,
    owner: str = "practitioner",
    *,
    ttl_seconds: int = DEFAULT_LEASE_TTL_SECONDS,
    preferred_port: int | None = None,
) -> dict[str, Any]:
    """Reserve a farm device atomically and assign a non-colliding Appium port."""
    clean_owner = str(owner or "practitioner").strip()[:120] or "practitioner"
    ttl = _safe_int(ttl_seconds, field="ttl_seconds", minimum=1, maximum=86400)
    assert ttl is not None
    reap_stale_leases()
    now_dt = _utc_now()
    created_at = _iso_utc(now_dt)
    expires_at = _iso_utc(now_dt + timedelta(seconds=ttl))
    lease_id = f"flease-{uuid.uuid4().hex[:12]}"

    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        if device["archived"]:
            raise ValueError(f"Device '{device['friendly_name'] or device_id}' is archived and cannot be leased.")
        existing_active = db.execute(
            "SELECT * FROM farm_leases WHERE device_id = ? AND status = 'active' LIMIT 1",
            (device["id"],),
        ).fetchone()
        if existing_active:
            raise LeaseConflictError(
                f"Device '{device['friendly_name'] or device['id']}' is already leased by '{existing_active['owner']}' "
                f"until {existing_active['expires_at']}.",
                current=_row_to_lease(existing_active),
            )
        port = _allocate_appium_port_locked(
            db,
            device_id=device["id"],
            lease_id=lease_id,
            preferred_port=preferred_port,
        )
        details = {**device["details"], "pre_lease_availability": device["availability"]}
        db.execute(
            """INSERT INTO farm_leases
               (id, device_id, owner, appium_port, status, created_at, expires_at, released_at, release_reason)
               VALUES (?, ?, ?, ?, 'active', ?, ?, '', '')""",
            (lease_id, device["id"], clean_owner, port, created_at, expires_at),
        )
        db.execute(
            """UPDATE farm_devices
                  SET active_lease_id = ?, appium_port = ?, availability = 'busy', details_json = ?, updated_at = ?
                WHERE id = ?""",
            (lease_id, port, _canonical_json(details), created_at, device["id"]),
        )
        row = db.execute("SELECT * FROM farm_leases WHERE id = ?", (lease_id,)).fetchone()
    return _row_to_lease(row)


def release_lease(lease_id: str, *, reason: str = "released") -> dict[str, Any]:
    lid = str(lease_id or "").strip()
    if not lid:
        raise ValueError("Lease ID is required.")
    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_leases WHERE id = ?", (lid,)).fetchone()
        if not row:
            raise LookupError(f"Lease '{lid}' was not found.")
        if row["status"] != "active":
            result = _row_to_lease(row)
            result["already_released"] = True
            return result
        db.execute(
            """UPDATE farm_leases
                  SET status = 'released', released_at = ?, release_reason = ?
                WHERE id = ?""",
            (ts, str(reason or "released").strip()[:120], lid),
        )
        drow = db.execute("SELECT * FROM farm_devices WHERE id = ?", (row["device_id"],)).fetchone()
        if drow and str(drow["active_lease_id"] or "") == lid:
            dev = _row_to_device(drow)
            restored = _restore_availability_after_lease(dev)
            db.execute(
                """UPDATE farm_devices
                      SET active_lease_id = '', appium_port = NULL, availability = ?, updated_at = ?
                    WHERE id = ?""",
                (restored, ts, row["device_id"]),
            )
        _free_pool_port_locked(db, row["appium_port"], lease_id=lid, ts=ts)
        updated = db.execute("SELECT * FROM farm_leases WHERE id = ?", (lid,)).fetchone()
    return _row_to_lease(updated)


def capture_snapshot(device_id: str, *, reason: str = "manual") -> dict[str, Any]:
    clean_reason = str(reason or "manual").strip()[:60] or "manual"
    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        return _insert_snapshot_locked(db, device, reason=clean_reason)


def list_snapshots(device_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(200, int(limit or 50)))
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        rows = db.execute(
            """SELECT * FROM farm_env_snapshots
                WHERE device_id = ?
                ORDER BY captured_at DESC, rowid DESC
                LIMIT ?""",
            (device_id, bounded),
        ).fetchall()
    return [_row_to_snapshot(r) for r in rows]


def get_summary() -> dict[str, Any]:
    reap_stale_leases()
    with wb.transaction() as db:
        ensure_schema(db)
        all_rows = [_row_to_device(r) for r in db.execute("SELECT * FROM farm_devices").fetchall()]
        active_leases = db.execute("SELECT COUNT(*) FROM farm_leases WHERE status = 'active'").fetchone()[0]
        profiles_count = db.execute("SELECT COUNT(*) FROM farm_prep_profiles").fetchone()[0]
        allocated_ports = db.execute("SELECT COUNT(*) FROM farm_appium_pool WHERE state IN ('allocated', 'managed')").fetchone()[0]
        external_ports = db.execute("SELECT COUNT(*) FROM farm_appium_pool WHERE state = 'external'").fetchone()[0]
    active_rows = [d for d in all_rows if not d["archived"]]
    return {
        "total": len(active_rows),
        "archived": sum(1 for d in all_rows if d["archived"]),
        "physical": sum(1 for d in active_rows if d["environment_kind"] == "physical"),
        "virtual": sum(1 for d in active_rows if d["environment_kind"] == "virtual"),
        "unknown": sum(1 for d in active_rows if d["environment_kind"] == "unknown"),
        "ready": sum(1 for d in active_rows if d["availability"] == "ready"),
        "busy": sum(1 for d in active_rows if d["availability"] == "busy"),
        "offline": sum(1 for d in active_rows if d["availability"] == "offline"),
        "needs_prep": sum(1 for d in active_rows if d["availability"] == "needs_prep"),
        "active_leases": int(active_leases),
        "profiles_count": int(profiles_count),
        "appium_ports_allocated": int(allocated_ports),
        "appium_ports_external": int(external_ports),
        "adb_available": bool(shutil.which("adb")),
        "preview_mode": bool(wb.PREVIEW_ONLY),
        "checked_at": _iso_utc(),
    }
