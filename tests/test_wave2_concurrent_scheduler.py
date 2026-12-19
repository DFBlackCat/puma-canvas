"""Wave 2 unit/integration tests for event-driven DAG scheduler, timing, and run history."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import action_catalog
import scenario_engine as se
import workbench as wb
from puma_canvas.engine.parallel_timing import compare_intervals
from puma_canvas.engine.result_recording import _ExecutionResult
from puma_canvas.engine.run_history import get_scenario_run, list_all_scenario_runs
from puma_canvas.engine.scheduler import _execute_scenario_worker


def _make_dev(dev_id: str, alias: str, serial: str) -> dict:
    return {
        "id": dev_id,
        "alias": alias,
        "serial": serial,
        "state": "device",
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
    label: str | None = None,
    on_failure: str = "stop",
    max_attempts: int = 1,
    backoff_ms: int = 0,
    kind: str = "action",
) -> dict:
    return {
        "id": node_id,
        "kind": kind,
        "app_id": "test_app",
        "action_id": "do_work",
        "label": label or node_id,
        "device_id": dev_id,
        "target_device_id": "",
        "inputs": {},
        "session_inputs": {},
        "overrides": [],
        "timing": {"delay_before_ms": 0, "timeout_s": 30},
        "preconditions": {"require_app_version": False, "require_logged_in": False},
        "assertions": {"check": "manual", "target": "", "expected": ""},
        "retry": {"max_attempts": max_attempts, "backoff_ms": backoff_ms},
        "repeat": {"count": 1, "delay_ms": 0},
        "on_failure": on_failure,
        "ground_truth": {"capture_screenshot": False, "record_gtl": False, "tag": ""},
        "advanced": {},
        "control": {},
    }


class _LegacyStop(se.ExecutionStop):
    """ExecutionStop without per-device block_device_transport (fallback path)."""


class _ScopedStop(se.ExecutionStop):
    """ExecutionStop exposing Wave 2 block_device_transport(did)."""

    def __init__(self) -> None:
        super().__init__()
        self.blocked_devices: list[str] = []

    def block_device_transport(self, device_id: str) -> None:
        with self.dispatch_lock:
            self.blocked_devices.append(device_id)


def _interval(scope: str, sess: str, endp: str, started_ns: int, returned_ns: int) -> dict:
    return {
        "scope": scope,
        "session_sha256": sess * 64,
        "endpoint_sha256": endp * 64,
        "started_ns": started_ns,
        "returned_ns": returned_ns,
        "start_event_sha256": "e" * 64,
        "return_event_sha256": "f" * 64,
        "ledger_head_sha256": "d" * 64,
    }


class _SchedulerHarnessMixin:
    def _setup_temp_workbench(self) -> tuple[Path, dict[str, dict]]:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        patch_data = mock.patch.object(wb, "DATA", data_dir)
        patch_data.start()
        self.addCleanup(patch_data.stop)
        wb.setup()
        devs = {
            "phone-a": _make_dev("phone-a", "Phone A", "SYNTH-A"),
            "phone-b": _make_dev("phone-b", "Phone B", "SYNTH-B"),
            "phone-c": _make_dev("phone-c", "Phone C", "SYNTH-C"),
        }
        return data_dir, devs

    def _insert_run_shell(self, srun_id: str, scn: dict, *, init_fit: dict | None = None) -> None:
        ts = wb.now()
        with wb.transaction() as db:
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
                (srun_id, scn["id"], scn["revision"], ts, json.dumps(init_fit or {})),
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
        result_fn,
        *,
        cancel_event=None,
        on_update_db=None,
    ) -> tuple[dict, dict, list[dict]]:
        self._insert_run_shell(srun_id, scn)
        stop = cancel_event or _LegacyStop()

        def fake_resolve(node, _scn, _devs, defs=None):
            return {
                "policies": {
                    "delay_before_ms": 0,
                    "timeout_s": 30,
                    "max_attempts": int((node.get("retry") or {}).get("max_attempts") or 1),
                    "backoff_ms": int((node.get("retry") or {}).get("backoff_ms") or 0),
                    "on_failure": str(node.get("on_failure") or "stop"),
                }
            }

        def fake_compile(node, _scn, _devs, _seq, **_kw):
            return {
                "id": "test_app",
                "name": "Test App",
                "package": "test.app",
                "version": "1.0.0",
                "commit": "a" * 40,
                "execution_channel": "synthetic",
                "steps": [{"action": node["action_id"], "arguments": {}}],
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

        real_update_db = se._update_node_db

        def wrapped_update_db(*args, **kwargs):
            res = real_update_db(*args, **kwargs)
            if on_update_db is not None:
                on_update_db(*args, **kwargs)
            return res

        with (
            mock.patch.object(action_catalog, "definitions", return_value={"test_app": {"id": "test_app", "actions": []}}),
            mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
            mock.patch.object(se, "compile_node_config", side_effect=fake_compile),
            mock.patch.object(se, "_result_for_execution", side_effect=result_fn),
            mock.patch.object(se, "_update_node_db", side_effect=wrapped_update_db),
            mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
            mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
            mock.patch.object(wb, "devices", return_value=list(devs.values())),
        ):
            _execute_scenario_worker(
                srun_id, scn, stop, node_executor=exec_fn, devices=devs, skip_live_check=True,
            )

        with wb.transaction() as db:
            run_row = dict(db.execute("SELECT * FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone())
            node_rows = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM scenario_node_runs WHERE scenario_run_id = ? ORDER BY node_id", (srun_id,)
                ).fetchall()
            ]
        return run_row, json.loads(run_row["fitness_json"] or "{}"), node_rows


def _pass_result(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, *, cancelled, termination_reason=""):
    nid = node["id"]
    did = node["device_id"]
    if rc == 0:
        return _ExecutionResult(
            verdict="passed",
            disposition="reported_result",
            message=f"{nid} ok",
            diagnostics={
                "execution_stage": "activity_returned",
                "outcome_status": "reported_result",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "",
                "exception_message": "",
                "parameters": {},
            },
            run_id=f"run-{did}-{nid}",
        )
    if out_log.startswith("UNCERTAIN:"):
        return _ExecutionResult(
            verdict="inconclusive",
            disposition="uncertain_outcome",
            message=out_log,
            diagnostics={
                "execution_stage": "activity_attempted",
                "outcome_status": "uncertain_outcome",
                "termination_reason": termination_reason,
                "transport_failure": False,
                "retry_eligible": False,
                "exception_type": "RuntimeError",
                "exception_message": out_log,
                "parameters": {},
            },
            run_id=f"run-{did}-{nid}",
        )
    if out_log.startswith("TRANSPORT:"):
        return _ExecutionResult(
            verdict="inconclusive",
            disposition="transport_unavailable",
            message=out_log,
            diagnostics={
                "execution_stage": "pre_activity_not_started",
                "outcome_status": "transport_unavailable",
                "termination_reason": termination_reason,
                "transport_failure": True,
                "retry_eligible": False,
                "exception_type": "ConnectionError",
                "exception_message": out_log,
                "parameters": {},
            },
            run_id="",
        )
    return _ExecutionResult(
        verdict="failed",
        disposition="reported_result",
        message=out_log or f"{nid} failed",
        diagnostics={
            "execution_stage": "activity_returned",
            "outcome_status": "reported_result",
            "termination_reason": termination_reason,
            "transport_failure": False,
            "retry_eligible": False,
            "exception_type": "AssertionError",
            "exception_message": out_log or f"{nid} failed",
            "parameters": {},
        },
        run_id=f"run-{did}-{nid}",
    )


class TestConcurrentDagScheduler(unittest.TestCase, _SchedulerHarnessMixin):
    def test_independent_phone_b_chain_completes_while_phone_a_is_slow(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-overlap",
            "name": "Overlap Test",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a"),
                _make_node("B1", "phone-b"),
                _make_node("B2", "phone-b"),
            ],
            "edges": [{"id": "e1", "from": "B1", "to": "B2", "condition": "on_success"}],
        }
        b2_finished = threading.Event()
        events: list[str] = []
        ev_lock = threading.Lock()

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            with ev_lock:
                events.append(f"start:{nid}")
            if nid == "A1":
                released = b2_finished.wait(timeout=5.0)
                assert released, "Wave barrier detected: B2 could not complete while A1 was running!"
            with ev_lock:
                events.append(f"end:{nid}")
            if nid == "B2":
                b2_finished.set()
            return 0, f"{nid} done"

        run_row, fitness, node_rows = self._run_worker("srun-000000000001", scn, devs, exec_fn, _pass_result)
        self.assertEqual(run_row["state"], "completed")
        self.assertLess(events.index("end:B2"), events.index("end:A1"))
        self.assertLess(events.index("end:B1"), events.index("start:B2"))
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows}, {"A1": "passed", "B1": "passed", "B2": "passed"})
        pds = fitness["per_device_summary"]
        self.assertEqual(set(pds.keys()), {"phone-a", "phone-b"})
        self.assertEqual(pds["phone-a"]["node_ids"], ["A1"])
        self.assertEqual(pds["phone-b"]["node_ids"], ["B1", "B2"])
        self.assertEqual(pds["phone-a"]["run_ids"], ["run-phone-a-A1"])
        self.assertEqual(pds["phone-b"]["run_ids"], ["run-phone-b-B1", "run-phone-b-B2"])
        self.assertEqual(len(pds["phone-a"]["receipt_ids"]), 1)
        self.assertEqual(len(pds["phone-b"]["receipt_ids"]), 2)
        self.assertFalse(pds["phone-a"]["transport_failed"])
        self.assertFalse(pds["phone-b"]["transport_failed"])
        self.assertEqual(pds["phone-a"]["halted_reason"], "")
        self.assertEqual(pds["phone-b"]["halted_reason"], "")
        for att in fitness["attempt_history"]:
            self.assertIn(att["device_id"], {"phone-a", "phone-b"})

    def test_cross_role_edge_strictly_orders_b2_after_a1_while_b1_overlaps_a1(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-cross",
            "name": "Cross Role Order",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a"),
                _make_node("B1", "phone-b"),
                _make_node("B2", "phone-b"),
            ],
            "edges": [
                {"id": "e1", "from": "B1", "to": "B2", "condition": "on_success"},
                {"id": "e2", "from": "A1", "to": "B2", "condition": "on_success"},
            ],
        }
        b1_done = threading.Event()
        events: list[str] = []
        ev_lock = threading.Lock()

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            with ev_lock:
                events.append(f"start:{nid}")
            if nid == "A1":
                assert b1_done.wait(timeout=5.0), "B1 should overlap and finish before A1 releases"
            with ev_lock:
                events.append(f"end:{nid}")
            if nid == "B1":
                b1_done.set()
            return 0, f"{nid} ok"

        run_row, _fitness, node_rows = self._run_worker("srun-000000000002", scn, devs, exec_fn, _pass_result)
        self.assertEqual(run_row["state"], "completed")
        self.assertLess(events.index("end:B1"), events.index("end:A1"))
        self.assertLess(events.index("end:A1"), events.index("start:B2"))
        self.assertLess(events.index("end:B1"), events.index("start:B2"))
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows}, {"A1": "passed", "B1": "passed", "B2": "passed"})

    def test_and_join_skips_when_any_required_predecessor_fails(self) -> None:
        for cond, fail_policy in [("on_success", "stop"), ("on_success", "continue"), ("always", "stop")]:
            with self.subTest(condition=cond, on_failure=fail_policy):
                _, devs = self._setup_temp_workbench()
                scn = {
                    "id": f"scn-and-{cond}-{fail_policy}",
                    "name": "AND Join",
                    "revision": 1,
                    "seed": 1,
                    "defaults": {"on_failure": "stop"},
                    "nodes": [
                        _make_node("A1", "phone-a", on_failure=fail_policy),
                        _make_node("B1", "phone-b", on_failure="stop"),
                        _make_node("C", "phone-c", on_failure="stop"),
                    ],
                    "edges": [
                        {"id": "e1", "from": "A1", "to": "C", "condition": cond},
                        {"id": "e2", "from": "B1", "to": "C", "condition": cond},
                    ],
                }
                executed: list[str] = []

                def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
                    nid = cfg["provenance"]["node_id"]
                    executed.append(nid)
                    return (1, "boom") if nid == "A1" else (0, "ok")

                run_row, fitness, node_rows = self._run_worker("srun-000000000003", scn, devs, exec_fn, _pass_result)
                states = {r["node_id"]: r["state"] for r in node_rows}
                self.assertEqual(states, {"A1": "failed", "B1": "passed", "C": "skipped"})
                self.assertNotIn("C", executed)
                self.assertEqual(run_row["state"], "failed")
                c_att = [a for a in fitness["attempt_history"] if a["node_id"] == "C"]
                self.assertEqual(c_att[0]["stage"], "predecessor_gate")
                self.assertEqual(c_att[0]["termination_reason"], "predecessor_not_met")

    def test_and_join_if_contains_rejects_uncertain_outcome_and_on_failure_fallback(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-if-contains-uncertain",
            "name": "if_contains Uncertain",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="continue"),
                _make_node("B1", "phone-b", on_failure="stop"),
                _make_node("C", "phone-c", on_failure="stop"),
            ],
            "edges": [
                {"id": "e1", "from": "A1", "to": "C", "condition": "if_contains:may"},
                {"id": "e2", "from": "B1", "to": "C", "condition": "on_success"},
            ],
        }
        executed: list[str] = []

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            executed.append(nid)
            return (1, "UNCERTAIN: may have happened") if nid == "A1" else (0, "ok")

        _run_row, _fit, node_rows = self._run_worker("srun-000000000004", scn, devs, exec_fn, _pass_result)
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows}, {"A1": "inconclusive", "B1": "passed", "C": "skipped"})
        self.assertNotIn("C", executed)

        # Explicit on_failure fallback merge diamond: A1 --on_success--> B1 --on_success--> R, A1 --on_failure--> R
        _, devs2 = self._setup_temp_workbench()
        scn_fb = {
            "id": "scn-fallback",
            "name": "Fallback Merge",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="continue"),
                _make_node("B1", "phone-b", on_failure="stop"),
                _make_node("R", "phone-c", on_failure="stop"),
            ],
            "edges": [
                {"id": "e1", "from": "A1", "to": "B1", "condition": "on_success"},
                {"id": "e2", "from": "B1", "to": "R", "condition": "on_success"},
                {"id": "e3", "from": "A1", "to": "R", "condition": "on_failure"},
            ],
        }
        executed_fb: list[str] = []

        def exec_fb(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            executed_fb.append(nid)
            return (1, "failed softly") if nid == "A1" else (0, "recovered")

        _run_row2, _fit2, node_rows2 = self._run_worker("srun-000000000005", scn_fb, devs2, exec_fb, _pass_result)
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows2}, {"A1": "failed", "B1": "skipped", "R": "passed"})
        self.assertEqual(set(executed_fb), {"A1", "R"})

    def test_mixed_required_and_failure_edges_deterministic(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-mixed-join",
            "name": "Mixed Join",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="continue"),
                _make_node("B1", "phone-b", on_failure="continue"),
                _make_node("C", "phone-c", on_failure="stop"),
            ],
            "edges": [
                {"id": "e1", "from": "A1", "to": "C", "condition": "on_success"},
                {"id": "e2", "from": "B1", "to": "C", "condition": "on_failure"},
            ],
        }
        # A1 failed, B1 passed -> neither required_ok nor failure_triggered -> C skipped.
        def exec_a_fail(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            return (1, "a failed") if nid == "A1" else (0, "ok")

        _, _, rows = self._run_worker("srun-000000000014", scn, devs, exec_a_fail, _pass_result)
        self.assertEqual({r["node_id"]: r["state"] for r in rows}, {"A1": "failed", "B1": "passed", "C": "skipped"})

        # Both A1 (on_success) and B1 (on_failure) failed -> required predecessor failed, not skipped -> C skipped.
        _, devs2 = self._setup_temp_workbench()

        def exec_both_fail(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            return (1, f"{nid} failed") if nid in {"A1", "B1"} else (0, "ok")

        _, _, rows2 = self._run_worker("srun-000000000015", scn, devs2, exec_both_fail, _pass_result)
        self.assertEqual({r["node_id"]: r["state"] for r in rows2}, {"A1": "failed", "B1": "failed", "C": "skipped"})

        # Explicit on_failure="continue" with "always" edge still allows downstream C when A1 fails.
        _, devs3 = self._setup_temp_workbench()
        scn_cont = {
            "id": "scn-always-continue",
            "name": "Always Continue",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "continue"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="continue"),
                _make_node("C", "phone-c", on_failure="continue"),
            ],
            "edges": [{"id": "e1", "from": "A1", "to": "C", "condition": "always"}],
        }
        _, _, rows3 = self._run_worker("srun-000000000016", scn_cont, devs3, exec_a_fail, _pass_result)
        self.assertEqual({r["node_id"]: r["state"] for r in rows3}, {"A1": "failed", "C": "passed"})

    def test_scoped_failure_halts_only_phone_a_and_exposes_run_history_summary(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-scoped-fail",
            "name": "Scoped Failure",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="stop"),
                _make_node("A2", "phone-a", on_failure="stop"),
                _make_node("B1", "phone-b", on_failure="stop"),
                _make_node("B2", "phone-b", on_failure="stop"),
                _make_node("D1", "phone-c", on_failure="stop"),
            ],
            "edges": [
                {"id": "e1", "from": "B1", "to": "B2", "condition": "on_success"},
                {"id": "e2", "from": "A1", "to": "D1", "condition": "on_success"},
            ],
        }
        a1_failed = threading.Event()
        executed: list[str] = []

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            executed.append(nid)
            if nid == "A1":
                return 1, "phone-a-only-boom"
            if nid == "B1":
                # Ensure A1 fails before B1/B2 finish to verify failure doesn't stop Phone B.
                a1_failed.wait(timeout=5.0)
            return 0, f"{nid} clean-ok"

        def on_db(srun_id, nid, did, attempt, state, *_args, **_kwargs):
            if nid == "A1" and state == "failed":
                a1_failed.set()

        run_row, fitness, node_rows = self._run_worker(
            "srun-000000000006", scn, devs, exec_fn, _pass_result, on_update_db=on_db,
        )
        states = {r["node_id"]: r["state"] for r in node_rows}
        self.assertEqual(states, {"A1": "failed", "A2": "skipped", "B1": "passed", "B2": "passed", "D1": "skipped"})
        self.assertNotIn("A2", executed)
        self.assertNotIn("D1", executed)
        att_by_node = {a["node_id"]: a for a in fitness["attempt_history"]}
        self.assertEqual((att_by_node["A2"]["stage"], att_by_node["A2"]["termination_reason"]), ("pre_dispatch", "device_halted"))
        self.assertEqual((att_by_node["D1"]["stage"], att_by_node["D1"]["termination_reason"]), ("predecessor_gate", "predecessor_not_met"))
        self.assertEqual(att_by_node["A1"]["device_id"], "phone-a")
        self.assertEqual(att_by_node["A2"]["device_id"], "phone-a")
        self.assertEqual(att_by_node["B1"]["device_id"], "phone-b")
        self.assertEqual(att_by_node["B2"]["device_id"], "phone-b")

        # Verify zero log cross-contamination between device tags.
        log_lines = run_row["log_text"].splitlines()
        a_logs = "\n".join(ln for ln in log_lines if ln.startswith("[device=phone-a]"))
        b_logs = "\n".join(ln for ln in log_lines if ln.startswith("[device=phone-b]"))
        self.assertIn("phone-a-only-boom", a_logs)
        self.assertNotIn("B1@", a_logs)
        self.assertNotIn("B2@", a_logs)
        self.assertIn("B1@", b_logs)
        self.assertIn("B2@", b_logs)
        self.assertNotIn("phone-a-only-boom", b_logs)

        pds = fitness["per_device_summary"]
        self.assertEqual(pds["phone-a"]["halted_reason"], "node_failed")
        self.assertEqual(pds["phone-a"]["outcome_counts"]["failed"], 1)
        self.assertEqual(pds["phone-a"]["outcome_counts"]["skipped"], 1)
        self.assertEqual(pds["phone-b"]["halted_reason"], "")
        self.assertEqual(pds["phone-b"]["outcome_counts"]["passed"], 2)
        self.assertEqual(pds["phone-b"]["run_ids"], ["run-phone-b-B1", "run-phone-b-B2"])
        self.assertFalse(set(pds["phone-a"]["receipt_ids"]) & set(pds["phone-b"]["receipt_ids"]))
        self.assertFalse(set(pds["phone-a"]["run_ids"]) & set(pds["phone-b"]["run_ids"]))

        # Verify run_history exposes per_device_summary cleanly.
        with mock.patch.object(wb, "devices", return_value=list(devs.values())):
            detail = get_scenario_run("srun-000000000006")
            listing = list_all_scenario_runs()
        self.assertEqual(detail["per_device_summary"], pds)
        self.assertEqual(listing["items"][0]["per_device_summary"], pds)

    def test_scoped_transport_failure_uses_device_block_and_fallback_without_killing_phone_b(self) -> None:
        for stop_cls in (_ScopedStop, _LegacyStop):
            with self.subTest(stop_cls=stop_cls.__name__):
                _, devs = self._setup_temp_workbench()
                scn = {
                    "id": f"scn-tr-{stop_cls.__name__}",
                    "name": "Scoped Transport",
                    "revision": 1,
                    "seed": 1,
                    "defaults": {"on_failure": "continue"},
                    "nodes": [
                        _make_node("A1", "phone-a", on_failure="continue"),
                        _make_node("A2", "phone-a", on_failure="continue"),
                        _make_node("B1", "phone-b", on_failure="stop"),
                        _make_node("B2", "phone-b", on_failure="stop"),
                    ],
                    "edges": [{"id": "e1", "from": "B1", "to": "B2", "condition": "on_success"}],
                }
                stop = stop_cls()
                a1_done = threading.Event()
                executed: list[str] = []

                def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
                    nid = cfg["provenance"]["node_id"]
                    executed.append(nid)
                    if nid == "A1":
                        return 1, "TRANSPORT: socket hang up"
                    if nid == "B1":
                        a1_done.wait(timeout=5.0)
                    return 0, f"{nid} ok"

                def res_fn(*args, **kwargs):
                    r = _pass_result(*args, **kwargs)
                    if args[1]["id"] == "A1":
                        a1_done.set()
                    return r

                run_row, fitness, node_rows = self._run_worker(
                    "srun-000000000007", scn, devs, exec_fn, res_fn, cancel_event=stop,
                )
                states = {r["node_id"]: r["state"] for r in node_rows}
                self.assertEqual(states, {"A1": "inconclusive", "A2": "skipped", "B1": "passed", "B2": "passed"})
                self.assertEqual(run_row["state"], "completed_with_review")
                self.assertFalse(stop.transport_failed)
                self.assertFalse(fitness["shared_transport_failed"])
                if isinstance(stop, _ScopedStop):
                    self.assertEqual(stop.blocked_devices, ["phone-a"])
                self.assertNotIn("A2", executed)
                pds = fitness["per_device_summary"]
                self.assertTrue(pds["phone-a"]["transport_failed"])
                self.assertEqual(pds["phone-a"]["halted_reason"], "transport_failure")
                self.assertFalse(pds["phone-b"]["transport_failed"])
                self.assertEqual(pds["phone-b"]["halted_reason"], "")
                a2_att = [a for a in fitness["attempt_history"] if a["node_id"] == "A2"][0]
                self.assertEqual((a2_att["stage"], a2_att["termination_reason"]), ("pre_dispatch", "device_halted"))

    def test_uncertain_outcome_halts_device_and_never_auto_retries(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-uncertain-no-retry",
            "name": "Uncertain No Retry",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "continue"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="continue", max_attempts=3),
                _make_node("A2", "phone-a", on_failure="continue"),
                _make_node("B1", "phone-b", on_failure="stop"),
            ],
            "edges": [],
        }
        calls: dict[str, int] = {}

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            calls[nid] = calls.get(nid, 0) + 1
            if nid == "A1":
                return 1, "UNCERTAIN: post-dispatch timeout"
            return 0, "ok"

        run_row, fitness, node_rows = self._run_worker("srun-000000000008", scn, devs, exec_fn, _pass_result)
        self.assertEqual(calls, {"A1": 1, "B1": 1})
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows}, {"A1": "inconclusive", "A2": "skipped", "B1": "passed"})
        self.assertEqual(run_row["state"], "completed_with_review")
        self.assertEqual(fitness["per_device_summary"]["phone-a"]["halted_reason"], "uncertain_outcome")
        self.assertEqual(fitness["per_device_summary"]["phone-b"]["halted_reason"], "")

        # Post-admission exception also never auto-retries and halts only Phone A.
        _, devs2 = self._setup_temp_workbench()
        exc_calls: dict[str, int] = {}

        def exec_exc(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            exc_calls[nid] = exc_calls.get(nid, 0) + 1
            if nid == "A1":
                raise RuntimeError("socket hang up")
            return 0, "ok"

        _run_row2, fitness2, node_rows2 = self._run_worker("srun-000000000009", scn, devs2, exec_exc, _pass_result)
        self.assertEqual(exc_calls, {"A1": 1, "B1": 1})
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows2}, {"A1": "inconclusive", "A2": "skipped", "B1": "passed"})
        self.assertTrue(fitness2["per_device_summary"]["phone-a"]["transport_failed"])
        self.assertFalse(fitness2["per_device_summary"]["phone-b"]["transport_failed"])

    def test_halt_all_phones_opt_in_and_cancel_event(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-halt-all",
            "name": "Halt All Phones",
            "revision": 1,
            "seed": 1,
            "halt_all_phones": True,
            "defaults": {"on_failure": "stop"},
            "nodes": [
                _make_node("A1", "phone-a", on_failure="stop"),
                _make_node("B1", "phone-b", on_failure="stop"),
                _make_node("B2", "phone-b", on_failure="stop"),
            ],
            "edges": [{"id": "e1", "from": "B1", "to": "B2", "condition": "on_success"}],
        }
        b1_started = threading.Event()
        a1_done = threading.Event()

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            if nid == "A1":
                b1_started.wait(timeout=5.0)
                return 1, "global boom"
            if nid == "B1":
                b1_started.set()
                a1_done.wait(timeout=5.0)
            return 0, "ok"

        def on_db(srun_id, nid, did, attempt, state, *_args, **_kwargs):
            if nid == "A1" and state == "failed":
                a1_done.set()

        _run_row, fitness, node_rows = self._run_worker(
            "srun-000000000010", scn, devs, exec_fn, _pass_result, on_update_db=on_db,
        )
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows}, {"A1": "failed", "B1": "passed", "B2": "skipped"})
        self.assertEqual(fitness["per_device_summary"]["phone-b"]["halted_reason"], "node_failed:phone-a")

        # Cancel event cancels remaining unstarted nodes cleanly.
        _, devs2 = self._setup_temp_workbench()
        stop = _LegacyStop()
        stop.set()
        called: list[str] = []

        def exec_never(cfg, serial, out_dir, timeout_s, cancel_ev):
            called.append(cfg["provenance"]["node_id"])
            return 0, "ok"

        run_row2, _fit2, node_rows2 = self._run_worker("srun-000000000011", scn, devs2, exec_never, _pass_result, cancel_event=stop)
        self.assertEqual(called, [])
        self.assertEqual(run_row2["state"], "cancelled")
        self.assertEqual({r["node_id"]: r["state"] for r in node_rows2}, {"A1": "cancelled", "B1": "cancelled", "B2": "cancelled"})

    def test_run_history_defaults_per_device_summary_for_legacy_and_interrupted_runs(self) -> None:
        _, devs = self._setup_temp_workbench()
        scn = {
            "id": "scn-legacy-hist",
            "name": "Legacy History",
            "revision": 1,
            "seed": 1,
            "nodes": [_make_node("A1", "phone-a")],
            "edges": [],
        }
        self._insert_run_shell("srun-000000000012", scn, init_fit={"execution_channel": "synthetic"})
        with wb.transaction() as db:
            db.execute("UPDATE scenario_runs SET state='completed', ended_at=? WHERE id=?", (wb.now(), "srun-000000000012"))
            db.execute("UPDATE scenario_node_runs SET state='passed' WHERE scenario_run_id=?", ("srun-000000000012",))
        self._insert_run_shell(
            "srun-000000000013",
            scn,
            init_fit={
                "execution_channel": "synthetic",
                "recovery_state": "interrupted",
                "per_device_summary": {"phone-a": {"device_id": "phone-a"}},
            },
        )
        with wb.transaction() as db:
            db.execute("UPDATE scenario_runs SET state='completed_with_review', ended_at=? WHERE id=?", (wb.now(), "srun-000000000013"))
        with mock.patch.object(wb, "devices", return_value=list(devs.values())):
            legacy = get_scenario_run("srun-000000000012")
            interrupted = get_scenario_run("srun-000000000013")
            listing = {item["id"]: item for item in list_all_scenario_runs()["items"]}
        self.assertEqual(legacy["per_device_summary"], {})
        self.assertEqual(listing["srun-000000000012"]["per_device_summary"], {})
        self.assertEqual(interrupted["per_device_summary"], {})
        self.assertNotIn("per_device_summary", interrupted["fitness"])
        self.assertEqual(listing["srun-000000000013"]["per_device_summary"], {})


class TestParallelTimingNDevices(unittest.TestCase):
    SCOPE = "srun-0123456789ab"

    def test_two_device_overlap_and_touching_backward_compatible(self) -> None:
        out = compare_intervals(
            self.SCOPE,
            {
                "A1": _interval(self.SCOPE, "1", "a", 100, 300),
                "B1": _interval(self.SCOPE, "2", "b", 200, 450),
            },
        )
        self.assertEqual(out["status"], "overlap_recorded")
        self.assertEqual(out["overlap_ns"], 100)
        self.assertEqual(out["concurrent_device_count"], 2)
        self.assertEqual(out["device_count"], 2)
        self.assertIn("not independent handset observation", out["observation_scope"])
        self.assertEqual(
            out["pair_overlaps"],
            [{"left": "A1", "right": "B1", "overlap_start_ns": 200, "overlap_end_ns": 300, "overlap_ns": 100}],
        )

        touch = compare_intervals(
            self.SCOPE,
            {
                "A1": _interval(self.SCOPE, "1", "a", 100, 200),
                "B1": _interval(self.SCOPE, "2", "b", 200, 300),
            },
        )
        self.assertEqual(touch["status"], "no_overlap_recorded")
        self.assertEqual(touch["overlap_ns"], 0)
        self.assertEqual(touch["concurrent_device_count"], 1)

    def test_three_device_union_overlap_and_partial_overlap(self) -> None:
        out = compare_intervals(
            self.SCOPE,
            {
                "A": _interval(self.SCOPE, "1", "a", 0, 10),
                "B": _interval(self.SCOPE, "2", "b", 2, 8),
                "C": _interval(self.SCOPE, "3", "c", 4, 12),
            },
        )
        self.assertEqual(out["status"], "overlap_recorded")
        # Active >= 2 across [2, 10) -> union duration 8 (not double-counted 6 + 4 + 4 = 14).
        self.assertEqual(out["overlap_ns"], 8)
        self.assertEqual(out["concurrent_device_count"], 3)
        self.assertEqual(out["device_count"], 3)
        self.assertEqual(len(out["pair_overlaps"]), 3)
        pairs = {(p["left"], p["right"]): p["overlap_ns"] for p in out["pair_overlaps"]}
        self.assertEqual(pairs, {("A", "B"): 6, ("A", "C"): 6, ("B", "C"): 4})

        partial = compare_intervals(
            self.SCOPE,
            {
                "A": _interval(self.SCOPE, "1", "a", 0, 10),
                "B": _interval(self.SCOPE, "2", "b", 5, 15),
                "C": _interval(self.SCOPE, "3", "c", 20, 30),
            },
        )
        self.assertEqual(partial["overlap_ns"], 5)
        self.assertEqual(partial["concurrent_device_count"], 2)

    def test_rejects_overlapping_session_or_endpoint_digests_and_invalid_inputs(self) -> None:
        dup_sess = compare_intervals(
            self.SCOPE,
            {
                "A": _interval(self.SCOPE, "1", "a", 0, 10),
                "B": _interval(self.SCOPE, "2", "b", 2, 12),
                "C": _interval(self.SCOPE, "1", "c", 4, 14),
            },
        )
        self.assertEqual(dup_sess["status"], "not_established")
        self.assertEqual(dup_sess["reason"], "duplicate_session_sha256")
        self.assertIn("not independent handset observation", dup_sess["observation_scope"])

        dup_endp = compare_intervals(
            self.SCOPE,
            {
                "A": _interval(self.SCOPE, "1", "a", 0, 10),
                "B": _interval(self.SCOPE, "2", "b", 2, 12),
                "C": _interval(self.SCOPE, "3", "b", 4, 14),
            },
        )
        self.assertEqual(dup_endp["status"], "not_established")
        self.assertEqual(dup_endp["reason"], "duplicate_endpoint_sha256")

        single = compare_intervals(self.SCOPE, {"A": _interval(self.SCOPE, "1", "a", 0, 10)})
        self.assertEqual(single["status"], "not_established")

        bad_scope = compare_intervals(
            self.SCOPE,
            {
                "A": _interval("srun-ffffffffffff", "1", "a", 0, 10),
                "B": _interval(self.SCOPE, "2", "b", 2, 12),
            },
        )
        self.assertEqual(bad_scope["status"], "not_established")


if __name__ == "__main__":
    unittest.main()
