"""Persistence, ADB discovery, and Windows PUMA execution adapter."""

import copy
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import action_catalog
import evidence
import migrations
import observations
from device_ownership import DeviceBusy, claim_scenario_owner, require_qualified_physical_transport

PROJECT = Path(__file__).resolve().parent
_REGISTER_REL = Path("docs") / "puma_app_capabilities.json"


def _resolve_research_root() -> Path:
    """Resolve the root containing docs/puma_app_capabilities.json in priority order."""
    env_raw = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env_raw:
        env_root = Path(env_raw).resolve()
        if (env_root / _REGISTER_REL).is_file():
            return env_root
    sibling_root = PROJECT.parent.resolve()
    if (sibling_root / _REGISTER_REL).is_file():
        return sibling_root
    if (PROJECT / _REGISTER_REL).is_file():
        return PROJECT.resolve()
    return Path(env_raw).resolve() if env_raw else sibling_root


RESEARCH = _resolve_research_root()
DATA = Path(os.environ.get("PUMA_WORKBENCH_DATA", PROJECT / "local-data")).resolve()
FIREFOX = RESEARCH / "firefox-upstream-candidate"
def _resolve_python() -> Path:
    """Resolve the runner Python executable without collapsing venv symlinks."""
    exe_rel = Path("Scripts/python.exe") if os.name == "nt" else Path("bin/python")
    env_raw = os.environ.get("PUMA_PYTHON", "").strip()
    if env_raw:
        env_py = Path(env_raw).expanduser()
        if env_py.is_file():
            return env_py
    for candidate in (
        RESEARCH / "puma" / ".venv" / exe_rel,
        PROJECT / ".venv" / exe_rel,
    ):
        if candidate.is_file():
            return candidate
    return Path(sys.executable)


PYTHON = _resolve_python()
APPIUM = "http://127.0.0.1:4723"
PREVIEW_ONLY = False  # Set once by server.main before accepting any requests.
CANVAS_BUILD = (PROJECT / "VERSION").read_text(encoding="utf-8").strip()
if not re.fullmatch(r"\d+\.\d+\.\d+(?:-(?:beta|rc)\.\d+)?", CANVAS_BUILD):
    raise ValueError("This standalone qualification build needs an explicit release version.")
CANVAS_RELEASE_STAGE = (
    "public_beta" if "-beta." in CANVAS_BUILD
    else ("preliminary_v1_candidate" if "-rc." in CANVAS_BUILD else "offline_v1")
)
CANVAS_SOURCE_COMMIT = ""
try:
    _receipt = json.loads((PROJECT.parent / "install-evidence.json").read_text(encoding="utf-8-sig"))
    if (_receipt.get("canvas_version") == CANVAS_BUILD
            and re.fullmatch(r"[a-f0-9]{40}",str(_receipt.get("source_git_commit") or ""))):
        CANVAS_SOURCE_COMMIT = _receipt["source_git_commit"]
except (OSError, ValueError, AttributeError):
    pass
PIN = "160.0.1"
DEMO_COMMIT = "c6d515e"
CASES = {
    "visit": ("Visit a fixture URL", "Visible URL exactly matches the synthetic destination."),
    "search_fixture": ("Search a local fixture", "The fixture echoes the expected synthetic search text."),
    "bookmark": ("Save a bookmark", "Firefox lists the synthetic bookmark."),
    "tabs": ("Switch and reopen tabs", "The selected and reopened tabs display the expected fixture URLs."),
    "private": ("Use a private tab", "Firefox opens the synthetic URL in private browsing."),
    "download": ("Download and hash a PDF", "The public Downloads file SHA-256 matches the fixture."),
    "history": ("Inspect browsing history", "Firefox shows the synthetic browsing entries."),
    "settings": ("Map browser settings", "The expected settings screens are reached and captured."),
    "collection": ("Save a collection", "The named synthetic collection appears on Firefox Home."),
    "recovery": ("Recover browser state", "The active browser recovers from the tested interruptions."),
    "panel_recovery": ("Recover from browser panels", "The runner returns from transient Firefox panels."),
}
CASE_LABELS = {key: name for key, (name, _) in CASES.items()}
SCHEMA = migrations.LEGACY_SCHEMA

GENERIC_SERIALS = {"", "unknown", "0123456789abcdef", "0000000000000000", "emulator", "none", "null"}
_ACTIVE_PROCS: dict[str, subprocess.Popen] = {}
_PROC_LOCK = threading.Lock()


class ConflictError(ValueError):
    """Raised when an optimistic concurrency check detects a newer server version."""

    def __init__(self, message: str, current: object = None):
        super().__init__(message)
        self.current = current


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def setup() -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    with transaction() as db:
        db.execute("PRAGMA journal_mode = WAL")
        migrations.apply_migrations(db)
        import session_recorder
        session_recorder.ensure_schema(db)
        import journal_store
        journal_store.ensure_schema(db)
        from puma_canvas import library_service
        library_service.ensure_schema(db)
        from puma_canvas.engine.recovery import ensure_schema
        ensure_schema(db)
        from puma_canvas.engine.continuation import ensure_schema as ensure_tickets
        ensure_tickets(db)
        crashed = db.execute("SELECT id, pid FROM jobs WHERE state IN ('RUNNING', 'CANCEL_REQUESTED')").fetchall()
        for job in crashed:
            if not process_exists(job["pid"]):
                ts = now()
                msg = "Workbench closed during the run. Import its output to recover results."
                db.execute("UPDATE jobs SET state = 'INTERRUPTED', ended = ?, detail = ? WHERE id = ?",
                           (ts, msg, job["id"]))
                db.execute("UPDATE run_attempts SET execution_state = 'interrupted', ended_at = ?, summary = ? WHERE job_id = ?",
                           (ts, msg, job["id"]))
    session_recorder.recover_pending_journals()
    try:
        import journal_store
        journal_store.sync_from_existing_history()
    except Exception:
        pass
    recover_scenario_owners()


def recover_scenario_owners() -> None:
    """Reconcile persisted runs whose registered ownership lock is gone."""
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(
            "SELECT id,state,fitness_json FROM scenario_runs WHERE state IN ('running','cancelling','awaiting_intervention')",
        ).fetchall()
        for row in rows:
            fit = json.loads(row["fitness_json"] or "{}")
            if fit.get("owner_protocol") != 1 and row["state"] != "awaiting_intervention":
                continue
            try:
                with claim_scenario_owner(DATA, row["id"]):
                    if row["state"] == "awaiting_intervention":
                        from puma_canvas.engine.intervention import expire_orphaned_interventions
                        expire_orphaned_interventions(db, row["id"])
                    else:
                        ts = now()
                        from puma_canvas.engine.recovery import recover_lost
                        recover_lost(db, row["id"], recovered_at=ts)
                        summary = "Execution owner was lost. Reconcile any dispatched actions before repeating them."
                        fit.update(verification_status="needs_review", recovery_state="interrupted")
                        db.execute(
                            """UPDATE scenario_runs SET state='completed_with_review',ended_at=?,summary=?,fitness_json=?
                               WHERE id=?""", (ts, summary, json.dumps(fit), row["id"]),
                        )
                        db.execute(
                            """UPDATE scenario_node_runs SET state=CASE WHEN state='running' THEN 'inconclusive' ELSE 'skipped' END,
                               ended_at=?, outcome=? WHERE scenario_run_id=? AND state IN ('running','pending')""",
                            (ts, summary, row["id"]),
                        )
            except DeviceBusy:
                continue

        # Also catch any orphaned pending intervention whose parent run already left awaiting_intervention,
        # strictly gated by claim_scenario_owner() so another live listener is never disturbed.
        has_int_tbl = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='scenario_run_interventions'"
        ).fetchone()
        if has_int_tbl:
            visited_runs = {str(r["id"]) for r in rows}
            extra_pending = db.execute(
                "SELECT DISTINCT scenario_run_id FROM scenario_run_interventions WHERE status='pending'"
            ).fetchall()
            for p_row in extra_pending:
                sid = str(p_row["scenario_run_id"])
                if sid in visited_runs:
                    continue
                try:
                    with claim_scenario_owner(DATA, sid):
                        from puma_canvas.engine.intervention import expire_orphaned_interventions
                        expire_orphaned_interventions(db, sid)
                except DeviceBusy:
                    continue

        interrupted_steps = db.execute(
            """SELECT id,status,current_step_index,step_plan_json FROM scenario_tests
               WHERE status IN ('in_progress', 'cancelling')""",
        ).fetchall()
        for step in interrupted_steps:
            run_id = f"srun-{step['id']}"
            try:
                with claim_scenario_owner(DATA, run_id):
                    ts = now()
                    summary = "Step owner was lost. The last activity may have occurred. Reconcile before starting again."
                    from puma_canvas.engine.recovery import recover_lost
                    count = recover_lost(db, run_id, recovered_at=ts)
                    row = db.execute("SELECT fitness_json FROM scenario_runs WHERE id=?", (run_id,)).fetchone()
                    fit = json.loads(row["fitness_json"] or "{}") if row else {}
                    fit.update(verification_status="needs_review", recovery_state="interrupted")
                    # Historical stepped runs can lack an admission timestamp/receipt.
                    # Mark only the saved cursor as unknown, never fabricate a new receipt or time.
                    if count:
                        db.execute(
                            """UPDATE scenario_node_runs SET state='inconclusive',outcome=?
                               WHERE scenario_run_id=? AND state='running'""",
                            (summary, run_id),
                        )
                    else:
                        plan = json.loads(step["step_plan_json"] or "[]")
                        idx = step["current_step_index"]
                        if type(idx) is int and 0 <= idx < len(plan):
                            node = plan[idx]
                            node_id = node.get("node_id")
                            if node_id:
                                history = fit.get("attempt_history") or []
                                if not any(item.get("node_id") == node_id for item in history):
                                    history.append({"node_id": node_id, "iteration": 1, "sequence": idx + 1,
                                                    "action_iteration": 1, "attempt": 1, "state": "inconclusive",
                                                    "attempted": None, "outcome_status": "outcome_unknown",
                                                    "stage": "owner_lost", "termination_reason": "owner_lost",
                                                    "started_at": "", "ended_at": "", "run_id": ""})
                                fit["attempt_history"] = history
                                db.execute(
                                    """INSERT INTO scenario_node_runs(scenario_run_id,node_id,device_id,attempt,state,outcome)
                                       VALUES(?,?,?,1,'inconclusive',?)
                                       ON CONFLICT(scenario_run_id,node_id) DO UPDATE SET state='inconclusive',outcome=excluded.outcome
                                       WHERE scenario_node_runs.state IN ('pending','running')""",
                                    (run_id, node_id, node.get("device_id") or "", summary),
                                )
                    db.execute("UPDATE scenario_tests SET status='needs_review', ended_at=? WHERE id=?", (ts, step["id"]))
                    db.execute(
                        "UPDATE scenario_runs SET state='completed_with_review', ended_at=?, summary=?, fitness_json=? WHERE id=?",
                        (ts, summary, json.dumps(fit), run_id),
                    )
            except DeviceBusy:
                continue


@contextmanager
def transaction():
    db = sqlite3.connect(DATA / "workbench.sqlite3", timeout=15, isolation_level="IMMEDIATE")
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def row_data(row, key: str):
    return json.loads(row[key])


def _save_run(run: dict, *, job_id: str = "", execution_state: str | None = None,
              external_import: bool = False) -> str:
    import farm_domain

    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        run_id = uuid.uuid5(uuid.NAMESPACE_URL, os.path.normcase(run["source"])).hex
        run.pop("attempt_id", None)
        previous = db.execute("SELECT id, source, body FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not previous:
            previous = db.execute("SELECT id, source, body FROM runs WHERE source = ?", (run["source"],)).fetchone()
            if previous:
                run_id = str(previous["id"])
        source_to_store = str(previous["source"]) if previous else run["source"]
        run["record_origin"] = "external_import" if external_import else "canvas_run"
        if previous:
            old = row_data(previous, "body")
            if external_import or old.get("record_origin") == "external_import":
                raise ValueError("This source location is already recorded. Keep its original and import a separate copy if needed.")
            for key in ("model", "app_build", "serial", "commit", "device_id", "device_label"):
                run[key] = run.get(key) or old.get(key, "")
            for key in ("epoch_id", "template_id", "template_revision", "attempt_id"):
                if run.get(key) or old.get(key):
                    run[key] = run.get(key) or old.get(key)
        ts = now()
        farm_domain.index_run_records(db, run_id, run, ts, job_id=job_id, execution_state=execution_state)
        if previous:
            db.execute(
                "UPDATE runs SET source = ?, body = ? WHERE id = ?",
                (source_to_store, json.dumps(run, ensure_ascii=False), run_id),
            )
        else:
            db.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?) ON CONFLICT(source) DO UPDATE SET body = excluded.body",
                (run_id, source_to_store, ts, json.dumps(run, ensure_ascii=False)),
            )
        if run["attempt_id"]:
            observations.sync_attempt(db, run_id, run, run["attempt_id"])
    return run_id


def import_runs(source: Path, app_id: str = "") -> dict:
    if app_id and not evidence.safe_id(app_id):
        raise ValueError("Enter an app ID such as firefox or files_by_google.")
    results = {"runs": [], "issues": []}
    for path in evidence.discover(source):
        try:
            record = evidence.normalize(path, app_id)
            if not record["case_rows"] and not record["events"]:
                raise ValueError("No recognized scenario results or events were found.")
            results["runs"].append(_save_run(record, external_import=True))
            results["issues"].extend(record["warnings"])
        except (OSError, ValueError, TypeError, AttributeError) as err:
            results["issues"].append(f"{path.name}: {err}")
    return results


def import_history() -> dict:
    outcome = {"runs": [], "issues": []}
    for app_id in evidence.APPS:
        folder = RESEARCH / "exploration" / app_id
        if folder.is_dir():
            result = import_runs(folder, app_id)
            for key in outcome:
                outcome[key].extend(result[key])
    return outcome


def is_simulated_run(record: dict) -> bool:
    """An offline fixture can be inspected, not attested as a handset observation."""
    metadata = record.get("metadata") or {}
    return bool(PREVIEW_ONLY or metadata.get("is_synthetic_simulation")
                or metadata.get("execution_channel") == "synthetic"
                or record.get("is_synthetic_simulation") or record.get("execution_channel") == "synthetic")


def record_origin(record: dict, attempt: dict | None = None) -> str:
    """Derive trusted provenance only from a Canvas ingestion/dispatch record."""
    origin = record.get("record_origin")
    if origin in {"canvas_run", "external_import"}:
        return origin
    # An old result file can claim any device or configuration. Only a job
    # assigned by this Canvas profile supplies legacy dispatch provenance.
    if (attempt or {}).get("job_id") or record.get("is_synthetic_simulation") is True:
        return "canvas_run"
    return "historical_unclassified"


def _run_head(row, *, full: bool, assets: dict | None = None, links: dict | None = None,
              attempts: dict | None = None, verifications: dict | None = None):
    record = row_data(row, "body")
    case_rows = record.pop("case_rows")
    events = record.pop("events")
    artifacts = record.pop("artifacts")
    counts = {key: sum(case["status"] == key for case in case_rows)
              for key in ("PASS", "FAIL", "BLOCKED", "SKIPPED", "INCONCLUSIVE", "UNKNOWN", "RUNNING", "PENDING")}
    serial = record.pop("serial", "")
    attempt = observations.attempt_for_run((attempts or {}).get(row["id"], []), record.get("attempt_id", ""))
    origin = record_origin(record, attempt)
    asset_id = str(record.get("device_id") or "") if origin == "canvas_run" else ""
    if assets is not None:
        known, by_serial = assets["ids"], assets["serials"]
        asset_id = ((record.get("device_id") or (links or {}).get(row["id"]) or by_serial.get(serial, ""))
                    if origin == "canvas_run" else (links or {}).get(row["id"], ""))
        asset = known.get(asset_id)
        if asset:
            record["asset"] = {"id": asset_id, "label": asset,
                               "basis": ("Run assignment" if origin == "canvas_run" and record.get("device_id") else
                                         "Operator link" if row["id"] in (links or {}) else "Recorded ADB serial")}
    syn_ids = (assets or {}).get("synthetic_ids", set())
    meta_dict = record.get("metadata") if isinstance(record.get("metadata"), dict) else {}
    is_syn = bool(
        record.get("is_synthetic_simulation")
        or str(record.get("execution_channel") or "").lower() == "synthetic"
        or meta_dict.get("is_synthetic_simulation")
        or str(meta_dict.get("execution_channel") or "").lower() == "synthetic"
        or (asset_id and asset_id in syn_ids)
    )
    record["record_origin"] = origin
    record["is_synthetic_simulation"] = is_syn
    record["execution_channel"] = (
        "synthetic" if is_syn else "physical"
    ) if origin == "canvas_run" else "unknown"
    if origin != "canvas_run":
        record["declared_execution_channel"] = record.get("declared_execution_channel") or ""
    history = (verifications or {}).get(row["id"], [])
    snapshot = {"case_rows": case_rows, "artifacts": artifacts}
    attempt_id = attempt["id"] if attempt else ""
    current = observations.current_observations(snapshot, attempt_id, history)
    operator_reviews, corroboration = observations.review_lanes(snapshot, attempt_id, history)
    if origin != "canvas_run" or is_syn:
        # Keep the raw history available in detail without projecting it as a
        # local or independent observation of these bytes.
        current, operator_reviews, corroboration = {}, {}, {}
    observation_state, review_state, independently_observed = observations.summarize(
        {"case_rows": case_rows}, current,
    )
    record["operator_review_available"] = bool(
        origin == "canvas_run" and attempt and record.get("attempt_id") == attempt["id"]
        and not is_simulated_run(record)
    )
    if attempt:
        record["attempt_id"] = attempt["id"]
        record["attempt"] = attempt | {"observation_state": observation_state, "review_state": review_state}
        record["execution_state"] = attempt.get("execution_state", "completed")
    else:
        record["execution_state"] = "completed"
    if origin != "canvas_run":
        record["execution_state"] = "reported"
    record.update(observation_state=observation_state, review_state=review_state,
                  independently_observed=independently_observed,
                  operator_review_state=(
                      "reviewed" if case_rows and all(case["id"] in operator_reviews for case in case_rows)
                      else "awaiting_review" if record["operator_review_available"] and case_rows else "unavailable"
                  ))
    record.update(id=row["id"], imported=row["imported"], counts=counts,
                  cases=len(case_rows), event_count=len(events), artifact_count=len(artifacts))
    if full:
        for case in case_rows:
            if attempt:
                case["verification_subject_sha256"] = observations.result_subject(snapshot, case["id"])
            case["operator_review"] = operator_reviews.get(case["id"])
            independent_claim = corroboration.get(case["id"])
            case["independent_corroboration"] = (
                independent_claim | {"corroborated": observations.independent(independent_claim)}
                if independent_claim else None
            )
            if claim := current.get(case["id"]):
                case["verification"] = claim | {"independently_observed": observations.independent(claim)}
        record.update(case_rows=case_rows, events=events, artifacts=artifacts, verification_history=history)
    return record


def _asset_links(db) -> tuple[dict, dict]:
    devices_rows = list(db.execute("SELECT id, serial, alias, details FROM devices"))
    syn_ids = set()
    for row in devices_rows:
        try:
            det = json.loads(row["details"] or "{}") if row["details"] else {}
        except (ValueError, TypeError):
            det = {}
        if (
            det.get("is_synthetic")
            or str(det.get("device_origin") or "").lower() == "synthetic"
            or det.get("transport") == "Simulated fixture"
            or str(row["serial"] or "").strip().upper().startswith("SYNTH")
        ):
            syn_ids.add(row["id"])
    assets = {"ids": {row["id"]: row["alias"] for row in devices_rows},
              "serials": {row["serial"]: row["id"] for row in devices_rows if row["serial"]},
              "synthetic_ids": syn_ids}
    return assets, dict(db.execute("SELECT run_id, device_id FROM run_asset_links"))


def _attempts_map(db) -> dict[str, list[dict]]:
    rows = db.execute("SELECT * FROM run_attempts WHERE run_id != '' ORDER BY attempt_number DESC").fetchall()
    result: dict[str, list[dict]] = {}
    for row in rows:
        rid = row["run_id"]
        item = dict(row)
        item["resolved_bindings"] = json.loads(item.pop("resolved_bindings_json", "{}") or "{}")
        item["device_snapshot"] = json.loads(item.pop("device_snapshot_json", "{}") or "{}")
        result.setdefault(rid, []).append(item)
    return result


def _verifications_map(db, run_id: str | None = None) -> dict[str, list[dict]]:
    query = "SELECT * FROM step_verifications" + (" WHERE run_id = ?" if run_id else "") + " ORDER BY rowid"
    rows = db.execute(query, (run_id,) if run_id else ()).fetchall()
    result: dict[str, list[dict]] = {}
    for row in rows:
        result.setdefault(row["run_id"], []).append(dict(row))
    return result


def link_run_asset(run_id: str, device_id: str, reason: str = "", epoch_id: str = "") -> None:
    with transaction() as db:
        row = db.execute("SELECT body FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise ValueError("Run not found.")
        body = row_data(row, "body")
        if body.get("device_id"):
            raise ValueError("This run already has a recorded device assignment.")
        if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
            raise ValueError("Device asset not found.")
        ts = now()
        ep = epoch_id or migrations.ensure_device_epoch(db, device_id)
        db.execute("""INSERT INTO run_asset_links VALUES (?, ?, ?)
                     ON CONFLICT(run_id) DO UPDATE SET device_id=excluded.device_id, linked_at=excluded.linked_at""",
                   (run_id, device_id, ts))
        db.execute("UPDATE run_attempts SET device_id = ?, epoch_id = ? WHERE run_id = ?", (device_id, ep, run_id))
        db.execute("UPDATE evidence_artifacts SET device_id = ?, epoch_id = ? WHERE run_id = ?", (device_id, ep, run_id))
        db.execute(
            """INSERT INTO activity_events
               (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                source, actor, activity_type, run_id, summary, details_json)
               VALUES (?, ?, ?, ?, '+00:00', ?, 'manual', 'practitioner', 'other', ?, ?, ?)""",
            (f"ev-{uuid.uuid4().hex[:12]}", device_id, ep, body.get("started") or ts, ts, run_id,
             f"Linked historical run {body.get('app_name', '')} ({body.get('run_label', run_id[:8])})",
             json.dumps({"reason": reason or "Practitioner historical asset link"})),
        )


def runs() -> list[dict]:
    with transaction() as db:
        assets, links = _asset_links(db)
        attempts = _attempts_map(db)
        verifications = _verifications_map(db)
        all_runs = [_run_head(row, full=False, assets=assets, links=links, attempts=attempts, verifications=verifications)
                    for row in db.execute("SELECT * FROM runs")]
    return sorted(all_runs, key=lambda run: (run["started"], run["imported"], run["id"]), reverse=True)


def get_run(run_id: str) -> dict:
    with transaction() as db:
        row = db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            raise LookupError("Run not found.")
        assets, links = _asset_links(db)
        attempts = _attempts_map(db)
        verifications = _verifications_map(db, run_id)
        ev_rows = [dict(r) for r in db.execute("SELECT * FROM evidence_artifacts WHERE run_id = ?", (run_id,))]
    record = _run_head(row, full=True, assets=assets, links=links, attempts=attempts, verifications=verifications)
    evidence.populate_observations(record)
    by_name = {item["filename"]: item for item in ev_rows}
    for art in record.get("artifacts", []):
        matched = by_name.get(art["name"])
        if matched:
            art["artifact_id"] = matched["id"]
            art["integrity_status"] = matched["integrity_status"]
            art["last_checked_at"] = matched["last_checked_at"]
    return record


def all_run_details() -> list[dict]:
    with transaction() as db:
        assets, links = _asset_links(db)
        attempts = _attempts_map(db)
        verifications = _verifications_map(db)
        result = [_run_head(row, full=True, assets=assets, links=links, attempts=attempts, verifications=verifications)
                  for row in db.execute("SELECT * FROM runs")]
    return sorted(result, key=lambda run: (run["started"], run["imported"], run["id"]), reverse=True)


def catalog() -> list[dict]:
    source = action_catalog.resolve_capability_register(RESEARCH)
    rows = json.loads(source.read_text(encoding="utf-8-sig")).get("applications", []) if source.is_file() else []
    available = action_catalog.definitions(RESEARCH)
    result = []
    for row in rows:
        definition = available.get(row["id"])
        if not definition:
            continue
        pins = row.get("version_comparison") or {}
        verification = row.get("historical_physical_verification") or {}
        result.append({
            "id": row["id"], "name": row["name"], "package": row.get("android_package"),
            "branch": row.get("local_branch"), "status": row.get("support_status", []),
            "pins": list(dict.fromkeys(pin for support in pins.values() for pin in support.get("declared_pins", []))),
            "audited_version": (row.get("device_installation") or {}).get("version"),
            "tested_version": verification.get("tested_app_version"), "tested_build": verification.get("tested_build"),
            "scope": verification.get("scope"), "limits": row.get("known_prerequisites_or_blockers", []),
            "builder_version": definition["version"], "action_count": len(definition["actions"]),
        })
    return sorted(result, key=lambda row: row["name"].casefold())


def validate_steps(steps: object) -> list[str]:
    if not isinstance(steps, list) or not steps or len(steps) > len(CASES):
        raise ValueError("Select at least one Firefox scenario.")
    if any(not isinstance(step, str) or step not in CASES for step in steps) or len(set(steps)) != len(steps):
        raise ValueError("Each scenario must be supported and appear once.")
    return steps


def _template(row) -> dict:
    result = dict(row)
    content = row_data(row, "steps")
    if isinstance(content, list):
        result.update(steps=content, kind="fixture", app_id="firefox")
    else:
        result.update(content, kind="actions")
    return result


def templates() -> list[dict]:
    with transaction() as db:
        return [_template(row) for row in db.execute("""
            SELECT * FROM templates t
            WHERE revision = (SELECT max(revision) FROM templates WHERE id = t.id)
            ORDER BY saved DESC
        """)]


def save_template(body: dict) -> dict:
    name = str(body.get("name", "")).strip()
    if not name or len(name) > 90:
        raise ValueError("Enter a template name of 1–90 characters.")
    kind = body.get("kind", "fixture")
    if kind == "fixture":
        content = validate_steps(body.get("steps"))
    elif kind == "actions":
        app_id = body.get("app_id")
        definition = action_catalog.definitions(RESEARCH).get(app_id) if isinstance(app_id, str) else None
        if not definition:
            raise ValueError("Select a supported PUMA application.")
        session = action_catalog.validate_session(definition, body.get("session_inputs", {}), allow_vars=True)
        content = {"app_id": app_id, "steps": action_catalog.validate_steps(definition, body.get("steps"), allow_vars=True),
                   "runner": {key: value for key, value in definition.items() if key not in {"actions", "session_fields"}},
                   **session}
    else:
        raise ValueError("Unknown template type.")
    template_id = body.get("id") or uuid.uuid4().hex
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        current = db.execute("SELECT max(revision) FROM templates WHERE id = ?", (template_id,)).fetchone()[0]
        if body.get("id") and current is None:
            raise ValueError("Template not found.")
        if current is not None and body.get("revision") != current:
            latest_row = db.execute("SELECT * FROM templates WHERE id = ? AND revision = ?", (template_id, current)).fetchone()
            raise ConflictError("This template has a newer revision. Compare and reopen before saving.",
                                _template(latest_row) if latest_row else None)
        revision = (current or 0) + 1
        db.execute("INSERT INTO templates VALUES (?, ?, ?, ?, ?)",
                   (template_id, revision, name, now(), json.dumps(content, ensure_ascii=False)))
        return _template(db.execute("SELECT * FROM templates WHERE id = ? AND revision = ?",
                                    (template_id, revision)).fetchone())


def get_template(template_id: str, revision: int) -> dict:
    with transaction() as db:
        row = db.execute("SELECT * FROM templates WHERE id = ? AND revision = ?",
                         (template_id, revision)).fetchone()
    if not row:
        raise ValueError("Template revision not found.")
    return _template(row)


def list_workflow_presets(platform: str | None = None) -> list[dict]:
    """Return deep copies of built-in, inspectable multi-step workflow presets.

    Built-in presets are composed of ordinary visible Canvas action nodes.
    Listing them is strictly read-only and never alters or overwrites
    user-saved scenarios, templates, or blueprints.
    """
    from puma_canvas.parity.presets import list_parity_presets

    return list_parity_presets(platform=platform)


def get_workflow_preset(preset_id: str) -> dict | None:
    """Return a deep copy of one built-in inspectable workflow preset, or None."""
    from puma_canvas.parity.presets import get_parity_preset

    return get_parity_preset(preset_id)


def _adb(*arguments: str, timeout: int = 15) -> str:
    adb = shutil.which("adb")
    if not adb:
        raise ValueError("ADB was not found on PATH.")
    process = subprocess.run([adb, *arguments], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=timeout)
    if process.returncode:
        raise ValueError("ADB could not query the selected device. Check its connection and authorization.")
    return process.stdout.strip()


_ORIG_ADB = _adb
_DISCOVER_LOCK = threading.Lock()
_DISCOVER_GEN = 0
_DISCOVER_INFLIGHT: dict[str, dict] = {}
_DISCOVER_CACHE: dict[str, tuple[float, list[dict]]] = {}
_DISCOVER_CACHE_TTL_SECONDS = 2.5
_MAX_DISCOVER_CACHE = 64
_LAST_DISCOVERY_STATUS: dict[str, dict] = {}


def _cap_discovery_status_locked(cache_key: str) -> None:
    while cache_key not in _LAST_DISCOVERY_STATUS and len(_LAST_DISCOVERY_STATUS) >= _MAX_DISCOVER_CACHE:
        _LAST_DISCOVERY_STATUS.pop(next(iter(_LAST_DISCOVERY_STATUS)))


def last_discovery_status() -> dict:
    """Return the latest per-transport discovery probe status for the active DATA dir."""
    cache_key = str(DATA.resolve())
    with _DISCOVER_LOCK:
        return copy.deepcopy(_LAST_DISCOVERY_STATUS.get(cache_key, {}))

FAST_BUNDLE_SHELL_CMD = (
    "echo __PUMA_SEC_PROPS__; getprop; "
    "echo __PUMA_SEC_MEM__; cat /proc/meminfo; "
    "echo __PUMA_SEC_DF__; df -k /data; "
    "echo __PUMA_SEC_WM__; wm size; "
    "echo __PUMA_SEC_BATT__; dumpsys battery; "
    "echo __PUMA_SEC_DATE__; date +%s; "
    "echo __PUMA_END__"
)

_FAST_BUNDLE_SPLIT_RE = re.compile(r"(?m)^[ \t]*(__PUMA_SEC_[A-Z]+__|__PUMA_END__)[ \t]*\r?$")
_PKG_BATCH_SHELL_CMD = (
    "echo __PUMA_PKG_INST__; pm list packages --user current --show-versioncode; "
    "echo __PUMA_PKG_3P__; pm list packages -3 --user current; "
    "echo __PUMA_PKG_DUMP__; dumpsys package packages; "
    "echo __PUMA_PKG_END__"
)
_PKG_BATCH_SPLIT_RE = re.compile(r"(?m)^[ \t]*(__PUMA_PKG_(?:INST|3P|DUMP|END)__)[ \t]*\r?$")


def _parse_battery_text(text: str) -> dict:
    level: int | None = None
    ac = usb = wireless = False
    status_code = ""
    for line in (text or "").splitlines():
        s = line.strip()
        if ":" not in s:
            continue
        key, val = (part.strip() for part in s.split(":", 1))
        key_low = key.lower()
        if key_low == "level":
            try:
                parsed = int(val)
                if 0 <= parsed <= 100:
                    level = parsed
            except ValueError:
                pass
        elif key_low == "ac powered":
            ac = val.lower() == "true"
        elif key_low == "usb powered":
            usb = val.lower() == "true"
        elif key_low == "wireless powered":
            wireless = val.lower() == "true"
        elif key_low == "status":
            status_code = val
    if ac or usb or wireless or status_code in {"2", "5"}:
        charging: bool | None = True
    elif status_code in {"3", "4"}:
        charging = False
    else:
        charging = None
    return {"battery_pct": level, "charging": charging}


def _parse_df_text(text: str) -> dict:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if len(lines) < 2:
        return {"storage_free_mb": None, "storage_total_gb": None}
    header = lines[0].lower()
    row = lines[-1].split()
    if len(row) < 4:
        return {"storage_free_mb": None, "storage_total_gb": None}
    is_kb = "1k-blocks" in header or "1024-blocks" in header
    free_digits = re.sub(r"[^0-9]", "", row[3])
    total_digits = re.sub(r"[^0-9]", "", row[1])
    free_mb: int | None = None
    total_gb: float | None = None
    if free_digits:
        divisor = 1024 if is_kb else 1
        free_mb = max(0, int(free_digits) // divisor)
    if total_digits:
        total_val = int(total_digits)
        total_gb = round(total_val / (1024.0 * 1024.0), 2) if is_kb else round(total_val / 1024.0, 2)
    return {"storage_free_mb": free_mb, "storage_total_gb": total_gb}


def _parse_fast_bundle(raw_output: str, *, serial: str = "", host_epoch: float | None = None) -> dict | None:
    """Parse a delimited single-shell fast device telemetry bundle."""
    text = str(raw_output or "")
    if "__PUMA_SEC_" not in text:
        return None
    parts = _FAST_BUNDLE_SPLIT_RE.split(text)
    sections: dict[str, str] = {}
    for marker, body in zip(parts[1::2], parts[2::2]):
        if marker == "__PUMA_END__":
            break
        sections[marker] = body

    if not sections:
        return None

    props_text = sections.get("__PUMA_SEC_PROPS__", "")
    fields = dict(re.findall(r"(?m)^\[([^\]]+)\]: \[([^\r\n]*)\]$", props_text))
    generic_serials = {str(s).casefold() for s in GENERIC_SERIALS}

    props: dict[str, str] = {}
    if fields:
        props = {
            "hardware": fields.get("ro.serialno") or fields.get("ro.boot.serialno") or serial,
            "model": fields.get("ro.product.model", "Android device"),
            "manufacturer": fields.get("ro.product.manufacturer", ""),
            "security_patch": fields.get("ro.build.version.security_patch", ""),
            "android": fields.get("ro.build.version.release", ""),
            "api": fields.get("ro.build.version.sdk", ""),
            "android_build": fields.get("ro.build.id", ""),
            "locale": fields.get("persist.sys.locale", ""),
            "timezone": fields.get("persist.sys.timezone", ""),
        }

    hw_profile: dict = {}
    raw_serialno = str(fields.get("ro.serialno") or "").strip()
    if raw_serialno and raw_serialno.casefold() not in generic_serials:
        hw_profile["hardware_serial"] = raw_serialno[:120]
    raw_abi = str(fields.get("ro.product.cpu.abi") or "").strip()
    if raw_abi:
        hw_profile["architecture"] = raw_abi[:200]
    raw_disp = str(fields.get("ro.build.display.id") or "").strip()
    if raw_disp:
        hw_profile["os_build"] = raw_disp[:200]
    raw_patch = str(fields.get("ro.build.version.security_patch") or "").strip()
    if raw_patch:
        hw_profile["security_patch"] = raw_patch[:200]
    raw_boot = str(fields.get("ro.boot.verifiedbootstate") or "").strip()
    if raw_boot:
        hw_profile["bootloader_state"] = raw_boot[:200]
    raw_sims = str(fields.get("gsm.sim.operator.alpha") or "").strip()
    if raw_sims:
        sims = [s.strip() for s in raw_sims.split(",")]
        if len(sims) >= 1 and sims[0]:
            hw_profile["carrier"] = sims[0][:120]
        if len(sims) >= 2 and sims[1]:
            hw_profile["carrier_2"] = sims[1][:120]

    mem_text = sections.get("__PUMA_SEC_MEM__", "")
    mem_match = re.search(r"(?im)^MemTotal:\s*(\d+)\s*kB\b", mem_text)
    if mem_match:
        kb = int(mem_match.group(1))
        if kb > 0:
            hw_profile["ram_gb"] = round(kb / (1024.0 * 1024.0), 2)

    df_stats = _parse_df_text(sections.get("__PUMA_SEC_DF__", ""))
    if df_stats["storage_free_mb"] is not None:
        hw_profile["storage_free_mb"] = df_stats["storage_free_mb"]
    if df_stats["storage_total_gb"] is not None:
        hw_profile["storage_total_gb"] = df_stats["storage_total_gb"]

    wm_text = sections.get("__PUMA_SEC_WM__", "")
    wm_match = re.search(r"(\d{3,5}x\d{3,5})", wm_text)
    resolution = wm_match.group(1) if wm_match else ""

    battery = _parse_battery_text(sections.get("__PUMA_SEC_BATT__", ""))

    build_fingerprint = str(
        fields.get("ro.build.fingerprint") or fields.get("ro.system.build.fingerprint") or ""
    ).strip()[:240]

    clock: dict = {}
    date_text = sections.get("__PUMA_SEC_DATE__", "")
    date_match = re.search(r"(\d{9,12})", date_text)
    if date_match and host_epoch is not None:
        dev_epoch = int(date_match.group(1))
        clock = {
            "clock_observed_utc": now(),
            "clock_offset_ms": int(round((dev_epoch - host_epoch) * 1000.0)),
            "clock_source": "adb",
            "device_time_utc": datetime.fromtimestamp(dev_epoch, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "host_time_utc": datetime.fromtimestamp(host_epoch, tz=timezone.utc).isoformat(timespec="milliseconds"),
        }
    tz_val = str(fields.get("persist.sys.timezone") or "").strip()
    if tz_val:
        clock["timezone"] = tz_val

    return {
        "props": props,
        "hardware_profile": hw_profile,
        "battery": battery,
        "storage_free_mb": df_stats["storage_free_mb"],
        "storage_total_gb": df_stats["storage_total_gb"],
        "resolution": resolution,
        "build_fingerprint": build_fingerprint,
        "clock": clock,
    }


def probe_device_fast_bundle(serial: str, *, timeout: int = 10) -> dict | None:
    """Run one batched ``adb shell`` call for props, RAM, storage, screen size, battery, and clock."""
    if not serial:
        return None
    try:
        t_before = time.time()
        output = _adb("-s", serial, "shell", FAST_BUNDLE_SHELL_CMD, timeout=timeout)
        t_after = time.time()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None
    host_epoch = (t_before + t_after) / 2.0
    return _parse_fast_bundle(output, serial=serial, host_epoch=host_epoch)


def _probe_device_clock(serial: str, existing_tz: str = "") -> dict:
    """Read Android device epoch clock and timezone via bounded ADB commands."""
    import time as _time
    out: dict = {}
    tz_val = str(existing_tz or "").strip()
    try:
        t_before = _time.time()
        raw_epoch = _adb("-s", serial, "shell", "date", "+%s", timeout=5)
        t_after = _time.time()
        host_epoch = (t_before + t_after) / 2.0
        m = re.search(r"(\d{9,12})", raw_epoch)
        if m:
            dev_epoch = int(m.group(1))
            out["clock_observed_utc"] = now()
            out["clock_offset_ms"] = int(round((dev_epoch - host_epoch) * 1000.0))
            out["clock_source"] = "adb"
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    if not tz_val:
        try:
            tz_val = str(_adb("-s", serial, "shell", "getprop", "persist.sys.timezone", timeout=5) or "").strip()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            tz_val = ""
    if tz_val:
        out["timezone"] = tz_val
    return out


_MANUAL_CLOCK_KEYS = (
    "manual_timezone",
    "manual_clock_iso",
    "manual_clock_offset_ms",
    "manual_clock_set_at",
)


def set_device_clock(device_id: str, payload: dict) -> dict:
    """Persist or clear a practitioner's manual clock/timezone override on a device."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    did = str(device_id or "").strip()
    if not did:
        raise ValueError("Device ID is required.")
    if not isinstance(payload, dict):
        raise ValueError("Clock override payload must be a JSON object.")
    clear_flag = payload.get("clear") is True
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT id, alias, details FROM devices WHERE id = ?", (did,)).fetchone()
        if not row:
            raise LookupError(f"Device '{did}' not found.")
        det = row_data(row, "details")
        if clear_flag:
            for key in _MANUAL_CLOCK_KEYS:
                det.pop(key, None)
        else:
            raw_tz = payload.get("timezone")
            raw_custom = payload.get("custom_time_iso")
            tz_str = str(raw_tz or "").strip()
            custom_str = str(raw_custom or "").strip()
            if not tz_str and not custom_str:
                raise ValueError("Provide a timezone, a custom_time_iso timestamp, or set clear: true.")
            tz_obj = None
            from puma_canvas import timezones as canvas_tz
            if tz_str:
                if not canvas_tz.is_valid_timezone(tz_str):
                    raise ValueError(f"Invalid IANA timezone: {tz_str!r}.")
                tz_obj = canvas_tz._resolve_zoneinfo(tz_str)
                det["manual_timezone"] = tz_str
            if custom_str:
                candidate = custom_str[:-1] + "+00:00" if custom_str.endswith(("Z", "z")) else custom_str
                try:
                    parsed = datetime.fromisoformat(candidate)
                except ValueError as err:
                    raise ValueError(f"Invalid ISO-8601 custom_time_iso: {custom_str!r}.") from err
                if parsed.tzinfo is None:
                    fallback_tz = tz_obj
                    if fallback_tz is None:
                        existing_tz = str(det.get("manual_timezone") or det.get("timezone") or "").strip()
                        if existing_tz and canvas_tz.is_valid_timezone(existing_tz):
                            fallback_tz = canvas_tz._resolve_zoneinfo(existing_tz)
                    if fallback_tz is not None:
                        parsed = parsed.replace(tzinfo=fallback_tz)
                        parsed_utc = parsed.astimezone(timezone.utc)
                    else:
                        use_tz = tz_str or str(det.get("manual_timezone") or det.get("timezone") or "UTC").strip()
                        _, _, off_min = canvas_tz.convert_utc_datetime(parsed.replace(tzinfo=timezone.utc), use_tz)
                        parsed_utc = parsed.replace(tzinfo=timezone.utc) - timedelta(minutes=off_min)
                else:
                    parsed_utc = parsed.astimezone(timezone.utc)
                now_utc = datetime.now(timezone.utc)
                det["manual_clock_iso"] = parsed_utc.isoformat(timespec="milliseconds")
                det["manual_clock_offset_ms"] = int(round((parsed_utc - now_utc).total_seconds() * 1000.0))
            det["manual_clock_set_at"] = now()
        db.execute("UPDATE devices SET details = ? WHERE id = ?", (json.dumps(det), did))
    has_manual = any(det.get(k) not in (None, "") for k in _MANUAL_CLOCK_KEYS)
    return {
        "ok": True,
        "device_id": did,
        "clock_source": "manual" if has_manual else ("adb" if det.get("clock_source") == "adb" else ""),
        "timezone": det.get("timezone", ""),
        "clock_observed_utc": det.get("clock_observed_utc", ""),
        "clock_offset_ms": det.get("clock_offset_ms"),
        "manual_timezone": det.get("manual_timezone", ""),
        "manual_clock_iso": det.get("manual_clock_iso", ""),
        "manual_clock_offset_ms": det.get("manual_clock_offset_ms"),
        "manual_clock_set_at": det.get("manual_clock_set_at", ""),
    }


def _properties(serial: str) -> dict:
    properties = _adb("-s", serial, "shell", "getprop")
    fields = dict(re.findall(r"(?m)^\[([^\]]+)\]: \[([^\r\n]*)\]$", properties))
    return {
        "hardware": fields.get("ro.serialno") or fields.get("ro.boot.serialno") or serial,
        "model": fields.get("ro.product.model", "Android device"),
        "manufacturer": fields.get("ro.product.manufacturer", ""),
        "security_patch": fields.get("ro.build.version.security_patch", ""),
        "android": fields.get("ro.build.version.release", ""),
        "api": fields.get("ro.build.version.sdk", ""),
        "android_build": fields.get("ro.build.id", ""),
        "locale": fields.get("persist.sys.locale", ""),
        "timezone": fields.get("persist.sys.timezone", ""),
    }


def _package_version(description: str) -> dict:
    version = re.search(r"(?m)^\s*versionName=([^\r\n]+)", description)
    build = re.search(r"(?m)^\s*versionCode=(\d+)", description)
    label_m = re.search(r"(?m)^\s*nonLocalizedLabel=([^\r\n]+)", description)
    name = version.group(1).strip() if version else ""
    raw_label = label_m.group(1).strip() if label_m else ""
    if raw_label in {"", "null", "None"}:
        raw_label = ""
    return {
        "app_version": "" if name == "null" else name,
        "app_build": build.group(1) if build else "",
        "observed_label": raw_label,
    }


def _installed(serial: str, package: str = "org.mozilla.firefox") -> dict:
    return _package_version(_adb("-s", serial, "shell", "dumpsys", "package", package))


PACKAGE_LIST_ROW = re.compile(r"(?m)^package:([A-Za-z0-9_.]+)(?:[ \t]+versionCode:(\d+))?[ \t]*$")

_ICON_REGISTRY_LOCK = threading.Lock()
_ICON_REGISTRY_CACHE: dict[str, str] | None = None

_WELL_KNOWN_APP_NAMES: dict[str, str] = {
    "com.booking": "Booking.com",
    "com.discord": "Discord",
    "com.duckduckgo.mobile.android": "DuckDuckGo",
    "com.abrigoni.knowndatalogger": "Known Data Logger",
    "com.android.settings": "Android Settings",
    "com.whatsapp": "WhatsApp",
    "com.whatsapp.w4b": "WhatsApp Business",
    "org.telegram.messenger": "Telegram",
    "org.telegram.messenger.web": "Telegram Web",
    "ch.swisscows.messenger.teleguardapp": "TeleGuard",
    "com.google.android.apps.maps": "Google Maps",
    "com.android.chrome": "Google Chrome",
    "com.android.vending": "Google Play Store",
    "com.google.android.gm": "Gmail",
    "com.google.android.youtube": "YouTube",
    "com.google.android.apps.youtube.music": "YouTube Music",
    "com.spotify.music": "Spotify",
    "org.mozilla.firefox": "Firefox",
    "com.opera.browser": "Opera",
    "com.Slack": "Slack",
    "org.thoughtcrime.securesms": "Signal",
    "com.instagram.android": "Instagram",
    "com.zhiliaoapp.musically": "TikTok",
    "com.ss.android.ugc.trill": "TikTok",
    "com.facebook.katana": "Facebook",
    "com.facebook.orca": "Messenger",
    "com.snapchat.android": "Snapchat",
    "com.twitter.android": "X (Twitter)",
    "com.microsoft.teams": "Microsoft Teams",
    "com.microsoft.office.outlook": "Microsoft Outlook",
    "com.google.android.apps.photos": "Google Photos",
    "com.google.android.apps.docs": "Google Drive",
    "com.google.android.apps.nbu.files": "Files by Google",
    "com.google.android.GoogleCamera": "Google Camera",
    "com.google.android.calendar": "Google Calendar",
    "com.google.android.contacts": "Google Contacts",
    "com.google.android.dialer": "Phone",
    "com.google.android.apps.messaging": "Google Messages",
    "com.google.android.keep": "Google Keep",
    "net.sourceforge.opencamera": "Open Camera",
    "com.uber": "Uber",
    "com.ubercab": "Uber",
    "com.airbnb.android": "Airbnb",
    "com.netflix.mediaclient": "Netflix",
    "com.amazon.mShop.android.shopping": "Amazon Shopping",
    "com.reddit.frontpage": "Reddit",
    "us.zoom.videomeetings": "Zoom",
}

_PKG_STRIP_PREFIXES = {"com", "org", "net", "io", "app", "me", "uk", "nl", "de", "fr", "co", "android", "mobile"}
_PKG_STRIP_SUFFIXES = {"android", "mobile", "app", "client"}


def _icon_registry_names() -> dict[str, str]:
    global _ICON_REGISTRY_CACHE
    with _ICON_REGISTRY_LOCK:
        if _ICON_REGISTRY_CACHE is not None:
            return dict(_ICON_REGISTRY_CACHE)
    mapping: dict[str, str] = {}
    reg_path = PROJECT / "ui" / "assets" / "app-icons" / "registry.json"
    try:
        raw = json.loads(reg_path.read_text(encoding="utf-8"))
        for pkg, info in (raw.get("packages") or {}).items():
            if isinstance(info, dict) and info.get("name"):
                mapping[str(pkg)] = str(info["name"]).strip()
    except (OSError, ValueError, TypeError):
        pass
    with _ICON_REGISTRY_LOCK:
        _ICON_REGISTRY_CACHE = dict(mapping)
    return dict(mapping)


def _humanize_package_name(package: str) -> str:
    pkg = str(package or "").strip()
    if not pkg:
        return ""
    if "." not in pkg and "_" not in pkg:
        return pkg[:1].upper() + pkg[1:]
    parts = [p for p in pkg.split(".") if p]
    while len(parts) > 1 and parts[0].casefold() in _PKG_STRIP_PREFIXES:
        parts.pop(0)
    while len(parts) > 1 and parts[-1].casefold() in _PKG_STRIP_SUFFIXES:
        parts.pop()
    raw_token = " ".join(parts) if parts else pkg
    # Split camelCase and underscore tokens into readable words
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", raw_token).replace("_", " ").replace("-", " ")
    words = [w for w in spaced.split() if w]
    if not words:
        return pkg
    if len(words) == 1 and len(words[0]) <= 3 and words[0].isupper():
        return words[0]
    return " ".join(w if (w.isupper() and len(w) <= 3) else (w[:1].upper() + w[1:]) for w in words)


def resolve_friendly_app_name(
    package: str,
    *,
    tracked_name: str = "",
    catalog_name: str = "",
    reg_name: str = "",
    observed_label: str = "",
) -> str:
    """Resolve a human-readable application name without discarding its package identifier."""
    pkg = str(package or "").strip()
    for candidate in (catalog_name, tracked_name, reg_name):
        c = str(candidate or "").strip()
        if c and c != pkg:
            return c
    obs = str(observed_label or "").strip()
    if obs and obs != pkg and "." not in obs:
        return obs
    if pkg in _WELL_KNOWN_APP_NAMES:
        return _WELL_KNOWN_APP_NAMES[pkg]
    reg_names = _icon_registry_names()
    if pkg in reg_names and reg_names[pkg] != pkg:
        return reg_names[pkg]
    if obs and obs != pkg:
        return obs
    return _humanize_package_name(pkg) or pkg


def _package_inventory(installed: str, downloaded: str | None, dump: str, tracked: dict[str, str]) -> list[dict]:
    installed_builds = dict(PACKAGE_LIST_ROW.findall(installed))
    if not installed_builds:
        raise ValueError("Android did not return an installed package list.")
    third_party = {key for key, _ in PACKAGE_LIST_ROW.findall(downloaded or "")}
    active_dump = re.split(r"(?m)^[ \t]*Hidden system packages:[ \t]*$", dump or "", maxsplit=1)[0]
    sections = re.split(r"(?m)^[ \t]+Package \[([A-Za-z0-9_.\-]+)\][^\r\n]*", active_dump)
    versions = {}
    for package, description in zip(sections[1::2], sections[2::2]):
        if package not in installed_builds:
            continue
        version = _package_version(description)
        installed_build = installed_builds[package]
        if not installed_build or installed_build == version["app_build"]:
            if package not in versions or not versions[package]["app_version"]:
                for fields_pair, pattern in (
                    (("installed_at", "first_install_at"), "firstInstallTime"),
                    (("updated_at", "last_update_at"), "lastUpdateTime"),
                ):
                    found = re.search(rf"(?m)^[ \t]*{pattern}=(\d{{4}}-\d{{2}}-\d{{2}} \d{{2}}:\d{{2}}:\d{{2}})", description)
                    if found and found.group(1)[:4] != "1970":
                        stamp = found.group(1)
                        for fkey in fields_pair:
                            version[fkey] = stamp
                versions[package] = version
    return sorted(({
        "package": package,
        "name": resolve_friendly_app_name(
            package,
            tracked_name=tracked.get(package, ""),
            observed_label=versions.get(package, {}).get("observed_label", ""),
        ),
        "app_version": versions.get(package, {}).get("app_version", ""),
        "app_build": build or versions.get(package, {}).get("app_build", ""),
        "kind": ("" if downloaded is None else "Downloaded" if package in third_party else "System"),
        **{key: val for key, val in versions.get(package, {}).items() if key.endswith("_at")},
    } for package, build in installed_builds.items()), key=lambda app: (app["name"].casefold(), app["package"]))


def _device_packages(serial: str, tracked: dict[str, str]) -> list[dict]:
    prefix = ("-s", serial, "shell")
    try:
        batched = _adb(*prefix, _PKG_BATCH_SHELL_CMD, timeout=30)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        batched = ""
    if "__PUMA_PKG_INST__" in batched and "__PUMA_PKG_DUMP__" in batched:
        parts = _PKG_BATCH_SPLIT_RE.split(batched)
        sections: dict[str, str] = {}
        for marker, body in zip(parts[1::2], parts[2::2]):
            if marker == "__PUMA_PKG_END__":
                break
            sections[marker] = body
        installed = sections.get("__PUMA_PKG_INST__", "")
        if PACKAGE_LIST_ROW.search(installed):
            downloaded = sections["__PUMA_PKG_3P__"] if "__PUMA_PKG_3P__" in sections else None
            dump = sections.get("__PUMA_PKG_DUMP__", "")
            return _package_inventory(installed, downloaded, dump, tracked)
    installed = _adb(*prefix, "pm", "list", "packages", "--user", "current", "--show-versioncode")
    if not PACKAGE_LIST_ROW.search(installed):
        raise ValueError("Android did not return an installed package list.")
    try:
        downloaded = _adb(*prefix, "pm", "list", "packages", "-3", "--user", "current")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        downloaded = None
    try:
        dump = _adb(*prefix, "dumpsys", "package", "packages", timeout=30)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        dump = ""
    return _package_inventory(installed, downloaded, dump, tracked)


def connected() -> list[tuple[str, str]]:
    devices_list = []
    for line in _adb("devices", "-l").splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] != "List" and not parts[0].startswith("*"):
            devices_list.append(tuple(parts[:2]))
    return devices_list


def fingerprint(hardware: str) -> str:
    return hashlib.sha256(hardware.encode()).hexdigest()


def _version_changes(packages: list[dict], previous: list[dict]) -> list[dict]:
    prior = {app["package"]: app for app in previous}
    for app in packages:
        before = prior.get(app["package"])
        if not before:
            continue
        fields = ("app_version", "app_build")
        if any(before.get(key) and app.get(key) and before[key] != app[key] for key in fields):
            app["change"] = {"previous_version": before.get("app_version", ""), "previous_build": before.get("app_build", ""),
                             "observed_at": now()}
        elif before.get("change"):
            app["change"] = before["change"]
    return packages


def discover_reviewed_usb(serial: str) -> list[dict]:
    """Narrow selected-USB Moto probe; only Settings and Chrome version metadata."""
    import farm_domain
    usb = os.environ.get("PUMA_NORMAL_PROBE_USB", "")
    wifi = os.environ.get("PUMA_NORMAL_PROBE_WIFI", "")
    wifi_hw = os.environ.get("PUMA_NORMAL_PROBE_HARDWARE", "")
    approved = {endpoint: hw for endpoint, hw in ((usb, usb), (wifi, wifi_hw)) if endpoint}
    expected_hardware = approved.get(serial, "")
    if not expected_hardware or not re.fullmatch(r"[A-Za-z0-9]{6,40}", expected_hardware):
        raise PermissionError("Use an exact approved endpoint and hardware serial for this dedicated profile.")
    if wifi and not re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}:[0-9]{2,5}", wifi):
        raise PermissionError("The authorised Wi-Fi endpoint must be one exact IP address and port.")
    if len(set(approved.values())) != len(approved):
        raise PermissionError("Reviewed transports must identify distinct physical phones.")

    def assert_dedicated(db):
        for row in db.execute("SELECT id, serial FROM devices"):
            known_hw = approved.get(row["serial"])
            if not known_hw or row["id"] != fingerprint(known_hw):
                raise PermissionError("Use a fresh dedicated profile with only the exact reviewed phones.")

    with transaction() as db:
        assert_dedicated(db)
    if _adb("-s", serial, "get-state", timeout=5) != "device":
        raise PermissionError("The exact reviewed USB phone is not authorised to this host.")
    checks = {
        "hardware": "ro.serialno", "model": "ro.product.model", "manufacturer": "ro.product.manufacturer",
        "android": "ro.build.version.release", "api": "ro.build.version.sdk", "android_build": "ro.build.id",
    }
    props = {name: _adb("-s", serial, "shell", "getprop", prop, timeout=5) for name, prop in checks.items()}
    if props["hardware"] != expected_hardware or props["model"].casefold().replace("_", " ") != "moto g32":
        raise PermissionError("The exact hardware serial and reviewed Moto G32 model could not both be established.")
    requested = {"com.android.settings": "Android Settings", "com.android.chrome": "Google Chrome"}
    packages = []
    for package, label in requested.items():
        installed = _installed(serial, package)
        if installed["app_version"]:
            packages.append({"package": package, "name": label, **installed})
    if not packages:
        raise PermissionError("Neither explicitly reviewed app version could be identified.")
    ts = now()
    details = {**props, "transport": "Wireless ADB" if serial == wifi else "USB ADB", "state": "device", "is_synthetic": False,
               "device_origin": "physical", "origin_provenance": "adb_discovery",
               "physical_identity_observed": True,
               "packages": packages,
               "package_inventory_complete": False, "package_scan": ts, "package_scan_error": False}
    identity = fingerprint(expected_hardware)
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        assert_dedicated(db)
        db.execute("""INSERT INTO devices VALUES (?, ?, ?, ?, ?)
                      ON CONFLICT(id) DO UPDATE SET serial=excluded.serial,
                      last_seen=excluded.last_seen, details=excluded.details""",
                   (identity, serial, props["model"], ts, json.dumps(details)))
        farm_domain.record_discovery_for_device(db, identity, serial, details, ts,
            requested, hardware_serial=expected_hardware, extra_serials=[serial],
            selected_endpoint_observed=True)
    return devices()


def _discover_devices_impl(*, generation: int | None = None) -> list[dict]:
    import farm_domain

    global _DISCOVER_GEN
    cache_key = str(DATA.resolve())
    with _DISCOVER_LOCK:
        if generation is None:
            _DISCOVER_GEN += 1
            my_gen = _DISCOVER_GEN
        else:
            my_gen = generation

    adb_ok = False
    adb_err: BaseException | None = None
    adb_entries: list[tuple[str, str]] = []
    try:
        adb_entries = connected()
        adb_ok = True
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
        adb_err = err

    ios_result: dict = {
        "status": "not_applicable",
        "devices": [],
        "offline_devices": [],
        "excluded_count": 0,
        "source": "none",
        "error": "",
        "checked_utc": now(),
    }
    if sys.platform == "darwin":
        try:
            from puma_canvas import ios_discovery
            ios_result = ios_discovery.discover_ios_devices()
        except Exception as err:
            ios_result = {
                "status": "error",
                "devices": [],
                "offline_devices": [],
                "excluded_count": 0,
                "source": "none",
                "error": f"{type(err).__name__}: {err}",
                "checked_utc": now(),
            }
    ios_status = str(ios_result.get("status") or "error")
    ios_ok = ios_status == "ok"

    if not adb_ok and ios_status == "not_applicable" and adb_err is not None:
        with _DISCOVER_LOCK:
            if my_gen >= _DISCOVER_GEN:
                _cap_discovery_status_locked(cache_key)
                _LAST_DISCOVERY_STATUS[cache_key] = {
                    "adb": {"status": "error", "error": str(adb_err), "checked_utc": now()},
                    "ios": {"status": "not_applicable", "source": "none", "error": "", "excluded_count": 0, "checked_utc": ios_result["checked_utc"]},
                }
        raise adb_err

    seen: dict[str, tuple[str, dict, str, list[str]]] = {}
    ios_seen: dict[str, tuple[str, dict, str, str, str]] = {}
    ios_explicit_offline: dict[str, tuple[str, str, str, str]] = {}
    ambiguous = []
    old = devices()
    old_physical = [row for row in old if not row.get("is_synthetic")]
    old_by_id = {row["id"]: row for row in old_physical}
    old_ios = [
        row for row in old_physical
        if str(row.get("platform") or "").strip().lower() == "ios"
        or str(row.get("origin_provenance") or "").strip().lower() == "ios_discovery"
    ]
    old_ios_ids = {row["id"] for row in old_ios}
    old_android = [row for row in old_physical if row["id"] not in old_ios_ids]
    physical_ids = set(old_by_id.keys())
    tracked = {app["package"]: app["name"] for app in catalog() if app["package"]}

    with transaction() as db:
        alias_rows = db.execute("SELECT alias_type, alias_value, device_id FROM device_identifier_aliases WHERE confirmed = 1").fetchall()
    alias_lookup = {
        (r["alias_type"], r["alias_value"]): r["device_id"]
        for r in alias_rows
        if r["device_id"] in physical_ids
    }
    known_hw_aliases = {
        r["device_id"]: r["alias_value"]
        for r in alias_rows
        if r["device_id"] in physical_ids and r["alias_type"] == "hardware_serial" and r["alias_value"]
    }

    def _ios_udid_matches(candidate_udid: str) -> list[str]:
        cf = str(candidate_udid or "").strip().casefold()
        if not cf:
            return []
        hits: list[str] = []
        for row in old_physical:
            if str(row.get("serial") or "").strip().casefold() == cf and row["id"] not in hits:
                hits.append(row["id"])
        for r in alias_rows:
            if r["device_id"] not in physical_ids:
                continue
            if r["alias_type"] in {"hardware_serial", "manual_serial", "ios_udid"}:
                if str(r["alias_value"] or "").strip().casefold() == cf and r["device_id"] not in hits:
                    hits.append(r["device_id"])
        return hits

    _COMPUTED_DEVICE_KEYS = {
        "serial", "alias", "id", "last_seen", "category", "notes", "profile",
        "asset_tag", "active_epoch_number", "active_epoch_label", "active_epoch_id",
        "last_activity_at", "pending_reviews", "primary_account", "readiness_summary", "version",
        "purpose", "persona_id", "persona_name", "profile_configured",
        "profile_completeness", "profile_completeness_label", "account_count",
        "connection_status_label", "pending_reconciliation_count", "profile_revision",
        "is_synthetic", "device_origin",
    }

    def _transport_rank(tr: str) -> int:
        if tr in {"USB ADB", "USB"}:
            return 3
        if tr in {"Wireless ADB", "Wireless"}:
            return 2
        return 1

    for serial, state in (adb_entries if adb_ok else ()):
        known = alias_lookup.get(("adb_serial", serial)) or next((row["id"] for row in old_android if row["serial"] == serial), None)
        if known in old_ios_ids:
            ambiguous.append((serial, "USB ADB", "Android device", {"platform": "android", "origin_provenance": "adb_discovery"}, [known]))
            continue
        ios_class_conflict = next((row["id"] for row in old_ios if row["serial"] and row["serial"].casefold() == serial.casefold()), None)
        if ios_class_conflict:
            ambiguous.append((serial, "USB ADB", "Android device", {"platform": "android", "origin_provenance": "adb_discovery"}, [ios_class_conflict]))
            continue
        previous = old_by_id.get(known, {})
        details = {key: value for key, value in previous.items() if key not in _COMPUTED_DEVICE_KEYS}
        details = {"model": "Android device", **details, "state": state}
        identity = known or fingerprint(serial)
        transport = ("Emulator" if serial.startswith("emulator-") else
                     "Wireless ADB" if ":" in serial or "_adb-tls-" in serial else "USB ADB")
        details["transport"] = transport
        details["platform"] = "android"
        details["is_synthetic"] = False
        details["device_origin"] = "physical"
        details["origin_provenance"] = "adb_discovery"
        hw = ""

        if state == "device":
            try:
                bundle = probe_device_fast_bundle(serial)
                if bundle is not None and bundle.get("props"):
                    props = dict(bundle["props"])
                    details["fast_bundle_at"] = now()
                else:
                    details.pop("fast_bundle_at", None)
                    props = dict(_properties(serial))
                hw = str(props.pop("hardware", "") or "").strip()
                # If mDNS TLS endpoint returned a generic/empty hardware serial, derive hardware ID from adb-<SERIAL>-<suffix>._adb-tls-*
                if (not hw or hw == serial or hw.casefold() in GENERIC_SERIALS) and serial.startswith("adb-"):
                    mdns_m = re.match(r"^adb-([A-Za-z0-9]+)-[^.]+\._adb-tls-", serial)
                    if mdns_m and mdns_m.group(1).casefold() not in GENERIC_SERIALS:
                        hw = mdns_m.group(1)
                details.update(props)
                hw_is_generic = hw.casefold() in GENERIC_SERIALS
                hw_identity = fingerprint(hw) if hw and not hw_is_generic else ""
                hw_alias_match = (
                    alias_lookup.get(("hardware_serial", hw))
                    or alias_lookup.get(("adb_serial", hw))
                    or alias_lookup.get(("manual_serial", hw))
                    or next((row["id"] for row in old_physical if row["serial"] == hw), None)
                ) if (hw and not hw_is_generic) else None
                if hw_alias_match in old_ios_ids or hw_identity in old_ios_ids:
                    conflict_ids = [cid for cid in (hw_alias_match, hw_identity) if cid in old_ios_ids]
                    ambiguous.append((serial, transport, details.get("model", "Android device"), details, list(dict.fromkeys(conflict_ids))))
                    continue
                # Detect identity ambiguity: generic hardware serial when multiple/existing Android devices exist, or conflicting asset matches
                if hw_is_generic and old_android and not known:
                    ambiguous.append((serial, transport, details.get("model", "Android device"), details, [d["id"] for d in old_android]))
                    continue
                if hw_identity and known and known != hw_identity and hw_identity in old_by_id:
                    # Endpoint serial pointed to one asset while hardware serial matches another asset -> do NOT silently merge.
                    ambiguous.append((serial, transport, details.get("model", "Android device"), details, [known, hw_identity]))
                    continue
                if hw_alias_match and hw_identity and hw_alias_match != hw_identity and hw_alias_match in old_by_id and hw_identity in old_by_id:
                    # Hardware alias and hardware fingerprint resolve to two distinct stored assets -> do NOT silently merge.
                    ambiguous.append((serial, transport, details.get("model", "Android device"), details, [hw_alias_match, hw_identity]))
                    continue
                if hw_alias_match and hw_alias_match in old_by_id and hw_identity not in old_by_id:
                    if known and known != hw_alias_match:
                        ambiguous.append((serial, transport, details.get("model", "Android device"), details, [known, hw_alias_match]))
                        continue
                    identity = hw_alias_match
                    previous = old_by_id.get(identity, previous)
                    if previous and previous.get("model") and details.get("model") and previous["model"] != "Android device" and previous["model"] != details["model"]:
                        ambiguous.append((serial, transport, details.get("model", "Android device"), details, [identity]))
                        continue
                elif hw_identity and known and known in old_by_id:
                    prior_hw = known_hw_aliases.get(known, "")
                    if prior_hw and prior_hw != hw:
                        ambiguous.append((serial, transport, details.get("model", "Android device"), details, [known]))
                        continue
                    identity = known
                    previous = old_by_id.get(identity, previous)
                    if previous and previous.get("model") and details.get("model") and previous["model"] not in ("Android device", "") and previous["model"] != details["model"]:
                        ambiguous.append((serial, transport, details.get("model", "Android device"), details, [identity]))
                        continue
                elif hw_identity:
                    identity = hw_identity
                    previous = old_by_id.get(identity, previous)
                    if previous and previous.get("model") and details.get("model") and previous["model"] != "Android device" and previous["model"] != details["model"]:
                        ambiguous.append((serial, transport, details.get("model", "Android device"), details, [identity]))
                        continue
                try:
                    packages = _version_changes(_device_packages(serial, tracked), previous.get("packages", []))
                    firefox = next((app for app in packages if app["package"] == "org.mozilla.firefox"), {})
                    details.update(
                        packages=packages, package_scan=now(), package_scan_error=False,
                        package_inventory_complete=True, app_version=firefox.get("app_version", ""),
                        app_build=firefox.get("app_build", ""),
                    )
                    if firefox and not details["app_version"]:
                        try:
                            details.update(_installed(serial))
                        except (OSError, ValueError, subprocess.TimeoutExpired):
                            pass
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    if "packages" in previous:
                        for key in ("packages", "package_scan", "package_inventory_complete", "app_version", "app_build"):
                            if key in previous:
                                details[key] = previous[key]
                    details["package_scan_error"] = True
                if bundle is not None:
                    hw_prof = bundle.get("hardware_profile") or {}
                    for hkey, hval in hw_prof.items():
                        if hval not in (None, ""):
                            details[hkey] = hval
                    if bundle.get("resolution"):
                        details["resolution"] = bundle["resolution"]
                    if bundle.get("build_fingerprint"):
                        details["build_fingerprint"] = bundle["build_fingerprint"]
                    batt_info = bundle.get("battery") or {}
                    details["battery"] = batt_info.get("battery_pct")
                    if batt_info.get("charging") is not None:
                        details["charging"] = batt_info["charging"]
                    clock_info = {
                        k: v for k, v in (bundle.get("clock") or {}).items()
                        if k in {"clock_observed_utc", "clock_offset_ms", "clock_source", "timezone"} and v not in (None, "")
                    }
                    if clock_info:
                        details.update(clock_info)
                else:
                    try:
                        battery = _adb("-s", serial, "shell", "dumpsys", "battery", timeout=5)
                        level = re.search(r"(?m)^\s*level:\s*(\d{1,3})\s*$", battery)
                        details["battery"] = int(level.group(1)) if level and int(level.group(1)) <= 100 else None
                    except (OSError, ValueError, subprocess.TimeoutExpired):
                        details["battery"] = None
                    clock_info = _probe_device_clock(serial, existing_tz=str(details.get("timezone") or ""))
                    if clock_info:
                        details.update(clock_info)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                details.pop("hardware", None)
                details["state"] = "unavailable"
            for mkey in _MANUAL_CLOCK_KEYS:
                if mkey in previous and mkey not in details:
                    details[mkey] = previous[mkey]
        prior_scan = seen.get(identity)
        if not prior_scan:
            seen[identity] = (serial, details, hw, [serial])
        else:
            prev_serial, prev_det, prev_hw, prev_serials = prior_scan
            all_serials = list(dict.fromkeys([*prev_serials, serial]))
            prefer_new = (
                details["state"] == "device"
                and (
                    prev_det["state"] != "device"
                    or _transport_rank(details["transport"]) > _transport_rank(prev_det.get("transport", ""))
                    or (details["transport"] == prev_det.get("transport") and ":" in serial and "_adb-tls-" in prev_serial)
                )
            )
            if prefer_new:
                merged_det = {**prev_det, **details}
                seen[identity] = (serial, merged_det, hw or prev_hw, all_serials)
            else:
                seen[identity] = (prev_serial, prev_det, prev_hw or hw, all_serials)

    # Physical iOS discovery reconciliation — strictly by verified UDID, never by display alias.
    if ios_ok:
        ios_dedup: dict[str, dict] = {}
        for idev in ios_result.get("devices") or []:
            udid = str(idev.get("udid") or "").strip()
            if not udid or udid.casefold() in GENERIC_SERIALS:
                continue
            key = udid.casefold()
            prev_in_scan = ios_dedup.get(key)
            if prev_in_scan is None or _transport_rank(str(idev.get("transport") or "")) > _transport_rank(str(prev_in_scan.get("transport") or "")):
                merged = dict(idev)
                if prev_in_scan is not None and not merged.get("coredevice_id") and prev_in_scan.get("coredevice_id"):
                    merged["coredevice_id"] = prev_in_scan["coredevice_id"]
                ios_dedup[key] = merged
            elif not prev_in_scan.get("coredevice_id") and idev.get("coredevice_id"):
                prev_in_scan["coredevice_id"] = idev["coredevice_id"]

        for idev in ios_dedup.values():
            udid = str(idev["udid"]).strip()
            matched_ids = _ios_udid_matches(udid)
            if len(matched_ids) > 1:
                ambiguous.append((
                    udid,
                    str(idev.get("transport") or "Connected (transport unverified)"),
                    str(idev.get("model") or "iPhone"),
                    {
                        "platform": "ios",
                        "origin_provenance": "ios_discovery",
                        "coredevice_id": str(idev.get("coredevice_id") or ""),
                        "os_version": str(idev.get("os_version") or ""),
                        "os_build": str(idev.get("os_build") or ""),
                    },
                    matched_ids,
                ))
                continue
            if len(matched_ids) == 1:
                identity = matched_ids[0]
            else:
                identity = fingerprint(udid.upper())
            previous = old_by_id.get(identity, {})
            if previous:
                prev_plat = str(previous.get("platform") or "").strip().lower()
                prev_prov = str(previous.get("origin_provenance") or "").strip().lower()
                if prev_plat == "android" and (prev_prov == "adb_discovery" or bool(previous.get("android_build") or previous.get("api"))):
                    ambiguous.append((
                        udid,
                        str(idev.get("transport") or "Connected (transport unverified)"),
                        str(idev.get("model") or "iPhone"),
                        {
                            "platform": "ios",
                            "origin_provenance": "ios_discovery",
                            "coredevice_id": str(idev.get("coredevice_id") or ""),
                        },
                        [identity],
                    ))
                    continue
                if identity not in old_ios_ids and prev_plat not in {"", "ios"}:
                    ambiguous.append((
                        udid,
                        str(idev.get("transport") or "Connected (transport unverified)"),
                        str(idev.get("model") or "iPhone"),
                        {"platform": "ios", "origin_provenance": "ios_discovery"},
                        [identity],
                    ))
                    continue
            details = {k: v for k, v in previous.items() if k not in _COMPUTED_DEVICE_KEYS}
            prev_model = str(previous.get("model") or "").strip()
            new_model = str(idev.get("model") or "").strip()
            if new_model and (new_model not in {"iPhone", "iPad", "iPod touch"} or not prev_model or prev_model == str(previous.get("alias") or "").strip()):
                eff_model = new_model
            else:
                eff_model = prev_model or new_model or "iPhone"
            new_cd = str(idev.get("coredevice_id") or "").strip()
            prev_cd = str(previous.get("coredevice_id") or "").strip()
            details.update({
                "model": eff_model,
                "manufacturer": "Apple",
                "platform": "ios",
                "form_factor": "physical",
                "ios_platform": str(idev.get("ios_platform") or previous.get("ios_platform") or "iOS"),
                "device_type": str(idev.get("device_type") or previous.get("device_type") or eff_model),
                "product_type": str(idev.get("product_type") or previous.get("product_type") or ""),
                "os_version": str(idev.get("os_version") or previous.get("os_version") or ""),
                "os_build": str(idev.get("os_build") or previous.get("os_build") or ""),
                "coredevice_id": new_cd or prev_cd,
                "state": "device",
                "transport": str(idev.get("transport") or "Connected (transport unverified)"),
                "transport_verified": bool(idev.get("transport_verified")),
                "pairing_state": str(idev.get("pairing_state") or previous.get("pairing_state") or ""),
                "tunnel_state": str(idev.get("tunnel_state") or previous.get("tunnel_state") or ""),
                "is_synthetic": False,
                "device_origin": "physical",
                "origin_provenance": "ios_discovery",
                "physical_identity_observed": True,
                "discovery_source": str(idev.get("source") or "xctrace"),
                "discovery_status": "ok",
                "discovery_error": "",
            })
            details.setdefault("packages", previous.get("packages", []))
            for mkey in _MANUAL_CLOCK_KEYS:
                if mkey in previous and mkey not in details:
                    details[mkey] = previous[mkey]
            insert_alias = str(idev.get("name") or eff_model).strip()[:80] or "iOS device"
            ios_seen[identity] = (udid, details, udid, new_cd or prev_cd, insert_alias)

        for odev in ios_result.get("offline_devices") or []:
            udid = str(odev.get("udid") or "").strip()
            if not udid or udid.casefold() in GENERIC_SERIALS:
                continue
            matched_ids = _ios_udid_matches(udid)
            if len(matched_ids) != 1:
                continue
            oid = matched_ids[0]
            if oid in ios_seen or oid not in old_ios_ids:
                continue
            ios_explicit_offline[oid] = (
                udid,
                str(odev.get("coredevice_id") or "").strip(),
                str(odev.get("os_version") or "").strip(),
                str(odev.get("os_build") or "").strip(),
            )

    ts = now()
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        with _DISCOVER_LOCK:
            if my_gen < _DISCOVER_GEN:
                stale = True
            else:
                stale = False
                _cap_discovery_status_locked(cache_key)
                _LAST_DISCOVERY_STATUS[cache_key] = {
                    "adb": {"status": "ok" if adb_ok else "error", "error": str(adb_err) if adb_err else "", "checked_utc": ts},
                    "ios": {
                        "status": ios_status,
                        "source": str(ios_result.get("source") or "none"),
                        "error": str(ios_result.get("error") or ""),
                        "excluded_count": int(ios_result.get("excluded_count") or 0),
                        "checked_utc": str(ios_result.get("checked_utc") or ts),
                    },
                }
        if stale:
            return devices()
        for row in db.execute("SELECT * FROM devices").fetchall():
            d = row_data(row, "details")
            is_syn = bool(d.get("is_synthetic") or d.get("transport") == "Simulated fixture")
            if is_syn:
                continue
            row_id = row["id"]
            row_prov = str(d.get("origin_provenance") or "").strip().lower()
            row_plat = str(d.get("platform") or ("ios" if row_prov == "ios_discovery" else "android")).strip().lower()
            is_ios_row = row_prov == "ios_discovery" or row_plat == "ios"
            if is_ios_row:
                if row_id in ios_seen:
                    continue
                if ios_ok:
                    if row_id in ios_explicit_offline:
                        _u, _cd, _ov, _ob = ios_explicit_offline[row_id]
                        d["state"] = "offline"
                        d["transport"] = "Offline"
                        d["transport_verified"] = False
                        d["discovery_status"] = "ok"
                        d["discovery_error"] = ""
                        if _cd:
                            d["coredevice_id"] = _cd
                        if _ov:
                            d["os_version"] = _ov
                        if _ob:
                            d["os_build"] = _ob
                        db.execute("UPDATE devices SET details = ? WHERE id = ?", (json.dumps(d), row_id))
                    elif row_prov == "ios_discovery":
                        d["state"] = "offline"
                        d["discovery_status"] = "ok"
                        d["discovery_error"] = ""
                        db.execute("UPDATE devices SET details = ? WHERE id = ?", (json.dumps(d), row_id))
                elif ios_status in {"error", "unavailable"} and row_prov == "ios_discovery":
                    d["state"] = "unavailable"
                    d["discovery_status"] = ios_status
                    d["discovery_error"] = str(ios_result.get("error") or "")
                    db.execute("UPDATE devices SET details = ? WHERE id = ?", (json.dumps(d), row_id))
            else:
                if row_id in seen or not adb_ok:
                    continue
                if row_prov == "manual_registration":
                    continue
                d["state"] = "offline"
                db.execute("UPDATE devices SET details = ? WHERE id = ?", (json.dumps(d), row_id))
        for identity, (serial, details, hw, all_serials) in seen.items():
            db.execute("""INSERT INTO devices VALUES (?, ?, ?, ?, ?)
                          ON CONFLICT(id) DO UPDATE SET serial=excluded.serial,
                          last_seen=excluded.last_seen, details=excluded.details""",
                       (identity, serial, details["model"], ts, json.dumps(details)))
            farm_domain.record_discovery_for_device(
                db, identity, serial, details, ts, tracked,
                hardware_serial=hw, extra_serials=all_serials,
                selected_endpoint_observed=True,
                origin_provenance="adb_discovery",
            )
        for identity, (udid, details, hw_udid, cd_id, insert_alias) in ios_seen.items():
            db.execute("""INSERT INTO devices VALUES (?, ?, ?, ?, ?)
                          ON CONFLICT(id) DO UPDATE SET serial=excluded.serial,
                          last_seen=excluded.last_seen, details=excluded.details""",
                       (identity, udid, insert_alias, ts, json.dumps(details)))
            farm_domain.record_discovery_for_device(
                db, identity, udid, details, ts, tracked,
                hardware_serial=hw_udid, extra_serials=[],
                selected_endpoint_observed=True,
                origin_provenance="ios_discovery",
                coredevice_id=cd_id,
            )
        for serial, transport, model, props_dict, candidate_ids in ambiguous:
            farm_domain.record_identity_ambiguity(db, serial, transport, model, props_dict, candidate_ids, ts)
    return devices()


def discover_devices(*, force: bool = False) -> list[dict]:
    """Discover connected Android and macOS iOS devices with coalescing and stale-generation guards."""
    global _DISCOVER_GEN
    cache_key = str(DATA.resolve())
    use_ttl = (not force) and (_adb is _ORIG_ADB)
    while True:
        owner = False
        wait_slot: dict | None = None
        my_slot: dict | None = None
        my_gen = 0
        with _DISCOVER_LOCK:
            if use_ttl:
                cached = _DISCOVER_CACHE.get(cache_key)
                if cached and (time.monotonic() - cached[0]) < _DISCOVER_CACHE_TTL_SECONDS:
                    return copy.deepcopy(cached[1])
            existing_slot = _DISCOVER_INFLIGHT.get(cache_key)
            if existing_slot is not None and not force:
                wait_slot = existing_slot
            else:
                _DISCOVER_GEN += 1
                my_gen = _DISCOVER_GEN
                my_slot = {"event": threading.Event(), "done": False, "result": None, "gen": my_gen}
                _DISCOVER_INFLIGHT[cache_key] = my_slot
                owner = True
        if wait_slot is not None:
            wait_slot["event"].wait(timeout=35.0)
            if wait_slot["done"] and wait_slot["result"] is not None:
                return copy.deepcopy(wait_slot["result"])
            use_ttl = (not force) and (_adb is _ORIG_ADB)
            continue
        if owner and my_slot is not None:
            try:
                result = _discover_devices_impl(generation=my_gen)
                my_slot["result"] = copy.deepcopy(result)
                my_slot["done"] = True
                with _DISCOVER_LOCK:
                    if _adb is _ORIG_ADB and my_gen == _DISCOVER_GEN:
                        now_mono = time.monotonic()
                        expired_keys = [
                            k for k, v in _DISCOVER_CACHE.items()
                            if (now_mono - v[0]) >= _DISCOVER_CACHE_TTL_SECONDS
                        ]
                        for k in expired_keys:
                            _DISCOVER_CACHE.pop(k, None)
                        while cache_key not in _DISCOVER_CACHE and len(_DISCOVER_CACHE) >= _MAX_DISCOVER_CACHE:
                            _DISCOVER_CACHE.pop(next(iter(_DISCOVER_CACHE)))
                        _DISCOVER_CACHE[cache_key] = (now_mono, copy.deepcopy(result))
                return result
            finally:
                with _DISCOVER_LOCK:
                    if _DISCOVER_INFLIGHT.get(cache_key) is my_slot:
                        _DISCOVER_INFLIGHT.pop(cache_key, None)
                my_slot["event"].set()


def devices() -> list[dict]:
    with transaction() as db:
        epochs = {}
        for erow in db.execute("SELECT * FROM device_epochs WHERE is_active = 1 ORDER BY epoch_number DESC").fetchall():
            epochs.setdefault(erow["device_id"], dict(erow))
        last_acts = {}
        for arow in db.execute("SELECT device_id, MAX(occurred_at) AS last_at FROM activity_events GROUP BY device_id").fetchall():
            last_acts[arow["device_id"]] = arow["last_at"]
        pending_rev = {}
        for rrow in db.execute("SELECT device_id, COUNT(*) AS cnt FROM review_tasks WHERE status = 'pending' AND device_id != '' GROUP BY device_id").fetchall():
            pending_rev[rrow["device_id"]] = rrow["cnt"]
        versions = {r["entity_id"]: r["version"]
                    for r in db.execute("SELECT entity_id, version FROM entity_versions WHERE entity_type = 'device'").fetchall()}
        personas = {
            r["id"]: r["name"]
            for r in db.execute("SELECT id, name FROM test_personas").fetchall()
        }
        acct_counts: dict[str, int] = {}
        for arow in db.execute("SELECT device_id, COUNT(*) AS cnt FROM accounts WHERE device_id != '' GROUP BY device_id").fetchall():
            acct_counts[arow["device_id"]] = int(arow["cnt"] or 0)
        app_prof_devs = {
            r["device_id"]
            for r in db.execute("SELECT DISTINCT device_id FROM device_app_profiles WHERE device_id != ''").fetchall()
        }
        pending_recs_raw = db.execute(
            "SELECT candidate_serial, matched_device_ids_json FROM device_reconciliations WHERE status = 'pending'"
        ).fetchall()
        pending_recs: list[tuple[str, set[str]]] = []
        for rr in pending_recs_raw:
            cser = str(rr["candidate_serial"] or "")
            try:
                mids = set(json.loads(rr["matched_device_ids_json"] or "[]"))
            except ValueError:
                mids = set()
            pending_recs.append((cser, mids))

        result = []
        for row in db.execute("""
            SELECT devices.*, asset.category, asset.notes, profile.data AS profile FROM devices
            LEFT JOIN device_assets asset ON devices.id = asset.device_id
            LEFT JOIN device_profiles profile ON devices.id = profile.device_id ORDER BY last_seen DESC
        """):
            prof = json.loads(row["profile"] or "{}")
            ep = epochs.get(row["id"], {})
            det = row_data(row, "details")
            persona_id = str(prof.get("persona_id") or "")
            persona_name = personas.get(persona_id, "") if persona_id else ""
            purpose = str(prof.get("purpose") or "")
            ver = int(versions.get(row["id"], 1))
            serial = str(row["serial"] or "")
            raw_origin = str(det.get("device_origin") or "").strip().lower()
            origin_prov = str(det.get("origin_provenance") or "").strip().lower()
            transport = str(det.get("transport") or "").strip()
            is_synthetic = bool(
                det.get("is_synthetic")
                or transport == "Simulated fixture"
                or raw_origin == "synthetic"
            )
            if is_synthetic:
                device_origin = "synthetic"
                if not origin_prov:
                    origin_prov = "synthetic_fixture"
            elif origin_prov == "manual_registration" or raw_origin == "unknown":
                device_origin = "unknown"
            elif origin_prov in {"adb_discovery", "ios_discovery"} or raw_origin == "physical" or (
                transport in {"USB", "USB ADB", "Wireless ADB", "adb"}
                and bool(serial)
                and serial.casefold() not in GENERIC_SERIALS
            ):
                device_origin = "physical"
                if not origin_prov:
                    origin_prov = "ios_discovery" if str(det.get("platform") or "").strip().lower() == "ios" else "adb_discovery"
            else:
                device_origin = "unknown"
                if not origin_prov:
                    origin_prov = "unverified"
            pending_rec_count = sum(
                1 for cser, mids in pending_recs
                if row["id"] in mids or (serial and cser == serial)
            )
            state = str(det.get("state") or "unknown")
            if pending_rec_count > 0 or state == "unauthorized" or (not serial and state in {"unknown", ""}):
                conn_label = "Needs association"
            elif state == "device":
                conn_label = "Connected (simulated)" if is_synthetic else "Connected"
            elif state == "offline":
                conn_label = "Offline (simulated)" if is_synthetic else "Offline"
            else:
                conn_label = "Unavailable"
            account_count = acct_counts.get(row["id"], 0)
            has_app_profiles = row["id"] in app_prof_devs
            model_name = str(det.get("model") or "").strip()
            has_custom_alias = bool(row["alias"] and model_name and row["alias"].strip() != model_name)
            has_basic_meta = bool(
                purpose
                or has_custom_alias
                or prof.get("custodian")
                or prof.get("location")
                or prof.get("account")
                or prof.get("vault_reference")
                or (isinstance(prof.get("defaults"), dict) and bool(prof.get("defaults")))
                or (row["notes"] or "").strip()
            )
            if persona_id or account_count > 0 or has_app_profiles:
                completeness = "ready"
                completeness_label = "Profile ready"
            elif has_basic_meta:
                completeness = "basic"
                completeness_label = "Basic profile"
            else:
                completeness = "unconfigured"
                completeness_label = "Unconfigured"
            profile_configured = (completeness == "ready")
            item = {
                **det,
                "id": row["id"],
                "serial": serial,
                "alias": row["alias"],
                "platform": str(det.get("platform") or ("ios" if origin_prov == "ios_discovery" else "android")),
                "coredevice_id": str(det.get("coredevice_id") or ""),
                "manufacturer": str(det.get("manufacturer") or ""),
                "last_seen": row["last_seen"],
                "category": row["category"] or "",
                "notes": row["notes"] or "",
                "profile": prof,
                "purpose": purpose,
                "persona_id": persona_id,
                "persona_name": persona_name,
                "account_count": account_count,
                "profile_completeness": completeness,
                "profile_completeness_label": completeness_label,
                "profile_configured": profile_configured,
                "is_synthetic": is_synthetic,
                "device_origin": device_origin,
                "recorded_device_kind": recorded_device_kind(det),
                "origin_provenance": origin_prov,
                "connection_status_label": conn_label,
                "pending_reconciliation_count": pending_rec_count,
                "asset_tag": prof.get("asset_tag") or ("PF-" + row["id"][:6].upper()),
                "active_epoch_id": ep.get("id", ""),
                "active_epoch_number": ep.get("epoch_number", 1),
                "active_epoch_label": ep.get("label", "Lifecycle 1 — Initial configuration"),
                "last_activity_at": last_acts.get(row["id"]) or row["last_seen"],
                "pending_reviews": pending_rev.get(row["id"], 0),
                "primary_account": prof.get("account", ""),
                "version": ver,
                "profile_revision": ver,
            }
            result.append(item)
        return result


def label_device(identity: str, alias: str, *, category: str | None = None, notes: str | None = None,
                 profile: dict | None = None) -> None:
    import farm_domain

    alias = alias.strip()
    if not alias or len(alias) > 80:
        raise ValueError("Enter a device label of 1–80 characters.")
    ts = now()
    with transaction() as db:
        if not db.execute("UPDATE devices SET alias = ? WHERE id = ?", (alias, identity)).rowcount:
            raise ValueError("Device not found.")
        ep_id = migrations.ensure_device_epoch(db, identity, created_by="practitioner")
        if category is not None and notes is not None:
            if len(category) > 80 or len(notes) > 1200:
                raise ValueError("Device category and notes must be within 80 and 1,200 characters.")
            db.execute("""INSERT INTO device_assets VALUES (?, ?, ?, ?) ON CONFLICT(device_id)
                        DO UPDATE SET category=excluded.category, notes=excluded.notes, updated=excluded.updated""",
                       (identity, category.strip(), notes.strip(), ts))
            farm_domain.upsert_manual_config(db, identity, ep_id, {"category": category.strip(), "notes": notes.strip()}, ts)
        if profile is not None:
            payload = _profile_fields(profile, {"asset_tag": 70, "custodian": 100, "location": 100,
                                                "purpose": 160, "account": 160, "vault_reference": 160})
            old_row = db.execute("SELECT data FROM device_profiles WHERE device_id = ?", (identity,)).fetchone()
            old_prof = json.loads(old_row["data"] or "{}") if old_row else {}
            if old_prof.get("persona_id"):
                payload["persona_id"] = old_prof["persona_id"]
            if isinstance(old_prof.get("defaults"), dict) and old_prof["defaults"]:
                payload["defaults"] = old_prof["defaults"]
            db.execute("INSERT INTO device_profiles VALUES (?, ?) ON CONFLICT(device_id) DO UPDATE SET data=excluded.data",
                       (identity, json.dumps(payload, ensure_ascii=False)))
            farm_domain.sync_profile_to_farm(db, identity, ep_id, payload, ts)


def _profile_fields(raw: dict, limits: dict) -> dict:
    if not isinstance(raw, dict) or set(raw).difference(limits):
        raise ValueError("This profile contains an unsupported field.")
    for key, value in raw.items():
        if not isinstance(value, str) or len(value) > limits[key]:
            raise ValueError(f"Keep {key.replace('_', ' ')} within {limits[key]} characters.")
    return {key: value.strip() for key, value in raw.items() if value.strip()}


def device_app_profile(device_id: str, package: str) -> dict:
    with transaction() as db:
        row = db.execute("SELECT data FROM device_app_profiles WHERE device_id = ? AND package = ?",
                         (device_id, package)).fetchone()
    return row_data(row, "data") if row else {}


def save_app_profile(device_id: str, package: str, raw: dict) -> None:
    import farm_domain

    data = _profile_fields(raw, {"account": 165, "display": 100, "contacts": 2000, "writes_authorized": 10})
    if not any(app["package"] == package for app in catalog()):
        raise ValueError("Select a supported PUMA package.")
    ts = now()
    with transaction() as db:
        if not db.execute("SELECT 1 FROM devices WHERE id = ?", (device_id,)).fetchone():
            raise ValueError("Device asset not found.")
        db.execute("""INSERT INTO device_app_profiles VALUES (?, ?, ?) ON CONFLICT(device_id,package)
                     DO UPDATE SET data=excluded.data""", (device_id, package, json.dumps(data, ensure_ascii=False)))
        ep_id = migrations.ensure_device_epoch(db, device_id, created_by="practitioner")
        farm_domain.sync_app_profile_to_farm(db, device_id, ep_id, package, data, ts)


def recorded_device_kind(row: dict) -> str:
    """Observation for presentation only, never an execution/admission result."""
    provenance = str(row.get("origin_provenance") or "").lower()
    if row.get("is_synthetic") or row.get("device_origin") == "synthetic" or row.get("transport") == "Simulated fixture":
        return "synthetic"
    if provenance == "adb_discovery" and row.get("transport") == "Emulator":
        return "emulator"
    if provenance in {"adb_discovery", "ios_discovery"} and row.get("physical_identity_observed") is True:
        return "physical"
    return "unknown"


def appium_health(endpoint=None) -> dict:
    checked = now()
    if PREVIEW_ONLY:
        return {"reachable": False, "ready": False, "checked": checked, "version": "",
                "message": "Not contacted. Device execution is disabled in demonstration mode."}
    try:
        with urlopen(f"{endpoint or APPIUM}/status", timeout=3) as response:
            value = json.load(response).get("value", {})
        build = value.get("build") or {}
        return {"reachable": True, "ready": value.get("ready") is True, "checked": checked,
                "version": str(build.get("version") or "")[:80], "message": str(value.get("message") or "")[:240]}
    except (URLError, ValueError, OSError, AttributeError):
        return {"reachable": False, "ready": False, "checked": checked, "version": "",
                "message": "The Appium status endpoint did not respond."}


def appium_ready() -> bool:
    return appium_health()["ready"]


def make_command(steps: list[str], serial: str, output: Path) -> list[str]:
    if action_catalog.native_distribution(RESEARCH):
        raise ValueError("The Firefox research demonstration is outside the pinned Native catalogue.")
    return [str(PYTHON), "-X", "utf8", "-u", "-m", "test_scripts.test_firefox",
            "--device", serial, "--appium-server", APPIUM, "--output", str(output),
            *[arg for step in validate_steps(steps) for arg in ("--case", step)]]


def python_script(template: dict) -> str:
    if template.get("kind") == "actions":
        config = template["runner"] | {"steps": template["steps"], "revision": template["revision"],
                                      "session": template.get("session", {}), "research": str(RESEARCH),
                                      "journal_root": str(DATA / "runner-journals"), "appium": APPIUM,
                                      "workbench_dir": str(PROJECT)}
        source = (PROJECT / "action_runner.py").read_text(encoding="utf-8")
        return source + "\n\nif __name__ == '__main__':\n    raise SystemExit(main(json.loads(" + repr(
            json.dumps(config, ensure_ascii=False)) + ")))\n"
    # The old list-template export does not embed the admitted action runner.
    # Keep the template data; refuse to generate an unqualified external run.
    require_qualified_physical_transport()
    steps = validate_steps(template["steps"])
    return "\n".join([
        '"""Run a PUMA Workbench Firefox template on a dedicated Android test device."""',
        "import argparse", "import os", "from pathlib import Path", "import subprocess", "", "",
        "def main() -> int:",
        '    parser = argparse.ArgumentParser(description=__doc__)',
        '    parser.add_argument("--device", required=True, help="Exact ADB device serial")',
        '    parser.add_argument("--output", required=True, type=Path)',
        f'    parser.add_argument("--research-root", type=Path, default=Path({str(RESEARCH)!r}))',
        "    args = parser.parse_args()",
        '    checkout = args.research_root / "firefox-upstream-candidate"',
        '    python = args.research_root / "puma" / ".venv" / "Scripts" / "python.exe"',
        '    env = os.environ | {"PYTHONPATH": str(checkout)}',
        f"    steps = {steps!r}",
        '    command = [str(python), "-X", "utf8", "-u", "-m", "test_scripts.test_firefox",',
        f'               "--device", args.device, "--appium-server", {APPIUM!r},',
        '               "--output", str(args.output.resolve())]',
        '    for step in steps:',
        '        command.extend(("--case", step))',
        '    return subprocess.run(command, cwd=checkout, env=env, check=False).returncode',
        "", "", 'if __name__ == "__main__":', "    raise SystemExit(main())", "",
    ])


def _job(row, *, attempts_by_job: dict | None = None, heartbeats: dict | None = None) -> dict:
    job = dict(row)
    job["payload"] = row_data(row, "payload")
    job["payload"].pop("serial", None)
    job["payload"].pop("session", None)
    if job["payload"].get("kind") == "actions":
        job["payload"]["steps"] = [step["label"] for step in job["payload"]["steps"]]
    job.pop("pid")
    att = (attempts_by_job or {}).get(job["id"])
    if att:
        job["attempt_id"] = att["id"]
        job["attempt_number"] = att["attempt_number"]
        job["epoch_id"] = att["epoch_id"]
        job["execution_state"] = att["execution_state"]
        job["observation_state"] = att["observation_state"]
        job["review_state"] = att["review_state"]
    if heartbeats and job["id"] in heartbeats:
        job["heartbeat"] = heartbeats[job["id"]]
    return job


def _read_heartbeat(job_id: str) -> dict | None:
    exec_dir = DATA / "executions" / job_id
    if not exec_dir.is_dir():
        return None
    for hb in exec_dir.glob("WB-*/heartbeat.json"):
        try:
            return json.loads(hb.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    return None


def jobs() -> list[dict]:
    with transaction() as db:
        rows = db.execute("SELECT * FROM jobs ORDER BY created DESC").fetchall()
        att_rows = db.execute("SELECT * FROM run_attempts WHERE job_id != ''").fetchall()
    attempts_by_job = {r["job_id"]: dict(r) for r in att_rows}
    heartbeats = {r["id"]: _read_heartbeat(r["id"]) for r in rows if r["state"] in {"RUNNING", "CANCEL_REQUESTED"}}
    return [_job(row, attempts_by_job=attempts_by_job, heartbeats=heartbeats) for row in rows]


def _resolve_payload_bindings(db, template: dict, device: dict) -> tuple[dict, dict]:
    """Resolve {{var}} placeholders in template steps/session for a specific device."""
    import farm_domain

    epoch_id = migrations.ensure_device_epoch(db, device["id"])
    bindings = farm_domain.device_binding_context(db, device, epoch_id, template.get("app_id", ""))
    steps = template["steps"]
    session = dict(template.get("session", {}))
    resolved_summary = {"epoch_id": epoch_id, "variables": {}}

    if template.get("kind") == "actions":
        definition = action_catalog.definitions(RESEARCH).get(template.get("app_id", ""))
        resolved_steps = []
        has_actions = False
        for step in steps:
            if step.get("kind") == "manual_checkpoint" or step.get("action") == "manual_checkpoint":
                resolved_steps.append(step)
                continue
            has_actions = True
            new_inputs = {}
            for k, v in (step.get("inputs") or {}).items():
                if isinstance(v, str) and action_catalog.contains_template_var(v):
                    res = action_catalog.resolve_bindings(v, bindings)
                    new_inputs[k] = res
                    resolved_summary["variables"][v] = res
                else:
                    new_inputs[k] = v
            resolved_steps.append({
                "action": step["action"], "inputs": new_inputs,
                "expected": step.get("expected", ""), "check": step.get("check", "manual"),
                "target": step.get("target", ""), "screenshot": step.get("screenshot") is True,
            })
        if definition and has_actions:
            # Each resolved step retains its original position, including repeated actions.
            steps = action_catalog.validate_steps(definition, resolved_steps, allow_vars=False)
        new_session_inputs = {}
        for k, v in (template.get("session_inputs") or {}).items():
            if isinstance(v, str) and action_catalog.contains_template_var(v):
                res = action_catalog.resolve_bindings(v, bindings)
                new_session_inputs[k] = res
                resolved_summary["variables"][v] = res
            else:
                new_session_inputs[k] = v
        if definition and new_session_inputs:
            session = action_catalog.validate_session(definition, new_session_inputs, allow_vars=False)["session"]
    return {"steps": steps, "session": session}, resolved_summary


def _assignment(body: dict, device_list: list[dict], db=None) -> dict:
    if not isinstance(body, dict):
        raise ValueError("The run assignment is invalid.")
    template = get_template(str(body.get("template_id", "")), int(body.get("revision") or 0))
    device = next((row for row in device_list if row["id"] == body.get("device_id")), None)
    if not device or device.get("state") != "device":
        raise ValueError("Discover devices and select an authorized, connected Android device.")
    if (
        device.get("is_synthetic")
        or str(device.get("device_origin") or "").lower() in {"synthetic", "unknown"}
        or device.get("transport") == "Simulated fixture"
        or int(device.get("pending_reconciliation_count") or 0) > 0
    ):
        raise PermissionError("Physical queue execution is blocked for synthetic, unknown-origin, or ambiguous devices.")
    runner = template.get("runner")
    if runner:
        installed = next((app.get("app_version") for app in device.get("packages", [])
                          if app["package"] == runner["package"]), None)
        if installed != runner["version"]:
            raise ValueError(f"Discover the selected device with {runner['name']} {runner['version']} installed.")
    elif device.get("app_version") != PIN:
        raise ValueError(f"The selected device needs Firefox {PIN}. Refresh discovery after installing it.")

    steps = template["steps"]
    session = template.get("session", {})
    resolved_summary = {"epoch_id": device.get("active_epoch_id", ""), "variables": {}}
    if db is not None:
        resolved, resolved_summary = _resolve_payload_bindings(db, template, device)
        steps = resolved["steps"]
        session = resolved["session"]
    elif template.get("kind") == "actions":
        for step in steps:
            for k, v in (step.get("inputs") or {}).items():
                if isinstance(v, str) and action_catalog.contains_template_var(v):
                    raise ValueError(f"Template variable {v} requires an active device context.")

    payload = {
        "template_id": template["id"], "template_revision": template["revision"], "name": template["name"],
        "steps": steps, "device_id": device["id"], "device": device["alias"], "serial": device["serial"],
        "kind": template["kind"], "epoch_id": resolved_summary.get("epoch_id", ""),
        "resolved_bindings": resolved_summary,
    }
    if runner:
        payload.update(runner=runner, session=session)
    script_text = python_script(template | {"steps": steps, "session": session})
    payload["script_sha256"] = hashlib.sha256(script_text.encode("utf-8")).hexdigest()
    return payload


def queue_jobs(assignments: list[dict], confirmed: bool, *, idempotency_key: str = "") -> list[str]:
    if confirmed is not True:
        raise ValueError("Confirm that the selected devices, accounts and data are ready for synthetic testing.")
    if not isinstance(assignments, list) or not 1 <= len(assignments) <= 24:
        raise ValueError("Add between 1 and 24 run assignments.")
    require_qualified_physical_transport()
    if idempotency_key:
        with transaction() as db:
            existing = db.execute(
                "SELECT job_id FROM run_attempts WHERE idempotency_key = ? ORDER BY rowid ASC",
                (idempotency_key,),
            ).fetchall()
            if existing:
                return [r["job_id"] for r in existing if r["job_id"]]

    device_list = devices()
    prepared = []
    with transaction() as db:
        for index, row in enumerate(assignments, 1):
            try:
                prepared.append((uuid.uuid4().hex, _assignment(row, device_list, db=db)))
            except (ValueError, TypeError) as err:
                raise ValueError(f"Assignment {index} · {err}") from err
        created = now()
        for key, payload in prepared:
            db.execute("INSERT INTO jobs(id, state, created, payload) VALUES (?, 'QUEUED', ?, ?)",
                       (key, created, json.dumps(payload)))
            snapshot = {
                "device_id": payload["device_id"],
                "alias": payload["device"],
                "epoch_id": payload.get("epoch_id", ""),
            }
            attempt_num = 1
            if payload.get("parent_attempt_id"):
                prev = db.execute("SELECT attempt_number FROM run_attempts WHERE id = ?", (payload["parent_attempt_id"],)).fetchone()
                if prev:
                    attempt_num = prev["attempt_number"] + 1
            db.execute(
                """INSERT INTO run_attempts
                   (id, job_id, parent_attempt_id, attempt_number, device_id, epoch_id,
                    template_id, template_revision, script_sha256, resolved_bindings_json,
                    device_snapshot_json, execution_state, observation_state, review_state,
                    idempotency_key, summary)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', 'not_checked', 'pending', ?, ?)""",
                (f"ra-{uuid.uuid4().hex[:12]}", key, payload.get("parent_attempt_id", ""), attempt_num,
                 payload["device_id"], payload.get("epoch_id", ""), payload["template_id"],
                 payload["template_revision"], payload.get("script_sha256", ""),
                 json.dumps(payload.get("resolved_bindings", {}), ensure_ascii=False),
                 json.dumps(snapshot, ensure_ascii=False), idempotency_key,
                 f"Queued {payload['name']} r{payload['template_revision']}"),
            )
    WAKE.set()
    return [key for key, _ in prepared]


def queue_job(body: dict) -> str:
    return queue_jobs([body], body.get("confirmed"), idempotency_key=str(body.get("idempotency_key") or ""))[0]


def cancel_queued(job_id: str) -> None:
    with transaction() as db:
        ts = now()
        if not db.execute("UPDATE jobs SET state = 'CANCELLED', ended = ? WHERE id = ? AND state = 'QUEUED'",
                          (ts, job_id)).rowcount:
            raise ValueError("Only queued jobs can be cancelled. Active runners finish cleanup themselves.")
        db.execute("UPDATE run_attempts SET execution_state = 'cancelled', ended_at = ?, summary = 'Cancelled while queued.' WHERE job_id = ?",
                   (ts, job_id))


def process_exists(pid: int | None) -> bool:
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        ctypes.set_last_error(0)
        handle = k32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: process exists
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _claim():
    with transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        active = db.execute("SELECT id, pid, payload FROM jobs WHERE state IN ('RUNNING', 'CANCEL_REQUESTED')").fetchall()
        for job in active:
            if job["pid"] is None or process_exists(job["pid"]):
                return None
            ts = now()
            msg = "Previous process exited. Import its output to recover any results."
            db.execute("UPDATE jobs SET state = 'INTERRUPTED', ended = ?, detail = ? WHERE id = ?",
                       (ts, msg, job["id"]))
            db.execute("UPDATE run_attempts SET execution_state = 'interrupted', ended_at = ?, summary = ? WHERE job_id = ?",
                       (ts, msg, job["id"]))
        job = db.execute("SELECT * FROM jobs WHERE state = 'QUEUED' ORDER BY created, rowid LIMIT 1").fetchone()
        if job:
            ts = now()
            db.execute("UPDATE jobs SET state = 'RUNNING', started = ? WHERE id = ?", (ts, job["id"]))
            db.execute("UPDATE run_attempts SET execution_state = 'running', started_at = ? WHERE job_id = ?", (ts, job["id"]))
        return job


def _preflight(payload: dict) -> tuple[dict, str]:
    runner = payload.get("runner")
    if not PYTHON.is_file() or (not runner and not (FIREFOX / "test_scripts" / "test_firefox.py").is_file()):
        raise ValueError("The PUMA virtual environment or Firefox fixture checkout is missing.")
    git = shutil.which("git")
    if not git:
        raise ValueError("Git was not found on PATH.")
    def git_output(*args):
        return subprocess.check_output([git, "-C", str(FIREFOX), *args], text=True,
                                       encoding="utf-8", errors="replace", timeout=10).strip()
    if runner:
        commit = runner["commit"]
    else:
        commit = git_output("rev-parse", "HEAD")
        if not commit.startswith(DEMO_COMMIT) or git_output("status", "--porcelain", "--untracked-files=no"):
            raise ValueError(f"The Firefox runner needs the clean, reviewed demo revision {DEMO_COMMIT}.")
    serial = payload["serial"]
    if dict(connected()).get(serial) != "device":
        raise ValueError("The assigned transport is disconnected or unauthorized. Discover devices and requeue.")
    props = _properties(serial)
    if fingerprint(props.pop("hardware")) != payload["device_id"]:
        raise ValueError("The connected hardware no longer matches the scheduled device.")
    if not props["locale"].startswith("en"):
        raise ValueError("The PUMA runner requires an English Android locale.")
    package = runner["package"] if runner else "org.mozilla.firefox"
    required = runner["version"] if runner else PIN
    app = _installed(serial, package)
    if app["app_version"] != required:
        raise ValueError(f"{package} {required} is required on the selected device.")
    if not appium_ready():
        raise ValueError(f"Start Appium with UiAutomator2 on {APPIUM}, then requeue the run.")
    props.update(app, commit=commit, serial=serial)
    return props, commit


def _execute(job) -> tuple[str, str, str | None]:
    try:
        require_qualified_physical_transport()
    except PermissionError as err:
        return "BLOCKED", str(err), None
    payload = row_data(job, "payload")
    dev_id = str(payload.get("device_id") or "")
    serial = str(payload.get("serial") or "")
    for row in devices():
        if (dev_id and row["id"] == dev_id) or (serial and row.get("serial") == serial):
            if (
                row.get("is_synthetic")
                or str(row.get("device_origin") or "").lower() in {"synthetic", "unknown"}
                or row.get("transport") == "Simulated fixture"
                or int(row.get("pending_reconciliation_count") or 0) > 0
            ):
                return "BLOCKED", "Physical runner dispatch blocked for synthetic, unknown-origin, or unresolved device.", None
    output = DATA / "executions" / job["id"]
    output.mkdir(parents=True, exist_ok=True)
    try:
        props, commit = _preflight(payload)
    except (OSError, ValueError, subprocess.SubprocessError) as err:
        return "BLOCKED", str(err), None
    runner = payload.get("runner")
    if runner:
        script = output / "template.py"
        script.write_text(python_script(payload | {"revision": payload["template_revision"]}), encoding="utf-8")
        command = [str(PYTHON), "-X", "utf8", "-u", str(script), "--device", payload["serial"],
                   "--output", str(output), "--confirm-synthetic"]
        cwd, env = PROJECT, os.environ.copy()
    else:
        command = make_command(payload["steps"], payload["serial"], output)
        cwd, env = FIREFOX, os.environ | {"PYTHONPATH": str(FIREFOX)}
    with (output / "console.log").open("wb") as log:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        with _PROC_LOCK:
            _ACTIVE_PROCS[job["id"]] = process
        try:
            with transaction() as db:
                db.execute("UPDATE jobs SET pid = ? WHERE id = ?", (process.pid, job["id"]))
            exit_code = process.wait()
        finally:
            with _PROC_LOCK:
                _ACTIVE_PROCS.pop(job["id"], None)

    with transaction() as db:
        cur_job = db.execute("SELECT state FROM jobs WHERE id = ?", (job["id"],)).fetchone()
        was_cancel_requested = bool(cur_job and cur_job["state"] == "CANCEL_REQUESTED")

    reports = evidence.discover(output)
    if len(reports) != 1:
        if was_cancel_requested:
            return "CANCELLED", f"Run cancelled at operator request (exit code {exit_code}).", None
        return "FAILED", f"Runner exited with code {exit_code} and produced {len(reports)} result folders. Review the local console.", None
    source = evidence.normalize(reports[0], runner["id"] if runner else "firefox", active={
        "app_name": runner["name"] if runner else "Firefox",
        "device_model": props["model"], "serial": props["serial"],
        "versionCode": props["app_build"], "commit": commit,
        "device_id": payload["device_id"], "device_label": payload["device"],
        "epoch_id": payload.get("epoch_id", ""),
        "template_id": payload.get("template_id", ""),
        "template_revision": payload.get("template_revision", 0),
    })
    run_id = _save_run(source, job_id=job["id"])
    outcomes = {case["id"]: case["status"] for case in source["case_rows"]}
    if was_cancel_requested:
        return "CANCELLED", f"Run cancelled; partial output preserved ({len(outcomes)}/{len(payload['steps'])} steps).", run_id
    if runner:
        completed = exit_code == 0 and len(outcomes) == len(payload["steps"])
        reviewed = sum(value == "PASS" for value in outcomes.values())
        return ("COMPLETED" if completed else "FAILED",
                f"{len(outcomes)}/{len(payload['steps'])} attempted · {reviewed} automatic checks passed.", run_id)
    passes = sum(outcomes.get(case) == "PASS" for case in payload["steps"])
    count = len(payload["steps"])
    state = "COMPLETED" if exit_code == 0 and passes == count else "FAILED"
    return state, f"{passes}/{count} expected scenarios passed. Runner exit code {exit_code}.", run_id


def console(job_id: str) -> str:
    with transaction() as db:
        if not db.execute("SELECT 1 FROM jobs WHERE id = ?", (job_id,)).fetchone():
            raise ValueError("Job not found.")
    path = DATA / "executions" / job_id / "console.log"
    if not path.exists():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 16_384))
        return stream.read().decode("utf-8", errors="replace")


WAKE = threading.Event()
STOP = threading.Event()


def worker() -> None:
    """Execute one fixture job at a time and retain partial evidence."""
    while not STOP.is_set():
        job = _claim()
        if not job:
            WAKE.wait(4)
            WAKE.clear()
            continue
        try:
            state, detail, run_id = _execute(job)
        except Exception as err:
            state, detail, run_id = "FAILED", f"{type(err).__name__}: {err}", None
        ts = now()
        exec_map = {"COMPLETED": "completed", "FAILED": "failed", "BLOCKED": "blocked", "CANCELLED": "cancelled"}
        with transaction() as db:
            db.execute("UPDATE jobs SET state = ?, ended = ?, detail = ?, run_id = ? WHERE id = ?",
                       (state, ts, detail, run_id, job["id"]))
            db.execute(
                """UPDATE run_attempts SET execution_state = ?, ended_at = ?, run_id = COALESCE(?, run_id), summary = ?
                   WHERE job_id = ?""",
                (exec_map.get(state, state.lower()), ts, run_id, detail, job["id"]),
            )
