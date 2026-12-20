"""Behavioural tests for puma_canvas.device_provider."""

from __future__ import annotations

from contextlib import contextmanager
import os
import tempfile
import unittest
from unittest import mock

from puma_canvas import device_provider as dp


class DeviceProviderSingletonTests(unittest.TestCase):
    def tearDown(self) -> None:
        dp.reset_device_provider()

    def test_default_provider_is_local_adb(self) -> None:
        dp.reset_device_provider()
        provider = dp.get_device_provider()
        self.assertIsInstance(provider, dp.LocalAdbDeviceProvider)
        self.assertIs(provider, dp.get_device_provider())

    def test_set_get_and_reset_custom_provider(self) -> None:
        class CustomProvider(dp.DeviceProvider):
            def discover_devices(self):
                return [{"id": "farm-1"}]

            def resolve_identity(self, device_ref):
                return {"device_id": device_ref, "id": device_ref}

            def check_readiness(self, device_ids):
                return {"overall": "ready", "ready": True, "devices": {}}

            def get_app_inventory(self, device_id):
                return [{"package": "org.example.app"}]

            def acquire_reservation(self, device_ids, owner=""):
                return dp.ReservationLease(
                    lease_id="farm-lease-1",
                    owner=owner,
                    device_ids=tuple(device_ids),
                    serials=(),
                    fences={},
                    acquired_at="2026-12-20T12:00:00.000+00:00",
                    provider="farm",
                )

            def release_reservation(self, lease):
                return None

            def capture_environment_snapshot(self, device_id):
                return {"device_id": device_id, "apps": []}

            def get_capabilities(self, device_id):
                return {"environment_kind": "virtual"}

        custom = CustomProvider()
        returned = dp.set_device_provider(custom)
        self.assertIs(returned, custom)
        self.assertIs(dp.get_device_provider(), custom)
        self.assertEqual(dp.get_device_provider().discover_devices(), [{"id": "farm-1"}])

        restored = dp.reset_device_provider()
        self.assertIsInstance(restored, dp.LocalAdbDeviceProvider)
        self.assertIsNot(restored, custom)

    def test_set_provider_rejects_none_and_incomplete_objects(self) -> None:
        with self.assertRaises(TypeError):
            dp.set_device_provider(None)  # type: ignore[arg-type]

        class Incomplete:
            def discover_devices(self):
                return []

        with self.assertRaises(TypeError):
            dp.set_device_provider(Incomplete())  # type: ignore[arg-type]


class LocalAdbDeviceProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.provider = dp.LocalAdbDeviceProvider()

    def test_discover_devices_delegates_and_copies(self) -> None:
        backend_rows = [{"id": "dev-1", "serial": "SER123", "packages": [{"package": "com.a"}]}]
        with mock.patch("workbench.discover_devices", return_value=backend_rows) as discover_mock:
            result = self.provider.discover_devices()

        discover_mock.assert_called_once_with()
        self.assertEqual(result, backend_rows)
        result[0]["packages"].append({"package": "com.mutated"})
        self.assertEqual(len(backend_rows[0]["packages"]), 1)

    def test_resolve_identity_matches_id_serial_and_confirmed_alias(self) -> None:
        live_devices = [
            {"id": "id-alpha", "serial": "SER-ALPHA", "alias": "Pixel Alpha"},
            {"id": "id-beta", "serial": "SER-BETA", "alias": "Moto Beta"},
        ]

        class FakeCursor:
            def __init__(self, rows):
                self._rows = rows

            def fetchall(self):
                return self._rows

        class FakeDb:
            def __init__(self, rows):
                self._rows = rows

            def execute(self, _sql, params):
                if params == ("HW-ALPHA",):
                    return FakeCursor([{"device_id": "id-alpha", "alias_type": "hardware_serial"}])
                return FakeCursor([])

        @contextmanager
        def fake_tx():
            yield FakeDb(None)

        with mock.patch("workbench.devices", return_value=live_devices), mock.patch(
            "workbench.transaction", side_effect=fake_tx
        ):
            by_id = self.provider.resolve_identity("id-alpha")
            by_serial = self.provider.resolve_identity("SER-BETA")
            by_alias = self.provider.resolve_identity("HW-ALPHA")
            with self.assertRaises(LookupError):
                self.provider.resolve_identity("missing-ref")
            with self.assertRaises(ValueError):
                self.provider.resolve_identity("   ")

        self.assertEqual(by_id["device_id"], "id-alpha")
        self.assertEqual(by_id["matched_by"], "device_id")
        self.assertEqual(by_serial["device_id"], "id-beta")
        self.assertEqual(by_serial["matched_by"], "serial")
        self.assertEqual(by_alias["device_id"], "id-alpha")
        self.assertEqual(by_alias["matched_by"], "alias")
        self.assertEqual(by_alias["alias_type"], "hardware_serial")

    def test_check_readiness_delegates_to_preflight_and_normal_readiness(self) -> None:
        live_devices = [
            {
                "id": "dev-phys",
                "serial": "SER123456",
                "state": "device",
                "transport": "USB ADB",
                "device_origin": "physical",
                "is_synthetic": False,
            }
        ]
        health = {
            "reachable": True,
            "ready": True,
            "checked": "2026-12-20T12:00:00.000+00:00",
            "version": "2.11.0",
            "message": "ready",
        }
        preflight = {
            "device_id": "dev-phys",
            "epoch_id": "ep-1",
            "overall": "ready",
            "gates": [{"id": "connection", "status": "ready"}],
            "resolved_bindings": {},
        }
        readiness_desc = {"quick_run_eligible": True, "issues": []}

        class FakeDb:
            pass

        @contextmanager
        def fake_tx():
            yield FakeDb()

        with (
            mock.patch("workbench.devices", return_value=live_devices),
            mock.patch("workbench.appium_health", return_value=health) as health_mock,
            mock.patch("workbench.transaction", side_effect=fake_tx),
            mock.patch("farm_domain.compute_preflight", return_value=preflight) as pf_mock,
            mock.patch("puma_canvas.normal_readiness.describe", return_value=readiness_desc) as desc_mock,
            mock.patch("puma_canvas.test_device_registry.has_saved_pledge", return_value=True),
            mock.patch("shutil.which", return_value="C:\\tools\\appium.cmd"),
        ):
            report = self.provider.check_readiness(["dev-phys", "dev-phys", "dev-missing"])

        health_mock.assert_called_once_with()
        pf_mock.assert_called_once()
        desc_mock.assert_called_once()
        self.assertEqual(desc_mock.call_args.kwargs["pledges"], {"dev-phys": "recorded"})
        self.assertTrue(report["devices"]["dev-phys"]["ready"])
        self.assertEqual(report["devices"]["dev-phys"]["normal_readiness"], readiness_desc)
        self.assertFalse(report["devices"]["dev-missing"]["found"])
        self.assertEqual(report["overall"], "blocked")
        self.assertFalse(report["ready"])

    def test_get_app_inventory_prefers_workspace_and_falls_back_to_packages(self) -> None:
        device = {
            "id": "dev-1",
            "serial": "SER-1",
            "packages": [{"package": "org.mozilla.firefox", "app_version": "133.0"}],
        }
        workspace_apps = [
            {
                "package": "com.android.chrome",
                "friendly_name": "Google Chrome",
                "version_name": "131.0",
                "meta": {"source": "workspace"},
            }
        ]
        with (
            mock.patch("workbench.devices", return_value=[device]),
            mock.patch("farm_domain.get_device_workspace", return_value={"apps": workspace_apps}) as ws_mock,
        ):
            apps = self.provider.get_app_inventory("dev-1")

        ws_mock.assert_called_once_with("dev-1", profile_only=True)
        self.assertEqual(apps, workspace_apps)
        apps[0]["meta"]["source"] = "mutated"
        self.assertEqual(workspace_apps[0]["meta"]["source"], "workspace")

        with (
            mock.patch("workbench.devices", return_value=[device]),
            mock.patch("farm_domain.get_device_workspace", side_effect=LookupError("no epoch")),
        ):
            fallback = self.provider.get_app_inventory("dev-1")

        self.assertEqual(fallback, device["packages"])
        fallback[0]["app_version"] = "0.0"
        self.assertEqual(device["packages"][0]["app_version"], "133.0")

    def test_acquire_and_release_reservation_uses_device_ownership_lock(self) -> None:
        live_devices = [
            {
                "id": "dev-1",
                "serial": "SER-LOCK-01",
                "is_synthetic": False,
                "device_origin": "physical",
                "transport": "USB ADB",
            }
        ]
        with tempfile.TemporaryDirectory(prefix="puma-dev-provider-lock-") as tmp_dir:
            with (
                mock.patch.dict(os.environ, {"PUMA_DEVICE_OWNERSHIP_DIR": tmp_dir}),
                mock.patch("workbench.devices", return_value=live_devices),
            ):
                import device_ownership

                lease = self.provider.acquire_reservation(["dev-1"], owner="canvas-ui")
                self.assertEqual(lease.owner, "canvas-ui")
                self.assertEqual(lease.device_ids, ("dev-1",))
                self.assertEqual(lease.serials, ("SER-LOCK-01",))
                self.assertTrue(lease.fences)

                with self.assertRaises(device_ownership.DeviceBusy):
                    self.provider.acquire_reservation(["dev-1"], owner="other-worker")

                self.provider.release_reservation(lease)
                # Releasing again must be idempotent.
                self.provider.release_reservation(lease)

                second_lease = self.provider.acquire_reservation(["dev-1"], owner="other-worker")
                self.assertNotEqual(second_lease.lease_id, lease.lease_id)
                self.provider.release_reservation(second_lease)

    def test_snapshot_is_deep_copied_and_isolated_from_live_mutation(self) -> None:
        live_apps = [
            {
                "package": "org.mozilla.firefox",
                "friendly_name": "Firefox",
                "version_name": "133.0",
                "details": {"channel": "release", "flags": ["a", "b"]},
            }
        ]
        live_device = {
            "id": "dev-snap-1",
            "serial": "RF8N123456",
            "alias": "Pixel Bench",
            "manufacturer": "Google",
            "model": "Pixel 8",
            "android": "14",
            "build_fingerprint": "google/shiba/shiba:14/UQ1A.240205.002/11224170:user/release-keys",
            "clock_offset_ms": 142,
            "timezone": "Europe/London",
            "clock_observed_utc": "2026-12-20T12:00:00.000+00:00",
            "packages": live_apps,
        }

        with (
            mock.patch("workbench.devices", return_value=[live_device]),
            mock.patch("farm_domain.get_device_workspace", return_value={"apps": live_apps}),
            mock.patch("workbench.now", return_value="2026-12-20T12:05:00.000+00:00"),
        ):
            snapshot = self.provider.capture_environment_snapshot("dev-snap-1")

        # Mutate the live device record and nested app structures after capture.
        live_device["alias"] = "MUTATED"
        live_device["clock_offset_ms"] = -9999
        live_device["timezone"] = "UTC"
        live_device["build_fingerprint"] = "mutated/fp"
        live_apps[0]["version_name"] = "999.0"
        live_apps[0]["details"]["channel"] = "nightly"
        live_apps[0]["details"]["flags"].append("mutated")
        live_apps.append({"package": "com.injected.app", "version_name": "1.0"})

        self.assertEqual(
            snapshot,
            {
                "device_id": "dev-snap-1",
                "serial": "RF8N123456",
                "alias": "Pixel Bench",
                "manufacturer": "Google",
                "model": "Pixel 8",
                "android_version": "14",
                "build_fingerprint": "google/shiba/shiba:14/UQ1A.240205.002/11224170:user/release-keys",
                "clock_offset_ms": 142,
                "timezone": "Europe/London",
                "clock_measured_at": "2026-12-20T12:00:00.000+00:00",
                "apps": [
                    {
                        "package": "org.mozilla.firefox",
                        "friendly_name": "Firefox",
                        "version_name": "133.0",
                        "details": {"channel": "release", "flags": ["a", "b"]},
                    }
                ],
                "captured_at": "2026-12-20T12:05:00.000+00:00",
            },
        )

    def test_capabilities_detect_virtual_vs_physical_environments(self) -> None:
        emu_device = {
            "id": "dev-emu",
            "serial": "emulator-5554",
            "state": "device",
            "transport": "Emulator",
            "device_origin": "physical",
            "origin_provenance": "adb_discovery",
            "is_synthetic": False,
        }
        qemu_device = {
            "id": "dev-qemu",
            "serial": "127.0.0.1:6520",
            "state": "device",
            "transport": "Wireless ADB",
            "device_origin": "physical",
            "origin_provenance": "adb_discovery",
            "is_synthetic": False,
        }
        physical_device = {
            "id": "dev-phys",
            "serial": "ZY22G12345",
            "state": "device",
            "transport": "USB ADB",
            "device_origin": "physical",
            "origin_provenance": "adb_discovery",
            "physical_identity_observed": True,
            "is_synthetic": False,
        }
        unknown_device = {
            "id": "dev-unk",
            "serial": "",
            "state": "unknown",
            "transport": "Manual registration",
            "device_origin": "unknown",
            "origin_provenance": "manual_registration",
            "is_synthetic": False,
        }

        def fake_adb(*args, timeout=15):
            del timeout
            target = args[1]
            cmd = args[3:]
            if cmd == ("getprop", "ro.kernel.qemu"):
                return "1" if target == "127.0.0.1:6520" else "0"
            if cmd == ("which", "screencap"):
                return "/system/bin/screencap" if target in {"emulator-5554", "ZY22G12345"} else ""
            return ""

        with (
            mock.patch("workbench.devices", return_value=[emu_device, qemu_device, physical_device, unknown_device]),
            mock.patch("workbench._adb", side_effect=fake_adb),
            mock.patch("workbench.appium_health", return_value={"reachable": True, "ready": False}),
            mock.patch("shutil.which", return_value="C:\\Android\\adb.exe"),
        ):
            emu_caps = self.provider.get_capabilities("dev-emu")
            qemu_caps = self.provider.get_capabilities("dev-qemu")
            phys_caps = self.provider.get_capabilities("dev-phys")
            unk_caps = self.provider.get_capabilities("dev-unk")

        self.assertEqual(emu_caps["environment_kind"], "virtual")
        self.assertTrue(emu_caps["adb_available"])
        self.assertTrue(emu_caps["screencap_available"])
        self.assertTrue(emu_caps["appium_reachable"])
        self.assertEqual(emu_caps["transport"], "Emulator")

        self.assertEqual(qemu_caps["environment_kind"], "virtual")
        self.assertFalse(qemu_caps["screencap_available"])

        self.assertEqual(phys_caps["environment_kind"], "physical")
        self.assertTrue(phys_caps["screencap_available"])
        self.assertEqual(phys_caps["transport"], "USB ADB")

        self.assertEqual(unk_caps["environment_kind"], "unknown")
        self.assertFalse(unk_caps["screencap_available"])


if __name__ == "__main__":
    unittest.main()
