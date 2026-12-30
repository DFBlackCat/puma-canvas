"""Cycle 6 unit and HTTP tests for Pod C6-01: Farm profile, probes, audit history, and live ops."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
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

_BOOT_TMP = tempfile.TemporaryDirectory(prefix="puma_c6_farm_test_")
os.environ.setdefault("PUMA_WORKBENCH_DATA", _BOOT_TMP.name)

import farm_domain  # noqa: E402
from puma_canvas import farm_routes  # noqa: E402
from puma_canvas import farm_service as fs  # noqa: E402
import server as srv  # noqa: E402
import workbench as wb  # noqa: E402

_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _FakeHandler:
    def __init__(self, *, preview: bool = False) -> None:
        self.server = mock.Mock(preview=preview)
        self.status: int | None = None
        self.payload: object | None = None
        self.body: bytes | None = None
        self.media: str | None = None

    def _json(self, payload: object, status: int = 200) -> None:
        self.payload = payload
        self.media = "application/json; charset=utf-8"
        self.status = status

    def _send(self, body: bytes, media: str, status: int = 200, **_kw) -> None:
        self.body = body
        self.media = media
        self.status = status


class FarmProfileAndAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def test_profile_persistence_secret_guard_mirroring_and_clear_overrides(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Wireless Lab Pixel",
            "environment_kind": "physical",
            "serial": "192.168.10.42:5555",
            "manufacturer": "Google",
            "model": "Pixel 8",
            "android_version": "14",
            "storage_free_mb": 2048,
            "availability": "ready",
        })

        # Secret keys strictly rejected while screen_lock_type + vault_reference are permitted.
        for bad_key in ("passcode", "pin", "password", "lock_pin", "account_password", "otp"):
            with self.assertRaises(ValueError):
                fs.update_device_profile(dev["id"], {bad_key: "123456"})
        with self.assertRaises(ValueError):
            fs.update_device_profile(dev["id"], {"nested": {"secret_token": "raw"}})

        # Invalid enums rejected.
        with self.assertRaises(ValueError):
            fs.update_device_profile(dev["id"], {"platform": "blackberry"})
        with self.assertRaises(ValueError):
            fs.update_device_profile(dev["id"], {"primary_account_type": "yahoo"})

        res = fs.update_device_profile(dev["id"], {
            "make": "Google UK",
            "model_variant": "G9BQD",
            "order_number": "ORD-2026-009",
            "ram_gb": 8,
            "storage_total_gb": 128.0,
            "storage_free_mb": 4096,
            "carrier": "EE",
            "carrier_2": "Vodafone",
            "phone_number": "+447700900111",
            "phone_number_2": "+447700900222",
            "imei": "351234567890123",
            "imei_2": "351234567890124",
            "hardware_serial": "R58M99999HW",
            "wifi_mac": "AA:BB:CC:DD:EE:01",
            "bt_mac": "AA:BB:CC:DD:EE:02",
            "architecture": "arm64-v8a",
            "bootloader_state": "green",
            "root_status": "unrooted",
            "platform": "android",
            "os_version": "15",
            "os_build": "AP3A.241105.008",
            "security_patch": "2026-11-05",
            "screen_lock_type": "PIN (vaulted)",
            "vault_reference": "vault://lab/pixel8-lock",
            "os_updated_at": "2026-11-06T09:00:00Z",
            "primary_account_type": "google",
            "primary_account_email": "lab.pixel8@example.test",
            "primary_account_display_name": "Lab Pixel Eight",
            "primary_account_added_at": "2026-10-01T12:00:00Z",
            "actor": "examiner-1",
        })

        updated_dev = res["device"]
        prof = res["profile"]
        self.assertEqual(updated_dev["serial"], "192.168.10.42:5555")
        self.assertEqual(prof["hardware_serial"], "R58M99999HW")
        self.assertEqual(updated_dev["manufacturer"], "Google UK")
        self.assertEqual(updated_dev["android_version"], "15")
        self.assertEqual(updated_dev["storage_free_mb"], 4096)
        self.assertEqual(prof["screen_lock_type"], "PIN (vaulted)")
        self.assertEqual(prof["vault_reference"], "vault://lab/pixel8-lock")
        self.assertEqual(prof["generation_number"], 1)
        self.assertEqual(prof["generation_label"], "Generation 1")
        self.assertEqual(prof["reset_count"], 0)
        self.assertIn("make", prof["manual_overrides"])
        self.assertIn("os_version", prof["manual_overrides"])
        self.assertIn("carrier", prof["manual_overrides"])

        changes_by_field = {c["field"]: c for c in res["changes"]}
        self.assertEqual(changes_by_field["os_version"]["version_from"], "14")
        self.assertEqual(changes_by_field["os_version"]["version_to"], "15")
        self.assertEqual(changes_by_field["make"]["old_value"], "Google")
        self.assertEqual(changes_by_field["make"]["new_value"], "Google UK")
        self.assertEqual(res["event"]["event_type"], "profile_updated")
        self.assertEqual(res["event"]["actor"], "examiner-1")

        # GET profile keeps wireless ADB endpoint distinct from hardware_serial.
        fetched = fs.get_device_profile(dev["id"])
        self.assertEqual(fetched["adb_endpoint"], "192.168.10.42:5555")
        self.assertEqual(fetched["profile"]["hardware_serial"], "R58M99999HW")

        # Clear override on carrier only; make/os_version stay protected.
        cleared = fs.update_device_profile(dev["id"], {"clear_overrides": ["carrier"]})
        self.assertEqual(cleared["cleared_overrides"], ["carrier"])
        self.assertNotIn("carrier", cleared["profile"]["manual_overrides"])
        self.assertIn("make", cleared["profile"]["manual_overrides"])

        # Refresh over ADB must update cleared carrier but NOT overridden make/os_version/storage_free_mb.
        fake_disc = [{
            "id": dev["id"],
            "serial": "192.168.10.42:5555",
            "state": "device",
            "transport": "Wi-Fi",
            "manufacturer": "Overwritten Co",
            "android": "99",
            "model": "Pixel 8",
        }]
        fake_hw = {
            "hardware_serial": "NEW-SERIAL-99",
            "carrier": "O2-UK",
            "carrier_2": "Three",
            "os_build": "NEW-BUILD",
            "storage_free_mb": 100,
        }
        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=fake_disc),
            mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 80, "charging": True}),
            mock.patch.object(fs, "_probe_hardware_profile", return_value=fake_hw),
            mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"),
            mock.patch.object(fs, "_probe_build_fingerprint", return_value="fp"),
            mock.patch.object(fs, "_probe_package_timestamps", return_value={}),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=False)

        after = fs.get_device(dev["id"])
        self.assertEqual(after["manufacturer"], "Google UK")
        self.assertEqual(after["android_version"], "15")
        self.assertEqual(after["storage_free_mb"], 4096)
        self.assertEqual(after["profile"]["hardware_serial"], "R58M99999HW")
        self.assertEqual(after["profile"]["os_build"], "AP3A.241105.008")
        self.assertEqual(after["profile"]["carrier"], "O2-UK")
        self.assertEqual(after["serial"], "192.168.10.42:5555")

    def test_adb_hardware_probes_and_single_shot_package_timestamps(self) -> None:
        # Parser checks: Hidden system packages and 1970-* sentinel values ignored.
        dump_text = (
            "Packages:\n"
            "  Package [com.whatsapp] (111):\n"
            "    firstInstallTime=2025-05-01 08:15:30\n"
            "    lastUpdateTime=2026-11-10 19:22:01\n"
            "  Package [com.android.chrome] (222):\n"
            "    firstInstallTime=1970-01-01 00:00:00\n"
            "    lastUpdateTime=2026-10-05 14:00:00\n"
            "Hidden system packages:\n"
            "  Package [com.whatsapp] (999):\n"
            "    firstInstallTime=2020-01-01 00:00:00\n"
            "    lastUpdateTime=2020-01-01 00:00:00\n"
            "  Package [com.hidden.only] (888):\n"
            "    firstInstallTime=2022-02-02 02:02:02\n"
            "    lastUpdateTime=2022-02-02 02:02:02\n"
        )
        parsed = fs._parse_dumpsys_package_timestamps(dump_text)
        self.assertEqual(parsed["com.whatsapp"]["first_install_at"], "2025-05-01 08:15:30")
        self.assertEqual(parsed["com.whatsapp"]["last_update_at"], "2026-11-10 19:22:01")
        self.assertNotIn("first_install_at", parsed["com.android.chrome"])
        self.assertEqual(parsed["com.android.chrome"]["last_update_at"], "2026-10-05 14:00:00")
        self.assertNotIn("com.hidden.only", parsed)

        self.assertEqual(fs._parse_meminfo_ram_gb("MemTotal:        8388608 kB\nMemFree:         1024 kB\n"), 8.0)
        df_stats = fs._parse_df_stats(
            "Filesystem 1K-blocks Used Available Use% Mounted on\n"
            "/dev/block/dm-0 134217728 33554432 100663296 25% /data\n"
        )
        self.assertEqual(df_stats["storage_total_gb"], 128.0)
        self.assertEqual(df_stats["storage_free_mb"], 98304)

        dev = fs.register_device({
            "id": "wifi-hw-1",
            "friendly_name": "Wi-Fi Probe Unit",
            "environment_kind": "physical",
            "serial": "10.0.0.25:5555",
            "availability": "ready",
            "packages": [
                {"package": "com.whatsapp", "name": "WhatsApp", "app_version": "2.25.1"},
            ],
        })
        # Save manual per-app metadata first; refresh must preserve it.
        meta_res = fs.update_package_metadata(dev["id"], {
            "package": "com.whatsapp",
            "manual_install_at": "2025-05-02T10:00:00Z",
            "account_username": "@lab_wa",
            "account_display_name": "Lab WhatsApp",
            "account_email": "wa.lab@example.test",
            "notes": "Seeded lab account",
        })
        self.assertEqual(meta_res["event"]["event_type"], "package_metadata_updated")
        self.assertEqual(len(meta_res["changes"]), 5)

        with self.assertRaises(LookupError):
            fs.update_package_metadata(dev["id"], {"package": "com.not.installed", "notes": "x"})
        with self.assertRaises(ValueError):
            fs.update_package_metadata(dev["id"], {"package": "com.whatsapp", "password": "nope"})

        dumpsys_calls = 0

        def fake_adb(*args, timeout=15):
            nonlocal dumpsys_calls
            if args[:4] == ("-s", "10.0.0.25:5555", "shell", "getprop"):
                props = {
                    "ro.serialno": "R58M-HW-ACTUAL",
                    "ro.product.cpu.abi": "arm64-v8a",
                    "ro.build.display.id": "UP1A.231005.007",
                    "ro.build.version.security_patch": "2026-10-01",
                    "ro.boot.verifiedbootstate": "green",
                    "gsm.sim.operator.alpha": "EE,Vodafone UK",
                    "ro.build.fingerprint": "google/panther:15",
                }
                return props.get(args[4], "")
            if args[:4] == ("-s", "10.0.0.25:5555", "shell", "cat"):
                return "MemTotal:       12582912 kB\n"
            if args[:4] == ("-s", "10.0.0.25:5555", "shell", "df"):
                return "Filesystem 1K-blocks Used Available Use% Mounted on\n/dev/dm-0 67108864 16777216 50331648 25% /data\n"
            if args[:4] == ("-s", "10.0.0.25:5555", "shell", "dumpsys"):
                if args[4] == "battery":
                    return "level: 91\nUSB powered: true\nstatus: 2\n"
                if args[4] == "package":
                    dumpsys_calls += 1
                    return dump_text
            if args[:4] == ("-s", "10.0.0.25:5555", "shell", "wm"):
                return "Physical size: 1080x2400"
            return ""

        fake_disc = [{
            "id": dev["id"],
            "serial": "10.0.0.25:5555",
            "state": "device",
            "transport": "Wi-Fi",
            "manufacturer": "Google",
            "model": "Pixel 8 Pro",
            "android": "15",
            "packages": [
                {"package": "com.whatsapp", "name": "WhatsApp", "app_version": "2.25.1"},
                {"package": "com.android.chrome", "name": "Chrome", "app_version": "131.0"},
            ],
        }]
        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=fake_disc),
            mock.patch.object(wb, "_adb", side_effect=fake_adb),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=True)

        self.assertEqual(dumpsys_calls, 1)
        refreshed = fs.get_device(dev["id"])
        # Wireless endpoint stays in serial while ro.serialno goes into profile.hardware_serial.
        self.assertEqual(refreshed["serial"], "10.0.0.25:5555")
        prof = refreshed["profile"]
        self.assertEqual(prof["hardware_serial"], "R58M-HW-ACTUAL")
        self.assertEqual(prof["architecture"], "arm64-v8a")
        self.assertEqual(prof["os_build"], "UP1A.231005.007")
        self.assertEqual(prof["security_patch"], "2026-10-01")
        self.assertEqual(prof["bootloader_state"], "green")
        self.assertEqual(prof["carrier"], "EE")
        self.assertEqual(prof["carrier_2"], "Vodafone UK")
        self.assertEqual(prof["ram_gb"], 12.0)
        self.assertEqual(prof["storage_total_gb"], 64.0)
        self.assertEqual(refreshed["storage_free_mb"], 49152)

        pkgs = {p["package"]: p for p in refreshed["packages"]}
        wa = pkgs["com.whatsapp"]
        self.assertEqual(wa["first_install_at"], "2025-05-01 08:15:30")
        self.assertEqual(wa["last_update_at"], "2026-11-10 19:22:01")
        self.assertEqual(wa["manual_install_at"], "2025-05-02T10:00:00Z")
        self.assertEqual(wa["account_username"], "@lab_wa")
        self.assertEqual(wa["account_display_name"], "Lab WhatsApp")
        self.assertEqual(wa["account_email"], "wa.lab@example.test")
        self.assertEqual(wa["notes"], "Seeded lab account")
        chrome = pkgs["com.android.chrome"]
        self.assertNotIn("first_install_at", chrome)
        self.assertEqual(chrome["last_update_at"], "2026-10-05 14:00:00")

        # Synthetic fixtures are never ADB-probed during refresh.
        synth_disc = [{
            "id": "synth-skip-1",
            "serial": "SYNTH-001",
            "state": "device",
            "transport": "Simulated fixture",
            "is_synthetic": True,
            "device_origin": "synthetic",
        }]
        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=synth_disc),
            mock.patch.object(wb, "_adb", side_effect=AssertionError("Must not probe synthetic fixture!")),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=False)

    def test_snapshot_deduplication_and_pre_reset_generation(self) -> None:
        base_disc = {
            "id": "dedup-1",
            "serial": "DEDUP-SERIAL",
            "state": "device",
            "transport": "USB",
            "manufacturer": "Google",
            "model": "Pixel 7",
            "android": "14",
            "battery": 90,
            "clock_offset_ms": 15,
            "packages": [{"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "130.0"}],
        }
        # First discovery creates snapshot #1.
        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=[dict(base_disc)]),
            mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 90, "charging": True}),
            mock.patch.object(fs, "_probe_hardware_profile", return_value={"storage_free_mb": 4096}),
            mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"),
            mock.patch.object(fs, "_probe_build_fingerprint", return_value="fp1"),
            mock.patch.object(fs, "_probe_package_timestamps", return_value={}),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=True)
        self.assertEqual(len(fs.list_snapshots("dedup-1")), 1)

        # Second refresh changes ONLY volatile fields -> deduplicated (still 1 snapshot!).
        volatile_disc = {**base_disc, "battery": 55, "clock_offset_ms": 4800}
        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=[volatile_disc]),
            mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 55, "charging": False}),
            mock.patch.object(fs, "_probe_hardware_profile", return_value={"storage_free_mb": 2048}),
            mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"),
            mock.patch.object(fs, "_probe_build_fingerprint", return_value="fp1"),
            mock.patch.object(fs, "_probe_package_timestamps", return_value={}),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=True)
        self.assertEqual(len(fs.list_snapshots("dedup-1")), 1)

        # capture_snapshot(force=False) deduplicates; force=True always inserts.
        dedup_snap = fs.capture_snapshot("dedup-1", reason="check", force=False)
        self.assertTrue(dedup_snap["deduplicated"])
        self.assertEqual(len(fs.list_snapshots("dedup-1")), 1)
        manual_snap = fs.capture_snapshot("dedup-1", reason="manual", force=True)
        self.assertFalse(manual_snap["deduplicated"])
        self.assertEqual(len(fs.list_snapshots("dedup-1")), 2)

        # Third refresh changes meaningful state (android version) -> creates snapshot #3.
        meaningful_disc = {**volatile_disc, "android": "15"}
        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=[meaningful_disc]),
            mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 55, "charging": False}),
            mock.patch.object(fs, "_probe_hardware_profile", return_value={"storage_free_mb": 2048}),
            mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"),
            mock.patch.object(fs, "_probe_build_fingerprint", return_value="fp1"),
            mock.patch.object(fs, "_probe_package_timestamps", return_value={}),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=True)
        self.assertEqual(len(fs.list_snapshots("dedup-1")), 3)

        # Prepare profile, account row, and app account metadata before software reset.
        fs.update_device_profile("dedup-1", {
            "carrier": "EE",
            "phone_number": "+447700900333",
            "primary_account_type": "google",
            "primary_account_email": "before@example.test",
            "primary_account_display_name": "Before Reset",
        })
        fs.update_package_metadata("dedup-1", {
            "package": "org.mozilla.firefox",
            "account_username": "fx_user",
            "account_display_name": "FX User",
            "account_email": "fx@example.test",
            "notes": "Keep note",
        })
        fs.upsert_account_alias("dedup-1", {
            "app_id": "firefox",
            "app_name": "Firefox",
            "account_alias": "Main FX",
            "username": "fx_user",
            "display_name": "FX User",
            "email": "fx@example.test",
            "status": "ready",
        })

        # Reset generation with clear_accounts=False retains account rows and fields.
        r1 = fs.reset_device_generation("dedup-1", clear_accounts=False, reason="cycle review", actor="tester")
        self.assertTrue(r1["software_only"])
        self.assertEqual(r1["generation_number"], 2)
        self.assertEqual(r1["generation_label"], "Generation 2")
        self.assertEqual(r1["reset_count"], 1)
        self.assertEqual(r1["cleared_account_rows"], 0)
        self.assertEqual(r1["snapshot"]["reason"], "pre_reset_generation")
        self.assertTrue(r1["snapshot"]["snapshot"]["software_only"])
        self.assertEqual(len(r1["snapshot"]["snapshot"]["accounts"]), 1)
        self.assertIn("config", r1["snapshot"]["snapshot"])
        self.assertIn("profile", r1["snapshot"]["snapshot"])
        self.assertIn("packages", r1["snapshot"]["snapshot"])
        self.assertEqual(len(fs.list_account_aliases("dedup-1")), 1)
        self.assertEqual(r1["event"]["details"]["snapshot_id"], r1["snapshot_id"])
        self.assertEqual(r1["event"]["details"]["snapshot_sha256"], r1["snapshot_sha256"])

        # Reset generation with clear_accounts=True captures pre-reset snapshot THEN clears account state.
        r2 = fs.reset_device_generation("dedup-1", clear_accounts=True, reason="fresh lab", notes="software only")
        self.assertEqual(r2["generation_number"], 3)
        self.assertEqual(r2["generation_label"], "Generation 3")
        self.assertEqual(r2["reset_count"], 2)
        self.assertEqual(r2["cleared_account_rows"], 1)
        self.assertEqual(len(r2["snapshot"]["snapshot"]["accounts"]), 1)
        self.assertEqual(r2["snapshot"]["snapshot"]["profile"]["primary_account_email"], "before@example.test")
        self.assertEqual(fs.list_account_aliases("dedup-1"), [])
        dev_after = fs.get_device("dedup-1")
        self.assertEqual(dev_after["profile"]["carrier"], "")
        self.assertEqual(dev_after["profile"]["phone_number"], "")
        self.assertEqual(dev_after["profile"]["primary_account_email"], "")
        fx_pkg = dev_after["packages"][0]
        self.assertNotIn("account_username", fx_pkg)
        self.assertNotIn("account_email", fx_pkg)
        self.assertEqual(fx_pkg["notes"], "Keep note")

    def test_legacy_account_aliases_migration_and_archive_status_diff(self) -> None:
        # Simulate a legacy pre-Cycle-6 farm_account_aliases table lacking archived status & extra columns.
        with tempfile.TemporaryDirectory() as tmp:
            orig_data = wb.DATA
            wb.DATA = Path(tmp)
            try:
                wb.setup()
                db_path = wb.DATA / "workbench.sqlite3"
                conn = sqlite3.connect(db_path)
                conn.execute("DROP TABLE IF EXISTS farm_account_aliases")
                conn.execute(
                    """CREATE TABLE farm_account_aliases (
                        id TEXT PRIMARY KEY,
                        device_id TEXT NOT NULL,
                        app_id TEXT NOT NULL,
                        account_alias TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'unprepared'
                            CHECK (status IN ('unprepared', 'pending', 'ready', 'needs_attention')),
                        notes TEXT NOT NULL DEFAULT '',
                        updated_at TEXT NOT NULL,
                        UNIQUE(device_id, app_id, account_alias)
                    )"""
                )
                conn.execute(
                    """INSERT INTO farm_account_aliases
                       (id, device_id, app_id, account_alias, status, notes, updated_at)
                       VALUES ('facct-legacy', 'dev-leg', 'signal', 'Legacy Alias', 'ready', 'Old note', '2026-01-01T00:00:00Z')"""
                )
                conn.commit()
                conn.close()

                # Run ensure_schema twice (idempotency check).
                fs.ensure_schema()
                fs.ensure_schema()

                fs.register_device({"id": "dev-leg", "friendly_name": "Legacy Phone", "environment_kind": "physical"})
                rows = fs.list_account_aliases("dev-leg")
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["id"], "facct-legacy")
                self.assertEqual(rows[0]["app_name"], "")

                updated, created = fs.upsert_account_alias("dev-leg", {
                    "app_id": "signal",
                    "app_name": "Signal",
                    "account_alias": "Legacy Alias",
                    "username": "@legacy",
                    "display_name": "Legacy User",
                    "email": "legacy@example.test",
                    "added_at": "2026-01-01",
                    "status": "archived",
                })
                self.assertFalse(created)
                self.assertEqual(updated["status"], "archived")
                self.assertEqual(updated["app_name"], "Signal")
                self.assertEqual(updated["notes"], "Old note")

                evts = fs.list_device_events("dev-leg", event_type="account_updated")
                self.assertTrue(evts)
                diff_fields = {c["field"]: c for c in evts[0]["details"]["changes"]}
                self.assertEqual(diff_fields["status"]["old_value"], "ready")
                self.assertEqual(diff_fields["status"]["new_value"], "archived")
                self.assertEqual(diff_fields["app_name"]["new_value"], "Signal")

                with self.assertRaises(ValueError):
                    fs.upsert_account_alias("dev-leg", {"app_id": "signal", "account_alias": "X", "password": "secret"})
            finally:
                wb.DATA = orig_data

    def test_directional_version_drift_and_pii_free_upstream_issue(self) -> None:
        self.assertEqual(fs._compare_versions("2.25.1", "2.25.1"), "match")
        self.assertEqual(fs._compare_versions("15", "15.0"), "match")
        self.assertEqual(fs._compare_versions("124.0.9", "131.0"), "older")
        self.assertEqual(fs._compare_versions("131.0.10", "131.0.2"), "newer")
        self.assertEqual(fs._compare_versions("dev-build", "1.0.0"), "unknown")

        dev = fs.register_device({
            "friendly_name": "Sensitive Case Name",
            "environment_kind": "physical",
            "serial": "SER-PRIVATE-999",
            "manufacturer": "Google",
            "model": "Pixel 8",
            "android_version": "15",
            "locale": "en-GB",
            "packages": [
                {"package": "com.older.app", "name": "OlderApp", "app_version": "1.2.0"},
                {"package": "com.newer.app", "name": "NewerApp", "app_version": "2.10.0"},
            ],
        })
        fs.update_device_profile(dev["id"], {
            "imei": "359999000011111",
            "imei_2": "359999000022222",
            "phone_number": "+447700900888",
            "phone_number_2": "+447700900777",
            "primary_account_email": "alice.private@example.com",
            "primary_account_display_name": "Alice Private",
            "vault_reference": "vault://secret/ref-42",
            "hardware_serial": "HW-SECRET-77",
            "os_build": "AP3A.241105.008",
            "security_patch": "2026-11-05",
            "architecture": "arm64-v8a",
        })
        fake_catalog = [
            {"id": "older_app", "name": "OlderApp", "package": "com.older.app", "pins": ["1.5.0"], "action_count": 2},
            {"id": "newer_app", "name": "NewerApp", "package": "com.newer.app", "pins": ["2.9.0"], "action_count": 2},
        ]
        with mock.patch.object(wb, "catalog", return_value=fake_catalog):
            matrix = fs.list_compatibility_matrix(dev["id"])
        by_app = {r["app_id"]: r for r in matrix["apps"]}

        older = by_app["older_app"]
        self.assertEqual(older["version_drift_direction"], "older")
        self.assertEqual(older["version_drift_message"], "Older version — consider updating. PUMA supports 1.5.0.")

        newer = by_app["newer_app"]
        self.assertEqual(newer["version_drift_direction"], "newer")
        self.assertEqual(newer["version_drift_message"], "Newer than PUMA supports (2.9.0). App updates may break actions.")

        # Ensure zero PII appears in upstream issue title or body.
        for item in (older, newer):
            combined = f"{item['upstream_issue_title']}\n{item['upstream_issue_body']}"
            self.assertIn("AP3A.241105.008", combined)
            for forbidden in (
                "359999000011111",
                "359999000022222",
                "+447700900888",
                "+447700900777",
                "alice.private@example.com",
                "Alice Private",
                "vault://secret/ref-42",
                "SER-PRIVATE-999",
                "HW-SECRET-77",
                "Sensitive Case Name",
            ):
                self.assertNotIn(forbidden, combined)

    def test_screenshots_hosts_and_timezones_services(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Screen Phone",
            "environment_kind": "virtual",
            "serial": "emulator-5572",
            "availability": "ready",
        })

        # Preview mode returns graceful unavailable JSON.
        prev = fs.capture_device_screenshot(dev["id"], preview_mode=True)
        self.assertFalse(prev["available"])
        self.assertEqual(prev["reason"], "preview_mode")

        # Offline device returns graceful JSON.
        off_dev = fs.register_device({"friendly_name": "Offline Phone", "availability": "offline", "serial": "OFF-1"})
        off_res = fs.capture_device_screenshot(off_dev["id"])
        self.assertFalse(off_res["available"])
        self.assertEqual(off_res["reason"], "offline")

        # Non-PNG stdout is rejected gracefully.
        bad_proc = subprocess.CompletedProcess(["adb"], 0, stdout=b"error: device offline", stderr=b"")
        with mock.patch.object(fs.shutil, "which", return_value="adb"), mock.patch.object(fs.subprocess, "run", return_value=bad_proc):
            bad_res = fs.capture_device_screenshot(dev["id"])
        self.assertFalse(bad_res["available"])
        self.assertEqual(bad_res["reason"], "invalid_png")

        # Valid PNG saved to disk with SHA-256 and audit event.
        ok_proc = subprocess.CompletedProcess(["adb"], 0, stdout=_MINIMAL_PNG, stderr=b"")
        with mock.patch.object(fs.shutil, "which", return_value="adb"), mock.patch.object(fs.subprocess, "run", return_value=ok_proc):
            saved = fs.capture_device_screenshot(dev["id"], save=True)
        self.assertTrue(saved["available"])
        self.assertTrue(saved["saved"])
        expected_sha = hashlib.sha256(_MINIMAL_PNG).hexdigest()
        self.assertEqual(saved["sha256"], expected_sha)
        shots = fs.list_device_screenshots(dev["id"])
        self.assertEqual(len(shots), 1)
        meta, raw_bytes = fs.get_screenshot_file(saved["screenshot_id"])
        self.assertEqual(raw_bytes, _MINIMAL_PNG)
        self.assertEqual(meta["sha256"], expected_sha)
        self.assertIn("screenshot_captured", {e["event_type"] for e in fs.list_device_events(dev["id"])})

        # Path traversal attempt in DB row is blocked by relative_to containment check.
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO farm_screenshots (id, device_id, file_path, sha256, byte_size, content_type, captured_at)
                   VALUES ('fshot-evil', ?, '../../escape.png', '0', 0, 'image/png', '2026-12-20T00:00:00Z')""",
                (dev["id"],),
            )
        with self.assertRaises(PermissionError):
            fs.get_screenshot_file("fshot-evil")

        # Hosts auto-seeded with local host.
        hosts = fs.list_hosts()
        local_host = next(h for h in hosts if h["id"] == "local")
        self.assertEqual(local_host["platform"], "windows")
        self.assertEqual(local_host["status"], "online")
        self.assertEqual(local_host["capabilities"], ["android_adb", "appium", "avd"])

        # Add planned remote host; reject bad URL scheme and secret keys.
        with self.assertRaises(ValueError):
            fs.upsert_host({"name": "Bad Scheme", "endpoint_url": "javascript:alert(1)", "status": "planned"})
        with self.assertRaises(ValueError):
            fs.upsert_host({"name": "Bad Secret", "endpoint_url": "https://node.lab", "api_key": "raw"})
        new_host, created = fs.upsert_host({
            "id": "mac-ios-1",
            "name": "Mac Mini Node",
            "platform": "macos",
            "endpoint_url": "https://mac-node.local:8443",
            "status": "planned",
            "capabilities": ["ios_wda", "appium"],
        })
        self.assertTrue(created)
        self.assertEqual(new_host["status"], "planned")

        # Timezones API returns offline IANA list (and falls back gracefully on import error).
        tz_payload = fs.list_farm_timezones()
        self.assertGreater(tz_payload["count"], 0)
        self.assertIn("Europe/London", {t["id"] for t in tz_payload["timezones"]})


class FarmC6HttpApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()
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
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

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
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw
                return resp.status, ctype, parsed
        except HTTPError as err:
            raw = err.read()
            ctype = err.headers.get("Content-Type", "")
            parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw
            return err.code, ctype, parsed

    def test_c6_http_routes_end_to_end(self) -> None:
        st, _, reg = self._request("POST", "/api/farm/devices/register", {
            "friendly_name": "HTTP C6 Phone",
            "environment_kind": "virtual",
            "serial": "emulator-5580",
            "availability": "ready",
            "packages": [{"package": "org.mozilla.firefox", "name": "Firefox", "app_version": "130.0"}],
        })
        self.assertEqual(st, 201)
        did = reg["id"]

        # Profile GET/POST + secret rejection.
        st, _, prof_post = self._request("POST", f"/api/farm/devices/{did}/profile", {
            "make": "Google",
            "os_version": "15",
            "screen_lock_type": "PIN (vaulted)",
            "vault_reference": "vault://c6/lock",
        })
        self.assertEqual(st, 200)
        self.assertEqual(prof_post["profile"]["os_version"], "15")
        st, _, prof_bad = self._request("POST", f"/api/farm/devices/{did}/profile", {"passcode": "9999"})
        self.assertEqual(st, 400)
        st, _, prof_get = self._request("GET", f"/api/farm/devices/{did}/profile")
        self.assertEqual(st, 200)
        self.assertEqual(prof_get["profile"]["vault_reference"], "vault://c6/lock")

        # Package metadata POST (200 + 404).
        st, _, pkg_ok = self._request("POST", f"/api/farm/devices/{did}/packages/metadata", {
            "package": "org.mozilla.firefox",
            "account_username": "http_fx",
        })
        self.assertEqual(st, 200)
        self.assertEqual(pkg_ok["package"]["account_username"], "http_fx")
        st, _, _ = self._request("POST", f"/api/farm/devices/{did}/packages/metadata", {"package": "no.such.pkg"})
        self.assertEqual(st, 404)

        # Reset generation POST.
        st, _, reset_res = self._request("POST", f"/api/farm/devices/{did}/reset-generation", {
            "clear_accounts": True,
            "reason": "http reset test",
        })
        self.assertEqual(st, 200)
        self.assertEqual(reset_res["generation_number"], 2)
        self.assertTrue(reset_res["software_only"])

        # Screenshot binary + save + meta + listing + fetch by id.
        ok_proc = subprocess.CompletedProcess(["adb"], 0, stdout=_MINIMAL_PNG, stderr=b"")
        with mock.patch.object(fs.shutil, "which", return_value="adb"), mock.patch.object(fs.subprocess, "run", return_value=ok_proc):
            st, ctype, raw_png = self._request("GET", f"/api/farm/devices/{did}/screenshot?save=1")
            self.assertEqual(st, 200)
            self.assertIn("image/png", ctype)
            self.assertEqual(raw_png, _MINIMAL_PNG)
            st, ctype, meta = self._request("GET", f"/api/farm/devices/{did}/screenshot?meta=1")
            self.assertEqual(st, 200)
            self.assertIn("json", ctype)
            self.assertTrue(meta["available"])

        st, _, shot_list = self._request("GET", f"/api/farm/devices/{did}/screenshots")
        self.assertEqual(st, 200)
        self.assertEqual(shot_list["count"], 1)
        shot_id = shot_list["screenshots"][0]["id"]
        st, ctype, fetched_png = self._request("GET", f"/api/farm/screenshots/{shot_id}")
        self.assertEqual(st, 200)
        self.assertIn("image/png", ctype)
        self.assertEqual(fetched_png, _MINIMAL_PNG)

        # Hosts GET/POST (reject non-loopback plaintext HTTP with migration guidance).
        st, _, hosts_get = self._request("GET", "/api/farm/hosts")
        self.assertEqual(st, 200)
        self.assertTrue(any(h["id"] == "local" for h in hosts_get["hosts"]))
        st, _, host_rejected = self._request("POST", "/api/farm/hosts", {
            "name": "Insecure Linux Worker",
            "platform": "linux",
            "endpoint_url": "http://10.0.0.50:4723",
            "status": "offline",
            "capabilities": ["android_adb"],
        })
        self.assertEqual(st, 400)
        self.assertIn("https://", host_rejected.get("error", "").lower())
        st, _, host_post = self._request("POST", "/api/farm/hosts", {
            "name": "Linux Worker",
            "platform": "linux",
            "endpoint_url": "https://linux-worker.lab.invalid:8443",
            "status": "offline",
            "capabilities": ["android_adb"],
        })
        self.assertEqual(st, 201)
        self.assertEqual(host_post["host"]["status"], "offline")

        # Timezones GET.
        st, _, tz_get = self._request("GET", "/api/farm/timezones")
        self.assertEqual(st, 200)
        self.assertGreater(tz_get["count"], 0)


if __name__ == "__main__":
    unittest.main()
