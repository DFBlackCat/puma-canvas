"""Wave-2 integration tests for 0.8.0-beta.3 (adapters, action_runner, validator, server routes)."""

from __future__ import annotations

import json
import threading
import tempfile
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import action_runner
from puma_canvas import compatibility as compat
from puma_canvas import farm_service as fs
import scenario_engine
import server as srv
import workbench as wb


class Wave2AdapterRefinementsTests(unittest.TestCase):
    def test_settings15_brightness_slider_and_bidirectional_scroll(self) -> None:
        from puma.apps.android.settings import settings as settings_mod
        from puma.apps.android.settings import xpaths as settings_xpaths

        orig_slider = settings_xpaths.BRIGHTNESS_SLIDER
        orig_trans = next(
            t.ui_actions
            for t in settings_mod.AndroidSettings.main_state.transitions
            if t.to_state is settings_mod.AndroidSettings.display_state
        )
        with compat.apply_runtime_adapters("settings", os_version="15", app_version="15") as ctx:
            self.assertIn("com.android.systemui:id/slider", settings_xpaths.BRIGHTNESS_SLIDER)
            self.assertIn("Display brightness", settings_xpaths.BRIGHTNESS_SLIDER)
            self.assertTrue(ctx.inspected_selectors["settings"]["brightness_slider_verified"])
            patched_trans = next(
                t.ui_actions
                for t in settings_mod.AndroidSettings.main_state.transitions
                if t.to_state is settings_mod.AndroidSettings.display_state
            )
            fake_driver = mock.Mock()
            fake_driver.is_present.return_value = False
            clicked_el = mock.Mock()
            fake_driver.swipe_to_find_element.side_effect = [RuntimeError("top reached"), clicked_el]
            with mock.patch("time.sleep"):
                patched_trans(fake_driver)
            self.assertEqual(fake_driver.swipe_to_find_element.call_count, 2)
            self.assertFalse(fake_driver.swipe_to_find_element.call_args_list[0].args[2])
            self.assertTrue(fake_driver.swipe_to_find_element.call_args_list[1].args[2])
            clicked_el.click.assert_called_once()
        self.assertEqual(settings_xpaths.BRIGHTNESS_SLIDER, orig_slider)
        restored_trans = next(
            t.ui_actions
            for t in settings_mod.AndroidSettings.main_state.transitions
            if t.to_state is settings_mod.AndroidSettings.display_state
        )
        self.assertIs(restored_trans, orig_trans)

    def test_chrome124_prefers_no_button_over_ack_and_exposes_tab_overview_notes(self) -> None:
        from puma.apps.android.google_chrome import google_chrome as chrome_mod
        from puma.apps.android.google_chrome import xpaths as chrome_xpaths

        orig_popup_cls = chrome_mod.PopUpHandler
        with compat.apply_runtime_adapters(
            "google_chrome",
            os_version="15",
            app_version="124.0.6367.219",
            environment_kind="virtual",
        ) as ctx:
            self.assertIn("chrome_ad_privacy_prefer_no_thanks", ctx.applied_adapter_ids)
            notes = ctx.inspected_selectors["chrome_124_notes"]
            self.assertEqual(notes["tab_overview_xpaths"], ["TAB_LIST", "SEARCH_TABS", "NEW_TAB_XPATH_TAB_OVERVIEW"])
            self.assertIn("No thanks", notes["eea_ad_privacy_note"])
            self.assertEqual(len(compat.CHROME_124_VERIFIED_SELECTORS), 9)

            handler = chrome_mod.PopUpHandler(
                [chrome_xpaths.TURN_ON_AD_PRIVACY_TEXT_XPATH],
                [chrome_xpaths.ACK_BUTTON_XPATH],
            )
            fake_driver = mock.Mock()
            fake_driver.is_present.side_effect = lambda xp: xp == compat.CHROME_NO_BUTTON_XPATH
            handler.dismiss_popup(fake_driver)
            fake_driver.click.assert_called_once_with(compat.CHROME_NO_BUTTON_XPATH)

        self.assertIs(chrome_mod.PopUpHandler, orig_popup_cls)

    def test_google_maps_11_129_onboarding_metadata_and_detection(self) -> None:
        info = compat.inspect_google_maps_locale("en-GB")
        notes = info["compatibility_notes"]
        self.assertEqual(notes["app_version"], "11.129.0103")
        self.assertEqual(notes["onboarding_dialog"], "Make it your map")
        self.assertEqual(notes["skip_xpath"], '//android.widget.Button[@text="SKIP"]')
        self.assertEqual(notes["before_selectors"], ["HOME_SEARCH_BOX", "HOME_EXPLORE_TAB"])

        xml = '<hierarchy><node text="Make it your map" /><node class="android.widget.Button" text="SKIP" /></hierarchy>'
        with compat.apply_runtime_adapters(
            "google_maps",
            os_version="15",
            app_version="11.129.0103",
            locale="en-GB",
            page_source=xml,
        ) as ctx:
            self.assertTrue(ctx.diagnostics)
            self.assertEqual(ctx.diagnostics[0]["category"], "first_run_preparation")
            self.assertIn("Make it your map", ctx.diagnostics[0]["summary"])


class Wave2ActionRunnerAndValidatorTests(unittest.TestCase):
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

    def test_action_runner_records_adapters_and_unknown_state_diagnostic(self) -> None:
        out_root = Path(self._tmpdir.name) / "runner-out"
        out_root.mkdir()
        captured_bar: list[str] = []

        class _FakeRemote:
            current_package = "com.android.settings"
            page_source = (
                '<hierarchy><node resource-id="com.android.settings:id/search_action_bar_title" '
                'text="Search settings" /></hierarchy>'
            )

            def quit(self) -> None:
                pass

        class _FakeApp:
            def __init__(self, device, appium_server="", **_kw) -> None:
                from puma.apps.android.settings import xpaths as settings_xpaths
                captured_bar.append(settings_xpaths.MAIN_SEARCH_BAR)
                self.driver = _FakeRemote()
                self.app_popups = []
                self.states = []

            def get_brightness(self) -> int:
                raise RuntimeError("Unknown state, cannot recover from Settings screen")

        cfg = {
            "id": "settings",
            "name": "Settings",
            "package": "com.android.settings",
            "version": "16",
            "revision": 1,
            "commit": "2692ddc896c624d12ea8f8c877948992375cb877",
            "appium": "http://127.0.0.1:4723",
            "device_id": "virt-1",
            "environment_kind": "virtual",
            "device_locale": "en-GB",
            "device_manufacturer": "Google",
            "workbench_dir": str(Path(__file__).resolve().parent.parent),
            "steps": [
                {
                    "action": "get_brightness",
                    "label": "Get brightness",
                    "expected": "Brightness returned",
                    "arguments": {},
                    "check": "manual",
                }
            ],
        }
        code = action_runner._execute(cfg, _FakeApp, {}, "emulator-5566", out_root, "15", "15")
        self.assertEqual(code, 1)
        # In-memory adapter was active during instantiation and restored on exit.
        self.assertEqual(len(captured_bar), 1)
        self.assertIn("search_action_bar_title", captured_bar[0])
        from puma.apps.android.settings import xpaths as settings_xpaths
        self.assertNotIn("search_action_bar_title", settings_xpaths.MAIN_SEARCH_BAR)

        results_path = next(out_root.glob("WB-*/results.json"))
        report = json.loads(results_path.read_text(encoding="utf-8"))
        self.assertIn("android15_settings_search_bar_title", report["metadata"]["compatibility_adapters_applied"])
        step_row = report["scenarios"]["step-01-get_brightness"]
        self.assertIn("android15_settings_search_bar_title", step_row["compatibility_adapters_applied"])
        diag = step_row["compatibility_diagnostic"]
        self.assertEqual(diag["category"], "android_os_incompatibility")
        self.assertIn("Settings", diag["summary"])

    def test_validator_surfaces_farm_compatibility_readiness_warnings(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Farm Pixel 15",
            "environment_kind": "virtual",
            "serial": "emulator-5570",
            "manufacturer": "Google",
            "model": "sdk_gphone64_x86_64",
            "android_version": "15",
            "locale": "en-GB",
            "availability": "ready",
            "packages": [
                {"package": "com.android.chrome", "name": "Chrome", "app_version": "124.0.6367.219"},
            ],
        })
        fs.record_compatibility_result(
            dev["id"],
            "google_chrome",
            action_id="visit_url",
            passed=False,
            page_source='<hierarchy><node text="Welcome to Chrome" /></hierarchy>',
        )
        # Also seed in workbench devices table using matching ID so validator inspects it.
        with wb.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (
                    dev["id"],
                    "emulator-5570",
                    "Farm Pixel 15",
                    wb.now(),
                    json.dumps({
                        "manufacturer": "Google",
                        "model": "sdk_gphone64_x86_64",
                        "android_version": "15",
                        "state": "device",
                        "device_origin": "synthetic",
                        "is_synthetic": True,
                        "packages": [{"package": "com.android.chrome", "app_version": "124.0.6367.219"}],
                    }),
                ),
            )
        scn = {
            "id": "scn-compat-warn",
            "name": "Compat check",
            "revision": 1,
            "nodes": [
                {
                    "id": "n1",
                    "kind": "action",
                    "app_id": "google_chrome",
                    "action_id": "visit_url",
                    "label": "Visit URL",
                    "device_id": dev["id"],
                    "inputs": {"url_string": "https://example.org", "tab_index": 1},
                }
            ],
            "edges": [],
        }
        val = scenario_engine.validate_scenario(scn, require_live_devices=False)
        compat_warnings = [w for w in val["warnings"] if w.get("code") == "compatibility_readiness"]
        self.assertTrue(compat_warnings, msg=val["warnings"])
        self.assertEqual(compat_warnings[0]["compatibility_classification"], "preparation_required")
        self.assertEqual(val["layers"]["operational"]["compatibility_readiness"]["checked_devices"], 1)


class Wave2ServerRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.httpd.preview = False
        self.port = self.httpd.server_port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None) -> tuple[int, bytes, str]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Host": f"127.0.0.1:{self.port}", "Origin": f"http://127.0.0.1:{self.port}"}
        if data is not None:
            headers["Content-Type"] = "application/json"
            headers["X-PUMA-Token"] = srv.TOKEN
        req = Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, resp.read(), resp.headers.get("Content-Type", "")
        except HTTPError as err:
            return err.code, err.read(), err.headers.get("Content-Type", "")

    def test_static_synthetic_drawer_and_routes_mounted(self) -> None:
        # 1. Static allowlist serves /modules/synthetic-drawer.js
        code, raw, ctype = self._req("GET", "/modules/synthetic-drawer.js")
        self.assertEqual(code, 200)
        self.assertIn("javascript", ctype)
        self.assertIn(b"createSyntheticDrawer", raw)

        # 2. Synthetic Studio defaults -> generate -> preview HTML -> import
        code, raw, _ = self._req("GET", "/api/synthetic-studio/defaults")
        self.assertEqual(code, 200)
        defaults = json.loads(raw)
        cfg = defaults["config"]

        code, raw, _ = self._req("POST", "/api/synthetic-studio/generate", {"config": cfg})
        self.assertEqual(code, 201, msg=raw)
        gen = json.loads(raw)
        bundle_id = gen["bundle_id"]

        code, html_bytes, html_ctype = self._req("GET", f"/api/synthetic-studio/preview/{bundle_id}/preview.html")
        self.assertEqual(code, 200)
        self.assertIn("text/html", html_ctype)
        self.assertIn(b"<html", html_bytes.lower())

        code, raw, _ = self._req("POST", "/api/synthetic-studio/import", {"bundle_id": bundle_id})
        self.assertEqual(code, 201, msg=raw)
        imported = json.loads(raw)
        self.assertIn("scenario", imported)

        # 3. Provisioning is blocked in Demo/preview mode
        self.httpd.preview = True
        code, _, _ = self._req("POST", "/api/synthetic-studio/provision", {"bundle_id": bundle_id, "confirm_disposable": True})
        self.assertEqual(code, 403)
        self.httpd.preview = False

        # 4. Farm compatibility routes mounted via farm_routes
        dev = fs.register_device({
            "friendly_name": "Route Test AVD",
            "environment_kind": "virtual",
            "serial": "emulator-5572",
            "android_version": "15",
            "packages": [{"package": "com.android.settings", "name": "Settings", "app_version": "15"}],
        })
        code, raw, _ = self._req("POST", "/api/farm/compatibility/record", {
            "device_id": dev["id"],
            "app_id": "settings",
            "action_id": "get_brightness",
            "passed": True,
        })
        self.assertEqual(code, 201, msg=raw)

        code, raw, _ = self._req("GET", f"/api/farm/devices/{dev['id']}/compatibility")
        self.assertEqual(code, 200)
        self.assertIn("apps", json.loads(raw))

        code, raw, _ = self._req("GET", "/api/farm/compatibility/matrix")
        self.assertEqual(code, 200)
        self.assertIn("apps", json.loads(raw))

        code, raw, _ = self._req("GET", f"/api/farm/compatibility/readiness?device_id={dev['id']}&app_ids=settings")
        self.assertEqual(code, 200)
        self.assertIn("issues", json.loads(raw))


if __name__ == "__main__":
    unittest.main()
