"""Scoped remediation actions and sanitised diagnostics export for PUMA Doctor.

Design rules:
- Pure Python 3.12 standard library imports at module top level only.
- Refuses mutating or action execution unless ``authorize=True`` or ``dry_run=True``.
- Never installs system packages, invokes ``sudo``, modifies personal Python,
  sets ``SYSTEM_VERSION_COMPAT``, or weakens TLS verification.
- Logs every remediation attempt and outcome as append-only JSONL when a log path
  is supplied or when ``context["data_dir"]`` already exists (or is created by
  an authorised action).
- Moves stale lock files to a quarantine directory instead of deleting them so
  every filesystem action stays reversible.
"""

from __future__ import annotations

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import time
from typing import Any
import uuid

BUNDLE_SCHEMA_VERSION = "canvas.doctor.bundle/1"
DEFAULT_DATA_SUBDIRS: tuple[str, ...] = ("journal", "runs", "exports", "node_locks", "tmp")
DEFAULT_LOG_FILENAME = "doctor_remediation.jsonl"
DEFAULT_APPROVAL_TTL_S = 300
_MAX_APPROVAL_TTL_S = 3600
_APPROVAL_TOKEN_VERSION = 1
_PROCESS_APPROVAL_SECRET: bytes = secrets.token_bytes(32)

_REQUIRED_JOURNAL_TABLES: tuple[str, ...] = (
    "journal_entries",
    "journal_entry_time_index",
    "journal_relationships",
    "journal_workspace_state",
)

_REMEDIATION_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "id": "create_data_dirs",
        "title": "Create Canvas data directories",
        "scope": "target_data_dir",
        "kind": "safe_action",
        "idempotent": True,
        "reversible": True,
        "requires_authorization": True,
        "automation_eligible": True,
        "risk_level": "low",
        "description": (
            "Creates missing Canvas data subdirectories (journal, runs, exports, "
            "node_locks, and tmp) inside the explicitly supplied data directory."
        ),
        "rollback_summary": "Remove only the newly created empty directories listed in changes.",
        "check_ids": ["HOST-FS-WRITE", "CANVAS-OUTPUTS"],
    },
    {
        "id": "check_clear_stale_node_lock",
        "title": "Quarantine stale node lock files",
        "scope": "target_data_dir/node_locks",
        "kind": "safe_action",
        "idempotent": True,
        "reversible": True,
        "requires_authorization": True,
        "automation_eligible": True,
        "risk_level": "low",
        "description": (
            "Inspects lock files for dead local PIDs and moves confirmed stale lock files "
            "into a timestamped quarantine directory. Locks held by live or unverifiable "
            "PIDs are never moved."
        ),
        "rollback_summary": "Move each quarantined file from backup_path back to its original path.",
        "check_ids": ["CANVAS-NODE"],
    },
    {
        "id": "init_journal_schema_check",
        "title": "Check Journal SQLite schema (read-only)",
        "scope": "target_data_dir/workbench.sqlite3",
        "kind": "safe_action",
        "idempotent": True,
        "reversible": True,
        "requires_authorization": True,
        "automation_eligible": True,
        "risk_level": "none",
        "description": (
            "Opens an existing workbench.sqlite3 in strict read-only URI mode, runs "
            "PRAGMA quick_check, and reports schema migration and Journal table readiness "
            "without mutating the database."
        ),
        "rollback_summary": "Read-only inspection; no state change requires rollback.",
        "check_ids": ["CANVAS-JOURNAL", "CANVAS-SCHEMA"],
    },
    {
        "id": "export_diagnostics",
        "title": "Export sanitised diagnostics bundle",
        "scope": "explicit_output_path_or_data_dir/diagnostics",
        "kind": "safe_action",
        "idempotent": True,
        "reversible": True,
        "requires_authorization": True,
        "automation_eligible": True,
        "risk_level": "low",
        "description": (
            "Scrubs credentials, personal home paths, developer worktree paths, private "
            "LAN IP addresses, Apple Team IDs, signing identities, and device identifiers "
            "before writing a SHA-256-indexed JSON diagnostics bundle."
        ),
        "rollback_summary": "Remove the exported bundle file at output_path.",
        "check_ids": ["CANVAS-ASSETS", "CANVAS-OUTPUTS"],
    },
    {
        "id": "guidance_apple_signing",
        "title": "Apple signing and WebDriverAgent guidance",
        "scope": "guidance_only",
        "kind": "guidance_only",
        "idempotent": True,
        "reversible": True,
        "requires_authorization": True,
        "automation_eligible": False,
        "risk_level": "none",
        "description": (
            "Returns manual steps for configuring Apple Developer signing, Team ID "
            "selection, Developer Mode, pairing, and WebDriverAgent builds on macOS. "
            "Does not alter Xcode, keychains, or connected devices."
        ),
        "rollback_summary": "Guidance only; no host state is modified.",
        "check_ids": ["IOS-SIGNING", "IOS-WDA-BUILD", "IOS-WDA-HEALTH", "IOS-PAIRING", "IOS-DEV-MODE"],
    },
    {
        "id": "guidance_macos_python_probe",
        "title": "macOS Python isolation and probe guidance",
        "scope": "guidance_only",
        "kind": "guidance_only",
        "idempotent": True,
        "reversible": True,
        "requires_authorization": True,
        "automation_eligible": False,
        "risk_level": "none",
        "description": (
            "Returns manual read-only commands for inspecting macOS Python version tags, "
            "platform.mac_ver(), ensurepip, and TLS trust stores, plus steps to build an "
            "isolated virtual environment without sudo or SYSTEM_VERSION_COMPAT."
        ),
        "rollback_summary": "Guidance only; no host state is modified.",
        "check_ids": ["PY-MAC-VER", "PY-PACKAGING-TAGS", "PY-ENSUREPIP", "PY-TRUSTSTORE", "PY-TLS"],
    },
)

_REMEDIATION_INDEX: dict[str, dict[str, Any]] = {
    entry["id"]: entry for entry in _REMEDIATION_CATALOG
}

# Sanitisation patterns. Ordered carefully so specific tokens scrub before broad ones.
_SECRET_KEY_RE = re.compile(
    r"(?:token|password|passwd|passphrase|secret|api_?key|cookie|credential|authorization|private_?key|session[_-]?id|bearer)",
    re.IGNORECASE,
)
_SIGNING_KEY_RE = re.compile(
    r"(?:team_?id|signing_?identity|code_?sign_?identity|provisioning_?profile)",
    re.IGNORECASE,
)
_DEVICE_KEY_RE = re.compile(
    r"(?:^|[_-])(?:serial|serial_?number|adb_?serial|device_?id|udid|imei|hostname|host_?name|username|user_?name)(?:$|[_-])",
    re.IGNORECASE,
)
_HOST_IDENTITY_KEY_RE = re.compile(r"(?:^|[_-])(?:hostname|host_?name)(?:$|[_-])", re.IGNORECASE)
_USER_IDENTITY_KEY_RE = re.compile(r"(?:^|[_-])(?:username|user_?name)(?:$|[_-])", re.IGNORECASE)
_COMMIT_OR_HASH_KEY_RE = re.compile(
    r"(?:sha256|digest|hash|commit|revision|fingerprint)",
    re.IGNORECASE,
)
_SAFE_LITERAL_ALLOWLIST: frozenset[str] = frozenset({
    "none",
    "null",
    "true",
    "false",
    "unknown",
    "local",
    "localhost",
    "not_tested",
    "not_applicable",
    "passed",
    "failed",
    "warning",
    "blocked",
    "skipped",
    "unset",
    "missing",
    "present",
    "ready",
    "android",
    "ios",
    "all",
    "app",
    "bin",
    "dev",
    "tmp",
    "var",
    "mac",
    "win",
    "src",
    "doc",
    "log",
    "run",
    "new",
    "old",
    "yes",
    "off",
    "windows",
    "darwin",
    "linux",
    "redacted",
    "<device_id>",
    "<username>",
    "<hostname>",
    "<team_id>",
    "<lan_ip>",
    "<user_home>",
    "<canvas_repo>",
    "<dev_workspace>",
    "[redacted]",
})

_BEARER_RE = re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9._~+/=-]{6,}")
_BASIC_AUTH_RE = re.compile(r"(?i)\b(Basic\s+)[A-Za-z0-9+/=]{6,}")
_URL_USERINFO_RE = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)([^/\s:@?#]+)(?::([^/\s@?#]+))?@")
_INLINE_SECRET_RE = re.compile(
    r"""(?i)(^|[\s,;"'&?(\[])([A-Za-z0-9_.-]*(?:token|password|passwd|passphrase|secret|api[_-]?key|cookie|credential|authorization|private[_-]?key|session[_-]?id))\s*([:=])\s*(?:"[^"]*"|'[^']*'|[^\s,;"'&)\]]+)"""
)
_WIN_WORKTREE_RE = re.compile(r"(?i)[A-Z]:[\\/]+Dev[\\/]+Canvas-[^\s\"'<>|:,;)]+")
_WIN_DEV_PATH_RE = re.compile(r"(?i)[A-Z]:[\\/]+Dev[\\/]+[^\s\"'<>|:,;)]+")
_WIN_PROJECT_PATH_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9])[A-Z]:[\\/]+(?:Projects|Work|Repos|Source|Src|Code|Documents|Desktop|Downloads|CaseData|Cases)[\\/]+[^\s\"'<>|:,;)]+"
)
_WIN_USER_HOME_BS_RE = re.compile(r"(?i)[A-Z]:\\Users\\[^\\/:*?\"<>|\r\n]+(?P<rest>(?:\\[^\s\"'<>|:,;)]*)?)")
_WIN_USER_HOME_FS_RE = re.compile(r"(?i)[A-Z]:/Users/[^/:*?\"<>|\r\n]+(?P<rest>(?:/[^\s\"'<>|:,;)]*)?)")
_POSIX_USER_HOME_RE = re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[^/\s\"'<>|:,;)]+(?P<rest>(?:/[^\s\"'<>|:,;)]*)?)")
_PRIVATE_LAN_IP_RE = re.compile(
    r"\b(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|169\.254\.\d{1,3}\.\d{1,3})\b"
)
_IPV6_LINK_LOCAL_RE = re.compile(r"(?i)(?<![0-9a-f:])fe80:[0-9a-f:]{0,35}(?:%[A-Za-z0-9._-]+)?")
_SIGNING_IDENTITY_RE = re.compile(
    r"(?i)\b(?:Apple\s+(?:Development|Distribution)|iPhone\s+(?:Developer|Distribution))\s*:[^\r\n\"';]*(?:\([A-Z0-9]{10}\))?"
)
_TEAM_ID_KV_RE = re.compile(
    r"""(?i)\b(DEVELOPMENT_TEAM|team[_ -]?id|team)\s*([:=]\s*|\s+)["']?(?=[A-Z0-9]{10}\b)(?=[A-Z0-9]*\d)[A-Z0-9]{10}["']?"""
)
_TEAM_OU_RE = re.compile(r"\bOU=[A-Z0-9]{10}\b")
_TEAM_PARENS_RE = re.compile(r"\((?=[A-Z0-9]{10}\))(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{10}\)")
_IOS_MODERN_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
_IOS_LEGACY_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{40}(?![0-9A-Fa-f])")
_EMULATOR_SERIAL_RE = re.compile(r"(?<![A-Za-z0-9])emulator-\d{4,5}(?![A-Za-z0-9])")
_ADB_SERIAL_FLAG_RE = re.compile(r"(?i)\b(adb\s+-s\s+)([A-Za-z0-9][A-Za-z0-9._:-]{3,40})")
_DEVICE_ID_KV_RE = re.compile(
    r"""(?i)(?<![A-Za-z0-9])(serial(?:_number)?|udid|imei|device_serial|handset_serial)\s*([:=])\s*["']?([A-Za-z0-9][A-Za-z0-9._:-]{3,64})["']?"""
)
_IMEI_RE = re.compile(r"(?<!\d)\d{15}(?!\d)")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _canonical_json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_bytes(data)
    os.replace(tmp, target)


def list_remediations() -> list[dict[str, Any]]:
    """Return copies of all explicitly scoped doctor remediation definitions."""
    out: list[dict[str, Any]] = []
    for item in _REMEDIATION_CATALOG:
        copy_item = dict(item)
        copy_item["check_ids"] = list(item["check_ids"])
        out.append(copy_item)
    return out


def _bump_count(counts: dict[str, int], key: str, delta: int = 1) -> None:
    if delta > 0:
        counts[key] = counts.get(key, 0) + delta


def _collect_sensitive_literals(value: Any, found: dict[str, tuple[str, str]]) -> None:
    """Collect explicit device/host/user identifiers from report keys for cross-field scrubbing."""
    if isinstance(value, dict):
        for raw_k, raw_v in value.items():
            k = str(raw_k)
            if _DEVICE_KEY_RE.search(k) and isinstance(raw_v, str):
                lit = raw_v.strip()
                is_user = bool(_USER_IDENTITY_KEY_RE.search(k))
                min_len = 3 if is_user else 4
                if len(lit) >= min_len and lit.lower() not in _SAFE_LITERAL_ALLOWLIST:
                    if _HOST_IDENTITY_KEY_RE.search(k):
                        found[lit] = ("<HOSTNAME>", "host_identity")
                    elif is_user:
                        found[lit] = ("<USERNAME>", "user_identity")
                    else:
                        found[lit] = ("<DEVICE_ID>", "device_id")
            else:
                _collect_sensitive_literals(raw_v, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_sensitive_literals(item, found)


def _compile_extra_literal_rules(found: dict[str, tuple[str, str]]) -> list[tuple[re.Pattern[str], str, str]]:
    rules: list[tuple[re.Pattern[str], str, str]] = []
    for lit in sorted(found, key=len, reverse=True):
        placeholder, category = found[lit]
        if category == "device_id" and len(lit) >= 6:
            pat = re.compile(re.escape(lit), re.IGNORECASE)
        else:
            pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(lit)}(?![A-Za-z0-9])", re.IGNORECASE)
        rules.append((pat, placeholder, category))
    return rules


def _scrub_string(
    value: str,
    counts: dict[str, int],
    *,
    key_name: str = "",
    extra_rules: list[tuple[re.Pattern[str], str, str]] | None = None,
) -> str:
    text = value

    def _sub(pattern: re.Pattern[str], repl: Any, category: str) -> None:
        nonlocal text
        text, n = pattern.subn(repl, text)
        _bump_count(counts, category, n)

    _sub(_BEARER_RE, r"\1[REDACTED]", "secret")
    _sub(_BASIC_AUTH_RE, r"\1[REDACTED]", "secret")
    _sub(_URL_USERINFO_RE, lambda m: f"{m.group(1)}<USER>:[REDACTED]@" if m.group(3) else f"{m.group(1)}<USER>@", "secret")
    _sub(_INLINE_SECRET_RE, r"\1\2\3[REDACTED]", "secret")
    _sub(_WIN_WORKTREE_RE, "<CANVAS_REPO>", "worktree_path")
    _sub(_WIN_DEV_PATH_RE, "<DEV_WORKSPACE>", "worktree_path")
    _sub(_WIN_PROJECT_PATH_RE, "<DEV_WORKSPACE>", "worktree_path")

    def _win_home_bs(match: re.Match[str]) -> str:
        rest = match.group("rest").replace("\\", "/")
        return f"<USER_HOME>{rest}"

    _sub(_WIN_USER_HOME_BS_RE, _win_home_bs, "user_path")
    _sub(_WIN_USER_HOME_FS_RE, lambda m: f"<USER_HOME>{m.group('rest')}", "user_path")
    _sub(_POSIX_USER_HOME_RE, lambda m: f"<USER_HOME>{m.group('rest')}", "user_path")
    _sub(_PRIVATE_LAN_IP_RE, "<LAN_IP>", "lan_ip")
    _sub(_IPV6_LINK_LOCAL_RE, "<LAN_IP>", "lan_ip")
    _sub(_SIGNING_IDENTITY_RE, "<SIGNING_IDENTITY>", "signing")
    _sub(_TEAM_ID_KV_RE, r"\1\2<TEAM_ID>", "signing")
    _sub(_TEAM_OU_RE, "OU=<TEAM_ID>", "signing")
    _sub(_TEAM_PARENS_RE, "(<TEAM_ID>)", "signing")
    _sub(_IOS_MODERN_UDID_RE, "<DEVICE_ID>", "device_id")
    if not _COMMIT_OR_HASH_KEY_RE.search(key_name):
        _sub(_IOS_LEGACY_UDID_RE, "<DEVICE_ID>", "device_id")
    _sub(_EMULATOR_SERIAL_RE, "<DEVICE_ID>", "device_id")
    _sub(_ADB_SERIAL_FLAG_RE, r"\1<DEVICE_ID>", "device_id")
    _sub(_DEVICE_ID_KV_RE, r"\1\2<DEVICE_ID>", "device_id")
    _sub(_IMEI_RE, "<DEVICE_ID>", "device_id")
    if extra_rules:
        for pat, placeholder, category in extra_rules:
            if category == "device_id" and _COMMIT_OR_HASH_KEY_RE.search(key_name):
                continue
            _sub(pat, placeholder, category)
    return text


def _sanitise_value(
    value: Any,
    counts: dict[str, int],
    *,
    key_name: str = "",
    extra_rules: list[tuple[re.Pattern[str], str, str]] | None = None,
) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for raw_k, raw_v in value.items():
            k = str(raw_k)
            safe_k = _scrub_string(k, counts, key_name=k, extra_rules=extra_rules)
            if _SECRET_KEY_RE.search(k):
                _bump_count(counts, "secret")
                out[safe_k] = "[REDACTED]"
            elif _SIGNING_KEY_RE.search(k):
                _bump_count(counts, "signing")
                out[safe_k] = "<TEAM_ID>" if "team" in k.lower() else "<SIGNING_IDENTITY>"
            elif _DEVICE_KEY_RE.search(k):
                if _HOST_IDENTITY_KEY_RE.search(k):
                    _bump_count(counts, "host_identity")
                    out[safe_k] = "<HOSTNAME>"
                elif _USER_IDENTITY_KEY_RE.search(k):
                    _bump_count(counts, "user_identity")
                    out[safe_k] = "<USERNAME>"
                else:
                    _bump_count(counts, "device_id")
                    out[safe_k] = "<DEVICE_ID>"
            else:
                out[safe_k] = _sanitise_value(raw_v, counts, key_name=k, extra_rules=extra_rules)
        return out
    if isinstance(value, (list, tuple)):
        return [_sanitise_value(item, counts, key_name=key_name, extra_rules=extra_rules) for item in value]
    if isinstance(value, Path):
        return _scrub_string(str(value), counts, key_name=key_name, extra_rules=extra_rules)
    if isinstance(value, str):
        return _scrub_string(value, counts, key_name=key_name, extra_rules=extra_rules)
    return value


def export_sanitised_bundle(report: dict[str, Any], output_path: Path | None = None) -> dict[str, Any]:
    """Return a redacted diagnostics bundle dict and optionally write it to JSON."""
    if not isinstance(report, dict):
        raise TypeError("report must be a dictionary.")
    counts: dict[str, int] = {}
    literal_map: dict[str, tuple[str, str]] = {}
    _collect_sensitive_literals(report, literal_map)
    extra_rules = _compile_extra_literal_rules(literal_map)
    sanitised_report = _sanitise_value(report, counts, extra_rules=extra_rules)
    sanitised_sha256 = hashlib.sha256(_canonical_json_bytes(sanitised_report)).hexdigest()

    resolved_path: Path | None = Path(output_path).resolve() if output_path is not None else None
    safe_output_ref: str | None = (
        f"<EXPORT_DIR>/{_scrub_string(resolved_path.name, counts, extra_rules=extra_rules)}"
        if resolved_path is not None
        else None
    )
    bundle: dict[str, Any] = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "generated_at_utc": _utc_now(),
        "sanitised_sha256": sanitised_sha256,
        "redaction_counts": counts,
        "output_path": safe_output_ref,
        "report": sanitised_report,
    }
    if resolved_path is not None:
        encoded = (json.dumps(bundle, indent=2, sort_keys=False, ensure_ascii=False) + "\n").encode("utf-8")
        _atomic_write_bytes(resolved_path, encoded)
    return bundle


def _append_jsonl(path: Path, entry: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line)


def _resolve_log_path(log_path: Path | None, data_dir: Path | None, *, allow_create_parent: bool) -> Path | None:
    if log_path is not None:
        p = Path(log_path).resolve()
        if allow_create_parent or p.parent.is_dir():
            return p
        return None
    if data_dir is not None:
        p = data_dir / DEFAULT_LOG_FILENAME
        if allow_create_parent and data_dir.is_dir():
            return p
        if not allow_create_parent and data_dir.is_dir():
            return p
    return None


def _pid_alive_status(pid: int) -> str:
    """Return 'alive', 'dead', or 'unknown' without signalling destructively."""
    if pid <= 0:
        return "unknown"
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            process_query_limited_information = 0x1000
            still_active = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_query_limited_information, False, int(pid))
            if not handle:
                err = ctypes.GetLastError()
                # ERROR_INVALID_PARAMETER (87): PID does not exist.
                if err == 87:
                    return "dead"
                # ERROR_ACCESS_DENIED (5): process exists under another privilege level.
                if err == 5:
                    return "alive"
                return "unknown"
            try:
                exit_code = wintypes.DWORD()
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return "alive" if exit_code.value == still_active else "dead"
                return "unknown"
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return "unknown"
    try:
        os.kill(pid, 0)
        return "alive"
    except ProcessLookupError:
        return "dead"
    except PermissionError:
        return "alive"
    except OSError:
        return "unknown"


def _parse_lock_pid(lock_path: Path) -> int | None:
    try:
        raw = lock_path.read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return None
    if not raw:
        return None
    if raw.isdigit():
        return int(raw)
    try:
        obj = json.loads(raw)
        if isinstance(obj, dict) and isinstance(obj.get("pid"), int):
            return obj["pid"]
    except (ValueError, TypeError):
        pass
    match = re.search(r"(?:pid\s*[:=]\s*)?(\d+)", raw, re.IGNORECASE)
    if match:
        return int(match.group(1))
    return None


def _resolve_data_dir_str(context: dict[str, Any] | None) -> str:
    raw_dir = (context or {}).get("data_dir")
    if not raw_dir:
        return ""
    return str(Path(raw_dir).resolve())


def _file_digest_snapshot(path: Path, *, hash_bytes_limit: int = 65536) -> dict[str, Any]:
    try:
        st = path.stat()
        entry: dict[str, Any] = {
            "path": str(path),
            "exists": True,
            "is_dir": path.is_dir(),
            "size": int(st.st_size),
            "mtime_ns": int(st.st_mtime_ns),
        }
        if path.is_file() and hash_bytes_limit > 0:
            with path.open("rb") as handle:
                chunk = handle.read(hash_bytes_limit)
            entry["content_sha256"] = hashlib.sha256(chunk).hexdigest()
        return entry
    except OSError:
        return {"path": str(path), "exists": False}


def compute_prerequisites_digest(remediation_id: str, context: dict[str, Any] | None = None) -> str:
    """Compute a read-only SHA-256 digest binding a remediation to current filesystem prerequisites."""
    rid = str(remediation_id or "").strip()
    if rid not in _REMEDIATION_INDEX:
        raise ValueError(
            f"Unknown remediation_id {remediation_id!r}. "
            f"Expected one of: {', '.join(sorted(_REMEDIATION_INDEX))}."
        )
    ctx = dict(context or {})
    data_dir = Path(ctx["data_dir"]).resolve() if ctx.get("data_dir") else None
    data_dir_str = str(data_dir) if data_dir is not None else ""

    dirs_snapshot: list[dict[str, Any]] = []
    db_snapshot: dict[str, Any] | None = None
    locks_snapshot: list[dict[str, Any]] = []

    if data_dir is not None:
        for target in (data_dir, *(data_dir / sub for sub in DEFAULT_DATA_SUBDIRS)):
            dirs_snapshot.append({
                "path": str(target),
                "exists": target.exists(),
                "is_dir": target.is_dir(),
            })
        db_path = data_dir / "workbench.sqlite3"
        db_snapshot = _file_digest_snapshot(db_path, hash_bytes_limit=0)

    for lock_path in _discover_lock_files(data_dir, ctx):
        locks_snapshot.append(_file_digest_snapshot(lock_path))

    output_snapshot: dict[str, Any] | None = None
    if ctx.get("output_path"):
        out_path = Path(ctx["output_path"]).resolve()
        output_snapshot = {
            **_file_digest_snapshot(out_path, hash_bytes_limit=0),
            "parent_exists": out_path.parent.is_dir(),
        }

    payload = {
        "remediation_id": rid,
        "data_dir": data_dir_str,
        "directories": dirs_snapshot,
        "db": db_snapshot,
        "locks": locks_snapshot,
        "quarantine_dir": str(Path(ctx["quarantine_dir"]).resolve()) if ctx.get("quarantine_dir") else "",
        "output": output_snapshot,
    }
    return hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode((text + padding).encode("ascii"))


def _resolve_approval_secret(secret: bytes | None) -> bytes:
    if secret is None:
        return _PROCESS_APPROVAL_SECRET
    if not isinstance(secret, (bytes, bytearray)) or len(secret) == 0:
        raise ValueError("approval_secret must be non-empty bytes.")
    return bytes(secret)


def _sign_approval_payload(payload_b64: str, key: bytes) -> str:
    mac = hmac.new(key, f"puma-doctor-approval:v{_APPROVAL_TOKEN_VERSION}:{payload_b64}".encode("ascii"), hashlib.sha256).digest()
    return _b64url_encode(mac)


def issue_remediation_approval(
    remediation_id: str,
    context: dict[str, Any] | None = None,
    *,
    ttl_s: int = DEFAULT_APPROVAL_TTL_S,
    secret: bytes | None = None,
) -> dict[str, Any]:
    """Issue a short-lived HMAC-signed approval token scoped to one remediation and live state."""
    rid = str(remediation_id or "").strip()
    if rid not in _REMEDIATION_INDEX:
        raise ValueError(
            f"Unknown remediation_id {remediation_id!r}. "
            f"Expected one of: {', '.join(sorted(_REMEDIATION_INDEX))}."
        )
    if isinstance(ttl_s, bool) or not isinstance(ttl_s, int) or ttl_s < 1 or ttl_s > _MAX_APPROVAL_TTL_S:
        raise ValueError(f"ttl_s must be an integer between 1 and {_MAX_APPROVAL_TTL_S}.")
    key = _resolve_approval_secret(secret)
    ctx = dict(context or {})
    data_dir_str = _resolve_data_dir_str(ctx)
    prereq_digest = compute_prerequisites_digest(rid, ctx)
    now_epoch = time.time()
    expires_at_epoch = int(now_epoch) + ttl_s
    issued_at_utc = datetime.fromtimestamp(now_epoch, tz=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    token_payload = {
        "v": _APPROVAL_TOKEN_VERSION,
        "rid": rid,
        "data_dir": data_dir_str,
        "digest": prereq_digest,
        "iat": int(now_epoch),
        "exp": expires_at_epoch,
        "nonce": secrets.token_hex(8),
    }
    payload_b64 = _b64url_encode(_canonical_json_bytes(token_payload))
    sig_b64 = _sign_approval_payload(payload_b64, key)
    return {
        "approval_token": f"v{_APPROVAL_TOKEN_VERSION}.{payload_b64}.{sig_b64}",
        "remediation_id": rid,
        "data_dir": data_dir_str,
        "prerequisites_digest": prereq_digest,
        "issued_at_utc": issued_at_utc,
        "expires_at_epoch": expires_at_epoch,
        "ttl_s": ttl_s,
    }


def _verify_remediation_approval(
    token: str,
    remediation_id: str,
    context: dict[str, Any],
    *,
    secret: bytes | None = None,
) -> tuple[bool, str, str]:
    if not isinstance(token, str) or not token or len(token) > 4096:
        return False, "invalid_approval_token", "Approval token is missing or malformed."
    parts = token.split(".")
    if len(parts) != 3 or parts[0] != f"v{_APPROVAL_TOKEN_VERSION}" or not parts[1] or not parts[2]:
        return False, "invalid_approval_token", "Approval token format is invalid."
    key = _resolve_approval_secret(secret)
    expected_sig = _sign_approval_payload(parts[1], key)
    if not hmac.compare_digest(parts[2], expected_sig):
        return False, "invalid_approval_signature", "Approval token signature verification failed."
    try:
        payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError):
        return False, "invalid_approval_token", "Approval token payload could not be decoded."
    if not isinstance(payload, dict) or payload.get("v") != _APPROVAL_TOKEN_VERSION:
        return False, "invalid_approval_token", "Approval token payload version is unsupported."
    tok_rid = payload.get("rid")
    tok_dir = payload.get("data_dir")
    tok_digest = payload.get("digest")
    tok_exp = payload.get("exp")
    tok_iat = payload.get("iat")
    if (
        not isinstance(tok_rid, str)
        or not isinstance(tok_dir, str)
        or not isinstance(tok_digest, str)
        or not isinstance(tok_exp, (int, float))
        or isinstance(tok_exp, bool)
        or not isinstance(tok_iat, (int, float))
        or isinstance(tok_iat, bool)
    ):
        return False, "invalid_approval_token", "Approval token payload is missing required fields."

    now_epoch = time.time()
    if now_epoch >= float(tok_exp):
        return False, "expired_approval_token", "Approval token has expired; run dry_run=True to obtain a fresh approval token."
    if float(tok_iat) > now_epoch + 30.0:
        return False, "invalid_approval_token", "Approval token issued-at timestamp is in the future."
    if not hmac.compare_digest(tok_rid, remediation_id):
        return False, "approval_remediation_mismatch", "Approval token does not match the requested remediation_id."
    current_dir = _resolve_data_dir_str(context)
    if not hmac.compare_digest(tok_dir, current_dir):
        return False, "approval_data_dir_mismatch", "Approval token does not match the target data_dir."
    current_digest = compute_prerequisites_digest(remediation_id, context)
    if not hmac.compare_digest(tok_digest, current_digest):
        return (
            False,
            "approval_prerequisites_stale",
            "Target prerequisites changed since dry_run preview; run dry_run=True again before executing.",
        )
    return True, "", "Approval token verified."


def _run_create_data_dirs(ctx: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    raw_dir = ctx.get("data_dir")
    if not raw_dir:
        raise ValueError("create_data_dirs requires context['data_dir'].")
    data_dir = Path(raw_dir).resolve()
    targets = [data_dir, *(data_dir / sub for sub in DEFAULT_DATA_SUBDIRS)]
    missing = [p for p in targets if not p.is_dir()]
    changes: list[dict[str, Any]] = []
    created: list[str] = []
    failed: list[dict[str, str]] = []
    if not dry_run:
        for path in missing:
            try:
                path.mkdir(parents=True, exist_ok=True)
                created.append(str(path))
                changes.append({"action": "created_directory", "path": str(path)})
            except OSError as exc:
                err_msg = f"{exc.__class__.__name__}: {exc}"
                failed.append({"path": str(path), "error": err_msg})
                changes.append({"action": "failed_directory", "path": str(path), "error": err_msg})
        if failed and created:
            status = "partial_failure"
            summary = f"Created {len(created)} directory(ies), failed to create {len(failed)} directory(ies)."
            rollback_hint = "Remove only newly created empty directories in created_paths and inspect failed_paths."
        elif failed:
            status = "failed"
            summary = f"Failed to create {len(failed)} directory(ies)."
            rollback_hint = "No directories were created; resolve failed_paths errors and retry."
        elif created:
            status = "applied"
            summary = f"Created {len(created)} directory(ies)."
            rollback_hint = "Remove only newly created empty directories listed in changes."
        else:
            status = "no_op"
            summary = "All Canvas data directories already exist."
            rollback_hint = "No rollback needed; no directories were created."
    else:
        for path in missing:
            changes.append({"action": "would_create_directory", "path": str(path)})
        status = "dry_run" if missing else "no_op"
        summary = (
            f"Would create {len(missing)} directory(ies)."
            if missing
            else "All Canvas data directories already exist."
        )
        rollback_hint = (
            "Remove only newly created empty directories listed in changes."
            if missing
            else "No rollback needed; no directories were created."
        )
    return {
        "status": status,
        "summary": summary,
        "changes": changes,
        "created_paths": created,
        "failed_paths": failed,
        "backup_path": None,
        "rollback_hint": rollback_hint,
    }


def _discover_lock_files(data_dir: Path | None, ctx: dict[str, Any]) -> list[Path]:
    explicit = ctx.get("lock_paths")
    if explicit:
        return [Path(p).resolve() for p in explicit]
    found: list[Path] = []
    if data_dir is not None and data_dir.is_dir():
        lock_dir = data_dir / "node_locks"
        if lock_dir.is_dir():
            found.extend(sorted(p for p in lock_dir.glob("*.lock") if p.is_file()))
        for candidate in (data_dir / "node.lock", data_dir / ".node.lock"):
            if candidate.is_file():
                found.append(candidate)
    return sorted({p.resolve() for p in found})


def _run_quarantine_stale_node_lock(ctx: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    raw_dir = ctx.get("data_dir")
    data_dir = Path(raw_dir).resolve() if raw_dir else None
    locks = _discover_lock_files(data_dir, ctx)
    if not locks:
        return {
            "status": "no_op",
            "summary": "No node lock files found.",
            "changes": [],
            "backup_path": None,
            "rollback_hint": "No rollback needed; no lock files were quarantined.",
        }
    quarantine_root = (
        Path(ctx["quarantine_dir"]).resolve()
        if ctx.get("quarantine_dir")
        else ((data_dir / "quarantine" / "locks") if data_dir is not None else locks[0].parent / "quarantine")
    )
    stamp = _utc_stamp()
    changes: list[dict[str, Any]] = []
    backup_paths: list[str] = []
    skipped = 0
    pid_probe = ctx.get("pid_alive_probe")

    for lock_path in locks:
        if not lock_path.is_file():
            continue
        pid = _parse_lock_pid(lock_path)
        if pid is None:
            skipped += 1
            changes.append({"action": "skipped_unparseable_pid", "path": str(lock_path), "pid": None})
            continue
        state = pid_probe(pid) if callable(pid_probe) else _pid_alive_status(pid)
        if state != "dead":
            skipped += 1
            changes.append({"action": f"skipped_{state}_pid", "path": str(lock_path), "pid": pid})
            continue
        dest = quarantine_root / f"{lock_path.name}.{stamp}.{uuid.uuid4().hex[:6]}.bak"
        if dry_run:
            changes.append({
                "action": "would_quarantine_lock",
                "path": str(lock_path),
                "backup_path": str(dest),
                "pid": pid,
            })
        else:
            quarantine_root.mkdir(parents=True, exist_ok=True)
            shutil.move(str(lock_path), str(dest))
            backup_paths.append(str(dest))
            changes.append({
                "action": "quarantined_lock",
                "path": str(lock_path),
                "backup_path": str(dest),
                "pid": pid,
            })

    quarantined_count = sum(
        1 for c in changes if c["action"] in {"quarantined_lock", "would_quarantine_lock"}
    )
    if quarantined_count == 0:
        status = "no_op"
    elif dry_run:
        status = "dry_run"
    else:
        status = "applied"
    first_backup = backup_paths[0] if backup_paths else None
    return {
        "status": status,
        "summary": (
            f"{'Would quarantine' if dry_run else 'Quarantined'} {quarantined_count} stale lock file(s); "
            f"left {skipped} active or unverifiable lock file(s) untouched."
        ),
        "changes": changes,
        "backup_path": first_backup,
        "backup_paths": backup_paths,
        "rollback_hint": (
            "Move each backup_path back to its original path to restore quarantined lock files."
            if quarantined_count
            else "No rollback needed; no lock files were moved."
        ),
    }


def _run_init_journal_schema_check(ctx: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    raw_dir = ctx.get("data_dir")
    if not raw_dir:
        raise ValueError("init_journal_schema_check requires context['data_dir'].")
    data_dir = Path(raw_dir).resolve()
    db_path = data_dir / "workbench.sqlite3"
    if not db_path.is_file():
        return {
            "status": "not_initialized",
            "summary": "workbench.sqlite3 does not exist yet; start Canvas to initialise the database.",
            "changes": [{"action": "checked_absent_db", "path": str(db_path)}],
            "backup_path": None,
            "rollback_hint": "Read-only inspection; no state change requires rollback.",
        }
    uri = db_path.as_uri() + "?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            quick = conn.execute("PRAGMA quick_check").fetchone()
            quick_result = str(quick[0]) if quick else "unknown"
            tables = {
                str(row[0])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            missing_tables = [t for t in _REQUIRED_JOURNAL_TABLES if t not in tables]
            schema_version: int | None = None
            if "schema_migrations" in tables:
                ver_row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
                if ver_row and ver_row[0] is not None:
                    schema_version = int(ver_row[0])
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return {
            "status": "failed",
            "summary": f"Read-only Journal schema inspection failed: {exc.__class__.__name__}.",
            "changes": [{"action": "sqlite_check_error", "path": str(db_path), "error": str(exc)}],
            "backup_path": None,
            "rollback_hint": "Read-only inspection; database was not modified.",
        }

    healthy = quick_result.lower() == "ok" and not missing_tables
    return {
        "status": "dry_run" if dry_run else ("checked" if healthy else "incomplete"),
        "summary": (
            f"PRAGMA quick_check={quick_result}; schema_version={schema_version}; "
            f"missing_tables={missing_tables}."
        ),
        "changes": [
            {
                "action": "read_only_schema_check",
                "path": str(db_path),
                "quick_check": quick_result,
                "schema_version": schema_version,
                "missing_tables": missing_tables,
            }
        ],
        "backup_path": None,
        "rollback_hint": "Read-only inspection; no database writes were performed.",
    }


def _run_export_diagnostics(ctx: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    report = ctx.get("report")
    if not isinstance(report, dict):
        raise ValueError("export_diagnostics requires context['report'] dictionary.")
    raw_out = ctx.get("output_path")
    if raw_out:
        out_path = Path(raw_out).resolve()
    elif ctx.get("data_dir"):
        out_path = Path(ctx["data_dir"]).resolve() / "diagnostics" / f"doctor-bundle-{_utc_stamp()}.json"
    else:
        raise ValueError("export_diagnostics requires context['output_path'] or context['data_dir'].")

    if dry_run:
        bundle = export_sanitised_bundle(report, output_path=None)
        return {
            "status": "dry_run",
            "summary": f"Would write sanitised diagnostics bundle to {out_path}.",
            "changes": [{"action": "would_export_bundle", "path": str(out_path)}],
            "output_path": str(out_path),
            "sanitised_sha256": bundle["sanitised_sha256"],
            "redaction_counts": bundle["redaction_counts"],
            "backup_path": None,
            "rollback_hint": "Dry run only; no file was written.",
        }

    bundle = export_sanitised_bundle(report, output_path=out_path)
    return {
        "status": "applied",
        "summary": f"Exported sanitised diagnostics bundle to {out_path}.",
        "changes": [{"action": "exported_bundle", "path": str(out_path)}],
        "output_path": str(out_path),
        "sanitised_sha256": bundle["sanitised_sha256"],
        "redaction_counts": bundle["redaction_counts"],
        "backup_path": None,
        "rollback_hint": f"Delete {out_path} if this exported bundle is no longer required.",
    }


def _run_guidance_apple_signing(_ctx: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    steps = [
        "Confirm Xcode is installed on macOS and select it with xcode-select -p.",
        "Run xcodebuild -runFirstLaunch to complete first-launch components if prompted.",
        "Verify an Apple Development signing identity exists via security find-identity -v -p codesigning.",
        "Assign your own Apple Team ID and unique WebDriverAgent bundle identifier in Xcode.",
        "Enable Developer Mode on the iPhone, pair it with the macOS host, and trust the developer certificate.",
        "Build and probe WebDriverAgent on loopback port 8100 before marking iOS checks passed.",
    ]
    return {
        "status": "dry_run" if dry_run else "guidance",
        "summary": "Returned manual Apple signing and WebDriverAgent checklist; no host changes made.",
        "changes": [],
        "steps": steps,
        "backup_path": None,
        "rollback_hint": "Guidance only; no host state was modified.",
    }


def _run_guidance_macos_python_probe(_ctx: dict[str, Any], *, dry_run: bool) -> dict[str, Any]:
    steps = [
        "Do not modify system Python, do not use sudo, do not set SYSTEM_VERSION_COMPAT, and do not disable TLS.",
        "Inspect the candidate interpreter: python3.12 -c \"import platform, sys; print(sys.version, platform.mac_ver())\".",
        "Inspect wheel tags: python3.12 -c \"import packaging.tags as t; print(list(t.sys_tags())[:5])\".",
        "Verify venv bootstrap support: python3.12 -m ensurepip --version.",
        "Create an isolated environment: python3.12 -m venv .venv and install pinned wheels inside .venv.",
        "Verify system truststore availability without bypassing certificate validation.",
    ]
    return {
        "status": "dry_run" if dry_run else "guidance",
        "summary": "Returned manual macOS Python isolation and probe checklist; no host changes made.",
        "changes": [],
        "steps": steps,
        "backup_path": None,
        "rollback_hint": "Guidance only; no host state was modified.",
    }


_HANDLERS = {
    "create_data_dirs": _run_create_data_dirs,
    "check_clear_stale_node_lock": _run_quarantine_stale_node_lock,
    "init_journal_schema_check": _run_init_journal_schema_check,
    "export_diagnostics": _run_export_diagnostics,
    "guidance_apple_signing": _run_guidance_apple_signing,
    "guidance_macos_python_probe": _run_guidance_macos_python_probe,
}


def apply_remediation(
    remediation_id: str,
    *,
    authorize: bool = False,
    dry_run: bool = False,
    log_path: Path | None = None,
    context: dict[str, Any] | None = None,
    approval_token: str = "",
    require_approval_token: bool = False,
    approval_secret: bytes | None = None,
) -> dict[str, Any]:
    """Execute or preview one allowlisted remediation action with audit logging.

    Raises:
        ValueError: When ``remediation_id`` is not in the remediation catalogue.
        PermissionError: When neither ``authorize=True`` nor ``dry_run=True`` is set,
            or when an approval token is required or supplied and fails validation.
    """
    rid = str(remediation_id or "").strip()
    if rid not in _REMEDIATION_INDEX:
        raise ValueError(
            f"Unknown remediation_id {remediation_id!r}. "
            f"Expected one of: {', '.join(sorted(_REMEDIATION_INDEX))}."
        )

    ctx = dict(context or {})
    data_dir = Path(ctx["data_dir"]).resolve() if ctx.get("data_dir") else None
    attempt_at = _utc_now()

    if not authorize and not dry_run:
        refusal_entry = {
            "timestamp_utc": attempt_at,
            "remediation_id": rid,
            "authorize": False,
            "dry_run": False,
            "outcome": "refused_unauthorised",
            "reason": "Authorisation is required before executing a remediation action.",
        }
        target_log = _resolve_log_path(log_path, data_dir, allow_create_parent=(log_path is not None))
        if target_log is not None:
            _append_jsonl(target_log, refusal_entry)
        raise PermissionError(
            f"Remediation '{rid}' refused: pass authorize=True (or --authorize) or dry_run=True."
        )

    if not dry_run and (require_approval_token or bool(approval_token)):
        if not approval_token:
            err_code = "missing_approval_token"
            err_detail = (
                "An explicit approval_token from dry_run=True is required before executing this remediation."
            )
            ok = False
        else:
            ok, err_code, err_detail = _verify_remediation_approval(
                approval_token,
                rid,
                ctx,
                secret=approval_secret,
            )
        if not ok:
            refusal_entry = {
                "timestamp_utc": attempt_at,
                "remediation_id": rid,
                "authorize": True,
                "dry_run": False,
                "outcome": f"refused_{err_code}",
                "reason": err_detail,
            }
            target_log = _resolve_log_path(log_path, data_dir, allow_create_parent=(log_path is not None))
            if target_log is not None:
                _append_jsonl(target_log, refusal_entry)
            raise PermissionError(f"Remediation '{rid}' refused ({err_code}): {err_detail}")

    handler = _HANDLERS[rid]
    outcome = handler(ctx, dry_run=dry_run)
    result: dict[str, Any] = {
        "remediation_id": rid,
        "title": _REMEDIATION_INDEX[rid]["title"],
        "kind": _REMEDIATION_INDEX[rid]["kind"],
        "timestamp_utc": attempt_at,
        "authorize": bool(authorize),
        "dry_run": bool(dry_run),
        "idempotent": bool(_REMEDIATION_INDEX[rid]["idempotent"]),
        "reversible": bool(_REMEDIATION_INDEX[rid]["reversible"]),
        **outcome,
    }
    if dry_run:
        result["approval"] = issue_remediation_approval(rid, ctx, secret=approval_secret)

    # dry_run must be 100% side-effect free unless the caller explicitly passed log_path.
    if dry_run and log_path is None:
        result["log_path"] = None
        return result

    target_log = _resolve_log_path(
        log_path,
        data_dir,
        allow_create_parent=(not dry_run) or (log_path is not None),
    )
    if target_log is not None:
        log_record = {
            "timestamp_utc": attempt_at,
            "remediation_id": rid,
            "authorize": bool(authorize),
            "dry_run": bool(dry_run),
            "outcome": result["status"],
            "summary": result["summary"],
            "backup_path": result.get("backup_path"),
            "changes_count": len(result.get("changes") or []),
            "rollback_hint": result.get("rollback_hint"),
        }
        _append_jsonl(target_log, log_record)
        result["log_path"] = str(target_log)
    else:
        result["log_path"] = None

    return result
