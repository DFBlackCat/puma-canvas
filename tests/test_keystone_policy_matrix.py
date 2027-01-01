"""Regression matrix for Operation KEYSTONE (PUMA Canvas 0.9.0-rc.7).

Covers execution policy parsing & approval binding, hard safety stops vs.
authored on_failure/fallback routing, 7-status uncertain-outcome parity,
scenario normalization, mode='repeat' dependency_skipped clearing,
resume_mixed_plan policy/finalization safety, step-execution compile error
and uncertain-outcome handling, skip_dependents fallback edges, and
intervention schema-cache cap/column/trigger validation.
"""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import journal_store
import scenario_engine as se
import server as srv
import workbench as wb
from puma_canvas import normal_admission
from puma_canvas.engine import intervention as intv
from puma_canvas.engine import models as models_mod
from puma_canvas.engine import scheduler as sched_mod
from puma_canvas.engine import step_execution as step_exec_mod
from puma_canvas.engine.result_recording import _ExecutionResult

EXPECTED_UNCERTAIN_STATUSES = frozenset({
    "uncertain_outcome",
    "partial_completion",
    "digest_mismatch",
    "outcome_unknown",
    "transport_unavailable",
    "host_timeout",
    "execution_interrupted",
})

TEST_DEFS = {
    "ios_apple_maps": {
        "id": "ios_apple_maps",
        "name": "Apple Maps",
        "package": "com.apple.Maps",
        "actions": [
            {
                "id": "search_place",
                "label": "Search place",
                "fields": [{"name": "search_string", "label": "Search string", "kind": "string", "required": True}],
            },
            {
                "id": "get_directions",
                "label": "Get directions",
                "fields": [{"name": "search_string", "label": "Destination", "kind": "string", "required": True}],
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
    on_failure: str = "stop",
    repeat_count: int = 1,
) -> dict:
    return {
        "id": node_id,
        "kind": "action",
        "app_id": "ios_apple_maps",
        "action_id": action_id,
        "label": node_id,
        "device_id": dev_id,
        "target_device_id": "",
        "inputs": {"search_string": "Enderby"},
        "session_inputs": {},
        "overrides": [],
        "timing": {"delay_before_ms": 0, "timeout_s": 30},
        "preconditions": {"require_app_version": False, "require_logged_in": False},
        "assertions": {"check": "manual", "target": "", "expected": ""},
        "retry": {"max_attempts": 1, "backoff_ms": 0},
        "repeat": {"count": repeat_count, "delay_ms": 0},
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
    halt_all_phones: bool = False,
) -> dict:
    scn = {
        "id": scn_id,
        "name": f"Scenario {scn_id}",
        "revision": 1,
        "seed": 7,
        "nodes": nodes,
        "edges": edges,
        "groups": [],
        "defaults": dict(defaults or {}),
        "metadata": {},
    }
    if halt_all_phones:
        scn["halt_all_phones"] = True
    return scn


def _result_router(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, *, cancelled, termination_reason=""):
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
    if out_log.startswith("UNCERTAIN_STATUS:"):
        status = out_log.split(":", 2)[1].strip()
        verdict = "failed" if out_log.endswith(":FAIL_VERDICT") else "inconclusive"
        return _ExecutionResult(
            verdict=verdict,
            disposition=status,
            message=out_log,
            diagnostics={
                "execution_stage": "post_activity",
                "outcome_status": status,
                "termination_reason": "host_timeout" if status == "host_timeout" else "",
                "transport_failure": status == "transport_unavailable",
                "retry_eligible": False,
                "exception_type": "TimeoutError" if status == "host_timeout" else "RuntimeError",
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
    if out_log.startswith("SECURITY:"):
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
                "exception_type": "PermissionError",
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
            "duration_ms": 1200,
            "parameters": dict(node.get("inputs") or {}),
        },
        run_id="",
    )


class _KeystoneHarnessMixin:
    def _setup_wb(self) -> tuple[Path, dict[str, dict]]:
        tmp = tempfile.TemporaryDirectory(prefix="puma-keystone-test-")
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        p_data = mock.patch.object(wb, "DATA", data_dir)
        p_data.start()
        self.addCleanup(p_data.stop)
        p_prev = mock.patch.object(wb, "PREVIEW_ONLY", False)
        p_prev.start()
        self.addCleanup(p_prev.stop)
        intv.reset_schema_cache()
        journal_store._reset_schema_cache()
        wb.setup()
        with wb.transaction() as db:
            intv.ensure_schema(db)
            journal_store.ensure_schema(db)
        self.addCleanup(self._cleanup_runtime)
        devs = {
            "phone-a": _make_dev("phone-a", "Test iPhone A", "SYNTH-IOS-A"),
            "phone-b": _make_dev("phone-b", "Test iPhone B", "SYNTH-IOS-B"),
        }
        return data_dir, devs

    def _cleanup_runtime(self) -> None:
        with intv._WAITER_LOCK:
            for entry in intv._WAITERS.values():
                entry["cancelled"] = True
                entry["event"].set()
            intv._WAITERS.clear()
        with se._SCENARIO_LOCK:
            se._ACTIVE_SCENARIO_RUNS.clear()
        intv.reset_schema_cache()
        journal_store._reset_schema_cache()

    def _insert_run_shell(
        self,
        srun_id: str,
        scn: dict,
        *,
        execution_policy: str | None = None,
        interactive_recovery: bool | None = None,
        fitness_extra: dict | None = None,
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
            **(fitness_extra or {}),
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
                   VALUES (?, ?, ?, 'running', ?, 'Running', '{}', ?)""",
                (srun_id, scn["id"], scn["revision"], ts, json.dumps(init_fit)),
            )
            for n in scn["nodes"]:
                db.execute(
                    """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                       VALUES (?, ?, ?, 1, 'pending')""",
                    (srun_id, n["id"], n["device_id"]),
                )

    def _fake_compile(self, node: dict, devs: dict[str, dict]) -> dict:
        return {
            "id": "ios_apple_maps",
            "name": "Apple Maps",
            "package": "com.apple.Maps",
            "version": "26.2",
            "commit": "a" * 40,
            "execution_channel": "synthetic",
            "steps": [{"action": node["action_id"], "arguments": dict(node.get("inputs") or {})}],
            "policies": {
                "require_app_version": False,
                "on_failure": str(node.get("on_failure") or "stop"),
                "timeout_s": 30,
            },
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

    def _run_worker(
        self,
        srun_id: str,
        scn: dict,
        devs: dict[str, dict],
        exec_fn,
        *,
        mode: str = "complete",
        iterations: int = 1,
        selected_node_ids: list[str] | None = None,
        execution_policy: str | None = None,
        interactive_recovery: bool | None = None,
        insert_shell: bool = True,
        fitness_extra: dict | None = None,
    ) -> dict:
        if insert_shell:
            self._insert_run_shell(
                srun_id,
                scn,
                execution_policy=execution_policy,
                interactive_recovery=interactive_recovery,
                fitness_extra=fitness_extra,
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

        with (
            mock.patch.object(action_catalog, "definitions", return_value=TEST_DEFS),
            mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
            mock.patch.object(se, "compile_node_config", side_effect=lambda n, *a, **kw: self._fake_compile(n, devs)),
            mock.patch.object(se, "_result_for_execution", side_effect=_result_router),
            mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
            mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
            mock.patch.object(wb, "devices", return_value=list(devs.values())),
        ):
            sched_mod._execute_scenario_worker(
                srun_id,
                scn,
                stop,
                node_executor=exec_fn,
                mode=mode,
                iterations=iterations,
                selected_node_ids=selected_node_ids,
                devices=devs,
                skip_live_check=True,
                interactive_recovery=interactive_recovery,
                execution_policy=execution_policy,
            )
        return se.get_scenario_run(srun_id)


class TestKeystonePolicyParserAndModels(unittest.TestCase):
    def test_uncertain_outcome_statuses_7_status_parity(self) -> None:
        self.assertEqual(intv.UNCERTAIN_OUTCOME_STATUSES, EXPECTED_UNCERTAIN_STATUSES)
        self.assertEqual(sched_mod.UNCERTAIN_OUTCOME_STATUSES, EXPECTED_UNCERTAIN_STATUSES)
        self.assertEqual(step_exec_mod.UNCERTAIN_OUTCOME_STATUSES, EXPECTED_UNCERTAIN_STATUSES)
        self.assertEqual(len(intv.UNCERTAIN_OUTCOME_STATUSES), 7)

    def test_parse_execution_policy_request_valid_and_invalid(self) -> None:
        self.assertEqual(intv.parse_execution_policy_request({}), ("strict", False))
        self.assertEqual(intv.parse_execution_policy_request({"execution_policy": "best_effort"}), ("best_effort", False))
        self.assertEqual(intv.parse_execution_policy_request({"execution_policy": " ASSISTED "}), ("assisted", True))
        self.assertEqual(intv.parse_execution_policy_request({"interactive_recovery": True}), ("assisted", True))
        self.assertEqual(intv.parse_execution_policy_request({"interactive_recovery": False}), ("strict", False))
        self.assertEqual(
            intv.parse_execution_policy_request({}, defaults={"execution_policy": "best_effort"}),
            ("best_effort", False),
        )
        self.assertEqual(
            intv.parse_execution_policy_request({"execution_policy": "assisted", "interactive_recovery": True}),
            ("assisted", True),
        )
        self.assertEqual(
            intv.parse_execution_policy_request({"execution_policy": "strict", "interactive_recovery": False}),
            ("strict", False),
        )
        self.assertEqual(
            intv.parse_execution_policy_request({"execution_policy": "best_effort", "interactive_recovery": False}),
            ("best_effort", False),
        )

        for bad_payload in (
            {"interactive_recovery": "false"},
            {"interactive_recovery": "true"},
            {"interactive_recovery": 1},
            {"interactive_recovery": 0},
            {"execution_policy": ""},
            {"execution_policy": "   "},
            {"execution_policy": 123},
            {"execution_policy": True},
            {"execution_policy": "yolo"},
            {"execution_policy": "strict", "interactive_recovery": True},
            {"execution_policy": "best_effort", "interactive_recovery": True},
            {"execution_policy": "assisted", "interactive_recovery": False},
        ):
            with self.subTest(payload=bad_payload):
                with self.assertRaises(ValueError):
                    intv.parse_execution_policy_request(bad_payload)

    def test_ce7_normalize_scenario_preserves_policy_and_halt_all_phones(self) -> None:
        raw = {
            "id": "scn-ce7",
            "name": "CE7",
            "revision": 1,
            "defaults": {"execution_policy": "  BEST_EFFORT  ", "on_failure": "stop"},
            "halt_all_phones": True,
            "nodes": [],
            "edges": [],
        }
        norm = models_mod.normalize_scenario(raw)
        self.assertEqual(norm["defaults"]["execution_policy"], "best_effort")
        self.assertIs(norm["halt_all_phones"], True)

        plain = models_mod.normalize_scenario({"id": "scn-plain", "name": "Plain", "nodes": [], "edges": []})
        self.assertNotIn("execution_policy", plain["defaults"])
        self.assertNotIn("halt_all_phones", plain)

        with self.assertRaises(ValueError):
            models_mod.normalize_scenario({
                "id": "scn-bad-ep",
                "defaults": {"execution_policy": "nope"},
                "nodes": [],
                "edges": [],
            })


class TestKeystoneSchedulerPolicyMatrix(unittest.TestCase, _KeystoneHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_wb()

    def test_non_blocked_policy_matrix_preserves_authored_continue_and_fallback(self) -> None:
        cases = (
            ("strict", "stop", False, "failed", "failed", "skipped", False),
            ("strict", "continue", False, "failed", "failed", "passed", False),
            ("strict", "skip_dependents", False, "failed", "failed", "skipped", False),
            ("strict", "skip_dependents", True, "failed", "failed", "skipped", True),
            ("strict", "continue", True, "failed", "failed", "passed", True),
            ("best_effort", "stop", False, "completed_with_review", "skipped", "skipped", False),
            ("best_effort", "continue", False, "failed", "failed", "passed", False),
            ("best_effort", "skip_dependents", False, "completed_with_review", "skipped", "skipped", False),
            ("best_effort", "skip_dependents", True, "failed", "failed", "skipped", True),
            ("best_effort", "continue", True, "failed", "failed", "passed", True),
        )
        for idx, (pol, on_fail, with_fb, exp_run, exp_a, exp_b, exp_fb) in enumerate(cases):
            with self.subTest(policy=pol, on_failure=on_fail, fallback=with_fb):
                nodes = [
                    _make_node("a", "phone-a", on_failure=on_fail),
                    _make_node("b", "phone-a", on_failure="stop"),
                ]
                edges = [{"id": "e1", "from": "a", "to": "b", "condition": "always"}]
                if with_fb:
                    nodes.append(_make_node("fb", "phone-b", on_failure="stop"))
                    edges.append({"id": "e2", "from": "a", "to": "fb", "condition": "on_failure"})
                scn = _make_scenario(f"scn-mat-{idx}", nodes, edges)

                def exec_fn(cfg, *_args, **_kw):
                    nid = cfg["provenance"]["node_id"]
                    if nid == "a":
                        return 1, "NoSuchElementException: SearchCell"
                    return 0, "ok"

                run = self._run_worker(f"srun-mat-{idx:02d}", scn, self.devs, exec_fn, execution_policy=pol)
                self.assertEqual(run["state"], exp_run)
                self.assertEqual(run["nodes"]["a"]["state"], exp_a)
                self.assertEqual(run["nodes"]["b"]["state"], exp_b)
                if with_fb:
                    self.assertEqual(run["nodes"]["fb"]["state"], "passed" if exp_fb else "skipped")

    def test_ce19_edge_is_eligible_allows_on_failure_for_skip_dependents_unless_hard_blocked(self) -> None:
        pred = {"state": "failed", "on_failure": "skip_dependents", "outcome": "missing"}
        self.assertTrue(se._edge_is_eligible({"condition": "on_failure"}, pred))
        self.assertFalse(se._edge_is_eligible({"condition": "always"}, pred))
        self.assertFalse(se._edge_is_eligible({"condition": "on_success"}, pred))
        self.assertFalse(se._edge_is_eligible({"condition": "if_contains:missing"}, pred))

        blocked_pred = {**pred, "hard_blocked_reason": "version_drift_blocker"}
        self.assertFalse(se._edge_is_eligible({"condition": "on_failure"}, blocked_pred))
        self.assertFalse(se._edge_is_eligible({"condition": "always"}, blocked_pred))

    def test_rule1_hard_blockers_win_over_continue_and_fallback_strict_and_best_effort(self) -> None:
        blockers = (
            ("UNCERTAIN_STATUS:digest_mismatch:FAIL_VERDICT", "uncertain_physical_effect", "inconclusive", "completed_with_review"),
            ("UNCERTAIN_STATUS:host_timeout", "uncertain_physical_effect", "inconclusive", "completed_with_review"),
            ("UNCERTAIN_STATUS:outcome_unknown", "uncertain_physical_effect", "inconclusive", "completed_with_review"),
            ("UNCERTAIN_STATUS:execution_interrupted", "uncertain_physical_effect", "inconclusive", "completed_with_review"),
            ("UNCERTAIN_STATUS:transport_unavailable", "uncertain_physical_effect", "inconclusive", "completed_with_review"),
            ("VERSION: approval_version_changed", "version_drift_blocker", "failed", "failed"),
            ("SECURITY: PermissionError denied", "security_or_admission_blocker", "failed", "failed"),
            ("MISSING_INPUT: required search_string", "validation_or_missing_input", "failed", "failed"),
        )
        for policy in ("strict", "best_effort"):
            for idx, (msg, exp_reason, strict_node_st, strict_run_st) in enumerate(blockers):
                with self.subTest(policy=policy, msg=msg):
                    scn = _make_scenario(
                        f"scn-hb-{policy}-{idx}",
                        [
                            _make_node("a", "phone-a", on_failure="continue", repeat_count=3),
                            _make_node("b", "phone-a", on_failure="stop"),
                            _make_node("fb", "phone-b", on_failure="stop"),
                        ],
                        [
                            {"id": "e1", "from": "a", "to": "b", "condition": "always"},
                            {"id": "e2", "from": "a", "to": "fb", "condition": "on_failure"},
                        ],
                    )
                    calls: list[str] = []

                    def exec_fn(cfg, *_a, _m=msg, **_k):
                        nid = cfg["provenance"]["node_id"]
                        calls.append(nid)
                        if nid == "a":
                            return 1, _m
                        return 0, "ok"

                    run = self._run_worker(f"srun-hb-{policy[:2]}-{idx}", scn, self.devs, exec_fn, execution_policy=policy)
                    self.assertEqual(calls, ["a"], "hard blocker must break repeat loop and block downstream + cross-device fallback")
                    self.assertEqual(run["nodes"]["b"]["state"], "skipped")
                    self.assertEqual(run["nodes"]["fb"]["state"], "skipped")
                    if policy == "best_effort":
                        self.assertEqual(run["state"], "completed_with_review")
                        self.assertEqual(run["fitness"]["verification_status"], "needs_review")
                        self.assertEqual(run["nodes"]["a"]["state"], "inconclusive")
                        self.assertEqual(run["fitness"]["best_effort_halted_reasons"]["a"], exp_reason)
                    else:
                        self.assertEqual(run["state"], strict_run_st)
                        self.assertEqual(run["nodes"]["a"]["state"], strict_node_st)
                        if strict_run_st == "completed_with_review":
                            self.assertEqual(run["fitness"]["verification_status"], "needs_review")

    def test_rule1_assisted_pauses_on_hard_blocker_even_with_continue_and_fallback(self) -> None:
        scn = _make_scenario(
            "scn-hb-assisted",
            [
                _make_node("a", "phone-a", on_failure="continue"),
                _make_node("fb", "phone-b", on_failure="stop"),
            ],
            [{"id": "e1", "from": "a", "to": "fb", "condition": "on_failure"}],
        )
        run_box: dict[str, dict] = {}
        calls: list[str] = []

        def exec_fn(cfg, *_a, **_k):
            nid = cfg["provenance"]["node_id"]
            calls.append(nid)
            return 1, "UNCERTAIN_STATUS:digest_mismatch:FAIL_VERDICT"

        self._insert_run_shell("srun-hb-ass01", scn, execution_policy="assisted")

        def worker():
            run_box["res"] = self._run_worker(
                "srun-hb-ass01", scn, self.devs, exec_fn,
                execution_policy="assisted", insert_shell=False,
            )

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        self.addCleanup(lambda: (intv.wake_run_waiters("srun-hb-ass01", reason="cancelled"), t.join(timeout=5)))
        pending = None
        for _ in range(100):
            st = intv.get_run_intervention_state("srun-hb-ass01")
            if st["pending"] is not None:
                pending = st["pending"]
                break
            threading.Event().wait(0.05)
        self.assertIsNotNone(pending, "assisted mode must pause on hard blocker even with continue + fallback")
        self.assertTrue(pending["uncertain_physical_effect"])
        self.assertNotIn("retry_step", pending["allowed_decisions"])
        self.assertNotIn("assisted_execute", pending["allowed_decisions"])
        with wb.transaction() as db:
            full = intv.list_interventions(db, "srun-hb-ass01", include_live_token=True)[0]
        intv.decide_intervention("srun-hb-ass01", {
            "intervention_id": full["intervention_id"],
            "decision_token": full["decision_token"],
            "decision": "stop_run",
            "operator": "Op Keystone",
            "note": "Halting uncertain step",
        })
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(calls, ["a"])
        self.assertEqual(run_box["res"]["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run_box["res"]["nodes"]["fb"]["state"], "cancelled")
        self.assertEqual(run_box["res"]["state"], "completed_with_review")

    def test_ce8_repeat_clears_dependency_skipped_and_hides_stale_skip_reason_on_passed(self) -> None:
        scn = _make_scenario(
            "scn-ce8",
            [
                _make_node("a", "phone-a", on_failure="stop"),
                _make_node("dep", "phone-a", on_failure="stop"),
            ],
            [{"id": "e1", "from": "a", "to": "dep", "condition": "always"}],
        )
        attempt_by_node = {"a": 0, "dep": 0}

        def exec_fn(cfg, *_a, **_k):
            nid = cfg["provenance"]["node_id"]
            attempt_by_node[nid] += 1
            if nid == "a" and attempt_by_node["a"] == 1:
                return 1, "NoSuchElementException: SearchCell"
            return 0, "ok"

        run = self._run_worker(
            "srun-ce8-0001", scn, self.devs, exec_fn,
            mode="repeat", iterations=2, execution_policy="best_effort",
        )
        self.assertEqual(attempt_by_node, {"a": 2, "dep": 1})
        self.assertEqual(run["nodes"]["a"]["state"], "passed")
        self.assertEqual(run["nodes"]["dep"]["state"], "passed")
        self.assertEqual(run["nodes"]["a"]["skip_reason"], "")
        self.assertEqual(run["nodes"]["dep"]["skip_reason"], "")
        self.assertEqual(run["nodes"]["dep"]["skipped_by_node_id"], "")
        self.assertEqual(run["state"], "completed")

    def test_ce17_resume_mixed_plan_preserves_policy_and_refuses_unearned_completed(self) -> None:
        for pre_state, exp_final, exp_verif in (
            ("inconclusive", "completed_with_review", "needs_review"),
            ("failed", "failed", "failed"),
            ("skipped", "completed_with_review", "needs_review"),
        ):
            with self.subTest(pre_state=pre_state):
                scn = _make_scenario(
                    f"scn-ce17-{pre_state}",
                    [
                        _make_node("n1", "phone-a", on_failure="stop"),
                        _make_node("n2", "phone-a", on_failure="stop"),
                    ],
                    [{"id": "e1", "from": "n1", "to": "n2", "condition": "always"}],
                )
                srun_id = f"srun-ce17-{pre_state[:4]}"
                self._insert_run_shell(
                    srun_id, scn,
                    execution_policy="best_effort",
                    fitness_extra={"best_effort_halted_reasons": {"n1": "prior_review"}} if pre_state == "inconclusive" else {},
                )
                with wb.transaction() as db:
                    db.execute(
                        "UPDATE scenario_node_runs SET state=?, ended_at=? WHERE scenario_run_id=? AND node_id='n1'",
                        (pre_state, wb.now(), srun_id),
                    )
                run = self._run_worker(
                    srun_id, scn, self.devs,
                    lambda *_a, **_k: (0, "ok"),
                    mode="selected", selected_node_ids=["n2"],
                    execution_policy="best_effort", insert_shell=False,
                )
                self.assertEqual(run["state"], exp_final)
                self.assertEqual(run["fitness"]["verification_status"], exp_verif)
                if pre_state == "inconclusive":
                    self.assertEqual(run["fitness"]["best_effort_halted_reasons"]["n1"], "prior_review")

        # Verify resume_mixed_plan forwards resumed_policy & interactive_recovery.
        scn = _make_scenario("scn-ce17-fwd", [_make_node("n1", "phone-a"), _make_node("n2", "phone-a")], [])
        srun_id = "srun-ce17-fwd1"
        self._insert_run_shell(srun_id, scn, execution_policy="assisted")
        captured: dict = {}

        def fake_run_with_ownership(*_args, **kwargs):
            owner = kwargs.pop("owner", None)
            if owner is not None:
                owner.close()
            captured.update(kwargs)

        with (
            mock.patch("puma_canvas.engine.manual_checkpoint.consume_resume_authorization", return_value=["n2"]),
            mock.patch.object(se, "_run_with_device_ownership", side_effect=fake_run_with_ownership),
            mock.patch.object(wb, "devices", return_value=list(self.devs.values())),
        ):
            se.resume_mixed_plan(srun_id, "n1", "tok", synchronous=True, skip_live_check=True)
        self.assertEqual(captured["execution_policy"], "assisted")
        self.assertIs(captured["interactive_recovery"], True)

    def test_key_m01_resumed_run_only_excludes_consumed_manual_checkpoint_pending(self) -> None:
        from puma_canvas.engine import manual_checkpoint as mc

        scn = _make_scenario(
            "scn-key-m01",
            [
                _make_node("a1", "phone-a", on_failure="stop"),
                _make_node("mc1", "phone-a", action_id="manual_checkpoint", on_failure="stop"),
                _make_node("a2", "phone-a", on_failure="stop"),
                _make_node("a3_forgotten", "phone-a", on_failure="stop"),
            ],
            [
                {"id": "e1", "from": "a1", "to": "mc1", "condition": "always"},
                {"id": "e2", "from": "mc1", "to": "a2", "condition": "always"},
                {"id": "e3", "from": "a2", "to": "a3_forgotten", "condition": "always"},
            ],
        )
        srun_id = "srun-keym01a"
        self._insert_run_shell(srun_id, scn, execution_policy="strict")
        with wb.transaction() as db:
            mc.ensure_schema(db)
            db.execute(
                "UPDATE scenario_node_runs SET state='passed', ended_at=? WHERE scenario_run_id=? AND node_id='a1'",
                (wb.now(), srun_id),
            )
            db.execute(
                """INSERT INTO canvas_manual_boundaries (
                       scenario_run_id, node_id, device_id, epoch_id,
                       completed_node_ids_json, remaining_node_ids_json,
                       session_released, session_absence_sha256, boundary_digest,
                       state, paused_at, verification_digest, verified_at,
                       resume_token_sha256, token_consumed, resumed_at
                   ) VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?)""",
                (
                    srun_id, "mc1", "phone-a", "ep-1",
                    json.dumps(["a1"]), json.dumps(["a2", "a3_forgotten"]),
                    "a" * 64, "b" * 64,
                    "resuming_remaining", wb.now(), "c" * 64, wb.now(),
                    "d" * 64, 1, wb.now(),
                ),
            )
        run = self._run_worker(
            srun_id, scn, self.devs,
            lambda *_a, **_k: (0, "ok"),
            mode="selected", selected_node_ids=["a2"],
            execution_policy="strict", insert_shell=False,
        )
        # a3_forgotten stayed 'pending', so the resumed run must NOT report completed/checks_passed.
        self.assertNotEqual(run["state"], "completed")
        self.assertNotEqual(run["fitness"]["verification_status"], "checks_passed")

        # When every automated node is passed and only the consumed manual_checkpoint is 'pending', it completes.
        srun_ok = "srun-keym01b"
        scn_ok = _make_scenario(
            "scn-key-m01b",
            [
                _make_node("a1", "phone-a", on_failure="stop"),
                _make_node("mc1", "phone-a", action_id="manual_checkpoint", on_failure="stop"),
                _make_node("a2", "phone-a", on_failure="stop"),
            ],
            [
                {"id": "e1", "from": "a1", "to": "mc1", "condition": "always"},
                {"id": "e2", "from": "mc1", "to": "a2", "condition": "always"},
            ],
        )
        self._insert_run_shell(srun_ok, scn_ok, execution_policy="strict")
        with wb.transaction() as db:
            mc.ensure_schema(db)
            db.execute(
                "UPDATE scenario_node_runs SET state='passed', ended_at=? WHERE scenario_run_id=? AND node_id='a1'",
                (wb.now(), srun_ok),
            )
            db.execute(
                """INSERT INTO canvas_manual_boundaries (
                       scenario_run_id, node_id, device_id, epoch_id,
                       completed_node_ids_json, remaining_node_ids_json,
                       session_released, session_absence_sha256, boundary_digest,
                       state, paused_at, verification_digest, verified_at,
                       resume_token_sha256, token_consumed, resumed_at
                   ) VALUES (?,?,?,?,?,?,1,?,?,?,?,?,?,?,?,?)""",
                (
                    srun_ok, "mc1", "phone-a", "ep-1",
                    json.dumps(["a1"]), json.dumps(["a2"]),
                    "a" * 64, "b" * 64,
                    "resuming_remaining", wb.now(), "c" * 64, wb.now(),
                    "d" * 64, 1, wb.now(),
                ),
            )
        run_ok = self._run_worker(
            srun_ok, scn_ok, self.devs,
            lambda *_a, **_k: (0, "ok"),
            mode="selected", selected_node_ids=["a2"],
            execution_policy="strict", insert_shell=False,
        )
        self.assertEqual(run_ok["state"], "completed")
        self.assertEqual(run_ok["fitness"]["verification_status"], "checks_passed")


class TestKeystoneStepExecutionAndSchemaCache(unittest.TestCase, _KeystoneHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_wb()

    def _create_step_test(self, test_id: str, scn: dict, *, on_failure: str = "continue") -> None:
        ts = wb.now()
        step_plan = [{
            "node_id": "n1", "wave": 1, "label": "n1", "app_id": "ios_apple_maps",
            "action_id": "search_place", "device_id": "phone-a", "target_device_id": "",
            "expected_entry_state": "", "expected_end_state": "",
        }]
        with wb.transaction() as db:
            db.execute(
                "INSERT INTO scenarios(id, name, revision, seed, body, updated_at, created_at) VALUES (?,?,?,?,?,?,?)",
                (scn["id"], scn["name"], 1, 7, json.dumps(scn), ts, ts),
            )
            db.execute(
                """INSERT INTO scenario_tests
                   (id, scenario_id, scenario_revision, fingerprint, mode, status, current_step_index,
                    step_plan_json, step_results_json, observed_states_json, device_snapshots_json,
                    confirmed_real_artifacts, started_at)
                   VALUES (?,?,1,?,'step','paused',0,?,'[]','{}','{}',1,?)""",
                (test_id, scn["id"], se.scenario_fingerprint(scn), json.dumps(step_plan), ts),
            )
            db.execute(
                """INSERT INTO scenario_runs(id, scenario_id, scenario_revision, state, started_at, summary, fitness_json)
                   VALUES (?,?,1,'paused',?,'Waiting',?)""",
                (f"srun-{test_id}", scn["id"], ts, json.dumps({"execution_mode": "step", "on_failure": on_failure})),
            )

    def test_ce15_step_execution_handles_compile_value_error_cleanly(self) -> None:
        scn = _make_scenario("scn-ce15", [_make_node("n1", "phone-a", on_failure="continue")], [])
        self._create_step_test("stest-ce15", scn)
        with (
            mock.patch.object(se, "compile_node_config", side_effect=ValueError("Missing mandatory input")),
            mock.patch.object(se, "_resolve_execution_channel_and_executor",
                              return_value=({"execution_channel": "synthetic", "is_synthetic_simulation": True}, lambda *a, **k: (0, ""))),
        ):
            res = step_exec_mod._step_scenario_test(
                "stest-ce15", node_executor=lambda *a, **k: (0, ""), skip_live_check=True, devices=self.devs
            )
        self.assertEqual(res["status"], "failed")
        self.assertTrue(res["ended_at"])
        self.assertEqual(res["step_results"][0]["status"], "failed")
        self.assertIn("Missing mandatory input", res["step_results"][0]["observation"])

    def test_ce16_step_execution_all_7_uncertain_statuses_force_needs_review_under_continue(self) -> None:
        for idx, status in enumerate(sorted(EXPECTED_UNCERTAIN_STATUSES)):
            with self.subTest(status=status):
                scn = _make_scenario(f"scn-ce16-{idx}", [_make_node("n1", "phone-a", on_failure="continue")], [])
                tid = f"stest-ce16-{idx}"
                self._create_step_test(tid, scn)
                fake_cfg = self._fake_compile(scn["nodes"][0], self.devs)
                fake_res = _ExecutionResult(
                    verdict="inconclusive",
                    disposition=status,
                    message=f"uncertain {status}",
                    diagnostics={
                        "execution_stage": "post_activity",
                        "outcome_status": status,
                        "termination_reason": "",
                        "transport_failure": status == "transport_unavailable",
                        "screenshot_url": "",
                        "parameters": {},
                    },
                )
                with (
                    mock.patch.object(se, "compile_node_config", return_value=fake_cfg),
                    mock.patch.object(se, "_apply_exploratory_policy"),
                    mock.patch.object(se, "_result_for_execution", return_value=fake_res),
                    mock.patch.object(se, "_resolve_execution_channel_and_executor",
                                      return_value=({"execution_channel": "synthetic", "is_synthetic_simulation": True}, lambda *a, **k: (1, status))),
                ):
                    res = step_exec_mod._step_scenario_test(
                        tid, node_executor=lambda *a, **k: (1, status), skip_live_check=True, devices=self.devs
                    )
                self.assertEqual(res["status"], "needs_review")
                self.assertTrue(res["ended_at"])

    def test_agent_d_schema_cache_cap_and_missing_col_or_trigger_rebuild(self) -> None:
        with intv._SCHEMA_LOCK:
            intv._SCHEMA_READY_KEYS.clear()
            for i in range(256):
                intv._SCHEMA_READY_KEYS.add((f"fake-{i}.db", i, i))
            self.assertEqual(len(intv._SCHEMA_READY_KEYS), 256)
        with wb.transaction() as db:
            intv.ensure_schema(db)
            with intv._SCHEMA_LOCK:
                self.assertEqual(len(intv._SCHEMA_READY_KEYS), 1)

            for trig in ("trg_scenario_run_interventions_no_delete", "trg_scenario_run_interventions_monotonic"):
                db.execute(f"DROP TRIGGER {trig}")
                intv.ensure_schema(db)
                present = {
                    r[0] for r in db.execute(
                        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='scenario_run_interventions'"
                    ).fetchall()
                }
                self.assertIn(trig, present)

            for col in ("skip_reason", "skipped_by_node_id", "intervention_id"):
                db.execute(f"ALTER TABLE scenario_node_runs DROP COLUMN {col}")
                intv.ensure_schema(db)
                cols = {r[1] for r in db.execute("PRAGMA table_info(scenario_node_runs)").fetchall()}
                self.assertIn(col, cols)


class TestKeystoneAdmissionAndServerValidation(unittest.TestCase, _KeystoneHarnessMixin):
    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_wb()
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

    def _post(self, path: str, body: dict) -> tuple[int, dict]:
        req = Request(
            f"{self.base}{path}",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Origin": self.base,
                "Content-Type": "application/json",
                "X-PUMA-Token": srv.TOKEN,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_ce14_server_rejects_string_bool_whitespace_and_contradictory_pairs(self) -> None:
        bad_bodies = (
            {"interactive_recovery": "false"},
            {"interactive_recovery": 1},
            {"execution_policy": "   "},
            {"execution_policy": ""},
            {"execution_policy": "strict", "interactive_recovery": True},
            {"execution_policy": "best_effort", "interactive_recovery": True},
            {"execution_policy": "assisted", "interactive_recovery": False},
        )
        for ep in ("/api/scenarios/normal-approval", "/api/scenarios/test/start", "/api/scenarios/execute"):
            for payload in bad_bodies:
                with self.subTest(endpoint=ep, payload=payload):
                    code, data = self._post(ep, payload)
                    self.assertEqual(code, 400, f"{ep} accepted {payload!r}: {data}")

    def test_ce13_normal_admission_binds_execution_policy(self) -> None:
        scn = _make_scenario("scn-ce13", [_make_node("n1", "dev-p1")], [])
        phys = _make_dev("dev-p1", "Phone 1", "SER-1", origin="physical")
        fake_lock = self.data_dir / "requirements-canvas-native-win-amd64-py312.lock"
        fake_lock.write_text("lock==1.0\n", encoding="utf-8")
        req_base = {
            "confirmed_physical_artifacts": True,
            "scenario": scn,
            "checked_fingerprint": "b" * 64,
            "mode": "complete",
            "iterations": 1,
        }
        with (
            mock.patch.object(wb, "PROJECT", self.data_dir),
            mock.patch.object(wb, "require_qualified_physical_transport"),
            mock.patch.object(wb, "devices", return_value=[phys]),
            mock.patch.object(se, "get_scenario", return_value=scn),
            mock.patch.object(se, "_grant_binding", return_value=("grant-1", {})),
            mock.patch.object(normal_admission, "require_current_pledge", return_value="pledge-1"),
            mock.patch("puma_canvas.normal_bench.load_profile", side_effect=PermissionError("no bench")),
        ):
            tok_strict = normal_admission.issue({**req_base, "execution_policy": "strict"})
            with self.assertRaises(PermissionError):
                normal_admission.consume_execution_scope_v2({
                    **req_base,
                    "execution_policy": "best_effort",
                    "normal_approval": tok_strict,
                })

            tok_omitted = normal_admission.issue(req_base)
            normal_admission.consume_execution_scope_v2({
                **req_base,
                "execution_policy": "strict",
                "normal_approval": tok_omitted,
            })

            tok_assisted = normal_admission.issue({**req_base, "execution_policy": "assisted"})
            normal_admission.consume_execution_scope_v2({
                **req_base,
                "interactive_recovery": True,
                "normal_approval": tok_assisted,
            })


class TestKeystoneFinalDefectClosure(unittest.TestCase, _KeystoneHarnessMixin):
    """Targeted regression coverage for KEY-L02, KEY-L03, KEY-L05 Site A, and KEY-L06."""

    def setUp(self) -> None:
        self.data_dir, self.devs = self._setup_wb()

    def _run_with_custom_result(
        self,
        srun_id: str,
        scn: dict,
        exec_fn,
        result_fn,
        *,
        execution_policy: str = "strict",
        insert_shell: bool = True,
    ) -> dict:
        if insert_shell:
            self._insert_run_shell(srun_id, scn, execution_policy=execution_policy)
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

        with (
            mock.patch.object(action_catalog, "definitions", return_value=TEST_DEFS),
            mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
            mock.patch.object(se, "compile_node_config", side_effect=lambda n, *a, **kw: self._fake_compile(n, self.devs)),
            mock.patch.object(se, "_result_for_execution", side_effect=result_fn),
            mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
            mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
            mock.patch.object(wb, "devices", return_value=list(self.devs.values())),
        ):
            sched_mod._execute_scenario_worker(
                srun_id,
                scn,
                stop,
                node_executor=exec_fn,
                mode="complete",
                iterations=1,
                devices=self.devs,
                skip_live_check=True,
                execution_policy=execution_policy,
            )
        return se.get_scenario_run(srun_id)

    def _forensic_error_router(self, _out, node, _cfg, _dev, _ser, _prov, rc, _log, _ms, **_kw):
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
                    "termination_reason": "",
                    "transport_failure": False,
                    "retry_eligible": False,
                    "exception_type": "",
                    "exception_message": "",
                    "parameters": dict(node.get("inputs") or {}),
                },
                run_id=f"run-{did}-{nid}",
            )
        return _ExecutionResult(
            verdict="failed",
            disposition="post_activity_error",
            message="Post-activity forensic extraction error",
            diagnostics={
                "execution_stage": "post_activity",
                "outcome_status": "post_activity_error",
                "termination_reason": "",
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "ForensicError",
                "exception_message": "Post-activity forensic extraction failed",
                "parameters": dict(node.get("inputs") or {}),
            },
            run_id=f"run-{did}-{nid}",
        )

    def test_key_l02_post_activity_forensic_error_inconclusive_across_all_policies_and_site_a_app_name(self) -> None:
        # 1. strict and best_effort + KEY-L05 Site A app_name check
        for policy in ("strict", "best_effort"):
            with self.subTest(policy=policy):
                scn = _make_scenario(
                    f"scn-l02-{policy}",
                    [
                        _make_node("a", "phone-a", on_failure="continue"),
                        _make_node("b", "phone-a", on_failure="stop"),
                    ],
                    [{"id": "e1", "from": "a", "to": "b", "condition": "always"}],
                )
                srun_id = f"srun-l02-{policy[:4]}"
                calls: list[str] = []
                eval_app_names: list[str] = []
                orig_eval = sched_mod._evaluate_step_policy_outcome

                def spy_eval(*args, **kwargs):
                    eval_app_names.append(str(kwargs.get("app_name") or ""))
                    return orig_eval(*args, **kwargs)

                def exec_fn(cfg, *_a, **_k):
                    nid = cfg["provenance"]["node_id"]
                    calls.append(nid)
                    return (1, "forensic error") if nid == "a" else (0, "ok")

                with mock.patch.object(sched_mod, "_evaluate_step_policy_outcome", side_effect=spy_eval):
                    run = self._run_with_custom_result(
                        srun_id, scn, exec_fn, self._forensic_error_router, execution_policy=policy,
                    )
                self.assertEqual(calls, ["a"])
                self.assertTrue(eval_app_names)
                self.assertTrue(all(name == "Apple Maps" for name in eval_app_names), eval_app_names)
                self.assertEqual(run["nodes"]["a"]["state"], "inconclusive")
                self.assertEqual(run["nodes"]["b"]["state"], "skipped")
                self.assertEqual(run["state"], "completed_with_review")
                self.assertEqual(run["fitness"]["verification_status"], "needs_review")
                if policy == "best_effort":
                    self.assertEqual(run["fitness"]["best_effort_halted_reasons"]["a"], "uncertain_physical_effect")
                j_entries = [
                    e for e in journal_store.list_entries(scenario_run_id=srun_id)["entries"]
                    if e["node_id"] == "a"
                ]
                self.assertTrue(j_entries)
                self.assertEqual(j_entries[0]["run_outcome"], "uncertain")

        # 2. assisted + stop_run
        scn_ast = _make_scenario(
            "scn-l02-assisted",
            [
                _make_node("a", "phone-a", on_failure="continue"),
                _make_node("b", "phone-a", on_failure="stop"),
            ],
            [{"id": "e1", "from": "a", "to": "b", "condition": "always"}],
        )
        srun_ast = "srun-l02-ast01"
        self._insert_run_shell(srun_ast, scn_ast, execution_policy="assisted")
        run_box: dict[str, dict] = {}
        ast_calls: list[str] = []

        def exec_ast(cfg, *_a, **_k):
            nid = cfg["provenance"]["node_id"]
            ast_calls.append(nid)
            return 1, "forensic error"

        t = threading.Thread(
            target=lambda: run_box.setdefault(
                "res",
                self._run_with_custom_result(
                    srun_ast, scn_ast, exec_ast, self._forensic_error_router,
                    execution_policy="assisted", insert_shell=False,
                ),
            ),
            daemon=True,
        )
        t.start()
        self.addCleanup(lambda: (intv.wake_run_waiters(srun_ast, reason="cancelled"), t.join(timeout=5)))
        pending = None
        for _ in range(100):
            st = intv.get_run_intervention_state(srun_ast)
            if st["pending"] is not None:
                pending = st["pending"]
                break
            threading.Event().wait(0.05)
        self.assertIsNotNone(pending)
        self.assertTrue(pending["uncertain_physical_effect"])
        self.assertNotIn("retry_step", pending["allowed_decisions"])
        self.assertNotIn("assisted_execute", pending["allowed_decisions"])
        with wb.transaction() as db:
            full = intv.list_interventions(db, srun_ast, include_live_token=True)[0]
        with self.assertRaises(wb.ConflictError):
            intv.decide_intervention(srun_ast, {
                "intervention_id": full["intervention_id"],
                "decision_token": full["decision_token"],
                "decision": "retry_step",
                "operator": "Op L02",
            })
        intv.decide_intervention(srun_ast, {
            "intervention_id": full["intervention_id"],
            "decision_token": full["decision_token"],
            "decision": "stop_run",
            "operator": "Op L02",
            "note": "Stop uncertain forensic error",
        })
        t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(ast_calls, ["a"])
        self.assertEqual(run_box["res"]["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run_box["res"]["nodes"]["b"]["state"], "cancelled")
        self.assertEqual(run_box["res"]["state"], "completed_with_review")
        self.assertEqual(run_box["res"]["fitness"]["verification_status"], "needs_review")
        with wb.transaction() as db:
            row_a = db.execute(
                "SELECT state FROM scenario_node_runs WHERE scenario_run_id=? AND node_id='a'",
                (srun_ast,),
            ).fetchone()
        self.assertEqual(row_a["state"], "inconclusive")

    def test_key_l02_deterministic_activity_failed_assertion_stays_failed_under_strict(self) -> None:
        def make_router(*, uncertain_flag: bool = False, transport_flag: bool = False):
            def _router(_out, node, _cfg, _dev, _ser, _prov, _rc, _log, _ms, **_kw):
                return _ExecutionResult(
                    verdict="failed",
                    disposition="activity_failed",
                    message="Post-condition assertion failed",
                    diagnostics={
                        "execution_stage": "activity_observed_completed",
                        "outcome_status": "activity_failed",
                        "termination_reason": "",
                        "transport_failure": transport_flag,
                        "uncertain_physical_effect": uncertain_flag,
                        "retry_eligible": False,
                        "exception_type": "AssertionError",
                        "exception_message": "Expected screen banner missing",
                        "parameters": dict(node.get("inputs") or {}),
                    },
                    run_id="",
                )
            return _router

        scn = _make_scenario(
            "scn-l02-assert",
            [_make_node("a", "phone-a", on_failure="stop"), _make_node("b", "phone-a", on_failure="stop")],
            [{"id": "e1", "from": "a", "to": "b", "condition": "always"}],
        )
        run_det = self._run_with_custom_result(
            "srun-l02-det", scn, lambda *_a, **_k: (1, "boom"), make_router(), execution_policy="strict",
        )
        self.assertEqual(run_det["nodes"]["a"]["state"], "failed")
        self.assertEqual(run_det["nodes"]["b"]["state"], "skipped")
        self.assertEqual(run_det["state"], "failed")

        run_unc = self._run_with_custom_result(
            "srun-l02-uncf", scn, lambda *_a, **_k: (1, "boom"),
            make_router(uncertain_flag=True), execution_policy="strict",
        )
        self.assertEqual(run_unc["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run_unc["state"], "completed_with_review")

        run_tr = self._run_with_custom_result(
            "srun-l02-trf", scn, lambda *_a, **_k: (1, "boom"),
            make_router(transport_flag=True), execution_policy="strict",
        )
        self.assertEqual(run_tr["nodes"]["a"]["state"], "inconclusive")
        self.assertEqual(run_tr["state"], "completed_with_review")

    def test_key_l03_rejects_malformed_defaults_policy_and_halt_all_phones_preserving_legacy(self) -> None:
        bad_policies = ("", "   ", 123, True, False, "invalid_policy", [], {})
        bad_bools = ("true", "false", 1, 0, [], {})

        for bad_ep in bad_policies:
            with self.subTest(bad_ep=bad_ep):
                with self.assertRaises(ValueError):
                    models_mod.normalize_scenario({
                        "id": "scn-l03-bad-ep",
                        "defaults": {"execution_policy": bad_ep},
                        "nodes": [],
                        "edges": [],
                    })
                with self.assertRaises(ValueError):
                    intv.parse_execution_policy_request({}, defaults={"execution_policy": bad_ep})
                with self.assertRaises(ValueError):
                    intv.parse_execution_policy_request(
                        {"execution_policy": "strict"},
                        defaults={"execution_policy": bad_ep},
                    )
                with self.assertRaises(ValueError):
                    intv.resolve_execution_policy(scenario_defaults={"execution_policy": bad_ep})
                with self.assertRaises(ValueError):
                    intv.resolve_execution_policy(execution_policy=bad_ep)

        for bad_b in bad_bools:
            with self.subTest(bad_bool=bad_b):
                with self.assertRaises(ValueError):
                    models_mod.normalize_scenario({
                        "id": "scn-l03-bad-hap",
                        "halt_all_phones": bad_b,
                        "nodes": [],
                        "edges": [],
                    })
                with self.assertRaises(ValueError):
                    intv.resolve_execution_policy(interactive_recovery=bad_b)

        # Valid legacy scenarios (omitted or None) stay unchanged with identical fingerprints.
        omitted = models_mod.normalize_scenario({
            "id": "scn-l03-legacy",
            "name": "Legacy",
            "nodes": [_make_node("a", "phone-a")],
            "edges": [],
        })
        explicit_none = models_mod.normalize_scenario({
            "id": "scn-l03-legacy",
            "name": "Legacy",
            "defaults": {"execution_policy": None},
            "halt_all_phones": None,
            "nodes": [_make_node("a", "phone-a")],
            "edges": [],
        })
        explicit_false = models_mod.normalize_scenario({
            "id": "scn-l03-legacy",
            "name": "Legacy",
            "halt_all_phones": False,
            "nodes": [_make_node("a", "phone-a")],
            "edges": [],
        })
        self.assertNotIn("execution_policy", omitted["defaults"])
        self.assertNotIn("halt_all_phones", omitted)
        self.assertEqual(omitted, explicit_none)
        self.assertEqual(omitted, explicit_false)
        self.assertEqual(se.scenario_fingerprint(omitted), se.scenario_fingerprint(explicit_none))
        self.assertEqual(se.scenario_fingerprint(omitted), se.scenario_fingerprint(explicit_false))
        self.assertEqual(intv.parse_execution_policy_request({}, defaults={"execution_policy": None}), ("strict", False))
        self.assertEqual(intv.resolve_execution_policy(scenario_defaults={"execution_policy": None}), "strict")

    def test_key_l06_prior_hard_blocked_reason_preserved_across_manual_substitute_skip_and_exports(self) -> None:
        import csv
        import io
        import zipfile
        from openpyxl import load_workbook
        import export as export_mod

        # Case A: manual_substitute(observed) continues downstream and preserves prior_hard_blocked_reason.
        scn_sub = _make_scenario(
            "scn-l06-sub",
            [
                _make_node("a", "phone-a", on_failure="stop"),
                _make_node("b", "phone-a", on_failure="stop"),
            ],
            [{"id": "e1", "from": "a", "to": "b", "condition": "always"}],
        )
        srun_sub = "srun-l06-sub01"
        self._insert_run_shell(srun_sub, scn_sub, execution_policy="assisted")
        sub_box: dict[str, dict] = {}
        sub_calls: list[str] = []

        def exec_sub(cfg, *_a, **_k):
            nid = cfg["provenance"]["node_id"]
            sub_calls.append(nid)
            return (1, "forensic error") if nid == "a" else (0, "ok")

        t_sub = threading.Thread(
            target=lambda: sub_box.setdefault(
                "res",
                self._run_with_custom_result(
                    srun_sub, scn_sub, exec_sub, self._forensic_error_router,
                    execution_policy="assisted", insert_shell=False,
                ),
            ),
            daemon=True,
        )
        t_sub.start()
        self.addCleanup(lambda: (intv.wake_run_waiters(srun_sub, reason="cancelled"), t_sub.join(timeout=5)))
        pending = None
        for _ in range(100):
            st = intv.get_run_intervention_state(srun_sub)
            if st["pending"] is not None:
                pending = st["pending"]
                break
            threading.Event().wait(0.05)
        self.assertIsNotNone(pending)
        with wb.transaction() as db:
            full = intv.list_interventions(db, srun_sub, include_live_token=True)[0]
        self.assertEqual(full["technical_details"].get("prior_hard_blocked_reason"), "uncertain_physical_effect")
        intv.decide_intervention(srun_sub, {
            "intervention_id": full["intervention_id"],
            "decision_token": full["decision_token"],
            "decision": "manual_substitute",
            "outcome": "observed",
            "operator": "Op L06",
            "note": "Observed expected card directly on device screen",
        })
        t_sub.join(timeout=10)
        self.assertFalse(t_sub.is_alive())
        run_sub = sub_box["res"]
        self.assertEqual(sub_calls, ["a", "b"], "manual_substitute(observed) must permit downstream continuation")
        self.assertEqual(run_sub["nodes"]["b"]["state"], "passed")
        self.assertEqual(run_sub["fitness"]["intervention_node_meta"]["a"]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        sub_att = [
            x for x in run_sub["fitness"]["attempt_history"]
            if x.get("node_id") == "a" and x.get("intervention_kind") == "manual_substitution"
        ]
        self.assertTrue(sub_att)
        self.assertEqual(sub_att[0]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        j_sub_entries = [
            e for e in journal_store.list_entries(scenario_run_id=srun_sub)["entries"]
            if e.get("intervention_kind") == "manual_substitution"
        ]
        self.assertEqual(len(j_sub_entries), 1)
        self.assertEqual(j_sub_entries[0]["intervention"]["prior_hard_blocked_reason"], "uncertain_physical_effect")

        # Case B: skip_with_dependents preserves prior_hard_blocked_reason on skipped step and dependent.
        scn_sk = _make_scenario(
            "scn-l06-skip",
            [
                _make_node("a", "phone-a", on_failure="stop"),
                _make_node("b", "phone-a", on_failure="stop"),
            ],
            [{"id": "e1", "from": "a", "to": "b", "condition": "always"}],
        )
        srun_sk = "srun-l06-sk01"
        self._insert_run_shell(srun_sk, scn_sk, execution_policy="assisted")
        sk_box: dict[str, dict] = {}
        t_sk = threading.Thread(
            target=lambda: sk_box.setdefault(
                "res",
                self._run_with_custom_result(
                    srun_sk, scn_sk, lambda *_a, **_k: (1, "forensic error"), self._forensic_error_router,
                    execution_policy="assisted", insert_shell=False,
                ),
            ),
            daemon=True,
        )
        t_sk.start()
        self.addCleanup(lambda: (intv.wake_run_waiters(srun_sk, reason="cancelled"), t_sk.join(timeout=5)))
        pending_sk = None
        for _ in range(100):
            st = intv.get_run_intervention_state(srun_sk)
            if st["pending"] is not None:
                pending_sk = st["pending"]
                break
            threading.Event().wait(0.05)
        self.assertIsNotNone(pending_sk)
        with wb.transaction() as db:
            full_sk = intv.list_interventions(db, srun_sk, include_live_token=True)[0]
        intv.decide_intervention(srun_sk, {
            "intervention_id": full_sk["intervention_id"],
            "decision_token": full_sk["decision_token"],
            "decision": "skip_with_dependents",
            "confirmed_blast_radius_node_ids": ["b"],
            "operator": "Op L06",
            "note": "Skipping uncertain step and dependent",
        })
        t_sk.join(timeout=10)
        self.assertFalse(t_sk.is_alive())
        run_sk = sk_box["res"]
        self.assertEqual(run_sk["nodes"]["a"]["state"], "skipped")
        self.assertEqual(run_sk["nodes"]["b"]["state"], "skipped")
        self.assertEqual(run_sk["fitness"]["intervention_node_meta"]["a"]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        self.assertEqual(run_sk["fitness"]["intervention_node_meta"]["b"]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        sk_att_a = [x for x in run_sk["fitness"]["attempt_history"] if x.get("node_id") == "a" and x.get("intervention_kind") == "operator_skipped"]
        sk_att_b = [x for x in run_sk["fitness"]["attempt_history"] if x.get("node_id") == "b" and x.get("intervention_kind") == "dependency_skipped"]
        self.assertEqual(sk_att_a[0]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        self.assertEqual(sk_att_b[0]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        j_sk_entries = journal_store.list_entries(scenario_run_id=srun_sk)["entries"]
        j_op_sk = [e for e in j_sk_entries if e.get("intervention_kind") == "operator_skipped"]
        j_dep_sk = [e for e in j_sk_entries if e.get("intervention_kind") == "dependency_skipped"]
        self.assertEqual(j_op_sk[0]["intervention"]["prior_hard_blocked_reason"], "uncertain_physical_effect")
        self.assertEqual(j_dep_sk[0]["intervention"]["prior_hard_blocked_reason"], "uncertain_physical_effect")

        # Verify Journal export package across CSV / interventions.csv / JSONL / manifest / JSON-LD / HTML / XLSX.
        _fn, _mime, pkg_bytes = export_mod.export_journal_bundle(scope="all_phones", formats=["package"])
        with zipfile.ZipFile(io.BytesIO(pkg_bytes), "r") as zf:
            csv_rows = list(csv.DictReader(io.StringIO(zf.read("journal.csv").decode("utf-8-sig"))))
            int_csv_rows = list(csv.DictReader(io.StringIO(zf.read("interventions.csv").decode("utf-8-sig"))))
            jsonl_rows = [json.loads(ln) for ln in zf.read("journal.jsonl").decode("utf-8").splitlines() if ln.strip()]
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            jsonld = json.loads(zf.read("gtd-provenance.jsonld").decode("utf-8"))
            dossier_html = zf.read("gtd-dossier.html").decode("utf-8")
            open_first_html = zf.read("OPEN-FIRST.html").decode("utf-8")
            book = load_workbook(io.BytesIO(zf.read("journal.xlsx")), data_only=False)

        sub_je_id = j_sub_entries[0]["id"]
        op_sk_je_id = j_op_sk[0]["id"]
        for eid in (sub_je_id, op_sk_je_id):
            self.assertEqual(next(r for r in csv_rows if r["Entry ID"] == eid)["Prior Hard Blocked Reason"], "uncertain_physical_effect")
            self.assertEqual(next(r for r in int_csv_rows if r["Entry ID"] == eid)["Prior Hard Blocked Reason"], "uncertain_physical_effect")
            self.assertEqual(next(r for r in jsonl_rows if r["id"] == eid)["prior_hard_blocked_reason"], "uncertain_physical_effect")
            self.assertEqual(next(r for r in manifest["entries"] if r["id"] == eid)["prior_hard_blocked_reason"], "uncertain_physical_effect")
            ld_node = next(n for n in jsonld["@graph"] if n.get("puma:entryId") == eid)
            self.assertEqual(ld_node["puma:priorHardBlockedReason"], "uncertain_physical_effect")

        self.assertIn("uncertain_physical_effect", dossier_html)
        import inspect
        self.assertNotIn("\u2014", inspect.getsource(export_mod._render_journal_gtd_dossier_html))
        self.assertIn("uncertain_physical_effect", open_first_html)
        for sheet_name in ("Journal Activities", "Interventions"):
            ws = book[sheet_name]
            hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
            self.assertIn("Prior Hard Blocked Reason", hdrs)
            col_idx = hdrs.index("Prior Hard Blocked Reason") + 1
            col_vals = [ws.cell(r, col_idx).value for r in range(5, ws.max_row + 1)]
            self.assertIn("uncertain_physical_effect", col_vals)

        # Verify scenario run export bundle as well.
        _sfn, _smime, scn_pkg = export_mod.make_scenario_run_export_bundle(
            srun_sub, ["package", "html_dossier", "jsonld"],
        )
        with zipfile.ZipFile(io.BytesIO(scn_pkg), "r") as zf:
            scn_int_csv = list(csv.DictReader(io.StringIO(zf.read("interventions.csv").decode("utf-8-sig"))))
            self.assertTrue(any(r["Prior Hard Blocked Reason"] == "uncertain_physical_effect" for r in scn_int_csv))
            scn_ld = json.loads(zf.read("gtd-provenance.jsonld").decode("utf-8"))
            self.assertTrue(any(n.get("puma:priorHardBlockedReason") == "uncertain_physical_effect" for n in scn_ld["@graph"]))
            scn_book = load_workbook(io.BytesIO(zf.read("execution-report.xlsx")), data_only=False)
            ws_scn_iv = scn_book["Interventions"]
            scn_iv_hdrs = [ws_scn_iv.cell(4, c).value for c in range(1, ws_scn_iv.max_column + 1)]
            self.assertIn("Prior hard blocked reason", scn_iv_hdrs)


if __name__ == "__main__":
    unittest.main()
