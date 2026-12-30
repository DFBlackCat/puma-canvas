"""Unit tests for action_runner iOS gates, ios_smoke harness, and capability_model."""

from __future__ import annotations

import ast
import hashlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_runner
from puma_canvas import capability_model, ios_smoke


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


class TestActionRunnerIosFixes(unittest.TestCase):
    def test_harden_puma_popups_quarantines_ios_and_app_popup_click_buttons_preserves_android(self) -> None:
        class _FakePopup:
            def __init__(self, recognize_xpaths=None, dismiss_xpaths=None, click_buttons=None) -> None:
                self.recognize_xpaths = recognize_xpaths or []
                self.dismiss_xpaths = dismiss_xpaths or []
                self.click_buttons = click_buttons or []

        android_allow = _FakePopup(
            recognize_xpaths=["//android.widget.Button[@resource-id='com.android.permissioncontroller:id/permission_allow_button']"]
        )
        android_update = _FakePopup(
            recognize_xpaths=["//android.widget.ImageView[@content-desc='Dismiss update dialog']"]
        )
        ios_allow = _FakePopup(
            click_buttons=["Allow While Using App", "Allow Full Access", "Allow", "OK"]
        )
        ios_dictation = _FakePopup(click_buttons=["Not Now"])

        app_ios_ok = _FakePopup(click_buttons=["OK"])
        app_ios_allow = _FakePopup(click_buttons=["Allow"])
        app_ios_while = _FakePopup(click_buttons=["Allow While Using App"])
        app_ios_full = _FakePopup(click_buttons=["Allow Full Access"])
        app_safari_benign = _FakePopup(
            recognize_xpaths=["//XCUIElementTypeButton[@name='Close']"],
            dismiss_xpaths=["//XCUIElementTypeButton[@name='Close']"],
        )
        app_android_lookup = _FakePopup(
            recognize_xpaths=["//android.widget.TextView[@resource-id='org.example:id/bookmark_token']"]
        )

        fake_ph = types.ModuleType("puma.state_graph.popup_handler")
        fake_ph.known_android_popups = [android_update, android_allow]
        fake_ph.known_ios_popups = [ios_allow, ios_dictation]

        fake_app = types.SimpleNamespace(
            app_popups=[
                app_ios_ok,
                app_ios_allow,
                app_ios_while,
                app_ios_full,
                app_safari_benign,
                app_android_lookup,
            ]
        )

        fake_puma = types.ModuleType("puma")
        fake_sg = types.ModuleType("puma.state_graph")
        with mock.patch.dict(
            sys.modules,
            {
                "puma": fake_puma,
                "puma.state_graph": fake_sg,
                "puma.state_graph.popup_handler": fake_ph,
            },
        ):
            quarantined = action_runner._harden_puma_popups(fake_app)

        self.assertEqual(fake_ph.known_android_popups, [android_update])
        self.assertEqual(fake_ph.known_ios_popups, [ios_dictation])
        self.assertEqual(fake_app.app_popups, [app_safari_benign, app_android_lookup])
        self.assertEqual(len(quarantined), 6)
        self.assertTrue(any(item.startswith("known_android_popups:") for item in quarantined))
        self.assertTrue(any(item.startswith("known_ios_popups:") for item in quarantined))
        self.assertEqual(sum(1 for item in quarantined if item.startswith("app_popup:")), 4)

    def test_harden_puma_popups_with_real_pinned_module_restored(self) -> None:
        import importlib
        try:
            import puma.state_graph.popup_handler as ph
        except ImportError:
            self.skipTest("Pinned puma package is not importable in this environment.")

        orig_android = list(ph.known_android_popups)
        orig_ios = list(ph.known_ios_popups)
        try:
            # Ensure order-independence if an earlier test mutated module-global popup lists.
            if all("Allow" not in (getattr(h, "click_buttons", None) or []) for h in ph.known_ios_popups):
                ph = importlib.reload(ph)
            fake_app = types.SimpleNamespace(
                app_popups=[
                    ph.IOSAlertHandler(recognize_buttons=["Don’t Allow"], click_buttons=["OK"]),
                    ph.simple_popup_handler("//XCUIElementTypeButton[@name='Continue']"),
                ]
            )
            quarantined = action_runner._harden_puma_popups(fake_app)
            self.assertTrue(any("known_ios_popups:" in q for q in quarantined))
            self.assertTrue(any("app_popup:" in q for q in quarantined))
            self.assertTrue(
                all("Allow" not in (getattr(h, "click_buttons", None) or []) for h in ph.known_ios_popups)
            )
            self.assertEqual(len(fake_app.app_popups), 1)
            self.assertTrue(any(getattr(h, "click_buttons", None) == ["Not Now"] for h in ph.known_ios_popups))
        finally:
            ph.known_android_popups[:] = orig_android
            ph.known_ios_popups[:] = orig_ios

    def test_execute_propagates_platform_to_interruption_controller_context(self) -> None:
        captured_contexts: list[dict] = []
        orig_ctrl = action_runner._InterruptionController

        class _CapturingController(orig_ctrl):
            def __init__(self, policy, output_dir=None, **kwargs) -> None:
                captured_contexts.append(dict(kwargs.get("context") or {}))
                super().__init__(policy, output_dir, **kwargs)

        class _FakeRemote:
            current_package = "com.apple.mobilesafari"
            page_source = "<XCUIElementTypeApplication />"

            def quit(self) -> None:
                pass

        class _FakeApp:
            def __init__(self, device, appium_server="", **_kw) -> None:
                self.driver = _FakeRemote()
                self.app_popups = []
                self.states = []

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            out_dir.mkdir()
            for raw_plat, expected in (("iOS", "ios"), ("ios", "ios"), (None, "android"), ("  ANDROID ", "android")):
                cfg = {
                    "id": "ios_safari" if expected == "ios" else "google_chrome",
                    "name": "Safari" if expected == "ios" else "Chrome",
                    "package": "com.apple.mobilesafari" if expected == "ios" else "com.android.chrome",
                    "version": "26.2" if expected == "ios" else "157.0.8103.80",
                    "revision": "rev-1",
                    "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
                    "appium": "http://127.0.0.1:4723",
                    "research": str(tmp),
                    "workbench_dir": str(REPO_ROOT),
                    "steps": [],
                    "policies": {"interruption_policy": {}},
                }
                if raw_plat is not None:
                    cfg["platform"] = raw_plat
                with mock.patch.object(action_runner, "_InterruptionController", _CapturingController), mock.patch.object(
                    action_runner, "_harden_puma_popups", return_value=[]
                ), mock.patch.object(action_runner, "_harden_nested_actions", return_value=[]):
                    rc = action_runner._execute(cfg, _FakeApp, {}, "TEST-UDID", out_dir, "26.2", "26.6.1")
                self.assertEqual(rc, 0)
                self.assertEqual(captured_contexts[-1]["platform"], expected)

    def test_ios_main_gate_non_darwin_and_darwin_prerequisites(self) -> None:
        cfg = {
            "id": "ios_safari",
            "name": "Safari",
            "platform": "ios",
            "package": "com.apple.mobilesafari",
            "version": "26.2",
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "appium": "http://127.0.0.1:4723",
            "research": str(REPO_ROOT),
            "steps": [],
        }

        # Non-Darwin refusal mentions macOS, Xcode, and WebDriverAgent.
        with mock.patch.object(action_runner.sys, "platform", "win32"):
            blockers = action_runner._ios_execution_blockers(cfg, allow_ios_execution=True)
        self.assertEqual(len(blockers), 1)
        self.assertIn("macOS", blockers[0])
        self.assertIn("Xcode", blockers[0])
        self.assertIn("WebDriverAgent", blockers[0])

        # Verify CLI exits with code 2 on non-Darwin outside --validate.
        fake_args = types.SimpleNamespace(
            validate=False,
            device="00008110-SYNTHETIC",
            output=REPO_ROOT,
            research_root=REPO_ROOT,
            confirm_synthetic=True,
            allow_ios_execution=False,
        )
        with mock.patch.object(action_runner.sys, "platform", "win32"), mock.patch(
            "argparse.ArgumentParser.parse_args", return_value=fake_args
        ):
            with self.assertRaises(SystemExit) as exc:
                action_runner.main(cfg)
            self.assertEqual(exc.exception.code, 2)

        # Mocked Darwin missing xcrun, xcodebuild, Appium, and --allow-ios-execution.
        with mock.patch.object(action_runner.sys, "platform", "darwin"), mock.patch.object(
            action_runner.shutil, "which", return_value=None
        ), mock.patch("urllib.request.urlopen", side_effect=OSError("connection refused")):
            darwin_blockers = action_runner._ios_execution_blockers(cfg, allow_ios_execution=False)
        joined = " ".join(darwin_blockers)
        self.assertIn("xcrun", joined)
        self.assertIn("xcodebuild", joined)
        self.assertIn("Appium", joined)
        self.assertIn("--allow-ios-execution", joined)

        # Mocked Darwin ready but missing explicit --allow-ios-execution.
        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *_a):
                return False

            def read(self) -> bytes:
                return json.dumps({"value": {"ready": True}}).encode("utf-8")

        with mock.patch.object(action_runner.sys, "platform", "darwin"), mock.patch.object(
            action_runner.shutil, "which", return_value="/usr/bin/tool"
        ), mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
            flag_only = action_runner._ios_execution_blockers(cfg, allow_ios_execution=False)
            all_clear = action_runner._ios_execution_blockers(cfg, allow_ios_execution=True)
        self.assertEqual(len(flag_only), 1)
        self.assertIn("--allow-ios-execution", flag_only[0])
        self.assertEqual(all_clear, [])

    def test_main_skips_adb_preflight_on_qualified_darwin_ios(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-fg004-") as td:
            cfg = {
                "id": "safari",
                "name": "Safari",
                "platform": "ios",
                "version": "26.2",
                "package": "com.apple.mobilesafari",
                "appium": "http://127.0.0.1:4723",
                "research": str(REPO_ROOT),
                "commit": "a" * 40,
                "session": {},
                "bundle_path": td,
                "module": "fake_safari_mod",
                "class_name": "Safari",
                "steps": [{"action": "visit_url_new_tab", "arguments": {"url_string": "https://example.test/"}}],
                "policies": {"require_app_version": False},
            }
            fake_args = types.SimpleNamespace(
                validate=False,
                device="00008110-0000000000000001",
                output=Path(td),
                research_root=REPO_ROOT,
                confirm_synthetic=True,
                allow_ios_execution=True,
            )

            class _FakeSafari:
                def __init__(self, device_udid, appium_server=None, **_kwargs):
                    self.device_udid = device_udid

                def visit_url_new_tab(self, url_string):
                    return None

            import contextlib
            fake_mod = types.SimpleNamespace(Safari=_FakeSafari)
            with mock.patch.dict(sys.modules, {"fake_safari_mod": fake_mod}), \
                 mock.patch.object(action_runner.sys, "platform", "darwin"), \
                 mock.patch.object(action_runner, "_ios_execution_blockers", return_value=[]), \
                 mock.patch("device_ownership.require_qualified_physical_transport"), \
                 mock.patch("puma_canvas.test_device_registry.require_current_pledge"), \
                 mock.patch("workbench.transaction", return_value=contextlib.nullcontext()), \
                 mock.patch.object(action_runner.subprocess, "check_output", side_effect=AssertionError("ADB must not run for iOS")) as mock_adb, \
                 mock.patch.object(action_runner, "_execute", return_value=0) as mock_exec, \
                 mock.patch.object(action_runner, "_copy_native_gtl"), \
                 mock.patch("argparse.ArgumentParser.parse_args", return_value=fake_args):
                rc = action_runner.main(cfg)
            self.assertEqual(rc, 0)
            mock_adb.assert_not_called()
            mock_exec.assert_called_once()


class TestIosSmokeHarness(unittest.TestCase):
    def test_pure_stdlib_top_level_imports(self) -> None:
        imports = _top_level_imports(REPO_ROOT / "puma_canvas" / "ios_smoke.py")
        stdlib = set(sys.stdlib_module_names)
        self.assertTrue(imports.issubset(stdlib), f"Non-stdlib top-level imports: {imports - stdlib}")

    def test_non_darwin_returns_pending_physical_hardware(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = ios_smoke.run_safari_smoke(
                udid="00008110-0000000000000001",
                url="https://example.com/",
                output_dir=tmp,
                host_platform="win32",
            )
            self.assertEqual(res["status"], "pending_physical_hardware")
            self.assertEqual(res["execution_mode"], "pending_physical_hardware")
            self.assertEqual(res["divergence_classification"], "pending_physical_hardware")
            self.assertTrue(res["operator_steps"])
            result_file = Path(tmp) / "smoke_result.json"
            self.assertTrue(result_file.is_file())
            self.assertTrue((Path(tmp) / "smoke.log").is_file())
            loaded = json.loads(result_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["status"], "pending_physical_hardware")
            self.assertNotIn("00008110-0000000000000001", json.dumps(loaded))

    def test_mocked_darwin_missing_prerequisites_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = ios_smoke.run_safari_smoke(
                udid="00008110-0000000000000002",
                url="https://example.com/",
                output_dir=tmp,
                host_platform="darwin",
                which_fn=lambda _name: None,
                appium_status_probe=lambda _url: {"reachable": False, "ready": False, "error": "refused"},
            )
            self.assertEqual(res["status"], "blocked_prerequisites")
            self.assertEqual(res["divergence_classification"], "native_failure_upstream_or_env")
            joined = " ".join(res["blockers"])
            self.assertIn("xcrun", joined)
            self.assertIn("xcodebuild", joined)
            self.assertIn("Appium", joined)

    def test_mocked_darwin_safari_success_and_clean_teardown(self) -> None:
        calls: list[tuple] = []
        png_bytes = b"\x89PNG\r\n\x1a\nsynthetic"

        class _FakeRawDriver:
            def quit(self) -> None:
                calls.append(("quit",))

            def get_screenshot_as_png(self) -> bytes:
                return png_bytes

        class _FakeInnerDriver:
            def __init__(self) -> None:
                self.driver = _FakeRawDriver()

            def _device_info(self) -> dict:
                return {
                    "isSimulator": False,
                    "lockdownInfo": {"ProductVersion": "26.6.1", "ProductType": "iPhone16,1"},
                }

            def get_app_version(self, bundle_id: str) -> str:
                calls.append(("get_app_version", bundle_id))
                return "26.6.1"

        class _FakeAllowPopup:
            click_buttons = ["Allow While Using App", "OK"]

        class _FakeSafari:
            def __init__(self, udid: str, *, appium_server: str, desired_capabilities: dict) -> None:
                calls.append(("init", udid, appium_server, dict(desired_capabilities)))
                self.driver = _FakeInnerDriver()
                self.app_popups = [_FakeAllowPopup()]

            def visit_url_new_tab(self, url_string: str) -> None:
                calls.append(("visit_url_new_tab", url_string))

        fake_pd = types.ModuleType("puma.state_graph.puma_driver")
        setattr(fake_pd, "__drivers", {"http://127.0.0.1:4723$00008110-SYNTH-UDID": object()})

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            sys.modules, {"puma.state_graph.puma_driver": fake_pd}
        ):
            res = ios_smoke.run_safari_smoke(
                udid="00008110-SYNTH-UDID",
                url="https://example.com/smoke",
                output_dir=tmp,
                host_platform="darwin",
                xcode_org_id="TEAM123456",
                xcode_signing_id="Apple Development",
                updated_wda_bundle_id="com.example.WebDriverAgentRunner",
                which_fn=lambda _name: "/usr/bin/fake",
                runner_fn=lambda cmd, **_kw: types.SimpleNamespace(
                    returncode=0,
                    stdout='{"xcuitest": {"version": "9.1.0"}}' if "driver" in cmd else "Xcode 26.2",
                    stderr="",
                ),
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=_FakeSafari,
                compare_canvas=True,
                canvas_runner=lambda _ctx: {"status": "passed"},
            )

        self.assertEqual(res["status"], "passed")
        self.assertEqual(res["execution_mode"], "physical")
        self.assertEqual(res["device"]["ios_version"], "26.6.1")
        self.assertEqual(res["native"]["teardown_status"], "quit_ok")
        self.assertEqual(res["divergence_classification"], "both_passed")
        self.assertTrue(res["native"]["quarantined_popups"])
        self.assertEqual(getattr(fake_pd, "__drivers"), {})
        self.assertEqual(
            calls[0],
            (
                "init",
                "00008110-SYNTH-UDID",
                "http://127.0.0.1:4723",
                {
                    "appium:udid": "00008110-SYNTH-UDID",
                    "appium:xcodeOrgId": "TEAM123456",
                    "appium:xcodeSigningId": "Apple Development",
                    "appium:updatedWDABundleId": "com.example.WebDriverAgentRunner",
                },
            ),
        )
        self.assertIn(("visit_url_new_tab", "https://example.com/smoke"), calls)
        self.assertIn(("quit",), calls)
        shots = res["artifacts"]["screenshots"]
        self.assertEqual(len(shots), 1)
        self.assertEqual(shots[0]["sha256"], hashlib.sha256(png_bytes).hexdigest())

    def test_mocked_darwin_safari_failure_still_quits_session(self) -> None:
        quit_called = []

        class _FakeRawDriver:
            def quit(self) -> None:
                quit_called.append(True)

        class _FakeSafari:
            def __init__(self, udid: str, **_kw) -> None:
                self.driver = types.SimpleNamespace(driver=_FakeRawDriver())
                self.app_popups = []

            def visit_url_new_tab(self, _url: str) -> None:
                raise RuntimeError("address bar missing")

        with tempfile.TemporaryDirectory() as tmp:
            res = ios_smoke.run_safari_smoke(
                udid="00008110-FAIL-UDID",
                url="https://example.com/",
                output_dir=tmp,
                host_platform="darwin",
                which_fn=lambda _name: "/usr/bin/fake",
                runner_fn=lambda _cmd, **_kw: types.SimpleNamespace(returncode=0, stdout="", stderr=""),
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=_FakeSafari,
            )
        self.assertEqual(res["status"], "failed")
        self.assertEqual(res["native"]["teardown_status"], "quit_ok")
        self.assertEqual(quit_called, [True])
        self.assertEqual(res["divergence_classification"], "native_failure_upstream_or_env")

    def test_compare_native_and_canvas_classifications(self) -> None:
        both = ios_smoke.compare_native_and_canvas({"status": "passed"}, {"status": "passed"})
        self.assertEqual(both["divergence_classification"], "both_passed")

        native_fail = ios_smoke.compare_native_and_canvas({"status": "failed"}, {"status": "failed"})
        self.assertEqual(native_fail["divergence_classification"], "native_failure_upstream_or_env")

        native_fail_canvas_ok = ios_smoke.compare_native_and_canvas({"status": "failed"}, {"status": "passed"})
        self.assertEqual(native_fail_canvas_ok["divergence_classification"], "native_failure_upstream_or_env")

        canvas_defect = ios_smoke.compare_native_and_canvas({"status": "passed"}, {"status": "failed"})
        self.assertEqual(canvas_defect["divergence_classification"], "canvas_adapter_defect")

        pending = ios_smoke.compare_native_and_canvas({"status": "pending_physical_hardware"}, None)
        self.assertEqual(pending["divergence_classification"], "pending_physical_hardware")


class TestCapabilityModel(unittest.TestCase):
    def test_pure_stdlib_top_level_imports(self) -> None:
        imports = _top_level_imports(REPO_ROOT / "puma_canvas" / "capability_model.py")
        stdlib = set(sys.stdlib_module_names)
        self.assertTrue(imports.issubset(stdlib), f"Non-stdlib top-level imports: {imports - stdlib}")

    def test_three_layer_separation_and_honest_non_parity(self) -> None:
        model = capability_model.describe_capability_model()
        self.assertEqual(model["pinned_upstream"]["version"], "7.1.0")
        self.assertIn("1_intents", model["layers"])
        self.assertIn("2_platform_bindings", model["layers"])
        self.assertIn("3_preflight_contract", model["layers"])

        bindings = model["layers"]["2_platform_bindings"]
        # Safari and Chrome both expose 6 @action methods, with distinct private/bookmark semantics.
        self.assertEqual(bindings["browser.visit_url"]["ios"]["app_action_count"], 6)
        self.assertEqual(bindings["browser.visit_url"]["android"]["app_action_count"], 6)
        self.assertEqual(bindings["browser.visit_url_private"]["android"]["method"], "visit_url_incognito")
        self.assertEqual(bindings["browser.visit_url_private"]["ios"]["method"], "visit_url_private")

        # Honest non-parity: iOS-only and Android-only intents.
        self.assertTrue(bindings["contacts.create_contact"]["ios"]["supported"])
        self.assertFalse(bindings["contacts.create_contact"]["android"]["supported"])
        self.assertTrue(bindings["calendar.create_event"]["ios"]["supported"])
        self.assertFalse(bindings["calendar.create_event"]["android"]["supported"])
        self.assertTrue(bindings["settings.toggle_wifi"]["android"]["supported"])
        self.assertFalse(bindings["settings.toggle_wifi"]["ios"]["supported"])
        self.assertTrue(bindings["camera.take_picture"]["android"]["supported"])
        self.assertFalse(bindings["camera.take_picture"]["ios"]["supported"])

        # Undecorated public methods preserved honestly.
        app_summary = model["upstream_app_index_summary"]
        self.assertIn("end_navigation", app_summary["ios_apple_maps"]["undecorated_public_methods"])
        self.assertIn("uninstall_app", app_summary["ios_app_store"]["undecorated_public_methods"])
        self.assertIn("group_exists", app_summary["ios_whatsapp"]["undecorated_public_methods"])
        self.assertIn("send_message", app_summary["whatsapp_business"]["undecorated_public_methods"])

    def test_preflight_mission_blocks_incompatible_inputs_and_preserves_legacy(self) -> None:
        darwin_node = {
            "host_os": "Darwin",
            "platforms": ["ios"],
            "executable_on_host": True,
            "pumapy_version": "7.1.0",
            "required_tools_present": {"xcrun": True, "xcodebuild": True},
        }
        # Unsupported intent on iOS blocked with exact reason.
        wifi_mission = {"steps": [{"intent": "settings.toggle_wifi", "arguments": {"ssid": "Lab"}}]}
        wifi_res = capability_model.preflight_mission(
            wifi_mission,
            target_platform="ios",
            node_capabilities=darwin_node,
            puma_version="7.1.0",
        )
        self.assertFalse(wifi_res["compatible"])
        self.assertEqual(wifi_res["status"], "incompatible")
        self.assertTrue(any("get_auto_lock" in b or "Wi-Fi" in b for b in wifi_res["blockers"]))

        # Incompatible pumapy version blocked.
        safari_mission = {"steps": [{"intent": "browser.visit_url_new_tab", "arguments": {"url_string": "https://example.com/"}}]}
        bad_ver = capability_model.preflight_mission(
            safari_mission,
            target_platform="ios",
            node_capabilities=darwin_node,
            puma_version="6.0.0",
        )
        self.assertFalse(bad_ver["compatible"])
        self.assertEqual(bad_ver["status"], "incompatible")
        self.assertTrue(any("6.0.0" in b for b in bad_ver["blockers"]))

        # Wrong host OS blocked.
        win_node = {"host_os": "Windows", "platforms": ["android"], "executable_on_host": True, "pumapy_version": "7.1.0"}
        bad_host = capability_model.preflight_mission(
            safari_mission,
            target_platform="ios",
            node_capabilities=win_node,
        )
        self.assertFalse(bad_host["compatible"])
        self.assertEqual(bad_host["status"], "incompatible")

        # Missing node tool blocked.
        no_xc = {
            "host_os": "Darwin",
            "platforms": ["ios"],
            "executable_on_host": True,
            "pumapy_version": "7.1.0",
            "required_tools_present": {"xcrun": False, "xcodebuild": True},
        }
        missing_tool = capability_model.preflight_mission(
            safari_mission,
            target_platform="ios",
            node_capabilities=no_xc,
        )
        self.assertFalse(missing_tool["compatible"])
        self.assertTrue(any("xcrun" in b for b in missing_tool["blockers"]))

        # Simulator incompatibility blocked for ios_settings.
        settings_mission = {"steps": [{"intent": "settings.set_screen_timeout", "arguments": {"timeout": 300}}]}
        sim_res = capability_model.preflight_mission(
            settings_mission,
            target_platform="ios",
            node_capabilities=darwin_node,
            device_info={"platform": "ios", "is_simulator": True, "os_version": "26.6.1"},
        )
        self.assertFalse(sim_res["compatible"])
        self.assertEqual(sim_res["status"], "incompatible")
        self.assertTrue(any("simulator" in b.lower() for b in sim_res["blockers"]))

        # Unknown when node capabilities and pumapy version omitted.
        unk = capability_model.preflight_mission(safari_mission, target_platform="ios")
        self.assertFalse(unk["compatible"])
        self.assertEqual(unk["status"], "unknown")

        # Compatible on healthy Darwin node with pin-drift warning against iOS 26.6.1.
        ok = capability_model.preflight_mission(
            safari_mission,
            target_platform="ios",
            node_capabilities=darwin_node,
            device_info={"platform": "ios", "is_simulator": False, "os_version": "26.6.1"},
        )
        self.assertTrue(ok["compatible"])
        self.assertEqual(ok["status"], "compatible")
        self.assertTrue(any("26.2" in w and "26.6.1" in w for w in ok["warnings"]))

        # Legacy mission JSON with lanes preserved without mutation.
        legacy_mission = {
            "lanes": [
                {
                    "id": "lane-1",
                    "steps": [
                        {
                            "app_id": "ios_apple_maps",
                            "action": "end_navigation",
                            "arguments": {},
                            "label": "End route",
                        }
                    ],
                }
            ]
        }
        snapshot = json.dumps(legacy_mission, sort_keys=True)
        leg_res = capability_model.preflight_mission(
            legacy_mission,
            target_platform="ios",
            node_capabilities=darwin_node,
        )
        self.assertTrue(leg_res["compatible"])
        self.assertEqual(leg_res["per_step"][0]["method_kind"], "public_method")
        self.assertTrue(any("undecorated" in w for w in leg_res["per_step"][0]["warnings"]))
        self.assertEqual(json.dumps(legacy_mission, sort_keys=True), snapshot)

    def test_map_legacy_step_is_lossless(self) -> None:
        step = {
            "app_id": "google_chrome",
            "action": "visit_url_incognito",
            "arguments": {"url_string": "https://example.com/"},
            "label": "Open private tab",
        }
        original_json = json.dumps(step, sort_keys=True)
        preview = capability_model.map_legacy_step(step, "android")
        self.assertTrue(preview["lossless"])
        self.assertEqual(preview["intent"], "browser.visit_url_private")
        self.assertEqual(preview["binding"]["method"], "visit_url_incognito")
        self.assertEqual(preview["supported_version"], "157.0.8103.80")
        self.assertEqual(preview["original_step"], step)
        self.assertEqual(json.dumps(step, sort_keys=True), original_json)


if __name__ == "__main__":
    unittest.main()
