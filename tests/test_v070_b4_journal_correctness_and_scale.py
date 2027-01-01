"""Cycle 4 tests: server-side search beyond row 500, pagination tie-breakers,
include_system_audit=0 fast path, bounded ZoneInfo cache, streaming XLSX, and export reconciliation.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import export
import journal_query
import journal_store
import workbench as wb
from puma_canvas import timezones as canvas_tz

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"


def _make_isolated_data(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-v070-b4-test-")
    old_data = wb.DATA
    wb.DATA = Path(tmp.name).resolve()
    wb.setup()

    def _cleanup() -> None:
        journal_store.clear_dataset_meta_cache()
        wb.DATA = old_data
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(device_id: str, serial: str, alias: str, *, tz_name: str = "Europe/London") -> None:
    details = {
        "platform": "android",
        "model": "Moto G32",
        "manufacturer": "Motorola",
        "android_version": "13",
        "timezone": tz_name,
        "clock_offset_ms": 0,
        "state": "device",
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


def _bulk_seed(n_rows: int, devices: list[tuple[str, str]]) -> dict[str, str]:
    """Seed n_rows with exact markers at 1, 499, 500, 501, 1001, identical timestamps, and a system_audit row."""
    apps = [
        ("whatsapp", "WhatsApp", "com.whatsapp"),
        ("chrome", "Chrome", "com.android.chrome"),
        ("photos", "Photos", "com.google.android.apps.photos"),
    ]
    base_dt = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    markers: dict[str, str] = {}
    with wb.transaction() as db:
        journal_store.ensure_schema(db)
        e_rows = []
        t_rows = []
        for i in range(1, n_rows + 1):
            did, dlabel = devices[i % len(devices)]
            app_id, app_name, app_pkg = apps[i % len(apps)]
            # Put deliberate timestamp ties across boundary 98..105!
            bucket = 100 if 98 <= i <= 105 else i
            dt = base_dt + timedelta(seconds=bucket * 5)
            ts = dt.isoformat(timespec="milliseconds")
            us = int((dt - epoch).total_seconds() * 1_000_000)
            eid = f"je-b4-{i:06d}"
            is_audit = (i == 10)
            e_kind = "lifecycle_event" if is_audit else "manual_activity"
            o_class = "system_audit" if is_audit else "manual_observation"
            note = f"Note {i}"
            if i in (1, 499, 500, 501, 1001):
                tok = f"B4_MARKER_{i:04d}"
                note = f"{tok} Café 東京"
                markers[str(i)] = tok
            elif i == 2:
                note = "=SUM(1,1)\nLine 2\n0012345"
            elif i == 3:
                note = "X" * 34000  # Exceeds Excel's 32,767 char limit!
            e_rows.append((
                eid, i, e_kind,
                did, dlabel, f"ep-{did[:8]}",
                "", "", 0, "", "", "", 1,
                "sess-b4" if i % 2 == 0 else "", "B4 Session" if i % 2 == 0 else "",
                app_id, app_name, app_pkg, "1.0",
                e_kind, f"Action {i}", f"Action {i}", json.dumps({"phone_ref": "0012345"}),
                "local", "", "",
                ts, ts, 0,
                "manual", None,
                "confirmed" if i % 2 == 0 else "unreviewed", note, ts,
                "[]", "", "",
                "", ts, f"{i:064x}",
                eid, "", 1,
                "observed", o_class, "", "",
                "[]", 0, "",
            ))
            t_rows.append((eid, us))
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
            e_rows,
        )
        db.executemany("INSERT INTO journal_entry_time_index VALUES (?, ?)", t_rows)
    return markers


class TestServerSearchPaginationAndSqlFixes(unittest.TestCase):
    def setUp(self) -> None:
        _make_isolated_data(self)
        self.devices = [("dev-b4-a", "Alice Moto"), ("dev-b4-b", "Bob Pixel")]
        _seed_device(self.devices[0][0], "SN-A", "Alice Moto", tz_name="Europe/London")
        _seed_device(self.devices[1][0], "SN-B", "Bob Pixel", tz_name="UTC")

    def test_search_beyond_500_and_audit_fast_path_parity(self) -> None:
        markers = _bulk_seed(1200, self.devices)
        # Every marker (including 1, 499, 500, 501, 1001) must be found by server-side search!
        for pos, tok in markers.items():
            res = journal_store.list_entries(limit=100, search=tok, include_system_audit=False)
            self.assertEqual(res["summary"]["total"], 1, f"Marker at {pos} ({tok}) missing!")
            self.assertEqual(res["filtered_total"], 1)
            self.assertEqual(len(res["entries"]), 1)
            self.assertIn(tok, res["entries"][0]["effective_note"])

        # include_system_audit=False fast path matches Python fallback (limit=0) identically.
        fast = journal_store.list_entries(limit=100, include_system_audit=False)
        full = journal_store.list_entries(limit=0, include_system_audit=False)
        self.assertEqual(fast["summary"], full["summary"])
        self.assertEqual(fast["summary"]["total"], 1199)  # 1200 - 1 lifecycle_event
        self.assertEqual([e["id"] for e in fast["entries"]], [e["id"] for e in full["entries"][:100]])

        # known_apps covers the whole dataset even on a small page!
        small = journal_store.list_entries(limit=1, include_system_audit=False)
        app_names = {a["name"] for a in small["known_apps"]}
        self.assertEqual(app_names, {"WhatsApp", "Chrome", "Photos"})

    def test_pagination_tie_breakers_and_live_write_stability(self) -> None:
        _bulk_seed(250, self.devices)
        # Walk all pages with snapshot_max_seq while appending live entries after page 1.
        seen_ids: list[str] = []
        p1 = journal_store.list_entries(limit=100, offset=0, include_system_audit=False)
        snap = p1["pagination"]["snapshot_max_seq"]
        seen_ids.extend(e["id"] for e in p1["entries"])

        journal_store.add_manual_entry({"device_id": self.devices[0][0], "app_name": "WhatsApp", "activity": "Live write 1"})
        journal_store.add_manual_entry({"device_id": self.devices[0][0], "app_name": "WhatsApp", "activity": "Live write 2"})

        p2 = journal_store.list_entries(limit=100, offset=100, max_seq=snap, include_system_audit=False)
        p3 = journal_store.list_entries(limit=100, offset=200, max_seq=snap, include_system_audit=False)
        seen_ids.extend(e["id"] for e in p2["entries"])
        seen_ids.extend(e["id"] for e in p3["entries"])

        # Zero duplicates and exact count match (249 non-audit rows in snapshot).
        self.assertEqual(len(seen_ids), 249)
        self.assertEqual(len(set(seen_ids)), 249)

        # query_entries tie-breaker determinism with identical timestamps across page boundary.
        qp1 = journal_query.run_journal_query
        with wb.transaction() as db:
            q1 = qp1(db, {"record_scope": "effective_only", "limit": 100, "offset": 0, "max_seq": snap})
            q2 = qp1(db, {"record_scope": "effective_only", "limit": 100, "offset": 100, "max_seq": snap})
            q3 = qp1(db, {"record_scope": "effective_only", "limit": 100, "offset": 200, "max_seq": snap})
        q_ids = [r["id"] for r in (*q1["rows"], *q2["rows"], *q3["rows"])]
        self.assertEqual(len(q_ids), 250)
        self.assertEqual(len(set(q_ids)), 250)

    def test_manual_amend_cnt_uses_pk_lookup_without_analyze(self) -> None:
        _bulk_seed(300, self.devices)
        ph = ",".join("?" for _ in range(5))
        with wb.transaction() as db:
            plan = " | ".join(
                str(r[3])
                for r in db.execute(
                    f"EXPLAIN QUERY PLAN SELECT COUNT(*) FROM journal_entries WHERE id IN ({ph}) AND +entry_kind = 'manual_activity'",
                    [f"je-b4-{i:06d}" for i in range(1, 6)],
                ).fetchall()
            )
        self.assertIn("sqlite_autoindex_journal_entries_1", plan)
        self.assertNotIn("idx_journal_entries_kind_retracted", plan)

    def test_get_summary_sql_parity_and_query_entries_server_summary(self) -> None:
        _bulk_seed(120, self.devices)
        journal_store.amend_entry("je-b4-000005", {"practitioner_note": "Amended 5", "reason": "r1"})
        journal_store.amend_entry("je-b4-000005", {"practitioner_note": "Amended 5b", "reason": "r2"})

        s_sql = journal_store.get_summary()
        full = journal_store.list_entries(limit=0)
        self.assertEqual(s_sql["summary"], full["summary"])
        self.assertEqual(s_sql["summary"]["amendments"], 2)

        q_res = journal_store.query_entries({
            "record_scope": "effective_only",
            "where_clause": "app_name = 'WhatsApp'",
            "limit": 5,
            "record_history": False,
        })
        self.assertEqual(len(q_res["rows"]), 5)
        self.assertGreater(q_res["summary"]["total"], 5)
        self.assertEqual(q_res["summary"]["total"], q_res["filtered_total"])

    def test_ui_shell_pagination_and_error_not_empty(self) -> None:
        shell_js = UI_DIR / "journal" / "shell.js"
        grid_js = UI_DIR / "journal" / "grid.js"
        script = f"""
import assert from 'node:assert/strict';
import {{ renderPaginationBar, renderStatusBar }} from 'file:///{shell_js.as_posix()}';

const pg = {{ hidden: true, innerHTML: '' }};
renderPaginationBar({{ el: pg, page: 1, pageSize: 100, totalRows: 100000, filteredTotal: 2417, returnedCount: 100, isFiltered: true, snapshotMaxSeq: 100000 }});
assert.equal(pg.hidden, false);
assert.match(pg.innerHTML, /2,417/);
assert.match(pg.innerHTML, /100,000/);
assert.match(pg.innerHTML, /data-ov-page="next"/);

const pgErr = {{ hidden: true, innerHTML: '' }};
renderPaginationBar({{ el: pgErr, page: 1, pageSize: 100, totalRows: 100000, filteredTotal: 0, returnedCount: 0, error: 'Database offline' }});
assert.match(pgErr.innerHTML, /Query failed/);
assert.match(pgErr.innerHTML, /Database offline/);

const sbErr = {{ innerHTML: '' }};
renderStatusBar({{ el: sbErr, entries: [], total: 100000, filteredTotal: 0, error: 'Database offline' }});
assert.match(sbErr.innerHTML, /Error/);
console.log('OK');
"""
        proc = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=False, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        self.assertIn("OK", proc.stdout)

        # Verify grid.js checks error before empty-state messaging so failures never look like 0 matches.
        grid_src = grid_js.read_text(encoding="utf-8")
        err_idx = grid_src.index("if (error) {")
        empty_idx = grid_src.index("if (!rows.length) {")
        self.assertLess(err_idx, empty_idx)
        self.assertIn('role="alert"', grid_src[err_idx:empty_idx])


class TestBoundedTimezoneCache(unittest.TestCase):
    def test_zoneinfo_lru_cache_dst_invalid_and_no_tzdata(self) -> None:
        canvas_tz._resolve_zoneinfo.cache_clear()
        self.assertEqual(canvas_tz._resolve_zoneinfo.cache_info().maxsize, 256)

        # Hit rate increases on repeated lookups.
        canvas_tz.format_timestamp("2026-07-15T12:00:00.000Z", "Europe/London")
        canvas_tz.format_timestamp("2026-01-15T12:00:00.000Z", "Europe/London")
        info = canvas_tz._resolve_zoneinfo.cache_info()
        self.assertGreaterEqual(info.hits, 1)

        # DST transitions in Europe/London (winter GMT +00:00 vs summer BST +01:00).
        winter = canvas_tz.format_timestamp("2026-01-15T12:00:00.000Z", "Europe/London")
        summer = canvas_tz.format_timestamp("2026-07-15T12:00:00.000Z", "Europe/London")
        self.assertIn("GMT", winter)
        self.assertIn("+00:00", winter)
        self.assertIn("BST", summer)
        self.assertIn("+01:00", summer)

        # Invalid timezone raises ValueError and is_valid_timezone returns False.
        self.assertFalse(canvas_tz.is_valid_timezone("Mars/Olympus_Mons"))
        with self.assertRaises(ValueError):
            canvas_tz.normalize_timezone("Mars/Olympus_Mons")

        # Ambiguous fallback local timestamp in Europe/London (2026-10-25 01:30).
        ambig_utc = export._local_bound_to_utc_iso("2026-10-25T01:30:00", "Europe/London", is_end=False)
        self.assertTrue(ambig_utc.endswith("Z") or "+00:00" in ambig_utc)

        # Fallback bundled table when zoneinfo raises (simulating Windows without tzdata).
        canvas_tz._resolve_zoneinfo.cache_clear()
        with mock.patch("zoneinfo.ZoneInfo", side_effect=FileNotFoundError("no tzdata")):
            res_summer = canvas_tz.format_timestamp("2026-07-15T12:00:00.000Z", "Europe/London")
            res_winter = canvas_tz.format_timestamp("2026-01-15T12:00:00.000Z", "Europe/London")
        self.assertIn("BST", res_summer)
        self.assertIn("GMT", res_winter)
        canvas_tz._resolve_zoneinfo.cache_clear()


class TestStreamingXlsxAndExportReconciliation(unittest.TestCase):
    def setUp(self) -> None:
        _make_isolated_data(self)
        self.devices = [("dev-x-a", "Alice Moto"), ("dev-x-b", "Bob Pixel")]
        _seed_device(self.devices[0][0], "SN-XA", "Alice Moto", tz_name="Europe/London")
        _seed_device(self.devices[1][0], "SN-XB", "Bob Pixel", tz_name="UTC")

    def test_streaming_xlsx_preserves_unicode_formulas_leading_zeros_and_32k_warning(self) -> None:
        _bulk_seed(20, self.devices)
        journal_store.amend_entry("je-b4-000004", {"practitioner_note": "Amended note 4", "reason": "Audit check"})

        # Export XLSX, CSV, JSONL, and full ZIP package.
        _, _, xlsx_bytes = export.export_journal_bundle(scope="all_phones", formats=["xlsx"], tz_name="Europe/London")
        _, _, csv_bytes = export.export_journal_bundle(scope="all_phones", formats=["csv"], tz_name="Europe/London")
        _, _, zip_bytes = export.export_journal_bundle(scope="all_phones", formats=["package"], tz_name="Europe/London")

        book = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        self.assertEqual(
            book.sheetnames,
            [
                "Overview",
                "Journal Activities",
                "Phones & Directions",
                "Amendments",
                "Phone Profiles",
                "Installed Apps",
                "Accounts",
                "State Records",
                "Phone Audit Logs",
            ],
        )

        # Check Overview discloses 32,767-char truncation.
        ws_ov = book["Overview"]
        ov_kv = {ws_ov.cell(r, 1).value: ws_ov.cell(r, 2).value for r in range(5, ws_ov.max_row + 1)}
        self.assertIn("XLSX text truncation notice", ov_kv)
        self.assertGreaterEqual(int(ov_kv["XLSX truncated cells (est.)"]), 1)

        ws_ja = book["Journal Activities"]
        hdrs = {ws_ja.cell(4, c).value: c for c in range(1, ws_ja.max_column + 1)}
        notes_col = hdrs["Note"]
        params_col = hdrs["Parameters"]
        id_col = hdrs["Entry ID"]
        row_by_id = {ws_ja.cell(r, id_col).value: r for r in range(5, ws_ja.max_row + 1)}

        # Unicode preserved intact.
        r1 = row_by_id["je-b4-000001"]
        self.assertIn("Café 東京", str(ws_ja.cell(r1, notes_col).value))
        # Leading zero string preserved inside JSON params cell.
        self.assertIn("0012345", str(ws_ja.cell(r1, params_col).value))

        # Formula injection neutralized + multiline preserved.
        r2 = row_by_id["je-b4-000002"]
        note_2 = str(ws_ja.cell(r2, notes_col).value)
        self.assertTrue(note_2.startswith("'="), f"Formula not neutralized: {note_2!r}")
        self.assertIn("\nLine 2\n", note_2)

        # >32,767 char note truncated cleanly in XLSX, preserved completely in CSV!
        r3 = row_by_id["je-b4-000003"]
        note_3_xlsx = str(ws_ja.cell(r3, notes_col).value)
        self.assertLessEqual(len(note_3_xlsx), 32767)
        self.assertIn("truncated in XLSX", note_3_xlsx)
        csv_text = csv_bytes.decode("utf-8-sig")
        self.assertIn("X" * 34000, csv_text)

        # Amendments sheet populated.
        ws_am = book["Amendments"]
        self.assertEqual(ws_am.cell(5, 3).value, "je-b4-000004")

        # ZIP package SHA256SUMS agrees for every member and manifest reconciles.
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest["included_count"], 20)
            self.assertEqual(len(manifest["entries"]), 20)
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").splitlines():
                if not line.strip():
                    continue
                digest, member = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(zf.read(member)).hexdigest(), digest)

        # Unified "page" scope export includes only the supplied page entry IDs.
        _, _, page_csv = export.export_journal_bundle(
            scope="page", entry_ids=["je-b4-000001", "je-b4-000005"], formats=["csv"], tz_name="UTC"
        )
        page_rows = list(csv.reader(io.StringIO(page_csv.decode("utf-8-sig"))))
        self.assertEqual(len(page_rows) - 1, 2)
        self.assertEqual({page_rows[1][1], page_rows[2][1]}, {"je-b4-000001", "je-b4-000005"})

        # Failed ZIP export never emits a partial archive.
        with mock.patch("export.zipfile.ZipFile.writestr", side_effect=RuntimeError("disk full")):
            with self.assertRaises(RuntimeError):
                export._write_deterministic_zip([("a.txt", b"hello")])


if __name__ == "__main__":
    unittest.main()
