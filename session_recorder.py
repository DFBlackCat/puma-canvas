"""Canvas session recorder.

One recording session spans any number of existing workflow runs and manual
activities. It reuses the append-only execution ledger for provenance and does
not execute actions itself.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import re
import uuid
from datetime import datetime, timezone
from typing import Any

import observations
import workbench as wb
from execution_ledger import AppendOnlyLedger, verify_ledger
from puma_canvas import timezones as canvas_tz

SCHEMA = """
CREATE TABLE IF NOT EXISTS canvas_recording_sessions (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  stopped_at TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS canvas_recording_activities (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  occurred_at TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  device_label TEXT NOT NULL,
  device_id TEXT NOT NULL DEFAULT '',
  application TEXT NOT NULL,
  app_id TEXT NOT NULL DEFAULT '',
  app_package TEXT NOT NULL DEFAULT '',
  app_version TEXT NOT NULL DEFAULT '',
  supported_version TEXT NOT NULL DEFAULT '',
  activity TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL,
  intended_activity TEXT NOT NULL DEFAULT '',
  attempted INTEGER NOT NULL DEFAULT 0,
  operator_reported INTEGER NOT NULL DEFAULT 0,
  independently_observed INTEGER NOT NULL DEFAULT 0,
  outcome TEXT NOT NULL,
  execution_outcome TEXT NOT NULL DEFAULT '',
  exit_code INTEGER,
  run_id TEXT NOT NULL DEFAULT '',
  scenario_run_id TEXT NOT NULL DEFAULT '',
  node_id TEXT NOT NULL DEFAULT '',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  ledger_ref TEXT NOT NULL DEFAULT '',
  correction_of TEXT NOT NULL DEFAULT '',
  details_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_canvas_rec_act_session
  ON canvas_recording_activities(session_id, occurred_at, recorded_at, seq);

CREATE TABLE IF NOT EXISTS canvas_recording_bindings (
  subject_kind TEXT NOT NULL,
  subject_id TEXT NOT NULL,
  session_id TEXT NOT NULL,
  bound_at TEXT NOT NULL,
  PRIMARY KEY (subject_kind, subject_id)
);

CREATE TABLE IF NOT EXISTS canvas_recording_journal (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  journal_seq INTEGER NOT NULL,
  event_type TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  activity_id TEXT NOT NULL DEFAULT '',
  published_hash TEXT NOT NULL DEFAULT '',
  last_error TEXT NOT NULL DEFAULT '',
  UNIQUE(session_id, journal_seq)
);

CREATE INDEX IF NOT EXISTS idx_canvas_recording_journal_pending
  ON canvas_recording_journal(session_id, journal_seq) WHERE published_hash = '';
CREATE INDEX IF NOT EXISTS idx_canvas_recording_journal_activity
  ON canvas_recording_journal(activity_id) WHERE activity_id != '';

CREATE TABLE IF NOT EXISTS canvas_recording_attempts (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  scenario_run_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  iteration INTEGER NOT NULL,
  attempt INTEGER NOT NULL,
  started_at TEXT NOT NULL,
  activity_id TEXT NOT NULL DEFAULT '',
  UNIQUE(session_id, scenario_run_id, node_id, iteration, attempt)
);
"""

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def ensure_schema(db) -> None:
    db.executescript(SCHEMA)


def _db():
    return wb.transaction()


def _now() -> str:
    return wb.now()


def _session_dir(session_id: str):
    path = wb.DATA / "recording-sessions" / session_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _ledger(session_id: str) -> AppendOnlyLedger:
    return AppendOnlyLedger(_session_dir(session_id), {"run_id": session_id, "app_id": "canvas-session"}, durable=True)


def _stage_event(db, session_id: str, event_type: str, payload: dict, *, activity_id: str = "") -> None:
    db.execute(
        """INSERT INTO canvas_recording_journal (id,session_id,journal_seq,event_type,payload_json,activity_id)
           SELECT ?,?,COALESCE(MAX(journal_seq),0)+1,?,?,?
           FROM canvas_recording_journal WHERE session_id=?""",
        (f"rje-{uuid.uuid4().hex}", session_id, event_type,
         json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")), activity_id, session_id),
    )


def _publish_journal(session_id: str) -> None:
    """Publish committed events idempotently under the same SQLite write lease."""
    try:
        with _db() as db:
            db.execute("BEGIN IMMEDIATE")
            pending = db.execute(
                """SELECT * FROM canvas_recording_journal WHERE session_id=? AND published_hash=''
                   ORDER BY journal_seq""", (session_id,),
            ).fetchall()
            if not pending:
                return
            ledger = _ledger(session_id)
            projected = {}
            if ledger.ledger_path.exists():
                checked = verify_ledger(ledger.run_dir, check_manifest=False)
                if not checked["valid"]:
                    raise ValueError("The recording ledger chain needs review.")
                source = ledger.ledger_path.read_text(encoding="utf-8")
                if source and not source.endswith("\n"):
                    raise ValueError("The recording ledger ends with an incomplete line.")
                for line in source.splitlines():
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    event_id = event.get("journal_id")
                    if event_id:
                        if event_id in projected or event.get("journal_seq") != len(projected) + 1:
                            raise ValueError("The recording ledger contains an out-of-sequence journal event.")
                        projected[event_id] = event
            durable = db.execute(
                "SELECT id,published_hash FROM canvas_recording_journal WHERE session_id=? AND published_hash!=''",
                (session_id,),
            ).fetchall()
            for item in durable:
                if projected.get(item["id"], {}).get("entry_sha256") != item["published_hash"]:
                    raise ValueError("An acknowledged recording event is missing or changed on disk.")
            known = {item["id"] for item in (*durable, *pending)}
            if projected.keys() - known:
                raise ValueError("The ledger contains events outside this recording journal.")
            acknowledgements = []
            for item in pending:
                payload = json.loads(item["payload_json"])
                payload.update(journal_id=item["id"], journal_seq=item["journal_seq"], journal_version=1)
                event = projected.get(item["id"])
                if event is None:
                    event = ledger.append(item["event_type"], payload)
                elif event["event_type"] != item["event_type"] or any(event.get(key) != value for key, value in payload.items()):
                    raise ValueError("A recording event does not match its durable intent.")
                acknowledgements.append((event["entry_sha256"], item["id"], item["activity_id"]))
            ledger.write_manifest()
            for ref, event_id, activity_id in acknowledgements:
                db.execute("UPDATE canvas_recording_journal SET published_hash=?,last_error='' WHERE id=?", (ref, event_id))
                if activity_id:
                    db.execute("UPDATE canvas_recording_activities SET ledger_ref=? WHERE id=?", (ref, activity_id))
    except (OSError, ValueError, TypeError, AttributeError, sqlite3.Error) as exc:
        try:
            with _db() as db:
                db.execute(
                    "UPDATE canvas_recording_journal SET last_error=? WHERE session_id=? AND published_hash=''",
                    (type(exc).__name__, session_id),
                )
        except sqlite3.Error:
            # Pending status is committed before projection and survives a failed error update.
            pass


def recover_pending_journals() -> None:
    with _db() as db:
        sessions = db.execute("SELECT DISTINCT session_id FROM canvas_recording_journal WHERE published_hash=''").fetchall()
    for row in sessions:
        _publish_journal(row["session_id"])


def begin_attempt(session_id: str, *, scenario_run_id: str, node_id: str, iteration: int, attempt: int) -> str:
    """Commit capture intent before the caller dispatches an action."""
    if not session_id:
        return ""
    dispatch_id = f"rca-{uuid.uuid4().hex}"
    with _db() as db:
        db.execute("BEGIN IMMEDIATE")
        session = _require_session(db, session_id)
        if session["status"] != "recording":
            return ""
        started_at = _now()
        db.execute(
            """INSERT INTO canvas_recording_attempts (id,session_id,scenario_run_id,node_id,iteration,attempt,started_at)
               VALUES (?,?,?,?,?,?,?)""",
            (dispatch_id, session_id, scenario_run_id, node_id, iteration, attempt, started_at),
        )
        _stage_event(db, session_id, "dispatch_intent", {
            "dispatch_id": dispatch_id, "scenario_run_id": scenario_run_id, "node_id": node_id,
            "iteration": iteration, "attempt": attempt, "started_at": started_at,
        })
    return dispatch_id


def _row_activity(row) -> dict:
    item = dict(row)
    item["evidence_refs"] = json.loads(item.pop("evidence_refs_json", "[]") or "[]")
    item["provenance"] = json.loads(item.pop("details_json", "{}") or "{}")
    if item["source"] == "automated" and "parameters" not in item["provenance"]:
        item["provenance"]["technical_error"] = item["details"]
        item["details"] = "The runner reported a failure." if item["outcome"] == "Execution failed" else ""
    item["attempted"] = bool(item.get("attempted"))
    item["operator_reported"] = bool(item.get("operator_reported"))
    item["independently_observed"] = bool(item.get("independently_observed"))
    item["exit_code"] = item.get("exit_code")
    return item


def _activity_snapshot_sha256(item: dict) -> str:
    snapshot = {key: value for key, value in item.items() if key != "ledger_ref"}
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _operator_review_for_activity(db, item: dict, run_cache: dict) -> dict | None:
    run_id = str(item.get("run_id") or "")
    if not run_id:
        return None
    if run_id not in run_cache:
        row = db.execute("SELECT body FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            run_cache[run_id] = None
        else:
            run_body = json.loads(row["body"])
            attempts = [
                dict(r) for r in db.execute(
                    "SELECT id FROM run_attempts WHERE run_id = ? ORDER BY attempt_number DESC", (run_id,),
                ).fetchall()
            ]
            attempt = observations.attempt_for_run(attempts, run_body.get("attempt_id", ""))
            attempt_id = attempt["id"] if attempt else ""
            history = wb._verifications_map(db, run_id).get(run_id, [])
            op_reviews, _ = observations.review_lanes(run_body, attempt_id, history)
            run_cache[run_id] = (run_body, attempt_id, op_reviews)
    cached = run_cache.get(run_id)
    if not cached:
        return None
    run_body, attempt_id, op_reviews = cached
    if not attempt_id or not op_reviews:
        return None
    proof = (item.get("provenance") or {}).get("verification_scope") or {}
    if proof.get("attempt_id") and proof["attempt_id"] != attempt_id:
        return None
    step_id = str(proof.get("step_id") or "")
    if step_id and proof.get("subject_sha256"):
        if observations.result_subject(run_body, step_id) != proof["subject_sha256"]:
            return None
    if not step_id:
        cases = run_body.get("case_rows") or []
        if len(cases) == 1:
            step_id = str(cases[0].get("id") or "")
    claim = op_reviews.get(step_id) if step_id else None
    if not claim:
        return None
    return {
        "outcome": str(claim.get("verification_outcome") or ""),
        "actor": str(claim.get("actor") or ""),
        "recorded_at": str(claim.get("recorded_at") or ""),
        "note": str(claim.get("observed_note") or ""),
    }


def _activities(db, session_id: str) -> list[dict]:
    rows = db.execute(
        """SELECT * FROM canvas_recording_activities
           WHERE session_id = ?
           ORDER BY occurred_at ASC, recorded_at ASC, seq ASC""",
        (session_id,),
    ).fetchall()
    items = [_row_activity(row) for row in rows]
    journal = {row["activity_id"]: row for row in db.execute(
        """SELECT activity_id,payload_json,last_error,published_hash FROM canvas_recording_journal
           WHERE session_id=? AND activity_id!=''""",
        (session_id,),
    )}
    corrected = {item["correction_of"] for item in items if item.get("correction_of")}
    run_cache: dict = {}
    for item in items:
        event = journal.get(item["id"])
        item["attribution_changed"] = bool(event and (
            event["published_hash"] != item["ledger_ref"] or
            json.loads(event["payload_json"])["activity_snapshot_sha256"] != _activity_snapshot_sha256(item)
        ))
        item["provenance_degraded"] = item["attribution_changed"] or (
            not item["ledger_ref"] and (not event or bool(event["last_error"]))
        )
        if item["source"] == "automated":
            provenance = item["provenance"]
            proof = provenance.get("verification_scope") or {}
            state = provenance.get("state", "")
            if not state and item["execution_outcome"] in {"failed", "cancelled", "passed"}:
                state = item["execution_outcome"]
            if proof or item["independently_observed"]:
                claim = None
                if proof.get("subject_sha256"):
                    _, claim = observations.scoped_observation(
                        db, item["run_id"], proof.get("attempt_id"), proof.get("step_id"), proof["subject_sha256"],
                    )
                item["verification"] = claim
                item["independently_observed"], item["outcome"] = _automated_outcome(
                    state, item["execution_outcome"], item["attempted"], claim,
                )
        if item.get("run_id"):
            item["operator_review"] = _operator_review_for_activity(db, item, run_cache)
        item["has_correction"] = item["id"] in corrected
        item["record_status"] = "correction" if item.get("correction_of") else "original"
    return items


def _session_payload(db, row) -> dict:
    item = dict(row)
    item["activities"] = _activities(db, item["id"])
    item["activity_count"] = sum(not row["correction_of"] for row in item["activities"])
    item["unresolved_attempts"] = [dict(attempt) for attempt in db.execute(
        """SELECT id,scenario_run_id,node_id,iteration,attempt,started_at FROM canvas_recording_attempts
           WHERE session_id=? AND activity_id='' ORDER BY started_at,rowid""", (item["id"],),
    )]
    pending = db.execute(
        """SELECT COUNT(*) AS count, MAX(last_error) AS last_error FROM canvas_recording_journal
           WHERE session_id=? AND published_hash=''""", (item["id"],),
    ).fetchone()
    latest = db.execute(
        """SELECT journal_seq,published_hash FROM canvas_recording_journal
           WHERE session_id=? AND published_hash!='' ORDER BY journal_seq DESC LIMIT 1""",
        (item["id"],),
    ).fetchone()
    watermark = latest["journal_seq"] if latest else 0
    last_error = pending["last_error"] or ""
    if watermark:
        try:
            path = wb.DATA / "recording-sessions" / item["id"]
            checked = verify_ledger(path)
            if (not (path / "ledger_manifest.json").is_file() or not checked["valid"]
                    or checked["head_sha256"] != latest["published_hash"]):
                last_error = "LedgerIntegrityError"
        except (OSError, ValueError, TypeError, AttributeError):
            last_error = "LedgerIntegrityError"
    status = "published" if watermark else "legacy"
    if pending["count"]:
        status = "pending"
    if last_error:
        for activity in item["activities"]:
            activity["provenance_degraded"] = True
    if last_error or any(activity["provenance_degraded"] for activity in item["activities"]):
        status = "degraded"
    item["provenance"] = {
        "status": status,
        "pending_events": pending["count"],
        "published_through": watermark,
        "last_error": last_error,
    }
    start_event = db.execute(
        "SELECT payload_json FROM canvas_recording_journal WHERE session_id=? AND event_type='session_started'",
        (item["id"],),
    ).fetchone()
    item["classification"] = (
        json.loads(start_event["payload_json"]).get("classification", "") if start_event else ""
    )
    stop_event = db.execute(
        "SELECT payload_json FROM canvas_recording_journal WHERE session_id=? AND event_type='session_stopped'",
        (item["id"],),
    ).fetchone()
    if stop_event:
        item["capture_boundary"] = json.loads(stop_event["payload_json"])
    return item


def _require_session(db, session_id: str):
    row = db.execute("SELECT * FROM canvas_recording_sessions WHERE id = ?", (session_id,)).fetchone()
    if not row:
        raise LookupError("Recording session not found.")
    return row


def active_session_id() -> str:
    with _db() as db:
        ensure_schema(db)
        row = db.execute(
            "SELECT id FROM canvas_recording_sessions WHERE status = 'recording' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return row["id"] if row else ""


def active_session() -> dict | None:
    sid = active_session_id()
    return get_session(sid) if sid else None


def list_sessions() -> list[dict]:
    with _db() as db:
        ensure_schema(db)
        rows = db.execute("""
            SELECT s.*, COUNT(a.id) AS activity_count
            FROM canvas_recording_sessions s
            LEFT JOIN canvas_recording_activities a ON a.session_id = s.id AND a.correction_of = ''
            GROUP BY s.id ORDER BY s.started_at DESC LIMIT 100
        """).fetchall()
        return [dict(row) for row in rows]


def get_session(session_id: str) -> dict:
    with _db() as db:
        ensure_schema(db)
        return _session_payload(db, _require_session(db, session_id))


def start_session(name: str = "", classification: str = "") -> dict:
    label = str(name or "").strip() or "Recording session"
    if len(label) > 120:
        raise ValueError("Session name must be 120 characters or fewer.")
    classification = str(classification or "").strip().lower()
    if wb.PREVIEW_ONLY and not classification:
        classification = "synthetic"
    if classification not in {"", "synthetic"}:
        raise ValueError("Session classification must be synthetic when explicitly supplied.")
    ts = _now()
    session_id = f"rs-{uuid.uuid4().hex[:12]}"
    with _db() as db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        open_row = db.execute(
            "SELECT id, name FROM canvas_recording_sessions WHERE status = 'recording' LIMIT 1"
        ).fetchone()
        if open_row:
            raise ValueError(f"Stop the open recording '{open_row['name']}' before starting another.")
        db.execute(
            """INSERT INTO canvas_recording_sessions
               (id, name, status, started_at, stopped_at, created_at, updated_at)
               VALUES (?, ?, 'recording', ?, '', ?, ?)""",
            (session_id, label, ts, ts, ts),
        )
        _stage_event(db, session_id, "session_started", {
            "name": label, "started_at": ts, "classification": classification,
        })
    _publish_journal(session_id)
    return get_session(session_id)


def stop_session(session_id: str) -> dict:
    ts = _now()
    with _db() as db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        row = _require_session(db, session_id)
        if row["status"] != "stopped":
            db.execute(
                "UPDATE canvas_recording_sessions SET status = 'stopped', stopped_at = ?, updated_at = ? WHERE id = ?",
                (ts, ts, session_id),
            )
            active = db.execute(
                """SELECT b.subject_kind,b.subject_id FROM canvas_recording_bindings b
                   LEFT JOIN scenario_runs r ON b.subject_kind='scenario_run' AND b.subject_id=r.id
                   LEFT JOIN scenario_tests t ON b.subject_kind='scenario_test' AND b.subject_id=t.id
                   WHERE b.session_id=? AND (r.state IN ('running','cancelling') OR t.status IN ('paused','in_progress'))""",
                (session_id,),
            )
            _stage_event(db, session_id, "session_stopped", {
                "stopped_at": ts, "bound_executions_at_stop": [dict(binding) for binding in active],
                "unresolved_dispatches_at_stop": [row["id"] for row in db.execute(
                    "SELECT id FROM canvas_recording_attempts WHERE session_id=? AND activity_id='' ORDER BY rowid",
                    (session_id,),
                )],
                "capture_after_stop": False,
            })
    _publish_journal(session_id)
    return get_session(session_id)


def attach_execution(kind: str, subject_id: str, session_id: str = "") -> str:
    """Bind a workflow run that starts during an open recording. Later failures still append."""
    sid = str(session_id or "").strip() or active_session_id()
    if not sid or not subject_id:
        return ""
    ts = _now()
    with _db() as db:
        ensure_schema(db)
        row = db.execute(
            "SELECT status FROM canvas_recording_sessions WHERE id = ?", (sid,)
        ).fetchone()
        if not row or row["status"] != "recording":
            return ""
        db.execute(
            """INSERT INTO canvas_recording_bindings (subject_kind, subject_id, session_id, bound_at)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(subject_kind, subject_id) DO UPDATE SET session_id = excluded.session_id""",
            (kind, subject_id, sid, ts),
        )
    return sid


def bound_session(kind: str, subject_id: str) -> str:
    with _db() as db:
        ensure_schema(db)
        row = db.execute(
            "SELECT session_id FROM canvas_recording_bindings WHERE subject_kind = ? AND subject_id = ?",
            (kind, subject_id),
        ).fetchone()
    return row["session_id"] if row else ""


def _parse_performed(value: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return _now()
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as err:
        raise ValueError("Time performed must be a date and time with a UTC offset.") from err
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Time performed must include a UTC offset; local host time is not assumed.")
    return parsed.astimezone(timezone.utc).isoformat()


def _next_seq(db, session_id: str) -> int:
    row = db.execute(
        "SELECT COALESCE(MAX(seq), 0) + 1 FROM canvas_recording_activities WHERE session_id = ?",
        (session_id,),
    ).fetchone()
    return int(row[0] if row else 1)


def _insert_activity(db, session_id: str, fields: dict) -> dict:
    activity_id = fields.get("id") or f"ra-{uuid.uuid4().hex[:12]}"
    seq = _next_seq(db, session_id)
    recorded_at = fields.get("recorded_at") or _now()
    db.execute(
        """INSERT INTO canvas_recording_activities
           (id, session_id, seq, occurred_at, recorded_at, device_label, device_id,
            application, app_id, app_package, app_version, supported_version,
            activity, details, source, intended_activity, attempted, operator_reported,
            independently_observed, outcome, execution_outcome, exit_code, run_id,
            scenario_run_id, node_id, evidence_refs_json, ledger_ref, correction_of, details_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            activity_id, session_id, seq, fields["occurred_at"], recorded_at,
            fields.get("device_label") or "", fields.get("device_id") or "",
            fields.get("application") or "", fields.get("app_id") or "",
            fields.get("app_package") or "", fields.get("app_version") or "",
            fields.get("supported_version") or "", fields.get("activity") or "",
            fields.get("details") or "", fields.get("source") or "manual",
            fields.get("intended_activity") or fields.get("activity") or "",
            1 if fields.get("attempted") else 0,
            1 if fields.get("operator_reported") else 0,
            1 if fields.get("independently_observed") else 0,
            fields.get("outcome") or "", fields.get("execution_outcome") or "",
            fields.get("exit_code"), fields.get("run_id") or "",
            fields.get("scenario_run_id") or "", fields.get("node_id") or "",
            json.dumps(fields.get("evidence_refs") or [], ensure_ascii=False),
            fields.get("ledger_ref") or "", fields.get("correction_of") or "",
            json.dumps(fields.get("provenance") or {}, ensure_ascii=False),
        ),
    )
    db.execute(
        "UPDATE canvas_recording_sessions SET updated_at = ? WHERE id = ?",
        (recorded_at, session_id),
    )
    item = _row_activity(db.execute(
        "SELECT * FROM canvas_recording_activities WHERE id = ?", (activity_id,)
    ).fetchone())
    event_type = "activity_corrected" if item["correction_of"] else f"{item['source']}_activity"
    _stage_event(db, session_id, event_type, {
        "activity_id": activity_id, "occurred_at": item["occurred_at"], "recorded_at": item["recorded_at"],
        "device_id": item["device_id"], "app_id": item["app_id"], "app_package": item["app_package"],
        "app_version": item["app_version"], "supported_version": item["supported_version"],
        "run_id": item["run_id"], "scenario_run_id": item["scenario_run_id"], "node_id": item["node_id"],
        "correction_of": item["correction_of"], "attempted": item["attempted"],
        "execution_outcome": item["execution_outcome"], "outcome": item["outcome"],
        "dispatch_id": item["provenance"].get("dispatch_id", ""),
        "activity_snapshot_sha256": _activity_snapshot_sha256(item),
    }, activity_id=activity_id)
    return item


def _finish_activity(session_id: str, item: dict) -> dict:
    _publish_journal(session_id)
    with _db() as db:
        pending = db.execute(
            "SELECT published_hash,last_error FROM canvas_recording_journal WHERE session_id=? AND activity_id=?",
            (session_id, item["id"]),
        ).fetchone()
    item["ledger_ref"] = pending["published_hash"]
    item["provenance_degraded"] = not bool(item["ledger_ref"])
    return item


def _match_device(db, label: str) -> tuple[str, str]:
    text = str(label or "").strip()
    if not text:
        raise ValueError("Enter the device.")
    exact = db.execute(
        "SELECT id, alias FROM devices WHERE id = ? LIMIT 1",
        (text,),
    ).fetchone()
    if exact:
        return exact["id"], exact["alias"]
    matches = db.execute(
        "SELECT id, alias FROM devices WHERE lower(alias) = lower(?) ORDER BY id",
        (text,),
    ).fetchall()
    if len(matches) > 1:
        raise ValueError(
            "More than one device uses this label. Enter the exact device ID to choose one."
        )
    if matches:
        return matches[0]["id"], matches[0]["alias"]
    return "", text[:160]


def _match_application(db, label: str) -> tuple[str, str, str]:
    text = str(label or "").strip()
    if not text:
        raise ValueError("Enter the application.")
    try:
        import action_catalog
        defs = action_catalog.definitions(wb.RESEARCH)
    except Exception:
        defs = {}
    for app_id, app in defs.items():
        names = {app_id.lower(), str(app.get("name") or "").lower(), str(app.get("package") or "").lower()}
        if text.lower() in names:
            return app_id, str(app.get("name") or text), str(app.get("package") or "")
    return "", text[:160], ""


def add_manual_activity(session_id: str, body: dict) -> dict:
    activity = str(body.get("activity") or "").strip()
    if not activity:
        raise ValueError("Enter the activity.")
    if len(activity) > 200:
        raise ValueError("Activity must be 200 characters or fewer.")
    details = str(body.get("details") or "").strip()
    if len(details) > 4000:
        raise ValueError("Details must be 4000 characters or fewer.")
    reported_time = str(body.get("occurred_at") or body.get("time") or "").strip()
    recorded_at = _now()
    occurred_at = _parse_performed(reported_time) if reported_time else recorded_at
    time_provenance = {
        "occurred_source": "operator_reported" if reported_time else "host_recorded_default",
        "original_occurred_at": reported_time,
        "recorded_source": "canvas_host",
    }
    with _db() as db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        session = _require_session(db, session_id)
        if session["status"] != "recording":
            raise ValueError("Start a recording before adding a manual activity.")
        device_id, device_label = _match_device(db, str(body.get("device") or ""))
        app_id, application, package = _match_application(db, str(body.get("application") or ""))
        row = _insert_activity(db, session_id, {
            "occurred_at": occurred_at,
            "recorded_at": recorded_at,
            "device_id": device_id,
            "device_label": device_label,
            "application": application,
            "app_id": app_id,
            "app_package": package,
            "activity": activity,
            "details": details,
            "source": "manual",
            "intended_activity": activity,
            "attempted": False,
            "operator_reported": True,
            "independently_observed": False,
            "outcome": "Operator reported",
            "execution_outcome": "operator_reported",
            "exit_code": None,
            "provenance": {
                "class": "operator_reported",
                "time": time_provenance,
                "note": "Manual entry is the practitioner's report. It is not an independent observation.",
            },
        })
    result = _finish_activity(session_id, row)
    try:
        import journal_store
        journal_store.add_manual_entry(
            {
                "device_id": result.get("device_id", ""),
                "device_label": result.get("device_label", ""),
                "session_id": session_id,
                "app_id": result.get("app_id", ""),
                "app_name": result.get("application", ""),
                "app_package": result.get("app_package", ""),
                "activity": result.get("activity", ""),
                "intended_activity": result.get("intended_activity", ""),
                "details": result.get("details", ""),
                "started_at": result.get("occurred_at", ""),
                "finished_at": result.get("occurred_at", ""),
                "evidence_refs": result.get("evidence_refs") or [],
                "practitioner_outcome": "unreviewed",
            },
            source_key=f"recact:{result['id']}",
        )
    except Exception:
        pass
    return result

_CHECKPOINT_OUTCOMES = {
    "observed": "Observed by practitioner",
    "unresolved": "Unresolved (practitioner report)",
}


def _checkpoint_text(value, label, maximum, *, optional=False):
    if not isinstance(value, str) or len(value) > maximum or (not optional and not value.strip()):
        raise ValueError(f"Enter {label} (up to {maximum} characters).")
    return value.strip()


def _checkpoint_outcome(value):
    if not isinstance(value, str) or value not in _CHECKPOINT_OUTCOMES:
        raise ValueError("Choose Observed or Unresolved. Canvas will not infer the result.")
    return value


def add_manual_checkpoint(session_id: str, body: dict) -> dict:
    """Append one practitioner statement for the exact saved manual card; no run linkage."""
    from puma_canvas.engine.manual_checkpoint import is_manual
    if wb.PREVIEW_ONLY:
        raise PermissionError("Record observations in Normal Canvas, not the demonstration.")
    required = {"scenario_id", "revision", "node_id", "operator", "outcome", "note", "device", "request_id"}
    if not isinstance(body, dict) or set(body) != required:
        raise ValueError("Open the exact saved manual activity before recording a result.")
    scenario_id = _checkpoint_text(body["scenario_id"], "the saved plan", 160)
    node_id = _checkpoint_text(body["node_id"], "the saved step", 160)
    revision = body["revision"]
    request_id = body["request_id"]
    if (type(revision) is not int or not 1 <= revision <= 2**31 - 1
            or not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id)):
        raise ValueError("Reopen the saved step before recording a result.")
    actor = _checkpoint_text(body["operator"], "your name or initials", 80)
    outcome = _checkpoint_outcome(body["outcome"])
    note = _checkpoint_text(body["note"], "what you saw or why it is unresolved", 4000)
    device = _checkpoint_text(body["device"], "the handset or device", 160)
    payload_hash = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    activity_id = "ra-mc-" + uuid.uuid5(uuid.NAMESPACE_URL, f"puma:manual:{session_id}:{request_id}").hex
    with _db() as db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        session = _require_session(db, session_id)
        start = db.execute(
            """SELECT payload_json FROM canvas_recording_journal WHERE session_id=?
               AND event_type='session_started' ORDER BY journal_seq LIMIT 1""", (session_id,),
        ).fetchone()
        # A note may describe an actual hand action, but it must not be
        # assigned production provenance from an example recording.
        if not start or json.loads(start["payload_json"]).get("classification") != "":
            raise PermissionError("Use a Normal recording, not an example or an unclassified older session.")
        prior = db.execute("SELECT * FROM canvas_recording_activities WHERE id=? AND session_id=?",
                           (activity_id, session_id)).fetchone()
        if prior:
            row = _row_activity(prior)
            if (row["provenance"].get("manual_checkpoint") or {}).get("request_sha256") != payload_hash:
                raise wb.ConflictError("That recording request was already used. Reopen the card before adding another result.")
        else:
            if session["status"] != "recording":
                raise wb.ConflictError("This recording has stopped. Start or open an active recording.")
            source = db.execute(
                """SELECT s.body AS current_body,v.body,v.name FROM scenarios s JOIN scenario_revisions v
                   ON v.scenario_id=s.id AND v.revision=s.revision WHERE s.id=? AND s.revision=?""",
                (scenario_id, revision),
            ).fetchone()
            if not source or source["current_body"] != source["body"]:
                raise wb.ConflictError("The plan changed or was deleted. Reopen and check the current saved version.")
            plan = json.loads(source["body"])
            nodes = [node for node in plan["nodes"] if node.get("id") == node_id]
            if (plan.get("id") != scenario_id or plan.get("revision") != revision
                    or len(nodes) != 1 or not is_manual(nodes[0])):
                raise ValueError("Choose a manual activity on the saved plan, not an automatic step.")
            node = nodes[0]
            input_fields = node.get("inputs") or {}
            instruction = _checkpoint_text(input_fields.get("instruction") or "", "what to do on the card", 2000)
            application = _checkpoint_text(
                input_fields.get("application") or node.get("app_id") or "", "the application on the card", 160,
            )
            expected = _checkpoint_text((node.get("assertions") or {}).get("expected") or "",
                                        "what to look for on the card", 1000, optional=True)
            label = _checkpoint_text(node.get("label"), "the activity title", 90)
            planned_phone = node.get("device_id") or ""
            if planned_phone:
                assigned = db.execute("SELECT id, alias, details FROM devices WHERE id=?", (planned_phone,)).fetchone()
                if not assigned or device != planned_phone:
                    raise wb.ConflictError("The assigned phone no longer matches. Reopen the plan and choose the correct phone.")
                info = json.loads(assigned["details"] or "{}")
                if (info.get("is_synthetic") or info.get("device_origin") == "synthetic"
                        or info.get("transport") == "Simulated fixture"):
                    raise PermissionError("A simulated phone cannot supply a Normal manual activity result.")
                device_id, device_label = assigned["id"], assigned["alias"]
                device_basis = "reported_for_saved_assignment"
            else:
                # Free text is the practitioner's identification; never guess
                # a registration from an alias or attach it to a connected phone.
                device_id, device_label = "", device
                device_basis = "operator_label_not_resolved"
            at = _now()
            row = _insert_activity(db, session_id, {
                "id": activity_id, "occurred_at": at, "recorded_at": at, "device_id": device_id,
                "device_label": device_label, "application": application, "activity": label,
                "intended_activity": instruction, "details": note, "node_id": node_id,
                "source": "manual", "attempted": False, "operator_reported": True,
                "independently_observed": False, "outcome": _CHECKPOINT_OUTCOMES[outcome],
                "execution_outcome": "operator_" + outcome, "exit_code": None,
                "provenance": {
                    "class": "operator_reported",
                    "time": {"occurred_source": "host_recorded_default", "recorded_source": "canvas_host"},
                    "manual_checkpoint": {
                        "scenario_id": scenario_id, "scenario_name": source["name"], "revision": revision,
                        "node_id": node_id, "snapshot_sha256": hashlib.sha256(source["body"].encode()).hexdigest(),
                        "outcome": outcome, "operator": actor, "expected": expected,
                        "device_basis": device_basis, "request_sha256": payload_hash,
                    },
                    "note": "Practitioner report; not a Canvas run or independent observation.",
                },
            })
    return _finish_activity(session_id, row)



def correct_activity(session_id: str, activity_id: str, body: dict) -> dict:
    """Append an attributed correction. No original row or evidence is rewritten."""
    activity = str(body.get("activity") or "").strip()
    if not activity or len(activity) > 200:
        raise ValueError("Enter the corrected activity (up to 200 characters).")
    details = str(body.get("details") or "").strip()
    if len(details) > 4000:
        raise ValueError("Details must be 4000 characters or fewer.")
    author = str(body.get("author") or "").strip()
    reason = str(body.get("reason") or "").strip()
    if not author or len(author) > 80:
        raise ValueError("Enter the amendment author (up to 80 characters).")
    if not reason or len(reason) > 1000:
        raise ValueError("Enter the reason for this amendment (up to 1000 characters).")
    expected_parent = str(body.get("expected_current_id") or "").strip()
    reported_time = str(body.get("occurred_at") or body.get("time") or "").strip()
    recorded_at = _now()
    time_provenance = {
        "occurred_source": "operator_reported" if reported_time else "preserved_original",
        "original_occurred_at": reported_time,
        "recorded_source": "canvas_host",
    }
    with _db() as db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        _require_session(db, session_id)
        original = db.execute(
            "SELECT * FROM canvas_recording_activities WHERE id = ? AND session_id = ?",
            (activity_id, session_id),
        ).fetchone()
        if not original:
            raise LookupError("Activity not found in this recording.")
        if expected_parent:
            rows = db.execute(
                "SELECT id,correction_of FROM canvas_recording_activities WHERE session_id=? ORDER BY seq",
                (session_id,),
            ).fetchall()
            roots, latest = {}, {}
            for entry in rows:
                roots[entry["id"]] = roots.get(entry["correction_of"], entry["id"])
                latest[roots[entry["id"]]] = entry["id"]
            current_id = latest.get(roots[activity_id])
            if expected_parent != activity_id or current_id != expected_parent:
                raise ValueError("A newer amendment exists. Open the latest entry before correcting it.")
        original_provenance = json.loads(original["details_json"] or "{}")
        checkpoint = original_provenance.get("manual_checkpoint")
        if checkpoint:
            if not expected_parent:
                raise ValueError("Reopen the latest practitioner report before correcting it.")
            outcome = _checkpoint_outcome(body.get("checkpoint_outcome"))
            _checkpoint_text(details, "what you saw or why it is unresolved", 4000)
            # An amendment can correct a report, not assign it to another saved activity.
            if (activity != original["activity"] or
                    any(body.get(key) and body[key] != original[stored] for key, stored in
                        (("device", "device_label"), ("application", "application")))):
                raise ValueError("Open the correct plan step to report a different phone or activity.")
            checkpoint = {**checkpoint, "outcome": outcome, "operator": author}
            checkpoint.pop("request_sha256", None)
        elif "checkpoint_outcome" in body:
            raise ValueError("This record is not a planned manual activity.")
        orig_time = original_provenance.get("time") or {}
        if not reported_time:
            time_provenance["original_occurred_at"] = orig_time.get("original_occurred_at") or ""
            time_provenance["preserved_source"] = orig_time.get("preserved_source") or orig_time.get("occurred_source") or ""
        occurred_at = _parse_performed(reported_time) if reported_time else original["occurred_at"]
        device_id, device_label = (_match_device(db, str(body["device"])) if body.get("device") and not checkpoint else
                                   (original["device_id"], original["device_label"]))
        app_id, application, package = (_match_application(db, str(body["application"])) if body.get("application") and not checkpoint else
                                        (original["app_id"], original["application"], original["app_package"]))
        same_application = (app_id, package, application.casefold()) == (
            original["app_id"], original["app_package"], original["application"].casefold(),
        )
        same_device = (device_id, device_label.casefold()) == (original["device_id"], original["device_label"].casefold())
        retains_evidence = same_application and same_device
        row = _insert_activity(db, session_id, {
            "occurred_at": occurred_at,
            "recorded_at": recorded_at,
            "device_id": device_id,
            "device_label": device_label,
            "application": application,
            "app_id": app_id or (original["app_id"] if same_application else ""),
            "app_package": package or (original["app_package"] if same_application else ""),
            "app_version": original["app_version"] if same_application and same_device else "",
            "supported_version": original["supported_version"] if same_application else "",
            "activity": activity,
            "details": details,
            "source": "manual",
            "intended_activity": original["intended_activity"] if checkpoint else activity,
            "attempted": False,
            "operator_reported": True,
            "independently_observed": False,
            "outcome": _CHECKPOINT_OUTCOMES[outcome] if checkpoint else "Operator reported correction",
            "execution_outcome": ("operator_" + outcome) if checkpoint else "operator_correction",
            "exit_code": None,
            "run_id": original["run_id"] if retains_evidence else "",
            "scenario_run_id": original["scenario_run_id"] if retains_evidence else "",
            "node_id": original["node_id"] if retains_evidence else "",
            "evidence_refs": json.loads(original["evidence_refs_json"] or "[]") if retains_evidence else [],
            "correction_of": activity_id,
            "provenance": {
                "class": "operator_reported",
                **({"manual_checkpoint": checkpoint} if checkpoint else {}),
                "time": time_provenance,
                "corrects": activity_id,
                "amendment": {
                    "author": author, "reason": reason, "recorded_at": recorded_at,
                    "author_source": "reported_by_operator",
                },
                "original_activity": original["activity"],
                "original_outcome": original["outcome"],
                "evidence_retained": retains_evidence,
                "note": "Correction appended. The original activity was kept.",
            },
        })
    result = _finish_activity(session_id, row)
    try:
        import journal_store
        orig_id = ""
        with wb.transaction() as jdb:
            journal_store.ensure_schema(jdb)
            orig_row = jdb.execute(
                "SELECT id FROM journal_entries WHERE source_key = ?",
                (f"recact:{activity_id}",),
            ).fetchone()
            if orig_row:
                orig_id = str(orig_row["id"])
        skey = f"recact:{result['id']}"
        if orig_id:
            journal_store.amend_entry(
                orig_id,
                {
                    "reason": reason,
                    "device_id": result.get("device_id", ""),
                    "device_label": result.get("device_label", ""),
                    "app_name": result.get("application", ""),
                    "activity": result.get("activity", ""),
                    "intended_activity": result.get("intended_activity", ""),
                    "note": result.get("details", ""),
                    "started_at": result.get("occurred_at", ""),
                    "finished_at": result.get("occurred_at", ""),
                    "evidence_refs": result.get("evidence_refs") or [],
                },
                source_key=skey,
            )
        else:
            journal_store.add_manual_entry(
                {
                    "device_id": result.get("device_id", ""),
                    "device_label": result.get("device_label", ""),
                    "session_id": session_id,
                    "scenario_run_id": result.get("scenario_run_id", ""),
                    "run_id": result.get("run_id", ""),
                    "node_id": result.get("node_id", ""),
                    "app_id": result.get("app_id", ""),
                    "app_name": result.get("application", ""),
                    "app_package": result.get("app_package", ""),
                    "activity": result.get("activity", ""),
                    "intended_activity": result.get("intended_activity", ""),
                    "details": result.get("details", ""),
                    "started_at": result.get("occurred_at", ""),
                    "finished_at": result.get("occurred_at", ""),
                    "evidence_refs": result.get("evidence_refs") or [],
                    "practitioner_outcome": "unreviewed",
                },
                source_key=skey,
            )
    except Exception:
        pass
    return result


def _independent(db, run_id: str, attempt_id: str = "", verification_step_id: str = "") -> bool:
    _, claim = observations.scoped_observation(db, run_id, attempt_id, verification_step_id)
    return observations.independent(claim)


def parameter_description(parameters: dict) -> str:
    """Describe routine settings without exposing account or activity payloads."""
    parts = []
    if "front_camera" in parameters:
        front = str(parameters["front_camera"]).lower() == "true"
        parts.append("Front camera" if front else "Rear camera")
    if "zoom" in parameters:
        zoom = parameters["zoom"]
        parts.append("no zoom" if str(zoom) in {"0", "0.0"} else f"zoom level {zoom}")
    for key, label in (("tab_index", "Browser tab"), ("duration", "Duration"), ("duration_seconds", "Duration")):
        value = parameters.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            parts.append(f"{label} {value}" + (" seconds" if key.startswith("duration") else ""))
    return ", ".join(parts) + "." if parts else ""


def activity_view(items: list[dict]) -> list[dict]:
    """Return one performed row per original, with amendments attached."""
    originals = {row["id"]: {**row, "amendments": []} for row in items if not row["correction_of"]}
    roots = {row["id"]: row["correction_of"] for row in items}
    for row in sorted(items, key=lambda item: item["seq"]):
        if not row["correction_of"]:
            continue
        root = row["correction_of"]
        while roots.get(root):
            root = roots[root]
        if root in originals:
            originals[root]["amendments"].append(row)
    return list(originals.values())


def practitioner_outcome(*, source: str, state: str, independently_observed: bool, correction_of: str = "") -> str:
    if source == "manual":
        return "Operator reported correction" if correction_of else "Operator reported"
    if state == "failed":
        return "Execution failed"
    if state == "cancelled":
        return "Cancelled"
    if independently_observed:
        return "Independently observed"
    if state == "passed":
        return "Return check passed"
    return "Returned, unconfirmed"


def _automated_outcome(state, execution_outcome, attempted, claim):
    if state == "cancelled":
        return False, "Cancelled"
    if not attempted:
        return False, "Not executed"
    if state == "failed":
        return False, "Execution failed"
    if execution_outcome in {"uncertain_outcome", "partial_completion"}:
        return False, "Completion unconfirmed"
    observed = observations.independent(claim)
    if claim and claim["verification_outcome"] == "contradicted":
        return False, "Observation contradicted"
    return observed, practitioner_outcome(source="automated", state=state, independently_observed=observed)


def record_automated_attempt(
    *,
    session_id: str,
    occurred_at: str,
    device_id: str = "",
    device_label: str = "",
    app_id: str = "",
    application: str = "",
    app_package: str = "",
    app_version: str = "",
    supported_version: str = "",
    activity: str = "",
    details: str = "",
    state: str = "",
    execution_outcome: str = "",
    error: str = "",
    exit_code: int | None = None,
    run_id: str = "",
    scenario_run_id: str = "",
    node_id: str = "",
    evidence_refs: list | None = None,
    attempted: bool = True,
    parameters: dict | None = None,
    attempt_id: str = "",
    verification_step_id: str = "",
    verification_subject_sha256: str = "",
    dispatch_id: str = "",
    runner_timing: dict | None = None,
) -> dict | None:
    """Append one attempted action. Failures stay in the session. Exit 0 is not ground truth."""
    if not session_id:
        return None
    label = str(activity or "Action").strip() or "Action"
    supplied_timing = runner_timing if isinstance(runner_timing, dict) else {}
    durations = {k: supplied_timing[k] for k in ("runner_duration_ms", "navigation_ms", "activity_ms", "evidence_ms")
                 if type(supplied_timing.get(k)) is int and supplied_timing[k] >= 0}
    timing = {"measurements_ms": durations,
              "source": "runner monotonic (reported)" if supplied_timing.get("timing_source") == "monotonic_runner"
              else "measurement source unconfirmed"} if durations else {}
    detail = str(details or "").strip()
    detail = (detail or ("The runner reported a failure." if state == "failed" else ""))[:4000]
    # A missing confirmation, a raised error, or a zero exit code does not erase the row
    # and does not by itself prove an artefact.
    recorded_at = _now()
    with _db() as db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        session = db.execute(
            "SELECT id, started_at, stopped_at FROM canvas_recording_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        if not session:
            return None
        dispatch = None
        if dispatch_id:
            dispatch = db.execute(
                """SELECT * FROM canvas_recording_attempts WHERE id=? AND session_id=? AND scenario_run_id=? AND node_id=?""",
                (dispatch_id, session_id, scenario_run_id, node_id),
            ).fetchone()
            if not dispatch:
                raise ValueError("The recording dispatch intent does not match this attempt.")
            if dispatch["activity_id"]:
                item = _row_activity(db.execute(
                    "SELECT * FROM canvas_recording_activities WHERE id=?", (dispatch["activity_id"],),
                ).fetchone())
                item["provenance_degraded"] = not bool(item["ledger_ref"])
                return item
        performed = dispatch["started_at"] if dispatch else occurred_at or recorded_at
        if not dispatch and (performed < session["started_at"] or (
            session["stopped_at"] and performed >= session["stopped_at"]
        )):
            return None
        subject, claim = observations.scoped_observation(
            db, run_id, attempt_id, verification_step_id, verification_subject_sha256,
        )
        observed, outcome = _automated_outcome(state, execution_outcome, attempted, claim)
        note = "Exit code 0 does not confirm ground-truth generation." if exit_code == 0 else ""
        if state == "failed":
            note = "Execution failed. The activity record is kept and does not claim that no artefact was created."
        row = _insert_activity(db, session_id, {
            "occurred_at": performed,
            "recorded_at": recorded_at,
            "device_id": device_id,
            "device_label": device_label or device_id or "Unassigned",
            "application": application or app_id or "Application",
            "app_id": app_id,
            "app_package": app_package,
            "app_version": app_version,
            "supported_version": supported_version,
            "activity": label,
            "details": detail,
            "source": "automated",
            "intended_activity": label,
            "attempted": attempted,
            "operator_reported": False,
            "independently_observed": observed,
            "outcome": outcome,
            "execution_outcome": execution_outcome or state,
            "exit_code": exit_code,
            "run_id": run_id,
            "scenario_run_id": scenario_run_id,
            "node_id": node_id,
            "evidence_refs": list(evidence_refs or []),
            "provenance": {
                "class": "independently_observed" if observed else "attempted_execution",
                "intended_activity": label,
                "time": {
                    "occurred_source": (
                        "host_dispatch" if dispatch else "runner_supplied" if occurred_at else "host_recorded_default"
                    ),
                    "original_occurred_at": performed,
                    "recorded_source": "canvas_host",
                },
                "state": state,
                "runner_timing": timing,
                "parameters": parameters or {},
                "technical_error": error,
                "exit_code": exit_code,
                "note": note,
                "verification_scope": {
                    "attempt_id": attempt_id, "step_id": verification_step_id, "subject_sha256": subject,
                } if subject else {},
                "verification_id_at_capture": claim["id"] if claim else "",
                "dispatch_id": dispatch_id,
                "attempt_group": {"run_id": scenario_run_id, "node_id": node_id, "iteration": dispatch["iteration"]}
                                 if dispatch else {},
                "attempt_number": dispatch["attempt"] if dispatch else None,
            },
        })
        if dispatch:
            db.execute("UPDATE canvas_recording_attempts SET activity_id=? WHERE id=?", (row["id"], dispatch_id))
    return _finish_activity(session_id, row)


_EXPORT_REDACTED = "[redacted from activity export]"
_SECRET_PARAMETER = re.compile(
    r"pass(?:word|phrase|code)?|pin|otp|secret|token|credential|api[-_ ]?key|private[-_ ]?key|"
    r"authorization|auth[-_ ]?key|cookie|recipient|email|url|uri|path|filename",
    re.IGNORECASE,
)


_PRIVATE_EXPORT_VALUE = re.compile(
    r"""(?ix)
    \b(?:bearer|basic) \s+ [^\s,;"']+
    | \b(?:api[-_ ]?key|credential|access[-_ ]?token|cookie|client[-_ ]?secret) \s* [:=]
    | https?://[^\s/@]+:[^\s/@]+@
    | (?<![\w/])(?:[a-z]:[\\/]|\\\\|/(?:home|Users|private|var|tmp|mnt|etc|opt)/)
    | -----BEGIN\s+(?:[A-Z0-9]+\s+)*PRIVATE\s+KEY-----
    """,
)


def _export_text(value: Any) -> str:
    from export import _scrub_text

    text = _scrub_text(str(value))
    return _EXPORT_REDACTED if _PRIVATE_EXPORT_VALUE.search(text) else text


def _synthetic_parameter(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): _EXPORT_REDACTED if _SECRET_PARAMETER.search(str(key)) else _synthetic_parameter(nested)
            for key, nested in value.items()
            if _export_text(key) == str(key)
        }
    if isinstance(value, (list, tuple)):
        return [_synthetic_parameter(nested) for nested in value]
    if isinstance(value, str):
        return _export_text(value)
    if value is None or type(value) in (int, float, bool):
        return value
    return _export_text(value)


def exportable_parameters(parameters: dict, *, synthetic: bool = False) -> dict:
    # Minimised exports retain only typed, nonidentity settings. Authorised
    # synthetic exports additionally retain safe nested practitioner settings.
    if synthetic:
        return _synthetic_parameter(parameters)
    public = {"front_camera", "zoom", "tab_index", "duration", "duration_seconds"}
    return {key: value if key in public and type(value) in (int, float, bool, type(None))
            else _EXPORT_REDACTED for key, value in parameters.items()}


def _spreadsheet_cell(value: Any) -> str:
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = "yes" if value else "no"
    else:
        text = str(value)
    if text[:1] in {"\t", "\r", "\n"} or text.lstrip()[:1] in {"=", "+", "-", "@", "＝", "＋", "－", "＠"}:
        return "'" + text
    return text


def _evidence_text(refs: list) -> str:
    parts = []
    for ref in refs or []:
        if isinstance(ref, dict):
            kind = ref.get("kind") or "evidence"
            locator = ref.get("path") or ref.get("run_id") or ref.get("url") or ""
            parts.append(f"{kind}:{locator}" if locator else kind)
        else:
            parts.append(str(ref))
    return _export_text("; ".join(parts))


EXPORT_PROJECTION_VERSION = 2

PRIMARY_COLUMNS = ["Time", "Device", "Application", "Activity", "Details", "Source", "Outcome"]
PROVENANCE_COLUMNS = [
    "Activity ID", "Recorded at", "Application version", "Supported version",
    "Run ID", "Scenario run ID", "Node ID", "Execution outcome", "Exit code",
    "Evidence references", "Intended activity", "Attempted", "Operator reported",
    "Independently observed", "Correction of", "Record status", "Device ID", "Application package",
    "Action parameters", "Ledger entry", "Current record", "Lineage root", "Attempt group",
    "Attempt number", "Diagnostics", "Provenance status", "Projection version",
    "Source time as recorded", "Source time offset", "Source clock",
    "Amendment author (reported)", "Amendment reason",
]
_TYPED_AUDIT_COLUMNS = {
    "Exit code": "number",
    "Attempted": "boolean",
    "Operator reported": "boolean",
    "Independently observed": "boolean",
    "Current record": "boolean",
    "Attempt number": "number",
}


def export_projection(session: dict) -> dict:
    """Build the versioned audit/current projection shared by review exports.

    The audit list keeps every committed row in chronological order. The current
    list resolves each correction chain to its latest amendment while retaining
    the stable activity ID and the lineage root it supersedes.
    """
    items = list(session.get("activities") or [])
    parents = {item["id"]: item.get("correction_of") or "" for item in items}

    def root_of(activity_id: str) -> str:
        root = activity_id
        seen = set()
        while parents.get(root):
            if root in seen:
                break
            seen.add(root)
            root = parents[root]
        return root

    current_by_root: dict = {}
    for item in sorted(items, key=lambda row: row["seq"]):
        current_by_root[root_of(item["id"])] = item

    audit = []
    for item in items:
        root = root_of(item["id"])
        current = current_by_root.get(root)
        audit.append({
            **item,
            "row_id": item["id"],
            "lineage_root": root,
            "is_current": bool(current and current["id"] == item["id"]),
            "supersedes": item.get("correction_of") or "",
        })

    originals = {item["id"] for item in items if not item.get("correction_of")}
    current = [
        {**item, "row_id": item["id"], "lineage_root": root, "is_current": True}
        for root, item in current_by_root.items() if root in originals
    ]
    current.sort(key=lambda row: (row["occurred_at"], row["recorded_at"], row["seq"]))
    return {"version": EXPORT_PROJECTION_VERSION, "current": current, "audit": audit}


def _primary_activity(item: dict) -> list:
    return [
        item["occurred_at"], _export_text(item["device_label"]), _export_text(item["application"]),
        _export_text(item["activity"]), _export_text(item["details"]),
        "Manual" if item["source"] == "manual" else "Automated", _export_text(item["outcome"]),
    ]


def _attempt_group_text(item: dict) -> str:
    group = item["provenance"].get("attempt_group") or {}
    if not group:
        return ""
    return json.dumps(group, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _diagnostics_text(item: dict, *, synthetic: bool = False) -> str:
    provenance = item["provenance"]
    diagnostics = {}
    for key in ("state", "note"):
        if provenance.get(key):
            diagnostics[key] = _export_text(provenance[key])
    if provenance.get("parameters"):
        diagnostics["parameters"] = exportable_parameters(provenance["parameters"], synthetic=synthetic)
    if provenance.get("runner_timing"):
        diagnostics["runner_timing"] = provenance["runner_timing"]
    checkpoint = provenance.get("manual_checkpoint")
    if isinstance(checkpoint, dict):
        # Export the attributable scope but not the duplicate-request hash.
        diagnostics["manual_checkpoint"] = {
            key: _export_text(checkpoint[key]) if isinstance(checkpoint[key], str) else checkpoint[key]
            for key in ("scenario_id", "scenario_name", "revision", "node_id", "snapshot_sha256", "outcome",
                        "operator", "expected", "device_basis") if key in checkpoint
        }
    op_rev = item.get("operator_review")
    if isinstance(op_rev, dict) and op_rev.get("outcome"):
        diagnostics["operator_review"] = {
            "outcome": _export_text(op_rev.get("outcome", "")),
            "actor": _export_text(op_rev.get("actor", "")),
            "recorded_at": str(op_rev.get("recorded_at") or ""),
            "note": _export_text(op_rev.get("note", "")),
        }
    if not diagnostics:
        return ""
    return json.dumps(diagnostics, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _audit_activity(item: dict, *, synthetic: bool = False) -> list:
    time_meta = item["provenance"].get("time") or {}
    amendment = item["provenance"].get("amendment") or {}
    original = str(time_meta.get("original_occurred_at") or "")
    offset = ""
    if original:
        try:
            parsed = datetime.fromisoformat(original)
            digits = parsed.strftime("%z") if parsed.utcoffset() is not None else ""
            offset = f"{digits[:3]}:{digits[3:5]}" + (f":{digits[5:]}" if len(digits) > 5 else "") if digits else ""
        except (ValueError, OverflowError):
            pass
    return [
        item["id"], item["recorded_at"], item["app_version"], item["supported_version"],
        item["run_id"], item["scenario_run_id"], item["node_id"],
        item["execution_outcome"] if re.fullmatch(r"[a-z_]+", item["execution_outcome"]) else _export_text(item["outcome"]),
        item["exit_code"], _evidence_text(item["evidence_refs"]), _export_text(item["intended_activity"]),
        item["attempted"], item["operator_reported"], item["independently_observed"],
        item["correction_of"], item["record_status"], item["device_id"], item["app_package"],
        json.dumps(exportable_parameters(
            item["provenance"].get("parameters") or {}, synthetic=synthetic,
        ), ensure_ascii=False),
        item["ledger_ref"], item.get("is_current", False), item.get("lineage_root") or item["id"],
        _attempt_group_text(item), item["provenance"].get("attempt_number"),
        _diagnostics_text(item, synthetic=synthetic),
        "Needs review" if item.get("provenance_degraded") else "Published" if item["ledger_ref"] else "Pending",
        EXPORT_PROJECTION_VERSION,
        _export_text(original), offset, _export_text(time_meta.get("occurred_source")),
        _export_text(amendment.get("author")), _export_text(amendment.get("reason")),
    ]


def _export_name(session: dict, extension: str) -> str:
    return "puma-activity-" + (_SAFE_NAME.sub("-", _export_text(session["name"])).strip("-") or session["id"]) + extension


def _export_session(session_id: str, mode: str, authorised: bool) -> dict:
    if mode not in {"minimised", "synthetic"}:
        raise ValueError("Export mode must be minimised or synthetic.")
    session = get_session(session_id)
    if mode == "synthetic":
        if authorised is not True:
            raise PermissionError("Synthetic export requires explicit authorisation.")
        if session.get("classification") != "synthetic":
            raise PermissionError("Synthetic export requires a session classified synthetic at creation.")
    return session


def session_unresolved_json(session_id: str) -> tuple[str, bytes]:
    """Separate typed projection of saved intent, never a run or observation export."""
    session = get_session(session_id)
    manifest = {
        "schema_version": "canvas-recording-unresolved-attempts-v1",
        "session_id": session["id"],
        "session_status": session["status"],
        "classification": session["classification"],
        "scope": "Saved dispatch intent without a linked activity outcome at export.",
        "attempts": [
            {
                "kind": "unresolved_dispatch_intent",
                "dispatch_intent_id": row["id"],
                "scenario_run_id": row["scenario_run_id"],
                "step_id": row["node_id"],
                "iteration": row["iteration"],
                "attempt": row["attempt"],
                "host_intent_time": row["started_at"],
                "command_reached_device": None,
                "outcome": None,
                "independent_observation": None,
            }
            for row in session["unresolved_attempts"]
        ],
    }
    return f'puma-unresolved-{session["id"]}.json', (
        json.dumps(manifest, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    ).encode("utf-8")


def _clean_recorder_csv(value: Any) -> str:
    text = _spreadsheet_cell(value)
    return re.sub(r"\r\n|\r|\n", " | ", text)


def _recorder_status_palette(value: Any) -> tuple[str, str] | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw in {"passed", "pass", "ok", "completed", "confirmed", "verified", "published", "returned", "consistent"}:
        return ("#DCFCE7", "#166534")
    if "review" in raw or "degraded" in raw or "inconclusive" in raw or raw in {"warning", "pending", "partial"}:
        return ("#FFEDD5", "#C2410C")
    if "fail" in raw or "error" in raw or "reject" in raw or "contradict" in raw or "corrupt" in raw:
        return ("#FEE2E2", "#991B1B")
    if raw in {"running", "active", "in progress"}:
        return ("#DBEAFE", "#1D4ED8")
    return None


def session_csv(session_id: str, *, mode: str = "minimised", authorised: bool = False, tz_name: str = "UTC") -> tuple[str, bytes]:
    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    session = _export_session(session_id, mode, authorised)
    synthetic = mode == "synthetic"
    projection = export_projection(session)
    columns = [*PRIMARY_COLUMNS, *PROVENANCE_COLUMNS]
    headers = [
        (f"Time ({canonical_tz})" if col == "Time" and canonical_tz != "UTC"
         else f"Recorded at ({canonical_tz})" if col == "Recorded at" and canonical_tz != "UTC"
         else col)
        for col in columns
    ]
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(headers)
    for item in projection["audit"]:
        values = [*_primary_activity(item), *_audit_activity(item, synthetic=synthetic)]
        out_row = []
        for col, value in zip(columns, values, strict=True):
            if col in {"Time", "Recorded at"} and value:
                out_row.append(_clean_recorder_csv(canvas_tz.format_timestamp(str(value), canonical_tz)))
            else:
                out_row.append(_clean_recorder_csv(value))
        writer.writerow(out_row)
    return _export_name(session, ".csv"), buffer.getvalue().encode("utf-8-sig")


def session_jsonl(session_id: str, *, mode: str = "minimised", authorised: bool = False) -> tuple[str, bytes]:
    """Export the same redacted audit rows as CSV and XLSX, preserving JSON scalar types."""
    session = _export_session(session_id, mode, authorised)
    synthetic = mode == "synthetic"
    columns = (*PRIMARY_COLUMNS, *PROVENANCE_COLUMNS)
    lines = []
    for item in export_projection(session)["audit"]:
        values = [*_primary_activity(item), *_audit_activity(item, synthetic=synthetic)]
        record = dict(zip(columns, values, strict=True))
        record["Action parameters"] = json.loads(record["Action parameters"])
        record["Attempt group"] = json.loads(record["Attempt group"]) if record["Attempt group"] else None
        record["Diagnostics"] = json.loads(record["Diagnostics"]) if record["Diagnostics"] else None
        lines.append(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
    return _export_name(session, ".jsonl"), "".join(lines).encode("utf-8")


def session_xlsx(session_id: str, *, mode: str = "minimised", authorised: bool = False, tz_name: str = "UTC") -> tuple[str, bytes]:
    try:
        import xlsxwriter
    except ImportError as err:
        raise ValueError("Install the Canvas requirements to enable XLSX export.") from err

    canonical_tz = canvas_tz.normalize_timezone(tz_name, default="UTC")
    session = _export_session(session_id, mode, authorised)
    synthetic = mode == "synthetic"
    projection = export_projection(session)
    tz_label = "Host clock UTC" if canonical_tz == "UTC" else f"Displayed in {canonical_tz} · source Host clock UTC"
    time_headers = [
        (f"Time ({canonical_tz})" if col == "Time" and canonical_tz != "UTC"
         else f"Recorded at ({canonical_tz})" if col == "Recorded at" and canonical_tz != "UTC"
         else col)
        for col in PRIMARY_COLUMNS
    ]
    audit_headers = [
        (f"Time ({canonical_tz})" if col == "Time" and canonical_tz != "UTC"
         else f"Recorded at ({canonical_tz})" if col == "Recorded at" and canonical_tz != "UTC"
         else col)
        for col in (PRIMARY_COLUMNS + PROVENANCE_COLUMNS)
    ]
    buffer = io.BytesIO()
    options = {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    with xlsxwriter.Workbook(buffer, options) as workbook:
        font_name = "Segoe UI"
        title_fmt = workbook.add_format({
            "font_name": font_name, "font_size": 14, "bold": True,
            "bg_color": "#0F172A", "font_color": "#FFFFFF", "valign": "vcenter", "indent": 1,
        })
        sub_fmt = workbook.add_format({
            "font_name": font_name, "font_size": 10, "italic": True,
            "bg_color": "#EFF6FF", "font_color": "#334155", "valign": "vcenter", "indent": 1,
            "bottom": 2, "bottom_color": "#2563EB",
        })
        header_fmt = workbook.add_format({
            "font_name": font_name, "font_size": 10.5, "bold": True,
            "bg_color": "#1E3A5F", "font_color": "#FFFFFF", "valign": "vcenter", "text_wrap": True,
            "border": 1, "border_color": "#CBD5E1", "bottom": 2, "bottom_color": "#0F172A",
        })
        header_sec_fmt = workbook.add_format({
            "font_name": font_name, "font_size": 10.5, "bold": True,
            "bg_color": "#334155", "font_color": "#FFFFFF", "valign": "vcenter", "text_wrap": True,
            "border": 1, "border_color": "#CBD5E1", "bottom": 2, "bottom_color": "#0F172A",
        })
        body_even = workbook.add_format({
            "font_name": font_name, "font_size": 10, "text_wrap": True, "valign": "vcenter",
            "bg_color": "#FFFFFF", "font_color": "#0F172A", "border": 1, "border_color": "#CBD5E1",
        })
        body_odd = workbook.add_format({
            "font_name": font_name, "font_size": 10, "text_wrap": True, "valign": "vcenter",
            "bg_color": "#F8FAFC", "font_color": "#0F172A", "border": 1, "border_color": "#CBD5E1",
        })
        key_fmt = workbook.add_format({
            "font_name": font_name, "font_size": 10, "bold": True, "valign": "vcenter",
            "bg_color": "#F1F5F9", "font_color": "#1E293B", "border": 1, "border_color": "#CBD5E1",
        })
        num_even = workbook.add_format({
            "font_name": font_name, "font_size": 10, "valign": "vcenter", "num_format": "#,##0",
            "bg_color": "#FFFFFF", "font_color": "#0F172A", "border": 1, "border_color": "#CBD5E1",
        })
        num_odd = workbook.add_format({
            "font_name": font_name, "font_size": 10, "valign": "vcenter", "num_format": "#,##0",
            "bg_color": "#F8FAFC", "font_color": "#0F172A", "border": 1, "border_color": "#CBD5E1",
        })
        badge_cache: dict[tuple[str, str], Any] = {}
        badge_cols = {"Outcome", "Execution outcome", "Provenance status", "Status"}
        status_info_keys = {"Status", "Provenance status"}

        def get_badge_fmt(bg: str, fg: str):
            key = (bg, fg)
            if key not in badge_cache:
                badge_cache[key] = workbook.add_format({
                    "font_name": font_name, "font_size": 10, "bold": True,
                    "bg_color": bg, "font_color": fg, "align": "center", "valign": "vcenter",
                    "text_wrap": True, "border": 1, "border_color": "#CBD5E1",
                })
            return badge_cache[key]

        def tab_color(name: str) -> str:
            low = name.lower()
            if "activity" in low:
                return "#2563EB"
            if "session" in low:
                return "#1E3A8A"
            if "device" in low:
                return "#0F766E"
            return "#475569"

        def write_sheet(name, columns, widths, rows, *, subtitle="", typed=None, split_primary=0, is_kv=False):
            sheet = workbook.add_worksheet(name)
            sheet.set_tab_color(tab_color(name))
            sheet.hide_gridlines(2)
            sheet.set_landscape()
            sheet.set_paper(9)
            sheet.fit_to_pages(1, 0)
            sheet.repeat_rows(0, 3)
            sheet.set_row(0, 30)
            sheet.set_row(1, 22)
            sheet.set_row(2, 8)
            sheet.set_row(3, 28)
            sheet.freeze_panes(4, 0)
            last_col = len(columns) - 1
            sheet.merge_range(0, 0, 0, last_col, f"PUMA Canvas · {name}", title_fmt)
            sheet.merge_range(1, 0, 1, last_col, subtitle or tz_label, sub_fmt)
            for col_idx, col_name in enumerate(columns):
                h_fmt = header_sec_fmt if (split_primary and col_idx >= split_primary) else header_fmt
                sheet.write(3, col_idx, col_name, h_fmt)
            for index, width in enumerate(widths):
                w = max(width, 27) if ("Time" in columns[index] or "Recorded at" in columns[index]) else width
                sheet.set_column(index, index, w)
            row_count = 0
            for idx, values in enumerate(rows):
                r_no = 4 + idx
                row_count = idx + 1
                base_fmt = body_odd if idx % 2 == 1 else body_even
                num_fmt = num_odd if idx % 2 == 1 else num_even
                row_key = str(values[0] or "") if is_kv and values else ""
                for col, value in enumerate(values):
                    col_name = columns[col]
                    cell_fmt = key_fmt if (is_kv and col == 0) else base_fmt
                    if col_name in badge_cols or (is_kv and col == 1 and row_key in status_info_keys):
                        pal = _recorder_status_palette(value)
                        if pal:
                            cell_fmt = get_badge_fmt(*pal)
                    if value is None:
                        sheet.write_blank(r_no, col, None, cell_fmt)
                        continue
                    kind = (typed or {}).get(col_name)
                    if kind == "boolean" and isinstance(value, bool):
                        sheet.write_boolean(r_no, col, value, cell_fmt)
                    elif kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
                        sheet.write_number(r_no, col, value, num_fmt)
                    elif isinstance(value, bool):
                        sheet.write_string(r_no, col, "yes" if value else "no", cell_fmt)
                    elif (col_name.startswith("Time") or col_name.startswith("Recorded at")) and value:
                        sheet.write_string(r_no, col, canvas_tz.format_timestamp(str(value), canonical_tz), cell_fmt)
                    else:
                        sheet.write_string(r_no, col, _spreadsheet_cell(value), cell_fmt)
                sheet.set_row(r_no, 22)
            if row_count:
                sheet.autofilter(3, 0, 3 + row_count, last_col)

        write_sheet(
            "Activity Record", time_headers, [28, 22, 24, 30, 52, 16, 26],
            map(_primary_activity, projection["current"]),
            subtitle=f"{_export_text(session['name'])} · {tz_label}",
        )
        write_sheet(
            "Session Information", ["Field", "Value"], [28, 82], [
                ("Session", _export_text(session["name"])),
                ("Status", session["status"]),
                ("Started", canvas_tz.format_timestamp(str(session["started_at"] or ""), canonical_tz)),
                ("Stopped", canvas_tz.format_timestamp(str(session["stopped_at"] or ""), canonical_tz)),
                ("Display timezone", canonical_tz),
                ("Time standard", f"{tz_label}; original source time and offset retained in Audit History"),
                ("Session ID", session["id"]),
                ("Projection version", str(EXPORT_PROJECTION_VERSION)),
                ("Provenance status", session["provenance"]["status"]),
                ("Evidence limits", "On-device artefact verification requires supporting evidence. Operator amendments retain the original in Audit History."),
                ("Parameters", (
                    "Authorised synthetic action parameters; credential and identity fields remain excluded."
                    if synthetic else "Account identities, free-text action payloads and URLs are excluded from automated parameters."
                )),
            ],
            subtitle=f"Session summary and provenance metadata · {tz_label}",
            is_kv=True,
        )
        seen = dict.fromkeys(
            (_export_text(r["device_label"]), r["device_id"], _export_text(r["application"]), r["app_package"],
             r["app_version"], r["supported_version"]) for r in projection["audit"]
        )
        write_sheet(
            "Devices and Applications",
            ["Device", "Device ID", "Application", "Package", "Observed version", "Supported version"],
            [26, 24, 28, 34, 24, 24],
            seen,
            subtitle="Recorded handsets, packages, and app versions in this session.",
        )
        write_sheet(
            "Audit History", audit_headers,
            [28, 22, 24, 30, 44, 16, 26] + [24] * (len(PROVENANCE_COLUMNS) - 1) + [55],
            ([*_primary_activity(item), *_audit_activity(item, synthetic=synthetic)]
             for item in projection["audit"]),
            subtitle=f"Complete append-only audit trail including amendments and provenance · {tz_label}",
            typed=_TYPED_AUDIT_COLUMNS,
            split_primary=len(PRIMARY_COLUMNS),
        )
    return _export_name(session, ".xlsx"), buffer.getvalue()
