"""Shared version policy contract and SQLite persistence for PUMA Canvas.

Pure stdlib top-level imports. Defines ``canvas.version-decision/1`` so
preflight validation, authorisation, runtime enforcement, result recording,
and UI agree on exact version comparison semantics, bundled iOS derivation
rules, staleness/conflict handling, and device-scoped remembered exceptions.

Security & privacy:
- Never stores raw device serials or UDIDs in ``device_version_observations``
  or ``local_version_exceptions`` (SHA-256 hashes only).
- Never applies iOS OS-version fallback to third-party (``User``) apps such
  as ``ios_whatsapp`` or ``ios_telegram``.
- Never relaxes strict/pinned bench profiles or unrelated blockers.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

SCHEMA_VERSION = "canvas.version-decision/1"

STATUS_EXACT_MATCH = "exact_match"
STATUS_KNOWN_MISMATCH = "known_mismatch"
STATUS_UNKNOWN = "unknown"
STATUS_STALE = "stale"
STATUS_CONFLICTING = "conflicting"

DEFAULT_OBSERVATION_STALE_HOURS = 24.0
DEFAULT_EXCEPTION_TTL_DAYS = 30

# Verified against staged pumapy==7.1.0 READMEs ("<App> is part of iOS, so its
# version is the iOS version.") and bundle ID constants in puma/apps/ios/*.
BUNDLED_IOS_APPS: dict[str, str] = {
    "ios_safari": "com.apple.mobilesafari",
    "ios_apple_maps": "com.apple.Maps",
    "ios_calendar": "com.apple.mobilecal",
    "ios_contacts": "com.apple.MobileAddressBook",
    "ios_messages": "com.apple.MobileSMS",
    "ios_reminders": "com.apple.reminders",
    "ios_settings": "com.apple.Preferences",
    "ios_app_store": "com.apple.AppStore",
}

_BUNDLED_IOS_BUNDLE_IDS: frozenset[str] = frozenset(BUNDLED_IOS_APPS.values())

# Third-party ("User") iOS apps: NEVER derive their version from iOS os_version.
THIRD_PARTY_IOS_APPS: frozenset[str] = frozenset({"ios_whatsapp", "ios_telegram"})
_THIRD_PARTY_IOS_BUNDLE_IDS: frozenset[str] = frozenset({
    "net.whatsapp.WhatsApp",
    "ph.telegra.Telegraph",
})

_GENERIC_SERIALS_FOLDED: frozenset[str] = frozenset({
    "",
    "unknown",
    "none",
    "null",
    "emulator",
    "0123456789abcdef",
    "0000000000000000",
})
_HEX40_RE = re.compile(r"^[a-f0-9]{40}$")
_HEX64_RE = re.compile(r"^[a-f0-9]{64}$")
_ENDPOINT_SERIAL_RE = re.compile(r"^(?:\[[^\]]+\]|[^:\s]+):\d+$")
_UNTRUSTED_SOURCES: frozenset[str] = frozenset({"", "unavailable", "unknown", "none"})
_UNTRUSTED_VERSIONS_FOLDED: frozenset[str] = frozenset({"", "unknown", "unavailable", "none", "null"})
_CONTROL_KINDS: frozenset[str] = frozenset({"group", "loop", "condition", "parallel", "manual_checkpoint"})

_VERSION_POLICY_SCHEMA = """
CREATE TABLE IF NOT EXISTS device_version_observations (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  epoch_id TEXT NOT NULL DEFAULT '',
  hardware_serial_sha256 TEXT NOT NULL DEFAULT '',
  platform TEXT NOT NULL,
  host_os TEXT NOT NULL DEFAULT '',
  app_id TEXT NOT NULL,
  package_name TEXT NOT NULL,
  observed_version TEXT NOT NULL,
  observed_build TEXT NOT NULL DEFAULT '',
  observation_source TEXT NOT NULL,
  observation_label TEXT NOT NULL DEFAULT '',
  is_os_derived INTEGER NOT NULL DEFAULT 0,
  observed_at TEXT NOT NULL,
  run_id TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dev_ver_obs_lookup
  ON device_version_observations(device_id, app_id, observed_at DESC);

CREATE TABLE IF NOT EXISTS local_version_exceptions (
  id TEXT PRIMARY KEY,
  profile_scope TEXT NOT NULL,
  config_digest TEXT NOT NULL,
  device_id TEXT NOT NULL,
  epoch_id TEXT NOT NULL DEFAULT '',
  hardware_serial_sha256 TEXT NOT NULL,
  endpoint_sha256 TEXT NOT NULL,
  host_os TEXT NOT NULL,
  platform TEXT NOT NULL,
  app_id TEXT NOT NULL,
  package_name TEXT NOT NULL,
  integration_commit TEXT NOT NULL,
  pinned_version TEXT NOT NULL,
  observed_version TEXT NOT NULL,
  observed_build TEXT NOT NULL DEFAULT '',
  observation_source TEXT NOT NULL,
  os_version TEXT NOT NULL DEFAULT '',
  action_scope_json TEXT NOT NULL,
  scope_summary TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked_at TEXT NOT NULL DEFAULT '',
  revoked_reason TEXT NOT NULL DEFAULT '',
  last_used_at TEXT NOT NULL DEFAULT '',
  strict_policy_snapshot TEXT NOT NULL DEFAULT 'normal'
);
CREATE INDEX IF NOT EXISTS idx_local_ver_exc_lookup
  ON local_version_exceptions(config_digest, revoked_at);
"""


def _utc_now(now_dt: datetime | None = None) -> datetime:
    if now_dt is None:
        return datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        return now_dt.replace(tzinfo=timezone.utc)
    return now_dt.astimezone(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    return _utc_now(dt).isoformat(timespec="milliseconds")


def _parse_iso_utc(raw: Any) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _sha256_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _normalize_sha256(value: Any) -> str:
    text = str(value or "").strip().lower()
    return text if _HEX64_RE.fullmatch(text) else ""


def _is_generic_serial(value: str) -> bool:
    return value.strip().casefold() in _GENERIC_SERIALS_FOLDED


def is_non_hardware_serial(value: Any) -> bool:
    """Return True for blank, generic, emulator, or network endpoint serials."""
    text = str(value or "").strip()
    folded = text.casefold()
    if not text or folded in _GENERIC_SERIALS_FOLDED:
        return True
    if _ENDPOINT_SERIAL_RE.fullmatch(text):
        return True
    if folded.startswith("emulator-") or "_adb-tls-connect" in folded:
        return True
    return False


def _extract_hardware_serial_sha256(device: Mapping[str, Any]) -> str:
    existing = _normalize_sha256(device.get("hardware_serial_sha256"))
    if existing:
        return existing
    raw_hw = str(device.get("hardware_serial") or "").strip()
    if raw_hw and not is_non_hardware_serial(raw_hw):
        return _sha256_text(raw_hw)
    raw_serial = str(device.get("serial") or "").strip()
    if raw_serial and not is_non_hardware_serial(raw_serial):
        return _sha256_text(raw_serial)
    return ""


def _extract_endpoint_sha256(device: Mapping[str, Any]) -> str:
    existing = _normalize_sha256(device.get("endpoint_sha256"))
    if existing:
        return existing
    raw_ep = str(device.get("serial") or device.get("endpoint") or "").strip()
    if raw_ep and not _is_generic_serial(raw_ep):
        return _sha256_text(raw_ep)
    return ""


def _is_trustworthy_source(source: str) -> bool:
    clean = str(source or "").strip()
    if clean.casefold() in _UNTRUSTED_SOURCES:
        return False
    if clean.casefold().startswith("error:"):
        return False
    return True


def _is_trustworthy_version(version: str) -> bool:
    return str(version or "").strip().casefold() not in _UNTRUSTED_VERSIONS_FOLDED


def ensure_schema(db: sqlite3.Connection) -> None:
    """Create additive version-observation and local-exception tables if absent."""
    db.executescript(_VERSION_POLICY_SCHEMA)


def compare_versions(observed: str, pinned: str) -> str:
    """Exact string equality check preserving patch-level differences."""
    obs = str(observed or "").strip()
    pin = str(pinned or "").strip()
    if not obs or not pin or not _is_trustworthy_version(obs):
        return STATUS_UNKNOWN
    return STATUS_EXACT_MATCH if obs == pin else STATUS_KNOWN_MISMATCH


def is_bundled_ios_app(app_id: str = "", package_name: str = "") -> bool:
    """Return True only for Apple bundled System apps verified in pumapy 7.1.0."""
    aid = str(app_id or "").strip()
    pkg = str(package_name or "").strip()
    if aid in THIRD_PARTY_IOS_APPS or pkg in _THIRD_PARTY_IOS_BUNDLE_IDS:
        return False
    if aid and aid in BUNDLED_IOS_APPS:
        return True
    if pkg and pkg in _BUNDLED_IOS_BUNDLE_IDS:
        return True
    return False


def build_observation_label(
    *,
    platform: str,
    app_id: str,
    app_name: str,
    observed_version: str,
    observed_build: str = "",
    observation_source: str = "",
    is_os_derived: bool = False,
) -> str:
    """Build plain-English provenance label distinguishing OS-derived readings."""
    display = str(app_name or app_id or "app").strip()
    ver = str(observed_version or "").strip()
    build = str(observed_build or "").strip()
    if not _is_trustworthy_version(ver):
        return f"No trusted version reading for {display}"
    plat = str(platform or "").strip().lower()
    src = str(observation_source or "").strip()
    if plat == "ios" and (is_os_derived or src == "ios_os_derived_bundled_app"):
        return f"iOS {ver} reported for {display} (OS-derived; {display} is bundled with iOS)"
    return f"{display} {ver}" + (f" ({build})" if build else "")


def record_version_observation(
    db: sqlite3.Connection,
    *,
    device_id: str,
    platform: str,
    app_id: str,
    package_name: str,
    observed_version: str,
    observation_source: str,
    epoch_id: str = "",
    hardware_serial: str = "",
    hardware_serial_sha256: str = "",
    host_os: str = "",
    observed_build: str = "",
    observation_label: str = "",
    app_name: str = "",
    is_os_derived: bool = False,
    observed_at: str = "",
    run_id: str = "",
    created_at: str = "",
) -> dict[str, Any] | None:
    """Persist a single non-empty trustworthy version reading without raw serials."""
    did = str(device_id or "").strip()
    aid = str(app_id or "").strip()
    pkg = str(package_name or "").strip()
    plat = str(platform or "").strip().lower()
    ver = str(observed_version or "").strip()
    build = str(observed_build or "").strip()
    src = str(observation_source or "").strip()
    if not did or not aid or not plat or not _is_trustworthy_version(ver) or not _is_trustworthy_source(src):
        return None
    derived = bool(is_os_derived or src == "ios_os_derived_bundled_app")
    if plat == "ios" and derived and not is_bundled_ios_app(aid, pkg):
        return None
    hw_sha = _normalize_sha256(hardware_serial_sha256)
    if not hw_sha:
        raw_hw = str(hardware_serial or "").strip()
        if raw_hw and not _is_generic_serial(raw_hw):
            hw_sha = _sha256_text(raw_hw)
    now_iso = _iso_utc()
    obs_ts = str(observed_at or "").strip() or now_iso
    crt_ts = str(created_at or "").strip() or now_iso
    label = str(observation_label or "").strip() or build_observation_label(
        platform=plat,
        app_id=aid,
        app_name=app_name or aid,
        observed_version=ver,
        observed_build=build,
        observation_source=src,
        is_os_derived=derived,
    )
    obs_id = f"vo-{uuid.uuid4().hex[:16]}"
    db.execute(
        """INSERT INTO device_version_observations (
             id, device_id, epoch_id, hardware_serial_sha256, platform, host_os,
             app_id, package_name, observed_version, observed_build,
             observation_source, observation_label, is_os_derived,
             observed_at, run_id, created_at
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            obs_id,
            did,
            str(epoch_id or "").strip(),
            hw_sha,
            plat,
            str(host_os or "").strip(),
            aid,
            pkg,
            ver,
            build,
            src,
            label,
            1 if derived else 0,
            obs_ts,
            str(run_id or "").strip(),
            crt_ts,
        ),
    )
    return {
        "id": obs_id,
        "device_id": did,
        "epoch_id": str(epoch_id or "").strip(),
        "hardware_serial_sha256": hw_sha,
        "platform": plat,
        "host_os": str(host_os or "").strip(),
        "app_id": aid,
        "package_name": pkg,
        "observed_version": ver,
        "observed_build": build,
        "observation_source": src,
        "observation_label": label,
        "is_os_derived": derived,
        "observed_at": obs_ts,
        "run_id": str(run_id or "").strip(),
        "created_at": crt_ts,
    }


def get_latest_observations(
    db: sqlite3.Connection,
    device_id: str,
    app_id: str,
    package_name: str = "",
) -> list[dict[str, Any]]:
    """Return latest stored observations for (device_id, app_id/package_name)."""
    did = str(device_id or "").strip()
    aid = str(app_id or "").strip()
    pkg = str(package_name or "").strip()
    if not did or (not aid and not pkg):
        return []
    if pkg:
        rows = db.execute(
            """SELECT id, device_id, epoch_id, hardware_serial_sha256, platform, host_os,
                      app_id, package_name, observed_version, observed_build,
                      observation_source, observation_label, is_os_derived,
                      observed_at, run_id, created_at
               FROM device_version_observations
               WHERE device_id = ? AND (app_id = ? OR package_name = ?)
               ORDER BY observed_at DESC, created_at DESC, rowid DESC
               LIMIT 32""",
            (did, aid, pkg),
        ).fetchall()
    else:
        rows = db.execute(
            """SELECT id, device_id, epoch_id, hardware_serial_sha256, platform, host_os,
                      app_id, package_name, observed_version, observed_build,
                      observation_source, observation_label, is_os_derived,
                      observed_at, run_id, created_at
               FROM device_version_observations
               WHERE device_id = ? AND app_id = ?
               ORDER BY observed_at DESC, created_at DESC, rowid DESC
               LIMIT 32""",
            (did, aid),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["is_os_derived"] = bool(item.get("is_os_derived"))
        out.append(item)
    return out


def _normalize_action_ids(action_ids: Iterable[str] | None) -> list[str]:
    return sorted({str(a).strip() for a in (action_ids or ()) if str(a).strip()})


def compute_exception_config_digest(
    *,
    profile_scope: str,
    host_os: str,
    platform: str,
    hardware_serial_sha256: str,
    endpoint_sha256: str,
    epoch_id: str,
    app_id: str,
    package_name: str,
    integration_commit: str,
    pinned_version: str,
    observed_version: str,
    observed_build: str,
    observation_source: str,
    os_version: str,
    action_ids: Iterable[str],
) -> str:
    """Compute canonical SHA-256 binding a remembered exception to exact context."""
    payload = {
        "schema_version": SCHEMA_VERSION,
        "profile_scope": str(profile_scope or "").strip(),
        "host_os": str(host_os or "").strip().lower(),
        "platform": str(platform or "").strip().lower(),
        "hardware_serial_sha256": str(hardware_serial_sha256 or "").strip().lower(),
        "endpoint_sha256": str(endpoint_sha256 or "").strip().lower(),
        "epoch_id": str(epoch_id or "").strip(),
        "app_id": str(app_id or "").strip(),
        "package_name": str(package_name or "").strip(),
        "integration_commit": str(integration_commit or "").strip().lower(),
        "pinned_version": str(pinned_version or "").strip(),
        "observed_version": str(observed_version or "").strip(),
        "observed_build": str(observed_build or "").strip(),
        "observation_source": str(observation_source or "").strip(),
        "os_version": str(os_version or "").strip(),
        "action_ids": _normalize_action_ids(action_ids),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _is_stale_timestamp(obs_dt: datetime | None, now: datetime, stale_after_hours: float) -> bool:
    if obs_dt is None:
        return True
    age = now - obs_dt
    return age > timedelta(hours=float(stale_after_hours))


def _exception_row_to_dict(row: Mapping[str, Any], *, now: datetime) -> dict[str, Any]:
    raw_scope = row.get("action_scope_json") or "[]"
    try:
        parsed_actions = _normalize_action_ids(json.loads(raw_scope))
    except (ValueError, TypeError):
        parsed_actions = []
    revoked_at = str(row.get("revoked_at") or "").strip()
    expires_at = str(row.get("expires_at") or "").strip()
    exp_dt = _parse_iso_utc(expires_at)
    is_expired = exp_dt is None or exp_dt <= now
    is_revoked = bool(revoked_at)
    return {
        "id": str(row.get("id") or ""),
        "profile_scope": str(row.get("profile_scope") or ""),
        "config_digest": str(row.get("config_digest") or ""),
        "device_id": str(row.get("device_id") or ""),
        "epoch_id": str(row.get("epoch_id") or ""),
        "hardware_serial_sha256": str(row.get("hardware_serial_sha256") or ""),
        "endpoint_sha256": str(row.get("endpoint_sha256") or ""),
        "host_os": str(row.get("host_os") or ""),
        "platform": str(row.get("platform") or ""),
        "app_id": str(row.get("app_id") or ""),
        "package_name": str(row.get("package_name") or ""),
        "integration_commit": str(row.get("integration_commit") or ""),
        "pinned_version": str(row.get("pinned_version") or ""),
        "observed_version": str(row.get("observed_version") or ""),
        "observed_build": str(row.get("observed_build") or ""),
        "observation_source": str(row.get("observation_source") or ""),
        "os_version": str(row.get("os_version") or ""),
        "action_ids": parsed_actions,
        "scope_summary": str(row.get("scope_summary") or ""),
        "created_at": str(row.get("created_at") or ""),
        "expires_at": expires_at,
        "revoked_at": revoked_at,
        "revoked_reason": str(row.get("revoked_reason") or ""),
        "last_used_at": str(row.get("last_used_at") or ""),
        "strict_policy_snapshot": str(row.get("strict_policy_snapshot") or "normal"),
        "is_expired": is_expired,
        "is_revoked": is_revoked,
        "active": bool(not is_expired and not is_revoked),
    }


def _exception_matches_decision(
    exc: Mapping[str, Any],
    *,
    profile_scope: str,
    host_os: str,
    platform: str,
    device_id: str,
    epoch_id: str,
    hardware_serial_sha256: str,
    endpoint_sha256: str,
    app_id: str,
    package_name: str,
    integration_commit: str,
    pinned_version: str,
    observed_version: str,
    observed_build: str,
    observation_source: str,
    os_version: str,
    action_id: str,
    now: datetime,
) -> bool:
    if exc.get("is_revoked") or exc.get("is_expired"):
        return False
    if str(exc.get("strict_policy_snapshot") or "normal").strip().lower() == "strict":
        return False
    exp_dt = _parse_iso_utc(exc.get("expires_at"))
    if exp_dt is None or exp_dt <= now:
        return False
    if (
        str(exc.get("profile_scope") or "") != str(profile_scope or "")
        or str(exc.get("device_id") or "") != str(device_id or "")
        or str(exc.get("epoch_id") or "") != str(epoch_id or "")
        or str(exc.get("hardware_serial_sha256") or "").lower() != str(hardware_serial_sha256 or "").lower()
        or str(exc.get("endpoint_sha256") or "").lower() != str(endpoint_sha256 or "").lower()
        or str(exc.get("host_os") or "").lower() != str(host_os or "").lower()
        or str(exc.get("platform") or "").lower() != str(platform or "").lower()
        or str(exc.get("app_id") or "") != str(app_id or "")
        or str(exc.get("package_name") or "") != str(package_name or "")
        or str(exc.get("integration_commit") or "").lower() != str(integration_commit or "").lower()
        or str(exc.get("pinned_version") or "") != str(pinned_version or "")
        or str(exc.get("observed_version") or "") != str(observed_version or "")
        or str(exc.get("observed_build") or "") != str(observed_build or "")
        or str(exc.get("observation_source") or "") != str(observation_source or "")
        or str(exc.get("os_version") or "") != str(os_version or "")
    ):
        return False
    if not hardware_serial_sha256 or not endpoint_sha256 or not epoch_id:
        return False
    scope_actions = _normalize_action_ids(exc.get("action_ids"))
    if not action_id or action_id not in scope_actions:
        return False
    expected_digest = compute_exception_config_digest(
        profile_scope=profile_scope,
        host_os=host_os,
        platform=platform,
        hardware_serial_sha256=hardware_serial_sha256,
        endpoint_sha256=endpoint_sha256,
        epoch_id=epoch_id,
        app_id=app_id,
        package_name=package_name,
        integration_commit=integration_commit,
        pinned_version=pinned_version,
        observed_version=observed_version,
        observed_build=observed_build,
        observation_source=observation_source,
        os_version=os_version,
        action_ids=scope_actions,
    )
    return str(exc.get("config_digest") or "").lower() == expected_digest


def evaluate_node_version_decision(
    *,
    app_def: Mapping[str, Any],
    device: Mapping[str, Any] | None,
    action_id: str,
    host_os: str,
    observations: Iterable[Mapping[str, Any]] = (),
    active_exception: Mapping[str, Any] | None = None,
    strict_profile: bool = False,
    unrelated_blockers: Iterable[str] = (),
    now_dt: datetime | None = None,
    stale_after_hours: float = DEFAULT_OBSERVATION_STALE_HOURS,
    profile_scope: str = "",
    one_time_approved: bool = False,
) -> dict[str, Any]:
    """Evaluate the canonical ``canvas.version-decision/1`` record for one action node."""
    now = _utc_now(now_dt)
    dev = dict(device or {})
    app = dict(app_def or {})

    app_id = str(app.get("id") or "").strip()
    app_name = str(app.get("name") or app_id or "app").strip()
    package_name = str(app.get("package") or "").strip()
    platform = str(app.get("platform") or dev.get("platform") or "").strip().lower()
    pinned_version = str(app.get("version") or "").strip()
    integration_commit = str(app.get("commit") or "").strip()
    is_bundle_backed = bool(app.get("bundle_path"))
    bundled_ios = platform == "ios" and is_bundled_ios_app(app_id, package_name)
    third_party_ios = platform == "ios" and not bundled_ios

    device_id = str(dev.get("id") or "").strip()
    device_alias = str(dev.get("alias") or device_id or "").strip()
    epoch_id = str(dev.get("active_epoch_id") or "").strip()
    hw_sha = _extract_hardware_serial_sha256(dev)
    ep_sha = _extract_endpoint_sha256(dev)
    os_version = str(dev.get("os_version") or dev.get("android") or "").strip()
    host_os_norm = str(host_os or "").strip().lower()
    clean_action = str(action_id or "").strip()
    blockers = [str(b).strip() for b in (unrelated_blockers or ()) if str(b).strip()]

    candidates_by_source: dict[str, dict[str, Any]] = {}

    def _consider(
        *,
        ver: str,
        build: str,
        source: str,
        is_os_derived: bool,
        observed_at: str,
    ) -> None:
        v = str(ver or "").strip()
        src = str(source or "").strip()
        if not _is_trustworthy_version(v) or not _is_trustworthy_source(src):
            return
        derived = bool(is_os_derived or src == "ios_os_derived_bundled_app")
        if third_party_ios and derived:
            return
        ts_str = str(observed_at or "").strip()
        obs_dt = _parse_iso_utc(ts_str)
        stale = _is_stale_timestamp(obs_dt, now, stale_after_hours)
        entry = {
            "version": v,
            "build": str(build or "").strip(),
            "source": src,
            "is_os_derived": derived,
            "observed_at": ts_str,
            "observed_dt": obs_dt,
            "is_stale": stale,
            "label": build_observation_label(
                platform=platform,
                app_id=app_id,
                app_name=app_name,
                observed_version=v,
                observed_build=str(build or "").strip(),
                observation_source=src,
                is_os_derived=derived,
            ),
        }
        prev = candidates_by_source.get(src)
        if prev is None:
            candidates_by_source[src] = entry
            return
        prev_dt = prev["observed_dt"]
        if obs_dt is not None and (prev_dt is None or obs_dt > prev_dt):
            candidates_by_source[src] = entry

    # 1. Stored device["packages"] inventory entry (Android and any app-specific iOS inventory).
    pkg_entry = next(
        (p for p in (dev.get("packages") or []) if package_name and p.get("package") == package_name),
        None,
    )
    if isinstance(pkg_entry, Mapping):
        pkg_ver = str(pkg_entry.get("app_version") or "").strip()
        pkg_build = str(pkg_entry.get("app_build") or "").strip()
        pkg_ts = str(dev.get("package_scan") or dev.get("last_seen") or "").strip()
        if pkg_ver and pkg_ts:
            _consider(
                ver=pkg_ver,
                build=pkg_build,
                source="adb_package_inventory" if platform == "android" else "ios_package_inventory",
                is_os_derived=False,
                observed_at=pkg_ts,
            )

    # 2. Persisted device_version_observations matching this app/package.
    for obs in observations or ():
        if not isinstance(obs, Mapping):
            continue
        obs_app = str(obs.get("app_id") or "").strip()
        obs_pkg = str(obs.get("package_name") or "").strip()
        if obs_app != app_id and (not package_name or obs_pkg != package_name):
            continue
        _consider(
            ver=str(obs.get("observed_version") or ""),
            build=str(obs.get("observed_build") or ""),
            source=str(obs.get("observation_source") or ""),
            is_os_derived=bool(obs.get("is_os_derived")),
            observed_at=str(obs.get("observed_at") or ""),
        )

    # 3. Read-only OS-derived fallback ONLY for verified bundled Apple System apps
    #    with a real discovery timestamp (manual registrations with blank last_seen
    #    remain STATUS_UNKNOWN).
    if bundled_ios and os_version and str(dev.get("last_seen") or "").strip():
        _consider(
            ver=os_version,
            build="",
            source="ios_os_derived_bundled_app",
            is_os_derived=True,
            observed_at=str(dev.get("last_seen") or "").strip(),
        )

    all_readings = list(candidates_by_source.values())
    fresh_readings = [r for r in all_readings if not r["is_stale"]]
    stale_readings = [r for r in all_readings if r["is_stale"]]

    def _pick_primary(items: list[dict[str, Any]]) -> dict[str, Any]:
        epoch0 = datetime(1970, 1, 1, tzinfo=timezone.utc)
        return max(
            items,
            key=lambda r: (
                0 if r["is_os_derived"] else 1,
                r["observed_dt"] or epoch0,
                r["source"],
            ),
        )

    observed_version = ""
    observed_build = ""
    observation_source = ""
    is_os_derived = False
    observed_at = ""
    conflicting_readings: list[dict[str, str]] = []

    if fresh_readings:
        distinct_versions = {r["version"] for r in fresh_readings}
        primary = _pick_primary(fresh_readings)
        observed_version = primary["version"]
        observed_build = primary["build"]
        observation_source = primary["source"]
        is_os_derived = primary["is_os_derived"]
        observed_at = primary["observed_at"]
        if len(distinct_versions) > 1:
            status = STATUS_CONFLICTING
            conflicting_readings = sorted(
                (
                    {
                        "source": r["source"],
                        "version": r["version"],
                        "build": r["build"],
                        "observed_at": r["observed_at"],
                        "label": r["label"],
                    }
                    for r in fresh_readings
                ),
                key=lambda item: (item["source"], item["version"], item["observed_at"]),
            )
        else:
            status = compare_versions(observed_version, pinned_version)
    elif stale_readings:
        primary = _pick_primary(stale_readings)
        observed_version = primary["version"]
        observed_build = primary["build"]
        observation_source = primary["source"]
        is_os_derived = primary["is_os_derived"]
        observed_at = primary["observed_at"]
        status = STATUS_STALE
    else:
        status = STATUS_UNKNOWN

    observation_label = build_observation_label(
        platform=platform,
        app_id=app_id,
        app_name=app_name,
        observed_version=observed_version,
        observed_build=observed_build,
        observation_source=observation_source,
        is_os_derived=is_os_derived,
    )

    valid_commit = bool(_HEX40_RE.fullmatch(integration_commit.lower()))
    exception_eligible = bool(
        status == STATUS_KNOWN_MISMATCH
        and valid_commit
        and not is_bundle_backed
        and not strict_profile
        and not blockers
    )

    device_origin = str(dev.get("device_origin") or "").strip().lower()
    origin_prov = str(dev.get("origin_provenance") or "").strip().lower()
    raw_hw_id = str(dev.get("hardware_serial") or dev.get("serial") or "").strip()
    has_strong_serial = bool(raw_hw_id and not is_non_hardware_serial(raw_hw_id))

    remember_ineligible_reason = ""
    if not exception_eligible:
        if status != STATUS_KNOWN_MISMATCH:
            remember_ineligible_reason = f"Remembered exceptions require a confirmed version mismatch (current status: {status})."
        elif strict_profile:
            remember_ineligible_reason = "Strict bench profiles do not allow remembered version exceptions."
        elif blockers:
            remember_ineligible_reason = "Resolve unrelated blockers before remembering a version exception."
        elif is_bundle_backed or not valid_commit:
            remember_ineligible_reason = "Remembered exceptions require an immutable Git-backed integration commit."
    elif device_origin != "physical":
        remember_ineligible_reason = "Only discovered physical devices can have remembered version exceptions."
    elif origin_prov not in {"adb_discovery", "ios_discovery"}:
        remember_ineligible_reason = "Device origin must be verified by live discovery before remembering a version exception."
    elif not has_strong_serial or not hw_sha or not ep_sha:
        remember_ineligible_reason = "Device hardware serial is missing or generic; rediscover this device before remembering a version exception."
    elif not epoch_id:
        remember_ineligible_reason = "Device lifecycle epoch is missing; rediscover this device before remembering a version exception."
    remember_eligible = bool(exception_eligible and not remember_ineligible_reason)

    remembered_exception_id = ""
    remembered_exception_active = False
    if (
        isinstance(active_exception, Mapping)
        and status == STATUS_KNOWN_MISMATCH
        and not strict_profile
        and not blockers
    ):
        norm_exc = (
            dict(active_exception)
            if "action_ids" in active_exception and "is_revoked" in active_exception
            else _exception_row_to_dict(active_exception, now=now)
        )
        if _exception_matches_decision(
            norm_exc,
            profile_scope=profile_scope or str(norm_exc.get("profile_scope") or ""),
            host_os=host_os_norm,
            platform=platform,
            device_id=device_id,
            epoch_id=epoch_id,
            hardware_serial_sha256=hw_sha,
            endpoint_sha256=ep_sha,
            app_id=app_id,
            package_name=package_name,
            integration_commit=integration_commit,
            pinned_version=pinned_version,
            observed_version=observed_version,
            observed_build=observed_build,
            observation_source=observation_source,
            os_version=os_version,
            action_id=clean_action,
            now=now,
        ):
            remembered_exception_id = str(norm_exc.get("id") or "")
            remembered_exception_active = bool(remembered_exception_id)

    if status == STATUS_EXACT_MATCH:
        action_eligible = True
    elif status == STATUS_KNOWN_MISMATCH and (remembered_exception_active or one_time_approved):
        action_eligible = True
    else:
        action_eligible = False

    requires_consent_to_observe = bool(status in {STATUS_UNKNOWN, STATUS_STALE} and third_party_ios)
    observe_effect_disclosure = (
        f"Checking the installed version of {app_name} opens a short read-only Appium/XCUITest "
        "session on the connected iPhone and may build or launch WebDriverAgent."
        if requires_consent_to_observe
        else ""
    )

    if status == STATUS_EXACT_MATCH:
        consequence = f"{app_name} {observed_version} matches the pinned version {pinned_version}."
    elif status == STATUS_KNOWN_MISMATCH:
        if remembered_exception_active:
            consequence = (
                f"{app_name} reports {observed_version} instead of pinned {pinned_version}; "
                "a valid remembered exception covers this device and action."
            )
        elif exception_eligible:
            consequence = (
                f"{app_name} reports {observed_version} instead of pinned {pinned_version}. "
                "Execution is blocked unless you explicitly authorise this mismatch."
            )
        else:
            consequence = (
                f"{app_name} reports {observed_version} instead of pinned {pinned_version}. "
                "Version exceptions are unavailable under the current policy or blockers."
            )
    elif status == STATUS_STALE:
        consequence = (
            f"The last recorded version for {app_name} ({observed_version}) is stale. "
            "Refresh the version reading before authorising execution."
        )
    elif status == STATUS_CONFLICTING:
        consequence = (
            f"Trusted version sources disagree for {app_name}. "
            "Resolve the conflict before authorising execution."
        )
    else:
        consequence = (
            f"No trusted version reading is available for {app_name} (pinned {pinned_version or 'unknown'}). "
            "Strict execution will verify or refuse it once observed."
        )

    config_digest = compute_exception_config_digest(
        profile_scope=profile_scope,
        host_os=host_os_norm,
        platform=platform,
        hardware_serial_sha256=hw_sha,
        endpoint_sha256=ep_sha,
        epoch_id=epoch_id,
        app_id=app_id,
        package_name=package_name,
        integration_commit=integration_commit,
        pinned_version=pinned_version,
        observed_version=observed_version,
        observed_build=observed_build,
        observation_source=observation_source,
        os_version=os_version,
        action_ids=[clean_action] if clean_action else [],
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "platform": platform,
        "host_os": host_os_norm,
        "device_id": device_id,
        "device_alias": device_alias,
        "endpoint_sha256": ep_sha,
        "hardware_serial_sha256": hw_sha,
        "epoch_id": epoch_id,
        "app_id": app_id,
        "app_name": app_name,
        "package_name": package_name,
        "action_id": clean_action,
        "integration_commit": integration_commit,
        "pinned_version": pinned_version,
        "observed_version": observed_version,
        "observed_build": observed_build,
        "observation_source": observation_source,
        "observation_label": observation_label,
        "is_os_derived": is_os_derived,
        "observed_at": observed_at,
        "os_version": os_version,
        "status": status,
        "action_eligible": action_eligible,
        "exception_eligible": exception_eligible,
        "remember_eligible": remember_eligible,
        "remember_ineligible_reason": remember_ineligible_reason,
        "remembered_exception_id": remembered_exception_id,
        "remembered_exception_active": remembered_exception_active,
        "requires_consent_to_observe": requires_consent_to_observe,
        "observe_effect_disclosure": observe_effect_disclosure,
        "conflicting_readings": conflicting_readings,
        "consequence": consequence,
        "config_digest": config_digest,
    }


def find_matching_exception(
    db: sqlite3.Connection,
    decision: Mapping[str, Any],
    *,
    profile_scope: str,
    now_dt: datetime | None = None,
) -> dict[str, Any] | None:
    """Return an active, unrevoked, digest-verified exception matching ``decision``."""
    if str(decision.get("status") or "") != STATUS_KNOWN_MISMATCH:
        return None
    now = _utc_now(now_dt)
    rows = db.execute(
        """SELECT * FROM local_version_exceptions
           WHERE profile_scope = ?
             AND device_id = ?
             AND app_id = ?
             AND revoked_at = ''
           ORDER BY created_at DESC, rowid DESC""",
        (
            str(profile_scope or "").strip(),
            str(decision.get("device_id") or "").strip(),
            str(decision.get("app_id") or "").strip(),
        ),
    ).fetchall()
    for row in rows:
        exc = _exception_row_to_dict(dict(row), now=now)
        if _exception_matches_decision(
            exc,
            profile_scope=str(profile_scope or "").strip(),
            host_os=str(decision.get("host_os") or ""),
            platform=str(decision.get("platform") or ""),
            device_id=str(decision.get("device_id") or ""),
            epoch_id=str(decision.get("epoch_id") or ""),
            hardware_serial_sha256=str(decision.get("hardware_serial_sha256") or ""),
            endpoint_sha256=str(decision.get("endpoint_sha256") or ""),
            app_id=str(decision.get("app_id") or ""),
            package_name=str(decision.get("package_name") or ""),
            integration_commit=str(decision.get("integration_commit") or ""),
            pinned_version=str(decision.get("pinned_version") or ""),
            observed_version=str(decision.get("observed_version") or ""),
            observed_build=str(decision.get("observed_build") or ""),
            observation_source=str(decision.get("observation_source") or ""),
            os_version=str(decision.get("os_version") or ""),
            action_id=str(decision.get("action_id") or ""),
            now=now,
        ):
            return exc
    return None


def create_local_version_exception(
    db: sqlite3.Connection,
    decision: Mapping[str, Any],
    *,
    profile_scope: str,
    action_ids: Iterable[str] | None = None,
    ttl_days: int = DEFAULT_EXCEPTION_TTL_DAYS,
    now_dt: datetime | None = None,
) -> dict[str, Any]:
    """Persist a device-scoped remembered version exception when eligible."""
    if not decision.get("remember_eligible"):
        reason = str(decision.get("remember_ineligible_reason") or "Decision is not eligible to be remembered.")
        raise PermissionError(reason)
    scope_actions = _normalize_action_ids(
        action_ids if action_ids is not None else ([str(decision.get("action_id") or "")] if decision.get("action_id") else [])
    )
    if not scope_actions:
        raise ValueError("At least one action_id is required to create a remembered version exception.")
    if int(ttl_days) < 1:
        raise ValueError("ttl_days must be at least 1.")
    now = _utc_now(now_dt)
    created_at = _iso_utc(now)
    expires_at = _iso_utc(now + timedelta(days=int(ttl_days)))
    prof = str(profile_scope or "").strip()
    host_os = str(decision.get("host_os") or "").strip().lower()
    platform = str(decision.get("platform") or "").strip().lower()
    device_id = str(decision.get("device_id") or "").strip()
    epoch_id = str(decision.get("epoch_id") or "").strip()
    hw_sha = _normalize_sha256(decision.get("hardware_serial_sha256"))
    ep_sha = _normalize_sha256(decision.get("endpoint_sha256"))
    app_id = str(decision.get("app_id") or "").strip()
    package_name = str(decision.get("package_name") or "").strip()
    commit = str(decision.get("integration_commit") or "").strip().lower()
    pinned = str(decision.get("pinned_version") or "").strip()
    observed = str(decision.get("observed_version") or "").strip()
    obs_build = str(decision.get("observed_build") or "").strip()
    obs_src = str(decision.get("observation_source") or "").strip()
    os_ver = str(decision.get("os_version") or "").strip()
    if not hw_sha or not ep_sha or not epoch_id or not _HEX40_RE.fullmatch(commit):
        raise PermissionError("Remembered exception requires verified hardware identity, epoch, and 40-hex commit.")

    digest = compute_exception_config_digest(
        profile_scope=prof,
        host_os=host_os,
        platform=platform,
        hardware_serial_sha256=hw_sha,
        endpoint_sha256=ep_sha,
        epoch_id=epoch_id,
        app_id=app_id,
        package_name=package_name,
        integration_commit=commit,
        pinned_version=pinned,
        observed_version=observed,
        observed_build=obs_build,
        observation_source=obs_src,
        os_version=os_ver,
        action_ids=scope_actions,
    )
    app_name = str(decision.get("app_name") or app_id).strip()
    dev_alias = str(decision.get("device_alias") or device_id).strip()
    scope_summary = (
        f"{dev_alias}: {app_name} {observed} (pinned {pinned}) "
        f"for {', '.join(scope_actions)}"
    )
    exc_id = f"lve-{uuid.uuid4().hex[:16]}"
    db.execute(
        """INSERT INTO local_version_exceptions (
             id, profile_scope, config_digest, device_id, epoch_id,
             hardware_serial_sha256, endpoint_sha256, host_os, platform,
             app_id, package_name, integration_commit, pinned_version,
             observed_version, observed_build, observation_source, os_version,
             action_scope_json, scope_summary, created_at, expires_at,
             revoked_at, revoked_reason, last_used_at, strict_policy_snapshot
           ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', 'normal')""",
        (
            exc_id, prof, digest, device_id, epoch_id,
            hw_sha, ep_sha, host_os, platform,
            app_id, package_name, commit, pinned,
            observed, obs_build, obs_src, os_ver,
            json.dumps(scope_actions, separators=(",", ":")),
            scope_summary, created_at, expires_at,
        ),
    )
    return _exception_row_to_dict(
        {
            "id": exc_id,
            "profile_scope": prof,
            "config_digest": digest,
            "device_id": device_id,
            "epoch_id": epoch_id,
            "hardware_serial_sha256": hw_sha,
            "endpoint_sha256": ep_sha,
            "host_os": host_os,
            "platform": platform,
            "app_id": app_id,
            "package_name": package_name,
            "integration_commit": commit,
            "pinned_version": pinned,
            "observed_version": observed,
            "observed_build": obs_build,
            "observation_source": obs_src,
            "os_version": os_ver,
            "action_scope_json": json.dumps(scope_actions, separators=(",", ":")),
            "scope_summary": scope_summary,
            "created_at": created_at,
            "expires_at": expires_at,
            "revoked_at": "",
            "revoked_reason": "",
            "last_used_at": "",
            "strict_policy_snapshot": "normal",
        },
        now=now,
    )


def list_local_version_exceptions(
    db: sqlite3.Connection,
    *,
    profile_scope: str = "",
    include_inactive: bool = False,
    now_dt: datetime | None = None,
) -> list[dict[str, Any]]:
    """List local remembered version exceptions without exposing raw serials."""
    now = _utc_now(now_dt)
    prof = str(profile_scope or "").strip()
    if prof:
        rows = db.execute(
            """SELECT * FROM local_version_exceptions
               WHERE profile_scope = ?
               ORDER BY created_at DESC, rowid DESC""",
            (prof,),
        ).fetchall()
    else:
        rows = db.execute(
            """SELECT * FROM local_version_exceptions
               ORDER BY created_at DESC, rowid DESC"""
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = _exception_row_to_dict(dict(row), now=now)
        if include_inactive or item["active"]:
            out.append(item)
    return out


def forget_local_version_exception(
    db: sqlite3.Connection,
    exception_id: str,
    *,
    reason: str = "operator_forgot",
    now_dt: datetime | None = None,
) -> bool:
    """Revoke a local remembered version exception immediately."""
    eid = str(exception_id or "").strip()
    if not eid:
        return False
    cur = db.execute(
        """UPDATE local_version_exceptions
           SET revoked_at = ?, revoked_reason = ?
           WHERE id = ? AND revoked_at = ''""",
        (_iso_utc(now_dt), str(reason or "operator_forgot").strip(), eid),
    )
    return cur.rowcount > 0


def evaluate_plan_versions(
    expanded_scn: Mapping[str, Any],
    devs: Mapping[str, Mapping[str, Any]],
    defs: Mapping[str, Mapping[str, Any]],
    *,
    host_os: str,
    db: sqlite3.Connection | None = None,
    strict_profile: bool = False,
    profile_scope: str = "",
    selected_node_ids: Iterable[str] | None = None,
    unrelated_blockers_by_node: Mapping[str, Iterable[str]] | None = None,
    now_dt: datetime | None = None,
) -> list[dict[str, Any]]:
    """Evaluate version decisions for every action node in an expanded scenario."""
    selected = {str(nid) for nid in (selected_node_ids or ()) if str(nid)}
    blockers_map = unrelated_blockers_by_node or {}
    decisions: list[dict[str, Any]] = []
    obs_cache: dict[tuple[str, str, str], list[dict[str, Any]]] = {}

    for node in expanded_scn.get("nodes") or ():
        if not isinstance(node, Mapping):
            continue
        kind = str(node.get("kind") or "action").strip()
        if kind != "action" or kind in _CONTROL_KINDS:
            continue
        nid = str(node.get("id") or "").strip()
        if selected and nid not in selected:
            continue
        app_id = str(node.get("app_id") or "").strip()
        if not app_id or app_id == "synthetic":
            continue
        app_def = defs.get(app_id)
        if not isinstance(app_def, Mapping):
            continue
        did = str(node.get("device_id") or "").strip()
        dev = devs.get(did) if did else None
        pkg = str(app_def.get("package") or "").strip()
        obs_list: list[dict[str, Any]] = []
        if db is not None and did:
            ckey = (did, app_id, pkg)
            if ckey not in obs_cache:
                try:
                    obs_cache[ckey] = get_latest_observations(db, did, app_id, pkg)
                except sqlite3.OperationalError:
                    obs_cache[ckey] = []
            obs_list = obs_cache[ckey]
        node_blockers = list(blockers_map.get(nid) or ())
        decision = evaluate_node_version_decision(
            app_def=app_def,
            device=dev,
            action_id=str(node.get("action_id") or ""),
            host_os=host_os,
            observations=obs_list,
            strict_profile=strict_profile,
            unrelated_blockers=node_blockers,
            now_dt=now_dt,
            profile_scope=profile_scope,
        )
        if (
            db is not None
            and not strict_profile
            and decision["status"] == STATUS_KNOWN_MISMATCH
            and not node_blockers
        ):
            try:
                matched_exc = find_matching_exception(
                    db,
                    decision,
                    profile_scope=profile_scope,
                    now_dt=now_dt,
                )
            except sqlite3.OperationalError:
                matched_exc = None
            if matched_exc is not None:
                decision = evaluate_node_version_decision(
                    app_def=app_def,
                    device=dev,
                    action_id=str(node.get("action_id") or ""),
                    host_os=host_os,
                    observations=obs_list,
                    active_exception=matched_exc,
                    strict_profile=strict_profile,
                    unrelated_blockers=node_blockers,
                    now_dt=now_dt,
                    profile_scope=profile_scope,
                )
        decision["node_id"] = nid
        decision["step_label"] = str(node.get("label") or node.get("action_id") or nid)
        decisions.append(decision)
    return decisions


def group_version_decisions(decisions: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Group identical device/app/version decisions while preserving action scope."""
    groups: dict[tuple[str, str, str, str, str, str], list[Mapping[str, Any]]] = {}
    order: list[tuple[str, str, str, str, str, str]] = []
    for dec in decisions or ():
        if not isinstance(dec, Mapping):
            continue
        key = (
            str(dec.get("device_id") or ""),
            str(dec.get("app_id") or ""),
            str(dec.get("pinned_version") or ""),
            str(dec.get("observed_version") or ""),
            str(dec.get("status") or ""),
            str(dec.get("observation_source") or ""),
        )
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(dec)

    out: list[dict[str, Any]] = []
    for key in order:
        items = groups[key]
        rep = dict(items[0])
        action_ids = _normalize_action_ids(str(it.get("action_id") or "") for it in items)
        node_ids = list(dict.fromkeys(str(it.get("node_id") or "") for it in items if str(it.get("node_id") or "")))
        step_labels = list(dict.fromkeys(
            str(it.get("step_label") or it.get("node_id") or it.get("action_id") or "")
            for it in items
            if str(it.get("step_label") or it.get("node_id") or it.get("action_id") or "")
        ))
        exc_elig = all(bool(it.get("exception_eligible")) for it in items)
        rem_elig = all(bool(it.get("remember_eligible")) for it in items)
        rem_active = all(bool(it.get("remembered_exception_active")) for it in items)
        rem_ids = {str(it.get("remembered_exception_id") or "") for it in items}
        rem_id = next(iter(rem_ids)) if (rem_active and len(rem_ids) == 1) else ""
        rem_reason = ""
        if not rem_elig:
            rem_reason = next(
                (str(it.get("remember_ineligible_reason") or "") for it in items if not it.get("remember_eligible") and it.get("remember_ineligible_reason")),
                "",
            )
        digest = compute_exception_config_digest(
            profile_scope=str(rep.get("profile_scope") or ""),
            host_os=str(rep.get("host_os") or ""),
            platform=str(rep.get("platform") or ""),
            hardware_serial_sha256=str(rep.get("hardware_serial_sha256") or ""),
            endpoint_sha256=str(rep.get("endpoint_sha256") or ""),
            epoch_id=str(rep.get("epoch_id") or ""),
            app_id=str(rep.get("app_id") or ""),
            package_name=str(rep.get("package_name") or ""),
            integration_commit=str(rep.get("integration_commit") or ""),
            pinned_version=str(rep.get("pinned_version") or ""),
            observed_version=str(rep.get("observed_version") or ""),
            observed_build=str(rep.get("observed_build") or ""),
            observation_source=str(rep.get("observation_source") or ""),
            os_version=str(rep.get("os_version") or ""),
            action_ids=action_ids,
        )
        rep.update({
            "action_ids": action_ids,
            "node_ids": node_ids,
            "step_labels": step_labels,
            "count": len(items),
            "exception_eligible": exc_elig,
            "remember_eligible": rem_elig,
            "remember_ineligible_reason": rem_reason,
            "remembered_exception_active": rem_active,
            "remembered_exception_id": rem_id,
            "action_eligible": all(bool(it.get("action_eligible")) for it in items),
            "config_digest": digest,
        })
        out.append(rep)
    return out
