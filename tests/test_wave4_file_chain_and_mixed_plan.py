"""Wave 4 tests: file-chain contracts, device-file receipts, manual boundaries, and blueprint enrollment."""
from __future__ import annotations

import ast
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import blueprints as bp_mod
from puma_canvas.catalog.introspector import describe_method
from puma_canvas.engine import (
    continuation,
    device_file_chain,
    file_input_contract,
    manual_checkpoint,
    recovery,
)
from puma_canvas.engine.blueprint_compiler import expand_scenario_blueprints
from puma_canvas.engine.models import normalize_scenario


def _hex(label: str) -> str:
    return sha256(label.encode("utf-8")).hexdigest()


def _make_scenario_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE scenario_revisions (
        scenario_id TEXT NOT NULL,
        revision INTEGER NOT NULL,
        name TEXT NOT NULL,
        body TEXT NOT NULL,
        saved_at TEXT NOT NULL,
        PRIMARY KEY(scenario_id, revision)
    )""")
    db.execute("""CREATE TABLE scenario_runs (
        id TEXT PRIMARY KEY,
        scenario_id TEXT NOT NULL,
        scenario_revision INTEGER NOT NULL,
        state TEXT NOT NULL,
        started_at TEXT NOT NULL,
        ended_at TEXT NOT NULL DEFAULT '',
        summary TEXT NOT NULL DEFAULT '',
        validation_json TEXT NOT NULL DEFAULT '{}',
        log_text TEXT NOT NULL DEFAULT '',
        fitness_json TEXT NOT NULL DEFAULT '{}'
    )""")
    recovery.ensure_schema(db)
    continuation.ensure_schema(db)
    return db


def _load_installed_puma_definitions() -> dict[str, dict]:
    """Introspect the real installed pumapy 7.1.0 StateGraph classes without fabricating support."""
    import puma

    apps_root = Path(puma.__file__).resolve().parent / "apps"
    defs: dict[str, dict] = {}
    for platform in ("android", "ios"):
        plat_dir = apps_root / platform
        if not plat_dir.is_dir():
            continue
        for py_file in sorted(plat_dir.rglob("*.py")):
            stem = py_file.stem
            if stem == "__init__" or any(tok in stem for tok in ("xpath", "locator", "popup", "state", "date_picker", "parser", "common", "appium_actions")):
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"))
            owner = next(
                (
                    node for node in tree.body
                    if isinstance(node, ast.ClassDef)
                    and any("StateGraph" in ast.unparse(base) for base in node.bases)
                ),
                None,
            )
            if owner is None:
                continue
            app_id = f"ios_{stem}" if platform == "ios" else stem
            actions: list[dict] = []
            for fn in owner.body:
                if not isinstance(fn, ast.FunctionDef) or fn.name.startswith("_"):
                    continue
                if fn.name in action_catalog.INTERNAL_HELPERS:
                    continue
                info = describe_method(fn)
                fields = [{"name": a.arg} for a in fn.args.args if a.arg != "self"]
                act = {
                    "id": fn.name,
                    "fields": fields,
                    "return_type": info["return_type"],
                }
                act["output"] = action_catalog.action_output_spec(act)
                actions.append(act)
            if actions:
                defs[app_id] = {
                    "id": app_id,
                    "platform": platform,
                    "commit": file_input_contract.REVIEWED_COMMIT,
                    "actions": actions,
                }
    return defs


class TestFileInputContractAndAudit(unittest.TestCase):
    ALL_GALLERY_CONSUMERS = [
        ("android", "whatsapp", "send_media", "index"),
        ("android", "whatsapp", "change_profile_picture", "index"),
        ("android", "telegram", "send_media_from_gallery", "media_index"),
        ("android", "telegram_web", "send_media_from_gallery", "media_index"),
        ("android", "slack", "send_picture", "picture_id"),
        ("android", "teleguard", "send_picture", "picture_id"),
        ("ios", "ios_whatsapp", "send_media", "index"),
        ("ios", "ios_telegram", "send_media_from_gallery", "media_index"),
        ("ios", "ios_messages", "send_media", "index"),
    ]

    def test_gallery_position_notes_and_exact_file_inputs_for_android_and_ios(self) -> None:
        for platform, app_id, action_id, field in self.ALL_GALLERY_CONSUMERS:
            defn = {
                "id": app_id,
                "platform": platform,
                "commit": file_input_contract.REVIEWED_COMMIT,
                "actions": [{"id": action_id, "fields": [{"name": field, "exact_file_identity": True}]}],
            }
            target = {"app_id": app_id, "action_id": action_id}
            notes = file_input_contract.gallery_input_notes(target, defn)
            self.assertIn(field, notes, f"Missing note for {platform} {app_id}.{action_id}.{field}")
            if platform == "ios":
                self.assertIn("photo library", notes[field])
            else:
                self.assertIn("gallery", notes[field])
            self.assertTrue(file_input_contract.is_gallery_position_field(app_id, action_id, field, definition=defn))
            self.assertTrue(file_input_contract.is_gallery_position_field(app_id, action_id, field))
            # Even if misdeclared, gallery-position indices must never appear as exact file consumers.
            self.assertEqual(file_input_contract.exact_file_identity_inputs(target, defn), [])

        # Platform mismatch must not emit misleading notes.
        wrong_platform = {
            "id": "ios_whatsapp",
            "platform": "android",
            "commit": file_input_contract.REVIEWED_COMMIT,
            "actions": [{"id": "send_media", "fields": [{"name": "index"}]}],
        }
        self.assertEqual(
            file_input_contract.gallery_input_notes(
                {"app_id": "ios_whatsapp", "action_id": "send_media"}, wrong_platform
            ),
            {},
        )

    def test_exact_file_identity_inputs_only_returns_explicit_declarations(self) -> None:
        defn = {
            "id": "custom_app",
            "platform": "android",
            "commit": file_input_contract.REVIEWED_COMMIT,
            "actions": [
                {
                    "id": "attach_exact",
                    "fields": [
                        {"name": "device_file_receipt"},
                        {"name": "media_uri", "exact_file_identity": True},
                        {"name": "attachment_path", "input_contract": "exact_device_file_identity"},
                    ],
                    "exact_file_identity_inputs": ["content_uri"],
                }
            ],
        }
        self.assertEqual(
            file_input_contract.exact_file_identity_inputs(
                {"app_id": "custom_app", "action_id": "attach_exact"}, defn
            ),
            ["attachment_path", "content_uri", "media_uri"],
        )

    def test_honest_audit_on_real_installed_puma_7_1_0(self) -> None:
        try:
            import puma
        except ImportError:
            self.skipTest("pumapy is not installed in standalone CI environment")

        self.assertTrue(Path(puma.__file__).exists())
        defs = _load_installed_puma_definitions()
        self.assertIn("whatsapp", defs)
        self.assertIn("google_camera", defs)
        self.assertIn("open_camera", defs)
        self.assertIn("ios_whatsapp", defs)
        self.assertIn("ios_telegram", defs)
        self.assertIn("ios_messages", defs)

        audit = file_input_contract.catalogue_device_file_chain_audit(defs)
        self.assertEqual(audit["reviewed_commit"], file_input_contract.REVIEWED_COMMIT)
        self.assertEqual(audit["native_file_producers"], [])
        self.assertEqual(audit["exact_file_consumers"], [])
        self.assertFalse(audit["end_to_end_supported"])
        self.assertIn("0 native device-file producer", audit["limitation_note"])
        self.assertIn("0 exact-file-identity consumer", audit["limitation_note"])

        found_gallery = {
            (row["app_id"], row["action_id"], tuple(row["fields"]))
            for row in audit["gallery_position_consumers"]
        }
        for _, app_id, action_id, field in self.ALL_GALLERY_CONSUMERS:
            if app_id in defs:
                self.assertIn((app_id, action_id, (field,)), found_gallery)

    def test_honest_audit_detects_hypothetical_same_platform_pair_only(self) -> None:
        defs = {
            "producer": {
                "id": "producer",
                "platform": "android",
                "commit": file_input_contract.REVIEWED_COMMIT,
                "actions": [
                    {
                        "id": "capture",
                        "output": {"has_output": True, "device_local_file": True, "return_type": "dict"},
                    }
                ],
            },
            "consumer_ios": {
                "id": "consumer_ios",
                "platform": "ios",
                "commit": file_input_contract.REVIEWED_COMMIT,
                "actions": [
                    {
                        "id": "send_exact",
                        "fields": [{"name": "file_uri", "exact_file_identity": True}],
                    }
                ],
            },
        }
        cross_audit = file_input_contract.catalogue_device_file_chain_audit(defs)
        self.assertFalse(cross_audit["end_to_end_supported"])

        defs["consumer_ios"]["platform"] = "android"
        same_plat = file_input_contract.catalogue_device_file_chain_audit(defs)
        self.assertTrue(same_plat["end_to_end_supported"])


class TestDeviceFileChain(unittest.TestCase):
    def setUp(self) -> None:
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        device_file_chain.ensure_schema(self.db)
        self.serial_a = _hex("serial-phone-a")
        self.serial_b = _hex("serial-phone-b")
        self.file_sha = _hex("camera-capture-bytes")

    def tearDown(self) -> None:
        self.db.close()

    def _record_sample(self, **overrides) -> dict:
        params = {
            "scenario_run_id": "srun-w4-001",
            "node_id": "n-cam",
            "attempt_receipt_id": "att-001",
            "device_id": "dev-a",
            "device_serial_sha256": self.serial_a,
            "epoch_id": "ep-a-1",
            "port": "photo",
            "device_path": "/sdcard/DCIM/Camera/IMG_20261219_001.jpg",
            "content_uri": "content://media/external/images/media/42",
            "mime": "image/jpeg",
            "size_bytes": 24576,
            "sha256": self.file_sha,
            "captured_utc": "2026-12-19T02:50:00Z",
            "source": "device_produced_action",
        }
        params.update(overrides)
        return device_file_chain.record_produced_file(self.db, **params)

    def test_record_idempotency_conflict_and_workstation_rejection(self) -> None:
        rec = self._record_sample()
        self.assertEqual(rec["schema"], "canvas.device-file-receipt/1")
        self.assertEqual(rec["source"], "device_produced_action")

        # Exact duplicate is idempotent.
        dup = self._record_sample()
        self.assertEqual(dup, rec)

        # Conflicting duplicate fails closed.
        with self.assertRaises(ValueError):
            self._record_sample(sha256=_hex("different-bytes"))

        # Workstation-origin markers and host paths must be rejected.
        for bad_kwargs in (
            {"source": "workstation_preparation", "attempt_receipt_id": "att-ws-1"},
            {"device_path": r"C:\Dev\prepared\puma-test-image.png", "content_uri": "", "attempt_receipt_id": "att-ws-2"},
            {"device_path": "/sdcard/prepare_test_image.png", "content_uri": "", "attempt_receipt_id": "att-ws-3"},
            {"device_path": "", "content_uri": "file:///tmp/photo.jpg", "attempt_receipt_id": "att-ws-4"},
            {"device_path": "", "content_uri": "", "attempt_receipt_id": "att-ws-5"},
            {"size_bytes": -1, "attempt_receipt_id": "att-ws-6"},
            {"size_bytes": True, "attempt_receipt_id": "att-ws-7"},
            {"sha256": "not-a-sha", "attempt_receipt_id": "att-ws-8"},
            {"device_serial_sha256": "bad", "attempt_receipt_id": "att-ws-9"},
            {"device_id": "", "attempt_receipt_id": "att-ws-10"},
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad_kwargs}"):
                self._record_sample(**bad_kwargs)

        # SQLite immutability triggers block UPDATE and DELETE.
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "UPDATE canvas_device_file_receipts SET size_bytes = 999 WHERE receipt_id = ?",
                (rec["receipt_id"],),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "DELETE FROM canvas_device_file_receipts WHERE receipt_id = ?",
                (rec["receipt_id"],),
            )

    def test_refuses_all_android_and_ios_gallery_position_consumers(self) -> None:
        rec = self._record_sample()
        probe = lambda _path, _uri: {"size_bytes": rec["size_bytes"], "sha256": rec["sha256"]}
        for platform, app_id, action_id, field in TestFileInputContractAndAudit.ALL_GALLERY_CONSUMERS:
            defn = {
                "id": app_id,
                "platform": platform,
                "commit": file_input_contract.REVIEWED_COMMIT,
                "actions": [{"id": action_id, "fields": [{"name": field}]}],
            }
            # Refused both with explicit target/definition and without them.
            with self.assertRaises(ValueError, msg=f"Should refuse {app_id}.{action_id}.{field}"):
                device_file_chain.resolve_and_verify_consumer_input(
                    self.db,
                    receipt_id=rec["receipt_id"],
                    consumer_device_id="dev-a",
                    consumer_device_serial_sha256=self.serial_a,
                    consumer_app_id=app_id,
                    consumer_action_id=action_id,
                    consumer_field=field,
                    live_probe=probe,
                    target={"app_id": app_id, "action_id": action_id},
                    definition=defn,
                )
            with self.assertRaises(ValueError, msg=f"Should refuse without def {app_id}.{action_id}.{field}"):
                device_file_chain.resolve_and_verify_consumer_input(
                    self.db,
                    receipt_id=rec["receipt_id"],
                    consumer_device_id="dev-a",
                    consumer_device_serial_sha256=self.serial_a,
                    consumer_app_id=app_id,
                    consumer_action_id=action_id,
                    consumer_field=field,
                    live_probe=probe,
                )

    def test_resolve_tamper_cross_device_drift_and_exact_match(self) -> None:
        rec = self._record_sample()
        exact_probe = lambda _path, _uri: {"size_bytes": 24576, "sha256": self.file_sha}

        # Exact live probe match passes.
        bound = device_file_chain.resolve_and_verify_consumer_input(
            self.db,
            receipt_id=rec["receipt_id"],
            consumer_device_id="dev-a",
            consumer_device_serial_sha256=self.serial_a,
            consumer_app_id="future_exact_sender",
            consumer_action_id="send_exact_file",
            consumer_field="device_file_path",
            live_probe=exact_probe,
        )
        self.assertTrue(bound["verified"])
        self.assertTrue(bound["live_probe_verified"])
        self.assertEqual(bound["receipt_id"], rec["receipt_id"])
        self.assertEqual(bound["sha256"], self.file_sha)

        # Missing receipt fails closed.
        with self.assertRaises(ValueError):
            device_file_chain.resolve_and_verify_consumer_input(
                self.db,
                receipt_id="dfr-missing",
                consumer_device_id="dev-a",
                consumer_device_serial_sha256=self.serial_a,
                consumer_app_id="future_exact_sender",
                consumer_action_id="send_exact_file",
                consumer_field="device_file_path",
                live_probe=exact_probe,
            )

        # Wrong phone ID or serial SHA-256 fails closed.
        with self.assertRaises(ValueError):
            device_file_chain.resolve_and_verify_consumer_input(
                self.db,
                receipt_id=rec["receipt_id"],
                consumer_device_id="dev-b",
                consumer_device_serial_sha256=self.serial_a,
                consumer_app_id="future_exact_sender",
                consumer_action_id="send_exact_file",
                consumer_field="device_file_path",
                live_probe=exact_probe,
            )
        with self.assertRaises(ValueError):
            device_file_chain.resolve_and_verify_consumer_input(
                self.db,
                receipt_id=rec["receipt_id"],
                consumer_device_id="dev-a",
                consumer_device_serial_sha256=self.serial_b,
                consumer_app_id="future_exact_sender",
                consumer_action_id="send_exact_file",
                consumer_field="device_file_path",
                live_probe=exact_probe,
            )

        # Live probe drift (size or SHA-256 or missing payload) fails closed.
        for bad_probe in (
            lambda _p, _u: {"size_bytes": 100, "sha256": self.file_sha},
            lambda _p, _u: {"size_bytes": 24576, "sha256": _hex("drifted")},
            lambda _p, _u: {"size_bytes": 24576},
            lambda _p, _u: None,
        ):
            with self.assertRaises(ValueError):
                device_file_chain.resolve_and_verify_consumer_input(
                    self.db,
                    receipt_id=rec["receipt_id"],
                    consumer_device_id="dev-a",
                    consumer_device_serial_sha256=self.serial_a,
                    consumer_app_id="future_exact_sender",
                    consumer_action_id="send_exact_file",
                    consumer_field="device_file_path",
                    live_probe=bad_probe,
                )

        # Tampered record_digest in SQLite fails closed.
        forged_id = "dfr-" + _hex("forged")
        self.db.execute(
            """INSERT INTO canvas_device_file_receipts (
                receipt_id, scenario_run_id, node_id, attempt_receipt_id,
                device_id, device_serial_sha256, epoch_id, port,
                device_path, content_uri, mime, size_bytes, sha256,
                captured_utc, source, record_digest
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                forged_id, "srun-w4-001", "n-cam", "att-forged",
                "dev-a", self.serial_a, "ep-a-1", "photo",
                "/sdcard/DCIM/Camera/IMG.jpg", "", "image/jpeg", 24576, self.file_sha,
                "2026-12-19T02:50:00Z", "device_produced_action", _hex("wrong-digest"),
            ),
        )
        with self.assertRaises(ValueError):
            device_file_chain.resolve_and_verify_consumer_input(
                self.db,
                receipt_id=forged_id,
                consumer_device_id="dev-a",
                consumer_device_serial_sha256=self.serial_a,
                consumer_app_id="future_exact_sender",
                consumer_action_id="send_exact_file",
                consumer_field="device_file_path",
                live_probe=exact_probe,
            )


class TestManualBoundaryLifecycle(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _make_scenario_db()
        manual_checkpoint.ensure_schema(self.db)
        self.run_id = "srun-mixed-1"
        self.snapshot = _hex("mixed-snapshot")
        self.db.execute(
            "INSERT INTO scenario_runs(id, scenario_id, scenario_revision, state, started_at) VALUES (?,?,?,?,?)",
            (self.run_id, "scn-mixed", 1, "running", "2026-12-19T02:50:00Z"),
        )
        # Seed Auto1 as already entered with a receipt, Auto2 still queued.
        self.db.executemany(
            "INSERT INTO canvas_recovery_tickets VALUES (?,?,?,?,?,?)",
            [
                (self.run_id, "Auto1", "dev-a", "", self.snapshot, "queued"),
                (self.run_id, "Auto2", "dev-a", "", self.snapshot, "queued"),
            ],
        )
        self.db.execute(
            "UPDATE canvas_recovery_tickets SET state='entered' WHERE scenario_run_id=? AND node_id='Auto1'",
            (self.run_id,),
        )
        recovery.prepare(
            self.db,
            srun_id=self.run_id,
            node_id="Auto1",
            iteration=1,
            repetition=1,
            attempt=1,
            actor_device_id="dev-a",
            target_device_id="",
            admitted_at="2026-12-19T02:50:01Z",
            configuration_sha256=_hex("cfg-auto1"),
            execution_channel="physical",
            sequence=1,
            actor_epoch_id="ep-1",
            target_epoch_id="",
            output_key="out-auto1",
        )

    def tearDown(self) -> None:
        self.db.close()

    def test_automatic_run_still_refuses_manual_node(self) -> None:
        nodes = [
            {"id": "Auto1", "action_id": "send_message"},
            {"id": "Manual1", "action_id": "manual_checkpoint"},
            {"id": "Auto2", "action_id": "send_message"},
        ]
        self.assertTrue(manual_checkpoint.is_manual(nodes[1]))
        with self.assertRaises(ValueError):
            manual_checkpoint.refuse_automatic(nodes)

    def test_mixed_plan_pause_verify_consume_and_replay_protection(self) -> None:
        absence = _hex("session-absence")
        fresh_sha = _hex("fresh-ui-dump")

        # Refuse pause without session release or valid absence hash.
        with self.assertRaises(ValueError):
            manual_checkpoint.pause_at_boundary(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                device_id="dev-a",
                epoch_id="ep-1",
                completed_node_ids=["Auto1"],
                remaining_node_ids=["Auto2"],
                session_released=False,
                session_absence_sha256=absence,
            )
        with self.assertRaises(ValueError):
            manual_checkpoint.pause_at_boundary(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                device_id="dev-a",
                epoch_id="ep-1",
                completed_node_ids=["Auto1"],
                remaining_node_ids=["Auto2"],
                session_released=True,
                session_absence_sha256="not-a-hash",
            )
        # Refuse pause if Auto1 is snuck into remaining_node_ids even when completed_node_ids omits it.
        with self.assertRaises(ValueError):
            manual_checkpoint.pause_at_boundary(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                device_id="dev-a",
                epoch_id="ep-1",
                completed_node_ids=[],
                remaining_node_ids=["Auto1", "Auto2"],
                session_released=True,
                session_absence_sha256=absence,
            )

        paused = manual_checkpoint.pause_at_boundary(
            self.db,
            scenario_run_id=self.run_id,
            node_id="Manual1",
            device_id="dev-a",
            epoch_id="ep-1",
            completed_node_ids=["Auto1"],
            remaining_node_ids=["Auto2"],
            session_released=True,
            session_absence_sha256=absence,
        )
        self.assertEqual(paused["state"], "paused_at_manual_boundary")

        # Refuse resume on unresolved outcome, missing fresh check, bad hash, or stale epoch.
        for bad_kwargs in (
            {"outcome": "unresolved"},
            {"fresh_state_check": ""},
            {"fresh_state_sha256": "short"},
            {"device_epoch_id": "ep-stale"},
            {"operator": ""},
        ):
            params = {
                "scenario_run_id": self.run_id,
                "node_id": "Manual1",
                "operator": "qa-operator",
                "outcome": "observed",
                "note": "Observed user completed prompt.",
                "fresh_state_check": "home_screen_unlocked",
                "fresh_state_sha256": fresh_sha,
                "device_epoch_id": "ep-1",
            }
            params.update(bad_kwargs)
            with self.assertRaises(ValueError, msg=f"Should reject {bad_kwargs}"):
                manual_checkpoint.verify_boundary_and_authorize_resume(self.db, **params)

        verified = manual_checkpoint.verify_boundary_and_authorize_resume(
            self.db,
            scenario_run_id=self.run_id,
            node_id="Manual1",
            operator="qa-operator",
            outcome="observed",
            note="Observed user completed prompt.",
            fresh_state_check="home_screen_unlocked",
            fresh_state_sha256=fresh_sha,
            device_epoch_id="ep-1",
        )
        self.assertEqual(verified["state"], "post_manual_verified")
        token = verified["resume_token"]
        self.assertTrue(token)

        # Immutable verification row blocks UPDATE/DELETE.
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "UPDATE canvas_manual_boundary_verifications SET note='tampered' WHERE verification_digest=?",
                (verified["verification_digest"],),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "DELETE FROM canvas_manual_boundary_verifications WHERE verification_digest=?",
                (verified["verification_digest"],),
            )

        # Refuse overlap if caller claims Auto2 was already entered.
        with self.assertRaises(ValueError):
            manual_checkpoint.consume_resume_authorization(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                resume_token=token,
                entered_or_completed_node_ids=["Auto1", "Auto2"],
            )

        # Refuse bad token.
        with self.assertRaises(ValueError):
            manual_checkpoint.consume_resume_authorization(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                resume_token="wrong-token",
                entered_or_completed_node_ids=["Auto1"],
            )

        # Valid single-use consume succeeds once and returns only unentered remaining node IDs.
        allowed = manual_checkpoint.consume_resume_authorization(
            self.db,
            scenario_run_id=self.run_id,
            node_id="Manual1",
            resume_token=token,
            entered_or_completed_node_ids=["Auto1"],
        )
        self.assertEqual(allowed, ["Auto2"])

        # Token reuse fails closed.
        with self.assertRaises(ValueError):
            manual_checkpoint.consume_resume_authorization(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                resume_token=token,
                entered_or_completed_node_ids=["Auto1"],
            )

        listed = manual_checkpoint.list_boundaries(self.db, self.run_id)
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["state"], "resuming_remaining")
        self.assertTrue(listed[0]["token_consumed"])
        self.assertEqual(listed[0]["verification"]["operator"], "qa-operator")

    def test_consume_refuses_overlap_from_tickets_and_receipts(self) -> None:
        # Prepare a boundary where Auto1 is marked completed, then tamper-advance Auto2 into tickets.
        manual_checkpoint.pause_at_boundary(
            self.db,
            scenario_run_id=self.run_id,
            node_id="Manual1",
            device_id="dev-a",
            epoch_id="ep-1",
            completed_node_ids=["Auto1"],
            remaining_node_ids=["Auto2"],
            session_released=True,
            session_absence_sha256=_hex("absence-2"),
        )
        verified = manual_checkpoint.verify_boundary_and_authorize_resume(
            self.db,
            scenario_run_id=self.run_id,
            node_id="Manual1",
            operator="qa-operator",
            outcome="observed",
            note="Verified.",
            fresh_state_check="screen_ok",
            fresh_state_sha256=_hex("fresh-2"),
            device_epoch_id="ep-1",
        )
        # Mark Auto2 entered in canvas_recovery_tickets after verification.
        self.db.execute(
            "UPDATE canvas_recovery_tickets SET state='entered' WHERE scenario_run_id=? AND node_id='Auto2'",
            (self.run_id,),
        )
        with self.assertRaises(ValueError):
            manual_checkpoint.consume_resume_authorization(
                self.db,
                scenario_run_id=self.run_id,
                node_id="Manual1",
                resume_token=verified["resume_token"],
                entered_or_completed_node_ids=["Auto1"],
            )


class TestBlueprintContinuationEnrollment(unittest.TestCase):
    def _build_blueprint_scenario(self) -> dict:
        snap = {
            "id": "bp-greet",
            "name": "Greet Blueprint",
            "version": "1.0",
            "revision": 2,
            "supports_repetitions": False,
            "roles": [{"id": "sender", "label": "Sender"}],
            "exposed_params": [],
            "exposed_outputs": [],
            "steps": [
                {
                    "id": "s1",
                    "kind": "action",
                    "app_id": "whatsapp",
                    "action_id": "send_message",
                    "label": "Send hello",
                    "role_id": "sender",
                    "inputs": {"conversation": "Alice", "message": "hi"},
                },
                {
                    "id": "s2",
                    "kind": "action",
                    "app_id": "whatsapp",
                    "action_id": "send_message",
                    "label": "Send follow-up",
                    "role_id": "sender",
                    "inputs": {"conversation": "Alice", "message": "bye"},
                },
            ],
            "edges": [{"id": "be1", "from": "s1", "to": "s2", "condition": "always"}],
        }
        snap["content_hash"] = bp_mod.compute_content_hash(snap)
        return normalize_scenario({
            "id": "scn-bp-1",
            "name": "Blueprint Test Scenario",
            "revision": 3,
            "seed": 42,
            "nodes": [
                {
                    "id": "n-bp",
                    "kind": "blueprint",
                    "label": "Greet",
                    "x": 0,
                    "y": 0,
                    "blueprint": {
                        "blueprint_id": "bp-greet",
                        "version": "1.0",
                        "revision": 2,
                        "content_hash": snap["content_hash"],
                        "instance_mode": "linked",
                        "role_bindings": {"sender": "dev-a"},
                        "param_values": {},
                        "pinned_snapshot": snap,
                    },
                }
            ],
            "edges": [],
        })

    def test_blueprint_expanded_plan_enrolls_with_binding_and_monotonic_triggers(self) -> None:
        db = _make_scenario_db()
        try:
            scn = self._build_blueprint_scenario()
            expanded = expand_scenario_blueprints(scn)
            active_nodes = expanded["nodes"]
            self.assertEqual(len(active_nodes), 2)
            bp_hash = scn["nodes"][0]["blueprint"]["content_hash"]

            db.execute(
                "INSERT INTO scenario_revisions(scenario_id, revision, name, body, saved_at) VALUES (?,?,?,?,?)",
                (scn["id"], scn["revision"], scn["name"], json.dumps(scn, ensure_ascii=False), "2026-12-19T02:50:00Z"),
            )
            fit = {
                "execution_mode": "complete",
                "iterations_requested": 1,
                "execution_channel": "physical",
                "ordered_node_ids": [n["id"] for n in active_nodes],
            }
            enrolled = continuation.enroll(db, "srun-bp-1", scn, fit, active_nodes)
            self.assertTrue(enrolled)

            proto = fit["continuation_protocol"]
            self.assertEqual(proto["kind"], continuation.PROTOCOL)
            self.assertEqual(len(proto["blueprint_bindings"]), 2)
            for item in proto["blueprint_bindings"]:
                self.assertEqual(item["blueprint_content_hash"], bp_hash)
                self.assertIn(item["expanded_node_id"], {n["id"] for n in active_nodes})

            tickets = db.execute(
                "SELECT * FROM canvas_recovery_tickets WHERE scenario_run_id=? ORDER BY node_id",
                ("srun-bp-1",),
            ).fetchall()
            self.assertEqual(len(tickets), 2)
            self.assertTrue(all(t["state"] == "queued" for t in tickets))

            bindings = db.execute(
                "SELECT * FROM canvas_recovery_ticket_blueprints WHERE scenario_run_id=? ORDER BY node_id",
                ("srun-bp-1",),
            ).fetchall()
            self.assertEqual(len(bindings), 2)
            self.assertEqual({b["blueprint_content_hash"] for b in bindings}, {bp_hash})
            self.assertEqual({b["expanded_node_id"] for b in bindings}, {n["id"] for n in active_nodes})

            # Monotonicity triggers remain strictly enforced.
            db.execute(
                "INSERT INTO scenario_runs(id, scenario_id, scenario_revision, state, started_at) VALUES (?,?,?,?,?)",
                ("srun-bp-1", scn["id"], scn["revision"], "running", "2026-12-19T02:50:00Z"),
            )
            first = active_nodes[0]
            # Receipt before ticket entry must abort.
            with self.assertRaises(sqlite3.IntegrityError):
                recovery.prepare(
                    db,
                    srun_id="srun-bp-1",
                    node_id=first["id"],
                    iteration=1,
                    repetition=1,
                    attempt=1,
                    actor_device_id=first["device_id"],
                    target_device_id="",
                    admitted_at="2026-12-19T02:50:01Z",
                    configuration_sha256=_hex("bp-cfg"),
                    execution_channel="physical",
                    sequence=1,
                    actor_epoch_id="ep-1",
                    target_epoch_id="",
                    output_key="out-bp-1",
                )
            # Forward queued -> entered allowed; reset entered -> queued must abort.
            db.execute(
                "UPDATE canvas_recovery_tickets SET state='entered' WHERE scenario_run_id=? AND node_id=?",
                ("srun-bp-1", first["id"]),
            )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "UPDATE canvas_recovery_tickets SET state='queued' WHERE scenario_run_id=? AND node_id=?",
                    ("srun-bp-1", first["id"]),
                )
            # Receipt after entry succeeds.
            res = recovery.prepare(
                db,
                srun_id="srun-bp-1",
                node_id=first["id"],
                iteration=1,
                repetition=1,
                attempt=1,
                actor_device_id=first["device_id"],
                target_device_id="",
                admitted_at="2026-12-19T02:50:01Z",
                configuration_sha256=_hex("bp-cfg"),
                execution_channel="physical",
                sequence=1,
                actor_epoch_id="ep-1",
                target_epoch_id="",
                output_key="out-bp-1",
            )
            self.assertTrue(res.created)
            # Tampered expanded node is refused enrollment.
            tampered = [dict(n) for n in active_nodes]
            tampered[0] = {**tampered[0], "device_id": "dev-wrong"}
            fit2 = {
                "execution_mode": "complete",
                "iterations_requested": 1,
                "execution_channel": "physical",
                "ordered_node_ids": [n["id"] for n in tampered],
            }
            self.assertFalse(continuation.enroll(db, "srun-bp-2", scn, fit2, tampered))
            # Immutable blueprint binding table blocks UPDATE/DELETE.
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "UPDATE canvas_recovery_ticket_blueprints SET blueprint_content_hash='tampered' WHERE scenario_run_id=?",
                    ("srun-bp-1",),
                )
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(
                    "DELETE FROM canvas_recovery_ticket_blueprints WHERE scenario_run_id=?",
                    ("srun-bp-1",),
                )
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
