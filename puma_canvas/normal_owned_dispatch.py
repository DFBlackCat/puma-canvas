"""Carry server approval to the owned child, not just to its scheduler.

Local coordination, not authentication against a local administrator. The existing
bench, owner, cancellation, quarantine, endpoint and cleanup checks still apply.
"""
import hashlib
import json
from datetime import datetime, timedelta, timezone
import sqlite3
from secrets import token_urlsafe
from puma_canvas.normal_saved_plan import OwnedPlanChanged, _sha, recheck_worker

SCHEMA = "canvas.owned-dispatch/1"
ERROR = "Cannot establish this saved plan and phone at the driver boundary. No new activity is admitted; review the saved plan."
_PHASES = {"executor", "child_start", "before_session", "session_opened", "before_navigation", "admit_action"}


def _utc_now():
    return datetime.now(timezone.utc)


def check_permission(record, *, now=None):
    """Validate the already checked local bench deadline, without refreshing or extending it."""
    if not isinstance(record, dict) or type(record.get("pledge_id")) is not int or record["pledge_id"] < 1:
        raise OwnedPlanChanged("This run has no exact operator pledge for the assigned test phone.")
    try:
        remaining = datetime.fromisoformat(record["expires_utc"]) - (now or _utc_now())
    except (KeyError, TypeError, ValueError) as error:
        raise OwnedPlanChanged("This run has no usable reviewed time limit. Review the setup again.") from error
    if not timedelta(0) < remaining <= timedelta(minutes=35):
        raise OwnedPlanChanged("The reviewed time window for this test phone is no longer current. No new activity will run.")


def direct_hardware_sha256(device_id, *, db=None):
    """Return SHA-256 of the confirmed hardware_serial/udid/ios_udid alias, or empty string if absent."""
    import workbench as wb
    if not device_id:
        return ""
    def _lookup(conn):
        rows = conn.execute(
            """SELECT alias_value FROM device_identifier_aliases
               WHERE device_id = ? AND alias_type IN ('hardware_serial', 'udid', 'ios_udid') AND confirmed = 1
               ORDER BY CASE alias_type WHEN 'hardware_serial' THEN 0 WHEN 'udid' THEN 1 ELSE 2 END,
                        last_seen DESC, rowid DESC""",
            (device_id,),
        ).fetchall()
        for row in rows:
            val = str(row["alias_value"]).strip() if row and row["alias_value"] else ""
            if val and val.casefold() not in wb.GENERIC_SERIALS:
                return val
        return ""
    try:
        if db is not None:
            hw = _lookup(db)
        else:
            with wb.transaction() as conn:
                hw = _lookup(conn)
    except (OSError, sqlite3.Error, ValueError, TypeError):
        return ""
    if not hw or hw.casefold() in wb.GENERIC_SERIALS:
        return ""
    return hashlib.sha256(hw.encode("utf-8")).hexdigest()


def _strict_bench_active(data_dir=None) -> bool:
    """Return True when a strict bench profile is pinned or loaded."""
    import os
    import workbench as wb
    if os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256"):
        return True
    try:
        from puma_canvas.normal_bench import load_profile
        return load_profile(data_dir or wb.DATA, project=wb.PROJECT) is not None
    except PermissionError:
        return False
    except Exception:
        return False


def _has_strict_bench_marker(data_dir, serial, hw_sha) -> bool:
    """Return True if any active .pending marker for this phone belongs to a strict bench run."""
    from puma_canvas.normal_lifecycle import _keys, _read_small, quarantine_root
    if not serial or not hw_sha:
        return False
    try:
        folder = quarantine_root(data_dir) / "normal-lifecycle"
        for key in _keys([serial, "physical-asset:" + hw_sha]):
            marker_path = folder / (key + ".pending")
            if not marker_path.exists():
                continue
            try:
                obj = json.loads(_read_small(marker_path, 8192))
            except (OSError, ValueError, TypeError):
                return True
            if not isinstance(obj, dict):
                return True
            if (obj.get("bench_profile_sha256")
                    or obj.get("normal_bench_sha256")
                    or obj.get("strict_bench") is True
                    or obj.get("direct_local_run") is not True):
                return True
    except (OSError, ValueError, PermissionError, TypeError):
        return True
    return False


def latest_direct_teardown_warning(data_dir, device_id, serial="", *, db=None):
    """Inspect latest direct-session-exit.jsonl record for a phone; warn ONLY on incomplete quit/absence."""
    from puma_canvas.normal_lifecycle import _read_direct_exit_records, quarantine_root
    hw_sha = direct_hardware_sha256(device_id, db=db)
    if not hw_sha:
        return None
    try:
        folder = quarantine_root(data_dir) / "normal-lifecycle"
        records = [
            rec for rec in _read_direct_exit_records(folder)
            if isinstance(rec, dict) and rec.get("hardware_sha256") == hw_sha
        ]
    except (OSError, ValueError, PermissionError, TypeError):
        return None
    if not records:
        return None
    latest = records[-1]
    quit_ok = latest.get("quit_returned")
    absent_ok = latest.get("session_absent_verified")
    if quit_ok is False or absent_ok is False:
        reasons = []
        if quit_ok is False:
            reasons.append("driver quit did not confirm return")
        if absent_ok is False:
            reasons.append("Appium session absence was not verified")
        return {
            "device_id": str(device_id or ""),
            "attempt": str(latest.get("attempt") or ""),
            "quit_returned": quit_ok,
            "session_absent_verified": absent_ok,
            "recorded_utc": str(latest.get("recorded_utc") or ""),
            "message": f"Previous Quick Run teardown note: {', '.join(reasons)}. You may continue, or check the phone if needed.",
        }
    return None


def direct_quarantine_status(data_dir, device_id, serial, *, db=None, scenario_run_id=None, owned_plan_digest=None,
                             active_child_attempt=None):
    """Quarantine check for a registered physical phone.

    Strict bench runs and strict-bench markers keep hard quarantine holds 100% intact.
    When NO strict bench profile is active, previous direct/Quick Run .pending markers
    no longer block runs; instead any incomplete teardown surfaces as a non-blocking warning.
    """
    from puma_canvas.normal_lifecycle import (
        direct_child_attempt_active,
        direct_step_ready_to_continue,
        review_status,
    )
    if not serial:
        return {"state": "missing_serial", "quarantine_pending": True, "reuse_authorized": False}
    hw_sha = direct_hardware_sha256(device_id, db=db)
    if not hw_sha:
        return {"state": "hardware_identity_missing", "quarantine_pending": True, "reuse_authorized": False}
    strict_active = _strict_bench_active(data_dir)
    strict_marker = _has_strict_bench_marker(data_dir, serial, hw_sha)
    try:
        status = review_status(data_dir, serial=serial, hardware_sha256=hw_sha)
        if not strict_active and not strict_marker:
            warning = latest_direct_teardown_warning(data_dir, device_id, serial, db=db)
            out = {
                **status,
                "quarantine_pending": False,
                "previous_marker_pending": bool(status.get("quarantine_pending")),
            }
            if warning:
                out["teardown_warning"] = warning
            return out
        if status.get("quarantine_pending") and scenario_run_id and owned_plan_digest:
            if (active_child_attempt and direct_child_attempt_active(
                    data_dir, serial=serial, hardware_sha256=hw_sha,
                    attempt=active_child_attempt, scenario_run_id=scenario_run_id,
                    owned_plan_digest=owned_plan_digest,
                )):
                return {**status, "state": "direct_active_attempt", "quarantine_pending": False}
            if direct_step_ready_to_continue(
                    data_dir, serial=serial, hardware_sha256=hw_sha,
                    scenario_run_id=scenario_run_id, owned_plan_digest=owned_plan_digest,
                ):
                return {**status, "state": "direct_same_run_ready", "quarantine_pending": False}
        return status
    except (ValueError, OSError, PermissionError, TypeError):
        if not strict_active and not strict_marker:
            return {
                "state": "previous_run_unverified_nonblocking",
                "quarantine_pending": False,
                "previous_marker_pending": True,
                "reuse_authorized": False,
            }
        return {"state": "conflicting_or_unreadable", "quarantine_pending": True, "reuse_authorized": False}


def reviewed_run_evidence(saved, expanded, phones, fingerprint, digest, permissions, *,
                          bench_profile=None, direct_local_run=False, selected_node_ids=None):
    """Freeze the already-consumed operator authority, not a driver or observation claim."""
    from puma_canvas.normal_saved_plan import describe, require_match
    contract = require_match(digest, describe(saved, expanded, phones, fingerprint, bench_profile=bench_profile, direct_local_run=direct_local_run))
    if selected_node_ids:
        import scenario_engine as eng
        active_ids = set(eng._expand_selected_node_ids(expanded, selected_node_ids))
        roles = {step["target"]["digest"] for step in contract["steps"] if step["id"] in active_ids}
    else:
        roles = {step["target"]["digest"] for step in contract["steps"]}
    if not isinstance(permissions, dict) or set(permissions) != roles:
        raise PermissionError("Confirm the exact test phones again before starting this run.")
    for permit in permissions.values():
        check_permission(permit)
    return {"owned_plan": contract, "owned_device_permissions": {
        role: dict(permit) for role, permit in permissions.items()}}


def _effect(cfg, serial):
    """Only after the existing compiler/bench seals its fixed, public primitive."""
    keys = ("id", "platform", "package", "version", "commit", "module", "class_name", "device_id", "appium",
            "normal_bench_sha256", "normal_target_profile_sha256", "direct_local_run", "steps", "repeat", "exploratory_installation",
            "recipient_scope", "session", "native_session_defaults", "bundle_path", "supervised_clock_scope",
            "integration_class", "workbench_dir", "research", "needs_journal", "exploratory_target_installation",
            "device_file_bindings")
    return _sha([serial, {key: cfg.get(key) for key in keys},
                 (cfg.get("policies") or {}).get("require_app_version"),
                 (cfg.get("provenance") or {}).get("node_id")])


def issue(db, *, run_id, scenario_id, revision, node_id, receipt_id, digest, config, serial):
    """Insert ONLY in the same server transaction as its unique real attempt."""
    if not db.in_transaction or (config.get("provenance") or {}).get("node_id") != node_id:
        raise OwnedPlanChanged(ERROR)
    db.execute("""CREATE TABLE IF NOT EXISTS canvas_owned_dispatch (
        receipt_id TEXT PRIMARY KEY, saved_digest TEXT NOT NULL, compiled_effect TEXT NOT NULL,
        activity_admitted_utc TEXT NOT NULL DEFAULT '')""")
    db.execute("""CREATE TABLE IF NOT EXISTS canvas_owned_session_claim (
        receipt_id TEXT PRIMARY KEY, claim_digest TEXT NOT NULL, session_digest TEXT NOT NULL DEFAULT '')""")
    db.execute("INSERT INTO canvas_owned_dispatch (receipt_id,saved_digest,compiled_effect) VALUES(?,?,?)",
               (receipt_id, digest, _effect(config, serial)))
    config["owned_plan_dispatch"] = {"schema": SCHEMA, "run": run_id, "scenario": scenario_id,
        "revision": revision, "node": node_id, "receipt": receipt_id, "digest": digest}


def check(config, serial, phase, *, step=None, claim="", session_id=""):
    """No missing/stale/consumed receipt or partial plan may admit a physical side effect.

    At the *last* gate, writers cannot save a different graph between the check and
    the one-time admission. An edit after this commit cannot undo an in-flight action.
    Never retry if the child dies between committing admission and receiving a reply.
    """
    import workbench as wb
    proof = config.get("owned_plan_dispatch")
    if (phase not in _PHASES or not isinstance(proof, dict) or proof.get("schema") != SCHEMA
            or type(proof.get("revision")) is not int or proof["revision"] < 1
            or not all(isinstance(proof.get(k), str) and proof[k] for k in ("run","scenario","node","receipt","digest"))
            or len(proof["digest"]) != 64 or len(config.get("steps") or []) != 1
            or not (wb.DATA / "workbench.sqlite3").is_file()):
        raise OwnedPlanChanged(ERROR)
    if phase == "admit_action" and (not isinstance(step, dict) or step != config["steps"][0]):
        raise OwnedPlanChanged(ERROR)
    needs_session = phase in {"session_opened","before_navigation","admit_action"}
    if needs_session and not (isinstance(claim, str) and claim and isinstance(session_id, str) and session_id):
        raise OwnedPlanChanged(ERROR)
    try:
        with wb.transaction() as db:
            if phase in {"before_session","session_opened","admit_action"}:
                db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                SELECT r.id,r.scenario_id,r.scenario_revision,r.state,r.ended_at,r.validation_json,
                       a.node_id,a.actor_device_id,a.execution_channel,a.finished_at,a.disposition,a.recovered_at,
                       a.output_key,
                       d.saved_digest,d.compiled_effect,d.activity_admitted_utc,c.claim_digest,c.session_digest
                  FROM canvas_owned_dispatch d
                  JOIN canvas_execution_receipts a ON a.receipt_id=d.receipt_id
                  JOIN scenario_runs r ON r.id=a.scenario_run_id
                  LEFT JOIN canvas_owned_session_claim c ON c.receipt_id=a.receipt_id
                 WHERE d.receipt_id=?""", (proof["receipt"],)).fetchone()
            if (not row or (row["id"], row["scenario_id"], row["scenario_revision"], row["node_id"])
                    != (proof["run"], proof["scenario"], proof["revision"], proof["node"])
                    or row["actor_device_id"] != config.get("device_id")
                    or row["state"] != "running" or row["execution_channel"] != "physical"
                    or any(row[k] for k in ("ended_at","finished_at","disposition","recovered_at","activity_admitted_utc"))
                    or row["saved_digest"] != proof["digest"] or row["compiled_effect"] != _effect(config, serial)):
                raise OwnedPlanChanged(ERROR)
            checked = json.loads(row["validation_json"])
            approved = checked.get("owned_plan") or {}
            required = (checked.get("owned_device_permissions") or {}).get(_sha(row["actor_device_id"]))
            now = _utc_now()
            check_permission(required, now=now)
            from puma_canvas.test_device_registry import require_current_pledge
            try:
                active = require_current_pledge(db, row["actor_device_id"], serial=serial, now=now)
            except (PermissionError, ValueError, LookupError) as error:
                raise OwnedPlanChanged("The exact test-phone pledge is no longer current. Review the phone again.") from error
            if active != required["pledge_id"]:
                raise OwnedPlanChanged("The test-phone pledge changed after approval. Review this run again.")
            bench_profile = None
            is_direct = config.get("direct_local_run") is True
            if is_direct and config.get("normal_bench_sha256"):
                raise OwnedPlanChanged("Direct local run cannot be combined with a supervised bench profile.")
            if config.get("normal_bench_sha256"):
                try:
                    from puma_canvas.normal_bench import load_profile
                    bench_profile = load_profile(wb.DATA, project=wb.PROJECT)
                except PermissionError as error:
                    raise OwnedPlanChanged("The reviewed bench profile is missing or no longer current. No new activity is admitted.") from error
                if bench_profile.get("profile_sha256") != config.get("normal_bench_sha256"):
                    raise OwnedPlanChanged("The reviewed bench profile changed after approval. No new activity is admitted.")
            elif is_direct:
                import os
                if wb.PREVIEW_ONLY:
                    raise OwnedPlanChanged("Direct local run is not available in Demo mode.")
                if (os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256")
                        or os.environ.get("PUMA_NORMAL_PROBE_USB")
                        or os.environ.get("PUMA_NORMAL_PROBE_WIFI")):
                    raise OwnedPlanChanged("Direct local run is unavailable under a discovery-only or bench-pinned launch.")
                active_child_attempt = (
                    row["output_key"]
                    if phase in {"child_start", "before_session", "session_opened", "before_navigation", "admit_action"}
                    else None
                )
                if direct_quarantine_status(
                    wb.DATA, row["actor_device_id"], serial, db=db,
                    scenario_run_id=proof["run"], owned_plan_digest=proof["digest"],
                    active_child_attempt=active_child_attempt,
                )["quarantine_pending"]:
                    raise OwnedPlanChanged("Check the previous run's cleanup status on this phone before starting another run.")
            else:
                raise OwnedPlanChanged(ERROR)
            live = recheck_worker(proof["scenario"], proof["revision"], proof["digest"],
                                  bench_profile=bench_profile, direct_local_run=is_direct)
            if (approved.get("digest") != proof["digest"] or live.get("blockers")
                    or not any(n["id"] == proof["node"] and n["target"]["digest"] == _sha(row["actor_device_id"])
                               for n in live["steps"])):
                raise OwnedPlanChanged(ERROR)
            if phase in {"executor","child_start","before_session"} and row["claim_digest"]:
                raise OwnedPlanChanged(ERROR)
            if phase == "before_session":
                # A second child cannot open another session for this admission. Do not clear on error.
                ticket = token_urlsafe(32)
                db.execute("INSERT INTO canvas_owned_session_claim (receipt_id,claim_digest) VALUES(?,?)",
                           (proof["receipt"], _sha(ticket)))
                return ticket
            if needs_session:
                if row["claim_digest"] != _sha(claim):
                    raise OwnedPlanChanged(ERROR)
                if phase == "session_opened":
                    changed = db.execute("""UPDATE canvas_owned_session_claim SET session_digest=?
                        WHERE receipt_id=? AND session_digest=''""",(_sha(session_id),proof["receipt"])).rowcount
                    if changed != 1: raise OwnedPlanChanged(ERROR)
                elif row["session_digest"] != _sha(session_id):
                    raise OwnedPlanChanged(ERROR)
            if phase == "admit_action":
                # Graph and pledge changes are serialized by the SQLite write reservation, time is not.
                # Record the very same clock reading that passed at the last admission boundary.
                admitted_at = _utc_now()
                check_permission(required, now=admitted_at)
                updated = db.execute("""UPDATE canvas_owned_dispatch SET activity_admitted_utc=?
                      WHERE receipt_id=? AND activity_admitted_utc=''""",(admitted_at.isoformat(),proof["receipt"])).rowcount
                if updated != 1:
                    raise OwnedPlanChanged(ERROR)
    except OwnedPlanChanged:
        raise
    except (OSError, sqlite3.Error, KeyError, TypeError, ValueError, LookupError) as error:
        raise OwnedPlanChanged(ERROR) from error
