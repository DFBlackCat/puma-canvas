"""Executable tests for SYNOD scientific integrity kernel and cross-platform boundaries."""

from __future__ import annotations

import unittest

from puma_canvas.platform_boundaries import (
    DefaultPlatformBoundary,
    list_platform_boundaries,
)
from puma_canvas.scientific_integrity import (
    FORENSIC_AXIOM,
    SYNOD_PROTOCOL_NAME,
    SYNOD_SCHEMA_VERSION,
    build_execution_lineage_dag,
    build_synod_experiment_definition,
    build_synod_verification_receipt,
    reconcile_expected_vs_recovered,
    verify_execution_lineage_dag,
)


class TestScientificIntegrityAndCrossPlatform(unittest.TestCase):
    def test_synod_experiment_lineage_and_tamper_detection(self) -> None:
        scn = {"id": "scn-sci-1", "name": "Timestamp Precision Study", "seed": 9, "nodes": [{"id": "n1"}]}
        exp = build_synod_experiment_definition(
            scn,
            research_question="Does Chrome History persist exact UTC microseconds under BST?",
            hypothesis="Chrome visits.visit_time aligns with Journal UTC within +/- 5000 ms.",
        )
        self.assertEqual(exp["protocol"], SYNOD_PROTOCOL_NAME)
        self.assertEqual(exp["schema_version"], SYNOD_SCHEMA_VERSION)
        self.assertTrue(exp["epistemic_scope"]["independent_recovery_required"])

        lineage = build_execution_lineage_dag(
            {"id": "srun-sci-1", "state": "completed"},
            scenario_sha256=exp["scenario_ref"]["scenario_sha256"],
            engine_sha256="e" * 64,
            journal_entries=[{"id": "je-1", "evidence_refs": [{"kind": "screenshot"}]}],
        )
        self.assertTrue(verify_execution_lineage_dag(lineage))
        self.assertIn(FORENSIC_AXIOM, lineage["claim_text"])

        # Tampering with lineage must fail cryptographic verification
        tampered = {**lineage, "claim_text": "Proven 100%"}
        self.assertFalse(verify_execution_lineage_dag(tampered))

    def test_verification_receipt_separates_execution_from_semantic_artefact_proof(self) -> None:
        rec = build_synod_verification_receipt(
            "srun-sci-1",
            automation_succeeded=True,
            independent_artefact_verified=False,
        )
        self.assertTrue(rec["execution_integrity"]["automation_succeeded"])
        self.assertFalse(rec["semantic_intent"]["artefact_existence_proven"])
        self.assertTrue(rec["limitations"])

    def test_reconciliation_and_uncertainty_reporting(self) -> None:
        res = reconcile_expected_vs_recovered(
            expected_artefacts=[
                {"artefact_key": "chrome:url:1", "expected_value": "https://example.org", "expected_utc_ms": 100000},
                {"artefact_key": "chrome:url:2", "expected_value": "https://example.org/2", "expected_utc_ms": 200000},
                {"artefact_key": "whatsapp:msg:1", "expected_value": "MARKER-1", "expected_utc_ms": 300000},
            ],
            recovered_artefacts=[
                {"artefact_key": "chrome:url:1", "recovered_value": "https://example.org", "recovered_utc_ms": 100500},
                {"artefact_key": "chrome:url:2", "recovered_value": "https://example.org/2", "recovered_utc_ms": 260000},
                {"artefact_key": "unexpected:cache:9", "recovered_value": "extra"},
            ],
            clock_offset_ms=200,
            tolerance_ms=5000,
        )
        self.assertEqual(res["summary"]["matched"], 1)
        self.assertEqual(res["summary"]["timestamp_outside_tolerance"], 1)
        self.assertEqual(res["summary"]["missing_artefact"], 1)
        self.assertEqual(res["summary"]["unexpected_artefact"], 1)
        self.assertTrue(res["uncertainty_report"]["has_uncertainties"])

    def test_cross_platform_boundaries_fail_closed_honestly(self) -> None:
        all_win = list_platform_boundaries(host_os_override="Windows")
        by_p = {item["platform"]: item for item in all_win}
        self.assertEqual(set(by_p), {"android", "ios", "windows", "macos", "linux"})

        # On Windows: iOS cannot execute; Windows/macOS/Linux desktop belong to OpenVAL
        self.assertFalse(by_p["ios"]["executable_on_this_host"])
        self.assertFalse(by_p["windows"]["executable_on_this_host"])
        self.assertEqual(by_p["windows"]["owner"], "openval")
        self.assertFalse(by_p["macos"]["executable_on_this_host"])
        self.assertFalse(by_p["linux"]["executable_on_this_host"])
        for p in by_p.values():
            self.assertFalse(p["execution_evidence_claimed"])

        with self.assertRaises(RuntimeError):
            DefaultPlatformBoundary("ios", host_os_override="Windows").refuse_if_unexecutable()
        with self.assertRaises(RuntimeError):
            DefaultPlatformBoundary("windows", host_os_override="Windows").refuse_if_unexecutable()


if __name__ == "__main__":
    unittest.main()
