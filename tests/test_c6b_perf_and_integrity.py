"""Tests for Pod C6B-01: Farm ADB performance, device environment, and Journal run/step linkage."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import journal_store
import workbench as wb
from puma_canvas import farm_service as fs


def _make_isolated_data(testcase: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory()
    testcase.addCleanup(tmp.cleanup)
    orig_data = wb.DATA
    orig_preview = wb.PREVIEW_ONLY
    wb.DATA = Path(tmp.name).resolve()
    wb.PREVIEW_ONLY = False
    wb.setup()
    fs.ensure_schema()

    def _restore() -> None:
        wb.DATA = orig_data
        wb.PREVIEW_ONLY = orig_preview

    testcase.addCleanup(_restore)
    return wb.DATA


def _sample_fast_bundle(
    *,
    serialno: str = "ZY22MOTO32",
    model: str = "moto g32",
    manufacturer: str = "motorola",
    android: str = "13",
    sdk: str = "33",
    battery_level: int = 84,
    epoch_s: int | None = None,
) -> str:
    ts_s = int(time.time()) if epoch_s is None else int(epoch_s)
    return "\n".join([
        "__PUMA_SEC_PROPS__",
        f"[ro.serialno]: [{serialno}]",
        f"[ro.product.model]: [{model}]",
        f"[ro.product.manufacturer]: [{manufacturer}]",
        "[ro.product.cpu.abi]: [arm64-v8a]",
        "[ro.build.display.id]: [T2SNS33.73-22-3]",
        "[ro.build.id]: [T2SNS33.73-22-3]",
        f"[ro.build.version.release]: [{android}]",
        f"[ro.build.version.sdk]: [{sdk}]",
        "[ro.build.version.security_patch]: [2025-10-01]",
        "[ro.build.fingerprint]: [motorola/devon_g/devon:13/T2SNS33.73-22-3:user/release-keys]",
        "[ro.boot.verifiedbootstate]: [green]",
        "[gsm.sim.operator.alpha]: [EE,O2-UK]",
        "[persist.sys.locale]: [en-GB]",
        "[persist.sys.timezone]: [Europe/London]",
        "__PUMA_SEC_MEM__",
        "MemTotal:        6291456 kB",
        "MemFree:         2097152 kB",
        "__PUMA_SEC_DF__",
        "Filesystem 1K-blocks Used Available Use% Mounted on",
        "/dev/block/dm-0 134217728 33554432 100663296 25% /data",
        "__PUMA_SEC_WM__",
        "Physical size: 1080x2400",
        "__PUMA_SEC_BATT__",
        f"  level: {battery_level}",
        "  USB powered: false",
        "  AC powered: true",
        "  status: 2",
        "__PUMA_SEC_DATE__",
        str(ts_s),
        "__PUMA_END__",
    ])


def _sample_package_batch() -> str:
    return "\n".join([
        "__PUMA_PKG_INST__",
        "package:com.whatsapp versionCode:250101",
        "package:com.android.chrome versionCode:677800",
        "package:org.mozilla.firefox versionCode:2016000",
        "__PUMA_PKG_3P__",
        "package:com.whatsapp",
        "package:org.mozilla.firefox",
        "__PUMA_PKG_DUMP__",
        "Packages:",
        "  Package [com.whatsapp] (111):",
        "    versionName=2.25.1",
        "    versionCode=250101 minSdk=21 targetSdk=34",
        "    firstInstallTime=2025-05-01 08:15:30",
        "    lastUpdateTime=2026-11-10 19:22:01",
        "  Package [com.android.chrome] (222):",
        "    versionName=131.0.6778.39",
        "    versionCode=677800 minSdk=26 targetSdk=34",
        "    firstInstallTime=1970-01-01 00:00:00",
        "    lastUpdateTime=2026-10-05 14:00:00",
        "  Package [org.mozilla.firefox] (333):",
        "    versionName=160.0.1",
        "    versionCode=2016000 minSdk=21 targetSdk=34",
        "    firstInstallTime=2025-06-02 09:00:00",
        "    lastUpdateTime=2026-11-12 10:30:00",
        "Hidden system packages:",
        "  Package [com.whatsapp] (999):",
        "    versionName=1.0.0",
        "    versionCode=1 minSdk=21 targetSdk=34",
        "    firstInstallTime=2020-01-01 00:00:00",
        "    lastUpdateTime=2020-01-01 00:00:00",
        "  Package [com.hidden.only] (888):",
        "    versionName=0.1",
        "    versionCode=1 minSdk=21 targetSdk=34",
        "    firstInstallTime=2022-02-02 02:02:02",
        "    lastUpdateTime=2022-02-02 02:02:02",
        "__PUMA_PKG_END__",
    ])


class TestC6BPerfAndIntegrity(unittest.TestCase):
    def setUp(self) -> None:
        self.data_dir = _make_isolated_data(self)

    def test_workbench_single_pass_package_timestamps_and_ignores_hidden_and_1970(self) -> None:
        installed = (
            "package:com.whatsapp versionCode:250101\n"
            "package:com.android.chrome versionCode:677800\n"
        )
        downloaded = "package:com.whatsapp\n"
        dump = _sample_package_batch().split("__PUMA_PKG_DUMP__\n", 1)[1].split("\n__PUMA_PKG_END__", 1)[0]
        pkgs = {p["package"]: p for p in wb._package_inventory(installed, downloaded, dump, {})}

        wa = pkgs["com.whatsapp"]
        self.assertEqual(wa["first_install_at"], "2025-05-01 08:15:30")
        self.assertEqual(wa["last_update_at"], "2026-11-10 19:22:01")
        self.assertEqual(wa["installed_at"], "2025-05-01 08:15:30")
        self.assertEqual(wa["updated_at"], "2026-11-10 19:22:01")
        self.assertEqual(wa["kind"], "Downloaded")

        chrome = pkgs["com.android.chrome"]
        self.assertNotIn("first_install_at", chrome)
        self.assertNotIn("installed_at", chrome)
        self.assertEqual(chrome["last_update_at"], "2026-10-05 14:00:00")
        self.assertEqual(chrome["updated_at"], "2026-10-05 14:00:00")
        self.assertEqual(chrome["kind"], "System")
        self.assertNotIn("com.hidden.only", pkgs)

    def test_fast_bundle_uses_single_adb_call_and_populates_all_fields(self) -> None:
        calls: list[tuple[str, ...]] = []

        def fake_adb(*args: str, timeout: int = 15) -> str:
            calls.append(args)
            if args == ("-s", "192.168.1.137:41783", "shell", wb.FAST_BUNDLE_SHELL_CMD):
                return _sample_fast_bundle()
            raise AssertionError(f"Unexpected ADB call: {args}")

        with mock.patch.object(wb, "_adb", side_effect=fake_adb):
            bundle = fs._probe_device_fast_bundle("192.168.1.137:41783")

        self.assertIsNotNone(bundle)
        self.assertEqual(len(calls), 1)
        self.assertEqual(bundle["battery"]["battery_pct"], 84)
        self.assertTrue(bundle["battery"]["charging"])
        self.assertEqual(bundle["resolution"], "1080x2400")
        self.assertEqual(bundle["storage_free_mb"], 98304)
        self.assertEqual(bundle["storage_total_gb"], 128.0)
        self.assertEqual(bundle["hardware_profile"]["ram_gb"], 6.0)
        self.assertEqual(bundle["hardware_profile"]["hardware_serial"], "ZY22MOTO32")
        self.assertEqual(bundle["hardware_profile"]["architecture"], "arm64-v8a")
        self.assertEqual(bundle["hardware_profile"]["security_patch"], "2025-10-01")
        self.assertEqual(bundle["hardware_profile"]["carrier"], "EE")
        self.assertEqual(bundle["hardware_profile"]["carrier_2"], "O2-UK")
        self.assertEqual(bundle["hardware_profile"]["bootloader_state"], "green")
        self.assertTrue(bundle["build_fingerprint"].startswith("motorola/devon_g/"))
        self.assertEqual(bundle["clock"]["timezone"], "Europe/London")
        self.assertIsNotNone(bundle["clock"]["clock_offset_ms"])

    def test_discover_and_refresh_eliminate_duplicate_dumpsys_and_batch_adb_calls(self) -> None:
        calls: list[tuple[str, ...]] = []
        dumpsys_pkg_calls = 0

        def fake_adb(*args: str, timeout: int = 15) -> str:
            nonlocal dumpsys_pkg_calls
            calls.append(args)
            if args == ("devices", "-l"):
                return "List of devices attached\n192.168.1.137:41783 device product:devon model:moto_g32\n"
            if args == ("-s", "192.168.1.137:41783", "shell", wb.FAST_BUNDLE_SHELL_CMD):
                return _sample_fast_bundle()
            if args == ("-s", "192.168.1.137:41783", "shell", wb._PKG_BATCH_SHELL_CMD):
                dumpsys_pkg_calls += 1
                return _sample_package_batch()
            if "dumpsys" in args and "package" in args:
                dumpsys_pkg_calls += 1
                raise AssertionError(f"Duplicate/unbatched dumpsys package call: {args}")
            raise AssertionError(f"Unexpected ADB call: {args}")

        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "_adb", side_effect=fake_adb),
        ):
            discovered = wb.discover_devices()
            self.assertEqual(len(discovered), 1)
            self.assertEqual(discovered[0]["serial"], "192.168.1.137:41783")
            # Exactly 3 ADB calls: devices -l, fast bundle, batched package dump
            self.assertEqual(len(calls), 3)
            self.assertEqual(dumpsys_pkg_calls, 1)

            wa_raw = next(p for p in discovered[0]["packages"] if p["package"] == "com.whatsapp")
            self.assertEqual(wa_raw["first_install_at"], "2025-05-01 08:15:30")
            self.assertEqual(wa_raw["last_update_at"], "2026-11-10 19:22:01")

            # Now run farm refresh with the discovered list: ZERO extra ADB calls and ZERO second dumpsys!
            with mock.patch.object(wb, "discover_devices", return_value=discovered):
                res = fs.refresh_inventory(probe_adb=True, create_snapshots=True)

        self.assertEqual(dumpsys_pkg_calls, 1)
        self.assertEqual(len(calls), 3)
        self.assertEqual(res["refreshed_count"], 1)
        dev = fs.get_device(discovered[0]["id"])
        self.assertEqual(dev["environment_kind"], "physical")
        self.assertEqual(dev["battery_pct"], 84)
        self.assertTrue(dev["charging"])
        self.assertEqual(dev["resolution"], "1080x2400")
        self.assertEqual(dev["storage_free_mb"], 98304)
        self.assertEqual(dev["profile"]["hardware_serial"], "ZY22MOTO32")
        self.assertEqual(dev["profile"]["ram_gb"], 6.0)
        self.assertEqual(dev["profile"]["storage_total_gb"], 128.0)
        self.assertEqual(dev["profile"]["carrier"], "EE")
        self.assertEqual(dev["profile"]["carrier_2"], "O2-UK")
        wa = next(p for p in dev["packages"] if p["package"] == "com.whatsapp")
        self.assertEqual(wa["first_install_at"], "2025-05-01 08:15:30")
        self.assertEqual(wa["last_update_at"], "2026-11-10 19:22:01")

    def test_refresh_inventory_skips_second_dumpsys_when_timestamps_present(self) -> None:
        fake_disc = [{
            "id": "moto-wifi-1",
            "serial": "192.168.1.137:41783",
            "state": "device",
            "transport": "Wireless ADB",
            "device_origin": "physical",
            "origin_provenance": "adb_discovery",
            "manufacturer": "motorola",
            "model": "moto g32",
            "android": "13",
            "packages": [{
                "package": "com.whatsapp",
                "name": "WhatsApp",
                "app_version": "2.25.1",
                "first_install_at": "2025-05-01 08:15:30",
                "last_update_at": "2026-11-10 19:22:01",
            }],
        }]
        adb_calls: list[tuple[str, ...]] = []

        def fake_adb(*args: str, timeout: int = 15) -> str:
            adb_calls.append(args)
            if args == ("-s", "192.168.1.137:41783", "shell", wb.FAST_BUNDLE_SHELL_CMD):
                return _sample_fast_bundle()
            raise AssertionError(f"Must not run duplicate dumpsys package or serial probes: {args}")

        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", return_value=fake_disc),
            mock.patch.object(wb, "_adb", side_effect=fake_adb),
        ):
            fs.refresh_inventory(probe_adb=True, create_snapshots=False)

        self.assertEqual(len(adb_calls), 1)
        dev = fs.get_device("moto-wifi-1")
        self.assertEqual(dev["battery_pct"], 84)
        self.assertEqual(dev["profile"]["hardware_serial"], "ZY22MOTO32")

    def test_concurrent_refresh_inventory_coalesces_inflight_calls(self) -> None:
        gate = threading.Event()
        entered = threading.Event()
        discover_calls = 0
        lock = threading.Lock()

        def slow_discover() -> list[dict]:
            nonlocal discover_calls
            with lock:
                discover_calls += 1
            entered.set()
            gate.wait(timeout=5.0)
            return [{
                "id": "coalesce-dev",
                "serial": "192.168.1.137:41783",
                "state": "device",
                "transport": "Wireless ADB",
                "device_origin": "physical",
                "origin_provenance": "adb_discovery",
                "model": "moto g32",
                "fast_bundle_at": fs._iso_utc(),
                "packages": [{
                    "package": "com.whatsapp",
                    "name": "WhatsApp",
                    "first_install_at": "2025-05-01 08:15:30",
                }],
            }]

        results: list[dict] = []
        errors: list[Exception] = []

        def worker() -> None:
            try:
                results.append(fs.refresh_inventory(probe_adb=True, create_snapshots=False))
            except Exception as err:
                errors.append(err)

        with (
            mock.patch.object(fs.shutil, "which", return_value="adb"),
            mock.patch.object(wb, "discover_devices", side_effect=slow_discover),
        ):
            t1 = threading.Thread(target=worker)
            t1.start()
            self.assertTrue(entered.wait(timeout=2.0))
            t2 = threading.Thread(target=worker)
            t3 = threading.Thread(target=worker)
            t2.start()
            t3.start()
            time.sleep(0.08)
            gate.set()
            t1.join(timeout=5.0)
            t2.join(timeout=5.0)
            t3.join(timeout=5.0)

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 3)
        self.assertEqual(discover_calls, 1)

    def test_journal_resolves_physical_moto_device_environment_and_run_step_linkage(self) -> None:
        dev_id = wb.fingerprint("ZY22MOTO32")
        scn_body = {
            "nodes": [
                {"id": "n-start", "kind": "start", "label": "Start"},
                {"id": "n-open-chrome", "kind": "action", "label": "Open Chrome URL", "app_id": "chrome", "action_id": "open_url"},
                {"id": "n-send-msg", "kind": "action", "label": "Send WhatsApp Message", "app_id": "whatsapp", "action_id": "send_message"},
            ]
        }
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (
                    dev_id,
                    "192.168.1.137:41783",
                    "Moto G32 Lab",
                    wb.now(),
                    json.dumps({
                        "model": "moto g32",
                        "manufacturer": "motorola",
                        "android": "13",
                        "transport": "Wireless ADB",
                        "device_origin": "physical",
                        "origin_provenance": "adb_discovery",
                        "is_synthetic": False,
                    }),
                ),
            )
            db.execute(
                "INSERT INTO scenarios(id, name, revision, seed, body, updated_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("scn-moto-1", "Moto Smoke", 1, 1, json.dumps(scn_body), wb.now(), wb.now()),
            )
            db.execute(
                "INSERT INTO scenario_runs(id, scenario_id, scenario_revision, state, started_at, ended_at, summary) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("srun-moto-1", "scn-moto-1", 1, "completed", "2026-12-20T10:00:00.000Z", "2026-12-20T10:01:00.000Z", "ok"),
            )

        # Verify infer_device_environment handles Wireless ADB & USB ADB directly.
        self.assertEqual(
            journal_store.infer_device_environment(
                serial="192.168.1.137:41783",
                transport="Wireless ADB",
                device_origin="physical",
                origin_provenance="adb_discovery",
            ),
            "physical",
        )
        self.assertEqual(
            journal_store.infer_device_environment(serial="ZY22MOTO32", transport="USB ADB"),
            "physical",
        )
        # Safety: emulator-* always stays virtual regardless of transport or explicit hint.
        self.assertEqual(
            journal_store.infer_device_environment(serial="emulator-5554", transport="Wireless ADB", explicit="physical"),
            "virtual",
        )

        # Record automated entry with stale/missing device_environment in snapshot.
        entry = journal_store.record_automated_action(
            scenario_run_id="srun-moto-1",
            node_id="n-send-msg",
            device_id=dev_id,
            app_name="WhatsApp",
            action_id="send_message",
            action_label="Send WhatsApp Message",
            state="passed",
        )
        self.assertEqual(entry["device_snapshot"]["device_environment"], "physical")

        # Simulate a legacy row whose stored device_snapshot/provenance_dimensions said "unknown".
        legacy = journal_store.record_automated_action(
            scenario_run_id="srun-moto-1",
            node_id="n-open-chrome",
            device_id=dev_id,
            device_snapshot={"device_id": dev_id, "alias": "Moto G32 Lab", "model": "moto g32", "device_environment": "unknown"},
            provenance_dimensions={"device_environment": "unknown"},
            app_name="Chrome",
            action_id="open_url",
            action_label="Open Chrome URL",
            state="passed",
        )

        listed = journal_store.list_entries(scenario_run_id="srun-moto-1", limit=20)["entries"]
        by_id = {e["id"]: e for e in listed}
        for eid, expected_step_idx in ((legacy["id"], 1), (entry["id"], 2)):
            item = by_id[eid]
            self.assertEqual(item["provenance_dimensions"]["device_environment"], "physical")
            self.assertEqual(item["device_environment"], "physical")
            self.assertEqual(item["run_id"], "srun-moto-1")
            self.assertEqual(item["scenario_id"], "scn-moto-1")
            self.assertEqual(item["scenario_name"], "Moto Smoke")
            self.assertEqual(item["step_id"], item["node_id"])
            self.assertEqual(item["step_index"], expected_step_idx)
            self.assertEqual(item["stage_index"], expected_step_idx - 1)

        insp = journal_store.get_entry_inspector_metadata(legacy["id"])
        self.assertEqual(insp["provenance_dimensions"]["device_environment"], "physical")
        self.assertEqual(insp["entry"]["device_environment"], "physical")
        self.assertEqual(insp["entry"]["run_id"], "srun-moto-1")
        self.assertEqual(insp["entry"]["scenario_id"], "scn-moto-1")
        self.assertEqual(insp["entry"]["step_id"], "n-open-chrome")
        self.assertEqual(insp["entry"]["step_index"], 1)

        queried = journal_store.query_entries({"where_clause": "", "limit": 20, "record_history": False})["entries"]
        q_legacy = next(e for e in queried if e["id"] == legacy["id"])
        self.assertEqual(q_legacy["provenance_dimensions"]["device_environment"], "physical")
        self.assertEqual(q_legacy["step_id"], "n-open-chrome")
        self.assertEqual(q_legacy["step_index"], 1)

    def test_multi_entry_confirm_reset_and_manual_add_roundtrip_without_409(self) -> None:
        dev_id = wb.fingerprint("ZY22MOTO32")
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (
                    dev_id,
                    "192.168.1.137:41783",
                    "Moto G32",
                    wb.now(),
                    json.dumps({"model": "moto g32", "transport": "Wireless ADB", "device_origin": "physical", "origin_provenance": "adb_discovery"}),
                ),
            )

        e1 = journal_store.record_automated_action(
            scenario_run_id="srun-rev-1",
            node_id="n1",
            device_id=dev_id,
            app_name="WhatsApp",
            action_id="send_message",
            action_label="Send message",
            state="passed",
        )
        e2 = journal_store.record_automated_action(
            scenario_run_id="srun-rev-1",
            node_id="n2",
            device_id=dev_id,
            app_name="Chrome",
            action_id="open_url",
            action_label="Open URL",
            state="passed",
        )

        # v1 -> v2 (confirm) -> v3 (reset to unreviewed) on both entries with expected_revision
        r1_v2 = journal_store.set_practitioner_outcome(e1["id"], {"outcome": "confirmed", "expected_revision": 1})
        self.assertEqual(r1_v2["revision_n"], 2)
        self.assertEqual(r1_v2["latest_revision_n"], 2)
        self.assertEqual(r1_v2["practitioner_outcome"], "confirmed")
        self.assertEqual(r1_v2["provenance_dimensions"]["device_environment"], "physical")

        r1_v3 = journal_store.set_practitioner_outcome(e1["id"], {"outcome": "unreviewed", "expected_revision": r1_v2["latest_revision_n"]})
        self.assertEqual(r1_v3["revision_n"], 3)
        self.assertEqual(r1_v3["latest_revision_n"], 3)
        self.assertEqual(r1_v3["practitioner_outcome"], "unreviewed")

        r2_v2 = journal_store.set_practitioner_outcome(e2["id"], {"outcome": "partial", "expected_revision": 1})
        r2_v3 = journal_store.set_practitioner_outcome(e2["id"], {"outcome": "unreviewed", "expected_revision": r2_v2["latest_revision_n"]})
        self.assertEqual(r2_v3["revision_n"], 3)

        # Stale revision MUST still raise ConflictError (409).
        with self.assertRaises(journal_store.ConflictError):
            journal_store.set_practitioner_outcome(e1["id"], {"outcome": "failed", "expected_revision": 2})

        # Add manual entry immediately after revisions -> succeeds with physical device_environment.
        manual = journal_store.add_manual_entry({
            "device_id": dev_id,
            "app_name": "WhatsApp",
            "activity": "Verified incoming chat visually",
            "note": "Message rendered cleanly on Moto screen.",
        })
        self.assertEqual(manual["entry_kind"], "manual_activity")
        self.assertEqual(manual["device_snapshot"]["device_environment"], "physical")

        listed = journal_store.list_entries(limit=20)["entries"]
        self.assertEqual(len(listed), 3)
        by_id = {x["id"]: x for x in listed}
        self.assertEqual(by_id[e1["id"]]["latest_revision_n"], 3)
        self.assertEqual(by_id[e1["id"]]["effective_practitioner_outcome"], "unreviewed")
        self.assertEqual(by_id[e2["id"]]["latest_revision_n"], 3)
        self.assertEqual(by_id[manual["id"]]["provenance_dimensions"]["device_environment"], "physical")


if __name__ == "__main__":
    unittest.main()
