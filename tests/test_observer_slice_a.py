"""Acceptance tests for Operation OBSERVER Slice A storage and Slice C exports.

Covers Acceptance Cases 01, 02, 03, 04, 05, and 11 plus security,
fail-closed ledger, timestamp fidelity, attachment validation, and formula
sanitization invariants.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import openpyxl

os.environ.setdefault("PUMA_MAP_OFFLINE", "1")
os.environ.setdefault("PUMA_RUN_PHYSICAL_ACCEPTANCE", "0")

import export  # noqa: E402
import journal_store  # noqa: E402
import migrations  # noqa: E402
import workbench as wb  # noqa: E402
from puma_canvas import observer_store  # noqa: E402


def _seed_journal_fixture(db_device_serial: str = "SYNTH-RAW-SERIAL-9988") -> dict:
    """Create 2 devices, 10 scripted actions, 1 genuine manual action, and 1 prior amendment."""
    with wb.transaction() as db:
        journal_store.ensure_schema(db)
        observer_store.ensure_schema(db)
        db.execute(
            "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES(?, ?, ?, ?, ?)",
            (
                "dev-obs-a",
                db_device_serial,
                "Test Pixel A",
                "2026-12-31T09:00:00Z",
                json.dumps(
                    {
                        "platform": "android",
                        "os_version": "15",
                        "model": "Pixel Test A",
                        "active_epoch_id": "ep-obs-a-1",
                    }
                ),
            ),
        )
        db.execute(
            "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES(?, ?, ?, ?, ?)",
            (
                "dev-obs-b",
                "SYNTH-RAW-SERIAL-7766",
                "Test iPhone B",
                "2026-12-31T09:00:00Z",
                json.dumps(
                    {
                        "platform": "ios",
                        "os_version": "18.2",
                        "model": "iPhone Test B",
                        "active_epoch_id": "ep-obs-b-1",
                    }
                ),
            ),
        )

    first_entry = None
    for idx in range(1, 11):
        entry = journal_store.record_automated_action(
            scenario_run_id="srun-obs-base",
            run_id=f"run-obs-{idx:02d}",
            node_id=f"msg-{idx:02d}",
            attempt_index=1,
            source_key=f"obs-slice-a:script:{idx:02d}",
            device_id="dev-obs-a",
            device_label="Test Pixel A",
            device_epoch_id="ep-obs-a-1",
            device_platform="android",
            scenario_id="scn-obs-base",
            scenario_name="Ten-message population",
            scenario_revision=1,
            app_id="android_messages",
            app_name="Messages",
            app_package="com.google.android.apps.messaging",
            app_version="20261201_00",
            action_id="send_message",
            action_label=f"Send message {idx}",
            intended_activity=f"Send synthetic message {idx}",
            started_at=f"2026-12-31T09:01:{idx:02d}Z",
            finished_at=f"2026-12-31T09:01:{idx:02d}Z",
            state="passed",
            execution_outcome="returned",
            exit_code=0,
        )
        if first_entry is None:
            first_entry = entry

    assert first_entry is not None
    genuine_manual = journal_store.add_manual_entry(
        {
            "device_id": "dev-obs-a",
            "device_epoch_id": "ep-obs-a-1",
            "app_name": "Settings",
            "activity": "Toggled airplane mode off before run",
            "occurred_at": "2026-12-31T09:00:30+00:00",
            "practitioner_outcome": "confirmed",
        },
        source_key="obs-slice-a:genuine-manual",
    )
    amendment = journal_store.amend_entry(
        first_entry["id"],
        {
            "reason": "Clarified message sequence label during baseline check",
            "practitioner_note": "Verified message 1 visible in thread.",
            "practitioner_outcome": "confirmed",
            "expected_revision": 1,
        },
        source_key="obs-slice-a:prior-amendment",
    )
    return {
        "first_entry": first_entry,
        "genuine_manual": genuine_manual,
        "amendment": amendment,
        "raw_serial_a": db_device_serial,
        "raw_serial_b": "SYNTH-RAW-SERIAL-7766",
    }


def _xlsx_sheet_snapshot(xlsx_bytes: bytes) -> tuple[list[str], list[list[object]]]:
    book = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    try:
        names = list(book.sheetnames)
        ws = book["Journal Activities"]
        rows = [[cell.value for cell in row] for row in ws.iter_rows()]
        return names, rows
    finally:
        book.close()


class TestObserverSliceAAndC(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-observer-slice-a-")
        self._prev_data = wb.DATA
        self._prev_preview = getattr(wb, "PREVIEW_ONLY", False)
        self._prev_env_chk = os.environ.get("PUMA_OBSERVER_CHECKPOINTS")
        os.environ.pop("PUMA_OBSERVER_CHECKPOINTS", None)
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        if self._prev_env_chk is None:
            os.environ.pop("PUMA_OBSERVER_CHECKPOINTS", None)
        else:
            os.environ["PUMA_OBSERVER_CHECKPOINTS"] = self._prev_env_chk
        wb.DATA = self._prev_data
        wb.PREVIEW_ONLY = self._prev_preview
        self._tmp.cleanup()

    def test_migration_keeps_schema_v13_and_creates_observer_tables(self) -> None:
        self.assertEqual(migrations.SCHEMA_VERSION, 13)
        with wb.transaction() as db:
            user_ver = db.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            }
            triggers = {
                row[0]
                for row in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall()
            }
        self.assertEqual(user_ver, 13)
        for tbl in (
            "observer_observations",
            "observer_checkpoints",
            "observer_reviews",
            "observer_settings",
        ):
            self.assertIn(tbl, tables)
        for trg in (
            "trg_observer_observations_no_update",
            "trg_observer_observations_no_delete",
            "trg_observer_checkpoints_no_update",
            "trg_observer_checkpoints_no_delete",
            "trg_observer_reviews_no_update",
            "trg_observer_reviews_no_delete",
        ):
            self.assertIn(trg, triggers)

    def test_case_01_03_unsolicited_sms_zero_journal_delta_and_export_separation(self) -> None:
        seeded = _seed_journal_fixture()

        before_list = journal_store.list_entries(limit=100)
        _fn, _ct, before_man_bytes = export.export_journal_bundle(scope="all_phones", formats=["manifest"])
        _fn, _ct, before_csv = export.export_journal_bundle(scope="all_phones", formats=["csv"])
        _fn, _ct, before_xlsx = export.export_journal_bundle(scope="all_phones", formats=["xlsx"])
        _fn, _ct, before_ld_bytes = export.export_journal_bundle(scope="all_phones", formats=["jsonld"])
        before_man = json.loads(before_man_bytes.decode("utf-8"))
        before_sheets, before_ja_rows = _xlsx_sheet_snapshot(before_xlsx)
        before_ld = json.loads(before_ld_bytes.decode("utf-8"))

        # Record unsolicited carrier SMS (never sets intended or dispatched).
        obs = observer_store.record_observation(
            {
                "category": "incoming_sms",
                "event_source": "carrier_sms_banner",
                "recorder_type": "practitioner",
                "recorder_name": "Alice",
                "device_id": "dev-obs-a",
                "observed_at_utc": "2026-12-31T09:01:05+01:00",
                "time_basis": "reported_local",
                "description": "=SUM(1,2) Unexpected carrier welcome SMS",
                "details": {"sender": "CARRIER", "serial": seeded["raw_serial_a"]},
            },
            source_key="obs:carrier-sms-01",
        )
        self.assertEqual(obs["device_epoch_id"], "ep-obs-a-1")
        self.assertEqual(obs["scenario_run_id"], "")
        self.assertEqual(obs["truth_domain"], "observed")
        self.assertIs(obs["is_unsolicited"], True)
        self.assertEqual(obs["observed_tz_offset"], "+01:00")
        self.assertEqual(obs["observed_at_utc"], "2026-12-31T08:01:05.000+00:00")
        self.assertEqual(
            obs["epistemic_stages"],
            {"intended": False, "dispatched": False, "observed": True, "unsolicited": True},
        )
        self.assertNotIn(seeded["raw_serial_a"], json.dumps(obs))

        # Add a checkpoint with formula string & raw serial in error_summary to verify scrubbing/safety.
        serial_sha = hashlib.sha256(seeded["raw_serial_a"].encode("utf-8")).hexdigest()
        observer_store.record_checkpoint(
            None,
            checkpoint_group_id="grp-1",
            checkpoint_kind="before_run",
            device_id="dev-obs-a",
            hardware_serial_sha256=serial_sha,
            target_kind="os",
            field="os_version",
            value="=15.0",
            status="observed",
            collection_method="adb_getprop",
            observed_at_utc="2026-12-31T09:00:00Z",
            error_summary=f"note with {seeded['raw_serial_a']}",
            source_key="chk:before:os_version",
        )
        review = observer_store.record_review(
            {
                "target_kind": "observation",
                "target_id": obs["id"],
                "disposition": "benign_noise",
                "rationale": f"Carrier text ignored; raw={seeded['raw_serial_a']}",
                "affected_action_ids": ["msg-05"],
            },
            caller_kind="practitioner",
            source_key="rev:carrier-sms-01",
        )
        self.assertEqual(review["target_revision_id"], obs["id"])
        self.assertNotIn(seeded["raw_serial_a"], review["rationale"])

        after_list = journal_store.list_entries(limit=100)
        _fn, _ct, after_man_bytes = export.export_journal_bundle(scope="all_phones", formats=["manifest"])
        _fn, _ct, after_csv = export.export_journal_bundle(scope="all_phones", formats=["csv"])
        _fn, _ct, after_xlsx = export.export_journal_bundle(scope="all_phones", formats=["xlsx"])
        _fn, _ct, after_html = export.export_journal_bundle(scope="all_phones", formats=["html_dossier"])
        _fn, _ct, after_ld_bytes = export.export_journal_bundle(scope="all_phones", formats=["jsonld"])
        after_man = json.loads(after_man_bytes.decode("utf-8"))
        after_sheets, after_ja_rows = _xlsx_sheet_snapshot(after_xlsx)
        after_ld = json.loads(after_ld_bytes.decode("utf-8"))
        html_text = after_html.decode("utf-8")

        # Exact zero delta on all journal counts, CSV, Journal Activities sheet, and provenance summary.
        self.assertEqual(after_list["summary"], before_list["summary"])
        self.assertEqual(after_man["summary"], before_man["summary"])
        self.assertEqual(after_man["entry_count"], before_man["entry_count"])
        self.assertEqual(after_man["amendment_count"], before_man["amendment_count"])
        self.assertEqual(after_man["provenance_summary"], before_man["provenance_summary"])
        self.assertEqual(after_man["phones"], before_man["phones"])
        self.assertEqual(after_man["directions"], before_man["directions"])
        self.assertEqual(after_csv, before_csv)
        self.assertEqual(after_ja_rows, before_ja_rows)

        # Genuine manual entry stays inside journal_entries; carrier SMS stays exclusively outside.
        entry_ids = {e["id"] for e in after_man["entries"]}
        self.assertIn(seeded["genuine_manual"]["id"], entry_ids)
        self.assertNotIn(obs["id"], entry_ids)
        self.assertIn("environmental_observations", after_man)
        self.assertEqual(after_man["environmental_observations"]["observation_count"], 1)
        self.assertEqual(after_man["environmental_observations"]["checkpoint_count"], 1)
        self.assertEqual(after_man["environmental_observations"]["review_count"], 1)
        self.assertNotIn(seeded["raw_serial_a"], after_man_bytes.decode("utf-8"))

        # Separate XLSX sheets and formula sanitization.
        self.assertEqual(after_sheets[: len(before_sheets)], before_sheets)
        self.assertIn("Environmental Observations", after_sheets)
        self.assertIn("Version Checkpoints", after_sheets)
        book = openpyxl.load_workbook(io.BytesIO(after_xlsx), data_only=False)
        try:
            ws_eo = book["Environmental Observations"]
            eo_desc = str(ws_eo.cell(5, 20).value)
            self.assertTrue(eo_desc.startswith("'="), f"Expected sanitized formula text, got {eo_desc!r}")
            ws_vc = book["Version Checkpoints"]
            vc_val = str(ws_vc.cell(5, 11).value)
            self.assertTrue(vc_val.startswith("'="), f"Expected sanitized formula text, got {vc_val!r}")
            self.assertNotIn(seeded["raw_serial_a"], str(ws_vc.cell(5, 20).value))
        finally:
            book.close()

        # Separate HTML dossier section.
        self.assertIn("Environmental Observations (Unsolicited)", html_text)
        self.assertIn("Unexpected carrier welcome SMS", html_text)
        self.assertNotIn(seeded["raw_serial_a"], html_text)

        # Distinct JSON-LD types (never InvestigativeAction); baseline entryCount untouched.
        before_ds = next(n for n in before_ld["@graph"] if n["@type"] == "dcat:Dataset")
        after_ds = next(n for n in after_ld["@graph"] if n["@type"] == "dcat:Dataset")
        self.assertEqual(after_ds["puma:entryCount"], before_ds["puma:entryCount"])
        obs_nodes = [n for n in after_ld["@graph"] if n.get("@type") == ["prov:Entity", "puma:EnvironmentalObservation"]]
        rev_nodes = [n for n in after_ld["@graph"] if n.get("@type") == ["prov:Activity", "puma:ObserverReview"]]
        self.assertEqual(len(obs_nodes), 1)
        self.assertEqual(len(rev_nodes), 1)
        self.assertNotIn("case-investigation:InvestigativeAction", obs_nodes[0]["@type"])
        self.assertNotIn("case-investigation:InvestigativeAction", rev_nodes[0]["@type"])

        # CSV column header count unchanged.
        hdr_cols = next(csv.reader(io.StringIO(after_csv.decode("utf-8-sig"))))
        before_hdr_cols = next(csv.reader(io.StringIO(before_csv.decode("utf-8-sig"))))
        self.assertEqual(hdr_cols, before_hdr_cols)

    def test_case_02_fixed_population_comparison(self) -> None:
        selected = [f"msg-{i:02d}" for i in range(1, 11)]
        recovered = [f"msg-{i:02d}" for i in range(1, 10)] + ["sms-carrier-01"]
        res = observer_store.evaluate_population_comparison(
            selected,
            recovered,
            environmental_items=[{"id": "sms-carrier-01", "category": "incoming_sms"}],
        )
        self.assertEqual(res["selected_total"], 10)
        self.assertEqual(res["matched_count"], 9)
        self.assertEqual(res["recovered_total"], 10)
        self.assertEqual(res["missing_ids"], ["msg-10"])
        self.assertEqual(res["environmental_recovered_ids"], ["sms-carrier-01"])
        self.assertEqual(res["unresolved_recovered_ids"], [])
        self.assertEqual(res["score_label"], "9/10")
        self.assertIs(res["complete_claim_allowed"], False)

        # Even if all 10 selected match, an unresolved extra item blocks complete claim.
        res_unres = observer_store.evaluate_population_comparison(
            selected,
            selected + ["mystery-item-99"],
            environmental_items=[],
        )
        self.assertEqual(res_unres["score_label"], "10/10")
        self.assertEqual(res_unres["unresolved_recovered_ids"], ["mystery-item-99"])
        self.assertIs(res_unres["complete_claim_allowed"], False)

    def test_case_04_two_devices_runless_idempotency_conflict_and_scope(self) -> None:
        _seed_journal_fixture()

        payload_a = {
            "category": "incoming_sms",
            "event_source": "carrier_sms_banner",
            "recorder_type": "collector",
            "recorder_name": "watcher",
            "client_event_id": "evt-001",
            "device_id": "dev-obs-a",
            "observed_at_utc": "2026-12-31T10:00:00-05:00",
            "time_basis": "exact_device_clock",
            "description": "Between-run SMS on Pixel A",
        }
        rec_a = observer_store.record_observation(payload_a, source_key="sk-dev-a-1")
        self.assertEqual(rec_a["scenario_run_id"], "")
        self.assertEqual(rec_a["observed_tz_offset"], "-05:00")
        self.assertIs(rec_a["deduplicated"], False)

        # Idempotent retry via source_key.
        retry_sk = observer_store.record_observation(payload_a, source_key="sk-dev-a-1")
        self.assertIs(retry_sk["deduplicated"], True)
        self.assertEqual(retry_sk["id"], rec_a["id"])

        # Idempotent retry via (recorder_type, client_event_id).
        retry_ce = observer_store.record_observation(payload_a, source_key="")
        self.assertIs(retry_ce["deduplicated"], True)
        self.assertEqual(retry_ce["id"], rec_a["id"])

        # Divergent payload raises ConflictError on both source_key and client_event_id.
        with self.assertRaises(wb.ConflictError):
            observer_store.record_observation({**payload_a, "description": "TAMPERED"}, source_key="sk-dev-a-1")
        with self.assertRaises(wb.ConflictError):
            observer_store.record_observation({**payload_a, "description": "TAMPERED"}, source_key="sk-dev-a-2")

        # Separate device B observation (naive timestamp keeps empty offset).
        rec_b = observer_store.record_observation(
            {
                "category": "os_dialog",
                "event_source": "system_prompt",
                "recorder_type": "practitioner",
                "client_event_id": "evt-001",  # Same client_event_id allowed for different recorder_type.
                "device_id": "dev-obs-b",
                "observed_at_utc": "2026-12-31T11:00:00",
                "time_basis": "reported_local",
                "description": "Trust dialog on iPhone B",
            },
            source_key="sk-dev-b-1",
        )
        self.assertEqual(rec_b["observed_tz_offset"], "")
        self.assertEqual(rec_b["device_epoch_id"], "ep-obs-b-1")
        self.assertEqual(rec_b["scenario_run_id"], "")

        # Runless filter returns both between-run observations.
        runless = observer_store.list_observations(scenario_run_id="")
        self.assertEqual({r["id"] for r in runless}, {rec_a["id"], rec_b["id"]})

        # Phone-scoped export includes only that phone's observation.
        _fn, _ct, man_b_bytes = export.export_journal_bundle(
            scope="phone", device_id="dev-obs-b", formats=["manifest"]
        )
        man_b = json.loads(man_b_bytes.decode("utf-8"))
        self.assertEqual(
            [o["id"] for o in man_b["environmental_observations"]["observations"]],
            [rec_b["id"]],
        )

        # Run-scoped export for srun-obs-base (dev-obs-a) includes dev-obs-a's runless observation, not dev-obs-b's.
        _fn, _ct, man_r_bytes = export.export_journal_bundle(
            scope="run", scenario_run_id="srun-obs-base", formats=["manifest"]
        )
        man_r = json.loads(man_r_bytes.decode("utf-8"))
        self.assertEqual(
            [o["id"] for o in man_r["environmental_observations"]["observations"]],
            [rec_a["id"]],
        )

    def test_case_05_amend_retract_history_restart_ledger_tamper_and_companion_zip(self) -> None:
        seeded = _seed_journal_fixture()

        orig = observer_store.record_observation(
            {
                "category": "incoming_sms",
                "event_source": "carrier_sms_banner",
                "device_id": "dev-obs-a",
                "occurred_start_utc": "2026-12-31T09:01:00Z",
                "occurred_end_utc": "2026-12-31T09:01:30Z",
                "time_basis": "estimated_interval",
                "description": "Original SMS text",
            },
            source_key="obs:amend-orig",
        )
        self.assertEqual(orig["revision_n"], 1)

        # Stale/wrong expected_revision raises ConflictError.
        with self.assertRaises(wb.ConflictError):
            observer_store.amend_observation(
                orig["id"],
                {"amendment_reason": "Bad rev", "expected_revision": 99, "description": "Nope"},
                source_key="obs:amend-bad-rev",
            )

        rev2 = observer_store.amend_observation(
            orig["id"],
            {
                "amendment_reason": "Opened banner and confirmed carrier sender",
                "expected_revision": 1,
                "event_source": "carrier_sms_opened",
                "description": "Verified carrier welcome SMS",
            },
            source_key="obs:amend-rev2",
        )
        self.assertEqual(rev2["revision_n"], 2)
        self.assertEqual(rev2["root_observation_id"], orig["id"])
        self.assertEqual(rev2["supersedes_observation_id"], orig["id"])

        # Safe retry returns deduplicated rev2 even though current revision is now 2.
        rev2_retry = observer_store.amend_observation(
            orig["id"],
            {
                "amendment_reason": "Opened banner and confirmed carrier sender",
                "expected_revision": 1,
                "event_source": "carrier_sms_opened",
                "description": "Verified carrier welcome SMS",
            },
            source_key="obs:amend-rev2",
        )
        self.assertIs(rev2_retry["deduplicated"], True)
        self.assertEqual(rev2_retry["id"], rev2["id"])

        # Retract in rev3; original rows remain intact.
        rev3 = observer_store.amend_observation(
            orig["id"],
            {
                "amendment_reason": "Entered against wrong test run note",
                "retracted": True,
                "retraction_reason": "Duplicate manual sighting",
                "expected_revision": 2,
            },
            source_key="obs:amend-rev3",
        )
        self.assertIs(rev3["retracted"], True)
        self.assertEqual(observer_store.list_observations(include_retracted=False), [])
        with_hist = observer_store.list_observations(include_history=True, include_retracted=True)
        self.assertEqual(len(with_hist), 1)
        self.assertEqual(len(with_hist[0]["revisions"]), 3)
        self.assertEqual(with_hist[0]["revisions"][0]["description"], "Original SMS text")
        self.assertEqual(with_hist[0]["revisions"][1]["description"], "Verified carrier welcome SMS")
        self.assertIs(with_hist[0]["revisions"][2]["retracted"], True)

        # Simulate restart (re-run wb.setup()) and re-verify state + ledger.
        wb.setup()
        fetched = observer_store.get_observation(orig["id"], include_history=True)
        self.assertEqual(len(fetched["revisions"]), 3)

        # Add checkpoints covering all 6 statuses and verify transition detection in companion ZIP.
        hw_sha = hashlib.sha256(seeded["raw_serial_a"].encode("utf-8")).hexdigest()
        for idx, st in enumerate(observer_store.CHECKPOINT_STATUSES):
            observer_store.record_checkpoint(
                None,
                checkpoint_group_id=f"grp-status-{idx}",
                checkpoint_kind="before_run" if idx == 0 else "after_run",
                device_id="dev-obs-a",
                hardware_serial_sha256=hw_sha,
                target_kind="app",
                target_identifier="com.google.android.apps.messaging",
                field="app_version",
                value=("1.0.0" if idx == 0 else ("1.1.0" if st == "observed" else "")),
                status=st,
                observed_at_utc=f"2026-12-31T09:0{idx}:00Z",
                source_key=f"chk:status:{st}",
            )
        observer_store.record_checkpoint(
            None,
            checkpoint_group_id="grp-status-final",
            checkpoint_kind="after_run",
            device_id="dev-obs-a",
            hardware_serial_sha256=hw_sha,
            target_kind="app",
            target_identifier="com.google.android.apps.messaging",
            field="app_version",
            value="1.1.0",
            status="observed",
            observed_at_utc="2026-12-31T09:10:00Z",
            source_key="chk:status:final",
        )
        observer_store.record_review(
            {
                "target_kind": "observation",
                "target_id": orig["id"],
                "disposition": "exclude_test",
                "rationale": "Retracted duplicate.",
            },
            caller_kind="practitioner",
            source_key="rev:final",
        )

        # Verify ledger passes before tampering.
        ok_check = observer_store.verify_observer_ledger()
        self.assertIs(ok_check["valid"], True, ok_check["errors"])
        self.assertEqual(ok_check["checked_rows"]["observer_observations"], 3)
        self.assertEqual(ok_check["checked_rows"]["observer_checkpoints"], 7)
        self.assertEqual(ok_check["checked_rows"]["observer_reviews"], 1)

        # Export companion ZIP and verify members, SHA256SUMS, and scrubbing.
        zip_name, zip_ct, zip_bytes = export.export_observer_companion_package(
            device_id="dev-obs-a",
            stem="pixel-a",
        )
        self.assertEqual(zip_name, "pixel-a-environment-observations.zip")
        self.assertEqual(zip_ct, "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = set(zf.namelist())
            expected_members = {
                "environment-observations.jsonl",
                "observer-checkpoints.jsonl",
                "observer-analysis.json",
                "observer-reviews.jsonl",
                "environment-manifest.json",
                "SHA256SUMS.txt",
            }
            self.assertEqual(names, expected_members)
            sums_lines = [ln for ln in zf.read("SHA256SUMS.txt").decode("utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(sums_lines), 5)
            for line in sums_lines:
                exp_sha, arc = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(zf.read(arc)).hexdigest(), exp_sha)
            analysis = json.loads(zf.read("observer-analysis.json").decode("utf-8"))
            diffs_or_trans = analysis.get("differences") if "differences" in analysis else analysis.get("transitions")
            self.assertGreaterEqual(len(diffs_or_trans or []), 1)
            self.assertNotIn(seeded["raw_serial_a"], zf.read("environment-manifest.json").decode("utf-8"))
            self.assertNotIn(seeded["raw_serial_a"], zf.read("observer-checkpoints.jsonl").decode("utf-8"))

        # Verify SQLite append-only triggers reject UPDATE and DELETE.
        with wb.transaction() as db:
            for tbl in ("observer_observations", "observer_checkpoints", "observer_reviews"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(f"UPDATE {tbl} SET seq = 999")
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(f"DELETE FROM {tbl}")

        # Verify tampering with ledger.jsonl is detected.
        ledger_path = wb.DATA / "observer" / "ledger.jsonl"
        orig_ledger_text = ledger_path.read_text(encoding="utf-8")
        ledger_path.write_text(orig_ledger_text.replace("Original SMS text", "Tampered SMS text"), encoding="utf-8")
        bad_ledger = observer_store.verify_observer_ledger()
        self.assertIs(bad_ledger["valid"], False)
        self.assertTrue(bad_ledger["errors"])

        # Restore ledger.jsonl, then verify tampering with SQLite row (dropping trigger) is detected.
        ledger_path.write_text(orig_ledger_text, encoding="utf-8")
        self.assertIs(observer_store.verify_observer_ledger()["valid"], True)
        with wb.transaction() as db:
            db.execute("DROP TRIGGER trg_observer_observations_no_update")
            db.execute("UPDATE observer_observations SET payload_sha256 = ?", ("f" * 64,))
        bad_db = observer_store.verify_observer_ledger()
        self.assertIs(bad_db["valid"], False)
        self.assertTrue(any("payload_sha256" in e for e in bad_db["errors"]))

    def test_case_11_empty_observer_tables_and_legacy_db_parity(self) -> None:
        _seed_journal_fixture()

        for fmt_name in ("manifest", "xlsx", "html_dossier", "jsonld"):
            _fn, _ct, payload = export.export_journal_bundle(scope="all_phones", formats=[fmt_name])
            if fmt_name == "manifest":
                man = json.loads(payload.decode("utf-8"))
                self.assertNotIn("environmental_observations", man)
            elif fmt_name == "xlsx":
                sheets, _rows = _xlsx_sheet_snapshot(payload)
                self.assertNotIn("Environmental Observations", sheets)
                self.assertNotIn("Version Checkpoints", sheets)
            elif fmt_name == "html_dossier":
                text = payload.decode("utf-8")
                self.assertNotIn("Environmental Observations (Unsolicited)", text)
                self.assertNotIn('id="environmental-observations"', text)
            elif fmt_name == "jsonld":
                ld = json.loads(payload.decode("utf-8"))
                types = [n.get("@type") for n in ld["@graph"]]
                self.assertNotIn(["prov:Entity", "puma:EnvironmentalObservation"], types)
                self.assertNotIn(["prov:Activity", "puma:ObserverReview"], types)

        # Also simulate a historical DB where observer tables do not exist yet.
        with wb.transaction() as db:
            for tbl in ("observer_observations", "observer_checkpoints", "observer_reviews", "observer_settings"):
                db.execute(f"DROP TABLE IF EXISTS {tbl}")
        _fn, _ct, legacy_man_bytes = export.export_journal_bundle(scope="all_phones", formats=["manifest"])
        legacy_man = json.loads(legacy_man_bytes.decode("utf-8"))
        self.assertNotIn("environmental_observations", legacy_man)
        self.assertEqual(legacy_man["entry_count"], 11)

    def test_security_fail_closed_ledger_permissions_settings_and_timestamps(self) -> None:
        seeded = _seed_journal_fixture()

        # Fail-closed ledger write: no row written to SQLite if ledger append raises.
        with mock.patch.object(observer_store.AppendOnlyLedger, "append", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                observer_store.record_observation(
                    {"device_id": "dev-obs-a", "category": "other", "description": "Must not persist"},
                    source_key="obs:fail-closed",
                )
        with wb.transaction() as db:
            cnt = db.execute("SELECT COUNT(*) FROM observer_observations").fetchone()[0]
        self.assertEqual(cnt, 0)

        # Strict timestamp validation (does not accept junk or start > end).
        with self.assertRaises(ValueError):
            observer_store.record_observation(
                {"device_id": "dev-obs-a", "observed_at_utc": "not-a-timestamp"}
            )
        with self.assertRaises(ValueError):
            observer_store.record_observation(
                {
                    "device_id": "dev-obs-a",
                    "occurred_start_utc": "2026-12-31T10:00:00Z",
                    "occurred_end_utc": "2026-12-31T09:00:00Z",
                }
            )
        with self.assertRaises(ValueError):
            observer_store.record_observation({"device_id": "dev-obs-a", "truth_domain": "intended"})
        with self.assertRaises(ValueError):
            observer_store.record_observation({"device_id": "dev-obs-a", "is_unsolicited": False})

        # Raw serial rejected for SHA-256 columns on checkpoints.
        with self.assertRaises(ValueError):
            observer_store.record_checkpoint(
                None,
                checkpoint_group_id="grp-bad-sha",
                checkpoint_kind="before_run",
                device_id="dev-obs-a",
                hardware_serial_sha256=seeded["raw_serial_a"],
                target_kind="os",
                field="os_version",
                status="observed",
            )

        # Non-practitioner callers refused on record_review.
        for bad_caller in ("collector", "remote", "automated", ""):
            with self.assertRaises(PermissionError):
                observer_store.record_review(
                    {"target_kind": "observation", "target_id": "obs-x", "disposition": "acknowledged"},
                    caller_kind=bad_caller,
                )

        # Checkpoint collection settings & PUMA_OBSERVER_CHECKPOINTS env override.
        self.assertEqual(observer_store.get_checkpoint_collection_setting(), (False, "default"))
        self.assertIs(observer_store.is_checkpoint_collection_enabled(), False)
        saved = observer_store.set_checkpoint_collection_enabled(True, updated_by="alice")
        self.assertIs(saved["enabled"], True)
        self.assertEqual(saved["source"], "setting")
        os.environ["PUMA_OBSERVER_CHECKPOINTS"] = "0"
        self.assertEqual(observer_store.get_checkpoint_collection_setting(), (False, "env"))
        self.assertIs(observer_store.is_checkpoint_collection_enabled(), False)
        os.environ["PUMA_OBSERVER_CHECKPOINTS"] = "1"
        self.assertEqual(observer_store.get_checkpoint_collection_setting(), (True, "env"))

    def test_attachment_verification_traversal_and_symlink_rejection(self) -> None:
        _seed_journal_fixture()

        # Valid base64 attachment saved under observer_attachments with verified SHA-256 & bytes.
        content = b"carrier sms screenshot bytes"
        b64 = base64.b64encode(content).decode("ascii")
        exp_sha = hashlib.sha256(content).hexdigest()
        obs = observer_store.record_observation(
            {
                "device_id": "dev-obs-a",
                "category": "incoming_sms",
                "attachments": [
                    {
                        "filename": "carrier.txt",
                        "content_base64": b64,
                        "sha256": exp_sha,
                        "size_bytes": len(content),
                    }
                ],
            },
            source_key="obs:att-ok",
        )
        self.assertEqual(len(obs["evidence_refs"]), 1)
        ref = obs["evidence_refs"][0]
        self.assertEqual(ref["sha256"], exp_sha)
        self.assertEqual(ref["bytes"], len(content))
        saved_file = wb.DATA / "observer_attachments" / ref["relative_path"]
        self.assertTrue(saved_file.is_file())

        # Copy from journal_attachments succeeds.
        jnl_dir = wb.DATA / "journal_attachments"
        jnl_dir.mkdir(parents=True, exist_ok=True)
        jnl_file = jnl_dir / "note.log"
        jnl_file.write_bytes(b"log line")
        copied = observer_store.save_observer_attachment({"source_path": str(jnl_file)})
        self.assertEqual(copied["sha256"], hashlib.sha256(b"log line").hexdigest())
        self.assertTrue((wb.DATA / "observer_attachments" / copied["relative_path"]).is_file())

        # Mismatched SHA-256 or byte size rejected.
        with self.assertRaises(ValueError):
            observer_store.save_observer_attachment(
                {"filename": "bad.txt", "content_base64": b64, "sha256": "0" * 64}
            )
        with self.assertRaises(ValueError):
            observer_store.save_observer_attachment(
                {"filename": "bad.txt", "content_base64": b64, "size_bytes": 999}
            )

        # Path traversal and absolute outside path rejected.
        outside = wb.DATA / "outside.txt"
        outside.write_bytes(b"secret")
        for bad_path in ("../outside.txt", "..\\outside.txt", str(outside)):
            with self.assertRaises(PermissionError):
                observer_store.save_observer_attachment({"source_path": bad_path})
            with self.assertRaises(PermissionError):
                observer_store.record_observation(
                    {"device_id": "dev-obs-a", "evidence_refs": [{"relative_path": bad_path}]}
                )

        # Symlink inside observer_attachments rejected (real symlink if OS permits, plus guard mock).
        obs_dir = wb.DATA / "observer_attachments"
        sym_path = obs_dir / "link_outside.txt"
        try:
            os.symlink(outside, sym_path)
        except OSError:
            with mock.patch.object(observer_store, "_is_reparse_or_symlink", return_value=True):
                with self.assertRaises(PermissionError):
                    observer_store.save_observer_attachment({"source_path": str(jnl_file)})
        else:
            with self.assertRaises(PermissionError):
                observer_store.save_observer_attachment({"source_path": str(sym_path)})

    def test_review_remediations_m1_m2_m3_l1_l2_l6(self) -> None:
        seeded = _seed_journal_fixture()
        raw_a = seeded["raw_serial_a"]
        raw_b = seeded["raw_serial_b"]

        # OBS-M3: cross-device serial scrubbing and checkpoint target_identifier/detail_code scrubbing.
        obs_cross = observer_store.record_observation(
            {
                "device_id": "dev-obs-a",
                "category": "incoming_sms",
                "event_source": "carrier_sms_banner",
                "description": f"Text mentioned peer device {raw_b}",
                "details": {"peer_ref": raw_b},
                "observed_at_utc": "2026-12-31T09:01:05+01:00",
            },
            source_key="obs:rem:m3-obs",
        )
        self.assertNotIn(raw_b, obs_cross["description"])
        self.assertNotIn(raw_b, json.dumps(obs_cross["details"]))

        chk_scrub = observer_store.record_checkpoint(
            None,
            checkpoint_group_id="grp-rem-m3",
            checkpoint_kind="before_run",
            device_id="dev-obs-a",
            target_kind="app",
            target_identifier=f"com.example.{raw_b}",
            field="app_version",
            value=f"v-{raw_b}",
            status="failed",
            collection_method="adb_dumpsys_package_targeted",
            observed_at_utc="2026-12-31T09:00:00Z",
            detail_code=f"err_{raw_b}",
            error_summary=f"failed on {raw_a} and {raw_b}",
            source_key="chk:rem:m3",
        )
        self.assertNotIn(raw_b, chk_scrub["target_identifier"])
        self.assertNotIn(raw_b, chk_scrub["detail_code"])
        self.assertNotIn(raw_a, chk_scrub["error_summary"])
        self.assertNotIn(raw_b, chk_scrub["error_summary"])

        # OBS-L6: boolean expected_revision rejected explicitly.
        with self.assertRaises(ValueError):
            observer_store.amend_observation(
                obs_cross["id"],
                {"amendment_reason": "bool rev check", "expected_revision": True},
                source_key="obs:rem:l6-bool",
            )

        # OBS-L2: supersedes_review_id targeting a different observation refused.
        obs_b = observer_store.record_observation(
            {
                "device_id": "dev-obs-b",
                "category": "notification",
                "description": "Peer notification between runs",
                "scenario_run_id": "",
                "observed_at_utc": "2026-12-31T09:02:00Z",
            },
            source_key="obs:rem:dev-b-runless",
        )
        rev_a = observer_store.record_review(
            {
                "target_kind": "observation",
                "target_id": obs_cross["id"],
                "device_id": "dev-obs-a",
                "disposition": "acknowledged",
                "rationale": "Initial review on device A.",
            },
            source_key="rev:rem:a",
        )
        with self.assertRaises(ValueError):
            observer_store.record_review(
                {
                    "target_kind": "observation",
                    "target_id": obs_b["id"],
                    "device_id": "dev-obs-b",
                    "supersedes_review_id": rev_a["id"],
                    "disposition": "benign_noise",
                    "rationale": "Cross-target supersede must fail.",
                },
                source_key="rev:rem:bad-sup",
            )

        # OBS-M2: scenario_run_ids export must not leak unrelated dev-b runless rows, and includes overlapping actions.
        observer_store.record_checkpoint(
            None,
            checkpoint_group_id="grp-rem-m2-1",
            checkpoint_kind="before_run",
            device_id="dev-obs-a",
            device_epoch_id="ep-obs-a-1",
            platform="android",
            target_kind="app",
            target_identifier="com.google.android.apps.messaging",
            field="app_version",
            value="20261201_00",
            status="observed",
            collection_method="adb_dumpsys_package_targeted",
            observed_at_utc="2026-12-31T09:00:00Z",
            scenario_run_id="srun-obs-a",
            source_key="chk:rem:m2-1",
        )
        observer_store.record_checkpoint(
            None,
            checkpoint_group_id="grp-rem-m2-2",
            checkpoint_kind="after_run",
            device_id="dev-obs-a",
            device_epoch_id="ep-obs-a-1",
            platform="android",
            target_kind="app",
            target_identifier="com.google.android.apps.messaging",
            field="app_version",
            value="20261215_00",
            status="observed",
            collection_method="adb_dumpsys_package_targeted",
            observed_at_utc="2026-12-31T09:05:00Z",
            scenario_run_id="srun-obs-a",
            source_key="chk:rem:m2-2",
        )
        _zname, _zct, zbytes = export.export_observer_companion_package(
            scenario_run_ids=["srun-obs-a"],
            stem="rem-m2",
        )
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            obs_lines = [
                json.loads(line)
                for line in zf.read("environment-observations.jsonl").decode("utf-8").splitlines()
                if line.strip()
            ]
            analysis = json.loads(zf.read("observer-analysis.json").decode("utf-8"))
        self.assertTrue(obs_lines)
        self.assertTrue(all(r["device_id"] == "dev-obs-a" for r in obs_lines))
        self.assertFalse(any(r["id"] == obs_b["id"] for r in obs_lines))
        self.assertTrue(analysis.get("potentially_affected_actions"))

        # OBS-L1: action_runner._matches_exploratory_installation strips hidden/disabled/dexopt sections.
        import action_runner
        dumpsys_hidden = (
            "Packages:\n"
            "  Package [com.example.app]\n"
            "Hidden system packages:\n"
            "  Package [com.example.app]\n"
            "    versionName=1.0.0\n"
            "    versionCode=10\n"
        )
        self.assertFalse(
            action_runner._matches_exploratory_installation(
                dumpsys_hidden, {"version": "1.0.0", "build": "10"}
            )
        )

        # OBS-M1: verify_observer_ledger detects column mutation even when payload_sha256 is left unchanged.
        self.assertIs(observer_store.verify_observer_ledger()["valid"], True)
        with wb.transaction() as db:
            db.execute("DROP TRIGGER trg_observer_observations_no_update")
            db.execute(
                "UPDATE observer_observations SET description = 'tampered text' WHERE id = ?",
                (obs_cross["id"],),
            )
        bad = observer_store.verify_observer_ledger()
        self.assertIs(bad["valid"], False)
        self.assertTrue(any("SQLite column digest mismatch" in e for e in bad["errors"]))


if __name__ == "__main__":
    unittest.main()
