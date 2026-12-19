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


# A phone check belongs to one admitted action and ONE phone role. It is an
# operator statement, not the runner's result or a filesystem verifier claim.
PHONE_KIND = "handset_observer"
PHONE_METHOD = "operator_screen_check"
PHONE_OUTCOMES = {"seen", "not_seen", "unclear"}


def _phone_subject(receipt, role, did, epoch):
    keys = ("receipt_id", "scenario_run_id", "node_id", "iteration", "repetition", "attempt",
            "configuration_sha256", "admitted_at", "execution_channel", "actor_device_id", "actor_epoch_id",
            "target_device_id", "target_epoch_id")
    raw = [*(receipt[key] for key in keys), role, did, epoch]
    return hashlib.sha256(json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def phone_checks(db, srun_id, receipts, channel):
    """Project immutable, independently scoped human statements; never probe a phone."""
    claims = {}
    damaged = {}
    for row in db.execute("""SELECT id, attempt_id,step_id,subject_sha256,verification_outcome,actor,
                    recorded_at,observed_note,correction_of,handset_context_json
                    FROM step_verifications WHERE run_id=? AND observer_kind=? ORDER BY rowid""",
                          (srun_id, PHONE_KIND)):
        try:
            ctx = json.loads(row["handset_context_json"])
            if (not isinstance(ctx, dict) or
                    set(ctx) != {"role","device_id","epoch_id","observed_at","reference","reason"} or
                    not all(isinstance(v,str) for v in ctx.values()) or ctx["role"] not in {"actor","target"} or
                    row["verification_outcome"] not in PHONE_OUTCOMES):
                raise ValueError("Unrecognised stored observation context")
        except (TypeError, ValueError):
            # No role can safely inherit an unreadable entry. Keep the origin record intact.
            damaged[row["attempt_id"]] = damaged.get(row["attempt_id"],0) + 1
            continue
        claims.setdefault((row["attempt_id"], ctx["role"]), []).append({
            "id":row["id"], "node_id":row["step_id"], "subject_sha256":row["subject_sha256"],
            "outcome":row["verification_outcome"], "observer":row["actor"], "recorded_at":row["recorded_at"],
            "what":row["observed_note"], "corrects":row["correction_of"], **ctx,
        })
    for rec in receipts:
        rid = rec["receipt_id"]
        rec["handset_checks"] = []
        for role in ("actor", "target"):
            did, epoch = rec[role+"_device_id"], rec[role+"_epoch_id"]
            if not did:
                continue
            subject = _phone_subject(rec,role,did,epoch)
            hist = claims.get((rid,role), [])
            scoped = bool(epoch and channel == rec["execution_channel"] == "physical")
            bound = scoped and rid not in damaged and all(c["device_id"] == did and c["epoch_id"] == epoch and
                         c["subject_sha256"] == subject and c["node_id"] == rec["node_id"] and
                         c["corrects"] == (hist[i-1]["id"] if i else "") for i,c in enumerate(hist))
            eligible = bool(bound and rec["disposition"])
            rec["handset_checks"].append({
                "role":role, "device_id":did, "epoch_id":epoch, "subject_sha256":subject,
                "can_record":eligible, "outcome":hist[-1]["outcome"] if hist and bound else "not_checked",
                "history_status":"bound" if bound else ("unbound" if hist or rid in damaged else "scope_unavailable"),
                "unreadable_entry_count":damaged.get(rid,0),
                "history":hist, "previous_id":hist[-1]["id"] if hist and bound else "",
            })


def append_phone_check(srun_id, body):
    """Append to the existing observation store, leaving execution and review flags untouched."""
    import re
    import uuid
    from datetime import datetime
    import workbench as wb
    from farm_domain import reject_secrets
    from puma_canvas.engine.run_history import _recorded_execution_channel
    from puma_canvas.engine.recovery import read_attempts
    if wb.PREVIEW_ONLY or not isinstance(body,dict):
        raise ValueError("Handset observations require a recorded Normal run.")
    fields = {"receipt_id","role","device_id","epoch_id","subject_sha256","previous_id","outcome",
              "observer","observed_at","what","reference","reason"}
    if set(body) != fields or any(not isinstance(v,str) or v != v.strip() or
                                  any(ord(ch)<32 or ord(ch)==127 for ch in v) for v in body.values()):
        raise ValueError("The phone observation is incomplete or has unexpected fields.")
    reject_secrets(body)
    if body["outcome"] not in PHONE_OUTCOMES or body["role"] not in {"actor","target"}:
        raise ValueError("Choose the phone you checked and what you saw.")
    if not 1 <= len(body["observer"]) <= 80 or not 1 <= len(body["what"]) <= 500 or len(body["reason"])>240:
        raise ValueError("Provide a short observer name and what you checked.")
    # A local notebook/frame label, deliberately not a path, URL, file upload or link.
    if body["reference"] and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._:#()\-]{0,95}", body["reference"]):
        raise ValueError("Use a short reference label, not a file path or URL.")
    when=body["observed_at"]
    if when:
        if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)",when):
            raise ValueError("Provide the observed time with its UTC offset or leave it unknown.")
        if not when.endswith("Z") and (int(when[-5:-3])>23 or int(when[-2:])>59):
            raise ValueError("Invalid time-zone offset.")
        if datetime.fromisoformat(when.replace("Z","+00:00")).utcoffset() is None:
            raise ValueError("An explicit clock offset is required.")
    role=body["role"]
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        parent=db.execute("SELECT fitness_json FROM scenario_runs WHERE id=?",(srun_id,)).fetchone()
        if not parent:
            raise LookupError("The recorded run was not found.")
        recs=[rec for rec in read_attempts(db,srun_id) if rec["receipt_id"]==body["receipt_id"]]
        if len(recs)!=1:
            raise ValueError("The selected attempt does not belong to this run.")
        rec=recs[0]
        phone_checks(db,srun_id,recs,_recorded_execution_channel(json.loads(parent[0])))
        check=next((item for item in rec["handset_checks"] if item["role"]==role),None)
        if not check or not check["can_record"] or any(check[k]!=body[k] for k in ("device_id","epoch_id","subject_sha256")):
            raise ValueError("The recorded phone, enrolment or attempt differs. Reopen that attempt.")
        if check["previous_id"]!=body["previous_id"] or (check["previous_id"] and not body["reason"]):
            raise ValueError("A correction needs the current entry and a reason. Reopen the observation.")
        ctx={k:body[k] for k in ("role","device_id","epoch_id","observed_at","reference","reason")}
        new_id="sv-"+uuid.uuid4().hex
        db.execute("""INSERT INTO step_verifications
           (id,run_id,step_id,attempt_id,subject_sha256,observer_kind,observation_method,verification_outcome,
           actor,observed_note,recorded_at,correction_of,handset_context_json)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",(new_id,srun_id,rec["node_id"],rec["receipt_id"],check["subject_sha256"],
            PHONE_KIND,PHONE_METHOD,body["outcome"],body["observer"],body["what"],wb.now(),check["previous_id"],
            json.dumps(ctx,ensure_ascii=False)))
    return {"id":new_id}
