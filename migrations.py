"""Additive SQLite migrations, backups, and backfill for PUMA Canvas."""

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = 13

LEGACY_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, source TEXT NOT NULL UNIQUE, imported TEXT NOT NULL, body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS templates (
  id TEXT NOT NULL, revision INTEGER NOT NULL, name TEXT NOT NULL, saved TEXT NOT NULL,
  steps TEXT NOT NULL, PRIMARY KEY (id, revision)
);
CREATE TABLE IF NOT EXISTS devices (
  id TEXT PRIMARY KEY, serial TEXT NOT NULL, alias TEXT NOT NULL, last_seen TEXT NOT NULL,
  details TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS device_assets (
  device_id TEXT PRIMARY KEY, category TEXT NOT NULL, notes TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS device_profiles (
  device_id TEXT PRIMARY KEY, data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS device_app_profiles (
  device_id TEXT NOT NULL, package TEXT NOT NULL, data TEXT NOT NULL,
  PRIMARY KEY (device_id, package)
);
CREATE TABLE IF NOT EXISTS run_asset_links (
  run_id TEXT PRIMARY KEY, device_id TEXT NOT NULL, linked_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, state TEXT NOT NULL, created TEXT NOT NULL, started TEXT, ended TEXT,
  payload TEXT NOT NULL, run_id TEXT, detail TEXT, pid INTEGER
);
"""

FARM_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS device_epochs (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  epoch_number INTEGER NOT NULL,
  label TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL,
  ended_at TEXT NOT NULL DEFAULT '',
  is_active INTEGER NOT NULL DEFAULT 1,
  os_version TEXT NOT NULL DEFAULT '',
  os_build TEXT NOT NULL DEFAULT '',
  security_patch TEXT NOT NULL DEFAULT '',
  created_by TEXT NOT NULL DEFAULT 'system',
  notes TEXT NOT NULL DEFAULT '',
  UNIQUE(device_id, epoch_number)
);

CREATE TABLE IF NOT EXISTS device_identifier_aliases (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  alias_type TEXT NOT NULL,
  alias_value TEXT NOT NULL,
  confirmed INTEGER NOT NULL DEFAULT 1,
  first_seen TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  notes TEXT NOT NULL DEFAULT '',
  UNIQUE(alias_type, alias_value)
);

CREATE TABLE IF NOT EXISTS discovery_snapshots (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  epoch_id TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  source TEXT NOT NULL,
  connection_state TEXT NOT NULL,
  transport TEXT NOT NULL DEFAULT '',
  os_version TEXT NOT NULL DEFAULT '',
  os_build TEXT NOT NULL DEFAULT '',
  api_level TEXT NOT NULL DEFAULT '',
  security_patch TEXT NOT NULL DEFAULT '',
  locale TEXT NOT NULL DEFAULT '',
  timezone TEXT NOT NULL DEFAULT '',
  battery INTEGER,
  summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS device_config_fields (
  device_id TEXT NOT NULL,
  epoch_id TEXT NOT NULL,
  field_key TEXT NOT NULL,
  manual_value TEXT NOT NULL DEFAULT '',
  manual_updated_at TEXT NOT NULL DEFAULT '',
  manual_actor TEXT NOT NULL DEFAULT '',
  observed_value TEXT NOT NULL DEFAULT '',
  observed_at TEXT NOT NULL DEFAULT '',
  conflict_state TEXT NOT NULL DEFAULT 'none',
  PRIMARY KEY(device_id, epoch_id, field_key)
);

CREATE TABLE IF NOT EXISTS accounts (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL DEFAULT '',
  epoch_id TEXT NOT NULL DEFAULT '',
  scope TEXT NOT NULL,
  platform TEXT NOT NULL DEFAULT 'android',
  app_package TEXT NOT NULL DEFAULT '',
  display_name TEXT NOT NULL DEFAULT '',
  login_identifier TEXT NOT NULL DEFAULT '',
  vault_reference TEXT NOT NULL DEFAULT '',
  recovery_reference TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'not_checked',
  last_confirmed_at TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS contact_bindings (
  id TEXT PRIMARY KEY,
  owner_account_id TEXT NOT NULL,
  target_account_id TEXT NOT NULL DEFAULT '',
  target_device_id TEXT NOT NULL DEFAULT '',
  target_persona_id TEXT NOT NULL DEFAULT '',
  app_package TEXT NOT NULL DEFAULT '',
  exact_display_name TEXT NOT NULL,
  target_identifier TEXT NOT NULL DEFAULT '',
  relationship_type TEXT NOT NULL DEFAULT 'recipient',
  verified_at TEXT NOT NULL DEFAULT '',
  notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_personas (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  notes TEXT NOT NULL DEFAULT '',
  default_device_id TEXT NOT NULL DEFAULT '',
  handles_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS activity_events (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  epoch_id TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  occurred_tz_offset TEXT NOT NULL DEFAULT '+00:00',
  recorded_at TEXT NOT NULL,
  source TEXT NOT NULL,
  actor TEXT NOT NULL DEFAULT 'practitioner',
  activity_type TEXT NOT NULL,
  app_package TEXT NOT NULL DEFAULT '',
  account_id TEXT NOT NULL DEFAULT '',
  other_device_id TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL,
  expected_result TEXT NOT NULL DEFAULT '',
  observed_result TEXT NOT NULL DEFAULT '',
  details_json TEXT NOT NULL DEFAULT '{}',
  evidence_refs_json TEXT NOT NULL DEFAULT '[]',
  correction_of TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS app_installations (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL,
  epoch_id TEXT NOT NULL,
  package TEXT NOT NULL,
  app_name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '',
  version_name TEXT NOT NULL DEFAULT '',
  version_code TEXT NOT NULL DEFAULT '',
  installed_at TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT '',
  first_observed_at TEXT NOT NULL,
  last_observed_at TEXT NOT NULL,
  previous_version TEXT NOT NULL DEFAULT '',
  previous_build TEXT NOT NULL DEFAULT '',
  change_detected_at TEXT NOT NULL DEFAULT '',
  compatibility_state TEXT NOT NULL DEFAULT 'unknown',
  regression_state TEXT NOT NULL DEFAULT 'none',
  UNIQUE(device_id, epoch_id, package)
);

CREATE TABLE IF NOT EXISTS review_tasks (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL DEFAULT '',
  epoch_id TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  app_package TEXT NOT NULL DEFAULT '',
  task_type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  title TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  resolved_at TEXT NOT NULL DEFAULT '',
  resolved_by TEXT NOT NULL DEFAULT '',
  resolution_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS run_attempts (
  id TEXT PRIMARY KEY,
  job_id TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  parent_attempt_id TEXT NOT NULL DEFAULT '',
  attempt_number INTEGER NOT NULL DEFAULT 1,
  device_id TEXT NOT NULL DEFAULT '',
  epoch_id TEXT NOT NULL DEFAULT '',
  template_id TEXT NOT NULL DEFAULT '',
  template_revision INTEGER NOT NULL DEFAULT 0,
  script_sha256 TEXT NOT NULL DEFAULT '',
  resolved_bindings_json TEXT NOT NULL DEFAULT '{}',
  device_snapshot_json TEXT NOT NULL DEFAULT '{}',
  execution_state TEXT NOT NULL DEFAULT 'queued',
  observation_state TEXT NOT NULL DEFAULT 'not_checked',
  review_state TEXT NOT NULL DEFAULT 'pending',
  idempotency_key TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT '',
  ended_at TEXT NOT NULL DEFAULT '',
  heartbeat_at TEXT NOT NULL DEFAULT '',
  cancel_requested_at TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS step_verifications (
  id TEXT PRIMARY KEY,
  run_id TEXT NOT NULL,
  step_id TEXT NOT NULL,
  verification_outcome TEXT NOT NULL,
  observation_method TEXT NOT NULL DEFAULT 'manual_inspection',
  observed_note TEXT NOT NULL DEFAULT '',
  actor TEXT NOT NULL DEFAULT 'practitioner',
  recorded_at TEXT NOT NULL,
  correction_of TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS evidence_artifacts (
  id TEXT PRIMARY KEY,
  device_id TEXT NOT NULL DEFAULT '',
  epoch_id TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  activity_event_id TEXT NOT NULL DEFAULT '',
  step_id TEXT NOT NULL DEFAULT '',
  filename TEXT NOT NULL,
  relative_path TEXT NOT NULL DEFAULT '',
  absolute_path TEXT NOT NULL DEFAULT '',
  evidence_type TEXT NOT NULL,
  file_size INTEGER NOT NULL DEFAULT 0,
  sha256 TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT '',
  recorded_at TEXT NOT NULL,
  source TEXT NOT NULL DEFAULT 'import',
  integrity_status TEXT NOT NULL DEFAULT 'unverified',
  last_checked_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS device_reconciliations (
  id TEXT PRIMARY KEY,
  candidate_serial TEXT NOT NULL,
  candidate_transport TEXT NOT NULL DEFAULT '',
  candidate_model TEXT NOT NULL DEFAULT '',
  candidate_props_json TEXT NOT NULL DEFAULT '{}',
  matched_device_ids_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'pending',
  created_at TEXT NOT NULL,
  resolved_at TEXT NOT NULL DEFAULT '',
  resolution_note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS fixtures (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  file_path TEXT NOT NULL DEFAULT '',
  sha256 TEXT NOT NULL DEFAULT '',
  file_size INTEGER NOT NULL DEFAULT 0,
  media_type TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_versions (
  entity_type TEXT NOT NULL,
  entity_id TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(entity_type, entity_id)
);

CREATE INDEX IF NOT EXISTS idx_events_device_epoch_time
  ON activity_events(device_id, epoch_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_run
  ON activity_events(run_id);
CREATE INDEX IF NOT EXISTS idx_accounts_device_epoch
  ON accounts(device_id, epoch_id);
CREATE INDEX IF NOT EXISTS idx_apps_device_epoch
  ON app_installations(device_id, epoch_id);
CREATE INDEX IF NOT EXISTS idx_evidence_device_run
  ON evidence_artifacts(device_id, run_id);
CREATE INDEX IF NOT EXISTS idx_review_status
  ON review_tasks(status, task_type);
CREATE INDEX IF NOT EXISTS idx_attempts_idempotency
  ON run_attempts(idempotency_key);
CREATE INDEX IF NOT EXISTS idx_attempts_device_run
  ON run_attempts(device_id, run_id);

CREATE TABLE IF NOT EXISTS scenarios (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  seed INTEGER NOT NULL DEFAULT 0,
  body TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scenario_revisions (
  scenario_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  name TEXT NOT NULL,
  body TEXT NOT NULL,
  saved_at TEXT NOT NULL,
  PRIMARY KEY(scenario_id, revision)
);

CREATE TABLE IF NOT EXISTS scenario_runs (
  id TEXT PRIMARY KEY,
  scenario_id TEXT NOT NULL,
  scenario_revision INTEGER NOT NULL,
  state TEXT NOT NULL,
  started_at TEXT NOT NULL,
  ended_at TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  validation_json TEXT NOT NULL DEFAULT '{}',
  log_text TEXT NOT NULL DEFAULT '',
  fitness_json TEXT NOT NULL DEFAULT '{}',
  run_ids_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS scenario_node_runs (
  scenario_run_id TEXT NOT NULL,
  node_id TEXT NOT NULL,
  device_id TEXT NOT NULL DEFAULT '',
  attempt INTEGER NOT NULL DEFAULT 1,
  state TEXT NOT NULL,
  started_at TEXT NOT NULL DEFAULT '',
  ended_at TEXT NOT NULL DEFAULT '',
  outcome TEXT NOT NULL DEFAULT '',
  error TEXT NOT NULL DEFAULT '',
  run_id TEXT NOT NULL DEFAULT '',
  gtl_log TEXT NOT NULL DEFAULT '',
  screenshot_path TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(scenario_run_id, node_id)
);

CREATE INDEX IF NOT EXISTS idx_scenario_runs_scn
  ON scenario_runs(scenario_id, started_at DESC);

CREATE TABLE IF NOT EXISTS scenario_tests (
  id TEXT PRIMARY KEY,
  scenario_id TEXT NOT NULL,
  scenario_revision INTEGER NOT NULL,
  fingerprint TEXT NOT NULL,
  mode TEXT NOT NULL DEFAULT 'step',
  status TEXT NOT NULL,
  current_step_index INTEGER NOT NULL DEFAULT 0,
  step_plan_json TEXT NOT NULL DEFAULT '[]',
  step_results_json TEXT NOT NULL DEFAULT '[]',
  observed_states_json TEXT NOT NULL DEFAULT '{}',
  device_snapshots_json TEXT NOT NULL DEFAULT '{}',
  confirmed_real_artifacts INTEGER NOT NULL DEFAULT 0,
  started_at TEXT NOT NULL,
  ended_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_scenario_tests_scn
  ON scenario_tests(scenario_id, started_at DESC);

CREATE TABLE IF NOT EXISTS blueprint_books (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  category TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  parent_book_id TEXT NOT NULL DEFAULT '',
  icons TEXT NOT NULL DEFAULT '[]',
  sort_order INTEGER NOT NULL DEFAULT 100,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blueprints (
  id TEXT PRIMARY KEY,
  book_id TEXT NOT NULL,
  name TEXT NOT NULL,
  version TEXT NOT NULL DEFAULT '1.0',
  revision INTEGER NOT NULL DEFAULT 1,
  content_hash TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  author TEXT NOT NULL DEFAULT 'operator',
  body TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS blueprint_revisions (
  blueprint_id TEXT NOT NULL,
  revision INTEGER NOT NULL,
  version TEXT NOT NULL,
  content_hash TEXT NOT NULL,
  body TEXT NOT NULL,
  saved_at TEXT NOT NULL,
  change_note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY(blueprint_id, revision)
);

CREATE INDEX IF NOT EXISTS idx_blueprints_book
  ON blueprints(book_id, updated_at DESC);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def backup_database(data_dir: Path, label: str = "pre-migrate") -> Path | None:
    """Create a consistent SQLite backup copy before applying migrations."""
    db_path = data_dir / "workbench.sqlite3"
    if not db_path.is_file():
        return None
    backups = data_dir / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest = backups / f"workbench-{label}-{stamp}.sqlite3"
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return dest


def ensure_device_epoch(db: sqlite3.Connection, device_id: str, *, os_version: str = "",
                        os_build: str = "", security_patch: str = "",
                        created_by: str = "system", started_at: str = "") -> str:
    """Return active epoch ID for device_id, creating Epoch 1 if absent."""
    row = db.execute(
        "SELECT id FROM device_epochs WHERE device_id = ? AND is_active = 1 ORDER BY epoch_number DESC LIMIT 1",
        (device_id,),
    ).fetchone()
    if row:
        return row["id"]
    latest = db.execute(
        "SELECT id, epoch_number FROM device_epochs WHERE device_id = ? ORDER BY epoch_number DESC LIMIT 1",
        (device_id,),
    ).fetchone()
    if latest:
        return latest["id"]
    epoch_id = f"ep-{uuid.uuid4().hex[:12]}"
    ts = started_at or _utc_now()
    db.execute(
        """INSERT INTO device_epochs
           (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, os_build, security_patch, created_by)
           VALUES (?, ?, 1, ?, ?, ?, 1, ?, ?, ?, ?)""",
        (epoch_id, device_id, "Lifecycle 1 — Initial configuration",
         "Initial device biography epoch", ts, os_version, os_build, security_patch, created_by),
    )
    return epoch_id


def _migrate_to_v1(db: sqlite3.Connection) -> None:
    """Idempotently backfill devices, accounts, apps, runs, and evidence into FARM tables."""
    ts = _utc_now()
    devices = db.execute("SELECT * FROM devices").fetchall()
    profiles_by_dev = {
        row["device_id"]: json.loads(row["data"] or "{}")
        for row in db.execute("SELECT device_id, data FROM device_profiles").fetchall()
    }
    assets_by_dev = {
        row["device_id"]: dict(row)
        for row in db.execute("SELECT * FROM device_assets").fetchall()
    }

    for dev in devices:
        dev_id = dev["id"]
        details = json.loads(dev["details"] or "{}")
        os_ver = str(details.get("android") or "")
        os_build = str(details.get("android_build") or "")
        sec_patch = str(details.get("security_patch") or "")
        epoch_id = ensure_device_epoch(
            db, dev_id, os_version=os_ver, os_build=os_build,
            security_patch=sec_patch, created_by="migration_v1", started_at=dev["last_seen"] or ts,
        )
        db.execute(
            "INSERT OR IGNORE INTO entity_versions(entity_type, entity_id, version, updated_at) VALUES ('device', ?, 1, ?)",
            (dev_id, ts),
        )
        if dev["serial"]:
            db.execute(
                """INSERT OR IGNORE INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'adb_serial', ?, 1, ?, ?, 'Migrated from devices.serial')""",
                (f"al-{uuid.uuid4().hex[:12]}", dev_id, dev["serial"], dev["last_seen"] or ts, dev["last_seen"] or ts),
            )
        has_snap = db.execute("SELECT 1 FROM discovery_snapshots WHERE device_id = ? LIMIT 1", (dev_id,)).fetchone()
        if not has_snap:
            db.execute(
                """INSERT INTO discovery_snapshots
                   (id, device_id, epoch_id, observed_at, source, connection_state, transport,
                    os_version, os_build, api_level, security_patch, locale, battery, summary_json)
                   VALUES (?, ?, ?, ?, 'migration_v1', ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"ds-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, dev["last_seen"] or ts,
                 str(details.get("state") or "unknown"), str(details.get("transport") or ""),
                 os_ver, os_build, str(details.get("api") or ""), sec_patch,
                 str(details.get("locale") or ""), details.get("battery"),
                 json.dumps({"model": details.get("model", ""), "manufacturer": details.get("manufacturer", "")})),
            )
        # Config fields from observed details & manual asset/profile
        observed_map = {
            "model": details.get("model", ""),
            "manufacturer": details.get("manufacturer", ""),
            "platform": "android",
            "form_factor": "virtual" if details.get("transport") == "Emulator" else ("physical" if details.get("transport") else ""),
            "os_version": os_ver,
            "os_build": os_build,
            "api_level": str(details.get("api") or ""),
            "security_patch": sec_patch,
            "locale": str(details.get("locale") or ""),
            "transport": str(details.get("transport") or ""),
        }
        profile = profiles_by_dev.get(dev_id, {})
        asset = assets_by_dev.get(dev_id, {})
        manual_map = {
            "asset_tag": profile.get("asset_tag", ""),
            "custodian": profile.get("custodian", ""),
            "location": profile.get("location", ""),
            "purpose": profile.get("purpose", ""),
            "vault_reference": profile.get("vault_reference", ""),
            "category": asset.get("category", ""),
            "notes": asset.get("notes", ""),
        }
        for key in set(observed_map) | set(manual_map):
            obs = str(observed_map.get(key) or "")
            man = str(manual_map.get(key) or "")
            if not obs and not man:
                continue
            db.execute(
                """INSERT OR IGNORE INTO device_config_fields
                   (device_id, epoch_id, field_key, manual_value, manual_updated_at, manual_actor,
                    observed_value, observed_at, conflict_state)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'none')""",
                (dev_id, epoch_id, key, man, asset.get("updated", ts) if man else "", "migration_v1" if man else "",
                 obs, dev["last_seen"] or ts if obs else ""),
            )
        # Primary account migration
        primary_acct = str(profile.get("account") or "").strip()
        vault_ref = str(profile.get("vault_reference") or "").strip()
        if primary_acct or vault_ref:
            exists = db.execute(
                "SELECT 1 FROM accounts WHERE device_id = ? AND epoch_id = ? AND scope = 'primary_device'",
                (dev_id, epoch_id),
            ).fetchone()
            if not exists:
                db.execute(
                    """INSERT INTO accounts
                       (id, device_id, epoch_id, scope, platform, display_name, login_identifier,
                        vault_reference, status, notes, created_at, updated_at, version)
                       VALUES (?, ?, ?, 'primary_device', 'android', ?, ?, ?, 'not_checked',
                               'Migrated from device_profiles', ?, ?, 1)""",
                    (f"ac-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, primary_acct, primary_acct, vault_ref, ts, ts),
                )
        # Installed packages migration
        for pkg in details.get("packages") or []:
            pkg_name = str(pkg.get("package") or "").strip()
            if not pkg_name:
                continue
            change = pkg.get("change") or {}
            db.execute(
                """INSERT OR IGNORE INTO app_installations
                   (id, device_id, epoch_id, package, app_name, kind, version_name, version_code,
                    installed_at, updated_at, first_observed_at, last_observed_at,
                    previous_version, previous_build, change_detected_at, compatibility_state, regression_state)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unknown', ?)""",
                (f"ai-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, pkg_name,
                 str(pkg.get("name") or pkg_name), str(pkg.get("kind") or ""),
                 str(pkg.get("app_version") or ""), str(pkg.get("app_build") or ""),
                 str(pkg.get("installed_at") or ""), str(pkg.get("updated_at") or ""),
                 str(details.get("package_scan") or dev["last_seen"] or ts),
                 str(details.get("package_scan") or dev["last_seen"] or ts),
                 str(change.get("previous_version") or ""), str(change.get("previous_build") or ""),
                 str(change.get("observed_at") or ""),
                 "review_required" if change else "none"),
            )
        # Initial activity event
        has_evt = db.execute("SELECT 1 FROM activity_events WHERE device_id = ? LIMIT 1", (dev_id,)).fetchone()
        if not has_evt:
            db.execute(
                """INSERT INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, summary, details_json)
                   VALUES (?, ?, ?, ?, '+00:00', ?, 'discovery', 'migration_v1', 'device_prepared', ?, ?)""",
                (f"ev-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, dev["last_seen"] or ts, ts,
                 f"Migrated device record: {dev['alias']}", json.dumps({"transport": details.get("transport", "")})),
            )

    # App accounts migration
    for row in db.execute("SELECT device_id, package, data FROM device_app_profiles").fetchall():
        dev_id, pkg = row["device_id"], row["package"]
        data = json.loads(row["data"] or "{}")
        epoch_id = ensure_device_epoch(db, dev_id, created_by="migration_v1")
        acct_id = None
        if data.get("account") or data.get("display"):
            existing = db.execute(
                "SELECT id FROM accounts WHERE device_id = ? AND epoch_id = ? AND app_package = ?",
                (dev_id, epoch_id, pkg),
            ).fetchone()
            if existing:
                acct_id = existing["id"]
            else:
                acct_id = f"ac-{uuid.uuid4().hex[:12]}"
                db.execute(
                    """INSERT INTO accounts
                       (id, device_id, epoch_id, scope, platform, app_package, display_name, login_identifier,
                        status, notes, created_at, updated_at, version)
                       VALUES (?, ?, ?, 'app_account', 'android', ?, ?, ?, 'not_checked',
                               'Migrated from device_app_profiles', ?, ?, 1)""",
                    (acct_id, dev_id, epoch_id, pkg, str(data.get("display") or ""),
                     str(data.get("account") or ""), ts, ts),
                )
        contacts_raw = str(data.get("contacts") or "").strip()
        if contacts_raw and acct_id:
            for line in contacts_raw.splitlines():
                cname = line.strip()
                if not cname:
                    continue
                exists = db.execute(
                    "SELECT 1 FROM contact_bindings WHERE owner_account_id = ? AND app_package = ? AND exact_display_name = ?",
                    (acct_id, pkg, cname),
                ).fetchone()
                if not exists:
                    db.execute(
                        """INSERT INTO contact_bindings
                           (id, owner_account_id, app_package, exact_display_name, relationship_type, notes, created_at)
                           VALUES (?, ?, ?, ?, 'recipient', 'Migrated from device_app_profiles', ?)""",
                        (f"cb-{uuid.uuid4().hex[:12]}", acct_id, pkg, cname, ts),
                    )

    # Runs, attempts & evidence artifacts migration
    links = {row["run_id"]: row["device_id"] for row in db.execute("SELECT run_id, device_id FROM run_asset_links")}
    serials = {row["serial"]: row["id"] for row in devices if row["serial"]}
    for row in db.execute("SELECT * FROM runs").fetchall():
        run_id = row["id"]
        body = json.loads(row["body"] or "{}")
        dev_id = body.get("device_id") or links.get(run_id) or serials.get(body.get("serial", ""), "")
        epoch_id = ensure_device_epoch(db, dev_id, created_by="migration_v1") if dev_id else ""
        has_attempt = db.execute("SELECT 1 FROM run_attempts WHERE run_id = ? LIMIT 1", (run_id,)).fetchone()
        if not has_attempt:
            cases = body.get("case_rows") or []
            fails = sum(c.get("status") == "FAIL" for c in cases)
            inconc = sum(c.get("status") in {"INCONCLUSIVE", "BLOCKED", "UNKNOWN"} for c in cases)
            obs_state = "not_checked" if (not cases or inconc) else ("not_confirmed" if fails else "confirmed")
            rev_state = "pending" if (fails or inconc or not cases) else "pending"
            db.execute(
                """INSERT INTO run_attempts
                   (id, run_id, attempt_number, device_id, epoch_id, template_revision,
                    execution_state, observation_state, review_state, started_at, ended_at, summary)
                   VALUES (?, ?, 1, ?, ?, 0, 'completed', ?, ?, ?, ?, ?)""",
                (f"ra-{uuid.uuid4().hex[:12]}", run_id, dev_id, epoch_id, obs_state, rev_state,
                 str(body.get("started") or row["imported"]), str(body.get("ended") or ""),
                 f"Migrated imported run ({len(cases)} scenario rows)"),
            )
            if fails or inconc:
                db.execute(
                    """INSERT OR IGNORE INTO review_tasks
                       (id, device_id, epoch_id, run_id, task_type, status, title, detail, created_at)
                       VALUES (?, ?, ?, ?, 'run_review', 'pending', ?, ?, ?)""",
                    (f"rt-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, run_id,
                     f"Review {body.get('app_name', 'Run')} ({body.get('run_label', run_id[:8])})",
                     f"{fails} failed, {inconc} needing review/unknown.", ts),
                )
        for art in body.get("artifacts") or []:
            abs_path = str(art.get("path") or "")
            fname = str(art.get("name") or "")
            if not fname:
                continue
            exists = db.execute(
                "SELECT 1 FROM evidence_artifacts WHERE run_id = ? AND filename = ?",
                (run_id, fname),
            ).fetchone()
            if not exists:
                db.execute(
                    """INSERT INTO evidence_artifacts
                       (id, device_id, epoch_id, run_id, filename, relative_path, absolute_path,
                        evidence_type, file_size, sha256, created_at, recorded_at, source, integrity_status)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'run_import', 'unverified')""",
                    (f"evd-{uuid.uuid4().hex[:12]}", dev_id, epoch_id, run_id, fname, fname, abs_path,
                     str(art.get("kind") or "File"), int(art.get("size") or 0),
                     str(art.get("sha256") or ""), str(body.get("started") or row["imported"]),
                     row["imported"]),
                )

    db.execute(
        "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
        (1, "v1_puma_farm_device_biography", ts),
    )
    db.execute("PRAGMA user_version = 1")


def apply_migrations(db: sqlite3.Connection) -> int:
    """Create baseline + FARM tables and apply any pending migrations atomically."""
    db.executescript(LEGACY_SCHEMA)
    db.executescript(FARM_SCHEMA)
    current = db.execute("PRAGMA user_version").fetchone()[0]
    if current < 1:
        _migrate_to_v1(db)
        current = 1
    if current < 2:
        ts = _utc_now()
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (2, "v2_infinite_canvas_scenarios", ts),
        )
        db.execute("PRAGMA user_version = 2")
        current = 2
    if current < 3:
        ts = _utc_now()
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (3, "v3_state_aware_physical_tests", ts),
        )
        db.execute("PRAGMA user_version = 3")
        current = 3
    if current < 4:
        ts = _utc_now()
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (4, "v4_factorio_blueprints", ts),
        )
        db.execute("PRAGMA user_version = 4")
        current = 4
    if current < 5:
        ts = _utc_now()
        cols = {r[1] for r in db.execute("PRAGMA table_info(blueprint_books)").fetchall()}
        if "parent_book_id" not in cols:
            db.execute("ALTER TABLE blueprint_books ADD COLUMN parent_book_id TEXT NOT NULL DEFAULT ''")
        if "icons" not in cols:
            db.execute("ALTER TABLE blueprint_books ADD COLUMN icons TEXT NOT NULL DEFAULT '[]'")
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (5, "v5_factorio_library_icons_and_nesting", ts),
        )
        db.execute("PRAGMA user_version = 5")
        current = 5
    if current < 6:
        cols = {row[1] for row in db.execute("PRAGMA table_info(step_verifications)")}
        for column in ("attempt_id", "subject_sha256", "observer_kind", "artifact_id", "artifact_sha256"):
            if column not in cols:
                db.execute(f"ALTER TABLE step_verifications ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        # Legacy summary fields mixed return checks and operator claims. Keep the
        # original verification rows as audit history without granting them scope.
        db.execute("UPDATE run_attempts SET observation_state='not_checked', review_state='pending' WHERE run_id != ''")
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version, name, applied_at) VALUES (?, ?, ?)",
            (6, "v6_scoped_verification", _utc_now()),
        )
        db.execute("PRAGMA user_version = 6")
        current = 6
    if current < 7:
        cols = {row[1] for row in db.execute("PRAGMA table_info(scenario_tests)")}
        if "ownership_fences_json" not in cols:
            db.execute("ALTER TABLE scenario_tests ADD COLUMN ownership_fences_json TEXT NOT NULL DEFAULT '{}'")
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version,name,applied_at) VALUES (7,'v7_paused_step_ownership',?)",
            (_utc_now(),),
        )
        db.execute("PRAGMA user_version = 7")
        current = 7
    if current < 8:
        cols = {row[1] for row in db.execute("PRAGMA table_info(contact_bindings)")}
        if "target_persona_id" not in cols:
            db.execute("ALTER TABLE contact_bindings ADD COLUMN target_persona_id TEXT NOT NULL DEFAULT ''")
        db.execute(
            """CREATE TABLE IF NOT EXISTS test_personas (
                 id TEXT PRIMARY KEY,
                 name TEXT NOT NULL UNIQUE,
                 notes TEXT NOT NULL DEFAULT '',
                 default_device_id TEXT NOT NULL DEFAULT '',
                 handles_json TEXT NOT NULL DEFAULT '{}',
                 created_at TEXT NOT NULL,
                 updated_at TEXT NOT NULL,
                 version INTEGER NOT NULL DEFAULT 1
               )"""
        )
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version,name,applied_at) VALUES (8,'v8_test_personas_and_contact_targets',?)",
            (_utc_now(),),
        )
        db.execute("PRAGMA user_version = 8")
        current = 8
    if current < 9:
        db.execute("""CREATE TABLE IF NOT EXISTS test_device_pledges (
            id INTEGER PRIMARY KEY,
            device_id TEXT NOT NULL,
            epoch_id TEXT NOT NULL,
            serial_sha256 TEXT NOT NULL,
            discovery_snapshot_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            actor_kind TEXT NOT NULL)""")
        db.execute("""CREATE INDEX IF NOT EXISTS test_device_pledge_scope
                      ON test_device_pledges (device_id, epoch_id, serial_sha256)""")
        db.execute("INSERT INTO schema_migrations VALUES (9,'v9_test_device_pledges',?)", (_utc_now(),))
        db.execute("PRAGMA user_version = 9")
        current = 9
    if current < 10:
        cols = {row[1] for row in db.execute("PRAGMA table_info(test_device_pledges)")}
        if "record_kind" not in cols:
            db.execute("ALTER TABLE test_device_pledges ADD COLUMN record_kind TEXT NOT NULL DEFAULT 'pledge'")
        db.execute("INSERT INTO schema_migrations VALUES (10,'v10_test_device_pledge_revocation',?)", (_utc_now(),))
        db.execute("PRAGMA user_version = 10")
        current = 10
    if current < 11:
        sv_cols = {row[1] for row in db.execute("PRAGMA table_info(step_verifications)").fetchall()}
        if "handset_context_json" not in sv_cols:
            db.execute("ALTER TABLE step_verifications ADD COLUMN handset_context_json TEXT NOT NULL DEFAULT '{}'")
        db.execute("CREATE INDEX IF NOT EXISTS handset_check_scope ON step_verifications(run_id,observer_kind,attempt_id)")
        for operation in ("UPDATE", "DELETE"):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS handset_check_no_{operation.lower()} BEFORE {operation} ON step_verifications
                WHEN OLD.observer_kind='handset_observer' BEGIN SELECT RAISE(ABORT,'Handset checks are append only'); END""")
        db.execute("INSERT OR REPLACE INTO schema_migrations VALUES (11,'v11_scoped_phone_observations',?)", (_utc_now(),))
        db.execute("PRAGMA user_version = 11")
        current = 11
    if current < 12:
        db.execute("""CREATE TABLE IF NOT EXISTS journal_entries (
            id TEXT PRIMARY KEY,
            seq INTEGER NOT NULL,
            entry_kind TEXT NOT NULL,
            device_id TEXT NOT NULL DEFAULT '',
            device_label TEXT NOT NULL DEFAULT '',
            device_epoch_id TEXT NOT NULL DEFAULT '',
            scenario_id TEXT NOT NULL DEFAULT '',
            scenario_name TEXT NOT NULL DEFAULT '',
            scenario_revision INTEGER NOT NULL DEFAULT 0,
            scenario_run_id TEXT NOT NULL DEFAULT '',
            run_id TEXT NOT NULL DEFAULT '',
            node_id TEXT NOT NULL DEFAULT '',
            attempt_index INTEGER NOT NULL DEFAULT 1,
            session_id TEXT NOT NULL DEFAULT '',
            session_name TEXT NOT NULL DEFAULT '',
            app_id TEXT NOT NULL DEFAULT '',
            app_name TEXT NOT NULL DEFAULT '',
            app_package TEXT NOT NULL DEFAULT '',
            app_version TEXT NOT NULL DEFAULT '',
            action_id TEXT NOT NULL DEFAULT '',
            action_label TEXT NOT NULL DEFAULT '',
            intended_activity TEXT NOT NULL DEFAULT '',
            parameters_json TEXT NOT NULL DEFAULT '{}',
            data_direction TEXT NOT NULL DEFAULT 'local',
            counterparty_device_id TEXT NOT NULL DEFAULT '',
            counterparty_device_label TEXT NOT NULL DEFAULT '',
            started_at TEXT NOT NULL DEFAULT '',
            finished_at TEXT NOT NULL DEFAULT '',
            duration_ms INTEGER NOT NULL DEFAULT 0,
            run_outcome TEXT NOT NULL DEFAULT '',
            exit_code INTEGER,
            practitioner_outcome TEXT NOT NULL DEFAULT 'unreviewed',
            practitioner_note TEXT NOT NULL DEFAULT '',
            practitioner_reviewed_at TEXT NOT NULL DEFAULT '',
            evidence_refs_json TEXT NOT NULL DEFAULT '[]',
            amends_entry_id TEXT NOT NULL DEFAULT '',
            amendment_reason TEXT NOT NULL DEFAULT '',
            source_key TEXT NOT NULL DEFAULT '',
            recorded_at TEXT NOT NULL,
            ledger_hash TEXT NOT NULL DEFAULT ''
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_started ON journal_entries(started_at, seq)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_device ON journal_entries(device_id, started_at)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_srun ON journal_entries(scenario_run_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_session ON journal_entries(session_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_amends ON journal_entries(amends_entry_id)")
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_journal_entries_source_key "
            "ON journal_entries(source_key) WHERE source_key != ''"
        )
        db.execute("INSERT OR REPLACE INTO schema_migrations(version,name,applied_at) VALUES (12,'v12_append_only_journal',?)", (_utc_now(),))
        db.execute("PRAGMA user_version = 12")
        current = 12
    if current < 13:
        ts = _utc_now()
        je_cols = {row[1] for row in db.execute("PRAGMA table_info(journal_entries)").fetchall()}
        v13_cols = (
            ("root_entry_id", "TEXT NOT NULL DEFAULT ''"),
            ("supersedes_entry_id", "TEXT NOT NULL DEFAULT ''"),
            ("revision_n", "INTEGER NOT NULL DEFAULT 1"),
            ("truth_domain", "TEXT NOT NULL DEFAULT 'execution_reported'"),
            ("origin_class", "TEXT NOT NULL DEFAULT 'automated_synthesis'"),
            ("expected_artifact", "TEXT NOT NULL DEFAULT ''"),
            ("media_descriptor", "TEXT NOT NULL DEFAULT ''"),
            ("relations_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("retracted", "INTEGER NOT NULL DEFAULT 0"),
            ("retraction_reason", "TEXT NOT NULL DEFAULT ''"),
        )
        for col_name, col_def in v13_cols:
            if col_name not in je_cols:
                db.execute(f"ALTER TABLE journal_entries ADD COLUMN {col_name} {col_def}")
        # Backfill pre-existing v12 rows BEFORE creating append-only triggers.
        db.execute(
            "UPDATE journal_entries "
            "SET root_entry_id = CASE WHEN amends_entry_id != '' THEN amends_entry_id ELSE id END "
            "WHERE root_entry_id = ''"
        )
        db.execute(
            "UPDATE journal_entries "
            "SET origin_class = CASE entry_kind "
            "WHEN 'manual_activity' THEN 'manual_observation' "
            "WHEN 'lifecycle_event' THEN 'system_audit' "
            "ELSE 'automated_synthesis' END "
            "WHERE origin_class = 'automated_synthesis' AND entry_kind IN ('manual_activity', 'lifecycle_event')"
        )
        db.execute(
            "UPDATE journal_entries "
            "SET truth_domain = CASE entry_kind "
            "WHEN 'manual_activity' THEN 'observed' "
            "WHEN 'amendment' THEN 'reviewed' "
            "ELSE 'execution_reported' END "
            "WHERE entry_kind IN ('manual_activity', 'amendment')"
        )
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_root ON journal_entries(root_entry_id, revision_n)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_journal_entries_supersedes ON journal_entries(supersedes_entry_id)")
        # SQLite append-only triggers (ported from farm/db.py).
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_journal_entries_no_update
               BEFORE UPDATE ON journal_entries
               BEGIN
                 SELECT RAISE(ABORT, 'Journal entries are append-only; record a superseding revision instead.');
               END"""
        )
        db.execute(
            """CREATE TRIGGER IF NOT EXISTS trg_journal_entries_no_delete
               BEFORE DELETE ON journal_entries
               BEGIN
                 SELECT RAISE(ABORT, 'Journal entries cannot be deleted; record a tombstone revision instead.');
               END"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS journal_entry_time_index (
                 entry_id TEXT PRIMARY KEY,
                 occurred_at_us INTEGER NOT NULL
               )"""
        )
        db.execute(
            "CREATE INDEX IF NOT EXISTS idx_journal_time_us ON journal_entry_time_index(occurred_at_us)"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS journal_relationships (
                 id TEXT PRIMARY KEY,
                 from_entry_id TEXT NOT NULL,
                 to_entry_id TEXT NOT NULL,
                 relation_type TEXT NOT NULL,
                 note TEXT NOT NULL DEFAULT '',
                 created_by TEXT NOT NULL DEFAULT 'practitioner',
                 created_at TEXT NOT NULL
               )"""
        )
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_journal_rel_unique "
            "ON journal_relationships(from_entry_id, to_entry_id, relation_type)"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS journal_workspace_state (
                 id INTEGER PRIMARY KEY CHECK (id = 1),
                 record_scope TEXT NOT NULL DEFAULT 'effective_only',
                 where_clause TEXT NOT NULL DEFAULT '',
                 sort_spec_json TEXT NOT NULL DEFAULT '[{"col":"started_at","dir":"desc"}]',
                 hidden_columns_json TEXT NOT NULL DEFAULT '[]',
                 density TEXT NOT NULL DEFAULT 'clean',
                 theme TEXT NOT NULL DEFAULT 'auto',
                 hover_preview INTEGER NOT NULL DEFAULT 1,
                 show_system_audit INTEGER NOT NULL DEFAULT 0,
                 sort_mode TEXT NOT NULL DEFAULT 'physical',
                 inspector_open INTEGER NOT NULL DEFAULT 0,
                 inspector_tab TEXT NOT NULL DEFAULT 'record',
                 updated_at TEXT NOT NULL
               )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS journal_saved_filters (
                 id TEXT PRIMARY KEY,
                 name TEXT NOT NULL,
                 record_scope TEXT NOT NULL DEFAULT 'effective_only',
                 where_clause TEXT NOT NULL DEFAULT '',
                 sort_spec_json TEXT NOT NULL DEFAULT '[]',
                 created_at TEXT NOT NULL
               )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS journal_query_history (
                 id INTEGER PRIMARY KEY AUTOINCREMENT,
                 where_clause TEXT NOT NULL DEFAULT '',
                 summary_label TEXT NOT NULL DEFAULT '',
                 state_json TEXT NOT NULL DEFAULT '{}',
                 created_at TEXT NOT NULL
               )"""
        )
        has_sess = db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='canvas_recording_sessions'"
        ).fetchone()
        if has_sess:
            sess_cols = {row[1] for row in db.execute("PRAGMA table_info(canvas_recording_sessions)").fetchall()}
            if "dataset_purpose" not in sess_cols:
                db.execute(
                    "ALTER TABLE canvas_recording_sessions "
                    "ADD COLUMN dataset_purpose TEXT NOT NULL DEFAULT 'actions_exploratory'"
                )
            if "environment_snapshot_json" not in sess_cols:
                db.execute(
                    "ALTER TABLE canvas_recording_sessions "
                    "ADD COLUMN environment_snapshot_json TEXT NOT NULL DEFAULT '{}'"
                )
        db.execute(
            "INSERT OR REPLACE INTO schema_migrations(version,name,applied_at) "
            "VALUES (13,'v13_openval_gtd_journal_backend',?)",
            (ts,),
        )
        db.execute("PRAGMA user_version = 13")
        current = 13
    from puma_canvas import library_service, observer_store, version_policy
    library_service.ensure_schema(db)
    version_policy.ensure_schema(db)
    observer_store.ensure_schema(db)
    return current


migrate = apply_migrations
