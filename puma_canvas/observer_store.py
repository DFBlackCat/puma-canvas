"""Append-only Environmental Observer storage, checkpoints, reviews, and ledger.

Stores unsolicited environmental observations, pre/post device/app version
checkpoints, practitioner reviews, and observer configuration separately from
``journal_entries``, ``environment_lifecycle_events``, and
``device_version_observations``.

Integrity & privacy guarantees:
- ``observer_observations``, ``observer_checkpoints``, and ``observer_reviews``
  are strictly append-only (enforced by SQLite ``BEFORE UPDATE`` /
  ``BEFORE DELETE`` abort triggers).
- Every mutating record is appended to the dedicated hash-chained ledger under
  ``DATA/observer/`` **before** the SQLite ``INSERT`` (fail-closed: a ledger
  write failure aborts the SQLite write and propagates the exception).
- Raw device serials and UDIDs are never persisted in observer tables
  (SHA-256 hashes only).
- Observer timestamps never use ``journal_store._parse_iso()``; timezone
  offsets are preserved verbatim (``+01:00``, ``-05:00``, ``Z``, or ``""`` when
  naive/absent).
"""

from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
import re
import sqlite3
import stat
import threading
import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import workbench as wb
from execution_ledger import AppendOnlyLedger, verify_ledger

SCHEMA_VERSION = "canvas.observer/1"

OBSERVATION_CATEGORIES: tuple[str, ...] = (
    "incoming_sms",
    "notification",
    "os_dialog",
    "incoming_call",
    "app_update_notice",
    "network_change",
    "clock_shift",
    "battery_thermal",
    "lock_state",
    "forensic_unmatched_item",
    "other",
)

EVENT_SOURCES: tuple[str, ...] = (
    "carrier_sms_banner",
    "carrier_sms_opened",
    "device_screen",
    "forensic_tool_output",
    "system_prompt",
    "external_network",
    "unknown",
)

RECORDER_TYPES: tuple[str, ...] = ("practitioner", "collector")

REVIEW_STATES: tuple[str, ...] = (
    "unreviewed",
    "acknowledged",
    "confirmed_relevant",
    "benign_noise",
    "inconclusive",
    "unresolved_pending_evidence",
)

REVIEW_DISPOSITIONS: tuple[str, ...] = (
    "retain_test",
    "repeat_test",
    "exclude_test",
    "unresolved_pending_evidence",
    "benign_noise",
    "acknowledged",
)

TIME_BASES: tuple[str, ...] = (
    "exact_device_clock",
    "exact_host_clock",
    "estimated_interval",
    "reported_local",
    "unknown",
)

CHECKPOINT_STATUSES: tuple[str, ...] = (
    "observed",
    "unavailable",
    "unsupported",
    "permission_denied",
    "failed",
    "not_requested",
)

CHECKPOINT_KINDS: tuple[str, ...] = (
    "before_run",
    "after_run",
    "explicit_refresh",
    "pre_acquisition",
    "opt_in_reconnect",
)

CHECKPOINT_FIELDS: tuple[str, ...] = (
    "os_version",
    "os_build",
    "build_fingerprint",
    "security_patch",
    "api_level",
    "app_version",
    "app_build",
)

REVIEW_TARGET_KINDS: tuple[str, ...] = (
    "observation",
    "checkpoint_change",
    "coverage_warning",
    "population_comparison",
)

CHECKPOINT_TARGET_KINDS: tuple[str, ...] = ("os", "app")

SETTINGS_CHECKPOINTS_KEY = "checkpoints_enabled"
_LEDGER_RUN_ID = "observer"
_LEDGER_TABLES: tuple[str, ...] = (
    "observer_observations",
    "observer_checkpoints",
    "observer_reviews",
)
_LEDGER_LOCK = threading.RLock()

_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_TZ_OFFSET_RE = re.compile(r"^(?:Z|z|[+-](?:[01]\d|2[0-3]):?[0-5]\d)$")
_STRICT_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?"
    r"(Z|z|([+-])(\d{2}):?(\d{2}))?$"
)
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_IOS_MODERN_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")
_IOS_LEGACY_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{40}(?![0-9A-Fa-f])")
_SECRET_KV_RE = re.compile(
    r"(?i)\b(password|passcode|passwd|otp|secret|bearer|token|api_?key|authorization|"
    r"cookie|credential|private_?key|access_?token|refresh_?token|serial|udid)\s*([:=])\s*([^\s,;\"'&)]+)"
)
_HASH_LIKE_KEY_RE = re.compile(r"(?:sha256|digest|hash|fingerprint|ledger)", re.I)
_STRIP_DETAIL_KEYS = frozenset({
    "serial",
    "device_serial",
    "raw_serial",
    "adb_serial",
    "udid",
    "raw_udid",
    "password",
    "passcode",
    "passwd",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "secret",
    "private_key",
    "authorization",
    "cookie",
    "credential",
    "path",
    "file_path",
    "absolute_path",
    "source_path",
})
_GENERIC_SERIALS_FOLDED = frozenset({
    "",
    "unknown",
    "none",
    "null",
    "emulator",
    "0123456789abcdef",
    "0000000000000000",
})
_MAX_ERROR_SUMMARY_CHARS = 500
_MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
_MAX_TOTAL_ATTACHMENTS_BYTES = 20 * 1024 * 1024
_MAX_ATTACHMENTS_PER_WRITE = 12
_ALLOWED_ATTACHMENT_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif",
    ".log", ".txt", ".xml", ".json", ".jsonl",
    ".csv", ".pdf", ".gtl", ".eml", ".vcf", ".html",
})
_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_UNIX_EPOCH_NAIVE = datetime(1970, 1, 1)


def _sql_in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    f"""CREATE TABLE IF NOT EXISTS observer_observations (
      id TEXT PRIMARY KEY,
      seq INTEGER NOT NULL,
      root_observation_id TEXT NOT NULL,
      supersedes_observation_id TEXT NOT NULL DEFAULT '',
      revision_n INTEGER NOT NULL DEFAULT 1 CHECK (revision_n >= 1),
      amendment_reason TEXT NOT NULL DEFAULT '',
      retracted INTEGER NOT NULL DEFAULT 0 CHECK (retracted IN (0, 1)),
      retraction_reason TEXT NOT NULL DEFAULT '',
      source_key TEXT NOT NULL DEFAULT '',
      client_event_id TEXT NOT NULL DEFAULT '',
      payload_sha256 TEXT NOT NULL DEFAULT '',
      category TEXT NOT NULL CHECK (category IN ({_sql_in(OBSERVATION_CATEGORIES)})),
      event_source TEXT NOT NULL CHECK (event_source IN ({_sql_in(EVENT_SOURCES)})),
      recorder_type TEXT NOT NULL CHECK (recorder_type IN ({_sql_in(RECORDER_TYPES)})),
      recorder_name TEXT NOT NULL DEFAULT '',
      truth_domain TEXT NOT NULL DEFAULT 'observed' CHECK (truth_domain = 'observed'),
      is_unsolicited INTEGER NOT NULL DEFAULT 1 CHECK (is_unsolicited = 1),
      review_state TEXT NOT NULL DEFAULT 'unreviewed' CHECK (review_state IN ({_sql_in(REVIEW_STATES)})),
      device_id TEXT NOT NULL,
      device_epoch_id TEXT NOT NULL DEFAULT '',
      device_label TEXT NOT NULL DEFAULT '',
      device_platform TEXT NOT NULL DEFAULT '',
      scenario_run_id TEXT NOT NULL DEFAULT '',
      run_id TEXT NOT NULL DEFAULT '',
      node_id TEXT NOT NULL DEFAULT '',
      session_id TEXT NOT NULL DEFAULT '',
      recorded_at_utc TEXT NOT NULL,
      observed_at_utc TEXT NOT NULL DEFAULT '',
      observed_tz_offset TEXT NOT NULL DEFAULT '',
      occurred_start_utc TEXT NOT NULL DEFAULT '',
      occurred_end_utc TEXT NOT NULL DEFAULT '',
      occurred_tz_offset TEXT NOT NULL DEFAULT '',
      time_basis TEXT NOT NULL DEFAULT 'unknown' CHECK (time_basis IN ({_sql_in(TIME_BASES)})),
      occurred_sort_us INTEGER NOT NULL DEFAULT 0,
      description TEXT NOT NULL DEFAULT '',
      details_json TEXT NOT NULL DEFAULT '{{}}',
      evidence_refs_json TEXT NOT NULL DEFAULT '[]',
      ledger_hash TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_observer_obs_source_key "
    "ON observer_observations(source_key) WHERE source_key != ''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_observer_obs_client_event "
    "ON observer_observations(recorder_type, client_event_id) WHERE client_event_id != ''",
    "CREATE INDEX IF NOT EXISTS idx_observer_obs_root "
    "ON observer_observations(root_observation_id, revision_n)",
    "CREATE INDEX IF NOT EXISTS idx_observer_obs_device_time "
    "ON observer_observations(device_id, occurred_sort_us, seq)",
    "CREATE INDEX IF NOT EXISTS idx_observer_obs_srun "
    "ON observer_observations(scenario_run_id)",
    """CREATE TRIGGER IF NOT EXISTS trg_observer_observations_no_update
       BEFORE UPDATE ON observer_observations
       BEGIN
         SELECT RAISE(ABORT, 'observer_observations is append-only; record an amendment revision instead.');
       END""",
    """CREATE TRIGGER IF NOT EXISTS trg_observer_observations_no_delete
       BEFORE DELETE ON observer_observations
       BEGIN
         SELECT RAISE(ABORT, 'observer_observations is append-only and cannot be deleted.');
       END""",
    f"""CREATE TABLE IF NOT EXISTS observer_checkpoints (
      id TEXT PRIMARY KEY,
      seq INTEGER NOT NULL,
      checkpoint_group_id TEXT NOT NULL,
      checkpoint_kind TEXT NOT NULL CHECK (checkpoint_kind IN ({_sql_in(CHECKPOINT_KINDS)})),
      source_key TEXT NOT NULL DEFAULT '',
      client_event_id TEXT NOT NULL DEFAULT '',
      payload_sha256 TEXT NOT NULL DEFAULT '',
      device_id TEXT NOT NULL,
      device_epoch_id TEXT NOT NULL DEFAULT '',
      hardware_serial_sha256 TEXT NOT NULL DEFAULT '' CHECK (hardware_serial_sha256 = '' OR length(hardware_serial_sha256) = 64),
      endpoint_sha256 TEXT NOT NULL DEFAULT '' CHECK (endpoint_sha256 = '' OR length(endpoint_sha256) = 64),
      platform TEXT NOT NULL DEFAULT '',
      target_kind TEXT NOT NULL CHECK (target_kind IN ({_sql_in(CHECKPOINT_TARGET_KINDS)})),
      target_identifier TEXT NOT NULL DEFAULT '',
      field TEXT NOT NULL CHECK (field IN ({_sql_in(CHECKPOINT_FIELDS)})),
      value TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL CHECK (status IN ({_sql_in(CHECKPOINT_STATUSES)})),
      collection_method TEXT NOT NULL DEFAULT '',
      is_os_derived INTEGER NOT NULL DEFAULT 0 CHECK (is_os_derived IN (0, 1)),
      observed_at_utc TEXT NOT NULL DEFAULT '',
      observed_tz_offset TEXT NOT NULL DEFAULT '',
      recorded_at_utc TEXT NOT NULL,
      scenario_run_id TEXT NOT NULL DEFAULT '',
      run_id TEXT NOT NULL DEFAULT '',
      node_id TEXT NOT NULL DEFAULT '',
      detail_code TEXT NOT NULL DEFAULT '',
      error_summary TEXT NOT NULL DEFAULT '',
      ledger_hash TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_observer_chk_source_key "
    "ON observer_checkpoints(source_key) WHERE source_key != ''",
    "CREATE INDEX IF NOT EXISTS idx_observer_chk_device_time "
    "ON observer_checkpoints(device_id, observed_at_utc)",
    "CREATE INDEX IF NOT EXISTS idx_observer_chk_group "
    "ON observer_checkpoints(checkpoint_group_id)",
    "CREATE INDEX IF NOT EXISTS idx_observer_chk_srun "
    "ON observer_checkpoints(scenario_run_id)",
    """CREATE TRIGGER IF NOT EXISTS trg_observer_checkpoints_no_update
       BEFORE UPDATE ON observer_checkpoints
       BEGIN
         SELECT RAISE(ABORT, 'observer_checkpoints is append-only and cannot be updated.');
       END""",
    """CREATE TRIGGER IF NOT EXISTS trg_observer_checkpoints_no_delete
       BEFORE DELETE ON observer_checkpoints
       BEGIN
         SELECT RAISE(ABORT, 'observer_checkpoints is append-only and cannot be deleted.');
       END""",
    f"""CREATE TABLE IF NOT EXISTS observer_reviews (
      id TEXT PRIMARY KEY,
      seq INTEGER NOT NULL,
      target_kind TEXT NOT NULL CHECK (target_kind IN ({_sql_in(REVIEW_TARGET_KINDS)})),
      target_id TEXT NOT NULL,
      target_revision_id TEXT NOT NULL DEFAULT '',
      device_id TEXT NOT NULL DEFAULT '',
      device_epoch_id TEXT NOT NULL DEFAULT '',
      scenario_run_id TEXT NOT NULL DEFAULT '',
      supersedes_review_id TEXT NOT NULL DEFAULT '',
      revision_n INTEGER NOT NULL DEFAULT 1 CHECK (revision_n >= 1),
      source_key TEXT NOT NULL DEFAULT '',
      payload_sha256 TEXT NOT NULL DEFAULT '',
      reviewer TEXT NOT NULL DEFAULT 'practitioner',
      reviewed_at_utc TEXT NOT NULL,
      disposition TEXT NOT NULL CHECK (disposition IN ({_sql_in(REVIEW_DISPOSITIONS)})),
      affected_action_ids_json TEXT NOT NULL DEFAULT '[]',
      rationale TEXT NOT NULL DEFAULT '',
      original_snapshot_json TEXT NOT NULL DEFAULT '{{}}',
      ledger_hash TEXT NOT NULL DEFAULT ''
    )""",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_observer_rev_source_key "
    "ON observer_reviews(source_key) WHERE source_key != ''",
    "CREATE INDEX IF NOT EXISTS idx_observer_rev_target "
    "ON observer_reviews(target_kind, target_id, revision_n)",
    "CREATE INDEX IF NOT EXISTS idx_observer_rev_device "
    "ON observer_reviews(device_id, reviewed_at_utc)",
    "CREATE INDEX IF NOT EXISTS idx_observer_rev_srun "
    "ON observer_reviews(scenario_run_id)",
    """CREATE TRIGGER IF NOT EXISTS trg_observer_reviews_no_update
       BEFORE UPDATE ON observer_reviews
       BEGIN
         SELECT RAISE(ABORT, 'observer_reviews is append-only; record a superseding review instead.');
       END""",
    """CREATE TRIGGER IF NOT EXISTS trg_observer_reviews_no_delete
       BEFORE DELETE ON observer_reviews
       BEGIN
         SELECT RAISE(ABORT, 'observer_reviews is append-only and cannot be deleted.');
       END""",
    """CREATE TABLE IF NOT EXISTS observer_settings (
      key TEXT PRIMARY KEY,
      value_json TEXT NOT NULL,
      updated_at_utc TEXT NOT NULL,
      updated_by TEXT NOT NULL DEFAULT 'practitioner'
    )""",
)


def ensure_schema(db: sqlite3.Connection) -> None:
    """Create the 4 additive observer tables, indexes, and append-only triggers.

    Executes statements individually so callers already inside an active SQLite
    transaction never experience an implicit commit from ``executescript()``.
    """
    for stmt in _SCHEMA_STATEMENTS:
        db.execute(stmt)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _sha256_canonical(payload: Any) -> str:
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _normalize_sha256_field(value: Any, field_name: str) -> str:
    raw = str(value or "").strip().lower()
    if not raw:
        return ""
    if not _HEX64_RE.fullmatch(raw):
        raise ValueError(
            f"{field_name} must be empty or a 64-character lowercase SHA-256 hex digest; "
            "raw device serials or UDIDs are never persisted."
        )
    return raw


def _parse_strict_iso(raw: Any, field_name: str = "timestamp") -> tuple[str, str, int, bool]:
    """Parse an ISO-8601 timestamp strictly, preserving verbatim offset.

    Returns ``(normalized_iso, verbatim_tz_offset, sort_epoch_us, is_aware)``.
    Aware timestamps are converted to UTC ISO-8601 with millisecond precision
    (``+00:00``) so lexicographical ordering matches chronological ordering.
    Naive timestamps keep ``verbatim_tz_offset == ""`` and gain no fake offset.
    Empty/None values return ``("", "", 0, False)``.
    """
    if raw is None:
        return "", "", 0, False
    text = str(raw).strip()
    if not text:
        return "", "", 0, False
    match = _STRICT_ISO_RE.fullmatch(text)
    if not match:
        raise ValueError(f"Invalid ISO-8601 {field_name}: {raw!r}")
    year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
    hour, minute, second = int(match.group(4)), int(match.group(5)), int(match.group(6))
    frac_raw = match.group(7) or ""
    micros = int(frac_raw.ljust(6, "0")[:6]) if frac_raw else 0
    tz_raw = match.group(8) or ""
    if tz_raw:
        if tz_raw in ("Z", "z"):
            tz_offset = timezone.utc
            verbatim_offset = tz_raw
        else:
            sign = 1 if match.group(9) == "+" else -1
            off_h = int(match.group(10))
            off_m = int(match.group(11))
            if off_h > 23 or off_m > 59:
                raise ValueError(f"Invalid timezone offset in {field_name}: {raw!r}")
            from datetime import timedelta

            tz_offset = timezone(timedelta(hours=sign * off_h, minutes=sign * off_m))
            verbatim_offset = tz_raw
        try:
            dt = datetime(year, month, day, hour, minute, second, micros, tzinfo=tz_offset)
        except ValueError as exc:
            raise ValueError(f"Invalid calendar date/time in {field_name}: {raw!r}") from exc
        dt_utc = dt.astimezone(timezone.utc)
        delta = dt_utc - _UNIX_EPOCH
        sort_us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
        return dt_utc.isoformat(timespec="milliseconds"), verbatim_offset, sort_us, True

    try:
        dt_naive = datetime(year, month, day, hour, minute, second, micros)
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date/time in {field_name}: {raw!r}") from exc
    delta = dt_naive - _UNIX_EPOCH_NAIVE
    sort_us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
    return dt_naive.isoformat(timespec="milliseconds"), "", sort_us, False


def _validate_tz_offset(raw: Any, field_name: str) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if not _TZ_OFFSET_RE.fullmatch(text):
        raise ValueError(f"Invalid {field_name}: {raw!r}")
    return text


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, type(default)):
        return raw
    try:
        parsed = json.loads(str(raw or ""))
        return parsed if isinstance(parsed, type(default)) else default
    except (TypeError, ValueError):
        return default


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _all_registered_raw_serials(db: sqlite3.Connection) -> tuple[str, ...]:
    """Return all registered raw device serials strictly for outbound redaction."""
    if not _table_exists(db, "devices"):
        return ()
    rows = db.execute("SELECT serial FROM devices").fetchall()
    seen: list[str] = []
    for row in rows:
        val = str(row["serial"] or "").strip()
        if val and val not in seen:
            seen.append(val)
    return tuple(seen)


def _lookup_device_context(db: sqlite3.Connection, device_id: str) -> dict[str, str]:
    """Read non-sensitive metadata and raw serial (for scrubbing only) for device_id."""
    ctx = {"device_epoch_id": "", "device_label": "", "device_platform": "", "raw_serial": ""}
    if not device_id or not _table_exists(db, "devices"):
        return ctx
    row = db.execute(
        "SELECT serial, alias, details FROM devices WHERE id = ?",
        (device_id,),
    ).fetchone()
    if row:
        details = _safe_json_loads(row["details"], {})
        ctx["raw_serial"] = str(row["serial"] or "").strip()
        ctx["device_label"] = str(row["alias"] or "").strip()
        ctx["device_epoch_id"] = str(details.get("active_epoch_id") or "").strip()
        ctx["device_platform"] = str(details.get("platform") or "").strip().lower()
    if not ctx["device_epoch_id"] and _table_exists(db, "device_epochs"):
        ep_row = db.execute(
            "SELECT id FROM device_epochs WHERE device_id = ? AND is_active = 1 "
            "ORDER BY epoch_number DESC LIMIT 1",
            (device_id,),
        ).fetchone()
        if ep_row:
            ctx["device_epoch_id"] = str(ep_row["id"] or "").strip()
    return ctx


def _scrub_text(
    value: Any,
    *,
    raw_serials: Iterable[str] = (),
    max_len: int = 0,
    skip_legacy_udid: bool = False,
) -> str:
    text = "" if value is None else str(value)
    if not text:
        return ""
    for serial in raw_serials:
        s = str(serial or "").strip()
        if len(s) >= 5 and s.casefold() not in _GENERIC_SERIALS_FOLDED and s in text:
            text = text.replace(s, "[DEVICE_SERIAL_REDACTED]")
    text = _IOS_MODERN_UDID_RE.sub("[UDID_REDACTED]", text)
    if not skip_legacy_udid:
        text = _IOS_LEGACY_UDID_RE.sub("[UDID_REDACTED]", text)
    text = _SECRET_KV_RE.sub(r"\1\2[REDACTED]", text)
    if max_len > 0 and len(text) > max_len:
        text = text[: max_len - 1] + "…"
    return text


def _scrub_json_obj(value: Any, *, raw_serials: Iterable[str] = (), _key_name: str = "") -> Any:
    if isinstance(value, str):
        return _scrub_text(
            value,
            raw_serials=raw_serials,
            skip_legacy_udid=bool(_HASH_LIKE_KEY_RE.search(_key_name)),
        )
    if isinstance(value, list):
        return [_scrub_json_obj(item, raw_serials=raw_serials, _key_name=_key_name) for item in value]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            ks = str(k)
            if ks.lower() in _STRIP_DETAIL_KEYS:
                continue
            out[ks] = _scrub_json_obj(v, raw_serials=raw_serials, _key_name=ks)
        return out
    return value


def _is_reparse_or_symlink(path: Path) -> bool:
    """Return True if path is a symlink or Windows reparse point/junction."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    if stat.S_ISLNK(st.st_mode):
        return True
    file_attrs = getattr(st, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    return bool(file_attrs and (file_attrs & reparse_flag))


def _check_no_symlink_below(root: Path, candidate: Path) -> None:
    """Reject symlinks/reparse points on root itself and every component below root."""
    if _is_reparse_or_symlink(root):
        raise PermissionError(f"Attachment root '{root.name}' must not be a symlink.")
    try:
        rel_parts = candidate.relative_to(root).parts
    except ValueError as exc:
        raise PermissionError("Attachment path escaped allowed storage directories.") from exc
    cur = root
    for part in rel_parts:
        cur = cur / part
        if _is_reparse_or_symlink(cur):
            raise PermissionError("Symlink or reparse-point attachment paths are rejected.")


def _validate_raw_path_segments(raw_path: str) -> list[str]:
    if "\x00" in raw_path:
        raise PermissionError("Null byte rejected in attachment path.")
    normalized = raw_path.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p]
    if ".." in parts:
        raise PermissionError("Path traversal ('..') rejected in attachment path.")
    return parts


def _allowed_attachment_roots() -> tuple[Path, Path]:
    obs_dir = wb.DATA / "observer_attachments"
    jnl_dir = wb.DATA / "journal_attachments"
    return obs_dir, jnl_dir


def _resolve_safe_existing_attachment(raw_path: str) -> tuple[Path, Path, str]:
    """Validate an existing attachment path inside observer_attachments or journal_attachments.

    Returns ``(validated_file_path, matched_root, storage_area_name)``.
    """
    _validate_raw_path_segments(raw_path)
    obs_raw, jnl_raw = _allowed_attachment_roots()
    obs_root = obs_raw.resolve()
    jnl_root = jnl_raw.resolve()
    roots: tuple[tuple[Path, Path, str], ...] = (
        (obs_raw, obs_root, "observer_attachments"),
        (jnl_raw, jnl_root, "journal_attachments"),
    )

    cand_raw = Path(raw_path)
    is_abs = cand_raw.is_absolute() or bool(_WINDOWS_DRIVE_RE.match(raw_path)) or raw_path.startswith(("/", "\\"))
    if is_abs:
        # Reject drive-relative syntax like C:foo.txt
        if _WINDOWS_DRIVE_RE.match(raw_path) and not cand_raw.is_absolute():
            raise PermissionError("Drive-relative attachment paths are rejected.")
        matched: tuple[Path, Path, str] | None = None
        for raw_root, resolved_root, area in roots:
            try:
                cand_raw.relative_to(raw_root)
                _check_no_symlink_below(raw_root, cand_raw)
                matched = (raw_root, resolved_root, area)
                break
            except ValueError:
                pass
            try:
                cand_raw.relative_to(resolved_root)
                _check_no_symlink_below(resolved_root, cand_raw)
                matched = (raw_root, resolved_root, area)
                break
            except ValueError:
                pass
        if matched is None:
            raise PermissionError(
                "Absolute attachment paths outside observer_attachments / journal_attachments are rejected."
            )
        _raw_root, resolved_root, area = matched
        resolved_file = cand_raw.resolve(strict=True)
        if not resolved_file.is_relative_to(resolved_root):
            raise PermissionError("Attachment path escaped allowed storage directories.")
        if not stat.S_ISREG(os.lstat(resolved_file).st_mode):
            raise ValueError("Attachment path must refer to a regular file.")
        return resolved_file, resolved_root, area

    rel_parts = _validate_raw_path_segments(raw_path)
    if not rel_parts:
        raise ValueError("Attachment path is empty.")
    for raw_root, resolved_root, area in roots:
        if not raw_root.exists():
            continue
        candidate = raw_root.joinpath(*rel_parts)
        _check_no_symlink_below(raw_root, candidate)
        if candidate.exists():
            resolved_file = candidate.resolve(strict=True)
            if not resolved_file.is_relative_to(resolved_root):
                raise PermissionError("Attachment path escaped allowed storage directories.")
            if not stat.S_ISREG(os.lstat(resolved_file).st_mode):
                raise ValueError("Attachment path must refer to a regular file.")
            return resolved_file, resolved_root, area
    raise FileNotFoundError(f"Attachment not found in allowed storage directories: {Path(raw_path).name}")


def _sanitize_attachment_filename(raw_name: str) -> tuple[str, str]:
    base_name = Path(str(raw_name or "").replace("\\", "/")).name
    suffix = Path(base_name).suffix.lower()
    if suffix not in _ALLOWED_ATTACHMENT_SUFFIXES:
        raise ValueError(
            f"Unsupported observer attachment type '{suffix or '<none>'}'. "
            f"Allowed: {', '.join(sorted(_ALLOWED_ATTACHMENT_SUFFIXES))}"
        )
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(base_name).stem).strip("._-") or "evidence"
    return f"{safe_stem[:64]}{suffix}", suffix


def _infer_attachment_kind(explicit: Any, suffix: str) -> str:
    raw = str(explicit or "").strip().lower()
    if raw in {"screenshot", "log", "xml", "json", "csv", "pdf", "attachment"}:
        return raw
    if suffix in _IMAGE_SUFFIXES:
        return "screenshot"
    if suffix in {".log", ".txt"}:
        return "log"
    if suffix == ".xml":
        return "xml"
    if suffix in {".json", ".jsonl"}:
        return "json"
    if suffix == ".csv":
        return "csv"
    if suffix == ".pdf":
        return "pdf"
    return "attachment"


def _write_verified_attachment(blob: bytes, raw_name: str, *, explicit_kind: Any = "", expected_sha256: str = "", expected_size: int | None = None) -> dict[str, Any]:
    if not blob:
        raise ValueError(f"Attachment '{raw_name}' is empty.")
    if len(blob) > _MAX_ATTACHMENT_BYTES:
        raise ValueError(f"Attachment '{raw_name}' exceeds the 15 MB limit.")
    safe_filename, suffix = _sanitize_attachment_filename(raw_name)
    actual_sha = hashlib.sha256(blob).hexdigest().lower()
    actual_size = len(blob)
    if expected_sha256:
        exp_sha = _normalize_sha256_field(expected_sha256, "attachment.sha256")
        if exp_sha and exp_sha != actual_sha:
            raise ValueError(f"Attachment SHA-256 mismatch for '{safe_filename}'.")
    if expected_size is not None and int(expected_size) != actual_size:
        raise ValueError(f"Attachment size mismatch for '{safe_filename}'.")

    obs_raw, _jnl_raw = _allowed_attachment_roots()
    if obs_raw.exists() and _is_reparse_or_symlink(obs_raw):
        raise PermissionError("observer_attachments directory must not be a symlink.")
    obs_raw.mkdir(parents=True, exist_ok=True)
    obs_root = obs_raw.resolve()
    stored_name = f"obs_{uuid.uuid4().hex[:12]}_{safe_filename}"
    out_path = (obs_root / stored_name).resolve()
    if not out_path.is_relative_to(obs_root):
        raise PermissionError("Attachment path escaped observer_attachments directory.")
    out_path.write_bytes(blob)

    # Re-read digest and byte size from disk to confirm write integrity.
    written = out_path.read_bytes()
    if len(written) != actual_size or hashlib.sha256(written).hexdigest().lower() != actual_sha:
        out_path.unlink(missing_ok=True)
        raise IOError(f"Attachment integrity verification failed after writing '{safe_filename}'.")
    mime_type, _ = mimetypes.guess_type(safe_filename)
    return {
        "kind": _infer_attachment_kind(explicit_kind, suffix),
        "filename": safe_filename,
        "relative_path": stored_name,
        "storage_area": "observer_attachments",
        "mime_type": mime_type or "application/octet-stream",
        "bytes": actual_size,
        "sha256": actual_sha,
    }


def save_observer_attachment(item: dict[str, Any]) -> dict[str, Any]:
    """Copy or save one observer evidence attachment under ``DATA/observer_attachments``.

    Rejects symlinks, reparse points, path traversal (``..``), and absolute
    paths outside ``observer_attachments`` / ``journal_attachments``. Verifies
    SHA-256 and byte size against optional expected values and disk readback.
    """
    if not isinstance(item, dict):
        raise ValueError("Attachment item must be a mapping.")
    expected_sha = str(item.get("sha256") or "").strip().lower()
    raw_expected_size = item.get("size_bytes") if "size_bytes" in item else item.get("bytes")
    expected_size = int(raw_expected_size) if raw_expected_size not in (None, "") else None
    src_raw = str(item.get("source_path") or item.get("path") or "").strip()
    b64_raw = str(item.get("content_base64") or item.get("data_base64") or "").strip()
    if src_raw:
        src_path, _root, _area = _resolve_safe_existing_attachment(src_raw)
        blob = src_path.read_bytes()
        raw_name = str(item.get("filename") or item.get("name") or src_path.name).strip()
        return _write_verified_attachment(
            blob,
            raw_name,
            explicit_kind=item.get("kind"),
            expected_sha256=expected_sha,
            expected_size=expected_size,
        )
    if b64_raw:
        if "," in b64_raw and b64_raw.lower().startswith("data:"):
            b64_raw = b64_raw.split(",", 1)[1].strip()
        try:
            blob = base64.b64decode(b64_raw, validate=True)
        except Exception as exc:
            raise ValueError("Attachment content is not valid base64 data.") from exc
        raw_name = str(item.get("filename") or item.get("name") or "evidence.bin").strip()
        return _write_verified_attachment(
            blob,
            raw_name,
            explicit_kind=item.get("kind"),
            expected_sha256=expected_sha,
            expected_size=expected_size,
        )
    raise ValueError("Attachment must supply either 'source_path'/'path' or 'content_base64'.")


def _process_evidence_inputs(
    evidence_refs: Any,
    attachments: Any,
    *,
    raw_serials: Iterable[str] = (),
) -> list[dict[str, Any]]:
    refs_out: list[dict[str, Any]] = []
    total_bytes = 0
    if evidence_refs is not None:
        if not isinstance(evidence_refs, list):
            raise ValueError("evidence_refs must be a list.")
        for ref in evidence_refs:
            if not isinstance(ref, dict):
                raise ValueError("Each evidence_refs entry must be a mapping.")
            src_raw = str(ref.get("source_path") or ref.get("path") or "").strip()
            rel_raw = str(ref.get("relative_path") or "").strip()
            if src_raw:
                saved = save_observer_attachment(ref)
                total_bytes += saved["bytes"]
                if total_bytes > _MAX_TOTAL_ATTACHMENTS_BYTES:
                    raise ValueError("Combined attachment size exceeds the 20 MB limit.")
                refs_out.append(saved)
                continue
            clean_ref = _scrub_json_obj(ref, raw_serials=raw_serials)
            if rel_raw:
                _validate_raw_path_segments(rel_raw)
                cand_rel = Path(rel_raw)
                if cand_rel.is_absolute() or _WINDOWS_DRIVE_RE.match(rel_raw) or rel_raw.startswith(("/", "\\")):
                    raise PermissionError("evidence_refs.relative_path must not be an absolute path.")
                # If the referenced file exists in an allowed root, verify it is not a symlink and check digests.
                obs_raw, jnl_raw = _allowed_attachment_roots()
                for root_dir, area in ((obs_raw, "observer_attachments"), (jnl_raw, "journal_attachments")):
                    if not root_dir.exists():
                        continue
                    candidate = root_dir.joinpath(*_validate_raw_path_segments(rel_raw))
                    _check_no_symlink_below(root_dir, candidate)
                    if candidate.exists():
                        resolved_file = candidate.resolve(strict=True)
                        if not resolved_file.is_relative_to(root_dir.resolve()):
                            raise PermissionError("evidence_refs.relative_path escaped allowed storage directories.")
                        blob = resolved_file.read_bytes()
                        actual_sha = hashlib.sha256(blob).hexdigest().lower()
                        if clean_ref.get("sha256"):
                            exp_sha = _normalize_sha256_field(clean_ref["sha256"], "evidence_refs.sha256")
                            if exp_sha and exp_sha != actual_sha:
                                raise ValueError("Referenced attachment SHA-256 mismatch.")
                        exp_sz = clean_ref.get("size_bytes") if "size_bytes" in clean_ref else clean_ref.get("bytes")
                        if exp_sz not in (None, "") and int(exp_sz) != len(blob):
                            raise ValueError("Referenced attachment byte size mismatch.")
                        clean_ref["sha256"] = actual_sha
                        clean_ref["bytes"] = len(blob)
                        clean_ref.setdefault("storage_area", area)
                        break
            refs_out.append(clean_ref)

    if attachments is not None:
        if not isinstance(attachments, list):
            raise ValueError("attachments must be a list.")
        if len(attachments) > _MAX_ATTACHMENTS_PER_WRITE:
            raise ValueError(f"Attach at most {_MAX_ATTACHMENTS_PER_WRITE} files per write.")
        for item in attachments:
            saved = save_observer_attachment(item)
            total_bytes += saved["bytes"]
            if total_bytes > _MAX_TOTAL_ATTACHMENTS_BYTES:
                raise ValueError("Combined attachment size exceeds the 20 MB limit.")
            refs_out.append(saved)
    return refs_out


def _ledger_dir() -> Path:
    return wb.DATA / "observer"


def _append_observer_ledger(table: str, event_type: str, record_id: str, seq: int, payload_sha256: str, payload: dict[str, Any]) -> str:
    """Append one record to ``DATA/observer/ledger.jsonl`` and update manifest.

    Fail-closed: never catches or suppresses write failures.
    """
    ledger = AppendOnlyLedger(_ledger_dir(), run_metadata={"run_id": _LEDGER_RUN_ID}, durable=True)
    row = ledger.append(
        event_type,
        {
            "schema_version": SCHEMA_VERSION,
            "table": table,
            "record_id": record_id,
            "table_seq": seq,
            "payload_sha256": payload_sha256,
            "record": payload,
        },
    )
    ledger.write_manifest()
    entry_hash = str(row.get("entry_sha256") or "")
    if not entry_hash:
        raise IOError("Observer ledger append did not return an entry_sha256 hash.")
    return entry_hash


def _next_seq(db: sqlite3.Connection, table: str) -> int:
    row = db.execute(f"SELECT MAX(seq) FROM {table}").fetchone()
    return int(row[0] or 0) + 1


def _obs_epistemic_stages() -> dict[str, bool]:
    return {
        "intended": False,
        "dispatched": False,
        "observed": True,
        "unsolicited": True,
    }


def _obs_row_to_dict(row: sqlite3.Row, *, deduplicated: bool = False, revisions: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    out = {
        "schema_version": SCHEMA_VERSION,
        "id": row["id"],
        "seq": int(row["seq"]),
        "root_observation_id": row["root_observation_id"],
        "supersedes_observation_id": row["supersedes_observation_id"],
        "revision_n": int(row["revision_n"]),
        "amendment_reason": row["amendment_reason"],
        "retracted": bool(row["retracted"]),
        "retraction_reason": row["retraction_reason"],
        "source_key": row["source_key"],
        "client_event_id": row["client_event_id"],
        "payload_sha256": row["payload_sha256"],
        "category": row["category"],
        "event_source": row["event_source"],
        "recorder_type": row["recorder_type"],
        "recorder_name": row["recorder_name"],
        "truth_domain": row["truth_domain"],
        "is_unsolicited": bool(row["is_unsolicited"]),
        "review_state": row["review_state"],
        "device_id": row["device_id"],
        "device_epoch_id": row["device_epoch_id"],
        "device_label": row["device_label"],
        "device_platform": row["device_platform"],
        "scenario_run_id": row["scenario_run_id"],
        "run_id": row["run_id"],
        "node_id": row["node_id"],
        "session_id": row["session_id"],
        "recorded_at_utc": row["recorded_at_utc"],
        "observed_at_utc": row["observed_at_utc"],
        "observed_tz_offset": row["observed_tz_offset"],
        "occurred_start_utc": row["occurred_start_utc"],
        "occurred_end_utc": row["occurred_end_utc"],
        "occurred_tz_offset": row["occurred_tz_offset"],
        "time_basis": row["time_basis"],
        "occurred_sort_us": int(row["occurred_sort_us"]),
        "description": row["description"],
        "details": _safe_json_loads(row["details_json"], {}),
        "evidence_refs": _safe_json_loads(row["evidence_refs_json"], []),
        "ledger_hash": row["ledger_hash"],
        "epistemic_stages": _obs_epistemic_stages(),
        "deduplicated": bool(deduplicated),
    }
    if revisions is not None:
        out["revisions"] = revisions
    return out


def _chk_row_to_dict(row: sqlite3.Row, *, deduplicated: bool = False) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "id": row["id"],
        "seq": int(row["seq"]),
        "checkpoint_group_id": row["checkpoint_group_id"],
        "checkpoint_kind": row["checkpoint_kind"],
        "source_key": row["source_key"],
        "client_event_id": row["client_event_id"],
        "payload_sha256": row["payload_sha256"],
        "device_id": row["device_id"],
        "device_epoch_id": row["device_epoch_id"],
        "hardware_serial_sha256": row["hardware_serial_sha256"],
        "endpoint_sha256": row["endpoint_sha256"],
        "platform": row["platform"],
        "target_kind": row["target_kind"],
        "target_identifier": row["target_identifier"],
        "field": row["field"],
        "value": row["value"],
        "status": row["status"],
        "collection_method": row["collection_method"],
        "is_os_derived": bool(row["is_os_derived"]),
        "observed_at_utc": row["observed_at_utc"],
        "observed_tz_offset": row["observed_tz_offset"],
        "recorded_at_utc": row["recorded_at_utc"],
        "scenario_run_id": row["scenario_run_id"],
        "run_id": row["run_id"],
        "node_id": row["node_id"],
        "detail_code": row["detail_code"],
        "error_summary": row["error_summary"],
        "ledger_hash": row["ledger_hash"],
        "deduplicated": bool(deduplicated),
    }


def _rev_row_to_dict(row: sqlite3.Row, *, deduplicated: bool = False) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "id": row["id"],
        "seq": int(row["seq"]),
        "target_kind": row["target_kind"],
        "target_id": row["target_id"],
        "target_revision_id": row["target_revision_id"],
        "device_id": row["device_id"],
        "device_epoch_id": row["device_epoch_id"],
        "scenario_run_id": row["scenario_run_id"],
        "supersedes_review_id": row["supersedes_review_id"],
        "revision_n": int(row["revision_n"]),
        "source_key": row["source_key"],
        "payload_sha256": row["payload_sha256"],
        "reviewer": row["reviewer"],
        "reviewed_at_utc": row["reviewed_at_utc"],
        "disposition": row["disposition"],
        "affected_action_ids": _safe_json_loads(row["affected_action_ids_json"], []),
        "rationale": row["rationale"],
        "original_snapshot": _safe_json_loads(row["original_snapshot_json"], {}),
        "ledger_hash": row["ledger_hash"],
        "deduplicated": bool(deduplicated),
    }


def _validate_enum(value: Any, allowed: tuple[str, ...], field_name: str, *, default: str | None = None) -> str:
    raw = str(value or "").strip()
    if not raw:
        if default is not None:
            return default
        raise ValueError(f"{field_name} is required and must be one of: {', '.join(allowed)}.")
    if raw not in allowed:
        raise ValueError(f"Invalid {field_name}: {raw!r}. Must be one of: {', '.join(allowed)}.")
    return raw


def _db_ctx(db: sqlite3.Connection | None, *, write: bool = False):
    if db is not None:
        return nullcontext(db)
    return wb.transaction()


def _check_obs_idempotency(
    db: sqlite3.Connection,
    *,
    source_key: str,
    recorder_type: str,
    client_event_id: str,
    payload_sha256: str,
) -> dict[str, Any] | None:
    if source_key:
        existing = db.execute(
            "SELECT * FROM observer_observations WHERE source_key = ?",
            (source_key,),
        ).fetchone()
        if existing:
            if existing["payload_sha256"] != payload_sha256:
                raise wb.ConflictError(
                    f"Conflicting duplicate observer observation for source_key '{source_key}'.",
                    current=_obs_row_to_dict(existing),
                )
            return _obs_row_to_dict(existing, deduplicated=True)
    if client_event_id:
        existing = db.execute(
            "SELECT * FROM observer_observations WHERE recorder_type = ? AND client_event_id = ?",
            (recorder_type, client_event_id),
        ).fetchone()
        if existing:
            if existing["payload_sha256"] != payload_sha256:
                raise wb.ConflictError(
                    f"Conflicting duplicate observer observation for ({recorder_type}, {client_event_id}).",
                    current=_obs_row_to_dict(existing),
                )
            return _obs_row_to_dict(existing, deduplicated=True)
    return None


def _validate_start_end_order(
    start_iso: str,
    start_us: int,
    start_aware: bool,
    end_iso: str,
    end_us: int,
    end_aware: bool,
) -> None:
    if not (start_iso and end_iso):
        return
    if start_aware != end_aware:
        raise ValueError("Cannot compare naive and timezone-aware occurred_start_utc / occurred_end_utc timestamps.")
    if start_us > end_us:
        raise ValueError(
            f"occurred_start_utc ({start_iso}) must be less than or equal to occurred_end_utc ({end_iso})."
        )


def _observation_payload_for_hash(fields: dict[str, Any]) -> dict[str, Any]:
    return {
        "category": fields["category"],
        "event_source": fields["event_source"],
        "recorder_type": fields["recorder_type"],
        "recorder_name": fields["recorder_name"],
        "review_state": fields["review_state"],
        "device_id": fields["device_id"],
        "device_epoch_id": fields["device_epoch_id"],
        "device_label": fields["device_label"],
        "device_platform": fields["device_platform"],
        "scenario_run_id": fields["scenario_run_id"],
        "run_id": fields["run_id"],
        "node_id": fields["node_id"],
        "session_id": fields["session_id"],
        "observed_at_utc": fields["observed_at_utc"],
        "observed_tz_offset": fields["observed_tz_offset"],
        "occurred_start_utc": fields["occurred_start_utc"],
        "occurred_end_utc": fields["occurred_end_utc"],
        "occurred_tz_offset": fields["occurred_tz_offset"],
        "time_basis": fields["time_basis"],
        "description": fields["description"],
        "details": fields["details"],
        "evidence_refs": fields["evidence_refs"],
        "amendment_reason": fields.get("amendment_reason", ""),
        "retracted": bool(fields.get("retracted", False)),
        "retraction_reason": fields.get("retraction_reason", ""),
    }


def _normalize_observation_fields(
    db: sqlite3.Connection,
    body: dict[str, Any],
    *,
    source_key: str = "",
    base: sqlite3.Row | None = None,
) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("Observation body must be a mapping.")
    if "truth_domain" in body and body["truth_domain"] not in (None, "", "observed"):
        raise ValueError("Observer observations must always use truth_domain='observed'.")
    if "is_unsolicited" in body and body["is_unsolicited"] not in (None, True, 1):
        raise ValueError("Observer observations must remain unsolicited (is_unsolicited=True).")

    category = _validate_enum(
        body["category"] if "category" in body else (base["category"] if base else "other"),
        OBSERVATION_CATEGORIES,
        "category",
    )
    event_source = _validate_enum(
        body["event_source"] if "event_source" in body else (base["event_source"] if base else "unknown"),
        EVENT_SOURCES,
        "event_source",
    )
    recorder_type = _validate_enum(
        body["recorder_type"] if "recorder_type" in body else (base["recorder_type"] if base else "practitioner"),
        RECORDER_TYPES,
        "recorder_type",
    )
    default_rec_name = base["recorder_name"] if base else recorder_type
    recorder_name = str(body["recorder_name"] if "recorder_name" in body else default_rec_name).strip()[:200]
    review_state = _validate_enum(
        body["review_state"] if "review_state" in body else (base["review_state"] if base else "unreviewed"),
        REVIEW_STATES,
        "review_state",
    )
    device_id = str(body["device_id"] if "device_id" in body else (base["device_id"] if base else "")).strip()
    if not device_id:
        raise ValueError("device_id is required for an observer observation.")
    dev_ctx = _lookup_device_context(db, device_id)
    raw_serials = _all_registered_raw_serials(db) or ((dev_ctx["raw_serial"],) if dev_ctx["raw_serial"] else ())

    raw_epoch = body["device_epoch_id"] if "device_epoch_id" in body else (base["device_epoch_id"] if base else "")
    device_epoch_id = str(raw_epoch or "").strip() or dev_ctx["device_epoch_id"]
    raw_label = body["device_label"] if "device_label" in body else (base["device_label"] if base else "")
    device_label = _scrub_text(str(raw_label or "").strip() or dev_ctx["device_label"], raw_serials=raw_serials)
    raw_plat = body["device_platform"] if "device_platform" in body else (base["device_platform"] if base else "")
    device_platform = str(raw_plat or "").strip().lower() or dev_ctx["device_platform"]

    # Never invent scenario_run_id; leave '' for between-run events.
    scenario_run_id = str(
        body["scenario_run_id"] if "scenario_run_id" in body else (base["scenario_run_id"] if base else "")
    ).strip()
    run_id = str(body["run_id"] if "run_id" in body else (base["run_id"] if base else "")).strip()
    node_id = str(body["node_id"] if "node_id" in body else (base["node_id"] if base else "")).strip()
    session_id = str(body["session_id"] if "session_id" in body else (base["session_id"] if base else "")).strip()
    eff_source_key = str(source_key or body.get("source_key") or "").strip()
    client_event_id = str(body.get("client_event_id") or "").strip()

    # Strict timestamps (never uses journal_store._parse_iso()).
    if "observed_at_utc" in body or "observed_at" in body:
        obs_raw = body.get("observed_at_utc") if "observed_at_utc" in body else body.get("observed_at")
        obs_iso, obs_parsed_off, obs_us, _obs_aware = _parse_strict_iso(obs_raw, "observed_at_utc")
        obs_tz = (
            _validate_tz_offset(body["observed_tz_offset"], "observed_tz_offset")
            if "observed_tz_offset" in body
            else obs_parsed_off
        )
    elif base is not None:
        obs_iso, obs_tz, obs_us, _obs_aware = _parse_strict_iso(base["observed_at_utc"], "observed_at_utc")
        if "observed_tz_offset" in body:
            obs_tz = _validate_tz_offset(body["observed_tz_offset"], "observed_tz_offset")
        else:
            obs_tz = base["observed_tz_offset"]
    else:
        obs_iso, obs_tz, obs_us = "", "", 0

    if "occurred_start_utc" in body or "occurred_start" in body:
        st_raw = body.get("occurred_start_utc") if "occurred_start_utc" in body else body.get("occurred_start")
        st_iso, st_off, st_us, st_aware = _parse_strict_iso(st_raw, "occurred_start_utc")
    elif base is not None:
        st_iso, _b_st_off, st_us, st_aware = _parse_strict_iso(base["occurred_start_utc"], "occurred_start_utc")
        st_off = base["occurred_tz_offset"]
    else:
        st_iso, st_off, st_us, st_aware = "", "", 0, False

    if "occurred_end_utc" in body or "occurred_end" in body:
        en_raw = body.get("occurred_end_utc") if "occurred_end_utc" in body else body.get("occurred_end")
        en_iso, en_off, en_us, en_aware = _parse_strict_iso(en_raw, "occurred_end_utc")
    elif base is not None:
        en_iso, _b_en_off, en_us, en_aware = _parse_strict_iso(base["occurred_end_utc"], "occurred_end_utc")
        en_off = ""
    else:
        en_iso, en_off, en_us, en_aware = "", "", 0, False

    _validate_start_end_order(st_iso, st_us, st_aware, en_iso, en_us, en_aware)

    if "occurred_tz_offset" in body:
        occ_tz = _validate_tz_offset(body["occurred_tz_offset"], "occurred_tz_offset")
    elif "occurred_start_utc" in body or "occurred_start" in body or "occurred_end_utc" in body or "occurred_end" in body:
        occ_tz = st_off or en_off
    elif base is not None:
        occ_tz = base["occurred_tz_offset"]
    else:
        occ_tz = ""

    time_basis = _validate_enum(
        body["time_basis"] if "time_basis" in body else (base["time_basis"] if base else "unknown"),
        TIME_BASES,
        "time_basis",
    )

    recorded_at_utc = _utc_now_iso()
    _rec_iso, _rec_off, rec_us, _rec_aware = _parse_strict_iso(recorded_at_utc, "recorded_at_utc")
    if st_iso:
        occurred_sort_us = st_us
    elif obs_iso:
        occurred_sort_us = obs_us
    else:
        occurred_sort_us = rec_us

    if "description" in body:
        raw_desc = body["description"]
    elif "summary" in body:
        raw_desc = body["summary"]
    elif base is not None:
        raw_desc = base["description"]
    else:
        raw_desc = ""
    description = _scrub_text(raw_desc, raw_serials=raw_serials)

    if "details" in body:
        if body["details"] is None:
            details_in: dict[str, Any] = {}
        elif isinstance(body["details"], dict):
            details_in = body["details"]
        else:
            raise ValueError("details must be a mapping.")
    elif base is not None:
        details_in = _safe_json_loads(base["details_json"], {})
    else:
        details_in = {}
    details = _scrub_json_obj(details_in, raw_serials=raw_serials)

    if "evidence_refs" in body or "attachments" in body:
        base_refs = _safe_json_loads(base["evidence_refs_json"], []) if (base is not None and "evidence_refs" not in body) else None
        ev_input = body["evidence_refs"] if "evidence_refs" in body else base_refs
        evidence_refs = _process_evidence_inputs(ev_input, body.get("attachments"), raw_serials=raw_serials)
    elif base is not None:
        evidence_refs = _safe_json_loads(base["evidence_refs_json"], [])
    else:
        evidence_refs = []

    return {
        "source_key": eff_source_key,
        "client_event_id": client_event_id,
        "category": category,
        "event_source": event_source,
        "recorder_type": recorder_type,
        "recorder_name": recorder_name,
        "review_state": review_state,
        "device_id": device_id,
        "device_epoch_id": device_epoch_id,
        "device_label": device_label,
        "device_platform": device_platform,
        "scenario_run_id": scenario_run_id,
        "run_id": run_id,
        "node_id": node_id,
        "session_id": session_id,
        "recorded_at_utc": recorded_at_utc,
        "observed_at_utc": obs_iso,
        "observed_tz_offset": obs_tz,
        "occurred_start_utc": st_iso,
        "occurred_end_utc": en_iso,
        "occurred_tz_offset": occ_tz,
        "time_basis": time_basis,
        "occurred_sort_us": occurred_sort_us,
        "description": description,
        "details": details,
        "evidence_refs": evidence_refs,
    }


def record_observation(
    body: dict[str, Any],
    *,
    source_key: str = "",
    db: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Append a new unsolicited environmental observation (never touches journal_entries)."""
    with _LEDGER_LOCK, _db_ctx(db, write=True) as conn:
        ensure_schema(conn)
        fields = _normalize_observation_fields(conn, body, source_key=source_key)
        fields["amendment_reason"] = ""
        fields["retracted"] = False
        fields["retraction_reason"] = ""
        payload_sha256 = _sha256_canonical(_observation_payload_for_hash(fields))

        dup = _check_obs_idempotency(
            conn,
            source_key=fields["source_key"],
            recorder_type=fields["recorder_type"],
            client_event_id=fields["client_event_id"],
            payload_sha256=payload_sha256,
        )
        if dup is not None:
            return dup

        seq = _next_seq(conn, "observer_observations")
        obs_id = f"obs-{uuid.uuid4().hex[:14]}"
        ledger_payload = {
            **fields,
            "id": obs_id,
            "seq": seq,
            "root_observation_id": obs_id,
            "supersedes_observation_id": "",
            "revision_n": 1,
            "truth_domain": "observed",
            "is_unsolicited": True,
            "payload_sha256": payload_sha256,
        }
        # Fail-closed: append to hash-chained ledger BEFORE inserting into SQLite.
        ledger_hash = _append_observer_ledger(
            "observer_observations", "observation_recorded", obs_id, seq, payload_sha256, ledger_payload
        )
        conn.execute(
            """INSERT INTO observer_observations (
                 id, seq, root_observation_id, supersedes_observation_id, revision_n,
                 amendment_reason, retracted, retraction_reason, source_key, client_event_id,
                 payload_sha256, category, event_source, recorder_type, recorder_name,
                 truth_domain, is_unsolicited, review_state, device_id, device_epoch_id,
                 device_label, device_platform, scenario_run_id, run_id, node_id, session_id,
                 recorded_at_utc, observed_at_utc, observed_tz_offset,
                 occurred_start_utc, occurred_end_utc, occurred_tz_offset,
                 time_basis, occurred_sort_us, description, details_json, evidence_refs_json,
                 ledger_hash
               ) VALUES (
                 ?, ?, ?, '', 1, '', 0, '', ?, ?,
                 ?, ?, ?, ?, ?,
                 'observed', 1, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?
               )""",
            (
                obs_id, seq, obs_id, fields["source_key"], fields["client_event_id"],
                payload_sha256, fields["category"], fields["event_source"], fields["recorder_type"],
                fields["recorder_name"], fields["review_state"], fields["device_id"],
                fields["device_epoch_id"], fields["device_label"], fields["device_platform"],
                fields["scenario_run_id"], fields["run_id"], fields["node_id"], fields["session_id"],
                fields["recorded_at_utc"], fields["observed_at_utc"], fields["observed_tz_offset"],
                fields["occurred_start_utc"], fields["occurred_end_utc"], fields["occurred_tz_offset"],
                fields["time_basis"], fields["occurred_sort_us"], fields["description"],
                json.dumps(fields["details"], ensure_ascii=False, sort_keys=True),
                json.dumps(fields["evidence_refs"], ensure_ascii=False, sort_keys=True),
                ledger_hash,
            ),
        )
        row = conn.execute("SELECT * FROM observer_observations WHERE id = ?", (obs_id,)).fetchone()
        return _obs_row_to_dict(row, deduplicated=False)


def _resolve_root_rows(db: sqlite3.Connection, root_or_obs_id: str) -> list[sqlite3.Row]:
    key = str(root_or_obs_id or "").strip()
    if not key:
        raise LookupError("Observation ID is required.")
    rows = db.execute(
        "SELECT * FROM observer_observations WHERE root_observation_id = ? ORDER BY revision_n ASC, seq ASC, id ASC",
        (key,),
    ).fetchall()
    if rows:
        return rows
    match = db.execute(
        "SELECT root_observation_id FROM observer_observations WHERE id = ?",
        (key,),
    ).fetchone()
    if not match:
        raise LookupError(f"Observer observation not found: {key}")
    return db.execute(
        "SELECT * FROM observer_observations WHERE root_observation_id = ? ORDER BY revision_n ASC, seq ASC, id ASC",
        (match["root_observation_id"],),
    ).fetchall()


def amend_observation(
    root_id: str,
    body: dict[str, Any],
    *,
    source_key: str = "",
    db: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Append a superseding revision (or retraction) to an existing observation."""
    with _LEDGER_LOCK, _db_ctx(db, write=True) as conn:
        ensure_schema(conn)
        history = _resolve_root_rows(conn, root_id)
        current = history[-1]
        canon_root_id = str(current["root_observation_id"])

        retracted = bool(body["retracted"]) if "retracted" in body else bool(current["retracted"])
        raw_reason = str(body.get("amendment_reason") or body.get("reason") or "").strip()
        raw_ret_reason = str(body.get("retraction_reason") or "").strip()
        if retracted and not raw_ret_reason:
            raw_ret_reason = raw_reason or str(current["retraction_reason"] or "").strip()
        amendment_reason = raw_reason or (raw_ret_reason if retracted else "")
        if not amendment_reason:
            raise ValueError("amendment_reason (or reason) is required when amending an observation.")

        fields = _normalize_observation_fields(conn, body, source_key=source_key, base=current)
        raw_serials = _all_registered_raw_serials(conn)
        fields["amendment_reason"] = _scrub_text(amendment_reason, raw_serials=raw_serials)
        fields["retracted"] = retracted
        fields["retraction_reason"] = _scrub_text(raw_ret_reason, raw_serials=raw_serials) if retracted else ""
        payload_sha256 = _sha256_canonical(_observation_payload_for_hash(fields))

        # Check idempotency BEFORE expected_revision so safe retries return deduplicated=True.
        dup = _check_obs_idempotency(
            conn,
            source_key=fields["source_key"],
            recorder_type=fields["recorder_type"],
            client_event_id=fields["client_event_id"],
            payload_sha256=payload_sha256,
        )
        if dup is not None:
            return dup

        if "expected_revision" in body and body["expected_revision"] is not None:
            if isinstance(body["expected_revision"], bool):
                raise ValueError("expected_revision must be an integer, not a boolean.")
            expected_rev = int(body["expected_revision"])
            if expected_rev != int(current["revision_n"]):
                raise wb.ConflictError(
                    f"Observation '{canon_root_id}' is at revision {current['revision_n']}, "
                    f"expected {expected_rev}.",
                    current=_obs_row_to_dict(current),
                )

        seq = _next_seq(conn, "observer_observations")
        rev_n = int(current["revision_n"]) + 1
        obs_id = f"obs-{uuid.uuid4().hex[:14]}"
        ledger_payload = {
            **fields,
            "id": obs_id,
            "seq": seq,
            "root_observation_id": canon_root_id,
            "supersedes_observation_id": current["id"],
            "revision_n": rev_n,
            "truth_domain": "observed",
            "is_unsolicited": True,
            "payload_sha256": payload_sha256,
        }
        ledger_hash = _append_observer_ledger(
            "observer_observations", "observation_amended", obs_id, seq, payload_sha256, ledger_payload
        )
        conn.execute(
            """INSERT INTO observer_observations (
                 id, seq, root_observation_id, supersedes_observation_id, revision_n,
                 amendment_reason, retracted, retraction_reason, source_key, client_event_id,
                 payload_sha256, category, event_source, recorder_type, recorder_name,
                 truth_domain, is_unsolicited, review_state, device_id, device_epoch_id,
                 device_label, device_platform, scenario_run_id, run_id, node_id, session_id,
                 recorded_at_utc, observed_at_utc, observed_tz_offset,
                 occurred_start_utc, occurred_end_utc, occurred_tz_offset,
                 time_basis, occurred_sort_us, description, details_json, evidence_refs_json,
                 ledger_hash
               ) VALUES (
                 ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?,
                 'observed', 1, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?
               )""",
            (
                obs_id, seq, canon_root_id, current["id"], rev_n,
                fields["amendment_reason"], 1 if fields["retracted"] else 0,
                fields["retraction_reason"], fields["source_key"], fields["client_event_id"],
                payload_sha256, fields["category"], fields["event_source"], fields["recorder_type"],
                fields["recorder_name"], fields["review_state"], fields["device_id"],
                fields["device_epoch_id"], fields["device_label"], fields["device_platform"],
                fields["scenario_run_id"], fields["run_id"], fields["node_id"], fields["session_id"],
                fields["recorded_at_utc"], fields["observed_at_utc"], fields["observed_tz_offset"],
                fields["occurred_start_utc"], fields["occurred_end_utc"], fields["occurred_tz_offset"],
                fields["time_basis"], fields["occurred_sort_us"], fields["description"],
                json.dumps(fields["details"], ensure_ascii=False, sort_keys=True),
                json.dumps(fields["evidence_refs"], ensure_ascii=False, sort_keys=True),
                ledger_hash,
            ),
        )
        row = conn.execute("SELECT * FROM observer_observations WHERE id = ?", (obs_id,)).fetchone()
        return _obs_row_to_dict(row, deduplicated=False)


def list_observations(
    *,
    device_id: str | None = None,
    epoch_id: str | None = None,
    scenario_run_id: str | None = None,
    include_history: bool = False,
    include_retracted: bool = False,
    db: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """Return effective observer observations ordered by occurred time and sequence."""
    with _db_ctx(db, write=False) as conn:
        if not _table_exists(conn, "observer_observations"):
            return []
        rows = conn.execute(
            "SELECT * FROM observer_observations ORDER BY root_observation_id ASC, revision_n ASC, seq ASC, id ASC"
        ).fetchall()
    groups: dict[str, list[sqlite3.Row]] = {}
    for row in rows:
        groups.setdefault(str(row["root_observation_id"]), []).append(row)

    results: list[dict[str, Any]] = []
    for _root_id, history in groups.items():
        eff = history[-1]
        if device_id is not None and eff["device_id"] != device_id:
            continue
        if epoch_id is not None and eff["device_epoch_id"] != epoch_id:
            continue
        if scenario_run_id is not None and eff["scenario_run_id"] != scenario_run_id:
            continue
        if not include_retracted and int(eff["retracted"]):
            continue
        rev_list = [_obs_row_to_dict(r) for r in history] if include_history else None
        results.append(_obs_row_to_dict(eff, revisions=rev_list))

    results.sort(key=lambda r: (int(r["occurred_sort_us"]), int(r["seq"]), str(r["id"])))
    return results


def get_observation(
    obs_id: str,
    *,
    include_history: bool = True,
    db: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Fetch an observer observation by root or revision ID (raises LookupError if absent)."""
    key = str(obs_id or "").strip()
    if not key:
        raise LookupError("Observation ID is required.")
    with _db_ctx(db, write=False) as conn:
        if not _table_exists(conn, "observer_observations"):
            raise LookupError(f"Observer observation not found: {key}")
        history = _resolve_root_rows(conn, key)
    target = history[-1]
    if key != str(target["root_observation_id"]):
        for row in history:
            if row["id"] == key:
                target = row
                break
    rev_list = [_obs_row_to_dict(r) for r in history] if include_history else None
    return _obs_row_to_dict(target, revisions=rev_list)


def record_checkpoint(
    db: sqlite3.Connection | None,
    *,
    checkpoint_group_id: str,
    checkpoint_kind: str,
    device_id: str,
    device_epoch_id: str = "",
    hardware_serial_sha256: str = "",
    endpoint_sha256: str = "",
    platform: str = "",
    target_kind: str = "os",
    target_identifier: str = "",
    field: str = "",
    value: str = "",
    status: str = "unavailable",
    collection_method: str = "",
    is_os_derived: bool = False,
    observed_at_utc: str = "",
    observed_tz_offset: str = "",
    scenario_run_id: str = "",
    run_id: str = "",
    node_id: str = "",
    detail_code: str = "",
    error_summary: str = "",
    source_key: str = "",
    client_event_id: str = "",
) -> dict[str, Any]:
    """Append one device or app version checkpoint (persisting all 6 statuses)."""
    grp_id = str(checkpoint_group_id or "").strip()
    if not grp_id:
        raise ValueError("checkpoint_group_id is required.")
    kind = _validate_enum(checkpoint_kind, CHECKPOINT_KINDS, "checkpoint_kind")
    dev_id = str(device_id or "").strip()
    if not dev_id:
        raise ValueError("device_id is required.")
    tgt_kind = _validate_enum(target_kind, CHECKPOINT_TARGET_KINDS, "target_kind")
    fld = _validate_enum(field, CHECKPOINT_FIELDS, "field")
    st = _validate_enum(status, CHECKPOINT_STATUSES, "status")
    hw_sha = _normalize_sha256_field(hardware_serial_sha256, "hardware_serial_sha256")
    ep_sha = _normalize_sha256_field(endpoint_sha256, "endpoint_sha256")
    obs_iso, obs_parsed_off, _obs_us, _obs_aware = _parse_strict_iso(observed_at_utc, "observed_at_utc")
    obs_tz = _validate_tz_offset(observed_tz_offset, "observed_tz_offset") if observed_tz_offset else obs_parsed_off
    eff_source_key = str(source_key or "").strip()
    eff_client_id = str(client_event_id or "").strip()
    recorded_at_utc = _utc_now_iso()

    with _LEDGER_LOCK, _db_ctx(db, write=True) as conn:
        ensure_schema(conn)
        dev_ctx = _lookup_device_context(conn, dev_id)
        raw_serials = _all_registered_raw_serials(conn) or ((dev_ctx["raw_serial"],) if dev_ctx["raw_serial"] else ())
        eff_epoch = str(device_epoch_id or "").strip() or dev_ctx["device_epoch_id"]
        eff_plat = str(platform or "").strip().lower() or dev_ctx["device_platform"]
        eff_target_id = _scrub_text(target_identifier, raw_serials=raw_serials, skip_legacy_udid=False)
        eff_value = _scrub_text(value, raw_serials=raw_serials, skip_legacy_udid=False)
        eff_err = _scrub_text(error_summary, raw_serials=raw_serials, max_len=_MAX_ERROR_SUMMARY_CHARS)
        eff_method = str(collection_method or "").strip()
        eff_detail_code = _scrub_text(detail_code, raw_serials=raw_serials, skip_legacy_udid=False)
        eff_srun = str(scenario_run_id or "").strip()
        eff_run = str(run_id or "").strip()
        eff_node = str(node_id or "").strip()
        eff_is_os_derived = bool(is_os_derived)

        payload_for_hash = {
            "checkpoint_group_id": grp_id,
            "checkpoint_kind": kind,
            "device_id": dev_id,
            "device_epoch_id": eff_epoch,
            "hardware_serial_sha256": hw_sha,
            "endpoint_sha256": ep_sha,
            "platform": eff_plat,
            "target_kind": tgt_kind,
            "target_identifier": eff_target_id,
            "field": fld,
            "value": eff_value,
            "status": st,
            "collection_method": eff_method,
            "is_os_derived": eff_is_os_derived,
            "observed_at_utc": obs_iso,
            "observed_tz_offset": obs_tz,
            "scenario_run_id": eff_srun,
            "run_id": eff_run,
            "node_id": eff_node,
            "detail_code": eff_detail_code,
            "error_summary": eff_err,
        }
        payload_sha256 = _sha256_canonical(payload_for_hash)

        if eff_source_key:
            existing = conn.execute(
                "SELECT * FROM observer_checkpoints WHERE source_key = ?",
                (eff_source_key,),
            ).fetchone()
            if existing:
                if existing["payload_sha256"] != payload_sha256:
                    raise wb.ConflictError(
                        f"Conflicting duplicate observer checkpoint for source_key '{eff_source_key}'.",
                        current=_chk_row_to_dict(existing),
                    )
                return _chk_row_to_dict(existing, deduplicated=True)

        seq = _next_seq(conn, "observer_checkpoints")
        chk_id = f"ochk-{uuid.uuid4().hex[:14]}"
        ledger_payload = {
            **payload_for_hash,
            "id": chk_id,
            "seq": seq,
            "source_key": eff_source_key,
            "client_event_id": eff_client_id,
            "recorded_at_utc": recorded_at_utc,
            "payload_sha256": payload_sha256,
        }
        ledger_hash = _append_observer_ledger(
            "observer_checkpoints", "checkpoint_recorded", chk_id, seq, payload_sha256, ledger_payload
        )
        conn.execute(
            """INSERT INTO observer_checkpoints (
                 id, seq, checkpoint_group_id, checkpoint_kind, source_key, client_event_id,
                 payload_sha256, device_id, device_epoch_id, hardware_serial_sha256, endpoint_sha256,
                 platform, target_kind, target_identifier, field, value, status, collection_method,
                 is_os_derived, observed_at_utc, observed_tz_offset, recorded_at_utc,
                 scenario_run_id, run_id, node_id, detail_code, error_summary, ledger_hash
               ) VALUES (
                 ?, ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?, ?,
                 ?, ?, ?, ?,
                 ?, ?, ?, ?, ?, ?
               )""",
            (
                chk_id, seq, grp_id, kind, eff_source_key, eff_client_id,
                payload_sha256, dev_id, eff_epoch, hw_sha, ep_sha,
                eff_plat, tgt_kind, eff_target_id, fld, eff_value, st, eff_method,
                1 if eff_is_os_derived else 0, obs_iso, obs_tz, recorded_at_utc,
                eff_srun, eff_run, eff_node, eff_detail_code, eff_err, ledger_hash,
            ),
        )
        row = conn.execute("SELECT * FROM observer_checkpoints WHERE id = ?", (chk_id,)).fetchone()
        return _chk_row_to_dict(row, deduplicated=False)


def list_checkpoints(
    db: sqlite3.Connection | None = None,
    *,
    device_id: str | None = None,
    epoch_id: str | None = None,
    scenario_run_id: str | None = None,
    checkpoint_group_id: str | None = None,
    target_identifier: str | None = None,
    status: str | None = None,
    limit: int = 500,
) -> list[dict[str, Any]]:
    """List observer version checkpoints ordered by ``observed_at_utc ASC, rowid ASC``."""
    clauses: list[str] = []
    params: list[Any] = []
    if device_id is not None:
        clauses.append("device_id = ?")
        params.append(device_id)
    if epoch_id is not None:
        clauses.append("device_epoch_id = ?")
        params.append(epoch_id)
    if scenario_run_id is not None:
        clauses.append("scenario_run_id = ?")
        params.append(scenario_run_id)
    if checkpoint_group_id is not None:
        clauses.append("checkpoint_group_id = ?")
        params.append(checkpoint_group_id)
    if target_identifier is not None:
        clauses.append("target_identifier = ?")
        params.append(target_identifier)
    if status is not None:
        clauses.append("status = ?")
        params.append(status)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = ""
    if limit is not None and int(limit) > 0:
        limit_sql = "LIMIT ?"
        params.append(int(limit))
    sql = f"SELECT * FROM observer_checkpoints {where_sql} ORDER BY observed_at_utc ASC, rowid ASC {limit_sql}"
    with _db_ctx(db, write=False) as conn:
        if not _table_exists(conn, "observer_checkpoints"):
            return []
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_chk_row_to_dict(row) for row in rows]


def record_review(
    body: dict[str, Any],
    *,
    source_key: str = "",
    caller_kind: str = "practitioner",
    db: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Append a practitioner review disposition (refuses non-practitioner callers)."""
    if str(caller_kind or "").strip().lower() != "practitioner":
        raise PermissionError(
            f"Observer reviews require caller_kind='practitioner'; refused caller_kind={caller_kind!r}."
        )
    if not isinstance(body, dict):
        raise ValueError("Review body must be a mapping.")
    target_kind = _validate_enum(body.get("target_kind"), REVIEW_TARGET_KINDS, "target_kind")
    target_id = str(body.get("target_id") or "").strip()
    if not target_id:
        raise ValueError("target_id is required for an observer review.")
    disposition = _validate_enum(body.get("disposition"), REVIEW_DISPOSITIONS, "disposition")
    eff_source_key = str(source_key or body.get("source_key") or "").strip()
    reviewer = str(body.get("reviewer") or "practitioner").strip()[:120] or "practitioner"
    raw_affected = body.get("affected_action_ids")
    if raw_affected is None:
        affected_action_ids: list[str] = []
    elif isinstance(raw_affected, list):
        affected_action_ids = [str(x).strip() for x in raw_affected if str(x).strip()]
    else:
        raise ValueError("affected_action_ids must be a list of strings.")

    if "reviewed_at_utc" in body and body["reviewed_at_utc"]:
        rev_iso, _off, _us, _aw = _parse_strict_iso(body["reviewed_at_utc"], "reviewed_at_utc")
    else:
        rev_iso = _utc_now_iso()

    with _LEDGER_LOCK, _db_ctx(db, write=True) as conn:
        ensure_schema(conn)
        dev_id = str(body.get("device_id") or "").strip()
        dev_epoch = str(body.get("device_epoch_id") or "").strip()
        srun_id = str(body.get("scenario_run_id") or "").strip()
        target_rev_id = str(body.get("target_revision_id") or "").strip()
        snap_in = body.get("original_snapshot")
        if snap_in is not None and not isinstance(snap_in, dict):
            raise ValueError("original_snapshot must be a mapping.")

        if target_kind == "observation" and (snap_in is None or not dev_id or not target_rev_id):
            obs_row = None
            try:
                hist = _resolve_root_rows(conn, target_id)
                obs_row = hist[-1]
                if target_id != str(obs_row["root_observation_id"]):
                    for r in hist:
                        if r["id"] == target_id:
                            obs_row = r
                            break
            except LookupError:
                obs_row = None
            if obs_row is not None:
                obs_dict = _obs_row_to_dict(obs_row)
                if not dev_id:
                    dev_id = obs_dict["device_id"]
                if not dev_epoch:
                    dev_epoch = obs_dict["device_epoch_id"]
                if not srun_id:
                    srun_id = obs_dict["scenario_run_id"]
                if not target_rev_id:
                    target_rev_id = obs_dict["id"]
                if snap_in is None:
                    snap_in = obs_dict

        dev_ctx = _lookup_device_context(conn, dev_id) if dev_id else {"device_epoch_id": "", "raw_serial": ""}
        raw_serials = _all_registered_raw_serials(conn)
        if dev_id and not dev_epoch:
            dev_epoch = dev_ctx["device_epoch_id"]

        rationale = _scrub_text(body.get("rationale") or "", raw_serials=raw_serials)
        original_snapshot = _scrub_json_obj(snap_in or {}, raw_serials=raw_serials)

        supersedes_id = str(body.get("supersedes_review_id") or "").strip()
        prior_rows = conn.execute(
            "SELECT * FROM observer_reviews WHERE target_kind = ? AND target_id = ? "
            "ORDER BY revision_n ASC, seq ASC, id ASC",
            (target_kind, target_id),
        ).fetchall()
        if supersedes_id:
            sup_row = conn.execute(
                "SELECT * FROM observer_reviews WHERE id = ?",
                (supersedes_id,),
            ).fetchone()
            if not sup_row:
                raise LookupError(f"Prior review not found: {supersedes_id}")
            if str(sup_row["target_kind"]) != target_kind or str(sup_row["target_id"]) != target_id:
                raise ValueError(
                    f"Prior review '{supersedes_id}' targets {sup_row['target_kind']}:{sup_row['target_id']}, "
                    f"not {target_kind}:{target_id}."
                )
            rev_n = int(sup_row["revision_n"]) + 1
        elif prior_rows:
            supersedes_id = str(prior_rows[-1]["id"])
            rev_n = int(prior_rows[-1]["revision_n"]) + 1
        else:
            rev_n = 1

        payload_for_hash = {
            "target_kind": target_kind,
            "target_id": target_id,
            "target_revision_id": target_rev_id,
            "device_id": dev_id,
            "device_epoch_id": dev_epoch,
            "scenario_run_id": srun_id,
            "supersedes_review_id": supersedes_id,
            "reviewer": reviewer,
            "disposition": disposition,
            "affected_action_ids": affected_action_ids,
            "rationale": rationale,
            "original_snapshot": original_snapshot,
        }
        payload_sha256 = _sha256_canonical(payload_for_hash)

        if eff_source_key:
            existing = conn.execute(
                "SELECT * FROM observer_reviews WHERE source_key = ?",
                (eff_source_key,),
            ).fetchone()
            if existing:
                if existing["payload_sha256"] != payload_sha256:
                    raise wb.ConflictError(
                        f"Conflicting duplicate observer review for source_key '{eff_source_key}'.",
                        current=_rev_row_to_dict(existing),
                    )
                return _rev_row_to_dict(existing, deduplicated=True)

        seq = _next_seq(conn, "observer_reviews")
        rev_id = f"orev-{uuid.uuid4().hex[:14]}"
        ledger_payload = {
            **payload_for_hash,
            "id": rev_id,
            "seq": seq,
            "revision_n": rev_n,
            "source_key": eff_source_key,
            "reviewed_at_utc": rev_iso,
            "payload_sha256": payload_sha256,
        }
        ledger_hash = _append_observer_ledger(
            "observer_reviews", "review_recorded", rev_id, seq, payload_sha256, ledger_payload
        )
        conn.execute(
            """INSERT INTO observer_reviews (
                 id, seq, target_kind, target_id, target_revision_id,
                 device_id, device_epoch_id, scenario_run_id,
                 supersedes_review_id, revision_n, source_key, payload_sha256,
                 reviewer, reviewed_at_utc, disposition, affected_action_ids_json,
                 rationale, original_snapshot_json, ledger_hash
               ) VALUES (
                 ?, ?, ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?, ?,
                 ?, ?, ?, ?,
                 ?, ?, ?
               )""",
            (
                rev_id, seq, target_kind, target_id, target_rev_id,
                dev_id, dev_epoch, srun_id,
                supersedes_id, rev_n, eff_source_key, payload_sha256,
                reviewer, rev_iso, disposition,
                json.dumps(affected_action_ids, ensure_ascii=False),
                rationale,
                json.dumps(original_snapshot, ensure_ascii=False, sort_keys=True),
                ledger_hash,
            ),
        )
        row = conn.execute("SELECT * FROM observer_reviews WHERE id = ?", (rev_id,)).fetchone()
        return _rev_row_to_dict(row, deduplicated=False)


def list_reviews(
    *,
    device_id: str | None = None,
    epoch_id: str | None = None,
    scenario_run_id: str | None = None,
    target_id: str | None = None,
    db: sqlite3.Connection | None = None,
) -> list[dict[str, Any]]:
    """List append-only practitioner reviews ordered chronologically."""
    clauses: list[str] = []
    params: list[Any] = []
    if device_id is not None:
        clauses.append("device_id = ?")
        params.append(device_id)
    if epoch_id is not None:
        clauses.append("device_epoch_id = ?")
        params.append(epoch_id)
    if scenario_run_id is not None:
        clauses.append("scenario_run_id = ?")
        params.append(scenario_run_id)
    if target_id is not None:
        clauses.append("target_id = ?")
        params.append(target_id)
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM observer_reviews {where_sql} ORDER BY reviewed_at_utc ASC, seq ASC, id ASC"
    with _db_ctx(db, write=False) as conn:
        if not _table_exists(conn, "observer_reviews"):
            return []
        rows = conn.execute(sql, tuple(params)).fetchall()
    return [_rev_row_to_dict(row) for row in rows]


def get_checkpoint_collection_setting(db: sqlite3.Connection | None = None) -> tuple[bool, str]:
    """Return ``(enabled, source)`` with ``PUMA_OBSERVER_CHECKPOINTS`` env override taking priority."""
    env_raw = os.environ.get("PUMA_OBSERVER_CHECKPOINTS", "").strip()
    if env_raw == "0":
        return False, "env"
    if env_raw == "1":
        return True, "env"
    with _db_ctx(db, write=False) as conn:
        if not _table_exists(conn, "observer_settings"):
            return False, "default"
        row = conn.execute(
            "SELECT value_json FROM observer_settings WHERE key = ?",
            (SETTINGS_CHECKPOINTS_KEY,),
        ).fetchone()
    if not row:
        return False, "default"
    try:
        parsed = json.loads(str(row["value_json"]))
    except (TypeError, ValueError):
        return False, "default"
    return bool(parsed), "setting"


def is_checkpoint_collection_enabled(db: sqlite3.Connection | None = None) -> bool:
    return get_checkpoint_collection_setting(db=db)[0]


def set_checkpoint_collection_enabled(
    enabled: bool,
    *,
    updated_by: str = "practitioner",
    db: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Persist checkpoint collection preference in ``observer_settings``."""
    ts = _utc_now_iso()
    actor = str(updated_by or "practitioner").strip() or "practitioner"
    persisted = bool(enabled)
    with _db_ctx(db, write=True) as conn:
        ensure_schema(conn)
        conn.execute(
            """INSERT INTO observer_settings(key, value_json, updated_at_utc, updated_by)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(key) DO UPDATE SET
                 value_json = excluded.value_json,
                 updated_at_utc = excluded.updated_at_utc,
                 updated_by = excluded.updated_by""",
            (SETTINGS_CHECKPOINTS_KEY, json.dumps(persisted), ts, actor),
        )
        effective, source = get_checkpoint_collection_setting(db=conn)
    return {
        "enabled": effective,
        "source": source,
        "persisted_enabled": persisted,
        "updated_at_utc": ts,
        "updated_by": actor,
    }


def _dedupe_ids(items: Iterable[Any]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for item in items or ():
        if isinstance(item, dict):
            raw = item.get("id") or item.get("item_id") or item.get("observation_id") or ""
        else:
            raw = item
        val = str(raw or "").strip()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def evaluate_population_comparison(
    selected_confirmed_ids: Iterable[str],
    recovered_ids: Iterable[str],
    environmental_items: Iterable[Any] = (),
) -> dict[str, Any]:
    """Pure fixed-population comparison keeping environmental items out of denominator/numerator."""
    selected = _dedupe_ids(selected_confirmed_ids)
    recovered = _dedupe_ids(recovered_ids)
    env_ids = set(_dedupe_ids(environmental_items))
    selected_set = set(selected)
    recovered_set = set(recovered)

    matched_ids = [item_id for item_id in selected if item_id in recovered_set]
    missing_ids = [item_id for item_id in selected if item_id not in recovered_set]
    extra_recovered = [item_id for item_id in recovered if item_id not in selected_set]
    environmental_recovered_ids = [item_id for item_id in extra_recovered if item_id in env_ids]
    unresolved_recovered_ids = [item_id for item_id in extra_recovered if item_id not in env_ids]
    selected_total = len(selected)
    matched_count = len(matched_ids)
    return {
        "selected_total": selected_total,
        "matched_count": matched_count,
        "matched_ids": matched_ids,
        "missing_ids": missing_ids,
        "recovered_total": len(recovered),
        "environmental_recovered_ids": environmental_recovered_ids,
        "unresolved_recovered_ids": unresolved_recovered_ids,
        "score_label": f"{matched_count}/{selected_total}",
        "complete_claim_allowed": (len(missing_ids) == 0 and len(unresolved_recovered_ids) == 0),
    }


def verify_observer_ledger(db: sqlite3.Connection | None = None) -> dict[str, Any]:
    """Verify ``DATA/observer/ledger.jsonl`` hash chain AND cross-check every SQLite row."""
    ldir = _ledger_dir()
    ledger_path = ldir / "ledger.jsonl"
    manifest_path = ldir / "ledger_manifest.json"
    checked_rows: dict[str, int] = {tbl: 0 for tbl in _LEDGER_TABLES}
    sqlite_rows: dict[str, list[sqlite3.Row]] = {}
    total_sqlite_rows = 0

    with _db_ctx(db, write=False) as conn:
        for tbl in _LEDGER_TABLES:
            if _table_exists(conn, tbl):
                rows = conn.execute(f"SELECT * FROM {tbl} ORDER BY seq ASC").fetchall()
            else:
                rows = []
            sqlite_rows[tbl] = rows
            checked_rows[tbl] = len(rows)
            total_sqlite_rows += len(rows)

    if not ledger_path.is_file() and total_sqlite_rows == 0:
        return {
            "present": False,
            "valid": True,
            "entry_count": 0,
            "head_sha256": "",
            "checked_rows": checked_rows,
            "errors": [],
        }

    errors: list[str] = []
    if not ledger_path.is_file():
        return {
            "present": False,
            "valid": False,
            "entry_count": 0,
            "head_sha256": "",
            "checked_rows": checked_rows,
            "errors": [
                f"Observer ledger.jsonl is missing while {total_sqlite_rows} SQLite observer row(s) exist."
            ],
        }

    chain_res = verify_ledger(ldir, check_manifest=manifest_path.is_file())
    errors.extend(chain_res.get("errors") or [])
    if not manifest_path.is_file():
        errors.append("ledger_manifest.json is missing for observer ledger.")

    entries_by_hash: dict[str, dict[str, Any]] = {}
    for line_no, raw_line in enumerate(ledger_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not raw_line.strip():
            continue
        try:
            row = json.loads(raw_line)
        except ValueError:
            continue
        eh = str(row.get("entry_sha256") or "")
        if eh:
            entries_by_hash[eh] = row

    seen_hashes: set[str] = set()
    for tbl in _LEDGER_TABLES:
        for db_row in sqlite_rows[tbl]:
            rid = str(db_row["id"])
            lh = str(db_row["ledger_hash"] or "")
            psha = str(db_row["payload_sha256"] or "")
            if not lh:
                errors.append(f"{tbl} row '{rid}' is missing ledger_hash.")
                continue
            led_row = entries_by_hash.get(lh)
            if led_row is None:
                errors.append(f"{tbl} row '{rid}' references unknown ledger_hash '{lh[:12]}...'.")
                continue
            seen_hashes.add(lh)
            if str(led_row.get("table") or "") != tbl:
                errors.append(f"{tbl} row '{rid}' ledger entry table mismatch ({led_row.get('table')!r}).")
            if str(led_row.get("record_id") or "") != rid:
                errors.append(f"{tbl} row '{rid}' ledger entry record_id mismatch ({led_row.get('record_id')!r}).")
            if str(led_row.get("payload_sha256") or "") != psha:
                errors.append(f"{tbl} row '{rid}' payload_sha256 does not match ledger entry.")
            if int(led_row.get("table_seq") or 0) != int(db_row["seq"]):
                errors.append(f"{tbl} row '{rid}' seq mismatch against ledger entry.")
            # Recompute canonical payload digest directly from SQLite row columns (detects DB tampering).
            if tbl == "observer_observations":
                recomp = _sha256_canonical(_observation_payload_for_hash({
                    "category": str(db_row["category"]),
                    "event_source": str(db_row["event_source"]),
                    "recorder_type": str(db_row["recorder_type"]),
                    "recorder_name": str(db_row["recorder_name"]),
                    "review_state": str(db_row["review_state"]),
                    "device_id": str(db_row["device_id"]),
                    "device_epoch_id": str(db_row["device_epoch_id"]),
                    "device_label": str(db_row["device_label"]),
                    "device_platform": str(db_row["device_platform"]),
                    "scenario_run_id": str(db_row["scenario_run_id"]),
                    "run_id": str(db_row["run_id"]),
                    "node_id": str(db_row["node_id"]),
                    "session_id": str(db_row["session_id"]),
                    "observed_at_utc": str(db_row["observed_at_utc"]),
                    "observed_tz_offset": str(db_row["observed_tz_offset"]),
                    "occurred_start_utc": str(db_row["occurred_start_utc"]),
                    "occurred_end_utc": str(db_row["occurred_end_utc"]),
                    "occurred_tz_offset": str(db_row["occurred_tz_offset"]),
                    "time_basis": str(db_row["time_basis"]),
                    "description": str(db_row["description"]),
                    "details": _safe_json_loads(db_row["details_json"], {}),
                    "evidence_refs": _safe_json_loads(db_row["evidence_refs_json"], []),
                    "amendment_reason": str(db_row["amendment_reason"]),
                    "retracted": bool(db_row["retracted"]),
                    "retraction_reason": str(db_row["retraction_reason"]),
                }))
            elif tbl == "observer_checkpoints":
                recomp = _sha256_canonical({
                    "checkpoint_group_id": str(db_row["checkpoint_group_id"]),
                    "checkpoint_kind": str(db_row["checkpoint_kind"]),
                    "device_id": str(db_row["device_id"]),
                    "device_epoch_id": str(db_row["device_epoch_id"]),
                    "hardware_serial_sha256": str(db_row["hardware_serial_sha256"]),
                    "endpoint_sha256": str(db_row["endpoint_sha256"]),
                    "platform": str(db_row["platform"]),
                    "target_kind": str(db_row["target_kind"]),
                    "target_identifier": str(db_row["target_identifier"]),
                    "field": str(db_row["field"]),
                    "value": str(db_row["value"]),
                    "status": str(db_row["status"]),
                    "collection_method": str(db_row["collection_method"]),
                    "is_os_derived": bool(db_row["is_os_derived"]),
                    "observed_at_utc": str(db_row["observed_at_utc"]),
                    "observed_tz_offset": str(db_row["observed_tz_offset"]),
                    "scenario_run_id": str(db_row["scenario_run_id"]),
                    "run_id": str(db_row["run_id"]),
                    "node_id": str(db_row["node_id"]),
                    "detail_code": str(db_row["detail_code"]),
                    "error_summary": str(db_row["error_summary"]),
                })
            else:
                recomp = _sha256_canonical({
                    "target_kind": str(db_row["target_kind"]),
                    "target_id": str(db_row["target_id"]),
                    "target_revision_id": str(db_row["target_revision_id"]),
                    "device_id": str(db_row["device_id"]),
                    "device_epoch_id": str(db_row["device_epoch_id"]),
                    "scenario_run_id": str(db_row["scenario_run_id"]),
                    "supersedes_review_id": str(db_row["supersedes_review_id"]),
                    "reviewer": str(db_row["reviewer"]),
                    "disposition": str(db_row["disposition"]),
                    "affected_action_ids": _safe_json_loads(db_row["affected_action_ids_json"], []),
                    "rationale": str(db_row["rationale"]),
                    "original_snapshot": _safe_json_loads(db_row["original_snapshot_json"], {}),
                })
            if recomp != psha:
                errors.append(
                    f"{tbl} row '{rid}' SQLite column digest mismatch against stored payload_sha256."
                )

    for eh, led_row in entries_by_hash.items():
        tbl = str(led_row.get("table") or "")
        if tbl in _LEDGER_TABLES and eh not in seen_hashes:
            errors.append(
                f"Ledger entry for {tbl} record '{led_row.get('record_id')}' is missing from SQLite."
            )

    return {
        "present": True,
        "valid": len(errors) == 0,
        "entry_count": int(chain_res.get("entry_count") or 0),
        "head_sha256": str(chain_res.get("head_sha256") or ""),
        "checked_rows": checked_rows,
        "errors": errors,
        "integrity_guarantee": chain_res.get("integrity_guarantee", ""),
    }
