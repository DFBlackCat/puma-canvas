"""v0.6.0-beta.2 tests: v13 OpenVAL/Qase journal backend, GTD exports, HTTP routes, and UI invariants."""

from __future__ import annotations

import atexit
import csv
import hashlib
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
MODULES_DIR = UI_DIR / "modules"

_MODULE_TMP = tempfile.TemporaryDirectory(prefix="puma-v062-journal-init-")
atexit.register(_MODULE_TMP.cleanup)
os.environ.setdefault("PUMA_WORKBENCH_DATA", _MODULE_TMP.name)

import export  # noqa: E402
import journal_query  # noqa: E402
import journal_store  # noqa: E402
import migrations  # noqa: E402
import server  # noqa: E402
import session_recorder  # noqa: E402
import workbench as wb  # noqa: E402


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_isolated_data(test_case: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-v062-test-")
    test_case.addCleanup(tmp.cleanup)
    data_dir = Path(tmp.name)
    patcher = mock.patch.object(wb, "DATA", data_dir)
    patcher.start()
    test_case.addCleanup(patcher.stop)
    wb.setup()
    return data_dir


def _seed_devices_and_session(
    *,
    dev_a_alias: str = "Pixel Alpha",
    dev_b_alias: str = "Moto Beta",
    dev_a_model: str = "Pixel 8",
    dev_b_model: str = "Moto G32",
) -> dict[str, str]:
    dev_a = "1111aaaa" + "a" * 56
    dev_b = "2222bbbb" + "b" * 56
    srun_id = "srun-v062-001"
    sess_id = "sess-v062-001"
    with wb.transaction() as db:
        db.execute(
            "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (dev_a, "SER-A-01", dev_a_alias, "2026-12-19T08:00:00.000Z", json.dumps({"model": dev_a_model})),
        )
        db.execute(
            "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (dev_b, "SER-B-02", dev_b_alias, "2026-12-19T08:00:00.000Z", json.dumps({"model": dev_b_model})),
        )
        migrations.ensure_device_epoch(db, dev_a, os_version="14", started_at="2026-12-19T08:00:00.000Z")
        migrations.ensure_device_epoch(db, dev_b, os_version="13", started_at="2026-12-19T08:00:00.000Z")
        db.execute(
            """INSERT INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at, summary)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (srun_id, "scn-v062", 1, "completed", "2026-12-19T09:00:00.000Z", "2026-12-19T09:00:10.000Z", "Done"),
        )
        session_recorder.ensure_schema(db)
        db.execute(
            """INSERT INTO canvas_recording_sessions
               (id, name, status, started_at, stopped_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                sess_id, "December GTD Session", "stopped",
                "2026-12-19T09:00:00.000Z", "2026-12-19T10:00:00.000Z",
                "2026-12-19T09:00:00.000Z", "2026-12-19T10:00:00.000Z",
            ),
        )
    return {"dev_a": dev_a, "dev_b": dev_b, "srun_id": srun_id, "sess_id": sess_id}


def _strip_js_comments(source: str) -> str:
    """Remove // and /* */ comments while preserving single/double/template string contents."""
    out: list[str] = []
    i = 0
    n = len(source)
    state = "code"
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if state == "code":
            if ch == "/" and nxt == "/":
                state = "line_comment"
                i += 2
                continue
            if ch == "/" and nxt == "*":
                state = "block_comment"
                i += 2
                continue
            if ch == "'":
                state = "single"
                out.append(ch)
                i += 1
                continue
            if ch == '"':
                state = "double"
                out.append(ch)
                i += 1
                continue
            if ch == "`":
                state = "template"
                out.append(ch)
                i += 1
                continue
            out.append(ch)
            i += 1
        elif state == "line_comment":
            if ch == "\n":
                state = "code"
                out.append(ch)
            i += 1
        elif state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
            else:
                if ch == "\n":
                    out.append(ch)
                i += 1
        else:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if (state == "single" and ch == "'") or (state == "double" and ch == '"') or (state == "template" and ch == "`"):
                state = "code"
            i += 1
    return "".join(out)


def _hex_luminance(hex_color: str) -> float:
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[idx : idx + 2], 16) / 255.0 for idx in (0, 2, 4))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _hex_luminance(fg_hex)
    l2 = _hex_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


class TestV13MigrationAndTriggers(unittest.TestCase):
    def test_v13_migration_idempotent_schema_and_v12_backfill(self) -> None:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            # Create base + v12 schema manually by running migrations first on a fresh db to copy DDL,
            # then simulate a v12-era database with pre-existing rows before upgrading to v13.
            conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)")
            conn.execute(
                """CREATE TABLE canvas_recording_sessions (
                     id TEXT PRIMARY KEY,
                     name TEXT NOT NULL,
                     status TEXT NOT NULL DEFAULT 'stopped',
                     started_at TEXT NOT NULL DEFAULT '',
                     stopped_at TEXT NOT NULL DEFAULT '',
                     created_at TEXT NOT NULL,
                     updated_at TEXT NOT NULL
                   )"""
            )
            conn.execute(
                """CREATE TABLE journal_entries (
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
                   )"""
            )
            for v in range(1, 13):
                conn.execute("INSERT INTO schema_migrations(version, name, applied_at) VALUES (?, ?, '2026-12-01T00:00:00Z')", (v, f"v{v}"))
            conn.execute("PRAGMA user_version = 12")
            conn.execute(
                "INSERT INTO journal_entries(id, seq, entry_kind, recorded_at) VALUES ('je-auto', 1, 'automated_action', '2026-12-01T09:00:00Z')"
            )
            conn.execute(
                "INSERT INTO journal_entries(id, seq, entry_kind, recorded_at) VALUES ('je-man', 2, 'manual_activity', '2026-12-01T09:01:00Z')"
            )
            conn.execute(
                "INSERT INTO journal_entries(id, seq, entry_kind, recorded_at) VALUES ('je-life', 3, 'lifecycle_event', '2026-12-01T09:02:00Z')"
            )
            conn.execute(
                "INSERT INTO journal_entries(id, seq, entry_kind, amends_entry_id, recorded_at) "
                "VALUES ('je-am', 4, 'amendment', 'je-man', '2026-12-01T09:03:00Z')"
            )

            ver = migrations.apply_migrations(conn)
            self.assertEqual(ver, 13)
            # Idempotent re-run
            self.assertEqual(migrations.apply_migrations(conn), 13)

            mig_row = conn.execute("SELECT version, name FROM schema_migrations WHERE version = 13").fetchone()
            self.assertEqual(tuple(mig_row), (13, "v13_openval_gtd_journal_backend"))

            # New v13 columns on journal_entries
            je_cols = {r[1] for r in conn.execute("PRAGMA table_info(journal_entries)").fetchall()}
            for col in (
                "root_entry_id", "supersedes_entry_id", "revision_n", "truth_domain",
                "origin_class", "expected_artifact", "media_descriptor", "relations_json",
                "retracted", "retraction_reason",
            ):
                self.assertIn(col, je_cols)

            # All 5 auxiliary tables
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            for tbl in (
                "journal_entry_time_index",
                "journal_relationships",
                "journal_workspace_state",
                "journal_saved_filters",
                "journal_query_history",
            ):
                self.assertIn(tbl, tables)

            # Session GTD columns
            sess_cols = {r[1] for r in conn.execute("PRAGMA table_info(canvas_recording_sessions)").fetchall()}
            self.assertIn("dataset_purpose", sess_cols)
            self.assertIn("environment_snapshot_json", sess_cols)

            # Verify v12 -> v13 backfill
            rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM journal_entries").fetchall()}
            self.assertEqual(rows["je-auto"]["root_entry_id"], "je-auto")
            self.assertEqual(rows["je-auto"]["origin_class"], "automated_synthesis")
            self.assertEqual(rows["je-auto"]["truth_domain"], "execution_reported")

            self.assertEqual(rows["je-man"]["root_entry_id"], "je-man")
            self.assertEqual(rows["je-man"]["origin_class"], "manual_observation")
            self.assertEqual(rows["je-man"]["truth_domain"], "observed")

            self.assertEqual(rows["je-life"]["root_entry_id"], "je-life")
            self.assertEqual(rows["je-life"]["origin_class"], "system_audit")

            self.assertEqual(rows["je-am"]["root_entry_id"], "je-man")
            self.assertEqual(rows["je-am"]["truth_domain"], "reviewed")
        finally:
            conn.close()

    def test_append_only_triggers_block_raw_update_and_delete(self) -> None:
        _make_isolated_data(self)
        created = journal_store.add_manual_entry({"activity": "Immutable record", "app_name": "WhatsApp"})
        entry_id = created["id"]
        with wb.transaction() as db:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE journal_entries SET action_label = 'tampered' WHERE id = ?", (entry_id,))
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM journal_entries WHERE id = ?", (entry_id,))
            row = db.execute("SELECT action_label FROM journal_entries WHERE id = ?", (entry_id,)).fetchone()
            self.assertEqual(row["action_label"], "Immutable record")


class TestJournalQueryCompiler(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.seeded = _seed_devices_and_session()
        self.e_auto = journal_store.record_automated_action(
            scenario_run_id=self.seeded["srun_id"],
            run_id="run-q-1",
            node_id="node-q-1",
            attempt_index=1,
            device_id=self.seeded["dev_a"],
            device_label="Pixel Alpha",
            app_id="whatsapp",
            app_name="WhatsApp",
            action_id="send_message",
            action_label="Send encrypted text",
            intended_activity="Send hello",
            parameters={"body": "Hello 100% safe"},
            started_at="2026-12-19T09:10:00.000Z",
            finished_at="2026-12-19T09:10:02.000Z",
            state="passed",
            exit_code=0,
            evidence_refs=[{"kind": "screenshot", "path": "shots/wa1.png", "filename": "wa1.png"}],
        )
        self.e_manual = journal_store.add_manual_entry({
            "activity": "Checked lock screen banner",
            "device_id": self.seeded["dev_b"],
            "session_id": self.seeded["sess_id"],
            "app_name": "Google Chrome",
            "started_at": "2026-12-19T09:20:00.000Z",
            "finished_at": "2026-12-19T09:20:05.000Z",
            "note": "Banner visible on Moto",
            "practitioner_outcome": "confirmed",
        })
        self.e_failed = journal_store.record_automated_action(
            scenario_run_id=self.seeded["srun_id"],
            run_id="run-q-2",
            node_id="node-q-2",
            attempt_index=2,
            device_id=self.seeded["dev_a"],
            device_label="Pixel Alpha",
            app_id="signal",
            app_name="Signal",
            action_id="send_message",
            action_label="Send Signal voice note",
            intended_activity="Send voice note",
            started_at="2026-12-19T09:30:00.000Z",
            finished_at="2026-12-19T09:30:08.500Z",
            state="failed",
            exit_code=None,
        )
        self.e_auto_rev2 = journal_store.amend_entry(
            self.e_auto["id"],
            {
                "reason": "Verified WhatsApp delivery tick",
                "practitioner_outcome": "confirmed",
                "practitioner_note": "Double blue tick",
                "expected_revision": 1,
            },
        )
        self.e_retracted = journal_store.add_manual_entry({
            "activity": "Accidental duplicate note",
            "device_id": self.seeded["dev_b"],
            "app_name": "Messages",
            "started_at": "2026-12-19T09:40:00.000Z",
        })
        self.e_tombstone = journal_store.retract_entry(
            self.e_retracted["id"],
            {"reason": "Logged against wrong handset"},
        )

    def _run_q(self, where: str = "", scope: str = "effective_only") -> list[dict]:
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            return journal_query.run_journal_query(db, {"record_scope": scope, "where_clause": where})["rows"]

    def test_all_six_record_scopes(self) -> None:
        self.assertEqual(len(journal_query.RECORD_SCOPES), 6)
        eff_ids = {r["id"] for r in self._run_q(scope="effective_only")}
        self.assertEqual(eff_ids, {self.e_auto_rev2["id"], self.e_manual["id"], self.e_failed["id"]})

        all_rev_ids = {r["id"] for r in self._run_q(scope="all_revisions")}
        self.assertIn(self.e_auto["id"], all_rev_ids)
        self.assertIn(self.e_auto_rev2["id"], all_rev_ids)
        self.assertIn(self.e_retracted["id"], all_rev_ids)
        self.assertNotIn(self.e_tombstone["id"], all_rev_ids)

        all_tomb_ids = {r["id"] for r in self._run_q(scope="all_including_tombstones")}
        self.assertIn(self.e_tombstone["id"], all_tomb_ids)

        sup_ids = {r["id"] for r in self._run_q(scope="superseded_only")}
        self.assertEqual(sup_ids, {self.e_auto["id"], self.e_retracted["id"]})

        corr_ids = {r["id"] for r in self._run_q(scope="corrections_only")}
        self.assertEqual(corr_ids, {self.e_auto_rev2["id"], self.e_tombstone["id"]})

        orig_ids = {r["id"] for r in self._run_q(scope="originals_only")}
        self.assertEqual(orig_ids, {self.e_auto["id"], self.e_manual["id"], self.e_failed["id"], self.e_retracted["id"]})

    def test_all_operators_aliases_and_boolean_precedence(self) -> None:
        # =, !=, <>
        self.assertEqual({r["id"] for r in self._run_q("app = 'WhatsApp'")}, {self.e_auto_rev2["id"]})
        self.assertNotIn(self.e_auto_rev2["id"], {r["id"] for r in self._run_q("app != 'WhatsApp'")})
        self.assertNotIn(self.e_manual["id"], {r["id"] for r in self._run_q("device <> 'Moto Beta'")})

        # <, <=, >, >= (duration_ms: auto=2000, manual=5000, failed=8500)
        self.assertEqual({r["id"] for r in self._run_q("duration_ms < 5000")}, {self.e_auto_rev2["id"]})
        self.assertEqual({r["id"] for r in self._run_q("duration_ms <= 5000")}, {self.e_auto_rev2["id"], self.e_manual["id"]})
        self.assertEqual({r["id"] for r in self._run_q("duration_ms > 5000")}, {self.e_failed["id"]})
        self.assertEqual({r["id"] for r in self._run_q("duration_ms >= 5000")}, {self.e_manual["id"], self.e_failed["id"]})

        # ~, !~, LIKE, NOT LIKE, CONTAINS, NOT CONTAINS
        self.assertEqual({r["id"] for r in self._run_q("activity ~ 'voice'")}, {self.e_failed["id"]})
        self.assertNotIn(self.e_failed["id"], {r["id"] for r in self._run_q("activity !~ 'voice'")})
        self.assertEqual({r["id"] for r in self._run_q("app LIKE '%chrom%'")}, {self.e_manual["id"]})
        self.assertNotIn(self.e_manual["id"], {r["id"] for r in self._run_q("app NOT LIKE '%chrom%'")})
        self.assertEqual({r["id"] for r in self._run_q("note CONTAINS 'blue tick'")}, {self.e_auto_rev2["id"]})
        self.assertNotIn(self.e_auto_rev2["id"], {r["id"] for r in self._run_q("note NOT CONTAINS 'blue tick'")})

        # IS NULL / IS NOT NULL
        self.assertEqual({r["id"] for r in self._run_q("exit_code IS NULL")}, {self.e_manual["id"], self.e_failed["id"]})
        self.assertEqual({r["id"] for r in self._run_q("exit_code IS NOT NULL")}, {self.e_auto_rev2["id"]})

        # IN / NOT IN
        self.assertEqual({r["id"] for r in self._run_q("app IN ('WhatsApp', 'Signal')")}, {self.e_auto_rev2["id"], self.e_failed["id"]})
        self.assertEqual({r["id"] for r in self._run_q("app NOT IN ('WhatsApp', 'Signal')")}, {self.e_manual["id"]})

        # BETWEEN ... AND ... on ISO timestamp index & integer
        self.assertEqual(
            {r["id"] for r in self._run_q("started_at BETWEEN '2026-12-19T09:15:00Z' AND '2026-12-19T09:25:00Z'")},
            {self.e_manual["id"]},
        )
        self.assertEqual({r["id"] for r in self._run_q("duration_ms BETWEEN 2000 AND 5000")}, {self.e_auto_rev2["id"], self.e_manual["id"]})

        # AND / OR / NOT / parentheses + aliases (review, outcome, has_screenshot, manual, retracted)
        complex_ids = {
            r["id"]
            for r in self._run_q("(app = 'WhatsApp' OR outcome = 'failed') AND NOT (review = 'unreviewed')")
        }
        self.assertEqual(complex_ids, {self.e_auto_rev2["id"]})
        self.assertEqual({r["id"] for r in self._run_q("has_screenshot = true")}, {self.e_auto_rev2["id"]})
        self.assertEqual({r["id"] for r in self._run_q("has_screenshot")}, {self.e_auto_rev2["id"]})
        self.assertEqual({r["id"] for r in self._run_q("manual = true")}, {self.e_manual["id"]})
        self.assertEqual(
            {r["id"] for r in self._run_q("retracted = 1", scope="all_including_tombstones")},
            {self.e_tombstone["id"]},
        )

    def test_parameterised_sql_injection_safety(self) -> None:
        payload = "' OR '1'='1"
        where_sql, bind_vals, _order_sql, _preview = journal_query.compile_journal_query(
            {"record_scope": "effective_only", "where_clause": f"app = \"{payload}\""}
        )
        self.assertNotIn("OR '1'='1", where_sql)
        self.assertIn("?", where_sql)
        self.assertIn(payload, bind_vals)
        self.assertEqual(self._run_q(f"app = \"{payload}\""), [])

    def test_filter_syntax_error_position_and_hint(self) -> None:
        with self.assertRaises(journal_query.FilterSyntaxError) as ctx1:
            journal_query.compile_journal_query({"where_clause": "app == 'WhatsApp'"})
        self.assertEqual(ctx1.exception.position, 4)
        self.assertTrue(ctx1.exception.hint)

        with self.assertRaises(journal_query.FilterSyntaxError) as ctx2:
            journal_query.compile_journal_query({"where_clause": "bogus_col = 'x'"})
        self.assertEqual(ctx2.exception.position, 0)
        self.assertIn("aliases", ctx2.exception.hint.lower())

        with self.assertRaises(journal_query.FilterSyntaxError) as ctx3:
            journal_query.compile_journal_query({"where_clause": "app = 'unterminated"})
        self.assertEqual(ctx3.exception.position, 6)
        self.assertTrue(ctx3.exception.hint)


class TestJournalLifecycleAndCausality(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.seeded = _seed_devices_and_session()

    def test_retract_entry_soft_tombstone_immutability_and_ledger_chain(self) -> None:
        orig = journal_store.add_manual_entry({"activity": "Original entry", "app_name": "Telegram"})
        tomb = journal_store.retract_entry(orig["id"], {"reason": "Duplicate capture"})
        self.assertEqual(tomb["entry_kind"], "amendment")
        self.assertEqual(tomb["root_entry_id"], orig["id"])
        self.assertEqual(tomb["supersedes_entry_id"], orig["id"])
        self.assertEqual(tomb["revision_n"], 2)
        self.assertTrue(tomb["retracted"])
        self.assertEqual(tomb["retraction_reason"], "Duplicate capture")
        self.assertTrue(tomb["ledger_hash"])
        self.assertNotEqual(tomb["ledger_hash"], orig["ledger_hash"])

        with wb.transaction() as db:
            raw_orig = db.execute("SELECT * FROM journal_entries WHERE id = ?", (orig["id"],)).fetchone()
            self.assertEqual(raw_orig["retracted"], 0)
            self.assertEqual(raw_orig["action_label"], "Original entry")

        listed = journal_store.list_entries(include_retracted=True)["entries"]
        match = next(e for e in listed if e["id"] == orig["id"])
        self.assertTrue(match["effective_retracted"])
        self.assertEqual(match["effective_retraction_reason"], "Duplicate capture")

        with self.assertRaises(ValueError):
            journal_store.amend_entry(orig["id"], {"reason": "Try editing tombstone"})
        with self.assertRaises(ValueError):
            journal_store.retract_entry(orig["id"], {"reason": "Double retract"})

    def test_amend_entry_optimistic_concurrency_conflict(self) -> None:
        orig = journal_store.add_manual_entry({"activity": "OCC test", "app_name": "Signal"})
        rev2 = journal_store.amend_entry(orig["id"], {"reason": "First update", "expected_revision": 1})
        self.assertEqual(rev2["revision_n"], 2)
        with self.assertRaises(journal_store.ConflictError) as ctx:
            journal_store.amend_entry(orig["id"], {"reason": "Stale writer", "expected_revision": 1})
        self.assertIsNotNone(ctx.exception.current)
        self.assertEqual(ctx.exception.current["revision_n"], 2)

    def test_retroactive_session_binding_and_gtd_metadata(self) -> None:
        e1 = journal_store.add_manual_entry({"activity": "Unbound note", "app_name": "Chrome"})
        self.assertEqual(e1["session_id"], "")
        res = journal_store.bind_entries_to_session([e1["id"]], self.seeded["sess_id"], reason="Link post-run")
        self.assertEqual(len(res["bound"]), 1)
        self.assertEqual(res["bound"][0]["entry_kind"], "amendment")
        self.assertEqual(res["bound"][0]["session_id"], self.seeded["sess_id"])

        with wb.transaction() as db:
            orig_row = db.execute("SELECT session_id FROM journal_entries WHERE id = ?", (e1["id"],)).fetchone()
            self.assertEqual(orig_row["session_id"], "")

        listed = journal_store.list_entries()["entries"]
        hyd = next(e for e in listed if e["id"] == e1["id"])
        self.assertEqual(hyd["effective_session_id"], self.seeded["sess_id"])
        self.assertEqual(hyd["effective_session_name"], "December GTD Session")

        # Update GTD metadata
        meta = journal_store.update_session_gtd_metadata(
            self.seeded["sess_id"],
            {
                "dataset_purpose": "ground_truth_validation",
                "environment_snapshot": {"network": "isolated_lab_wifi", "host_tz": "Europe/London"},
            },
        )
        self.assertEqual(meta["dataset_purpose"], "ground_truth_validation")
        self.assertEqual(meta["environment_snapshot"]["network"], "isolated_lab_wifi")
        with self.assertRaises(ValueError):
            journal_store.update_session_gtd_metadata(self.seeded["sess_id"], {"dataset_purpose": "invalid_mode"})
        with self.assertRaises(ValueError):
            journal_store.update_session_gtd_metadata(self.seeded["sess_id"], {"environment_snapshot": "not-a-dict"})
        with self.assertRaises(LookupError):
            journal_store.update_session_gtd_metadata("missing-session", {"dataset_purpose": "rehearsal"})

    def test_causal_linking_cycle_rejection_and_kahn_topological_order(self) -> None:
        # Deliberately set raw UTC of 'a' LATER than 'b' to trigger uncalibrated_clock_discrepancy
        a = journal_store.add_manual_entry({"activity": "Cause A", "started_at": "2026-12-19T10:05:00.000Z"})
        b = journal_store.add_manual_entry({"activity": "Effect B", "started_at": "2026-12-19T10:01:00.000Z"})
        c = journal_store.add_manual_entry({"activity": "Effect C", "started_at": "2026-12-19T10:02:00.000Z"})

        # Self-link rejected
        with self.assertRaises(ValueError):
            journal_store.link_entries(a["id"], a["id"], "precedes")

        rel1 = journal_store.link_entries(a["id"], b["id"], "precedes", note="A before B")
        journal_store.link_entries(b["id"], c["id"], "precedes", note="B before C")

        # Duplicate rejected
        with self.assertRaises(journal_store.ConflictError):
            journal_store.link_entries(a["id"], b["id"], "precedes")

        # BFS cycle rejection: C -> A closes A -> B -> C -> A
        with self.assertRaises(ValueError) as ctx:
            journal_store.link_entries(c["id"], a["id"], "precedes")
        self.assertIn("cycle", str(ctx.exception).lower())

        # Reverse causal edge (A caused_by C implies C -> A) also rejected
        with self.assertRaises(ValueError):
            journal_store.link_entries(a["id"], c["id"], "caused_by")

        with wb.transaction() as db:
            rels = [dict(r) for r in db.execute("SELECT * FROM journal_relationships").fetchall()]
        analysis = journal_store.analyze_causal_timeline([a, b, c], rels)
        self.assertIs(analysis["uses_logical_clocks"], False)
        self.assertEqual(analysis["causal_topological_order"], [a["id"], b["id"], c["id"]])
        self.assertTrue(analysis["order_differs_from_raw_utc"])
        self.assertEqual(len(analysis["discrepancies"]), 1)
        disc = analysis["discrepancies"][0]
        self.assertEqual(disc["relationship_id"], rel1["id"])
        self.assertEqual(disc["classification"], "uncalibrated_clock_discrepancy")

    def test_workspace_saved_filters_and_query_history_persistence(self) -> None:
        fresh = journal_store.get_workspace_state()
        self.assertEqual(fresh["density"], "clean")
        self.assertIs(fresh["inspector_open"], False)

        ws = journal_store.update_workspace_state({
            "record_scope": "all_revisions",
            "where_clause": "app = 'WhatsApp'",
            "density": "comfortable",
            "theme": "dark",
            "hover_preview": False,
            "sort_mode": "causal",
            "inspector_tab": "evidence",
        })
        self.assertEqual(ws["record_scope"], "all_revisions")
        self.assertEqual(ws["theme"], "dark")
        self.assertIs(ws["hover_preview"], False)
        self.assertEqual(journal_store.get_workspace_state()["inspector_tab"], "evidence")

        ws_det = journal_store.update_workspace_state({"density": "detailed"})
        self.assertEqual(ws_det["density"], "detailed")
        ws_tech = journal_store.update_workspace_state({"density": "technical"})
        self.assertEqual(ws_tech["density"], "technical")

        sf = journal_store.save_filter({
            "name": "Failed Signal",
            "record_scope": "effective_only",
            "where_clause": "app = 'Signal' AND outcome = 'failed'",
        })
        self.assertTrue(any(f["id"] == sf["id"] for f in journal_store.list_saved_filters()))
        remaining = journal_store.delete_saved_filter(sf["id"])
        self.assertFalse(any(f["id"] == sf["id"] for f in remaining))

        journal_store.add_manual_entry({"activity": "History target", "app_name": "WhatsApp"})
        q_res = journal_store.query_entries({"record_scope": "effective_only", "where_clause": "app = 'WhatsApp'"})
        self.assertEqual(q_res["filtered_total"], 1)
        hist = journal_store.list_query_history(limit=10)
        self.assertTrue(any("WhatsApp" in h["where_clause"] for h in hist))

    def test_infer_app_id_and_duplicate_model_device_disambiguation(self) -> None:
        self.assertEqual(journal_store.infer_app_id("WhatsApp"), "whatsapp")
        self.assertEqual(journal_store.infer_app_id("Google Chrome"), "chrome")
        self.assertEqual(journal_store.infer_app_id("Messages/SMS"), "messages")
        self.assertEqual(journal_store.infer_app_id("Android Settings"), "settings")
        self.assertEqual(journal_store.infer_app_id("Google Maps"), "google_maps")
        self.assertEqual(journal_store.infer_app_id("Google Keep"), "notes")
        self.assertEqual(journal_store.infer_app_id("Files by Google"), "files")

        # Duplicate model names across two physical devices must disambiguate via device_short_id
        with wb.transaction() as db:
            db.execute("DELETE FROM devices")
            db.execute(
                "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                ("deadbeef" + "0" * 56, "S1", "Lab Pixel", "2026-12-19T08:00:00Z", json.dumps({"model": "Pixel 8"})),
            )
            db.execute(
                "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                ("cafebabe" + "1" * 56, "S2", "Lab Pixel", "2026-12-19T08:00:00Z", json.dumps({"model": "Pixel 8"})),
            )
            known, display_map, short_map = journal_store._build_device_display_maps(db)
        self.assertEqual(len(known), 2)
        d1 = "deadbeef" + "0" * 56
        d2 = "cafebabe" + "1" * 56
        self.assertTrue(short_map[d1])
        self.assertTrue(short_map[d2])
        self.assertNotEqual(short_map[d1], short_map[d2])
        self.assertIn(short_map[d1], display_map[d1])
        self.assertIn(short_map[d2], display_map[d2])
        self.assertNotEqual(display_map[d1], display_map[d2])

        # Distinct persistent aliases sharing the same model must NOT append truncated ID
        with wb.transaction() as db:
            db.execute("DELETE FROM devices")
            db.execute(
                "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                ("deadbeef" + "0" * 56, "SN-USB-1", "Moto Primary (USB)", "2026-12-19T08:00:00Z", json.dumps({"model": "moto g32", "os_version": "13", "transport": "USB ADB"})),
            )
            db.execute(
                "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                ("cafebabe" + "1" * 56, "SN-WIFI-2", "Moto Lab (Wireless)", "2026-12-19T08:00:00Z", json.dumps({"model": "moto g32", "os_version": "13", "transport": "Wireless ADB"})),
            )
            known2, display_map2, _short_map2 = journal_store._build_device_display_maps(db)
        self.assertEqual(display_map2["deadbeef" + "0" * 56], "Moto Primary (USB)")
        self.assertEqual(display_map2["cafebabe" + "1" * 56], "Moto Lab (Wireless)")
        by_serial = {d["serial"]: d for d in known2}
        self.assertEqual(by_serial["SN-USB-1"]["os_version"], "13")
        self.assertEqual(by_serial["SN-WIFI-2"]["transport"], "Wireless ADB")


class TestJournalExportsV062(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.seeded = _seed_devices_and_session()
        shot_dir = self.data_dir / "shots"
        shot_dir.mkdir(parents=True, exist_ok=True)
        (shot_dir / "screen1.png").write_bytes(b"\x89PNG\r\n\x1a\nfake-png-bytes")

        self.e_ok = journal_store.record_automated_action(
            scenario_run_id=self.seeded["srun_id"],
            run_id="run-exp-1",
            node_id="node-exp-1",
            attempt_index=1,
            device_id=self.seeded["dev_a"],
            device_label="Pixel Alpha",
            app_id="whatsapp",
            app_name="WhatsApp",
            action_id="send_message",
            action_label="Send <script>alert(1)</script> test",
            intended_activity="Verify XSS escaping <img src=x onerror=alert(1)>",
            started_at="2026-12-19T09:10:00.000Z",
            finished_at="2026-12-19T09:10:01.000Z",
            state="passed",
            exit_code=0,
            evidence_refs=[{"kind": "screenshot", "path": "shots/screen1.png", "filename": "screen1.png"}],
        )
        journal_store.amend_entry(
            self.e_ok["id"],
            {
                "reason": "Set artefact metadata <img src=x onerror=alert(1)>",
                "expected_artifact": "msgstore.db row",
                "media_descriptor": "image/png",
            },
        )
        self.e_ret = journal_store.add_manual_entry({
            "activity": "Retracted export row",
            "device_id": self.seeded["dev_b"],
            "app_name": "Chrome",
            "started_at": "2026-12-19T09:15:00.000Z",
        })
        journal_store.retract_entry(self.e_ret["id"], {"reason": "Entered in error"})

    def test_html_dossier_eight_sections_xss_escaped_offline_and_print_css(self) -> None:
        fname, ctype, raw = export.export_journal_bundle(scope="all_phones", formats=["html_dossier"])
        self.assertTrue(fname.endswith("-gtd-dossier.html"))
        self.assertIn("text/html", ctype)
        doc = raw.decode("utf-8")
        for heading in (
            "1. Dataset Overview &amp; Purpose",
            "2. Epistemic Integrity Notice",
            "3. Participating Device, Epoch &amp; Account Inventory",
            "4. Application Inventory",
            "5. Application-Grouped Activity Tables",
            "6. Global Chronological Activity Ledger",
            "7. Amendments, Soft-Tombstone Retractions &amp; Unsuccessful / Anomalous Actions",
            "8. Evidence &amp; Integrity Manifest",
        ):
            self.assertIn(heading, doc)
        self.assertNotIn("<script>alert(1)</script>", doc)
        self.assertNotIn("<img src=x onerror=alert(1)>", doc)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", doc)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", doc)
        self.assertIn("@media print", doc)
        # Offline check: no external stylesheet/script/image URLs
        self.assertIsNone(re.search(r'(?:src|href)\s*=\s*["\']https?://', doc, re.IGNORECASE))

    def test_jsonld_case_uco_prov_structure(self) -> None:
        fname, ctype, raw = export.export_journal_bundle(scope="all_phones", formats=["jsonld"])
        self.assertTrue(fname.endswith("-gtd-provenance.jsonld"))
        self.assertIn("ld+json", ctype)
        doc = json.loads(raw.decode("utf-8"))
        self.assertIn("@context", doc)
        self.assertIn("@graph", doc)
        self.assertIn("puma:conformanceNote", doc)
        graph = doc["@graph"]
        types_flat: set[str] = set()
        for node in graph:
            t = node.get("@type")
            if isinstance(t, list):
                types_flat.update(t)
            elif isinstance(t, str):
                types_flat.add(t)
        self.assertIn("dcat:Dataset", types_flat)
        self.assertIn("case-investigation:InvestigativeAction", types_flat)
        self.assertIn("prov:Activity", types_flat)

    def test_package_zip_includes_dual_gtd_exports_and_valid_sha256sums(self) -> None:
        fname, ctype, zip_bytes = export.export_journal_bundle(scope="all_phones", formats=["package"])
        self.assertTrue(fname.endswith("-package.zip"))
        self.assertEqual(ctype, "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            for required in ("gtd-dossier.html", "gtd-provenance.jsonld", "OPEN-FIRST.html", "SHA256SUMS.txt"):
                self.assertIn(required, names)
            sums_lines = zf.read("SHA256SUMS.txt").decode("utf-8").strip().splitlines()
            self.assertTrue(sums_lines)
            for line in sums_lines:
                expected_hash, rel_name = line.split(None, 1)
                rel_name = rel_name.strip()
                self.assertIn(rel_name, names)
                self.assertEqual(_sha256_bytes(zf.read(rel_name)), expected_hash, msg=rel_name)

    def test_csv_and_xlsx_have_five_trailing_gtd_columns(self) -> None:
        expected_tail = ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"]
        _fn_csv, _ct_csv, csv_bytes = export.export_journal_bundle(scope="all_phones", formats=["csv"])
        rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
        self.assertEqual(rows[0][-5:], expected_tail)

        _fn_xlsx, _ct_xlsx, xlsx_bytes = export.export_journal_bundle(scope="all_phones", formats=["xlsx"])
        wb_obj = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
        ws = wb_obj["Journal Activities"]
        # Find the header row ending with expected_tail
        header_row = next(
            row for row in ws.iter_rows(values_only=True)
            if list(row[-5:]) == expected_tail
        )
        self.assertEqual(list(header_row[-5:]), expected_tail)


class TestJournalServerRoutesV062(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.seeded = _seed_devices_and_session()
        self.logs_dir = self.data_dir / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.log_bytes = b"line1=alpha\nline2=beta\nline3=gamma\n"
        (self.logs_dir / "capture.log").write_bytes(self.log_bytes)
        (self.logs_dir / "dump.xml").write_text("<hierarchy><node text='OK'/></hierarchy>\n", encoding="utf-8")
        (self.logs_dir / "binary.exe").write_bytes(b"MZ\x90\x00")
        self.log_sha = _sha256_bytes(self.log_bytes)

        class _TestServer(ThreadingHTTPServer):
            preview = True

        self.httpd = _TestServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def _request(self, method: str, path: str, body: dict | None = None, *, token: str | None = server.TOKEN):
        headers: dict[str, str] = {}
        data: bytes | None = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if token is not None:
            headers["X-PUMA-Token"] = token
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers.items()), err.read()

    def test_occ_amend_returns_http_409(self) -> None:
        created = journal_store.add_manual_entry({"activity": "HTTP OCC test"})
        st, _, raw = self._request(
            "POST",
            f"/api/journal/entries/{created['id']}/amend",
            {"reason": "First edit", "expected_revision": 1},
        )
        self.assertEqual(st, 201, msg=raw)
        st2, _, raw2 = self._request(
            "POST",
            f"/api/journal/entries/{created['id']}/amend",
            {"reason": "Stale edit", "expected_revision": 1},
        )
        self.assertEqual(st2, 409, msg=raw2)
        payload = json.loads(raw2.decode("utf-8"))
        self.assertIn("current", payload)
        self.assertEqual(payload["current"]["revision_n"], 2)

    def test_saved_filters_delete_csrf_protection(self) -> None:
        st, _, raw = self._request(
            "POST",
            "/api/journal/saved-filters",
            {"name": "Only WhatsApp", "record_scope": "effective_only", "where_clause": "app = 'WhatsApp'"},
        )
        self.assertEqual(st, 201, msg=raw)
        fid = json.loads(raw.decode("utf-8"))["id"]

        # DELETE without CSRF token must return 403
        st_no_tok, _, _ = self._request("DELETE", f"/api/journal/saved-filters/{fid}", token=None)
        self.assertEqual(st_no_tok, 403)
        st_bad_tok, _, _ = self._request("DELETE", f"/api/journal/saved-filters/{fid}", token="wrong-token")
        self.assertEqual(st_bad_tok, 403)

        # DELETE with valid CSRF token succeeds
        st_ok, _, raw_ok = self._request("DELETE", f"/api/journal/saved-filters/{fid}")
        self.assertEqual(st_ok, 200, msg=raw_ok)
        self.assertFalse(any(f["id"] == fid for f in json.loads(raw_ok.decode("utf-8"))["saved_filters"]))

    def test_evidence_snippet_traversal_extension_and_valid_reads(self) -> None:
        # Traversal via .. -> 403
        q_trav = urllib.parse.urlencode({"path": "../outside.log"})
        st, _, _ = self._request("GET", f"/api/journal/evidence-snippet?{q_trav}", token=None)
        self.assertEqual(st, 403)

        # Absolute path outside DATA -> 403
        outside = Path(tempfile.gettempdir()) / "not-in-puma-data.log"
        q_abs = urllib.parse.urlencode({"path": str(outside)})
        st, _, _ = self._request("GET", f"/api/journal/evidence-snippet?{q_abs}", token=None)
        self.assertEqual(st, 403)

        # Disallowed extension -> 400
        q_ext = urllib.parse.urlencode({"path": "logs/binary.exe"})
        st, _, _ = self._request("GET", f"/api/journal/evidence-snippet?{q_ext}", token=None)
        self.assertEqual(st, 400)

        # Valid .log and .xml reads
        q_log = urllib.parse.urlencode({"path": "logs/capture.log", "max_lines": "2"})
        st, _, raw = self._request("GET", f"/api/journal/evidence-snippet?{q_log}", token=None)
        self.assertEqual(st, 200, msg=raw)
        log_doc = json.loads(raw.decode("utf-8"))
        self.assertTrue(log_doc["ok"])
        self.assertTrue(log_doc["truncated"])
        self.assertEqual(log_doc["line_count"], 2)
        self.assertIn("line1=alpha", log_doc["snippet"])

        q_xml = urllib.parse.urlencode({"path": "logs/dump.xml"})
        st, _, raw = self._request("GET", f"/api/journal/evidence-snippet?{q_xml}", token=None)
        self.assertEqual(st, 200, msg=raw)
        xml_doc = json.loads(raw.decode("utf-8"))
        self.assertEqual(xml_doc["suffix"], ".xml")
        self.assertIn("<hierarchy>", xml_doc["snippet"])

    def test_evidence_verify_match_mismatch_missing_and_traversal(self) -> None:
        # Matching SHA-256
        st, _, raw = self._request(
            "POST",
            "/api/journal/evidence/verify",
            {"path": "logs/capture.log", "expected_sha256": self.log_sha},
        )
        self.assertEqual(st, 200, msg=raw)
        doc = json.loads(raw.decode("utf-8"))
        self.assertTrue(doc["ok"])
        self.assertTrue(doc["present_on_disk"])
        self.assertIs(doc["hash_match"], True)
        self.assertEqual(doc["sha256_actual"], self.log_sha)

        # Mismatching SHA-256
        st, _, raw = self._request(
            "POST",
            "/api/journal/evidence/verify",
            {"path": "logs/capture.log", "expected_sha256": "0" * 64},
        )
        self.assertEqual(st, 200, msg=raw)
        doc_mm = json.loads(raw.decode("utf-8"))
        self.assertTrue(doc_mm["present_on_disk"])
        self.assertIs(doc_mm["hash_match"], False)

        # Missing file
        st, _, raw = self._request(
            "POST",
            "/api/journal/evidence/verify",
            {"path": "logs/missing.log", "expected_sha256": self.log_sha},
        )
        self.assertEqual(st, 200, msg=raw)
        doc_miss = json.loads(raw.decode("utf-8"))
        self.assertFalse(doc_miss["ok"])
        self.assertFalse(doc_miss["present_on_disk"])
        self.assertIs(doc_miss["hash_match"], False)

        # Path traversal -> 403
        st, _, _ = self._request("POST", "/api/journal/evidence/verify", {"path": "../secret.log"})
        self.assertEqual(st, 403)

    def test_evidence_file_image_serving_traversal_and_extension(self) -> None:
        shots_dir = self.data_dir / "shots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        png_bytes = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
            b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        (shots_dir / "moto.png").write_bytes(png_bytes)

        # Valid PNG inline
        q_ok = urllib.parse.urlencode({"path": "shots/moto.png"})
        st, hdrs, raw = self._request("GET", f"/api/journal/evidence-file?{q_ok}", token=None)
        self.assertEqual(st, 200, msg=raw)
        self.assertEqual(hdrs.get("Content-Type"), "image/png")
        self.assertEqual(raw, png_bytes)
        self.assertNotIn("Content-Disposition", hdrs)

        # Valid PNG download
        q_dl = urllib.parse.urlencode({"path": "shots/moto.png", "download": "1"})
        st_dl, hdrs_dl, raw_dl = self._request("GET", f"/api/journal/evidence-file?{q_dl}", token=None)
        self.assertEqual(st_dl, 200, msg=raw_dl)
        self.assertIn("attachment", hdrs_dl.get("Content-Disposition", ""))

        # Relative traversal -> 403
        q_trav = urllib.parse.urlencode({"path": "../escape.png"})
        st_trav, _, _ = self._request("GET", f"/api/journal/evidence-file?{q_trav}", token=None)
        self.assertEqual(st_trav, 403)

        # Absolute path outside DATA -> 403
        outside = Path(tempfile.gettempdir()) / "outside-puma-test.png"
        q_abs = urllib.parse.urlencode({"path": str(outside)})
        st_abs, _, _ = self._request("GET", f"/api/journal/evidence-file?{q_abs}", token=None)
        self.assertEqual(st_abs, 403)

        # Disallowed extension -> 400
        q_exe = urllib.parse.urlencode({"path": "logs/binary.exe"})
        st_exe, _, _ = self._request("GET", f"/api/journal/evidence-file?{q_exe}", token=None)
        self.assertEqual(st_exe, 400)

        # Missing PNG inside DATA -> 404
        q_miss = urllib.parse.urlencode({"path": "shots/missing.png"})
        st_miss, _, _ = self._request("GET", f"/api/journal/evidence-file?{q_miss}", token=None)
        self.assertEqual(st_miss, 404)


class TestV062StaticUiInvariants(unittest.TestCase):
    def test_journal_js_modules_safety_accessibility_and_keyboard_guards(self) -> None:
        files = {
            "journal-workspace.js": MODULES_DIR / "journal-workspace.js",
            "journal-where.js": MODULES_DIR / "journal-where.js",
            "journal-evidence.js": MODULES_DIR / "journal-evidence.js",
        }
        stripped_map: dict[str, str] = {}
        for name, path in files.items():
            self.assertTrue(path.is_file(), f"Missing {path}")
            src = path.read_text(encoding="utf-8")
            stripped = _strip_js_comments(src)
            stripped_map[name] = stripped
            self.assertIsNone(re.search(r"\beval\s*\(", stripped), f"Forbidden eval( in {name}")
            self.assertIsNone(re.search(r"\bnew\s+Function\b", stripped), f"Forbidden new Function in {name}")
            self.assertIsNone(re.search(r"\bonclick\s*=", stripped), f"Forbidden inline onclick= in {name}")
            self.assertIsNone(
                re.search(r"\bonclick\s*=\s*[\"'`]", stripped, re.IGNORECASE),
                f"Forbidden inline onclick= attribute in {name}",
            )
            self.assertIsNone(re.search(r"\bwindow\.open\s*\(", stripped), f"Forbidden window.open( in {name}")

        # Also validate all modular ui/journal/*.js files
        journal_dir = UI_DIR / "journal"
        self.assertTrue(journal_dir.is_dir(), "Missing ui/journal directory")
        for jpath in sorted(journal_dir.glob("*.js")):
            jsrc = jpath.read_text(encoding="utf-8")
            jstripped = _strip_js_comments(jsrc)
            self.assertIsNone(re.search(r"\beval\s*\(", jstripped), f"Forbidden eval( in {jpath.name}")
            self.assertIsNone(re.search(r"\bnew\s+Function\b", jstripped), f"Forbidden new Function in {jpath.name}")
            self.assertIsNone(re.search(r"\bonclick\s*=", jstripped), f"Forbidden inline onclick= in {jpath.name}")
            self.assertIsNone(re.search(r"\bwindow\.open\s*\(", jstripped), f"Forbidden window.open( in {jpath.name}")
            self.assertIsNone(re.search(r'target\s*=\s*["\']_blank["\']', jstripped, re.IGNORECASE), f"Forbidden target=_blank in {jpath.name}")

        ws_code = stripped_map["journal-workspace.js"]
        self.assertIn("renderShellSkeleton", ws_code)
        self.assertIn("bindJournalShortcuts", ws_code)
        self.assertIn("createEvidenceLightbox", ws_code)
        self.assertIn("createHoverPeek", ws_code)
        grid_code = _strip_js_comments((journal_dir / "grid.js").read_text(encoding="utf-8"))
        self.assertIn('role="grid"', grid_code)
        self.assertIn("aria-multiselectable", grid_code)
        sc_code = _strip_js_comments((journal_dir / "shortcuts.js").read_text(encoding="utf-8"))
        self.assertIn("ctrlKey", sc_code)
        self.assertIn("metaKey", sc_code)
        self.assertIn("altKey", sc_code)
        self.assertIn("isEditableTarget", sc_code)
        self.assertIn("isContentEditable", sc_code)

        # Also validate ui/journal/tokens.css dark & light WCAG AA contrast
        tok_css = (journal_dir / "tokens.css").read_text(encoding="utf-8")
        self.assertIn("--ov-text-base", tok_css)
        self.assertIn("--ov-bg-surface", tok_css)
        self.assertIn("ov-bar-1", tok_css)
        self.assertIn("ov-bar-2", tok_css)

        ev_code = stripped_map["journal-evidence.js"]
        self.assertIn("ctrlKey", ev_code)
        self.assertIn("metaKey", ev_code)
        self.assertIn("altKey", ev_code)
        self.assertIn("isContentEditable", ev_code)

    def test_concept_shell_css_ov_tokens_wcag_aa_and_scopes_grid(self) -> None:
        css = (UI_DIR / "concept-shell.css").read_text(encoding="utf-8")
        # Responsive 3x2 scopes grid
        self.assertRegex(css, r"\.ic-j-scopes\s*\{[^}]*grid-template-columns\s*:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)")
        self.assertRegex(css, r"@media\s*\(max-width:\s*899px\)\s*\{\s*\.ic-j-scopes\s*\{\s*grid-template-columns\s*:\s*repeat\(2,")

        # Extract light and dark --ov-* token blocks
        light_m = re.search(
            r'\.ov-settings-popover\s*\{\s*color-scheme:\s*light;(.*?)\}',
            css,
            re.DOTALL,
        )
        dark_m = re.search(
            r'\[data-journal-theme="dark"\]\s*\{\s*color-scheme:\s*dark;(.*?)\}',
            css,
            re.DOTALL,
        )
        self.assertIsNotNone(light_m, "Missing light --ov-* token block")
        self.assertIsNotNone(dark_m, "Missing dark --ov-* token block")

        def _parse_vars(block: str) -> dict[str, str]:
            return {k: v.strip() for k, v in re.findall(r"(--ov-[a-z0-9-]+)\s*:\s*([^;]+);", block)}

        light_vars = _parse_vars(light_m.group(1))
        dark_vars = _parse_vars(dark_m.group(1))
        for label, tokens in (("light", light_vars), ("dark", dark_vars)):
            for key in ("--ov-bg-surface", "--ov-bg-base", "--ov-text-primary", "--ov-text-secondary", "--ov-text-muted", "--ov-accent"):
                self.assertIn(key, tokens, f"Missing {key} in {label} theme")
            # WCAG AA >= 4.5:1 for body & muted text on primary surface
            self.assertGreaterEqual(_contrast_ratio(tokens["--ov-text-primary"], tokens["--ov-bg-surface"]), 4.5, f"{label} primary")
            self.assertGreaterEqual(_contrast_ratio(tokens["--ov-text-secondary"], tokens["--ov-bg-surface"]), 4.5, f"{label} secondary")
            self.assertGreaterEqual(_contrast_ratio(tokens["--ov-text-muted"], tokens["--ov-bg-surface"]), 4.5, f"{label} muted")

    def test_workspace_state_column_order_persistence_and_migration(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            old_data = wb.DATA
            wb.DATA = Path(td)
            try:
                wb.setup()
                with wb.transaction() as db:
                    # Simulate legacy journal_workspace_state without column_order_json
                    db.execute("DROP TABLE IF EXISTS journal_workspace_state")
                    db.execute(
                        """CREATE TABLE journal_workspace_state (
                            id INTEGER PRIMARY KEY CHECK (id = 1),
                            record_scope TEXT NOT NULL DEFAULT 'effective_only',
                            where_clause TEXT NOT NULL DEFAULT '',
                            sort_spec_json TEXT NOT NULL DEFAULT '[{"col":"started_at","dir":"desc"}]',
                            hidden_columns_json TEXT NOT NULL DEFAULT '[]',
                            density TEXT NOT NULL DEFAULT 'detailed',
                            theme TEXT NOT NULL DEFAULT 'auto',
                            hover_preview INTEGER NOT NULL DEFAULT 1,
                            show_system_audit INTEGER NOT NULL DEFAULT 0,
                            sort_mode TEXT NOT NULL DEFAULT 'physical',
                            inspector_open INTEGER NOT NULL DEFAULT 1,
                            inspector_tab TEXT NOT NULL DEFAULT 'record',
                            updated_at TEXT NOT NULL
                        )"""
                    )
                    journal_store.ensure_schema(db)
                    cols = {r[1] for r in db.execute("PRAGMA table_info(journal_workspace_state)").fetchall()}
                    self.assertIn("column_order_json", cols)

                st0 = journal_store.get_workspace_state()
                self.assertEqual(st0["column_order"], [])

                desired = ["id", "app", "device", "device", "", "activity", "timestamp", "state"]
                st1 = journal_store.update_workspace_state({"column_order": desired})
                self.assertEqual(st1["column_order"], ["id", "app", "device", "activity", "timestamp", "state"])
                self.assertEqual(journal_store.get_workspace_state()["column_order"], st1["column_order"])

                st2 = journal_store.update_workspace_state({"column_order": []})
                self.assertEqual(st2["column_order"], [])
            finally:
                wb.DATA = old_data

    def test_manual_entry_and_amend_file_attachments(self) -> None:
        import base64
        with tempfile.TemporaryDirectory() as td:
            old_data = wb.DATA
            wb.DATA = Path(td)
            try:
                wb.setup()
                png_bytes = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
                log_bytes = b"13:01:13 INFO manual note check\n"
                with self.assertRaises(ValueError):
                    journal_store.add_manual_entry({
                        "activity": "Bad upload",
                        "attachments": [{"filename": "bad.exe", "content_base64": base64.b64encode(b"MZ").decode()}],
                    })
                entry = journal_store.add_manual_entry({
                    "activity": "Manual photo capture",
                    "app_name": "Camera",
                    "attachments": [
                        {"filename": "photo check.png", "content_base64": base64.b64encode(png_bytes).decode()},
                        {"filename": "capture.log", "content_base64": base64.b64encode(log_bytes).decode()},
                    ],
                })
                refs = entry["evidence_refs"]
                self.assertEqual(len(refs), 2)
                self.assertEqual(refs[0]["kind"], "screenshot")
                self.assertEqual(refs[1]["kind"], "log")
                self.assertTrue(Path(refs[0]["path"]).resolve().is_relative_to((wb.DATA / "journal_attachments").resolve()))
                ver = journal_store.verify_evidence_file(refs[0]["path"], refs[0]["sha256"])
                self.assertTrue(ver["hash_match"])
                img_bytes, media, _ = journal_store.read_evidence_image(refs[0]["path"])
                self.assertEqual(img_bytes, png_bytes)
                self.assertEqual(media, "image/png")
                snip = journal_store.read_evidence_snippet(refs[1]["path"])
                self.assertIn("manual note check", snip["snippet"])

                amended = journal_store.amend_entry(entry["id"], {
                    "reason": "Added extra log",
                    "expected_revision": 1,
                    "attachments": [{"filename": "extra.xml", "content_base64": base64.b64encode(b"<ui/>").decode()}],
                })
                self.assertEqual(len(amended["evidence_refs"]), 3)
                self.assertEqual(amended["evidence_refs"][2]["kind"], "xml")
            finally:
                wb.DATA = old_data

    def test_cycle8_dual_clock_multiselect_export_and_cross_phone_accounts(self) -> None:
        import farm_domain
        import export as exp_mod
        from openpyxl import load_workbook
        import io
        import tempfile

        old_data = wb.DATA
        with tempfile.TemporaryDirectory() as td:
            wb.DATA = Path(td)
            try:
                wb.setup()
                with wb.transaction() as db:
                    d1 = "a" * 64
                    d2 = "b" * 64
                    for did, ser, alias in [(d1, "SER-C8-1", "Moto One"), (d2, "SER-C8-2", "Moto Two")]:
                        db.execute(
                            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                            (did, ser, alias, "2026-12-20T00:00:00+00:00", json.dumps({"platform": "android", "timezone": "Europe/London", "clock_offset_ms": 0})),
                        )
                        db.execute(
                            "INSERT OR REPLACE INTO device_epochs (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, os_build, security_patch, created_by) VALUES (?, ?, 1, 'Initial', 'Test', '2026-12-20T00:00:00+00:00', 1, '13', '', '', 'practitioner')",
                            (f"ep-{did[:8]}", did),
                        )
                # Manual phone clock override
                updated = wb.set_device_clock(d1, {"timezone": "America/New_York", "custom_time_iso": "2026-12-20T02:00:00+00:00", "clear": False})
                self.assertEqual(updated["manual_timezone"], "America/New_York")
                cleared = wb.set_device_clock(d1, {"clear": True})
                self.assertEqual(cleared["manual_timezone"], "")
                wb.set_device_clock(d1, {"timezone": "Europe/London", "custom_time_iso": "2026-12-20T02:00:00+00:00", "clear": False})

                # Cross-phone accounts & contact binding with create_target_account
                a1 = farm_domain.save_account({"device_id": d1, "app_package": "com.snapchat.android", "display_name": "Tony Stark", "login_identifier": "tony1"})
                bind = farm_domain.add_account_contact(a1["id"], {
                    "app_package": "com.snapchat.android",
                    "exact_display_name": "Wade Wilson",
                    "target_identifier": "wwilson1",
                    "target_device_id": d2,
                    "create_target_account": True,
                })
                self.assertTrue(bind.get("target_account_id"))
                matches = farm_domain.search_accounts_across_phones("com.snapchat.android", "Wade")
                self.assertTrue(any(m["identifier"] == "wwilson1" and (m["device_id"] == d2 or m["target_device_id"] == d2) for m in matches))

                # Multi-select export & dual timestamp columns
                e1 = journal_store.add_manual_entry({"device_id": d1, "activity": "Msg 1", "app_name": "Snapchat"})
                e2 = journal_store.add_manual_entry({"device_id": d2, "activity": "Msg 2", "app_name": "Snapchat"})
                self.assertTrue(e1["id"] and e2["id"])
                listed = journal_store.list_entries(device_ids=[d1, d2])["entries"]
                self.assertEqual(len(listed), 2)
                self.assertEqual(listed[0]["device_clock_source"] in ("manual", "adb", ""), True)
                _, _, xlsx_bytes = exp_mod.export_journal_bundle(scope="phone", device_ids=[d1, d2], formats=["xlsx"], tz_name="Europe/London")
                ws = load_workbook(io.BytesIO(xlsx_bytes))["Journal Activities"]
                hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
                self.assertIn("Date & time (Journal)", hdrs)
                self.assertIn("Phone date & time", hdrs)
                self.assertIn("Phone timezone / offset", hdrs)

                # Stub stripping & full GTL preservation
                shot_dir = wb.DATA / "executions" / "att1"
                shot_dir.mkdir(parents=True, exist_ok=True)
                png = shot_dir / "step-01-test.png"
                png.write_bytes(b"\x89PNG\r\n\x1a\n")
                gtl = shot_dir / "puma_gtl.log"
                gtl.write_text("X" * 800, encoding="utf-8")
                cleaned_refs, _, _ = journal_store._discover_and_clean_evidence_refs(
                    [{"kind": "screenshot", "path": str(png)}, {"kind": "run", "run_id": "abc"}, {"kind": "ledger", "head": "def"}],
                    gtl_log="G" * 700,
                )
                kinds = [r["kind"] for r in cleaned_refs]
                self.assertNotIn("run", kinds)
                self.assertNotIn("ledger", kinds)
                self.assertIn("gtl", kinds)
            finally:
                wb.DATA = old_data

    def test_cycle8d_fixes(self):
        import tempfile
        import export as exp_mod
        import farm_domain
        import journal_store
        import workbench as wb

        repo_root = Path(__file__).resolve().parent.parent
        # 1. Custodian & Bench location inputs removed from device UI files
        for rel in ("ui/modules/device-workspace.js", "ui/views-devices.js"):
            src = (repo_root / rel).read_text(encoding="utf-8")
            self.assertNotIn('data-ov-field="custodian"', src, rel)
            self.assertNotIn('data-ov-field="location"', src, rel)
            self.assertNotIn('name="custodian"', src, rel)
            self.assertNotIn('name="location"', src, rel)
            self.assertNotIn("Custodian / Location", src, rel)
        exp_src = (repo_root / "export.py").read_text(encoding="utf-8")
        self.assertNotIn("Custodian / Bench location", exp_src)

        old_data = wb.DATA
        with tempfile.TemporaryDirectory() as td:
            wb.DATA = Path(td)
            try:
                wb.setup()
                d1 = "c" * 64
                d2 = "d" * 64
                with wb.transaction() as db:
                    for did, ser, alias in [(d1, "SER-C8D-1", "Moto Alpha"), (d2, "SER-C8D-2", "Moto Beta")]:
                        db.execute(
                            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                            (did, ser, alias, "2026-12-20T00:00:00+00:00", json.dumps({"platform": "android", "android": "13"})),
                        )
                        db.execute(
                            "INSERT OR REPLACE INTO device_epochs (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, os_build, security_patch, created_by) VALUES (?, ?, 1, 'Initial', 'Test', '2026-12-20T00:00:00+00:00', 1, '13', 'BUILD1', '2024-01-01', 'practitioner')",
                            (f"ep-{did[:8]}", did),
                        )
                    # Seed snode + duplicate recact attempted_execution + standalone not_executed attempted_execution
                    journal_store.ensure_schema(db)
                    journal_store._insert_entry_row(db, {
                        "entry_kind": "automated_action",
                        "device_id": d1,
                        "device_label": "Moto Alpha",
                        "device_epoch_id": f"ep-{d1[:8]}",
                        "scenario_run_id": "srun-test8d",
                        "node_id": "n-1",
                        "action_label": "Send message",
                        "run_outcome": "uncertain",
                        "source_key": "snode:srun-test8d:n-1:i1:r1:a1",
                        "_skip_ledger": True,
                    })
                    journal_store._insert_entry_row(db, {
                        "entry_kind": "automated_action",
                        "device_id": d1,
                        "device_label": "Moto Alpha",
                        "device_epoch_id": f"ep-{d1[:8]}",
                        "scenario_run_id": "srun-test8d",
                        "node_id": "n-1",
                        "action_label": "Send message",
                        "run_outcome": "returned, unconfirmed",
                        "parameters": {"class": "attempted_execution"},
                        "source_key": "recact:ra-dup-1",
                        "_skip_ledger": True,
                    })
                    journal_store._insert_entry_row(db, {
                        "entry_kind": "automated_action",
                        "device_id": d1,
                        "device_label": "Moto Alpha",
                        "device_epoch_id": f"ep-{d1[:8]}",
                        "scenario_run_id": "srun-test8d",
                        "node_id": "n-2",
                        "action_label": "Send snap",
                        "run_outcome": "not executed",
                        "parameters": {"class": "attempted_execution"},
                        "source_key": "recact:ra-notexec-2",
                        "_skip_ledger": True,
                    })

                # 2. attempted_execution stubs hidden when include_system_audit=False, visible when True
                clean_rows = journal_store.list_entries(include_system_audit=False)["entries"]
                all_rows = journal_store.list_entries(include_system_audit=True)["entries"]
                self.assertEqual(len(clean_rows), 1)
                self.assertEqual(clean_rows[0]["source_key"], "snode:srun-test8d:n-1:i1:r1:a1")
                self.assertEqual(len(all_rows), 3)

                # 3. include_archived_epochs=False hides entries from closed epochs
                farm_domain.start_device_epoch(d1, {"reason": "Factory wipe / test"})
                after_wipe_all = journal_store.list_entries(include_system_audit=False, include_archived_epochs=True)["entries"]
                after_wipe_active = journal_store.list_entries(include_system_audit=False, include_archived_epochs=False)["entries"]
                self.assertEqual(len(after_wipe_all), 1)
                self.assertEqual(len(after_wipe_active), 0)

                # 4. OS update detection + confirm_version_change_to_journal writes confirmed Journal entry
                with wb.transaction() as db:
                    farm_domain.record_discovery_for_device(db, d2, "SER-C8D-2", {
                        "state": "device",
                        "transport": "USB ADB",
                        "android": "13",
                        "android_build": "T1S1",
                        "security_patch": "2024-01-01",
                        "packages": [],
                    }, "2026-12-20T00:01:00+00:00", {})
                    farm_domain.record_discovery_for_device(db, d2, "SER-C8D-2", {
                        "state": "device",
                        "transport": "USB ADB",
                        "android": "14",
                        "android_build": "U2S1",
                        "security_patch": "2025-02-01",
                        "packages": [],
                    }, "2026-12-20T00:02:00+00:00", {})
                ws2 = farm_domain.get_device_workspace(d2)
                pending = ws2.get("pending_version_changes") or []
                os_tasks = [p for p in pending if p["task_type"] == "os_version_change"]
                self.assertEqual(len(os_tasks), 1)
                res = farm_domain.confirm_version_change_to_journal(d2, {
                    "task_id": os_tasks[0]["id"],
                    "installed_at": "2026-12-19T09:15:00+00:00",
                    "note": "Verified on handset settings",
                })
                self.assertTrue(res["ok"])
                self.assertFalse(res["dismissed"])
                self.assertEqual(res["entry"]["practitioner_outcome"], "confirmed")
                self.assertEqual(res["entry"]["started_at"], "2026-12-19T09:15:00+00:00")
                ws2_after = farm_domain.get_device_workspace(d2)
                self.assertEqual(len([p for p in (ws2_after.get("pending_version_changes") or []) if p["task_type"] == "os_version_change"]), 0)

                # 5. Multi-phone export uses "Selected phones (2)" and stem "puma-journal-phones"
                ctx = exp_mod._collect_journal_export_context(scope="phone", device_ids=[d1, d2], tz_name="Europe/London")
                self.assertEqual(ctx["scope_label"], "Selected phones (2)")
                self.assertEqual(ctx["stem"], "puma-journal-phones")
            finally:
                wb.DATA = old_data

    def test_cycle8e_blueprint_validation_and_journal_expansion(self):
        import tempfile
        import action_catalog
        import journal_store
        import workbench as wb

        # 1. Case-insensitive boolean parsing and clean JSON error guard
        bool_field = {"kind": "boolean", "name": "front_camera"}
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "True"), True)
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "False"), False)
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "true"), True)
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "false"), False)
        with self.assertRaises(ValueError) as ctx_bool:
            action_catalog.blueprint_parameter_literal(bool_field, "yes_please")
        self.assertEqual(str(ctx_bool.exception), "Enter true or false.")
        with self.assertRaises(ValueError) as ctx_json:
            action_catalog.blueprint_parameter_literal({"kind": "json", "name": "payload"}, "not-json")
        self.assertNotIn("Expecting value", str(ctx_json.exception))
        self.assertIn("Enter a valid json", str(ctx_json.exception))

        # 2. Multi-phone workflow blueprint has zero capitalised "True"/"False" strings
        repo_root = Path(__file__).resolve().parent.parent
        bp_text = (repo_root / "blueprints" / "two-phone-multi-app-workflow.yaml").read_text(encoding="utf-8")
        self.assertNotIn('"True"', bp_text)
        self.assertNotIn('"False"', bp_text)

        # 3. sync_from_existing_history expands blueprint nodes so child steps backfill with real app/action/label
        old_data = wb.DATA
        with tempfile.TemporaryDirectory() as td:
            wb.DATA = Path(td)
            try:
                wb.setup()
                dev_id = "e" * 64
                bp_snap = {
                    "id": "bp-c8e-demo",
                    "name": "Demo BP",
                    "version": "1.0",
                    "revision": 1,
                    "roles": [{"id": "phone_a", "label": "Phone A"}],
                    "steps": [
                        {
                            "id": "s1",
                            "kind": "action",
                            "role_id": "phone_a",
                            "app_id": "snapchat",
                            "action_id": "send_message",
                            "label": "Send intro ping",
                            "inputs": {"conversation": "Tony Stark", "message": "Hello from BP"},
                        },
                        {
                            "id": "s2",
                            "kind": "action",
                            "role_id": "phone_a",
                            "app_id": "google_chrome",
                            "action_id": "visit_url_new_tab",
                            "label": "Open docs page",
                            "inputs": {"url_string": "https://example.org"},
                        },
                    ],
                    "edges": [{"id": "be1", "from": "s1", "to": "s2", "condition": "always"}],
                    "exposed_params": [],
                }
                scn_body = {
                    "id": "scn-c8e",
                    "name": "BP Expansion Test",
                    "revision": 1,
                    "seed": 1,
                    "nodes": [
                        {
                            "id": "bp-1",
                            "kind": "blueprint",
                            "app_id": "blueprint",
                            "action_id": "bp-c8e-demo",
                            "label": "Demo BP",
                            "device_id": dev_id,
                            "blueprint": {
                                "blueprint_id": "bp-c8e-demo",
                                "version": "1.0",
                                "revision": 1,
                                "role_bindings": {"phone_a": dev_id},
                                "param_values": {},
                                "pinned_snapshot": bp_snap,
                            },
                        }
                    ],
                    "edges": [],
                }
                with wb.transaction() as db:
                    db.execute(
                        "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                        (dev_id, "SER-C8E-1", "Moto Test", "2026-12-20T00:00:00+00:00", json.dumps({"platform": "android"})),
                    )
                    db.execute(
                        "INSERT OR REPLACE INTO scenarios (id, name, revision, seed, body, updated_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ("scn-c8e", "BP Expansion Test", 1, 1, json.dumps(scn_body), "2026-12-20T00:00:00+00:00", "2026-12-20T00:00:00+00:00"),
                    )
                    db.execute(
                        """INSERT INTO scenario_runs
                           (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, validation_json, log_text, fitness_json, run_ids_json)
                           VALUES (?, ?, ?, ?, ?, ?, ?, '{}', '', '{}', '[]')""",
                        ("srun-c8e", "scn-c8e", 1, "completed", "2026-12-20T00:01:00+00:00", "2026-12-20T00:02:00+00:00", "ok"),
                    )
                    db.execute(
                        """INSERT INTO scenario_node_runs
                           (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, error, run_id, gtl_log, screenshot_path)
                           VALUES (?, ?, ?, 1, 'passed', ?, ?, 'ok', '', '', '', '')""",
                        ("srun-c8e", "bp-1__s1", dev_id, "2026-12-20T00:01:05+00:00", "2026-12-20T00:01:10+00:00"),
                    )
                    db.execute(
                        """INSERT INTO scenario_node_runs
                           (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, error, run_id, gtl_log, screenshot_path)
                           VALUES (?, ?, ?, 1, 'passed', ?, ?, 'ok', '', '', '', '')""",
                        ("srun-c8e", "bp-1__s2", dev_id, "2026-12-20T00:01:15+00:00", "2026-12-20T00:01:20+00:00"),
                    )
                journal_store.sync_from_existing_history()
                rows = journal_store.list_entries(scenario_run_id="srun-c8e")["entries"]
                self.assertEqual(len(rows), 2)
                by_nid = {r["node_id"]: r for r in rows}
                self.assertEqual(by_nid["bp-1__s1"]["app_id"], "snapchat")
                self.assertEqual(by_nid["bp-1__s1"]["action_id"], "send_message")
                self.assertEqual(by_nid["bp-1__s1"]["action_label"], "Send intro ping")
                self.assertEqual(by_nid["bp-1__s1"]["parameters"].get("message"), "Hello from BP")
                self.assertEqual(by_nid["bp-1__s2"]["app_id"], "google_chrome")
                self.assertEqual(by_nid["bp-1__s2"]["action_id"], "visit_url_new_tab")
                self.assertEqual(by_nid["bp-1__s2"]["action_label"], "Open docs page")
            finally:
                wb.DATA = old_data


if __name__ == "__main__":
    unittest.main()
