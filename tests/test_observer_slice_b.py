"""Tests for Operation OBSERVER Slice B: collector, comparison, hooks, and runner fixes."""

from __future__ import annotations

from contextlib import ExitStack
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_runner
import migrations
import scenario_engine
import workbench as wb
from puma_canvas import observer_collector as oc
from puma_canvas import version_policy as vp
from puma_canvas.engine import result_recording

try:
    from puma_canvas import observer_store as _observer_store
except ImportError:
    _observer_store = None

SYNTH_ANDROID_SERIAL = "ZY22SYNTH001"
SYNTH_IOS_UDID = "00008110-0011223344556699"
SYNTH_IOS_OTHER_UDID = "00008110-9988776655443322"
SYNTH_IOS_COREDEVICE = "11111111-2222-3333-4444-555555555555"
PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _android_props_payload(
    *,
    release: str = "13",
    display_id: str = "TQ3A.230805.001",
    fingerprint: str = "motorola/devon/devon:13/TQ3A.230805.001/12345:user/release-keys",
    sys_fingerprint: str = "",
    security_patch: str = "2023-08-05",
    sdk: str = "33",
) -> str:
    return "\n".join([
        "__OBS_REL__",
        release,
        "__OBS_DISP__",
        display_id,
        "__OBS_FP__",
        fingerprint,
        "__OBS_SYS_FP__",
        sys_fingerprint,
        "__OBS_PATCH__",
        security_patch,
        "__OBS_SDK__",
        sdk,
        "__OBS_END__",
    ]) + "\n"


def _isolated_wb(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-observer-b-")
    old_data = wb.DATA
    old_preview = wb.PREVIEW_ONLY
    wb.DATA = Path(tmp.name).resolve()
    wb.PREVIEW_ONLY = False
    wb.setup()

    def _cleanup() -> None:
        wb.DATA = old_data
        wb.PREVIEW_ONLY = old_preview
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(
    device_id: str,
    serial: str,
    *,
    platform: str = "android",
    epoch_id: str = "ep-1",
    alias: str = "Bench Phone",
) -> dict:
    details = {
        "platform": platform,
        "device_origin": "physical",
        "origin_provenance": "adb_discovery" if platform == "android" else "ios_discovery",
        "is_synthetic": False,
        "form_factor": "physical",
        "active_epoch_id": epoch_id,
        "os_version": "13" if platform == "android" else "26.6.1",
        "state": "device",
        "packages": [],
    }
    with wb.transaction() as db:
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, serial, alias, "2026-12-31T10:00:00.000Z", json.dumps(details)),
        )
    return {"id": device_id, "serial": serial, "alias": alias, **details}


def _seed_scenario_run(srun_id: str, scenario_id: str = "scn-obs-1") -> None:
    with wb.transaction() as db:
        db.execute(
            """INSERT OR REPLACE INTO scenario_runs
               (id, scenario_id, scenario_revision, state, started_at, ended_at,
                summary, validation_json, log_text, fitness_json, run_ids_json)
               VALUES (?, ?, 1, 'running', ?, '', '', '{}', '', '{}', '[]')""",
            (srun_id, scenario_id, "2026-12-31T10:00:00.000Z"),
        )


class TestPureParsersAndCollectors(unittest.TestCase):
    def test_is_valid_package_name(self) -> None:
        self.assertTrue(oc.is_valid_package_name("com.android.chrome"))
        self.assertTrue(oc.is_valid_package_name("org.mozilla.firefox"))
        self.assertTrue(oc.is_valid_package_name("a_b.c_d1"))
        for bad in (
            "",
            "a",
            "1com.example",
            "com.example;rm -rf /",
            "com.example pkg",
            "com..example",
            ".com.example",
            "com.example.",
            "../etc/passwd",
        ):
            self.assertFalse(oc.is_valid_package_name(bad), msg=bad)

    def test_parse_dumpsys_strips_hidden_disabled_dexopt_and_1970(self) -> None:
        text = (
            "Packages:\r\n"
            "  Package [com.android.chrome] (1234):\r\n"
            "    versionCode=677813533 minSdk=26 targetSdk=34\r\n"
            "    versionName=131.0.6778.135\r\n"
            "    firstInstallTime=1970-01-01 00:00:00\r\n"
            "    lastUpdateTime=2026-12-20 14:22:11\r\n"
            "Hidden system packages:\r\n"
            "  Package [com.android.chrome] (9999):\r\n"
            "    versionCode=500000000 minSdk=24 targetSdk=31\r\n"
            "    versionName=99.0.0.0\r\n"
            "Disabled system packages:\r\n"
            "  Package [com.android.chrome] (8888):\r\n"
            "    versionCode=400000000\r\n"
            "    versionName=88.0.0.0\r\n"
            "Dexopt state:\r\n"
            "  versionName=77.0.0.0\r\n"
            "  versionCode=300000000\r\n"
        )
        parsed = oc.parse_dumpsys_package_version(text)
        self.assertEqual(
            parsed,
            {
                "found": True,
                "version_name": "131.0.6778.135",
                "version_code": "677813533",
                "first_install_time": "",
                "last_update_time": "2026-12-20 14:22:11",
            },
        )

    def test_parse_dumpsys_ignores_only_hidden_or_missing_sections(self) -> None:
        only_hidden = (
            "Hidden system packages:\n"
            "  versionCode=100\n"
            "  versionName=1.0.0\n"
        )
        self.assertEqual(
            oc.parse_dumpsys_package_version(only_hidden),
            {
                "found": False,
                "version_name": "",
                "version_code": "",
                "first_install_time": "",
                "last_update_time": "",
            },
        )
        missing = "Unable to find package: com.example.missing\n"
        self.assertFalse(oc.parse_dumpsys_package_version(missing)["found"])

    def test_collect_android_checkpoint_targeted_distinct_props_and_packages(self) -> None:
        commands: list[list[str]] = []

        def fake_adb(args: list[str]) -> tuple[int, str, str]:
            commands.append(list(args))
            if args == ["-s", SYNTH_ANDROID_SERIAL, "get-state"]:
                return 0, "device\n", ""
            if len(args) >= 4 and args[2] == "shell" and "__OBS_REL__" in args[3]:
                return 0, _android_props_payload(
                    fingerprint="",
                    sys_fingerprint="moto/sys:13/TQ3A.230805.001/999:user/release-keys",
                ), ""
            if args == ["-s", SYNTH_ANDROID_SERIAL, "shell", "dumpsys", "package", "com.android.chrome"]:
                return 0, (
                    "Package [com.android.chrome]\n"
                    "  versionCode=677813533 minSdk=26\n"
                    "  versionName=131.0.6778.135\n"
                    "  firstInstallTime=2025-01-01 00:00:00\n"
                    "  lastUpdateTime=1970-01-01 00:00:00\n"
                    "Hidden system packages:\n"
                    "  versionCode=111\n"
                    "  versionName=100.0.0\n"
                ), ""
            if args == ["-s", SYNTH_ANDROID_SERIAL, "shell", "dumpsys", "package", "com.example.absent"]:
                return 0, "Unable to find package: com.example.absent\n", ""
            raise AssertionError(f"Unexpected ADB command: {args}")

        readings = oc.collect_android_checkpoint(
            SYNTH_ANDROID_SERIAL,
            ["com.android.chrome", "com.example.absent", "bad;cmd"],
            adb_runner=fake_adb,
            now_iso="2026-12-31T12:00:00+00:00",
        )
        # Never runs dumpsys package packages, adb reconnect, or invalid package command.
        joined = [" ".join(c) for c in commands]
        self.assertFalse(any("dumpsys package packages" in c for c in joined))
        self.assertFalse(any("reconnect" in c for c in joined))
        self.assertFalse(any("bad;cmd" in c for c in joined))
        self.assertEqual(len(commands), 4)

        by_key = {(r["target_identifier"], r["field"]): r for r in readings}
        self.assertEqual(by_key[("android_os", "os_version")]["value"], "13")
        self.assertEqual(by_key[("android_os", "os_build")]["value"], "TQ3A.230805.001")
        self.assertEqual(
            by_key[("android_os", "build_fingerprint")]["value"],
            "moto/sys:13/TQ3A.230805.001/999:user/release-keys",
        )
        self.assertEqual(
            by_key[("android_os", "build_fingerprint")]["detail_code"],
            "fallback_system_build_fingerprint",
        )
        self.assertNotEqual(
            by_key[("android_os", "build_fingerprint")]["value"],
            by_key[("android_os", "os_build")]["value"],
        )
        self.assertEqual(by_key[("android_os", "security_patch")]["value"], "2023-08-05")
        self.assertEqual(by_key[("android_os", "api_level")]["value"], "33")
        self.assertEqual(by_key[("android_os", "os_version")]["collection_method"], "adb_getprop_targeted")

        chrome_ver = by_key[("com.android.chrome", "app_version")]
        self.assertEqual(chrome_ver["status"], "observed")
        self.assertEqual(chrome_ver["value"], "131.0.6778.135")
        self.assertEqual(chrome_ver["collection_method"], "adb_dumpsys_package_targeted")
        self.assertEqual(by_key[("com.android.chrome", "app_build")]["value"], "677813533")
        self.assertEqual(chrome_ver["last_update_time"], "")

        absent_ver = by_key[("com.example.absent", "app_version")]
        self.assertEqual(absent_ver["status"], "unavailable")
        self.assertEqual(absent_ver["detail_code"], "not_installed")

        bad_ver = by_key[("bad;cmd", "app_version")]
        self.assertEqual(bad_ver["status"], "failed")
        self.assertEqual(bad_ver["detail_code"], "invalid_package_name")

    def test_collect_android_never_conflates_empty_fingerprint_with_display_id(self) -> None:
        def fake_adb(args: list[str]) -> tuple[int, str, str]:
            if args[-1] == "get-state":
                return 0, "device", ""
            return 0, _android_props_payload(display_id="UP1A.231005.007", fingerprint="", sys_fingerprint=""), ""

        readings = oc.collect_android_checkpoint(SYNTH_ANDROID_SERIAL, [], adb_runner=fake_adb)
        by_field = {r["field"]: r for r in readings}
        self.assertEqual(by_field["os_build"]["status"], "observed")
        self.assertEqual(by_field["os_build"]["value"], "UP1A.231005.007")
        self.assertEqual(by_field["build_fingerprint"]["status"], "unavailable")
        self.assertEqual(by_field["build_fingerprint"]["value"], "")

    def test_collect_android_maps_unauthorized_offline_timeout_and_scrubs_serial(self) -> None:
        def unauth(_args: list[str]) -> tuple[int, str, str]:
            return 1, "", f"error: device '{SYNTH_ANDROID_SERIAL}' unauthorized"

        r_unauth = oc.collect_android_checkpoint(SYNTH_ANDROID_SERIAL, ["com.android.chrome"], adb_runner=unauth)
        self.assertTrue(all(r["status"] == "permission_denied" for r in r_unauth))
        self.assertFalse(any(SYNTH_ANDROID_SERIAL in r["error_summary"] for r in r_unauth))

        def offline(_args: list[str]) -> tuple[int, str, str]:
            return 1, "", "error: device offline"

        r_off = oc.collect_android_checkpoint(SYNTH_ANDROID_SERIAL, ["com.android.chrome"], adb_runner=offline)
        self.assertTrue(all(r["status"] == "unavailable" and r["detail_code"] == "device_offline" for r in r_off))

        def timeout(_args: list[str]) -> tuple[int, str, str]:
            raise subprocess.TimeoutExpired(["adb"], 10)

        r_to = oc.collect_android_checkpoint(SYNTH_ANDROID_SERIAL, ["com.android.chrome"], adb_runner=timeout)
        self.assertTrue(all(r["status"] == "failed" and r["detail_code"] == "adb_timeout" for r in r_to))

    def test_collect_ios_checkpoint_non_darwin_devicectl_xctrace_pairing_and_name_safety(self) -> None:
        dev = {"id": "ios-1", "alias": "DFU Phone", "serial": SYNTH_IOS_UDID, "platform": "ios"}
        apps = [
            {"app_id": "ios_safari", "package": "com.apple.mobilesafari"},
            {"app_id": "ios_whatsapp", "package": "net.whatsapp.WhatsApp"},
        ]

        # Non-Darwin host never calls ios_discover_fn.
        called = False

        def fail_if_called() -> dict:
            nonlocal called
            called = True
            raise AssertionError("Should not discover iOS on non-Darwin")

        r_win = oc.collect_ios_checkpoint(dev, apps, host_os="win32", ios_discover_fn=fail_if_called)
        self.assertFalse(called)
        self.assertTrue(all(r["status"] == "unsupported" and r["detail_code"] == "ios_host_not_macos" for r in r_win))

        # devicectl online path.
        r_dc = oc.collect_ios_checkpoint(
            dev,
            apps,
            host_os="darwin",
            ios_discover_fn=lambda: {
                "status": "ok",
                "source": "devicectl",
                "devices": [{
                    "udid": SYNTH_IOS_UDID,
                    "coredevice_id": SYNTH_IOS_COREDEVICE,
                    "name": "DFU Phone",
                    "os_version": "26.6.1",
                    "os_build": "23G123",
                    "state": "device",
                    "pairing_state": "paired",
                    "source": "devicectl",
                }],
                "offline_devices": [],
            },
        )
        by_dc = {(r["target_identifier"], r["field"]): r for r in r_dc}
        self.assertEqual(by_dc[("ios_os", "os_version")]["status"], "observed")
        self.assertEqual(by_dc[("ios_os", "os_version")]["value"], "26.6.1")
        self.assertEqual(by_dc[("ios_os", "os_build")]["status"], "observed")
        self.assertEqual(by_dc[("ios_os", "os_build")]["value"], "23G123")
        self.assertEqual(by_dc[("ios_safari", "app_version")]["status"], "observed")
        self.assertTrue(by_dc[("ios_safari", "app_version")]["is_os_derived"])
        self.assertEqual(
            by_dc[("ios_safari", "app_version")]["collection_method"],
            "ios_devicectl_os_derived_bundled_app",
        )
        self.assertEqual(by_dc[("ios_whatsapp", "app_version")]["status"], "unsupported")
        self.assertEqual(
            by_dc[("ios_whatsapp", "app_version")]["detail_code"],
            "third_party_ios_requires_session",
        )
        self.assertFalse(by_dc[("ios_whatsapp", "app_version")]["is_os_derived"])

        # xctrace fallback omits os_build explicitly.
        r_xt = oc.collect_ios_checkpoint(
            dev,
            apps,
            host_os="darwin",
            ios_discover_fn=lambda: {
                "status": "ok",
                "source": "xctrace",
                "devices": [{
                    "udid": SYNTH_IOS_UDID,
                    "name": "DFU Phone",
                    "os_version": "26.6.1",
                    "os_build": "",
                    "state": "device",
                    "source": "xctrace",
                }],
                "offline_devices": [],
            },
        )
        by_xt = {(r["target_identifier"], r["field"]): r for r in r_xt}
        self.assertEqual(by_xt[("ios_os", "os_version")]["status"], "observed")
        self.assertEqual(by_xt[("ios_os", "os_build")]["status"], "unavailable")
        self.assertEqual(by_xt[("ios_os", "os_build")]["detail_code"], "xctrace_omits_os_build")
        self.assertEqual(
            by_xt[("ios_safari", "app_version")]["collection_method"],
            "ios_xctrace_os_derived_bundled_app",
        )

        # Unpaired -> permission_denied.
        r_pair = oc.collect_ios_checkpoint(
            dev,
            apps,
            host_os="darwin",
            ios_discover_fn=lambda: {
                "status": "ok",
                "source": "devicectl",
                "devices": [],
                "offline_devices": [{
                    "udid": SYNTH_IOS_UDID,
                    "name": "DFU Phone",
                    "state": "offline",
                    "pairingState": "unpaired",
                    "source": "devicectl",
                }],
            },
        )
        by_pair = {(r["target_identifier"], r["field"]): r for r in r_pair}
        self.assertEqual(by_pair[("ios_os", "os_version")]["status"], "permission_denied")
        self.assertEqual(by_pair[("ios_safari", "app_version")]["status"], "permission_denied")
        self.assertEqual(by_pair[("ios_whatsapp", "app_version")]["status"], "unsupported")

        # Display-name collision with different UDID MUST NOT match.
        r_name = oc.collect_ios_checkpoint(
            dev,
            apps,
            host_os="darwin",
            ios_discover_fn=lambda: {
                "status": "ok",
                "source": "devicectl",
                "devices": [{
                    "udid": SYNTH_IOS_OTHER_UDID,
                    "name": "DFU Phone",
                    "os_version": "26.9.9",
                    "os_build": "23Z999",
                    "state": "device",
                    "source": "devicectl",
                }],
                "offline_devices": [],
            },
        )
        by_name = {(r["target_identifier"], r["field"]): r for r in r_name}
        self.assertEqual(by_name[("ios_os", "os_version")]["status"], "unavailable")
        self.assertEqual(by_name[("ios_os", "os_version")]["detail_code"], "device_absent")


class TestRunnerAndResultRecordingFixes(unittest.TestCase):
    def test_ios_platform_version_capability_fallback_tagged_unverified(self) -> None:
        class _Remote:
            capabilities = {"appium:platformVersion": "26.6.1"}

        class _Driver:
            driver = _Remote()

        class _App:
            driver = _Driver()

        obs = action_runner._read_ios_observed_versions(_App(), {"package": "com.apple.mobilesafari"})
        self.assertEqual(obs["device_os_version"], "26.6.1")
        self.assertEqual(obs["device_os_version_source"], "appium_capability_unverified")

    def test_action_runner_execute_and_preflight_record_observed_app_build(self) -> None:
        _isolated_wb(self)
        out_root = wb.DATA / "exec_build"
        out_root.mkdir(parents=True)
        cfg = {
            "id": "google_chrome",
            "name": "Google Chrome",
            "package": "com.android.chrome",
            "platform": "android",
            "version": "131.0.6778.135",
            "revision": 1,
            "commit": PINNED_COMMIT,
            "steps": [],
            "policies": {"require_app_version": True},
        }
        rc_rej = action_runner._write_preflight_rejection(
            cfg, out_root, "wrong version", "130.0.0.0", observed_build="670000111",
        )
        self.assertEqual(rc_rej, 2)
        rej_meta = json.loads(next(out_root.rglob("results.json")).read_text(encoding="utf-8"))["metadata"]
        self.assertEqual(rej_meta["observed_app_build"], "670000111")

        out_exec = wb.DATA / "exec_build_ok"
        out_exec.mkdir(parents=True)

        class _DummyApp:
            def __init__(self, *args, **kwargs) -> None:
                self.app_popups = []
                self.states = []

        rc = action_runner._execute(
            cfg, _DummyApp, {}, SYNTH_ANDROID_SERIAL, out_exec,
            "131.0.6778.135", "13", observed_build="677813533",
        )
        self.assertIsInstance(rc, int)
        rep_path = next(out_exec.rglob("results.json"))
        rep_meta = json.loads(rep_path.read_text(encoding="utf-8"))["metadata"]
        self.assertEqual(rep_meta["observed_app_build"], "677813533")

    def test_result_recording_passes_observed_app_build_to_version_policy(self) -> None:
        _isolated_wb(self)
        with wb.transaction() as db:
            vp.ensure_schema(db)
        out_dir = wb.DATA / "rec_build"
        run_dir = out_dir / "WB-build001"
        run_dir.mkdir(parents=True)
        (run_dir / "results.json").write_text(
            json.dumps({
                "metadata": {
                    "run_id": "WB-build001",
                    "platform": "android",
                    "app_id": "google_chrome",
                    "app_package": "com.android.chrome",
                    "android_release": "13",
                    "observed_app_version": "131.0.6778.135",
                    "observed_app_build": "677813533",
                    "observed_app_version_source": "adb_dumpsys_package",
                    "observed_at_utc": "2026-12-31T12:00:00.000Z",
                    "supported_version": "131.0.6778.135",
                    "commit": PINNED_COMMIT,
                },
                "scenarios": {
                    "step-01-visit_url": {
                        "action": "visit_url",
                        "status": "PASS",
                        "observation_code": "ok",
                    }
                },
            }),
            encoding="utf-8",
        )
        cfg = {
            "id": "google_chrome",
            "name": "Google Chrome",
            "package": "com.android.chrome",
            "platform": "android",
            "version": "131.0.6778.135",
            "commit": PINNED_COMMIT,
            "device_id": "dev-a1",
            "steps": [{"action": "visit_url"}],
        }
        node = {"id": "n1", "app_id": "google_chrome", "device_id": "dev-a1"}
        dev = _seed_device("dev-a1", SYNTH_ANDROID_SERIAL, platform="android", epoch_id="ep-1")
        diag = result_recording._extract_step_diagnostics(run_dir / "results.json", cfg, {}, "", 25)
        self.assertEqual(diag["observed_app_build"], "677813533")
        result_recording._result_for_execution(
            out_dir, node, cfg, dev, SYNTH_ANDROID_SERIAL, {}, 0, "", 25, cancelled=False,
        )
        with wb.transaction() as db:
            obs = vp.get_latest_observations(db, "dev-a1", "google_chrome", "com.android.chrome")
        self.assertTrue(obs)
        self.assertEqual(obs[0]["observed_build"], "677813533")
        self.assertEqual(obs[0]["observed_version"], "131.0.6778.135")


@unittest.skipIf(_observer_store is None, "puma_canvas.observer_store not yet present (Worker A)")
class TestObserverAcceptanceCases(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_wb(self)
        with wb.transaction() as db:
            _observer_store.ensure_schema(db)

    def _rec(self, db: sqlite3.Connection, **overrides) -> dict:
        base = {
            "checkpoint_group_id": "ckg-1",
            "checkpoint_kind": "before_run",
            "device_id": "dev-1",
            "device_epoch_id": "ep-1",
            "hardware_serial_sha256": _sha256(SYNTH_ANDROID_SERIAL),
            "endpoint_sha256": _sha256(SYNTH_ANDROID_SERIAL),
            "platform": "android",
            "target_kind": "app",
            "target_identifier": "com.android.chrome",
            "field": "app_version",
            "value": "131.0.0.1",
            "status": "observed",
            "collection_method": "adb_dumpsys_package_targeted",
            "observed_at_utc": "2026-12-31T10:00:00.000Z",
            "observed_tz_offset": "+00:00",
        }
        base.update(overrides)
        return _observer_store.record_checkpoint(db, **base)

    def test_collect_checkpoint_validation_hashing_idempotency_and_safe_wrapper(self) -> None:
        dev = {"id": "dev-em", "serial": "emulator-5554", "platform": "android", "active_epoch_id": "ep-em"}
        with self.assertRaises(PermissionError):
            oc.collect_checkpoint(dev, [], checkpoint_kind="opt_in_reconnect")
        with self.assertRaises(ValueError):
            oc.collect_checkpoint(dev, [], checkpoint_kind="bogus_kind")

        def fake_adb(args: list[str]) -> tuple[int, str, str]:
            if args[-1] == "get-state":
                return 0, "device", ""
            if "__OBS_REL__" in args[-1]:
                return 0, _android_props_payload(), ""
            return 0, "versionCode=10\nversionName=1.2.3\n", ""

        res1 = oc.collect_checkpoint(
            dev,
            ["com.android.chrome"],
            checkpoint_kind="explicit_refresh",
            checkpoint_group_id="grp-idem",
            source_key_prefix="sk-idem",
            adb_runner=fake_adb,
            now_iso="2026-12-31T10:00:00+02:00",
        )
        res2 = oc.collect_checkpoint(
            dev,
            ["com.android.chrome"],
            checkpoint_kind="explicit_refresh",
            checkpoint_group_id="grp-idem",
            source_key_prefix="sk-idem",
            adb_runner=fake_adb,
            now_iso="2026-12-31T10:00:00+02:00",
        )
        self.assertEqual(res1["reading_count"], res2["reading_count"])
        with wb.transaction() as db:
            rows = _observer_store.list_checkpoints(db, device_id="dev-em")
        self.assertEqual(len(rows), res1["reading_count"])
        self.assertTrue(all(r["hardware_serial_sha256"] == "" for r in rows))
        self.assertTrue(all(r["endpoint_sha256"] == _sha256("emulator-5554") for r in rows))
        self.assertFalse(any("emulator-5554" in json.dumps(r) for r in rows))

        # Safe wrapper never raises.
        def boom(_args: list[str]) -> tuple[int, str, str]:
            raise RuntimeError("boom")

        safe = oc.collect_checkpoint_safe(
            dev, ["com.android.chrome"], checkpoint_kind="opt_in_reconnect", adb_runner=boom,
        )
        self.assertEqual(safe["reading_count"], 0)
        self.assertEqual(safe["error_type"], "PermissionError")

    def test_case_06_version_a_failed_check_version_b(self) -> None:
        with wb.transaction() as db:
            self._rec(db, checkpoint_group_id="g1", value="1.0.0", observed_at_utc="2026-12-31T10:00:00.000Z", source_key="c6-1")
            self._rec(
                db, checkpoint_group_id="g2", checkpoint_kind="explicit_refresh", value="",
                status="failed", detail_code="adb_timeout", error_summary="timeout",
                observed_at_utc="2026-12-31T10:05:00.000Z", source_key="c6-2",
            )
            self._rec(
                db, checkpoint_group_id="g3", checkpoint_kind="after_run", value="2.0.0",
                observed_at_utc="2026-12-31T10:10:00.000Z", source_key="c6-3",
            )
            analysis = oc.analyse_device_checkpoints(db, "dev-1")
        self.assertEqual(len(analysis["differences"]), 1)
        diff = analysis["differences"][0]
        self.assertEqual(diff["before_value"], "1.0.0")
        self.assertEqual(diff["after_value"], "2.0.0")
        self.assertEqual(diff["interval_start_utc"], "2026-12-31T10:00:00.000+00:00")
        self.assertEqual(diff["interval_end_utc"], "2026-12-31T10:10:00.000+00:00")
        self.assertEqual(diff["causal_claim"], "none_observed_difference_only")
        self.assertIs(diff["removal_inferred"], False)
        self.assertEqual(len(diff["intermediate_failures"]), 1)
        self.assertEqual(diff["intermediate_failures"][0]["detail_code"], "adb_timeout")
        self.assertEqual(len(analysis["coverage_warnings"]), 1)
        self.assertEqual(analysis["coverage_warnings"][0]["detail_code"], "adb_timeout")
        self.assertEqual(len(analysis["gaps"]), 1)
        self.assertIs(analysis["gaps"][0]["stability_proven"], False)

    def test_case_07_same_version_across_disconnection_retains_gap(self) -> None:
        with wb.transaction() as db:
            self._rec(db, checkpoint_group_id="g1", value="1.0.0", observed_at_utc="2026-12-31T10:00:00.000Z", source_key="c7-1")
            self._rec(
                db, checkpoint_group_id="g2", checkpoint_kind="explicit_refresh",
                target_kind="os", target_identifier="android_os", field="os_version",
                collection_method="adb_getprop_targeted", value="", status="unavailable",
                detail_code="device_offline", observed_at_utc="2026-12-31T10:04:00.000Z", source_key="c7-2",
            )
            self._rec(
                db, checkpoint_group_id="g3", checkpoint_kind="opt_in_reconnect", value="1.0.0",
                observed_at_utc="2026-12-31T10:10:00.000Z", source_key="c7-3",
            )
            analysis = oc.analyse_device_checkpoints(db, "dev-1")
        self.assertEqual(analysis["differences"], [])
        self.assertIs(analysis["stability_proven"], False)
        self.assertEqual(analysis["observation_basis"], "discrete_point_readings_only")
        self.assertTrue(analysis["gaps"])
        self.assertTrue(all(g["stability_proven"] is False for g in analysis["gaps"]))
        self.assertTrue(any(g["values_equal"] is True for g in analysis["gaps"]))

    def test_case_08_unsupported_and_denied_explicit_no_false_removal(self) -> None:
        with wb.transaction() as db:
            self._rec(
                db, device_id="ios-1", platform="ios", target_identifier="ios_whatsapp",
                value="", status="unsupported", detail_code="third_party_ios_requires_session",
                collection_method="ios_xcuitest_not_run", source_key="c8-ios",
            )
            self._rec(
                db, device_id="and-1", platform="android", target_identifier="com.android.chrome",
                value="", status="permission_denied", detail_code="adb_unauthorized",
                collection_method="adb_dumpsys_package_targeted", source_key="c8-and",
            )
            a_ios = oc.analyse_device_checkpoints(db, "ios-1")
            a_and = oc.analyse_device_checkpoints(db, "and-1")
        self.assertEqual(a_ios["differences"], [])
        self.assertEqual(a_ios["coverage_warnings"][0]["status"], "unsupported")
        self.assertEqual(a_ios["coverage_warnings"][0]["detail_code"], "third_party_ios_requires_session")
        self.assertIs(a_ios["coverage_warnings"][0]["removal_inferred"], False)
        self.assertEqual(a_and["differences"], [])
        self.assertEqual(a_and["coverage_warnings"][0]["status"], "permission_denied")
        self.assertEqual(a_and["coverage_warnings"][0]["detail_code"], "adb_unauthorized")
        self.assertIs(a_and["coverage_warnings"][0]["removal_inferred"], False)

    def test_case_09_no_cross_device_epoch_or_incompatible_method_comparison(self) -> None:
        with wb.transaction() as db:
            self._rec(db, device_id="dev-1", device_epoch_id="ep-1", value="1.0.0", observed_at_utc="2026-12-31T10:00:00.000Z", source_key="c9-e1")
            self._rec(db, device_id="dev-1", device_epoch_id="ep-2", value="2.0.0", observed_at_utc="2026-12-31T10:05:00.000Z", source_key="c9-e2")
            self._rec(db, device_id="dev-2", device_epoch_id="ep-1", value="9.0.0", observed_at_utc="2026-12-31T10:06:00.000Z", source_key="c9-d2")
            self._rec(
                db, device_id="ios-1", device_epoch_id="ep-1", platform="ios", target_identifier="ios_safari",
                value="26.2", collection_method="ios_devicectl_os_derived_bundled_app",
                is_os_derived=True, observed_at_utc="2026-12-31T10:00:00.000Z", source_key="c9-m1",
            )
            self._rec(
                db, device_id="ios-1", device_epoch_id="ep-1", platform="ios", target_identifier="ios_safari",
                value="26.6.1", collection_method="ios_xcuitest_list_apps",
                is_os_derived=False, observed_at_utc="2026-12-31T10:05:00.000Z", source_key="c9-m2",
            )
            a_and = oc.analyse_device_checkpoints(db, "dev-1")
            a_ios = oc.analyse_device_checkpoints(db, "ios-1")
        self.assertEqual(a_and["differences"], [])
        self.assertEqual(a_ios["differences"], [])

    def test_case_10_overlap_flags_target_only_without_invalidation(self) -> None:
        with wb.transaction() as db:
            self._rec(db, value="131.0.0.1", observed_at_utc="2026-12-31T10:00:00.000Z", source_key="c10-1")
            self._rec(db, value="132.0.0.0", observed_at_utc="2026-12-31T10:20:00.000Z", source_key="c10-2")
            entries = [
                {
                    "id": "je-hit",
                    "device_id": "dev-1",
                    "device_epoch_id": "ep-1",
                    "app_id": "google_chrome",
                    "package_name": "com.android.chrome",
                    "action_id": "visit_url",
                    "started_at": "2026-12-31T10:05:00.000Z",
                    "finished_at": "2026-12-31T10:06:00.000Z",
                },
                {
                    "id": "je-other-app",
                    "device_id": "dev-1",
                    "device_epoch_id": "ep-1",
                    "app_id": "firefox",
                    "package_name": "org.mozilla.firefox",
                    "action_id": "visit_url",
                    "started_at": "2026-12-31T10:05:00.000Z",
                    "finished_at": "2026-12-31T10:06:00.000Z",
                },
                {
                    "id": "je-outside",
                    "device_id": "dev-1",
                    "device_epoch_id": "ep-1",
                    "app_id": "google_chrome",
                    "package_name": "com.android.chrome",
                    "action_id": "visit_url",
                    "started_at": "2026-12-31T10:30:00.000Z",
                    "finished_at": "2026-12-31T10:31:00.000Z",
                },
                {
                    "id": "je-other-epoch",
                    "device_id": "dev-1",
                    "device_epoch_id": "ep-2",
                    "app_id": "google_chrome",
                    "package_name": "com.android.chrome",
                    "action_id": "visit_url",
                    "started_at": "2026-12-31T10:05:00.000Z",
                    "finished_at": "2026-12-31T10:06:00.000Z",
                },
            ]
            analysis = oc.analyse_device_checkpoints(db, "dev-1", journal_entries=entries)
        self.assertEqual(len(analysis["potentially_affected_actions"]), 1)
        flagged = analysis["potentially_affected_actions"][0]
        self.assertEqual(flagged["entry_id"], "je-hit")
        self.assertIs(flagged["auto_invalidated"], False)
        self.assertIs(flagged["update_timestamp_inferred"], False)
        self.assertEqual(flagged["causal_claim"], "none_observed_difference_only")

    def test_case_11_disabled_calls_zero_collector_adb_or_ios_functions(self) -> None:
        _seed_device("dev-1", SYNTH_ANDROID_SERIAL, platform="android", epoch_id="ep-1")
        _seed_scenario_run("srun-off-1")
        scn = {
            "id": "scn-1",
            "nodes": [{"id": "n1", "kind": "action", "app_id": "google_chrome", "device_id": "dev-1"}],
            "edges": [],
        }
        fake_provider = mock.Mock()
        fake_provider.acquire_reservation.return_value = mock.Mock(lease_id="l-1")
        fake_provider.capture_environment_snapshot.return_value = {"device_id": "dev-1", "device_epoch_id": "ep-1"}

        with (
            mock.patch.object(scenario_engine.device_provider, "get_device_provider", return_value=fake_provider),
            mock.patch.object(scenario_engine, "_execute_scenario_worker"),
            mock.patch.object(_observer_store, "is_checkpoint_collection_enabled", return_value=False),
            mock.patch.object(oc, "collect_checkpoint_safe") as spy_safe,
            mock.patch.object(oc, "collect_android_checkpoint") as spy_and,
            mock.patch.object(oc, "collect_ios_checkpoint") as spy_ios,
            mock.patch.object(subprocess, "run") as spy_sub,
        ):
            scenario_engine._run_with_device_ownership(
                "srun-off-1", scn, threading.Event(), {"dev-1": SYNTH_ANDROID_SERIAL}, owner=ExitStack(),
            )
        spy_safe.assert_not_called()
        spy_and.assert_not_called()
        spy_ios.assert_not_called()
        spy_sub.assert_not_called()
        fake_provider.release_reservation.assert_called_once()

    def test_enabled_hooks_run_before_and_after_even_on_failure_before_lease_release(self) -> None:
        _seed_device("dev-1", SYNTH_ANDROID_SERIAL, platform="android", epoch_id="ep-1")
        _seed_scenario_run("srun-on-1")
        scn = {
            "id": "scn-1",
            "nodes": [
                {"id": "n1", "kind": "action", "app_id": "google_chrome", "device_id": "dev-1"},
                {"id": "n2", "kind": "action", "app_id": "google_chrome", "device_id": "dev-1"},
                {"id": "n3", "kind": "action", "app_id": "synthetic", "device_id": "dev-1"},
            ],
            "edges": [],
        }
        events: list[str] = []
        fake_provider = mock.Mock()
        fake_provider.acquire_reservation.side_effect = lambda *_a, **_kw: (events.append("acquire"), mock.Mock(lease_id="l-2"))[1]
        fake_provider.release_reservation.side_effect = lambda *_a, **_kw: events.append("release")
        fake_provider.capture_environment_snapshot.return_value = {"device_id": "dev-1", "device_epoch_id": "ep-1"}

        def fake_collect(dev, targets, *, checkpoint_kind, scenario_run_id="", **_kw):
            events.append(f"{checkpoint_kind}:{dev['id']}:{len(list(targets))}:{scenario_run_id}")
            return {"reading_count": 0, "readings": []}

        def boom_worker(*_a, **_kw):
            events.append("worker_fail")
            raise RuntimeError("simulated run failure")

        with (
            mock.patch.object(scenario_engine.device_provider, "get_device_provider", return_value=fake_provider),
            mock.patch.object(scenario_engine.action_catalog, "definitions", return_value={"google_chrome": {"package": "com.android.chrome"}}),
            mock.patch.object(scenario_engine, "_execute_scenario_worker", side_effect=boom_worker),
            mock.patch.object(_observer_store, "is_checkpoint_collection_enabled", return_value=True),
            mock.patch.object(oc, "collect_checkpoint_safe", side_effect=fake_collect),
        ):
            scenario_engine._run_with_device_ownership(
                "srun-on-1", scn, threading.Event(), {"dev-1": SYNTH_ANDROID_SERIAL}, owner=ExitStack(),
            )
        self.assertEqual(
            events,
            ["acquire", "before_run:dev-1:1:srun-on-1", "worker_fail", "after_run:dev-1:1:srun-on-1", "release"],
        )


if __name__ == "__main__":
    unittest.main()
