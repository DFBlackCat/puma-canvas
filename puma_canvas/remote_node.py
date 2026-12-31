"""Portable, standalone remote execution node for PUMA Canvas (experimental).

Contract: ``canvas.remote-node/2`` (backward-compatible with ``canvas.remote-node/1``)

Design rules:
- Pure Python 3.12 standard library top-level imports only (zero Windows-only imports, zero Canvas SQLite access).
- Loopback-only by default; refuses non-loopback bind unless ``--allow-non-loopback`` AND a token are set.
- Optional TLS (``--tls-cert``, ``--tls-key``) enforces TLS 1.2+ and requires a Bearer token.
- Strict Bearer authentication on all endpoints except minimal unauthenticated ``GET /health``.
- Allowlisted actions only; rejects arbitrary Python, shell commands, or unrestricted script execution.
- Exclusive per-device leases, mission SHA-256 verification, and redacted append-only audit events.
- Durable per-node JSON job buffer keyed by ``idempotency_key`` so duplicate delivery never re-executes.
- Never assigns ``practitioner_outcome`` (controller owns practitioner review exclusively).
- Reports host macOS/iOS/Android prerequisites honestly via live subprocess probes without fabrication.
"""
from __future__ import annotations

import argparse
from collections import deque
import hashlib
import hmac
import ipaddress
import json
import math
import os
import platform as _platform
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

CONTRACT_VERSION = "canvas.remote-node/2"
LEGACY_CONTRACT_VERSION = "canvas.remote-node/1"
SUPPORTED_CONTRACTS: tuple[str, ...] = (LEGACY_CONTRACT_VERSION, CONTRACT_VERSION)
PINNED_PUMAPY_VERSION = "7.1.0"
NATIVE_IOS_EXECUTOR_WIRED = False
DEFAULT_LEASE_TTL_S = 120
MAX_LEASE_TTL_S = 1800
MAX_AUDIT_EVENTS = 1000
MAX_REQUEST_BYTES = 262_144
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_NON_PASSING_BLOCKING_STATUSES = frozenset({"failed", "blocked", "unknown", "not_tested"})
_SECRET_KEY_TOKENS = ("token", "secret", "authorization", "password", "api_key", "apikey", "private_key", "bearer")
_BEARER_VALUE_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+")

ALLOWLISTED_ACTIONS = frozenset({
    "synthetic.echo_observation",
    "synthetic.delay",
    "synthetic.write_artifact",
    "synthetic.device_state",
    "synthetic.controlled_failure",
    "synthetic.exchange_send",
    "synthetic.exchange_observe",
})

ALLOWED_FAULT_MODES = frozenset({
    "",
    "disconnect_mid_action",
    "exit_after_execute_before_reply",
    "corrupt_artifact",
})


def _utc_now(offset_ms: int = 0) -> str:
    dt = datetime.now(timezone.utc)
    if offset_ms:
        dt = dt + timedelta(milliseconds=int(offset_ms))
    return dt.isoformat(timespec="milliseconds")


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_key_filename(raw_key: str) -> str:
    return _sha256_bytes(raw_key.encode("utf-8"))[:32] + ".json"


def _parse_utc_iso(raw: str) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _pid_alive(pid: int) -> bool:
    """Return True if ``pid`` appears to be alive without signaling/killing it."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        process_query_limited_info = 0x1000
        still_active = 259
        error_access_denied = 5
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        handle = kernel32.OpenProcess(process_query_limited_info, 0, pid)
        if not handle:
            return ctypes.get_last_error() == error_access_denied
        try:
            exit_code = ctypes.c_uint32(0)
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return int(exit_code.value) == still_active
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _should_break_stale_exchange_lock(lock_path: Path, *, max_age_s: float = 10.0) -> bool:
    """Only allow breaking an exchange lock older than ``max_age_s`` if its PID is dead or corrupt."""
    try:
        age_s = time.time() - lock_path.stat().st_mtime
    except OSError:
        return False
    if age_s <= max_age_s:
        return False
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return False
    except (OSError, UnicodeDecodeError):
        return True
    try:
        meta = json.loads(raw)
    except (ValueError, TypeError):
        return True
    if not isinstance(meta, dict) or "pid" not in meta:
        return True
    pid = meta.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return True
    return not _pid_alive(pid)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    data = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _is_loopback_host(host: str) -> bool:
    h = str(host or "").strip().lower()
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def cert_sha256_fingerprint(cert_path: Path | str) -> str:
    """Return lowercase 64-hex SHA-256 fingerprint of the leaf PEM certificate DER bytes."""
    pem_text = Path(cert_path).read_text(encoding="utf-8")
    der_bytes = ssl.PEM_cert_to_DER_cert(pem_text)
    return _sha256_bytes(der_bytes).lower()


def build_ssl_context(cert_path: Path | str, key_path: Path | str) -> ssl.SSLContext:
    """Create a hardened TLS 1.2+ server SSLContext (no SSLv2/SSLv3/TLS 1.0/TLS 1.1 or weak ciphers)."""
    cert_file = Path(cert_path)
    key_file = Path(key_path)
    if not cert_file.is_file():
        raise FileNotFoundError(f"TLS certificate file not found: {cert_file}")
    if not key_file.is_file():
        raise FileNotFoundError(f"TLS private key file not found: {key_file}")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.options |= ssl.OP_NO_COMPRESSION
    ctx.set_ciphers("ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:!aNULL:!eNULL:!MD5:!RC4:!SHA1")
    ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    return ctx


def _sanitize_audit_value(value: Any, *, redact_token: str = "") -> Any:
    """Recursively strip secrets, auth headers, and bearer token literals from audit payloads."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            key_low = str(k).lower()
            if any(tok in key_low for tok in _SECRET_KEY_TOKENS):
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = _sanitize_audit_value(v, redact_token=redact_token)
        return cleaned
    if isinstance(value, (list, tuple)):
        return [_sanitize_audit_value(item, redact_token=redact_token) for item in value]
    if isinstance(value, str):
        out = _BEARER_VALUE_RE.sub("Bearer [REDACTED]", value)
        if redact_token and redact_token in out:
            out = out.replace(redact_token, "[REDACTED]")
        return out
    return value


def compute_qualification_state(doctor_report: dict[str, Any] | None) -> tuple[str, list[str]]:
    """Derive honest node qualification state from a ``canvas.doctor/2`` report.

    Invariant: never returns ``qualified`` when any blocking check is
    ``failed``, ``blocked``, ``unknown``, or ``not_tested``.
    """
    if not isinstance(doctor_report, dict):
        return "blocked", ["Doctor report unavailable or invalid."]
    checks = doctor_report.get("checks")
    if not isinstance(checks, list) or not checks:
        return "unqualified", ["Doctor report contained no diagnostic checks."]

    blocking_fail_ids: list[str] = []
    blocking_unknown_ids: list[str] = []
    warning_ids: list[str] = []
    blocking_passed = 0

    for chk in checks:
        if not isinstance(chk, dict):
            continue
        cid = str(chk.get("id") or "unknown-check")
        status = str(chk.get("status") or "unknown").strip().lower()
        is_blocking = bool(chk.get("blocking"))
        if is_blocking:
            if status in {"failed", "blocked"}:
                blocking_fail_ids.append(f"{cid}:{status}")
            elif status in {"unknown", "not_tested"}:
                blocking_unknown_ids.append(f"{cid}:{status}")
            elif status == "passed":
                blocking_passed += 1
        elif status in {"warning", "failed", "blocked", "unknown", "not_tested"}:
            warning_ids.append(f"{cid}:{status}")

    constraints: list[str] = []
    if blocking_fail_ids:
        constraints.append(f"Blocking check failures: {', '.join(sorted(blocking_fail_ids))}.")
        return "blocked", constraints
    if blocking_unknown_ids:
        constraints.append(f"Blocking checks unverified: {', '.join(sorted(blocking_unknown_ids))}.")
        return "unqualified", constraints

    overall = str(doctor_report.get("overall_status") or "").strip().lower()
    summary = doctor_report.get("summary") if isinstance(doctor_report.get("summary"), dict) else {}
    if int(summary.get("blocking_failed_count") or 0) > 0:
        return "blocked", ["Doctor summary reported blocking failed checks."]
    if int(summary.get("blocking_unknown_count") or 0) > 0:
        return "unqualified", ["Doctor summary reported blocking unverified checks."]
    if warning_ids or overall == "warning":
        if warning_ids:
            constraints.append(f"Non-blocking warnings: {', '.join(sorted(warning_ids))}.")
        return "degraded", constraints
    if overall == "passed" and blocking_passed > 0:
        return "qualified", constraints
    return "unqualified", ["Insufficient passing blocking checks to claim qualified state."]


def validate_native_ios_enablement(
    node_id: str,
    *,
    host_os_override: str | None = None,
    doctor_runner: Callable[..., dict[str, Any]] | None = None,
) -> tuple[bool, str, dict[str, Any]]:
    """Verify native iOS execution may be opted in on Darwin with qualified doctor checks."""
    host_os = host_os_override or _platform.system()
    if host_os != "Darwin":
        return (
            False,
            f"Native iOS execution (--enable-native-ios) is refused on {host_os}; macOS (Darwin) is required.",
            {"host_os": host_os, "qualification_state": "blocked"},
        )
    try:
        if doctor_runner is None:
            from puma_canvas import doctor as _doctor
            report = _doctor.run_full_doctor(host_id=node_id, platform_filter="ios")
        else:
            report = doctor_runner(host_id=node_id, platform_filter="ios")
    except Exception as exc:
        return (
            False,
            f"Native iOS qualification check failed to run: {type(exc).__name__}: {exc}",
            {"host_os": host_os, "qualification_state": "blocked"},
        )
    qstate, constraints = compute_qualification_state(report)
    ios_blocking_bad = [
        f"{c.get('id')}:{c.get('status')}"
        for c in (report.get("checks") or [])
        if isinstance(c, dict)
        and c.get("domain") == "ios"
        and c.get("blocking")
        and str(c.get("status") or "").lower() != "passed"
    ]
    if qstate != "qualified" or ios_blocking_bad:
        detail = "; ".join(constraints) if constraints else ""
        if ios_blocking_bad:
            detail = f"Non-passing iOS blocking checks: {', '.join(sorted(ios_blocking_bad))}. {detail}".strip()
        return (
            False,
            f"Native iOS execution refused because host is not qualified ({qstate}). {detail}".strip(),
            {"host_os": host_os, "qualification_state": qstate, "ios_blocking_non_passing": ios_blocking_bad},
        )
    return True, "", {"host_os": host_os, "qualification_state": qstate}


def _default_command_runner(cmd: list[str], timeout_s: float = 5.0) -> tuple[int, str, str]:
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


def _parse_xctrace_devices(stdout: str) -> list[dict[str, Any]]:
    """Parse ``xcrun xctrace list devices`` output via shared strict section-bounded parser."""
    from puma_canvas.ios_discovery import parse_xctrace_devices
    return parse_xctrace_devices(stdout)


def _parse_simctl_runtimes(stdout: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(stdout or "{}")
    except (ValueError, TypeError):
        return []
    out: list[dict[str, Any]] = []
    for item in data.get("runtimes") or []:
        if not isinstance(item, dict):
            continue
        if item.get("isAvailable") is False:
            continue
        out.append({
            "identifier": str(item.get("identifier") or ""),
            "name": str(item.get("name") or ""),
            "version": str(item.get("version") or ""),
            "platform": str(item.get("platform") or ""),
        })
    return out


def _parse_simctl_devices(stdout: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(stdout or "{}")
    except (ValueError, TypeError):
        return []
    out: list[dict[str, Any]] = []
    dev_map = data.get("devices") or {}
    if not isinstance(dev_map, dict):
        return []
    for runtime_id, rows in dev_map.items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or row.get("isAvailable") is False:
                continue
            out.append({
                "name": str(row.get("name") or ""),
                "udid": str(row.get("udid") or ""),
                "state": str(row.get("state") or ""),
                "runtime": str(runtime_id),
                "kind": "simulator",
            })
    return out


def _parse_codesigning_identities(stdout: str) -> list[str]:
    identities: list[str] = []
    for line in (stdout or "").splitlines():
        m = re.search(r'"([^"]+)"', line)
        if m:
            identities.append(m.group(1))
    return identities


def probe_host_capabilities(
    *,
    platform_target: str = "ios",
    host_os_override: str | None = None,
    command_runner: Callable[[list[str]], tuple[int, str, str]] | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    puma_version_probe: Callable[[], str | None] | None = None,
) -> dict[str, Any]:
    """Probe local host prerequisites honestly without fabricating macOS/iOS availability."""
    host_os = host_os_override or _platform.system()
    run_cmd = command_runner or (lambda cmd: _default_command_runner(cmd, timeout_s=5.0))
    which = which_fn or shutil.which

    def _puma_ver() -> str | None:
        if puma_version_probe is not None:
            return puma_version_probe()
        try:
            import importlib.metadata
            return importlib.metadata.version("pumapy")
        except Exception:
            return None

    tools: dict[str, dict[str, Any]] = {}
    missing: list[str] = []

    py_ver = _platform.python_version()
    tools["python"] = {"available": True, "version": py_ver, "reason": ""}

    puma_ver = _puma_ver()
    puma_matches_pin = bool(puma_ver) and puma_ver == PINNED_PUMAPY_VERSION
    if not puma_ver:
        puma_reason = f"Python package pumapy=={PINNED_PUMAPY_VERSION} is not installed in this environment."
        missing.append(f"pumapy=={PINNED_PUMAPY_VERSION}")
    elif not puma_matches_pin:
        puma_reason = (
            f"Installed pumapy version {puma_ver!r} does not match pinned {PINNED_PUMAPY_VERSION!r}."
        )
        missing.append("pumapy_version_mismatch")
    else:
        puma_reason = ""
    tools["pumapy"] = {
        "available": bool(puma_ver),
        "version": puma_ver or "",
        "expected_version": PINNED_PUMAPY_VERSION,
        "matches_pin": puma_matches_pin,
        "reason": puma_reason,
    }

    for bin_name in ("node", "appium", "adb"):
        found = bool(which(bin_name))
        detail = ""
        if found:
            rc, out, err = run_cmd([bin_name, "--version"])
            detail = (out or err).strip().splitlines()[0][:80] if (out or err).strip() else ""
            if rc != 0:
                found = False
        tools[bin_name] = {
            "available": found,
            "version": detail if found else "",
            "reason": "" if found else f"Executable '{bin_name}' was not found on PATH.",
        }

    # Probe Appium xcuitest driver when appium exists
    xcuitest_ok = False
    xcuitest_ver = ""
    if tools["appium"]["available"]:
        rc, out, err = run_cmd(["appium", "driver", "list", "--installed", "--json"])
        if rc == 0 and "xcuitest" in (out or "").lower():
            xcuitest_ok = True
            try:
                drv_obj = json.loads(out)
                if isinstance(drv_obj, dict) and isinstance(drv_obj.get("xcuitest"), dict):
                    xcuitest_ver = str(drv_obj["xcuitest"].get("version") or "")
            except (ValueError, TypeError):
                pass
    tools["xcuitest"] = {
        "available": xcuitest_ok,
        "version": xcuitest_ver,
        "reason": "" if xcuitest_ok else "Appium xcuitest driver is not installed on this host.",
    }

    sim_runtimes: list[dict[str, Any]] = []
    sim_devices: list[dict[str, Any]] = []
    phys_devices: list[dict[str, Any]] = []
    signing_identities: list[str] = []

    if host_os == "Darwin":
        for tool_name, cmd in (
            ("xcodebuild", ["xcodebuild", "-version"]),
            ("xcode_clt", ["xcode-select", "-p"]),
            ("xcrun", ["xcrun", "--version"]),
        ):
            rc, out, err = run_cmd(cmd)
            ok = rc == 0
            tools[tool_name] = {
                "available": ok,
                "version": (out.strip().splitlines()[0][:120] if ok and out.strip() else ""),
                "reason": "" if ok else ((err or out).strip()[:160] or f"Command {' '.join(cmd)} unavailable."),
            }
            if not ok and platform_target == "ios":
                missing.append(tool_name)

        if tools["xcrun"]["available"]:
            rc, out, _ = run_cmd(["xcrun", "simctl", "list", "runtimes", "--json"])
            if rc == 0:
                sim_runtimes = _parse_simctl_runtimes(out)
            rc, out, _ = run_cmd(["xcrun", "simctl", "list", "devices", "--json"])
            if rc == 0:
                sim_devices = _parse_simctl_devices(out)
            rc, out, _ = run_cmd(["xcrun", "xctrace", "list", "devices"])
            if rc == 0:
                phys_devices = _parse_xctrace_devices(out)

        rc, out, err = run_cmd(["security", "find-identity", "-v", "-p", "codesigning"])
        if rc == 0:
            signing_identities = _parse_codesigning_identities(out)
        dev_signing = [s for s in signing_identities if "apple development" in s.lower() or "iphone developer" in s.lower()]
        tools["wda_codesigning"] = {
            "available": bool(dev_signing),
            "version": f"{len(dev_signing)} identity(ies)" if dev_signing else "",
            "reason": "" if dev_signing else "No Apple Development code-signing identity found in macOS keychain (required for physical iPhones, not simulators).",
        }
    else:
        non_mac_reason = f"Requires macOS (Darwin); current host OS is {host_os}."
        for tool_name in ("xcodebuild", "xcode_clt", "xcrun", "wda_codesigning"):
            tools[tool_name] = {"available": False, "version": "", "reason": non_mac_reason}
            if platform_target == "ios":
                missing.append(tool_name)

    ios_sim_ready = (
        host_os == "Darwin"
        and tools["xcrun"]["available"]
        and tools["xcodebuild"]["available"]
        and tools["appium"]["available"]
        and tools["xcuitest"]["available"]
        and len(sim_runtimes) > 0
    )
    ios_phys_ready = (
        ios_sim_ready
        and tools["wda_codesigning"]["available"]
        and any(d["kind"] == "physical_candidate" for d in phys_devices)
    )
    android_ready = tools["adb"]["available"] and tools["appium"]["available"]

    caps: list[str] = sorted(ALLOWLISTED_ACTIONS)
    if ios_sim_ready:
        caps.append("ios_simulator_probe_ready")
    if ios_phys_ready:
        caps.append("ios_physical_prereqs_present")
    if android_ready:
        caps.append("android_adb_ready")

    return {
        "contract": CONTRACT_VERSION,
        "supported_contracts": list(SUPPORTED_CONTRACTS),
        "host_os": host_os,
        "host_release": _platform.release(),
        "machine": _platform.machine(),
        "target_platform": platform_target,
        "pumapy_version": puma_ver or "",
        "pumapy_version_matches_pin": puma_matches_pin,
        "allowlisted_actions": sorted(ALLOWLISTED_ACTIONS),
        "capabilities": caps,
        "tools": tools,
        "missing_prerequisites": sorted(set(missing)),
        "ios_simulator_runtimes": sim_runtimes,
        "ios_simulators": sim_devices,
        "ios_physical_candidates": phys_devices,
        "wda_signing_identities_count": len(signing_identities),
        "ios_simulator_ready": ios_sim_ready,
        "ios_physical_prereqs_present": ios_phys_ready,
        "native_ios_executor_wired": NATIVE_IOS_EXECUTOR_WIRED,
        "android_ready": android_ready,
        "execution_evidence_claimed": False,
        "probed_at_utc": _utc_now(),
    }


class RemoteNodeRuntime:
    """Thread-safe execution runtime and durable job buffer for one independent node process."""

    def __init__(
        self,
        *,
        node_id: str,
        platform_target: str,
        workdir: Path,
        auth_token: str = "",
        allow_fault_injection: bool = False,
        exchange_file: Path | None = None,
        tls_enabled: bool = False,
        tls_cert_sha256: str = "",
        enable_native_ios: bool = False,
        doctor_runner: Callable[..., dict[str, Any]] | None = None,
        host_os_override: str | None = None,
    ) -> None:
        if not SAFE_ID_RE.match(node_id):
            raise ValueError(f"Invalid node_id: {node_id!r}")
        self.node_id = node_id
        self.platform_target = str(platform_target or "ios").strip().lower()
        self.workdir = Path(workdir).resolve()
        self.jobs_dir = self.workdir / "jobs"
        self.leases_dir = self.workdir / "leases"
        self.artifacts_dir = self.workdir / "artifacts"
        self.events_file = self.workdir / "events.jsonl"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.leases_dir.mkdir(parents=True, exist_ok=True)
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        self.auth_token = auth_token
        self.allow_fault_injection = bool(allow_fault_injection)
        self.exchange_file = Path(exchange_file).resolve() if exchange_file else None
        self.tls_enabled = bool(tls_enabled)
        self.tls_cert_sha256 = str(tls_cert_sha256 or "").strip().lower()
        self._doctor_runner = doctor_runner
        self._host_os_override = host_os_override
        self.native_ios_enabled = False
        self.qualification_state = "unqualified"
        self.last_qualification: dict[str, Any] | None = None
        self.pid = os.getpid()
        # Per-node-process runtime instance identifier (wire field name preserved for /2 compatibility).
        self.host_boot_id = uuid.uuid4().hex[:16]
        self._lock = threading.RLock()
        self._cancel_events: dict[str, threading.Event] = {}
        self._jobs_by_id: dict[str, dict[str, Any]] = {}
        self._idempotency_to_id: dict[str, str] = {}
        self._leases_by_id: dict[str, dict[str, Any]] = {}
        self._device_to_lease: dict[str, str] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=MAX_AUDIT_EVENTS)
        self._event_seq = 0
        self._seq = 0
        self._load_persisted_events()
        self._load_persisted_jobs()
        self._load_persisted_leases()
        if enable_native_ios:
            ok, reason, _meta = validate_native_ios_enablement(
                self.node_id,
                host_os_override=self._host_os_override,
                doctor_runner=self._doctor_runner,
            )
            if not ok:
                with self._lock:
                    self._append_event_locked("node.native_ios_refused", {"reason": reason})
                raise RuntimeError(reason)
            self.native_ios_enabled = True
        with self._lock:
            self._append_event_locked(
                "node.started",
                {
                    "platform": self.platform_target,
                    "contract": CONTRACT_VERSION,
                    "tls_enabled": self.tls_enabled,
                    "native_ios_enabled": self.native_ios_enabled,
                },
            )

    def _load_persisted_events(self) -> None:
        if not self.events_file.is_file():
            return
        max_seq = 0
        try:
            lines = self.events_file.read_text(encoding="utf-8").splitlines()[-MAX_AUDIT_EVENTS:]
        except OSError:
            return
        for raw in lines:
            try:
                ev = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(ev, dict):
                continue
            seq_val = int(ev.get("event_seq") or 0)
            if seq_val > max_seq:
                max_seq = seq_val
            self._events.append(ev)
        self._event_seq = max_seq

    def _append_event_locked(self, event_type: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        self._event_seq += 1
        sanitized = _sanitize_audit_value(dict(data or {}), redact_token=self.auth_token)
        ev = {
            "event_seq": self._event_seq,
            "event_id": f"evt-{uuid.uuid4().hex[:12]}",
            "node_id": self.node_id,
            "event_type": str(event_type),
            "occurred_at_utc": _utc_now(),
            "data": sanitized,
        }
        self._events.append(ev)
        try:
            line = json.dumps(ev, sort_keys=True, ensure_ascii=False) + "\n"
            with self.events_file.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError:
            pass
        return ev

    def list_events(self, *, limit: int = 200, since_seq: int = 0) -> dict[str, Any]:
        bounded_limit = max(1, min(MAX_AUDIT_EVENTS, int(limit)))
        min_seq = max(0, int(since_seq))
        with self._lock:
            rows = [dict(ev) for ev in self._events if int(ev.get("event_seq") or 0) > min_seq]
            if len(rows) > bounded_limit:
                rows = rows[-bounded_limit:]
            last_seq = self._event_seq
        return {
            "node_id": self.node_id,
            "contract": CONTRACT_VERSION,
            "events": rows,
            "count": len(rows),
            "last_event_seq": last_seq,
        }

    def _lease_path(self, device_id: str) -> Path:
        return self.leases_dir / _safe_key_filename(device_id)

    def _save_lease_locked(self, lease: dict[str, Any]) -> None:
        _atomic_write_json(self._lease_path(str(lease["device_id"])), self._public_lease(lease))

    def _delete_lease_file_locked(self, device_id: str) -> None:
        try:
            self._lease_path(str(device_id)).unlink(missing_ok=True)
        except OSError:
            pass

    def _load_persisted_leases(self) -> None:
        """Reload unexpired persisted device leases across node restart."""
        now_utc = datetime.now(timezone.utc)
        now_mono = time.monotonic()
        with self._lock:
            for p in sorted(self.leases_dir.glob("*.json")):
                try:
                    rec = json.loads(p.read_text(encoding="utf-8"))
                except (OSError, ValueError, TypeError):
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._append_event_locked("lease.corrupt_removed", {"file": p.name})
                    continue
                if not isinstance(rec, dict):
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._append_event_locked("lease.corrupt_removed", {"file": p.name})
                    continue
                lid = str(rec.get("lease_id") or "").strip()
                dev_id = str(rec.get("device_id") or "").strip()
                if not lid or not dev_id or not SAFE_ID_RE.match(lid) or not SAFE_ID_RE.match(dev_id):
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._append_event_locked("lease.corrupt_removed", {"file": p.name})
                    continue
                exp_raw = str(rec.get("expires_at_utc") or rec.get("expires_at") or "").strip()
                exp_dt = _parse_utc_iso(exp_raw)
                if exp_dt is None or now_utc >= exp_dt:
                    try:
                        p.unlink(missing_ok=True)
                    except OSError:
                        pass
                    self._append_event_locked(
                        "lease.expired",
                        {
                            "lease_id": lid,
                            "device_id": dev_id,
                            "client_id": str(rec.get("client_id") or ""),
                            "scenario_run_id": str(rec.get("scenario_run_id") or ""),
                            "reason": "expired_on_restart",
                        },
                    )
                    continue

                remaining_s = max(0.0, (exp_dt - now_utc).total_seconds())
                rec_boot = str(rec.get("host_boot_id") or "").strip()
                rec_state = str(rec.get("state") or "active").strip().lower()
                acq_raw = str(rec.get("acquired_at_utc") or rec.get("created_at") or _utc_now()).strip()
                norm_exp = exp_dt.isoformat(timespec="milliseconds")
                lease: dict[str, Any] = {
                    "lease_id": lid,
                    "node_id": str(rec.get("node_id") or self.node_id),
                    "device_id": dev_id,
                    "client_id": str(rec.get("client_id") or ""),
                    "scenario_run_id": str(rec.get("scenario_run_id") or ""),
                    "ttl_s": int(rec.get("ttl_s") or DEFAULT_LEASE_TTL_S),
                    "acquired_at_utc": acq_raw,
                    "expires_at_utc": norm_exp,
                    "created_at": acq_raw,
                    "expires_at": norm_exp,
                    "host_boot_id": rec_boot,
                    "state": "active",
                    "_expires_mono": now_mono + remaining_s,
                }
                if rec_boot != self.host_boot_id or rec_state == "reconciliation_required":
                    lease["state"] = "reconciliation_required"
                    _atomic_write_json(p, self._public_lease(lease))
                    self._append_event_locked(
                        "lease.reconciliation_required",
                        {
                            "lease_id": lid,
                            "device_id": dev_id,
                            "client_id": lease["client_id"],
                            "scenario_run_id": lease["scenario_run_id"],
                            "previous_host_boot_id": rec_boot,
                            "current_host_boot_id": self.host_boot_id,
                            "expires_at_utc": norm_exp,
                        },
                    )
                prev_lid = self._device_to_lease.get(dev_id)
                if prev_lid and prev_lid in self._leases_by_id:
                    prev_lease = self._leases_by_id[prev_lid]
                    if prev_lease.get("state") == "reconciliation_required" and lease["state"] != "reconciliation_required":
                        continue
                    self._leases_by_id.pop(prev_lid, None)
                self._leases_by_id[lid] = lease
                self._device_to_lease[dev_id] = lid

    def _reap_expired_leases_locked(self) -> list[dict[str, Any]]:
        now_mono = time.monotonic()
        now_utc = datetime.now(timezone.utc)
        expired: list[dict[str, Any]] = []
        for lid, lease in list(self._leases_by_id.items()):
            exp_dt = _parse_utc_iso(str(lease.get("expires_at_utc") or lease.get("expires_at") or ""))
            if now_mono >= float(lease["_expires_mono"]) or (exp_dt is not None and now_utc >= exp_dt):
                expired.append(lease)
                self._leases_by_id.pop(lid, None)
                if self._device_to_lease.get(lease["device_id"]) == lid:
                    self._device_to_lease.pop(lease["device_id"], None)
                    self._delete_lease_file_locked(str(lease["device_id"]))
                self._append_event_locked(
                    "lease.expired",
                    {
                        "lease_id": lid,
                        "device_id": lease["device_id"],
                        "client_id": lease["client_id"],
                        "scenario_run_id": lease["scenario_run_id"],
                    },
                )
        return expired

    @staticmethod
    def _public_lease(lease: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in lease.items() if not k.startswith("_")}

    def acquire_lease(self, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
        if not isinstance(body, dict):
            return {"error": "Request body must be a JSON object."}, 400
        device_id = str(body.get("device_id") or "").strip()
        if not device_id or not SAFE_ID_RE.match(device_id):
            return {"error": f"Invalid or missing device_id: {device_id!r}."}, 400
        client_id = str(body.get("client_id") or body.get("owner") or "").strip()
        if not client_id or not SAFE_ID_RE.match(client_id):
            return {"error": f"Invalid or missing client_id: {client_id!r}."}, 400
        scenario_run_id = str(body.get("scenario_run_id") or "").strip()
        if scenario_run_id and not SAFE_ID_RE.match(scenario_run_id):
            return {"error": f"Invalid scenario_run_id: {scenario_run_id!r}."}, 400
        raw_ttl = body.get("ttl_s")
        if raw_ttl in (None, ""):
            ttl_s = DEFAULT_LEASE_TTL_S
        else:
            if isinstance(raw_ttl, bool):
                return {"error": "ttl_s must be an integer between 1 and 1800."}, 400
            try:
                ttl_s = int(raw_ttl)
            except (ValueError, TypeError):
                return {"error": "ttl_s must be an integer between 1 and 1800."}, 400
            if ttl_s < 1 or ttl_s > MAX_LEASE_TTL_S:
                return {"error": f"ttl_s must be between 1 and {MAX_LEASE_TTL_S} seconds."}, 400

        with self._lock:
            self._reap_expired_leases_locked()
            existing_lid = self._device_to_lease.get(device_id)
            if existing_lid and existing_lid in self._leases_by_id:
                existing = self._leases_by_id[existing_lid]
                if existing.get("state") == "reconciliation_required":
                    return {
                        "error": (
                            f"Device '{device_id}' has a persisted lease requiring reconciliation "
                            f"after node restart."
                        ),
                        "error_code": "device_reconciliation_required",
                        "device_id": device_id,
                        "lease_id": existing_lid,
                        "state": "reconciliation_required",
                    }, 409
                if existing["client_id"] != client_id or existing["scenario_run_id"] != scenario_run_id:
                    return {
                        "error": f"Device '{device_id}' is already exclusively leased by another owner.",
                        "device_id": device_id,
                    }, 409
                now_utc = datetime.now(timezone.utc)
                exp_iso = (now_utc + timedelta(seconds=ttl_s)).isoformat(timespec="milliseconds")
                existing["ttl_s"] = ttl_s
                existing["expires_at_utc"] = exp_iso
                existing["expires_at"] = exp_iso
                existing["host_boot_id"] = self.host_boot_id
                existing["state"] = "active"
                existing["_expires_mono"] = time.monotonic() + ttl_s
                self._save_lease_locked(existing)
                pub = self._public_lease(existing)
                self._append_event_locked("lease.renewed", pub)
                return pub, 200

            lease_id = f"lease-{uuid.uuid4().hex[:16]}"
            now_utc = datetime.now(timezone.utc)
            acq_iso = now_utc.isoformat(timespec="milliseconds")
            exp_iso = (now_utc + timedelta(seconds=ttl_s)).isoformat(timespec="milliseconds")
            lease = {
                "lease_id": lease_id,
                "node_id": self.node_id,
                "device_id": device_id,
                "client_id": client_id,
                "scenario_run_id": scenario_run_id,
                "ttl_s": ttl_s,
                "acquired_at_utc": acq_iso,
                "expires_at_utc": exp_iso,
                "created_at": acq_iso,
                "expires_at": exp_iso,
                "host_boot_id": self.host_boot_id,
                "state": "active",
                "_expires_mono": time.monotonic() + ttl_s,
            }
            self._leases_by_id[lease_id] = lease
            self._device_to_lease[device_id] = lease_id
            self._save_lease_locked(lease)
            pub = self._public_lease(lease)
            self._append_event_locked("lease.acquired", pub)
            return pub, 201

    def reconcile_lease(self, lease_id: str, body: dict[str, Any]) -> tuple[dict[str, Any], int]:
        lid = str(lease_id or "").strip()
        if not lid or not SAFE_ID_RE.match(lid):
            return {"error": f"Invalid lease_id: {lid!r}."}, 400
        if not isinstance(body, dict):
            return {"error": "Request body must be a JSON object."}, 400
        client_id = str(body.get("client_id") or "").strip()
        if not client_id or not SAFE_ID_RE.match(client_id):
            return {"error": f"Invalid or missing client_id: {client_id!r}."}, 400
        resolution = str(body.get("resolution") or "").strip().lower()
        if resolution not in {"release", "confirm_clear"}:
            return {"error": "resolution must be 'release' or 'confirm_clear'."}, 400
        note = str(body.get("note") or "").strip()[:500]
        with self._lock:
            self._reap_expired_leases_locked()
            lease = self._leases_by_id.get(lid)
            if lease is None:
                return {"error": "Lease not found."}, 404
            if lease.get("state") != "reconciliation_required":
                return {
                    "error": f"Lease '{lid}' is in state {lease.get('state')!r}, not 'reconciliation_required'.",
                    "lease_id": lid,
                    "state": lease.get("state"),
                }, 409
            self._leases_by_id.pop(lid, None)
            if self._device_to_lease.get(lease["device_id"]) == lid:
                self._device_to_lease.pop(lease["device_id"], None)
                self._delete_lease_file_locked(str(lease["device_id"]))
            payload = {
                "reconciled": True,
                "released": True,
                "lease_id": lid,
                "device_id": lease["device_id"],
                "original_client_id": lease["client_id"],
                "client_id": client_id,
                "scenario_run_id": lease["scenario_run_id"],
                "resolution": resolution,
                "note": note,
                "previous_state": "reconciliation_required",
                "previous_host_boot_id": lease.get("host_boot_id", ""),
                "current_host_boot_id": self.host_boot_id,
                "state": "released" if resolution == "release" else "cleared",
                "reconciled_at_utc": _utc_now(),
            }
            self._append_event_locked("lease.reconciled", payload)
            return payload, 200

    def release_lease(self, lease_id: str) -> tuple[dict[str, Any], int]:
        lid = str(lease_id or "").strip()
        if not lid or not SAFE_ID_RE.match(lid):
            return {"error": f"Invalid lease_id: {lid!r}."}, 400
        with self._lock:
            self._reap_expired_leases_locked()
            lease = self._leases_by_id.get(lid)
            if lease is None:
                return {"error": "Lease not found."}, 404
            if lease.get("state") == "reconciliation_required":
                return {
                    "error": (
                        "Lease requires explicit reconciliation via POST /v1/leases/<id>/reconcile "
                        "before it can be released."
                    ),
                    "error_code": "device_reconciliation_required",
                    "lease": dict(lease),
                }, 409
            self._leases_by_id.pop(lid, None)
            if self._device_to_lease.get(lease["device_id"]) == lid:
                self._device_to_lease.pop(lease["device_id"], None)
                self._delete_lease_file_locked(str(lease["device_id"]))
            payload = {
                "released": True,
                "lease_id": lid,
                "device_id": lease["device_id"],
                "client_id": lease["client_id"],
                "scenario_run_id": lease["scenario_run_id"],
                "released_at": _utc_now(),
            }
            self._append_event_locked("lease.released", payload)
            return payload, 200

    def qualify(self, *, platform_filter: str = "") -> dict[str, Any]:
        """Run ``puma_canvas.doctor.run_full_doctor`` lazily and return an honest qualification packet."""
        pf_raw = str(platform_filter or "").strip().lower()
        if not pf_raw:
            pf = self.platform_target if self.platform_target in {"android", "ios"} else "all"
        elif pf_raw in {"all", "android", "ios"}:
            pf = pf_raw
        else:
            raise ValueError(f"Unsupported platform_filter {platform_filter!r}; expected all, android, or ios.")

        caps = probe_host_capabilities(
            platform_target=self.platform_target if self.platform_target in {"android", "ios"} else "ios",
            host_os_override=self._host_os_override,
        )
        doctor_report: dict[str, Any] | None = None
        doctor_error = ""
        try:
            if self._doctor_runner is None:
                from puma_canvas import doctor as _doctor
                doctor_report = _doctor.run_full_doctor(
                    host_id=self.node_id,
                    platform_filter=pf,
                    data_dir=self.workdir,
                )
            else:
                doctor_report = self._doctor_runner(
                    host_id=self.node_id,
                    platform_filter=pf,
                    data_dir=self.workdir,
                )
        except Exception as exc:
            doctor_error = f"{type(exc).__name__}: {exc}"

        qstate, constraints = compute_qualification_state(doctor_report)
        if doctor_error:
            qstate = "blocked"
            constraints.append(f"Doctor invocation failed: {doctor_error}")
        if not caps.get("pumapy_version_matches_pin"):
            constraints.append(
                f"Installed pumapy version {caps.get('pumapy_version') or 'missing'} does not match pinned {PINNED_PUMAPY_VERSION}."
            )
            if qstate == "qualified":
                qstate = "blocked"
        if not self.native_ios_enabled:
            constraints.append("Native iOS execution is disabled (opt-in --enable-native-ios not active).")
        elif not NATIVE_IOS_EXECUTOR_WIRED:
            constraints.append(
                "Native iOS remote executor is not wired in this build (unsupported_remote_native_ios)."
            )

        runtime_meta = (
            doctor_report.get("runtime_metadata")
            if isinstance(doctor_report, dict) and isinstance(doctor_report.get("runtime_metadata"), dict)
            else {}
        )
        runtime_identity = {
            "python_version": str(runtime_meta.get("python_version") or _platform.python_version()),
            "host_os": str(caps.get("host_os") or _platform.system()),
            "host_arch": str((doctor_report or {}).get("host_arch") or _platform.machine()),
            "in_venv": bool(runtime_meta.get("in_venv", sys.prefix != getattr(sys, "base_prefix", sys.prefix))),
            "metadata_source": str(runtime_meta.get("source") or "stdlib"),
        }
        device_platforms: list[str] = ["synthetic"]
        if caps.get("android_ready"):
            device_platforms.append("android")
        if caps.get("ios_simulator_ready") or caps.get("ios_physical_prereqs_present"):
            device_platforms.append("ios")
        action_families = ["synthetic"]
        if self.native_ios_enabled and NATIVE_IOS_EXECUTOR_WIRED:
            action_families.append("ios_native")

        connected_devices = {
            "ios_simulators": [
                {"name": str(d.get("name") or ""), "state": str(d.get("state") or ""), "kind": "simulator"}
                for d in (caps.get("ios_simulators") or [])
                if isinstance(d, dict)
            ],
            "ios_physical_candidates_count": len(
                [d for d in (caps.get("ios_physical_candidates") or []) if isinstance(d, dict) and d.get("kind") == "physical_candidate"]
            ),
        }

        checks_slim: list[dict[str, Any]] = []
        if isinstance(doctor_report, dict):
            for chk in doctor_report.get("checks") or []:
                if isinstance(chk, dict):
                    checks_slim.append({
                        "id": str(chk.get("id") or ""),
                        "domain": str(chk.get("domain") or ""),
                        "status": str(chk.get("status") or ""),
                        "blocking": bool(chk.get("blocking")),
                        "severity": str(chk.get("severity") or ""),
                    })

        packet: dict[str, Any] = {
            "contract": CONTRACT_VERSION,
            "supported_contracts": list(SUPPORTED_CONTRACTS),
            "node_id": self.node_id,
            "platform_filter": pf,
            "qualification_state": qstate,
            "overall_doctor_status": str((doctor_report or {}).get("overall_status") or "unknown"),
            "physical_transport_qualified": bool((doctor_report or {}).get("physical_transport_qualified", False)),
            "runtime_identity": runtime_identity,
            "puma_version": str(caps.get("pumapy_version") or ""),
            "puma_version_matches_pin": bool(caps.get("pumapy_version_matches_pin")),
            "device_platforms": sorted(set(device_platforms)),
            "action_families": action_families,
            "connected_devices": connected_devices,
            "constraints": sorted(set(constraints)),
            "doctor_summary": (doctor_report or {}).get("summary") if isinstance(doctor_report, dict) else {},
            "readiness": (doctor_report or {}).get("readiness") if isinstance(doctor_report, dict) else {},
            "checks": checks_slim,
            "native_ios_enabled": self.native_ios_enabled,
            "native_ios_executor_wired": NATIVE_IOS_EXECUTOR_WIRED,
            "tls_enabled": self.tls_enabled,
            "qualified_at_utc": _utc_now(),
        }
        with self._lock:
            self.qualification_state = qstate
            self.last_qualification = dict(packet)
            self._append_event_locked(
                "node.qualified",
                {
                    "qualification_state": qstate,
                    "platform_filter": pf,
                    "overall_doctor_status": packet["overall_doctor_status"],
                    "puma_version": packet["puma_version"],
                    "constraints_count": len(packet["constraints"]),
                },
            )
        return packet

    def _load_persisted_jobs(self) -> None:
        """Recover durable job records and monotonic sequence counter across node restarts."""
        max_seq = 0
        for p in sorted(self.jobs_dir.glob("*.json")):
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(rec, dict) or not rec.get("job_id"):
                continue
            jid = str(rec["job_id"])
            ikey = str(rec.get("idempotency_key") or "")
            seq_val = int(rec.get("source_monotonic_seq") or 0)
            if seq_val > max_seq:
                max_seq = seq_val
            if rec.get("state") in {"pending", "running"}:
                # Node restarted before job finished; outcome is honestly uncertain (never auto-replay).
                rec["state"] = "uncertain"
                rec["execution_outcome"] = "uncertain"
                rec["error"] = "Node restarted while job was in progress; outcome is uncertain."
                rec["source_finished_at"] = _utc_now()
                rec["payload_sha256"] = self._compute_payload_sha256(rec)
                _atomic_write_json(p, rec)
                with self._lock:
                    self._append_event_locked(
                        "job.recovered_uncertain",
                        {
                            "job_id": jid,
                            "device_id": str(rec.get("device_id") or ""),
                            "scenario_run_id": str(rec.get("scenario_run_id") or ""),
                        },
                    )
            self._jobs_by_id[jid] = rec
            if ikey:
                self._idempotency_to_id[ikey] = jid
        self._seq = max_seq

    def _next_seq_locked(self) -> int:
        self._seq += 1
        return self._seq

    def _compute_payload_sha256(self, rec: dict[str, Any]) -> str:
        digest_fields = {
            "job_id": rec.get("job_id"),
            "idempotency_key": rec.get("idempotency_key"),
            "node_id": rec.get("node_id"),
            "scenario_run_id": rec.get("scenario_run_id"),
            "step_id": rec.get("step_id"),
            "attempt_index": rec.get("attempt_index"),
            "device_id": rec.get("device_id"),
            "platform": rec.get("platform"),
            "action_id": rec.get("action_id"),
            "correlation_id": rec.get("correlation_id"),
            "state": rec.get("state"),
            "execution_outcome": rec.get("execution_outcome"),
            "exit_code": rec.get("exit_code"),
            "source_occurred_at": rec.get("source_occurred_at"),
            "source_finished_at": rec.get("source_finished_at"),
            "source_monotonic_seq": rec.get("source_monotonic_seq"),
            "observation": rec.get("observation"),
            "error": rec.get("error"),
            "artifacts": rec.get("artifacts"),
        }
        return _sha256_bytes(_canonical_json(digest_fields).encode("utf-8"))

    def _save_job_locked(self, rec: dict[str, Any]) -> None:
        rec["payload_sha256"] = self._compute_payload_sha256(rec)
        ikey = str(rec.get("idempotency_key") or rec["job_id"])
        _atomic_write_json(self.jobs_dir / _safe_key_filename(ikey), rec)

    def _exchange_read(self) -> dict[str, Any]:
        if self.exchange_file is None or not self.exchange_file.is_file():
            return {"messages": {}}
        try:
            data = json.loads(self.exchange_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) and isinstance(data.get("messages"), dict) else {"messages": {}}
        except (OSError, ValueError, TypeError):
            return {"messages": {}}

    def _exchange_append(self, correlation_id: str, msg: dict[str, Any]) -> None:
        if self.exchange_file is None:
            raise RuntimeError("No exchange_file configured for synthetic.exchange_send.")
        self.exchange_file.parent.mkdir(parents=True, exist_ok=True)
        # Advisory lockfile prevents clobbering across independent local/remote OS processes.
        lock_path = self.exchange_file.parent / f".{self.exchange_file.name}.lock"
        lock_payload = json.dumps({"pid": os.getpid(), "created_ts": time.time()}).encode("utf-8")
        for _ in range(100):
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                try:
                    os.write(fd, lock_payload)
                finally:
                    os.close(fd)
                break
            except FileExistsError:
                if _should_break_stale_exchange_lock(lock_path, max_age_s=10.0):
                    try:
                        lock_path.unlink(missing_ok=True)
                        continue
                    except OSError:
                        pass
                time.sleep(0.02)
        else:
            raise TimeoutError("Timed out acquiring synthetic exchange lock.")
        try:
            state = self._exchange_read()
            state.setdefault("messages", {})[correlation_id] = msg
            _atomic_write_json(self.exchange_file, state)
        finally:
            try:
                lock_path.unlink()
            except OSError:
                pass

    def _status_summary_locked(self) -> str:
        self._reap_expired_leases_locked()
        if any(j.get("state") in {"pending", "running"} for j in self._jobs_by_id.values()) or self._leases_by_id:
            return "busy"
        return self.qualification_state

    def health(self, *, minimal: bool = False) -> dict[str, Any]:
        with self._lock:
            self._reap_expired_leases_locked()
            status_val = self._status_summary_locked()
            if minimal:
                return {
                    "ok": True,
                    "contract": CONTRACT_VERSION,
                    "supported_contracts": list(SUPPORTED_CONTRACTS),
                    "node_id": self.node_id,
                    "status": status_val,
                }
            seq = self._seq
            job_count = len(self._jobs_by_id)
            lease_count = len(self._leases_by_id)
            qstate = self.qualification_state
        return {
            "ok": True,
            "contract": CONTRACT_VERSION,
            "supported_contracts": list(SUPPORTED_CONTRACTS),
            "node_id": self.node_id,
            "status": status_val,
            "qualification_state": qstate,
            "pid": self.pid,
            "host_boot_id": self.host_boot_id,
            "platform": self.platform_target,
            "host_os": _platform.system(),
            "utc_now": _utc_now(),
            "monotonic_seq": seq,
            "persisted_jobs": job_count,
            "active_leases": lease_count,
            "auth_required": bool(self.auth_token),
            "fault_injection_enabled": self.allow_fault_injection,
            "tls_enabled": self.tls_enabled,
            "native_ios_enabled": self.native_ios_enabled,
            "native_ios_executor_wired": NATIVE_IOS_EXECUTOR_WIRED,
        }

    def submit_job(self, body: dict[str, Any]) -> tuple[dict[str, Any], bool, int]:
        if not isinstance(body, dict):
            return {"error": "Request body must be a JSON object."}, False, 400
        supplied_contract = str(body.get("contract") or "").strip()
        if supplied_contract and supplied_contract not in SUPPORTED_CONTRACTS:
            return {
                "error": (
                    f"Unsupported contract {supplied_contract!r}. "
                    f"Supported: {', '.join(SUPPORTED_CONTRACTS)}."
                )
            }, False, 400
        action_id = str(body.get("action_id") or "").strip()
        exec_channel = str(body.get("execution_channel") or "").strip().lower()
        action_family = str(body.get("action_family") or "").strip().lower()
        is_native_ios_request = (
            exec_channel == "ios_native"
            or action_family == "ios_native"
            or action_id.startswith(("ios.", "ios_native.", "xcuitest."))
        )
        if is_native_ios_request and not (self.native_ios_enabled and NATIVE_IOS_EXECUTOR_WIRED):
            with self._lock:
                self._append_event_locked(
                    "job.rejected",
                    {"reason": "unsupported_remote_native_ios", "action_id": action_id},
                )
            return {
                "error": (
                    f"Remote native iOS execution is not supported on this node "
                    f"(action_id={action_id!r}); no native iOS executor is wired."
                ),
                "error_code": "unsupported_remote_native_ios",
                "reason": "unsupported_remote_native_ios",
                "action_id": action_id,
            }, False, 400
        if action_id not in ALLOWLISTED_ACTIONS:
            with self._lock:
                self._append_event_locked("job.rejected", {"reason": "non_allowlisted_action", "action_id": action_id})
            return {"error": f"Unsupported or non-allowlisted action_id: {action_id!r}."}, False, 400
        # Explicitly reject arbitrary code/shell injection attempts.
        for forbidden_key in ("script", "command", "cmd", "shell", "python_code", "exec"):
            if forbidden_key in body:
                with self._lock:
                    self._append_event_locked("job.rejected", {"reason": "forbidden_field", "field": forbidden_key})
                return {"error": f"Forbidden field '{forbidden_key}': arbitrary execution is disallowed."}, False, 400

        target_node = str(body.get("node_id") or "").strip()
        if target_node and target_node != self.node_id:
            return {"error": f"Node mismatch: request targeted {target_node!r}, this node is {self.node_id!r}."}, False, 400

        scenario_run_id = str(body.get("scenario_run_id") or "").strip()
        step_id = str(body.get("step_id") or "").strip()
        device_id = str(body.get("device_id") or "").strip()
        idempotency_key = str(body.get("idempotency_key") or "").strip()
        if not scenario_run_id or not step_id or not device_id or not idempotency_key:
            return {"error": "scenario_run_id, step_id, device_id, and idempotency_key are required."}, False, 400
        for label, val in (("scenario_run_id", scenario_run_id), ("step_id", step_id), ("device_id", device_id)):
            if not SAFE_ID_RE.match(val):
                return {"error": f"Invalid {label}: {val!r}."}, False, 400
        mission_sha256 = str(body.get("mission_sha256") or "").strip()
        if mission_sha256 and not SHA256_HEX_RE.match(mission_sha256):
            return {"error": "mission_sha256 must be a 64-character lowercase hex SHA-256 digest."}, False, 400
        lease_id = str(body.get("lease_id") or "").strip()
        if lease_id and not SAFE_ID_RE.match(lease_id):
            return {"error": f"Invalid lease_id: {lease_id!r}."}, False, 400
        try:
            attempt_index = int(body.get("attempt_index") if body.get("attempt_index") not in (None, "") else 1)
            if attempt_index < 1:
                raise ValueError("attempt_index must be >= 1")
        except (ValueError, TypeError):
            return {"error": "attempt_index must be a positive integer."}, False, 400

        params = body.get("parameters") if isinstance(body.get("parameters"), dict) else {}
        for delay_key in ("delay_s", "wait_s"):
            if delay_key in params and params[delay_key] not in (None, ""):
                try:
                    fv = float(params[delay_key])
                    if not math.isfinite(fv) or fv < 0:
                        raise ValueError("non-finite or negative")
                except (ValueError, TypeError):
                    return {"error": f"Parameter '{delay_key}' must be a finite non-negative number."}, False, 400
        fault = str(body.get("fault") or "").strip().lower()
        if fault and not self.allow_fault_injection:
            return {"error": "Fault injection is disabled on this node."}, False, 403
        if fault not in ALLOWED_FAULT_MODES:
            return {"error": f"Unsupported fault mode: {fault!r}."}, False, 400

        clock_offset_ms = 0
        if self.allow_fault_injection and body.get("clock_offset_ms") not in (None, ""):
            try:
                clock_offset_ms = int(body["clock_offset_ms"])
            except (ValueError, TypeError):
                return {"error": "clock_offset_ms must be an integer."}, False, 400

        digest_basis: dict[str, Any] = {
            "scenario_run_id": scenario_run_id,
            "step_id": step_id,
            "attempt_index": attempt_index,
            "device_id": device_id,
            "platform": str(body.get("platform") or self.platform_target).strip().lower(),
            "action_id": action_id,
            "correlation_id": str(body.get("correlation_id") or params.get("correlation_id") or "").strip(),
            "parameters": params,
        }
        if mission_sha256:
            digest_basis["mission_sha256"] = mission_sha256
        req_digest = _sha256_bytes(_canonical_json(digest_basis).encode("utf-8"))

        with self._lock:
            self._reap_expired_leases_locked()
            existing_id = self._idempotency_to_id.get(idempotency_key)
            if existing_id and existing_id in self._jobs_by_id:
                existing_rec = self._jobs_by_id[existing_id]
                stored_req_digest = str(existing_rec.get("request_digest") or "")
                if stored_req_digest and stored_req_digest != req_digest:
                    return {
                        "error": (
                            f"Idempotency key '{idempotency_key}' was already used with a different "
                            f"request payload."
                        )
                    }, False, 409
                cached = dict(existing_rec)
                cached["deduplicated"] = True
                return cached, True, 200

            active_lease_id = self._device_to_lease.get(device_id)
            if active_lease_id and active_lease_id in self._leases_by_id:
                active_lease = self._leases_by_id[active_lease_id]
                if active_lease.get("state") == "reconciliation_required":
                    self._append_event_locked(
                        "job.reconciliation_blocked",
                        {
                            "device_id": device_id,
                            "scenario_run_id": scenario_run_id,
                            "step_id": step_id,
                            "lease_id": active_lease_id,
                        },
                    )
                    return {
                        "error": (
                            f"Device '{device_id}' requires lease reconciliation before accepting new jobs."
                        ),
                        "error_code": "device_reconciliation_required",
                        "device_id": device_id,
                        "lease_id": active_lease_id,
                        "state": "reconciliation_required",
                    }, False, 409
                if lease_id != active_lease_id:
                    self._append_event_locked(
                        "job.lease_conflict",
                        {
                            "device_id": device_id,
                            "scenario_run_id": scenario_run_id,
                            "step_id": step_id,
                            "supplied_lease_id": lease_id,
                        },
                    )
                    return {
                        "error": f"Device '{device_id}' is exclusively leased; supplied lease_id does not match active lease.",
                        "device_id": device_id,
                    }, False, 409

            job_id = f"job-{uuid.uuid4().hex[:16]}"
            seq = self._next_seq_locked()
            rec: dict[str, Any] = {
                "contract": supplied_contract or CONTRACT_VERSION,
                "job_id": job_id,
                "idempotency_key": idempotency_key,
                "request_digest": req_digest,
                "node_id": self.node_id,
                "pid": self.pid,
                "host_boot_id": self.host_boot_id,
                "host_os": _platform.system(),
                "scenario_run_id": scenario_run_id,
                "step_id": step_id,
                "attempt_index": attempt_index,
                "device_id": device_id,
                "platform": str(body.get("platform") or self.platform_target).strip().lower(),
                "action_id": action_id,
                "correlation_id": str(body.get("correlation_id") or params.get("correlation_id") or "").strip(),
                "lease_id": lease_id,
                "mission_sha256": mission_sha256,
                "parameters": params,
                "state": "pending",
                "execution_outcome": "pending",
                "exit_code": None,
                "source_occurred_at": _utc_now(clock_offset_ms),
                "source_finished_at": "",
                "source_monotonic_seq": seq,
                "reported_clock_offset_ms": clock_offset_ms,
                "observation": {},
                "error": "",
                "artifacts": [],
                "is_synthetic": True,
                "execution_channel": "synthetic",
            }
            if self.allow_fault_injection and body.get("forge_practitioner_outcome"):
                # Intentionally echoed only in fault-test mode so tests verify controller strips it.
                rec["practitioner_outcome"] = str(body["forge_practitioner_outcome"])
            cancel_ev = threading.Event()
            self._cancel_events[job_id] = cancel_ev
            self._jobs_by_id[job_id] = rec
            self._idempotency_to_id[idempotency_key] = job_id
            self._save_job_locked(rec)
            self._append_event_locked(
                "job.submitted",
                {
                    "job_id": job_id,
                    "scenario_run_id": scenario_run_id,
                    "step_id": step_id,
                    "device_id": device_id,
                    "action_id": action_id,
                    "lease_id": lease_id,
                    "mission_sha256": mission_sha256,
                    "contract": rec["contract"],
                },
            )

        worker = threading.Thread(
            target=self._run_job,
            args=(job_id, action_id, params, cancel_ev, fault, clock_offset_ms),
            name=f"remote-job-{job_id}",
            daemon=True,
        )
        worker.start()
        return dict(rec), False, 202

    def _run_job(
        self,
        job_id: str,
        action_id: str,
        params: dict[str, Any],
        cancel_ev: threading.Event,
        fault: str,
        clock_offset_ms: int,
    ) -> None:
        with self._lock:
            rec = self._jobs_by_id[job_id]
            rec["state"] = "running"
            rec["execution_outcome"] = "running"
            self._save_job_locked(rec)
            corr_id = rec["correlation_id"]
            device_id = rec["device_id"]
            step_id = rec["step_id"]

        artifacts: list[dict[str, Any]] = []
        observation: dict[str, Any] = {"action_id": action_id, "worker_pid": self.pid, "node_id": self.node_id}
        state = "passed"
        outcome = "returned"
        exit_code = 0
        error_msg = ""

        try:
            if fault == "disconnect_mid_action":
                time.sleep(0.05)
                raise ConnectionResetError("Simulated fault: node disconnected mid-action.")

            if action_id == "synthetic.echo_observation":
                delay_s = max(0.0, min(10.0, float(params.get("delay_s") or 0.0)))
                if delay_s and self._sleep_interruptible(delay_s, cancel_ev):
                    state, outcome, exit_code, error_msg = "cancelled", "cancelled", 130, "Cancelled cooperatively."
                else:
                    observation["echo"] = params.get("value", params.get("message", "ok"))
                    observation["returned"] = True

            elif action_id == "synthetic.delay":
                delay_s = max(0.0, min(60.0, float(params.get("delay_s") or 1.0)))
                if self._sleep_interruptible(delay_s, cancel_ev):
                    state, outcome, exit_code, error_msg = "cancelled", "cancelled", 130, "Cancelled cooperatively."
                else:
                    observation["slept_s"] = delay_s
                    observation["returned"] = True

            elif action_id == "synthetic.write_artifact":
                raw_name = str(params.get("filename") or f"{step_id}.txt").strip()
                if not SAFE_FILENAME_RE.match(raw_name):
                    raise ValueError(f"Unsafe artifact filename: {raw_name!r}")
                content = str(params.get("content") or f"synthetic artifact from {self.node_id} pid={self.pid}\n")
                out_dir = (self.artifacts_dir / job_id).resolve()
                out_dir.mkdir(parents=True, exist_ok=True)
                out_file = (out_dir / raw_name).resolve()
                if not out_file.is_relative_to(out_dir):
                    raise PermissionError("Artifact path escaped job artifact directory.")
                data = content.encode("utf-8")
                out_file.write_bytes(data)
                recorded_sha = _sha256_bytes(data)
                if fault == "corrupt_artifact":
                    # Write corrupted bytes AFTER recording expected sha so controller rejects mismatch.
                    out_file.write_bytes(data + b"CORRUPTED\n")
                artifacts.append({
                    "name": raw_name,
                    "kind": "Log" if raw_name.endswith((".log", ".txt", ".gtl")) else "Artifact",
                    "sha256": recorded_sha,
                    "byte_size": len(data),
                })
                observation["artifact_written"] = raw_name
                observation["returned"] = True

            elif action_id == "synthetic.device_state":
                observation.update({
                    "returned": True,
                    "device_id": device_id,
                    "platform": self.platform_target,
                    "host_os": _platform.system(),
                    "simulated_state": "ready",
                    "is_synthetic": True,
                    "battery_pct": int(params.get("battery_pct") or 88),
                })

            elif action_id == "synthetic.controlled_failure":
                state = "failed"
                outcome = "failed"
                exit_code = 1
                error_msg = str(params.get("message") or "Controlled synthetic failure.")
                observation["returned"] = False

            elif action_id == "synthetic.exchange_send":
                cid = str(params.get("correlation_id") or corr_id or "").strip()
                if not cid:
                    raise ValueError("correlation_id is required for synthetic.exchange_send.")
                drop = bool(params.get("drop_message"))
                message_text = str(params.get("message") or f"Synthetic message {cid}")
                if not drop:
                    self._exchange_append(cid, {
                        "correlation_id": cid,
                        "sender_device_id": device_id,
                        "sender_host_id": self.node_id,
                        "sender_pid": self.pid,
                        "message": message_text,
                        "sent_at_utc": _utc_now(clock_offset_ms),
                    })
                observation.update({
                    "returned": True,
                    "correlation_id": cid,
                    "message": message_text,
                    "transport_dropped_for_negative_control": drop,
                    "note": (
                        "Sender action returned; synthetic transport intentionally dropped payload."
                        if drop else
                        "Sender action returned and placed synthetic payload on shared exchange."
                    ),
                })
                if params.get("artifact_filename"):
                    raw_name = str(params["artifact_filename"]).strip()
                    if SAFE_FILENAME_RE.match(raw_name):
                        out_dir = (self.artifacts_dir / job_id).resolve()
                        out_dir.mkdir(parents=True, exist_ok=True)
                        art_bytes = (
                            f"[SYNTHETIC EXCHANGE LOG]\n"
                            f"node_id: {self.node_id}\n"
                            f"worker_pid: {self.pid}\n"
                            f"correlation_id: {cid}\n"
                            f"direction: send\n"
                            f"dropped: {drop}\n"
                            f"message: {message_text}\n"
                        ).encode("utf-8")
                        (out_dir / raw_name).write_bytes(art_bytes)
                        artifacts.append({
                            "name": raw_name,
                            "kind": "Log",
                            "sha256": _sha256_bytes(art_bytes),
                            "byte_size": len(art_bytes),
                        })

            elif action_id == "synthetic.exchange_observe":
                cid = str(params.get("correlation_id") or corr_id or "").strip()
                if not cid:
                    raise ValueError("correlation_id is required for synthetic.exchange_observe.")
                wait_s = max(0.05, min(15.0, float(params.get("wait_s") or 1.0)))
                deadline = time.monotonic() + wait_s
                found_msg: dict[str, Any] | None = None
                while time.monotonic() < deadline:
                    if cancel_ev.is_set():
                        state, outcome, exit_code, error_msg = "cancelled", "cancelled", 130, "Cancelled cooperatively."
                        break
                    msg = (self._exchange_read().get("messages") or {}).get(cid)
                    if isinstance(msg, dict):
                        found_msg = msg
                        break
                    time.sleep(0.05)
                if state != "cancelled":
                    if found_msg is not None:
                        observation.update({
                            "returned": True,
                            "observed": True,
                            "correlation_id": cid,
                            "observed_payload": found_msg,
                        })
                        if params.get("artifact_filename"):
                            raw_name = str(params["artifact_filename"]).strip()
                            if SAFE_FILENAME_RE.match(raw_name):
                                out_dir = (self.artifacts_dir / job_id).resolve()
                                out_dir.mkdir(parents=True, exist_ok=True)
                                art_bytes = (
                                    f"[SYNTHETIC EXCHANGE OBSERVATION — NOT PHYSICAL HARDWARE]\n"
                                    f"observer_node_id: {self.node_id}\n"
                                    f"observer_pid: {self.pid}\n"
                                    f"observer_device_id: {device_id}\n"
                                    f"correlation_id: {cid}\n"
                                    f"observed_sender_host: {found_msg.get('sender_host_id')}\n"
                                    f"observed_sender_pid: {found_msg.get('sender_pid')}\n"
                                    f"observed_message: {found_msg.get('message')}\n"
                                ).encode("utf-8")
                                (out_dir / raw_name).write_bytes(art_bytes)
                                artifacts.append({
                                    "name": raw_name,
                                    "kind": "Log",
                                    "sha256": _sha256_bytes(art_bytes),
                                    "byte_size": len(art_bytes),
                                })
                    else:
                        state = "failed"
                        outcome = "failed"
                        exit_code = 1
                        error_msg = f"Message {cid!r} was not observed within {wait_s:.2f}s."
                        observation.update({
                            "returned": False,
                            "observed": False,
                            "correlation_id": cid,
                        })

            if fault == "exit_after_execute_before_reply":
                marker_raw = str(params.get("side_effect_marker") or "").strip()
                if marker_raw:
                    # Strictly confine marker file inside node workdir so tests cannot write elsewhere.
                    safe_marker = Path(marker_raw).name
                    (self.workdir / safe_marker).write_text(
                        f"side_effect_completed job_id={job_id} pid={self.pid}\n", encoding="utf-8"
                    )
                with self._lock:
                    rec = self._jobs_by_id[job_id]
                    rec["state"] = "uncertain"
                    rec["execution_outcome"] = "uncertain"
                    rec["error"] = "Simulated fault: node exited after side effect before replying."
                    rec["observation"] = observation
                    rec["artifacts"] = artifacts
                    rec["source_finished_at"] = _utc_now(clock_offset_ms)
                    self._save_job_locked(rec)
                os._exit(99)
        except ConnectionResetError as exc:
            state = "uncertain"
            outcome = "uncertain"
            exit_code = 1
            error_msg = f"{type(exc).__name__}: {exc}"
        except Exception as exc:
            state = "failed"
            outcome = "failed"
            exit_code = 1
            error_msg = f"{type(exc).__name__}: {exc}"

        with self._lock:
            rec = self._jobs_by_id[job_id]
            if rec.get("state") == "cancelled" or cancel_ev.is_set():
                # Preserve cooperative cancellation; never overwrite cancelled back to passed.
                rec["state"] = "cancelled"
                rec["execution_outcome"] = "cancelled"
                rec["exit_code"] = 130
                if not rec.get("error"):
                    rec["error"] = "Cancelled cooperatively by controller."
                rec["observation"] = observation
                rec["artifacts"] = artifacts
                rec["source_finished_at"] = rec.get("source_finished_at") or _utc_now(clock_offset_ms)
            else:
                rec["state"] = state
                rec["execution_outcome"] = outcome
                rec["exit_code"] = exit_code
                rec["observation"] = observation
                rec["error"] = error_msg
                rec["artifacts"] = artifacts
                rec["source_finished_at"] = _utc_now(clock_offset_ms)
            self._save_job_locked(rec)
            self._append_event_locked(
                "job.completed",
                {
                    "job_id": job_id,
                    "scenario_run_id": rec.get("scenario_run_id", ""),
                    "step_id": rec.get("step_id", ""),
                    "device_id": rec.get("device_id", ""),
                    "state": rec.get("state", ""),
                    "execution_outcome": rec.get("execution_outcome", ""),
                    "mission_sha256": rec.get("mission_sha256", ""),
                },
            )

    @staticmethod
    def _sleep_interruptible(seconds: float, cancel_ev: threading.Event) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if cancel_ev.is_set():
                return True
            remaining = deadline - time.monotonic()
            time.sleep(min(0.05, max(0.0, remaining)))
        return cancel_ev.is_set()

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._jobs_by_id.get(job_id)
            return dict(rec) if rec is not None else None

    def cancel_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._jobs_by_id.get(job_id)
            if rec is None:
                return None
            ev = self._cancel_events.get(job_id)
            if ev is not None:
                ev.set()
            if rec["state"] in {"pending", "running"}:
                rec["state"] = "cancelled"
                rec["execution_outcome"] = "cancelled"
                rec["exit_code"] = 130
                rec["error"] = "Cancelled cooperatively by controller."
                rec["source_finished_at"] = _utc_now(int(rec.get("reported_clock_offset_ms") or 0))
                self._save_job_locked(rec)
                self._append_event_locked(
                    "job.cancelled",
                    {
                        "job_id": job_id,
                        "scenario_run_id": rec.get("scenario_run_id", ""),
                        "device_id": rec.get("device_id", ""),
                        "mission_sha256": rec.get("mission_sha256", ""),
                    },
                )
            return dict(rec)

    def read_artifact(self, job_id: str, filename: str) -> tuple[bytes, str] | None:
        if not SAFE_ID_RE.match(job_id) or not SAFE_FILENAME_RE.match(filename):
            raise ValueError("Invalid job_id or artifact filename.")
        job_dir = (self.artifacts_dir / job_id).resolve()
        target = (job_dir / filename).resolve()
        if not target.is_relative_to(job_dir) or not target.is_file() or target.is_symlink():
            return None
        ctype = "text/plain; charset=utf-8" if filename.endswith((".txt", ".log", ".gtl", ".json", ".jsonl", ".csv")) else "application/octet-stream"
        return target.read_bytes(), ctype


class _BoundedTLSThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that bounds concurrency and runs TLS handshakes on worker threads."""

    daemon_threads = True
    allow_reuse_address = os.name != "nt"
    block_on_close = False

    def __init__(
        self,
        server_address: tuple[str, int],
        RequestHandlerClass: Any,
        *,
        ssl_context: ssl.SSLContext | None = None,
        max_concurrent_connections: int = 32,
        tls_handshake_timeout_s: float = 5.0,
        request_timeout_s: float = 30.0,
    ) -> None:
        self._ssl_context = ssl_context
        self._max_concurrent_connections = max(1, int(max_concurrent_connections))
        self._tls_handshake_timeout_s = max(0.1, float(tls_handshake_timeout_s))
        self._request_timeout_s = max(0.5, float(request_timeout_s))
        self.request_queue_size = max(16, self._max_concurrent_connections)
        self._conn_sem = threading.BoundedSemaphore(self._max_concurrent_connections)
        self._stats_lock = threading.Lock()
        self.active_connections = 0
        self.rejected_connections = 0
        super().__init__(server_address, RequestHandlerClass)

    def shutdown_request(self, request: Any) -> None:
        try:
            request.shutdown(socket.SHUT_WR)
        except (OSError, ValueError):
            pass
        try:
            request.close()
        except (OSError, ValueError):
            pass

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ssl.SSLError, TimeoutError)):
            return
        super().handle_error(request, client_address)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._conn_sem.acquire(blocking=False):
            with self._stats_lock:
                self.rejected_connections += 1
            self.shutdown_request(request)
            return
        with self._stats_lock:
            self.active_connections += 1
        t = threading.Thread(
            target=self.process_request_thread,
            args=(request, client_address),
            daemon=True,
        )
        try:
            t.start()
        except Exception:
            with self._stats_lock:
                self.active_connections = max(0, self.active_connections - 1)
            self.shutdown_request(request)
            self._conn_sem.release()
            raise

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        active_request = request
        try:
            if self._ssl_context is not None:
                try:
                    tls_sock = self._ssl_context.wrap_socket(
                        active_request,
                        server_side=True,
                        do_handshake_on_connect=False,
                    )
                    active_request = tls_sock
                    active_request.settimeout(self._tls_handshake_timeout_s)
                    active_request.do_handshake()
                except (ssl.SSLError, TimeoutError, OSError):
                    return
            active_request.settimeout(self._request_timeout_s)
            self.finish_request(active_request, client_address)
        except Exception:
            self.handle_error(active_request, client_address)
        finally:
            self.shutdown_request(active_request)
            with self._stats_lock:
                self.active_connections = max(0, self.active_connections - 1)
            self._conn_sem.release()


def build_http_server(
    host: str,
    port: int,
    runtime: RemoteNodeRuntime,
    *,
    ssl_context: ssl.SSLContext | None = None,
    max_concurrent_connections: int = 32,
    tls_handshake_timeout_s: float = 5.0,
    request_timeout_s: float = 30.0,
) -> ThreadingHTTPServer:
    class _NodeHandler(BaseHTTPRequestHandler):
        server_version = "PumaCanvasRemoteNode/0.2"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, obj: Any, status: int = 200) -> None:
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _has_valid_bearer(self) -> bool:
            if not runtime.auth_token:
                return False
            hdr = str(self.headers.get("Authorization") or "")
            if not hdr.startswith("Bearer "):
                return False
            supplied = hdr[7:].strip()
            return bool(supplied) and hmac.compare_digest(supplied, runtime.auth_token)

        def _authorized(self) -> bool:
            if not runtime.auth_token:
                return True
            return self._has_valid_bearer()

        def _read_json(self, *, allow_empty: bool = False) -> tuple[dict[str, Any] | None, str, int]:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return None, "Invalid Content-Length header.", 400
            if length < 0 or length > MAX_REQUEST_BYTES:
                return None, f"Request body exceeds {MAX_REQUEST_BYTES} byte limit.", 413
            if length == 0 and allow_empty:
                return {}, "", 200
            raw = self.rfile.read(length) if length else b"{}"
            try:
                obj = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                return None, "Malformed JSON request body.", 400
            if not isinstance(obj, dict):
                return None, "Request JSON must be an object.", 400
            return obj, "", 200

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            if path == "/health":
                self._send_json(runtime.health(minimal=not self._has_valid_bearer()), 200)
                return
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, 401)
                return
            if path == "/capabilities":
                self._send_json(
                    probe_host_capabilities(
                        platform_target=runtime.platform_target if runtime.platform_target in {"android", "ios"} else "ios",
                        host_os_override=runtime._host_os_override,
                    ),
                    200,
                )
                return
            if path == "/v1/events":
                q = parse_qs(parsed.query)
                try:
                    limit = int((q.get("limit") or ["200"])[0])
                    since_seq = int((q.get("since_seq") or ["0"])[0])
                except ValueError:
                    self._send_json({"error": "limit and since_seq must be integers."}, 400)
                    return
                self._send_json(runtime.list_events(limit=limit, since_seq=since_seq), 200)
                return
            m_art = re.fullmatch(r"/v1/jobs/([^/]+)/artifacts/([^/]+)", path)
            if m_art:
                jid = unquote(m_art.group(1))
                fname = unquote(m_art.group(2))
                try:
                    res = runtime.read_artifact(jid, fname)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, 400)
                    return
                if res is None:
                    self._send_json({"error": "Artifact not found."}, 404)
                    return
                data, ctype = res
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(data)
                return
            m_job = re.fullmatch(r"/v1/jobs/([^/]+)", path)
            if m_job:
                jid = unquote(m_job.group(1))
                rec = runtime.get_job(jid)
                if rec is None:
                    self._send_json({"error": "Job not found."}, 404)
                    return
                self._send_json(rec, 200)
                return
            self._send_json({"error": "Not found."}, 404)

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, 401)
                return
            if path == "/qualify":
                raw_len = int(self.headers.get("Content-Length") or "0") if str(self.headers.get("Content-Length") or "").isdigit() else -1
                if raw_len > 0:
                    ctype = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                    if ctype != "application/json":
                        self._send_json({"error": "Content-Type must be application/json."}, 415)
                        return
                body, err, code = self._read_json(allow_empty=True)
                if body is None:
                    self._send_json({"error": err}, code)
                    return
                pf = str(body.get("platform_filter") or "")
                try:
                    packet = runtime.qualify(platform_filter=pf)
                except ValueError as exc:
                    self._send_json({"error": str(exc)}, 400)
                    return
                self._send_json(packet, 200)
                return
            if path == "/v1/leases":
                ctype = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._send_json({"error": "Content-Type must be application/json."}, 415)
                    return
                body, err, code = self._read_json()
                if body is None:
                    self._send_json({"error": err}, code)
                    return
                res, status = runtime.acquire_lease(body)
                self._send_json(res, status)
                return
            m_reconcile = re.fullmatch(r"/v1/leases/([^/]+)/reconcile", path)
            if m_reconcile:
                ctype = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._send_json({"error": "Content-Type must be application/json."}, 415)
                    return
                body, err, code = self._read_json()
                if body is None:
                    self._send_json({"error": err}, code)
                    return
                lid = unquote(m_reconcile.group(1))
                res, status = runtime.reconcile_lease(lid, body)
                self._send_json(res, status)
                return
            if path == "/v1/jobs":
                ctype = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
                if ctype != "application/json":
                    self._send_json({"error": "Content-Type must be application/json."}, 415)
                    return
                body, err, code = self._read_json()
                if body is None:
                    self._send_json({"error": err}, code)
                    return
                rec, _dedup, status = runtime.submit_job(body)
                self._send_json(rec, status)
                return
            m_cancel = re.fullmatch(r"/v1/jobs/([^/]+)/cancel", path)
            if m_cancel:
                jid = unquote(m_cancel.group(1))
                rec = runtime.cancel_job(jid)
                if rec is None:
                    self._send_json({"error": "Job not found."}, 404)
                    return
                self._send_json(rec, 200)
                return
            self._send_json({"error": "Not found."}, 404)

        def do_DELETE(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if not self._authorized():
                self._send_json({"error": "Unauthorized"}, 401)
                return
            m_lease = re.fullmatch(r"/v1/leases/([^/]+)", path)
            if m_lease:
                lid = unquote(m_lease.group(1))
                res, status = runtime.release_lease(lid)
                self._send_json(res, status)
                return
            self._send_json({"error": "Not found."}, 404)

    return _BoundedTLSThreadingHTTPServer(
        (host, port),
        _NodeHandler,
        ssl_context=ssl_context,
        max_concurrent_connections=max_concurrent_connections,
        tls_handshake_timeout_s=tls_handshake_timeout_s,
        request_timeout_s=request_timeout_s,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PUMA Canvas portable remote execution node (experimental).")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address (loopback-only by default).")
    parser.add_argument("--port", type=int, default=0, help="TCP port (0 selects a free port).")
    parser.add_argument("--node-id", required=True, help="Stable execution host identifier.")
    parser.add_argument("--platform", default="ios", choices=["ios", "android", "windows", "macos", "linux"])
    parser.add_argument("--workdir", type=Path, required=True, help="Dedicated writable node work directory.")
    parser.add_argument("--token-env", default="PUMA_NODE_TOKEN", help="Environment variable holding optional bearer token.")
    parser.add_argument("--tls-cert", type=Path, default=None, help="Optional PEM server certificate path for TLS 1.2+.")
    parser.add_argument("--tls-key", type=Path, default=None, help="Optional PEM server private key path for TLS 1.2+.")
    parser.add_argument("--allow-non-loopback", action="store_true", help="Explicitly permit non-loopback bind (requires token).")
    parser.add_argument("--allow-fault-injection", action="store_true", help="Enable test-only fault injection modes.")
    parser.add_argument("--enable-native-ios", action="store_true", help="Opt-in native iOS execution (Darwin and qualified doctor checks only).")
    parser.add_argument("--exchange-file", type=Path, default=None, help="Shared synthetic exchange spool JSON file for cross-process demo.")
    args = parser.parse_args(argv)

    token = str(os.environ.get(args.token_env) or "").strip() if args.token_env else ""
    if bool(args.tls_cert) != bool(args.tls_key):
        parser.error("Both --tls-cert and --tls-key must be supplied together.")
    if args.tls_cert and not token:
        parser.error("TLS mode (--tls-cert/--tls-key) requires a non-empty auth token env var.")
    if not _is_loopback_host(args.host):
        if not args.allow_non_loopback or not token:
            parser.error("Non-loopback bind requires both --allow-non-loopback and a non-empty auth token env var.")

    ssl_ctx: ssl.SSLContext | None = None
    tls_cert_fp = ""
    if args.tls_cert and args.tls_key:
        try:
            ssl_ctx = build_ssl_context(args.tls_cert, args.tls_key)
            tls_cert_fp = cert_sha256_fingerprint(args.tls_cert)
        except Exception as exc:
            parser.error(f"Failed to configure TLS: {exc}")

    try:
        runtime = RemoteNodeRuntime(
            node_id=args.node_id,
            platform_target=args.platform,
            workdir=args.workdir,
            auth_token=token,
            allow_fault_injection=args.allow_fault_injection,
            exchange_file=args.exchange_file,
            tls_enabled=ssl_ctx is not None,
            tls_cert_sha256=tls_cert_fp,
            enable_native_ios=args.enable_native_ios,
        )
    except RuntimeError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    server = build_http_server(args.host, args.port, runtime, ssl_context=ssl_ctx)
    bound_host, bound_port = server.server_address[:2]
    scheme = "https" if ssl_ctx is not None else "http"
    info = {
        "event": "ready",
        "contract": CONTRACT_VERSION,
        "supported_contracts": list(SUPPORTED_CONTRACTS),
        "node_id": runtime.node_id,
        "pid": runtime.pid,
        "host_boot_id": runtime.host_boot_id,
        "platform": runtime.platform_target,
        "url": f"{scheme}://{bound_host}:{bound_port}",
        "host_os": _platform.system(),
        "tls_enabled": ssl_ctx is not None,
        "tls_cert_sha256": tls_cert_fp,
        "native_ios_enabled": runtime.native_ios_enabled,
    }
    print(json.dumps(info), flush=True)
    try:
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
