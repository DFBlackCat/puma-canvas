"""Wave 6 backend tests: Help route, operator notes API, and Quick Run direct local Android path.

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

_SUITE_TMP = Path(tempfile.mkdtemp(prefix="puma_wave6_quick_run_"))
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

from puma_canvas import (
    normal_admission,
    normal_lifecycle,
    normal_owned_dispatch,
    normal_readiness,
    normal_saved_plan,
    test_device_registry,
)
from puma_canvas.engine import executor, recovery, scheduler, validator
import scenario_engine as se
import server
import workbench as wb

wb.setup()


def _sha_text(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def _reset_wb_data(tmp_data: Path) -> None:
    tmp_data.mkdir(parents=True, exist_ok=True)
    wb.DATA = tmp_data.resolve()
    wb.PREVIEW_ONLY = False
    wb.setup()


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
        "settings": {
            "id": "settings",
            "name": "Settings",
            "platform": "android",
            "package": "com.android.settings",
            "version": "16",
            "commit": commit,
            "module": "puma.apps.settings",
            "class_name": "Settings",
            "session_fields": [],
            "actions": [
                {
                    "id": "get_brightness",
                    "label": "Get brightness",
                    "fields": [],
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
    serial: str = "SER-W6-1",
    hw_serial: str | None = "HW-W6-1",
    epoch_id: str = "ep-w6-1",
    state: str = "device",
    device_origin: str = "physical",
    is_synthetic: bool = False,
    origin_provenance: str = "adb_discovery",
    packages: list[dict] | None = None,
    pledge: bool = True,
    observed_delta_s: int = -10,
) -> tuple[str, int | None]:
    did = _sha_text(serial)
    now_dt = datetime.now(timezone.utc)
    obs_iso = (now_dt + timedelta(seconds=observed_delta_s)).isoformat()
    if packages is None:
        packages = [
            {"package": "com.android.settings", "app_version": "16", "app_build": "16"},
            {"package": "com.android.chrome", "app_version": "157.0.8103.80", "app_build": "8103080"},
        ]
    details = {
        "serial": serial,
        "state": state,
        "model": "Pixel 8",
        "manufacturer": "Google",
        "android": "16",
        "device_origin": device_origin,
        "is_synthetic": is_synthetic,
        "origin_provenance": origin_provenance,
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
    snap_id = f"snap-{did[:8]}-{abs(observed_delta_s)}"
    summary = {"selected_endpoint_sha256": _sha_text(serial)}
    db.execute(
        """INSERT OR REPLACE INTO discovery_snapshots
           (id, device_id, epoch_id, observed_at, source, connection_state, summary_json)
           VALUES (?, ?, ?, ?, 'adb_discovery', ?, ?)""",
        (snap_id, did, epoch_id, obs_iso, state, json.dumps(summary)),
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


def _save_scenario(scn_id: str, did: str, *, nodes=None, edges=None) -> dict:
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
        "name": f"Wave 6 Test {scn_id}",
        "revision": 1,
        "seed": 1,
        "nodes": nodes,
        "edges": edges or [],
        "groups": [],
        "defaults": {"max_attempts": 3, "retry_backoff_ms": 0},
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


def _down_health(*, reachable: bool = False) -> dict:
    return {"ready": False, "reachable": reachable, "version": "", "checked": wb.now(), "message": "down"}


class _ServerMixin:
    def _start_server(self):
        srv = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
        srv.preview = False
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        return srv, thread

    def _http(self, srv, method: str, path: str, body=None, *, token: str | None = None):
        url = f"http://127.0.0.1:{srv.server_port}{path}"
        headers = {}
        data = None
        if token is None:
            token = server.TOKEN
        headers["X-PUMA-Token"] = token
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(url, data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            raw = err.read().decode("utf-8")
            try:
                return err.code, json.loads(raw)
            except ValueError:
                return err.code, {"raw": raw}


class TestHelpRouteAndOperatorNotes(unittest.TestCase, _ServerMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        _reset_wb_data(self.data)
        self.srv, self.thread = self._start_server()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        _reset_wb_data(_SUITE_DATA)
        self.tmp.cleanup()

    def test_help_routes_registered_in_static_allowlist(self):
        self.assertEqual(server.SERVE.get("/help.html"), ("help.html", "text/html"))
        self.assertEqual(server.SERVE.get("/help"), ("help.html", "text/html"))

    def test_operator_note_api_persists_without_verifying_step(self):
        srun_id = "srun-abcdef012345"
        now_iso = wb.now()
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,summary,validation_json,fitness_json)
                   VALUES (?,'scn-1',1,'completed_with_review',?,'Review needed','{}','{}')""",
                (srun_id, now_iso),
            )
            db.execute(
                """INSERT INTO scenario_node_runs(scenario_run_id,node_id,device_id,attempt,state,outcome)
                   VALUES (?,'n1','dev-1',1,'inconclusive','Unexpected dialog')""",
                (srun_id,),
            )

        # GET before any notes returns operator_notes == []
        code, run_before = self._http(self.srv, "GET", f"/api/scenario-runs/{srun_id}")
        self.assertEqual(code, 200)
        self.assertEqual(run_before.get("operator_notes"), [])

        # Unknown run ID -> 404
        code_404, _ = self._http(
            self.srv,
            "POST",
            "/api/scenario-runs/srun-999999999999/operator-note",
            {"node_id": "n1", "prompt_kind": "permission", "prompt_text": "Allow?", "action_taken": "Tapped Allow"},
        )
        self.assertEqual(code_404, 404)

        # Valid note -> 201 with operator_reported=True, independently_observed=False
        code_201, note = self._http(
            self.srv,
            "POST",
            f"/api/scenario-runs/{srun_id}/operator-note",
            {
                "node_id": "n1",
                "prompt_kind": "permission_dialog",
                "prompt_text": "Allow notifications?",
                "action_taken": "Dismissed by tapping Not now",
            },
        )
        self.assertEqual(code_201, 201)
        self.assertTrue(note["operator_reported"])
        self.assertFalse(note["independently_observed"])
        self.assertEqual(note["scenario_run_id"], srun_id)
        self.assertEqual(note["node_id"], "n1")
        self.assertTrue(note["recorded_utc"])

        # GET reflects note, and node state remains inconclusive (never marked passed/verified)
        code_get, run_after = self._http(self.srv, "GET", f"/api/scenario-runs/{srun_id}")
        self.assertEqual(code_get, 200)
        self.assertEqual(len(run_after["operator_notes"]), 1)
        saved_note = run_after["operator_notes"][0]
        self.assertTrue(saved_note["operator_reported"])
        self.assertFalse(saved_note["independently_observed"])
        self.assertEqual(saved_note["action_taken"], "Dismissed by tapping Not now")
        self.assertEqual(run_after["nodes"]["n1"]["state"], "inconclusive")
        self.assertNotEqual(run_after["verification_status"], "verified")

        # Empty note body -> 400
        code_400, _ = self._http(
            self.srv,
            "POST",
            f"/api/scenario-runs/{srun_id}/operator-note",
            {"node_id": "n1"},
        )
        self.assertEqual(code_400, 400)


class TestQuickRunBackend(unittest.TestCase, _ServerMixin):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.fake_local = Path(self.tmp.name) / "localappdata"
        self.fake_local.mkdir(parents=True, exist_ok=True)
        _reset_wb_data(self.data)
        self._env_patch = mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.fake_local)}, clear=False)
        self._env_patch.start()
        for key in ("PUMA_NORMAL_BENCH_PROFILE_SHA256", "PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI"):
            os.environ.pop(key, None)
        with wb.transaction() as db:
            self.did, self.pledge_id = _seed_device(db, serial="SER-W6-1", hw_serial="HW-W6-1")
        self.scn = _save_scenario("scn-w6-1", self.did)

    def tearDown(self):
        self._env_patch.stop()
        _reset_wb_data(_SUITE_DATA)
        self.tmp.cleanup()

    def _validate(self, scn=None, *, health=None, defs=None, require_live=True):
        with mock.patch("action_catalog.definitions", return_value=defs or _fake_defs()), \
                mock.patch("action_catalog.app_state_models", return_value={}), \
                mock.patch("workbench.appium_health", return_value=health or _ready_health()):
            return validator.validate_scenario(scn or self.scn, require_live_devices=require_live)

    def test_raw_calls_without_bench_or_direct_still_fail_closed(self):
        devs = {d["id"]: d for d in wb.devices()}
        with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                mock.patch("action_catalog.app_state_models", return_value={}), \
                mock.patch("workbench.appium_health", return_value=_ready_health()):
            val = validator.validate_scenario(self.scn, require_live_devices=True)
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({
                    "confirmed_physical_artifacts": True,
                    "scenario": self.scn,
                    "checked_fingerprint": val["fingerprint"],
                    "owned_plan_digest": val["quick_run_plan_digest"],
                })
            with self.assertRaises(PermissionError):
                se._resolve_execution_channel_and_executor(
                    self.scn["nodes"], devs, plan_edges=[],
                )
            with self.assertRaises(PermissionError):
                se.start_scenario_execution(self.scn, confirmed_physical_artifacts=True, synchronous=True)
            with self.assertRaises(PermissionError):
                executor._default_node_executor(
                    {"device_id": self.did, "steps": [{"action": "visit_url_new_tab"}]},
                    "SER-W6-1",
                    self.data / "out-raw",
                    10,
                    threading.Event(),
                )

    def test_execute_endpoint_rejects_forged_direct_local_run_without_token(self):
        srv, _ = self._start_server()
        try:
            with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                    mock.patch("action_catalog.app_state_models", return_value={}), \
                    mock.patch("workbench.appium_health", return_value=_ready_health()):
                val = validator.validate_scenario(self.scn, require_live_devices=True)
                code, payload = self._http(
                    srv,
                    "POST",
                    "/api/scenarios/execute",
                    {
                        "confirmed_physical_artifacts": True,
                        "direct_local_run": True,
                        "scenario": self.scn,
                        "checked_fingerprint": val["fingerprint"],
                        "owned_plan_digest": val["quick_run_plan_digest"],
                        "mode": "complete",
                    },
                )
                self.assertEqual(code, 403)
                self.assertIn("Confirm", payload.get("error", ""))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_saved_plan_direct_local_run_preserves_strict_default(self):
        devs = {d["id"]: d for d in wb.devices()}
        n2 = {
            "id": "n2", "kind": "action", "label": "Brightness",
            "app_id": "settings", "action_id": "get_brightness",
            "device_id": self.did, "target_device_id": "", "inputs": {},
            "ground_truth": {"capture_screenshot": True, "record_gtl": False},
            "repeat": {"count": 1},
            "blueprint_provenance": {"source_blueprint_node_id": "bp1", "blueprint_id": "b1", "blueprint_revision": 1},
        }
        multi = _save_scenario(
            "scn-w6-multi", self.did,
            nodes=[*self.scn["nodes"], n2],
            edges=[{"from": "n1", "to": "n2", "condition": "on_success"}],
        )
        fp = se.scenario_fingerprint(multi, devs=devs, already_expanded=True)
        strict_desc = normal_saved_plan.describe(multi, multi, devs, fp)
        self.assertEqual(strict_desc["driver_shape"], "outside_scope")
        self.assertIn("linked_physical_actions_not_qualified", strict_desc["blockers"])
        self.assertIn("blueprint_not_reviewed_by_current_driver", strict_desc["blockers"])
        self.assertIn("additional_physical_operation_not_qualified", strict_desc["blockers"])
        self.assertIn("unsupported_action_or_inputs", strict_desc["blockers"])

        direct_desc = normal_saved_plan.describe(multi, multi, devs, fp, direct_local_run=True)
        self.assertEqual(direct_desc["digest"], strict_desc["digest"])
        self.assertEqual(direct_desc["blockers"], [])
        self.assertEqual(direct_desc["driver_shape"], "direct_local_android")
        self.assertFalse(direct_desc["execution_authorized"])

        # Bad edge condition and unassigned phone still fail under direct_local_run=True
        bad_edge = _save_scenario(
            "scn-w6-bad-edge", self.did,
            nodes=[*self.scn["nodes"], n2],
            edges=[{"from": "n1", "to": "n2", "condition": "on_success"}],
        )
        bad_edge["edges"][0]["condition"] = "bogus_cond"
        bad_fp = se.scenario_fingerprint(bad_edge, devs=devs, already_expanded=True)
        bad_desc = normal_saved_plan.describe(bad_edge, bad_edge, devs, bad_fp, direct_local_run=True)
        self.assertIn("unsupported_edge_condition", bad_desc["blockers"])

        unassigned = _save_scenario("scn-w6-unassigned", "", nodes=[{**self.scn["nodes"][0], "device_id": ""}])
        un_fp = se.scenario_fingerprint(unassigned, devs=devs, already_expanded=True)
        un_desc = normal_saved_plan.describe(unassigned, unassigned, devs, un_fp, direct_local_run=True)
        self.assertIn("unassigned_phone", un_desc["blockers"])

        empty = {"id": "scn-empty", "name": "Empty", "revision": 1, "seed": 1, "nodes": [], "edges": [], "groups": [], "defaults": {}, "metadata": {}}
        em_desc = normal_saved_plan.describe(empty, empty, devs, "0" * 64, direct_local_run=True)
        self.assertIn("empty_plan", em_desc["blockers"])

    def test_validator_readiness_drift_pledge_and_blockers(self):
        # 1. Eligible happy path (pledged, online, Appium ready, no quarantine)
        val = self._validate()
        nr = val["normal_run_readiness"]
        self.assertTrue(nr["quick_run_eligible"])
        self.assertTrue(nr["quick_run_available_with_pledge"])
        self.assertEqual(nr["quick_run_missing_pledges"], [])
        self.assertFalse(nr["quick_run_drift"])
        self.assertEqual(nr["quick_run_blockers"], [])
        self.assertEqual(nr["appium_url"], wb.APPIUM)
        self.assertEqual(len(val["quick_run_plan_digest"]), 64)
        self.assertNotIn("owned_plan", val)

        # 2. Missing pledge -> available_with_pledge=True, eligible=False
        with wb.transaction() as db:
            test_device_registry.revoke_pledge(db, self.did)
        val_unpledged = self._validate()
        nr_u = val_unpledged["normal_run_readiness"]
        self.assertTrue(nr_u["quick_run_available_with_pledge"])
        self.assertFalse(nr_u["quick_run_eligible"])
        self.assertEqual(nr_u["quick_run_missing_pledges"], [self.did])
        self.assertEqual(len(val_unpledged["quick_run_plan_digest"]), 64)

        # Restore pledge
        with wb.transaction() as db:
            test_device_registry.record_pledge(
                db, self.did, confirmed_serial="SER-W6-1", pledge=test_device_registry.PLEDGE,
            )

        # 3. Chrome 159 vs pinned 157 drift only (no bench profile) -> drift=True, eligible=True, exploratory works
        drifted_pkgs = [
            {"package": "com.android.settings", "app_version": "16", "app_build": "16"},
            {"package": "com.android.chrome", "app_version": "159.0.9999.1", "app_build": "9999001"},
        ]
        with wb.transaction() as db:
            row = db.execute("SELECT details FROM devices WHERE id=?", (self.did,)).fetchone()
            det = json.loads(row["details"])
            det["packages"] = drifted_pkgs
            db.execute("UPDATE devices SET details=? WHERE id=?", (json.dumps(det), self.did))
        val_drift = self._validate()
        nr_d = val_drift["normal_run_readiness"]
        self.assertTrue(nr_d["quick_run_drift"])
        self.assertTrue(nr_d["quick_run_available_with_pledge"])
        self.assertTrue(nr_d["quick_run_eligible"])
        self.assertEqual(nr_d["quick_run_blockers"], [])
        self.assertEqual(len(val_drift["quick_run_plan_digest"]), 64)
        with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                mock.patch("action_catalog.app_state_models", return_value={}), \
                mock.patch("workbench.appium_health", return_value=_ready_health()):
            grant = se.authorise_exploratory_execution(
                self.scn, val_drift["fingerprint"], direct_local_run=True,
            )
            self.assertEqual(len(grant), 64)

        # 4. Appium down -> blocked
        val_ap = self._validate(health=_down_health(reachable=False))
        self.assertFalse(val_ap["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_ap["normal_run_readiness"]["quick_run_available_with_pledge"])
        self.assertTrue(val_ap["normal_run_readiness"]["quick_run_blockers"])
        self.assertEqual(val_ap["quick_run_plan_digest"], "")

        # 5. Option C+B: Direct/Quick Run no longer blocks on prior direct .pending markers
        hw_sha = _sha_text("HW-W6-1")
        normal_lifecycle.begin(wb.DATA, {"SER-W6-1", f"physical-asset:{hw_sha}"}, "att-q-1", direct_local_run=True)
        val_q = self._validate()
        self.assertTrue(val_q["normal_run_readiness"]["quick_run_eligible"])
        self.assertNotIn("Previous run needs cleanup review.", val_q["normal_run_readiness"]["quick_run_blockers"])
        self.assertTrue(val_q["quick_run_plan_digest"])
        # Strict bench markers MUST still block!
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"
        for mp in folder.glob("*.pending"):
            obj = json.loads(mp.read_text(encoding="utf-8"))
            obj["strict_bench"] = True
            mp.write_text(json.dumps(obj), encoding="utf-8")
        val_sb = self._validate()
        self.assertFalse(val_sb["normal_run_readiness"]["quick_run_eligible"])
        self.assertIn("cleanup_required", val_sb["normal_run_readiness"]["quick_run_blocker_codes"])

    def test_validator_blocks_missing_app_unscanned_ios_and_reconciliation(self):
        # Missing app
        with wb.transaction() as db:
            row = db.execute("SELECT details FROM devices WHERE id=?", (self.did,)).fetchone()
            det = json.loads(row["details"])
            det["packages"] = [{"package": "com.android.settings", "app_version": "16", "app_build": "16"}]
            db.execute("UPDATE devices SET details=? WHERE id=?", (json.dumps(det), self.did))
        val_m = self._validate()
        self.assertFalse(val_m["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_m["normal_run_readiness"]["quick_run_available_with_pledge"])

        # Unscanned
        with wb.transaction() as db:
            row = db.execute("SELECT details FROM devices WHERE id=?", (self.did,)).fetchone()
            det = json.loads(row["details"])
            det["packages"] = []
            db.execute("UPDATE devices SET details=? WHERE id=?", (json.dumps(det), self.did))
        val_u = self._validate()
        self.assertFalse(val_u["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_u["normal_run_readiness"]["quick_run_available_with_pledge"])

        # Restore packages, add pending reconciliation
        with wb.transaction() as db:
            row = db.execute("SELECT details FROM devices WHERE id=?", (self.did,)).fetchone()
            det = json.loads(row["details"])
            det["packages"] = [{"package": "com.android.chrome", "app_version": "157.0.8103.80", "app_build": "8103080"}]
            db.execute("UPDATE devices SET details=? WHERE id=?", (json.dumps(det), self.did))
            db.execute(
                "INSERT INTO device_reconciliations(id,candidate_serial,matched_device_ids_json,status,created_at) VALUES ('rec-w6','SER-W6-1',?,'pending',?)",
                (json.dumps([self.did]), wb.now()),
            )
        val_r = self._validate()
        self.assertFalse(val_r["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_r["normal_run_readiness"]["quick_run_available_with_pledge"])

        # iOS node blocks Quick Run (even with no pending reconciliation)
        with wb.transaction() as db:
            db.execute("DELETE FROM device_reconciliations")
        ios_scn = _save_scenario(
            "scn-w6-ios", self.did,
            nodes=[{
                "id": "n_ios", "kind": "action", "label": "iOS Safari",
                "app_id": "ios_safari", "action_id": "visit_url",
                "device_id": self.did, "target_device_id": "",
                "inputs": {"url_string": "https://example.org"},
                "ground_truth": {"capture_screenshot": False, "record_gtl": False},
                "repeat": {"count": 1},
            }],
        )
        val_ios = self._validate(scn=ios_scn)
        self.assertFalse(val_ios["normal_run_readiness"]["quick_run_eligible"])
        self.assertFalse(val_ios["normal_run_readiness"]["quick_run_available_with_pledge"])

    def test_admission_enforces_digest_pledge_quarantine_synthetic_offline_and_appium(self):
        with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                mock.patch("action_catalog.app_state_models", return_value={}), \
                mock.patch("workbench.appium_health", return_value=_ready_health()):
            val = validator.validate_scenario(self.scn, require_live_devices=True)
            req = {
                "confirmed_physical_artifacts": True,
                "direct_local_run": True,
                "scenario": self.scn,
                "checked_fingerprint": val["fingerprint"],
                "owned_plan_digest": val["quick_run_plan_digest"],
                "mode": "complete",
            }
            # Issue token and verify v1 consume_execution_scope refuses direct token
            token = normal_admission.issue(req)
            with self.assertRaises(PermissionError):
                normal_admission.consume_execution_scope({**req, "normal_approval": token})

            # Re-issue and consume via v2
            token2 = normal_admission.issue(req)
            bench_sha, digest, perms, is_direct = normal_admission.consume_execution_scope_v2({**req, "normal_approval": token2})
            self.assertEqual(bench_sha, "")
            self.assertEqual(digest, val["quick_run_plan_digest"])
            self.assertTrue(is_direct)
            self.assertIn(normal_saved_plan._sha(self.did), perms)

            # Flipping direct_local_run after issue fails
            token3 = normal_admission.issue(req)
            with self.assertRaises(PermissionError):
                normal_admission.consume_execution_scope_v2({**req, "direct_local_run": False, "normal_approval": token3})

            # Step mode rejected for direct_local_run
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({**req, "mode": "step"})

            # Wrong digest rejected
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged):
                normal_admission.describe_request({**req, "owned_plan_digest": "f" * 64})

            # Appium down rejected
            with mock.patch("workbench.appium_health", return_value=_down_health(reachable=False)):
                with self.assertRaises(PermissionError):
                    normal_admission.describe_request(req)

            # Revoked pledge rejected
            with wb.transaction() as db:
                test_device_registry.revoke_pledge(db, self.did)
            with self.assertRaises(PermissionError):
                normal_admission.describe_request(req)

            # Restore pledge: Option C+B allows direct markers, strict-bench markers STILL raise PermissionError
            with wb.transaction() as db:
                test_device_registry.record_pledge(
                    db, self.did, confirmed_serial="SER-W6-1", pledge=test_device_registry.PLEDGE,
                )
            normal_lifecycle.begin(wb.DATA, {"SER-W6-1", f"physical-asset:{_sha_text('HW-W6-1')}"}, "att-adm-q", direct_local_run=True)
            normal_admission.describe_request(req)
            folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"
            for mp in folder.glob("*.pending"):
                obj = json.loads(mp.read_text(encoding="utf-8"))
                obj["strict_bench"] = True
                mp.write_text(json.dumps(obj), encoding="utf-8")
            with self.assertRaises(PermissionError):
                normal_admission.describe_request(req)

        # Synthetic device rejected
        with wb.transaction() as db:
            syn_did, _ = _seed_device(
                db, serial="SYNTH-W6-9", hw_serial="HW-SYN-9", epoch_id="ep-syn-9",
                device_origin="synthetic", is_synthetic=True, origin_provenance="synthetic_fixture", pledge=False,
            )
        syn_scn = _save_scenario("scn-w6-syn", syn_did)
        with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                mock.patch("action_catalog.app_state_models", return_value={}), \
                mock.patch("workbench.appium_health", return_value=_ready_health()):
            devs = {d["id"]: d for d in wb.devices()}
            syn_fp = se.scenario_fingerprint(syn_scn, devs=devs, already_expanded=True)
            syn_plan = normal_saved_plan.describe(syn_scn, syn_scn, devs, syn_fp, direct_local_run=True)
            self.assertIn("not_registered_physical", syn_plan["blockers"])
            with self.assertRaises(PermissionError):
                normal_admission.describe_request({
                    "confirmed_physical_artifacts": True,
                    "direct_local_run": True,
                    "scenario": syn_scn,
                    "checked_fingerprint": syn_fp,
                    "owned_plan_digest": syn_plan["digest"],
                    "mode": "complete",
                })

    def test_missing_hardware_serial_fails_closed_for_quarantine(self):
        with wb.transaction() as db:
            did_nohw, _ = _seed_device(db, serial="SER-NOHW-1", hw_serial=None, epoch_id="ep-nohw-1")
        st = normal_owned_dispatch.direct_quarantine_status(wb.DATA, did_nohw, "SER-NOHW-1")
        self.assertTrue(st["quarantine_pending"])
        self.assertEqual(st["state"], "hardware_identity_missing")

    def test_scheduler_direct_local_run_enforces_max_attempts_one_and_owned_dispatch(self):
        calls = []

        def fake_exec(cfg, serial, output_dir, timeout_s, cancel_event):
            calls.append((dict(cfg), serial))
            # Check owned dispatch right at the executor boundary!
            normal_owned_dispatch.check(cfg, serial, "executor")
            # Return a retry-eligible failure to verify max_att is forced to 1
            return executor._RunnerCompletion(1, "pre-activity failure")

        with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                mock.patch("action_catalog.app_state_models", return_value={}), \
                mock.patch("workbench.appium_health", return_value=_ready_health()):
            val = validator.validate_scenario(self.scn, require_live_devices=True)
            req = {
                "confirmed_physical_artifacts": True,
                "direct_local_run": True,
                "scenario": self.scn,
                "checked_fingerprint": val["fingerprint"],
                "owned_plan_digest": val["quick_run_plan_digest"],
                "mode": "complete",
            }
            token = normal_admission.issue(req)
            bench_sha, digest, perms, is_direct = normal_admission.consume_execution_scope_v2({**req, "normal_approval": token})
            self.assertTrue(is_direct)
            # Mutually exclusive with rehearsal/bench
            with self.assertRaises(PermissionError):
                se.start_scenario_execution(
                    self.scn, direct_local_run=True, normal_bench_sha256="a" * 64,
                    normal_plan_digest=digest, normal_device_permissions=perms,
                )
            with self.assertRaises(PermissionError):
                se.start_scenario_execution(
                    self.scn, direct_local_run=True, rehearsal_fingerprint="a" * 64,
                    normal_plan_digest=digest, normal_device_permissions=perms,
                )

            run = se.start_scenario_execution(
                self.scn,
                mode="complete",
                confirmed_physical_artifacts=True,
                synchronous=True,
                node_executor=fake_exec,
                checked_fingerprint=val["fingerprint"],
                normal_bench_sha256=bench_sha,
                normal_plan_digest=digest,
                normal_device_permissions=perms,
                direct_local_run=True,
            )
            self.assertEqual(len(calls), 1)
            cfg_seen, serial_seen = calls[0]
            self.assertEqual(serial_seen, "SER-W6-1")
            self.assertTrue(cfg_seen["direct_local_run"])
            self.assertEqual(cfg_seen["appium"], wb.APPIUM)
            self.assertEqual(cfg_seen["owned_plan_dispatch"]["digest"], digest)
            self.assertTrue(run["fitness"]["direct_local_run"])

            # Verify untagged owned_dispatch (no bench AND no direct_local_run) fails closed
            tampered = dict(cfg_seen)
            tampered.pop("direct_local_run", None)
            with self.assertRaises(normal_saved_plan.OwnedPlanChanged):
                normal_owned_dispatch.check(tampered, serial_seen, "executor")

    def test_multi_step_direct_lifecycle_and_clean_marker_retirement(self):
        hw_sha = _sha_text("HW-W6-1")
        srun_id = "srun-multi-001"
        plan_digest = "a" * 64
        sid_sha = _sha_text("session-step-1")
        serials = {"SER-W6-1", f"physical-asset:{hw_sha}"}
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"

        # Step 1 admitted
        keys = normal_lifecycle.begin(
            wb.DATA, serials, "att-1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            allow_same_run=True, direct_local_run=True,
        )
        # Option C+B: Direct/Quick Run marker is recorded (previous_marker_pending=True) without blocking reuse
        self.assertFalse(normal_lifecycle.direct_step_ready_to_continue(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha,
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
        ))
        q_st = normal_owned_dispatch.direct_quarantine_status(
            wb.DATA, self.did, "SER-W6-1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
        )
        self.assertFalse(q_st["quarantine_pending"])
        self.assertTrue(q_st["previous_marker_pending"])

        # Step 1 exits cleanly with verified loopback invalid session id
        normal_lifecycle.record_direct_session_exit(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha, attempt="att-1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            session_id_sha256=sid_sha, quit_returned=True,
            action_returned_normally=True, session_absent_verified=True,
        )
        normal_lifecycle.finish(
            wb.DATA, keys, "att-1", stage="host_runner_returned", clean_worker_exit=True,
        )

        # Same-run continuation allowed (even before marker retirement)
        self.assertTrue(normal_lifecycle.direct_step_ready_to_continue(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha,
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
        ))
        self.assertFalse(normal_owned_dispatch.direct_quarantine_status(
            wb.DATA, self.did, "SER-W6-1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
        )["quarantine_pending"])
        # Cross-run / wrong digest still blocked while marker exists
        self.assertFalse(normal_lifecycle.direct_step_ready_to_continue(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha,
            scenario_run_id="srun-other", owned_plan_digest=plan_digest,
        ))
        # Strict bench run MUST NOT accept direct-session-exit.jsonl
        from device_ownership import DeviceBusy
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(
                wb.DATA, serials, "att-bench-2",
                scenario_run_id=srun_id, owned_plan_digest=plan_digest,
                allow_same_run=True, direct_local_run=False,
            )

        # Step 2 same-run direct begin succeeds and rotates marker to att-2
        keys2 = normal_lifecycle.begin(
            wb.DATA, serials, "att-2",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            allow_same_run=True, direct_local_run=True,
        )
        self.assertEqual(keys2, keys)

        # Step 2 exits cleanly and retires markers
        normal_lifecycle.record_direct_session_exit(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha, attempt="att-2",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            session_id_sha256=_sha_text("session-step-2"), quit_returned=True,
            action_returned_normally=True, session_absent_verified=True,
        )
        normal_lifecycle.finish(
            wb.DATA, keys2, "att-2", stage="host_runner_returned", clean_worker_exit=True,
        )
        retired = normal_lifecycle.retire_direct_marker(
            wb.DATA, keys2, "att-2",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest, hardware_sha256=hw_sha,
        )
        self.assertTrue(retired)
        for key in keys2:
            self.assertFalse((folder / (key + ".pending")).exists())
            rows = [json.loads(line) for line in (folder / (key + ".jsonl")).read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(rows[-1]["stage"], "direct_run_marker_retired")
        # Future run sees no pending quarantine
        self.assertFalse(normal_owned_dispatch.direct_quarantine_status(
            wb.DATA, self.did, "SER-W6-1",
        )["quarantine_pending"])

    def test_unclean_direct_exit_keeps_sticky_quarantine(self):
        from device_ownership import DeviceBusy
        hw_sha = _sha_text("HW-W6-1")
        srun_id = "srun-unclean-001"
        plan_digest = "b" * 64
        serials = {"SER-W6-1", f"physical-asset:{hw_sha}"}
        folder = normal_lifecycle.quarantine_root(wb.DATA) / "normal-lifecycle"

        # Case A: session_absent_verified=False even with clean worker exit
        keys = normal_lifecycle.begin(
            wb.DATA, serials, "att-u1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            allow_same_run=True, direct_local_run=True,
        )
        normal_lifecycle.record_direct_session_exit(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha, attempt="att-u1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            session_id_sha256=_sha_text("sid-u1"), quit_returned=True,
            action_returned_normally=True, session_absent_verified=False,
        )
        normal_lifecycle.finish(
            wb.DATA, keys, "att-u1", stage="host_runner_returned", clean_worker_exit=True,
        )
        self.assertFalse(normal_lifecycle.direct_step_ready_to_continue(
            wb.DATA, serial="SER-W6-1", hardware_sha256=hw_sha,
            scenario_run_id=srun_id, owned_plan_digest=plan_digest,
        ))
        self.assertFalse(normal_lifecycle.retire_direct_marker(
            wb.DATA, keys, "att-u1",
            scenario_run_id=srun_id, owned_plan_digest=plan_digest, hardware_sha256=hw_sha,
        ))
        with self.assertRaises(DeviceBusy):
            normal_lifecycle.begin(
                wb.DATA, serials, "att-u2",
                scenario_run_id=srun_id, owned_plan_digest=plan_digest,
                allow_same_run=True, direct_local_run=True,
            )
        for key in keys:
            self.assertTrue((folder / (key + ".pending")).exists())

        # Case B: clean session absence but rc != 0 (clean_worker_exit=False)
        data_b = self.data / "case_b"
        data_b.mkdir(parents=True, exist_ok=True)
        local_b = self.fake_local / "case_b"
        local_b.mkdir(parents=True, exist_ok=True)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local_b)}, clear=False):
            keys_b = normal_lifecycle.begin(
                data_b, serials, "att-b1",
                scenario_run_id=srun_id, owned_plan_digest=plan_digest,
                allow_same_run=True, direct_local_run=True,
            )
            normal_lifecycle.record_direct_session_exit(
                data_b, serial="SER-W6-1", hardware_sha256=hw_sha, attempt="att-b1",
                scenario_run_id=srun_id, owned_plan_digest=plan_digest,
                session_id_sha256=_sha_text("sid-b1"), quit_returned=True,
                action_returned_normally=False, session_absent_verified=True,
            )
            normal_lifecycle.finish(
                data_b, keys_b, "att-b1", stage="host_runner_returned", clean_worker_exit=False,
            )
            self.assertFalse(normal_lifecycle.direct_step_ready_to_continue(
                data_b, serial="SER-W6-1", hardware_sha256=hw_sha,
                scenario_run_id=srun_id, owned_plan_digest=plan_digest,
            ))
            self.assertFalse(normal_lifecycle.retire_direct_marker(
                data_b, keys_b, "att-b1",
                scenario_run_id=srun_id, owned_plan_digest=plan_digest, hardware_sha256=hw_sha,
            ))
            folder_b = normal_lifecycle.quarantine_root(data_b) / "normal-lifecycle"
            for key in keys_b:
                self.assertTrue((folder_b / (key + ".pending")).exists())

    def test_bind_action_signature_does_not_mutate_step_and_effect_stays_json_safe(self):
        import enum
        import action_runner

        class Mode(enum.Enum):
            CAR = "car"
            BIKE = "bike"

        class FakeApp:
            def get_directions(self, transport_type: Mode):
                return transport_type

        cfg = {
            "id": "google_maps",
            "device_id": self.did,
            "steps": [{"action": "get_directions", "arguments": {"transport_type": "CAR"}}],
        }
        original = json.dumps(cfg["steps"][0], sort_keys=True)
        action_runner._bind_action_signature(FakeApp, cfg["steps"][0])
        self.assertEqual(json.dumps(cfg["steps"][0], sort_keys=True), original)
        self.assertIsInstance(cfg["steps"][0]["arguments"]["transport_type"], str)
        digest = normal_owned_dispatch._effect(cfg, "SER-W6-1")
        self.assertEqual(len(digest), 64)

    def test_exploratory_authorisation_http_drift_and_env_rejection(self):
        drifted_pkgs = [
            {"package": "com.android.settings", "app_version": "16", "app_build": "16"},
            {"package": "com.android.chrome", "app_version": "159.0.9999.1", "app_build": "9999001"},
        ]
        with wb.transaction() as db:
            row = db.execute("SELECT details FROM devices WHERE id=?", (self.did,)).fetchone()
            det = json.loads(row["details"])
            det["packages"] = drifted_pkgs
            db.execute("UPDATE devices SET details=? WHERE id=?", (json.dumps(det), self.did))

        srv, _ = self._start_server()
        try:
            with mock.patch("action_catalog.definitions", return_value=_fake_defs()), \
                    mock.patch("action_catalog.app_state_models", return_value={}), \
                    mock.patch("workbench.appium_health", return_value=_ready_health()):
                val = validator.validate_scenario(self.scn, require_live_devices=True)
                code, resp = self._http(
                    srv,
                    "POST",
                    "/api/scenarios/exploratory-authorisation",
                    {
                        "scenario": self.scn,
                        "fingerprint": val["fingerprint"],
                        "mode": "complete",
                        "iterations": 1,
                        "confirmed_physical_artifacts": True,
                        "direct_local_run": True,
                    },
                )
                self.assertEqual(code, 201)
                self.assertEqual(len(resp.get("grant", "")), 64)

                # Grant binding differs for direct_local_run=True vs False
                b_direct, _ = se._grant_binding(self.scn, val["fingerprint"], mode="complete", direct_local_run=True)
                b_strict, _ = se._grant_binding(self.scn, val["fingerprint"], mode="complete", direct_local_run=False)
                self.assertNotEqual(b_direct, b_strict)

                # Reject pinned/discovery env vars on direct_local_run=True
                for env_var in ("PUMA_NORMAL_BENCH_PROFILE_SHA256", "PUMA_NORMAL_PROBE_USB", "PUMA_NORMAL_PROBE_WIFI"):
                    with mock.patch.dict(os.environ, {env_var: "1"}, clear=False):
                        with self.assertRaises(PermissionError):
                            se.authorise_exploratory_execution(
                                self.scn, val["fingerprint"], direct_local_run=True,
                            )
                        with self.assertRaises(PermissionError):
                            se.start_scenario_execution(
                                self.scn, direct_local_run=True, normal_plan_digest="a" * 64,
                            )
        finally:
            srv.shutdown()
            srv.server_close()

    def test_readiness_blocker_codes_hw_missing_and_no_unreviewed_on_quick_ready(self):
        # Quick Run ready -> quick_run_ready present, NO "Live scope not reviewed" / "unreviewed"
        val = self._validate()
        nr = val["normal_run_readiness"]
        self.assertTrue(nr["quick_run_available_with_pledge"])
        self.assertEqual(nr["quick_run_blocker_codes"], [])
        codes = [it["code"] for it in nr["issues"]]
        titles = [it["title"] for it in nr["issues"]]
        self.assertIn("quick_run_ready", codes)
        self.assertNotIn("unreviewed", codes)
        self.assertNotIn("Live scope not reviewed", titles)

        # Missing hardware serial -> distinct hardware_identity_missing code & label (NOT cleanup_required)
        with wb.transaction() as db:
            did_nohw, _ = _seed_device(db, serial="SER-NOHW-2", hw_serial=None, epoch_id="ep-nohw-2")
        nohw_scn = _save_scenario("scn-w6-nohw", did_nohw)
        val_nohw = self._validate(scn=nohw_scn)
        nr_nohw = val_nohw["normal_run_readiness"]
        self.assertFalse(nr_nohw["quick_run_eligible"])
        self.assertIn("hardware_identity_missing", nr_nohw["quick_run_blocker_codes"])
        self.assertNotIn("cleanup_required", nr_nohw["quick_run_blocker_codes"])
        self.assertIn(
            "Phone hardware identity is not recorded. Re-scan the connected phone in Phones.",
            nr_nohw["quick_run_blockers"],
        )

        # Appium down -> blocker code appium_not_found
        val_ap = self._validate(health=_down_health(reachable=False))
        self.assertTrue(
            {"appium_not_found", "appium_unreachable"} & set(val_ap["normal_run_readiness"]["quick_run_blocker_codes"])
        )

    def test_selected_multi_phone_target_validation_notes_cap_and_check_constraint(self):
        # Multi-phone plan: mode="selected" requires only selected phone's permission
        with wb.transaction() as db:
            did2, _ = _seed_device(db, serial="SER-W6-2", hw_serial="HW-W6-2", epoch_id="ep-w6-2")
        n2 = {
            "id": "n2", "kind": "action", "label": "Phone 2 brightness",
            "app_id": "settings", "action_id": "get_brightness",
            "device_id": did2, "target_device_id": "", "inputs": {},
            "ground_truth": {"capture_screenshot": False, "record_gtl": False},
            "repeat": {"count": 1},
        }
        multi = _save_scenario("scn-w6-2phone", self.did, nodes=[*self.scn["nodes"], n2])
        devs = {d["id"]: d for d in wb.devices()}
        fp = se.scenario_fingerprint(multi, devs=devs, already_expanded=True)
        plan = normal_saved_plan.describe(multi, multi, devs, fp, direct_local_run=True)
        perms = {
            normal_saved_plan._sha(self.did): {
                "pledge_id": self.pledge_id,
                "expires_utc": (datetime.now(timezone.utc) + timedelta(minutes=20)).isoformat(),
            }
        }
        ev = normal_owned_dispatch.reviewed_run_evidence(
            multi, multi, devs, fp, plan["digest"], perms,
            direct_local_run=True, selected_node_ids=["n1"],
        )
        self.assertEqual(ev["owned_plan"]["digest"], plan["digest"])
        self.assertEqual(set(ev["owned_device_permissions"]), {normal_saved_plan._sha(self.did)})

        # target_device_id missing / synthetic rejected in normal_saved_plan.describe
        bad_target = _save_scenario(
            "scn-w6-badtarget", self.did,
            nodes=[{**self.scn["nodes"][0], "target_device_id": "missing-dev"}],
        )
        bt_fp = se.scenario_fingerprint(bad_target, devs=devs, already_expanded=True)
        bt_plan = normal_saved_plan.describe(bad_target, bad_target, devs, bt_fp, direct_local_run=True)
        self.assertIn("unassigned_phone", bt_plan["blockers"])

        with wb.transaction() as db:
            syn_id, _ = _seed_device(
                db, serial="SYNTH-T-1", hw_serial="HW-ST-1", epoch_id="ep-st-1",
                device_origin="synthetic", is_synthetic=True, origin_provenance="synthetic_fixture", pledge=False,
            )
        devs2 = {d["id"]: d for d in wb.devices()}
        syn_target = _save_scenario(
            "scn-w6-syntarget", self.did,
            nodes=[{**self.scn["nodes"][0], "target_device_id": syn_id}],
        )
        st_fp = se.scenario_fingerprint(syn_target, devs=devs2, already_expanded=True)
        st_plan = normal_saved_plan.describe(syn_target, syn_target, devs2, st_fp, direct_local_run=True)
        self.assertIn("not_registered_physical", st_plan["blockers"])

        # models.py operator_notes cap (200) and group label/title fallback
        many_notes = [{"id": f"note-{i}", "prompt_kind": "k", "action_taken": "a"} for i in range(250)]
        norm = se.normalize_scenario({
            "id": "scn-cap",
            "name": "Cap test",
            "nodes": [{**self.scn["nodes"][0], "operator_notes": many_notes}],
            "groups": [{"id": "g1", "label": "My Label Group", "node_ids": ["n1"]},
                       {"id": "g2", "title": "My Title Group", "node_ids": ["n1"]}],
        })
        self.assertEqual(len(norm["nodes"][0]["operator_notes"]), 200)
        self.assertEqual(norm["nodes"][0]["operator_notes"][-1]["id"], "note-249")
        self.assertEqual(norm["groups"][0]["name"], "My Label Group")
        self.assertEqual(norm["groups"][1]["name"], "My Title Group")

        # SQLite CHECK constraint on scenario_run_operator_notes
        srv, _ = self._start_server()
        try:
            srun_id = "srun-0123456789ab"
            with wb.transaction() as db:
                db.execute(
                    """INSERT INTO scenario_runs(id,scenario_id,scenario_revision,state,started_at,summary,validation_json,fitness_json)
                       VALUES (?,'scn-1',1,'completed_with_review',?,'Review','{}','{}')""",
                    (srun_id, wb.now()),
                )
            code, _ = self._http(
                srv, "POST", f"/api/scenario-runs/{srun_id}/operator-note",
                {"node_id": "n1", "prompt_kind": "info", "action_taken": "noted"},
            )
            self.assertEqual(code, 201)
            with wb.transaction() as db:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(
                        """INSERT INTO scenario_run_operator_notes
                           (id, scenario_run_id, node_id, prompt_kind, prompt_text, action_taken,
                            recorded_utc, operator_reported, independently_observed)
                           VALUES ('bad-1', ?, 'n1', 'k', 't', 'a', ?, 0, 1)""",
                        (srun_id, wb.now()),
                    )
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
