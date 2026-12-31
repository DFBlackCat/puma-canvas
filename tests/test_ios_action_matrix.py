"""Verification tests for docs/bridge/IOS_ACTION_MATRIX.csv."""

from __future__ import annotations

import csv
import json
import os
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

MATRIX_PATH = REPO_ROOT / "docs" / "bridge" / "IOS_ACTION_MATRIX.csv"
REGISTER_PATH = REPO_ROOT / "docs" / "puma_app_capabilities.json"

EXPECTED_COLUMNS = (
    "app_id",
    "app_name",
    "bundle_id",
    "class_name",
    "module",
    "pinned_version",
    "action_id",
    "method_signature",
    "param_types",
    "optional_params",
    "device_note",
    "consequential_flag",
    "import_ok",
    "authorable",
    "compilable",
    "signature_bind_ok",
    "double_dispatch_status",
    "physically_observed",
    "prior_operator_cli_observation",
    "unsupported_reason",
    "defect_detail",
)

BOOL_COLUMNS = (
    "consequential_flag",
    "import_ok",
    "authorable",
    "compilable",
    "signature_bind_ok",
    "physically_observed",
)

VALID_DOUBLE_STATUSES = frozenset({
    "ok_inert_double",
    "ok_with_type_gap",
    "bind_failed",
    "double_failed",
    "skipped_import_failed",
})

PRIVATE_PATH_RE = re.compile(r"([A-Za-z]:\\|/Users/|/home/|Clean-Recipient-|00008\d{3}-)")


def _candidate_staged_roots() -> list[Path]:
    roots: list[Path] = []
    env_root = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env_root:
        roots.append(Path(env_root))
    roots.append(Path(r"C:\Dev\Canvas-v1-Candidate-Staging\Clean-Recipient-Beta080-b6"))
    roots.append(REPO_ROOT.parent)
    return roots


def _find_staged_root() -> Path | None:
    for root in _candidate_staged_roots():
        if (root / "puma" / "puma" / "apps" / "ios").is_dir() and (root / "puma" / ".git").exists():
            return root
    return None


class TestIosActionMatrix(unittest.TestCase):
    def _load_rows(self) -> tuple[list[str], list[dict[str, str]]]:
        self.assertTrue(MATRIX_PATH.is_file(), f"Missing matrix CSV: {MATRIX_PATH}")
        with MATRIX_PATH.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)
        return fieldnames, rows

    def test_csv_schema_uniqueness_hygiene_and_enums(self) -> None:
        fieldnames, rows = self._load_rows()
        self.assertEqual(tuple(fieldnames), EXPECTED_COLUMNS)
        self.assertGreater(len(rows), 0)

        pairs: list[tuple[str, str]] = []
        for idx, row in enumerate(rows, 1):
            pair = (row["app_id"], row["action_id"])
            pairs.append(pair)
            for col in EXPECTED_COLUMNS:
                self.assertTrue(
                    row[col].strip(),
                    f"Row {idx} ({pair}) has blank required column '{col}'",
                )
                self.assertNotIn("\u2014", row[col], f"Row {idx} ({pair}) column '{col}' contains em dash")
                self.assertIsNone(
                    PRIVATE_PATH_RE.search(row[col]),
                    f"Row {idx} ({pair}) column '{col}' leaks private path or UDID: {row[col]!r}",
                )
            for bcol in BOOL_COLUMNS:
                self.assertIn(row[bcol], {"true", "false"}, f"Row {idx} ({pair}) invalid bool in '{bcol}': {row[bcol]!r}")
            self.assertIn(
                row["double_dispatch_status"],
                VALID_DOUBLE_STATUSES,
                f"Row {idx} ({pair}) invalid double_dispatch_status: {row['double_dispatch_status']!r}",
            )
            # Matrix never claims Canvas UI physical acceptance.
            self.assertEqual(row["physically_observed"], "false", f"Row {idx} ({pair}) must remain physically_observed=false")

        self.assertEqual(len(pairs), len(set(pairs)), "Duplicate (app_id, action_id) rows detected")
        self.assertEqual(pairs, sorted(pairs), "CSV rows must be deterministically sorted by (app_id, action_id)")

        # Safari visit_url_new_tab records prior CLI observation separately from Canvas UI acceptance.
        safari_row = next(r for r in rows if (r["app_id"], r["action_id"]) == ("ios_safari", "visit_url_new_tab"))
        self.assertEqual(safari_row["physically_observed"], "false")
        self.assertIn("2026-12-31", safari_row["prior_operator_cli_observation"])
        self.assertIn("not Canvas UI acceptance", safari_row["prior_operator_cli_observation"])

        # App list matches docs/puma_app_capabilities.json even in detached CI.
        register = json.loads(REGISTER_PATH.read_text(encoding="utf-8-sig"))
        expected_apps = sorted(entry["id"] for entry in register.get("ios_applications") or [])
        actual_apps = sorted({r["app_id"] for r in rows})
        self.assertEqual(actual_apps, expected_apps)

    def test_completeness_matches_action_catalog_when_staged_puma_present(self) -> None:
        staged_root = _find_staged_root()
        if staged_root is None:
            self.skipTest("Staged pinned puma checkout absent; verified app list against docs/puma_app_capabilities.json.")

        import action_catalog

        action_catalog.clear_cache()
        defs = action_catalog.definitions(staged_root)
        catalog_pairs = {
            (app_id, act["id"])
            for app_id, app_def in defs.items()
            if app_def.get("platform") == "ios"
            for act in app_def.get("actions") or []
        }
        _, rows = self._load_rows()
        csv_pairs = {(r["app_id"], r["action_id"]) for r in rows}
        self.assertEqual(csv_pairs, catalog_pairs)

    def test_remediated_ios_action_contracts_and_runner_coercion(self) -> None:
        staged_root = _find_staged_root()
        if staged_root is None:
            self.skipTest("Staged pinned puma checkout absent; skipped live catalog contract assertions.")

        puma_str = str(staged_root / "puma")
        if puma_str not in sys.path:
            sys.path.insert(0, puma_str)

        from datetime import datetime, timezone
        import importlib
        import action_catalog
        import action_runner
        import presentation_catalog

        action_catalog.clear_cache()
        defs = action_catalog.definitions(staged_root)
        ios_defs = {k: v for k, v in defs.items() if v.get("platform") == "ios"}
        reg_ios = {r["id"]: r for r in action_catalog.full_registry(staged_root) if r.get("platform") == "ios"}

        def _act(app_id: str, action_id: str) -> dict:
            return next(a for a in ios_defs[app_id]["actions"] if a["id"] == action_id)

        def _fld(app_id: str, action_id: str, field_name: str) -> dict:
            return next(f for f in _act(app_id, action_id)["fields"] if f["name"] == field_name)

        # 1. str -> datetime authoring & coercion (4 actions, 5 params)
        dt_cases = (
            ("ios_calendar", "add_event", "start", {"title": "Synthetic Meeting"}),
            ("ios_calendar", "add_event", "end", {"title": "Synthetic Meeting", "start": "2026-12-31T10:00:00"}),
            ("ios_calendar", "get_event_details", "date", {"title": "Synthetic Meeting"}),
            ("ios_calendar", "delete_event", "date", {"title": "Synthetic Meeting"}),
            ("ios_reminders", "add_reminder", "due", {"title": "Synthetic Reminder"}),
        )
        for app_id, action_id, fname, base in dt_cases:
            fld = _fld(app_id, action_id, fname)
            self.assertEqual(fld["kind"], "text")
            self.assertEqual(fld.get("format"), "datetime")
            cls = getattr(importlib.import_module(ios_defs[app_id]["module"]), ios_defs[app_id]["class_name"])
            for raw, expected in (
                ("2026-12-31T10:00:00", datetime(2026, 12, 31, 10, 0, 0)),
                ("2026-12-31T10:00:00Z", datetime(2026, 12, 31, 10, 0, 0, tzinfo=timezone.utc)),
                ("2026-12-31", datetime(2026, 12, 31, 0, 0, 0)),
            ):
                validated = action_catalog.validate_steps(ios_defs[app_id], [{"action": action_id, "inputs": {**base, fname: raw}}])
                coerced = action_runner._coerce_enum_arguments(cls, validated[0])
                self.assertEqual(coerced["arguments"][fname], expected)
            with self.assertRaises(ValueError):
                action_catalog.validate_steps(ios_defs[app_id], [{"action": action_id, "inputs": {**base, fname: "not-a-date"}}])
            with self.assertRaises(ValueError):
                action_runner._coerce_enum_arguments(cls, {"action": action_id, "arguments": {**base, fname: "not-a-date"}})

        # 2. ios_messages.react_to_message Reaction enum choice
        reaction_fld = _fld("ios_messages", "react_to_message", "reaction")
        self.assertEqual(reaction_fld["kind"], "choice")
        self.assertEqual([c["value"] for c in reaction_fld["choices"]], ["HEART", "THUMBS_UP", "THUMBS_DOWN", "HAHA", "EMPHASIZE", "QUESTION"])
        msg_mod = importlib.import_module(ios_defs["ios_messages"]["module"])
        validated = action_catalog.validate_steps(
            ios_defs["ios_messages"],
            [{"action": "react_to_message", "inputs": {"message_text": "Synthetic Hi", "reaction": "HEART"}}],
        )
        coerced_react = action_runner._coerce_enum_arguments(msg_mod.Messages, validated[0])
        self.assertIs(coerced_react["arguments"]["reaction"], msg_mod.Reaction.HEART)

        # 3. requires_account accuracy in both definitions() and full_registry()
        for acct_app in ("ios_whatsapp", "ios_messages", "ios_app_store", "ios_telegram"):
            self.assertTrue(ios_defs[acct_app]["requires_account"], acct_app)
            self.assertTrue(reg_ios[acct_app]["requires_account"], acct_app)
        for non_acct in ("ios_apple_maps", "ios_calendar", "ios_contacts", "ios_reminders", "ios_safari", "ios_settings"):
            self.assertFalse(ios_defs[non_acct]["requires_account"], non_acct)
            self.assertFalse(reg_ios[non_acct]["requires_account"], non_acct)

        # 4. device_note populated with key upstream caveats
        self.assertIn("Auto-Lock", ios_defs["ios_settings"]["device_note"])
        self.assertIn("start_navigation", ios_defs["ios_apple_maps"]["device_note"])
        self.assertIn("Face ID", ios_defs["ios_safari"]["device_note"])
        for msg_kw in ("start_conversation", "reply_to_message", "edit_message", "delete_message_for_everyone", "send_voice_message", "send_live_location", "search_conversations"):
            self.assertIn(msg_kw, ios_defs["ios_messages"]["device_note"])

        # 5. ios_whatsapp.add_status.caption required
        cap_fld = _fld("ios_whatsapp", "add_status", "caption")
        self.assertTrue(cap_fld["required"])
        self.assertNotIn("default", cap_fld)
        with self.assertRaises(ValueError):
            action_catalog.validate_steps(ios_defs["ios_whatsapp"], [{"action": "add_status", "inputs": {"caption": ""}}])
        self.assertTrue(action_runner._native_parameter_bounds_error({"id": "ios_whatsapp", "steps": [{"action": "add_status", "arguments": {"caption": "  "}}]}))

        # 6. ios_app_store country and timeout>=1
        for bad_cc in ("INVALID123", "n", "12", "usa"):
            with self.assertRaises(ValueError):
                action_catalog.validate_session(ios_defs["ios_app_store"], {"country": bad_cc})
        self.assertEqual(action_catalog.validate_session(ios_defs["ios_app_store"], {"country": "nl"})["session"]["country"], "nl")
        self.assertEqual(action_catalog.validate_session(ios_defs["ios_app_store"], {"country": "US"})["session"]["country"], "US")
        for app_act in ("install_app", "update_app"):
            self.assertTrue(action_runner._native_parameter_bounds_error({"id": "ios_app_store", "steps": [{"action": app_act, "arguments": {"bundle_id": "com.example.synthetic", "timeout": 0}}]}))
            self.assertTrue(action_runner._native_parameter_bounds_error({"id": "ios_app_store", "steps": [{"action": app_act, "arguments": {"bundle_id": "com.example.synthetic", "timeout": True}}]}))

        # 7. minimum=1 guards across 10 actions
        min_one_cases = (
            ("ios_safari", "visit_url", "tab_index", {"url_string": "https://example.test"}),
            ("ios_safari", "bookmark_page", "tab_index", {}),
            ("ios_safari", "load_bookmark", "tab_index", {"title": "Synthetic"}),
            ("ios_safari", "delete_bookmark", "tab_index", {"title": "Synthetic"}),
            ("ios_messages", "send_media", "index", {}),
            ("ios_messages", "send_voice_message", "duration", {}),
            ("ios_whatsapp", "send_media", "index", {}),
            ("ios_whatsapp", "change_profile_picture", "index", {}),
            ("ios_whatsapp", "send_voice_message", "duration", {}),
        )
        for app_id, action_id, fname, base in min_one_cases:
            self.assertEqual(_fld(app_id, action_id, fname).get("minimum"), 1)
            for bad_val in ("0", "-1"):
                with self.assertRaises(ValueError):
                    action_catalog.validate_steps(ios_defs[app_id], [{"action": action_id, "inputs": {**base, fname: bad_val}}])
            self.assertTrue(action_runner._native_parameter_bounds_error({"id": app_id, "steps": [{"action": action_id, "arguments": {**base, fname: 0}}]}))
        # Omitting optional tab_index on Safari remains valid.
        action_catalog.validate_steps(ios_defs["ios_safari"], [{"action": "visit_url", "inputs": {"url_string": "https://example.test"}}])

        # 8. >=2 item validation on ios_messages.create_group and ios_whatsapp.send_broadcast
        for app_id, action_id, fname, base in (
            ("ios_messages", "create_group", "members", {"first_message": "Synthetic"}),
            ("ios_whatsapp", "send_broadcast", "receivers", {"broadcast_text": "Synthetic"}),
        ):
            with self.assertRaises(ValueError):
                action_catalog.validate_steps(ios_defs[app_id], [{"action": action_id, "inputs": {**base, fname: '["Only One"]'}}])
            self.assertTrue(action_runner._native_parameter_bounds_error({"id": app_id, "steps": [{"action": action_id, "arguments": {**base, fname: ["Only One"]}}]}))
            action_catalog.validate_steps(ios_defs[app_id], [{"action": action_id, "inputs": {**base, fname: '["Peer A", "Peer B"]'}}])

        # 9. Optional conversation=None stays required=False on iOS (required stays True when no default)
        for app_id, adef in ios_defs.items():
            for act in adef["actions"]:
                for fld in act["fields"]:
                    if fld["name"] == "conversation" and fld.get("default") == "None":
                        self.assertFalse(fld["required"], f"{app_id}.{act['id']}.conversation")
        self.assertTrue(_fld("ios_messages", "forward_message", "conversation")["required"])
        self.assertTrue(_fld("ios_whatsapp", "forward_message", "conversation")["required"])

        # 10. DEFAULT_LIST resolved to Reminders in ios_reminders (5 actions)
        for action_id in ("add_reminder", "get_reminders", "get_reminder_details", "complete_reminder", "delete_reminder"):
            fld = _fld("ios_reminders", action_id, "list_name")
            self.assertEqual(fld["presentation"]["default_display"], "Reminders")
            summary = action_catalog.build_node_instruction_summary(ios_defs["ios_reminders"], _act("ios_reminders", action_id), {})
            self.assertNotIn("DEFAULT_LIST", summary["detailed_instruction"])
        self.assertIn("Reminders", action_catalog.build_node_instruction_summary(ios_defs["ios_reminders"], _act("ios_reminders", "get_reminders"), {})["detailed_instruction"])

        # 11. Optional[...] return types unwrapped cleanly
        for app_id, action_id, exp_type in (
            ("ios_messages", "get_service", "string"),
            ("ios_messages", "is_message_marked_delivered", "boolean"),
            ("ios_messages", "is_message_marked_not_delivered", "boolean"),
            ("ios_messages", "is_message_marked_read", "boolean"),
            ("ios_settings", "get_auto_lock", "integer"),
        ):
            out = _act(app_id, action_id)["output"]
            self.assertEqual(out["type"], exp_type, f"{app_id}.{action_id}")
            self.assertTrue(out["nullable"], f"{app_id}.{action_id}")

        # 12. is_message_marked_not_delivered classified as verification_predicate
        self.assertIn("is_message_marked_not_delivered", action_catalog.VERIFICATION_PREDICATES)
        self.assertEqual(_act("ios_messages", "is_message_marked_not_delivered")["kind"], "verification_predicate")

        # 13. directory_name not file-like on ios_whatsapp, preserved elsewhere
        self.assertFalse(action_catalog.is_file_like_field("directory_name", "ios_whatsapp"))
        self.assertTrue(action_catalog.is_file_like_field("directory_name", "whatsapp"))
        self.assertTrue(action_catalog.is_file_like_field("directory_name"))

        # 14. CURATED_PARAM_DEFAULT_DISPLAY labels for iOS choice defaults
        self.assertEqual(_fld("ios_apple_maps", "get_directions", "transport_type")["presentation"]["default_display"], "Driving")
        self.assertEqual(_fld("ios_apple_maps", "start_navigation", "transport_type")["presentation"]["default_display"], "Driving")
        self.assertEqual(_fld("ios_messages", "send_live_location", "duration")["presentation"]["default_display"], "1 hour")
        self.assertEqual(presentation_catalog.CURATED_PARAM_DEFAULT_DISPLAY[("ios_apple_maps", "get_directions", "transport_type")], "Driving")
        self.assertEqual(presentation_catalog.CURATED_PARAM_DEFAULT_DISPLAY[("ios_messages", "send_live_location", "duration")], "1 hour")

        # 15. Union params ergonomics + bounds
        for good_mi in ("1", "[1, 2]"):
            action_catalog.validate_steps(ios_defs["ios_telegram"], [{"action": "send_media_from_gallery", "inputs": {"media_index": good_mi}}])
        for bad_mi in ("0", "-1", "[]", "[1, 0]", "true"):
            with self.assertRaises(ValueError):
                action_catalog.validate_steps(ios_defs["ios_telegram"], [{"action": "send_media_from_gallery", "inputs": {"media_index": bad_mi}}])
        for bad_rt_mi in (0, -1, [], [1, 0], True):
            self.assertTrue(action_runner._native_parameter_bounds_error({"id": "ios_telegram", "steps": [{"action": "send_media_from_gallery", "arguments": {"media_index": bad_rt_mi}}]}))
        for good_mem in ("Synthetic Peer A", '["Synthetic Peer A", "Synthetic Peer B"]'):
            action_catalog.validate_steps(ios_defs["ios_whatsapp"], [{"action": "create_group", "inputs": {"conversation": "Synth Group", "members": good_mem}}])
        with self.assertRaises(ValueError):
            action_catalog.validate_steps(ios_defs["ios_whatsapp"], [{"action": "create_group", "inputs": {"conversation": "Synth Group", "members": "[]"}}])

        # 16. ios_whatsapp.set_about.duration curated choices
        dur_fld = _fld("ios_whatsapp", "set_about", "duration")
        self.assertEqual([c["value"] for c in dur_fld["choices"]], ["1 hour", "8 hours", "1 day", "2 days", "1 week"])
        action_catalog.validate_steps(ios_defs["ios_whatsapp"], [{"action": "set_about", "inputs": {"about_text": "Synthetic"}}])
        action_catalog.validate_steps(ios_defs["ios_whatsapp"], [{"action": "set_about", "inputs": {"about_text": "Synthetic", "duration": "1 week"}}])
        with self.assertRaises(ValueError):
            action_catalog.validate_steps(ios_defs["ios_whatsapp"], [{"action": "set_about", "inputs": {"about_text": "Synthetic", "duration": "99 years"}}])
        self.assertTrue(action_runner._native_parameter_bounds_error({"id": "ios_whatsapp", "steps": [{"action": "set_about", "arguments": {"about_text": "Synthetic", "duration": "99 years"}}]}))

        # 17. Output labels clean (no ', e' or 64-char mid-word cut)
        for app_id, adef in ios_defs.items():
            for act in adef["actions"]:
                lbl = str((act.get("output") or {}).get("label") or "")
                self.assertFalse(lbl.endswith(", e"), f"{app_id}.{act['id']}: {lbl!r}")
                self.assertFalse(len(lbl) == 64 and not lbl.endswith((".", "s", "t")), f"{app_id}.{act['id']}: {lbl!r}")


if __name__ == "__main__":
    unittest.main()
