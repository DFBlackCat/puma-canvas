"""Unit and HTTP tests for PUMA Farm 0.8.0-beta.2, regression lab, and dual-AVD isolation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from puma_canvas import avd_manager as am
from puma_canvas import device_provider as dp
from puma_canvas import farm_provider as fp
from puma_canvas import farm_service as fs
from puma_canvas import virtual_regression_lab as vrl
import server as srv
import workbench as wb


class FarmB2TestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()

    def tearDown(self) -> None:
        dp.reset_device_provider()
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()


class FarmB2FeatureTests(FarmB2TestBase):
    def test_device_events_lifecycle_history(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Lab Pixel 9",
            "environment_kind": "physical",
            "serial": "PIX9-EVT",
            "availability": "ready",
        })
        fs.update_device(dev["id"], {"friendly_name": "Lab Pixel 9 Primary"})
        fs.update_device(dev["id"], {"availability": "needs_prep"})
        fs.capture_snapshot(dev["id"], reason="baseline")
        with mock.patch.object(fs, "_is_port_busy", return_value=False):
            lease = fs.acquire_lease(dev["id"], owner="alice", preferred_port=4730)
            fs.release_lease(lease["id"], reason="done")
            lease_exp = fs.acquire_lease(dev["id"], owner="bob", ttl_seconds=60, preferred_port=4731)
            fs.reap_stale_leases(now_iso="2099-01-01T00:00:00.000+00:00")
            self.assertEqual(fs.list_leases(status="expired")[0]["id"], lease_exp["id"])
        fs.assign_device_role(dev["id"], "Sender", scenario_id="scen-1")
        fs.record_device_event(dev["id"], "avd_started", summary="Booted test AVD.")
        fs.record_device_event(dev["id"], "avd_stopped", summary="Stopped test AVD.")
        fs.record_device_event(dev["id"], "snapshot_restored", summary="Restored clean_baseline.")
        fs.archive_device(dev["id"], archived=True)

        events = fs.list_device_events(dev["id"], limit=100)
        types_seen = {e["event_type"] for e in events}
        for expected in (
            "registered",
            "renamed",
            "readiness_changed",
            "snapshot_saved",
            "snapshot_restored",
            "lease_acquired",
            "lease_released",
            "lease_reaped",
            "role_assigned",
            "avd_started",
            "avd_stopped",
            "archived",
        ):
            self.assertIn(expected, types_seen, f"Missing event type: {expected}")

        # Discovery event recorded when refresh inserts a brand-new device.
        fake_discovered = [{
            "id": "disc-dev-1",
            "alias": "Discovered Emulator",
            "serial": "emulator-5560",
            "state": "device",
            "transport": "Emulator",
        }]
        with mock.patch.object(wb, "discover_devices", return_value=fake_discovered), \
                mock.patch.object(fs.shutil, "which", return_value="adb"), \
                mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 100, "charging": True}), \
                mock.patch.object(fs, "_probe_storage_free_mb", return_value=2048), \
                mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"), \
                mock.patch.object(fs, "_probe_build_fingerprint", return_value="fp-test"):
            fs.refresh_inventory(probe_adb=True, create_snapshots=False)
        disc_events = fs.list_device_events("disc-dev-1")
        self.assertIn("discovered", {e["event_type"] for e in disc_events})

    def test_account_aliases_upsert_and_validation(self) -> None:
        dev = fs.register_device({"friendly_name": "Account Phone", "environment_kind": "virtual", "serial": "emulator-5554"})
        rec, created = fs.upsert_account_alias(dev["id"], {
            "app_id": "signal",
            "account_alias": "Lab A",
            "status": "pending",
            "notes": "OTP awaiting",
        })
        self.assertTrue(created)
        self.assertEqual(rec["status"], "pending")

        updated, created2 = fs.upsert_account_alias(dev["id"], {
            "app_id": "signal",
            "account_alias": "Lab A",
            "status": "ready",
            "notes": "Logged in",
        })
        self.assertFalse(created2)
        self.assertEqual(updated["id"], rec["id"])
        self.assertEqual(updated["status"], "ready")
        self.assertEqual(updated["notes"], "Logged in")

        listed = fs.list_account_aliases(dev["id"])
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["account_alias"], "Lab A")

        with self.assertRaises(ValueError):
            fs.upsert_account_alias(dev["id"], {
                "app_id": "signal",
                "account_alias": "Lab B",
                "status": "invalid_status",
            })

    def test_managed_appium_port_range_and_external_refusal(self) -> None:
        # Must strictly refuse ports 4723 and 4724 for managed Appium start/stop.
        with self.assertRaises(ValueError):
            fs.start_managed_appium(port=4723)
        with self.assertRaises(ValueError):
            fs.start_managed_appium(port=4724)
        with self.assertRaises(PermissionError):
            fs.stop_managed_appium(4723)
        with self.assertRaises(PermissionError):
            fs.stop_managed_appium(4724)

        class _FakeProc:
            def __init__(self, pid: int) -> None:
                self.pid = pid
                self.returncode = None

            def poll(self):
                return self.returncode

            def terminate(self) -> None:
                self.returncode = 0

            def wait(self, timeout: float | None = None) -> int:
                self.returncode = 0
                return 0

            def kill(self) -> None:
                self.returncode = -9

        fake_proc = _FakeProc(98765)
        with mock.patch.object(fs, "_resolve_appium_launch_command", return_value=["node", "appium.js", "--port", "4725"]), \
                mock.patch.object(fs, "_is_port_busy", return_value=False), \
                mock.patch.object(fs.subprocess, "Popen", return_value=fake_proc), \
                mock.patch.object(wb, "process_exists", return_value=True):
            started = fs.start_managed_appium()
            self.assertGreaterEqual(started["port"], 4725)
            self.assertLessEqual(started["port"], 4799)
            self.assertEqual(started["ownership"], "managed")
            self.assertEqual(started["managed_pid"], 98765)

            mstatus = fs.managed_appium_status(probe=False)
            self.assertEqual(mstatus["managed_port_range"], {"start": 4725, "end": 4799})
            self.assertEqual(mstatus["managed_count"], 1)
            self.assertEqual(mstatus["managed_ports"][0]["port"], started["port"])

            stopped = fs.stop_managed_appium(started["port"])
            self.assertTrue(stopped["stopped"])
            self.assertEqual(stopped["ownership"], "managed")

        # External port row must never be stopped.
        with wb.transaction() as db:
            db.execute(
                """INSERT OR REPLACE INTO farm_appium_pool
                   (port, state, device_id, lease_id, managed_pid, endpoint_url, last_status_json, updated_at)
                   VALUES (4735, 'external', '', '', NULL, 'http://127.0.0.1:4735', '{}', '2026-12-20T00:00:00.000+00:00')"""
            )
        with self.assertRaises(PermissionError):
            fs.stop_managed_appium(4735)

    def test_assign_device_role_and_replacement(self) -> None:
        dev_a = fs.register_device({"friendly_name": "AVD A", "environment_kind": "virtual", "serial": "emulator-5554", "availability": "ready"})
        dev_b = fs.register_device({"friendly_name": "AVD B", "environment_kind": "virtual", "serial": "emulator-5556", "availability": "ready"})

        res1 = fs.assign_device_role(dev_a["id"], "Sender", scenario_id="wear-01")
        self.assertEqual(res1["device"]["canvas_role"], "Sender")
        self.assertEqual(res1["device"]["canvas_role_meta"]["scenario_id"], "wear-01")

        # Reassigning the same role in the same scenario with replace=False raises ConflictError.
        with self.assertRaises(wb.ConflictError):
            fs.assign_device_role(dev_b["id"], "Sender", scenario_id="wear-01", replace=False)

        # replace=True reassigns cleanly and clears dev_a.
        res2 = fs.assign_device_role(dev_b["id"], "Sender", scenario_id="wear-01", replace=True)
        self.assertEqual(res2["replaced_device_id"], dev_a["id"])
        self.assertEqual(fs.get_device(dev_a["id"])["canvas_role"], "")
        self.assertEqual(fs.get_device(dev_b["id"])["canvas_role"], "Sender")

    def test_provider_startup_registration_and_opt_out(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PUMA_DISABLE_FARM_PROVIDER", None)
            chosen = srv.configure_device_provider(preview=False, disable_farm_provider=False)
            self.assertEqual(chosen, "farm")
            self.assertIsInstance(dp.get_device_provider(), fp.FarmDeviceProvider)

        chosen_flag = srv.configure_device_provider(preview=False, disable_farm_provider=True)
        self.assertEqual(chosen_flag, "local_adb")
        self.assertIsInstance(dp.get_device_provider(), dp.LocalAdbDeviceProvider)

        with mock.patch.dict(os.environ, {"PUMA_DISABLE_FARM_PROVIDER": "1"}):
            chosen_env = srv.configure_device_provider(preview=False, disable_farm_provider=False)
            self.assertEqual(chosen_env, "local_adb")
            self.assertIsInstance(dp.get_device_provider(), dp.LocalAdbDeviceProvider)

        chosen_preview = srv.configure_device_provider(preview=True, disable_farm_provider=False)
        self.assertEqual(chosen_preview, "local_adb")

    def test_avd_manager_extra_roots_discovery_and_host_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root_base = Path(tmp)
            host_dir = root_base / "host_avds"
            host_dir.mkdir()
            (host_dir / "Medium_Phone_API_35.ini").write_text("target=android-35\n", encoding="utf-8")
            default_dir = root_base / "default_farm"
            default_dir.mkdir()
            extra_a = root_base / "extra_a"
            extra_b = root_base / "extra_b"
            extra_a.mkdir()
            extra_b.mkdir()
            (extra_a / "Farm_A.ini").write_text(f"path={extra_a / 'Farm_A.avd'}\ntarget=android-35\n", encoding="utf-8")
            (extra_b / "Farm_B.ini").write_text(f"path={extra_b / 'Farm_B.avd'}\ntarget=android-35\n", encoding="utf-8")

            reg = root_base / "farm_avd_roots.json"
            reg.write_text(json.dumps({"roots": [str(extra_a), str(extra_b), str(host_dir)]}), encoding="utf-8")

            listed = am.list_all_avds(default_dir, include_host=True, host_avd_home=host_dir, registry_path=reg)
            by_name = {item["name"]: item for item in listed["avds"]}
            self.assertIn("Farm_A", by_name)
            self.assertIn("Farm_B", by_name)
            self.assertIn("Medium_Phone_API_35", by_name)
            self.assertTrue(by_name["Farm_A"]["isolated"])
            self.assertEqual(by_name["Farm_A"]["source"], "farm_extra")
            self.assertTrue(by_name["Medium_Phone_API_35"]["protected"])
            self.assertFalse(by_name["Medium_Phone_API_35"]["isolated"])
            # Host dir must never be treated as an extra isolated root.
            self.assertNotIn(str(host_dir.resolve()), listed["extra_avd_homes"])
            self.assertEqual(
                am.resolve_farm_avd_home("Farm_B", default_dir, registry_path=reg, host_avd_home=host_dir),
                extra_b.resolve(),
            )


class VirtualRegressionLabTests(unittest.TestCase):
    def test_all_seven_failure_taxonomy_classifications(self) -> None:
        self.assertEqual(len(vrl.FAILURE_TAXONOMY), 7)
        cases = [
            ("wait_boot_readiness", "AVD emulator sys.boot_completed timeout", "emulator_failure"),
            ("verify_appium_session", "Appium session not created on 127.0.0.1:4725", "appium_failure"),
            ("execute_scenario", "pumapy GTL selector not found in upstream action_catalog", "upstream_puma_failure"),
            ("execute_scenario", "App version mismatch: installed 1.2, pin mismatch", "app_compatibility_failure"),
            ("execute_scenario", "Scenario workflow node validation failed", "canvas_execution_failure"),
            ("verify_journal", "SQLite journal ledger_hash mismatch during reconciliation", "journal_persistence_failure"),
            ("restore_baseline", "Out of memory: insufficient available host RAM (WHPX)", "environmental_failure"),
        ]
        seen = set()
        for stage, text, expected in cases:
            got = vrl.classify_failure(stage, text)
            self.assertEqual(got, expected, f"Expected {expected} for '{text}', got {got}")
            seen.add(got)
        self.assertEqual(seen, set(vrl.FAILURE_TAXONOMY))

        # Explicit metadata override wins.
        self.assertEqual(
            vrl.classify_failure("execute_scenario", "opaque error", {"failure_category": "environmental_failure"}),
            "environmental_failure",
        )

    def test_ten_iteration_deterministic_regression_report(self) -> None:
        call_counts = {
            "restore": 0,
            "ready": 0,
            "appium": 0,
            "scenario": 0,
            "journal": 0,
            "export": 0,
            "cleanup": 0,
        }

        def bump(key: str):
            def _fn(ctx):
                call_counts[key] += 1
                return {"ok": True, "iter": ctx["iteration"]}
            return _fn

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "virtual_regression_report.json"
            report = vrl.run_regression_lab(
                iterations=10,
                avd_name="PUMA_Farm_Disposable_API35",
                serial="emulator-5556",
                appium_port=4725,
                baseline_snapshot="clean_baseline",
                restore_baseline_fn=bump("restore"),
                wait_ready_fn=bump("ready"),
                verify_appium_fn=bump("appium"),
                run_scenario_fn=bump("scenario"),
                verify_journal_fn=bump("journal"),
                export_dataset_fn=bump("export"),
                cleanup_restore_fn=bump("cleanup"),
                output_path=out_path,
            )
            self.assertEqual(report["iterations_completed"], 10)
            self.assertEqual(report["passed_count"], 10)
            self.assertEqual(report["failed_count"], 0)
            self.assertEqual(report["pass_rate"], 1.0)
            self.assertEqual(set(report["failure_counts"].keys()), set(vrl.FAILURE_TAXONOMY))
            self.assertTrue(all(v == 0 for v in report["failure_counts"].values()))
            self.assertTrue(all(v == 10 for v in call_counts.values()))
            self.assertTrue(out_path.is_file())
            loaded = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["passed_count"], 10)

    def test_mixed_failures_populate_taxonomy_counts(self) -> None:
        def scenario_fn(ctx):
            if ctx["iteration"] == 2:
                raise RuntimeError("App version mismatch for signal")
            if ctx["iteration"] == 4:
                raise RuntimeError("Appium session not created")
            return {"ok": True}

        report = vrl.run_regression_lab(iterations=5, run_scenario_fn=scenario_fn)
        self.assertEqual(report["passed_count"], 3)
        self.assertEqual(report["failed_count"], 2)
        self.assertEqual(report["pass_rate"], 0.6)
        self.assertEqual(report["failure_counts"]["app_compatibility_failure"], 1)
        self.assertEqual(report["failure_counts"]["appium_failure"], 1)


class DualAvdIsolationAndHttpTests(FarmB2TestBase):
    def setUp(self) -> None:
        super().setUp()
        self.httpd = srv.FarmHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.httpd.preview = False
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def _request(self, method: str, path: str, body: dict | None = None):
        headers = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            headers["X-PUMA-Token"] = srv.TOKEN
            data = json.dumps(body or {}).encode("utf-8")
        req = Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_dual_avd_identity_reservation_port_and_failure_isolation(self) -> None:
        dev_a = fs.register_device({
            "id": "virt-avd-a",
            "friendly_name": "PUMA_Farm_Disposable_API35",
            "environment_kind": "virtual",
            "serial": "emulator-5554",
            "availability": "ready",
            "battery_pct": 100,
            "charging": True,
            "storage_free_mb": 2048,
            "clock_offset_ms": 0,
            "locale": "en-GB",
            "timezone": "Europe/London",
        })
        dev_b = fs.register_device({
            "id": "virt-avd-b",
            "friendly_name": "PUMA_Farm_Disposable_B_API35",
            "environment_kind": "virtual",
            "serial": "emulator-5556",
            "availability": "offline",  # Simulated AVD B offline while AVD A succeeds
        })
        self.assertNotEqual(dev_a["id"], dev_b["id"])
        self.assertNotEqual(dev_a["serial"], dev_b["serial"])

        # Simulated AVD B offline failure does not prevent AVD A readiness check succeeding.
        provider = fp.FarmDeviceProvider(service=fs)
        rep_a = provider.check_readiness([dev_a["id"]])
        rep_b = provider.check_readiness([dev_b["id"]])
        self.assertEqual(rep_b["overall"], "blocked")
        self.assertEqual(rep_a["overall"], "ready")

        with mock.patch.object(fs, "_is_port_busy", return_value=False):
            lease_a = fs.acquire_lease(dev_a["id"], owner="lab-a", preferred_port=4725)
            lease_b = fs.acquire_lease(dev_b["id"], owner="lab-b", preferred_port=4726)
            self.assertEqual(lease_a["appium_port"], 4725)
            self.assertEqual(lease_b["appium_port"], 4726)
            self.assertNotEqual(lease_a["appium_port"], lease_b["appium_port"])

            # Snapshots stay isolated per device.
            snap_a = fs.capture_snapshot(dev_a["id"], reason="clean_baseline_a")
            snap_b = fs.capture_snapshot(dev_b["id"], reason="clean_baseline_b")
            self.assertNotEqual(snap_a["sha256"], snap_b["sha256"])

            fs.release_lease(lease_a["id"])
            fs.release_lease(lease_b["id"])

    def test_new_b2_rest_endpoints(self) -> None:
        st, reg = self._request("POST", "/api/farm/devices/register", {
            "friendly_name": "HTTP B2 Device",
            "environment_kind": "virtual",
            "serial": "emulator-5562",
            "availability": "ready",
        })
        self.assertEqual(st, 201)
        did = reg["id"]

        st, acc_create = self._request("POST", f"/api/farm/devices/{did}/accounts", {
            "app_id": "whatsapp",
            "account_alias": "Beta Lab 1",
            "status": "pending",
            "notes": "Preparing SIM",
        })
        self.assertEqual(st, 201)
        self.assertTrue(acc_create["created"])

        st, acc_upd = self._request("POST", f"/api/farm/devices/{did}/accounts", {
            "app_id": "whatsapp",
            "account_alias": "Beta Lab 1",
            "status": "ready",
            "notes": "Verified",
        })
        self.assertEqual(st, 200)
        self.assertFalse(acc_upd["created"])

        st, acc_list = self._request("GET", f"/api/farm/devices/{did}/accounts")
        self.assertEqual(st, 200)
        self.assertEqual(len(acc_list["accounts"]), 1)
        self.assertEqual(acc_list["accounts"][0]["status"], "ready")

        st, role_res = self._request("POST", f"/api/farm/devices/{did}/assign-role", {
            "role": "Receiver",
            "scenario_id": "s-42",
        })
        self.assertEqual(st, 200)
        self.assertEqual(role_res["role"], "Receiver")

        st, hist = self._request("GET", f"/api/farm/devices/{did}/history")
        self.assertEqual(st, 200)
        event_types = {e["event_type"] for e in hist["events"]}
        self.assertIn("registered", event_types)
        self.assertIn("account_updated", event_types)
        self.assertIn("role_assigned", event_types)

        # Managed Appium API strictly refuses stopping external port 4723.
        st, stop_ext = self._request("POST", "/api/farm/appium/stop", {"port": 4723})
        self.assertEqual(st, 403)
        self.assertIn("refusing", stop_ext["error"].lower())

        # Managed Appium API strictly refuses starting on port 4723.
        st, start_ext = self._request("POST", "/api/farm/appium/start", {"port": 4723})
        self.assertEqual(st, 400)
        self.assertIn("4725", start_ext["error"])


if __name__ == "__main__":
    unittest.main()
