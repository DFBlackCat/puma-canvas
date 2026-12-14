"""Authoritative observation scope and read-model projection."""
import hashlib
import json

INDEPENDENT_METHOD = "filesystem_check"
INDEPENDENT_OBSERVER = "artifact_verifier"


def attempt_for_run(attempts, declared_id=""):
    """Use the bound attempt, or a unique legacy attempt for an operator review."""
    if declared_id:
        return next((attempt for attempt in attempts if attempt["id"] == declared_id), None)
    return attempts[0] if len(attempts) == 1 else None


def result_subject(run, step_id):
    matches = [case for case in run.get("case_rows", ()) if case.get("id") == step_id]
    if len(matches) != 1:
        return ""
    case = {key: matches[0].get(key) for key in (
        "id", "status", "raw_status", "source", "source_ref", "expected_hash", "observed_hash",
    )}
    artifacts = sorted((str(artifact.get("name") or ""), str(artifact.get("sha256") or ""))
                       for artifact in run.get("artifacts", ()))
    body = json.dumps([case, artifacts], sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(body).hexdigest()


def current_observations(run, attempt_id, history, *, observer_kind=None):
    """Select the latest still-bound claims, in database append order."""
    if not attempt_id:
        return {}
    subjects = {case["id"]: result_subject(run, case["id"]) for case in run.get("case_rows", ())}
    current = {}
    for claim in history:
        if observer_kind is not None and claim.get("observer_kind") != observer_kind:
            continue
        case_id = claim["step_id"]
        subject = subjects.get(case_id)
        if claim["attempt_id"] == attempt_id and subject and claim["subject_sha256"] == subject:
            current[case_id] = claim
    return current


def independent(claim):
    return bool(
        claim and claim["verification_outcome"] == "confirmed"
        and claim["observer_kind"] == INDEPENDENT_OBSERVER
        and claim["observation_method"] == INDEPENDENT_METHOD
        and claim["artifact_id"] and claim["artifact_sha256"]
    )


def review_lanes(run, attempt_id, history):
    """Project operator decisions and corroboration without letting either supersede the other."""
    return (
        current_observations(run, attempt_id, history, observer_kind="operator_review"),
        current_observations(run, attempt_id, history, observer_kind=INDEPENDENT_OBSERVER),
    )


def summarize(run, current):
    outcomes = [
        current.get(case["id"], {}).get("verification_outcome", "not_checked")
        for case in run.get("case_rows", ())
    ]
    if "contradicted" in outcomes:
        state = "not_confirmed"
    elif "confirmed" in outcomes and all(value in {"confirmed", "not_applicable"} for value in outcomes):
        state = "confirmed"
    elif any(value != "not_checked" for value in outcomes):
        state = "inconclusive"
    else:
        state = "not_checked"
    reviewed = bool(outcomes) and all(value != "not_checked" for value in outcomes)
    observed = state == "confirmed" and all(
        claim["verification_outcome"] == "not_applicable" or independent(claim)
        for claim in current.values()
    )
    return state, ("reviewed" if reviewed else "pending"), observed


def history_for_run(db, run_id):
    return [dict(row) for row in db.execute(
        "SELECT * FROM step_verifications WHERE run_id = ? ORDER BY rowid", (run_id,),
    )]


def sync_attempt(db, run_id, run, attempt_id):
    current = current_observations(run, attempt_id, history_for_run(db, run_id))
    state, review, _ = summarize(run, current)
    db.execute(
        "UPDATE run_attempts SET observation_state = ?, review_state = ? WHERE id = ?",
        (state, review, attempt_id),
    )
    if review == "pending":
        db.execute(
            """UPDATE review_tasks SET status='pending', resolved_at='', resolved_by='', resolution_note=''
               WHERE run_id=? AND task_type='run_review' AND status='resolved'
                 AND resolution_note IN ('All steps verified', 'All result cases reviewed')""",
            (run_id,),
        )
    return review


def scoped_observation(db, run_id, attempt_id, step_id, expected_subject=""):
    if not (run_id and attempt_id and step_id):
        return "", None
    row = db.execute("SELECT body FROM runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        return "", None
    run = json.loads(row["body"])
    attempt = db.execute("SELECT id FROM run_attempts WHERE id = ? AND run_id = ?", (attempt_id, run_id)).fetchone()
    if attempt is None or run.get("attempt_id") != attempt_id:
        return "", None
    subject = result_subject(run, step_id)
    if not subject or (expected_subject and expected_subject != subject):
        return "", None
    return subject, current_observations(run, attempt_id, history_for_run(db, run_id)).get(step_id)
