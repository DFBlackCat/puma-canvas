"""Carry server approval to the owned child, not just to its scheduler.

Local coordination, not authentication against a local administrator. The existing
bench, owner, cancellation, quarantine, endpoint and cleanup checks still apply.
"""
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


def reviewed_run_evidence(saved, expanded, phones, fingerprint, digest, permissions, *, bench_profile=None):
    """Freeze the already-consumed operator authority, not a driver or observation claim."""
    from puma_canvas.normal_saved_plan import describe, require_match
    contract = require_match(digest, describe(saved, expanded, phones, fingerprint, bench_profile=bench_profile))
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
            "normal_bench_sha256", "normal_target_profile_sha256", "steps", "repeat", "exploratory_installation",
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
            if config.get("normal_bench_sha256"):
                try:
                    from puma_canvas.normal_bench import load_profile
                    bench_profile = load_profile(wb.DATA, project=wb.PROJECT)
                except PermissionError as error:
                    raise OwnedPlanChanged("The reviewed bench profile is missing or no longer current. No new activity is admitted.") from error
                if bench_profile.get("profile_sha256") != config.get("normal_bench_sha256"):
                    raise OwnedPlanChanged("The reviewed bench profile changed after approval. No new activity is admitted.")
            live = recheck_worker(proof["scenario"], proof["revision"], proof["digest"], bench_profile=bench_profile)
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
