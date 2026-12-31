"""Operation DRIFT tests: DR-02 through DR-07 authorisation, exceptions, recovery & export parity.

Uses synthetic device identifiers only (never real UDIDs, Team IDs, or LAN IPs).
Strictly isolated temporary DATA directories; zero live handset or ADB commands.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import action_runner
import export as export_mod
import journal_store
import scenario_engine as se
import workbench as wb
from puma_canvas import normal_admission, test_device_registry, version_policy
from puma_canvas.engine import scheduler, validator
from puma_canvas.engine.executor import _RunnerCompletion

SYNTH_IOS_UDID = "00008110-0000000000000006"
SYNTH_IOS_DEV_ID = "dev-synth-ios-6"
SYNTH_ANDROID_SERIAL = "SER-SYNTH-AND-1"
SYNTH_ANDROID_HW = "HW-SYNTH-AND-1"
SYNTH_ANDROID_DEV_ID = "dev-synth-and-1"
PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
ALT_COMMIT = "1111111111111111111111111111111111111111"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _test_defs() -> dict:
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
                    "fields": [{"name": "url_string", "type": "str", "kind": "url", "required": True, "label": "URL"}],
                },
                {
                    "id": "close_all_tabs",
                    "label": "Close all tabs",
                    "fields": [],
                },
            ],
        },
        "ios_whatsapp": {
            "id": "ios_whatsapp",
            "name": "WhatsApp",
            "package": "net.whatsapp.WhatsApp",
            "platform": "ios",
            "version": "25.10.72",
            "module": "puma.apps.ios.whatsapp.whatsapp",
            "class_name": "WhatsApp",
            "commit": PINNED_COMMIT,
            "needs_journal": False,
            "requires_account": False,
            "session_fields": [],
            "executable_on_host": True,
            "actions": [
                {
                    "id": "open_app",
                    "label": "Open WhatsApp",
                    "fields": [],
                },
            ],
        },
        "google_chrome": {
            "id": "google_chrome",
            "name": "Google Chrome",
            "package": "com.android.chrome",
            "platform": "android",
            "version": "157.0.8103.80",
            "module": "puma.apps.google_chrome",
            "class_name": "GoogleChrome",
            "commit": PINNED_COMMIT,
            "session_fields": [],
            "actions": [
                {
                    "id": "visit_url_new_tab",
                    "label": "Visit URL in new tab",
                    "fields": [{"name": "url_string", "required": True, "kind": "str"}],
                },
            ],
        },
        "bundled_local_app": {
            "id": "bundled_local_app",
            "name": "Bundled Test App",
            "package": "com.example.bundled",
            "platform": "android",
            "version": "1.0.0",
            "module": "example.bundled",
            "class_name": "BundledApp",
            "commit": "not-a-git-commit",
            "bundle_path": "local/bundle",
            "session_fields": [],
            "actions": [
                {"id": "ping", "label": "Ping", "fields": []},
            ],
        },
    }


def _ready_appium() -> dict:
    return {"reachable": True, "ready": True, "version": "3.9.1", "checked": wb.now()}


def _save_scn(scn: dict) -> dict:
    norm = se.normalize_scenario(scn)
    now_ts = wb.now()
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO scenarios (id, name, revision, seed, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (norm["id"], norm["name"], norm["revision"], norm["seed"], json.dumps(norm), now_ts, now_ts),
        )
        db.execute(
            "INSERT OR REPLACE INTO scenario_revisions (scenario_id, revision, name, body, saved_at) VALUES (?, ?, ?, ?, ?)",
            (norm["id"], norm["revision"], norm["name"], json.dumps(norm), now_ts),
        )
    return norm


def _safari_node(nid: str, url: str = "https://example.com/1", *, device_id: str = SYNTH_IOS_DEV_ID,
                 action_id: str = "visit_url_new_tab", repeat_count: int = 1) -> dict:
    node = {
        "id": nid,
        "kind": "action",
        "app_id": "ios_safari",
        "action_id": action_id,
        "label": f"Safari {nid}",
        "device_id": device_id,
        "inputs": {"url_string": url} if action_id == "visit_url_new_tab" else {},
        "assertions": {"check": "manual", "target": "", "expected": "Opened"},
    }
    if repeat_count > 1:
        node["repeat"] = {"count": repeat_count, "delay_ms": 0}
    return node


class _BaseDriftCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-drift-b-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name).resolve()
        wb.PREVIEW_ONLY = False
        wb.setup()
        self._orig_env = {
            k: os.environ.get(k)
            for k in ("PUMA_NORMAL_BENCH_PROFILE_SHA256", "PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI")
        }
        for k in self._orig_env:
            os.environ.pop(k, None)
        self._defs = _test_defs()
        self._seed_ios_device()
        self._seed_android_device()

    def tearDown(self) -> None:
        for k, v in self._orig_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def _seed_ios_device(
        self,
        *,
        dev_id: str = SYNTH_IOS_DEV_ID,
        serial: str = SYNTH_IOS_UDID,
        hw_serial: str = SYNTH_IOS_UDID,
        os_version: str = "26.6.1",
        epoch_id: str = "ep-ios-1",
        state: str = "device",
        pledge: bool = True,
        last_seen: str | None = None,
    ) -> None:
        now_ts = wb.now() if last_seen is None else last_seen
        details = {
            "state": state,
            "transport": "USB",
            "platform": "ios",
            "form_factor": "physical",
            "is_synthetic": False,
            "device_origin": "physical",
            "origin_provenance": "ios_discovery",
            "model": "iPhone",
            "manufacturer": "Apple",
            "os_version": os_version,
            "android": "",
            "packages": [],
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (dev_id, serial, "Synth iPhone 6", now_ts, json.dumps(details)),
            )
            db.execute("UPDATE device_epochs SET is_active = 0 WHERE device_id = ?", (dev_id,))
            db.execute(
                """INSERT OR REPLACE INTO device_epochs
                   (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, created_by)
                   VALUES (?, ?, 1, 'Epoch 1', 'ios_discovery', ?, 1, ?, 'test')""",
                (epoch_id, dev_id, now_ts or wb.now(), os_version),
            )
            db.execute(
                """INSERT OR REPLACE INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'synth')""",
                (f"al-{dev_id}-hw", dev_id, hw_serial, wb.now(), wb.now()),
            )
            db.execute(
                """INSERT OR REPLACE INTO discovery_snapshots
                   (id, device_id, epoch_id, observed_at, source, connection_state, transport, os_version, summary_json)
                   VALUES (?, ?, ?, ?, 'ios_discovery', ?, 'USB', ?, ?)""",
                (
                    f"ds-{dev_id}-{epoch_id}",
                    dev_id,
                    epoch_id,
                    now_ts or wb.now(),
                    state,
                    os_version,
                    json.dumps({"selected_endpoint_sha256": _sha(serial)}),
                ),
            )
            if pledge:
                test_device_registry.record_pledge(
                    db,
                    dev_id,
                    confirmed_serial=serial,
                    pledge=test_device_registry.PLEDGE,
                )

    def _seed_android_device(
        self,
        *,
        dev_id: str = SYNTH_ANDROID_DEV_ID,
        serial: str = SYNTH_ANDROID_SERIAL,
        chrome_version: str = "157.0.8103.80",
        chrome_build: str = "8103080",
        bundled_version: str = "1.0.0",
        pkg_scan_ts: str | None = None,
        epoch_id: str = "ep-and-1",
        state: str = "device",
        pledge: bool = True,
    ) -> None:
        now_ts = wb.now()
        scan_ts = now_ts if pkg_scan_ts is None else pkg_scan_ts
        packages = [
            {"package": "com.android.chrome", "app_version": chrome_version, "app_build": chrome_build},
            {"package": "com.example.bundled", "app_version": bundled_version, "app_build": "1"},
        ]
        details = {
            "state": state,
            "transport": "USB",
            "platform": "android",
            "form_factor": "physical",
            "is_synthetic": False,
            "device_origin": "physical",
            "origin_provenance": "adb_discovery",
            "model": "Pixel 8",
            "manufacturer": "Google",
            "android": "16",
            "os_version": "16",
            "packages": packages,
            "package_scan": scan_ts,
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (dev_id, serial, "Synth Android 1", now_ts, json.dumps(details)),
            )
            db.execute("UPDATE device_epochs SET is_active = 0 WHERE device_id = ?", (dev_id,))
            db.execute(
                """INSERT OR REPLACE INTO device_epochs
                   (id, device_id, epoch_number, label, reason, started_at, is_active, os_version, created_by)
                   VALUES (?, ?, 1, 'Epoch 1', 'adb_discovery', ?, 1, '16', 'test')""",
                (epoch_id, dev_id, now_ts),
            )
            db.execute(
                """INSERT OR REPLACE INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'synth')""",
                (f"al-{dev_id}-hw", dev_id, SYNTH_ANDROID_HW, now_ts, now_ts),
            )
            db.execute(
                """INSERT OR REPLACE INTO discovery_snapshots
                   (id, device_id, epoch_id, observed_at, source, connection_state, transport, os_version, summary_json)
                   VALUES (?, ?, ?, ?, 'adb_discovery', ?, 'USB', '16', ?)""",
                (
                    f"ds-{dev_id}-{epoch_id}",
                    dev_id,
                    epoch_id,
                    now_ts,
                    state,
                    json.dumps({"selected_endpoint_sha256": _sha(serial)}),
                ),
            )
            if pledge:
                test_device_registry.record_pledge(
                    db,
                    dev_id,
                    confirmed_serial=serial,
                    pledge=test_device_registry.PLEDGE,
                )

    def _env_patches(self, *, host_os: str = "darwin", appium: dict | None = None, defs: dict | None = None):
        return (
            mock.patch.object(sys, "platform", host_os),
            mock.patch(
                "shutil.which",
                side_effect=lambda name: f"/usr/bin/{name}" if (host_os == "darwin" and name in {"xcrun", "xcodebuild"}) else None,
            ),
            mock.patch.object(wb, "appium_health", return_value=appium or _ready_appium()),
            mock.patch.object(action_catalog, "definitions", return_value=defs or self._defs),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
        )

    def _validate(self, scn: dict, *, host_os: str = "darwin", appium: dict | None = None, defs: dict | None = None) -> dict:
        p1, p2, p3, p4, p5 = self._env_patches(host_os=host_os, appium=appium, defs=defs)
        with p1, p2, p3, p4, p5:
            return validator.validate_scenario(scn, require_live_devices=True)

    def _make_fake_safari_executor(self, observed_ver: str, visited: list, exec_calls: list):
        class _FakeRemote:
            capabilities = {"platformVersion": observed_ver, "udid": SYNTH_IOS_UDID}
            session_id = "fake-sess-drift-1"
            page_source = "<XCUIElementTypeApplication />"

            def quit(self) -> None:
                pass

        class _FakeIOSDriver:
            def __init__(self) -> None:
                self.driver = _FakeRemote()

            def _ios_version(self) -> str:
                return observed_ver

            def get_app_version(self) -> str:
                return observed_ver

        class _FakeSafari:
            def __init__(self, device, appium_server="", desired_capabilities=None) -> None:
                self.driver = _FakeIOSDriver()
                self.app_popups = []
                self.states = []

            def visit_url_new_tab(self, url_string: str) -> None:
                visited.append(("visit_url_new_tab", url_string))

        def _exec(cfg: dict, serial: str, out_dir: Path, timeout_s: float, cancel_ev: threading.Event):
            out_dir.mkdir(parents=True, exist_ok=True)
            exec_calls.append({
                "node_id": (cfg.get("provenance") or {}).get("node_id"),
                "require_app_version": (cfg.get("policies") or {}).get("require_app_version"),
                "version_decision_mode": cfg.get("version_decision_mode", ""),
                "remembered_exception_id": cfg.get("remembered_exception_id", ""),
                "parent_scenario_run_id": cfg.get("parent_scenario_run_id", ""),
                "exploratory_installation": cfg.get("exploratory_installation"),
            })
            rc = action_runner._execute(
                cfg, _FakeSafari, {}, serial, out_dir, "", "",
                direct_hw_sha=_sha(serial) if cfg.get("direct_local_run") else "",
            )
            msg = ""
            res_path = next(out_dir.rglob("results.json"), None)
            if res_path is not None:
                rep = json.loads(res_path.read_text(encoding="utf-8"))
                vc = (rep.get("scenarios") or {}).get("version-check") or {}
                msg = str(vc.get("observation_code") or "")
            return _RunnerCompletion(rc, msg)

        return _exec

    def _run_via_start_or_worker(self, scn: dict, *, node_executor, exploratory_grant: str = "",
                                 parent_scenario_run_id: str = "", remembered_exception_ids=None,
                                 direct_local_run: bool = False, host_os: str = "darwin") -> dict:
        p1, p2, p3, p4, p5 = self._env_patches(host_os=host_os)
        with p1, p2, p3, p4, p5:
            val = validator.validate_scenario(scn, require_live_devices=True)
            kwargs = {
                "mode": "complete",
                "confirmed_physical_artifacts": True,
                "synchronous": True,
                "node_executor": node_executor,
                "exploratory_grant": exploratory_grant,
                "parent_scenario_run_id": parent_scenario_run_id,
                "remembered_exception_ids": remembered_exception_ids,
            }
            if direct_local_run:
                adm_payload = {
                    "scenario": scn,
                    "checked_fingerprint": val["fingerprint"],
                    "owned_plan_digest": val["quick_run_plan_digest"],
                    "confirmed_physical_artifacts": True,
                    "direct_local_run": True,
                    "mode": "complete",
                    "iterations": 1,
                    "selected_node_ids": [],
                    "exploratory_grant": exploratory_grant,
                    "remembered_exception_ids": list(remembered_exception_ids or []),
                    "parent_scenario_run_id": parent_scenario_run_id,
                }
                if val["quick_run_plan_digest"]:
                    tok = normal_admission.issue(adm_payload)
                    bench_sha, owned, perms, is_direct = normal_admission.consume_execution_scope_v2(
                        {**adm_payload, "normal_approval": tok}
                    )
                    kwargs["direct_local_run"] = is_direct
                    kwargs["normal_bench_sha256"] = bench_sha
                    kwargs["normal_plan_digest"] = owned
                    kwargs["normal_device_permissions"] = perms
                else:
                    kwargs["direct_local_run"] = True
                    kwargs["normal_plan_digest"] = val["quick_run_plan_digest"]
            return se.start_scenario_execution(scn, **kwargs)


class TestDriftAuthorisationAndExceptions(_BaseDriftCase):
    # --- DR-02: exact match uses strict path; known drift offers choices; cancel makes zero dispatches ---
    def test_dr02_exact_match_strict_and_known_drift_cancel_dispatches_zero(self) -> None:
        self._seed_ios_device(os_version="26.2")
        scn_exact = _save_scn({
            "id": "scn-dr02-exact",
            "name": "DR-02 Exact Match",
            "revision": 1,
            "seed": 1,
            "nodes": [_safari_node("n1")],
            "edges": [],
        })
        val_exact = self._validate(scn_exact)
        nr_exact = val_exact["normal_run_readiness"]
        self.assertFalse(nr_exact["quick_run_drift"])
        self.assertFalse(nr_exact["can_request_one_drift_run"])
        self.assertEqual(nr_exact["version_drift_summary"]["status"], "exact_match")
        self.assertEqual(val_exact["version_decisions"][0]["status"], "exact_match")
        self.assertEqual(val_exact["layers"]["operational"]["version_decisions"], val_exact["version_decisions"])

        # Switch device to drifted iOS 26.6.1
        self._seed_ios_device(os_version="26.6.1")
        scn_drift = _save_scn({
            "id": "scn-dr02-drift",
            "name": "DR-02 Drift",
            "revision": 1,
            "seed": 1,
            "nodes": [_safari_node("n1")],
            "edges": [],
        })
        val_drift = self._validate(scn_drift)
        nr_drift = val_drift["normal_run_readiness"]
        self.assertTrue(nr_drift["quick_run_drift"])
        self.assertTrue(nr_drift["can_request_one_drift_run"])
        vds = nr_drift["version_drift_summary"]
        self.assertEqual(vds["status"], "known_mismatch")
        self.assertTrue(vds["exception_eligible"])
        self.assertTrue(vds["remember_eligible"])
        self.assertEqual(val_drift["version_decisions"][0]["observation_source"], "ios_os_derived_bundled_app")
        self.assertTrue(val_drift["version_decisions"][0]["is_os_derived"])

        # Cancel / no authorisation makes zero dispatches
        visited, calls = [], []
        exec_fn = self._make_fake_safari_executor("26.6.1", visited, calls)
        with self.assertRaises(ValueError):
            self._run_via_start_or_worker(scn_drift, node_executor=exec_fn)
        self.assertEqual(calls, [])
        self.assertEqual(visited, [])

    # --- DR-03: late drift -> review without blind retry -> Run once executes 1 nav -> second prompts again ---
    def test_dr03_late_drift_review_run_once_and_second_launch_prompts_again(self) -> None:
        self._seed_ios_device(os_version="26.2")
        scn = _save_scn({
            "id": "scn-dr03",
            "name": "DR-03 Late Drift",
            "revision": 1,
            "seed": 1,
            "nodes": [_safari_node("n1", "https://example.com/once")],
            "edges": [],
        })
        visited_1, calls_1 = [], []
        exec_late = self._make_fake_safari_executor("26.6.1", visited_1, calls_1)
        run1 = self._run_via_start_or_worker(scn, node_executor=exec_late, direct_local_run=True)
        self.assertEqual(run1["state"], "failed")
        self.assertEqual(len(calls_1), 1)
        self.assertIs(calls_1[0]["require_app_version"], True)
        self.assertEqual(visited_1, [])

        # Recovery plan sees persisted late observation 26.6.1 without blind retry
        p1, p2, p3, p4, p5 = self._env_patches()
        with p1, p2, p3, p4, p5:
            rec = se.prepare_mismatch_recovery(scenario_run_id=run1["id"])
        self.assertEqual(rec["failed_node_ids"], ["n1"])
        self.assertEqual(rec["safe_recommended_node_ids"], ["n1"])
        self.assertFalse(rec["has_uncertain"])
        self.assertTrue(rec["can_resume_safely"])
        self.assertEqual(rec["version_decisions"][0]["status"], "conflicting")

        # Update device discovery snapshot to match live 26.6.1 so fresh reading is unambiguous
        self._seed_ios_device(os_version="26.6.1")
        with p1, p2, p3, p4, p5:
            val_fresh = validator.validate_scenario(scn, require_live_devices=True)
            grant = se.authorise_exploratory_execution(
                scn, val_fresh["fingerprint"], mode="complete", direct_local_run=True, exception_scope="once",
            )
        visited_2, calls_2 = [], []
        exec_ok = self._make_fake_safari_executor("26.6.1", visited_2, calls_2)
        run2 = self._run_via_start_or_worker(
            scn,
            node_executor=exec_ok,
            exploratory_grant=grant,
            parent_scenario_run_id=run1["id"],
            direct_local_run=True,
        )
        self.assertEqual(run2["state"], "completed_with_review")
        self.assertEqual(visited_2, [("visit_url_new_tab", "https://example.com/once")])
        self.assertIs(calls_2[0]["require_app_version"], False)
        self.assertEqual(calls_2[0]["version_decision_mode"], "exploratory_once")
        self.assertEqual(calls_2[0]["parent_scenario_run_id"], run1["id"])

        # Journal links run2 to run1 while leaving run1 intact
        with wb.transaction() as db:
            r1_state = db.execute("SELECT state FROM scenario_runs WHERE id=?", (run1["id"],)).fetchone()["state"]
            self.assertEqual(r1_state, "failed")
        entries_r2 = journal_store.query_entries({"scenario_run_id": run2["id"]})["entries"]
        self.assertEqual(entries_r2[0]["parent_scenario_run_id"], run1["id"])
        self.assertEqual(entries_r2[0]["version_decision_mode"], "exploratory_once")

        # Second launch without new grant prompts/blocks again
        visited_3, calls_3 = [], []
        with self.assertRaises(ValueError):
            self._run_via_start_or_worker(
                scn, node_executor=self._make_fake_safari_executor("26.6.1", visited_3, calls_3), direct_local_run=True,
            )
        self.assertEqual(visited_3, [])
        self.assertEqual(calls_3, [])

    # --- DR-04: 3-step & 3-iter recovery, earlier passed step, uncertain outcome, original rows untouched ---
    def test_dr04_recovery_three_step_three_iter_partial_and_uncertain(self) -> None:
        # 1. 3-distinct-step halted at n1 with pre_activity_not_started
        scn3 = _save_scn({
            "id": "scn-dr04-3step",
            "name": "DR-04 3-step",
            "revision": 1,
            "seed": 1,
            "nodes": [
                _safari_node("n1", "https://example.com/1"),
                _safari_node("n2", "https://example.com/2"),
                _safari_node("n3", "https://example.com/3"),
            ],
            "edges": [
                {"from": "n1", "to": "n2", "condition": "on_success"},
                {"from": "n2", "to": "n3", "condition": "on_success"},
            ],
        })
        self._seed_ios_device(os_version="26.2")
        srun_id = "srun-dr04-3step"
        now_ts = wb.now()
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'running', ?, 'Exec', '{}', '{}')""",
                (srun_id, scn3["id"], now_ts),
            )
            for nid in ("n1", "n2", "n3"):
                db.execute(
                    "INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, ?, ?, 1, 'pending')",
                    (srun_id, nid, SYNTH_IOS_DEV_ID),
                )
        visited, calls = [], []
        devs = {d["id"]: d for d in wb.devices()}
        p1, p2, p3, p4, p5 = self._env_patches()
        with p1, p2, p3, p4, p5:
            scheduler._execute_scenario_worker(
                srun_id, scn3, se.ExecutionStop(),
                node_executor=self._make_fake_safari_executor("26.6.1", visited, calls),
                mode="complete", devices=devs,
            )
            with wb.transaction() as db:
                orig_rows = [
                    dict(r) for r in db.execute(
                        "SELECT node_id, state, outcome, error FROM scenario_node_runs WHERE scenario_run_id=? ORDER BY node_id",
                        (srun_id,),
                    ).fetchall()
                ]
            rec3 = se.prepare_mismatch_recovery(scenario_run_id=srun_id)
        self.assertEqual([r["state"] for r in orig_rows], ["failed", "skipped", "skipped"])
        self.assertEqual(rec3["completed_node_ids"], [])
        self.assertEqual(rec3["failed_node_ids"], ["n1"])
        self.assertEqual(rec3["skipped_node_ids"], ["n2", "n3"])
        self.assertEqual(rec3["safe_recommended_node_ids"], ["n1", "n2", "n3"])
        self.assertTrue(rec3["can_resume_safely"])

        # Prepare recovery from journal entry ID works too & never mutates original rows
        j_failed = journal_store.query_entries({"scenario_run_id": srun_id})["entries"]
        with p1, p2, p3, p4, p5:
            rec_je = se.prepare_mismatch_recovery(journal_entry_id=j_failed[0]["id"])
        self.assertEqual(rec_je["scenario_run_id"], srun_id)
        with wb.transaction() as db:
            after_rows = [
                dict(r) for r in db.execute(
                    "SELECT node_id, state, outcome, error FROM scenario_node_runs WHERE scenario_run_id=? ORDER BY node_id",
                    (srun_id,),
                ).fetchall()
            ]
        self.assertEqual(orig_rows, after_rows)

        # 2. 3-iteration repeat structure
        scn_rep = _save_scn({
            "id": "scn-dr04-rep",
            "name": "DR-04 Repeat",
            "revision": 1,
            "seed": 1,
            "nodes": [_safari_node("n1", "https://example.com/r", repeat_count=3)],
            "edges": [],
        })
        srun_rep = "srun-dr04-rep"
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'failed', ?, 'Failed', '{}', ?)""",
                (
                    srun_rep, scn_rep["id"], now_ts,
                    json.dumps({
                        "attempt_history": [
                            {"node_id": "n1", "action_iteration": 1, "state": "failed", "outcome_status": "pre_activity_not_started"}
                        ]
                    }),
                ),
            )
            db.execute(
                "INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state, outcome) VALUES (?, 'n1', ?, 1, 'failed', 'Version mismatch')",
                (srun_rep, SYNTH_IOS_DEV_ID),
            )
        with p1, p2, p3, p4, p5:
            rec_rep = se.prepare_mismatch_recovery(scenario_run_id=srun_rep)
        self.assertEqual(rec_rep["failed_node_ids"], ["n1"])
        self.assertEqual(rec_rep["safe_recommended_node_ids"], ["n1"])
        self.assertTrue(rec_rep["can_resume_safely"])

        # 3. Earlier succeeded step + uncertain outcome -> zero unintended replay
        srun_mix = "srun-dr04-mix"
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'failed', ?, 'Mixed', '{}', ?)""",
                (
                    srun_mix, scn3["id"], now_ts,
                    json.dumps({
                        "attempt_history": [
                            {"node_id": "n1", "state": "passed", "outcome_status": "activity_observed_completed"},
                            {"node_id": "n2", "state": "failed", "outcome_status": "pre_activity_not_started"},
                        ]
                    }),
                ),
            )
            db.execute("INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n1', ?, 1, 'passed')", (srun_mix, SYNTH_IOS_DEV_ID))
            db.execute("INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n2', ?, 1, 'failed')", (srun_mix, SYNTH_IOS_DEV_ID))
            db.execute("INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n3', ?, 1, 'skipped')", (srun_mix, SYNTH_IOS_DEV_ID))
        with p1, p2, p3, p4, p5:
            rec_mix = se.prepare_mismatch_recovery(scenario_run_id=srun_mix)
        self.assertEqual(rec_mix["completed_node_ids"], ["n1"])
        self.assertEqual(rec_mix["safe_recommended_node_ids"], ["n2", "n3"])
        self.assertTrue(rec_mix["can_resume_safely"])

        srun_unc = "srun-dr04-unc"
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'completed_with_review', ?, 'Uncertain', '{}', ?)""",
                (
                    srun_unc, scn3["id"], now_ts,
                    json.dumps({
                        "attempt_history": [
                            {"node_id": "n1", "state": "passed", "outcome_status": "activity_observed_completed"},
                            {"node_id": "n2", "state": "inconclusive", "outcome_status": "uncertain_outcome"},
                        ]
                    }),
                ),
            )
            db.execute("INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n1', ?, 1, 'passed')", (srun_unc, SYNTH_IOS_DEV_ID))
            db.execute("INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n2', ?, 1, 'inconclusive')", (srun_unc, SYNTH_IOS_DEV_ID))
            db.execute("INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n3', ?, 1, 'skipped')", (srun_unc, SYNTH_IOS_DEV_ID))
        with p1, p2, p3, p4, p5:
            rec_unc = se.prepare_mismatch_recovery(scenario_run_id=srun_unc)
        self.assertEqual(rec_unc["uncertain_node_ids"], ["n2"])
        self.assertTrue(rec_unc["has_uncertain"])
        self.assertFalse(rec_unc["can_resume_safely"])
        self.assertNotIn("n1", rec_unc["safe_recommended_node_ids"])
        self.assertNotIn("n2", rec_unc["safe_recommended_node_ids"])

        # 5. Partial repeat (iter 1 passed, iter 2 failed pre_activity_not_started) -> no blind replay
        srun_prep = "srun-dr04-prep"
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json)
                   VALUES (?, ?, 1, 'failed', ?, 'Partial repeat', '{}', ?)""",
                (
                    srun_prep, scn_rep["id"], now_ts,
                    json.dumps({
                        "attempt_history": [
                            {"node_id": "n1", "action_iteration": 1, "state": "passed", "outcome_status": "activity_observed_completed"},
                            {"node_id": "n1", "action_iteration": 2, "state": "failed", "outcome_status": "pre_activity_not_started"},
                        ],
                        "node_repetition_outcomes": {
                            "n1": [
                                {"action_iteration": 1, "state": "passed", "outcome_status": "activity_observed_completed"},
                                {"action_iteration": 2, "state": "failed", "outcome_status": "pre_activity_not_started"},
                            ]
                        },
                    }),
                ),
            )
            db.execute(
                "INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state) VALUES (?, 'n1', ?, 1, 'failed')",
                (srun_prep, SYNTH_IOS_DEV_ID),
            )
        with p1, p2, p3, p4, p5:
            rec_prep = se.prepare_mismatch_recovery(scenario_run_id=srun_prep)
        self.assertTrue(rec_prep["has_partial_repeats"])
        self.assertFalse(rec_prep["can_resume_safely"])
        self.assertNotIn("n1", rec_prep["safe_recommended_node_ids"])

    # --- DR-05: Remembered exception persistence, invalidations, consent, strict profile & export exclusion ---
    def test_dr05_remember_survives_restart_invalidations_and_export_parity(self) -> None:
        self._seed_ios_device(os_version="26.6.1")
        scn = _save_scn({
            "id": "scn-dr05",
            "name": "DR-05 Remember",
            "revision": 1,
            "seed": 1,
            "nodes": [_safari_node("n1", "https://example.com/rem")],
            "edges": [],
        })
        p1, p2, p3, p4, p5 = self._env_patches()
        with p1, p2, p3, p4, p5:
            created = se.create_version_exception(scn, node_ids=["n1"], ttl_days=30, direct_local_run=True)
        exc_id = created["exception"]["id"]
        self.assertTrue(exc_id.startswith("lve-"))

        # Clear in-memory grants to simulate restart
        with se._GRANT_LOCK:
            se._EXPLORATORY_GRANTS.clear()

        val_rem = self._validate(scn)
        from puma_canvas.normal_readiness import QUALIFICATION_PLACEHOLDER_ERROR
        non_placeholder_errors = [
            e for e in val_rem["errors"]
            if e.get("message") != QUALIFICATION_PLACEHOLDER_ERROR
        ]
        self.assertEqual(non_placeholder_errors, [])
        self.assertTrue(val_rem["normal_run_readiness"]["quick_run_drift"])
        self.assertTrue(val_rem["normal_run_readiness"]["quick_run_eligible"])
        self.assertEqual(val_rem["normal_run_readiness"]["version_drift_summary"]["status"], "remembered")
        self.assertTrue(any(
            w.get("code") == "version_drift" and w.get("remembered_exception_active") is True
            and w.get("remembered_exception_id") == exc_id
            for w in val_rem["warnings"]
        ))

        # Execution still requires confirmed_physical_artifacts=True
        visited, calls = [], []
        exec_fn = self._make_fake_safari_executor("26.6.1", visited, calls)
        with p1, p2, p3, p4, p5:
            with self.assertRaises(PermissionError):
                se.start_scenario_execution(
                    scn,
                    confirmed_physical_artifacts=False,
                    direct_local_run=True,
                    normal_plan_digest=val_rem["quick_run_plan_digest"],
                    node_executor=exec_fn,
                    synchronous=True,
                )

        # Valid remembered run succeeds and records honest lineage
        run = self._run_via_start_or_worker(
            scn,
            node_executor=exec_fn,
            remembered_exception_ids=[exc_id],
            direct_local_run=True,
        )
        self.assertEqual(run["state"], "completed_with_review")
        self.assertEqual(calls[0]["version_decision_mode"], "exploratory_remembered")
        self.assertEqual(calls[0]["remembered_exception_id"], exc_id)
        self.assertIs(calls[0]["require_app_version"], False)
        with wb.transaction() as db:
            last_used = db.execute("SELECT last_used_at FROM local_version_exceptions WHERE id=?", (exc_id,)).fetchone()["last_used_at"]
        self.assertTrue(bool(last_used))

        # Export parity: additive columns in CSV, XLSX, JSON-LD; non-verification preserved; local_version_exceptions table not exported
        entries = journal_store.query_entries({"scenario_run_id": run["id"]})["entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["version_decision_mode"], "exploratory_remembered")
        self.assertEqual(entries[0]["remembered_exception_id"], exc_id)
        self.assertTrue(entries[0]["is_os_derived"])

        ctx = export_mod._collect_journal_export_context(scope="all_phones")
        csv_text = export_mod._journal_csv_bytes_from_ctx(ctx).decode("utf-8-sig")
        csv_rows = list(csv.DictReader(io.StringIO(csv_text)))
        row0 = next(r for r in csv_rows if r["Entry ID"] == entries[0]["id"])
        self.assertEqual(row0["Version Decision Mode"], "exploratory_remembered")
        self.assertIn("OS-derived", row0["Observation Label"])
        self.assertEqual(row0["Remembered Exception ID"], exc_id)
        self.assertNotIn("config_digest", csv_text)
        self.assertNotIn("hardware_serial_sha256", csv_text)
        jsonl_text = export_mod._journal_jsonl_bytes_from_ctx(ctx).decode("utf-8")
        manifest_text = json.dumps(export_mod._journal_manifest_dict_from_ctx(ctx))
        for raw_out in (jsonl_text, manifest_text):
            self.assertNotIn("local_version_exceptions", raw_out)
            self.assertNotIn("config_digest", raw_out)
            self.assertNotIn("hardware_serial_sha256", raw_out)

        from openpyxl import load_workbook
        xlsx_bytes = export_mod._journal_xlsx_bytes_from_ctx(ctx)
        ws = load_workbook(io.BytesIO(xlsx_bytes))["Journal Activities"]
        hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
        for col_name in ("Version Decision Mode", "Observation Label", "Remembered Exception ID", "Parent Scenario Run ID"):
            self.assertIn(col_name, hdrs)
        idx_mode = hdrs.index("Version Decision Mode") + 1
        idx_exc = hdrs.index("Remembered Exception ID") + 1
        self.assertEqual(ws.cell(5, idx_mode).value, "exploratory_remembered")
        self.assertEqual(ws.cell(5, idx_exc).value, exc_id)

        jsonld = json.loads(export_mod._journal_case_uco_jsonld_bytes_from_ctx(ctx, []).decode("utf-8"))
        graph = jsonld["@graph"]
        act = next(g for g in graph if g.get("puma:entryId") == entries[0]["id"])
        self.assertEqual(act["puma:versionDecisionMode"], "exploratory_remembered")
        self.assertEqual(act["puma:rememberedExceptionId"], exc_id)
        self.assertTrue(act["puma:isOsDerived"])
        self.assertTrue(act["puma:exploratoryVersionDrift"])
        self.assertEqual(act["puma:artefactVerificationClaim"], "none_exploratory_only")
        self.assertIs(act["puma:automationSuccessIsArtefactProof"], False)
        self.assertFalse(any("local_version_exceptions" in json.dumps(g) for g in graph))

        # Test invalidations:
        # (a) strict profile disables remembered exception
        with mock.patch.dict(os.environ, {"PUMA_NORMAL_BENCH_PROFILE_SHA256": "a" * 64}):
            val_strict = self._validate(scn)
            self.assertFalse(val_strict["normal_run_readiness"]["version_drift_summary"]["remember_eligible"])
            self.assertFalse(any(w.get("remembered_exception_active") for w in val_strict["warnings"]))
            with p1, p2, p3, p4, p5:
                with self.assertRaises(PermissionError):
                    se.create_version_exception(scn, node_ids=["n1"])

        # (b) changed action scope
        scn_other_act = {**scn, "nodes": [_safari_node("n1", action_id="close_all_tabs")]}
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn_other_act)["version_decisions"]))

        # (c) changed host OS
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn, host_os="win32")["version_decisions"]))

        # (d) changed integration commit
        alt_defs = {**self._defs, "ios_safari": {**self._defs["ios_safari"], "commit": ALT_COMMIT}}
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn, defs=alt_defs)["version_decisions"]))

        # (e) changed pinned version
        pin_defs = {**self._defs, "ios_safari": {**self._defs["ios_safari"], "version": "26.3"}}
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn, defs=pin_defs)["version_decisions"]))

        # (f) changed observed version
        self._seed_ios_device(os_version="26.6.2")
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))
        self._seed_ios_device(os_version="26.6.1")

        # (g) changed epoch
        self._seed_ios_device(os_version="26.6.1", epoch_id="ep-ios-2")
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))
        self._seed_ios_device(os_version="26.6.1", epoch_id="ep-ios-1")

        # (h) changed endpoint / hardware serial
        self._seed_ios_device(os_version="26.6.1", serial="00008110-0000000000000099", hw_serial=SYNTH_IOS_UDID)
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))
        self._seed_ios_device(os_version="26.6.1", serial=SYNTH_IOS_UDID, hw_serial=SYNTH_IOS_UDID)
        with wb.transaction() as db:
            drow = db.execute("SELECT details FROM devices WHERE id=?", (SYNTH_IOS_DEV_ID,)).fetchone()
            ddet = json.loads(drow["details"])
            ddet["hardware_serial"] = "00008110-0000000000000099"
            db.execute("UPDATE devices SET details=? WHERE id=?", (json.dumps(ddet), SYNTH_IOS_DEV_ID))
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))
        self._seed_ios_device(os_version="26.6.1")

        # (i) expiry
        past_iso = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        with wb.transaction() as db:
            db.execute("UPDATE local_version_exceptions SET expires_at=? WHERE id=?", (past_iso, exc_id))
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))

        # (j) forget revokes cleanly
        future_iso = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        with wb.transaction() as db:
            db.execute("UPDATE local_version_exceptions SET expires_at=? WHERE id=?", (future_iso, exc_id))
        self.assertTrue(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))
        res_forget = se.forget_version_exception(exc_id)
        self.assertTrue(res_forget["revoked"])
        self.assertFalse(any(d.get("remembered_exception_active") for d in self._validate(scn)["version_decisions"]))
        self.assertEqual(se.list_version_exceptions(), [])

    # --- DR-06: refused statuses, unsupported actions, unrelated blockers, atomic grants, admission binding ---
    def test_dr06_negative_matrix_and_atomic_concurrent_grants(self) -> None:
        p1, p2, p3, p4, p5 = self._env_patches()

        # 1. Unknown (third-party iOS) refused
        scn_wa = _save_scn({
            "id": "scn-dr06-wa",
            "name": "DR-06 WhatsApp Unknown",
            "revision": 1,
            "seed": 1,
            "nodes": [{
                "id": "n1", "kind": "action", "app_id": "ios_whatsapp", "action_id": "open_app",
                "label": "Open WA", "device_id": SYNTH_IOS_DEV_ID, "inputs": {},
                "assertions": {"check": "manual", "target": "", "expected": "Open"},
            }],
            "edges": [],
        })
        val_wa = self._validate(scn_wa)
        self.assertEqual(val_wa["version_decisions"][0]["status"], "unknown")
        self.assertFalse(val_wa["version_decisions"][0]["is_os_derived"])
        self.assertFalse(val_wa["version_decisions"][0]["exception_eligible"])
        self.assertFalse(val_wa["version_decisions"][0]["remember_eligible"])
        with p1, p2, p3, p4, p5:
            with self.assertRaises(PermissionError):
                se.authorise_exploratory_execution(scn_wa, val_wa["fingerprint"], direct_local_run=True)
            with self.assertRaises(PermissionError):
                se.create_version_exception(scn_wa)

        # 2. Stale reading refused
        stale_ts = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
        self._seed_android_device(chrome_version="159.0.1", pkg_scan_ts=stale_ts)
        scn_and = _save_scn({
            "id": "scn-dr06-and",
            "name": "DR-06 Android Stale",
            "revision": 1,
            "seed": 1,
            "nodes": [{
                "id": "n1", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                "label": "Chrome", "device_id": SYNTH_ANDROID_DEV_ID,
                "inputs": {"url_string": "https://example.org"},
                "assertions": {"check": "manual", "target": "", "expected": "OK"},
            }],
            "edges": [],
        })
        val_stale = self._validate(scn_and)
        self.assertEqual(val_stale["version_decisions"][0]["status"], "stale")
        self.assertFalse(val_stale["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_stale["normal_run_readiness"]["can_request_one_drift_run"])
        with p1, p2, p3, p4, p5:
            with self.assertRaises(PermissionError):
                se.authorise_exploratory_execution(scn_and, val_stale["fingerprint"], direct_local_run=True)
            with self.assertRaises(PermissionError):
                se.create_version_exception(scn_and)

        # 3. Conflicting reading refused
        self._seed_android_device(chrome_version="159.0.1")
        with wb.transaction() as db:
            version_policy.record_version_observation(
                db,
                device_id=SYNTH_ANDROID_DEV_ID,
                platform="android",
                app_id="google_chrome",
                package_name="com.android.chrome",
                observed_version="160.0.2",
                observation_source="adb_dumpsys_package",
                host_os="darwin",
                observed_at=wb.now(),
            )
        val_conf = self._validate(scn_and)
        self.assertEqual(val_conf["version_decisions"][0]["status"], "conflicting")
        self.assertFalse(val_conf["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_conf["normal_run_readiness"]["can_request_one_drift_run"])
        with p1, p2, p3, p4, p5:
            with self.assertRaises(PermissionError):
                se.authorise_exploratory_execution(scn_and, val_conf["fingerprint"], direct_local_run=True)

        # 4. Unsupported/bundled non-Git integration refused
        self._seed_android_device(bundled_version="2.0.0")
        scn_bun = _save_scn({
            "id": "scn-dr06-bun",
            "name": "DR-06 Bundled Refused",
            "revision": 1,
            "seed": 1,
            "nodes": [{
                "id": "n1", "kind": "action", "app_id": "bundled_local_app", "action_id": "ping",
                "label": "Bundled", "device_id": SYNTH_ANDROID_DEV_ID, "inputs": {},
                "assertions": {"check": "manual", "target": "", "expected": "OK"},
            }],
            "edges": [],
        })
        val_bun = self._validate(scn_bun)
        self.assertFalse(val_bun["version_decisions"][0]["exception_eligible"])
        with p1, p2, p3, p4, p5:
            with self.assertRaises(PermissionError):
                se.authorise_exploratory_execution(scn_bun, val_bun["fingerprint"], direct_local_run=True)

        # 5. Unrelated blocker (Appium down) keeps blocking even with known drift
        scn_ios = _save_scn({
            "id": "scn-dr06-ios",
            "name": "DR-06 Safari",
            "revision": 1,
            "seed": 1,
            "nodes": [_safari_node("n1")],
            "edges": [],
        })
        val_down = self._validate(scn_ios, appium={"reachable": False, "ready": False, "version": "", "checked": wb.now()})
        self.assertFalse(val_down["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_down["normal_run_readiness"]["can_request_one_drift_run"])
        self.assertFalse(val_down["normal_run_readiness"]["version_drift_summary"]["exception_eligible"])
        self.assertFalse(val_down["normal_run_readiness"]["version_drift_summary"]["remember_eligible"])

        # 6. Atomic single-use grant consumption under concurrent calls
        with p1, p2, p3, p4, p5:
            val_ok = validator.validate_scenario(scn_ios, require_live_devices=True)
            grant = se.authorise_exploratory_execution(scn_ios, val_ok["fingerprint"], direct_local_run=True)
            results = []
            barrier = threading.Barrier(2)

            def _consume():
                barrier.wait()
                try:
                    se._validation_for_execution(scn_ios, grant, False, mode="complete", direct_local_run=True)
                    results.append("ok")
                except PermissionError:
                    results.append("refused")

            t1 = threading.Thread(target=_consume)
            t2 = threading.Thread(target=_consume)
            t1.start(); t2.start(); t1.join(); t2.join()
        self.assertEqual(sorted(results), ["ok", "refused"])

        # 7. normal_admission rejects tampered remembered_exception_ids / parent_scenario_run_id
        with p1, p2, p3, p4, p5:
            val_adm = validator.validate_scenario(scn_ios, require_live_devices=True)
            payload = {
                "scenario": scn_ios,
                "checked_fingerprint": val_adm["fingerprint"],
                "owned_plan_digest": val_adm["quick_run_plan_digest"],
                "confirmed_physical_artifacts": True,
                "direct_local_run": True,
                "mode": "complete",
                "iterations": 1,
                "selected_node_ids": [],
                "remembered_exception_ids": ["lve-fake"],
                "parent_scenario_run_id": "srun-prev",
            }
            tok = normal_admission.issue(payload)
            with self.assertRaises(PermissionError):
                normal_admission.consume_execution_scope_v2({**payload, "normal_approval": tok, "parent_scenario_run_id": "srun-other"})

    # --- DR-07: Android drift + exact, bundled iOS OS-derived, third-party iOS no fallback, mixed Android+iOS ---
    def test_dr07_cross_platform_android_ios_and_mixed(self) -> None:
        self._seed_android_device(chrome_version="159.0.9999.1")
        self._seed_ios_device(os_version="26.6.1")
        scn_mixed = _save_scn({
            "id": "scn-dr07-mixed",
            "name": "DR-07 Mixed Android + iOS",
            "revision": 1,
            "seed": 1,
            "nodes": [
                {
                    "id": "n_and", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                    "label": "Android Chrome", "device_id": SYNTH_ANDROID_DEV_ID,
                    "inputs": {"url_string": "https://example.org"},
                    "assertions": {"check": "manual", "target": "", "expected": "OK"},
                },
                _safari_node("n_ios_saf", "https://example.com/s"),
                {
                    "id": "n_ios_wa", "kind": "action", "app_id": "ios_whatsapp", "action_id": "open_app",
                    "label": "iOS WA", "device_id": SYNTH_IOS_DEV_ID, "inputs": {},
                    "assertions": {"check": "manual", "target": "", "expected": "OK"},
                },
            ],
            "edges": [],
        })
        val = self._validate(scn_mixed)
        by_nid = {d["node_id"]: d for d in val["version_decisions"]}
        self.assertEqual(by_nid["n_and"]["status"], "known_mismatch")
        self.assertEqual(by_nid["n_and"]["observation_source"], "adb_package_inventory")
        self.assertFalse(by_nid["n_and"]["is_os_derived"])
        self.assertEqual(by_nid["n_ios_saf"]["status"], "known_mismatch")
        self.assertEqual(by_nid["n_ios_saf"]["observation_source"], "ios_os_derived_bundled_app")
        self.assertTrue(by_nid["n_ios_saf"]["is_os_derived"])
        self.assertEqual(by_nid["n_ios_wa"]["status"], "unknown")
        self.assertEqual(by_nid["n_ios_wa"]["observed_version"], "")
        self.assertFalse(by_nid["n_ios_wa"]["is_os_derived"])
        self.assertFalse(by_nid["n_ios_wa"]["exception_eligible"])
        self.assertFalse(by_nid["n_ios_wa"]["remember_eligible"])

        # Android exact match + bundled iOS drift: Android keeps require_app_version=True when iOS authorised
        self._seed_android_device(chrome_version="157.0.8103.80")
        scn_pair = _save_scn({
            "id": "scn-dr07-pair",
            "name": "DR-07 Android Exact + iOS Drift",
            "revision": 1,
            "seed": 1,
            "nodes": [
                {
                    "id": "n_and", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url_new_tab",
                    "label": "Android Chrome", "device_id": SYNTH_ANDROID_DEV_ID,
                    "inputs": {"url_string": "https://example.org"},
                    "assertions": {"check": "manual", "target": "", "expected": "OK"},
                },
                _safari_node("n_ios_saf", "https://example.com/s"),
            ],
            "edges": [],
        })
        p1, p2, p3, p4, p5 = self._env_patches()
        with p1, p2, p3, p4, p5:
            val_pair = validator.validate_scenario(scn_pair, require_live_devices=True)
            grant = se.authorise_exploratory_execution(scn_pair, val_pair["fingerprint"], direct_local_run=True)
            _, _, nodes = se._validation_for_execution(scn_pair, grant, False, mode="complete", direct_local_run=True)
        self.assertFalse(nodes["n_and"]["drift"])
        self.assertEqual(nodes["n_and"]["version_decision_mode"], "strict_match")
        self.assertTrue(nodes["n_ios_saf"]["drift"])
        self.assertEqual(nodes["n_ios_saf"]["version_decision_mode"], "exploratory_once")
        cfg_and = {"commit": PINNED_COMMIT, "package": "com.android.chrome", "version": "157.0.8103.80", "policies": {}}
        se._apply_exploratory_policy(cfg_and, "n_and", nodes, enforce_pin=True)
        self.assertIs(cfg_and["policies"]["require_app_version"], True)


if __name__ == "__main__":
    unittest.main()
