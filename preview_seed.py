"""Deterministic isolated synthetic database seeder for PUMA Canvas demonstration mode."""

import hashlib
import json
import sys
import uuid

import action_catalog
import evidence
import farm_domain
import migrations
import scenario_engine
import workbench as wb


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ensure_preview_db() -> None:
    """Populate an isolated preview SQLite database with realistic synthetic records."""
    wb.DATA.mkdir(parents=True, exist_ok=True)
    db_path = wb.DATA / "workbench.sqlite3"
    already_seeded = db_path.is_file()
    wb.setup()
    if already_seeded:
        with wb.transaction() as db:
            if db.execute("SELECT 1 FROM devices WHERE id = 'pf-preview-001'").fetchone():
                _ensure_preview_scenarios(action_catalog.definitions(wb.RESEARCH))
                return

    ts = "2026-11-24T12:00:00.000+00:00"
    t_earlier = "2026-11-24T09:15:00.000+00:00"
    t_epoch1 = "2026-11-18T08:30:00.000+00:00"
    t_backdated = "2026-11-24T10:05:00.000+00:00"

    # Create a real synthetic fixture file inside preview folder (hashed cleanly)
    fx_dir = wb.DATA / "fixtures"
    fx_dir.mkdir(parents=True, exist_ok=True)
    fx_file = fx_dir / "synthetic-chat-attachment.txt"
    fx_bytes = b"PUMA Canvas synthetic ground-truth fixture payload\nSequence: 001\n"
    fx_file.write_bytes(fx_bytes)
    fx_sha = _sha256_bytes(fx_bytes)

    # Create a verified sample screenshot PNG (1x1 transparent PNG) + a run report inside preview folder
    sample_dir = wb.DATA / "synthetic-runs" / "preview-run-ff-pass"
    sample_dir.mkdir(parents=True, exist_ok=True)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
        b"\x00\x00\x00\x0bIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    (sample_dir / "step-01-visit_url.png").write_bytes(png_bytes)
    (sample_dir / "results.json").write_text(json.dumps({
        "metadata": {
            "run_id": "PRV-FF-001", "app_id": "firefox", "app_package": "org.mozilla.firefox",
            "observed_app_version": "160.0.1", "supported_version": "160.0.1",
            "android_release": "13", "android_sdk": "33", "model": "Moto G32 (Synthetic)",
            "locale": "en-GB", "started_utc": "2026-11-24T11:10:00.000+00:00",
            "evidence_scope": "Synthetic preview run demonstrating expected vs observed separation.",
        },
        "scenarios": {
            "step-01-visit_url": {
                "action": "Visit URL", "expected": "Visible URL shows https://example.test/fixture",
                "status": "PASS", "utc": "2026-11-24T11:10:12.000+00:00",
                "observed": {"returned": True, "shown_url": "https://example.test/fixture"},
                "observation_code": "The selected return-value check matched.",
                "capture": "Screenshot taken",
            },
            "step-02-search": {
                "action": "Search", "expected": "Search query 'forensic-synthetic-01' renders results.",
                "status": "INCONCLUSIVE", "utc": "2026-11-24T11:10:25.000+00:00",
                "observed": {"returned": True},
                "observation_code": "The action returned. The expected result needs operator review.",
            },
        },
    }, indent=2), encoding="utf-8")

    fail_dir = wb.DATA / "synthetic-runs" / "preview-run-tg-fail"
    fail_dir.mkdir(parents=True, exist_ok=True)
    (fail_dir / "results.json").write_text(json.dumps({
        "metadata": {
            "run_id": "PRV-TG-002", "app_id": "telegram", "app_package": "org.telegram.messenger",
            "observed_app_version": "13.1.1", "supported_version": "13.1.1",
            "android_release": "13", "android_sdk": "33", "model": "Moto G32 (Synthetic)",
            "locale": "en-GB", "started_utc": "2026-11-24T11:30:00.000+00:00",
            "evidence_scope": "Synthetic failed/incomplete run showing preserved partial output.",
        },
        "scenarios": {
            "step-01-send_message": {
                "action": "Send message", "expected": "Message 'GT-PREVIEW-002' sent to Farm02 (Lab B).",
                "status": "FAIL", "utc": "2026-11-24T11:30:18.000+00:00",
                "observed": {"returned": False},
                "observation_code": "The action raised an error.",
                "error": "TimeoutError: Chat row 'Farm02 (Lab B)' not confirmed within 10s",
            },
        },
    }, indent=2), encoding="utf-8")

    norm_pass = evidence.normalize(sample_dir, "firefox", active={
        "device_id": "pf-preview-001", "device_label": "Moto G32 (Bench A)",
        "epoch_id": "ep-prv-001-2", "app_name": "Firefox",
    })
    norm_fail = evidence.normalize(fail_dir, "telegram", active={
        "device_id": "pf-preview-001", "device_label": "Moto G32 (Bench A)",
        "epoch_id": "ep-prv-001-2", "app_name": "Telegram",
    })

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        # 1. Devices
        devs = [
            ("pf-preview-001", "SYNTH-MOTO-001", "Moto G32 (Bench A)", ts, {
                "state": "offline", "transport": "USB ADB", "platform": "android", "form_factor": "physical",
                "manufacturer": "motorola", "model": "Moto G32", "android": "13", "api": "33",
                "android_build": "TPB33.1-14", "security_patch": "2024-08-05", "locale": "en-GB",
                "timezone": "Europe/London", "battery": 84, "package_scan": ts, "package_inventory_complete": True,
                "app_version": "160.0.1", "app_build": "2016000100",
                "packages": [
                    {"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1", "app_build": "2016000100", "kind": "Downloaded"},
                    {"package": "org.telegram.messenger", "name": "Telegram", "app_version": "13.1.1", "app_build": "65001", "kind": "Downloaded"},
                    {"package": "com.google.android.gm", "name": "Gmail", "app_version": "2026.11.09.1019722178.Release",
                     "app_build": "66177385", "kind": "System",
                     "change": {"previous_version": "2026.08.17.974752392.Release", "previous_build": "65000100", "observed_at": ts}},
                    {"package": "org.thoughtcrime.securesms", "name": "Signal", "app_version": "7.20.1", "app_build": "72001", "kind": "Downloaded"},
                ],
            }, "Research phone", "Primary synthetic Android 13 test handset (Preview).", {
                "asset_tag": "PF-001", "custodian": "Forensic Lab A", "location": "Bench A / Port 1",
                "purpose": "Browser & messaging ground truth", "account": "farm01@example.test",
                "vault_reference": "vault://lab/pf-001-google",
            }),
            ("pf-preview-002", "SYNTH-PIXEL-002", "Pixel 7 (Bench B)", ts, {
                "state": "device", "transport": "Wireless ADB", "platform": "android", "form_factor": "physical",
                "manufacturer": "Google", "model": "Pixel 7", "android": "15", "api": "35",
                "android_build": "AP3A.241105.008", "security_patch": "2026-11-05", "locale": "en-GB",
                "timezone": "Europe/London", "battery": 95, "package_scan": ts, "package_inventory_complete": True,
                "app_version": "160.0.1", "app_build": "2016000100",
                "packages": [
                    {"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1", "app_build": "2016000100", "kind": "Downloaded"},
                    {"package": "org.telegram.messenger", "name": "Telegram", "app_version": "13.1.1", "app_build": "65001", "kind": "Downloaded"},
                    {"package": "com.discord", "name": "Discord", "app_version": "354.12 - Stable", "app_build": "354012", "kind": "Downloaded"},
                ],
            }, "Research phone", "Counterparty messaging device for Farm02 synthetic identity.", {
                "asset_tag": "PF-002", "custodian": "Forensic Lab B", "location": "Bench B / Dock 2",
                "purpose": "Messaging counterparty & Discord testing", "account": "farm02@example.test",
                "vault_reference": "vault://lab/pf-002-google",
            }),
            ("pf-preview-003", "emulator-5560", "AVD Pixel API 35 (Virtual)", t_earlier, {
                "state": "offline", "transport": "Emulator", "platform": "android", "form_factor": "virtual",
                "manufacturer": "Google", "model": "sdk_gphone64_x86_64", "android": "15", "api": "35",
                "android_build": "AE3A.240806.005", "locale": "en-US", "timezone": "UTC",
                "battery": None, "package_scan": t_earlier, "package_inventory_complete": True,
                "packages": [
                    {"package": "com.duckduckgo.mobile.android", "name": "DuckDuckGo", "app_version": "5.304.0", "app_build": "53040000", "kind": "Downloaded"},
                ],
            }, "Virtual AVD", "Offline emulator image for DuckDuckGo loopback fixture checks.", {
                "asset_tag": "PF-003", "custodian": "Automation Runner", "location": "Localhost AVD",
                "purpose": "Loopback browser offline/emulator baselines", "account": "", "vault_reference": "",
            }),
        ]
        for did, ser, alias, seen, det, cat, notes, prof in devs:
            db.execute("INSERT OR REPLACE INTO devices VALUES (?, ?, ?, ?, ?)", (did, ser, alias, seen, json.dumps(det)))
            db.execute("INSERT OR REPLACE INTO device_assets VALUES (?, ?, ?, ?)", (did, cat, notes, seen))
            db.execute("INSERT OR REPLACE INTO device_profiles VALUES (?, ?)", (did, json.dumps(prof)))
            db.execute("INSERT OR IGNORE INTO entity_versions VALUES ('device', ?, 1, ?)", (did, seen))
            db.execute(
                """INSERT OR IGNORE INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'adb_serial', ?, 1, ?, ?, 'Synthetic preview alias')""",
                (f"al-{did}", did, ser, seen, seen),
            )

        # 2. Epochs (PF-001 has 2 epochs: historical + active post-reset!)
        db.execute(
            """INSERT OR IGNORE INTO device_epochs VALUES
               ('ep-prv-001-1', 'pf-preview-001', 1, 'Lifecycle 1 — Android 13 initial configuration',
                'Initial lab provisioning', ?, ?, 0, '13', 'TPB33.1-10', '2024-06-05', 'practitioner',
                'Pre-reset baseline epoch')""",
            (t_epoch1, t_backdated),
        )
        db.execute(
            """INSERT OR IGNORE INTO device_epochs VALUES
               ('ep-prv-001-2', 'pf-preview-001', 2, 'Lifecycle 2 — Factory reset and new account configuration',
                'Factory reset after round-1 extraction', ?, '', 1, '13', 'TPB33.1-14', '2024-08-05', 'practitioner',
                'Clean epoch for regression testing')""",
            (t_backdated,),
        )
        db.execute(
            """INSERT OR IGNORE INTO device_epochs VALUES
               ('ep-prv-002-1', 'pf-preview-002', 1, 'Lifecycle 1 — Android 15 test bench',
                'Initial setup', ?, '', 1, '15', 'AP3A.241105.008', '2026-11-05', 'practitioner', '')""",
            (t_earlier,),
        )
        db.execute(
            """INSERT OR IGNORE INTO device_epochs VALUES
               ('ep-prv-003-1', 'pf-preview-003', 1, 'Lifecycle 1 — AVD snapshot',
                'Emulator creation', ?, '', 1, '15', 'AE3A.240806.005', '', 'system', '')""",
            (t_earlier,),
        )

        # 3. Accounts & cross-device relationships
        accts = [
            ("ac-prv-001-e1-g", "pf-preview-001", "ep-prv-001-1", "primary_device", "android", "",
             "Farm01 Legacy", "farm01-old@example.test", "vault://lab/pf-001-google-old", "retired", t_epoch1),
            ("ac-prv-001-e2-g", "pf-preview-001", "ep-prv-001-2", "primary_device", "android", "",
             "Farm01 Lab A", "farm01@example.test", "vault://lab/pf-001-google", "login_confirmed", ts),
            ("ac-prv-001-e2-tg", "pf-preview-001", "ep-prv-001-2", "app_account", "android", "org.telegram.messenger",
             "Farm01", "farm01_tg", "vault://lab/tg-farm01", "login_confirmed", ts),
            ("ac-prv-001-e2-gm", "pf-preview-001", "ep-prv-001-2", "app_account", "android", "com.google.android.gm",
             "Farm01 Mail", "farm01@example.test", "vault://lab/pf-001-google", "not_checked", ""),
            ("ac-prv-002-e1-g", "pf-preview-002", "ep-prv-002-1", "primary_device", "android", "",
             "Farm02 Lab B", "farm02@example.test", "vault://lab/pf-002-google", "login_confirmed", ts),
            ("ac-prv-002-e1-tg", "pf-preview-002", "ep-prv-002-1", "app_account", "android", "org.telegram.messenger",
             "Farm02 (Lab B)", "farm02_tg", "vault://lab/tg-farm02", "login_confirmed", ts),
            ("ac-prv-002-e1-dc", "pf-preview-002", "ep-prv-002-1", "app_account", "android", "com.discord",
             "Farm02 Lab", "farm02_lab", "vault://lab/dc-farm02", "login_confirmed", ts),
        ]
        for aid, did, ep, scope, plat, pkg, disp, login, vref, st, conf in accts:
            db.execute(
                """INSERT OR IGNORE INTO accounts
                   (id, device_id, epoch_id, scope, platform, app_package, display_name, login_identifier,
                    vault_reference, status, last_confirmed_at, created_at, updated_at, version)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
                (aid, did, ep, scope, plat, pkg, disp, login, vref, st, conf, t_earlier, ts),
            )
        db.execute(
            """INSERT OR IGNORE INTO contact_bindings
               (id, owner_account_id, target_account_id, target_device_id, app_package, exact_display_name,
                target_identifier, relationship_type, verified_at, notes, created_at)
               VALUES ('cb-prv-001', 'ac-prv-001-e2-tg', 'ac-prv-002-e1-tg', 'pf-preview-002',
                       'org.telegram.messenger', 'Farm02 (Lab B)', 'farm02_tg', 'recipient', ?,
                       'Verified Telegram contact binding PF-001 -> PF-002', ?)""",
            (ts, t_earlier),
        )
        db.execute(
            """INSERT OR IGNORE INTO contact_bindings
               (id, owner_account_id, target_account_id, target_device_id, app_package, exact_display_name,
                target_identifier, relationship_type, verified_at, notes, created_at)
               VALUES ('cb-prv-002', 'ac-prv-002-e1-dc', '', 'pf-preview-001',
                       'com.discord', 'Farm01 Lab', 'farm01_lab', 'recipient', ?,
                       'Synthetic Discord peer relationship', ?)""",
            (ts, t_earlier),
        )

        # 4. Sync app installations & config fields for all preview devices
        for did, _, _, seen, det, cat, notes, prof in devs:
            farm_domain.record_discovery_for_device(db, did, det.get("transport", ""), det, seen, {
                "org.mozilla.firefox": "Firefox", "org.telegram.messenger": "Telegram",
                "com.google.android.gm": "Gmail", "com.discord": "Discord", "com.duckduckgo.mobile.android": "DuckDuckGo",
            })
            ep = migrations.ensure_device_epoch(db, did)
            farm_domain.upsert_manual_config(db, did, ep, {
                "asset_tag": prof.get("asset_tag", ""),
                "custodian": prof.get("custodian", ""),
                "location": prof.get("location", ""),
                "purpose": prof.get("purpose", ""),
                "category": cat,
                "notes": notes,
            }, seen, actor="preview_seed")
        db.execute(
            """INSERT OR IGNORE INTO app_installations
               (id, device_id, epoch_id, package, app_name, kind, version_name, version_code,
                first_observed_at, last_observed_at, compatibility_state, regression_state)
               VALUES ('ai-prv-e1-ff', 'pf-preview-001', 'ep-prv-001-1', 'org.mozilla.firefox', 'Firefox',
                       'Downloaded', '159.0.0', '2015900000', ?, ?, 'mismatch', 'none')""",
            (t_epoch1, t_epoch1),
        )

        # 5. Manual activities (including backdated + appended correction + unsupported Signal!)
        events = [
            ("ev-prv-01", "pf-preview-001", "ep-prv-001-1", t_epoch1, "+00:00", t_epoch1,
             "manual", "Analyst A", "device_prepared", "", "", "", "",
             "Initial provisioning before factory reset", "", "Device prepared and Firefox 159 tested", ""),
            ("ev-prv-02", "pf-preview-001", "ep-prv-001-2", t_backdated, "+00:00", t_earlier,
             "manual", "Analyst A", "device_reset", "", "", "", "",
             "Factory reset performed via Android Settings", "", "Wiped cleanly; started Lifecycle 2", ""),
            ("ev-prv-03", "pf-preview-001", "ep-prv-001-2", "2026-11-24T10:30:00.000+00:00", "+00:00", ts,
             "manual", "Analyst A", "message_sent", "org.thoughtcrime.securesms", "", "pf-preview-002", "",
             "Manual Signal message to PF-002 (unsupported in PUMA)", "Message appears sent on PF-001",
             "Sent 'SIG-MANUAL-01' at 10:30 UTC; timestamp backdated upon recording", ""),
            ("ev-prv-04", "pf-preview-001", "ep-prv-001-2", "2026-11-24T10:30:00.000+00:00", "+00:00", ts,
             "manual", "Analyst A", "message_sent", "org.thoughtcrime.securesms", "", "pf-preview-002", "",
             "Correction: message text was 'SIG-MANUAL-01-REV' (with delivery tick)", "Message appears sent on PF-001",
             "Single check tick observed on Signal", "ev-prv-03"),
        ]
        for eid, did, ep, occ, off, rec, src, act, atype, pkg, aid, oth, rid, summ, exp, obs, corr in events:
            db.execute(
                """INSERT OR IGNORE INTO activity_events
                   (id, device_id, epoch_id, occurred_at, occurred_tz_offset, recorded_at,
                    source, actor, activity_type, app_package, account_id, other_device_id, run_id,
                    summary, expected_result, observed_result, correction_of)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (eid, did, ep, occ, off, rec, src, act, atype, pkg, aid, oth, rid, summ, exp, obs, corr),
            )

        # 6. Seed Fixture, Templates, Runs, Missing Evidence, Reconciliation, Review Tasks
        db.execute(
            """INSERT OR IGNORE INTO fixtures VALUES
               ('fx-prv-001', 'Synthetic chat attachment', 'Text fixture for attachment testing', ?, ?, ?, 'txt', ?)""",
            (str(fx_file.resolve()), fx_sha, len(fx_bytes), ts),
        )
        for norm in (norm_pass, norm_fail):
            rid = uuid.uuid5(uuid.NAMESPACE_URL, norm["source"].lower()).hex
            db.execute(
                "INSERT OR IGNORE INTO runs VALUES (?, ?, ?, ?)",
                (rid, norm["source"], ts, json.dumps(norm, ensure_ascii=False)),
            )
            farm_domain.index_run_records(db, rid, norm, ts)

        # Inject one missing evidence artifact example for PF-001
        db.execute(
            """INSERT OR IGNORE INTO evidence_artifacts
               (id, device_id, epoch_id, run_id, filename, relative_path, absolute_path,
                evidence_type, file_size, sha256, created_at, recorded_at, source, integrity_status, last_checked_at)
               VALUES ('evd-prv-missing', 'pf-preview-001', 'ep-prv-001-2', '', 'missing-capture-example.png',
                       'missing-capture-example.png', ?, 'Screenshot', 48210, ?, ?, ?, 'manual', 'missing', ?)""",
            (str(wb.DATA / "missing-capture-example.png"), "e" * 64, t_earlier, ts, ts),
        )
        db.execute(
            """INSERT OR IGNORE INTO review_tasks
               (id, device_id, epoch_id, task_type, status, title, detail, created_at)
               VALUES ('rt-prv-evd', 'pf-preview-001', 'ep-prv-001-2', 'missing_evidence', 'pending',
                       'Evidence missing: missing-capture-example.png',
                       'Preview example showing explicit disclosure when an indexed file is absent on disk.', ?)""",
            (ts,),
        )
        db.execute(
            """INSERT OR IGNORE INTO review_tasks
               (id, device_id, epoch_id, app_package, task_type, status, title, detail, created_at)
               VALUES ('rt-prv-gmail', 'pf-preview-001', 'ep-prv-001-2', 'com.google.android.gm', 'version_drift',
                       'pending', 'Regression review: Gmail updated to 2026.11.09.1019722178.Release',
                       'Version changed from pinned 2026.08.17.974752392.Release. Re-verify or test manually.', ?)""",
            (ts,),
        )
        db.execute(
            """INSERT OR IGNORE INTO device_reconciliations
               (id, candidate_serial, candidate_transport, candidate_model, candidate_props_json,
                matched_device_ids_json, status, created_at)
               VALUES ('rec-prv-001', '0123456789ABCDEF', 'USB ADB', 'Moto G32', ?, ?, 'pending', ?)""",
            (json.dumps({"model": "Moto G32", "android": "13"}), json.dumps(["pf-preview-001"]), ts),
        )

    # Seed 2 action templates using real action definitions
    defs = action_catalog.definitions(wb.RESEARCH)
    if "firefox" in defs and not wb.templates():
        wb.save_template({
            "name": "Preview Firefox Browser + Checkpoint",
            "kind": "actions",
            "app_id": "firefox",
            "steps": [
                {"action": "visit_url", "inputs": {"url": "https://example.test/fixture"},
                 "expected": "Fixture landing page visible", "check": "true", "screenshot": True},
                {"action": "manual_checkpoint", "label": "Confirm history entry on screen",
                 "inputs": {"instruction": "Inspect Firefox history drawer and note synthetic timestamp"},
                 "expected": "Synthetic URL visible in recent history", "screenshot": False},
            ],
        })
    if "telegram" in defs:
        wb.save_template({
            "name": "Preview Telegram Relationship Message",
            "kind": "actions",
            "app_id": "telegram",
            "steps": [
                {"action": "send_message", "inputs": {"conversation": "{{contact.display}}", "message": "PUMA-GT-{{run.id}}"},
                 "expected": "Outgoing message appears in chat with recipient", "check": "manual", "screenshot": True},
            ],
        })

    _ensure_preview_scenarios(defs)


def _ensure_preview_scenarios(defs: dict) -> None:
    """Seed Infinite Canvas scenarios for the preview Load menu when absent."""
    if "firefox" in defs and "telegram" in defs and not scenario_engine.list_scenarios():
        scenario_engine.save_scenario({
            "id": "scn-prv-cross-device",
            "name": "Cross-Device Browser + Messaging Flow",
            "seed": 42,
            "nodes": [
                {
                    "id": "n-1", "kind": "action", "app_id": "firefox", "action_id": "visit_url",
                    "label": "Visit URL", "device_id": "pf-preview-001", "x": 140, "y": 190,
                    "inputs": {"url": "https://example.test/fixture"},
                    "assertions": {"check": "true", "expected": "Fixture URL loads in Firefox"},
                    "ground_truth": {"capture_screenshot": True, "record_gtl": True, "tag": "browse"},
                },
                {
                    "id": "n-2", "kind": "action", "app_id": "telegram", "action_id": "send_message",
                    "label": "Send message", "device_id": "pf-preview-001", "target_device_id": "pf-preview-002",
                    "x": 420, "y": 190,
                    "inputs": {"conversation": "Farm02 (Lab B)", "message": "PUMA-GT-{{seed}}"},
                    "assertions": {"check": "manual", "expected": "Message appears sent on PF-001"},
                    "ground_truth": {"capture_screenshot": True, "record_gtl": True, "tag": "send"},
                },
                {
                    "id": "n-3", "kind": "action", "app_id": "telegram", "action_id": "inspect_session",
                    "label": "Inspect session", "device_id": "pf-preview-002",
                    "x": 700, "y": 190,
                    "inputs": {},
                    "assertions": {"check": "manual", "expected": "Verify Farm02 session active"},
                    "ground_truth": {"capture_screenshot": True, "record_gtl": True, "tag": "verify"},
                },
            ],
            "edges": [
                {"id": "e-1", "from": "n-1", "to": "n-2", "condition": "always"},
                {"id": "e-2", "from": "n-2", "to": "n-3", "condition": "on_success"},
            ],
        })


def ensure_native_demo_db() -> None:
    """Populate an isolated Native demonstration database with strictly synthetic [SIMULATION] records."""
    wb.DATA.mkdir(parents=True, exist_ok=True)
    db_path = wb.DATA / "workbench.sqlite3"
    already_seeded = db_path.is_file()
    wb.setup()
    if already_seeded:
        with wb.transaction() as db:
            if db.execute("SELECT 1 FROM devices WHERE id = 'pf-demo-001'").fetchone():
                return

    ts = "2026-12-01T10:00:00.000+00:00"
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
        b"\x00\x00\x00\x0bIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    demo_dir = wb.DATA / "synthetic-runs" / "demo-run-001"
    demo_dir.mkdir(parents=True, exist_ok=True)
    shot_file = demo_dir / "step-01-visit_url_new_tab.png"
    shot_file.write_bytes(png_bytes)
    gtl_file = demo_dir / "puma_gtl.log"
    gtl_file.write_text("2026-12-01T10:00:02Z [SIMULATION] google_chrome.visit_url_new_tab returned\n", encoding="utf-8")
    report_file = demo_dir / "results.json"
    report_file.write_text(json.dumps({
        "metadata": {
            "run_id": "DEMO-SIM-001",
            "app_id": "google_chrome",
            "app_package": "com.android.chrome",
            "observed_app_version": "157.0.8103.80",
            "supported_version": "157.0.8103.80",
            "android_release": "13",
            "model": "Synthetic Handset A [SIMULATION]",
            "started_utc": "2026-12-01T10:00:00Z",
            "evidence_scope": "Synthetic demonstration run [SIMULATION] — no physical handset involved.",
        },
        "scenarios": {
            "step-01-visit_url_new_tab": {
                "action": "visit_url_new_tab",
                "expected": "Fixture URL loads in synthetic tab",
                "status": "INCONCLUSIVE",
                "utc": "2026-12-01T10:00:02Z",
                "observation": "Runner returned from the synthetic activity step; practitioner review pending.",
            },
        },
    }, indent=2), encoding="utf-8")

    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        demo_devs = [
            ("pf-demo-001", "SYNTH-DEMO-001", "Synthetic Handset A [SIMULATION]", {
                "state": "device", "transport": "Simulated fixture", "platform": "android", "form_factor": "virtual",
                "is_synthetic": True, "device_origin": "synthetic",
                "manufacturer": "Synthetic", "model": "Demo Android 13", "android": "13", "api": "33",
                "android_build": "SYNTH-BUILD-01", "security_patch": "2026-11-01", "locale": "en-GB",
                "timezone": "Europe/London", "battery": 100, "package_scan": ts, "package_inventory_complete": True,
                "packages": [
                    {"package": "com.android.settings", "name": "Android Settings", "app_version": "16", "kind": "System"},
                    {"package": "com.android.chrome", "name": "Google Chrome", "app_version": "157.0.8103.80", "kind": "Downloaded"},
                    {"package": "net.sourceforge.opencamera", "name": "Open Camera", "app_version": "1.56.2", "kind": "Downloaded"},
                ],
            }),
            ("pf-demo-002", "SYNTH-DEMO-002", "Synthetic Handset B [SIMULATION]", {
                "state": "device", "transport": "Simulated fixture", "platform": "android", "form_factor": "virtual",
                "is_synthetic": True, "device_origin": "synthetic",
                "manufacturer": "Synthetic", "model": "Demo Android 14", "android": "14", "api": "34",
                "android_build": "SYNTH-BUILD-02", "security_patch": "2026-11-01", "locale": "en-GB",
                "timezone": "Europe/London", "battery": 100, "package_scan": ts, "package_inventory_complete": True,
                "packages": [
                    {"package": "com.android.settings", "name": "Android Settings", "app_version": "16", "kind": "System"},
                    {"package": "com.android.chrome", "name": "Google Chrome", "app_version": "157.0.8103.80", "kind": "Downloaded"},
                ],
            }),
        ]
        for did, ser, alias, det in demo_devs:
            db.execute("INSERT OR REPLACE INTO devices VALUES (?, ?, ?, ?, ?)", (did, ser, alias, ts, json.dumps(det)))
            db.execute("INSERT OR REPLACE INTO device_assets VALUES (?, ?, ?, ?)", (did, "Synthetic fixture", "Isolated demonstration fixture [SIMULATION].", ts))
            db.execute("INSERT OR REPLACE INTO device_profiles VALUES (?, ?)", (did, json.dumps({"purpose": "Synthetic demonstration workflow [SIMULATION]"})))
            farm_domain.record_discovery_for_device(db, did, "Simulated fixture", det, ts, {
                "com.android.settings": "Android Settings",
                "com.android.chrome": "Google Chrome",
                "net.sourceforge.opencamera": "Open Camera",
            })
            migrations.ensure_device_epoch(db, did)

    defs = action_catalog.definitions(wb.RESEARCH)
    if "google_chrome" in defs and "settings" in defs and not scenario_engine.list_scenarios():
        scn = scenario_engine.save_scenario({
            "id": "scn-demo-native",
            "schema_version": 2,
            "name": "Synthetic Browser & Display Routine [SIMULATION]",
            "seed": 42,
            "defaults": {"require_app_version": True, "capture_screenshot": True, "record_gtl": True},
            "nodes": [
                {
                    "id": "demo-n1", "kind": "action", "app_id": "settings", "action_id": "get_brightness",
                    "label": "Measure brightness [SIM]", "device_id": "pf-demo-001", "x": 140, "y": 170,
                    "inputs": {},
                    "assertions": {"check": "manual", "expected": "Read synthetic brightness value"},
                },
                {
                    "id": "demo-n2", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                    "label": "Visit fixture URL [SIM]", "device_id": "pf-demo-001", "x": 520, "y": 170,
                    "inputs": {"url_string": "https://example.test/synthetic-specimen"},
                    "assertions": {"check": "manual", "expected": "Synthetic fixture URL loads in Chrome tab"},
                },
            ],
            "edges": [
                {"id": "demo-e1", "from": "demo-n1", "to": "demo-n2", "condition": "on_success"},
            ],
        })
        if "blueprints" not in sys.modules:
            import blueprints as bp_mod
        else:
            bp_mod = sys.modules["blueprints"]
        try:
            bk = bp_mod.create_book("Synthetic Demonstration Book", description="Isolated [SIMULATION] starter blueprints")
            bp_mod.save_blueprint(
                "Synthetic Display Read",
                steps=[
                    {"id": "st-1", "app_id": "settings", "action_id": "get_brightness", "label": "Get brightness", "role": "device_a", "inputs": {}},
                ],
                roles=[{"id": "device_a", "label": "Handset A", "platform": "android"}],
                exposed_params=[],
                description="Reusable Native [SIMULATION] example step",
                book_id=bk["id"],
            )
        except Exception:
            pass

        # Seed one completed synthetic execution run with captured artefact & pending practitioner review
        demo_run_id = "srun-demo-synthetic-001"
        norm_demo = evidence.normalize(demo_dir, "google_chrome", active={
            "device_id": "pf-demo-001",
            "device_label": "Synthetic Handset A [SIMULATION]",
            "app_name": "Google Chrome",
        })
        norm_rid = uuid.uuid5(uuid.NAMESPACE_URL, norm_demo["source"].lower()).hex
        demo_node_rows = [
            (
                demo_run_id, "demo-n1", "pf-demo-001", 1, "passed",
                "2026-12-01T10:00:00.000+00:00", "2026-12-01T10:00:01.000+00:00",
                "Returned (practitioner review pending)", "", norm_rid, str(gtl_file), "",
            ),
            (
                demo_run_id, "demo-n2", "pf-demo-001", 1, "passed",
                "2026-12-01T10:00:01.000+00:00", "2026-12-01T10:00:03.000+00:00",
                "Returned (practitioner review pending)", "", norm_rid, str(gtl_file), str(shot_file),
            ),
        ]
        demo_prov = {
            "demo-n1": {
                "node_id": "demo-n1", "app_id": "settings", "action_id": "get_brightness",
                "device_id": "pf-demo-001", "device_alias": "Synthetic Handset A [SIMULATION]",
                "execution_channel": "synthetic", "is_synthetic": True,
                "configuration_snapshot": {
                    "app_id": "settings", "action_id": "get_brightness",
                    "device_id": "pf-demo-001", "device_alias": "Synthetic Handset A [SIMULATION]",
                    "is_synthetic": True,
                },
                "intended_activity": {
                    "available": True,
                    "summary": "Read screen brightness using Android Settings on Synthetic Handset A [SIMULATION].",
                    "instruction": "Read screen brightness",
                    "compact": "Read screen brightness",
                    "planned_summary": "",
                    "parameter_resolutions": [],
                    "app_name": "Android Settings",
                    "device_alias": "Synthetic Handset A [SIMULATION]",
                    "account_display": "",
                    "recipient": "",
                    "scenario_revision": 1,
                    "blueprint_name": "",
                    "blueprint_revision": None,
                    "source": "recorded_attempt",
                },
            },
            "demo-n2": {
                "node_id": "demo-n2", "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                "device_id": "pf-demo-001", "device_alias": "Synthetic Handset A [SIMULATION]",
                "execution_channel": "synthetic", "is_synthetic": True,
                "configuration_snapshot": {
                    "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                    "inputs": {"url_string": "https://example.test/synthetic-specimen"},
                    "device_id": "pf-demo-001", "device_alias": "Synthetic Handset A [SIMULATION]",
                    "is_synthetic": True,
                },
                "intended_activity": {
                    "available": True,
                    "summary": "Open https://example.test/synthetic-specimen in a new tab using Google Chrome on Synthetic Handset A [SIMULATION].",
                    "instruction": "Open https://example.test/synthetic-specimen in a new tab",
                    "compact": "Visit example.test/synthetic-spec…",
                    "planned_summary": "",
                    "parameter_resolutions": [],
                    "app_name": "Google Chrome",
                    "device_alias": "Synthetic Handset A [SIMULATION]",
                    "account_display": "",
                    "recipient": "",
                    "scenario_revision": 1,
                    "blueprint_name": "",
                    "blueprint_revision": None,
                    "source": "recorded_attempt",
                },
            },
        }
        demo_fitness = {
            "execution_mode": "complete",
            "execution_channel": "synthetic",
            "is_synthetic_simulation": True,
            "verification_status": "needs_review",
            "ordered_node_ids": ["demo-n1", "demo-n2"],
            "outcome_counts": {"planned": 2, "returned": 2, "failed": 0, "skipped": 0, "inconclusive": 0, "pending": 0},
            "provenance": demo_prov,
        }
        demo_validation = {
            "ok": True,
            "execution_status": "completed_with_review",
            "issues": [],
            "warnings": [],
        }
        with wb.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "INSERT OR IGNORE INTO runs VALUES (?, ?, ?, ?)",
                (norm_rid, norm_demo["source"], ts, json.dumps(norm_demo, ensure_ascii=False)),
            )
            farm_domain.index_run_records(db, norm_rid, norm_demo, ts)
            db.execute(
                """INSERT OR IGNORE INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, ended_at, summary,
                    validation_json, log_text, fitness_json, run_ids_json)
                   VALUES (?, ?, ?, 'completed_with_review', ?, ?, ?, ?, ?, ?, ?)""",
                (
                    demo_run_id, scn["id"], scn.get("revision", 1),
                    "2026-12-01T10:00:00.000+00:00", "2026-12-01T10:00:03.000+00:00",
                    "2 returned (practitioner review pending) [SIMULATION]",
                    json.dumps(demo_validation),
                    "2026-12-01T10:00:00Z [SIMULATION] Synthetic Browser & Display Routine started\n2026-12-01T10:00:03Z [SIMULATION] 2 actions returned (practitioner review pending)\n",
                    json.dumps(demo_fitness),
                    json.dumps([norm_rid]),
                ),
            )
            for row in demo_node_rows:
                db.execute(
                    """INSERT OR IGNORE INTO scenario_node_runs
                       (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at,
                        outcome, error, run_id, gtl_log, screenshot_path)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    row,
                )

