"""Operation BASTION export parity, redaction, JSON-LD, and journal persistence tests.

Runs strictly offline against an isolated temporary ``PUMA_WORKBENCH_DATA``
directory with zero live devices and zero network access.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import export
import journal_store
import workbench as wb
from puma_canvas import farm_service

ELEVEN_JSONLD_INTERVENTION_PROPS = (
    "puma:interventionId",
    "puma:interventionKind",
    "puma:recoveryOfNodeId",
    "puma:interventionOperator",
    "puma:interventionNote",
    "puma:skipReason",
    "puma:skippedByNodeId",
    "puma:operatorReported",
    "puma:independentlyVerified",
    "puma:relatedEntryId",
    "puma:executionPolicy",
)

LONG_XPATH = (
    "//XCUIElementTypeApplication[@name=\"Maps\"]"
    "/XCUIElementTypeWindow[1]/XCUIElementTypeOther[1]/XCUIElementTypeOther[2]"
    "/XCUIElementTypeTable[1]/XCUIElementTypeCell[@name=\"SearchCell\"]"
    "/XCUIElementTypeStaticText[@label=\"Enderby Coffee Shop\"]"
)
SYNTHETIC_UUID = "12345678-1234-4321-8765-1234567890AB"
SYNTHETIC_IMEI = "352099001761481"
WIN_SECRET_PATH = r"C:\Dev\PrivateCase\secret.txt"
MAC_SECRET_PATH = "/Users/examiner/Documents/case.sqlite"
OPT_SECRET_PATH = "/opt/homebrew/secret/bin"
VOL_SECRET_PATH = "/Volumes/CaseDrive/img.dd"
HOSTILE_FORMULA = "=CMD|' /C calc'!A0"
HOSTILE_PLUS = "+1+1"
HOSTILE_XSS = "<script>alert(1)</script>"
UNICODE_TEXT = "Café 日本語 🧪"
LEADING_ZERO_ID = "0012345"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _xlsx_sheet_names_and_xml(xlsx_bytes: bytes) -> tuple[list[str], str]:
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
        wb_xml = ET.fromstring(zf.read("xl/workbook.xml"))
        sheet_names = [
            el.attrib.get("name", "")
            for el in wb_xml.iter()
            if el.tag.endswith("}sheet") or el.tag == "sheet"
        ]
        xml_chunks = [
            zf.read(name).decode("utf-8", errors="ignore")
            for name in sorted(zf.namelist())
            if name.startswith("xl/") and name.endswith(".xml")
        ]
    return sheet_names, "\n".join(xml_chunks)


class TestBastionExportParityAndRedaction(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-bastion-export-")
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name).resolve()
        self._orig_data = wb.DATA
        self._orig_offline = os.environ.get("PUMA_MAP_OFFLINE")
        wb.DATA = self.data_dir
        os.environ["PUMA_MAP_OFFLINE"] = "1"
        journal_store._reset_schema_cache()
        wb.setup()
        self.addCleanup(self._restore_env)

        self.dev = farm_service.register_device({
            "friendly_name": "Bastion Phone A",
            "environment_kind": "physical",
            "serial": "192.168.1.50:5555",
            "manufacturer": "Apple",
            "model": "iPhone 15",
            "android_version": "18.2",
            "locale": "en-GB",
        })
        farm_service.update_device_profile(self.dev["id"], {
            "platform": "ios",
            "hardware_serial": "R58M99999HW",
            "phone_number": "+447700900111",
            "phone_number_2": "+447700900222",
            "imei": SYNTHETIC_IMEI,
            "imei_2": "352099001761499",
            "primary_account_type": "apple",
            "primary_account_email": "private.examiner@example.test",
            "primary_account_display_name": "Lab Examiner",
        })
        self.srun_id = "srun-bastion-001"
        self.failed_entry = journal_store.record_automated_action(
            device_id=self.dev["id"],
            device_label="Bastion Phone A",
            scenario_id="scn-bastion",
            scenario_name="Bastion Parity Scenario",
            scenario_run_id=self.srun_id,
            node_id="node-search",
            attempt_index=1,
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            action_id="search_place",
            action_label=f"Search {UNICODE_TEXT}",
            intended_activity=f"Search place {LEADING_ZERO_ID} via {LONG_XPATH}",
            parameters={
                "search_string": "Enderby",
                "case_ref": LEADING_ZERO_ID,
                "xpath": LONG_XPATH,
                "local_path": WIN_SECRET_PATH,
                "mac_path": MAC_SECRET_PATH,
                "opt_path": OPT_SECRET_PATH,
                "vol_path": VOL_SECRET_PATH,
                "lan_ip": "192.168.1.50",
                "alt_lan_ip": "10.20.30.40",
                "link_local": "169.254.12.34",
                "loopback": "127.0.0.1",
                "device_uuid": SYNTHETIC_UUID,
                "imei_sample": SYNTHETIC_IMEI,
                "safe_url": "https://example.test/Users/public",
                "rel_file": "evidence/ev-001.png",
                "formula_probe": HOSTILE_FORMULA,
                "plus_probe": HOSTILE_PLUS,
                "xss_probe": HOSTILE_XSS,
                "simulated_location": True,
                "residual_location_state_possible": True,
            },
            started_at="2026-12-20T10:00:00.000Z",
            finished_at="2026-12-20T10:00:02.000Z",
            state="failed",
            execution_outcome="failed",
            error=(
                f"NoSuchElementException: SearchCell {WIN_SECRET_PATH} {MAC_SECRET_PATH} "
                f"{HOSTILE_XSS} {HOSTILE_FORMULA} {HOSTILE_PLUS} 192.168.1.50 {SYNTHETIC_UUID} "
                f"imei={SYNTHETIC_IMEI} phone_number=+447700900111 hardware_serial=R58M99999HW "
                f"{UNICODE_TEXT} id={LEADING_ZERO_ID}"
            ),
            source_key="bastion-failed-1",
        )
        self.manual_sub = journal_store.record_intervention_event(
            scenario_run_id=self.srun_id,
            node_id="node-search",
            intervention_id="int-sub-001",
            intervention_kind="manual_substitution",
            device_id=self.dev["id"],
            device_label="Bastion Phone A",
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            action_id="search_place",
            action_label="Search place",
            recovery_of_node_id="node-search",
            related_entry_id=self.failed_entry["id"],
            operator=f"Examiner {UNICODE_TEXT}",
            note=f"Manual substitute {HOSTILE_XSS} {HOSTILE_FORMULA} {LEADING_ZERO_ID} {LONG_XPATH}",
            outcome="observed",
            execution_policy="best_effort",
            source_key="bastion-sub-1",
        )
        self.assisted = journal_store.record_intervention_event(
            scenario_run_id=self.srun_id,
            node_id="node-assist",
            intervention_id="int-ast-001",
            intervention_kind="assisted_recovery",
            device_id=self.dev["id"],
            device_label="Bastion Phone A",
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            action_id="get_directions",
            action_label="Get directions",
            recovery_of_node_id="node-search",
            related_entry_id=self.failed_entry["id"],
            operator="Examiner Assist",
            note="Assisted execute step",
            execution_policy="best_effort",
            source_key="bastion-ast-1",
        )
        self.best_effort_skip = journal_store.record_intervention_event(
            scenario_run_id=self.srun_id,
            node_id="node-optional",
            intervention_id="int-be-001",
            intervention_kind="best_effort_skipped",
            device_id=self.dev["id"],
            device_label="Bastion Phone A",
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            action_id="save_pin",
            action_label="Save pin",
            recovery_of_node_id="node-optional",
            related_entry_id=self.failed_entry["id"],
            operator="system",
            note="Optional step skipped under best_effort policy",
            execution_policy="best_effort",
            source_key="bastion-be-1",
        )
        self.dep_skip = journal_store.record_intervention_event(
            scenario_run_id=self.srun_id,
            node_id="node-dependent",
            intervention_id="int-dep-001",
            intervention_kind="dependency_skipped",
            device_id=self.dev["id"],
            device_label="Bastion Phone A",
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            action_id="start_route",
            action_label="Start route",
            recovery_of_node_id="node-optional",
            skipped_by_node_id="node-optional",
            related_entry_id=self.best_effort_skip["id"],
            operator="system",
            note="Dependency skipped after best-effort failure",
            execution_policy="best_effort",
            source_key="bastion-dep-1",
        )
        self.repeated = journal_store.record_automated_action(
            device_id=self.dev["id"],
            device_label="Bastion Phone A",
            scenario_id="scn-bastion",
            scenario_name="Bastion Parity Scenario",
            scenario_run_id=self.srun_id,
            node_id="node-repeat",
            attempt_index=2,
            app_id="ios_apple_maps",
            app_name="Apple Maps",
            action_id="verify_pin",
            action_label="Verify pin (attempt 2)",
            intended_activity=f"Repeated step {LEADING_ZERO_ID}",
            parameters={"case_ref": LEADING_ZERO_ID},
            started_at="2026-12-20T10:01:00.000Z",
            finished_at="2026-12-20T10:01:01.000Z",
            state="returned",
            execution_outcome="returned",
            source_key="bastion-repeat-2",
        )
        self.planned_checkpoint = journal_store.add_manual_entry(
            {
                "device_id": self.dev["id"],
                "device_label": "Bastion Phone A",
                "scenario_id": "scn-bastion",
                "scenario_name": "Bastion Parity Scenario",
                "scenario_run_id": self.srun_id,
                "node_id": "node-cp",
                "app_id": "manual",
                "app_name": "Manual Checkpoint",
                "action_id": "manual_checkpoint",
                "activity": "Confirm destination card visible",
                "parameters": {"kind": "manual_checkpoint", "checkpoint_id": LEADING_ZERO_ID},
                "started_at": "2026-12-20T10:02:00.000Z",
                "practitioner_note": "Planned manual checkpoint verified",
            },
            source_key="bastion-cp-1",
        )
        self.all_entries = [
            self.failed_entry,
            self.manual_sub,
            self.assisted,
            self.best_effort_skip,
            self.dep_skip,
            self.repeated,
            self.planned_checkpoint,
        ]

    def _restore_env(self) -> None:
        wb.DATA = self._orig_data
        if self._orig_offline is None:
            os.environ.pop("PUMA_MAP_OFFLINE", None)
        else:
            os.environ["PUMA_MAP_OFFLINE"] = self._orig_offline
        journal_store._reset_schema_cache()

    def test_journal_best_effort_skipped_and_execution_policy_roundtrip(self) -> None:
        self.assertIn("best_effort_skipped", journal_store.VALID_INTERVENTION_KINDS)
        self.assertEqual(self.best_effort_skip["entry_kind"], "lifecycle_event")
        self.assertEqual(self.best_effort_skip["origin_class"], "system_audit")
        self.assertEqual(self.best_effort_skip["truth_domain"], "observed")
        self.assertEqual(self.best_effort_skip["run_outcome"], "skipped")
        self.assertEqual(self.best_effort_skip["skip_reason"], "best_effort_skipped")
        self.assertFalse(self.best_effort_skip["operator_reported"])
        self.assertFalse(self.best_effort_skip["independently_verified"])
        self.assertEqual(self.best_effort_skip["execution_policy"], "best_effort")
        self.assertEqual(
            self.best_effort_skip["provenance_dimensions"]["execution_method"],
            "not_executed",
        )
        self.assertIn("Best-effort skipped", self.best_effort_skip["intended_activity"])
        self.assertEqual(self.planned_checkpoint["manual_mode"], "planned_manual_checkpoint")
        self.assertEqual(self.manual_sub["manual_mode"], "unplanned_manual_intervention")

    def test_full_export_parity_referential_integrity_and_redaction(self) -> None:
        with mock.patch.object(
            farm_service,
            "reap_stale_leases",
            side_effect=AssertionError("read-only export must not call reap_stale_leases()"),
        ):
            pkg_name, pkg_mime, pkg_bytes = export.export_journal_bundle(
                scope="all_phones",
                formats=["package"],
                tz_name="Europe/London",
            )
        self.assertEqual(pkg_mime, "application/zip")
        self.assertTrue(pkg_name.endswith(".zip"))

        with zipfile.ZipFile(io.BytesIO(pkg_bytes), "r") as zf:
            names = set(zf.namelist())
            for expected in (
                "journal.csv",
                "interventions.csv",
                "journal.jsonl",
                "manifest.json",
                "gtd-dossier.html",
                "gtd-provenance.jsonld",
                "OPEN-FIRST.html",
                "journal.xlsx",
                "phone-profiles.json",
                "SHA256SUMS.txt",
            ):
                self.assertIn(expected, names, f"Missing {expected} in ZIP package")

            # Verify every SHA256SUMS entry matches archive contents.
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").strip().splitlines():
                digest, rel_name = line.split(None, 1)
                self.assertEqual(_sha256(zf.read(rel_name.strip())), digest, msg=rel_name)

            csv_text = zf.read("journal.csv").decode("utf-8-sig")
            int_csv_text = zf.read("interventions.csv").decode("utf-8-sig")
            jsonl_rows = [json.loads(ln) for ln in zf.read("journal.jsonl").decode("utf-8").splitlines() if ln.strip()]
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            jsonld = json.loads(zf.read("gtd-provenance.jsonld").decode("utf-8"))
            dossier_html = zf.read("gtd-dossier.html").decode("utf-8")
            open_first_html = zf.read("OPEN-FIRST.html").decode("utf-8")
            phone_profiles_json = zf.read("phone-profiles.json").decode("utf-8")
            xlsx_bytes = zf.read("journal.xlsx")

        # 1. Cross-format entry ID set parity
        expected_ids = {e["id"] for e in self.all_entries}
        csv_rows = list(csv.DictReader(io.StringIO(csv_text)))
        csv_by_id = {r["Entry ID"]: r for r in csv_rows}
        jsonl_by_id = {r["id"]: r for r in jsonl_rows}
        manifest_by_id = {r["id"]: r for r in manifest["entries"]}
        self.assertEqual(set(csv_by_id), expected_ids)
        self.assertEqual(set(jsonl_by_id), expected_ids)
        self.assertEqual(set(manifest_by_id), expected_ids)

        # Leading-zero ID, Unicode, and formula/XSS neutrality in CSV
        self.assertEqual(
            list(csv_rows[0].keys())[-5:],
            ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"],
        )
        self.assertIn(LEADING_ZERO_ID, csv_by_id[self.failed_entry["id"]]["Action / Intended Activity"])
        self.assertIn(UNICODE_TEXT, csv_by_id[self.manual_sub["id"]]["Intervention Operator"])
        self.assertNotIn(f",{HOSTILE_FORMULA}", csv_text)
        self.assertNotIn(f",{HOSTILE_PLUS}", csv_text)
        self.assertIn("best_effort", csv_by_id[self.best_effort_skip["id"]]["Execution Policy"])
        self.assertEqual(csv_by_id[self.best_effort_skip["id"]]["Operator Reported"], "No")
        self.assertEqual(csv_by_id[self.best_effort_skip["id"]]["Independently Verified"], "No")
        self.assertEqual(csv_by_id[self.best_effort_skip["id"]]["Skip Reason"], "best_effort_skipped")
        self.assertEqual(csv_by_id[self.best_effort_skip["id"]]["Related Entry ID"], self.failed_entry["id"])
        self.assertEqual(csv_by_id[self.planned_checkpoint["id"]]["Manual Mode"], "Planned manual checkpoint")
        self.assertEqual(csv_by_id[self.manual_sub["id"]]["Manual Mode"], "Unplanned manual intervention")

        # Companion interventions.csv
        int_csv_rows = list(csv.DictReader(io.StringIO(int_csv_text)))
        int_csv_ids = {r["Entry ID"] for r in int_csv_rows}
        self.assertEqual(
            int_csv_ids,
            {self.manual_sub["id"], self.assisted["id"], self.best_effort_skip["id"], self.dep_skip["id"]},
        )

        # Manifest parity & notes
        self.assertEqual(manifest["intervention_count"], 4)
        self.assertEqual(manifest["execution_policy"], "best_effort")
        self.assertIn("leading zeros", manifest["csv_import_note"].lower())

        # 2. JSON-LD dataset counts, 11 intervention fields, prov:wasInformedBy integrity
        graph = jsonld["@graph"]
        nodes_by_id = {n["@id"]: n for n in graph if "@id" in n}
        dataset_node = next(n for n in graph if n.get("@type") == "dcat:Dataset")
        self.assertEqual(dataset_node["puma:interventionCount"], 4)
        self.assertEqual(dataset_node["puma:includedCount"], len(self.all_entries))
        self.assertEqual(dataset_node["puma:excludedCount"], 0)
        self.assertEqual(dataset_node["puma:totalMatchingDataset"], len(self.all_entries))
        self.assertEqual(dataset_node["puma:executionPolicy"], "best_effort")
        self.assertNotIn("&mdash;", dataset_node["dcat:title"])

        action_by_entry = {
            n["puma:entryId"]: n
            for n in graph
            if isinstance(n.get("@type"), list) and "case-investigation:InvestigativeAction" in n["@type"]
        }
        self.assertEqual(set(action_by_entry), expected_ids)
        for iv_entry in (self.manual_sub, self.assisted, self.best_effort_skip, self.dep_skip):
            node = action_by_entry[iv_entry["id"]]
            for prop in ELEVEN_JSONLD_INTERVENTION_PROPS:
                self.assertIn(prop, node, f"Missing {prop} on {iv_entry['id']}")
            self.assertEqual(node["puma:executionPolicy"], "best_effort")
            informed_ref = node["prov:wasInformedBy"]["@id"]
            self.assertIn(informed_ref, nodes_by_id, f"Dangling prov:wasInformedBy {informed_ref}")

        be_node = action_by_entry[self.best_effort_skip["id"]]
        self.assertEqual(be_node["puma:executionMethod"], "not_executed")
        self.assertNotIn("uco-action:performer", be_node)
        self.assertIs(be_node["puma:operatorReported"], False)
        self.assertIs(be_node["puma:independentlyVerified"], False)
        self.assertEqual(be_node["puma:skipReason"], "best_effort_skipped")
        self.assertEqual(action_by_entry[self.planned_checkpoint["id"]]["puma:manualMode"], "planned_manual_checkpoint")
        self.assertEqual(action_by_entry[self.manual_sub["id"]]["puma:manualMode"], "unplanned_manual_intervention")

        # 3. HTML dossier & OPEN-FIRST.html offline Mac-friendly checks
        for label, doc in (("gtd-dossier.html", dossier_html), ("OPEN-FIRST.html", open_first_html)):
            self.assertNotIn("<script", doc.lower(), label)
            self.assertNotIn("&mdash;", doc.split("</head>")[0], label)
            self.assertNotRegex(doc, r'(?i)(?:src|href)\s*=\s*["\']https?://')
            self.assertIn("@page", doc, label)
            self.assertIn("A4", doc, label)
            self.assertIn(".no-print", doc, label)
            self.assertIn("Print / Save as PDF", doc, label)
            self.assertIn("Simulated location (not physical travel)", doc, label)
            self.assertIn("interactive intervention provenance", doc.lower(), label)
            self.assertIn("Planned manual checkpoint", doc, label)
            self.assertIn("Unplanned manual intervention", doc, label)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", doc, label)
        self.assertIn("Residual location state warning", dossier_html)
        self.assertIn("Residual Location State Warning", open_first_html)

        # 4. Sensitive value redaction across ALL exports (preserving loopback and safe URLs/paths)
        combined_exports = "\n".join([
            csv_text,
            int_csv_text,
            json.dumps(jsonl_rows, ensure_ascii=False),
            json.dumps(manifest, ensure_ascii=False),
            json.dumps(jsonld, ensure_ascii=False),
            dossier_html,
            open_first_html,
            phone_profiles_json,
        ])
        for secret in (
            WIN_SECRET_PATH,
            MAC_SECRET_PATH,
            OPT_SECRET_PATH,
            VOL_SECRET_PATH,
            "192.168.1.50",
            "10.20.30.40",
            "169.254.12.34",
            SYNTHETIC_UUID,
            SYNTHETIC_IMEI,
            "352099001761499",
            "+447700900111",
            "+447700900222",
            "R58M99999HW",
            "private.examiner@example.test",
        ):
            self.assertNotIn(secret, combined_exports, f"Sensitive value leaked: {secret}")
        # Harmless loopback, URLs, and relative filenames remain intact.
        self.assertIn("127.0.0.1", json.dumps(jsonl_rows))
        self.assertIn("https://example.test/Users/public", json.dumps(jsonl_rows))
        self.assertIn("evidence/ev-001.png", json.dumps(jsonl_rows))

        # 5. XLSX checks (leading zeros preserved as text, formula neutrality, Interventions sheet)
        book = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        self.assertIn("Interventions", book.sheetnames)
        ws_ja = book["Journal Activities"]
        ja_hdrs = [ws_ja.cell(4, c).value for c in range(1, ws_ja.max_column + 1)]
        self.assertEqual(ja_hdrs[-5:], ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"])
        self.assertIn("Related Entry ID", ja_hdrs)
        self.assertIn("Execution Policy", ja_hdrs)
        self.assertIn("Manual Mode", ja_hdrs)
        ws_pp = book["Phone Profiles"]
        pp_text = " ".join(str(v) for row in ws_pp.iter_rows(values_only=True) for v in row if v is not None)
        for pp_secret in ("R58M99999HW", "+447700900111", SYNTHETIC_IMEI, "private.examiner@example.test", "192.168.1.50"):
            self.assertNotIn(pp_secret, pp_text)
        ws_ov = book["Overview"]
        ov_map = {ws_ov.cell(r, 1).value: ws_ov.cell(r, 2).value for r in range(5, ws_ov.max_row + 1)}
        self.assertEqual(ov_map["Intervention entries"], 4)
        self.assertEqual(ov_map["Execution policy"], "best_effort")
        self.assertIn("leading zeros", str(ov_map["Spreadsheet import note"]).lower())

        # Verify leading-zero ID cell is preserved as text string (not int) in xlsxwriter output.
        self.assertIn(LEADING_ZERO_ID, _xlsx_sheet_names_and_xml(xlsx_bytes)[1])
        self.assertNotIn("R58M99999HW", _xlsx_sheet_names_and_xml(xlsx_bytes)[1])

        # Also test Journal XLSX with openpyxl completely blocked (xlsxwriter-only environment).
        with mock.patch.dict(sys.modules, {"openpyxl": None}):
            _fn, _mime, fallback_xlsx = export.export_journal_bundle(scope="all_phones", formats=["xlsx"])
        fb_sheets, fb_xml = _xlsx_sheet_names_and_xml(fallback_xlsx)
        self.assertIn("Interventions", fb_sheets)
        self.assertIn("int-be-001", fb_xml)
        self.assertIn(LEADING_ZERO_ID, fb_xml)
        self.assertNotIn("R58M99999HW", fb_xml)

    def test_scenario_run_bundle_supports_html_dossier_and_jsonld(self) -> None:
        from puma_canvas.engine import intervention as intv

        scn = {
            "id": "scn-bastion",
            "name": "Bastion Bundle Scenario",
            "revision": 1,
            "seed": "bastion-seed",
            "nodes": [
                {
                    "id": "node-optional",
                    "type": "action",
                    "device_id": self.dev["id"],
                    "app_id": "ios_apple_maps",
                    "action_id": "save_pin",
                    "inputs": {},
                }
            ],
            "edges": [],
        }
        ts = "2026-12-20T10:00:00.000Z"
        with wb.transaction() as db:
            intv.ensure_schema(db)
            db.execute(
                """INSERT OR IGNORE INTO scenarios(id, name, revision, seed, body, updated_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (scn["id"], scn["name"], 1, scn["seed"], json.dumps(scn), ts, ts),
            )
            db.execute(
                """INSERT OR IGNORE INTO scenario_revisions(scenario_id, revision, name, body, saved_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (scn["id"], 1, scn["name"], json.dumps(scn), ts),
            )
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'completed', ?, '2026-12-20T10:03:00.000Z', 'Completed', '{}', ?)""",
                (
                    self.srun_id,
                    scn["id"],
                    ts,
                    json.dumps({"execution_policy": "best_effort"}),
                ),
            )
            db.execute(
                """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                   VALUES (?, 'node-optional', ?, 1, 'skipped')""",
                (self.srun_id, self.dev["id"]),
            )
            db.execute(
                """INSERT INTO scenario_run_interventions
                   (intervention_id, scenario_run_id, node_id, device_id, status, decision, failure_category,
                    headline, operator, note, created_at, resolved_at)
                   VALUES ('int-be-001', ?, 'node-optional', ?, 'resolved', 'best_effort_skipped',
                           'missing_element', 'Optional step skipped', 'system',
                           'Skipped under best_effort policy', ?, ?)""",
                (self.srun_id, self.dev["id"], ts, ts),
            )
        with mock.patch.dict(sys.modules, {"openpyxl": None}):
            _hf, hmime, html_bytes = export.make_scenario_run_export_bundle(self.srun_id, ["html_dossier"])
            _lf, lmime, ld_bytes = export.make_scenario_run_export_bundle(self.srun_id, ["jsonld"])
            _zf, zmime, zip_bytes = export.make_scenario_run_export_bundle(
                self.srun_id, ["package", "html_dossier", "jsonld"]
            )
        self.assertIn("text/html", hmime)
        self.assertIn("ld+json", lmime)
        self.assertEqual(zmime, "application/zip")
        self.assertIn("int-be-001", html_bytes.decode("utf-8"))
        ld_obj = json.loads(ld_bytes.decode("utf-8"))
        ds = next(n for n in ld_obj["@graph"] if n.get("@type") == "dcat:Dataset")
        self.assertEqual(ds["puma:executionPolicy"], "best_effort")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            members = set(zf.namelist())
            self.assertTrue({"gtd-dossier.html", "gtd-provenance.jsonld", "interventions.csv", "execution-report.xlsx"}.issubset(members))
            fb_sheets, fb_xml = _xlsx_sheet_names_and_xml(zf.read("execution-report.xlsx"))
            self.assertIn("Interventions", fb_sheets)
            self.assertIn("Execution policy", fb_xml)
            self.assertIn("Related entry ID", fb_xml)

    def test_ensure_schema_memoisation_expected_outcomes_batch_and_ledger_warning(self) -> None:
        # Memoisation skips repeated executescript after first pass.
        db_path = self.data_dir / "workbench.sqlite3"
        conn = sqlite3.connect(db_path)
        self.addCleanup(conn.close)
        class _ConnSpy:
            def __init__(self, inner: sqlite3.Connection) -> None:
                self._inner = inner
                self.executescript_calls = 0

            def executescript(self, sql: str):
                self.executescript_calls += 1
                return self._inner.executescript(sql)

            def __getattr__(self, name: str):
                return getattr(self._inner, name)

        spy = _ConnSpy(conn)
        journal_store._reset_schema_cache()
        journal_store.ensure_schema(spy)
        self.assertEqual(spy.executescript_calls, 1)
        journal_store.ensure_schema(spy)
        self.assertEqual(spy.executescript_calls, 1)
        # Dropping a required table invalidates the cache safely.
        conn.execute("DROP TABLE run_expected_outcomes")
        conn.commit()
        journal_store.ensure_schema(spy)
        self.assertEqual(spy.executescript_calls, 2)
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='run_expected_outcomes'"
        ).fetchone()
        self.assertIsNotNone(exists)

        # Batch expected outcomes fetch
        journal_store.attach_expected_outcomes("r-eo-1", manifest_sha256="a" * 64)
        journal_store.attach_expected_outcomes("r-eo-2", manifest_sha256="b" * 64)
        batch = journal_store.get_expected_outcomes_batch(["r-eo-1", "r-eo-2", "r-missing"])
        self.assertEqual(set(batch), {"r-eo-1", "r-eo-2"})
        self.assertEqual(batch["r-eo-1"]["expected_outcomes_manifest_sha256"], "a" * 64)
        self.assertEqual(batch["r-eo-2"]["expected_outcomes_manifest_sha256"], "b" * 64)

        # Ledger append failure logs a warning instead of swallowing silently.
        with (
            mock.patch.object(journal_store, "AppendOnlyLedger", side_effect=RuntimeError("disk full")),
            self.assertLogs(journal_store.__name__, level="WARNING") as cm,
        ):
            out = journal_store._append_ledger_event("automated_action", {"id": "je-1"})
        self.assertEqual(out, "")
        self.assertTrue(any("SHA-256 ledger" in msg for msg in cm.output))


if __name__ == "__main__":
    unittest.main()
