"""Isolated executable interoperability tests for PUMA Quest v3 contracts (all 9 surfaces)."""

from __future__ import annotations

import hashlib
import hmac
import json
import unittest

from puma_canvas.ecosystem.blueprint_library import export_research_blueprint_portable
from puma_canvas.interop import (
    CANVAS_INTEROP_CAPABILITIES,
    build_hybrid_gt_manifest,
    exchange_portable_blueprint,
    import_codegen_candidate_action,
    map_observed_outcomes,
    negotiate_compatibility,
    normalize_quest_device_metadata,
    normalize_research_mission,
    normalize_synthetic_persona,
    parse_hybrid_gt_manifest,
    parse_quest_dataset_manifest,
    verify_signed_execution_receipt,
)


class TestQuestV3Interoperability(unittest.TestCase):
    def test_compatibility_negotiation_succeeds_and_rejects_major_mismatch(self) -> None:
        ok_res = negotiate_compatibility({
            "product": "puma-quest-android-v3",
            "supported_schemas": {
                "hybrid-gt-v1": {"major": 1, "minor": 1},
                "quest-replay-plan-v1": {"major": 1, "minor": 2},
                "future-extension-v1": {"major": 1, "minor": 0},
            },
            "supported_surfaces": ["hybrid_ground_truth_manifests", "codegen_candidate_actions"],
        })
        self.assertTrue(ok_res["compatible"])
        self.assertEqual(ok_res["agreed_schemas"]["hybrid-gt-v1"]["negotiated_minor"], 1)
        self.assertEqual(ok_res["agreed_schemas"]["quest-replay-plan-v1"]["negotiated_minor"], 0)
        self.assertGreaterEqual(len(ok_res["warnings"]), 2)

        bad_res = negotiate_compatibility({
            "product": "puma-quest-v9",
            "supported_schemas": {"hybrid-gt-v1": {"major": 2, "minor": 0}},
        })
        self.assertFalse(bad_res["compatible"])
        self.assertEqual(bad_res["incompatible_schemas"][0]["reason"], "major_version_mismatch")
        self.assertEqual(len(CANVAS_INTEROP_CAPABILITIES["supported_surfaces"]), 9)

    def test_quest_dataset_manifest_and_tamper_rejection(self) -> None:
        raw_csv = b"seq,action\n1,visit_url\n"
        sha = hashlib.sha256(raw_csv).hexdigest()
        manifest = {
            "file_count": 1,
            "bundle_sha256": hashlib.sha256(b"bundle").hexdigest(),
            "files": [{"path": "actions.csv", "size_bytes": len(raw_csv), "sha256": sha}],
        }
        parsed = parse_quest_dataset_manifest(manifest, file_bytes_map={"actions.csv": raw_csv})
        self.assertTrue(parsed["all_supplied_files_verified"])

        with self.assertRaises(ValueError):
            parse_quest_dataset_manifest(manifest, file_bytes_map={"actions.csv": b"tampered"})
        with self.assertRaises(ValueError):
            parse_quest_dataset_manifest({**manifest, "files": [{"path": "../escape.csv", "size_bytes": 1, "sha256": sha}]})

    def test_synthetic_persona_and_secret_rejection(self) -> None:
        per = normalize_synthetic_persona({
            "display_name": "Alice Synthetic",
            "role": "sender",
            "handles": {"whatsapp": "+4400001111"},
            "seed": 7,
        })
        self.assertTrue(per["is_synthetic"])
        self.assertEqual(per["origin"], "quest_synthetic_persona")

        with self.assertRaises(ValueError):
            normalize_synthetic_persona({"display_name": "Bad Persona", "password": "leaked-secret-value"})

    def test_signed_execution_receipt_and_kdl_hash_chain(self) -> None:
        key = b"quest-canvas-shared-test-key"
        base = {
            "session_id": "sess-quest-01",
            "hash_chain": {"first_break_seq": None, "last_row_hash": "a" * 64, "rows": 8, "last_seq": 7},
        }
        digest = hashlib.sha256(json.dumps(base, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        sig = hmac.new(key, digest.encode("ascii"), hashlib.sha256).hexdigest()
        signed = {**base, "receipt_sha256": digest, "signature_hmac_sha256": sig}

        res = verify_signed_execution_receipt(signed, hmac_key=key)
        self.assertTrue(res["verified"])
        self.assertTrue(res["signature_verified"])
        self.assertTrue(res["hash_chain_intact"])

        # Counterexamples: broken chain & bad signature must fail closed!
        broken = {**base, "hash_chain": {"first_break_seq": 4, "last_row_hash": "a" * 64, "rows": 8}}
        with self.assertRaises(ValueError):
            verify_signed_execution_receipt(broken)
        with self.assertRaises(ValueError):
            verify_signed_execution_receipt({**signed, "signature_hmac_sha256": "b" * 64}, hmac_key=key)

    def test_codegen_candidate_action_portable_bp_device_mission_gtl_and_outcomes(self) -> None:
        # 4. Codegen candidate (quest-replay-plan-v1)
        cand = import_codegen_candidate_action({
            "schema_version": "quest-replay-plan-v1",
            "action_id": "search_contact",
            "app_package": "com.google.android.contacts",
            "platform": "android",
            "status": "candidate",
            "replay_verified": True,
            "approved": False,
            "source_session_id": "sess-teach-1",
            "source_recording_sha256": "c" * 64,
            "preconditions": ["Contacts installed"],
            "steps": [{"op": "click", "selector": "Search contacts"}],
            "expected_post_state_assertions": ["Search box focused"],
            "failure_conditions": ["Timeout"],
            "recovery_hints": {},
            "redacted_parameter_names": [],
            "limitations": ["Emulator replay only"],
        })
        self.assertFalse(cand["physical_acceptance_claimed"])
        self.assertEqual(cand["step_count"], 1)

        # 5. Portable blueprint PUMABP1 exchange
        pumabp = export_research_blueprint_portable("bp-res-browser-activity")
        ex = exchange_portable_blueprint(pumabp)
        self.assertTrue(ex["compatible"])
        self.assertEqual(ex["id"], "bp-res-browser-activity")

        # 6. Device metadata & 7. Research mission
        dev = normalize_quest_device_metadata(
            {"serial": "emulator-5556", "model": "sdk_gphone64", "release": "15", "boot_count": 2},
            {"utc_ms": 1735113600000, "clock_offset_ms": 42, "timezone": "Europe/London"},
        )
        self.assertEqual(dev["environment_kind"], "virtual")
        self.assertEqual(dev["clock_offset_ms"], 42)
        mission = normalize_research_mission({
            "quest_meta_version": "1.0",
            "session_id": "sess-teach-1",
            "objective": "TEACH",
            "lifecycle_final_state": "COMPLETED",
            "capture_gaps": [],
        })
        self.assertEqual(mission["objective"], "TEACH")
        self.assertFalse(mission["has_capture_gaps"])

        # 8. Hybrid GT manifest (hybrid-gt-v1, rev 1.1) roundtrip + forward-compat + tamper rejection
        hgt = build_hybrid_gt_manifest(
            manifest_id="hgt-001",
            device=dev,
            clock={"utc_ms": 1735113600000, "clock_offset_ms": 42},
            events=[{"id": "ev-1", "method": "automated", "status": "passed"}],
            extra_fields={"quest_v3_future_note": "preserved"},
        )
        parsed = parse_hybrid_gt_manifest(hgt)
        self.assertTrue(parsed["valid"])
        self.assertEqual(parsed["preserved_extension_keys"], ["quest_v3_future_note"])
        with self.assertRaises(ValueError):
            parse_hybrid_gt_manifest({**hgt, "events": []})

        # 9. Observed outcomes NEVER fabricate artefact proof without independent_verification_ref!
        mapped = map_observed_outcomes([
            {"event_id": "ev-1", "status": "passed", "practitioner_verdict": "confirmed"},
            {"event_id": "ev-2", "status": "passed", "practitioner_verdict": "confirmed", "independent_verification_ref": "artefact:msgstore.db#row42"},
            {"event_id": "ev-3", "status": "timeout"},
        ])
        self.assertFalse(mapped[0]["artefact_proven"])
        self.assertEqual(mapped[0]["practitioner_verdict"], "unreviewed")
        self.assertTrue(mapped[1]["artefact_proven"])
        self.assertEqual(mapped[2]["execution_state"], "failed")


if __name__ == "__main__":
    unittest.main()
