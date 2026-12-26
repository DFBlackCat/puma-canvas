"""Independent 7-Division Adversarial Challenge & Counterexample Suite (Operation Ecosystem).

Exercises live HTTP endpoints, negative counterexamples, security boundaries,
determinism invariants, and scientific-validity axioms without touching any
physical handset or external repository.
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import server
import workbench as wb
from puma_canvas import farm_service, library_service
from puma_canvas.ecosystem import build_candidate_action_plan, build_capability_maturity_matrix
from puma_canvas.ecosystem.blueprint_library import compile_research_blueprint
from puma_canvas.engine.authoring_advanced import diff_scenario_revisions, rehearse_scenario
from puma_canvas.engine.diagnostics_bundle import (
    build_screenshot_comparison,
    export_reproducible_failure_bundle,
)
from puma_canvas.interop import (
    build_hybrid_gt_manifest,
    map_observed_outcomes,
    negotiate_compatibility,
    parse_hybrid_gt_manifest,
    parse_quest_dataset_manifest,
    verify_signed_execution_receipt,
)
from puma_canvas.platform_boundaries import DefaultPlatformBoundary
from puma_canvas.scientific_integrity import (
    build_execution_lineage_dag,
    build_synod_verification_receipt,
    reconcile_expected_vs_recovered,
    verify_execution_lineage_dag,
)


class TestIndependentChallengeDivisions(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="puma-eco-challenge-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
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
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def _req(self, method: str, path: str, payload: dict | None = None) -> tuple[int, dict, dict]:
        headers = {"Host": f"127.0.0.1:{self._port}"}
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
            headers["X-PUMA-Token"] = server.TOKEN
        req = urllib.request.Request(f"http://127.0.0.1:{self._port}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8")), dict(resp.headers.items())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8")), dict(err.headers.items())

    def test_div1_and_div2_live_ecosystem_http_and_honesty_invariants(self) -> None:
        st_sum, body_sum, hdrs = self._req("GET", "/api/ecosystem/summary")
        self.assertEqual(st_sum, 200)
        self.assertEqual(hdrs.get("X-Frame-Options"), "DENY")
        self.assertEqual(body_sum["app_maturity_matrix"]["total_target_applications"], 21)
        self.assertFalse(body_sum["app_maturity_matrix"]["physical_acceptance_claimed_from_synthetic"])
        self.assertEqual(body_sum["blueprint_library"]["total_blueprints"], 18)
        self.assertEqual(body_sum["blueprint_library"]["missing_domains"], [])

        st_apps, body_apps, _ = self._req("GET", "/api/ecosystem/apps?tier=candidate_documented")
        self.assertEqual(st_apps, 200)
        self.assertEqual(len(body_apps["applications"]), 6)

        st_bps, body_bps, _ = self._req("GET", "/api/ecosystem/blueprints?domain=timestamp_research")
        self.assertEqual(st_bps, 200)
        self.assertEqual(len(body_bps["blueprints"]), 1)

        # Counterexample: synthetic SMS on physical device must fail closed
        with self.assertRaises(PermissionError):
            build_candidate_action_plan(
                "google_messages", "inject_emulator_inbound_sms",
                {"sender_number": "+4400001234", "body": "counterexample"},
                environment_kind="physical",
            )

    def test_div3_authoring_rehearsal_and_diff_http_counterexamples(self) -> None:
        cyclic_scn = {
            "name": "Cyclic Counterexample",
            "variables": [{"name": "cred", "type": "secret_ref", "required": True}],
            "nodes": [
                {"id": "n1", "kind": "loop", "max_iterations": 999},
                {"id": "n2", "kind": "action"},
            ],
            "edges": [{"from": "n1", "to": "n2"}, {"from": "n2", "to": "n1"}],
        }
        st, reh, _ = self._req("POST", "/api/ecosystem/scenarios/rehearse", {
            "scenario": cyclic_scn,
            "param_values": {"cred": "plaintext-secret"},
        })
        self.assertEqual(st, 200)
        self.assertFalse(reh["ready_to_execute"])
        self.assertFalse(reh["physical_device_touched"])
        self.assertGreaterEqual(len(reh["blockers"]), 3)

        st_d, diff, _ = self._req("POST", "/api/ecosystem/scenarios/diff", {
            "from_revision": {"revision": 1, "nodes": [{"id": "n1", "app_id": "settings"}], "edges": []},
            "to_revision": {"revision": 2, "nodes": [], "edges": []},
        })
        self.assertEqual(st_d, 200)
        self.assertEqual(diff["risk_level"], "high")
        self.assertEqual(diff["nodes_removed"], ["n1"])

    def test_div4_quest_v3_counterexamples(self) -> None:
        # Counterexample 1: Major version mismatch fails closed
        neg = negotiate_compatibility({"product": "quest-v9", "supported_schemas": {"hybrid-gt-v1": {"major": 9, "minor": 0}}})
        self.assertFalse(neg["compatible"])

        # Counterexample 2: Tampered hybrid-gt-v1 rejected
        hgt = build_hybrid_gt_manifest(manifest_id="m1", device={"serial": "emulator-5556"}, clock={"utc_ms": 1}, events=[])
        with self.assertRaises(ValueError):
            parse_hybrid_gt_manifest({**hgt, "manifest_id": "m2"})

        # Counterexample 3: Broken KDL hash chain rejected
        with self.assertRaises(ValueError):
            verify_signed_execution_receipt({"hash_chain": {"first_break_seq": 2, "last_row_hash": "a" * 64}})

        # Counterexample 4: Traversal path in dataset manifest rejected
        with self.assertRaises(ValueError):
            parse_quest_dataset_manifest({
                "file_count": 1,
                "bundle_sha256": "a" * 64,
                "files": [{"path": "../../secret.txt", "size_bytes": 10, "sha256": "b" * 64}],
            })

        # Counterexample 5: Automation pass without independent ref cannot claim artefact_proven
        mapped = map_observed_outcomes([{"event_id": "e1", "status": "passed", "practitioner_verdict": "confirmed"}])
        self.assertFalse(mapped[0]["artefact_proven"])

    def test_div5_security_redaction_and_path_confinement(self) -> None:
        # Screenshot comparison rejects path outside allowed roots
        inside = wb.DATA / "shot_ok.png"
        inside.write_bytes(b"\x89PNG\r\n\x1a\n")
        outside = Path(self._tmpdir.name).parent / "outside_probe.png"
        cmp_res = build_screenshot_comparison(inside, outside, allowed_roots=(wb.DATA,))
        self.assertTrue(cmp_res["before"]["available"])
        self.assertFalse(cmp_res["after"]["available"])
        self.assertEqual(cmp_res["after"]["error"], "outside_allowed_roots")

        # Failure bundle scrubs inline secrets & keys
        _, zbytes = export_reproducible_failure_bundle({
            "id": "srun-sec",
            "state": "failed",
            "nodes": {"n1": {"state": "failed", "error": "Failed with token=TOPSECRET123 api_key=KEY999"}},
        })
        self.assertNotIn(b"TOPSECRET123", zbytes)
        self.assertNotIn(b"KEY999", zbytes)

    def test_div6_determinism_and_no_mutation_leakage(self) -> None:
        c1 = compile_research_blueprint("bp-res-message-lifecycle", seed=123)
        c2 = compile_research_blueprint("bp-res-message-lifecycle", seed=123)
        self.assertEqual(c1["blueprint_sha256"], c2["blueprint_sha256"])
        self.assertEqual(c1["nodes"], c2["nodes"])
        c1["nodes"].append({"id": "mutated"})
        c3 = compile_research_blueprint("bp-res-message-lifecycle", seed=123)
        self.assertEqual(len(c3["nodes"]), len(c2["nodes"]))

        r1 = rehearse_scenario({"name": "Det", "nodes": [{"id": "n1"}], "edges": []})
        r2 = rehearse_scenario({"name": "Det", "nodes": [{"id": "n1"}], "edges": []})
        self.assertEqual(r1, r2)
        self.assertEqual(diff_scenario_revisions(c2, c3)["identical"], True)
        self.assertEqual(build_capability_maturity_matrix()["total_target_applications"], 21)

    def test_div7_scientific_validity_and_platform_honesty(self) -> None:
        rec = build_synod_verification_receipt("srun-1", automation_succeeded=True, independent_artefact_verified=False)
        self.assertTrue(rec["execution_integrity"]["automation_succeeded"])
        self.assertFalse(rec["semantic_intent"]["artefact_existence_proven"])

        lin = build_execution_lineage_dag({"id": "srun-1", "state": "completed"}, scenario_sha256="a" * 64, engine_sha256="b" * 64)
        self.assertTrue(verify_execution_lineage_dag(lin))
        self.assertFalse(verify_execution_lineage_dag({**lin, "engine_sha256": "c" * 64}))

        reconc = reconcile_expected_vs_recovered(
            expected_artefacts=[{"artefact_key": "k1", "expected_value": "v1"}],
            recovered_artefacts=[],
            clock_offset_ms=12000,
            tolerance_ms=5000,
        )
        self.assertEqual(reconc["summary"]["missing_artefact"], 1)
        self.assertGreaterEqual(reconc["uncertainty_report"]["uncertainty_count"], 2)

        for plat in ("ios", "windows", "macos", "linux"):
            with self.assertRaises(RuntimeError):
                DefaultPlatformBoundary(plat, host_os_override="Windows").refuse_if_unexecutable()


if __name__ == "__main__":
    unittest.main()
