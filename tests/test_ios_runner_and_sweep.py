"""Tests for Operation BRIDGE v2 Worker 3 deliverables.

Covers:
1. macos_diag.py resilience when pyexpat/plistlib fail to import while all independent probes complete.
2. compiler.py iOS platform/signing env handling (without leaking Team IDs) and 360s cold-start timeout floor.
3. action_runner.py Enum coercion (real TransportType.CAR when pumapy is installed), Safari + Apple Maps
   execution with inert IOSPumaDriver doubles, zero ADB calls, 26.2 vs 26.6.1 observed version readback with
   android_release == "", iOS keyboard/back guards, and Team ID scrubbing.
4. executor._default_node_executor --allow-ios-execution trusted backend gating (Darwin + owned_dispatch +
   pledge + physical origin/matching UDID + supported action) and PUMA-IOS-WDA-PORT lock.
5. Disconnect/cancel leaving uncertain/cancelled outcomes without duplicate replay.
6. ios_smoke --compare-canvas calling the real local Canvas comparison helper with distinct PUMA-CANVAS-
   marker and honest cli_canvas_runner_comparison scope (never browser_ui_acceptance).
7. result_recording -> journal_store -> export (CSV, XLSX, JSON-LD) parity preserving iOS OS/app versions,
   blank android_release, Unicode, blank versions, and scrubbing Team IDs/UDIDs.
"""

from __future__ import annotations

import builtins
import contextlib
import csv
import enum
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import action_runner
import export
import journal_store
import workbench as wb
from puma_canvas import ios_smoke, macos_diag
from puma_canvas.engine import compiler, executor, result_recording

SYNTH_UDID = "00008110-0011223344556677"
SYNTH_TEAM_ID = "SYNTHTEAM9"


def _configured_research_root() -> Path | None:
    raw = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if raw:
        cand = Path(raw)
        if (cand / "puma").is_dir():
            return cand
    parent = REPO_ROOT.parent
    if (parent / "puma").is_dir():
        return parent
    return None


def _isolated_wb(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-w3-ios-")
    old_data = wb.DATA
    old_preview = wb.PREVIEW_ONLY
    wb.DATA = Path(tmp.name).resolve()
    wb.PREVIEW_ONLY = False
    wb.setup()

    def _cleanup() -> None:
        journal_store.clear_dataset_meta_cache()
        wb.DATA = old_data
        wb.PREVIEW_ONLY = old_preview
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(
    device_id: str,
    serial: str,
    alias: str,
    *,
    platform: str = "ios",
    os_version: str = "26.6.1",
    origin: str = "physical",
    origin_provenance: str = "ios_discovery",
) -> None:
    details = {
        "platform": platform,
        "form_factor": "physical" if origin == "physical" else "virtual",
        "device_origin": origin,
        "origin_provenance": origin_provenance,
        "is_synthetic": origin == "synthetic",
        "transport": "USB" if origin == "physical" else "Emulator",
        "model": "iPhone" if platform == "ios" else "Pixel 8",
        "manufacturer": "Apple" if platform == "ios" else "Google",
        "os_version": os_version,
        "android": os_version if platform == "android" else "",
        "state": "device",
        "packages": [],
    }
    with wb.transaction() as db:
        journal_store.ensure_schema(db)
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, serial, alias, "2026-12-31T09:00:00.000Z", json.dumps(details)),
        )


def _make_probe_payload(exe: str, *, version: str, ver_info: list[int], mac_ver: str, healthy: bool) -> dict:
    return {
        "executable": exe,
        "real_path": exe,
        "version": version,
        "sys_version": f"{version} (fake)",
        "version_info": ver_info,
        "architecture": "arm64",
        "system": "Darwin",
        "release": "25.2.0",
        "mac_ver": [mac_ver, ["", "", ""], "arm64"],
        "mac_ver_error_type": None,
        "mac_ver_error": None,
        "ensurepip": {
            "importable": healthy,
            "version": "25.0" if healthy else None,
            "error_type": None if healthy else "ValueError",
            "error": None if healthy else "invalid literal for int() with base 10: ''",
        },
        "pip": {
            "importable": healthy,
            "version": "25.0" if healthy else None,
            "error_type": None if healthy else "RuntimeError",
            "error": None if healthy else "pip unavailable",
        },
        "packaging_tags": {
            "status": "ok" if healthy else "value_error",
            "sample_tags": ["macosx_26_0_arm64"] if healthy else [],
            "error_type": None if healthy else "ValueError",
            "error": None if healthy else "invalid literal for int() with base 10: ''",
        },
        "truststore": {
            "status": "ok" if healthy else "value_error",
            "source": "pip._vendor.truststore",
            "error_type": None if healthy else "ValueError",
            "error": None if healthy else "invalid literal for int() with base 10: ''",
            "probes": {
                "pip._vendor.truststore": {
                    "status": "ok" if healthy else "value_error",
                    "error_type": None if healthy else "ValueError",
                    "error": None if healthy else "invalid literal for int() with base 10: ''",
                }
            },
        },
        "pumapy": {
            "installed": healthy,
            "version": "7.1.0" if healthy else None,
            "metadata_error_type": None,
            "metadata_error": None,
            "ios_module": "puma.apps.ios",
            "ios_importable": healthy,
            "ios_error_type": None if healthy else "ModuleNotFoundError",
            "ios_error": None if healthy else "No module named 'puma.apps.ios'",
        },
    }


class TestMacosDiagLazyPlistlib(unittest.TestCase):
    def test_broken_pyexpat_and_plistlib_import_continues_independent_probes(self) -> None:
        brew_py = "/opt/homebrew/bin/python3.12"
        uv_py = "/Users/synth/.local/share/uv/python/cpython-3.12.6/bin/python3.12"
        probes = {
            brew_py: _make_probe_payload(brew_py, version="3.12.16", ver_info=[3, 12, 16], mac_ver="", healthy=False),
            uv_py: _make_probe_payload(uv_py, version="3.12.6", ver_info=[3, 12, 6], mac_ver="26.2", healthy=True),
        }

        def runner(cmd: list[str], _timeout: float) -> tuple[int, str, str]:
            if cmd == ["sw_vers", "-productVersion"]:
                return 0, "26.2\n", ""
            if cmd == ["uname", "-m"]:
                return 0, "arm64\n", ""
            exe = cmd[0]
            if "-c" in cmd:
                return 0, json.dumps(probes[exe]), ""
            if cmd[1:4] == ["-I", "-m", "ensurepip"]:
                return (0, "pip 25.0\n", "") if exe == uv_py else (1, "", "ValueError: invalid literal")
            if cmd[1:4] == ["-I", "-m", "pip"]:
                return (0, "pip 25.0\n", "") if exe == uv_py else (1, "", "pip missing")
            return 127, "", f"unexpected: {cmd}"

        real_import = builtins.__import__

        def failing_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name in {"plistlib", "pyexpat"} or name.startswith("xml.parsers.expat"):
                raise ImportError("Symbol not found: _XML_SetReparseDeferralEnabled (pyexpat)")
            return real_import(name, globals, locals, fromlist, level)

        with mock.patch("builtins.__import__", side_effect=failing_import):
            report = macos_diag.diagnose_macos_environment(
                runner=runner,
                plist_reader=None,
                env_override={"SYSTEM_VERSION_COMPAT": "1"},
                interpreters=[brew_py, uv_py],
                os_system_override="Darwin",
                arch_override="arm64",
            )

        plist = report["system_version_plist"]
        self.assertEqual(plist["status"], "plistlib_import_error")
        self.assertIs(plist.get("plistlib_import_error"), True)
        self.assertEqual(plist["error_type"], "ImportError")
        self.assertIn("pyexpat", plist["error_message"])
        # Independent probes all completed cleanly!
        self.assertEqual(report["sw_vers"]["status"], "ok")
        self.assertEqual(report["sw_vers"]["product_version"], "26.2")
        self.assertEqual(report["system_version_compat"], {"present": True, "value": "1", "observation_mode": "read_only"})
        self.assertEqual(len(report["interpreters"]), 2)
        by_path = {it["requested_path"]: it for it in report["interpreters"]}
        self.assertEqual(by_path[uv_py]["probe_status"], "ok")
        self.assertIs(by_path[uv_py]["ensurepip"]["available"], True)
        self.assertEqual(by_path[uv_py]["packaging_tags"]["status"], "ok")
        self.assertEqual(by_path[uv_py]["truststore"]["status"], "ok")
        self.assertIs(by_path[uv_py]["pumapy"]["ios_importable"], True)
        # Host metadata cannot be declared healthy without SystemVersion.plist.
        self.assertEqual(report["healthy_interpreters"], [])
        finding_codes = {f["code"] for f in report["findings"]}
        self.assertIn("system_version_plist_import_error", finding_codes)
        self.assertIn("ensurepip_failed", finding_codes)
        self.assertIn("packaging_tags_failed", finding_codes)
        self.assertIn("truststore_probe_failed", finding_codes)


class TestCompilerAndActionRunnerIos(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_wb(self)
        _seed_device("dev-synth-ios-1", SYNTH_UDID, "Synthetic iPhone", platform="ios", os_version="26.6.1")

    def _ios_catalog_defs(self) -> dict:
        research = _configured_research_root()
        if research is not None:
            return action_catalog.definitions(research)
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
                "needs_journal": False,
                "requires_account": False,
                "session_fields": [],
                "actions": [{
                    "id": "visit_url_new_tab",
                    "label": "Visit URL in new tab",
                    "fields": [{"name": "url_string", "kind": "url", "required": True, "label": "URL"}],
                }],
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
                "needs_journal": False,
                "requires_account": False,
                "session_fields": [],
                "actions": [
                    {
                        "id": "search_place",
                        "label": "Search place",
                        "fields": [{"name": "search_string", "kind": "text", "required": True, "label": "Place"}],
                    },
                    {
                        "id": "get_directions",
                        "label": "Get directions",
                        "fields": [
                            {"name": "search_string", "kind": "text", "required": True, "label": "Place"},
                            {"name": "transport_type", "kind": "choice", "required": False, "default": "CAR",
                             "choices": [{"value": "CAR", "label": "Drive"}, {"value": "WALK", "label": "Walk"}],
                             "label": "Transport"},
                        ],
                    },
                ],
            },
        }

    def test_compiler_ios_signing_caps_timeout_floor_and_no_export_leak(self) -> None:
        defs = self._ios_catalog_defs()
        dev_map = {d["id"]: d for d in wb.devices()}
        node_default_to = {
            "id": "n-saf-1",
            "kind": "action",
            "app_id": "ios_safari",
            "action_id": "visit_url_new_tab",
            "label": "Open smoke page",
            "device_id": "dev-synth-ios-1",
            "inputs": {"url_string": "https://example.com/"},
            "assertions": {"check": "manual", "target": "", "expected": "Page opened"},
            "timing": {"timeout_s": 60},
            "policies": {"require_app_version": False},
        }
        node_large_to = {
            **node_default_to,
            "id": "n-saf-2",
            "timing": {"timeout_s": 600},
        }
        scn = {"id": "scn-ios-comp", "name": "iOS Compile", "revision": 1, "seed": 1, "nodes": [node_default_to, node_large_to], "edges": []}
        env = {
            "PUMA_IOS_XCODE_ORG_ID": SYNTH_TEAM_ID,
            "PUMA_IOS_XCODE_SIGNING_ID": "Apple Development",
            "PUMA_IOS_UPDATED_WDA_BUNDLE_ID": "com.example.synth.wda",
        }
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(
            action_catalog, "definitions", return_value=defs
        ):
            cfg_live = compiler.compile_node_config(node_default_to, scn, dev_map, 1)
            cfg_large = compiler.compile_node_config(node_large_to, scn, dev_map, 2)
            cfg_export = compiler.compile_node_config(node_default_to, scn, dev_map, 1, include_ios_signing_env=False)

        self.assertEqual(cfg_live["platform"], "ios")
        self.assertEqual(cfg_live["appium"], wb.APPIUM)
        self.assertEqual(cfg_live["policies"]["timeout_s"], 360.0)
        self.assertEqual(cfg_large["policies"]["timeout_s"], 600.0)
        # Signing env vars (Team ID, signing ID, WDA bundle ID) are never serialized into compiled config.
        self.assertNotIn(SYNTH_TEAM_ID, json.dumps(cfg_live))
        self.assertNotIn("Apple Development", json.dumps(cfg_live))
        self.assertNotIn("com.example.synth.wda", json.dumps(cfg_live))
        self.assertNotIn(SYNTH_TEAM_ID, json.dumps(cfg_live["provenance"]))
        self.assertNotIn(SYNTH_TEAM_ID, json.dumps(cfg_export))

    def test_safari_and_apple_maps_compile_coerce_transport_type_and_read_versions(self) -> None:
        try:
            from puma.apps.ios.apple_maps.apple_maps import TransportType as RealTransportType
            tt_cls = RealTransportType
        except ImportError:
            class _FallbackTransportType(enum.Enum):
                CAR = "Drive"
                WALK = "Walk"
                TRANSIT = "Transit"
                BIKE = "Cycle"
            tt_cls = _FallbackTransportType

        observed_calls: list[tuple] = []

        class _FakeRemote:
            capabilities = {"platformVersion": "26.6.1"}
            page_source = "<XCUIElementTypeApplication />"

            def quit(self) -> None:
                observed_calls.append(("quit",))

        class _FakeIOSDriver:
            def __init__(self, app_ver: str | None = "26.6.1", ios_ver: str = "26.6.1", raise_ver: bool = False) -> None:
                self.driver = _FakeRemote()
                self._app_ver = app_ver
                self._ios_ver = ios_ver
                self._raise_ver = raise_ver

            def _ios_version(self) -> str:
                return self._ios_ver

            def get_app_version(self) -> str | None:
                if self._raise_ver:
                    raise RuntimeError(f"lookup failed for team {SYNTH_TEAM_ID}")
                return self._app_ver

            def is_keyboard_shown(self) -> bool:
                raise AssertionError("Android keyboard check must not run on iOS")

            def close_keyboard(self, timeout: int = 3) -> bool:
                raise AssertionError("Android close_keyboard must not run on iOS")

            def back(self) -> None:
                raise AssertionError("Android back() must not run on iOS")

        class _FakeSafariApp:
            def __init__(self, device, appium_server="", desired_capabilities=None) -> None:
                self.driver = _FakeIOSDriver("26.6.1", "26.6.1")
                self.app_popups = []
                self.states = []

            def visit_url_new_tab(self, url_string: str) -> None:
                observed_calls.append(("safari_visit", url_string))

        class _FakeAppleMapsApp:
            def __init__(self, device, appium_server="", desired_capabilities=None) -> None:
                self.driver = _FakeIOSDriver("26.6.1", "26.6.1")
                self.app_popups = []
                self.states = []

            def search_place(self, search_string: str) -> None:
                observed_calls.append(("maps_search", search_string))

            def get_directions(self, search_string: str, transport_type: tt_cls = tt_cls.CAR) -> None:
                observed_calls.append(("maps_directions", search_string, transport_type))

        defs = self._ios_catalog_defs()
        dev_map = {d["id"]: d for d in wb.devices()}
        nodes = [
            {
                "id": "n-saf", "kind": "action", "app_id": "ios_safari", "action_id": "visit_url_new_tab",
                "label": "Safari new tab", "device_id": "dev-synth-ios-1",
                "inputs": {"url_string": "https://example.com/smoke"},
                "assertions": {"check": "manual", "target": "", "expected": "Opened"},
                "policies": {"require_app_version": False},
            },
            {
                "id": "n-s1", "kind": "action", "app_id": "ios_apple_maps", "action_id": "search_place",
                "label": "Search Enderby", "device_id": "dev-synth-ios-1",
                "inputs": {"search_string": "Enderby"},
                "assertions": {"check": "manual", "target": "", "expected": "Found Enderby"},
                "policies": {"require_app_version": False},
            },
            {
                "id": "n-s2", "kind": "action", "app_id": "ios_apple_maps", "action_id": "get_directions",
                "label": "Directions Warwick", "device_id": "dev-synth-ios-1",
                "inputs": {"search_string": "Warwick", "transport_type": "CAR"},
                "assertions": {"check": "manual", "target": "", "expected": "Directions shown"},
                "policies": {"require_app_version": False},
            },
        ]
        scn = {"id": "scn-ios-full", "name": "iOS Sweep", "revision": 1, "seed": 1, "nodes": nodes, "edges": []}

        real_check_output = subprocess.check_output

        def _forbid_adb_check_output(cmd, *args, **kwargs):
            if cmd and str(cmd[0]).lower().endswith(("adb", "adb.exe")):
                raise AssertionError("ADB must never run on iOS")
            return real_check_output(cmd, *args, **kwargs)

        with mock.patch.dict(os.environ, {"PUMA_IOS_XCODE_ORG_ID": SYNTH_TEAM_ID}, clear=False), mock.patch.object(
            action_catalog, "definitions", return_value=defs
        ), mock.patch.object(
            action_runner.subprocess, "check_output", side_effect=_forbid_adb_check_output
        ):
            with tempfile.TemporaryDirectory(prefix="puma-ios-exec-") as td:
                out_root = Path(td)
                for idx, (node, app_cls) in enumerate(
                    ((nodes[0], _FakeSafariApp), (nodes[1], _FakeAppleMapsApp), (nodes[2], _FakeAppleMapsApp)),
                    start=1,
                ):
                    cfg = compiler.compile_node_config(node, scn, dev_map, idx)
                    if idx == 1:
                        # Default require_app_version=True refuses 26.6.1 vs pinned 26.2 before running any step.
                        sub_pin = out_root / f"{node['id']}_pin_blocked"
                        sub_pin.mkdir()
                        action_runner._bind_action_signature(app_cls, cfg["steps"][0])
                        rc_pin = action_runner._execute(cfg, app_cls, cfg.get("native_session_defaults") or {}, SYNTH_UDID, sub_pin, "", "")
                        self.assertEqual(rc_pin, 2)
                        rep_pin = json.loads(next(sub_pin.rglob("results.json")).read_text(encoding="utf-8"))
                        self.assertEqual(rep_pin["metadata"]["version_mode"], "pinned_mismatch")
                        self.assertEqual(rep_pin["metadata"]["observed_app_version"], "26.6.1")
                        self.assertEqual(rep_pin["metadata"]["android_release"], "")
                        self.assertEqual(observed_calls, [("quit",)])
                        observed_calls.clear()
                    # Exploratory drift grant sets policies.require_app_version = False.
                    cfg["policies"]["require_app_version"] = False
                    sub = out_root / node["id"]
                    sub.mkdir()
                    action_runner._bind_action_signature(app_cls, cfg["steps"][0])
                    rc = action_runner._execute(cfg, app_cls, cfg.get("native_session_defaults") or {}, SYNTH_UDID, sub, "", "")
                    self.assertEqual(rc, 0, msg=node["id"])
                    rep_file = next(sub.rglob("results.json"))
                    rep_raw = rep_file.read_text(encoding="utf-8")
                    self.assertNotIn(SYNTH_TEAM_ID, rep_raw)
                    rep = json.loads(rep_raw)
                    meta = rep["metadata"]
                    self.assertEqual(meta["platform"], "ios")
                    self.assertEqual(meta["device_os_version"], "26.6.1")
                    self.assertEqual(meta["device_os_version_source"], "ios_driver._ios_version")
                    self.assertEqual(meta["observed_app_version"], "26.6.1")
                    self.assertEqual(meta["observed_app_version_source"], "ios_driver.get_app_version")
                    self.assertTrue(meta["observed_at_utc"])
                    self.assertEqual(meta["supported_version"], "26.2")
                    self.assertEqual(meta["version_mode"], "exploratory_drifted")
                    self.assertEqual(meta["android_release"], "")

        self.assertIn(("safari_visit", "https://example.com/smoke"), observed_calls)
        self.assertIn(("maps_search", "Enderby"), observed_calls)
        dir_calls = [c for c in observed_calls if c[0] == "maps_directions"]
        self.assertEqual(len(dir_calls), 1)
        self.assertEqual(dir_calls[0][1], "Warwick")
        self.assertIs(dir_calls[0][2], tt_cls.CAR)
        # Also verify coercion directly against real pumapy AppleMaps.get_directions when installed.
        try:
            from puma.apps.ios.apple_maps.apple_maps import AppleMaps as RealAppleMaps, TransportType as _RealTT
            for raw_mode, expected_member in (("CAR", _RealTT.CAR), ("WALK", _RealTT.WALK), ("TRANSIT", _RealTT.TRANSIT), ("BIKE", _RealTT.BIKE)):
                coerced = action_runner._coerce_enum_arguments(
                    RealAppleMaps,
                    {"action": "get_directions", "arguments": {"search_string": "Warwick", "transport_type": raw_mode}},
                )
                self.assertIs(coerced["arguments"]["transport_type"], expected_member)
        except ImportError:
            pass

        # Verify get_app_version failure falls back to "" (never pinned "26.2") and scrubs Team IDs.
        class _FailingVerApp(_FakeSafariApp):
            def __init__(self, device, appium_server="", desired_capabilities=None) -> None:
                self.driver = _FakeIOSDriver(raise_ver=True)
                self.app_popups = []
                self.states = []

        with mock.patch.object(action_catalog, "definitions", return_value=defs):
            cfg_fv = compiler.compile_node_config(nodes[0], scn, dev_map, 4, include_ios_signing_env=False)
        with tempfile.TemporaryDirectory(prefix="puma-ios-fv-") as td:
            sub = Path(td)
            rc = action_runner._execute(cfg_fv, _FailingVerApp, {}, SYNTH_UDID, sub, "", "")
            self.assertEqual(rc, 0)
            rep = json.loads(next(sub.rglob("results.json")).read_text(encoding="utf-8"))
            self.assertEqual(rep["metadata"]["observed_app_version"], "")
            self.assertEqual(rep["metadata"]["observed_app_version_source"], "error:RuntimeError")
            self.assertEqual(rep["metadata"]["android_release"], "")
            self.assertEqual(rep["metadata"]["version_mode"], "version_unavailable")

    def test_ios_disconnect_and_cancel_leave_uncertain_or_cancelled_without_replay(self) -> None:
        attempts = {"disconnect": 0, "cancel": 0}

        class _FakeRemote:
            capabilities = {"platformVersion": "26.6.1"}
            page_source = "<XCUIElementTypeApplication />"

            def quit(self) -> None:
                pass

        class _FakeIOSDriver:
            def __init__(self) -> None:
                self.driver = _FakeRemote()

            def _ios_version(self) -> str:
                return "26.6.1"

            def get_app_version(self) -> str:
                return "26.6.1"

        class _DisconnectApp:
            def __init__(self, device, appium_server="", **_kw) -> None:
                self.driver = _FakeIOSDriver()
                self.app_popups = []
                self.states = []

            def visit_url_new_tab(self, url_string: str) -> None:
                attempts["disconnect"] += 1
                raise ConnectionResetError(f"WDA dropped during navigate (team={SYNTH_TEAM_ID})")

        base_cfg = {
            "id": "ios_safari",
            "name": "Safari",
            "platform": "ios",
            "package": "com.apple.mobilesafari",
            "version": "26.2",
            "revision": 1,
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "appium": "http://127.0.0.1:4723",
            "research": str(REPO_ROOT),
            "workbench_dir": str(REPO_ROOT),
            "policies": {"require_app_version": False, "interruption_policy": {}},
            "steps": [{
                "action": "visit_url_new_tab",
                "label": "Open URL",
                "arguments": {"url_string": "https://example.com/"},
                "expected": "Opened",
                "check": "manual",
                "target": "",
                "screenshot": False,
            }],
        }

        with mock.patch.dict(os.environ, {"PUMA_IOS_XCODE_ORG_ID": SYNTH_TEAM_ID}, clear=False), tempfile.TemporaryDirectory() as td:
            sub_disc = Path(td) / "disc"
            sub_disc.mkdir()
            rc_disc = action_runner._execute(base_cfg, _DisconnectApp, {}, SYNTH_UDID, sub_disc, "", "")
            self.assertEqual(rc_disc, 1)
            self.assertEqual(attempts["disconnect"], 1)
            raw_disc = next(sub_disc.rglob("results.json")).read_text(encoding="utf-8")
            self.assertNotIn(SYNTH_TEAM_ID, raw_disc)
            row_disc = next(iter(json.loads(raw_disc)["scenarios"].values()))
            self.assertEqual(row_disc["outcome_status"], "uncertain_outcome")
            self.assertIs(row_disc["retry_eligible"], False)

            # Cancel before activity admission leaves cancelled without executing the step.
            class _CancelApp(_DisconnectApp):
                def visit_url_new_tab(self, url_string: str) -> None:
                    attempts["cancel"] += 1

            sub_can = Path(td) / "cancel"
            sub_can.mkdir()
            (sub_can / ".cancel").write_text("cancelled", encoding="utf-8")
            rc_can = action_runner._execute(base_cfg, _CancelApp, {}, SYNTH_UDID, sub_can, "", "")
            self.assertEqual(rc_can, 2)
            self.assertEqual(attempts["cancel"], 0)
            row_can = next(iter(json.loads(next(sub_can.rglob("results.json")).read_text(encoding="utf-8"))["scenarios"].values()))
            self.assertEqual(row_can["outcome_status"], "cancelled")
            self.assertIs(row_can["retry_eligible"], False)


class TestExecutorIosFlagGating(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_wb(self)
        _seed_device("dev-ios-exec", SYNTH_UDID, "DFU Phone 6", platform="ios", os_version="26.6.1")
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO device_identifier_aliases
                   (id, device_id, alias_type, alias_value, confirmed, first_seen, last_seen, notes)
                   VALUES (?, ?, 'hardware_serial', ?, 1, '2026-12-31T09:00:00Z', '2026-12-31T09:00:00Z', 'synth')""",
                ("alias-ios-1", "dev-ios-exec", SYNTH_UDID),
            )

    def _base_ios_cfg(self, *, device_id: str = "dev-ios-exec", action: str = "visit_url_new_tab") -> dict:
        return {
            "id": "ios_safari",
            "name": "Safari",
            "platform": "ios",
            "package": "com.apple.mobilesafari",
            "version": "26.2",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "device_id": device_id,
            "direct_local_run": True,
            "appium": "http://127.0.0.1:4723",
            "attempt_id": "att-ios-1",
            "owned_plan_dispatch": {"run": "srun-1", "digest": "a" * 64},
            "provenance": {"scenario_run_id": "srun-1", "configuration_snapshot": {"device_id": device_id, "platform": "ios"}},
            "steps": [{"action": action, "arguments": {"url_string": "https://example.com/"}}],
        }

    def _ios_defs(self) -> dict:
        return {
            "ios_safari": {
                "id": "ios_safari",
                "platform": "ios",
                "executable_on_host": True,
                "actions": [{"id": "visit_url_new_tab", "label": "Visit URL new tab"}],
                "unresolved_actions": ["unsupported_action"],
            }
        }

    def test_executor_appends_allow_ios_execution_only_when_authorized_on_darwin(self) -> None:
        captured_cmds: list[list[str]] = []
        captured_locks: list[list[str]] = []

        class _FakeProc:
            def poll(self) -> int:
                return 0

            def wait(self, timeout: float | None = None) -> int:
                return 0

        def _fake_claim(names, **_kw):
            captured_locks.append(list(names))
            return contextlib.nullcontext()

        with tempfile.TemporaryDirectory(prefix="puma-exec-ios-") as td:
            out_dir = Path(td) / "node"
            cfg = self._base_ios_cfg()
            with mock.patch.object(executor.sys, "platform", "darwin"), mock.patch.object(
                action_catalog, "definitions", return_value=self._ios_defs()
            ), mock.patch(
                "puma_canvas.normal_owned_dispatch.check", return_value="ok"
            ), mock.patch(
                "puma_canvas.test_device_registry.require_current_pledge", return_value=1
            ), mock.patch(
                "puma_canvas.normal_lifecycle.begin", return_value=[]
            ), mock.patch(
                "puma_canvas.normal_lifecycle.finish"
            ), mock.patch(
                "puma_canvas.normal_lifecycle.retire_direct_marker", return_value=True
            ), mock.patch.object(
                executor, "claim_devices", side_effect=_fake_claim
            ), mock.patch.object(
                executor.subprocess, "Popen", side_effect=lambda cmd, **_kw: (captured_cmds.append(list(cmd)), _FakeProc())[1]
            ):
                res = executor._default_node_executor(cfg, SYNTH_UDID, out_dir, 60, threading.Event())

        self.assertEqual(res.exit_code, 0)
        self.assertEqual(len(captured_cmds), 1)
        self.assertIn("--allow-ios-execution", captured_cmds[0])
        self.assertEqual(captured_cmds[0][0], str(wb.PYTHON))
        self.assertTrue(any("PUMA-IOS-WDA-PORT-" in nm for group in captured_locks for nm in group))
        self.assertFalse(any("PUMA-UIA2-PORT-" in nm for group in captured_locks for nm in group))

    def test_executor_rejects_forged_flag_non_darwin_missing_approval_wrong_device_and_unsupported_action(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-exec-rej-") as td:
            out_dir = Path(td) / "node"

            # 1. Non-Darwin rejected even with forged config["allow_ios_execution"] = True.
            forged = {**self._base_ios_cfg(), "allow_ios_execution": True}
            with mock.patch.object(executor.sys, "platform", "win32"), mock.patch.object(
                action_catalog, "definitions", return_value=self._ios_defs()
            ), mock.patch(
                "puma_canvas.normal_owned_dispatch.check", return_value="ok"
            ), mock.patch(
                "puma_canvas.test_device_registry.require_current_pledge", return_value=1
            ), mock.patch.object(
                executor.subprocess, "Popen", side_effect=AssertionError("Must not spawn")
            ):
                with self.assertRaises(PermissionError):
                    executor._default_node_executor(forged, SYNTH_UDID, out_dir, 60, threading.Event())

            # 2. Missing owned_dispatch approval rejected on Darwin even with forged config flag.
            no_approval = {**self._base_ios_cfg(), "direct_local_run": False, "allow_ios_execution": True}
            with mock.patch.object(executor.sys, "platform", "darwin"), mock.patch.object(
                wb, "require_qualified_physical_transport", return_value=None
            ), mock.patch.object(
                action_catalog, "definitions", return_value=self._ios_defs()
            ), mock.patch(
                "puma_canvas.test_device_registry.require_current_pledge", return_value=1
            ), mock.patch.object(
                executor.subprocess, "Popen", side_effect=AssertionError("Must not spawn")
            ):
                with self.assertRaises(PermissionError):
                    executor._default_node_executor(no_approval, SYNTH_UDID, out_dir, 60, threading.Event())

            # 3. Wrong serial/UDID rejected.
            with mock.patch.object(executor.sys, "platform", "darwin"), mock.patch.object(
                action_catalog, "definitions", return_value=self._ios_defs()
            ), mock.patch(
                "puma_canvas.normal_owned_dispatch.check", return_value="ok"
            ), mock.patch(
                "puma_canvas.test_device_registry.require_current_pledge", return_value=1
            ), mock.patch.object(
                executor.subprocess, "Popen", side_effect=AssertionError("Must not spawn")
            ):
                with self.assertRaises(PermissionError):
                    executor._default_node_executor(self._base_ios_cfg(), "00008110-WRONG0000000000", out_dir, 60, threading.Event())

            # 4. Unsupported action rejected.
            with mock.patch.object(executor.sys, "platform", "darwin"), mock.patch.object(
                action_catalog, "definitions", return_value=self._ios_defs()
            ), mock.patch(
                "puma_canvas.normal_owned_dispatch.check", return_value="ok"
            ), mock.patch(
                "puma_canvas.test_device_registry.require_current_pledge", return_value=1
            ), mock.patch.object(
                executor.subprocess, "Popen", side_effect=AssertionError("Must not spawn")
            ):
                with self.assertRaises(PermissionError):
                    executor._default_node_executor(
                        self._base_ios_cfg(action="unsupported_action"),
                        SYNTH_UDID, out_dir, 60, threading.Event(),
                    )


class TestIosSmokeCompareCanvas(unittest.TestCase):
    def test_compare_canvas_invokes_local_helper_with_distinct_marker_and_honest_scope(self) -> None:
        captured: dict = {}

        def _fake_runner_main(cfg: dict) -> int:
            captured["cfg"] = cfg
            captured["argv"] = list(sys.argv)
            return 0

        ios_defs = {
            "ios_safari": {
                "id": "ios_safari",
                "name": "Safari",
                "package": "com.apple.mobilesafari",
                "platform": "ios",
                "version": "26.2",
                "module": "puma.apps.ios.safari.safari",
                "class_name": "Safari",
                "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
                "needs_journal": False,
                "requires_account": False,
                "session_fields": [],
                "actions": [{
                    "id": "visit_url_new_tab",
                    "label": "Visit URL new tab",
                    "fields": [{"name": "url_string", "kind": "url", "required": True, "label": "URL"}],
                }],
            }
        }

        class _FakeRawDriver:
            def quit(self) -> None:
                pass

        class _FakeSafari:
            def __init__(self, _udid: str, **_kw) -> None:
                self.driver = types.SimpleNamespace(driver=_FakeRawDriver())
                self.app_popups = []

            def visit_url_new_tab(self, _url: str) -> None:
                pass

        with tempfile.TemporaryDirectory(prefix="puma-smoke-cmp-") as td, mock.patch.object(
            action_catalog, "definitions", return_value=ios_defs
        ), mock.patch.object(
            action_runner, "main", side_effect=_fake_runner_main
        ):
            res = ios_smoke.run_safari_smoke(
                udid=SYNTH_UDID,
                url="http://127.0.0.1:8765/marker/PUMA-NATIVE001",
                run_marker="PUMA-NATIVE001",
                output_dir=Path(td) / "darwin_cmp",
                host_platform="darwin",
                compare_canvas=True,
                which_fn=lambda _n: "/usr/bin/fake",
                runner_fn=lambda _c, **_kw: types.SimpleNamespace(returncode=0, stdout="", stderr=""),
                appium_status_probe=lambda _u: {"reachable": True, "ready": True, "error": ""},
                safari_factory=_FakeSafari,
            )
            self.assertEqual(res["canvas"]["status"], "passed")
            self.assertEqual(res["canvas"]["comparison_mode"], "cli_canvas_runner_comparison")
            self.assertIs(res["canvas"]["browser_ui_acceptance"], False)
            self.assertTrue(res["canvas"]["run_marker"].startswith("PUMA-CANVAS-"))
            self.assertTrue(res["comparison"]["markers_distinct"])
            self.assertIn(res["canvas"]["run_marker"], captured["cfg"]["steps"][0]["arguments"]["url_string"])
            self.assertIn("--allow-ios-execution", captured["argv"])
            md = (Path(td) / "darwin_cmp" / "shareable" / "smoke_report.md").read_text(encoding="utf-8")
            self.assertIn("cli_canvas_runner_comparison", md)
            self.assertIn("browser_ui_acceptance = false", md)

            # Non-Darwin --compare-canvas stays honest pending_physical_hardware.
            res_win = ios_smoke.run_safari_smoke(
                udid=SYNTH_UDID,
                output_dir=Path(td) / "win_cmp",
                host_platform="win32",
                compare_canvas=True,
            )
            self.assertEqual(res_win["canvas"]["status"], "pending_physical_hardware")
            self.assertEqual(res_win["canvas"]["comparison_mode"], "cli_canvas_runner_comparison")
            self.assertIs(res_win["canvas"]["browser_ui_acceptance"], False)


class TestResultRecordingJournalExportParity(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_wb(self)
        _seed_device("dev-ios-p", SYNTH_UDID, "DFU Phone 6", platform="ios", os_version="26.6.1")
        _seed_device("dev-and-p", "ANDROID-SYNTH-001", "Pixel Lab 1", platform="android", os_version="15")

    def test_mixed_android_and_ios_unicode_blank_versions_and_team_id_scrubbing(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-rr-exp-") as td:
            run_dir = Path(td) / "WB-ios001"
            run_dir.mkdir()
            (run_dir / "results.json").write_text(json.dumps({
                "metadata": {
                    "run_id": "WB-ios001",
                    "app_id": "ios_apple_maps",
                    "app_package": "com.apple.Maps",
                    "platform": "ios",
                    "device_os_version": "26.6.1",
                    "device_os_version_source": "ios_driver._ios_version",
                    "observed_app_version": "26.6.1",
                    "observed_app_version_source": "ios_driver.get_app_version",
                    "observed_at_utc": "2026-12-31T09:10:00.000Z",
                    "supported_version": "26.2",
                    "android_release": "",
                    "version_mode": "exploratory_drifted",
                    "started_utc": "2026-12-31T09:10:00.000Z",
                    "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
                },
                "scenarios": {
                    "step-01-search_place": {
                        "action": "Search Café Zürich",
                        "status": "PASS",
                        "app_version": "26.6.1",
                        "parameters": {
                            "search_string": "Café Zürich",
                            "appium:xcodeOrgId": SYNTH_TEAM_ID,
                        },
                        "diagnostics": {
                            "exception_message": f"trace udid={SYNTH_UDID} team={SYNTH_TEAM_ID}",
                            "execution_stage": "activity_returned",
                            "outcome_status": "activity_returned",
                        },
                    }
                },
            }, ensure_ascii=False), encoding="utf-8")
            diag = result_recording._extract_step_diagnostics(
                run_dir / "results.json",
                {"id": "ios_apple_maps", "platform": "ios", "version": "26.2", "commit": "2692ddc896c624d12ea8f8c877948992375cb877"},
                {},
                "",
                120,
            )

        self.assertEqual(diag["platform"], "ios")
        self.assertEqual(diag["device_os_version"], "26.6.1")
        self.assertEqual(diag["device_os_version_source"], "ios_driver._ios_version")
        self.assertEqual(diag["observed_app_version"], "26.6.1")
        self.assertEqual(diag["observed_app_version_source"], "ios_driver.get_app_version")
        self.assertEqual(diag["observed_at_utc"], "2026-12-31T09:10:00.000Z")
        self.assertEqual(diag["android_release"], "")
        self.assertNotIn(SYNTH_TEAM_ID, json.dumps(diag))

        with mock.patch.dict(os.environ, {"PUMA_IOS_XCODE_ORG_ID": SYNTH_TEAM_ID}, clear=False):
            # 1. iOS drifted entry with Unicode and Team ID in params
            journal_store.record_automated_action(
                device_id="dev-ios-p",
                action_id="ios_apple_maps.search_place",
                intended_activity="Search Café Zürich — São Paulo",
                app_id="ios_apple_maps",
                app_name="Apple Maps",
                device_platform=diag["platform"],
                device_os_version=diag["device_os_version"],
                device_os_version_source=diag["device_os_version_source"],
                observed_app_version=diag["observed_app_version"],
                observed_app_version_source=diag["observed_app_version_source"],
                observed_at_utc=diag["observed_at_utc"],
                android_release="SHOULD-BE-BLANKED",
                parameters={"search_string": "Café Zürich", "note": f"udid={SYNTH_UDID} team={SYNTH_TEAM_ID}", "xcodeOrgId": SYNTH_TEAM_ID},
                state="returned",
                payload_sha256="1" * 64,
            )
            # 2. iOS blank-version entry
            journal_store.record_automated_action(
                device_id="dev-ios-p",
                action_id="ios_safari.visit_url_new_tab",
                intended_activity="Visit blank version",
                app_id="ios_safari",
                app_name="Safari",
                device_platform="ios",
                device_os_version="",
                observed_app_version="",
                observed_app_version_source="unavailable",
                state="uncertain",
                payload_sha256="2" * 64,
            )
            # 3. Android companion entry
            journal_store.record_automated_action(
                device_id="dev-and-p",
                action_id="google_maps.search_place",
                intended_activity="Search Enderby",
                app_id="google_maps",
                app_name="Google Maps",
                device_platform="android",
                device_os_version="15",
                device_os_version_source="adb_getprop_release",
                observed_app_version="26.47.00",
                observed_app_version_source="adb_dumpsys_package",
                observed_at_utc="2026-12-31T09:11:00.000Z",
                android_release="15",
                state="returned",
                payload_sha256="3" * 64,
            )

            _, _, csv_raw = export.export_journal_bundle(scope="all_phones", formats=["csv"], tz_name="UTC")
            _, _, xlsx_raw = export.export_journal_bundle(scope="all_phones", formats=["xlsx"], tz_name="UTC")
            _, _, jsonld_raw = export.export_journal_bundle(scope="all_phones", formats=["jsonld"], tz_name="UTC")

        for blob in (csv_raw.decode("utf-8-sig"), jsonld_raw.decode("utf-8")):
            self.assertNotIn(SYNTH_TEAM_ID, blob)
            self.assertNotIn(SYNTH_UDID, blob)
            self.assertIn("Café Zürich", blob)

        csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
        csv_by_sha = {dict(zip(csv_rows[0], r))["Payload SHA-256"]: dict(zip(csv_rows[0], r)) for r in csv_rows[1:]}

        book = load_workbook(io.BytesIO(xlsx_raw), data_only=True)
        ws = book["Journal Activities"]
        hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
        xlsx_by_sha = {}
        xlsx_blob = []
        for r_idx in range(5, ws.max_row + 1):
            if ws.cell(r_idx, 1).value is None:
                continue
            rmap = {hdrs[i]: ws.cell(r_idx, i + 1).value for i in range(len(hdrs))}
            xlsx_by_sha[rmap["Payload SHA-256"]] = rmap
            xlsx_blob.append(json.dumps(rmap, ensure_ascii=False, default=str))
        self.assertNotIn(SYNTH_TEAM_ID, "\n".join(xlsx_blob))
        self.assertNotIn(SYNTH_UDID, "\n".join(xlsx_blob))

        ld = json.loads(jsonld_raw.decode("utf-8"))
        ld_by_sha = {
            n["puma:payloadSha256"]: n
            for n in ld["@graph"]
            if isinstance(n.get("@type"), list) and "case-investigation:InvestigativeAction" in n["@type"]
        }

        ios_sha = "1" * 64
        blank_sha = "2" * 64
        and_sha = "3" * 64

        self.assertEqual(csv_by_sha[ios_sha]["Platform"], "ios")
        self.assertEqual(csv_by_sha[ios_sha]["Device OS Version"], "26.6.1")
        self.assertEqual(csv_by_sha[ios_sha]["Device OS Version Source"], "ios_driver._ios_version")
        self.assertEqual(csv_by_sha[ios_sha]["Observed App Version"], "26.6.1")
        self.assertEqual(csv_by_sha[ios_sha]["Observed App Version Source"], "ios_driver.get_app_version")
        self.assertEqual(csv_by_sha[ios_sha]["Observed At (UTC)"], "2026-12-31T09:10:00.000Z")
        self.assertEqual(csv_by_sha[ios_sha]["Android Release"], "")
        self.assertEqual(xlsx_by_sha[ios_sha]["Android Release"] or "", "")
        self.assertEqual(xlsx_by_sha[ios_sha]["Observed App Version"], "26.6.1")
        self.assertEqual(ld_by_sha[ios_sha]["puma:observedAppVersion"], "26.6.1")
        self.assertEqual(ld_by_sha[ios_sha]["puma:androidRelease"], "")

        self.assertEqual(csv_by_sha[blank_sha]["Observed App Version"], "")
        self.assertEqual(csv_by_sha[blank_sha]["Observed App Version Source"], "unavailable")
        self.assertEqual(ld_by_sha[blank_sha]["puma:androidRelease"], "")

        self.assertEqual(csv_by_sha[and_sha]["Platform"], "android")
        self.assertEqual(csv_by_sha[and_sha]["Android Release"], "15")
        self.assertEqual(xlsx_by_sha[and_sha]["Android Release"], "15")


if __name__ == "__main__":
    unittest.main()
