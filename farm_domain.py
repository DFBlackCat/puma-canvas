"""PUMA Canvas domain services: device biography, epochs, accounts, activities, readiness, and assurance."""

import base64
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import action_catalog
import evidence
import migrations
import observations
import workbench as wb

_EMULATOR_PRODUCT_TOKENS: tuple[str, ...] = (
    "sdk_gphone",
    "emu64",
    "ranchu",
    "goldfish",
    "generic_x86",
    "android_sdk",
    "vbox86",
)


def classify_device_origin(
    serial: str = "",
    *,
    transport: str = "",
    props: dict[str, Any] | None = None,
    is_synthetic: bool = False,
) -> str:
    """Classify device origin authoritatively as ``synthetic``, ``virtual``, or ``physical``.

    Local emulator serials (``emulator-*``), ``Emulator`` transports, QEMU kernel flags,
    and known emulator product identifiers can never be classified as ``physical``.
    """
    p = props if isinstance(props, dict) else {}
    raw_serial = str(serial or p.get("serial") or "").strip().casefold()
    raw_transport = str(transport or p.get("transport") or p.get("connection_type") or "").strip().casefold()
    origin_low = str(p.get("device_origin") or "").strip().casefold()
    recorded_low = str(p.get("recorded_device_kind") or "").strip().casefold()
    form_low = str(p.get("form_factor") or "").strip().casefold()
    prov_low = str(p.get("origin_provenance") or "").strip().casefold()

    if (
        is_synthetic
        or bool(p.get("is_synthetic"))
        or origin_low == "synthetic"
        or recorded_low == "synthetic"
        or raw_transport == "simulated fixture"
        or prov_low == "synthetic_fixture"
    ):
        return "synthetic"

    qemu = str(p.get("ro.kernel.qemu") or p.get("kernel_qemu") or "").strip()
    emulator_prop_values = " ".join(
        str(p.get(k) or "").strip().casefold()
        for k in (
            "model",
            "ro.product.model",
            "ro.product.device",
            "ro.product.name",
            "ro.product.board",
            "ro.hardware",
            "hardware",
            "build_fingerprint",
            "ro.build.fingerprint",
            "android_build",
        )
    )
    if (
        raw_serial.startswith("emulator-")
        or raw_transport == "emulator"
        or recorded_low == "emulator"
        or form_low == "virtual"
        or qemu == "1"
        or any(tok in emulator_prop_values for tok in _EMULATOR_PRODUCT_TOKENS)
    ):
        return "virtual"

    return "physical"

ACTIVITY_TYPES = [
    ("device_prepared", "Device prepared"),
    ("device_reset", "Device reset"),
    ("account_created", "Account created"),
    ("account_login_confirmed", "Account login confirmed"),
    ("app_installed", "Application installed"),
    ("app_updated", "Application updated"),
    ("os_updated", "OS updated"),
    ("contact_added", "Contact added"),
    ("message_sent", "Message sent"),
    ("message_received", "Message received"),
    ("call_made", "Call made"),
    ("photo_captured", "Photo captured"),
    ("video_captured", "Video captured"),
    ("file_downloaded", "File downloaded"),
    ("file_uploaded", "File uploaded"),
    ("bookmark_created", "Bookmark created"),
    ("location_searched", "Location searched"),
    ("setting_changed", "Device setting changed"),
    ("sim_changed", "SIM changed"),
    ("sd_card_changed", "SD card changed"),
    ("extraction_performed", "Extraction performed"),
    ("other", "Other activity"),
]
ACTIVITY_LABELS = dict(ACTIVITY_TYPES)

VERIFICATION_OUTCOMES = {"confirmed", "contradicted", "not_checked", "inconclusive", "not_applicable"}

# Reject raw secrets while explicitly allowing vault_reference / recovery_reference fields.
FORBIDDEN_SECRET_KEY = re.compile(
    r"(?i)^(?:.*_)?(password|passcode|pin|otp|secret|api_key|client_secret|auth_token|access_token|refresh_token|session_token|bearer_token|private_key|cookie|credential_value)(?:_.*)?$"
)
SAFE_REF_KEYS = {"vault_reference", "recovery_reference", "supports_pin"}

CONFIG_FIELDS = [
    ("asset_tag", "Asset identifier", "manual"),
    ("platform", "Platform", "observed"),
    ("form_factor", "Physical or virtual", "observed"),
    ("manufacturer", "Manufacturer", "observed"),
    ("model", "Model", "observed"),
    ("os_version", "OS version", "observed"),
    ("os_build", "Build number", "observed"),
    ("api_level", "SDK / API level", "observed"),
    ("security_patch", "Security patch", "observed"),
    ("locale", "Language & locale", "observed"),
    ("timezone", "Time zone", "observed"),
    ("transport", "Connection transport", "observed"),
    ("storage", "Storage capacity / state", "manual"),
    ("sim_config", "SIM configuration", "manual"),
    ("sd_card_config", "SD card configuration", "manual"),
    ("screen_lock", "Screen lock configuration", "manual"),
    ("developer_options", "Developer options", "manual"),
    ("usb_debugging", "USB debugging", "manual"),
    ("wireless_debugging", "Wireless debugging", "manual"),
    ("appium_endpoint", "Appium endpoint", "manual"),
    ("location", "Test bench location", "manual"),
    ("custodian", "Custodian", "manual"),
    ("purpose", "Device purpose", "manual"),
    ("category", "Device category", "manual"),
    ("notes", "Operational notes", "manual"),
]
CONFIG_LABELS = {k: lbl for k, lbl, _ in CONFIG_FIELDS}

STALE_LOGIN_DAYS = 30
STALE_APPIUM_MINUTES = 5

SAFETY_IMMUTABLE_CONTROLS = [
    "writes_authorized",
    "review_policy",
    "secret_storage",
    "physical_artifact_confirmation",
]

DEVICE_DEFAULT_BASELINE: dict[str, Any] = {
    "timeout_s": 120,
    "capture_screenshot": True,
    "record_gtl": True,
    "require_app_version": True,
    "on_failure": "stop",
    "interruption_policy": {
        "default_app": "dismiss",
        "notifications": "dismiss",
        "permissions": "stop",
        "whats_new": "dismiss",
        "onboarding": "dismiss",
        "updates": "dismiss",
        "session": "stop",
    },
    "app_defaults": {},
}

_FORBIDDEN_SAFETY_KEYS = {
    "writes_authorized",
    "review_policy",
    "skip_review",
    "auto_confirm",
    "auto_confirm_review",
    "auto_approve",
    "bypass_review",
    "disable_review",
    "require_review",
    "bypass_safety",
    "disable_safety",
    "skip_preflight",
    "confirmed_physical_artifacts",
    "allow_version_drift",
}

_ALLOWED_DEFAULT_KEYS = set(DEVICE_DEFAULT_BASELINE.keys())
_ALLOWED_ON_FAILURE = {"stop", "continue", "skip_dependents"}
_ALLOWED_INTERRUPTION_POLICIES = {
    "default_app": {"dismiss", "stop"},
    "notifications": {"dismiss", "deny", "stop"},
    "permissions": {"stop", "deny", "manual"},
    "whats_new": {"dismiss", "stop"},
    "onboarding": {"dismiss", "stop"},
    "updates": {"dismiss", "stop"},
    "session": {"stop", "manual"},
}


def reject_secrets(payload: Any, *, path: str = "") -> None:
    """Block passwords, PINs, OTPs, cookies, or raw tokens from being persisted."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            ks = str(k).strip()
            if ks not in SAFE_REF_KEYS and FORBIDDEN_SECRET_KEY.match(ks):
                raise ValueError(
                    f"Field '{ks}' cannot store raw credentials or secrets. Use a vault reference instead."
                )
            reject_secrets(v, path=f"{path}.{ks}" if path else ks)
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            reject_secrets(item, path=f"{path}[{idx}]")


def _reject_safety_weakening(payload: Any, *, context: str = "device configuration") -> None:
    """Explicitly reject attempts to override or weaken mandatory safety controls."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            ks = str(k).strip().lower()
            if ks in _FORBIDDEN_SAFETY_KEYS:
                raise ValueError(
                    f"Mandatory safety control '{k}' cannot be overridden or weakened in {context}."
                )
            _reject_safety_weakening(v, context=context)
    elif isinstance(payload, list):
        for item in payload:
            _reject_safety_weakening(item, context=context)


def validate_device_defaults(raw_defaults: Any) -> dict[str, Any]:
    """Validate persistent device execution defaults while preserving immutable safety controls."""
    reject_secrets(raw_defaults)
    if not isinstance(raw_defaults, dict):
        raise ValueError("Device defaults must be a JSON object.")
    _reject_safety_weakening(raw_defaults, context="device defaults")

    unknown = set(raw_defaults.keys()) - _ALLOWED_DEFAULT_KEYS
    if unknown:
        raise ValueError(f"Unsupported device default field(s): {', '.join(sorted(unknown))}.")

    cleaned: dict[str, Any] = {}
    if "timeout_s" in raw_defaults and raw_defaults["timeout_s"] is not None and raw_defaults["timeout_s"] != "":
        raw_to = raw_defaults["timeout_s"]
        if isinstance(raw_to, bool):
            raise ValueError("timeout_s must be an integer between 5 and 1800.")
        try:
            to_val = int(raw_to)
        except (TypeError, ValueError) as err:
            raise ValueError("timeout_s must be an integer between 5 and 1800.") from err
        if not 5 <= to_val <= 1800:
            raise ValueError("timeout_s must be between 5 and 1800 seconds.")
        cleaned["timeout_s"] = to_val

    for bkey in ("capture_screenshot", "record_gtl", "require_app_version"):
        if bkey in raw_defaults and raw_defaults[bkey] is not None:
            bval = raw_defaults[bkey]
            if not isinstance(bval, bool):
                raise ValueError(f"{bkey} must be a boolean.")
            cleaned[bkey] = bval

    if "on_failure" in raw_defaults and raw_defaults["on_failure"] is not None and raw_defaults["on_failure"] != "":
        of_val = str(raw_defaults["on_failure"]).strip().lower()
        if of_val not in _ALLOWED_ON_FAILURE:
            raise ValueError("on_failure must be one of: stop, continue, skip_dependents.")
        cleaned["on_failure"] = of_val

    if "interruption_policy" in raw_defaults and raw_defaults["interruption_policy"] is not None:
        raw_ip = raw_defaults["interruption_policy"]
        if not isinstance(raw_ip, dict):
            raise ValueError("interruption_policy must be a JSON object.")
        cleaned_ip: dict[str, str] = {}
        for cat, val in raw_ip.items():
            c_key = str(cat).strip().lower()
            if c_key not in _ALLOWED_INTERRUPTION_POLICIES:
                raise ValueError(f"Unsupported interruption policy category '{cat}'.")
            if val is None or val == "":
                continue
            v_str = str(val).strip().lower()
            allowed_vals = _ALLOWED_INTERRUPTION_POLICIES[c_key]
            if v_str not in allowed_vals:
                raise ValueError(
                    f"Interruption policy '{c_key}' cannot be set to '{val}'. Allowed: {', '.join(sorted(allowed_vals))}."
                )
            cleaned_ip[c_key] = v_str
        if cleaned_ip:
            cleaned["interruption_policy"] = cleaned_ip

    if "app_defaults" in raw_defaults and raw_defaults["app_defaults"] is not None:
        raw_ad = raw_defaults["app_defaults"]
        if not isinstance(raw_ad, dict):
            raise ValueError("app_defaults must be a JSON object keyed by app ID or package.")
        cleaned_ad: dict[str, dict[str, Any]] = {}
        for app_key, settings in raw_ad.items():
            ak = str(app_key).strip()
            if not ak:
                continue
            if not isinstance(settings, dict):
                raise ValueError(f"app_defaults['{ak}'] must be a JSON object.")
            _reject_safety_weakening(settings, context=f"app_defaults['{ak}']")
            clean_settings = {}
            for sk, sv in settings.items():
                sk_s = str(sk).strip()
                if not sk_s or sv is None:
                    continue
                if isinstance(sv, (str, int, float, bool)):
                    clean_settings[sk_s] = sv.strip()[:600] if isinstance(sv, str) else sv
                else:
                    raise ValueError(f"app_defaults['{ak}']['{sk_s}'] must be a scalar value.")
            if clean_settings:
                cleaned_ad[ak] = clean_settings
        if cleaned_ad:
            cleaned["app_defaults"] = cleaned_ad

    return cleaned


def resolve_device_defaults(profile_data: dict | None) -> dict[str, Any]:
    """Return effective device defaults with explicit per-field configured vs inherited provenance."""
    prof = profile_data if isinstance(profile_data, dict) else {}
    configured = prof.get("defaults") if isinstance(prof.get("defaults"), dict) else {}
    values: dict[str, Any] = {}
    sources: dict[str, str] = {}
    for key, base_val in DEVICE_DEFAULT_BASELINE.items():
        if key == "interruption_policy":
            cfg_ip = configured.get("interruption_policy")
            if isinstance(cfg_ip, dict) and cfg_ip:
                values[key] = {**base_val, **cfg_ip}
                sources[key] = "configured"
            else:
                values[key] = dict(base_val)
                sources[key] = "inherited"
        elif key == "app_defaults":
            cfg_ad = configured.get("app_defaults")
            if isinstance(cfg_ad, dict) and cfg_ad:
                values[key] = {k: dict(v) for k, v in cfg_ad.items() if isinstance(v, dict)}
                sources[key] = "configured"
            else:
                values[key] = {}
                sources[key] = "inherited"
        else:
            if key in configured and configured[key] is not None:
                values[key] = configured[key]
                sources[key] = "configured"
            else:
                values[key] = base_val
                sources[key] = "inherited"
    return {
        "values": values,
        "sources": sources,
        "safety_immutable": list(SAFETY_IMMUTABLE_CONTROLS),
    }


def _parse_iso_utc(value: str) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _extract_tz_offset(value: str) -> str:
    if not value:
        return "+00:00"
    if value.endswith("Z"):
        return "+00:00"
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            return "+00:00"
        off = dt.utcoffset()
        if off is None:
            return "+00:00"
        total_min = int(off.total_seconds() // 60)
        sign = "+" if total_min >= 0 else "-"
        total_min = abs(total_min)
        return f"{sign}{total_min // 60:02d}:{total_min % 60:02d}"
    except ValueError:
        return "+00:00"


def upsert_manual_config(db, device_id: str, epoch_id: str, values: dict[str, str], ts: str, actor: str = "practitioner") -> None:
    for key, val in values.items():
        if val is None:
            continue
        clean = str(val).strip()
        row = db.execute(
            "SELECT observed_value FROM device_config_fields WHERE device_id = ? AND epoch_id = ? AND field_key = ?",
            (device_id, epoch_id, key),
        ).fetchone()
        obs = row["observed_value"] if row else ""
        conflict = "conflict" if (clean and obs and clean != obs) else "none"
        db.execute(
            """INSERT INTO device_config_fields
               (device_id, epoch_id, field_key, manual_value, manual_updated_at, manual_actor,
                observed_value, observed_at, conflict_state)
               VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
               ON CONFLICT(device_id, epoch_id, field_key) DO UPDATE SET
                 manual_value = excluded.manual_value,
                 manual_updated_at = excluded.manual_updated_at,
                 manual_actor = excluded.manual_actor,
                 conflict_state = excluded.conflict_state""",
            (device_id, epoch_id, key, clean, ts, actor, obs, conflict),
        )


def _upsert_observed_config(db, device_id: str, epoch_id: str, values: dict[str, str], ts: str) -> None:
    for key, val in values.items():
        clean = str(val or "").strip()
        if not clean:
            continue
        row = db.execute(
            "SELECT manual_value FROM device_config_fields WHERE device_id = ? AND epoch_id = ? AND field_key = ?",
            (device_id, epoch_id, key),
        ).fetchone()
        man = row["manual_value"] if row else ""
        conflict = "conflict" if (man and clean and man != clean) else "none"
        db.execute(
            """INSERT INTO device_config_fields
               (device_id, epoch_id, field_key, manual_value, manual_updated_at, manual_actor,
                observed_value, observed_at, conflict_state)
               VALUES (?, ?, ?, '', '', '', ?, ?, ?)
               ON CONFLICT(device_id, epoch_id, field_key) DO UPDATE SET
                 observed_value = excluded.observed_value,
                 observed_at = excluded.observed_at,
                 conflict_state = excluded.conflict_state""",
            (device_id, epoch_id, key, clean, ts, conflict),
        )


def _bump_version(db, entity_type: str, entity_id: str, ts: str) -> int:
    row = db.execute(
        "SELECT version FROM entity_versions WHERE entity_type = ? AND entity_id = ?",
        (entity_type, entity_id),
    ).fetchone()
    next_ver = (row["version"] + 1) if row else 1
    db.execute(
        """INSERT INTO entity_versions(entity_type, entity_id, version, updated_at) VALUES (?, ?, ?, ?)
           ON CONFLICT(entity_type, entity_id) DO UPDATE SET version = excluded.version, updated_at = excluded.updated_at""",
        (entity_type, entity_id, next_ver, ts),
    )
    return next_ver


def sync_profile_to_farm(db, device_id: str, epoch_id: str, profile: dict, ts: str) -> None:
    cfg = {k: profile[k] for k in ("asset_tag", "custodian", "location", "purpose") if k in profile}
    if cfg:
        upsert_manual_config(db, device_id, epoch_id, cfg, ts)
    acct_id = str(profile.get("account") or "").strip()
    vault_ref = str(profile.get("vault_reference") or "").strip()
    if acct_id or vault_ref:
        existing = db.execute(
            "SELECT id, version FROM accounts WHERE device_id = ? AND epoch_id = ? AND scope = 'primary_device'",
            (device_id, epoch_id),
        ).fetchone()
        if existing:
            db.execute(
                """UPDATE accounts SET display_name = ?, login_identifier = ?, vault_reference = ?,
                   updated_at = ?, version = version + 1 WHERE id = ?""",
                (acct_id, acct_id, vault_ref, ts, existing["id"]),
            )
        else:
            db.execute(
                """INSERT INTO accounts
                   (id, device_id, epoch_id, scope, platform, display_name, login_identifier,
                    vault_reference, status, created_at, updated_at, version)
                   VALUES (?, ?, ?, 'primary_device', 'android', ?, ?, ?, 'not_checked', ?, ?, 1)""",
                (f"ac-{uuid.uuid4().hex[:12]}", device_id, epoch_id, acct_id, acct_id, vault_ref, ts, ts),
            )
    _bump_version(db, "device", device_id, ts)


def sync_app_profile_to_farm(db, device_id: str, epoch_id: str, package: str, data: dict, ts: str) -> None:
    login_id = str(data.get("account") or "").strip()
    display = str(data.get("display") or "").strip()
    existing = db.execute(
        "SELECT id FROM accounts WHERE device_id = ? AND epoch_id = ? AND app_package = ? AND scope = 'app_account'",
        (device_id, epoch_id, package),
    ).fetchone()
    if existing:
        acct_id = existing["id"]
        db.execute(
            "UPDATE accounts SET display_name = ?, login_identifier = ?, updated_at = ?, version = version + 1 WHERE id = ?",
            (display, login_id, ts, acct_id),
        )
    else:
        acct_id = f"ac-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO accounts
               (id, device_id, epoch_id, scope, platform, app_package, display_name, login_identifier,
                status, created_at, updated_at, version)
               VALUES (?, ?, ?, 'app_account', 'android', ?, ?, ?, 'not_checked', ?, ?, 1)""",
            (acct_id, device_id, epoch_id, package, display, login_id, ts, ts),
        )
    contacts_text = str(data.get("contacts") or "").strip()
    if contacts_text:
        for line in contacts_text.splitlines():
            cname = line.strip()
            if not cname:
                continue
            exists = db.execute(
                "SELECT 1 FROM contact_bindings WHERE owner_account_id = ? AND app_package = ? AND exact_display_name = ?",
                (acct_id, package, cname),
            ).fetchone()
            if not exists:
                db.execute(
                    """INSERT INTO contact_bindings
                       (id, owner_account_id, app_package, exact_display_name, relationship_type, created_at)
                       VALUES (?, ?, ?, ?, 'recipient', ?)""",
                    (f"cb-{uuid.uuid4().hex[:12]}", acct_id, package, cname, ts),
                )


def record_discovery_for_device(
    db,
    device_id: str,
    serial: str,
    details: dict,
    ts: str,
    tracked: dict[str, str],
    *,
    hardware_serial: str = "",
    extra_serials: list[str] | None = None,
    selected_endpoint_observed: bool = False,
    origin_provenance: str = "adb_discovery",
    coredevice_id: str = "",
) -> None:
    """Record snapshot, aliases, observed config, and app version changes without overwriting manual history."""
    source = origin_provenance if origin_provenance in {"adb_discovery", "ios_discovery"} else "adb_discovery"
    is_ios = source == "ios_discovery" or str(details.get("platform") or "").strip().lower() == "ios"
    if is_ios:
        source = "ios_discovery"
    new_os_ver = str((details.get("os_version") if is_ios else details.get("android")) or details.get("os_version") or details.get("android") or "")
    new_os_build = str((details.get("os_build") if is_ios else details.get("android_build")) or details.get("os_build") or details.get("android_build") or "")
    new_sec_patch = str(details.get("security_patch") or "")
    platform_val = "ios" if is_ios else str(details.get("platform") or "android").strip().lower()
    scan_label = "iOS discovery" if is_ios else "ADB scan"
    os_label = "iOS" if is_ios else "Android"

    is_new = not db.execute("SELECT 1 FROM device_epochs WHERE device_id = ? LIMIT 1", (device_id,)).fetchone()
    epoch_id = migrations.ensure_device_epoch(
        db, device_id,
        os_version=new_os_ver,
        os_build=new_os_build,
        security_patch=new_sec_patch,
        created_by="discovery",
        started_at=ts,
    )
    if is_ios:
        hw_clean = str(hardware_serial or serial or "").strip()
        if hw_clean and hw_clean.casefold() not in wb.GENERIC_SERIALS:
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'Observed UDID via iOS discovery')
                   ON CONFLICT(alias_type, alias_value) DO UPDATE SET last_seen = excluded.last_seen""",
                (f"al-{uuid.uuid4().hex[:12]}", device_id, hw_clean, ts, ts),
            )
        cd_clean = str(coredevice_id or details.get("coredevice_id") or "").strip()
        if cd_clean:
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'coredevice_id', ?, 1, ?, ?, 'Observed CoreDevice UUID via iOS discovery')
                   ON CONFLICT(alias_type, alias_value) DO UPDATE SET last_seen = excluded.last_seen""",
                (f"al-{uuid.uuid4().hex[:12]}", device_id, cd_clean, ts, ts),
            )
    else:
        observed_serials = list(dict.fromkeys([*(extra_serials or []), *([serial] if serial else [])]))
        for obs_ser in observed_serials:
            if obs_ser:
                db.execute(
                    """INSERT INTO device_identifier_aliases
                       (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                       VALUES (?, ?, 'adb_serial', ?, 1, ?, ?, 'Observed via ADB discovery')
                       ON CONFLICT(alias_type, alias_value) DO UPDATE SET last_seen = excluded.last_seen""",
                    (f"al-{uuid.uuid4().hex[:12]}", device_id, obs_ser, ts, ts),
                )
        hw_clean = str(hardware_serial or "").strip()
        if hw_clean and hw_clean.casefold() not in wb.GENERIC_SERIALS:
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'Observed ro.serialno via ADB discovery')
                   ON CONFLICT(alias_type, alias_value) DO UPDATE SET last_seen = excluded.last_seen""",
                (f"al-{uuid.uuid4().hex[:12]}", device_id, hw_clean, ts, ts),
            )
    summary = {"model": details.get("model", ""), "manufacturer": details.get("manufacturer", "")}
    cd_summary = str(coredevice_id or details.get("coredevice_id") or "").strip()
    if is_ios and cd_summary:
        summary["coredevice_id"] = cd_summary
    if selected_endpoint_observed and serial and details.get("state") == "device":
        summary["selected_endpoint_sha256"] = hashlib.sha256(serial.encode("utf-8")).hexdigest()
    prev_snap = db.execute(
        """SELECT os_version, os_build, security_patch
           FROM discovery_snapshots
           WHERE device_id = ? AND epoch_id = ?
           ORDER BY observed_at DESC, rowid DESC LIMIT 1""",
        (device_id, epoch_id),
    ).fetchone()
    db.execute(
        """INSERT INTO discovery_snapshots
           (id, device_id, epoch_id, observed_at, source, connection_state, transport,
            os_version, os_build, api_level, security_patch, locale, timezone, battery, summary_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (f"ds-{uuid.uuid4().hex[:12]}", device_id, epoch_id, ts,
         source,
         str(details.get("state") or "unknown"), str(details.get("transport") or ""),
         new_os_ver, new_os_build,
         str(details.get("api") or ""), new_sec_patch,
         str(details.get("locale") or ""), str(details.get("timezone") or ""),
         details.get("battery"), json.dumps(summary)),
    )
    if prev_snap:
        prev_os_ver = str(prev_snap["os_version"] or "").strip()
        prev_os_build = str(prev_snap["os_build"] or "").strip()
        prev_sec_patch = str(prev_snap["security_patch"] or "").strip()
        os_diffs = []
        if prev_os_ver and new_os_ver.strip() and prev_os_ver != new_os_ver.strip():
            os_diffs.append(f"{os_label} {prev_os_ver} → {new_os_ver.strip()}")
        if prev_os_build and new_os_build.strip() and prev_os_build != new_os_build.strip():
            os_diffs.append(f"build {prev_os_build} → {new_os_build.strip()}")
        if prev_sec_patch and new_sec_patch.strip() and prev_sec_patch != new_sec_patch.strip():
            os_diffs.append(f"security patch {prev_sec_patch} → {new_sec_patch.strip()}")
        if os_diffs:
            prev_label = " / ".join(x for x in (prev_os_ver, prev_sec_patch or prev_os_build) if x) or "unknown"
            new_label = " / ".join(x for x in (new_os_ver.strip(), new_sec_patch.strip() or new_os_build.strip()) if x) or "unknown"
            os_summary = f"OS updated ({', '.join(os_diffs)})"
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'discovery', ?, 'os_updated', ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", device_id, epoch_id, ts, ts, source, os_summary,
                 json.dumps({
                     "prev_os_version": prev_os_ver,
                     "os_version": new_os_ver.strip(),
                     "prev_os_build": prev_os_build,
                     "os_build": new_os_build.strip(),
                     "prev_security_patch": prev_sec_patch,
                     "security_patch": new_sec_patch.strip(),
                     "observed_at": ts,
                 })),
            )
            db.execute(
                """INSERT INTO review_tasks
                   (id, device_id, epoch_id, app_package, task_type, status, title, detail, created_at)
                   VALUES (?, ?, ?, '', 'os_version_change', 'pending', ?, ?, ?)""",
                (f"rt-{uuid.uuid4().hex[:12]}", device_id, epoch_id,
                 f"OS updated: {prev_label} → {new_label}",
                 f"Detected {', '.join(os_diffs)} during {scan_label} at {ts}. Confirm when this update was installed to record it in Journal.",
                 ts),
            )
    _observed_origin = classify_device_origin(
        serial,
        transport=str(details.get("transport") or ""),
        props=details,
        is_synthetic=bool(details.get("is_synthetic")),
    )
    _upsert_observed_config(db, device_id, epoch_id, {
        "model": details.get("model", ""),
        "manufacturer": details.get("manufacturer", ""),
        "platform": platform_val,
        "form_factor": "virtual" if _observed_origin in {"virtual", "synthetic"} else "physical",
        "os_version": new_os_ver,
        "os_build": new_os_build,
        "api_level": details.get("api", ""),
        "security_patch": new_sec_patch,
        "locale": details.get("locale", ""),
        "timezone": details.get("timezone", ""),
        "transport": details.get("transport", ""),
    }, ts)

    defs = action_catalog.definitions(wb.RESEARCH)
    by_pkg = {d["package"]: d for d in defs.values()}
    for pkg in details.get("packages") or []:
        pkg_name = str(pkg.get("package") or "").strip()
        if not pkg_name:
            continue
        ver = str(pkg.get("app_version") or "")
        build = str(pkg.get("app_build") or "")
        cat = by_pkg.get(pkg_name)
        if not cat:
            compat = "unsupported"
        elif not ver:
            compat = "unknown"
        elif ver == cat["version"]:
            compat = "matched"
        else:
            compat = "mismatch"
        change = pkg.get("change") or {}
        prev_row = db.execute(
            "SELECT version_name, version_code FROM app_installations WHERE device_id = ? AND epoch_id = ? AND package = ?",
            (device_id, epoch_id, pkg_name),
        ).fetchone()
        changed_now = bool(prev_row and prev_row["version_name"] and ver and prev_row["version_name"] != ver)
        db.execute(
            """INSERT INTO app_installations
               (id, device_id, epoch_id, package, app_name, kind, version_name, version_code,
                installed_at, updated_at, first_observed_at, last_observed_at,
                previous_version, previous_build, change_detected_at, compatibility_state, regression_state)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(device_id, epoch_id, package) DO UPDATE SET
                 app_name = excluded.app_name,
                 kind = COALESCE(NULLIF(excluded.kind, ''), app_installations.kind),
                 version_name = excluded.version_name,
                 version_code = excluded.version_code,
                 installed_at = COALESCE(NULLIF(excluded.installed_at, ''), app_installations.installed_at),
                 updated_at = COALESCE(NULLIF(excluded.updated_at, ''), app_installations.updated_at),
                 last_observed_at = excluded.last_observed_at,
                 previous_version = COALESCE(NULLIF(excluded.previous_version, ''), app_installations.previous_version),
                 previous_build = COALESCE(NULLIF(excluded.previous_build, ''), app_installations.previous_build),
                 change_detected_at = COALESCE(NULLIF(excluded.change_detected_at, ''), app_installations.change_detected_at),
                 compatibility_state = excluded.compatibility_state,
                 regression_state = CASE WHEN ? THEN 'review_required' ELSE app_installations.regression_state END""",
            (f"ai-{uuid.uuid4().hex[:12]}", device_id, epoch_id, pkg_name,
             str(pkg.get("name") or pkg_name), str(pkg.get("kind") or ""),
             ver, build, str(pkg.get("installed_at") or ""), str(pkg.get("updated_at") or ""),
             ts, ts, str(change.get("previous_version") or (prev_row["version_name"] if changed_now else "")),
             str(change.get("previous_build") or (prev_row["version_code"] if changed_now else "")),
             str(change.get("observed_at") or (ts if changed_now else "")),
             compat, "review_required" if (changed_now or change) else "none", 1 if changed_now else 0),
        )
        if changed_now and pkg_name in tracked:
            adb_updated_at = str(pkg.get("updated_at") or "").strip()
            app_display_name = str(tracked[pkg_name] or pkg.get("name") or pkg_name)
            prev_ver = str(prev_row["version_name"] or "")
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'discovery', ?, 'app_updated', ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", device_id, epoch_id, ts, ts, source, pkg_name,
                 f"{app_display_name} changed from {prev_ver} to {ver}",
                 json.dumps({
                     "previous_version": prev_ver,
                     "current_version": ver,
                     "adb_updated_at": adb_updated_at,
                     "observed_at": ts,
                 })),
            )
            upd_hint = f" ADB lastUpdateTime: {adb_updated_at}." if adb_updated_at else ""
            db.execute(
                """INSERT INTO review_tasks
                   (id, device_id, epoch_id, app_package, task_type, status, title, detail, created_at)
                   VALUES (?, ?, ?, ?, 'version_drift', 'pending', ?, ?, ?)""",
                (f"rt-{uuid.uuid4().hex[:12]}", device_id, epoch_id, pkg_name,
                 f"App updated: {app_display_name} {prev_ver} → {ver}",
                 f"Observed version changed from {prev_ver} to {ver} (compatibility: {compat}).{upd_hint}", ts),
            )

    if is_new:
        db.execute(
            """INSERT INTO activity_events
               (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                source, actor, activity_type, summary, details_json)
               VALUES (?, ?, ?, ?, '+00:00', ?, 'discovery', ?, 'device_prepared', ?, ?)""",
            (f"ev-{uuid.uuid4().hex[:12]}", device_id, epoch_id, ts, ts, source,
             f"Discovered and registered {details.get('model', 'device')} ({serial})",
             json.dumps({"transport": details.get("transport", ""), "os_version": new_os_ver, "android": details.get("android", "")})),
        )
    db.execute(
        "INSERT OR IGNORE INTO entity_versions(entity_type, entity_id, version, updated_at) VALUES ('device', ?, 1, ?)",
        (device_id, ts),
    )


def record_identity_ambiguity(db, serial: str, transport: str, model: str, props: dict,
                              matched_ids: list[str], ts: str) -> None:
    existing = db.execute(
        "SELECT id FROM device_reconciliations WHERE candidate_serial = ? AND status = 'pending'",
        (serial,),
    ).fetchone()
    if existing:
        return
    rec_id = f"rec-{uuid.uuid4().hex[:12]}"
    db.execute(
        """INSERT INTO device_reconciliations
           (id, candidate_serial, candidate_transport, candidate_model, candidate_props_json,
            matched_device_ids_json, status, created_at)
           VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)""",
        (rec_id, serial, transport, model, json.dumps(props, ensure_ascii=False),
         json.dumps(matched_ids), ts),
    )
    db.execute(
        """INSERT INTO review_tasks
           (id, device_id, task_type, status, title, detail, created_at)
           VALUES (?, '', 'identity_ambiguity', 'pending', ?, ?, ?)""",
        (f"rt-{uuid.uuid4().hex[:12]}", f"Identity reconciliation required for {model} ({serial})",
         "Hardware serial was generic or conflicted with existing device aliases. Confirm link or register as new asset.", ts),
    )


def index_run_records(db, run_id: str, run: dict, ts: str, *, job_id="", execution_state=None) -> None:
    """Index run evidence artifacts and run_attempts idempotently."""
    dev_id = str(run.get("device_id") or "")
    epoch_id = str(run.get("epoch_id") or "")
    if dev_id and not epoch_id:
        epoch_id = migrations.ensure_device_epoch(db, dev_id, created_by="run_import")
    for art in run.get("artifacts") or []:
        fname = str(art.get("name") or "")
        if not fname:
            continue
        exists = db.execute(
            "SELECT 1 FROM evidence_artifacts WHERE run_id = ? AND filename = ?", (run_id, fname)
        ).fetchone()
        if not exists:
            db.execute(
                """INSERT INTO evidence_artifacts
                   (id, device_id, epoch_id, run_id, filename, relative_path, absolute_path,
                    evidence_type, file_size, sha256, created_at, recorded_at, source, integrity_status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'run_import', 'unverified')""",
                (f"evd-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, run_id, fname, fname,
                 str(art.get("path") or ""), str(art.get("kind") or "File"), int(art.get("size") or 0),
                 str(art.get("sha256") or ""), str(run.get("started") or ts), ts),
            )
    if job_id:
        attempts = list(db.execute("SELECT id, run_id FROM run_attempts WHERE job_id = ?", (job_id,)))
        if len(attempts) != 1 or attempts[0]["run_id"] not in {"", run_id}:
            raise ValueError("The job has no unique attempt available for this run.")
        attempt_id = attempts[0]["id"]
        db.execute("UPDATE run_attempts SET run_id = ? WHERE id = ?", (run_id, attempt_id))
    else:
        attempts = list(db.execute("SELECT id FROM run_attempts WHERE run_id = ?", (run_id,)))
        attempt = observations.attempt_for_run(attempts, run.get("attempt_id", ""))
        attempt_id = attempt["id"] if attempt else ""
    if not attempts:
        cases = run.get("case_rows") or []
        attempt_id = f"ra-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO run_attempts
               (id, run_id, attempt_number, device_id, epoch_id, template_id, template_revision,
                execution_state, observation_state, review_state, started_at, ended_at, summary)
               VALUES (?, ?, 1, ?, ?, ?, ?, ?, 'not_checked', 'pending', ?, ?, ?)""",
            (attempt_id, run_id, dev_id, epoch_id,
             str(run.get("template_id") or ""), int(run.get("template_revision") or 0),
             execution_state or "completed", str(run.get("started") or ts), str(run.get("ended") or ""),
             f"Imported {run.get('app_name', 'Run')} ({len(cases)} step rows)"),
        )
    if attempt_id and execution_state:
        db.execute("UPDATE run_attempts SET execution_state = ? WHERE id = ?", (execution_state, attempt_id))
    run["attempt_id"] = attempt_id
    if dev_id and epoch_id:
        has_ev = db.execute("SELECT 1 FROM activity_events WHERE run_id = ? AND device_id = ? LIMIT 1", (run_id, dev_id)).fetchone()
        if not has_ev:
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, run_id, summary)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'puma', 'puma_runner', 'other', ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, str(run.get("started") or ts), ts,
                 str(run.get("app_package") or ""), run_id,
                 f"PUMA run: {run.get('app_name', 'App')} ({run.get('run_label', run_id[:8])})"),
            )


def _next_asset_tag(db) -> str:
    rows = db.execute("SELECT data FROM device_profiles").fetchall()
    highest = 0
    for r in rows:
        tag = str(json.loads(r["data"] or "{}").get("asset_tag") or "")
        m = re.fullmatch(r"PF-(\d{3,})", tag.strip().upper())
        if m:
            highest = max(highest, int(m.group(1)))
    return f"PF-{highest + 1:03d}"


def _hydrate_persona(row) -> dict:
    item = dict(row)
    raw_handles = item.pop("handles_json", "{}") or "{}"
    try:
        parsed = json.loads(raw_handles)
    except ValueError:
        parsed = {}
    item["handles"] = parsed if isinstance(parsed, dict) else {}
    return item


def _normalize_persona_handles(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError as err:
            raise ValueError("Persona handles must be a valid JSON object.") from err
    if not isinstance(raw, dict):
        raise ValueError("Persona handles must be a JSON object keyed by app package or platform.")
    reject_secrets(raw)
    _reject_safety_weakening(raw, context="test persona handles")
    cleaned: dict[str, Any] = {}
    for key, val in raw.items():
        k = str(key).strip()
        if not k or val is None:
            continue
        if isinstance(val, str):
            s = val.strip()[:200]
            if s:
                cleaned[k] = s
        elif isinstance(val, dict):
            sub = {}
            for sk, sv in val.items():
                sk_s = str(sk).strip()
                if sk_s and sv is not None and str(sv).strip():
                    sub[sk_s] = str(sv).strip()[:200]
            if sub:
                cleaned[k] = sub
        else:
            raise ValueError(f"Persona handle for '{k}' must be a string or object.")
    return cleaned


def list_personas() -> list[dict]:
    """List all configured synthetic test personas."""
    with wb.transaction() as db:
        rows = db.execute(
            """SELECT tp.*, COALESCE(d.alias, '') AS default_device_alias
               FROM test_personas tp
               LEFT JOIN devices d ON d.id = tp.default_device_id
               ORDER BY tp.name COLLATE NOCASE"""
        ).fetchall()
    return [_hydrate_persona(r) for r in rows]


def save_persona(body: dict) -> dict:
    """Create or update a reusable synthetic test persona without storing secrets."""
    reject_secrets(body)
    _reject_safety_weakening(body, context="test persona")
    name = str(body.get("name") or "").strip()
    if not name or len(name) > 80:
        raise ValueError("Enter a persona name of 1–80 characters.")
    notes = str(body.get("notes") or "").strip()[:1200]
    default_device_id = str(body.get("default_device_id") or "").strip()
    raw_handles = body.get("handles") if "handles" in body else body.get("handles_json")
    handles = _normalize_persona_handles(raw_handles)
    actor = str(body.get("actor") or "practitioner").strip()[:80]
    ts = wb.now()
    persona_id = str(body.get("id") or "").strip()

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if default_device_id and not db.execute("SELECT 1 FROM devices WHERE id = ?", (default_device_id,)).fetchone():
            raise LookupError("Default device not found.")
        dup = db.execute(
            "SELECT id FROM test_personas WHERE name = ? AND id != ?",
            (name, persona_id),
        ).fetchone()
        if dup:
            raise ValueError(f"A test persona named '{name}' already exists.")

        is_update = False
        if persona_id:
            existing = db.execute("SELECT * FROM test_personas WHERE id = ?", (persona_id,)).fetchone()
            if not existing:
                raise LookupError("Test persona not found.")
            exp = body.get("expected_version")
            if exp is not None and int(exp) != existing["version"]:
                raise wb.ConflictError(
                    f"Test persona was updated (v{existing['version']} vs v{exp}). Reload before saving.",
                    _hydrate_persona(existing),
                )
            is_update = True
            db.execute(
                """UPDATE test_personas
                   SET name = ?, notes = ?, default_device_id = ?, handles_json = ?,
                       updated_at = ?, version = version + 1
                   WHERE id = ?""",
                (name, notes, default_device_id, json.dumps(handles, ensure_ascii=False), ts, persona_id),
            )
        else:
            persona_id = f"per-{uuid.uuid4().hex[:12]}"
            db.execute(
                """INSERT INTO test_personas
                   (id, name, notes, default_device_id, handles_json, created_at, updated_at, version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1)""",
                (persona_id, name, notes, default_device_id, json.dumps(handles, ensure_ascii=False), ts, ts),
            )

        # Log activity on default device and any devices assigned to this persona
        affected_devices: set[str] = set()
        if default_device_id:
            affected_devices.add(default_device_id)
        for prow in db.execute("SELECT device_id, data FROM device_profiles").fetchall():
            try:
                pdata = json.loads(prow["data"] or "{}")
            except ValueError:
                pdata = {}
            if isinstance(pdata, dict) and pdata.get("persona_id") == persona_id:
                affected_devices.add(prow["device_id"])
        action_verb = "Updated" if is_update else "Created"
        for dev_id in sorted(affected_devices):
            ep_id = migrations.ensure_device_epoch(db, dev_id)
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'setting_changed', ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", dev_id, ep_id, ts, ts, actor,
                 f"{action_verb} test persona '{name}'",
                 json.dumps({"persona_id": persona_id, "persona_name": name, "handle_apps": sorted(handles.keys())}, ensure_ascii=False)),
            )
        row = db.execute(
            """SELECT tp.*, COALESCE(d.alias, '') AS default_device_alias
               FROM test_personas tp
               LEFT JOIN devices d ON d.id = tp.default_device_id
               WHERE tp.id = ?""",
            (persona_id,),
        ).fetchone()
    return _hydrate_persona(row)


def delete_persona(persona_id: str) -> dict:
    """Delete a test persona and cleanly detach future associations without modifying historical snapshots."""
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT * FROM test_personas WHERE id = ?", (persona_id,)).fetchone()
        if not existing:
            raise LookupError("Test persona not found.")
        pname = existing["name"]
        for prow in db.execute("SELECT device_id, data FROM device_profiles").fetchall():
            try:
                pdata = json.loads(prow["data"] or "{}")
            except ValueError:
                pdata = {}
            if isinstance(pdata, dict) and pdata.get("persona_id") == persona_id:
                pdata.pop("persona_id", None)
                db.execute("UPDATE device_profiles SET data = ? WHERE device_id = ?",
                           (json.dumps(pdata, ensure_ascii=False), prow["device_id"]))
                _bump_version(db, "device", prow["device_id"], ts)
                ep_id = migrations.ensure_device_epoch(db, prow["device_id"])
                db.execute(
                    """INSERT INTO activity_events
                       (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                        source, actor, activity_type, summary, details_json)
                       VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'setting_changed', ?, ?)""",
                    (f"ev-{uuid.uuid4().hex[:12]}", prow["device_id"], ep_id, ts, ts,
                     f"Detached deleted test persona '{pname}'",
                     json.dumps({"deleted_persona_id": persona_id, "persona_name": pname}, ensure_ascii=False)),
                )
        db.execute("UPDATE contact_bindings SET target_persona_id = '' WHERE target_persona_id = ?", (persona_id,))
        db.execute("DELETE FROM test_personas WHERE id = ?", (persona_id,))
    return {"ok": True, "deleted_id": persona_id}


def register_device(body: dict) -> dict:
    """Register a physical or virtual device manually without requiring ADB."""
    reject_secrets(body)
    _reject_safety_weakening(body, context="device registration")
    alias = str(body.get("alias") or "").strip()
    if not alias or len(alias) > 80:
        raise ValueError("Enter a friendly device name of 1–80 characters.")
    platform = str(body.get("platform") or "android").strip().lower()
    if platform not in {"android", "ios"}:
        raise ValueError("Platform must be android or ios.")
    form_factor = str(body.get("form_factor") or "physical").strip().lower()
    if form_factor not in {"physical", "virtual"}:
        raise ValueError("Device type must be physical or virtual.")

    validated_defaults = None
    if "defaults" in body and body["defaults"] is not None:
        validated_defaults = validate_device_defaults(body["defaults"])
    persona_id = str(body.get("persona_id") or "").strip()

    device_id = f"pf-{uuid.uuid4().hex[:12]}"
    ts = wb.now()
    serial = str(body.get("serial") or "").strip()
    epoch_id = f"ep-{uuid.uuid4().hex[:12]}"
    os_ver = str(body.get("os_version") or "").strip()
    os_build = str(body.get("os_build") or "").strip()
    sec_patch = str(body.get("security_patch") or "").strip()

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        persona_row = None
        if persona_id:
            persona_row = db.execute("SELECT * FROM test_personas WHERE id = ?", (persona_id,)).fetchone()
            if not persona_row:
                raise LookupError("Test persona not found.")
        asset_tag = str(body.get("asset_tag") or "").strip() or _next_asset_tag(db)
        raw_origin_req = str(body.get("device_origin") or "").strip().lower()
        raw_prov_req = str(body.get("origin_provenance") or "").strip().lower()
        if raw_origin_req == "physical" or raw_prov_req in {"adb_discovery", "ios_discovery", "xcrun_discovery"}:
            raise PermissionError("Physical device origin can only be established by live hardware discovery.")
        is_synthetic = bool(body.get("is_synthetic"))
        if not is_synthetic and (
            raw_origin_req == "synthetic"
            or str(body.get("transport") or "").strip() == "Simulated fixture"
            or raw_prov_req == "synthetic_fixture"
        ):
            raise ValueError("Conflicting synthetic/manual device origin fields.")
        default_transport = "Simulated fixture" if is_synthetic else "Manual registration"
        default_state = "device" if is_synthetic else "unknown"
        device_origin = "synthetic" if is_synthetic else "unknown"
        origin_provenance = "synthetic_fixture" if is_synthetic else "manual_registration"
        if serial and not is_synthetic:
            existing_dev = db.execute("SELECT id, alias FROM devices WHERE serial = ?", (serial,)).fetchone()
            if existing_dev:
                raise wb.ConflictError(
                    f"Serial '{serial}' is already registered to device '{existing_dev['alias']}'.",
                    {"device_id": existing_dev["id"], "alias": existing_dev["alias"]},
                )
        details = {
            "state": default_state,
            "transport": default_transport if is_synthetic else str(body.get("transport") or default_transport).strip(),
            "platform": platform,
            "form_factor": "virtual" if is_synthetic else form_factor,
            "is_synthetic": is_synthetic,
            "device_origin": device_origin,
            "origin_provenance": origin_provenance,
            "manufacturer": str(body.get("manufacturer") or "").strip(),
            "model": str(body.get("model") or alias).strip(),
            "android": os_ver if platform == "android" else "",
            "os_version": os_ver,
            "android_build": os_build,
            "security_patch": sec_patch,
            "locale": str(body.get("locale") or "").strip(),
            "timezone": str(body.get("timezone") or "").strip(),
            "packages": [],
            "package_inventory_complete": False,
        }
        last_seen_initial = ts if is_synthetic else ""
        db.execute("INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                   (device_id, serial, alias, last_seen_initial, json.dumps(details, ensure_ascii=False)))
        db.execute(
            "INSERT INTO device_assets VALUES (?, ?, ?, ?)",
            (device_id, str(body.get("category") or ("Virtual device" if form_factor == "virtual" else "Research phone")).strip()[:80],
             str(body.get("notes") or "").strip()[:1200], ts),
        )
        profile: dict[str, Any] = {
            k: str(body.get(k) or "").strip()
            for k in ("custodian", "location", "purpose", "vault_reference")
            if str(body.get(k) or "").strip()
        }
        profile["asset_tag"] = asset_tag[:70]
        if str(body.get("primary_account") or "").strip():
            profile["account"] = str(body.get("primary_account")).strip()[:160]
        if persona_id:
            profile["persona_id"] = persona_id
        if validated_defaults:
            profile["defaults"] = validated_defaults
        db.execute("INSERT INTO device_profiles VALUES (?, ?)", (device_id, json.dumps(profile, ensure_ascii=False)))
        db.execute(
            """INSERT INTO device_epochs
               (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, os_build, security_patch, created_by)
               VALUES (?, ?, 1, 'Lifecycle 1 — Initial configuration', 'Manual registration', ?, 1, ?, ?, ?, 'practitioner')""",
            (epoch_id, device_id, ts, os_ver, os_build, sec_patch),
        )
        if serial:
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'manual_serial', ?, 1, ?, ?, 'Entered at device registration')""",
                (f"al-{uuid.uuid4().hex[:12]}", device_id, serial, ts, ts),
            )
        manual_cfg = {
            "asset_tag": asset_tag, "platform": platform, "form_factor": form_factor,
            "manufacturer": details["manufacturer"], "model": details["model"],
            "os_version": os_ver, "os_build": os_build, "security_patch": sec_patch,
            "locale": details["locale"], "timezone": details["timezone"],
            "location": profile.get("location", ""), "custodian": profile.get("custodian", ""),
            "purpose": profile.get("purpose", ""), "notes": str(body.get("notes") or "").strip(),
        }
        upsert_manual_config(db, device_id, epoch_id, manual_cfg, ts, actor=str(body.get("actor") or "practitioner"))
        if profile.get("account") or profile.get("vault_reference"):
            db.execute(
                """INSERT INTO accounts
                   (id, device_id, epoch_id, scope, platform, display_name, login_identifier,
                    vault_reference, status, created_at, updated_at, version)
                   VALUES (?, ?, ?, 'primary_device', ?, ?, ?, ?, 'not_checked', ?, ?, 1)""",
                (f"ac-{uuid.uuid4().hex[:12]}", device_id, epoch_id, platform,
                 profile.get("account", ""), profile.get("account", ""), profile.get("vault_reference", ""), ts, ts),
            )
        db.execute(
            """INSERT INTO activity_events
               (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                source, actor, activity_type, summary, details_json)
               VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'device_prepared', ?, ?)""",
            (f"ev-{uuid.uuid4().hex[:12]}", device_id, epoch_id, ts, ts,
             str(body.get("actor") or "practitioner"),
             f"Registered device {asset_tag} ({alias})",
             json.dumps({
                 "platform": platform,
                 "form_factor": form_factor,
                 "model": details["model"],
                 **({"persona_id": persona_id, "persona_name": persona_row["name"]} if persona_row else {}),
             }, ensure_ascii=False)),
        )
        _bump_version(db, "device", device_id, ts)
    return get_device_workspace(device_id)


def update_device_config(device_id: str, body: dict) -> dict:
    """Update device label and manual configuration fields with optimistic concurrency."""
    reject_secrets(body)
    _reject_safety_weakening(body, context="device configuration")
    immutable_keys = {"is_synthetic", "device_origin", "origin_provenance", "transport", "state"}
    bad_immutable = sorted(k for k in immutable_keys if k in body)
    if bad_immutable:
        raise PermissionError(
            f"Device origin and discovery state cannot be modified via profile editing ({', '.join(bad_immutable)})."
        )
    validated_defaults = None
    has_defaults = "defaults" in body
    if has_defaults and body["defaults"] is not None:
        validated_defaults = validate_device_defaults(body["defaults"])
    ts = wb.now()
    actor = str(body.get("actor") or "practitioner").strip()[:80]
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        dev = db.execute("SELECT * FROM devices WHERE id = ?", (device_id,)).fetchone()
        if not dev:
            raise LookupError("Device not found.")
        ver_row = db.execute(
            "SELECT version FROM entity_versions WHERE entity_type = 'device' AND entity_id = ?", (device_id,)
        ).fetchone()
        current_ver = ver_row["version"] if ver_row else 1
        expected_ver = body.get("expected_version")
        if expected_ver is not None and int(expected_ver) != current_ver:
            raise wb.ConflictError(
                f"Device record was updated (version {current_ver} vs your {expected_ver}). Review current values before saving.",
                {"version": current_ver, "alias": dev["alias"]},
            )
        alias = str(body.get("alias") or dev["alias"]).strip()
        if not alias or len(alias) > 80:
            raise ValueError("Enter a device label of 1–80 characters.")
        db.execute("UPDATE devices SET alias = ? WHERE id = ?", (alias, device_id))
        ep_id = str(body.get("epoch_id") or "") or migrations.ensure_device_epoch(db, device_id)
        if "category" in body or "notes" in body:
            old_asset = db.execute("SELECT category, notes FROM device_assets WHERE device_id = ?", (device_id,)).fetchone()
            cat = str(body.get("category") if "category" in body else (old_asset["category"] if old_asset else "")).strip()[:80]
            notes = str(body.get("notes") if "notes" in body else (old_asset["notes"] if old_asset else "")).strip()[:1200]
            db.execute("""INSERT INTO device_assets VALUES (?, ?, ?, ?) ON CONFLICT(device_id)
                        DO UPDATE SET category=excluded.category, notes=excluded.notes, updated=excluded.updated""",
                       (device_id, cat, notes, ts))
        prof_row = db.execute("SELECT data FROM device_profiles WHERE device_id = ?", (device_id,)).fetchone()
        prof = json.loads(prof_row["data"] or "{}") if prof_row else {}
        for k in ("asset_tag", "custodian", "location", "purpose", "account", "vault_reference"):
            if k in body:
                val = str(body.get(k) or "").strip()
                if val:
                    prof[k] = val[:160]
                else:
                    prof.pop(k, None)

        if "persona_id" in body:
            new_pid = str(body.get("persona_id") or "").strip()
            old_pid = str(prof.get("persona_id") or "")
            if new_pid:
                prow = db.execute("SELECT * FROM test_personas WHERE id = ?", (new_pid,)).fetchone()
                if not prow:
                    raise LookupError("Test persona not found.")
                prof["persona_id"] = new_pid
                if new_pid != old_pid:
                    db.execute(
                        """INSERT INTO activity_events
                           (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                            source, actor, activity_type, summary, details_json)
                           VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'setting_changed', ?, ?)""",
                        (f"ev-{uuid.uuid4().hex[:12]}", device_id, ep_id, ts, ts, actor,
                         f"Assigned test persona '{prow['name']}'",
                         json.dumps({"persona_id": new_pid, "persona_name": prow["name"]}, ensure_ascii=False)),
                    )
            else:
                prof.pop("persona_id", None)
                if old_pid:
                    db.execute(
                        """INSERT INTO activity_events
                           (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                            source, actor, activity_type, summary, details_json)
                           VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'setting_changed', ?, ?)""",
                        (f"ev-{uuid.uuid4().hex[:12]}", device_id, ep_id, ts, ts, actor,
                         "Cleared assigned test persona",
                         json.dumps({"previous_persona_id": old_pid}, ensure_ascii=False)),
                    )

        if has_defaults:
            if validated_defaults:
                prof["defaults"] = validated_defaults
            else:
                prof.pop("defaults", None)
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'setting_changed', ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", device_id, ep_id, ts, ts, actor,
                 "Updated device execution defaults",
                 json.dumps({"defaults": validated_defaults or {}}, ensure_ascii=False)),
            )

        db.execute("INSERT INTO device_profiles VALUES (?, ?) ON CONFLICT(device_id) DO UPDATE SET data=excluded.data",
                   (device_id, json.dumps(prof, ensure_ascii=False)))

        config_updates = body.get("config_fields") if isinstance(body.get("config_fields"), dict) else {}
        for k in CONFIG_LABELS:
            if k in body and k not in config_updates:
                config_updates[k] = str(body.get(k) or "")
        if config_updates:
            upsert_manual_config(db, device_id, ep_id, config_updates, ts, actor=actor)
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'setting_changed', ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", device_id, ep_id, ts, ts, actor,
                 "Updated device configuration fields",
                 json.dumps({k: v for k, v in config_updates.items() if v}, ensure_ascii=False)),
            )
        _bump_version(db, "device", device_id, ts)
    return get_device_workspace(device_id)


def start_device_epoch(device_id: str, body: dict) -> dict:
    """Close current lifecycle period and open a fresh epoch (e.g. after factory reset)."""
    reject_secrets(body)
    label = str(body.get("label") or "").strip()
    reason = str(body.get("reason") or "Factory reset / reprovisioning").strip()
    actor = str(body.get("actor") or "practitioner").strip()
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
            raise LookupError("Device not found.")
        migrations.ensure_device_epoch(db, device_id)
        max_num = db.execute("SELECT MAX(epoch_number) FROM device_epochs WHERE device_id = ?", (device_id,)).fetchone()[0] or 0
        next_num = max_num + 1
        db.execute("UPDATE device_epochs SET is_active = 0, ended_at = ? WHERE device_id = ? AND is_active = 1", (ts, device_id))
        new_id = f"ep-{uuid.uuid4().hex[:12]}"
        ep_label = label or f"Lifecycle {next_num} — {reason[:60]}"
        os_ver = str(body.get("os_version") or "").strip()
        os_build = str(body.get("os_build") or "").strip()
        sec_patch = str(body.get("security_patch") or "").strip()
        notes = str(body.get("notes") or "").strip()
        db.execute(
            """INSERT INTO device_epochs
               (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, os_build, security_patch, created_by, notes)
               VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)""",
            (new_id, device_id, next_num, ep_label, reason, ts, os_ver, os_build, sec_patch, actor, notes),
        )
        db.execute(
            """INSERT INTO activity_events
               (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                source, actor, activity_type, summary, details_json)
               VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'device_reset', ?, ?)""",
            (f"ev-{uuid.uuid4().hex[:12]}", device_id, new_id, ts, ts, actor,
             f"Started Lifecycle {next_num}: {reason}",
             json.dumps({"previous_epoch": max_num, "new_epoch": next_num, "os_version": os_ver, "notes": notes})),
        )
        _bump_version(db, "device", device_id, ts)
    return get_device_workspace(device_id, epoch_id=new_id)


def confirm_version_change_to_journal(device_id: str, body: dict) -> dict:
    """Resolve a pending app/OS version change task and optionally record the confirmed install date in Journal."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object.")
    task_id = str(body.get("task_id") or "").strip()
    if not task_id:
        raise ValueError("Provide task_id.")
    dismiss = bool(body.get("dismiss"))
    installed_at_raw = str(body.get("installed_at") or "").strip()
    note = str(body.get("note") or "").strip()
    ts = wb.now()
    with wb.transaction() as db:
        row = db.execute(
            """SELECT * FROM review_tasks
               WHERE id = ? AND device_id = ? AND task_type IN ('version_drift', 'os_version_change')""",
            (task_id, device_id),
        ).fetchone()
        if not row:
            raise LookupError("Version change task not found for this device.")
        task = dict(row)
        app_info = None
        if task.get("app_package"):
            app_row = db.execute(
                """SELECT app_name, previous_version, version_name, updated_at, change_detected_at
                   FROM app_installations
                   WHERE device_id = ? AND epoch_id = ? AND package = ?""",
                (device_id, task.get("epoch_id") or "", task["app_package"]),
            ).fetchone()
            app_info = dict(app_row) if app_row else None
        ev_details = {}
        ev_type = "os_updated" if task["task_type"] == "os_version_change" else "app_updated"
        ev_row = db.execute(
            """SELECT details_json FROM activity_events
               WHERE device_id = ? AND activity_type = ? AND app_package = ?
               ORDER BY occurred_at DESC, rowid DESC LIMIT 1""",
            (device_id, ev_type, task.get("app_package") or ""),
        ).fetchone()
        if ev_row and ev_row["details_json"]:
            try:
                ev_details = json.loads(ev_row["details_json"])
            except Exception:
                ev_details = {}
        new_status = "dismissed" if dismiss else "resolved"
        db.execute(
            """UPDATE review_tasks
               SET status = ?, resolved_at = ?, resolved_by = 'operator', resolution_note = ?
               WHERE id = ?""",
            (new_status, ts, note or (f"Dismissed by operator" if dismiss else f"Confirmed install date: {installed_at_raw or ts}"), task_id),
        )
        _bump_version(db, "device", device_id, ts)

    entry = None
    if not dismiss:
        import journal_store
        adb_upd = str((app_info or {}).get("updated_at") or ev_details.get("adb_updated_at") or "").strip()
        effective_ts = installed_at_raw or adb_upd or str(task.get("created_at") or ts)
        if task["task_type"] == "os_version_change":
            action_label = "OS updated"
            app_name = "Android OS"
            params = {
                "prev_os_version": ev_details.get("prev_os_version", ""),
                "os_version": ev_details.get("os_version", ""),
                "prev_os_build": ev_details.get("prev_os_build", ""),
                "os_build": ev_details.get("os_build", ""),
                "prev_security_patch": ev_details.get("prev_security_patch", ""),
                "security_patch": ev_details.get("security_patch", ""),
                "confirmed_installed_at": effective_ts,
                "review_task_id": task_id,
            }
        else:
            action_label = "App updated"
            app_name = str((app_info or {}).get("app_name") or task.get("app_package") or "App")
            params = {
                "package": task.get("app_package") or "",
                "previous_version": (app_info or {}).get("previous_version") or ev_details.get("previous_version", ""),
                "current_version": (app_info or {}).get("version_name") or ev_details.get("current_version", ""),
                "adb_updated_at": adb_upd,
                "confirmed_installed_at": effective_ts,
                "review_task_id": task_id,
            }
        desc = f"{task['title']} (installed {effective_ts})"
        entry = journal_store.add_manual_entry({
            "device_id": device_id,
            "device_epoch_id": task.get("epoch_id") or "",
            "app_name": app_name,
            "app_package": task.get("app_package") or "",
            "activity": action_label,
            "intended_activity": desc,
            "parameters": params,
            "started_at": effective_ts,
            "practitioner_outcome": "confirmed",
            "practitioner_note": note or desc,
        })
    return {"ok": True, "task_id": task_id, "dismissed": dismiss, "entry": entry}


def list_reconciliations(status: str = "pending") -> list[dict]:
    with wb.transaction() as db:
        rows = db.execute(
            "SELECT * FROM device_reconciliations" + (" WHERE status = ?" if status else "") + " ORDER BY created_at DESC",
            (status,) if status else (),
        ).fetchall()
        dev_rows = {
            r["id"]: {
                "id": r["id"],
                "alias": r["alias"],
                "serial": r["serial"],
                "model": json.loads(r["details"] or "{}").get("model", ""),
                "manufacturer": json.loads(r["details"] or "{}").get("manufacturer", ""),
            }
            for r in db.execute("SELECT id, alias, serial, details FROM devices").fetchall()
        }
    result = []
    for r in rows:
        item = dict(r)
        item["candidate_props"] = json.loads(item.pop("candidate_props_json", "{}") or "{}")
        matched_ids = json.loads(item.pop("matched_device_ids_json", "[]") or "[]")
        item["matched_device_ids"] = matched_ids
        item["matched_devices"] = [dev_rows[did] for did in matched_ids if did in dev_rows]
        result.append(item)
    return result


def resolve_reconciliation(rec_id: str, body: dict) -> dict:
    action_type = str(body.get("action") or "").strip()
    if action_type not in {"link_existing", "create_new", "dismiss"}:
        raise ValueError("Choose link_existing, create_new, or dismiss.")
    ts = wb.now()
    note = str(body.get("note") or "").strip()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        rec = db.execute("SELECT * FROM device_reconciliations WHERE id = ?", (rec_id,)).fetchone()
        if not rec or rec["status"] != "pending":
            raise LookupError("Pending reconciliation record not found.")
        props = json.loads(rec["candidate_props_json"] or "{}")
        target_id = ""
        if action_type == "link_existing":
            target_id = str(body.get("device_id") or "").strip()
            target_row = db.execute("SELECT details FROM devices WHERE id = ?", (target_id,)).fetchone()
            if not target_row:
                raise ValueError("Selected target device does not exist.")
            target_det = json.loads(target_row["details"] or "{}")
            if bool(target_det.get("is_synthetic") or target_det.get("device_origin") == "synthetic" or target_det.get("transport") == "Simulated fixture"):
                raise PermissionError("Discovered endpoints cannot be linked to a synthetic fixture.")
            _origin_props = {
                k: v
                for k, v in {**target_det, **props}.items()
                if k not in {"is_synthetic", "device_origin", "origin_provenance"}
            }
            resolved_origin = classify_device_origin(
                rec["candidate_serial"],
                transport=str(rec["candidate_transport"] or ""),
                props=_origin_props,
                is_synthetic=False,
            )
            is_ios_rec = (
                str(target_det.get("platform") or "").strip().lower() == "ios"
                or str(props.get("platform") or "").strip().lower() == "ios"
                or str(props.get("origin_provenance") or "").strip().lower() == "ios_discovery"
            )
            rec_prov = "ios_discovery" if is_ios_rec else "adb_discovery"
            target_det["is_synthetic"] = False
            target_det["device_origin"] = resolved_origin
            target_det["form_factor"] = "virtual" if resolved_origin == "virtual" else "physical"
            target_det["origin_provenance"] = rec_prov
            target_det["transport"] = rec["candidate_transport"]
            target_det["state"] = "device"
            ep_id = migrations.ensure_device_epoch(db, target_id)
            rec_alias_type = "hardware_serial" if is_ios_rec else "adb_serial"
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                   ON CONFLICT(alias_type, alias_value) DO UPDATE SET device_id = excluded.device_id, confirmed = 1, last_seen = excluded.last_seen""",
                (f"al-{uuid.uuid4().hex[:12]}", target_id, rec_alias_type, rec["candidate_serial"], ts, ts, note or "Operator reconciled"),
            )
            db.execute(
                "UPDATE devices SET serial = ?, last_seen = ?, details = ? WHERE id = ?",
                (rec["candidate_serial"], ts, json.dumps(target_det, ensure_ascii=False), target_id),
            )
            db.execute(
                """INSERT INTO discovery_snapshots
                   (id, device_id, epoch_id, observed_at, source, connection_state, transport,
                    os_version, os_build, api_level, security_patch, locale, timezone, battery, summary_json)
                   VALUES (?, ?, ?, ?, ?, 'device', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"ds-{uuid.uuid4().hex[:12]}", target_id, ep_id, ts, rec_prov,
                 str(rec["candidate_transport"] or ""),
                 str(target_det.get("os_version") or target_det.get("android") or ""),
                 str(target_det.get("os_build") or ""),
                 str(target_det.get("api") or ""),
                 str(target_det.get("security_patch") or ""),
                 str(target_det.get("locale") or ""),
                 str(target_det.get("timezone") or ""),
                 target_det.get("battery"),
                 json.dumps({
                     "model": target_det.get("model", ""),
                     "manufacturer": target_det.get("manufacturer", ""),
                     **({"coredevice_id": str(props.get("coredevice_id") or "")} if is_ios_rec and props.get("coredevice_id") else {}),
                     "selected_endpoint_sha256": hashlib.sha256(rec["candidate_serial"].encode("utf-8")).hexdigest(),
                 })),
            )
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'device_prepared', ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", target_id, ep_id, ts, ts,
                 f"Confirmed identity link for endpoint {rec['candidate_serial']}", json.dumps({"note": note})),
            )
        elif action_type == "create_new":
            obs_hw = str(props.get("hardware") or "").strip()
            if obs_hw and obs_hw.casefold() not in wb.GENERIC_SERIALS:
                existing_hw = db.execute(
                    """SELECT d.id, d.alias FROM devices d
                       JOIN device_identifier_aliases a ON a.device_id = d.id
                       WHERE a.alias_type = 'hardware_serial' AND a.alias_value = ? LIMIT 1""",
                    (obs_hw,),
                ).fetchone()
                if existing_hw:
                    raise wb.ConflictError(
                        f"Hardware serial '{obs_hw}' already belongs to '{existing_hw['alias']}'. Associate this endpoint with the existing profile instead of creating a duplicate.",
                        {"device_id": existing_hw["id"], "alias": existing_hw["alias"]},
                    )
            target_id = wb.fingerprint(f"manual-{rec['candidate_serial']}-{uuid.uuid4().hex[:8]}")
            alias = str(body.get("alias") or rec["candidate_model"] or "Reconciled device").strip()[:80]
            _origin_props = {
                k: v
                for k, v in props.items()
                if k not in {"is_synthetic", "device_origin", "origin_provenance"}
            }
            resolved_origin = classify_device_origin(
                rec["candidate_serial"],
                transport=str(rec["candidate_transport"] or ""),
                props=_origin_props,
                is_synthetic=False,
            )
            is_ios_new = (
                str(props.get("platform") or "").strip().lower() == "ios"
                or str(props.get("origin_provenance") or "").strip().lower() == "ios_discovery"
            )
            new_prov = "ios_discovery" if is_ios_new else "adb_discovery"
            props["state"] = "device"
            props["transport"] = rec["candidate_transport"]
            props["is_synthetic"] = False
            props["device_origin"] = resolved_origin
            props["form_factor"] = "virtual" if resolved_origin == "virtual" else "physical"
            props["origin_provenance"] = new_prov
            db.execute("INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                       (target_id, rec["candidate_serial"], alias, ts, json.dumps(props)))
            record_discovery_for_device(
                db, target_id, rec["candidate_serial"], props, ts, {},
                hardware_serial=rec["candidate_serial"] if is_ios_new else "",
                origin_provenance=new_prov,
                coredevice_id=str(props.get("coredevice_id") or "") if is_ios_new else "",
                selected_endpoint_observed=True,
            )
        db.execute(
            "UPDATE device_reconciliations SET status = ?, resolved_at = ?, resolution_note = ? WHERE id = ?",
            ("resolved" if action_type != "dismiss" else "dismissed", ts, note, rec_id),
        )
        db.execute(
            "UPDATE review_tasks SET status = 'resolved', resolved_at = ?, resolution_note = ? WHERE task_type = 'identity_ambiguity' AND status = 'pending' AND detail LIKE ?",
            (ts, note or action_type, f"%{rec['candidate_serial']}%"),
        )
    return {"ok": True, "device_id": target_id}


def list_accounts(device_id: str | None = None, epoch_id: str | None = None) -> list[dict]:
    with wb.transaction() as db:
        clauses, params = [], []
        if device_id is not None:
            clauses.append("device_id = ?")
            params.append(device_id)
        if epoch_id is not None:
            clauses.append("epoch_id = ?")
            params.append(epoch_id)
        sql = "SELECT * FROM accounts" + (" WHERE " + " AND ".join(clauses) if clauses else "") + " ORDER BY scope, app_package, display_name"
        accts = [dict(r) for r in db.execute(sql, params).fetchall()]
        bindings = [dict(r) for r in db.execute("SELECT * FROM contact_bindings ORDER BY exact_display_name").fetchall()]
        by_owner: dict[str, list[dict]] = {}
        for b in bindings:
            by_owner.setdefault(b["owner_account_id"], []).append(b)
        for a in accts:
            is_confirmed = a.get("status") == "login_confirmed"
            a["configured"] = True
            a["expected"] = True
            a["observed_active"] = is_confirmed
            a["login_confirmed"] = is_confirmed
            a["contacts"] = by_owner.get(a["id"], [])
    return accts


def delete_account(account_id: str) -> dict:
    """Remove a future account entry cleanly without modifying historical runs or snapshots."""
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        acct = db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not acct:
            raise LookupError("Account not found.")
        dev_id = acct["device_id"]
        ep_id = acct["epoch_id"]
        pkg = acct["app_package"]
        scope = acct["scope"]
        label = acct["display_name"] or acct["login_identifier"] or account_id

        db.execute("DELETE FROM contact_bindings WHERE owner_account_id = ?", (account_id,))
        db.execute("UPDATE contact_bindings SET target_account_id = '' WHERE target_account_id = ?", (account_id,))
        db.execute("DELETE FROM accounts WHERE id = ?", (account_id,))

        # Keep legacy profile mirrors consistent so deleted accounts are not inherited in future runs.
        if dev_id and scope == "app_account" and pkg:
            remaining = db.execute(
                "SELECT 1 FROM accounts WHERE device_id = ? AND epoch_id = ? AND app_package = ? AND scope = 'app_account' LIMIT 1",
                (dev_id, ep_id, pkg),
            ).fetchone()
            if not remaining:
                db.execute("DELETE FROM device_app_profiles WHERE device_id = ? AND package = ?", (dev_id, pkg))
        elif dev_id and scope == "primary_device":
            prow = db.execute("SELECT data FROM device_profiles WHERE device_id = ?", (dev_id,)).fetchone()
            if prow:
                try:
                    pdata = json.loads(prow["data"] or "{}")
                except ValueError:
                    pdata = {}
                if isinstance(pdata, dict) and pdata.get("account") in {acct["login_identifier"], acct["display_name"]}:
                    pdata.pop("account", None)
                    db.execute("UPDATE device_profiles SET data = ? WHERE device_id = ?",
                               (json.dumps(pdata, ensure_ascii=False), dev_id))

        if dev_id:
            use_ep = ep_id or migrations.ensure_device_epoch(db, dev_id)
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, account_id, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'setting_changed', ?, ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", dev_id, use_ep, ts, ts, pkg, account_id,
                 f"Removed configured account {label} ({scope})",
                 json.dumps({"deleted_account_id": account_id, "scope": scope, "app_package": pkg}, ensure_ascii=False)),
            )
            _bump_version(db, "device", dev_id, ts)
    return {"ok": True, "deleted_id": account_id}


def save_account(body: dict) -> dict:
    reject_secrets(body)
    scope = str(body.get("scope") or "app_account").strip()
    if scope not in {"primary_device", "secondary_device", "app_account", "synthetic_external"}:
        raise ValueError("Invalid account scope.")
    device_id = str(body.get("device_id") or "").strip()
    if scope != "synthetic_external" and not device_id:
        raise ValueError("Select a device for this account.")
    display_name = str(body.get("display_name") or "").strip()
    login_identifier = str(body.get("login_identifier") or "").strip()
    if not display_name and not login_identifier:
        raise ValueError("Enter a display name or login identifier.")
    status = str(body.get("status") or "not_checked").strip()
    if status not in {"configured", "login_confirmed", "not_checked", "needs_login", "locked", "retired"}:
        raise ValueError("Invalid account status.")
    ts = wb.now()
    acct_id = str(body.get("id") or "").strip()

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        epoch_id = str(body.get("epoch_id") or "").strip()
        if device_id:
            if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
                raise LookupError("Device not found.")
            if epoch_id and not db.execute(
                "SELECT 1 FROM device_epochs WHERE id=? AND device_id=?", (epoch_id, device_id)
            ).fetchone():
                raise ValueError("Account generation is missing or belongs to a different phone.")
            epoch_id = epoch_id or migrations.ensure_device_epoch(db, device_id)
        elif epoch_id:
            raise ValueError("An account without a phone cannot name a phone generation.")
        last_conf = str(body.get("last_confirmed_at") or "").strip()
        if status == "login_confirmed" and not last_conf:
            last_conf = ts
        if acct_id:
            existing = db.execute("SELECT * FROM accounts WHERE id = ?", (acct_id,)).fetchone()
            if not existing:
                raise LookupError("Account not found.")
            exp = body.get("expected_version")
            if exp is not None and int(exp) != existing["version"]:
                raise wb.ConflictError(
                    f"Account was modified (v{existing['version']} vs v{exp}). Review current account record.",
                    dict(existing),
                )
            db.execute(
                """UPDATE accounts SET device_id=?, epoch_id=?, scope=?, platform=?, app_package=?,
                   display_name=?, login_identifier=?, vault_reference=?, recovery_reference=?,
                   status=?, last_confirmed_at=?, notes=?, updated_at=?, version=version+1 WHERE id=?""",
                (device_id, epoch_id, scope, str(body.get("platform") or existing["platform"]),
                 str(body.get("app_package") or ""), display_name, login_identifier,
                 str(body.get("vault_reference") or ""), str(body.get("recovery_reference") or ""),
                 status, last_conf, str(body.get("notes") or ""), ts, acct_id),
            )
        else:
            acct_id = f"ac-{uuid.uuid4().hex[:12]}"
            db.execute(
                """INSERT INTO accounts
                   (id, device_id, epoch_id, scope, platform, app_package, display_name, login_identifier,
                    vault_reference, recovery_reference, status, last_confirmed_at, notes, created_at, updated_at, version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (acct_id, device_id, epoch_id, scope, str(body.get("platform") or "android"),
                 str(body.get("app_package") or ""), display_name, login_identifier,
                 str(body.get("vault_reference") or ""), str(body.get("recovery_reference") or ""),
                 status, last_conf, str(body.get("notes") or ""), ts, ts),
            )
        if device_id and epoch_id:
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, account_id, summary)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, ?, ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", device_id, epoch_id, ts, ts,
                 str(body.get("actor") or "practitioner"),
                 "account_login_confirmed" if status == "login_confirmed" else "account_created",
                 str(body.get("app_package") or ""), acct_id,
                 f"Account {display_name or login_identifier} ({scope}) saved as {status}"),
            )
        row = dict(db.execute("SELECT * FROM accounts WHERE id = ?", (acct_id,)).fetchone())
    return row


def confirm_account_login(account_id: str, body: dict) -> dict:
    ts = wb.now()
    actor = str(body.get("actor") or "practitioner").strip()
    note = str(body.get("note") or "Confirmed active login on device").strip()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        acct = db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not acct:
            raise LookupError("Account not found.")
        if str(acct["status"] or "").lower() in {"retired", "locked"}:
            raise ValueError(f"Cannot confirm login on a {acct['status']} account. Reactivate or choose an active account first.")
        db.execute(
            "UPDATE accounts SET status = 'login_confirmed', last_confirmed_at = ?, updated_at = ?, version = version + 1 WHERE id = ?",
            (ts, ts, account_id),
        )
        if acct["device_id"] and acct["epoch_id"]:
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, account_id, summary)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', ?, 'account_login_confirmed', ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", acct["device_id"], acct["epoch_id"], ts, ts, actor,
                 acct["app_package"], account_id, f"Login confirmed for {acct['display_name'] or acct['login_identifier']}: {note}"),
            )
        updated = dict(db.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone())
    return updated


def _contact_endpoints(db, owner, package, target_account_id, target_device_id):
    """Validate only configured identity. This does not confirm an in-app login or recipient."""
    if not package or package != owner["app_package"]:
        raise ValueError("Choose an owner account for this application.")
    if not owner["device_id"] or not db.execute(
        "SELECT 1 FROM device_epochs WHERE id=? AND device_id=? AND is_active=1",
        (owner["epoch_id"], owner["device_id"]),
    ).fetchone():
        raise ValueError("Owner account is not assigned to this phone's current generation.")
    if owner["status"] in {"retired", "locked"}:
        raise ValueError("The owner account is unavailable.")
    target = None
    if target_account_id:
        target = db.execute("SELECT * FROM accounts WHERE id=?", (target_account_id,)).fetchone()
        if not target:
            raise LookupError("Target account not found.")
        if target_account_id == owner["id"]:
            raise ValueError("The same account cannot be both sender and target.")
        if target["app_package"] != package or target["platform"] != owner["platform"]:
            raise ValueError("Target account belongs to a different application or platform.")
        if target_device_id and target_device_id != target["device_id"]:
            raise ValueError("The selected target account belongs to the wrong phone.")
        target_device_id = target["device_id"]
        if target["status"] in {"retired", "locked"}:
            raise ValueError("The target account is unavailable.")
        if target_device_id and not db.execute(
            "SELECT 1 FROM device_epochs WHERE id=? AND device_id=? AND is_active=1",
            (target["epoch_id"], target_device_id),
        ).fetchone():
            raise ValueError("The target account is not assigned to this phone's current generation.")
    if target_device_id and not db.execute(
        "SELECT 1 FROM devices WHERE id=?", (target_device_id,)
    ).fetchone():
        raise LookupError("Target phone not found.")
    return target, target_device_id


def recipient_accounts(db, package, excluding=""):
    """Current-device account identifiers; don't expose credentials, notes or retired generations."""
    return [dict(row) for row in db.execute(
        """SELECT a.id, a.device_id, a.epoch_id, a.display_name, a.login_identifier,
                  a.status, a.version, d.alias
           FROM accounts a
           JOIN devices d ON d.id=a.device_id
           JOIN device_epochs e ON e.id=a.epoch_id AND e.device_id=a.device_id AND e.is_active=1
           WHERE a.app_package=? AND a.device_id!=? AND a.status NOT IN ('retired','locked')
           ORDER BY a.display_name, d.alias, a.id""", (package, excluding),
    )]


def configured_recipient(db, package, sender, target_device_id, value):
    """Resolve a bounded action recipient to exactly one current profile relationship.

    Unbound literal inputs remain usable for drafting and supported one-off
    controls. A claimed device target never falls back to a phone alias.
    This result is not in-app observation or permission to send.
    """
    text = str(value or "").strip()
    if action_catalog.contains_template_var(text):
        if target_device_id:
            raise ValueError("Use the exact saved test contact when a target phone is selected.")
        return {"selection": "pending_value", "device_observed": False}
    candidates = [a for a in recipient_accounts(db, package, sender) if text and text.casefold() in {
        str(a["display_name"] or "").strip().casefold(), str(a["login_identifier"] or "").strip().casefold(),
    }]
    if len(candidates) > 1:
        raise ValueError("That recipient is ambiguous. Use a unique test contact shown in the app.")
    if not target_device_id:
        return {"selection": "literal_unbound", "device_observed": False}
    if sender == target_device_id:
        raise ValueError("Select a different target phone or clear the target assignment.")
    if not text:
        raise ValueError("Choose a matching test contact for the selected target phone.")
    if candidates and candidates[0]["device_id"] != target_device_id:
        raise ValueError("That recipient is configured for a different phone. Choose the matching test contact.")
    owner_accounts = [account for account in recipient_accounts(db, package) if account["device_id"] == sender]
    if len(owner_accounts) != 1:
        raise ValueError("Configure one current sender account for this application before linking another phone.")
    selected = []
    contacts = db.execute(
        """SELECT c.* FROM contact_bindings c JOIN accounts a ON a.id=c.owner_account_id
           WHERE a.device_id=? AND a.app_package=? AND c.app_package=?
           AND c.target_device_id=? AND c.target_account_id!=''""",
        (sender, package, package, target_device_id),
    ).fetchall()
    for binding in contacts:
        if text.casefold() not in {str(binding[k] or "").strip().casefold()
                                   for k in ("exact_display_name", "target_identifier")}:
            continue
        if binding["owner_account_id"] != owner_accounts[0]["id"]:
            continue
        owner = db.execute("SELECT * FROM accounts WHERE id=?", (binding["owner_account_id"],)).fetchone()
        target, matched = _contact_endpoints(db, owner, package, binding["target_account_id"], target_device_id)
        if owner["status"] != "login_confirmed" or target["status"] != "login_confirmed":
            raise ValueError("Confirm login for both test app accounts (Phones → Edit profile → Accounts) before using their linked contact.")
        if candidates and candidates[0]["id"] != target["id"]:
            raise ValueError("The matching test contact does not belong to this target account.")
        selected.append({
            "selection": "configured_contact", "binding_id": binding["id"],
            "owner_account_id": owner["id"], "owner_account_version": owner["version"],
            "owner_device_id": sender, "owner_epoch_id": owner["epoch_id"],
            "target_account_id": target["id"], "target_account_version": target["version"],
            "target_device_id": matched, "target_epoch_id": target["epoch_id"],
            "device_observed": False,
        })
    if not selected:
        raise ValueError("Save a matching test contact with the exact recipient account on the selected phone.")
    if len(selected) != 1:
        raise ValueError("That contact is ambiguous across saved account relationships. Review the matching test contacts.")
    return selected[0]


def search_accounts_across_phones(package: str, query: str = "") -> list[dict]:
    """Search saved accounts and contact_bindings across ALL connected and registered phones for a package."""
    pkg = str(package or "").strip()
    if not pkg:
        raise ValueError("search_app package is required.")
    q_low = str(query or "").strip().casefold()
    results: list[dict] = []
    with wb.transaction() as db:
        dev_aliases = {
            str(r["id"]): str(r["alias"] or r["id"])
            for r in db.execute("SELECT id, alias FROM devices").fetchall()
        }
        acct_rows = db.execute(
            """SELECT a.id, a.device_id, a.epoch_id, a.app_package, a.display_name,
                      a.login_identifier, a.status, COALESCE(d.alias, a.device_id) AS device_alias
                 FROM accounts a
                 LEFT JOIN devices d ON d.id = a.device_id
                WHERE a.app_package = ? AND a.status NOT IN ('retired', 'locked')
                ORDER BY device_alias, a.display_name, a.id""",
            (pkg,),
        ).fetchall()
        for r in acct_rows:
            did = str(r["device_id"] or "")
            alias = str(r["device_alias"] or dev_aliases.get(did) or did)
            dname = str(r["display_name"] or "")
            ident = str(r["login_identifier"] or "")
            if q_low and q_low not in f"{alias} {dname} {ident} {did}".casefold():
                continue
            results.append({
                "source": "account",
                "device_id": did,
                "device_alias": alias,
                "display_name": dname,
                "identifier": ident,
                "target_device_id": "",
                "account_id": str(r["id"] or ""),
                "app_package": pkg,
                "status": str(r["status"] or ""),
                "epoch_id": str(r["epoch_id"] or ""),
            })
        cb_rows = db.execute(
            """SELECT c.id, c.owner_account_id, c.target_account_id, c.target_device_id,
                      c.app_package, c.exact_display_name, c.target_identifier,
                      COALESCE(a.device_id, '') AS owner_device_id,
                      COALESCE(d.alias, a.device_id, '') AS owner_alias
                 FROM contact_bindings c
                 LEFT JOIN accounts a ON a.id = c.owner_account_id
                 LEFT JOIN devices d ON d.id = a.device_id
                WHERE c.app_package = ?
                ORDER BY c.exact_display_name, c.id""",
            (pkg,),
        ).fetchall()
        for r in cb_rows:
            owner_did = str(r["owner_device_id"] or "")
            target_did = str(r["target_device_id"] or "")
            alias = str(r["owner_alias"] or dev_aliases.get(owner_did) or owner_did)
            dname = str(r["exact_display_name"] or "")
            ident = str(r["target_identifier"] or "")
            target_alias = dev_aliases.get(target_did, target_did) if target_did else ""
            if q_low and q_low not in f"{alias} {target_alias} {dname} {ident} {owner_did} {target_did}".casefold():
                continue
            results.append({
                "source": "contact_binding",
                "device_id": owner_did,
                "device_alias": alias,
                "display_name": dname,
                "identifier": ident,
                "target_device_id": target_did,
                "target_account_id": str(r["target_account_id"] or ""),
                "account_id": str(r["target_account_id"] or ""),
                "app_package": pkg,
                "binding_id": str(r["id"] or ""),
                "owner_account_id": str(r["owner_account_id"] or ""),
            })
    return results


def add_account_contact(owner_account_id: str, body: dict) -> dict:
    """Create/save a contact binding on an owner account, optionally creating a counterpart account on a linked phone."""
    reject_secrets(body)
    owner_id = str(owner_account_id or "").strip()
    if not owner_id:
        raise ValueError("Owner account ID is required.")
    if not isinstance(body, dict):
        raise ValueError("Contact payload must be a JSON object.")
    exact_name = str(body.get("exact_display_name") or "").strip()
    if not exact_name:
        raise ValueError("Enter the exact display name shown in the app.")
    target_ident = str(body.get("target_identifier") or "").strip()
    target_dev = str(body.get("target_device_id") or "").strip()
    target_acct = str(body.get("target_account_id") or "").strip()
    create_target = body.get("create_target_account") is True
    created_target_account = False
    ts = wb.now()
    bid = str(body.get("id") or f"cb-{uuid.uuid4().hex[:12]}")
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        owner = db.execute("SELECT * FROM accounts WHERE id = ?", (owner_id,)).fetchone()
        if not owner:
            raise LookupError("Owner account not found.")
        app_pkg = str(body.get("app_package") or owner["app_package"] or "").strip()
        target_persona = str(body.get("target_persona_id") or "").strip()
        if target_persona:
            if not db.execute("SELECT 1 FROM test_personas WHERE id = ?", (target_persona,)).fetchone():
                raise LookupError("Target test persona not found.")
        if create_target and target_dev and not target_acct:
            dev_row = db.execute("SELECT id, alias FROM devices WHERE id = ?", (target_dev,)).fetchone()
            if not dev_row:
                raise LookupError("Target phone not found.")
            ep_row = db.execute(
                "SELECT id FROM device_epochs WHERE device_id = ? AND is_active = 1 ORDER BY epoch_number DESC LIMIT 1",
                (target_dev,),
            ).fetchone()
            if not ep_row:
                raise ValueError("Target phone has no active lifecycle epoch.")
            target_epoch = str(ep_row["id"])
            existing_match = None
            if target_ident:
                existing_match = db.execute(
                    """SELECT id FROM accounts
                        WHERE device_id = ? AND epoch_id = ? AND app_package = ?
                          AND LOWER(login_identifier) = LOWER(?) AND status NOT IN ('retired', 'locked')
                        LIMIT 1""",
                    (target_dev, target_epoch, app_pkg, target_ident),
                ).fetchone()
            if not existing_match:
                existing_match = db.execute(
                    """SELECT id FROM accounts
                        WHERE device_id = ? AND epoch_id = ? AND app_package = ?
                          AND LOWER(display_name) = LOWER(?) AND status NOT IN ('retired', 'locked')
                        LIMIT 1""",
                    (target_dev, target_epoch, app_pkg, exact_name),
                ).fetchone()
            if existing_match:
                target_acct = str(existing_match["id"])
            else:
                target_acct = f"acct-{uuid.uuid4().hex[:12]}"
                db.execute(
                    """INSERT INTO accounts
                       (id, device_id, epoch_id, scope, platform, app_package, display_name,
                        login_identifier, vault_reference, status, last_confirmed_at, notes,
                        created_at, updated_at, version)
                       VALUES (?, ?, ?, 'app', ?, ?, ?, ?, '', 'unverified', '', ?, ?, ?, 1)""",
                    (target_acct, target_dev, target_epoch, str(owner["platform"] or "android"),
                     app_pkg, exact_name, target_ident,
                     f"Created as linked counterpart from contact binding on {owner_id}", ts, ts),
                )
                db.execute(
                    """INSERT INTO activity_events
                       (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                        source, actor, activity_type, app_package, account_id, other_device_id, summary)
                       VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'account_added', ?, ?, ?, ?)""",
                    (f"ev-{uuid.uuid4().hex[:12]}", target_dev, target_epoch, ts, ts,
                     app_pkg, target_acct, str(owner["device_id"] or ""),
                     f"Added linked counterpart account '{exact_name}' ({app_pkg})"),
                )
                created_target_account = True
        _, target_dev = _contact_endpoints(db, owner, app_pkg, target_acct, target_dev)
        existing = db.execute("SELECT owner_account_id FROM contact_bindings WHERE id=?", (bid,)).fetchone()
        if existing and existing["owner_account_id"] != owner_id:
            raise ValueError("An existing contact ID cannot be moved to a different owner account.")
        rel_type = str(body.get("relationship_type") or "recipient").strip()
        verified_at = str(body.get("verified_at") or ts).strip()
        db.execute(
            """INSERT INTO contact_bindings
               (id, owner_account_id, target_account_id, target_device_id, target_persona_id, app_package,
                exact_display_name, target_identifier, relationship_type, verified_at, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 target_account_id=excluded.target_account_id, target_device_id=excluded.target_device_id,
                 target_persona_id=excluded.target_persona_id,
                 app_package=excluded.app_package, exact_display_name=excluded.exact_display_name,
                 target_identifier=excluded.target_identifier, relationship_type=excluded.relationship_type,
                 verified_at=excluded.verified_at, notes=excluded.notes""",
            (bid, owner_id, target_acct, target_dev, target_persona, app_pkg, exact_name,
             target_ident, rel_type, verified_at, str(body.get("notes") or "").strip(), ts),
        )
        if owner["device_id"] and owner["epoch_id"]:
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, account_id, other_device_id, summary)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'contact_added', ?, ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", owner["device_id"], owner["epoch_id"], ts, ts,
                 app_pkg, owner_id, target_dev, f"Configured test contact '{exact_name}' ({rel_type})"),
            )
        row = dict(db.execute("SELECT * FROM contact_bindings WHERE id = ?", (bid,)).fetchone())
    row["created_target_account"] = created_target_account
    return row


def save_contact_binding(body: dict) -> dict:
    reject_secrets(body)
    owner_id = str(body.get("owner_account_id") or "").strip()
    exact_name = str(body.get("exact_display_name") or "").strip()
    if not owner_id or not exact_name:
        raise ValueError("Select an owner account and enter the exact display name shown in the app.")
    ts = wb.now()
    bid = str(body.get("id") or f"cb-{uuid.uuid4().hex[:12]}")
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        owner = db.execute("SELECT * FROM accounts WHERE id = ?", (owner_id,)).fetchone()
        if not owner:
            raise LookupError("Owner account not found.")
        target_acct = str(body.get("target_account_id") or "").strip()
        target_dev = str(body.get("target_device_id") or "").strip()
        target_persona = str(body.get("target_persona_id") or "").strip()
        if target_persona:
            if not db.execute("SELECT 1 FROM test_personas WHERE id = ?", (target_persona,)).fetchone():
                raise LookupError("Target test persona not found.")
        app_pkg = str(body.get("app_package") or owner["app_package"] or "").strip()
        _, target_dev = _contact_endpoints(db, owner, app_pkg, target_acct, target_dev)
        existing = db.execute("SELECT owner_account_id FROM contact_bindings WHERE id=?", (bid,)).fetchone()
        if existing and existing["owner_account_id"] != owner_id:
            raise ValueError("An existing contact ID cannot be moved to a different owner account.")
        rel_type = str(body.get("relationship_type") or "recipient").strip()
        verified_at = str(body.get("verified_at") or ts).strip()
        db.execute(
            """INSERT INTO contact_bindings
               (id, owner_account_id, target_account_id, target_device_id, target_persona_id, app_package,
                exact_display_name, target_identifier, relationship_type, verified_at, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                 target_account_id=excluded.target_account_id, target_device_id=excluded.target_device_id,
                 target_persona_id=excluded.target_persona_id,
                 app_package=excluded.app_package, exact_display_name=excluded.exact_display_name,
                 target_identifier=excluded.target_identifier, relationship_type=excluded.relationship_type,
                 verified_at=excluded.verified_at, notes=excluded.notes""",
            (bid, owner_id, target_acct, target_dev, target_persona, app_pkg, exact_name,
             str(body.get("target_identifier") or "").strip(), rel_type, verified_at,
             str(body.get("notes") or "").strip(), ts),
        )
        if owner["device_id"] and owner["epoch_id"]:
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, account_id, other_device_id, summary)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'contact_added', ?, ?, ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", owner["device_id"], owner["epoch_id"], ts, ts,
                 app_pkg, owner_id, target_dev, f"Configured test contact '{exact_name}' ({rel_type})"),
            )
        row = dict(db.execute("SELECT * FROM contact_bindings WHERE id = ?", (bid,)).fetchone())
    return row


def delete_contact_binding(binding_id: str) -> None:
    with wb.transaction() as db:
        if not db.execute("DELETE FROM contact_bindings WHERE id = ?", (binding_id,)).rowcount:
            raise LookupError("Contact relationship not found.")


def _store_manual_attachment(device_id: str, attachment: dict) -> tuple[str, dict]:
    """Save an uploaded base64 attachment or reference file safely without overwriting originals."""
    filename = Path(str(attachment.get("filename") or "attachment.bin")).name
    content_b64 = str(attachment.get("content_base64") or "")
    raw_path = str(attachment.get("path") or "").strip()
    if content_b64:
        raw_bytes = base64.b64decode(content_b64, validate=True)
        if len(raw_bytes) > 16 * 1024 * 1024:
            raise ValueError("Attachment exceeds 16 MiB limit.")
        dest_dir = wb.DATA / "manual-evidence" / device_id
        dest_dir.mkdir(parents=True, exist_ok=True)
        unique_name = f"{uuid.uuid4().hex[:8]}_{filename}"
        dest = dest_dir / unique_name
        dest.write_bytes(raw_bytes)
        digest = hashlib.sha256(raw_bytes).hexdigest()
        rel_path = f"manual-evidence/{device_id}/{unique_name}"
        return dest, {
            "filename": filename, "relative_path": rel_path, "absolute_path": str(dest.resolve()),
            "file_size": len(raw_bytes), "sha256": digest,
            "evidence_type": str(attachment.get("evidence_type") or ("Screenshot" if dest.suffix.lower() in {".png", ".jpg", ".jpeg"} else "Manual attachment")),
        }
    if raw_path:
        src = Path(raw_path).expanduser()
        if not src.is_file():
            raise ValueError("Referenced attachment file was not found.")
        digest = evidence.digest(src)
        return src, {
            "filename": src.name, "relative_path": src.name, "absolute_path": str(src.resolve()),
            "file_size": src.stat().st_size, "sha256": digest,
            "evidence_type": str(attachment.get("evidence_type") or "Referenced file"),
        }
    raise ValueError("Invalid attachment payload.")


def log_activity(device_id: str, body: dict) -> dict:
    """Record a first-class manual ground-truth activity event."""
    reject_secrets(body)
    act_type = str(body.get("activity_type") or "").strip()
    if act_type not in ACTIVITY_LABELS:
        raise ValueError("Select a valid activity type.")
    summary = str(body.get("summary") or "").strip()
    observed = str(body.get("observed_result") or "").strip()
    if not summary and not observed:
        raise ValueError("Enter a description or observed result for this activity.")
    if not summary:
        summary = observed[:200]
    recorded_at = wb.now()
    occurred_raw = str(body.get("occurred_at") or "").strip()
    if occurred_raw:
        parsed = _parse_iso_utc(occurred_raw)
        if not parsed:
            raise ValueError("Enter a valid activity timestamp (ISO 8601).")
        occurred_at = parsed.isoformat(timespec="milliseconds")
        tz_offset = _extract_tz_offset(occurred_raw)
    else:
        occurred_at = recorded_at
        tz_offset = "+00:00"

    actor = str(body.get("actor") or "practitioner").strip()[:80]
    source = str(body.get("source") or "manual").strip()
    if source not in {"manual", "discovery", "puma", "import"}:
        source = "manual"
    app_pkg = str(body.get("app_package") or "").strip()
    account_id = str(body.get("account_id") or "").strip()
    other_dev = str(body.get("other_device_id") or "").strip()
    run_id = str(body.get("run_id") or "").strip()
    expected = str(body.get("expected_result") or "").strip()
    details = body.get("details") if isinstance(body.get("details"), dict) else {}
    ev_refs = list(body.get("evidence_refs") or [])

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
            raise LookupError("Device not found.")
        epoch_id = str(body.get("epoch_id") or "").strip() or migrations.ensure_device_epoch(db, device_id)
        ev_id = f"ev-{uuid.uuid4().hex[:12]}"
        if isinstance(body.get("attachment"), dict) and (body["attachment"].get("content_base64") or body["attachment"].get("path")):
            _, meta = _store_manual_attachment(device_id, body["attachment"])
            evd_id = f"evd-{uuid.uuid4().hex[:12]}"
            db.execute(
                """INSERT INTO evidence_artifacts
                   (id, device_id, epoch_id, run_id, activity_event_id, filename, relative_path,
                    absolute_path, evidence_type, file_size, sha256, created_at, recorded_at, source, integrity_status, last_checked_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', 'verified', ?)""",
                (evd_id, device_id, epoch_id, run_id, ev_id, meta["filename"], meta["relative_path"],
                 meta["absolute_path"], meta["evidence_type"], meta["file_size"], meta["sha256"],
                 occurred_at, recorded_at, recorded_at),
            )
            ev_refs.append({"id": evd_id, "filename": meta["filename"], "sha256": meta["sha256"]})

        db.execute(
            """INSERT INTO activity_events
               (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                source, actor, activity_type, app_package, account_id, other_device_id, run_id,
                summary, expected_result, observed_result, details_json, evidence_refs_json, correction_of)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '')""",
            (ev_id, device_id, epoch_id, occurred_at, tz_offset, recorded_at, source, actor, act_type,
             app_pkg, account_id, other_dev, run_id, summary, expected, observed,
             json.dumps(details, ensure_ascii=False), json.dumps(ev_refs, ensure_ascii=False)),
        )
        # If this logs an unsupported or manually-installed app, record/update app_installations if named
        if act_type in {"app_installed", "app_updated"} and app_pkg and details.get("version"):
            db.execute(
                """INSERT INTO app_installations
                   (id, device_id, epoch_id, package, app_name, kind, version_name,
                    first_observed_at, last_observed_at, compatibility_state, regression_state)
                   VALUES (?, ?, ?, ?, ?, 'Manual', ?, ?, ?, 'unknown', 'none')
                   ON CONFLICT(device_id, epoch_id, package) DO UPDATE SET
                     previous_version = app_installations.version_name,
                     version_name = excluded.version_name,
                     change_detected_at = excluded.last_observed_at,
                     last_observed_at = excluded.last_observed_at""",
                (f"ai-{uuid.uuid4().hex[:12]}", device_id, epoch_id, app_pkg,
                 str(details.get("app_name") or app_pkg), str(details["version"]), occurred_at, recorded_at),
            )
        if act_type == "account_login_confirmed" and account_id:
            db.execute(
                "UPDATE accounts SET status = 'login_confirmed', last_confirmed_at = ?, updated_at = ? WHERE id = ?",
                (occurred_at, recorded_at, account_id),
            )
        row = dict(db.execute("SELECT * FROM activity_events WHERE id = ?", (ev_id,)).fetchone())
    row["details"] = json.loads(row.pop("details_json", "{}") or "{}")
    row["evidence_refs"] = json.loads(row.pop("evidence_refs_json", "[]") or "[]")
    return row


def correct_activity(event_id: str, body: dict) -> dict:
    """Append an explicit correction linked to the original event without altering the original."""
    reject_secrets(body)
    reason = str(body.get("reason") or "").strip()
    summary = str(body.get("summary") or "").strip()
    if not summary and not reason:
        raise ValueError("Enter the corrected description or reason for correction.")
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        orig = db.execute("SELECT * FROM activity_events WHERE id = ?", (event_id,)).fetchone()
        if not orig:
            raise LookupError("Original activity event not found.")
        corr_id = f"ev-{uuid.uuid4().hex[:12]}"
        new_summary = summary or f"Correction to {event_id}: {reason}"
        details = {"correction_reason": reason or "Practitioner correction", "original_summary": orig["summary"]}
        db.execute(
            """INSERT INTO activity_events
               (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                source, actor, activity_type, app_package, account_id, other_device_id, run_id,
                summary, expected_result, observed_result, details_json, evidence_refs_json, correction_of)
               VALUES (?, ?, ?, ?, ?, ?, 'manual', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)""",
            (corr_id, orig["device_id"], orig["epoch_id"],
             str(body.get("occurred_at") or orig["occurred_at"]), orig["occurred_tz_offset"], ts,
             str(body.get("actor") or "practitioner"), orig["activity_type"], orig["app_package"],
             orig["account_id"], orig["other_device_id"], orig["run_id"], new_summary,
             str(body.get("expected_result") if "expected_result" in body else orig["expected_result"]),
             str(body.get("observed_result") if "observed_result" in body else orig["observed_result"]),
             json.dumps(details, ensure_ascii=False), event_id),
        )
        row = dict(db.execute("SELECT * FROM activity_events WHERE id = ?", (corr_id,)).fetchone())
    row["details"] = json.loads(row.pop("details_json", "{}") or "{}")
    row["evidence_refs"] = json.loads(row.pop("evidence_refs_json", "[]") or "[]")
    return row


def list_activities(device_id: str, *, epoch_id: str = "", activity_type: str = "",
                    app_package: str = "", source: str = "", q: str = "",
                    limit: int = 50, offset: int = 0) -> dict:
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    clauses = ["device_id = ?"]
    params: list[Any] = [device_id]
    if epoch_id:
        clauses.append("epoch_id = ?")
        params.append(epoch_id)
    if activity_type:
        clauses.append("activity_type = ?")
        params.append(activity_type)
    if app_package:
        clauses.append("app_package = ?")
        params.append(app_package)
    if source:
        clauses.append("source = ?")
        params.append(source)
    if q.strip():
        like = f"%{q.strip()}%"
        clauses.append("(summary LIKE ? OR observed_result LIKE ? OR expected_result LIKE ? OR app_package LIKE ?)")
        params.extend([like, like, like, like])
    where = " WHERE " + " AND ".join(clauses)
    with wb.transaction() as db:
        total = db.execute(f"SELECT COUNT(*) FROM activity_events{where}", params).fetchone()[0]
        rows = db.execute(
            f"SELECT * FROM activity_events{where} ORDER BY occurred_at DESC, recorded_at DESC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
    items = []
    for r in rows:
        item = dict(r)
        item["activity_label"] = ACTIVITY_LABELS.get(item["activity_type"], item["activity_type"])
        item["details"] = json.loads(item.pop("details_json", "{}") or "{}")
        item["evidence_refs"] = json.loads(item.pop("evidence_refs_json", "[]") or "[]")
        items.append(item)
    return {"total": total, "limit": limit, "offset": offset, "items": items}


def device_binding_context(db, device: dict, epoch_id: str, app_id: str) -> dict[str, str]:
    """Build non-secret variable binding dictionary for template resolution."""
    defs = action_catalog.definitions(wb.RESEARCH)
    app_def = defs.get(app_id, {})
    pkg = app_def.get("package", "")
    bindings = {
        "device.alias": str(device.get("alias") or ""),
        "device.tag": str(device.get("asset_tag") or ""),
        "device.id": str(device.get("id") or ""),
        "run.id": "WB-" + uuid.uuid4().hex[:8],
    }
    primary = db.execute(
        "SELECT * FROM accounts WHERE device_id = ? AND epoch_id = ? AND scope = 'primary_device' LIMIT 1",
        (device["id"], epoch_id),
    ).fetchone()
    if primary:
        bindings["primary.login"] = primary["login_identifier"]
        bindings["primary.display"] = primary["display_name"]
    if pkg:
        app_acct = db.execute(
            "SELECT * FROM accounts WHERE device_id = ? AND epoch_id = ? AND app_package = ? LIMIT 1",
            (device["id"], epoch_id, pkg),
        ).fetchone()
        if app_acct:
            bindings["account.login"] = app_acct["login_identifier"]
            bindings["account.display"] = app_acct["display_name"]
            contact = db.execute(
                "SELECT * FROM contact_bindings WHERE owner_account_id = ? AND app_package = ? ORDER BY verified_at DESC, created_at DESC LIMIT 1",
                (app_acct["id"], pkg),
            ).fetchone()
            if contact:
                bindings["contact.display"] = contact["exact_display_name"]
                bindings["contact.identifier"] = contact["target_identifier"] or contact["exact_display_name"]
    fixture = db.execute("SELECT * FROM fixtures ORDER BY created_at DESC LIMIT 1").fetchone()
    if fixture:
        bindings["fixture.path"] = fixture["file_path"]
        bindings["fixture.name"] = fixture["name"]
    return {k: v for k, v in bindings.items() if v}


def compute_preflight(device_id: str, template_id: str = "", revision: int = 0, device: dict | None = None) -> dict:
    """Compute targeted readiness gates for a device and optional template revision."""
    if device is None:
        devs = wb.devices()
        device = next((d for d in devs if d["id"] == device_id), None)
    if not device:
        raise LookupError("Device not found.")
    template = wb.get_template(template_id, revision) if template_id and revision else None
    appium = wb.appium_health()
    defs = action_catalog.definitions(wb.RESEARCH)

    with wb.transaction() as db:
        epoch_id = migrations.ensure_device_epoch(db, device_id)
        pending_ambig = db.execute(
            "SELECT id, candidate_serial FROM device_reconciliations WHERE status = 'pending' AND matched_device_ids_json LIKE ?",
            (f"%{device_id}%",),
        ).fetchone()
        active_job = db.execute(
            "SELECT id, state FROM jobs WHERE state IN ('QUEUED', 'RUNNING', 'CANCEL_REQUESTED') AND payload LIKE ?",
            (f"%{device_id}%",),
        ).fetchone()
        accts = [dict(r) for r in db.execute(
            "SELECT * FROM accounts WHERE device_id = ? AND epoch_id = ?", (device_id, epoch_id)
        ).fetchall()]
        contacts = [dict(r) for r in db.execute(
            "SELECT cb.* FROM contact_bindings cb JOIN accounts a ON cb.owner_account_id = a.id WHERE a.device_id = ? AND a.epoch_id = ?",
            (device_id, epoch_id),
        ).fetchall()]
        bindings = device_binding_context(db, device, epoch_id, template.get("app_id", "") if template else "")
        fixtures_list = [dict(r) for r in db.execute("SELECT * FROM fixtures").fetchall()]

    gates = []
    # 1. Identity & Epoch
    gates.append({
        "id": "device_identity",
        "label": "Persistent device identity & active epoch",
        "status": "blocked" if pending_ambig else "ready",
        "freshness": "current",
        "remedy": "Resolve pending identity ambiguity before running." if pending_ambig else f"Active epoch #{device.get('active_epoch_number', 1)}",
        "action": "reconcile" if pending_ambig else "",
    })
    # 2. Connection
    conn_state = device.get("state", "unknown")
    gates.append({
        "id": "connection",
        "label": "ADB device connection",
        "status": "ready" if conn_state == "device" else ("blocked" if conn_state == "offline" else "unknown"),
        "freshness": device.get("last_seen", ""),
        "remedy": "" if conn_state == "device" else "Connect and unlock the Android device, approve USB/wireless debugging, and click Discover.",
        "action": "discover" if conn_state != "device" else "",
    })
    # 3. Locale
    locale = str(device.get("locale") or "")
    gates.append({
        "id": "locale",
        "label": "English device locale",
        "status": "ready" if locale.startswith("en") else ("unknown" if not locale else "blocked"),
        "freshness": device.get("last_seen", ""),
        "remedy": "" if locale.startswith("en") else "PUMA requires an English Android locale (en-*) for UI selectors.",
        "action": "",
    })
    # 4. Appium
    gates.append({
        "id": "appium",
        "label": "Appium UiAutomator2 server",
        "status": "ready" if appium["ready"] else "blocked",
        "freshness": appium["checked"],
        "remedy": "" if appium["ready"] else f"Start Appium on {wb.APPIUM} with UiAutomator2.",
        "action": "appium" if not appium["ready"] else "",
    })
    # 5. Per-device job lock
    gates.append({
        "id": "device_lock",
        "label": "Device execution lock",
        "status": "blocked" if active_job else "ready",
        "freshness": wb.now(),
        "remedy": f"Device already has {active_job['state']} job {active_job['id'][:8]}." if active_job else "No conflicting active or queued run on this device.",
        "action": "",
    })

    # 6+. Template-specific requirements
    if template:
        app_id = template.get("app_id", "")
        runner = template.get("runner")
        app_def = defs.get(app_id, {})
        req_pkg = (runner or {}).get("package") or ("org.mozilla.firefox" if template.get("kind") == "fixture" else "")
        req_ver = (runner or {}).get("version") or (wb.PIN if template.get("kind") == "fixture" else "")
        installed_pkg = next((p for p in (device.get("packages") or []) if p.get("package") == req_pkg), None)
        installed_ver = (installed_pkg or {}).get("app_version") or (device.get("app_version") if req_pkg == "org.mozilla.firefox" else "")
        if not installed_pkg and not installed_ver:
            gates.append({
                "id": "app_installed",
                "label": f"Required application ({req_pkg})",
                "status": "unknown",
                "freshness": device.get("package_scan", ""),
                "remedy": f"Discover device packages and ensure {req_pkg} {req_ver} is installed.",
                "action": "discover",
            })
        elif installed_ver != req_ver:
            gates.append({
                "id": "app_version",
                "label": f"App version pin ({req_ver})",
                "status": "blocked",
                "freshness": device.get("package_scan", ""),
                "remedy": f"Installed version is '{installed_ver or 'unknown'}', expected '{req_ver}'. Install pinned build or review adapter.",
                "action": "log_activity",
            })
        else:
            gates.append({
                "id": "app_version",
                "label": f"App version matched ({req_ver})",
                "status": "ready",
                "freshness": device.get("package_scan", ""),
                "remedy": f"{req_pkg} {req_ver} confirmed on device.",
                "action": "",
            })

        # Account & login confirmation gate when app requires account
        needs_acct = bool(app_def.get("requires_account")) or bool(template.get("session_inputs"))
        if needs_acct:
            app_acct = next((a for a in accts if a["app_package"] == req_pkg), None) or next(
                (a for a in accts if a["scope"] == "primary_device"), None
            )
            now_dt = datetime.now(timezone.utc)
            conf_dt = _parse_iso_utc(app_acct["last_confirmed_at"]) if app_acct else None
            is_fresh = bool(app_acct and app_acct["status"] == "login_confirmed" and conf_dt and (now_dt - conf_dt) <= timedelta(days=STALE_LOGIN_DAYS))
            if not app_acct:
                gates.append({
                    "id": "account_configured",
                    "label": "Test account configured in active epoch",
                    "status": "blocked",
                    "freshness": "",
                    "remedy": f"Add a test account for {req_pkg} in Device -> Accounts (current epoch).",
                    "action": "add_account",
                })
            elif not is_fresh:
                gates.append({
                    "id": "login_confirmed",
                    "label": "Account login confirmed (current epoch)",
                    "status": "blocked",
                    "freshness": app_acct.get("last_confirmed_at", ""),
                    "remedy": f"Confirm that '{app_acct['display_name'] or app_acct['login_identifier']}' is signed in on the phone.",
                    "action": "confirm_login",
                    "account_id": app_acct["id"],
                })
            else:
                gates.append({
                    "id": "login_confirmed",
                    "label": "Account login confirmed (reused)",
                    "status": "ready",
                    "freshness": app_acct["last_confirmed_at"],
                    "remedy": f"Reusing confirmation from {app_acct['last_confirmed_at']} for {app_acct['display_name'] or app_acct['login_identifier']}.",
                    "action": "",
                    "reused": True,
                })

        # Recipient binding gate if any step or session requires recipient
        action_map = {a["id"]: a for a in app_def.get("actions", [])}
        uses_recipient = any(
            action_map.get(s.get("action"), {}).get("requires_recipient")
            for s in template.get("steps", []) if isinstance(s, dict)
        )
        uses_var_contact = any(
            "contact." in str(v)
            for s in template.get("steps", []) if isinstance(s, dict)
            for v in (s.get("inputs") or {}).values()
        )
        if uses_recipient or uses_var_contact:
            matching_contacts = [c for c in contacts if not req_pkg or c["app_package"] == req_pkg]
            if matching_contacts:
                gates.append({
                    "id": "recipient_binding",
                    "label": "Test recipient relationship",
                    "status": "ready",
                    "freshness": matching_contacts[0].get("verified_at", ""),
                    "remedy": f"Recipient '{matching_contacts[0]['exact_display_name']}' configured.",
                    "action": "",
                    "reused": True,
                })
            else:
                gates.append({
                    "id": "recipient_binding",
                    "label": "Test recipient relationship",
                    "status": "blocked",
                    "freshness": "",
                    "remedy": "Configure an approved test contact display name under Device -> Accounts.",
                    "action": "add_contact",
                })

        # Unresolved template variables check
        unresolved = []
        for s in template.get("steps", []):
            if not isinstance(s, dict):
                continue
            for v in (s.get("inputs") or {}).values():
                if isinstance(v, str):
                    for m in action_catalog.TEMPLATE_VAR_PATTERN.finditer(v):
                        if m.group(1) not in bindings:
                            unresolved.append(m.group(0))
        for v in (template.get("session_inputs") or {}).values():
            if isinstance(v, str):
                for m in action_catalog.TEMPLATE_VAR_PATTERN.finditer(v):
                    if m.group(1) not in bindings:
                        unresolved.append(m.group(0))
        if unresolved:
            gates.append({
                "id": "template_variables",
                "label": "Template variable bindings",
                "status": "blocked",
                "freshness": "",
                "remedy": "Missing values for: " + ", ".join(sorted(set(unresolved))),
                "action": "add_account",
            })

        # Fixture file check if template uses fixture path
        uses_fixture = any(
            "fixture." in str(v) or action_map.get(s.get("action"), {}).get("requires_fixture")
            for s in template.get("steps", []) if isinstance(s, dict)
            for v in (s.get("inputs") or {}).values()
        )
        if uses_fixture and fixtures_list:
            missing_fx = [fx["name"] for fx in fixtures_list if fx["file_path"] and not Path(fx["file_path"]).is_file()]
            if missing_fx:
                gates.append({
                    "id": "fixture_available",
                    "label": "Test fixture files",
                    "status": "blocked",
                    "freshness": wb.now(),
                    "remedy": "Missing fixture files on disk: " + ", ".join(missing_fx),
                    "action": "",
                })

    blocked = [g for g in gates if g["status"] == "blocked"]
    unknown = [g for g in gates if g["status"] == "unknown"]
    overall = "blocked" if blocked else ("not_checked" if unknown else "ready")
    return {
        "device_id": device_id,
        "epoch_id": device.get("active_epoch_id", ""),
        "overall": overall,
        "gates": gates,
        "resolved_bindings": bindings,
    }


def get_device_workspace(device_id: str, epoch_id: str = "", *, profile_only: bool = False) -> dict:
    """Return stored phone details; only the full workspace checks live readiness."""
    devs = wb.devices()
    device = next((d for d in devs if d["id"] == device_id), None)
    if not device:
        raise LookupError("Device not found.")
    personas = list_personas()
    personas_by_id = {p["id"]: p for p in personas}
    prof = device.get("profile") if isinstance(device.get("profile"), dict) else {}
    persona_id = str(prof.get("persona_id") or "")
    active_persona = personas_by_id.get(persona_id) if persona_id else None
    defaults_info = resolve_device_defaults(prof)

    with wb.transaction() as db:
        if not profile_only:
            active_ep = migrations.ensure_device_epoch(db, device_id)
        epochs = [dict(r) for r in db.execute(
            "SELECT * FROM device_epochs WHERE device_id = ? ORDER BY epoch_number DESC", (device_id,)
        ).fetchall()]
        if profile_only:
            if not epochs:
                raise LookupError("The saved phone profile has no lifecycle record.")
            active_ep = next((epoch["id"] for epoch in epochs if epoch["is_active"]), epochs[0]["id"])
        selected_ep = epoch_id or active_ep
        if not any(e["id"] == selected_ep for e in epochs):
            selected_ep = active_ep
        aliases = [dict(r) for r in db.execute(
            "SELECT * FROM device_identifier_aliases WHERE device_id = ? ORDER BY last_seen DESC", (device_id,)
        ).fetchall()]
        cfg_rows = {r["field_key"]: dict(r) for r in db.execute(
            "SELECT * FROM device_config_fields WHERE device_id = ? AND epoch_id = ?", (device_id, selected_ep)
        ).fetchall()}
        config_fields = []
        for key, label, default_src in CONFIG_FIELDS:
            row = cfg_rows.get(key, {})
            config_fields.append({
                "key": key,
                "label": label,
                "default_source": default_src,
                "manual_value": row.get("manual_value", ""),
                "manual_updated_at": row.get("manual_updated_at", ""),
                "manual_actor": row.get("manual_actor", ""),
                "observed_value": row.get("observed_value", ""),
                "observed_at": row.get("observed_at", ""),
                "conflict_state": row.get("conflict_state", "none"),
            })
        accounts = list_accounts(device_id=device_id, epoch_id=selected_ep)
        apps = [dict(r) for r in db.execute(
            "SELECT * FROM app_installations WHERE device_id = ? AND epoch_id = ? ORDER BY app_name COLLATE NOCASE",
            (device_id, selected_ep),
        ).fetchall()]
        defs = action_catalog.definitions(wb.RESEARCH)
        by_pkg = {d["package"]: d for d in defs.values() if d.get("package")}
        try:
            reg_rows = action_catalog.full_registry(wb.RESEARCH)
        except Exception:
            reg_rows = []
        reg_by_pkg = {r["package"]: r for r in reg_rows if r.get("package")}
        for app in apps:
            pkg = str(app.get("package") or "")
            d = by_pkg.get(pkg)
            reg = reg_by_pkg.get(pkg)
            supported_ver = (d.get("version") if d else "") or ((reg.get("builder_version") or "") if reg else "")
            installed_ver = str(app.get("version_name") or "")
            if d:
                origin = str(
                    d.get("integration_class")
                    or ("Custom" if (reg and reg.get("source_kind") in {"local_only", "local_extension", "modular_bundle"}) else "Native")
                )
            elif reg and reg.get("availability") != "not_implemented":
                origin = "Custom" if reg.get("source_kind") in {"local_only", "local_extension", "modular_bundle"} else "Native"
            else:
                origin = "Unregistered"
            if not d:
                compat_status = "unsupported"
            elif not installed_ver or not supported_ver:
                compat_status = "unknown"
            elif installed_ver == supported_ver:
                compat_status = "matched"
            else:
                compat_status = "version_drift"
            verified_physical = False
            if reg:
                reg_status = reg.get("status") or []
                native_cap = reg.get("native_capability") if isinstance(reg.get("native_capability"), dict) else None
                tested_ver = str(reg.get("tested_version") or "")
                if "PHYSICALLY_VERIFIED" in reg_status and (native_cap is None or native_cap.get("physically_verified") is True):
                    if not tested_ver or not installed_ver or installed_ver == tested_ver:
                        verified_physical = True
            kind_str = str(app.get("kind") or "")
            has_sys_prefix = pkg.startswith(("com.android.", "com.google.android.overlay"))
            is_system_package = False if d else (kind_str == "System" or has_sys_prefix)

            app["puma_app_id"] = d["id"] if d else ""
            app["supported_version"] = supported_ver
            app["puma_available"] = bool(d)
            app["origin"] = origin
            app["friendly_name"] = wb.resolve_friendly_app_name(
                pkg,
                catalog_name=(d["name"] if d else ""),
                reg_name=(reg["name"] if reg else ""),
                observed_label=str(app.get("app_name") or ""),
            )
            app["compatibility_status"] = compat_status
            app["verified_physical"] = verified_physical
            app["is_system_package"] = is_system_package
            app["last_observed_at"] = app.get("last_observed_at") or ""
            app_acct = next((a for a in accounts if a["app_package"] == pkg), None)
            app["account_status"] = app_acct["status"] if app_acct else "not_configured"

        # Enriched recipients (contact_bindings) joined with owner account, app package, target persona & target device
        recipient_rows = db.execute(
            """SELECT cb.*,
                      a.display_name AS owner_account_display,
                      a.login_identifier AS owner_account_login,
                      a.scope AS owner_account_scope,
                      a.app_package AS owner_app_package,
                      COALESCE(tp.name, '') AS target_persona_name,
                      COALESCE(td.alias, '') AS target_device_alias
               FROM contact_bindings cb
               JOIN accounts a ON a.id = cb.owner_account_id
               LEFT JOIN test_personas tp ON tp.id = cb.target_persona_id
               LEFT JOIN devices td ON td.id = cb.target_device_id
               WHERE a.device_id = ? AND a.epoch_id = ?
               ORDER BY cb.app_package, cb.exact_display_name COLLATE NOCASE""",
            (device_id, selected_ep),
        ).fetchall()
        recipients = []
        for rr in recipient_rows:
            ritem = dict(rr)
            rpkg = ritem.get("app_package") or ritem.get("owner_app_package") or ""
            ritem["app_package"] = rpkg
            rd = by_pkg.get(rpkg)
            ritem["app_name"] = rd["name"] if rd else rpkg
            recipients.append(ritem)

        if not profile_only:
            evidence_rows = [dict(r) for r in db.execute(
                "SELECT * FROM evidence_artifacts WHERE device_id = ? AND (epoch_id = ? OR epoch_id = '') ORDER BY recorded_at DESC",
                (device_id, selected_ep),
            ).fetchall()]
            review_rows = [dict(r) for r in db.execute(
                "SELECT * FROM review_tasks WHERE device_id = ? ORDER BY status = 'pending' DESC, created_at DESC",
                (device_id,),
            ).fetchall()]
            snap = db.execute(
                "SELECT * FROM discovery_snapshots WHERE device_id = ? AND epoch_id = ? ORDER BY observed_at DESC LIMIT 1",
                (device_id, selected_ep),
            ).fetchone()
        pending_ver_rows = db.execute(
            """SELECT * FROM review_tasks
               WHERE device_id = ? AND status = 'pending' AND task_type IN ('version_drift', 'os_version_change')
               ORDER BY created_at DESC""",
            (device_id,),
        ).fetchall()
        pending_version_changes = []
        for pv in pending_ver_rows:
            pitem = dict(pv)
            details_map: dict = {}
            if pitem["task_type"] == "version_drift" and pitem.get("app_package"):
                inst_row = db.execute(
                    """SELECT app_name, previous_version, version_name, updated_at, change_detected_at
                       FROM app_installations
                       WHERE device_id = ? AND epoch_id = ? AND package = ?""",
                    (device_id, pitem.get("epoch_id") or selected_ep, pitem["app_package"]),
                ).fetchone()
                if inst_row:
                    details_map.update({
                        "app_name": inst_row["app_name"] or pitem["app_package"],
                        "package_name": pitem["app_package"],
                        "prev_version": inst_row["previous_version"] or "",
                        "new_version": inst_row["version_name"] or "",
                        "adb_updated_at": inst_row["updated_at"] or "",
                        "observed_at": inst_row["change_detected_at"] or pitem.get("created_at") or "",
                    })
            ev_type = "os_updated" if pitem["task_type"] == "os_version_change" else "app_updated"
            ev_row = db.execute(
                """SELECT details_json, occurred_at FROM activity_events
                   WHERE device_id = ? AND activity_type = ? AND app_package = ?
                   ORDER BY occurred_at DESC, rowid DESC LIMIT 1""",
                (device_id, ev_type, pitem.get("app_package") or ""),
            ).fetchone()
            if ev_row and ev_row["details_json"]:
                try:
                    ev_d = json.loads(ev_row["details_json"])
                    for k, v in ev_d.items():
                        details_map.setdefault(k, v)
                    details_map.setdefault("observed_at", ev_row["occurred_at"] or pitem.get("created_at") or "")
                except Exception:
                    pass
            pitem["details"] = details_map
            pending_version_changes.append(pitem)

        ver_row = db.execute(
            "SELECT version FROM entity_versions WHERE entity_type = 'device' AND entity_id = ?",
            (device_id,),
        ).fetchone()
        profile_revision = int(ver_row["version"]) if ver_row else int(device.get("version") or 1)
        pending_rec_rows = db.execute(
            "SELECT * FROM device_reconciliations WHERE status = 'pending' ORDER BY created_at DESC"
        ).fetchall()
        pending_reconciliations = []
        dev_serial = str(device.get("serial") or "")
        for rec in pending_rec_rows:
            matched_ids = json.loads(rec["matched_device_ids_json"] or "[]")
            if device_id in matched_ids or (dev_serial and rec["candidate_serial"] == dev_serial):
                ritem = dict(rec)
                ritem["candidate_props"] = json.loads(ritem.pop("candidate_props_json", "{}") or "{}")
                ritem["matched_device_ids"] = matched_ids
                pending_reconciliations.append(ritem)

    hw_alias = next((a["alias_value"] for a in aliases if a.get("alias_type") == "hardware_serial"), "")
    overview = {
        "manual": {
            "friendly_name": device.get("alias", ""),
            "purpose": str(prof.get("purpose") or cfg_rows.get("purpose", {}).get("manual_value") or ""),
            "persona_id": persona_id,
            "persona_name": active_persona["name"] if active_persona else "",
            "notes": str(device.get("notes") or cfg_rows.get("notes", {}).get("manual_value") or ""),
            "custodian": str(prof.get("custodian") or cfg_rows.get("custodian", {}).get("manual_value") or ""),
            "location": str(prof.get("location") or cfg_rows.get("location", {}).get("manual_value") or ""),
            "asset_tag": str(device.get("asset_tag") or ""),
        },
        "observed": {
            "manufacturer": str(device.get("manufacturer") or cfg_rows.get("manufacturer", {}).get("observed_value") or ""),
            "model": str(device.get("model") or cfg_rows.get("model", {}).get("observed_value") or ""),
            "hardware_id": hw_alias or device_id,
            "serial": str(device.get("serial") or ""),
            "os_version": str(device.get("android") or device.get("os_version") or cfg_rows.get("os_version", {}).get("observed_value") or ""),
            "os_build": str(device.get("android_build") or cfg_rows.get("os_build", {}).get("observed_value") or ""),
            "security_patch": str(device.get("security_patch") or cfg_rows.get("security_patch", {}).get("observed_value") or ""),
            "connection_state": str(device.get("state") or "unknown"),
            "transport": str(device.get("transport") or ""),
            "last_seen": str(device.get("last_seen") or ""),
            "package_scan": str(device.get("package_scan") or ""),
        },
    }

    history = list_activities(device_id, epoch_id=selected_ep, limit=50, offset=0)
    workspace = {
        "device": device,
        "overview": overview,
        "persona": active_persona,
        "personas": personas,
        "defaults": defaults_info,
        "selected_epoch_id": selected_ep,
        "active_epoch_id": active_ep,
        "is_historical_epoch": selected_ep != active_ep,
        "epochs": epochs,
        "aliases": aliases,
        "config_fields": config_fields,
        "accounts": accounts,
        "apps": apps,
        "applications": apps,
        "recipients": recipients,
        "pending_reconciliations": pending_reconciliations,
        "pending_version_changes": pending_version_changes,
        "profile_revision": profile_revision,
        "history": history,
    }
    if profile_only:
        workspace["preflight"] = {"device_id": device_id, "epoch_id": active_ep,
                                  "overall": "not_checked", "gates": [], "resolved_bindings": {}}
        return workspace
    preflight = compute_preflight(device_id, device=device)
    device_runs = [r for r in wb.runs() if (r.get("asset") or {}).get("id") == device_id or r.get("device_id") == device_id]
    last_good_run = next((r for r in device_runs if r["counts"]["FAIL"] == 0 and r["counts"]["PASS"] > 0), None)
    workspace.update(
        evidence=evidence_rows, review_tasks=review_rows, latest_snapshot=dict(snap) if snap else None,
        preflight=preflight, runs=device_runs, last_successful_run=last_good_run,
    )
    return workspace


def clone_template(template_id: str, revision: int, new_name: str = "") -> dict:
    orig = wb.get_template(template_id, revision)
    name = new_name.strip() or f"{orig['name']} (Clone)"[:90]
    body = {"name": name, "kind": orig["kind"], "steps": orig["steps"]}
    if orig["kind"] == "actions":
        body["app_id"] = orig["app_id"]
        body["session_inputs"] = orig.get("session_inputs", {})
    return wb.save_template(body)


def list_template_revisions(template_id: str) -> list[dict]:
    with wb.transaction() as db:
        rows = db.execute(
            "SELECT * FROM templates WHERE id = ? ORDER BY revision DESC", (template_id,)
        ).fetchall()
    if not rows:
        raise LookupError("Template not found.")
    return [wb._template(r) for r in rows]


def resolve_template_preview(template_id: str, revision: int, device_id: str) -> dict:
    tpl = wb.get_template(template_id, revision)
    devs = wb.devices()
    device = next((d for d in devs if d["id"] == device_id), None)
    if not device:
        raise LookupError("Device not found.")
    with wb.transaction() as db:
        epoch_id = migrations.ensure_device_epoch(db, device_id)
        bindings = device_binding_context(db, device, epoch_id, tpl.get("app_id", ""))
    resolved_steps = []
    unresolved = []
    for idx, step in enumerate(tpl.get("steps", []), 1):
        if isinstance(step, str):
            resolved_steps.append({"step": idx, "action": step, "inputs": {}, "status": "resolved"})
            continue
        r_inputs = {}
        missing = []
        for k, v in (step.get("inputs") or {}).items():
            if isinstance(v, str) and action_catalog.contains_template_var(v):
                try:
                    r_inputs[k] = action_catalog.resolve_bindings(v, bindings)
                except ValueError:
                    r_inputs[k] = v
                    missing.append(v)
            else:
                r_inputs[k] = v
        unresolved.extend(missing)
        resolved_steps.append({
            "step": idx, "action": step["action"], "label": step["label"],
            "inputs": r_inputs, "missing": missing,
            "status": "unresolved" if missing else "resolved",
        })
    return {"device_id": device_id, "epoch_id": epoch_id, "bindings": bindings,
            "steps": resolved_steps, "unresolved": sorted(set(unresolved))}


def _verification_scope(db, run_id, step_id, attempt_id=""):
    row = db.execute("SELECT body FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise LookupError("Run not found.")
    run = json.loads(row["body"])
    if wb.is_simulated_run(run):
        raise ValueError("A simulation cannot be confirmed as a handset observation.")
    attempts = [dict(r) for r in db.execute("SELECT id, job_id FROM run_attempts WHERE run_id = ?", (run_id,))]
    attempt = observations.attempt_for_run(attempts, run.get("attempt_id", ""))
    if wb.record_origin(run, attempt) != "canvas_run":
        raise ValueError("Imported or unclassified results cannot be confirmed as local device activity.")
    subject = observations.result_subject(run, step_id)
    if not attempt or (attempt_id and attempt["id"] != attempt_id) or not subject:
        raise ValueError("Verification requires an exact, unambiguous run attempt and result case.")
    return run, attempt["id"], subject


def _append_verification(db, run_id, run, attempt_id, step_id, subject, outcome, method, actor,
                         note="", observer_kind="operator", artifact_id="", artifact_sha256=""):
    prior = db.execute(
        """SELECT id FROM step_verifications WHERE run_id=? AND attempt_id=? AND step_id=?
           AND subject_sha256=? AND (? != 'operator_review' OR observer_kind = ?)
           ORDER BY rowid DESC LIMIT 1""",
        (run_id, attempt_id, step_id, subject, observer_kind, observer_kind),
    ).fetchone()
    ts = wb.now()
    db.execute(
        """INSERT INTO step_verifications
           (id,run_id,step_id,verification_outcome,observation_method,observed_note,actor,
            recorded_at,correction_of,attempt_id,subject_sha256,observer_kind,artifact_id,artifact_sha256)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (f"sv-{uuid.uuid4().hex[:12]}", run_id, step_id, outcome, method, note, actor, ts,
         prior["id"] if prior else "", attempt_id, subject, observer_kind, artifact_id, artifact_sha256),
    )
    review = observations.sync_attempt(db, run_id, run, attempt_id)
    if review == "reviewed":
        db.execute(
            """UPDATE review_tasks SET status = 'resolved', resolved_at = ?, resolved_by = ?,
               resolution_note = 'All result cases reviewed' WHERE run_id = ? AND task_type = 'run_review' AND status = 'pending'""",
            (ts, actor, run_id),
        )


def verify_run_step(run_id: str, step_id: str, body: dict) -> dict:
    """Append an operator claim. Client-supplied method names never confer trust."""
    reject_secrets(body)
    explicit_review = "operator_verdict" in body
    outcome = str(body.get("operator_verdict" if explicit_review else "verification_outcome") or "").strip().lower()
    if explicit_review and outcome not in {"confirmed", "contradicted", "inconclusive"}:
        raise ValueError("Use a confirmed, contradicted or inconclusive operator verdict.")
    if explicit_review and not all(str(body.get(key) or "").strip() for key in ("attempt_id", "subject_sha256", "actor")):
        raise ValueError("An operator verdict requires the exact attempt, evidence subject and actor.")
    if outcome not in VERIFICATION_OUTCOMES:
        raise ValueError("Verification outcome must be confirmed, contradicted, not_checked, inconclusive, or not_applicable.")
    method = str(body.get("observation_method") or "manual_inspection").strip()[:80]
    note = str(body.get("observed_note") or "").strip()[:1000]
    actor = str(body.get("actor") or "practitioner").strip()[:80]
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        run, attempt_id, subject = _verification_scope(db, run_id, step_id, str(body.get("attempt_id") or ""))
        step_rec = (run.get("scenarios") or {}).get(step_id) or {}
        if str(step_rec.get("status") or "").upper() in {"SKIPPED", "NOT_RUN", "NOT_ATTEMPTED", "PENDING"}:
            raise ValueError("Cannot confirm or review an unattempted or skipped step.")
        if explicit_review and run.get("attempt_id") != attempt_id:
            raise ValueError("An operator verdict requires a persisted attempt binding.")
        if body.get("subject_sha256") and body["subject_sha256"] != subject:
            raise ValueError("The result evidence changed. Reload the run before verifying.")
        _append_verification(
            db, run_id, run, attempt_id, step_id, subject, outcome,
            "manual_inspection" if explicit_review else method, actor, note,
            observer_kind="operator_review" if explicit_review else "operator",
        )
    return wb.get_run(run_id)


def verify_run_steps_batch(items: list[dict]) -> dict:
    """Atomically validate and append attributed operator review claims across one or more attempts."""
    if not isinstance(items, list) or not items:
        raise ValueError("Provide a non-empty list of step review items.")
    if len(items) > 100:
        raise ValueError("Batch operator review supports at most 100 items at once.")

    normalized: list[dict] = []
    for idx, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"Item {idx} must be a JSON object.")
        reject_secrets(item)
        run_id = str(item.get("run_id") or "").strip()
        step_id = str(item.get("step_id") or "").strip()
        attempt_id = str(item.get("attempt_id") or "").strip()
        subject_sha256 = str(item.get("subject_sha256") or "").strip()
        verdict = str(item.get("operator_verdict") or "").strip().lower()
        actor = str(item.get("actor") or "").strip()[:80]
        note = str(item.get("observed_note") or "").strip()[:1000]
        if verdict not in {"confirmed", "contradicted", "inconclusive"}:
            raise ValueError(f"Item {idx}: Use a confirmed, contradicted or inconclusive operator verdict.")
        if not all((run_id, step_id, attempt_id, subject_sha256, actor)):
            raise ValueError(f"Item {idx}: An operator verdict requires the exact run, step, attempt, evidence subject and actor.")
        normalized.append({
            "run_id": run_id,
            "step_id": step_id,
            "attempt_id": attempt_id,
            "subject_sha256": subject_sha256,
            "verdict": verdict,
            "actor": actor,
            "note": note,
        })

    seen_run_ids: list[str] = []
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        validated = []
        seen_batch_keys: set[tuple[str, str, str]] = set()
        for idx, entry in enumerate(normalized, 1):
            run, resolved_attempt_id, subject = _verification_scope(
                db, entry["run_id"], entry["step_id"], entry["attempt_id"],
            )
            bkey = (entry["run_id"], resolved_attempt_id, entry["step_id"])
            if bkey in seen_batch_keys:
                raise ValueError(f"Item {idx}: Duplicate or conflicting review item in the same batch.")
            seen_batch_keys.add(bkey)
            step_rec = (run.get("scenarios") or {}).get(entry["step_id"]) or {}
            if str(step_rec.get("status") or "").upper() in {"SKIPPED", "NOT_RUN", "NOT_ATTEMPTED", "PENDING"}:
                raise ValueError(f"Item {idx}: Cannot confirm or review an unattempted or skipped step.")
            if run.get("attempt_id") != resolved_attempt_id:
                raise ValueError(f"Item {idx}: An operator verdict requires a persisted attempt binding.")
            if entry["subject_sha256"] != subject:
                raise ValueError(f"Item {idx}: The result evidence changed. Reload the run before verifying.")
            validated.append((entry, run, resolved_attempt_id, subject))

        for entry, run, resolved_attempt_id, subject in validated:
            _append_verification(
                db,
                entry["run_id"],
                run,
                resolved_attempt_id,
                entry["step_id"],
                subject,
                entry["verdict"],
                "manual_inspection",
                entry["actor"],
                entry["note"],
                observer_kind="operator_review",
            )
            if entry["run_id"] not in seen_run_ids:
                seen_run_ids.append(entry["run_id"])

    updated = [wb.get_run(rid) for rid in seen_run_ids]
    return {"count": len(updated), "runs": updated}


def observe_run_artifact(*, run_id: str, attempt_id: str, step_id: str,
                         artifact_id: str, expected_sha256: str) -> dict:
    """Internal verifier for an exact artifact and an independently supplied digest."""
    expected = evidence.sha256(expected_sha256)
    if not (attempt_id and expected):
        raise ValueError("Artifact verification requires an exact attempt and expected digest.")
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        run, attempt_id, subject = _verification_scope(db, run_id, step_id, attempt_id)
        artifact = db.execute(
            "SELECT filename, sha256, absolute_path FROM evidence_artifacts WHERE run_id=? AND id=?",
            (run_id, artifact_id),
        ).fetchone()
        if artifact is None or not any(
            item["name"] == artifact["filename"] and item["sha256"] == artifact["sha256"]
            and item["path"] == artifact["absolute_path"] for item in run.get("artifacts", ())
        ):
            raise ValueError("Artifact is outside the current run evidence snapshot.")
        case = next(item for item in run["case_rows"] if item["id"] == step_id)
        if len(run["case_rows"]) != 1 and not (
            expected == case.get("expected_hash") or artifact["sha256"] == case.get("observed_hash")
        ):
            raise ValueError("Artifact cannot be associated with this result case.")
        actual = evidence.digest(Path(artifact["absolute_path"]))
        if actual != artifact["sha256"]:
            raise ValueError("Artifact changed after indexing.")
        _append_verification(
            db, run_id, run, attempt_id, step_id, subject,
            "confirmed" if actual == expected else "contradicted",
            observations.INDEPENDENT_METHOD, observations.INDEPENDENT_OBSERVER,
            observer_kind=observations.INDEPENDENT_OBSERVER, artifact_id=artifact_id, artifact_sha256=actual,
        )
    return wb.get_run(run_id)


def request_cancel(job_id: str) -> dict:
    """Cancel queued job immediately or mark running job CANCEL_REQUESTED and signal process."""
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        job = db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            raise LookupError("Job not found.")
        if job["state"] == "QUEUED":
            db.execute("UPDATE jobs SET state = 'CANCELLED', ended = ?, detail = 'Cancelled while queued.' WHERE id = ?", (ts, job_id))
            db.execute("UPDATE run_attempts SET execution_state = 'cancelled', ended_at = ?, summary = 'Cancelled while queued.' WHERE job_id = ?", (ts, job_id))
            return {"state": "CANCELLED"}
        if job["state"] not in {"RUNNING", "CANCEL_REQUESTED"}:
            raise ValueError("Only queued or active jobs can be cancelled.")
        db.execute("UPDATE jobs SET state = 'CANCEL_REQUESTED', detail = 'Cancel requested by operator; awaiting runner cleanup.' WHERE id = ?", (job_id,))
        db.execute("UPDATE run_attempts SET cancel_requested_at = ?, summary = 'Cancel requested; awaiting runner acknowledgement.' WHERE job_id = ?", (ts, job_id))

    with wb._PROC_LOCK:
        proc = wb._ACTIVE_PROCS.get(job_id)
    if proc and proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
    return {"state": "CANCEL_REQUESTED"}


def retry_run_attempt(run_or_job_id: str, confirmed: bool = True, idempotency_key: str = "") -> str:
    """Queue a distinct RunAttempt linked to an earlier run or failed/cancelled job."""
    if confirmed is not True:
        raise ValueError("Confirm device readiness before retrying.")
    with wb.transaction() as db:
        att = db.execute(
            "SELECT * FROM run_attempts WHERE run_id = ? OR job_id = ? OR id = ? ORDER BY attempt_number DESC LIMIT 1",
            (run_or_job_id, run_or_job_id, run_or_job_id),
        ).fetchone()
        if not att:
            raise LookupError("Previous run attempt not found.")
        if att["run_id"]:
            row = db.execute("SELECT body FROM runs WHERE id = ?", (att["run_id"],)).fetchone()
            if row and wb.record_origin(json.loads(row["body"]), dict(att)) != "canvas_run":
                raise ValueError("Imported or unclassified records cannot be retried.")
        if not att["template_id"] or not att["template_revision"] or not att["device_id"]:
            raise ValueError("Original attempt is missing template revision or device link for retry.")
    job_ids = wb.queue_jobs([{
        "device_id": att["device_id"],
        "template_id": att["template_id"],
        "revision": att["template_revision"],
    }], True, idempotency_key=idempotency_key)
    new_job_id = job_ids[0]
    with wb.transaction() as db:
        db.execute(
            "UPDATE run_attempts SET parent_attempt_id = ?, attempt_number = ? WHERE job_id = ?",
            (att["id"], att["attempt_number"] + 1, new_job_id),
        )
    return new_job_id


def verify_evidence_integrity(device_id: str = "", run_id: str = "") -> dict:
    """Re-hash indexed evidence artifacts on disk without altering originals."""
    clauses, params = [], []
    if device_id:
        clauses.append("device_id = ?")
        params.append(device_id)
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    ts = wb.now()
    summary = {"verified": 0, "missing": 0, "hash_mismatch": 0, "unverified": 0, "unavailable": 0, "items": []}
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(f"SELECT * FROM evidence_artifacts{where}", params).fetchall()
        for r in rows:
            p = Path(r["absolute_path"]) if r["absolute_path"] else None
            if not p:
                status = "unavailable"
            elif not p.is_file():
                status = "missing"
            else:
                try:
                    actual = evidence.digest(p)
                    status = (
                        "verified"
                        if (r["sha256"] and actual == r["sha256"])
                        else ("unverified" if not r["sha256"] else "hash_mismatch")
                    )
                except OSError:
                    status = "unavailable"
            summary[status] += 1
            db.execute(
                "UPDATE evidence_artifacts SET integrity_status = ?, last_checked_at = ? WHERE id = ?",
                (status, ts, r["id"]),
            )
            if status in {"missing", "hash_mismatch", "unverified"}:
                exists = db.execute(
                    "SELECT 1 FROM review_tasks WHERE task_type = 'missing_evidence' AND status = 'pending' AND detail LIKE ?",
                    (f"%{r['id']}%",),
                ).fetchone()
                if not exists:
                    db.execute(
                        """INSERT INTO review_tasks
                           (id, device_id, epoch_id, run_id, task_type, status, title, detail, created_at)
                           VALUES (?, ?, ?, ?, 'missing_evidence', 'pending', ?, ?, ?)""",
                        (f"rt-{uuid.uuid4().hex[:12]}", r["device_id"], r["epoch_id"], r["run_id"],
                         f"Evidence {status.replace('_', ' ')}: {r['filename']}",
                         f"Artifact {r['id']} ({r['filename']}) failed integrity check with status '{status}'.", ts),
                    )
            item = dict(r)
            item["integrity_status"] = status
            item["last_checked_at"] = ts
            summary["items"].append(item)
    return summary


def attach_device_evidence(device_id: str, body: dict) -> dict:
    reject_secrets(body)
    if not isinstance(body.get("attachment"), dict):
        raise ValueError("Provide an attachment file or local path.")
    ts = wb.now()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
            raise LookupError("Device not found.")
        epoch_id = str(body.get("epoch_id") or "") or migrations.ensure_device_epoch(db, device_id)
        _, meta = _store_manual_attachment(device_id, body["attachment"])
        evd_id = f"evd-{uuid.uuid4().hex[:12]}"
        db.execute(
            """INSERT INTO evidence_artifacts
               (id, device_id, epoch_id, run_id, filename, relative_path, absolute_path,
                evidence_type, file_size, sha256, created_at, recorded_at, source, integrity_status, last_checked_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual', 'verified', ?)""",
            (evd_id, device_id, epoch_id, str(body.get("run_id") or ""),
             meta["filename"], meta["relative_path"], meta["absolute_path"], meta["evidence_type"],
             meta["file_size"], meta["sha256"], ts, ts, ts),
        )
        row = dict(db.execute("SELECT * FROM evidence_artifacts WHERE id = ?", (evd_id,)).fetchone())
    return row


def list_fixtures() -> list[dict]:
    with wb.transaction() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM fixtures ORDER BY created_at DESC").fetchall()]
    for r in rows:
        p = Path(r["file_path"]) if r["file_path"] else None
        r["available"] = bool(p and p.is_file())
    return rows


def save_fixture(body: dict) -> dict:
    reject_secrets(body)
    name = str(body.get("name") or "").strip()
    path_raw = str(body.get("file_path") or "").strip()
    if not name or not path_raw:
        raise ValueError("Enter a fixture name and valid local file path.")
    p = Path(path_raw).expanduser()
    if not p.is_file():
        raise ValueError("Fixture file does not exist on disk.")
    ts = wb.now()
    fid = str(body.get("id") or f"fx-{uuid.uuid4().hex[:12]}")
    sha = evidence.digest(p)
    size = p.stat().st_size
    with wb.transaction() as db:
        db.execute(
            """INSERT INTO fixtures(id, name, description, file_path, sha256, file_size, media_type, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (fid, name[:90], str(body.get("description") or "")[:400], str(p.resolve()), sha, size,
             str(body.get("media_type") or p.suffix.lstrip(".")), ts),
        )
        row = dict(db.execute("SELECT * FROM fixtures WHERE id = ?", (fid,)).fetchone())
    row["available"] = True
    return row


def list_review_tasks(status: str = "pending") -> list[dict]:
    with wb.transaction() as db:
        rows = db.execute(
            "SELECT * FROM review_tasks" + (" WHERE status = ?" if status else "") + " ORDER BY created_at DESC",
            (status,) if status else (),
        ).fetchall()
    return [dict(r) for r in rows]


def resolve_review_task(task_id: str, body: dict) -> dict:
    status = str(body.get("status") or "resolved").strip()
    if status not in {"resolved", "dismissed"}:
        raise ValueError("Task status must be resolved or dismissed.")
    ts = wb.now()
    with wb.transaction() as db:
        if not db.execute(
            "UPDATE review_tasks SET status = ?, resolved_at = ?, resolved_by = ?, resolution_note = ? WHERE id = ?",
            (status, ts, str(body.get("actor") or "practitioner"), str(body.get("note") or ""), task_id),
        ).rowcount:
            raise LookupError("Review task not found.")
        row = dict(db.execute("SELECT * FROM review_tasks WHERE id = ?", (task_id,)).fetchone())
    return row


def overview_summary() -> dict:
    """Build operational overview alerts, actionable devices, active runs, and recent events."""
    devs = wb.devices()
    all_runs = wb.runs()
    all_jobs = wb.jobs()
    reconciliations = list_reconciliations("pending")
    pending_tasks = list_review_tasks("pending")
    appium = wb.appium_health()

    with wb.transaction() as db:
        recent_events = [dict(r) for r in db.execute(
            """SELECT ae.*, d.alias AS device_alias FROM activity_events ae
               LEFT JOIN devices d ON ae.device_id = d.id
               ORDER BY ae.recorded_at DESC LIMIT 12"""
        ).fetchall()]
        ev_issues = db.execute(
            "SELECT COUNT(*) FROM evidence_artifacts WHERE integrity_status IN ('missing', 'hash_mismatch', 'unavailable')"
        ).fetchone()[0]
        version_changes = [dict(r) for r in db.execute(
            """SELECT ai.*, d.alias AS device_alias FROM app_installations ai
               LEFT JOIN devices d ON ai.device_id = d.id
               WHERE ai.change_detected_at != '' OR ai.compatibility_state = 'mismatch'
               ORDER BY ai.last_observed_at DESC LIMIT 15"""
        ).fetchall()]

    alerts = []
    for rec in reconciliations:
        alerts.append({
            "kind": "identity_ambiguity", "severity": "error",
            "title": f"Ambiguous device identity: {rec['candidate_model']} ({rec['candidate_serial']})",
            "impact": "Blocked until practitioner links or creates asset.",
            "timestamp": rec["created_at"], "target": "reconciliation", "target_id": rec["id"],
        })
    for job in all_jobs:
        if job["state"] in {"BLOCKED", "FAILED", "INTERRUPTED", "CANCEL_REQUESTED"}:
            alerts.append({
                "kind": "job_attention", "severity": "error" if job["state"] == "FAILED" else "pending",
                "title": f"{job['payload'].get('name', 'Run')} on {job['payload'].get('device', 'device')} ({job['state']})",
                "impact": job.get("detail") or job["state"],
                "timestamp": job.get("ended") or job.get("created"),
                "target": "run" if job.get("run_id") else "runs", "target_id": job.get("run_id") or job["id"],
            })
    for task in pending_tasks[:10]:
        if task["task_type"] == "identity_ambiguity":
            continue
        alerts.append({
            "kind": task["task_type"], "severity": "pending",
            "title": task["title"], "impact": task["detail"],
            "timestamp": task["created_at"],
            "target": "device" if task["device_id"] else "runs",
            "target_id": task["device_id"] or task["run_id"] or task["id"],
        })

    connected_devs = [d for d in devs if d.get("state") == "device"]
    prep_needed = [d for d in devs if d.get("pending_reviews", 0) > 0 or d.get("state") != "device"]
    active_jobs = [j for j in all_jobs if j["state"] in {"QUEUED", "RUNNING", "CANCEL_REQUESTED"}]
    runs_needing_review = [r for r in all_runs if r.get("review_state") != "reviewed" or r["counts"]["FAIL"] > 0 or r["counts"]["INCONCLUSIVE"] > 0]

    return {
        "refreshed_at": wb.now(),
        "appium": appium,
        "counts": {
            "total_devices": len(devs),
            "connected_devices": len(connected_devs),
            "devices_needing_prep": len(prep_needed),
            "active_or_queued_jobs": len(active_jobs),
            "runs_needing_review": len(runs_needing_review),
            "version_changes": len(version_changes),
            "evidence_issues": ev_issues,
            "pending_reconciliations": len(reconciliations),
        },
        "alerts": alerts[:20],
        "actionable_devices": devs[:12],
        "active_jobs": active_jobs[:8],
        "runs_needing_review": runs_needing_review[:8],
        "version_changes": version_changes[:10],
        "recent_events": recent_events,
    }
