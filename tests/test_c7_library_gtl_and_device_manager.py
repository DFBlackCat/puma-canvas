"""Cycle 7 Phase 1 tests: Library facade, persistent bundles/upload, GTL snippets, and Device Manager states."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import blueprints
import journal_store
import migrations
import scenario_engine
import server
import workbench as wb
from puma_canvas import farm_service
from puma_canvas import library_service
from puma_canvas import synthetic_studio


class _BaseC7TestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="puma-c7-test-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name).resolve()
        wb.PREVIEW_ONLY = False
        wb.setup()
        farm_service.ensure_schema()
        library_service.ensure_schema()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()


class _HttpC7TestCase(_BaseC7TestCase):
    def setUp(self) -> None:
        super().setUp()
        self._httpd = server.FarmHTTPServer(("127.0.0.1", 0), server.Handler)
        self._httpd.preview = False
        self._port = self._httpd.server_port
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)
        super().tearDown()

    def _req(
        self,
        method: str,
        path: str,
        payload: dict | None = None,
        *,
        token: str | None = None,
    ) -> tuple[int, dict | bytes, dict[str, str]]:
        headers = {"Host": f"127.0.0.1:{self._port}"}
        if method in {"POST", "DELETE"}:
            tok = server.TOKEN if token is None else token
            if tok:
                headers["X-PUMA-Token"] = tok
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            f"http://127.0.0.1:{self._port}{path}",
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                if "application/json" in ctype:
                    return resp.status, json.loads(raw.decode("utf-8")), hdrs
                return resp.status, raw, hdrs
        except urllib.error.HTTPError as err:
            raw = err.read()
            hdrs = {k.lower(): v for k, v in err.headers.items()}
            try:
                return err.code, json.loads(raw.decode("utf-8")), hdrs
            except ValueError:
                return err.code, raw, hdrs


class TestLibraryFacadeAndCompatibility(_BaseC7TestCase):
    def test_schema_idempotency_collections_favourites_and_notes(self) -> None:
        # Calling ensure_schema repeatedly is safe and keeps built-in smart collections.
        library_service.ensure_schema()
        library_service.ensure_schema()
        with wb.transaction() as db:
            migrations.apply_migrations(db)
            cols = db.execute("SELECT collection_id FROM library_collections ORDER BY sort_order").fetchall()
            cids = [str(r["collection_id"]) for r in cols]
        for expected in (
            "COL-DYN-FAV",
            "COL-DYN-RECENT",
            "COL-DYN-SCENARIOS",
            "COL-DYN-BLUEPRINTS",
            "COL-DYN-DATASETS",
            "COL-DYN-READY",
        ):
            self.assertIn(expected, cids)

        scn = scenario_engine.save_scenario(
            {
                "name": "Chrome Brief Check",
                "description": "Visit a local case brief.",
                "nodes": [
                    {
                        "id": "n1",
                        "kind": "action",
                        "app_id": "google_chrome",
                        "action_id": "visit_url",
                        "label": "Open brief",
                        "inputs": {"url_string": "https://example.org/test", "tab_index": 1},
                    }
                ],
                "edges": [],
            }
        )
        key = f"scenario:{scn['id']}"

        # Favourite toggle and explicit set.
        fav_on = library_service.set_favorite(key, is_favorite=True)
        self.assertTrue(fav_on["is_favorite"])
        fav_toggled = library_service.set_favorite(key)
        self.assertFalse(fav_toggled["is_favorite"])
        library_service.set_favorite(key, is_favorite=True)

        # Notes & tags with secret-key check.
        saved_meta = library_service.save_notes(key, notes="Smoke test note", tags=["chrome", "bench", "chrome"])
        self.assertEqual(saved_meta["notes"], "Smoke test note")
        self.assertEqual(saved_meta["tags"], ["bench", "chrome"])

        # Custom collection CRUD and protection of built-in smart collections.
        created = library_service.create_collection("Nightly Smoke")
        cid = created["collection"]["collection_id"]
        self.assertEqual(created["collection"]["kind"], "manual")
        library_service.add_item_to_collection(cid, key)
        queried = library_service.query_items(collection_id=cid)
        self.assertEqual([i["item_key"] for i in queried["items"]], [key])
        self.assertIn("art", queried["items"][0])
        for ak in ("hue", "accent", "pattern", "monogram"):
            self.assertIn(ak, queried["items"][0]["art"])

        library_service.remove_item_from_collection(cid, key)
        self.assertEqual(library_service.query_items(collection_id=cid)["items"], [])

        with self.assertRaises(ValueError):
            library_service.delete_collection("COL-DYN-FAV")
        with self.assertRaises(ValueError):
            library_service.add_item_to_collection("COL-DYN-SCENARIOS", key)

        deleted = library_service.delete_collection(cid)
        self.assertTrue(deleted["deleted"])

        # UI state persistence.
        state = library_service.update_ui_state({"view_mode": "list", "ready_only": True})
        self.assertEqual(state["view_mode"], "list")
        self.assertTrue(state["ready_only"])
        self.assertEqual(library_service.get_ui_state()["view_mode"], "list")

        bp_id = "bp-test-chrome-1"
        bp_body = {
            "id": bp_id,
            "book_id": "book-browsing",
            "name": "Chrome Quick Check",
            "description": "Reusable Chrome navigation blueprint.",
            "category": "Browsing",
            "version": "1.0",
            "revision": 1,
            "content_hash": hashlib.sha256(b"bp-test-chrome-1").hexdigest(),
            "roles": [{"id": "role_a", "label": "Primary Device", "platform": "android"}],
            "steps": [
                {
                    "id": "s1",
                    "role_id": "role_a",
                    "app_id": "google_chrome",
                    "action_id": "visit_url",
                    "label": "Open URL",
                    "inputs": {"url_string": "https://example.org", "tab_index": 1},
                }
            ],
            "edges": [],
        }
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO blueprints(
                     id, book_id, name, version, revision, content_hash, description, author, body, created_at, updated_at
                   ) VALUES (?, ?, ?, '1.0', 1, ?, ?, 'operator', ?, '2026-12-21T10:00:00Z', '2026-12-21T10:00:00Z')""",
                (bp_id, "book-browsing", bp_body["name"], bp_body["content_hash"], bp_body["description"], json.dumps(bp_body)),
            )
        bp_key = f"blueprint:{bp_id}"

        # Smart collections count check.
        boot = library_service.build_bootstrap()
        col_map = {c["collection_id"]: c for c in boot["collections"]}
        self.assertIn(key, col_map["COL-DYN-FAV"]["item_keys"])
        self.assertIn(key, col_map["COL-DYN-SCENARIOS"]["item_keys"])
        self.assertIn(bp_key, col_map["COL-DYN-BLUEPRINTS"]["item_keys"])
        self.assertGreaterEqual(boot["counts"]["blueprints"], 1)
        bp_detail = library_service.get_item_detail(bp_key)
        self.assertEqual(bp_detail["kind"], "blueprint")
        self.assertEqual(bp_detail["item"]["item_key"], bp_key)

    def test_compatibility_matrix_reflects_live_device_states(self) -> None:
        chrome_pkg = [{"package": "com.android.chrome", "name": "Chrome", "app_version": "131.0.0"}]
        d_ready = farm_service.register_device(
            {"friendly_name": "Ready Phone", "environment_kind": "physical", "serial": "SER-RDY", "availability": "ready", "packages": chrome_pkg}
        )
        d_quar = farm_service.register_device(
            {"friendly_name": "Quarantined Phone", "environment_kind": "physical", "serial": "SER-Q", "availability": "ready", "packages": chrome_pkg}
        )
        farm_service.set_operational_state(d_quar["id"], "quarantined", reason="Battery swelling check")
        d_maint = farm_service.register_device(
            {"friendly_name": "Maint Phone", "environment_kind": "physical", "serial": "SER-M", "availability": "ready", "packages": chrome_pkg}
        )
        farm_service.set_operational_state(d_maint["id"], "maintenance", reason="OS upgrade pending")
        d_leased = farm_service.register_device(
            {"friendly_name": "Leased Phone", "environment_kind": "physical", "serial": "SER-L", "availability": "ready", "packages": chrome_pkg}
        )
        farm_service.acquire_lease(d_leased["id"], "operator-a")
        d_offline = farm_service.register_device(
            {"friendly_name": "Offline Phone", "environment_kind": "physical", "serial": "SER-O", "availability": "offline", "packages": chrome_pkg}
        )
        d_incompat = farm_service.register_device(
            {
                "friendly_name": "Missing App Phone",
                "environment_kind": "physical",
                "serial": "SER-INC",
                "availability": "ready",
                "packages": [{"package": "com.android.settings", "name": "Settings", "app_version": "14"}],
            }
        )

        scn = scenario_engine.save_scenario(
            {
                "name": "Compat Matrix Test",
                "nodes": [
                    {
                        "id": "n1",
                        "kind": "action",
                        "app_id": "google_chrome",
                        "action_id": "visit_url",
                        "label": "Open URL",
                        "inputs": {"url_string": "https://example.org", "tab_index": 1},
                    }
                ],
                "edges": [],
            }
        )
        item = library_service.get_item_detail(f"scenario:{scn['id']}")["item"]
        by_dev = {entry["device_id"]: entry["status"] for entry in item["device_matrix"]}
        self.assertEqual(by_dev[d_ready["id"]], "ready")
        self.assertEqual(by_dev[d_quar["id"]], "busy_or_fenced")
        self.assertEqual(by_dev[d_maint["id"]], "busy_or_fenced")
        self.assertEqual(by_dev[d_leased["id"]], "busy_or_fenced")
        self.assertEqual(by_dev[d_offline["id"]], "offline_or_unscanned")
        self.assertEqual(by_dev[d_incompat["id"]], "incompatible")
        self.assertEqual(item["eligible_count"], 1)
        self.assertTrue(item["compat_ready"])


class TestC7HttpEndpoints(_HttpC7TestCase):
    def test_library_rest_endpoints_and_url_decoding(self) -> None:
        scn = scenario_engine.save_scenario(
            {
                "name": "Library HTTP Scenario",
                "nodes": [
                    {
                        "id": "n1",
                        "kind": "action",
                        "app_id": "settings",
                        "action_id": "get_brightness",
                        "label": "Read brightness",
                        "inputs": {},
                    }
                ],
                "edges": [],
            }
        )
        key = f"scenario:{scn['id']}"
        enc_key = urllib.parse.quote(key, safe="")

        st, boot, _ = self._req("GET", "/api/library/bootstrap")
        self.assertEqual(st, 200)
        self.assertIn("collections", boot)
        self.assertIn("items", boot)
        self.assertIn("counts", boot)
        self.assertIn("ui_state", boot)
        self.assertIn("operations", boot)

        st, detail, _ = self._req("GET", f"/api/library/items/{enc_key}")
        self.assertEqual(st, 200)
        self.assertEqual(detail["item"]["item_key"], key)
        self.assertEqual(detail["kind"], "scenario")

        st, fav, _ = self._req("POST", f"/api/library/items/{enc_key}/favorite", {"is_favorite": True})
        self.assertEqual(st, 200)
        self.assertTrue(fav["is_favorite"])

        st, notes, _ = self._req("POST", f"/api/library/items/{enc_key}/notes", {"notes": "Saved via REST", "tags": ["smoke"]})
        self.assertEqual(st, 200)
        self.assertEqual(notes["notes"], "Saved via REST")

        st, col_res, _ = self._req("POST", "/api/library/collections", {"name": "Bench A"})
        self.assertEqual(st, 201)
        cid = col_res["collection"]["collection_id"]

        st, _, _ = self._req("POST", f"/api/library/collections/{cid}/items", {"item_key": key})
        self.assertEqual(st, 201)

        st, filtered, _ = self._req("GET", f"/api/library/items?collection_id={cid}&q=Library")
        self.assertEqual(st, 200)
        self.assertEqual(filtered["filtered_total"], 1)

        st, _, _ = self._req("DELETE", f"/api/library/collections/{cid}/items/{enc_key}")
        self.assertEqual(st, 200)

        st, _, _ = self._req("DELETE", "/api/library/collections/COL-DYN-FAV")
        self.assertEqual(st, 400)

        st, _, _ = self._req("DELETE", f"/api/library/collections/{cid}")
        self.assertEqual(st, 200)

        st, ops, _ = self._req("GET", "/api/library/operations")
        self.assertEqual(st, 200)
        self.assertIn("summary", ops)
        self.assertIn("runs", ops)

        st, ui_st, _ = self._req("POST", "/api/library/ui-state", {"grid_density": "compact"})
        self.assertEqual(st, 200)
        self.assertEqual(ui_st["grid_density"], "compact")

    def test_synthetic_bundles_download_delete_and_upload_dataset(self) -> None:
        # Generate a persistent bundle.
        st, gen, _ = self._req("POST", "/api/synthetic-studio/generate", {"config": {"seed": 77}})
        self.assertEqual(st, 201, msg=gen)
        bid = gen["bundle_id"]
        self.assertTrue(synthetic_studio.SAFE_BUNDLE_ID_RE.fullmatch(bid))

        # Corrupt directory must not break listing.
        bad_dir = wb.DATA / "synthetic_studio" / "studio_s99_deadbeef0000"
        bad_dir.mkdir(parents=True, exist_ok=True)
        (bad_dir / synthetic_studio.MANIFEST_FILENAME).write_text("{corrupt", encoding="utf-8")

        st, listing, _ = self._req("GET", "/api/synthetic-studio/bundles")
        self.assertEqual(st, 200)
        found = next(b for b in listing["bundles"] if b["bundle_id"] == bid)
        self.assertEqual(found["content_origin"], "generated")
        self.assertTrue(found["manifest_sha256"])
        self.assertTrue(found["local_path"])
        self.assertEqual(found["download_url"], f"/api/synthetic-studio/bundles/{bid}/download")

        # Download ZIP with expected headers.
        st, zip_bytes, hdrs = self._req("GET", f"/api/synthetic-studio/bundles/{bid}/download")
        self.assertEqual(st, 200)
        self.assertIn("application/zip", hdrs.get("content-type", ""))
        self.assertIn(f'filename="{bid}.zip"', hdrs.get("content-disposition", ""))
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertIn(synthetic_studio.MANIFEST_FILENAME, names)

        # Reject traversal on download and delete.
        st_bad_dl, _, _ = self._req("GET", "/api/synthetic-studio/bundles/..%2Fsecret/download")
        self.assertIn(st_bad_dl, (400, 404))
        st_bad_del, _, _ = self._req("DELETE", "/api/synthetic-studio/bundles/..%2Fsecret")
        self.assertIn(st_bad_del, (400, 404))

        # Upload a user-supplied CSV dataset via JSON base64 payload.
        csv_text = "sender,recipient,body\nalice,bob,Uploaded test message\n"
        st, uploaded, _ = self._req(
            "POST",
            "/api/synthetic/upload-dataset",
            {
                "filename": "messages.csv",
                "content_base64": base64.b64encode(csv_text.encode("utf-8")).decode("ascii"),
                "kind": "auto",
                "target_role": "device_a",
            },
        )
        self.assertEqual(st, 201, msg=uploaded)
        self.assertEqual(uploaded["content_origin"], "user_supplied")
        self.assertFalse(uploaded["is_synthetic"])
        import_id = uploaded["import_id"]

        # Both generated bundle and user-supplied upload appear distinctly in Library Datasets & Packs.
        st, ds_page, _ = self._req("GET", "/api/library/items?collection_id=COL-DYN-DATASETS")
        self.assertEqual(st, 200)
        by_id = {i["entity_id"]: i for i in ds_page["items"]}
        self.assertEqual(by_id[bid]["content_origin"], "generated")
        self.assertEqual(by_id[import_id]["content_origin"], "user_supplied")
        self.assertFalse(by_id[import_id]["is_synthetic"])
        self.assertEqual(len(by_id[import_id]["items_preview"]), 1)

        # Reject secret key, traversal filename, and unsafe extension.
        st_sec, _, _ = self._req(
            "POST",
            "/api/synthetic/upload-dataset",
            {
                "filename": "bad.csv",
                "content_base64": base64.b64encode(b"a,b\n1,2\n").decode("ascii"),
                "password": "should-be-rejected",
            },
        )
        self.assertEqual(st_sec, 400)
        st_trav, _, _ = self._req(
            "POST",
            "/api/synthetic/upload-dataset",
            {"filename": "../escape.csv", "content_base64": base64.b64encode(b"a\n1\n").decode("ascii")},
        )
        self.assertEqual(st_trav, 400)
        st_ext, _, _ = self._req(
            "POST",
            "/api/synthetic/upload-dataset",
            {"filename": "run.exe", "content_base64": base64.b64encode(b"MZ").decode("ascii")},
        )
        self.assertEqual(st_ext, 400)

        # Reject CSRF-less delete, then delete bundle and import cleanly.
        st_nocsrf, _, _ = self._req("DELETE", f"/api/synthetic-studio/bundles/{bid}", token="")
        self.assertEqual(st_nocsrf, 403)
        st_del, res_del, _ = self._req("DELETE", f"/api/synthetic-studio/bundles/{bid}")
        self.assertEqual(st_del, 200)
        self.assertTrue(res_del["deleted"])
        st_del_imp, res_del_imp, _ = self._req("DELETE", f"/api/synthetic-studio/imports/{import_id}")
        self.assertEqual(st_del_imp, 200)
        self.assertTrue(res_del_imp["deleted"])

        # Folder-path import-dataset also persists import_summary.json for Library discovery.
        in_dir = wb.DATA / "manual_folder"
        in_dir.mkdir(parents=True, exist_ok=True)
        local_csv = in_dir / "folder_notes.csv"
        local_csv.write_text("sender,recipient,body\nalice,bob,Folder import note\n", encoding="utf-8")
        st_imp, imp_res, _ = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(local_csv), "allowed_root": str(in_dir), "copy_files": False},
        )
        self.assertEqual(st_imp, 200, msg=imp_res)
        self.assertEqual(imp_res["content_origin"], "user_supplied")
        self.assertIn("import_id", imp_res)
        st_ds2, ds_page2, _ = self._req("GET", "/api/library/items?collection_id=COL-DYN-DATASETS")
        self.assertEqual(st_ds2, 200)
        self.assertIn(imp_res["import_id"], {i["entity_id"] for i in ds_page2["items"]})

    def test_gtl_capture_snippet_nonempty_empty_and_journal_suffix(self) -> None:
        run_dir = wb.DATA / "runs" / "run-gtl-test"
        run_dir.mkdir(parents=True, exist_ok=True)
        nonempty_log = run_dir / "session_01.gtl"
        nonempty_bytes = b"LINE 1 driver start\nLINE 2 ok\n"
        nonempty_log.write_bytes(nonempty_bytes)

        empty_log = run_dir / "puma_gtl.log"
        empty_log.write_bytes(b"")

        results_payload = {
            "metadata": {"attempt_id": "att-1"},
            "scenarios": {
                "driver-start": {
                    "execution_stage": "pre_activity_not_started",
                    "outcome_status": "driver_start_failed",
                    "reconciliation_reason": "Driver session did not start.",
                    "diagnostics": {
                        "exception_type": "WebDriverException",
                        "exception_message": "Could not connect to Appium server.",
                        "execution_stage": "pre_activity_not_started",
                        "outcome_status": "driver_start_failed",
                        "reconciliation_reason": "Driver session did not start.",
                    },
                }
            },
        }
        (run_dir / "results.json").write_text(json.dumps(results_payload), encoding="utf-8")

        run_body = {
            "id": "run-gtl-1",
            "run_label": "GTL test run",
            "started": "2026-12-21T10:00:00Z",
            "case_rows": [],
            "events": [],
            "artifacts": [
                {
                    "name": nonempty_log.name,
                    "kind": "Log",
                    "path": str(nonempty_log),
                    "size": len(nonempty_bytes),
                    "sha256": hashlib.sha256(nonempty_bytes).hexdigest(),
                },
                {
                    "name": empty_log.name,
                    "kind": "Log",
                    "path": str(empty_log),
                    "size": 0,
                    "sha256": hashlib.sha256(b"").hexdigest(),
                },
            ],
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT INTO runs(id, source, imported, body) VALUES (?, ?, ?, ?)",
                ("run-gtl-1", str(run_dir), "2026-12-21T10:01:00Z", json.dumps(run_body)),
            )

        # journal_store.read_evidence_snippet accepts .gtl.
        js_snip = journal_store.read_evidence_snippet(str(nonempty_log))
        self.assertTrue(js_snip["ok"])
        self.assertEqual(js_snip["suffix"], ".gtl")
        self.assertIn("LINE 1 driver start", js_snip["snippet"])

        # /api/capture/<run_id>/<idx> serves .gtl inline as text/plain.
        st_cap, cap_body, cap_hdrs = self._req("GET", "/api/capture/run-gtl-1/0")
        self.assertEqual(st_cap, 200)
        self.assertIn("text/plain", cap_hdrs.get("content-type", ""))
        self.assertIn(b"LINE 2 ok", cap_body)

        # Non-empty capture-snippet.
        st, snip, _ = self._req("GET", "/api/journal/capture-snippet?url=/api/capture/run-gtl-1/0&max_bytes=65536&max_lines=400")
        self.assertEqual(st, 200)
        self.assertFalse(snip["is_empty"])
        self.assertEqual(snip["empty_reason"], "")
        self.assertIsNone(snip["diagnostic_fallback"])
        self.assertIn("LINE 1 driver start", snip["snippet"])

        # 0-byte pre-driver GTL log returns is_empty + diagnostic_fallback from sibling results.json.
        st, esnip, _ = self._req("GET", "/api/journal/capture-snippet?url=/api/capture/run-gtl-1/1")
        self.assertEqual(st, 200)
        self.assertTrue(esnip["is_empty"])
        self.assertEqual(esnip["empty_reason"], "GTL log is empty — execution stopped before the driver started.")
        fb = esnip["diagnostic_fallback"]
        self.assertIsInstance(fb, dict)
        self.assertEqual(fb["run_id"], "run-gtl-1")
        self.assertEqual(fb["exception_type"], "WebDriverException")
        self.assertEqual(fb["execution_stage"], "pre_activity_not_started")
        self.assertEqual(fb["outcome_status"], "driver_start_failed")

        # Invalid URLs rejected.
        for bad_url in (
            "/api/capture/../../etc/passwd",
            "http://example.com/api/capture/run-gtl-1/0",
            "/api/capture/run-gtl-1/0?download=1",
        ):
            q = urllib.parse.urlencode({"url": bad_url})
            st_bad, _, _ = self._req("GET", f"/api/journal/capture-snippet?{q}")
            self.assertEqual(st_bad, 400, msg=bad_url)

    def test_device_operational_state_and_reset_readiness(self) -> None:
        dev = farm_service.register_device(
            {"friendly_name": "Reset Test Pixel", "environment_kind": "physical", "serial": "RST-01", "availability": "ready"}
        )
        did = dev["id"]
        self.assertEqual(dev["operational_state"], "available")

        st, updated, _ = self._req(
            "POST",
            f"/api/farm/devices/{did}/operational-state",
            {"operational_state": "quarantined", "reason": "Suspected cable fault"},
        )
        self.assertEqual(st, 200)
        self.assertEqual(updated["operational_state"], "quarantined")

        st_bad, _, _ = self._req(
            "POST",
            f"/api/farm/devices/{did}/operational-state",
            {"operational_state": "broken"},
        )
        self.assertEqual(st_bad, 400)

        events = farm_service.list_device_events(did)
        op_evt = next(e for e in events if e["event_type"] == "operational_state_changed")
        self.assertEqual(op_evt["details"]["from"], "available")
        self.assertEqual(op_evt["details"]["to"], "quarantined")
        self.assertEqual(op_evt["details"]["changes"][0]["field"], "operational_state")

        # Initially ready to reset.
        st, rr0, _ = self._req("GET", f"/api/farm/devices/{did}/reset-readiness")
        self.assertEqual(st, 200)
        self.assertTrue(rr0["ready_to_reset"])
        self.assertEqual(rr0["blockers"], [])

        # Add an account alias -> warning only, still ready_to_reset.
        farm_service.upsert_account_alias(
            did,
            {"app_id": "google", "app_name": "Google", "account_alias": "lab-user", "email": "lab@example.org", "status": "ready"},
        )
        st, rr1, _ = self._req("GET", f"/api/farm/devices/{did}/reset-readiness")
        self.assertEqual(st, 200)
        self.assertTrue(rr1["ready_to_reset"])
        self.assertEqual(len(rr1["active_accounts"]), 1)
        self.assertEqual(len(rr1["warnings"]), 1)
        self.assertIn("Factory Reset Protection", rr1["warnings"][0]["message"])

        # Quarantined device cannot be leased (409).
        with self.assertRaises(farm_service.LeaseConflictError):
            farm_service.acquire_lease(did, "operator-q")
        st_ql, q_err, _ = self._req("POST", "/api/farm/leases/acquire", {"device_id": did, "owner": "operator-q"})
        self.assertEqual(st_ql, 409)
        self.assertIn("quarantined", q_err["error"])

        # Restore to available so leasing succeeds, then check reset blockers.
        farm_service.set_operational_state(did, "available", reason="Cable replaced")
        lease = farm_service.acquire_lease(did, "operator-z")
        with wb.transaction() as db:
            db.execute(
                """INSERT INTO scenario_runs(id, scenario_id, scenario_revision, state, started_at, summary, validation_json)
                   VALUES ('srun-active-1', 'scn-1', 1, 'running', '2026-12-21T10:00:00Z', 'Running', '{}')"""
            )
            db.execute(
                """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                   VALUES ('srun-active-1', 'n1', ?, 1, 'running')""",
                (did,),
            )
            db.execute(
                """INSERT INTO scenario_runs(id, scenario_id, scenario_revision, state, started_at, summary, validation_json)
                   VALUES ('srun-paused-1', 'scn-1', 1, 'paused', '2026-12-21T10:05:00Z', 'Paused', '{}')"""
            )
            db.execute(
                """INSERT INTO scenario_node_runs(scenario_run_id, node_id, device_id, attempt, state)
                   VALUES ('srun-paused-1', 'n1', ?, 1, 'paused')""",
                (did,),
            )
        st, rr2, _ = self._req("GET", f"/api/farm/devices/{did}/reset-readiness")
        self.assertEqual(st, 200)
        self.assertFalse(rr2["ready_to_reset"])
        self.assertEqual(len(rr2["active_leases"]), 1)
        self.assertEqual(len(rr2["active_runs"]), 2)
        self.assertEqual({r["state"] for r in rr2["active_runs"]}, {"running", "paused"})
        self.assertEqual(len(rr2["blockers"]), 3)

        # Server-side reset guard refuses active lease / active or paused run with 409.
        with self.assertRaises(farm_service.LeaseConflictError):
            farm_service.reset_device_generation(did, reason="should fail while leased")
        farm_service.release_lease(lease["id"])
        # Still blocked by running + paused scenario runs.
        with self.assertRaises(farm_service.LeaseConflictError):
            farm_service.reset_device_generation(did, reason="should fail while paused")
        with wb.transaction() as db:
            db.execute("UPDATE scenario_runs SET state = 'completed' WHERE id = 'srun-active-1'")
        # Still blocked by paused run alone.
        st_pr, pr_err, _ = self._req(
            "POST",
            f"/api/farm/devices/{did}/reset-generation",
            {"reason": "blocked by paused run"},
        )
        self.assertEqual(st_pr, 409, msg=pr_err)
        self.assertIn("paused", pr_err["error"])
        with wb.transaction() as db:
            db.execute("UPDATE scenario_runs SET state = 'completed' WHERE id = 'srun-paused-1'")
        farm_service.set_operational_state(did, "quarantined", reason="Re-check summary")
        summary = farm_service.get_summary()
        self.assertEqual(summary["quarantined"], 1)
        self.assertEqual(summary["operational_states"]["quarantined"], 1)

    def test_phase1_security_hardening_regressions(self) -> None:
        # 1. Capture snippet integrity + root confinement + raw capture 404.
        outside_dir = Path(tempfile.mkdtemp(prefix="puma-c7-outside-"))
        try:
            outside_file = outside_dir / "secret.log"
            outside_bytes = b"outside secret\n"
            outside_file.write_bytes(outside_bytes)

            run_dir = wb.DATA / "runs" / "run-sec-1"
            run_dir.mkdir(parents=True, exist_ok=True)
            unhashed = run_dir / "unhashed.log"
            unhashed.write_bytes(b"hello\n")
            run_body = {
                "id": "run-sec-1",
                "run_label": "Sec run",
                "started": "2026-12-21T10:00:00Z",
                "case_rows": [],
                "events": [],
                "artifacts": [
                    {"name": "unhashed.log", "kind": "Log", "path": str(unhashed), "size": 6, "sha256": ""},
                    {
                        "name": "secret.log",
                        "kind": "Log",
                        "path": str(outside_file),
                        "size": len(outside_bytes),
                        "sha256": hashlib.sha256(outside_bytes).hexdigest(),
                    },
                ],
            }
            with wb.transaction() as db:
                db.execute(
                    "INSERT INTO runs(id, source, imported, body) VALUES (?, ?, ?, ?)",
                    ("run-sec-1", str(run_dir), "2026-12-21T10:01:00Z", json.dumps(run_body)),
                )
            st_no_sha, _, _ = self._req("GET", "/api/journal/capture-snippet?url=/api/capture/run-sec-1/0")
            self.assertEqual(st_no_sha, 400)
            st_escape, _, _ = self._req("GET", "/api/journal/capture-snippet?url=/api/capture/run-sec-1/1")
            self.assertEqual(st_escape, 403)
            st_raw_404, _, _ = self._req("GET", "/api/capture/run-sec-1/999")
            self.assertEqual(st_raw_404, 404)

            # Symlink capture artefact check (only if OS permits symlink creation).
            sym_path = run_dir / "linked.log"
            try:
                sym_path.symlink_to(outside_file)
                run_body["artifacts"].append({
                    "name": "linked.log",
                    "kind": "Log",
                    "path": str(sym_path),
                    "size": len(outside_bytes),
                    "sha256": hashlib.sha256(outside_bytes).hexdigest(),
                })
                with wb.transaction() as db:
                    db.execute("UPDATE runs SET body = ? WHERE id = 'run-sec-1'", (json.dumps(run_body),))
                st_sym, _, _ = self._req("GET", "/api/journal/capture-snippet?url=/api/capture/run-sec-1/2")
                self.assertEqual(st_sym, 403)
            except OSError:
                pass
        finally:
            import shutil
            shutil.rmtree(outside_dir, ignore_errors=True)

        # 2. _handle() maps sqlite3 locked/busy -> 503 and DatabaseError -> 500 JSON.
        with mock.patch.object(library_service, "update_ui_state", side_effect=sqlite3.OperationalError("database is locked")):
            st_503, body_503, _ = self._req("POST", "/api/library/ui-state", {"view_mode": "list"})
            self.assertEqual(st_503, 503)
            self.assertIn("busy", body_503["error"].lower())
        with mock.patch.object(library_service, "update_ui_state", side_effect=sqlite3.DatabaseError("malformed")):
            st_500, body_500, _ = self._req("POST", "/api/library/ui-state", {"view_mode": "list"})
            self.assertEqual(st_500, 500)
            self.assertIn("error", body_500)

        # 3. /api/synthetic/import-dataset confines output_dir strictly under DATA/synthetic_imports.
        in_dir = Path(self._tmpdir.name) / "imp_in"
        in_dir.mkdir(parents=True, exist_ok=True)
        src_csv = in_dir / "rows.csv"
        src_csv.write_text("sender,recipient,body\na,b,hi\n", encoding="utf-8")
        bad_out = Path(self._tmpdir.name) / "escape_out"
        st_bad_out, _, _ = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(src_csv), "allowed_root": str(in_dir), "output_dir": str(bad_out), "copy_files": True},
        )
        self.assertEqual(st_bad_out, 400)
        self.assertFalse(bad_out.exists())
        st_trav_out, _, _ = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(src_csv), "allowed_root": str(in_dir), "output_dir": "../escape", "copy_files": True},
        )
        self.assertEqual(st_trav_out, 400)
        good_out = wb.DATA / "synthetic_imports" / "import_abcdef123456"
        st_good_out, body_good_out, _ = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(src_csv), "allowed_root": str(in_dir), "output_dir": str(good_out), "copy_files": True},
        )
        self.assertEqual(st_good_out, 200, msg=body_good_out)
        self.assertTrue(Path(body_good_out["output_dir"]).resolve().is_relative_to((wb.DATA / "synthetic_imports").resolve()))

        # 4. Multi-file upload case-colliding filenames produce distinct files on Windows.
        b64_a = base64.b64encode(b"sender,recipient,body\na,b,first\n").decode("ascii")
        b64_b = base64.b64encode(b"sender,recipient,body\na,b,second\n").decode("ascii")
        st_up, up_res, _ = self._req(
            "POST",
            "/api/synthetic/upload-dataset",
            {
                "kind": "auto",
                "files": [
                    {"filename": "Notes.csv", "content_base64": b64_a},
                    {"filename": "notes.csv", "content_base64": b64_b},
                ],
            },
        )
        self.assertEqual(st_up, 201, msg=up_res)
        src_files = sorted(p.name.casefold() for p in (wb.DATA / "synthetic_imports" / up_res["import_id"] / "source").iterdir())
        self.assertEqual(len(src_files), 2)
        self.assertIn("notes.csv", src_files)
        self.assertIn("notes_2.csv", src_files)

        # 5. Readiness refresh preserves concurrent manual profile edits inside final write txn.
        dev = farm_service.register_device(
            {"friendly_name": "Race Pixel", "environment_kind": "physical", "serial": "RACE-01", "availability": "ready"}
        )
        did = dev["id"]

        def _concurrent_profile_edit(_serial: str) -> dict:
            farm_service.update_device_profile(did, {"carrier": "LabTel", "account_note": "Keep this edit"})
            return {"battery_pct": 77, "charging": True}

        with (
            mock.patch.object(farm_service, "_probe_battery", side_effect=_concurrent_profile_edit),
            mock.patch.object(farm_service, "_probe_storage_free_mb", return_value=4096),
            mock.patch.object(farm_service, "_probe_resolution", return_value="1080x2400"),
            mock.patch.object(
                farm_service,
                "_measure_live_clock_offset",
                return_value={
                    "device_time_utc": "2026-12-21T10:00:00Z",
                    "host_time_utc": "2026-12-21T10:00:00Z",
                    "clock_offset_ms": 12,
                    "clock_source": "adb_date",
                    "clock_measurement_error": "",
                },
            ),
        ):
            refreshed = farm_service.refresh_device_readiness(did, probe_adb=True)
        self.assertEqual(refreshed["device"]["profile"]["carrier"], "LabTel")
        self.assertIn("carrier", refreshed["device"]["profile"]["manual_overrides"])
        self.assertEqual(refreshed["device"]["details"]["clock_source"], "adb_date")
        self.assertEqual(refreshed["device"]["battery_pct"], 77)

        # 6. Partial v11 migration idempotency (handset_context_json already present at user_version=10).
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        try:
            migrations.apply_migrations(conn)
            conn.execute("DROP INDEX IF EXISTS handset_check_scope")
            conn.execute("DROP TRIGGER IF EXISTS handset_check_no_update")
            conn.execute("DROP TRIGGER IF EXISTS handset_check_no_delete")
            conn.execute("DELETE FROM schema_migrations WHERE version >= 11")
            conn.execute("PRAGMA user_version = 10")
            cols_before = {r[1] for r in conn.execute("PRAGMA table_info(step_verifications)").fetchall()}
            self.assertIn("handset_context_json", cols_before)
            ver = migrations.apply_migrations(conn)
            self.assertGreaterEqual(ver, 11)
        finally:
            conn.close()

        # 7. Synthetic preview symlink rejection.
        studio_root = wb.DATA / "synthetic_studio"
        imp_root = wb.DATA / "synthetic_imports"
        gen_st, gen_res, _ = synthetic_studio.handle_synthetic_studio_route(
            "POST",
            "/api/synthetic-studio/generate",
            {"config": synthetic_studio.default_studio_config()},
            output_root=studio_root,
            imports_root=imp_root,
        )
        self.assertEqual(gen_st, 201)
        bdir = studio_root / gen_res["bundle_id"]
        ext_html = Path(self._tmpdir.name) / "ext.html"
        ext_html.write_text("<html>secret</html>", encoding="utf-8")
        prev_file = bdir / synthetic_studio.PREVIEW_FILENAME
        prev_file.unlink()
        try:
            prev_file.symlink_to(ext_html)
            ps_st, _, _ = synthetic_studio.handle_synthetic_studio_route(
                "GET",
                f"/api/synthetic-studio/preview/{gen_res['bundle_id']}/preview.html",
                output_root=studio_root,
                imports_root=imp_root,
            )
            self.assertEqual(ps_st, 403)
        except OSError:
            pass

        # 8. library_service.update_ui_state atomically preserves unpatched keys.
        library_service.update_ui_state({"view_mode": "compact", "ready_only": True})
        st_ui = library_service.update_ui_state({"sort_by": "title_asc"})
        self.assertEqual(st_ui["view_mode"], "compact")
        self.assertTrue(st_ui["ready_only"])
        self.assertEqual(st_ui["sort_by"], "title_asc")


if __name__ == "__main__":
    unittest.main()
