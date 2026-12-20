"""Tests for PUMA Canvas 0.7.0-beta.2 Journal scale, rapid manual workflow, and Quick Record."""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import subprocess
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from openpyxl import load_workbook

import export
import journal_query
import journal_store
import session_recorder
import workbench as wb

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"


def _make_isolated_data(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-v070-b2-test-")
    old_data = wb.DATA
    wb.DATA = Path(tmp.name).resolve()
    wb.setup()

    def _cleanup() -> None:
        wb.DATA = old_data
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(device_id: str, serial: str, alias: str, *, model: str = "moto g32") -> None:
    details = {
        "platform": "android",
        "model": model,
        "manufacturer": "Motorola",
        "android_version": "13",
        "timezone": "Europe/London",
        "clock_offset_ms": 2500,
        "clock_source": "adb",
        "clock_observed_utc": "2026-12-20T09:00:00.000Z",
        "state": "device",
        "transport": "USB ADB",
    }
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, serial, alias, "2026-12-20T09:00:00.000Z", json.dumps(details)),
        )
        db.execute(
            """INSERT OR REPLACE INTO device_epochs (
                 id, device_id, epoch_number, label, reason, started_at, is_active,
                 os_version, os_build, security_patch, created_by
               ) VALUES (?, ?, 1, 'Initial', 'Test seed', '2026-12-20T09:00:00.000Z', 1, '13', '', '', 'practitioner')""",
            (f"ep-{device_id[:8]}", device_id),
        )


def _bulk_seed_journal_entries(n_rows: int, devices: list[tuple[str, str]]) -> None:
    apps = [
        ("whatsapp", "WhatsApp", "com.whatsapp"),
        ("chrome", "Chrome", "com.android.chrome"),
        ("photos", "Photos", "com.google.android.apps.photos"),
        ("messages", "Messages", "com.google.android.apps.messaging"),
    ]
    outcomes = ["confirmed", "partial", "failed", "unable_to_confirm", "unreviewed"]
    base_dt = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    with wb.transaction() as db:
        journal_store.ensure_schema(db)
        entry_rows = []
        time_rows = []
        n_amend = n_rows // 20
        n_base = n_rows - n_amend
        for i in range(1, n_base + 1):
            did, dlabel = devices[i % len(devices)]
            cdid, cdlabel = devices[(i + 1) % len(devices)]
            app_id, app_name, app_pkg = apps[i % len(apps)]
            p_out = outcomes[i % len(outcomes)]
            dt = base_dt + timedelta(seconds=i * 5)
            ts = dt.isoformat(timespec="milliseconds")
            delta = dt - epoch
            occ_us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
            eid = f"je-s-{i:06d}"
            note = "UniqueScaleNeedle42" if i == n_base // 2 else (f"Note {i}" if i % 4 == 0 else "")
            entry_rows.append((
                eid, i, "manual_activity",
                did, dlabel, f"ep-{did[:8]}",
                "", "", 0, "", "", "", 1,
                "sess-scale-1" if i % 2 == 0 else "", "Scale Session" if i % 2 == 0 else "",
                app_id, app_name, app_pkg, "2.26.1",
                "manual_activity", f"Manual step {i}", f"Manual step {i}", "{}",
                "outbound" if i % 2 == 0 else "local", cdid, cdlabel,
                ts, ts, 0,
                "manual", None,
                p_out, note, ts if p_out != "unreviewed" else "",
                "[]", "", "",
                "", ts, f"{i:064x}",
                eid, "", 1,
                "observed", "manual_observation", "", "",
                "[]", 0, "",
            ))
            time_rows.append((eid, occ_us))
        for k in range(1, n_amend + 1):
            seq = n_base + k
            target_i = k * 15
            root_id = f"je-s-{target_i:06d}"
            did, dlabel = devices[target_i % len(devices)]
            cdid, cdlabel = devices[(target_i + 1) % len(devices)]
            app_id, app_name, app_pkg = apps[target_i % len(apps)]
            dt = base_dt + timedelta(seconds=target_i * 5)
            ts = dt.isoformat(timespec="milliseconds")
            rec_ts = (base_dt + timedelta(seconds=seq * 5)).isoformat(timespec="milliseconds")
            delta = dt - epoch
            occ_us = (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds
            eid = f"je-sa-{k:06d}"
            entry_rows.append((
                eid, seq, "amendment",
                did, dlabel, f"ep-{did[:8]}",
                "", "", 0, "", "", "", 1,
                "sess-scale-1" if target_i % 2 == 0 else "", "Scale Session" if target_i % 2 == 0 else "",
                app_id, app_name, app_pkg, "2.26.1",
                "manual_activity", f"Amended step {target_i}", f"Amended step {target_i}", "{}",
                "outbound" if target_i % 2 == 0 else "local", cdid, cdlabel,
                ts, ts, 0,
                "manual", None,
                "confirmed", f"Revised note {k}", rec_ts,
                "[]", root_id, "Inline amendment",
                "", rec_ts, f"{seq:064x}",
                root_id, root_id, 2,
                "reviewed", "manual_observation", "", "",
                "[]", 0, "",
            ))
            time_rows.append((eid, occ_us))
        db.executemany(
            """INSERT INTO journal_entries (
                 id, seq, entry_kind,
                 device_id, device_label, device_epoch_id,
                 scenario_id, scenario_name, scenario_revision, scenario_run_id, run_id, node_id, attempt_index,
                 session_id, session_name,
                 app_id, app_name, app_package, app_version,
                 action_id, action_label, intended_activity, parameters_json,
                 data_direction, counterparty_device_id, counterparty_device_label,
                 started_at, finished_at, duration_ms,
                 run_outcome, exit_code,
                 practitioner_outcome, practitioner_note, practitioner_reviewed_at,
                 evidence_refs_json, amends_entry_id, amendment_reason,
                 source_key, recorded_at, ledger_hash,
                 root_entry_id, supersedes_entry_id, revision_n,
                 truth_domain, origin_class, expected_artifact, media_descriptor,
                 relations_json, retracted, retraction_reason
               ) VALUES (""" + ",".join("?" for _ in range(50)) + ")",
            entry_rows,
        )
        db.executemany(
            "INSERT INTO journal_entry_time_index(entry_id, occurred_at_us) VALUES (?, ?)",
            time_rows,
        )


class TestManualDatasetLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.dev_a = "aaaa" * 16
        self.dev_b = "bbbb" * 16
        _seed_device(self.dev_a, "SN-MAN-A", "Alice Moto")
        _seed_device(self.dev_b, "SN-MAN-B", "Bob Pixel", model="Pixel 7")

    def test_full_manual_only_dataset_lifecycle_and_exports(self) -> None:
        # 1. Create named recording session / dataset.
        session = session_recorder.start_session(name="Manual Field Run 01")
        sess_id = session["id"]
        journal_store.update_session_gtd_metadata(sess_id, {"dataset_purpose": "ground_truth_validation"})

        # 2. Rapid consecutive entries on Phone A / WhatsApp.
        e1 = journal_store.add_manual_entry({
            "device_id": self.dev_a,
            "session_id": sess_id,
            "app_name": "WhatsApp",
            "activity": "Opened WhatsApp thread",
            "note": "Baseline screen checked",
            "started_at": "2026-12-20T10:01:00.000Z",
        })
        e2 = journal_store.add_manual_entry({
            "device_id": self.dev_a,
            "session_id": sess_id,
            "app_name": "WhatsApp",
            "activity": "Sent message to Bob",
            "note": "Single tick visible",
            "started_at": "2026-12-20T10:02:00.000Z",
        })

        # 3. Switch phone and app (Phone B / Photos) + explicit unassigned entry while session is live.
        e3 = journal_store.add_manual_entry({
            "device_id": self.dev_b,
            "session_id": sess_id,
            "app_name": "Photos",
            "activity": "Took photo of desk lamp",
            "started_at": "2026-12-20T10:03:00.000Z",
        })
        e_unassigned = journal_store.add_manual_entry({
            "device_id": self.dev_b,
            "app_name": "Chrome",
            "activity": "Scratch browser check",
            "unassign_session": True,
            "started_at": "2026-12-20T10:03:30.000Z",
        })
        self.assertEqual(e_unassigned["session_id"], "")
        self.assertEqual(e_unassigned["session_name"], "")

        # 4. Retrospective entry (distinct occurred_at vs recorded_at, before e1).
        past_iso = "2026-12-20T09:50:00.000Z"
        e_retro = journal_store.add_manual_entry({
            "device_id": self.dev_b,
            "session_id": sess_id,
            "app_name": "Messages",
            "activity": "Received confirmation SMS",
            "occurred_at": past_iso,
            "note": "Logged after completing walk-through",
        })
        self.assertTrue(e_retro["retrospective"])
        self.assertEqual(e_retro["occurred_at"], past_iso)
        self.assertNotEqual(e_retro["occurred_at"], e_retro["recorded_at"])

        # 5. Inline amendment increments revision_n without altering original row.
        am = journal_store.amend_entry(
            e2["id"],
            {
                "practitioner_note": "Double tick visible after 3 seconds",
                "reason": "Inline notes edit",
                "expected_revision": 1,
            },
        )
        self.assertEqual(am["revision_n"], 2)
        self.assertEqual(am["supersedes_entry_id"], e2["id"])

        # 6. Practitioner verdict increments revision_n again.
        verdict = journal_store.set_practitioner_outcome(
            e2["id"],
            {
                "practitioner_outcome": "confirmed",
                "note": "Verified on both devices",
                "expected_revision": 2,
            },
        )
        self.assertEqual(verdict["revision_n"], 3)
        self.assertEqual(verdict["practitioner_outcome"], "confirmed")

        # Verify original row remains completely untouched in SQLite and append-only triggers hold.
        with wb.transaction() as db:
            orig_row = db.execute("SELECT practitioner_outcome, practitioner_note, revision_n FROM journal_entries WHERE id = ?", (e2["id"],)).fetchone()
            self.assertEqual(orig_row["practitioner_outcome"], "unreviewed")
            self.assertEqual(orig_row["practitioner_note"], "Single tick visible")
            self.assertEqual(orig_row["revision_n"], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE journal_entries SET practitioner_note = 'tamper' WHERE id = ?", (e2["id"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM journal_entries WHERE id = ?", (e2["id"],))

        # 7. Chronological query & app-grouped query.
        chron = journal_store.query_entries({
            "record_scope": "effective_only",
            "where_clause": f"session_id = '{sess_id}'",
            "sort_spec": [{"col": "started_at", "dir": "asc"}],
            "record_history": False,
        })
        self.assertEqual(chron["filtered_total"], 4)
        self.assertEqual(
            [r["root_entry_id"] for r in chron["rows"]],
            [e_retro["id"], e1["id"], e2["id"], e3["id"]],
        )
        app_grouped = journal_store.query_entries({
            "record_scope": "effective_only",
            "where_clause": f"session_id = '{sess_id}' AND app_name = 'WhatsApp'",
            "record_history": False,
        })
        self.assertEqual(app_grouped["filtered_total"], 2)
        e2_eff = next(r for r in app_grouped["rows"] if r["root_entry_id"] == e2["id"])
        self.assertEqual(e2_eff["effective_practitioner_outcome"], "confirmed")
        self.assertEqual(e2_eff["latest_revision_n"], 3)

        # Verify SQL-computed session counts match (4 assigned, unassigned excluded).
        sess_map = {s["id"]: s for s in chron["known_sessions"]}
        self.assertEqual(sess_map[sess_id]["entry_count"], 4)
        self.assertEqual(sess_map[sess_id]["dataset_purpose"], "ground_truth_validation")

        # 8. Excel + HTML + ZIP export reconciliation for session scope.
        xlsx_name, xlsx_mime, xlsx_bytes = export.export_journal_bundle(
            scope="session", session_id=sess_id, formats=["xlsx"], tz_name="Europe/London"
        )
        self.assertTrue(xlsx_name.endswith(".xlsx"))
        self.assertIn("spreadsheetml", xlsx_mime)
        book = load_workbook(io.BytesIO(xlsx_bytes))
        ws_act = book["Journal Activities"]
        act_rows = [ws_act.cell(r, 1).value for r in range(5, ws_act.max_row + 1) if ws_act.cell(r, 1).value is not None]
        self.assertEqual(len(act_rows), 4)
        ws_am = book["Amendments"]
        am_rows = [ws_am.cell(r, 1).value for r in range(5, ws_am.max_row + 1) if ws_am.cell(r, 1).value is not None]
        self.assertEqual(len(am_rows), 2)

        _, _, html_bytes = export.export_journal_bundle(
            scope="session", session_id=sess_id, formats=["html_dossier"], tz_name="Europe/London"
        )
        html_txt = html_bytes.decode("utf-8")
        self.assertIn("Sent message to Bob", html_txt)
        self.assertIn("Verified on both devices", html_txt)
        self.assertNotIn("Scratch browser check", html_txt)

        _, zip_mime, zip_bytes = export.export_journal_bundle(
            scope="session", session_id=sess_id, formats=["package"], tz_name="Europe/London"
        )
        self.assertEqual(zip_mime, "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            for req in ("journal.xlsx", "journal.csv", "journal.jsonl", "manifest.json", "gtd-dossier.html", "SHA256SUMS.txt"):
                self.assertIn(req, names)
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest["included_count"], 4)
            self.assertEqual(manifest["excluded_count"], 1)
            self.assertEqual(manifest["total_matching_dataset"], 5)
            # Verify SHA256SUMS.txt agrees with every listed member in the archive.
            sums_lines = [
                ln.strip() for ln in zf.read("SHA256SUMS.txt").decode("utf-8").splitlines() if ln.strip()
            ]
            for line in sums_lines:
                expected_hex, member = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(zf.read(member)).hexdigest(), expected_hex)


class TestJournalScaleAndIndexes(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.devices = [
            ("dev-1111" + "0" * 56, "Alice Moto"),
            ("dev-2222" + "0" * 56, "Bob Pixel"),
        ]
        for idx, (did, alias) in enumerate(self.devices, 1):
            _seed_device(did, f"SN-SC-{idx}", alias)

    def test_ensure_schema_creates_indexes_idempotently(self) -> None:
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            journal_store.ensure_schema(db)
            idx_names = {
                r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
            }
        expected = {
            "idx_journal_entries_seq",
            "idx_journal_entries_supersedes_ne",
            "idx_journal_entries_amends_kind_seq",
            "idx_journal_entries_dev_app_outcome",
            "idx_journal_entries_app_started",
            "idx_journal_entries_outcome",
            "idx_journal_entries_kind_retracted",
            "idx_journal_entries_counterparty",
            "idx_journal_time_us_desc_entry",
        }
        self.assertTrue(expected.issubset(idx_names), f"Missing indexes: {expected - idx_names}")

    def test_thousand_row_queries_fast_and_parity(self) -> None:
        _bulk_seed_journal_entries(1000, self.devices)

        t0 = time.perf_counter()
        p1 = journal_store.list_entries(limit=100)
        list_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(list_ms, 500.0, f"list_entries(limit=100) took {list_ms:.1f}ms")
        self.assertEqual(len(p1["entries"]), 100)
        self.assertEqual(p1["summary"]["total"], 950)
        self.assertEqual(p1["summary"]["amendments"], 50)
        self.assertEqual(p1["summary"]["manual"], 950)

        # Verify SQL fast path summary and phones match full Python path (limit=0).
        full = journal_store.list_entries(limit=0)
        self.assertEqual(p1["summary"], full["summary"])
        self.assertEqual(p1["phones"], full["phones"])
        self.assertEqual(p1["directions"], full["directions"])
        self.assertEqual([e["id"] for e in p1["entries"]], [e["id"] for e in full["entries"][:100]])

        t0 = time.perf_counter()
        q_p1 = journal_store.query_entries({"record_scope": "effective_only", "limit": 100, "record_history": False})
        qp1_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(qp1_ms, 500.0, f"query_entries page 1 took {qp1_ms:.1f}ms")
        self.assertEqual(q_p1["filtered_total"], 950)
        self.assertEqual(len(q_p1["rows"]), 100)

        t0 = time.perf_counter()
        q_where = journal_store.query_entries({
            "record_scope": "effective_only",
            "where_clause": f"device_id = '{self.devices[0][0]}' AND app_name = 'WhatsApp' AND practitioner_outcome = 'confirmed'",
            "limit": 100,
            "record_history": False,
        })
        qw_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(qw_ms, 500.0, f"query_entries WHERE took {qw_ms:.1f}ms")
        self.assertGreater(q_where["filtered_total"], 0)

        t0 = time.perf_counter()
        srch = journal_store.list_entries(limit=100, search="UniqueScaleNeedle42")
        srch_ms = (time.perf_counter() - t0) * 1000.0
        self.assertLess(srch_ms, 500.0, f"list_entries search took {srch_ms:.1f}ms")
        self.assertEqual(srch["summary"]["total"], 1)

        # Verify SQL fast path filter parity on device_id + outcome.
        f_fast = journal_store.list_entries(limit=100, device_id=self.devices[0][0], outcome="confirmed")
        f_full = journal_store.list_entries(limit=0, device_id=self.devices[0][0], outcome="confirmed")
        self.assertEqual(f_fast["summary"], f_full["summary"])

        # Verify query compiler uses covering index rather than MULTI-INDEX OR.
        with wb.transaction() as db:
            where_sql, binds, order_sql, _ = journal_query.compile_journal_query({"record_scope": "effective_only"})
            plan_txt = " | ".join(
                str(r[3])
                for r in db.execute(
                    f"EXPLAIN QUERY PLAN SELECT j.id {journal_query.FROM_JOIN_SQL} {where_sql} {order_sql} LIMIT 100",
                    binds,
                ).fetchall()
            )
        self.assertNotIn("MULTI-INDEX OR", plan_txt)
        self.assertIn("idx_journal_entries_amends_kind_seq", plan_txt)


class TestQuickRecordUpgrades(unittest.TestCase):
    def test_quick_record_module_renders_duplicate_and_session_selector(self) -> None:
        qr_path = UI_DIR / "journal" / "quick-record.js"
        script = f"""
import assert from 'node:assert/strict';
import {{ renderQuickRecordBar, loadQuickRecordPrefs, saveQuickRecordPrefs }} from 'file:///{qr_path.as_posix()}';

const store = new Map();
globalThis.localStorage = {{
  getItem: (k) => store.get(k) ?? null,
  setItem: (k, v) => store.set(k, v),
}};
saveQuickRecordPrefs({{ device_id: 'dev-1', app_name: 'WhatsApp', session_id: 'sess-1' }});
assert.deepEqual(loadQuickRecordPrefs(), {{ device_id: 'dev-1', app_name: 'WhatsApp', session_id: 'sess-1' }});

const elEmpty = {{ hidden: true, innerHTML: '' }};
renderQuickRecordBar({{
  el: elEmpty,
  open: true,
  devices: [{{ id: 'dev-1', label: 'Alice Moto' }}],
  apps: ['WhatsApp'],
  sessions: [{{ id: 'sess-1', name: 'Field Run', status: 'recording' }}],
  draft: {{ device_id: 'dev-1', app_name: 'WhatsApp', session_id: 'sess-1', lastSubmitted: null }},
}});
assert.match(elEmpty.innerHTML, /id="ov-qr-session"/);
assert.match(elEmpty.innerHTML, /Dataset: Unassigned/);
assert.match(elEmpty.innerHTML, /Field Run · Live/);
assert.match(elEmpty.innerHTML, /id="ov-qr-dup"[^>]*disabled/);

const elWithLast = {{ hidden: true, innerHTML: '' }};
renderQuickRecordBar({{
  el: elWithLast,
  open: true,
  devices: [{{ id: 'dev-1', label: 'Alice Moto' }}],
  apps: ['WhatsApp'],
  sessions: [{{ id: 'sess-1', name: 'Field Run', status: 'stopped' }}],
  draft: {{
    device_id: 'dev-1',
    app_name: 'WhatsApp',
    session_id: '',
    lastSubmitted: {{ activity: 'Sent message', device_id: 'dev-1', app_name: 'WhatsApp' }},
  }},
}});
assert.match(elWithLast.innerHTML, /id="ov-qr-dup"/);
assert.doesNotMatch(elWithLast.innerHTML, /id="ov-qr-dup"[^>]*disabled/);
assert.match(elWithLast.innerHTML, /Duplicate previous/);
console.log('OK');
"""
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
