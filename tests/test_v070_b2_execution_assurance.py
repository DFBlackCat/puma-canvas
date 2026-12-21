"""Behavioural execution-assurance failure-mode tests for PUMA Canvas 0.7.0-beta.2.

Exercises real runtime code paths against isolated temporary SQLite databases
(no source-text assertions and no physical handset access).
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import journal_store
import scenario_engine as se
import workbench as wb
from puma_canvas.engine import continuation, manual_checkpoint, recovery
from puma_canvas.engine.scheduler import _execute_scenario_worker


def _hex(label: str) -> str:
    return sha256(label.encode("utf-8")).hexdigest()


def _make_dev(dev_id: str, alias: str, serial: str, epoch_id: str = "epoch-1") -> dict:
    return {
        "id": dev_id,
        "alias": alias,
        "serial": serial,
        "device_origin": "synthetic",
        "is_synthetic": True,
        "recorded_device_kind": "synthetic",
        "active_epoch_id": epoch_id,
    }


def _make_node(
    nid: str,
    dev_id: str,
    *,
    action_id: str = "noop_action",
    max_attempts: int = 1,
    on_failure: str = "stop",
) -> dict:
    return {
        "id": nid,
        "kind": "action",
        "label": f"Step {nid}",
        "app_id": "test_app",
        "action_id": action_id,
        "device_id": dev_id,
        "target_device_id": "",
        "inputs": {},
        "assertions": {},
        "preconditions": {"require_app_version": False},
        "overrides": [],
        "repeat": {"count": 1, "delay_ms": 0},
        "retry": {"max_attempts": max_attempts, "backoff_ms": 0},
        "on_failure": on_failure,
    }


def _make_scenario(scn_id: str, nodes: list[dict], edges: list[dict] | None = None, *, revision: int = 3) -> dict:
    return {
        "id": scn_id,
        "name": f"Assurance Scenario {scn_id}",
        "revision": revision,
        "seed": 17,
        "defaults": {
            "timeout_s": 30,
            "delay_before_ms": 0,
            "max_attempts": 1,
            "backoff_ms": 0,
            "on_failure": "stop",
            "capture_screenshot": False,
            "record_gtl": False,
            "require_app_version": False,
            "writes_authorized": False,
            "interruption_policy": {},
        },
        "nodes": nodes,
        "edges": list(edges or []),
        "groups": [],
        "metadata": {},
    }


@dataclass
class _FakeResult:
    run_id: str
    screenshot_path: str
    verdict: str
    disposition: str
    message: str
    diagnostics: dict
    returned: dict
    attempt_id: str = ""
    verification_step_id: str = ""
    verification_subject_sha256: str = ""


class _StopEvent(se.ExecutionStop):
    pass


class ExecutionAssuranceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name).resolve()
        patch_data = mock.patch.object(wb, "DATA", self.data_dir)
        patch_data.start()
        self.addCleanup(patch_data.stop)
        wb.setup()
        self.devs = {
            "phone-a": _make_dev("phone-a", "Phone A", "SYNTH-A", epoch_id="epoch-a1"),
            "phone-b": _make_dev("phone-b", "Phone B", "SYNTH-B", epoch_id="epoch-b1"),
        }

    def _insert_run(self, srun_id: str, scn: dict, *, init_fit: dict | None = None) -> None:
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
            for node in scn["nodes"]:
                db.execute(
                    """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                       VALUES (?, ?, ?, 1, 'pending')""",
                    (srun_id, node["id"], node["device_id"]),
                )

    def _run_scheduler(
        self,
        srun_id: str,
        scn: dict,
        exec_fn,
        *,
        result_fn=None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[dict, dict, dict[str, dict], list[dict]]:
        stop = cancel_event or _StopEvent()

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

        def default_result(node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, *, cancelled, termination_reason=""):
            verdict = "passed" if rc == 0 else "failed"
            disp = "completed" if rc == 0 else "activity_failed"
            return _FakeResult(
                run_id=f"res-{node['id']}" if rc == 0 else "",
                screenshot_path="",
                verdict=verdict,
                disposition=disp,
                message="OK" if rc == 0 else "Failed after activity",
                diagnostics={
                    "outcome_status": disp,
                    "exception_type": "" if rc == 0 else "AssertionError",
                    "exception_message": "" if rc == 0 else "Post-condition failed",
                    "execution_stage": "activity_observed_completed",
                    "termination_reason": termination_reason,
                    "transport_failure": False,
                    "retry_eligible": False,
                    "parameters": {},
                    "timing": {"runner_duration_ms": elapsed_ms},
                },
                returned={"status": "ok"} if rc == 0 else {},
            )

        with (
            mock.patch.object(action_catalog, "definitions", return_value={"test_app": {"id": "test_app", "actions": []}}),
            mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
            mock.patch.object(se, "compile_node_config", side_effect=fake_compile),
            mock.patch.object(se, "_result_for_execution", side_effect=(result_fn or default_result)),
            mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
            mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
            mock.patch.object(wb, "devices", return_value=list(self.devs.values())),
        ):
            _execute_scenario_worker(
                srun_id, scn, stop, node_executor=exec_fn, devices=self.devs, skip_live_check=True,
            )

        with wb.transaction() as db:
            run_row = dict(db.execute("SELECT * FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone())
            node_rows = {
                r["node_id"]: dict(r)
                for r in db.execute("SELECT * FROM scenario_node_runs WHERE scenario_run_id = ?", (srun_id,)).fetchall()
            }
            receipts = recovery.read_attempts(db, srun_id)
        return run_row, json.loads(run_row["fitness_json"] or "{}"), node_rows, receipts

    def test_dispatched_interrupted_attempt_is_uncertain_refuses_replay_and_reconciles_journal(self) -> None:
        srun_id = "srun-assure-uncertain-1"
        scn = _make_scenario(
            "scn-assure-uncertain",
            [_make_node("n1", "phone-a", max_attempts=3), _make_node("n2", "phone-a")],
            [{"from": "n1", "to": "n2", "condition": "always"}],
        )
        self._insert_run(srun_id, scn)
        calls: list[str] = []

        def drop_after_dispatch(cfg, serial, node_out, timeout_s, cancel_ev):
            calls.append(cfg["steps"][0]["action"])
            raise RuntimeError("USB cable dropped after dispatch")

        run_row, fit, node_rows, receipts = self._run_scheduler(srun_id, scn, drop_after_dispatch)

        # Even with max_attempts=3, an interrupted dispatched attempt must NEVER auto-replay.
        self.assertEqual(len(calls), 1)
        self.assertEqual(run_row["scenario_revision"], 3)
        self.assertEqual(run_row["state"], "completed_with_review")
        self.assertEqual(node_rows["n1"]["state"], "inconclusive")
        self.assertEqual(node_rows["n2"]["state"], "skipped")

        n1_attempts = [a for a in fit["attempt_history"] if a["node_id"] == "n1"]
        self.assertEqual(len(n1_attempts), 1)
        self.assertTrue(n1_attempts[0]["attempted"])
        self.assertEqual(n1_attempts[0]["outcome_status"], "uncertain_outcome")

        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["disposition"], "uncertain_outcome")
        self.assertEqual(receipts[0]["outcome_unknown"], 1)

        # Exact admission retry must return created=False (no permission to dispatch again);
        # conflicting admission must raise ReceiptConflict.
        with wb.transaction() as db:
            dup = recovery.prepare(
                db,
                srun_id=srun_id,
                node_id="n1",
                iteration=1,
                repetition=1,
                attempt=1,
                actor_device_id=receipts[0]["actor_device_id"],
                target_device_id=receipts[0]["target_device_id"],
                admitted_at=receipts[0]["admitted_at"],
                configuration_sha256=receipts[0]["configuration_sha256"],
                execution_channel=receipts[0]["execution_channel"],
                sequence=receipts[0]["sequence"],
                actor_epoch_id=receipts[0]["actor_epoch_id"],
                target_epoch_id=receipts[0]["target_epoch_id"],
                output_key=receipts[0]["output_key"],
            )
            self.assertFalse(dup.created)
            with self.assertRaises(recovery.ReceiptConflict):
                recovery.prepare(
                    db,
                    srun_id=srun_id,
                    node_id="n1",
                    iteration=1,
                    repetition=1,
                    attempt=1,
                    actor_device_id=receipts[0]["actor_device_id"],
                    target_device_id=receipts[0]["target_device_id"],
                    admitted_at=receipts[0]["admitted_at"],
                    configuration_sha256=_hex("tampered-config"),
                    execution_channel=receipts[0]["execution_channel"],
                    sequence=receipts[0]["sequence"],
                    actor_epoch_id=receipts[0]["actor_epoch_id"],
                    target_epoch_id=receipts[0]["target_epoch_id"],
                    output_key=receipts[0]["output_key"],
                )

        # Journal reconciliation must carry the interrupted attempt distinctly.
        journal_entries = journal_store.query_entries({"scenario_run_id": srun_id})["entries"]
        by_node = {e["node_id"]: e for e in journal_entries}
        self.assertIn("n1", by_node)
        self.assertEqual(by_node["n1"]["run_outcome"], "uncertain")
        self.assertEqual(by_node["n1"]["practitioner_outcome"], "unreviewed")
        self.assertEqual(by_node["n1"]["scenario_revision"], 3)
        if "n2" in by_node:
            self.assertNotEqual(by_node["n2"]["run_outcome"], "uncertain")

    def test_owner_loss_marks_open_receipt_unknown_and_holds_entered_node(self) -> None:
        srun_id = "srun-assure-owner-loss-1"
        scn = _make_scenario(
            "scn-assure-owner-loss",
            [_make_node("n1", "phone-a"), _make_node("n2", "phone-b")],
            [],
            revision=2,
        )
        init_fit = {
            "owner_protocol": 1,
            "execution_mode": "complete",
            "execution_channel": "synthetic",
            "iterations_requested": 1,
            "ordered_node_ids": ["n1", "n2"],
            "fingerprint": _hex("fp-owner-loss"),
        }
        self._insert_run(srun_id, scn, init_fit=init_fit)
        with wb.transaction() as db:
            recovery.ensure_schema(db)
            continuation.ensure_schema(db)
            enrolled = continuation.enroll(db, srun_id, scn, init_fit, scn["nodes"])
            self.assertTrue(enrolled)
            db.execute("UPDATE scenario_runs SET fitness_json=? WHERE id=?", (json.dumps(init_fit), srun_id))

        continuation.enter_worker(srun_id, scn["nodes"][0])
        with wb.transaction() as db:
            admission = recovery.prepare(
                db,
                srun_id=srun_id,
                node_id="n1",
                iteration=1,
                repetition=1,
                attempt=1,
                actor_device_id="phone-a",
                target_device_id="",
                admitted_at="2026-12-20T12:00:00.000+00:00",
                configuration_sha256=_hex("cfg-n1"),
                execution_channel="synthetic",
                sequence=1,
                actor_epoch_id="epoch-a1",
                target_epoch_id="",
                output_key="out_n1",
            )
            self.assertTrue(admission.created)
            db.execute(
                "UPDATE scenario_node_runs SET state='running', started_at=? WHERE scenario_run_id=? AND node_id='n1'",
                ("2026-12-20T12:00:00.000+00:00", srun_id),
            )

        wb.recover_scenario_owners()

        with wb.transaction() as db:
            run_row = dict(db.execute("SELECT * FROM scenario_runs WHERE id=?", (srun_id,)).fetchone())
            fit = json.loads(run_row["fitness_json"])
            node_rows = {
                r["node_id"]: dict(r)
                for r in db.execute("SELECT * FROM scenario_node_runs WHERE scenario_run_id=?", (srun_id,)).fetchall()
            }
            receipts = recovery.read_attempts(db, srun_id)
            self.assertEqual(run_row["state"], "completed_with_review")
            self.assertEqual(fit["recovery_state"], "interrupted")
            self.assertEqual(node_rows["n1"]["state"], "inconclusive")
            self.assertEqual(node_rows["n2"]["state"], "skipped")
            self.assertEqual(receipts[0]["disposition"], "outcome_unknown")
            self.assertEqual(receipts[0]["termination_reason"], "owner_lost")
            self.assertEqual(receipts[0]["outcome_unknown"], 1)
            self.assertEqual(receipts[0]["finished_at"], "")

            # Recovered receipt cannot be rewritten by a late completion report.
            with self.assertRaises(recovery.ReceiptConflict):
                recovery.finish(
                    db,
                    receipts[0]["receipt_id"],
                    disposition="completed",
                    finished_at="2026-12-20T12:05:00.000+00:00",
                )

            cont = continuation.status(db, srun_id)
            held_ids = {h["node_id"] for h in cont["held"]}
            eligible_ids = {e["node_id"] for e in cont["eligible"]}
            self.assertIn("n1", held_ids)
            self.assertNotIn("n1", eligible_ids)
            self.assertIn("n2", eligible_ids)

    def test_manual_checkpoint_boundary_token_and_fresh_state_sha256_single_use(self) -> None:
        srun_id = "srun-assure-manual-1"
        fresh_sha = _hex("fresh-state-v1")
        wrong_sha = _hex("fresh-state-drifted")
        absence_sha = _hex("session-released")

        with wb.transaction() as db:
            manual_checkpoint.ensure_schema(db)
            # Refuses pausing when session release is not proven.
            with self.assertRaises(ValueError):
                manual_checkpoint.pause_at_boundary(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    device_id="phone-a",
                    epoch_id="epoch-a1",
                    completed_node_ids=["n_before"],
                    remaining_node_ids=["n_after"],
                    session_released=False,
                    session_absence_sha256=absence_sha,
                )

            paused = manual_checkpoint.pause_at_boundary(
                db,
                scenario_run_id=srun_id,
                node_id="n_manual",
                device_id="phone-a",
                epoch_id="epoch-a1",
                completed_node_ids=["n_before"],
                remaining_node_ids=["n_after"],
                session_released=True,
                session_absence_sha256=absence_sha,
            )
            self.assertEqual(paused["state"], "paused_at_manual_boundary")

            # Wrong epoch fails safely without advancing state.
            with self.assertRaises(ValueError):
                manual_checkpoint.verify_boundary_and_authorize_resume(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    operator="tester",
                    outcome="observed",
                    note="Wrong epoch attempt",
                    fresh_state_check="home_screen",
                    fresh_state_sha256=fresh_sha,
                    device_epoch_id="epoch-stale",
                )

            verified = manual_checkpoint.verify_boundary_and_authorize_resume(
                db,
                scenario_run_id=srun_id,
                node_id="n_manual",
                operator="tester",
                outcome="observed",
                note="Observed expected prompt on handset",
                fresh_state_check="home_screen",
                fresh_state_sha256=fresh_sha,
                device_epoch_id="epoch-a1",
            )
            token = verified["resume_token"]
            self.assertTrue(token)

            # Wrong/stale token fails safely without consuming the valid token.
            with self.assertRaises(ValueError):
                manual_checkpoint.consume_resume_authorization(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    resume_token="wrong-stale-token",
                    entered_or_completed_node_ids=["n_before"],
                    fresh_state_sha256=fresh_sha,
                    device_epoch_id="epoch-a1",
                )

            # Mismatched fresh_state_sha256 fails safely without consuming the valid token.
            with self.assertRaises(ValueError):
                manual_checkpoint.consume_resume_authorization(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    resume_token=token,
                    entered_or_completed_node_ids=["n_before"],
                    fresh_state_sha256=wrong_sha,
                    device_epoch_id="epoch-a1",
                )

            # Mismatched device_epoch_id fails safely without consuming the valid token.
            with self.assertRaises(ValueError):
                manual_checkpoint.consume_resume_authorization(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    resume_token=token,
                    entered_or_completed_node_ids=["n_before"],
                    fresh_state_sha256=fresh_sha,
                    device_epoch_id="epoch-changed",
                )

            # Valid single-use token succeeds ONCE.
            allowed = manual_checkpoint.consume_resume_authorization(
                db,
                scenario_run_id=srun_id,
                node_id="n_manual",
                resume_token=token,
                entered_or_completed_node_ids=["n_before"],
                fresh_state_sha256=fresh_sha,
                device_epoch_id="epoch-a1",
            )
            self.assertEqual(allowed, ["n_after"])

            # Reuse of the same single-use token is strictly rejected.
            with self.assertRaises(ValueError):
                manual_checkpoint.consume_resume_authorization(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    resume_token=token,
                    entered_or_completed_node_ids=["n_before"],
                    fresh_state_sha256=fresh_sha,
                    device_epoch_id="epoch-a1",
                )

    def test_manual_checkpoint_refuses_replaying_already_entered_nodes(self) -> None:
        srun_id = "srun-assure-no-replay-1"
        fresh_sha = _hex("fresh-no-replay")
        absence_sha = _hex("absent-no-replay")

        with wb.transaction() as db:
            recovery.ensure_schema(db)
            continuation.ensure_schema(db)
            manual_checkpoint.ensure_schema(db)

            # Record a prior admission receipt for n_after to simulate an already-entered step.
            recovery.prepare(
                db,
                srun_id=srun_id,
                node_id="n_already_entered",
                iteration=1,
                repetition=1,
                attempt=1,
                actor_device_id="phone-a",
                target_device_id="",
                admitted_at="2026-12-20T12:10:00.000+00:00",
                configuration_sha256=_hex("cfg-entered"),
                execution_channel="synthetic",
                sequence=1,
                actor_epoch_id="epoch-a1",
                target_epoch_id="",
                output_key="out_entered",
            )

            # pause_at_boundary refuses queuing an already-entered node.
            with self.assertRaises(ValueError):
                manual_checkpoint.pause_at_boundary(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    device_id="phone-a",
                    epoch_id="epoch-a1",
                    completed_node_ids=["n_before"],
                    remaining_node_ids=["n_already_entered"],
                    session_released=True,
                    session_absence_sha256=absence_sha,
                )

            # Even if paused cleanly before n_after was entered, attempting to resume when
            # caller claims n_after was entered OR a receipt appears later must fail closed.
            manual_checkpoint.pause_at_boundary(
                db,
                scenario_run_id=srun_id,
                node_id="n_manual",
                device_id="phone-a",
                epoch_id="epoch-a1",
                completed_node_ids=["n_before"],
                remaining_node_ids=["n_after"],
                session_released=True,
                session_absence_sha256=absence_sha,
            )
            verified = manual_checkpoint.verify_boundary_and_authorize_resume(
                db,
                scenario_run_id=srun_id,
                node_id="n_manual",
                operator="tester",
                outcome="observed",
                note="Observed boundary",
                fresh_state_check="home_screen",
                fresh_state_sha256=fresh_sha,
                device_epoch_id="epoch-a1",
            )

            # Refused when caller marks remaining node as entered/completed.
            with self.assertRaises(ValueError):
                manual_checkpoint.consume_resume_authorization(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    resume_token=verified["resume_token"],
                    entered_or_completed_node_ids=["n_before", "n_after"],
                    fresh_state_sha256=fresh_sha,
                    device_epoch_id="epoch-a1",
                )

            # Refused when a persisted execution receipt appears for remaining node.
            recovery.prepare(
                db,
                srun_id=srun_id,
                node_id="n_after",
                iteration=1,
                repetition=1,
                attempt=1,
                actor_device_id="phone-a",
                target_device_id="",
                admitted_at="2026-12-20T12:11:00.000+00:00",
                configuration_sha256=_hex("cfg-after"),
                execution_channel="synthetic",
                sequence=2,
                actor_epoch_id="epoch-a1",
                target_epoch_id="",
                output_key="out_after",
            )
            with self.assertRaises(ValueError):
                manual_checkpoint.consume_resume_authorization(
                    db,
                    scenario_run_id=srun_id,
                    node_id="n_manual",
                    resume_token=verified["resume_token"],
                    entered_or_completed_node_ids=["n_before"],
                    fresh_state_sha256=fresh_sha,
                    device_epoch_id="epoch-a1",
                )

    def test_cancellation_and_stop_failure_mark_unentered_steps_distinctly(self) -> None:
        # Sub-case 1: clean cancellation during n1 leaves n2, n3 as 'cancelled' (unattempted).
        srun_cancel = "srun-assure-cancel-1"
        scn_cancel = _make_scenario(
            "scn-assure-cancel",
            [_make_node("n1", "phone-a"), _make_node("n2", "phone-a"), _make_node("n3", "phone-a")],
            [
                {"from": "n1", "to": "n2", "condition": "always"},
                {"from": "n2", "to": "n3", "condition": "always"},
            ],
        )
        self._insert_run(srun_cancel, scn_cancel)
        stop = _StopEvent()
        executed_cancel: list[str] = []

        def cancel_after_first(cfg, serial, node_out, timeout_s, cancel_ev):
            executed_cancel.append(cfg["steps"][0]["action"])
            stop.set()
            return 0, "ok"

        run_row, fit, node_rows, receipts = self._run_scheduler(
            srun_cancel, scn_cancel, cancel_after_first, cancel_event=stop,
        )
        self.assertEqual(len(executed_cancel), 1)
        self.assertEqual(run_row["state"], "cancelled")
        self.assertEqual(node_rows["n1"]["state"], "passed")
        self.assertEqual(node_rows["n2"]["state"], "cancelled")
        self.assertEqual(node_rows["n3"]["state"], "cancelled")
        self.assertEqual({r["node_id"] for r in receipts}, {"n1"})
        unentered_cancel = [a for a in fit["attempt_history"] if a["node_id"] in {"n2", "n3"}]
        self.assertTrue(all(a["state"] == "cancelled" and not a["attempted"] for a in unentered_cancel))

        # Sub-case 2: cancellation coinciding with dispatched exception on n1 marks n1
        # 'inconclusive' (uncertain_outcome) and n2 'cancelled' — never conflated.
        srun_cancel_unc = "srun-assure-cancel-unc-1"
        scn_cancel_unc = _make_scenario(
            "scn-assure-cancel-unc",
            [_make_node("n1", "phone-a"), _make_node("n2", "phone-a")],
            [{"from": "n1", "to": "n2", "condition": "always"}],
        )
        self._insert_run(srun_cancel_unc, scn_cancel_unc)
        stop_unc = _StopEvent()

        def cancel_and_drop(cfg, serial, node_out, timeout_s, cancel_ev):
            stop_unc.set()
            raise RuntimeError("Disconnected during cancel")

        run_u, fit_u, nodes_u, receipts_u = self._run_scheduler(
            srun_cancel_unc, scn_cancel_unc, cancel_and_drop, cancel_event=stop_unc,
        )
        self.assertEqual(run_u["state"], "completed_with_review")
        self.assertEqual(nodes_u["n1"]["state"], "inconclusive")
        self.assertEqual(nodes_u["n2"]["state"], "cancelled")
        self.assertEqual({r["node_id"] for r in receipts_u}, {"n1"})
        n2_att = [a for a in fit_u["attempt_history"] if a["node_id"] == "n2"]
        self.assertTrue(all(a["state"] == "cancelled" and not a["attempted"] for a in n2_att))

        # Sub-case 3: hard failure (on_failure='stop') without cancellation marks n2 'skipped'
        # distinctly from 'failed', 'cancelled', and 'inconclusive'.
        srun_fail = "srun-assure-fail-skip-1"
        scn_fail = _make_scenario(
            "scn-assure-fail-skip",
            [_make_node("n1", "phone-a", on_failure="stop"), _make_node("n2", "phone-a")],
            [{"from": "n1", "to": "n2", "condition": "always"}],
        )
        self._insert_run(srun_fail, scn_fail)
        executed_fail: list[str] = []

        def fail_first(cfg, serial, node_out, timeout_s, cancel_ev):
            executed_fail.append(cfg["steps"][0]["action"])
            return 1, "boom"

        run_f, fit_f, nodes_f, receipts_f = self._run_scheduler(srun_fail, scn_fail, fail_first)
        self.assertEqual(len(executed_fail), 1)
        self.assertEqual(run_f["state"], "failed")
        self.assertEqual(nodes_f["n1"]["state"], "failed")
        self.assertEqual(nodes_f["n2"]["state"], "skipped")
        self.assertEqual({r["node_id"] for r in receipts_f}, {"n1"})
        n2_fail_att = [a for a in fit_f["attempt_history"] if a["node_id"] == "n2"]
        self.assertTrue(all(a["state"] == "skipped" and not a["attempted"] for a in n2_fail_att))


if __name__ == "__main__":
    unittest.main()
