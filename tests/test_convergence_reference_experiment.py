"""Regression tests for Operation Convergence 7-Stage Reference Experiment (CONVERGENCE-REF-EXP-001)."""

from __future__ import annotations

import unittest
from pathlib import Path

from convergence.run_reference_experiment import run_reference_experiment


class ConvergenceReferenceExperimentTests(unittest.TestCase):
    def test_all_seven_offline_stages_pass_with_honest_human_gates(self) -> None:
        receipt = run_reference_experiment()
        self.assertEqual(receipt["experiment_id"], "CONVERGENCE-REF-EXP-001")
        self.assertEqual(receipt["offline_stages_total"], 7)
        self.assertEqual(receipt["offline_stages_passed"], 7, msg=str(receipt["stages"]))
        self.assertTrue(receipt["all_offline_stages_passed"])

        # Strict honesty: offline reference experiment NEVER claims physical or commercial acceptance.
        self.assertFalse(receipt["physical_acceptance_claimed"])
        self.assertFalse(receipt["commercial_parser_verified"])
        self.assertEqual(len(receipt["human_gated_stages"]), 3)
        for gate in receipt["human_gated_stages"]:
            self.assertEqual(gate["status"], "NOT_EXECUTED_HUMAN_GATE")

        # Shared SQLite WAL fixture must demonstrate immutable=1 omission explicitly.
        ex = receipt["shared_exhibit_summary"]
        self.assertEqual(ex["expected_total_rows"], 5)
        self.assertEqual(ex["immutable_visible_rows"], 3)
        self.assertEqual(ex["wal_hidden_rows"], 2)

        by_stage = {s["stage"]: s for s in receipt["stages"]}
        self.assertTrue(by_stage["1_puma_canvas"]["pumabp1_prefix"].startswith("PUMABP1:"))
        self.assertTrue(by_stage["2_puma_quest"]["device_code_proof_mutual_auth_ok"])
        self.assertTrue(by_stage["2_puma_quest"]["device_code_proof_wrong_code_rejected"])
        self.assertGreaterEqual(by_stage["3_openval"]["sqlite_immutability_triggers"], 30)
        self.assertTrue(by_stage["3_openval"]["direct_sql_tamper_blocked"])
        self.assertTrue(by_stage["3_openval"]["evidence_bundle_zip_valid"])
        self.assertTrue(by_stage["4_verdict_genesis_killa"]["shared_exhibit_source_preserved"])
        self.assertEqual(by_stage["5_synod"]["double_counted_bytes"], 0)
        self.assertIsNone(by_stage["5_synod"]["authoritative_source"])
        self.assertEqual(by_stage["5_synod"]["wal_omissions_detected"], 2)
        self.assertEqual(by_stage["5_synod"]["semantic_correctness_status"], "NOT_ESTABLISHED_BY_HASH")
        self.assertTrue(by_stage["6_ten_heads_ring0"]["undefined_div0_rejected"])
        self.assertEqual(by_stage["7_technical_atlas"]["hygiene_exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
