"""Read-only workstation diagnostics and standalone PUMA Doctor CLI.

Pure Python 3.12 standard library imports at module top level only so
``python -m puma_canvas.doctor --full --json`` executes even when Canvas cannot
launch or ``pumapy`` is missing or broken.

No physical ADB commands are dispatched and no Appium driver session is opened.
"""
from __future__ import annotations

import argparse
import ast
from datetime import datetime, timezone
from importlib import metadata, util as importlib_util
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
from typing import Any
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

DOCTOR_SCHEMA_VERSION = "canvas.doctor/2"
DOMAINS: tuple[str, ...] = ("host", "python", "android", "ios", "canvas")
SEVERITIES: tuple[str, ...] = ("info", "warning", "error", "critical")
STATUSES: tuple[str, ...] = (
    "passed",
    "warning",
    "failed",
    "blocked",
    "not_applicable",
    "unknown",
    "not_tested",
)
VALID_PLATFORM_FILTERS: tuple[str, ...] = ("all", "android", "ios")

_STATUS_RANK: dict[str, int] = {
    "failed": 6,
    "blocked": 5,
    "unknown": 4,
    "not_tested": 3,
    "warning": 2,
    "passed": 1,
    "not_applicable": 0,
}

_NON_PASSING_BLOCKING_STATUSES: frozenset[str] = frozenset({
    "failed",
    "blocked",
    "unknown",
    "not_tested",
})

_CORE_DEPS: tuple[str, ...] = ("lxml", "openpyxl", "XlsxWriter")
_REQUIRED_CANVAS_ASSETS: tuple[str, ...] = (
    "VERSION",
    "pyproject.toml",
    "docs/puma_app_capabilities.json",
    "integration.schema.json",
    "ui/canvas.html",
)
_REQUIRED_JOURNAL_TABLES: tuple[str, ...] = (
    "journal_entries",
    "journal_entry_time_index",
    "journal_relationships",
    "journal_workspace_state",
)
_DEFAULT_APPIUM_URL = "http://127.0.0.1:4723"
_DEFAULT_PORTS: tuple[tuple[int, str], ...] = (
    (8765, "Canvas HTTP (default)"),
    (4723, "Appium server"),
)
_DISK_FAIL_BYTES = 512 * 1024 * 1024
_DISK_WARN_BYTES = 2 * 1024 * 1024 * 1024

_PILLAR_CHECKS: dict[str, tuple[str, ...]] = {
    "application_available": (
        "HOST-OS",
        "HOST-ARCH",
        "HOST-FS-WRITE",
        "HOST-LOOPBACK",
        "CANVAS-ASSETS",
        "CANVAS-ADAPTER",
        "CANVAS-SCHEMA",
        "CANVAS-OUTPUTS",
    ),
    "runtime_ready": (
        "PY-INTERPRETER",
        "PY-VENV",
        "PY-PIP",
        "PY-ENSUREPIP",
        "PY-MAC-VER",
        "PY-PACKAGING-TAGS",
        "PY-TRUSTSTORE",
        "PY-TLS",
        "PY-DEPS",
        "PY-PUMA-IMPORT",
        "PY-PUMA-VERSION",
        "HOST-DISK",
        "HOST-PERMS",
        "HOST-PORTS",
    ),
    "node_readiness": (
        "HOST-LOOPBACK",
        "HOST-PORTS",
        "HOST-FS-WRITE",
        "CANVAS-NODE",
        "CANVAS-JOURNAL",
        "AND-DRIVER",
        "IOS-APPIUM",
        "IOS-XCUITEST",
    ),
    "device_detection": (
        "AND-ADB",
        "AND-SDK",
        "AND-AUTH",
        "AND-OS",
        "IOS-XCODE",
        "IOS-DEV-DIR",
        "IOS-XCRUN",
        "IOS-SIMCTL",
        "IOS-PAIRING",
        "IOS-DEV-MODE",
    ),
    "mission_compatibility": (
        "PY-PUMA-IMPORT",
        "PY-PUMA-VERSION",
        "CANVAS-ADAPTER",
        "AND-ADB",
        "AND-DRIVER",
        "AND-AUTH",
        "AND-OS",
        "IOS-PUMA-IOS-IMPORT",
        "IOS-SIGNING",
        "IOS-WDA-BUILD",
        "IOS-WDA-HEALTH",
    ),
}

_PILLAR_LABELS: dict[str, str] = {
    "application_available": "Canvas application availability",
    "runtime_ready": "Python and host runtime readiness",
    "node_readiness": "Local and remote execution node readiness",
    "device_detection": "Device transport and tooling detection",
    "mission_compatibility": "End-to-end mission compatibility",
}

_REPO_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Legacy diagnose() API (100% backward compatible)
# ---------------------------------------------------------------------------


def _resolve_appium_url(
    appium_url: str | None = None,
    env_map: dict[str, str] | None = None,
) -> tuple[str, str, int]:
    """Resolve configured Appium base URL into (safe_base_url, host, port)."""
    raw = (
        str(appium_url).strip()
        if appium_url is not None and str(appium_url).strip()
        else str((env_map if env_map is not None else os.environ).get("PUMA_APPIUM_URL") or "").strip()
        or _DEFAULT_APPIUM_URL
    )
    raw = raw.rstrip("/")
    parsed = urlsplit(raw)
    scheme = parsed.scheme if parsed.scheme in {"http", "https"} else "http"
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port if parsed.port is not None else (443 if scheme == "https" else 80)
    path = parsed.path.rstrip("/")
    host_fmt = f"[{host}]" if ":" in host and not host.startswith("[") else host
    safe_base = f"{scheme}://{host_fmt}:{port}{path}"
    return safe_base, host, port


def _local_appium(appium_url: str | None = None) -> dict[str, str]:
    safe_base, _host, _port = _resolve_appium_url(appium_url)
    url = f"{safe_base}/status"

    # No ambient proxies or off-loopback redirects.
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self, *args: Any, **kwargs: Any) -> None:
            return None

    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(Request(url), timeout=0.35) as response:
            payload = json.loads(response.read(32768))
        ready = payload.get("value", {}).get("ready")
        return {"status": "ready" if ready is True else "not_ready", "session": "not_opened"}
    except (ValueError, OSError, AttributeError):
        return {"status": "not_reachable", "session": "not_opened"}


def recorded_locale_status(locale: str | None = None) -> dict[str, str]:
    if locale is None:
        return {"status": "not_checked", "reason": "No device was contacted"}
    if not isinstance(locale, str) or not re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*", locale):
        return {"status": "unknown", "source": "supplied_locale_record"}
    return {
        "status": "english" if re.split(r"[-_]", locale)[0].lower() == "en" else "non_english",
        "locale": locale,
        "source": "supplied_locale_record",
    }


def catalogue_status(root: Path) -> dict[str, str]:
    from native_catalogue import REGISTER, build_register

    register = root / REGISTER
    if not register.is_file():
        return {
            "status": "missing",
            "next_step": "Prepare the pinned PUMA source and generated catalogue for this installation.",
        }
    try:
        matches = json.loads(register.read_text(encoding="utf-8-sig")) == build_register(root)
    except (ValueError, OSError):
        matches = False
    return {
        "status": "verified" if matches else "different_or_unreadable",
        "next_step": "" if matches else "Keep this profile unchanged and review the pinned installation inputs.",
    }


def diagnose(*, recorded_locale: str | None = None, research_root: Path | str | None = None) -> dict[str, Any]:
    """Legacy read-only diagnostic summary retained for backward compatibility."""
    sdk = os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME")
    adb_from_sdk = (
        Path(sdk) / "platform-tools" / ("adb.exe" if sys.platform == "win32" else "adb")
        if sdk
        else None
    )
    adb = shutil.which("adb") or (str(adb_from_sdk) if adb_from_sdk and adb_from_sdk.is_file() else None)
    try:
        puma = metadata.version("pumapy")
    except metadata.PackageNotFoundError:
        puma = None
    tools = ("tesseract", "ffmpeg", *(("xcodebuild", "xcrun") if sys.platform == "darwin" else ()))
    return {
        "python": {
            "version": sys.version.split()[0],
            "status": "supported" if sys.version_info >= (3, 12) else "unsupported",
        },
        "pumapy": {
            "version": puma,
            "status": "matches" if puma == "7.1.0" else "differs" if puma else "missing",
        },
        "puma_catalogue": (
            catalogue_status(Path(research_root))
            if research_root is not None
            else {"status": "not_checked", "next_step": ""}
        ),
        "adb": {"status": "present" if adb else "missing"},
        "android_sdk": {"status": "present" if sdk and Path(sdk).is_dir() else "missing"},
        "appium": _local_appium(),
        "device_locale": recorded_locale_status(recorded_locale),
        "optional_tools": {n: ("present" if shutil.which(n) else "missing") for n in tools},
        "physical_transport_qualified": False,
    }


# ---------------------------------------------------------------------------
# Full Doctor v2 helpers (canvas.doctor/2)
# ---------------------------------------------------------------------------


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _make_check(
    check_id: str,
    domain: str,
    *,
    severity: str,
    status: str,
    observed: Any,
    expected: str,
    evidence: str,
    explanation: str,
    remediation: str,
    automation_eligible: bool = False,
    blocking: bool = False,
    remediation_id: str = "",
) -> dict[str, Any]:
    if domain not in DOMAINS:
        raise ValueError(f"Unknown domain {domain!r} for check {check_id}.")
    if severity not in SEVERITIES:
        raise ValueError(f"Unknown severity {severity!r} for check {check_id}.")
    if status not in STATUSES:
        raise ValueError(f"Unknown status {status!r} for check {check_id}.")
    return {
        "id": check_id,
        "domain": domain,
        "severity": severity,
        "status": status,
        "observed": observed,
        "expected": expected,
        "evidence": evidence,
        "explanation": explanation,
        "remediation": remediation,
        "automation_eligible": bool(automation_eligible),
        "blocking": bool(blocking),
        "remediation_id": str(remediation_id or ""),
    }


def _safe_run(cmd: list[str], timeout_s: float = 3.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
        return int(proc.returncode), proc.stdout or "", proc.stderr or ""
    except FileNotFoundError:
        return 127, "", f"Executable not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"Timed out after {timeout_s}s"
    except OSError as exc:
        return 126, "", str(exc)


def _normalize_host_os(raw: str | None) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    low = text.lower()
    if low in {"darwin", "macos", "mac", "osx"}:
        return "Darwin"
    if low in {"windows", "win32", "win"}:
        return "Windows"
    if low in {"linux", "posix"}:
        return "Linux"
    return text


def _probe_packaging_tags_stdlib() -> tuple[bool, list[str], str]:
    """Probe wheel compatibility tags via packaging.tags, falling back to pip's vendored copy."""
    try:
        from packaging import tags as pkg_tags  # type: ignore[import-not-found]

        return True, [str(t) for t in list(pkg_tags.sys_tags())[:8]], "packaging.tags"
    except Exception:
        pass
    try:
        from pip._vendor.packaging import tags as vendor_tags  # type: ignore[import-not-found]

        return True, [str(t) for t in list(vendor_tags.sys_tags())[:8]], "pip._vendor.packaging.tags"
    except Exception:
        return False, [], ""


def _probe_python_platform_metadata(probes: dict[str, Any]) -> dict[str, Any]:
    injected = probes.get("python_metadata")
    if isinstance(injected, dict):
        return dict(injected)
    try:
        import importlib

        rm_mod = importlib.import_module("puma_canvas.runtime_manager")
        fn = getattr(rm_mod, "probe_python_platform_metadata", None)
        if callable(fn):
            result = fn()
            if isinstance(result, dict):
                interp = result.get("interpreter") if isinstance(result.get("interpreter"), dict) else {}
                raw_mv = result.get("mac_ver")
                if isinstance(raw_mv, dict):
                    mv_str = str(raw_mv.get("release") or "")
                elif isinstance(raw_mv, (list, tuple)):
                    mv_str = str(raw_mv[0] if raw_mv else "")
                else:
                    mv_str = str(raw_mv or "")
                pkg_probe = result.get("packaging_probe") if isinstance(result.get("packaging_probe"), dict) else {}
                ts_probe = result.get("truststore_probe") if isinstance(result.get("truststore_probe"), dict) else {}
                ep_probe = result.get("ensurepip") if isinstance(result.get("ensurepip"), dict) else {}
                out = dict(result)
                out["source"] = "runtime_manager"
                out.setdefault("python_version", str(interp.get("version") or sys.version.split()[0]))
                out["mac_ver"] = mv_str
                if pkg_probe:
                    pkg_status = str(pkg_probe.get("status") or "").lower()
                    sample_tags = [str(t) for t in (pkg_probe.get("sample_tags") or [])[:8]]
                    pkg_ok = pkg_status in {"ok", "available"}
                    out.setdefault("packaging_available", pkg_ok)
                    out.setdefault("packaging_tags_sample", sample_tags)
                    if pkg_ok and sample_tags:
                        out.setdefault("packaging_tags_source", "runtime_manager")
                    elif pkg_status != "error":
                        fb_ok, fb_tags, fb_src = _probe_packaging_tags_stdlib()
                        if fb_ok and fb_tags:
                            out["packaging_available"] = True
                            out["packaging_tags_sample"] = fb_tags
                            out["packaging_tags_source"] = fb_src
                else:
                    fb_ok, fb_tags, fb_src = _probe_packaging_tags_stdlib()
                    out.setdefault("packaging_available", fb_ok)
                    out.setdefault("packaging_tags_sample", fb_tags)
                    if fb_src:
                        out.setdefault("packaging_tags_source", fb_src)
                if ts_probe:
                    out.setdefault(
                        "truststore_available",
                        ts_probe.get("status") in {"ok", "present", "present_non_darwin", "available"},
                    )
                if ep_probe:
                    out.setdefault(
                        "ensurepip_ok",
                        bool(ep_probe.get("available", ep_probe.get("importable", False))),
                    )
                    out.setdefault(
                        "ensurepip_error",
                        str(ep_probe.get("failure_detail") or ep_probe.get("error") or ""),
                    )
                out.setdefault("in_venv", sys.prefix != getattr(sys, "base_prefix", sys.prefix))
                return out
    except Exception:
        pass

    sys_platform = str(probes.get("sys_platform") or sys.platform)
    mac_ver_tuple = platform.mac_ver()
    mac_ver_str = str(mac_ver_tuple[0] or "")
    packaging_available, tags, tag_source = _probe_packaging_tags_stdlib()
    return {
        "source": "doctor_stdlib_fallback",
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "sys_platform": sys_platform,
        "mac_ver": mac_ver_str,
        "packaging_available": packaging_available,
        "packaging_tags_sample": tags,
        "packaging_tags_source": tag_source,
        "in_venv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
    }


def _nearest_existing_dir(path: Path) -> Path | None:
    candidate = path.resolve()
    while True:
        if candidate.is_dir():
            return candidate
        if candidate.parent == candidate:
            return None
        candidate = candidate.parent


def _probe_dir_writable(target: Path) -> tuple[bool, bool, str]:
    """Return (target_exists, writable, detail) without leaving files behind."""
    exists = target.is_dir()
    probe_dir = target if exists else _nearest_existing_dir(target)
    if probe_dir is None:
        return exists, False, "No existing parent directory found."
    try:
        with tempfile.NamedTemporaryFile(
            prefix=".puma-doctor-probe-",
            dir=str(probe_dir),
            delete=True,
        ) as handle:
            handle.write(b"ok")
            handle.flush()
        return exists, True, (
            "Directory accepted temporary write probe."
            if exists
            else f"Target directory absent; parent {probe_dir} accepted temporary write probe."
        )
    except OSError as exc:
        return exists, False, f"Write probe failed on {probe_dir}: {exc.__class__.__name__}: {exc}"


def _probe_loopback_bind(port: int = 0) -> tuple[bool, str]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        bound_port = sock.getsockname()[1]
        return True, f"Bound ephemeral loopback socket on 127.0.0.1:{bound_port}."
    except OSError as exc:
        return False, f"Loopback bind failed: {exc.__class__.__name__}: {exc}"
    finally:
        sock.close()


def _probe_port_listening(port: int, host: str = "127.0.0.1") -> str:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.settimeout(0.25)
    try:
        result = sock.connect_ex((host, port))
        return "in_use" if result == 0 else "free"
    except OSError:
        return "unknown"
    finally:
        sock.close()


def _is_ios_sim_runtime(runtime: Any) -> bool:
    """Return True only for available iOS simulator runtimes (excludes watchOS/tvOS/visionOS)."""
    if not isinstance(runtime, dict):
        return False
    if runtime.get("isAvailable") is False:
        return False
    plat = str(runtime.get("platform") or "").strip().lower()
    if plat:
        return plat == "ios"
    ident = str(runtime.get("identifier") or "")
    name = str(runtime.get("name") or "")
    combined = f"{ident} {name}".lower()
    if any(tok in combined for tok in ("watchos", "tvos", "visionos", "xros")):
        return False
    return "ios" in combined


def _derived_wda_port_pair(probes: dict[str, Any]) -> tuple[int, int] | None:
    raw_udid = str(probes.get("ios_udid") or probes.get("device_udid") or "").strip()
    if not raw_udid:
        return None
    try:
        from puma_canvas.ios_readiness import derive_wda_ports

        return derive_wda_ports(raw_udid)
    except Exception:
        return None


def _parse_version_tuple(raw: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", raw or "")
    return tuple(int(n) for n in nums[:3])


def _read_expected_schema_version(repo_root: Path) -> int | None:
    mig_path = repo_root / "migrations.py"
    if not mig_path.is_file():
        return None
    try:
        tree = ast.parse(mig_path.read_text(encoding="utf-8-sig"))
    except (OSError, SyntaxError, ValueError):
        return None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SCHEMA_VERSION":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, int):
                        return node.value.value
    return None


def _build_host_checks(
    probes: dict[str, Any],
    env_map: dict[str, str],
    data_dir: Path | None,
    *,
    appium_url: str = _DEFAULT_APPIUM_URL,
) -> list[dict[str, Any]]:
    host_os = str(probes.get("os_name") or platform.system())
    os_release = str(probes.get("os_release") or platform.release())
    arch = str(probes.get("arch") or platform.machine())
    checks: list[dict[str, Any]] = []

    # HOST-OS
    supported_os = host_os in {"Windows", "Darwin", "Linux"}
    checks.append(
        _make_check(
            "HOST-OS",
            "host",
            severity="info" if supported_os else "critical",
            status="passed" if supported_os else "failed",
            observed=f"{host_os} {os_release}".strip(),
            expected="Windows, Darwin, or Linux",
            evidence=f"platform.system()={host_os}",
            explanation=(
                "Host operating system is recognised by PUMA Canvas."
                if supported_os
                else "Host operating system is not in the supported set."
            ),
            remediation="" if supported_os else "Run PUMA Canvas on Windows, macOS, or Linux.",
            blocking=True,
        )
    )

    # HOST-ARCH
    arch_norm = arch.lower()
    known_arch = arch_norm in {"amd64", "x86_64", "arm64", "aarch64"}
    checks.append(
        _make_check(
            "HOST-ARCH",
            "host",
            severity="info" if known_arch else "warning",
            status="passed" if known_arch else "unknown",
            observed=arch or "unknown",
            expected="AMD64, x86_64, arm64, or aarch64",
            evidence=f"platform.machine()={arch}",
            explanation=(
                "CPU architecture matches documented wheel and binary targets."
                if known_arch
                else "CPU architecture could not be matched to documented targets."
            ),
            remediation="" if known_arch else "Confirm Python wheel and tool availability for this architecture.",
            blocking=True,
        )
    )

    # HOST-DISK
    disk_target = _nearest_existing_dir(data_dir) if data_dir is not None else _REPO_ROOT
    if "disk_free_bytes" in probes and probes["disk_free_bytes"] is not None:
        disk_free = int(probes["disk_free_bytes"])
        disk_err = ""
    else:
        try:
            usage = shutil.disk_usage(str(disk_target or _REPO_ROOT))
            disk_free = int(usage.free)
            disk_err = ""
        except OSError as exc:
            disk_free = -1
            disk_err = str(exc)
    if disk_free < 0:
        disk_status, disk_sev = "unknown", "warning"
        disk_obs: Any = "unreadable"
        disk_exp_text = f"Disk usage query failed: {disk_err}"
        disk_rem = "Confirm disk path permissions and available storage."
    elif disk_free < _DISK_FAIL_BYTES:
        disk_status, disk_sev = "failed", "critical"
        disk_obs = disk_free
        disk_exp_text = "Free disk space is below the 512 MiB operational floor."
        disk_rem = "Free disk space before running Canvas or storing Journal outputs."
    elif disk_free < _DISK_WARN_BYTES:
        disk_status, disk_sev = "warning", "warning"
        disk_obs = disk_free
        disk_exp_text = "Free disk space is below the recommended 2 GiB headroom."
        disk_rem = "Free additional storage before extended captures."
    else:
        disk_status, disk_sev = "passed", "info"
        disk_obs = disk_free
        disk_exp_text = "Sufficient free disk space is available."
        disk_rem = ""
    checks.append(
        _make_check(
            "HOST-DISK",
            "host",
            severity=disk_sev,
            status=disk_status,
            observed=disk_obs,
            expected="At least 2 GiB free (512 MiB hard floor)",
            evidence=f"target={disk_target}; free_bytes={disk_free}",
            explanation=disk_exp_text,
            remediation=disk_rem,
            blocking=True,
        )
    )

    # HOST-PERMS
    if "data_dir_writable" in probes:
        perms_ok = bool(probes["data_dir_writable"])
        perms_mode = str(probes.get("data_dir_mode") or "probed")
        perms_detail = f"Injected permissions probe returned writable={perms_ok}."
    else:
        perm_target = _nearest_existing_dir(data_dir) if data_dir is not None else _REPO_ROOT
        if perm_target is None:
            perms_ok = False
            perms_mode = "unknown"
            perms_detail = "No existing directory available for permissions inspection."
        else:
            perms_ok = os.access(perm_target, os.R_OK | os.W_OK)
            try:
                perms_mode = oct(perm_target.stat().st_mode & 0o777)
            except OSError:
                perms_mode = "unknown"
            perms_detail = f"os.access(R|W)={perms_ok}; mode={perms_mode}"
    checks.append(
        _make_check(
            "HOST-PERMS",
            "host",
            severity="info" if perms_ok else "error",
            status="passed" if perms_ok else "failed",
            observed=f"writable={perms_ok}, mode={perms_mode}",
            expected="Read and write access on target workspace or data directory",
            evidence=perms_detail,
            explanation=(
                "Current user can read and write the inspected directory."
                if perms_ok
                else "Current user lacks read or write permission on the inspected directory."
            ),
            remediation="" if perms_ok else "Select a writable user-owned data directory.",
            blocking=True,
        )
    )

    # HOST-PATH
    path_entries = (
        list(probes["path_entries"])
        if "path_entries" in probes and probes["path_entries"] is not None
        else [p for p in env_map.get("PATH", "").split(os.pathsep) if p]
    )
    has_path = len(path_entries) > 0
    checks.append(
        _make_check(
            "HOST-PATH",
            "host",
            severity="info" if has_path else "warning",
            status="passed" if has_path else "warning",
            observed=f"{len(path_entries)} PATH entries",
            expected="Non-empty PATH containing required CLI executables",
            evidence=f"entry_count={len(path_entries)}",
            explanation=(
                "PATH is populated for executable lookup."
                if has_path
                else "PATH is empty; tool discovery will fail."
            ),
            remediation="" if has_path else "Restore PATH to include system and SDK binary directories.",
            blocking=False,
        )
    )

    # HOST-PORTS
    safe_appium_url, appium_host, appium_port = _resolve_appium_url(appium_url, env_map)
    wda_pair = _derived_wda_port_pair(probes)
    ports_to_check: list[tuple[int, str, str]] = [
        (8765, "127.0.0.1", "Canvas HTTP (default)"),
        (appium_port, appium_host, f"Appium server ({appium_host}:{appium_port})"),
    ]
    injected_ports = probes.get("port_states")
    optional_wda_ports: list[int] = []
    if isinstance(injected_ports, dict):
        if 8100 in injected_ports or "8100" in injected_ports:
            optional_wda_ports.append(8100)
        if wda_pair is not None and (wda_pair[0] in injected_ports or str(wda_pair[0]) in injected_ports):
            optional_wda_ports.append(wda_pair[0])
    for wp in optional_wda_ports:
        if all(existing_p != wp for existing_p, _h, _l in ports_to_check):
            ports_to_check.append((wp, "127.0.0.1", f"WebDriverAgent on-demand ({wp})"))

    port_states: dict[int, str] = {}
    port_roles: dict[int, str] = {}
    conflicts: list[int] = []
    unknown_ports: list[int] = []
    wda_port_set = set(optional_wda_ports)
    if wda_pair is not None:
        wda_port_set.add(wda_pair[0])
    for port, host, _label in ports_to_check:
        if isinstance(injected_ports, dict) and (port in injected_ports or str(port) in injected_ports):
            state = str(injected_ports.get(port, injected_ports.get(str(port)))).lower()
        else:
            state = _probe_port_listening(port, host)
        port_states[port] = state
        if state == "conflict":
            conflicts.append(port)
            port_roles[port] = "port_conflict"
        elif state == "unknown":
            unknown_ports.append(port)
            port_roles[port] = "unknown"
        elif port in wda_port_set and port != appium_port and port != 8765:
            port_roles[port] = "on_demand_wda_idle" if state == "free" else "on_demand_wda_active"
        elif state == "in_use":
            port_roles[port] = "listener_in_use"
        else:
            port_roles[port] = "free"

    appium_probe_hint = str(
        probes.get("appium_status") or probes.get("ios_appium_status") or ""
    ).strip().lower()
    if port_states.get(appium_port) == "in_use" and appium_probe_hint in {"ready", "not_ready"}:
        port_roles[appium_port] = "expected_appium_listener"

    unexpected_in_use = [
        p for p, st in port_states.items()
        if st == "in_use" and port_roles.get(p) not in {"expected_appium_listener", "on_demand_wda_active"}
    ]
    wda_note = (
        f"on-demand per-UDID WDA port={wda_pair[0]} (mjpeg={wda_pair[1]}, range 8200-8999; pre-listen not required)"
        if wda_pair is not None
        else "on-demand per-UDID WDA ports use 8200-8999 (mjpeg 9200-9999); pre-listen not required"
    )
    if conflicts:
        port_status, port_sev, port_blocking = "failed", "error", True
        port_expl = f"Port conflict detected on: {conflicts}. {wda_note}."
        port_rem = "Stop the conflicting process or configure an alternate loopback port."
    elif unknown_ports:
        port_status, port_sev, port_blocking = "unknown", "warning", False
        port_expl = f"Could not determine listener state for port(s): {unknown_ports}."
        port_rem = "Check local firewall or socket restrictions."
    elif unexpected_in_use:
        port_status, port_sev, port_blocking = "warning", "warning", False
        port_expl = f"Loopback port(s) already listening: {unexpected_in_use}. Confirm expected ownership. {wda_note}."
        port_rem = f"Confirm listeners belong to expected Canvas or Appium ({safe_appium_url}) services."
    elif port_roles.get(appium_port) == "expected_appium_listener":
        port_status, port_sev, port_blocking = "passed", "info", False
        port_expl = f"Expected Appium listener active on {appium_host}:{appium_port}. {wda_note}."
        port_rem = ""
    else:
        port_status, port_sev, port_blocking = "passed", "info", True
        port_expl = f"Configured Canvas (8765) and Appium ({appium_port}) ports are free. {wda_note}."
        port_rem = ""
    checks.append(
        _make_check(
            "HOST-PORTS",
            "host",
            severity=port_sev,
            status=port_status,
            observed=port_states,
            expected=f"No conflicting listeners on Canvas (8765) or configured Appium ({appium_host}:{appium_port}); WDA ports (8200-8999) are on-demand",
            evidence="; ".join(
                f"{p}={s} ({port_roles.get(p, s)})" for p, s in sorted(port_states.items())
            ) + f"; {wda_note}",
            explanation=port_expl,
            remediation=port_rem,
            blocking=port_blocking,
        )
    )

    # HOST-ENV
    sys_ver_compat = env_map.get("SYSTEM_VERSION_COMPAT", "").strip()
    unsafe_env_flags: list[str] = []
    if sys_ver_compat == "1":
        unsafe_env_flags.append("SYSTEM_VERSION_COMPAT=1")
    if env_map.get("PYTHONHTTPSVERIFY", "").strip() == "0":
        unsafe_env_flags.append("PYTHONHTTPSVERIFY=0")
    if unsafe_env_flags:
        env_status, env_sev, env_blocking = "warning", "warning", False
        env_expl = f"Potentially unsafe environment override(s) detected: {', '.join(unsafe_env_flags)}."
        env_rem = "Unset legacy version-compatibility or TLS-weakening environment variables."
    else:
        env_status, env_sev, env_blocking = "passed", "info", False
        env_expl = "No SYSTEM_VERSION_COMPAT or TLS-disabling environment overrides detected."
        env_rem = ""
    observed_env_keys = sorted(
        k
        for k in (
            "ANDROID_SDK_ROOT",
            "ANDROID_HOME",
            "PUMA_RESEARCH_ROOT",
            "PUMA_WORKBENCH_DATA",
            "PUMA_MAP_OFFLINE",
            "SYSTEM_VERSION_COMPAT",
            "PYTHONHTTPSVERIFY",
            "PIP_NO_INDEX",
        )
        if env_map.get(k)
    )
    checks.append(
        _make_check(
            "HOST-ENV",
            "host",
            severity=env_sev,
            status=env_status,
            observed={"set_keys": observed_env_keys, "flags": unsafe_env_flags},
            expected="No unsafe compatibility or TLS-disabling environment variables",
            evidence=f"flags={unsafe_env_flags or 'none'}",
            explanation=env_expl,
            remediation=env_rem,
            blocking=env_blocking,
        )
    )

    # HOST-FS-WRITE
    if "fs_write_ok" in probes:
        write_ok = bool(probes["fs_write_ok"])
        write_detail = str(probes.get("fs_write_error") or f"Injected write probe={write_ok}.")
        data_exists = data_dir.is_dir() if data_dir is not None else False
    else:
        target = data_dir if data_dir is not None else _REPO_ROOT
        data_exists, write_ok, write_detail = _probe_dir_writable(target)
    checks.append(
        _make_check(
            "HOST-FS-WRITE",
            "host",
            severity="info" if write_ok else "critical",
            status="passed" if write_ok else "failed",
            observed={"writable": write_ok, "data_dir_exists": data_exists},
            expected="Writable target directory (or writable parent when not yet created)",
            evidence=write_detail,
            explanation=(
                "Temporary file write probe succeeded without leaving files behind."
                if write_ok
                else "Filesystem rejected temporary file creation."
            ),
            remediation="" if write_ok else "Create or select a writable Canvas data directory.",
            automation_eligible=not write_ok,
            blocking=True,
            remediation_id="create_data_dirs" if not write_ok else "",
        )
    )

    # HOST-LOOPBACK
    if "loopback_ok" in probes:
        lb_ok = bool(probes["loopback_ok"])
        lb_detail = f"Injected loopback probe={lb_ok}."
    else:
        lb_ok, lb_detail = _probe_loopback_bind(0)
    checks.append(
        _make_check(
            "HOST-LOOPBACK",
            "host",
            severity="info" if lb_ok else "critical",
            status="passed" if lb_ok else "failed",
            observed=lb_ok,
            expected="Local TCP socket bind on 127.0.0.1 succeeds",
            evidence=lb_detail,
            explanation=(
                "Loopback networking is available for Canvas HTTP and local nodes."
                if lb_ok
                else "Loopback socket bind failed; local Canvas server cannot listen."
            ),
            remediation="" if lb_ok else "Inspect local firewall, sandbox, or TCP stack policies.",
            blocking=True,
        )
    )

    return checks


def _build_python_checks(
    probes: dict[str, Any],
    py_meta: dict[str, Any],
    host_os: str,
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    is_darwin = host_os == "Darwin"

    # PY-INTERPRETER
    py_ver = str(probes.get("python_version") or py_meta.get("python_version") or sys.version.split()[0])
    if "python_version_info" in probes and probes["python_version_info"] is not None:
        py_info = tuple(int(x) for x in probes["python_version_info"])
    else:
        py_info = _parse_version_tuple(py_ver) or tuple(sys.version_info[:3])
    py_ok = py_info >= (3, 12)
    checks.append(
        _make_check(
            "PY-INTERPRETER",
            "python",
            severity="info" if py_ok else "critical",
            status="passed" if py_ok else "failed",
            observed=py_ver,
            expected="Python >= 3.12",
            evidence=f"parsed_version={py_info}; metadata_source={py_meta.get('source', 'unknown')}",
            explanation=(
                "Python interpreter meets the 3.12 minimum version requirement."
                if py_ok
                else "Python interpreter is older than the required 3.12 release."
            ),
            remediation="" if py_ok else "Install Python 3.12 or newer in an isolated environment.",
            blocking=True,
        )
    )

    # PY-VENV
    if "in_venv" in probes:
        in_venv = bool(probes["in_venv"])
    else:
        in_venv = bool(py_meta.get("in_venv", sys.prefix != getattr(sys, "base_prefix", sys.prefix)))
    checks.append(
        _make_check(
            "PY-VENV",
            "python",
            severity="info" if in_venv else "warning",
            status="passed" if in_venv else "warning",
            observed=in_venv,
            expected="Isolated virtual environment active",
            evidence=f"in_venv={in_venv}",
            explanation=(
                "Running inside an isolated virtual environment."
                if in_venv
                else "Running outside a virtual environment; isolate Canvas packages before installing."
            ),
            remediation="" if in_venv else "Create and activate a dedicated .venv before installing dependencies.",
            automation_eligible=False,
            blocking=False,
            remediation_id="" if in_venv else ("guidance_macos_python_probe" if is_darwin else ""),
        )
    )

    # PY-PIP
    if "pip_ok" in probes:
        pip_ok = bool(probes["pip_ok"])
        pip_ver = str(probes.get("pip_version") or ("available" if pip_ok else "missing"))
    else:
        try:
            pip_ver = metadata.version("pip")
            pip_ok = True
        except metadata.PackageNotFoundError:
            pip_ver = "missing"
            pip_ok = False
    checks.append(
        _make_check(
            "PY-PIP",
            "python",
            severity="info" if pip_ok else "warning",
            status="passed" if pip_ok else "warning",
            observed=pip_ver,
            expected="pip package installer available inside the environment",
            evidence=f"pip_ok={pip_ok}; version={pip_ver}",
            explanation=(
                "pip metadata is available in the current interpreter."
                if pip_ok
                else "pip is not installed in the current interpreter."
            ),
            remediation="" if pip_ok else "Bootstrap pip inside the isolated .venv using ensurepip.",
            blocking=False,
        )
    )

    # PY-ENSUREPIP
    if "ensurepip_ok" in probes:
        ensurepip_ok = bool(probes["ensurepip_ok"])
        ensurepip_err = str(probes.get("ensurepip_error") or "")
    elif "ensurepip_ok" in py_meta:
        ensurepip_ok = bool(py_meta["ensurepip_ok"])
        ensurepip_err = str(py_meta.get("ensurepip_error") or "")
    else:
        spec = importlib_util.find_spec("ensurepip")
        ensurepip_ok = spec is not None
        ensurepip_err = "" if ensurepip_ok else "ensurepip module not found."
    checks.append(
        _make_check(
            "PY-ENSUREPIP",
            "python",
            severity="info" if ensurepip_ok else "error",
            status="passed" if ensurepip_ok else "failed",
            observed=ensurepip_ok,
            expected="stdlib ensurepip available for virtual environment creation",
            evidence=ensurepip_err or "importlib.util.find_spec('ensurepip') found",
            explanation=(
                "Standard library ensurepip is present."
                if ensurepip_ok
                else "Standard library ensurepip is unavailable or failing; venv bootstrap cannot run cleanly."
            ),
            remediation=(
                ""
                if ensurepip_ok
                else "Use a Python 3.12 distribution built with ensurepip support."
            ),
            automation_eligible=False,
            blocking=bool(is_darwin or ("ensurepip_ok" in probes and not ensurepip_ok)),
            remediation_id="" if ensurepip_ok else ("guidance_macos_python_probe" if is_darwin else ""),
        )
    )

    # PY-MAC-VER
    if not is_darwin:
        checks.append(
            _make_check(
                "PY-MAC-VER",
                "python",
                severity="info",
                status="not_applicable",
                observed=f"host_os={host_os}",
                expected="Valid non-empty platform.mac_ver() on macOS",
                evidence=f"Skipped because host OS is {host_os}.",
                explanation="macOS version reporting applies only on Darwin hosts.",
                remediation="",
                blocking=False,
            )
        )
    else:
        raw_mac_ver = probes["mac_ver"] if "mac_ver" in probes else py_meta.get("mac_ver", "")
        if isinstance(raw_mac_ver, (list, tuple)):
            mac_ver_str = str(raw_mac_ver[0] if raw_mac_ver else "").strip()
        else:
            mac_ver_str = str(raw_mac_ver or "").strip()
        mac_ok = bool(mac_ver_str) and not mac_ver_str.startswith("10.16")
        if not mac_ver_str:
            mac_status, mac_sev = "failed", "critical"
            mac_expl = "platform.mac_ver() returned an empty version string."
        elif mac_ver_str.startswith("10.16"):
            mac_status, mac_sev = "warning", "warning"
            mac_expl = "platform.mac_ver() reported legacy compatibility version 10.16."
        else:
            mac_status, mac_sev = "passed", "info"
            mac_expl = "platform.mac_ver() reported a valid macOS version."
        checks.append(
            _make_check(
                "PY-MAC-VER",
                "python",
                severity=mac_sev,
                status=mac_status,
                observed=mac_ver_str or "<empty>",
                expected="Non-empty macOS version (not compatibility shim 10.16)",
                evidence=f"mac_ver={mac_ver_str!r}; source={py_meta.get('source', 'unknown')}",
                explanation=mac_expl,
                remediation=(
                    ""
                    if mac_ok
                    else "Inspect macOS Python build with guidance_macos_python_probe; do not set SYSTEM_VERSION_COMPAT."
                ),
                blocking=True,
                remediation_id="" if mac_ok else "guidance_macos_python_probe",
            )
        )

    # PY-PACKAGING-TAGS
    tag_source = "injected"
    if "packaging_tags" in probes:
        tags_raw = probes.get("packaging_tags")
        tags = [str(t) for t in tags_raw] if isinstance(tags_raw, (list, tuple)) else []
        pkg_avail = bool(probes.get("packaging_available", bool(tags)))
    else:
        tags = [str(t) for t in (py_meta.get("packaging_tags_sample") or [])]
        pkg_avail = bool(py_meta.get("packaging_available", False))
        tag_source = str(py_meta.get("packaging_tags_source") or "")
    if not pkg_avail:
        tag_status, tag_sev, tag_blocking = ("unknown" if is_darwin else "not_tested"), "warning", is_darwin
        tag_expl = "The packaging module is not installed; wheel compatibility tags were not inspected."
        tag_rem = "Install packaging inside an isolated .venv to inspect wheel tags."
    elif not tags:
        tag_status, tag_sev, tag_blocking = "failed", "error", True
        tag_expl = "No wheel compatibility tags were returned by packaging.tags."
        tag_rem = "Inspect interpreter build and platform metadata using guidance_macos_python_probe."
    elif is_darwin and all("macosx_10_" in t for t in tags[:3]):
        tag_status, tag_sev, tag_blocking = "warning", "warning", False
        tag_expl = "Leading macOS wheel tags advertise macosx_10_* compatibility."
        tag_rem = "Confirm the interpreter is a modern macOS build without compatibility overrides."
    else:
        tag_status, tag_sev, tag_blocking = "passed", "info", False
        tag_expl = "Wheel compatibility tags are populated."
        tag_rem = ""
    tag_evidence = f"packaging_available={pkg_avail}; sample_count={len(tags)}"
    if tag_source:
        tag_evidence = f"{tag_evidence}; source={tag_source}"
    checks.append(
        _make_check(
            "PY-PACKAGING-TAGS",
            "python",
            severity=tag_sev,
            status=tag_status,
            observed=tags[:5],
            expected="Non-empty packaging.tags sample matching the host platform",
            evidence=tag_evidence,
            explanation=tag_expl,
            remediation=tag_rem,
            blocking=tag_blocking,
            remediation_id="" if tag_status == "passed" else ("guidance_macos_python_probe" if is_darwin else ""),
        )
    )

    # PY-TRUSTSTORE
    if "truststore_available" in probes:
        ts_ok = bool(probes["truststore_available"])
        ts_ver = str(probes.get("truststore_version") or ("available" if ts_ok else "missing"))
    else:
        try:
            ts_ver = metadata.version("truststore")
            ts_ok = True
        except metadata.PackageNotFoundError:
            if "truststore_available" in py_meta:
                ts_ok = bool(py_meta["truststore_available"])
                ts_ver = "available" if ts_ok else "missing"
            else:
                ts_ver = "missing"
                ts_ok = False
    checks.append(
        _make_check(
            "PY-TRUSTSTORE",
            "python",
            severity="info" if ts_ok else "warning",
            status="passed" if ts_ok else "warning",
            observed=ts_ver,
            expected="System truststore integration available (optional recommended)",
            evidence=f"truststore_available={ts_ok}; version={ts_ver}",
            explanation=(
                "truststore package is installed for OS certificate verification."
                if ts_ok
                else "truststore package is not installed; Python relies on default CA bundle."
            ),
            remediation="" if ts_ok else "Keep TLS verification enabled; install truststore if required by institutional proxies.",
            blocking=False,
        )
    )

    # PY-TLS
    if "tls_ok" in probes:
        tls_ok = bool(probes["tls_ok"])
        tls_err = str(probes.get("tls_error") or "")
        openssl_ver = str(probes.get("openssl_version") or ssl.OPENSSL_VERSION)
    else:
        openssl_ver = ssl.OPENSSL_VERSION
        try:
            ctx = ssl.create_default_context()
            tls_ok = bool(ctx.verify_mode == ssl.CERT_REQUIRED)
            tls_err = "" if tls_ok else "Default SSLContext does not enforce CERT_REQUIRED."
        except Exception as exc:
            tls_ok = False
            tls_err = f"{exc.__class__.__name__}: {exc}"
    checks.append(
        _make_check(
            "PY-TLS",
            "python",
            severity="info" if tls_ok else "critical",
            status="passed" if tls_ok else "failed",
            observed={"tls_ok": tls_ok, "openssl": openssl_ver},
            expected="Strict TLS verification (CERT_REQUIRED) available",
            evidence=tls_err or f"openssl={openssl_ver}; verify_mode=CERT_REQUIRED",
            explanation=(
                "Default TLS context enforces certificate verification."
                if tls_ok
                else "Default TLS context failed or weakened certificate verification."
            ),
            remediation="" if tls_ok else "Restore system CA certificates and remove TLS-disabling overrides.",
            blocking=True,
        )
    )

    # PY-DEPS
    dep_versions: dict[str, str | None] = {}
    injected_deps = probes.get("deps")
    for pkg in _CORE_DEPS:
        if isinstance(injected_deps, dict) and pkg in injected_deps:
            dep_versions[pkg] = injected_deps[pkg]
        else:
            try:
                dep_versions[pkg] = metadata.version(pkg)
            except metadata.PackageNotFoundError:
                dep_versions[pkg] = None
    missing_deps = [pkg for pkg, ver in dep_versions.items() if not ver]
    checks.append(
        _make_check(
            "PY-DEPS",
            "python",
            severity="info" if not missing_deps else "error",
            status="passed" if not missing_deps else "failed",
            observed=dep_versions,
            expected=f"Core dependencies installed: {', '.join(_CORE_DEPS)}",
            evidence=f"missing={missing_deps}",
            explanation=(
                "All core Python runtime dependencies are installed."
                if not missing_deps
                else f"Missing core Python dependency package(s): {', '.join(missing_deps)}."
            ),
            remediation="" if not missing_deps else "Install locked Canvas dependencies inside the isolated .venv.",
            blocking=True,
        )
    )

    # PY-PUMA-IMPORT
    if "puma_import_ok" in probes:
        puma_imp_ok = bool(probes["puma_import_ok"])
        puma_imp_err = str(probes.get("puma_import_error") or "")
    else:
        try:
            spec = importlib_util.find_spec("puma")
            puma_imp_ok = spec is not None
            puma_imp_err = "" if puma_imp_ok else "Package 'puma' not found on sys.path."
        except (ImportError, ValueError, ModuleNotFoundError) as exc:
            puma_imp_ok = False
            puma_imp_err = f"{exc.__class__.__name__}: {exc}"
    checks.append(
        _make_check(
            "PY-PUMA-IMPORT",
            "python",
            severity="info" if puma_imp_ok else "error",
            status="passed" if puma_imp_ok else "failed",
            observed=puma_imp_ok,
            expected="Upstream NFI PUMA module 'puma' resolvable in Python environment",
            evidence=puma_imp_err or "importlib.util.find_spec('puma') succeeded",
            explanation=(
                "The upstream puma module is discoverable in this environment."
                if puma_imp_ok
                else "The upstream puma module is not installed or importable in this environment."
            ),
            remediation="" if puma_imp_ok else "Install pinned pumapy==7.1.0 inside the Canvas virtual environment.",
            blocking=True,
        )
    )

    # PY-PUMA-VERSION
    if "puma_version" in probes:
        puma_ver = probes.get("puma_version")
    else:
        try:
            puma_ver = metadata.version("pumapy")
        except metadata.PackageNotFoundError:
            puma_ver = None
    if puma_ver == "7.1.0":
        pv_status, pv_sev = "passed", "info"
        pv_expl = "Installed pumapy matches the pinned 7.1.0 release."
        pv_rem = ""
    elif puma_ver:
        pv_status, pv_sev = "failed", "error"
        pv_expl = f"Installed pumapy version {puma_ver} differs from pinned 7.1.0."
        pv_rem = "Align pumapy to 7.1.0 to match the verified compatibility register."
    else:
        pv_status, pv_sev = "failed", "error"
        pv_expl = "pumapy package metadata is missing."
        pv_rem = "Install pumapy==7.1.0 inside the Canvas virtual environment."
    checks.append(
        _make_check(
            "PY-PUMA-VERSION",
            "python",
            severity=pv_sev,
            status=pv_status,
            observed=puma_ver or "missing",
            expected="pumapy==7.1.0",
            evidence=f"metadata.version('pumapy')={puma_ver!r}",
            explanation=pv_expl,
            remediation=pv_rem,
            blocking=True,
        )
    )

    return checks


def _build_android_checks(
    probes: dict[str, Any],
    env_map: dict[str, str],
    sys_platform: str,
    platform_filter: str,
    *,
    appium_url: str = _DEFAULT_APPIUM_URL,
) -> list[dict[str, Any]]:
    safe_appium_url, appium_host, appium_port = _resolve_appium_url(appium_url, env_map)
    checks: list[dict[str, Any]] = []
    if platform_filter == "ios":
        for cid, exp in (
            ("AND-ADB", "ADB binary discoverable on host"),
            ("AND-SDK", "Android SDK directory configured"),
            ("AND-DRIVER", "Appium UiAutomator2 driver reachable"),
            ("AND-AUTH", "Physical handset ADB authorisation verified"),
            ("AND-OS", "Physical handset Android OS version verified"),
        ):
            checks.append(
                _make_check(
                    cid,
                    "android",
                    severity="info",
                    status="not_applicable",
                    observed="skipped",
                    expected=exp,
                    evidence="Skipped due to platform_filter='ios'.",
                    explanation="Android checks are excluded when platform_filter is 'ios'.",
                    remediation="",
                    blocking=False,
                )
            )
        return checks

    # Resolve SDK path first for ADB fallback lookup, but emit AND-ADB before AND-SDK.
    if "android_sdk_path" in probes:
        sdk = probes.get("android_sdk_path")
        sdk_exists = bool(probes.get("android_sdk_exists", bool(sdk)))
    else:
        sdk = env_map.get("ANDROID_SDK_ROOT") or env_map.get("ANDROID_HOME") or None
        sdk_exists = bool(sdk and Path(sdk).is_dir())

    # AND-ADB
    if "adb_path" in probes:
        adb_path = probes.get("adb_path")
        adb_ver = str(probes.get("adb_version") or ("present" if adb_path else "missing"))
    else:
        adb_from_sdk = (
            Path(sdk) / "platform-tools" / ("adb.exe" if sys_platform == "win32" else "adb")
            if sdk
            else None
        )
        adb_path = shutil.which("adb") or (
            str(adb_from_sdk) if adb_from_sdk and adb_from_sdk.is_file() else None
        )
        adb_ver = "present" if adb_path else "missing"
    checks.append(
        _make_check(
            "AND-ADB",
            "android",
            severity="info" if adb_path else "error",
            status="passed" if adb_path else "failed",
            observed=adb_path or "missing",
            expected="adb executable present on PATH or under ANDROID_SDK_ROOT/platform-tools",
            evidence=f"adb_found={bool(adb_path)}; version={adb_ver}",
            explanation=(
                "ADB executable is present (no handset command was executed)."
                if adb_path
                else "ADB executable was not found on PATH or inside ANDROID_SDK_ROOT."
            ),
            remediation="" if adb_path else "Install Android Platform-Tools and add platform-tools to PATH.",
            blocking=True,
        )
    )

    # AND-SDK
    checks.append(
        _make_check(
            "AND-SDK",
            "android",
            severity="info" if sdk_exists else "warning",
            status="passed" if sdk_exists else "warning",
            observed=sdk or "unset",
            expected="ANDROID_SDK_ROOT or ANDROID_HOME points to an existing directory",
            evidence=f"sdk_dir_exists={sdk_exists}",
            explanation=(
                "Android SDK root directory exists."
                if sdk_exists
                else "Android SDK root environment variable is unset or missing on disk."
            ),
            remediation="" if sdk_exists else "Set ANDROID_SDK_ROOT to your Android SDK installation directory.",
            blocking=False,
        )
    )

    # AND-DRIVER (Appium UiAutomator2 loopback status; never opens session)
    if "appium_status" in probes:
        app_status = str(probes.get("appium_status") or "unknown").lower()
        uia2_ver = probes.get("uiautomator2_version")
    else:
        app_status = _local_appium(safe_appium_url)["status"]
        uia2_ver = None
    if app_status == "ready":
        drv_status, drv_sev = "passed", "info"
        drv_expl = f"Appium endpoint {safe_appium_url} reported ready (no session opened; phone readiness still requires device checks)."
        drv_rem = ""
    elif app_status == "not_ready":
        drv_status, drv_sev = "warning", "warning"
        drv_expl = f"Appium endpoint {safe_appium_url} responded but reported not ready."
        drv_rem = "Inspect Appium server logs and verify the UiAutomator2 driver installation."
    elif app_status == "not_reachable":
        drv_status, drv_sev = "not_tested", "warning"
        drv_expl = f"No Appium server responded at {appium_host}:{appium_port}; driver readiness was not tested."
        drv_rem = f"Start the Appium server at {safe_appium_url} with UiAutomator2 before executing Android runs."
    else:
        drv_status, drv_sev = "unknown", "warning"
        drv_expl = "Appium driver readiness could not be determined."
        drv_rem = "Verify Appium availability and driver list."
    checks.append(
        _make_check(
            "AND-DRIVER",
            "android",
            severity=drv_sev,
            status=drv_status,
            observed={"appium": app_status, "appium_url": safe_appium_url, "uiautomator2_version": uia2_ver or "not_queried"},
            expected=f"Appium server ready at {safe_appium_url} with UiAutomator2 driver",
            evidence=f"appium_url={safe_appium_url}; appium_status={app_status}; session=not_opened",
            explanation=drv_expl,
            remediation=drv_rem,
            blocking=False,
        )
    )

    # AND-AUTH (never runs destructive/mutating ADB against handsets!)
    raw_auth_status = str(probes.get("android_auth_status") or "not_tested").lower()
    if raw_auth_status not in STATUSES:
        raw_auth_status = "unknown"
    auth_detail = str(
        probes.get("android_auth_detail")
        or "No physical handset ADB probe was supplied or authorised."
    )
    checks.append(
        _make_check(
            "AND-AUTH",
            "android",
            severity="info" if raw_auth_status == "passed" else "warning",
            status=raw_auth_status,
            observed=raw_auth_status,
            expected="Physical Android handset USB debugging authorisation confirmed",
            evidence=auth_detail,
            explanation=(
                "Authorised handset probe confirmed ADB debugging authorisation."
                if raw_auth_status == "passed"
                else "Doctor never executes physical ADB commands automatically; authorisation remains untested."
            ),
            remediation="" if raw_auth_status == "passed" else "Run an explicitly authorised handset qualification check.",
            blocking=True,
        )
    )

    # AND-OS (never contacts handset without explicit probe)
    raw_os_status = str(probes.get("android_os_status") or "not_tested").lower()
    if raw_os_status not in STATUSES:
        raw_os_status = "unknown"
    android_os_ver = probes.get("android_os_version")
    checks.append(
        _make_check(
            "AND-OS",
            "android",
            severity="info" if raw_os_status == "passed" else "warning",
            status=raw_os_status,
            observed=android_os_ver or raw_os_status,
            expected="Target Android OS version verified against app compatibility matrix",
            evidence=(
                f"android_os_version={android_os_ver}"
                if android_os_ver
                else "No physical handset OS version probe was supplied."
            ),
            explanation=(
                "Android OS version verified via supplied probe."
                if raw_os_status == "passed"
                else "No handset was contacted; Android OS compatibility remains untested."
            ),
            remediation="" if raw_os_status == "passed" else "Record and verify the target device OS version before execution.",
            blocking=True,
        )
    )

    return checks


def _build_ios_checks(
    probes: dict[str, Any],
    host_os: str,
    platform_filter: str,
    *,
    appium_url: str = _DEFAULT_APPIUM_URL,
) -> list[dict[str, Any]]:
    safe_appium_url, appium_host, appium_port = _resolve_appium_url(appium_url)
    wda_pair = _derived_wda_port_pair(probes)
    checks: list[dict[str, Any]] = []
    is_darwin = host_os == "Darwin"
    ios_requested = platform_filter == "ios"

    if platform_filter == "android":
        for cid, exp in (
            ("IOS-XCODE", "Xcode installed on macOS"),
            ("IOS-DEV-DIR", "xcode-select developer directory configured"),
            ("IOS-XCRUN", "xcrun tool available on macOS"),
            ("IOS-APPIUM", "Appium server available for iOS"),
            ("IOS-XCUITEST", "Appium XCUITest driver installed"),
            ("IOS-PUMA-IOS-IMPORT", "puma.apps.ios importable"),
            ("IOS-SIMCTL", "xcrun simctl simulator runtimes available"),
            ("IOS-PAIRING", "Physical iOS device paired with macOS host"),
            ("IOS-DEV-MODE", "Developer Mode enabled on physical iOS device"),
            ("IOS-SIGNING", "Apple Development code-signing identity available"),
            ("IOS-WDA-BUILD", "WebDriverAgent builds cleanly"),
            ("IOS-WDA-HEALTH", "WebDriverAgent loopback health endpoint responds"),
        ):
            checks.append(
                _make_check(
                    cid,
                    "ios",
                    severity="info",
                    status="not_applicable",
                    observed="skipped",
                    expected=exp,
                    evidence="Skipped due to platform_filter='android'.",
                    explanation="iOS checks are excluded when platform_filter is 'android'.",
                    remediation="",
                    blocking=False,
                )
            )
        return checks

    def _na_non_darwin(cid: str, exp: str) -> dict[str, Any]:
        return _make_check(
            cid,
            "ios",
            severity="info",
            status="not_applicable",
            observed=f"host_os={host_os}",
            expected=exp,
            evidence=f"Requires Darwin (macOS); current host OS is {host_os}.",
            explanation="Darwin-only iOS tooling check is not applicable on this host OS.",
            remediation="Use a dedicated macOS node for iOS execution.",
            blocking=False,
        )

    # IOS-XCODE
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-XCODE", "Xcode installed on macOS"))
    else:
        if "xcode_ok" in probes:
            xcode_ok = bool(probes["xcode_ok"])
            xcode_ver = str(probes.get("xcode_version") or ("present" if xcode_ok else "missing"))
        else:
            rc, out, err = _safe_run(["xcodebuild", "-version"])
            xcode_ok = rc == 0
            xcode_ver = (out.strip().splitlines()[0][:120] if xcode_ok and out.strip() else (err or "missing")[:120])
        checks.append(
            _make_check(
                "IOS-XCODE",
                "ios",
                severity="info" if xcode_ok else "error",
                status="passed" if xcode_ok else "failed",
                observed=xcode_ver,
                expected="Xcode command-line tools report a valid version",
                evidence=f"xcode_ok={xcode_ok}; version={xcode_ver}",
                explanation="Xcode is installed and runnable." if xcode_ok else "Xcode is missing or not runnable.",
                remediation="" if xcode_ok else "Install Xcode from the Mac App Store and run xcodebuild -runFirstLaunch.",
                blocking=True,
                remediation_id="" if xcode_ok else "guidance_apple_signing",
            )
        )

    # IOS-DEV-DIR
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-DEV-DIR", "xcode-select developer directory configured"))
    else:
        if "developer_dir" in probes:
            dev_dir = probes.get("developer_dir")
            dev_ok = bool(dev_dir)
        else:
            rc, out, _ = _safe_run(["xcode-select", "-p"])
            dev_dir = out.strip() if rc == 0 else None
            dev_ok = bool(dev_dir)
        checks.append(
            _make_check(
                "IOS-DEV-DIR",
                "ios",
                severity="info" if dev_ok else "error",
                status="passed" if dev_ok else "failed",
                observed=dev_dir or "unset",
                expected="xcode-select -p points to an active Xcode Developer directory",
                evidence=f"developer_dir={dev_dir!r}",
                explanation="Active developer directory is configured." if dev_ok else "xcode-select developer directory is missing.",
                remediation="" if dev_ok else "Select an installed Xcode bundle with xcode-select.",
                blocking=True,
                remediation_id="" if dev_ok else "guidance_apple_signing",
            )
        )

    # IOS-XCRUN
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-XCRUN", "xcrun tool available on macOS"))
    else:
        if "xcrun_ok" in probes:
            xcrun_ok = bool(probes["xcrun_ok"])
            xcrun_ver = str(probes.get("xcrun_version") or ("present" if xcrun_ok else "missing"))
        else:
            rc, out, err = _safe_run(["xcrun", "--version"])
            xcrun_ok = rc == 0
            xcrun_ver = (out.strip().splitlines()[0][:120] if xcrun_ok and out.strip() else (err or "missing")[:120])
        checks.append(
            _make_check(
                "IOS-XCRUN",
                "ios",
                severity="info" if xcrun_ok else "error",
                status="passed" if xcrun_ok else "failed",
                observed=xcrun_ver,
                expected="xcrun executable available on macOS",
                evidence=f"xcrun_ok={xcrun_ok}",
                explanation="xcrun is available." if xcrun_ok else "xcrun is missing or failed to execute.",
                remediation="" if xcrun_ok else "Install Xcode Command Line Tools.",
                blocking=True,
                remediation_id="" if xcrun_ok else "guidance_apple_signing",
            )
        )

    # IOS-APPIUM
    if not is_darwin and not ios_requested:
        checks.append(
            _make_check(
                "IOS-APPIUM",
                "ios",
                severity="info",
                status="not_applicable",
                observed=f"host_os={host_os}",
                expected="Local Appium server reachable for XCUITest orchestration",
                evidence=f"Requires Darwin (macOS); current host OS is {host_os}.",
                explanation=f"macOS/XCUITest checks do not apply to non-Darwin host '{host_os}'.",
                remediation="Use a dedicated macOS node for iOS execution.",
                blocking=False,
            )
        )
    else:
        if "ios_appium_status" in probes:
            ios_app_st = str(probes.get("ios_appium_status") or "unknown").lower()
        elif "appium_status" in probes:
            ios_app_st = str(probes.get("appium_status") or "unknown").lower()
        else:
            ios_app_st = _local_appium(safe_appium_url)["status"]
        if ios_app_st == "ready":
            ia_status, ia_sev = "passed", "info"
            ia_expl = f"Appium server at {safe_appium_url} responded ready (no session opened; phone readiness still requires device checks)."
        elif ios_app_st == "not_reachable":
            ia_status, ia_sev = "not_tested", "warning"
            ia_expl = f"Appium server is not reachable at {appium_host}:{appium_port}."
        elif ios_app_st == "not_ready":
            ia_status, ia_sev = "warning", "warning"
            ia_expl = f"Appium server at {safe_appium_url} responded but is not ready."
        else:
            ia_status, ia_sev = "unknown", "warning"
            ia_expl = "Appium readiness could not be determined."
        checks.append(
            _make_check(
                "IOS-APPIUM",
                "ios",
                severity=ia_sev,
                status=ia_status,
                observed=ios_app_st,
                expected=f"Appium server reachable and ready at {safe_appium_url} for XCUITest orchestration",
                evidence=f"appium_url={safe_appium_url}; ios_appium_status={ios_app_st}; session=not_opened",
                explanation=ia_expl,
                remediation="" if ia_status == "passed" else f"Start Appium at {safe_appium_url} on the macOS execution node.",
                blocking=bool(is_darwin or ios_requested),
            )
        )

    # IOS-XCUITEST
    if not is_darwin and not ios_requested:
        checks.append(
            _make_check(
                "IOS-XCUITEST",
                "ios",
                severity="info",
                status="not_applicable",
                observed=f"host_os={host_os}",
                expected="Appium XCUITest driver installed on macOS node",
                evidence=f"Requires Darwin (macOS); current host OS is {host_os}.",
                explanation=f"macOS/XCUITest checks do not apply to non-Darwin host '{host_os}'.",
                remediation="Use a dedicated macOS node for iOS execution.",
                blocking=False,
            )
        )
    else:
        if "xcuitest_ok" in probes:
            xcui_ok = bool(probes["xcuitest_ok"])
            xcui_ver = str(probes.get("xcuitest_version") or ("installed" if xcui_ok else "missing"))
            xcui_status = "passed" if xcui_ok else "failed"
            xcui_expl = (
                "Appium XCUITest driver is installed."
                if xcui_ok
                else "Appium XCUITest driver is missing."
            )
        elif shutil.which("appium"):
            rc, out, _ = _safe_run(["appium", "driver", "list", "--installed", "--json"])
            if rc == 0 and "xcuitest" in (out or "").lower():
                xcui_ok = True
                xcui_ver = "installed"
                xcui_status = "passed"
                xcui_expl = "Appium XCUITest driver appeared in installed driver list."
            elif rc == 0:
                xcui_ok = False
                xcui_ver = "missing"
                xcui_status = "failed"
                xcui_expl = "Appium is installed but xcuitest driver is not listed."
            else:
                xcui_ok = False
                xcui_ver = "unknown"
                xcui_status = "unknown"
                xcui_expl = "Appium driver query failed."
        else:
            xcui_ok = False
            xcui_ver = "not_tested"
            xcui_status = "not_tested"
            xcui_expl = "Appium CLI is absent; XCUITest driver status was not tested."
        checks.append(
            _make_check(
                "IOS-XCUITEST",
                "ios",
                severity="info" if xcui_status == "passed" else ("error" if xcui_status == "failed" else "warning"),
                status=xcui_status,
                observed=xcui_ver,
                expected="Appium XCUITest driver installed on macOS node",
                evidence=f"xcuitest_ok={xcui_ok}; status={xcui_status}",
                explanation=xcui_expl,
                remediation="" if xcui_status == "passed" else "Install the Appium xcuitest driver on the macOS node.",
                blocking=bool(is_darwin or ios_requested),
            )
        )

    # IOS-PUMA-IOS-IMPORT
    if "puma_ios_import_ok" in probes:
        ios_imp_ok = bool(probes["puma_ios_import_ok"])
        ios_imp_err = str(probes.get("puma_ios_import_error") or "")
        ios_imp_status = "passed" if ios_imp_ok else "failed"
    else:
        try:
            base_spec = importlib_util.find_spec("puma")
            if base_spec is None:
                ios_imp_ok = False
                ios_imp_status = "blocked"
                ios_imp_err = "Dependency 'puma' is not installed in this environment."
            else:
                ios_spec = importlib_util.find_spec("puma.apps.ios")
                ios_imp_ok = ios_spec is not None
                ios_imp_status = "passed" if ios_imp_ok else "failed"
                ios_imp_err = "" if ios_imp_ok else "Subpackage 'puma.apps.ios' not found."
        except (ImportError, ValueError, ModuleNotFoundError) as exc:
            ios_imp_ok = False
            ios_imp_status = "failed"
            ios_imp_err = f"{exc.__class__.__name__}: {exc}"
    checks.append(
        _make_check(
            "IOS-PUMA-IOS-IMPORT",
            "ios",
            severity="info" if ios_imp_status == "passed" else "error",
            status=ios_imp_status,
            observed=ios_imp_ok,
            expected="puma.apps.ios package resolvable inside the Python runtime",
            evidence=ios_imp_err or "importlib.util.find_spec('puma.apps.ios') succeeded",
            explanation=(
                "puma.apps.ios is present in the Python runtime."
                if ios_imp_status == "passed"
                else "puma.apps.ios could not be resolved; iOS automation cannot run."
            ),
            remediation="" if ios_imp_status == "passed" else "Install pumapy==7.1.0 with iOS modules intact.",
            blocking=bool(is_darwin or ios_requested),
        )
    )

    # IOS-SIMCTL (informational only; simulators never block physical iPhone execution)
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-SIMCTL", "xcrun simctl iOS simulator runtimes available (optional for physical iPhones)"))
    else:
        sim_devices = probes.get("simctl_devices") if "simctl_devices" in probes else None
        raw_runtimes: list[Any] | None = None
        ios_runtimes: list[dict[str, Any]] | None = None
        non_ios_count = 0
        sim_err = str(probes.get("simctl_error") or "")
        if "simctl_ok" in probes:
            sim_ok_flag = bool(probes["simctl_ok"])
            if "simctl_runtimes" in probes and isinstance(probes.get("simctl_runtimes"), list):
                raw_runtimes = list(probes.get("simctl_runtimes") or [])
                ios_runtimes = [r for r in raw_runtimes if _is_ios_sim_runtime(r)]
                non_ios_count = sum(
                    1 for r in raw_runtimes
                    if isinstance(r, dict) and r.get("isAvailable") is not False and not _is_ios_sim_runtime(r)
                )
            if not sim_ok_flag:
                sim_status = "failed"
            elif ios_runtimes is not None and len(ios_runtimes) == 0:
                sim_status = "warning"
                if non_ios_count > 0:
                    sim_err = (
                        sim_err
                        or f"Found 0 iOS simulator runtimes ({non_ios_count} non-iOS runtime(s) excluded)."
                    )
                else:
                    sim_err = sim_err or "No simulator runtimes are installed."
            else:
                sim_status = "passed"
        elif "simctl_runtimes" in probes:
            raw_runtimes = list(probes.get("simctl_runtimes") or [])
            ios_runtimes = [r for r in raw_runtimes if _is_ios_sim_runtime(r)]
            non_ios_count = sum(
                1 for r in raw_runtimes
                if isinstance(r, dict) and r.get("isAvailable") is not False and not _is_ios_sim_runtime(r)
            )
            sim_status = "passed" if len(ios_runtimes) > 0 else "warning"
            if sim_status != "passed" and not sim_err:
                sim_err = (
                    f"Found 0 iOS simulator runtimes ({non_ios_count} non-iOS runtime(s) excluded)."
                    if non_ios_count > 0
                    else "No simulator runtimes are installed."
                )
        else:
            rc, out, err = _safe_run(["xcrun", "simctl", "list", "runtimes", "--json"])
            if rc == 0:
                try:
                    data = json.loads(out or "{}")
                    raw_runtimes = [r for r in (data.get("runtimes") or []) if isinstance(r, dict)]
                    ios_runtimes = [r for r in raw_runtimes if _is_ios_sim_runtime(r)]
                    non_ios_count = sum(
                        1 for r in raw_runtimes
                        if r.get("isAvailable") is not False and not _is_ios_sim_runtime(r)
                    )
                    sim_devices = None
                    sim_status = "passed" if len(ios_runtimes) > 0 else "warning"
                    if sim_status != "passed":
                        sim_err = (
                            f"Found 0 iOS simulator runtimes ({non_ios_count} non-iOS runtime(s) excluded)."
                            if non_ios_count > 0
                            else "No simulator runtimes are installed."
                        )
                except (ValueError, TypeError):
                    raw_runtimes = None
                    ios_runtimes = None
                    sim_devices = None
                    sim_status = "unknown"
                    sim_err = "Could not parse xcrun simctl JSON output."
            else:
                raw_runtimes = None
                ios_runtimes = None
                sim_devices = None
                sim_status = "failed"
                sim_err = (err or out).strip()[:160]
        if sim_status == "passed":
            sim_expl = "Available iOS simulator runtime(s) detected (non-blocking for physical iPhones)."
        elif sim_status == "warning" and non_ios_count > 0:
            sim_expl = (
                f"No iOS simulator runtimes found ({non_ios_count} non-iOS runtime(s) such as watchOS/tvOS/visionOS excluded); "
                "physical iPhone execution is unaffected."
            )
        elif sim_status == "warning":
            sim_expl = "No iOS simulator runtimes are installed; physical iPhone execution is unaffected."
        else:
            sim_expl = "Simulator runtime check did not pass; physical iPhone execution is unaffected."
        checks.append(
            _make_check(
                "IOS-SIMCTL",
                "ios",
                severity="info" if sim_status == "passed" else "warning",
                status=sim_status,
                observed={
                    "runtimes_count": len(ios_runtimes) if isinstance(ios_runtimes, list) else None,
                    "non_ios_runtimes_count": non_ios_count,
                    "total_runtimes_count": len(raw_runtimes) if isinstance(raw_runtimes, list) else None,
                    "devices_count": len(sim_devices) if isinstance(sim_devices, list) else None,
                },
                expected="Optional: at least one available iOS Simulator runtime (watchOS/tvOS/visionOS excluded; non-blocking for physical iPhones)",
                evidence=sim_err or "simctl iOS runtime query completed.",
                explanation=sim_expl,
                remediation="" if sim_status == "passed" else "Install an iOS Simulator runtime in Xcode only if simulator runs are needed.",
                blocking=False,
            )
        )

    # IOS-PAIRING (never fabricate pass without explicit probe)
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-PAIRING", "Physical iOS device paired with macOS host"))
    else:
        p_st = str(probes.get("ios_pairing_status") or "not_tested").lower()
        if p_st not in STATUSES:
            p_st = "unknown"
        checks.append(
            _make_check(
                "IOS-PAIRING",
                "ios",
                severity="info" if p_st == "passed" else "warning",
                status=p_st,
                observed=p_st,
                expected="Physical iOS device trusted and paired with the macOS host",
                evidence=str(probes.get("ios_pairing_detail") or "No physical iOS pairing probe supplied."),
                explanation=(
                    "Supplied probe confirmed physical iOS pairing."
                    if p_st == "passed"
                    else "Physical iOS pairing was not tested automatically."
                ),
                remediation="" if p_st == "passed" else "Follow guidance_apple_signing to trust and pair the iOS device.",
                blocking=True,
                remediation_id="" if p_st == "passed" else "guidance_apple_signing",
            )
        )

    # IOS-DEV-MODE
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-DEV-MODE", "Developer Mode enabled on physical iOS device"))
    else:
        dm_st = str(probes.get("ios_dev_mode_status") or "not_tested").lower()
        if dm_st not in STATUSES:
            dm_st = "unknown"
        checks.append(
            _make_check(
                "IOS-DEV-MODE",
                "ios",
                severity="info" if dm_st == "passed" else "warning",
                status=dm_st,
                observed=dm_st,
                expected="Developer Mode enabled on target physical iOS device",
                evidence=str(probes.get("ios_dev_mode_detail") or "No Developer Mode probe supplied."),
                explanation=(
                    "Supplied probe confirmed Developer Mode is enabled."
                    if dm_st == "passed"
                    else "Developer Mode on physical iOS hardware was not tested automatically."
                ),
                remediation="" if dm_st == "passed" else "Enable Developer Mode on the device per guidance_apple_signing.",
                blocking=True,
                remediation_id="" if dm_st == "passed" else "guidance_apple_signing",
            )
        )

    # IOS-SIGNING
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-SIGNING", "Apple Development code-signing identity available"))
    else:
        if "ios_signing_ok" in probes:
            sig_ok = bool(probes["ios_signing_ok"])
            sig_status = "passed" if sig_ok else "failed"
            sig_detail = str(probes.get("ios_signing_error") or f"signing_ok={sig_ok}")
            sig_count = len(probes.get("ios_signing_identities") or [])
        elif "ios_signing_identities" in probes:
            idents = list(probes.get("ios_signing_identities") or [])
            sig_count = len(idents)
            sig_ok = any(
                "apple development" in str(i).lower() or "iphone developer" in str(i).lower()
                for i in idents
            )
            sig_status = "passed" if sig_ok else "failed"
            sig_detail = f"identities_count={sig_count}"
        else:
            sig_ok = False
            sig_count = 0
            sig_status = "not_tested"
            sig_detail = "Keychain signing probe was not executed automatically."
        checks.append(
            _make_check(
                "IOS-SIGNING",
                "ios",
                severity="info" if sig_status == "passed" else ("error" if sig_status == "failed" else "warning"),
                status=sig_status,
                observed={"identities_count": sig_count, "status": sig_status},
                expected="Valid Apple Development signing identity present in macOS keychain",
                evidence=sig_detail,
                explanation=(
                    "Apple Development code-signing identity is available."
                    if sig_status == "passed"
                    else "Apple Development signing readiness is missing or untested."
                ),
                remediation="" if sig_status == "passed" else "Review guidance_apple_signing to configure Apple signing.",
                blocking=True,
                remediation_id="" if sig_status == "passed" else "guidance_apple_signing",
            )
        )

    # IOS-WDA-BUILD
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-WDA-BUILD", "WebDriverAgent builds cleanly"))
    else:
        wb_st = str(probes.get("wda_build_status") or "not_tested").lower()
        if wb_st not in STATUSES:
            wb_st = "unknown"
        checks.append(
            _make_check(
                "IOS-WDA-BUILD",
                "ios",
                severity="info" if wb_st == "passed" else ("error" if wb_st == "failed" else "warning"),
                status=wb_st,
                observed=wb_st,
                expected="WebDriverAgent builds and signs without error",
                evidence=str(probes.get("wda_build_detail") or "No WebDriverAgent build probe supplied."),
                explanation=(
                    "Supplied probe confirmed WebDriverAgent build passed."
                    if wb_st == "passed"
                    else "WebDriverAgent build has not been verified on this host."
                ),
                remediation="" if wb_st == "passed" else "Follow guidance_apple_signing to build and sign WebDriverAgent.",
                blocking=True,
                remediation_id="" if wb_st == "passed" else "guidance_apple_signing",
            )
        )

    # IOS-WDA-HEALTH (on-demand per-UDID WDA port 8200-8999; does not pre-listen before session open)
    if not is_darwin:
        checks.append(_na_non_darwin("IOS-WDA-HEALTH", "WebDriverAgent loopback health endpoint responds when a session is active"))
    else:
        wh_st = str(probes.get("wda_health_status") or "not_tested").lower()
        if wh_st not in STATUSES:
            wh_st = "unknown"
        wda_range_note = (
            f"Derived on-demand WDA port={wda_pair[0]} (MJPEG {wda_pair[1]}, range 8200-8999; pre-listen not required before session open)."
            if wda_pair is not None
            else "On-demand per-UDID WDA ports use 8200-8999 (MJPEG 9200-9999; pre-listen not required before session open)."
        )
        checks.append(
            _make_check(
                "IOS-WDA-HEALTH",
                "ios",
                severity="info" if wh_st == "passed" else ("error" if wh_st == "failed" else "warning"),
                status=wh_st,
                observed=wh_st,
                expected="WebDriverAgent /status responds ready on demand (per-UDID ports 8200-8999; not required to pre-listen before session open)",
                evidence=str(probes.get("wda_health_detail") or f"No WebDriverAgent health probe supplied. {wda_range_note}"),
                explanation=(
                    "Supplied probe confirmed WebDriverAgent health endpoint responded."
                    if wh_st == "passed"
                    else f"WebDriverAgent starts on demand when a session opens and has not been tested on this host. {wda_range_note}"
                ),
                remediation="" if wh_st == "passed" else "Open an iOS session (or supply a WDA health probe) on the macOS node and re-run doctor.",
                blocking=True,
                remediation_id="" if wh_st == "passed" else "guidance_apple_signing",
            )
        )

    return checks


def _build_canvas_checks(
    probes: dict[str, Any],
    data_dir: Path | None,
) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    repo_root = Path(probes["repo_root"]).resolve() if probes.get("repo_root") else _REPO_ROOT

    # CANVAS-ASSETS
    if "canvas_assets_ok" in probes:
        assets_ok = bool(probes["canvas_assets_ok"])
        missing_assets = list(probes.get("canvas_assets_missing") or [])
    else:
        missing_assets = [rel for rel in _REQUIRED_CANVAS_ASSETS if not (repo_root / rel).is_file()]
        assets_ok = not missing_assets
    checks.append(
        _make_check(
            "CANVAS-ASSETS",
            "canvas",
            severity="info" if assets_ok else "critical",
            status="passed" if assets_ok else "failed",
            observed={"missing": missing_assets, "required_count": len(_REQUIRED_CANVAS_ASSETS)},
            expected="Core Canvas assets and manifests present in repository",
            evidence=f"missing={missing_assets}",
            explanation=(
                "All required Canvas assets and manifest files are present."
                if assets_ok
                else f"Missing required Canvas asset(s): {', '.join(missing_assets)}."
            ),
            remediation="" if assets_ok else "Restore missing repository or installation assets.",
            blocking=True,
        )
    )

    # CANVAS-ADAPTER
    if "canvas_adapter_ok" in probes:
        adapter_ok = bool(probes["canvas_adapter_ok"])
        adapter_err = str(probes.get("canvas_adapter_error") or "")
    else:
        adapter_path = repo_root / "puma_canvas" / "compatibility" / "adapters.py"
        if not adapter_path.is_file():
            adapter_ok = False
            adapter_err = "puma_canvas/compatibility/adapters.py is missing."
        else:
            try:
                ast.parse(adapter_path.read_text(encoding="utf-8-sig"))
                adapter_ok = True
                adapter_err = ""
            except (OSError, SyntaxError, ValueError) as exc:
                adapter_ok = False
                adapter_err = f"{exc.__class__.__name__}: {exc}"
    checks.append(
        _make_check(
            "CANVAS-ADAPTER",
            "canvas",
            severity="info" if adapter_ok else "error",
            status="passed" if adapter_ok else "failed",
            observed=adapter_ok,
            expected="Non-invasive compatibility adapter module present and syntactically valid",
            evidence=adapter_err or "ast.parse(puma_canvas/compatibility/adapters.py) succeeded",
            explanation=(
                "Runtime compatibility adapter parses cleanly."
                if adapter_ok
                else "Runtime compatibility adapter is missing or contains a syntax error."
            ),
            remediation="" if adapter_ok else "Restore puma_canvas/compatibility/adapters.py.",
            blocking=True,
        )
    )

    # CANVAS-NODE
    if "canvas_node_ok" in probes:
        node_ok = bool(probes["canvas_node_ok"])
        stale_locks = list(probes.get("canvas_node_stale_locks") or [])
        node_err = "" if node_ok else "Remote node probe reported failure."
    else:
        node_path = repo_root / "puma_canvas" / "remote_node.py"
        stale_locks = []
        if not node_path.is_file():
            node_ok = False
            node_err = "puma_canvas/remote_node.py is missing."
        else:
            try:
                ast.parse(node_path.read_text(encoding="utf-8-sig"))
                node_ok = True
                node_err = ""
            except (OSError, SyntaxError, ValueError) as exc:
                node_ok = False
                node_err = f"{exc.__class__.__name__}: {exc}"
        if data_dir is not None and data_dir.is_dir():
            lock_dir = data_dir / "node_locks"
            if lock_dir.is_dir():
                stale_locks.extend(p.name for p in sorted(lock_dir.glob("*.lock")) if p.is_file())
            for cand in (data_dir / "node.lock", data_dir / ".node.lock"):
                if cand.is_file():
                    stale_locks.append(cand.name)
    if not node_ok:
        node_status, node_sev, node_blocking = "failed", "error", True
        node_expl = node_err
        node_rem = "Restore puma_canvas/remote_node.py."
        node_rid = ""
    elif stale_locks:
        node_status, node_sev, node_blocking = "warning", "warning", False
        node_expl = f"Lock file(s) found under data directory: {', '.join(stale_locks)}."
        node_rem = "Run authorised remediation check_clear_stale_node_lock to quarantine confirmed dead-PID locks."
        node_rid = "check_clear_stale_node_lock"
    else:
        node_status, node_sev, node_blocking = "passed", "info", False
        node_expl = "Remote node module parses cleanly and no stray lock files were detected."
        node_rem = ""
        node_rid = ""
    checks.append(
        _make_check(
            "CANVAS-NODE",
            "canvas",
            severity=node_sev,
            status=node_status,
            observed={"module_ok": node_ok, "lock_files": stale_locks},
            expected="Remote node module valid and no stale lock files present",
            evidence=node_err or f"lock_files={stale_locks}",
            explanation=node_expl,
            remediation=node_rem,
            automation_eligible=bool(stale_locks),
            blocking=node_blocking,
            remediation_id=node_rid,
        )
    )

    # CANVAS-JOURNAL
    db_schema_version: int | None = None
    if "canvas_journal_status" in probes:
        j_status = str(probes.get("canvas_journal_status") or "unknown").lower()
        if j_status not in STATUSES:
            j_status = "unknown"
        j_detail = str(probes.get("canvas_journal_detail") or "Injected Journal probe.")
        j_blocking = j_status in {"failed", "blocked"}
    else:
        db_path = (data_dir / "workbench.sqlite3") if data_dir is not None else None
        if db_path is None or not db_path.is_file():
            j_status = "not_tested"
            j_detail = "workbench.sqlite3 has not been initialised in the target data directory."
            j_blocking = False
        else:
            try:
                conn = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=5.0)
                try:
                    qc = conn.execute("PRAGMA quick_check").fetchone()
                    qc_val = str(qc[0]) if qc else "unknown"
                    tables = {
                        str(r[0])
                        for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    }
                    missing_tables = [t for t in _REQUIRED_JOURNAL_TABLES if t not in tables]
                    if "schema_migrations" in tables:
                        vr = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
                        if vr and vr[0] is not None:
                            db_schema_version = int(vr[0])
                finally:
                    conn.close()
                if qc_val.lower() == "ok" and not missing_tables:
                    j_status = "passed"
                    j_detail = f"PRAGMA quick_check=ok; db_schema_version={db_schema_version}"
                    j_blocking = False
                else:
                    j_status = "failed"
                    j_detail = f"PRAGMA quick_check={qc_val}; missing_tables={missing_tables}"
                    j_blocking = True
            except sqlite3.Error as exc:
                j_status = "failed"
                j_detail = f"Read-only SQLite inspection failed: {exc.__class__.__name__}: {exc}"
                j_blocking = True
    checks.append(
        _make_check(
            "CANVAS-JOURNAL",
            "canvas",
            severity="info" if j_status == "passed" else ("error" if j_status == "failed" else "warning"),
            status=j_status,
            observed={"status": j_status, "db_schema_version": db_schema_version},
            expected="Existing workbench.sqlite3 passes read-only quick_check with Journal tables present",
            evidence=j_detail,
            explanation=(
                "Journal database passed read-only integrity inspection."
                if j_status == "passed"
                else "Journal database is either uninitialised or requires inspection."
            ),
            remediation="" if j_status == "passed" else "Run init_journal_schema_check or start Canvas to initialise storage.",
            automation_eligible=(j_status != "passed"),
            blocking=j_blocking,
            remediation_id="" if j_status == "passed" else "init_journal_schema_check",
        )
    )

    # CANVAS-SCHEMA
    expected_db_ver = _read_expected_schema_version(repo_root)
    if "canvas_schema_ok" in probes:
        sch_ok = bool(probes["canvas_schema_ok"])
        sch_detail = str(probes.get("canvas_schema_detail") or f"Injected schema probe={sch_ok}.")
        sch_status = "passed" if sch_ok else "failed"
    else:
        schema_path = repo_root / "integration.schema.json"
        if not schema_path.is_file():
            sch_ok = False
            sch_status = "failed"
            sch_detail = "integration.schema.json is missing."
        else:
            try:
                sch_obj = json.loads(schema_path.read_text(encoding="utf-8-sig"))
                if isinstance(sch_obj, dict) and isinstance(sch_obj.get("properties"), dict):
                    if db_schema_version is not None and expected_db_ver is not None and db_schema_version > expected_db_ver:
                        sch_ok = False
                        sch_status = "failed"
                        sch_detail = f"Database schema {db_schema_version} exceeds repository version {expected_db_ver}."
                    elif db_schema_version is not None and expected_db_ver is not None and db_schema_version < expected_db_ver:
                        sch_ok = True
                        sch_status = "warning"
                        sch_detail = f"Database schema {db_schema_version} is behind repository version {expected_db_ver}."
                    else:
                        sch_ok = True
                        sch_status = "passed"
                        sch_detail = f"integration.schema.json valid; expected_db_schema={expected_db_ver}."
                else:
                    sch_ok = False
                    sch_status = "failed"
                    sch_detail = "integration.schema.json missing object properties."
            except (OSError, ValueError) as exc:
                sch_ok = False
                sch_status = "failed"
                sch_detail = f"integration.schema.json parse failed: {exc.__class__.__name__}: {exc}"
    checks.append(
        _make_check(
            "CANVAS-SCHEMA",
            "canvas",
            severity="info" if sch_status == "passed" else ("error" if sch_status == "failed" else "warning"),
            status=sch_status,
            observed={"expected_db_schema": expected_db_ver, "db_schema_version": db_schema_version},
            expected="Valid integration.schema.json and compatible SQLite schema version",
            evidence=sch_detail,
            explanation=(
                "Schema definition is valid and compatible."
                if sch_status == "passed"
                else "Schema validation reported a mismatch or parse error."
            ),
            remediation="" if sch_status == "passed" else "Inspect schema files and run init_journal_schema_check.",
            blocking=(sch_status == "failed"),
            remediation_id="" if sch_status == "passed" else "init_journal_schema_check",
        )
    )

    # CANVAS-OUTPUTS
    if "canvas_outputs_writable" in probes:
        out_ok = bool(probes["canvas_outputs_writable"])
        out_err = str(probes.get("canvas_outputs_error") or "")
        out_status = "passed" if out_ok else "failed"
        out_blocking = not out_ok
        out_detail = out_err or f"Injected outputs writable={out_ok}."
    else:
        out_target = data_dir if data_dir is not None else (_REPO_ROOT / "local-data")
        exists, out_ok, out_detail = _probe_dir_writable(out_target)
        if not out_ok:
            out_status = "failed"
            out_blocking = True
        elif exists:
            out_status = "passed"
            out_blocking = True
        else:
            out_status = "not_tested"
            out_blocking = False
    checks.append(
        _make_check(
            "CANVAS-OUTPUTS",
            "canvas",
            severity="info" if out_status == "passed" else ("critical" if out_status == "failed" else "warning"),
            status=out_status,
            observed={"status": out_status},
            expected="Canvas output directory exists and accepts writes",
            evidence=out_detail,
            explanation=(
                "Canvas output directory is initialised and writable."
                if out_status == "passed"
                else (
                    "Canvas output directory is not yet created; parent directory appears writable."
                    if out_status == "not_tested"
                    else "Canvas output directory is not writable."
                )
            ),
            remediation="" if out_status == "passed" else "Run authorised remediation create_data_dirs or select a writable path.",
            automation_eligible=(out_status != "passed"),
            blocking=out_blocking,
            remediation_id="" if out_status == "passed" else "create_data_dirs",
        )
    )

    return checks


def _worst_status(statuses: list[str]) -> str:
    if not statuses:
        return "not_tested"
    non_na = [s for s in statuses if s != "not_applicable"]
    if not non_na:
        return "not_applicable"
    return max(non_na, key=lambda s: _STATUS_RANK.get(s, 0))


def _compute_overall_status(checks: list[dict[str, Any]]) -> str:
    blocking_non_passing = [
        c["status"]
        for c in checks
        if c["blocking"] and c["status"] in _NON_PASSING_BLOCKING_STATUSES
    ]
    if blocking_non_passing:
        return _worst_status(blocking_non_passing)
    if any(c["status"] == "warning" for c in checks):
        return "warning"
    if any(c["blocking"] and c["status"] == "passed" for c in checks):
        return "passed"
    return "not_tested"


def _derive_mission_scope(
    mission: dict[str, Any],
    *,
    checks: list[dict[str, Any]],
    platform_filter: str,
    scoping_host_os: str,
    scoping_is_darwin: bool,
) -> dict[str, Any]:
    """Derive mission-scoped compatibility metadata via lazy capability_model preflight."""
    by_id = {c["id"]: c for c in checks}
    raw_steps = mission.get("steps")
    if not isinstance(raw_steps, list):
        raw_actions = mission.get("actions")
        raw_steps = raw_actions if isinstance(raw_actions, list) else []
    step_list = [s for s in raw_steps if isinstance(s, dict)]

    raw_target = str(mission.get("target_platform") or mission.get("platform") or "").strip().lower()
    if raw_target in {"android", "ios"}:
        mission_platform: str | None = raw_target
    elif platform_filter in {"android", "ios"}:
        mission_platform = platform_filter
    else:
        step_plats = {
            str(s.get("platform") or "").strip().lower()
            for s in step_list
            if str(s.get("platform") or "").strip().lower() in {"android", "ios"}
        }
        mission_platform = next(iter(step_plats)) if len(step_plats) == 1 else None

    all_member_ids = list(_PILLAR_CHECKS["mission_compatibility"])
    shared_ids = ("PY-PUMA-IMPORT", "PY-PUMA-VERSION", "CANVAS-ADAPTER")
    android_ids = ("AND-ADB", "AND-DRIVER", "AND-AUTH", "AND-OS")
    ios_ids = ("IOS-PUMA-IOS-IMPORT", "IOS-SIGNING", "IOS-WDA-BUILD", "IOS-WDA-HEALTH")
    if mission_platform == "android":
        relevant_ids = [cid for cid in (*shared_ids, *android_ids) if cid in all_member_ids]
    elif mission_platform == "ios":
        relevant_ids = [cid for cid in (*shared_ids, *ios_ids) if cid in all_member_ids]
    else:
        relevant_ids = list(all_member_ids)
    excluded_ids = [cid for cid in all_member_ids if cid not in relevant_ids]

    pv_chk = by_id.get("PY-PUMA-VERSION") or {}
    pv_obs = pv_chk.get("observed")
    observed_puma_ver: str | None = (
        str(pv_obs).strip()
        if isinstance(pv_obs, str) and pv_obs.strip() and pv_obs.strip().lower() not in {"missing", "unknown"}
        else None
    )

    tools: dict[str, bool] = {}
    for cid, tool_name in (("AND-ADB", "adb"), ("IOS-XCRUN", "xcrun"), ("IOS-XCODE", "xcodebuild")):
        chk = by_id.get(cid)
        if chk and chk["status"] != "not_applicable":
            tools[tool_name] = chk["status"] == "passed"

    node_caps: dict[str, Any] = {
        "host_os": scoping_host_os,
        "platforms": ["android", "ios"] if scoping_is_darwin else ["android"],
    }
    if observed_puma_ver is not None:
        node_caps["pumapy_version"] = observed_puma_ver
    if tools:
        node_caps["required_tools_present"] = tools
    supplied_caps = mission.get("node_capabilities")
    if isinstance(supplied_caps, dict):
        for k, v in supplied_caps.items():
            if k not in node_caps:
                node_caps[k] = v

    preflight: dict[str, Any] | None = None
    preflight_error = ""
    if mission_platform in {"android", "ios"}:
        try:
            from puma_canvas.capability_model import preflight_mission

            device_info = mission.get("device_info") if isinstance(mission.get("device_info"), dict) else None
            preflight = preflight_mission(
                mission,
                target_platform=mission_platform,
                node_capabilities=node_caps,
                device_info=device_info,
                puma_version=observed_puma_ver,
            )
        except Exception as exc:
            preflight = None
            preflight_error = f"{exc.__class__.__name__}: {exc}"
    else:
        preflight_error = "target_platform could not be inferred from mission or platform_filter."

    return {
        "provided": True,
        "mission_id": str(mission.get("id") or mission.get("name") or ""),
        "target_platform": mission_platform,
        "step_count": len(step_list),
        "preflight_available": preflight is not None,
        "preflight_status": str(preflight.get("status") or "unknown") if isinstance(preflight, dict) else "unavailable",
        "compatible": bool(preflight.get("compatible")) if isinstance(preflight, dict) else False,
        "blockers": list(preflight.get("blockers") or []) if isinstance(preflight, dict) else [],
        "warnings": list(preflight.get("warnings") or []) if isinstance(preflight, dict) else [],
        "relevant_checks": relevant_ids,
        "excluded_checks": excluded_ids,
        "preflight_error": preflight_error,
    }


def _compute_readiness_pillars(
    checks: list[dict[str, Any]],
    *,
    mission_scope: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    by_id = {c["id"]: c for c in checks}
    pillars: dict[str, dict[str, Any]] = {}
    for pillar_name, member_ids in _PILLAR_CHECKS.items():
        if pillar_name == "mission_compatibility" and isinstance(mission_scope, dict):
            scoped_ids = tuple(mission_scope.get("relevant_checks") or member_ids)
            members = [by_id[cid] for cid in scoped_ids if cid in by_id]
        else:
            members = [by_id[cid] for cid in member_ids if cid in by_id]
        blocking_issues = sorted(
            c["id"]
            for c in members
            if c["blocking"] and c["status"] in _NON_PASSING_BLOCKING_STATUSES
        )
        blocking_non_passing_statuses = [
            c["status"]
            for c in members
            if c["blocking"] and c["status"] in _NON_PASSING_BLOCKING_STATUSES
        ]
        if blocking_non_passing_statuses:
            status = _worst_status(blocking_non_passing_statuses)
            summary = (
                f"{_PILLAR_LABELS[pillar_name]}: {status} "
                f"({len(blocking_issues)} blocking check(s) require attention)."
            )
        else:
            status = _worst_status([c["status"] for c in members])
            if status == "passed":
                summary = f"{_PILLAR_LABELS[pillar_name]}: all required checks passed."
            elif status == "warning":
                summary = f"{_PILLAR_LABELS[pillar_name]}: required checks passed with warnings."
            elif status == "not_applicable":
                summary = f"{_PILLAR_LABELS[pillar_name]}: not applicable on this host or filter."
            else:
                summary = f"{_PILLAR_LABELS[pillar_name]}: {status}."

        if pillar_name == "mission_compatibility" and isinstance(mission_scope, dict):
            pf_status = str(mission_scope.get("preflight_status") or "")
            pf_blockers = list(mission_scope.get("blockers") or [])
            target_plat = mission_scope.get("target_platform") or "unspecified"
            if pf_status == "incompatible" or pf_blockers:
                if "MISSION-PREFLIGHT" not in blocking_issues:
                    blocking_issues = sorted([*blocking_issues, "MISSION-PREFLIGHT"])
                status = _worst_status([status, "failed"])
                summary = (
                    f"{_PILLAR_LABELS[pillar_name]} ({target_plat}): {status} "
                    f"({len(blocking_issues)} blocking item(s), {len(pf_blockers)} preflight blocker(s))."
                )
            elif pf_status == "unknown" and status in {"passed", "warning", "not_applicable"}:
                if "MISSION-PREFLIGHT" not in blocking_issues:
                    blocking_issues = sorted([*blocking_issues, "MISSION-PREFLIGHT"])
                status = "unknown"
                summary = (
                    f"{_PILLAR_LABELS[pillar_name]} ({target_plat}): unknown "
                    "(mission preflight reported incomplete compatibility inputs)."
                )
            elif not blocking_issues:
                summary = (
                    f"{_PILLAR_LABELS[pillar_name]} ({target_plat}): {status} "
                    f"(scoped to {len(members)} relevant check(s); "
                    f"{len(mission_scope.get('excluded_checks') or [])} unrelated check(s) excluded)."
                )
            else:
                summary = (
                    f"{_PILLAR_LABELS[pillar_name]} ({target_plat}): {status} "
                    f"({len(blocking_issues)} blocking check(s) require attention)."
                )

        pillars[pillar_name] = {
            "status": status,
            "summary": summary,
            "blocking_checks": blocking_issues,
        }
    return pillars


def _compute_summary(checks: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {st: 0 for st in STATUSES}
    domain_counts: dict[str, dict[str, int]] = {d: {st: 0 for st in STATUSES} for d in DOMAINS}
    blocking_failed = 0
    blocking_unknown = 0
    blocking_total = 0

    for chk in checks:
        st = chk["status"]
        counts[st] += 1
        domain_counts[chk["domain"]][st] += 1
        if chk["blocking"]:
            blocking_total += 1
            if st in {"failed", "blocked"}:
                blocking_failed += 1
            elif st in {"unknown", "not_tested"}:
                blocking_unknown += 1

    return {
        "total_checks": len(checks),
        **counts,
        "status_counts": dict(counts),
        "blocking_failed_count": blocking_failed,
        "blocking_unknown_count": blocking_unknown,
        "blocking_total_count": blocking_total,
        "domains": domain_counts,
    }


def run_full_doctor(
    *,
    research_root: Path | str | None = None,
    recorded_locale: str | None = None,
    data_dir: Path | str | None = None,
    host_id: str = "local",
    platform_filter: str = "all",
    probes: dict[str, Any] | None = None,
    target_host_os: str | None = None,
    mission: dict[str, Any] | None = None,
    appium_url: str | None = None,
) -> dict[str, Any]:
    """Run read-only multi-domain diagnostics and return a ``canvas.doctor/2`` report."""
    pf = str(platform_filter or "all").strip().lower()
    if pf not in VALID_PLATFORM_FILTERS:
        raise ValueError(
            f"Unsupported platform_filter {platform_filter!r}. "
            f"Expected one of: {', '.join(VALID_PLATFORM_FILTERS)}."
        )
    if mission is not None and not isinstance(mission, dict):
        raise TypeError("mission must be a dictionary when provided.")

    probe_map = dict(probes or {})
    env_map = (
        {str(k): str(v) for k, v in probe_map["env"].items()}
        if isinstance(probe_map.get("env"), dict)
        else dict(os.environ)
    )
    host_os = str(probe_map.get("os_name") or platform.system())
    host_arch = str(probe_map.get("arch") or platform.machine())
    sys_platform = str(probe_map.get("sys_platform") or sys.platform)
    norm_target_os = _normalize_host_os(target_host_os)
    scoping_host_os = norm_target_os or host_os
    scoping_is_darwin = scoping_host_os == "Darwin"
    resolved_data_dir = (
        Path(data_dir).resolve()
        if data_dir is not None
        else (
            Path(env_map["PUMA_WORKBENCH_DATA"]).resolve()
            if env_map.get("PUMA_WORKBENCH_DATA")
            else None
        )
    )

    effective_appium_url, appium_host, appium_port = _resolve_appium_url(appium_url, env_map)
    py_meta = _probe_python_platform_metadata(probe_map)
    checks: list[dict[str, Any]] = []
    checks.extend(_build_host_checks(probe_map, env_map, resolved_data_dir, appium_url=effective_appium_url))
    checks.extend(_build_python_checks(probe_map, py_meta, scoping_host_os))
    checks.extend(_build_android_checks(probe_map, env_map, sys_platform, pf, appium_url=effective_appium_url))
    checks.extend(_build_ios_checks(probe_map, scoping_host_os, pf, appium_url=effective_appium_url))
    checks.extend(_build_canvas_checks(probe_map, resolved_data_dir))

    # Reconcile expected live Appium listener when HOST-PORTS ran before AND-DRIVER / IOS-APPIUM probed Appium.
    hp_chk = next((c for c in checks if c["id"] == "HOST-PORTS"), None)
    if hp_chk is not None and isinstance(hp_chk.get("observed"), dict):
        ap_state = hp_chk["observed"].get(appium_port)
        if ap_state == "in_use" and hp_chk["status"] == "warning":
            ap_confirmed = any(
                c["id"] in {"AND-DRIVER", "IOS-APPIUM"} and c["status"] in {"passed", "warning"}
                and (
                    (isinstance(c["observed"], dict) and c["observed"].get("appium") in {"ready", "not_ready"})
                    or c["observed"] in {"ready", "not_ready"}
                )
                for c in checks
            )
            if ap_confirmed:
                other_in_use = [
                    p for p, st in hp_chk["observed"].items()
                    if st == "in_use" and p != appium_port
                ]
                if not other_in_use:
                    hp_chk["status"] = "passed"
                    hp_chk["severity"] = "info"
                    hp_chk["blocking"] = False
                    hp_chk["explanation"] = f"Expected Appium listener active on {appium_host}:{appium_port}."
                    hp_chk["remediation"] = ""
                    hp_chk["evidence"] = hp_chk["evidence"].replace(
                        f"{appium_port}=in_use (listener_in_use)",
                        f"{appium_port}=in_use (expected_appium_listener)",
                    )

    mission_scope: dict[str, Any] | None = None
    if mission is not None:
        mission_scope = _derive_mission_scope(
            mission,
            checks=checks,
            platform_filter=pf,
            scoping_host_os=scoping_host_os,
            scoping_is_darwin=scoping_is_darwin,
        )

    overall_status = _compute_overall_status(checks)
    summary = _compute_summary(checks)
    readiness = _compute_readiness_pillars(checks, mission_scope=mission_scope)

    from puma_canvas.doctor_remediation import list_remediations

    return {
        "schema_version": DOCTOR_SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "host_id": str(host_id or "local"),
        "platform_filter": pf,
        "host_os": host_os,
        "target_host_os": scoping_host_os,
        "host_arch": host_arch,
        "appium_url": effective_appium_url,
        "overall_status": overall_status,
        "physical_transport_qualified": False,
        "research_root_provided": research_root is not None,
        "recorded_locale": recorded_locale_status(recorded_locale),
        "runtime_metadata": py_meta,
        "mission_scope": mission_scope,
        "summary": summary,
        "readiness": readiness,
        "checks": checks,
        "available_remediations": [r["id"] for r in list_remediations()],
    }


def _exit_code_for_report(report: dict[str, Any]) -> int:
    summary = report.get("summary") or {}
    if int(summary.get("blocking_failed_count") or 0) > 0:
        return 2
    if int(summary.get("blocking_unknown_count") or 0) > 0:
        return 3
    return 0


def _format_human_summary(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        f"PUMA Doctor ({report['schema_version']}) - host={report['host_id']} "
        f"os={report['host_os']} arch={report['host_arch']} filter={report['platform_filter']}",
        f"Overall status: {report['overall_status']} "
        f"(total={summary['total_checks']}, blocking_failed={summary['blocking_failed_count']}, "
        f"blocking_unknown={summary['blocking_unknown_count']})",
        "",
        "Readiness pillars:",
    ]
    for name, pillar in report["readiness"].items():
        lines.append(f"  - {name}: {pillar['status']} ({pillar['summary']})")
    lines.append("")
    lines.append("Checks requiring attention:")
    attention = [c for c in report["checks"] if c["status"] not in {"passed", "not_applicable"}]
    if not attention:
        lines.append("  None.")
    else:
        for chk in attention:
            block_tag = " [blocking]" if chk["blocking"] else ""
            lines.append(f"  - {chk['id']} ({chk['domain']}): {chk['status']}{block_tag} - {chk['explanation']}")
    return "\n".join(lines)


class _ExitFourArgumentParser(argparse.ArgumentParser):
    """Ensure invalid CLI arguments exit with code 4 (distinct from check code 2)."""

    def error(self, message: str) -> None:
        sys.stderr.write(f"error: {message}\n")
        raise SystemExit(4)


def main(argv: list[str] | None = None) -> int:
    parser = _ExitFourArgumentParser(
        prog="python -m puma_canvas.doctor",
        description="Read-only workstation diagnostics and scoped remediation for PUMA Canvas.",
    )
    parser.add_argument("--full", action="store_true", help="Run full canvas.doctor/2 multi-domain checks.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    parser.add_argument("--research-root", type=Path, default=None, help="Optional research root directory.")
    parser.add_argument("--data-dir", type=Path, default=None, help="Optional Canvas data directory.")
    parser.add_argument("--recorded-locale", default=None, help="Optional recorded device locale string.")
    parser.add_argument(
        "--platform",
        default="all",
        choices=VALID_PLATFORM_FILTERS,
        help="Target platform filter for full diagnostics.",
    )
    parser.add_argument(
        "--appium-url",
        default=None,
        help="Optional Appium base URL (defaults to PUMA_APPIUM_URL or http://127.0.0.1:4723).",
    )
    parser.add_argument("--export", type=Path, default=None, help="Write a sanitised JSON bundle to PATH.")
    parser.add_argument("--remediate", default=None, help="Run or preview an allowlisted remediation ID.")
    parser.add_argument("--authorize", action="store_true", help="Explicitly authorise a remediation action.")
    parser.add_argument("--dry-run", action="store_true", help="Preview a remediation action without mutating state.")
    args = parser.parse_args(argv)

    from puma_canvas.doctor_remediation import apply_remediation, export_sanitised_bundle

    if args.remediate is not None and not args.full and args.export is None:
        ctx: dict[str, Any] = {}
        if args.data_dir is not None:
            ctx["data_dir"] = str(args.data_dir)
        if args.remediate == "export_diagnostics":
            ctx["report"] = run_full_doctor(
                research_root=args.research_root,
                recorded_locale=args.recorded_locale,
                data_dir=args.data_dir,
                platform_filter=args.platform,
                appium_url=args.appium_url,
            )
        try:
            res = apply_remediation(
                args.remediate,
                authorize=args.authorize,
                dry_run=args.dry_run,
                context=ctx,
            )
        except (PermissionError, ValueError) as exc:
            err_payload = {"error": str(exc), "exit_code": 4}
            if args.json:
                print(json.dumps(err_payload, indent=2))
            else:
                sys.stderr.write(f"error: {exc}\n")
            return 4
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"{res['remediation_id']}: {res['status']} - {res['summary']}")
        return 0

    if args.full or args.export is not None or args.remediate is not None:
        report = run_full_doctor(
            research_root=args.research_root,
            recorded_locale=args.recorded_locale,
            data_dir=args.data_dir,
            platform_filter=args.platform,
            appium_url=args.appium_url,
        )
        bundle_info: dict[str, Any] | None = None
        if args.export is not None:
            bundle = export_sanitised_bundle(report, output_path=args.export)
            bundle_info = {
                "output_path": bundle["output_path"],
                "sanitised_sha256": bundle["sanitised_sha256"],
                "redaction_counts": bundle["redaction_counts"],
            }
        remediation_result: dict[str, Any] | None = None
        if args.remediate is not None:
            ctx = {"report": report}
            if args.data_dir is not None:
                ctx["data_dir"] = str(args.data_dir)
            if args.export is not None:
                ctx["output_path"] = str(args.export)
            try:
                remediation_result = apply_remediation(
                    args.remediate,
                    authorize=args.authorize,
                    dry_run=args.dry_run,
                    context=ctx,
                )
            except (PermissionError, ValueError) as exc:
                err_payload = {"error": str(exc), "exit_code": 4}
                if args.json:
                    print(json.dumps(err_payload, indent=2))
                else:
                    sys.stderr.write(f"error: {exc}\n")
                return 4

        if args.json:
            payload: dict[str, Any] = dict(report)
            if bundle_info is not None:
                payload["exported_bundle"] = bundle_info
            if remediation_result is not None:
                payload["remediation_result"] = remediation_result
            print(json.dumps(payload, indent=2))
        else:
            print(_format_human_summary(report))
            if bundle_info is not None:
                print(f"\nExported sanitised bundle: {bundle_info['output_path']} ({bundle_info['sanitised_sha256']})")
            if remediation_result is not None:
                print(f"\nRemediation {remediation_result['remediation_id']}: {remediation_result['status']}")
        return _exit_code_for_report(report)

    legacy = diagnose(recorded_locale=args.recorded_locale, research_root=args.research_root)
    if args.json:
        print(json.dumps(legacy, indent=2))
    else:
        print(
            f"python={legacy['python']['version']} ({legacy['python']['status']}), "
            f"pumapy={legacy['pumapy']['status']}, adb={legacy['adb']['status']}, "
            f"android_sdk={legacy['android_sdk']['status']}, appium={legacy['appium']['status']}, "
            f"physical_transport_qualified={legacy['physical_transport_qualified']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
