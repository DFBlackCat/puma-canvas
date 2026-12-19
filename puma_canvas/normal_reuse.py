"""Prepare an authenticated cleanup reconciliation for review, not for dispatch.

No signature issuer or trust store is created by Canvas. The verifier is an
independently provisioned dependency, deliberately absent in production until
approved. No marker or authorization state is touched by this module.
"""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re


_FIELDS = {
    "schema", "attempt", "hardware_sha256", "epoch", "session_sha256", "marker_sha256",
    "before_sha256", "after_sha256", "execution_sha256", "observed_utc",
    "session_absent", "app_outcome_independently_observed", "protected_state_matches",
}
_DIGEST = re.compile(r"[a-f0-9]{64}")


def _hex(value):
    return isinstance(value,str) and bool(_DIGEST.fullmatch(value))


def _object(raw):
    def unique(pairs):
        result = {}
        for key, val in pairs:
            if key in result:
                raise ValueError("Duplicate review property.")
            result[key] = val
        return result
    if not isinstance(raw,bytes) or len(raw)>65536:
        raise ValueError("Invalid review record length.")
    item=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(item,dict):
        raise ValueError("Invalid review record.")
    return item


def _fresh(text, *, after, now, age=60):
    t = datetime.fromisoformat(text)
    return t.tzinfo is not None and timedelta(0) <= now-t <= timedelta(minutes=age) and t > after


def stage_authenticated_review(*, pending, prior, machine_comparison, observation_raw, observation_signature,
                               review_raw, review_signature, now, verifier=None):
    """Verify bound evidence using distinct approved observer and reviewer identities.

    prior is a separately retained execution anchor, not a claim supplied by
    the signed observation or reviewer. The verifier must validate a detached
    signature and report an independently trusted identity, including key SHA,
    specific role and local lab scope. There is no fallback when it is absent.
    """
    refused={"status":"insufficient_independent_proof","reuse_authorized":False,"marker_changed":False}
    if verifier is None:
        return refused|{"reason":"No independently provisioned observer/reviewer trust is available."}
    try:
        if pending.get("state")!="needs_independent_cleanup_review" or pending.get("quarantine_pending") is not True:
            raise ValueError("The exact pending marker is not intact.")
        att = _object(observation_raw)
        review = _object(review_raw)
        evidence_sha = sha256(observation_raw).hexdigest()
        expected = {"attempt":pending["admission"]["attempt"],"marker_sha256":pending["admission"]["marker_sha256"],
                    "hardware_sha256":pending["hardware_sha256"]}
        binds = ("hardware_sha256","marker_sha256","session_sha256","before_sha256","after_sha256","execution_sha256")
        if (set(att)!=_FIELDS or att["schema"]!="canvas.authenticated-cleanup-observation/1"
                or not all(_hex(att[key]) for key in binds)
                or any(att[key]!=value for key,value in expected.items())
                or any(att[k]!=prior.get(k) for k in ("attempt","hardware_sha256","session_sha256","epoch","before_sha256","execution_sha256"))
                or not att["epoch"]
                or not all(att[key] is True for key in ("session_absent","app_outcome_independently_observed","protected_state_matches"))):
            raise ValueError("Observation does not establish the exact prior attempt, handset, session and cleanup.")
        if (machine_comparison.get("machine_readback_matches") is not True
                or machine_comparison.get("before_sha256") != att["before_sha256"]
                or machine_comparison.get("after_sha256") != att["after_sha256"]):
            raise ValueError("Machine readbacks do not agree with the exact separately retained digest pair.")
        admitted=datetime.fromisoformat(pending["admission"]["admitted_utc"])
        completed=datetime.fromisoformat(prior["last_session_evidence_utc"])
        if not _fresh(att["observed_utc"],after=max(admitted,completed), now=now):
            raise ValueError("The observation must be fresh and after the last evidence of the same session.")
        if (set(review)!={"schema","observation_sha256","reviewed_utc","decision","hardware_sha256","marker_sha256"}
                or review["schema"]!="canvas.authenticated-cleanup-review/1"
                or review["decision"]!="approve_reconciliation_review"
                or review["observation_sha256"]!=evidence_sha
                or any(review[key]!=expected[key] for key in ("hardware_sha256","marker_sha256"))
                or not _fresh(review["reviewed_utc"],after=datetime.fromisoformat(att["observed_utc"]),now=now)):
            raise ValueError("The explicit reviewer decision does not match this observation and pending marker.")
        for signature in (observation_signature,review_signature):
            if not isinstance(signature,bytes) or not 1<=len(signature)<=8192:
                raise ValueError("Detached signatures are missing or invalid.")
        observer=verifier(observation_raw,observation_signature,role="cleanup_observer")
        reviewer=verifier(review_raw,review_signature,role="cleanup_reviewer")
        for data, role in ((observer,"cleanup_observer"),(reviewer,"cleanup_reviewer")):
            if (not isinstance(data,dict) or data.get("trusted") is not True or data.get("role")!=role
                    or not _hex(data.get("key_sha256")) or not data.get("principal") or data.get("scope")!=prior.get("lab_scope")
                    or not prior.get("lab_scope")):
                raise ValueError("The detached signature is not bound to an independently trusted local lab role.")
        if observer["key_sha256"]==reviewer["key_sha256"] or observer["principal"]==reviewer["principal"]:
            raise ValueError("The trusted reviewer must have a different principal and key from the observer.")
    except (AttributeError,KeyError,LookupError,OSError,TypeError,ValueError):
        return refused|{"reason":"Cleanup evidence or review is missing, stale, unauthenticated or does not match the exact prior session."}
    return refused|{"status":"authenticated_review_staged","observation_sha256":evidence_sha,
                    "review_sha256":sha256(review_raw).hexdigest(),"marker_sha256":expected["marker_sha256"],
                    "reason":"Evidence is bound for explicit reconciliation; no marker has been retired and no new run is authorized."}


def stage_retirement_record(*, db, hardware_sha256, endpoint, original_markers,
                            prior_execution_raw, prior_execution_sha256, machine_before_raw, machine_after_raw,
                            observation_raw, observation_signature, review_raw, review_signature, now, verifier=None):
    """Persist one immutable *staged* decision transaction, not a retirement.

    Original marker bytes and the exact owned execution anchor must be retained
    separately from signer payloads. Pending files remain untouched. A future
    consumer must atomically compare current marker bytes under both ownership
    locks, prove that the original owner has ended and validate independent
    cleanup before it can retire a marker. No consumer exists here.
    """
    from puma_canvas.normal_observation import compare_cleanup_machine
    insufficient={"status":"insufficient_independent_proof","marker_changed":False,"reuse_authorized":False}
    if verifier is None:
        return insufficient | {"reason":"Windows cleanup trust has not been independently provisioned."}
    try:
        if (not _hex(hardware_sha256) or not isinstance(endpoint,str) or not endpoint
                or not _hex(prior_execution_sha256) or sha256(prior_execution_raw).hexdigest()!=prior_execution_sha256):
            raise ValueError("The original exact execution anchor or handset identity is not available.")
        stable_key=sha256(("physical-asset:"+hardware_sha256).encode()).hexdigest()
        endpoint_key=sha256(endpoint.encode()).hexdigest()
        if stable_key==endpoint_key or set(original_markers)!={stable_key,endpoint_key}:
            raise ValueError("Both exact original marker records are required; alias reuse is not inferred.")
        stable_raw=original_markers[stable_key]
        stable=_object(stable_raw)
        transient=_object(original_markers[endpoint_key])
        if any(stable.get(k)!=transient.get(k) for k in ("attempt","time","stage")) or any(
                marker.get("device_sha256")!=key or marker.get("stage")!="host_admitted_runner"
                for marker,key in ((stable,stable_key),(transient,endpoint_key))):
            raise ValueError("The original marker pair does not agree.")
        prior=_object(prior_execution_raw)
        if (prior.get("schema")!="canvas.anchored-owned-session/1"
                or prior.get("hardware_sha256")!=hardware_sha256 or prior.get("endpoint_sha256")!=endpoint_key
                or prior.get("attempt")!=stable.get("attempt") or prior.get("execution_sha256") is not None
                or not _hex(prior.get("session_sha256")) or not prior.get("owner_checked_ended")
                or prior["owner_checked_ended"] is not True):
            raise ValueError("Exact retained original ownership and session are not established.")
        proof_before,proof_after=(_object(machine_before_raw),_object(machine_after_raw))
        comparison=compare_cleanup_machine(proof_before,proof_after)
        if any(item.get("hardware_sha256")!=hardware_sha256 or item.get("endpoint_sha256")!=endpoint_key
               or item.get("active_epoch_id")!=prior.get("epoch") for item in (proof_before,proof_after)):
            raise ValueError("Machine readings do not bind the original enrolled hardware.")
        comparison.update(before_sha256=sha256(machine_before_raw).hexdigest(),after_sha256=sha256(machine_after_raw).hexdigest())
        result=stage_authenticated_review(
            pending={"state":"needs_independent_cleanup_review","quarantine_pending":True,"hardware_sha256":hardware_sha256,
                     "admission":{"attempt":stable["attempt"],"admitted_utc":stable["time"],"marker_sha256":sha256(stable_raw).hexdigest()}},
            prior=prior | {"execution_sha256":prior_execution_sha256},machine_comparison=comparison,
            observation_raw=observation_raw,observation_signature=observation_signature,
            review_raw=review_raw,review_signature=review_signature,now=now,verifier=verifier)
    except (OSError,ValueError,AttributeError,KeyError,TypeError):
        return insufficient | {"reason":"Exact retained prior ownership, marker or machine evidence could not be joined."}
    if result["status"]!="authenticated_review_staged":
        return result

    # One transaction contains the exact prior marker pair and evidence digests;
    # no truncate/delete operation, and no mutable approval bit.
    facts={"schema":"canvas.staged-cleanup-reconciliation/1","hardware_sha256":hardware_sha256,
           "attempt":stable["attempt"],"session_sha256":prior["session_sha256"],
           "prior_execution_sha256":prior_execution_sha256,"observation_sha256":result["observation_sha256"],
           "review_sha256":result["review_sha256"],"marker_sha256":result["marker_sha256"],
           "endpoint_marker_sha256":sha256(original_markers[endpoint_key]).hexdigest(),
           "before_sha256":comparison["before_sha256"],"after_sha256":comparison["after_sha256"],
           "reuse_authorized":False}
    canonical=json.dumps(facts,sort_keys=True,separators=(",",":"))
    db.execute("SAVEPOINT canvas_staged_retirement")
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS canvas_staged_cleanup_reviews (
            marker_sha256 TEXT PRIMARY KEY, facts TEXT NOT NULL, staged_utc TEXT NOT NULL,
            stable_marker BLOB NOT NULL, endpoint_marker BLOB NOT NULL)""")
        row=db.execute("SELECT facts FROM canvas_staged_cleanup_reviews WHERE marker_sha256=?",
                       (facts["marker_sha256"],)).fetchone()
        if row and row[0]!=canonical:
            raise ValueError("A different signed review is already staged for this exact immutable marker.")
        if not row:
            db.execute("INSERT INTO canvas_staged_cleanup_reviews VALUES(?,?,?,?,?)",
                       (facts["marker_sha256"],canonical,now.isoformat(),stable_raw,original_markers[endpoint_key]))
        db.execute("RELEASE canvas_staged_retirement")
    except Exception:
        db.execute("ROLLBACK TO canvas_staged_retirement")
        db.execute("RELEASE canvas_staged_retirement")
        raise
    return result | {"audit_status":"already_staged" if row else "atomically_staged"}


def verify_routine_cleanup(*, prior, expected_hardware, expected_marker_sha256,
                           read_session_state, read_machine_state, operator_review, now):
    """Normal managed-bench control. Injected collectors; this function does not dispatch.

    Session reader must independently use the exact retained owned listener
    identity and transient session handle. A clean exit or a general server
    status is never a substitute for a response to that specific session.
    """
    refused={"status":"sticky_review_required","reuse_authorized":False,"marker_changed":False}
    try:
        if (not isinstance(prior,dict) or prior.get("driver_quit_returned") is not True
                or prior.get("interrupted") is not False or prior.get("owned_worker_ended") is not True
                or not _hex(expected_marker_sha256) or prior.get("marker_sha256") != expected_marker_sha256
                or not _hex(expected_hardware) or prior.get("hardware_sha256") != expected_hardware
                or not _hex(prior.get("session_sha256")) or not _hex(prior.get("listener_identity_sha256"))
                or not prior.get("attempt") or not prior.get("epoch") or not isinstance(prior.get("machine_before"),dict)):
            raise ValueError("There is no exact normally returned owned attempt for this pending marker.")
        ended=datetime.fromisoformat(prior["last_session_evidence_utc"])
        if not _fresh(operator_review["reviewed_utc"],after=ended,now=now,age=30) or any(
                operator_review.get(k)!=prior[k] for k in ("attempt","hardware_sha256","marker_sha256","session_sha256")
        ) or operator_review.get("confirm_normal_cleanup") is not True:
            raise ValueError("Explicit scoped operator review is required; it does not substitute for reads.")
        session=read_session_state()
        if (not isinstance(session,dict) or session.get("status")!="invalid_session_id"
                or session.get("source")!="exact_owned_webdriver_session_readback"
                or session.get("same_listener_verified") is not True
                or session.get("listener_identity_sha256")!=prior["listener_identity_sha256"]
                or session.get("session_sha256")!=prior["session_sha256"]
                or not _fresh(session["observed_utc"],after=ended,now=now,age=30)):
            raise ValueError("The exact owned existing WebDriver session was not independently shown absent.")
        after=read_machine_state()
        from puma_canvas.normal_observation import compare_cleanup_machine
        before=prior["machine_before"]
        if (not _fresh(after["observed_utc"],after=datetime.fromisoformat(session["observed_utc"]),now=now,age=30)
                or not _fresh(operator_review["reviewed_utc"],after=datetime.fromisoformat(after["observed_utc"]),now=now,age=30)
                or any(item.get("hardware_sha256")!=expected_hardware or item.get("active_epoch_id")!=prior["epoch"]
                       for item in (before,after)) or compare_cleanup_machine(before,after)["machine_readback_matches"] is not True):
            raise ValueError("Exact independent post-run state does not match the original preserved baseline.")
    except (KeyError,TypeError,ValueError,AttributeError,LookupError,OSError):
        return refused|{"reason":"A matching ordinary cleanup could not be established. Retain quarantine and review the run."}
    return refused|{"status":"routine_cleanup_evidence_reviewed",
                    "reason":"Exact session absence and independent machine state matched under explicit review. No marker was retired by this review."}
