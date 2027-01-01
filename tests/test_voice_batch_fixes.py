"""Regression tests for Cycle 6 Voice batch fixes (alignment, preview.html, catalog split, Journal phone exports)."""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock
import zipfile

from openpyxl import load_workbook

_TMP_ROOT = tempfile.mkdtemp(prefix="puma_voice_batch_test_")
os.environ.setdefault("PUMA_WORKBENCH_DATA", _TMP_ROOT)

import action_catalog
import export
import journal_store
from puma_canvas import farm_service
from puma_canvas import synthetic_studio
import workbench as wb

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestChromeAndSwitcherAlignment(unittest.TestCase):
    def test_switcher_and_suite_menu_order(self) -> None:
        html_text = (REPO_ROOT / "ui" / "canvas.html").read_text(encoding="utf-8")
        expected = ["home", "farm", "library", "build", "journal"]
        suite_modes = re.findall(r'data-suite-mode="([^"]+)"', html_text)
        workspace_modes = re.findall(r'data-workspace-mode="([^"]+)"', html_text)
        self.assertEqual(suite_modes, expected)
        self.assertEqual(workspace_modes, expected)

    def test_css_balance_switcher_and_popovers(self) -> None:
        concept = (REPO_ROOT / "ui" / "concept-shell.css").read_text(encoding="utf-8")
        home = (REPO_ROOT / "ui" / "home" / "home.css").read_text(encoding="utf-8")
        for label, css in (("concept-shell.css", concept), ("home.css", home)):
            stripped = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
            self.assertEqual(stripped.count("{"), stripped.count("}"), f"Unbalanced braces in {label}")
        self.assertNotIn(".ic-masthead", home)
        self.assertNotIn("#workspace-switcher-bar", home)
        self.assertIn("#workspace-switcher-bar", concept)
        self.assertIn('[data-theme="dark"] #workspace-switcher-bar', concept)
        self.assertIn("#device-pill.is-disconnected", concept)
        self.assertIn(".ic-phone-status-dot.is-connected", concept)
        self.assertIn(".ic-workbench-header #load-popover,.ic-workbench-header #plan-export-popover { left:0; right:auto; }", concept)

    def test_journal_ui_phone_caption_and_multi_phone_guards(self) -> None:
        js = (REPO_ROOT / "ui" / "modules" / "journal-workspace.js").read_text(encoding="utf-8")
        self.assertIn(
            "Selected phones always include phone details, OS, primary account, installed apps, state records, and audit logs.",
            js,
        )
        self.assertIn("else delete payload.device_id;", js)
        self.assertIn("jState.farmDevicesLoaded = false;", js)
        self.assertIn('if (expDevIds.length === 1) qs.set("device_id", expDevIds[0]);', js)
        self.assertIn('else if (expDevIds.length > 1) qs.set("device_ids", expDevIds.join(","));', js)


class TestSyntheticStudioStaticPreview(unittest.TestCase):
    def test_preview_html_static_content_and_no_executable_inline_script(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma_synth_preview_") as td:
            res = synthetic_studio.generate_studio_bundle(
                synthetic_studio.default_studio_config(seed=42),
                td,
            )
            preview_path = Path(td) / "preview.html"
            if not preview_path.exists():
                preview_path = Path(res["output_dir"]) / "preview.html"
            html_text = preview_path.read_text(encoding="utf-8")

        # Only the non-executable application/json data block is permitted.
        script_tags = re.findall(r"<script\b[^>]*>", html_text, flags=re.I)
        self.assertEqual(script_tags, ['<script id="studio-data" type="application/json">'])

        self.assertIn("id=\"personas\"", html_text)
        self.assertIn("id=\"threads\"", html_text)
        self.assertIn("id=\"media\"", html_text)
        self.assertIn("id=\"docs\"", html_text)
        self.assertIn("id=\"actions\"", html_text)
        self.assertIn("data:image/png;base64,", html_text)
        self.assertIn("AVI fixture", html_text)
        self.assertIn("messages)", html_text)

        # Ensure dynamic HTML-special payloads are escaped cleanly.
        evil_cfg = {
            "seed": 7,
            "conversation_theme": '<script>alert("t")</script>',
            "case_brief_url": 'http://127.0.0.1/"onclick=alert(1)',
            "participants": [
                {
                    "persona_id": 'p<1>',
                    "display_name": 'Alice <b>"X"</b>',
                    "handle": "@a<script>",
                    "role_label": "role&1",
                    "phone_number": "+44<1>",
                    "email": "a@example.org",
                }
            ],
            "relationships": [],
        }
        evil_bytes = synthetic_studio._render_local_preview_html(
            cfg=evil_cfg,
            conversations_bundle={
                "threads": [
                    {
                        "thread_id": "t<1>",
                        "topic": '<img src=x onerror=alert(1)>',
                        "messages": [
                            {
                                "timestamp_utc": "2026-01-01T00:00:00Z",
                                "sender_id": "p<1>",
                                "recipient_id": "p<2>",
                                "body": '<svg onload=alert(1)>"msg"</svg>',
                            }
                        ],
                    }
                ]
            },
            images=[],
            notes=[{"metadata": {"relative_path": "note<1>.txt", "sha256": "0" * 64}, "bytes": b"<b>note</b>"}],
            documents=[],
            videos=[],
            canvas_scenario={"nodes": [{"id": "n1", "label": "<lbl>", "app_id": "app", "action_id": "act", "inputs": {"k": "<v>"}}]},
            content_digest_sha256="abc<def>",
        )
        evil_html = evil_bytes.decode("utf-8")
        self.assertNotIn("<script>alert", evil_html)
        self.assertNotIn("<img src=x onerror", evil_html)
        self.assertNotIn("<svg onload=alert", evil_html)
        self.assertIn("&lt;svg onload=alert(1)&gt;&quot;msg&quot;&lt;/svg&gt;", evil_html)
        self.assertIn("&lt;b&gt;note&lt;/b&gt;", evil_html)


class TestActionCatalogMixedSplit(unittest.TestCase):
    def test_extended_native_custom_split_and_clean_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma_catalog_split_test_") as td:
            mixed_root = Path(td) / "mixed"
            mixed_docs = mixed_root / "docs"
            mixed_docs.mkdir(parents=True, exist_ok=True)
            (mixed_root / "puma" / ".git").mkdir(parents=True, exist_ok=True)

            register_payload = {
                "applications": [
                    {
                        "id": "sample_browser",
                        "name": "Sample Browser",
                        "android_package": "com.example.browser",
                        "upstream_support": {
                            "ref": "upstream_ref",
                            "entrypoints": {
                                "BrowserActions": {
                                    "supported_version": "1.0",
                                    "actions": [
                                        {"name": "open_page", "file": "puma/apps/android/browser.py"},
                                    ],
                                }
                            },
                        },
                        "local_implementation": {
                            "ref": "local_ref",
                            "entrypoints": {
                                "BrowserActions": {
                                    "supported_version": "1.0",
                                    "actions": [
                                        {"name": "open_page", "file": "puma/apps/android/browser.py"},
                                        {"name": "extra_action", "file": "puma/apps/android/browser.py"},
                                    ],
                                }
                            },
                        },
                    },
                    {
                        "id": "sample_local_only",
                        "name": "Sample Local App",
                        "android_package": "com.example.local",
                        "local_implementation": {
                            "ref": "local_ref",
                            "entrypoints": {
                                "LocalActions": {
                                    "supported_version": "1.0",
                                    "actions": [
                                        {"name": "do_local", "file": "puma/apps/android/local.py"},
                                    ],
                                }
                            },
                        },
                    },
                ]
            }
            (mixed_docs / "puma_app_capabilities.json").write_text(
                json.dumps(register_payload),
                encoding="utf-8",
            )

            def fake_extract(repo, commit, rel_file, class_name, raw_actions, files, **_kwargs):
                acts = [{"id": a["name"], "name": a["name"], "fields": []} for a in raw_actions]
                return ("puma.apps.android.fake", acts, [], False)

            with (
                mock.patch.object(action_catalog, "_git", return_value="a" * 40),
                mock.patch.object(action_catalog, "_extract_class_actions", side_effect=fake_extract),
                mock.patch.object(action_catalog, "_local_ios_definitions", return_value=({}, [])),
            ):
                apps = action_catalog.definitions(mixed_root)

            mixed = apps["sample_browser"]
            self.assertEqual(mixed["integration_class"], "Native")
            by_id = {a["id"]: a["integration_class"] for a in mixed["actions"]}
            self.assertEqual(by_id, {"open_page": "Native", "extra_action": "Custom"})

            local_only = apps["sample_local_only"]
            self.assertEqual(local_only["integration_class"], "Custom")
            self.assertEqual([a["integration_class"] for a in local_only["actions"]], ["Custom"])

            # Clean/native distribution register in a separate directory keeps everything Native (zero Custom).
            native_root = Path(td) / "native"
            native_docs = native_root / "docs"
            native_docs.mkdir(parents=True, exist_ok=True)
            (native_root / "puma" / ".git").mkdir(parents=True, exist_ok=True)
            native_payload = {
                "native_distribution": {"revision": "upstream_ref"},
                "applications": [
                    {
                        "id": "sample_browser",
                        "name": "Sample Browser",
                        "android_package": "com.example.browser",
                        "native_capability": {"executable_on_host": True},
                        "upstream_support": register_payload["applications"][0]["upstream_support"],
                    }
                ],
            }
            (native_docs / "puma_app_capabilities.json").write_text(
                json.dumps(native_payload),
                encoding="utf-8",
            )
            with (
                mock.patch.object(action_catalog, "_git", return_value="upstream_ref"),
                mock.patch.object(action_catalog, "_repo_head", return_value="upstream_ref"),
                mock.patch.object(action_catalog, "_extract_class_actions", side_effect=fake_extract),
                mock.patch.object(action_catalog, "_local_ios_definitions", return_value=({}, [])),
            ):
                native_apps = action_catalog.definitions(native_root)
            self.assertEqual(native_apps["sample_browser"]["integration_class"], "Native")
            self.assertFalse(any(a.get("integration_class") == "Custom" for a in native_apps["sample_browser"]["actions"]))

        # Clean repo root without puma checkout returns empty cleanly (never marks Custom).
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PUMA_RESEARCH_ROOT", None)
            clean = action_catalog.definitions(REPO_ROOT)
        self.assertEqual(clean, {})


class TestJournalExportPhoneProfilesAndFiltering(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmpdir = tempfile.TemporaryDirectory(prefix="puma_voice_journal_test_")
        cls._orig_data = wb.DATA
        wb.DATA = Path(cls._tmpdir.name).resolve()
        wb.setup()
        with wb.transaction() as db:
            farm_service.ensure_schema(db)
            journal_store.ensure_schema(db)

        cls.dev_a = farm_service.register_device({
            "id": "farm-voice-a",
            "friendly_name": "Phone Alpha",
            "serial": "192.168.55.10:5555",
            "manufacturer": "Google",
            "model": "Pixel 8",
            "android_version": "15",
            "build_fingerprint": "AP4A.250105.002",
            "environment_kind": "physical",
            "timezone": "Europe/London",
            "locale": "en-GB",
            "packages": [
                {"package": "com.android.chrome", "name": "Chrome", "app_version": "131.0"},
            ],
            "details": {
                "canvas_device_id": "canvas-dev-a",
                "profile": {
                    "make": "Google",
                    "os_version": "15",
                    "os_build": "AP4A.250105.002",
                    "hardware_serial": "HW-ALPHA-001",
                    "primary_account_type": "google",
                    "primary_account_email": "alpha@example.org",
                    "primary_account_display_name": "Alpha Tester",
                    "phone_number": "+44 7700 900111",
                    "imei": "350000000000111",
                    "password": "PROFILE_SECRET_PASSWORD_999",
                },
            },
        })
        cls.dev_b = farm_service.register_device({
            "id": "farm-voice-b",
            "friendly_name": "=Phone Beta",
            "serial": "SER-BETA-002",
            "manufacturer": "Samsung",
            "model": "Galaxy S24",
            "android_version": "14",
            "environment_kind": "physical",
            "details": {
                "profile": {
                    "hardware_serial": "HW-BETA-002",
                    "primary_account_type": "google",
                    "primary_account_email": "beta@example.org",
                }
            },
        })
        farm_service.upsert_account_alias("farm-voice-a", {
            "app_id": "whatsapp",
            "account_alias": "alpha_wa",
            "username": "@alpha",
            "display_name": "Alpha WA",
            "status": "ready",
        })
        farm_service.capture_snapshot("farm-voice-a", reason="baseline")
        farm_service.record_device_event(
            "farm-voice-a",
            "profile_updated",
            summary="Updated profile password=SUMMARY_SECRET_111",
            details={
                "changes": [
                    {"field": "API Token", "old": "OLD_API_TOK_222", "new": "NEW_API_TOK_333"},
                    {"field": "pin", "old": "1234", "new": "5678"},
                    {"label": "Friendly Name", "old": "Old Alpha", "new": "Phone Alpha"},
                ]
            },
            actor="auditor",
        )
        farm_service.record_device_event(
            "farm-voice-a",
            "dict_change_test",
            summary="",
            details={"changes": {"password": "DICT_SECRET_PW_444", "API Token": {"old": "NESTED_OLD_555", "new": "NESTED_NEW_666"}, "notes": "Safe note"}},
            actor="auditor",
        )
        farm_service.record_environment_transition("farm-voice-a", "snapshot_restore", snapshot_name="clean_base")

        cls.e_a = journal_store.record_automated_action(
            scenario_run_id="srun-voice-test",
            node_id="n-alpha",
            device_id="canvas-dev-a",
            device_label="Phone Alpha",
            session_id="sess-voice-1",
            session_name="Voice Session",
            app_id="google_chrome",
            app_name="Google Chrome",
            action_id="visit_url",
            intended_activity="Alpha browser check",
            started_at="2026-06-01T10:00:00+00:00",
            finished_at="2026-06-01T10:00:05+00:00",
            state="returned",
            execution_outcome="returned",
        )
        cls.e_b = journal_store.record_automated_action(
            scenario_run_id="srun-voice-test",
            node_id="n-beta",
            device_id="SER-BETA-002",
            device_label="Phone Beta",
            session_id="sess-voice-1",
            session_name="Voice Session",
            app_id="google_chrome",
            app_name="Google Chrome",
            action_id="visit_url",
            intended_activity="Beta browser check",
            started_at="2026-06-01T11:00:00+00:00",
            finished_at="2026-06-01T11:00:05+00:00",
            state="returned",
            execution_outcome="returned",
        )
        with wb.transaction() as db:
            # Insert a snapshot with JSON profile:null to verify dossier HTML safety.
            db.execute(
                """INSERT INTO farm_env_snapshots (id, device_id, reason, captured_at, sha256, snapshot_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    "fsnap-nullprof",
                    "farm-voice-a",
                    "edge_case",
                    "2026-06-01T12:00:00+00:00",
                    "0" * 64,
                    json.dumps({"android_version": "15", "profile": None, "reason": "null-profile-check"}),
                ),
            )

    @classmethod
    def tearDownClass(cls) -> None:
        wb.DATA = cls._orig_data
        cls._tmpdir.cleanup()

    def _assert_no_secrets(self, text: str) -> None:
        for secret in (
            "PROFILE_SECRET_PASSWORD_999",
            "SUMMARY_SECRET_111",
            "OLD_API_TOK_222",
            "NEW_API_TOK_333",
            "1234",
            "5678",
            "DICT_SECRET_PW_444",
            "NESTED_OLD_555",
            "NESTED_NEW_666",
        ):
            self.assertNotIn(secret, text, f"Secret leaked: {secret}")

    def test_device_ids_filter_across_non_phone_scopes(self) -> None:
        for scope, extra in (
            ("filtered", {}),
            ("run", {"scenario_run_id": "srun-voice-test"}),
            ("all_phones", {}),
            ("date_range", {"from_iso": "2026-01-01T00:00", "to_iso": "2027-01-01T00:00"}),
            ("session", {"session_id": "sess-voice-1"}),
        ):
            _, _, raw = export.export_journal_bundle(
                scope=scope,
                formats=["manifest"],
                device_ids=["canvas-dev-a"],
                **extra,
            )
            manifest = json.loads(raw.decode("utf-8"))
            self.assertEqual([e["id"] for e in manifest["entries"]], [self.e_a["id"]], f"scope={scope}")
            self.assertEqual(len(manifest["phone_profiles"]), 1, f"scope={scope}")
            self.assertEqual(manifest["phone_profiles"][0]["farm_device_id"], "farm-voice-a", f"scope={scope}")

        # Single device_id (not device_ids) on non-phone scope must also filter.
        _, _, raw_single = export.export_journal_bundle(
            scope="run",
            formats=["manifest"],
            scenario_run_id="srun-voice-test",
            device_id="SER-BETA-002",
        )
        man_single = json.loads(raw_single.decode("utf-8"))
        self.assertEqual([e["id"] for e in man_single["entries"]], [self.e_b["id"]])

    def test_manifest_xlsx_dossier_and_package_zip_checksums_and_scrubbing(self) -> None:
        _, _, raw_zip = export.export_journal_bundle(
            scope="phone",
            formats=["manifest", "xlsx", "html_dossier", "package"],
            device_ids=["canvas-dev-a", "SER-BETA-002"],
        )
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            names = set(zf.namelist())
            for req in ("manifest.json", "journal.xlsx", "gtd-dossier.html", "phone-profiles.json", "SHA256SUMS.txt"):
                self.assertIn(req, names)

            # Verify SHA256SUMS.txt matches every checksummed member, including phone-profiles.json.
            sums_text = zf.read("SHA256SUMS.txt").decode("utf-8")
            sums_map = {}
            for line in sums_text.splitlines():
                if not line.strip():
                    continue
                digest, arc_name = line.split("  ", 1)
                sums_map[arc_name] = digest
            self.assertIn("phone-profiles.json", sums_map)
            for arc_name, expected_sha in sums_map.items():
                actual_sha = hashlib.sha256(zf.read(arc_name)).hexdigest().lower()
                self.assertEqual(actual_sha, expected_sha, f"Checksum mismatch for {arc_name}")

            # 1) manifest.json
            man_text = zf.read("manifest.json").decode("utf-8")
            self._assert_no_secrets(man_text)
            manifest = json.loads(man_text)
            self.assertEqual(len(manifest["phone_profiles"]), 2)
            pp_a = next(p for p in manifest["phone_profiles"] if p["farm_device_id"] == "farm-voice-a")
            self.assertEqual(pp_a["os_version"], "15")
            self.assertEqual(pp_a["hardware_serial"], "[REDACTED]")
            self.assertEqual(pp_a["primary_account"]["email"], "[REDACTED]")
            self.assertNotIn("HW-ALPHA-001", man_text)
            self.assertNotIn("alpha@example.org", man_text)
            self.assertEqual(pp_a["installed_apps"][0]["package"], "com.android.chrome")
            self.assertGreaterEqual(len(pp_a["state_records"]), 2)
            self.assertGreaterEqual(len(pp_a["audit_logs"]), 2)
            self.assertGreaterEqual(len(pp_a["environment_transitions"]), 1)

            # 2) phone-profiles.json
            pp_text = zf.read("phone-profiles.json").decode("utf-8")
            self._assert_no_secrets(pp_text)
            pp_json = json.loads(pp_text)
            self.assertEqual(len(pp_json), 2)

            # 3) journal.xlsx (all 9 sheets, <=31 char names, formula neutralised, no secrets)
            wb_x = load_workbook(io.BytesIO(zf.read("journal.xlsx")), data_only=True)
            expected_sheets = [
                "Overview",
                "Journal Activities",
                "Phones & Directions",
                "Amendments",
                "Phone Profiles",
                "Installed Apps",
                "Accounts",
                "State Records",
                "Phone Audit Logs",
            ]
            self.assertEqual(wb_x.sheetnames, expected_sheets)
            for sname in wb_x.sheetnames:
                self.assertLessEqual(len(sname), 31)
            all_cells = []
            for ws in wb_x.worksheets:
                for row in ws.iter_rows(values_only=True):
                    for val in row:
                        if val is not None:
                            all_cells.append(str(val))
            xlsx_joined = "\n".join(all_cells)
            self._assert_no_secrets(xlsx_joined)
            # Formula-like friendly name must be neutralised.
            pp_sheet_vals = [str(v) for row in wb_x["Phone Profiles"].iter_rows(values_only=True) for v in row if v is not None]
            self.assertTrue(any(v == "'=Phone Beta" for v in pp_sheet_vals), f"Got {pp_sheet_vals}")
            # Audit sheet must contain redacted marker, safe diff label, and real farm_service old_value/new_value diff.
            audit_vals = [str(v) for row in wb_x["Phone Audit Logs"].iter_rows(values_only=True) for v in row if v is not None]
            self.assertTrue(any("API Token: '[REDACTED]' -> '[REDACTED]'" in v for v in audit_vals), f"Got {audit_vals}")
            self.assertTrue(any("Friendly Name: 'Old Alpha' -> 'Phone Alpha'" in v for v in audit_vals))
            self.assertTrue(any("Username: '' -> '@alpha'" in v for v in audit_vals), f"Got {audit_vals}")

            # 4) gtd-dossier.html (escaped, no secrets, null-profile snapshot rendered cleanly)
            dossier_html = zf.read("gtd-dossier.html").decode("utf-8")
            self._assert_no_secrets(dossier_html)
            self.assertIn("9. Phone Profiles, Apps, State Records &amp; Audit Logs", dossier_html)
            self.assertIn("fsnap-nullprof", dossier_html)
            self.assertIn("API Token: &#x27;[REDACTED]&#x27; -&gt; &#x27;[REDACTED]&#x27;", dossier_html)


if __name__ == "__main__":
    unittest.main()
