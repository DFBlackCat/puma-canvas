"""Demo-only ordered trial queue. Never calls the scenario runner or a device."""
import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone

import blueprints
import workbench as wb

SCHEMA = """
CREATE TABLE IF NOT EXISTS trial_queue_v1 (
 id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL UNIQUE, preview TEXT NOT NULL,
 state TEXT NOT NULL, active TEXT, created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trial_events_v1 (
 seq INTEGER PRIMARY KEY, queue_id TEXT NOT NULL, kind TEXT NOT NULL,
 created TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS trial_due_v1 (
 queue_id TEXT PRIMARY KEY, deadline TEXT NOT NULL, spacing_seconds INTEGER NOT NULL,
 authority TEXT NOT NULL, arm_seq INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS trial_receipts_v1 (
 id TEXT PRIMARY KEY, queue_id TEXT NOT NULL, row_number INTEGER NOT NULL,
 payload TEXT NOT NULL, UNIQUE(queue_id,row_number)
);
"""


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def initialize():
    with wb.transaction() as db:
        db.executescript(SCHEMA)
    recover()


def _event(db, queue_id, kind, payload):
    db.execute("INSERT INTO trial_events_v1(queue_id,kind,created,payload) VALUES(?,?,?,?)",
               (queue_id, kind, wb.now(), _json(payload)))


def _load(db, queue_id):
    row = db.execute("SELECT * FROM trial_queue_v1 WHERE id=?", (queue_id,)).fetchone()
    if row is None:
        raise ValueError("Trial queue was not found.")
    result = dict(row)
    result["preview"] = json.loads(result["preview"])
    fingerprint = result["preview"].pop("preview_sha256")
    if fingerprint != result["fingerprint"] or _hash(result["preview"]) != fingerprint:
        raise ValueError("Stored trial plan no longer matches its fingerprint.")
    result["preview"]["preview_sha256"] = fingerprint
    due = db.execute("SELECT deadline,spacing_seconds FROM trial_due_v1 WHERE queue_id=?", (queue_id,)).fetchone()
    result["schedule"] = dict(due) if due is not None else None
    result["receipts"] = []
    for index, r in enumerate(db.execute(
            "SELECT * FROM trial_receipts_v1 WHERE queue_id=? ORDER BY row_number", (queue_id,)), 1):
        receipt = json.loads(r["payload"])
        if (index > len(result["preview"]["trials"]) or r["row_number"] != index
                or receipt["trial_number"] != index or receipt["receipt_id"] != r["id"]
                or receipt["queue_id"] != queue_id or receipt["plan_sha256"] != fingerprint
                or receipt["trial_sha256"] != _hash(result["preview"]["trials"][index-1])
                or receipt["device_observation"] is not None or receipt["scenario_run_id"] is not None):
            raise ValueError("Stored rehearsal receipt does not match its exact trial. No control was applied.")
        result["receipts"].append(receipt)
    result["events"] = [dict(seq=r[0], kind=r[1], time=r[2], detail=json.loads(r[3])) for r in db.execute(
        "SELECT seq,kind,created,payload FROM trial_events_v1 WHERE queue_id=? ORDER BY seq", (queue_id,))]
    return result


def list_queues():
    recover()
    with wb.transaction() as db:
        return [dict(r) for r in db.execute("SELECT id,fingerprint,state,created FROM trial_queue_v1 ORDER BY created DESC, id")]


def read(queue_id):
    recover()
    with wb.transaction() as db:
        return _load(db, queue_id)


def stage(request, fingerprint):
    preview = blueprints.preview_blueprint_campaign(request)
    if preview["preview_sha256"] != fingerprint:
        raise ValueError("The reviewed trial rows changed. Check the rows again.")
    if any(trial["bindings"]["channel"] != "synthetic" for trial in preview["trials"]):
        raise ValueError("Trial queues accept demonstration assignments only.")
    if len(_json(preview).encode()) > 512 * 1024:
        raise ValueError("Trial preview is too large for the local queue.")
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT id FROM trial_queue_v1 WHERE fingerprint=?", (fingerprint,)).fetchone()
        if existing:
            return _load(db, existing[0])
        queue_id = uuid.uuid4().hex
        db.execute("INSERT INTO trial_queue_v1 VALUES(?,?,?,'paused',NULL,?)",
                   (queue_id, fingerprint, _json(preview), wb.now()))
        _event(db, queue_id, "staged", {"fingerprint": fingerprint})
        return _load(db, queue_id)


def recover():
    with wb.transaction() as db:
        ids = list(db.execute("SELECT id FROM trial_queue_v1 WHERE state='working'"))
    for (queue_id,) in ids:
        try:
            with wb.claim_scenario_owner(wb.DATA, "trial-" + queue_id), wb.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                row = _load(db, queue_id)
                if row["state"] == "working":
                    db.execute("UPDATE trial_queue_v1 SET state='uncertain' WHERE id=?", (queue_id,))
                    db.execute("DELETE FROM trial_due_v1 WHERE queue_id=?", (queue_id,))
                    _event(db, queue_id, "interrupted", {"attempt_id": row["active"]})
        except wb.DeviceBusy:
            pass


def control(queue_id, command, expected_event, *, delay=None, spacing=None, authority=None, now=None):
    if type(expected_event) is not int:
        raise ValueError("Refresh the queue before choosing a control.")
    recover()
    with wb.claim_scenario_owner(wb.DATA, "trial-" + queue_id):
        with wb.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            row = _load(db, queue_id)
            if expected_event != row["events"][-1]["seq"]:
                raise ValueError("The queue changed. Refresh before acting.")
            state, active = row["state"], row["active"]
            due_at = None
            if command == "arm-schedule" and state in {"paused", "ready"}:
                if not authority or type(delay) is not int or not 5 <= delay <= 3600 or type(spacing) is not int or not 5 <= spacing <= 3600:
                    raise ValueError("Choose a delay and row spacing of 5 to 3600 seconds.")
                if row["preview"]["live_checked"] or row["preview"]["execution_authorized"] or any(
                    trial["bindings"]["channel"] != "synthetic" for trial in row["preview"]["trials"]
                ):
                    raise ValueError("Saved plans must be synthetic with no live authorization.")
                due_at = _utc_datetime(now) + timedelta(seconds=delay)
                seq = db.execute("INSERT INTO trial_events_v1(queue_id,kind,created,payload) VALUES(?,?,?,?)",
                    (queue_id,"schedule-armed",wb.now(),_json({"first_due":_stamp(due_at),"spacing_seconds":spacing}))).lastrowid
                db.execute("INSERT INTO trial_due_v1 VALUES(?,?,?,?,?)",
                           (queue_id,_stamp(due_at),spacing,authority,seq))
                db.execute("UPDATE trial_queue_v1 SET state='scheduled' WHERE id=?", (queue_id,))
                return _load(db, queue_id)
            if command == "resume" and state == "paused":
                target = "ready"
            elif command == "pause" and state in {"ready", "scheduled"}:
                target = "paused"
                db.execute("DELETE FROM trial_due_v1 WHERE queue_id=?", (queue_id,))
            elif command == "review-interruption" and state == "uncertain":
                receipt = next((r for r in row["receipts"] if r["attempt_id"] == active), None)
                target = ("complete" if len(row["receipts"]) == len(row["preview"]["trials"]) else "paused") if receipt else "held"
                _event(db, queue_id, "interruption-reviewed", {
                    "attempt_id": active, "receipt_id": receipt["receipt_id"] if receipt else None,
                    "result": target})
                db.execute("UPDATE trial_queue_v1 SET state=?, active=NULL WHERE id=?", (target, queue_id))
                return _load(db, queue_id)
            elif command == "rehearse-next" and state == "ready":
                trial = row["preview"]["trials"][len(row["receipts"])]
                active, target = uuid.uuid4().hex, "working"
            else:
                raise ValueError("That control is not available in this queue state.")
            db.execute("UPDATE trial_queue_v1 SET state=?,active=? WHERE id=?", (target, active, queue_id))
            _event(db, queue_id, command, {"attempt_id": active})
            if target != "working":
                return _load(db, queue_id)
        return _rehearse(queue_id, row["fingerprint"], trial, active, len(row["preview"]["trials"]))


def _store_receipt(queue_id, fingerprint, trial, attempt, due=None):
    # This local write is the only supported effect. It records the rehearsal,
    # not a forensic/device observation, scenario run, or inferred result.
    receipt = {"format": "canvas-trial-rehearsal-v1", "receipt_id": uuid.uuid4().hex,
               "attempt_id": attempt, "queue_id": queue_id, "plan_sha256": fingerprint,
               "trial_number": trial["row"], "trial_sha256": _hash(trial),
               "recorded_at": wb.now(), "scenario_run_id": None, "device_observation": None}
    if due is not None:
        receipt["due_at"] = due
    with wb.transaction() as db:
        db.execute("INSERT INTO trial_receipts_v1 VALUES(?,?,?,?)",
                   (receipt["receipt_id"], queue_id, trial["row"], _json(receipt)))
    return receipt


def _acknowledge(queue_id, receipt, total):
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        scheduled = db.execute("SELECT * FROM trial_due_v1 WHERE queue_id=?", (queue_id,)).fetchone()
        state = "complete" if receipt["trial_number"] == total else "ready"
        if state == "complete":
            db.execute("DELETE FROM trial_due_v1 WHERE queue_id=?", (queue_id,))
        elif scheduled:
            # Do not burst-fire late rows: keep the declared spacing from the later time.
            following = max(datetime.fromisoformat(scheduled["deadline"]), datetime.fromisoformat(receipt["recorded_at"]))
            following += timedelta(seconds=scheduled["spacing_seconds"])
            db.execute("UPDATE trial_due_v1 SET deadline=? WHERE queue_id=?", (_stamp(following),queue_id))
            state = "scheduled"
        db.execute("UPDATE trial_queue_v1 SET state=?,active=NULL WHERE id=?", (state, queue_id))
        _event(db, queue_id, "rehearsal-recorded", {"receipt_id": receipt["receipt_id"]})
        return _load(db, queue_id)


def _rehearse(queue_id, fingerprint, trial, attempt, total, due=None):
    receipt = _store_receipt(queue_id, fingerprint, trial, attempt, due)
    return _acknowledge(queue_id, receipt, total)



def _utc_datetime(now=None):
    return datetime.now(timezone.utc) if now is None else now.astimezone(timezone.utc)


def _stamp(time):
    return time.isoformat(timespec="milliseconds")


def disarm_foreign_schedules(authority):
    """Only the profile's scheduler owner performs this at cold start."""
    recover()
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in db.execute(
                "SELECT queue_id,deadline FROM trial_due_v1 JOIN trial_queue_v1 ON queue_id=id WHERE authority<>? AND state='scheduled'",
                (authority,)).fetchall():
            db.execute("DELETE FROM trial_due_v1 WHERE queue_id=?", (row["queue_id"],))
            db.execute("UPDATE trial_queue_v1 SET state='paused' WHERE id=?", (row["queue_id"],))
            _event(db,row["queue_id"],"schedule-disarmed-on-restart",{"prior_due":row["deadline"]})


def run_one_due(authority, now=None):
    """Admit at most one exact local receipt, using due time then opt-in order."""
    limit = _stamp(_utc_datetime(now))
    recover()
    with wb.transaction() as db:
        candidate = db.execute(
            """SELECT queue_id FROM trial_due_v1 JOIN trial_queue_v1 ON queue_id=id
               WHERE authority=? AND deadline<=? AND state='scheduled'
               ORDER BY deadline,arm_seq,queue_id LIMIT 1""", (authority, limit)).fetchone()
    if candidate is None:
        return None
    queue_id = candidate["queue_id"]
    try:
        with wb.claim_scenario_owner(wb.DATA,"trial-"+queue_id):
            with wb.transaction() as db:
                db.execute("BEGIN IMMEDIATE")
                schedule = db.execute("SELECT * FROM trial_due_v1 WHERE queue_id=?", (queue_id,)).fetchone()
                row = _load(db,queue_id)
                if (row["state"] != "scheduled" or schedule is None or schedule["authority"] != authority
                        or schedule["deadline"] > limit):
                    return None
                trial = row["preview"]["trials"][len(row["receipts"])]
                if (trial["bindings"]["channel"] != "synthetic" or row["preview"]["execution_authorized"]
                        or row["preview"]["live_checked"]):
                    raise ValueError("A scheduled row must remain a synthetic rehearsal.")
                attempt = uuid.uuid4().hex
                due = schedule["deadline"]
                db.execute("UPDATE trial_queue_v1 SET state='working',active=? WHERE id=?", (attempt, queue_id))
                _event(db,queue_id,"scheduled-rehearsal-admitted",{"attempt_id":attempt,"due_at":due})
            return _rehearse(queue_id,row["fingerprint"],trial,attempt,len(row["preview"]["trials"]),due)
    except wb.DeviceBusy:
        return None


def run_scheduler(authority, stop):
    # The caller holds the same OS-owner mechanism as the scenario runner.
    while not stop.wait(0.5):
        try:
            run_one_due(authority)
        except Exception:
            # Never fall into a retry loop after a failed side effect or a corrupt
            # plan. Leave the working attempt for explicit recovery; disarm the
            # rest on this owner handoff rather than guess progress.
            import traceback
            traceback.print_exc()
            disarm_foreign_schedules("")
            return
