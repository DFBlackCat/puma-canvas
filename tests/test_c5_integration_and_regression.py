"""Cycle 5 integration, regression runner, and packaging verification tests."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import journal_store as js
from puma_canvas import expected_outcomes as eo
from puma_canvas import farm_service as fs
from puma_canvas import synthetic_core as sc
from puma_canvas import synthetic_studio as studio
from puma_canvas import virtual_regression_lab as vrl
import scenario_engine as se
import server as srv
from tests import run_virtual_regression_lab as rvrl
import workbench as wb

EXPECTED_C5_RUNTIME_FILES = (
    "canvas/puma_canvas/synthetic_core/__init__.py",
    "canvas/puma_canvas/synthetic_core/__main__.py",
    "canvas/puma_canvas/synthetic_core/spec.py",
    "canvas/puma_canvas/synthetic_core/generator.py",
    "canvas/puma_canvas/synthetic_core/media.py",
    "canvas/puma_canvas/synthetic_core/importers.py",
    "canvas/puma_canvas/synthetic_core/cli.py",
    "canvas/puma_canvas/expected_outcomes.py",
    "canvas/puma_canvas/persistent_appium.py",
    "canvas/puma_canvas/controlled_browser_harness.py",
    "canvas/puma_canvas/virtual_regression_lab.py",
    "canvas/puma_canvas/farm_provider.py",
    "canvas/puma_canvas/farm_service.py",
    "canvas/puma_canvas/avd_manager.py",
)


class Cycle5IntegrationBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="puma_c5_int_")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name) / "data"
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()


class ServerRouteIntegrationTests(Cycle5IntegrationBase):
    def setUp(self) -> None:
        super().setUp()
        self.httpd = srv.FarmHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.httpd.preview = False
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        super().tearDown()

    def _req(self, method: str, path: str, body: dict | None = None, *, token: str | None = None):
        headers = {"Host": f"127.0.0.1:{self.port}"}
        data = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            if token != "":
                headers["X-PUMA-Token"] = srv.TOKEN if token is None else token
            data = json.dumps(body if body is not None else {}).encode("utf-8")
        req = Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=10) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw.decode("utf-8")
                return resp.status, parsed
        except HTTPError as err:
            raw = err.read()
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except ValueError:
                parsed = raw.decode("utf-8", errors="replace")
            return err.code, parsed

    def test_all_seven_farm_routes_dispatched(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Disposable Route Unit",
            "environment_kind": "virtual",
            "serial": "emulator-5580",
            "availability": "ready",
            "details": {"avd_name": "PUMA_Farm_Disposable_Route", "disposable": True},
        })
        did = dev["id"]
        bundle_dir = Path(self._tmpdir.name) / "bundle"
        studio.generate_studio_bundle(studio.default_studio_config(seed=11), bundle_dir)

        st, tr_post = self._req(
            "POST",
            f"/api/farm/devices/{did}/environment-transitions",
            {"event_type": "snapshot_restored", "snapshot_name": "clean_baseline"},
        )
        self.assertEqual(st, 201, msg=tr_post)
        self.assertIn("transition", tr_post)

        st, tr_get = self._req("GET", f"/api/farm/devices/{did}/environment-transitions")
        self.assertEqual(st, 200, msg=tr_get)
        self.assertGreaterEqual(tr_get["count"], 1)

        st, prev = self._req(
            "POST",
            f"/api/farm/devices/{did}/populate/preview",
            {"bundle_dir": str(bundle_dir), "confirm_disposable": True},
        )
        self.assertEqual(st, 200, msg=prev)
        self.assertEqual(prev["device_id"], did)

        # Confirm populate/execute, populate/verify, populate/remove are mounted
        # (never 404) without invoking real ADB.
        with mock.patch.object(fs, "execute_synthetic_population", return_value={"device_id": did, "manifest": {"ok": True}}) as m_exec:
            st, body_exec = self._req(
                "POST",
                f"/api/farm/devices/{did}/populate/execute",
                {"bundle_dir": str(bundle_dir), "confirm_disposable": True},
            )
            self.assertEqual(st, 200, msg=body_exec)
            m_exec.assert_called_once()

        with mock.patch.object(fs, "verify_synthetic_population", return_value={"device_id": did, "transfer": {"transfer_verified": True}}) as m_ver:
            st, body_ver = self._req(
                "POST",
                f"/api/farm/devices/{did}/populate/verify",
                {"manifest": {"items": []}},
            )
            self.assertEqual(st, 200, msg=body_ver)
            m_ver.assert_called_once()

        with mock.patch.object(fs, "remove_synthetic_population", return_value={"device_id": did, "manifest": {"removed_count": 0}}) as m_rm:
            st, body_rm = self._req(
                "POST",
                f"/api/farm/devices/{did}/populate/remove",
                {"manifest": {"items": []}, "confirm_disposable": True},
            )
            self.assertEqual(st, 200, msg=body_rm)
            m_rm.assert_called_once()

        st, refresh = self._req(
            "POST",
            f"/api/farm/devices/{did}/readiness/refresh",
            {"probe_adb": False},
        )
        self.assertEqual(st, 200, msg=refresh)
        self.assertEqual(refresh["device"]["id"], did)

    def test_journal_inspector_expected_outcomes_and_lifecycle_routes(self) -> None:
        run_id = "srun-c5-http-01"
        manifest = eo.build_expected_outcomes_manifest(
            run_id,
            "scn-http",
            [eo.ExpectedOutcome(step_id="n1", action_id="get_brightness", check_mode="automated_state", expected_state="passed")],
        )
        js.attach_expected_outcomes(
            run_id,
            manifest_sha256=manifest.manifest_sha256,
            scenario_id="scn-http",
            expected_outcomes_json=manifest.to_dict(),
        )
        js.append_environment_lifecycle_event(
            event_type="run_started",
            run_id=run_id,
            device_id="virt-1",
            device_serial="emulator-5582",
            device_environment="virtual",
            environment_epoch_id="ep-http-1",
        )
        entry = js.record_automated_action(
            scenario_run_id=run_id,
            node_id="n1",
            device_id="virt-1",
            device_serial="emulator-5582",
            device_environment="virtual",
            app_id="settings",
            app_name="Settings",
            action_id="get_brightness",
            state="passed",
            execution_outcome="succeeded",
        )

        st, insp = self._req("GET", f"/api/journal/entries/{entry['id']}/inspector")
        self.assertEqual(st, 200, msg=insp)
        self.assertEqual(insp["provenance_dimensions"]["device_environment"], "virtual")
        self.assertEqual(insp["expected_outcomes"]["manifest_sha256"], manifest.manifest_sha256)
        self.assertEqual(len(insp["environment_lifecycle_events"]), 1)

        st_missing, _ = self._req("GET", "/api/journal/entries/does-not-exist/inspector")
        self.assertEqual(st_missing, 404)

        st_eo, body_eo = self._req("GET", f"/api/journal/runs/{run_id}/expected-outcomes")
        self.assertEqual(st_eo, 200, msg=body_eo)
        self.assertEqual(body_eo["run_id"], run_id)
        self.assertEqual(body_eo["expected_outcomes"]["manifest_sha256"], manifest.manifest_sha256)

        st_lc, body_lc = self._req("GET", f"/api/journal/runs/{run_id}/lifecycle-events")
        self.assertEqual(st_lc, 200, msg=body_lc)
        self.assertEqual(body_lc["run_id"], run_id)
        self.assertEqual(len(body_lc["events"]), 1)
        self.assertEqual(body_lc["events"][0]["event_type"], "run_started")

    def test_import_dataset_route_validation_and_user_supplied_origin(self) -> None:
        in_dir = Path(self._tmpdir.name) / "user_data"
        in_dir.mkdir(parents=True, exist_ok=True)
        csv_file = in_dir / "messages.csv"
        csv_file.write_text("sender,recipient,body\nalice,bob,Hello from user file\n", encoding="utf-8")

        st_csrf, _ = self._req("POST", "/api/synthetic/import-dataset", {"input_path": str(csv_file)}, token="")
        self.assertEqual(st_csrf, 403)

        st_ok, body = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(csv_file), "allowed_root": str(in_dir), "copy_files": True},
        )
        self.assertEqual(st_ok, 200, msg=body)
        self.assertEqual(body["content_origin"], "user_supplied")
        self.assertFalse(body["is_synthetic"])
        self.assertIn("items", body)
        self.assertIn("suggested_actions", body)
        self.assertIn("warnings", body)
        self.assertIsInstance(body["manifest"], dict)

        st_escape, _ = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(csv_file), "allowed_root": str(wb.DATA)},
        )
        self.assertEqual(st_escape, 400)

        st_missing, _ = self._req(
            "POST",
            "/api/synthetic/import-dataset",
            {"input_path": str(in_dir / "missing.csv")},
        )
        self.assertEqual(st_missing, 404)

    def test_workspace_switcher_order_and_no_synthetic_tab(self) -> None:
        html_text = (REPO_ROOT / "ui" / "canvas.html").read_text(encoding="utf-8")
        modes = re.findall(r'data-workspace-mode="([^"]+)"', html_text)
        self.assertEqual(modes, ["home", "farm", "library", "build", "journal"])
        for name in ("Home", "Library", "Build", "Journal", "Device Manager"):
            self.assertIn(name, html_text)
        self.assertNotIn('data-workspace-tab="synthetic"', html_text.lower())
        self.assertNotIn('data-workspace-mode="synthetic"', html_text.lower())


class ScenarioEngineIntegrationTests(Cycle5IntegrationBase):
    def test_expected_outcomes_negative_space_and_no_downgrade(self) -> None:
        srun_id = "srun-c5-eo-01"
        scn = {
            "id": "scn-c5-eo",
            "name": "Cycle 5 Expected Outcomes Test",
            "nodes": [
                {"id": "n-pass", "kind": "action", "app_id": "settings", "action_id": "get_brightness", "label": "Read brightness", "device_id": "d-virt"},
                {"id": "n-fail", "kind": "action", "app_id": "settings", "action_id": "set_brightness", "label": "Set brightness", "device_id": "d-virt"},
                {"id": "n-skip", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url", "label": "Skipped step", "device_id": "d-virt"},
            ],
            "negative_controls": [
                {"step_id": "neg-absent", "target": "https://blocked.example/never", "device_id": "d-virt"},
            ],
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT INTO scenario_runs (id, scenario_id, scenario_revision, state, started_at, summary, validation_json, fitness_json) "
                "VALUES (?, ?, 1, 'running', ?, 'test', '{}', '{}')",
                (srun_id, scn["id"], wb.now()),
            )
            db.execute(
                "INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state, outcome, error) VALUES (?, ?, ?, 1, ?, ?, ?)",
                (srun_id, "n-pass", "d-virt", "passed", "ok", ""),
            )
            db.execute(
                "INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state, outcome, error) VALUES (?, ?, ?, 1, ?, ?, ?)",
                (srun_id, "n-fail", "d-virt", "failed", "boom", "state mismatch"),
            )
            db.execute(
                "INSERT INTO scenario_node_runs (scenario_run_id, node_id, device_id, attempt, state, outcome, error) VALUES (?, ?, ?, 1, ?, ?, ?)",
                (srun_id, "n-skip", "d-virt", "skipped", "predecessor failed", ""),
            )

        manifest, eo_path = se.build_run_expected_outcomes(srun_id, scn, scn["nodes"], devices={"d-virt": {"id": "d-virt", "serial": "emulator-5584"}})
        self.assertTrue(eo_path.is_file())
        self.assertTrue(eo.verify_manifest_integrity(manifest, manifest.manifest_sha256)["ok"])

        final = se.finalize_run_outcomes(
            srun_id,
            manifest,
            node_observations={
                "n-fail": {"attempted": True, "state": "failed", "passed": False, "check": "manual", "fallback_to_manual": True},
                "neg-absent": {"checked": True, "present": False},
            },
        )
        evals_by_id = {ev["step_id"]: ev for ev in final["evaluations"]}
        self.assertEqual(evals_by_id["n-fail"]["status"], "failed")
        self.assertNotEqual(evals_by_id["n-fail"]["status"], "manual_review")
        self.assertTrue(evals_by_id["n-fail"]["downgrade_prevented"])
        self.assertEqual(evals_by_id["n-skip"]["status"], "not_attempted")
        self.assertEqual(evals_by_id["neg-absent"]["status"], "negative_control_absent")

        ns_summary = final["negative_space"]["summary"]
        self.assertEqual(ns_summary["attempted_and_failed"], 1)
        self.assertEqual(ns_summary["not_attempted"], 1)
        self.assertEqual(ns_summary["negative_control_absent"], 1)

        attached = js.get_expected_outcomes(srun_id)
        self.assertEqual(attached["manifest_sha256"], manifest.manifest_sha256)
        self.assertEqual(attached["negative_space_json"]["summary"]["attempted_and_failed"], 1)

    def test_device_claims_update_accurately_and_refuse_false_verification(self) -> None:
        scn = {
            "id": "scn-claims",
            "synthetic_provenance": {
                "is_synthetic": True,
                "device_claims": {"provisioned": False, "read_back_confirmed": False, "extracted_or_parsed": False},
            },
        }
        with self.assertRaises(ValueError):
            se.update_device_claims(scn, provisioned=False, read_back_confirmed=True, persist=False)
        with self.assertRaises(ValueError):
            se.update_device_claims(scn, provisioned=False, verified=True, persist=False)

        claims = se.update_device_claims(
            scn,
            provisioned=True,
            read_back_confirmed=True,
            executed=True,
            verified=True,
            source_event="verify_transfer_ok",
            persist=False,
        )
        self.assertTrue(claims["provisioned"])
        self.assertTrue(claims["provisioned_on_device"])
        self.assertTrue(claims["read_back_confirmed"])
        self.assertTrue(claims["executed_on_device"])
        self.assertTrue(claims["verified_on_device"])

    def test_disposable_emulator_route_and_provenance_propagation(self) -> None:
        good_cfg = se.apply_disposable_emulator_route_config(
            {"steps": []},
            "emulator-5586",
            allow_disposable_emulator=True,
            disposable_emulator_authorised=True,
            avd_name="PUMA_Farm_Disposable_API35",
            persistent_appium_session={"enabled": True},
        )
        self.assertTrue(good_cfg["allow_disposable_emulator"])
        self.assertEqual(good_cfg["device_environment"], "virtual")
        self.assertEqual(good_cfg["persistent_appium_session"], {"enabled": True})

        with self.assertRaises(PermissionError):
            se.apply_disposable_emulator_route_config(
                {"steps": []},
                "emulator-5586",
                allow_disposable_emulator=True,
                disposable_emulator_authorised=True,
                avd_name="Medium_Phone_API_35",
            )

        entry = se.record_automated_action_with_provenance(
            device={"id": "virt-emu", "serial": "emulator-5586", "environment_kind": "physical"},
            scenario_run_id="srun-prov-01",
            node_id="n1",
            app_id="settings",
            app_name="Settings",
            action_id="get_brightness",
            state="passed",
            execution_outcome="succeeded",
        )
        self.assertEqual(entry["provenance_dimensions"]["device_environment"], "virtual")
        self.assertEqual(entry["parameters"]["device_serial"], "emulator-5586")


class SyntheticStudioDelegationTests(unittest.TestCase):
    def test_synthetic_studio_delegates_to_synthetic_core_and_exposes_source_context(self) -> None:
        self.assertIs(studio._derive_rng, sc.derive_rng)
        self.assertIs(studio._sha256_bytes, sc.sha256_bytes)
        self.assertIs(studio._canonical_compact_sha256, sc.canonical_compact_sha256)
        self.assertIs(studio._parse_utc, sc.parse_utc)
        self.assertIs(studio._format_utc, sc.format_utc)
        self.assertIs(studio._reject_secret_keys, sc.reject_secret_keys)
        self.assertEqual(studio.CORE_VERSION, sc.CORE_VERSION)

        with tempfile.TemporaryDirectory() as tmp:
            res = studio.generate_studio_bundle(studio.default_studio_config(seed=42), Path(tmp) / "b")
            self.assertTrue(res["source"])
            self.assertTrue(res["sourceContext"])
            st, defaults, _ = studio.handle_synthetic_studio_route("GET", "/api/synthetic-studio/defaults", output_root=tmp)
            self.assertEqual(st, 200)
            self.assertTrue(defaults["source"])
            self.assertTrue(defaults["sourceContext"])


class VirtualRegressionLabVerificationTests(Cycle5IntegrationBase):
    def test_verify_journal_records_rejects_failure_tamper_reused_epoch_and_bad_export(self) -> None:
        run_id = "srun-vlab-check"
        manifest = eo.build_expected_outcomes_manifest(
            run_id,
            "scn-vlab",
            [eo.ExpectedOutcome(step_id="s1", action_id="get_brightness", check_mode="automated_state", expected_state="passed")],
        )
        js.attach_expected_outcomes(
            run_id,
            manifest_sha256=manifest.manifest_sha256,
            scenario_id="scn-vlab",
            expected_outcomes_json=manifest.to_dict(),
        )
        good_entry = js.record_automated_action(
            scenario_run_id=run_id,
            node_id="s1",
            device_id="virt-1",
            device_serial="emulator-5590",
            device_environment="virtual",
            app_id="settings",
            app_name="Settings",
            action_id="get_brightness",
            state="passed",
            execution_outcome="succeeded",
        )
        bad_entry = js.record_automated_action(
            scenario_run_id=run_id,
            node_id="s2",
            device_id="virt-1",
            device_serial="emulator-5590",
            device_environment="virtual",
            app_id="settings",
            app_name="Settings",
            action_id="set_brightness",
            state="failed",
            execution_outcome="failed",
            error="brightness mismatch",
        )

        # Valid check passes.
        ok_res = vrl.verify_journal_records(
            {
                "environment_kind": "virtual",
                "artifacts": {
                    "restore_baseline": {"environment_epoch_id": "ep-new-2"},
                    "execute_scenario": {"run_id": run_id, "entry_id": good_entry["id"], "activity_outcome": "succeeded"},
                },
            },
            expected_manifest=manifest.to_dict(),
            expected_sha256=manifest.manifest_sha256,
            previous_epochs={"ep-old-1"},
            export_manifest={"has_synthetic_entries": True, "synthetic_entry_count": 1},
            check_db=True,
        )
        self.assertTrue(ok_res["ok"], msg=ok_res)

        # Failed entry MUST fail verify_journal_records.
        fail_res = vrl.verify_journal_records(
            {
                "environment_kind": "virtual",
                "artifacts": {
                    "restore_baseline": {"environment_epoch_id": "ep-new-3"},
                    "execute_scenario": {"run_id": run_id, "entry_id": bad_entry["id"]},
                },
            },
            check_db=True,
        )
        self.assertFalse(fail_res["ok"])
        self.assertEqual(fail_res["failure_category"], "journal_persistence_failure")

        # Tampered manifest MUST fail verify_journal_records.
        tampered = manifest.to_dict()
        tampered["steps"][0]["expected_state"] = "something_else"
        tamper_res = vrl.verify_journal_records(
            {
                "environment_kind": "virtual",
                "artifacts": {
                    "restore_baseline": {"environment_epoch_id": "ep-new-4"},
                    "execute_scenario": {"run_id": run_id, "entry_id": good_entry["id"]},
                },
            },
            expected_manifest=tampered,
            expected_sha256=manifest.manifest_sha256,
            check_db=True,
        )
        self.assertFalse(tamper_res["ok"])
        self.assertIn("integrity", tamper_res["error"].lower())

        # Reused epoch MUST fail verify_journal_records.
        epoch_res = vrl.verify_journal_records(
            {
                "environment_kind": "virtual",
                "artifacts": {
                    "restore_baseline": {"environment_epoch_id": "ep-old-1"},
                    "execute_scenario": {"run_id": run_id, "entry_id": good_entry["id"]},
                },
            },
            previous_epochs={"ep-old-1"},
            check_db=True,
        )
        self.assertFalse(epoch_res["ok"])
        self.assertIn("reused", epoch_res["error"].lower())

        # Conflicting export synthetic counts MUST fail.
        export_res = vrl.verify_journal_records(
            {
                "environment_kind": "virtual",
                "artifacts": {
                    "execute_scenario": {"run_id": run_id, "entry_id": good_entry["id"]},
                },
            },
            export_manifest={"has_synthetic_entries": False, "synthetic_entry_count": 3},
            check_db=True,
        )
        self.assertFalse(export_res["ok"])

    def test_synthetic_lab_runner_end_to_end_and_protected_avd_refusal(self) -> None:
        out_file = Path(self._tmpdir.name) / "vlab_report.json"
        report = rvrl.run_synthetic(2, out_file)
        self.assertEqual(report["iterations_completed"], 2)
        self.assertEqual(report["failed_count"], 0, msg=report["iterations"])
        epochs = {it["details"]["restore_baseline"]["environment_epoch_id"] for it in report["iterations"]}
        self.assertEqual(len(epochs), 2)
        self.assertTrue(report["iterations"][0]["details"]["verify_journal"]["ok"])
        exp_ds = report["iterations"][0]["details"]["export_dataset"]
        self.assertTrue(exp_ds["has_synthetic_entries"])
        self.assertEqual(exp_ds["synthetic_entry_count"], 1)
        self.assertEqual(exp_ds["manifest"]["content_origin_counts"], {"generated": 1})
        self.assertTrue(exp_ds["manifest"]["provenance_summary"]["has_synthetic_entries"])
        self.assertEqual(exp_ds["manifest"]["provenance_summary"]["synthetic_entry_count"], 1)

        with self.assertRaises(PermissionError):
            rvrl._refuse_protected_avd("Medium_Phone_API_35")

    @staticmethod
    def _detached_settings_defs_patch():
        import contextlib
        import action_catalog
        if "settings" in action_catalog.definitions(wb.RESEARCH):
            return contextlib.nullcontext()
        settings_defs = {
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
        return mock.patch.object(action_catalog, "definitions", return_value=settings_defs)

    def test_live_lab_settings_node_compiles_cleanly_without_keyerror_assertions(self) -> None:
        from puma_canvas.engine import compiler

        dev = {"id": "virt-live-emulator-5556", "serial": "emulator-5556", "alias": "Disposable API35"}
        node = rvrl._build_live_settings_node(dev["id"])
        self.assertIn("assertions", node)
        self.assertIn(node["assertions"]["check"], {"manual", "true", "false", "contains", "equals"})
        scn = {
            "id": "vlab-live-disposable",
            "name": "Virtual Regression Lab Live Check",
            "seed": 1,
            "nodes": [node],
            "edges": [],
            "allow_disposable_emulator": True,
            "disposable_emulator_authorised": True,
            "execution_route": "disposable_emulator",
            "avd_name": "PUMA_Farm_Disposable_API35",
            "disposable_avd_name": "PUMA_Farm_Disposable_API35",
        }
        with self._detached_settings_defs_patch():
            base_cfg = compiler.compile_node_config(node, scn, {dev["id"]: dev}, seq=1)
            self.assertEqual(base_cfg["steps"][0]["action"], "get_brightness")
            self.assertFalse(base_cfg["policies"]["require_app_version"])

            routed_cfg = se.compile_node_config(
                node,
                scn,
                {dev["id"]: dev},
                seq=1,
                allow_disposable_emulator=True,
                disposable_emulator_authorised=True,
                avd_name="PUMA_Farm_Disposable_API35",
                disposable_avd_name="PUMA_Farm_Disposable_API35",
            )
            self.assertEqual(routed_cfg["steps"][0]["action"], "get_brightness")
            self.assertFalse(routed_cfg["policies"]["require_app_version"])
            self.assertEqual(routed_cfg["execution_route"], "disposable_emulator")
            self.assertEqual(routed_cfg["device_environment"], "virtual")

        iter_dir = Path(self._tmpdir.name) / "iter_nested"
        wb_dir = iter_dir / "WB-deadbeef1234"
        wb_dir.mkdir(parents=True, exist_ok=True)
        nested_report = wb_dir / "results.json"
        nested_report.write_text("{}", encoding="utf-8")
        self.assertEqual(rvrl._find_runner_results_file(iter_dir), nested_report)

    def test_live_lab_records_transition_and_clock_after_wait_ready(self) -> None:
        import argparse
        import action_runner
        from puma_canvas import avd_manager as am

        call_order: list[str] = []
        poll_counts = {"n": 0}
        transition_seq = {"n": 0}
        orig_record_transition = fs.record_environment_transition

        def _fake_load_snapshot(snap: str, port: int = 5556, **_kwargs):
            call_order.append("load_snapshot")
            return {"action": "load", "name": snap, "port": port, "restore_ms": 5, "environment_kind": "virtual"}

        def _fake_run_subprocess(cmd, timeout: float = 5.0, **_kwargs):
            poll_counts["n"] += 1
            # First poll after each restore returns "0", second returns "1".
            if poll_counts["n"] % 2 == 1:
                call_order.append("boot_poll_0")
                return subprocess.CompletedProcess(cmd, 0, stdout="0\n", stderr="")
            call_order.append("boot_poll_1")
            return subprocess.CompletedProcess(cmd, 0, stdout="1\n", stderr="")

        def _fake_record_transition(device_id: str, event_type: str, **kwargs):
            call_order.append("record_transition")
            transition_seq["n"] += 1
            idx = transition_seq["n"]
            return orig_record_transition(
                device_id,
                event_type,
                snapshot_name=kwargs.get("snapshot_name", ""),
                details=kwargs.get("details"),
                measure_clock_fn=lambda: {
                    "device_time_utc": f"2026-12-20T18:00:0{idx}.050+00:00",
                    "host_time_utc": f"2026-12-20T18:00:0{idx}.000+00:00",
                    "clock_offset_ms": 50 + idx,
                    "clock_source": "adb_date_epoch_ms",
                    "clock_measurement_error": "",
                },
            )

        def _fake_action_runner_main(cfg: dict) -> int:
            call_order.append("action_runner")
            self.assertEqual(cfg.get("environment_kind"), "virtual")
            self.assertFalse(cfg["policies"]["require_app_version"])
            self.assertEqual(cfg["steps"][0]["action"], "get_brightness")
            out_idx = sys.argv.index("--output") + 1
            out_dir = Path(sys.argv[out_idx]) / "WB-0123456789ab"
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "results.json").write_text(
                json.dumps({
                    "metadata": {
                        "compatibility_adapters_applied": [
                            "android15_settings_search_bar_title",
                            "android15_settings_display_label",
                        ]
                    },
                    "scenarios": {
                        "get_brightness": {
                            "timing": {
                                "session_reused": False,
                                "new_session_ms": 120.0,
                                "action_dispatch_ms": 45.0,
                                "total_step_ms": 165.0,
                            }
                        }
                    },
                }),
                encoding="utf-8",
            )
            return 0

        out_file = Path(self._tmpdir.name) / "live_report.json"
        args = argparse.Namespace(
            avd_name="PUMA_Farm_Disposable_API35",
            port=5556,
            appium_port=4723,
            snapshot="clean_baseline",
            iterations=2,
            runs=2,
            persistent_appium=False,
        )
        with (
            self._detached_settings_defs_patch(),
            mock.patch.object(am, "load_snapshot", side_effect=_fake_load_snapshot),
            mock.patch.object(am, "discover_sdk", return_value={"adb_path": "adb"}),
            mock.patch.object(am, "_run_subprocess", side_effect=_fake_run_subprocess),
            mock.patch.object(fs, "record_environment_transition", side_effect=_fake_record_transition),
            mock.patch.object(rvrl, "_probe_appium", return_value={"ok": True, "url": "http://127.0.0.1:4723/status", "value": {"ready": True}}),
            mock.patch.object(action_runner, "main", side_effect=_fake_action_runner_main),
        ):
            report = rvrl.run_live(args, out_file)

        self.assertEqual(report["iterations_completed"], 2)
        self.assertEqual(report["failed_count"], 0, msg=report["iterations"])
        self.assertEqual(transition_seq["n"], 2)
        # Every restore cycle must record the clock AFTER boot_poll_1 and NOT during post-restore cleanup.
        expected_seq = [
            "load_snapshot", "boot_poll_0", "boot_poll_1", "record_transition", "action_runner", "load_snapshot",
            "load_snapshot", "boot_poll_0", "boot_poll_1", "record_transition", "action_runner", "load_snapshot",
        ]
        self.assertEqual(call_order, expected_seq)
        epochs = set()
        for it in report["iterations"]:
            self.assertNotIn("environment_epoch_id", it["details"]["restore_baseline"])
            ready = it["details"]["wait_boot_readiness"]
            self.assertIsNotNone(ready["clock_offset_ms"])
            self.assertEqual(ready["clock_source"], "adb_date_epoch_ms")
            epochs.add(ready["environment_epoch_id"])
            sc_det = it["details"]["execute_scenario"]
            self.assertEqual(sc_det["environment_epoch_id"], ready["environment_epoch_id"])
            self.assertEqual(sc_det["new_session_ms"], 120.0)
            self.assertEqual(sc_det["action_dispatch_ms"], 45.0)
            self.assertIn("android15_settings_search_bar_title", sc_det["compatibility_adapters_applied"])
            self.assertTrue(it["details"]["verify_journal"]["ok"])
        self.assertEqual(len(epochs), 2)


class PackagingAndCliTests(unittest.TestCase):
    def test_ps1_scripts_parse_and_exclude_research_prototypes(self) -> None:
        archive_ps1 = REPO_ROOT / "New-PUMA-Canvas-NativeArchive.ps1"
        install_ps1 = REPO_ROOT / "Install-PUMA-Canvas-Native.ps1"

        ps_cmd = (
            "$ErrorActionPreference = 'Stop'; "
            f"$tokA = $null; $errA = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('{archive_ps1}', [ref]$tokA, [ref]$errA); "
            f"$tokI = $null; $errI = $null; [void][System.Management.Automation.Language.Parser]::ParseFile('{install_ps1}', [ref]$tokI, [ref]$errI); "
            "if ($errA.Count -gt 0 -or $errI.Count -gt 0) { Write-Error ($errA + $errI | Out-String); exit 1 }; "
            "$astA = [System.Management.Automation.Language.Parser]::ParseFile('" + str(archive_ps1) + "', [ref]$tokA, [ref]$errA); "
            "$fnDef = $astA.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Test-ExcludedPath' }, $true) | Select-Object -First 1; "
            ". ([scriptblock]::Create($fnDef.Extent.Text)); "
            "$excludedProto = Test-ExcludedPath -RelativePosixPath 'research_prototypes/pairwise_coverage/demo.py'; "
            "$includedCore = Test-ExcludedPath -RelativePosixPath 'puma_canvas/synthetic_core/spec.py'; "
            "@{ excludedProto = $excludedProto; includedCore = $includedCore } | ConvertTo-Json -Compress"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        parsed = json.loads(proc.stdout)
        self.assertTrue(parsed["excludedProto"])
        self.assertFalse(parsed["includedCore"])

        install_text = install_ps1.read_text(encoding="utf-8")
        self.assertIn("'research_prototypes'", install_text)
        entries = set(re.findall(r"'(canvas/[^']+)'", install_text))
        for expected in EXPECTED_C5_RUNTIME_FILES:
            self.assertIn(expected, entries, msg=f"Missing from Install-PUMA-Canvas-Native.ps1: {expected}")
            self.assertTrue((REPO_ROOT / expected[len("canvas/"):]).is_file(), msg=f"Missing on disk: {expected}")
        self.assertFalse(any("research_prototypes" in e for e in entries))

    def test_synthetic_core_module_cli_help(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "puma_canvas.synthetic_core", "inspect", "--help"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        self.assertIn("--verify-hashes", proc.stdout)


if __name__ == "__main__":
    unittest.main()
