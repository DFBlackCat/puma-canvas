"""Standalone native iOS Safari smoke harness for PUMA Canvas.

Uses pure Python standard-library imports at module load time so non-Darwin
hosts can import, validate, and emit honest ``pending_physical_hardware``
packets without installing or importing iOS-only dependencies.

When executed on macOS with verified Xcode, Appium XCUITest, and WebDriverAgent
prerequisites, this module lazily imports the verified pinned ``pumapy==7.1.0``
API (``puma.apps.ios.safari.Safari``) targeting ``com.apple.mobilesafari``
(``@supported_version("26.2")``), invokes ``visit_url_new_tab(url_string)``,
separates the 4 observable execution stages from the 5 epistemic levels,
writes local raw logs under ``<output_dir>/raw/`` and redacted shareable
artefacts (``smoke_result.json``, ``smoke_report.md``, ``SHA256SUMS.txt``)
under ``<output_dir>/shareable/``, and always tears down the WebDriver session
in a ``finally`` block.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import logging
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

SCHEMA_VERSION = "canvas.ios-smoke/2"
SAFARI_BUNDLE_ID = "com.apple.mobilesafari"
SAFARI_SUPPORTED_VERSION = "26.2"
PINNED_PUMA_VERSION = "7.1.0"
DEFAULT_APPIUM_URL = "http://127.0.0.1:4723"
DEFAULT_SMOKE_URL = "https://example.com/"
VALID_EXECUTION_SCOPES = frozenset({"native_puma", "canvas_local", "canvas_remote"})

_IOS_PERMISSION_ALLOW_LABELS = frozenset(
    {"allow while using app", "allow full access", "allow", "ok"}
)
_GRANT_XPATH_RE = re.compile(
    r"(?i)(permission_allow|permissioncontroller|@text=['\"]allow|@text=['\"]grant)"
)
_PASS_STATUSES = frozenset({"pass", "passed", "ok"})
_FAIL_STATUSES = frozenset({"fail", "failed", "error", "blocked_prerequisites", "blocked"})
_PENDING_STATUSES = frozenset({"pending_physical_hardware", "pending", "skipped", "not_run"})

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_MARKER_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}$")

# Fallback / pre-pass scrubbing rules so filenames, nested error dicts, LAN IPs
# adjacent to underscores, and raw device IDs are never leaked in shareable/.
_SECRET_KEY_RE = re.compile(
    r"(?:token|password|passwd|passphrase|secret|api_?key|cookie|credential|authorization|private_?key|session[_-]?id|bearer)",
    re.IGNORECASE,
)
_RAW_DEVICE_KEY_RE = re.compile(
    r"^(?:udid|device_?udid|udid_?redacted|udid_?sha256|serial|serial_?number|device_?serial|adb_?serial|handset_?serial|imei|device_?ref_?salt)$",
    re.IGNORECASE,
)
_INLINE_SECRET_RE = re.compile(
    r"""(?i)(^|[\s,;"'&?(\[/_-])([A-Za-z0-9_.-]*(?:token|password|passwd|passphrase|secret|api[_-]?key|cookie|credential|authorization|private[_-]?key|session[_-]?id))\s*([:=])\s*(?:"[^"]*"|'[^']*'|[^\s,;"'&)\]/\\]+)""",
)
_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{6,}")
_BASIC_AUTH_RE = re.compile(r"(?i)\b(Basic\s+)[A-Za-z0-9+/=]{6,}")
_URL_USERINFO_RE = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)([^/\s:@?#]+):([^/\s@?#]+)@")
_WIN_WORKTREE_RE = re.compile(r"(?i)[A-Z]:[\\/]+Dev[\\/]+[^\s\"'<>|:,;)]+")
_WIN_USER_HOME_RE = re.compile(r"(?i)[A-Z]:[\\/]+Users[\\/]+[^\\/:*?\"<>|\r\n]+(?P<rest>(?:[\\/][^\s\"'<>|:,;)]*)?)")
_POSIX_USER_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[^/\s\"'<>|:,;)]+(?P<rest>(?:/[^\s\"'<>|:,;)]*)?)")
_PRIVATE_LAN_IPV4_RE = re.compile(
    r"(?<!\d)(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?!\d)"
)
_PRIVATE_LAN_IPV6_RE = re.compile(
    r"(?i)(?<![0-9a-f:])(?:fe80|fc[0-9a-f]{2}|fd[0-9a-f]{2}):[0-9a-f:]{1,39}(?:%[0-9a-z._-]+)?(?![0-9a-f:])"
)
_IOS_MODERN_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
_IOS_LEGACY_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{40}(?![0-9A-Fa-f])")
_HASH_KEY_RE = re.compile(r"(?:sha256|digest|hash|commit|revision|fingerprint)", re.IGNORECASE)
_TEAM_ID_KV_RE = re.compile(
    r"""(?i)\b(DEVELOPMENT_TEAM|team[_ -]?id|team)\s*([:=]\s*|\s+)["']?(?=[A-Z0-9]{10}\b)(?=[A-Z0-9]*\d)[A-Z0-9]{10}["']?"""
)
_SIGNING_IDENTITY_RE = re.compile(
    r"(?i)\b(?:Apple\s+(?:Development|Distribution)|iPhone\s+(?:Developer|Distribution))\s*:[^\r\n\"';]*(?:\([A-Z0-9]{10}\))?"
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _read_canvas_version() -> str:
    version_file = _repo_root() / "VERSION"
    try:
        text = version_file.read_text(encoding="utf-8").strip()
        return text or "unknown"
    except OSError:
        return "unknown"


def _read_git_revision(explicit: str | None = None, *, runner_fn: Callable[..., Any] | None = None) -> str:
    if explicit is not None and str(explicit).strip():
        return str(explicit).strip()
    ok, out = _run_readonly_cmd(
        ["git", "-C", str(_repo_root()), "rev-parse", "HEAD"],
        runner_fn=runner_fn,
        timeout=5.0,
    )
    if ok and out:
        return out.splitlines()[0].strip()
    return "unknown"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(text: str) -> str:
    return _sha256_bytes(text.encode("utf-8"))


def _compute_device_ref(udid: str, *, salt: str | None = None) -> str:
    """Return a salted pseudonymous device reference (``dev-<12hex>``); never reveals the raw UDID."""
    cleaned = str(udid or "").strip()
    if not cleaned:
        return "dev-missing"
    eff_salt = salt if salt is not None else (os.environ.get("PUMA_DEVICE_REF_SALT") or secrets.token_hex(16))
    digest = hashlib.sha256(f"{eff_salt}\x00{cleaned}".encode("utf-8")).hexdigest()
    return f"dev-{digest[:12]}"


def _redact_udid(udid: str) -> str:
    cleaned = str(udid or "").strip()
    if not cleaned:
        return "missing"
    if len(cleaned) <= 6:
        return "***"
    return f"...{cleaned[-6:]}"


def _generate_run_marker(prefix: str = "PUMA") -> str:
    try:
        from puma_canvas import local_test_page

        return local_test_page.generate_run_marker(prefix)
    except Exception:
        safe_prefix = re.sub(r"[^A-Za-z0-9._-]+", "-", str(prefix or "PUMA")).strip("-.") or "PUMA"
        return f"{safe_prefix}-{secrets.token_hex(6).upper()}"


def _validate_run_marker(marker: str) -> str:
    cleaned = str(marker or "").strip()
    if not _SAFE_MARKER_RE.fullmatch(cleaned):
        raise ValueError(
            "run_marker must be 4-80 characters containing only ASCII letters, digits, '.', '_', or '-'."
        )
    return cleaned


def _validate_execution_scope(scope: str) -> str:
    cleaned = str(scope or "native_puma").strip().lower()
    if cleaned not in VALID_EXECUTION_SCOPES:
        raise ValueError(
            f"execution_scope must be one of {sorted(VALID_EXECUTION_SCOPES)}, got {scope!r}."
        )
    return cleaned


def _safe_url_for_log(url: str) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if not parsed.scheme or not parsed.hostname:
        return "invalid-url"
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    if _PRIVATE_LAN_IPV4_RE.fullmatch(parsed.hostname) or _PRIVATE_LAN_IPV6_RE.fullmatch(parsed.hostname):
        host = "<LAN_IP>"
    port = f":{parsed.port}" if parsed.port else ""
    path = _scrub_text_literal(parsed.path or "/", extra_literals=())
    return f"{parsed.scheme}://{host}{port}{path}"


def _validate_http_url(url: str, *, label: str) -> str:
    cleaned = str(url or "").strip()
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError(f"{label} must be an http:// or https:// URL.")
    return cleaned


def _scrub_text_literal(
    value: str,
    *,
    extra_literals: tuple[str, ...] = (),
    key_name: str = "",
) -> str:
    text = str(value)
    for lit in extra_literals:
        if lit and len(lit) >= 4:
            text = re.sub(re.escape(lit), "<DEVICE_ID>", text, flags=re.IGNORECASE)
    text = _BEARER_RE.sub(r"\1[REDACTED]", text)
    text = _BASIC_AUTH_RE.sub(r"\1[REDACTED]", text)
    text = _URL_USERINFO_RE.sub(r"\1<USER>:[REDACTED]@", text)
    text = _INLINE_SECRET_RE.sub(r"\1\2\3[REDACTED]", text)
    text = _WIN_WORKTREE_RE.sub("<DEV_WORKSPACE>", text)
    text = _WIN_USER_HOME_RE.sub(
        lambda m: "<USER_HOME>" + (m.group("rest") or "").replace("\\", "/"),
        text,
    )
    text = _POSIX_USER_HOME_RE.sub(
        lambda m: "<USER_HOME>" + (m.group("rest") or ""),
        text,
    )
    text = _PRIVATE_LAN_IPV4_RE.sub("<LAN_IP>", text)
    text = _PRIVATE_LAN_IPV6_RE.sub("<LAN_IP>", text)
    text = _SIGNING_IDENTITY_RE.sub("<SIGNING_IDENTITY>", text)
    text = _TEAM_ID_KV_RE.sub(r"\1\2<TEAM_ID>", text)
    text = _IOS_MODERN_UDID_RE.sub("<DEVICE_ID>", text)
    if not _HASH_KEY_RE.search(key_name):
        text = _IOS_LEGACY_UDID_RE.sub("<DEVICE_ID>", text)
    return text


def _pre_scrub_value(
    value: Any,
    *,
    extra_literals: tuple[str, ...],
    key_name: str = "",
) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for raw_k, raw_v in value.items():
            k = str(raw_k)
            safe_k = _scrub_text_literal(k, extra_literals=extra_literals, key_name=k)
            if _RAW_DEVICE_KEY_RE.fullmatch(k):
                # Never expose raw UDID, last-6 UDID, unsalted UDID SHA-256, or salt in shareable/.
                continue
            if _SECRET_KEY_RE.search(k):
                out[safe_k] = "[REDACTED]"
            else:
                out[safe_k] = _pre_scrub_value(raw_v, extra_literals=extra_literals, key_name=k)
        return out
    if isinstance(value, (list, tuple)):
        return [_pre_scrub_value(item, extra_literals=extra_literals, key_name=key_name) for item in value]
    if isinstance(value, Path):
        return _scrub_text_literal(str(value), extra_literals=extra_literals, key_name=key_name)
    if isinstance(value, str):
        return _scrub_text_literal(value, extra_literals=extra_literals, key_name=key_name)
    return value


def _scrub_for_shareable(
    payload: dict[str, Any],
    *,
    raw_udid: str,
    device_ref_salt: str | None = None,
    extra_literals: tuple[str, ...] = (),
) -> tuple[dict[str, Any], str, dict[str, int]]:
    """Scrub a smoke payload for ``shareable/`` using ``doctor_remediation.export_sanitised_bundle``."""
    literals: list[str] = [x for x in (raw_udid, device_ref_salt or "", *extra_literals) if x and len(x) >= 4]
    # Also strip the last-6 UDID tail only when it is long enough to avoid clobbering ordinary text.
    if raw_udid and len(raw_udid) >= 10:
        literals.append(raw_udid[-6:])
    lit_tuple = tuple(sorted(set(literals), key=len, reverse=True))

    pre_scrubbed = _pre_scrub_value(payload, extra_literals=lit_tuple)
    redaction_counts: dict[str, int] = {}
    sanitised_report = pre_scrubbed
    sanitised_sha256 = _sha256_text(json.dumps(sanitised_report, sort_keys=True, separators=(",", ":"), ensure_ascii=False))

    try:
        from puma_canvas import doctor_remediation

        bundle = doctor_remediation.export_sanitised_bundle(pre_scrubbed, output_path=None)
        if isinstance(bundle, dict) and isinstance(bundle.get("report"), dict):
            # Re-run literal scrub on top in case doctor_remediation leaves any edge case untouched.
            sanitised_report = _pre_scrub_value(bundle["report"], extra_literals=lit_tuple)
            redaction_counts = dict(bundle.get("redaction_counts") or {})
            sanitised_sha256 = _sha256_text(
                json.dumps(sanitised_report, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            )
    except Exception:
        pass

    return sanitised_report, sanitised_sha256, redaction_counts


def _assess_reachability(
    url: str,
    *,
    target_is_physical_device: bool,
    target_is_simulator: bool,
) -> dict[str, Any]:
    try:
        from puma_canvas import local_test_page

        return local_test_page.assess_url_reachability(
            url,
            target_is_physical_device=target_is_physical_device,
            target_is_simulator=target_is_simulator,
        )
    except Exception:
        return {
            "url": _safe_url_for_log(url),
            "address_class": "unknown",
            "reachable_from_host": None,
            "reachable_from_device_assumed": False,
            "internet_required": None,
            "warnings": ["Reachability assessment helper unavailable; device reachability is not assumed."],
        }


def _collect_host_info(host_platform: str) -> dict[str, Any]:
    try:
        mac_ver = list(platform.mac_ver())
    except Exception:
        mac_ver = ["", ["", "", ""], ""]
    return {
        "sys_platform": host_platform,
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "mac_ver": mac_ver,
        "python_version": platform.python_version(),
        "python_executable_name": Path(sys.executable).name if sys.executable else "",
    }


def _run_readonly_cmd(
    cmd: list[str],
    *,
    runner_fn: Callable[..., Any] | None = None,
    timeout: float = 10.0,
) -> tuple[bool, str]:
    exec_fn = runner_fn or subprocess.run
    try:
        proc = exec_fn(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"{type(exc).__name__}: {exc}"
    rc = getattr(proc, "returncode", 1)
    out = (getattr(proc, "stdout", "") or "").strip()
    err = (getattr(proc, "stderr", "") or "").strip()
    if rc != 0:
        return False, err or out or f"exit {rc}"
    return True, out


def _collect_versions(
    *,
    host_platform: str,
    which_fn: Callable[[str], str | None],
    runner_fn: Callable[..., Any] | None = None,
) -> dict[str, str | None]:
    versions: dict[str, str | None] = {
        "canvas": _read_canvas_version(),
        "puma": None,
        "appium": None,
        "xcuitest": None,
        "xcode": None,
    }
    try:
        versions["puma"] = importlib.metadata.version("pumapy")
    except Exception:
        versions["puma"] = None

    if host_platform == "darwin":
        if which_fn("xcodebuild"):
            ok, out = _run_readonly_cmd(["xcodebuild", "-version"], runner_fn=runner_fn)
            if ok and out:
                versions["xcode"] = out.splitlines()[0].strip()
        if which_fn("appium"):
            ok, out = _run_readonly_cmd(["appium", "--version"], runner_fn=runner_fn)
            if ok and out:
                versions["appium"] = out.splitlines()[0].strip()
            ok_drv, out_drv = _run_readonly_cmd(
                ["appium", "driver", "list", "--installed", "--json"],
                runner_fn=runner_fn,
            )
            if ok_drv and out_drv:
                try:
                    drv_map = json.loads(out_drv)
                    if isinstance(drv_map, dict) and isinstance(drv_map.get("xcuitest"), dict):
                        versions["xcuitest"] = str(drv_map["xcuitest"].get("version") or "installed")
                except json.JSONDecodeError:
                    versions["xcuitest"] = None
    return versions


def _default_appium_status_probe(appium_url: str, timeout: float = 3.0) -> dict[str, Any]:
    status_url = f"{appium_url.rstrip('/')}/status"
    try:
        with urllib.request.urlopen(status_url, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        payload = json.loads(raw) if raw.strip() else {}
        val = payload.get("value") if isinstance(payload, dict) else {}
        ready = val.get("ready") if isinstance(val, dict) else None
        if ready is False:
            return {"reachable": True, "ready": False, "error": "Appium reported value.ready=false."}
        return {"reachable": True, "ready": True, "error": ""}
    except (OSError, urllib.error.URLError, ValueError, json.JSONDecodeError) as exc:
        return {"reachable": False, "ready": False, "error": f"{type(exc).__name__}: {exc}"}


def _quarantine_ios_popups(app: Any) -> list[str]:
    """Quarantine unconditional permission-granting handlers without modifying pinned puma/."""
    quarantined: list[str] = []

    def _matches(handler: Any) -> str | None:
        rec = list(getattr(handler, "recognize_xpaths", None) or [])
        dis = list(getattr(handler, "dismiss_xpaths", None) or [])
        btns = list(getattr(handler, "click_buttons", None) or [])
        joined = " ".join(str(item) for item in (rec + dis + btns))
        if _GRANT_XPATH_RE.search(joined):
            return joined[:80]
        if any(str(b).strip().casefold() in _IOS_PERMISSION_ALLOW_LABELS for b in btns):
            return joined[:80]
        return None

    try:
        import puma.state_graph.popup_handler as ph

        for list_name in ("known_android_popups", "known_ios_popups"):
            lst = getattr(ph, list_name, None)
            if isinstance(lst, list):
                kept = []
                for handler in lst:
                    hit = _matches(handler)
                    if hit is not None:
                        quarantined.append(f"{list_name}:{hit}")
                    else:
                        kept.append(handler)
                lst[:] = kept
    except Exception:
        pass

    app_popups = getattr(app, "app_popups", None)
    if isinstance(app_popups, list):
        kept_app = []
        for handler in app_popups:
            hit = _matches(handler)
            if hit is not None:
                quarantined.append(f"app_popup:{hit}")
            else:
                kept_app.append(handler)
        app_popups[:] = kept_app
    return quarantined


def _teardown_safari_session(app: Any, appium_url: str, udid: str) -> tuple[str, str]:
    """Quit the underlying Appium WebDriver session and evict any cached global driver entry."""
    status = "not_started"
    error = ""
    if app is not None:
        inner = getattr(app, "driver", None)
        raw_driver = getattr(inner, "driver", None)
        target = None
        if raw_driver is not None and callable(getattr(raw_driver, "quit", None)):
            target = raw_driver
        elif callable(getattr(app, "quit", None)):
            target = app
        elif inner is not None and callable(getattr(inner, "quit", None)):
            target = inner

        if target is None:
            status = "no_quit_method"
        else:
            try:
                target.quit()
                status = "quit_ok"
            except Exception as exc:
                status = "quit_failed"
                error = f"{type(exc).__name__}: {exc}"

    try:
        pd_mod = sys.modules.get("puma.state_graph.puma_driver")
        cache = getattr(pd_mod, "__drivers", None) if pd_mod is not None else None
        if isinstance(cache, dict):
            cache.pop(f"{appium_url}${udid}", None)
            cache.pop(f"{appium_url.rstrip('/')}${udid}", None)
    except Exception:
        pass
    return status, error


def _write_screenshot(
    app: Any,
    raw_dir: Path,
    name: str,
) -> dict[str, Any] | None:
    inner = getattr(app, "driver", None)
    raw_driver = getattr(inner, "driver", None)
    getter = getattr(raw_driver, "get_screenshot_as_png", None)
    if not callable(getter):
        return None
    try:
        png = getter()
    except Exception:
        return None
    if not isinstance(png, (bytes, bytearray)) or not png:
        return None
    data = bytes(png)
    out_path = raw_dir / name
    out_path.write_bytes(data)
    return {
        "name": name,
        "path": str(out_path),
        "sha256": _sha256_bytes(data),
        "byte_size": len(data),
    }


def _extract_device_metadata(app: Any, udid: str, *, device_ref: str) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "device_ref": device_ref,
        "udid_redacted": _redact_udid(udid),
        "udid_sha256": _sha256_text(udid) if udid else "",
        "model": None,
        "ios_version": None,
        "is_simulator": None,
        "app_version": None,
    }
    inner = getattr(app, "driver", None)
    if inner is None:
        return meta
    try:
        info_fn = getattr(inner, "_device_info", None)
        info = info_fn() if callable(info_fn) else {}
        if isinstance(info, dict):
            if "isSimulator" in info:
                meta["is_simulator"] = bool(info.get("isSimulator"))
            lockdown = info.get("lockdownInfo")
            if isinstance(lockdown, dict):
                meta["ios_version"] = lockdown.get("ProductVersion") or meta["ios_version"]
                meta["model"] = lockdown.get("ProductType") or lockdown.get("DeviceClass") or meta["model"]
            meta["model"] = meta["model"] or info.get("model")
    except Exception:
        pass
    try:
        ver_fn = getattr(inner, "get_app_version", None)
        if callable(ver_fn):
            meta["app_version"] = ver_fn(SAFARI_BUNDLE_ID)
    except Exception:
        pass
    return meta


def _normalise_outcome(res: dict[str, Any] | None) -> str:
    if not isinstance(res, dict):
        return "not_run"
    raw = str(res.get("status") or "").strip().lower()
    if raw in _PASS_STATUSES:
        return "pass"
    if raw in _PENDING_STATUSES:
        return "pending"
    if raw in _FAIL_STATUSES:
        return "fail"
    return "unknown"


def compare_native_and_canvas(
    native_res: dict[str, Any],
    canvas_res: dict[str, Any] | None,
) -> dict[str, Any]:
    """Classify native PUMA versus Canvas execution results without blaming the wrong layer."""
    native_state = _normalise_outcome(native_res)
    canvas_state = _normalise_outcome(canvas_res)

    if native_state == "pending":
        classification = "pending_physical_hardware"
        summary = "Native iOS smoke has not executed on hardware; Canvas comparison remains pending."
    elif native_state != "pass":
        classification = "native_failure_upstream_or_env"
        summary = (
            "Native pinned PUMA execution did not pass. Resolve the upstream selector, "
            "WebDriverAgent, signing, or host environment issue before attributing failure to Canvas."
        )
    elif canvas_res is None or canvas_state == "not_run":
        classification = "pending_physical_hardware"
        summary = "Native iOS smoke passed; Canvas comparison has not been executed yet."
    elif canvas_state == "pending":
        classification = "pending_physical_hardware"
        summary = "Native iOS smoke passed; Canvas comparison is still pending hardware execution."
    elif canvas_state == "pass":
        classification = "both_passed"
        summary = "Both native pinned PUMA Safari execution and Canvas execution passed."
    else:
        classification = "canvas_adapter_defect"
        summary = (
            "Native pinned PUMA Safari execution passed while Canvas execution failed; "
            "investigate the Canvas adapter, orchestration, or preflight layer."
        )

    native_marker = native_res.get("run_marker") if isinstance(native_res, dict) else None
    canvas_marker = canvas_res.get("run_marker") if isinstance(canvas_res, dict) else None
    markers_distinct: bool | None = None
    marker_warning = ""
    if native_marker and canvas_marker:
        markers_distinct = str(native_marker) != str(canvas_marker)
        if not markers_distinct:
            marker_warning = "Native and Canvas runs reused the same run_marker; use distinct markers to prevent cross-run false positives."

    return {
        "native_outcome": native_state,
        "canvas_outcome": canvas_state,
        "native_scope": native_res.get("execution_scope") if isinstance(native_res, dict) else None,
        "canvas_scope": canvas_res.get("execution_scope") if isinstance(canvas_res, dict) else None,
        "native_run_marker": native_marker,
        "canvas_run_marker": canvas_marker,
        "markers_distinct": markers_distinct,
        "marker_warning": marker_warning,
        "divergence_classification": classification,
        "summary": summary,
    }


def _operator_steps_for_non_darwin() -> list[str]:
    return [
        "Move to the Apple Silicon macOS host running Xcode, Appium with XCUITest, and Python 3.12 or newer.",
        "Collect read-only diagnostics: sw_vers -productVersion, platform.mac_ver(), SYSTEM_VERSION_COMPAT, /System/Library/CoreServices/SystemVersion.plist, python3 -m ensurepip --version, and pip show pumapy.",
        "Verify pumapy==7.1.0 is installed inside the Python 3.12 virtual environment.",
        "Run: python3 -m puma_canvas.ios_smoke --udid <UDID> --serve-test-page --bind-test-page <LAB_IP> --output <DIR> [--xcode-org-id <TEAM_ID> --xcode-signing-id \"Apple Development\" --updated-wda-bundle-id <BUNDLE_ID>]",
    ]


def _operator_steps_for_blocked_darwin(blockers: list[str]) -> list[str]:
    steps = [f"Resolve prerequisite blocker: {b}" for b in blockers]
    steps.extend(
        [
            "Confirm xcrun xctrace list devices lists the USB-connected iPhone (do not use devicectl identifiers).",
            "Confirm Appium loopback /status returns ready=true with the xcuitest driver installed.",
            "Re-run python3 -m puma_canvas.ios_smoke after resolving all blockers.",
        ]
    )
    return steps


def _build_desired_capabilities(
    *,
    udid: str,
    xcode_org_id: str | None = None,
    xcode_signing_id: str | None = None,
    updated_wda_bundle_id: str | None = None,
) -> dict[str, str]:
    caps: dict[str, str] = {"appium:udid": udid}
    if xcode_org_id:
        caps["appium:xcodeOrgId"] = xcode_org_id
    if xcode_signing_id:
        caps["appium:xcodeSigningId"] = xcode_signing_id
    if updated_wda_bundle_id:
        caps["appium:updatedWDABundleId"] = updated_wda_bundle_id
    return caps


def _rewrite_url_marker(url: str, old_marker: str, new_marker: str) -> str:
    if old_marker and new_marker and old_marker in url:
        return url.replace(old_marker, new_marker)
    return url


def _run_local_canvas_comparison(
    *,
    udid: str,
    url: str,
    native_marker: str,
    canvas_marker: str,
    appium_url: str,
    output_dir: Path,
    execution_scope: str,
    desired_capabilities: dict[str, str],
    host_platform: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Compile a single-step ios_safari visit_url_new_tab node and execute via action_runner.

    Always labels scope as cli_canvas_runner_comparison (never browser_ui_acceptance).
    """
    canvas_url = _rewrite_url_marker(url, native_marker, canvas_marker)
    base: dict[str, Any] = {
        "execution_scope": execution_scope,
        "comparison_mode": "cli_canvas_runner_comparison",
        "browser_ui_acceptance": False,
        "run_marker": canvas_marker,
        "action_id": "ios_safari.visit_url_new_tab",
        "target_url": _safe_url_for_log(canvas_url),
    }
    if dry_run or host_platform != "darwin":
        return {
            **base,
            "status": "pending_physical_hardware",
            "error": (
                "Dry-run requested; local CLI Canvas comparison was not executed."
                if dry_run
                else f"iOS Canvas comparison requires macOS (current host platform: {host_platform})."
            ),
        }

    try:
        import action_catalog
        import action_runner
        from puma_canvas.engine import compiler
        import workbench as wb
    except Exception as exc:
        return {
            **base,
            "status": "failed",
            "error": f"Failed to import local Canvas runner modules: {type(exc).__name__}: {exc}",
        }

    defs = action_catalog.definitions(wb.RESEARCH)
    if "ios_safari" not in defs:
        return {
            **base,
            "status": "blocked_prerequisites",
            "error": "PUMA action catalogue does not expose ios_safari; cannot compile local Canvas comparison node.",
        }

    device_id = "ios-smoke-compare-device"
    device_map = {
        device_id: {
            "id": device_id,
            "alias": "iOS Smoke Target",
            "serial": udid,
            "platform": "ios",
            "state": "device",
            "device_origin": "physical",
            "origin_provenance": "ios_discovery",
            "is_synthetic": False,
            "packages": [],
        }
    }
    node = {
        "id": "ios_smoke_safari_compare",
        "kind": "action",
        "app_id": "ios_safari",
        "action_id": "visit_url_new_tab",
        "label": "iOS Safari Smoke Comparison",
        "device_id": device_id,
        "inputs": {"url_string": canvas_url},
        "assertions": {"check": "manual", "target": "", "expected": "Open smoke marker URL in new Safari tab."},
        "policies": {"require_app_version": False},
    }
    scenario = {
        "id": f"scn-{canvas_marker}",
        "name": "iOS Safari CLI Comparison",
        "revision": 1,
        "seed": 1,
        "nodes": [node],
        "edges": [],
    }
    canvas_out = Path(output_dir) / "canvas_comparison"
    canvas_out.mkdir(parents=True, exist_ok=True)
    orig_wb_data = wb.DATA
    switched_wb_data = False
    try:
        if not (wb.DATA / "workbench.sqlite3").is_file():
            wb.DATA = (canvas_out / ".canvas_wb").resolve()
            wb.DATA.mkdir(parents=True, exist_ok=True)
            wb.setup()
            switched_wb_data = True
        compiled = compiler.compile_node_config(node, scenario, device_map, 1, include_ios_signing_env=False)
    except Exception as exc:
        if switched_wb_data:
            wb.DATA = orig_wb_data
        return {
            **base,
            "status": "failed",
            "error": f"Failed to compile ios_safari comparison node: {type(exc).__name__}: {exc}",
        }

    compiled["appium"] = appium_url
    ns_defaults = dict(compiled.get("native_session_defaults") or {})
    merged_caps = dict(ns_defaults.get("desired_capabilities") or {})
    for cap_k, cap_v in (desired_capabilities or {}).items():
        if cap_v:
            merged_caps[cap_k] = cap_v
    if merged_caps:
        ns_defaults["desired_capabilities"] = merged_caps
        compiled["native_session_defaults"] = ns_defaults

    saved_argv = list(sys.argv)
    try:
        # Honest fail-closed guard: unmocked local comparison requires an existing
        # registered, pledged physical iOS device in Canvas's workbench database
        # (never pass bogus flags that bypass require_qualified_physical_transport).
        from puma_canvas.test_device_registry import require_current_pledge

        has_qualified_profile = False
        if not switched_wb_data:
            with wb.transaction() as db:
                row = db.execute(
                    "SELECT id FROM devices WHERE serial = ? LIMIT 1",
                    (udid,),
                ).fetchone()
                if row:
                    try:
                        require_current_pledge(db, row["id"], serial=udid)
                        has_qualified_profile = True
                    except (PermissionError, LookupError):
                        has_qualified_profile = False
        if action_runner.main.__module__ == "action_runner" and not has_qualified_profile:
            return {
                **base,
                "status": "pending_qualified_canvas_profile",
                "exit_code": None,
                "output_dir": str(canvas_out),
                "error": (
                    "Local CLI comparison skipped because this UDID has no current "
                    "pledged Canvas profile in the active workbench database. "
                    "Run Safari via the Canvas UI (BR-05) instead."
                ),
            }
        sys.argv = [
            "action_runner",
            "--device", udid,
            "--output", str(canvas_out),
            "--confirm-synthetic",
            "--allow-ios-execution",
        ]
        rc = action_runner.main(compiled)
    except SystemExit as exc:
        code = exc.code
        rc = int(code) if isinstance(code, int) else 1
    except Exception as exc:
        return {
            **base,
            "status": "failed",
            "output_dir": str(canvas_out),
            "error": f"{type(exc).__name__}: {exc}",
        }
    finally:
        sys.argv = saved_argv
        if switched_wb_data:
            wb.DATA = orig_wb_data

    return {
        **base,
        "status": "passed" if rc == 0 else "failed",
        "exit_code": int(rc),
        "output_dir": str(canvas_out),
        "error": "" if rc == 0 else f"action_runner exited with code {rc}",
    }


def _default_safari_factory(
    udid: str,
    *,
    appium_server: str,
    desired_capabilities: dict[str, str],
) -> Any:
    from puma.apps.ios.safari.safari import Safari

    return Safari(
        udid,
        appium_server=appium_server,
        desired_capabilities=desired_capabilities,
    )


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _write_sha256sums(shareable_dir: Path) -> Path:
    lines: list[str] = []
    for entry in sorted(shareable_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_file() or entry.name == "SHA256SUMS.txt":
            continue
        lines.append(f"{_sha256_bytes(entry.read_bytes())}  {entry.name}")
    sums_path = shareable_dir / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return sums_path


def _stage_symbol(val: bool | None) -> str:
    if val is True:
        return "Confirmed (`true`)"
    if val is False:
        return "Not confirmed / failed (`false`)"
    return "Unconfirmed / pending (`null`)"


def _render_smoke_report_md(report: dict[str, Any], *, sanitised_sha256: str) -> str:
    """Render a concise British-English Markdown report strictly from the sanitised payload."""
    stages = report.get("stages") or {}
    ep = report.get("epistemic_stages") or {}
    runtime = report.get("runtime_identity") or {}
    cleanup = report.get("cleanup") or {}
    comp = report.get("comparison") or {}
    reach = report.get("reachability") or {}
    ev_refs = report.get("evidence_refs") or []
    blockers = report.get("blockers") or []
    warnings = reach.get("warnings") or []
    op_steps = report.get("operator_steps") or []

    status = str(report.get("status") or "unknown")
    status_label = {
        "pending_physical_hardware": "PENDING PHYSICAL HARDWARE",
        "blocked_prerequisites": "BLOCKED PREREQUISITES",
        "passed": "PASSED (AUTOMATION STEP RETURNED)",
        "failed": "FAILED",
    }.get(status, status.upper())

    lines: list[str] = [
        "# PUMA Canvas iOS Safari Smoke Report",
        "",
        f"- **Status:** {status_label} (`{status}`)",
        f"- **Execution scope:** `{report.get('execution_scope', 'native_puma')}`",
        f"- **Execution mode:** `{report.get('execution_mode', 'pending_physical_hardware')}`",
        f"- **Run marker:** `{report.get('run_marker', '')}`",
        f"- **Action ID:** `{report.get('action_id', '')}`",
        f"- **Retries:** {report.get('retries', 0)}",
        f"- **Device reference:** `{report.get('device_ref', 'dev-missing')}` (pseudonymous; raw UDID excluded)",
        f"- **OS / app version:** `{report.get('os_version') or 'unrecorded'}` / `{report.get('app_version') or 'unrecorded'}`",
        f"- **Started / finished (UTC):** `{report.get('started_at_utc', '')}` / `{report.get('finished_at_utc', '')}`",
        f"- **Git revision:** `{report.get('git_revision', 'unknown')}`",
        f"- **Runtime:** Python `{runtime.get('python_version', 'unknown')}`, Canvas `{runtime.get('canvas_version', 'unknown')}`, pumapy `{runtime.get('pumapy_version') or 'not installed'}`",
        f"- **Target URL (sanitised):** `{(report.get('safari_target') or {}).get('url', '')}`",
        f"- **Sanitised payload SHA-256:** `{sanitised_sha256}`",
        "",
        "## 1. Observable Execution Stages",
        "",
        "| Stage | State | Detail |",
        "| --- | --- | --- |",
    ]
    for key, label in (
        ("safari_launched", "1. Safari launched"),
        ("navigation_requested", "2. Navigation requested"),
        ("page_displayed", "3. Page displayed"),
        ("artefact_verified", "4. Artefact verified"),
    ):
        st = stages.get(key) or {}
        lines.append(f"| {label} | {_stage_symbol(st.get('confirmed'))} | {st.get('detail', '')} |")

    lines.extend(
        [
            "",
            "## 2. Five-Level Epistemic Separation",
            "",
            "| Epistemic level | Value |",
            "| --- | --- |",
        ]
    )
    for key, label in (
        ("intended", "1. Intended"),
        ("dispatched", "2. Dispatched"),
        ("reported_successful", "3. Reported successful (automation return)"),
        ("independently_observed", "4. Independently observed"),
        ("artefact_independently_verified", "5. Artefact independently verified (SHA-256)"),
    ):
        lines.append(f"| {label} | `{str(bool(ep.get(key))).lower()}` |")
    lines.append("")
    lines.append("> Automation return status alone never proves page display or artefact integrity (`automation_success_is_artefact_proof = false`).")
    lines.append("")

    lines.extend(
        [
            "## 3. Reachability & Cleanup",
            "",
            f"- **Address class:** `{reach.get('address_class', 'unknown')}`",
            f"- **Reachable from device assumed:** `{str(bool(reach.get('reachable_from_device_assumed', False))).lower()}`",
            f"- **Internet required:** `{reach.get('internet_required')}`",
            f"- **WebDriver teardown:** `{cleanup.get('teardown_status', 'not_started')}`",
            f"- **Test page stopped:** `{cleanup.get('test_page_stopped')}`",
        ]
    )
    if warnings:
        lines.append("")
        lines.append("### Reachability warnings")
        for w in warnings:
            lines.append(f"- {w}")

    lines.extend(
        [
            "",
            "## 4. Native vs Canvas Comparison",
            "",
            f"- **Classification:** `{comp.get('divergence_classification', 'pending_physical_hardware')}`",
            f"- **Summary:** {comp.get('summary', '')}",
        ]
    )
    canvas_obj = report.get("canvas") if isinstance(report.get("canvas"), dict) else {}
    if canvas_obj.get("comparison_mode"):
        lines.append(
            f"- **Comparison mode:** `{canvas_obj['comparison_mode']}` "
            f"(`browser_ui_acceptance = {str(bool(canvas_obj.get('browser_ui_acceptance', False))).lower()}`)"
        )
    if comp.get("marker_warning"):
        lines.append(f"- **Marker warning:** {comp['marker_warning']}")

    lines.extend(["", "## 5. Evidence References", ""])
    if ev_refs:
        lines.append("| Kind | Filename | Bytes | SHA-256 |")
        lines.append("| --- | --- | ---: | --- |")
        for ref in ev_refs:
            lines.append(
                f"| `{ref.get('kind', '')}` | `{ref.get('filename', '')}` | {ref.get('byte_size', '')} | `{ref.get('sha256', '')}` |"
            )
    else:
        lines.append("No verified shareable evidence references recorded.")

    if blockers:
        lines.extend(["", "## 6. Blockers", ""])
        for b in blockers:
            lines.append(f"- {b}")

    if op_steps:
        lines.extend(["", "## 7. Next Operator Steps", ""])
        for step in op_steps:
            lines.append(f"- {step}")

    lines.extend(
        [
            "",
            "---",
            "Verify bundle integrity using `SHA256SUMS.txt`. Raw logs and captures stay local in `raw/` and are never copied into `shareable/`.",
            "",
        ]
    )
    return "\n".join(lines)


def _evaluate_independent_verifier(
    verifier: Callable[[dict[str, Any]], dict[str, Any]] | None,
    context: dict[str, Any],
) -> tuple[bool | None, str, dict[str, Any] | None]:
    if verifier is None:
        return None, "No independent artefact/SHA-256 verifier was run; Safari command return never counts as artefact proof.", None
    try:
        out = verifier(context)
    except Exception as exc:
        return False, f"Independent artefact verifier raised {type(exc).__name__}: {exc}", None
    if not isinstance(out, dict):
        return False, "Independent artefact verifier did not return a dict result.", None
    verified = out.get("verified")
    sha = str(out.get("sha256") or "").strip().lower()
    if verified is True and _HEX64_RE.fullmatch(sha):
        return True, f"Independent artefact verified with SHA-256 {sha[:12]}…", {
            "kind": str(out.get("kind") or "independent_artefact_verification"),
            "filename": Path(str(out.get("filename") or "verified-artefact")).name,
            "sha256": sha,
            "byte_size": int(out.get("byte_size") or 0),
        }
    if verified is True:
        return False, "Independent verifier reported verified=True without a valid 64-character lowercase SHA-256 digest.", None
    return False, str(out.get("detail") or "Independent artefact verification did not confirm the expected artefact."), None


def _build_stages(
    *,
    safari_launched: tuple[bool | None, str],
    navigation_requested: tuple[bool | None, str],
    page_displayed: tuple[bool | None, str],
    artefact_verified: tuple[bool | None, str],
) -> dict[str, dict[str, Any]]:
    return {
        "safari_launched": {"confirmed": safari_launched[0], "detail": safari_launched[1]},
        "navigation_requested": {"confirmed": navigation_requested[0], "detail": navigation_requested[1]},
        "page_displayed": {"confirmed": page_displayed[0], "detail": page_displayed[1]},
        "artefact_verified": {"confirmed": artefact_verified[0], "detail": artefact_verified[1]},
    }


def _build_epistemic_stages(
    *,
    stages: dict[str, dict[str, Any]],
    overall_status: str,
) -> dict[str, Any]:
    dispatched = bool(
        stages["safari_launched"]["confirmed"] is True
        or stages["navigation_requested"]["confirmed"] is True
    )
    reported_successful = overall_status == "passed"
    independently_observed = stages["page_displayed"]["confirmed"] is True
    artefact_independently_verified = stages["artefact_verified"]["confirmed"] is True
    return {
        "intended": True,
        "dispatched": dispatched,
        "reported_successful": reported_successful,
        "independently_observed": independently_observed,
        "artefact_independently_verified": artefact_independently_verified,
        "automation_success_is_artefact_proof": False,
    }


def run_safari_smoke(
    *,
    udid: str,
    url: str = DEFAULT_SMOKE_URL,
    output_dir: str | Path,
    appium_url: str = DEFAULT_APPIUM_URL,
    xcode_org_id: str | None = None,
    xcode_signing_id: str | None = None,
    updated_wda_bundle_id: str | None = None,
    compare_canvas: bool = False,
    dry_run: bool = False,
    simulator: bool = False,
    serve_test_page: bool = False,
    bind_test_page: str = "127.0.0.1",
    test_page_port: int = 0,
    run_marker: str | None = None,
    execution_scope: str = "native_puma",
    canvas_url: str | None = None,
    git_revision: str | None = None,
    action_id: str | None = None,
    retries: int = 0,
    device_ref_salt: str | None = None,
    hit_receipts: list[dict[str, Any]] | None = None,
    visual_check_confirmed: bool | None = None,
    independent_artefact_verifier: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    test_page_server: Any | None = None,
    host_platform: str | None = None,
    which_fn: Callable[[str], str | None] | None = None,
    runner_fn: Callable[..., Any] | None = None,
    appium_status_probe: Callable[[str], dict[str, Any]] | None = None,
    safari_factory: Callable[..., Any] | None = None,
    canvas_runner: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute or honestly defer the native pinned PUMA iOS Safari smoke test."""
    if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
        raise ValueError("retries must be a non-negative integer.")
    scope = _validate_execution_scope(execution_scope)
    marker = _validate_run_marker(run_marker) if run_marker is not None else _generate_run_marker("PUMA")
    eff_action_id = str(action_id or f"ios_smoke.{scope}.visit_url_new_tab").strip()

    started_at = _utc_now()
    out_path = Path(output_dir).resolve()
    raw_dir = out_path / "raw"
    shareable_dir = out_path / "shareable"
    raw_dir.mkdir(parents=True, exist_ok=True)
    shareable_dir.mkdir(parents=True, exist_ok=True)

    raw_log_path = raw_dir / "smoke.log"
    compat_log_path = out_path / "smoke.log"
    result_path = out_path / "smoke_result.json"
    shareable_result_path = shareable_dir / "smoke_result.json"
    shareable_report_path = shareable_dir / "smoke_report.md"

    logger = logging.getLogger(f"puma_canvas.ios_smoke.{out_path.name}.{secrets.token_hex(4)}")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    logger.propagate = False
    fh = logging.FileHandler(raw_log_path, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(fh)

    active_platform = host_platform if host_platform is not None else sys.platform
    finder = which_fn or shutil.which
    probe_fn = appium_status_probe or _default_appium_status_probe
    cleaned_appium = _validate_http_url(appium_url, label="Appium URL").rstrip("/")
    cleaned_canvas_url = _validate_http_url(canvas_url, label="Canvas URL") if canvas_url else None
    cleaned_udid = str(udid or "").strip()
    eff_salt = device_ref_salt if device_ref_salt is not None else (os.environ.get("PUMA_DEVICE_REF_SALT") or secrets.token_hex(16))
    device_ref = _compute_device_ref(cleaned_udid, salt=eff_salt)

    host_info = _collect_host_info(active_platform)
    versions = _collect_versions(
        host_platform=active_platform,
        which_fn=finder,
        runner_fn=runner_fn,
    )
    resolved_git_rev = _read_git_revision(git_revision, runner_fn=runner_fn)
    runtime_identity: dict[str, Any] = {
        "python_version": host_info["python_version"],
        "canvas_version": versions["canvas"],
        "pumapy_version": versions["puma"],
        "host_platform": active_platform,
        "host_os": host_info["os"],
        "host_arch": host_info["machine"],
    }

    device_info: dict[str, Any] = {
        "device_ref": device_ref,
        "udid_redacted": _redact_udid(cleaned_udid),
        "udid_sha256": _sha256_text(cleaned_udid) if cleaned_udid else "",
        "model": None,
        "ios_version": None,
        "is_simulator": True if simulator else None,
        "app_version": None,
    }
    screenshots: list[dict[str, Any]] = []
    evidence_refs: list[dict[str, Any]] = []
    blockers: list[str] = []
    operator_steps: list[str] = []
    execution_mode = "pending_physical_hardware"
    overall_status = "pending_physical_hardware"
    native_section: dict[str, Any] = {
        "status": "pending_physical_hardware",
        "execution_scope": scope,
        "run_marker": marker,
        "started_at_utc": None,
        "finished_at_utc": None,
        "duration_ms": 0.0,
        "error": "",
        "quarantined_popups": [],
        "teardown_status": "not_started",
        "teardown_error": "",
    }
    canvas_section: dict[str, Any] | None = None

    safari_launched_stage: tuple[bool | None, str] = (None, "Safari session not started.")
    nav_requested_stage: tuple[bool | None, str] = (None, "Navigation not requested.")
    page_displayed_stage: tuple[bool | None, str] = (
        None,
        "Page display not confirmed; requires an HTTP hit receipt matching the run marker or independent visual check.",
    )
    artefact_verified_stage: tuple[bool | None, str] = (
        None,
        "Artefact not independently verified; Safari command return never counts as artefact proof.",
    )

    owned_server: Any | None = None
    active_server: Any | None = test_page_server
    receipts_jsonl_path: Path | None = None
    target_url = _validate_http_url(url, label="Smoke URL")
    test_page_stopped: bool | None = None
    collected_receipts: list[dict[str, Any]] = list(hit_receipts or [])

    try:
        if serve_test_page and active_server is None:
            from puma_canvas import local_test_page

            receipts_jsonl_path = raw_dir / "test_page_receipts.jsonl"
            owned_server = local_test_page.LocalTestPageServer(
                run_marker=marker,
                bind_host=bind_test_page,
                port=test_page_port,
                receipts_path=receipts_jsonl_path,
            )
            owned_server.start()
            active_server = owned_server
            target_url = active_server.url_for_marker()
            logger.info("Started local test page server on port=%s (marker=%s)", active_server.port, marker)
            for warn in owned_server.warnings:
                logger.warning("Test page warning: %s", warn)
        elif active_server is not None and hasattr(active_server, "url_for_marker") and url == DEFAULT_SMOKE_URL:
            target_url = active_server.url_for_marker()

        reachability = _assess_reachability(
            target_url,
            target_is_physical_device=(not simulator and active_platform == "darwin" and not dry_run),
            target_is_simulator=bool(simulator),
        )
        if active_server is not None and getattr(active_server, "warnings", None):
            existing_w = list(reachability.get("warnings") or [])
            for w in active_server.warnings:
                if w not in existing_w:
                    existing_w.append(w)
            reachability["warnings"] = existing_w

        logger.info(
            "Starting iOS Safari smoke check (host=%s, dry_run=%s, scope=%s, marker=%s, device_ref=%s)",
            active_platform,
            dry_run,
            scope,
            marker,
            device_ref,
        )

        if dry_run or active_platform != "darwin":
            if active_platform != "darwin":
                blockers.append(
                    f"iOS execution requires macOS, Xcode, and WebDriverAgent (current host platform: {active_platform})."
                )
            if not cleaned_udid:
                blockers.append("No target iOS device or simulator UDID was supplied.")
            if dry_run:
                blockers.append("Dry-run mode requested; no Appium session or device action was executed.")
            operator_steps = _operator_steps_for_non_darwin()
            safari_launched_stage = (None, "Deferred (pending physical macOS/iOS hardware).")
            nav_requested_stage = (None, "Deferred (pending physical macOS/iOS hardware).")
            if compare_canvas:
                canvas_scope = scope if scope in {"canvas_local", "canvas_remote"} else "canvas_local"
                canvas_marker = _generate_run_marker("PUMA-CANVAS")
                canvas_section = _run_local_canvas_comparison(
                    udid=cleaned_udid,
                    url=target_url,
                    native_marker=marker,
                    canvas_marker=canvas_marker,
                    appium_url=cleaned_appium,
                    output_dir=raw_dir,
                    execution_scope=canvas_scope,
                    desired_capabilities={},
                    host_platform=active_platform,
                    dry_run=dry_run,
                )
            logger.info("Deferring execution with status=pending_physical_hardware: %s", blockers)
        else:
            if not cleaned_udid:
                blockers.append("No target iOS device or simulator UDID was supplied.")
            if not finder("xcrun"):
                blockers.append("Required macOS tool 'xcrun' was not found on PATH.")
            if not finder("xcodebuild"):
                blockers.append("Required macOS tool 'xcodebuild' was not found on PATH.")
            if versions["puma"] is None and safari_factory is None:
                blockers.append(
                    f"Package 'pumapy' (pinned {PINNED_PUMA_VERSION}) is not installed in this Python environment."
                )
            elif versions["puma"] is not None and versions["puma"] != PINNED_PUMA_VERSION and safari_factory is None:
                blockers.append(
                    f"Installed pumapy version '{versions['puma']}' does not match pinned version '{PINNED_PUMA_VERSION}'."
                )
            appium_status = probe_fn(cleaned_appium)
            if not appium_status.get("reachable") or appium_status.get("ready") is False:
                blockers.append(
                    f"Appium server at {_safe_url_for_log(cleaned_appium)}/status is not ready: "
                    f"{appium_status.get('error') or 'unavailable'}"
                )

            if blockers:
                overall_status = "blocked_prerequisites"
                native_section["status"] = "blocked_prerequisites"
                native_section["error"] = "; ".join(blockers)
                operator_steps = _operator_steps_for_blocked_darwin(blockers)
                safari_launched_stage = (False, "Blocked before Safari launch due to missing prerequisites.")
                nav_requested_stage = (None, "Not attempted because Safari was not launched.")
                logger.warning("Blocked prerequisites: %s", blockers)
            else:
                execution_mode = "simulator" if simulator else "physical"
                factory = safari_factory or _default_safari_factory
                caps = _build_desired_capabilities(
                    udid=cleaned_udid,
                    xcode_org_id=xcode_org_id,
                    xcode_signing_id=xcode_signing_id,
                    updated_wda_bundle_id=updated_wda_bundle_id,
                )
                native_t0 = time.monotonic()
                native_section["started_at_utc"] = _utc_now()
                app = None
                try:
                    logger.info(
                        "Opening Safari(%s) at %s (mode=%s)",
                        device_ref,
                        _safe_url_for_log(cleaned_appium),
                        execution_mode,
                    )
                    app = factory(
                        cleaned_udid,
                        appium_server=cleaned_appium,
                        desired_capabilities=caps,
                    )
                    safari_launched_stage = (True, "Safari WebDriver session opened successfully.")
                    native_section["quarantined_popups"] = _quarantine_ios_popups(app)
                    device_info = _extract_device_metadata(app, cleaned_udid, device_ref=device_ref)
                    if device_info.get("is_simulator") is True:
                        execution_mode = "simulator"
                    elif device_info.get("is_simulator") is False:
                        execution_mode = "physical"

                    # Re-assess reachability with confirmed simulator/physical status.
                    reachability = _assess_reachability(
                        target_url,
                        target_is_physical_device=(execution_mode == "physical"),
                        target_is_simulator=(execution_mode == "simulator"),
                    )
                    if active_server is not None and getattr(active_server, "warnings", None):
                        existing_w = list(reachability.get("warnings") or [])
                        for w in active_server.warnings:
                            if w not in existing_w:
                                existing_w.append(w)
                        reachability["warnings"] = existing_w

                    app.visit_url_new_tab(target_url)
                    nav_requested_stage = (True, "visit_url_new_tab returned without exception (automation dispatch only).")
                    shot = _write_screenshot(app, raw_dir, "native_safari_after.png")
                    if shot is not None:
                        screenshots.append(shot)
                        evidence_refs.append({
                            "kind": "screenshot_local_raw",
                            "filename": shot["name"],
                            "sha256": shot["sha256"],
                            "byte_size": shot["byte_size"],
                        })
                    native_section["status"] = "passed"
                    overall_status = "passed"
                    logger.info("Native Safari visit_url_new_tab returned.")
                except Exception as exc:
                    native_section["status"] = "failed"
                    overall_status = "failed"
                    native_section["error"] = f"{type(exc).__name__}: {exc}"
                    if safari_launched_stage[0] is not True:
                        safari_launched_stage = (False, f"Safari launch failed: {type(exc).__name__}.")
                        nav_requested_stage = (None, "Not attempted because Safari failed to launch.")
                    else:
                        nav_requested_stage = (False, f"visit_url_new_tab raised {type(exc).__name__}.")
                    logger.error("Native Safari smoke failed: %s", native_section["error"])
                    if app is not None:
                        err_shot = _write_screenshot(app, raw_dir, "native_safari_error.png")
                        if err_shot is not None:
                            screenshots.append(err_shot)
                            evidence_refs.append({
                                "kind": "screenshot_error_local_raw",
                                "filename": err_shot["name"],
                                "sha256": err_shot["sha256"],
                                "byte_size": err_shot["byte_size"],
                            })
                finally:
                    td_status, td_error = _teardown_safari_session(app, cleaned_appium, cleaned_udid)
                    native_section["teardown_status"] = td_status
                    native_section["teardown_error"] = td_error
                    native_section["finished_at_utc"] = _utc_now()
                    native_section["duration_ms"] = round((time.monotonic() - native_t0) * 1000.0, 2)
                    logger.info("Teardown status: %s %s", td_status, td_error)

                if compare_canvas:
                    canvas_scope = scope if scope in {"canvas_local", "canvas_remote"} else "canvas_local"
                    canvas_marker = _generate_run_marker("PUMA-CANVAS")
                    if canvas_runner is not None:
                        try:
                            raw_canvas = dict(
                                canvas_runner(
                                    {
                                        "udid": cleaned_udid,
                                        "url": target_url,
                                        "canvas_url": cleaned_canvas_url,
                                        "appium_url": cleaned_appium,
                                        "output_dir": str(raw_dir),
                                        "execution_scope": canvas_scope,
                                        "run_marker": canvas_marker,
                                        "desired_capabilities": dict(caps),
                                    }
                                )
                            )
                            raw_canvas.setdefault("execution_scope", canvas_scope)
                            raw_canvas.setdefault("run_marker", canvas_marker)
                            canvas_section = raw_canvas
                        except Exception as exc:
                            canvas_section = {
                                "status": "failed",
                                "execution_scope": canvas_scope,
                                "run_marker": canvas_marker,
                                "error": f"{type(exc).__name__}: {exc}",
                            }
                    else:
                        canvas_section = _run_local_canvas_comparison(
                            udid=cleaned_udid,
                            url=target_url,
                            native_marker=marker,
                            canvas_marker=canvas_marker,
                            appium_url=cleaned_appium,
                            output_dir=raw_dir,
                            execution_scope=canvas_scope,
                            desired_capabilities=dict(caps),
                            host_platform=active_platform,
                            dry_run=dry_run,
                        )

        if active_server is not None and hasattr(active_server, "get_receipts"):
            collected_receipts.extend(active_server.get_receipts())

        matched_receipts = [r for r in collected_receipts if isinstance(r, dict) and r.get("marker_matched") is True]
        if matched_receipts:
            page_displayed_stage = (
                True,
                f"Confirmed by {len(matched_receipts)} HTTP hit receipt(s) matching run_marker '{marker}'.",
            )
            evidence_refs.append({
                "kind": "http_hit_receipt",
                "filename": receipts_jsonl_path.name if receipts_jsonl_path else "in-memory-receipts.jsonl",
                "sha256": (
                    _sha256_bytes(receipts_jsonl_path.read_bytes())
                    if receipts_jsonl_path and receipts_jsonl_path.is_file()
                    else _sha256_text(json.dumps(matched_receipts, sort_keys=True, ensure_ascii=False))
                ),
                "byte_size": receipts_jsonl_path.stat().st_size if receipts_jsonl_path and receipts_jsonl_path.is_file() else 0,
            })
        elif visual_check_confirmed is True:
            page_displayed_stage = (True, "Confirmed by explicit independent visual check.")
        elif visual_check_confirmed is False:
            page_displayed_stage = (False, "Independent visual check explicitly reported the page was not displayed.")
        elif nav_requested_stage[0] is True:
            page_displayed_stage = (
                None,
                "Navigation call returned, but neither a matching HTTP hit receipt nor an independent visual check confirmed display.",
            )

        art_ok, art_detail, art_ref = _evaluate_independent_verifier(
            independent_artefact_verifier,
            {
                "run_marker": marker,
                "execution_scope": scope,
                "device_ref": device_ref,
                "screenshots": list(screenshots),
                "matched_receipts": list(matched_receipts),
                "raw_dir": str(raw_dir),
            },
        )
        artefact_verified_stage = (art_ok, art_detail)
        if art_ref is not None:
            evidence_refs.append(art_ref)

        stages = _build_stages(
            safari_launched=safari_launched_stage,
            navigation_requested=nav_requested_stage,
            page_displayed=page_displayed_stage,
            artefact_verified=artefact_verified_stage,
        )
        epistemic_stages = _build_epistemic_stages(stages=stages, overall_status=overall_status)

        comparison = compare_native_and_canvas(native_section, canvas_section)
        finished_at = _utc_now()

        if owned_server is not None:
            owned_server.stop()
            test_page_stopped = True
            owned_server = None
        elif active_server is not None:
            test_page_stopped = False

        test_page_meta = {
            "served": bool(serve_test_page or test_page_server is not None),
            "run_marker": marker,
            "total_hits": len(collected_receipts),
            "matched_hits": len(matched_receipts),
            "stopped": test_page_stopped,
            "bind_class": (
                "non_loopback" if getattr(active_server, "bound_non_loopback", False) else "loopback"
            )
            if active_server is not None
            else None,
        }

        result: dict[str, Any] = {
            "schema": SCHEMA_VERSION,
            "started_at_utc": started_at,
            "finished_at_utc": finished_at,
            "status": overall_status,
            "execution_mode": execution_mode,
            "execution_scope": scope,
            "run_marker": marker,
            "action_id": eff_action_id,
            "retries": retries,
            "git_revision": resolved_git_rev,
            "runtime_identity": runtime_identity,
            "app_version": device_info.get("app_version"),
            "os_version": device_info.get("ios_version"),
            "device_ref": device_ref,
            "result": {
                "status": overall_status,
                "error": native_section["error"],
                "duration_ms": native_section["duration_ms"],
            },
            "cleanup": {
                "teardown_status": native_section["teardown_status"],
                "teardown_error": native_section["teardown_error"],
                "test_page_stopped": test_page_stopped,
            },
            "stages": stages,
            "epistemic_stages": epistemic_stages,
            "reachability": reachability,
            "test_page": test_page_meta,
            "evidence_refs": evidence_refs,
            "host": host_info,
            "versions": versions,
            "device": device_info,
            "safari_target": {
                "bundle_id": SAFARI_BUNDLE_ID,
                "supported_version": SAFARI_SUPPORTED_VERSION,
                "action": "visit_url_new_tab",
                "url": _safe_url_for_log(target_url),
                **({"canvas_url": _safe_url_for_log(cleaned_canvas_url)} if cleaned_canvas_url else {}),
            },
            "native": native_section,
            "canvas": canvas_section,
            "comparison": comparison,
            "divergence_classification": comparison["divergence_classification"],
            "blockers": blockers,
            "operator_steps": operator_steps,
            "directories": {
                "raw": str(raw_dir),
                "shareable": str(shareable_dir),
            },
            "artifacts": {
                "log_path": str(compat_log_path),
                "raw_log_path": str(raw_log_path),
                "screenshots": screenshots,
                "result_path": str(result_path),
                "shareable_result_path": str(shareable_result_path),
                "shareable_report_path": str(shareable_report_path),
                "shareable_sha256sums_path": str(shareable_dir / "SHA256SUMS.txt"),
            },
        }

        # Build shareable payload strictly scrubbed of secrets, raw UDID, private paths, and LAN IPs.
        shareable_input: dict[str, Any] = {
            **result,
            "directories": {"raw": "raw/", "shareable": "shareable/"},
            "artifacts": {
                "log_included_in_shareable": False,
                "screenshots": [
                    {
                        "name": Path(str(s.get("name") or "")).name,
                        "sha256": s.get("sha256"),
                        "byte_size": s.get("byte_size"),
                    }
                    for s in screenshots
                ],
                "result_file": "smoke_result.json",
                "report_file": "smoke_report.md",
                "checksums_file": "SHA256SUMS.txt",
            },
            "hit_receipts": collected_receipts,
        }
        shareable_report, sanitised_sha256, redaction_counts = _scrub_for_shareable(
            shareable_input,
            raw_udid=cleaned_udid,
            device_ref_salt=eff_salt,
        )
        shareable_report["sanitised_sha256"] = sanitised_sha256
        shareable_report["redaction_counts"] = redaction_counts

        _write_json(shareable_result_path, shareable_report)
        report_md = _render_smoke_report_md(shareable_report, sanitised_sha256=sanitised_sha256)
        report_md = _scrub_text_literal(
            report_md,
            extra_literals=tuple(x for x in (cleaned_udid, eff_salt) if x and len(x) >= 4),
        )
        shareable_report_path.write_text(report_md, encoding="utf-8")
        _write_sha256sums(shareable_dir)

        _write_json(result_path, result)
        return result
    finally:
        if owned_server is not None:
            owned_server.stop()
        for handler in list(logger.handlers):
            handler.flush()
            handler.close()
            logger.removeHandler(handler)
        try:
            if raw_log_path.is_file():
                shutil.copyfile(raw_log_path, compat_log_path)
        except OSError:
            pass


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m puma_canvas.ios_smoke",
        description="Run or honestly defer the native pinned PUMA iOS Safari smoke test.",
    )
    parser.add_argument("--udid", default="", help="iOS device or simulator UDID from xctrace or simctl.")
    parser.add_argument("--url", default=DEFAULT_SMOKE_URL, help="Target HTTP/HTTPS URL for visit_url_new_tab.")
    parser.add_argument("--output", required=True, type=Path, help="Directory to write smoke_result.json, raw/, and shareable/.")
    parser.add_argument("--appium-url", default=DEFAULT_APPIUM_URL, help="Loopback or configured Appium server URL.")
    parser.add_argument("--xcode-org-id", default=None, help="Apple developer team ID (appium:xcodeOrgId).")
    parser.add_argument("--xcode-signing-id", default=None, help="Xcode signing identity (appium:xcodeSigningId).")
    parser.add_argument(
        "--updated-wda-bundle-id",
        default=None,
        help="Unique WebDriverAgent bundle identifier for physical devices (appium:updatedWDABundleId).",
    )
    parser.add_argument("--simulator", action="store_true", help="Mark the target UDID as an iOS simulator.")
    parser.add_argument("--compare-canvas", action="store_true", help="Record comparison against Canvas execution.")
    parser.add_argument("--dry-run", action="store_true", help="Emit an honest pending packet without opening Appium.")
    parser.add_argument(
        "--serve-test-page",
        action="store_true",
        help="Start a benign deterministic local test page server embedding run_marker.",
    )
    parser.add_argument(
        "--bind-test-page",
        default="127.0.0.1",
        help="Interface for --serve-test-page (default: 127.0.0.1; non-loopback warns clearly).",
    )
    parser.add_argument(
        "--test-page-port",
        type=int,
        default=0,
        help="Port for --serve-test-page (default: 0 for ephemeral port).",
    )
    parser.add_argument(
        "--run-marker",
        default=None,
        help="Explicit run marker (4-80 ASCII token chars); auto-generated if omitted.",
    )
    parser.add_argument(
        "--execution-scope",
        choices=sorted(VALID_EXECUTION_SCOPES),
        default="native_puma",
        help="Execution scope label distinguishing native PUMA, Canvas local, and Canvas remote.",
    )
    parser.add_argument(
        "--canvas-url",
        default=None,
        help="Optional Canvas controller URL recorded (sanitised) for canvas_local/canvas_remote runs.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    result = run_safari_smoke(
        udid=args.udid,
        url=args.url,
        output_dir=args.output,
        appium_url=args.appium_url,
        xcode_org_id=args.xcode_org_id,
        xcode_signing_id=args.xcode_signing_id,
        updated_wda_bundle_id=args.updated_wda_bundle_id,
        simulator=bool(args.simulator),
        compare_canvas=bool(args.compare_canvas),
        dry_run=bool(args.dry_run),
        serve_test_page=bool(args.serve_test_page),
        bind_test_page=args.bind_test_page,
        test_page_port=args.test_page_port,
        run_marker=args.run_marker,
        execution_scope=args.execution_scope,
        canvas_url=args.canvas_url,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    status = result.get("status")
    if status == "passed":
        return 0
    if status in {"blocked_prerequisites", "pending_physical_hardware"}:
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
