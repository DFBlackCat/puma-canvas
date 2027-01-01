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
import sys
import threading
import time
import uuid
from typing import Any, Callable
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import urlopen

import action_catalog
import farm_domain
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
_PROTECTED_AVD_NAMES_FOLDED: frozenset[str] = frozenset(name.casefold() for name in PROTECTED_AVD_NAMES)
_CAPABILITIES_REGISTER_LOCK = threading.Lock()
_CAPABILITIES_REGISTER_CACHE: tuple[str, int, int, dict[str, dict[str, Any]]] | None = None

APPIUM_PORT_START = 4723
APPIUM_PORT_END = 4799
MANAGED_APPIUM_PORT_START = 4725
MANAGED_APPIUM_PORT_END = 4799
DEFAULT_LEASE_TTL_SECONDS = 900
VALID_ENV_KINDS = ("physical", "virtual", "unknown")
VALID_AVAILABILITIES = ("ready", "busy", "offline", "archived", "needs_prep")
VALID_OPERATIONAL_STATES = ("available", "quarantined", "maintenance")
VALID_ACCOUNT_STATUSES = ("unprepared", "pending", "ready", "needs_attention", "archived")
VALID_PROFILE_PLATFORMS = ("android", "ios", "virtual")
VALID_PRIMARY_ACCOUNT_TYPES = ("google", "apple", "other")
VALID_HOST_STATUSES = ("planned", "offline", "online")
VALID_HOST_QUALIFICATION_STATES: tuple[str, ...] = (
    "discovered",
    "registered",
    "unqualified",
    "qualifying",
    "qualified",
    "degraded",
    "busy",
    "offline",
    "blocked",
)
VALID_HOST_URL_SCHEMES = ("http", "https")

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_EMAIL_REDACT_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

VOLATILE_SNAPSHOT_FIELDS: frozenset[str] = frozenset({
    "battery_pct",
    "charging",
    "storage_free_mb",
    "clock_offset_ms",
    "last_seen_at",
    "updated_at",
    "captured_at",
    "reason",
})

# Profile field registry: key -> (label, kind)
PROFILE_FIELD_SPECS: dict[str, tuple[str, str]] = {
    # Phone Information
    "make": ("Make", "str"),
    "model_variant": ("Model variant", "str"),
    "order_number": ("Order number", "str"),
    "ram_gb": ("RAM (GB)", "float"),
    "storage_total_gb": ("Total storage (GB)", "float"),
    "storage_free_mb": ("Free storage (MB)", "int"),
    "carrier": ("Carrier (SIM 1)", "str"),
    "carrier_2": ("Carrier (SIM 2)", "str"),
    "phone_number": ("Phone number (SIM 1)", "str"),
    "phone_number_2": ("Phone number (SIM 2)", "str"),
    "imei": ("IMEI (SIM 1)", "str"),
    "imei_2": ("IMEI (SIM 2)", "str"),
    "hardware_serial": ("Hardware serial", "str"),
    "wifi_mac": ("Wi-Fi MAC", "str"),
    "bt_mac": ("Bluetooth MAC", "str"),
    "architecture": ("CPU architecture", "str"),
    "bootloader_state": ("Bootloader state", "str"),
    "root_status": ("Root status", "str"),
    # OS Version Information
    "platform": ("Platform", "platform"),
    "os_version": ("OS version", "str"),
    "os_build": ("OS build", "str"),
    "security_patch": ("Security patch", "str"),
    "screen_lock_type": ("Screen lock type", "str"),
    "vault_reference": ("Vault reference", "str"),
    "os_updated_at": ("OS updated at", "str"),
    # Primary Device Account
    "primary_account_type": ("Primary account type", "account_type"),
    "primary_account_email": ("Primary account email", "str"),
    "primary_account_display_name": ("Primary account display name", "str"),
    "primary_account_added_at": ("Primary account added at", "str"),
    # Generation tracking
    "generation_number": ("Generation number", "gen_int"),
    "generation_label": ("Generation label", "str"),
    "reset_count": ("Reset count", "nonneg_int"),
}

_VERSION_PROFILE_FIELDS: frozenset[str] = frozenset({"os_version", "os_build", "security_patch"})
_PROFILE_ACCOUNT_CLEAR_FIELDS: tuple[str, ...] = (
    "carrier",
    "carrier_2",
    "phone_number",
    "phone_number_2",
    "primary_account_type",
    "primary_account_email",
    "primary_account_display_name",
    "primary_account_added_at",
)

PACKAGE_METADATA_FIELDS: dict[str, str] = {
    "manual_install_at": "Manual install timestamp",
    "account_username": "Account username",
    "account_display_name": "Account display name",
    "account_email": "Account email",
    "notes": "Notes",
}

_ACCOUNT_ALIAS_DIFF_FIELDS: dict[str, str] = {
    "app_name": "App name",
    "username": "Username",
    "display_name": "Display name",
    "email": "Email",
    "added_at": "Added at",
    "status": "Status",
    "notes": "Notes",
}

_DEFAULT_LOCAL_HOST_CAPS: tuple[str, ...] = ("android_adb", "appium", "avd")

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
    operational_state TEXT NOT NULL DEFAULT 'available'
        CHECK (operational_state IN ('available', 'quarantined', 'maintenance')),
    battery_pct INTEGER,
    charging INTEGER,
    storage_free_mb INTEGER,
    resolution TEXT NOT NULL DEFAULT '',
    locale TEXT NOT NULL DEFAULT '',
    timezone TEXT NOT NULL DEFAULT '',
    clock_offset_ms INTEGER,
    prep_profile_id TEXT NOT NULL DEFAULT '',
    host_id TEXT NOT NULL DEFAULT 'local',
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

CREATE UNIQUE INDEX IF NOT EXISTS idx_farm_leases_one_active
    ON farm_leases (device_id) WHERE status = 'active';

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
    app_name TEXT NOT NULL DEFAULT '',
    account_alias TEXT NOT NULL,
    username TEXT NOT NULL DEFAULT '',
    display_name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unprepared'
        CHECK (status IN ('unprepared', 'pending', 'ready', 'needs_attention', 'archived')),
    notes TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(device_id, app_id, account_alias)
);

CREATE INDEX IF NOT EXISTS idx_farm_account_aliases_device
    ON farm_account_aliases (device_id, app_id, account_alias);

CREATE TABLE IF NOT EXISTS farm_screenshots (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL,
    file_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL DEFAULT 0,
    content_type TEXT NOT NULL DEFAULT 'image/png',
    captured_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_farm_screenshots_device
    ON farm_screenshots (device_id, captured_at DESC);

CREATE TABLE IF NOT EXISTS farm_hosts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'windows',
    endpoint_url TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'planned'
        CHECK (status IN ('online', 'offline', 'planned')),
    qualification_state TEXT NOT NULL DEFAULT 'unqualified',
    qualification_json TEXT NOT NULL DEFAULT '{}',
    tls_fingerprint_sha256 TEXT NOT NULL DEFAULT '',
    tls_ca_file TEXT NOT NULL DEFAULT '',
    last_heartbeat_at TEXT NOT NULL DEFAULT '',
    capabilities_json TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    builtin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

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


def _migrate_account_aliases_locked(db: sqlite3.Connection) -> None:
    """Idempotently upgrade legacy farm_account_aliases CHECK constraint and columns."""
    tbl = db.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'farm_account_aliases'"
    ).fetchone()
    if not tbl:
        return
    ddl = str(tbl["sql"] or "")
    cols = {str(r["name"]) for r in db.execute("PRAGMA table_info(farm_account_aliases)").fetchall()}
    required_new_cols = ("app_name", "username", "display_name", "email", "added_at")
    has_archived = "'archived'" in ddl.lower()
    missing_cols = [c for c in required_new_cols if c not in cols]
    if has_archived and not missing_cols:
        return

    db.execute("DROP TABLE IF EXISTS farm_account_aliases_new")
    db.execute(
        """CREATE TABLE farm_account_aliases_new (
            id TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            app_id TEXT NOT NULL,
            app_name TEXT NOT NULL DEFAULT '',
            account_alias TEXT NOT NULL,
            username TEXT NOT NULL DEFAULT '',
            display_name TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            added_at TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'unprepared'
                CHECK (status IN ('unprepared', 'pending', 'ready', 'needs_attention', 'archived')),
            notes TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE(device_id, app_id, account_alias)
        )"""
    )
    sel_app_name = "app_name" if "app_name" in cols else "''"
    sel_username = "username" if "username" in cols else "''"
    sel_display = "display_name" if "display_name" in cols else "''"
    sel_email = "email" if "email" in cols else "''"
    sel_added = "added_at" if "added_at" in cols else "''"
    db.execute(
        f"""INSERT INTO farm_account_aliases_new
            (id, device_id, app_id, app_name, account_alias, username, display_name, email, added_at, status, notes, updated_at)
            SELECT id, device_id, app_id, {sel_app_name}, account_alias, {sel_username}, {sel_display}, {sel_email}, {sel_added}, status, notes, updated_at
            FROM farm_account_aliases"""
    )
    db.execute("DROP TABLE farm_account_aliases")
    db.execute("ALTER TABLE farm_account_aliases_new RENAME TO farm_account_aliases")
    db.execute(
        """CREATE INDEX IF NOT EXISTS idx_farm_account_aliases_device
           ON farm_account_aliases (device_id, app_id, account_alias)"""
    )


def _migrate_operational_state_locked(db: sqlite3.Connection) -> None:
    """Idempotently add operational_state and host_id to existing farm_devices tables."""
    cols = {str(r["name"]) for r in db.execute("PRAGMA table_info(farm_devices)").fetchall()}
    if "operational_state" not in cols:
        db.execute(
            "ALTER TABLE farm_devices ADD COLUMN operational_state TEXT NOT NULL DEFAULT 'available'"
        )
    if "host_id" not in cols:
        db.execute(
            "ALTER TABLE farm_devices ADD COLUMN host_id TEXT NOT NULL DEFAULT 'local'"
        )


def _migrate_farm_hosts_locked(db: sqlite3.Connection) -> None:
    """Idempotently add qualification and TLS metadata columns to farm_hosts."""
    cols = {str(r["name"]) for r in db.execute("PRAGMA table_info(farm_hosts)").fetchall()}
    additions = (
        ("qualification_state", "TEXT NOT NULL DEFAULT 'unqualified'"),
        ("qualification_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("tls_fingerprint_sha256", "TEXT NOT NULL DEFAULT ''"),
        ("tls_ca_file", "TEXT NOT NULL DEFAULT ''"),
        ("last_heartbeat_at", "TEXT NOT NULL DEFAULT ''"),
    )
    for col_name, col_ddl in additions:
        if col_name not in cols:
            db.execute(f"ALTER TABLE farm_hosts ADD COLUMN {col_name} {col_ddl}")


def ensure_schema(db: sqlite3.Connection | None = None) -> None:
    """Create all ``farm_*`` tables, run idempotent migrations, and seed defaults."""
    conn, owns = _open_db(db)
    try:
        conn.executescript(_SCHEMA_SQL)
        _migrate_operational_state_locked(conn)
        _migrate_account_aliases_locked(conn)
        _migrate_farm_hosts_locked(conn)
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
        conn.execute(
            """INSERT OR IGNORE INTO farm_hosts
               (id, name, platform, endpoint_url, status, capabilities_json, notes, builtin, created_at, updated_at)
               VALUES ('local', 'Local Workbench Host', 'windows', '', 'online', ?, 'Primary local control host.', 1, ?, ?)""",
            (_canonical_json(list(_DEFAULT_LOCAL_HOST_CAPS)), ts, ts),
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


def _safe_float(value: Any, *, field: str, minimum: float | None = None, maximum: float | None = None) -> float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a number.")
    try:
        num = float(value)
    except (TypeError, ValueError) as err:
        raise ValueError(f"{field} must be a number.") from err
    if num != num or num in (float("inf"), float("-inf")):
        raise ValueError(f"{field} must be a finite number.")
    if minimum is not None and num < minimum:
        raise ValueError(f"{field} must be at least {minimum}.")
    if maximum is not None and num > maximum:
        raise ValueError(f"{field} must be at most {maximum}.")
    return round(num, 2)


def _normalize_profile_value(field: str, value: Any) -> Any:
    _, kind = PROFILE_FIELD_SPECS[field]
    if kind == "int":
        return _safe_int(value, field=field, minimum=0)
    if kind == "nonneg_int":
        parsed = _safe_int(value, field=field, minimum=0)
        return 0 if parsed is None else parsed
    if kind == "gen_int":
        parsed = _safe_int(value, field=field, minimum=1)
        return 1 if parsed is None else parsed
    if kind == "float":
        return _safe_float(value, field=field, minimum=0.0)
    if kind == "platform":
        raw = str(value or "").strip().lower()
        if not raw:
            return ""
        if raw not in VALID_PROFILE_PLATFORMS:
            raise ValueError(f"Unsupported platform {raw!r}. Choose one of: {', '.join(VALID_PROFILE_PLATFORMS)}.")
        return raw
    if kind == "account_type":
        raw = str(value or "").strip().lower()
        if not raw:
            return ""
        if raw not in VALID_PRIMARY_ACCOUNT_TYPES:
            raise ValueError(
                f"Unsupported primary_account_type {raw!r}. Choose one of: {', '.join(VALID_PRIMARY_ACCOUNT_TYPES)}."
            )
        return raw
    return str(value or "").strip()[:300]


def _default_profile_for_device(
    *,
    environment_kind: str = "unknown",
    manufacturer: str = "",
    android_version: str = "",
    storage_free_mb: int | None = None,
    raw_profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    src = raw_profile if isinstance(raw_profile, dict) else {}
    out: dict[str, Any] = {}
    for key, (_, kind) in PROFILE_FIELD_SPECS.items():
        if key in src and src[key] is not None:
            if kind in {"int", "float"}:
                out[key] = src[key]
            elif kind == "gen_int":
                try:
                    out[key] = max(1, int(src[key]))
                except (TypeError, ValueError):
                    out[key] = 1
            elif kind == "nonneg_int":
                try:
                    out[key] = max(0, int(src[key]))
                except (TypeError, ValueError):
                    out[key] = 0
            else:
                out[key] = str(src[key]).strip()
        elif kind in {"int", "float"}:
            out[key] = None
        elif kind == "gen_int":
            out[key] = 1
        elif kind == "nonneg_int":
            out[key] = 0
        else:
            out[key] = ""

    if not out["make"] and manufacturer and "make" not in src:
        out["make"] = str(manufacturer).strip()
    if not out["os_version"] and android_version and "os_version" not in src:
        out["os_version"] = str(android_version).strip()
    if out["storage_free_mb"] is None and storage_free_mb is not None and "storage_free_mb" not in src:
        out["storage_free_mb"] = storage_free_mb
    if not out["platform"]:
        out["platform"] = "virtual" if environment_kind == "virtual" else "android"
    if not out["generation_label"]:
        out["generation_label"] = f"Generation {out['generation_number']}"

    raw_overrides = src.get("manual_overrides")
    if isinstance(raw_overrides, (list, tuple, set)):
        overrides = sorted({str(k).strip() for k in raw_overrides if str(k).strip() in PROFILE_FIELD_SPECS})
    else:
        overrides = []
    out["manual_overrides"] = overrides
    return out


def _is_epoch_1970(ts: str) -> bool:
    return str(ts or "").strip().startswith("1970")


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
        first_inst = str(item.get("first_install_at") or item.get("installed_at") or "").strip()
        if first_inst and not _is_epoch_1970(first_inst):
            entry["first_install_at"] = first_inst
        last_upd = str(item.get("last_update_at") or item.get("updated_at") or "").strip()
        if last_upd and not _is_epoch_1970(last_upd):
            entry["last_update_at"] = last_upd
        for mkey in PACKAGE_METADATA_FIELDS:
            if mkey in item and item[mkey] is not None:
                mval = str(item[mkey]).strip()[:1000 if mkey == "notes" else 200]
                if mval:
                    entry[mkey] = mval
        out.append(entry)
    return out


def _is_clearly_physical_serial(
    serial: str,
    *,
    connection_type: str = "",
    details: dict[str, Any] | None = None,
) -> bool:
    raw_serial = str(serial or "").strip()
    if not raw_serial:
        return False
    low = raw_serial.casefold()
    if low in wb.GENERIC_SERIALS or low.startswith(("emulator-", "virt-", "synthetic-", "sim-")):
        return False
    d = details if isinstance(details, dict) else {}
    if d.get("is_synthetic") is True or str(d.get("device_origin") or "").strip().casefold() in {"synthetic", "virtual"}:
        return False
    if str(connection_type or "").strip().casefold() in {"emulator", "simulated fixture"}:
        return False
    if low.startswith(("127.0.0.1:", "localhost:", "[::1]:")):
        return False
    return True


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
    env_kind = str(row["environment_kind"] or "unknown")
    manufacturer = str(row["manufacturer"] or "")
    android_ver = str(row["android_version"] or "")
    storage_free = row["storage_free_mb"]
    raw_profile = details.get("profile") if isinstance(details.get("profile"), dict) else None
    profile = _default_profile_for_device(
        environment_kind=env_kind,
        manufacturer=manufacturer,
        android_version=android_ver,
        storage_free_mb=storage_free,
        raw_profile=raw_profile,
    )
    keys = row.keys()
    raw_op_state = str(row["operational_state"] or "available").strip().lower() if "operational_state" in keys else "available"
    if raw_op_state not in VALID_OPERATIONAL_STATES:
        raw_op_state = "available"
    return {
        "id": str(row["id"]),
        "friendly_name": str(row["friendly_name"] or ""),
        "environment_kind": env_kind,
        "platform": str(profile.get("platform") or ("virtual" if env_kind == "virtual" else "android")),
        "serial": str(row["serial"] or ""),
        "manufacturer": manufacturer,
        "model": str(row["model"] or ""),
        "android_version": android_ver,
        "os_version": android_ver,
        "coredevice_id": str(details.get("coredevice_id") or ""),
        "origin_provenance": str(details.get("origin_provenance") or ""),
        "transport": str(row["connection_type"] or ""),
        "build_fingerprint": str(row["build_fingerprint"] or ""),
        "connection_type": str(row["connection_type"] or ""),
        "availability": str(row["availability"] or "offline"),
        "operational_state": raw_op_state,
        "battery_pct": row["battery_pct"],
        "charging": None if charging_val is None else bool(charging_val),
        "storage_free_mb": storage_free,
        "resolution": str(row["resolution"] or ""),
        "locale": str(row["locale"] or ""),
        "timezone": str(row["timezone"] or ""),
        "clock_offset_ms": row["clock_offset_ms"],
        "prep_profile_id": str(row["prep_profile_id"] or ""),
        "host_id": str(row["host_id"] or "local") if "host_id" in keys else "local",
        "appium_port": row["appium_port"],
        "active_lease_id": str(row["active_lease_id"] or ""),
        "canvas_role": canvas_role,
        "canvas_role_meta": copy.deepcopy(role_meta) if role_meta else None,
        "last_seen_at": str(row["last_seen_at"] or ""),
        "notes": str(row["notes"] or ""),
        "archived": bool(row["archived"]),
        "packages": copy.deepcopy(packages),
        "profile": copy.deepcopy(profile),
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
    keys = row.keys()
    return {
        "id": str(row["id"]),
        "device_id": str(row["device_id"]),
        "app_id": str(row["app_id"]),
        "app_name": str(row["app_name"] or "") if "app_name" in keys else "",
        "account_alias": str(row["account_alias"]),
        "username": str(row["username"] or "") if "username" in keys else "",
        "display_name": str(row["display_name"] or "") if "display_name" in keys else "",
        "email": str(row["email"] or "") if "email" in keys else "",
        "added_at": str(row["added_at"] or "") if "added_at" in keys else "",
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


def _build_snapshot_payload(
    device: dict[str, Any],
    *,
    reason: str,
    captured_at: str,
    extra_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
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
        "profile": device.get("profile") or _default_profile_for_device(
            environment_kind=device["environment_kind"],
            manufacturer=device["manufacturer"],
            android_version=device["android_version"],
            storage_free_mb=device["storage_free_mb"],
        ),
        "reason": reason,
        "captured_at": captured_at,
    }
    if isinstance(extra_payload, dict):
        for k, v in extra_payload.items():
            if k not in {"reason", "captured_at", "device_id"}:
                payload[k] = v
    return copy.deepcopy(payload)


def _meaningful_state_digest_from_payload(payload: dict[str, Any]) -> str:
    cleaned: dict[str, Any] = {}
    for k, v in (payload or {}).items():
        if k in VOLATILE_SNAPSHOT_FIELDS:
            continue
        if k == "profile" and isinstance(v, dict):
            cleaned[k] = {pk: pv for pk, pv in v.items() if pk not in VOLATILE_SNAPSHOT_FIELDS}
        elif k == "packages" and isinstance(v, list):
            cleaned[k] = sorted(
                (p for p in v if isinstance(p, dict)),
                key=lambda item: str(item.get("package") or ""),
            )
        else:
            cleaned[k] = v
    return hashlib.sha256(_canonical_json(cleaned).encode("utf-8")).hexdigest()


def _meaningful_state_digest_from_device(device: dict[str, Any]) -> str:
    return _meaningful_state_digest_from_payload(
        _build_snapshot_payload(device, reason="", captured_at="")
    )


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


def _insert_snapshot_locked(
    db: sqlite3.Connection,
    device: dict[str, Any],
    *,
    reason: str,
    force: bool = True,
    extra_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not force:
        latest_row = db.execute(
            """SELECT * FROM farm_env_snapshots
                WHERE device_id = ?
                ORDER BY captured_at DESC, rowid DESC
                LIMIT 1""",
            (device["id"],),
        ).fetchone()
        if latest_row:
            try:
                prev_payload = json.loads(latest_row["snapshot_json"] or "{}")
            except ValueError:
                prev_payload = {}
            prev_digest = _meaningful_state_digest_from_payload(prev_payload)
            curr_digest = _meaningful_state_digest_from_device(device)
            if prev_digest == curr_digest:
                snap = _row_to_snapshot(latest_row)
                snap["deduplicated"] = True
                return snap

    snap_id = f"fsnap-{uuid.uuid4().hex[:12]}"
    captured_at = _iso_utc()
    payload = _build_snapshot_payload(device, reason=reason, captured_at=captured_at, extra_payload=extra_payload)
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
        "deduplicated": False,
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
    operational_state: str = "",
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
    op_filt = str(operational_state or "").strip().lower()
    if op_filt and op_filt != "all":
        if op_filt not in VALID_OPERATIONAL_STATES:
            raise ValueError(f"Unsupported operational_state: {op_filt!r}.")
        clauses.append("operational_state = ?")
        params.append(op_filt)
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
            or any(
                needle in str((d.get("profile") or {}).get(pk) or "").casefold()
                for pk in ("make", "model_variant", "hardware_serial", "carrier", "carrier_2", "order_number")
            )
        ]
    return items


def get_device_profile(device_id: str) -> dict[str, Any]:
    """Return the persistent device profile, keeping wireless ADB endpoint distinct from hardware_serial."""
    device = get_device(device_id)
    serial = str(device.get("serial") or "")
    return {
        "device_id": device["id"],
        "serial": serial,
        "adb_endpoint": serial if ":" in serial else "",
        "device": device,
        "profile": copy.deepcopy(device["profile"]),
    }


def update_device_profile(device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Update persistent device profile fields with secret rejection, manual override protection, and diff logging."""
    if not isinstance(payload, dict):
        raise ValueError("Profile payload must be a JSON object.")
    farm_domain.reject_secrets(payload)

    source: dict[str, Any] = {}
    if isinstance(payload.get("profile"), dict):
        source.update(payload["profile"])
    for k, v in payload.items():
        if k != "profile":
            source[k] = v

    raw_clear = source.get("clear_overrides")
    actor = str(source.get("actor") or "practitioner").strip()[:120] or "practitioner"

    provided_fields: dict[str, Any] = {}
    for key in PROFILE_FIELD_SPECS:
        if key in source:
            provided_fields[key] = _normalize_profile_value(key, source[key])

    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        profile = copy.deepcopy(current["profile"])
        overrides: set[str] = {k for k in (profile.get("manual_overrides") or []) if k in PROFILE_FIELD_SPECS}

        cleared_overrides: list[str] = []
        clear_set: set[str] = set()
        if raw_clear is True or (isinstance(raw_clear, str) and raw_clear.strip().lower() == "all"):
            clear_set = set(overrides)
        elif isinstance(raw_clear, (list, tuple, set)):
            clear_set = {str(k).strip() for k in raw_clear if str(k).strip() in PROFILE_FIELD_SPECS}
        elif isinstance(raw_clear, str) and raw_clear.strip():
            clear_set = {part.strip() for part in raw_clear.split(",") if part.strip() in PROFILE_FIELD_SPECS}

        for key in sorted(clear_set):
            if key in overrides and key not in provided_fields:
                overrides.discard(key)
                cleared_overrides.append(key)

        changes: list[dict[str, Any]] = []
        for key, new_val in provided_fields.items():
            old_val = profile.get(key)
            if old_val != new_val:
                is_ver = key in _VERSION_PROFILE_FIELDS
                changes.append({
                    "field": key,
                    "label": PROFILE_FIELD_SPECS[key][0],
                    "old_value": old_val,
                    "new_value": new_val,
                    "version_from": "" if not is_ver else str(old_val or ""),
                    "version_to": "" if not is_ver else str(new_val or ""),
                })
            profile[key] = new_val
            overrides.add(key)

        if "generation_number" in provided_fields and "generation_label" not in provided_fields:
            new_label = f"Generation {profile['generation_number']}"
            if profile.get("generation_label") != new_label:
                changes.append({
                    "field": "generation_label",
                    "label": PROFILE_FIELD_SPECS["generation_label"][0],
                    "old_value": profile.get("generation_label"),
                    "new_value": new_label,
                    "version_from": "",
                    "version_to": "",
                })
                profile["generation_label"] = new_label

        profile["manual_overrides"] = sorted(overrides)
        new_details = {**current["details"], "profile": profile}

        col_updates: dict[str, Any] = {"details_json": _canonical_json(new_details)}
        if "make" in provided_fields:
            col_updates["manufacturer"] = str(profile["make"] or "")[:80]
        if "os_version" in provided_fields:
            col_updates["android_version"] = str(profile["os_version"] or "")[:40]
        if "storage_free_mb" in provided_fields:
            col_updates["storage_free_mb"] = profile["storage_free_mb"]

        ts = _iso_utc()
        if changes or cleared_overrides or provided_fields:
            col_updates["updated_at"] = ts
            cols_sql = ", ".join(f"{col} = ?" for col in col_updates)
            db.execute(
                f"UPDATE farm_devices SET {cols_sql} WHERE id = ?",
                [*col_updates.values(), current["id"]],
            )

        updated = _row_to_device(_require_device_row(db, current["id"]))
        event: dict[str, Any] | None = None
        if changes or cleared_overrides:
            parts: list[str] = []
            if changes:
                field_labels = [c["label"] for c in changes[:4]]
                suffix = f" (+{len(changes) - 4} more)" if len(changes) > 4 else ""
                parts.append(f"Updated profile fields: {', '.join(field_labels)}{suffix}")
            if cleared_overrides:
                parts.append(f"cleared manual override(s): {', '.join(cleared_overrides)}")
            event = _record_event_locked(
                db,
                current["id"],
                "profile_updated",
                summary="; ".join(parts) + ".",
                details={
                    "changes": changes,
                    "manual_overrides": list(profile["manual_overrides"]),
                    "cleared_overrides": cleared_overrides,
                },
                actor=actor,
                occurred_at=ts,
            )

    return {
        "device": updated,
        "profile": copy.deepcopy(updated["profile"]),
        "changes": changes,
        "cleared_overrides": cleared_overrides,
        "event": event,
    }


def update_package_metadata(device_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Update per-app manual metadata for an installed package and log field-level diffs."""
    if not isinstance(payload, dict):
        raise ValueError("Package metadata payload must be a JSON object.")
    farm_domain.reject_secrets(payload)

    pkg_name = str(payload.get("package") or "").strip()
    if not pkg_name:
        raise ValueError("package is required.")
    actor = str(payload.get("actor") or "practitioner").strip()[:120] or "practitioner"

    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        packages = copy.deepcopy(current["packages"])
        target_idx: int | None = None
        for idx, item in enumerate(packages):
            if str(item.get("package") or "").strip() == pkg_name:
                target_idx = idx
                break
        if target_idx is None:
            raise LookupError(f"Package '{pkg_name}' is not installed on device '{current['id']}'.")

        target = packages[target_idx]
        changes: list[dict[str, Any]] = []
        for field, label in PACKAGE_METADATA_FIELDS.items():
            if field not in payload:
                continue
            max_len = 1000 if field == "notes" else 200
            new_val = "" if payload[field] is None else str(payload[field]).strip()[:max_len]
            old_val = str(target.get(field) or "")
            if new_val != old_val:
                changes.append({
                    "field": field,
                    "label": label,
                    "old_value": old_val,
                    "new_value": new_val,
                })
            if new_val:
                target[field] = new_val
            else:
                target.pop(field, None)

        ts = _iso_utc()
        event: dict[str, Any] | None = None
        if changes:
            db.execute(
                "UPDATE farm_devices SET packages_json = ?, updated_at = ? WHERE id = ?",
                (_canonical_json(packages), ts, current["id"]),
            )
            labels = ", ".join(c["label"] for c in changes)
            event = _record_event_locked(
                db,
                current["id"],
                "package_metadata_updated",
                summary=f"Updated metadata for '{target.get('name') or pkg_name}' ({pkg_name}): {labels}.",
                details={
                    "package": pkg_name,
                    "package_name": str(target.get("name") or pkg_name),
                    "changes": changes,
                },
                actor=actor,
                occurred_at=ts,
            )

    return {
        "device_id": current["id"],
        "package": copy.deepcopy(target),
        "changes": changes,
        "event": event,
    }


def _collect_reset_blockers_locked(db: Any, device: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Collect active leases, active/paused scenario runs, and blockers inside an open transaction."""
    dev_id = device["id"]
    dev_serial = str(device.get("serial") or "").strip()
    match_ids = {dev_id}
    if dev_serial:
        match_ids.add(dev_serial)

    active_leases = [
        _row_to_lease(r)
        for r in db.execute(
            "SELECT * FROM farm_leases WHERE device_id = ? AND status = 'active' ORDER BY created_at DESC",
            (dev_id,),
        ).fetchall()
    ]

    active_runs: list[dict[str, Any]] = []
    has_sruns = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'scenario_runs' LIMIT 1"
    ).fetchone()
    has_snodes = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'scenario_node_runs' LIMIT 1"
    ).fetchone()
    has_devs = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'devices' LIMIT 1"
    ).fetchone()
    if has_devs and dev_serial:
        for drow in db.execute("SELECT id FROM devices WHERE serial = ?", (dev_serial,)).fetchall():
            if drow["id"]:
                match_ids.add(str(drow["id"]))

    if has_sruns:
        run_rows = db.execute(
            """SELECT id, scenario_id, scenario_revision, state, started_at, summary, validation_json
                 FROM scenario_runs
                WHERE state IN ('running', 'cancelling', 'paused')
                ORDER BY started_at DESC"""
        ).fetchall()
        seen_run_ids: set[str] = set()
        for rr in run_rows:
            srun_id = str(rr["id"])
            matched = False
            if has_snodes:
                placeholders = ",".join("?" for _ in match_ids)
                hit = db.execute(
                    f"SELECT 1 FROM scenario_node_runs WHERE scenario_run_id = ? AND device_id IN ({placeholders}) LIMIT 1",
                    (srun_id, *sorted(match_ids)),
                ).fetchone()
                if hit:
                    matched = True
            if not matched:
                try:
                    val_obj = json.loads(rr["validation_json"] or "{}")
                    role_bindings = val_obj.get("role_bindings") if isinstance(val_obj, dict) else {}
                    if isinstance(role_bindings, dict):
                        if any(str(v or "").strip() in match_ids for v in role_bindings.values()):
                            matched = True
                except (ValueError, TypeError):
                    pass
            if matched and srun_id not in seen_run_ids:
                seen_run_ids.add(srun_id)
                active_runs.append(
                    {
                        "id": srun_id,
                        "scenario_id": str(rr["scenario_id"] or ""),
                        "scenario_revision": int(rr["scenario_revision"] or 1),
                        "state": str(rr["state"] or ""),
                        "started_at": str(rr["started_at"] or ""),
                        "summary": str(rr["summary"] or ""),
                    }
                )

    blockers: list[dict[str, Any]] = []
    for lease in active_leases:
        blockers.append(
            {
                "code": "active_lease",
                "message": (
                    f"Active lease '{lease['id']}' is held by '{lease['owner']}' "
                    f"until {lease['expires_at']}."
                ),
            }
        )
    for run in active_runs:
        blockers.append(
            {
                "code": "active_run",
                "message": f"Active scenario run '{run['id']}' ({run['state']}) references this device.",
            }
        )
    return active_leases, active_runs, blockers


def reset_device_generation(
    device_id: str,
    *,
    clear_accounts: bool = False,
    reason: str = "",
    notes: str = "",
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Perform a software-only generation reset after capturing an immutable pre-reset JSON snapshot.

    Never executes any wipe, factory reset, or destructive command against a physical device.
    """
    clean_reason = str(reason or "").strip()[:240]
    clean_notes = str(notes or "").strip()[:1000]
    clean_actor = str(actor or "practitioner").strip()[:120] or "practitioner"
    clear_flag = bool(clear_accounts)
    ts = _iso_utc()
    reap_stale_leases()

    with wb.transaction() as db:
        ensure_schema(db)
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        current = _row_to_device(_require_device_row(db, device_id))
        active_leases, active_runs, blockers = _collect_reset_blockers_locked(db, current)
        if blockers:
            raise LeaseConflictError(
                blockers[0]["message"],
                current={
                    "device_id": current["id"],
                    "blockers": blockers,
                    "active_leases": active_leases,
                    "active_runs": active_runs,
                },
            )
        acct_rows = db.execute(
            """SELECT * FROM farm_account_aliases
                WHERE device_id = ?
                ORDER BY app_id ASC, account_alias ASC""",
            (current["id"],),
        ).fetchall()
        accounts = [_row_to_account_alias(r) for r in acct_rows]
        config = {
            "friendly_name": current["friendly_name"],
            "environment_kind": current["environment_kind"],
            "availability": current["availability"],
            "locale": current["locale"],
            "timezone": current["timezone"],
            "resolution": current["resolution"],
            "connection_type": current["connection_type"],
            "prep_profile_id": current["prep_profile_id"],
            "canvas_role": current["canvas_role"],
            "canvas_role_meta": copy.deepcopy(current["canvas_role_meta"]),
            "notes": current["notes"],
            "archived": current["archived"],
        }
        snap = _insert_snapshot_locked(
            db,
            current,
            reason="pre_reset_generation",
            force=True,
            extra_payload={
                "profile": copy.deepcopy(current["profile"]),
                "packages": copy.deepcopy(current["packages"]),
                "accounts": copy.deepcopy(accounts),
                "config": config,
                "software_only": True,
                "reset_reason": clean_reason,
                "reset_notes": clean_notes,
            },
        )

        new_profile = copy.deepcopy(current["profile"])
        old_gen = max(1, int(new_profile.get("generation_number") or 1))
        new_gen = old_gen + 1
        new_label = f"Generation {new_gen}"
        new_reset_count = max(0, int(new_profile.get("reset_count") or 0)) + 1
        new_profile["generation_number"] = new_gen
        new_profile["generation_label"] = new_label
        new_profile["reset_count"] = new_reset_count

        new_packages = copy.deepcopy(current["packages"])
        cleared_account_rows = 0
        if clear_flag:
            cur = db.execute("DELETE FROM farm_account_aliases WHERE device_id = ?", (current["id"],))
            cleared_account_rows = int(cur.rowcount or 0)
            overrides = set(new_profile.get("manual_overrides") or [])
            for fkey in _PROFILE_ACCOUNT_CLEAR_FIELDS:
                new_profile[fkey] = ""
                overrides.discard(fkey)
            new_profile["manual_overrides"] = sorted(overrides)
            for pkg in new_packages:
                for apk_key in ("account_username", "account_display_name", "account_email"):
                    pkg.pop(apk_key, None)

        new_details = {
            **current["details"],
            "profile": new_profile,
            "last_reset_at": ts,
            "last_reset_snapshot_id": snap["id"],
        }
        db.execute(
            """UPDATE farm_devices
                  SET packages_json = ?, details_json = ?, updated_at = ?
                WHERE id = ?""",
            (_canonical_json(new_packages), _canonical_json(new_details), ts, current["id"]),
        )
        updated = _row_to_device(_require_device_row(db, current["id"]))
        acct_note = f"; cleared {cleared_account_rows} account row(s)" if clear_flag else "; accounts retained"
        event = _record_event_locked(
            db,
            current["id"],
            "generation_reset",
            summary=f"Software generation reset to {new_label} (pre-reset snapshot {snap['id']}{acct_note}).",
            details={
                "snapshot_id": snap["id"],
                "snapshot_sha256": snap["sha256"],
                "previous_generation_number": old_gen,
                "generation_number": new_gen,
                "generation_label": new_label,
                "reset_count": new_reset_count,
                "clear_accounts": clear_flag,
                "cleared_account_rows": cleared_account_rows,
                "software_only": True,
                "reason": clean_reason,
                "notes": clean_notes,
            },
            actor=clean_actor,
            occurred_at=ts,
        )

    return {
        "device": updated,
        "profile": copy.deepcopy(updated["profile"]),
        "snapshot": snap,
        "snapshot_id": snap["id"],
        "snapshot_sha256": snap["sha256"],
        "generation_number": new_gen,
        "generation_label": new_label,
        "reset_count": new_reset_count,
        "clear_accounts": clear_flag,
        "cleared_account_rows": cleared_account_rows,
        "software_only": True,
        "event": event,
    }


def set_operational_state(
    device_id: str,
    operational_state: str,
    *,
    reason: str = "",
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Update a device's operational state and record a field-level audit entry."""
    new_state = str(operational_state or "").strip().lower()
    if new_state not in VALID_OPERATIONAL_STATES:
        raise ValueError(
            f"Unsupported operational_state {operational_state!r}. "
            f"Choose one of: {', '.join(VALID_OPERATIONAL_STATES)}."
        )
    clean_reason = str(reason or "").strip()[:500]
    clean_actor = str(actor or "practitioner").strip()[:120] or "practitioner"
    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        prev_state = str(current.get("operational_state") or "available")
        db.execute(
            "UPDATE farm_devices SET operational_state = ?, updated_at = ? WHERE id = ?",
            (new_state, ts, current["id"]),
        )
        updated = _row_to_device(_require_device_row(db, current["id"]))
        changes = [
            {
                "field": "operational_state",
                "label": "Operational state",
                "old_value": prev_state,
                "new_value": new_state,
                "version_from": "",
                "version_to": "",
            }
        ]
        summary_text = f"Operational state changed from {prev_state} to {new_state}."
        if clean_reason:
            summary_text = f"Operational state changed from {prev_state} to {new_state}: {clean_reason}"
        _record_event_locked(
            db,
            current["id"],
            "operational_state_changed",
            summary=summary_text,
            details={
                "changes": changes,
                "from": prev_state,
                "to": new_state,
                "reason": clean_reason,
            },
            actor=clean_actor,
            occurred_at=ts,
        )
    return updated


def get_reset_readiness(device_id: str) -> dict[str, Any]:
    """Assess whether a device has active leases, active runs, or recorded accounts before reset."""
    reap_stale_leases()
    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        dev_id = device["id"]
        disp_name = str(device.get("friendly_name") or dev_id)
        match_ids = {dev_id}
        dev_serial = str(device.get("serial") or "").strip()
        if dev_serial:
            match_ids.add(dev_serial)
        active_leases, active_runs, blockers = _collect_reset_blockers_locked(db, device)
        has_devs = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'devices' LIMIT 1"
        ).fetchone()
        if has_devs and dev_serial:
            for drow in db.execute("SELECT id FROM devices WHERE serial = ?", (dev_serial,)).fetchall():
                if drow["id"]:
                    match_ids.add(str(drow["id"]))

        active_accounts: list[dict[str, Any]] = []
        alias_rows = db.execute(
            """SELECT * FROM farm_account_aliases
                WHERE device_id = ? AND status != 'archived'
                ORDER BY app_id ASC, account_alias ASC""",
            (dev_id,),
        ).fetchall()
        for ar in alias_rows:
            rec = _row_to_account_alias(ar)
            active_accounts.append(
                {
                    "source": "farm_account_alias",
                    "app_id": rec["app_id"],
                    "app_name": rec["app_name"],
                    "account_alias": rec["account_alias"],
                    "email": rec["email"],
                    "display_name": rec["display_name"],
                    "status": rec["status"],
                }
            )
        profile = device.get("profile") if isinstance(device.get("profile"), dict) else {}
        primary_type = str(profile.get("primary_account_type") or "").strip()
        primary_email = str(profile.get("primary_account_email") or "").strip()
        primary_name = str(profile.get("primary_account_display_name") or "").strip()
        if primary_type or primary_email or primary_name:
            active_accounts.append(
                {
                    "source": "device_profile_primary",
                    "app_id": primary_type or "primary_device",
                    "app_name": f"Primary {primary_type.title()} account" if primary_type else "Primary device account",
                    "account_alias": primary_email or primary_name or primary_type,
                    "email": primary_email,
                    "display_name": primary_name,
                    "status": "recorded",
                }
            )
        has_legacy_accts = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'accounts' LIMIT 1"
        ).fetchone()
        if has_legacy_accts:
            placeholders = ",".join("?" for _ in match_ids)
            for lac in db.execute(
                f"""SELECT scope, platform, app_package, display_name, login_identifier, status
                      FROM accounts
                     WHERE device_id IN ({placeholders})""",
                tuple(sorted(match_ids)),
            ).fetchall():
                ident = str(lac["login_identifier"] or lac["display_name"] or "").strip()
                if not ident:
                    continue
                active_accounts.append(
                    {
                        "source": "legacy_account",
                        "app_id": str(lac["app_package"] or lac["scope"] or ""),
                        "app_name": str(lac["platform"] or lac["scope"] or ""),
                        "account_alias": ident,
                        "email": ident if "@" in ident else "",
                        "display_name": str(lac["display_name"] or ""),
                        "status": str(lac["status"] or ""),
                    }
                )

    warnings: list[dict[str, Any]] = []
    if active_accounts:
        warnings.append(
            {
                "code": "frp_activation_lock_reminder",
                "message": (
                    f"{len(active_accounts)} recorded account(s) remain listed on this device. "
                    "Sign out of Google, Apple, or device accounts before resetting to avoid "
                    "Factory Reset Protection (FRP) or Activation Lock."
                ),
            }
        )

    return {
        "device_id": dev_id,
        "display_name": disp_name,
        "ready_to_reset": len(blockers) == 0,
        "blockers": blockers,
        "warnings": warnings,
        "active_leases": active_leases,
        "active_runs": active_runs,
        "active_accounts": active_accounts,
    }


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
    raw_details = payload.get("details") if isinstance(payload.get("details"), dict) else {}
    details = copy.deepcopy(raw_details)
    serial_val = str(payload.get("serial") or "").strip()[:120]
    conn_val = str(payload.get("connection_type") or payload.get("transport") or "").strip()[:60]
    env_kind = _infer_environment_kind(payload)
    if (
        str(payload.get("environment_kind") or "").strip().lower() == "virtual"
        and _is_clearly_physical_serial(serial_val, connection_type=conn_val, details={**payload, **details})
    ):
        raise ValueError(
            f"Device serial '{serial_val}' appears to be physical hardware and cannot be registered as virtual."
        )
    raw_platform = payload.get("platform")
    if raw_platform is None and isinstance(details.get("profile"), dict):
        raw_platform = details["profile"].get("platform")
    if raw_platform not in (None, ""):
        norm_platform = _normalize_profile_value("platform", raw_platform)
        prof_obj = copy.deepcopy(details.get("profile")) if isinstance(details.get("profile"), dict) else {}
        prof_obj["platform"] = norm_platform
        details["profile"] = prof_obj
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
    prep_profile_id = str(payload.get("prep_profile_id") or "").strip()
    host_id = str(payload.get("host_id") or "local").strip() or "local"
    if len(host_id) > 80 or not re.fullmatch(r"[A-Za-z0-9._:-]+", host_id):
        raise ValueError("host_id must contain only letters, numbers, '.', '_', ':', or '-'.")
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
                clock_offset_ms, prep_profile_id, host_id, appium_port, active_lease_id,
                last_seen_at, notes, archived, packages_json, details_json,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '', ?, ?, ?, ?, ?, ?, ?)""",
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
                host_id,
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
    farm_domain.reject_secrets(payload)
    with wb.transaction() as db:
        ensure_schema(db)
        current = _row_to_device(_require_device_row(db, device_id))
        updates: dict[str, Any] = {}
        effective_serial = str(payload.get("serial") if "serial" in payload else current["serial"]).strip()
        effective_conn = str(payload.get("connection_type") if "connection_type" in payload else current["connection_type"]).strip()
        effective_details = payload.get("details") if isinstance(payload.get("details"), dict) else current["details"]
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
            if kind == "virtual" and _is_clearly_physical_serial(
                effective_serial,
                connection_type=effective_conn,
                details={**current["details"], **effective_details},
            ):
                raise ValueError(
                    f"Device serial '{effective_serial}' appears to be physical hardware and cannot be marked virtual."
                )
            updates["environment_kind"] = kind
        elif "serial" in payload and current["environment_kind"] == "virtual":
            if _is_clearly_physical_serial(
                effective_serial,
                connection_type=effective_conn,
                details={**current["details"], **effective_details},
            ):
                raise ValueError(
                    f"Device serial '{effective_serial}' appears to be physical hardware and cannot be assigned to a virtual device."
                )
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
        if "host_id" in payload:
            hid = str(payload.get("host_id") or "local").strip() or "local"
            if len(hid) > 80 or not re.fullmatch(r"[A-Za-z0-9._:-]+", hid):
                raise ValueError("host_id must contain only letters, numbers, '.', '_', ':', or '-'.")
            updates["host_id"] = hid
        if "notes" in payload:
            notes = str(payload.get("notes") or "").strip()
            if len(notes) > 1200:
                raise ValueError("Keep notes within 1,200 characters.")
            updates["notes"] = notes
        if "packages" in payload:
            updates["packages_json"] = _canonical_json(_normalize_packages(payload.get("packages")))
        if "details" in payload or "platform" in payload:
            if "details" in payload and not isinstance(payload.get("details"), dict):
                raise ValueError("details must be a JSON object.")
            merged = copy.deepcopy(current["details"])
            if "details" in payload:
                merged.update(copy.deepcopy(payload["details"]))
            if "platform" in payload and payload["platform"] not in (None, ""):
                norm_plat = _normalize_profile_value("platform", payload["platform"])
                prof_obj = copy.deepcopy(merged.get("profile")) if isinstance(merged.get("profile"), dict) else {}
                prof_obj["platform"] = norm_plat
                merged["profile"] = prof_obj
            elif isinstance(payload.get("details"), dict) and isinstance(payload["details"].get("profile"), dict) and payload["details"]["profile"].get("platform") not in (None, ""):
                norm_plat = _normalize_profile_value("platform", payload["details"]["profile"]["platform"])
                prof_obj = copy.deepcopy(current["details"].get("profile")) if isinstance(current["details"].get("profile"), dict) else {}
                prof_obj.update(copy.deepcopy(payload["details"]["profile"]))
                prof_obj["platform"] = norm_plat
                merged["profile"] = prof_obj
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


def _parse_df_stats(text: str) -> dict[str, Any]:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(lines) < 2:
        return {"storage_free_mb": None, "storage_total_gb": None}
    header = lines[0].lower()
    row = lines[-1].split()
    if len(row) < 4:
        return {"storage_free_mb": None, "storage_total_gb": None}
    is_kb = "1k-blocks" in header or "1024-blocks" in header
    free_digits = re.sub(r"[^0-9]", "", row[3])
    total_digits = re.sub(r"[^0-9]", "", row[1])
    free_mb: int | None = None
    total_gb: float | None = None
    if free_digits:
        divisor = 1024 if is_kb else 1
        free_mb = max(0, int(free_digits) // divisor)
    if total_digits:
        total_val = int(total_digits)
        total_gb = round(total_val / (1024.0 * 1024.0), 2) if is_kb else round(total_val / 1024.0, 2)
    return {"storage_free_mb": free_mb, "storage_total_gb": total_gb}


def _parse_df_free_mb(text: str) -> int | None:
    return _parse_df_stats(text)["storage_free_mb"]


def _parse_meminfo_ram_gb(text: str) -> float | None:
    match = re.search(r"(?im)^MemTotal:\s*(\d+)\s*kB\b", text or "")
    if not match:
        return None
    kb = int(match.group(1))
    if kb <= 0:
        return None
    return round(kb / (1024.0 * 1024.0), 2)


def _parse_dumpsys_package_timestamps(text: str) -> dict[str, dict[str, str]]:
    """Parse active Package [...] blocks for firstInstallTime and lastUpdateTime.

    Ignores 1970-* sentinel values and excludes everything under 'Hidden system packages:'.
    """
    if not text:
        return {}
    active_section = re.split(r"(?m)^[ \t]*Hidden system packages:[ \t]*$", text, maxsplit=1)[0]
    parts = re.split(r"(?m)^[ \t]*Package \[([A-Za-z0-9_.\-]+)\][^\r\n]*", active_section)
    out: dict[str, dict[str, str]] = {}
    for pkg_name, body in zip(parts[1::2], parts[2::2]):
        pkg = str(pkg_name or "").strip()
        if not pkg:
            continue
        entry = out.setdefault(pkg, {})
        for out_key, raw_key in (("first_install_at", "firstInstallTime"), ("last_update_at", "lastUpdateTime")):
            if entry.get(out_key):
                continue
            found = re.search(
                rf"(?m)^[ \t]*{raw_key}=(\d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}}:\d{{2}})",
                body,
            )
            if found:
                stamp = found.group(1).strip()
                if not _is_epoch_1970(stamp):
                    entry[out_key] = stamp
    return {k: v for k, v in out.items() if v}


def _probe_hardware_profile(serial: str) -> dict[str, Any]:
    """Probe hardware, OS build, carrier, RAM, and /data capacity over ADB safely."""
    result: dict[str, Any] = {}
    if not serial:
        return result
    generic_serials = {str(s).casefold() for s in getattr(wb, "GENERIC_SERIALS", ())}
    prop_map = (
        ("ro.serialno", "hardware_serial"),
        ("ro.product.cpu.abi", "architecture"),
        ("ro.build.display.id", "os_build"),
        ("ro.build.version.security_patch", "security_patch"),
        ("ro.boot.verifiedbootstate", "bootloader_state"),
        ("gsm.sim.operator.alpha", "_sim_operators"),
    )
    for prop, key in prop_map:
        try:
            raw_val = str(wb._adb("-s", serial, "shell", "getprop", prop, timeout=5) or "").strip()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            continue
        if not raw_val:
            continue
        if key == "hardware_serial":
            if raw_val.casefold() in generic_serials:
                continue
            result[key] = raw_val[:120]
        elif key == "_sim_operators":
            sims = [s.strip() for s in raw_val.split(",")]
            if len(sims) >= 1 and sims[0]:
                result["carrier"] = sims[0][:120]
            if len(sims) >= 2 and sims[1]:
                result["carrier_2"] = sims[1][:120]
        else:
            result[key] = raw_val[:200]

    try:
        mem_out = str(wb._adb("-s", serial, "shell", "cat", "/proc/meminfo", timeout=5) or "")
        ram_gb = _parse_meminfo_ram_gb(mem_out)
        if ram_gb is not None:
            result["ram_gb"] = ram_gb
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass

    try:
        df_out = str(wb._adb("-s", serial, "shell", "df", "-k", "/data", timeout=5) or "")
        df_stats = _parse_df_stats(df_out)
        if df_stats["storage_free_mb"] is not None:
            result["storage_free_mb"] = df_stats["storage_free_mb"]
        if df_stats["storage_total_gb"] is not None:
            result["storage_total_gb"] = df_stats["storage_total_gb"]
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass

    return result


def _probe_package_timestamps(serial: str) -> dict[str, dict[str, str]]:
    """Run ONE batched ``dumpsys package`` call to capture install/update timestamps."""
    if not serial:
        return {}
    try:
        output = str(wb._adb("-s", serial, "shell", "dumpsys", "package", timeout=30) or "")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return {}
    return _parse_dumpsys_package_timestamps(output)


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


def _probe_device_fast_bundle(serial: str) -> dict[str, Any] | None:
    """Run ONE batched ``adb shell`` command for props, meminfo, df, wm size, battery, and clock."""
    if not serial:
        return None
    try:
        t_before = time.time()
        output = str(wb._adb("-s", serial, "shell", wb.FAST_BUNDLE_SHELL_CMD, timeout=10) or "")
        t_after = time.time()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None
    host_epoch = (t_before + t_after) / 2.0
    return wb._parse_fast_bundle(output, serial=serial, host_epoch=host_epoch)


_ORIG_PROBE_BATTERY = _probe_battery
_ORIG_PROBE_HARDWARE_PROFILE = _probe_hardware_profile
_ORIG_PROBE_STORAGE_FREE_MB = _probe_storage_free_mb
_ORIG_PROBE_RESOLUTION = _probe_resolution
_ORIG_PROBE_BUILD_FINGERPRINT = _probe_build_fingerprint
_ORIG_WB_DISCOVER = wb.discover_devices
_ORIG_WB_ADB = wb._adb

_REFRESH_LOCK = threading.Lock()
_REFRESH_INFLIGHT: dict[tuple[str, bool], dict[str, Any]] = {}
_REFRESH_CACHE: dict[tuple[str, bool], tuple[float, dict[str, Any]]] = {}
_REFRESH_CACHE_TTL_SECONDS = 2.5
_MAX_REFRESH_CACHE = 64


def _probe_helpers_patched() -> bool:
    return (
        _probe_battery is not _ORIG_PROBE_BATTERY
        or _probe_hardware_profile is not _ORIG_PROBE_HARDWARE_PROFILE
        or _probe_storage_free_mb is not _ORIG_PROBE_STORAGE_FREE_MB
        or _probe_resolution is not _ORIG_PROBE_RESOLUTION
        or _probe_build_fingerprint is not _ORIG_PROBE_BUILD_FINGERPRINT
    )


def _packages_have_timestamps(packages: list[dict[str, Any]]) -> bool:
    for pkg in packages or []:
        if not isinstance(pkg, dict):
            continue
        for key in ("first_install_at", "last_update_at", "installed_at", "updated_at"):
            val = str(pkg.get(key) or "").strip()
            if val and not _is_epoch_1970(val):
                return True
    return False


def _raw_fast_bundle_is_fresh(raw: dict[str, Any], *, max_age_seconds: float = 10.0) -> bool:
    fb_dt = _parse_iso(str(raw.get("fast_bundle_at") or ""))
    if fb_dt is None:
        return False
    return abs((_utc_now() - fb_dt).total_seconds()) <= max_age_seconds


def refresh_inventory(
    *,
    probe_adb: bool = True,
    create_snapshots: bool = True,
    force: bool = False,
    refresh_package_timestamps: bool = False,
) -> dict[str, Any]:
    """Sync device inventory from workbench/ADB with in-flight coalescing and short TTL caching."""
    cache_key = (str(wb.DATA.resolve()), bool(probe_adb))
    can_use_ttl = (
        not force
        and not refresh_package_timestamps
        and not _probe_helpers_patched()
        and wb.discover_devices is _ORIG_WB_DISCOVER
        and wb._adb is _ORIG_WB_ADB
    )
    while True:
        owner = False
        wait_slot: dict[str, Any] | None = None
        my_slot: dict[str, Any] | None = None
        with _REFRESH_LOCK:
            if can_use_ttl:
                cached = _REFRESH_CACHE.get(cache_key)
                if cached and (time.monotonic() - cached[0]) < _REFRESH_CACHE_TTL_SECONDS:
                    return copy.deepcopy(cached[1])
            existing_slot = _REFRESH_INFLIGHT.get(cache_key)
            if existing_slot is not None and not force:
                wait_slot = existing_slot
            else:
                my_slot = {"event": threading.Event(), "done": False, "result": None}
                _REFRESH_INFLIGHT[cache_key] = my_slot
                owner = True
        if wait_slot is not None:
            wait_slot["event"].wait(timeout=45.0)
            if wait_slot["done"] and wait_slot["result"] is not None:
                return copy.deepcopy(wait_slot["result"])
            can_use_ttl = (
                not force
                and not refresh_package_timestamps
                and not _probe_helpers_patched()
                and wb.discover_devices is _ORIG_WB_DISCOVER
                and wb._adb is _ORIG_WB_ADB
            )
            continue
        if owner and my_slot is not None:
            try:
                result = _refresh_inventory_impl(
                    probe_adb=probe_adb,
                    create_snapshots=create_snapshots,
                    force=force,
                    refresh_package_timestamps=refresh_package_timestamps,
                )
                my_slot["result"] = copy.deepcopy(result)
                my_slot["done"] = True
                with _REFRESH_LOCK:
                    if (
                        not _probe_helpers_patched()
                        and wb.discover_devices is _ORIG_WB_DISCOVER
                        and wb._adb is _ORIG_WB_ADB
                    ):
                        now_mono = time.monotonic()
                        expired_keys = [
                            k for k, v in _REFRESH_CACHE.items()
                            if (now_mono - v[0]) >= _REFRESH_CACHE_TTL_SECONDS
                        ]
                        for k in expired_keys:
                            _REFRESH_CACHE.pop(k, None)
                        while cache_key not in _REFRESH_CACHE and len(_REFRESH_CACHE) >= _MAX_REFRESH_CACHE:
                            _REFRESH_CACHE.pop(next(iter(_REFRESH_CACHE)))
                        _REFRESH_CACHE[cache_key] = (now_mono, copy.deepcopy(result))
                return result
            finally:
                with _REFRESH_LOCK:
                    if _REFRESH_INFLIGHT.get(cache_key) is my_slot:
                        _REFRESH_INFLIGHT.pop(cache_key, None)
                my_slot["event"].set()


def _refresh_inventory_impl(
    *,
    probe_adb: bool = True,
    create_snapshots: bool = True,
    force: bool = False,
    refresh_package_timestamps: bool = False,
) -> dict[str, Any]:
    """Core device inventory sync from workbench/ADB, using batched probes and zero duplicate dumpsys."""
    reap_stale_leases()
    warnings: list[str] = []
    adb_probed = False
    ios_probed = False
    adb_clean = False
    ios_clean = False
    discovered: list[dict[str, Any]] = []

    if probe_adb and not wb.PREVIEW_ONLY:
        has_adb = bool(shutil.which("adb"))
        is_darwin = sys.platform == "darwin"
        if not has_adb:
            warnings.append(
                "ADB was not found on PATH; showing saved Android inventory only."
                if is_darwin
                else "ADB was not found on PATH; showing saved inventory only."
            )
        else:
            adb_probed = True
        if adb_probed or is_darwin:
            try:
                discovered = list((wb.discover_devices(force=True) if force else wb.discover_devices()) or [])
                disc_meta = (
                    wb.last_discovery_status()
                    if (wb.discover_devices is _ORIG_WB_DISCOVER and hasattr(wb, "last_discovery_status"))
                    else {}
                )
                adb_meta = disc_meta.get("adb") if isinstance(disc_meta, dict) else None
                ios_meta = disc_meta.get("ios") if isinstance(disc_meta, dict) else None
                adb_clean = adb_probed and (not adb_meta or adb_meta.get("status") == "ok")
                if ios_meta and ios_meta.get("status") == "ok":
                    ios_probed = True
                    ios_clean = True
                elif ios_meta and ios_meta.get("status") in {"error", "unavailable"}:
                    ios_err = str(ios_meta.get("error") or ios_meta.get("status"))
                    warnings.append(f"iOS discovery did not complete: {ios_err}")
                if adb_meta and adb_meta.get("status") == "error" and adb_probed:
                    warnings.append(f"ADB discovery did not complete: {adb_meta.get('error') or 'error'}")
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

    # Phase 1: brief snapshot read so slow ADB probes never hold a SQLite write lock.
    with wb.transaction() as db:
        ensure_schema(db)
        existing_snapshot = {
            str(r["id"]): _row_to_device(r)
            for r in db.execute("SELECT * FROM farm_devices").fetchall()
        }

    # Phase 2: run all ADB probes unlocked.
    helpers_patched = _probe_helpers_patched()
    probe_results: dict[str, dict[str, Any]] = {}
    for raw in discovered:
        did = str(raw.get("id") or "").strip()
        if not did:
            continue
        existing = existing_snapshot.get(did)
        serial = str(raw.get("serial") or (existing["serial"] if existing else "")).strip()
        state = str(raw.get("state") or "offline").strip().lower()
        is_online = state == "device"
        is_synthetic = bool(
            raw.get("is_synthetic")
            or str(raw.get("device_origin") or "").strip().lower() == "synthetic"
            or str(raw.get("transport") or "").strip().casefold() == "simulated fixture"
        )
        existing_pkgs_by_name = {
            str(p.get("package") or "").strip(): p
            for p in (existing["packages"] if existing else [])
            if str(p.get("package") or "").strip()
        }
        base_packages = _normalize_packages(raw.get("packages")) if isinstance(raw.get("packages"), list) else copy.deepcopy(
            existing["packages"] if existing else []
        )
        probed_battery: int | None = None
        probed_charging: bool | None = None
        probed_storage: int | None = None
        probed_res = ""
        probed_fp = ""
        hw_probe: dict[str, Any] = {}
        pkg_timestamps: dict[str, dict[str, str]] = {}
        is_ios_dev = (
            str(raw.get("platform") or "").strip().lower() == "ios"
            or str(raw.get("origin_provenance") or "").strip().lower() == "ios_discovery"
        )
        if adb_probed and is_online and serial and not is_synthetic and not is_ios_dev:
            if (not force) and (not helpers_patched) and _raw_fast_bundle_is_fresh(raw):
                if raw.get("charging") is not None:
                    probed_charging = bool(raw.get("charging"))
                hw_probe = {
                    k: raw[k]
                    for k in (
                        "hardware_serial",
                        "architecture",
                        "os_build",
                        "security_patch",
                        "bootloader_state",
                        "carrier",
                        "carrier_2",
                        "ram_gb",
                        "storage_total_gb",
                        "storage_free_mb",
                    )
                    if raw.get(k) not in (None, "")
                }
                raw_storage = hw_probe.get("storage_free_mb")
                if raw_storage is not None:
                    probed_storage = int(raw_storage)
                probed_res = str(raw.get("resolution") or "").strip()
                probed_fp = str(raw.get("build_fingerprint") or "").strip()
            else:
                bundle = None if helpers_patched else _probe_device_fast_bundle(serial)
                if bundle is not None:
                    batt_probe = bundle.get("battery") or {"battery_pct": None, "charging": None}
                    if batt_probe.get("battery_pct") is not None:
                        probed_battery = batt_probe["battery_pct"]
                    if batt_probe.get("charging") is not None:
                        probed_charging = batt_probe["charging"]
                    hw_probe = dict(bundle.get("hardware_profile") or {})
                    ps = hw_probe.get("storage_free_mb")
                    if ps is None:
                        ps = bundle.get("storage_free_mb")
                    if ps is not None:
                        probed_storage = ps
                    probed_res = str(bundle.get("resolution") or "").strip()
                    if not raw.get("build_fingerprint"):
                        probed_fp = str(bundle.get("build_fingerprint") or "").strip()
                else:
                    batt_probe = _probe_battery(serial)
                    if batt_probe["battery_pct"] is not None:
                        probed_battery = batt_probe["battery_pct"]
                    if batt_probe["charging"] is not None:
                        probed_charging = batt_probe["charging"]
                    hw_probe = _probe_hardware_profile(serial) or {}
                    ps = hw_probe.get("storage_free_mb")
                    if ps is None:
                        ps = _probe_storage_free_mb(serial)
                    if ps is not None:
                        probed_storage = ps
                    probed_res = _probe_resolution(serial)
                    if not raw.get("build_fingerprint"):
                        probed_fp = _probe_build_fingerprint(serial)
            # Avoid a duplicate full `dumpsys package` scan when packages already carry timestamps.
            need_pkg_timestamps = refresh_package_timestamps or (
                not _packages_have_timestamps(base_packages)
                and not _packages_have_timestamps(list(existing_pkgs_by_name.values()))
            )
            if need_pkg_timestamps:
                pkg_timestamps = _probe_package_timestamps(serial) or {}
        probe_results[did] = {
            "battery_pct": probed_battery,
            "charging": probed_charging,
            "storage_free_mb": probed_storage,
            "resolution": probed_res,
            "build_fingerprint": probed_fp,
            "hw_probe": hw_probe,
            "pkg_timestamps": pkg_timestamps,
        }

    # Phase 3: merge and commit inside a short write transaction against fresh rows.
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

            existing_profile = copy.deepcopy(existing["profile"]) if existing else _default_profile_for_device(
                environment_kind=env_kind,
            )
            manual_overrides = set(existing_profile.get("manual_overrides") or [])

            existing_pkgs_by_name = {
                str(p.get("package") or "").strip(): p
                for p in (existing["packages"] if existing else [])
                if str(p.get("package") or "").strip()
            }
            base_packages = _normalize_packages(raw.get("packages")) if isinstance(raw.get("packages"), list) else copy.deepcopy(
                existing["packages"] if existing else []
            )
            pr = probe_results.get(did) or {}
            charging_val = existing["charging"] if existing else None
            storage_free_mb = existing["storage_free_mb"] if existing else None
            resolution = existing["resolution"] if existing else ""
            if pr.get("battery_pct") is not None:
                battery_pct = pr["battery_pct"]
            if pr.get("charging") is not None:
                charging_val = pr["charging"]
            hw_probe = dict(pr.get("hw_probe") or {})
            if pr.get("storage_free_mb") is not None and "storage_free_mb" not in manual_overrides:
                storage_free_mb = pr["storage_free_mb"]
            if pr.get("resolution"):
                resolution = str(pr["resolution"])
            probed_fp = str(pr.get("build_fingerprint") or "")
            pkg_timestamps = dict(pr.get("pkg_timestamps") or {})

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
            packages: list[dict[str, Any]] = []
            for pkg_entry in base_packages:
                pkg_key = str(pkg_entry.get("package") or "").strip()
                prev_pkg = existing_pkgs_by_name.get(pkg_key) or {}
                merged_pkg = dict(pkg_entry)
                # Preserve prior observed timestamps if not present in the latest raw entry.
                for ts_key in ("first_install_at", "last_update_at"):
                    if not merged_pkg.get(ts_key) and prev_pkg.get(ts_key) and not _is_epoch_1970(prev_pkg[ts_key]):
                        merged_pkg[ts_key] = str(prev_pkg[ts_key])
                # Merge fresh single-shot dumpsys package timestamps (ignoring 1970-*).
                probed_ts = pkg_timestamps.get(pkg_key) or {}
                for ts_key in ("first_install_at", "last_update_at"):
                    fresh_ts = str(probed_ts.get(ts_key) or "").strip()
                    if fresh_ts and not _is_epoch_1970(fresh_ts):
                        merged_pkg[ts_key] = fresh_ts
                # Always preserve per-app manual metadata fields across refreshes.
                for mkey in PACKAGE_METADATA_FIELDS:
                    if not merged_pkg.get(mkey) and prev_pkg.get(mkey):
                        merged_pkg[mkey] = str(prev_pkg[mkey])
                packages.append(merged_pkg)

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

            build_fp = str(
                raw.get("build_fingerprint")
                or probed_fp
                or raw.get("android_build")
                or raw.get("os_build")
                or (existing["build_fingerprint"] if existing else "")
            ).strip()
            manufacturer_val = (
                existing["manufacturer"]
                if existing and "make" in manual_overrides
                else str(raw.get("manufacturer") or (existing["manufacturer"] if existing else "")).strip()
            )
            android_ver = (
                existing["android_version"]
                if existing and "os_version" in manual_overrides
                else str(
                    raw.get("android")
                    or raw.get("os_version")
                    or (existing["android_version"] if existing else "")
                ).strip()
            )

            # Update persistent profile while strictly honoring manual_overrides.
            # Note: hardware_serial (ro.serialno) stays strictly distinct from device["serial"].
            profile_updates: dict[str, Any] = dict(hw_probe)
            if manufacturer_val:
                profile_updates.setdefault("make", manufacturer_val)
            if android_ver:
                profile_updates.setdefault("os_version", android_ver)
            if storage_free_mb is not None:
                profile_updates["storage_free_mb"] = storage_free_mb
            raw_os_build = str(raw.get("android_build") or raw.get("os_build") or "").strip()
            if raw_os_build and "os_build" not in profile_updates:
                profile_updates["os_build"] = raw_os_build
            raw_sec_patch = str(raw.get("security_patch") or "").strip()
            if raw_sec_patch and "security_patch" not in profile_updates:
                profile_updates["security_patch"] = raw_sec_patch
            raw_hw_serial = str(raw.get("hardware_serial") or "").strip()
            if raw_hw_serial and "hardware_serial" not in profile_updates:
                profile_updates["hardware_serial"] = raw_hw_serial

            merged_profile = copy.deepcopy(existing_profile)
            for pkey, pval in profile_updates.items():
                if pkey not in PROFILE_FIELD_SPECS or pkey in manual_overrides:
                    continue
                if pval is not None and pval != "":
                    merged_profile[pkey] = pval
            raw_platform = str(raw.get("platform") or "").strip().lower()
            if raw_platform in VALID_PROFILE_PLATFORMS and "platform" not in manual_overrides:
                merged_profile["platform"] = raw_platform
            elif "platform" not in manual_overrides and not merged_profile.get("platform"):
                merged_profile["platform"] = "virtual" if env_kind == "virtual" else "android"
            merged_profile["manual_overrides"] = sorted(manual_overrides)

            existing_det = existing["details"] if existing else {}
            raw_prov = str(raw.get("origin_provenance") or "").strip()
            eff_prov = raw_prov or str(existing_det.get("origin_provenance") or "")
            raw_cd = str(raw.get("coredevice_id") or "").strip()
            eff_cd = raw_cd or str(existing_det.get("coredevice_id") or "")
            connection_type = str(
                raw.get("transport") or (existing["connection_type"] if existing else "")
            ).strip()
            details = {
                **existing_det,
                "last_state": state,
                "device_origin": resolved_origin if resolved_origin in {"synthetic", "virtual"} else str(raw.get("device_origin") or ""),
                "recorded_device_kind": str(raw.get("recorded_device_kind") or ""),
                "is_synthetic": is_synthetic,
                "origin_provenance": eff_prov,
                "platform": str(merged_profile.get("platform") or ""),
                "os_version": android_ver,
                "coredevice_id": eff_cd,
                "transport": connection_type,
                "source": "workbench_sync",
                "profile": merged_profile,
            }
            if "transport_verified" in raw:
                details["transport_verified"] = bool(raw.get("transport_verified"))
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
                        manufacturer_val,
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
                        manufacturer_val,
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
                _insert_snapshot_locked(db, updated_dev, reason="refresh", force=False)

        # Mark previously workbench-synced devices offline only when their matching platform probe succeeded.
        if adb_clean or ios_clean:
            for did, existing in existing_rows.items():
                if did in seen_ids or existing["archived"] or existing["active_lease_id"]:
                    continue
                if existing["details"].get("source") != "workbench_sync" or existing["availability"] == "offline":
                    continue
                ex_plat = str(existing.get("platform") or existing["details"].get("platform") or "").strip().lower()
                ex_prov = str(existing["details"].get("origin_provenance") or "").strip().lower()
                ex_is_ios = ex_plat == "ios" or ex_prov == "ios_discovery"
                if (ex_is_ios and not ios_clean) or (not ex_is_ios and not adb_clean):
                    continue
                absent_label = "iOS discovery" if ex_is_ios else "ADB"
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
                    summary=f"Availability changed from {existing['availability']} to offline (not returned by {absent_label}).",
                    details={"from": existing["availability"], "to": "offline", "source": "discovery_absent"},
                    occurred_at=ts,
                )
                if create_snapshots:
                    updated_dev = _row_to_device(_require_device_row(db, did))
                    _insert_snapshot_locked(db, updated_dev, reason="refresh", force=False)

    return {
        "devices": list_devices(include_archived=True),
        "refreshed_count": refreshed_count,
        "adb_probed": adb_probed,
        "ios_probed": ios_probed,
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

    op_state = str(device.get("operational_state") or "available").strip().lower()
    if op_state != "available":
        add_check(
            "operational_state",
            "Operational state",
            True,
            "fail",
            "available",
            op_state,
            f"Device is currently in '{op_state}' state and cannot run sessions.",
        )

    required_checks = [c for c in checks if c["required"]]
    all_required_pass = bool(required_checks) and all(c["status"] == "pass" for c in required_checks)
    if device["archived"]:
        overall = "archived"
    elif op_state != "available":
        overall = op_state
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
        "ready": all_required_pass and not device["archived"] and op_state == "available",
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
        busy: bool | None = None
        if row is not None and row["state"] in {"allocated", "managed", "external"}:
            if row["lease_id"] and row["lease_id"] != lease_id:
                continue
            if row["state"] == "allocated" and row["lease_id"]:
                continue
            if row["state"] == "managed" and row["device_id"] and row["device_id"] != device_id:
                continue
            if row["state"] == "external":
                busy = _is_port_busy(port)
                if busy:
                    continue
        if busy is None:
            busy = _is_port_busy(port)
        if busy:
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
                 managed_pid = NULL,
                 last_status_json = '{}',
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
        op_state = str(device.get("operational_state") or "available").strip().lower()
        if op_state != "available":
            raise LeaseConflictError(
                f"Device '{device['friendly_name'] or device['id']}' is {op_state} and cannot be leased.",
                current={"device_id": device["id"], "operational_state": op_state},
            )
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


def capture_snapshot(device_id: str, *, reason: str = "manual", force: bool = True) -> dict[str, Any]:
    clean_reason = str(reason or "manual").strip()[:60] or "manual"
    with wb.transaction() as db:
        ensure_schema(db)
        device = _row_to_device(_require_device_row(db, device_id))
        return _insert_snapshot_locked(db, device, reason=clean_reason, force=bool(force))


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
    """Create or update a per-device account alias, supporting archive status and diff logging."""
    if not isinstance(payload, dict):
        raise ValueError("Account alias payload must be a JSON object.")
    farm_domain.reject_secrets(payload)
    app_id = str(payload.get("app_id") or "").strip()[:120]
    account_alias = str(payload.get("account_alias") or "").strip()[:120]
    if not app_id:
        raise ValueError("app_id is required.")
    if not account_alias:
        raise ValueError("account_alias is required.")
    if "status" in payload and payload.get("status") is not None:
        req_status = str(payload.get("status") or "").strip().lower()
        if req_status not in VALID_ACCOUNT_STATUSES:
            raise ValueError(
                f"Unsupported account status {req_status!r}. Choose one of: {', '.join(VALID_ACCOUNT_STATUSES)}."
            )
    else:
        req_status = None
    actor = str(payload.get("actor") or "").strip()[:120]

    ts = _iso_utc()
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        existing = db.execute(
            """SELECT * FROM farm_account_aliases
                WHERE device_id = ? AND app_id = ? AND account_alias = ?""",
            (device_id, app_id, account_alias),
        ).fetchone()
        prev = _row_to_account_alias(existing) if existing else None

        new_vals = {
            "app_name": (
                str(payload.get("app_name") or "").strip()[:160]
                if "app_name" in payload
                else (prev["app_name"] if prev else "")
            ),
            "username": (
                str(payload.get("username") or "").strip()[:200]
                if "username" in payload
                else (prev["username"] if prev else "")
            ),
            "display_name": (
                str(payload.get("display_name") or "").strip()[:200]
                if "display_name" in payload
                else (prev["display_name"] if prev else "")
            ),
            "email": (
                str(payload.get("email") or "").strip()[:200]
                if "email" in payload
                else (prev["email"] if prev else "")
            ),
            "added_at": (
                str(payload.get("added_at") or "").strip()[:80]
                if "added_at" in payload
                else (prev["added_at"] if prev else "")
            ),
            "status": (
                req_status
                if req_status is not None
                else (prev["status"] if prev else "unprepared")
            ),
            "notes": (
                str(payload.get("notes") or "").strip()[:1000]
                if "notes" in payload
                else (prev["notes"] if prev else "")
            ),
        }

        if existing:
            rec_id = str(existing["id"])
            db.execute(
                """UPDATE farm_account_aliases
                      SET app_name = ?, username = ?, display_name = ?, email = ?, added_at = ?,
                          status = ?, notes = ?, updated_at = ?
                    WHERE id = ?""",
                (
                    new_vals["app_name"],
                    new_vals["username"],
                    new_vals["display_name"],
                    new_vals["email"],
                    new_vals["added_at"],
                    new_vals["status"],
                    new_vals["notes"],
                    ts,
                    rec_id,
                ),
            )
            created = False
        else:
            rec_id = f"facct-{uuid.uuid4().hex[:12]}"
            db.execute(
                """INSERT INTO farm_account_aliases
                   (id, device_id, app_id, app_name, account_alias, username, display_name, email, added_at, status, notes, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rec_id,
                    device_id,
                    app_id,
                    new_vals["app_name"],
                    account_alias,
                    new_vals["username"],
                    new_vals["display_name"],
                    new_vals["email"],
                    new_vals["added_at"],
                    new_vals["status"],
                    new_vals["notes"],
                    ts,
                ),
            )
            created = True

        changes: list[dict[str, Any]] = []
        for field, label in _ACCOUNT_ALIAS_DIFF_FIELDS.items():
            old_val = "" if prev is None else str(prev.get(field) or "")
            new_val = str(new_vals[field] or "")
            if old_val != new_val:
                changes.append({
                    "field": field,
                    "label": label,
                    "old_value": old_val,
                    "new_value": new_val,
                })

        row = db.execute("SELECT * FROM farm_account_aliases WHERE id = ?", (rec_id,)).fetchone()
        _record_event_locked(
            db,
            device_id,
            "account_updated",
            summary=f"Account '{account_alias}' for '{new_vals['app_name'] or app_id}' marked {new_vals['status']}.",
            details={
                "app_id": app_id,
                "app_name": new_vals["app_name"],
                "account_alias": account_alias,
                "status": new_vals["status"],
                "created": created,
                "changes": changes,
            },
            actor=actor,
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
    """Load reference versions and supported actions from the active capability register."""
    global _CAPABILITIES_REGISTER_CACHE
    from pathlib import Path

    resolved = action_catalog.resolve_capability_register(wb.RESEARCH)
    path = resolved if resolved.is_file() else Path(__file__).resolve().parent.parent / "docs" / "puma_app_capabilities.json"
    if not path.is_file():
        return {}
    try:
        path_str = str(path.resolve())
        st = path.stat()
        mtime_ns = int(st.st_mtime_ns)
        size = int(st.st_size)
        with _CAPABILITIES_REGISTER_LOCK:
            cached = _CAPABILITIES_REGISTER_CACHE
            if cached is not None and cached[0] == path_str and cached[1] == mtime_ns and cached[2] == size:
                return copy.deepcopy(cached[3])
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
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
        with _CAPABILITIES_REGISTER_LOCK:
            _CAPABILITIES_REGISTER_CACHE = (path_str, mtime_ns, size, index)
        return copy.deepcopy(index)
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


def _compare_versions(installed: str, reference: str) -> str:
    """Compare two version strings numerically by dot-separated segments."""
    inst = str(installed or "").strip()
    ref = str(reference or "").strip()
    if not inst or not ref:
        return "unknown"
    inst_norm = inst[1:] if inst[:1].lower() == "v" else inst
    ref_norm = ref[1:] if ref[:1].lower() == "v" else ref
    if inst_norm == ref_norm:
        return "match"
    m_inst = re.match(r"^(\d+(?:\.\d+)*)(.*)$", inst_norm)
    m_ref = re.match(r"^(\d+(?:\.\d+)*)(.*)$", ref_norm)
    if not m_inst or not m_ref:
        return "unknown"
    a_nums = [int(p) for p in m_inst.group(1).split(".")]
    b_nums = [int(p) for p in m_ref.group(1).split(".")]
    width = max(len(a_nums), len(b_nums))
    a_pad = a_nums + [0] * (width - len(a_nums))
    b_pad = b_nums + [0] * (width - len(b_nums))
    if a_pad < b_pad:
        return "older"
    if a_pad > b_pad:
        return "newer"
    if m_inst.group(2).strip() == m_ref.group(2).strip():
        return "match"
    return "unknown"


def _strip_known_pii(text: str, device: dict[str, Any] | None = None) -> str:
    cleaned = _EMAIL_REDACT_RE.sub("[redacted-email]", str(text or ""))
    if device:
        prof = device.get("profile") if isinstance(device.get("profile"), dict) else {}
        candidates = [
            device.get("serial"),
            prof.get("imei"),
            prof.get("imei_2"),
            prof.get("phone_number"),
            prof.get("phone_number_2"),
            prof.get("primary_account_email"),
            prof.get("primary_account_display_name"),
            prof.get("vault_reference"),
            prof.get("hardware_serial"),
            prof.get("wifi_mac"),
            prof.get("bt_mac"),
            prof.get("order_number"),
        ]
        for secret_val in sorted({str(v or "").strip() for v in candidates if len(str(v or "").strip()) >= 3}, key=len, reverse=True):
            cleaned = cleaned.replace(secret_val, "[redacted]")
    return cleaned


def _enrich_compatibility_drift_and_issue(
    item: dict[str, Any],
    *,
    device: dict[str, Any] | None = None,
) -> None:
    inst_ver = str(item.get("installed_version") or "").strip()
    ref_ver = str(item.get("reference_version") or "").strip()
    direction = _compare_versions(inst_ver, ref_ver)
    if direction == "older":
        message = f"Older version — consider updating. PUMA supports {ref_ver}."
    elif direction == "newer":
        message = f"Newer than PUMA supports ({ref_ver}). App updates may break actions."
    elif direction == "match":
        message = f"Matches PUMA supported version ({ref_ver})."
    elif inst_ver and ref_ver:
        message = f"Version comparison unavailable (installed {inst_ver}, reference {ref_ver})."
    else:
        message = ""

    app_name = str(item.get("name") or item.get("app_id") or "App")
    app_id = str(item.get("app_id") or "")
    pkg_name = str(item.get("package_name") or "")
    android_ver = str(item.get("android_version") or (device.get("android_version") if device else "") or "").strip()
    manufacturer = str(item.get("manufacturer") or (device.get("manufacturer") if device else "") or "").strip()
    model = str(item.get("model") or (device.get("model") if device else "") or "").strip()
    env_kind = str(item.get("environment_kind") or (device.get("environment_kind") if device else "") or "unknown").strip()
    locale = str(item.get("locale") or (device.get("locale") if device else "") or "").strip()
    cls_id = str(item.get("classification") or "untested")
    cls_label = str(item.get("classification_label") or cls_id.replace("_", " ").title())
    prof = (device.get("profile") if device and isinstance(device.get("profile"), dict) else {}) or {}

    if direction in {"older", "newer"}:
        raw_title = f"[{app_name}] Version compatibility: {inst_ver} vs PUMA supported {ref_ver} (Android {android_ver or 'unknown'})"
    else:
        raw_title = f"[{app_name}] Compatibility report: {cls_label} (Android {android_ver or 'unknown'})"

    tested_actions = item.get("tested_actions") if isinstance(item.get("tested_actions"), dict) else {}
    failed_actions = sorted(
        k for k, v in tested_actions.items()
        if isinstance(v, dict) and str(v.get("status") or "").lower() == "fail"
    )
    lines = [
        "### Application",
        f"- Name: {app_name}",
        f"- App ID: {app_id}",
        f"- Package: {pkg_name or 'unknown'}",
        f"- Installed version: {inst_ver or 'not recorded'}",
        f"- PUMA supported version: {ref_ver or 'not declared'}",
        f"- Version drift direction: {direction}",
        f"- Classification: {cls_label} ({cls_id})",
        "",
        "### Device Environment (PII excluded)",
        f"- Environment kind: {env_kind}",
        f"- Make / Model: {' '.join(x for x in (manufacturer, model) if x) or 'unknown'}",
        f"- Android version: {android_ver or 'unknown'}",
    ]
    if prof.get("os_build"):
        lines.append(f"- OS build: {prof['os_build']}")
    if prof.get("security_patch"):
        lines.append(f"- Security patch: {prof['security_patch']}")
    if prof.get("architecture"):
        lines.append(f"- CPU architecture: {prof['architecture']}")
    lines.append(f"- Locale: {locale or 'unknown'}")
    lines.extend([
        "",
        "### Test Summary",
        f"- Supported actions: {int(item.get('supported_action_count') or 0)}",
        f"- Tested actions: {int(item.get('tested_action_count') or 0)}",
        f"- Passed actions: {int(item.get('passed_action_count') or 0)}",
    ])
    if failed_actions:
        lines.append(f"- Failed actions: {', '.join(failed_actions)}")
    if message:
        lines.extend(["", "### Notes", message])
    diag_summary = str(item.get("last_diagnostic_summary") or "").strip()
    if diag_summary:
        lines.append(f"Diagnostic summary: {diag_summary}")

    item["version_drift_direction"] = direction
    item["version_drift_message"] = message
    item["upstream_issue_title"] = _strip_known_pii(raw_title, device)
    item["upstream_issue_body"] = _strip_known_pii("\n".join(lines), device)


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
            dev_map = {
                str(r["id"]): _row_to_device(r)
                for r in db.execute("SELECT * FROM farm_devices").fetchall()
            }
        entries = [_row_to_compatibility(r) for r in rows]
        for entry in entries:
            _enrich_compatibility_drift_and_issue(entry, device=dev_map.get(entry["device_id"]))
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
        _enrich_compatibility_drift_and_issue(item, device=device)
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
    name = str(device.get("friendly_name") or "").strip().casefold()
    details = device.get("details") if isinstance(device.get("details"), dict) else {}
    avd_name = str(details.get("avd_name") or "").strip().casefold()
    if name in _PROTECTED_AVD_NAMES_FOLDED or avd_name in _PROTECTED_AVD_NAMES_FOLDED:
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
    if not allow_physical and _is_clearly_physical_serial(
        serial,
        connection_type=str(device.get("connection_type") or ""),
        details=device.get("details") if isinstance(device.get("details"), dict) else {},
    ):
        raise PermissionError(
            f"Refusing APK installation on device '{device['friendly_name'] or device_id}' "
            f"because serial '{serial}' appears to be physical hardware."
        )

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
    with wb.transaction() as db:
        ensure_schema(db)
        fresh = _row_to_device(_require_device_row(db, device_id))
        prev_avail = fresh["availability"]
        if online:
            new_avail = "busy" if fresh["active_lease_id"] else "ready"
        else:
            new_avail = "busy" if fresh["active_lease_id"] else "offline"
        new_details = {**fresh["details"], "last_state": adb_state}
        if online:
            db.execute(
                """UPDATE farm_devices
                      SET availability = ?, last_seen_at = ?, details_json = ?, updated_at = ?
                    WHERE id = ?""",
                (new_avail, ts, _canonical_json(new_details), ts, fresh["id"]),
            )
        else:
            db.execute(
                """UPDATE farm_devices
                      SET availability = ?, details_json = ?, updated_at = ?
                    WHERE id = ?""",
                (new_avail, _canonical_json(new_details), ts, fresh["id"]),
            )
        evt_type = "device_reconnected" if online else "device_reconnect_failed"
        summary = (
            f"Reconnected {fresh['friendly_name'] or serial} ({serial}): state={adb_state}."
            if online
            else f"Reconnect attempt for {fresh['friendly_name'] or serial} ({serial}) ended in state={adb_state}."
        )
        _record_event_locked(
            db,
            fresh["id"],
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
                fresh["id"],
                "readiness_changed",
                summary=f"Availability changed from {prev_avail} to {new_avail} after reconnect.",
                details={"from": prev_avail, "to": new_avail, "source": "reconnect"},
                actor=actor,
                occurred_at=ts,
            )

    return {
        "device_id": fresh["id"],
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
        helpers_patched = _probe_helpers_patched()
        bundle = None if helpers_patched else _probe_device_fast_bundle(serial)
        if bundle is not None:
            batt = bundle.get("battery") or {"battery_pct": None, "charging": None}
            if batt.get("battery_pct") is not None:
                updates["battery_pct"] = batt["battery_pct"]
            if batt.get("charging") is not None:
                updates["charging"] = 1 if batt["charging"] else 0
            free_mb = bundle.get("storage_free_mb")
            if free_mb is not None:
                updates["storage_free_mb"] = free_mb
            res = str(bundle.get("resolution") or "").strip()
            if res:
                updates["resolution"] = res
            b_clock = bundle.get("clock") or {}
            if measure_clock_fn is None and b_clock.get("clock_offset_ms") is not None:
                clock_info = {
                    "device_time_utc": str(b_clock.get("device_time_utc") or ""),
                    "host_time_utc": str(b_clock.get("host_time_utc") or _iso_utc()),
                    "clock_offset_ms": int(b_clock["clock_offset_ms"]),
                    "clock_source": "adb_fast_bundle",
                    "clock_measurement_error": "",
                }
            else:
                clock_info = _measure_live_clock_offset(serial, measure_clock_fn=measure_clock_fn)
        else:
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
        telemetry_detail_keys = ("clock_source", "clock_measurement_error")
        has_detail_updates = "details_json" in updates
        updates.pop("details_json", None)
        updates["updated_at"] = ts
        with wb.transaction() as db:
            ensure_schema(db)
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            if has_detail_updates:
                latest_row = _require_device_row(db, device["id"])
                latest_details = json.loads(latest_row["details_json"] or "{}") if latest_row["details_json"] else {}
                if not isinstance(latest_details, dict):
                    latest_details = {}
                for dkey in telemetry_detail_keys:
                    if dkey in details:
                        latest_details[dkey] = details[dkey]
                updates["details_json"] = _canonical_json(latest_details)
            cols = ", ".join(f"{k} = ?" for k in updates)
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


def _screenshots_root():
    from pathlib import Path

    return (Path(wb.DATA) / "farm-screenshots").resolve()


def _safe_path_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        return "device"
    return cleaned[:80]


def _is_valid_png(data: bytes) -> bool:
    return isinstance(data, (bytes, bytearray)) and data.startswith(_PNG_SIGNATURE) and len(data) > len(_PNG_SIGNATURE)


def _row_to_screenshot(row: sqlite3.Row) -> dict[str, Any]:
    shot_id = str(row["id"])
    return {
        "id": shot_id,
        "device_id": str(row["device_id"]),
        "file_path": str(row["file_path"]),
        "sha256": str(row["sha256"]),
        "byte_size": int(row["byte_size"] or 0),
        "content_type": str(row["content_type"] or "image/png"),
        "captured_at": str(row["captured_at"] or ""),
        "url": f"/api/farm/screenshots/{shot_id}",
    }


def capture_device_screenshot(
    device_id: str,
    *,
    save: bool = False,
    preview_mode: bool = False,
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Passively capture a PNG screenshot via ``adb -s <serial> exec-out screencap -p``."""
    device = get_device(device_id)
    if wb.PREVIEW_ONLY or preview_mode:
        return {
            "available": False,
            "reason": "preview_mode",
            "message": "Live screenshots are disabled in demonstration mode.",
            "device_id": device["id"],
        }
    if device["archived"]:
        return {
            "available": False,
            "reason": "archived",
            "message": "Device is archived; restore it before capturing a screenshot.",
            "device_id": device["id"],
        }
    if device["details"].get("is_synthetic"):
        return {
            "available": False,
            "reason": "synthetic",
            "message": "Live screenshots are not available for synthetic fixtures.",
            "device_id": device["id"],
        }
    serial = str(device.get("serial") or "").strip()
    if not serial:
        return {
            "available": False,
            "reason": "no_serial",
            "message": "Device has no ADB serial configured.",
            "device_id": device["id"],
        }
    if device["availability"] == "offline":
        return {
            "available": False,
            "reason": "offline",
            "message": "Device is offline; reconnect before capturing a screenshot.",
            "device_id": device["id"],
        }
    adb_bin = shutil.which("adb")
    if not adb_bin:
        return {
            "available": False,
            "reason": "adb_unavailable",
            "message": "ADB was not found on PATH.",
            "device_id": device["id"],
        }
    try:
        proc = subprocess.run(
            [adb_bin, "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as err:
        return {
            "available": False,
            "reason": "offline",
            "message": f"Screenshot capture failed: {err}",
            "device_id": device["id"],
        }
    if proc.returncode != 0:
        return {
            "available": False,
            "reason": "capture_failed",
            "message": "ADB screencap returned a non-zero exit status.",
            "device_id": device["id"],
        }
    png_bytes = bytes(proc.stdout or b"")
    if not _is_valid_png(png_bytes):
        return {
            "available": False,
            "reason": "invalid_png",
            "message": "Captured output was not a valid PNG image.",
            "device_id": device["id"],
        }

    digest = hashlib.sha256(png_bytes).hexdigest()
    byte_size = len(png_bytes)
    ts = _iso_utc()
    if not save:
        return {
            "available": True,
            "device_id": device["id"],
            "saved": False,
            "screenshot_id": "",
            "sha256": digest,
            "byte_size": byte_size,
            "content_type": "image/png",
            "captured_at": ts,
            "png_bytes": png_bytes,
        }

    shot_id = f"fshot-{uuid.uuid4().hex[:12]}"
    safe_id = _safe_path_segment(device["id"])
    root = _screenshots_root()
    device_dir = (root / safe_id).resolve()
    try:
        device_dir.relative_to(root)
    except ValueError as err:
        raise PermissionError("Invalid screenshot directory path.") from err
    device_dir.mkdir(parents=True, exist_ok=True)
    target = (device_dir / f"{shot_id}.png").resolve()
    try:
        target.relative_to(root)
    except ValueError as err:
        raise PermissionError("Invalid screenshot target path.") from err
    target.write_bytes(png_bytes)
    rel_path = f"{safe_id}/{shot_id}.png"

    with wb.transaction() as db:
        ensure_schema(db)
        db.execute(
            """INSERT INTO farm_screenshots
               (id, device_id, file_path, sha256, byte_size, content_type, captured_at)
               VALUES (?, ?, ?, ?, ?, 'image/png', ?)""",
            (shot_id, device["id"], rel_path, digest, byte_size, ts),
        )
        _record_event_locked(
            db,
            device["id"],
            "screenshot_captured",
            summary=f"Captured screenshot {shot_id} ({byte_size} bytes, SHA-256 {digest[:12]}).",
            details={
                "screenshot_id": shot_id,
                "sha256": digest,
                "byte_size": byte_size,
                "saved": True,
            },
            actor=actor,
            occurred_at=ts,
        )

    return {
        "available": True,
        "device_id": device["id"],
        "saved": True,
        "screenshot_id": shot_id,
        "sha256": digest,
        "byte_size": byte_size,
        "content_type": "image/png",
        "captured_at": ts,
        "url": f"/api/farm/screenshots/{shot_id}",
        "png_bytes": png_bytes,
    }


def list_device_screenshots(device_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
    bounded = max(1, min(200, int(limit or 50)))
    with wb.transaction() as db:
        ensure_schema(db)
        _require_device_row(db, device_id)
        rows = db.execute(
            """SELECT * FROM farm_screenshots
                WHERE device_id = ?
                ORDER BY captured_at DESC, rowid DESC
                LIMIT ?""",
            (device_id, bounded),
        ).fetchall()
    return [_row_to_screenshot(r) for r in rows]


def get_screenshot_file(shot_id: str) -> tuple[dict[str, Any], bytes]:
    sid = str(shot_id or "").strip()
    if not sid:
        raise ValueError("Screenshot ID is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_screenshots WHERE id = ?", (sid,)).fetchone()
    if not row:
        raise LookupError(f"Screenshot '{sid}' was not found.")
    meta = _row_to_screenshot(row)
    root = _screenshots_root()
    candidate = (root / meta["file_path"]).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as err:
        raise PermissionError("Screenshot path escapes storage root.") from err
    if not candidate.is_file():
        raise LookupError(f"Screenshot file for '{sid}' is missing on disk.")
    return meta, candidate.read_bytes()


_HOST_READINESS_PILLARS: tuple[str, ...] = (
    "application_available",
    "node_readiness",
    "device_detection",
    "session_health",
    "mission_compatibility",
)
_HOST_NON_PASSING_BLOCKING: frozenset[str] = frozenset({"failed", "blocked", "unknown", "not_tested"})
_HOST_STATUS_RANK: dict[str, int] = {
    "failed": 6,
    "blocked": 5,
    "unknown": 4,
    "not_tested": 3,
    "warning": 2,
    "passed": 1,
    "not_applicable": 0,
}


def _normalize_tls_fingerprint(raw: str) -> str:
    cleaned = str(raw or "").strip().replace(":", "").replace(" ", "").lower()
    if not cleaned:
        return ""
    if not re.fullmatch(r"[0-9a-f]{64}", cleaned):
        raise ValueError("tls_fingerprint_sha256 must be a 64-character hexadecimal SHA-256 digest.")
    return cleaned


def _validate_tls_ca_file(raw: str) -> str:
    val = str(raw or "").strip()
    if not val:
        return ""
    if len(val) > 500 or "\x00" in val:
        raise ValueError("tls_ca_file must be a valid path string of 500 characters or fewer.")
    if "-----BEGIN" in val:
        raise ValueError("tls_ca_file must be a filesystem path, not inline PEM material.")
    return val


def _row_to_host(row: sqlite3.Row) -> dict[str, Any]:
    caps = json.loads(row["capabilities_json"] or "[]")
    keys = set(row.keys())
    qstate = str(row["qualification_state"] or "unqualified").strip().lower() if "qualification_state" in keys else "unqualified"
    if qstate not in VALID_HOST_QUALIFICATION_STATES:
        qstate = "unqualified"
    raw_qjson = str(row["qualification_json"] or "{}") if "qualification_json" in keys else "{}"
    try:
        qobj = json.loads(raw_qjson)
        if not isinstance(qobj, dict):
            qobj = {}
    except (ValueError, TypeError):
        qobj = {}
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "platform": str(row["platform"] or "windows"),
        "endpoint_url": str(row["endpoint_url"] or ""),
        "status": str(row["status"] or "planned"),
        "qualification_state": qstate,
        "qualification": qobj,
        "tls_fingerprint_sha256": str(row["tls_fingerprint_sha256"] or "") if "tls_fingerprint_sha256" in keys else "",
        "tls_ca_file": str(row["tls_ca_file"] or "") if "tls_ca_file" in keys else "",
        "last_heartbeat_at": str(row["last_heartbeat_at"] or "") if "last_heartbeat_at" in keys else "",
        "capabilities": list(caps) if isinstance(caps, list) else [],
        "notes": str(row["notes"] or ""),
        "builtin": bool(row["builtin"]),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def _validate_host_endpoint_url(raw_url: str) -> str:
    from puma_canvas.remote_client import validate_remote_endpoint_url

    return validate_remote_endpoint_url(raw_url, allow_empty=True)


def list_hosts() -> list[dict[str, Any]]:
    with wb.transaction() as db:
        ensure_schema(db)
        rows = db.execute("SELECT * FROM farm_hosts ORDER BY builtin DESC, name ASC").fetchall()
    return [_row_to_host(r) for r in rows]


def upsert_host(payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    if not isinstance(payload, dict):
        raise ValueError("Host payload must be a JSON object.")
    farm_domain.reject_secrets(payload)
    for forbidden_key in ("token", "bearer_token", "auth_token", "node_token", "tls_key", "private_key"):
        if forbidden_key in payload and str(payload.get(forbidden_key) or "").strip():
            raise ValueError(f"Field '{forbidden_key}' must not be stored in SQLite; supply credentials via environment variables.")

    raw_id = str(payload.get("id") or "").strip()
    host_id = raw_id or f"host-{uuid.uuid4().hex[:12]}"
    if len(host_id) > 80 or not re.fullmatch(r"[A-Za-z0-9._:-]+", host_id):
        raise ValueError("Host ID must contain only letters, numbers, '.', '_', ':', or '-'.")
    name = str(payload.get("name") or "").strip()[:120]
    if not name:
        raise ValueError("name is required.")
    platform = str(payload.get("platform") or "windows").strip().lower()[:40]
    if not platform:
        raise ValueError("platform is required.")
    status = str(payload.get("status") or "planned").strip().lower()
    if status not in VALID_HOST_STATUSES:
        raise ValueError(f"Unsupported host status {status!r}. Choose one of: {', '.join(VALID_HOST_STATUSES)}.")
    has_qstate = "qualification_state" in payload and payload.get("qualification_state") not in (None, "")
    req_qstate = str(payload.get("qualification_state") or "").strip().lower() if has_qstate else ""
    if has_qstate:
        if req_qstate not in VALID_HOST_QUALIFICATION_STATES:
            raise ValueError(
                f"Unsupported qualification_state {req_qstate!r}. "
                f"Choose one of: {', '.join(VALID_HOST_QUALIFICATION_STATES)}."
            )
        if req_qstate == "qualified":
            raise ValueError(
                "qualification_state 'qualified' cannot be set directly; run live host qualification instead."
            )
    endpoint_url = _validate_host_endpoint_url(str(payload.get("endpoint_url") or ""))
    has_fp = "tls_fingerprint_sha256" in payload
    tls_fp = _normalize_tls_fingerprint(str(payload.get("tls_fingerprint_sha256") or "")) if has_fp else ""
    has_ca = "tls_ca_file" in payload
    tls_ca = _validate_tls_ca_file(str(payload.get("tls_ca_file") or "")) if has_ca else ""
    raw_caps = payload.get("capabilities")
    if raw_caps is None:
        caps: list[str] = []
    elif isinstance(raw_caps, list):
        caps = sorted({str(c).strip()[:60] for c in raw_caps if str(c).strip()})
    else:
        raise ValueError("capabilities must be a list of strings.")
    notes = str(payload.get("notes") or "").strip()[:1000]
    ts = _iso_utc()

    with wb.transaction() as db:
        ensure_schema(db)
        existing = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (host_id,)).fetchone()
        if existing:
            if int(existing["builtin"] or 0) == 1 and endpoint_url:
                raise ValueError("Built-in local host cannot be reassigned to a remote endpoint_url.")
            eff_fp = tls_fp if has_fp else str(existing["tls_fingerprint_sha256"] or "")
            eff_ca = tls_ca if has_ca else str(existing["tls_ca_file"] or "")
            eff_qstate = req_qstate if has_qstate else str(existing["qualification_state"] or "unqualified")
            if eff_qstate not in VALID_HOST_QUALIFICATION_STATES:
                eff_qstate = "unqualified"
            db.execute(
                """UPDATE farm_hosts
                      SET name = ?, platform = ?, endpoint_url = ?, status = ?,
                          qualification_state = ?, tls_fingerprint_sha256 = ?, tls_ca_file = ?,
                          capabilities_json = ?, notes = ?, updated_at = ?
                    WHERE id = ?""",
                (name, platform, endpoint_url, status, eff_qstate, eff_fp, eff_ca, _canonical_json(caps), notes, ts, host_id),
            )
            created = False
        else:
            init_qstate = req_qstate if has_qstate else "unqualified"
            db.execute(
                """INSERT INTO farm_hosts
                   (id, name, platform, endpoint_url, status, qualification_state, qualification_json,
                    tls_fingerprint_sha256, tls_ca_file, last_heartbeat_at,
                    capabilities_json, notes, builtin, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, '{}', ?, ?, '', ?, ?, 0, ?, ?)""",
                (host_id, name, platform, endpoint_url, status, init_qstate, tls_fp, tls_ca, _canonical_json(caps), notes, ts, ts),
            )
            created = True
        row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (host_id,)).fetchone()
    return _row_to_host(row), created


def probe_host(host_id: str, *, timeout_s: float = 3.0) -> dict[str, Any]:
    """Probe a registered host's live health and capabilities honestly (never fabricates online status)."""
    hid = str(host_id or "").strip()
    if not hid:
        raise ValueError("host_id is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone()
    if not row:
        raise LookupError(f"Host '{hid}' was not found.")
    host = _row_to_host(row)
    ts = _iso_utc()
    if hid == "local" or not host.get("endpoint_url"):
        from puma_canvas.remote_node import probe_host_capabilities
        caps_obj = probe_host_capabilities(platform_target=host.get("platform") or "windows")
        status = "online" if hid == "local" else "offline"
        caps_list = sorted(set(host.get("capabilities") or []) | set(caps_obj.get("capabilities") or [])) if hid == "local" else list(host.get("capabilities") or [])
        if hid == "local":
            with wb.transaction() as db:
                db.execute(
                    "UPDATE farm_hosts SET status = ?, last_heartbeat_at = ?, capabilities_json = ?, updated_at = ? WHERE id = ?",
                    (status, ts, _canonical_json(caps_list), ts, hid),
                )
                row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone()
            host = _row_to_host(row)
        return {
            "host": host,
            "reachable": hid == "local",
            "health": None,
            "capabilities": caps_obj if hid == "local" else None,
            "error": "" if hid == "local" else "No endpoint_url configured for remote host.",
            "probed_at_utc": ts,
        }
    from puma_canvas.remote_client import (
        RemoteNodeClient,
        resolve_node_token,
        validate_remote_endpoint_url,
    )
    from puma_canvas.remote_node import SUPPORTED_CONTRACTS
    validated_url = validate_remote_endpoint_url(host["endpoint_url"], allow_empty=False)
    client = RemoteNodeClient(
        validated_url,
        token=resolve_node_token(hid),
        timeout_s=timeout_s,
        tls_ca_file=host.get("tls_ca_file") or None,
        tls_fingerprint_sha256=host.get("tls_fingerprint_sha256") or "",
    )
    health_obj = None
    caps_obj = None
    err_msg = ""
    reachable = False
    try:
        health_obj = client.health()
        if not isinstance(health_obj, dict) or health_obj.get("contract") not in SUPPORTED_CONTRACTS:
            raise RuntimeError(
                f"Host '{hid}' responded with incompatible contract: {health_obj.get('contract')!r}."
            )
        if str(health_obj.get("node_id") or "") != hid:
            raise RuntimeError(
                f"Host identity mismatch: expected node_id {hid!r}, got {health_obj.get('node_id')!r}."
            )
        reachable = True
        try:
            caps_obj = client.capabilities()
        except Exception as cap_exc:
            err_msg = f"Health OK, capability probe failed: {cap_exc}"
    except Exception as exc:
        err_msg = str(exc)
    new_status = "online" if reachable else "offline"
    cur_qstate = str(host.get("qualification_state") or "unqualified")
    if not reachable:
        new_qstate = "offline"
    elif cur_qstate in {"qualified", "degraded", "blocked", "busy"}:
        new_qstate = cur_qstate
    else:
        new_qstate = "unqualified"
    new_hb = ts if reachable else str(host.get("last_heartbeat_at") or "")
    new_caps = list(host.get("capabilities") or [])
    if isinstance(caps_obj, dict) and isinstance(caps_obj.get("capabilities"), list):
        new_caps = sorted({str(c).strip()[:60] for c in caps_obj["capabilities"] if str(c).strip()})
    with wb.transaction() as db:
        db.execute(
            """UPDATE farm_hosts
                  SET status = ?, qualification_state = ?, last_heartbeat_at = ?,
                      capabilities_json = ?, updated_at = ?
                WHERE id = ?""",
            (new_status, new_qstate, new_hb, _canonical_json(new_caps), ts, hid),
        )
        row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone()
    return {
        "host": _row_to_host(row),
        "reachable": reachable,
        "health": health_obj,
        "capabilities": caps_obj,
        "error": err_msg,
        "probed_at_utc": ts,
    }


def _reconcile_packet_qualification(packet: dict[str, Any]) -> tuple[str, list[str]]:
    """Verify a node-reported qualification packet on the controller (never trust 'qualified' blindly)."""
    from puma_canvas.remote_node import compute_qualification_state

    if not isinstance(packet, dict):
        return "blocked", ["Qualification packet missing or invalid."]
    raw_state = str(packet.get("qualification_state") or "unqualified").strip().lower()
    constraints = [str(c) for c in (packet.get("constraints") or []) if str(c).strip()]
    checks = packet.get("checks")
    if isinstance(checks, list) and checks:
        computed_state, computed_constraints = compute_qualification_state({
            "overall_status": packet.get("overall_doctor_status") or "unknown",
            "checks": checks,
            "summary": packet.get("doctor_summary") or {},
        })
        if computed_state != "qualified" and raw_state == "qualified":
            constraints.extend(computed_constraints)
            return computed_state, sorted(set(constraints))
        raw_state = computed_state
        constraints.extend(computed_constraints)
    if packet.get("puma_version_matches_pin") is False and raw_state == "qualified":
        constraints.append("Installed pumapy version does not match pinned version.")
        return "blocked", sorted(set(constraints))
    if raw_state not in VALID_HOST_QUALIFICATION_STATES:
        return "unqualified", sorted(set(constraints + [f"Unknown qualification_state: {raw_state!r}."]))
    return raw_state, sorted(set(constraints))


def _build_host_readiness_from_row(host: dict[str, Any]) -> dict[str, Any]:
    qual = host.get("qualification") if isinstance(host.get("qualification"), dict) else {}
    doc_readiness = qual.get("readiness") if isinstance(qual.get("readiness"), dict) else {}
    status = str(host.get("status") or "planned")
    qstate = str(host.get("qualification_state") or "unqualified")
    last_hb = str(host.get("last_heartbeat_at") or "")
    has_qual = bool(qual)

    def _pillar(name: str, default_summary: str) -> dict[str, Any]:
        raw = doc_readiness.get(name)
        if isinstance(raw, dict):
            p_status = str(raw.get("status") or "unknown").strip().lower()
            p_blocks = sorted({str(x) for x in (raw.get("blocking_checks") or []) if str(x).strip()})
            p_summary = str(raw.get("summary") or default_summary)
            return {"status": p_status, "blocking_checks": p_blocks, "summary": p_summary}
        return {"status": "not_tested", "blocking_checks": [], "summary": default_summary}

    app_avail = _pillar("application_available", "Application availability has not been qualified yet.")
    node_ready = _pillar("node_readiness", "Node readiness has not been qualified yet.")
    dev_detect = _pillar("device_detection", "Device detection has not been qualified yet.")
    mission_compat = _pillar("mission_compatibility", "Mission compatibility has not been qualified yet.")

    if status == "online":
        if qstate == "busy":
            session_health = {
                "status": "warning",
                "blocking_checks": [],
                "summary": "Host is online and currently busy with active work or leases.",
            }
        elif last_hb:
            session_health = {
                "status": "passed",
                "blocking_checks": [],
                "summary": f"Host is online with recorded heartbeat at {last_hb}.",
            }
        else:
            session_health = {
                "status": "not_tested",
                "blocking_checks": [],
                "summary": "Host is marked online without a recorded heartbeat timestamp.",
            }
    elif status == "offline":
        session_health = {
            "status": "failed",
            "blocking_checks": ["host_offline"],
            "summary": "Host is offline or unreachable.",
        }
        if not has_qual:
            node_ready = {
                "status": "failed",
                "blocking_checks": ["host_offline"],
                "summary": "Node is offline and cannot be probed.",
            }
    else:
        session_health = {
            "status": "not_tested",
            "blocking_checks": [],
            "summary": "Host has not been probed yet.",
        }

    if qual.get("puma_version_matches_pin") is False:
        mc_blocks = sorted(set(mission_compat["blocking_checks"] + ["pumapy_version_mismatch"]))
        mission_compat = {
            "status": "blocked",
            "blocking_checks": mc_blocks,
            "summary": "Installed pumapy version does not match pinned 7.1.0.",
        }

    if status == "offline" and node_ready["status"] == "passed":
        node_ready = {
            "status": "failed",
            "blocking_checks": sorted(set(node_ready["blocking_checks"] + ["host_offline"])),
            "summary": "Last qualification passed, but host is currently offline.",
        }

    pillars = {
        "application_available": app_avail,
        "node_readiness": node_ready,
        "device_detection": dev_detect,
        "session_health": session_health,
        "mission_compatibility": mission_compat,
    }
    blocking_issues: list[str] = []
    for pname, pval in pillars.items():
        for b in pval.get("blocking_checks") or []:
            blocking_issues.append(str(b))
        if pval["status"] in _HOST_NON_PASSING_BLOCKING:
            blocking_issues.append(f"pillar:{pname}:{pval['status']}")
    if status != "online":
        blocking_issues.append("host_offline")
    if qstate != "qualified":
        blocking_issues.append(f"qualification_state:{qstate}")
    blocking_sorted = sorted(set(blocking_issues))
    all_passed = all(p["status"] == "passed" for p in pillars.values())
    overall_qualified = (
        status == "online"
        and qstate == "qualified"
        and all_passed
        and not blocking_sorted
    )
    return {
        "host_id": host["id"],
        "status": status,
        "qualification_state": qstate,
        "overall_qualified": overall_qualified,
        "blocking_issues": blocking_sorted,
        "pillars": pillars,
        "last_heartbeat_at": last_hb,
        "tls_pinned": bool(host.get("tls_fingerprint_sha256")),
        "qualified_at_utc": str(qual.get("qualified_at_utc") or ""),
        "constraints": list(qual.get("constraints") or []),
    }


def get_host_readiness(host_id: str) -> dict[str, Any]:
    """Return the five independent readiness dimensions for a registered host."""
    hid = str(host_id or "").strip()
    if not hid:
        raise ValueError("host_id is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone()
    if not row:
        raise LookupError(f"Host '{hid}' was not found.")
    return _build_host_readiness_from_row(_row_to_host(row))


def qualify_host(
    host_id: str,
    *,
    timeout_s: float = 10.0,
    platform_filter: str = "",
) -> dict[str, Any]:
    """Run live qualification against a local or remote host and persist honest lifecycle state."""
    hid = str(host_id or "").strip()
    if not hid:
        raise ValueError("host_id is required.")
    pf = str(platform_filter or "").strip().lower()
    if pf and pf not in {"all", "android", "ios"}:
        raise ValueError(f"Unsupported platform_filter {platform_filter!r}; expected all, android, or ios.")
    eff_timeout = max(1.0, min(60.0, float(timeout_s)))

    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone()
        if not row:
            raise LookupError(f"Host '{hid}' was not found.")
        host_preview = _row_to_host(row)
    validated_remote_url = ""
    if hid != "local" and str(host_preview.get("endpoint_url") or "").strip():
        from puma_canvas.remote_client import validate_remote_endpoint_url
        validated_remote_url = validate_remote_endpoint_url(host_preview["endpoint_url"], allow_empty=False)
    with wb.transaction() as db:
        ts_start = _iso_utc()
        db.execute(
            "UPDATE farm_hosts SET qualification_state = 'qualifying', updated_at = ? WHERE id = ?",
            (ts_start, hid),
        )
        host = _row_to_host(db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone())

    ts = _iso_utc()
    err_msg = ""
    packet: dict[str, Any] = {}
    new_status = str(host.get("status") or "offline")
    new_qstate = "unqualified"
    new_hb = str(host.get("last_heartbeat_at") or "")
    new_caps = list(host.get("capabilities") or [])

    if hid == "local":
        from puma_canvas import doctor as _doctor
        from puma_canvas.remote_node import (
            CONTRACT_VERSION,
            SUPPORTED_CONTRACTS,
            compute_qualification_state,
            probe_host_capabilities,
        )

        eff_pf = pf or "all"
        caps_obj = probe_host_capabilities(platform_target=eff_pf if eff_pf in {"android", "ios"} else "ios")
        try:
            doc_report = _doctor.run_full_doctor(host_id="local", platform_filter=eff_pf, data_dir=wb.DATA)
            qstate, constraints = compute_qualification_state(doc_report)
        except Exception as exc:
            doc_report = {}
            qstate = "blocked"
            constraints = [f"Doctor failed on local host: {type(exc).__name__}: {exc}"]
            err_msg = constraints[0]
        if not caps_obj.get("pumapy_version_matches_pin"):
            constraints.append(
                f"Installed pumapy version {caps_obj.get('pumapy_version') or 'missing'} does not match pinned 7.1.0."
            )
            if qstate == "qualified":
                qstate = "blocked"
        checks_slim = [
            {
                "id": str(c.get("id") or ""),
                "domain": str(c.get("domain") or ""),
                "status": str(c.get("status") or ""),
                "blocking": bool(c.get("blocking")),
                "severity": str(c.get("severity") or ""),
            }
            for c in (doc_report.get("checks") or [])
            if isinstance(c, dict)
        ]
        packet = {
            "contract": CONTRACT_VERSION,
            "supported_contracts": list(SUPPORTED_CONTRACTS),
            "node_id": "local",
            "platform_filter": eff_pf,
            "qualification_state": qstate,
            "overall_doctor_status": str(doc_report.get("overall_status") or "unknown"),
            "physical_transport_qualified": bool(doc_report.get("physical_transport_qualified", False)),
            "runtime_identity": doc_report.get("runtime_metadata") or {},
            "puma_version": str(caps_obj.get("pumapy_version") or ""),
            "puma_version_matches_pin": bool(caps_obj.get("pumapy_version_matches_pin")),
            "constraints": sorted(set(constraints)),
            "doctor_summary": doc_report.get("summary") or {},
            "readiness": doc_report.get("readiness") or {},
            "checks": checks_slim,
            "qualified_at_utc": ts,
        }
        new_status = "online"
        new_qstate = qstate
        new_hb = ts
        new_caps = sorted(set(new_caps) | set(caps_obj.get("capabilities") or []))
    elif not host.get("endpoint_url"):
        err_msg = "No endpoint_url configured for remote host."
        new_status = "offline"
        new_qstate = "blocked"
        packet = {
            "node_id": hid,
            "qualification_state": "blocked",
            "constraints": [err_msg],
            "readiness": {},
            "checks": [],
            "qualified_at_utc": ts,
        }
    else:
        from puma_canvas.remote_client import RemoteNodeClient, resolve_node_token
        from puma_canvas.remote_node import SUPPORTED_CONTRACTS

        client = RemoteNodeClient(
            validated_remote_url or host["endpoint_url"],
            token=resolve_node_token(hid),
            timeout_s=eff_timeout,
            tls_ca_file=host.get("tls_ca_file") or None,
            tls_fingerprint_sha256=host.get("tls_fingerprint_sha256") or "",
        )
        try:
            health_obj = client.health()
            if not isinstance(health_obj, dict) or health_obj.get("contract") not in SUPPORTED_CONTRACTS:
                raise RuntimeError(
                    f"Host '{hid}' responded with incompatible contract: {health_obj.get('contract')!r}."
                )
            if str(health_obj.get("node_id") or "") != hid:
                raise RuntimeError(
                    f"Host identity mismatch: expected node_id {hid!r}, got {health_obj.get('node_id')!r}."
                )
            new_status = "online"
            new_hb = ts
            try:
                raw_packet = client.qualify(platform_filter=pf)
                qstate, constraints = _reconcile_packet_qualification(raw_packet)
                packet = dict(raw_packet)
                packet["qualification_state"] = qstate
                packet["constraints"] = constraints
                packet.setdefault("qualified_at_utc", ts)
                new_qstate = qstate
            except RuntimeError as q_exc:
                msg = str(q_exc)
                if any(tok in msg for tok in ("HTTP 404", "HTTP 405", "HTTP 501")):
                    new_qstate = "unqualified"
                    err_msg = "Remote node uses legacy contract without /qualify support."
                    packet = {
                        "node_id": hid,
                        "contract": str(health_obj.get("contract") or ""),
                        "qualification_state": "unqualified",
                        "constraints": [err_msg],
                        "readiness": {},
                        "checks": [],
                        "qualified_at_utc": ts,
                    }
                else:
                    new_qstate = "blocked"
                    err_msg = msg
                    packet = {
                        "node_id": hid,
                        "qualification_state": "blocked",
                        "constraints": [err_msg],
                        "readiness": {},
                        "checks": [],
                        "qualified_at_utc": ts,
                    }
        except Exception as exc:
            err_msg = str(exc)
            new_status = "offline"
            new_qstate = "offline"
            packet = {
                "node_id": hid,
                "qualification_state": "offline",
                "constraints": [err_msg],
                "readiness": {},
                "checks": [],
                "qualified_at_utc": ts,
            }

    with wb.transaction() as db:
        db.execute(
            """UPDATE farm_hosts
                  SET status = ?, qualification_state = ?, qualification_json = ?,
                      last_heartbeat_at = ?, capabilities_json = ?, updated_at = ?
                WHERE id = ?""",
            (
                new_status,
                new_qstate,
                _canonical_json(packet),
                new_hb,
                _canonical_json(new_caps),
                ts,
                hid,
            ),
        )
        updated_row = db.execute("SELECT * FROM farm_hosts WHERE id = ?", (hid,)).fetchone()
    updated_host = _row_to_host(updated_row)
    return {
        "host": updated_host,
        "qualification": packet,
        "readiness": _build_host_readiness_from_row(updated_host),
        "qualified_at_utc": ts,
        "error": err_msg,
    }


def list_farm_timezones() -> dict[str, Any]:
    """Return offline-safe IANA timezone list using ``puma_canvas.timezones``."""
    fallback = [
        {"id": "Europe/London", "label": "Europe/London (UK — GMT/BST)", "group": "Common"},
        {"id": "UTC", "label": "UTC (Coordinated Universal Time)", "group": "Common"},
    ]
    default_tz = "Europe/London"
    source = "offline_fallback"
    items: list[dict[str, str]]
    try:
        from puma_canvas import timezones as canvas_tz

        default_tz = str(getattr(canvas_tz, "DEFAULT_TIMEZONE", "Europe/London") or "Europe/London")
        loaded = list(canvas_tz.list_timezones() or [])
        if loaded:
            items = loaded
            source = "puma_canvas.timezones"
        else:
            items = fallback
    except Exception:
        items = fallback
    return {
        "default": default_tz,
        "source": source,
        "count": len(items),
        "timezones": items,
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
    op_counts = {
        state: sum(1 for d in active_rows if str(d.get("operational_state") or "available") == state)
        for state in VALID_OPERATIONAL_STATES
    }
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
        "operational_states": op_counts,
        "operational_available": op_counts["available"],
        "quarantined": op_counts["quarantined"],
        "maintenance": op_counts["maintenance"],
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
