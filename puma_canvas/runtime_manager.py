"""Managed runtime probing, verification, SBOM generation, and staged lifecycle.

Contract: ``canvas.runtime/1``

Design rules:
- Pure Python 3.12 standard library top-level imports only, so diagnostics and
  recovery continue to work when ``pumapy`` or ``pip`` is absent or broken.
- Never sets ``SYSTEM_VERSION_COMPAT``, never spoofs operating-system versions,
  never passes ``--break-system-packages``, and never weakens TLS verification
  (no ``--trusted-host``).
- Never mutates or deletes directories lacking the managed marker file
  ``.canvas-managed-runtime.json``.
- Never kills processes automatically during diagnostics.
- Uses staged sibling directories and atomic rename swaps with backup retention
  for safe upgrades, partial-failure preservation, and rollback.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform as _platform
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable
import uuid
import zipfile

SCHEMA_VERSION = "canvas.runtime/1"
BUNDLE_SCHEMA_VERSION = "canvas.offline-bundle/1"
MANAGED_MARKER_FILENAME = ".canvas-managed-runtime.json"
RECEIPT_FILENAME = "install-receipt.json"
BUNDLE_MANIFEST_FILENAME = "bundle-manifest.json"
SBOM_FILENAME = "sbom.cdx.json"
LICENCE_REGISTER_FILENAME = "LICENCE_REGISTER.md"
MANAGED_BY_ID = "puma_canvas.runtime_manager"

DEFAULT_LOCK_FILENAME = "requirements-canvas-native-win-amd64-py312.lock"
REQUIRED_PUMA_VERSION = "7.1.0"
MIN_CANVAS_PYTHON = (3, 12)
MAX_CANVAS_PYTHON_EXCLUSIVE = (3, 13)
MIN_PUMA_PYTHON = (3, 11)
KEY_PACKAGES = ("pumapy", "lxml", "openpyxl", "XlsxWriter")
IOS_READINESS_MODULE = "puma.apps.ios.safari"

# Licences attested by repository files (LICENSE, pyproject.toml, and
# THIRD_PARTY_NOTICES.md) and verified against installed .dist-info/METADATA
# for all 33 locked win-amd64 wheels (31 darwin-arm64). Unlisted packages
# return "unknown" unless read directly from wheel .dist-info/METADATA.
ATTESTED_LICENCES: dict[str, str] = {
    "puma-canvas": "EUPL-1.2",
    "adb-pywrapper": "EUPL-1.2",
    "appium-python-client": "Apache-2.0",
    "attrs": "MIT",
    "certifi": "MPL-2.0",
    "cffi": "MIT-0",
    "charset-normalizer": "MIT",
    "et-xmlfile": "MIT",
    "geographiclib": "MIT",
    "geopy": "MIT",
    "gpxpy": "Apache-2.0",
    "h11": "MIT",
    "idna": "BSD-3-Clause",
    "lxml": "BSD-3-Clause",
    "openpyxl": "MIT",
    "outcome": "MIT OR Apache-2.0",
    "packaging": "Apache-2.0 OR BSD-2-Clause",
    "pillow": "MIT-CMU",
    "pumapy": "EUPL-1.2",
    "pycparser": "BSD-3-Clause",
    "pysocks": "BSD-3-Clause",
    "pytesseract": "Apache-2.0",
    "requests": "Apache-2.0",
    "selenium": "Apache-2.0",
    "setuptools": "MIT",
    "sniffio": "MIT OR Apache-2.0",
    "sortedcontainers": "Apache-2.0",
    "trio": "MIT OR Apache-2.0",
    "trio-websocket": "MIT",
    "typing-extensions": "PSF-2.0",
    "urllib3": "MIT",
    "websocket-client": "Apache-2.0",
    "wsproto": "MIT",
    "xlsxwriter": "BSD-2-Clause",
}

REPARSE_POINT_ATTR = 0x0400
SHA256_RE = re.compile(r"^[a-fA-F0-9]{64}$")
PIN_LINE_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\;]+)")
HASH_ARG_RE = re.compile(r"--hash=sha256:([a-fA-F0-9]{64})")
WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
SPDX_SIMPLE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.+-]*$")

MACOS_DIAGNOSTIC_COMMANDS: tuple[str, ...] = (
    "sw_vers -productVersion",
    "printf 'SYSTEM_VERSION_COMPAT=%s\\n' \"${SYSTEM_VERSION_COMPAT:-<unset>}\"",
    "ls -la /System/Library/CoreServices/SystemVersion.plist",
    "plutil -p /System/Library/CoreServices/SystemVersion.plist",
    "python3 -m platform",
    "uv python list",
)

# Executed inside the target interpreter with ``-I`` so site isolation applies
# and zero third-party packages are required by the caller.
_TARGET_PROBE_SCRIPT = r"""
import importlib
import importlib.metadata as md
import json
import os
import platform
import struct
import sys

out = {
    "executable": sys.executable,
    "real_path": os.path.realpath(sys.executable),
    "version": platform.python_version(),
    "version_info": list(sys.version_info[:3]),
    "architecture": platform.machine(),
    "pointer_bits": struct.calcsize("P") * 8,
    "system": platform.system(),
    "release": platform.release(),
    "mac_ver": list(platform.mac_ver()),
}
out["mac_ver"][1] = list(out["mac_ver"][1])

ensurepip_info = {"importable": False, "version": None, "error_type": None, "error": None}
try:
    import ensurepip
    ensurepip_info["importable"] = True
    try:
        ensurepip_info["version"] = ensurepip.version()
    except Exception as exc:
        ensurepip_info["error_type"] = type(exc).__name__
        ensurepip_info["error"] = str(exc)
except Exception as exc:
    ensurepip_info["error_type"] = type(exc).__name__
    ensurepip_info["error"] = str(exc)
out["ensurepip"] = ensurepip_info

packaging_info = {"status": "missing", "sample_tags": [], "error_type": None, "error": None}
try:
    from packaging import tags as _pkg_tags
    packaging_info["status"] = "ok"
    if platform.system() == "Darwin":
        try:
            mac_tags = list(_pkg_tags.mac_platforms())
            packaging_info["sample_tags"] = mac_tags[:5]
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
except Exception as exc:
    packaging_info["status"] = "error"
    packaging_info["error_type"] = type(exc).__name__
    packaging_info["error"] = str(exc)
out["packaging_probe"] = packaging_info

truststore_info = {"status": "missing", "source": None, "error_type": None, "error": None}
ts_mod = None
ts_source = None
for mod_name in ("truststore", "pip._vendor.truststore"):
    try:
        ts_mod = importlib.import_module(mod_name)
        ts_source = mod_name
        break
    except Exception as exc:
        truststore_info["error_type"] = type(exc).__name__
        truststore_info["error"] = str(exc)
if ts_mod is not None:
    truststore_info["source"] = ts_source
    truststore_info["error_type"] = None
    truststore_info["error"] = None
    if platform.system() == "Darwin":
        try:
            importlib.import_module(ts_source + "._macos")
            truststore_info["status"] = "ok"
        except Exception as exc:
            truststore_info["status"] = "error"
            truststore_info["error_type"] = type(exc).__name__
            truststore_info["error"] = str(exc)
    else:
        truststore_info["status"] = "present_non_darwin"
out["truststore_probe"] = truststore_info

pkgs = {}
for pkg_name in ("pumapy", "lxml", "openpyxl", "XlsxWriter"):
    try:
        pkgs[pkg_name] = md.version(pkg_name)
    except md.PackageNotFoundError:
        pkgs[pkg_name] = None
    except Exception:
        pkgs[pkg_name] = None
out["packages"] = pkgs

print(json.dumps(out))
"""

_IOS_IMPORT_PROBE_SCRIPT = r"""
import importlib
import json
module_name = "puma.apps.ios.safari"
try:
    importlib.import_module(module_name)
    print(json.dumps({"module": module_name, "importable": True, "error_type": None, "error": None}))
except Exception as exc:
    print(json.dumps({"module": module_name, "importable": False, "error_type": type(exc).__name__, "error": str(exc)}))
"""

RunnerFn = Callable[[list[str], float], tuple[int, str, str]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalise_pkg_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", str(name or "").strip()).lower()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    _atomic_write_text(path, json.dumps(payload, indent=2, sort_keys=False) + "\n")


def _default_runner(cmd: list[str], timeout_s: float = 15.0) -> tuple[int, str, str]:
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
        return 124, "", f"Command timed out after {timeout_s}s: {cmd[0]}"
    except OSError as exc:
        return 126, "", str(exc)


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & REPARSE_POINT_ATTR)
    except OSError:
        return False


def _validate_relative_bundle_path(rel_path: str) -> str | None:
    """Return error description if ``rel_path`` violates bundle path rules."""
    if not isinstance(rel_path, str) or not rel_path:
        return "empty_or_non_string_path"
    if "\x00" in rel_path:
        return "null_byte_in_path"
    if "\\" in rel_path:
        return "backslash_not_allowed"
    if rel_path.startswith("/") or WINDOWS_DRIVE_RE.match(rel_path):
        return "absolute_path_not_allowed"
    parts = rel_path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "path_traversal_or_empty_segment"
    return None


def _parse_version_tuple(version_str: str | None) -> tuple[int, ...]:
    if not version_str:
        return ()
    parts: list[int] = []
    for piece in str(version_str).strip().split("."):
        m = re.match(r"^(\d+)", piece)
        if not m:
            break
        parts.append(int(m.group(1)))
    return tuple(parts)


def _supports_canvas_python(version_tuple: tuple[int, ...]) -> bool:
    """Return True strictly when version is within ``>=3.12,<3.13``."""
    return len(version_tuple) >= 2 and MIN_CANVAS_PYTHON <= version_tuple[:2] < MAX_CANVAS_PYTHON_EXCLUSIVE


def _simulate_macos_int_parse(mac_ver_release: str) -> tuple[bool, str | None, str | None]:
    """Check whether ``mac_ver_release.split('.')`` fails ``int()`` parsing."""
    try:
        parts = mac_ver_release.split(".")
        if len(parts) < 2:
            _ = int(parts[0])
            return False, "ValueError", "incomplete macOS version tuple"
        _ = (int(parts[0]), int(parts[1]))
        return True, None, None
    except ValueError as exc:
        return False, "ValueError", str(exc)


def _resolve_python_executable(python_exe: str | Path | None) -> str:
    if python_exe is None:
        return sys.executable
    return str(python_exe)


def _read_version_file(project_root: Path) -> str:
    version_path = project_root / "VERSION"
    if version_path.is_file():
        text = version_path.read_text(encoding="utf-8").strip()
        if text:
            return text
    return "0.0.0-unknown"


def _parse_requirements_lock(lock_path: Path) -> dict[str, Any]:
    """Parse a hash-pinned pip requirements lock file safely."""
    if not lock_path.is_file():
        return {
            "exists": False,
            "path": str(lock_path),
            "sha256": None,
            "package_count": 0,
            "all_pinned_and_hashed": False,
            "packages": [],
            "issues": [f"Lock file not found: {lock_path}"],
        }

    raw_bytes = lock_path.read_bytes()
    file_sha256 = hashlib.sha256(raw_bytes).hexdigest()
    text = raw_bytes.decode("utf-8-sig")

    packages: list[dict[str, Any]] = []
    issues: list[str] = []
    current: dict[str, Any] | None = None

    def _flush() -> None:
        nonlocal current
        if current is not None:
            if not current["hashes"]:
                issues.append(f"Package '{current['name']}=={current['version']}' is missing --hash=sha256.")
            packages.append(current)
            current = None

    for line_no, raw_line in enumerate(text.splitlines(), 1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("--hash="):
            if current is None:
                issues.append(f"Line {line_no}: orphan --hash entry without preceding package pin.")
                continue
            found = HASH_ARG_RE.findall(stripped)
            if not found:
                issues.append(f"Line {line_no}: unsupported or malformed hash format: {stripped}")
            else:
                for h in found:
                    h_low = h.lower()
                    if h_low not in current["hashes"]:
                        current["hashes"].append(h_low)
            continue
        if stripped.startswith("-"):
            issues.append(f"Line {line_no}: unexpected pip option in lock file: {stripped}")
            continue

        _flush()
        match = PIN_LINE_RE.match(stripped)
        if not match:
            issues.append(f"Line {line_no}: unpinned requirement: {stripped}")
            continue
        pkg_name = match.group(1)
        pkg_version = match.group(2)
        inline_hashes = [h.lower() for h in HASH_ARG_RE.findall(stripped)]
        current = {
            "name": pkg_name,
            "normalised_name": _normalise_pkg_name(pkg_name),
            "version": pkg_version,
            "hashes": list(dict.fromkeys(inline_hashes)),
        }
    _flush()

    seen: set[str] = set()
    for pkg in packages:
        key = pkg["normalised_name"]
        if key in seen:
            issues.append(f"Duplicate pinned package entry: {pkg['name']}")
        seen.add(key)

    return {
        "exists": True,
        "path": str(lock_path),
        "sha256": file_sha256,
        "package_count": len(packages),
        "all_pinned_and_hashed": bool(packages) and not issues,
        "packages": packages,
        "issues": issues,
    }


def _read_wheel_licence(wheel_path: Path) -> tuple[str | None, str]:
    """Extract licence identifier from a wheel's ``.dist-info/METADATA`` read-only."""
    try:
        with zipfile.ZipFile(wheel_path, "r") as zf:
            meta_names = [
                name for name in zf.namelist()
                if re.fullmatch(r"[^/]+\.dist-info/METADATA", name)
            ]
            if not meta_names:
                return None, "missing_metadata"
            raw = zf.read(meta_names[0]).decode("utf-8", errors="replace")
    except (OSError, zipfile.BadZipFile):
        return None, "unreadable_wheel"

    header_lines: list[str] = []
    for line in raw.splitlines():
        if not line.strip():
            break
        header_lines.append(line)

    lic_expr: str | None = None
    lic_field: str | None = None
    classifiers: list[str] = []
    for line in header_lines:
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key_low = key.strip().lower()
        val_clean = val.strip()
        if key_low == "license-expression" and val_clean:
            lic_expr = val_clean
        elif key_low == "license" and val_clean:
            lic_field = val_clean
        elif key_low == "classifier" and val_clean.startswith("License :: "):
            classifiers.append(val_clean)

    if lic_expr and lic_expr.upper() not in ("UNKNOWN", "NONE"):
        return lic_expr, "wheel_license_expression"
    if lic_field and lic_field.upper() not in ("UNKNOWN", "NONE") and "\n" not in lic_field and len(lic_field) <= 64:
        return lic_field, "wheel_license_header"
    if len(classifiers) == 1:
        tail = classifiers[0].split("::")[-1].strip()
        if tail and tail.upper() not in ("UNKNOWN", "OTHER/PROPRIETARY LICENSE"):
            return tail, "wheel_classifier"
    return None, "not_declared_in_wheel"


def _wheel_name_and_version(filename: str) -> tuple[str, str] | None:
    if not filename.endswith(".whl"):
        return None
    stem = filename[:-4]
    parts = stem.split("-")
    if len(parts) < 5:
        return None
    return parts[0], parts[1]


def _resolve_licence(
    pkg_name: str,
    wheel_path: Path | None = None,
) -> tuple[str, str]:
    if wheel_path is not None and wheel_path.is_file():
        found, source = _read_wheel_licence(wheel_path)
        if found:
            return found, source
    norm = _normalise_pkg_name(pkg_name)
    if norm in ATTESTED_LICENCES:
        return ATTESTED_LICENCES[norm], "repository_attested"
    return "unknown", "unverified"


def _normalise_mac_ver_override(
    mac_ver_override: str | tuple[str, tuple[str, str, str], str] | list[Any] | None,
) -> tuple[str, tuple[str, str, str], str] | None:
    if mac_ver_override is None:
        return None
    if isinstance(mac_ver_override, str):
        return (mac_ver_override, ("", "", ""), "")
    if isinstance(mac_ver_override, (tuple, list)) and len(mac_ver_override) == 3:
        rel = str(mac_ver_override[0])
        vinfo_raw = mac_ver_override[1]
        if isinstance(vinfo_raw, (tuple, list)) and len(vinfo_raw) == 3:
            vinfo = (str(vinfo_raw[0]), str(vinfo_raw[1]), str(vinfo_raw[2]))
        else:
            vinfo = ("", "", "")
        arch = str(mac_ver_override[2])
        return (rel, vinfo, arch)
    raise ValueError("mac_ver_override must be a string or a 3-tuple matching platform.mac_ver().")


def _extract_json_object(text: str) -> dict[str, Any] | None:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except ValueError:
        return None


def probe_python_platform_metadata(
    python_exe: str | Path | None = None,
    *,
    runner: RunnerFn | None = None,
    mac_ver_override: str | tuple[str, tuple[str, str, str], str] | list[Any] | None = None,
    sw_vers_override: str | None = None,
    env_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Probe interpreter, OS version, ``ensurepip``, ``packaging``, and ``truststore``.

    Deterministic overrides (``runner``, ``mac_ver_override``, ``sw_vers_override``,
    and ``env_override``) allow cross-platform unit tests to reproduce macOS metadata
    and ``ensurepip`` failures without modifying host state or spoofing OS versions.
    """
    run = runner or _default_runner
    env = env_override if env_override is not None else os.environ
    exe = _resolve_python_executable(python_exe)
    sys_ver_compat = env.get("SYSTEM_VERSION_COMPAT")
    override_mac = _normalise_mac_ver_override(mac_ver_override)

    probe_error: str | None = None
    rc, out, err = run([exe, "-I", "-c", _TARGET_PROBE_SCRIPT], 15.0)
    data = _extract_json_object(out) if rc == 0 else None
    if data is None:
        probe_error = (err or out or f"exit code {rc}").strip()
        data = {
            "executable": exe,
            "real_path": os.path.realpath(exe),
            "version": "",
            "version_info": [],
            "architecture": "",
            "pointer_bits": None,
            "system": "",
            "release": "",
            "mac_ver": ["", ["", "", ""], ""],
            "ensurepip": {"importable": False, "version": None, "error_type": "ProbeError", "error": probe_error},
            "packaging_probe": {"status": "unknown", "sample_tags": [], "error_type": "ProbeError", "error": probe_error},
            "truststore_probe": {"status": "unknown", "source": None, "error_type": "ProbeError", "error": probe_error},
            "packages": {},
        }

    detected_system = str(data.get("system") or "")
    darwin_context = (
        detected_system == "Darwin"
        or sw_vers_override is not None
        or override_mac is not None
    )

    if override_mac is not None:
        mac_ver_release = override_mac[0]
        mac_ver_tuple = [override_mac[0], list(override_mac[1]), override_mac[2]]
        mac_ver_source = "override"
    else:
        raw_mv = data.get("mac_ver") or ["", ["", "", ""], ""]
        mac_ver_release = str(raw_mv[0]) if raw_mv else ""
        mac_ver_tuple = raw_mv
        mac_ver_source = "interpreter_probe"

    if sw_vers_override is not None:
        sw_vers_info: dict[str, Any] = {
            "status": "ok" if str(sw_vers_override).strip() else "empty",
            "product_version": str(sw_vers_override).strip(),
            "source": "override",
            "error": None,
        }
    elif detected_system == "Darwin":
        sv_rc, sv_out, sv_err = run(["sw_vers", "-productVersion"], 5.0)
        sv_val = sv_out.strip()
        sw_vers_info = {
            "status": "ok" if sv_rc == 0 and sv_val else "failed",
            "product_version": sv_val if sv_rc == 0 else None,
            "source": "sw_vers",
            "error": None if sv_rc == 0 else (sv_err or sv_out or f"exit code {sv_rc}").strip(),
        }
    else:
        sw_vers_info = {
            "status": "not_applicable",
            "product_version": None,
            "source": "non_darwin",
            "error": None,
        }

    # Read-only ensurepip invocation catches stripped/broken bundled wheels even if import succeeds.
    ensurepip_info = dict(data.get("ensurepip") or {})
    ep_rc, ep_out, ep_err = run([exe, "-I", "-m", "ensurepip", "--version"], 10.0)
    ensurepip_info["cli_exit_code"] = ep_rc
    ensurepip_info["cli_stdout"] = ep_out.strip()
    ensurepip_info["cli_stderr"] = ep_err.strip()
    if ensurepip_info.get("importable") and ep_rc == 0:
        ensurepip_info["available"] = True
        ensurepip_info["status"] = "available"
    else:
        ensurepip_info["available"] = False
        ensurepip_info["status"] = "failed"
        ensurepip_info["failure_detail"] = (
            ep_err.strip()
            or ensurepip_info.get("error")
            or ep_out.strip()
            or f"ensurepip exited with code {ep_rc}"
        )

    packaging_probe = dict(data.get("packaging_probe") or {})
    truststore_probe = dict(data.get("truststore_probe") or {})

    # Deterministic check for empty macOS release string when inspecting Darwin metadata.
    empty_mac_ver = darwin_context and mac_ver_release == ""
    int_parse_ok = True
    int_parse_error: str | None = None
    if darwin_context:
        int_parse_ok, _, int_parse_error = _simulate_macos_int_parse(mac_ver_release)
        if override_mac is not None and not int_parse_ok:
            if packaging_probe.get("status") in ("not_applicable", "unknown", "ok"):
                packaging_probe = {
                    "status": "error",
                    "sample_tags": [],
                    "error_type": "ValueError",
                    "error": int_parse_error,
                    "source": "mac_ver_override_check",
                }
            if truststore_probe.get("status") in ("present_non_darwin", "unknown", "ok", "missing"):
                truststore_probe = {
                    "status": "error",
                    "source": truststore_probe.get("source") or "truststore._macos",
                    "error_type": "ValueError",
                    "error": int_parse_error,
                    "check_source": "mac_ver_override_check",
                }

    findings: list[dict[str, Any]] = []
    if probe_error is not None:
        findings.append({
            "code": "interpreter_probe_failed",
            "severity": "error",
            "summary": "Failed to execute the read-only Python platform probe.",
            "confirmed_observations": [f"Target interpreter '{exe}' probe failed: {probe_error}."],
            "unconfirmed_root_causes": [
                "Interpreter path may be missing, damaged, blocked by host policy, or incompatible with -I isolation.",
            ],
            "error_signature": probe_error,
            "recommended_actions": [
                "Verify the explicit interpreter path exists and is executable.",
                "Select an approved CPython 3.12 interpreter or a uv-managed interpreter.",
            ],
        })

    if empty_mac_ver or (
        darwin_context
        and (
            "invalid literal for int() with base 10: ''" in str(packaging_probe.get("error") or "")
            or "invalid literal for int() with base 10: ''" in str(truststore_probe.get("error") or "")
        )
    ):
        confirmed: list[str] = []
        if empty_mac_ver:
            confirmed.append(
                f"platform.mac_ver()[0] returned an empty string '' (source: {mac_ver_source})."
            )
        if sw_vers_info.get("product_version"):
            confirmed.append(
                f"sw_vers -productVersion reported '{sw_vers_info['product_version']}' (source: {sw_vers_info['source']})."
            )
        elif sw_vers_info.get("status") in ("failed", "empty"):
            confirmed.append("sw_vers -productVersion did not return a valid macOS version string.")
        if sys_ver_compat is not None:
            confirmed.append(f"SYSTEM_VERSION_COMPAT is set to '{sys_ver_compat}' (read-only observation).")
        else:
            confirmed.append("SYSTEM_VERSION_COMPAT is unset (read-only observation).")
        if packaging_probe.get("error"):
            confirmed.append(
                f"packaging.tags.mac_platforms() failed with {packaging_probe.get('error_type')}: {packaging_probe.get('error')}."
            )
        if truststore_probe.get("error"):
            confirmed.append(
                f"truststore macOS version probe failed with {truststore_probe.get('error_type')}: {truststore_probe.get('error')}."
            )
        findings.append({
            "code": "macos_empty_version_string",
            "severity": "error",
            "summary": (
                "Empty macOS version string triggers ValueError during integer version parsing "
                "in packaging.tags.mac_platforms() and truststore._macos."
            ),
            "confirmed_observations": confirmed,
            "unconfirmed_root_causes": [
                "Unconfirmed on this host: /System/Library/CoreServices/SystemVersion.plist may be unreadable, masked, or restricted inside the execution context.",
                "Unconfirmed on this host: the Python build may have been compiled or wrapped in an environment returning an empty release string from platform.mac_ver().",
                "Unconfirmed on this host: SYSTEM_VERSION_COMPAT inheritance or a parent launcher may be altering macOS version lookup behaviour.",
            ],
            "error_signature": (
                f"ValueError: {int_parse_error}"
                if int_parse_error and not int_parse_error.startswith("ValueError:")
                else (int_parse_error or "ValueError: invalid literal for int() with base 10: ''")
            ),
            "recommended_actions": [
                "Run the read-only macOS diagnostics commands without setting SYSTEM_VERSION_COMPAT or spoofing the OS version.",
                "Compare sw_vers -productVersion against python3 -m platform and /System/Library/CoreServices/SystemVersion.plist.",
                "Test a separate uv-managed standalone CPython 3.12 interpreter if the existing Python build remains broken.",
            ],
        })

    if not ensurepip_info["available"]:
        findings.append({
            "code": "ensurepip_unavailable",
            "severity": "error",
            "summary": "ensurepip failed during pre-install probing; stdlib venv creation cannot bootstrap pip.",
            "confirmed_observations": [
                f"ensurepip check failed: {ensurepip_info.get('failure_detail')}.",
            ],
            "unconfirmed_root_causes": [
                "Unconfirmed on this host: the Python distribution may omit bundled ensurepip wheels or fail while parsing macOS platform metadata.",
                "Unconfirmed on this host: interpreter site files or filesystem permissions may be incomplete.",
            ],
            "error_signature": str(ensurepip_info.get("failure_detail") or "ensurepip_failed"),
            "recommended_actions": [
                "Inspect sw_vers -productVersion, SYSTEM_VERSION_COMPAT, /System/Library/CoreServices/SystemVersion.plist, and python3 -m platform.",
                "Consider installing into a managed environment created with uv and a uv-managed CPython 3.12 interpreter.",
                "Do not pass --break-system-packages, --trusted-host, or spoof SYSTEM_VERSION_COMPAT.",
            ],
        })

    version_tuple = _parse_version_tuple(str(data.get("version") or ""))
    if version_tuple and version_tuple[:2] >= MAX_CANVAS_PYTHON_EXCLUSIVE:
        findings.append({
            "code": "python_above_canvas_maximum",
            "severity": "error",
            "summary": (
                f"Python {data.get('version')} is outside the qualified CPython range >=3.12,<3.13; "
                "Python 3.13+ is rejected until qualified."
            ),
            "confirmed_observations": [
                f"Detected interpreter version '{data.get('version')}' (>= 3.13).",
            ],
            "unconfirmed_root_causes": [
                "Unconfirmed on this host: native wheels and runtime compatibility for CPython 3.13+ have not been qualified for this release.",
            ],
            "error_signature": f"UnsupportedPythonVersion: {data.get('version')} (expected >=3.12,<3.13)",
            "recommended_actions": [
                "Select a CPython 3.12 (>=3.12,<3.13) interpreter or a uv-managed 3.12 interpreter.",
            ],
        })
    has_blocking_finding = any(f["severity"] == "error" for f in findings)
    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at": _utc_now(),
        "interpreter": {
            "executable": str(data.get("executable") or exe),
            "real_path": str(data.get("real_path") or os.path.realpath(exe)),
            "version": str(data.get("version") or ""),
            "version_tuple": list(version_tuple),
            "architecture": str(data.get("architecture") or ""),
            "pointer_bits": data.get("pointer_bits"),
            "supports_canvas": _supports_canvas_python(version_tuple),
            "supports_pumapy": version_tuple[:2] >= MIN_PUMA_PYTHON if version_tuple else False,
        },
        "platform": {
            "system": detected_system,
            "release": str(data.get("release") or ""),
            "darwin_context": darwin_context,
        },
        "mac_ver": {
            "release": mac_ver_release,
            "raw": mac_ver_tuple,
            "source": mac_ver_source,
            "empty_release": empty_mac_ver,
            "int_parse_ok": int_parse_ok,
        },
        "sw_vers": sw_vers_info,
        "system_version_compat": {
            "is_set": sys_ver_compat is not None,
            "value": sys_ver_compat,
            "observation_mode": "read_only",
        },
        "ensurepip": ensurepip_info,
        "packaging_probe": packaging_probe,
        "truststore_probe": truststore_probe,
        "packages": dict(data.get("packages") or {}),
        "findings": findings,
        "recommended_diagnostics": list(MACOS_DIAGNOSTIC_COMMANDS),
        "os_version_spoofed": False,
        "system_version_compat_modified": False,
        "ready_for_install": (
            not has_blocking_finding
            and _supports_canvas_python(version_tuple)
        ),
        "probe_error": probe_error,
    }


def _scan_orphaned_processes(runner: RunnerFn) -> dict[str, Any]:
    """Read-only process scan for Canvas, Appium, or remote_node processes."""
    current_pid = os.getpid()
    matches: list[dict[str, Any]] = []
    scan_error: str | None = None
    target_re = re.compile(r"(puma_canvas\.remote_node|appium|\bserver\.py\b)", re.IGNORECASE)

    if sys.platform == "win32":
        ps_cmd = (
            "Get-CimInstance Win32_Process | "
            "Where-Object { $_.CommandLine -and ($_.CommandLine -match 'puma_canvas\\.remote_node|appium|server\\.py') } | "
            "Select-Object ProcessId,ParentProcessId,Name,CommandLine | "
            "ConvertTo-Json -Compress"
        )
        rc, out, err = runner(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            10.0,
        )
        if rc != 0:
            scan_error = (err or out or f"exit code {rc}").strip()
        elif out.strip():
            try:
                parsed = json.loads(out)
                rows = parsed if isinstance(parsed, list) else [parsed]
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    pid = int(row.get("ProcessId") or 0)
                    if pid == current_pid or pid <= 0:
                        continue
                    cmdline = str(row.get("CommandLine") or "")
                    if "Get-CimInstance" in cmdline:
                        continue
                    if target_re.search(cmdline):
                        matches.append({
                            "pid": pid,
                            "ppid": int(row.get("ParentProcessId") or 0),
                            "name": str(row.get("Name") or ""),
                            "command": cmdline,
                        })
            except (ValueError, TypeError) as exc:
                scan_error = f"Failed to parse process list: {exc}"
    else:
        rc, out, err = runner(["ps", "-eo", "pid=,ppid=,comm=,args="], 10.0)
        if rc != 0:
            scan_error = (err or out or f"exit code {rc}").strip()
        else:
            for line in out.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                parts = stripped.split(None, 3)
                if len(parts) < 4:
                    continue
                try:
                    pid = int(parts[0])
                    ppid = int(parts[1])
                except ValueError:
                    continue
                if pid == current_pid or pid <= 0:
                    continue
                name, args = parts[2], parts[3]
                if target_re.search(args):
                    matches.append({
                        "pid": pid,
                        "ppid": ppid,
                        "name": name,
                        "command": args,
                    })

    return {
        "mode": "read_only_scan",
        "processes_killed": False,
        "count": len(matches),
        "processes": matches,
        "error": scan_error,
    }


def _check_wheelhouse(wheelhouse_dir: Path, lock_info: dict[str, Any] | None) -> dict[str, Any]:
    if not wheelhouse_dir.is_dir():
        return {
            "exists": False,
            "path": str(wheelhouse_dir),
            "wheel_count": 0,
            "verified": False,
            "matched_packages": [],
            "missing_packages": [],
            "hash_mismatches": [],
            "unverified_extra_wheels": [],
            "errors": [f"Wheelhouse directory not found: {wheelhouse_dir}"],
        }

    wheels: list[dict[str, Any]] = []
    by_norm_name: dict[str, list[dict[str, Any]]] = {}
    for entry in sorted(wheelhouse_dir.iterdir(), key=lambda p: p.name):
        if entry.is_file() and entry.suffix == ".whl":
            sha = _sha256_file(entry)
            parsed = _wheel_name_and_version(entry.name)
            info = {
                "file": entry.name,
                "size_bytes": entry.stat().st_size,
                "sha256": sha,
                "package": parsed[0] if parsed else None,
                "version": parsed[1] if parsed else None,
            }
            wheels.append(info)
            if parsed:
                by_norm_name.setdefault(_normalise_pkg_name(parsed[0]), []).append(info)

    matched: list[str] = []
    missing: list[str] = []
    mismatches: list[dict[str, Any]] = []
    extras: list[str] = []
    used_files: set[str] = set()

    if lock_info and lock_info.get("exists"):
        for pkg in lock_info.get("packages") or []:
            norm = pkg["normalised_name"]
            allowed_hashes = {h.lower() for h in pkg.get("hashes") or []}
            candidates = by_norm_name.get(norm) or []
            if not candidates:
                missing.append(f"{pkg['name']}=={pkg['version']}")
                continue
            hit = None
            for cand in candidates:
                if cand["sha256"] in allowed_hashes:
                    hit = cand
                    break
            if hit is not None:
                matched.append(f"{pkg['name']}=={pkg['version']}")
                used_files.add(hit["file"])
            else:
                mismatches.append({
                    "package": pkg["name"],
                    "version": pkg["version"],
                    "expected_hashes": sorted(allowed_hashes),
                    "found_wheels": [{"file": c["file"], "sha256": c["sha256"]} for c in candidates],
                })
                for cand in candidates:
                    used_files.add(cand["file"])
        extras = [w["file"] for w in wheels if w["file"] not in used_files]

    verified = bool(
        (lock_info and lock_info.get("exists") and not missing and not mismatches and not extras)
        or (not lock_info and wheels)
    )
    return {
        "exists": True,
        "path": str(wheelhouse_dir),
        "wheel_count": len(wheels),
        "verified": verified,
        "matched_packages": matched,
        "missing_packages": missing,
        "hash_mismatches": mismatches,
        "unverified_extra_wheels": extras,
        "errors": [],
    }


def verify_offline_bundle(bundle_dir: Path) -> dict[str, Any]:
    """Strictly verify an offline bundle's manifest, SHA-256 digests, and path safety."""
    root = Path(bundle_dir)
    result: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "bundle_dir": str(root),
        "verified": False,
        "manifest_schema": None,
        "file_count": 0,
        "wheel_count": 0,
        "required_artifacts": {
            "lock_file": False,
            "sbom": False,
            "licence_register": False,
        },
        "errors": [],
        "missing_files": [],
        "hash_mismatches": [],
        "size_mismatches": [],
        "path_violations": [],
        "symlink_violations": [],
        "unverified_extra_files": [],
    }

    if not root.exists() or not root.is_dir():
        result["errors"].append(f"Bundle directory does not exist: {root}")
        return result
    if _is_reparse_or_symlink(root):
        result["symlink_violations"].append(".")
        result["errors"].append("Bundle root must not be a symlink or reparse point.")
        return result

    root_resolved = root.resolve()
    manifest_path = root / BUNDLE_MANIFEST_FILENAME
    if not manifest_path.is_file() or _is_reparse_or_symlink(manifest_path):
        result["errors"].append(f"Missing or unsafe {BUNDLE_MANIFEST_FILENAME}.")
        return result

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        result["errors"].append(f"Unreadable {BUNDLE_MANIFEST_FILENAME}: {exc}")
        return result

    if not isinstance(manifest, dict):
        result["errors"].append(f"{BUNDLE_MANIFEST_FILENAME} must contain a JSON object.")
        return result

    schema = manifest.get("schema_version")
    result["manifest_schema"] = schema
    if schema != BUNDLE_SCHEMA_VERSION:
        result["errors"].append(
            f"Unsupported bundle manifest schema_version '{schema}' (expected '{BUNDLE_SCHEMA_VERSION}')."
        )

    files_list = manifest.get("files")
    if not isinstance(files_list, list) or not files_list:
        result["errors"].append("Bundle manifest 'files' must be a non-empty list.")
        return result

    lock_rel = manifest.get("lock_file")
    sbom_rel = manifest.get("sbom_file")
    licence_rel = manifest.get("licence_register_file")
    for label, val in (("lock_file", lock_rel), ("sbom_file", sbom_rel), ("licence_register_file", licence_rel)):
        if not isinstance(val, str) or not val:
            result["errors"].append(f"Bundle manifest is missing required field '{label}'.")
        else:
            p_err = _validate_relative_bundle_path(val)
            if p_err:
                result["path_violations"].append({"path": val, "reason": p_err, "field": label})

    listed_paths: set[str] = set()
    wheel_count = 0
    for entry in files_list:
        if not isinstance(entry, dict):
            result["errors"].append("Bundle manifest contains a non-object file entry.")
            continue
        rel = entry.get("path")
        expected_sha = entry.get("sha256")
        expected_size = entry.get("size_bytes")

        p_err = _validate_relative_bundle_path(rel)
        if p_err:
            result["path_violations"].append({"path": str(rel), "reason": p_err})
            continue
        assert isinstance(rel, str)
        if rel == BUNDLE_MANIFEST_FILENAME:
            result["errors"].append(f"{BUNDLE_MANIFEST_FILENAME} must not list itself in 'files'.")
            continue
        if rel in listed_paths:
            result["errors"].append(f"Duplicate manifest entry: {rel}")
            continue
        listed_paths.add(rel)

        if not isinstance(expected_sha, str) or not SHA256_RE.match(expected_sha):
            result["errors"].append(f"Invalid SHA-256 digest for '{rel}'.")
            continue
        if not isinstance(expected_size, int) or isinstance(expected_size, bool) or expected_size < 0:
            result["errors"].append(f"Invalid size_bytes for '{rel}'.")
            continue

        # Check every intermediate segment for symlinks before resolving.
        cursor = root
        segment_symlink = False
        for segment in rel.split("/"):
            cursor = cursor / segment
            if cursor.exists() or cursor.is_symlink():
                if _is_reparse_or_symlink(cursor):
                    result["symlink_violations"].append(rel)
                    segment_symlink = True
                    break
        if segment_symlink:
            continue

        candidate = root / Path(*rel.split("/"))
        try:
            resolved = candidate.resolve()
            resolved.relative_to(root_resolved)
        except (OSError, ValueError):
            result["path_violations"].append({"path": rel, "reason": "escapes_bundle_root"})
            continue

        if not candidate.exists() or not candidate.is_file():
            result["missing_files"].append(rel)
            continue

        actual_size = candidate.stat().st_size
        if actual_size != expected_size:
            result["size_mismatches"].append({
                "path": rel,
                "expected_bytes": expected_size,
                "actual_bytes": actual_size,
            })

        actual_sha = _sha256_file(candidate)
        if actual_sha.lower() != expected_sha.lower():
            result["hash_mismatches"].append({
                "path": rel,
                "expected_sha256": expected_sha.lower(),
                "actual_sha256": actual_sha.lower(),
            })

        if rel.endswith(".whl") or entry.get("role") == "wheel":
            wheel_count += 1

    # Walk bundle directory to catch unverified extra files and unexpected symlinks.
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dp = Path(dirpath)
        for dname in list(dirnames):
            dpath = dp / dname
            if _is_reparse_or_symlink(dpath):
                rel_d = dpath.relative_to(root).as_posix()
                if rel_d not in result["symlink_violations"]:
                    result["symlink_violations"].append(rel_d)
                dirnames.remove(dname)
        for fname in filenames:
            fpath = dp / fname
            rel_f = fpath.relative_to(root).as_posix()
            if _is_reparse_or_symlink(fpath):
                if rel_f not in result["symlink_violations"]:
                    result["symlink_violations"].append(rel_f)
                continue
            if rel_f == BUNDLE_MANIFEST_FILENAME:
                continue
            if rel_f not in listed_paths:
                result["unverified_extra_files"].append(rel_f)

    # Confirm required artefacts are both listed and present with valid content.
    if isinstance(lock_rel, str) and lock_rel in listed_paths and lock_rel not in result["missing_files"]:
        lock_info = _parse_requirements_lock(root / Path(*lock_rel.split("/")))
        if lock_info["all_pinned_and_hashed"]:
            result["required_artifacts"]["lock_file"] = True
        else:
            result["errors"].append(f"Lock file '{lock_rel}' failed integrity check: {lock_info['issues']}")
    elif isinstance(lock_rel, str):
        result["errors"].append(f"Required lock file '{lock_rel}' is missing from manifest files or disk.")

    if isinstance(sbom_rel, str) and sbom_rel in listed_paths and sbom_rel not in result["missing_files"]:
        sbom_path = root / Path(*sbom_rel.split("/"))
        try:
            sbom_obj = json.loads(sbom_path.read_text(encoding="utf-8"))
            if (
                isinstance(sbom_obj, dict)
                and sbom_obj.get("bomFormat") == "CycloneDX"
                and sbom_obj.get("specVersion") == "1.5"
            ):
                result["required_artifacts"]["sbom"] = True
            else:
                result["errors"].append(f"SBOM '{sbom_rel}' is not valid CycloneDX 1.5 JSON.")
        except (OSError, ValueError) as exc:
            result["errors"].append(f"Unreadable SBOM '{sbom_rel}': {exc}")
    elif isinstance(sbom_rel, str):
        result["errors"].append(f"Required SBOM '{sbom_rel}' is missing from manifest files or disk.")

    if isinstance(licence_rel, str) and licence_rel in listed_paths and licence_rel not in result["missing_files"]:
        result["required_artifacts"]["licence_register"] = True
    elif isinstance(licence_rel, str):
        result["errors"].append(
            f"Required licence register '{licence_rel}' is missing from manifest files or disk."
        )

    result["file_count"] = len(listed_paths)
    result["wheel_count"] = wheel_count
    result["verified"] = not (
        result["errors"]
        or result["missing_files"]
        or result["hash_mismatches"]
        or result["size_mismatches"]
        or result["path_violations"]
        or result["symlink_violations"]
        or result["unverified_extra_files"]
        or not all(result["required_artifacts"].values())
    )
    return result


def generate_sbom(
    project_root: Path,
    *,
    lock_file: Path | None = None,
    bundle_manifest: dict[str, Any] | None = None,
    wheelhouse_dir: Path | None = None,
) -> dict[str, Any]:
    """Generate a CycloneDX 1.5 JSON-compatible SBOM from lock and bundle evidence."""
    root = Path(project_root)
    canvas_version = _read_version_file(root)

    if lock_file is not None:
        lock_path = Path(lock_file)
        if not lock_path.is_file():
            raise FileNotFoundError(f"Lock file not found: {lock_path}")
        lock_info = _parse_requirements_lock(lock_path)
    else:
        default_lock = root / DEFAULT_LOCK_FILENAME
        lock_info = _parse_requirements_lock(default_lock) if default_lock.is_file() else None

    wheel_by_norm: dict[str, Path] = {}
    if wheelhouse_dir is not None and Path(wheelhouse_dir).is_dir():
        for entry in sorted(Path(wheelhouse_dir).iterdir(), key=lambda p: p.name):
            if entry.is_file() and entry.suffix == ".whl":
                parsed = _wheel_name_and_version(entry.name)
                if parsed:
                    wheel_by_norm[_normalise_pkg_name(parsed[0])] = entry

    manifest_wheels: dict[str, list[dict[str, Any]]] = {}
    if isinstance(bundle_manifest, dict):
        for entry in bundle_manifest.get("files") or []:
            if not isinstance(entry, dict):
                continue
            rel = str(entry.get("path") or "")
            if rel.endswith(".whl"):
                parsed = _wheel_name_and_version(Path(rel).name)
                if parsed:
                    manifest_wheels.setdefault(_normalise_pkg_name(parsed[0]), []).append(entry)

    components: list[dict[str, Any]] = []
    dep_refs: list[str] = []

    if lock_info and lock_info.get("packages"):
        for pkg in lock_info["packages"]:
            name = pkg["name"]
            norm = pkg["normalised_name"]
            version = pkg["version"]
            bom_ref = f"pkg:pypi/{norm}@{version}"
            hashes_set: list[str] = []
            properties: list[dict[str, str]] = [
                {"name": "canvas:source_lock", "value": Path(lock_info["path"]).name},
            ]
            # Place actual bundled wheel SHA-256 hashes ahead of alternate-platform lock hashes.
            for mw in manifest_wheels.get(norm) or []:
                mw_sha = str(mw.get("sha256") or "").lower()
                if SHA256_RE.match(mw_sha):
                    if mw_sha not in hashes_set:
                        hashes_set.append(mw_sha)
                    properties.append({"name": "canvas:bundled_wheel_sha256", "value": mw_sha})
                properties.append({"name": "canvas:bundle_file", "value": str(mw.get("path") or "")})
            for lock_h in pkg.get("hashes") or []:
                lh = str(lock_h).lower()
                if lh not in hashes_set:
                    hashes_set.append(lh)

            licence_id, licence_source = _resolve_licence(name, wheel_by_norm.get(norm))
            properties.append({"name": "canvas:licence_source", "value": licence_source})
            if norm == "setuptools" and version == "80.9.0":
                properties.append({
                    "name": "canvas:vendored_copyleft_notice",
                    "value": "autocommand==2.2.2 (LGPL-3.0-only; EUPL-1.2 Appendix-compatible)",
                })
            if licence_id != "unknown" and (" OR " in licence_id or " AND " in licence_id):
                lic_obj: dict[str, Any] = {"expression": licence_id}
            elif licence_id != "unknown" and SPDX_SIMPLE_RE.match(licence_id):
                lic_obj = {"license": {"id": licence_id}}
            else:
                lic_obj = {"license": {"name": licence_id}}

            comp: dict[str, Any] = {
                "type": "library",
                "bom-ref": bom_ref,
                "name": name,
                "version": version,
                "purl": bom_ref,
                "licenses": [lic_obj],
                "properties": properties,
            }
            if hashes_set:
                comp["hashes"] = [{"alg": "SHA-256", "content": h} for h in hashes_set]
            components.append(comp)
            dep_refs.append(bom_ref)
    else:
        # Fallback if no lock file is present: record attested core dependency honestly without invented hashes.
        puma_ref = f"pkg:pypi/pumapy@{REQUIRED_PUMA_VERSION}"
        components.append({
            "type": "library",
            "bom-ref": puma_ref,
            "name": "pumapy",
            "version": REQUIRED_PUMA_VERSION,
            "purl": puma_ref,
            "licenses": [{"license": {"id": "EUPL-1.2"}}],
            "properties": [
                {"name": "canvas:licence_source", "value": "repository_attested"},
                {"name": "canvas:hash_status", "value": "no_lock_file_supplied"},
            ],
        })
        dep_refs.append(puma_ref)

    root_ref = f"pkg:pypi/puma-canvas@{canvas_version}"
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid.uuid4()}",
        "version": 1,
        "metadata": {
            "timestamp": _utc_now(),
            "tools": [
                {
                    "vendor": "PUMA Canvas",
                    "name": MANAGED_BY_ID,
                    "version": canvas_version,
                }
            ],
            "component": {
                "type": "application",
                "bom-ref": root_ref,
                "name": "puma-canvas",
                "version": canvas_version,
                "licenses": [{"license": {"id": "EUPL-1.2"}}],
            },
        },
        "components": components,
        "dependencies": [
            {"ref": root_ref, "dependsOn": dep_refs},
        ],
    }


def diagnose_runtime(
    project_root: Path | None = None,
    *,
    wheelhouse_dir: Path | None = None,
    lock_file: Path | None = None,
    python_exe: str | Path | None = None,
    bundle_dir: Path | None = None,
    runner: RunnerFn | None = None,
    env_override: dict[str, str] | None = None,
    scan_processes: bool = True,
) -> dict[str, Any]:
    """Perform read-only diagnostics of interpreter, lock, wheelhouse, packages, and tools."""
    run = runner or _default_runner
    root = Path(project_root) if project_root is not None else Path(__file__).resolve().parents[1]
    exe = _resolve_python_executable(python_exe)

    platform_probe = probe_python_platform_metadata(
        python_exe=exe,
        runner=run,
        env_override=env_override,
    )
    interp = platform_probe["interpreter"]
    issues: list[dict[str, str]] = []

    vt = tuple(interp.get("version_tuple") or ())
    if not vt:
        issues.append({"severity": "error", "code": "python_version_unknown", "message": "Unable to read Python version."})
    elif vt[:2] < MIN_PUMA_PYTHON:
        issues.append({
            "severity": "error",
            "code": "python_below_pumapy_minimum",
            "message": f"Python {interp['version']} is below 3.11 required by pumapy=={REQUIRED_PUMA_VERSION} and 3.12 required by Canvas.",
        })
    elif vt[:2] < MIN_CANVAS_PYTHON:
        issues.append({
            "severity": "error",
            "code": "python_below_canvas_minimum",
            "message": f"Python {interp['version']} is below 3.12 required by PUMA Canvas.",
        })
    elif vt[:2] >= MAX_CANVAS_PYTHON_EXCLUSIVE:
        issues.append({
            "severity": "error",
            "code": "python_above_canvas_maximum",
            "message": (
                f"Python {interp['version']} is outside the qualified CPython range >=3.12,<3.13; "
                "Python 3.13+ is rejected until qualified."
            ),
        })

    for finding in platform_probe["findings"]:
        issues.append({
            "severity": finding["severity"],
            "code": finding["code"],
            "message": finding["summary"],
        })

    uv_path = shutil.which("uv")
    uv_info: dict[str, Any] = {"present": bool(uv_path), "path": uv_path, "version": None}
    if uv_path:
        u_rc, u_out, u_err = run([uv_path, "--version"], 5.0)
        uv_info["version"] = u_out.strip() if u_rc == 0 else None
        if u_rc != 0:
            uv_info["error"] = (u_err or u_out or f"exit code {u_rc}").strip()

    resolved_lock: Path | None = None
    if lock_file is not None:
        resolved_lock = Path(lock_file)
    elif (root / DEFAULT_LOCK_FILENAME).is_file():
        resolved_lock = root / DEFAULT_LOCK_FILENAME
    lock_info = _parse_requirements_lock(resolved_lock) if resolved_lock is not None else {
        "exists": False,
        "path": None,
        "sha256": None,
        "package_count": 0,
        "all_pinned_and_hashed": False,
        "packages": [],
        "issues": ["No lock file supplied or discovered."],
    }
    if resolved_lock is not None and not lock_info["all_pinned_and_hashed"]:
        issues.append({
            "severity": "warning",
            "code": "lock_file_issues",
            "message": f"Lock file integrity issues detected ({len(lock_info['issues'])}).",
        })

    wheelhouse_info = (
        _check_wheelhouse(Path(wheelhouse_dir), lock_info if lock_info.get("exists") else None)
        if wheelhouse_dir is not None
        else {"exists": False, "path": None, "checked": False}
    )
    if wheelhouse_dir is not None and not wheelhouse_info.get("verified"):
        issues.append({
            "severity": "error",
            "code": "wheelhouse_verification_failed",
            "message": "Wheelhouse did not pass lock-file SHA-256 verification.",
        })

    bundle_info = verify_offline_bundle(Path(bundle_dir)) if bundle_dir is not None else {"checked": False}
    if bundle_dir is not None and not bundle_info.get("verified"):
        issues.append({
            "severity": "error",
            "code": "offline_bundle_verification_failed",
            "message": "Offline bundle verification failed.",
        })

    pkgs = dict(platform_probe.get("packages") or {})
    pkg_status = {
        name: {
            "installed_version": pkgs.get(name),
            "present": pkgs.get(name) is not None,
            "matches_pin": (
                pkgs.get(name) == REQUIRED_PUMA_VERSION if name == "pumapy" else pkgs.get(name) is not None
            ),
        }
        for name in KEY_PACKAGES
    }
    if not pkg_status["pumapy"]["present"]:
        issues.append({
            "severity": "warning",
            "code": "pumapy_missing",
            "message": f"pumapy=={REQUIRED_PUMA_VERSION} is not installed in the inspected interpreter.",
        })
    elif not pkg_status["pumapy"]["matches_pin"]:
        issues.append({
            "severity": "warning",
            "code": "pumapy_version_mismatch",
            "message": f"Installed pumapy version '{pkg_status['pumapy']['installed_version']}' differs from pinned '{REQUIRED_PUMA_VERSION}'.",
        })

    ios_rc, ios_out, ios_err = run([exe, "-I", "-c", _IOS_IMPORT_PROBE_SCRIPT], 10.0)
    ios_probe = _extract_json_object(ios_out) if ios_rc == 0 else None
    if ios_probe is None:
        ios_probe = {
            "module": IOS_READINESS_MODULE,
            "importable": False,
            "error_type": "ProbeError",
            "error": (ios_err or ios_out or f"exit code {ios_rc}").strip(),
        }

    appium_path = shutil.which("appium")
    appium_info: dict[str, Any] = {
        "binary_present": bool(appium_path),
        "path": appium_path,
        "version": None,
        "drivers": None,
        "drivers_error": None,
    }
    if appium_path:
        a_rc, a_out, a_err = run([appium_path, "--version"], 8.0)
        appium_info["version"] = a_out.strip() if a_rc == 0 else None
        if a_rc != 0:
            appium_info["version_error"] = (a_err or a_out or f"exit code {a_rc}").strip()
        d_rc, d_out, d_err = run([appium_path, "driver", "list", "--installed", "--json"], 8.0)
        if d_rc == 0:
            parsed_drivers = _extract_json_object(d_out)
            if parsed_drivers is not None:
                appium_info["drivers"] = parsed_drivers
        else:
            appium_info["drivers_error"] = (d_err or d_out or f"exit code {d_rc}").strip()

    tools = {
        name: {"present": bool(shutil.which(name)), "path": shutil.which(name)}
        for name in ("adb", "xcodebuild", "xcrun", "git")
    }

    orphan_info = _scan_orphaned_processes(run) if scan_processes else {
        "mode": "skipped",
        "processes_killed": False,
        "count": 0,
        "processes": [],
        "error": None,
    }

    has_error = any(i["severity"] == "error" for i in issues)
    has_warning = any(i["severity"] == "warning" for i in issues)
    summary_status = "blocked" if has_error else "degraded" if has_warning else "ready"

    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at": _utc_now(),
        "summary_status": summary_status,
        "project_root": str(root),
        "interpreter": interp,
        "platform_probe": platform_probe,
        "uv": uv_info,
        "lock_file": lock_info,
        "wheelhouse": wheelhouse_info,
        "offline_bundle": bundle_info,
        "packages": pkg_status,
        "ios_readiness": ios_probe,
        "appium": appium_info,
        "tools": tools,
        "orphaned_processes": orphan_info,
        "issues": issues,
    }


def _load_managed_marker(target_dir: Path) -> dict[str, Any] | None:
    marker_path = target_dir / MANAGED_MARKER_FILENAME
    if not marker_path.is_file() or _is_reparse_or_symlink(marker_path):
        return None
    try:
        data = json.loads(marker_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if (
        isinstance(data, dict)
        and data.get("schema_version") == SCHEMA_VERSION
        and data.get("managed_by") == MANAGED_BY_ID
    ):
        return data
    return None


def _is_macos_canonical_symlink(path: Path) -> bool:
    if sys.platform != "darwin":
        return False
    posix = path.as_posix()
    if posix not in ("/var", "/tmp", "/etc"):
        return False
    expected = posix.lstrip("/")
    try:
        link_target = os.readlink(path)
    except OSError:
        return False
    return link_target in (f"private/{expected}", f"/private/{expected}")


def _validate_managed_target_path(
    target_dir: str | Path,
) -> tuple[Path | None, str | None, str | None]:
    """Validate and normalise a managed runtime target path without following symlinks."""
    raw_str = str(target_dir) if target_dir is not None else ""
    if not raw_str or not raw_str.strip():
        return None, "empty_target_directory", "Refusing empty or whitespace-only target directory."
    if "\x00" in raw_str or "\n" in raw_str or "\r" in raw_str:
        return None, "invalid_target_path", "Refusing target directory containing control characters."

    raw_path = Path(raw_str)
    if not raw_path.is_absolute():
        return None, "relative_target_directory", f"Refusing relative target directory: {raw_str}"

    # Check lexical segments before normpath collapses dot segments.
    split_parts = re.split(r"[/\\]+", raw_str)
    if any(seg in (".", "..") for seg in split_parts):
        return None, "dot_segment_in_target_path", f"Refusing target directory containing '.' or '..' segment: {raw_str}"

    normalised = Path(os.path.normpath(raw_str))
    if _is_dangerous_target(normalised):
        return None, "dangerous_target_directory", f"Refusing dangerous target directory: {normalised}"

    # Walk every existing component from root anchor to target to catch symlink/reparse escapes.
    anchor = Path(normalised.anchor)
    cursor = anchor
    rel_parts = normalised.parts[1:] if normalised.anchor else normalised.parts
    for idx, part in enumerate(rel_parts):
        cursor = cursor / part
        is_last = idx == len(rel_parts) - 1
        if cursor.exists() or cursor.is_symlink():
            if _is_reparse_or_symlink(cursor):
                if is_last:
                    return (
                        None,
                        "target_is_symlink_or_reparse_point",
                        f"Refusing symlink or reparse-point target directory: {normalised}",
                    )
                if not _is_macos_canonical_symlink(cursor):
                    return (
                        None,
                        "parent_symlink_escape",
                        f"Refusing symlink or reparse-point escape in target parent path: {cursor}",
                    )

    if _is_dangerous_target(normalised):
        return None, "dangerous_target_directory", f"Refusing dangerous target directory: {normalised}"
    return normalised, None, None


def _check_destination_writable(target: Path, *, check_target_if_exists: bool = True) -> str | None:
    """Return an error string if the target or its nearest existing parent ancestor is read-only."""
    probe = target.parent
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    if not probe.is_dir():
        return f"Target parent ancestor is not a directory: {probe}"
    if not os.access(probe, os.W_OK | os.X_OK):
        return f"Destination parent directory is read-only or not writable: {probe}"
    if check_target_if_exists and target.exists():
        if not os.access(target, os.W_OK | os.X_OK):
            return f"Existing target directory is read-only or not writable: {target}"
    return None


def _is_dangerous_target(target_dir: Path) -> bool:
    if target_dir == target_dir.parent:
        return True
    try:
        home_raw = Path.home()
        if os.path.normcase(os.path.normpath(str(target_dir))) == os.path.normcase(os.path.normpath(str(home_raw))):
            return True
    except RuntimeError:
        pass
    try:
        resolved = target_dir.resolve()
        if resolved == resolved.parent:
            return True
        if resolved == Path.home().resolve():
            return True
    except RuntimeError:
        pass
    return False


def _venv_python_path(env_root: Path) -> Path:
    venv_dir = env_root / "venv"
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _build_install_commands(
    staging_dir: Path,
    *,
    python_exe: str,
    wheelhouse_dir: Path | None,
    lock_file: Path | None,
    prefer_uv: bool,
) -> tuple[str, list[list[str]]]:
    uv_bin = shutil.which("uv") if prefer_uv else None
    venv_dir = staging_dir / "venv"
    venv_py = _venv_python_path(staging_dir)

    if uv_bin:
        cmds: list[list[str]] = [
            [uv_bin, "venv", "--python", python_exe, str(venv_dir)],
        ]
        if lock_file is not None:
            install_cmd = [
                uv_bin,
                "pip",
                "install",
                "--python",
                str(venv_py),
                "--only-binary",
                ":all:",
                "--require-hashes",
            ]
            if wheelhouse_dir is not None:
                install_cmd.extend(["--no-index", "--find-links", str(wheelhouse_dir)])
            install_cmd.extend(["-r", str(lock_file)])
            cmds.append(install_cmd)
        return "uv", cmds

    cmds = [
        [python_exe, "-I", "-m", "venv", str(venv_dir)],
    ]
    if lock_file is not None:
        install_cmd = [
            str(venv_py),
            "-m",
            "pip",
            "--isolated",
            "install",
            "--disable-pip-version-check",
            "--only-binary",
            ":all:",
            "--require-hashes",
        ]
        if wheelhouse_dir is not None:
            install_cmd.extend(["--no-index", "--find-links", str(wheelhouse_dir)])
        install_cmd.extend(["-r", str(lock_file)])
        cmds.append(install_cmd)
    return "stdlib_venv_pip", cmds


def _remove_tree_if_exists(path: Path) -> None:
    if path.exists() or path.is_symlink():
        if _is_reparse_or_symlink(path):
            return
        shutil.rmtree(path, ignore_errors=False)


def _remove_empty_dir_if_exists(path: Path | None) -> None:
    if path is None:
        return
    try:
        if path.is_dir() and not _is_reparse_or_symlink(path):
            path.rmdir()
    except OSError:
        pass


def _replace_directory_into_mkdtemp(src_dir: Path, dst_empty_dir: Path) -> None:
    """Move ``src_dir`` into the private ``mkdtemp`` placeholder ``dst_empty_dir``."""
    # POSIX rename(2) atomically replaces an empty directory; Windows requires removing the placeholder first.
    if os.name == "nt":
        dst_empty_dir.rmdir()
    os.replace(src_dir, dst_empty_dir)


def stage_runtime_install(
    target_dir: Path,
    *,
    wheelhouse_dir: Path | None = None,
    lock_file: Path | None = None,
    python_exe: str | None = None,
    prefer_uv: bool = True,
    installer_fn: Callable[..., Any] | None = None,
    validator_fn: Callable[[Path], Any] | None = None,
    dry_run: bool = False,
    bundle_dir: Path | None = None,
    runner: RunnerFn | None = None,
) -> dict[str, Any]:
    """Install or upgrade a managed runtime using a private mktemp sibling directory and atomic swap."""
    run = runner or _default_runner
    target, path_reason, path_msg = _validate_managed_target_path(target_dir)
    if target is None:
        return {
            "ok": False,
            "status": "refused",
            "reason": path_reason,
            "message": path_msg,
            "target_dir": str(target_dir),
        }

    if target.exists() and not target.is_dir():
        return {
            "ok": False,
            "status": "refused",
            "reason": "target_is_not_directory",
            "target_dir": str(target),
        }

    existing_marker: dict[str, Any] | None = None
    had_existing = target.exists()
    if had_existing:
        existing_marker = _load_managed_marker(target)
        if existing_marker is None:
            return {
                "ok": False,
                "status": "refused",
                "reason": "unmanaged_existing_directory",
                "message": (
                    f"Refusing to modify existing directory lacking a valid "
                    f"{MANAGED_MARKER_FILENAME}: {target}"
                ),
                "target_dir": str(target),
            }

    bundle_verified = False
    resolved_wheelhouse = Path(wheelhouse_dir).resolve() if wheelhouse_dir is not None else None
    resolved_lock = Path(lock_file).resolve() if lock_file is not None else None
    if bundle_dir is not None:
        b_root = Path(bundle_dir).resolve()
        verification = verify_offline_bundle(b_root)
        if not verification["verified"]:
            return {
                "ok": False,
                "status": "refused",
                "reason": "offline_bundle_verification_failed",
                "bundle_verification": verification,
                "target_dir": str(target),
            }
        bundle_verified = True
        manifest = json.loads((b_root / BUNDLE_MANIFEST_FILENAME).read_text(encoding="utf-8"))
        if resolved_lock is None and manifest.get("lock_file"):
            resolved_lock = b_root / Path(*str(manifest["lock_file"]).split("/"))
        if resolved_wheelhouse is None and manifest.get("wheelhouse_dir"):
            resolved_wheelhouse = b_root / Path(*str(manifest["wheelhouse_dir"]).split("/"))

    lock_info = _parse_requirements_lock(resolved_lock) if resolved_lock is not None else None
    if lock_info is not None and not lock_info["all_pinned_and_hashed"]:
        return {
            "ok": False,
            "status": "refused",
            "reason": "invalid_lock_file",
            "lock_file": lock_info,
            "target_dir": str(target),
        }

    chosen_python = _resolve_python_executable(python_exe)
    install_id = uuid.uuid4().hex[:12]
    planned_staging_dir = target.parent / f".{target.name}.staging.XXXXXX"
    planned_backup_dir = target.parent / f".{target.name}.backup.XXXXXX"
    backend, planned_cmds = _build_install_commands(
        planned_staging_dir,
        python_exe=chosen_python,
        wheelhouse_dir=resolved_wheelhouse,
        lock_file=resolved_lock,
        prefer_uv=prefer_uv,
    )

    if dry_run:
        return {
            "ok": True,
            "status": "dry_run",
            "would_upgrade": had_existing,
            "target_dir": str(target),
            "staging_dir": str(planned_staging_dir),
            "backup_dir": str(planned_backup_dir) if had_existing else None,
            "installer_backend": "custom_installer_fn" if installer_fn is not None else backend,
            "python_exe": chosen_python,
            "wheelhouse_dir": str(resolved_wheelhouse) if resolved_wheelhouse else None,
            "lock_file": str(resolved_lock) if resolved_lock else None,
            "bundle_verified": bundle_verified,
            "commands": [] if installer_fn is not None else planned_cmds,
            "break_system_packages_used": False,
            "tls_verification_weakened": False,
            "os_version_spoofed": False,
        }

    # Check read-only destination / parent cleanly before creating temp dirs.
    write_err = _check_destination_writable(target)
    if write_err is not None:
        return {
            "ok": False,
            "status": "refused",
            "reason": "destination_not_writable",
            "message": write_err,
            "target_dir": str(target),
            "target_preserved": had_existing,
        }

    # Pre-install metadata probe only when running real subprocess installer.
    probe_snapshot: dict[str, Any] | None = None
    if installer_fn is None:
        probe_snapshot = probe_python_platform_metadata(python_exe=chosen_python, runner=run)
        if not probe_snapshot["ready_for_install"]:
            return {
                "ok": False,
                "status": "preflight_failed",
                "reason": "platform_probe_blocked",
                "platform_probe": probe_snapshot,
                "target_dir": str(target),
                "target_preserved": had_existing,
            }

    target.parent.mkdir(parents=True, exist_ok=True)
    # Use mkdtemp with private 0700 permissions instead of predictable staging/backup names.
    staging_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}.staging.", dir=str(target.parent)))
    os.chmod(staging_dir, 0o700)
    _, staging_cmds = _build_install_commands(
        staging_dir,
        python_exe=chosen_python,
        wheelhouse_dir=resolved_wheelhouse,
        lock_file=resolved_lock,
        prefer_uv=prefer_uv,
    )

    backup_dir: Path | None = None
    moved_existing = False
    swapped_in = False
    installer_meta: dict[str, Any] = {}
    try:
        try:
            if installer_fn is not None:
                ret = installer_fn(
                    staging_dir,
                    wheelhouse_dir=resolved_wheelhouse,
                    lock_file=resolved_lock,
                    python_exe=chosen_python,
                    prefer_uv=prefer_uv,
                )
                if isinstance(ret, dict):
                    installer_meta = ret
                backend_used = "custom_installer_fn"
            else:
                backend_used = backend
                for cmd in staging_cmds:
                    rc, out, err = run(cmd, 300.0)
                    if rc != 0:
                        raise RuntimeError(
                            f"Command failed ({rc}): {' '.join(cmd)} | {(err or out).strip()}"
                        )
        except Exception as exc:
            try:
                _remove_tree_if_exists(staging_dir)
            except OSError:
                pass
            return {
                "ok": False,
                "status": "failed",
                "stage": "install",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "target_dir": str(target),
                "target_preserved": had_existing,
            }

        # Post-stage validation prior to atomic swap.
        try:
            if validator_fn is not None:
                v_ret = validator_fn(staging_dir)
                if v_ret is False or (isinstance(v_ret, dict) and v_ret.get("ok") is False):
                    raise RuntimeError(f"Runtime validation rejected staged install: {v_ret}")
            else:
                venv_py = _venv_python_path(staging_dir)
                if not venv_py.is_file():
                    raise RuntimeError(f"Staged virtual environment Python missing: {venv_py}")
                v_rc, v_out, v_err = run([str(venv_py), "-m", "pip", "--isolated", "check"], 30.0)
                if v_rc != 0:
                    raise RuntimeError(f"pip check failed ({v_rc}): {(v_err or v_out).strip()}")
        except Exception as exc:
            try:
                _remove_tree_if_exists(staging_dir)
            except OSError:
                pass
            return {
                "ok": False,
                "status": "validation_failed",
                "stage": "validate",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "target_dir": str(target),
                "target_preserved": had_existing,
            }

        if had_existing:
            backup_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}.backup.", dir=str(target.parent)))
            os.chmod(backup_dir, 0o700)

        installed_at = _utc_now()
        history: list[dict[str, Any]] = []
        if existing_marker is not None and backup_dir is not None:
            history = list(existing_marker.get("history") or [])[-9:]
            history.append({
                "install_id": existing_marker.get("install_id"),
                "installed_at": existing_marker.get("installed_at"),
                "backup_dir_name": backup_dir.name,
            })

        marker_payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "managed_by": MANAGED_BY_ID,
            "install_id": install_id,
            "installed_at": installed_at,
            "installer_backend": backend_used,
            "python_exe": chosen_python,
            "lock_file": str(resolved_lock) if resolved_lock else None,
            "lock_file_sha256": lock_info["sha256"] if lock_info else None,
            "wheelhouse_dir": str(resolved_wheelhouse) if resolved_wheelhouse else None,
            "bundle_verified": bundle_verified,
            "prefer_uv": bool(prefer_uv),
            "previous_backup_dir_name": backup_dir.name if backup_dir is not None else None,
            "history": history,
            "break_system_packages_used": False,
            "tls_verification_weakened": False,
            "os_version_spoofed": False,
        }
        receipt_payload: dict[str, Any] = {
            **marker_payload,
            "target_dir": str(target),
            "installer_metadata": installer_meta,
            "platform_probe_ready": probe_snapshot["ready_for_install"] if probe_snapshot else None,
        }
        _atomic_write_json(staging_dir / MANAGED_MARKER_FILENAME, marker_payload)
        _atomic_write_json(staging_dir / RECEIPT_FILENAME, receipt_payload)

        # Atomic sibling swap with rollback if moving staging into place fails.
        try:
            if had_existing and backup_dir is not None:
                _replace_directory_into_mkdtemp(target, backup_dir)
                moved_existing = True
            os.replace(staging_dir, target)
            swapped_in = True
        except OSError as exc:
            if moved_existing and backup_dir is not None and backup_dir.exists() and not target.exists():
                try:
                    os.replace(backup_dir, target)
                    moved_existing = False
                except OSError:
                    pass
            elif not moved_existing:
                _remove_empty_dir_if_exists(backup_dir)
            try:
                _remove_tree_if_exists(staging_dir)
            except OSError:
                pass
            return {
                "ok": False,
                "status": "swap_failed",
                "stage": "swap",
                "error_type": type(exc).__name__,
                "error": str(exc),
                "target_dir": str(target),
                "target_preserved": target.exists(),
            }
    except BaseException:
        # Ensure interrupted installs (including KeyboardInterrupt) clean up only private temp dirs.
        if not swapped_in:
            if moved_existing and backup_dir is not None and backup_dir.exists() and not target.exists():
                try:
                    os.replace(backup_dir, target)
                    moved_existing = False
                except OSError:
                    pass
            if not moved_existing:
                _remove_empty_dir_if_exists(backup_dir)
            try:
                _remove_tree_if_exists(staging_dir)
            except OSError:
                pass
        raise

    return {
        "ok": True,
        "status": "upgraded" if had_existing else "installed",
        "target_dir": str(target),
        "backup_dir": str(backup_dir) if had_existing and backup_dir is not None else None,
        "install_id": install_id,
        "installer_backend": backend_used,
        "marker_path": str(target / MANAGED_MARKER_FILENAME),
        "receipt_path": str(target / RECEIPT_FILENAME),
        "bundle_verified": bundle_verified,
        "break_system_packages_used": False,
        "tls_verification_weakened": False,
        "os_version_spoofed": False,
    }


def repair_runtime(target_dir: Path, **kwargs: Any) -> dict[str, Any]:
    """Perform a staged, atomic repair of an existing managed runtime."""
    target, path_reason, path_msg = _validate_managed_target_path(target_dir)
    if target is None:
        return {
            "ok": False,
            "status": "refused",
            "operation": "repair",
            "reason": path_reason,
            "message": path_msg,
            "target_dir": str(target_dir),
        }
    merged = dict(kwargs)
    if target.exists():
        marker = _load_managed_marker(target)
        if marker is None:
            return {
                "ok": False,
                "status": "refused",
                "operation": "repair",
                "reason": "unmanaged_existing_directory",
                "target_dir": str(target),
            }
        merged.setdefault("python_exe", marker.get("python_exe"))
        if merged.get("lock_file") is None and marker.get("lock_file"):
            merged["lock_file"] = Path(marker["lock_file"])
        if merged.get("wheelhouse_dir") is None and marker.get("wheelhouse_dir"):
            merged["wheelhouse_dir"] = Path(marker["wheelhouse_dir"])
        if "prefer_uv" not in merged and marker.get("prefer_uv") is not None:
            merged["prefer_uv"] = bool(marker["prefer_uv"])
    result = stage_runtime_install(target, **merged)
    result["operation"] = "repair"
    return result


def rollback_runtime(target_dir: Path) -> dict[str, Any]:
    """Atomically roll back a managed runtime to its recorded sibling backup."""
    target, path_reason, path_msg = _validate_managed_target_path(target_dir)
    if target is None:
        return {
            "ok": False,
            "status": "refused",
            "reason": path_reason,
            "message": path_msg,
            "target_dir": str(target_dir),
        }
    write_err = _check_destination_writable(target)
    if write_err is not None:
        return {
            "ok": False,
            "status": "refused",
            "reason": "destination_not_writable",
            "message": write_err,
            "target_dir": str(target),
        }
    marker = _load_managed_marker(target)
    if marker is None:
        return {
            "ok": False,
            "status": "refused",
            "reason": "unmanaged_existing_directory",
            "target_dir": str(target),
        }

    backup_name = marker.get("previous_backup_dir_name")
    if not isinstance(backup_name, str) or not backup_name or "/" in backup_name or "\\" in backup_name or ".." in backup_name:
        return {
            "ok": False,
            "status": "refused",
            "reason": "no_backup_recorded",
            "target_dir": str(target),
        }

    backup_dir = target.parent / backup_name
    if not backup_dir.is_dir() or _is_reparse_or_symlink(backup_dir):
        return {
            "ok": False,
            "status": "refused",
            "reason": "backup_directory_missing_or_unsafe",
            "backup_dir": str(backup_dir),
            "target_dir": str(target),
        }
    if _load_managed_marker(backup_dir) is None:
        return {
            "ok": False,
            "status": "refused",
            "reason": "backup_missing_managed_marker",
            "backup_dir": str(backup_dir),
            "target_dir": str(target),
        }

    displaced_dir = Path(tempfile.mkdtemp(prefix=f".{target.name}.rolled-back.", dir=str(target.parent)))
    os.chmod(displaced_dir, 0o700)
    moved_current = False
    try:
        _replace_directory_into_mkdtemp(target, displaced_dir)
        moved_current = True
        os.replace(backup_dir, target)
    except OSError as exc:
        if moved_current and displaced_dir.exists() and not target.exists():
            try:
                os.replace(displaced_dir, target)
            except OSError:
                pass
        elif not moved_current:
            _remove_empty_dir_if_exists(displaced_dir)
        return {
            "ok": False,
            "status": "rollback_failed",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "target_dir": str(target),
        }

    restored_marker = _load_managed_marker(target) or {}
    return {
        "ok": True,
        "status": "rolled_back",
        "target_dir": str(target),
        "restored_from": str(backup_dir),
        "restored_install_id": restored_marker.get("install_id"),
        "displaced_dir": str(displaced_dir),
    }


def uninstall_runtime(
    target_dir: Path,
    *,
    confirm: bool = False,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove only a managed runtime directory after explicit confirmation."""
    target, path_reason, path_msg = _validate_managed_target_path(target_dir)
    if target is None:
        return {
            "ok": False,
            "status": "refused",
            "reason": path_reason,
            "message": path_msg,
            "target_dir": str(target_dir),
        }
    if not target.exists() and not target.is_symlink():
        return {
            "ok": False,
            "status": "refused",
            "reason": "target_does_not_exist",
            "target_dir": str(target),
        }

    marker = _load_managed_marker(target)
    if marker is None:
        return {
            "ok": False,
            "status": "refused",
            "reason": "unmanaged_directory",
            "message": f"Refusing to remove directory lacking valid {MANAGED_MARKER_FILENAME}: {target}",
            "target_dir": str(target),
        }

    backup_name = marker.get("previous_backup_dir_name")
    retained_backup = None
    if isinstance(backup_name, str) and backup_name and "/" not in backup_name and "\\" not in backup_name:
        cand = target.parent / backup_name
        if cand.exists():
            retained_backup = str(cand)

    if dry_run:
        return {
            "ok": True,
            "status": "dry_run",
            "would_remove": str(target),
            "retained_backup": retained_backup,
        }

    if not confirm:
        return {
            "ok": False,
            "status": "refused",
            "reason": "confirmation_required",
            "message": "Explicit confirm=True is required to remove a managed runtime directory.",
            "target_dir": str(target),
        }

    write_err = _check_destination_writable(target)
    if write_err is not None:
        return {
            "ok": False,
            "status": "refused",
            "reason": "destination_not_writable",
            "message": write_err,
            "target_dir": str(target),
        }

    shutil.rmtree(target)
    return {
        "ok": True,
        "status": "uninstalled",
        "removed_dir": str(target),
        "retained_backup": retained_backup,
    }


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2))


def main(argv: list[str] | None = None) -> int:
    """CLI entry point for ``python -m puma_canvas.runtime_manager``."""
    parser = argparse.ArgumentParser(
        prog="python -m puma_canvas.runtime_manager",
        description="PUMA Canvas managed runtime diagnostics, probe, bundle verification, and SBOM tools.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Inspect runtime readiness read-only.")
    p_status.add_argument("--project-root", type=Path, default=None)
    p_status.add_argument("--wheelhouse", type=Path, default=None)
    p_status.add_argument("--lock-file", type=Path, default=None)
    p_status.add_argument("--bundle-dir", type=Path, default=None)
    p_status.add_argument("--python", dest="python_exe", default=None)
    p_status.add_argument("--no-process-scan", action="store_true")

    p_probe = sub.add_parser("probe", help="Probe Python, macOS version, ensurepip, packaging, and truststore.")
    p_probe.add_argument("--python", dest="python_exe", default=None)

    p_verify = sub.add_parser("verify-bundle", help="Verify an offline bundle manifest, SHA-256 hashes, and paths.")
    p_verify.add_argument("bundle_dir", type=Path)

    p_sbom = sub.add_parser("sbom", help="Generate a CycloneDX 1.5 JSON SBOM.")
    p_sbom.add_argument("--project-root", type=Path, default=Path("."))
    p_sbom.add_argument("--lock-file", type=Path, default=None)
    p_sbom.add_argument("--wheelhouse", type=Path, default=None)
    p_sbom.add_argument("--bundle-manifest", type=Path, default=None)
    p_sbom.add_argument("--output", type=Path, default=None)

    args = parser.parse_args(argv)
    if args.command == "status":
        report = diagnose_runtime(
            project_root=args.project_root,
            wheelhouse_dir=args.wheelhouse,
            lock_file=args.lock_file,
            python_exe=args.python_exe,
            bundle_dir=args.bundle_dir,
            scan_processes=not args.no_process_scan,
        )
        _print_json(report)
        return 0 if report["summary_status"] != "blocked" else 1

    if args.command == "probe":
        report = probe_python_platform_metadata(python_exe=args.python_exe)
        _print_json(report)
        return 0 if report["ready_for_install"] else 1

    if args.command == "verify-bundle":
        report = verify_offline_bundle(args.bundle_dir)
        _print_json(report)
        return 0 if report["verified"] else 1

    if args.command == "sbom":
        manifest_obj = None
        if args.bundle_manifest is not None:
            manifest_obj = json.loads(args.bundle_manifest.read_text(encoding="utf-8"))
        sbom = generate_sbom(
            args.project_root,
            lock_file=args.lock_file,
            bundle_manifest=manifest_obj,
            wheelhouse_dir=args.wheelhouse,
        )
        if args.output is not None:
            _atomic_write_json(args.output, sbom)
        else:
            _print_json(sbom)
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
