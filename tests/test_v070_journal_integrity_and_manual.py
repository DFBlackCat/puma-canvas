"""Tests for PUMA Canvas 0.7.0-beta.1 journal integrity, manual recording, and filtered exports."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import re
import subprocess
import tempfile
import threading
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import export
import journal_store
import server
import workbench as wb

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
PNG_SAMPLE = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xdefake-png"


def _make_isolated_data(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-v070-jtest-")
    old_data = wb.DATA
    wb.DATA = Path(tmp.name).resolve()
    wb.setup()

    def _cleanup() -> None:
        wb.DATA = old_data
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(
    device_id: str,
    serial: str,
    alias: str,
    *,
    model: str = "moto g32",
    manufacturer: str = "Motorola",
    android_version: str = "13",
    clock_offset_ms: int = 5000,
    tz: str = "Europe/London",
    is_synthetic: bool = False,
) -> None:
    details = {
        "platform": "android",
        "model": model,
        "manufacturer": manufacturer,
        "android_version": android_version,
        "timezone": tz,
        "clock_offset_ms": clock_offset_ms,
        "clock_source": "adb",
        "clock_observed_utc": "2026-12-20T10:00:00.000Z",
        "state": "device",
        "transport": "Simulated fixture" if is_synthetic else "USB ADB",
        "is_synthetic": is_synthetic,
    }
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, serial, alias, "2026-12-20T10:00:00.000Z", json.dumps(details)),
        )
        db.execute(
            """INSERT OR REPLACE INTO device_epochs (
                 id, device_id, epoch_number, label, reason, started_at, is_active,
                 os_version, os_build, security_patch, created_by
               ) VALUES (?, ?, 1, 'Initial', 'Test seed', '2026-12-20T10:00:00.000Z', 1, ?, '', '', 'practitioner')""",
            (f"ep-{device_id[:8]}", device_id, android_version),
        )


def _start_test_server(tc: unittest.TestCase) -> tuple[str, int]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    httpd.preview = False
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    def _shutdown() -> None:
        httpd.shutdown()
        httpd.server_close()

    tc.addCleanup(_shutdown)
    return server.TOKEN, port


def _http_post_json(port: int, path: str, payload: dict, token: str) -> tuple[int, dict, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request(
            "POST",
            path,
            body=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Host": f"127.0.0.1:{port}",
                "Origin": f"http://127.0.0.1:{port}",
                "X-PUMA-Token": token,
            },
        )
        resp = conn.getresponse()
        raw = resp.read()
        content_type = resp.getheader("Content-Type") or ""
        parsed = json.loads(raw.decode("utf-8")) if "application/json" in content_type else {}
        return resp.status, parsed, raw
    finally:
        conn.close()


class TestImmutableDeviceSnapshots(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.dev_id = "1111" * 16
        _seed_device(
            self.dev_id,
            "SN-MOTO-A",
            "Moto A",
            model="moto g32",
            manufacturer="Motorola",
            android_version="13",
            clock_offset_ms=5000,
            tz="Europe/London",
        )

    def test_snapshot_preserves_alias_and_clock_after_rename_and_offset_change(self) -> None:
        manual = journal_store.add_manual_entry({
            "device_id": self.dev_id,
            "activity": "Sent test message",
            "app_name": "WhatsApp",
            "started_at": "2026-12-20T10:05:00.000Z",
            "parameters": {"recipient": "Alice"},
        })
        auto = journal_store.record_automated_action(
            device_id=self.dev_id,
            app_name="Chrome",
            action_id="open_url",
            action_label="Open page",
            started_at="2026-12-20T10:06:00.000Z",
            finished_at="2026-12-20T10:06:02.000Z",
            state="passed",
        )

        # Verify v13 triggers remain intact and raw parameters_json holds device_snapshot.
        with wb.transaction() as db:
            trgs = {
                r[0]
                for r in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'journal_entries'"
                ).fetchall()
            }
            self.assertIn("trg_journal_entries_no_update", trgs)
            self.assertIn("trg_journal_entries_no_delete", trgs)
            raw_params = json.loads(
                db.execute("SELECT parameters_json FROM journal_entries WHERE id = ?", (manual["id"],)).fetchone()[0]
            )
            self.assertIn("device_snapshot", raw_params)
            self.assertEqual(raw_params["device_snapshot"]["alias"], "Moto A")
            self.assertEqual(raw_params["device_snapshot"]["clock_offset_ms"], 5000)

        # Returned parameters dict must remain clean.
        self.assertEqual(manual["parameters"], {"recipient": "Alice"})
        self.assertEqual(manual["device_snapshot"]["model"], "moto g32")
        self.assertEqual(manual["device_snapshot"]["manufacturer"], "Motorola")
        self.assertEqual(manual["device_snapshot"]["android_version"], "13")
        self.assertEqual(manual["device_snapshot"]["timezone"], "Europe/London")
        self.assertTrue(manual["device_snapshot"]["clock_measured_at"])

        # Seed a legacy pre-0.7.0 row directly without device_snapshot to confirm fallback.
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO journal_entries (
                     id, seq, entry_kind, device_id, device_label, action_label, intended_activity,
                     parameters_json, started_at, finished_at, recorded_at, root_entry_id
                   ) VALUES ('je-legacy-1', 99, 'manual_activity', ?, 'Legacy Moto', 'Old note', 'Old note',
                             '{}', '2026-12-20T09:00:00.000Z', '2026-12-20T09:00:00.000Z', '2026-12-20T09:00:00.000Z', 'je-legacy-1')""",
                (self.dev_id,),
            )

        # Rename phone in live devices table and change its clock offset & timezone.
        new_details = {
            "platform": "android",
            "model": "moto g32",
            "manufacturer": "Motorola",
            "android_version": "14",
            "timezone": "America/New_York",
            "clock_offset_ms": -12000,
            "clock_source": "adb",
            "clock_observed_utc": "2026-12-20T12:00:00.000Z",
        }
        with wb.transaction() as db:
            db.execute(
                "UPDATE devices SET alias = ?, details = ? WHERE id = ?",
                ("Moto Renamed", json.dumps(new_details), self.dev_id),
            )

        # Query via list_entries and verify historical snapshots win over live device row.
        entries_by_id = {e["id"]: e for e in journal_store.list_entries()["entries"]}
        for eid in (manual["id"], auto["id"]):
            item = entries_by_id[eid]
            self.assertEqual(item["device_label"], "Moto A")
            self.assertEqual(item["device_display_label"], "Moto A")
            self.assertEqual(item["device_clock_offset_ms"], 5000)
            self.assertEqual(item["device_timezone"], "Europe/London")
            self.assertTrue(item["device_snapshot_used"])
        self.assertEqual(entries_by_id[manual["id"]]["device_reported_at"], "2026-12-20T10:05:05.000+00:00")

        # Legacy row without snapshot falls back to live devices row.
        legacy = entries_by_id["je-legacy-1"]
        self.assertFalse(legacy["device_snapshot_used"])
        self.assertEqual(legacy["device_display_label"], "Moto Renamed")
        self.assertEqual(legacy["device_clock_offset_ms"], -12000)

        # query_entries must also preserve the immutable snapshot.
        q_by_id = {r["id"]: r for r in journal_store.query_entries({"where_clause": "", "record_history": False})["rows"]}
        self.assertEqual(q_by_id[manual["id"]]["device_display_label"], "Moto A")
        self.assertEqual(q_by_id[manual["id"]]["device_clock_offset_ms"], 5000)

        # Amending the entry after rename preserves the original snapshot and increments revision_n.
        am = journal_store.amend_entry(
            manual["id"],
            {
                "reason": "Inline notes edit",
                "practitioner_note": "Updated note after rename",
                "expected_revision": 1,
            },
        )
        self.assertEqual(am["revision_n"], 2)
        self.assertEqual(am["device_snapshot"]["alias"], "Moto A")
        self.assertEqual(am["device_snapshot"]["clock_offset_ms"], 5000)
        reloaded = {e["id"]: e for e in journal_store.list_entries()["entries"]}[manual["id"]]
        self.assertEqual(reloaded["device_display_label"], "Moto A")
        self.assertEqual(reloaded["device_clock_offset_ms"], 5000)
        self.assertEqual(reloaded["effective_note"], "Updated note after rename")
        self.assertEqual(reloaded["latest_revision_n"], 2)

    def test_sync_from_existing_history_captures_device_snapshot(self) -> None:
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO canvas_recording_sessions (id, name, status, started_at, stopped_at, created_at, updated_at)
                   VALUES ('sess-sync-1', 'Sync Session', 'stopped', '2026-12-20T10:00:00Z', '2026-12-20T10:10:00Z',
                           '2026-12-20T10:00:00Z', '2026-12-20T10:10:00Z')"""
            )
            db.execute(
                """INSERT INTO canvas_recording_activities (
                     id, session_id, seq, source, device_id, device_label, application, app_id,
                     app_package, app_version, supported_version, activity, details, intended_activity,
                     attempted, operator_reported, independently_observed, outcome, execution_outcome,
                     run_id, scenario_run_id, node_id, evidence_refs_json, ledger_ref, correction_of,
                     details_json, occurred_at, recorded_at
                   ) VALUES ('act-sync-1', 'sess-sync-1', 1, 'manual', ?, 'Moto A', 'Messages', 'messages',
                             '', '', '', 'Received SMS', 'Hello', 'Received SMS',
                             0, 1, 0, 'recorded', 'manual',
                             '', '', '', '[]', '', '',
                             '{}', '2026-12-20T10:01:00.000Z', '2026-12-20T10:01:05.000Z')""",
                (self.dev_id,),
            )
        inserted = journal_store.sync_from_existing_history()
        self.assertEqual(inserted, 1)
        with wb.transaction() as db:
            db.execute(
                "UPDATE devices SET alias = 'Moto Renamed', details = ? WHERE id = ?",
                (json.dumps({"clock_offset_ms": -12000, "timezone": "UTC", "clock_source": "adb"}), self.dev_id),
            )
        entry = journal_store.list_entries()["entries"][0]
        self.assertEqual(entry["device_display_label"], "Moto A")
        self.assertEqual(entry["device_clock_offset_ms"], 5000)


class TestRetrospectiveManualEntries(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.dev_id = "2222" * 16
        _seed_device(self.dev_id, "SN-RETRO-1", "Pixel Retro")

    def test_retrospective_entry_preserves_distinct_occurred_and_recorded_at(self) -> None:
        past_dt = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat(timespec="milliseconds")
        retro = journal_store.add_manual_entry({
            "device_id": self.dev_id,
            "activity": "Deleted item",
            "app_name": "Photos",
            "occurred_at": past_dt,
            "note": "Observed after the fact",
        })
        self.assertEqual(retro["occurred_at"], past_dt)
        self.assertEqual(retro["started_at"], past_dt)
        self.assertNotEqual(retro["occurred_at"], retro["recorded_at"])
        self.assertTrue(retro["retrospective"])

        live = journal_store.add_manual_entry({
            "device_id": self.dev_id,
            "activity": "Opened app",
            "app_name": "Chrome",
        })
        self.assertFalse(live["retrospective"])
        self.assertEqual(live["occurred_at"], live["started_at"])


class TestCapturePhoneScreenshot(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.dev_id = "3333" * 16
        self.syn_id = "4444" * 16
        _seed_device(self.dev_id, "SN-LIVE-01", "Moto Live")
        _seed_device(self.syn_id, "SIM-01", "Fixture Phone", is_synthetic=True)
        self.token, self.port = _start_test_server(self)

    def test_rejects_unregistered_and_synthetic_devices_without_running_adb(self) -> None:
        with mock.patch("journal_store.subprocess.run") as mock_run:
            status_empty, body_empty, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": ""}, self.token
            )
            self.assertEqual(status_empty, 400)
            self.assertIn("error", body_empty)

            status_unreg, body_unreg, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": "SN-LIVE-01"}, self.token
            )
            self.assertEqual(status_unreg, 400)
            self.assertIn("not registered", body_unreg["error"].lower())

            status_syn, body_syn, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": self.syn_id}, self.token
            )
            self.assertEqual(status_syn, 409)
            self.assertIn("synthetic", body_syn["error"].lower())
            mock_run.assert_not_called()

    def test_handles_missing_adb_and_disconnected_phone(self) -> None:
        with mock.patch("journal_store.shutil.which", return_value=None):
            status, body, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": self.dev_id}, self.token
            )
            self.assertEqual(status, 503)
            self.assertIn("adb", body["error"].lower())

        offline = subprocess.CompletedProcess(
            args=["adb"], returncode=1, stdout=b"", stderr=b"error: device offline"
        )
        with (
            mock.patch("journal_store.shutil.which", return_value="C:\\adb\\adb.exe"),
            mock.patch("journal_store.subprocess.run", return_value=offline),
        ):
            status, body, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": self.dev_id}, self.token
            )
            self.assertEqual(status, 409)
            self.assertIn("offline", body["error"].lower())

        bad_png = subprocess.CompletedProcess(
            args=["adb"], returncode=0, stdout=b"not a png", stderr=b""
        )
        with (
            mock.patch("journal_store.shutil.which", return_value="C:\\adb\\adb.exe"),
            mock.patch("journal_store.subprocess.run", return_value=bad_png),
        ):
            status, body, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": self.dev_id}, self.token
            )
            self.assertEqual(status, 409)
            self.assertIn("png", body["error"].lower())

    def test_stores_valid_png_with_sha256_and_metadata(self) -> None:
        ok_proc = subprocess.CompletedProcess(
            args=["adb"], returncode=0, stdout=PNG_SAMPLE, stderr=b""
        )
        with (
            mock.patch("journal_store.shutil.which", return_value="C:\\adb\\adb.exe"),
            mock.patch("journal_store.subprocess.run", return_value=ok_proc) as mock_run,
        ):
            status, body, _ = _http_post_json(
                self.port, "/api/journal/capture-screenshot", {"device_id": self.dev_id}, self.token
            )
        self.assertEqual(status, 201)
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        self.assertEqual(cmd, ["C:\\adb\\adb.exe", "-s", "SN-LIVE-01", "exec-out", "screencap", "-p"])
        self.assertEqual(body["sha256"], hashlib.sha256(PNG_SAMPLE).hexdigest())
        self.assertEqual(body["size_bytes"], len(PNG_SAMPLE))
        self.assertTrue(body["id"].startswith("att-"))
        self.assertTrue(body["filename"].endswith(".png"))
        self.assertTrue(body["captured_at"])
        saved_path = Path(body["path"]).resolve()
        attach_root = (self.data_dir / "journal_attachments").resolve()
        self.assertTrue(saved_path.is_relative_to(attach_root))
        self.assertEqual(saved_path.read_bytes(), PNG_SAMPLE)


class TestFilteredExportTransparency(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)
        self.d1 = "5555" * 16
        self.d2 = "6666" * 16
        _seed_device(self.d1, "SN-EXP-1", "Moto Alpha")
        _seed_device(self.d2, "SN-EXP-2", "Moto Beta")
        self.token, self.port = _start_test_server(self)

        with wb.transaction() as db:
            db.execute(
                """INSERT INTO canvas_recording_sessions (id, name, status, started_at, stopped_at, created_at, updated_at)
                   VALUES ('sess-exp-1', 'Export Session', 'stopped', '2026-12-20T10:00:00Z', '2026-12-20T11:00:00Z',
                           '2026-12-20T10:00:00Z', '2026-12-20T11:00:00Z')"""
            )

        self.e1 = journal_store.add_manual_entry({
            "device_id": self.d1,
            "session_id": "sess-exp-1",
            "app_name": "WhatsApp",
            "activity": "Sent message alpha",
            "practitioner_outcome": "confirmed",
            "note": "NeedleMatch verified",
            "started_at": "2026-12-20T10:01:00.000Z",
        })
        self.e2 = journal_store.add_manual_entry({
            "device_id": self.d1,
            "session_id": "sess-exp-1",
            "app_name": "WhatsApp",
            "activity": "Sent message beta",
            "practitioner_outcome": "unreviewed",
            "started_at": "2026-12-20T10:02:00.000Z",
        })
        self.e3 = journal_store.add_manual_entry({
            "device_id": self.d2,
            "app_name": "WhatsApp",
            "activity": "Received message",
            "practitioner_outcome": "confirmed",
            "note": "NeedleMatch on beta phone",
            "started_at": "2026-12-20T10:03:00.000Z",
        })
        self.e4 = journal_store.add_manual_entry({
            "device_id": self.d1,
            "app_name": "Chrome",
            "activity": "Opened website",
            "practitioner_outcome": "confirmed",
            "started_at": "2026-12-20T10:04:00.000Z",
        })
        self.e5 = journal_store.add_manual_entry({
            "device_id": self.d2,
            "app_name": "Photos",
            "activity": "Took photo",
            "practitioner_outcome": "failed",
            "started_at": "2026-12-20T10:05:00.000Z",
        })

    def test_filtered_scope_manifest_dossier_and_xlsx_metadata(self) -> None:
        self.assertIn("filtered", export._JOURNAL_SCOPES)
        fname, mime, zip_bytes = export.export_journal_bundle(
            scope="filtered",
            formats=["manifest", "html_dossier", "xlsx"],
            tz_name="Europe/London",
            search="NeedleMatch",
            device_ids=[self.d1],
            app_ids=["whatsapp"],
            triage="confirmed",
            session_id="sess-exp-1",
        )
        self.assertEqual(mime, "application/zip")
        self.assertIn("filtered-1-entries", fname)

        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            dossier = zf.read("gtd-dossier.html").decode("utf-8")
            xlsx_data = zf.read("journal.xlsx")

        # Manifest assertions
        self.assertEqual(manifest["scope"], "filtered")
        self.assertEqual(manifest["included_count"], 1)
        self.assertEqual(manifest["excluded_count"], 4)
        self.assertEqual(manifest["total_matching_dataset"], 5)
        self.assertEqual(manifest["selected_devices"], [self.d1])
        self.assertEqual(manifest["selected_sessions"], ["sess-exp-1"])
        self.assertEqual(manifest["timezone"], "Europe/London")
        self.assertEqual(manifest["export_version"], wb.CANVAS_BUILD)
        self.assertEqual(manifest["active_filters"]["search"], "NeedleMatch")
        self.assertEqual(manifest["active_filters"]["triage"], "confirmed")
        self.assertEqual(manifest["active_filters"]["app_ids"], ["whatsapp"])
        self.assertEqual([e["id"] for e in manifest["entries"]], [self.e1["id"]])

        # HTML dossier assertions
        self.assertIn("filtered", dossier)
        self.assertIn("1 included", dossier)
        self.assertIn("4 excluded", dossier)
        self.assertIn("5 total matching dataset", dossier)
        self.assertIn("NeedleMatch", dossier)
        self.assertIn(wb.CANVAS_BUILD, dossier)
        self.assertIn("Europe/London", dossier)

        # XLSX Overview sheet assertions
        wb_xlsx = load_workbook(io.BytesIO(xlsx_data))
        ws_ov = wb_xlsx["Overview"]
        ov_map = {ws_ov.cell(r, 1).value: ws_ov.cell(r, 2).value for r in range(5, ws_ov.max_row + 1)}
        self.assertEqual(ov_map["Export version"], wb.CANVAS_BUILD)
        self.assertEqual(ov_map["Included count"], 1)
        self.assertEqual(ov_map["Excluded count"], 4)
        self.assertEqual(ov_map["Total matching dataset"], 5)
        self.assertIn("NeedleMatch", str(ov_map["Active filters"]))
        self.assertEqual(ov_map["Selected devices"], self.d1)
        self.assertEqual(ov_map["Selected sessions"], "sess-exp-1")
        self.assertEqual(ov_map["Timezone"], "Europe/London")

        # Server HTTP forwarding for filtered export + XSS escaping check in HTML dossier
        status, _, raw_html = _http_post_json(
            self.port,
            "/api/journal/export",
            {
                "scope": "filtered",
                "formats": ["html_dossier"],
                "tz_name": "Europe/London",
                "search": "<script>alert(1)</script>",
            },
            self.token,
        )
        self.assertEqual(status, 200)
        html_txt = raw_html.decode("utf-8")
        self.assertNotIn("<script>alert(1)</script>", html_txt)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_txt)

    def test_filtered_scope_server_manifest_forwarding(self) -> None:
        status, manifest, _ = _http_post_json(
            self.port,
            "/api/journal/export",
            {
                "scope": "filtered",
                "formats": ["manifest"],
                "tz_name": "UTC",
                "where_clause": "app = 'Photos'",
            },
            self.token,
        )
        self.assertEqual(status, 200)
        self.assertEqual(manifest["scope"], "filtered")
        self.assertEqual(manifest["included_count"], 1)
        self.assertEqual(manifest["excluded_count"], 4)
        self.assertEqual(manifest["total_matching_dataset"], 5)
        self.assertEqual(manifest["entries"][0]["id"], self.e5["id"])


class TestStaticRoutesComplete(unittest.TestCase):
    def test_all_ui_journal_and_module_js_files_are_served(self) -> None:
        server_src = (REPO_ROOT / "server.py").read_text(encoding="utf-8")
        missing: list[str] = []
        for sub in ("journal", "modules"):
            folder = REPO_ROOT / "ui" / sub
            for js_file in sorted(folder.glob("*.js")):
                route = f'"/{sub}/{js_file.name}"'
                if route not in server_src:
                    missing.append(route)
        self.assertEqual(missing, [], f"Unregistered static JS routes in server.py: {missing}")


if __name__ == "__main__":
    unittest.main()
