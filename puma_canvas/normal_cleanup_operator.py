"""Explicit local operator cleanup review. Never called by browser or unattended jobs."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256

from puma_canvas.normal_lifecycle import routine_review_inputs, retire_routine_marker
from puma_canvas.normal_observation import collect_machine_readback, compare_cleanup_machine


def review_managed_cleanup(*, profile, registered, device_id, endpoint, hardware, reader,
                           confirm=None, clock=lambda:datetime.now(timezone.utc)):
    """Use private runner evidence and real selected-reader output; no JSON supplied by UI.

    confirm receives only generic status/a short challenge. It is absent in
    review-only mode. Exceptions or decline leave quarantine intact.
    """
    before,evidence,marker=routine_review_inputs(profile,serial=endpoint,hardware_sha256=device_id)
    adb_sha=before.get("adb_sha256")
    if (not isinstance(adb_sha,str) or len(adb_sha)!=64 or getattr(reader,"adb_sha256",None)!=adb_sha):
        raise ValueError("The metadata reader is not the exact retained ADB executable used for the initial observation.")
    ended=datetime.fromisoformat(evidence["observed_utc"])
    if not timedelta(0) <= clock()-ended <= timedelta(minutes=30):
        return {"status":"stale_exact_session","marker_changed":False,"reuse_authorized":False}
    def read():
        result=collect_machine_readback(registered=registered,did=device_id,serial=endpoint,
                                        hardware=hardware,reader=reader,now=clock())
        return result | {"adb_sha256":adb_sha}
    after=read()
    comparison=compare_cleanup_machine(before,after)
    if comparison["machine_readback_matches"] is not True:
        return {"status":"machine_state_changed","differences":comparison["differences"],
                "marker_changed":False,"reuse_authorized":False}
    if confirm is None:
        return {"status":"matches_review_needed","marker_changed":False,"reuse_authorized":False}
    challenge="CONFIRM CLEANUP " + sha256((marker+evidence["session_sha256"]).encode()).hexdigest()[:10].upper()
    if confirm(challenge) != challenge:
        return {"status":"review_declined","marker_changed":False,"reuse_authorized":False}
    if clock()-ended > timedelta(minutes=30) or clock()-datetime.fromisoformat(after["observed_utc"]) > timedelta(minutes=2):
        return {"status":"review_expired","marker_changed":False,"reuse_authorized":False}
    refreshed=read()
    if not compare_cleanup_machine(before,refreshed)["machine_readback_matches"]:
        return {"status":"machine_state_changed","marker_changed":False,"reuse_authorized":False}
    reviewed=clock()
    review={"attempt":evidence["attempt"],"hardware_sha256":device_id,"marker_sha256":marker,
            "session_sha256":evidence["session_sha256"],"reviewed_utc":reviewed.isoformat(),"confirm_normal_cleanup":True}
    return retire_routine_marker(profile,serial=endpoint,hardware_sha256=device_id,machine_before=before,
                                 read_machine_state=lambda:refreshed,operator_review=review,now=reviewed)
