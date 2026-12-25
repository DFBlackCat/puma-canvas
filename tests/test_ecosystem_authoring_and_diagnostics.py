"""Executable tests for advanced scenario authoring and Playwright-grade scenario diagnostics."""

from __future__ import annotations

import hashlib
import io
import json
import unittest
import zipfile

from puma_canvas.engine.authoring_advanced import (
    diff_scenario_revisions,
    rehearse_scenario,
    validate_control_flow,
    validate_typed_variables,
)
from puma_canvas.engine.diagnostics_bundle import (
    build_execution_diagnostics_trace,
    classify_failure_three_way,
    export_reproducible_failure_bundle,
)


class TestEcosystemAuthoringAndDiagnostics(unittest.TestCase):
    def test_typed_variables_and_secret_ref_enforcement(self) -> None:
        specs = [
            {"name": "target_url", "type": "url", "required": True},
            {"name": "repeat_n", "type": "integer", "minimum": 1, "maximum": 10, "required": True},
            {"name": "api_cred", "type": "secret_ref", "required": True},
        ]
        ok = validate_typed_variables(specs, {
            "target_url": "https://example.org/test",
            "repeat_n": 3,
            "api_cred": "keychain:puma_test_account",
        })
        self.assertTrue(ok["ok"], ok["errors"])

        bad = validate_typed_variables(specs, {
            "target_url": "ftp://invalid",
            "repeat_n": 99,
            "api_cred": "plaintext-not-allowed",
        })
        self.assertFalse(bad["ok"])
        self.assertEqual(len(bad["errors"]), 3)

    def test_control_flow_barriers_bounded_loops_cycle_rejection_diff_and_rehearsal(self) -> None:
        scn_v1 = {
            "id": "scn-adv-1",
            "revision": 1,
            "name": "Two-Phone Synchronized Trial",
            "phone_roles": [{"id": "a"}, {"id": "b"}],
            "nodes": [
                {"id": "n1", "kind": "action", "app_id": "whatsapp", "action_id": "send_message", "device_id": "dev-a", "repeat": {"count": 2}, "inputs": {"message_text": "hi"}},
                {"id": "b1", "kind": "barrier", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "device_id": "dev-b", "inputs": {}},
                {"id": "n2", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url", "device_id": "dev-b", "inputs": {"url_string": "https://example.org"}},
            ],
            "edges": [
                {"from": "n1", "to": "b1", "condition": "on_success"},
                {"from": "b1", "to": "n2", "condition": "if_contains:delivered"},
            ],
        }
        cf = validate_control_flow(scn_v1)
        self.assertTrue(cf["ok"], cf["errors"])
        self.assertEqual(cf["waves"], [["n1"], ["b1"], ["n2"]])
        self.assertEqual(cf["barrier_nodes"], ["b1"])

        # Rehearsal dry-run touches zero physical devices
        reh = rehearse_scenario(scn_v1, device_map={"dev-a": {"id": "dev-a"}, "dev-b": {"id": "dev-b"}})
        self.assertTrue(reh["ready_to_execute"])
        self.assertTrue(reh["dry_run_only"])
        self.assertFalse(reh["physical_device_touched"])
        self.assertEqual(reh["wave_count"], 3)

        # Structural diff against revision 2
        scn_v2 = {
            **scn_v1,
            "revision": 2,
            "nodes": scn_v1["nodes"][:2] + [
                {"id": "n2", "kind": "action", "app_id": "google_chrome", "action_id": "visit_url", "device_id": "dev-b", "inputs": {"url_string": "https://example.org/v2"}},
                {"id": "n3", "kind": "manual_checkpoint", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "device_id": "dev-b", "inputs": {}},
            ],
            "edges": scn_v1["edges"] + [{"from": "n2", "to": "n3", "condition": "always"}],
        }
        diff = diff_scenario_revisions(scn_v1, scn_v2)
        self.assertFalse(diff["identical"])
        self.assertEqual(diff["nodes_added"], ["n3"])
        self.assertEqual(diff["nodes_modified"][0]["id"], "n2")
        self.assertIn("inputs", diff["nodes_modified"][0]["changed_fields"])

        # Counterexamples: cycle & unbounded loop rejected
        cyclic = {
            "nodes": [{"id": "a"}, {"id": "b", "kind": "loop", "max_iterations": 500}],
            "edges": [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}],
        }
        cf_bad = validate_control_flow(cyclic)
        self.assertFalse(cf_bad["ok"])
        self.assertTrue(any("cycle" in e.lower() for e in cf_bad["errors"]))
        self.assertTrue(any("max_iterations" in e for e in cf_bad["errors"]))

    def test_three_way_failure_classification_trace_and_reproducible_failure_bundle(self) -> None:
        c_auto = classify_failure_three_way({"state": "failed", "diagnostics": {"exception_message": "NoSuchElementException: unable to locate //*[@text='Send']", "selector": "//*[@text='Send']"}})
        self.assertEqual(c_auto["category"], "automation_failure")

        c_app = classify_failure_three_way({"state": "failed", "error": "Camera permission denied by Android runtime dialog"})
        self.assertEqual(c_app["category"], "application_behaviour")

        c_for = classify_failure_three_way({"state": "returned", "review": {"practitioner_review": {"verification_outcome": "contradicted"}}, "observation": "Message row not recovered in SQLite"})
        self.assertEqual(c_for["category"], "forensic_interpretation")

        c_pass = classify_failure_three_way({"state": "returned"})
        self.assertEqual(c_pass["category"], "none")
        self.assertIn("does not prove", c_pass["epistemic_warning"])

        run_rec = {
            "id": "srun-diag001",
            "state": "failed",
            "scenario_id": "scn-adv-1",
            "scenario_revision": 2,
            "nodes": {
                "n1": {"label": "Open Chrome", "device_id": "dev-a", "app_id": "google_chrome", "action_id": "visit_url", "state": "returned", "timing": {"new_session_ms": 110, "action_dispatch_ms": 40}},
                "n2": {"label": "Send Snap", "device_id": "dev-a", "app_id": "snapchat", "action_id": "send_message", "state": "failed", "error": "Auth error password=MUST_BE_REDACTED", "diagnostics": {"selector": "//*[@text='Send']", "exception_message": "NoSuchElementException"}, "attempts": 2},
            },
        }
        trace = build_execution_diagnostics_trace(run_rec, journal_entries=[{"id": "je-1", "node_id": "n2"}])
        self.assertEqual(trace["failure_summary_three_way"]["automation_failure"], 1)
        self.assertEqual(trace["steps"][1]["journal_entry_ids"], ["je-1"])
        self.assertEqual(trace["steps"][1]["retry_count"], 1)

        fname, zbytes = export_reproducible_failure_bundle(run_rec, journal_entries=[{"id": "je-1", "node_id": "n2"}])
        self.assertTrue(fname.endswith(".zip"))
        with zipfile.ZipFile(io.BytesIO(zbytes), "r") as zf:
            names = set(zf.namelist())
            self.assertEqual(names, {"trace.json", "selector_diagnostics.json", "EPISTEMIC_NOTICE.txt", "SHA256SUMS.txt"})
            trace_txt = zf.read("trace.json").decode("utf-8")
            self.assertNotIn("MUST_BE_REDACTED", trace_txt)
            self.assertIn("[REDACTED]", trace_txt)
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").splitlines():
                dig, member = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(zf.read(member)).hexdigest(), dig)


if __name__ == "__main__":
    unittest.main()
