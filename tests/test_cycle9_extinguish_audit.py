"""Cycle 9 extinguish audit: verify blueprint policy preservation, catalogue coercion,
journal sync/dedup, UI source invariants, and multi-phone journal exports."""

from __future__ import annotations

import atexit
import csv
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import zipfile

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parent.parent
UI_DIR = REPO_ROOT / "ui"
MODULES_DIR = UI_DIR / "modules"
BLUEPRINTS_DIR = REPO_ROOT / "blueprints"

_MODULE_TMP = tempfile.TemporaryDirectory(prefix="puma-cycle9-init-")
atexit.register(_MODULE_TMP.cleanup)
os.environ.setdefault("PUMA_WORKBENCH_DATA", _MODULE_TMP.name)

import action_catalog  # noqa: E402
import export  # noqa: E402
import journal_store  # noqa: E402
import migrations  # noqa: E402
import scenario_engine  # noqa: E402
import session_recorder  # noqa: E402
import workbench as wb  # noqa: E402
from puma_canvas.engine.blueprint_compiler import expand_scenario_blueprints  # noqa: E402


def _isolate_data(test_case: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-cycle9-test-")
    test_case.addCleanup(tmp.cleanup)
    data_dir = Path(tmp.name)
    patcher = mock.patch.object(wb, "DATA", data_dir)
    patcher.start()
    test_case.addCleanup(patcher.stop)
    wb.setup()
    return data_dir


def _blueprint_snapshot(step_overrides: dict | None = None) -> dict:
    step = {
        "id": "s1",
        "kind": "action",
        "role_id": "phone_a",
        "app_id": "google_chrome",
        "action_id": "visit_url_new_tab",
        "label": "Open target URL",
        "inputs": {"url_string": "https://example.org"},
        "on_failure": "continue",
        "timing": {"timeout_s": 150, "delay_before_ms": 250},
        "ground_truth": {"capture_screenshot": False, "record_gtl": False},
    }
    if step_overrides:
        step.update(step_overrides)
    return {
        "id": "bp-c9-policy",
        "name": "Cycle 9 Policy Blueprint",
        "version": "1.0",
        "revision": 1,
        "roles": [{"id": "phone_a", "label": "Phone A"}],
        "steps": [step],
        "edges": [],
        "exposed_params": [],
    }


def _blueprint_scenario(dev_id: str, *, node_overrides: list[str] | None = None, node_on_failure: str = "stop") -> dict:
    return {
        "id": "scn-c9-policy",
        "name": "Cycle 9 Policy Preservation",
        "revision": 1,
        "seed": 1,
        "defaults": {
            "timeout_s": 60,
            "delay_before_ms": 0,
            "max_attempts": 1,
            "backoff_ms": 0,
            "on_failure": "stop",
            "capture_screenshot": False,
            "record_gtl": False,
        },
        "nodes": [
            {
                "id": "bp-1",
                "kind": "blueprint",
                "app_id": "blueprint",
                "action_id": "bp-c9-policy",
                "label": "Cycle 9 Policy Blueprint",
                "device_id": dev_id,
                "overrides": list(node_overrides or []),
                "on_failure": node_on_failure,
                "timing": {"timeout_s": 90, "delay_before_ms": 500},
                "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                "blueprint": {
                    "blueprint_id": "bp-c9-policy",
                    "version": "1.0",
                    "revision": 1,
                    "role_bindings": {"phone_a": dev_id},
                    "param_values": {},
                    "pinned_snapshot": _blueprint_snapshot(),
                },
            }
        ],
        "edges": [],
    }


class Cycle9ExtinguishAuditTests(unittest.TestCase):
    def test_blueprint_compiler_preserves_step_on_failure_and_policies(self) -> None:
        _isolate_data(self)
        dev_id = "1" * 64
        device_map = {
            dev_id: {"id": dev_id, "serial": "SER-C9-1", "alias": "Moto C9", "details": {"platform": "android"}}
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (dev_id, "SER-C9-1", "Moto C9", "2026-12-20T00:00:00+00:00", json.dumps({"platform": "android"})),
            )

        # Case 1: Blueprint step policies preserved over scenario default ("stop")
        scn = _blueprint_scenario(dev_id)
        expanded = expand_scenario_blueprints(scn)
        step_node = next(n for n in expanded["nodes"] if n["id"] == "bp-1__s1")
        for key in ("on_failure", "timeout_s", "delay_before_ms", "capture_screenshot", "record_gtl"):
            self.assertIn(key, step_node["overrides"], f"Expected {key!r} in expanded step overrides")

        resolved = scenario_engine.resolve_node_configuration(step_node, expanded, device_map)
        pol = resolved["policies"]
        self.assertEqual(pol["on_failure"], "continue")
        self.assertEqual(pol["timeout_s"], 150)
        self.assertEqual(pol["delay_before_ms"], 250)
        self.assertIs(pol["capture_screenshot"], False)
        self.assertIs(pol["record_gtl"], False)

        # Case 2: Parent blueprint node explicit override wins over step value
        scn_parent_ovr = _blueprint_scenario(
            dev_id,
            node_overrides=["on_failure"],
            node_on_failure="skip_dependents",
        )
        expanded_ovr = expand_scenario_blueprints(scn_parent_ovr)
        step_node_ovr = next(n for n in expanded_ovr["nodes"] if n["id"] == "bp-1__s1")
        self.assertIn("on_failure", step_node_ovr["overrides"])
        self.assertEqual(step_node_ovr["on_failure"], "skip_dependents")
        resolved_ovr = scenario_engine.resolve_node_configuration(step_node_ovr, expanded_ovr, device_map)
        self.assertEqual(resolved_ovr["policies"]["on_failure"], "skip_dependents")
        # Non-overridden sibling step policies remain preserved
        self.assertEqual(resolved_ovr["policies"]["timeout_s"], 150)
        self.assertIs(resolved_ovr["policies"]["capture_screenshot"], False)
        self.assertIs(resolved_ovr["policies"]["record_gtl"], False)

        # Case 3: Normalized blueprint defaults must NOT shadow scenario defaults
        scn_def = _blueprint_scenario(dev_id)
        scn_def["defaults"]["on_failure"] = "continue"
        scn_def["defaults"]["timeout_s"] = 300
        scn_def["defaults"]["capture_screenshot"] = False
        st_def = scn_def["nodes"][0]["blueprint"]["pinned_snapshot"]["steps"][0]
        st_def["on_failure"] = "stop"
        st_def["timing"] = {"timeout_s": 120, "delay_before_ms": 0}
        st_def["ground_truth"] = {"capture_screenshot": True, "record_gtl": True}
        expanded_def = expand_scenario_blueprints(scn_def)
        sn_def = next(n for n in expanded_def["nodes"] if n["id"] == "bp-1__s1")
        for key in ("on_failure", "timeout_s", "delay_before_ms", "capture_screenshot", "record_gtl"):
            self.assertNotIn(key, sn_def["overrides"])
        res_def = scenario_engine.resolve_node_configuration(sn_def, expanded_def, device_map)
        self.assertEqual(res_def["policies"]["on_failure"], "continue")
        self.assertEqual(res_def["policies"]["timeout_s"], 300)
        self.assertIs(res_def["policies"]["capture_screenshot"], False)

    def test_all_blueprint_yamls_lowercase_booleans(self) -> None:
        yaml_files = sorted(BLUEPRINTS_DIR.glob("*.yaml"))
        self.assertTrue(yaml_files, "Expected at least one blueprint YAML file")
        for path in yaml_files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(file=path.name):
                self.assertIsNone(
                    re.search(r'\b(True|False)\b', text),
                    f"{path.name} contains capitalised boolean literal True/False",
                )

    def test_boolean_and_json_coercion_errors(self) -> None:
        bool_field = {"name": "flag", "kind": "boolean"}
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "True"), True)
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "False"), False)
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "true"), True)
        self.assertIs(action_catalog.blueprint_parameter_literal(bool_field, "false"), False)
        with self.assertRaises(ValueError) as bool_ctx:
            action_catalog.blueprint_parameter_literal(bool_field, "maybe")
        self.assertEqual(str(bool_ctx.exception), "Enter true or false.")

        json_field = {"name": "payload", "kind": "json"}
        self.assertEqual(action_catalog.blueprint_parameter_literal(json_field, '{"a": 1}'), {"a": 1})
        with self.assertRaises(ValueError) as json_ctx:
            action_catalog.blueprint_parameter_literal(json_field, "{bad json")
        self.assertEqual(str(json_ctx.exception), "Enter a valid json.")
        self.assertNotIn("Expecting value", str(json_ctx.exception))

    def test_journal_granular_blueprint_sync_and_dedup(self) -> None:
        _isolate_data(self)
        dev_id = "2" * 64
        bp_snap = {
            "id": "bp-c9-sync",
            "name": "Sync BP",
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
                    "inputs": {"conversation": "Tony Stark", "message": "Hello C9"},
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
            "id": "scn-c9-sync",
            "name": "BP Sync Test",
            "revision": 1,
            "seed": 1,
            "nodes": [
                {
                    "id": "bp-1",
                    "kind": "blueprint",
                    "app_id": "blueprint",
                    "action_id": "bp-c9-sync",
                    "label": "Sync BP",
                    "device_id": dev_id,
                    "blueprint": {
                        "blueprint_id": "bp-c9-sync",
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
            session_recorder.ensure_schema(db)
            journal_store.ensure_schema(db)
            db.execute(
                "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (dev_id, "SER-C9-S", "Moto Sync", "2026-12-20T00:00:00+00:00", json.dumps({"platform": "android"})),
            )
            # Closed (archived) epoch + active epoch
            db.execute(
                """INSERT INTO device_epochs
                   (id, device_id, epoch_number, label, reason, started_at, ended_at, is_active, os_version, os_build, security_patch, created_by)
                   VALUES (?, ?, 1, 'Archived Epoch', 'Wipe', '2026-12-18T00:00:00+00:00', '2026-12-19T00:00:00+00:00', 0, '13', '', '', 'practitioner')""",
                ("ep-c9-archived", dev_id),
            )
            db.execute(
                """INSERT INTO device_epochs
                   (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, os_build, security_patch, created_by)
                   VALUES (?, ?, 2, 'Active Epoch', 'Fresh setup', '2026-12-19T00:00:00+00:00', 1, '14', '', '', 'practitioner')""",
                ("ep-c9-active", dev_id),
            )
            db.execute(
                "INSERT INTO scenarios (id, name, revision, seed, body, updated_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("scn-c9-sync", "BP Sync Test", 1, 1, json.dumps(scn_body), "2026-12-20T00:00:00+00:00", "2026-12-20T00:00:00+00:00"),
            )
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, ended_at, summary, validation_json, log_text, fitness_json, run_ids_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, '{}', '', '{}', '[]')""",
                ("srun-c9-sync", "scn-c9-sync", 1, "completed", "2026-12-20T00:01:00+00:00", "2026-12-20T00:02:00+00:00", "ok"),
            )
            db.execute(
                """INSERT INTO scenario_node_runs
                   (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, error, run_id, gtl_log, screenshot_path)
                   VALUES (?, ?, ?, 1, 'passed', ?, ?, 'ok', '', '', '', '')""",
                ("srun-c9-sync", "bp-1__s1", dev_id, "2026-12-20T00:01:05+00:00", "2026-12-20T00:01:10+00:00"),
            )
            db.execute(
                """INSERT INTO scenario_node_runs
                   (scenario_run_id, node_id, device_id, attempt, state, started_at, ended_at, outcome, error, run_id, gtl_log, screenshot_path)
                   VALUES (?, ?, ?, 1, 'passed', ?, ?, 'ok', '', '', '', '')""",
                ("srun-c9-sync", "bp-1__s2", dev_id, "2026-12-20T00:01:15+00:00", "2026-12-20T00:01:20+00:00"),
            )
            db.execute(
                """INSERT INTO canvas_recording_sessions
                   (id, name, status, started_at, stopped_at, created_at, updated_at)
                   VALUES (?, ?, 'stopped', ?, ?, ?, ?)""",
                ("sess-c9-sync", "Sync Session", "2026-12-20T00:01:00+00:00", "2026-12-20T00:02:00+00:00", "2026-12-20T00:01:00+00:00", "2026-12-20T00:02:00+00:00"),
            )
            db.execute(
                """INSERT INTO canvas_recording_activities
                   (id, session_id, seq, occurred_at, recorded_at, device_label, device_id, application, app_id,
                    activity, details, source, intended_activity, attempted, outcome, execution_outcome,
                    scenario_run_id, node_id, details_json)
                   VALUES (?, ?, 1, ?, ?, 'Moto Sync', ?, 'Snapchat', 'snapchat',
                           'Send intro ping', 'Attempted duplicate', 'system', 'Send intro ping', 1, 'attempted', 'ok',
                           'srun-c9-sync', 'bp-1__s1', ?)""",
                (
                    "act-c9-dup",
                    "sess-c9-sync",
                    "2026-12-20T00:01:04+00:00",
                    "2026-12-20T00:01:04+00:00",
                    dev_id,
                    json.dumps({"class": "attempted_execution"}),
                ),
            )
            journal_store._insert_entry_row(
                db,
                {
                    "entry_kind": "manual_activity",
                    "device_id": dev_id,
                    "device_label": "Moto Sync",
                    "device_epoch_id": "ep-c9-archived",
                    "app_id": "notes",
                    "app_name": "Notes",
                    "action_id": "manual_activity",
                    "action_label": "Archived epoch note",
                    "started_at": "2026-12-18T12:00:00+00:00",
                    "finished_at": "2026-12-18T12:00:05+00:00",
                    "run_outcome": "manual",
                    "source_key": "manual:c9:archived",
                    "_skip_ledger": True,
                },
            )

        journal_store.sync_from_existing_history()

        # Granular blueprint child steps expanded with real app_id, action_id, action_label, parameters
        clean_rows = journal_store.list_entries(
            scenario_run_id="srun-c9-sync",
            include_system_audit=False,
        )["entries"]
        self.assertEqual(len(clean_rows), 2)
        by_nid = {r["node_id"]: r for r in clean_rows}
        self.assertEqual(by_nid["bp-1__s1"]["app_id"], "snapchat")
        self.assertEqual(by_nid["bp-1__s1"]["action_id"], "send_message")
        self.assertEqual(by_nid["bp-1__s1"]["action_label"], "Send intro ping")
        self.assertEqual(by_nid["bp-1__s1"]["parameters"].get("message"), "Hello C9")
        self.assertEqual(by_nid["bp-1__s2"]["app_id"], "google_chrome")
        self.assertEqual(by_nid["bp-1__s2"]["action_id"], "visit_url_new_tab")
        self.assertEqual(by_nid["bp-1__s2"]["action_label"], "Open docs page")
        self.assertEqual(by_nid["bp-1__s2"]["parameters"].get("url_string"), "https://example.org")

        # attempted_execution duplicate is hidden when include_system_audit=False and preserved when True
        audit_rows = journal_store.list_entries(
            scenario_run_id="srun-c9-sync",
            include_system_audit=True,
        )["entries"]
        self.assertEqual(len(audit_rows), 3)
        self.assertTrue(
            any(
                str(r.get("source_key") or "") == "recact:act-c9-dup"
                and (r.get("parameters") or {}).get("class") == "attempted_execution"
                for r in audit_rows
            )
        )

        # include_archived_epochs=False hides closed epochs
        with_archived = journal_store.list_entries(
            device_id=dev_id,
            include_system_audit=False,
            include_archived_epochs=True,
        )["entries"]
        without_archived = journal_store.list_entries(
            device_id=dev_id,
            include_system_audit=False,
            include_archived_epochs=False,
        )["entries"]
        self.assertTrue(any(r["action_label"] == "Archived epoch note" for r in with_archived))
        self.assertFalse(any(r["action_label"] == "Archived epoch note" for r in without_archived))

    def test_ui_source_extinguish_invariants(self) -> None:
        dev_ws = (MODULES_DIR / "device-workspace.js").read_text(encoding="utf-8")
        views_dev = (UI_DIR / "views-devices.js").read_text(encoding="utf-8")
        export_py = (REPO_ROOT / "export.py").read_text(encoding="utf-8")
        for needle in (
            'data-ov-field="custodian"',
            'data-ov-field="location"',
            'name="custodian"',
            'name="location"',
        ):
            self.assertNotIn(needle, dev_ws, f"Found forbidden {needle!r} in device-workspace.js")
            self.assertNotIn(needle, views_dev, f"Found forbidden {needle!r} in views-devices.js")
        self.assertNotIn("Custodian / Bench location", export_py)

        for js_path in sorted(MODULES_DIR.glob("*.js")):
            js_text = js_path.read_text(encoding="utf-8")
            self.assertNotIn(
                "Review here or in Journal",
                js_text,
                f"Found legacy label in {js_path.name}",
            )

        wb_settings = (MODULES_DIR / "workbench-settings.js").read_text(encoding="utf-8")
        help_html = (UI_DIR / "help.html").read_text(encoding="utf-8")
        self.assertNotIn("Connected stack", wb_settings)
        self.assertNotIn("Connected stack", help_html)

        journal_ws = (MODULES_DIR / "journal-workspace.js").read_text(encoding="utf-8")
        self.assertNotIn("if (!jState.inspectorOpen) jState.inspectorOpen = true", journal_ws)

        graph_renderer = (MODULES_DIR / "graph-renderer.js").read_text(encoding="utf-8")
        self.assertIn("expandBlueprintsForProjection", graph_renderer)
        self.assertIn("toggle-proj-bp-expand", graph_renderer)

        node_editor = (MODULES_DIR / "node-editor.js").read_text(encoding="utf-8")
        for needle in ("bp-auto-assign-phones", "bp-swap-phones", "bp-confirm-accounts-btn"):
            self.assertIn(needle, node_editor, f"Missing {needle!r} in node-editor.js")

        row_js = (UI_DIR / "journal" / "row.js").read_text(encoding="utf-8")
        for needle in ("Not run (skipped)", "Attempted · failed", "Ran · awaiting review"):
            self.assertIn(needle, row_js, f"Missing {needle!r} in ui/journal/row.js")

        shell_js = (UI_DIR / "journal" / "shell.js").read_text(encoding="utf-8")
        self.assertIn("ov-set-hide-skipped", shell_js)
        self.assertIn("ov-set-hide-skipped", journal_ws)

    def test_all_journal_export_formats_multi_phone(self) -> None:
        _isolate_data(self)
        d1 = "a" * 64
        d2 = "b" * 64
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            for did, ser, alias in [(d1, "SER-C9-1", "Pixel One"), (d2, "SER-C9-2", "Moto Two")]:
                db.execute(
                    "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                    (
                        did,
                        ser,
                        alias,
                        "2026-12-20T00:00:00+00:00",
                        json.dumps({"platform": "android", "timezone": "Europe/London", "clock_offset_ms": 0}),
                    ),
                )
                migrations.ensure_device_epoch(db, did, os_version="14", started_at="2026-12-20T00:00:00+00:00")
            seed_entries = [
                (d1, "Pixel One", "automated_action", "skipped", "Skipped step", "2026-12-20T01:00:00+00:00"),
                (d1, "Pixel One", "automated_action", "failed", "Failed step", "2026-12-20T01:01:00+00:00"),
                (d2, "Moto Two", "automated_action", "uncertain", "Uncertain step", "2026-12-20T01:02:00+00:00"),
                (d2, "Moto Two", "manual_activity", "manual", "Manual observation", "2026-12-20T01:03:00+00:00"),
            ]
            for idx, (did, dlabel, kind, outcome, label, ts) in enumerate(seed_entries, start=1):
                journal_store._insert_entry_row(
                    db,
                    {
                        "entry_kind": kind,
                        "device_id": did,
                        "device_label": dlabel,
                        "app_id": "snapchat",
                        "app_name": "Snapchat",
                        "action_id": "manual_activity" if kind == "manual_activity" else "send_message",
                        "action_label": label,
                        "intended_activity": label,
                        "started_at": ts,
                        "finished_at": ts,
                        "run_outcome": outcome,
                        "practitioner_outcome": "unreviewed",
                        "source_key": f"c9-export-{idx}",
                        "_skip_ledger": True,
                    },
                )

        # CSV
        csv_name, csv_type, csv_bytes = export.export_journal_bundle(
            scope="phone", device_ids=[d1, d2], formats=["csv"], tz_name="Europe/London"
        )
        self.assertTrue(csv_name.startswith("puma-journal-phones"))
        self.assertTrue(csv_name.endswith(".csv"))
        self.assertIn("text/csv", csv_type)
        csv_rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
        self.assertGreaterEqual(len(csv_rows), 5)
        for col in ("Date & time (Journal)", "Phone date & time", "Phone timezone / offset"):
            self.assertIn(col, csv_rows[0])

        # XLSX
        xlsx_name, _xlsx_type, xlsx_bytes = export.export_journal_bundle(
            scope="phone", device_ids=[d1, d2], formats=["xlsx"], tz_name="Europe/London"
        )
        self.assertTrue(xlsx_name.startswith("puma-journal-phones"))
        self.assertTrue(xlsx_name.endswith(".xlsx"))
        wb_xlsx = load_workbook(io.BytesIO(xlsx_bytes))
        ws = wb_xlsx["Journal Activities"]
        hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
        for col in ("Date & time (Journal)", "Phone date & time", "Phone timezone / offset"):
            self.assertIn(col, hdrs)

        # HTML dossier
        html_name, html_type, html_bytes = export.export_journal_bundle(
            scope="phone", device_ids=[d1, d2], formats=["html_dossier"], tz_name="Europe/London"
        )
        self.assertTrue(html_name.startswith("puma-journal-phones"))
        self.assertTrue(html_name.endswith(".html"))
        self.assertIn("text/html", html_type)
        html_text = html_bytes.decode("utf-8")
        self.assertIn("Selected phones (2)", html_text)
        self.assertIn("Skipped step", html_text)
        self.assertIn("Uncertain step", html_text)

        # CASE/UCO JSON-LD
        ld_name, ld_type, ld_bytes = export.export_journal_bundle(
            scope="phone", device_ids=[d1, d2], formats=["jsonld"], tz_name="Europe/London"
        )
        self.assertTrue(ld_name.startswith("puma-journal-phones"))
        self.assertTrue(ld_name.endswith(".jsonld"))
        self.assertIn("ld+json", ld_type)
        ld_obj = json.loads(ld_bytes.decode("utf-8"))
        self.assertIn("@context", ld_obj)
        self.assertIn("@graph", ld_obj)
        self.assertGreater(len(ld_obj["@graph"]), 0)

        # Full package ZIP
        zip_name, zip_type, zip_bytes = export.export_journal_bundle(
            scope="phone", device_ids=[d1, d2], formats=["package"], tz_name="Europe/London"
        )
        self.assertTrue(zip_name.startswith("puma-journal-phones"))
        self.assertTrue(zip_name.endswith(".zip"))
        self.assertIn("zip", zip_type)
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertTrue(any(n.endswith(".csv") for n in names), names)
            self.assertTrue(any(n.endswith(".xlsx") for n in names), names)
            self.assertTrue(any(n.endswith(".html") for n in names), names)
            self.assertTrue(any(n.endswith(".jsonld") for n in names), names)
            manifest_names = [n for n in names if n.endswith("manifest.json")]
            self.assertTrue(manifest_names, names)

    def test_cycle9c_projection_scroll_preservation_and_wheel_pan(self) -> None:
        graph_js = (REPO_ROOT / "ui" / "modules" / "graph-renderer.js").read_text(encoding="utf-8")
        self.assertIn("const prevPanelScrollTop = panel.scrollTop;", graph_js)
        self.assertIn("const prevTimelineScrollLeft = prevTimelineScroll ? prevTimelineScroll.scrollLeft : 0;", graph_js)
        self.assertIn("nextScroll.scrollLeft = prevTimelineScrollLeft;", graph_js)
        self.assertIn("panel.scrollTop = prevPanelScrollTop;", graph_js)
        self.assertIn("restoreScroll();", graph_js)

        bi_js = (REPO_ROOT / "ui" / "modules" / "board-interactions.js").read_text(encoding="utf-8")
        self.assertIn('$("#plan-projection")?.addEventListener("wheel"', bi_js)
        self.assertIn('e.target.closest(".ic-timeline-scroll")', bi_js)
        self.assertIn("tlScroll.scrollLeft += e.deltaY;", bi_js)
        self.assertIn("e.shiftKey || noVertOverflow || atVertEdge", bi_js)

    def test_cycle9c_phase1_logged_pre_activity_restart_only_in_quick_run(self) -> None:
        runner_src = (REPO_ROOT / "action_runner.py").read_text(encoding="utf-8")
        p1_idx = runner_src.index("# Phase 1: Navigation before intended activity begins")
        p2_idx = runner_src.index("# Phase 2: Intended activity execution")
        admit_idx = runner_src.index("_admit_activity(output, note_activity_admitted)", p2_idx)
        p1_block = runner_src[p1_idx:p2_idx]
        p2_head = runner_src[p2_idx:admit_idx]

        self.assertIn("app.try_restart = not bench_supervised", p1_block)
        self.assertIn('ledger.append("app_restarted_pre_activity"', p1_block)
        self.assertIn("row[\"pre_activity_restarts\"]", p1_block)
        self.assertIn("_driver.restart_app = _orig_restart_app", p1_block)
        self.assertIn("app.try_restart = not owned_dispatch", p2_head)

    def test_cycle9d_masthead_and_switcher_logos_not_pixelated(self) -> None:
        css = (REPO_ROOT / "ui" / "concept-shell.css").read_text(encoding="utf-8")
        self.assertIn(".ic-masthead .ic-brand-mark { height:36px; width:auto; max-width:112px; object-fit:contain; flex:none; image-rendering:auto; }", css)
        self.assertIn(".ic-suite-item-thumb { height:28px; width:auto; max-width:76px; object-fit:contain; flex:none; image-rendering:auto; }", css)
        self.assertNotIn("image-rendering:pixelated", css)

        html = (REPO_ROOT / "ui" / "canvas.html").read_text(encoding="utf-8")
        self.assertIn('src="/assets/home-mark.png" alt="" width="1590" height="665"', html)
        self.assertIn('src="/assets/library-mark.png" alt="" width="1590" height="663"', html)
        self.assertIn('src="/assets/canvas-mark.png" alt="" width="745" height="401"', html)
        self.assertIn('src="/assets/journal-mark.png" alt="" width="1590" height="666"', html)
        self.assertIn('src="/assets/device-manager-mark.png" alt="" width="1590" height="660"', html)

        canvas_js = (REPO_ROOT / "ui" / "canvas.js").read_text(encoding="utf-8")
        for expected in (
            '{ src: "/assets/home-mark.png", w: "1590", h: "665" }',
            '{ src: "/assets/library-mark.png", w: "1590", h: "663" }',
            '{ src: "/assets/journal-mark.png", w: "1590", h: "666" }',
            '{ src: "/assets/device-manager-mark.png", w: "1590", h: "660" }',
            '{ src: "/assets/canvas-mark.png", w: "745", h: "401" }',
        ):
            self.assertIn(expected, canvas_js)


if __name__ == "__main__":
    unittest.main()
