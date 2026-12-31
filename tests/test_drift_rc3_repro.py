"""Operation DRIFT (DR-01): failing reproduction suite for RC3 iOS version drift.

Uses synthetic device identifiers only (never real UDIDs, Team IDs, or LAN IPs).
Against unmodified RC3 (af51210), the target-contract preflight and authorisation
tests fail because:
1. Empty ``packages=[]`` on discovered iOS devices causes validator.py to skip
   bundled Apple System apps entirely, leaving ``normal_run_readiness.quick_run_drift == False``.
2. Preflight exposes no structured ``version_decisions`` array identifying
   ``status == "known_mismatch"``, ``observed_version == "26.6.1"``,
   ``pinned_version == "26.2"``, and ``observation_source == "ios_os_derived_bundled_app"``.
3. ``scenario_engine.authorise_exploratory_execution()`` refuses bundled iOS drift
   with ``PermissionError: Exploratory authorisation requires a current version-drift blocker.``.
4. Unauthorised execution therefore passes preflight and hits a late
   ``action_runner._execute()`` exit 2 ``VersionMismatchError`` (``pre_activity_not_started``),
   halting the device with ``node_failed`` across both 3-distinct-steps and
   3-iteration-repeat structures.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import action_runner
import scenario_engine
import workbench as wb
from puma_canvas import test_device_registry
from puma_canvas.engine import scheduler, validator
from puma_canvas.engine.executor import _RunnerCompletion

SYNTH_UDID = "00008110-0000000000000006"
PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
DEV_ID = "dev-dfu-phone-6"


def _configured_research_root() -> Path | None:
    raw = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if raw:
        cand = Path(raw)
        if (cand / "puma").is_dir():
            return cand
    parent = REPO_ROOT.parent
    if (parent / "puma").is_dir():
        return parent
    return None


def _safari_defs() -> dict:
    research = _configured_research_root()
    if research is not None:
        defs = action_catalog.definitions(research)
        if "ios_safari" in defs:
            return defs
    return {
        "ios_safari": {
            "id": "ios_safari",
            "name": "Safari",
            "package": "com.apple.mobilesafari",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.safari.safari",
            "class_name": "Safari",
            "commit": PINNED_COMMIT,
            "needs_journal": False,
            "requires_account": False,
            "session_fields": [],
            "executable_on_host": True,
            "actions": [
                {
                    "id": "visit_url_new_tab",
                    "label": "Visit URL in new tab",
                    "fields": [
                        {
                            "name": "url_string",
                            "type": "str",
                            "kind": "url",
                            "required": True,
                            "label": "URL",
                        }
                    ],
                }
            ],
        }
    }


def _make_three_step_scenario(device_id: str) -> dict:
    """Three distinct Safari nodes without hardcoded require_app_version=False."""
    def _node(idx: int, url: str) -> dict:
        return {
            "id": f"n{idx}",
            "kind": "action",
            "app_id": "ios_safari",
            "action_id": "visit_url_new_tab",
            "label": f"Safari step {idx}",
            "device_id": device_id,
            "inputs": {"url_string": url},
            "assertions": {"check": "manual", "target": "", "expected": "Opened"},
        }

    return {
        "id": "scn-dr01-three-steps",
        "name": "DR-01 Safari 3-step",
        "revision": 1,
        "seed": 1,
        "nodes": [
            _node(1, "https://example.com/1"),
            _node(2, "https://example.com/2"),
            _node(3, "https://example.com/3"),
        ],
        "edges": [
            {"from": "n1", "to": "n2", "condition": "on_success"},
            {"from": "n2", "to": "n3", "condition": "on_success"},
        ],
    }


def _make_three_iter_repeat_scenario(device_id: str) -> dict:
    """One Safari node repeated 3 times without hardcoded require_app_version=False."""
    return {
        "id": "scn-dr01-three-repeat",
        "name": "DR-01 Safari 3-iter repeat",
        "revision": 1,
        "seed": 1,
        "nodes": [
            {
                "id": "n1",
                "kind": "action",
                "app_id": "ios_safari",
                "action_id": "visit_url_new_tab",
                "label": "Safari repeat x3",
                "device_id": device_id,
                "inputs": {"url_string": "https://example.com/repeat"},
                "repeat": {"count": 3, "delay_ms": 0},
                "assertions": {"check": "manual", "target": "", "expected": "Opened"},
            }
        ],
        "edges": [],
    }


class TestDriftRC3Repro(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-dr01-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name).resolve()
        wb.PREVIEW_ONLY = False
        wb.setup()
        self._seed_dfu_phone_6()
        self._defs = _safari_defs()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def _seed_dfu_phone_6(self) -> None:
        now_ts = wb.now()
        details = {
            "state": "device",
            "transport": "USB",
            "platform": "ios",
            "form_factor": "physical",
            "is_synthetic": False,
            "device_origin": "physical",
            "origin_provenance": "ios_discovery",
            "model": "iPhone",
            "manufacturer": "Apple",
            "os_version": "26.6.1",
            "android": "",
            "packages": [],
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (DEV_ID, SYNTH_UDID, "DFU Phone 6", now_ts, json.dumps(details)),
            )
            db.execute(
                """INSERT INTO device_epochs
                   (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, created_by)
                   VALUES (?, ?, 1, 'Epoch 1', 'ios_discovery', ?, 1, '26.6.1', 'test')""",
                ("ep-dfu6-1", DEV_ID, now_ts),
            )
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'synthetic DR-01')""",
                ("al-dfu6-hw", DEV_ID, SYNTH_UDID, now_ts, now_ts),
            )
            endpoint_sha = hashlib.sha256(SYNTH_UDID.encode("utf-8")).hexdigest()
            db.execute(
                """INSERT INTO discovery_snapshots
                   (id, device_id, epoch_id, observed_at, source, connection_state, transport, os_version, summary_json)
                   VALUES (?, ?, 'ep-dfu6-1', ?, 'ios_discovery', 'device', 'USB', '26.6.1', ?)""",
                ("ds-dfu6-1", DEV_ID, now_ts, json.dumps({"selected_endpoint_sha256": endpoint_sha})),
            )
            test_device_registry.record_pledge(
                db,
                DEV_ID,
                confirmed_serial=SYNTH_UDID,
                pledge=test_device_registry.PLEDGE,
            )

    def _macos_patches(self):
        return (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch(
                "shutil.which",
                side_effect=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None,
            ),
            mock.patch.object(
                wb,
                "appium_health",
                return_value={
                    "reachable": True,
                    "ready": True,
                    "version": "3.9.1",
                    "checked": wb.now(),
                },
            ),
            mock.patch.object(action_catalog, "definitions", return_value=self._defs),
        )

    def _validate(self, scn: dict) -> dict:
        p1, p2, p3, p4 = self._macos_patches()
        with p1, p2, p3, p4:
            return validator.validate_scenario(scn, require_live_devices=True)

    def _assert_preflight_dr01_contract(self, val: dict, *, expected_node_count: int) -> None:
        readiness = val.get("normal_run_readiness") or {}
        self.assertIs(
            readiness.get("quick_run_drift"),
            True,
            f"Expected quick_run_drift=True for bundled iOS 26.6.1 vs pin 26.2; got readiness={readiness!r}",
        )
        decisions = val.get("version_decisions")
        self.assertIsInstance(
            decisions,
            list,
            f"Expected structured version_decisions list on preflight response; got keys={sorted(val.keys())}",
        )
        self.assertEqual(len(decisions), expected_node_count)
        for dec in decisions:
            self.assertEqual(dec.get("status"), "known_mismatch")
            self.assertEqual(dec.get("observed_version"), "26.6.1")
            self.assertEqual(dec.get("pinned_version"), "26.2")
            self.assertEqual(dec.get("observation_source"), "ios_os_derived_bundled_app")

    def test_dr01_three_steps_preflight_exposes_os_derived_drift_and_quick_run_drift(self) -> None:
        scn = _make_three_step_scenario(DEV_ID)
        val = self._validate(scn)
        self._assert_preflight_dr01_contract(val, expected_node_count=3)

    def test_dr01_three_iteration_repeat_preflight_exposes_os_derived_drift_and_quick_run_drift(self) -> None:
        scn = _make_three_iter_repeat_scenario(DEV_ID)
        val = self._validate(scn)
        self._assert_preflight_dr01_contract(val, expected_node_count=1)

    def test_dr01_authorise_exploratory_accepts_bundled_ios_os_derived_drift(self) -> None:
        scn = _make_three_step_scenario(DEV_ID)
        val = self._validate(scn)
        p1, p2, p3, p4 = self._macos_patches()
        with p1, p2, p3, p4:
            grant = scenario_engine.authorise_exploratory_execution(
                scn,
                val["fingerprint"],
                mode="complete",
                direct_local_run=True,
            )
        self.assertTrue(isinstance(grant, str) and len(grant) >= 32)

    def _run_unauthorised_via_scheduler(self, scn: dict) -> tuple[list[dict], list[tuple], list[dict]]:
        visited: list[tuple] = []
        exec_calls: list[dict] = []

        class _FakeRemote:
            capabilities = {"platformVersion": "26.6.1"}
            page_source = "<XCUIElementTypeApplication />"

            def quit(self) -> None:
                pass

        class _FakeIOSDriver:
            def __init__(self) -> None:
                self.driver = _FakeRemote()

            def _ios_version(self) -> str:
                return "26.6.1"

            def get_app_version(self) -> str:
                return "26.6.1"

        class _FakeSafari:
            def __init__(self, device, appium_server="", desired_capabilities=None) -> None:
                self.driver = _FakeIOSDriver()
                self.app_popups = []
                self.states = []

            def visit_url_new_tab(self, url_string: str) -> None:
                visited.append(("visit_url_new_tab", url_string))

        def _boundary_exec(cfg: dict, serial: str, out_dir: Path, timeout_s: float, cancel_ev: threading.Event):
            out_dir.mkdir(parents=True, exist_ok=True)
            exec_calls.append({
                "node_id": (cfg.get("provenance") or {}).get("node_id") or cfg.get("action_iteration_id"),
                "require_app_version": (cfg.get("policies") or {}).get("require_app_version"),
                "action_iteration": cfg.get("action_iteration"),
            })
            rc = action_runner._execute(cfg, _FakeSafari, {}, serial, out_dir, "", "")
            results_path = next(out_dir.rglob("results.json"), None)
            msg = ""
            if results_path is not None:
                rep = json.loads(results_path.read_text(encoding="utf-8"))
                vc = (rep.get("scenarios") or {}).get("version-check") or {}
                msg = str(vc.get("observation_code") or "")
                exec_calls[-1]["exception_type"] = str(((vc.get("diagnostics") or {}).get("exception_type")) or "")
                exec_calls[-1]["outcome_status"] = str(vc.get("outcome_status") or "")
            exec_calls[-1]["exit_code"] = rc
            return _RunnerCompletion(rc, msg)

        srun_id = "srun-dr01-" + scn["id"].rsplit("-", 1)[-1]
        now_ts = wb.now()
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'running', ?, 'Executing', '{}', '{}')""",
                (srun_id, scn["id"], now_ts),
            )
            for node in scn["nodes"]:
                db.execute(
                    """INSERT INTO scenario_node_runs
                       (scenario_run_id, node_id, device_id, attempt, state)
                       VALUES (?, ?, ?, 1, 'pending')""",
                    (srun_id, node["id"], node["device_id"]),
                )

        devs = {d["id"]: d for d in wb.devices()}
        p1, p2, p3, p4 = self._macos_patches()
        with p1, p2, p3, p4:
            scheduler._execute_scenario_worker(
                srun_id,
                scn,
                scenario_engine.ExecutionStop(),
                node_executor=_boundary_exec,
                mode="complete",
                devices=devs,
            )

        with wb.transaction() as db:
            node_rows = [
                dict(r)
                for r in db.execute(
                    "SELECT node_id, state, outcome, error FROM scenario_node_runs WHERE scenario_run_id=? ORDER BY node_id",
                    (srun_id,),
                ).fetchall()
            ]
        return exec_calls, visited, node_rows

    def test_dr01_three_steps_unauthorised_runtime_reproduces_late_halt(self) -> None:
        scn = _make_three_step_scenario(DEV_ID)
        val = self._validate(scn)
        # On RC4, preflight detects bundled iOS version drift; unauthorised runtime still halts strictly.
        self.assertIs((val.get("normal_run_readiness") or {}).get("quick_run_drift"), True)

        exec_calls, visited, node_rows = self._run_unauthorised_via_scheduler(scn)
        self.assertEqual(len(exec_calls), 1)
        self.assertIs(exec_calls[0]["require_app_version"], True)
        self.assertEqual(exec_calls[0]["exit_code"], 2)
        self.assertEqual(exec_calls[0]["exception_type"], "VersionMismatchError")
        self.assertEqual(exec_calls[0]["outcome_status"], "pre_activity_not_started")
        self.assertEqual(visited, [])

        states = [r["state"] for r in node_rows]
        self.assertEqual(states.count("failed"), 1, f"node_rows={node_rows!r}")
        self.assertEqual(states.count("skipped"), 2, f"node_rows={node_rows!r}")
        failed_row = next(r for r in node_rows if r["state"] == "failed")
        self.assertIn("26.6.1", failed_row["error"])
        self.assertIn("26.2", failed_row["error"])
        for skipped_row in (r for r in node_rows if r["state"] == "skipped"):
            self.assertIn("node_failed", skipped_row["outcome"])

    def test_dr01_three_iteration_repeat_unauthorised_runtime_reproduces_late_halt(self) -> None:
        scn = _make_three_iter_repeat_scenario(DEV_ID)
        val = self._validate(scn)
        self.assertIs((val.get("normal_run_readiness") or {}).get("quick_run_drift"), True)

        exec_calls, visited, node_rows = self._run_unauthorised_via_scheduler(scn)
        self.assertEqual(len(exec_calls), 1)
        self.assertIs(exec_calls[0]["require_app_version"], True)
        self.assertEqual(exec_calls[0]["exit_code"], 2)
        self.assertEqual(exec_calls[0]["exception_type"], "VersionMismatchError")
        self.assertEqual(exec_calls[0]["outcome_status"], "pre_activity_not_started")
        self.assertEqual(visited, [])
        self.assertEqual(len(node_rows), 1)
        self.assertEqual(node_rows[0]["state"], "failed")
        self.assertIn("26.6.1", node_rows[0]["error"])
        self.assertIn("26.2", node_rows[0]["error"])


if __name__ == "__main__":
    unittest.main()
