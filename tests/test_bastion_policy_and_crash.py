"""Tests for Operation BASTION: execution_policy, crash recovery, hardening, and optimisations."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import http.client

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import journal_store
import scenario_engine as se
import server as srv
import workbench as wb
from device_ownership import claim_scenario_owner
from puma_canvas.engine import intervention as intv
from puma_canvas.engine import recovery as rec_mod
from puma_canvas.engine import validator as val_mod
from puma_canvas.engine.result_recording import _ExecutionResult
from puma_canvas.engine.scheduler import _execute_scenario_worker

PYTHON_EXE = sys.executable

TEST_DEFS = {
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
                ],
            },
        ],
    },
}


def _make_dev(dev_id: str, alias: str, serial: str, *, origin: str = "synthetic") -> dict:
    return {
        "id": dev_id,
        "alias": alias,
        "serial": serial,
        "state": "device",
        "platform": "ios" if origin == "synthetic" else "android",
        "transport": "Simulated fixture" if origin == "synthetic" else "USB ADB",
        "device_origin": origin,
        "is_synthetic": origin == "synthetic",
        "origin_provenance": "synthetic_fixture" if origin == "synthetic" else "adb_usb",
        "active_epoch_id": f"ep-{dev_id}",
        "packages": [{"package": "com.apple.Maps", "version": "26.2"}],
        "pending_reconciliation_count": 0,
    }


def _make_node(
    node_id: str,
    dev_id: str,
    *,
    action_id: str = "search_place",
    inputs: dict | None = None,
    on_failure: str = "stop",
) -> dict:
    return {
        "id": node_id,
        "kind": "action",
        "app_id": "ios_apple_maps",
        "action_id": action_id,
        "label": node_id,
        "device_id": dev_id,
        "target_device_id": "",
        "inputs": dict(inputs or {"search_string": "Enderby"}),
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


def _make_scenario(
    scn_id: str,
    nodes: list[dict],
    edges: list[dict],
    *,
    defaults: dict | None = None,
) -> dict:
    return {
        "id": scn_id,
        "name": f"Scenario {scn_id}",
        "revision": 1,
        "seed": 42,
        "nodes": nodes,
        "edges": edges,
        "groups": [],
        "defaults": dict(defaults or {}),
        "metadata": {},
    }


def _bastion_result_fn(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, *, cancelled, termination_reason=""):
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
                "termination_reason": "host_timeout",
                "transport_failure": True,
                "retry_eligible": False,
                "uncertain_physical_effect": True,
                "exception_type": "TimeoutError",
                "exception_message": out_log,
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id=f"run-{did}-{nid}",
        )
    if out_log.startswith("PARTIAL:"):
        return _ExecutionResult(
            verdict="inconclusive",
            disposition="partial_completion",
            message=out_log,
            diagnostics={
                "execution_stage": "activity_observed_completed",
                "outcome_status": "partial_completion",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "RuntimeError",
                "exception_message": out_log,
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id=f"run-{did}-{nid}",
        )
    if out_log.startswith("FORENSIC:"):
        return _ExecutionResult(
            verdict="failed",
            disposition="reported_result",
            message=out_log,
            diagnostics={
                "execution_stage": "post_activity",
                "outcome_status": "reported_result",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "ForensicError",
                "exception_message": out_log,
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id=f"run-{did}-{nid}",
        )
    if out_log.startswith("VERSION:"):
        return _ExecutionResult(
            verdict="failed",
            disposition="approval_version_changed",
            message=out_log,
            diagnostics={
                "execution_stage": "pre_activity",
                "outcome_status": "approval_version_changed",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "VersionMismatchError",
                "exception_message": out_log,
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id="",
        )
    if out_log.startswith("MISSING_INPUT:"):
        return _ExecutionResult(
            verdict="failed",
            disposition="missing_input",
            message=out_log,
            diagnostics={
                "execution_stage": "pre_activity",
                "outcome_status": "missing_input",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "ValueError",
                "exception_message": out_log,
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id="",
        )
    return _ExecutionResult(
        verdict="failed",
        disposition="reported_result",
        message=out_log,
        diagnostics={
            "execution_stage": "pre_activity",
            "outcome_status": "reported_result",
            "termination_reason": termination_reason,
            "transport_failure": False,
            "retry_eligible": False,
            "exception_type": "NoSuchElementException",
            "exception_message": out_log,
            "duration_ms": 1400,
            "parameters": dict(node.get("inputs") or {}),
        },
        run_id="",
    )


class _BastionHarnessMixin:
    def _setup_isolated_workbench(self) -> tuple[Path, dict[str, dict]]:
        tmp = tempfile.TemporaryDirectory(prefix="puma-bastion-test-")
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        patch_data = mock.patch.object(wb, "DATA", data_dir)
        patch_data.start()
        self.addCleanup(patch_data.stop)
        patch_preview = mock.patch.object(wb, "PREVIEW_ONLY", False)
        patch_preview.start()
        self.addCleanup(patch_preview.stop)
        intv.reset_schema_cache()
        wb.setup()
        with wb.transaction() as db:
            intv.ensure_schema(db)
            journal_store.ensure_schema(db)
        self.addCleanup(self._clear_runtime_state)
        devs = {
            "phone-a": _make_dev("phone-a", "Test iPhone A", "SYNTH-IOS-A"),
            "phone-b": _make_dev("phone-b", "Test iPhone B", "SYNTH-IOS-B"),
        }
        return data_dir, devs

    def _clear_runtime_state(self) -> None:
        with intv._WAITER_LOCK:
            for entry in intv._WAITERS.values():
                entry["cancelled"] = True
                entry["event"].set()
            intv._WAITERS.clear()
        with se._SCENARIO_LOCK:
            se._ACTIVE_SCENARIO_RUNS.clear()
        intv.reset_schema_cache()

    def _insert_run_shell(
        self,
        srun_id: str,
        scn: dict,
        *,
        state: str = "running",
        execution_policy: str | None = None,
        interactive_recovery: bool | None = None,
    ) -> None:
        ts = wb.now()
        eff_policy = intv.resolve_execution_policy(
            execution_policy=execution_policy,
            interactive_recovery=interactive_recovery,
            scenario_defaults=scn.get("defaults"),
        )
        init_fit = {
            "owner_protocol": 1,
            "execution_policy": eff_policy,
            "interactive_recovery": eff_policy == "assisted",
        }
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
                   VALUES (?, ?, ?, ?, ?, 'Running', '{}', ?)""",
                (srun_id, scn["id"], scn["revision"], state, ts, json.dumps(init_fit)),
            )
            for n in scn["nodes"]:
                db.execute(
                    """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                       VALUES (?, ?, ?, 1, 'pending')""",
                    (srun_id, n["id"], n["device_id"]),
                )

    def _run_worker(
        self,
        srun_id: str,
        scn: dict,
        devs: dict[str, dict],
        exec_fn,
        *,
        execution_policy: str | None = None,
        interactive_recovery: bool | None = None,
        compile_fn=None,
    ) -> dict:
        self._insert_run_shell(
            srun_id, scn,
            execution_policy=execution_policy,
            interactive_recovery=interactive_recovery,
        )
        stop = se.ExecutionStop()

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
            if compile_fn is not None:
                return compile_fn(node)
            return {
                "id": "ios_apple_maps",
                "name": "Apple Maps",
                "package": "com.apple.Maps",
                "version": "26.2",
                "commit": "a" * 40,
                "execution_channel": "synthetic",
                "steps": [{"action": node["action_id"], "arguments": dict(node.get("inputs") or {})}],
                "policies": {"require_app_version": False},
                "provenance": {
                    "node_id": node["id"],
                    "device_origin": "synthetic",
                    "configuration_snapshot": {
                        "device_id": node["device_id"],
                        "device_alias": devs[node["device_id"]]["alias"],
                        "device_origin": "synthetic",
                        "is_synthetic": True,
                    },
                },
            }

        with (
            mock.patch.object(action_catalog, "definitions", return_value=TEST_DEFS),
            mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
            mock.patch.object(se, "compile_node_config", side_effect=fake_compile),
            mock.patch.object(se, "_result_for_execution", side_effect=_bastion_result_fn),
            mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
            mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
            mock.patch.object(wb, "devices", return_value=list(devs.values())),
        ):
            _execute_scenario_worker(
                srun_id,
                scn,
                stop,
                node_executor=exec_fn,
                devices=devs,
                skip_live_check=True,
                interactive_recovery=interactive_recovery,
                execution_policy=execution_policy,
            )
        return se.get_scenario_run(srun_id)


class TestExecutionPolicyResolution(unittest.TestCase, _BastionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def test_resolve_priority_and_validation(self) -> None:
        self.assertEqual(intv.resolve_execution_policy(), "strict")
        self.assertEqual(intv.resolve_execution_policy(interactive_recovery=True), "assisted")
        self.assertEqual(intv.resolve_execution_policy(interactive_recovery=False), "strict")
        self.assertEqual(
            intv.resolve_execution_policy(scenario_defaults={"execution_policy": "best_effort"}),
            "best_effort",
        )
        self.assertEqual(
            intv.resolve_execution_policy(
                interactive_recovery=False,
                scenario_defaults={"execution_policy": "best_effort"},
            ),
            "strict",
        )
        self.assertEqual(
            intv.resolve_execution_policy(
                execution_policy=" BEST_EFFORT ",
                interactive_recovery=False,
                scenario_defaults={"execution_policy": "strict"},
            ),
            "best_effort",
        )
        with self.assertRaises(ValueError):
            intv.resolve_execution_policy(execution_policy="yolo")
        with self.assertRaises(ValueError):
            intv.resolve_execution_policy(scenario_defaults={"execution_policy": "bad"})

    def test_step_mode_preserves_execution_policy_and_interactive_recovery(self) -> None:
        scn = _make_scenario("scn-step-pol", [_make_node("a", "phone-a")], [])
        with (
            mock.patch.object(wb, "devices", return_value=list(self.devs.values())),
            mock.patch.object(action_catalog, "definitions", return_value=TEST_DEFS),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
            mock.patch.object(
                se,
                "_validation_for_execution",
                return_value=(
                    {
                        "valid": True,
                        "errors": [],
                        "fingerprint": "f" * 64,
                        "execution_plan": [["a"]],
                        "node_states": {"a": {"entry_state": "", "end_state": ""}},
                    },
                    "",
                    {},
                ),
            ),
            mock.patch.object(
                se,
                "_resolve_execution_channel_and_executor",
                return_value=({"execution_channel": "synthetic", "is_synthetic_simulation": True}, lambda *a, **k: (0, "")),
            ),
        ):
            saved = se.save_scenario(scn)
            res = se.start_scenario_execution(
                saved["id"],
                mode="step",
                confirmed_physical_artifacts=True,
                skip_live_check=True,
                execution_policy="assisted",
            )
            self.assertEqual(res["execution_policy"], "assisted")
            self.assertTrue(res["interactive_recovery"])
            srun = se.get_scenario_run(f"srun-{res['id']}")
            self.assertEqual(srun["execution_policy"], "assisted")
            self.assertTrue(srun["interactive_recovery"])

            res2 = se.start_scenario_execution(
                saved["id"],
                mode="step",
                confirmed_physical_artifacts=True,
                skip_live_check=True,
                execution_policy="best_effort",
            )
            self.assertEqual(res2["execution_policy"], "best_effort")
            self.assertFalse(res2["interactive_recovery"])
            ist = se.get_run_intervention_state(f"srun-{res2['id']}")
            self.assertEqual(ist["execution_policy"], "best_effort")

    def test_strict_policy_fails_fast_without_pausing(self) -> None:
        a = _make_node("a", "phone-a")
        b = _make_node("b", "phone-a")
        scn = _make_scenario("scn-strict", [a, b], [{"from": "a", "to": "b", "condition": "always"}])
        called: list[str] = []

        def exec_fn(cfg, *args, **kw):
            called.append(cfg["steps"][0]["action"] + ":" + cfg["provenance"]["node_id"])
            return 1, "NoSuchElementException: SearchCell"

        run = self._run_worker("srun-strict01", scn, self.devs, exec_fn, execution_policy="strict")
        self.assertEqual(run["execution_policy"], "strict")
        self.assertFalse(run["interactive_recovery"])
        self.assertEqual(run["state"], "failed")
        self.assertEqual(run["nodes"]["a"]["state"], "failed")
        self.assertEqual(run["nodes"]["b"]["state"], "skipped")
        self.assertIsNone(run["pending_intervention"])
        self.assertEqual(run["interventions"], [])
        self.assertEqual(called, ["search_place:a"])


class TestBestEffortSafetyAndProvenance(unittest.TestCase, _BastionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def test_best_effort_skips_missing_element_cascades_dependents_and_continues_siblings(self) -> None:
        # a (phone-a) fails with SearchCell -> dep (phone-b) dependency_skipped;
        # sib_a (phone-a, independent) and sib_b (phone-b, independent) both pass!
        a = _make_node("a", "phone-a")
        dep = _make_node("dep", "phone-b")
        sib_a = _make_node("sib_a", "phone-a")
        sib_b = _make_node("sib_b", "phone-b")
        scn = _make_scenario(
            "scn-be-ok",
            [a, dep, sib_a, sib_b],
            [{"from": "a", "to": "dep", "condition": "always"}],
        )
        executed: list[str] = []

        def exec_fn(cfg, *args, **kw):
            nid = cfg["provenance"]["node_id"]
            executed.append(nid)
            if nid == "a":
                return 1, "NoSuchElementException: Unable to locate SearchCell"
            return 0, "ok"

        run = self._run_worker("srun-beok0001", scn, self.devs, exec_fn, execution_policy="best_effort")
        self.assertEqual(run["execution_policy"], "best_effort")
        self.assertFalse(run["interactive_recovery"])
        self.assertEqual(run["state"], "completed_with_review")
        self.assertEqual(run["nodes"]["a"]["state"], "skipped")
        self.assertEqual(run["nodes"]["a"]["skip_reason"], "best_effort_skipped")
        self.assertEqual(run["nodes"]["dep"]["state"], "skipped")
        self.assertEqual(run["nodes"]["dep"]["skip_reason"], "dependency_skipped")
        self.assertEqual(run["nodes"]["dep"]["skipped_by_node_id"], "a")
        self.assertEqual(run["nodes"]["sib_a"]["state"], "passed")
        self.assertEqual(run["nodes"]["sib_b"]["state"], "passed")
        self.assertNotIn("dep", executed)
        self.assertIn("sib_a", executed)
        self.assertIn("sib_b", executed)

        # Verify immutable Journal provenance records.
        entries = journal_store.query_entries({"scenario_run_id": "srun-beok0001", "limit": 50})["entries"]
        be_entries = [e for e in entries if e.get("intervention_kind") == "best_effort_skipped"]
        dep_entries = [e for e in entries if e.get("intervention_kind") == "dependency_skipped"]
        self.assertEqual(len(be_entries), 1)
        self.assertEqual(be_entries[0]["node_id"], "a")
        self.assertEqual(be_entries[0]["execution_policy"], "best_effort")
        self.assertFalse(be_entries[0]["operator_reported"])
        self.assertFalse(be_entries[0]["independently_verified"])
        self.assertEqual(len(dep_entries), 1)
        self.assertEqual(dep_entries[0]["node_id"], "dep")
        self.assertEqual(dep_entries[0]["skipped_by_node_id"], "a")
        self.assertEqual(dep_entries[0]["execution_policy"], "best_effort")
        self.assertFalse(dep_entries[0]["operator_reported"])
        self.assertFalse(dep_entries[0]["independently_verified"])

    def test_best_effort_refuses_uncertain_physical_effect(self) -> None:
        for idx, prefix in enumerate(("UNCERTAIN:", "PARTIAL:", "FORENSIC:")):
            with self.subTest(prefix=prefix):
                a = _make_node("a", "phone-a")
                sib = _make_node("sib", "phone-a")
                scn = _make_scenario(f"scn-be-unc-{idx}", [a, sib], [])
                executed: list[str] = []

                def exec_fn(cfg, *args, _p=prefix, **kw):
                    nid = cfg["provenance"]["node_id"]
                    executed.append(nid)
                    return 1, f"{_p} ambiguous post-activity outcome"

                run = self._run_worker(f"srun-beunc00{idx}", scn, self.devs, exec_fn, execution_policy="best_effort")
                self.assertEqual(run["state"], "completed_with_review")
                self.assertEqual(run["fitness"]["verification_status"], "needs_review")
                self.assertEqual(run["nodes"]["a"]["state"], "inconclusive")
                self.assertEqual(run["nodes"]["sib"]["state"], "skipped")
                self.assertEqual(executed, ["a"])

    def test_best_effort_refuses_missing_mandatory_input_and_compile_validation_error(self) -> None:
        # Case 1: compile-time ValueError (pre-dispatch)
        a = _make_node("a", "phone-a")
        sib = _make_node("sib", "phone-a")
        scn = _make_scenario("scn-be-val-1", [a, sib], [])

        def compile_fail(node):
            if node["id"] == "a":
                raise ValueError("Missing mandatory input: search_string")
            return {
                "id": "ios_apple_maps",
                "name": "Apple Maps",
                "package": "com.apple.Maps",
                "version": "26.2",
                "commit": "a" * 40,
                "execution_channel": "synthetic",
                "steps": [{"action": node["action_id"], "arguments": {}}],
                "policies": {"require_app_version": False},
                "provenance": {"node_id": node["id"], "device_origin": "synthetic"},
            }

        run = self._run_worker(
            "srun-beval001", scn, self.devs, lambda *x, **k: (0, "ok"),
            execution_policy="best_effort", compile_fn=compile_fail,
        )
        self.assertEqual(run["state"], "completed_with_review")
        self.assertEqual(run["fitness"]["verification_status"], "needs_review")
        self.assertEqual(run["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run["nodes"]["sib"]["state"], "skipped")

        # Case 2: runner returns missing_input diagnostic
        run2 = self._run_worker(
            "srun-beval002",
            _make_scenario("scn-be-val-2", [_make_node("a", "phone-a"), _make_node("sib", "phone-a")], []),
            self.devs,
            lambda *x, **k: (1, "MISSING_INPUT: required parameter search_string missing"),
            execution_policy="best_effort",
        )
        self.assertEqual(run2["state"], "completed_with_review")
        self.assertEqual(run2["fitness"]["verification_status"], "needs_review")
        self.assertEqual(run2["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run2["nodes"]["sib"]["state"], "skipped")

    def test_best_effort_refuses_version_mismatch_blocker(self) -> None:
        scn = _make_scenario("scn-be-ver", [_make_node("a", "phone-a"), _make_node("sib", "phone-a")], [])
        executed: list[str] = []

        def exec_fn(cfg, *args, **kw):
            executed.append(cfg["provenance"]["node_id"])
            return 1, "VERSION: VersionMismatchError approval_version_changed"

        run = self._run_worker("srun-bever001", scn, self.devs, exec_fn, execution_policy="best_effort")
        self.assertEqual(run["state"], "completed_with_review")
        self.assertEqual(run["fitness"]["verification_status"], "needs_review")
        self.assertEqual(run["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run["nodes"]["sib"]["state"], "skipped")
        self.assertEqual(executed, ["a"])

    def test_best_effort_fails_closed_if_journal_provenance_write_fails(self) -> None:
        scn = _make_scenario("scn-be-jfail", [_make_node("a", "phone-a"), _make_node("sib", "phone-a")], [])
        with mock.patch.object(journal_store, "record_intervention_event", side_effect=RuntimeError("journal disk full")):
            run = self._run_worker(
                "srun-bejfail1", scn, self.devs,
                lambda *x, **k: (1, "NoSuchElementException: SearchCell"),
                execution_policy="best_effort",
            )
        self.assertEqual(run["state"], "completed_with_review")
        self.assertEqual(run["fitness"]["verification_status"], "needs_review")
        self.assertEqual(run["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run["nodes"]["sib"]["state"], "skipped")


class TestCrashRecoverySubprocessKill(unittest.TestCase):
    """Real proc.kill() + fresh-process restart crash-recovery tests across all 4 stages."""

    def _run_crash_stage(self, stage: str) -> dict:
        tmp = tempfile.TemporaryDirectory(prefix=f"puma-crash-{stage}-")
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        srun_id = f"srun-crash-{stage}"

        holder_code = f"""
import json, sys, time
from pathlib import Path
sys.path.insert(0, {str(REPO_ROOT)!r})
import workbench as wb
from device_ownership import claim_scenario_owner
from puma_canvas.engine import intervention as intv
from puma_canvas.engine import recovery as rec_mod

wb.DATA = Path({str(data_dir)!r})
wb.PREVIEW_ONLY = False
wb.setup()
ts = wb.now()
stage = {stage!r}
srun_id = {srun_id!r}
scn = {{
    "id": "scn-crash",
    "name": "Crash Scenario",
    "revision": 1,
    "seed": 1,
    "nodes": [
        {{"id": "n1", "kind": "action", "app_id": "ios_apple_maps", "action_id": "search_place", "device_id": "phone-a", "inputs": {{"search_string": "x"}}}},
        {{"id": "n2", "kind": "action", "app_id": "ios_apple_maps", "action_id": "get_directions", "device_id": "phone-a", "inputs": {{"search_string": "y"}}}},
    ],
    "edges": [{{"from": "n1", "to": "n2", "condition": "always"}}],
}}
run_state = "awaiting_intervention" if stage in ("awaiting_intervention", "post_decision_before_ack") else "running"
with claim_scenario_owner(wb.DATA, srun_id):
    with wb.transaction() as db:
        intv.ensure_schema(db)
        rec_mod.ensure_schema(db)
        db.execute(
            "INSERT INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,?,?,?,?,?)",
            (scn["id"], scn["name"], 1, 1, json.dumps(scn), ts, ts),
        )
        db.execute(
            "INSERT INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
            (scn["id"], 1, scn["name"], json.dumps(scn), ts),
        )
        db.execute(
            "INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,summary,validation_json,fitness_json) VALUES (?,?,?,?,?,?,?,?)",
            (srun_id, scn["id"], 1, run_state, ts, "active", "{{}}", json.dumps({{"owner_protocol": 1, "execution_policy": "assisted", "interactive_recovery": True}})),
        )
        n1_state = "pending" if stage == "before_dispatch" else ("running" if stage == "mid_execution" else "awaiting_intervention")
        n1_err = "original-diag-error" if stage in ("mid_execution", "awaiting_intervention", "post_decision_before_ack") else ""
        db.execute(
            "INSERT INTO scenario_node_runs(scenario_run_id,node_id,device_id,attempt,state,error,outcome) VALUES (?,?,?,1,?,?,?)",
            (srun_id, "n1", "phone-a", n1_state, n1_err, "original-outcome" if n1_err else ""),
        )
        db.execute(
            "INSERT INTO scenario_node_runs(scenario_run_id,node_id,device_id,attempt,state) VALUES (?,?,?,1,'pending')",
            (srun_id, "n2", "phone-a"),
        )
        if stage in ("mid_execution", "awaiting_intervention", "post_decision_before_ack"):
            rec_mod.prepare(
                db, srun_id=srun_id, node_id="n1", iteration=1, repetition=1, attempt=1,
                actor_device_id="phone-a", admitted_at=ts,
                execution_channel="synthetic", sequence=1, output_key="out_n1",
            )
    if stage in ("awaiting_intervention", "post_decision_before_ack"):
        cls = intv.classify_step_failure(
            node=scn["nodes"][0],
            diag={{"exception_type": "NoSuchElementException", "duration_ms": 1200}},
            error="NoSuchElementException: SearchCell",
            app_name="Apple Maps",
            action_label="Search place",
        )
        created = intv.create_intervention(
            scenario_run_id=srun_id, node=scn["nodes"][0], device_id="phone-a", classification=cls,
        )
        if stage == "post_decision_before_ack":
            with wb.transaction() as db:
                db.execute(
                    "UPDATE scenario_run_interventions SET status='resolved', resolved_at=?, decision='retry_step', operator='op', note='ack lost' WHERE intervention_id=?",
                    (wb.now(), created["intervention_id"]),
                )
                db.execute("UPDATE scenario_runs SET state='awaiting_intervention' WHERE id=?", (srun_id,))
    print("READY", flush=True)
    time.sleep(60)
"""
        env = {**os.environ, "PUMA_MAP_OFFLINE": "1", "PUMA_RUN_PHYSICAL_ACCEPTANCE": "0"}
        proc = subprocess.Popen(
            [PYTHON_EXE, "-c", holder_code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        try:
            ready_line = proc.stdout.readline().strip() if proc.stdout else ""
            if ready_line != "READY":
                stderr_out = proc.stderr.read() if proc.stderr else ""
                self.fail(f"Holder subprocess failed for stage={stage}: stdout={ready_line!r} stderr={stderr_out!r}")
            proc.kill()
            proc.wait(timeout=10)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

        # Fresh process restart runs recovery TWICE to prove idempotency.
        recover_code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(REPO_ROOT)!r})
import workbench as wb
from puma_canvas.engine import intervention as intv
from puma_canvas.engine import recovery as rec_mod

wb.DATA = Path({str(data_dir)!r})
wb.PREVIEW_ONLY = False
srun_id = {srun_id!r}
wb.recover_scenario_owners()
with wb.transaction() as db:
    snap1_run = dict(db.execute("SELECT state, ended_at, summary, fitness_json FROM scenario_runs WHERE id=?", (srun_id,)).fetchone())
    snap1_nodes = [dict(r) for r in db.execute("SELECT node_id, state, error, outcome, skip_reason FROM scenario_node_runs WHERE scenario_run_id=? ORDER BY node_id", (srun_id,)).fetchall()]
    snap1_ints = [dict(r) for r in db.execute("SELECT status, decision, resolved_at FROM scenario_run_interventions WHERE scenario_run_id=?", (srun_id,)).fetchall()]
    snap1_receipts = rec_mod.read_attempts(db, srun_id)
    changes_before = db.total_changes
    second_exp = intv.expire_orphaned_interventions(db, srun_id)
    changes_after = db.total_changes
wb.recover_scenario_owners()
with wb.transaction() as db:
    snap2_run = dict(db.execute("SELECT state, ended_at, summary, fitness_json FROM scenario_runs WHERE id=?", (srun_id,)).fetchone())
    snap2_nodes = [dict(r) for r in db.execute("SELECT node_id, state, error, outcome, skip_reason FROM scenario_node_runs WHERE scenario_run_id=? ORDER BY node_id", (srun_id,)).fetchall()]
    snap2_ints = [dict(r) for r in db.execute("SELECT status, decision, resolved_at FROM scenario_run_interventions WHERE scenario_run_id=?", (srun_id,)).fetchall()]
    snap2_receipts = rec_mod.read_attempts(db, srun_id)
print(json.dumps({{
    "snap1_run": snap1_run,
    "snap2_run": snap2_run,
    "snap1_nodes": snap1_nodes,
    "snap2_nodes": snap2_nodes,
    "snap1_ints": snap1_ints,
    "snap2_ints": snap2_ints,
    "snap1_receipts": snap1_receipts,
    "snap2_receipts": snap2_receipts,
    "second_exp": second_exp,
    "second_changes": changes_after - changes_before,
}}))
"""
        rec_proc = subprocess.run(
            [PYTHON_EXE, "-c", recover_code],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(rec_proc.returncode, 0, msg=rec_proc.stderr)
        return json.loads(rec_proc.stdout)

    def test_crash_recovery_all_four_stages_atomic_and_idempotent(self) -> None:
        for stage in ("before_dispatch", "mid_execution", "awaiting_intervention", "post_decision_before_ack"):
            with self.subTest(stage=stage):
                out = self._run_crash_stage(stage)
                # Strictly idempotent.
                self.assertEqual(out["second_exp"], 0)
                self.assertEqual(out["second_changes"], 0)
                self.assertEqual(out["snap1_run"], out["snap2_run"])
                self.assertEqual(out["snap1_nodes"], out["snap2_nodes"])
                self.assertEqual(out["snap1_ints"], out["snap2_ints"])
                self.assertEqual(out["snap1_receipts"], out["snap2_receipts"])

                run_row = out["snap1_run"]
                fit = json.loads(run_row["fitness_json"])
                self.assertEqual(run_row["state"], "completed_with_review")
                self.assertTrue(run_row["ended_at"])
                self.assertEqual(fit["recovery_state"], "interrupted")
                self.assertEqual(fit["verification_status"], "needs_review")

                nodes = {n["node_id"]: n for n in out["snap1_nodes"]}
                if stage == "before_dispatch":
                    self.assertEqual(nodes["n1"]["state"], "skipped")
                    self.assertEqual(nodes["n2"]["state"], "skipped")
                    self.assertEqual(out["snap1_receipts"], [])
                else:
                    self.assertEqual(nodes["n1"]["state"], "inconclusive")
                    self.assertEqual(nodes["n1"]["error"], "original-diag-error")
                    self.assertEqual(nodes["n2"]["state"], "skipped")
                    self.assertEqual(len(out["snap1_receipts"]), 1)
                    self.assertEqual(out["snap1_receipts"][0]["disposition"], "outcome_unknown")
                    self.assertEqual(out["snap1_receipts"][0]["termination_reason"], "owner_lost")
                    self.assertEqual(out["snap1_receipts"][0]["outcome_unknown"], 1)

                if stage in ("awaiting_intervention", "post_decision_before_ack"):
                    self.assertTrue(fit.get("interrupted_during_intervention"))
                    self.assertEqual(nodes["n2"]["skip_reason"], "run_interrupted")
                if stage == "awaiting_intervention":
                    self.assertEqual(out["snap1_ints"][0]["status"], "expired")
                    self.assertTrue(out["snap1_ints"][0]["resolved_at"])
                if stage == "post_decision_before_ack":
                    self.assertEqual(out["snap1_ints"][0]["status"], "resolved")


class TestHttpHardeningAndConcurrency(unittest.TestCase, _BastionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()
        self.httpd = srv.FarmHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.httpd.preview = False
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()

    def _req(self, method: str, path: str, body: dict | None = None, *, headers: dict | None = None) -> tuple[int, dict]:
        hdrs = {"Origin": self.base, **(headers or {})}
        data = None
        if method == "POST":
            hdrs.setdefault("Content-Type", "application/json")
            hdrs.setdefault("X-PUMA-Token", srv.TOKEN)
            data = json.dumps(body or {}).encode("utf-8")
        req = Request(f"{self.base}{path}", data=data, headers=hdrs, method=method)
        try:
            with urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_invalid_execution_policy_returns_400(self) -> None:
        for ep in ("/api/scenarios/execute", "/api/scenarios/test/start", "/api/scenarios/normal-approval"):
            with self.subTest(endpoint=ep):
                code, payload = self._req("POST", ep, {"execution_policy": "invalid_mode"})
                self.assertEqual(code, 400)
                self.assertIn("execution_policy", payload["error"])

    def test_preview_mode_refuses_mutating_and_import_endpoints_403(self) -> None:
        self.httpd.preview = True
        try:
            checks = [
                ("/api/scenario-runs/srun-prev0001/intervention/decide", {"intervention_id": "i", "decision_token": "t", "decision": "stop_run"}),
                ("/api/journal/capture-screenshot", {"device_id": "phone-a"}),
                ("/api/farm/appium/stop", {"port": 4725}),
                ("/api/import", {"path": str(self.data_dir)}),
            ]
            for route, payload in checks:
                with self.subTest(route=route):
                    code, body = self._req("POST", route, payload)
                    self.assertEqual(code, 403)
                    self.assertIn("preview", body["error"].lower())
        finally:
            self.httpd.preview = False

    def test_import_rejects_paths_outside_allowed_roots_403(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-outside-") as outside:
            code, body = self._req("POST", "/api/import", {"path": outside})
            self.assertEqual(code, 403)
            self.assertIn("workspace", body["error"].lower())

    def test_malformed_content_length_400_and_oversized_control_body_413(self) -> None:
        for bad_cl in ("abc", "-5", "12.5"):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                conn.putrequest("POST", "/api/cancel")
                conn.putheader("Host", f"127.0.0.1:{self.port}")
                conn.putheader("Origin", self.base)
                conn.putheader("X-PUMA-Token", srv.TOKEN)
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", bad_cl)
                conn.endheaders()
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, 400, f"bad_cl={bad_cl}")
                self.assertIn("Content-Length", data["error"])
            finally:
                conn.close()

        oversized = b'{"x":"' + b"a" * (260 * 1024) + b'"}'
        for route in (
            "/api/scenario-runs/srun-0123456789ab/intervention/decide",
            "/api/scenario-runs/srun-0123456789ab/cancel",
            "/api/scenario-runs/srun-0123456789ab/operator-note",
        ):
            conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
            try:
                conn.putrequest("POST", route)
                conn.putheader("Host", f"127.0.0.1:{self.port}")
                conn.putheader("Origin", self.base)
                conn.putheader("X-PUMA-Token", srv.TOKEN)
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(oversized)))
                conn.endheaders()
                resp = conn.getresponse()
                self.assertEqual(resp.status, 413, f"route={route}")
            finally:
                conn.close()

    def test_public_error_message_sanitises_local_paths_and_tracebacks(self) -> None:
        raw_win = ValueError(r"Failed reading C:\Users\Alice\Secret\case.db")
        san_win = srv._public_error_message(raw_win)
        self.assertNotIn("Alice", san_win)
        self.assertIn("[local path]", san_win)

        tb = ValueError("Traceback (most recent call last):\n  File 'x.py', line 1\nValueError: clean reason")
        self.assertEqual(srv._public_error_message(tb), "ValueError: clean reason")

        os_err = FileNotFoundError(2, "No such file or directory", r"C:\Users\Alice\hidden.txt")
        san_os = srv._public_error_message(os_err)
        self.assertNotIn("Alice", san_os)
        self.assertNotIn("hidden.txt", san_os)
        for raw_p in (
            r"\\fileserver\cases\secret.db",
            "/Volumes/LabDrive/exhibit.bin",
            "/Applications/Xcode.app/Contents/Info.plist",
        ):
            san = srv._public_error_message(ValueError(f"Failed reading {raw_p}"))
            self.assertNotIn("secret.db", san)
            self.assertNotIn("LabDrive", san)
            self.assertNotIn("Xcode.app", san)

    def test_bas_m01_schema_cache_rebuilds_dropped_table_and_bas_m02_respects_owner_lock(self) -> None:
        # BAS-M01: dropping scenario_run_interventions after caching must rebuild on next ensure_schema(db).
        with wb.transaction() as db:
            intv.ensure_schema(db)
            db.execute("DROP TABLE scenario_run_interventions")
            intv.ensure_schema(db)
            self.assertTrue(intv._table_exists(db, "scenario_run_interventions"))

        # BAS-M02: recover_scenario_owners() must NOT expire an awaiting_intervention run whose owner lock is held.
        node = _make_node("a", "phone-a")
        scn = _make_scenario("scn-lock", [node], [])
        self._insert_run_shell("srun-locked01", scn, execution_policy="assisted")
        cls = intv.classify_step_failure(
            node=node,
            diag={"exception_type": "NoSuchElementException", "duration_ms": 1200},
            error="NoSuchElementException: SearchCell",
            app_name="Apple Maps",
            action_label="Search place",
        )
        intv.create_intervention(
            scenario_run_id="srun-locked01",
            node=node,
            device_id="phone-a",
            classification=cls,
        )
        with wb.claim_scenario_owner(wb.DATA, "srun-locked01"):
            with intv._WAITER_LOCK:
                intv._WAITERS.clear()
            wb.recover_scenario_owners()
            st = intv.get_run_intervention_state("srun-locked01")
            self.assertIsNotNone(st["pending"])
            self.assertEqual(st["pending"]["status"], "pending")
            self.assertEqual(st["run_state"], "awaiting_intervention")
        # Once the live owner releases the lock, recovery expires it cleanly.
        wb.recover_scenario_owners()
        st_after = intv.get_run_intervention_state("srun-locked01")
        self.assertIsNone(st_after["pending"])
        self.assertEqual(st_after["run_state"], "completed_with_review")
        self.assertEqual(st_after["history"][0]["status"], "expired")

    def test_recording_export_rejects_bad_token_and_cross_site_fetch(self) -> None:
        req_bad_tok = Request(
            f"{self.base}/api/recording-sessions/rs-none/export.csv",
            headers={"Origin": self.base, "X-PUMA-Token": "wrong"},
        )
        with self.assertRaises(HTTPError) as ctx1:
            urlopen(req_bad_tok, timeout=10)
        self.assertEqual(ctx1.exception.code, 403)

        req_cross = Request(
            f"{self.base}/api/recording-sessions/rs-none/export.csv",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        with self.assertRaises(HTTPError) as ctx2:
            urlopen(req_cross, timeout=10)
        self.assertEqual(ctx2.exception.code, 403)

        req_missing = Request(
            f"{self.base}/api/recording-sessions/rs-none/export.csv",
            headers={"Origin": self.base},
        )
        with self.assertRaises(HTTPError) as ctx3:
            urlopen(req_missing, timeout=10)
        self.assertEqual(ctx3.exception.code, 403)

    def test_concurrent_double_click_decide_allows_exactly_one_200_and_records_policy(self) -> None:
        node = _make_node("a", "phone-a")
        scn = _make_scenario("scn-conc", [node], [])
        self._insert_run_shell("srun-conc0001", scn, execution_policy="assisted")
        cls = intv.classify_step_failure(
            node=node,
            diag={"exception_type": "NoSuchElementException", "duration_ms": 1200},
            error="NoSuchElementException: SearchCell",
            app_name="Apple Maps",
            action_label="Search place",
        )
        created = intv.create_intervention(
            scenario_run_id="srun-conc0001",
            node=node,
            device_id="phone-a",
            classification=cls,
        )
        payload = {
            "intervention_id": created["intervention_id"],
            "decision_token": created["decision_token"],
            "decision": "stop_run",
            "operator": "Op Race",
            "note": "Race test",
        }
        barrier = threading.Barrier(2)
        results: list[tuple[int, dict]] = []
        res_lock = threading.Lock()

        def _hit():
            barrier.wait()
            r = self._req("POST", "/api/scenario-runs/srun-conc0001/intervention/decide", payload)
            with res_lock:
                results.append(r)

        t1 = threading.Thread(target=_hit)
        t2 = threading.Thread(target=_hit)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        codes = sorted(c for c, _ in results)
        self.assertEqual(codes, [200, 409])

        # Verify Journal row captured execution_policy="assisted".
        entries = journal_store.query_entries({"scenario_run_id": "srun-conc0001", "limit": 20})["entries"]
        stop_entries = [e for e in entries if e.get("intervention_kind") == "stop_run"]
        self.assertEqual(len(stop_entries), 1)
        self.assertEqual(stop_entries[0]["execution_policy"], "assisted")

        # Stale token attempt fails with 409.
        stale_code, _ = self._req("POST", "/api/scenario-runs/srun-conc0001/intervention/decide", payload)
        self.assertEqual(stale_code, 409)


class TestMeasuredBackendOptimisations(unittest.TestCase, _BastionHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_isolated_workbench()

    def test_validator_skips_appium_health_when_require_live_devices_false(self) -> None:
        phys_dev = _make_dev("dev-p1", "Real Moto", "ZY22G12345", origin="physical")
        scn = _make_scenario("scn-val-opt", [_make_node("a", "dev-p1")], [])
        with (
            mock.patch.object(wb, "devices", return_value=[phys_dev]),
            mock.patch.object(action_catalog, "definitions", return_value=TEST_DEFS),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
            mock.patch.object(wb, "appium_health") as mock_health,
        ):
            res = val_mod.validate_scenario(scn, require_live_devices=False)
            mock_health.assert_not_called()
            self.assertIsNone(res["layers"]["operational"]["appium_ready"])

    def test_action_catalog_skips_git_when_missing_and_caches_empty_defs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-cat-opt-") as tmp_dir:
            res_root = Path(tmp_dir)
            (res_root / "docs").mkdir(parents=True)
            (res_root / "docs" / "puma_app_capabilities.json").write_text(
                json.dumps({"native_distribution": {"revision": "a" * 40}, "applications": []}),
                encoding="utf-8",
            )
            (res_root / "puma").mkdir()
            with (
                mock.patch.object(action_catalog, "_PROJECT_ROOT", res_root),
                mock.patch.object(action_catalog, "_git") as mock_git,
            ):
                self.assertEqual(action_catalog._repo_head(res_root / "puma"), "")
                mock_git.assert_not_called()
                key = action_catalog.catalog_cache_key(res_root)
                first = action_catalog.definitions(res_root)
                self.assertEqual(first, {})
                with action_catalog._CACHE_LOCK:
                    self.assertIn(key, action_catalog._DEF_CACHE)
                    self.assertEqual(action_catalog._DEF_CACHE[key], {})
                second = action_catalog.definitions(res_root)
                self.assertEqual(second, {})
                mock_git.assert_not_called()

    def test_intervention_ensure_schema_memoisation_and_reset(self) -> None:
        intv.reset_schema_cache()
        with wb.transaction() as db:
            intv.ensure_schema(db)
            traced: list[str] = []
            db.set_trace_callback(traced.append)
            try:
                intv.ensure_schema(db)
                self.assertEqual([s for s in traced if "CREATE " in s.upper() or "ALTER " in s.upper()], [])
                traced.clear()
                intv.reset_schema_cache()
                intv.ensure_schema(db)
                self.assertTrue(any("CREATE " in s.upper() for s in traced))
            finally:
                db.set_trace_callback(None)


if __name__ == "__main__":
    unittest.main()
