"""Tests for unified iOS readiness, validator/catalog/copy integration, and Doctor sweep fixes.

Uses strictly synthetic device identifiers and loopback stub servers; never contacts live hardware.
"""

from __future__ import annotations

import ast
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
import zlib

import action_catalog
import farm_domain
import workbench as wb
from puma_canvas import doctor, ios_readiness, normal_readiness
from puma_canvas.engine import validator

REPO_ROOT = Path(__file__).resolve().parents[1]
SYNTH_UDID = "00008110-0011223344556677"


def _top_level_imports(py_path: Path) -> set[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _synth_ios_device(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "dev-synth-ios-6",
        "alias": "DFU Phone 6",
        "platform": "ios",
        "form_factor": "physical",
        "serial": SYNTH_UDID,
        "udid": SYNTH_UDID,
        "state": "device",
        "transport": "USB",
        "is_synthetic": False,
        "device_origin": "physical",
        "origin_provenance": "ios_discovery",
        "model": "iPhone",
        "os_version": "26.6.1",
        "packages": [],
    }
    base.update(overrides)
    return base


def _synth_ios_defs(*, is_macos: bool = True) -> dict[str, dict]:
    note = action_catalog.IOS_MACOS_NOTE if is_macos else action_catalog.IOS_HOST_MESSAGE
    return {
        "ios_safari": {
            "id": "ios_safari",
            "name": "Safari",
            "package": "com.apple.mobilesafari",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.safari.safari",
            "class_name": "Safari",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "actions": [
                {
                    "id": "visit_url_new_tab",
                    "label": "Visit URL new tab",
                    "fields": [{"name": "url_string", "kind": "url", "required": True, "label": "URL"}],
                }
            ],
            "session_fields": [],
            "needs_journal": False,
            "requires_account": False,
            "executable_on_host": is_macos,
            "execution_note": note,
        },
        "ios_apple_maps": {
            "id": "ios_apple_maps",
            "name": "Apple Maps",
            "package": "com.apple.Maps",
            "platform": "ios",
            "version": "26.2",
            "module": "puma.apps.ios.apple_maps.apple_maps",
            "class_name": "AppleMaps",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "actions": [
                {
                    "id": "search_place",
                    "label": "Search place",
                    "fields": [{"name": "search_string", "kind": "text", "required": True, "label": "Search string"}],
                },
                {
                    "id": "get_directions",
                    "label": "Get directions",
                    "fields": [
                        {"name": "search_string", "kind": "text", "required": True, "label": "Search string"},
                        {
                            "name": "transport_type",
                            "kind": "choice",
                            "required": False,
                            "default": "CAR",
                            "choices": [
                                {"value": "CAR", "label": "Driving"},
                                {"value": "WALK", "label": "Walking"},
                                {"value": "TRANSIT", "label": "Transit"},
                                {"value": "BIKE", "label": "Cycling"},
                            ],
                            "label": "Transport type",
                        },
                    ],
                },
            ],
            "session_fields": [],
            "needs_journal": False,
            "requires_account": False,
            "executable_on_host": is_macos,
            "execution_note": note,
        },
    }


def _all_green_darwin_probes(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "os_name": "Darwin",
        "os_release": "24.2.0",
        "sys_platform": "darwin",
        "arch": "arm64",
        "disk_free_bytes": 20 * 1024 * 1024 * 1024,
        "data_dir_writable": True,
        "data_dir_mode": "0o755",
        "path_entries": ["/usr/bin", "/usr/local/bin"],
        "port_states": {8765: "free", 4723: "free"},
        "env": {"ANDROID_SDK_ROOT": "/opt/android-sdk"},
        "fs_write_ok": True,
        "loopback_ok": True,
        "python_version": "3.12.6",
        "python_version_info": (3, 12, 6),
        "in_venv": True,
        "pip_ok": True,
        "pip_version": "24.2",
        "ensurepip_ok": True,
        "mac_ver": "15.2",
        "packaging_available": True,
        "packaging_tags": ["cp312-cp312-macosx_14_0_arm64"],
        "truststore_available": True,
        "truststore_version": "0.10.0",
        "tls_ok": True,
        "deps": {"lxml": "5.3.0", "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"},
        "puma_import_ok": True,
        "puma_version": "7.1.0",
        "android_sdk_path": "/opt/android-sdk",
        "android_sdk_exists": True,
        "adb_path": "/opt/android-sdk/platform-tools/adb",
        "adb_version": "1.0.41",
        "appium_status": "ready",
        "uiautomator2_version": "3.8.0",
        "android_auth_status": "passed",
        "android_auth_detail": "Synthetic authorised probe.",
        "android_os_status": "passed",
        "android_os_version": "15",
        "xcode_ok": True,
        "xcode_version": "Xcode 16.2",
        "developer_dir": "/Applications/Xcode.app/Contents/Developer",
        "xcrun_ok": True,
        "xcrun_version": "xcrun version 70",
        "ios_appium_status": "ready",
        "xcuitest_ok": True,
        "xcuitest_version": "7.30.0",
        "puma_ios_import_ok": True,
        "simctl_ok": True,
        "simctl_runtimes": [{"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-18-2", "platform": "iOS", "isAvailable": True}],
        "simctl_devices": [],
        "ios_pairing_status": "passed",
        "ios_pairing_detail": "Synthetic paired probe.",
        "ios_dev_mode_status": "passed",
        "ios_dev_mode_detail": "Synthetic Developer Mode probe.",
        "ios_signing_ok": True,
        "ios_signing_identities": ["Apple Development: Synthetic Lab (SYNTH12345)"],
        "wda_build_status": "passed",
        "wda_build_detail": "Synthetic WDA build probe.",
        "wda_health_status": "passed",
        "wda_health_detail": "Synthetic WDA health probe.",
        "canvas_assets_ok": True,
        "canvas_assets_missing": [],
        "canvas_adapter_ok": True,
        "canvas_node_ok": True,
        "canvas_node_stale_locks": [],
        "canvas_journal_status": "passed",
        "canvas_journal_detail": "PRAGMA quick_check=ok",
        "canvas_schema_ok": True,
        "canvas_schema_detail": "Valid schema.",
        "canvas_outputs_writable": True,
    }
    base.update(overrides)
    return base


def _cmap(report: dict[str, object]) -> dict[str, dict[str, object]]:
    return {c["id"]: c for c in report["checks"]}  # type: ignore[index]


class _StubAppiumServer:
    """Loopback stub HTTP server returning controlled /status responses."""

    def __init__(self, *, ready: bool = True, version: str = "3.9.1") -> None:
        self.ready = ready
        self.version = version
        self.hits = 0
        outer = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/status":
                    outer.hits += 1
                    body = json.dumps({
                        "value": {"ready": outer.ready, "build": {"version": outer.version}},
                    }).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.port = self.httpd.server_port
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=5)


class TestIosReadinessModule(unittest.TestCase):
    def test_pure_stdlib_top_level_imports(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        for rel in ("puma_canvas/ios_readiness.py", "puma_canvas/doctor.py"):
            imports = _top_level_imports(REPO_ROOT / rel)
            self.assertTrue(imports.issubset(stdlib), f"{rel}: {imports - stdlib}")

    def test_derive_wda_ports_matches_pumapy_crc32_formula(self) -> None:
        for udid in (SYNTH_UDID, "00008120-SYNTH-ALPHA", "00008130-SYNTH-BETA"):
            offset = zlib.crc32(udid.encode("utf-8")) % 800
            wda_port, mjpeg_port = ios_readiness.derive_wda_ports(udid)
            self.assertEqual(wda_port, 8200 + offset)
            self.assertEqual(mjpeg_port, 9200 + offset)
            self.assertGreaterEqual(wda_port, 8200)
            self.assertLessEqual(wda_port, 8999)
            self.assertGreaterEqual(mjpeg_port, 9200)
            self.assertLessEqual(mjpeg_port, 9999)
        with self.assertRaises(ValueError):
            ios_readiness.derive_wda_ports("   ")

    def test_host_ios_executable_only_darwin(self) -> None:
        self.assertTrue(ios_readiness.host_ios_executable("darwin"))
        self.assertTrue(ios_readiness.host_ios_executable(" Darwin "))
        for other in ("win32", "linux", "macos", "cygwin", ""):
            self.assertFalse(ios_readiness.host_ios_executable(other), other)

    def test_builtin_system_apps_set(self) -> None:
        expected = {
            "com.apple.mobilesafari",
            "com.apple.Maps",
            "com.apple.Preferences",
            "com.apple.MobileSMS",
            "com.apple.mobilecal",
            "com.apple.MobileAddressBook",
            "com.apple.reminders",
        }
        self.assertEqual(ios_readiness.BUILTIN_IOS_SYSTEM_APPS, expected)

    def test_positive_macos_ready_six_dimensions_and_no_prelisten_wda(self) -> None:
        defs = _synth_ios_defs(is_macos=True)
        res = ios_readiness.evaluate_ios_readiness(
            host_platform="darwin",
            appium_url="http://127.0.0.1:4729",
            appium_status={"reachable": True, "ready": True},
            device=_synth_ios_device(),
            app_def=defs["ios_apple_maps"],
            action_id="search_place",
            xcrun_path="/usr/bin/xcrun",
            xcodebuild_path="/usr/bin/xcodebuild",
            active_python_ok=True,
            xcuitest_status="installed",
        )
        self.assertTrue(res["ready_for_dispatch"])
        self.assertEqual(res["blocking_codes"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["remediation"], "")
        self.assertEqual(res["appium_url"], "http://127.0.0.1:4729")
        expected_wda, expected_mjpeg = ios_readiness.derive_wda_ports(SYNTH_UDID)
        self.assertEqual(res["wda_ports"]["wda_port"], expected_wda)
        self.assertEqual(res["wda_ports"]["mjpeg_port"], expected_mjpeg)
        self.assertTrue(res["wda_ports"]["on_demand"])
        self.assertEqual(
            set(res["dimensions"].keys()),
            {
                "catalogue_support",
                "physical_presence",
                "host_prerequisites",
                "action_support",
                "operator_consent",
                "run_state",
            },
        )
        self.assertFalse(res["host_prerequisites"]["wda_prelisten_required"])
        self.assertFalse(res["action_support"]["requires_adb_package_scan"])
        self.assertFalse(res["action_support"]["requires_persona"])
        self.assertFalse(res["action_support"]["requires_account"])
        self.assertEqual(res["action_support"]["version_check_timing"], "session_open")
        self.assertEqual(res["host_prerequisites"]["signing_status"], "not_checked")

    def test_br07_negative_controls(self) -> None:
        defs = _synth_ios_defs(is_macos=True)
        base = {
            "host_platform": "darwin",
            "appium_url": "http://127.0.0.1:4723",
            "appium_status": {"reachable": True, "ready": True},
            "device": _synth_ios_device(),
            "app_def": defs["ios_safari"],
            "action_id": "visit_url_new_tab",
            "xcrun_path": "/usr/bin/xcrun",
            "xcodebuild_path": "/usr/bin/xcodebuild",
            "active_python_ok": True,
            "xcuitest_status": "installed",
        }

        cases = (
            ("windows_host", {"host_platform": "win32"}, "ios_host_not_macos"),
            ("linux_host", {"host_platform": "linux"}, "ios_host_not_macos"),
            ("missing_xcrun", {"xcrun_path": None}, "ios_xcrun_missing"),
            ("missing_xcodebuild", {"xcodebuild_path": None}, "ios_xcodebuild_missing"),
            ("appium_unreachable", {"appium_status": {"reachable": False, "ready": False}}, "ios_appium_unreachable"),
            ("appium_not_ready", {"appium_status": {"reachable": True, "ready": False}}, "ios_appium_not_ready"),
            ("xcuitest_missing", {"xcuitest_status": "missing"}, "ios_xcuitest_missing"),
            ("python_unhealthy", {"active_python_ok": False}, "ios_python_unhealthy"),
            ("device_none", {"device": None}, "ios_device_offline"),
            ("device_offline", {"device": _synth_ios_device(state="offline")}, "ios_device_offline"),
            ("origin_manual", {"device": _synth_ios_device(origin_provenance="manual_registration", device_origin="unknown")}, "ios_device_origin_unverified"),
            ("origin_simulator_disallowed", {"device": _synth_ios_device(form_factor="simulator", device_origin="simulator")}, "ios_device_origin_unverified"),
            ("origin_android_dev", {"device": _synth_ios_device(platform="android")}, "ios_device_origin_unverified"),
            ("ambiguous_device", {"device": _synth_ios_device(reconciliation_pending=True)}, "ios_device_ambiguous"),
            ("unsupported_action", {"action_id": "take_picture"}, "ios_action_unsupported"),
            ("consent_required", {"require_consent": True, "consent_recorded": False}, "ios_consent_required"),
            ("run_state_busy", {"run_state": "busy"}, "ios_run_state_not_idle"),
            ("run_state_quarantine", {"run_state": "quarantine"}, "ios_run_state_not_idle"),
            ("run_state_cancel", {"run_state": "cancel"}, "ios_run_state_not_idle"),
            ("run_state_stale", {"run_state": "stale"}, "ios_run_state_not_idle"),
            ("signing_required_unconfigured", {"signing_configured": False, "require_signing": True}, "ios_signing_unconfigured"),
        )
        for label, overrides, expected_code in cases:
            with self.subTest(case=label):
                res = ios_readiness.evaluate_ios_readiness(**{**base, **overrides})
                self.assertFalse(res["ready_for_dispatch"])
                self.assertIn(expected_code, res["blocking_codes"])

        # Unknown Appium status never becomes passed.
        unk = ios_readiness.evaluate_ios_readiness(**{**base, "appium_status": None})
        self.assertFalse(unk["ready_for_dispatch"])
        self.assertEqual(unk["host_prerequisites"]["appium_state"], "unknown")
        self.assertEqual(unk["host_prerequisites"]["status"], "unknown")

        # Advisory signing warning when not strictly required (never fabricates configured).
        warn_sig = ios_readiness.evaluate_ios_readiness(**{**base, "signing_configured": False, "require_signing": False})
        self.assertTrue(warn_sig["ready_for_dispatch"])
        self.assertEqual(warn_sig["host_prerequisites"]["signing_status"], "unconfigured")
        self.assertEqual([w["code"] for w in warn_sig["warnings"]], ["ios_signing_unconfigured"])

        # Healthy managed Python ignores simulated broken Homebrew Python on PATH.
        with mock.patch.dict(os.environ, {"PATH": "/opt/homebrew/broken-python:/usr/bin"}):
            hb = ios_readiness.evaluate_ios_readiness(**{**base, "active_python_ok": True})
        self.assertTrue(hb["ready_for_dispatch"])
        self.assertNotIn("ios_python_unhealthy", hb["blocking_codes"])

        # Healthy Appium alone never qualifies an offline or missing phone.
        ap_only = ios_readiness.evaluate_ios_readiness(**{**base, "device": None})
        self.assertFalse(ap_only["ready_for_dispatch"])
        self.assertIn("ios_device_offline", ap_only["blocking_codes"])


class TestCatalogAndNormalReadinessCopy(unittest.TestCase):
    def test_action_catalog_dynamic_executable_on_host(self) -> None:
        self.assertIn("macOS host", action_catalog.IOS_HOST_MESSAGE)
        self.assertIn("WebDriverAgent", action_catalog.IOS_MACOS_NOTE)
        self.assertIn("8200-8999", action_catalog.IOS_MACOS_NOTE)

        sample_def = _synth_ios_defs(is_macos=True)["ios_safari"]
        with mock.patch.object(sys, "platform", "darwin"):
            darwin_rows = action_catalog._ios_registry_rows([sample_def])
        self.assertTrue(darwin_rows[0]["executable_on_host"])
        self.assertEqual(darwin_rows[0]["availability"], "implemented")

        win_def = _synth_ios_defs(is_macos=False)["ios_safari"]
        with mock.patch.object(sys, "platform", "win32"):
            win_rows = action_catalog._ios_registry_rows([win_def])
        self.assertFalse(win_rows[0]["executable_on_host"])
        self.assertEqual(win_rows[0]["availability"], "upstream_ios_requires_macos")

        with mock.patch.object(sys, "platform", "linux"):
            linux_rows = action_catalog._ios_registry_rows([win_def])
        self.assertFalse(linux_rows[0]["executable_on_host"])

    def test_catalog_cache_key_separates_platforms(self) -> None:
        with mock.patch.object(sys, "platform", "win32"):
            key_win = action_catalog.catalog_cache_key(REPO_ROOT)
        with mock.patch.object(sys, "platform", "darwin"):
            key_mac = action_catalog.catalog_cache_key(REPO_ROOT)
        self.assertNotEqual(key_win, key_mac)

    def test_normal_readiness_platform_aware_copy_and_ios_labels(self) -> None:
        with mock.patch.object(sys, "platform", "win32"):
            self.assertIn("Windows", normal_readiness._blocker_label("ios_host"))
        with mock.patch.object(sys, "platform", "darwin"):
            self.assertIn("macOS", normal_readiness._blocker_label("ios_host"))
        with mock.patch.object(sys, "platform", "linux"):
            self.assertIn("non-macOS", normal_readiness._blocker_label("ios_host"))

        nr = normal_readiness.describe(
            logical_valid=True,
            errors=[{"message": normal_readiness.QUALIFICATION_PLACEHOLDER_ERROR}],
            physical_targets=["dev-1"],
            reviewed=False,
            rejected="",
            discovery_scope=False,
            profile_configured=False,
            health={"reachable": True, "ready": True, "version": "3.9.1", "checked": "now"},
            appium_command=True,
            pledges={"dev-1": "recorded"},
            pins=[],
            cleanup={"dev-1": {"state": "clean", "quarantine_pending": False}},
            online=True,
        )
        ready_issue = next(i for i in nr["issues"] if i["code"] == "quick_run_ready")
        self.assertEqual(
            ready_issue["detail"],
            "Connected phone and Appium are ready. Click Run to confirm and start.",
        )

        # Specific macOS reason codes must not be swallowed under ios_host.
        nr_mac = normal_readiness.describe(
            logical_valid=True,
            errors=[
                {"code": "ios_xcrun_missing", "message": "iOS tool xcrun missing"},
                {"code": "ios_xcodebuild_missing", "message": "iOS tool xcodebuild missing"},
            ],
            physical_targets=["dev-1"],
            reviewed=False,
            rejected="",
            discovery_scope=False,
            profile_configured=False,
            health={"reachable": True, "ready": True, "version": "3.9.1", "checked": "now"},
            appium_command=True,
            pledges={"dev-1": "recorded"},
            pins=[],
            cleanup={"dev-1": {"state": "clean", "quarantine_pending": False}},
            online=True,
            extra_blockers=["ios_xcrun_missing", "ios_xcodebuild_missing"],
        )
        self.assertIn("ios_xcrun_missing", nr_mac["quick_run_blocker_codes"])
        self.assertIn("ios_xcodebuild_missing", nr_mac["quick_run_blocker_codes"])
        self.assertNotIn("validation_error", nr_mac["quick_run_blocker_codes"])
        for code in (
            "ios_xcrun_missing",
            "ios_xcodebuild_missing",
            "ios_appium_unreachable",
            "ios_appium_not_ready",
            "ios_xcuitest_missing",
            "ios_device_offline",
            "ios_action_unsupported",
        ):
            self.assertIn(code, normal_readiness._QUICK_RUN_BLOCKER_LABELS)


class TestValidatorIosReadiness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-val-ios-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()

    def _seed_dfu_phone_6(self, *, record_hw_alias: bool = True, os_version: str = "26.6.1") -> str:
        rec = farm_domain.register_device({
            "alias": "DFU Phone 6",
            "platform": "ios",
            "form_factor": "physical",
            "serial": SYNTH_UDID,
        })
        did = rec.get("device", {}).get("id") or rec.get("device_id") or rec.get("id")
        with wb.transaction() as db:
            db.execute(
                "UPDATE devices SET last_seen=?, details=? WHERE id=?",
                (
                    wb.now(),
                    json.dumps({
                        "state": "device",
                        "transport": "USB",
                        "platform": "ios",
                        "form_factor": "physical",
                        "is_synthetic": False,
                        "device_origin": "physical",
                        "origin_provenance": "ios_discovery",
                        "model": "iPhone",
                        "os_version": os_version,
                        "packages": [],
                    }),
                    did,
                ),
            )
            if record_hw_alias:
                db.execute(
                    "INSERT INTO device_identifier_aliases "
                    "(id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes) "
                    "VALUES (?, ?, 'hardware_serial', ?, 1, ?, ?, 'ios_discovery')",
                    (f"alias-{did}", did, SYNTH_UDID, wb.now(), wb.now()),
                )
        return did

    def _maps_and_safari_scenario(self, did: str) -> dict:
        return {
            "id": "scn-ios-bridge",
            "name": "Maps Enderby Warwick + Safari",
            "revision": 1,
            "seed": 1,
            "nodes": [
                {
                    "id": "n1",
                    "kind": "action",
                    "app_id": "ios_apple_maps",
                    "action_id": "search_place",
                    "label": "S1 Enderby",
                    "device_id": did,
                    "inputs": {"search_string": "Enderby"},
                    "assertions": {"check": "manual", "target": "", "expected": ""},
                    "policies": {"require_app_version": False},
                },
                {
                    "id": "n2",
                    "kind": "action",
                    "app_id": "ios_apple_maps",
                    "action_id": "get_directions",
                    "label": "S2 Warwick",
                    "device_id": did,
                    "inputs": {"search_string": "Warwick", "transport_type": "CAR"},
                    "assertions": {"check": "manual", "target": "", "expected": ""},
                    "policies": {"require_app_version": False},
                },
                {
                    "id": "n3",
                    "kind": "action",
                    "app_id": "ios_safari",
                    "action_id": "visit_url_new_tab",
                    "label": "Safari Smoke",
                    "device_id": did,
                    "inputs": {"url_string": "https://example.test/"},
                    "assertions": {"check": "manual", "target": "", "expected": ""},
                    "policies": {"require_app_version": False},
                },
            ],
            "edges": [
                {"from": "n1", "to": "n2", "condition": "on_success"},
                {"from": "n2", "to": "n3", "condition": "on_success"},
            ],
        }

    def test_macos_maps_enderby_warwick_and_safari_pass_operational_readiness(self) -> None:
        did = self._seed_dfu_phone_6(os_version="26.2")
        scn = self._maps_and_safari_scenario(did)
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch("shutil.which", side_effect=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None),
            mock.patch.object(wb, "appium_health", return_value={
                "reachable": True, "ready": True, "version": "3.9.1", "checked": wb.now(),
            }),
            mock.patch.object(action_catalog, "definitions", return_value=_synth_ios_defs(is_macos=True)),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
        ):
            val = validator.validate_scenario(scn, require_live_devices=True)

        self.assertTrue(val["logical_valid"], val["errors"])
        op = val["layers"]["operational"]
        self.assertIn("ios_readiness", op)
        self.assertTrue(op["ios_readiness"]["applicable"])
        self.assertTrue(op["ios_readiness"]["host_is_macos"])
        self.assertTrue(op["ios_readiness"]["ready_for_dispatch"])
        self.assertEqual(op["ios_readiness"]["blocking_codes"], [])

        all_msgs = " | ".join(str(e.get("message") or "") for e in val["errors"] + val["warnings"])
        self.assertNotIn("require a macOS host", all_msgs)
        self.assertNotIn("No package scan", all_msgs)
        self.assertNotIn("not observed", all_msgs)
        self.assertEqual(val["normal_run_readiness"]["quick_run_blocker_codes"], [])
        self.assertTrue(val["normal_run_readiness"]["quick_run_available_with_pledge"])
        for nid in ("n1", "n2", "n3"):
            self.assertEqual(val["node_states"][nid]["operational_status"], "ready")

    def test_macos_appium_down_marks_ios_nodes_appium_down(self) -> None:
        did = self._seed_dfu_phone_6()
        scn = self._maps_and_safari_scenario(did)
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch("shutil.which", side_effect=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None),
            mock.patch.object(wb, "appium_health", return_value={
                "reachable": False, "ready": False, "version": "", "checked": wb.now(),
            }),
            mock.patch.object(action_catalog, "definitions", return_value=_synth_ios_defs(is_macos=True)),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
        ):
            val = validator.validate_scenario(scn, require_live_devices=True)

        op = val["layers"]["operational"]
        self.assertFalse(op["ios_readiness"]["ready_for_dispatch"])
        self.assertIn("ios_appium_unreachable", op["ios_readiness"]["blocking_codes"])
        self.assertIn("ios_appium_unreachable", val["normal_run_readiness"]["quick_run_blocker_codes"])
        for nid in ("n1", "n2", "n3"):
            self.assertEqual(val["node_states"][nid]["operational_status"], "appium_down")

    def test_macos_missing_hw_alias_not_mislabeled_quarantine_and_keeps_blocker(self) -> None:
        did = self._seed_dfu_phone_6(record_hw_alias=False)
        scn = self._maps_and_safari_scenario(did)
        with (
            mock.patch.object(sys, "platform", "darwin"),
            mock.patch("shutil.which", side_effect=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None),
            mock.patch.object(wb, "appium_health", return_value={
                "reachable": True, "ready": True, "version": "3.9.1", "checked": wb.now(),
            }),
            mock.patch.object(action_catalog, "definitions", return_value=_synth_ios_defs(is_macos=True)),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
        ):
            val = validator.validate_scenario(scn, require_live_devices=True)

        op = val["layers"]["operational"]
        self.assertNotIn("ios_run_state_not_idle", op["ios_readiness"]["blocking_codes"])
        self.assertEqual(op["ios_readiness"]["nodes"]["n1"]["run_state"]["state"], "idle")
        self.assertIn("hardware_identity_missing", val["normal_run_readiness"]["quick_run_blocker_codes"])
        self.assertFalse(val["normal_run_readiness"]["quick_run_available_with_pledge"])

    def test_windows_host_still_blocks_with_ios_host(self) -> None:
        did = self._seed_dfu_phone_6()
        scn = self._maps_and_safari_scenario(did)
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(wb, "appium_health", return_value={
                "reachable": True, "ready": True, "version": "3.9.1", "checked": wb.now(),
            }),
            mock.patch.object(action_catalog, "definitions", return_value=_synth_ios_defs(is_macos=False)),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
        ):
            val = validator.validate_scenario(scn, require_live_devices=True)

        op = val["layers"]["operational"]
        self.assertFalse(op["ios_readiness"]["ready_for_dispatch"])
        self.assertIn("ios_host_not_macos", op["ios_readiness"]["blocking_codes"])
        self.assertIn("ios_host", val["normal_run_readiness"]["quick_run_blocker_codes"])
        self.assertTrue(any(e.get("message") == action_catalog.IOS_HOST_MESSAGE for e in op["errors"]))


class TestDoctorSweepLeads(unittest.TestCase):
    def test_sweep_lead_3_custom_appium_port_stop_and_wda_on_demand(self) -> None:
        stub = _StubAppiumServer(ready=True, version="3.9.1")
        stub.start()
        try:
            derived_wda, derived_mjpeg = ios_readiness.derive_wda_ports(SYNTH_UDID)
            probes = _all_green_darwin_probes(
                ios_udid=SYNTH_UDID,
                port_states={8765: "free", stub.port: "in_use", derived_wda: "free"},
            )
            probes.pop("appium_status", None)
            probes.pop("ios_appium_status", None)
            report = doctor.run_full_doctor(probes=probes, appium_url=stub.url)
            cmap = _cmap(report)
            self.assertGreaterEqual(stub.hits, 1)
            self.assertEqual(report["appium_url"], stub.url)
            self.assertEqual(cmap["AND-DRIVER"]["status"], "passed")
            self.assertEqual(cmap["IOS-APPIUM"]["status"], "passed")
            self.assertEqual(cmap["HOST-PORTS"]["status"], "passed")
            self.assertIn("expected_appium_listener", cmap["HOST-PORTS"]["evidence"])
            self.assertIn(f"wda port={derived_wda}", cmap["HOST-PORTS"]["evidence"].lower())
            self.assertIn(f"mjpeg={derived_mjpeg}", cmap["HOST-PORTS"]["evidence"].lower())
            self.assertNotIn(SYNTH_UDID, json.dumps(report))
            # Healthy Appium /status alone never qualifies physical transport.
            self.assertFalse(report["physical_transport_qualified"])
            # Flip Appium ready=false without stopping listener.
            stub.ready = False
            report_nr = doctor.run_full_doctor(probes=probes, appium_url=stub.url)
            self.assertEqual(_cmap(report_nr)["IOS-APPIUM"]["status"], "warning")
            self.assertEqual(_cmap(report_nr)["HOST-PORTS"]["status"], "passed")
        finally:
            stub.stop()

        # Stopped custom Appium port reports not_tested (not ready) and never blocks on idle WDA port.
        probes_stopped = _all_green_darwin_probes(
            ios_udid=SYNTH_UDID,
            port_states={8765: "free", stub.port: "free", 8100: "free"},
        )
        probes_stopped.pop("appium_status", None)
        probes_stopped.pop("ios_appium_status", None)
        report_stopped = doctor.run_full_doctor(probes=probes_stopped, appium_url=stub.url)
        cmap_stopped = _cmap(report_stopped)
        self.assertEqual(cmap_stopped["IOS-APPIUM"]["status"], "not_tested")
        self.assertEqual(cmap_stopped["AND-DRIVER"]["status"], "not_tested")
        self.assertEqual(cmap_stopped["HOST-PORTS"]["status"], "passed")
        self.assertIn(str(stub.port), cmap_stopped["IOS-APPIUM"]["explanation"])

    def test_sweep_lead_3_untested_wda_mentions_on_demand_range_and_appium_alone_not_ready(self) -> None:
        probes = _all_green_darwin_probes(
            ios_udid=SYNTH_UDID,
            appium_status="ready",
            ios_appium_status="ready",
        )
        probes.pop("wda_health_status", None)
        probes.pop("ios_pairing_status", None)
        report = doctor.run_full_doctor(probes=probes)
        cmap = _cmap(report)
        self.assertEqual(cmap["IOS-WDA-HEALTH"]["status"], "not_tested")
        self.assertIn("8200-8999", cmap["IOS-WDA-HEALTH"]["explanation"])
        self.assertEqual(cmap["IOS-PAIRING"]["status"], "not_tested")
        self.assertNotEqual(report["overall_status"], "passed")
        self.assertFalse(report["physical_transport_qualified"])

    def test_sweep_lead_4_non_ios_and_zero_simulator_runtimes_never_block_physical_iphone(self) -> None:
        non_ios_only = [
            {"identifier": "com.apple.CoreSimulator.SimRuntime.tvOS-18-2", "name": "tvOS 18.2", "platform": "tvOS", "isAvailable": True},
            {"identifier": "com.apple.CoreSimulator.SimRuntime.watchOS-11-2", "name": "watchOS 11.2", "platform": "watchOS", "isAvailable": True},
            {"identifier": "com.apple.CoreSimulator.SimRuntime.visionOS-2-2", "name": "visionOS 2.2", "platform": "visionOS", "isAvailable": True},
        ]
        rep_non_ios = doctor.run_full_doctor(probes=_all_green_darwin_probes(simctl_runtimes=non_ios_only))
        chk_non_ios = _cmap(rep_non_ios)["IOS-SIMCTL"]
        self.assertEqual(chk_non_ios["status"], "warning")
        self.assertFalse(chk_non_ios["blocking"])
        self.assertEqual(chk_non_ios["observed"]["runtimes_count"], 0)
        self.assertEqual(chk_non_ios["observed"]["non_ios_runtimes_count"], 3)
        self.assertEqual(rep_non_ios["overall_status"], "warning")
        self.assertEqual(doctor._exit_code_for_report(rep_non_ios), 0)
        self.assertEqual(rep_non_ios["readiness"]["device_detection"]["blocking_checks"], [])

        rep_zero = doctor.run_full_doctor(probes=_all_green_darwin_probes(simctl_runtimes=[]))
        chk_zero = _cmap(rep_zero)["IOS-SIMCTL"]
        self.assertEqual(chk_zero["status"], "warning")
        self.assertFalse(chk_zero["blocking"])
        self.assertEqual(chk_zero["observed"]["runtimes_count"], 0)
        self.assertEqual(chk_zero["observed"]["non_ios_runtimes_count"], 0)
        self.assertEqual(rep_zero["overall_status"], "warning")
        self.assertEqual(doctor._exit_code_for_report(rep_zero), 0)
        self.assertEqual(rep_zero["readiness"]["device_detection"]["blocking_checks"], [])

        # Live simctl JSON parsing filters watchOS/tvOS/visionOS and unavailable iOS runtimes.
        live_probes = _all_green_darwin_probes()
        live_probes.pop("simctl_ok", None)
        live_probes.pop("simctl_runtimes", None)
        simctl_payload = json.dumps({
            "runtimes": [
                {"identifier": "com.apple.CoreSimulator.SimRuntime.tvOS-18-2", "name": "tvOS 18.2", "isAvailable": True},
                {"identifier": "com.apple.CoreSimulator.SimRuntime.watchOS-11-2", "name": "watchOS 11.2", "isAvailable": True},
                {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-17-5", "name": "iOS 17.5", "isAvailable": False},
                {"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-18-2", "name": "iOS 18.2", "platform": "iOS", "isAvailable": True},
            ],
        })
        with mock.patch("puma_canvas.doctor._safe_run", return_value=(0, simctl_payload, "")):
            rep_live = doctor.run_full_doctor(probes=live_probes)
        chk_live = _cmap(rep_live)["IOS-SIMCTL"]
        self.assertEqual(chk_live["status"], "passed")
        self.assertFalse(chk_live["blocking"])
        self.assertEqual(chk_live["observed"]["runtimes_count"], 1)
        self.assertEqual(chk_live["observed"]["non_ios_runtimes_count"], 2)


if __name__ == "__main__":
    unittest.main()
