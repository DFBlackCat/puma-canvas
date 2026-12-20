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
import time
import uuid
from typing import Any, Callable
from urllib.error import URLError
from urllib.request import urlopen

import action_catalog
from farm_domain import classify_device_origin
from puma_canvas import synthetic_provisioner
from puma_canvas.compatibility import (
    CLASSIFICATION_META,
    CLASSIFICATIONS as COMPAT_CLASSIFICATIONS,
    classify_compatibility,
    diagnose_failure,
    normalize_classification,
    summarize_classifications,
)
from puma_canvas.compatibility.matrix import get_preparation_compatibility_entries
import workbench as wb

EPOCH_MINTING_EVENTS: frozenset[str] = frozenset({
    "snapshot_restored",
    "epoch_reset",
    "wipe",
    "factory_reset",
    "cold_boot_reset",
})

PROTECTED_AVD_NAMES: frozenset[str] = frozenset({"Medium_Phone_API_35"})
_CAPABILITIES_REGISTER_CACHE: dict[str, Any] = {"mtime": None, "index": {}}

APPIUM_PORT_START = 4723
APPIUM_PORT_END = 4799
MANAGED_APPIUM_PORT_START = 4725
MANAGED_APPIUM_PORT_END = 4799
DEFAULT_LEASE_TTL_SECONDS = 900
VALID_ENV_KINDS = ("physical", "virtual", "unknown")
VALID_AVAILABILITIES = ("ready", "busy", "offline", "archived", "needs_prep")
VALID_ACCOUNT_STATUSES = ("unprepared", "pending", "ready", "needs_attention")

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

CREATE TABLE IF NOT EXISTS farm_device_events (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    details_json TEXT NOT NULL DEFAULT '{}',
    actor TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_farm_device_events_device
    ON farm_device_events (device_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS farm_account_aliases (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    app_id TEXT NOT NULL,
    account_alias TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unprepared'
        CHECK (status IN ('unprepared', 'pending', 'ready', 'needs_attention')),
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(device_id, app_id, account_alias)
);

CREATE INDEX IF NOT EXISTS idx_farm_account_aliases_device
    ON farm_account_aliases (device_id, app_id, account_alias);

CREATE TABLE IF NOT EXISTS farm_app_compatibility (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    app_id TEXT NOT NULL,
    package_name TEXT NOT NULL DEFAULT '',
    installed_version TEXT NOT NULL DEFAULT '',
    reference_version TEXT NOT NULL DEFAULT '',
    android_version TEXT NOT NULL DEFAULT '',
    manufacturer TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    environment_kind TEXT NOT NULL DEFAULT 'unknown',
    locale TEXT NOT NULL DEFAULT '',
    supported_actions_json TEXT NOT NULL DEFAULT '[]',
    tested_actions_json TEXT NOT NULL DEFAULT '{}',
    last_tested_config_json TEXT NOT NULL DEFAULT '{}',
    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,
    prep_requirements_json TEXT NOT NULL DEFAULT '[]',
    limitations TEXT NOT NULL DEFAULT '',
    classification TEXT NOT NULL DEFAULT 'untested'
        CHECK (classification IN (
            'demonstrated_compatible',
            'partially_compatible',
            'known_incompatible',
            'preparation_required',
            'untested',
            'version_difference',
            'unavailable'
        )),
    last_diagnostic_summary TEXT NOT NULL DEFAULT '',
    last_diagnostic_technical TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(device_id, app_id)
);

CREATE INDEX IF NOT EXISTS idx_farm_app_compatibility_device
    ON farm_app_compatibility (device_id, classification);

CREATE TABLE IF NOT EXISTS device_environment_transitions (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    previous_epoch_id TEXT NOT NULL DEFAULT '',
    environment_epoch_id TEXT NOT NULL,
    snapshot_name TEXT NOT NULL DEFAULT '',
    device_time_utc TEXT NOT NULL DEFAULT '',
    host_time_utc TEXT NOT NULL DEFAULT '',
    clock_offset_ms INTEGER,
    clock_source TEXT NOT NULL DEFAULT '',
    clock_measurement_error TEXT NOT NULL DEFAULT '',
    transition_at TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT 'farm',
    details_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_device_env_transitions_device
    ON device_environment_transitions (device_id, transition_at DESC);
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
    classified = classify_device_origin(
        str(raw.get("serial") or ""),
        transport=str(raw.get("transport") or raw.get("connection_type") or ""),
        props=raw,
        is_synthetic=bool(raw.get("is_synthetic")),
    )
    if classified in {"synthetic", "virtual"}:
        return "virtual"
    explicit = str(raw.get("environment_kind") or "").strip().lower()
    if explicit in VALID_ENV_KINDS:
        return explicit
    origin_low = str(raw.get("device_origin") or "").strip().casefold()
    recorded_low = str(raw.get("recorded_device_kind") or "").strip().casefold()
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
    role_meta = details.get("canvas_role_meta") if isinstance(details.get("canvas_role_meta"), dict) else None
    canvas_role = str(details.get("canvas_role") or (role_meta.get("role") if role_meta else "") or "")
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
        "canvas_role": canvas_role,
        "canvas_role_meta": copy.deepcopy(role_meta) if role_meta else None,
        "last_seen_at": str(row["last_seen_at"] or ""),
        "notes": str(row["notes"] or ""),
        "archived": bool(row["archived"]),
        "packages": copy.deepcopy(packages),
        "details": copy.deepcopy(details),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "event_type": str(row["event_type"]),
        "summary": str(row["summary"] or ""),
        "details": copy.deepcopy(json.loads(row["details_json"] or "{}")),
        "actor": str(row["actor"] or ""),
        "occurred_at": str(row["occurred_at"] or ""),
    }


def _row_to_account_alias(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "app_id": str(row["app_id"]),
        "account_alias": str(row["account_alias"]),
        "status": str(row["status"] or "unprepared"),
        "notes": str(row["notes"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _record_event_locked(
    db: sqlite3.Connection,
    device_id: str,
    event_type: str,
    *,
    summary: str = "",
    details: dict[str, Any] | None = None,
    actor: str = "",
    occurred_at: str = "",
) -> dict[str, Any]:
    evt_id = f"fevt-{uuid.uuid4().hex[:12]}"
    ts = occurred_at or _iso_utc()
    clean_type = str(event_type or "updated").strip()[:60] or "updated"
    clean_summary = str(summary or "").strip()[:400]
    clean_actor = str(actor or "").strip()[:120]
    payload = details if isinstance(details, dict) else {}
    db.execute(
        """INSERT INTO farm_device_events
           (id, device_id, event_type, summary, details_json, actor, occurred_at)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (evt_id, str(device_id), clean_type, clean_summary, _canonical_json(payload), clean_actor, ts),
    )
    return {
        "id": evt_id,
        "device_id": str(device_id),
        "event_type": clean_type,
        "summary": clean_summary,
        "details": copy.deepcopy(payload),
        "actor": clean_actor,
        "occurred_at": ts,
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


def _epoch_ms_to_utc_iso(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=timezone.utc).isoformat(timespec="milliseconds")


def _mint_environment_epoch_id(db: sqlite3.Connection, previous_epoch_id: str = "") -> str:
    for _ in range(8):
        candidate = f"eep-{uuid.uuid4().hex[:16]}"
        if candidate == previous_epoch_id:
            continue
        exists = db.execute(
            "SELECT 1 FROM device_environment_transitions WHERE environment_epoch_id = ? LIMIT 1",
            (candidate,),
        ).fetchone()
        if not exists:
            return candidate
    raise RuntimeError("Could not allocate a unique environment_epoch_id.")


def _measure_live_clock_offset(
    serial: str,
    *,
    measure_clock_fn: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Measure a fresh device-minus-host clock offset without reusing stale cached values."""
    host_now_ms = int(round(time.time() * 1000))
    host_now_iso = _epoch_ms_to_utc_iso(host_now_ms)

    if callable(measure_clock_fn):
        try:
            raw = measure_clock_fn()
        except Exception as exc:
            return {
                "device_time_utc": "",
                "host_time_utc": host_now_iso,
                "clock_offset_ms": None,
                "clock_source": "injected_probe_failed",
                "clock_measurement_error": str(exc)[:300],
            }
        if raw is None:
            return {
                "device_time_utc": "",
                "host_time_utc": host_now_iso,
                "clock_offset_ms": None,
                "clock_source": "injected_probe_empty",
                "clock_measurement_error": "Clock probe returned no value.",
            }
        if isinstance(raw, dict):
            dev_iso = str(raw.get("device_time_utc") or "")
            host_iso = str(raw.get("host_time_utc") or host_now_iso)
            source = str(raw.get("clock_source") or "injected_probe")
            err = str(raw.get("clock_measurement_error") or "")
            offset_val: int | None = None
            raw_off = raw.get("clock_offset_ms")
            if isinstance(raw_off, (int, float)) and not isinstance(raw_off, bool):
                offset_val = int(round(raw_off))
            elif (
                isinstance(raw.get("device_epoch_ms"), (int, float))
                and isinstance(raw.get("host_epoch_ms"), (int, float))
            ):
                dev_ms = int(round(raw["device_epoch_ms"]))
                h_ms = int(round(raw["host_epoch_ms"]))
                offset_val = dev_ms - h_ms
                dev_iso = dev_iso or _epoch_ms_to_utc_iso(dev_ms)
                host_iso = str(raw.get("host_time_utc") or _epoch_ms_to_utc_iso(h_ms))
            if offset_val is None and not err:
                err = "Clock probe dictionary did not include clock_offset_ms."
            return {
                "device_time_utc": dev_iso,
                "host_time_utc": host_iso,
                "clock_offset_ms": offset_val,
                "clock_source": source,
                "clock_measurement_error": err[:300],
            }
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            offset_int = int(round(raw))
            return {
                "device_time_utc": _epoch_ms_to_utc_iso(host_now_ms + offset_int),
                "host_time_utc": host_now_iso,
                "clock_offset_ms": offset_int,
                "clock_source": "injected_probe",
                "clock_measurement_error": "",
            }
        return {
            "device_time_utc": "",
            "host_time_utc": host_now_iso,
            "clock_offset_ms": None,
            "clock_source": "injected_probe_invalid",
            "clock_measurement_error": f"Unsupported clock probe result type: {type(raw).__name__}.",
        }

    clean_serial = str(serial or "").strip()
    if not clean_serial or wb.PREVIEW_ONLY:
        return {
            "device_time_utc": "",
            "host_time_utc": host_now_iso,
            "clock_offset_ms": None,
            "clock_source": "unavailable",
            "clock_measurement_error": (
                "Clock probing disabled in demonstration mode."
                if wb.PREVIEW_ONLY
                else "No ADB serial configured for live clock measurement."
            ),
        }

    try:
        host_before_ms = int(round(time.time() * 1000))
        raw_out = str(wb._adb("-s", clean_serial, "shell", "date", "+%s%3N", timeout=5) or "").strip()
        host_after_ms = int(round(time.time() * 1000))
        source = "adb_date_epoch_ms"
        if not re.fullmatch(r"\d{12,15}", raw_out):
            # Older toybox builds print literal '%3N'; fall back to second precision.
            host_before_ms = int(round(time.time() * 1000))
            raw_sec = str(wb._adb("-s", clean_serial, "shell", "date", "+%s", timeout=5) or "").strip()
            host_after_ms = int(round(time.time() * 1000))
            if not re.fullmatch(r"\d{9,12}", raw_sec):
                raise ValueError(f"Unparseable device clock output: {raw_out!r}")
            device_ms = int(raw_sec) * 1000
            source = "adb_date_epoch_s"
        else:
            device_ms = int(raw_out)
        host_mid_ms = (host_before_ms + host_after_ms) // 2
        return {
            "device_time_utc": _epoch_ms_to_utc_iso(device_ms),
            "host_time_utc": _epoch_ms_to_utc_iso(host_mid_ms),
            "clock_offset_ms": device_ms - host_mid_ms,
            "clock_source": source,
            "clock_measurement_error": "",
        }
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        return {
            "device_time_utc": "",
            "host_time_utc": host_now_iso,
            "clock_offset_ms": None,
            "clock_source": "adb_date_failed",
            "clock_measurement_error": str(err)[:300],
        }


def _row_to_transition(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "event_type": str(row["event_type"]),
        "previous_epoch_id": str(row["previous_epoch_id"] or ""),
        "environment_epoch_id": str(row["environment_epoch_id"]),
        "snapshot_name": str(row["snapshot_name"] or ""),
        "device_time_utc": str(row["device_time_utc"] or ""),
        "host_time_utc": str(row["host_time_utc"] or ""),
        "clock_offset_ms": row["clock_offset_ms"],
        "clock_source": str(row["clock_source"] or ""),
        "clock_measurement_error": str(row["clock_measurement_error"] or ""),
        "transition_at": str(row["transition_at"] or ""),
        "actor": str(row["actor"] or ""),
        "details": copy.deepcopy(json.loads(row["details_json"] or "{}")),
    }


def record_environment_transition(
    device_id: str,
    event_type: str,
    *,
    snapshot_name: str = "",
    measure_clock_fn: Callable[[], Any] | None = None,
    details: dict[str, Any] | None = None,
    actor: str = "farm",
) -> dict[str, Any]:
    """Record an environment lifecycle transition with a fresh epoch ID and clock measurement.

    Never reuses a prior run's stale ``clock_offset_ms``: if live clock probing fails,
    ``clock_offset_ms`` is explicitly stored as ``None`` alongside ``clock_measurement_error``.
    """
    clean_event = str(event_type or "").strip().lower()
    if not clean_event:
        raise ValueError("event_type is required.")
    clean_snap = str(snapshot_name or "").strip()[:120]
    clean_actor = str(actor or "farm").strip()[:120] or "farm"
    extra_details = copy.deepcopy(details) if isinstance(details, dict) else {}

    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        serial = str(device.get("serial") or "").strip()

    clock_info = _measure_live_clock_offset(serial, measure_clock_fn=measure_clock_fn)
    ts = _iso_utc()
    trans_id = f"ftran-{uuid.uuid4().hex[:12]}"

    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        previous_epoch_id = str(current["details"].get("environment_epoch_id") or "").strip()
        if not previous_epoch_id:
            last_row = db.execute(
                """SELECT environment_epoch_id FROM device_environment_transitions
                    WHERE device_id = ?
                    ORDER BY transition_at DESC, rowid DESC LIMIT 1""",
                (current["id"],),
            ).fetchone()
            if last_row:
                previous_epoch_id = str(last_row["environment_epoch_id"] or "")

        should_mint = clean_event in EPOCH_MINTING_EVENTS or not previous_epoch_id
        epoch_id = _mint_environment_epoch_id(db, previous_epoch_id) if should_mint else previous_epoch_id

        db.execute(
            """INSERT INTO device_environment_transitions (
                id, device_id, event_type, previous_epoch_id, environment_epoch_id,
                snapshot_name, device_time_utc, host_time_utc, clock_offset_ms,
                clock_source, clock_measurement_error, transition_at, actor, details_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                trans_id,
                current["id"],
                clean_event,
                previous_epoch_id,
                epoch_id,
                clean_snap,
                clock_info["device_time_utc"],
                clock_info["host_time_utc"],
                clock_info["clock_offset_ms"],
                clock_info["clock_source"],
                clock_info["clock_measurement_error"],
                ts,
                clean_actor,
                _canonical_json(extra_details),
            ),
        )

        new_details = {
            **current["details"],
            "environment_epoch_id": epoch_id,
            "previous_environment_epoch_id": previous_epoch_id,
            "last_transition_at": ts,
            "last_transition_type": clean_event,
            "last_snapshot_name": clean_snap,
            "clock_source": clock_info["clock_source"],
            "clock_measurement_error": clock_info["clock_measurement_error"],
        }
        # Always overwrite clock_offset_ms directly so stale values can never linger.
        db.execute(
            """UPDATE farm_devices
                  SET clock_offset_ms = ?, details_json = ?, updated_at = ?
                WHERE id = ?""",
            (clock_info["clock_offset_ms"], _canonical_json(new_details), ts, current["id"]),
        )
        offset_note = (
            f"clock offset {clock_info['clock_offset_ms']:+d} ms"
            if clock_info["clock_offset_ms"] is not None
            else f"clock offset unavailable ({clock_info['clock_measurement_error'] or 'probe failed'})"
        )
        snap_note = f" snapshot='{clean_snap}'" if clean_snap else ""
        _record_event_locked(
            db,
            current["id"],
            clean_event,
            summary=f"Environment transition '{clean_event}'{snap_note}: epoch={epoch_id}; {offset_note}.",
            details={
                "transition_id": trans_id,
                "previous_epoch_id": previous_epoch_id,
                "environment_epoch_id": epoch_id,
                "epoch_minted": should_mint,
                "snapshot_name": clean_snap,
                **clock_info,
                **extra_details,
            },
            actor=clean_actor,
            occurred_at=ts,
        )

    return {
        "id": trans_id,
        "device_id": device_id,
        "event_type": clean_event,
        "previous_epoch_id": previous_epoch_id,
        "environment_epoch_id": epoch_id,
        "epoch_minted": should_mint,
        "snapshot_name": clean_snap,
        "device_time_utc": clock_info["device_time_utc"],
        "host_time_utc": clock_info["host_time_utc"],
        "clock_offset_ms": clock_info["clock_offset_ms"],
        "clock_source": clock_info["clock_source"],
        "clock_measurement_error": clock_info["clock_measurement_error"],
        "transition_at": ts,
        "actor": clean_actor,
        "details": extra_details,
    }


def list_environment_transitions(device_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
    bounded = max(1, min(500, int(limit or 100)))
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        rows = db.execute(
            """SELECT * FROM device_environment_transitions
                WHERE device_id = ?
                ORDER BY transition_at DESC, rowid DESC
                LIMIT ?""",
            (device_id, bounded),
        ).fetchall()
    return [_row_to_transition(r) for r in rows]


def record_snapshot_restored(
    device_id: str,
    snapshot_name: str,
    *,
    restore_ms: int = 0,
    clock_before_utc: str = "",
    clock_after_utc: str = "",
    clock_delta_s: float | None = None,
    disk_bytes: int | None = None,
    avd_config: dict[str, Any] | None = None,
    prep_steps: list[str] | None = None,
    provenance: str = "",
    actor: str = "farm",
) -> dict[str, Any]:
    """Record an environment snapshot restoration and any resulting guest clock delta."""
    clean_snap = str(snapshot_name or "").strip()
    if not clean_snap:
        raise ValueError("snapshot_name is required.")
    delta_note = (
        f" (clock delta {clock_delta_s:+.1f}s)"
        if isinstance(clock_delta_s, (int, float))
        else ""
    )
    details: dict[str, Any] = {
        "snapshot_name": clean_snap,
        "restore_ms": max(0, int(restore_ms or 0)),
        "clock_before_utc": str(clock_before_utc or ""),
        "clock_after_utc": str(clock_after_utc or ""),
        "clock_delta_s": clock_delta_s,
        "disk_bytes": int(disk_bytes) if disk_bytes is not None else None,
        "avd_config": copy.deepcopy(avd_config or {}),
        "prep_steps": [str(s) for s in (prep_steps or [])],
        "provenance": str(provenance or ""),
    }
    with wb.transaction() as db:
        ensure_schema(db)
        row = _require_device_row(db, device_id)
        dev = _row_to_device(row)
        prev_epoch = str(dev["details"].get("environment_epoch_id") or "")
        new_epoch = _mint_environment_epoch_id(db, prev_epoch)
        details["previous_epoch_id"] = prev_epoch
        details["environment_epoch_id"] = new_epoch
        updated_details = {**dev["details"], "environment_epoch_id": new_epoch, "previous_environment_epoch_id": prev_epoch}
        db.execute(
            "UPDATE farm_devices SET details_json = ?, updated_at = ? WHERE id = ?",
            (_canonical_json(updated_details), _iso_utc(), str(row["id"])),
        )
        return _record_event_locked(
            db,
            str(row["id"]),
            "snapshot_restored",
            summary=f"Restored snapshot '{clean_snap}' in {details['restore_ms']} ms{delta_note}.",
            details=details,
            actor=actor,
        )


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
    _record_event_locked(
        db,
        device["id"],
        "snapshot_saved",
        summary=f"Captured environment snapshot ({reason}).",
        details={"snapshot_id": snap_id, "reason": reason, "sha256": digest[:16]},
        occurred_at=captured_at,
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
        _record_event_locked(
            db,
            dev_id,
            "registered",
            summary=f"Registered {device['friendly_name']} ({device['environment_kind']}, {device['availability']}).",
            details={"serial": device["serial"], "environment_kind": device["environment_kind"], "availability": device["availability"]},
            occurred_at=ts,
        )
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
            effective_serial = str(payload.get("serial") if "serial" in payload else current["serial"]).strip()
            effective_conn = str(payload.get("connection_type") if "connection_type" in payload else current["connection_type"]).strip()
            effective_details = payload.get("details") if isinstance(payload.get("details"), dict) else current["details"]
            origin_check = classify_device_origin(
                effective_serial,
                transport=effective_conn,
                props={**current["details"], **effective_details},
                is_synthetic=bool(effective_details.get("is_synthetic")),
            )
            if kind == "physical" and origin_check in {"virtual", "synthetic"}:
                raise ValueError(
                    f"Device '{effective_serial or device_id}' is classified as {origin_check} and cannot be marked physical."
                )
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
        ts_evt = _iso_utc()
        if "friendly_name" in updates and updated["friendly_name"] != current["friendly_name"]:
            _record_event_locked(
                db,
                device_id,
                "renamed",
                summary=f"Renamed from '{current['friendly_name']}' to '{updated['friendly_name']}'.",
                details={"from": current["friendly_name"], "to": updated["friendly_name"]},
                occurred_at=ts_evt,
            )
        if "availability" in updates and updated["availability"] != current["availability"]:
            _record_event_locked(
                db,
                device_id,
                "readiness_changed",
                summary=f"Availability changed from {current['availability']} to {updated['availability']}.",
                details={"from": current["availability"], "to": updated["availability"], "source": "manual_update"},
                occurred_at=ts_evt,
            )
        other_changed = sorted(k for k in updates if k not in {"friendly_name", "availability", "updated_at"})
        if other_changed:
            _record_event_locked(
                db,
                device_id,
                "updated",
                summary=f"Updated device fields: {', '.join(other_changed)}.",
                details={"fields": other_changed},
                occurred_at=ts_evt,
            )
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
        _record_event_locked(
            db,
            device_id,
            "archived" if archived else "restored",
            summary=f"Device {'archived' if archived else 'restored from archive'} ({updated['availability']}).",
            details={"archived": archived, "previous_availability": current["availability"], "availability": updated["availability"]},
            occurred_at=ts,
        )
        if updated["availability"] != current["availability"]:
            _record_event_locked(
                db,
                device_id,
                "readiness_changed",
                summary=f"Availability changed from {current['availability']} to {updated['availability']}.",
                details={"from": current["availability"], "to": updated["availability"], "source": "archive" if archived else "restore"},
                occurred_at=ts,
            )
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
            resolved_origin = classify_device_origin(
                serial,
                transport=str(raw.get("transport") or ""),
                props=raw,
                is_synthetic=is_synthetic,
            )
            env_kind = _infer_environment_kind({**raw, "serial": serial})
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
                "device_origin": resolved_origin if resolved_origin in {"synthetic", "virtual"} else str(raw.get("device_origin") or ""),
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
            if not existing:
                _record_event_locked(
                    db,
                    did,
                    "discovered",
                    summary=f"Discovered {friendly_name} ({env_kind}, {availability}) via inventory refresh.",
                    details={"serial": serial, "connection_type": connection_type, "availability": availability},
                    occurred_at=ts,
                )
            elif existing["availability"] != availability:
                _record_event_locked(
                    db,
                    did,
                    "readiness_changed",
                    summary=f"Availability changed from {existing['availability']} to {availability} during discovery.",
                    details={"from": existing["availability"], "to": availability, "source": "discovery"},
                    occurred_at=ts,
                )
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
                    _record_event_locked(
                        db,
                        did,
                        "readiness_changed",
                        summary=f"Availability changed from {existing['availability']} to offline (not returned by ADB).",
                        details={"from": existing["availability"], "to": "offline", "source": "discovery_absent"},
                        occurred_at=ts,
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
    min_port: int = APPIUM_PORT_START,
    max_port: int = APPIUM_PORT_END,
) -> int:
    ts = _iso_utc()
    existing_rows = {
        int(r["port"]): r
        for r in db.execute("SELECT * FROM farm_appium_pool").fetchall()
    }
    candidates = list(range(min_port, max_port + 1))
    if preferred_port is not None:
        if not min_port <= preferred_port <= max_port:
            raise ValueError(f"Appium port must be between {min_port} and {max_port}.")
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

    raise LeaseConflictError(f"No free Appium port is available in range {min_port}–{max_port}.")


def allocate_appium_port(
    *,
    device_id: str = "",
    lease_id: str = "",
    preferred_port: int | None = None,
    min_port: int = APPIUM_PORT_START,
    max_port: int = APPIUM_PORT_END,
) -> int:
    """Allocate a non-colliding Appium port (default ``4723–4799``)."""
    with wb.transaction() as db:
        ensure_schema(db)
        return _allocate_appium_port_locked(
            db,
            device_id=device_id,
            lease_id=lease_id,
            preferred_port=preferred_port,
            min_port=min_port,
            max_port=max_port,
        )


def _resolve_appium_launch_command(port: int, *, use_drivers: str = "") -> list[str]:
    appium_bin = shutil.which("appium")
    if not appium_bin:
        raise ValueError("Appium executable was not found on PATH.")
    args = ["--address", "127.0.0.1", "--port", str(port)]
    if use_drivers:
        args.extend(["--use-drivers", str(use_drivers).strip()])
    bin_path = os.path.abspath(appium_bin)
    if os.name == "nt" and bin_path.lower().endswith((".cmd", ".ps1", ".bat")):
        node_bin = shutil.which("node")
        index_js = os.path.join(os.path.dirname(bin_path), "node_modules", "appium", "index.js")
        if node_bin and os.path.isfile(index_js):
            return [node_bin, index_js, *args]
    return [appium_bin, *args]


def _ownership_for_pool_row(state: str, managed_pid: int | None, port: int) -> str:
    if state == "managed" and managed_pid is not None:
        return "managed"
    if state == "external":
        return "external"
    if port < MANAGED_APPIUM_PORT_START and state in {"allocated", "free"}:
        return "external_reserved"
    return "none"


def start_managed_appium(
    port: int | None = None,
    *,
    device_id: str = "",
    use_drivers: str = "",
    wait_ready_s: float = 0.0,
) -> dict[str, Any]:
    """Start a Farm-managed Appium process strictly on ports ``4725–4799`` without touching external servers."""
    if wb.PREVIEW_ONLY:
        raise PermissionError("Managed Appium servers cannot be started in demonstration mode.")
    if port is not None:
        target = _safe_int(port, field="port", minimum=APPIUM_PORT_START, maximum=APPIUM_PORT_END)
        assert target is not None
        if target < MANAGED_APPIUM_PORT_START or target > MANAGED_APPIUM_PORT_END:
            raise ValueError(
                f"Managed Appium instances must use ports {MANAGED_APPIUM_PORT_START}–{MANAGED_APPIUM_PORT_END} "
                f"(port {target} is reserved for external Appium instances)."
            )
    else:
        target = None

    chosen = allocate_appium_port(
        device_id=str(device_id or "").strip(),
        preferred_port=target,
        min_port=MANAGED_APPIUM_PORT_START,
        max_port=MANAGED_APPIUM_PORT_END,
    )
    if _is_port_busy(chosen):
        raise LeaseConflictError(f"Port {chosen} is already occupied by another process.")
    cmd = _resolve_appium_launch_command(chosen, use_drivers=use_drivers)
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    except OSError:
        with wb.transaction() as db:
            ensure_schema(db)
            _free_pool_port_locked(db, chosen)
        raise

    _MANAGED_APPIUM_PROCS[chosen] = proc
    ts = _iso_utc()
    clean_did = str(device_id or "").strip()
    with wb.transaction() as db:
        ensure_schema(db)
        db.execute(
            """UPDATE farm_appium_pool
                  SET state = 'managed', managed_pid = ?, device_id = ?, updated_at = ?
                WHERE port = ?""",
            (proc.pid, clean_did, ts, chosen),
        )
        if clean_did and db.execute("SELECT 1 FROM farm_devices WHERE id = ?", (clean_did,)).fetchone():
            _record_event_locked(
                db,
                clean_did,
                "appium_started",
                summary=f"Started managed Appium on port {chosen} (PID {proc.pid}).",
                details={"port": chosen, "managed_pid": proc.pid, "ownership": "managed"},
                occurred_at=ts,
            )

    live_status = {"reachable": False, "ready": False, "version": "", "message": ""}
    if wait_ready_s and wait_ready_s > 0:
        import time
        deadline = time.monotonic() + float(wait_ready_s)
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                _MANAGED_APPIUM_PROCS.pop(chosen, None)
                with wb.transaction() as db:
                    ensure_schema(db)
                    db.execute(
                        """UPDATE farm_appium_pool
                              SET state = 'free', managed_pid = NULL, device_id = '', lease_id = '', updated_at = ?
                            WHERE port = ?""",
                        (_iso_utc(), chosen),
                    )
                raise RuntimeError(f"Managed Appium on port {chosen} exited early with code {proc.returncode}.")
            probe_res = _probe_appium_http(chosen, timeout=0.6)
            if probe_res.get("reachable") and probe_res.get("ready"):
                live_status = probe_res
                break
            time.sleep(0.25)
        with wb.transaction() as db:
            ensure_schema(db)
            db.execute(
                "UPDATE farm_appium_pool SET last_status_json = ?, updated_at = ? WHERE port = ?",
                (_canonical_json(live_status), _iso_utc(), chosen),
            )

    return {
        "port": chosen,
        "endpoint_url": f"http://127.0.0.1:{chosen}",
        "state": "managed",
        "ownership": "managed",
        "managed_pid": proc.pid,
        "device_id": clean_did,
        "ready": bool(live_status.get("ready")),
        "reachable": bool(live_status.get("reachable")),
        "version": str(live_status.get("version") or ""),
        "started_at": ts,
    }


def stop_managed_appium(port: int) -> dict[str, Any]:
    """Stop only a Farm-managed Appium process; refuse to touch external servers or ports < 4725."""
    target = _safe_int(port, field="port", minimum=APPIUM_PORT_START, maximum=APPIUM_PORT_END)
    if target is None:
        raise ValueError("Port is required.")
    if target < MANAGED_APPIUM_PORT_START:
        raise PermissionError(
            f"Port {target} is reserved for external Appium instances "
            f"(managed range is {MANAGED_APPIUM_PORT_START}–{MANAGED_APPIUM_PORT_END}); refusing to stop it."
        )
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_appium_pool WHERE port = ?", (target,)).fetchone()
        if not row or row["state"] != "managed" or not row["managed_pid"]:
            raise PermissionError(f"Port {target} is not a Farm-managed Appium process; refusing to stop it.")
        pid = int(row["managed_pid"])
        bound_device_id = str(row["device_id"] or "")
        proc = _MANAGED_APPIUM_PROCS.get(target)
        if proc is None and wb.process_exists(pid):
            raise PermissionError(f"Managed Appium PID {pid} is not owned by this process handle.")
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        _MANAGED_APPIUM_PROCS.pop(target, None)
        ts = _iso_utc()
        db.execute(
            """UPDATE farm_appium_pool
                  SET state = 'free', managed_pid = NULL, device_id = '', lease_id = '', last_status_json = '{}', updated_at = ?
                WHERE port = ?""",
            (ts, target),
        )
        if bound_device_id and db.execute("SELECT 1 FROM farm_devices WHERE id = ?", (bound_device_id,)).fetchone():
            _record_event_locked(
                db,
                bound_device_id,
                "appium_stopped",
                summary=f"Stopped managed Appium on port {target} (PID {pid}).",
                details={"port": target, "managed_pid": pid, "ownership": "managed"},
                occurred_at=ts,
            )
    return {"port": target, "stopped": True, "ownership": "managed", "stopped_at": ts}


def managed_appium_status(*, probe: bool = True) -> dict[str, Any]:
    """Return ownership-explicit status separating Farm-managed (4725–4799) and external Appium instances."""
    full = appium_status(probe=probe)
    managed_ports = [p for p in full["ports"] if p.get("ownership") == "managed"]
    external_ports = [p for p in full["ports"] if p.get("ownership") == "external"]
    return {
        "checked_at": full["checked_at"],
        "managed_port_range": {"start": MANAGED_APPIUM_PORT_START, "end": MANAGED_APPIUM_PORT_END},
        "appium_on_path": full["appium_on_path"],
        "preview_mode": full["preview_mode"],
        "managed_count": len(managed_ports),
        "external_count": len(external_ports),
        "managed_ports": managed_ports,
        "external_ports": external_ports,
        "ports": full["ports"],
    }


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
        state = str(row.get("state") or "free")
        managed_pid = row.get("managed_pid")
        ownership = _ownership_for_pool_row(state, managed_pid, port)
        pid_alive = wb.process_exists(managed_pid) if (state == "managed" and managed_pid) else None
        ports_out.append({
            "port": port,
            "endpoint_url": str(row.get("endpoint_url") or f"http://127.0.0.1:{port}"),
            "state": state,
            "ownership": ownership,
            "device_id": str(row.get("device_id") or ""),
            "lease_id": str(row.get("lease_id") or ""),
            "managed_pid": managed_pid,
            "pid_alive": pid_alive,
            "reachable": bool(live_status.get("reachable")),
            "ready": bool(live_status.get("ready")),
            "version": str(live_status.get("version") or ""),
            "message": str(live_status.get("message") or ""),
            "updated_at": str(row.get("updated_at") or ""),
        })

    if APPIUM_PORT_START not in seen_ports:
        default_status = probed_map.get(APPIUM_PORT_START, {"reachable": False, "ready": False, "version": "", "message": ""})
        def_state = "external" if default_status.get("reachable") else "free"
        ports_out.insert(0, {
            "port": APPIUM_PORT_START,
            "endpoint_url": f"http://127.0.0.1:{APPIUM_PORT_START}",
            "state": def_state,
            "ownership": "external" if def_state == "external" else "external_reserved",
            "device_id": "",
            "lease_id": "",
            "managed_pid": None,
            "pid_alive": None,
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
        "managed_port_range": {"start": MANAGED_APPIUM_PORT_START, "end": MANAGED_APPIUM_PORT_END},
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
                    _record_event_locked(
                        db,
                        device_id,
                        "lease_reaped",
                        summary=f"Stale lease '{lease_id}' expired and was reaped (restored to {restored}).",
                        details={"lease_id": lease_id, "owner": str(row["owner"]), "appium_port": row["appium_port"], "availability": restored},
                        occurred_at=now_str,
                    )
                    if dev["availability"] != restored:
                        _record_event_locked(
                            db,
                            device_id,
                            "readiness_changed",
                            summary=f"Availability changed from {dev['availability']} to {restored} after lease reap.",
                            details={"from": dev["availability"], "to": restored, "source": "lease_reap"},
                            occurred_at=now_str,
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
        _record_event_locked(
            db,
            device["id"],
            "lease_acquired",
            summary=f"Lease acquired by '{clean_owner}' on Appium port {port}.",
            details={"lease_id": lease_id, "owner": clean_owner, "appium_port": port, "expires_at": expires_at},
            actor=clean_owner,
            occurred_at=created_at,
        )
        if device["availability"] != "busy":
            _record_event_locked(
                db,
                device["id"],
                "readiness_changed",
                summary=f"Availability changed from {device['availability']} to busy (lease {lease_id}).",
                details={"from": device["availability"], "to": "busy", "source": "lease_acquire"},
                actor=clean_owner,
                occurred_at=created_at,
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
            _record_event_locked(
                db,
                row["device_id"],
                "lease_released",
                summary=f"Lease '{lid}' released ({str(reason or 'released').strip()[:120]}).",
                details={"lease_id": lid, "owner": str(row["owner"]), "reason": str(reason or "released").strip()[:120], "availability": restored},
                occurred_at=ts,
            )
            if dev["availability"] != restored:
                _record_event_locked(
                    db,
                    row["device_id"],
                    "readiness_changed",
                    summary=f"Availability changed from {dev['availability']} to {restored} after lease release.",
                    details={"from": dev["availability"], "to": restored, "source": "lease_release"},
                    occurred_at=ts,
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


def list_device_events(device_id: str, *, limit: int = 100, event_type: str = "") -> list[dict[str, Any]]:
    bounded = max(1, min(500, int(limit or 100)))
    filt = str(event_type or "").strip()
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        if filt:
            rows = db.execute(
                """SELECT * FROM farm_device_events
                    WHERE device_id = ? AND event_type = ?
                    ORDER BY occurred_at DESC, rowid DESC
                    LIMIT ?""",
                (device_id, filt, bounded),
            ).fetchall()
        else:
            rows = db.execute(
                """SELECT * FROM farm_device_events
                    WHERE device_id = ?
                    ORDER BY occurred_at DESC, rowid DESC
                    LIMIT ?""",
                (device_id, bounded),
            ).fetchall()
    return [_row_to_event(r) for r in rows]


def record_device_event(
    device_ref: str,
    event_type: str,
    *,
    summary: str = "",
    details: dict[str, Any] | None = None,
    actor: str = "",
    allow_missing: bool = False,
) -> dict[str, Any] | None:
    """Record a lifecycle event against a device matched by ID, serial, or friendly name."""
    ref = str(device_ref or "").strip()
    if not ref:
        if allow_missing:
            return None
        raise ValueError("Device reference is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT id FROM farm_devices WHERE id = ?", (ref,)).fetchone()
        if not row:
            row = db.execute(
                "SELECT id FROM farm_devices WHERE serial = ? OR LOWER(friendly_name) = LOWER(?) LIMIT 1",
                (ref, ref),
            ).fetchone()
        if not row:
            if allow_missing:
                return None
            raise LookupError(f"Farm device '{ref}' was not found.")
        return _record_event_locked(
            db,
            str(row["id"]),
            event_type,
            summary=summary,
            details=details,
            actor=actor,
        )


def list_account_aliases(device_id: str) -> list[dict[str, Any]]:
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        rows = db.execute(
            """SELECT * FROM farm_account_aliases
                WHERE device_id = ?
                ORDER BY app_id ASC, account_alias ASC""",
            (device_id,),
        ).fetchall()
    return [_row_to_account_alias(r) for r in rows]


def upsert_account_alias(device_id: str, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """Create or update a per-device account alias and preparation status."""
    if not isinstance(payload, dict):
        raise ValueError("Account alias payload must be a JSON object.")
    app_id = str(payload.get("app_id") or "").strip()[:120]
    account_alias = str(payload.get("account_alias") or "").strip()[:120]
    status = str(payload.get("status") or "unprepared").strip().lower()
    notes = str(payload.get("notes") or "").strip()[:1000]
    if not app_id:
        raise ValueError("app_id is required.")
    if not account_alias:
        raise ValueError("account_alias is required.")
    if status not in VALID_ACCOUNT_STATUSES:
        raise ValueError(
            f"Unsupported account status {status!r}. Choose one of: {', '.join(VALID_ACCOUNT_STATUSES)}."
        )
    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        existing = db.execute(
            """SELECT id FROM farm_account_aliases
                WHERE device_id = ? AND app_id = ? AND account_alias = ?""",
            (device_id, app_id, account_alias),
        ).fetchone()
        if existing:
            rec_id = str(existing["id"])
            db.execute(
                """UPDATE farm_account_aliases
                      SET status = ?, notes = ?, updated_at = ?
                    WHERE id = ?""",
                (status, notes, ts, rec_id),
            )
            created = False
        else:
            rec_id = f"facct-{uuid.uuid4().hex[:12]}"
            db.execute(
                """INSERT INTO farm_account_aliases
                   (id, device_id, app_id, account_alias, status, notes, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (rec_id, device_id, app_id, account_alias, status, notes, ts),
            )
            created = True
        row = db.execute("SELECT * FROM farm_account_aliases WHERE id = ?", (rec_id,)).fetchone()
        _record_event_locked(
            db,
            device_id,
            "account_updated",
            summary=f"Account '{account_alias}' for '{app_id}' marked {status}.",
            details={"app_id": app_id, "account_alias": account_alias, "status": status, "created": created},
            occurred_at=ts,
        )
    return _row_to_account_alias(row), created


def assign_device_role(
    device_id: str,
    role: str,
    *,
    scenario_id: str = "",
    actor: str = "practitioner",
    replace: bool = True,
) -> dict[str, Any]:
    """Assign (or clear) a Canvas scenario role against an authoritative Farm device."""
    clean_role = str(role or "").strip()[:80]
    clean_scenario = str(scenario_id or "").strip()[:120]
    clean_actor = str(actor or "practitioner").strip()[:120] or "practitioner"
    ts = _iso_utc()
    replaced_device_id = ""

    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        if clean_role and current["archived"]:
            raise ValueError(f"Device '{current['friendly_name'] or device_id}' is archived and cannot be assigned a role.")

        if clean_role:
            others = db.execute(
                "SELECT * FROM farm_devices WHERE id != ? AND archived = 0",
                (device_id,),
            ).fetchall()
            for orow in others:
                odev = _row_to_device(orow)
                rmeta = odev.get("canvas_role_meta") or {}
                other_role = str(odev.get("canvas_role") or "").strip()
                other_scenario = str(rmeta.get("scenario_id") or "").strip()
                if other_role.casefold() == clean_role.casefold() and other_scenario == clean_scenario:
                    if not replace:
                        raise wb.ConflictError(
                            f"Role '{clean_role}' is already assigned to '{odev['friendly_name'] or odev['id']}'."
                        )
                    replaced_device_id = odev["id"]
                    cleared_details = dict(odev["details"])
                    cleared_details["canvas_role"] = ""
                    cleared_details.pop("canvas_role_meta", None)
                    db.execute(
                        "UPDATE farm_devices SET details_json = ?, updated_at = ? WHERE id = ?",
                        (_canonical_json(cleared_details), ts, odev["id"]),
                    )
                    _record_event_locked(
                        db,
                        odev["id"],
                        "role_assigned",
                        summary=f"Role '{clean_role}' reassigned to '{current['friendly_name'] or device_id}'.",
                        details={"role": "", "previous_role": clean_role, "scenario_id": clean_scenario, "reassigned_to": device_id},
                        actor=clean_actor,
                        occurred_at=ts,
                    )

        details = dict(current["details"])
        prev_role = str(current.get("canvas_role") or "")
        if clean_role:
            details["canvas_role"] = clean_role
            details["canvas_role_meta"] = {
                "role": clean_role,
                "scenario_id": clean_scenario,
                "assigned_at": ts,
                "assigned_by": clean_actor,
            }
            summary = (
                f"Assigned Canvas role '{clean_role}'"
                + (f" for scenario '{clean_scenario}'." if clean_scenario else ".")
            )
        else:
            details["canvas_role"] = ""
            details.pop("canvas_role_meta", None)
            summary = f"Cleared Canvas role '{prev_role}'." if prev_role else "Cleared Canvas role."

        db.execute(
            "UPDATE farm_devices SET details_json = ?, updated_at = ? WHERE id = ?",
            (_canonical_json(details), ts, device_id),
        )
        _record_event_locked(
            db,
            device_id,
            "role_assigned",
            summary=summary,
            details={"role": clean_role, "previous_role": prev_role, "scenario_id": clean_scenario, "replaced_device_id": replaced_device_id},
            actor=clean_actor,
            occurred_at=ts,
        )
        updated = _row_to_device(_require_device_row(db, device_id))

    return {
        "device": updated,
        "role": clean_role,
        "scenario_id": clean_scenario,
        "replaced_device_id": replaced_device_id,
        "assigned_at": ts,
    }


def _load_capability_register_index() -> dict[str, dict[str, Any]]:
    """Load reference versions and supported actions from docs/puma_app_capabilities.json."""
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "docs" / "puma_app_capabilities.json"
    if not path.is_file():
        return {}
    try:
        mtime = path.stat().st_mtime
        if _CAPABILITIES_REGISTER_CACHE["mtime"] == mtime:
            return _CAPABILITIES_REGISTER_CACHE["index"]
        raw = json.loads(path.read_text(encoding="utf-8"))
        index: dict[str, dict[str, Any]] = {}
        for app in raw.get("applications") or []:
            if not isinstance(app, dict):
                continue
            aid = str(app.get("id") or "").strip()
            if not aid:
                continue
            entrypoints = (app.get("upstream_support") or {}).get("entrypoints") or {}
            ref_ver = ""
            actions: list[str] = []
            for ep in entrypoints.values():
                if not isinstance(ep, dict):
                    continue
                if not ref_ver and ep.get("supported_version"):
                    ref_ver = str(ep.get("supported_version")).strip()
                for act in ep.get("actions") or []:
                    if isinstance(act, dict):
                        aname = str(act.get("name") or "").strip()
                        if aname and not aname.startswith("_") and aname not in actions:
                            actions.append(aname)
            prep_reqs = [
                str(x).strip()
                for x in (app.get("known_prerequisites_or_blockers") or [])
                if str(x).strip()
            ]
            index[aid] = {
                "app_id": aid,
                "name": str(app.get("name") or aid),
                "package_name": str(app.get("package") or app.get("android_package") or "").strip(),
                "reference_version": ref_ver,
                "supported_actions": actions,
                "prep_requirements": prep_reqs,
                "platform": str(app.get("platform") or ""),
            }
        _CAPABILITIES_REGISTER_CACHE["mtime"] = mtime
        _CAPABILITIES_REGISTER_CACHE["index"] = index
        return index
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def _row_to_compatibility(row: sqlite3.Row) -> dict[str, Any]:
    classification = str(row["classification"] or "untested")
    meta = CLASSIFICATION_META.get(classification, CLASSIFICATION_META["untested"])
    supported_actions = json.loads(row["supported_actions_json"] or "[]")
    tested_actions = json.loads(row["tested_actions_json"] or "{}")
    last_cfg = json.loads(row["last_tested_config_json"] or "{}")
    prep_reqs = json.loads(row["prep_requirements_json"] or "[]")
    passed_count = sum(
        1
        for entry in (tested_actions.values() if isinstance(tested_actions, dict) else ())
        if isinstance(entry, dict) and str(entry.get("status") or "").lower() in {"pass", "passed", "ok", "demonstrated"}
    )
    tested_count = len(tested_actions) if isinstance(tested_actions, dict) else 0
    installed_ver = str(row["installed_version"] or "")
    saved_caps = last_cfg.get("capability_levels") if isinstance(last_cfg, dict) and isinstance(last_cfg.get("capability_levels"), dict) else {}
    from puma_canvas.compatibility.matrix import evaluate_capability_levels
    cap_levels = evaluate_capability_levels(
        declared=bool(saved_caps.get("declared", bool(supported_actions))),
        available=bool(saved_caps.get("available", classification != "unavailable" and bool(installed_ver))),
        operational=bool(saved_caps.get("operational", classification in {"demonstrated_compatible", "partially_compatible"})),
        demonstrated=bool(saved_caps.get("demonstrated", passed_count > 0)),
    )
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "app_id": str(row["app_id"]),
        "package_name": str(row["package_name"] or ""),
        "installed_version": installed_ver,
        "reference_version": str(row["reference_version"] or ""),
        "android_version": str(row["android_version"] or ""),
        "manufacturer": str(row["manufacturer"] or ""),
        "model": str(row["model"] or ""),
        "environment_kind": str(row["environment_kind"] or "unknown"),
        "locale": str(row["locale"] or ""),
        "supported_actions": copy.deepcopy(supported_actions),
        "tested_actions": copy.deepcopy(tested_actions),
        "supported_action_count": len(supported_actions),
        "tested_action_count": tested_count,
        "passed_action_count": passed_count,
        "capability_levels": cap_levels,
        "last_tested_config": copy.deepcopy(last_cfg),
        "success_count": int(row["success_count"] or 0),
        "failure_count": int(row["failure_count"] or 0),
        "prep_requirements": copy.deepcopy(prep_reqs),
        "limitations": str(row["limitations"] or ""),
        "classification": classification,
        "classification_label": meta["label"],
        "classification_tone": meta["tone"],
        "last_diagnostic_summary": str(row["last_diagnostic_summary"] or ""),
        "last_diagnostic_technical": str(row["last_diagnostic_technical"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _find_installed_package(device: dict[str, Any], package_name: str) -> dict[str, Any] | None:
    pkg = str(package_name or "").strip()
    if not pkg:
        return None
    for item in device.get("packages") or []:
        if str(item.get("package") or "").strip() == pkg:
            return item
    return None


def record_compatibility_result(
    device_id: str,
    app_id: str,
    *,
    action_id: str = "",
    passed: bool | None = None,
    package_name: str = "",
    installed_version: str = "",
    reference_version: str = "",
    supported_actions: list[str] | tuple[str, ...] | None = None,
    prep_requirements: list[str] | tuple[str, ...] | None = None,
    limitations: str = "",
    error_text: str = "",
    page_source: str = "",
    diagnostic_category: str = "",
    diagnostic_summary: str = "",
    diagnostic_technical: str = "",
    adapters_applied: list[str] | tuple[str, ...] | None = None,
    verified_incompatibility: bool = False,
    explicit_classification: str = "",
    tested_config: dict[str, Any] | None = None,
    actor: str = "practitioner",
) -> tuple[dict[str, Any], bool]:
    """Persist an app compatibility observation with strict classification honesty rules."""
    clean_app = str(app_id or "").strip()[:120]
    if not clean_app:
        raise ValueError("app_id is required.")
    if explicit_classification:
        normalize_classification(explicit_classification)

    reg_index = _load_capability_register_index()
    reg_info = reg_index.get(clean_app) or {}
    clean_action = str(action_id or "").strip()[:120]
    adapters = [str(a).strip() for a in (adapters_applied or ()) if str(a).strip()]
    ts = _iso_utc()

    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        existing_row = db.execute(
            "SELECT * FROM farm_app_compatibility WHERE device_id = ? AND app_id = ?",
            (device["id"], clean_app),
        ).fetchone()
        existing = _row_to_compatibility(existing_row) if existing_row else None

        pkg = str(
            package_name
            or (existing["package_name"] if existing else "")
            or reg_info.get("package_name")
            or ""
        ).strip()[:160]
        installed_pkg = _find_installed_package(device, pkg) if pkg else None
        inst_ver = str(
            installed_version
            or (installed_pkg or {}).get("app_version")
            or (existing["installed_version"] if existing else "")
            or ""
        ).strip()[:80]
        ref_ver = str(
            reference_version
            or (existing["reference_version"] if existing else "")
            or reg_info.get("reference_version")
            or ""
        ).strip()[:80]
        sup_actions = list(
            supported_actions
            if supported_actions is not None
            else (
                existing["supported_actions"]
                if existing and existing["supported_actions"]
                else reg_info.get("supported_actions") or []
            )
        )
        sup_actions = [str(a).strip() for a in sup_actions if str(a).strip() and not str(a).startswith("_")]
        prep_reqs = list(
            prep_requirements
            if prep_requirements is not None
            else (
                existing["prep_requirements"]
                if existing and existing["prep_requirements"]
                else reg_info.get("prep_requirements") or []
            )
        )
        prep_reqs = [str(p).strip() for p in prep_reqs if str(p).strip()]

        tested_actions: dict[str, Any] = copy.deepcopy(existing["tested_actions"]) if existing else {}
        success_count = int(existing["success_count"]) if existing else 0
        failure_count = int(existing["failure_count"]) if existing else 0
        diag_cat = str(diagnostic_category or "").strip().lower()
        diag_summary = str(diagnostic_summary or "").strip()
        diag_technical = str(diagnostic_technical or "").strip()

        if passed is True:
            success_count += 1
        elif passed is False:
            failure_count += 1
            if not diag_summary or not diag_technical or not diag_cat:
                diag = diagnose_failure(
                    app_id=clean_app,
                    error_text=error_text or f"Action '{clean_action or 'unknown'}' failed.",
                    page_source=page_source,
                    os_version=device["android_version"],
                    installed_version=inst_ver,
                    reference_version=ref_ver,
                    manufacturer=device["manufacturer"],
                    locale=device["locale"],
                    metadata={"diagnostic_category": diag_cat} if diag_cat else None,
                )
                diag_cat = diag_cat or diag.category
                diag_summary = diag_summary or diag.summary
                diag_technical = diag_technical or diag.technical_details

        if clean_action:
            prev_act = tested_actions.get(clean_action) if isinstance(tested_actions.get(clean_action), dict) else {}
            p_cnt = int(prev_act.get("passed_count") or 0) + (1 if passed is True else 0)
            f_cnt = int(prev_act.get("failed_count") or 0) + (1 if passed is False else 0)
            if passed is True:
                act_status = "pass"
            elif passed is False:
                act_status = "fail"
            else:
                act_status = str(prev_act.get("status") or "untested")
            tested_actions[clean_action] = {
                "status": act_status,
                "passed_count": p_cnt,
                "failed_count": f_cnt,
                "last_error": "" if passed is True else str(error_text or prev_act.get("last_error") or "")[:400],
                "diagnostic_category": "" if passed is True else (diag_cat or str(prev_act.get("diagnostic_category") or "")),
                "adapters_applied": sorted(set([*(prev_act.get("adapters_applied") or []), *adapters])),
                "updated_at": ts,
            }

        is_installed = bool(installed_pkg is not None or inst_ver or passed is not None or not pkg)
        if explicit_classification == "unavailable":
            is_installed = False

        classified = classify_compatibility(
            installed=is_installed,
            installed_version=inst_ver,
            reference_version=ref_ver,
            supported_actions=sup_actions,
            tested_actions=tested_actions,
            success_count=success_count,
            failure_count=failure_count,
            prep_requirements=prep_reqs,
            diagnostic_category=diag_cat,
            verified_incompatibility=verified_incompatibility,
            explicit_classification=explicit_classification,
        )
        final_classification = classified["classification"]
        if not diag_summary:
            diag_summary = classified["reason"]
        if not diag_technical and classified["notes"]:
            diag_technical = "; ".join(classified["notes"])
        elif existing and not diag_technical and passed is None:
            diag_technical = existing["last_diagnostic_technical"]

        final_limitations = str(
            limitations if limitations else (existing["limitations"] if existing else "")
        ).strip()[:1000]
        if classified["version_differs"] and not final_limitations:
            final_limitations = f"Installed {inst_ver} differs from reference {ref_ver}."

        last_cfg = {
            "android_version": device["android_version"],
            "manufacturer": device["manufacturer"],
            "model": device["model"],
            "environment_kind": device["environment_kind"],
            "locale": device["locale"],
            "installed_version": inst_ver,
            "reference_version": ref_ver,
            "adapters_applied": adapters,
            **(tested_config if isinstance(tested_config, dict) else {}),
        }

        if existing:
            rec_id = existing["id"]
            created = False
            db.execute(
                """UPDATE farm_app_compatibility SET
                    package_name = ?, installed_version = ?, reference_version = ?,
                    android_version = ?, manufacturer = ?, model = ?,
                    environment_kind = ?, locale = ?,
                    supported_actions_json = ?, tested_actions_json = ?,
                    last_tested_config_json = ?, success_count = ?, failure_count = ?,
                    prep_requirements_json = ?, limitations = ?, classification = ?,
                    last_diagnostic_summary = ?, last_diagnostic_technical = ?, updated_at = ?
                   WHERE id = ?""",
                (
                    pkg,
                    inst_ver,
                    ref_ver,
                    device["android_version"],
                    device["manufacturer"],
                    device["model"],
                    device["environment_kind"],
                    device["locale"],
                    _canonical_json(sup_actions),
                    _canonical_json(tested_actions),
                    _canonical_json(last_cfg),
                    success_count,
                    failure_count,
                    _canonical_json(prep_reqs),
                    final_limitations,
                    final_classification,
                    diag_summary[:600],
                    diag_technical[:1200],
                    ts,
                    rec_id,
                ),
            )
        else:
            rec_id = f"fcompat-{uuid.uuid4().hex[:12]}"
            created = True
            db.execute(
                """INSERT INTO farm_app_compatibility (
                    id, device_id, app_id, package_name, installed_version, reference_version,
                    android_version, manufacturer, model, environment_kind, locale,
                    supported_actions_json, tested_actions_json, last_tested_config_json,
                    success_count, failure_count, prep_requirements_json, limitations,
                    classification, last_diagnostic_summary, last_diagnostic_technical, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rec_id,
                    device["id"],
                    clean_app,
                    pkg,
                    inst_ver,
                    ref_ver,
                    device["android_version"],
                    device["manufacturer"],
                    device["model"],
                    device["environment_kind"],
                    device["locale"],
                    _canonical_json(sup_actions),
                    _canonical_json(tested_actions),
                    _canonical_json(last_cfg),
                    success_count,
                    failure_count,
                    _canonical_json(prep_reqs),
                    final_limitations,
                    final_classification,
                    diag_summary[:600],
                    diag_technical[:1200],
                    ts,
                ),
            )
        row = db.execute("SELECT * FROM farm_app_compatibility WHERE id = ?", (rec_id,)).fetchone()
        _record_event_locked(
            db,
            device["id"],
            "compatibility_recorded",
            summary=(
                f"Compatibility for '{clean_app}' recorded as {final_classification.replace('_', ' ')}"
                + (f" (action: {clean_action})." if clean_action else ".")
            ),
            details={
                "app_id": clean_app,
                "action_id": clean_action,
                "passed": passed,
                "classification": final_classification,
                "adapters_applied": adapters,
                "created": created,
            },
            actor=actor,
            occurred_at=ts,
        )
    return _row_to_compatibility(row), created


def list_compatibility_matrix(
    device_id: str = "",
    *,
    classification: str = "",
    app_id: str = "",
) -> dict[str, Any]:
    """Return the 7-classification compatibility matrix for one device or the whole farm."""
    filt_cls = normalize_classification(classification) if str(classification or "").strip() and str(classification).strip().lower() != "all" else ""
    filt_app = str(app_id or "").strip()
    did = str(device_id or "").strip()

    if not did:
        clauses: list[str] = []
        params: list[Any] = []
        if filt_cls:
            clauses.append("classification = ?")
            params.append(filt_cls)
        if filt_app:
            clauses.append("app_id = ?")
            params.append(filt_app)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with wb.transaction() as db:
            ensure_schema(db)
            rows = db.execute(
                f"SELECT * FROM farm_app_compatibility {where_sql} ORDER BY app_id ASC, device_id ASC",
                params,
            ).fetchall()
        entries = [_row_to_compatibility(r) for r in rows]
        return {
            "device_id": "",
            "checked_at": _iso_utc(),
            "classifications": [
                {"id": cid, **CLASSIFICATION_META[cid]} for cid in COMPAT_CLASSIFICATIONS
            ],
            "summary": summarize_classifications(entries),
            "apps": entries,
        }

    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, did))
        saved_rows = db.execute(
            "SELECT * FROM farm_app_compatibility WHERE device_id = ?",
            (device["id"],),
        ).fetchall()
    saved_by_app = {str(r["app_id"]): _row_to_compatibility(r) for r in saved_rows}
    reg_index = _load_capability_register_index()
    catalog_rows = _load_catalog_rows()
    catalog_by_id = {str(r.get("id") or ""): r for r in catalog_rows if r.get("id")}
    all_app_ids = sorted(set(reg_index.keys()) | set(catalog_by_id.keys()) | set(saved_by_app.keys()))
    installed_by_pkg = {
        str(p.get("package") or "").strip(): p
        for p in device["packages"]
        if str(p.get("package") or "").strip()
    }

    entries: list[dict[str, Any]] = []
    catalog_pkgs: set[str] = set()
    for aid in all_app_ids:
        if filt_app and aid != filt_app:
            continue
        reg = reg_index.get(aid) or {}
        cat = catalog_by_id.get(aid) or {}
        rec = saved_by_app.get(aid)
        # Skip iOS-only catalogue rows when evaluating Android devices unless explicitly recorded.
        if not rec and str(reg.get("platform") or "").lower() == "ios":
            continue
        pkg = str(
            (rec["package_name"] if rec else "")
            or cat.get("package")
            or reg.get("package_name")
            or ""
        ).strip()
        if pkg:
            catalog_pkgs.add(pkg)
        installed = installed_by_pkg.get(pkg) if pkg else None
        inst_ver = str((installed or {}).get("app_version") or (rec["installed_version"] if rec else "") or "").strip()
        ref_ver = str(
            (rec["reference_version"] if rec else "")
            or (cat.get("pins")[0] if cat.get("pins") else "")
            or reg.get("reference_version")
            or ""
        ).strip()
        sup_actions = list(
            (rec["supported_actions"] if rec and rec["supported_actions"] else None)
            or reg.get("supported_actions")
            or []
        )
        prep_reqs = list(
            (rec["prep_requirements"] if rec and rec["prep_requirements"] else None)
            or reg.get("prep_requirements")
            or []
        )
        if rec:
            item = copy.deepcopy(rec)
            item["name"] = str(cat.get("name") or reg.get("name") or aid)
            item["package_name"] = pkg
            item["installed_version"] = inst_ver
            item["reference_version"] = ref_ver
            item["supported_actions"] = sup_actions
            item["supported_action_count"] = len(sup_actions)
            item["prep_requirements"] = prep_reqs
            item["in_inventory"] = installed is not None
            if (
                installed is None
                and not rec["success_count"]
                and not rec["failure_count"]
                and pkg
                and str(rec.get("classification") or "").strip().lower() in ("", "untested", "unavailable")
            ):
                item["classification"] = "unavailable"
                item["classification_label"] = CLASSIFICATION_META["unavailable"]["label"]
                item["classification_tone"] = CLASSIFICATION_META["unavailable"]["tone"]
                item["last_diagnostic_summary"] = "Not present in this device's saved package inventory."
        else:
            classified = classify_compatibility(
                installed=installed is not None,
                installed_version=inst_ver,
                reference_version=ref_ver,
                supported_actions=sup_actions,
                prep_requirements=prep_reqs,
            )
            cls_id = classified["classification"]
            item = {
                "id": "",
                "device_id": device["id"],
                "app_id": aid,
                "name": str(cat.get("name") or reg.get("name") or aid),
                "package_name": pkg,
                "installed_version": inst_ver,
                "reference_version": ref_ver,
                "android_version": device["android_version"],
                "manufacturer": device["manufacturer"],
                "model": device["model"],
                "environment_kind": device["environment_kind"],
                "locale": device["locale"],
                "supported_actions": sup_actions,
                "tested_actions": {},
                "supported_action_count": len(sup_actions),
                "tested_action_count": 0,
                "passed_action_count": 0,
                "last_tested_config": {},
                "success_count": 0,
                "failure_count": 0,
                "prep_requirements": prep_reqs,
                "limitations": (
                    f"Installed {inst_ver} differs from reference {ref_ver}."
                    if classified["version_differs"]
                    else ""
                ),
                "classification": cls_id,
                "classification_label": CLASSIFICATION_META[cls_id]["label"],
                "classification_tone": CLASSIFICATION_META[cls_id]["tone"],
                "last_diagnostic_summary": classified["reason"],
                "last_diagnostic_technical": "; ".join(classified["notes"]),
                "in_inventory": installed is not None,
                "updated_at": "",
            }
        entries.append(item)

    full_summary = summarize_classifications(entries)
    filtered_entries = [
        e for e in entries if (not filt_cls or e["classification"] == filt_cls)
    ]
    other_installed = [
        copy.deepcopy(p)
        for pkg, p in sorted(installed_by_pkg.items())
        if pkg not in catalog_pkgs
    ]
    return {
        "device_id": device["id"],
        "device_name": device["friendly_name"] or device["model"] or device["id"],
        "environment_kind": device["environment_kind"],
        "android_version": device["android_version"],
        "locale": device["locale"],
        "checked_at": _iso_utc(),
        "classifications": [
            {"id": cid, **CLASSIFICATION_META[cid]} for cid in COMPAT_CLASSIFICATIONS
        ],
        "summary": full_summary,
        "total_apps": len(entries),
        "apps": filtered_entries,
        "other_installed": other_installed,
    }


def get_compatibility_readiness_issues(
    device_id: str,
    app_ids: list[str] | tuple[str, ...],
    *,
    action_map: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Evaluate compatibility readiness issues for a set of apps on a device."""
    matrix = list_compatibility_matrix(device_id)
    by_app = {row["app_id"]: row for row in matrix["apps"]}
    clean_ids: list[str] = []
    seen: set[str] = set()
    for raw in app_ids or ():
        aid = str(raw or "").strip()
        if aid and aid not in seen:
            clean_ids.append(aid)
            seen.add(aid)

    issues: list[dict[str, Any]] = []
    blocking = False
    for aid in clean_ids:
        row = by_app.get(aid)
        if not row:
            issues.append({
                "app_id": aid,
                "classification": "untested",
                "severity": "warning",
                "summary": f"No compatibility record found for '{aid}' on this device.",
                "recommended_action": "Run a compatibility check or record an initial test before relying on this action.",
                "technical_details": f"device={device_id}; app={aid}; status=not_in_matrix",
            })
            continue
        cls_id = row["classification"]
        requested_actions = (action_map or {}).get(aid) or []
        if cls_id == "unavailable":
            blocking = True
            issues.append({
                "app_id": aid,
                "classification": cls_id,
                "severity": "blocker",
                "summary": f"{row.get('name') or aid} is not installed on this device.",
                "recommended_action": "Install the app on this disposable virtual device (or select a device where it is present).",
                "technical_details": row["last_diagnostic_technical"] or f"package={row['package_name']}",
            })
        elif cls_id == "known_incompatible":
            blocking = True
            issues.append({
                "app_id": aid,
                "classification": cls_id,
                "severity": "blocker",
                "summary": row["last_diagnostic_summary"] or f"{row.get('name') or aid} is known incompatible on this configuration.",
                "recommended_action": "Choose a compatible device/OS/version or apply a verified adapter.",
                "technical_details": row["last_diagnostic_technical"],
            })
        elif cls_id == "preparation_required":
            blocking = True
            issues.append({
                "app_id": aid,
                "classification": cls_id,
                "severity": "blocker",
                "summary": row["last_diagnostic_summary"] or f"{row.get('name') or aid} requires preparation before running.",
                "recommended_action": "Complete first-run setup, grant permissions, sign in, or switch locale to English first.",
                "technical_details": row["last_diagnostic_technical"],
            })
        elif cls_id == "version_difference":
            issues.append({
                "app_id": aid,
                "classification": cls_id,
                "severity": "warning",
                "summary": (
                    f"{row.get('name') or aid} version {row['installed_version']} differs from "
                    f"reference {row['reference_version']}. Compatibility is not yet verified."
                ),
                "recommended_action": "Proceed cautiously and record the outcome to update the compatibility matrix.",
                "technical_details": row["last_diagnostic_technical"],
            })
        elif cls_id == "untested":
            issues.append({
                "app_id": aid,
                "classification": cls_id,
                "severity": "warning",
                "summary": row["last_diagnostic_summary"] or f"{row.get('name') or aid} has not been tested on this device yet.",
                "recommended_action": "Run a dry or lab verification pass to gather compatibility evidence.",
                "technical_details": row["last_diagnostic_technical"],
            })
        elif cls_id == "partially_compatible":
            tested = row.get("tested_actions") or {}
            failed_req = [
                a for a in requested_actions
                if isinstance(tested.get(a), dict) and tested[a].get("status") == "fail"
            ]
            untested_req = [a for a in requested_actions if a not in tested]
            if failed_req:
                blocking = True
                issues.append({
                    "app_id": aid,
                    "classification": cls_id,
                    "severity": "blocker",
                    "summary": f"Requested action(s) failed previously for {row.get('name') or aid}: {', '.join(failed_req)}.",
                    "recommended_action": "Inspect diagnostics and resolve the failing action before running this scenario.",
                    "technical_details": row["last_diagnostic_technical"],
                })
            elif untested_req:
                issues.append({
                    "app_id": aid,
                    "classification": cls_id,
                    "severity": "warning",
                    "summary": f"Requested action(s) not yet verified for {row.get('name') or aid}: {', '.join(untested_req)}.",
                    "recommended_action": "Test those specific actions on this device before relying on full coverage.",
                    "technical_details": row["last_diagnostic_technical"],
                })
            else:
                issues.append({
                    "app_id": aid,
                    "classification": cls_id,
                    "severity": "info",
                    "summary": row["last_diagnostic_summary"] or f"{row.get('name') or aid} is partially compatible on this device.",
                    "recommended_action": "Monitor untested actions and review limitations.",
                    "technical_details": row["last_diagnostic_technical"],
                })

    return {
        "device_id": matrix["device_id"],
        "device_name": matrix["device_name"],
        "checked_apps": clean_ids,
        "blocking": blocking,
        "ok": not blocking,
        "issues": issues,
        "checked_at": _iso_utc(),
    }


def _is_protected_device(device: dict[str, Any]) -> bool:
    name = str(device.get("friendly_name") or "").strip()
    details = device.get("details") if isinstance(device.get("details"), dict) else {}
    avd_name = str(details.get("avd_name") or "").strip()
    if name in PROTECTED_AVD_NAMES or avd_name in PROTECTED_AVD_NAMES:
        return True
    if details.get("protected") is True:
        return True
    return False


def install_local_apk(
    device_id: str,
    apk_path: str,
    *,
    allow_physical: bool = False,
    replace: bool = True,
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Safely install a local ``.apk`` onto a disposable virtual device (with audit event).

    Refuses protected AVDs and non-disposable (physical / unknown) devices by default.
    """
    from pathlib import Path

    if wb.PREVIEW_ONLY:
        raise PermissionError("APK installation is disabled in demonstration mode.")
    raw_path = str(apk_path or "").strip()
    if not raw_path:
        raise ValueError("apk_path is required.")
    resolved = Path(raw_path).expanduser().resolve(strict=False)
    if resolved.suffix.lower() != ".apk":
        raise ValueError("Only local '.apk' files can be installed.")
    if not resolved.is_file():
        raise ValueError(f"APK file was not found: {resolved}")

    sha256_hash = hashlib.sha256()
    with resolved.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            sha256_hash.update(chunk)
    digest = sha256_hash.hexdigest()
    size_bytes = resolved.stat().st_size

    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))

    if device["archived"]:
        raise ValueError(f"Device '{device['friendly_name'] or device_id}' is archived; restore it first.")
    if _is_protected_device(device):
        raise PermissionError(
            f"Device '{device['friendly_name'] or device_id}' is marked protected; refusing APK installation."
        )
    if device["environment_kind"] != "virtual" and not allow_physical:
        raise PermissionError(
            f"Refusing APK installation on non-disposable ({device['environment_kind']}) device "
            f"'{device['friendly_name'] or device_id}' without explicit allow_physical=True."
        )
    serial = str(device.get("serial") or "").strip()
    if not serial:
        raise ValueError("Device has no ADB serial configured.")

    args = ["-s", serial, "install"]
    if replace:
        args.append("-r")
    args.append(str(resolved))
    ts = _iso_utc()
    try:
        output = str(wb._adb(*args, timeout=120) or "").strip()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        with wb.transaction() as db:
            ensure_schema(db)
            _record_event_locked(
                db,
                device["id"],
                "apk_install_failed",
                summary=f"Failed to install '{resolved.name}': {err}",
                details={
                    "apk_name": resolved.name,
                    "apk_sha256": digest,
                    "size_bytes": size_bytes,
                    "serial": serial,
                    "allow_physical": bool(allow_physical),
                    "error": str(err)[:400],
                },
                actor=actor,
                occurred_at=ts,
            )
        raise RuntimeError(f"ADB install failed for '{resolved.name}': {err}") from err

    if "success" not in output.lower():
        with wb.transaction() as db:
            ensure_schema(db)
            _record_event_locked(
                db,
                device["id"],
                "apk_install_failed",
                summary=f"ADB did not report Success when installing '{resolved.name}'.",
                details={
                    "apk_name": resolved.name,
                    "apk_sha256": digest,
                    "size_bytes": size_bytes,
                    "serial": serial,
                    "allow_physical": bool(allow_physical),
                    "adb_output": output[:400],
                },
                actor=actor,
                occurred_at=ts,
            )
        raise RuntimeError(f"ADB install did not succeed for '{resolved.name}': {output or 'no output'}")

    with wb.transaction() as db:
        ensure_schema(db)
        _record_event_locked(
            db,
            device["id"],
            "apk_installed",
            summary=f"Installed '{resolved.name}' (SHA-256 {digest[:12]}) on {serial}.",
            details={
                "apk_name": resolved.name,
                "apk_path": str(resolved),
                "apk_sha256": digest,
                "size_bytes": size_bytes,
                "serial": serial,
                "environment_kind": device["environment_kind"],
                "allow_physical": bool(allow_physical),
                "replace": bool(replace),
                "adb_output": output[:400],
            },
            actor=actor,
            occurred_at=ts,
        )

    return {
        "device_id": device["id"],
        "serial": serial,
        "apk_path": str(resolved),
        "apk_name": resolved.name,
        "sha256": digest,
        "size_bytes": size_bytes,
        "installed": True,
        "allow_physical": bool(allow_physical),
        "adb_output": output,
        "installed_at": ts,
    }


def reconnect_device(device_id: str, *, actor: str = "practitioner") -> dict[str, Any]:
    """Recover ADB connectivity for a single target serial without disturbing other devices."""
    if wb.PREVIEW_ONLY:
        raise PermissionError("ADB reconnect is disabled in demonstration mode.")
    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
    if device["archived"]:
        raise ValueError(f"Device '{device['friendly_name'] or device_id}' is archived; restore it first.")
    serial = str(device.get("serial") or "").strip()
    if not serial:
        raise ValueError("Device has no ADB serial or TCP endpoint configured.")

    is_wireless = bool(":" in serial)
    cmd_args = ("connect", serial) if is_wireless else ("-s", serial, "reconnect")
    ts = _iso_utc()
    reconnect_output = ""
    reconnect_error = ""
    try:
        reconnect_output = str(wb._adb(*cmd_args, timeout=15) or "").strip()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        reconnect_error = str(err)

    adb_state = "offline"
    try:
        state_out = str(wb._adb("-s", serial, "get-state", timeout=10) or "").strip().lower()
        if state_out:
            adb_state = state_out.splitlines()[-1].strip()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        adb_state = "offline"

    online = adb_state == "device"
    prev_avail = device["availability"]
    if online:
        new_avail = "busy" if device["active_lease_id"] else "ready"
    else:
        new_avail = "busy" if device["active_lease_id"] else "offline"

    new_details = {**device["details"], "last_state": adb_state}
    with wb.transaction() as db:
        ensure_schema(db)
        if online:
            db.execute(
                """UPDATE farm_devices
                      SET availability = ?, last_seen_at = ?, details_json = ?, updated_at = ?
                    WHERE id = ?""",
                (new_avail, ts, _canonical_json(new_details), ts, device["id"]),
            )
        else:
            db.execute(
                """UPDATE farm_devices
                      SET availability = ?, details_json = ?, updated_at = ?
                    WHERE id = ?""",
                (new_avail, _canonical_json(new_details), ts, device["id"]),
            )
        evt_type = "device_reconnected" if online else "device_reconnect_failed"
        summary = (
            f"Reconnected {device['friendly_name'] or serial} ({serial}): state={adb_state}."
            if online
            else f"Reconnect attempt for {device['friendly_name'] or serial} ({serial}) ended in state={adb_state}."
        )
        _record_event_locked(
            db,
            device["id"],
            evt_type,
            summary=summary,
            details={
                "serial": serial,
                "command": "adb " + " ".join(cmd_args),
                "output": (reconnect_output or reconnect_error)[:400],
                "adb_state": adb_state,
                "previous_availability": prev_avail,
                "availability": new_avail,
                "wireless": is_wireless,
            },
            actor=actor,
            occurred_at=ts,
        )
        if prev_avail != new_avail:
            _record_event_locked(
                db,
                device["id"],
                "readiness_changed",
                summary=f"Availability changed from {prev_avail} to {new_avail} after reconnect.",
                details={"from": prev_avail, "to": new_avail, "source": "reconnect"},
                actor=actor,
                occurred_at=ts,
            )

    return {
        "device_id": device["id"],
        "serial": serial,
        "reconnected": online,
        "adb_state": adb_state,
        "availability": new_avail,
        "previous_availability": prev_avail,
        "command": "adb " + " ".join(cmd_args),
        "output": reconnect_output or reconnect_error,
        "checked_at": ts,
    }


def _build_provision_target(device: dict[str, Any], *, confirm_disposable: bool = False) -> dict[str, Any]:
    details = device.get("details") if isinstance(device.get("details"), dict) else {}
    serial = str(device.get("serial") or "").strip()
    origin = classify_device_origin(
        serial,
        transport=str(device.get("connection_type") or ""),
        props=details,
        is_synthetic=bool(details.get("is_synthetic")),
    )
    avd_name = str(details.get("avd_name") or device.get("friendly_name") or "").strip()
    is_protected = _is_protected_device(device)
    is_physical = device.get("environment_kind") == "physical" or origin == "physical"
    return {
        "serial": serial,
        "avd_name": avd_name,
        "disposable": bool(confirm_disposable or details.get("disposable") is True),
        "protected": is_protected,
        "is_physical": is_physical,
        "environment_kind": str(device.get("environment_kind") or ("virtual" if origin in {"virtual", "synthetic"} else "unknown")),
    }


def preview_synthetic_population(
    device_id: str,
    bundle_dir: str,
    *,
    include_videos: bool = True,
    include_vcf: bool = True,
    include_content_provider_contacts: bool = False,
    use_tar_stream: bool = False,
    content_origin: str = "",
    confirm_disposable: bool = True,
) -> dict[str, Any]:
    """Build a read-only Populate/Prepare preview plan for a disposable Farm emulator."""
    device = get_device(device_id)
    target = _build_provision_target(device, confirm_disposable=confirm_disposable)
    result = synthetic_provisioner.preview_provisioning_plan(
        bundle_dir,
        target,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
        use_tar_stream=use_tar_stream,
        content_origin=content_origin,
    )
    result["device_id"] = device["id"]
    result["preparation_notes"] = get_preparation_compatibility_entries(
        os_version=device.get("android_version", ""),
    )
    return result


def execute_synthetic_population(
    device_id: str,
    bundle_dir: str,
    *,
    confirm_disposable: bool = False,
    include_videos: bool = True,
    include_vcf: bool = True,
    include_content_provider_contacts: bool = False,
    use_tar_stream: bool = False,
    content_origin: str = "",
    index_media: bool = True,
    api_level: int | None = None,
    adb_runner: synthetic_provisioner.AdbRunner | None = None,
    tar_stream_runner: synthetic_provisioner.TarStreamRunner | None = None,
    manifest_out_path: str | None = None,
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Execute controlled synthetic fixture provisioning against a disposable Farm emulator."""
    if wb.PREVIEW_ONLY:
        raise PermissionError("Synthetic provisioning is disabled in demonstration mode.")
    if not confirm_disposable:
        raise PermissionError(
            "Explicit confirm_disposable=True confirmation is required before populating a device."
        )
    device = get_device(device_id)
    target = _build_provision_target(device, confirm_disposable=True)
    manifest = synthetic_provisioner.provision_studio_bundle(
        bundle_dir,
        target,
        adb_runner=adb_runner,
        tar_stream_runner=tar_stream_runner,
        use_tar_stream=use_tar_stream,
        index_media=index_media,
        api_level=api_level,
        content_origin=content_origin,
        dry_run=False,
        include_videos=include_videos,
        include_vcf=include_vcf,
        include_content_provider_contacts=include_content_provider_contacts,
        manifest_out_path=manifest_out_path,
    )
    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        _record_event_locked(
            db,
            device["id"],
            "synthetic_population_executed",
            summary=(
                f"Provisioned {manifest['summary_counts']['verified']} verified fixture(s) "
                f"({manifest['content_origin']}) via {manifest['execution_method']}."
            ),
            details={
                "execution_method": manifest["execution_method"],
                "content_origin": manifest["content_origin"],
                "summary_counts": manifest["summary_counts"],
                "media_index_summary": manifest.get("media_index_summary") or {},
            },
            actor=actor,
            occurred_at=ts,
        )
    return {"device_id": device["id"], "manifest": manifest}


def verify_synthetic_population(
    device_id: str,
    manifest: dict[str, Any],
    *,
    app_package: str = "",
    observed_in_app_db: bool = False,
    observation_evidence: str = "",
    api_level: int | None = None,
    adb_runner: synthetic_provisioner.AdbRunner | None = None,
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Verify staged fixture integrity, MediaStore indexing, and honest app-visibility status."""
    device = get_device(device_id)
    transfer = synthetic_provisioner.verify_transfer(
        manifest,
        adb_runner=adb_runner,
        api_level=api_level,
        check_mediastore=True,
    )
    visibility = synthetic_provisioner.verify_app_visibility(
        transfer["manifest"],
        app_package=app_package,
        observed_in_app_db=observed_in_app_db,
        observation_evidence=observation_evidence,
        adb_runner=adb_runner,
        probe_mediastore=False,
    )
    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        _record_event_locked(
            db,
            device["id"],
            "synthetic_population_verified",
            summary=(
                f"Verified staged fixtures: transfer_verified={transfer['transfer_verified']}, "
                f"mediastore={visibility['mediastore_status']}, app_db={visibility['app_db_visibility']}."
            ),
            details={
                "transfer_verified": transfer["transfer_verified"],
                "media_index_summary": transfer["media_index_summary"],
                "app_db_visibility": visibility["app_db_visibility"],
            },
            actor=actor,
            occurred_at=ts,
        )
    return {"device_id": device["id"], "transfer": transfer, "app_visibility": visibility}


def remove_synthetic_population(
    device_id: str,
    manifest: dict[str, Any],
    *,
    confirm_disposable: bool = False,
    dry_run: bool = False,
    api_level: int | None = None,
    adb_runner: synthetic_provisioner.AdbRunner | None = None,
    manifest_out_path: str | None = None,
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Remove manifested synthetic fixtures strictly within ``PUMA_SYNTHETIC`` roots."""
    if not dry_run and wb.PREVIEW_ONLY:
        raise PermissionError("Synthetic fixture removal is disabled in demonstration mode.")
    if not dry_run and not confirm_disposable:
        raise PermissionError(
            "Explicit confirm_disposable=True confirmation is required before removing fixtures."
        )
    device = get_device(device_id)
    updated_manifest = synthetic_provisioner.remove_provisioned_resources(
        manifest,
        adb_runner=adb_runner,
        api_level=api_level,
        dry_run=dry_run,
        manifest_out_path=manifest_out_path,
    )
    if not dry_run:
        ts = _iso_utc()
        with wb.transaction() as db:
            ensure_schema(db)
            _record_event_locked(
                db,
                device["id"],
                "synthetic_population_removed",
                summary=(
                    f"Removed {updated_manifest['removed_count']} fixture(s); "
                    f"orphan MediaStore rows={updated_manifest['orphan_mediastore_rows']}, "
                    f"removal_verified={updated_manifest['removal_verified']}."
                ),
                details={
                    "removed_count": updated_manifest["removed_count"],
                    "removal_failed_count": updated_manifest["removal_failed_count"],
                    "orphan_mediastore_rows": updated_manifest["orphan_mediastore_rows"],
                    "removal_verified": updated_manifest["removal_verified"],
                    "removed_at": updated_manifest["removed_at"],
                },
                actor=actor,
                occurred_at=ts,
            )
    return {"device_id": device["id"], "manifest": updated_manifest}


def refresh_device_readiness(
    device_id: str,
    *,
    profile_id: str = "",
    probe_adb: bool = True,
    measure_clock_fn: Callable[[], Any] | None = None,
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Refresh live device telemetry (including fresh clock offset) and evaluate readiness."""
    device = get_device(device_id)
    serial = str(device.get("serial") or "").strip()
    details = dict(device.get("details") or {})
    is_synthetic = bool(details.get("is_synthetic"))
    clock_info: dict[str, Any] = {
        "device_time_utc": "",
        "host_time_utc": _iso_utc(),
        "clock_offset_ms": None,
        "clock_source": "skipped",
        "clock_measurement_error": "",
    }
    updates: dict[str, Any] = {}
    ts = _iso_utc()

    if probe_adb and serial and not is_synthetic and not wb.PREVIEW_ONLY:
        batt = _probe_battery(serial)
        if batt["battery_pct"] is not None:
            updates["battery_pct"] = batt["battery_pct"]
        if batt["charging"] is not None:
            updates["charging"] = 1 if batt["charging"] else 0
        free_mb = _probe_storage_free_mb(serial)
        if free_mb is not None:
            updates["storage_free_mb"] = free_mb
        res = _probe_resolution(serial)
        if res:
            updates["resolution"] = res
        clock_info = _measure_live_clock_offset(serial, measure_clock_fn=measure_clock_fn)
        # Explicitly overwrite clock_offset_ms (None on failure) so stale offsets never persist.
        updates["clock_offset_ms"] = clock_info["clock_offset_ms"]
        details["clock_source"] = clock_info["clock_source"]
        details["clock_measurement_error"] = clock_info["clock_measurement_error"]
        updates["details_json"] = _canonical_json(details)
        updates["last_seen_at"] = ts
    elif callable(measure_clock_fn):
        clock_info = _measure_live_clock_offset(serial, measure_clock_fn=measure_clock_fn)
        updates["clock_offset_ms"] = clock_info["clock_offset_ms"]
        details["clock_source"] = clock_info["clock_source"]
        details["clock_measurement_error"] = clock_info["clock_measurement_error"]
        updates["details_json"] = _canonical_json(details)

    if updates:
        updates["updated_at"] = ts
        cols = ", ".join(f"{k} = ?" for k in updates)
        with wb.transaction() as db:
            ensure_schema(db)
            db.execute(
                f"UPDATE farm_devices SET {cols} WHERE id = ?",
                [*updates.values(), device["id"]],
            )
            _record_event_locked(
                db,
                device["id"],
                "readiness_refreshed",
                summary="Refreshed device readiness telemetry and clock offset.",
                details={
                    "clock_offset_ms": clock_info["clock_offset_ms"],
                    "clock_source": clock_info["clock_source"],
                    "clock_measurement_error": clock_info["clock_measurement_error"],
                },
                actor=actor,
                occurred_at=ts,
            )

    refreshed_device = get_device(device["id"])
    readiness = evaluate_prep_profile(device["id"], profile_id)
    prep_notes = get_preparation_compatibility_entries(
        os_version=refreshed_device.get("android_version", ""),
    )
    return {
        "device": refreshed_device,
        "readiness": readiness,
        "clock": clock_info,
        "preparation_notes": prep_notes,
        "refreshed_at": ts,
    }


def get_summary() -> dict[str, Any]:
    reap_stale_leases()
    with wb.transaction() as db:
        ensure_schema(db)
        all_rows = [_row_to_device(r) for r in db.execute("SELECT * FROM farm_devices").fetchall()]
        active_leases = db.execute("SELECT COUNT(*) FROM farm_leases WHERE status = 'active'").fetchone()[0]
        profiles_count = db.execute("SELECT COUNT(*) FROM farm_prep_profiles").fetchone()[0]
        allocated_ports = db.execute("SELECT COUNT(*) FROM farm_appium_pool WHERE state IN ('allocated', 'managed')").fetchone()[0]
        managed_ports = db.execute("SELECT COUNT(*) FROM farm_appium_pool WHERE state = 'managed'").fetchone()[0]
        external_ports = db.execute("SELECT COUNT(*) FROM farm_appium_pool WHERE state = 'external'").fetchone()[0]
        events_count = db.execute("SELECT COUNT(*) FROM farm_device_events").fetchone()[0]
        accounts_count = db.execute("SELECT COUNT(*) FROM farm_account_aliases").fetchone()[0]
        compat_count = db.execute("SELECT COUNT(*) FROM farm_app_compatibility").fetchone()[0]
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
        "appium_ports_managed": int(managed_ports),
        "appium_ports_external": int(external_ports),
        "events_count": int(events_count),
        "accounts_count": int(accounts_count),
        "compatibility_records_count": int(compat_count),
        "adb_available": bool(shutil.which("adb")),
        "preview_mode": bool(wb.PREVIEW_ONLY),
        "checked_at": _iso_utc(),
    }
