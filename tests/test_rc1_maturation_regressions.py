"""Targeted regression tests for PUMA Canvas 0.8.0-rc.1 final maturation fixes."""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import blueprints
import workbench as wb
from puma_canvas import device_provider as dp
from puma_canvas import farm_provider as fp
from puma_canvas import farm_service as fs
from puma_canvas import synthetic_studio


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestRC1PackagingAndMetadata(unittest.TestCase):
    def test_version_and_packaging_packages_and_allowlists(self) -> None:
        version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(version, "0.9.0-rc.6")
        self.assertEqual(synthetic_studio.STUDIO_VERSION, "0.9.0-rc.6")

        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('version = "0.9.0rc6"', pyproject)
        self.assertIn('"puma_canvas.ecosystem"', pyproject)
        self.assertIn('"puma_canvas.interop"', pyproject)

        required_runtime = [
            "canvas/puma_canvas/ecosystem/__init__.py",
            "canvas/puma_canvas/ecosystem/app_catalogue.py",
            "canvas/puma_canvas/ecosystem/blueprint_library.py",
            "canvas/puma_canvas/ecosystem/candidate_integrations.py",
            "canvas/puma_canvas/interop/__init__.py",
            "canvas/puma_canvas/interop/quest_v3.py",
            "canvas/puma_canvas/engine/authoring_advanced.py",
            "canvas/puma_canvas/engine/diagnostics_bundle.py",
            "canvas/puma_canvas/platform_boundaries.py",
            "canvas/puma_canvas/scientific_integrity.py",
        ]
        install_txt = (REPO_ROOT / "Install-PUMA-Canvas-Native.ps1").read_text(encoding="utf-8")
        review_txt = (REPO_ROOT / "Review-PUMA-Canvas-Install.ps1").read_text(encoding="utf-8")
        archive_txt = (REPO_ROOT / "New-PUMA-Canvas-NativeArchive.ps1").read_text(encoding="utf-8")
        launcher_txt = (REPO_ROOT / "Start-PUMA-Canvas-Native.ps1").read_text(encoding="utf-8")

        for rel in required_runtime:
            self.assertIn(f"'{rel}'", install_txt)
            self.assertIn(f"'{rel}'", review_txt)
            self.assertTrue((REPO_ROOT / rel[len("canvas/"):]).is_file(), rel)

        self.assertIn("'convergence'", archive_txt)
        self.assertIn("'convergence_start_here.html'", archive_txt)
        self.assertIn("'start_here.html'", archive_txt)
        self.assertIn("'convergence'", install_txt)
        self.assertNotIn("Canvas 1.0.0", launcher_txt)


class TestRC1BlueprintFixes(unittest.TestCase):
    def test_builtin_maps_blueprint_no_id_collision_without_calculate_route(self) -> None:
        fake_defs = {
            "google_maps": {
                "actions": [
                    {"id": "search_place"},
                    {"id": "start_route"},
                ]
            }
        }
        with mock.patch.object(blueprints.action_catalog, "definitions", return_value=fake_defs):
            specs = blueprints._builtin_blueprint_specs()
        ids = [s["id"] for s in specs]
        self.assertEqual(ids.count("bp-builtin-maps-route"), 1)
        self.assertEqual(specs[0]["steps"][1]["action_id"], "start_route")

    def test_compute_content_hash_distinguishes_condition_and_zero_default(self) -> None:
        base = {
            "steps": [{"id": "s1", "app_id": "a", "action_id": "x"}],
            "edges": [{"from": "s1", "to": "s2", "condition": "always"}, {"from": "s1", "to": "s2", "condition": "on_success"}],
            "exposed_params": [{"name": "count", "kind": "int", "required": False, "default": 0, "bindings": []}],
        }
        swapped_edge = {
            **base,
            "edges": [{"from": "s1", "to": "s2", "condition": "on_success"}, {"from": "s1", "to": "s2", "condition": "always"}],
        }
        empty_default = {
            **base,
            "exposed_params": [{"name": "count", "kind": "int", "required": False, "default": "", "bindings": []}],
        }
        self.assertEqual(blueprints.compute_content_hash(base), blueprints.compute_content_hash(swapped_edge))
        self.assertNotEqual(blueprints.compute_content_hash(base), blueprints.compute_content_hash(empty_default))

        other_cond = {
            **base,
            "edges": [{"from": "s1", "to": "s2", "condition": "on_failure"}, {"from": "s1", "to": "s2", "condition": "on_success"}],
        }
        self.assertNotEqual(blueprints.compute_content_hash(base), blueprints.compute_content_hash(other_cond))

    def test_save_blueprint_ignores_whitespace_new_book_name(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-rc1-bp-") as tmp:
            old_data = wb.DATA
            old_preview = wb.PREVIEW_ONLY
            try:
                wb.DATA = Path(tmp)
                wb.PREVIEW_ONLY = False
                wb.setup()
                blueprints.list_books_and_blueprints()
                with wb.transaction() as db:
                    before = db.execute("SELECT COUNT(*) FROM blueprint_books").fetchone()[0]
                fake_defs = {
                    "settings": {
                        "id": "settings",
                        "name": "Settings",
                        "actions": [{"id": "get_brightness", "name": "Get brightness", "fields": []}],
                    }
                }
                with mock.patch.object(blueprints.action_catalog, "definitions", return_value=fake_defs):
                    saved = blueprints.save_blueprint({
                        "name": "Whitespace Book Guard Test",
                        "book_id": "missing-book-id",
                        "new_book_name": "   ",
                        "roles": [{"id": "phone_a", "label": "Phone A"}],
                        "steps": [{
                            "id": "s1",
                            "kind": "action",
                            "role_id": "phone_a",
                            "app_id": "settings",
                            "action_id": "get_brightness",
                            "label": "Get brightness",
                            "inputs": {},
                        }],
                        "edges": [],
                    })
                with wb.transaction() as db:
                    after = db.execute("SELECT COUNT(*) FROM blueprint_books").fetchone()[0]
                    blank_books = db.execute("SELECT COUNT(*) FROM blueprint_books WHERE TRIM(name) = ''").fetchone()[0]
                self.assertEqual(blank_books, 0)
                self.assertEqual(after, before)
                self.assertEqual(saved["book_id"], "missing-book-id")
            finally:
                wb.DATA = old_data
                wb.PREVIEW_ONLY = old_preview


class TestRC1FarmAndProviderReliability(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-rc1-farm-")
        self._old_data = wb.DATA
        self._old_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        with wb.transaction() as db:
            fs.ensure_schema(db)

    def tearDown(self) -> None:
        wb.DATA = self._old_data
        wb.PREVIEW_ONLY = self._old_preview
        self._tmp.cleanup()

    def test_unique_active_lease_index_blocks_duplicate_active_lease(self) -> None:
        dev = fs.register_device({
            "friendly_name": "RC1 Phone",
            "environment_kind": "physical",
            "serial": "RC1-SER-01",
            "availability": "ready",
        })
        with wb.transaction() as db:
            db.execute(
                "INSERT INTO farm_leases (id, device_id, owner, status, created_at, expires_at) VALUES (?, ?, ?, 'active', '2026-12-25T00:00:00Z', '2026-12-25T01:00:00Z')",
                ("lease-a", dev["id"], "owner-a"),
            )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "INSERT INTO farm_leases (id, device_id, owner, status, created_at, expires_at) VALUES (?, ?, ?, 'active', '2026-12-25T00:00:00Z', '2026-12-25T01:00:00Z')",
                    ("lease-b", dev["id"], "owner-b"),
                )

    def test_external_appium_port_reclaimed_only_when_not_busy(self) -> None:
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO farm_appium_pool
                   (port, state, device_id, lease_id, managed_pid, endpoint_url, last_status_json, updated_at)
                   VALUES (4725, 'external', '', '', NULL, 'http://127.0.0.1:4725', '{"stale":true}', '2026-12-25T00:00:00Z')"""
            )
            with mock.patch.object(fs, "_is_port_busy", side_effect=lambda p: p == 4725):
                picked_busy = fs._allocate_appium_port_locked(db, device_id="d1", lease_id="l1", preferred_port=4725, min_port=4725, max_port=4726)
                self.assertEqual(picked_busy, 4726)

            with mock.patch.object(fs, "_is_port_busy", return_value=False):
                picked_reclaimed = fs._allocate_appium_port_locked(db, device_id="d2", lease_id="l2", preferred_port=4725, min_port=4725, max_port=4726)
                self.assertEqual(picked_reclaimed, 4725)
                row = db.execute("SELECT state, lease_id, last_status_json FROM farm_appium_pool WHERE port = 4725").fetchone()
                self.assertEqual(row["state"], "allocated")
                self.assertEqual(row["lease_id"], "l2")
                self.assertEqual(row["last_status_json"], "{}")

    def test_reconnect_device_preserves_concurrent_lease_and_details(self) -> None:
        dev = fs.register_device({
            "friendly_name": "RC1 Reconnect",
            "environment_kind": "physical",
            "serial": "RC1-REC-01",
            "availability": "offline",
            "details": {"note": "initial"},
        })

        def fake_adb(*args, **_kwargs):
            if "reconnect" in args:
                with wb.transaction() as db:
                    db.execute(
                        "UPDATE farm_devices SET active_lease_id = 'lease-live', availability = 'busy', details_json = ? WHERE id = ?",
                        ('{"note":"initial","concurrent":"kept"}', dev["id"]),
                    )
                return "reconnected"
            if "get-state" in args:
                return "device"
            return ""

        with mock.patch.object(wb, "_adb", side_effect=fake_adb):
            res = fs.reconnect_device(dev["id"])
        self.assertTrue(res["reconnected"])
        self.assertEqual(res["availability"], "busy")
        updated = fs.get_device(dev["id"])
        self.assertEqual(updated["active_lease_id"], "lease-live")
        self.assertEqual(updated["availability"], "busy")
        self.assertEqual(updated["details"].get("concurrent"), "kept")

    def test_farm_provider_release_reservation_continues_on_error(self) -> None:
        released: list[str] = []

        class StubService:
            def release_lease(self, flid: str, reason: str = "") -> None:
                if flid == "l1":
                    raise RuntimeError("boom-1")
                released.append(f"{flid}:{reason}")

        provider = fp.FarmDeviceProvider.__new__(fp.FarmDeviceProvider)
        provider._service = StubService()
        provider._lock = __import__("threading").Lock()
        provider._lease_map = {"res-1": ("l1", "l2", "l3")}
        lease = dp.ReservationLease(
            lease_id="res-1",
            device_ids=("d1", "d2", "d3"),
            serials=("s1", "s2", "s3"),
            owner="tester",
            acquired_at="2026-12-25T00:00:00Z",
            fences={},
        )

        with self.assertRaisesRegex(RuntimeError, "boom-1"):
            provider.release_reservation(lease)
        self.assertEqual(released, ["l2:provider_release", "l3:provider_release"])


class TestRC1ProcessAndShutdownFixes(unittest.TestCase):
    def test_process_exists_handles_permission_denied(self) -> None:
        if os.name == "nt":
            fake_k32 = mock.MagicMock()
            fake_k32.OpenProcess.return_value = 0
            with mock.patch("ctypes.WinDLL", return_value=fake_k32), mock.patch("ctypes.set_last_error"), mock.patch("ctypes.get_last_error", return_value=5):
                self.assertTrue(wb.process_exists(12345))
            with mock.patch("ctypes.WinDLL", return_value=fake_k32), mock.patch("ctypes.set_last_error"), mock.patch("ctypes.get_last_error", return_value=87):
                self.assertFalse(wb.process_exists(12345))
        else:
            with mock.patch("os.kill", side_effect=PermissionError("denied")):
                self.assertTrue(wb.process_exists(12345))

    def test_cli_and_server_shutdown_hardening_present(self) -> None:
        cli_txt = (REPO_ROOT / "puma_canvas" / "cli.py").read_text(encoding="utf-8")
        self.assertIn("except subprocess.TimeoutExpired:", cli_txt)
        self.assertIn("proc.kill()", cli_txt)
        self.assertIn("proc.stdout.close()", cli_txt)

        srv_txt = (REPO_ROOT / "server.py").read_text(encoding="utf-8")
        self.assertIn("import signal", srv_txt)
        self.assertIn("SIGTERM", srv_txt)
        self.assertIn("worker.join(timeout=15)", srv_txt)
        self.assertIn("PRAGMA wal_checkpoint(PASSIVE)", srv_txt)

        sched_txt = (REPO_ROOT / "puma_canvas" / "engine" / "scheduler.py").read_text(encoding="utf-8")
        self.assertRegex(sched_txt, r"except BaseException as exc:\s+cancel_event\.set\(\)")


class TestRC1UiAndA11yFixes(unittest.TestCase):
    def test_journal_theme_and_command_palette_grouping(self) -> None:
        jtxt = (REPO_ROOT / "ui" / "modules" / "journal-workspace.js").read_text(encoding="utf-8")
        self.assertIn('document.documentElement?.getAttribute("data-theme")', jtxt)

        match = re.search(r"const actions = \[(.*?)\];", jtxt, flags=re.DOTALL)
        self.assertIsNotNone(match)
        sections = re.findall(r'section:\s*"([^"]+)"', match.group(1))
        # Ensure no section name reappears non-contiguously.
        seen: list[str] = []
        for sec in sections:
            if not seen or seen[-1] != sec:
                self.assertNotIn(sec, seen, f"Split Command Palette section: {sec} in {sections}")
                seen.append(sec)

    def test_settings_help_canvas_css_and_blueprint_library_fixes(self) -> None:
        settings_txt = (REPO_ROOT / "ui" / "modules" / "workbench-settings.js").read_text(encoding="utf-8")
        self.assertIn('"0.9.0-rc.6"', settings_txt)
        self.assertNotIn('"0.6.0-beta.1"', settings_txt)
        self.assertIn('" · RC"', settings_txt)
        self.assertIn("Home, Device Manager, Library, Build, and Journal", settings_txt)

        help_txt = (REPO_ROOT / "ui" / "help.html").read_text(encoding="utf-8")
        self.assertIn("Settings → Audio &amp; Sound", help_txt)
        self.assertNotIn("Click <strong>Sound</strong> in the top-right header", help_txt)

        css_txt = (REPO_ROOT / "ui" / "canvas.css").read_text(encoding="utf-8")
        self.assertIn(':root[data-theme="dark"] #app[data-board-skin="blueprint"]', css_txt)
        self.assertIn('#app[data-theme="dark"][data-board-skin="blueprint"]', css_txt)

        bp_txt = (REPO_ROOT / "ui" / "modules" / "blueprint-library.js").read_text(encoding="utf-8")
        self.assertIn('&quot;format&quot;: &quot;puma-blueprint-v1&quot;', bp_txt)
        self.assertIn("clearImportWarn()", bp_txt)
        self.assertIn('for="savebp-name"', bp_txt)
        self.assertIn('for="book-modal-name"', bp_txt)
        self.assertIn('for="insp-bp-name"', bp_txt)


class TestRC1UxFollowUpFixes(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-rc1-ux-")
        self._old_data = wb.DATA
        self._old_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()

    def tearDown(self) -> None:
        wb.DATA = self._old_data
        wb.PREVIEW_ONLY = self._old_preview
        self._tmp.cleanup()

    def test_rename_scenario_store_validation_and_http_route(self) -> None:
        import json
        import threading
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        import scenario_engine
        import server as srv

        a = scenario_engine.save_scenario({"name": "Alpha Scenario", "nodes": [], "edges": []})
        b = scenario_engine.save_scenario({"name": "Beta Scenario", "nodes": [], "edges": []})
        rev_a = a["revision"]

        # Happy path: updates name + body JSON while preserving revision
        res = scenario_engine.rename_scenario(a["id"], "  Alpha Renamed  ")
        self.assertEqual(res["id"], a["id"])
        self.assertEqual(res["name"], "Alpha Renamed")
        self.assertEqual(res["previous_name"], "Alpha Scenario")
        self.assertEqual(res["revision"], rev_a)
        loaded = scenario_engine.get_scenario(a["id"])
        self.assertEqual(loaded["name"], "Alpha Renamed")
        self.assertEqual(loaded["revision"], rev_a)

        # Validation & conflict guards
        with self.assertRaises(ValueError):
            scenario_engine.rename_scenario(a["id"], "   ")
        with self.assertRaises(ValueError):
            scenario_engine.rename_scenario(a["id"], "x" * 121)
        with self.assertRaises(LookupError):
            scenario_engine.rename_scenario("scn-does-not-exist", "New Name")
        with self.assertRaises(wb.ConflictError):
            scenario_engine.rename_scenario(a["id"], "beta scenario")

        # HTTP POST /api/scenarios/<id>/rename
        httpd = srv.ThreadingHTTPServer(("127.0.0.1", 0), srv.Handler)
        httpd.preview = False
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            def post(path: str, payload: dict) -> tuple[int, dict]:
                req = Request(
                    f"http://127.0.0.1:{port}{path}",
                    data=json.dumps(payload).encode("utf-8"),
                    method="POST",
                    headers={
                        "Content-Type": "application/json",
                        "X-PUMA-Token": srv.TOKEN,
                    },
                )
                try:
                    with urlopen(req, timeout=10) as resp:
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                except HTTPError as err:
                    return err.code, json.loads(err.read().decode("utf-8"))

            status_ok, body_ok = post(f"/api/scenarios/{b['id']}/rename", {"name": "Beta HTTP Renamed"})
            self.assertEqual(status_ok, 200, msg=body_ok)
            self.assertEqual(body_ok["name"], "Beta HTTP Renamed")
            self.assertEqual(scenario_engine.get_scenario(b["id"])["name"], "Beta HTTP Renamed")

            status_dup, _ = post(f"/api/scenarios/{b['id']}/rename", {"name": "alpha renamed"})
            self.assertEqual(status_dup, 409)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_journal_badges_fail_pill_inspector_device_link_and_rename_ui(self) -> None:
        jtxt = (REPO_ROOT / "ui" / "modules" / "journal-workspace.js").read_text(encoding="utf-8")
        row_txt = (REPO_ROOT / "ui" / "journal" / "row.js").read_text(encoding="utf-8")
        insp_txt = (REPO_ROOT / "ui" / "journal" / "inspector.js").read_text(encoding="utf-8")
        shell_txt = (REPO_ROOT / "ui" / "journal" / "shell.js").read_text(encoding="utf-8")
        jcss_txt = (REPO_ROOT / "ui" / "journal" / "tokens.css").read_text(encoding="utf-8")
        graph_txt = (REPO_ROOT / "ui" / "modules" / "graph-renderer.js").read_text(encoding="utf-8")
        board_txt = (REPO_ROOT / "ui" / "modules" / "board-interactions.js").read_text(encoding="utf-8")
        ccss_txt = (REPO_ROOT / "ui" / "canvas.css").read_text(encoding="utf-8")
        canvas_txt = (REPO_ROOT / "ui" / "canvas.js").read_text(encoding="utf-8")
        lib_txt = (REPO_ROOT / "ui" / "modules" / "library-workspace.js").read_text(encoding="utf-8")

        # 1. Reviewed status pill transitions off "Ran · awaiting review" while keeping unreviewed wording
        for txt in (jtxt, row_txt, insp_txt):
            self.assertIn("Ran · confirmed", txt)
            self.assertIn("Ran · awaiting review", txt)
        self.assertIn("executionOutcomeBadge(entry, retracted, e.outcome)", insp_txt)

        # 2. Failed checks pill splits reviewed vs unreviewed
        self.assertIn("unreviewedFailedCount", shell_txt)
        self.assertIn("is-reviewed", shell_txt)
        self.assertIn("failedFilterActive", jtxt)
        self.assertIn(".ov-run-fail-pill.is-reviewed", jcss_txt)
        self.assertIn(".ov-run-fail-pill.is-filter-active", jcss_txt)

        # 3. Inspector toggle updates #ov-bar-1 and closes export hub
        toggle_match = re.search(r"function toggleInspector\(\) \{(.*?)\n  \}", jtxt, flags=re.DOTALL)
        self.assertIsNotNone(toggle_match)
        self.assertIn("renderCtxBar()", toggle_match.group(1))
        self.assertIn("jState.exportOpen = false", toggle_match.group(1))
        self.assertIn("jState.entries[0]", toggle_match.group(1))

        # 4. Build swimlane header hyperlink to Device Manager
        self.assertIn("data-open-device-manager=", graph_txt)
        self.assertIn("ic-canvas-swimlane-device-link", graph_txt)
        self.assertIn("ic-canvas-swimlane-device-link", ccss_txt)
        self.assertIn("data-open-device-manager", board_txt)
        self.assertIn("onOpenDeviceManager:", canvas_txt)

        # 5. Library scenario rename modal + open-in-Build restart warning
        self.assertIn("getOpenBuildScenarioId", canvas_txt)
        self.assertIn("data-lib-rename-scenario", lib_txt)
        self.assertIn("data-lib-rename-form", lib_txt)
        self.assertIn("restart Canvas for the change to take effect", lib_txt)


if __name__ == "__main__":
    unittest.main()
