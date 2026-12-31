#!/usr/bin/env python3
"""Read-only macOS environment diagnostics for PUMA Canvas.

Design invariants:
- Pure Python 3.9+ standard library only (runs under default macOS
  ``/usr/bin/python3`` 3.9.6 before any virtual environment exists).
- Uses ``from __future__ import annotations`` with Python 3.9-compatible syntax:
  no ``match``/``case``, no ``tomllib``, no runtime ``X | Y`` unions.
- Strictly read-only host and interpreter inspection: never mutates OS state,
  never sets or unsets ``SYSTEM_VERSION_COMPAT``, never spoofs OS versions,
  never weakens TLS verification, never kills processes, and never dumps full
  ``os.environ``.
- Always reports ``managed_interpreter_success_is_recovery_only=True`` and
  ``fg018_closed=False`` because the macOS version-parsing root cause cannot be closed until causally
  reproduced on the affected physical Mac.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid

SCHEMA_VERSION = "canvas.macos-diag/1"
SYSTEM_VERSION_PLIST_PATH = "/System/Library/CoreServices/SystemVersion.plist"
PLIST_ALLOWED_FIELDS: Tuple[str, ...] = (
    "ProductVersion",
    "ProductUserVisibleVersion",
    "ProductBuildVersion",
)
DEFAULT_TIMEOUT_S = 8.0
REQUIRED_PUMA_VERSION = "7.1.0"
MIN_CANVAS_PYTHON: Tuple[int, int] = (3, 12)
MAX_CANVAS_PYTHON_EXCLUSIVE: Tuple[int, int] = (3, 13)
MIN_PUMA_PYTHON: Tuple[int, int] = (3, 11)
IOS_IMPORT_TARGET = "puma.apps.ios"

DIAGNOSIS_CATEGORIES: Tuple[str, ...] = (
    "metadata_missing",
    "metadata_malformed",
    "metadata_conflict",
    "interpreter_specific_failure",
    "package_incompatibility",
    "healthy",
    "unconfirmed_root_cause",
)

RunnerFn = Callable[[List[str], float], Tuple[int, str, str]]
PlistReaderFn = Callable[[str], Mapping[str, Any]]

_MACOS_VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,2}$")
_POSIX_HOME_RE = re.compile(r"(/(?:Users|home)/)([^/\s'\":;,)}\]]+)")
_WIN_HOME_BS_RE = re.compile(r"([A-Za-z]:\\Users\\)([^\\\s'\":;,)}\]]+)")
_WIN_HOME_FS_RE = re.compile(r"([A-Za-z]:/Users/)([^/\s'\":;,)}\]]+)")
_URL_CRED_RE = re.compile(r"(://)([^/\s:@]+:[^/\s@]+@)")
_TOKEN_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{16,}\b"), "<REDACTED_TOKEN>"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"), "<REDACTED_TOKEN>"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "<REDACTED_TOKEN>"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "<REDACTED_TOKEN>"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b"), "<REDACTED_TOKEN>"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "<REDACTED_TOKEN>"),
    (
        re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
        "<REDACTED_TOKEN>",
    ),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]{8,}"), r"\1<REDACTED_TOKEN>"),
    (re.compile(r"(?i)\b(basic\s+)[A-Za-z0-9+/=]{8,}"), r"\1<REDACTED_TOKEN>"),
    (
        re.compile(
            r"(?i)\b(token|api[_-]?key|secret|password|passwd|auth(?:orization)?|cookie|session[_-]?id)"
            r"(\s*[=:]\s*)['\"]?([^\s'\",;}\]]{6,})['\"]?"
        ),
        r"\1\2<REDACTED_TOKEN>",
    ),
)
_SECRET_DICT_KEY_RE = re.compile(
    r"(?i)^(?:api[_-]?key|access[_-]?token|refresh[_-]?token|auth[_-]?token|"
    r"bearer|secret|password|passwd|cookie|set-cookie|authorization|"
    r"private[_-]?key|aws_secret_access_key|github_token|gh_token|"
    r"openai_api_key|env|environ|environment)$"
)
_SKIP_INFERRED_USERNAMES = frozenset(
    {
        "shared",
        "public",
        "default",
        "all",
        "all users",
        "root",
        "user",
        "users",
        "home",
        "admin",
        "none",
        "true",
        "false",
        "null",
        "darwin",
        "python",
        "local",
        "share",
        "bin",
        "lib",
        "opt",
    }
)

# Executed inside each target interpreter using ``-I``. Pure Python 3.9+ stdlib only.
_INTERPRETER_PROBE_SCRIPT = r"""
import importlib
import importlib.metadata as md
import json
import os
import platform
import sys

real_stdout = sys.stdout
sys.stdout = sys.stderr

out = {
    "executable": sys.executable,
    "real_path": os.path.realpath(sys.executable),
    "version": platform.python_version(),
    "sys_version": sys.version,
    "version_info": list(sys.version_info[:3]),
    "architecture": platform.machine(),
    "system": platform.system(),
    "release": platform.release(),
    "mac_ver": ["", ["", "", ""], ""],
    "mac_ver_error_type": None,
    "mac_ver_error": None,
}

try:
    mv = platform.mac_ver()
    mv_ver = mv[1] if len(mv) > 1 and isinstance(mv[1], (tuple, list)) else ("", "", "")
    out["mac_ver"] = [
        str(mv[0]) if len(mv) > 0 else "",
        [
            str(mv_ver[0]) if len(mv_ver) > 0 else "",
            str(mv_ver[1]) if len(mv_ver) > 1 else "",
            str(mv_ver[2]) if len(mv_ver) > 2 else "",
        ],
        str(mv[2]) if len(mv) > 2 else "",
    ]
except Exception as exc:
    out["mac_ver_error_type"] = type(exc).__name__
    out["mac_ver_error"] = str(exc)

is_darwin = platform.system() == "Darwin"

ensurepip_info = {
    "importable": False,
    "version": None,
    "error_type": None,
    "error": None,
}
try:
    import ensurepip
    ensurepip_info["importable"] = True
    try:
        ensurepip_info["version"] = str(ensurepip.version())
    except Exception as exc:
        ensurepip_info["error_type"] = type(exc).__name__
        ensurepip_info["error"] = str(exc)
except Exception as exc:
    ensurepip_info["error_type"] = type(exc).__name__
    ensurepip_info["error"] = str(exc)
out["ensurepip"] = ensurepip_info

pip_info = {
    "importable": False,
    "version": None,
    "error_type": None,
    "error": None,
}
try:
    import pip
    pip_info["importable"] = True
    pip_ver = getattr(pip, "__version__", None)
    if pip_ver is None:
        try:
            pip_ver = md.version("pip")
        except Exception:
            pip_ver = None
    pip_info["version"] = str(pip_ver) if pip_ver is not None else None
except Exception as exc:
    pip_info["error_type"] = type(exc).__name__
    pip_info["error"] = str(exc)
out["pip"] = pip_info

packaging_info = {
    "status": "missing",
    "sample_tags": [],
    "error_type": None,
    "error": None,
}
try:
    from packaging import tags as _pkg_tags
    if not hasattr(_pkg_tags, "mac_platforms"):
        packaging_info["status"] = "error"
        packaging_info["error_type"] = "AttributeError"
        packaging_info["error"] = "packaging.tags.mac_platforms missing"
    elif is_darwin:
        try:
            mac_tags = list(_pkg_tags.mac_platforms())
            packaging_info["status"] = "ok"
            packaging_info["sample_tags"] = [str(t) for t in mac_tags[:5]]
        except ValueError as exc:
            packaging_info["status"] = "value_error"
            packaging_info["error_type"] = "ValueError"
            packaging_info["error"] = str(exc)
        except Exception as exc:
            packaging_info["status"] = "error"
            packaging_info["error_type"] = type(exc).__name__
            packaging_info["error"] = str(exc)
    else:
        packaging_info["status"] = "not_applicable"
except ImportError as exc:
    packaging_info["status"] = "missing"
    packaging_info["error_type"] = type(exc).__name__
    packaging_info["error"] = str(exc)
except ValueError as exc:
    packaging_info["status"] = "value_error"
    packaging_info["error_type"] = "ValueError"
    packaging_info["error"] = str(exc)
except Exception as exc:
    packaging_info["status"] = "error"
    packaging_info["error_type"] = type(exc).__name__
    packaging_info["error"] = str(exc)
out["packaging_tags"] = packaging_info

ts_probes = {}
for base_name in ("truststore", "pip._vendor.truststore"):
    entry = {"status": "missing", "error_type": None, "error": None}
    try:
        importlib.import_module(base_name)
    except ImportError as exc:
        entry["status"] = "missing"
        entry["error_type"] = type(exc).__name__
        entry["error"] = str(exc)
        ts_probes[base_name] = entry
        continue
    except ValueError as exc:
        entry["status"] = "value_error"
        entry["error_type"] = "ValueError"
        entry["error"] = str(exc)
        ts_probes[base_name] = entry
        continue
    except Exception as exc:
        entry["status"] = "error"
        entry["error_type"] = type(exc).__name__
        entry["error"] = str(exc)
        ts_probes[base_name] = entry
        continue

    if is_darwin:
        try:
            importlib.import_module(base_name + "._macos")
            entry["status"] = "ok"
        except ValueError as exc:
            entry["status"] = "value_error"
            entry["error_type"] = "ValueError"
            entry["error"] = str(exc)
        except Exception as exc:
            entry["status"] = "error"
            entry["error_type"] = type(exc).__name__
            entry["error"] = str(exc)
    else:
        entry["status"] = "not_applicable"
    ts_probes[base_name] = entry

ts_statuses = [item["status"] for item in ts_probes.values()]
if "value_error" in ts_statuses:
    agg_status = "value_error"
elif "error" in ts_statuses:
    agg_status = "error"
elif "ok" in ts_statuses:
    agg_status = "ok"
elif "not_applicable" in ts_statuses:
    agg_status = "not_applicable"
else:
    agg_status = "missing"

agg_source = None
agg_err_type = None
agg_err = None
for base_name in ("truststore", "pip._vendor.truststore"):
    item = ts_probes[base_name]
    if item["status"] == agg_status:
        agg_source = base_name
        agg_err_type = item["error_type"]
        agg_err = item["error"]
        break

out["truststore"] = {
    "status": agg_status,
    "source": agg_source,
    "error_type": agg_err_type,
    "error": agg_err,
    "probes": ts_probes,
}

pumapy_info = {
    "installed": False,
    "version": None,
    "metadata_error_type": None,
    "metadata_error": None,
    "ios_module": "puma.apps.ios",
    "ios_importable": False,
    "ios_error_type": None,
    "ios_error": None,
}
try:
    pumapy_info["version"] = str(md.version("pumapy"))
    pumapy_info["installed"] = True
except md.PackageNotFoundError:
    pumapy_info["installed"] = False
except Exception as exc:
    pumapy_info["metadata_error_type"] = type(exc).__name__
    pumapy_info["metadata_error"] = str(exc)

try:
    importlib.import_module("puma.apps.ios")
    pumapy_info["ios_importable"] = True
except Exception as exc:
    pumapy_info["ios_error_type"] = type(exc).__name__
    pumapy_info["ios_error"] = str(exc)
out["pumapy"] = pumapy_info

sys.stdout = real_stdout
sys.stdout.write(json.dumps(out) + "\n")
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _default_runner(cmd: List[str], timeout_s: float) -> Tuple[int, str, str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    return int(proc.returncode), proc.stdout or "", proc.stderr or ""


def _invoke_runner(
    runner: RunnerFn,
    cmd: Sequence[str],
    timeout_s: float,
) -> Dict[str, Any]:
    cmd_list = [str(part) for part in cmd]
    try:
        rc, out, err = runner(cmd_list, timeout_s)
        return {
            "rc": int(rc),
            "stdout": "" if out is None else str(out),
            "stderr": "" if err is None else str(err),
            "timed_out": False,
            "error_type": None,
            "error": None,
        }
    except subprocess.TimeoutExpired:
        return {
            "rc": None,
            "stdout": "",
            "stderr": "",
            "timed_out": True,
            "error_type": "TimeoutExpired",
            "error": "Command timed out after {0:.1f}s".format(timeout_s),
        }
    except Exception as exc:
        return {
            "rc": None,
            "stdout": "",
            "stderr": "",
            "timed_out": False,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }


def _default_plist_reader(path: str) -> Mapping[str, Any]:
    import plistlib

    with open(path, "rb") as fh:
        data = plistlib.load(fh)
    if not isinstance(data, Mapping):
        raise ValueError("SystemVersion.plist root object is not a dictionary")
    return data


def _extract_json_object(stdout: str) -> Optional[Dict[str, Any]]:
    text = (stdout or "").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        pass
    for line in reversed(text.splitlines()):
        candidate = line.strip()
        if candidate.startswith("{") and candidate.endswith("}"):
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    return None


def _parse_macos_version(raw: Optional[str]) -> Dict[str, Any]:
    if raw is None:
        return {
            "status": "missing",
            "raw": None,
            "normalised": None,
            "tuple": None,
            "error_type": "ValueError",
            "error": "invalid literal for int() with base 10: ''",
        }
    text = str(raw).strip()
    if not text:
        return {
            "status": "missing",
            "raw": "",
            "normalised": None,
            "tuple": None,
            "error_type": "ValueError",
            "error": "invalid literal for int() with base 10: ''",
        }
    if not _MACOS_VERSION_RE.match(text):
        return {
            "status": "malformed",
            "raw": text,
            "normalised": None,
            "tuple": None,
            "error_type": "ValueError",
            "error": "Malformed macOS version string: {0!r}".format(text),
        }
    parts = [int(seg) for seg in text.split(".")]
    padded = (parts[0], parts[1], parts[2] if len(parts) > 2 else 0)
    normalised = "{0}.{1}".format(padded[0], padded[1])
    if padded[2] != 0:
        normalised = "{0}.{1}.{2}".format(padded[0], padded[1], padded[2])
    return {
        "status": "ok",
        "raw": text,
        "normalised": normalised,
        "tuple": list(padded),
        "error_type": None,
        "error": None,
    }


def _parse_python_version_tuple(raw: str) -> List[int]:
    parts: List[int] = []
    for seg in (raw or "").strip().split("."):
        match = re.match(r"^([0-9]+)", seg)
        if not match:
            break
        parts.append(int(match.group(1)))
    return parts


def _dedup_key(path: str) -> str:
    real = os.path.realpath(path)
    if sys.platform == "win32":
        return os.path.normcase(real)
    return real


def _is_windows_store_stub(path: str) -> bool:
    return "windowsapps" in (path or "").lower()


def _discover_interpreters(effective_system: str) -> List[Tuple[str, List[str]]]:
    raw_candidates: List[str] = []
    if sys.executable:
        raw_candidates.append(sys.executable)

    if effective_system == "Darwin":
        for name in ("python3", "python3.12", "python3.11", "python3.13"):
            found = shutil.which(name)
            if found:
                raw_candidates.append(found)
        for fixed in (
            "/usr/bin/python3",
            "/opt/homebrew/bin/python3",
            "/opt/homebrew/bin/python3.12",
            "/usr/local/bin/python3",
            "/usr/local/bin/python3.12",
        ):
            if os.path.exists(fixed):
                raw_candidates.append(fixed)
    else:
        for name in ("python3", "python"):
            found = shutil.which(name)
            if found and not _is_windows_store_stub(found):
                raw_candidates.append(found)

    return _deduplicate_interpreters(raw_candidates)


def _deduplicate_interpreters(candidates: Sequence[str]) -> List[Tuple[str, List[str]]]:
    grouped: Dict[str, Tuple[str, List[str]]] = {}
    order: List[str] = []
    for raw in candidates:
        item = str(raw or "").strip()
        if not item:
            continue
        key = _dedup_key(item)
        if key not in grouped:
            grouped[key] = (item, [item])
            order.append(key)
        else:
            primary, aliases = grouped[key]
            if item not in aliases:
                aliases.append(item)
            grouped[key] = (primary, aliases)
    return [grouped[key] for key in order]


def _is_plist_import_error(exc: BaseException) -> bool:
    if isinstance(exc, ImportError):
        return True
    msg = str(exc or "").lower()
    return any(tok in msg for tok in ("pyexpat", "plistlib", "libexpat", "xml_set", "expat"))


def _read_system_version_plist(
    effective_system: str,
    plist_reader: Optional[PlistReaderFn],
) -> Dict[str, Any]:
    if effective_system != "Darwin" and plist_reader is None:
        return {
            "status": "not_applicable",
            "path": SYSTEM_VERSION_PLIST_PATH,
            "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
            "product_version_parsed": None,
            "error_type": None,
            "error": None,
        }

    invalid_exc_types: List[type] = [ValueError, TypeError]
    if plist_reader is None:
        try:
            import plistlib as _plistlib
            import xml.parsers.expat as _expat
        except (ImportError, OSError, AttributeError, Exception) as exc:
            err_msg = str(exc)
            return {
                "status": "plistlib_import_error",
                "path": SYSTEM_VERSION_PLIST_PATH,
                "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
                "product_version_parsed": None,
                "plistlib_import_error": True,
                "error_type": type(exc).__name__,
                "error": err_msg,
                "error_message": err_msg,
            }
        invalid_exc_types.extend([_plistlib.InvalidFileException, _expat.ExpatError])
    else:
        try:
            import plistlib as _plistlib

            invalid_exc_types.append(_plistlib.InvalidFileException)
        except Exception:
            pass
        try:
            import xml.parsers.expat as _expat

            invalid_exc_types.append(_expat.ExpatError)
        except Exception:
            pass

    reader = plist_reader if plist_reader is not None else _default_plist_reader
    try:
        raw_plist = reader(SYSTEM_VERSION_PLIST_PATH)
    except FileNotFoundError as exc:
        return {
            "status": "missing",
            "path": SYSTEM_VERSION_PLIST_PATH,
            "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
            "product_version_parsed": _parse_macos_version(None),
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
    except PermissionError as exc:
        return {
            "status": "permission_denied",
            "path": SYSTEM_VERSION_PLIST_PATH,
            "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
            "product_version_parsed": _parse_macos_version(None),
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
    except tuple(invalid_exc_types) as exc:
        return {
            "status": "invalid_plist",
            "path": SYSTEM_VERSION_PLIST_PATH,
            "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
            "product_version_parsed": None,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
    except (ImportError, OSError, AttributeError, Exception) as exc:
        err_msg = str(exc)
        if _is_plist_import_error(exc):
            return {
                "status": "plistlib_import_error",
                "path": SYSTEM_VERSION_PLIST_PATH,
                "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
                "product_version_parsed": None,
                "plistlib_import_error": True,
                "error_type": type(exc).__name__,
                "error": err_msg,
                "error_message": err_msg,
            }
        return {
            "status": "error",
            "path": SYSTEM_VERSION_PLIST_PATH,
            "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
            "product_version_parsed": None,
            "error_type": type(exc).__name__,
            "error": err_msg,
        }

    if not isinstance(raw_plist, Mapping):
        return {
            "status": "invalid_plist",
            "path": SYSTEM_VERSION_PLIST_PATH,
            "fields": {field: None for field in PLIST_ALLOWED_FIELDS},
            "product_version_parsed": None,
            "error_type": "TypeError",
            "error": "SystemVersion.plist reader returned non-mapping value",
        }

    fields: Dict[str, Optional[str]] = {}
    for key in PLIST_ALLOWED_FIELDS:
        val = raw_plist.get(key)
        fields[key] = None if val is None else str(val).strip()

    parsed_pv = _parse_macos_version(fields.get("ProductVersion"))
    if parsed_pv["status"] == "missing":
        status = "missing"
    elif parsed_pv["status"] == "malformed":
        status = "malformed"
    else:
        status = "ok"

    return {
        "status": status,
        "path": SYSTEM_VERSION_PLIST_PATH,
        "fields": fields,
        "product_version_parsed": parsed_pv,
        "error_type": parsed_pv["error_type"],
        "error": parsed_pv["error"],
    }


def _read_sw_vers(effective_system: str, runner: RunnerFn, timeout_s: float) -> Dict[str, Any]:
    if effective_system != "Darwin":
        return {
            "status": "not_applicable",
            "product_version": None,
            "parsed": None,
            "timed_out": False,
            "error_type": None,
            "error": None,
        }

    res = _invoke_runner(runner, ["sw_vers", "-productVersion"], timeout_s)
    if res["timed_out"]:
        return {
            "status": "timeout",
            "product_version": None,
            "parsed": None,
            "timed_out": True,
            "error_type": res["error_type"],
            "error": res["error"],
        }
    if res["error_type"] is not None:
        return {
            "status": "missing" if res["error_type"] == "FileNotFoundError" else "error",
            "product_version": None,
            "parsed": _parse_macos_version(None),
            "timed_out": False,
            "error_type": res["error_type"],
            "error": res["error"],
        }
    if res["rc"] != 0:
        detail = (res["stderr"] or res["stdout"] or "exit code {0}".format(res["rc"])).strip()
        return {
            "status": "error",
            "product_version": None,
            "parsed": None,
            "timed_out": False,
            "error_type": "CalledProcessError",
            "error": detail,
        }

    raw_val = res["stdout"].strip()
    parsed = _parse_macos_version(raw_val)
    return {
        "status": parsed["status"],
        "product_version": raw_val,
        "parsed": parsed,
        "timed_out": False,
        "error_type": parsed["error_type"],
        "error": parsed["error"],
    }


def _read_uname_machine(
    effective_system: str,
    arch_override: Optional[str],
    runner: RunnerFn,
    timeout_s: float,
) -> str:
    if arch_override is not None:
        return str(arch_override)
    if effective_system == "Darwin":
        res = _invoke_runner(runner, ["uname", "-m"], timeout_s)
        if not res["timed_out"] and res["error_type"] is None and res["rc"] == 0:
            val = res["stdout"].strip()
            if val:
                return val
    return platform.uname().machine


def _normalise_probe_mac_ver(raw: Any) -> List[Any]:
    if isinstance(raw, (list, tuple)):
        rel = str(raw[0]) if len(raw) > 0 else ""
        ver_raw = raw[1] if len(raw) > 1 and isinstance(raw[1], (list, tuple)) else ["", "", ""]
        ver_triplet = [
            str(ver_raw[0]) if len(ver_raw) > 0 else "",
            str(ver_raw[1]) if len(ver_raw) > 1 else "",
            str(ver_raw[2]) if len(ver_raw) > 2 else "",
        ]
        mach = str(raw[2]) if len(raw) > 2 else ""
        return [rel, ver_triplet, mach]
    return ["", ["", "", ""], ""]


def _normalise_ensurepip_cli(
    base_info: Dict[str, Any],
    cli_res: Dict[str, Any],
) -> Dict[str, Any]:
    info = dict(base_info)
    info["cli_exit_code"] = cli_res["rc"]
    info["cli_stdout"] = cli_res["stdout"].strip()
    info["cli_stderr"] = cli_res["stderr"].strip()
    info["cli_timed_out"] = bool(cli_res["timed_out"])

    if cli_res["timed_out"]:
        info["available"] = False
        info["status"] = "timeout"
        info["error_type"] = info.get("error_type") or cli_res["error_type"]
        info["error"] = info.get("error") or cli_res["error"]
    elif cli_res["error_type"] is not None:
        info["available"] = False
        info["status"] = "error"
        info["error_type"] = info.get("error_type") or cli_res["error_type"]
        info["error"] = info.get("error") or cli_res["error"]
    elif info.get("importable") and cli_res["rc"] == 0:
        info["available"] = True
        info["status"] = "ok"
        if not info.get("version") and info["cli_stdout"]:
            info["version"] = info["cli_stdout"]
    else:
        info["available"] = False
        detail = info["cli_stderr"] or info.get("error") or info["cli_stdout"]
        if "ValueError" in (detail or ""):
            info["status"] = "value_error"
            info["error_type"] = info.get("error_type") or "ValueError"
        else:
            info["status"] = "error"
            info["error_type"] = info.get("error_type") or "EnsurePipError"
        info["error"] = detail or "ensurepip exited with code {0}".format(cli_res["rc"])
    return info


def _normalise_pip_cli(
    base_info: Dict[str, Any],
    cli_res: Dict[str, Any],
) -> Dict[str, Any]:
    info = dict(base_info)
    info["cli_exit_code"] = cli_res["rc"]
    info["cli_stdout"] = cli_res["stdout"].strip()
    info["cli_stderr"] = cli_res["stderr"].strip()
    info["cli_timed_out"] = bool(cli_res["timed_out"])

    if cli_res["timed_out"]:
        info["available"] = False
        info["status"] = "timeout"
        info["error_type"] = info.get("error_type") or cli_res["error_type"]
        info["error"] = info.get("error") or cli_res["error"]
    elif cli_res["error_type"] is not None:
        info["available"] = False
        info["status"] = "error"
        info["error_type"] = info.get("error_type") or cli_res["error_type"]
        info["error"] = info.get("error") or cli_res["error"]
    elif info.get("importable") and cli_res["rc"] == 0:
        info["available"] = True
        info["status"] = "ok"
        if not info.get("version") and info["cli_stdout"]:
            info["version"] = info["cli_stdout"]
    else:
        info["available"] = False
        detail = info["cli_stderr"] or info.get("error") or info["cli_stdout"]
        if "ValueError" in (detail or ""):
            info["status"] = "value_error"
            info["error_type"] = info.get("error_type") or "ValueError"
        else:
            info["status"] = "missing" if not info.get("importable") else "error"
            info["error_type"] = info.get("error_type") or "PipError"
        info["error"] = detail or "pip exited with code {0}".format(cli_res["rc"])
    return info


def _probe_interpreter(
    exe: str,
    observed_paths: List[str],
    effective_system: str,
    runner: RunnerFn,
    timeout_s: float,
) -> Dict[str, Any]:
    probe_res = _invoke_runner(runner, [exe, "-I", "-c", _INTERPRETER_PROBE_SCRIPT], timeout_s)
    data = _extract_json_object(probe_res["stdout"]) if (
        not probe_res["timed_out"] and probe_res["error_type"] is None and probe_res["rc"] == 0
    ) else None

    if data is None:
        timed_out = bool(probe_res["timed_out"])
        if timed_out:
            probe_status = "timeout"
            err_type = probe_res["error_type"] or "TimeoutExpired"
            err_msg = probe_res["error"] or "Interpreter probe timed out"
        elif probe_res["error_type"] is not None:
            probe_status = "error"
            err_type = probe_res["error_type"]
            err_msg = probe_res["error"] or ""
        else:
            probe_status = "error"
            err_type = "ProbeError"
            err_msg = (
                probe_res["stderr"].strip()
                or probe_res["stdout"].strip()
                or "exit code {0}".format(probe_res["rc"])
            )

        skip_status = "skipped_after_probe_timeout" if timed_out else "skipped_after_probe_error"
        return {
            "requested_path": exe,
            "observed_paths": list(observed_paths),
            "executable": exe,
            "real_path": os.path.realpath(exe),
            "probe_status": probe_status,
            "probe_timed_out": timed_out,
            "probe_error_type": err_type,
            "probe_error": err_msg,
            "version": "",
            "sys_version": "",
            "version_info": [],
            "architecture": "",
            "system": "",
            "release": "",
            "mac_ver": ["", ["", "", ""], ""],
            "mac_ver_parsed": None,
            "mac_ver_error_type": None,
            "mac_ver_error": None,
            "ensurepip": {
                "importable": False,
                "available": False,
                "status": skip_status,
                "version": None,
                "cli_timed_out": timed_out,
                "error_type": err_type,
                "error": err_msg,
            },
            "pip": {
                "importable": False,
                "available": False,
                "status": skip_status,
                "version": None,
                "cli_timed_out": timed_out,
                "error_type": err_type,
                "error": err_msg,
            },
            "packaging_tags": {
                "status": skip_status,
                "sample_tags": [],
                "error_type": err_type,
                "error": err_msg,
            },
            "truststore": {
                "status": skip_status,
                "source": None,
                "error_type": err_type,
                "error": err_msg,
                "probes": {},
            },
            "pumapy": {
                "installed": False,
                "version": None,
                "metadata_error_type": err_type,
                "metadata_error": err_msg,
                "ios_module": IOS_IMPORT_TARGET,
                "ios_importable": False,
                "ios_error_type": err_type,
                "ios_error": err_msg,
            },
            "is_healthy": False,
        }

    mac_ver = _normalise_probe_mac_ver(data.get("mac_ver"))
    mac_ver_err_type = data.get("mac_ver_error_type")
    mac_ver_err = data.get("mac_ver_error")
    interp_system = str(data.get("system") or effective_system)

    if interp_system == "Darwin" or effective_system == "Darwin":
        if mac_ver_err_type:
            mac_ver_parsed: Optional[Dict[str, Any]] = {
                "status": "malformed" if mac_ver_err_type == "ValueError" else "error",
                "raw": mac_ver[0],
                "normalised": None,
                "tuple": None,
                "error_type": str(mac_ver_err_type),
                "error": str(mac_ver_err or ""),
            }
        else:
            mac_ver_parsed = _parse_macos_version(mac_ver[0])
    else:
        mac_ver_parsed = None

    ep_cli = _invoke_runner(runner, [exe, "-I", "-m", "ensurepip", "--version"], timeout_s)
    ensurepip_info = _normalise_ensurepip_cli(
        dict(data.get("ensurepip") or {}),
        ep_cli,
    )

    pip_cli = _invoke_runner(runner, [exe, "-I", "-m", "pip", "--version"], timeout_s)
    pip_info = _normalise_pip_cli(
        dict(data.get("pip") or {}),
        pip_cli,
    )

    raw_version = str(data.get("version") or "")
    ver_info = data.get("version_info")
    if isinstance(ver_info, (list, tuple)) and len(ver_info) >= 2:
        version_tuple = [int(ver_info[0]), int(ver_info[1])]
        if len(ver_info) >= 3:
            version_tuple.append(int(ver_info[2]))
    else:
        version_tuple = _parse_python_version_tuple(raw_version)

    packaging_info = dict(data.get("packaging_tags") or {})
    truststore_info = dict(data.get("truststore") or {})
    pumapy_info = dict(data.get("pumapy") or {})
    pumapy_info.setdefault("ios_module", IOS_IMPORT_TARGET)

    return {
        "requested_path": exe,
        "observed_paths": list(observed_paths),
        "executable": str(data.get("executable") or exe),
        "real_path": str(data.get("real_path") or os.path.realpath(exe)),
        "probe_status": "ok",
        "probe_timed_out": False,
        "probe_error_type": None,
        "probe_error": None,
        "version": raw_version,
        "sys_version": str(data.get("sys_version") or raw_version),
        "version_info": version_tuple,
        "architecture": str(data.get("architecture") or ""),
        "system": interp_system,
        "release": str(data.get("release") or ""),
        "mac_ver": mac_ver,
        "mac_ver_parsed": mac_ver_parsed,
        "mac_ver_error_type": mac_ver_err_type,
        "mac_ver_error": mac_ver_err,
        "ensurepip": ensurepip_info,
        "pip": pip_info,
        "packaging_tags": packaging_info,
        "truststore": truststore_info,
        "pumapy": pumapy_info,
        "is_healthy": False,
    }


def _make_finding(
    code: str,
    category: str,
    severity: str,
    summary: str,
    *,
    scope: str = "host",
    interpreter: Optional[str] = None,
    evidence: Optional[Dict[str, Any]] = None,
    error_type: Optional[str] = None,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "code": code,
        "category": category,
        "severity": severity,
        "scope": scope,
        "interpreter": interpreter,
        "summary": summary,
        "evidence": evidence if evidence is not None else {},
        "error_type": error_type,
        "error": error,
    }


def _supports_canvas_python(version_info: Sequence[int]) -> bool:
    if len(version_info) < 2:
        return False
    pair = (int(version_info[0]), int(version_info[1]))
    return MIN_CANVAS_PYTHON <= pair < MAX_CANVAS_PYTHON_EXCLUSIVE


def _is_darwin_interpreter_metadata_clean(
    interp: Dict[str, Any],
    reference_tuple: Optional[List[int]],
) -> bool:
    if interp.get("probe_status") != "ok":
        return False
    mv_parsed = interp.get("mac_ver_parsed")
    if not mv_parsed or mv_parsed.get("status") != "ok":
        return False
    if reference_tuple is not None and mv_parsed.get("tuple") != reference_tuple:
        return False
    return True


def _is_darwin_interpreter_fully_healthy(
    interp: Dict[str, Any],
    reference_tuple: Optional[List[int]],
) -> bool:
    if not _is_darwin_interpreter_metadata_clean(interp, reference_tuple):
        return False
    if not _supports_canvas_python(interp.get("version_info") or []):
        return False
    if not (interp.get("ensurepip") or {}).get("available"):
        return False
    if not (interp.get("pip") or {}).get("available"):
        return False
    if (interp.get("packaging_tags") or {}).get("status") != "ok":
        return False
    if (interp.get("truststore") or {}).get("status") != "ok":
        return False
    pumapy = interp.get("pumapy") or {}
    if not pumapy.get("installed") or pumapy.get("version") != REQUIRED_PUMA_VERSION:
        return False
    if not pumapy.get("ios_importable"):
        return False
    return True


def _classify_findings(
    effective_system: str,
    sw_vers: Dict[str, Any],
    plist_info: Dict[str, Any],
    compat_info: Dict[str, Any],
    interpreters: List[Dict[str, Any]],
) -> Tuple[str, str, List[Dict[str, Any]], List[str]]:
    findings: List[Dict[str, Any]] = []

    if effective_system != "Darwin":
        for interp in interpreters:
            if interp.get("probe_timed_out"):
                findings.append(
                    _make_finding(
                        "interpreter_probe_timeout",
                        "unconfirmed_root_cause",
                        "error",
                        "Interpreter probe timed out on non-Darwin host.",
                        scope="interpreter",
                        interpreter=interp["requested_path"],
                        error_type=interp.get("probe_error_type"),
                        error=interp.get("probe_error"),
                    )
                )
        findings.append(
            _make_finding(
                "non_darwin_host",
                "unconfirmed_root_cause",
                "warning",
                (
                    "Host OS is {0!r}, not Darwin. macOS metadata probes (sw_vers, "
                    "SystemVersion.plist, platform.mac_ver) are not applicable here; "
                    "Root cause remains unconfirmed until run on the affected Mac."
                ).format(effective_system),
                scope="host",
                evidence={"os_system": effective_system},
            )
        )
        return (
            "unconfirmed_root_cause",
            "Non-Darwin host ({0}); macOS version-parsing root cause cannot be confirmed here.".format(
                effective_system
            ),
            findings,
            [],
        )

    # --- Darwin host metadata evaluation ---
    sw_parsed = sw_vers.get("parsed")
    pv_parsed = plist_info.get("product_version_parsed")
    puv_raw = (plist_info.get("fields") or {}).get("ProductUserVisibleVersion")
    puv_parsed = _parse_macos_version(puv_raw) if puv_raw else None

    sw_ok = sw_vers.get("status") == "ok" and sw_parsed is not None and sw_parsed["status"] == "ok"
    pv_ok = plist_info.get("status") == "ok" and pv_parsed is not None and pv_parsed["status"] == "ok"
    puv_ok = puv_parsed is not None and puv_parsed["status"] == "ok"

    compat_is_compat1 = bool(compat_info["present"] and str(compat_info["value"]).strip() == "1")

    if sw_vers.get("status") == "timeout":
        findings.append(
            _make_finding(
                "sw_vers_timeout",
                "unconfirmed_root_cause",
                "error",
                "sw_vers -productVersion timed out.",
                scope="host",
                error_type=sw_vers.get("error_type"),
                error=sw_vers.get("error"),
            )
        )
    elif sw_vers.get("status") == "missing":
        findings.append(
            _make_finding(
                "sw_vers_missing",
                "metadata_missing",
                "error",
                "sw_vers -productVersion returned a blank or missing version string.",
                scope="host",
                evidence={"product_version": sw_vers.get("product_version")},
                error_type=sw_vers.get("error_type"),
                error=sw_vers.get("error"),
            )
        )
    elif sw_vers.get("status") == "malformed":
        findings.append(
            _make_finding(
                "sw_vers_malformed",
                "metadata_malformed",
                "error",
                "sw_vers -productVersion returned an unparseable version string.",
                scope="host",
                evidence={"product_version": sw_vers.get("product_version")},
                error_type=sw_vers.get("error_type"),
                error=sw_vers.get("error"),
            )
        )
    elif sw_vers.get("status") == "error":
        findings.append(
            _make_finding(
                "sw_vers_error",
                "unconfirmed_root_cause",
                "error",
                "sw_vers -productVersion failed to execute cleanly.",
                scope="host",
                error_type=sw_vers.get("error_type"),
                error=sw_vers.get("error"),
            )
        )

    plist_status = plist_info.get("status")
    if plist_status in ("missing", "permission_denied"):
        findings.append(
            _make_finding(
                "system_version_plist_missing",
                "metadata_missing",
                "error",
                "SystemVersion.plist ProductVersion is missing, blank, or unreadable.",
                scope="host",
                evidence={
                    "plist_status": plist_status,
                    "product_version": (plist_info.get("fields") or {}).get("ProductVersion"),
                },
                error_type=plist_info.get("error_type"),
                error=plist_info.get("error"),
            )
        )
    elif plist_status == "malformed":
        findings.append(
            _make_finding(
                "system_version_plist_malformed",
                "metadata_malformed",
                "error",
                "SystemVersion.plist ProductVersion is malformed and unparseable.",
                scope="host",
                evidence={
                    "product_version": (plist_info.get("fields") or {}).get("ProductVersion"),
                },
                error_type=plist_info.get("error_type"),
                error=plist_info.get("error"),
            )
        )
    elif plist_status == "plistlib_import_error":
        findings.append(
            _make_finding(
                "system_version_plist_import_error",
                "unconfirmed_root_cause",
                "error",
                "Failed to import plistlib/pyexpat to read SystemVersion.plist; independent probes continued.",
                scope="host",
                evidence={
                    "plist_status": plist_status,
                    "plistlib_import_error": True,
                    "error_message": plist_info.get("error_message") or plist_info.get("error"),
                },
                error_type=plist_info.get("error_type"),
                error=plist_info.get("error"),
            )
        )
    elif plist_status in ("invalid_plist", "error"):
        findings.append(
            _make_finding(
                "system_version_plist_error",
                "metadata_malformed" if plist_status == "invalid_plist" else "unconfirmed_root_cause",
                "error",
                "Failed to parse SystemVersion.plist.",
                scope="host",
                evidence={"plist_status": plist_status},
                error_type=plist_info.get("error_type"),
                error=plist_info.get("error"),
            )
        )

    if puv_parsed is not None and puv_parsed["status"] == "malformed":
        findings.append(
            _make_finding(
                "plist_user_visible_version_malformed",
                "metadata_malformed",
                "error",
                "SystemVersion.plist ProductUserVisibleVersion is malformed.",
                scope="host",
                evidence={"product_user_visible_version": puv_raw},
                error_type=puv_parsed["error_type"],
                error=puv_parsed["error"],
            )
        )

    if sw_ok and pv_ok and sw_parsed["tuple"] != pv_parsed["tuple"]:
        compat_note = (
            " with SYSTEM_VERSION_COMPAT=1"
            if compat_is_compat1
            else ""
        )
        findings.append(
            _make_finding(
                "sw_vers_plist_conflict",
                "metadata_conflict",
                "error",
                (
                    "sw_vers -productVersion ({0}) disagrees with SystemVersion.plist "
                    "ProductVersion ({1}){2}."
                ).format(sw_parsed["raw"], pv_parsed["raw"], compat_note),
                scope="host",
                evidence={
                    "sw_vers_product_version": sw_parsed["raw"],
                    "plist_product_version": pv_parsed["raw"],
                    "system_version_compat_present": compat_info["present"],
                    "system_version_compat_value": compat_info["value"],
                },
            )
        )
    elif pv_ok and puv_ok and pv_parsed["tuple"] != puv_parsed["tuple"]:
        findings.append(
            _make_finding(
                "plist_internal_version_conflict",
                "metadata_conflict",
                "error",
                (
                    "SystemVersion.plist ProductVersion ({0}) disagrees with "
                    "ProductUserVisibleVersion ({1})."
                ).format(pv_parsed["raw"], puv_parsed["raw"]),
                scope="host",
                evidence={
                    "plist_product_version": pv_parsed["raw"],
                    "plist_product_user_visible_version": puv_parsed["raw"],
                },
            )
        )
    elif compat_is_compat1:
        findings.append(
            _make_finding(
                "system_version_compat_set",
                "metadata_conflict",
                "warning",
                "SYSTEM_VERSION_COMPAT=1 is set in the environment and can alter macOS version reporting.",
                scope="host",
                evidence={
                    "system_version_compat_present": True,
                    "system_version_compat_value": compat_info["value"],
                },
            )
        )

    # Determine canonical host metadata reference tuple when host sources agree.
    reference_tuple: Optional[List[int]] = None
    if pv_ok and sw_ok and pv_parsed["tuple"] == sw_parsed["tuple"]:
        reference_tuple = list(pv_parsed["tuple"])
    elif pv_ok and not sw_ok:
        reference_tuple = list(pv_parsed["tuple"])
    elif sw_ok and not pv_ok:
        reference_tuple = list(sw_parsed["tuple"])

    host_metadata_consistent = pv_ok and sw_ok and pv_parsed["tuple"] == sw_parsed["tuple"]
    if puv_ok and pv_ok and puv_parsed["tuple"] != pv_parsed["tuple"]:
        host_metadata_consistent = False

    # Identify peer interpreters that read host metadata cleanly and/or pass all checks.
    metadata_clean_interps = [
        interp for interp in interpreters
        if _is_darwin_interpreter_metadata_clean(interp, reference_tuple)
    ]
    has_metadata_clean_peer = bool(metadata_clean_interps)

    healthy_paths: List[str] = []
    for interp in interpreters:
        healthy = host_metadata_consistent and _is_darwin_interpreter_fully_healthy(
            interp,
            reference_tuple,
        )
        interp["is_healthy"] = healthy
        if healthy:
            healthy_paths.append(interp["requested_path"])

    has_healthy_peer = bool(healthy_paths)

    any_timeout = any(
        interp.get("probe_timed_out")
        or (interp.get("ensurepip") or {}).get("cli_timed_out")
        or (interp.get("pip") or {}).get("cli_timed_out")
        for interp in interpreters
    ) or sw_vers.get("status") == "timeout"

    # --- Per-interpreter evaluation ---
    for interp in interpreters:
        path = interp["requested_path"]
        if interp.get("probe_status") == "timeout":
            findings.append(
                _make_finding(
                    "interpreter_probe_timeout",
                    "unconfirmed_root_cause",
                    "error",
                    "Interpreter probe timed out for {0}.".format(path),
                    scope="interpreter",
                    interpreter=path,
                    error_type=interp.get("probe_error_type"),
                    error=interp.get("probe_error"),
                )
            )
            continue

        if interp.get("probe_status") != "ok":
            findings.append(
                _make_finding(
                    "interpreter_probe_failed",
                    "interpreter_specific_failure" if has_metadata_clean_peer else "unconfirmed_root_cause",
                    "error",
                    "Failed to execute isolated read-only probe for {0}.".format(path),
                    scope="interpreter",
                    interpreter=path,
                    error_type=interp.get("probe_error_type"),
                    error=interp.get("probe_error"),
                )
            )
            continue

        mv_parsed = interp.get("mac_ver_parsed") or {}
        mv_status = mv_parsed.get("status")
        if mv_status == "missing":
            cat = "interpreter_specific_failure" if has_metadata_clean_peer else "metadata_missing"
            findings.append(
                _make_finding(
                    "mac_ver_empty",
                    cat,
                    "error",
                    "platform.mac_ver()[0] returned an empty string for {0}.".format(path),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"mac_ver": interp.get("mac_ver")},
                    error_type=mv_parsed.get("error_type"),
                    error=mv_parsed.get("error"),
                )
            )
        elif mv_status == "malformed":
            cat = "interpreter_specific_failure" if has_metadata_clean_peer else "metadata_malformed"
            findings.append(
                _make_finding(
                    "mac_ver_malformed",
                    cat,
                    "error",
                    "platform.mac_ver()[0] returned a malformed version for {0}.".format(path),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"mac_ver": interp.get("mac_ver")},
                    error_type=mv_parsed.get("error_type"),
                    error=mv_parsed.get("error"),
                )
            )
        elif mv_status == "ok" and reference_tuple is not None and mv_parsed.get("tuple") != reference_tuple:
            findings.append(
                _make_finding(
                    "mac_ver_host_conflict",
                    "metadata_conflict",
                    "error",
                    (
                        "Interpreter {0} reported platform.mac_ver()[0]={1}, disagreeing "
                        "with host metadata {2}."
                    ).format(
                        path,
                        mv_parsed.get("raw"),
                        ".".join(str(x) for x in reference_tuple),
                    ),
                    scope="interpreter",
                    interpreter=path,
                    evidence={
                        "interpreter_mac_ver": mv_parsed.get("raw"),
                        "sw_vers_product_version": sw_vers.get("product_version"),
                        "plist_product_version": (plist_info.get("fields") or {}).get("ProductVersion"),
                        "system_version_compat_present": compat_info["present"],
                        "system_version_compat_value": compat_info["value"],
                    },
                )
            )

        # ensurepip check
        ep = interp.get("ensurepip") or {}
        if not ep.get("available"):
            ep_status = ep.get("status")
            if ep_status == "timeout":
                ep_cat = "unconfirmed_root_cause"
            elif has_metadata_clean_peer:
                ep_cat = "interpreter_specific_failure"
            else:
                ep_cat = "unconfirmed_root_cause"
            findings.append(
                _make_finding(
                    "ensurepip_failed",
                    ep_cat,
                    "error",
                    "ensurepip failed for {0}.".format(path),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"status": ep_status, "cli_exit_code": ep.get("cli_exit_code")},
                    error_type=ep.get("error_type"),
                    error=ep.get("error"),
                )
            )

        # pip check
        pip_info = interp.get("pip") or {}
        if not pip_info.get("available"):
            pip_status = pip_info.get("status")
            if pip_status == "timeout":
                pip_cat = "unconfirmed_root_cause"
            elif has_healthy_peer:
                pip_cat = "interpreter_specific_failure" if _supports_canvas_python(interp.get("version_info") or []) else "package_incompatibility"
            elif has_metadata_clean_peer:
                pip_cat = "interpreter_specific_failure"
            else:
                pip_cat = "unconfirmed_root_cause"
            findings.append(
                _make_finding(
                    "pip_unavailable",
                    pip_cat,
                    "warning" if (ep.get("available") and not _supports_canvas_python(interp.get("version_info") or [])) else "error",
                    "pip is unavailable or failed for {0}.".format(path),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"status": pip_status, "cli_exit_code": pip_info.get("cli_exit_code")},
                    error_type=pip_info.get("error_type"),
                    error=pip_info.get("error"),
                )
            )

        # packaging.tags.mac_platforms check
        pkg_tags = interp.get("packaging_tags") or {}
        pkg_status = pkg_tags.get("status")
        if pkg_status != "ok":
            if pkg_status == "value_error":
                if has_metadata_clean_peer:
                    pkg_cat = "interpreter_specific_failure"
                elif mv_status == "malformed":
                    pkg_cat = "metadata_malformed"
                elif mv_status == "missing":
                    pkg_cat = "metadata_missing"
                else:
                    pkg_cat = "metadata_malformed"
            elif pkg_status == "missing":
                pkg_cat = "interpreter_specific_failure" if has_healthy_peer else "package_incompatibility"
            else:
                pkg_cat = "interpreter_specific_failure" if has_metadata_clean_peer else "unconfirmed_root_cause"
            findings.append(
                _make_finding(
                    "packaging_tags_failed",
                    pkg_cat,
                    "error" if pkg_status in ("value_error", "error") else "warning",
                    "packaging.tags.mac_platforms() failed for {0} (status={1}).".format(
                        path, pkg_status
                    ),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"status": pkg_status},
                    error_type=pkg_tags.get("error_type"),
                    error=pkg_tags.get("error"),
                )
            )

        # truststore / pip._vendor.truststore._macos check
        ts = interp.get("truststore") or {}
        ts_status = ts.get("status")
        if ts_status != "ok":
            if ts_status == "value_error":
                if has_metadata_clean_peer:
                    ts_cat = "interpreter_specific_failure"
                elif mv_status == "malformed":
                    ts_cat = "metadata_malformed"
                elif mv_status == "missing":
                    ts_cat = "metadata_missing"
                else:
                    ts_cat = "metadata_malformed"
            elif ts_status == "missing":
                ts_cat = "interpreter_specific_failure" if has_healthy_peer else "package_incompatibility"
            else:
                ts_cat = "interpreter_specific_failure" if has_metadata_clean_peer else "unconfirmed_root_cause"
            findings.append(
                _make_finding(
                    "truststore_probe_failed",
                    ts_cat,
                    "error" if ts_status in ("value_error", "error") else "warning",
                    "truststore macOS probe failed for {0} (status={1}).".format(path, ts_status),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"status": ts_status, "source": ts.get("source")},
                    error_type=ts.get("error_type"),
                    error=ts.get("error"),
                )
            )

        # Python version & pumapy / puma.apps.ios compatibility
        ver_info = interp.get("version_info") or []
        pumapy = interp.get("pumapy") or {}
        py_pair = (int(ver_info[0]), int(ver_info[1])) if len(ver_info) >= 2 else None
        is_canvas_py = _supports_canvas_python(ver_info)
        compat_sev = "warning" if has_healthy_peer else "error"

        if py_pair is not None and py_pair < MIN_PUMA_PYTHON:
            findings.append(
                _make_finding(
                    "python_below_pumapy_minimum",
                    "package_incompatibility",
                    compat_sev,
                    (
                        "Python {0} at {1} is below 3.11 and may resolve an older pumapy "
                        "release lacking {2}."
                    ).format(interp.get("version"), path, IOS_IMPORT_TARGET),
                    scope="interpreter",
                    interpreter=path,
                    evidence={
                        "python_version": interp.get("version"),
                        "pumapy_version": pumapy.get("version"),
                        "ios_importable": pumapy.get("ios_importable"),
                    },
                )
            )
        elif not is_canvas_py and py_pair is not None:
            findings.append(
                _make_finding(
                    "python_outside_canvas_range",
                    "package_incompatibility",
                    compat_sev,
                    "Python {0} at {1} is outside the supported range >=3.12,<3.13.".format(
                        interp.get("version"), path
                    ),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"python_version": interp.get("version")},
                )
            )

        if pumapy.get("installed") and pumapy.get("version") != REQUIRED_PUMA_VERSION:
            findings.append(
                _make_finding(
                    "pumapy_version_mismatch",
                    "package_incompatibility",
                    compat_sev,
                    "pumapy {0} at {1} does not match required version {2}.".format(
                        pumapy.get("version"), path, REQUIRED_PUMA_VERSION
                    ),
                    scope="interpreter",
                    interpreter=path,
                    evidence={
                        "pumapy_version": pumapy.get("version"),
                        "required_version": REQUIRED_PUMA_VERSION,
                    },
                )
            )
        elif not pumapy.get("installed") and is_canvas_py:
            findings.append(
                _make_finding(
                    "pumapy_not_installed",
                    "package_incompatibility",
                    compat_sev,
                    "pumapy=={0} is not installed in {1}.".format(REQUIRED_PUMA_VERSION, path),
                    scope="interpreter",
                    interpreter=path,
                    evidence={"required_version": REQUIRED_PUMA_VERSION},
                    error_type=pumapy.get("metadata_error_type"),
                    error=pumapy.get("metadata_error"),
                )
            )

        if not pumapy.get("ios_importable"):
            findings.append(
                _make_finding(
                    "puma_ios_import_failed",
                    "package_incompatibility",
                    compat_sev,
                    "{0} could not be imported from {1}.".format(IOS_IMPORT_TARGET, path),
                    scope="interpreter",
                    interpreter=path,
                    evidence={
                        "pumapy_version": pumapy.get("version"),
                        "ios_module": IOS_IMPORT_TARGET,
                    },
                    error_type=pumapy.get("ios_error_type"),
                    error=pumapy.get("ios_error"),
                )
            )

    # --- Overall diagnosis category precedence ---
    error_categories = {f["category"] for f in findings if f["severity"] == "error"}
    all_categories = {f["category"] for f in findings}

    if "metadata_conflict" in error_categories:
        overall = "metadata_conflict"
        summary = "Conflicting macOS version metadata observed across host sources or interpreters."
    elif "metadata_malformed" in error_categories:
        overall = "metadata_malformed"
        summary = "Malformed macOS version metadata caused integer/version parsing failure."
    elif "metadata_missing" in error_categories:
        overall = "metadata_missing"
        summary = "Required macOS version metadata (sw_vers, SystemVersion.plist, or mac_ver) is missing or blank."
    elif "interpreter_specific_failure" in error_categories:
        overall = "interpreter_specific_failure"
        summary = (
            "One or more interpreters failed macOS/packaging/ensurepip checks while "
            "another interpreter read host metadata cleanly. Managed interpreter success "
            "is recovery only; root cause remains unconfirmed."
        )
    elif has_healthy_peer and not any_timeout and "metadata_conflict" not in all_categories:
        overall = "healthy"
        summary = (
            "Host macOS metadata is consistent and at least one Python >=3.12,<3.13 "
            "interpreter passed all probes including pumapy=={0} and {1}.".format(
                REQUIRED_PUMA_VERSION, IOS_IMPORT_TARGET
            )
        )
    elif "package_incompatibility" in error_categories and not any_timeout:
        overall = "package_incompatibility"
        summary = "Host metadata looks consistent, but candidate interpreters fail Python/pumapy compatibility checks."
    else:
        overall = "unconfirmed_root_cause"
        summary = "Probes completed without a confirmed causal explanation; inspect findings and timeouts."

    return overall, summary, findings, healthy_paths


def diagnose_macos_environment(
    runner: Optional[RunnerFn] = None,
    plist_reader: Optional[PlistReaderFn] = None,
    env_override: Optional[Mapping[str, str]] = None,
    interpreters: Optional[Sequence[str]] = None,
    os_system_override: Optional[str] = None,
    arch_override: Optional[str] = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> Dict[str, Any]:
    """Run read-only macOS environment diagnostics.

    Never mutates OS state, Python environments, or environment variables, and
    never reads or dumps keys from ``os.environ`` other than
    ``SYSTEM_VERSION_COMPAT``.
    """
    timeout_val = float(timeout_s)
    if timeout_val <= 0:
        raise ValueError("timeout_s must be greater than zero")

    run_fn: RunnerFn = runner if runner is not None else _default_runner
    env_src: Mapping[str, str] = env_override if env_override is not None else os.environ

    effective_system = str(os_system_override) if os_system_override is not None else platform.system()
    host_release = platform.release() if os_system_override is None else ""
    machine_arch = str(arch_override) if arch_override is not None else platform.machine()
    uname_machine = _read_uname_machine(effective_system, arch_override, run_fn, timeout_val)

    # Capture ONLY SYSTEM_VERSION_COMPAT presence and value; never dump os.environ.
    compat_present = "SYSTEM_VERSION_COMPAT" in env_src
    compat_raw_value = env_src.get("SYSTEM_VERSION_COMPAT")
    compat_value = None if compat_raw_value is None else str(compat_raw_value)
    compat_info: Dict[str, Any] = {
        "present": compat_present,
        "value": compat_value,
        "observation_mode": "read_only",
    }

    sw_vers = _read_sw_vers(effective_system, run_fn, timeout_val)
    plist_info = _read_system_version_plist(effective_system, plist_reader)

    if interpreters is not None:
        candidate_groups = _deduplicate_interpreters(interpreters)
    else:
        candidate_groups = _discover_interpreters(effective_system)

    interp_results: List[Dict[str, Any]] = []
    for primary_path, aliases in candidate_groups:
        interp_results.append(
            _probe_interpreter(primary_path, aliases, effective_system, run_fn, timeout_val)
        )

    diagnosis_category, summary, findings, healthy_paths = _classify_findings(
        effective_system=effective_system,
        sw_vers=sw_vers,
        plist_info=plist_info,
        compat_info=compat_info,
        interpreters=interp_results,
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at": _utc_now(),
        "diagnosis_category": diagnosis_category,
        "summary": summary,
        "host": {
            "os_system": effective_system,
            "os_release": host_release,
            "architecture": machine_arch,
            "uname_machine": uname_machine,
        },
        "system_version_compat": compat_info,
        "sw_vers": sw_vers,
        "system_version_plist": plist_info,
        "interpreters": interp_results,
        "healthy_interpreters": healthy_paths,
        "findings": findings,
        "managed_interpreter_success_is_recovery_only": True,
        "fg018_closed": False,
        "os_version_spoofed": False,
        "tls_verification_weakened": False,
        "full_env_dumped": False,
    }


def _collect_scrub_targets(
    report: Any,
    extra_usernames: Optional[Sequence[str]],
    extra_home_paths: Optional[Sequence[str]],
) -> Tuple[List[str], List[str]]:
    homes: List[str] = []
    users: List[str] = []

    def _add_home(val: str) -> None:
        text = (val or "").strip().rstrip("/\\")
        if len(text) >= 4 and text not in homes:
            homes.append(text)
            alt_fs = text.replace("\\", "/")
            if alt_fs not in homes:
                homes.append(alt_fs)
            alt_bs = text.replace("/", "\\")
            if alt_bs not in homes:
                homes.append(alt_bs)

    def _add_user(val: str, inferred: bool = False) -> None:
        name = (val or "").strip()
        if not name:
            return
        if inferred and (len(name) < 3 or name.lower() in _SKIP_INFERRED_USERNAMES):
            return
        if name not in users:
            users.append(name)

    try:
        home_path = Path.home()
        _add_home(str(home_path))
        if home_path.name and home_path.name.lower() not in _SKIP_INFERRED_USERNAMES:
            _add_user(home_path.name)
    except Exception:
        pass

    try:
        expanded = os.path.expanduser("~")
        if expanded and expanded != "~":
            _add_home(expanded)
    except Exception:
        pass

    try:
        _add_user(getpass.getuser())
    except Exception:
        pass

    for extra_home in extra_home_paths or ():
        _add_home(str(extra_home))
    for extra_user in extra_usernames or ():
        _add_user(str(extra_user))

    def _scan_strings(node: Any) -> None:
        if isinstance(node, str):
            for pat in (_POSIX_HOME_RE, _WIN_HOME_BS_RE, _WIN_HOME_FS_RE):
                for match in pat.finditer(node):
                    _add_user(match.group(2), inferred=True)
        elif isinstance(node, Mapping):
            for value in node.values():
                _scan_strings(value)
        elif isinstance(node, (list, tuple)):
            for item in node:
                _scan_strings(item)

    _scan_strings(report)
    homes.sort(key=len, reverse=True)
    users.sort(key=len, reverse=True)
    return homes, users


def _scrub_string(value: str, homes: Sequence[str], users: Sequence[str]) -> str:
    text = value
    for home in homes:
        if home:
            text = re.sub(re.escape(home), "<HOME>", text, flags=re.IGNORECASE)
    text = _POSIX_HOME_RE.sub(r"\1<USER>", text)
    text = _WIN_HOME_BS_RE.sub(r"\1<USER>", text)
    text = _WIN_HOME_FS_RE.sub(r"\1<USER>", text)
    text = _URL_CRED_RE.sub(r"\1<REDACTED>@", text)
    for pat, repl in _TOKEN_PATTERNS:
        text = pat.sub(repl, text)
    for user in users:
        if user:
            text = re.sub(
                r"(?<![A-Za-z0-9_])" + re.escape(user) + r"(?![A-Za-z0-9_])",
                "<USER>",
                text,
                flags=re.IGNORECASE,
            )
    return text


def sanitise_diag_report(
    report: Any,
    extra_usernames: Optional[Sequence[str]] = None,
    extra_home_paths: Optional[Sequence[str]] = None,
) -> Any:
    """Return a copy of a diagnostic report with paths, usernames, and tokens scrubbed."""
    homes, users = _collect_scrub_targets(report, extra_usernames, extra_home_paths)

    def _walk(node: Any) -> Any:
        if isinstance(node, str):
            return _scrub_string(node, homes, users)
        if isinstance(node, Mapping):
            out: Dict[str, Any] = {}
            for raw_key, raw_val in node.items():
                key_str = str(raw_key)
                if _SECRET_DICT_KEY_RE.match(key_str):
                    out[key_str] = "<REDACTED_TOKEN>"
                else:
                    out[key_str] = _walk(raw_val)
            return out
        if isinstance(node, list):
            return [_walk(item) for item in node]
        if isinstance(node, tuple):
            return [_walk(item) for item in node]
        return node

    sanitised = _walk(report)
    if isinstance(sanitised, dict):
        if "managed_interpreter_success_is_recovery_only" in sanitised:
            sanitised["managed_interpreter_success_is_recovery_only"] = True
        if "fg018_closed" in sanitised:
            sanitised["fg018_closed"] = False
        if "os_version_spoofed" in sanitised:
            sanitised["os_version_spoofed"] = False
        if "tls_verification_weakened" in sanitised:
            sanitised["tls_verification_weakened"] = False
        if "full_env_dumped" in sanitised:
            sanitised["full_env_dumped"] = False
    return sanitised


def _format_human_summary(report: Dict[str, Any]) -> str:
    host = report.get("host") or {}
    compat = report.get("system_version_compat") or {}
    sw_vers = report.get("sw_vers") or {}
    plist = report.get("system_version_plist") or {}
    plist_fields = plist.get("fields") or {}

    lines: List[str] = [
        "PUMA Canvas macOS Diagnostics ({0})".format(report.get("schema_version")),
        "Diagnosis: {0}".format(report.get("diagnosis_category")),
        "Summary: {0}".format(report.get("summary")),
        "Host: {0} / {1} (uname -m: {2})".format(
            host.get("os_system") or "unknown",
            host.get("architecture") or "unknown",
            host.get("uname_machine") or "unknown",
        ),
        "sw_vers -productVersion: {0} (status={1})".format(
            sw_vers.get("product_version") if sw_vers.get("product_version") is not None else "<n/a>",
            sw_vers.get("status"),
        ),
        "SystemVersion.plist: ProductVersion={0}, ProductUserVisibleVersion={1}, ProductBuildVersion={2} (status={3})".format(
            plist_fields.get("ProductVersion") if plist_fields.get("ProductVersion") is not None else "<n/a>",
            plist_fields.get("ProductUserVisibleVersion") if plist_fields.get("ProductUserVisibleVersion") is not None else "<n/a>",
            plist_fields.get("ProductBuildVersion") if plist_fields.get("ProductBuildVersion") is not None else "<n/a>",
            plist.get("status"),
        ),
        "SYSTEM_VERSION_COMPAT: {0}".format(
            compat.get("value") if compat.get("present") else "<unset>"
        ),
        "Interpreters probed: {0} (healthy: {1})".format(
            len(report.get("interpreters") or []),
            len(report.get("healthy_interpreters") or []),
        ),
    ]
    for interp in report.get("interpreters") or []:
        mv = interp.get("mac_ver") or ["", ["", "", ""], ""]
        ep = interp.get("ensurepip") or {}
        pip_info = interp.get("pip") or {}
        pkg = interp.get("packaging_tags") or {}
        ts = interp.get("truststore") or {}
        puma = interp.get("pumapy") or {}
        lines.append(
            "  - {0} (py={1}, mac_ver={2!r}, ensurepip={3}, pip={4}, packaging={5}, truststore={6}, pumapy={7}, ios={8})".format(
                interp.get("requested_path"),
                interp.get("version") or "<unknown>",
                mv[0],
                ep.get("status"),
                pip_info.get("status"),
                pkg.get("status"),
                ts.get("status"),
                puma.get("version") or ("missing" if not puma.get("installed") else "unknown"),
                "ok" if puma.get("ios_importable") else "missing",
            )
        )
    findings = report.get("findings") or []
    if findings:
        lines.append("Findings ({0}):".format(len(findings)))
        for item in findings:
            lines.append(
                "  [{0}/{1}] {2}: {3}".format(
                    item.get("severity"),
                    item.get("category"),
                    item.get("code"),
                    item.get("summary"),
                )
            )
    lines.append(
        "Invariants: managed_interpreter_success_is_recovery_only={0}, fg018_closed={1}, "
        "os_version_spoofed={2}, tls_verification_weakened={3}, full_env_dumped={4}".format(
            report.get("managed_interpreter_success_is_recovery_only"),
            report.get("fg018_closed"),
            report.get("os_version_spoofed"),
            report.get("tls_verification_weakened"),
            report.get("full_env_dumped"),
        )
    )
    return "\n".join(lines)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.parent / ".{0}.{1}.{2}.tmp".format(
        path.name,
        os.getpid(),
        uuid.uuid4().hex[:8],
    )
    try:
        with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(payload, indent=2) + "\n")
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only macOS environment diagnostics for PUMA Canvas."
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit JSON diagnostic report to stdout.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional path to write the JSON diagnostic report atomically.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help="Per-probe subprocess timeout in seconds (default: 8.0).",
    )
    parser.add_argument(
        "--interpreter",
        action="append",
        dest="interpreters",
        default=None,
        help="Explicit Python interpreter path to probe (may be repeated).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        sys.stderr.write("error: --timeout must be greater than zero\n")
        return 2

    report = diagnose_macos_environment(
        interpreters=args.interpreters if args.interpreters else None,
        timeout_s=args.timeout,
    )

    if args.output:
        try:
            _atomic_write_json(Path(args.output), report)
        except OSError as exc:
            sys.stderr.write("error: failed to write output: {0}\n".format(exc))
            return 2

    if args.as_json:
        sys.stdout.write(json.dumps(report, indent=2) + "\n")
    else:
        sys.stdout.write(_format_human_summary(report) + "\n")
        if args.output:
            sys.stdout.write("Report written to: {0}\n".format(args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
