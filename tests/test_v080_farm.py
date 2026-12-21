"""Unit and HTTP tests for PUMA Farm 0.8.0-beta.1 backend, provider, and REST API."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from puma_canvas import device_provider as dp
from puma_canvas import farm_provider as fp
from puma_canvas import farm_service as fs
import server as srv
import workbench as wb


class FarmTestBase(unittest.TestCase):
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


class FarmServiceTests(FarmTestBase):
    def test_schema_idempotent_and_builtin_profiles_seeded(self) -> None:
        fs.ensure_schema()
        fs.ensure_schema()
        profiles = fs.list_profiles()
        ids = {p["id"] for p in profiles}
        self.assertIn("android-messaging-lab", ids)
        self.assertIn("clean-browser-capture", ids)
        by_id = {p["id"]: p for p in profiles}
        self.assertEqual(by_id["android-messaging-lab"]["name"], "Android Messaging Lab")
        self.assertEqual(by_id["clean-browser-capture"]["name"], "Clean Browser Capture")
        self.assertTrue(by_id["android-messaging-lab"]["builtin"])

    def test_device_crud_and_archive_filtering(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Bench Pixel 8",
            "environment_kind": "physical",
            "serial": "PIX8-001",
            "manufacturer": "Google",
            "model": "Pixel 8",
            "android_version": "14",
            "availability": "ready",
            "battery_pct": 88,
            "charging": True,
            "storage_free_mb": 4096,
            "locale": "en-GB",
            "timezone": "Europe/London",
            "clock_offset_ms": 120,
        })
        self.assertEqual(dev["environment_kind"], "physical")
        self.assertEqual(dev["availability"], "ready")
        self.assertTrue(dev["charging"])

        # Duplicate ID rejected with ConflictError.
        with self.assertRaises(wb.ConflictError):
            fs.register_device({"id": dev["id"], "friendly_name": "Dup"})

        # Register virtual device.
        vdev = fs.register_device({
            "friendly_name": "Disposable AVD",
            "environment_kind": "virtual",
            "serial": "emulator-5554",
            "availability": "offline",
        })
        self.assertEqual(len(fs.list_devices()), 2)
        self.assertEqual([d["id"] for d in fs.list_devices(environment_kind="virtual")], [vdev["id"]])

        # Update / rename.
        updated = fs.update_device(dev["id"], {"friendly_name": "Primary Pixel 8", "notes": "Cable slot A"})
        self.assertEqual(updated["friendly_name"], "Primary Pixel 8")
        self.assertEqual(updated["notes"], "Cable slot A")

        # Archive & restore.
        archived = fs.archive_device(dev["id"], archived=True)
        self.assertTrue(archived["archived"])
        self.assertEqual(archived["availability"], "archived")
        self.assertEqual([d["id"] for d in fs.list_devices(include_archived=False)], [vdev["id"]])
        self.assertEqual(len(fs.list_devices(include_archived=True)), 2)

        restored = fs.archive_device(dev["id"], archived=False)
        self.assertFalse(restored["archived"])
        self.assertEqual(restored["availability"], "offline")

    def test_immutable_snapshot_isolation_and_digest(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Snap Phone",
            "environment_kind": "physical",
            "serial": "SNAP-1",
            "availability": "ready",
            "battery_pct": 90,
            "clock_offset_ms": 50,
            "packages": [{"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1"}],
        })
        snap = fs.capture_snapshot(dev["id"], reason="prep")
        canonical = json.dumps(snap["snapshot"], sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(snap["sha256"], hashlib.sha256(canonical.encode("utf-8")).hexdigest())

        # Mutate live row heavily after snapshot capture.
        fs.update_device(dev["id"], {
            "friendly_name": "Renamed Phone",
            "battery_pct": 12,
            "clock_offset_ms": 9500,
            "availability": "needs_prep",
            "packages": [],
        })
        listed = fs.list_snapshots(dev["id"])
        saved = next(item for item in listed if item["id"] == snap["id"])
        self.assertEqual(saved["snapshot"]["friendly_name"], "Snap Phone")
        self.assertEqual(saved["snapshot"]["battery_pct"], 90)
        self.assertEqual(saved["snapshot"]["clock_offset_ms"], 50)
        self.assertEqual(len(saved["snapshot"]["packages"]), 1)
        self.assertEqual(saved["sha256"], snap["sha256"])

    def test_prep_profile_evaluation(self) -> None:
        ready_dev = fs.register_device({
            "friendly_name": "Browser Ready",
            "environment_kind": "physical",
            "availability": "ready",
            "battery_pct": 75,
            "storage_free_mb": 4096,
            "clock_offset_ms": 250,
            "locale": "en-GB",
            "timezone": "Europe/London",
            "packages": [{"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1"}],
        })
        ok_report = fs.evaluate_prep_profile(ready_dev["id"], "clean-browser-capture")
        self.assertTrue(ok_report["ready"])
        self.assertEqual(ok_report["overall"], "ready")

        bad_dev = fs.register_device({
            "friendly_name": "Needs Prep Phone",
            "environment_kind": "unknown",
            "availability": "ready",
            "battery_pct": 10,
            "charging": False,
            "storage_free_mb": 512,
            "clock_offset_ms": 12000,
            "locale": "fr-FR",
            "timezone": "",
            "packages": [],
        })
        fail_report = fs.evaluate_prep_profile(bad_dev["id"], "clean-browser-capture")
        self.assertFalse(fail_report["ready"])
        self.assertEqual(fail_report["overall"], "needs_prep")
        by_id = {c["id"]: c["status"] for c in fail_report["checks"]}
        self.assertEqual(by_id["environment_kind"], "fail")
        self.assertEqual(by_id["battery"], "fail")
        self.assertEqual(by_id["storage"], "fail")
        self.assertEqual(by_id["clock_offset"], "fail")
        self.assertEqual(by_id["locale"], "fail")
        self.assertEqual(by_id["required_apps"], "fail")

    def test_app_compatibility_statuses(self) -> None:
        fake_catalog = [
            {"id": "firefox", "name": "Firefox", "package": "org.mozilla.firefox", "pins": ["160.0.1"], "action_count": 5},
            {"id": "chrome", "name": "Chrome", "package": "com.android.chrome", "pins": ["124.0"], "action_count": 4},
            {"id": "signal", "name": "Signal", "package": "org.thoughtcrime.securesms", "pins": [], "action_count": 3},
            {"id": "whatsapp", "name": "WhatsApp", "package": "com.whatsapp", "pins": ["2.25.1"], "action_count": 6},
        ]
        dev = fs.register_device({
            "friendly_name": "Compat Phone",
            "environment_kind": "physical",
            "availability": "ready",
            "packages": [
                {"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1"},
                {"package": "com.android.chrome", "name": "Chrome", "app_version": "131.0"},
                {"package": "org.thoughtcrime.securesms", "name": "Signal", "app_version": "7.10"},
                {"package": "com.example.other", "name": "Other", "app_version": "1.0"},
            ],
        })
        with mock.patch.object(wb, "catalog", return_value=fake_catalog):
            report = fs.get_app_compatibility(dev["id"])
        statuses = {row["app_id"]: row["status"] for row in report["apps"]}
        self.assertEqual(statuses["firefox"], "Installed")
        self.assertEqual(statuses["chrome"], "Version difference")
        self.assertEqual(statuses["signal"], "Untested")
        self.assertEqual(statuses["whatsapp"], "Unavailable")
        self.assertEqual(report["summary"], {
            "installed": 1,
            "version_difference": 1,
            "untested": 1,
            "unavailable": 1,
        })
        self.assertEqual([o["package"] for o in report["other_installed"]], ["com.example.other"])

    def test_appium_port_pool_skips_busy_external_ports(self) -> None:
        def fake_busy(port: int) -> bool:
            return port in {4723, 4724}

        with (
            mock.patch.object(fs, "_is_port_busy", side_effect=fake_busy),
            mock.patch.object(fs, "_probe_appium_http", return_value={"reachable": True, "ready": True, "version": "2.11.0", "message": "ok"}),
        ):
            allocated = fs.allocate_appium_port(device_id="dev-a", lease_id="lease-a")
            self.assertEqual(allocated, 4725)

            # External server on 4723 must never be stopped by stop_managed_appium.
            with self.assertRaises(PermissionError):
                fs.stop_managed_appium(4723)

            status = fs.appium_status(probe=False)
            by_port = {p["port"]: p for p in status["ports"]}
            self.assertEqual(by_port[4723]["state"], "external")
            self.assertEqual(by_port[4724]["state"], "external")
            self.assertEqual(by_port[4725]["state"], "allocated")

    def test_lease_contention_release_and_stale_reaping(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Lease Phone",
            "environment_kind": "physical",
            "availability": "ready",
        })
        with mock.patch.object(fs, "_is_port_busy", return_value=False):
            lease = fs.acquire_lease(dev["id"], owner="alice", ttl_seconds=60)
            self.assertEqual(lease["status"], "active")
            self.assertEqual(lease["appium_port"], 4723)

            # Active lease blocks second acquisition with LeaseConflictError.
            with self.assertRaises(fs.LeaseConflictError):
                fs.acquire_lease(dev["id"], owner="bob", ttl_seconds=60)

            # Active lease blocks archiving unless force=True.
            with self.assertRaises(fs.LeaseConflictError):
                fs.archive_device(dev["id"], archived=True)

            # Reaping in the future expires the lease and frees the device & port.
            future_iso = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
            reaped = fs.reap_stale_leases(now_iso=future_iso)
            self.assertEqual(reaped["reaped_count"], 1)
            self.assertEqual(reaped["reaped_lease_ids"], [lease["id"]])

            after = fs.get_device(dev["id"])
            self.assertEqual(after["active_lease_id"], "")
            self.assertIsNone(after["appium_port"])
            self.assertEqual(after["availability"], "ready")

            # Acquire again, then release explicitly.
            lease2 = fs.acquire_lease(dev["id"], owner="bob", ttl_seconds=600)
            self.assertEqual(lease2["appium_port"], 4723)
            released = fs.release_lease(lease2["id"], reason="done")
            self.assertEqual(released["status"], "released")
            self.assertEqual(fs.get_device(dev["id"])["active_lease_id"], "")

    def test_refresh_inventory_graceful_when_no_adb_or_phone(self) -> None:
        with mock.patch("shutil.which", return_value=None):
            res = fs.refresh_inventory(probe_adb=True, create_snapshots=True)
        self.assertFalse(res["adb_probed"])
        self.assertEqual(res["refreshed_count"], 0)
        self.assertTrue(res["warnings"])
        self.assertEqual(res["devices"], [])

    def test_battery_and_df_parsers(self) -> None:
        batt = fs._parse_dumpsys_battery(
            "Current Battery Service state:\n  AC powered: false\n  USB powered: true\n  status: 2\n  level: 84\n"
        )
        self.assertEqual(batt, {"battery_pct": 84, "charging": True})
        self.assertEqual(
            fs._parse_df_free_mb("Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/fuse 102400 20480 81920 20% /data\n"),
            80,
        )


class FarmProviderTests(FarmTestBase):
    def test_farm_provider_fulfills_abc_and_installs(self) -> None:
        provider = fp.install_farm_provider()
        self.assertIsInstance(provider, dp.DeviceProvider)
        self.assertIs(dp.get_device_provider(), provider)

        dev1 = fs.register_device({
            "friendly_name": "Alpha Unit",
            "environment_kind": "physical",
            "serial": "ALPHA-1",
            "availability": "ready",
            "battery_pct": 80,
            "storage_free_mb": 4096,
            "clock_offset_ms": 100,
            "locale": "en-GB",
            "timezone": "Europe/London",
            "packages": [{"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1"}],
        })
        dev2 = fs.register_device({
            "friendly_name": "Beta Unit",
            "environment_kind": "virtual",
            "serial": "emulator-5556",
            "availability": "ready",
        })

        # resolve_identity matches ID, serial, and friendly name.
        self.assertEqual(provider.resolve_identity(dev1["id"])["matched_by"], "device_id")
        self.assertEqual(provider.resolve_identity("ALPHA-1")["matched_by"], "serial")
        self.assertEqual(provider.resolve_identity("Alpha Unit")["matched_by"], "friendly_name")

        # check_readiness
        readiness = provider.check_readiness([dev1["id"]])
        self.assertIn("devices", readiness)
        self.assertIn(dev1["id"], readiness["devices"])

        # get_app_inventory returns a deep copy.
        apps = provider.get_app_inventory(dev1["id"])
        self.assertEqual(len(apps), 1)
        apps.append({"package": "mutated"})
        self.assertEqual(len(provider.get_app_inventory(dev1["id"])), 1)

        # acquire_reservation + release_reservation across two devices.
        with mock.patch.object(fs, "_is_port_busy", return_value=False):
            lease = provider.acquire_reservation([dev1["id"], dev2["id"]], owner="suite-test")
            self.assertEqual(lease.provider, "farm")
            self.assertEqual(set(lease.device_ids), {dev1["id"], dev2["id"]})
            self.assertEqual(len(fs.list_leases(status="active")), 2)

            # Rollback test: acquiring dev1 + dev2 again fails and leaves no partial lease.
            with self.assertRaises(fs.LeaseConflictError):
                provider.acquire_reservation([dev1["id"], dev2["id"]], owner="other")
            self.assertEqual(len(fs.list_leases(status="active")), 2)

            provider.release_reservation(lease)
            self.assertEqual(len(fs.list_leases(status="active")), 0)

        # snapshot + capabilities
        snap = provider.capture_environment_snapshot(dev1["id"])
        self.assertEqual(snap["device_id"], dev1["id"])
        self.assertEqual(snap["alias"], "Alpha Unit")
        self.assertTrue(snap["snapshot_id"].startswith("fsnap-"))
        caps = provider.get_capabilities(dev2["id"])
        self.assertEqual(caps["environment_kind"], "virtual")


class FarmHttpApiTests(FarmTestBase):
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

    def _request(self, method: str, path: str, body: dict | None = None, *, token: str | None = None):
        headers = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            headers["X-PUMA-Token"] = srv.TOKEN if token is None else token
            data = json.dumps(body or {}).encode("utf-8")
        req = Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=20) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw.decode("utf-8")
                return resp.status, parsed
        except HTTPError as err:
            raw = err.read()
            parsed = json.loads(raw.decode("utf-8"))
            return err.code, parsed

    def test_static_assets_and_version_metadata(self) -> None:
        status_js, body_js = self._request("GET", "/modules/farm-workspace.js")
        self.assertEqual(status_js, 200)
        self.assertIn("createFarmWorkspace", body_js)
        status_css, body_css = self._request("GET", "/farm/farm.css")
        self.assertEqual(status_css, 200)
        self.assertIn("#farm-workspace", body_css)

        root = Path(__file__).resolve().parent.parent
        version = (root / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+-(?:beta|rc)\.\d+$")
        self.assertEqual(version, "0.8.0-beta.7")
        self.assertIn('version = "0.8.0b7"', (root / "pyproject.toml").read_text(encoding="utf-8"))

    def test_farm_rest_lifecycle(self) -> None:
        status, summary = self._request("GET", "/api/farm/summary")
        self.assertEqual(status, 200)
        self.assertEqual(summary["total"], 0)

        status, reg = self._request("POST", "/api/farm/devices/register", {
            "friendly_name": "HTTP Pixel",
            "environment_kind": "physical",
            "serial": "HTTP-01",
            "availability": "ready",
            "battery_pct": 82,
            "storage_free_mb": 3000,
            "clock_offset_ms": 10,
            "locale": "en-GB",
            "timezone": "Europe/London",
            "packages": [{"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "160.0.1"}],
        })
        self.assertEqual(status, 201)
        did = reg["id"]

        status, devs = self._request("GET", "/api/farm/devices")
        self.assertEqual(status, 200)
        self.assertEqual(len(devs["devices"]), 1)

        status, _ = self._request("POST", f"/api/farm/devices/{did}/update", {"friendly_name": "HTTP Pixel Renamed"})
        self.assertEqual(status, 200)

        status, apps = self._request("GET", f"/api/farm/devices/{did}/apps")
        self.assertEqual(status, 200)
        self.assertIn("summary", apps)

        status, profs = self._request("GET", "/api/farm/profiles")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(profs["profiles"]), 2)

        status, check = self._request("POST", f"/api/farm/devices/{did}/check-profile", {"profile_id": "clean-browser-capture"})
        self.assertEqual(status, 200)
        self.assertTrue(check["ready"])

        status, snap = self._request("POST", f"/api/farm/devices/{did}/snapshot", {"reason": "http-test"})
        self.assertEqual(status, 201)
        status, snaps = self._request("GET", f"/api/farm/devices/{did}/snapshots")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(snaps["snapshots"]), 2)

        with mock.patch.object(fs, "_is_port_busy", return_value=False):
            status, lease = self._request("POST", "/api/farm/leases/acquire", {"device_id": did, "owner": "tester"})
            self.assertEqual(status, 201)
            status, conflict = self._request("POST", "/api/farm/leases/acquire", {"device_id": did, "owner": "rival"})
            self.assertEqual(status, 409)
            self.assertIn("already leased", conflict["error"])
            status, released = self._request("POST", f"/api/farm/leases/{lease['id']}/release", {"reason": "done"})
            self.assertEqual(status, 200)
            self.assertEqual(released["status"], "released")

        status, appium = self._request("GET", "/api/farm/appium/status?probe=0")
        self.assertEqual(status, 200)
        self.assertEqual(appium["port_range"], {"start": 4723, "end": 4799})

        status, reaped = self._request("POST", "/api/farm/leases/reap-stale", {})
        self.assertEqual(status, 200)
        self.assertEqual(reaped["reaped_count"], 0)

        status, _ = self._request("POST", f"/api/farm/devices/{did}/archive", {"archived": True})
        self.assertEqual(status, 200)
        status, missing = self._request("GET", "/api/farm/devices/does-not-exist/apps")
        self.assertEqual(status, 404)

    def test_avd_routes_return_501_without_module_and_delegate_when_present(self) -> None:
        with mock.patch.dict(sys.modules, {"puma_canvas.avd_manager": None}):
            status, body = self._request("GET", "/api/farm/avds")
            self.assertEqual(status, 501)
            self.assertFalse(body["available"])

        calls: list[tuple[str, tuple, dict]] = []
        fake_mod = types.ModuleType("puma_canvas.avd_manager")
        fake_mod.AvdSafetyError = PermissionError
        fake_mod.AvdError = RuntimeError

        def _fake_resolve_port(name, avd_home, *, port=None):
            calls.append(("resolve_port", (name, str(avd_home)), {"port": port}))
            if name.casefold() == "medium_phone_api_35":
                raise PermissionError("Protected AVD refused.")
            if name == "not_running":
                raise RuntimeError("No running disposable instance was found.")
            if port is not None and int(port) != 5560:
                raise PermissionError("Port is not owned by this AVD.")
            return 5560

        fake_mod.resolve_running_disposable_avd_port = _fake_resolve_port
        fake_mod.get_sdk_status = lambda: {
            "sdk": {"found": True, "system_images": [{"id": "system-images;android-35;google_apis;x86_64"}]},
            "host_resources": {},
            "protected_avd_names": ["Medium_Phone_API_35"],
        }
        fake_mod.list_all_avds = lambda avd_home=None, include_host=True: {
            "avds": [{"name": "Medium_Phone_API_35", "protected": True, "running": False, "isolated": False}],
        }

        def _fake_create(name, system_image, avd_home, **kw):
            calls.append(("create_disposable_avd", (name, system_image), kw))
            return {"name": name, "system_image": system_image, "created": True}

        def _fake_start(name, avd_home, **kw):
            calls.append(("start_avd", (name,), kw))
            return {"name": name, "started": True}

        def _fake_stop(**kw):
            calls.append(("stop_avd", (), dict(kw)))
            return {"name": kw.get("name"), "port": kw.get("port"), "stopped": True}

        def _fake_save(snap, **kw):
            calls.append(("save_snapshot", (snap,), dict(kw)))
            return {"snapshot": snap, "saved": True, "port": kw.get("port"), "avd_name": kw.get("avd_name")}

        def _fake_load(snap, **kw):
            calls.append(("load_snapshot", (snap,), dict(kw)))
            return {"snapshot": snap, "restored": True, "port": kw.get("port"), "avd_name": kw.get("avd_name")}

        fake_mod.create_disposable_avd = _fake_create
        fake_mod.start_avd = _fake_start
        fake_mod.stop_avd = _fake_stop
        fake_mod.list_snapshots = lambda **kw: [{"name": "clean"}]
        fake_mod.save_snapshot = _fake_save
        fake_mod.load_snapshot = _fake_load

        with mock.patch.dict(sys.modules, {"puma_canvas.avd_manager": fake_mod}):
            self.assertEqual(self._request("GET", "/api/farm/avds/sdk")[0], 200)
            st, avds = self._request("GET", "/api/farm/avds")
            self.assertEqual(st, 200)
            self.assertEqual(avds["avds"][0]["name"], "Medium_Phone_API_35")
            self.assertEqual(
                self._request("POST", "/api/farm/avds/create", {
                    "name": "disp_35",
                    "system_image": "system-images;android-35;google_apis;x86_64",
                })[0],
                201,
            )
            self.assertEqual(self._request("POST", "/api/farm/avds/disp_35/start", {})[0], 200)
            self.assertEqual(self._request("POST", "/api/farm/avds/disp_35/stop", {})[0], 200)
            stop_call = next(c for c in calls if c[0] == "stop_avd")
            self.assertEqual(stop_call[2]["name"], "disp_35")
            self.assertEqual(stop_call[2]["port"], 5560)

            self.assertEqual(self._request("POST", "/api/farm/avds/disp_35/snapshot", {"action": "save", "snapshot_name": "s1"})[0], 201)
            save_call = next(c for c in calls if c[0] == "save_snapshot")
            self.assertEqual(save_call[2]["avd_name"], "disp_35")
            self.assertEqual(save_call[2]["port"], 5560)

            st_snaps, snaps_body = self._request("GET", "/api/farm/avds/disp_35/snapshots")
            self.assertEqual(st_snaps, 200)
            self.assertEqual(snaps_body["snapshots"][0]["name"], "clean")

            self.assertEqual(self._request("POST", "/api/farm/avds/disp_35/snapshot", {"action": "restore", "snapshot_name": "s1"})[0], 200)
            load_call = next(c for c in calls if c[0] == "load_snapshot")
            self.assertEqual(load_call[2]["avd_name"], "disp_35")
            self.assertEqual(load_call[2]["port"], 5560)

            # Invalid snapshot action -> 400 and no mutation call.
            calls.clear()
            for bad_action in ("delete", "wipe", "bogus"):
                st_bad, _ = self._request("POST", "/api/farm/avds/disp_35/snapshot", {"action": bad_action, "snapshot_name": "s1"})
                self.assertEqual(st_bad, 400, msg=bad_action)
            self.assertEqual(calls, [])

            # Protected AVD refused with 403 and no mutation call.
            for path, payload in (
                ("/api/farm/avds/Medium_Phone_API_35/stop", {}),
                ("/api/farm/avds/Medium_Phone_API_35/snapshot", {"action": "save", "snapshot_name": "s1"}),
                ("/api/farm/avds/Medium_Phone_API_35/snapshot", {"action": "restore", "snapshot_name": "s1"}),
            ):
                st_prot, _ = self._request("POST", path, payload)
                self.assertEqual(st_prot, 403, msg=path)
            self.assertFalse(any(c[0] in {"stop_avd", "save_snapshot", "load_snapshot"} for c in calls))

            # Unrunning / wrong-port AVDs refused without defaulting to 5556.
            calls.clear()
            self.assertEqual(self._request("POST", "/api/farm/avds/not_running/stop", {})[0], 400)
            self.assertEqual(self._request("POST", "/api/farm/avds/disp_35/stop", {"port": 5556})[0], 403)
            self.assertEqual(self._request("POST", "/api/farm/avds/disp_35/snapshot", {"action": "save", "snapshot_name": "s1", "port": 5556})[0], 403)
            self.assertFalse(any(c[0] in {"stop_avd", "save_snapshot", "load_snapshot"} for c in calls))

            # Demo / preview mode refuses all mutating AVD routes with 403.
            calls.clear()
            prev_preview = self.httpd.preview
            self.httpd.preview = True
            try:
                for path, payload in (
                    ("/api/farm/avds/create", {"name": "disp_35", "system_image": "system-images;android-35;google_apis;x86_64"}),
                    ("/api/farm/avds/disp_35/start", {}),
                    ("/api/farm/avds/disp_35/stop", {}),
                    ("/api/farm/avds/disp_35/snapshot", {"action": "save", "snapshot_name": "s1"}),
                ):
                    st_prev, _ = self._request("POST", path, payload)
                    self.assertEqual(st_prev, 403, msg=path)
            finally:
                self.httpd.preview = prev_preview
            self.assertEqual(calls, [])

    def test_avd_manager_port_ownership_and_protected_stop(self) -> None:
        from puma_canvas import avd_manager as am

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            host_dir = root / "host_avds"
            farm_dir = root / "farm_avds"
            host_dir.mkdir(parents=True)
            farm_dir.mkdir(parents=True)

            # Protected AVD always refused.
            with self.assertRaises(am.AvdSafetyError):
                am.resolve_running_disposable_avd_port("Medium_Phone_API_35", farm_dir, host_avd_home=host_dir)
            with self.assertRaises(am.AvdSafetyError):
                am.stop_avd(name="Medium_Phone_API_35", avd_home=farm_dir, host_avd_home=host_dir)

            # Unmanaged AVD missing marker refused.
            avd_dir = farm_dir / "disp_test.avd"
            avd_dir.mkdir(parents=True)
            (farm_dir / "disp_test.ini").write_text("target=android-35\n", encoding="utf-8")
            with self.assertRaises(am.AvdSafetyError):
                am.resolve_running_disposable_avd_port("disp_test", farm_dir, host_avd_home=host_dir)

            (avd_dir / am.FARM_MARKER_FILENAME).write_text("{}", encoding="utf-8")
            # No live PID file -> AvdError.
            with self.assertRaises(am.AvdError):
                am.resolve_running_disposable_avd_port("disp_test", farm_dir, host_avd_home=host_dir)

            def _write_pid(port: int, pid: int, name: str = "disp_test") -> None:
                (avd_dir / f"puma_emulator_{port}.pid.json").write_text(
                    json.dumps({
                        "name": name,
                        "port": port,
                        "serial": f"emulator-{port}",
                        "pid": pid,
                        "avd_home": str(farm_dir.resolve()),
                    }),
                    encoding="utf-8",
                )

            _write_pid(5560, 1234)
            with mock.patch.object(am, "_pid_is_alive", side_effect=lambda p: p in {1234, 5678}):
                self.assertEqual(
                    am.resolve_running_disposable_avd_port("disp_test", farm_dir, host_avd_home=host_dir),
                    5560,
                )
                with self.assertRaises(am.AvdSafetyError):
                    am.resolve_running_disposable_avd_port("disp_test", farm_dir, port=5556, host_avd_home=host_dir)
                _write_pid(5562, 5678)
                with self.assertRaises(am.AvdError):
                    am.resolve_running_disposable_avd_port("disp_test", farm_dir, host_avd_home=host_dir)
                self.assertEqual(
                    am.resolve_running_disposable_avd_port("disp_test", farm_dir, port=5562, host_avd_home=host_dir),
                    5562,
                )


if __name__ == "__main__":
    unittest.main()
