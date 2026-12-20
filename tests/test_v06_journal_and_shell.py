"""v0.6.0-beta.1 tests: append-only Run Journal, scoped exports, HTTP routes, and shell invariants."""

from __future__ import annotations

import atexit
import csv
import hashlib
from html.parser import HTMLParser
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
CANVAS_HTML = UI_DIR / "canvas.html"

_MODULE_TMP = tempfile.TemporaryDirectory(prefix="puma-v06-journal-init-")
atexit.register(_MODULE_TMP.cleanup)
os.environ.setdefault("PUMA_WORKBENCH_DATA", _MODULE_TMP.name)

import execution_ledger  # noqa: E402
import export  # noqa: E402
import journal_store  # noqa: E402
import migrations  # noqa: E402
import server  # noqa: E402
import session_recorder  # noqa: E402
import workbench as wb  # noqa: E402

VOID_TAGS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img",
        "input", "link", "meta", "param", "source", "track", "wbr",
    }
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_isolated_data(test_case: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-v06-test-")
    test_case.addCleanup(tmp.cleanup)
    data_dir = Path(tmp.name)
    patcher = mock.patch.object(wb, "DATA", data_dir)
    patcher.start()
    test_case.addCleanup(patcher.stop)
    wb.setup()
    return data_dir


def _seed_devices_and_history() -> dict[str, str]:
    """Seed two devices, an active epoch, a scenario run/node, and a recording session."""
    dev_a = "a" * 64
    dev_b = "b" * 64
    srun_id = "srun-v06-001"
    sess_id = "sess-v06-001"
    with wb.transaction() as db:
        db.execute(
            "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (dev_a, "SER-ALPHA-01", "Pixel Alpha", "2026-07-19T08:00:00.000Z", json.dumps({"model": "Pixel 8"})),
        )
        db.execute(
            "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (dev_b, "SER-BETA-02", "Moto Beta", "2026-07-19T08:00:00.000Z", json.dumps({"model": "Moto G32"})),
        )
        migrations.ensure_device_epoch(db, dev_a, os_version="14", started_at="2026-07-19T08:00:00.000Z")
        migrations.ensure_device_epoch(db, dev_b, os_version="13", started_at="2026-07-19T08:00:00.000Z")
        db.execute(
            """INSERT INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at, summary)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (srun_id, "scn-v06", 1, "completed", "2026-07-19T09:00:00.000Z", "2026-07-19T09:00:05.000Z", "Done"),
        )
        db.execute(
            """INSERT INTO scenario_node_runs
               (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, run_id, screenshot_path)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                srun_id, "node-hist-1", dev_a, 1, "passed",
                "2026-07-19T09:00:00.000Z", "2026-07-19T09:00:02.500Z",
                "ok", "run-hist-1", "shots/step1.png",
            ),
        )
        session_recorder.ensure_schema(db)
        db.execute(
            """INSERT INTO canvas_recording_sessions
               (id, name, status, started_at, stopped_at, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                sess_id, "July Field Session", "stopped",
                "2026-07-19T10:00:00.000Z", "2026-07-19T10:30:00.000Z",
                "2026-07-19T10:00:00.000Z", "2026-07-19T10:30:00.000Z",
            ),
        )
        db.execute(
            """INSERT INTO canvas_recording_activities
               (id, session_id, seq, occurred_at, recorded_at, device_label, device_id,
                application, app_id, app_package, app_version, supported_version, activity,
                details, source, intended_activity, attempted, operator_reported,
                independently_observed, outcome, execution_outcome, exit_code)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "recact-v06-1", sess_id, 1,
                "2026-07-19T10:05:00.000Z", "2026-07-19T10:05:01.000Z",
                "Pixel Alpha", dev_a, "WhatsApp", "whatsapp", "com.whatsapp",
                "2.24.1", "2.24.1", "Verified incoming alert", "Seen on lock screen",
                "manual", "Verify incoming alert", 0, 1, 0, "observed", "manual", None,
            ),
        )
    return {"dev_a": dev_a, "dev_b": dev_b, "srun_id": srun_id, "sess_id": sess_id}


class _ShellInspector(HTMLParser):
    """Tracks HTML ancestor stack for v0.6 shell placement invariants."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, str, frozenset[str]]] = []
        self.ids: set[str] = set()
        self.workspace_modes: set[str] = set()
        self.view_switch_ancestors: list[list[tuple[str, str, frozenset[str]]]] = []
        self.sound_btn_ancestors: list[list[tuple[str, str, frozenset[str]]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        el_id = attr_map.get("id", "")
        classes = frozenset(attr_map.get("class", "").split())
        if el_id:
            self.ids.add(el_id)
        if "data-workspace-mode" in attr_map:
            self.workspace_modes.add(attr_map["data-workspace-mode"])
        if "ic-view-switch" in classes:
            self.view_switch_ancestors.append(list(self.stack))
        if el_id == "sound-btn":
            self.sound_btn_ancestors.append(list(self.stack))
        if tag_l not in VOID_TAGS:
            self.stack.append((tag_l, el_id, classes))

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in VOID_TAGS:
            return
        for idx in range(len(self.stack) - 1, -1, -1):
            if self.stack[idx][0] == tag_l:
                del self.stack[idx:]
                break


class TestJournalStore(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)

    def test_migration_creates_journal_schema_and_indexes(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            ver = migrations.apply_migrations(conn)
            self.assertGreaterEqual(ver, 12)
            mig_row = conn.execute(
                "SELECT version, name FROM schema_migrations WHERE version = 12"
            ).fetchone()
            self.assertEqual(mig_row, (12, "v12_append_only_journal"))
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            }
            self.assertIn("journal_entries", tables)
            indexes = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'").fetchall()
            }
            for expected_idx in (
                "idx_journal_entries_started",
                "idx_journal_entries_device",
                "idx_journal_entries_srun",
                "idx_journal_entries_session",
                "idx_journal_entries_amends",
                "idx_journal_entries_source_key",
            ):
                self.assertIn(expected_idx, indexes)
        finally:
            conn.close()

    def test_compute_duration_ms(self) -> None:
        self.assertEqual(
            journal_store.compute_duration_ms("2026-07-19T12:00:00.000Z", "2026-07-19T12:00:02.345+00:00"),
            2345,
        )
        self.assertEqual(
            journal_store.compute_duration_ms("2026-07-19T12:00:05Z", "2026-07-19T12:00:01Z"),
            0,
        )
        self.assertEqual(journal_store.compute_duration_ms("", "2026-07-19T12:00:01Z"), 0)
        self.assertEqual(journal_store.compute_duration_ms("not-a-date", "2026-07-19T12:00:01Z"), 0)

    def test_derive_data_direction_all_modes_and_override(self) -> None:
        self.assertEqual(
            journal_store.derive_data_direction(action_id="send_message", app_id="whatsapp"),
            "outbound",
        )
        self.assertEqual(
            journal_store.derive_data_direction(action_id="tap", device_id="d1", target_device_id="d2"),
            "outbound",
        )
        self.assertEqual(
            journal_store.derive_data_direction(action_id="open_app", params={"recipient": "Alice"}),
            "outbound",
        )
        self.assertEqual(
            journal_store.derive_data_direction(action_id="receive_sms", app_id="messages"),
            "inbound",
        )
        self.assertEqual(
            journal_store.derive_data_direction(action_id="open_chat_thread", app_id="signal"),
            "bidirectional",
        )
        self.assertEqual(
            journal_store.derive_data_direction(action_id="set_brightness", app_id="settings"),
            "local",
        )
        self.assertEqual(
            journal_store.derive_data_direction(action_id="device_reset", app_id="system"),
            "system",
        )
        self.assertEqual(
            journal_store.derive_data_direction(
                action_id="send_message",
                params={"data_direction": "inbound"},
            ),
            "inbound",
        )

    def test_record_automated_action_captures_all_nine_fields_and_hash_chain(self) -> None:
        seeded = _seed_devices_and_history()
        entry = journal_store.record_automated_action(
            scenario_run_id=seeded["srun_id"],
            run_id="run-auto-1",
            node_id="node-send-1",
            attempt_index=1,
            device_id=seeded["dev_a"],
            target_device_id=seeded["dev_b"],
            scenario_id="scn-v06",
            scenario_name="Dual-phone messaging",
            scenario_revision=2,
            session_id=seeded["sess_id"],
            app_id="whatsapp",
            app_name="WhatsApp",
            app_package="com.whatsapp",
            app_version="2.24.1",
            action_id="send_message",
            action_label="Send message",
            intended_activity="Send hello marker to Moto Beta",
            parameters={"message_text": "hello-v06", "recipient": "Moto Beta"},
            started_at="2026-07-19T12:00:00.000Z",
            finished_at="2026-07-19T12:00:03.250Z",
            state="passed",
            exit_code=0,
            evidence_refs=[{"kind": "screenshot", "path": "shots/send.png"}],
        )
        # All 9 captured dimensions.
        self.assertEqual(entry["device_id"], seeded["dev_a"])
        self.assertEqual(entry["device_label"], "Pixel Alpha")
        self.assertEqual(entry["counterparty_device_id"], seeded["dev_b"])
        self.assertEqual(entry["counterparty_device_label"], "Moto Beta")
        self.assertEqual(entry["scenario_run_id"], seeded["srun_id"])
        self.assertEqual(entry["scenario_name"], "Dual-phone messaging")
        self.assertEqual(entry["app_name"], "WhatsApp")
        self.assertEqual(entry["app_package"], "com.whatsapp")
        self.assertEqual(entry["action_label"], "Send message")
        self.assertEqual(entry["intended_activity"], "Send hello marker to Moto Beta")
        self.assertEqual(entry["parameters"]["message_text"], "hello-v06")
        self.assertEqual(entry["data_direction"], "outbound")
        self.assertEqual(entry["duration_ms"], 3250)
        self.assertEqual(entry["run_outcome"], "returned")
        self.assertEqual(entry["exit_code"], 0)
        self.assertEqual(entry["practitioner_outcome"], "unreviewed")
        self.assertRegex(entry["ledger_hash"], r"^[a-f0-9]{64}$")

        # Idempotent on same scenario_run_id + node_id + attempt_index.
        duplicate = journal_store.record_automated_action(
            scenario_run_id=seeded["srun_id"],
            node_id="node-send-1",
            attempt_index=1,
            device_id=seeded["dev_a"],
            action_id="send_message",
            action_label="Send message",
        )
        self.assertEqual(duplicate["id"], entry["id"])

        # Ledger hash chain verifies cleanly.
        verification = execution_ledger.verify_ledger(self.data_dir / "journal")
        self.assertTrue(verification["present"])
        self.assertTrue(verification["valid"], msg=verification["errors"])
        self.assertEqual(verification["entry_count"], 1)
        self.assertEqual(verification["head_sha256"], entry["ledger_hash"])

    def test_add_manual_entry_and_validation(self) -> None:
        seeded = _seed_devices_and_history()
        with self.assertRaises(ValueError):
            journal_store.add_manual_entry({"activity": "   "})
        with self.assertRaises(ValueError):
            journal_store.add_manual_entry({"activity": "x" * 401})
        with self.assertRaises(ValueError):
            journal_store.add_manual_entry({"activity": "Check screen", "practitioner_outcome": "bogus"})

        manual = journal_store.add_manual_entry(
            {
                "activity": "Check notification banner",
                "device_id": seeded["dev_b"],
                "session_id": seeded["sess_id"],
                "app_name": "WhatsApp",
                "note": "Banner displayed cleanly",
                "data_direction": "inbound",
                "practitioner_outcome": "confirmed",
                "started_at": "2026-07-19T12:05:00.000Z",
                "finished_at": "2026-07-19T12:05:04.000Z",
            }
        )
        self.assertEqual(manual["entry_kind"], "manual_activity")
        self.assertEqual(manual["device_label"], "Moto Beta")
        self.assertEqual(manual["session_name"], "July Field Session")
        self.assertEqual(manual["run_outcome"], "manual")
        self.assertEqual(manual["practitioner_outcome"], "confirmed")
        self.assertEqual(manual["data_direction"], "inbound")
        self.assertEqual(manual["duration_ms"], 4000)
        self.assertRegex(manual["ledger_hash"], r"^[a-f0-9]{64}$")

    def test_amend_entry_preserves_immutable_original_and_hydrates_latest(self) -> None:
        orig = journal_store.add_manual_entry(
            {
                "activity": "Initial observation",
                "device_label": "Pixel Alpha",
                "note": "Original untouched note",
                "practitioner_outcome": "unreviewed",
                "started_at": "2026-07-19T12:10:00.000Z",
                "parameters": {"marker": "M1"},
            }
        )
        with wb.transaction() as db:
            raw_before = db.execute("SELECT * FROM journal_entries WHERE id = ?", (orig["id"],)).fetchone()

        with self.assertRaises(ValueError):
            journal_store.amend_entry(orig["id"], {"note": "missing reason"})
        with self.assertRaises(LookupError):
            journal_store.amend_entry("je-missing", {"reason": "fix"})

        am1 = journal_store.amend_entry(
            orig["id"],
            {
                "reason": "Clarified app behaviour",
                "activity": "Updated observation",
                "note": "First amendment note",
                "practitioner_outcome": "partial",
            },
        )
        am2 = journal_store.amend_entry(
            am1["id"],
            {
                "reason": "Confirmed after handset check",
                "note": "Final confirmed note",
                "practitioner_outcome": "confirmed",
                "parameters": {"marker": "M1-verified"},
            },
        )
        self.assertEqual(am1["entry_kind"], "amendment")
        self.assertEqual(am1["amends_entry_id"], orig["id"])
        self.assertEqual(am2["amends_entry_id"], orig["id"])

        with wb.transaction() as db:
            raw_after = db.execute("SELECT * FROM journal_entries WHERE id = ?", (orig["id"],)).fetchone()
        self.assertEqual(tuple(raw_before), tuple(raw_after))

        listing = journal_store.list_entries(include_amendments=True)
        self.assertEqual(len(listing["entries"]), 1)
        item = listing["entries"][0]
        # Original columns remain unchanged on hydrated entry.
        self.assertEqual(item["action_label"], "Initial observation")
        self.assertEqual(item["practitioner_note"], "Original untouched note")
        self.assertEqual(item["practitioner_outcome"], "unreviewed")
        # Effective columns reflect latest amendment.
        self.assertEqual(item["amendment_count"], 2)
        self.assertEqual(item["effective_practitioner_outcome"], "confirmed")
        self.assertEqual(item["effective_note"], "Final confirmed note")
        self.assertEqual(item["effective_action_label"], "Updated observation")
        self.assertEqual(item["effective_parameters"], {"marker": "M1-verified"})
        self.assertEqual(len(listing["amendment_rows"]), 2)

        verification = execution_ledger.verify_ledger(self.data_dir / "journal")
        self.assertTrue(verification["valid"], msg=verification["errors"])
        self.assertEqual(verification["entry_count"], 3)

    def test_set_practitioner_outcome_all_values_and_invalid(self) -> None:
        orig = journal_store.add_manual_entry(
            {"activity": "Outcome review target", "started_at": "2026-07-19T12:20:00.000Z"}
        )
        for outcome in ("confirmed", "partial", "failed", "unable_to_confirm"):
            saved = journal_store.set_practitioner_outcome(
                orig["id"],
                {"outcome": outcome, "note": f"Marked {outcome}"},
            )
            self.assertEqual(saved["entry_kind"], "amendment")
            self.assertEqual(saved["practitioner_outcome"], outcome)
            self.assertEqual(saved["amends_entry_id"], orig["id"])
            current = journal_store.list_entries()["entries"][0]
            self.assertEqual(current["effective_practitioner_outcome"], outcome)
            self.assertEqual(current["effective_note"], f"Marked {outcome}")
        with self.assertRaises(ValueError):
            journal_store.set_practitioner_outcome(orig["id"], {"outcome": "invalid_outcome"})

    def test_sync_from_existing_history_is_idempotent(self) -> None:
        _seed_devices_and_history()
        first = journal_store.sync_from_existing_history()
        self.assertEqual(first, 2)
        second = journal_store.sync_from_existing_history()
        self.assertEqual(second, 0)
        entries = journal_store.list_entries()["entries"]
        self.assertEqual(len(entries), 2)
        source_keys = {e["source_key"] for e in entries}
        self.assertIn("snode:srun-v06-001:node-hist-1:1", source_keys)
        self.assertIn("recact:recact-v06-1", source_keys)

    def test_participating_phones_and_directions(self) -> None:
        sample = [
            {
                "entry_kind": "automated_action",
                "device_id": "dA",
                "device_label": "Phone A",
                "counterparty_device_id": "dB",
                "counterparty_device_label": "Phone B",
                "data_direction": "outbound",
                "app_name": "WhatsApp",
                "run_outcome": "returned",
                "started_at": "2026-07-19T12:00:00.000Z",
            },
            {
                "entry_kind": "automated_action",
                "device_id": "dB",
                "device_label": "Phone B",
                "data_direction": "inbound",
                "app_name": "WhatsApp",
                "run_outcome": "partial",
                "started_at": "2026-07-19T12:01:00.000Z",
            },
            {
                "entry_kind": "automated_action",
                "device_id": "dA",
                "device_label": "Phone A",
                "counterparty_device_id": "dB",
                "counterparty_device_label": "Phone B",
                "data_direction": "bidirectional",
                "app_name": "Signal",
                "run_outcome": "failed",
                "started_at": "2026-07-19T12:02:00.000Z",
            },
            {
                "entry_kind": "manual_activity",
                "device_id": "dA",
                "device_label": "Phone A",
                "data_direction": "local",
                "app_name": "Settings",
                "run_outcome": "manual",
                "started_at": "2026-07-19T12:03:00.000Z",
            },
            {
                "entry_kind": "amendment",
                "device_id": "dA",
                "device_label": "Phone A",
                "data_direction": "local",
                "app_name": "Settings",
                "run_outcome": "manual",
                "started_at": "2026-07-19T12:04:00.000Z",
            },
        ]
        res = journal_store.participating_phones_and_directions(sample)
        by_id = {p["device_id"]: p for p in res["phones"]}
        self.assertEqual(by_id["dA"]["total_actions"], 3)
        self.assertEqual(by_id["dA"]["outbound"], 1)
        self.assertEqual(by_id["dA"]["bidirectional"], 1)
        self.assertEqual(by_id["dA"]["local"], 1)
        self.assertEqual(by_id["dA"]["returned"], 1)
        self.assertEqual(by_id["dA"]["failed"], 1)
        self.assertEqual(by_id["dB"]["total_actions"], 1)
        self.assertEqual(by_id["dB"]["inbound"], 1)
        self.assertEqual(by_id["dB"]["partial"], 1)
        self.assertEqual(len(res["directions"]), 4)


class TestJournalExports(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.seeded = _seed_devices_and_history()
        self.e_out = journal_store.record_automated_action(
            scenario_run_id=self.seeded["srun_id"],
            node_id="node-exp-1",
            device_id=self.seeded["dev_a"],
            target_device_id=self.seeded["dev_b"],
            session_id=self.seeded["sess_id"],
            app_id="whatsapp",
            app_name="WhatsApp",
            action_id="send_message",
            action_label="=cmd|'/C calc'!A0",
            intended_activity="=cmd|'/C calc'!A0",
            parameters={"message_text": "hello"},
            started_at="2026-07-19T12:00:00.000Z",
            finished_at="2026-07-19T12:00:05.000Z",
            state="passed",
        )
        self.e_other = journal_store.add_manual_entry(
            {
                "activity": "Check Moto Beta inbox",
                "device_id": self.seeded["dev_b"],
                "session_id": self.seeded["sess_id"],
                "app_name": "Messages",
                "data_direction": "inbound",
                "started_at": "2026-07-20T12:00:00.000Z",
            }
        )
        journal_store.amend_entry(
            self.e_out["id"],
            {"reason": "Confirmed delivery on receiver", "practitioner_outcome": "confirmed", "note": "Verified"},
        )

    def test_all_six_scopes_and_empty_selected_rejected(self) -> None:
        # Empty selected must fail closed with ValueError.
        with self.assertRaises(ValueError):
            export.export_journal_bundle(scope="selected", entry_ids=[], formats=["csv"], tz_name="Europe/London")

        cases = [
            dict(scope="phone", device_id=self.seeded["dev_a"]),
            dict(scope="run", scenario_run_id=self.seeded["srun_id"]),
            dict(scope="selected", entry_ids=[self.e_out["id"]]),
            dict(scope="date_range", from_iso="2026-07-19T00:00:00Z", to_iso="2026-07-19T23:59:59Z"),
            dict(scope="session", session_id=self.seeded["sess_id"]),
            dict(scope="all_phones"),
        ]
        for kwargs in cases:
            filename, content_type, data = export.export_journal_bundle(formats=["csv"], tz_name="Europe/London", **kwargs)
            self.assertTrue(filename.endswith(".csv"), msg=kwargs)
            self.assertIn("text/csv", content_type, msg=kwargs)
            self.assertTrue(data.startswith(b"\xef\xbb\xbf"), msg=kwargs)
            self.assertIn(b"\r\n", data, msg=kwargs)
            rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
            self.assertGreaterEqual(len(rows), 2, msg=kwargs)

    def test_xlsx_sheets_uk_dates_and_timezone_conversion(self) -> None:
        filename, content_type, london_bytes = export.export_journal_bundle(
            scope="all_phones",
            formats=["xlsx"],
            tz_name="Europe/London",
        )
        self.assertTrue(filename.endswith(".xlsx"))
        self.assertIn("spreadsheetml", content_type)
        wb_uk = load_workbook(io.BytesIO(london_bytes), data_only=False)
        for sheet_name in ("Overview", "Journal Activities", "Phones & Directions", "Amendments"):
            self.assertIn(sheet_name, wb_uk.sheetnames)
        ws_uk = wb_uk["Journal Activities"]
        self.assertIn("Europe/London", str(ws_uk.cell(2, 1).value or ""))
        headers_uk = [ws_uk.cell(4, c).value for c in range(1, ws_uk.max_column + 1)]
        started_col_idx = headers_uk.index("Date & time (Journal)") + 1
        self.assertIn("Phone date & time", headers_uk)
        self.assertIn("Phone timezone / offset", headers_uk)
        self.assertEqual(ws_uk.cell(5, started_col_idx).number_format, "dd/mm/yyyy hh:mm:ss.000")

        # 2026-07-19T12:00:00Z -> 13:00 BST (Europe/London) vs 08:00 EDT (America/New_York)
        uk_single = load_workbook(
            io.BytesIO(
                export.export_journal_bundle(
                    scope="selected",
                    entry_ids=[self.e_out["id"]],
                    formats=["xlsx"],
                    tz_name="Europe/London",
                )[2]
            ),
            data_only=False,
        )["Journal Activities"]
        ny_single = load_workbook(
            io.BytesIO(
                export.export_journal_bundle(
                    scope="selected",
                    entry_ids=[self.e_out["id"]],
                    formats=["xlsx"],
                    tz_name="America/New_York",
                )[2]
            ),
            data_only=False,
        )["Journal Activities"]
        self.assertIn("America/New_York", str(ny_single.cell(2, 1).value or ""))
        uk_val = uk_single.cell(5, started_col_idx).value
        ny_val = ny_single.cell(5, started_col_idx).value
        self.assertEqual(uk_val.hour, 13)
        self.assertEqual(ny_val.hour, 8)

    def test_csv_bom_crlf_and_formula_neutralisation(self) -> None:
        _, _, csv_bytes = export.export_journal_bundle(
            scope="selected",
            entry_ids=[self.e_out["id"]],
            formats=["csv"],
            tz_name="Europe/London",
        )
        self.assertTrue(csv_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", csv_bytes)
        decoded = csv_bytes.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(decoded)))
        act_col = rows[0].index("Action / Intended Activity")
        self.assertEqual(rows[1][act_col], "'=cmd|'/C calc'!A0")

    def test_package_zip_contains_open_first_and_valid_sha256sums(self) -> None:
        filename, content_type, zip_bytes = export.export_journal_bundle(
            scope="all_phones",
            formats=["package"],
            tz_name="Europe/London",
        )
        self.assertTrue(filename.endswith(".zip"))
        self.assertEqual(content_type, "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("OPEN-FIRST.html", names)
            self.assertIn("SHA256SUMS.txt", names)
            sums_text = zf.read("SHA256SUMS.txt").decode("utf-8").strip()
            self.assertTrue(sums_text)
            for line in sums_text.splitlines():
                expected_hash, rel_name = line.split(None, 1)
                rel_name = rel_name.strip()
                self.assertIn(rel_name, names)
                self.assertEqual(_sha256_bytes(zf.read(rel_name)), expected_hash, msg=rel_name)


class TestJournalServerRoutes(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.seeded = _seed_devices_and_history()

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

    def test_serve_allowlists_journal_workspace_module(self) -> None:
        self.assertIn("/modules/journal-workspace.js", server.SERVE)
        target, mime = server.SERVE["/modules/journal-workspace.js"]
        self.assertEqual(target, "modules/journal-workspace.js")
        self.assertIn("javascript", mime)

    def test_journal_api_crud_and_export_routes(self) -> None:
        # Reject unauthenticated POST
        st, _, _ = self._request("POST", "/api/journal/manual", {"activity": "No token"}, token=None)
        self.assertEqual(st, 403)

        # Create manual entry
        st, _, raw = self._request(
            "POST",
            "/api/journal/manual",
            {
                "activity": "Manual API entry",
                "device_id": self.seeded["dev_a"],
                "session_id": self.seeded["sess_id"],
                "app_name": "WhatsApp",
                "note": "Initial API note",
            },
        )
        self.assertIn(st, (200, 201), msg=raw)
        created = json.loads(raw.decode("utf-8"))
        entry_id = created.get("id") or created.get("entry", {}).get("id")
        self.assertTrue(entry_id, msg=created)

        # GET /api/journal
        st, _, raw = self._request("GET", "/api/journal", token=None)
        self.assertEqual(st, 200, msg=raw)
        listed = json.loads(raw.decode("utf-8"))
        self.assertIn("entries", listed)
        self.assertIn("summary", listed)
        self.assertIn("phones", listed)
        self.assertIn("directions", listed)
        self.assertTrue(any(e["id"] == entry_id for e in listed["entries"]))

        # GET /api/journal/summary
        st, _, raw = self._request("GET", "/api/journal/summary", token=None)
        self.assertEqual(st, 200, msg=raw)
        summary = json.loads(raw.decode("utf-8"))
        self.assertIn("summary", summary)
        self.assertGreaterEqual(summary["summary"]["total"], 1)

        # POST /api/journal/entries/<id>/amend
        st, _, raw = self._request(
            "POST",
            f"/api/journal/entries/{entry_id}/amend",
            {"reason": "Clarified wording", "note": "Amended API note"},
        )
        self.assertEqual(st, 201, msg=raw)
        amended = json.loads(raw.decode("utf-8"))
        am_obj = amended.get("entry", amended)
        self.assertEqual(am_obj["entry_kind"], "amendment")
        self.assertEqual(am_obj["amends_entry_id"], entry_id)

        # POST /api/journal/entries/<id>/outcome
        st, _, raw = self._request(
            "POST",
            f"/api/journal/entries/{entry_id}/outcome",
            {"outcome": "confirmed", "note": "Confirmed on handset"},
        )
        self.assertEqual(st, 201, msg=raw)
        outcome_res = json.loads(raw.decode("utf-8"))
        out_obj = outcome_res.get("entry", outcome_res)
        self.assertEqual(out_obj["practitioner_outcome"], "confirmed")

        # POST /api/journal/export
        st, hdrs, raw = self._request(
            "POST",
            "/api/journal/export",
            {"scope": "all_phones", "formats": ["csv"], "timezone": "Europe/London"},
        )
        self.assertEqual(st, 200, msg=raw)
        self.assertIn("text/csv", hdrs.get("Content-Type", ""))
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))


class TestV06ShellInvariants(unittest.TestCase):
    def test_canvas_html_shell_structure(self) -> None:
        html = CANVAS_HTML.read_text(encoding="utf-8")
        inspector = _ShellInspector()
        inspector.feed(html)

        self.assertIn("suite-switcher-btn", inspector.ids)
        self.assertIn("build", inspector.workspace_modes)
        self.assertIn("journal", inspector.workspace_modes)
        self.assertIn("journal-workspace", inspector.ids)

        self.assertTrue(inspector.view_switch_ancestors, ".ic-view-switch missing from ui/canvas.html")
        for anc in inspector.view_switch_ancestors:
            anc_ids = {el_id for _tag, el_id, _cls in anc}
            self.assertIn("scenario-top-controls", anc_ids, ".ic-view-switch must sit inside #scenario-top-controls")

        for anc in inspector.sound_btn_ancestors:
            anc_classes = set().union(*(cls for _tag, _el_id, cls in anc))
            self.assertNotIn("ic-masthead", anc_classes, "#sound-btn must not sit inside .ic-masthead")

    def test_smart_snap_setting_and_wiring_present(self) -> None:
        settings_js = (REPO_ROOT / "ui" / "modules" / "workbench-settings.js").read_text(encoding="utf-8")
        canvas_js = (REPO_ROOT / "ui" / "canvas.js").read_text(encoding="utf-8")
        inv_js = (REPO_ROOT / "ui" / "modules" / "inventory-interactions.js").read_text(encoding="utf-8")
        board_js = (REPO_ROOT / "ui" / "modules" / "board-interactions.js").read_text(encoding="utf-8")
        self.assertIn("settings-smart-snap", settings_js)
        self.assertIn("canvas-smart-snap", settings_js)
        self.assertIn("restoreSmartSnap", settings_js)
        self.assertIn("resolveSmartSnapPlacement", canvas_js)
        self.assertIn("restoreSmartSnap()", canvas_js)
        self.assertIn("resolveSmartSnapPlacement", inv_js)
        self.assertIn("resolveSmartSnapPlacement", board_js)

    def test_cycle8c_journal_columns_rich_content_and_auto_discover(self) -> None:
        grid_js = (REPO_ROOT / "ui" / "journal" / "grid.js").read_text(encoding="utf-8")
        row_js = (REPO_ROOT / "ui" / "journal" / "row.js").read_text(encoding="utf-8")
        jw_js = (REPO_ROOT / "ui" / "modules" / "journal-workspace.js").read_text(encoding="utf-8")
        rc_js = (REPO_ROOT / "ui" / "modules" / "run-controls.js").read_text(encoding="utf-8")
        self.assertIn("MIN_COL_WIDTHS", grid_js)
        self.assertIn("DEFAULT_COL_WIDTHS_BY_DENSITY", grid_js)
        self.assertIn("review: 148", grid_js)
        self.assertIn("verdict: 148", grid_js)
        self.assertIn("getMinColWidth", jw_js)
        self.assertIn("buildActivityContentSummary", row_js)
        self.assertIn("shouldRefreshQuickRunDiscovery", rc_js)
        self.assertIn("hasStrictBenchProfile(check)", rc_js)


if __name__ == "__main__":
    unittest.main()
