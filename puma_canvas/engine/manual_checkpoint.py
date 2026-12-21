"""Shared Canvas boundary for a planned practitioner activity and controlled manual resume."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import re
import secrets
import sqlite3
from typing import Any, Iterable

ACTION_ID = "manual_checkpoint"
RUN_BLOCKED = (
    "This plan contains a manual activity. Open its card to record what you see. "
    "Canvas does not run or automatically continue this plan."
)

_DIGEST_RE = re.compile(r"[0-9a-f]{64}")
_BOUNDARY_STATES = ("paused_at_manual_boundary", "post_manual_verified", "resuming_remaining")


def is_manual(node):
    return node.get("action_id") == ACTION_ID


def refuse_automatic(nodes):
    if any(is_manual(n) for n in nodes):
        raise ValueError(RUN_BLOCKED)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _digest(value: Any) -> str:
    return sha256(
        json.dumps(
            value,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{label} must be a non-empty string without leading or trailing whitespace.")
    return value


def _require_hex64(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ValueError(f"{label} must be a 64-character lowercase hex SHA-256 digest.")
    return value


def _normalize_node_ids(values: Any, label: str) -> list[str]:
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple, set, frozenset)):
        raise ValueError(f"{label} must be a sequence or set of node IDs.")
    seen: set[str] = set()
    ordered: list[str] = []
    for item in values:
        nid = _require_text(item, f"{label} entry")
        if nid in seen:
            raise ValueError(f"{label} contains duplicate node ID '{nid}'.")
        seen.add(nid)
        ordered.append(nid)
    return ordered


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _entered_or_executed_nodes(db: sqlite3.Connection, scenario_run_id: str) -> set[str]:
    entered: set[str] = set()
    if _table_exists(db, "canvas_recovery_tickets"):
        for row in db.execute(
            "SELECT node_id FROM canvas_recovery_tickets WHERE scenario_run_id=? AND state='entered'",
            (scenario_run_id,),
        ).fetchall():
            entered.add(row[0])
    if _table_exists(db, "canvas_execution_receipts"):
        for row in db.execute(
            "SELECT node_id FROM canvas_execution_receipts WHERE scenario_run_id=?",
            (scenario_run_id,),
        ).fetchall():
            entered.add(row[0])
    return entered


def _boundary_digest(
    scenario_run_id: str,
    node_id: str,
    device_id: str,
    epoch_id: str,
    completed_node_ids: list[str],
    remaining_node_ids: list[str],
    session_absence_sha256: str,
) -> str:
    return _digest({
        "scenario_run_id": scenario_run_id,
        "node_id": node_id,
        "device_id": device_id,
        "epoch_id": epoch_id,
        "completed_node_ids": completed_node_ids,
        "remaining_node_ids": remaining_node_ids,
        "session_absence_sha256": session_absence_sha256,
    })


def ensure_schema(db: sqlite3.Connection) -> None:
    """Create manual boundary and append-only verification tables (additive, no implicit commit)."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS canvas_manual_boundaries (
            scenario_run_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            epoch_id TEXT NOT NULL,
            completed_node_ids_json TEXT NOT NULL,
            remaining_node_ids_json TEXT NOT NULL,
            session_released INTEGER NOT NULL CHECK(session_released = 1),
            session_absence_sha256 TEXT NOT NULL,
            boundary_digest TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN (
                'paused_at_manual_boundary',
                'post_manual_verified',
                'resuming_remaining'
            )),
            paused_at TEXT NOT NULL,
            verification_digest TEXT NOT NULL DEFAULT '',
            verified_at TEXT NOT NULL DEFAULT '',
            resume_token_sha256 TEXT NOT NULL DEFAULT '',
            token_consumed INTEGER NOT NULL DEFAULT 0 CHECK(token_consumed IN (0, 1)),
            resumed_at TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(scenario_run_id, node_id)
        )
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS canvas_manual_boundaries_monotonic
        BEFORE UPDATE ON canvas_manual_boundaries
        WHEN NOT (
            NEW.scenario_run_id = OLD.scenario_run_id
            AND NEW.node_id = OLD.node_id
            AND NEW.device_id = OLD.device_id
            AND NEW.epoch_id = OLD.epoch_id
            AND NEW.completed_node_ids_json = OLD.completed_node_ids_json
            AND NEW.remaining_node_ids_json = OLD.remaining_node_ids_json
            AND NEW.session_released = OLD.session_released
            AND NEW.session_absence_sha256 = OLD.session_absence_sha256
            AND NEW.boundary_digest = OLD.boundary_digest
            AND NEW.paused_at = OLD.paused_at
            AND (
                (
                    OLD.state = 'paused_at_manual_boundary'
                    AND NEW.state = 'post_manual_verified'
                    AND OLD.token_consumed = 0
                    AND NEW.token_consumed = 0
                    AND NEW.verification_digest != ''
                    AND NEW.resume_token_sha256 != ''
                    AND NEW.verified_at != ''
                )
                OR (
                    OLD.state = 'post_manual_verified'
                    AND NEW.state = 'resuming_remaining'
                    AND OLD.token_consumed = 0
                    AND NEW.token_consumed = 1
                    AND NEW.verification_digest = OLD.verification_digest
                    AND NEW.verified_at = OLD.verified_at
                    AND NEW.resume_token_sha256 = OLD.resume_token_sha256
                    AND NEW.resumed_at != ''
                )
            )
        )
        BEGIN SELECT RAISE(ABORT, 'Manual boundary state transition is not permitted'); END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS canvas_manual_boundaries_no_delete
        BEFORE DELETE ON canvas_manual_boundaries
        BEGIN SELECT RAISE(ABORT, 'Manual boundary record cannot be deleted'); END
    """)
    db.execute("""
        CREATE TABLE IF NOT EXISTS canvas_manual_boundary_verifications (
            verification_digest TEXT PRIMARY KEY,
            scenario_run_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            boundary_digest TEXT NOT NULL,
            operator TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK(outcome = 'observed'),
            note TEXT NOT NULL,
            fresh_state_check TEXT NOT NULL,
            fresh_state_sha256 TEXT NOT NULL,
            device_epoch_id TEXT NOT NULL,
            verified_at TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS canvas_manual_boundary_verifications_lookup
        ON canvas_manual_boundary_verifications(scenario_run_id, node_id)
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS canvas_manual_boundary_verifications_no_update
        BEFORE UPDATE ON canvas_manual_boundary_verifications
        BEGIN SELECT RAISE(ABORT, 'Manual boundary verification record is immutable'); END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS canvas_manual_boundary_verifications_no_delete
        BEFORE DELETE ON canvas_manual_boundary_verifications
        BEGIN SELECT RAISE(ABORT, 'Manual boundary verification record cannot be deleted'); END
    """)


_BOUNDARY_COLS = (
    "scenario_run_id",
    "node_id",
    "device_id",
    "epoch_id",
    "completed_node_ids_json",
    "remaining_node_ids_json",
    "session_released",
    "session_absence_sha256",
    "boundary_digest",
    "state",
    "paused_at",
    "verification_digest",
    "verified_at",
    "resume_token_sha256",
    "token_consumed",
    "resumed_at",
)


def _row_dict(row: sqlite3.Row | tuple, cols: tuple[str, ...]) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return {c: row[c] for c in cols}
    return {c: row[i] for i, c in enumerate(cols)}


def pause_at_boundary(
    db: sqlite3.Connection,
    *,
    scenario_run_id: str,
    node_id: str,
    device_id: str,
    epoch_id: str,
    completed_node_ids: Iterable[str],
    remaining_node_ids: Iterable[str],
    session_released: bool,
    session_absence_sha256: str,
) -> dict[str, Any]:
    """Pause a mixed plan at a manual boundary only after proving session release."""
    ensure_schema(db)
    scenario_run_id = _require_text(scenario_run_id, "scenario_run_id")
    node_id = _require_text(node_id, "node_id")
    device_id = _require_text(device_id, "device_id")
    epoch_id = _require_text(epoch_id, "epoch_id")
    if session_released is not True:
        raise ValueError("Cannot pause at manual boundary unless session_released is True.")
    session_absence_sha256 = _require_hex64(session_absence_sha256, "session_absence_sha256")
    completed = _normalize_node_ids(completed_node_ids, "completed_node_ids")
    remaining = _normalize_node_ids(remaining_node_ids, "remaining_node_ids")
    if node_id in completed or node_id in remaining:
        raise ValueError(f"Manual boundary node '{node_id}' cannot appear in completed or remaining nodes.")
    overlap = sorted(set(completed) & set(remaining))
    if overlap:
        raise ValueError(
            f"completed_node_ids and remaining_node_ids must not overlap: {', '.join(overlap)}."
        )
    already_entered = _entered_or_executed_nodes(db, scenario_run_id)
    entered_overlap = sorted(set(remaining) & already_entered)
    if entered_overlap:
        raise ValueError(
            "remaining_node_ids already entered or executed and cannot be queued for resume: "
            + ", ".join(entered_overlap)
        )

    b_digest = _boundary_digest(
        scenario_run_id, node_id, device_id, epoch_id, completed, remaining, session_absence_sha256
    )
    completed_json = json.dumps(completed, ensure_ascii=False, separators=(",", ":"))
    remaining_json = json.dumps(remaining, ensure_ascii=False, separators=(",", ":"))

    existing = db.execute(
        f"SELECT {','.join(_BOUNDARY_COLS)} FROM canvas_manual_boundaries "
        "WHERE scenario_run_id=? AND node_id=?",
        (scenario_run_id, node_id),
    ).fetchone()
    if existing is not None:
        rec = _row_dict(existing, _BOUNDARY_COLS)
        if rec["state"] == "paused_at_manual_boundary" and hmac.compare_digest(rec["boundary_digest"], b_digest):
            return {
                "scenario_run_id": scenario_run_id,
                "node_id": node_id,
                "device_id": device_id,
                "epoch_id": epoch_id,
                "completed_node_ids": completed,
                "remaining_node_ids": remaining,
                "session_released": True,
                "session_absence_sha256": session_absence_sha256,
                "boundary_digest": b_digest,
                "state": rec["state"],
                "paused_at": rec["paused_at"],
            }
        raise ValueError(
            f"Manual boundary '{scenario_run_id}/{node_id}' already exists in state '{rec['state']}'."
        )

    paused_at = _utc_now()
    db.execute(
        """INSERT INTO canvas_manual_boundaries (
            scenario_run_id, node_id, device_id, epoch_id,
            completed_node_ids_json, remaining_node_ids_json,
            session_released, session_absence_sha256, boundary_digest,
            state, paused_at
        ) VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, 'paused_at_manual_boundary', ?)""",
        (
            scenario_run_id,
            node_id,
            device_id,
            epoch_id,
            completed_json,
            remaining_json,
            session_absence_sha256,
            b_digest,
            paused_at,
        ),
    )
    return {
        "scenario_run_id": scenario_run_id,
        "node_id": node_id,
        "device_id": device_id,
        "epoch_id": epoch_id,
        "completed_node_ids": completed,
        "remaining_node_ids": remaining,
        "session_released": True,
        "session_absence_sha256": session_absence_sha256,
        "boundary_digest": b_digest,
        "state": "paused_at_manual_boundary",
        "paused_at": paused_at,
    }


def verify_boundary_and_authorize_resume(
    db: sqlite3.Connection,
    *,
    scenario_run_id: str,
    node_id: str,
    operator: str,
    outcome: str,
    note: str,
    fresh_state_check: str,
    fresh_state_sha256: str,
    device_epoch_id: str,
) -> dict[str, Any]:
    """Append an immutable operator verification and issue a single-use resume token."""
    ensure_schema(db)
    scenario_run_id = _require_text(scenario_run_id, "scenario_run_id")
    node_id = _require_text(node_id, "node_id")
    operator = _require_text(operator, "operator")
    if outcome != "observed":
        raise ValueError(
            f"Cannot authorize resume with outcome '{outcome}'; outcome must be 'observed'."
        )
    if not isinstance(note, str):
        raise ValueError("note must be a string.")
    fresh_state_check = _require_text(fresh_state_check, "fresh_state_check")
    fresh_state_sha256 = _require_hex64(fresh_state_sha256, "fresh_state_sha256")
    device_epoch_id = _require_text(device_epoch_id, "device_epoch_id")

    row = db.execute(
        f"SELECT {','.join(_BOUNDARY_COLS)} FROM canvas_manual_boundaries "
        "WHERE scenario_run_id=? AND node_id=?",
        (scenario_run_id, node_id),
    ).fetchone()
    if row is None:
        raise ValueError(f"Manual boundary '{scenario_run_id}/{node_id}' not found.")
    rec = _row_dict(row, _BOUNDARY_COLS)
    if rec["state"] != "paused_at_manual_boundary":
        raise ValueError(
            f"Manual boundary '{scenario_run_id}/{node_id}' cannot be verified from state '{rec['state']}'."
        )
    if not hmac.compare_digest(rec["epoch_id"], device_epoch_id):
        raise ValueError(
            f"Stale or mismatched device epoch: expected '{rec['epoch_id']}', got '{device_epoch_id}'."
        )

    completed = json.loads(rec["completed_node_ids_json"])
    remaining = json.loads(rec["remaining_node_ids_json"])
    expected_digest = _boundary_digest(
        rec["scenario_run_id"],
        rec["node_id"],
        rec["device_id"],
        rec["epoch_id"],
        completed,
        remaining,
        rec["session_absence_sha256"],
    )
    if not hmac.compare_digest(rec["boundary_digest"], expected_digest):
        raise ValueError("Manual boundary integrity check failed (tampered boundary_digest).")

    already_entered = _entered_or_executed_nodes(db, scenario_run_id)
    entered_overlap = sorted(set(remaining) & already_entered)
    if entered_overlap:
        raise ValueError(
            "Cannot authorize resume: remaining node(s) already entered or executed: "
            + ", ".join(entered_overlap)
        )

    verified_at = _utc_now()
    note_clean = note.strip()
    v_digest = _digest({
        "scenario_run_id": scenario_run_id,
        "node_id": node_id,
        "boundary_digest": expected_digest,
        "operator": operator,
        "outcome": outcome,
        "note": note_clean,
        "fresh_state_check": fresh_state_check,
        "fresh_state_sha256": fresh_state_sha256,
        "device_epoch_id": device_epoch_id,
        "verified_at": verified_at,
    })
    resume_token = secrets.token_urlsafe(32)
    token_hash = sha256(
        json.dumps(
            [resume_token, expected_digest, remaining],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()

    db.execute(
        """INSERT INTO canvas_manual_boundary_verifications (
            verification_digest, scenario_run_id, node_id, boundary_digest,
            operator, outcome, note, fresh_state_check, fresh_state_sha256,
            device_epoch_id, verified_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            v_digest,
            scenario_run_id,
            node_id,
            expected_digest,
            operator,
            outcome,
            note_clean,
            fresh_state_check,
            fresh_state_sha256,
            device_epoch_id,
            verified_at,
        ),
    )
    changed = db.execute(
        """UPDATE canvas_manual_boundaries
              SET state='post_manual_verified',
                  verification_digest=?,
                  verified_at=?,
                  resume_token_sha256=?
            WHERE scenario_run_id=? AND node_id=?
              AND state='paused_at_manual_boundary'
              AND token_consumed=0""",
        (v_digest, verified_at, token_hash, scenario_run_id, node_id),
    ).rowcount
    if changed != 1:
        raise ValueError("Manual boundary verification conflicted with a concurrent state change.")

    return {
        "scenario_run_id": scenario_run_id,
        "node_id": node_id,
        "device_id": rec["device_id"],
        "epoch_id": rec["epoch_id"],
        "state": "post_manual_verified",
        "boundary_digest": expected_digest,
        "verification_digest": v_digest,
        "operator": operator,
        "outcome": outcome,
        "note": note_clean,
        "fresh_state_check": fresh_state_check,
        "fresh_state_sha256": fresh_state_sha256,
        "verified_at": verified_at,
        "remaining_node_ids": list(remaining),
        "resume_token": resume_token,
    }


def consume_resume_authorization(
    db: sqlite3.Connection,
    *,
    scenario_run_id: str,
    node_id: str,
    resume_token: str,
    entered_or_completed_node_ids: Iterable[str],
    fresh_state_sha256: str | None = None,
    device_epoch_id: str | None = None,
) -> list[str]:
    """Atomically consume the single-use resume token and return allowed remaining node IDs.

    When ``fresh_state_sha256`` or ``device_epoch_id`` is provided, both are
    checked in constant time against the boundary and its immutable verification
    record before consuming the token.
    """
    scenario_run_id = _require_text(scenario_run_id, "scenario_run_id")
    node_id = _require_text(node_id, "node_id")
    if not isinstance(resume_token, str) or not resume_token or resume_token.strip() != resume_token:
        raise ValueError("resume_token must be a non-empty string.")
    caller_entered = set(_normalize_node_ids(entered_or_completed_node_ids, "entered_or_completed_node_ids"))
    expected_fresh_sha = (
        _require_hex64(fresh_state_sha256, "fresh_state_sha256")
        if fresh_state_sha256 is not None
        else None
    )
    expected_epoch = (
        _require_text(device_epoch_id, "device_epoch_id")
        if device_epoch_id is not None
        else None
    )

    if not _table_exists(db, "canvas_manual_boundaries"):
        raise ValueError(f"Manual boundary '{scenario_run_id}/{node_id}' not found.")
    row = db.execute(
        f"SELECT {','.join(_BOUNDARY_COLS)} FROM canvas_manual_boundaries "
        "WHERE scenario_run_id=? AND node_id=?",
        (scenario_run_id, node_id),
    ).fetchone()
    if row is None:
        raise ValueError(f"Manual boundary '{scenario_run_id}/{node_id}' not found.")
    rec = _row_dict(row, _BOUNDARY_COLS)
    if rec["state"] != "post_manual_verified" or rec["token_consumed"] != 0:
        raise ValueError("Resume authorization token has already been consumed or boundary is not verified.")

    completed = json.loads(rec["completed_node_ids_json"])
    remaining = json.loads(rec["remaining_node_ids_json"])
    expected_digest = _boundary_digest(
        rec["scenario_run_id"],
        rec["node_id"],
        rec["device_id"],
        rec["epoch_id"],
        completed,
        remaining,
        rec["session_absence_sha256"],
    )
    if not hmac.compare_digest(rec["boundary_digest"], expected_digest):
        raise ValueError("Manual boundary integrity check failed (tampered boundary_digest).")

    token_hash = sha256(
        json.dumps(
            [resume_token, expected_digest, remaining],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    if not rec["resume_token_sha256"] or not hmac.compare_digest(rec["resume_token_sha256"], token_hash):
        raise ValueError("Invalid resume authorization token for this manual boundary.")

    if expected_epoch is not None and not hmac.compare_digest(rec["epoch_id"], expected_epoch):
        raise ValueError(
            f"Stale or mismatched device epoch: expected '{rec['epoch_id']}', got '{expected_epoch}'."
        )
    if expected_fresh_sha is not None or expected_epoch is not None:
        if not _table_exists(db, "canvas_manual_boundary_verifications"):
            raise ValueError("Manual boundary verification record is missing; refusing resume.")
        vrow = db.execute(
            """SELECT fresh_state_sha256, device_epoch_id
                 FROM canvas_manual_boundary_verifications
                WHERE verification_digest=? AND scenario_run_id=? AND node_id=?""",
            (rec["verification_digest"], scenario_run_id, node_id),
        ).fetchone()
        if vrow is None:
            raise ValueError("Manual boundary verification record is missing; refusing resume.")
        if expected_fresh_sha is not None and not hmac.compare_digest(str(vrow[0] or ""), expected_fresh_sha):
            raise ValueError(
                "Fresh state SHA-256 mismatch: device state changed since manual boundary verification."
            )
        if expected_epoch is not None and not hmac.compare_digest(str(vrow[1] or ""), expected_epoch):
            raise ValueError(
                "Device epoch mismatch against manual boundary verification record."
            )

    blocked = caller_entered | set(completed) | {node_id} | _entered_or_executed_nodes(db, scenario_run_id)
    overlap = sorted(set(remaining) & blocked)
    if overlap:
        raise ValueError(
            "Cannot resume remaining nodes because node(s) were already entered or executed: "
            + ", ".join(overlap)
        )

    resumed_at = _utc_now()
    changed = db.execute(
        """UPDATE canvas_manual_boundaries
              SET state='resuming_remaining',
                  token_consumed=1,
                  resumed_at=?
            WHERE scenario_run_id=? AND node_id=?
              AND state='post_manual_verified'
              AND token_consumed=0
              AND resume_token_sha256=?""",
        (resumed_at, scenario_run_id, node_id, token_hash),
    ).rowcount
    if changed != 1:
        raise ValueError("Resume authorization token was already consumed or invalidated.")
    return list(remaining)


def list_boundaries(db: sqlite3.Connection, scenario_run_id: str) -> list[dict[str, Any]]:
    """Return all recorded manual boundaries and their verification metadata for a run."""
    scenario_run_id = _require_text(scenario_run_id, "scenario_run_id")
    if not _table_exists(db, "canvas_manual_boundaries"):
        return []
    verifications: dict[str, dict[str, Any]] = {}
    if _table_exists(db, "canvas_manual_boundary_verifications"):
        vcols = (
            "verification_digest",
            "scenario_run_id",
            "node_id",
            "boundary_digest",
            "operator",
            "outcome",
            "note",
            "fresh_state_check",
            "fresh_state_sha256",
            "device_epoch_id",
            "verified_at",
        )
        for vrow in db.execute(
            f"SELECT {','.join(vcols)} FROM canvas_manual_boundary_verifications WHERE scenario_run_id=?",
            (scenario_run_id,),
        ).fetchall():
            vd = _row_dict(vrow, vcols)
            verifications[vd["verification_digest"]] = vd

    items: list[dict[str, Any]] = []
    for row in db.execute(
        f"SELECT {','.join(_BOUNDARY_COLS)} FROM canvas_manual_boundaries "
        "WHERE scenario_run_id=? ORDER BY paused_at ASC, node_id ASC",
        (scenario_run_id,),
    ).fetchall():
        rec = _row_dict(row, _BOUNDARY_COLS)
        items.append({
            "scenario_run_id": rec["scenario_run_id"],
            "node_id": rec["node_id"],
            "device_id": rec["device_id"],
            "epoch_id": rec["epoch_id"],
            "completed_node_ids": json.loads(rec["completed_node_ids_json"]),
            "remaining_node_ids": json.loads(rec["remaining_node_ids_json"]),
            "session_released": bool(rec["session_released"]),
            "session_absence_sha256": rec["session_absence_sha256"],
            "boundary_digest": rec["boundary_digest"],
            "state": rec["state"],
            "paused_at": rec["paused_at"],
            "verification_digest": rec["verification_digest"],
            "verified_at": rec["verified_at"],
            "token_consumed": bool(rec["token_consumed"]),
            "resumed_at": rec["resumed_at"],
            "verification": verifications.get(rec["verification_digest"]),
        })
    return items
