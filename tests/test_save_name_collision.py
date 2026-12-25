"""Tests for name-collision detection and explicit overwrite confirmation on save."""

from __future__ import annotations

import contextlib
import json
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path

import action_catalog
import blueprints
import scenario_engine
import server
import workbench as wb
from puma_canvas import farm_service
from puma_canvas import library_service


_DETACHED_SETTINGS_DEFS = {
    "settings": {
        "id": "settings",
        "name": "Settings",
        "package": "com.android.settings",
        "platform": "android",
        "version": "15",
        "module": "puma.apps.android.settings.settings",
        "class_name": "AndroidSettings",
        "ref": "7.1.0",
        "commit": "bundle-detached-settings",
        "integration_class": "Native",
        "session_fields": [],
        "needs_journal": False,
        "requires_account": False,
        "actions": [
            {
                "id": "get_brightness",
                "label": "Get brightness",
                "kind": "action",
                "description": "Read current display brightness percentage.",
                "fields": [],
                "return_type": "int",
                "verification_capable": True,
                "requires_recipient": False,
                "requires_fixture": False,
                "output": {"has_output": True, "type": "integer", "return_type": "int", "nullable": False, "subfields_allowed": False, "device_local_file": False, "reason": ""},
            }
        ],
    }
}


def _sample_scenario(name: str, *, scenario_id: str | None = None, seed: int = 1) -> dict:
    body = {
        "name": name,
        "seed": seed,
        "nodes": [
            {
                "id": "n1",
                "app_id": "settings",
                "action_id": "get_brightness",
                "label": "Check brightness",
                "x": 120,
                "y": 140,
                "inputs": {},
            }
        ],
        "edges": [],
    }
    if scenario_id:
        body["id"] = scenario_id
    return body


class SaveNameCollisionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import action_catalog
        action_catalog.definitions(wb.RESEARCH)

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="puma-collision-test-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        self._defs_patch = (
            mock.patch.object(action_catalog, "definitions", return_value=_DETACHED_SETTINGS_DEFS)
            if "settings" not in action_catalog.definitions(wb.RESEARCH)
            else contextlib.nullcontext()
        )
        self._defs_patch.__enter__()
        wb.DATA = Path(self._tmpdir.name).resolve()
        wb.PREVIEW_ONLY = False
        wb.setup()
        farm_service.ensure_schema()
        library_service.ensure_schema()
        self._httpd = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
        self._httpd.preview = False
        self._port = self._httpd.server_port
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)
        self._defs_patch.__exit__(None, None, None)
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def _post(self, path: str, payload: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self._port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Host": f"127.0.0.1:{self._port}",
                "Content-Type": "application/json",
                "X-PUMA-Token": server.TOKEN,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_scenario_collision_detected_case_insensitive_and_trimmed(self) -> None:
        status, first = self._post("/api/scenarios", _sample_scenario("Morning Smoke Test"))
        self.assertEqual(status, 201)

        collision_payload = _sample_scenario("  morning smoke test  ", seed=9)
        collision_payload["check_name_collision"] = True
        status, body = self._post("/api/scenarios", collision_payload)
        self.assertEqual(status, 409)
        self.assertIn("Are you sure you want to overwrite it?", body["error"])
        current = body["current"]
        self.assertEqual(current["conflict_type"], "name_collision")
        self.assertEqual(current["kind"], "scenario")
        self.assertEqual(current["existing"]["id"], first["id"])
        self.assertEqual(current["existing"]["revision"], 1)

        saved_list = scenario_engine.list_scenarios()
        self.assertEqual(len(saved_list), 1)
        self.assertEqual(saved_list[0]["id"], first["id"])
        self.assertEqual(saved_list[0]["revision"], 1)
        self.assertEqual(saved_list[0]["seed"], 1)

    def test_resaving_same_scenario_id_does_not_collide(self) -> None:
        status, first = self._post("/api/scenarios", _sample_scenario("Morning Smoke Test"))
        self.assertEqual(status, 201)

        update_payload = _sample_scenario("Morning Smoke Test", scenario_id=first["id"], seed=4)
        update_payload["expected_revision"] = first["revision"]
        update_payload["check_name_collision"] = True
        status, updated = self._post("/api/scenarios", update_payload)
        self.assertEqual(status, 201)
        self.assertEqual(updated["id"], first["id"])
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["seed"], 4)

    def test_scenario_confirm_overwrite_preserves_revision_history(self) -> None:
        status, first = self._post("/api/scenarios", _sample_scenario("Alpha Run", seed=2))
        self.assertEqual(status, 201)

        overwrite_payload = _sample_scenario("Alpha Run", seed=7)
        overwrite_payload["expected_revision"] = first["revision"]
        overwrite_payload["confirm_overwrite"] = True
        overwrite_payload["overwrite_existing_id"] = first["id"]
        status, overwritten = self._post("/api/scenarios", overwrite_payload)
        self.assertEqual(status, 201)
        self.assertEqual(overwritten["id"], first["id"])
        self.assertEqual(overwritten["revision"], 2)
        self.assertEqual(overwritten["seed"], 7)

        saved_list = scenario_engine.list_scenarios()
        self.assertEqual(len(saved_list), 1)
        with wb.transaction() as db:
            revs = db.execute(
                "SELECT revision, body FROM scenario_revisions WHERE scenario_id = ? ORDER BY revision",
                (first["id"],),
            ).fetchall()
        self.assertEqual(len(revs), 2)
        self.assertEqual(revs[0]["revision"], 1)
        self.assertEqual(json.loads(revs[0]["body"])["seed"], 2)
        self.assertEqual(revs[1]["revision"], 2)
        self.assertEqual(json.loads(revs[1]["body"])["seed"], 7)

    def test_legacy_save_without_flag_remains_compatible(self) -> None:
        first = scenario_engine.save_scenario(_sample_scenario("Legacy Plan"))
        second = scenario_engine.save_scenario(_sample_scenario("Legacy Plan"))
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(scenario_engine.list_scenarios()), 2)

    def test_blueprint_from_scenario_collision_does_not_orphan_new_book(self) -> None:
        status, first = self._post(
            "/api/blueprints/from-scenario",
            {
                "scenario": _sample_scenario("Source Plan"),
                "name": "Check Brightness Flow",
                "version": "1.0",
                "save": True,
                "check_name_collision": True,
            },
        )
        self.assertEqual(status, 201)
        books_before = len(blueprints.list_books_and_blueprints()["books"])

        status, body = self._post(
            "/api/blueprints/from-scenario",
            {
                "scenario": _sample_scenario("Source Plan"),
                "name": "  check brightness flow ",
                "new_book": {"name": "Should Not Exist", "icons": ["book"]},
                "save": True,
                "check_name_collision": True,
            },
        )
        self.assertEqual(status, 409)
        self.assertIn("Are you sure you want to overwrite it?", body["error"])
        current = body["current"]
        self.assertEqual(current["conflict_type"], "name_collision")
        self.assertEqual(current["kind"], "blueprint")
        self.assertEqual(current["existing"]["id"], first["id"])
        self.assertEqual(len(blueprints.list_books_and_blueprints()["books"]), books_before)

        status, overwritten = self._post(
            "/api/blueprints/from-scenario",
            {
                "scenario": _sample_scenario("Source Plan"),
                "name": "Check Brightness Flow",
                "save": True,
                "confirm_overwrite": True,
                "overwrite_existing_id": first["id"],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(overwritten["id"], first["id"])
        self.assertEqual(overwritten["revision"], first["revision"] + 1)
        self.assertGreaterEqual(len(overwritten["revisions"]), 2)

    def test_direct_blueprint_save_collision_and_overwrite(self) -> None:
        status, first = self._post(
            "/api/blueprints/from-scenario",
            {
                "scenario": _sample_scenario("Source Plan"),
                "name": "Direct BP",
                "version": "1.0",
                "save": True,
            },
        )
        self.assertEqual(status, 201)
        clone = dict(first)
        clone.pop("id", None)
        clone.pop("revisions", None)
        clone["name"] = "  direct bp "
        status, body = self._post(
            "/api/blueprints",
            {"blueprint": clone, "check_name_collision": True},
        )
        self.assertEqual(status, 409)
        self.assertEqual(body["current"]["conflict_type"], "name_collision")
        self.assertEqual(body["current"]["existing"]["id"], first["id"])

        status, overwritten = self._post(
            "/api/blueprints",
            {
                "blueprint": clone,
                "confirm_overwrite": True,
                "overwrite_existing_id": first["id"],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(overwritten["id"], first["id"])
        self.assertEqual(overwritten["revision"], first["revision"] + 1)


if __name__ == "__main__":
    unittest.main()
