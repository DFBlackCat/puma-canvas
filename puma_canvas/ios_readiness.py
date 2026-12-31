"""Authoritative six-dimension readiness evaluator for local iOS execution.

Pure Python standard library only so CLI diagnostics, validators, and UI
readiness projections share one consistent contract without importing Appium,
WebDriverAgent, or ``pumapy`` at module import time.
"""

from __future__ import annotations

import os
import sys
from typing import Any
from urllib.parse import urlsplit
import zlib

DEFAULT_APPIUM_URL = "http://127.0.0.1:4723"
WDA_PORT_BASE = 8200
MJPEG_PORT_BASE = 9200
WDA_PORT_SPAN = 800

IOS_HOST_MESSAGE = (
    "iOS actions can be planned here, but live iOS runs require a macOS host "
    "with Xcode and Appium XCUITest (WebDriverAgent)."
)
IOS_MACOS_NOTE = (
    "macOS host detected: live iOS runs require Xcode (xcrun, xcodebuild), "
    "Appium with the XCUITest driver, and WebDriverAgent code signing. "
    "WebDriverAgent starts on demand when a session opens on a per-UDID port (8200-8999)."
)

BUILTIN_IOS_SYSTEM_APPS: frozenset[str] = frozenset({
    "com.apple.mobilesafari",
    "com.apple.Maps",
    "com.apple.Preferences",
    "com.apple.MobileSMS",
    "com.apple.mobilecal",
    "com.apple.MobileAddressBook",
    "com.apple.reminders",
})

SIMULATOR_UNSUPPORTED_IOS_APP_IDS: frozenset[str] = frozenset({
    "ios_app_store",
    "ios_whatsapp",
    "ios_telegram",
})

REASON_CODES: tuple[str, ...] = (
    "ios_host_not_macos",
    "ios_xcrun_missing",
    "ios_xcodebuild_missing",
    "ios_appium_unreachable",
    "ios_appium_not_ready",
    "ios_xcuitest_missing",
    "ios_python_unhealthy",
    "ios_device_offline",
    "ios_device_origin_unverified",
    "ios_device_ambiguous",
    "ios_action_unsupported",
    "ios_consent_required",
    "ios_signing_unconfigured",
)

_REMEDIATION_BY_CODE: dict[str, str] = {
    "ios_host_not_macos": "Run live iOS scenarios on a macOS host with Xcode and Appium XCUITest.",
    "ios_xcrun_missing": "Install Xcode Command Line Tools on the macOS host so xcrun is on PATH.",
    "ios_xcodebuild_missing": "Install Xcode and select it with xcode-select so xcodebuild is on PATH.",
    "ios_appium_unreachable": "Start the Appium server at the configured URL and re-run readiness checks.",
    "ios_appium_not_ready": "Inspect Appium server status/logs until /status reports ready=true.",
    "ios_xcuitest_missing": "Install the Appium XCUITest driver on the macOS host (appium driver install xcuitest).",
    "ios_python_unhealthy": "Repair or switch to a healthy managed Python virtual environment for Canvas.",
    "ios_device_offline": "Connect, unlock, and trust the physical iPhone on the macOS host, then re-run discovery.",
    "ios_device_origin_unverified": "Verify the physical iPhone through macOS iOS discovery before dispatch.",
    "ios_device_ambiguous": "Reconcile the ambiguous iOS device identity in Phones before execution.",
    "ios_action_unsupported": "Choose a supported iOS app/action compatible with the target device.",
    "ios_consent_required": "Record operator consent / test-device confirmation before dispatch.",
    "ios_signing_unconfigured": "Configure Apple Development signing for WebDriverAgent before physical cold start.",
    "ios_run_state_not_idle": "Wait for the device run state to return to idle or clear the hold before dispatch.",
}


def host_ios_executable(platform_name: str | None = None) -> bool:
    """Return True only when executing on a Darwin (macOS) host."""
    raw = sys.platform if platform_name is None else str(platform_name)
    return raw.strip().lower() == "darwin"


def derive_wda_ports(udid: str) -> tuple[int, int]:
    """Derive per-UDID (wda_port, mjpeg_port) matching pumapy==7.1.0 IOSPumaDriver."""
    raw = str(udid or "").strip()
    if not raw:
        raise ValueError("UDID is required to derive per-device WDA ports.")
    offset = zlib.crc32(raw.encode("utf-8")) % WDA_PORT_SPAN
    return (WDA_PORT_BASE + offset, MJPEG_PORT_BASE + offset)


def is_builtin_ios_app(app_def: dict[str, Any] | None = None, *, bundle_id: str = "") -> bool:
    """Return True for built-in Apple system apps that need no ADB scan, persona, or account."""
    candidate = str(bundle_id or (app_def or {}).get("package") or "").strip()
    return candidate in BUILTIN_IOS_SYSTEM_APPS


def resolve_appium_url(appium_url: str = "") -> str:
    """Resolve the configured Appium base URL (explicit arg > PUMA_APPIUM_URL > default)."""
    raw = str(appium_url or os.environ.get("PUMA_APPIUM_URL") or DEFAULT_APPIUM_URL).strip().rstrip("/")
    parsed = urlsplit(raw)
    if not parsed.scheme or not parsed.netloc:
        return DEFAULT_APPIUM_URL
    return raw


def _parse_xcuitest_status(xcuitest_status: Any) -> str:
    if xcuitest_status is None:
        return "not_checked"
    if isinstance(xcuitest_status, bool):
        return "installed" if xcuitest_status else "missing"
    if isinstance(xcuitest_status, dict):
        if xcuitest_status.get("installed") is True:
            return "installed"
        if xcuitest_status.get("installed") is False:
            return "missing"
        raw = str(xcuitest_status.get("status") or "").strip().lower()
    else:
        raw = str(xcuitest_status).strip().lower()
    if raw in {"installed", "passed", "ready", "ok"}:
        return "installed"
    if raw in {"missing", "absent", "failed", "not_installed"}:
        return "missing"
    if raw in {"not_checked", "not_tested", "unknown", ""}:
        return "unknown"
    return "unknown"


def _find_action_def(app_def: dict[str, Any], action_id: str) -> dict[str, Any] | None:
    target = str(action_id or "").strip()
    if not target:
        return None
    for act in app_def.get("actions") or []:
        if isinstance(act, dict) and str(act.get("id") or "") == target:
            return act
        if isinstance(act, str) and act == target:
            return {"id": act}
    return None


def evaluate_ios_readiness(
    *,
    host_platform: str | None = None,
    appium_url: str = "",
    appium_status: dict[str, Any] | None = None,
    device: dict[str, Any] | None = None,
    app_def: dict[str, Any] | None = None,
    action_id: str = "",
    require_consent: bool = False,
    consent_recorded: bool = False,
    run_state: str = "idle",
    xcrun_path: str | None = None,
    xcodebuild_path: str | None = None,
    active_python_ok: bool = True,
    xcuitest_status: Any = None,
    allow_simulator: bool = False,
    signing_configured: bool | None = None,
    require_signing: bool = False,
    device_ambiguous: bool = False,
) -> dict[str, Any]:
    """Evaluate all six orthogonal iOS readiness dimensions without probing devices.

    Never converts ``unknown`` into ``passed`` and never requires a pre-running
    WebDriverAgent port before a session opens.
    """
    norm_host = (sys.platform if host_platform is None else str(host_platform)).strip().lower()
    is_macos = host_ios_executable(norm_host)
    resolved_appium_url = resolve_appium_url(appium_url)

    blockers: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []

    def add_blocker(code: str, dimension: str, message: str) -> None:
        blockers.append({"code": code, "dimension": dimension, "message": message})

    def add_warning(code: str, dimension: str, message: str) -> None:
        warnings.append({"code": code, "dimension": dimension, "message": message})

    # 1. catalogue_support
    builtin_app = is_builtin_ios_app(app_def)
    app_platform = str((app_def or {}).get("platform") or "").strip().lower()
    app_id = str((app_def or {}).get("id") or "").strip()
    bundle_id = str((app_def or {}).get("package") or "").strip()
    act_name = str(action_id or "").strip()

    if app_def is None:
        dim_catalogue: dict[str, Any] = {
            "status": "unknown",
            "app_id": "",
            "bundle_id": "",
            "action_id": act_name,
            "builtin_system_app": False,
            "supported": None,
            "note": "No app definition supplied; catalogue support was not verified.",
        }
    elif app_platform != "ios":
        msg = f"Application '{app_id or bundle_id or 'unknown'}' targets platform '{app_platform or 'unknown'}', not iOS."
        add_blocker("ios_action_unsupported", "catalogue_support", msg)
        dim_catalogue = {
            "status": "blocked",
            "app_id": app_id,
            "bundle_id": bundle_id,
            "action_id": act_name,
            "builtin_system_app": builtin_app,
            "supported": False,
            "note": msg,
        }
    elif act_name and _find_action_def(app_def, act_name) is None:
        msg = f"Action '{act_name}' is not present in the iOS catalogue for '{app_id or bundle_id}'."
        add_blocker("ios_action_unsupported", "catalogue_support", msg)
        dim_catalogue = {
            "status": "blocked",
            "app_id": app_id,
            "bundle_id": bundle_id,
            "action_id": act_name,
            "builtin_system_app": builtin_app,
            "supported": False,
            "note": msg,
        }
    else:
        dim_catalogue = {
            "status": "passed",
            "app_id": app_id,
            "bundle_id": bundle_id,
            "action_id": act_name,
            "builtin_system_app": builtin_app,
            "supported": True,
            "note": "Built-in iOS system app." if builtin_app else "iOS catalogue entry present.",
        }

    # 2. physical_presence
    wda_ports: dict[str, Any] | None = None
    if device is None:
        add_blocker("ios_device_offline", "physical_presence", "No iOS device is assigned or connected.")
        dim_presence: dict[str, Any] = {
            "status": "offline",
            "connected": False,
            "state": "missing",
            "platform": "",
            "device_origin": "",
            "origin_provenance": "",
            "is_simulator": False,
            "origin_verified": False,
            "ambiguous": bool(device_ambiguous),
            "wda_ports": None,
        }
    else:
        dev_platform = str(device.get("platform") or "").strip().lower()
        dev_state = str(device.get("state") or "").strip().lower()
        origin_prov = str(device.get("origin_provenance") or "").strip().lower()
        dev_origin = str(device.get("device_origin") or "").strip().lower()
        form_factor = str(device.get("form_factor") or "").strip().lower()
        is_sim = bool(
            device.get("is_simulator")
            or form_factor == "simulator"
            or dev_origin == "simulator"
        )
        is_ambiguous = bool(
            device_ambiguous
            or device.get("reconciliation_pending")
            or device.get("ambiguous")
            or device.get("identity_ambiguous")
        )
        udid = str(device.get("udid") or device.get("serial") or "").strip()
        if udid and udid.casefold() not in {"unknown", "none"}:
            wda_port, mjpeg_port = derive_wda_ports(udid)
            wda_ports = {
                "wda_port": wda_port,
                "mjpeg_port": mjpeg_port,
                "on_demand": True,
                "wda_range": f"{WDA_PORT_BASE}-{WDA_PORT_BASE + WDA_PORT_SPAN - 1}",
                "mjpeg_range": f"{MJPEG_PORT_BASE}-{MJPEG_PORT_BASE + WDA_PORT_SPAN - 1}",
            }

        presence_blocked = False
        origin_verified = False
        if is_ambiguous:
            presence_blocked = True
            add_blocker(
                "ios_device_ambiguous",
                "physical_presence",
                "Selected iOS device has an unresolved identity ambiguity. Reconcile before execution.",
            )
        if dev_platform != "ios":
            presence_blocked = True
            add_blocker(
                "ios_device_origin_unverified",
                "physical_presence",
                f"Assigned device platform is '{dev_platform or 'unknown'}', not 'ios'.",
            )
        elif is_sim and not allow_simulator:
            presence_blocked = True
            add_blocker(
                "ios_device_origin_unverified",
                "physical_presence",
                "Simulator devices are not eligible for physical iOS dispatch unless explicitly allowed.",
            )
        elif is_sim and allow_simulator:
            origin_verified = origin_prov in {"ios_discovery", "simctl_discovery"} or dev_origin == "simulator"
            if not origin_verified:
                presence_blocked = True
                add_blocker(
                    "ios_device_origin_unverified",
                    "physical_presence",
                    "Simulator origin provenance is not verified.",
                )
        else:
            origin_verified = dev_origin == "physical" and origin_prov == "ios_discovery"
            if not origin_verified:
                presence_blocked = True
                add_blocker(
                    "ios_device_origin_unverified",
                    "physical_presence",
                    (
                        "iOS device origin is not verified as physical via macOS iOS discovery "
                        f"(device_origin={dev_origin or 'unknown'}, origin_provenance={origin_prov or 'unknown'})."
                    ),
                )
        if dev_state != "device":
            add_blocker(
                "ios_device_offline",
                "physical_presence",
                f"Selected iOS device is not online (state={dev_state or 'offline'}).",
            )
            presence_status = "blocked" if presence_blocked else "offline"
        elif presence_blocked:
            presence_status = "blocked"
        else:
            presence_status = "passed"

        dim_presence = {
            "status": presence_status,
            "connected": dev_state == "device",
            "state": dev_state or "offline",
            "platform": dev_platform,
            "device_origin": dev_origin,
            "origin_provenance": origin_prov,
            "is_simulator": is_sim,
            "origin_verified": origin_verified,
            "ambiguous": is_ambiguous,
            "wda_ports": wda_ports,
        }

    # 3. host_prerequisites
    xcrun_ok = bool(str(xcrun_path or "").strip())
    xcodebuild_ok = bool(str(xcodebuild_path or "").strip())
    xcuitest_state = _parse_xcuitest_status(xcuitest_status)
    appium_state = "unknown"
    signing_state = (
        "configured" if signing_configured is True else
        "unconfigured" if signing_configured is False else
        "not_checked"
    )
    host_blockers_start = len(blockers)

    if not is_macos:
        add_blocker("ios_host_not_macos", "host_prerequisites", IOS_HOST_MESSAGE)
        host_status = "blocked"
    else:
        if not active_python_ok:
            add_blocker(
                "ios_python_unhealthy",
                "host_prerequisites",
                "The active managed Python interpreter for Canvas is unhealthy (unrelated PATH Pythons are ignored).",
            )
        if not xcrun_ok:
            add_blocker(
                "ios_xcrun_missing",
                "host_prerequisites",
                "Required macOS tool 'xcrun' was not found on PATH.",
            )
        if not xcodebuild_ok:
            add_blocker(
                "ios_xcodebuild_missing",
                "host_prerequisites",
                "Required macOS tool 'xcodebuild' was not found on PATH (install Xcode and run xcode-select).",
            )
        if appium_status is None:
            appium_state = "unknown"
        elif isinstance(appium_status, dict):
            if appium_status.get("reachable") is False:
                appium_state = "unreachable"
                add_blocker(
                    "ios_appium_unreachable",
                    "host_prerequisites",
                    f"Appium status endpoint is not reachable at {resolved_appium_url}/status.",
                )
            elif appium_status.get("ready") is not True:
                appium_state = "not_ready"
                add_blocker(
                    "ios_appium_not_ready",
                    "host_prerequisites",
                    f"Appium responded at {resolved_appium_url}/status but is not ready for a session.",
                )
            else:
                appium_state = "ready"
        else:
            appium_state = "unknown"

        if xcuitest_state == "missing":
            add_blocker(
                "ios_xcuitest_missing",
                "host_prerequisites",
                "Appium XCUITest driver is not installed on the macOS host.",
            )

        if signing_configured is False or (require_signing and signing_configured is not True):
            sign_msg = (
                "WebDriverAgent code signing is not configured or verified; "
                "physical iPhone cold start requires an Apple Development signing identity."
            )
            if require_signing:
                add_blocker("ios_signing_unconfigured", "host_prerequisites", sign_msg)
            else:
                add_warning("ios_signing_unconfigured", "host_prerequisites", sign_msg)

        if len(blockers) > host_blockers_start:
            host_status = "blocked"
        elif appium_state == "unknown":
            host_status = "unknown"
        else:
            host_status = "passed"

    dim_host: dict[str, Any] = {
        "status": host_status,
        "host_os": norm_host,
        "is_macos": is_macos,
        "xcrun_present": xcrun_ok if is_macos else False,
        "xcodebuild_present": xcodebuild_ok if is_macos else False,
        "active_python_ok": bool(active_python_ok),
        "ignores_unrelated_path_python": True,
        "appium_url": resolved_appium_url,
        "appium_state": appium_state,
        "xcuitest_status": xcuitest_state,
        "signing_status": signing_state,
        "wda_mode": "on_demand",
        "wda_prelisten_required": False,
        "wda_port_range": f"{WDA_PORT_BASE}-{WDA_PORT_BASE + WDA_PORT_SPAN - 1}",
        "note": IOS_MACOS_NOTE if is_macos else IOS_HOST_MESSAGE,
    }

    # 4. action_support
    dev_is_sim = bool(dim_presence["is_simulator"])
    if app_def is None:
        dim_action: dict[str, Any] = {
            "status": "unknown",
            "action_id": act_name,
            "builtin_system_app": False,
            "requires_adb_package_scan": False,
            "requires_persona": False,
            "requires_account": False,
            "version_check_timing": "session_open",
            "supported_on_target": None,
        }
    else:
        requires_persona = False if builtin_app else bool(app_def.get("requires_persona", False))
        requires_account = False if builtin_app else bool(app_def.get("requires_account", False))
        action_blocked = dim_catalogue["status"] == "blocked"
        if not action_blocked and dev_is_sim and app_id in SIMULATOR_UNSUPPORTED_IOS_APP_IDS:
            action_blocked = True
            add_blocker(
                "ios_action_unsupported",
                "action_support",
                f"'{app_def.get('name') or app_id}' is not supported on iOS simulators.",
            )
        dim_action = {
            "status": "blocked" if action_blocked else "passed",
            "action_id": act_name,
            "builtin_system_app": builtin_app,
            "requires_adb_package_scan": False,
            "requires_persona": requires_persona,
            "requires_account": requires_account,
            "version_check_timing": "session_open",
            "supported_on_target": not action_blocked,
        }

    # 5. operator_consent
    if require_consent:
        if consent_recorded:
            consent_status = "passed"
        else:
            consent_status = "blocked"
            add_blocker(
                "ios_consent_required",
                "operator_consent",
                "Operator consent / scoped approval must be recorded before iOS dispatch.",
            )
    else:
        consent_status = "passed" if consent_recorded else "not_required"
    dim_consent: dict[str, Any] = {
        "status": consent_status,
        "required": bool(require_consent),
        "recorded": bool(consent_recorded),
    }

    # 6. run_state
    norm_run_state = str(run_state or "idle").strip().lower() or "idle"
    if norm_run_state == "idle":
        run_status = "passed"
    else:
        run_status = "blocked"
        add_blocker(
            "ios_run_state_not_idle",
            "run_state",
            f"iOS device run state is '{norm_run_state}' (must be 'idle' before dispatch).",
        )
    dim_run_state: dict[str, Any] = {
        "status": run_status,
        "state": norm_run_state,
        "idle": norm_run_state == "idle",
    }

    blocking_codes = list(dict.fromkeys(b["code"] for b in blockers))
    ready_for_dispatch = bool(
        not blockers
        and dim_catalogue["status"] == "passed"
        and dim_presence["status"] == "passed"
        and dim_host["status"] == "passed"
        and dim_action["status"] == "passed"
        and dim_consent["status"] in {"passed", "not_required"}
        and dim_run_state["status"] == "passed"
    )
    remediation = ""
    if blocking_codes:
        remediation = _REMEDIATION_BY_CODE.get(blocking_codes[0], "")
    elif not ready_for_dispatch:
        remediation = "Complete unknown readiness checks before dispatching to physical hardware."

    dimensions = {
        "catalogue_support": dim_catalogue,
        "physical_presence": dim_presence,
        "host_prerequisites": dim_host,
        "action_support": dim_action,
        "operator_consent": dim_consent,
        "run_state": dim_run_state,
    }
    return {
        **dimensions,
        "dimensions": dimensions,
        "ready_for_dispatch": ready_for_dispatch,
        "blocking_codes": blocking_codes,
        "warnings": warnings,
        "blockers": blockers,
        "host_os": norm_host,
        "appium_url": resolved_appium_url,
        "wda_ports": wda_ports,
        "remediation": remediation,
    }
