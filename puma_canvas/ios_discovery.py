"""Bounded, read-only macOS physical iOS device discovery.

Primary probe: ``xcrun devicectl list devices --json-output <temp_json>``.
Fallback / cross-check: strict section-bounded ``xcrun xctrace list devices``.

Pure Python standard library top-level imports only. Never mutates devices,
never writes SQLite, and never substitutes a CoreDevice UUID for a hardware UDID.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
from typing import Any, Callable

DEFAULT_TIMEOUT_S = 10.0

TRANSPORT_USB = "USB"
TRANSPORT_WIRELESS = "Wireless"
TRANSPORT_UNVERIFIED = "Connected (transport unverified)"
TRANSPORT_OFFLINE = "Offline"

GENERIC_UDIDS: frozenset[str] = frozenset({
    "",
    "unknown",
    "none",
    "null",
    "0000000000000000",
    "00000000-0000000000000000",
    "00000000-0000-0000-0000-000000000000",
})

_ANY_UDID_RE = re.compile(r"^[A-Fa-f0-9][A-Fa-f0-9-]{7,63}$")
_LEGACY_IOS_UDID_RE = re.compile(r"^[A-Fa-f0-9]{40}$")
_MODERN_IOS_UDID_RE = re.compile(r"^[A-Fa-f0-9]{8}-[A-Fa-f0-9]{16}$")
_UUID_844412_RE = re.compile(
    r"^[A-Fa-f0-9]{8}-[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}-[A-Fa-f0-9]{4}-[A-Fa-f0-9]{12}$"
)

_XCTRACE_WITH_OS_RE = re.compile(
    r"^(?P<name>.+?)\s+\((?P<version>[0-9]+\.[0-9][0-9.]*)\)\s+\((?P<udid>[A-Fa-f0-9-]{8,64})\)$"
)
_XCTRACE_NO_OS_RE = re.compile(
    r"^(?P<name>.+?)\s+\((?P<udid>[A-Fa-f0-9-]{8,64})\)$"
)

_IOS_PLATFORMS: frozenset[str] = frozenset({"ios", "ipados"})
_IOS_DEVICE_TYPES: frozenset[str] = frozenset({"iphone", "ipad", "ipod", "ipodtouch"})
_IOS_PRODUCT_PREFIXES: tuple[str, ...] = ("iphone", "ipad", "ipod")

_EXCLUDED_PLATFORMS: frozenset[str] = frozenset({"macos", "watchos", "tvos", "visionos", "xros"})
_EXCLUDED_DEVICE_TYPES: frozenset[str] = frozenset({
    "mac",
    "macbook",
    "imac",
    "macmini",
    "macstudio",
    "macpro",
    "applewatch",
    "watch",
    "appletv",
    "tv",
    "realitydevice",
    "visionpro",
    "homepod",
    "simulator",
})

_NON_IOS_HARD_NAME_RE = re.compile(
    r"\b(?:mac|macbook|imac|macmini|macstudio|macpro|mac\s+mini|mac\s+studio|mac\s+pro|"
    r"apple\s+watch|applewatch|iwatch|apple\s+tv|appletv|vision\s+pro|visionpro|"
    r"homepod|simulator)\b",
    re.IGNORECASE,
)
_NON_IOS_SOFT_NAME_RE = re.compile(
    r"\b(?:watch|tv|vision\s*os)\b",
    re.IGNORECASE,
)
_EXPLICIT_IOS_INDICATOR_RE = re.compile(
    r"\b(?:iphone|ipad|ipod(?:\s+touch)?|ios)\b",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def is_valid_ios_udid(value: str) -> bool:
    """Return True if ``value`` is a non-generic hex/hyphen UDID candidate."""
    raw = str(value or "").strip()
    if not raw or raw.casefold() in GENERIC_UDIDS:
        return False
    return bool(_ANY_UDID_RE.match(raw))


def _is_physical_ios_udid_format(value: str) -> bool:
    """Return True only for Apple physical iOS UDID formats (40-hex or 8-16 hex)."""
    raw = str(value or "").strip()
    if not is_valid_ios_udid(raw):
        return False
    if _UUID_844412_RE.match(raw):
        return False
    return bool(_LEGACY_IOS_UDID_RE.match(raw) or _MODERN_IOS_UDID_RE.match(raw))


def _local_host_names() -> set[str]:
    names: set[str] = set()
    for getter in (socket.gethostname,):
        try:
            raw = str(getter() or "").strip()
        except OSError:
            continue
        if raw:
            names.add(raw.casefold())
            short = raw.split(".", 1)[0].strip()
            if short:
                names.add(short.casefold())
    return names


def _is_excluded_xctrace_name(name: str, *, host_names: set[str] | None = None) -> bool:
    clean = str(name or "").strip()
    if not clean:
        return True
    if host_names and clean.casefold() in host_names:
        return True
    if _NON_IOS_HARD_NAME_RE.search(clean):
        return True
    has_ios_word = bool(_EXPLICIT_IOS_INDICATOR_RE.search(clean))
    if not has_ios_word and _NON_IOS_SOFT_NAME_RE.search(clean):
        return True
    return False


def _transport_rank(transport: str) -> int:
    if transport == TRANSPORT_USB:
        return 3
    if transport == TRANSPORT_WIRELESS:
        return 2
    if transport == TRANSPORT_UNVERIFIED:
        return 1
    return 0


def _infer_model_from_name(name: str) -> str:
    low = str(name or "").casefold()
    if "ipad" in low:
        return "iPad"
    if "ipod" in low:
        return "iPod touch"
    return "iPhone"


def parse_xctrace_sections(
    stdout: str,
    *,
    host_names: set[str] | None = None,
) -> dict[str, Any]:
    """Strictly parse ``xcrun xctrace list devices`` sections.

    Reads connected physical iOS candidates ONLY from ``== Devices ==`` and
    offline physical iOS candidates ONLY from ``== Devices Offline ==``. Stops
    immediately at ``== Simulators ==`` or any other ``== `` section header.
    """
    local_hosts = _local_host_names() if host_names is None else {h.casefold() for h in host_names if h}
    connected: dict[str, dict[str, Any]] = {}
    offline: dict[str, dict[str, Any]] = {}
    excluded_count = 0
    section = ""

    for raw_line in (stdout or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("=="):
            low_hdr = line.casefold()
            if low_hdr.startswith("== devices =="):
                section = "devices"
            elif low_hdr.startswith("== devices offline =="):
                section = "offline"
            else:
                section = ""
            continue
        if section not in {"devices", "offline"}:
            continue

        m_os = _XCTRACE_WITH_OS_RE.match(line)
        if m_os:
            name = m_os.group("name").strip()
            os_version = m_os.group("version").strip()
            udid = m_os.group("udid").strip()
            has_os = True
        else:
            m_no = _XCTRACE_NO_OS_RE.match(line)
            if not m_no:
                continue
            name = m_no.group("name").strip()
            os_version = ""
            udid = m_no.group("udid").strip()
            has_os = False

        if _is_excluded_xctrace_name(name, host_names=local_hosts):
            excluded_count += 1
            continue
        if not _is_physical_ios_udid_format(udid):
            excluded_count += 1
            continue
        if not has_os and not _EXPLICIT_IOS_INDICATOR_RE.search(name):
            # Unknown host_or_device line lacking both OS version and explicit iOS indicator.
            excluded_count += 1
            continue

        key = udid.casefold()
        is_online = section == "devices"
        record: dict[str, Any] = {
            "udid": udid,
            "coredevice_id": "",
            "name": name,
            "kind": "physical_candidate",
            "platform": "ios",
            "device_type": _infer_model_from_name(name),
            "model": _infer_model_from_name(name),
            "product_type": "",
            "manufacturer": "Apple",
            "os_version": os_version,
            "os_build": "",
            "state": "device" if is_online else "offline",
            "transport": TRANSPORT_UNVERIFIED if is_online else TRANSPORT_OFFLINE,
            "transport_verified": False,
            "pairing_state": "",
            "tunnel_state": "",
            "origin_provenance": "ios_discovery",
            "device_origin": "physical",
            "form_factor": "physical",
            "is_synthetic": False,
            "physical_identity_observed": True,
            "source": "xctrace",
        }
        if is_online:
            if key not in connected:
                connected[key] = record
                offline.pop(key, None)
        else:
            if key not in connected and key not in offline:
                offline[key] = record

    return {
        "devices": list(connected.values()),
        "offline_devices": list(offline.values()),
        "excluded_count": excluded_count,
    }


def parse_xctrace_devices(stdout: str) -> list[dict[str, Any]]:
    """Return physical iOS candidates from ``== Devices ==`` only.

    Compatible with ``remote_node.py`` callers expecting ``name``, ``os_version``,
    ``udid``, and ``kind == 'physical_candidate'``.
    """
    return list(parse_xctrace_sections(stdout)["devices"])


def _classify_devicectl_entry(entry: Any) -> tuple[str, dict[str, Any] | None, str]:
    """Classify one ``devicectl`` JSON device record."""
    if not isinstance(entry, dict):
        return "excluded", None, "invalid_entry"

    hw = entry.get("hardwareProperties") if isinstance(entry.get("hardwareProperties"), dict) else {}
    dev_props = entry.get("deviceProperties") if isinstance(entry.get("deviceProperties"), dict) else {}
    conn = entry.get("connectionProperties") if isinstance(entry.get("connectionProperties"), dict) else {}

    reality = str(hw.get("reality") or "").strip().casefold()
    if reality and reality != "physical":
        return "excluded", None, f"non_physical:{reality}"

    raw_platform = str(hw.get("platform") or "").strip()
    plat_low = raw_platform.casefold()
    raw_dev_type = str(hw.get("deviceType") or "").strip()
    dev_type_low = raw_dev_type.casefold()
    product_type = str(hw.get("productType") or "").strip()
    prod_low = product_type.casefold()
    marketing_name = str(hw.get("marketingName") or "").strip()
    mkt_low = marketing_name.casefold()

    if plat_low in _EXCLUDED_PLATFORMS or dev_type_low in _EXCLUDED_DEVICE_TYPES:
        return "excluded", None, f"non_ios:{plat_low or dev_type_low}"

    is_ios = (
        plat_low in _IOS_PLATFORMS
        or dev_type_low in _IOS_DEVICE_TYPES
        or prod_low.startswith(_IOS_PRODUCT_PREFIXES)
        or mkt_low.startswith(_IOS_PRODUCT_PREFIXES)
    )
    if not is_ios:
        return "excluded", None, "unknown_device_class"

    # Strictly use hardwareProperties.udid — NEVER substitute CoreDevice identifier.
    udid = str(hw.get("udid") or "").strip()
    if not is_valid_ios_udid(udid):
        return "excluded", None, "missing_hardware_udid"
    if _UUID_844412_RE.match(udid):
        return "excluded", None, "coredevice_uuid_not_udid"

    coredevice_id = str(entry.get("identifier") or "").strip()
    name = str(dev_props.get("name") or marketing_name or product_type or raw_dev_type or "iOS device").strip()
    model = marketing_name or product_type or raw_dev_type or _infer_model_from_name(name)
    os_version = str(dev_props.get("osVersionNumber") or "").strip()
    os_build = str(dev_props.get("osBuildUpdate") or "").strip()

    tunnel = str(conn.get("tunnelState") or "").strip().casefold()
    pairing = str(conn.get("pairingState") or "").strip().casefold()
    raw_transport = str(conn.get("transportType") or "").strip().casefold()

    if pairing in {"unpaired", "rejected", "denied"}:
        bucket = "offline"
    elif tunnel in {"disconnected", "unavailable", "connecting"}:
        bucket = "offline"
    elif tunnel == "connected":
        bucket = "connected"
    elif not tunnel and raw_transport in {"wired", "usb", "localnetwork", "wifi"} and pairing == "paired":
        bucket = "connected"
    else:
        bucket = "offline"

    if bucket == "connected":
        if raw_transport in {"wired", "usb"}:
            transport = TRANSPORT_USB
            transport_verified = True
        elif raw_transport in {"localnetwork", "wifi", "wireless", "network"}:
            transport = TRANSPORT_WIRELESS
            transport_verified = True
        else:
            transport = TRANSPORT_UNVERIFIED
            transport_verified = False
    else:
        transport = TRANSPORT_OFFLINE
        transport_verified = False

    record: dict[str, Any] = {
        "udid": udid,
        "coredevice_id": coredevice_id,
        "name": name,
        "kind": "physical_candidate",
        "platform": "ios",
        "ios_platform": raw_platform or "iOS",
        "device_type": raw_dev_type or _infer_model_from_name(model),
        "model": model,
        "product_type": product_type,
        "manufacturer": "Apple",
        "os_version": os_version,
        "os_build": os_build,
        "state": "device" if bucket == "connected" else "offline",
        "transport": transport,
        "transport_verified": transport_verified,
        "pairing_state": pairing,
        "tunnel_state": tunnel,
        "origin_provenance": "ios_discovery",
        "device_origin": "physical",
        "form_factor": "physical",
        "is_synthetic": False,
        "physical_identity_observed": True,
        "source": "devicectl",
    }
    return bucket, record, ""


def parse_devicectl_json(payload: Any) -> dict[str, Any]:
    """Parse parsed ``xcrun devicectl list devices --json-output`` JSON content."""
    if not isinstance(payload, dict):
        raise ValueError("devicectl JSON root must be an object.")
    result = payload.get("result")
    if isinstance(result, dict):
        raw_devices = result.get("devices")
    else:
        raw_devices = payload.get("devices")
    if not isinstance(raw_devices, list):
        raise ValueError("devicectl JSON does not contain a devices list.")

    connected: dict[str, dict[str, Any]] = {}
    offline: dict[str, dict[str, Any]] = {}
    excluded_count = 0

    for entry in raw_devices:
        bucket, rec, _reason = _classify_devicectl_entry(entry)
        if bucket == "excluded" or rec is None:
            excluded_count += 1
            continue
        key = rec["udid"].casefold()
        if bucket == "connected":
            prev = connected.get(key)
            if prev is None or _transport_rank(rec["transport"]) > _transport_rank(prev["transport"]):
                if prev is not None and not rec.get("coredevice_id") and prev.get("coredevice_id"):
                    rec["coredevice_id"] = prev["coredevice_id"]
                connected[key] = rec
            elif prev is not None and not prev.get("coredevice_id") and rec.get("coredevice_id"):
                prev["coredevice_id"] = rec["coredevice_id"]
            offline.pop(key, None)
        else:
            if key not in connected and key not in offline:
                offline[key] = rec

    return {
        "devices": list(connected.values()),
        "offline_devices": list(offline.values()),
        "excluded_count": excluded_count,
    }


def _default_run_cmd(cmd: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )


def discover_ios_devices(
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    run_cmd: Callable[[list[str], float], Any] | None = None,
    platform_override: str | None = None,
) -> dict[str, Any]:
    """Discover connected physical iOS devices on macOS with zero side effects.

    Returns a structured dict with keys:
    ``status`` (``ok``|``unavailable``|``error``|``not_applicable``),
    ``devices``, ``offline_devices``, ``excluded_count``, ``source``, ``error``, ``checked_utc``.
    """
    checked_utc = _utc_now()
    host_platform = platform_override if platform_override is not None else sys.platform
    if host_platform != "darwin":
        return {
            "status": "not_applicable",
            "devices": [],
            "offline_devices": [],
            "excluded_count": 0,
            "source": "none",
            "error": "",
            "checked_utc": checked_utc,
        }

    bounded_timeout = max(0.5, min(60.0, float(timeout_s)))
    runner = run_cmd or _default_run_cmd

    devicectl_ok = False
    devicectl_missing = False
    devicectl_err = ""
    devicectl_parsed: dict[str, Any] = {"devices": [], "offline_devices": [], "excluded_count": 0}

    tmp_fd, tmp_name = tempfile.mkstemp(prefix="puma-devicectl-", suffix=".json")
    os.close(tmp_fd)
    tmp_path = Path(tmp_name)
    try:
        try:
            proc = runner(
                ["xcrun", "devicectl", "list", "devices", "--json-output", str(tmp_path)],
                bounded_timeout,
            )
            rc = int(getattr(proc, "returncode", 1))
            stderr_txt = str(getattr(proc, "stderr", "") or "").strip()
            if rc != 0:
                devicectl_err = stderr_txt[:240] or f"devicectl exited with code {rc}."
            elif not tmp_path.is_file() or tmp_path.stat().st_size == 0:
                devicectl_err = "devicectl did not write JSON output."
            else:
                payload = json.loads(tmp_path.read_text(encoding="utf-8"))
                devicectl_parsed = parse_devicectl_json(payload)
                devicectl_ok = True
        except FileNotFoundError as exc:
            devicectl_missing = True
            devicectl_err = str(exc) or "xcrun was not found."
        except subprocess.TimeoutExpired:
            devicectl_err = f"devicectl timed out after {bounded_timeout:.1f}s."
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            devicectl_err = f"{type(exc).__name__}: {exc}"[:240]
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass

    xctrace_ok = False
    xctrace_missing = False
    xctrace_err = ""
    xctrace_parsed: dict[str, Any] = {"devices": [], "offline_devices": [], "excluded_count": 0}

    if not devicectl_missing:
        try:
            proc_xt = runner(["xcrun", "xctrace", "list", "devices"], bounded_timeout)
            rc_xt = int(getattr(proc_xt, "returncode", 1))
            stdout_xt = str(getattr(proc_xt, "stdout", "") or "")
            stderr_xt = str(getattr(proc_xt, "stderr", "") or "").strip()
            if rc_xt != 0:
                xctrace_err = stderr_xt[:240] or f"xctrace exited with code {rc_xt}."
            elif "== Devices ==" not in stdout_xt:
                xctrace_err = "xctrace output did not contain a '== Devices ==' section."
            else:
                xctrace_parsed = parse_xctrace_sections(stdout_xt)
                xctrace_ok = True
        except FileNotFoundError as exc:
            xctrace_missing = True
            xctrace_err = str(exc) or "xcrun was not found."
        except subprocess.TimeoutExpired:
            xctrace_err = f"xctrace timed out after {bounded_timeout:.1f}s."
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
            xctrace_err = f"{type(exc).__name__}: {exc}"[:240]

    if not devicectl_ok and not xctrace_ok:
        status = "unavailable" if (devicectl_missing or (xctrace_missing and not devicectl_err)) else "error"
        err_parts = [e for e in (devicectl_err, xctrace_err) if e]
        return {
            "status": status,
            "devices": [],
            "offline_devices": [],
            "excluded_count": 0,
            "source": "none",
            "error": "; ".join(dict.fromkeys(err_parts)),
            "checked_utc": checked_utc,
        }

    connected: dict[str, dict[str, Any]] = {}
    offline: dict[str, dict[str, Any]] = {}
    excluded_count = 0
    used_xctrace_extra = False

    if devicectl_ok:
        excluded_count += int(devicectl_parsed["excluded_count"])
        for dev in devicectl_parsed["devices"]:
            connected[dev["udid"].casefold()] = dict(dev)
        for dev in devicectl_parsed["offline_devices"]:
            key = dev["udid"].casefold()
            if key not in connected:
                offline[key] = dict(dev)

    if xctrace_ok:
        if not devicectl_ok:
            excluded_count += int(xctrace_parsed["excluded_count"])
            for dev in xctrace_parsed["devices"]:
                connected[dev["udid"].casefold()] = dict(dev)
            for dev in xctrace_parsed["offline_devices"]:
                key = dev["udid"].casefold()
                if key not in connected:
                    offline[key] = dict(dev)
        else:
            # Cross-check only: devicectl stays authoritative for known UDIDs (including offline state).
            for dev in xctrace_parsed["devices"]:
                key = dev["udid"].casefold()
                if key in connected or key in offline:
                    continue
                connected[key] = dict(dev)
                used_xctrace_extra = True
            for dev in xctrace_parsed["offline_devices"]:
                key = dev["udid"].casefold()
                if key in connected or key in offline:
                    continue
                offline[key] = dict(dev)
                used_xctrace_extra = True

    if devicectl_ok and (used_xctrace_extra or (xctrace_ok and not devicectl_parsed["devices"] and not devicectl_parsed["offline_devices"])):
        source = "devicectl+xctrace" if used_xctrace_extra else "devicectl"
    elif devicectl_ok:
        source = "devicectl"
    else:
        source = "xctrace"

    return {
        "status": "ok",
        "devices": list(connected.values()),
        "offline_devices": list(offline.values()),
        "excluded_count": excluded_count,
        "source": source,
        "error": "" if (devicectl_ok and xctrace_ok) else (xctrace_err if devicectl_ok else devicectl_err),
        "checked_utc": checked_utc,
    }
