"""Tests for 0.8.0-beta.3 compatibility layer, farm completeness, routes, and regression lab."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from puma_canvas import compatibility as compat
from puma_canvas import farm_routes
from puma_canvas import farm_service as fs
from puma_canvas import virtual_regression_lab as vrl
import workbench as wb


class CompatibilityAdaptersTests(unittest.TestCase):
    def test_android15_settings_adapter_in_memory_and_restores_cleanly(self) -> None:
        from puma.apps.android.settings import settings as settings_mod
        from puma.apps.android.settings import xpaths as settings_xpaths

        xpaths_file = Path(settings_xpaths.__file__)
        disk_sha_before = hashlib.sha256(xpaths_file.read_bytes()).hexdigest()
        orig_bar = settings_xpaths.MAIN_SEARCH_BAR
        orig_main_xpaths = list(settings_mod.AndroidSettings.main_state.present_xpaths)
        orig_disp_xpaths = list(settings_mod.AndroidSettings.display_state.present_xpaths)
        orig_disp_trans = next(
            t.ui_actions
            for t in settings_mod.AndroidSettings.main_state.transitions
            if t.to_state is settings_mod.AndroidSettings.display_state
        )

        with compat.apply_runtime_adapters("settings", os_version="15", app_version="15") as ctx:
            self.assertIn("android15_settings_search_bar_title", ctx.applied_adapter_ids)
            self.assertIn("android15_settings_display_label", ctx.applied_adapter_ids)
            self.assertTrue(ctx.patched_in_memory)
            self.assertIn("search_action_bar_title", settings_xpaths.MAIN_SEARCH_BAR)
            self.assertIn("search_bar_title", settings_xpaths.MAIN_SEARCH_BAR)
            self.assertIn("search_action_bar_title", settings_mod.MAIN_SEARCH_BAR)
            self.assertTrue(
                any("search_action_bar_title" in xp for xp in settings_mod.AndroidSettings.main_state.present_xpaths)
            )
            self.assertTrue(
                any('@content-desc="Display"' in xp for xp in settings_mod.AndroidSettings.display_state.present_xpaths)
            )
            self.assertIn("Brightness level", ctx.inspected_selectors["settings"]["verified_flow_selectors"])

        # Unconditionally restored on context exit.
        self.assertEqual(settings_xpaths.MAIN_SEARCH_BAR, orig_bar)
        self.assertEqual(settings_mod.MAIN_SEARCH_BAR, orig_bar)
        self.assertEqual(settings_mod.AndroidSettings.main_state.present_xpaths, orig_main_xpaths)
        self.assertEqual(settings_mod.AndroidSettings.display_state.present_xpaths, orig_disp_xpaths)
        restored_disp_trans = next(
            t.ui_actions
            for t in settings_mod.AndroidSettings.main_state.transitions
            if t.to_state is settings_mod.AndroidSettings.display_state
        )
        self.assertIs(restored_disp_trans, orig_disp_trans)

        # Also restored when an exception interrupts execution inside the context.
        with self.assertRaises(RuntimeError):
            with compat.apply_runtime_adapters("settings", os_version="15"):
                self.assertIn("search_action_bar_title", settings_xpaths.MAIN_SEARCH_BAR)
                raise RuntimeError("boom")
        self.assertEqual(settings_xpaths.MAIN_SEARCH_BAR, orig_bar)

        # Third-party file on disk is untouched.
        disk_sha_after = hashlib.sha256(xpaths_file.read_bytes()).hexdigest()
        self.assertEqual(disk_sha_before, disk_sha_after)

        # Android 16 does not trigger the Android 15 adapter.
        with compat.apply_runtime_adapters("settings", os_version="16", app_version="16") as ctx16:
            self.assertEqual(ctx16.applied_adapter_ids, [])
            self.assertFalse(ctx16.patched_in_memory)

    def test_chrome_fre_detection_and_explicit_opt_in_only(self) -> None:
        fre_xml = (
            '<hierarchy><node text="Welcome to Chrome" />'
            '<node text="Add account to device" />'
            '<node text="Use without an account" resource-id="com.android.chrome:id/signin_fre_dismiss_button" />'
            "</hierarchy>"
        )
        detected = compat.detect_chrome_fre(fre_xml)
        self.assertTrue(detected["detected"])
        self.assertEqual(detected["classification"], "preparation_required")
        self.assertEqual(detected["diagnostic"]["category"], "first_run_preparation")
        self.assertIn("first-run setup screen", detected["diagnostic"]["summary"])

        # Default run never silently dismisses.
        fake_driver = mock.Mock()
        with compat.apply_runtime_adapters(
            "google_chrome",
            os_version="15",
            page_source=fre_xml,
            environment_kind="virtual",
            driver=fake_driver,
        ) as ctx:
            self.assertTrue(ctx.fre_detected)
            self.assertFalse(ctx.fre_dismissed)
            self.assertEqual(ctx.applied_adapter_ids, [])
            self.assertEqual(ctx.diagnostics[0]["category"], "first_run_preparation")
            fake_driver.click.assert_not_called()

        # Explicit opt-in is refused on physical/non-virtual devices.
        with self.assertRaises(PermissionError):
            with compat.apply_runtime_adapters(
                "google_chrome",
                os_version="15",
                page_source=fre_xml,
                environment_kind="physical",
                allow_fre_dismiss=True,
                driver=fake_driver,
            ):
                pass
        fake_driver.click.assert_not_called()

        # Explicit opt-in works strictly on disposable virtual devices.
        with compat.apply_runtime_adapters(
            "google_chrome",
            os_version="15",
            page_source=fre_xml,
            environment_kind="virtual",
            allow_fre_dismiss=True,
            driver=fake_driver,
        ) as ctx_ok:
            self.assertTrue(ctx_ok.fre_detected)
            self.assertTrue(ctx_ok.fre_dismissed)
            self.assertIn("chrome_fre_explicit_dismiss_opt_in", ctx_ok.applied_adapter_ids)
        fake_driver.click.assert_called_once_with(compat.CHROME_FRE_DISMISS_XPATH)

    def test_google_maps_locale_diagnostics(self) -> None:
        with compat.apply_runtime_adapters("google_maps", os_version="16", locale="nl-NL") as ctx_nl:
            self.assertIn("google_maps_locale_diagnostic", ctx_nl.applied_adapter_ids)
            self.assertEqual(ctx_nl.diagnostics[0]["category"], "locale_difference")
            self.assertEqual(ctx_nl.diagnostics[0]["suggested_classification"], "preparation_required")
            self.assertGreaterEqual(len(ctx_nl.inspected_selectors["google_maps"]["affected_selectors"]), 6)

        with compat.apply_runtime_adapters("google_maps", os_version="16", locale="en-GB") as ctx_en:
            self.assertEqual(ctx_en.applied_adapter_ids, [])
            self.assertEqual(ctx_en.diagnostics, [])


class DiagnosticsAndMatrixTests(unittest.TestCase):
    def test_all_nine_diagnostic_categories(self) -> None:
        self.assertEqual(len(compat.DIAGNOSTIC_CATEGORIES), 9)
        cases = [
            (
                {"app_id": "google_chrome", "installed_version": "131.0", "reference_version": "157.0", "error_text": "App version mismatch: element not found"},
                "app_version_incompatibility",
            ),
            (
                {"app_id": "settings", "os_version": "15", "reference_version": "16", "error_text": "XPath search_bar_title not found"},
                "android_os_incompatibility",
            ),
            (
                {"app_id": "settings", "manufacturer": "Samsung", "error_text": "Settings toolbar selector not found"},
                "oem_interface_difference",
            ),
            (
                {"app_id": "google_maps", "locale": "fr-FR", "error_text": "XPath Search here not found"},
                "locale_difference",
            ),
            (
                {"app_id": "google_chrome", "page_source": "<node text='Welcome to Chrome' />"},
                "first_run_preparation",
            ),
            (
                {"app_id": "google_maps", "error_text": "SecurityException: permission denied android.permission.ACCESS_FINE_LOCATION"},
                "missing_permissions",
            ),
            (
                {"app_id": "signal", "error_text": "Authentication required: please enter password"},
                "authentication_required",
            ),
            (
                {"app_id": "google_chrome", "error_text": "AttributeError: 'NoneType' object has no attribute 'click'"},
                "automation_defect",
            ),
            (
                {"app_id": "settings", "expected_state": "main_state", "actual_state": "display_state", "error_text": "State 'main_state' validation failed"},
                "incorrect_starting_state",
            ),
        ]
        seen = set()
        for kwargs, expected in cases:
            res = compat.diagnose_failure(**kwargs)
            self.assertEqual(res.category, expected, f"Expected {expected}, got {res.category} for {kwargs}")
            self.assertTrue(res.summary)
            self.assertTrue(res.recommended_action)
            self.assertTrue(res.technical_details)
            seen.add(res.category)
        self.assertEqual(seen, set(compat.DIAGNOSTIC_CATEGORIES))

    def test_all_seven_classifications_and_honesty_invariants(self) -> None:
        self.assertEqual(len(compat.CLASSIFICATIONS), 7)

        # 1. Unavailable
        c_unavail = compat.classify_compatibility(installed=False, reference_version="1.0")
        self.assertEqual(c_unavail["classification"], "unavailable")

        # 2. Untested
        c_untested = compat.classify_compatibility(installed=True, installed_version="1.0", reference_version="1.0")
        self.assertEqual(c_untested["classification"], "untested")

        # 3. Version difference alone NEVER yields known_incompatible.
        c_ver = compat.classify_compatibility(
            installed=True,
            installed_version="131.0",
            reference_version="157.0.8103.80",
            explicit_classification="known_incompatible",
        )
        self.assertEqual(c_ver["classification"], "version_difference")
        self.assertTrue(c_ver["version_differs"])

        # 4. Preparation required
        c_prep = compat.classify_compatibility(
            installed=True,
            diagnostic_category="first_run_preparation",
        )
        self.assertEqual(c_prep["classification"], "preparation_required")

        # 5. One passing action out of multiple NEVER yields demonstrated_compatible.
        c_partial = compat.classify_compatibility(
            installed=True,
            installed_version="16",
            reference_version="16",
            supported_actions=["connect_to_wifi", "get_brightness", "set_brightness", "get_screen_timeout", "set_screen_timeout"],
            tested_actions={"get_brightness": {"status": "pass", "passed_count": 1, "failed_count": 0}},
            explicit_classification="demonstrated_compatible",
        )
        self.assertEqual(c_partial["classification"], "partially_compatible")

        # 6. Demonstrated compatible only when ALL supported actions pass with no failures.
        all_actions = ["get_brightness", "set_brightness"]
        c_demo = compat.classify_compatibility(
            installed=True,
            installed_version="16",
            reference_version="16",
            supported_actions=all_actions,
            tested_actions={a: {"status": "pass", "passed_count": 1, "failed_count": 0} for a in all_actions},
        )
        self.assertEqual(c_demo["classification"], "demonstrated_compatible")

        # 7. Known incompatible only with verified failure/incompatibility evidence.
        c_incompat = compat.classify_compatibility(
            installed=True,
            installed_version="15",
            reference_version="16",
            failure_count=1,
            diagnostic_category="android_os_incompatibility",
            verified_incompatibility=True,
        )
        self.assertEqual(c_incompat["classification"], "known_incompatible")

        seen = {
            c_unavail["classification"],
            c_untested["classification"],
            c_ver["classification"],
            c_prep["classification"],
            c_partial["classification"],
            c_demo["classification"],
            c_incompat["classification"],
        }
        self.assertEqual(seen, set(compat.CLASSIFICATIONS))


class _FakeHandler:
    def __init__(self, *, preview: bool = False) -> None:
        self.server = mock.Mock(preview=preview)
        self.status: int | None = None
        self.payload: dict | None = None

    def _json(self, payload: dict, status: int = 200) -> None:
        self.payload = payload
        self.status = status


class FarmCompatibilityAndOpsTests(unittest.TestCase):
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

    def test_compatibility_crud_matrix_and_readiness_issues(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Disposable Pixel 15",
            "environment_kind": "virtual",
            "serial": "emulator-5560",
            "manufacturer": "Google",
            "model": "sdk_gphone64_x86_64",
            "android_version": "15",
            "locale": "en-GB",
            "availability": "ready",
            "packages": [
                {"package": "com.android.settings", "name": "Settings", "app_version": "15"},
                {"package": "com.android.chrome", "name": "Chrome", "app_version": "131.0"},
                {"package": "com.google.android.apps.maps", "name": "Google Maps", "app_version": "26.47.00"},
            ],
        })

        rec1, created1 = fs.record_compatibility_result(
            dev["id"],
            "settings",
            action_id="get_brightness",
            passed=True,
            adapters_applied=["android15_settings_search_bar_title"],
        )
        self.assertTrue(created1)
        # Single passing action must be partially_compatible (5 public actions exist).
        self.assertEqual(rec1["classification"], "partially_compatible")
        self.assertEqual(rec1["tested_action_count"], 1)

        rec_chrome, _ = fs.record_compatibility_result(
            dev["id"],
            "google_chrome",
            action_id="visit_url_new_tab",
            passed=False,
            page_source="<node text='Welcome to Chrome' />",
        )
        self.assertEqual(rec_chrome["classification"], "preparation_required")
        self.assertIn("first-run setup screen", rec_chrome["last_diagnostic_summary"])

        rec_maps, _ = fs.record_compatibility_result(
            dev["id"],
            "google_maps",
            action_id="search_place",
            passed=True,
            supported_actions=["search_place"],
        )
        self.assertEqual(rec_maps["classification"], "demonstrated_compatible")

        matrix = fs.list_compatibility_matrix(dev["id"])
        self.assertEqual(set(matrix["summary"].keys()), set(compat.CLASSIFICATIONS))
        by_app = {r["app_id"]: r for r in matrix["apps"]}
        self.assertEqual(by_app["settings"]["classification"], "partially_compatible")
        self.assertEqual(by_app["google_chrome"]["classification"], "preparation_required")
        self.assertEqual(by_app["google_maps"]["classification"], "demonstrated_compatible")

        # Farm-wide filtered query.
        filtered = fs.list_compatibility_matrix(classification="preparation_required")
        self.assertEqual(len(filtered["apps"]), 1)
        self.assertEqual(filtered["apps"][0]["app_id"], "google_chrome")

        # Readiness issues surface blocker for Chrome FRE and warning for untested Settings action.
        readiness = fs.get_compatibility_readiness_issues(
            dev["id"],
            ["google_chrome", "settings", "google_maps"],
            action_map={"settings": ["connect_to_wifi"]},
        )
        self.assertTrue(readiness["blocking"])
        self.assertFalse(readiness["ok"])
        issues_by_app = {i["app_id"]: i for i in readiness["issues"]}
        self.assertEqual(issues_by_app["google_chrome"]["severity"], "blocker")
        self.assertEqual(issues_by_app["settings"]["severity"], "warning")
        self.assertNotIn("google_maps", issues_by_app)

    def test_install_local_apk_safety_guards_and_audit_event(self) -> None:
        apk = Path(self._tmpdir.name) / "sample_app.apk"
        apk_bytes = b"PK\x03\x04fake-apk-content"
        apk.write_bytes(apk_bytes)
        expected_sha = hashlib.sha256(apk_bytes).hexdigest()

        bad_ext = Path(self._tmpdir.name) / "not_an_apk.txt"
        bad_ext.write_text("nope", encoding="utf-8")

        virt = fs.register_device({
            "friendly_name": "PUMA_Farm_Disposable_35",
            "environment_kind": "virtual",
            "serial": "emulator-5564",
            "availability": "ready",
        })
        prot = fs.register_device({
            "friendly_name": "Medium_Phone_API_35",
            "environment_kind": "virtual",
            "serial": "emulator-5554",
            "availability": "ready",
        })
        phys = fs.register_device({
            "friendly_name": "Physical Pixel 8",
            "environment_kind": "physical",
            "serial": "PIX8-PHYS",
            "availability": "ready",
        })

        with self.assertRaises(ValueError):
            fs.install_local_apk(virt["id"], str(bad_ext))
        with self.assertRaises(ValueError):
            fs.install_local_apk(virt["id"], str(Path(self._tmpdir.name) / "missing.apk"))
        with self.assertRaises(PermissionError):
            fs.install_local_apk(prot["id"], str(apk))
        with self.assertRaises(PermissionError):
            fs.install_local_apk(phys["id"], str(apk))

        with mock.patch.object(wb, "_adb", return_value="Performing Streamed Install\nSuccess") as mock_adb:
            res = fs.install_local_apk(virt["id"], str(apk))
        self.assertTrue(res["installed"])
        self.assertEqual(res["sha256"], expected_sha)
        mock_adb.assert_called_once_with("-s", "emulator-5564", "install", "-r", str(apk.resolve()), timeout=120)

        events = fs.list_device_events(virt["id"], event_type="apk_installed")
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["details"]["apk_sha256"], expected_sha)

        # Non-Success ADB output raises and logs apk_install_failed.
        with mock.patch.object(wb, "_adb", return_value="Failure [INSTALL_FAILED_VERSION_DOWNGRADE]"):
            with self.assertRaises(RuntimeError):
                fs.install_local_apk(virt["id"], str(apk))
        fail_events = fs.list_device_events(virt["id"], event_type="apk_install_failed")
        self.assertEqual(len(fail_events), 1)

    def test_reconnect_device_targeted_and_event_logged(self) -> None:
        emu = fs.register_device({
            "friendly_name": "Offline Emu",
            "environment_kind": "virtual",
            "serial": "emulator-5566",
            "availability": "offline",
        })
        with mock.patch.object(wb, "_adb", side_effect=["reconnecting emulator-5566", "device"]) as mock_adb:
            res = fs.reconnect_device(emu["id"])
        self.assertTrue(res["reconnected"])
        self.assertEqual(res["availability"], "ready")
        self.assertEqual(mock_adb.call_args_list[0].args, ("-s", "emulator-5566", "reconnect"))
        self.assertEqual(mock_adb.call_args_list[1].args, ("-s", "emulator-5566", "get-state"))
        ev_types = {e["event_type"] for e in fs.list_device_events(emu["id"])}
        self.assertIn("device_reconnected", ev_types)
        self.assertIn("readiness_changed", ev_types)

        # Wireless TCP serial uses `adb connect <host:port>`.
        wifi = fs.register_device({
            "friendly_name": "Lab WiFi Phone",
            "environment_kind": "physical",
            "serial": "192.168.10.25:5555",
            "availability": "offline",
        })
        with mock.patch.object(wb, "_adb", side_effect=["connected to 192.168.10.25:5555", "device"]) as mock_adb2:
            res2 = fs.reconnect_device(wifi["id"])
        self.assertTrue(res2["reconnected"])
        self.assertEqual(mock_adb2.call_args_list[0].args, ("connect", "192.168.10.25:5555"))

    def test_farm_routes_dispatch(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Routes AVD",
            "environment_kind": "virtual",
            "serial": "emulator-5568",
            "availability": "ready",
            "packages": [{"package": "com.android.settings", "name": "Settings", "app_version": "15"}],
        })
        h = _FakeHandler()
        self.assertFalse(farm_routes.handle_get(h, "/api/unknown", {}))
        self.assertFalse(farm_routes.handle_post(h, "/api/unknown", {}))

        self.assertTrue(farm_routes.handle_post(h, "/api/farm/compatibility/record", {
            "device_id": dev["id"],
            "app_id": "settings",
            "action_id": "get_brightness",
            "passed": True,
            "adapters_applied": ["android15_settings_search_bar_title"],
        }))
        self.assertEqual(h.status, 201)
        self.assertTrue(h.payload["created"])

        self.assertTrue(farm_routes.handle_post(h, "/api/farm/compatibility/record", {
            "device_id": dev["id"],
            "app_id": "settings",
            "action_id": "set_brightness",
            "passed": True,
        }))
        self.assertEqual(h.status, 200)
        self.assertFalse(h.payload["created"])

        self.assertTrue(farm_routes.handle_get(h, f"/api/farm/devices/{dev['id']}/compatibility", {}))
        self.assertEqual(h.status, 200)
        self.assertIn("summary", h.payload)

        self.assertTrue(farm_routes.handle_get(h, "/api/farm/compatibility/matrix", {"classification": "partially_compatible"}))
        self.assertEqual(h.status, 200)
        self.assertEqual(len(h.payload["apps"]), 1)

        self.assertTrue(farm_routes.handle_get(h, "/api/farm/compatibility/readiness", {
            "device_id": dev["id"],
            "app_ids": "settings,google_chrome",
        }))
        self.assertEqual(h.status, 200)
        self.assertTrue(h.payload["blocking"])

        apk = Path(self._tmpdir.name) / "route_test.apk"
        apk.write_bytes(b"apk-data")
        with mock.patch.object(wb, "_adb", return_value="Success"):
            self.assertTrue(farm_routes.handle_post(h, f"/api/farm/devices/{dev['id']}/install-apk", {"apk_path": str(apk)}))
            self.assertTrue(h.payload["installed"])

        with mock.patch.object(wb, "_adb", side_effect=["reconnecting", "device"]):
            self.assertTrue(farm_routes.handle_post(h, f"/api/farm/devices/{dev['id']}/reconnect", {}))
            self.assertTrue(h.payload["reconnected"])

        hp = _FakeHandler(preview=True)
        with self.assertRaises(PermissionError):
            farm_routes.handle_post(hp, f"/api/farm/devices/{dev['id']}/install-apk", {"apk_path": str(apk)})
        with self.assertRaises(PermissionError):
            farm_routes.handle_post(hp, f"/api/farm/devices/{dev['id']}/reconnect", {})


class RegressionLabV11Tests(unittest.TestCase):
    def test_separated_rates_metadata_diff_and_markdown(self) -> None:
        # Iteration 1: passes on attempt 1
        # Iteration 2: fails attempt 1, passes attempt 2 (retry must NOT count as first-attempt!)
        # Iteration 3: infra fails before app runs
        # Iteration 4: fails both attempts with app compatibility failure
        def fake_ready(ctx):
            if ctx["iteration"] == 3:
                return {"ok": False, "error": "AVD emulator boot timeout"}
            return {"ok": True}

        def fake_scenario(ctx):
            it = ctx["iteration"]
            att = ctx["attempt"]
            if it == 1:
                return {
                    "ok": True,
                    "actual_result": "brightness=50",
                    "evidence": ["screenshot_1.png"],
                    "compatibility_adapters_applied": ["android15_settings_search_bar_title"],
                }
            if it == 2:
                if att == 1:
                    return {"ok": False, "error": "Transient UI timeout"}
                return {
                    "ok": True,
                    "actual_result": "brightness=50",
                    "evidence": ["screenshot_2.png"],
                    "recovery_interventions": ["ui_refresh"],
                }
            return {"ok": False, "error": "App version mismatch: selector not found"}

        cand = vrl.run_regression_lab(
            iterations=4,
            avd_name="PUMA_Farm_Disposable_35",
            environment_revision="env-r2",
            app_version="15.0",
            puma_version="7.1.0",
            canvas_version="0.8.0-beta.3",
            scenario_revision="scen-v2",
            intended_action="set_brightness",
            max_app_attempts=2,
            wait_ready_fn=fake_ready,
            run_scenario_fn=fake_scenario,
        )
        self.assertEqual(cand["schema_version"], "1.1")
        self.assertEqual(cand["infrastructure_passed_count"], 3)
        self.assertEqual(cand["infrastructure_success_rate"], 0.75)
        self.assertEqual(cand["application_attempted_count"], 3)
        # Only iteration 1 passed on first attempt!
        self.assertEqual(cand["first_attempt_app_passed_count"], 1)
        self.assertEqual(cand["first_attempt_application_success_rate"], round(1 / 3, 4))
        # Iterations 1 and 2 passed eventually.
        self.assertEqual(cand["eventual_app_passed_count"], 2)
        self.assertEqual(cand["eventual_application_success_rate"], round(2 / 3, 4))
        self.assertIn("android15_settings_search_bar_title", cand["compatibility_adapters_applied"])
        self.assertGreaterEqual(cand["total_recovery_interventions"], 2)

        it2 = cand["iterations"][1]
        self.assertEqual(it2["attempts"], 2)
        self.assertFalse(it2["first_attempt_passed"])
        self.assertTrue(it2["eventual_passed"])
        self.assertEqual(it2["environment_revision"], "env-r2")
        self.assertEqual(it2["app_version"], "15.0")
        self.assertEqual(it2["puma_version"], "7.1.0")
        self.assertEqual(it2["canvas_version"], "0.8.0-beta.3")
        self.assertEqual(it2["scenario_revision"], "scen-v2")
        self.assertEqual(it2["intended_action"], "set_brightness")
        self.assertEqual(it2["actual_result"], "brightness=50")
        self.assertEqual(it2["evidence"], ["screenshot_2.png"])

        base = vrl.run_regression_lab(
            iterations=4,
            avd_name="PUMA_Farm_Disposable_35",
            environment_revision="env-r1",
            app_version="16.0",
            puma_version="7.1.0",
            canvas_version="0.8.0-beta.2",
            scenario_revision="scen-v1",
            intended_action="set_brightness",
        )
        diff = vrl.diff_regression_reports(base, cand)
        self.assertEqual(diff["status"], "regressed")
        self.assertTrue(diff["has_regressions"])
        self.assertIn("app_version", diff["version_changes"])
        self.assertIn("canvas_version", diff["version_changes"])
        self.assertIn("android15_settings_search_bar_title", diff["adapters_added"])
        self.assertLess(diff["metric_deltas"]["first_attempt_application_success_rate"]["delta"], 0)

        md = vrl.render_markdown_report(cand)
        self.assertIn("Separated Success Rates", md)
        self.assertIn("Application (first attempt)", md)
        self.assertIn("Application (eventual)", md)
        self.assertIn("android15_settings_search_bar_title", md)
        self.assertIn("emulator_failure", md)


class UpstreamContributionArtifactsTests(unittest.TestCase):
    def test_upstream_patch_and_doc_present(self) -> None:
        base = Path(__file__).resolve().parent.parent / "docs" / "upstream_contributions"
        doc_path = base / "UPSTREAM_CONTRIBUTION_CANDIDATES.md"
        patch_path = base / "nfi_puma_android15_settings_search_bar.patch"
        self.assertTrue(doc_path.is_file())
        self.assertTrue(patch_path.is_file())
        patch_text = patch_path.read_text(encoding="utf-8")
        self.assertIn("--- a/puma/apps/android/settings/xpaths.py", patch_text)
        self.assertIn("+++ b/puma/apps/android/settings/xpaths.py", patch_text)
        self.assertIn("search_action_bar_title", patch_text)
        self.assertIn("search_bar_title", patch_text)


class CapabilityBasedReadinessAddendumTests(unittest.TestCase):
    def test_four_level_capability_model_camera_declared_not_available(self) -> None:
        caps = compat.evaluate_capability_levels(
            declared=True,
            available=False,
            operational=False,
            demonstrated=False,
        )
        self.assertTrue(caps["declared"])
        self.assertFalse(caps["available"])
        self.assertFalse(caps["operational"])
        self.assertFalse(caps["demonstrated"])
        self.assertEqual(caps["highest_level"], "declared")
        self.assertTrue(any("unavailable" in n.lower() for n in caps["notes"]))

    def test_semantic_consent_guard_refuses_ack_button_turn_it_on(self) -> None:
        from puma_canvas.compatibility.adapters import _make_prefer_no_thanks_handler_cls

        class _BaseHandler:
            def __init__(self, dismiss_xpaths):
                self.dismiss_xpaths = dismiss_xpaths

            def dismiss_popup(self, driver):
                driver.click(self.dismiss_xpaths[0])

        class _TurnItOnDriver:
            def __init__(self):
                self.clicked = []

            def is_present(self, xp):
                return "ack_button" in xp

            def get_element(self, xp):
                elem = mock.Mock()
                elem.text = "Turn it on"
                return elem

            def click(self, xp):
                self.clicked.append(xp)

        self.assertTrue(compat.is_consent_opt_in_label("Turn it on"))
        self.assertFalse(compat.is_consent_opt_in_label("No thanks"))
        handler_cls = _make_prefer_no_thanks_handler_cls(_BaseHandler)
        handler = handler_cls(['//*[@resource-id="com.android.chrome:id/ack_button"]'])
        driver = _TurnItOnDriver()
        with self.assertRaises(PermissionError):
            handler.dismiss_popup(driver)
        self.assertEqual(driver.clicked, [])

    def test_snapshot_restored_event_records_clock_delta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            orig = wb.DATA
            wb.DATA = Path(tmp)
            try:
                wb.setup()
                fs.ensure_schema()
                dev = fs.register_device({
                    "friendly_name": "Disposable Clock Test",
                    "environment_kind": "virtual",
                    "serial": "emulator-5590",
                    "availability": "ready",
                })
                ev = fs.record_snapshot_restored(
                    dev["id"],
                    "c4_chrome_prepped",
                    restore_ms=4530,
                    clock_before_utc="2026-12-20T15:10:00+00:00",
                    clock_after_utc="2026-12-20T15:02:00+00:00",
                    clock_delta_s=-480.0,
                    disk_bytes=1050130000,
                    prep_steps=["dismiss_chrome_fre", "decline_eea_ad_privacy"],
                    provenance="disposable_avd_prep",
                )
                self.assertEqual(ev["event_type"], "snapshot_restored")
                self.assertEqual(ev["details"]["clock_delta_s"], -480.0)
                self.assertEqual(ev["details"]["restore_ms"], 4530)
                self.assertIn("-480.0s", ev["summary"])
                hist = fs.list_device_events(dev["id"])
                self.assertTrue(any(e["event_type"] == "snapshot_restored" for e in hist))
            finally:
                wb.DATA = orig

    def test_empty_inventory_preserves_explicit_compatibility_classification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            orig = wb.DATA
            wb.DATA = Path(tmp)
            try:
                wb.setup()
                fs.ensure_schema()
                dev = fs.register_device({
                    "friendly_name": "Audit Offline AVD",
                    "environment_kind": "virtual",
                    "serial": "emulator-5598",
                    "availability": "offline",
                })
                fs.record_compatibility_result(
                    dev["id"],
                    "google_chrome",
                    installed_version="124.0.6367.219",
                    explicit_classification="preparation_required",
                    diagnostic_summary="Chrome is displaying its first-run setup screen.",
                    prep_requirements=["Complete initial Chrome setup"],
                )
                matrix = fs.list_compatibility_matrix(dev["id"])
                by_app = {r["app_id"]: r for r in matrix["apps"]}
                chrome = by_app["google_chrome"]
                self.assertFalse(chrome["in_inventory"])
                self.assertEqual(chrome["classification"], "preparation_required")
                self.assertEqual(
                    chrome["last_diagnostic_summary"],
                    "Chrome is displaying its first-run setup screen.",
                )
                camera = by_app["google_camera"]
                self.assertFalse(camera["in_inventory"])
                self.assertEqual(camera["classification"], "unavailable")
            finally:
                wb.DATA = orig


if __name__ == "__main__":
    unittest.main()
