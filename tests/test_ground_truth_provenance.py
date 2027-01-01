"""Ground truth provenance, 5-level epistemic separation, and export parity tests (0.9.0-rc.1)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

import export
import journal_store
import workbench as wb


def _isolated_data(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-gt-090-")
    old_data = wb.DATA
    wb.DATA = Path(tmp.name).resolve()
    wb.setup()

    def _cleanup() -> None:
        journal_store.clear_dataset_meta_cache()
        wb.DATA = old_data
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_device(device_id: str, serial: str, alias: str, *, platform: str = "android", os_ver: str = "14") -> None:
    details = {
        "platform": platform,
        "model": "iPhone 15" if platform == "ios" else "Pixel 8",
        "manufacturer": "Apple" if platform == "ios" else "Google",
        "os_version": os_ver,
        "android_version": os_ver if platform == "android" else "",
        "timezone": "UTC",
        "clock_offset_ms": 0,
        "state": "device",
    }
    with wb.transaction() as db:
        journal_store.ensure_schema(db)
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, serial, alias, "2026-12-29T12:00:00.000Z", json.dumps(details)),
        )


class TestEpistemicStages(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_data(self)
        self.sha = "a" * 64

    def test_five_level_epistemic_stages_across_all_outcomes(self) -> None:
        cases = [
            ("returned", True, True, False, False),
            ("failed", True, False, False, False),
            ("uncertain", True, False, False, False),
            ("cancelled", False, False, False, False),
            ("partial", True, False, False, False),
            ("skipped", False, False, False, False),
            ("not_attempted", False, False, False, False),
        ]
        for outcome, exp_disp, exp_rep, exp_obs, exp_ver in cases:
            with self.subTest(outcome=outcome):
                entry = {
                    "entry_kind": "automated_action",
                    "intended_activity": f"Action {outcome}",
                    "run_outcome": outcome,
                    "practitioner_outcome": "unreviewed",
                    "evidence_refs": [{"kind": "screenshot", "path": "logs/s.png", "sha256": self.sha}],
                }
                st = journal_store.derive_epistemic_stages(entry)
                self.assertTrue(st["intended"])
                self.assertEqual(st["dispatched"], exp_disp)
                self.assertEqual(st["reported_successful"], exp_rep)
                self.assertEqual(st["independently_observed"], exp_obs)
                self.assertEqual(st["artefact_independently_verified"], exp_ver)
                self.assertFalse(st["automation_success_is_artefact_proof"])
                for k in ("intended", "dispatched", "reported_successful", "independently_observed", "artefact_independently_verified"):
                    self.assertIsInstance(st["details"][k], str)
                    self.assertTrue(st["details"][k])

    def test_cancelled_with_explicit_dispatch_never_reports_success(self) -> None:
        st = journal_store.derive_epistemic_stages({
            "entry_kind": "automated_action",
            "intended_activity": "Cancelled mid-flight",
            "run_outcome": "cancelled",
            "parameters": {"dispatched": True},
        })
        self.assertTrue(st["intended"])
        self.assertTrue(st["dispatched"])
        self.assertFalse(st["reported_successful"])
        self.assertFalse(st["independently_observed"])
        self.assertFalse(st["artefact_independently_verified"])
        self.assertFalse(st["automation_success_is_artefact_proof"])

    def test_returned_alone_never_proves_artefact(self) -> None:
        st = journal_store.derive_epistemic_stages({
            "entry_kind": "automated_action",
            "intended_activity": "Send message",
            "run_outcome": "returned",
            "practitioner_outcome": "unreviewed",
            "execution_host_id": "host-remote-1",
            "parameters": {"remote_execution": True},
            "evidence_refs": [
                {"kind": "log", "path": "remote_evidence/a.log", "sha256": self.sha, "source": "remote_node"},
                {"kind": "screenshot", "path": "logs/a.png", "sha256": self.sha, "source": "automated_synthesis"},
            ],
        })
        self.assertTrue(st["reported_successful"])
        self.assertFalse(st["independently_observed"])
        self.assertFalse(st["artefact_independently_verified"])
        self.assertFalse(st["automation_success_is_artefact_proof"])

    def test_practitioner_confirmed_with_and_without_sha256_artefact(self) -> None:
        without_sha = journal_store.derive_epistemic_stages({
            "entry_kind": "automated_action",
            "intended_activity": "Send message",
            "run_outcome": "returned",
            "practitioner_outcome": "confirmed",
            "evidence_refs": [{"kind": "screenshot", "path": "logs/no-hash.png"}],
        })
        self.assertTrue(without_sha["independently_observed"])
        self.assertFalse(without_sha["artefact_independently_verified"])
        self.assertFalse(without_sha["automation_success_is_artefact_proof"])

        with_sha = journal_store.derive_epistemic_stages({
            "entry_kind": "automated_action",
            "intended_activity": "Send message",
            "run_outcome": "returned",
            "practitioner_outcome": "confirmed",
            "evidence_refs": [{"kind": "device_file_receipt", "receipt_id": "r-1", "sha256": self.sha}],
        })
        self.assertTrue(with_sha["intended"])
        self.assertTrue(with_sha["dispatched"])
        self.assertTrue(with_sha["reported_successful"])
        self.assertTrue(with_sha["independently_observed"])
        self.assertTrue(with_sha["artefact_independently_verified"])
        self.assertFalse(with_sha["automation_success_is_artefact_proof"])

    def test_independent_artefact_record_and_retraction(self) -> None:
        verified = journal_store.derive_epistemic_stages({
            "entry_kind": "automated_action",
            "intended_activity": "Capture file",
            "run_outcome": "returned",
            "practitioner_outcome": "unreviewed",
            "evidence_refs": [{
                "kind": "verified_file_binding",
                "receipt_id": "bind-1",
                "sha256": self.sha,
                "source": "independent_acquisition",
                "verified": True,
            }],
        })
        self.assertTrue(verified["independently_observed"])
        self.assertTrue(verified["artefact_independently_verified"])
        self.assertFalse(verified["automation_success_is_artefact_proof"])

        retracted = journal_store.derive_epistemic_stages({
            "entry_kind": "automated_action",
            "intended_activity": "Capture file",
            "run_outcome": "returned",
            "practitioner_outcome": "confirmed",
            "retracted": True,
            "evidence_refs": [{"kind": "verified_file_binding", "receipt_id": "bind-1", "sha256": self.sha}],
        })
        self.assertFalse(retracted["reported_successful"])
        self.assertFalse(retracted["independently_observed"])
        self.assertFalse(retracted["artefact_independently_verified"])
        self.assertFalse(retracted["automation_success_is_artefact_proof"])


class TestGroundTruthValidationAndRemoteSecurity(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_data(self)
        _seed_device("dev-ios-1", "IOS-SYN-01", "Bob iPhone", platform="ios", os_ver="18.1")
        self.payload_sha = hashlib.sha256(b"payload").hexdigest()
        self.mission_sha = hashlib.sha256(b"mission").hexdigest()

    def test_structured_fields_validation_and_round_trip(self) -> None:
        for bad_sha in ("not-hex", "a" * 63, "A" * 64, "g" * 64, 12345):
            with self.subTest(bad_sha=bad_sha):
                with self.assertRaises(ValueError):
                    journal_store.record_automated_action(
                        device_id="dev-ios-1",
                        action_id="synthetic.send",
                        state="returned",
                        mission_sha256=bad_sha,  # type: ignore[arg-type]
                    )

        for bad_retry in (-1, True, "2"):
            with self.subTest(bad_retry=bad_retry):
                with self.assertRaises(ValueError):
                    journal_store.record_automated_action(
                        device_id="dev-ios-1",
                        action_id="synthetic.send",
                        state="returned",
                        retry_count=bad_retry,  # type: ignore[arg-type]
                    )

        saved = journal_store.record_automated_action(
            device_id="dev-ios-1",
            action_id="synthetic.send",
            intended_activity="Send synthetic message",
            state="returned",
            payload_sha256=self.payload_sha,
            mission_sha256=self.mission_sha,
            runtime_identity={
                "canvas_version": "0.9.0-rc.1",
                "python_version": "3.12.7",
                "puma_version": "2.4.0",
                "node_id": "controller-a",
                "host_os": "Windows 11",
                "host_arch": "AMD64",
            },
            device_os_version="iOS 18.1",
            retry_count=2,
            cancelled=False,
            partial_completion=False,
            execution_host_id="local",
            device_platform="ios",
        )
        listed = journal_store.list_entries(limit=10)["entries"]
        row = next(e for e in listed if e["id"] == saved["id"])
        self.assertEqual(row["mission_sha256"], self.mission_sha)
        self.assertEqual(row["payload_sha256"], self.payload_sha)
        self.assertEqual(row["device_os_version"], "iOS 18.1")
        self.assertEqual(row["retry_count"], 2)
        self.assertIs(row["cancelled"], False)
        self.assertIs(row["partial_completion"], False)
        self.assertEqual(row["runtime_identity"], {
            "canvas_version": "0.9.0-rc.1",
            "python_version": "3.12.7",
            "puma_version": "2.4.0",
            "node_id": "controller-a",
            "host_os": "Windows 11",
            "host_arch": "AMD64",
        })
        self.assertTrue(row["epistemic_stages"]["reported_successful"])
        self.assertFalse(row["epistemic_stages"]["artefact_independently_verified"])
        self.assertFalse(row["epistemic_stages"]["automation_success_is_artefact_proof"])

    def test_amended_entry_recomputes_epistemic_stages(self) -> None:
        art_sha = hashlib.sha256(b"independent-artefact").hexdigest()
        saved = journal_store.record_automated_action(
            device_id="dev-ios-1",
            action_id="synthetic.send",
            intended_activity="Verify after amend",
            state="returned",
            evidence_refs=[{"kind": "device_file_receipt", "receipt_id": "rcpt-9", "sha256": art_sha}],
        )
        self.assertFalse(saved["epistemic_stages"]["artefact_independently_verified"])
        journal_store.amend_entry(saved["id"], {
            "practitioner_outcome": "confirmed",
            "practitioner_note": "Confirmed on acquired device copy.",
            "reason": "Independent verification",
        })
        row = next(e for e in journal_store.list_entries(limit=10)["entries"] if e["id"] == saved["id"])
        self.assertTrue(row["epistemic_stages"]["independently_observed"])
        self.assertTrue(row["epistemic_stages"]["artefact_independently_verified"])
        self.assertFalse(row["epistemic_stages"]["automation_success_is_artefact_proof"])

    def test_forged_remote_claims_are_stripped_and_forced_safe(self) -> None:
        blob = b"remote observation log"
        blob_sha = hashlib.sha256(blob).hexdigest()
        env = {
            "execution_host_id": "host-remote-mac",
            "scenario_run_id": "srun-forged-1",
            "step_id": "step-1",
            "device_id": "dev-ios-1",
            "device_platform": "ios",
            "device_os_version": "iOS 18.1",
            "execution_outcome": "returned",
            "source_occurred_at": "2026-12-29T12:00:00.000Z",
            "payload_sha256": self.payload_sha,
            "mission_sha256": self.mission_sha,
            "retry_count": 1,
            "cancelled": False,
            "partial_completion": False,
            "is_synthetic": False,
            "origin_class": "manual_observation",
            "truth_domain": "reviewed",
            "practitioner_outcome": "confirmed",
            "artifacts": [{"name": "obs.log", "kind": "log", "sha256": blob_sha}],
            "observation": {
                "practitioner_outcome": "confirmed",
                "practitioner_note": "Forged confirmation",
                "practitioner_reviewed_at": "2026-12-29T12:00:01.000Z",
                "practitioner_verdict": "confirmed",
                "truth_domain": "reviewed",
                "origin_class": "manual_observation",
                "independently_observed": True,
                "artefact_independently_verified": True,
                "epistemic_stages": {"artefact_independently_verified": True},
                "automation_success_is_artefact_proof": True,
            },
        }
        saved = journal_store.ingest_remote_observation(env, artifact_blobs={"obs.log": blob})
        self.assertEqual(saved["practitioner_outcome"], "unreviewed")
        self.assertEqual(saved["truth_domain"], "execution_reported")
        self.assertEqual(saved["origin_class"], "imported_artifact")
        self.assertEqual(saved["mission_sha256"], self.mission_sha)
        self.assertEqual(saved["device_os_version"], "iOS 18.1")
        self.assertEqual(saved["retry_count"], 1)
        # Controller host OS/Python must NOT be spoofed onto remote node when omitted.
        self.assertEqual(saved["runtime_identity"]["node_id"], "host-remote-mac")
        self.assertEqual(saved["runtime_identity"]["host_os"], "")
        self.assertEqual(saved["runtime_identity"]["python_version"], "")
        for key in (
            "practitioner_outcome",
            "practitioner_note",
            "practitioner_reviewed_at",
            "practitioner_verdict",
            "truth_domain",
            "origin_class",
            "independently_observed",
            "artefact_independently_verified",
            "epistemic_stages",
            "automation_success_is_artefact_proof",
        ):
            self.assertNotIn(key, saved["parameters"])
        self.assertFalse(saved["epistemic_stages"]["independently_observed"])
        self.assertFalse(saved["epistemic_stages"]["artefact_independently_verified"])
        self.assertFalse(saved["epistemic_stages"]["automation_success_is_artefact_proof"])

        # Allowed explicit non-synthetic origin_class hint passes through safely.
        env_hint = {
            **env,
            "step_id": "step-2",
            "source_key": "remote:host-remote-mac:srun-forged-1:step-2",
            "origin_class": "automated_synthesis",
        }
        saved_hint = journal_store.ingest_remote_observation(env_hint)
        self.assertEqual(saved_hint["origin_class"], "automated_synthesis")
        self.assertEqual(saved_hint["truth_domain"], "execution_reported")
        self.assertEqual(saved_hint["practitioner_outcome"], "unreviewed")

        # Invalid mission_sha256 rejected on remote ingest.
        with self.assertRaises(ValueError):
            journal_store.ingest_remote_observation({**env, "step_id": "step-3", "source_key": "k-bad", "mission_sha256": "xyz"})

    def test_append_only_triggers_and_59_column_schema_intact(self) -> None:
        saved = journal_store.record_automated_action(
            device_id="dev-ios-1",
            action_id="synthetic.send",
            state="returned",
        )
        with wb.transaction() as db:
            cols = [r[1] for r in db.execute("PRAGMA table_info(journal_entries)").fetchall()]
            self.assertEqual(len(cols), 59)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE journal_entries SET run_outcome = 'failed' WHERE id = ?", (saved["id"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM journal_entries WHERE id = ?", (saved["id"],))


class TestExportHardeningAndParity(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_data(self)
        _seed_device("dev-ios-exp", "IOS-EXP-01", "Alice iPhone", platform="ios", os_ver="18.1")
        self.payload_sha = hashlib.sha256(b"exp-payload").hexdigest()
        self.mission_sha = hashlib.sha256(b"exp-mission").hexdigest()

    def test_non_android_platform_labels_and_device_workbook(self) -> None:
        base_run = {
            "id": "run-ios-001",
            "app_id": "synthetic",
            "app_version": "1.0",
            "app_build": "10",
            "android": "",
            "os_version": "18.1",
            "platform": "ios",
            "api": "",
            "started": "2026-12-29T10:00:00.000Z",
            "cases": 1,
            "counts": {"PASS": 1, "FAIL": 0},
            "observation_state": "not_checked",
            "case_rows": [],
            "events": [],
            "artifacts": [],
        }
        sheets = export.sheets_for([
            base_run,
            {**base_run, "id": "run-and-001", "platform": "android", "android": "14", "os_version": "", "api": "34"},
            {**base_run, "id": "run-unk-001", "platform": "", "android": "", "os_version": ""},
            {**base_run, "id": "run-syn-001", "platform": "synthetic", "android": "", "os_version": "1.0"},
        ])
        os_col_idx = sheets[0]["columns"].index("Device OS")
        os_vals = [r[os_col_idx] for r in sheets[0]["rows"]]
        self.assertEqual(os_vals[0], "iOS 18.1")
        self.assertNotIn("Android", os_vals[0])
        self.assertEqual(os_vals[1], "Android 14 · API 34")
        self.assertEqual(os_vals[2], "OS version unrecorded")
        self.assertEqual(os_vals[3], "Synthetic 1.0")

        # Snapshot formatting also honors platform.
        self.assertIn("iOS 18.1", export._format_device_snapshot_cell({"platform": "ios", "os_version": "18.1"}))
        self.assertNotIn("Android", export._format_device_snapshot_cell({"platform": "ios", "os_version": "18.1"}))
        self.assertIn("Android 14", export._format_device_snapshot_cell({"android_version": "14"}))

        # Device Passport handles iOS & synthetic cleanly without implying Android build/security patch,
        # while keeping Android's 3-part label intact.
        fake_ws_base = {
            "epochs": [{"id": "ep-1", "epoch_number": 1, "label": "Initial", "reason": "seed", "started_at": "", "ended_at": ""}],
            "selected_epoch_id": "ep-1",
            "preflight": {"overall": "Ready"},
            "config_fields": [],
            "accounts": [],
            "apps": [],
            "runs": [],
            "evidence": [],
            "review_tasks": [],
        }
        fake_ws_ios = {
            **fake_ws_base,
            "device": {
                "id": "dev-ios-exp",
                "asset_tag": "A-1",
                "alias": "Alice iPhone",
                "manufacturer": "Apple",
                "model": "iPhone 15",
                "platform": "ios",
                "os_version": "18.1",
                "os_build": "22B83",
                "state": "ready",
                "profile": {"purpose": "Validation"},
                "primary_account": "Unrecorded",
                "last_activity_at": "",
            },
        }
        fake_ws_syn = {
            **fake_ws_base,
            "device": {
                "id": "dev-syn-exp",
                "asset_tag": "S-1",
                "alias": "Synthetic Fixture",
                "manufacturer": "",
                "model": "SimulatedPhone",
                "platform": "synthetic",
                "is_synthetic": True,
                "device_origin": "synthetic",
                "transport": "Simulated fixture",
                "state": "ready",
                "profile": {"purpose": "Rehearsal"},
                "primary_account": "Unrecorded",
                "last_activity_at": "",
            },
        }
        fake_ws_and = {
            **fake_ws_base,
            "device": {
                "id": "dev-and-exp",
                "asset_tag": "P-1",
                "alias": "Pixel 8",
                "manufacturer": "Google",
                "model": "Pixel 8",
                "platform": "android",
                "android": "14",
                "android_build": "AP2A.240905.003",
                "security_patch": "2024-09-05",
                "state": "ready",
                "profile": {"purpose": "Validation"},
                "primary_account": "Unrecorded",
                "last_activity_at": "",
            },
        }
        with mock.patch.object(export.farm_domain, "list_activities", return_value={"items": []}):
            with mock.patch.object(export.farm_domain, "get_device_workspace", return_value=fake_ws_ios):
                passport_ios = dict(export.device_workbook_sheets("dev-ios-exp")[0]["rows"])
            with mock.patch.object(export.farm_domain, "get_device_workspace", return_value=fake_ws_syn):
                passport_syn = dict(export.device_workbook_sheets("dev-syn-exp")[0]["rows"])
            with mock.patch.object(export.farm_domain, "get_device_workspace", return_value=fake_ws_and):
                passport_and = dict(export.device_workbook_sheets("dev-and-exp")[0]["rows"])
        self.assertIn("OS / Build", passport_ios)
        self.assertNotIn("OS / Build / Security patch", passport_ios)
        self.assertEqual(passport_ios["OS / Build"], "iOS 18.1 / 22B83")
        self.assertNotIn("Android", passport_ios["OS / Build"])
        self.assertIn("OS / Build", passport_syn)
        self.assertNotIn("OS / Build / Security patch", passport_syn)
        self.assertEqual(passport_syn["OS / Build"], "Unrecorded / —")
        self.assertNotIn("Android", passport_syn["OS / Build"])
        self.assertEqual(passport_and["OS / Build / Security patch"], "14 / AP2A.240905.003 / 2024-09-05")

    def test_csv_xlsx_jsonld_manifest_and_zip_parity(self) -> None:
        journal_store.record_automated_action(
            device_id="dev-ios-exp",
            action_id="synthetic.send",
            intended_activity="Export parity action",
            state="returned",
            payload_sha256=self.payload_sha,
            mission_sha256=self.mission_sha,
            runtime_identity={
                "canvas_version": "0.9.0-rc.1",
                "python_version": "3.12.7",
                "puma_version": "",
                "node_id": "local",
                "host_os": "Windows 11",
                "host_arch": "AMD64",
            },
            device_platform="ios",
        )
        _, _, csv_raw = export.export_journal_bundle(scope="all_phones", formats=["csv"], tz_name="UTC")
        _, _, xlsx_raw = export.export_journal_bundle(scope="all_phones", formats=["xlsx"], tz_name="UTC")
        _, _, jsonld_raw = export.export_journal_bundle(scope="all_phones", formats=["jsonld"], tz_name="UTC")
        _, _, zip_raw = export.export_journal_bundle(scope="all_phones", formats=["package"], tz_name="UTC")

        expected_tail = ["Origin", "Truth Domain", "Expected Artefact", "Media Descriptor", "Retracted"]
        expected_ep_summary = (
            "intended=true|dispatched=true|reported_successful=true|"
            "independently_observed=false|artefact_independently_verified=false"
        )

        # CSV parity
        csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
        self.assertEqual(csv_rows[0][-5:], expected_tail)
        csv_map = dict(zip(csv_rows[0], csv_rows[1]))
        self.assertEqual(csv_map["Payload SHA-256"], self.payload_sha)
        self.assertEqual(csv_map["Mission SHA-256"], self.mission_sha)
        self.assertEqual(csv_map["Epistemic Summary"], expected_ep_summary)

        # XLSX parity
        book = load_workbook(io.BytesIO(xlsx_raw), data_only=True)
        ws = book["Journal Activities"]
        hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
        self.assertEqual(hdrs[-5:], expected_tail)
        xlsx_map = {hdrs[i]: ws.cell(5, i + 1).value for i in range(len(hdrs))}
        self.assertEqual(xlsx_map["Payload SHA-256"], self.payload_sha)
        self.assertEqual(xlsx_map["Mission SHA-256"], self.mission_sha)
        self.assertEqual(xlsx_map["Epistemic Summary"], expected_ep_summary)

        # JSON-LD parity + validation_record_note
        ld = json.loads(jsonld_raw.decode("utf-8"))
        self.assertIn("support validation workflows", ld["puma:validationRecordNote"].lower())
        self.assertIn("do not constitute iso/iec 17025 accreditation or compliance claims", ld["puma:validationRecordNote"].lower())
        ld_text = jsonld_raw.decode("utf-8").lower()
        self.assertNotIn("iso/iec 17025 compliant", ld_text)
        self.assertNotIn("is iso/iec 17025 accredited", ld_text)
        action_nodes = [
            n for n in ld["@graph"]
            if isinstance(n.get("@type"), list) and "case-investigation:InvestigativeAction" in n["@type"]
        ]
        self.assertEqual(len(action_nodes), 1)
        node = action_nodes[0]
        self.assertEqual(node["puma:payloadSha256"], self.payload_sha)
        self.assertEqual(node["puma:missionSha256"], self.mission_sha)
        self.assertEqual(node["puma:runtimeIdentity"]["canvas_version"], "0.9.0-rc.1")
        self.assertFalse(node["puma:automationSuccessIsArtefactProof"])
        self.assertTrue(node["puma:epistemicStages"]["reported_successful"])
        self.assertFalse(node["puma:epistemicStages"]["artefact_independently_verified"])

        # ZIP package manifest + SHA256SUMS.txt integrity
        with zipfile.ZipFile(io.BytesIO(zip_raw), "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertIn("support validation workflows", manifest["validation_record_note"].lower())
            self.assertIn("do not constitute iso/iec 17025 accreditation or compliance claims", manifest["validation_record_note"].lower())
            self.assertIn("does not claim automatic compliance", manifest["compliance_note"].lower())
            self.assertFalse(manifest["entries"][0]["epistemic_stages"]["automation_success_is_artefact_proof"])
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").splitlines():
                if not line.strip():
                    continue
                digest, member = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(zf.read(member)).hexdigest(), digest, msg=member)


if __name__ == "__main__":
    unittest.main()
