"""Append-only Run Journal for PUMA Canvas.

Every automated action, manual activity annotation, lifecycle event, and
practitioner outcome/amendment is recorded automatically into SQLite and
chained in an append-only SHA-256 ledger under DATA/journal/.
Original rows are never overwritten or deleted (enforced by SQLite triggers);
amendments, outcome reviews, session bindings, and retractions append linked
revision rows via ``amends_entry_id`` / ``supersedes_entry_id``.
"""

from __future__ import annotations

import base64
import hashlib
import heapq
import json
import logging
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import threading
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import journal_query
import workbench as wb
from execution_ledger import AppendOnlyLedger

_LOG = logging.getLogger(__name__)
_LEDGER_LOCK = threading.Lock()
_SCHEMA_CACHE_LOCK = threading.Lock()
_SCHEMA_READY: dict[tuple[str, int, int], bool] = {}


class ConflictError(Exception):
    """Raised when optimistic concurrency or duplicate constraints reject a journal write."""

    def __init__(self, message: str, current: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.current = current


class ScreenshotCaptureError(Exception):
    """Raised when capturing a live phone screenshot fails with an HTTP-mappable status."""

    def __init__(self, message: str, status_code: int = 503) -> None:
        super().__init__(message)
        self.status_code = int(status_code)


VALID_ENTRY_KINDS = frozenset({"automated_action", "manual_activity", "lifecycle_event", "amendment"})
VALID_DIRECTIONS = frozenset({"outbound", "inbound", "bidirectional", "local", "system"})
VALID_PRACTITIONER_OUTCOMES = frozenset({"confirmed", "partial", "failed", "unable_to_confirm", "unreviewed"})
VALID_ORIGIN_CLASSES = frozenset({
    "automated_synthesis",
    "manual_observation",
    "system_audit",
    "imported_artifact",
})
VALID_TRUTH_DOMAINS = frozenset({
    "intended",
    "execution_reported",
    "observed",
    "reviewed",
})
VALID_DATASET_PURPOSES = frozenset({
    "actions_exploratory",
    "ground_truth_validation",
    "synthetic_demo",
    "rehearsal",
})

VALID_CONTENT_ORIGINS = frozenset({
    "generated",
    "user_supplied",
    "template_derived",
    "real_observed",
    "unknown",
})
VALID_EXECUTION_METHODS = frozenset({
    "puma_behavioural",
    "farm_provisioned",
    "manual_user",
    "assisted_hybrid",
    "service_api",
    "not_executed",
})
VALID_DEVICE_ENVIRONMENTS = frozenset({
    "physical",
    "virtual",
    "none",
    "unknown",
})
VALID_ACTIVITY_OUTCOMES = frozenset({
    "succeeded",
    "failed",
    "partial",
    "uncertain",
    "skipped",
    "not_attempted",
    "planned",
})
VALID_PRACTITIONER_VERDICTS = frozenset({
    "unreviewed",
    "confirmed",
    "discrepancy",
    "inconclusive",
    "not_applicable",
})
VALID_LIFECYCLE_EVENT_TYPES = frozenset({
    "snapshot_restored",
    "epoch_started",
    "clock_measured",
    "provisioning_started",
    "provisioning_verified",
    "provisioning_removed",
    "run_started",
    "run_interrupted",
    "run_completed",
    "manual_checkpoint",
    "manual_intervention",
    "other",
})

_VIRTUAL_SERIAL_RE = re.compile(r"^(?:emulator-\d+|avd[:_-]|virtual[:_-])", re.I)
_VIRTUAL_MODEL_TOKENS = ("sdk_gphone", "android sdk built for", "emulator", "generic_x86", "ranchu", "goldfish")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")

RELATION_TYPES = (
    "reply_to",
    "reacts_to",
    "edits",
    "deletes",
    "unsends",
    "forwards",
    "caused_by",
    "precedes",
    "corroborates",
    "deviates_from",
    "part_of",
)
CAUSAL_FORWARD_RELATIONS = frozenset({"precedes"})
CAUSAL_REVERSE_RELATIONS = frozenset({
    "caused_by", "reply_to", "reacts_to", "edits", "deletes", "unsends", "forwards",
})

_ALLOWED_SNIPPET_SUFFIXES = frozenset({".log", ".txt", ".xml", ".json", ".jsonl", ".csv", ".gtl"})
_IMAGE_MIME_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

_CANONICAL_APP_ID_MAP: dict[str, str] = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "android settings": "settings",
    "settings": "settings",
    "whatsapp": "whatsapp",
    "discord": "discord",
    "firefox": "firefox",
    "mozilla firefox": "firefox",
    "gmail": "gmail",
    "google maps": "google_maps",
    "maps": "google_maps",
    "files": "files",
    "google files": "files",
    "files by google": "files",
    "telegram": "telegram",
    "signal": "signal",
    "messages": "messages",
    "sms": "messages",
    "messages/sms": "messages",
    "messages / sms": "messages",
    "google messages": "messages",
    "phone": "phone",
    "dialer": "phone",
    "contacts": "contacts",
    "calendar": "calendar",
    "google calendar": "calendar",
    "camera": "camera",
    "photos": "photos",
    "google photos": "photos",
    "notes": "notes",
    "google keep": "notes",
    "keep notes": "notes",
    "clock": "clock",
    "youtube": "youtube",
}

_V13_JOURNAL_COLUMNS: tuple[tuple[str, str], ...] = (
    ("root_entry_id", "TEXT NOT NULL DEFAULT ''"),
    ("supersedes_entry_id", "TEXT NOT NULL DEFAULT ''"),
    ("revision_n", "INTEGER NOT NULL DEFAULT 1"),
    ("truth_domain", "TEXT NOT NULL DEFAULT 'execution_reported'"),
    ("origin_class", "TEXT NOT NULL DEFAULT 'automated_synthesis'"),
    ("expected_artifact", "TEXT NOT NULL DEFAULT ''"),
    ("media_descriptor", "TEXT NOT NULL DEFAULT ''"),
    ("relations_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("retracted", "INTEGER NOT NULL DEFAULT 0"),
    ("retraction_reason", "TEXT NOT NULL DEFAULT ''"),
)

# Additive v14 distributed execution attribution & timing columns (non-destructive, append-only safe).
_V14_DISTRIBUTED_COLUMNS: tuple[tuple[str, str], ...] = (
    ("execution_host_id", "TEXT NOT NULL DEFAULT ''"),
    ("device_platform", "TEXT NOT NULL DEFAULT ''"),
    ("correlation_id", "TEXT NOT NULL DEFAULT ''"),
    ("source_occurred_at", "TEXT NOT NULL DEFAULT ''"),
    ("controller_received_at", "TEXT NOT NULL DEFAULT ''"),
    ("source_monotonic_seq", "INTEGER"),
    ("clock_offset_ms", "INTEGER"),
    ("clock_uncertainty_ms", "INTEGER"),
    ("payload_sha256", "TEXT NOT NULL DEFAULT ''"),
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS journal_entries (
  id TEXT PRIMARY KEY,
  seq INTEGER NOT NULL,
  entry_kind TEXT NOT NULL,
  device_id TEXT NOT NULL DEFAULT '',
  device_label TEXT NOT NULL DEFAULT '',
  device_epoch_id TEXT NOT NULL DEFAULT '',
  scenario_id TEXT NOT NULL DEFAULT '',
  scenario_name TEXT NOT NULL DEFAULT '',
  scenario_revision INTEGER NOT NULL DEFAULT 0,
  scenario_run_id TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  attempt_index INTEGER NOT NULL DEFAULT 1,
  session_id TEXT NOT NULL DEFAULT '',
  session_name TEXT NOT NULL DEFAULT '',
  app_id TEXT NOT NULL DEFAULT '',
  app_name TEXT NOT NULL DEFAULT '',
  app_package TEXT NOT NULL DEFAULT '',
  app_version TEXT NOT NULL DEFAULT '',
  action_id TEXT NOT NULL DEFAULT '',
  action_label TEXT NOT NULL DEFAULT '',
  intended_activity TEXT NOT NULL DEFAULT '',
  parameters_json TEXT NOT NULL DEFAULT '{}',
  data_direction TEXT NOT NULL DEFAULT 'local',
  counterparty_device_id TEXT NOT NULL DEFAULT '',
  counterparty_device_label TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT '',
  finished_at TEXT NOT NULL DEFAULT '',
  duration_ms INTEGER NOT NULL DEFAULT 0,
  run_outcome TEXT NOT NULL DEFAULT '',
  exit_code INTEGER,
  practitioner_outcome TEXT NOT NULL DEFAULT 'unreviewed',
  practitioner_note TEXT NOT NULL DEFAULT '',
  practitioner_reviewed_at TEXT NOT NULL DEFAULT '',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  amends_entry_id TEXT NOT NULL DEFAULT '',
  amendment_reason TEXT NOT NULL DEFAULT '',
  source_key TEXT NOT NULL DEFAULT '',
  recorded_at TEXT NOT NULL,
  ledger_hash TEXT NOT NULL DEFAULT '',
  root_entry_id TEXT NOT NULL DEFAULT '',
  supersedes_entry_id TEXT NOT NULL DEFAULT '',
  revision_n INTEGER NOT NULL DEFAULT 1,
  truth_domain TEXT NOT NULL DEFAULT 'execution_reported',
  origin_class TEXT NOT NULL DEFAULT 'automated_synthesis',
  expected_artifact TEXT NOT NULL DEFAULT '',
  media_descriptor TEXT NOT NULL DEFAULT '',
  relations_json TEXT NOT NULL DEFAULT '[]',
  retracted INTEGER NOT NULL DEFAULT 0,
  retraction_reason TEXT NOT NULL DEFAULT '',
  execution_host_id TEXT NOT NULL DEFAULT '',
  device_platform TEXT NOT NULL DEFAULT '',
  correlation_id TEXT NOT NULL DEFAULT '',
  source_occurred_at TEXT NOT NULL DEFAULT '',
  controller_received_at TEXT NOT NULL DEFAULT '',
  source_monotonic_seq INTEGER,
  clock_offset_ms INTEGER,
  clock_uncertainty_ms INTEGER,
  payload_sha256 TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_journal_entries_started ON journal_entries(started_at, seq);
CREATE INDEX IF NOT EXISTS idx_journal_entries_device ON journal_entries(device_id, started_at);
CREATE INDEX IF NOT EXISTS idx_journal_entries_srun ON journal_entries(scenario_run_id);
CREATE INDEX IF NOT EXISTS idx_journal_entries_session ON journal_entries(session_id);
CREATE INDEX IF NOT EXISTS idx_journal_entries_amends ON journal_entries(amends_entry_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_journal_entries_source_key
  ON journal_entries(source_key) WHERE source_key != '';
CREATE TABLE IF NOT EXISTS journal_entry_time_index (
  entry_id TEXT PRIMARY KEY,
  occurred_at_us INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_journal_time_us ON journal_entry_time_index(occurred_at_us);
CREATE TABLE IF NOT EXISTS journal_relationships (
  id TEXT PRIMARY KEY,
  from_entry_id TEXT NOT NULL,
  to_entry_id TEXT NOT NULL,
  relation_type TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT 'practitioner',
  created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_journal_rel_unique
  ON journal_relationships(from_entry_id, to_entry_id, relation_type);
CREATE TABLE IF NOT EXISTS journal_workspace_state (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  record_scope TEXT NOT NULL DEFAULT 'effective_only',
  where_clause TEXT NOT NULL DEFAULT '',
  sort_spec_json TEXT NOT NULL DEFAULT '[{"col":"started_at","dir":"desc"}]',
  hidden_columns_json TEXT NOT NULL DEFAULT '[]',
  column_order_json TEXT NOT NULL DEFAULT '[]',
  density TEXT NOT NULL DEFAULT 'clean',
  theme TEXT NOT NULL DEFAULT 'auto',
  hover_preview INTEGER NOT NULL DEFAULT 1,
  show_system_audit INTEGER NOT NULL DEFAULT 0,
  sort_mode TEXT NOT NULL DEFAULT 'physical',
  inspector_open INTEGER NOT NULL DEFAULT 0,
  inspector_tab TEXT NOT NULL DEFAULT 'record',
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal_saved_filters (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  record_scope TEXT NOT NULL DEFAULT 'effective_only',
  where_clause TEXT NOT NULL DEFAULT '',
  sort_spec_json TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS journal_query_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  where_clause TEXT NOT NULL DEFAULT '',
  summary_label TEXT NOT NULL DEFAULT '',
  state_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS environment_lifecycle_events (
  event_id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL DEFAULT '',
  device_id TEXT NOT NULL DEFAULT '',
  device_serial TEXT NOT NULL DEFAULT '',
  device_environment TEXT NOT NULL DEFAULT 'unknown',
  event_type TEXT NOT NULL,
  previous_epoch_id TEXT NOT NULL DEFAULT '',
  environment_epoch_id TEXT NOT NULL DEFAULT '',
  clock_offset_ms INTEGER,
  device_time_utc TEXT NOT NULL DEFAULT '',
  host_time_utc TEXT NOT NULL DEFAULT '',
  snapshot_name TEXT NOT NULL DEFAULT '',
  details_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_env_lifecycle_run ON environment_lifecycle_events(run_id, created_at);
CREATE INDEX IF NOT EXISTS idx_env_lifecycle_device ON environment_lifecycle_events(device_id, created_at);
CREATE INDEX IF NOT EXISTS idx_env_lifecycle_epoch ON environment_lifecycle_events(environment_epoch_id);
CREATE TABLE IF NOT EXISTS run_expected_outcomes (
  run_id TEXT PRIMARY KEY,
  scenario_id TEXT NOT NULL DEFAULT '',
  manifest_sha256 TEXT NOT NULL,
  expected_outcomes_path TEXT NOT NULL DEFAULT '',
  expected_outcomes_json TEXT NOT NULL DEFAULT '{}',
  negative_space_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
"""

_OUTBOUND_TOKENS = (
    "send", "call", "dial", "share", "post", "upload", "forward", "reply",
    "sms", "mms", "email", "mail", "comment", "tweet", "invite", "transfer",
)
_INBOUND_TOKENS = ("receive", "incoming", "download", "fetch", "accept", "answer", "read_incoming", "check_inbox")
_BIDIR_TOKENS = ("chat", "thread", "conversation", "sync", "exchange", "reciprocal", "call_pair", "two_way")
_SYSTEM_TOKENS = ("device_reset", "epoch", "wipe", "undeploy", "quarantine", "hold", "system", "discovery")


def _reset_schema_cache() -> None:
    """Clear the process-local ensure_schema memoisation cache."""
    with _SCHEMA_CACHE_LOCK:
        _SCHEMA_READY.clear()


def _schema_cache_key(db: sqlite3.Connection) -> tuple[str, int, int] | None:
    """Return a filesystem-identity cache key for the main SQLite database, or None if uncacheable."""
    try:
        db_rows = db.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None
    db_file = ""
    for row in db_rows:
        if row[1] == "main":
            db_file = str(row[2] or "").strip()
            break
    if not db_file:
        return None
    try:
        st = os.stat(db_file)
    except OSError:
        return None
    if not st.st_ino:
        return None
    return (os.path.normcase(os.path.abspath(db_file)), int(st.st_ino), int(st.st_ctime_ns))


def ensure_schema(db: sqlite3.Connection) -> None:
    """Idempotently ensure v13 journal tables, columns, backfill, and append-only triggers."""
    cache_key = _schema_cache_key(db)
    if cache_key is not None:
        with _SCHEMA_CACHE_LOCK:
            cached_sess = _SCHEMA_READY.get(cache_key)
        if cached_sess is not None:
            try:
                tbl_names = {
                    row[0]
                    for row in db.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
                        "('journal_entries', 'run_expected_outcomes', 'environment_lifecycle_events', 'canvas_recording_sessions')"
                    ).fetchall()
                }
                if {"journal_entries", "run_expected_outcomes", "environment_lifecycle_events"}.issubset(tbl_names):
                    if cached_sess or "canvas_recording_sessions" not in tbl_names:
                        ws_cols = {r[1] for r in db.execute("PRAGMA table_info(journal_workspace_state)").fetchall()}
                        if "column_order_json" in ws_cols:
                            je_cols = {r[1] for r in db.execute("PRAGMA table_info(journal_entries)").fetchall()}
                            req_je_cols = {name for name, _ in (*_V13_JOURNAL_COLUMNS, *_V14_DISTRIBUTED_COLUMNS)}
                            if req_je_cols.issubset(je_cols):
                                trg_names = {
                                    row[0]
                                    for row in db.execute(
                                        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name IN "
                                        "('trg_journal_entries_no_update', 'trg_journal_entries_no_delete', "
                                        "'trg_env_lifecycle_no_update', 'trg_env_lifecycle_no_delete')"
                                    ).fetchall()
                                }
                                if {
                                    "trg_journal_entries_no_update",
                                    "trg_journal_entries_no_delete",
                                    "trg_env_lifecycle_no_update",
                                    "trg_env_lifecycle_no_delete",
                                }.issubset(trg_names):
                                    return
            except sqlite3.Error:
                pass
            with _SCHEMA_CACHE_LOCK:
                _SCHEMA_READY.pop(cache_key, None)

    db.executescript(_SCHEMA_SQL)
    je_cols = {row[1] for row in db.execute("PRAGMA table_info(journal_entries)").fetchall()}
    for col_name, col_def in (*_V13_JOURNAL_COLUMNS, *_V14_DISTRIBUTED_COLUMNS):
        if col_name not in je_cols:
            db.execute(f"ALTER TABLE journal_entries ADD COLUMN {col_name} {col_def}")
    ws_cols = {row[1] for row in db.execute("PRAGMA table_info(journal_workspace_state)").fetchall()}
    if "column_order_json" not in ws_cols:
        db.execute("ALTER TABLE journal_workspace_state ADD COLUMN column_order_json TEXT NOT NULL DEFAULT '[]'")
    db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_root ON journal_entries(root_entry_id, revision_n)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_supersedes ON journal_entries(supersedes_entry_id)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_seq ON journal_entries(seq DESC)")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_supersedes_ne "
        "ON journal_entries(supersedes_entry_id) WHERE supersedes_entry_id != ''"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_amends_kind_seq "
        "ON journal_entries(amends_entry_id, seq, id) "
        "WHERE entry_kind = 'amendment' AND amends_entry_id != ''"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_dev_app_outcome "
        "ON journal_entries(device_id, app_name, practitioner_outcome)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_app_started ON journal_entries(app_name, started_at)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_outcome ON journal_entries(practitioner_outcome, run_outcome)")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_kind_retracted ON journal_entries(entry_kind, retracted)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_session_ret "
        "ON journal_entries(session_id, retracted, scenario_run_id) WHERE session_id != ''"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_counterparty "
        "ON journal_entries(counterparty_device_id) WHERE counterparty_device_id != ''"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_time_us_desc_entry "
        "ON journal_entry_time_index(occurred_at_us DESC, entry_id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_host "
        "ON journal_entries(execution_host_id, started_at)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_corr "
        "ON journal_entries(correlation_id) WHERE correlation_id != ''"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_journal_entries_host_seq "
        "ON journal_entries(execution_host_id, source_monotonic_seq) "
        "WHERE execution_host_id != '' AND source_monotonic_seq IS NOT NULL"
    )

    existing_triggers = {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'journal_entries'"
        ).fetchall()
    }
    if "trg_journal_entries_no_update" not in existing_triggers:
        # Backfill legacy v12 rows only before the append-only trigger is installed.
        db.execute(
            "UPDATE journal_entries "
            "SET root_entry_id = CASE WHEN amends_entry_id != '' THEN amends_entry_id ELSE id END "
            "WHERE root_entry_id = ''"
        )
        db.execute(
            "UPDATE journal_entries "
            "SET origin_class = CASE entry_kind "
            "WHEN 'manual_activity' THEN 'manual_observation' "
            "WHEN 'lifecycle_event' THEN 'system_audit' "
            "ELSE 'automated_synthesis' END "
            "WHERE origin_class = 'automated_synthesis' AND entry_kind IN ('manual_activity', 'lifecycle_event')"
        )
        db.execute(
            "UPDATE journal_entries "
            "SET truth_domain = CASE entry_kind "
            "WHEN 'manual_activity' THEN 'observed' "
            "WHEN 'amendment' THEN 'reviewed' "
            "ELSE 'execution_reported' END "
            "WHERE entry_kind IN ('manual_activity', 'amendment')"
        )
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_journal_entries_no_update
               BEFORE UPDATE ON journal_entries
               BEGIN
                 SELECT RAISE(ABORT, 'Journal entries are append-only; record a superseding revision instead.');
               END"""
        )
    if "trg_journal_entries_no_delete" not in existing_triggers:
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_journal_entries_no_delete
               BEFORE DELETE ON journal_entries
               BEGIN
                 SELECT RAISE(ABORT, 'Journal entries cannot be deleted; record a tombstone revision instead.');
               END"""
        )

    env_triggers = {
        row[0]
        for row in db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'environment_lifecycle_events'"
        ).fetchall()
    }
    if "trg_env_lifecycle_no_update" not in env_triggers:
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_env_lifecycle_no_update
               BEFORE UPDATE ON environment_lifecycle_events
               BEGIN
                 SELECT RAISE(ABORT, 'Environment lifecycle events are append-only.');
               END"""
        )
    if "trg_env_lifecycle_no_delete" not in env_triggers:
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_env_lifecycle_no_delete
               BEFORE DELETE ON environment_lifecycle_events
               BEGIN
                 SELECT RAISE(ABORT, 'Environment lifecycle events cannot be deleted.');
               END"""
        )

    has_sess = db.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'canvas_recording_sessions'"
    ).fetchone()
    if has_sess:
        sess_cols = {row[1] for row in db.execute("PRAGMA table_info(canvas_recording_sessions)").fetchall()}
        if "dataset_purpose" not in sess_cols:
            db.execute(
                "ALTER TABLE canvas_recording_sessions "
                "ADD COLUMN dataset_purpose TEXT NOT NULL DEFAULT 'actions_exploratory'"
            )
        if "environment_snapshot_json" not in sess_cols:
            db.execute(
                "ALTER TABLE canvas_recording_sessions "
                "ADD COLUMN environment_snapshot_json TEXT NOT NULL DEFAULT '{}'"
            )
    if cache_key is not None:
        with _SCHEMA_CACHE_LOCK:
            if len(_SCHEMA_READY) >= 256:
                _SCHEMA_READY.clear()
            _SCHEMA_READY[cache_key] = bool(has_sess)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _parse_iso(val: str) -> datetime | None:
    text = str(val or "").strip()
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


def compute_duration_ms(started_at: str, finished_at: str) -> int:
    start_dt = _parse_iso(started_at)
    end_dt = _parse_iso(finished_at)
    if not start_dt or not end_dt:
        return 0
    delta = (end_dt - start_dt).total_seconds() * 1000.0
    return max(0, int(round(delta)))


def infer_app_id(app_name: str, app_id: str = "") -> str:
    """Return explicit app_id if provided, otherwise infer a canonical ID from display name."""
    explicit = str(app_id or "").strip()
    if explicit:
        return explicit
    norm = " ".join(str(app_name or "").strip().lower().split())
    if not norm:
        return ""
    if norm in _CANONICAL_APP_ID_MAP:
        return _CANONICAL_APP_ID_MAP[norm]
    return ""


def _default_origin_class(entry_kind: str) -> str:
    if entry_kind == "manual_activity":
        return "manual_observation"
    if entry_kind == "lifecycle_event":
        return "system_audit"
    return "automated_synthesis"


def _default_truth_domain(entry_kind: str) -> str:
    if entry_kind == "manual_activity":
        return "observed"
    if entry_kind == "amendment":
        return "reviewed"
    return "execution_reported"


def _is_virtual_device_indicator(
    *,
    serial: str = "",
    device_id: str = "",
    transport: str = "",
    model: str = "",
    is_emulator: Any = None,
) -> bool:
    if is_emulator is True:
        return True
    s_clean = str(serial or "").strip()
    d_clean = str(device_id or "").strip()
    if s_clean and _VIRTUAL_SERIAL_RE.match(s_clean):
        return True
    if d_clean and _VIRTUAL_SERIAL_RE.match(d_clean):
        return True
    tr_low = str(transport or "").strip().lower()
    if tr_low in {"emulator", "avd", "virtual"}:
        return True
    mod_low = str(model or "").strip().lower()
    if mod_low and any(tok in mod_low for tok in _VIRTUAL_MODEL_TOKENS):
        return True
    return False


_PHYSICAL_TRANSPORT_TOKENS = frozenset({
    "usb",
    "usb adb",
    "wireless adb",
    "wi-fi",
    "wifi",
    "wireless",
    "physical",
    "hardware",
})


def _classify_origin_safe(
    serial: str = "",
    *,
    transport: str = "",
    props: dict[str, Any] | None = None,
    is_synthetic: bool = False,
) -> str:
    try:
        from farm_domain import classify_device_origin
        return classify_device_origin(
            serial,
            transport=transport,
            props=props,
            is_synthetic=is_synthetic,
        )
    except Exception:
        if is_synthetic:
            return "synthetic"
        if _is_virtual_device_indicator(serial=serial, transport=transport):
            return "virtual"
        return "physical"


def infer_device_environment(
    *,
    serial: str = "",
    device_snapshot: dict[str, Any] | None = None,
    parameters: dict[str, Any] | None = None,
    explicit: str = "",
    device_id: str = "",
    transport: str = "",
    model: str = "",
    is_emulator: Any = None,
    device_origin: str = "",
    origin_provenance: str = "",
    is_synthetic: Any = None,
) -> str:
    """Resolve ``device_environment`` without ever classifying ``emulator-*`` serials as physical."""
    snap = device_snapshot if isinstance(device_snapshot, dict) else {}
    params = parameters if isinstance(parameters, dict) else {}

    eff_serial = str(serial or snap.get("serial") or params.get("device_serial") or params.get("serial") or "").strip()
    eff_transport = str(transport or snap.get("transport") or params.get("transport") or "").strip()
    eff_model = str(model or snap.get("model") or params.get("model") or "").strip()
    eff_is_emu = is_emulator if is_emulator is not None else (
        snap.get("is_emulator") if "is_emulator" in snap else params.get("is_emulator")
    )
    eff_origin = str(device_origin or snap.get("device_origin") or params.get("device_origin") or "").strip().lower()
    eff_prov = str(origin_provenance or snap.get("origin_provenance") or params.get("origin_provenance") or "").strip().lower()
    eff_syn = bool(
        is_synthetic is True
        or snap.get("is_synthetic") is True
        or params.get("is_synthetic") is True
        or eff_origin == "synthetic"
        or eff_prov == "synthetic_fixture"
        or eff_transport.casefold() == "simulated fixture"
    )

    if _is_virtual_device_indicator(
        serial=eff_serial,
        device_id=device_id,
        transport=eff_transport,
        model=eff_model,
        is_emulator=eff_is_emu,
    ):
        return "virtual"

    for cand in (
        explicit,
        snap.get("device_environment"),
        snap.get("environment_kind"),
        params.get("device_environment"),
        params.get("environment_kind"),
    ):
        norm = str(cand or "").strip().lower()
        if norm in VALID_DEVICE_ENVIRONMENTS and norm != "unknown":
            return norm

    if eff_syn:
        return "unknown"

    if eff_is_emu is False:
        return "physical"

    if eff_prov == "manual_registration" or eff_origin == "unknown":
        has_device = bool(str(device_id or "").strip() or eff_serial or snap.get("device_id"))
        return "unknown" if has_device else "none"

    tr_low = eff_transport.lower()
    if (
        tr_low in _PHYSICAL_TRANSPORT_TOKENS
        or eff_origin == "physical"
        or eff_prov in {"adb_discovery", "ios_discovery"}
    ):
        classified = _classify_origin_safe(
            eff_serial,
            transport=eff_transport,
            props={
                "model": eff_model,
                "device_origin": eff_origin,
                "origin_provenance": eff_prov,
                "is_synthetic": eff_syn,
            },
            is_synthetic=eff_syn,
        )
        if classified == "virtual":
            return "virtual"
        if classified == "physical":
            return "physical"

    has_device = bool(str(device_id or "").strip() or eff_serial or snap.get("device_id"))
    if not has_device:
        return "none"
    return "unknown"


_RUNTIME_IDENTITY_KEYS: tuple[str, ...] = (
    "canvas_version",
    "python_version",
    "puma_version",
    "node_id",
    "host_os",
    "host_arch",
)
_INDEPENDENT_OBSERVATION_SOURCES = frozenset({
    "practitioner_upload",
    "independent_observer",
    "independent_acquisition",
    "phone_observation",
    "device_file_receipt",
    "verified_file_binding",
    "manual_observation",
})
_INDEPENDENT_ARTEFACT_KINDS = frozenset({
    "verified_file_binding",
    "independent_artefact",
    "independent_artifact",
})
_SELF_REPORT_SOURCES = frozenset({
    "remote_node",
    "automated_synthesis",
    "automation",
})


def _validate_sha256_hex(value: Any, field_name: str = "mission_sha256") -> str:
    """Validate an optional 64-character lowercase hex SHA-256 digest."""
    if value in (None, ""):
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a 64-character lowercase hex SHA-256 string.")
    raw = value.strip()
    if not raw:
        return ""
    if not _HEX64_RE.fullmatch(raw):
        raise ValueError(f"{field_name} must be a 64-character lowercase hex SHA-256 digest.")
    return raw


def _validate_retry_count(value: Any) -> int | None:
    """Validate an optional non-negative integer retry count (rejecting booleans)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("retry_count must be an integer >= 0.")
    return value


_IOS_SIGNING_KEY_RE = re.compile(
    r"(?i)(xcode_?org_?id|xcode_?signing_?id|updated_?wda_?bundle_?id|development_?team|team_?id|signing_?identity)"
)


def _scrub_ios_signing_params(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _IOS_SIGNING_KEY_RE.search(str(k)) else _scrub_ios_signing_params(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_ios_signing_params(item) for item in value]
    if isinstance(value, str):
        env_team = str(os.environ.get("PUMA_IOS_XCODE_ORG_ID") or "").strip()
        if len(env_team) >= 6 and env_team.lower() in value.lower():
            return re.sub(re.escape(env_team), "<TEAM_ID>", value, flags=re.I)
    return value


def _safe_nonneg_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool) or value == "":
        return default
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else default
    except (ValueError, TypeError):
        return default


SIMULATED_LOCATION_LABEL = "Simulated location (not physical travel)"

_SIMULATED_LOCATION_ACTIONS: frozenset[tuple[str, str]] = frozenset({
    ("google_maps", "start_route"),
    ("google_maps", "stop_route"),
    ("ios_apple_maps", "start_route"),
    ("ios_apple_maps", "stop_route"),
    ("device_location", "set_location"),
    ("device_location", "reset_location"),
    ("device_location", "start_route_with_points"),
    ("device_location", "start_route_with_gpx"),
    ("device_location", "start_route_with_queries"),
    ("device_location", "update_route_speed"),
    ("device_location", "is_route_finished"),
    ("device_location", "wait_until_route_finished"),
    ("device_location", "stop_route"),
    ("ios_device_location", "set_location"),
    ("ios_device_location", "reset_location"),
    ("ios_device_location", "start_route_with_points"),
    ("ios_device_location", "start_route_with_gpx"),
    ("ios_device_location", "start_route_with_queries"),
    ("ios_device_location", "update_route_speed"),
    ("ios_device_location", "is_route_finished"),
    ("ios_device_location", "wait_until_route_finished"),
    ("ios_device_location", "stop_route"),
})

_LOCATION_PARAM_KEYS: tuple[str, ...] = (
    "from_query",
    "to_query",
    "transport_type",
    "transport_mode",
    "speed",
    "variance_absolute",
    "variance_relative",
    "gpx_file",
    "points",
    "latitude",
    "longitude",
    "altitude",
    "timeout",
    "reset_location",
    "search_string",
)


def _coerce_optional_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    return None


def _coerce_optional_pid(value: Any) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _infer_planned_location_source(app_id: str, action_id: str) -> str:
    aid = str(app_id or "").strip().lower()
    act = str(action_id or "").strip().lower()
    if act == "start_route_with_gpx":
        return "gpx_file"
    if act == "start_route_with_points":
        return "explicit_points"
    if act == "start_route_with_queries":
        return "osm_nominatim_osrm"
    if (aid, act) == ("google_maps", "start_route"):
        return "google_maps_osm_nominatim_osrm"
    if (aid, act) == ("ios_apple_maps", "start_route"):
        return "apple_maps_osm_nominatim_osrm"
    if act == "set_location":
        return "explicit_coordinates"
    if act in {"stop_route", "reset_location", "update_route_speed", "is_route_finished", "wait_until_route_finished"}:
        return "active_route_worker"
    return ""


def _normalise_location_provenance(
    *,
    app_id: str = "",
    action_id: str = "",
    parameters: dict[str, Any] | None = None,
    explicit_simulated_location: Any = None,
    explicit_location_provenance: Any = None,
    explicit_residual_possible: Any = None,
    diagnostics: Any = None,
    observed: Any = None,
    row_data: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any] | None, bool]:
    """Derive and normalize simulated-location provenance without claiming physical travel."""
    params = parameters if isinstance(parameters, dict) else {}
    rdata = row_data if isinstance(row_data, dict) else {}
    diag = (
        diagnostics
        if isinstance(diagnostics, dict)
        else (
            params.get("diagnostics")
            if isinstance(params.get("diagnostics"), dict)
            else (rdata.get("diagnostics") if isinstance(rdata.get("diagnostics"), dict) else {})
        )
    )
    obs = (
        observed
        if isinstance(observed, dict)
        else (
            params.get("observed")
            if isinstance(params.get("observed"), dict)
            else (rdata.get("observed") if isinstance(rdata.get("observed"), dict) else {})
        )
    )
    dl: dict[str, Any] = {}
    for cand_dl in (
        diag.get("driver_lifecycle"),
        obs.get("driver_lifecycle"),
        params.get("driver_lifecycle"),
        rdata.get("driver_lifecycle"),
    ):
        if isinstance(cand_dl, dict) and cand_dl:
            dl = cand_dl
            break

    raw_lp: dict[str, Any] = {}
    for cand_lp in (
        explicit_location_provenance,
        rdata.get("location_provenance"),
        params.get("location_provenance"),
        diag.get("location_provenance"),
        obs.get("location_provenance"),
    ):
        if isinstance(cand_lp, dict):
            raw_lp = cand_lp
            break

    has_explicit_lp = (
        isinstance(explicit_location_provenance, dict)
        or isinstance(rdata.get("location_provenance"), dict)
        or isinstance(params.get("location_provenance"), dict)
        or isinstance(diag.get("location_provenance"), dict)
        or isinstance(obs.get("location_provenance"), dict)
    )

    aid = str(app_id or rdata.get("app_id") or "").strip().lower()
    act = str(action_id or rdata.get("action_id") or "").strip().lower()

    sim_val: bool | None = None
    for cand_sim in (
        explicit_simulated_location,
        rdata.get("simulated_location"),
        diag.get("simulated_location"),
        obs.get("simulated_location"),
        raw_lp.get("simulated_location"),
        params.get("simulated_location"),
        dl.get("simulated_location"),
    ):
        coerced = _coerce_optional_bool(cand_sim)
        if coerced is not None:
            sim_val = coerced
            break
    if sim_val is None:
        if (aid, act) in _SIMULATED_LOCATION_ACTIONS:
            sim_val = True
        elif dl.get("route_active") is True or dl.get("location_spoofed") is True:
            sim_val = True
        else:
            sim_val = False
    simulated_location = bool(sim_val)

    cleanup_ev: Any = None
    for cand_ce in (
        raw_lp.get("cleanup_evidence"),
        diag.get("cleanup_evidence"),
        obs.get("cleanup_evidence"),
        dl if dl else None,
    ):
        if cand_ce is not None and cand_ce != "":
            cleanup_ev = _scrub_ios_signing_params(cand_ce)
            break

    obs_driver_status: Any = None
    for cand_ds in (
        raw_lp.get("observed_driver_status"),
        diag.get("observed_driver_status"),
        obs.get("observed_driver_status"),
        diag.get("driver_status"),
        obs.get("driver_status"),
    ):
        if cand_ds is not None and cand_ds != "":
            obs_driver_status = _scrub_ios_signing_params(cand_ds)
            break

    worker_pid: int | None = None
    for cand_pid in (
        raw_lp.get("worker_pid"),
        diag.get("worker_pid"),
        obs.get("worker_pid"),
        dl.get("worker_pid"),
    ):
        parsed_pid = _coerce_optional_pid(cand_pid)
        if parsed_pid is not None:
            worker_pid = parsed_pid
            break

    session_uid = ""
    for cand_uid in (
        raw_lp.get("session_uid"),
        diag.get("session_uid"),
        obs.get("session_uid"),
        dl.get("session_uid"),
    ):
        txt = str(cand_uid or "").strip()
        if txt:
            session_uid = txt
            break

    planned_source = ""
    for cand_src in (
        raw_lp.get("planned_source"),
        diag.get("planned_source"),
        obs.get("planned_source"),
    ):
        txt = str(cand_src or "").strip()
        if txt:
            planned_source = txt
            break
    if not planned_source and simulated_location:
        planned_source = _infer_planned_location_source(aid, act)

    if isinstance(raw_lp.get("requested_parameters"), dict):
        req_params = _scrub_ios_signing_params(dict(raw_lp["requested_parameters"]))
    else:
        extracted = {k: params[k] for k in _LOCATION_PARAM_KEYS if k in params}
        req_params = _scrub_ios_signing_params(extracted)

    residual_val: bool | None = None
    _emu_env = (
        str(rdata.get("device_environment") or diag.get("device_environment") or "").strip().lower() == "virtual"
        or str(obs.get("device_environment") or "").strip().lower() == "virtual"
        or (isinstance(cleanup_ev, dict) and str(cleanup_ev.get("device_environment") or "").strip().lower() == "virtual")
    )
    _indep_verified = bool(isinstance(dl, dict) and dl.get("independent_cleanup_verified") is True)
    _reset_blocked = bool(
        params.get("reset_location") is False
        or (isinstance(cleanup_ev, dict) and (
            cleanup_ev.get("reset_location") is False
            or cleanup_ev.get("location_reset_attempted") is False
            or cleanup_ev.get("location_reset_confirmed") is False
        ))
    )
    for cand_res in (
        explicit_residual_possible,
        rdata.get("residual_location_state_possible"),
        raw_lp.get("residual_location_state_possible"),
        diag.get("residual_location_state_possible"),
        obs.get("residual_location_state_possible"),
        params.get("residual_location_state_possible"),
    ):
        coerced = _coerce_optional_bool(cand_res)
        if coerced is not None:
            residual_val = True if (simulated_location and coerced is False and (_reset_blocked or (_emu_env and not _indep_verified))) else coerced
            break
    if residual_val is None:
        if not simulated_location:
            residual_val = False
        elif _reset_blocked:
            residual_val = True
        elif _emu_env and not _indep_verified:
            residual_val = True
        elif isinstance(cleanup_ev, dict) and _coerce_optional_bool(cleanup_ev.get("residual_location_state_possible")) is not None:
            _ce_res = _coerce_optional_bool(cleanup_ev.get("residual_location_state_possible"))
            residual_val = True if (_ce_res is False and (_reset_blocked or (_emu_env and not _indep_verified))) else _ce_res
        elif isinstance(cleanup_ev, dict) and (
            cleanup_ev.get("location_reset_confirmed") is True
            or cleanup_ev.get("location_reset_verified") is True
            or cleanup_ev.get("reset_verified") is True
            or cleanup_ev.get("independent_cleanup_verified") is True
        ):
            residual_val = False
        else:
            # Conservative forensic default: simulated location may persist until verified reset.
            residual_val = True
    residual_possible = bool(residual_val)

    location_provenance: dict[str, Any] | None
    if simulated_location or has_explicit_lp or residual_possible or bool(dl):
        location_provenance = {
            "planned_source": planned_source,
            "requested_parameters": req_params,
            "observed_driver_status": obs_driver_status,
            "cleanup_evidence": cleanup_ev,
            "worker_pid": worker_pid,
            "session_uid": session_uid,
            "physical_travel_claim": False,
            "label": SIMULATED_LOCATION_LABEL if simulated_location else "",
        }
    else:
        location_provenance = None

    return simulated_location, location_provenance, residual_possible


def _normalise_runtime_identity(
    raw: Any,
    *,
    default_node_id: str = "",
    fill_local_defaults: bool = False,
) -> dict[str, str]:
    """Return a clean 6-key runtime identity mapping without spoofing remote host attributes."""
    src = raw if isinstance(raw, dict) else {}
    if fill_local_defaults:
        defaults = {
            "canvas_version": str(wb.CANVAS_BUILD),
            "python_version": platform.python_version(),
            "puma_version": "",
            "node_id": str(default_node_id or platform.node() or "local").strip()[:128],
            "host_os": f"{platform.system()} {platform.release()}".strip()[:128],
            "host_arch": str(platform.machine() or "").strip()[:64],
        }
    else:
        defaults = {
            "canvas_version": "",
            "python_version": "",
            "puma_version": "",
            "node_id": str(default_node_id or "").strip()[:128],
            "host_os": "",
            "host_arch": "",
        }
    out: dict[str, str] = {}
    for key in _RUNTIME_IDENTITY_KEYS:
        val = src.get(key)
        text = str(val).strip()[:160] if val not in (None, "") else ""
        out[key] = text or defaults[key]
    return out


def _has_independent_observation_ref(
    evidence_refs: list[Any],
    *,
    exec_host: str,
    is_remote_self_report: bool,
) -> tuple[bool, str]:
    for ref in evidence_refs:
        if not isinstance(ref, dict):
            continue
        source = str(ref.get("source") or "").strip().lower()
        kind = str(ref.get("kind") or ref.get("type") or "").strip().lower()
        observer_host = str(ref.get("observer_host_id") or "").strip().lower()
        if source in _SELF_REPORT_SOURCES:
            continue
        if is_remote_self_report:
            # Remote self-reports only count as independently observed with a distinct non-remote observer host.
            distinct_host = bool(observer_host and observer_host != exec_host)
            if not distinct_host:
                continue
            if source in _INDEPENDENT_OBSERVATION_SOURCES or kind in _INDEPENDENT_ARTEFACT_KINDS or ref.get("independent_observer") is True:
                return True, f"Distinct observer host '{observer_host}' ({source or kind or 'independent_observer'})."
            continue
        if source in _INDEPENDENT_OBSERVATION_SOURCES or kind in _INDEPENDENT_ARTEFACT_KINDS:
            return True, f"Independent observation reference ({source or kind})."
        if ref.get("independent_observer") is True and (not exec_host or (observer_host and observer_host != exec_host)):
            return True, "Explicit independent observer reference."
    return False, ""


def _has_verified_independent_artefact_ref(
    evidence_refs: list[Any],
    *,
    exec_host: str,
    is_remote_self_report: bool,
    prac_outcome: str,
) -> tuple[bool, str]:
    for ref in evidence_refs:
        if not isinstance(ref, dict):
            continue
        if ref.get("sha256_verified") is False:
            continue
        sha_raw = str(ref.get("sha256") or "").strip()
        if not _HEX64_RE.fullmatch(sha_raw):
            continue
        source = str(ref.get("source") or "").strip().lower()
        kind = str(ref.get("kind") or ref.get("type") or "").strip().lower()
        observer_host = str(ref.get("observer_host_id") or "").strip().lower()
        if prac_outcome == "confirmed":
            return True, f"Practitioner-confirmed entry with SHA-256 artefact ({sha_raw[:12]}…)."
        if source in _SELF_REPORT_SOURCES:
            continue
        if is_remote_self_report and (not observer_host or observer_host == exec_host):
            continue
        if kind in _INDEPENDENT_ARTEFACT_KINDS and ref.get("verified") is not False:
            return True, f"Verified independent artefact '{kind}' ({sha_raw[:12]}…)."
        if source in {"independent_acquisition", "independent_observer"} and ref.get("verified") is not False:
            return True, f"Verified independent artefact from '{source}' ({sha_raw[:12]}…)."
        if source == "practitioner_upload" and ref.get("verified") is True:
            return True, f"Verified practitioner-uploaded artefact ({sha_raw[:12]}…)."
    return False, ""


def derive_epistemic_stages(entry: dict[str, Any]) -> dict[str, Any]:
    """Derive explicit 5-level epistemic separation for a journal entry.

    Records support validation workflows only and do not constitute ISO/IEC 17025
    accreditation or compliance claims. Automation return status NEVER implies
    independent observation or artefact proof.
    """
    e = entry if isinstance(entry, dict) else {}
    entry_kind = str(e.get("entry_kind") or "").strip().lower()
    origin_class = str(e.get("effective_origin_class") or e.get("origin_class") or "").strip().lower()
    truth_domain = str(e.get("effective_truth_domain") or e.get("truth_domain") or "").strip().lower()
    run_outcome = str(e.get("run_outcome") or "").strip().lower()
    prac_outcome = str(e.get("effective_practitioner_outcome") or e.get("practitioner_outcome") or "unreviewed").strip().lower()
    params = (
        e.get("effective_parameters")
        if isinstance(e.get("effective_parameters"), dict)
        else (e.get("parameters") if isinstance(e.get("parameters"), dict) else {})
    )
    evidence_refs = (
        e.get("effective_evidence_refs")
        if isinstance(e.get("effective_evidence_refs"), list)
        else (e.get("evidence_refs") if isinstance(e.get("evidence_refs"), list) else [])
    )
    intended_text = str(
        e.get("effective_intended_activity")
        or e.get("intended_activity")
        or e.get("effective_action_label")
        or e.get("action_label")
        or e.get("action_id")
        or ""
    ).strip()
    is_retracted = bool(e.get("effective_retracted") if e.get("effective_retracted") is not None else e.get("retracted"))
    is_cancelled = bool(e.get("cancelled") or params.get("cancelled") or run_outcome in {"cancelled", "canceled"})
    is_partial = bool(e.get("partial_completion") or params.get("partial_completion") or run_outcome in {"partial", "partial_completion"})
    exec_host = str(e.get("execution_host_id") or "").strip().lower()
    is_remote_self_report = bool(params.get("remote_execution") or (exec_host and exec_host != "local"))

    # Stage 1: Intended
    intended = bool(intended_text) or entry_kind in {"automated_action", "manual_activity"} or truth_domain == "intended"
    intended_detail = "Intended activity recorded." if intended else "No intended activity recorded."

    # Stage 2: Dispatched
    if run_outcome in {"returned", "failed", "uncertain", "uncertain_outcome", "partial", "partial_completion", "running", "manual"}:
        dispatched = True
        dispatched_detail = f"Action dispatched (run_outcome={run_outcome})."
    elif run_outcome in {"cancelled", "canceled"} and params.get("dispatched") is True:
        dispatched = True
        dispatched_detail = "Action dispatched before cancellation."
    else:
        dispatched = False
        dispatched_detail = (
            f"Not confirmed dispatched (run_outcome={run_outcome or 'empty'})."
        )

    # Stage 3: Reported successful (strictly run_outcome == 'returned' and not cancelled/partial/retracted)
    if is_retracted:
        reported_successful = False
        reported_detail = "Entry is retracted."
    elif is_cancelled:
        reported_successful = False
        reported_detail = "Action was cancelled."
    elif is_partial:
        reported_successful = False
        reported_detail = "Action completed only partially."
    elif run_outcome == "returned":
        reported_successful = True
        reported_detail = "Execution layer returned completion status ('returned'); not artefact proof."
    else:
        reported_successful = False
        reported_detail = f"Run outcome '{run_outcome or 'empty'}' is not 'returned'."

    # Stage 4: Independently observed
    if is_retracted:
        independently_observed = False
        observed_detail = "Entry is retracted."
    elif prac_outcome in {"confirmed", "partial", "failed"}:
        independently_observed = True
        observed_detail = f"Practitioner review recorded (practitioner_outcome={prac_outcome})."
    elif entry_kind == "manual_activity" and origin_class == "manual_observation" and not is_remote_self_report:
        independently_observed = True
        observed_detail = "Direct manual practitioner observation."
    else:
        has_obs, obs_why = _has_independent_observation_ref(
            evidence_refs, exec_host=exec_host, is_remote_self_report=is_remote_self_report
        )
        independently_observed = has_obs
        observed_detail = obs_why if has_obs else "No independent observation source beyond execution self-report."

    # Stage 5: Artefact independently verified (requires practitioner confirmation or independent record + SHA-256)
    if is_retracted:
        artefact_verified = False
        artefact_detail = "Entry is retracted."
    else:
        has_ver, ver_why = _has_verified_independent_artefact_ref(
            evidence_refs,
            exec_host=exec_host,
            is_remote_self_report=is_remote_self_report,
            prac_outcome=prac_outcome,
        )
        artefact_verified = has_ver
        if has_ver:
            artefact_detail = ver_why
        elif prac_outcome == "confirmed":
            artefact_detail = "Practitioner confirmed outcome, but no SHA-256-verified artefact reference is attached."
        else:
            artefact_detail = "No verified independent artefact record with SHA-256 verification."

    return {
        "intended": intended,
        "dispatched": dispatched,
        "reported_successful": reported_successful,
        "independently_observed": independently_observed,
        "artefact_independently_verified": artefact_verified,
        "automation_success_is_artefact_proof": False,
        "details": {
            "intended": intended_detail,
            "dispatched": dispatched_detail,
            "reported_successful": reported_detail,
            "independently_observed": observed_detail,
            "artefact_independently_verified": artefact_detail,
        },
    }


def _normalise_observed_evidence(evidence_refs: Any) -> dict[str, Any]:
    refs = evidence_refs if isinstance(evidence_refs, list) else []
    count = 0
    kinds: set[str] = set()
    has_material = False
    for ref in refs:
        if isinstance(ref, dict):
            count += 1
            kind = str(ref.get("kind") or ref.get("type") or "evidence").strip().lower()
            if kind:
                kinds.add(kind)
            if any(str(ref.get(k) or "").strip() for k in ("sha256", "path", "url", "receipt_id", "absolute_path")):
                has_material = True
        elif ref not in (None, ""):
            count += 1
            kinds.add("evidence")
    if count == 0:
        status = "none"
    elif has_material:
        status = "present"
    else:
        status = "unverified"
    return {
        "count": count,
        "types": sorted(kinds),
        "status": status,
    }


def normalise_provenance_dimensions(
    entry: dict[str, Any],
    *,
    raw_dimensions: dict[str, Any] | None = None,
    device_serial: str = "",
    device_environment_hint: str = "",
    is_emulator_hint: Any = None,
    strict: bool = False,
) -> dict[str, Any]:
    """Return a normalised 6-dimension provenance mapping for a journal entry."""
    raw_in = raw_dimensions if isinstance(raw_dimensions, dict) else (
        entry.get("provenance_dimensions") if isinstance(entry.get("provenance_dimensions"), dict) else {}
    )
    params = entry.get("effective_parameters") if isinstance(entry.get("effective_parameters"), dict) else (
        entry.get("parameters") if isinstance(entry.get("parameters"), dict) else {}
    )
    snap = entry.get("device_snapshot") if isinstance(entry.get("device_snapshot"), dict) else None
    entry_kind = str(entry.get("entry_kind") or "").strip().lower()
    origin_class = str(entry.get("effective_origin_class") or entry.get("origin_class") or _default_origin_class(entry_kind)).strip().lower()
    truth_domain = str(entry.get("effective_truth_domain") or entry.get("truth_domain") or _default_truth_domain(entry_kind)).strip().lower()
    run_outcome = str(entry.get("run_outcome") or "").strip().lower()
    prac_outcome = str(entry.get("effective_practitioner_outcome") or entry.get("practitioner_outcome") or "unreviewed").strip().lower()
    action_id = str(entry.get("action_id") or "").strip().lower()
    syn_prov = entry.get("synthetic_provenance") if isinstance(entry.get("synthetic_provenance"), dict) else None

    if strict:
        for field_name, allowed in (
            ("content_origin", VALID_CONTENT_ORIGINS),
            ("execution_method", VALID_EXECUTION_METHODS),
            ("device_environment", VALID_DEVICE_ENVIRONMENTS),
            ("activity_outcome", VALID_ACTIVITY_OUTCOMES),
            ("practitioner_verdict", VALID_PRACTITIONER_VERDICTS),
        ):
            val = raw_in.get(field_name)
            if val not in (None, ""):
                norm_v = str(val).strip().lower()
                if norm_v not in allowed:
                    raise ValueError(
                        f"Invalid provenance_dimensions.{field_name}: {val!r}. "
                        f"Choose one of: {', '.join(sorted(allowed))}."
                    )

    # 1. content_origin
    raw_co = str(raw_in.get("content_origin") or params.get("content_origin") or "").strip().lower()
    if raw_co in VALID_CONTENT_ORIGINS:
        content_origin = raw_co
    elif isinstance(syn_prov, dict) and syn_prov.get("is_synthetic") is True:
        stage = str(syn_prov.get("provenance_stage") or "").strip().lower()
        content_origin = "template_derived" if "template" in stage else "generated"
    elif origin_class in {"manual_observation", "imported_artifact"} or entry_kind == "manual_activity":
        content_origin = "user_supplied"
    elif origin_class == "system_audit" or entry_kind == "lifecycle_event":
        content_origin = "real_observed" if truth_domain == "observed" else "unknown"
    elif truth_domain == "observed":
        content_origin = "real_observed"
    elif origin_class == "automated_synthesis" or entry_kind == "automated_action":
        if params.get("template_id") or params.get("template_derived"):
            content_origin = "template_derived"
        else:
            content_origin = "generated"
    else:
        content_origin = "unknown"

    # 2. execution_method
    raw_em = str(raw_in.get("execution_method") or params.get("execution_method") or "").strip().lower()
    channel_low = str(entry.get("channel") or params.get("channel") or "").strip().lower()
    if raw_em in VALID_EXECUTION_METHODS:
        execution_method = raw_em
    elif run_outcome in {"not_executed", "not executed", "not_attempted", "skipped", "cancelled", "canceled", "planned"} and entry_kind != "manual_activity":
        execution_method = "not_executed"
    elif channel_low == "farm" or params.get("farm_job_id") or params.get("provisioned") is True:
        execution_method = "farm_provisioned"
    elif channel_low == "service_api" or action_id.startswith("api_"):
        execution_method = "service_api"
    elif entry_kind == "manual_activity":
        execution_method = "assisted_hybrid" if (params.get("assisted") or entry.get("scenario_run_id")) else "manual_user"
    elif entry_kind == "automated_action":
        execution_method = "puma_behavioural"
    elif entry_kind == "lifecycle_event":
        execution_method = "service_api"
    elif entry_kind == "amendment":
        execution_method = "manual_user"
    else:
        execution_method = "not_executed"

    # 3. device_environment (emulator-* is ALWAYS virtual, never physical; ignore stale "unknown" when a stronger hint exists)
    raw_env = str(raw_in.get("device_environment") or "").strip().lower()
    hint_env = str(device_environment_hint or "").strip().lower()
    explicit_env = raw_env if (raw_env and raw_env != "unknown") else (hint_env or raw_env)
    device_environment = infer_device_environment(
        serial=device_serial,
        device_snapshot=snap,
        parameters=params,
        explicit=explicit_env,
        device_id=str(entry.get("device_id") or ""),
        is_emulator=is_emulator_hint,
    )

    # 4. activity_outcome
    raw_ao = str(raw_in.get("activity_outcome") or params.get("activity_outcome") or "").strip().lower()
    if raw_ao in VALID_ACTIVITY_OUTCOMES:
        activity_outcome = raw_ao
    elif run_outcome in {"returned", "passed", "ok", "success", "completed", "succeeded"}:
        activity_outcome = "succeeded"
    elif run_outcome in {"failed", "error", "rejected"}:
        activity_outcome = "failed"
    elif run_outcome in {"partial", "partial_completion"}:
        activity_outcome = "partial"
    elif run_outcome in {"uncertain", "inconclusive", "uncertain_outcome", "needs_review"}:
        activity_outcome = "uncertain"
    elif run_outcome in {"skipped", "cancelled", "canceled"}:
        activity_outcome = "skipped"
    elif run_outcome in {"not_attempted", "not_executed", "not executed"}:
        activity_outcome = "not_attempted"
    elif run_outcome in {"planned", "pending", "queued"}:
        activity_outcome = "planned"
    elif run_outcome == "manual":
        if prac_outcome == "confirmed":
            activity_outcome = "succeeded"
        elif prac_outcome == "failed":
            activity_outcome = "failed"
        elif prac_outcome == "partial":
            activity_outcome = "partial"
        else:
            activity_outcome = "uncertain"
    elif not run_outcome:
        activity_outcome = "not_attempted"
    else:
        activity_outcome = "uncertain"

    # 5. observed_evidence
    observed_evidence = _normalise_observed_evidence(entry.get("evidence_refs"))

    # 6. practitioner_verdict
    raw_pv = str(raw_in.get("practitioner_verdict") or "").strip().lower()
    if raw_pv in VALID_PRACTITIONER_VERDICTS and (raw_pv != "unreviewed" or prac_outcome == "unreviewed"):
        practitioner_verdict = raw_pv
    elif prac_outcome == "confirmed":
        practitioner_verdict = "confirmed"
    elif prac_outcome in {"failed", "partial"}:
        practitioner_verdict = "discrepancy"
    elif prac_outcome == "unable_to_confirm":
        practitioner_verdict = "inconclusive"
    elif entry_kind == "lifecycle_event" and prac_outcome == "unreviewed":
        practitioner_verdict = "not_applicable"
    else:
        practitioner_verdict = "unreviewed"

    return {
        "content_origin": content_origin,
        "execution_method": execution_method,
        "device_environment": device_environment,
        "activity_outcome": activity_outcome,
        "observed_evidence": observed_evidence,
        "practitioner_verdict": practitioner_verdict,
    }


def summarize_provenance_dimensions(entries: Any) -> dict[str, Any]:
    """Aggregate 6-dimension provenance counts in a single streaming pass."""
    entry_count = 0
    synthetic_count = 0
    entries_with_evidence = 0
    content_origin_counts: dict[str, int] = {}
    execution_method_counts: dict[str, int] = {}
    device_environment_counts: dict[str, int] = {}
    activity_outcome_counts: dict[str, int] = {}
    practitioner_verdict_counts: dict[str, int] = {}
    evidence_status_counts: dict[str, int] = {}

    for entry in entries or ():
        if not isinstance(entry, dict):
            continue
        entry_count += 1
        sp = entry.get("synthetic_provenance")
        if isinstance(sp, dict) and sp.get("is_synthetic") is True:
            synthetic_count += 1
        dims = normalise_provenance_dimensions(entry)
        co = dims["content_origin"]
        em = dims["execution_method"]
        de = dims["device_environment"]
        ao = dims["activity_outcome"]
        pv = dims["practitioner_verdict"]
        ev = dims["observed_evidence"]
        ev_status = str(ev.get("status") or "none")
        content_origin_counts[co] = content_origin_counts.get(co, 0) + 1
        execution_method_counts[em] = execution_method_counts.get(em, 0) + 1
        device_environment_counts[de] = device_environment_counts.get(de, 0) + 1
        activity_outcome_counts[ao] = activity_outcome_counts.get(ao, 0) + 1
        practitioner_verdict_counts[pv] = practitioner_verdict_counts.get(pv, 0) + 1
        evidence_status_counts[ev_status] = evidence_status_counts.get(ev_status, 0) + 1
        if int(ev.get("count") or 0) > 0:
            entries_with_evidence += 1

    return {
        "entry_count": entry_count,
        "has_synthetic_entries": synthetic_count > 0,
        "synthetic_entry_count": synthetic_count,
        "content_origin_counts": dict(sorted(content_origin_counts.items())),
        "execution_method_counts": dict(sorted(execution_method_counts.items())),
        "device_environment_counts": dict(sorted(device_environment_counts.items())),
        "activity_outcome_counts": dict(sorted(activity_outcome_counts.items())),
        "practitioner_verdict_counts": dict(sorted(practitioner_verdict_counts.items())),
        "observed_evidence_status_counts": dict(sorted(evidence_status_counts.items())),
        "entries_with_evidence_count": entries_with_evidence,
    }


def _short_device_id(device_id: str) -> str:
    did = str(device_id or "").strip()
    if not did:
        return ""
    return f"…{did[-6:]}" if len(did) >= 6 else did


def derive_data_direction(
    action_id: str = "",
    app_id: str = "",
    params: dict[str, Any] | None = None,
    device_id: str = "",
    target_device_id: str = "",
) -> str:
    act = f"{action_id} {app_id}".lower()
    p = params if isinstance(params, dict) else {}
    explicit = str(p.get("data_direction") or "").strip().lower()
    if explicit in VALID_DIRECTIONS:
        return explicit
    if any(tok in act for tok in _SYSTEM_TOKENS):
        return "system"
    if any(tok in act for tok in _BIDIR_TOKENS):
        return "bidirectional"
    has_other_device = bool(target_device_id and target_device_id != device_id)
    has_recipient = any(
        bool(str(p.get(k) or "").strip())
        for k in ("recipient", "to", "contact", "phone_number", "target_account", "target_handle", "email_to")
    )
    if any(tok in act for tok in _INBOUND_TOKENS):
        return "inbound"
    if any(tok in act for tok in _OUTBOUND_TOKENS) or has_other_device or has_recipient:
        return "outbound"
    return "local"


def _normalise_run_outcome(state: str = "", execution_outcome: str = "") -> str:
    s = str(state or "").strip().lower()
    eo = str(execution_outcome or "").strip().lower()
    if s in {"passed", "returned", "ok", "completed"}:
        return "returned"
    if s in {"partial", "partial_completion"} or "partial" in eo:
        return "partial"
    if s in {"failed", "error", "rejected"}:
        return "failed"
    if s in {"cancelled", "canceled"}:
        return "cancelled"
    if s == "not_attempted":
        return "not_attempted"
    if s == "skipped":
        return "skipped"
    if s in {"inconclusive", "uncertain", "uncertain_outcome", "needs_review"}:
        return "uncertain"
    if s in {"running", "pending"}:
        return s
    return eo[:40] if eo else ("returned" if s == "" else s)


def _append_ledger_event(event_type: str, payload: dict[str, Any]) -> str:
    try:
        with _LEDGER_LOCK:
            ledger = AppendOnlyLedger(wb.DATA / "journal", run_metadata={"run_id": "journal"})
            row = ledger.append(event_type, payload)
            ledger.write_manifest()
            return str(row.get("entry_sha256") or "")
    except Exception:
        _LOG.warning("Failed to append journal event %r to SHA-256 ledger.", event_type, exc_info=True)
        return ""


def _next_seq(db: sqlite3.Connection) -> int:
    row = db.execute("SELECT MAX(seq) FROM journal_entries").fetchone()
    return int(row[0] or 0) + 1


def _active_session_info(db: sqlite3.Connection) -> tuple[str, str]:
    try:
        row = db.execute(
            "SELECT id, name FROM canvas_recording_sessions WHERE status = 'recording' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        if row:
            return str(row["id"] or ""), str(row["name"] or "")
    except sqlite3.Error:
        pass
    return "", ""


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if isinstance(raw, type(default)):
        return raw
    try:
        parsed = json.loads(str(raw or ""))
        return parsed if isinstance(parsed, type(default)) else default
    except (ValueError, TypeError):
        return default


def _insert_entry_row(db: sqlite3.Connection, row: dict[str, Any]) -> dict[str, Any]:
    # Only call ensure_schema() outside an active caller transaction so executescript() never implicitly commits.
    if not db.in_transaction:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
    else:
        _je_cols = {r[1] for r in db.execute("PRAGMA table_info(journal_entries)").fetchall()}
        if "payload_sha256" not in _je_cols:
            ensure_schema(db)
    entry_id = str(row.get("id") or f"je-{uuid.uuid4().hex[:14]}")
    source_key = str(row.get("source_key") or "").strip()
    incoming_sha = str(row.get("payload_sha256") or "").strip().lower()
    if source_key:
        existing = db.execute("SELECT * FROM journal_entries WHERE source_key = ?", (source_key,)).fetchone()
        if existing:
            ex_sha = str(existing["payload_sha256"] or "").strip().lower() if "payload_sha256" in existing.keys() else ""
            if (incoming_sha or ex_sha) and incoming_sha != ex_sha:
                raise wb.ConflictError(
                    f"Conflicting duplicate delivery for source_key '{source_key}': "
                    f"stored payload_sha256 {ex_sha[:12] or '<empty>'} != incoming {incoming_sha[:12] or '<empty>'}."
                )
            res = _row_to_dict(existing)
            res["deduplicated"] = True
            return res
    if db.execute("SELECT 1 FROM journal_entries WHERE id = ?", (entry_id,)).fetchone():
        raise sqlite3.IntegrityError(f"UNIQUE constraint failed: journal_entries.id ({entry_id})")
    entry_kind = str(row.get("entry_kind") or "manual_activity")
    if entry_kind not in VALID_ENTRY_KINDS:
        raise ValueError(f"Unsupported entry_kind: {entry_kind}")
    params = row.get("parameters") if isinstance(row.get("parameters"), dict) else _safe_json_loads(row.get("parameters_json"), {})
    params_to_store = dict(params) if isinstance(params, dict) else {}
    raw_snap = row.get("device_snapshot")
    if isinstance(raw_snap, dict):
        params_to_store["device_snapshot"] = dict(raw_snap)
    elif "device_snapshot" not in row and not isinstance(params_to_store.get("device_snapshot"), dict):
        snap_did = str(row.get("device_id") or "").strip()
        if snap_did:
            snap = _build_device_snapshot(db, snap_did)
            if snap is not None:
                params_to_store["device_snapshot"] = snap
    raw_syn_prov = row.get("synthetic_provenance")
    if isinstance(raw_syn_prov, dict):
        from puma_canvas.engine.provenance import normalize_synthetic_provenance
        clean_sp = normalize_synthetic_provenance(raw_syn_prov)
        if clean_sp is not None:
            params_to_store["synthetic_provenance"] = clean_sp
    elif isinstance(params_to_store.get("synthetic_provenance"), dict):
        from puma_canvas.engine.provenance import normalize_synthetic_provenance
        clean_sp = normalize_synthetic_provenance(params_to_store["synthetic_provenance"])
        if clean_sp is not None:
            params_to_store["synthetic_provenance"] = clean_sp
        else:
            params_to_store.pop("synthetic_provenance", None)
    if row.get("retrospective"):
        params_to_store["retrospective"] = True
    if "mission_sha256" in row:
        m_sha = _validate_sha256_hex(row.get("mission_sha256"), "mission_sha256")
        if m_sha:
            params_to_store["mission_sha256"] = m_sha
        else:
            params_to_store.pop("mission_sha256", None)
    elif "mission_sha256" in params_to_store:
        m_sha = _validate_sha256_hex(params_to_store.get("mission_sha256"), "mission_sha256")
        if m_sha:
            params_to_store["mission_sha256"] = m_sha
        else:
            params_to_store.pop("mission_sha256", None)
    raw_rt = row.get("runtime_identity")
    if isinstance(raw_rt, dict):
        params_to_store["runtime_identity"] = _normalise_runtime_identity(
            raw_rt,
            default_node_id=str(row.get("execution_host_id") or "").strip(),
            fill_local_defaults=False,
        )
    elif isinstance(params_to_store.get("runtime_identity"), dict):
        params_to_store["runtime_identity"] = _normalise_runtime_identity(
            params_to_store["runtime_identity"],
            default_node_id=str(row.get("execution_host_id") or "").strip(),
            fill_local_defaults=False,
        )
    raw_int = row.get("intervention")
    if isinstance(raw_int, dict) and raw_int:
        params_to_store["intervention"] = _scrub_ios_signing_params(dict(raw_int))
    elif isinstance(params_to_store.get("intervention"), dict) and params_to_store["intervention"]:
        params_to_store["intervention"] = _scrub_ios_signing_params(dict(params_to_store["intervention"]))
    raw_pd = row.get("provenance_dimensions")
    if isinstance(raw_pd, dict) or row.get("device_environment") or row.get("device_serial"):
        prov_probe = {
            **row,
            "entry_kind": entry_kind,
            "device_snapshot": params_to_store.get("device_snapshot"),
            "synthetic_provenance": params_to_store.get("synthetic_provenance"),
            "parameters": params_to_store,
            "evidence_refs": row.get("evidence_refs") if isinstance(row.get("evidence_refs"), list) else _safe_json_loads(row.get("evidence_refs_json"), []),
        }
        params_to_store["provenance_dimensions"] = normalise_provenance_dimensions(
            prov_probe,
            raw_dimensions=raw_pd if isinstance(raw_pd, dict) else None,
            device_serial=str(row.get("device_serial") or ""),
            device_environment_hint=str(row.get("device_environment") or ""),
            strict=isinstance(raw_pd, dict),
        )
    elif isinstance(params_to_store.get("provenance_dimensions"), dict):
        prov_probe = {
            **row,
            "entry_kind": entry_kind,
            "device_snapshot": params_to_store.get("device_snapshot"),
            "synthetic_provenance": params_to_store.get("synthetic_provenance"),
            "parameters": params_to_store,
            "evidence_refs": row.get("evidence_refs") if isinstance(row.get("evidence_refs"), list) else _safe_json_loads(row.get("evidence_refs_json"), []),
        }
        params_to_store["provenance_dimensions"] = normalise_provenance_dimensions(
            prov_probe,
            raw_dimensions=params_to_store["provenance_dimensions"],
            strict=True,
        )
    raw_sim_loc = row.get("simulated_location")
    raw_loc_prov = row.get("location_provenance")
    raw_residual = row.get("residual_location_state_possible")
    raw_diag = row.get("diagnostics")
    raw_obs = row.get("observed")
    if (
        raw_sim_loc is not None
        or isinstance(raw_loc_prov, dict)
        or raw_residual is not None
        or isinstance(raw_diag, dict)
        or isinstance(raw_obs, dict)
        or "simulated_location" in params_to_store
        or "location_provenance" in params_to_store
        or "residual_location_state_possible" in params_to_store
        or isinstance(params_to_store.get("diagnostics"), dict)
        or isinstance(params_to_store.get("observed"), dict)
        or (str(row.get("app_id") or "").strip().lower(), str(row.get("action_id") or "").strip().lower()) in _SIMULATED_LOCATION_ACTIONS
    ):
        sim_loc, loc_prov, residual_poss = _normalise_location_provenance(
            app_id=str(row.get("app_id") or ""),
            action_id=str(row.get("action_id") or ""),
            parameters=params_to_store,
            explicit_simulated_location=raw_sim_loc,
            explicit_location_provenance=raw_loc_prov,
            explicit_residual_possible=raw_residual,
            diagnostics=raw_diag,
            observed=raw_obs,
            row_data=row,
        )
        if sim_loc or loc_prov is not None or residual_poss:
            params_to_store["simulated_location"] = sim_loc
            params_to_store["residual_location_state_possible"] = residual_poss
            if loc_prov is not None:
                params_to_store["location_provenance"] = loc_prov
    evidence = row.get("evidence_refs") if isinstance(row.get("evidence_refs"), list) else _safe_json_loads(row.get("evidence_refs_json"), [])
    relations = row.get("relations") if isinstance(row.get("relations"), list) else _safe_json_loads(row.get("relations_json"), [])
    started_at = str(row.get("started_at") or "").strip()
    finished_at = str(row.get("finished_at") or "").strip()
    recorded_at = str(row.get("recorded_at") or _now()).strip()
    if not started_at:
        started_at = recorded_at
    duration_ms = row.get("duration_ms")
    if duration_ms is None or (duration_ms == 0 and finished_at):
        duration_ms = compute_duration_ms(started_at, finished_at)
    duration_ms = max(0, int(duration_ms or 0))
    practitioner_outcome = str(row.get("practitioner_outcome") or "unreviewed").strip().lower()
    if practitioner_outcome not in VALID_PRACTITIONER_OUTCOMES:
        practitioner_outcome = "unreviewed"
    direction = str(row.get("data_direction") or "").strip().lower()
    if direction not in VALID_DIRECTIONS:
        direction = derive_data_direction(
            str(row.get("action_id") or row.get("action_label") or ""),
            str(row.get("app_id") or row.get("app_name") or ""),
            params,
            str(row.get("device_id") or ""),
            str(row.get("counterparty_device_id") or ""),
        )
    amends_entry_id = str(row.get("amends_entry_id") or "")
    root_entry_id = str(row.get("root_entry_id") or amends_entry_id or entry_id)
    supersedes_entry_id = str(row.get("supersedes_entry_id") or "")
    revision_n = max(1, int(row.get("revision_n") or 1))
    origin_class = str(row.get("origin_class") or "").strip().lower()
    if origin_class not in VALID_ORIGIN_CLASSES:
        origin_class = _default_origin_class(entry_kind)
    truth_domain = str(row.get("truth_domain") or "").strip().lower()
    if truth_domain not in VALID_TRUTH_DOMAINS:
        truth_domain = _default_truth_domain(entry_kind)
    expected_artifact = str(row.get("expected_artifact") or "").strip()
    media_descriptor = str(row.get("media_descriptor") or "").strip()
    retracted = 1 if row.get("retracted") else 0
    retraction_reason = str(row.get("retraction_reason") or "").strip()

    execution_host_id = str(row.get("execution_host_id") or "").strip()
    device_platform = str(row.get("device_platform") or "").strip().lower()
    correlation_id = str(row.get("correlation_id") or "").strip()
    source_occurred_at = str(row.get("source_occurred_at") or "").strip()
    controller_received_at = str(row.get("controller_received_at") or "").strip()
    raw_mono_seq = row.get("source_monotonic_seq")
    source_monotonic_seq = None if raw_mono_seq in (None, "") else int(raw_mono_seq)
    raw_clk_off = row.get("clock_offset_ms")
    clock_offset_ms = None if raw_clk_off in (None, "") else int(raw_clk_off)
    raw_clk_unc = row.get("clock_uncertainty_ms")
    clock_uncertainty_ms = None if raw_clk_unc in (None, "") else int(raw_clk_unc)
    payload_sha256 = str(row.get("payload_sha256") or "").strip().lower()

    seq = _next_seq(db)
    payload_for_hash = {
        "id": entry_id,
        "seq": seq,
        "entry_kind": entry_kind,
        "root_entry_id": root_entry_id,
        "supersedes_entry_id": supersedes_entry_id,
        "revision_n": revision_n,
        "origin_class": origin_class,
        "truth_domain": truth_domain,
        "device_id": str(row.get("device_id") or ""),
        "device_label": str(row.get("device_label") or ""),
        "execution_host_id": execution_host_id,
        "device_platform": device_platform,
        "correlation_id": correlation_id,
        "scenario_run_id": str(row.get("scenario_run_id") or ""),
        "node_id": str(row.get("node_id") or ""),
        "session_id": str(row.get("session_id") or ""),
        "app_id": str(row.get("app_id") or ""),
        "action_id": str(row.get("action_id") or ""),
        "intended_activity": str(row.get("intended_activity") or ""),
        "started_at": started_at,
        "finished_at": finished_at,
        "source_occurred_at": source_occurred_at,
        "controller_received_at": controller_received_at,
        "source_monotonic_seq": source_monotonic_seq,
        "clock_offset_ms": clock_offset_ms,
        "clock_uncertainty_ms": clock_uncertainty_ms,
        "duration_ms": duration_ms,
        "run_outcome": str(row.get("run_outcome") or ""),
        "practitioner_outcome": practitioner_outcome,
        "payload_sha256": payload_sha256,
        "amends_entry_id": amends_entry_id,
        "amendment_reason": str(row.get("amendment_reason") or ""),
        "retracted": retracted,
        "retraction_reason": retraction_reason,
    }
    if params_to_store.get("simulated_location") or params_to_store.get("residual_location_state_possible"):
        payload_for_hash["simulated_location"] = bool(params_to_store.get("simulated_location"))
        payload_for_hash["residual_location_state_possible"] = bool(params_to_store.get("residual_location_state_possible"))
    if isinstance(params_to_store.get("intervention"), dict) and params_to_store["intervention"]:
        payload_for_hash["intervention"] = params_to_store["intervention"]
    ledger_hash = str(row.get("ledger_hash") or "")
    # Append to SHA-256 ledger BEFORE INSERT so journal_entries never needs a post-insert UPDATE.
    if not ledger_hash and not row.get("_skip_ledger"):
        ledger_hash = _append_ledger_event(entry_kind, payload_for_hash)

    exit_code = row.get("exit_code")
    if exit_code is not None and not isinstance(exit_code, int):
        try:
            exit_code = int(exit_code)
        except (ValueError, TypeError):
            exit_code = None
    attempt_val = row.get("attempt_index")
    attempt_int = 1 if attempt_val is None else int(attempt_val)

    try:
        db.execute(
            """INSERT INTO journal_entries (
                 id, seq, entry_kind,
                 device_id, device_label, device_epoch_id,
                 scenario_id, scenario_name, scenario_revision, scenario_run_id, run_id, node_id, attempt_index,
                 session_id, session_name,
                 app_id, app_name, app_package, app_version,
                 action_id, action_label, intended_activity, parameters_json,
                 data_direction, counterparty_device_id, counterparty_device_label,
                 started_at, finished_at, duration_ms,
                 run_outcome, exit_code,
                 practitioner_outcome, practitioner_note, practitioner_reviewed_at,
                 evidence_refs_json, amends_entry_id, amendment_reason,
                 source_key, recorded_at, ledger_hash,
                 root_entry_id, supersedes_entry_id, revision_n,
                 truth_domain, origin_class, expected_artifact, media_descriptor,
                 relations_json, retracted, retraction_reason,
                 execution_host_id, device_platform, correlation_id,
                 source_occurred_at, controller_received_at,
                 source_monotonic_seq, clock_offset_ms, clock_uncertainty_ms, payload_sha256
               ) VALUES (
                 ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?, ?, ?, ?, ?,
                 ?, ?,
                 ?, ?, ?, ?,
                 ?, ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?,
                 ?, ?,
                 ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?, ?,
                 ?, ?, ?,
                 ?, ?, ?,
                 ?, ?,
                 ?, ?, ?, ?
               )""",
            (
                entry_id,
                seq,
                entry_kind,
                str(row.get("device_id") or ""),
                str(row.get("device_label") or ""),
                str(row.get("device_epoch_id") or ""),
                str(row.get("scenario_id") or ""),
                str(row.get("scenario_name") or ""),
                int(row.get("scenario_revision") or 0),
                str(row.get("scenario_run_id") or ""),
                str(row.get("run_id") or ""),
                str(row.get("node_id") or ""),
                attempt_int,
                str(row.get("session_id") or ""),
                str(row.get("session_name") or ""),
                str(row.get("app_id") or ""),
                str(row.get("app_name") or ""),
                str(row.get("app_package") or ""),
                str(row.get("app_version") or ""),
                str(row.get("action_id") or ""),
                str(row.get("action_label") or ""),
                str(row.get("intended_activity") or ""),
                json.dumps(params_to_store, ensure_ascii=False, default=str),
                direction,
                str(row.get("counterparty_device_id") or ""),
                str(row.get("counterparty_device_label") or ""),
                started_at,
                finished_at,
                duration_ms,
                str(row.get("run_outcome") or ""),
                exit_code,
                practitioner_outcome,
                str(row.get("practitioner_note") or ""),
                str(row.get("practitioner_reviewed_at") or ""),
                json.dumps(evidence, ensure_ascii=False, default=str),
                amends_entry_id,
                str(row.get("amendment_reason") or ""),
                source_key,
                recorded_at,
                ledger_hash,
                root_entry_id,
                supersedes_entry_id,
                revision_n,
                truth_domain,
                origin_class,
                expected_artifact,
                media_descriptor,
                json.dumps(relations, ensure_ascii=False, default=str),
                retracted,
                retraction_reason,
                execution_host_id,
                device_platform,
                correlation_id,
                source_occurred_at,
                controller_received_at,
                source_monotonic_seq,
                clock_offset_ms,
                clock_uncertainty_ms,
                payload_sha256,
            ),
        )
    except sqlite3.IntegrityError:
        if source_key:
            existing = db.execute("SELECT * FROM journal_entries WHERE source_key = ?", (source_key,)).fetchone()
            if existing:
                ex_sha = str(existing["payload_sha256"] or "").strip().lower() if "payload_sha256" in existing.keys() else ""
                if (payload_sha256 or ex_sha) and payload_sha256 != ex_sha:
                    raise wb.ConflictError(
                        f"Conflicting concurrent delivery for source_key '{source_key}'."
                    )
                res = _row_to_dict(existing)
                res["deduplicated"] = True
                return res
        raise
    try:
        occ_us = journal_query.parse_iso_to_utc_us(started_at)
    except Exception:
        try:
            occ_us = journal_query.parse_iso_to_utc_us(recorded_at)
        except Exception:
            occ_us = journal_query.parse_iso_to_utc_us(_now())
    db.execute(
        "INSERT OR IGNORE INTO journal_entry_time_index(entry_id, occurred_at_us) VALUES (?, ?)",
        (entry_id, occ_us),
    )
    saved = db.execute("SELECT * FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
    return _row_to_dict(saved)


def _classify_manual_mode(row_data: dict[str, Any], params: dict[str, Any] | None = None) -> str:
    """Distinguish planned manual checkpoints from unplanned manual interventions."""
    p = params if isinstance(params, dict) else {}
    aid = str(row_data.get("action_id") or "").strip().lower()
    ev_type = str(p.get("event_type") or "").strip().lower()
    iv_kind = str(row_data.get("intervention_kind") or "").strip().lower()
    if (
        aid == "manual_checkpoint"
        or str(p.get("kind") or "").strip().lower() == "manual_checkpoint"
        or bool(p.get("manual_checkpoint"))
        or ev_type == "manual_checkpoint"
        or iv_kind == "manual_checkpoint"
    ):
        return "planned_manual_checkpoint"
    if (
        aid == "manual_intervention"
        or ev_type == "manual_intervention"
        or iv_kind in {
            "manual_substitution",
            "assisted_recovery",
            "operator_skipped",
            "dependency_skipped",
            "retry_attempt",
            "stop_run",
        }
    ):
        return "unplanned_manual_intervention"
    return ""


def _row_to_dict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    params_text = d.pop("parameters_json", "{}")
    pd_raw: dict[str, Any] | None = None
    if not params_text or params_text == "{}":
        d["device_snapshot"] = None
        d["synthetic_provenance"] = None
        d["retrospective"] = False
        d["mission_sha256"] = ""
        d["runtime_identity"] = None
        d["device_os_version"] = ""
        d["device_os_version_source"] = ""
        d["observed_app_version"] = str(d.get("app_version") or "").strip()
        d["observed_app_version_source"] = ""
        d["observed_at_utc"] = ""
        d["android_release"] = ""
        d["retry_count"] = 0
        d["version_decision_mode"] = ""
        d["observation_label"] = ""
        d["is_os_derived"] = False
        d["remembered_exception_id"] = ""
        d["parent_scenario_run_id"] = ""
        d["exploratory_exception_scope"] = ""
        d["pinned_version"] = ""
        d["cancelled"] = str(d.get("run_outcome") or "").strip().lower() in {"cancelled", "canceled"}
        d["partial_completion"] = str(d.get("run_outcome") or "").strip().lower() in {"partial", "partial_completion"}
        sim_loc, loc_prov, residual_poss = _normalise_location_provenance(
            app_id=str(d.get("app_id") or ""),
            action_id=str(d.get("action_id") or ""),
            parameters={},
            row_data=d,
        )
        d["simulated_location"] = sim_loc
        d["simulated_location_label"] = SIMULATED_LOCATION_LABEL if sim_loc else ""
        d["location_provenance"] = loc_prov
        d["residual_location_state_possible"] = residual_poss
        d["intervention"] = None
        d["intervention_id"] = ""
        d["intervention_kind"] = ""
        d["recovery_of_node_id"] = ""
        d["related_entry_id"] = ""
        d["skip_reason"] = ""
        d["skipped_by_node_id"] = ""
        d["intervention_operator"] = ""
        d["intervention_note"] = ""
        d["execution_policy"] = ""
        d["operator_reported"] = False
        d["independently_verified"] = False
        d["manual_mode"] = _classify_manual_mode(d, {})
        d["parameters"] = {}
    else:
        raw_params = _safe_json_loads(params_text, {})
        if isinstance(raw_params, dict):
            snap_raw = raw_params.pop("device_snapshot", None)
            d["device_snapshot"] = dict(snap_raw) if isinstance(snap_raw, dict) else None
            sp_raw = raw_params.pop("synthetic_provenance", None)
            d["synthetic_provenance"] = (
                dict(sp_raw) if isinstance(sp_raw, dict) and sp_raw.get("is_synthetic") is True else None
            )
            pd_cand = raw_params.pop("provenance_dimensions", None)
            pd_raw = dict(pd_cand) if isinstance(pd_cand, dict) else None
            int_raw = raw_params.pop("intervention", None)
            int_obj = dict(int_raw) if isinstance(int_raw, dict) and int_raw else None
            d["intervention"] = int_obj
            d["intervention_id"] = str((int_obj or {}).get("intervention_id") or "").strip()
            d["intervention_kind"] = str((int_obj or {}).get("intervention_kind") or "").strip()
            d["recovery_of_node_id"] = str((int_obj or {}).get("recovery_of_node_id") or "").strip()
            d["related_entry_id"] = str((int_obj or {}).get("related_entry_id") or "").strip()
            d["skip_reason"] = str((int_obj or {}).get("skip_reason") or "").strip()
            d["skipped_by_node_id"] = str((int_obj or {}).get("skipped_by_node_id") or "").strip()
            d["intervention_operator"] = str((int_obj or {}).get("operator") or "").strip()
            d["intervention_note"] = str((int_obj or {}).get("note") or "").strip()
            d["execution_policy"] = str((int_obj or {}).get("execution_policy") or raw_params.get("execution_policy") or "").strip()
            d["operator_reported"] = bool((int_obj or {}).get("operator_reported", False))
            d["independently_verified"] = bool((int_obj or {}).get("independently_verified", False))
            d["manual_mode"] = _classify_manual_mode(d, raw_params)
            sim_raw = raw_params.pop("simulated_location", None)
            lp_raw = raw_params.pop("location_provenance", None)
            res_raw = raw_params.pop("residual_location_state_possible", None)
            retro_raw = raw_params.pop("retrospective", False)
            d["retrospective"] = bool(retro_raw)
            m_sha_raw = raw_params.pop("mission_sha256", "")
            d["mission_sha256"] = str(m_sha_raw).strip() if isinstance(m_sha_raw, str) else ""
            rt_raw = raw_params.pop("runtime_identity", None)
            d["runtime_identity"] = (
                _normalise_runtime_identity(
                    rt_raw,
                    default_node_id=str(d.get("execution_host_id") or "").strip(),
                    fill_local_defaults=False,
                )
                if isinstance(rt_raw, dict)
                else None
            )
            d["device_os_version"] = str(raw_params.get("device_os_version") or "").strip()
            d["device_os_version_source"] = str(raw_params.get("device_os_version_source") or "").strip()
            d["observed_app_version"] = str(raw_params.get("observed_app_version") or d.get("app_version") or "").strip()
            d["observed_app_version_source"] = str(raw_params.get("observed_app_version_source") or "").strip()
            d["observed_at_utc"] = str(raw_params.get("observed_at_utc") or "").strip()
            d["android_release"] = (
                "" if str(d.get("device_platform") or "").strip().lower() == "ios"
                else str(raw_params.get("android_release") or "").strip()
            )
            d["retry_count"] = _safe_nonneg_int(raw_params.get("retry_count"), default=0)
            d["version_decision_mode"] = str(raw_params.get("version_decision_mode") or "").strip()
            d["observation_label"] = str(raw_params.get("observation_label") or "").strip()
            d["is_os_derived"] = bool(raw_params.get("is_os_derived", False))
            d["remembered_exception_id"] = str(raw_params.get("remembered_exception_id") or "").strip()
            d["parent_scenario_run_id"] = str(raw_params.get("parent_scenario_run_id") or "").strip()
            d["exploratory_exception_scope"] = str(raw_params.get("exploratory_exception_scope") or "").strip()
            _vd_raw = raw_params.get("version_decision") if isinstance(raw_params.get("version_decision"), dict) else {}
            d["pinned_version"] = str(
                raw_params.get("pinned_version")
                or raw_params.get("supported_version")
                or _vd_raw.get("pinned_version")
                or ""
            ).strip()
            if "cancelled" in raw_params and raw_params["cancelled"] is not None:
                d["cancelled"] = bool(raw_params["cancelled"])
            else:
                d["cancelled"] = str(d.get("run_outcome") or "").strip().lower() in {"cancelled", "canceled"}
            if "partial_completion" in raw_params and raw_params["partial_completion"] is not None:
                d["partial_completion"] = bool(raw_params["partial_completion"])
            else:
                d["partial_completion"] = str(d.get("run_outcome") or "").strip().lower() in {"partial", "partial_completion"}
            sim_loc, loc_prov, residual_poss = _normalise_location_provenance(
                app_id=str(d.get("app_id") or ""),
                action_id=str(d.get("action_id") or ""),
                parameters=raw_params,
                explicit_simulated_location=sim_raw,
                explicit_location_provenance=lp_raw,
                explicit_residual_possible=res_raw,
                row_data=d,
            )
            d["simulated_location"] = sim_loc
            d["simulated_location_label"] = SIMULATED_LOCATION_LABEL if sim_loc else ""
            d["location_provenance"] = loc_prov
            d["residual_location_state_possible"] = residual_poss
            d["parameters"] = raw_params
        else:
            d["device_snapshot"] = None
            d["synthetic_provenance"] = None
            d["retrospective"] = False
            d["mission_sha256"] = ""
            d["runtime_identity"] = None
            d["device_os_version"] = ""
            d["device_os_version_source"] = ""
            d["observed_app_version"] = str(d.get("app_version") or "").strip()
            d["observed_app_version_source"] = ""
            d["observed_at_utc"] = ""
            d["android_release"] = ""
            d["retry_count"] = 0
            d["version_decision_mode"] = ""
            d["observation_label"] = ""
            d["is_os_derived"] = False
            d["remembered_exception_id"] = ""
            d["parent_scenario_run_id"] = ""
            d["exploratory_exception_scope"] = ""
            d["pinned_version"] = ""
            d["cancelled"] = str(d.get("run_outcome") or "").strip().lower() in {"cancelled", "canceled"}
            d["partial_completion"] = str(d.get("run_outcome") or "").strip().lower() in {"partial", "partial_completion"}
            sim_loc, loc_prov, residual_poss = _normalise_location_provenance(
                app_id=str(d.get("app_id") or ""),
                action_id=str(d.get("action_id") or ""),
                parameters={},
                row_data=d,
            )
            d["simulated_location"] = sim_loc
            d["simulated_location_label"] = SIMULATED_LOCATION_LABEL if sim_loc else ""
            d["location_provenance"] = loc_prov
            d["residual_location_state_possible"] = residual_poss
            d["intervention"] = None
            d["intervention_id"] = ""
            d["intervention_kind"] = ""
            d["recovery_of_node_id"] = ""
            d["related_entry_id"] = ""
            d["skip_reason"] = ""
            d["skipped_by_node_id"] = ""
            d["intervention_operator"] = ""
            d["intervention_note"] = ""
            d["execution_policy"] = ""
            d["operator_reported"] = False
            d["independently_verified"] = False
            d["manual_mode"] = _classify_manual_mode(d, {})
            d["parameters"] = {}
    d["occurred_at"] = str(d.get("started_at") or d.get("recorded_at") or "")
    ev_text = d.pop("evidence_refs_json", "[]")
    d["evidence_refs"] = [] if (not ev_text or ev_text == "[]") else _safe_json_loads(ev_text, [])
    rel_text = d.pop("relations_json", "[]")
    d["relations"] = [] if (not rel_text or rel_text == "[]") else _safe_json_loads(rel_text, [])
    d["retracted"] = bool(d.get("retracted", 0))
    d["revision_n"] = int(d.get("revision_n") or 1)
    d["root_entry_id"] = str(d.get("root_entry_id") or d.get("amends_entry_id") or d.get("id") or "")
    d["supersedes_entry_id"] = str(d.get("supersedes_entry_id") or "")
    d["origin_class"] = str(d.get("origin_class") or _default_origin_class(str(d.get("entry_kind") or "")))
    d["truth_domain"] = str(d.get("truth_domain") or _default_truth_domain(str(d.get("entry_kind") or "")))
    d["expected_artifact"] = str(d.get("expected_artifact") or "")
    d["media_descriptor"] = str(d.get("media_descriptor") or "")
    d["retraction_reason"] = str(d.get("retraction_reason") or "")
    d["provenance_dimensions"] = normalise_provenance_dimensions(d, raw_dimensions=pd_raw)
    d["epistemic_stages"] = derive_epistemic_stages(d)
    return d


def _latest_for_root(db: sqlite3.Connection, entry_id: str) -> sqlite3.Row:
    target = db.execute("SELECT * FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
    if not target:
        raise LookupError(f"Journal entry '{entry_id}' not found.")
    root_id = str(target["root_entry_id"] or target["amends_entry_id"] or target["id"])
    latest = db.execute(
        """SELECT * FROM journal_entries
           WHERE root_entry_id = ? OR id = ? OR amends_entry_id = ?
           ORDER BY revision_n DESC, seq DESC, id DESC
           LIMIT 1""",
        (root_id, root_id, root_id),
    ).fetchone()
    return latest or target


def _lookup_device_label(db: sqlite3.Connection, device_id: str, fallback: str = "") -> str:
    if not device_id:
        return fallback
    row = db.execute("SELECT alias, details FROM devices WHERE id = ?", (device_id,)).fetchone()
    if not row:
        return fallback or device_id
    alias = str(row["alias"] or "").strip()
    if alias:
        return alias
    det = _safe_json_loads(row["details"], {})
    return str(det.get("model") or fallback or device_id)


def _load_farm_device_env_rows(db: sqlite3.Connection) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    try:
        rows = db.execute("SELECT id, environment_kind, serial, connection_type FROM farm_devices").fetchall()
    except sqlite3.Error:
        return out
    for r in rows:
        did = str(r["id"] or "").strip()
        if not did:
            continue
        out[did] = {
            "environment_kind": str(r["environment_kind"] or "").strip().lower(),
            "serial": str(r["serial"] or "").strip(),
            "connection_type": str(r["connection_type"] or "").strip(),
        }
    return out


def _build_device_display_maps(db: sqlite3.Connection) -> tuple[list[dict[str, str]], dict[str, str], dict[str, str]]:
    """Return known_devices, device_display_map, and device_short_map using persistent aliases."""
    raw_rows = db.execute("SELECT id, serial, alias, details FROM devices ORDER BY alias ASC").fetchall()
    farm_env_rows = _load_farm_device_env_rows(db)
    parsed: list[dict[str, Any]] = []
    alias_counts: dict[str, int] = {}
    for r in raw_rows:
        did = str(r["id"] or "")
        farm_info = farm_env_rows.get(did) or {}
        serial = str(r["serial"] or farm_info.get("serial") or "").strip()
        alias = str(r["alias"] or "").strip()
        det = _safe_json_loads(r["details"], {})
        model = str(det.get("model") or "").strip()
        os_version = str(det.get("os_version") or det.get("android_version") or det.get("release") or "").strip()
        platform = str(det.get("platform") or "android").strip()
        transport = str(det.get("transport") or farm_info.get("connection_type") or "").strip()
        device_origin = str(det.get("device_origin") or "").strip().lower()
        origin_provenance = str(det.get("origin_provenance") or "").strip().lower()
        is_synthetic = bool(det.get("is_synthetic") or device_origin == "synthetic" or transport.casefold() == "simulated fixture")
        env_kind = str(det.get("device_environment") or farm_info.get("environment_kind") or "").strip().lower()
        base = alias or model or did
        parsed.append({
            "id": did,
            "serial": serial,
            "alias": alias or base,
            "base": base,
            "model": model,
            "os_version": os_version,
            "platform": platform,
            "transport": transport,
            "device_origin": device_origin,
            "origin_provenance": origin_provenance,
            "environment_kind": env_kind,
            "is_synthetic": is_synthetic,
            "is_emulator": det.get("is_emulator") if "is_emulator" in det else None,
        })
        ak = base.strip().lower()
        if ak:
            alias_counts[ak] = alias_counts.get(ak, 0) + 1

    known_devices: list[dict[str, Any]] = []
    display_map: dict[str, str] = {}
    short_map: dict[str, str] = {}
    for item in parsed:
        did = item["id"]
        base = item["base"]
        short_id = _short_device_id(did)
        collides = alias_counts.get(base.strip().lower(), 0) >= 2
        disp = f"{base} · ID {short_id}" if (collides and short_id) else base
        short_map[did] = short_id
        display_map[did] = disp
        env_resolved = infer_device_environment(
            serial=item["serial"],
            explicit=item["environment_kind"],
            device_id=did,
            transport=item["transport"],
            model=item["model"],
            is_emulator=item["is_emulator"],
            device_origin=item["device_origin"],
            origin_provenance=item["origin_provenance"],
            is_synthetic=item["is_synthetic"],
        )
        known_devices.append({
            "id": did,
            "alias": item["alias"],
            "label": base,
            "model": item["model"],
            "serial": item["serial"],
            "os_version": item["os_version"],
            "platform": item["platform"],
            "transport": item["transport"],
            "device_origin": item["device_origin"],
            "origin_provenance": item["origin_provenance"],
            "environment_kind": env_resolved,
            "device_environment": env_resolved,
            "is_synthetic": item["is_synthetic"],
            "is_emulator": item["is_emulator"],
            "short_id": short_id,
            "display_label": disp,
        })
    return known_devices, display_map, short_map


def _lookup_scenario_meta(db: sqlite3.Connection, scenario_run_id: str) -> dict[str, Any]:
    if not scenario_run_id:
        return {}
    row = db.execute(
        """SELECT sr.scenario_id, sr.scenario_revision,
                  COALESCE(rev.name, sc.name, '') AS scenario_name
             FROM scenario_runs sr
             LEFT JOIN scenario_revisions rev
               ON rev.scenario_id = sr.scenario_id AND rev.revision = sr.scenario_revision
             LEFT JOIN scenarios sc
               ON sc.id = sr.scenario_id
            WHERE sr.id = ?""",
        (scenario_run_id,),
    ).fetchone()
    if not row:
        return {}
    return {
        "scenario_id": str(row["scenario_id"] or ""),
        "scenario_name": str(row["scenario_name"] or ""),
        "scenario_revision": int(row["scenario_revision"] or 0),
    }


def _lookup_active_epoch(db: sqlite3.Connection, device_id: str) -> str:
    if not device_id:
        return ""
    row = db.execute(
        "SELECT id FROM device_epochs WHERE device_id = ? AND is_active = 1 ORDER BY epoch_number DESC LIMIT 1",
        (device_id,),
    ).fetchone()
    return str(row["id"] or "") if row else ""


def _lookup_session_name(db: sqlite3.Connection, session_id: str) -> str:
    if not session_id:
        return ""
    try:
        row = db.execute("SELECT name FROM canvas_recording_sessions WHERE id = ?", (session_id,)).fetchone()
        return str(row["name"] or "") if row else ""
    except sqlite3.Error:
        return ""


_SIBLING_KIND_BY_NAME: dict[str, str] = {
    "puma_gtl.log": "gtl_log",
    "puma_native_gtl.log": "gtl_log",
    "results.json": "results_json",
    "ledger.jsonl": "ledger_jsonl",
}


def _file_sha256_and_size(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _discover_and_clean_evidence_refs(
    raw_refs: Any,
    *,
    screenshot_path: str = "",
    gtl_log: str = "",
) -> tuple[list[dict[str, Any]], int | None, str]:
    """Strip bare run/ledger stubs, preserve full gtl_log, and discover real sibling artefacts on disk."""
    refs_in = list(raw_refs) if isinstance(raw_refs, list) else []
    out: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    scan_dirs: list[Path] = []
    detected_exit_code: int | None = None
    detected_error = ""

    def _register_file(fpath: Path, kind: str, extra: dict[str, Any] | None = None) -> None:
        nonlocal detected_exit_code, detected_error
        try:
            resolved = str(fpath.resolve())
        except OSError:
            return
        if resolved in seen_paths or not fpath.is_file():
            return
        seen_paths.add(resolved)
        item: dict[str, Any] = dict(extra or {})
        item["kind"] = kind
        item["path"] = str(fpath)
        item["filename"] = fpath.name
        try:
            sha, size = _file_sha256_and_size(fpath)
            item["sha256"] = sha
            item["byte_size"] = size
        except OSError:
            pass
        out.append(item)
        if fpath.name == "results.json":
            try:
                res_obj = json.loads(fpath.read_text(encoding="utf-8", errors="replace"))
                if isinstance(res_obj, dict):
                    if detected_exit_code is None and isinstance(res_obj.get("exit_code"), int):
                        detected_exit_code = int(res_obj["exit_code"])
                    if not detected_error and res_obj.get("error"):
                        detected_error = str(res_obj["error"])
                    if not detected_error and isinstance(res_obj.get("scenarios"), dict):
                        for sc_val in res_obj["scenarios"].values():
                            if isinstance(sc_val, dict) and sc_val.get("error"):
                                detected_error = str(sc_val["error"])
                                break
            except (OSError, ValueError, TypeError):
                pass

    if screenshot_path:
        shot_p = Path(screenshot_path)
        if shot_p.is_file():
            _register_file(shot_p, "screenshot")
            scan_dirs.append(shot_p.parent)
        else:
            out.append({"kind": "screenshot", "path": screenshot_path, "filename": shot_p.name})
            if shot_p.parent.is_dir():
                scan_dirs.append(shot_p.parent)

    for ref in refs_in:
        if not isinstance(ref, dict):
            continue
        kind = str(ref.get("kind") or "").strip().lower()
        rpath = str(ref.get("path") or "").strip()
        rtext = ref.get("text")
        rurl = str(ref.get("url") or "").strip()
        # Drop bare non-file metadata stubs (keep run_id/ledger_hash on their dedicated columns).
        if kind in {"run", "ledger"} and not rpath and not rtext and not rurl:
            continue
        if rpath:
            fp = Path(rpath)
            if fp.is_file():
                _register_file(fp, kind or "evidence", ref)
                if fp.parent not in scan_dirs:
                    scan_dirs.append(fp.parent)
            else:
                out.append(dict(ref))
        elif kind in {"device_file_receipt", "verified_file_binding", "independent_artefact", "independent_artifact"} and (ref.get("receipt_id") or ref.get("sha256")):
            out.append(dict(ref))
        elif rtext or rurl:
            out.append(dict(ref))

    if gtl_log:
        out.append({"kind": "gtl", "text": str(gtl_log)})

    seen_dirs: set[str] = set()
    for d in scan_dirs:
        try:
            dkey = str(d.resolve())
        except OSError:
            continue
        if dkey in seen_dirs or not d.is_dir():
            continue
        seen_dirs.add(dkey)
        for name, kind in _SIBLING_KIND_BY_NAME.items():
            cand = d / name
            if cand.is_file():
                _register_file(cand, kind)
        try:
            for xml_cand in sorted(d.glob("step-*.xml")):
                if xml_cand.is_file():
                    _register_file(xml_cand, "ui_xml")
        except OSError:
            pass

    return out, detected_exit_code, detected_error


def _build_device_snapshot(db: sqlite3.Connection, device_id: str) -> dict[str, Any] | None:
    """Capture an immutable point-in-time snapshot of a device's identity and clock calibration."""
    did = str(device_id or "").strip()
    if not did:
        return None
    try:
        row = db.execute("SELECT id, serial, alias, details FROM devices WHERE id = ?", (did,)).fetchone()
    except sqlite3.Error:
        return None
    farm_env_rows = _load_farm_device_env_rows(db)
    farm_info = farm_env_rows.get(did) or {}
    if not row:
        if not farm_info:
            return None
        serial = farm_info.get("serial", "")
        transport = farm_info.get("connection_type", "")
        env_kind = farm_info.get("environment_kind", "")
        is_emu = _is_virtual_device_indicator(serial=serial, device_id=did, transport=transport)
        dev_env = infer_device_environment(
            serial=serial,
            explicit=env_kind,
            device_id=did,
            transport=transport,
        )
        return {
            "device_id": did,
            "alias": "",
            "model": "",
            "manufacturer": "",
            "android_version": "",
            "device_environment": dev_env,
            "is_emulator": is_emu,
            "clock_offset_ms": None,
            "timezone": "",
            "clock_measured_at": "",
            "clock_source": "",
        }
    serial = str(row["serial"] or farm_info.get("serial") or "").strip()
    det = _safe_json_loads(row["details"], {})
    alias = str(row["alias"] or "").strip()
    model = str(det.get("model") or "").strip()
    manufacturer = str(det.get("manufacturer") or "").strip()
    transport = str(det.get("transport") or farm_info.get("connection_type") or "").strip()
    device_origin = str(det.get("device_origin") or "").strip().lower()
    origin_provenance = str(det.get("origin_provenance") or "").strip().lower()
    is_synthetic = bool(det.get("is_synthetic") or device_origin == "synthetic" or transport.casefold() == "simulated fixture")
    is_emu = _is_virtual_device_indicator(
        serial=serial,
        device_id=did,
        transport=transport,
        model=model,
        is_emulator=det.get("is_emulator"),
    )
    explicit_env = str(det.get("device_environment") or farm_info.get("environment_kind") or "").strip()
    dev_env = infer_device_environment(
        serial=serial,
        explicit=explicit_env,
        device_id=did,
        transport=transport,
        model=model,
        is_emulator=det.get("is_emulator"),
        device_origin=device_origin,
        origin_provenance=origin_provenance,
        is_synthetic=is_synthetic,
    )
    android_version = str(
        det.get("android_version") or det.get("os_version") or det.get("android") or det.get("release") or ""
    ).strip()
    manual_tz = str(det.get("manual_timezone") or "").strip()
    manual_offset = det.get("manual_clock_offset_ms")
    manual_iso = str(det.get("manual_clock_iso") or "").strip()
    adb_tz = str(det.get("timezone") or "").strip()
    adb_offset = det.get("clock_offset_ms")
    has_manual = manual_offset is not None or bool(manual_tz) or bool(manual_iso)
    if has_manual:
        clock_source = "manual"
        tz_val = manual_tz or adb_tz
        if isinstance(manual_offset, (int, float)) and not isinstance(manual_offset, bool):
            off_val: int | None = int(manual_offset)
        elif isinstance(adb_offset, (int, float)) and not isinstance(adb_offset, bool):
            off_val = int(adb_offset)
        else:
            off_val = None
        measured_at = str(det.get("clock_observed_utc") or manual_iso or det.get("clock_measured_at") or "").strip()
    elif adb_offset is not None or adb_tz or det.get("clock_source") == "adb":
        clock_source = "adb"
        tz_val = adb_tz
        off_val = int(adb_offset) if isinstance(adb_offset, (int, float)) and not isinstance(adb_offset, bool) else None
        measured_at = str(det.get("clock_observed_utc") or det.get("clock_measured_at") or "").strip()
    else:
        clock_source = ""
        tz_val = ""
        off_val = None
        measured_at = ""
    return {
        "device_id": did,
        "alias": alias,
        "model": model,
        "manufacturer": manufacturer,
        "android_version": android_version,
        "device_environment": dev_env,
        "is_emulator": is_emu,
        "clock_offset_ms": off_val,
        "timezone": tz_val,
        "clock_measured_at": measured_at,
        "clock_source": clock_source,
    }


def _build_device_clock_map(db: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    clock_map: dict[str, dict[str, Any]] = {}
    try:
        rows = db.execute("SELECT id, details FROM devices").fetchall()
    except sqlite3.Error:
        return clock_map
    for r in rows:
        did = str(r["id"] or "")
        det = _safe_json_loads(r["details"], {})
        manual_tz = str(det.get("manual_timezone") or "").strip()
        manual_offset = det.get("manual_clock_offset_ms")
        manual_iso = str(det.get("manual_clock_iso") or "").strip()
        adb_tz = str(det.get("timezone") or "").strip()
        adb_offset = det.get("clock_offset_ms")
        has_manual = manual_offset is not None or bool(manual_tz) or bool(manual_iso)
        if has_manual:
            source = "manual"
            tz_val = manual_tz or adb_tz
            off_val = int(manual_offset) if isinstance(manual_offset, (int, float)) and not isinstance(manual_offset, bool) else (
                int(adb_offset) if isinstance(adb_offset, (int, float)) and not isinstance(adb_offset, bool) else None
            )
        elif adb_offset is not None or adb_tz or det.get("clock_source") == "adb":
            source = "adb"
            tz_val = adb_tz
            off_val = int(adb_offset) if isinstance(adb_offset, (int, float)) and not isinstance(adb_offset, bool) else None
        else:
            source = ""
            tz_val = ""
            off_val = None
        clock_map[did] = {
            "source": source,
            "timezone": tz_val,
            "offset_ms": off_val,
        }
    return clock_map


def _device_env_map_from_known_devices(devices_list: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    env_map: dict[str, dict[str, Any]] = {}
    for dev in devices_list or []:
        did = str(dev.get("id") or "").strip()
        if not did:
            continue
        serial = str(dev.get("serial") or "").strip()
        transport = str(dev.get("transport") or "").strip()
        model = str(dev.get("model") or "").strip()
        device_origin = str(dev.get("device_origin") or "").strip().lower()
        origin_provenance = str(dev.get("origin_provenance") or "").strip().lower()
        is_synthetic = bool(dev.get("is_synthetic"))
        is_emu = _is_virtual_device_indicator(
            serial=serial,
            device_id=did,
            transport=transport,
            model=model,
            is_emulator=dev.get("is_emulator"),
        )
        explicit_env = str(dev.get("device_environment") or dev.get("environment_kind") or "").strip().lower()
        env = infer_device_environment(
            serial=serial,
            explicit=explicit_env,
            device_id=did,
            transport=transport,
            model=model,
            is_emulator=True if is_emu else dev.get("is_emulator"),
            device_origin=device_origin,
            origin_provenance=origin_provenance,
            is_synthetic=is_synthetic,
        )
        env_map[did] = {"serial": serial, "device_environment": env, "is_emulator": is_emu}
    return env_map


def _build_run_step_lookup(db: sqlite3.Connection, entries: list[dict[str, Any]]) -> dict[tuple[str, str], dict[str, Any]]:
    """Map ``(scenario_run_id, node_id)`` to 1-based ``step_index``, 0-based ``stage_index``, and scenario metadata."""
    srun_ids = sorted({
        str(item.get("scenario_run_id") or "").strip()
        for item in (entries or [])
        if str(item.get("scenario_run_id") or "").strip()
    })
    if not srun_ids:
        return {}
    lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for i in range(0, len(srun_ids), 200):
        chunk = srun_ids[i : i + 200]
        ph = ",".join("?" for _ in chunk)
        try:
            rows = db.execute(
                f"""SELECT sr.id, sr.scenario_id,
                           COALESCE(rev.name, sc.name, '') AS scenario_name,
                           COALESCE(rev.body, sc.body, '{{}}') AS scenario_body
                      FROM scenario_runs sr
                      LEFT JOIN scenario_revisions rev
                        ON rev.scenario_id = sr.scenario_id AND rev.revision = sr.scenario_revision
                      LEFT JOIN scenarios sc
                        ON sc.id = sr.scenario_id
                     WHERE sr.id IN ({ph})""",
                chunk,
            ).fetchall()
        except sqlite3.Error:
            return lookup
        for r in rows:
            srun_id = str(r["id"] or "").strip()
            scn_id = str(r["scenario_id"] or "").strip()
            scn_name = str(r["scenario_name"] or "").strip()
            body = _safe_json_loads(r["scenario_body"], {})
            nodes = body.get("nodes") if isinstance(body, dict) and isinstance(body.get("nodes"), list) else []
            step_idx = 0
            for node in nodes:
                if not isinstance(node, dict):
                    continue
                nid = str(node.get("id") or "").strip()
                if not nid:
                    continue
                if node.get("kind") in (None, "", "action", "blueprint", "check", "manual"):
                    stage_idx = step_idx
                    step_idx += 1
                    cur_step = step_idx
                else:
                    stage_idx = None
                    cur_step = None
                lookup[(srun_id, nid)] = {
                    "step_index": cur_step,
                    "stage_index": stage_idx,
                    "scenario_id": scn_id,
                    "scenario_name": scn_name,
                    "action_label": str(node.get("label") or "").strip(),
                }
            lookup[(srun_id, "")] = {
                "step_index": None,
                "stage_index": None,
                "scenario_id": scn_id,
                "scenario_name": scn_name,
                "action_label": "",
            }
    return lookup


def _annotate_run_step_linkage(entries: list[dict[str, Any]], step_lookup: dict[tuple[str, str], dict[str, Any]] | None = None) -> None:
    """Ensure automated entries expose consistent run_id, scenario_id, scenario_name, step_id, step_index, and stage_index."""
    smap = step_lookup or {}
    for item in entries:
        srun_id = str(item.get("scenario_run_id") or "").strip()
        node_id = str(item.get("node_id") or item.get("step_id") or "").strip()
        if not item.get("run_id") and srun_id:
            item["run_id"] = srun_id
        meta = smap.get((srun_id, node_id)) or smap.get((srun_id, "")) or {}
        if not item.get("scenario_id") and meta.get("scenario_id"):
            item["scenario_id"] = meta["scenario_id"]
        if not item.get("scenario_name") and meta.get("scenario_name"):
            item["scenario_name"] = meta["scenario_name"]
        item["step_id"] = node_id
        if "step_index" not in item or item.get("step_index") is None:
            item["step_index"] = meta.get("step_index")
        if "stage_index" not in item or item.get("stage_index") is None:
            item["stage_index"] = meta.get("stage_index")


def _annotate_provenance_dimensions(entries: list[dict[str, Any]], env_map: dict[str, dict[str, Any]]) -> None:
    for item in entries:
        did = str(item.get("device_id") or "").strip()
        info = env_map.get(did) or {}
        existing_pd = item.get("provenance_dimensions") if isinstance(item.get("provenance_dimensions"), dict) else None
        raw_pd = dict(existing_pd) if existing_pd else None
        # Only pass device_environment_hint if existing snapshot/entry doesn't already pin a stronger value
        # (infer_device_environment still enforces virtual for emulator-* serials).
        hint = str(info.get("device_environment") or "")
        if raw_pd and raw_pd.get("device_environment") not in (None, "", "unknown") and not info.get("is_emulator"):
            hint = str(raw_pd.get("device_environment"))
        dims = normalise_provenance_dimensions(
            item,
            raw_dimensions=raw_pd,
            device_serial=str(info.get("serial") or ""),
            device_environment_hint=hint,
            is_emulator_hint=True if info.get("is_emulator") else None,
        )
        item["provenance_dimensions"] = dims
        item["device_environment"] = dims["device_environment"]
        item["epistemic_stages"] = derive_epistemic_stages(item)


def _lifecycle_row_to_dict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    raw_details = d.pop("details_json", "{}")
    d["details"] = _safe_json_loads(raw_details, {})
    return d


def append_environment_lifecycle_event(
    *,
    event_type: str,
    run_id: str = "",
    device_id: str = "",
    device_serial: str = "",
    device_environment: str = "",
    previous_epoch_id: str = "",
    environment_epoch_id: str = "",
    clock_offset_ms: int | None = None,
    device_time_utc: str = "",
    host_time_utc: str = "",
    snapshot_name: str = "",
    details: dict[str, Any] | None = None,
    event_id: str = "",
    created_at: str = "",
) -> dict[str, Any]:
    """Append an immutable environment lifecycle event and guard against stale epochs/clocks."""
    norm_type = str(event_type or "").strip().lower()
    if norm_type not in VALID_LIFECYCLE_EVENT_TYPES:
        raise ValueError(
            f"Unsupported lifecycle event_type {event_type!r}. "
            f"Choose one of: {', '.join(sorted(VALID_LIFECYCLE_EVENT_TYPES))}."
        )
    did = str(device_id or "").strip()
    serial = str(device_serial or "").strip()
    prev_ep = str(previous_epoch_id or "").strip()
    new_ep = str(environment_epoch_id or "").strip()
    dev_time = str(device_time_utc or "").strip()
    host_time = str(host_time_utc or "").strip()
    snap = str(snapshot_name or "").strip()
    det = dict(details) if isinstance(details, dict) else {}

    if clock_offset_ms is not None:
        if isinstance(clock_offset_ms, bool) or not isinstance(clock_offset_ms, (int, float)):
            raise ValueError("clock_offset_ms must be an integer millisecond offset or None.")
        norm_offset: int | None = int(clock_offset_ms)
    else:
        norm_offset = None

    with wb.transaction() as db:
        ensure_schema(db)
        if did and not serial:
            drow = db.execute("SELECT serial FROM devices WHERE id = ?", (did,)).fetchone()
            if drow and drow["serial"]:
                serial = str(drow["serial"]).strip()

        norm_env = infer_device_environment(
            serial=serial,
            explicit=str(device_environment or "").strip(),
            device_id=did,
        )

        # Look up the most recent lifecycle event for this device to enforce epoch monotonicity on restore.
        last_row = None
        if did:
            last_row = db.execute(
                "SELECT * FROM environment_lifecycle_events WHERE device_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (did,),
            ).fetchone()
        elif serial:
            last_row = db.execute(
                "SELECT * FROM environment_lifecycle_events WHERE device_serial = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                (serial,),
            ).fetchone()

        if norm_type == "snapshot_restored":
            if not new_ep:
                raise ValueError("snapshot_restored requires a new non-empty environment_epoch_id.")
            if prev_ep and new_ep == prev_ep:
                raise ValueError(
                    f"snapshot_restored cannot reuse previous_epoch_id {prev_ep!r}; allocate a new epoch ID."
                )
            if last_row is not None:
                last_ep = str(last_row["environment_epoch_id"] or "").strip()
                if not prev_ep and last_ep:
                    prev_ep = last_ep
                if last_ep and new_ep == last_ep:
                    raise ValueError(
                        f"snapshot_restored cannot reuse active epoch {last_ep!r}; allocate a new epoch ID."
                    )
            if det.get("copied_clock_offset") is True or det.get("stale_clock_offset") is True or det.get("clock_measured_fresh") is False:
                raise ValueError(
                    "snapshot_restored cannot reuse a stale copied clock_offset_ms; re-measure the device clock in the new epoch."
                )
            if norm_offset is not None and last_row is not None and last_row["clock_offset_ms"] is not None:
                last_off = int(last_row["clock_offset_ms"])
                last_dev_time = str(last_row["device_time_utc"] or "").strip()
                if (
                    norm_offset == last_off
                    and det.get("fresh_clock_measurement") is not True
                    and (not dev_time or dev_time == last_dev_time)
                ):
                    raise ValueError(
                        "snapshot_restored appears to copy a stale clock_offset_ms without a fresh device_time_utc measurement."
                    )

        eid = str(event_id or f"elc-{uuid.uuid4().hex[:14]}").strip()
        ts = str(created_at or _now()).strip()
        db.execute(
            """INSERT INTO environment_lifecycle_events (
                 event_id, run_id, device_id, device_serial, device_environment,
                 event_type, previous_epoch_id, environment_epoch_id,
                 clock_offset_ms, device_time_utc, host_time_utc,
                 snapshot_name, details_json, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                eid,
                str(run_id or "").strip(),
                did,
                serial,
                norm_env,
                norm_type,
                prev_ep,
                new_ep,
                norm_offset,
                dev_time,
                host_time,
                snap,
                json.dumps(det, ensure_ascii=False, sort_keys=True, default=str),
                ts,
            ),
        )
        saved = db.execute("SELECT * FROM environment_lifecycle_events WHERE event_id = ?", (eid,)).fetchone()
        out = _lifecycle_row_to_dict(saved)

    _append_ledger_event("env_lifecycle", {
        "event_id": out["event_id"],
        "run_id": out["run_id"],
        "device_id": out["device_id"],
        "device_environment": out["device_environment"],
        "event_type": out["event_type"],
        "previous_epoch_id": out["previous_epoch_id"],
        "environment_epoch_id": out["environment_epoch_id"],
        "clock_offset_ms": out["clock_offset_ms"],
        "snapshot_name": out["snapshot_name"],
        "created_at": out["created_at"],
    })
    return out


def list_environment_lifecycle_events(
    *,
    run_id: str = "",
    run_ids: list[str] | None = None,
    device_id: str = "",
    device_serial: str = "",
    environment_epoch_id: str = "",
    event_type: str = "",
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Query the append-only environment lifecycle events ledger."""
    clauses: list[str] = []
    binds: list[Any] = []
    clean_rids = [str(r).strip() for r in (run_ids or []) if str(r).strip()]
    if run_id and str(run_id).strip():
        clean_rids = list(dict.fromkeys([str(run_id).strip(), *clean_rids]))
    if len(clean_rids) == 1:
        clauses.append("run_id = ?")
        binds.append(clean_rids[0])
    elif len(clean_rids) > 1:
        ph = ",".join("?" for _ in clean_rids)
        clauses.append(f"run_id IN ({ph})")
        binds.extend(clean_rids)
    if device_id and str(device_id).strip():
        clauses.append("device_id = ?")
        binds.append(str(device_id).strip())
    if device_serial and str(device_serial).strip():
        clauses.append("device_serial = ?")
        binds.append(str(device_serial).strip())
    if environment_epoch_id and str(environment_epoch_id).strip():
        clauses.append("environment_epoch_id = ?")
        binds.append(str(environment_epoch_id).strip())
    if event_type and str(event_type).strip():
        clauses.append("event_type = ?")
        binds.append(str(event_type).strip().lower())
    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    limit_sql = f"LIMIT {max(1, int(limit))}" if limit and int(limit) > 0 else ""
    with wb.transaction() as db:
        ensure_schema(db)
        rows = db.execute(
            f"SELECT * FROM environment_lifecycle_events {where_sql} ORDER BY created_at ASC, rowid ASC {limit_sql}",
            binds,
        ).fetchall()
    return [_lifecycle_row_to_dict(r) for r in rows]


def attach_expected_outcomes(
    run_id: str,
    *,
    manifest_sha256: str,
    scenario_id: str = "",
    expected_outcomes_path: str = "",
    expected_outcomes_json: dict[str, Any] | str | None = None,
    negative_space_json: dict[str, Any] | str | None = None,
) -> dict[str, Any]:
    """Attach hash-locked expected-outcomes metadata to a run without bloating journal_entries."""
    clean_run_id = str(run_id or "").strip()
    if not clean_run_id:
        raise ValueError("run_id must be a non-empty string.")
    norm_sha = str(manifest_sha256 or "").strip().lower()
    if not _HEX64_RE.fullmatch(norm_sha):
        raise ValueError("manifest_sha256 must be a 64-character lowercase hexadecimal SHA-256 digest.")

    if isinstance(expected_outcomes_json, str):
        manifest_obj = _safe_json_loads(expected_outcomes_json, {})
    elif isinstance(expected_outcomes_json, dict):
        manifest_obj = dict(expected_outcomes_json)
    else:
        manifest_obj = {}
    if manifest_obj:
        from puma_canvas.expected_outcomes import verify_manifest_integrity
        verify_manifest_integrity(manifest_obj, norm_sha, raise_on_mismatch=True)

    if isinstance(negative_space_json, str):
        neg_obj = _safe_json_loads(negative_space_json, {})
    elif isinstance(negative_space_json, dict):
        neg_obj = dict(negative_space_json)
    else:
        neg_obj = {}

    now_iso = _now()
    with wb.transaction() as db:
        ensure_schema(db)
        existing = db.execute(
            "SELECT * FROM run_expected_outcomes WHERE run_id = ?",
            (clean_run_id,),
        ).fetchone()
        if existing is not None:
            existing_sha = str(existing["manifest_sha256"] or "").strip().lower()
            if existing_sha != norm_sha:
                raise ConflictError(
                    f"Run '{clean_run_id}' is already locked to expected_outcomes_manifest_sha256 {existing_sha}."
                )
            merged_manifest = manifest_obj if manifest_obj else _safe_json_loads(existing["expected_outcomes_json"], {})
            merged_neg = neg_obj if neg_obj else _safe_json_loads(existing["negative_space_json"], {})
            merged_path = str(expected_outcomes_path or existing["expected_outcomes_path"] or "").strip()
            merged_sc = str(scenario_id or existing["scenario_id"] or "").strip()
            db.execute(
                """UPDATE run_expected_outcomes
                      SET scenario_id = ?, expected_outcomes_path = ?,
                          expected_outcomes_json = ?, negative_space_json = ?, updated_at = ?
                    WHERE run_id = ?""",
                (
                    merged_sc,
                    merged_path,
                    json.dumps(merged_manifest, ensure_ascii=False, sort_keys=True, default=str),
                    json.dumps(merged_neg, ensure_ascii=False, sort_keys=True, default=str),
                    now_iso,
                    clean_run_id,
                ),
            )
        else:
            db.execute(
                """INSERT INTO run_expected_outcomes (
                     run_id, scenario_id, manifest_sha256, expected_outcomes_path,
                     expected_outcomes_json, negative_space_json, created_at, updated_at
                   ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    clean_run_id,
                    str(scenario_id or "").strip(),
                    norm_sha,
                    str(expected_outcomes_path or "").strip(),
                    json.dumps(manifest_obj, ensure_ascii=False, sort_keys=True, default=str),
                    json.dumps(neg_obj, ensure_ascii=False, sort_keys=True, default=str),
                    now_iso,
                    now_iso,
                ),
            )
        saved = db.execute("SELECT * FROM run_expected_outcomes WHERE run_id = ?", (clean_run_id,)).fetchone()
    return _expected_outcomes_row_to_dict(saved)


def _expected_outcomes_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "run_id": str(row["run_id"] or ""),
        "scenario_id": str(row["scenario_id"] or ""),
        "expected_outcomes_manifest_sha256": str(row["manifest_sha256"] or ""),
        "manifest_sha256": str(row["manifest_sha256"] or ""),
        "expected_outcomes_path": str(row["expected_outcomes_path"] or ""),
        "expected_outcomes_json": _safe_json_loads(row["expected_outcomes_json"], {}),
        "negative_space_json": _safe_json_loads(row["negative_space_json"], {}),
        "created_at": str(row["created_at"] or ""),
        "updated_at": str(row["updated_at"] or ""),
    }


def get_expected_outcomes(run_id: str) -> dict[str, Any] | None:
    """Return attached hash-locked expected-outcomes metadata for ``run_id``, or None."""
    clean_run_id = str(run_id or "").strip()
    if not clean_run_id:
        return None
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM run_expected_outcomes WHERE run_id = ?", (clean_run_id,)).fetchone()
    return _expected_outcomes_row_to_dict(row) if row is not None else None


def get_expected_outcomes_batch(run_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch expected-outcomes rows for multiple runs in a single SQLite query."""
    clean_ids = list(dict.fromkeys(str(rid or "").strip() for rid in (run_ids or []) if str(rid or "").strip()))
    if not clean_ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    with wb.transaction() as db:
        ensure_schema(db)
        for start in range(0, len(clean_ids), 500):
            chunk = clean_ids[start : start + 500]
            placeholders = ", ".join("?" for _ in chunk)
            rows = db.execute(
                f"SELECT * FROM run_expected_outcomes WHERE run_id IN ({placeholders})",
                chunk,
            ).fetchall()
            for row in rows:
                parsed = _expected_outcomes_row_to_dict(row)
                rid = str(parsed.get("run_id") or row["run_id"] or "").strip()
                if rid:
                    out[rid] = parsed
    return out


def get_entry(entry_id: str) -> dict[str, Any]:
    """Return a single hydrated Journal entry with provenance and simulated-location metadata."""
    return get_entry_inspector_metadata(entry_id)["entry"]


def get_entry_inspector_metadata(entry_id: str) -> dict[str, Any]:
    """Fetch inspector-side detail (provenance, expected outcomes, lifecycle events) for one entry."""
    eid = str(entry_id or "").strip()
    if not eid:
        raise ValueError("entry_id is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        latest = _latest_for_root(db, eid)
        root_id = str(latest["root_entry_id"] or latest["amends_entry_id"] or latest["id"])
        lineage_rows = _fetch_lineages(db, [root_id])
        rel_rows = _fetch_relationships_for_roots(db, [root_id])
        devices_list, display_map, short_map = _build_device_display_maps(db)
        clock_map = _build_device_clock_map(db)
        step_lookup = _build_run_step_lookup(db, lineage_rows)
    hydrated = _hydrate_with_amendments(
        lineage_rows,
        relationships=rel_rows,
        device_display_map=display_map,
        device_short_map=short_map,
    )
    if not hydrated:
        raise LookupError(f"Journal entry '{entry_id}' not found.")
    _annotate_device_clock(hydrated, clock_map)
    _annotate_provenance_dimensions(hydrated, _device_env_map_from_known_devices(devices_list))
    _annotate_run_step_linkage(hydrated, step_lookup)
    entry = hydrated[0]
    run_id = str(entry.get("scenario_run_id") or entry.get("run_id") or "").strip()
    device_id = str(entry.get("device_id") or "").strip()
    eo = get_expected_outcomes(run_id) if run_id else None
    lifecycle = (
        list_environment_lifecycle_events(run_id=run_id)
        if run_id
        else (list_environment_lifecycle_events(device_id=device_id) if device_id else [])
    )
    return {
        "entry": entry,
        "provenance_dimensions": entry["provenance_dimensions"],
        "expected_outcomes": eo,
        "environment_lifecycle_events": lifecycle,
    }


def _annotate_device_clock(entries: list[dict[str, Any]], clock_map: dict[str, dict[str, Any]]) -> None:
    from datetime import timedelta
    for item in entries:
        snap = item.get("device_snapshot") if isinstance(item.get("device_snapshot"), dict) else None
        if snap is not None:
            off_ms = snap.get("clock_offset_ms")
            tz_val = str(snap.get("timezone") or "")
            source = str(snap.get("clock_source") or "")
            measured_at = str(snap.get("clock_measured_at") or "")
        else:
            did = str(item.get("device_id") or "")
            info = clock_map.get(did) or {"source": "", "timezone": "", "offset_ms": None}
            off_ms = info.get("offset_ms")
            tz_val = str(info.get("timezone") or "")
            source = str(info.get("source") or "")
            measured_at = ""
        reported = ""
        if off_ms is not None and not isinstance(off_ms, bool):
            base_dt = _parse_iso(str(item.get("started_at") or item.get("recorded_at") or ""))
            if base_dt is not None:
                reported = (base_dt + timedelta(milliseconds=int(off_ms))).isoformat(timespec="milliseconds")
        item["device_reported_at"] = reported
        item["device_timezone"] = tz_val
        item["device_clock_offset_ms"] = int(off_ms) if isinstance(off_ms, (int, float)) and not isinstance(off_ms, bool) else None
        item["device_clock_source"] = source
        if measured_at:
            item["device_clock_measured_at"] = measured_at


def get_run_logs(scenario_run_id: str) -> dict[str, Any]:
    """Return persisted run log text and summary metadata for one scenario run."""
    srun_id = str(scenario_run_id or "").strip()
    if not srun_id:
        raise ValueError("scenario_run_id is required.")
    with wb.transaction() as db:
        row = db.execute(
            "SELECT id, state, summary, started_at, ended_at, log_text FROM scenario_runs WHERE id = ?",
            (srun_id,),
        ).fetchone()
        if not row:
            raise LookupError(f"Scenario run '{srun_id}' not found.")
        cnt_row = db.execute(
            "SELECT COUNT(*) FROM scenario_node_runs WHERE scenario_run_id = ?",
            (srun_id,),
        ).fetchone()
    return {
        "ok": True,
        "scenario_run_id": str(row["id"] or ""),
        "state": str(row["state"] or ""),
        "summary": str(row["summary"] or ""),
        "started_at": str(row["started_at"] or ""),
        "ended_at": str(row["ended_at"] or ""),
        "log_text": str(row["log_text"] or ""),
        "node_count": int(cnt_row[0] or 0) if cnt_row else 0,
    }


def record_automated_action(
    *,
    scenario_run_id: str = "",
    run_id: str = "",
    node_id: str = "",
    attempt_index: int = 1,
    device_id: str = "",
    device_label: str = "",
    device_epoch_id: str = "",
    device_snapshot: dict[str, Any] | None = None,
    synthetic_provenance: dict[str, Any] | None = None,
    target_device_id: str = "",
    target_device_label: str = "",
    scenario_id: str = "",
    scenario_name: str = "",
    scenario_revision: int = 0,
    session_id: str = "",
    session_name: str = "",
    app_id: str = "",
    app_name: str = "",
    app_package: str = "",
    app_version: str = "",
    action_id: str = "",
    action_label: str = "",
    intended_activity: str = "",
    parameters: dict[str, Any] | None = None,
    started_at: str = "",
    finished_at: str = "",
    state: str = "",
    execution_outcome: str = "",
    exit_code: int | None = None,
    evidence_refs: list[dict[str, Any]] | None = None,
    error: str = "",
    source_key: str = "",
    origin_class: str = "",
    truth_domain: str = "",
    expected_artifact: str = "",
    media_descriptor: str = "",
    provenance_dimensions: dict[str, Any] | None = None,
    device_environment: str = "",
    device_serial: str = "",
    execution_host_id: str = "",
    device_platform: str = "",
    correlation_id: str = "",
    source_occurred_at: str = "",
    controller_received_at: str = "",
    source_monotonic_seq: int | None = None,
    clock_offset_ms: int | None = None,
    clock_uncertainty_ms: int | None = None,
    payload_sha256: str = "",
    mission_sha256: str = "",
    runtime_identity: dict[str, Any] | None = None,
    device_os_version: str = "",
    device_os_version_source: str = "",
    observed_app_version: str = "",
    observed_app_version_source: str = "",
    observed_at_utc: str = "",
    android_release: str = "",
    retry_count: int | None = None,
    cancelled: bool | None = None,
    partial_completion: bool | None = None,
    version_decision_mode: str = "",
    observation_label: str = "",
    is_os_derived: bool | None = None,
    remembered_exception_id: str = "",
    parent_scenario_run_id: str = "",
    exploratory_exception_scope: str = "",
    simulated_location: bool | None = None,
    location_provenance: dict[str, Any] | None = None,
    residual_location_state_possible: bool | None = None,
    diagnostics: dict[str, Any] | None = None,
    observed: dict[str, Any] | None = None,
    intervention: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Always append an automated action entry to the Run Journal."""
    params = _scrub_ios_signing_params(dict(parameters) if isinstance(parameters, dict) else {})
    param_mission_sha = params.pop("mission_sha256", "") if "mission_sha256" in params else ""
    valid_mission_sha = _validate_sha256_hex(mission_sha256, "mission_sha256")
    valid_param_mission_sha = _validate_sha256_hex(param_mission_sha, "mission_sha256")
    if valid_mission_sha and valid_param_mission_sha and valid_mission_sha != valid_param_mission_sha:
        raise ValueError("Conflicting mission_sha256 between argument and parameters.")
    resolved_mission_sha = valid_mission_sha or valid_param_mission_sha
    valid_retry = _validate_retry_count(
        retry_count if retry_count is not None else params.get("retry_count")
    )
    if valid_retry is not None:
        params["retry_count"] = valid_retry
    clean_plat = str(device_platform or "").strip().lower()
    clean_os_ver = str(device_os_version or "").strip()[:120]
    if clean_os_ver:
        params["device_os_version"] = clean_os_ver
    clean_os_src = str(device_os_version_source or params.get("device_os_version_source") or "").strip()[:120]
    if clean_os_src:
        params["device_os_version_source"] = clean_os_src
    clean_obs_app = str(observed_app_version or params.get("observed_app_version") or "").strip()[:120]
    if clean_obs_app:
        params["observed_app_version"] = clean_obs_app
        if not app_version:
            app_version = clean_obs_app
    clean_obs_app_src = str(observed_app_version_source or params.get("observed_app_version_source") or "").strip()[:120]
    if clean_obs_app_src:
        params["observed_app_version_source"] = clean_obs_app_src
    clean_obs_at = str(observed_at_utc or params.get("observed_at_utc") or "").strip()[:80]
    if clean_obs_at:
        params["observed_at_utc"] = clean_obs_at
    if clean_plat == "ios":
        params["android_release"] = ""
    else:
        clean_android = str(android_release or params.get("android_release") or "").strip()[:120]
        if clean_android:
            params["android_release"] = clean_android
    if cancelled is not None:
        params["cancelled"] = bool(cancelled)
    if partial_completion is not None:
        params["partial_completion"] = bool(partial_completion)
    clean_vd_mode = str(version_decision_mode or params.get("version_decision_mode") or "").strip()[:80]
    if clean_vd_mode:
        params["version_decision_mode"] = clean_vd_mode
    clean_obs_label = str(observation_label or params.get("observation_label") or "").strip()[:240]
    if clean_obs_label:
        params["observation_label"] = clean_obs_label
    if is_os_derived is not None:
        params["is_os_derived"] = bool(is_os_derived)
    clean_rem_exc_id = str(remembered_exception_id or params.get("remembered_exception_id") or "").strip()[:120]
    if clean_rem_exc_id:
        params["remembered_exception_id"] = clean_rem_exc_id
    clean_parent_srun = str(parent_scenario_run_id or params.get("parent_scenario_run_id") or "").strip()[:120]
    if clean_parent_srun:
        params["parent_scenario_run_id"] = clean_parent_srun
    clean_exp_scope = str(exploratory_exception_scope or params.get("exploratory_exception_scope") or "").strip()[:60]
    if clean_exp_scope:
        params["exploratory_exception_scope"] = clean_exp_scope
    rt_in = runtime_identity if isinstance(runtime_identity, dict) else params.pop("runtime_identity", None)
    params.pop("runtime_identity", None)
    resolved_runtime_identity = _normalise_runtime_identity(
        rt_in,
        default_node_id=str(execution_host_id or "local").strip(),
        fill_local_defaults=True,
    )
    if error and "error" not in params:
        params["error"] = str(error)[:1000]
    resolved_app_id = infer_app_id(app_name, app_id)
    with wb.transaction() as db:
        ensure_schema(db)
        if not scenario_name and scenario_run_id:
            meta = _lookup_scenario_meta(db, scenario_run_id)
            scenario_id = scenario_id or meta.get("scenario_id", "")
            scenario_name = scenario_name or meta.get("scenario_name", "")
            scenario_revision = scenario_revision or int(meta.get("scenario_revision") or 0)
        if not device_label and device_id:
            device_label = _lookup_device_label(db, device_id)
        if not device_epoch_id and device_id:
            device_epoch_id = _lookup_active_epoch(db, device_id)
        if not target_device_label and target_device_id:
            target_device_label = _lookup_device_label(db, target_device_id)
        if not session_id:
            session_id, session_name = _active_session_info(db)
        elif not session_name:
            session_name = _lookup_session_name(db, session_id)
        attempt_idx = 1 if attempt_index is None else int(attempt_index)
        if not source_key and scenario_run_id and node_id:
            source_key = f"snode:{scenario_run_id}:{node_id}:{attempt_idx}"
        intended = str(intended_activity or action_label or action_id or "Automated action").strip()
        clean_refs, detected_rc, detected_err = _discover_and_clean_evidence_refs(evidence_refs or [])
        if detected_err and "error" not in params:
            params["error"] = detected_err
        resolved_exit_code = exit_code if exit_code is not None else detected_rc
        return _insert_entry_row(db, {
            "entry_kind": "automated_action",
            "device_id": device_id,
            "device_label": device_label,
            "device_epoch_id": device_epoch_id,
            **({"device_snapshot": dict(device_snapshot)} if isinstance(device_snapshot, dict) else {}),
            **({"synthetic_provenance": dict(synthetic_provenance)} if isinstance(synthetic_provenance, dict) else {}),
            "scenario_id": scenario_id,
            "scenario_name": scenario_name,
            "scenario_revision": scenario_revision,
            "scenario_run_id": scenario_run_id,
            "run_id": run_id,
            "node_id": node_id,
            "attempt_index": attempt_idx,
            "session_id": session_id,
            "session_name": session_name,
            "app_id": resolved_app_id,
            "app_name": app_name,
            "app_package": app_package,
            "app_version": app_version,
            "action_id": action_id,
            "action_label": action_label or intended,
            "intended_activity": intended,
            "parameters": params,
            "counterparty_device_id": target_device_id,
            "counterparty_device_label": target_device_label,
            "started_at": started_at or finished_at or _now(),
            "finished_at": finished_at or started_at or _now(),
            "run_outcome": _normalise_run_outcome(state, execution_outcome),
            "exit_code": resolved_exit_code,
            "practitioner_outcome": "unreviewed",
            "evidence_refs": clean_refs,
            "source_key": source_key,
            "origin_class": origin_class or "automated_synthesis",
            "truth_domain": truth_domain or "execution_reported",
            "expected_artifact": expected_artifact,
            "media_descriptor": media_descriptor,
            **({"provenance_dimensions": dict(provenance_dimensions)} if isinstance(provenance_dimensions, dict) else {}),
            **({"device_environment": device_environment} if device_environment else {}),
            **({"device_serial": device_serial} if device_serial else {}),
            "execution_host_id": execution_host_id,
            "device_platform": device_platform,
            "correlation_id": correlation_id,
            "source_occurred_at": source_occurred_at,
            "controller_received_at": controller_received_at,
            "source_monotonic_seq": source_monotonic_seq,
            "clock_offset_ms": clock_offset_ms,
            "clock_uncertainty_ms": clock_uncertainty_ms,
            "payload_sha256": payload_sha256,
            "mission_sha256": resolved_mission_sha,
            "runtime_identity": resolved_runtime_identity,
            **({"simulated_location": bool(simulated_location)} if simulated_location is not None else {}),
            **({"location_provenance": dict(location_provenance)} if isinstance(location_provenance, dict) else {}),
            **({"residual_location_state_possible": bool(residual_location_state_possible)} if residual_location_state_possible is not None else {}),
            **({"diagnostics": dict(diagnostics)} if isinstance(diagnostics, dict) else {}),
            **({"observed": dict(observed)} if isinstance(observed, dict) else {}),
            **({"intervention": dict(intervention)} if isinstance(intervention, dict) and intervention else {}),
        })


VALID_INTERVENTION_KINDS = frozenset({
    "assisted_recovery",
    "manual_substitution",
    "operator_skipped",
    "dependency_skipped",
    "best_effort_skipped",
    "retry_attempt",
    "stop_run",
})


def record_intervention_event(
    *,
    scenario_run_id: str,
    node_id: str,
    intervention_id: str,
    intervention_kind: str,
    device_id: str = "",
    device_label: str = "",
    device_epoch_id: str = "",
    scenario_id: str = "",
    scenario_name: str = "",
    scenario_revision: int = 0,
    session_id: str = "",
    session_name: str = "",
    app_id: str = "",
    app_name: str = "",
    action_id: str = "",
    action_label: str = "",
    recovery_of_node_id: str = "",
    related_entry_id: str = "",
    operator: str = "",
    note: str = "",
    reason: str = "",
    outcome: str = "",
    evidence_ref: str = "",
    skip_reason: str = "",
    skipped_by_node_id: str = "",
    execution_policy: str = "",
    input_overrides: dict[str, Any] | None = None,
    independently_verified: bool = False,
    operator_reported: bool | None = None,
    source_key: str = "",
    db: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Append an immutable intervention provenance entry without overwriting prior rows."""
    kind = str(intervention_kind or "").strip().lower()
    if kind not in VALID_INTERVENTION_KINDS:
        raise ValueError(
            f"Unsupported intervention_kind {intervention_kind!r}. "
            f"Choose one of: {', '.join(sorted(VALID_INTERVENTION_KINDS))}."
        )
    srun_id = str(scenario_run_id or "").strip()
    nid = str(node_id or "").strip()
    int_id = str(intervention_id or "").strip()
    if not srun_id or not nid or not int_id:
        raise ValueError("scenario_run_id, node_id, and intervention_id are required.")

    if kind == "manual_substitution":
        entry_kind = "manual_activity"
        origin_class = "manual_observation"
        truth_domain = "observed"
        exec_method = "manual_user"
        run_outcome = "manual" if str(outcome or "").strip().lower() != "unresolved" else "skipped"
    elif kind == "assisted_recovery":
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "execution_reported"
        exec_method = "assisted_hybrid"
        run_outcome = "pending"
    elif kind == "retry_attempt":
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "execution_reported"
        exec_method = "puma_behavioural"
        run_outcome = "pending"
    elif kind in {"operator_skipped", "dependency_skipped", "best_effort_skipped"}:
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "observed"
        exec_method = "not_executed"
        run_outcome = "skipped"
    else:
        entry_kind = "lifecycle_event"
        origin_class = "system_audit"
        truth_domain = "observed"
        exec_method = "not_executed"
        run_outcome = "cancelled"

    clean_operator = str(operator or "operator").strip()[:120]
    clean_note = str(note or "").strip()[:2000]
    clean_reason = str(reason or kind).strip()[:240]
    clean_skip_reason = str(
        skip_reason or (kind if kind in {"operator_skipped", "dependency_skipped", "best_effort_skipped"} else "")
    ).strip()[:80]
    clean_skipped_by = str(skipped_by_node_id or "").strip()[:120]
    clean_recovery_of = str(recovery_of_node_id or nid).strip()[:120]
    clean_related = str(related_entry_id or "").strip()[:120]
    clean_policy = str(execution_policy or "").strip()[:64]
    clean_evidence_ref = str(evidence_ref or "").strip()[:500]
    clean_overrides = _scrub_ios_signing_params(dict(input_overrides)) if isinstance(input_overrides, dict) and input_overrides else {}
    eff_operator_reported = (kind != "best_effort_skipped") if operator_reported is None else bool(operator_reported)

    intervention_meta: dict[str, Any] = {
        "intervention_id": int_id,
        "intervention_kind": kind,
        "recovery_of_node_id": clean_recovery_of,
        "related_entry_id": clean_related,
        "operator": clean_operator,
        "note": clean_note,
        "reason": clean_reason,
        "skip_reason": clean_skip_reason,
        "skipped_by_node_id": clean_skipped_by,
        "independently_verified": bool(independently_verified),
        "operator_reported": eff_operator_reported,
    }
    if clean_policy:
        intervention_meta["execution_policy"] = clean_policy
    if outcome:
        intervention_meta["outcome"] = str(outcome).strip().lower()
    if clean_evidence_ref:
        intervention_meta["evidence_ref"] = clean_evidence_ref
    if clean_overrides:
        intervention_meta["input_overrides"] = clean_overrides

    evidence_refs: list[dict[str, Any]] = []
    if clean_evidence_ref:
        evidence_refs.append({
            "kind": "operator_evidence_ref",
            "label": clean_evidence_ref[:160],
            "reference": clean_evidence_ref,
            "source": "manual_observation" if kind == "manual_substitution" else "system_audit",
            "operator_reported": eff_operator_reported,
            "independently_verified": bool(independently_verified),
        })

    ts = _now()
    eff_source_key = str(source_key or f"int:{srun_id}:{int_id}:{kind}:{nid}").strip()
    intended_text = str(action_label or action_id or nid).strip()
    if kind == "manual_substitution":
        intended_text = f"Manual substitution for {intended_text} ({outcome or 'observed'})"
    elif kind == "assisted_recovery":
        intended_text = f"Assisted recovery requested for {intended_text}"
    elif kind == "operator_skipped":
        intended_text = f"Operator skipped {intended_text}"
    elif kind == "dependency_skipped":
        intended_text = f"Dependency-skipped {intended_text} (after {clean_skipped_by or clean_recovery_of})"
    elif kind == "best_effort_skipped":
        intended_text = f"Best-effort skipped {intended_text}"
    elif kind == "retry_attempt":
        intended_text = f"Operator retry requested for {intended_text}"
    elif kind == "stop_run":
        intended_text = f"Operator stopped run at {intended_text}"

    def _do_insert(conn: sqlite3.Connection) -> dict[str, Any]:
        s_id, s_name, s_rev = scenario_id, scenario_name, scenario_revision
        if not s_name and srun_id:
            meta = _lookup_scenario_meta(conn, srun_id)
            s_id = s_id or meta.get("scenario_id", "")
            s_name = s_name or meta.get("scenario_name", "")
            s_rev = s_rev or int(meta.get("scenario_revision") or 0)
        d_lbl = device_label or (_lookup_device_label(conn, device_id) if device_id else "")
        d_ep = device_epoch_id or (_lookup_active_epoch(conn, device_id) if device_id else "")
        sess_id, sess_name = session_id, session_name
        if not sess_id:
            sess_id, sess_name = _active_session_info(conn)
        elif not sess_name:
            sess_name = _lookup_session_name(conn, sess_id)
        entry = _insert_entry_row(conn, {
            "entry_kind": entry_kind,
            "device_id": device_id,
            "device_label": d_lbl,
            "device_epoch_id": d_ep,
            "scenario_id": s_id,
            "scenario_name": s_name,
            "scenario_revision": int(s_rev or 0),
            "scenario_run_id": srun_id,
            "run_id": "",
            "node_id": nid,
            "attempt_index": 0,
            "session_id": sess_id,
            "session_name": sess_name,
            "app_id": infer_app_id(app_name, app_id),
            "app_name": app_name or app_id,
            "action_id": action_id or kind,
            "action_label": action_label or intended_text,
            "intended_activity": intended_text,
            "parameters": {
                "intervention_operator": clean_operator,
                "intervention_reason": clean_reason,
                **({"input_overrides": clean_overrides} if clean_overrides else {}),
            },
            "intervention": intervention_meta,
            "started_at": ts,
            "finished_at": ts,
            "run_outcome": run_outcome,
            "practitioner_outcome": "unreviewed",
            "practitioner_note": clean_note,
            "evidence_refs": evidence_refs,
            "source_key": eff_source_key,
            "origin_class": origin_class,
            "truth_domain": truth_domain,
            "provenance_dimensions": {
                "execution_method": exec_method,
            },
        })
        # Link to the original failed Journal entry via journal_relationships when available.
        if clean_related and entry.get("id") and clean_related != entry["id"]:
            try:
                has_rel = conn.execute(
                    "SELECT 1 FROM journal_entries WHERE id = ?",
                    (clean_related,),
                ).fetchone()
                if has_rel:
                    conn.execute(
                        """INSERT OR IGNORE INTO journal_relationships
                           (id, from_entry_id, to_entry_id, relation_type, note, created_by, created_at)
                           VALUES (?, ?, ?, 'caused_by', ?, ?, ?)""",
                        (
                            f"jrel-{uuid.uuid4().hex[:12]}",
                            str(entry["id"]),
                            clean_related,
                            f"{kind} ({int_id})",
                            clean_operator,
                            ts,
                        ),
                    )
            except sqlite3.Error:
                pass
        return entry

    if db is not None:
        return _do_insert(db)
    with wb.transaction() as conn:
        ensure_schema(conn)
        return _do_insert(conn)


_REMOTE_OUTCOME_MAP: dict[str, str] = {
    "returned": "returned",
    "passed": "returned",
    "ok": "returned",
    "completed": "returned",
    "failed": "failed",
    "error": "failed",
    "rejected": "failed",
    "partial": "partial",
    "partial_completion": "partial",
    "skipped": "skipped",
    "not_attempted": "not_attempted",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "running": "running",
    "pending": "pending",
    "uncertain": "uncertain",
    "uncertain_outcome": "uncertain",
    "inconclusive": "uncertain",
    "needs_review": "uncertain",
    "unknown": "uncertain",
    "disconnected": "uncertain",
    "timed_out": "uncertain",
    "transport_lost": "uncertain",
    "": "uncertain",
}


def ingest_remote_observation(
    envelope: dict[str, Any],
    *,
    artifact_blobs: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Ingest a remote execution node observation safely into the authoritative Journal.

    Security & forensic invariants:
    - Never allows a remote node to set ``practitioner_outcome`` or ``truth_domain='reviewed'``.
    - Never coerces empty, unknown, disconnected, or timed-out outcomes to ``'returned'``.
    - Preserves ``source_occurred_at`` verbatim and sets ``controller_received_at`` server-side.
    - Deduplicates atomically by ``source_key`` and raises ``ConflictError`` on divergent ``payload_sha256``.
    - Confines remote artifact bytes strictly inside ``wb.DATA / remote_evidence`` with SHA-256 verification.
    """
    if not isinstance(envelope, dict):
        raise ValueError("Remote observation envelope must be a JSON object.")
    exec_host = str(envelope.get("execution_host_id") or envelope.get("node_id") or "").strip()
    scenario_run_id = str(envelope.get("scenario_run_id") or "").strip()
    step_id = str(envelope.get("step_id") or envelope.get("node_step_id") or "").strip()
    device_id = str(envelope.get("device_id") or "").strip()
    source_key = str(envelope.get("source_key") or "").strip()
    if not exec_host or not scenario_run_id or not step_id or not device_id:
        raise ValueError("execution_host_id, scenario_run_id, step_id, and device_id are required.")
    if exec_host.lower() == "local":
        raise ValueError("ingest_remote_observation requires a non-local execution_host_id.")
    if not source_key:
        seq_part = envelope.get("source_monotonic_seq")
        att_part = int(envelope.get("attempt_index") or 1)
        source_key = f"remote:{exec_host}:{scenario_run_id}:{step_id}:a{att_part}:s{seq_part if seq_part is not None else 'none'}"

    raw_state = str(envelope.get("execution_outcome") or envelope.get("state") or "").strip().lower()
    # Explicitly refuse empty/unknown -> 'returned' coercion used by legacy local helper.
    run_outcome = _REMOTE_OUTCOME_MAP.get(raw_state, "uncertain")
    received_at = _now()
    source_ts = str(envelope.get("source_occurred_at") or "").strip()
    finished_ts = str(envelope.get("source_finished_at") or source_ts).strip()
    raw_sha = str(envelope.get("payload_sha256") or "").strip().lower()
    if raw_sha and not re.fullmatch(r"[a-f0-9]{64}", raw_sha):
        raise ValueError("payload_sha256 must be a 64-character lowercase hex SHA-256 digest.")
    raw_obs_in = envelope.get("observation") if isinstance(envelope.get("observation"), dict) else {}
    env_mission_sha = _validate_sha256_hex(envelope.get("mission_sha256"), "mission_sha256")
    obs_mission_sha = _validate_sha256_hex(raw_obs_in.get("mission_sha256"), "mission_sha256")
    if env_mission_sha and obs_mission_sha and env_mission_sha != obs_mission_sha:
        raise ValueError("Conflicting mission_sha256 between envelope and observation.")
    resolved_mission_sha = env_mission_sha or obs_mission_sha
    raw_retry_src = (
        envelope.get("retry_count")
        if envelope.get("retry_count") is not None
        else raw_obs_in.get("retry_count")
    )
    resolved_retry_count = _validate_retry_count(raw_retry_src)
    clean_os_ver = str(
        envelope.get("device_os_version") or raw_obs_in.get("device_os_version") or ""
    ).strip()[:120]
    clean_os_src = str(
        envelope.get("device_os_version_source") or raw_obs_in.get("device_os_version_source") or ""
    ).strip()[:120]
    clean_obs_app = str(
        envelope.get("observed_app_version") or raw_obs_in.get("observed_app_version") or envelope.get("app_version") or ""
    ).strip()[:120]
    clean_obs_app_src = str(
        envelope.get("observed_app_version_source") or raw_obs_in.get("observed_app_version_source") or ""
    ).strip()[:120]
    clean_obs_at = str(
        envelope.get("observed_at_utc") or raw_obs_in.get("observed_at_utc") or ""
    ).strip()[:80]
    env_plat = str(envelope.get("device_platform") or envelope.get("platform") or "").strip().lower()
    raw_rt_in = (
        envelope.get("runtime_identity")
        if isinstance(envelope.get("runtime_identity"), dict)
        else (raw_obs_in.get("runtime_identity") if isinstance(raw_obs_in.get("runtime_identity"), dict) else None)
    )
    resolved_runtime_identity = _normalise_runtime_identity(
        raw_rt_in,
        default_node_id=exec_host,
        fill_local_defaults=False,
    )
    is_synthetic_flag = bool(envelope.get("is_synthetic", True))
    raw_origin_hint = str(envelope.get("origin_class") or "").strip().lower()
    if is_synthetic_flag:
        resolved_origin_class = "automated_synthesis"
    elif raw_origin_hint in {"automated_synthesis", "imported_artifact"}:
        resolved_origin_class = raw_origin_hint
    else:
        resolved_origin_class = "imported_artifact"

    # Safely write optional artifact blobs strictly inside wb.DATA/remote_evidence/<safe_host>/<safe_run>.
    safe_refs: list[dict[str, Any]] = []
    if artifact_blobs:
        safe_host = re.sub(r"[^A-Za-z0-9._-]", "_", exec_host)[:64] or "remote"
        safe_run = re.sub(r"[^A-Za-z0-9._-]", "_", scenario_run_id)[:64] or "run"
        base_root = (wb.DATA / "remote_evidence" / safe_host / safe_run).resolve()
        expected_map = {
            str(item.get("name") or item.get("filename") or ""): item
            for item in (envelope.get("artifacts") or [])
            if isinstance(item, dict)
        }
        for fname, blob in artifact_blobs.items():
            clean_name = Path(str(fname or "")).name
            if not clean_name or clean_name != str(fname) or ".." in str(fname) or "/" in str(fname) or "\\" in str(fname):
                raise PermissionError(f"Rejected unsafe remote artifact filename: {fname!r}")
            suffix = Path(clean_name).suffix.lower()
            if suffix not in _ALLOWED_ATTACHMENT_SUFFIXES:
                raise ValueError(f"Disallowed remote artifact extension: {suffix!r}")
            if not isinstance(blob, (bytes, bytearray)) or len(blob) > _MAX_ATTACHMENT_BYTES:
                raise ValueError(f"Remote artifact '{clean_name}' exceeds allowed byte limit.")
            exp_meta = expected_map.get(clean_name) or {}
            exp_sha = str(exp_meta.get("sha256") or "").strip().lower()
            if not re.fullmatch(r"[a-f0-9]{64}", exp_sha):
                raise ValueError(f"Remote artifact '{clean_name}' is missing a valid expected SHA-256 digest.")
            actual_sha = hashlib.sha256(blob).hexdigest()
            if actual_sha != exp_sha:
                raise ValueError(
                    f"SHA-256 mismatch for remote artifact '{clean_name}': "
                    f"expected {exp_sha[:12]}, got {actual_sha[:12]}."
                )
            base_root.mkdir(parents=True, exist_ok=True)
            target = (base_root / clean_name).resolve()
            if not target.is_relative_to(base_root) or not target.is_relative_to(wb.DATA.resolve()):
                raise PermissionError(f"Remote artifact path escaped workspace data directory: {clean_name!r}")
            tmp_target = base_root / f".{clean_name}.{uuid.uuid4().hex[:8]}.tmp"
            tmp_target.write_bytes(bytes(blob))
            os.replace(tmp_target, target)
            rel_posix = target.relative_to(wb.DATA.resolve()).as_posix()
            safe_refs.append({
                "kind": str(exp_meta.get("kind") or "log").lower(),
                "path": rel_posix,
                "filename": clean_name,
                "sha256": actual_sha,
                "byte_size": len(blob),
                "source": "remote_node",
                "execution_host_id": exec_host,
            })

    params = _scrub_ios_signing_params(dict(raw_obs_in))
    # Strip any forged practitioner review, truth-domain, or epistemic self-certification fields sent by a remote host.
    for forbidden in (
        "practitioner_outcome",
        "practitioner_note",
        "practitioner_reviewed_at",
        "practitioner_verdict",
        "truth_domain",
        "origin_class",
        "independently_observed",
        "artefact_independently_verified",
        "epistemic_stages",
        "automation_success_is_artefact_proof",
        "mission_sha256",
        "runtime_identity",
    ):
        params.pop(forbidden, None)
    if resolved_retry_count is not None:
        params["retry_count"] = resolved_retry_count
    if clean_os_ver:
        params["device_os_version"] = clean_os_ver
    if clean_os_src:
        params["device_os_version_source"] = clean_os_src
    if clean_obs_app:
        params["observed_app_version"] = clean_obs_app
    if clean_obs_app_src:
        params["observed_app_version_source"] = clean_obs_app_src
    if clean_obs_at:
        params["observed_at_utc"] = clean_obs_at
    if env_plat == "ios":
        params["android_release"] = ""
    if "cancelled" in envelope and envelope.get("cancelled") is not None:
        params["cancelled"] = bool(envelope.get("cancelled"))
    if "partial_completion" in envelope and envelope.get("partial_completion") is not None:
        params["partial_completion"] = bool(envelope.get("partial_completion"))
    if envelope.get("error"):
        params["error"] = str(envelope["error"])[:1000]
    if not source_ts:
        params["source_timestamp_missing"] = True
    params["remote_execution"] = True

    with wb.transaction() as db:
        ensure_schema(db)
        return _insert_entry_row(db, {
            "entry_kind": "automated_action",
            "device_id": device_id,
            "device_label": str(envelope.get("device_label") or _lookup_device_label(db, device_id) or device_id),
            "device_epoch_id": str(envelope.get("device_epoch_id") or _lookup_active_epoch(db, device_id)),
            "scenario_id": str(envelope.get("scenario_id") or ""),
            "scenario_name": str(envelope.get("scenario_name") or ""),
            "scenario_revision": int(envelope.get("scenario_revision") or 0),
            "scenario_run_id": scenario_run_id,
            "run_id": str(envelope.get("run_id") or ""),
            "node_id": step_id,
            "attempt_index": int(envelope.get("attempt_index") or 1),
            "app_id": str(envelope.get("app_id") or "synthetic"),
            "app_name": str(envelope.get("app_name") or envelope.get("app_id") or "Synthetic Node"),
            "app_version": clean_obs_app or str(envelope.get("app_version") or ""),
            "action_id": str(envelope.get("action_id") or ""),
            "action_label": str(envelope.get("action_label") or envelope.get("action_id") or "Remote action"),
            "intended_activity": str(envelope.get("intended_activity") or envelope.get("action_id") or "Remote action"),
            "parameters": params,
            "started_at": source_ts or received_at,
            "finished_at": finished_ts or source_ts or received_at,
            "recorded_at": received_at,
            "run_outcome": run_outcome,
            "exit_code": envelope.get("exit_code"),
            "practitioner_outcome": "unreviewed",
            "practitioner_note": "",
            "practitioner_reviewed_at": "",
            "evidence_refs": safe_refs,
            "source_key": source_key,
            "origin_class": resolved_origin_class,
            "truth_domain": "execution_reported",
            "synthetic_provenance": {
                "is_synthetic": True,
                "generator": "puma_canvas.remote_node",
                "provenance_stage": "remote_synthetic_observation",
            } if is_synthetic_flag else None,
            "execution_host_id": exec_host,
            "device_platform": str(envelope.get("device_platform") or envelope.get("platform") or "").strip().lower(),
            "correlation_id": str(envelope.get("correlation_id") or "").strip(),
            "source_occurred_at": source_ts,
            "controller_received_at": received_at,
            "source_monotonic_seq": envelope.get("source_monotonic_seq"),
            "clock_offset_ms": envelope.get("clock_offset_ms"),
            "clock_uncertainty_ms": envelope.get("clock_uncertainty_ms"),
            "payload_sha256": raw_sha,
            "mission_sha256": resolved_mission_sha,
            "runtime_identity": resolved_runtime_identity,
        })


_ALLOWED_ATTACHMENT_SUFFIXES = _ALLOWED_SNIPPET_SUFFIXES | frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".pdf"})
_MAX_ATTACHMENT_BYTES = 15 * 1024 * 1024
_MAX_TOTAL_ATTACHMENTS_BYTES = 20 * 1024 * 1024


def _save_manual_attachments(attachments: Any) -> list[dict[str, Any]]:
    """Persist base64-encoded user evidence attachments strictly inside DATA/journal_attachments/."""
    if not isinstance(attachments, list) or not attachments:
        return []
    if len(attachments) > 12:
        raise ValueError("Attach at most 12 files per save.")
    dest_dir = (wb.DATA / "journal_attachments").resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved_refs: list[dict[str, Any]] = []
    total_bytes = 0
    for item in attachments:
        if not isinstance(item, dict):
            continue
        raw_name = str(item.get("filename") or item.get("name") or "").strip()
        base_name = Path(raw_name.replace("\\", "/")).name
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(base_name).stem).strip("._-") or "evidence"
        suffix = Path(base_name).suffix.lower()
        if suffix not in _ALLOWED_ATTACHMENT_SUFFIXES:
            raise ValueError(
                f"Unsupported attachment type '{suffix or '<none>'}'. "
                f"Allowed: {', '.join(sorted(_ALLOWED_ATTACHMENT_SUFFIXES))}"
            )
        b64 = str(item.get("content_base64") or item.get("data_base64") or "").strip()
        if "," in b64 and b64.lower().startswith("data:"):
            b64 = b64.split(",", 1)[1].strip()
        if not b64:
            raise ValueError(f"Attachment '{base_name}' is empty.")
        try:
            blob = base64.b64decode(b64, validate=True)
        except Exception as exc:
            raise ValueError(f"Attachment '{base_name}' is not valid base64 data.") from exc
        if not blob:
            raise ValueError(f"Attachment '{base_name}' is empty.")
        if len(blob) > _MAX_ATTACHMENT_BYTES:
            raise ValueError(f"Attachment '{base_name}' exceeds the 15 MB limit.")
        total_bytes += len(blob)
        if total_bytes > _MAX_TOTAL_ATTACHMENTS_BYTES:
            raise ValueError("Combined attachment size exceeds the 20 MB limit.")
        safe_filename = f"{safe_stem[:64]}{suffix}"
        stored_name = f"{uuid.uuid4().hex[:12]}_{safe_filename}"
        out_path = (dest_dir / stored_name).resolve()
        if not out_path.is_relative_to(dest_dir):
            raise PermissionError("Attachment path escaped storage directory.")
        out_path.write_bytes(blob)
        sha256 = hashlib.sha256(blob).hexdigest()
        explicit_kind = str(item.get("kind") or "").strip().lower()
        if explicit_kind in {"screenshot", "log", "xml", "json", "csv", "pdf", "attachment"}:
            kind = explicit_kind
        elif suffix in _IMAGE_MIME_TYPES:
            kind = "screenshot"
        elif suffix in {".log", ".txt"}:
            kind = "log"
        elif suffix == ".xml":
            kind = "xml"
        elif suffix in {".json", ".jsonl"}:
            kind = "json"
        elif suffix == ".csv":
            kind = "csv"
        elif suffix == ".pdf":
            kind = "pdf"
        else:
            kind = "attachment"
        saved_refs.append({
            "kind": kind,
            "filename": safe_filename,
            "label": safe_filename,
            "path": str(out_path),
            "sha256": sha256,
            "byte_size": len(blob),
            "source": "practitioner_upload",
        })
    return saved_refs


def add_manual_entry(body: dict[str, Any], *, source_key: str = "") -> dict[str, Any]:
    """Append a manual practitioner activity entry (standalone or linked to a named session)."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object for the manual entry.")
    activity = str(body.get("activity") or body.get("intended_activity") or "").strip()
    if not activity:
        raise ValueError("Enter the activity description.")
    if len(activity) > 400:
        raise ValueError("Activity description must be 400 characters or fewer.")
    note = str(body.get("note") or body.get("details") or body.get("practitioner_note") or "").strip()
    if len(note) > 4000:
        raise ValueError("Notes must be 4000 characters or fewer.")
    outcome = str(body.get("practitioner_outcome") or "unreviewed").strip().lower()
    if outcome not in VALID_PRACTITIONER_OUTCOMES:
        raise ValueError("Choose confirmed, partial, failed, unable_to_confirm, or unreviewed.")
    params = body.get("parameters") if isinstance(body.get("parameters"), dict) else {}
    if body.get("details") and "details" not in params:
        params["details"] = str(body["details"]).strip()[:2000]
    with wb.transaction() as db:
        ensure_schema(db)
        device_id = str(body.get("device_id") or "").strip()
        device_label = str(body.get("device_label") or body.get("device") or "").strip()
        if device_id and not device_label:
            device_label = _lookup_device_label(db, device_id)
        elif device_label and not device_id:
            drow = db.execute("SELECT id FROM devices WHERE lower(alias) = lower(?) LIMIT 1", (device_label,)).fetchone()
            if drow:
                device_id = str(drow["id"])
        epoch_id = str(body.get("device_epoch_id") or "").strip() or _lookup_active_epoch(db, device_id)
        session_id = str(body.get("session_id") or "").strip()
        session_name = str(body.get("session_name") or "").strip()
        if body.get("unassign_session") is True:
            session_id = ""
            session_name = ""
        elif not session_id:
            session_id, session_name = _active_session_info(db)
        elif not session_name:
            session_name = _lookup_session_name(db, session_id)
        target_id = str(body.get("counterparty_device_id") or body.get("target_device_id") or "").strip()
        target_label = str(body.get("counterparty_device_label") or "").strip()
        if target_id and not target_label:
            target_label = _lookup_device_label(db, target_id)
        recorded_at = _now()
        raw_occ = str(body.get("occurred_at") or body.get("started_at") or "").strip()
        started_at = raw_occ or recorded_at
        finished_at = str(body.get("finished_at") or started_at).strip()
        occ_dt = _parse_iso(raw_occ) if raw_occ else None
        rec_dt = _parse_iso(recorded_at)
        is_retro = bool(body.get("retrospective")) or (
            occ_dt is not None and rec_dt is not None and (rec_dt - occ_dt).total_seconds() > 60.0
        )
        app_name = str(body.get("app_name") or body.get("application") or "").strip()
        app_id = infer_app_id(app_name, str(body.get("app_id") or ""))
        direction = str(body.get("data_direction") or "").strip().lower()
        origin_class = str(body.get("origin_class") or "manual_observation").strip().lower()
        if origin_class not in VALID_ORIGIN_CLASSES:
            origin_class = "manual_observation"
        truth_domain = str(body.get("truth_domain") or "observed").strip().lower()
        if truth_domain not in VALID_TRUTH_DOMAINS:
            truth_domain = "observed"
        uploaded_refs = _save_manual_attachments(body.get("attachments"))
        base_refs = body.get("evidence_refs") if isinstance(body.get("evidence_refs"), list) else []
        merged_refs = [*base_refs, *uploaded_refs]
        return _insert_entry_row(db, {
            "entry_kind": "manual_activity",
            "device_id": device_id,
            "device_label": device_label,
            "device_epoch_id": epoch_id,
            "scenario_run_id": str(body.get("scenario_run_id") or "").strip(),
            "run_id": str(body.get("run_id") or "").strip(),
            "node_id": str(body.get("node_id") or "").strip(),
            "session_id": session_id,
            "session_name": session_name,
            "app_id": app_id,
            "app_name": app_name,
            "app_package": str(body.get("app_package") or "").strip(),
            "action_id": "manual_activity",
            "action_label": activity,
            "intended_activity": str(body.get("intended_activity") or activity).strip(),
            "parameters": params,
            "data_direction": direction if direction in VALID_DIRECTIONS else "",
            "counterparty_device_id": target_id,
            "counterparty_device_label": target_label,
            "started_at": started_at,
            "finished_at": finished_at,
            "recorded_at": recorded_at,
            "retrospective": is_retro,
            "run_outcome": "manual",
            "practitioner_outcome": outcome,
            "practitioner_note": note,
            "practitioner_reviewed_at": _now() if outcome != "unreviewed" else "",
            "evidence_refs": merged_refs,
            "source_key": source_key,
            "origin_class": origin_class,
            "truth_domain": truth_domain,
            "expected_artifact": str(body.get("expected_artifact") or "").strip(),
            "media_descriptor": str(body.get("media_descriptor") or "").strip(),
            "relations": body.get("relations") if isinstance(body.get("relations"), list) else [],
            **({"provenance_dimensions": dict(body["provenance_dimensions"])} if isinstance(body.get("provenance_dimensions"), dict) else {}),
            **({"device_environment": str(body["device_environment"]).strip()} if body.get("device_environment") else {}),
            **({"device_serial": str(body["device_serial"]).strip()} if body.get("device_serial") else {}),
        })


def amend_entry(entry_id: str, body: dict[str, Any], *, source_key: str = "") -> dict[str, Any]:
    """Append a linked superseding amendment row without altering the original Journal entry."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object for the amendment.")
    reason = str(body.get("reason") or body.get("amendment_reason") or "").strip()
    if not reason:
        raise ValueError("Provide a short reason for the amendment.")
    with wb.transaction() as db:
        ensure_schema(db)
        latest_row = _latest_for_root(db, entry_id)
        latest_dict = _row_to_dict(latest_row)
        root_id = str(latest_dict.get("root_entry_id") or latest_dict.get("amends_entry_id") or latest_dict["id"])
        expected_rev = body.get("expected_revision")
        if expected_rev not in (None, "") and int(latest_dict["revision_n"]) != int(expected_rev):
            raise ConflictError(
                f"Entry {root_id} is at revision {latest_dict['revision_n']}, not {expected_rev}.",
                current=latest_dict,
            )
        if latest_dict["retracted"]:
            raise ValueError("Cannot revise a retracted/tombstoned journal entry.")

        outcome = str(body.get("practitioner_outcome") or latest_dict["practitioner_outcome"] or "unreviewed").strip().lower()
        if outcome not in VALID_PRACTITIONER_OUTCOMES:
            raise ValueError("Choose confirmed, partial, failed, unable_to_confirm, or unreviewed.")
        new_params = body.get("parameters") if isinstance(body.get("parameters"), dict) else latest_dict["parameters"]
        app_name = str(body.get("app_name") or body.get("application") or latest_dict["app_name"]).strip()
        app_id = infer_app_id(app_name, str(body.get("app_id") or latest_dict["app_id"]))
        activity = str(body.get("activity") or body.get("action_label") or latest_dict["action_label"]).strip()
        intended = str(body.get("intended_activity") or activity or latest_dict["intended_activity"]).strip()
        device_label = str(body.get("device_label") or body.get("device") or latest_dict["device_label"]).strip()
        started_at = str(body.get("started_at") or latest_dict["started_at"]).strip()
        finished_at = str(body.get("finished_at") or latest_dict["finished_at"]).strip()
        note = str(
            body["practitioner_note"]
            if "practitioner_note" in body
            else body.get("note", body.get("details", latest_dict["practitioner_note"]))
        ).strip()
        direction = str(body.get("data_direction") or latest_dict["data_direction"]).strip().lower()
        session_id = str(body["session_id"]).strip() if "session_id" in body else latest_dict["session_id"]
        session_name = (
            str(body.get("session_name") or _lookup_session_name(db, session_id)).strip()
            if "session_id" in body
            else latest_dict["session_name"]
        )
        expected_artifact = (
            str(body["expected_artifact"]).strip()
            if "expected_artifact" in body
            else latest_dict["expected_artifact"]
        )
        media_descriptor = (
            str(body["media_descriptor"]).strip()
            if "media_descriptor" in body
            else latest_dict["media_descriptor"]
        )
        origin_class = str(body.get("origin_class") or latest_dict["origin_class"]).strip().lower()
        if origin_class not in VALID_ORIGIN_CLASSES:
            origin_class = latest_dict["origin_class"]
        truth_domain = str(body.get("truth_domain") or "reviewed").strip().lower()
        if truth_domain not in VALID_TRUTH_DOMAINS:
            truth_domain = "reviewed"
        relations = body["relations"] if isinstance(body.get("relations"), list) else latest_dict["relations"]
        reviewed_at = (
            _now()
            if (outcome != "unreviewed" or "practitioner_outcome" in body or "practitioner_note" in body)
            else latest_dict["practitioner_reviewed_at"]
        )
        uploaded_refs = _save_manual_attachments(body.get("attachments"))
        existing_refs = body.get("evidence_refs") if isinstance(body.get("evidence_refs"), list) else latest_dict["evidence_refs"]
        merged_refs = [*existing_refs, *uploaded_refs]
        next_device_id = str(body.get("device_id") or latest_dict["device_id"])
        amend_row: dict[str, Any] = {
            "entry_kind": "amendment",
            "device_id": next_device_id,
            "device_label": device_label,
            "device_epoch_id": latest_dict["device_epoch_id"],
            "scenario_id": latest_dict["scenario_id"],
            "scenario_name": latest_dict["scenario_name"],
            "scenario_revision": latest_dict["scenario_revision"],
            "scenario_run_id": latest_dict["scenario_run_id"],
            "run_id": latest_dict["run_id"],
            "node_id": latest_dict["node_id"],
            "attempt_index": latest_dict["attempt_index"],
            "session_id": session_id,
            "session_name": session_name,
            "app_id": app_id,
            "app_name": app_name,
            "app_package": latest_dict["app_package"],
            "app_version": latest_dict["app_version"],
            "action_id": latest_dict["action_id"],
            "action_label": activity,
            "intended_activity": intended,
            "parameters": new_params,
            "retrospective": bool(latest_dict.get("retrospective")),
            "data_direction": direction if direction in VALID_DIRECTIONS else latest_dict["data_direction"],
            "counterparty_device_id": latest_dict["counterparty_device_id"],
            "counterparty_device_label": latest_dict["counterparty_device_label"],
            "started_at": started_at,
            "finished_at": finished_at,
            "run_outcome": latest_dict["run_outcome"],
            "exit_code": latest_dict["exit_code"],
            "practitioner_outcome": outcome,
            "practitioner_note": note,
            "practitioner_reviewed_at": reviewed_at,
            "evidence_refs": merged_refs,
            "amends_entry_id": root_id,
            "root_entry_id": root_id,
            "supersedes_entry_id": latest_dict["id"],
            "revision_n": int(latest_dict["revision_n"]) + 1,
            "amendment_reason": reason,
            "source_key": source_key,
            "origin_class": origin_class,
            "truth_domain": truth_domain,
            "expected_artifact": expected_artifact,
            "media_descriptor": media_descriptor,
            "relations": relations,
            "retracted": 0,
            "retraction_reason": "",
        }
        if next_device_id == latest_dict["device_id"]:
            amend_row["device_snapshot"] = latest_dict.get("device_snapshot")
        if isinstance(latest_dict.get("synthetic_provenance"), dict):
            amend_row["synthetic_provenance"] = latest_dict["synthetic_provenance"]
        if (
            latest_dict.get("simulated_location")
            or isinstance(latest_dict.get("location_provenance"), dict)
            or body.get("simulated_location") is not None
            or isinstance(body.get("location_provenance"), dict)
            or body.get("residual_location_state_possible") is not None
        ):
            eff_sim = bool(latest_dict.get("simulated_location") or body.get("simulated_location"))
            amend_row["simulated_location"] = eff_sim
            merged_lp = dict(latest_dict["location_provenance"]) if isinstance(latest_dict.get("location_provenance"), dict) else {}
            if isinstance(body.get("location_provenance"), dict):
                for lk, lv in body["location_provenance"].items():
                    if lk == "physical_travel_claim":
                        continue
                    if lv not in (None, ""):
                        merged_lp[lk] = lv
            merged_lp["physical_travel_claim"] = False
            merged_lp["label"] = SIMULATED_LOCATION_LABEL if eff_sim else ""
            amend_row["location_provenance"] = merged_lp
            if body.get("residual_location_state_possible") is not None:
                amend_row["residual_location_state_possible"] = bool(body["residual_location_state_possible"])
            elif isinstance(body.get("location_provenance"), dict) and body["location_provenance"].get("cleanup_evidence") is not None:
                pass  # Allow _normalise_location_provenance to derive from updated cleanup_evidence.
            elif latest_dict.get("residual_location_state_possible") is not None:
                amend_row["residual_location_state_possible"] = bool(latest_dict["residual_location_state_possible"])
        if isinstance(body.get("provenance_dimensions"), dict):
            merged_pd = dict(latest_dict.get("provenance_dimensions") or {})
            merged_pd.update(body["provenance_dimensions"])
            amend_row["provenance_dimensions"] = merged_pd
        elif isinstance(latest_dict.get("provenance_dimensions"), dict):
            preserved_pd = dict(latest_dict["provenance_dimensions"])
            preserved_pd.pop("practitioner_verdict", None)
            preserved_pd.pop("observed_evidence", None)
            amend_row["provenance_dimensions"] = preserved_pd
        created = _insert_entry_row(db, amend_row)
        created["latest_revision_n"] = int(created["revision_n"])
        devices_list, _, _ = _build_device_display_maps(db)
        _annotate_provenance_dimensions([created], _device_env_map_from_known_devices(devices_list))
        _annotate_run_step_linkage([created], _build_run_step_lookup(db, [created]))
        return created


def retract_entry(entry_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Append a non-destructive tombstone amendment retracting an entry while leaving originals intact."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object for the retraction.")
    reason = str(body.get("reason") or body.get("retraction_reason") or "").strip()
    if not reason:
        raise ValueError("Provide a non-empty reason for retracting this journal entry.")
    with wb.transaction() as db:
        ensure_schema(db)
        latest_row = _latest_for_root(db, entry_id)
        latest_dict = _row_to_dict(latest_row)
        root_id = str(latest_dict.get("root_entry_id") or latest_dict.get("amends_entry_id") or latest_dict["id"])
        expected_rev = body.get("expected_revision")
        if expected_rev not in (None, "") and int(latest_dict["revision_n"]) != int(expected_rev):
            raise ConflictError(
                f"Entry {root_id} is at revision {latest_dict['revision_n']}, not {expected_rev}.",
                current=latest_dict,
            )
        if latest_dict["retracted"]:
            raise ValueError("Journal entry is already retracted.")
        created = _insert_entry_row(db, {
            "entry_kind": "amendment",
            "device_id": latest_dict["device_id"],
            "device_label": latest_dict["device_label"],
            "device_epoch_id": latest_dict["device_epoch_id"],
            "scenario_id": latest_dict["scenario_id"],
            "scenario_name": latest_dict["scenario_name"],
            "scenario_revision": latest_dict["scenario_revision"],
            "scenario_run_id": latest_dict["scenario_run_id"],
            "run_id": latest_dict["run_id"],
            "node_id": latest_dict["node_id"],
            "attempt_index": latest_dict["attempt_index"],
            "session_id": latest_dict["session_id"],
            "session_name": latest_dict["session_name"],
            "app_id": latest_dict["app_id"],
            "app_name": latest_dict["app_name"],
            "app_package": latest_dict["app_package"],
            "app_version": latest_dict["app_version"],
            "action_id": latest_dict["action_id"],
            "action_label": latest_dict["action_label"],
            "intended_activity": latest_dict["intended_activity"],
            "parameters": latest_dict["parameters"],
            "device_snapshot": latest_dict.get("device_snapshot"),
            **({"synthetic_provenance": latest_dict["synthetic_provenance"]} if isinstance(latest_dict.get("synthetic_provenance"), dict) else {}),
            **({"provenance_dimensions": {k: v for k, v in latest_dict["provenance_dimensions"].items() if k not in {"practitioner_verdict", "observed_evidence"}}} if isinstance(latest_dict.get("provenance_dimensions"), dict) else {}),
            "retrospective": bool(latest_dict.get("retrospective")),
            "data_direction": latest_dict["data_direction"],
            "counterparty_device_id": latest_dict["counterparty_device_id"],
            "counterparty_device_label": latest_dict["counterparty_device_label"],
            "started_at": latest_dict["started_at"],
            "finished_at": latest_dict["finished_at"],
            "run_outcome": latest_dict["run_outcome"],
            "exit_code": latest_dict["exit_code"],
            "practitioner_outcome": latest_dict["practitioner_outcome"],
            "practitioner_note": latest_dict["practitioner_note"],
            "practitioner_reviewed_at": _now(),
            "evidence_refs": latest_dict["evidence_refs"],
            "amends_entry_id": root_id,
            "root_entry_id": root_id,
            "supersedes_entry_id": latest_dict["id"],
            "revision_n": int(latest_dict["revision_n"]) + 1,
            "amendment_reason": reason,
            "origin_class": latest_dict["origin_class"],
            "truth_domain": latest_dict["truth_domain"],
            "expected_artifact": latest_dict["expected_artifact"],
            "media_descriptor": latest_dict["media_descriptor"],
            "relations": latest_dict["relations"],
            "retracted": 1,
            "retraction_reason": reason,
        })
        created["latest_revision_n"] = int(created["revision_n"])
        return created


def bind_entries_to_session(entry_ids: list[str], session_id: str, reason: str = "") -> dict[str, Any]:
    """Bind or unbind entries to a recording session via append-only amendment rows."""
    if not isinstance(entry_ids, list):
        raise ValueError("entry_ids must be a list of journal entry IDs.")
    seen: set[str] = set()
    clean_ids: list[str] = []
    for raw in entry_ids:
        eid = str(raw or "").strip()
        if eid and eid not in seen:
            seen.add(eid)
            clean_ids.append(eid)
    if not clean_ids:
        raise ValueError("Provide at least one journal entry ID to bind.")
    sid = str(session_id or "").strip()
    with wb.transaction() as db:
        ensure_schema(db)
        sname = ""
        if sid:
            srow = db.execute("SELECT id, name FROM canvas_recording_sessions WHERE id = ?", (sid,)).fetchone()
            if not srow:
                raise LookupError(f"Recording session '{sid}' not found.")
            sname = str(srow["name"] or "")
        bound: list[dict[str, Any]] = []
        eff_reason = str(reason or "").strip() or (
            f"Bound to session {sname or sid}" if sid else "Unbound from session"
        )
        for eid in clean_ids:
            latest_row = _latest_for_root(db, eid)
            latest_dict = _row_to_dict(latest_row)
            if latest_dict["retracted"]:
                raise ValueError(f"Cannot bind retracted entry '{eid}' to a session.")
            root_id = str(latest_dict.get("root_entry_id") or latest_dict.get("amends_entry_id") or latest_dict["id"])
            created = _insert_entry_row(db, {
                "entry_kind": "amendment",
                "device_id": latest_dict["device_id"],
                "device_label": latest_dict["device_label"],
                "device_epoch_id": latest_dict["device_epoch_id"],
                "scenario_id": latest_dict["scenario_id"],
                "scenario_name": latest_dict["scenario_name"],
                "scenario_revision": latest_dict["scenario_revision"],
                "scenario_run_id": latest_dict["scenario_run_id"],
                "run_id": latest_dict["run_id"],
                "node_id": latest_dict["node_id"],
                "attempt_index": latest_dict["attempt_index"],
                "session_id": sid,
                "session_name": sname,
                "app_id": latest_dict["app_id"],
                "app_name": latest_dict["app_name"],
                "app_package": latest_dict["app_package"],
                "app_version": latest_dict["app_version"],
                "action_id": latest_dict["action_id"],
                "action_label": latest_dict["action_label"],
                "intended_activity": latest_dict["intended_activity"],
                "parameters": latest_dict["parameters"],
                "device_snapshot": latest_dict.get("device_snapshot"),
                **({"synthetic_provenance": latest_dict["synthetic_provenance"]} if isinstance(latest_dict.get("synthetic_provenance"), dict) else {}),
                **({"provenance_dimensions": {k: v for k, v in latest_dict["provenance_dimensions"].items() if k not in {"practitioner_verdict", "observed_evidence"}}} if isinstance(latest_dict.get("provenance_dimensions"), dict) else {}),
                "retrospective": bool(latest_dict.get("retrospective")),
                "data_direction": latest_dict["data_direction"],
                "counterparty_device_id": latest_dict["counterparty_device_id"],
                "counterparty_device_label": latest_dict["counterparty_device_label"],
                "started_at": latest_dict["started_at"],
                "finished_at": latest_dict["finished_at"],
                "run_outcome": latest_dict["run_outcome"],
                "exit_code": latest_dict["exit_code"],
                "practitioner_outcome": latest_dict["practitioner_outcome"],
                "practitioner_note": latest_dict["practitioner_note"],
                "practitioner_reviewed_at": latest_dict["practitioner_reviewed_at"],
                "evidence_refs": latest_dict["evidence_refs"],
                "amends_entry_id": root_id,
                "root_entry_id": root_id,
                "supersedes_entry_id": latest_dict["id"],
                "revision_n": int(latest_dict["revision_n"]) + 1,
                "amendment_reason": eff_reason,
                "origin_class": latest_dict["origin_class"],
                "truth_domain": latest_dict["truth_domain"],
                "expected_artifact": latest_dict["expected_artifact"],
                "media_descriptor": latest_dict["media_descriptor"],
                "relations": latest_dict["relations"],
                "retracted": 0,
                "retraction_reason": "",
            })
            bound.append(created)
    return {"bound": bound, "session_id": sid, "session_name": sname}


def update_session_gtd_metadata(session_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Validate and update GTD dataset_purpose / environment_snapshot on a recording session."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object for session GTD metadata.")
    sid = str(session_id or "").strip()
    if not sid:
        raise ValueError("session_id is required.")
    with wb.transaction() as db:
        ensure_schema(db)
        row = db.execute("SELECT * FROM canvas_recording_sessions WHERE id = ?", (sid,)).fetchone()
        if not row:
            raise LookupError(f"Recording session '{sid}' not found.")
        current = dict(row)
        purpose = str(current.get("dataset_purpose") or "actions_exploratory")
        if "dataset_purpose" in body:
            cand = str(body.get("dataset_purpose") or "").strip().lower()
            if cand not in VALID_DATASET_PURPOSES:
                raise ValueError(
                    f"Unsupported dataset_purpose '{cand}'. Valid: {sorted(VALID_DATASET_PURPOSES)}"
                )
            purpose = cand
        env_snap = _safe_json_loads(current.get("environment_snapshot_json"), {})
        if "environment_snapshot" in body:
            if not isinstance(body["environment_snapshot"], dict):
                raise ValueError("environment_snapshot must be a JSON object.")
            env_snap = body["environment_snapshot"]
        ts = _now()
        db.execute(
            """UPDATE canvas_recording_sessions
               SET dataset_purpose = ?, environment_snapshot_json = ?, updated_at = ?
               WHERE id = ?""",
            (purpose, json.dumps(env_snap, ensure_ascii=False, default=str), ts, sid),
        )
        return {
            "id": sid,
            "name": str(current.get("name") or ""),
            "status": str(current.get("status") or ""),
            "dataset_purpose": purpose,
            "environment_snapshot": env_snap,
            "updated_at": ts,
        }


def set_practitioner_outcome(entry_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Record a practitioner-confirmed outcome (append-only revision row)."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object.")
    outcome = str(body.get("practitioner_outcome") or body.get("outcome") or "").strip().lower()
    if outcome not in VALID_PRACTITIONER_OUTCOMES:
        raise ValueError("Choose confirmed, partial, failed, unable_to_confirm, or unreviewed.")
    reason = str(body.get("reason") or f"Practitioner outcome set to {outcome}").strip()
    payload: dict[str, Any] = {
        "practitioner_outcome": outcome,
        "reason": reason,
    }
    if "practitioner_note" in body:
        payload["practitioner_note"] = str(body.get("practitioner_note") or "").strip()
    elif "note" in body:
        payload["practitioner_note"] = str(body.get("note") or "").strip()
    if "expected_revision" in body:
        payload["expected_revision"] = body["expected_revision"]
    return amend_entry(entry_id, payload)


def _causal_edge_direction(from_root: str, to_root: str, relation_type: str) -> tuple[str, str] | None:
    if relation_type in CAUSAL_FORWARD_RELATIONS:
        return (from_root, to_root)
    if relation_type in CAUSAL_REVERSE_RELATIONS:
        return (to_root, from_root)
    return None


def _causal_path_exists(db: sqlite3.Connection, start_root: str, target_root: str) -> bool:
    """BFS over existing directed causal/ordering edges to reject cycles."""
    causal_types = tuple(sorted(CAUSAL_FORWARD_RELATIONS | CAUSAL_REVERSE_RELATIONS))
    placeholders = ",".join("?" for _ in causal_types)
    rows = db.execute(
        f"SELECT from_entry_id, to_entry_id, relation_type "
        f"FROM journal_relationships WHERE relation_type IN ({placeholders})",
        causal_types,
    ).fetchall()
    adj: dict[str, list[str]] = {}
    for r in rows:
        edge = _causal_edge_direction(str(r["from_entry_id"]), str(r["to_entry_id"]), str(r["relation_type"]))
        if edge:
            adj.setdefault(edge[0], []).append(edge[1])
    visited = {start_root}
    q: deque[str] = deque([start_root])
    while q:
        cur = q.popleft()
        for nxt in adj.get(cur, ()):
            if nxt == target_root:
                return True
            if nxt not in visited:
                visited.add(nxt)
                q.append(nxt)
    return False


def link_entries(
    from_entry_id: str,
    to_entry_id: str,
    relation_type: str,
    *,
    note: str = "",
    actor: str = "practitioner",
) -> dict[str, Any]:
    """Create a directed relationship between two journal entry roots with BFS cycle rejection."""
    rel_type = str(relation_type or "").strip()
    if rel_type not in RELATION_TYPES:
        raise ValueError(f"Unsupported relation_type '{rel_type}'. Valid: {RELATION_TYPES}")
    with wb.transaction() as db:
        ensure_schema(db)
        f_row = db.execute(
            "SELECT id, root_entry_id, amends_entry_id FROM journal_entries WHERE id = ?",
            (from_entry_id,),
        ).fetchone()
        t_row = db.execute(
            "SELECT id, root_entry_id, amends_entry_id FROM journal_entries WHERE id = ?",
            (to_entry_id,),
        ).fetchone()
        if not f_row or not t_row:
            raise LookupError("Both source and target journal entries must exist.")
        f_root = str(f_row["root_entry_id"] or f_row["amends_entry_id"] or f_row["id"])
        t_root = str(t_row["root_entry_id"] or t_row["amends_entry_id"] or t_row["id"])
        if f_root == t_root:
            raise ValueError("Cannot link a journal entry to itself.")
        dup = db.execute(
            "SELECT id FROM journal_relationships WHERE from_entry_id = ? AND to_entry_id = ? AND relation_type = ?",
            (f_root, t_root, rel_type),
        ).fetchone()
        if dup:
            raise ConflictError(
                f"Relationship {f_root} -[{rel_type}]-> {t_root} already exists.",
                current={"existing_id": str(dup["id"])},
            )
        new_edge = _causal_edge_direction(f_root, t_root, rel_type)
        if new_edge is not None:
            u, v = new_edge
            if _causal_path_exists(db, v, u):
                raise ValueError(
                    f"Causal/temporal cycle rejected: adding '{f_root} -[{rel_type}]-> {t_root}' "
                    f"(ordering {u} -> {v}) contradicts existing causal path {v} ->* {u}."
                )
        rid = f"jrel-{uuid.uuid4().hex[:12]}"
        now = _now()
        db.execute(
            """INSERT INTO journal_relationships(
                 id, from_entry_id, to_entry_id, relation_type, note, created_by, created_at
               ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (rid, f_root, t_root, rel_type, str(note or "").strip(), str(actor or "practitioner").strip() or "practitioner", now),
        )
        return dict(db.execute("SELECT * FROM journal_relationships WHERE id = ?", (rid,)).fetchone())


def analyze_causal_timeline(entries: list[dict[str, Any]], relationships: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute deterministic Kahn topological order and flag raw UTC clock discrepancies honestly."""
    by_root: dict[str, dict[str, Any]] = {}
    for e in entries:
        rid = str(e.get("root_entry_id") or e.get("id") or "")
        if rid and rid not in by_root:
            by_root[rid] = e
    roots = list(by_root.keys())

    def _sort_key(rid: str) -> tuple[str, int, str]:
        item = by_root[rid]
        ts = str(item.get("started_at") or item.get("recorded_at") or "")
        return (ts, int(item.get("seq") or 0), rid)

    causal_edges: list[dict[str, Any]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for rel in relationships:
        u_raw = str(rel.get("from_entry_id") or "")
        v_raw = str(rel.get("to_entry_id") or "")
        rtype = str(rel.get("relation_type") or "")
        edge = _causal_edge_direction(u_raw, v_raw, rtype)
        if not edge:
            continue
        earlier, later = edge
        if earlier not in by_root or later not in by_root or earlier == later:
            continue
        sig = (earlier, later, rtype)
        if sig in seen_edges:
            continue
        seen_edges.add(sig)
        causal_edges.append({
            "relationship_id": str(rel.get("id") or ""),
            "relation_type": rtype,
            "from_entry_id": u_raw,
            "to_entry_id": v_raw,
            "earlier_root_id": earlier,
            "later_root_id": later,
            "note": str(rel.get("note") or ""),
        })

    discrepancies: list[dict[str, Any]] = []
    for edge in causal_edges:
        u = by_root[edge["earlier_root_id"]]
        v = by_root[edge["later_root_id"]]
        u_ts = str(u.get("started_at") or u.get("recorded_at") or "")
        v_ts = str(v.get("started_at") or v.get("recorded_at") or "")
        try:
            u_us = journal_query.parse_iso_to_utc_us(u_ts) if u_ts else None
        except Exception:
            u_us = None
        try:
            v_us = journal_query.parse_iso_to_utc_us(v_ts) if v_ts else None
        except Exception:
            v_us = None
        if u_us is not None and v_us is not None and u_us > v_us:
            discrepancies.append({
                "relationship_id": edge["relationship_id"],
                "relation_type": edge["relation_type"],
                "earlier_root_id": edge["earlier_root_id"],
                "later_root_id": edge["later_root_id"],
                "earlier_raw_utc": u_ts,
                "later_raw_utc": v_ts,
                "raw_inversion_ms": round((u_us - v_us) / 1000.0, 2),
                "classification": "uncalibrated_clock_discrepancy",
            })

    raw_utc_order = sorted(roots, key=_sort_key)
    if not causal_edges:
        return {
            "ok": True,
            "entry_count": len(roots),
            "causal_edge_count": 0,
            "uses_logical_clocks": False,
            "raw_utc_order": raw_utc_order,
            "causal_topological_order": raw_utc_order,
            "order_differs_from_raw_utc": False,
            "discrepancies": [],
            "causal_edges": [],
        }

    indeg = {r: 0 for r in roots}
    adj_map: dict[str, list[str]] = {r: [] for r in roots}
    for edge in causal_edges:
        adj_map[edge["earlier_root_id"]].append(edge["later_root_id"])
        indeg[edge["later_root_id"]] += 1
    key_by_root = {r: _sort_key(r) for r in roots}
    heap = [(key_by_root[r], r) for r, d in indeg.items() if d == 0]
    heapq.heapify(heap)
    causal_order: list[str] = []
    while heap:
        _, cur = heapq.heappop(heap)
        causal_order.append(cur)
        for nxt in adj_map[cur]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                heapq.heappush(heap, (key_by_root[nxt], nxt))

    # Append any remaining nodes defensively (should never occur because writes reject cycles).
    if len(causal_order) < len(roots):
        seen_ordered = set(causal_order)
        causal_order.extend(sorted([r for r in roots if r not in seen_ordered], key=key_by_root.__getitem__))

    return {
        "ok": True,
        "entry_count": len(roots),
        "causal_edge_count": len(causal_edges),
        "uses_logical_clocks": False,
        "raw_utc_order": raw_utc_order,
        "causal_topological_order": causal_order,
        "order_differs_from_raw_utc": causal_order != raw_utc_order,
        "discrepancies": discrepancies,
        "causal_edges": causal_edges,
    }


def _fetch_workspace_row(db: sqlite3.Connection) -> dict[str, Any]:
    row = db.execute("SELECT * FROM journal_workspace_state WHERE id = 1").fetchone()
    if not row:
        db.execute(
            "INSERT OR IGNORE INTO journal_workspace_state(id, updated_at) VALUES (1, ?)",
            (_now(),),
        )
        row = db.execute("SELECT * FROM journal_workspace_state WHERE id = 1").fetchone()
    d = dict(row)
    return {
        "record_scope": str(d.get("record_scope") or "effective_only"),
        "where_clause": str(d.get("where_clause") or ""),
        "sort_spec": _safe_json_loads(d.get("sort_spec_json"), [{"col": "started_at", "dir": "desc"}]),
        "hidden_columns": _safe_json_loads(d.get("hidden_columns_json"), []),
        "column_order": _safe_json_loads(d.get("column_order_json"), []),
        "density": str(d.get("density") or "clean"),
        "theme": str(d.get("theme") or "auto"),
        "hover_preview": bool(d.get("hover_preview", 1)),
        "show_system_audit": bool(d.get("show_system_audit", 0)),
        "sort_mode": str(d.get("sort_mode") or "physical"),
        "inspector_open": bool(d.get("inspector_open", 0)),
        "inspector_tab": str(d.get("inspector_tab") or "record"),
        "updated_at": str(d.get("updated_at") or ""),
    }


def get_workspace_state() -> dict[str, Any]:
    with wb.transaction() as db:
        ensure_schema(db)
        return _fetch_workspace_row(db)


def update_workspace_state(patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise ValueError("Provide a JSON object for workspace state updates.")
    sets: list[str] = ["updated_at = ?"]
    vals: list[Any] = [_now()]
    if "record_scope" in patch:
        sc = str(patch["record_scope"] or "effective_only").strip()
        if sc not in journal_query.RECORD_SCOPES:
            sc = "effective_only"
        sets.append("record_scope = ?")
        vals.append(sc)
    if "where_clause" in patch:
        sets.append("where_clause = ?")
        vals.append(str(patch["where_clause"] or ""))
    if "sort_spec" in patch:
        sets.append("sort_spec_json = ?")
        vals.append(json.dumps(patch["sort_spec"] if isinstance(patch["sort_spec"], list) else []))
    if "hidden_columns" in patch:
        sets.append("hidden_columns_json = ?")
        vals.append(json.dumps(patch["hidden_columns"] if isinstance(patch["hidden_columns"], list) else []))
    if "column_order" in patch:
        raw_order = patch["column_order"] if isinstance(patch["column_order"], list) else []
        cleaned_order: list[str] = []
        seen_cols: set[str] = set()
        for item in raw_order:
            cid = str(item or "").strip()
            if cid and cid not in seen_cols:
                seen_cols.add(cid)
                cleaned_order.append(cid)
            if len(cleaned_order) >= 24:
                break
        sets.append("column_order_json = ?")
        vals.append(json.dumps(cleaned_order))
    if "density" in patch:
        dens = str(patch["density"] or "clean").strip().lower()
        if dens not in {"clean", "compact", "detailed", "technical", "comfortable", "spacious"}:
            dens = "clean"
        sets.append("density = ?")
        vals.append(dens)
    if "theme" in patch:
        theme = str(patch["theme"] or "auto").strip().lower()
        if theme not in {"auto", "light", "dark"}:
            theme = "auto"
        sets.append("theme = ?")
        vals.append(theme)
    if "hover_preview" in patch:
        sets.append("hover_preview = ?")
        vals.append(1 if patch["hover_preview"] else 0)
    if "show_system_audit" in patch:
        sets.append("show_system_audit = ?")
        vals.append(1 if patch["show_system_audit"] else 0)
    if "sort_mode" in patch:
        sm = str(patch["sort_mode"] or "physical").strip().lower()
        if sm not in {"physical", "causal"}:
            sm = "physical"
        sets.append("sort_mode = ?")
        vals.append(sm)
    if "inspector_open" in patch:
        sets.append("inspector_open = ?")
        vals.append(1 if patch["inspector_open"] else 0)
    if "inspector_tab" in patch:
        sets.append("inspector_tab = ?")
        vals.append(str(patch["inspector_tab"] or "record"))

    with wb.transaction() as db:
        ensure_schema(db)
        db.execute(
            "INSERT OR IGNORE INTO journal_workspace_state(id, updated_at) VALUES (1, ?)",
            (_now(),),
        )
        db.execute(f"UPDATE journal_workspace_state SET {', '.join(sets)} WHERE id = 1", tuple(vals))
        return _fetch_workspace_row(db)


def _fetch_saved_filters(db: sqlite3.Connection) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in db.execute("SELECT * FROM journal_saved_filters ORDER BY created_at DESC, id ASC").fetchall():
        d = dict(r)
        d["sort_spec"] = _safe_json_loads(d.pop("sort_spec_json", "[]"), [])
        out.append(d)
    return out


def list_saved_filters() -> list[dict[str, Any]]:
    with wb.transaction() as db:
        ensure_schema(db)
        return _fetch_saved_filters(db)


def save_filter(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Provide a JSON object for the saved filter.")
    name = str(payload.get("name") or "").strip() or "Saved Filter"
    sf_id = f"jf-{uuid.uuid4().hex[:10]}"
    record_scope = str(payload.get("record_scope") or "effective_only").strip()
    if record_scope not in journal_query.RECORD_SCOPES:
        record_scope = "effective_only"
    where_clause = str(payload.get("where_clause") or "")
    sort_spec = payload.get("sort_spec") if isinstance(payload.get("sort_spec"), list) else []
    created_at = _now()
    with wb.transaction() as db:
        ensure_schema(db)
        db.execute(
            """INSERT INTO journal_saved_filters(
                 id, name, record_scope, where_clause, sort_spec_json, created_at
               ) VALUES (?, ?, ?, ?, ?, ?)""",
            (sf_id, name, record_scope, where_clause, json.dumps(sort_spec), created_at),
        )
    return {
        "id": sf_id,
        "name": name,
        "record_scope": record_scope,
        "where_clause": where_clause,
        "sort_spec": sort_spec,
        "created_at": created_at,
    }


def delete_saved_filter(filter_id: str) -> list[dict[str, Any]]:
    fid = str(filter_id or "").strip()
    with wb.transaction() as db:
        ensure_schema(db)
        db.execute("DELETE FROM journal_saved_filters WHERE id = ?", (fid,))
        return _fetch_saved_filters(db)


def _fetch_query_history(db: sqlite3.Connection, limit: int = 20) -> list[dict[str, Any]]:
    safe_limit = max(1, min(200, int(limit or 20)))
    out: list[dict[str, Any]] = []
    for r in db.execute(
        "SELECT * FROM journal_query_history ORDER BY id DESC LIMIT ?",
        (safe_limit,),
    ).fetchall():
        d = dict(r)
        d["state"] = _safe_json_loads(d.pop("state_json", "{}"), {})
        out.append(d)
    return out


def list_query_history(limit: int = 20) -> list[dict[str, Any]]:
    with wb.transaction() as db:
        ensure_schema(db)
        return _fetch_query_history(db, limit=limit)


def record_query_history(body: dict[str, Any], preview: str) -> dict[str, Any]:
    snap = {
        "record_scope": str(body.get("record_scope") or "effective_only"),
        "where_clause": str(body.get("where_clause") or ""),
        "sort_spec": body.get("sort_spec") if isinstance(body.get("sort_spec"), list) else [{"col": "started_at", "dir": "desc"}],
        "sort_mode": str(body.get("sort_mode") or "physical"),
    }
    created_at = _now()
    with wb.transaction() as db:
        ensure_schema(db)
        cur = db.execute(
            "INSERT INTO journal_query_history(where_clause, summary_label, state_json, created_at) VALUES (?, ?, ?, ?)",
            (snap["where_clause"], str(preview or ""), json.dumps(snap), created_at),
        )
        row_id = int(cur.lastrowid or 0)
    return {
        "id": row_id,
        "where_clause": snap["where_clause"],
        "summary_label": str(preview or ""),
        "state": snap,
        "created_at": created_at,
    }


def _confine_data_path(raw_path: str) -> tuple[Path, str]:
    """Resolve raw_path strictly inside wb.DATA; reject traversal, symlinks, and external paths."""
    cleaned = str(raw_path or "").strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("Provide a valid evidence file path.")
    raw_obj = Path(cleaned)
    if ".." in raw_obj.parts:
        raise PermissionError("Path traversal outside the workspace data directory is forbidden.")
    base_dir = wb.DATA.resolve()
    try:
        candidate = raw_obj.resolve(strict=False) if raw_obj.is_absolute() else (base_dir / raw_obj).resolve(strict=False)
    except (OSError, ValueError) as exc:
        raise PermissionError("Evidence path escapes the active workspace data directory.") from exc
    if not candidate.is_relative_to(base_dir):
        raise PermissionError("Evidence path escapes the active workspace data directory.")
    rel_posix = candidate.relative_to(base_dir).as_posix()
    return candidate, rel_posix


def read_evidence_snippet(raw_path: str, max_bytes: int = 16384, max_lines: int = 80) -> dict[str, Any]:
    """Read a bounded text preview of an allowlisted evidence file strictly inside wb.DATA."""
    target, rel_posix = _confine_data_path(raw_path)
    suffix = target.suffix.lower()
    if suffix not in _ALLOWED_SNIPPET_SUFFIXES:
        raise ValueError(
            f"Unsupported preview extension '{suffix or '<none>'}'. "
            f"Allowed: {', '.join(sorted(_ALLOWED_SNIPPET_SUFFIXES))}"
        )
    if not target.exists() or not target.is_file():
        raise LookupError("Evidence file not found.")
    byte_cap = max(1, min(131072, int(max_bytes or 16384)))
    line_cap = max(1, min(500, int(max_lines or 80)))
    byte_size = target.stat().st_size
    with target.open("rb") as fh:
        raw_bytes = fh.read(byte_cap + 1)
    truncated = len(raw_bytes) > byte_cap
    if truncated:
        raw_bytes = raw_bytes[:byte_cap]
    text = raw_bytes.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    if len(all_lines) > line_cap:
        all_lines = all_lines[:line_cap]
        truncated = True
    return {
        "ok": True,
        "path": rel_posix,
        "filename": target.name,
        "suffix": suffix,
        "byte_size": byte_size,
        "truncated": truncated,
        "line_count": len(all_lines),
        "snippet": "\n".join(all_lines),
    }


def read_evidence_image(raw_path: str, max_bytes: int = 24 * 1024 * 1024) -> tuple[bytes, str, str]:
    """Read an allowlisted evidence image strictly confined inside wb.DATA."""
    target, _rel_posix = _confine_data_path(raw_path)
    suffix = target.suffix.lower()
    media = _IMAGE_MIME_TYPES.get(suffix)
    if not media:
        raise ValueError(
            f"Unsupported image extension '{suffix or '<none>'}'. "
            f"Allowed: {', '.join(sorted(_IMAGE_MIME_TYPES))}"
        )
    if not target.exists() or not target.is_file():
        raise LookupError("Evidence image not found.")
    byte_size = target.stat().st_size
    if byte_size > max_bytes:
        raise ValueError(f"Evidence image exceeds {max_bytes} byte inline limit.")
    return target.read_bytes(), media, target.name


def verify_evidence_file(raw_path: str, expected_sha256: str = "") -> dict[str, Any]:
    """Compute on-disk SHA-256 for an evidence file strictly confined inside wb.DATA."""
    target, rel_posix = _confine_data_path(raw_path)
    expected = str(expected_sha256 or "").strip().lower()
    if not target.exists() or not target.is_file():
        return {
            "ok": False,
            "path": rel_posix,
            "filename": target.name,
            "sha256_actual": "",
            "sha256_expected": expected,
            "hash_match": False if expected else None,
            "present_on_disk": False,
            "byte_size": 0,
        }
    digest = hashlib.sha256()
    with target.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    actual = digest.hexdigest()
    matched: bool | None = (actual == expected) if expected else None
    return {
        "ok": True,
        "path": rel_posix,
        "filename": target.name,
        "sha256_actual": actual,
        "sha256_expected": expected,
        "hash_match": matched,
        "present_on_disk": True,
        "byte_size": target.stat().st_size,
    }


def sync_from_existing_history() -> int:
    """Idempotently backfill existing scenario runs and session activities into Journal."""
    inserted = 0
    with wb.transaction() as db:
        ensure_schema(db)
        id_by_source_key: dict[str, str] = {
            str(r[0]): str(r[1])
            for r in db.execute("SELECT source_key, id FROM journal_entries WHERE source_key != ''").fetchall()
        }
        existing_node_tuples: set[tuple[str, str, int]] = {
            (str(r[0]), str(r[1]), int(r[2] or 1))
            for r in db.execute(
                """SELECT scenario_run_id, node_id, attempt_index FROM journal_entries
                   WHERE entry_kind = 'automated_action' AND scenario_run_id != '' AND node_id != ''"""
            ).fetchall()
        }
        dev_names: dict[str, str] = {}
        try:
            for r in db.execute("SELECT id, alias, details FROM devices").fetchall():
                rd = dict(r)
                alias = str(rd.get("alias") or "").strip()
                det = _safe_json_loads(rd.get("details"), {})
                dev_names[str(rd.get("id") or "")] = alias or str(det.get("model") or rd.get("id") or "")
        except sqlite3.Error:
            pass
        # 1. Scenario node runs
        try:
            sruns = {
                str(r["id"]): dict(r)
                for r in db.execute(
                    """SELECT sr.*,
                              COALESCE(rev.name, sc.name, '') AS scenario_name,
                              COALESCE(rev.body, sc.body, '{}') AS scenario_snapshot_json
                         FROM scenario_runs sr
                         LEFT JOIN scenario_revisions rev
                           ON rev.scenario_id = sr.scenario_id AND rev.revision = sr.scenario_revision
                         LEFT JOIN scenarios sc
                           ON sc.id = sr.scenario_id"""
                ).fetchall()
            }
            nruns = db.execute("SELECT * FROM scenario_node_runs ORDER BY started_at ASC, rowid ASC").fetchall()
            expanded_node_maps: dict[str, dict[str, dict[str, Any]]] = {}
            for nr_row in nruns:
                nr = dict(nr_row)
                srun_id = str(nr.get("scenario_run_id") or "")
                nid = str(nr.get("node_id") or "")
                att_num = int(nr.get("attempt") or 1)
                skey = f"snode:{srun_id}:{nid}:{att_num}"
                if skey in id_by_source_key or (srun_id, nid, att_num) in existing_node_tuples:
                    continue
                sr = sruns.get(srun_id, {})
                if srun_id not in expanded_node_maps:
                    snap = _safe_json_loads(sr.get("scenario_snapshot_json"), {})
                    node_lookup: dict[str, dict[str, Any]] = {}
                    if isinstance(snap, dict) and isinstance(snap.get("nodes"), list):
                        src_nodes = snap.get("nodes") or []
                        if any(isinstance(n, dict) and n.get("kind") == "blueprint" for n in src_nodes):
                            try:
                                from puma_canvas.engine.blueprint_compiler import expand_scenario_blueprints
                                exp_snap = expand_scenario_blueprints(snap)
                                src_nodes = exp_snap.get("nodes") if isinstance(exp_snap, dict) else src_nodes
                            except Exception:
                                pass
                        for n in src_nodes:
                            if isinstance(n, dict) and n.get("id"):
                                node_lookup[str(n["id"])] = n
                    expanded_node_maps[srun_id] = node_lookup
                node_meta = expanded_node_maps.get(srun_id, {}).get(nid, {})
                ev_refs, sib_rc, sib_err = _discover_and_clean_evidence_refs(
                    [],
                    screenshot_path=str(nr.get("screenshot_path") or ""),
                    gtl_log=str(nr.get("gtl_log") or ""),
                )
                did = str(nr.get("device_id") or node_meta.get("device_id") or "")
                tdid = str(node_meta.get("target_device_id") or "")
                params = dict(node_meta.get("inputs")) if isinstance(node_meta.get("inputs"), dict) else {}
                err_val = str(nr.get("error") or sib_err or "").strip()
                if err_val and "error" not in params:
                    params["error"] = err_val
                raw_rc = nr.get("exit_code")
                exit_code_val = raw_rc if isinstance(raw_rc, int) else sib_rc
                started_at = str(nr.get("started_at") or sr.get("started_at") or _now())
                finished_at = str(nr.get("ended_at") or started_at)
                app_id = str(node_meta.get("app_id") or "")
                app_name = app_id.replace("_", " ").title() if app_id else ""
                act_id = str(node_meta.get("action_id") or "")
                label = str(node_meta.get("label") or act_id or nid)
                fit_obj = _safe_json_loads(sr.get("fitness_json"), {})
                snap_obj = _safe_json_loads(sr.get("scenario_snapshot_json"), {})
                sync_sp = (
                    fit_obj.get("synthetic_provenance")
                    if isinstance(fit_obj, dict) and isinstance(fit_obj.get("synthetic_provenance"), dict)
                    else (
                        snap_obj.get("synthetic_provenance")
                        if isinstance(snap_obj, dict) and isinstance(snap_obj.get("synthetic_provenance"), dict)
                        else None
                    )
                )
                sync_snaps = fit_obj.get("device_snapshots") if isinstance(fit_obj, dict) and isinstance(fit_obj.get("device_snapshots"), dict) else {}
                sync_epochs = fit_obj.get("device_epochs") if isinstance(fit_obj, dict) and isinstance(fit_obj.get("device_epochs"), dict) else {}
                saved = _insert_entry_row(db, {
                    "entry_kind": "automated_action",
                    "device_id": did,
                    "device_label": dev_names.get(did, did),
                    "device_epoch_id": str(sync_epochs.get(did) or _lookup_active_epoch(db, did) or ""),
                    **({"device_snapshot": dict(sync_snaps[did])} if isinstance(sync_snaps.get(did), dict) else {}),
                    **({"synthetic_provenance": dict(sync_sp)} if isinstance(sync_sp, dict) and sync_sp.get("is_synthetic") is True else {}),
                    "scenario_id": str(sr.get("scenario_id") or ""),
                    "scenario_name": str(sr.get("scenario_name") or ""),
                    "scenario_revision": int(sr.get("scenario_revision") or 0),
                    "scenario_run_id": srun_id,
                    "run_id": str(nr.get("run_id") or ""),
                    "node_id": nid,
                    "attempt_index": att_num,
                    "app_id": infer_app_id(app_name, app_id),
                    "app_name": app_name,
                    "action_id": act_id,
                    "action_label": label,
                    "intended_activity": label,
                    "parameters": params,
                    "counterparty_device_id": tdid,
                    "counterparty_device_label": dev_names.get(tdid, tdid),
                    "started_at": started_at,
                    "finished_at": finished_at,
                    "run_outcome": _normalise_run_outcome(str(nr.get("state") or ""), str(nr.get("outcome") or "")),
                    "exit_code": exit_code_val,
                    "practitioner_outcome": "unreviewed",
                    "evidence_refs": ev_refs,
                    "source_key": skey,
                    "_skip_ledger": True,
                })
                id_by_source_key[skey] = saved["id"]
                existing_node_tuples.add((srun_id, nid, att_num))
                inserted += 1
        except sqlite3.Error:
            pass
        # 2. Recording session activities
        try:
            sess_names = {
                str(r["id"]): str(r["name"] or "")
                for r in db.execute("SELECT id, name FROM canvas_recording_sessions").fetchall()
            }
            acts = db.execute("SELECT * FROM canvas_recording_activities ORDER BY seq ASC").fetchall()
            for act_row in acts:
                act = dict(act_row)
                act_id = str(act.get("id") or "")
                skey = f"recact:{act_id}"
                if skey in id_by_source_key:
                    continue
                is_manual = str(act.get("source") or "") == "manual"
                corr_of = str(act.get("correction_of") or "")
                kind = "amendment" if corr_of else ("manual_activity" if is_manual else "automated_action")
                amends_id = id_by_source_key.get(f"recact:{corr_of}", "") if corr_of else ""
                details_obj = _safe_json_loads(act.get("details_json"), {})
                if act.get("details") and "details" not in details_obj:
                    details_obj["details"] = str(act["details"])
                app_name = str(act.get("application") or "")
                app_id = infer_app_id(app_name, str(act.get("app_id") or ""))
                is_attempted_audit = isinstance(details_obj, dict) and details_obj.get("class") == "attempted_execution"
                saved = _insert_entry_row(db, {
                    "entry_kind": kind,
                    "device_id": str(act.get("device_id") or ""),
                    "device_label": str(act.get("device_label") or dev_names.get(str(act.get("device_id") or ""), "")),
                    "scenario_run_id": str(act.get("scenario_run_id") or ""),
                    "run_id": str(act.get("run_id") or ""),
                    "node_id": str(act.get("node_id") or ""),
                    "session_id": str(act.get("session_id") or ""),
                    "session_name": sess_names.get(str(act.get("session_id") or ""), ""),
                    "app_id": app_id,
                    "app_name": app_name,
                    "app_package": str(act.get("app_package") or ""),
                    "app_version": str(act.get("app_version") or ""),
                    "action_id": "manual_activity" if is_manual else str(act.get("activity") or ""),
                    "action_label": str(act.get("activity") or ""),
                    "intended_activity": str(act.get("intended_activity") or act.get("activity") or ""),
                    "parameters": details_obj if isinstance(details_obj, dict) else {},
                    "started_at": str(act.get("occurred_at") or act.get("recorded_at") or _now()),
                    "finished_at": str(act.get("occurred_at") or act.get("recorded_at") or _now()),
                    "run_outcome": "manual" if is_manual else _normalise_run_outcome(str(act.get("execution_outcome") or ""), str(act.get("outcome") or "")),
                    "exit_code": act.get("exit_code"),
                    "practitioner_outcome": "unreviewed",
                    "practitioner_note": str(act.get("details") or "") if is_manual else "",
                    "evidence_refs": _safe_json_loads(act.get("evidence_refs_json"), []),
                    "amends_entry_id": amends_id,
                    "root_entry_id": amends_id or "",
                    "supersedes_entry_id": amends_id,
                    "amendment_reason": "Backfilled session correction" if amends_id else "",
                    "recorded_at": str(act.get("recorded_at") or _now()),
                    "source_key": skey,
                    "origin_class": "system_audit" if is_attempted_audit else _default_origin_class(kind),
                    "_skip_ledger": True,
                })
                id_by_source_key[skey] = saved["id"]
                inserted += 1
        except sqlite3.Error:
            pass
    return inserted


def _hydrate_with_amendments(
    all_rows: list[dict[str, Any]],
    *,
    relationships: list[dict[str, Any]] | None = None,
    device_display_map: dict[str, str] | None = None,
    device_short_map: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    originals: dict[str, dict[str, Any]] = {}
    amendments_by_root: dict[str, list[dict[str, Any]]] = {}
    ordered = sorted(all_rows, key=lambda r: (int(r.get("seq") or 0), str(r.get("id") or "")))
    for row in ordered:
        amends = str(row.get("amends_entry_id") or "")
        root = str(row.get("root_entry_id") or amends or row["id"])
        if row["entry_kind"] == "amendment" and amends:
            amendments_by_root.setdefault(amends, []).append(row)
        elif row["entry_kind"] == "amendment" and root and root != row["id"]:
            amendments_by_root.setdefault(root, []).append(row)
        else:
            item = dict(row)
            item["amendments"] = []
            item["root_entry_id"] = item["id"]
            originals[item["id"]] = item

    rels_by_root: dict[str, list[dict[str, Any]]] = {}
    derived_by_root: dict[str, list[dict[str, Any]]] = {}
    for rel in relationships or []:
        f_id = str(rel.get("from_entry_id") or "")
        t_id = str(rel.get("to_entry_id") or "")
        rtype = str(rel.get("relation_type") or "")
        note = str(rel.get("note") or "")
        rid = str(rel.get("id") or "")
        if f_id:
            rels_by_root.setdefault(f_id, []).append(rel)
            derived_by_root.setdefault(f_id, []).append({
                "relationship_id": rid,
                "relation_type": rtype,
                "direction": "outgoing",
                "peer_entry_id": t_id,
                "note": note,
            })
        if t_id and t_id != f_id:
            rels_by_root.setdefault(t_id, []).append(rel)
            derived_by_root.setdefault(t_id, []).append({
                "relationship_id": rid,
                "relation_type": rtype,
                "direction": "incoming",
                "peer_entry_id": f_id,
                "note": note,
            })

    d_disp = device_display_map or {}
    d_short = device_short_map or {}

    for root_id, am_list in amendments_by_root.items():
        if root_id not in originals:
            continue
        item = originals[root_id]
        am_sorted = sorted(
            am_list,
            key=lambda r: (int(r.get("revision_n") or 1), int(r.get("seq") or 0), str(r.get("id") or "")),
        )
        item["amendments"] = am_sorted
        latest = am_sorted[-1]
        max_rev = max(int(item.get("revision_n") or 1), max(int(a.get("revision_n") or 1) for a in am_sorted))
        item["latest_revision_n"] = max(max_rev, 1 + len(am_sorted))
        item["effective_practitioner_outcome"] = latest["practitioner_outcome"]
        item["effective_note"] = latest["practitioner_note"]
        item["effective_reviewed_at"] = latest["practitioner_reviewed_at"]
        item["effective_intended_activity"] = latest["intended_activity"]
        item["effective_parameters"] = latest["parameters"]
        item["effective_action_label"] = latest["action_label"]
        item["effective_retracted"] = bool(latest.get("retracted"))
        item["effective_retraction_reason"] = str(latest.get("retraction_reason") or "")
        item["effective_session_id"] = str(latest.get("session_id") or "")
        item["effective_session_name"] = str(latest.get("session_name") or "")
        item["effective_expected_artifact"] = str(latest.get("expected_artifact") or "")
        item["effective_media_descriptor"] = str(latest.get("media_descriptor") or "")
        item["effective_origin_class"] = str(latest.get("origin_class") or item.get("origin_class") or _default_origin_class(str(item.get("entry_kind") or "")))
        item["effective_truth_domain"] = str(latest.get("truth_domain") or item.get("truth_domain") or _default_truth_domain(str(item.get("entry_kind") or "")))
        item["effective_relations"] = list(latest.get("relations") or item.get("relations") or [])
        item["effective_evidence_refs"] = list(latest.get("evidence_refs") or [])
        item["evidence_refs"] = list(latest.get("evidence_refs") or [])
        item["effective_app_name"] = str(latest.get("app_name") or "")
        item["app_name"] = str(latest.get("app_name") or "")
        item["effective_app_id"] = str(latest.get("app_id") or "")
        item["app_id"] = infer_app_id(item["app_name"], str(latest.get("app_id") or ""))
        orig_device_id = str(item.get("device_id") or "")
        orig_device_label = str(item.get("device_label") or "")
        latest_device_id = str(latest.get("device_id") or "")
        latest_device_label = str(latest.get("device_label") or "")
        item["effective_device_id"] = latest_device_id
        item["effective_device_label"] = latest_device_label
        if latest_device_id != orig_device_id:
            item["device_snapshot"] = latest.get("device_snapshot")
        item["_device_label_amended"] = latest_device_label != orig_device_label
        item["device_id"] = latest_device_id
        item["device_label"] = latest_device_label
        item["effective_data_direction"] = str(latest.get("data_direction") or "")
        item["data_direction"] = str(latest.get("data_direction") or "")
        item["effective_started_at"] = str(latest.get("started_at") or "")
        item["started_at"] = str(latest.get("started_at") or "")
        item["effective_finished_at"] = str(latest.get("finished_at") or "")
        item["finished_at"] = str(latest.get("finished_at") or "")
        item["amendment_count"] = len(am_sorted)
        am_lp = latest.get("location_provenance") if isinstance(latest.get("location_provenance"), dict) else None
        if am_lp is not None:
            merged_lp = dict(item["location_provenance"]) if isinstance(item.get("location_provenance"), dict) else {}
            for lk, lv in am_lp.items():
                if lk == "physical_travel_claim":
                    continue
                if lv not in (None, "", {}):
                    merged_lp[lk] = lv
            merged_lp["physical_travel_claim"] = False
            eff_sim = bool(item.get("simulated_location") or latest.get("simulated_location"))
            merged_lp["label"] = SIMULATED_LOCATION_LABEL if eff_sim else ""
            item["simulated_location"] = eff_sim
            item["simulated_location_label"] = SIMULATED_LOCATION_LABEL if eff_sim else ""
            item["location_provenance"] = merged_lp
            if latest.get("residual_location_state_possible") is not None:
                _am_res = bool(latest.get("residual_location_state_possible"))
                _am_ce = am_lp.get("cleanup_evidence") if isinstance(am_lp.get("cleanup_evidence"), dict) else None
                if _am_ce is not None and (
                    _am_ce.get("location_reset_attempted") is False
                    or _am_ce.get("location_reset_confirmed") is False
                    or _am_ce.get("reset_location") is False
                ):
                    item["residual_location_state_possible"] = True
                else:
                    item["residual_location_state_possible"] = _am_res

    for item in originals.values():
        did = str(item.get("device_id") or "")
        device_label_amended = bool(item.pop("_device_label_amended", False))
        item["app_id"] = infer_app_id(str(item.get("app_name") or ""), str(item.get("app_id") or ""))
        item.setdefault("latest_revision_n", int(item.get("revision_n") or 1))
        item.setdefault("effective_practitioner_outcome", item["practitioner_outcome"])
        item.setdefault("effective_note", item["practitioner_note"])
        item.setdefault("effective_reviewed_at", item["practitioner_reviewed_at"])
        item.setdefault("effective_intended_activity", item["intended_activity"])
        item.setdefault("effective_parameters", item["parameters"])
        item.setdefault("effective_action_label", item["action_label"])
        item.setdefault("effective_retracted", bool(item.get("retracted")))
        item.setdefault("effective_retraction_reason", str(item.get("retraction_reason") or ""))
        item.setdefault("effective_session_id", str(item.get("session_id") or ""))
        item.setdefault("effective_session_name", str(item.get("session_name") or ""))
        item.setdefault("effective_expected_artifact", str(item.get("expected_artifact") or ""))
        item.setdefault("effective_media_descriptor", str(item.get("media_descriptor") or ""))
        item.setdefault("effective_origin_class", str(item.get("origin_class") or _default_origin_class(str(item.get("entry_kind") or ""))))
        item.setdefault("effective_truth_domain", str(item.get("truth_domain") or _default_truth_domain(str(item.get("entry_kind") or ""))))
        item.setdefault("effective_relations", list(item.get("relations") or []))
        item.setdefault("effective_evidence_refs", list(item.get("evidence_refs") or []))
        item.setdefault("effective_app_name", str(item.get("app_name") or ""))
        item.setdefault("effective_app_id", str(item.get("app_id") or ""))
        item.setdefault("effective_device_label", str(item.get("device_label") or ""))
        item.setdefault("effective_device_id", str(item.get("device_id") or ""))
        item.setdefault("effective_data_direction", str(item.get("data_direction") or ""))
        item.setdefault("effective_started_at", str(item.get("started_at") or ""))
        item.setdefault("effective_finished_at", str(item.get("finished_at") or ""))
        item.setdefault("amendment_count", 0)
        item["relationships"] = list(rels_by_root.get(item["id"], []))
        item["derived_relations"] = list(derived_by_root.get(item["id"], []))
        item["clock_discrepancy"] = None
        short_id = d_short.get(did) or _short_device_id(did)
        item["device_short_id"] = short_id
        snap = item.get("device_snapshot") if isinstance(item.get("device_snapshot"), dict) else None
        if snap is not None and not device_label_amended and (snap.get("alias") or snap.get("model")):
            snap_label = str(snap.get("alias") or snap.get("model") or "").strip()
            item["device_label"] = snap_label
            item["device_display_label"] = snap_label
            item["device_snapshot_used"] = True
        else:
            item["device_display_label"] = (
                str(item.get("device_label") or "") if device_label_amended and item.get("device_label") else (d_disp.get(did) or str(item.get("device_label") or did or ""))
            )
            item["device_snapshot_used"] = False
        base_pd = item.get("provenance_dimensions") if isinstance(item.get("provenance_dimensions"), dict) else None
        if item.get("amendments"):
            latest_am = item["amendments"][-1]
            am_pd = latest_am.get("provenance_dimensions") if isinstance(latest_am.get("provenance_dimensions"), dict) else base_pd
            # Recompute practitioner_verdict and observed_evidence against effective fields.
            eff_pd_in = dict(am_pd or {})
            eff_pd_in.pop("practitioner_verdict", None)
            eff_pd_in.pop("observed_evidence", None)
            if base_pd and eff_pd_in.get("device_environment") in (None, "", "unknown"):
                eff_pd_in["device_environment"] = base_pd.get("device_environment")
            item["provenance_dimensions"] = normalise_provenance_dimensions(item, raw_dimensions=eff_pd_in)
        else:
            item["provenance_dimensions"] = normalise_provenance_dimensions(item, raw_dimensions=base_pd)
        item["epistemic_stages"] = derive_epistemic_stages(item)
    return list(originals.values())


def _has_screenshot_ref(item: dict[str, Any]) -> bool:
    for ref in item.get("evidence_refs") or []:
        if isinstance(ref, dict):
            kind = str(ref.get("kind") or ref.get("type") or "").strip().lower()
            if kind == "screenshot":
                return True
        elif isinstance(ref, str) and "screenshot" in ref.lower():
            return True
    return False


def _enrich_sessions_sql(db: sqlite3.Connection, sup_ids: set[str] | None = None) -> list[dict[str, Any]]:
    """Compute effective non-retracted entry counts and run IDs per session directly in SQL."""
    counts: dict[str, int] = {}
    runs_by_sess: dict[str, set[str]] = {}
    run_counts: dict[tuple[str, str], int] = {}
    try:
        agg_rows = db.execute(
            """SELECT session_id, scenario_run_id, COUNT(*)
               FROM journal_entries
               WHERE session_id != '' AND retracted = 0
               GROUP BY session_id, scenario_run_id"""
        ).fetchall()
        for ar in agg_rows:
            sid = str(ar[0] or "")
            if not sid:
                continue
            srun = str(ar[1] or "").strip()
            cnt = int(ar[2] or 0)
            counts[sid] = counts.get(sid, 0) + cnt
            if srun:
                run_counts[(sid, srun)] = run_counts.get((sid, srun), 0) + cnt
        effective_sup = sup_ids if sup_ids is not None else journal_query._superseded_id_set(db)
        # Notice: do not leave low-selectivity index idx_journal_entries_retracted forcing random seeks.
        if effective_sup:
            sup_list = list(effective_sup)
            for i in range(0, len(sup_list), 500):
                chunk = sup_list[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                for sr in db.execute(
                    f"""SELECT session_id, scenario_run_id, retracted
                        FROM journal_entries INDEXED BY sqlite_autoindex_journal_entries_1
                        WHERE id IN ({ph})""",
                    chunk,
                ).fetchall():
                    if sr[2]:
                        continue
                    sid = str(sr[0] or "")
                    if not sid:
                        continue
                    srun = str(sr[1] or "").strip()
                    counts[sid] = max(0, counts.get(sid, 0) - 1)
                    if srun:
                        key = (sid, srun)
                        run_counts[key] = max(0, run_counts.get(key, 0) - 1)
        for (sid, srun), cnt in run_counts.items():
            if cnt > 0:
                runs_by_sess.setdefault(sid, set()).add(srun)
    except sqlite3.Error:
        pass

    sessions_list: list[dict[str, Any]] = []
    try:
        rows = db.execute(
            "SELECT * FROM canvas_recording_sessions ORDER BY started_at DESC"
        ).fetchall()
        for r in rows:
            d = dict(r)
            sid = str(d.get("id") or "")
            sessions_list.append({
                "id": sid,
                "name": str(d.get("name") or ""),
                "status": str(d.get("status") or ""),
                "started_at": str(d.get("started_at") or ""),
                "stopped_at": str(d.get("stopped_at") or ""),
                "dataset_purpose": str(d.get("dataset_purpose") or "actions_exploratory"),
                "environment_snapshot": _safe_json_loads(d.get("environment_snapshot_json"), {}),
                "entry_count": counts.get(sid, 0),
                "run_ids": sorted(runs_by_sess.get(sid, set())),
            })
    except sqlite3.Error:
        pass
    return sessions_list


def _fetch_lineages(db: sqlite3.Connection, root_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch only the journal_entries rows belonging to the given root IDs (chunked safely)."""
    unique_ids = list(dict.fromkeys(str(rid) for rid in root_ids if rid))
    if not unique_ids:
        return []
    seen_entry_ids: set[str] = set()
    rows_out: list[dict[str, Any]] = []
    chunk_size = 250
    for i in range(0, len(unique_ids), chunk_size):
        chunk = unique_ids[i : i + chunk_size]
        ph = ",".join("?" for _ in chunk)
        fetched = db.execute(
            f"""SELECT * FROM journal_entries
                WHERE id IN ({ph}) OR root_entry_id IN ({ph}) OR amends_entry_id IN ({ph})""",
            (*chunk, *chunk, *chunk),
        ).fetchall()
        for raw_r in fetched:
            eid = str(raw_r["id"])
            if eid in seen_entry_ids:
                continue
            seen_entry_ids.add(eid)
            rows_out.append(_row_to_dict(raw_r))
    rows_out.sort(key=lambda r: (int(r.get("seq") or 0), str(r.get("id") or "")))
    return rows_out


def _fetch_relationships_for_roots(db: sqlite3.Connection, root_ids: list[str]) -> list[dict[str, Any]]:
    """Fetch only journal_relationships touching the given root entry IDs."""
    unique_ids = list(dict.fromkeys(str(rid) for rid in root_ids if rid))
    if not unique_ids:
        return []
    seen_rel_ids: set[str] = set()
    out: list[dict[str, Any]] = []
    chunk_size = 400
    for i in range(0, len(unique_ids), chunk_size):
        chunk = unique_ids[i : i + chunk_size]
        ph = ",".join("?" for _ in chunk)
        fetched = db.execute(
            f"""SELECT * FROM journal_relationships
                WHERE from_entry_id IN ({ph}) OR to_entry_id IN ({ph})
                ORDER BY created_at ASC""",
            (*chunk, *chunk),
        ).fetchall()
        for raw_r in fetched:
            rid = str(raw_r["id"])
            if rid in seen_rel_ids:
                continue
            seen_rel_ids.add(rid)
            out.append(dict(raw_r))
    out.sort(key=lambda r: (str(r.get("created_at") or ""), str(r.get("id") or "")))
    return out


def _enrich_sessions(db: sqlite3.Connection, hydrated_all: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    runs_by_sess: dict[str, set[str]] = {}
    for item in hydrated_all:
        if item.get("effective_retracted"):
            continue
        sid = str(item.get("effective_session_id") or "")
        if not sid:
            continue
        counts[sid] = counts.get(sid, 0) + 1
        srun = str(item.get("scenario_run_id") or "").strip()
        if srun:
            runs_by_sess.setdefault(sid, set()).add(srun)

    sessions_list: list[dict[str, Any]] = []
    try:
        rows = db.execute(
            "SELECT * FROM canvas_recording_sessions ORDER BY started_at DESC"
        ).fetchall()
        for r in rows:
            d = dict(r)
            sid = str(d.get("id") or "")
            sessions_list.append({
                "id": sid,
                "name": str(d.get("name") or ""),
                "status": str(d.get("status") or ""),
                "started_at": str(d.get("started_at") or ""),
                "stopped_at": str(d.get("stopped_at") or ""),
                "dataset_purpose": str(d.get("dataset_purpose") or "actions_exploratory"),
                "environment_snapshot": _safe_json_loads(d.get("environment_snapshot_json"), {}),
                "entry_count": counts.get(sid, 0),
                "run_ids": sorted(runs_by_sess.get(sid, set())),
            })
    except sqlite3.Error:
        pass
    return sessions_list


def participating_phones_and_directions(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    phones: dict[str, dict[str, Any]] = {}
    dirs: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def _touch_phone(did: str, dlabel: str, ts: str) -> dict[str, Any]:
        key = did or dlabel or "unassigned"
        if key not in phones:
            phones[key] = {
                "device_id": did,
                "device_label": dlabel or did or "Unassigned",
                "total_actions": 0,
                "outbound": 0,
                "inbound": 0,
                "bidirectional": 0,
                "local": 0,
                "system": 0,
                "returned": 0,
                "partial": 0,
                "failed": 0,
                "first_seen": ts,
                "last_seen": ts,
            }
        rec = phones[key]
        if ts:
            if not rec["first_seen"] or ts < rec["first_seen"]:
                rec["first_seen"] = ts
            if not rec["last_seen"] or ts > rec["last_seen"]:
                rec["last_seen"] = ts
        return rec

    for e in entries:
        if e.get("entry_kind") == "amendment":
            continue
        ts = str(e.get("started_at") or e.get("recorded_at") or "")
        did = str(e.get("device_id") or "")
        dlabel = str(e.get("device_label") or did or "Unassigned")
        tid = str(e.get("counterparty_device_id") or "")
        tlabel = str(e.get("counterparty_device_label") or tid or ("External / Local" if not tid else tid))
        direction = str(e.get("data_direction") or "local")
        ro = str(e.get("run_outcome") or "")
        prec = _touch_phone(did, dlabel, ts)
        prec["total_actions"] += 1
        if direction in prec:
            prec[direction] += 1
        if ro == "returned":
            prec["returned"] += 1
        elif ro == "partial":
            prec["partial"] += 1
        elif ro == "failed":
            prec["failed"] += 1
        if tid:
            _touch_phone(tid, tlabel, ts)
        app_name = str(e.get("app_name") or e.get("app_id") or "")
        dkey = (did or dlabel, tid or tlabel, direction, app_name)
        if dkey not in dirs:
            dirs[dkey] = {
                "source_device_id": did,
                "source_label": dlabel,
                "target_device_id": tid,
                "target_label": tlabel,
                "data_direction": direction,
                "app_name": app_name,
                "action_count": 0,
                "returned": 0,
                "partial": 0,
                "failed": 0,
                "first_at": ts,
                "last_at": ts,
            }
        drec = dirs[dkey]
        drec["action_count"] += 1
        if ro == "returned":
            drec["returned"] += 1
        elif ro == "partial":
            drec["partial"] += 1
        elif ro == "failed":
            drec["failed"] += 1
        if ts:
            if not drec["first_at"] or ts < drec["first_at"]:
                drec["first_at"] = ts
            if not drec["last_at"] or ts > drec["last_at"]:
                drec["last_at"] = ts

    return {
        "phones": sorted(phones.values(), key=lambda x: (-x["total_actions"], x["device_label"].lower())),
        "directions": sorted(dirs.values(), key=lambda x: (-x["action_count"], x["source_label"].lower(), x["target_label"].lower())),
    }


def _annotate_discrepancies(entries: list[dict[str, Any]], discrepancies: list[dict[str, Any]]) -> None:
    by_root: dict[str, dict[str, Any]] = {}
    for item in entries:
        rid = str(item.get("root_entry_id") or item.get("id") or "")
        if rid:
            by_root[rid] = item
    for disc in discrepancies:
        for key in ("earlier_root_id", "later_root_id"):
            target = by_root.get(str(disc.get(key) or ""))
            if target is not None and target.get("clock_discrepancy") is None:
                target["clock_discrepancy"] = disc


def _phones_and_directions_from_sql_rows(agg_rows: list[sqlite3.Row]) -> dict[str, list[dict[str, Any]]]:
    phones: dict[str, dict[str, Any]] = {}
    dirs: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def _touch_phone(did: str, dlabel: str, min_ts: str, max_ts: str) -> dict[str, Any]:
        key = did or dlabel or "unassigned"
        if key not in phones:
            phones[key] = {
                "device_id": did,
                "device_label": dlabel or did or "Unassigned",
                "total_actions": 0,
                "outbound": 0,
                "inbound": 0,
                "bidirectional": 0,
                "local": 0,
                "system": 0,
                "returned": 0,
                "partial": 0,
                "failed": 0,
                "first_seen": min_ts,
                "last_seen": max_ts,
            }
        rec = phones[key]
        if min_ts and (not rec["first_seen"] or min_ts < rec["first_seen"]):
            rec["first_seen"] = min_ts
        if max_ts and (not rec["last_seen"] or max_ts > rec["last_seen"]):
            rec["last_seen"] = max_ts
        return rec

    for ar in agg_rows:
        did = str(ar[0] or "")
        dlabel = str(ar[1] or did or "Unassigned")
        tid = str(ar[2] or "")
        tlabel = str(ar[3] or tid or ("External / Local" if not tid else tid))
        direction = str(ar[4] or "local")
        app_name = str(ar[5] or ar[6] or "")
        ro = str(ar[7] or "")
        cnt = int(ar[8] or 0)
        min_ts = str(ar[9] or "")
        max_ts = str(ar[10] or "")
        prec = _touch_phone(did, dlabel, min_ts, max_ts)
        prec["total_actions"] += cnt
        if direction in prec:
            prec[direction] += cnt
        if ro == "returned":
            prec["returned"] += cnt
        elif ro == "partial":
            prec["partial"] += cnt
        elif ro == "failed":
            prec["failed"] += cnt
        if tid:
            _touch_phone(tid, tlabel, min_ts, max_ts)
        dkey = (did or dlabel, tid or tlabel, direction, app_name)
        if dkey not in dirs:
            dirs[dkey] = {
                "source_device_id": did,
                "source_label": dlabel,
                "target_device_id": tid,
                "target_label": tlabel,
                "data_direction": direction,
                "app_name": app_name,
                "action_count": 0,
                "returned": 0,
                "partial": 0,
                "failed": 0,
                "first_at": min_ts,
                "last_at": max_ts,
            }
        drec = dirs[dkey]
        drec["action_count"] += cnt
        if ro == "returned":
            drec["returned"] += cnt
        elif ro == "partial":
            drec["partial"] += cnt
        elif ro == "failed":
            drec["failed"] += cnt
        if min_ts and (not drec["first_at"] or min_ts < drec["first_at"]):
            drec["first_at"] = min_ts
        if max_ts and (not drec["last_at"] or max_ts > drec["last_at"]):
            drec["last_at"] = max_ts

    return {
        "phones": sorted(phones.values(), key=lambda x: (-x["total_actions"], x["device_label"].lower())),
        "directions": sorted(dirs.values(), key=lambda x: (-x["action_count"], x["source_label"].lower(), x["target_label"].lower())),
    }


_ALLOWED_LIST_SORT_COLS: dict[str, str] = {
    "started_at": "j.started_at",
    "timestamp": "j.started_at",
    "ts": "j.started_at",
    "seq": "j.seq",
    "id": "j.id",
    "app": "j.app_name",
    "app_name": "j.app_name",
    "device": "j.device_label",
    "device_label": "j.device_label",
    "phone": "j.device_label",
    "outcome": "j.run_outcome",
    "run_outcome": "j.run_outcome",
    "state": "j.run_outcome",
    "review": "j.practitioner_outcome",
    "verdict": "j.practitioner_outcome",
    "practitioner_outcome": "j.practitioner_outcome",
    "duration_ms": "j.duration_ms",
    "entry_kind": "j.entry_kind",
}

_DATASET_META_LOCK = threading.Lock()
_DATASET_META_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
_SNAPSHOT_ROW_COLS = (
    "id, app_id, app_name, session_id, scenario_run_id, retracted, "
    "entry_kind, amends_entry_id, supersedes_entry_id, recorded_at, ledger_hash, payload_sha256"
)


def clear_dataset_meta_cache() -> None:
    """Clear the process-local dataset metadata snapshot cache."""
    with _DATASET_META_LOCK:
        _DATASET_META_CACHE.clear()


def _copy_dataset_meta(meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "sup_ids": set(meta["sup_ids"]),
        "raw_total": meta["raw_total"],
        "eff_total": meta["eff_total"],
        "snapshot_max_seq": meta["snapshot_max_seq"],
        "known_apps": [dict(a) for a in meta["known_apps"]],
        "sess_counts": dict(meta["sess_counts"]),
        "run_counts": dict(meta["run_counts"]),
    }


def _db_file_fingerprint(db: sqlite3.Connection) -> tuple[tuple[str, int, int] | None, tuple[Any, ...]]:
    """Return ``(schema_key, file_fp)`` from read-only stat, SQLite header, WAL, and data_version."""
    try:
        db_rows = db.execute("PRAGMA database_list").fetchall()
    except sqlite3.Error:
        return None, ()
    db_file = ""
    for row in db_rows:
        if row[1] == "main":
            db_file = str(row[2] or "").strip()
            break
    if not db_file:
        return None, ()
    try:
        st = os.stat(db_file)
    except OSError:
        return None, ()
    if not st.st_ino:
        return None, ()
    schema_key = (os.path.normcase(os.path.abspath(db_file)), int(st.st_ino), int(st.st_ctime_ns))
    header_slice = b""
    page_size = 4096
    if st.st_size >= 100:
        try:
            with open(db_file, "rb") as fh:
                hdr = fh.read(100)
        except OSError:
            return None, ()
        if len(hdr) >= 100:
            header_slice = hdr[24:44]
            raw_ps = int.from_bytes(hdr[16:18], "big")
            page_size = 65536 if raw_ps == 1 else (raw_ps if raw_ps >= 512 else 4096)
    wal_fp: tuple[int, int, bytes, bytes] = (0, 0, b"", b"")
    wal_path = f"{db_file}-wal"
    try:
        wst = os.stat(wal_path)
    except FileNotFoundError:
        wst = None
    except OSError:
        return None, ()
    if wst is not None:
        try:
            with open(wal_path, "rb") as wfh:
                wal_head = wfh.read(32)
                wal_tail = b""
                frame_sz = 24 + page_size
                if wst.st_size >= 32 + frame_sz:
                    n_frames = (wst.st_size - 32) // frame_sz
                    wfh.seek(32 + (n_frames - 1) * frame_sz)
                    wal_tail = wfh.read(24)
                elif wst.st_size >= 24:
                    wfh.seek(wst.st_size - 24)
                    wal_tail = wfh.read(24)
            wal_fp = (int(wst.st_mtime_ns), int(wst.st_size), wal_head, wal_tail)
        except OSError:
            return None, ()
    try:
        dv_row = db.execute("PRAGMA data_version").fetchone()
        data_version = int(dv_row[0] or 0) if dv_row else 0
    except sqlite3.Error:
        return None, ()
    return schema_key, (int(st.st_mtime_ns), int(st.st_size), header_slice, wal_fp, data_version)


def _dataset_snapshot_key(
    db: sqlite3.Connection,
    *,
    max_seq: int | None = None,
    _file_fp: tuple[Any, ...] | None = None,
) -> tuple[tuple[Any, ...], int, int]:
    """Return ``(cache_key, cnt_val, seq_val)`` bound to file state and table endpoints."""
    file_fp = _file_fp if _file_fp is not None else _db_file_fingerprint(db)[1]
    norm_max_seq = int(max_seq) if max_seq is not None else None
    if norm_max_seq is not None:
        row = db.execute(
            "SELECT COUNT(*), COALESCE(MIN(seq), 0), COALESCE(MAX(seq), 0) FROM journal_entries WHERE seq <= ?",
            (norm_max_seq,),
        ).fetchone()
    else:
        row = db.execute(
            "SELECT COUNT(*), COALESCE(MIN(seq), 0), COALESCE(MAX(seq), 0) FROM journal_entries"
        ).fetchone()
    cnt_val = int(row[0] or 0)
    min_seq = int(row[1] or 0)
    seq_val = int(row[2] or 0)
    if cnt_val:
        tail = db.execute(
            f"SELECT {_SNAPSHOT_ROW_COLS} FROM journal_entries WHERE seq = ? ORDER BY id DESC LIMIT 1",
            (seq_val,),
        ).fetchone()
        head = db.execute(
            f"SELECT {_SNAPSHOT_ROW_COLS} FROM journal_entries WHERE seq = ? ORDER BY id ASC LIMIT 1",
            (min_seq,),
        ).fetchone()
        tail_fp = tuple("" if v is None else v for v in tail) if tail else ()
        head_fp = tuple("" if v is None else v for v in head) if head else ()
    else:
        tail_fp = ()
        head_fp = ()
    return (str(wb.DATA), norm_max_seq, file_fp, cnt_val, min_seq, seq_val, head_fp, tail_fp), cnt_val, seq_val


def _get_dataset_meta_cached(
    db: sqlite3.Connection,
    *,
    max_seq: int | None = None,
    sup_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Return cached append-only metadata (sup_ids, raw_total, eff_total, known_apps, sess_counts, run_counts)."""
    schema_key, file_fp = _db_file_fingerprint(db)
    use_cache = (sup_ids is None) and (schema_key is not None)
    ckey, cnt_val, seq_val = _dataset_snapshot_key(db, max_seq=max_seq, _file_fp=file_fp)
    full_key = (schema_key, ckey)
    if use_cache:
        with _DATASET_META_LOCK:
            cached = _DATASET_META_CACHE.get(full_key)
            if cached is not None:
                return _copy_dataset_meta(cached)
    eff_sup = set(sup_ids) if sup_ids is not None else journal_query._superseded_id_set(db, max_seq=max_seq)
    seq_where = "WHERE seq <= ?" if max_seq is not None else ""
    seq_binds = (int(max_seq),) if max_seq is not None else ()
    # Single compact GROUP BY pass gathers known_apps AND session entry counts simultaneously!
    apps_by_key: dict[str, dict[str, str]] = {}
    sess_counts: dict[str, int] = {}
    run_counts: dict[tuple[str, str], int] = {}
    for r_aid, r_aname, r_sid, r_srun, r_ret, r_cnt in db.execute(
        f"SELECT app_id, app_name, session_id, scenario_run_id, retracted, COUNT(*) "
        f"FROM journal_entries {seq_where} GROUP BY app_id, app_name, session_id, scenario_run_id, retracted",
        seq_binds,
    ).fetchall():
        name = str(r_aname or r_aid or "").strip()
        if name:
            aid = infer_app_id(name, str(r_aid or ""))
            akey = aid or name.lower()
            if akey not in apps_by_key:
                apps_by_key[akey] = {"id": aid or name, "name": name or aid}
        sid = str(r_sid or "")
        if sid and not r_ret:
            c = int(r_cnt or 0)
            sess_counts[sid] = sess_counts.get(sid, 0) + c
            srun = str(r_srun or "").strip()
            if srun:
                rk = (sid, srun)
                run_counts[rk] = run_counts.get(rk, 0) + c
    sup_in_scope = 0
    if eff_sup:
        sup_list = list(eff_sup)
        for i in range(0, len(sup_list), 500):
            chunk = sup_list[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            for sr_sid, sr_srun, sr_ret in db.execute(
                f"SELECT session_id, scenario_run_id, retracted FROM journal_entries "
                f"WHERE id IN ({ph})" + (" AND +seq <= ?" if max_seq is not None else ""),
                (*chunk, *((int(max_seq),) if max_seq is not None else ())),
            ).fetchall():
                sup_in_scope += 1
                if sr_ret:
                    continue
                sid = str(sr_sid or "")
                if sid:
                    sess_counts[sid] = max(0, sess_counts.get(sid, 0) - 1)
                    srun = str(sr_srun or "").strip()
                    if srun:
                        rk = (sid, srun)
                        run_counts[rk] = max(0, run_counts.get(rk, 0) - 1)
    known_apps = sorted(apps_by_key.values(), key=lambda a: a["name"].lower())
    meta = {
        "sup_ids": eff_sup,
        "raw_total": cnt_val,
        "eff_total": max(0, cnt_val - sup_in_scope),
        "snapshot_max_seq": seq_val,
        "known_apps": known_apps,
        "sess_counts": sess_counts,
        "run_counts": run_counts,
    }
    if use_cache:
        with _DATASET_META_LOCK:
            if full_key not in _DATASET_META_CACHE and len(_DATASET_META_CACHE) >= 12:
                _DATASET_META_CACHE.pop(next(iter(_DATASET_META_CACHE)))
            _DATASET_META_CACHE[full_key] = _copy_dataset_meta(meta)
    return _copy_dataset_meta(meta)


def _sessions_from_meta(db: sqlite3.Connection, meta: dict[str, Any]) -> list[dict[str, Any]]:
    counts = meta["sess_counts"]
    run_counts = meta["run_counts"]
    runs_by_sess: dict[str, set[str]] = {}
    for (sid, srun), cnt in run_counts.items():
        if cnt > 0:
            runs_by_sess.setdefault(sid, set()).add(srun)
    sessions_list: list[dict[str, Any]] = []
    try:
        for r in db.execute("SELECT * FROM canvas_recording_sessions ORDER BY started_at DESC").fetchall():
            d = dict(r)
            sid = str(d.get("id") or "")
            sessions_list.append({
                "id": sid,
                "name": str(d.get("name") or ""),
                "status": str(d.get("status") or ""),
                "started_at": str(d.get("started_at") or ""),
                "stopped_at": str(d.get("stopped_at") or ""),
                "dataset_purpose": str(d.get("dataset_purpose") or "actions_exploratory"),
                "environment_snapshot": _safe_json_loads(d.get("environment_snapshot_json"), {}),
                "entry_count": counts.get(sid, 0),
                "run_ids": sorted(runs_by_sess.get(sid, set())),
            })
    except sqlite3.Error:
        pass
    return sessions_list


def _known_apps_sql(db: sqlite3.Connection, *, max_seq: int | None = None) -> list[dict[str, str]]:
    """Return distinct apps across the entire Journal (via snapshot metadata cache)."""
    try:
        return list(_get_dataset_meta_cached(db, max_seq=max_seq)["known_apps"])
    except sqlite3.Error:
        return []


def _compute_dataset_total_sql(
    db: sqlite3.Connection,
    *,
    record_scope: str = "effective_only",
    sup_ids: set[str] | None = None,
    max_seq: int | None = None,
) -> tuple[int, int]:
    """Return ``(scope_total_rows, raw_total_rows)`` using SQL without Python hydration."""
    if max_seq is not None:
        raw_total = int(db.execute("SELECT COUNT(*) FROM journal_entries WHERE seq <= ?", (int(max_seq),)).fetchone()[0] or 0)
    else:
        raw_total = int(db.execute("SELECT COUNT(*) FROM journal_entries").fetchone()[0] or 0)
    if record_scope in ("effective_only", "all_including_tombstones"):
        eff_sup = sup_ids if sup_ids is not None else journal_query._superseded_id_set(db, max_seq=max_seq)
        sup_cnt = 0
        if eff_sup:
            sup_list = list(eff_sup)
            for i in range(0, len(sup_list), 500):
                chunk = sup_list[i : i + 500]
                ph = ",".join("?" for _ in chunk)
                if max_seq is not None:
                    sup_cnt += int(
                        db.execute(
                            f"SELECT COUNT(*) FROM journal_entries WHERE id IN ({ph}) AND +seq <= ?",
                            (*chunk, int(max_seq)),
                        ).fetchone()[0]
                        or 0
                    )
                else:
                    sup_cnt += len(chunk)
        return max(0, raw_total - sup_cnt), raw_total
    where_sql, binds, _, _ = journal_query.compile_journal_query(
        {"record_scope": record_scope, **({"max_seq": max_seq} if max_seq is not None else {})}
    )
    from_sql = journal_query.FROM_JOIN_SQL if "t." in where_sql else "FROM journal_entries j"
    sc_total = int(db.execute(f"SELECT COUNT(*) {from_sql} {where_sql}", binds).fetchone()[0] or 0)
    return sc_total, raw_total


def _compute_summary_and_pnd_sql(
    db: sqlite3.Connection,
    *,
    clauses: list[str],
    binds: list[Any],
    sup_ids: set[str],
    from_sql: str = "FROM journal_entries j",
    include_pnd: bool = True,
) -> tuple[dict[str, int], dict[str, list[dict[str, Any]]]]:
    """Compute exact effective-row summary counters and phone/direction aggregates in SQL."""
    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    has_filters = bool(clauses)
    root_expr = (
        "CASE WHEN j.entry_kind = 'amendment' "
        "THEN COALESCE(NULLIF(j.root_entry_id, ''), NULLIF(j.amends_entry_id, ''), j.id) "
        "ELSE j.id END"
    )
    grp_rows = db.execute(
        f"""SELECT
              j.device_id, j.device_label, j.counterparty_device_id, j.counterparty_device_label,
              j.data_direction, j.app_name, j.app_id,
              j.run_outcome, j.practitioner_outcome, j.retracted, j.entry_kind,
              COUNT(*),
              MIN(j.started_at),
              MAX(j.started_at)
            {from_sql}
            {where_sql}
            GROUP BY j.device_id, j.device_label, j.counterparty_device_id, j.counterparty_device_label,
                     j.data_direction, j.app_name, j.app_id,
                     j.run_outcome, j.practitioner_outcome, j.retracted, j.entry_kind""",
        binds,
    ).fetchall()
    sum_total = sum_ret = sum_part = sum_fail = sum_conf = sum_unab = sum_unrev = sum_retracted = sum_manual = 0
    pnd_buckets: dict[tuple[str, ...], list[Any]] = {}
    for gr in grp_rows:
        ro, po, ret, ek, cnt = str(gr[7] or ""), str(gr[8] or ""), int(gr[9] or 0), str(gr[10] or ""), int(gr[11] or 0)
        sum_total += cnt
        if ro == "returned":
            sum_ret += cnt
        if ro == "partial" or po == "partial":
            sum_part += cnt
        if ro == "failed" or po == "failed":
            sum_fail += cnt
        if po == "confirmed":
            sum_conf += cnt
        if po == "unable_to_confirm":
            sum_unab += cnt
        if po == "unreviewed":
            sum_unrev += cnt
        if ret:
            sum_retracted += cnt
        if ek == "manual_activity":
            sum_manual += cnt
        if include_pnd:
            key = (
                str(gr[0] or ""), str(gr[1] or ""), str(gr[2] or ""), str(gr[3] or ""),
                str(gr[4] or ""), str(gr[5] or ""), str(gr[6] or ""), ro,
            )
            mn, mx = str(gr[12] or ""), str(gr[13] or "")
            cur = pnd_buckets.get(key)
            if cur is None:
                pnd_buckets[key] = [*key, cnt, mn, mx]
            else:
                cur[8] += cnt
                if mn and (not cur[9] or mn < cur[9]):
                    cur[9] = mn
                if mx and (not cur[10] or mx > cur[10]):
                    cur[10] = mx

    if sup_ids:
        sup_list = list(sup_ids)
        sup_where = f"AND ({' AND '.join(clauses)})" if clauses else ""
        sup_from = (
            "FROM journal_entries j LEFT JOIN journal_entry_time_index t ON t.entry_id = j.id"
            if "t." in sup_where
            else "FROM journal_entries j"
        )
        for i in range(0, len(sup_list), 500):
            chunk = sup_list[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            for sr in db.execute(
                f"""SELECT
                      j.device_id, j.device_label, j.counterparty_device_id, j.counterparty_device_label,
                      j.data_direction, j.app_name, j.app_id,
                      j.run_outcome, j.practitioner_outcome, j.retracted, j.entry_kind
                    {sup_from}
                    WHERE j.id IN ({ph}) {sup_where}""",
                (*chunk, *binds),
            ).fetchall():
                ro, po, ret, ek = str(sr[7] or ""), str(sr[8] or ""), int(sr[9] or 0), str(sr[10] or "")
                sum_total -= 1
                if ro == "returned":
                    sum_ret -= 1
                if ro == "partial" or po == "partial":
                    sum_part -= 1
                if ro == "failed" or po == "failed":
                    sum_fail -= 1
                if po == "confirmed":
                    sum_conf -= 1
                if po == "unable_to_confirm":
                    sum_unab -= 1
                if po == "unreviewed":
                    sum_unrev -= 1
                if ret:
                    sum_retracted -= 1
                if ek == "manual_activity":
                    sum_manual -= 1
                if include_pnd:
                    key = (
                        str(sr[0] or ""), str(sr[1] or ""), str(sr[2] or ""), str(sr[3] or ""),
                        str(sr[4] or ""), str(sr[5] or ""), str(sr[6] or ""), ro,
                    )
                    cur = pnd_buckets.get(key)
                    if cur is not None:
                        cur[8] -= 1

    # Count active amendments whose root is manual_activity using unary '+' to force PK lookup.
    manual_amend_cnt = 0
    am_where = f"AND ({' AND '.join(clauses)})" if clauses else ""
    am_rows = db.execute(
        f"""SELECT j.id, {root_expr} AS rid
            {from_sql}
            WHERE j.entry_kind = 'amendment' {am_where}""",
        binds,
    ).fetchall()
    eff_am_rids = [str(r[1]) for r in am_rows if str(r[0]) not in sup_ids and r[1]]
    if eff_am_rids:
        for i in range(0, len(eff_am_rids), 500):
            chunk = eff_am_rids[i : i + 500]
            ph = ",".join("?" for _ in chunk)
            manual_amend_cnt += int(
                db.execute(
                    f"SELECT COUNT(*) FROM journal_entries WHERE id IN ({ph}) AND +entry_kind = 'manual_activity'",
                    chunk,
                ).fetchone()[0]
                or 0
            )

    if has_filters:
        amend_cnt = 0
        if eff_am_rids:
            eff_am_set = set(eff_am_rids)
            all_am_links = db.execute(
                "SELECT a.amends_entry_id, COUNT(*) "
                "FROM journal_entries a "
                "WHERE a.entry_kind = 'amendment' AND a.amends_entry_id != '' "
                "GROUP BY a.amends_entry_id"
            ).fetchall()
            amend_cnt = sum(int(r[1]) for r in all_am_links if str(r[0]) in eff_am_set)
    else:
        amend_cnt = int(
            db.execute(
                "SELECT COUNT(*) FROM journal_entries WHERE entry_kind = 'amendment' AND amends_entry_id != ''"
            ).fetchone()[0]
            or 0
        )

    summary = {
        "total": max(0, sum_total),
        "returned": max(0, sum_ret),
        "partial": max(0, sum_part),
        "failed": max(0, sum_fail),
        "confirmed": max(0, sum_conf),
        "unable": max(0, sum_unab),
        "unreviewed": max(0, sum_unrev),
        "retracted": max(0, sum_retracted),
        "manual": max(0, sum_manual) + manual_amend_cnt,
        "amendments": amend_cnt,
    }
    if include_pnd:
        live_pnd = [v for v in pnd_buckets.values() if v[8] > 0]
        pnd = _phones_and_directions_from_sql_rows(live_pnd)
    else:
        pnd = {"phones": [], "directions": []}
    return summary, pnd


def count_entries(
    *,
    record_scope: str = "effective_only",
    include_system_audit: bool = True,
    include_retracted: bool = True,
    include_archived_epochs: bool = True,
    max_seq: int | None = None,
) -> int:
    """Count Journal entries in SQL without hydrating rows in Python."""
    norm_scope = str(record_scope or "effective_only").strip()
    if norm_scope not in journal_query.RECORD_SCOPES:
        norm_scope = "effective_only"
    with wb.transaction() as db:
        ensure_schema(db)
        if include_system_audit and include_retracted and include_archived_epochs:
            sc_total, _ = _compute_dataset_total_sql(db, record_scope=norm_scope, max_seq=max_seq)
            return sc_total
        params_in: dict[str, Any] = {
            "record_scope": norm_scope,
            "include_system_audit": bool(include_system_audit),
            "include_retracted": bool(include_retracted),
        }
        if max_seq is not None:
            params_in["max_seq"] = int(max_seq)
        if not include_archived_epochs:
            try:
                ep_rows = db.execute("SELECT id FROM device_epochs WHERE is_active = 1").fetchall()
                ep_ids = [str(r[0]) for r in ep_rows if r[0]]
                if ep_ids:
                    params_in["active_epoch_ids"] = ep_ids
            except sqlite3.Error:
                pass
        where_sql, binds, _, _ = journal_query.compile_journal_query(params_in)
        from_sql = journal_query.FROM_JOIN_SQL if "t." in where_sql else "FROM journal_entries j"
        return int(db.execute(f"SELECT COUNT(*) {from_sql} {where_sql}", binds).fetchone()[0] or 0)


def list_entries(
    *,
    device_id: str = "",
    device_ids: list[str] | None = None,
    scenario_run_id: str = "",
    scenario_run_ids: list[str] | None = None,
    session_id: str = "",
    app_id: str = "",
    app_ids: list[str] | None = None,
    from_iso: str = "",
    to_iso: str = "",
    outcome: str = "",
    outcomes: list[str] | None = None,
    triage: str = "",
    evidence_mode: str = "",
    col_filters: dict[str, Any] | None = None,
    entry_kind: str = "",
    search: str = "",
    include_amendments: bool = False,
    entry_ids: list[str] | None = None,
    limit: int = 500,
    offset: int = 0,
    sort_col: str = "",
    sort_dir: str = "",
    max_seq: int | None = None,
    include_system_audit: bool = True,
    include_retracted: bool = True,
    include_archived_epochs: bool = True,
    record_scope: str = "effective_only",
    where_clause: str = "",
    origin_class: str = "",
    has_screenshot: bool = False,
    sort_mode: str = "physical",
) -> dict[str, Any]:
    norm_scope = str(record_scope or "effective_only").strip()
    if norm_scope not in journal_query.RECORD_SCOPES:
        norm_scope = "effective_only"
    norm_sort = str(sort_mode or "physical").strip().lower()
    if norm_sort not in {"physical", "causal"}:
        norm_sort = "physical"
    where_expr = str(where_clause or "").strip()
    norm_offset = max(0, int(offset or 0))
    norm_max_seq = max(0, int(max_seq)) if max_seq not in (None, "") else None

    from_dt = _parse_iso(from_iso) if from_iso else None
    to_dt = _parse_iso(to_iso) if to_iso else None
    id_filter = {str(x).strip() for x in entry_ids if str(x).strip()} if entry_ids is not None else None
    dev_id_filter: set[str] | None = None
    if device_ids:
        cleaned_devs = {str(x).strip() for x in device_ids if str(x).strip()}
        if cleaned_devs:
            dev_id_filter = cleaned_devs
    if device_id:
        dev_id_filter = (dev_id_filter or set()) | {str(device_id).strip()}
    srun_id_filter: set[str] | None = None
    if scenario_run_ids:
        cleaned_sruns = {str(x).strip() for x in scenario_run_ids if str(x).strip()}
        if cleaned_sruns:
            srun_id_filter = cleaned_sruns
    if scenario_run_id:
        srun_id_filter = (srun_id_filter or set()) | {str(scenario_run_id).strip()}
    app_filter: set[str] = set()
    if app_ids:
        app_filter.update(str(x).strip().lower() for x in app_ids if str(x).strip())
    if app_id and str(app_id).strip():
        app_filter.add(str(app_id).strip().lower())
    out_filter_set: set[str] = set()
    if outcomes:
        out_filter_set.update(str(x).strip().lower() for x in outcomes if str(x).strip())
    out_filter = str(outcome or "").strip().lower()
    if out_filter:
        out_filter_set.add(out_filter)
    triage_key = str(triage or "").strip().lower()
    ev_mode = str(evidence_mode or "").strip().lower()
    if has_screenshot:
        ev_mode = "screenshot"
    cf_dict = col_filters if isinstance(col_filters, dict) else {}
    q = str(search or "").strip().lower()
    kind_filter = str(entry_kind or "").strip().lower()
    origin_filter = str(origin_class or "").strip().lower()
    norm_sort_col = str(sort_col or "").strip().lower()
    norm_sort_dir = "ASC" if str(sort_dir or "").strip().lower() == "asc" else "DESC"
    sort_sql_expr = _ALLOWED_LIST_SORT_COLS.get(norm_sort_col, "j.started_at")
    if not norm_sort_col:
        norm_sort_dir = "DESC"

    # Fast SQL-driven path for bounded physical pages (including include_system_audit=False,
    # date bounds, offset pagination, and all server-side toolbar/column filters).
    can_use_sql_fast_path = (
        bool(limit and limit > 0)
        and norm_sort == "physical"
        and not include_amendments
        and norm_scope in ("effective_only", "all_including_tombstones")
        and not where_expr
        and not kind_filter
        and id_filter is None
        and not bool(cf_dict.get("clock_skew_only"))
    )

    if can_use_sql_fast_path:
        with wb.transaction() as db:
            ensure_schema(db)
            devices_list, display_map, short_map = _build_device_display_maps(db)
            clock_map = _build_device_clock_map(db)
            meta = _get_dataset_meta_cached(db, max_seq=norm_max_seq)
            snapshot_max_seq = norm_max_seq if norm_max_seq is not None else int(meta["snapshot_max_seq"])
            sup_ids = meta["sup_ids"]
            known_apps = list(meta["known_apps"])
            if norm_scope in ("effective_only", "all_including_tombstones"):
                scope_total_rows, raw_total_rows = int(meta["eff_total"]), int(meta["raw_total"])
            else:
                scope_total_rows, raw_total_rows = _compute_dataset_total_sql(
                    db,
                    record_scope=norm_scope,
                    sup_ids=sup_ids,
                    max_seq=norm_max_seq,
                )

            clauses: list[str] = []
            binds: list[Any] = []
            needs_time_join = False
            if norm_max_seq is not None:
                clauses.append("j.seq <= ?")
                binds.append(norm_max_seq)
            if not include_retracted and norm_scope != "all_including_tombstones":
                clauses.append("j.retracted = 0")
            if not include_system_audit:
                clauses.append(journal_query.system_audit_exclusion_sql("j"))
            if not include_archived_epochs:
                try:
                    ep_rows = db.execute("SELECT id FROM device_epochs WHERE is_active = 1").fetchall()
                    active_ep_ids = [str(r[0]) for r in ep_rows if r[0]]
                    if active_ep_ids:
                        ph = ",".join("?" for _ in active_ep_ids)
                        clauses.append(f"(j.device_epoch_id = '' OR j.device_epoch_id IN ({ph}))")
                        binds.extend(active_ep_ids)
                except sqlite3.Error:
                    pass
            if from_dt or to_dt:
                journal_query.sync_time_index(db)
                needs_time_join = True
                if from_dt:
                    clauses.append("t.occurred_at_us >= ?")
                    binds.append(journal_query.parse_iso_to_utc_us(from_dt.isoformat()))
                if to_dt:
                    clauses.append("t.occurred_at_us <= ?")
                    binds.append(journal_query.parse_iso_to_utc_us(to_dt.isoformat()))
            if origin_filter:
                clauses.append("LOWER(j.origin_class) = ?")
                binds.append(origin_filter)
            if ev_mode == "screenshot":
                clauses.append(journal_query.VIRTUAL_BOOL_SQL["has_screenshot"])
            elif ev_mode == "any":
                clauses.append("(j.evidence_refs_json != '' AND j.evidence_refs_json != '[]')")
            elif ev_mode == "none":
                clauses.append("(j.evidence_refs_json = '' OR j.evidence_refs_json = '[]')")
            if dev_id_filter is not None:
                dev_list = sorted(dev_id_filter)
                ph = ",".join("?" for _ in dev_list)
                clauses.append(
                    f"(j.device_id IN ({ph}) OR j.counterparty_device_id IN ({ph}) "
                    f"OR (j.entry_kind = 'amendment' AND EXISTS ("
                    f"SELECT 1 FROM journal_entries r "
                    f"WHERE r.id = COALESCE(NULLIF(j.root_entry_id, ''), NULLIF(j.amends_entry_id, ''), j.id) "
                    f"AND r.counterparty_device_id IN ({ph}))))"
                )
                binds.extend(dev_list)
                binds.extend(dev_list)
                binds.extend(dev_list)
            if app_filter:
                app_list = sorted(app_filter)
                ph = ",".join("?" for _ in app_list)
                clauses.append(f"(LOWER(j.app_id) IN ({ph}) OR LOWER(j.app_name) IN ({ph}))")
                binds.extend(app_list)
                binds.extend(app_list)
            if srun_id_filter is not None:
                sr_list = sorted(srun_id_filter)
                ph = ",".join("?" for _ in sr_list)
                clauses.append(f"j.scenario_run_id IN ({ph})")
                binds.extend(sr_list)
            if session_id:
                clauses.append(
                    "(j.session_id = ? OR (j.entry_kind = 'amendment' AND EXISTS ("
                    "SELECT 1 FROM journal_entries r "
                    "WHERE r.id = COALESCE(NULLIF(j.root_entry_id, ''), NULLIF(j.amends_entry_id, ''), j.id) "
                    "AND r.session_id = ?"
                    ")))"
                )
                binds.extend([session_id, session_id])
            if out_filter_set:
                out_list = sorted(out_filter_set)
                ph = ",".join("?" for _ in out_list)
                exec_sql, exec_binds = journal_query.exec_state_sql_clause(out_list, "j")
                clauses.append(f"(LOWER(j.practitioner_outcome) IN ({ph}) OR LOWER(j.run_outcome) IN ({ph}) OR {exec_sql})")
                binds.extend(out_list)
                binds.extend(out_list)
                binds.extend(exec_binds)
            if triage_key:
                if triage_key == "confirmed":
                    clauses.append("LOWER(j.practitioner_outcome) = 'confirmed'")
                elif triage_key == "partial":
                    clauses.append("(LOWER(j.practitioner_outcome) = 'partial' OR LOWER(j.run_outcome) = 'partial')")
                elif triage_key == "failed":
                    clauses.append("(LOWER(j.practitioner_outcome) = 'failed' OR LOWER(j.run_outcome) = 'failed')")
                elif triage_key == "unable":
                    clauses.append("LOWER(j.practitioner_outcome) = 'unable_to_confirm'")
                elif triage_key == "unreviewed":
                    clauses.append("LOWER(j.practitioner_outcome) = 'unreviewed'")
                elif triage_key == "manual":
                    clauses.append(
                        "(j.entry_kind = 'manual_activity' OR (j.entry_kind = 'amendment' AND EXISTS ("
                        "SELECT 1 FROM journal_entries r WHERE r.id = COALESCE(NULLIF(j.root_entry_id, ''), NULLIF(j.amends_entry_id, ''), j.id) "
                        "AND +r.entry_kind = 'manual_activity')))"
                    )
                elif triage_key == "amendments":
                    clauses.append("(j.entry_kind = 'amendment' OR j.revision_n > 1)")
                elif triage_key == "retracted":
                    clauses.append("j.retracted = 1")
            if cf_dict:
                if cf_dict.get("hide_skipped"):
                    clauses.append("LOWER(COALESCE(j.run_outcome, '')) NOT IN ('skipped', 'not executed', 'not_executed', 'cancelled')")
                cf_exec = [str(x).strip().lower() for x in (cf_dict.get("exec_states") or []) if str(x).strip()]
                if cf_exec:
                    ex_sql, ex_binds = journal_query.exec_state_sql_clause(cf_exec, "j")
                    if ex_sql:
                        clauses.append(ex_sql)
                        binds.extend(ex_binds)
                cf_verd = [str(x).strip().lower() for x in (cf_dict.get("verdicts") or []) if str(x).strip()]
                if cf_verd:
                    ph = ",".join("?" for _ in cf_verd)
                    clauses.append(f"LOWER(j.practitioner_outcome) IN ({ph})")
                    binds.extend(cf_verd)
                cf_ev = str(cf_dict.get("evidence_mode") or "").strip().lower()
                if cf_ev and not ev_mode:
                    if cf_ev == "screenshot":
                        clauses.append(journal_query.VIRTUAL_BOOL_SQL["has_screenshot"])
                    elif cf_ev == "any":
                        clauses.append("(j.evidence_refs_json != '' AND j.evidence_refs_json != '[]')")
                    elif cf_ev == "none":
                        clauses.append("(j.evidence_refs_json = '' OR j.evidence_refs_json = '[]')")
                cf_id = str(cf_dict.get("id") or "").strip().lower()
                if cf_id:
                    esc_id = journal_query._escape_like_literal(cf_id)
                    clauses.append("(LOWER(j.id) LIKE ? ESCAPE '\\' OR LOWER(printf('jrn-%04d', j.seq)) LIKE ? ESCAPE '\\')")
                    binds.extend([f"%{esc_id}%", f"%{esc_id}%"])
                cf_act = str(cf_dict.get("activity") or "").strip().lower()
                if cf_act:
                    pat_act = f"%{journal_query._escape_like_literal(cf_act)}%"
                    act_cols = ("j.action_label", "j.intended_activity", "j.action_id", "j.session_name", "j.scenario_name", "j.parameters_json")
                    clauses.append("(" + " OR ".join(f"LOWER(COALESCE({c}, '')) LIKE ? ESCAPE '\\'" for c in act_cols) + ")")
                    binds.extend([pat_act] * len(act_cols))
                cf_notes = str(cf_dict.get("notes") or "").strip().lower()
                if cf_notes:
                    pat_n = f"%{journal_query._escape_like_literal(cf_notes)}%"
                    clauses.append("LOWER(COALESCE(j.practitioner_note, '')) LIKE ? ESCAPE '\\'")
                    binds.append(pat_n)
            if q:
                escaped_q = journal_query._escape_like_literal(q)
                pat = f"%{escaped_q}%"
                search_cols = (
                    "j.id",
                    "j.device_label",
                    "j.scenario_name",
                    "j.app_name",
                    "j.app_package",
                    "j.action_label",
                    "j.intended_activity",
                    "j.practitioner_note",
                    "j.amendment_reason",
                    "j.session_name",
                    "j.expected_artifact",
                    "j.media_descriptor",
                    "j.parameters_json",
                )
                ors = " OR ".join(f"LOWER(COALESCE({col}, '')) LIKE ? ESCAPE '\\'" for col in search_cols)
                clauses.append(f"({ors})")
                binds.extend([pat] * len(search_cols))

            from_sql = (
                "FROM journal_entries j LEFT JOIN journal_entry_time_index t ON t.entry_id = j.id"
                if needs_time_join
                else "FROM journal_entries j"
            )
            where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
            root_expr = (
                "CASE WHEN j.entry_kind = 'amendment' "
                "THEN COALESCE(NULLIF(j.root_entry_id, ''), NULLIF(j.amends_entry_id, ''), j.id) "
                "ELSE j.id END"
            )
            if sort_sql_expr == "j.id":
                order_sql = f"ORDER BY j.id {norm_sort_dir}, j.seq DESC"
            elif sort_sql_expr == "j.seq":
                order_sql = f"ORDER BY j.seq {norm_sort_dir}, j.id ASC"
            else:
                order_sql = f"ORDER BY {sort_sql_expr} {norm_sort_dir}, j.seq DESC, j.id ASC"

            if q:
                # Single scan for search queries so LIKE runs once instead of multiple times.
                raw_matches = db.execute(
                    f"""SELECT j.id, {root_expr} AS rid, j.entry_kind,
                               j.device_id, j.device_label, j.counterparty_device_id, j.counterparty_device_label,
                               j.data_direction, j.app_name, j.app_id,
                               j.run_outcome, j.practitioner_outcome, j.retracted,
                               COALESCE(NULLIF(j.started_at, ''), j.recorded_at) AS ts, j.seq
                        {from_sql}
                        {where_sql}
                        {order_sql}""",
                    binds,
                ).fetchall()
                eff_matches = [r for r in raw_matches if str(r[0]) not in sup_ids]
                top_root_ids = [str(r[1]) for r in eff_matches[norm_offset : norm_offset + int(limit)] if r[1]]
                matched_rids = [str(r[1]) for r in eff_matches if r[1]]
                amend_rids = [str(r[1]) for r in eff_matches if r[2] == "amendment" and r[1]]
                manual_amend_cnt = 0
                if amend_rids:
                    for i in range(0, len(amend_rids), 500):
                        chunk = amend_rids[i : i + 500]
                        ph = ",".join("?" for _ in chunk)
                        manual_amend_cnt += int(
                            db.execute(
                                f"SELECT COUNT(*) FROM journal_entries WHERE id IN ({ph}) AND +entry_kind = 'manual_activity'",
                                chunk,
                            ).fetchone()[0]
                            or 0
                        )
                amend_cnt = 0
                if matched_rids:
                    for i in range(0, len(matched_rids), 500):
                        chunk = matched_rids[i : i + 500]
                        ph = ",".join("?" for _ in chunk)
                        amend_cnt += int(
                            db.execute(
                                f"SELECT COUNT(*) FROM journal_entries WHERE entry_kind = 'amendment' AND amends_entry_id IN ({ph})",
                                chunk,
                            ).fetchone()[0]
                            or 0
                        )
                summary = {
                    "total": len(eff_matches),
                    "returned": sum(1 for r in eff_matches if r[10] == "returned"),
                    "partial": sum(1 for r in eff_matches if r[10] == "partial" or r[11] == "partial"),
                    "failed": sum(1 for r in eff_matches if r[10] == "failed" or r[11] == "failed"),
                    "confirmed": sum(1 for r in eff_matches if r[11] == "confirmed"),
                    "unable": sum(1 for r in eff_matches if r[11] == "unable_to_confirm"),
                    "unreviewed": sum(1 for r in eff_matches if r[11] == "unreviewed"),
                    "retracted": sum(1 for r in eff_matches if r[12]),
                    "manual": sum(1 for r in eff_matches if r[2] == "manual_activity") + manual_amend_cnt,
                    "amendments": amend_cnt,
                }
                pnd_map: dict[tuple[str, ...], list[Any]] = {}
                for r in eff_matches:
                    key = (
                        str(r[3] or ""), str(r[4] or ""), str(r[5] or ""), str(r[6] or ""),
                        str(r[7] or ""), str(r[8] or ""), str(r[9] or ""), str(r[10] or ""),
                    )
                    ts_val = str(r[13] or "")
                    cur = pnd_map.get(key)
                    if cur is None:
                        pnd_map[key] = [*key, 1, ts_val, ts_val]
                    else:
                        cur[8] += 1
                        if ts_val and (not cur[9] or ts_val < cur[9]):
                            cur[9] = ts_val
                        if ts_val and (not cur[10] or ts_val > cur[10]):
                            cur[10] = ts_val
                pnd = _phones_and_directions_from_sql_rows(list(pnd_map.values()))
            else:
                # Reverse/forward ordered scan for exact effective page window (skipping `norm_offset` effective rows).
                top_root_ids = []
                eff_skipped = 0
                target_needed = int(limit)
                batch_limit = max((norm_offset + target_needed) if norm_offset > 0 else target_needed * 2, 200)
                offset_scan = 0
                while len(top_root_ids) < target_needed:
                    batch = db.execute(
                        f"""SELECT j.id, {root_expr} AS rid
                            {from_sql}
                            {where_sql}
                            {order_sql}
                            LIMIT ? OFFSET ?""",
                        (*binds, batch_limit, offset_scan),
                    ).fetchall()
                    if not batch:
                        break
                    for bid, brid in batch:
                        if str(bid) not in sup_ids and brid:
                            if eff_skipped < norm_offset:
                                eff_skipped += 1
                                continue
                            top_root_ids.append(str(brid))
                            if len(top_root_ids) >= target_needed:
                                break
                    if len(batch) < batch_limit:
                        break
                    offset_scan += batch_limit
                    batch_limit = max(target_needed * 2, 500)

                summary, pnd = _compute_summary_and_pnd_sql(
                    db,
                    clauses=clauses,
                    binds=binds,
                    sup_ids=sup_ids,
                    from_sql=from_sql,
                    include_pnd=True,
                )

            lineage_rows = _fetch_lineages(db, top_root_ids)
            rel_rows = _fetch_relationships_for_roots(db, top_root_ids)
            sessions_list = _sessions_from_meta(db, meta)
            step_lookup = _build_run_step_lookup(db, lineage_rows)

        hydrated_page = _hydrate_with_amendments(
            lineage_rows,
            relationships=rel_rows,
            device_display_map=display_map,
            device_short_map=short_map,
        )
        timeline = analyze_causal_timeline(hydrated_page, rel_rows)
        _annotate_discrepancies(hydrated_page, timeline["discrepancies"])
        _annotate_device_clock(hydrated_page, clock_map)
        _annotate_provenance_dimensions(hydrated_page, _device_env_map_from_known_devices(devices_list))
        _annotate_run_step_linkage(hydrated_page, step_lookup)
        order_pos = {rid: idx for idx, rid in enumerate(top_root_ids)}
        hydrated_page.sort(key=lambda r: order_pos.get(r["id"], len(order_pos)))
        page_entries = hydrated_page[: int(limit)]
        return {
            "entries": page_entries,
            "summary": summary,
            "filtered_total": summary["total"],
            "total_rows": scope_total_rows,
            "raw_total_rows": raw_total_rows,
            "pagination": {
                "offset": norm_offset,
                "limit": int(limit),
                "returned": len(page_entries),
                "filtered_total": summary["total"],
                "total_rows": scope_total_rows,
                "raw_total_rows": raw_total_rows,
                "has_more": (norm_offset + len(page_entries)) < summary["total"],
                "snapshot_max_seq": snapshot_max_seq,
            },
            "phones": pnd["phones"],
            "directions": pnd["directions"],
            "known_devices": devices_list,
            "known_sessions": sessions_list,
            "known_apps": known_apps,
            "clock_discrepancies": timeline["discrepancies"],
        }

    with wb.transaction() as db:
        ensure_schema(db)
        snapshot_max_seq = (
            norm_max_seq
            if norm_max_seq is not None
            else int(db.execute("SELECT COALESCE(MAX(seq), 0) FROM journal_entries").fetchone()[0] or 0)
        )
        if norm_max_seq is not None:
            rows = [_row_to_dict(r) for r in db.execute("SELECT * FROM journal_entries WHERE seq <= ? ORDER BY seq ASC", (norm_max_seq,)).fetchall()]
        else:
            rows = [_row_to_dict(r) for r in db.execute("SELECT * FROM journal_entries ORDER BY seq ASC").fetchall()]
        rel_rows = [dict(r) for r in db.execute("SELECT * FROM journal_relationships ORDER BY created_at ASC").fetchall()]
        devices_list, display_map, short_map = _build_device_display_maps(db)
        clock_map = _build_device_clock_map(db)
        known_apps = _known_apps_sql(db, max_seq=snapshot_max_seq)
        scope_total_rows, raw_total_rows = _compute_dataset_total_sql(db, record_scope=norm_scope, max_seq=norm_max_seq)
        where_root_ids: set[str] | None = None
        if where_expr or norm_scope not in ("effective_only", "all_including_tombstones"):
            q_res = journal_query.run_journal_query(
                db,
                {
                    "where_clause": where_expr,
                    "record_scope": norm_scope,
                    "limit": 0,
                    **({"max_seq": norm_max_seq} if norm_max_seq is not None else {}),
                },
            )
            where_root_ids = {
                str(r.get("root_entry_id") or r.get("amends_entry_id") or r["id"])
                for r in q_res["rows"]
            }
        hydrated = _hydrate_with_amendments(
            rows,
            relationships=rel_rows,
            device_display_map=display_map,
            device_short_map=short_map,
        )
        active_epoch_ids: set[str] | None = None
        if not include_archived_epochs:
            try:
                ep_rows = db.execute("SELECT id FROM device_epochs WHERE is_active = 1").fetchall()
                active_epoch_ids = {str(r["id"]) for r in ep_rows if r["id"]}
            except sqlite3.Error:
                active_epoch_ids = None
        sessions_list = _enrich_sessions(db, hydrated)

    snode_pairs = (
        {
            (str(it.get("scenario_run_id") or ""), str(it.get("node_id") or ""))
            for it in hydrated
            if str(it.get("source_key") or "").startswith("snode:")
            and it.get("scenario_run_id")
            and it.get("node_id")
        }
        if not include_system_audit
        else set()
    )
    filtered: list[dict[str, Any]] = []
    for item in hydrated:
        if where_root_ids is not None and item["id"] not in where_root_ids:
            continue
        if not include_retracted and norm_scope != "all_including_tombstones" and item.get("effective_retracted"):
            continue
        if active_epoch_ids:
            item_ep = str(item.get("device_epoch_id") or "").strip()
            if item_ep and item_ep not in active_epoch_ids:
                continue
        if not include_system_audit:
            params_obj = item.get("effective_parameters") or item.get("parameters") or {}
            is_attempted_class = isinstance(params_obj, dict) and params_obj.get("class") == "attempted_execution"
            run_out_low = str(item.get("run_outcome") or "").strip().lower()
            is_attempted_stub = is_attempted_class and (
                run_out_low in {"", "not executed", "not_executed"}
                or (
                    str(item.get("source_key") or "").startswith("recact:")
                    and (str(item.get("scenario_run_id") or ""), str(item.get("node_id") or "")) in snode_pairs
                )
            )
            if (
                item.get("effective_origin_class") == "system_audit"
                or item.get("entry_kind") == "lifecycle_event"
                or is_attempted_stub
            ):
                continue
        if origin_filter and str(item.get("effective_origin_class") or "").lower() != origin_filter:
            continue
        if ev_mode == "screenshot" and not _has_screenshot_ref(item):
            continue
        if ev_mode == "any" and not (item.get("evidence_refs") or []):
            continue
        if ev_mode == "none" and (item.get("evidence_refs") or []):
            continue
        if id_filter is not None and item["id"] not in id_filter:
            continue
        if dev_id_filter is not None and item["device_id"] not in dev_id_filter and item["counterparty_device_id"] not in dev_id_filter:
            continue
        if app_filter:
            e_aid = str(item.get("app_id") or "").lower()
            e_an = str(item.get("app_name") or "").lower()
            if e_aid not in app_filter and e_an not in app_filter:
                continue
        if srun_id_filter is not None and item["scenario_run_id"] not in srun_id_filter:
            continue
        if session_id and item.get("effective_session_id") != session_id and item["session_id"] != session_id:
            continue
        if kind_filter and item["entry_kind"] != kind_filter:
            continue
        if out_filter_set:
            eff_p = str(item.get("effective_practitioner_outcome") or "unreviewed").lower()
            ro = str(item.get("run_outcome") or "").lower()
            if eff_p not in out_filter_set and ro not in out_filter_set:
                continue
        if triage_key:
            eff_p = str(item.get("effective_practitioner_outcome") or "unreviewed").lower()
            ro = str(item.get("run_outcome") or "").lower()
            if triage_key == "confirmed" and eff_p != "confirmed":
                continue
            if triage_key == "partial" and eff_p != "partial" and ro != "partial":
                continue
            if triage_key == "failed" and eff_p != "failed" and ro != "failed":
                continue
            if triage_key == "unable" and eff_p != "unable_to_confirm":
                continue
            if triage_key == "unreviewed" and eff_p != "unreviewed":
                continue
            if triage_key == "manual" and item.get("entry_kind") != "manual_activity":
                continue
            if triage_key == "amendments" and int(item.get("amendment_count") or 0) <= 0 and item.get("entry_kind") != "amendment":
                continue
            if triage_key == "retracted" and not item.get("effective_retracted"):
                continue
        if cf_dict:
            ro_low = str(item.get("run_outcome") or "").lower()
            if cf_dict.get("hide_skipped") and ro_low in {"skipped", "not executed", "not_executed", "cancelled"}:
                continue
            cf_verd = {str(x).strip().lower() for x in (cf_dict.get("verdicts") or []) if str(x).strip()}
            if cf_verd and str(item.get("effective_practitioner_outcome") or "unreviewed").lower() not in cf_verd:
                continue
            cf_notes = str(cf_dict.get("notes") or "").strip().lower()
            if cf_notes and cf_notes not in str(item.get("effective_note") or "").lower():
                continue
        if from_dt or to_dt:
            item_dt = _parse_iso(item.get("started_at") or item.get("recorded_at"))
            if not item_dt:
                continue
            if from_dt and item_dt < from_dt:
                continue
            if to_dt and item_dt > to_dt:
                continue
        if q:
            hay = " ".join([
                str(item.get("id") or ""),
                item.get("device_label", ""),
                item.get("device_display_label", ""),
                item.get("scenario_name", ""),
                item.get("app_name", ""),
                item.get("app_package", ""),
                item.get("effective_action_label", ""),
                item.get("effective_intended_activity", ""),
                item.get("effective_note", ""),
                item.get("amendment_reason", ""),
                item.get("effective_session_name", ""),
                item.get("session_name", ""),
                item.get("effective_expected_artifact", ""),
                item.get("effective_media_descriptor", ""),
                json.dumps(item.get("effective_parameters", {}), ensure_ascii=False),
            ]).lower()
            if q not in hay:
                continue
        filtered.append(item)

    if rel_rows:
        timeline = analyze_causal_timeline(filtered, rel_rows)
        _annotate_discrepancies(filtered, timeline["discrepancies"])
        disc_list = timeline["discrepancies"]
    else:
        timeline = {"causal_topological_order": [], "discrepancies": []}
        disc_list = []
    _annotate_device_clock(filtered, clock_map)
    _annotate_provenance_dimensions(filtered, _device_env_map_from_known_devices(devices_list))
    with wb.transaction() as db:
        step_lookup = _build_run_step_lookup(db, filtered)
    _annotate_run_step_linkage(filtered, step_lookup)
    if cf_dict.get("clock_skew_only"):
        filtered = [e for e in filtered if e.get("clock_discrepancy")]

    if norm_sort == "causal" and rel_rows:
        order_idx = {rid: idx for idx, rid in enumerate(timeline["causal_topological_order"])}
        filtered.sort(key=lambda r: order_idx.get(r["id"], len(order_idx)))
    else:
        filtered.sort(key=lambda r: (r.get("started_at") or r.get("recorded_at") or "", r.get("seq") or 0, r.get("id") or ""), reverse=True)

    total_matching = len(filtered)
    sliced = filtered[norm_offset : norm_offset + int(limit)] if (limit and limit > 0) else filtered

    summary = {
        "total": total_matching,
        "returned": sum(1 for e in filtered if e.get("run_outcome") == "returned"),
        "partial": sum(1 for e in filtered if e.get("run_outcome") == "partial" or e.get("effective_practitioner_outcome") == "partial"),
        "failed": sum(1 for e in filtered if e.get("run_outcome") == "failed" or e.get("effective_practitioner_outcome") == "failed"),
        "confirmed": sum(1 for e in filtered if e.get("effective_practitioner_outcome") == "confirmed"),
        "unable": sum(1 for e in filtered if e.get("effective_practitioner_outcome") == "unable_to_confirm"),
        "unreviewed": sum(1 for e in filtered if e.get("effective_practitioner_outcome") == "unreviewed"),
        "retracted": sum(1 for e in filtered if e.get("effective_retracted")),
        "manual": sum(1 for e in filtered if e.get("entry_kind") == "manual_activity"),
        "amendments": sum(int(e.get("amendment_count") or 0) for e in filtered),
    }
    pnd = participating_phones_and_directions(filtered)
    result: dict[str, Any] = {
        "entries": sliced,
        "summary": summary,
        "filtered_total": total_matching,
        "total_rows": scope_total_rows,
        "raw_total_rows": raw_total_rows,
        "pagination": {
            "offset": norm_offset,
            "limit": int(limit),
            "returned": len(sliced),
            "filtered_total": total_matching,
            "total_rows": scope_total_rows,
            "raw_total_rows": raw_total_rows,
            "has_more": (norm_offset + len(sliced)) < total_matching if (limit and limit > 0) else False,
            "snapshot_max_seq": snapshot_max_seq,
        },
        "phones": pnd["phones"],
        "directions": pnd["directions"],
        "known_devices": devices_list,
        "known_sessions": sessions_list,
        "known_apps": known_apps,
        "clock_discrepancies": timeline["discrepancies"],
    }
    if include_amendments:
        root_ids = {e["id"] for e in filtered}
        result["amendment_rows"] = [r for r in rows if r["entry_kind"] == "amendment" and r["amends_entry_id"] in root_ids]
    return result


def query_entries(body: dict[str, Any]) -> dict[str, Any]:
    """Execute a structured WHERE query via journal_query, hydrate matches, and analyze causal order."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object for the journal query.")
    sort_mode = str(body.get("sort_mode") or "physical").strip().lower()
    if sort_mode not in {"physical", "causal"}:
        sort_mode = "physical"

    q_params = dict(body)
    with wb.transaction() as db:
        ensure_schema(db)
        if q_params.get("include_archived_epochs") is False:
            try:
                ep_rows = db.execute("SELECT id FROM device_epochs WHERE is_active = 1").fetchall()
                ep_ids = [str(r[0]) for r in ep_rows if r[0]]
                if ep_ids:
                    q_params["active_epoch_ids"] = ep_ids
            except sqlite3.Error:
                pass
        q_res = journal_query.run_journal_query(db, q_params)
        matched_root_ids = list(dict.fromkeys(
            str(r.get("root_entry_id") or r.get("amends_entry_id") or r["id"])
            for r in q_res["rows"]
        ))
        lineage_rows = _fetch_lineages(db, matched_root_ids)
        rel_rows = _fetch_relationships_for_roots(db, matched_root_ids)
        devices_list, display_map, short_map = _build_device_display_maps(db)
        clock_map = _build_device_clock_map(db)
        step_lookup = _build_run_step_lookup(db, lineage_rows)
        hydrated_all = _hydrate_with_amendments(
            lineage_rows,
            relationships=rel_rows,
            device_display_map=display_map,
            device_short_map=short_map,
        )
        hydrated_by_root = {item["id"]: item for item in hydrated_all}
        meta = _get_dataset_meta_cached(
            db,
            max_seq=q_res["snapshot_max_seq"] if q_params.get("max_seq") not in (None, "") else None,
        )
        sessions_list = _sessions_from_meta(db, meta)
        known_apps = list(meta["known_apps"])
        # Compute full server-side summary across ALL matching rows (not just the loaded page!).
        w_sql, w_binds, _, _ = journal_query.compile_journal_query(q_params)
        sum_from = journal_query.FROM_JOIN_SQL if "t." in w_sql else "FROM journal_entries j"
        sum_row = db.execute(
            f"""SELECT
                  COUNT(*),
                  SUM(CASE WHEN j.run_outcome = 'returned' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.run_outcome = 'partial' OR j.practitioner_outcome = 'partial' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.run_outcome = 'failed' OR j.practitioner_outcome = 'failed' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.practitioner_outcome = 'confirmed' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.practitioner_outcome = 'unable_to_confirm' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.practitioner_outcome = 'unreviewed' THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.retracted = 1 THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.entry_kind = 'manual_activity' OR (j.entry_kind = 'amendment' AND EXISTS (
                      SELECT 1 FROM journal_entries r
                      WHERE r.id = COALESCE(NULLIF(j.root_entry_id, ''), NULLIF(j.amends_entry_id, ''), j.id)
                      AND +r.entry_kind = 'manual_activity')) THEN 1 ELSE 0 END),
                  SUM(CASE WHEN j.entry_kind = 'amendment' THEN CASE WHEN j.revision_n > 1 THEN j.revision_n - 1 ELSE 1 END ELSE 0 END)
                {sum_from} {w_sql}""",
            w_binds,
        ).fetchone()
        server_summary = {
            "total": int(sum_row[0] or 0),
            "returned": int(sum_row[1] or 0),
            "partial": int(sum_row[2] or 0),
            "failed": int(sum_row[3] or 0),
            "confirmed": int(sum_row[4] or 0),
            "unable": int(sum_row[5] or 0),
            "unreviewed": int(sum_row[6] or 0),
            "retracted": int(sum_row[7] or 0),
            "manual": int(sum_row[8] or 0),
            "amendments": int(sum_row[9] or 0),
        }

    rows_out: list[dict[str, Any]] = []
    matched_roots: dict[str, dict[str, Any]] = {}
    for raw_r in q_res["rows"]:
        r = _row_to_dict(raw_r)
        root_id = str(r.get("root_entry_id") or r.get("amends_entry_id") or r["id"])
        hyd = hydrated_by_root.get(root_id)
        did = str(r.get("device_id") or "")
        r["app_id"] = infer_app_id(str(r.get("app_name") or ""), str(r.get("app_id") or ""))
        r["device_short_id"] = short_map.get(did) or _short_device_id(did)
        snap = r.get("device_snapshot") if isinstance(r.get("device_snapshot"), dict) else None
        if snap is not None and (snap.get("alias") or snap.get("model")):
            snap_label = str(snap.get("alias") or snap.get("model") or "").strip()
            r["device_label"] = snap_label
            r["device_display_label"] = snap_label
            r["device_snapshot_used"] = True
        else:
            r["device_display_label"] = display_map.get(did) or str(r.get("device_label") or did or "")
            r["device_snapshot_used"] = False
        if hyd is not None:
            matched_roots[root_id] = hyd
            for eff_key in (
                "amendments",
                "amendment_count",
                "latest_revision_n",
                "effective_practitioner_outcome",
                "effective_note",
                "effective_reviewed_at",
                "effective_intended_activity",
                "effective_parameters",
                "effective_action_label",
                "effective_retracted",
                "effective_retraction_reason",
                "effective_session_id",
                "effective_session_name",
                "effective_expected_artifact",
                "effective_media_descriptor",
                "effective_origin_class",
                "effective_truth_domain",
                "effective_relations",
                "relationships",
                "derived_relations",
                "simulated_location",
                "simulated_location_label",
                "location_provenance",
                "residual_location_state_possible",
            ):
                r[eff_key] = hyd[eff_key]
        r["clock_discrepancy"] = None
        rows_out.append(r)

    matched_list = list(matched_roots.values())
    timeline = analyze_causal_timeline(matched_list, rel_rows)
    _annotate_discrepancies(matched_list, timeline["discrepancies"])
    _annotate_device_clock(rows_out, clock_map)
    _annotate_provenance_dimensions(rows_out, _device_env_map_from_known_devices(devices_list))
    _annotate_run_step_linkage(rows_out, step_lookup)
    disc_by_root: dict[str, dict[str, Any]] = {}
    for disc in timeline["discrepancies"]:
        disc_by_root.setdefault(str(disc["earlier_root_id"]), disc)
        disc_by_root.setdefault(str(disc["later_root_id"]), disc)
    for r in rows_out:
        root_id = str(r.get("root_entry_id") or r.get("amends_entry_id") or r["id"])
        r["clock_discrepancy"] = disc_by_root.get(root_id)

    if sort_mode == "causal":
        order_idx = {rid: idx for idx, rid in enumerate(timeline["causal_topological_order"])}
        rows_out.sort(key=lambda r: (order_idx.get(str(r.get("root_entry_id") or r["id"]), len(order_idx)), int(r.get("seq") or 0)))

    if body.get("record_history", True) and q_res["preview"] != "<none>":
        record_query_history(body, q_res["preview"])

    q_offset = int(q_res["offset"])
    q_limit = int(q_res["limit"])
    q_filtered_total = int(q_res["filtered_total"])
    q_total_rows = int(q_res["total_rows"])
    q_snap_seq = int(q_res["snapshot_max_seq"])
    return {
        "rows": rows_out,
        "entries": rows_out,
        "summary": server_summary,
        "filtered_total": q_filtered_total,
        "total_rows": q_total_rows,
        "pagination": {
            "offset": q_offset,
            "limit": q_limit,
            "returned": len(rows_out),
            "filtered_total": q_filtered_total,
            "total_rows": q_total_rows,
            "has_more": (q_offset + len(rows_out)) < q_filtered_total if q_limit > 0 else False,
            "snapshot_max_seq": q_snap_seq,
        },
        "preview": q_res["preview"],
        "query_ms": q_res["query_ms"],
        "record_scope": q_res["record_scope"],
        "where_clause": q_res["where_clause"],
        "clock_discrepancies": timeline["discrepancies"],
        "causal_timeline": timeline,
        "known_devices": devices_list,
        "known_sessions": sessions_list,
        "known_apps": known_apps,
    }


_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_SAFE_ADB_SERIAL_RE = re.compile(r"^[A-Za-z0-9._:\-\[\]]{1,128}$")


def capture_phone_screenshot(device_id: str, *, timeout: int = 15) -> dict[str, Any]:
    """Capture a PNG screenshot from a registered, authorised phone into DATA/journal_attachments/."""
    did = str(device_id or "").strip() if isinstance(device_id, str) else ""
    if not did:
        raise ScreenshotCaptureError("Select a registered phone before capturing a screenshot.", status_code=400)

    with wb.transaction() as db:
        row = db.execute("SELECT id, serial, alias, details FROM devices WHERE id = ?", (did,)).fetchone()
    if not row:
        raise ScreenshotCaptureError(
            "The selected phone is not registered or authorised in this workbench.",
            status_code=400,
        )
    det = _safe_json_loads(row["details"], {})
    is_syn = bool(
        det.get("is_synthetic")
        or str(det.get("device_origin") or "").strip().lower() == "synthetic"
        or str(det.get("transport") or "") == "Simulated fixture"
    )
    if is_syn:
        raise ScreenshotCaptureError(
            "Cannot capture a live screenshot from a synthetic fixture device.",
            status_code=409,
        )
    serial = str(row["serial"] or "").strip()
    if not serial or serial.startswith("-") or not _SAFE_ADB_SERIAL_RE.fullmatch(serial):
        raise ScreenshotCaptureError(
            "The registered phone does not have a valid ADB serial. Reconnect and refresh devices.",
            status_code=409,
        )

    adb_bin = shutil.which("adb")
    if not adb_bin:
        raise ScreenshotCaptureError(
            "ADB is not available on PATH. Install Android Platform Tools and retry.",
            status_code=503,
        )

    try:
        proc = subprocess.run(
            [adb_bin, "-s", serial, "exec-out", "screencap", "-p"],
            capture_output=True,
            timeout=max(1, int(timeout or 15)),
            check=False,
        )
    except FileNotFoundError as exc:
        raise ScreenshotCaptureError(
            "ADB executable could not be started. Verify Android Platform Tools installation.",
            status_code=503,
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ScreenshotCaptureError(
            "Timed out waiting for a screenshot from the phone. Check the USB/wireless connection and screen lock.",
            status_code=503,
        ) from exc
    except OSError as exc:
        raise ScreenshotCaptureError(
            f"ADB screenshot capture failed: {exc}",
            status_code=503,
        ) from exc

    if proc.returncode != 0:
        err_text = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        err_low = err_text.lower()
        if any(tok in err_low for tok in ("not found", "offline", "unauthorized", "no devices", "closed")):
            raise ScreenshotCaptureError(
                "Phone is disconnected, offline, or not authorised for ADB debugging. Reconnect and unlock the phone.",
                status_code=409,
            )
        detail = f" ({err_text[:180]})" if err_text else ""
        raise ScreenshotCaptureError(
            f"Could not capture screenshot from the phone over ADB{detail}.",
            status_code=503,
        )

    png_bytes = proc.stdout if isinstance(proc.stdout, (bytes, bytearray)) else b""
    png_data = bytes(png_bytes)
    if not png_data.startswith(_PNG_MAGIC) or len(png_data) <= len(_PNG_MAGIC):
        raise ScreenshotCaptureError(
            "Phone did not return a valid PNG screenshot. Confirm the phone is unlocked and connected over ADB.",
            status_code=409,
        )
    if len(png_data) > _MAX_ATTACHMENT_BYTES:
        raise ScreenshotCaptureError(
            "Captured screenshot exceeds the 15 MB attachment limit.",
            status_code=409,
        )

    captured_at = _now()
    att_id = f"att-{uuid.uuid4().hex[:12]}"
    alias = str(row["alias"] or det.get("model") or did[:12]).strip()
    safe_alias = re.sub(r"[^A-Za-z0-9._-]+", "_", alias).strip("._-")[:32] or "phone"
    ts_slug = re.sub(r"[^0-9T]", "", captured_at[:19])
    display_filename = f"{safe_alias}_{ts_slug}.png"
    stored_name = f"{att_id}_{display_filename}"

    dest_dir = (wb.DATA / "journal_attachments").resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    out_path = (dest_dir / stored_name).resolve()
    if not out_path.is_relative_to(dest_dir):
        raise PermissionError("Screenshot path escaped storage directory.")
    out_path.write_bytes(png_data)

    sha256 = hashlib.sha256(png_data).hexdigest()
    size_bytes = len(png_data)
    rel_path = out_path.relative_to(wb.DATA.resolve()).as_posix()
    return {
        "ok": True,
        "id": att_id,
        "kind": "screenshot",
        "filename": display_filename,
        "label": display_filename,
        "path": str(out_path),
        "rel_path": rel_path,
        "sha256": sha256,
        "captured_at": captured_at,
        "size_bytes": size_bytes,
        "byte_size": size_bytes,
        "device_id": did,
        "device_label": alias,
        "source": "adb_screencap",
    }


def get_summary() -> dict[str, Any]:
    """Compute Journal summary and participating phones/directions directly in SQL."""
    with wb.transaction() as db:
        ensure_schema(db)
        devices_list, _, _ = _build_device_display_maps(db)
        meta = _get_dataset_meta_cached(db)
        summary, pnd = _compute_summary_and_pnd_sql(
            db,
            clauses=[],
            binds=[],
            sup_ids=meta["sup_ids"],
            from_sql="FROM journal_entries j",
            include_pnd=True,
        )
        sessions_list = _sessions_from_meta(db, meta)
        known_apps = list(meta["known_apps"])
    return {
        "summary": summary,
        "phones": pnd["phones"],
        "directions": pnd["directions"],
        "known_devices": devices_list,
        "known_sessions": sessions_list,
        "known_apps": known_apps,
        "clock_discrepancies": [],
    }
