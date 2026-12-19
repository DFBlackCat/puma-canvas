"""Append-only Run Journal for PUMA Canvas.

Every automated action, manual activity annotation, lifecycle event, and
practitioner outcome/amendment is recorded automatically into SQLite and
chained in an append-only SHA-256 ledger under DATA/journal/.
Original rows are never overwritten; amendments and outcome reviews append
linked revision rows via amends_entry_id.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

import workbench as wb
from execution_ledger import AppendOnlyLedger

_LEDGER_LOCK = threading.Lock()

VALID_ENTRY_KINDS = frozenset({"automated_action", "manual_activity", "lifecycle_event", "amendment"})
VALID_DIRECTIONS = frozenset({"outbound", "inbound", "bidirectional", "local", "system"})
VALID_PRACTITIONER_OUTCOMES = frozenset({"confirmed", "partial", "failed", "unable_to_confirm", "unreviewed"})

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
  ledger_hash TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_journal_entries_started ON journal_entries(started_at, seq);
CREATE INDEX IF NOT EXISTS idx_journal_entries_device ON journal_entries(device_id, started_at);
CREATE INDEX IF NOT EXISTS idx_journal_entries_srun ON journal_entries(scenario_run_id);
CREATE INDEX IF NOT EXISTS idx_journal_entries_session ON journal_entries(session_id);
CREATE INDEX IF NOT EXISTS idx_journal_entries_amends ON journal_entries(amends_entry_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_journal_entries_source_key
  ON journal_entries(source_key) WHERE source_key != '';
"""

_OUTBOUND_TOKENS = ("send", "call", "dial", "share", "post", "upload", "forward", "reply", "sms", "mms", "email", "mail", "comment", "tweet", "invite", "transfer")
_INBOUND_TOKENS = ("receive", "incoming", "download", "fetch", "accept", "answer", "read_incoming", "check_inbox")
_BIDIR_TOKENS = ("chat", "thread", "conversation", "sync", "exchange", "reciprocal", "call_pair", "two_way")
_SYSTEM_TOKENS = ("device_reset", "epoch", "wipe", "undeploy", "quarantine", "hold", "system", "discovery")


def ensure_schema(db) -> None:
    db.executescript(_SCHEMA_SQL)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _parse_iso(val: str) -> datetime | None:
    text = str(val or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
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
    has_recipient = any(bool(str(p.get(k) or "").strip()) for k in ("recipient", "to", "contact", "phone_number", "target_account", "target_handle", "email_to"))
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
    if s in {"skipped", "not_attempted"}:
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
        return ""


def _next_seq(db) -> int:
    row = db.execute("SELECT MAX(seq) FROM journal_entries").fetchone()
    return int(row[0] or 0) + 1


def _active_session_info(db) -> tuple[str, str]:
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


def _insert_entry_row(db, row: dict[str, Any]) -> dict[str, Any]:
    ensure_schema(db)
    entry_id = str(row.get("id") or f"je-{uuid.uuid4().hex[:14]}")
    source_key = str(row.get("source_key") or "").strip()
    if source_key:
        existing = db.execute("SELECT * FROM journal_entries WHERE source_key = ?", (source_key,)).fetchone()
        if existing:
            return _row_to_dict(existing)
    entry_kind = str(row.get("entry_kind") or "manual_activity")
    if entry_kind not in VALID_ENTRY_KINDS:
        raise ValueError(f"Unsupported entry_kind: {entry_kind}")
    params = row.get("parameters") if isinstance(row.get("parameters"), dict) else _safe_json_loads(row.get("parameters_json"), {})
    evidence = row.get("evidence_refs") if isinstance(row.get("evidence_refs"), list) else _safe_json_loads(row.get("evidence_refs_json"), [])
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
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    seq = _next_seq(db)
    payload_for_hash = {
        "id": entry_id,
        "seq": seq,
        "entry_kind": entry_kind,
        "device_id": str(row.get("device_id") or ""),
        "device_label": str(row.get("device_label") or ""),
        "scenario_run_id": str(row.get("scenario_run_id") or ""),
        "node_id": str(row.get("node_id") or ""),
        "session_id": str(row.get("session_id") or ""),
        "app_id": str(row.get("app_id") or ""),
        "action_id": str(row.get("action_id") or ""),
        "intended_activity": str(row.get("intended_activity") or ""),
        "started_at": started_at,
        "finished_at": finished_at,
        "duration_ms": duration_ms,
        "run_outcome": str(row.get("run_outcome") or ""),
        "practitioner_outcome": practitioner_outcome,
        "amends_entry_id": str(row.get("amends_entry_id") or ""),
        "amendment_reason": str(row.get("amendment_reason") or ""),
    }
    ledger_hash = str(row.get("ledger_hash") or "")
    exit_code = row.get("exit_code")
    if exit_code is not None and not isinstance(exit_code, int):
        try:
            exit_code = int(exit_code)
        except (ValueError, TypeError):
            exit_code = None
    attempt_val = row.get("attempt_index")
    attempt_int = 1 if attempt_val is None else int(attempt_val)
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
             source_key, recorded_at, ledger_hash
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
             ?, ?, ?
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
            json.dumps(params, ensure_ascii=False, default=str),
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
            str(row.get("amends_entry_id") or ""),
            str(row.get("amendment_reason") or ""),
            source_key,
            recorded_at,
            ledger_hash,
        ),
    )
    if not ledger_hash and not row.get("_skip_ledger"):
        ledger_hash = _append_ledger_event(entry_kind, payload_for_hash)
        if ledger_hash:
            db.execute("UPDATE journal_entries SET ledger_hash = ? WHERE id = ?", (ledger_hash, entry_id))
    saved = db.execute("SELECT * FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
    return _row_to_dict(saved)


def _row_to_dict(row) -> dict[str, Any]:
    d = dict(row)
    d["parameters"] = _safe_json_loads(d.pop("parameters_json", "{}"), {})
    d["evidence_refs"] = _safe_json_loads(d.pop("evidence_refs_json", "[]"), [])
    return d


def _lookup_device_label(db, device_id: str, fallback: str = "") -> str:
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


def _lookup_scenario_meta(db, scenario_run_id: str) -> dict[str, Any]:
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


def _lookup_active_epoch(db, device_id: str) -> str:
    if not device_id:
        return ""
    row = db.execute(
        "SELECT id FROM device_epochs WHERE device_id = ? AND is_active = 1 ORDER BY epoch_number DESC LIMIT 1",
        (device_id,),
    ).fetchone()
    return str(row["id"] or "") if row else ""


def _lookup_session_name(db, session_id: str) -> str:
    if not session_id:
        return ""
    try:
        row = db.execute("SELECT name FROM canvas_recording_sessions WHERE id = ?", (session_id,)).fetchone()
        return str(row["name"] or "") if row else ""
    except sqlite3.Error:
        return ""


def record_automated_action(
    *,
    scenario_run_id: str = "",
    run_id: str = "",
    node_id: str = "",
    attempt_index: int = 1,
    device_id: str = "",
    device_label: str = "",
    device_epoch_id: str = "",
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
) -> dict[str, Any]:
    """Always append an automated action entry to the Run Journal."""
    params = dict(parameters) if isinstance(parameters, dict) else {}
    if error and "error" not in params:
        params["error"] = str(error)[:1000]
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
        return _insert_entry_row(db, {
            "entry_kind": "automated_action",
            "device_id": device_id,
            "device_label": device_label,
            "device_epoch_id": device_epoch_id,
            "scenario_id": scenario_id,
            "scenario_name": scenario_name,
            "scenario_revision": scenario_revision,
            "scenario_run_id": scenario_run_id,
            "run_id": run_id,
            "node_id": node_id,
            "attempt_index": attempt_idx,
            "session_id": session_id,
            "session_name": session_name,
            "app_id": app_id,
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
            "exit_code": exit_code,
            "practitioner_outcome": "unreviewed",
            "evidence_refs": list(evidence_refs or []),
            "source_key": source_key,
        })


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
        if not session_id:
            session_id, session_name = _active_session_info(db)
        elif not session_name:
            session_name = _lookup_session_name(db, session_id)
        target_id = str(body.get("counterparty_device_id") or body.get("target_device_id") or "").strip()
        target_label = str(body.get("counterparty_device_label") or "").strip()
        if target_id and not target_label:
            target_label = _lookup_device_label(db, target_id)
        started_at = str(body.get("started_at") or body.get("occurred_at") or _now()).strip()
        finished_at = str(body.get("finished_at") or started_at).strip()
        app_name = str(body.get("app_name") or body.get("application") or "").strip()
        direction = str(body.get("data_direction") or "").strip().lower()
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
            "app_id": str(body.get("app_id") or "").strip(),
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
            "run_outcome": "manual",
            "practitioner_outcome": outcome,
            "practitioner_note": note,
            "practitioner_reviewed_at": _now() if outcome != "unreviewed" else "",
            "evidence_refs": body.get("evidence_refs") if isinstance(body.get("evidence_refs"), list) else [],
            "source_key": source_key,
        })


def amend_entry(entry_id: str, body: dict[str, Any], *, source_key: str = "") -> dict[str, Any]:
    """Append a linked amendment row without altering the original Journal entry."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object for the amendment.")
    reason = str(body.get("reason") or body.get("amendment_reason") or "").strip()
    if not reason:
        raise ValueError("Provide a short reason for the amendment.")
    with wb.transaction() as db:
        ensure_schema(db)
        orig = db.execute("SELECT * FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
        if not orig:
            raise LookupError(f"Journal entry '{entry_id}' not found.")
        orig_dict = _row_to_dict(orig)
        root_id = str(orig_dict.get("amends_entry_id") or orig_dict["id"])
        # Resolve effective current state of root entry so omitted fields carry forward cleanly.
        outcome = str(body.get("practitioner_outcome") or orig_dict["practitioner_outcome"] or "unreviewed").strip().lower()
        if outcome not in VALID_PRACTITIONER_OUTCOMES:
            raise ValueError("Choose confirmed, partial, failed, unable_to_confirm, or unreviewed.")
        new_params = body.get("parameters") if isinstance(body.get("parameters"), dict) else orig_dict["parameters"]
        app_name = str(body.get("app_name") or body.get("application") or orig_dict["app_name"]).strip()
        activity = str(body.get("activity") or body.get("action_label") or orig_dict["action_label"]).strip()
        intended = str(body.get("intended_activity") or activity or orig_dict["intended_activity"]).strip()
        device_label = str(body.get("device_label") or body.get("device") or orig_dict["device_label"]).strip()
        started_at = str(body.get("started_at") or orig_dict["started_at"]).strip()
        finished_at = str(body.get("finished_at") or orig_dict["finished_at"]).strip()
        note = str(body["practitioner_note"] if "practitioner_note" in body else body.get("note", body.get("details", orig_dict["practitioner_note"]))).strip()
        direction = str(body.get("data_direction") or orig_dict["data_direction"]).strip().lower()
        reviewed_at = _now() if (outcome != "unreviewed" or "practitioner_outcome" in body or "practitioner_note" in body) else ""
        return _insert_entry_row(db, {
            "entry_kind": "amendment",
            "device_id": str(body.get("device_id") or orig_dict["device_id"]),
            "device_label": device_label,
            "device_epoch_id": orig_dict["device_epoch_id"],
            "scenario_id": orig_dict["scenario_id"],
            "scenario_name": orig_dict["scenario_name"],
            "scenario_revision": orig_dict["scenario_revision"],
            "scenario_run_id": orig_dict["scenario_run_id"],
            "run_id": orig_dict["run_id"],
            "node_id": orig_dict["node_id"],
            "attempt_index": orig_dict["attempt_index"],
            "session_id": orig_dict["session_id"],
            "session_name": orig_dict["session_name"],
            "app_id": orig_dict["app_id"],
            "app_name": app_name,
            "app_package": orig_dict["app_package"],
            "app_version": orig_dict["app_version"],
            "action_id": orig_dict["action_id"],
            "action_label": activity,
            "intended_activity": intended,
            "parameters": new_params,
            "data_direction": direction if direction in VALID_DIRECTIONS else orig_dict["data_direction"],
            "counterparty_device_id": orig_dict["counterparty_device_id"],
            "counterparty_device_label": orig_dict["counterparty_device_label"],
            "started_at": started_at,
            "finished_at": finished_at,
            "run_outcome": orig_dict["run_outcome"],
            "exit_code": orig_dict["exit_code"],
            "practitioner_outcome": outcome,
            "practitioner_note": note,
            "practitioner_reviewed_at": reviewed_at,
            "evidence_refs": body.get("evidence_refs") if isinstance(body.get("evidence_refs"), list) else orig_dict["evidence_refs"],
            "amends_entry_id": root_id,
            "amendment_reason": reason,
            "source_key": source_key,
        })


def set_practitioner_outcome(entry_id: str, body: dict[str, Any]) -> dict[str, Any]:
    """Record a practitioner-confirmed outcome (append-only revision row)."""
    if not isinstance(body, dict):
        raise ValueError("Provide a JSON object.")
    outcome = str(body.get("practitioner_outcome") or body.get("outcome") or "").strip().lower()
    if outcome not in VALID_PRACTITIONER_OUTCOMES:
        raise ValueError("Choose confirmed, partial, failed, unable_to_confirm, or unreviewed.")
    note = str(body.get("practitioner_note") or body.get("note") or "").strip()
    reason = str(body.get("reason") or f"Practitioner outcome set to {outcome}").strip()
    return amend_entry(entry_id, {
        "practitioner_outcome": outcome,
        "practitioner_note": note,
        "reason": reason,
    })


def sync_from_existing_history() -> int:
    """Idempotently backfill existing scenario runs and session activities into Journal."""
    inserted = 0
    with wb.transaction() as db:
        ensure_schema(db)
        id_by_source_key: dict[str, str] = {
            str(r[0]): str(r[1])
            for r in db.execute("SELECT source_key, id FROM journal_entries WHERE source_key != ''").fetchall()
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
            for nr_row in nruns:
                nr = dict(nr_row)
                srun_id = str(nr.get("scenario_run_id") or "")
                nid = str(nr.get("node_id") or "")
                att_num = int(nr.get("attempt") or 1)
                skey = f"snode:{srun_id}:{nid}:{att_num}"
                if skey in id_by_source_key:
                    continue
                sr = sruns.get(srun_id, {})
                snap = _safe_json_loads(sr.get("scenario_snapshot_json"), {})
                node_meta = {}
                for n in snap.get("nodes", []) if isinstance(snap.get("nodes"), list) else []:
                    if isinstance(n, dict) and n.get("id") == nid:
                        node_meta = n
                        break
                ev_refs = []
                if nr.get("screenshot_path"):
                    ev_refs.append({"kind": "screenshot", "path": str(nr["screenshot_path"])})
                if nr.get("run_id"):
                    ev_refs.append({"kind": "run", "run_id": str(nr["run_id"])})
                if nr.get("gtl_log"):
                    ev_refs.append({"kind": "gtl", "text": str(nr["gtl_log"])[:500]})
                did = str(nr.get("device_id") or node_meta.get("device_id") or "")
                tdid = str(node_meta.get("target_device_id") or "")
                params = node_meta.get("inputs") if isinstance(node_meta.get("inputs"), dict) else {}
                started_at = str(nr.get("started_at") or sr.get("started_at") or _now())
                finished_at = str(nr.get("ended_at") or started_at)
                app_id = str(node_meta.get("app_id") or "")
                act_id = str(node_meta.get("action_id") or "")
                label = str(node_meta.get("label") or act_id or nid)
                saved = _insert_entry_row(db, {
                    "entry_kind": "automated_action",
                    "device_id": did,
                    "device_label": dev_names.get(did, did),
                    "device_epoch_id": _lookup_active_epoch(db, did),
                    "scenario_id": str(sr.get("scenario_id") or ""),
                    "scenario_name": str(sr.get("scenario_name") or ""),
                    "scenario_revision": int(sr.get("scenario_revision") or 0),
                    "scenario_run_id": srun_id,
                    "run_id": str(nr.get("run_id") or ""),
                    "node_id": nid,
                    "attempt_index": att_num,
                    "app_id": app_id,
                    "app_name": app_id.replace("_", " ").title() if app_id else "",
                    "action_id": act_id,
                    "action_label": label,
                    "intended_activity": label,
                    "parameters": params,
                    "counterparty_device_id": tdid,
                    "counterparty_device_label": dev_names.get(tdid, tdid),
                    "started_at": started_at,
                    "finished_at": finished_at,
                    "run_outcome": _normalise_run_outcome(str(nr.get("state") or ""), str(nr.get("outcome") or "")),
                    "practitioner_outcome": "unreviewed",
                    "evidence_refs": ev_refs,
                    "source_key": skey,
                    "_skip_ledger": True,
                })
                id_by_source_key[skey] = saved["id"]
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
                saved = _insert_entry_row(db, {
                    "entry_kind": kind,
                    "device_id": str(act.get("device_id") or ""),
                    "device_label": str(act.get("device_label") or dev_names.get(str(act.get("device_id") or ""), "")),
                    "scenario_run_id": str(act.get("scenario_run_id") or ""),
                    "run_id": str(act.get("run_id") or ""),
                    "node_id": str(act.get("node_id") or ""),
                    "session_id": str(act.get("session_id") or ""),
                    "session_name": sess_names.get(str(act.get("session_id") or ""), ""),
                    "app_id": str(act.get("app_id") or ""),
                    "app_name": str(act.get("application") or ""),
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
                    "amendment_reason": "Backfilled session correction" if amends_id else "",
                    "recorded_at": str(act.get("recorded_at") or _now()),
                    "source_key": skey,
                    "_skip_ledger": True,
                })
                id_by_source_key[skey] = saved["id"]
                inserted += 1
        except sqlite3.Error:
            pass
    return inserted


def _hydrate_with_amendments(all_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    originals: dict[str, dict[str, Any]] = {}
    amendments_by_root: dict[str, list[dict[str, Any]]] = {}
    ordered = sorted(all_rows, key=lambda r: (r["seq"], r["id"]))
    for row in ordered:
        amends = str(row.get("amends_entry_id") or "")
        if row["entry_kind"] == "amendment" and amends:
            amendments_by_root.setdefault(amends, []).append(row)
        else:
            item = dict(row)
            item["amendments"] = []
            originals[item["id"]] = item
    for root_id, am_list in amendments_by_root.items():
        if root_id not in originals:
            continue
        item = originals[root_id]
        item["amendments"] = am_list
        latest = am_list[-1]
        item["effective_practitioner_outcome"] = latest["practitioner_outcome"]
        item["effective_note"] = latest["practitioner_note"]
        item["effective_reviewed_at"] = latest["practitioner_reviewed_at"]
        item["effective_intended_activity"] = latest["intended_activity"]
        item["effective_parameters"] = latest["parameters"]
        item["effective_action_label"] = latest["action_label"]
        item["amendment_count"] = len(am_list)
    for item in originals.values():
        item.setdefault("effective_practitioner_outcome", item["practitioner_outcome"])
        item.setdefault("effective_note", item["practitioner_note"])
        item.setdefault("effective_reviewed_at", item["practitioner_reviewed_at"])
        item.setdefault("effective_intended_activity", item["intended_activity"])
        item.setdefault("effective_parameters", item["parameters"])
        item.setdefault("effective_action_label", item["action_label"])
        item.setdefault("amendment_count", 0)
    return list(originals.values())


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


def list_entries(
    *,
    device_id: str = "",
    scenario_run_id: str = "",
    session_id: str = "",
    from_iso: str = "",
    to_iso: str = "",
    outcome: str = "",
    entry_kind: str = "",
    search: str = "",
    include_amendments: bool = False,
    entry_ids: list[str] | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    with wb.transaction() as db:
        ensure_schema(db)
        rows = [_row_to_dict(r) for r in db.execute("SELECT * FROM journal_entries ORDER BY seq ASC").fetchall()]
        devices_list = []
        for d in db.execute("SELECT id, alias FROM devices ORDER BY alias ASC").fetchall():
            devices_list.append({"id": str(d["id"]), "label": str(d["alias"] or d["id"])})
        sessions_list = []
        try:
            for s in db.execute("SELECT id, name, status, started_at, stopped_at FROM canvas_recording_sessions ORDER BY started_at DESC").fetchall():
                sessions_list.append(dict(s))
        except sqlite3.Error:
            pass
    hydrated = _hydrate_with_amendments(rows)
    from_dt = _parse_iso(from_iso) if from_iso else None
    to_dt = _parse_iso(to_iso) if to_iso else None
    id_filter = {str(x).strip() for x in entry_ids if str(x).strip()} if entry_ids is not None else None
    q = str(search or "").strip().lower()
    out_filter = str(outcome or "").strip().lower()
    kind_filter = str(entry_kind or "").strip().lower()

    filtered: list[dict[str, Any]] = []
    for item in hydrated:
        if id_filter is not None and item["id"] not in id_filter:
            continue
        if device_id and item["device_id"] != device_id and item["counterparty_device_id"] != device_id:
            continue
        if scenario_run_id and item["scenario_run_id"] != scenario_run_id:
            continue
        if session_id and item["session_id"] != session_id:
            continue
        if kind_filter and item["entry_kind"] != kind_filter:
            continue
        if out_filter:
            eff_p = str(item.get("effective_practitioner_outcome") or "unreviewed").lower()
            ro = str(item.get("run_outcome") or "").lower()
            if out_filter != eff_p and out_filter != ro:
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
                item.get("device_label", ""),
                item.get("scenario_name", ""),
                item.get("app_name", ""),
                item.get("effective_action_label", ""),
                item.get("effective_intended_activity", ""),
                item.get("effective_note", ""),
                item.get("session_name", ""),
                json.dumps(item.get("effective_parameters", {}), ensure_ascii=False),
            ]).lower()
            if q not in hay:
                continue
        filtered.append(item)

    filtered.sort(key=lambda r: (r.get("started_at") or r.get("recorded_at") or "", r.get("seq") or 0), reverse=True)
    total_matching = len(filtered)
    if limit and limit > 0:
        sliced = filtered[: int(limit)]
    else:
        sliced = filtered

    summary = {
        "total": total_matching,
        "returned": sum(1 for e in filtered if e.get("run_outcome") == "returned"),
        "partial": sum(1 for e in filtered if e.get("run_outcome") == "partial" or e.get("effective_practitioner_outcome") == "partial"),
        "failed": sum(1 for e in filtered if e.get("run_outcome") == "failed" or e.get("effective_practitioner_outcome") == "failed"),
        "confirmed": sum(1 for e in filtered if e.get("effective_practitioner_outcome") == "confirmed"),
        "unreviewed": sum(1 for e in filtered if e.get("effective_practitioner_outcome") == "unreviewed"),
        "manual": sum(1 for e in filtered if e.get("entry_kind") == "manual_activity"),
        "amendments": sum(int(e.get("amendment_count") or 0) for e in filtered),
    }
    pnd = participating_phones_and_directions(filtered)
    result: dict[str, Any] = {
        "entries": sliced,
        "summary": summary,
        "phones": pnd["phones"],
        "directions": pnd["directions"],
        "known_devices": devices_list,
        "known_sessions": sessions_list,
    }
    if include_amendments:
        root_ids = {e["id"] for e in filtered}
        result["amendment_rows"] = [r for r in rows if r["entry_kind"] == "amendment" and r["amends_entry_id"] in root_ids]
    return result


def get_summary() -> dict[str, Any]:
    data = list_entries(limit=0)
    return {
        "summary": data["summary"],
        "phones": data["phones"],
        "directions": data["directions"],
        "known_devices": data["known_devices"],
        "known_sessions": data["known_sessions"],
    }
