"""Crash-safe Canvas attempt receipt storage; never initiates or repeats an action.

The caller owns the transaction and the owner lock:
* Commit prepare() before the external runner may be invoked.
* Dispatch only when PrepareResult.created is True and the transaction committed.
* Finish and publish the validated result ID atomically where possible. A process
  loss between runner output and publication leaves the exact output key and
  uncertainty intact. The output key alone never proves authorship or outcome.
* Call recover_lost() only after confirming loss of the exact run's owner, under
  its exclusive ownership guard. An ambiguous action is never eligible to rerun.
"""
from __future__ import annotations

from hashlib import sha256
import json
import re
import sqlite3
from datetime import datetime
from typing import NamedTuple


class ReceiptConflict(ValueError):
    """The receipt key already belongs to different admitted or terminal facts."""


class PrepareResult(NamedTuple):
    receipt_id: str
    created: bool


_UNCERTAIN = frozenset({
    "uncertain_outcome", "partial_completion", "digest_mismatch",
    "outcome_unknown", "transport_unavailable", "interruption_blocked",
    "cancelled", "host_timeout", "execution_interrupted",
})
_DIGEST = re.compile(r"[0-9a-f]{64}")
_OUTPUT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,239}")
_ADMISSION_COLS = (
    "scenario_run_id", "node_id", "iteration", "repetition", "attempt",
    "actor_device_id", "target_device_id", "admitted_at", "configuration_sha256",
    "execution_channel", "sequence", "actor_epoch_id", "target_epoch_id", "output_key",
)
_END_COLS = (
    "disposition", "finished_at", "run_id", "native_attempt_id",
    "runner_duration_ms", "stage", "termination_reason", "outcome_unknown",
)


def ensure_schema(db: sqlite3.Connection) -> None:
    """Idempotent additive schema, inside the caller's transaction."""
    _begin_if_needed(db)
    db.execute("""
        CREATE TABLE IF NOT EXISTS canvas_execution_receipts (
            receipt_id TEXT PRIMARY KEY,
            scenario_run_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            iteration INTEGER NOT NULL CHECK(iteration > 0),
            repetition INTEGER NOT NULL CHECK(repetition > 0),
            attempt INTEGER NOT NULL CHECK(attempt > 0),
            actor_device_id TEXT NOT NULL,
            target_device_id TEXT NOT NULL,
            admitted_at TEXT NOT NULL,
            configuration_sha256 TEXT NOT NULL,
            execution_channel TEXT NOT NULL CHECK(execution_channel IN ('synthetic','physical','unknown')),
            sequence INTEGER NOT NULL CHECK(sequence > 0),
            actor_epoch_id TEXT NOT NULL,
            target_epoch_id TEXT NOT NULL,
            output_key TEXT NOT NULL,
            disposition TEXT NOT NULL DEFAULT '',
            finished_at TEXT NOT NULL DEFAULT '',
            run_id TEXT NOT NULL DEFAULT '',
            native_attempt_id TEXT NOT NULL DEFAULT '',
            runner_duration_ms INTEGER CHECK(runner_duration_ms IS NULL OR runner_duration_ms >= 0),
            stage TEXT NOT NULL DEFAULT '',
            termination_reason TEXT NOT NULL DEFAULT '',
            outcome_unknown INTEGER NOT NULL DEFAULT 0 CHECK(outcome_unknown IN (0,1)),
            recovered_at TEXT NOT NULL DEFAULT '',
            UNIQUE (scenario_run_id, node_id, iteration, repetition, attempt)
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS canvas_execution_receipts_order
        ON canvas_execution_receipts(scenario_run_id, iteration, sequence, repetition, attempt, node_id)
    """)


def _begin_if_needed(db: sqlite3.Connection) -> None:
    # Also cover autocommit connections. No helper commits implicitly.
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")


def _utc(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("A UTC timestamp is required.")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("A timestamp with a UTC offset is required.") from exc
    if dt.tzinfo is None or dt.utcoffset().total_seconds() != 0 or "T" not in value:
        raise ValueError("A timestamp with a UTC offset is required.")
    # Preserve supplied precision, and don't impose wall-clock ordering on facts.
    return value


def _ref(value: str, *, required: bool = False) -> str:
    if (not isinstance(value, str) or (required and not value)
            or len(value) > 512 or value != value.strip()
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)):
        raise ValueError("Invalid receipt reference.")
    return value


def _nat(value: int, *, minimum: int = 1) -> int:
    if type(value) is not int or not minimum <= value < 2**63:
        raise ValueError("Invalid receipt position or duration.")
    return value


def _row(db: sqlite3.Connection, receipt_id: str) -> dict | None:
    cursor = db.execute("SELECT * FROM canvas_execution_receipts WHERE receipt_id=?", (receipt_id,))
    found = cursor.fetchone()
    return None if found is None else dict(zip((d[0] for d in cursor.description), found))


def prepare(
    db: sqlite3.Connection, *, srun_id: str, node_id: str, iteration: int, repetition: int,
    attempt: int, actor_device_id: str, target_device_id: str = "", admitted_at: str,
    configuration_sha256: str = "", execution_channel: str, sequence: int = 1,
    actor_epoch_id: str = "", target_epoch_id: str = "", output_key: str = "",
) -> PrepareResult:
    """Persist scope and host admission; it is NOT proof of an action attempt.

    A duplicate key with identical admission data is an idempotent lookup, never
    permission to dispatch again. Any conflicting admission is rejected. The
    timestamp on an exact retry must be the original admission timestamp.
    """
    key = (
        _ref(srun_id, required=True), _ref(node_id, required=True),
        _nat(iteration), _nat(repetition), _nat(attempt),
    )
    if execution_channel not in ("synthetic", "physical", "unknown"):
        raise ValueError("Unknown execution channel.")
    if not isinstance(configuration_sha256, str) or (configuration_sha256
                                                     and not _DIGEST.fullmatch(configuration_sha256)):
        raise ValueError("Invalid configuration digest.")
    if not isinstance(output_key, str) or output_key and not _OUTPUT_KEY.fullmatch(output_key):
        raise ValueError("Output key must be a basename, not a path.")
    facts = key + (
        _ref(actor_device_id, required=True), _ref(target_device_id), _utc(admitted_at),
        configuration_sha256, execution_channel, _nat(sequence),
        _ref(actor_epoch_id), _ref(target_epoch_id), output_key,
    )
    identifier = "cr-" + sha256(json.dumps(key, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    _begin_if_needed(db)
    inserted = db.execute(
        f"""INSERT INTO canvas_execution_receipts(receipt_id,{",".join(_ADMISSION_COLS)})
            VALUES ({",".join("?" for _ in range(len(facts)+1))}) ON CONFLICT DO NOTHING""",
        (identifier, *facts),
    ).rowcount
    if inserted == 1:
        return PrepareResult(identifier, True)
    existing = _row(db, identifier)
    if existing is None or tuple(existing[c] for c in _ADMISSION_COLS) != facts:
        raise ReceiptConflict("The same attempt key has different admission facts.")
    return PrepareResult(identifier, False)


def finish(
    db: sqlite3.Connection, receipt_id: str, *, disposition: str, finished_at: str,
    run_id: str = "", native_attempt_id: str = "", runner_duration_ms: int | None = None,
    stage: str = "", termination_reason: str = "", outcome_unknown: bool = False,
) -> None:
    """Record a terminal report, not proof of state or authority to repeat."""
    if type(outcome_unknown) is not bool:
        raise ValueError("Outcome uncertainty must be supplied explicitly.")
    if not isinstance(disposition, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,80}", disposition):
        raise ValueError("Invalid receipt disposition.")
    if disposition == "outcome_unknown":
        raise ValueError("Use recover_lost() for a lost-owner receipt without a measured end.")
    if native_attempt_id and not run_id:
        raise ValueError("A native attempt ID requires its published result ID.")
    facts = (
        disposition, _utc(finished_at), _ref(run_id), _ref(native_attempt_id),
        _nat(runner_duration_ms, minimum=0) if runner_duration_ms is not None else None,
        _ref(stage), _ref(termination_reason),
        int(bool(outcome_unknown or disposition in _UNCERTAIN or termination_reason in _UNCERTAIN)),
    )
    _begin_if_needed(db)
    sets = ",".join(f"{c}=?" for c in _END_COLS)
    n = db.execute(f"""UPDATE canvas_execution_receipts SET {sets}
        WHERE receipt_id=? AND disposition='' AND recovered_at=''""", (*facts, receipt_id)).rowcount
    if n:
        return
    existing = _row(db, receipt_id)
    if existing is None:
        raise LookupError("The admitted receipt is missing.")
    if existing["recovered_at"] or tuple(existing[c] for c in _END_COLS) != facts:
        raise ReceiptConflict("A terminal receipt cannot be rewritten.")


def recover_lost(db: sqlite3.Connection, srun_id: str, *, recovered_at: str) -> int:
    """Mark open receipts unknown after authoritative loss of the run owner.

    Does not set an action finish time, touch completed receipts, read output
    files, clear physical quarantine, or infer that the activity happened.
    """
    ts = _utc(recovered_at)
    _begin_if_needed(db)
    return db.execute(
        """UPDATE canvas_execution_receipts SET recovered_at=?, outcome_unknown=1,
           disposition='outcome_unknown', termination_reason='owner_lost'
           WHERE scenario_run_id=? AND disposition='' AND recovered_at=''""",
        (ts, _ref(srun_id, required=True)),
    ).rowcount


def read_attempts(db: sqlite3.Connection, srun_id: str) -> list[dict]:
    """Return durable receipts in plan order. This is not chronology."""
    records = db.execute(
        """SELECT * FROM canvas_execution_receipts WHERE scenario_run_id=?
           ORDER BY iteration, sequence, repetition, attempt, node_id""",
        (_ref(srun_id, required=True),),
    )
    keys = [d[0] for d in records.description]
    return [dict(zip(keys, row)) for row in records]

