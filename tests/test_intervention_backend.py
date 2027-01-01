"""Backend unit and integration tests for Operation INTERVENTION (0.9.0-rc.7).

Exercises isolated temporary ``PUMA_WORKBENCH_DATA`` directories with zero live
hardware and zero network access:
1. ``scenario_run_interventions`` schema, no-delete trigger, and monotonic
   update trigger.
2. Fast missing-element (Apple Maps ``SearchCell``) versus 60-second stall
   versus ``uncertain_physical_effect`` classification and HTTP 409 replay
   refusal.
3. Authoritative DAG blast-radius calculation (linear, diamond with parallel
   sibling, ``on_failure`` exclusion, cycles, and already-completed exclusion).
4. Full scheduler and ``scenario_engine`` pause/resume lifecycle across all
   five decisions (``retry_step``, ``assisted_execute``, ``manual_substitute``
   observed and unresolved, ``skip_with_dependents``, and ``stop_run``), plus
   ``interactive_recovery=False`` fail-fast behaviour.
5. Single-use ``decision_token`` validation, already-resolved conflicts,
   ``cancel_scenario_run`` waiter wake-up, and ``expire_orphaned_interventions``
   restart safety without auto-replay.
6. Loopback HTTP API smoke over ``server.FarmHTTPServer`` (200, 400, 404, 409).
7. Excel-independent reporting (CSV, JSONL, HTML dossier, manifest JSON, ZIP
   evidence package, and ``xlsxwriter`` fallback with ``openpyxl`` blocked,
   including the ``Interventions`` worksheet and all nine intervention
   provenance fields).
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import export
import journal_store
import scenario_engine as se
import server as srv
import workbench as wb
from puma_canvas.engine import intervention as intv
from puma_canvas.engine.result_recording import _ExecutionResult
from puma_canvas.engine.scheduler import _execute_scenario_worker

APPLE_MAPS_DEFS = {
    "ios_apple_maps": {
        "id": "ios_apple_maps",
        "name": "Apple Maps",
        "package": "com.apple.Maps",
        "actions": [
            {
                "id": "search_place",
                "label": "Search place",
                "fields": [
                    {
                        "name": "search_string",
                        "label": "Search string",
                        "kind": "string",
                        "required": True,
                    },
                ],
            },
            {
                "id": "get_directions",
                "label": "Get directions",
                "fields": [
                    {
                        "name": "search_string",
                        "label": "Destination",
                        "kind": "string",
                        "required": True,
                    },
                    {
                        "name": "transport_type",
                        "label": "Transport type",
                        "kind": "choice",
                        "required": False,
                        "choices": ["CAR", "WALK", "TRANSIT", "BIKE"],
                    },
                ],
            },
        ],
    },
    "ios_safari": {
        "id": "ios_safari",
        "name": "Safari",
        "package": "com.apple.mobilesafari",
        "actions": [
            {
                "id": "visit_url_new_tab",
                "label": "Visit URL in new tab",
                "fields": [
                    {
                        "name": "url",
                        "label": "URL",
                        "kind": "string",
                        "required": True,
                    },
                ],
            },
        ],
    },
}

NINE_INTERVENTION_CSV_HEADERS = (
    "Intervention kind",
    "Intervention ID",
    "Skip reason",
    "Skipped by step ID",
    "Intervention operator",
    "Intervention note",
    "Recovery of step ID",
    "Operator reported",
    "Independently verified",
)

NINE_JOURNAL_INTERVENTION_HEADERS = (
    "Intervention Kind",
    "Intervention ID",
    "Skip Reason",
    "Skipped By Step ID",
    "Intervention Operator",
    "Intervention Note",
    "Recovery Of Step ID",
    "Operator Reported",
    "Independently Verified",
)

NINE_INTERVENTION_JSON_KEYS = (
    "intervention_kind",
    "intervention_id",
    "skip_reason",
    "skipped_by_node_id",
    "intervention_operator",
    "intervention_note",
    "recovery_of_node_id",
    "operator_reported",
    "independently_verified",
)


def _make_dev(dev_id: str, alias: str, serial: str) -> dict:
    return {
        "id": dev_id,
        "alias": alias,
        "serial": serial,
        "state": "device",
        "platform": "ios",
        "transport": "Simulated fixture",
        "device_origin": "synthetic",
        "is_synthetic": True,
        "origin_provenance": "synthetic_fixture",
        "active_epoch_id": f"ep-{dev_id}",
        "packages": [],
        "pending_reconciliation_count": 0,
    }


def _make_node(
    node_id: str,
    dev_id: str,
    *,
    app_id: str = "ios_apple_maps",
    action_id: str = "search_place",
    label: str | None = None,
    inputs: dict | None = None,
    on_failure: str = "stop",
) -> dict:
    return {
        "id": node_id,
        "kind": "action",
        "app_id": app_id,
        "action_id": action_id,
        "label": label or node_id,
        "device_id": dev_id,
        "target_device_id": "",
        "inputs": dict(inputs or {}),
        "session_inputs": {},
        "overrides": [],
        "timing": {"delay_before_ms": 0, "timeout_s": 30},
        "preconditions": {"require_app_version": False, "require_logged_in": False},
        "assertions": {"check": "manual", "target": "", "expected": ""},
        "retry": {"max_attempts": 1, "backoff_ms": 0},
        "repeat": {"count": 1, "delay_ms": 0},
        "on_failure": on_failure,
        "ground_truth": {"capture_screenshot": False, "record_gtl": False, "tag": ""},
        "advanced": {},
        "control": {},
    }


def _make_scenario(scn_id: str, nodes: list[dict], edges: list[dict]) -> dict:
    return {
        "id": scn_id,
        "name": f"Scenario {scn_id}",
        "revision": 1,
        "seed": 42,
        "nodes": nodes,
        "edges": edges,
        "groups": [],
        "defaults": {},
        "metadata": {},
    }


class _InterventionHarnessMixin:
    def _setup_isolated_workbench(self) -> tuple[Path, dict[str, dict]]:
        tmp = tempfile.TemporaryDirectory(prefix="puma-intv-test-")
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        patch_data = mock.patch.object(wb, "DATA", data_dir)
        patch_data.start()
        self.addCleanup(patch_data.stop)
        patch_preview = mock.patch.object(wb, "PREVIEW_ONLY", False)
        patch_preview.start()
        self.addCleanup(patch_preview.stop)
        wb.setup()
        with wb.transaction() as db:
            intv.ensure_schema(db)
        self.addCleanup(self._clear_waiters_and_active_runs)
        devs = {
            "phone-a": _make_dev("phone-a", "Test iPhone A", "SYNTH-IOS-A"),
            "phone-b": _make_dev("phone-b", "Test iPhone B", "SYNTH-IOS-B"),
        }
        return data_dir, devs

    def _clear_waiters_and_active_runs(self) -> None:
        with intv._WAITER_LOCK:
            for entry in intv._WAITERS.values():
                entry["cancelled"] = True
                entry["event"].set()
            intv._WAITERS.clear()
        with se._SCENARIO_LOCK:
            se._ACTIVE_SCENARIO_RUNS.clear()

    def _insert_run_shell(self, srun_id: str, scn: dict, *, interactive_recovery: bool = True) -> None:
        ts = wb.now()
        init_fit = {"interactive_recovery": bool(interactive_recovery)}
        with wb.transaction() as db:
            intv.ensure_schema(db)
            db.execute(
                """INSERT OR IGNORE INTO scenarios(id, name, revision, seed, body, updated_at, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (scn["id"], scn["name"], scn["revision"], scn["seed"], json.dumps(scn), ts, ts),
            )
            db.execute(
                """INSERT OR IGNORE INTO scenario_revisions(scenario_id, revision, name, body, saved_at)
                   VALUES (?, ?, ?, ?, ?)""",
                (scn["id"], scn["revision"], scn["name"], json.dumps(scn), ts),
            )
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, ?, 'running', ?, 'Running', '{}', ?)""",
                (srun_id, scn["id"], scn["revision"], ts, json.dumps(init_fit)),
            )
            for n in scn["nodes"]:
                db.execute(
                    """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                       VALUES (?, ?, ?, 1, 'pending')""",
                    (srun_id, n["id"], n["device_id"]),
                )

    def _wait_for_pending(self, srun_id: str, *, timeout_s: float = 5.0) -> dict:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            st = se.get_run_intervention_state(srun_id)
            if st.get("pending") is not None:
                return st["pending"]
            time.sleep(0.02)
        raise AssertionError(f"Timed out waiting for pending intervention on {srun_id}")

    def _start_worker_thread(
        self,
        srun_id: str,
        scn: dict,
        devs: dict[str, dict],
        exec_fn,
        result_fn,
        *,
        interactive_recovery: bool = True,
        compiled_args_log: list[tuple[str, dict]] | None = None,
    ) -> tuple[threading.Thread, se.ExecutionStop, list[Exception]]:
        self._insert_run_shell(srun_id, scn, interactive_recovery=interactive_recovery)
        stop = se.ExecutionStop()
        errors: list[Exception] = []

        def fake_resolve(node, _scn, _devs, defs=None):
            return {
                "policies": {
                    "delay_before_ms": 0,
                    "timeout_s": 30,
                    "max_attempts": 1,
                    "backoff_ms": 0,
                    "on_failure": str(node.get("on_failure") or "stop"),
                }
            }

        def fake_compile(node, _scn, _devs, _seq, **_kw):
            inputs = dict(node.get("inputs") or {})
            if compiled_args_log is not None:
                compiled_args_log.append((node["id"], inputs))
            app_meta = APPLE_MAPS_DEFS.get(node.get("app_id") or "", {})
            return {
                "id": node.get("app_id") or "ios_apple_maps",
                "name": app_meta.get("name") or "Apple Maps",
                "package": app_meta.get("package") or "com.apple.Maps",
                "version": "26.2",
                "commit": "a" * 40,
                "execution_channel": "synthetic",
                "steps": [{"action": node["action_id"], "arguments": inputs}],
                "policies": {"require_app_version": False},
                "provenance": {
                    "node_id": node["id"],
                    "device_origin": "synthetic",
                    "configuration_snapshot": {
                        "device_id": node["device_id"],
                        "device_alias": _devs[node["device_id"]]["alias"],
                        "device_origin": "synthetic",
                        "is_synthetic": True,
                    },
                },
            }

        def _target():
            with (
                mock.patch.object(action_catalog, "definitions", return_value=APPLE_MAPS_DEFS),
                mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
                mock.patch.object(se, "compile_node_config", side_effect=fake_compile),
                mock.patch.object(se, "_result_for_execution", side_effect=result_fn),
                mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
                mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
                mock.patch.object(wb, "devices", return_value=list(devs.values())),
            ):
                try:
                    _execute_scenario_worker(
                        srun_id,
                        scn,
                        stop,
                        node_executor=exec_fn,
                        devices=devs,
                        skip_live_check=True,
                        interactive_recovery=interactive_recovery,
                    )
                except Exception as exc:
                    errors.append(exc)

        thread = threading.Thread(target=_target, daemon=True)
        with se._SCENARIO_LOCK:
            se._ACTIVE_SCENARIO_RUNS[srun_id] = {"cancel": stop, "thread": thread}
        self.addCleanup(lambda s=stop, t=thread: (s.set(), t.join(timeout=3.0)))
        thread.start()
        return thread, stop, errors


def _standard_result_fn(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, *, cancelled, termination_reason=""):
    nid = node["id"]
    did = node["device_id"]
    if rc == 0:
        return _ExecutionResult(
            verdict="passed",
            disposition="reported_result",
            message=f"{nid} passed",
            diagnostics={
                "execution_stage": "activity_returned",
                "outcome_status": "reported_result",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "",
                "exception_message": "",
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id=f"run-{did}-{nid}",
        )
    if out_log.startswith("UNCERTAIN:"):
        return _ExecutionResult(
            verdict="inconclusive",
            disposition="uncertain_outcome",
            message=out_log,
            diagnostics={
                "execution_stage": "post_activity",
                "outcome_status": "uncertain_outcome",
                "termination_reason": termination_reason or "host_timeout",
                "transport_failure": False,
                "retry_eligible": False,
                "uncertain_physical_effect": True,
                "exception_type": "TimeoutException",
                "exception_message": out_log,
                "duration_ms": 65000,
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id=f"run-{did}-{nid}",
        )
    return _ExecutionResult(
        verdict="failed",
        disposition="failed",
        message=out_log or "NoSuchElementException: SearchCell not found",
        diagnostics={
            "execution_stage": "pre_activity_selector",
            "outcome_status": "failed",
            "termination_reason": termination_reason,
            "transport_failure": False,
            "retry_eligible": False,
            "exception_type": "NoSuchElementException",
            "exception_message": out_log or "Unable to locate element: //XCUIElementTypeButton[@name='SearchCell']",
            "selector": "(//XCUIElementTypeTable[@name='ResultsViewTable']//XCUIElementTypeButton[@name='SearchCell'])[1]",
            "duration_ms": 3200,
            "parameters": dict(node.get("inputs") or {}),
        },
        run_id=f"run-{did}-{nid}",
    )


class TestInterventionSchemaAndClassification(unittest.TestCase, _InterventionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def test_schema_no_delete_and_monotonic_update_triggers(self) -> None:
        node = _make_node("step-01", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-trig", [node], [])
        self._insert_run_shell("srun-trig000001", scn)

        cls = intv.classify_step_failure(
            node=node,
            diag={
                "exception_type": "NoSuchElementException",
                "exception_message": "Unable to locate element SearchCell in ResultsViewTable",
                "duration_ms": 2800,
            },
            error="NoSuchElementException: SearchCell",
            app_name="Apple Maps",
            action_label="Search place",
        )
        created = intv.create_intervention(
            scenario_run_id="srun-trig000001",
            node=node,
            device_id="phone-a",
            classification=cls,
        )
        int_id = created["intervention_id"]

        # Verify additive columns on scenario_node_runs exist.
        with wb.transaction() as db:
            cols = {row[1] for row in db.execute("PRAGMA table_info(scenario_node_runs)").fetchall()}
        self.assertTrue({"skip_reason", "skipped_by_node_id", "intervention_id"}.issubset(cols))

        # BEFORE DELETE trigger refuses deletion.
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute("DELETE FROM scenario_run_interventions WHERE intervention_id = ?", (int_id,))

        # Monotonic UPDATE refuses mutating immutable diagnosis fields.
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute(
                    """UPDATE scenario_run_interventions
                          SET status = 'resolved', resolved_at = ?, decision = 'stop_run', headline = 'Tampered'
                        WHERE intervention_id = ?""",
                    (wb.now(), int_id),
                )

        # Monotonic UPDATE refuses invalid decision value when resolving.
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute(
                    """UPDATE scenario_run_interventions
                          SET status = 'resolved', resolved_at = ?, decision = 'invented_action'
                        WHERE intervention_id = ?""",
                    (wb.now(), int_id),
                )

        # Valid pending -> resolved transition succeeds.
        with wb.transaction() as db:
            db.execute(
                """UPDATE scenario_run_interventions
                      SET status = 'resolved', resolved_at = ?, decision = 'stop_run'
                    WHERE intervention_id = ?""",
                (wb.now(), int_id),
            )

        # Once resolved, transitioning back to pending or editing note is rejected.
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute(
                    "UPDATE scenario_run_interventions SET status = 'pending' WHERE intervention_id = ?",
                    (int_id,),
                )
        with self.assertRaises(sqlite3.IntegrityError):
            with wb.transaction() as db:
                db.execute(
                    "UPDATE scenario_run_interventions SET note = 'Late edit' WHERE intervention_id = ?",
                    (int_id,),
                )

    def test_searchcell_fast_missing_element_vs_stall_vs_uncertain_effect(self) -> None:
        node = _make_node("step-maps", "phone-a", inputs={"search_string": "Enderby"})

        # 1. Fast missing-element failure on Apple Maps SearchCell.
        fast = intv.classify_step_failure(
            node=node,
            diag={
                "exception_type": "NoSuchElementException",
                "exception_message": "Unable to locate element: SearchCell",
                "duration_ms": 3400,
            },
            error="NoSuchElementException: SearchCell",
            app_name="Apple Maps",
            action_label="Search place",
        )
        self.assertTrue(fast["fast_missing_element"])
        self.assertEqual(fast["selector_hint"], "SearchCell")
        self.assertFalse(fast["uncertain_physical_effect"])
        self.assertEqual(fast["failure_category"], "automation_failure")
        self.assertIn("SearchCell", fast["headline"])
        self.assertIn("Apple Maps", fast["headline"])
        self.assertIn("retry_step", fast["allowed_decisions"])
        self.assertIn("assisted_execute", fast["allowed_decisions"])

        # 2. Long-running 65-second stall (distinct from fast missing element).
        stall = intv.classify_step_failure(
            node=node,
            diag={"exception_type": "TimeoutError", "duration_ms": 65000},
            error="Timed out waiting for app response",
            elapsed_ms=65000,
            app_name="Apple Maps",
            action_label="Search place",
        )
        self.assertFalse(stall["fast_missing_element"])
        self.assertIn("65.0 seconds", stall["headline"])

        # 3. Uncertain physical effect disables replay and refuses retry_step + assisted_execute with ConflictError.
        uncertain = intv.classify_step_failure(
            node=node,
            diag={
                "execution_stage": "post_activity",
                "outcome_status": "uncertain_outcome",
                "termination_reason": "host_timeout",
            },
            error="Host timeout after click dispatch",
            outcome_status="uncertain_outcome",
            state="inconclusive",
            app_name="Apple Maps",
            action_label="Search place",
        )
        self.assertTrue(uncertain["uncertain_physical_effect"])
        self.assertEqual(
            uncertain["allowed_decisions"],
            ["manual_substitute", "skip_with_dependents", "stop_run"],
        )
        self.assertTrue(uncertain["retry_blocked_reason"])

        scn = _make_scenario("scn-unc", [node], [])
        self._insert_run_shell("srun-unc000001", scn)
        created = intv.create_intervention(
            scenario_run_id="srun-unc000001",
            node=node,
            device_id="phone-a",
            classification=uncertain,
        )
        for blocked_dec in ("retry_step", "assisted_execute"):
            with self.assertRaises(wb.ConflictError):
                intv.decide_intervention(
                    "srun-unc000001",
                    {
                        "intervention_id": created["intervention_id"],
                        "decision_token": created["decision_token"],
                        "decision": blocked_dec,
                        "operator": "Examiner",
                        "note": "Attempting replay",
                        "preview_confirmed": True,
                        "screen_ready_confirmed": True,
                    },
                )

    def test_gate_i_remediations_atomic_rollback_app_name_xpath_and_duration(self) -> None:
        node = _make_node("step-maps", "phone-a", inputs={"search_string": "Enderby"})
        dep = _make_node("step-dir", "phone-a", action_id="get_directions", inputs={"search_string": "Warwick"})
        scn = _make_scenario("scn-gatei", [node, dep], [{"from": "step-maps", "to": "step-dir", "condition": "on_success"}])
        self._insert_run_shell("srun-gatei0001", scn)

        # INT-L03 + INT-L04: balanced XPath preservation, positive diag duration_ms fallback,
        # exit_code + raw_outcome recorded, and "quickly" copy for sub-100ms elapsed values.
        full_xpath = '(//XCUIElementTypeTable[@name="ResultsViewTable"]//XCUIElementTypeButton[@name="SearchCell"])[1]'
        cls = intv.classify_step_failure(
            node=node,
            diag={
                "exception_type": "NoSuchElementException",
                "exception_message": f"Unable to locate element {full_xpath} on screen",
                "duration_ms": 13000,
                "exit_code": 1,
            },
            error=f"NoSuchElementException: {full_xpath}",
            outcome="Step stopped before selecting SearchCell.",
            elapsed_ms=0,
            app_name="Apple Maps",
            action_label="Search place",
        )
        self.assertEqual(cls["selector_hint"], full_xpath)
        self.assertIn("13.0 seconds", cls["plain_explanation"])
        self.assertEqual(cls["technical_details"]["duration_ms"], 13000)
        self.assertEqual(cls["technical_details"]["exit_code"], 1)
        self.assertEqual(cls["technical_details"]["raw_outcome"], "Step stopped before selecting SearchCell.")

        quick_cls = intv.classify_step_failure(
            node=node,
            diag={"exception_type": "NoSuchElementException", "exception_message": "SearchCell missing", "duration_ms": 20},
            error="NoSuchElementException: SearchCell",
            elapsed_ms=20,
            app_name="Apple Maps",
            action_label="Search place",
        )
        self.assertIn("stopped quickly", quick_cls["plain_explanation"])
        self.assertNotIn("0.0 seconds", quick_cls["plain_explanation"])

        # INT-L02: app_name stored on create_intervention and propagated to row + Journal entries.
        with mock.patch.object(action_catalog, "definitions", return_value=APPLE_MAPS_DEFS):
            created = intv.create_intervention(
                scenario_run_id="srun-gatei0001",
                node=node,
                device_id="phone-a",
                classification=cls,
                blast_radius=intv.compute_dependency_blast_radius(scn, "step-maps"),
            )
        self.assertEqual(created["app_name"], "Apple Maps")
        self.assertEqual(created["technical_details"]["app_name"], "Apple Maps")

        # INT-M03: Journal provenance write failure rolls back decide_intervention atomically.
        with (
            mock.patch.object(action_catalog, "definitions", return_value=APPLE_MAPS_DEFS),
            mock.patch.object(journal_store, "record_intervention_event", side_effect=RuntimeError("simulated journal write failure")),
        ):
            with self.assertRaisesRegex(RuntimeError, "simulated journal write failure"):
                intv.decide_intervention(
                    "srun-gatei0001",
                    {
                        "intervention_id": created["intervention_id"],
                        "decision_token": created["decision_token"],
                        "decision": "skip_with_dependents",
                        "operator": "Examiner GateI",
                        "note": "Testing atomic rollback",
                        "confirmed_blast_radius_node_ids": ["step-dir"],
                    },
                )
        state_after_fail = intv.get_run_intervention_state("srun-gatei0001")
        self.assertEqual(state_after_fail["run_state"], "awaiting_intervention")
        self.assertIsNotNone(state_after_fail["pending"])
        self.assertEqual(state_after_fail["pending"]["status"], "pending")
        self.assertEqual(state_after_fail["pending"]["journal_entry_id"], "")

        # Now succeed and verify friendly app_name reached both main and dependency_skipped Journal rows.
        with mock.patch.object(action_catalog, "definitions", return_value=APPLE_MAPS_DEFS):
            dec = intv.decide_intervention(
                "srun-gatei0001",
                {
                    "intervention_id": created["intervention_id"],
                    "decision_token": created["decision_token"],
                    "decision": "skip_with_dependents",
                    "operator": "Examiner GateI",
                    "note": "Skipped after rollback verification",
                    "confirmed_blast_radius_node_ids": ["step-dir"],
                },
            )
        self.assertTrue(dec["journal_entry_id"])
        with wb.transaction() as db:
            j_rows = db.execute(
                "SELECT node_id, app_id, app_name FROM journal_entries WHERE scenario_run_id = ? ORDER BY node_id ASC",
                ("srun-gatei0001",),
            ).fetchall()
        self.assertEqual(len(j_rows), 2)
        for r in j_rows:
            self.assertEqual(r["app_id"], "ios_apple_maps")
            self.assertEqual(r["app_name"], "Apple Maps")


class TestBlastRadiusComputation(unittest.TestCase):
    def test_linear_chain(self) -> None:
        scn = _make_scenario(
            "scn-lin",
            [_make_node("A", "phone-a"), _make_node("B", "phone-a"), _make_node("C", "phone-a")],
            [
                {"from": "A", "to": "B", "condition": "on_success"},
                {"from": "B", "to": "C", "condition": "always"},
            ],
        )
        br = intv.compute_dependency_blast_radius(scn, "A")
        self.assertEqual([n["node_id"] for n in br["dependent_nodes"]], ["B", "C"])
        self.assertEqual(br["unaffected_pending_nodes"], [])

    def test_diamond_with_independent_parallel_sibling(self) -> None:
        scn = _make_scenario(
            "scn-dia",
            [
                _make_node("A", "phone-a"),
                _make_node("B", "phone-a"),
                _make_node("C", "phone-a"),
                _make_node("D", "phone-a"),
                _make_node("S1", "phone-b"),
                _make_node("S2", "phone-b"),
            ],
            [
                {"from": "A", "to": "B", "condition": "on_success"},
                {"from": "A", "to": "C", "condition": "always"},
                {"from": "B", "to": "D", "condition": "on_success"},
                {"from": "C", "to": "D", "condition": "on_success"},
                {"from": "S1", "to": "S2", "condition": "on_success"},
            ],
        )
        br = intv.compute_dependency_blast_radius(scn, "A")
        dep_ids = [n["node_id"] for n in br["dependent_nodes"]]
        self.assertEqual(len(dep_ids), len(set(dep_ids)))
        self.assertEqual(set(dep_ids), {"B", "C", "D"})
        self.assertEqual([n["node_id"] for n in br["unaffected_pending_nodes"]], ["S1", "S2"])

    def test_on_failure_excluded_cycle_safe_and_completed_excluded(self) -> None:
        scn = _make_scenario(
            "scn-edge",
            [
                _make_node("DONE", "phone-a"),
                _make_node("A", "phone-a"),
                _make_node("B", "phone-a"),
                _make_node("FALLBACK", "phone-a"),
            ],
            [
                {"from": "DONE", "to": "A", "condition": "on_success"},
                {"from": "A", "to": "B", "condition": "on_success"},
                {"from": "B", "to": "A", "condition": "always"},
                {"from": "A", "to": "FALLBACK", "condition": "on_failure"},
            ],
        )
        br = intv.compute_dependency_blast_radius(scn, "A", completed_ids={"DONE"})
        self.assertEqual([n["node_id"] for n in br["dependent_nodes"]], ["B"])
        self.assertEqual([n["node_id"] for n in br["unaffected_pending_nodes"]], ["FALLBACK"])


class TestSchedulerInterventionLifecycle(unittest.TestCase, _InterventionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def test_interactive_recovery_false_fails_fast_without_pausing(self) -> None:
        n1 = _make_node("n1", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-off", [n1], [])

        def exec_fn(cfg, out_dir, *args, **kw):
            return 1, "NoSuchElementException: SearchCell"

        thread, _stop, errors = self._start_worker_thread(
            "srun-off000001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=False,
        )
        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        st = se.get_run_intervention_state("srun-off000001")
        self.assertIsNone(st["pending"])
        self.assertEqual(st["history"], [])
        run = se.get_scenario_run("srun-off000001")
        self.assertNotEqual(run["state"], "awaiting_intervention")

    def test_retry_step_preserves_failed_attempts_and_enforces_max_retries_cap(self) -> None:
        # Part A: fail twice, succeed on 3rd attempt via retry_step.
        n1 = _make_node("n1", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-ret-ok", [n1], [])
        calls = {"n1": 0}

        def exec_fn(cfg, out_dir, *args, **kw):
            calls["n1"] += 1
            if calls["n1"] <= 2:
                return 1, "NoSuchElementException: SearchCell"
            return 0, "ok"

        thread, _stop, errors = self._start_worker_thread(
            "srun-ret000001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        for idx in (1, 2):
            pending = self._wait_for_pending("srun-ret000001")
            self.assertEqual(pending["retry_count"], idx - 1)
            self.assertIn("retry_step", pending["allowed_decisions"])
            res = se.decide_run_intervention(
                "srun-ret000001",
                {
                    "intervention_id": pending["intervention_id"],
                    "decision_token": pending["decision_token"],
                    "decision": "retry_step",
                    "operator": "Examiner A",
                    "note": f"Retry {idx}",
                },
            )
            self.assertTrue(res["ok"])

        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(calls["n1"], 3)
        run = se.get_scenario_run("srun-ret000001")
        self.assertEqual(len(run["interventions"]), 2)
        fit_attempts = [a for a in (run.get("fitness", {}).get("attempt_history") or []) if a.get("node_id") == "n1"]
        self.assertGreaterEqual(len(fit_attempts), 3)

        # Part B: enforce DEFAULT_MAX_RETRIES=3 cap on persistent failure.
        n2 = _make_node("n2", "phone-a", inputs={"search_string": "Enderby"})
        scn2 = _make_scenario("scn-ret-cap", [n2], [])

        def always_fail(cfg, out_dir, *args, **kw):
            return 1, "NoSuchElementException: SearchCell"

        thread2, _stop2, errors2 = self._start_worker_thread(
            "srun-ret000002", scn2, self.devs, always_fail, _standard_result_fn, interactive_recovery=True,
        )
        for expected_rc in (0, 1, 2):
            p = self._wait_for_pending("srun-ret000002")
            self.assertEqual(p["retry_count"], expected_rc)
            self.assertIn("retry_step", p["allowed_decisions"])
            se.decide_run_intervention(
                "srun-ret000002",
                {
                    "intervention_id": p["intervention_id"],
                    "decision_token": p["decision_token"],
                    "decision": "retry_step",
                    "operator": "Examiner A",
                },
            )
        p_cap = self._wait_for_pending("srun-ret000002")
        self.assertEqual(p_cap["retry_count"], intv.DEFAULT_MAX_RETRIES)
        self.assertNotIn("retry_step", p_cap["allowed_decisions"])
        self.assertIn("Maximum retry limit", p_cap["retry_blocked_reason"])
        with self.assertRaises(wb.ConflictError):
            se.decide_run_intervention(
                "srun-ret000002",
                {
                    "intervention_id": p_cap["intervention_id"],
                    "decision_token": p_cap["decision_token"],
                    "decision": "retry_step",
                    "operator": "Examiner A",
                },
            )
        se.decide_run_intervention(
            "srun-ret000002",
            {
                "intervention_id": p_cap["intervention_id"],
                "decision_token": p_cap["decision_token"],
                "decision": "stop_run",
                "operator": "Examiner A",
            },
        )
        thread2.join(timeout=5.0)
        self.assertFalse(thread2.is_alive())
        self.assertEqual(errors2, [])

    def test_assisted_execute_validates_overrides_leaves_saved_scenario_unmutated(self) -> None:
        n1 = _make_node("n1", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-ast", [n1], [])
        compiled_log: list[tuple[str, dict]] = []

        def exec_fn(cfg, out_dir, *args, **kw):
            arg = (cfg.get("steps") or [{}])[0].get("arguments", {}).get("search_string")
            if arg == "Warwick":
                return 0, "ok"
            return 1, "NoSuchElementException: SearchCell"

        thread, _stop, errors = self._start_worker_thread(
            "srun-ast000001",
            scn,
            self.devs,
            exec_fn,
            _standard_result_fn,
            interactive_recovery=True,
            compiled_args_log=compiled_log,
        )
        pending = self._wait_for_pending("srun-ast000001")

        # Missing preview_confirmed rejected with ValueError.
        with mock.patch.object(action_catalog, "definitions", return_value=APPLE_MAPS_DEFS):
            with self.assertRaises(ValueError):
                se.decide_run_intervention(
                    "srun-ast000001",
                    {
                        "intervention_id": pending["intervention_id"],
                        "decision_token": pending["decision_token"],
                        "decision": "assisted_execute",
                        "operator": "Examiner B",
                        "note": "Adjusting search term",
                        "input_overrides": {"search_string": "Warwick"},
                        "preview_confirmed": False,
                    },
                )

            # Unknown parameter override key rejected with ValueError.
            with self.assertRaises(ValueError):
                se.decide_run_intervention(
                    "srun-ast000001",
                    {
                        "intervention_id": pending["intervention_id"],
                        "decision_token": pending["decision_token"],
                        "decision": "assisted_execute",
                        "operator": "Examiner B",
                        "note": "Trying unknown param",
                        "input_overrides": {"unknown_param": "bad"},
                        "preview_confirmed": True,
                    },
                )

            # Valid assisted_execute succeeds.
            res = se.decide_run_intervention(
                "srun-ast000001",
                {
                    "intervention_id": pending["intervention_id"],
                    "decision_token": pending["decision_token"],
                    "decision": "assisted_execute",
                    "operator": "Examiner B",
                    "note": "Cleared Apple Maps popover and narrowed search to Warwick",
                    "input_overrides": {"search_string": "Warwick"},
                    "preview_confirmed": True,
                    "screen_ready_confirmed": True,
                },
            )
            self.assertTrue(res["ok"])

        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        # Compiled arguments reflect Enderby then Warwick, while saved scenario stays Enderby.
        self.assertEqual(compiled_log[0], ("n1", {"search_string": "Enderby"}))
        self.assertEqual(compiled_log[1], ("n1", {"search_string": "Warwick"}))
        with wb.transaction() as db:
            saved_body = json.loads(
                db.execute("SELECT body FROM scenarios WHERE id = 'scn-ast'").fetchone()["body"]
            )
        self.assertEqual(saved_body["nodes"][0]["inputs"]["search_string"], "Enderby")

        # Journal records assisted_recovery / assisted_hybrid provenance.
        listed = journal_store.list_entries(scenario_run_id="srun-ast000001")
        entries = listed.get("entries") if isinstance(listed.get("entries"), list) else (listed.get("items") or [])
        assisted_entries = [e for e in entries if e.get("intervention_kind") == "assisted_recovery"]
        self.assertTrue(assisted_entries)
        self.assertEqual((assisted_entries[0].get("provenance_dimensions") or {}).get("execution_method"), "assisted_hybrid")
        self.assertTrue(assisted_entries[0].get("operator_reported"))
        self.assertFalse(assisted_entries[0].get("independently_verified"))

    def test_manual_substitute_observed_and_unresolved(self) -> None:
        # Part A: observed manual substitution lets downstream step run without faking automated pass.
        n1 = _make_node("n1", "phone-a", inputs={"search_string": "Enderby"})
        n2 = _make_node("n2", "phone-a", action_id="get_directions", inputs={"search_string": "Warwick"})
        scn_obs = _make_scenario("scn-msub-obs", [n1, n2], [{"from": "n1", "to": "n2", "condition": "on_success"}])
        executed: list[str] = []

        def exec_obs(cfg, out_dir, *args, **kw):
            nid = (cfg.get("provenance") or {}).get("node_id")
            executed.append(nid)
            if nid == "n1":
                return 1, "NoSuchElementException: SearchCell"
            return 0, "ok"

        thread, _stop, errors = self._start_worker_thread(
            "srun-msub0001", scn_obs, self.devs, exec_obs, _standard_result_fn, interactive_recovery=True,
        )
        pending = self._wait_for_pending("srun-msub0001")
        res = se.decide_run_intervention(
            "srun-msub0001",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "manual_substitute",
                "operator": "Examiner C",
                "note": "Performed Apple Maps search manually and confirmed results appeared",
                "outcome": "observed",
                "evidence_ref": "lab-photo-001.png",
            },
        )
        self.assertTrue(res["ok"])
        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        self.assertEqual(executed, ["n1", "n2"])
        run_obs = se.get_scenario_run("srun-msub0001")
        by_nid = run_obs["nodes"]
        # Substituted step is NOT faked as automated passed.
        self.assertEqual(by_nid["n1"]["state"], "inconclusive")
        self.assertEqual(by_nid["n2"]["state"], "passed")

        listed_j = journal_store.list_entries(scenario_run_id="srun-msub0001")
        j_entries = listed_j.get("entries") if isinstance(listed_j.get("entries"), list) else (listed_j.get("items") or [])
        sub_rows = [e for e in j_entries if e.get("intervention_kind") == "manual_substitution"]
        self.assertEqual(len(sub_rows), 1)
        self.assertEqual(sub_rows[0]["entry_kind"], "manual_activity")
        self.assertEqual((sub_rows[0].get("provenance_dimensions") or {}).get("execution_method"), "manual_user")
        self.assertTrue(sub_rows[0]["operator_reported"])
        self.assertFalse(sub_rows[0]["independently_verified"])

        # Part B: unresolved manual substitution skips dependents while parallel sibling executes.
        u1 = _make_node("u1", "phone-a", inputs={"search_string": "Enderby"})
        u2 = _make_node("u2", "phone-a", action_id="get_directions", inputs={"search_string": "Warwick"})
        sib = _make_node("sib", "phone-b", app_id="ios_safari", action_id="visit_url_new_tab", inputs={"url": "https://example.test"})
        scn_unres = _make_scenario("scn-msub-unres", [u1, u2, sib], [{"from": "u1", "to": "u2", "condition": "on_success"}])
        executed_u: list[str] = []

        def exec_unres(cfg, out_dir, *args, **kw):
            nid = (cfg.get("provenance") or {}).get("node_id")
            executed_u.append(nid)
            if nid == "u1":
                return 1, "NoSuchElementException: SearchCell"
            return 0, "ok"

        thread_u, _stop_u, errors_u = self._start_worker_thread(
            "srun-msub0002", scn_unres, self.devs, exec_unres, _standard_result_fn, interactive_recovery=True,
        )
        pending_u = self._wait_for_pending("srun-msub0002")
        res_u = se.decide_run_intervention(
            "srun-msub0002",
            {
                "intervention_id": pending_u["intervention_id"],
                "decision_token": pending_u["decision_token"],
                "decision": "manual_substitute",
                "operator": "Examiner C",
                "note": "Apple Maps offline error prevented manual search",
                "outcome": "unresolved",
            },
        )
        self.assertEqual(res_u["dependency_skipped_node_ids"], ["u2"])
        thread_u.join(timeout=5.0)
        self.assertFalse(thread_u.is_alive())
        self.assertEqual(errors_u, [])

        self.assertIn("sib", executed_u)
        self.assertNotIn("u2", executed_u)
        run_u = se.get_scenario_run("srun-msub0002")
        by_u = run_u["nodes"]
        self.assertEqual(by_u["u1"]["state"], "skipped")
        self.assertEqual(by_u["u1"]["skip_reason"], "operator_unresolved")
        self.assertEqual(by_u["u2"]["state"], "skipped")
        self.assertEqual(by_u["u2"]["skip_reason"], "dependency_skipped")
        self.assertEqual(by_u["u2"]["skipped_by_node_id"], "u1")
        self.assertEqual(by_u["sib"]["state"], "passed")

    def test_skip_with_dependents_and_independent_sibling_completion(self) -> None:
        a = _make_node("a", "phone-a", inputs={"search_string": "Enderby"})
        b = _make_node("b", "phone-a", action_id="get_directions", inputs={"search_string": "Warwick"})
        sib = _make_node("sib", "phone-b", app_id="ios_safari", action_id="visit_url_new_tab", inputs={"url": "https://example.test"})
        scn = _make_scenario("scn-skip", [a, b, sib], [{"from": "a", "to": "b", "condition": "on_success"}])
        executed: list[str] = []

        def exec_fn(cfg, out_dir, *args, **kw):
            nid = (cfg.get("provenance") or {}).get("node_id")
            executed.append(nid)
            if nid == "a":
                return 1, "NoSuchElementException: SearchCell"
            return 0, "ok"

        thread, _stop, errors = self._start_worker_thread(
            "srun-skip0001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        pending = self._wait_for_pending("srun-skip0001")

        # Mismatched confirmed_blast_radius_node_ids rejected with ConflictError (409).
        with self.assertRaises(wb.ConflictError):
            se.decide_run_intervention(
                "srun-skip0001",
                {
                    "intervention_id": pending["intervention_id"],
                    "decision_token": pending["decision_token"],
                    "decision": "skip_with_dependents",
                    "operator": "Examiner D",
                    "note": "Wrong blast radius",
                    "confirmed_blast_radius_node_ids": [],
                },
            )

        # Exact blast radius confirmation succeeds.
        res = se.decide_run_intervention(
            "srun-skip0001",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "skip_with_dependents",
                "operator": "Examiner D",
                "note": "Skipping Maps branch due to SearchCell UI drift",
                "confirmed_blast_radius_node_ids": ["b"],
            },
        )
        self.assertEqual(res["skipped_node_ids"], ["a"])
        self.assertEqual(res["dependency_skipped_node_ids"], ["b"])

        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        self.assertIn("sib", executed)
        self.assertNotIn("b", executed)
        run = se.get_scenario_run("srun-skip0001")
        by_nid = run["nodes"]
        self.assertEqual(by_nid["a"]["state"], "skipped")
        self.assertEqual(by_nid["a"]["skip_reason"], "operator_skipped")
        self.assertIn("SearchCell", by_nid["a"]["error"])
        self.assertEqual(by_nid["b"]["state"], "skipped")
        self.assertEqual(by_nid["b"]["skip_reason"], "dependency_skipped")
        self.assertEqual(by_nid["b"]["skipped_by_node_id"], "a")
        self.assertEqual(by_nid["sib"]["state"], "passed")

    def test_stop_run_wakes_waiter_leaves_zero_orphan_waiters(self) -> None:
        a = _make_node("a", "phone-a", inputs={"search_string": "Enderby"})
        b = _make_node("b", "phone-a", action_id="get_directions", inputs={"search_string": "Warwick"})
        scn = _make_scenario("scn-stop", [a, b], [{"from": "a", "to": "b", "condition": "on_success"}])
        executed: list[str] = []

        def exec_fn(cfg, out_dir, *args, **kw):
            nid = (cfg.get("provenance") or {}).get("node_id")
            executed.append(nid)
            return 1, "NoSuchElementException: SearchCell"

        thread, _stop, errors = self._start_worker_thread(
            "srun-stop0001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        pending = self._wait_for_pending("srun-stop0001")
        res = se.decide_run_intervention(
            "srun-stop0001",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "stop_run",
                "operator": "Examiner E",
                "note": "Halting test cleanly",
            },
        )
        self.assertEqual(res["run_state"], "cancelling")
        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        self.assertEqual(executed, ["a"])
        with intv._WAITER_LOCK:
            self.assertEqual(len(intv._WAITERS), 0)
        run = se.get_scenario_run("srun-stop0001")
        by_nid = run["nodes"]
        self.assertIn(by_nid["b"]["state"], {"cancelled", "not_attempted", "skipped"})


class TestTokenConflictsCancelAndRestartExpiry(unittest.TestCase, _InterventionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def test_single_use_token_stale_conflict_and_cancel_wakes_waiter(self) -> None:
        a = _make_node("a", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-tok", [a], [])

        def exec_fn(cfg, out_dir, *args, **kw):
            return 1, "NoSuchElementException: SearchCell"

        thread, _stop, errors = self._start_worker_thread(
            "srun-tok00001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        pending = self._wait_for_pending("srun-tok00001")

        # Invalid decision_token returns ConflictError without resolving.
        with self.assertRaises(wb.ConflictError):
            se.decide_run_intervention(
                "srun-tok00001",
                {
                    "intervention_id": pending["intervention_id"],
                    "decision_token": "wrong-token-value",
                    "decision": "stop_run",
                    "operator": "Examiner",
                },
            )
        self.assertIsNotNone(se.get_run_intervention_state("srun-tok00001")["pending"])

        # Resolve once cleanly.
        se.decide_run_intervention(
            "srun-tok00001",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "stop_run",
                "operator": "Examiner",
            },
        )
        # Re-submitting already-resolved intervention returns ConflictError.
        with self.assertRaises(wb.ConflictError):
            se.decide_run_intervention(
                "srun-tok00001",
                {
                    "intervention_id": pending["intervention_id"],
                    "decision_token": pending["decision_token"],
                    "decision": "stop_run",
                    "operator": "Examiner",
                },
            )
        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        # cancel_scenario_run immediately wakes a pending waiter.
        thread2, _stop2, errors2 = self._start_worker_thread(
            "srun-can00001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        _ = self._wait_for_pending("srun-can00001")
        cancel_res = se.cancel_scenario_run("srun-can00001")
        self.assertTrue(cancel_res.get("cancelling") or cancel_res.get("ok") or cancel_res.get("id"))
        thread2.join(timeout=5.0)
        self.assertFalse(thread2.is_alive())
        self.assertEqual(errors2, [])
        with intv._WAITER_LOCK:
            self.assertEqual(len(intv._WAITERS), 0)

    def test_expire_orphaned_interventions_on_restart_never_auto_replays(self) -> None:
        node = _make_node("a", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-exp", [node], [])
        self._insert_run_shell("srun-exp00001", scn)

        cls = intv.classify_step_failure(
            node=node,
            diag={"exception_type": "NoSuchElementException", "duration_ms": 2100},
            error="NoSuchElementException: SearchCell",
            app_name="Apple Maps",
            action_label="Search place",
        )
        created = intv.create_intervention(
            scenario_run_id="srun-exp00001",
            node=node,
            device_id="phone-a",
            classification=cls,
        )
        # Simulate process restart: clear in-memory waiters without resolving SQLite row.
        with intv._WAITER_LOCK:
            intv._WAITERS.clear()

        with wb.transaction() as db:
            expired_n = intv.expire_orphaned_interventions(db, "srun-exp00001")
        self.assertEqual(expired_n, 1)

        st = se.get_run_intervention_state("srun-exp00001")
        self.assertIsNone(st["pending"])
        self.assertEqual(st["run_state"], "completed_with_review")
        self.assertEqual(st["history"][0]["status"], "expired")
        self.assertEqual(st["history"][0]["intervention_id"], created["intervention_id"])


class TestInterventionHttpApi(unittest.TestCase, _InterventionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()
        self.httpd = srv.FarmHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.httpd.preview = False
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.server_thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.server_thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.server_thread.join(timeout=5)

    def _request(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        headers = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            headers["X-PUMA-Token"] = srv.TOKEN
            data = json.dumps(body or {}).encode("utf-8")
        req = Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_http_get_and_decide_status_codes_200_400_404_409(self) -> None:
        # 404 on unknown run.
        code_404, _ = self._request("GET", "/api/scenario-runs/srun-missing001/intervention")
        self.assertEqual(code_404, 404)
        code_post_404, _ = self._request(
            "POST",
            "/api/scenario-runs/srun-missing001/intervention/decide",
            {"intervention_id": "int-x", "decision_token": "tok", "decision": "stop_run"},
        )
        self.assertEqual(code_post_404, 404)

        # Start a paused run and exercise 200 GET, 400 bad payload, 409 bad token, 200 decide.
        a = _make_node("a", "phone-a", inputs={"search_string": "Enderby"})
        scn = _make_scenario("scn-http", [a], [])

        def exec_fn(cfg, out_dir, *args, **kw):
            return 1, "NoSuchElementException: SearchCell"

        thread, _stop, errors = self._start_worker_thread(
            "srun-http0001", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        _ = self._wait_for_pending("srun-http0001")

        code_get, body_get = self._request("GET", "/api/scenario-runs/srun-http0001/intervention")
        self.assertEqual(code_get, 200)
        self.assertEqual(body_get["run_state"], "awaiting_intervention")
        pending = body_get["pending"]
        self.assertTrue(pending["fast_missing_element"])
        self.assertIn("SearchCell", pending["selector_hint"])

        # 400 when decision is invalid / missing required fields.
        code_400, _ = self._request(
            "POST",
            "/api/scenario-runs/srun-http0001/intervention/decide",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "manual_substitute",
                "operator": "",
                "note": "",
                "outcome": "observed",
            },
        )
        self.assertEqual(code_400, 400)

        # 409 on invalid decision_token.
        code_409, _ = self._request(
            "POST",
            "/api/scenario-runs/srun-http0001/intervention/decide",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": "stale-or-invalid-token",
                "decision": "stop_run",
            },
        )
        self.assertEqual(code_409, 409)

        # 200 on valid decision.
        code_200, body_200 = self._request(
            "POST",
            "/api/scenario-runs/srun-http0001/intervention/decide",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "stop_run",
                "operator": "Examiner HTTP",
                "note": "Verified loopback HTTP recovery endpoint",
            },
        )
        self.assertEqual(code_200, 200)
        self.assertTrue(body_200["ok"])
        self.assertEqual(body_200["status"], "resolved")
        self.assertTrue(body_200["journal_entry_id"])

        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])


class TestExcelIndependentInterventionReporting(unittest.TestCase, _InterventionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def _inspect_xlsx_sheets_and_text(self, xlsx_bytes: bytes) -> tuple[list[str], str]:
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("xl/workbook.xml", names)
            wb_xml = ET.fromstring(zf.read("xl/workbook.xml"))
            sheet_names = [
                el.attrib.get("name", "")
                for el in wb_xml.iter()
                if el.tag.endswith("}sheet") or el.tag == "sheet"
            ]
            chunks: list[str] = []
            for member in sorted(names):
                if member.startswith("xl/") and member.endswith(".xml"):
                    chunks.append(zf.read(member).decode("utf-8", errors="ignore"))
        return sheet_names, "\n".join(chunks)

    def test_excel_independent_exports_and_xlsxwriter_fallback_with_intervention_provenance(self) -> None:
        a = _make_node("a", "phone-a", inputs={"search_string": "Enderby"})
        b = _make_node("b", "phone-a", action_id="get_directions", inputs={"search_string": "Warwick"})
        sib = _make_node("sib", "phone-b", app_id="ios_safari", action_id="visit_url_new_tab", inputs={"url": "https://example.test"})
        scn = _make_scenario("scn-exp-rpt", [a, b, sib], [{"from": "a", "to": "b", "condition": "on_success"}])

        def exec_fn(cfg, out_dir, *args, **kw):
            nid = (cfg.get("provenance") or {}).get("node_id")
            if nid == "a":
                return 1, "NoSuchElementException: SearchCell"
            return 0, "ok"

        thread, _stop, errors = self._start_worker_thread(
            "srun-exprpt01", scn, self.devs, exec_fn, _standard_result_fn, interactive_recovery=True,
        )
        pending = self._wait_for_pending("srun-exprpt01")
        dec = se.decide_run_intervention(
            "srun-exprpt01",
            {
                "intervention_id": pending["intervention_id"],
                "decision_token": pending["decision_token"],
                "decision": "skip_with_dependents",
                "operator": "Examiner Export",
                "note": "Skipped Apple Maps SearchCell failure and dependent directions step",
                "confirmed_blast_radius_node_ids": ["b"],
            },
        )
        thread.join(timeout=5.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])

        # Block openpyxl completely to prove Excel-independent exports and xlsxwriter fallback.
        with (
            mock.patch.dict(sys.modules, {"openpyxl": None}),
            mock.patch.object(action_catalog, "definitions", return_value=APPLE_MAPS_DEFS),
            mock.patch.object(wb, "devices", return_value=list(self.devs.values())),
        ):
            # 1. Scenario run CSV, JSONL, manifest JSON, ZIP evidence package, and XLSX.
            _csv_name, csv_bytes = export.make_scenario_run_csv("srun-exprpt01")
            csv_rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8-sig"))))
            self.assertTrue(csv_rows)
            for hdr in NINE_INTERVENTION_CSV_HEADERS:
                self.assertIn(hdr, csv_rows[0], f"Missing scenario CSV header: {hdr}")
            self.assertTrue(any(r["Intervention ID"] == dec["intervention_id"] for r in csv_rows))
            self.assertTrue(any(r["Skip reason"] == "dependency_skipped" and r["Skipped by step ID"] == "a" for r in csv_rows))

            _jsonl_name, jsonl_bytes = export.make_scenario_run_jsonl("srun-exprpt01")
            jsonl_objs = [json.loads(line) for line in jsonl_bytes.decode("utf-8").splitlines() if line.strip()]
            self.assertTrue(jsonl_objs)
            for key in NINE_INTERVENTION_JSON_KEYS:
                self.assertIn(key, jsonl_objs[0], f"Missing scenario JSONL key: {key}")

            _man_name, manifest = export.make_scenario_run_manifest("srun-exprpt01")
            self.assertTrue(manifest.get("interventions"))
            self.assertEqual(manifest["interventions"][0]["intervention_id"], dec["intervention_id"])

            _zip_name, zip_bytes = export.make_scenario_run_evidence_package("srun-exprpt01")
            with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
                members = set(zf.namelist())
                self.assertTrue(
                    {"manifest.json", "OPEN-FIRST.html", "activities.csv", "activities.jsonl", "execution-report.xlsx", "SHA256SUMS.txt"}
                    .issubset(members)
                )
                xlsx_bytes = zf.read("execution-report.xlsx")
            sheet_names, xlsx_xml = self._inspect_xlsx_sheets_and_text(xlsx_bytes)
            self.assertIn("Interventions", sheet_names)
            self.assertIn(dec["intervention_id"], xlsx_xml)
            self.assertIn("Examiner Export", xlsx_xml)
            for hdr in NINE_INTERVENTION_CSV_HEADERS:
                self.assertIn(hdr, xlsx_xml, f"Missing scenario XLSX provenance header: {hdr}")

            # 2. Journal bundle exports (CSV, JSONL, HTML dossier, manifest, ZIP, and xlsxwriter XLSX).
            for fmt in ("csv", "jsonl", "html_dossier", "manifest", "package", "xlsx"):
                _fname, _ctype, payload = export.export_journal_bundle(
                    scope="run",
                    scenario_run_id="srun-exprpt01",
                    formats=[fmt],
                )
                self.assertTrue(len(payload) > 0, f"Empty Journal export for format {fmt}")
                if fmt == "csv":
                    j_rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
                    self.assertTrue(j_rows)
                    for hdr in NINE_JOURNAL_INTERVENTION_HEADERS:
                        self.assertIn(hdr, j_rows[0], f"Missing Journal CSV header: {hdr}")
                    self.assertTrue(any(r["Intervention ID"] == dec["intervention_id"] for r in j_rows))
                elif fmt == "html_dossier":
                    html_txt = payload.decode("utf-8")
                    self.assertIn(dec["intervention_id"], html_txt)
                    self.assertIn("Examiner Export", html_txt)
                elif fmt == "xlsx":
                    j_sheets, j_xml = self._inspect_xlsx_sheets_and_text(payload)
                    self.assertTrue(len(j_sheets) >= 1)
                    self.assertIn(dec["intervention_id"], j_xml)
                    for hdr in NINE_JOURNAL_INTERVENTION_HEADERS:
                        self.assertIn(hdr, j_xml, f"Missing Journal XLSX header: {hdr}")


if __name__ == "__main__":
    unittest.main()
