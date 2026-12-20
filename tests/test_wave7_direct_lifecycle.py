"""Wave 7 backend tests: direct-run active-attempt check, Traps 1A/1B, clear-direct-hold API, iOS fix, and copy.

Strictly isolated: never touches real %LOCALAPPDATA%, real phones, ADB, Appium, or local-data.
"""
from __future__ import annotations

import atexit
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_SUITE_TMP = Path(tempfile.mkdtemp(prefix="puma_wave7_direct_"))
_SUITE_DATA = _SUITE_TMP / "wb_data"
_SUITE_DATA.mkdir(parents=True, exist_ok=True)
_SUITE_LOCALAPPDATA = _SUITE_TMP / "fake_localappdata"
_SUITE_LOCALAPPDATA.mkdir(parents=True, exist_ok=True)
_SUITE_OWNERSHIP = _SUITE_TMP / "ownership"
_SUITE_OWNERSHIP.mkdir(parents=True, exist_ok=True)

os.environ["PUMA_WORKBENCH_DATA"] = str(_SUITE_DATA)
os.environ["PUMA_DEVICE_OWNERSHIP_DIR"] = str(_SUITE_OWNERSHIP)
os.environ["LOCALAPPDATA"] = str(_SUITE_LOCALAPPDATA)
atexit.register(lambda: shutil.rmtree(_SUITE_TMP, ignore_errors=True))

import action_catalog
import action_runner
from puma_canvas import (
    normal_bench,
    normal_lifecycle,
    normal_owned_dispatch,
    normal_readiness,
    normal_saved_plan,
)
from puma_canvas.engine import executor, validator
from puma_canvas.normal_saved_plan import OwnedPlanChanged
import scenario_engine as se
import server
import workbench as wb

wb.setup()


def _sha_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _fake_defs() -> dict:
    commit = "2692ddc896c624d12ea8f8c877948992375cb877"
    return {
        "google_chrome": {
            "id": "google_chrome",
            "name": "Google Chrome",
            "platform": "android",
            "package": "com.android.chrome",
            "version": "157.0.8103.80",
            "commit": commit,
            "module": "puma.apps.google_chrome",
            "class_name": "GoogleChrome",
            "session_fields": [],
            "actions": [
                {
                    "id": "visit_url_new_tab",
                    "label": "Visit URL in new tab",
                    "fields": [{"name": "url_string", "required": True, "kind": "str"}],
                },
            ],
        },
        "whatsapp": {
            "id": "whatsapp",
            "name": "WhatsApp",
            "platform": "android",
            "package": "com.whatsapp",
            "version": "2.25.0",
            "commit": commit,
            "module": "puma.apps.whatsapp",
            "class_name": "WhatsApp",
            "session_fields": [{"name": "writes_authorized", "required": False, "kind": "boolean"}],
            "actions": [
                {
                    "id": "send_message",
                    "label": "Send message",
                    "requires_recipient": True,
                    "fields": [
                        {"name": "recipient", "required": True, "kind": "str"},
                        {"name": "message_text", "required": True, "kind": "str"},
                    ],
                },
            ],
        },
        "ios_safari": {
            "id": "ios_safari",
            "name": "Safari (iOS)",
            "platform": "ios",
            "package": "com.apple.mobilesafari",
            "version": "18",
            "commit": commit,
            "module": "puma.apps.ios_safari",
            "class_name": "Safari",
            "session_fields": [],
            "actions": [
                {
                    "id": "visit_url",
                    "label": "Visit URL",
                    "fields": [{"name": "url_string", "required": True, "kind": "str"}],
                },
            ],
        },
    }


def _seed_device(
    db: sqlite3.Connection,
    *,
    serial: str = "SER-W7-1",
    hw_serial: str | None = "HW-W7-1",
    epoch_id: str = "ep-w7-1",
    state: str = "device",
    device_origin: str = "physical",
    is_synthetic: bool = False,
    packages: list[dict] | None = None,
    pledge: bool = True,
) -> tuple[str, int | None]:
    did = _sha_text(serial)
    now_dt = datetime.now(timezone.utc)
    obs_iso = (now_dt - timedelta(seconds=10)).isoformat()
    if packages is None:
        packages = [
            {"package": "com.android.chrome", "app_version": "157.0.8103.80", "app_build": "8103080"},
            {"package": "com.whatsapp", "app_version": "2.25.0", "app_build": "2250"},
        ]
    details = {
        "serial": serial,
        "state": state,
        "model": "Pixel 8",
        "manufacturer": "Google",
        "android": "16",
        "device_origin": device_origin,
        "is_synthetic": is_synthetic,
        "origin_provenance": "synthetic_fixture" if is_synthetic else "adb_discovery",
        "packages": packages,
        "package_scan": obs_iso if packages else "",
    }
    db.execute(
        "INSERT OR REPLACE INTO devices(id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
        (did, serial, f"Phone-{serial}", obs_iso, json.dumps(details)),
    )
    db.execute(
        "INSERT OR REPLACE INTO device_epochs(id, device_id, epoch_number, label, started_at, is_active) VALUES (?, ?, ?, ?, ?, 1)",
        (epoch_id, did, 1, epoch_id, obs_iso),
    )
    if hw_serial:
        db.execute(
            """INSERT OR REPLACE INTO device_identifier_aliases
               (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
               VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'test')""",
            (f"al-hw-{did[:10]}", did, hw_serial, obs_iso, obs_iso),
        )
    snap_id = f"snap-{did[:8]}"
    summary = {"selected_endpoint_sha256": _sha_text(serial)}
    db.execute(
        """INSERT OR REPLACE INTO discovery_snapshots
           (id, device_id, epoch_id, observed_at, source, connection_state, summary_json)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (snap_id, did, epoch_id, obs_iso, "synthetic_fixture" if is_synthetic else "adb_discovery", state, json.dumps(summary)),
    )
    pledge_id = None
    if pledge and device_origin == "physical" and not is_synthetic:
        cur = db.execute(
            """INSERT INTO test_device_pledges
               (device_id, epoch_id, serial_sha256, discovery_snapshot_id, recorded_at, actor_kind, record_kind)
               VALUES (?, ?, ?, ?, ?, 'local_operator', 'pledge')""",
            (did, epoch_id, _sha_text(serial), snap_id, now_dt.isoformat()),
        )
        pledge_id = cur.lastrowid
    return did, pledge_id


def _save_scenario(scn_id: str, did: str, *, nodes=None) -> dict:
    if nodes is None:
        nodes = [
            {
                "id": "n1",
                "kind": "action",
                "label": "Open URL",
                "app_id": "google_chrome",
                "action_id": "visit_url_new_tab",
                "device_id": did,
                "target_device_id": "",
                "inputs": {"url_string": "https://example.org"},
                "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                "repeat": {"count": 1},
            }
        ]
    scn = se.normalize_scenario({
        "id": scn_id,
        "name": f"Wave 7 {scn_id}",
        "revision": 1,
        "seed": 1,
        "nodes": nodes,
        "edges": [],
        "groups": [],
        "defaults": {"max_attempts": 1, "retry_backoff_ms": 0},
        "metadata": {},
    })
    now_iso = datetime.now(timezone.utc).isoformat()
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,?,?,?,?,?)",
            (scn["id"], scn["name"], scn["revision"], 1, json.dumps(scn), now_iso, now_iso),
        )
        db.execute(
            "INSERT OR REPLACE INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,?,?,?,?)",
            (scn["id"], scn["revision"], scn["name"], json.dumps(scn), now_iso),
        )
    return scn


def _ready_health() -> dict:
    return {"ready": True, "reachable": True, "version": "2.19.0", "checked": wb.now(), "message": "ready"}


def _reset_env(data_dir: Path, local_dir: Path) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    local_dir.mkdir(parents=True, exist_ok=True)
    wb.DATA = data_dir.resolve()
    wb.PREVIEW_ONLY = False
    os.environ["LOCALAPPDATA"] = str(local_dir.resolve())
    for key in ("PUMA_NORMAL_BENCH_PROFILE_SHA256", "PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI"):
        os.environ.pop(key, None)
    wb.setup()


class _IsolatedCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.fake_local = Path(self.tmp.name) / "local"
        self.prev_data = wb.DATA
        self.prev_preview = wb.PREVIEW_ONLY
        self.prev_local = os.environ.get("LOCALAPPDATA")
        self.prev_bench = os.environ.get("PUMA_NORMAL_BENCH_PROFILE_SHA256")
        _reset_env(self.data, self.fake_local)
        self.defs_patch = mock.patch.object(action_catalog, "definitions", return_value=_fake_defs())
        self.states_patch = mock.patch.object(action_catalog, "app_state_models", return_value={})
        self.health_patch = mock.patch.object(wb, "appium_health", return_value=_ready_health())
        self.defs_patch.start()
        self.states_patch.start()
        self.health_patch.start()

    def tearDown(self):
        self.health_patch.stop()
        self.states_patch.stop()
        self.defs_patch.stop()
        wb.DATA = self.prev_data
        wb.PREVIEW_ONLY = self.prev_preview
        if self.prev_local is None:
            os.environ.pop("LOCALAPPDATA", None)
        else:
            os.environ["LOCALAPPDATA"] = self.prev_local
        if self.prev_bench is None:
            os.environ.pop("PUMA_NORMAL_BENCH_PROFILE_SHA256", None)
        else:
            os.environ["PUMA_NORMAL_BENCH_PROFILE_SHA256"] = self.prev_bench
        self.tmp.cleanup()


class TestDirectActiveAttemptLifecycle(_IsolatedCase):
    def _setup_running_dispatch(self, *, attempt_id="att-w7-1", run_id="srun-w7-000001"):
        with wb.transaction() as db:
            did, pledge_id = _seed_device(db, serial="SER-W7-1", hw_serial="HW-W7-1")
        scn = _save_scenario("scn-w7-life", did)
        devs = {d["id"]: d for d in wb.devices()}
        expanded = se.expand_scenario_blueprints(scn)
        fp = se.scenario_fingerprint(expanded, devs=devs, already_expanded=True)
        plan = normal_saved_plan.describe(scn, expanded, devs, fp, direct_local_run=True)
        digest = plan["digest"]
        perms = {
            normal_saved_plan._sha(did): {
                "pledge_id": pledge_id,
                "expires_utc": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
            }
        }
        evidence = normal_owned_dispatch.reviewed_run_evidence(
            scn, expanded, devs, fp, digest, perms, direct_local_run=True,
        )
        receipt_id = "cr-" + _sha_text(f"{run_id}:{attempt_id}")
        config = {
            "id": "google_chrome",
            "platform": "android",
            "package": "com.android.chrome",
            "version": "157.0.8103.80",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "module": "puma.apps.google_chrome",
            "class_name": "GoogleChrome",
            "device_id": did,
            "appium": "http://127.0.0.1:4723",
            "direct_local_run": True,
            "steps": [{"action": "visit_url_new_tab", "label": "Open URL", "arguments": {"url_string": "https://example.org"}, "check": "manual"}],
            "repeat": {"count": 1},
            "provenance": {"node_id": "n1", "scenario_run_id": run_id},
            "attempt_id": attempt_id,
        }
        now_iso = datetime.now(timezone.utc).isoformat()
        with wb.transaction() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO scenario_runs
                   (id, scenario_id, scenario_revision, state, started_at, validation_json)
                   VALUES (?, ?, ?, 'running', ?, ?)""",
                (run_id, scn["id"], scn["revision"], now_iso, json.dumps(evidence)),
            )
            db.execute(
                """INSERT INTO canvas_execution_receipts
                   (receipt_id, scenario_run_id, node_id, iteration, repetition, attempt,
                    actor_device_id, target_device_id, admitted_at, configuration_sha256,
                    execution_channel, sequence, actor_epoch_id, target_epoch_id, output_key)
                   VALUES (?, ?, 'n1', 1, 1, 1, ?, '', ?, ?, 'physical', 1, 'ep-w7-1', '', ?)""",
                (receipt_id, run_id, did, now_iso, _sha_text("op-" + attempt_id), attempt_id),
            )
            normal_owned_dispatch.issue(
                db, run_id=run_id, scenario_id=scn["id"], revision=scn["revision"],
                node_id="n1", receipt_id=receipt_id, digest=digest, config=config, serial="SER-W7-1",
            )
        return did, config, run_id, digest, _sha_text("HW-W7-1")

    def test_full_direct_lifecycle_passes_and_wrong_identity_fails_closed(self):
        _, config, run_id, digest, hw_sha = self._setup_running_dispatch(attempt_id="att-w7-1", run_id="srun-w7-000001")
        serial = "SER-W7-1"
        serials = {serial, f"physical-asset:{hw_sha}"}

        # 1. Pre-begin executor check passes.
        normal_owned_dispatch.check(config, serial, "executor")

        # 2. begin(direct_local_run=True) tags .pending markers.
        keys = normal_lifecycle.begin(
            wb.DATA, serials, "att-w7-1",
            scenario_run_id=run_id, owned_plan_digest=digest,
            allow_same_run=True, direct_local_run=True,
        )
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"
        for key in keys:
            marker = json.loads((folder / (key + ".pending")).read_text(encoding="utf-8"))
            self.assertIs(marker.get("direct_local_run"), True)
            self.assertNotIn("strict_bench", marker)

        # 3. Option C+B: direct marker does not block executor unless strict bench is active.
        q_exec = normal_owned_dispatch.direct_quarantine_status(wb.DATA, config["device_id"], serial)
        self.assertFalse(q_exec["quarantine_pending"])
        self.assertTrue(q_exec["previous_marker_pending"])

        # 4. All child phases pass for this exact active attempt (NO self-quarantine).
        normal_owned_dispatch.check(config, serial, "child_start")
        claim = normal_owned_dispatch.check(config, serial, "before_session")
        self.assertTrue(claim)
        normal_owned_dispatch.check(config, serial, "session_opened", claim=claim, session_id="sid-w7-1")
        normal_owned_dispatch.check(config, serial, "before_navigation", claim=claim, session_id="sid-w7-1")
        normal_owned_dispatch.check(config, serial, "admit_action", step=config["steps"][0], claim=claim, session_id="sid-w7-1")

        # 5. Direct helper fails closed on wrong attempt_id, scenario_run_id, or owned_plan_digest.
        self.assertTrue(normal_lifecycle.direct_child_attempt_active(
            wb.DATA, serial=serial, hardware_sha256=hw_sha, attempt="att-w7-1",
            scenario_run_id=run_id, owned_plan_digest=digest,
        ))
        self.assertFalse(normal_lifecycle.direct_child_attempt_active(
            wb.DATA, serial=serial, hardware_sha256=hw_sha, attempt="att-other",
            scenario_run_id=run_id, owned_plan_digest=digest,
        ))
        self.assertFalse(normal_lifecycle.direct_child_attempt_active(
            wb.DATA, serial=serial, hardware_sha256=hw_sha, attempt="att-w7-1",
            scenario_run_id="srun-other", owned_plan_digest=digest,
        ))
        self.assertFalse(normal_lifecycle.direct_child_attempt_active(
            wb.DATA, serial=serial, hardware_sha256=hw_sha, attempt="att-w7-1",
            scenario_run_id=run_id, owned_plan_digest="f" * 64,
        ))

        # 6. Once host_runner_returned exists (without verified session absence), fails closed.
        normal_lifecycle.finish(wb.DATA, keys, "att-w7-1", stage="host_runner_returned", clean_worker_exit=False)
        self.assertFalse(normal_lifecycle.direct_child_attempt_active(
            wb.DATA, serial=serial, hardware_sha256=hw_sha, attempt="att-w7-1",
            scenario_run_id=run_id, owned_plan_digest=digest,
        ))

    def test_child_start_fails_closed_for_different_attempt_and_run_id(self):
        _, config, run_id, digest, hw_sha = self._setup_running_dispatch(attempt_id="att-w7-2", run_id="srun-w7-000002")
        serial = "SER-W7-1"
        serials = {serial, f"physical-asset:{hw_sha}"}

        # Option C+B: direct marker for another attempt does not block Quick Run; strict_bench marker MUST fail closed!
        normal_lifecycle.begin(
            wb.DATA, serials, "att-someone-else",
            scenario_run_id=run_id, owned_plan_digest=digest,
            allow_same_run=True, direct_local_run=True,
        )
        normal_owned_dispatch.check(config, serial, "child_start")

        # Strict-bench marker MUST still raise OwnedPlanChanged!
        alt_local = Path(self.tmp.name) / "alt_local"
        alt_local.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(alt_local)}, clear=False):
            normal_lifecycle.begin(
                wb.DATA, serials, "att-w7-2",
                scenario_run_id="srun-different-run", owned_plan_digest=digest,
                allow_same_run=True, direct_local_run=False,
            )
            with self.assertRaises(OwnedPlanChanged):
                normal_owned_dispatch.check(config, serial, "child_start")

            # Marker missing direct_local_run=True -> fails closed!
            alt_local2 = Path(self.tmp.name) / "alt_local2"
            alt_local2.mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(alt_local2)}, clear=False):
                normal_lifecycle.begin(
                    wb.DATA, serials, "att-w7-2",
                    scenario_run_id=run_id, owned_plan_digest=digest,
                    allow_same_run=True, direct_local_run=False,
                )
                with self.assertRaises(OwnedPlanChanged):
                    normal_owned_dispatch.check(config, serial, "child_start")


class TestTrap1AManualActionRetirement(_IsolatedCase):
    def _run_direct_execute(self, *, action_impl, check_mode="manual", fail_quit=False):
        hw_sha = _sha_text("HW-TRAP-1A")
        serial = "SER-TRAP-1A"
        run_id = "srun-trap1a-0001"
        digest = "a" * 64
        attempt = "att-1a-" + _sha_text(f"{check_mode}:{fail_quit}:{id(action_impl)}")[:8]
        serials = {serial, f"physical-asset:{hw_sha}"}
        keys = normal_lifecycle.begin(
            wb.DATA, serials, attempt,
            scenario_run_id=run_id, owned_plan_digest=digest,
            allow_same_run=True, direct_local_run=True,
        )

        class FakeRemote:
            def __init__(self):
                self.capabilities = {"udid": serial}
                self.session_id = "sid-trap-1a"
                self.page_source = "<hierarchy/>"
                self.current_package = "com.android.chrome"

            def quit(self):
                if fail_quit:
                    raise RuntimeError("quit failed")

        class FakeApp:
            def __init__(self, device, appium_server="", **kwargs):
                self.driver = FakeRemote()
                self.app_popups = []
                self.states = []

            def open_thing(self):
                return action_impl()

        class FakeHttpResp:
            status = 404

            def read(self, _n=-1):
                return json.dumps({"value": {"error": "invalid session id"}}).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        config = {
            "id": "google_chrome",
            "name": "Google Chrome",
            "package": "com.android.chrome",
            "version": "157.0.8103.80",
            "revision": 1,
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "device_id": _sha_text(serial),
            "appium": "http://127.0.0.1:4723",
            "direct_local_run": True,
            "attempt_id": attempt,
            "workbench_dir": str(REPO_ROOT),
            "research": str(REPO_ROOT),
            "owned_plan_dispatch": {"run": run_id, "digest": digest},
            "steps": [{"action": "open_thing", "label": "Open thing", "expected": "Done", "arguments": {}, "check": check_mode, "target": ""}],
        }
        out_root = Path(self.tmp.name) / ("out-" + attempt)
        out_root.mkdir(parents=True, exist_ok=True)
        with (
            mock.patch.object(action_runner, "_harden_puma_popups", return_value=[]),
            mock.patch.object(action_runner, "_harden_nested_actions", return_value=[]),
            mock.patch("puma_canvas.normal_owned_dispatch.check", return_value="claim-1a"),
            mock.patch("urllib.request.urlopen", return_value=FakeHttpResp()),
        ):
            rc = action_runner._execute(
                config, FakeApp, {}, serial, out_root, "157.0.8103.80", "16", direct_hw_sha=hw_sha,
            )
        normal_lifecycle.finish(wb.DATA, keys, attempt, stage="host_runner_returned", clean_worker_exit=(rc == 0))
        retired = normal_lifecycle.retire_direct_marker(
            wb.DATA, keys, attempt,
            scenario_run_id=run_id, owned_plan_digest=digest, hardware_sha256=hw_sha,
        )
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"
        exit_records = normal_lifecycle._read_direct_exit_records(folder)
        return rc, retired, keys, folder, [r for r in exit_records if r.get("attempt") == attempt]

    def test_manual_check_inconclusive_clean_exit_retires_marker(self):
        rc, retired, keys, folder, recs = self._run_direct_execute(action_impl=lambda: None, check_mode="manual")
        self.assertEqual(rc, 0)
        self.assertEqual(len(recs), 1)
        self.assertIs(recs[0]["action_returned_normally"], True)
        self.assertIs(recs[0]["session_absent_verified"], True)
        self.assertTrue(retired)
        for key in keys:
            self.assertFalse((folder / (key + ".pending")).exists())

    def test_error_and_cancelled_and_false_manual_keep_marker_sticky(self):
        def _boom():
            raise RuntimeError("mid-action failure")

        def _cancel():
            raise action_runner.RunnerCancelledError("cancelled")

        for idx, impl in enumerate((_boom, _cancel, lambda: False)):
            sub_local = Path(self.tmp.name) / f"local-1a-neg-{idx}"
            sub_local.mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(sub_local)}, clear=False):
                rc, retired, keys, folder, recs = self._run_direct_execute(action_impl=impl, check_mode="manual")
                self.assertNotEqual(rc, 0)
                self.assertEqual(len(recs), 1)
                self.assertIs(recs[0]["action_returned_normally"], False)
                self.assertFalse(retired)
                for key in keys:
                    self.assertTrue((folder / (key + ".pending")).exists())


class TestTrap1BTwoPhoneDirectMarkers(_IsolatedCase):
    def test_two_phone_direct_run_creates_two_keys_and_checks_both_pledges(self):
        with wb.transaction() as db:
            did_sender, _ = _seed_device(db, serial="SER-SEND-1", hw_serial="HW-SEND-1", epoch_id="ep-s1")
            did_recv, _ = _seed_device(db, serial="SER-RECV-2", hw_serial="HW-RECV-2", epoch_id="ep-r2")
        sender_hw_sha = _sha_text("HW-SEND-1")
        config = {
            "id": "whatsapp",
            "platform": "android",
            "package": "com.whatsapp",
            "version": "2.25.0",
            "device_id": did_sender,
            "direct_local_run": True,
            "attempt_id": "att-1b-1",
            "recipient_scope": {"target_device_id": did_recv},
            "owned_plan_dispatch": {"run": "srun-1b-0001", "digest": "c" * 64},
            "provenance": {"node_id": "n1", "scenario_run_id": "srun-1b-0001"},
            "steps": [{"action": "send_message", "label": "Send", "arguments": {"recipient": "Bob", "message_text": "hi"}}],
        }

        class FakeProc:
            def poll(self):
                return 0

            def wait(self, timeout=None):
                return 0

        pledge_calls = []
        orig_pledge = __import__("puma_canvas.test_device_registry", fromlist=["require_current_pledge"]).require_current_pledge

        def track_pledge(db, device_id, **kwargs):
            pledge_calls.append(device_id)
            return orig_pledge(db, device_id, **kwargs)

        captured_serials = []
        orig_begin = normal_lifecycle.begin

        def track_begin(profile, serials, attempt_id, **kwargs):
            captured_serials.append(set(serials))
            return orig_begin(profile, serials, attempt_id, **kwargs)

        out_dir = Path(self.tmp.name) / "out-1b"
        with (
            mock.patch("puma_canvas.normal_owned_dispatch.check"),
            mock.patch.object(executor, "_verify_recipient_scope"),
            mock.patch("puma_canvas.test_device_registry.require_current_pledge", side_effect=track_pledge),
            mock.patch.object(normal_lifecycle, "begin", side_effect=track_begin),
            mock.patch.object(subprocess_mod := __import__("subprocess"), "Popen", return_value=FakeProc()),
        ):
            res = executor._default_node_executor(config, "SER-SEND-1", out_dir, 30, threading.Event())
        self.assertEqual(res.exit_code, 0)
        # Both sender and receiver pledges checked.
        self.assertIn(did_sender, pledge_calls)
        self.assertIn(did_recv, pledge_calls)
        # Only 2 lifecycle keys (sender serial + sender physical-asset), NOT 3.
        self.assertEqual(len(captured_serials), 1)
        self.assertEqual(captured_serials[0], {"SER-SEND-1", f"physical-asset:{sender_hw_sha}"})
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"
        pending_files = sorted(folder.glob("*.pending"))
        self.assertEqual(len(pending_files), 2)
        recv_key = _sha_text("SER-RECV-2")
        self.assertFalse((folder / (recv_key + ".pending")).exists())


class TestClearDirectHoldAPI(_IsolatedCase):
    def _start_server(self, *, preview=False):
        srv = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
        srv.preview = preview
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        return srv, thread

    def _post(self, srv, path: str, body: dict):
        url = f"http://127.0.0.1:{srv.server_port}{path}"
        req = Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"X-PUMA-Token": server.TOKEN, "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_clear_direct_hold_success_and_guards(self):
        with wb.transaction() as db:
            did, _ = _seed_device(db, serial="SER-HOLD-1", hw_serial="HW-HOLD-1")
            syn_did, _ = _seed_device(
                db, serial="SYNTH-HOLD-1", hw_serial=None, device_origin="synthetic", is_synthetic=True, pledge=False,
            )
        hw_sha = _sha_text("HW-HOLD-1")
        serials = {"SER-HOLD-1", f"physical-asset:{hw_sha}"}
        keys = normal_lifecycle.begin(wb.DATA, serials, "att-hold-1", direct_local_run=True)
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"

        srv, _ = self._start_server(preview=False)
        try:
            # 1. Missing confirm -> 400
            st, _ = self._post(srv, f"/api/devices/{did}/clear-direct-hold", {"confirm": False})
            self.assertEqual(st, 400)
            self.assertTrue(all((folder / (k + ".pending")).exists() for k in keys))

            # 2. Synthetic device -> 403
            st, _ = self._post(srv, f"/api/devices/{syn_did}/clear-direct-hold", {"confirm": True})
            self.assertEqual(st, 403)

            # 3. Unknown 64-hex device -> 404
            st, _ = self._post(srv, f"/api/devices/{'0' * 64}/clear-direct-hold", {"confirm": True})
            self.assertEqual(st, 404)

            # 4. Strict bench env active -> 403
            with mock.patch.dict(os.environ, {"PUMA_NORMAL_BENCH_PROFILE_SHA256": "a" * 64}, clear=False):
                st, _ = self._post(srv, f"/api/devices/{did}/clear-direct-hold", {"confirm": True})
                self.assertEqual(st, 403)
            self.assertTrue(all((folder / (k + ".pending")).exists() for k in keys))

            # 5. Active scenario run ('running' and 'cancelling') -> 409 Conflict
            for active_state in ("running", "cancelling"):
                run_id = f"srun-active-{active_state}"
                with wb.transaction() as db:
                    db.execute(
                        """INSERT INTO scenario_runs
                           (id, scenario_id, scenario_revision, state, started_at, validation_json)
                           VALUES (?, 'scn-x', 1, ?, ?, '{}')""",
                        (run_id, active_state, wb.now()),
                    )
                    db.execute(
                        """INSERT INTO scenario_node_runs
                           (scenario_run_id, node_id, device_id, attempt, state)
                           VALUES (?, 'n1', ?, 1, 'running')""",
                        (run_id, did),
                    )
                st, _ = self._post(srv, f"/api/devices/{did}/clear-direct-hold", {"confirm": True})
                self.assertEqual(st, 409)
                with wb.transaction() as db:
                    db.execute("UPDATE scenario_runs SET state='failed' WHERE id=?", (run_id,))
            self.assertTrue(all((folder / (k + ".pending")).exists() for k in keys))

            # 6. load_profile succeeding -> 403
            with mock.patch.object(normal_bench, "load_profile", return_value={"profile_sha256": "a" * 64}):
                st, _ = self._post(srv, f"/api/devices/{did}/clear-direct-hold", {"confirm": True})
                self.assertEqual(st, 403)

            # 7. Valid clear -> 200, unlinks markers, writes audit record
            st, body = self._post(
                srv, f"/api/devices/{did}/clear-direct-hold",
                {"confirm": True, "reason": "Phone checked and back on home screen"},
            )
            self.assertEqual(st, 200)
            self.assertIs(body["cleared"], True)
            self.assertEqual(body["device_id"], did)
            self.assertEqual(body["cleared_keys"], 2)
            self.assertEqual(body["hardware_sha256"], hw_sha)
            for key in keys:
                self.assertFalse((folder / (key + ".pending")).exists())
                rows = [json.loads(line) for line in (folder / (key + ".jsonl")).read_text(encoding="utf-8").splitlines() if line.strip()]
                self.assertEqual(rows[-1]["stage"], "direct_hold_cleared_by_operator")
                self.assertIs(rows[-1]["operator_reported"], True)
                self.assertIs(rows[-1]["independently_observed"], False)
                self.assertEqual(rows[-1]["reason"], "Phone checked and back on home screen")

            # 8. Strict-bench marker refused even with env unset -> 403
            with mock.patch.dict(os.environ, {"PUMA_NORMAL_BENCH_PROFILE_SHA256": "c" * 64}, clear=False):
                bkeys = normal_lifecycle.begin(wb.DATA, serials, "att-bench-9", direct_local_run=False)
            st, _ = self._post(srv, f"/api/devices/{did}/clear-direct-hold", {"confirm": True})
            self.assertEqual(st, 403)
            self.assertTrue(all((folder / (k + ".pending")).exists() for k in bkeys))
        finally:
            srv.shutdown()
            srv.server_close()

        # 9. Demo/preview mode -> 403
        demo_srv, _ = self._start_server(preview=True)
        try:
            st, _ = self._post(demo_srv, f"/api/devices/{did}/clear-direct-hold", {"confirm": True})
            self.assertEqual(st, 403)
        finally:
            demo_srv.shutdown()
            demo_srv.server_close()


class TestIOSFixAndPlainEnglishCopy(_IsolatedCase):
    def test_ios_fix_kind_and_plain_english_messages(self):
        with wb.transaction() as db:
            did, _ = _seed_device(db, serial="SER-COPY-1", hw_serial="HW-COPY-1")
        ios_scn = _save_scenario(
            "scn-ios-1", did,
            nodes=[{
                "id": "n1", "kind": "action", "label": "Safari",
                "app_id": "ios_safari", "action_id": "visit_url",
                "device_id": did, "target_device_id": "",
                "inputs": {"url_string": "https://example.org"},
                "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                "repeat": {"count": 1},
            }],
        )
        res = validator.validate_scenario(ios_scn, require_live_devices=True)
        ios_err = next((e for e in res["errors"] if e.get("message") == action_catalog.IOS_HOST_MESSAGE), None)
        self.assertIsNotNone(ios_err)
        self.assertEqual(ios_err["fix"]["kind"], "ios_host_guidance")
        self.assertEqual(ios_err["fix"]["label"], "View iOS requirements")

        # Cleanup readiness deduplication and plain-English wording
        nr = normal_readiness.describe(
            logical_valid=True,
            errors=[
                {"message": normal_readiness.QUALIFICATION_PLACEHOLDER_ERROR},
                {"message": "Check the previous run's cleanup status on this phone before starting another run."},
            ],
            physical_targets=[did],
            reviewed=False,
            rejected="",
            discovery_scope=False,
            profile_configured=False,
            health=_ready_health(),
            appium_command=True,
            pledges={did: "not_current"},
            pins=[],
            cleanup={did: {"state": "needs_independent_cleanup_review", "quarantine_pending": False, "previous_marker_pending": True}},
            online=True,
        )
        by_code = {i["code"]: i for i in nr["issues"]}
        # Option C+B: Quick Run is ready (not blocked by cleanup_required); strict bench STILL blocks!
        self.assertEqual(by_code["quick_run_ready"]["title"], "Quick Run ready")
        self.assertNotIn("cleanup_required", by_code)
        self.assertEqual(by_code["pledge_required"]["detail"], "Confirm in Phones that this phone is dedicated to testing.")
        self.assertEqual(nr["quick_run_blocker_codes"], [])

        nr_strict = normal_readiness.describe(
            logical_valid=True,
            errors=[
                {"message": normal_readiness.QUALIFICATION_PLACEHOLDER_ERROR},
                {"message": "Check the previous run's cleanup status on this phone before starting another run."},
            ],
            physical_targets=[did],
            reviewed=False,
            rejected="",
            discovery_scope=False,
            profile_configured=True,
            health=_ready_health(),
            appium_command=True,
            pledges={did: "not_current"},
            pins=[],
            cleanup={did: {"state": "needs_independent_cleanup_review", "quarantine_pending": True}},
            online=True,
        )
        strict_by_code = {i["code"]: i for i in nr_strict["issues"]}
        self.assertEqual(strict_by_code["cleanup_required"]["title"], "Phone on hold from previous run")
        self.assertEqual(nr_strict["quick_run_blocker_codes"], ["cleanup_required"])

        self.assertEqual(action_catalog.LABELS["writes_authorized"], "Allow sending to approved test contacts")
        self.assertIn("macOS host", action_catalog.IOS_HOST_MESSAGE)


if __name__ == "__main__":
    unittest.main()
