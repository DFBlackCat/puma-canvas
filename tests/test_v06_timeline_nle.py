"""v0.6 Timeline NLE Phase 2 tests: track_controls, muted-track scheduling, validator warnings, and UI invariants."""

from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

UI_DIR = REPO_ROOT / "ui"

_MODULE_TMP = tempfile.TemporaryDirectory(prefix="puma-v06-nle-init-")
atexit.register(_MODULE_TMP.cleanup)
os.environ.setdefault("PUMA_WORKBENCH_DATA", _MODULE_TMP.name)

import action_catalog  # noqa: E402
import journal_store  # noqa: E402
import scenario_engine as se  # noqa: E402
import workbench as wb  # noqa: E402
from puma_canvas.engine import models, scheduler, validator  # noqa: E402
from puma_canvas.engine.result_recording import _ExecutionResult  # noqa: E402


def _make_isolated_data(test_case: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-v06-nle-test-")
    test_case.addCleanup(tmp.cleanup)
    data_dir = Path(tmp.name)
    patch_data = mock.patch.object(wb, "DATA", data_dir)
    patch_data.start()
    test_case.addCleanup(patch_data.stop)
    wb.setup()
    return data_dir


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
    inputs: dict | None = None,
    on_failure: str = "stop",
) -> dict:
    return {
        "id": node_id,
        "kind": "action",
        "app_id": "test_app",
        "action_id": "do_work",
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


def _pass_result(
    node_out, node, cfg, dev, serial, prov, rc, out_log, elapsed_ms, *, cancelled, termination_reason=""
) -> _ExecutionResult:
    nid = node["id"]
    did = node["device_id"]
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


def _insert_run_shell(srun_id: str, scn: dict) -> None:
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
               VALUES (?, ?, ?, 'running', ?, 'Running', '{}', '{}')""",
            (srun_id, scn["id"], scn["revision"], ts),
        )
        for n in scn["nodes"]:
            db.execute(
                """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                   VALUES (?, ?, ?, 1, 'pending')""",
                (srun_id, n["id"], n["device_id"]),
            )


def _fake_defs() -> dict:
    return {
        "test_app": {
            "id": "test_app",
            "name": "Test App",
            "platform": "android",
            "package": "test.app",
            "version": "1.0.0",
            "commit": "a" * 40,
            "module": "puma.apps.test_app",
            "class_name": "TestApp",
            "session_fields": [],
            "actions": [
                {
                    "id": "do_work",
                    "label": "Do work",
                    "fields": [{"name": "text", "required": False, "kind": "str"}],
                },
            ],
        }
    }


class TestTrackControlsNormalization(unittest.TestCase):
    def test_preserves_valid_locked_and_muted_entries(self) -> None:
        raw = {
            "id": "scn-track-1",
            "name": "Track controls valid",
            "nodes": [_make_node("a1", "phone-a")],
            "edges": [],
            "track_controls": {
                "phone-a": {"locked": True, "muted": False},
                "phone-b": {"locked": False, "muted": True},
                "phone-c": {"locked": True, "muted": True},
            },
        }
        out = models.normalize_scenario(raw)
        self.assertEqual(
            out["track_controls"],
            {
                "phone-a": {"locked": True, "muted": False},
                "phone-b": {"locked": False, "muted": True},
                "phone-c": {"locked": True, "muted": True},
            },
        )

    def test_strips_inactive_empty_keys_and_non_dict_entries(self) -> None:
        raw = {
            "id": "scn-track-2",
            "name": "Track controls cleanup",
            "nodes": [_make_node("a1", "phone-a")],
            "edges": [],
            "track_controls": {
                "phone-both-false": {"locked": False, "muted": False},
                "": {"locked": True, "muted": True},
                "   ": {"locked": False, "muted": True},
                "phone-str": "muted",
                "phone-none": None,
                "phone-list": ["locked"],
                "phone-truthy": {"locked": 0, "muted": 1},
            },
        }
        out = models.normalize_scenario(raw)
        self.assertEqual(
            out["track_controls"],
            {"phone-truthy": {"locked": False, "muted": True}},
        )

    def test_omits_track_controls_key_when_empty_or_absent(self) -> None:
        base = {
            "id": "scn-track-3",
            "name": "Backwards compat",
            "nodes": [_make_node("a1", "phone-a")],
            "edges": [],
        }
        self.assertNotIn("track_controls", models.normalize_scenario(dict(base)))
        self.assertNotIn("track_controls", models.normalize_scenario({**base, "track_controls": {}}))
        self.assertNotIn(
            "track_controls",
            models.normalize_scenario(
                {
                    **base,
                    "track_controls": {
                        "phone-a": {"locked": False, "muted": False},
                        "": {"locked": True, "muted": False},
                        "phone-bad": "invalid",
                    },
                }
            ),
        )
        self.assertNotIn("track_controls", models.normalize_scenario({**base, "track_controls": "invalid"}))


class TestMutedTrackScheduler(unittest.TestCase):
    def test_required_edge_eligible_for_muted_track_predecessor(self) -> None:
        muted_pred = {
            "state": "skipped",
            "muted_track": True,
            "outcome_status": "skipped_muted_track",
        }
        plain_skipped = {
            "state": "skipped",
            "muted_track": False,
            "outcome_status": "pre_activity_not_started",
        }
        cancelled_pred = {
            "state": "cancelled",
            "muted_track": True,
        }

        self.assertTrue(
            scheduler._required_edge_eligible(
                {"condition": "always"},
                muted_pred,
                se._edge_is_eligible,
                se._predecessor_completed_without_error,
            )
        )
        self.assertFalse(
            scheduler._required_edge_eligible(
                {"condition": "always"},
                plain_skipped,
                se._edge_is_eligible,
                se._predecessor_completed_without_error,
            )
        )
        self.assertFalse(
            scheduler._required_edge_eligible(
                {"condition": "always"},
                {"state": "skipped"},
                se._edge_is_eligible,
                se._predecessor_completed_without_error,
            )
        )
        self.assertFalse(
            scheduler._required_edge_eligible(
                {"condition": "on_success"},
                muted_pred,
                se._edge_is_eligible,
                se._predecessor_completed_without_error,
            )
        )
        self.assertFalse(
            scheduler._required_edge_eligible(
                {"condition": "if_contains:ok"},
                muted_pred,
                se._edge_is_eligible,
                se._predecessor_completed_without_error,
            )
        )
        self.assertFalse(
            scheduler._required_edge_eligible(
                {"condition": "always"},
                cancelled_pred,
                se._edge_is_eligible,
                se._predecessor_completed_without_error,
            )
        )

    def test_execute_scenario_worker_skips_muted_track_and_passes_always_edge_only(self) -> None:
        _make_isolated_data(self)
        devs = {
            "phone-a": _make_dev("phone-a", "Phone A", "SYNTH-A"),
            "phone-b": _make_dev("phone-b", "Phone B", "SYNTH-B"),
            "phone-c": _make_dev("phone-c", "Phone C", "SYNTH-C"),
        }
        scn = {
            "id": "scn-muted-exec",
            "name": "Muted Track Execution",
            "revision": 1,
            "seed": 1,
            "defaults": {"on_failure": "stop"},
            "track_controls": {
                "phone-a": {"locked": False, "muted": True},
            },
            "nodes": [
                _make_node("A1", "phone-a", label="Muted step"),
                _make_node("B1", "phone-b", label="Always downstream"),
                _make_node("C1", "phone-c", label="On-success downstream"),
            ],
            "edges": [
                {"id": "e1", "from": "A1", "to": "B1", "condition": "always"},
                {"id": "e2", "from": "A1", "to": "C1", "condition": "on_success"},
            ],
        }
        srun_id = "srun-muted-001"
        _insert_run_shell(srun_id, scn)
        executed: list[str] = []
        exec_lock = threading.Lock()
        journal_calls: list[dict] = []
        real_record = journal_store.record_automated_action

        def capture_journal(**kwargs):
            journal_calls.append(dict(kwargs))
            return real_record(**kwargs)

        def exec_fn(cfg, serial, out_dir, timeout_s, cancel_ev):
            nid = cfg["provenance"]["node_id"]
            with exec_lock:
                executed.append(nid)
            return 0, f"{nid} done"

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

        with (
            mock.patch.object(action_catalog, "definitions", return_value=_fake_defs()),
            mock.patch.object(se, "resolve_node_configuration", side_effect=fake_resolve),
            mock.patch.object(se, "compile_node_config", side_effect=fake_compile),
            mock.patch.object(se, "_result_for_execution", side_effect=_pass_result),
            mock.patch.object(se, "_pending_reconciliations_for_devices", return_value=set()),
            mock.patch.object(se, "_persist_partial_evidence_on_exception", return_value=("", "", [], {}, "", "", "")),
            mock.patch.object(wb, "devices", return_value=list(devs.values())),
            mock.patch.object(journal_store, "record_automated_action", side_effect=capture_journal),
        ):
            scheduler._execute_scenario_worker(
                srun_id,
                scn,
                se.ExecutionStop(),
                node_executor=exec_fn,
                devices=devs,
                skip_live_check=True,
            )

        self.assertEqual(executed, ["B1"])

        with wb.transaction() as db:
            run_row = dict(db.execute("SELECT * FROM scenario_runs WHERE id = ?", (srun_id,)).fetchone())
            node_rows = {
                r["node_id"]: dict(r)
                for r in db.execute(
                    "SELECT * FROM scenario_node_runs WHERE scenario_run_id = ?", (srun_id,)
                ).fetchall()
            }
        fitness = json.loads(run_row["fitness_json"] or "{}")
        attempts_by_node = {entry["node_id"]: entry for entry in fitness["attempt_history"]}

        self.assertEqual(node_rows["A1"]["state"], "skipped")
        self.assertIn("Skipped (phone track muted)", node_rows["A1"]["outcome"])
        self.assertEqual(node_rows["B1"]["state"], "passed")
        self.assertEqual(node_rows["C1"]["state"], "skipped")

        a1_att = attempts_by_node["A1"]
        self.assertEqual(a1_att["state"], "skipped")
        self.assertIn("Skipped (phone track muted)", a1_att["reason"])
        self.assertTrue(a1_att.get("muted_track"))
        self.assertEqual(a1_att["outcome_status"], "skipped_muted_track")

        a1_calls = [c for c in journal_calls if c.get("node_id") == "A1"]
        self.assertEqual(len(a1_calls), 1)
        self.assertEqual(a1_calls[0]["state"], "skipped")
        self.assertEqual(a1_calls[0]["execution_outcome"], "skipped_muted_track")
        self.assertIn("Skipped (phone track muted)", a1_calls[0].get("error", ""))

        persisted = [
            e for e in journal_store.list_entries(scenario_run_id=srun_id)["entries"] if e["node_id"] == "A1"
        ]
        self.assertEqual(len(persisted), 1)
        self.assertEqual(persisted[0]["run_outcome"], "skipped")
        self.assertIn("Skipped (phone track muted)", str(persisted[0]["parameters"].get("error") or ""))


class TestMutedTrackValidator(unittest.TestCase):
    def setUp(self) -> None:
        _make_isolated_data(self)
        self.devs = [
            _make_dev("phone-a", "Phone A", "SYNTH-A"),
            _make_dev("phone-b", "Phone B", "SYNTH-B"),
        ]

    def _validate(self, scn: dict) -> dict:
        with (
            mock.patch.object(wb, "PREVIEW_ONLY", False),
            mock.patch.object(wb, "devices", return_value=self.devs),
            mock.patch.object(action_catalog, "definitions", return_value=_fake_defs()),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
            mock.patch.object(wb, "appium_health", return_value={"ready": True, "reachable": True, "version": "2.0.0", "checked": wb.now()}),
        ):
            return validator.validate_scenario(scn, require_live_devices=False)

    def test_warns_for_on_success_dependent_on_muted_track(self) -> None:
        scn = {
            "id": "scn-val-muted-edge",
            "name": "Muted on_success dependency",
            "nodes": [
                _make_node("a1", "phone-a", label="Muted sender"),
                _make_node("b1", "phone-b", label="Unmuted receiver"),
            ],
            "edges": [{"id": "e1", "from": "a1", "to": "b1", "condition": "on_success"}],
            "track_controls": {"phone-a": {"locked": False, "muted": True}},
        }
        res = self._validate(scn)
        muted_warnings = [w for w in res["warnings"] if "muted" in str(w.get("message") or "").lower()]
        self.assertTrue(muted_warnings, f"Expected muted-track warning, got: {res['warnings']}")

    def test_warns_for_var_binding_dependent_on_muted_track(self) -> None:
        scn = {
            "id": "scn-val-muted-var",
            "name": "Muted variable dependency",
            "nodes": [
                _make_node("a1", "phone-a", label="Muted source"),
                _make_node("b1", "phone-b", label="Unmuted consumer", inputs={"text": "{{node.a1.output}}"}),
            ],
            "edges": [{"id": "e1", "from": "a1", "to": "b1", "condition": "always"}],
            "track_controls": {"phone-a": {"locked": False, "muted": True}},
        }
        res = self._validate(scn)
        muted_warnings = [w for w in res["warnings"] if "muted" in str(w.get("message") or "").lower()]
        self.assertTrue(muted_warnings, f"Expected muted-track warning for var binding, got: {res['warnings']}")

    def test_absent_track_controls_does_not_crash_or_warn(self) -> None:
        scn = {
            "id": "scn-val-no-track",
            "name": "No track controls",
            "nodes": [
                _make_node("a1", "phone-a", label="Sender"),
                _make_node("b1", "phone-b", label="Receiver"),
            ],
            "edges": [{"id": "e1", "from": "a1", "to": "b1", "condition": "on_success"}],
        }
        res = self._validate(scn)
        self.assertIn("warnings", res)
        muted_warnings = [w for w in res["warnings"] if "muted" in str(w.get("message") or "").lower()]
        self.assertEqual(muted_warnings, [])


class TestTimelineNleUiInvariants(unittest.TestCase):
    def test_graph_renderer_nle_controls_and_states(self) -> None:
        text = (UI_DIR / "modules" / "graph-renderer.js").read_text(encoding="utf-8")
        for token in (
            "data-lane-lock",
            "data-lane-mute",
            "data-retime-wait",
            "data-ripple-delete",
            "data-ripple-toggle",
            "is-track-locked",
            "is-track-muted",
            "Muted (skipped)",
        ):
            self.assertIn(token, text, f"Missing '{token}' in ui/modules/graph-renderer.js")

    def test_board_interactions_timeline_drag_and_retime(self) -> None:
        text = (UI_DIR / "modules" / "board-interactions.js").read_text(encoding="utf-8")
        self.assertIn("application/x-puma-timeline-node", text)
        self.assertIn("retimeTimelineNode", text)
        self.assertTrue(
            "retime-wait" in text or "adjustNodeWaitMs" in text,
            "Expected 'retime-wait' or 'adjustNodeWaitMs' in ui/modules/board-interactions.js",
        )

    def test_canvas_js_track_controls_and_nle_helpers(self) -> None:
        text = (UI_DIR / "canvas.js").read_text(encoding="utf-8")
        for token in (
            "track_controls",
            "toggleTrackControl",
            "retimeTimelineNode",
            "rippleDeleteNodes",
        ):
            self.assertIn(token, text, f"Missing '{token}' in ui/canvas.js")

    def test_concept_shell_css_export_scopes_grid_is_3x2(self) -> None:
        css = (UI_DIR / "concept-shell.css").read_text(encoding="utf-8")
        blocks = re.findall(r"(?<![\w-])\.ic-j-scopes(?![\w-])\s*(?:,[^{]*)?\{([^}]*)\}", css)
        self.assertTrue(blocks, "Missing .ic-j-scopes rule block in ui/concept-shell.css")
        self.assertTrue(
            any("repeat(3" in body for body in blocks),
            f"Expected .ic-j-scopes to set repeat(3, ...), got: {blocks}",
        )


if __name__ == "__main__":
    unittest.main()
