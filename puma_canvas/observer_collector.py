"""Lightweight, read-only platform and app version checkpoint collector and analyser.

Pure stdlib top-level imports only. Never starts Appium or WebDriverAgent, never
launches target apps, never runs ``adb reconnect``, and never persists raw device
serials or UDIDs.
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Iterable, Mapping
import uuid

_LOG = logging.getLogger(__name__)

DEFAULT_TIMEOUT_S = 10.0

METHOD_ANDROID_OS = "adb_getprop_targeted"
METHOD_ANDROID_APP = "adb_dumpsys_package_targeted"
METHOD_IOS_DEVICECTL_OS = "ios_devicectl_targeted"
METHOD_IOS_XCTRACE_OS = "ios_xctrace_targeted"
METHOD_IOS_DEVICECTL_BUNDLED_APP = "ios_devicectl_os_derived_bundled_app"
METHOD_IOS_XCTRACE_BUNDLED_APP = "ios_xctrace_os_derived_bundled_app"
METHOD_IOS_XCUITEST_NOT_RUN = "ios_xcuitest_not_run"

ANDROID_OS_FIELDS: tuple[str, ...] = (
    "os_version",
    "os_build",
    "build_fingerprint",
    "security_patch",
    "api_level",
)
IOS_OS_FIELDS: tuple[str, ...] = ("os_version", "os_build")
NON_OBSERVED_STATUSES: frozenset[str] = frozenset({
    "unavailable",
    "unsupported",
    "permission_denied",
    "failed",
    "not_requested",
})
_UNPAIRED_STATES: frozenset[str] = frozenset({"unpaired", "rejected", "denied"})

_PACKAGE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]+(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_INACTIVE_DUMPSYS_SECTION_RE = re.compile(
    r"(?mi)^\s*(?:Hidden system packages|Disabled system packages|Dexopt state)\s*:"
)
_VERSION_NAME_RE = re.compile(r"(?m)^\s*versionName=([^\n]+)$")
_VERSION_CODE_RE = re.compile(r"(?m)^\s*versionCode=(\d+)(?:\s|$)")
_FIRST_INSTALL_RE = re.compile(r"(?m)^\s*firstInstallTime=([^\n]+)$")
_LAST_UPDATE_RE = re.compile(r"(?m)^\s*lastUpdateTime=([^\n]+)$")

_ANDROID_PROPS_SHELL_CMD = (
    "echo __OBS_REL__; getprop ro.build.version.release; "
    "echo __OBS_DISP__; getprop ro.build.display.id; "
    "echo __OBS_FP__; getprop ro.build.fingerprint; "
    "echo __OBS_SYS_FP__; getprop ro.system.build.fingerprint; "
    "echo __OBS_PATCH__; getprop ro.build.version.security_patch; "
    "echo __OBS_SDK__; getprop ro.build.version.sdk; "
    "echo __OBS_END__"
)
_ANDROID_PROPS_SPLIT_RE = re.compile(
    r"(?m)^[ \t]*(__OBS_(?:REL|DISP|FP|SYS_FP|PATCH|SDK|END)__)[ \t]*$"
)

AdbRunner = Callable[[list[str]], Any]


def is_valid_package_name(pkg: str) -> bool:
    """Return True if ``pkg`` matches the strict Android package identifier regex."""
    return bool(isinstance(pkg, str) and _PACKAGE_NAME_RE.fullmatch(pkg))


def _clean_install_timestamp(raw: str) -> str:
    text = str(raw or "").strip()
    if not text or text.casefold() in {"null", "none"} or text.startswith("1970-"):
        return ""
    return text


def parse_dumpsys_package_version(text: str) -> dict[str, Any]:
    """Parse active package metadata from targeted ``dumpsys package <pkg>`` output.

    Strips ``Hidden system packages:``, ``Disabled system packages:``, and
    ``Dexopt state:`` sections before extracting fields, and ignores ``1970-*``
    placeholder timestamps.
    """
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    active = _INACTIVE_DUMPSYS_SECTION_RE.split(normalized, maxsplit=1)[0]

    ver_match = _VERSION_NAME_RE.search(active)
    code_match = _VERSION_CODE_RE.search(active)
    first_match = _FIRST_INSTALL_RE.search(active)
    update_match = _LAST_UPDATE_RE.search(active)

    version_name = ver_match.group(1).strip() if ver_match else ""
    version_code = code_match.group(1).strip() if code_match else ""
    found = bool(version_name or version_code)
    if not found:
        return {
            "found": False,
            "version_name": "",
            "version_code": "",
            "first_install_time": "",
            "last_update_time": "",
        }
    return {
        "found": True,
        "version_name": version_name,
        "version_code": version_code,
        "first_install_time": _clean_install_timestamp(first_match.group(1) if first_match else ""),
        "last_update_time": _clean_install_timestamp(update_match.group(1) if update_match else ""),
    }


def _now_utc_and_offset(now_iso: str | None = None) -> tuple[str, str]:
    if now_iso:
        raw = str(now_iso).strip()
        iso_norm = raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw
        parsed = datetime.fromisoformat(iso_norm)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
            offset_str = "+00:00"
        else:
            raw_off = parsed.strftime("%z")
            offset_str = f"{raw_off[:3]}:{raw_off[3:]}" if len(raw_off) == 5 else "+00:00"
        return parsed.astimezone(timezone.utc).isoformat(timespec="milliseconds"), offset_str
    local_now = datetime.now().astimezone()
    raw_off = local_now.strftime("%z")
    offset_str = f"{raw_off[:3]}:{raw_off[3:]}" if len(raw_off) == 5 else "+00:00"
    return local_now.astimezone(timezone.utc).isoformat(timespec="milliseconds"), offset_str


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


def _scrub_secret_id(text: str, raw_id: str) -> str:
    cleaned = str(text or "").strip()
    ident = str(raw_id or "").strip()
    if cleaned and ident and len(ident) >= 4:
        cleaned = cleaned.replace(ident, "<DEVICE_ID>")
    return cleaned[:240]


def _default_adb_runner(timeout_s: float) -> AdbRunner:
    adb_bin = shutil.which("adb") or "adb"

    def _run(args: list[str]) -> tuple[int, str, str]:
        proc = subprocess.run(
            [adb_bin, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
        return int(proc.returncode), str(proc.stdout or ""), str(proc.stderr or "")

    return _run


def _unpack_adb_result(raw: Any) -> tuple[int, str, str]:
    if isinstance(raw, tuple):
        rc = int(raw[0])
        stdout = str(raw[1] or "") if len(raw) > 1 else ""
        stderr = str(raw[2] or "") if len(raw) > 2 else ""
        return rc, stdout, stderr
    rc = int(getattr(raw, "returncode", 1))
    stdout = str(getattr(raw, "stdout", "") or "")
    stderr = str(getattr(raw, "stderr", "") or "")
    return rc, stdout, stderr


def _parse_android_props_output(stdout: str) -> dict[str, str]:
    normalized = str(stdout or "").replace("\r\n", "\n").replace("\r", "\n")
    parts = _ANDROID_PROPS_SPLIT_RE.split(normalized)
    sections: dict[str, str] = {}
    if len(parts) < 3:
        return sections
    for idx in range(1, len(parts) - 1, 2):
        marker = parts[idx].strip()
        if marker == "__OBS_END__":
            break
        sections[marker] = parts[idx + 1].strip()
    return sections


def _make_reading(
    *,
    platform: str,
    target_kind: str,
    target_identifier: str,
    field: str,
    value: str,
    status: str,
    collection_method: str,
    is_os_derived: bool = False,
    observed_at_utc: str = "",
    observed_tz_offset: str = "",
    detail_code: str = "",
    error_summary: str = "",
    extra: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "platform": platform,
        "target_kind": target_kind,
        "target_identifier": target_identifier,
        "field": field,
        "value": str(value or ""),
        "status": status,
        "collection_method": collection_method,
        "is_os_derived": bool(is_os_derived),
        "observed_at_utc": observed_at_utc,
        "observed_tz_offset": observed_tz_offset,
        "detail_code": detail_code,
        "error_summary": error_summary,
    }
    if extra:
        for k, v in extra.items():
            if k not in item:
                item[k] = v
    return item


def _normalize_android_targets(target_packages: Iterable[Any] | None) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for entry in target_packages or ():
        if isinstance(entry, Mapping):
            pkg = str(entry.get("package") or entry.get("package_name") or entry.get("target_identifier") or "").strip()
        else:
            pkg = str(entry or "").strip()
        if not pkg or pkg in seen:
            continue
        seen.add(pkg)
        out.append(pkg)
    return out


def _normalize_ios_targets(target_apps: Iterable[Any] | None) -> list[dict[str, str]]:
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for entry in target_apps or ():
        if isinstance(entry, Mapping):
            app_id = str(entry.get("app_id") or entry.get("id") or "").strip()
            bundle_id = str(entry.get("package") or entry.get("bundle_id") or entry.get("package_name") or "").strip()
            target_id = str(entry.get("target_identifier") or app_id or bundle_id).strip()
        else:
            raw = str(entry or "").strip()
            if not raw:
                continue
            app_id = raw if not ("." in raw and not raw.startswith("ios_")) else ""
            bundle_id = raw if "." in raw else ""
            target_id = raw
        if not target_id or target_id in seen:
            continue
        seen.add(target_id)
        out.append({
            "app_id": app_id,
            "bundle_id": bundle_id,
            "target_identifier": target_id,
        })
    return out


def _classify_adb_state_failure(stdout: str, stderr: str, serial: str) -> tuple[str, str, str]:
    combined = f"{stdout}\n{stderr}".strip()
    low = combined.casefold()
    if "unauthorized" in low:
        return "permission_denied", "adb_unauthorized", _scrub_secret_id(combined or "ADB device unauthorized.", serial)
    if "offline" in low:
        return "unavailable", "device_offline", _scrub_secret_id(combined or "ADB device offline.", serial)
    if any(tok in low for tok in ("no devices", "not found", "no emulators", "disconnected", "cannot connect")):
        return "unavailable", "device_absent", _scrub_secret_id(combined or "ADB device absent.", serial)
    return "failed", "adb_get_state_failed", _scrub_secret_id(combined or "ADB get-state failed.", serial)


def collect_android_checkpoint(
    serial: str,
    target_packages: Iterable[Any] = (),
    *,
    adb_runner: AdbRunner | None = None,
    host_os: str | None = None,
    now_iso: str | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> list[dict[str, Any]]:
    """Collect targeted Android OS properties and per-package dumpsys readings.

    Never executes ``dumpsys package packages``, never launches apps, never
    starts Appium, and never runs ``adb reconnect``.
    """
    _ = host_os  # Accepted for signature parity across platform collectors.
    obs_utc, obs_off = _now_utc_and_offset(now_iso)
    clean_serial = str(serial or "").strip()
    targets = _normalize_android_targets(target_packages)
    runner = adb_runner or _default_adb_runner(timeout_s)
    readings: list[dict[str, Any]] = []

    def _emit_all_status(status: str, detail_code: str, error_summary: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for field in ANDROID_OS_FIELDS:
            out.append(_make_reading(
                platform="android",
                target_kind="os",
                target_identifier="android_os",
                field=field,
                value="",
                status=status,
                collection_method=METHOD_ANDROID_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code=detail_code,
                error_summary=error_summary,
            ))
        for pkg in targets:
            safe_pkg = pkg if is_valid_package_name(pkg) else "<invalid_package>"
            for field in ("app_version", "app_build"):
                out.append(_make_reading(
                    platform="android",
                    target_kind="app",
                    target_identifier=pkg if is_valid_package_name(pkg) else safe_pkg,
                    field=field,
                    value="",
                    status=("failed" if not is_valid_package_name(pkg) else status),
                    collection_method=METHOD_ANDROID_APP,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code=("invalid_package_name" if not is_valid_package_name(pkg) else detail_code),
                    error_summary=("Invalid Android package identifier." if not is_valid_package_name(pkg) else error_summary),
                ))
        return out

    if not clean_serial:
        return _emit_all_status("unavailable", "missing_device_serial", "Device serial is blank.")

    try:
        state_rc, state_out, state_err = _unpack_adb_result(runner(["-s", clean_serial, "get-state"]))
    except subprocess.TimeoutExpired:
        return _emit_all_status("failed", "adb_timeout", "ADB get-state timed out.")
    except FileNotFoundError:
        return _emit_all_status("unavailable", "adb_not_found", "ADB executable was not found.")
    except Exception as exc:
        return _emit_all_status("failed", "adb_error", _scrub_secret_id(f"{type(exc).__name__}: {exc}", clean_serial))

    if state_rc != 0 or state_out.strip().casefold() != "device":
        st, code, msg = _classify_adb_state_failure(state_out, state_err, clean_serial)
        return _emit_all_status(st, code, msg)

    # Single lightweight delimited getprop batch reading distinct OS fields.
    try:
        prop_rc, prop_out, prop_err = _unpack_adb_result(
            runner(["-s", clean_serial, "shell", _ANDROID_PROPS_SHELL_CMD])
        )
    except subprocess.TimeoutExpired:
        prop_rc, prop_out, prop_err, prop_exc_code = -1, "", "ADB getprop timed out.", "adb_timeout"
    except FileNotFoundError:
        prop_rc, prop_out, prop_err, prop_exc_code = -1, "", "ADB executable was not found.", "adb_not_found"
    except Exception as exc:
        prop_rc, prop_out, prop_err, prop_exc_code = -1, "", f"{type(exc).__name__}: {exc}", "adb_error"
    else:
        prop_exc_code = ""

    if prop_rc != 0:
        if prop_exc_code == "adb_not_found":
            p_status, p_code, p_msg = "unavailable", "adb_not_found", _scrub_secret_id(prop_err, clean_serial)
        elif prop_exc_code:
            p_status, p_code, p_msg = "failed", prop_exc_code, _scrub_secret_id(prop_err, clean_serial)
        else:
            p_status, p_code, p_msg = _classify_adb_state_failure(prop_out, prop_err, clean_serial)
            if p_code == "adb_get_state_failed":
                p_code = "getprop_failed"
                p_msg = _scrub_secret_id(prop_err or f"getprop exited with code {prop_rc}.", clean_serial)
        for field in ANDROID_OS_FIELDS:
            readings.append(_make_reading(
                platform="android",
                target_kind="os",
                target_identifier="android_os",
                field=field,
                value="",
                status=p_status,
                collection_method=METHOD_ANDROID_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code=p_code,
                error_summary=p_msg,
            ))
    else:
        sections = _parse_android_props_output(prop_out)
        primary_fp = sections.get("__OBS_FP__", "")
        fallback_fp = sections.get("__OBS_SYS_FP__", "")
        if primary_fp:
            fp_value, fp_detail = primary_fp, ""
        elif fallback_fp:
            fp_value, fp_detail = fallback_fp, "fallback_system_build_fingerprint"
        else:
            fp_value, fp_detail = "", "property_empty"

        prop_values: tuple[tuple[str, str, str], ...] = (
            ("os_version", sections.get("__OBS_REL__", ""), ""),
            ("os_build", sections.get("__OBS_DISP__", ""), ""),
            ("build_fingerprint", fp_value, fp_detail),
            ("security_patch", sections.get("__OBS_PATCH__", ""), ""),
            ("api_level", sections.get("__OBS_SDK__", ""), ""),
        )
        for field, val, detail in prop_values:
            if val:
                readings.append(_make_reading(
                    platform="android",
                    target_kind="os",
                    target_identifier="android_os",
                    field=field,
                    value=val,
                    status="observed",
                    collection_method=METHOD_ANDROID_OS,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code=detail,
                ))
            else:
                readings.append(_make_reading(
                    platform="android",
                    target_kind="os",
                    target_identifier="android_os",
                    field=field,
                    value="",
                    status="unavailable",
                    collection_method=METHOD_ANDROID_OS,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code=detail or "property_empty",
                ))

    # Targeted dumpsys package <pkg> per requested target package only.
    for pkg in targets:
        if not is_valid_package_name(pkg):
            for field in ("app_version", "app_build"):
                readings.append(_make_reading(
                    platform="android",
                    target_kind="app",
                    target_identifier=pkg,
                    field=field,
                    value="",
                    status="failed",
                    collection_method=METHOD_ANDROID_APP,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code="invalid_package_name",
                    error_summary="Invalid Android package identifier.",
                ))
            continue

        try:
            d_rc, d_out, d_err = _unpack_adb_result(
                runner(["-s", clean_serial, "shell", "dumpsys", "package", pkg])
            )
        except subprocess.TimeoutExpired:
            d_rc, d_out, d_err, d_exc_code = -1, "", "Targeted dumpsys timed out.", "adb_timeout"
        except FileNotFoundError:
            d_rc, d_out, d_err, d_exc_code = -1, "", "ADB executable was not found.", "adb_not_found"
        except Exception as exc:
            d_rc, d_out, d_err, d_exc_code = -1, "", f"{type(exc).__name__}: {exc}", "adb_error"
        else:
            d_exc_code = ""

        if d_rc != 0:
            if d_exc_code == "adb_not_found":
                d_status, d_code, d_msg = "unavailable", "adb_not_found", _scrub_secret_id(d_err, clean_serial)
            elif d_exc_code:
                d_status, d_code, d_msg = "failed", d_exc_code, _scrub_secret_id(d_err, clean_serial)
            else:
                d_status, d_code, d_msg = _classify_adb_state_failure(d_out, d_err, clean_serial)
                if d_code == "adb_get_state_failed":
                    d_code = "dumpsys_failed"
                    d_msg = _scrub_secret_id(d_err or f"dumpsys package exited with code {d_rc}.", clean_serial)
            for field in ("app_version", "app_build"):
                readings.append(_make_reading(
                    platform="android",
                    target_kind="app",
                    target_identifier=pkg,
                    field=field,
                    value="",
                    status=d_status,
                    collection_method=METHOD_ANDROID_APP,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code=d_code,
                    error_summary=d_msg,
                ))
            continue

        parsed = parse_dumpsys_package_version(d_out)
        if not parsed["found"]:
            for field in ("app_version", "app_build"):
                readings.append(_make_reading(
                    platform="android",
                    target_kind="app",
                    target_identifier=pkg,
                    field=field,
                    value="",
                    status="unavailable",
                    collection_method=METHOD_ANDROID_APP,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code="not_installed",
                ))
            continue

        extra_meta = {
            "first_install_time": parsed["first_install_time"],
            "last_update_time": parsed["last_update_time"],
        }
        if parsed["version_name"]:
            readings.append(_make_reading(
                platform="android",
                target_kind="app",
                target_identifier=pkg,
                field="app_version",
                value=parsed["version_name"],
                status="observed",
                collection_method=METHOD_ANDROID_APP,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                extra=extra_meta,
            ))
        else:
            readings.append(_make_reading(
                platform="android",
                target_kind="app",
                target_identifier=pkg,
                field="app_version",
                value="",
                status="unavailable",
                collection_method=METHOD_ANDROID_APP,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="version_name_missing",
                extra=extra_meta,
            ))
        if parsed["version_code"]:
            readings.append(_make_reading(
                platform="android",
                target_kind="app",
                target_identifier=pkg,
                field="app_build",
                value=parsed["version_code"],
                status="observed",
                collection_method=METHOD_ANDROID_APP,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                extra=extra_meta,
            ))
        else:
            readings.append(_make_reading(
                platform="android",
                target_kind="app",
                target_identifier=pkg,
                field="app_build",
                value="",
                status="unavailable",
                collection_method=METHOD_ANDROID_APP,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="version_code_missing",
                extra=extra_meta,
            ))

    return readings


def _match_ios_device(
    device: Mapping[str, Any],
    candidates: Iterable[Any],
) -> dict[str, Any] | None:
    target_udid = str(device.get("udid") or device.get("serial") or device.get("hardware_serial") or "").strip().casefold()
    target_cd = str(device.get("coredevice_id") or "").strip().casefold()
    if not target_udid and not target_cd:
        return None
    for cand in candidates or ():
        if not isinstance(cand, Mapping):
            continue
        cand_udid = str(cand.get("udid") or "").strip().casefold()
        cand_cd = str(cand.get("coredevice_id") or cand.get("identifier") or "").strip().casefold()
        if target_udid and cand_udid and cand_udid == target_udid:
            return dict(cand)
        if target_cd and cand_cd and cand_cd == target_cd:
            return dict(cand)
    return None


def _default_ios_discover() -> dict[str, Any]:
    from puma_canvas import ios_discovery
    return ios_discovery.discover_ios_devices()


def collect_ios_checkpoint(
    device: Mapping[str, Any],
    target_apps: Iterable[Any] = (),
    *,
    host_os: str | None = None,
    ios_discover_fn: Callable[[], dict[str, Any]] | None = None,
    now_iso: str | None = None,
) -> list[dict[str, Any]]:
    """Collect read-only iOS OS and bundled-app checkpoints without starting WDA.

    Third-party iOS apps are always emitted as ``unsupported`` with
    ``detail_code="third_party_ios_requires_session"``.
    """
    from puma_canvas import version_policy

    obs_utc, obs_off = _now_utc_and_offset(now_iso)
    host = str(host_os if host_os is not None else sys.platform).strip().lower()
    targets = _normalize_ios_targets(target_apps)
    readings: list[dict[str, Any]] = []

    if not host.startswith("darwin"):
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="unsupported",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_host_not_macos",
            ))
        for tgt in targets:
            is_bundled = version_policy.is_bundled_ios_app(tgt["app_id"], tgt["bundle_id"])
            readings.append(_make_reading(
                platform="ios",
                target_kind="app",
                target_identifier=tgt["target_identifier"],
                field="app_version",
                value="",
                status="unsupported",
                collection_method=(METHOD_IOS_DEVICECTL_BUNDLED_APP if is_bundled else METHOD_IOS_XCUITEST_NOT_RUN),
                is_os_derived=is_bundled,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_host_not_macos",
            ))
        return readings

    def _emit_ios_targets_with_state(
        *,
        app_status: str,
        app_detail: str,
        app_error: str,
        method_bundled: str,
        os_version: str = "",
    ) -> None:
        for tgt in targets:
            is_bundled = version_policy.is_bundled_ios_app(tgt["app_id"], tgt["bundle_id"])
            if not is_bundled:
                readings.append(_make_reading(
                    platform="ios",
                    target_kind="app",
                    target_identifier=tgt["target_identifier"],
                    field="app_version",
                    value="",
                    status="unsupported",
                    collection_method=METHOD_IOS_XCUITEST_NOT_RUN,
                    is_os_derived=False,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code="third_party_ios_requires_session",
                ))
                continue
            if app_status == "observed" and os_version:
                readings.append(_make_reading(
                    platform="ios",
                    target_kind="app",
                    target_identifier=tgt["target_identifier"],
                    field="app_version",
                    value=os_version,
                    status="observed",
                    collection_method=method_bundled,
                    is_os_derived=True,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                ))
            else:
                readings.append(_make_reading(
                    platform="ios",
                    target_kind="app",
                    target_identifier=tgt["target_identifier"],
                    field="app_version",
                    value="",
                    status=("unavailable" if app_status == "observed" else app_status),
                    collection_method=method_bundled,
                    is_os_derived=True,
                    observed_at_utc=obs_utc,
                    observed_tz_offset=obs_off,
                    detail_code=("os_version_missing" if app_status == "observed" else app_detail),
                    error_summary=app_error,
                ))

    discover_fn = ios_discover_fn or _default_ios_discover
    raw_serial = str(device.get("udid") or device.get("serial") or device.get("hardware_serial") or "").strip()
    try:
        disc = discover_fn()
    except Exception as exc:
        err_msg = _scrub_secret_id(f"{type(exc).__name__}: {exc}", raw_serial)
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="failed",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_discovery_failed",
                error_summary=err_msg,
            ))
        _emit_ios_targets_with_state(
            app_status="failed",
            app_detail="ios_discovery_failed",
            app_error=err_msg,
            method_bundled=METHOD_IOS_DEVICECTL_BUNDLED_APP,
        )
        return readings

    if not isinstance(disc, Mapping):
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="failed",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_discovery_invalid_payload",
            ))
        _emit_ios_targets_with_state(
            app_status="failed",
            app_detail="ios_discovery_invalid_payload",
            app_error="iOS discovery returned an invalid payload.",
            method_bundled=METHOD_IOS_DEVICECTL_BUNDLED_APP,
        )
        return readings

    disc_status = str(disc.get("status") or "").strip().casefold()
    disc_err = _scrub_secret_id(str(disc.get("error") or ""), raw_serial)
    disc_src = str(disc.get("source") or "").strip().casefold()
    if disc_status == "not_applicable":
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="unsupported",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_host_not_macos",
            ))
        for tgt in targets:
            is_bundled = version_policy.is_bundled_ios_app(tgt["app_id"], tgt["bundle_id"])
            readings.append(_make_reading(
                platform="ios",
                target_kind="app",
                target_identifier=tgt["target_identifier"],
                field="app_version",
                value="",
                status="unsupported",
                collection_method=(METHOD_IOS_DEVICECTL_BUNDLED_APP if is_bundled else METHOD_IOS_XCUITEST_NOT_RUN),
                is_os_derived=is_bundled,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_host_not_macos",
            ))
        return readings

    if disc_status in {"error", "failed"}:
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="failed",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_discovery_failed",
                error_summary=disc_err,
            ))
        _emit_ios_targets_with_state(
            app_status="failed",
            app_detail="ios_discovery_failed",
            app_error=disc_err,
            method_bundled=METHOD_IOS_DEVICECTL_BUNDLED_APP,
        )
        return readings

    if disc_status == "unavailable":
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="unavailable",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="ios_discovery_unavailable",
                error_summary=disc_err,
            ))
        _emit_ios_targets_with_state(
            app_status="unavailable",
            app_detail="ios_discovery_unavailable",
            app_error=disc_err,
            method_bundled=METHOD_IOS_DEVICECTL_BUNDLED_APP,
        )
        return readings

    online_match = _match_ios_device(device, disc.get("devices") or ())
    offline_match = None if online_match is not None else _match_ios_device(device, disc.get("offline_devices") or ())
    matched = online_match or offline_match

    if matched is None:
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="unavailable",
                collection_method=METHOD_IOS_DEVICECTL_OS,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="device_absent",
            ))
        _emit_ios_targets_with_state(
            app_status="unavailable",
            app_detail="device_absent",
            app_error="",
            method_bundled=METHOD_IOS_DEVICECTL_BUNDLED_APP,
        )
        return readings

    match_src = str(matched.get("source") or disc_src or "devicectl").strip().casefold()
    is_xctrace = match_src == "xctrace" or "devicectl" not in match_src
    os_method = METHOD_IOS_XCTRACE_OS if is_xctrace else METHOD_IOS_DEVICECTL_OS
    bundled_method = METHOD_IOS_XCTRACE_BUNDLED_APP if is_xctrace else METHOD_IOS_DEVICECTL_BUNDLED_APP

    pairing_state = str(matched.get("pairing_state") or matched.get("pairingState") or "").strip().casefold()
    if pairing_state in _UNPAIRED_STATES:
        detail = f"ios_pairing_{pairing_state}"
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="permission_denied",
                collection_method=os_method,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code=detail,
            ))
        _emit_ios_targets_with_state(
            app_status="permission_denied",
            app_detail=detail,
            app_error="",
            method_bundled=bundled_method,
        )
        return readings

    if online_match is None or str(matched.get("state") or "").strip().casefold() == "offline":
        for field in IOS_OS_FIELDS:
            readings.append(_make_reading(
                platform="ios",
                target_kind="os",
                target_identifier="ios_os",
                field=field,
                value="",
                status="unavailable",
                collection_method=os_method,
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="device_offline",
            ))
        _emit_ios_targets_with_state(
            app_status="unavailable",
            app_detail="device_offline",
            app_error="",
            method_bundled=bundled_method,
        )
        return readings

    os_version = str(matched.get("os_version") or "").strip()
    os_build = str(matched.get("os_build") or "").strip()

    if os_version:
        readings.append(_make_reading(
            platform="ios",
            target_kind="os",
            target_identifier="ios_os",
            field="os_version",
            value=os_version,
            status="observed",
            collection_method=os_method,
            observed_at_utc=obs_utc,
            observed_tz_offset=obs_off,
        ))
    else:
        readings.append(_make_reading(
            platform="ios",
            target_kind="os",
            target_identifier="ios_os",
            field="os_version",
            value="",
            status="unavailable",
            collection_method=os_method,
            observed_at_utc=obs_utc,
            observed_tz_offset=obs_off,
            detail_code="os_version_missing",
        ))

    if not is_xctrace and os_build:
        readings.append(_make_reading(
            platform="ios",
            target_kind="os",
            target_identifier="ios_os",
            field="os_build",
            value=os_build,
            status="observed",
            collection_method=os_method,
            observed_at_utc=obs_utc,
            observed_tz_offset=obs_off,
        ))
    else:
        readings.append(_make_reading(
            platform="ios",
            target_kind="os",
            target_identifier="ios_os",
            field="os_build",
            value="",
            status="unavailable",
            collection_method=os_method,
            observed_at_utc=obs_utc,
            observed_tz_offset=obs_off,
            detail_code=("xctrace_omits_os_build" if is_xctrace else "os_build_missing"),
        ))

    _emit_ios_targets_with_state(
        app_status="observed",
        app_detail="",
        app_error="",
        method_bundled=bundled_method,
        os_version=os_version,
    )
    return readings


def _infer_platform(device: Mapping[str, Any]) -> str:
    raw = str(device.get("platform") or "").strip().casefold()
    if raw:
        return raw
    if device.get("ios_platform") or device.get("udid") or device.get("coredevice_id"):
        return "ios"
    return "android"


def collect_checkpoint(
    device: Mapping[str, Any],
    target_apps: Iterable[Any] = (),
    *,
    checkpoint_kind: str,
    scenario_run_id: str = "",
    run_id: str = "",
    node_id: str = "",
    db: Any = None,
    adb_runner: AdbRunner | None = None,
    ios_discover_fn: Callable[[], dict[str, Any]] | None = None,
    host_os: str | None = None,
    now_iso: str | None = None,
    checkpoint_group_id: str = "",
    source_key_prefix: str = "",
    allow_opt_in_reconnect: bool = False,
) -> dict[str, Any]:
    """Collect and persist a platform/app version checkpoint for one device."""
    from puma_canvas import observer_store
    from puma_canvas import version_policy

    kind = str(checkpoint_kind or "").strip()
    if kind not in observer_store.CHECKPOINT_KINDS:
        raise ValueError(f"Unsupported checkpoint_kind: {kind!r}")
    if kind == "opt_in_reconnect" and not allow_opt_in_reconnect:
        raise PermissionError("opt_in_reconnect checkpoint requires explicit allow_opt_in_reconnect=True.")

    dev = dict(device or {})
    device_id = str(dev.get("id") or "").strip()
    device_epoch_id = str(
        dev.get("active_epoch_id") or dev.get("device_epoch_id") or dev.get("epoch_id") or ""
    ).strip()
    hw_sha = version_policy._extract_hardware_serial_sha256(dev)
    ep_sha = version_policy._extract_endpoint_sha256(dev)
    platform = _infer_platform(dev)
    group_id = str(checkpoint_group_id or "").strip() or f"ckg-{uuid.uuid4().hex[:16]}"
    sk_prefix = str(source_key_prefix or "").strip() or group_id
    obs_utc, obs_off = _now_utc_and_offset(now_iso)

    if platform == "android":
        raw_serial = str(dev.get("serial") or "").strip()
        raw_readings = collect_android_checkpoint(
            raw_serial,
            target_apps,
            adb_runner=adb_runner,
            host_os=host_os,
            now_iso=now_iso or obs_utc,
        )
    elif platform == "ios":
        raw_readings = collect_ios_checkpoint(
            dev,
            target_apps,
            host_os=host_os,
            ios_discover_fn=ios_discover_fn,
            now_iso=now_iso or obs_utc,
        )
    else:
        raw_readings = [
            _make_reading(
                platform=platform or "unknown",
                target_kind="os",
                target_identifier=f"{platform or 'unknown'}_os",
                field="os_version",
                value="",
                status="unsupported",
                collection_method="unsupported_platform",
                observed_at_utc=obs_utc,
                observed_tz_offset=obs_off,
                detail_code="unsupported_platform",
            )
        ]

    def _persist(conn: Any) -> list[dict[str, Any]]:
        observer_store.ensure_schema(conn)
        out: list[dict[str, Any]] = []
        for item in raw_readings:
            t_kind = str(item.get("target_kind") or "os")
            t_id = str(item.get("target_identifier") or "")
            field = str(item.get("field") or "")
            method = str(item.get("collection_method") or "")
            source_key = (
                f"{sk_prefix}:{device_id}:{device_epoch_id}:{kind}:"
                f"{t_kind}:{t_id}:{field}:{method}"
            )
            saved = observer_store.record_checkpoint(
                conn,
                checkpoint_group_id=group_id,
                checkpoint_kind=kind,
                device_id=device_id,
                device_epoch_id=device_epoch_id,
                hardware_serial_sha256=hw_sha,
                endpoint_sha256=ep_sha,
                platform=str(item.get("platform") or platform),
                target_kind=t_kind,
                target_identifier=t_id,
                field=field,
                value=str(item.get("value") or ""),
                status=str(item.get("status") or "unavailable"),
                collection_method=method,
                is_os_derived=bool(item.get("is_os_derived")),
                observed_at_utc=str(item.get("observed_at_utc") or obs_utc),
                observed_tz_offset=str(item.get("observed_tz_offset") or obs_off),
                scenario_run_id=str(scenario_run_id or ""),
                run_id=str(run_id or ""),
                node_id=str(node_id or ""),
                detail_code=str(item.get("detail_code") or ""),
                error_summary=str(item.get("error_summary") or ""),
                source_key=source_key,
            )
            out.append(saved)
        return out

    if db is not None:
        persisted = _persist(db)
    else:
        import workbench as wb
        with wb.transaction() as conn:
            persisted = _persist(conn)

    status_counts: dict[str, int] = {}
    for row in persisted:
        st = str(row.get("status") or "")
        status_counts[st] = status_counts.get(st, 0) + 1

    return {
        "checkpoint_group_id": group_id,
        "checkpoint_kind": kind,
        "device_id": device_id,
        "device_epoch_id": device_epoch_id,
        "platform": platform,
        "observed_at_utc": obs_utc,
        "observed_tz_offset": obs_off,
        "reading_count": len(persisted),
        "readings": persisted,
        "status_counts": status_counts,
    }


def collect_checkpoint_safe(*args: Any, **kwargs: Any) -> dict[str, Any]:
    """Best-effort wrapper around ``collect_checkpoint`` that never raises."""
    try:
        return collect_checkpoint(*args, **kwargs)
    except Exception as exc:
        _LOG.warning("Observer checkpoint collection failed (%s): %s", type(exc).__name__, exc)
        return {
            "checkpoint_group_id": str(kwargs.get("checkpoint_group_id") or ""),
            "checkpoint_kind": str(kwargs.get("checkpoint_kind") or ""),
            "reading_count": 0,
            "readings": [],
            "status_counts": {"failed": 1},
            "error_type": type(exc).__name__,
        }


def _compatible_collection_method(method: str) -> str:
    """Return exact normalized collection method so incompatible sources never compare."""
    return str(method or "").strip().casefold()


def _candidate_target_ids(target_identifier: str) -> set[str]:
    clean = str(target_identifier or "").strip()
    if not clean:
        return set()
    ids = {clean}
    try:
        from puma_canvas import version_policy
        if clean in version_policy.BUNDLED_IOS_APPS:
            ids.add(version_policy.BUNDLED_IOS_APPS[clean])
        else:
            for app_id, bundle_id in version_policy.BUNDLED_IOS_APPS.items():
                if bundle_id == clean:
                    ids.add(app_id)
    except Exception:
        pass
    return ids


def _entry_target_identifiers(entry: Mapping[str, Any]) -> set[str]:
    found: set[str] = set()
    for key in ("app_id", "package_name", "package", "app_package", "target_identifier", "bundle_id"):
        val = str(entry.get(key) or "").strip()
        if val:
            found.add(val)
    details = entry.get("details")
    if isinstance(details, Mapping):
        for key in ("app_id", "package_name", "package", "app_package", "target_identifier", "bundle_id"):
            val = str(details.get(key) or "").strip()
            if val:
                found.add(val)
    return found


def _match_affected_actions(
    journal_entries: Iterable[Mapping[str, Any]] | None,
    *,
    device_id: str,
    device_epoch_id: str,
    target_kind: str,
    target_identifier: str,
    field: str,
    interval_start_utc: str,
    interval_end_utc: str,
    interval_start_dt: datetime | None,
    interval_end_dt: datetime | None,
) -> list[dict[str, Any]]:
    if not journal_entries or interval_start_dt is None or interval_end_dt is None:
        return []
    target_aliases = _candidate_target_ids(target_identifier) if target_kind == "app" else set()
    matched: list[dict[str, Any]] = []

    for entry in journal_entries:
        if not isinstance(entry, Mapping):
            continue
        if str(entry.get("entry_kind") or "").strip().casefold() == "lifecycle_event":
            continue
        e_dev = str(entry.get("device_id") or "").strip()
        if e_dev != device_id:
            continue
        e_ep = str(entry.get("device_epoch_id") or entry.get("epoch_id") or "").strip()
        if device_epoch_id and e_ep != device_epoch_id:
            continue
        if not device_epoch_id and e_ep:
            continue
        if target_kind == "app":
            entry_ids = _entry_target_identifiers(entry)
            if not entry_ids or not (entry_ids & target_aliases):
                continue
        raw_start = str(entry.get("started_at") or entry.get("occurred_at") or "").strip()
        raw_end = str(entry.get("finished_at") or entry.get("ended_at") or raw_start).strip()
        e_start = _parse_iso_utc(raw_start)
        e_end = _parse_iso_utc(raw_end)
        if e_start is None or e_end is None:
            continue
        if e_end < e_start:
            e_end = e_start
        if not (e_start <= interval_end_dt and e_end >= interval_start_dt):
            continue
        matched.append({
            "entry_id": str(entry.get("id") or entry.get("entry_id") or ""),
            "run_id": str(entry.get("run_id") or ""),
            "scenario_run_id": str(entry.get("scenario_run_id") or ""),
            "device_id": e_dev,
            "device_epoch_id": e_ep,
            "app_id": str(entry.get("app_id") or ""),
            "package_name": str(entry.get("package_name") or entry.get("package") or entry.get("app_package") or ""),
            "action_id": str(entry.get("action_id") or ""),
            "target_identifier": target_identifier,
            "field": field,
            "started_at": raw_start,
            "finished_at": raw_end,
            "interval_start_utc": interval_start_utc,
            "interval_end_utc": interval_end_utc,
            "reason": "overlaps_observed_difference_interval",
            "auto_invalidated": False,
            "causal_claim": "none_observed_difference_only",
            "update_timestamp_inferred": False,
        })
    return matched


def analyse_device_checkpoints(
    db: Any,
    device_id: str,
    *,
    epoch_id: str | None = None,
    journal_entries: Iterable[Mapping[str, Any]] | None = None,
    limit: int = 5000,
) -> dict[str, Any]:
    """Analyse checkpoint readings for one device without causal or stability overclaims.

    Comparisons are strictly scoped to identical
    ``(device_id, device_epoch_id, platform, target_identifier, field, compatible_collection_method)``
    tuples.
    """
    from puma_canvas import observer_store

    did = str(device_id or "").strip()
    ep_filter = str(epoch_id).strip() if epoch_id is not None else None
    raw_rows = observer_store.list_checkpoints(
        db,
        device_id=did,
        epoch_id=ep_filter,
        limit=limit,
    )
    filtered: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_rows or ()):
        if not isinstance(row, Mapping):
            continue
        r_did = str(row.get("device_id") or "").strip()
        if r_did != did:
            continue
        r_ep = str(row.get("device_epoch_id") or "").strip()
        if ep_filter is not None and r_ep != ep_filter:
            continue
        item = dict(row)
        item["_orig_idx"] = idx
        item["_obs_dt"] = _parse_iso_utc(item.get("observed_at_utc"))
        filtered.append(item)

    # Sort chronologically ascending, preserving insertion order on equal timestamps.
    epoch_floor = datetime(1970, 1, 1, tzinfo=timezone.utc)
    filtered.sort(key=lambda r: (r["_obs_dt"] or epoch_floor, str(r.get("created_at") or ""), r["_orig_idx"]))

    coverage_warnings: list[dict[str, Any]] = []
    device_gap_events: dict[tuple[str, str], list[dict[str, Any]]] = {}
    groups: dict[tuple[str, str, str, str, str, str], list[dict[str, Any]]] = {}

    for row in filtered:
        st = str(row.get("status") or "").strip().casefold()
        r_ep = str(row.get("device_epoch_id") or "").strip()
        r_plat = str(row.get("platform") or "").strip().casefold()
        r_tid = str(row.get("target_identifier") or "").strip()
        r_field = str(row.get("field") or "").strip()
        r_method = str(row.get("collection_method") or "").strip()
        compat_method = _compatible_collection_method(r_method)

        if st in NON_OBSERVED_STATUSES:
            warning = {
                "checkpoint_group_id": str(row.get("checkpoint_group_id") or ""),
                "checkpoint_kind": str(row.get("checkpoint_kind") or ""),
                "device_id": did,
                "device_epoch_id": r_ep,
                "platform": r_plat,
                "target_kind": str(row.get("target_kind") or ""),
                "target_identifier": r_tid,
                "field": r_field,
                "collection_method": r_method,
                "status": st,
                "detail_code": str(row.get("detail_code") or ""),
                "error_summary": str(row.get("error_summary") or ""),
                "observed_at_utc": str(row.get("observed_at_utc") or ""),
                "removal_inferred": False,
            }
            coverage_warnings.append(warning)
            if st in {"unavailable", "failed", "permission_denied"}:
                device_gap_events.setdefault((did, r_ep), []).append({
                    "status": st,
                    "detail_code": str(row.get("detail_code") or ""),
                    "target_identifier": r_tid,
                    "field": r_field,
                    "observed_at_utc": str(row.get("observed_at_utc") or ""),
                    "checkpoint_kind": str(row.get("checkpoint_kind") or ""),
                    "_obs_dt": row["_obs_dt"],
                })

        gkey = (did, r_ep, r_plat, r_tid, r_field, compat_method)
        groups.setdefault(gkey, []).append(row)

    differences: list[dict[str, Any]] = []
    gaps: list[dict[str, Any]] = []
    affected_actions: list[dict[str, Any]] = []
    seen_affected: set[tuple[str, str, str, str, str]] = set()

    for (g_did, g_ep, g_plat, g_tid, g_field, _compat), series in groups.items():
        prev_obs: dict[str, Any] | None = None
        intermediate: list[dict[str, Any]] = []

        for row in series:
            st = str(row.get("status") or "").strip().casefold()
            if st != "observed":
                if prev_obs is not None:
                    intermediate.append({
                        "status": st,
                        "detail_code": str(row.get("detail_code") or ""),
                        "observed_at_utc": str(row.get("observed_at_utc") or ""),
                        "checkpoint_kind": str(row.get("checkpoint_kind") or ""),
                        "error_summary": str(row.get("error_summary") or ""),
                    })
                continue

            if prev_obs is not None:
                start_utc = str(prev_obs.get("observed_at_utc") or "")
                end_utc = str(row.get("observed_at_utc") or "")
                start_dt = prev_obs["_obs_dt"]
                end_dt = row["_obs_dt"]
                before_val = str(prev_obs.get("value") or "")
                after_val = str(row.get("value") or "")
                t_kind = str(row.get("target_kind") or prev_obs.get("target_kind") or "")
                method = str(row.get("collection_method") or prev_obs.get("collection_method") or "")

                dev_between: list[dict[str, Any]] = []
                if start_dt is not None and end_dt is not None:
                    for ev in device_gap_events.get((g_did, g_ep), ()):
                        ev_dt = ev["_obs_dt"]
                        if ev_dt is not None and start_dt <= ev_dt <= end_dt:
                            dev_between.append({
                                "status": ev["status"],
                                "detail_code": ev["detail_code"],
                                "target_identifier": ev["target_identifier"],
                                "field": ev["field"],
                                "observed_at_utc": ev["observed_at_utc"],
                                "checkpoint_kind": ev["checkpoint_kind"],
                            })

                reconnect_gap = (
                    str(row.get("checkpoint_kind") or "") == "opt_in_reconnect"
                    or str(prev_obs.get("checkpoint_kind") or "") == "opt_in_reconnect"
                )
                same_group = (
                    bool(prev_obs.get("checkpoint_group_id"))
                    and prev_obs.get("checkpoint_group_id") == row.get("checkpoint_group_id")
                )
                distinct_time_gap = (
                    not same_group
                    and before_val == after_val
                    and start_dt is not None
                    and end_dt is not None
                    and end_dt > start_dt
                )

                if intermediate or dev_between or reconnect_gap or distinct_time_gap:
                    if intermediate:
                        gap_reason = "intermediate_non_observed"
                    elif dev_between:
                        gap_reason = "intermediate_device_gap"
                    elif reconnect_gap:
                        gap_reason = "reconnect_gap"
                    else:
                        gap_reason = "discrete_checkpoint_gap"
                    gaps.append({
                        "device_id": g_did,
                        "device_epoch_id": g_ep,
                        "platform": g_plat,
                        "target_kind": t_kind,
                        "target_identifier": g_tid,
                        "field": g_field,
                        "collection_method": method,
                        "before_value": before_val,
                        "after_value": after_val,
                        "values_equal": before_val == after_val,
                        "interval_start_utc": start_utc,
                        "interval_end_utc": end_utc,
                        "reason": gap_reason,
                        "intermediate_statuses": list(intermediate) if intermediate else dev_between,
                        "stability_proven": False,
                    })

                if before_val != after_val:
                    row_affected = _match_affected_actions(
                        journal_entries,
                        device_id=g_did,
                        device_epoch_id=g_ep,
                        target_kind=t_kind,
                        target_identifier=g_tid,
                        field=g_field,
                        interval_start_utc=start_utc,
                        interval_end_utc=end_utc,
                        interval_start_dt=start_dt,
                        interval_end_dt=end_dt,
                    )
                    for item in row_affected:
                        dedup_key = (
                            item["entry_id"],
                            item["target_identifier"],
                            item["field"],
                            item["interval_start_utc"],
                            item["interval_end_utc"],
                        )
                        if dedup_key not in seen_affected:
                            seen_affected.add(dedup_key)
                            affected_actions.append(item)
                    differences.append({
                        "device_id": g_did,
                        "device_epoch_id": g_ep,
                        "platform": g_plat,
                        "target_kind": t_kind,
                        "target_identifier": g_tid,
                        "field": g_field,
                        "collection_method": method,
                        "before_value": before_val,
                        "after_value": after_val,
                        "before_checkpoint_group_id": str(prev_obs.get("checkpoint_group_id") or ""),
                        "after_checkpoint_group_id": str(row.get("checkpoint_group_id") or ""),
                        "before_checkpoint_kind": str(prev_obs.get("checkpoint_kind") or ""),
                        "after_checkpoint_kind": str(row.get("checkpoint_kind") or ""),
                        "interval_start_utc": start_utc,
                        "interval_end_utc": end_utc,
                        "intermediate_failures": list(intermediate),
                        "causal_claim": "none_observed_difference_only",
                        "removal_inferred": False,
                        "update_timestamp_inferred": False,
                        "potentially_affected_actions": row_affected,
                    })

            prev_obs = row
            intermediate = []

    return {
        "device_id": did,
        "epoch_filter": ep_filter,
        "reading_count": len(filtered),
        "stability_proven": False,
        "observation_basis": "discrete_point_readings_only",
        "differences": differences,
        "coverage_warnings": coverage_warnings,
        "gaps": gaps,
        "potentially_affected_actions": affected_actions,
    }
