"""Empirical baseline proof for Operation OBSERVER on unmodified 0.9.0-rc.4.

Demonstrates on an isolated temporary database containing:
- ten scripted automated message actions,
- one genuine operator-performed manual action, and
- one prior amendment to an existing entry,

that recording an unsolicited carrier SMS via ``journal_store.add_manual_entry()``:
1. sets ``epistemic_stages["intended"]`` to ``True`` even though default
   ``truth_domain`` is ``"observed"``,
2. sets ``epistemic_stages["dispatched"]`` and
   ``epistemic_stages["independently_observed"]`` to ``True``, and
3. increments ``summary["total"]`` and ``summary["manual"]`` in both
   ``journal_store.list_entries()`` and ``export.export_journal_bundle()``.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("PUMA_MAP_OFFLINE", "1")
os.environ.setdefault("PUMA_RUN_PHYSICAL_ACCEPTANCE", "0")

import export  # noqa: E402
import journal_store  # noqa: E402
import workbench as wb  # noqa: E402


class TestObserverBaselineProof(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-observer-base-")
        self._prev_data = wb.DATA
        self._prev_preview = getattr(wb, "PREVIEW_ONLY", False)
        wb.DATA = Path(self._tmp.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
            db.execute(
                "INSERT INTO devices(id, serial, alias, last_seen, details) "
                "VALUES(?, ?, ?, ?, ?)",
                (
                    "dev-obs-a",
                    "SYNTH-OBS-A-0001",
                    "Test Pixel A",
                    "2026-12-31T09:00:00Z",
                    json.dumps(
                        {
                            "platform": "android",
                            "os_version": "15",
                            "model": "Pixel Test",
                            "active_epoch_id": "ep-obs-a-1",
                        }
                    ),
                ),
            )

    def tearDown(self) -> None:
        wb.DATA = self._prev_data
        wb.PREVIEW_ONLY = self._prev_preview
        self._tmp.cleanup()

    def test_baseline_manual_entry_sets_intended_and_changes_counts(self) -> None:
        first_entry = None
        for idx in range(1, 11):
            entry = journal_store.record_automated_action(
                scenario_run_id="srun-obs-base",
                run_id=f"run-obs-{idx:02d}",
                node_id=f"msg-{idx:02d}",
                attempt_index=1,
                source_key=f"obs-base:script:{idx:02d}",
                device_id="dev-obs-a",
                device_label="Test Pixel A",
                device_epoch_id="ep-obs-a-1",
                device_platform="android",
                scenario_id="scn-obs-base",
                scenario_name="Ten-message population",
                scenario_revision=1,
                app_id="android_messages",
                app_name="Messages",
                app_package="com.google.android.apps.messaging",
                app_version="20261201_00",
                action_id="send_message",
                action_label=f"Send message {idx}",
                intended_activity=f"Send synthetic message {idx}",
                started_at=f"2026-12-31T09:01:{idx:02d}Z",
                finished_at=f"2026-12-31T09:01:{idx:02d}Z",
                state="passed",
                execution_outcome="returned",
                exit_code=0,
            )
            if first_entry is None:
                first_entry = entry

        assert first_entry is not None
        genuine_manual = journal_store.add_manual_entry(
            {
                "device_id": "dev-obs-a",
                "device_epoch_id": "ep-obs-a-1",
                "app_name": "Settings",
                "activity": "Toggled airplane mode off before run",
                "occurred_at": "2026-12-31T09:00:30+00:00",
                "practitioner_outcome": "confirmed",
            },
            source_key="obs-base:genuine-manual",
        )
        journal_store.amend_entry(
            first_entry["id"],
            {
                "reason": "Clarified message sequence label during baseline check",
                "practitioner_note": "Verified message 1 visible in thread.",
                "practitioner_outcome": "confirmed",
                "expected_revision": 1,
            },
            source_key="obs-base:prior-amendment",
        )

        before_list = journal_store.list_entries(limit=100)
        before_summary = before_list["summary"]
        _fn_b, _ct_b, before_bytes = export.export_journal_bundle(
            scope="all_phones",
            formats=["manifest"],
        )
        before_manifest = json.loads(before_bytes.decode("utf-8"))

        # Insert an unsolicited carrier SMS via the legacy manual-activity path.
        carrier_sms = journal_store.add_manual_entry(
            {
                "device_id": "dev-obs-a",
                "device_epoch_id": "ep-obs-a-1",
                "app_name": "Messages",
                "activity": "Unexpected carrier SMS banner received",
                "note": "Observed carrier welcome text outside scenario.",
                "occurred_at": "2026-12-31T09:01:05+01:00",
            },
            source_key="obs-base:carrier-sms",
        )
        stages = carrier_sms["epistemic_stages"]
        self.assertEqual(carrier_sms["truth_domain"], "observed")
        self.assertEqual(carrier_sms["entry_kind"], "manual_activity")
        self.assertIs(stages["intended"], True)
        self.assertIs(stages["dispatched"], True)
        self.assertIs(stages["independently_observed"], True)
        self.assertTrue(genuine_manual["id"])

        after_list = journal_store.list_entries(limit=100)
        after_summary = after_list["summary"]
        _fn_a, _ct_a, after_bytes = export.export_journal_bundle(
            scope="all_phones",
            formats=["manifest"],
        )
        after_manifest = json.loads(after_bytes.decode("utf-8"))

        print(
            "BASELINE_PROOF:",
            json.dumps(
                {
                    "carrier_truth_domain": carrier_sms["truth_domain"],
                    "carrier_entry_kind": carrier_sms["entry_kind"],
                    "carrier_epistemic_stages": {
                        "intended": stages["intended"],
                        "dispatched": stages["dispatched"],
                        "independently_observed": stages["independently_observed"],
                    },
                    "list_summary_before": {
                        "total": before_summary["total"],
                        "manual": before_summary["manual"],
                    },
                    "list_summary_after": {
                        "total": after_summary["total"],
                        "manual": after_summary["manual"],
                    },
                    "manifest_summary_before": {
                        "total": before_manifest["summary"]["total"],
                        "manual": before_manifest["summary"]["manual"],
                    },
                    "manifest_summary_after": {
                        "total": after_manifest["summary"]["total"],
                        "manual": after_manifest["summary"]["manual"],
                    },
                }
            ),
        )

        # Baseline counts increase when an unsolicited SMS uses add_manual_entry.
        self.assertEqual(after_summary["total"] - before_summary["total"], 1)
        self.assertEqual(after_summary["manual"] - before_summary["manual"], 1)
        self.assertEqual(
            after_manifest["summary"]["total"] - before_manifest["summary"]["total"], 1
        )
        self.assertEqual(
            after_manifest["summary"]["manual"] - before_manifest["summary"]["manual"], 1
        )


if __name__ == "__main__":
    unittest.main()
