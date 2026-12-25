"""Executable tests for the 18-domain forensic research blueprint library."""

from __future__ import annotations

import unittest

import blueprints as bp_mod
from puma_canvas.ecosystem.blueprint_library import (
    BLUEPRINT_MATURITY_STATES,
    REQUIRED_FORENSIC_DOMAINS,
    RESEARCH_BLUEPRINTS,
    compile_research_blueprint,
    export_research_blueprint_portable,
    get_research_blueprint,
    list_research_blueprints,
    summarize_blueprint_library,
)


class TestEcosystemBlueprintLibrary(unittest.TestCase):
    def test_all_18_forensic_domains_covered_with_mandatory_metadata(self) -> None:
        summary = summarize_blueprint_library()
        self.assertEqual(summary["total_blueprints"], 18)
        self.assertEqual(summary["missing_domains"], [])
        self.assertEqual(set(summary["covered_domains"]), set(REQUIRED_FORENSIC_DOMAINS))
        # No blueprint may falsely claim independent verification without external proof.
        self.assertEqual(summary["by_maturity_state"]["independently_verified"], 0)

        for bp in RESEARCH_BLUEPRINTS:
            for field in (
                "prerequisites",
                "parameters",
                "expected_observations",
                "limitations",
                "cleanup",
                "verification_requirements",
                "steps",
                "roles",
            ):
                self.assertTrue(bp[field], f"{bp['id']} missing non-empty '{field}'")
            self.assertIn(bp["maturity_state"], BLUEPRINT_MATURITY_STATES)

    def test_all_18_blueprints_compile_cleanly_and_preserve_epistemic_tier(self) -> None:
        for bp in RESEARCH_BLUEPRINTS:
            compiled = compile_research_blueprint(bp["id"], seed=42)
            self.assertEqual(compiled["maturity_state"], "compiled")
            self.assertFalse(compiled["replayed"])
            self.assertFalse(compiled["independently_verified"])
            self.assertEqual(len(compiled["blueprint_sha256"]), 64)
            self.assertGreaterEqual(len(compiled["nodes"]), 1)
            for node in compiled["nodes"]:
                for val in (node.get("inputs") or {}).values():
                    if isinstance(val, str):
                        self.assertNotIn("{{bp_in.", val, f"Unresolved bp_in in {bp['id']}")
                        self.assertNotIn("{{seed}}", val, f"Unresolved seed in {bp['id']}")

    def test_portable_pumabp1_roundtrip_and_parameter_validation(self) -> None:
        encoded = export_research_blueprint_portable("bp-res-multi-device-interactions")
        self.assertTrue(encoded.startswith(bp_mod.PORTABLE_STRING_PREFIX))
        decoded = bp_mod.decode_blueprint_payload(encoded)
        self.assertEqual(decoded["id"], "bp-res-multi-device-interactions")
        self.assertEqual(decoded["forensic_metadata"]["domain"], "multi_device_interactions")

        with self.assertRaises(ValueError):
            compile_research_blueprint("bp-res-timestamp-research", param_values={"interval_ms": 10})
        with self.assertRaises(ValueError):
            compile_research_blueprint("bp-res-location-activity", param_values={"transport_type": "TELEPORT"})
        self.assertEqual(len(list_research_blueprints(domain="file_lifecycle")), 1)
        self.assertEqual(get_research_blueprint("bp-res-timestamp-research")["domain"], "timestamp_research")


if __name__ == "__main__":
    unittest.main()
