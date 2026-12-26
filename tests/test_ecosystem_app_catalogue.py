"""Executable verification tests for the 21-application offensive audit and 6 candidate integrations."""

from __future__ import annotations

import unittest

from puma_canvas.ecosystem import (
    CANDIDATE_INTEGRATIONS,
    TARGET_21_APPLICATIONS,
    build_candidate_action_plan,
    build_capability_maturity_matrix,
    get_application_audit,
    get_candidate_integration,
    list_application_audits,
    list_candidate_integrations,
)


class TestEcosystemAppCatalogue(unittest.TestCase):
    def test_all_21_required_applications_audited_with_complete_fields(self) -> None:
        self.assertEqual(len(TARGET_21_APPLICATIONS), 21)
        expected_ids = {
            "whatsapp", "signal", "telegram", "messenger", "instagram",
            "snapchat", "discord", "tiktok", "facebook", "google_chrome",
            "firefox", "opera", "google_maps", "gmail", "google_photos",
            "files_by_google", "contacts", "calendar", "google_messages",
            "native_camera", "android_files",
        }
        actual_ids = {a["id"] for a in TARGET_21_APPLICATIONS}
        self.assertEqual(actual_ids, expected_ids)

        for app in TARGET_21_APPLICATIONS:
            self.assertTrue(app["android_packages"], f"{app['id']} missing packages")
            self.assertTrue(app["missing_actions"], f"{app['id']} missing missing_actions")
            self.assertTrue(app["unsupported_states"], f"{app['id']} missing unsupported_states")
            self.assertTrue(app["brittle_selectors"], f"{app['id']} missing brittle_selectors")
            self.assertTrue(app["automation_mechanisms"], f"{app['id']} missing mechanisms")
            self.assertNotEqual(app["physical_acceptance"], "verified_synthetic")

    def test_maturity_matrix_counts_and_honesty_flag(self) -> None:
        matrix = build_capability_maturity_matrix()
        self.assertEqual(matrix["total_target_applications"], 21)
        self.assertFalse(matrix["physical_acceptance_claimed_from_synthetic"])
        self.assertEqual(sum(matrix["by_tier"].values()), 21)
        self.assertEqual(matrix["by_tier"]["candidate_documented"], 6)
        self.assertGreaterEqual(matrix["emulator_ready_count"], 8)
        self.assertEqual(len(list_application_audits(category="browser")), 3)
        self.assertEqual(get_application_audit("signal")["tier"], "candidate_documented")

    def test_all_six_candidate_integrations_compile_dry_run_plans(self) -> None:
        self.assertEqual(len(list_candidate_integrations()), 6)
        for cid in ("android_files", "contacts", "calendar", "google_messages", "google_photos", "signal"):
            integ = get_candidate_integration(cid)
            self.assertEqual(integ["verification_status"], "candidate_unverified_physically")
            self.assertGreaterEqual(len(integ["actions"]), 2)

        plan_files = build_candidate_action_plan("android_files", "create_directory", {"folder_name": "Forensic_Trial_01"})
        self.assertFalse(plan_files["physical_acceptance_claimed"])
        self.assertEqual(plan_files["parameters"]["folder_name"], "Forensic_Trial_01")
        self.assertGreaterEqual(len(plan_files["locators"]), 3)

        plan_cal = build_candidate_action_plan(
            "calendar",
            "create_event",
            {"title": "Synthetic Court Hearing", "begin_epoch_ms": 1735113600000, "end_epoch_ms": 1735117200000},
        )
        self.assertEqual(plan_cal["intent"]["data_uri"], "content://com.android.calendar/events")

    def test_candidate_safety_gates_refuse_physical_sms_and_unauthorized_writes(self) -> None:
        with self.assertRaises(PermissionError):
            build_candidate_action_plan(
                "google_messages",
                "inject_emulator_inbound_sms",
                {"sender_number": "+4400000001", "body": "Synthetic SMS"},
                environment_kind="physical",
            )
        with self.assertRaises(PermissionError):
            build_candidate_action_plan(
                "signal",
                "send_message",
                {"peer_display": "Test Peer", "message_text": "Hello", "writes_authorized": False},
            )
        with self.assertRaises(ValueError):
            build_candidate_action_plan("android_files", "create_directory", {"folder_name": "bad\ninjection"})


if __name__ == "__main__":
    unittest.main()
