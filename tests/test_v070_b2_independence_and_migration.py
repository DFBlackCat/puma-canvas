"""Workstream 2 tests: bundled capability register, root resolution, and staging DB migrations."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog  # noqa: E402
import blueprints  # noqa: E402
import migrations  # noqa: E402
import native_catalogue  # noqa: E402
import workbench as wb  # noqa: E402

BUNDLED_REGISTER = REPO_ROOT / "docs" / "puma_app_capabilities.json"
PINNED_PUMA_REVISION = "2692ddc896c624d12ea8f8c877948992375cb877"
PINNED_PUMA_TREE = "8336f526e5e216a666745e0f697bad457e2009ef"
STAGING_ROOT = Path(r"C:\Dev\Canvas-v1-Candidate-Staging")
STAGING_INSTALL = STAGING_ROOT / "Installed-Beta062-Cycle9e"
PUMA_RESEARCH_ROOT = Path(r"C:\Dev\puma-research")
STAGING_PROFILES = (
    ("Live-Test-Profile-Beta05", 11),
    ("Live-Test-Profile-Beta062-Cycle8", 13),
)
DEV_PATH_RE = re.compile(r"(?i)C:\\Users\\|C:\\Dev\\|/home/|/Users/")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _snapshot_db(db_path: Path) -> tuple[int, int, dict[str, set[str]]]:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        schema_version = (
            int(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0)
            if "schema_migrations" in tables
            else 0
        )
        ids: dict[str, set[str]] = {}
        for table in ("devices", "runs", "templates", "blueprints", "scenario_runs", "jobs", "journal_entries"):
            if table in tables:
                ids[table] = {str(r[0]) for r in conn.execute(f'SELECT id FROM "{table}"').fetchall()}
        return user_version, schema_version, ids
    finally:
        conn.close()


class TestBundledCapabilityRegisterAndResolution(unittest.TestCase):
    def tearDown(self) -> None:
        action_catalog.clear_cache()

    def test_bundled_register_valid_pinned_and_free_of_developer_paths(self) -> None:
        self.assertTrue(BUNDLED_REGISTER.is_file(), f"Missing bundled register: {BUNDLED_REGISTER}")
        raw_text = BUNDLED_REGISTER.read_text(encoding="utf-8-sig")
        self.assertIsNone(DEV_PATH_RE.search(raw_text), "Bundled capability register contains a developer path.")
        self.assertIsNone(
            re.search(r"\b(?:FSR|ISO|accreditation|accredited)\b", raw_text, re.IGNORECASE),
            "Bundled capability register contains restricted terminology.",
        )

        data = json.loads(raw_text)
        native = data.get("native_distribution") or {}
        self.assertEqual(native.get("version"), "7.1.0")
        self.assertEqual(native.get("revision"), PINNED_PUMA_REVISION)
        self.assertEqual(native.get("tree"), PINNED_PUMA_TREE)
        self.assertEqual(len(data.get("applications") or []), 13)
        self.assertEqual(len(data.get("ios_applications") or []), 10)
        executable = [
            row["id"]
            for row in data["applications"]
            if (row.get("native_capability") or {}).get("executable_on_host")
        ]
        self.assertEqual(len(executable), 12)
        self.assertNotIn("discord", {row["id"] for row in data["applications"]})
        self.assertNotIn("files_by_google", {row["id"] for row in data["applications"]})

        if (STAGING_INSTALL / "puma").is_dir():
            expected = native_catalogue.build_register(STAGING_INSTALL)
            self.assertEqual(data, expected)

    def test_resolution_priority_order_and_safe_fallback_without_puma_repo(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-w2-res-") as tmp:
            root = Path(tmp)
            env_dir = root / "env_root"
            sibling_dir = root / "sibling_root"
            project_dir = sibling_dir / "canvas"
            empty_dir = root / "empty_root"
            for d in (env_dir, project_dir, empty_dir):
                d.mkdir(parents=True, exist_ok=True)

            env_reg = env_dir / "docs" / "puma_app_capabilities.json"
            sibling_reg = sibling_dir / "docs" / "puma_app_capabilities.json"
            bundled_reg = project_dir / "docs" / "puma_app_capabilities.json"
            for path, label in ((env_reg, "env"), (sibling_reg, "sibling"), (bundled_reg, "bundled")):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({"applications": [], "source": label}), encoding="utf-8")

            with mock.patch.object(wb, "PROJECT", project_dir), mock.patch.object(action_catalog, "_PROJECT_ROOT", project_dir):
                # (a) Explicit PUMA_RESEARCH_ROOT wins when it contains the register.
                with mock.patch.dict(os.environ, {"PUMA_RESEARCH_ROOT": str(env_dir)}, clear=False):
                    self.assertEqual(wb._resolve_research_root(), env_dir.resolve())
                    self.assertEqual(action_catalog.resolve_capability_register(), env_reg)

                # (b) Sibling PROJECT.parent wins when env var is unset or empty dir.
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("PUMA_RESEARCH_ROOT", None)
                    self.assertEqual(wb._resolve_research_root(), sibling_dir.resolve())
                    self.assertEqual(action_catalog.resolve_capability_register(), sibling_reg)
                with mock.patch.dict(os.environ, {"PUMA_RESEARCH_ROOT": str(empty_dir)}, clear=False):
                    self.assertEqual(wb._resolve_research_root(), sibling_dir.resolve())
                    self.assertEqual(action_catalog.resolve_capability_register(empty_dir), sibling_reg)

                # (c) Repo-bundled PROJECT/docs wins when neither env nor sibling has the register.
                sibling_reg.unlink()
                with mock.patch.dict(os.environ, {"PUMA_RESEARCH_ROOT": str(empty_dir)}, clear=False):
                    self.assertEqual(wb._resolve_research_root(), project_dir.resolve())
                    self.assertEqual(action_catalog.resolve_capability_register(empty_dir), bundled_reg)

            # Against the real checkout with empty/unset PUMA_RESEARCH_ROOT, bundled register resolves cleanly.
            with mock.patch.dict(os.environ, {"PUMA_RESEARCH_ROOT": str(empty_dir)}, clear=False):
                self.assertEqual(action_catalog.resolve_capability_register(empty_dir), BUNDLED_REGISTER)
                self.assertEqual(action_catalog.native_distribution(empty_dir).get("revision"), PINNED_PUMA_REVISION)
                self.assertEqual(action_catalog.definitions(empty_dir), {})
                self.assertEqual(len(action_catalog.full_registry(empty_dir)), 13)

            # Explicit native register with missing puma/ repo must still fail closed.
            explicit_bad = root / "explicit_native"
            explicit_reg = explicit_bad / "docs" / "puma_app_capabilities.json"
            explicit_reg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(BUNDLED_REGISTER, explicit_reg)
            with self.assertRaisesRegex(ValueError, "approved pin"):
                action_catalog.definitions(explicit_bad)

    def test_sibling_install_layout_loads_pinned_apps_and_blueprints_without_env(self) -> None:
        if not (STAGING_INSTALL / "puma" / ".git").exists():
            self.skipTest("Pinned staging PUMA checkout not present.")
        fake_canvas_project = STAGING_INSTALL / "canvas"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PUMA_RESEARCH_ROOT", None)
            with (
                mock.patch.object(wb, "PROJECT", fake_canvas_project),
                mock.patch.object(action_catalog, "_PROJECT_ROOT", fake_canvas_project),
            ):
                resolved = wb._resolve_research_root()
                self.assertEqual(resolved, STAGING_INSTALL.resolve())
                with mock.patch.object(wb, "RESEARCH", resolved):
                    defs = action_catalog.definitions(wb.RESEARCH)
                    self.assertIn("google_chrome", defs)
                    self.assertIn("google_maps", defs)
                    self.assertIn("open_camera", defs)
                    self.assertIn("snapchat", defs)
                    self.assertIn("whatsapp", defs)
                    self.assertIn("settings", defs)
                    self.assertNotIn("discord", defs)
                    self.assertNotIn("files_by_google", defs)
                    spec_ids = {s["id"] for s in blueprints._builtin_blueprint_specs()}
                    self.assertIn("bp-builtin-browser-activity", spec_ids)
                    self.assertIn("bp-builtin-two-phone-multi-app-workflow", spec_ids)
                    # Pinned NFI PUMA 7.1.0 lacks discord and files_by_google, so Operation Wear is gated out.
                    self.assertNotIn("bp-demo-operation-wear", spec_ids)

    def test_research_root_loads_operation_wear_demo_blueprint(self) -> None:
        if not (PUMA_RESEARCH_ROOT / "docs" / "puma_app_capabilities.json").is_file() or not (PUMA_RESEARCH_ROOT / "puma" / ".git").exists():
            self.skipTest("Research checkout with custom discord/files_by_google branches not present.")
        with mock.patch.dict(os.environ, {"PUMA_RESEARCH_ROOT": str(PUMA_RESEARCH_ROOT)}, clear=False):
            resolved = wb._resolve_research_root()
            self.assertEqual(resolved, PUMA_RESEARCH_ROOT.resolve())
            with mock.patch.object(wb, "RESEARCH", resolved):
                defs = action_catalog.definitions(wb.RESEARCH)
                self.assertIn("discord", defs)
                self.assertIn("files_by_google", defs)
                specs = {s["id"]: s for s in blueprints._builtin_blueprint_specs()}
                self.assertIn("bp-demo-operation-wear", specs)
                self.assertEqual(specs["bp-demo-operation-wear"]["name"], "Operation Wear demo (Alice & Bob)")

    def test_ps1_scripts_have_no_developer_paths(self) -> None:
        for name in (
            "New-PUMA-Canvas-NativeArchive.ps1",
            "Install-PUMA-Canvas-Native.ps1",
            "Review-PUMA-Canvas-Install.ps1",
            "Start-PUMA-Canvas.ps1",
        ):
            text = (REPO_ROOT / name).read_text(encoding="utf-8")
            self.assertIsNone(DEV_PATH_RE.search(text), f"{name} contains a developer path.")

    def test_archive_script_lists_bundled_register(self) -> None:
        cmd = [
            "git",
            "-C",
            str(REPO_ROOT),
            "-c",
            "core.quotepath=false",
            "ls-files",
            "--cached",
            "--others",
            "--exclude-standard",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=True)
        files = {line.strip().replace("\\", "/") for line in res.stdout.splitlines() if line.strip()}
        self.assertIn("docs/puma_app_capabilities.json", files)


class TestStagingProfileDisposableMigrations(unittest.TestCase):
    def test_migrate_disposable_copies_and_preserve_originals(self) -> None:
        for profile_name, expected_initial_version in STAGING_PROFILES:
            src_dir = STAGING_ROOT / profile_name
            src_db = src_dir / "workbench.sqlite3"
            if not src_db.is_file():
                self.skipTest(f"Staging profile not present: {src_db}")

            with self.subTest(profile=profile_name):
                before_hash = _sha256_file(src_db)
                pre_uv, pre_sv, pre_ids = _snapshot_db(src_db)
                self.assertEqual(pre_uv, expected_initial_version)
                self.assertEqual(pre_sv, expected_initial_version)

                with tempfile.TemporaryDirectory(prefix=f"puma-w2-mig-{profile_name}-") as tmp:
                    tmp_dir = Path(tmp)
                    tmp_db = tmp_dir / "workbench.sqlite3"
                    shutil.copy2(src_db, tmp_db)
                    for suffix in ("-wal", "-shm"):
                        sidecar = src_dir / f"workbench.sqlite3{suffix}"
                        if sidecar.is_file():
                            shutil.copy2(sidecar, tmp_dir / sidecar.name)

                    orig_data = wb.DATA
                    try:
                        wb.DATA = tmp_dir
                        wb.setup()
                    finally:
                        wb.DATA = orig_data

                    post_uv, post_sv, post_ids = _snapshot_db(tmp_db)
                    self.assertEqual(post_uv, migrations.SCHEMA_VERSION)
                    self.assertEqual(post_sv, migrations.SCHEMA_VERSION)
                    self.assertEqual(post_sv, 13)
                    for table, old_ids in pre_ids.items():
                        self.assertTrue(
                            old_ids.issubset(post_ids.get(table, set())),
                            f"{profile_name}: missing historical IDs in {table}: {sorted(old_ids - post_ids.get(table, set()))}",
                        )

                after_hash = _sha256_file(src_db)
                self.assertEqual(after_hash, before_hash, f"Original staging DB changed: {src_db}")


class TestStandaloneNativeStartupGuard(unittest.TestCase):
    def test_bundled_register_starts_without_puma_git_unless_native_only(self) -> None:
        import argparse
        import server

        self.assertFalse((REPO_ROOT / "puma" / ".git").exists())
        parser = argparse.ArgumentParser(prog="server.py")
        with tempfile.TemporaryDirectory(prefix="puma-w2-startup-") as tmp:
            orig_research = wb.RESEARCH
            try:
                wb.RESEARCH = REPO_ROOT
                args = argparse.Namespace(native_only=False, data_dir=Path(tmp), preview=False)
                self.assertFalse(server._prepare_native_startup(parser, args))
                strict_args = argparse.Namespace(native_only=True, data_dir=Path(tmp), preview=False)
                with self.assertRaises(SystemExit) as ctx:
                    server._prepare_native_startup(parser, strict_args)
                self.assertEqual(ctx.exception.code, 2)
            finally:
                wb.RESEARCH = orig_research

    def test_operation_wear_native_seeds_with_manual_checkpoint(self) -> None:
        if not (STAGING_INSTALL / "puma").is_dir():
            self.skipTest(f"Staging install not present: {STAGING_INSTALL}")
        with tempfile.TemporaryDirectory(prefix="puma-w2-seed-") as tmp:
            orig_research, orig_data = wb.RESEARCH, wb.DATA
            try:
                wb.RESEARCH = STAGING_INSTALL
                wb.DATA = Path(tmp)
                action_catalog.clear_cache()
                blueprints._BUILTIN_SEEDED_CACHE.clear()
                wb.setup()
                lib = blueprints.list_books_and_blueprints()
                ids = {row["id"] for row in lib["blueprints"]}
                self.assertIn("bp-demo-operation-wear-native", ids)
            finally:
                wb.RESEARCH, wb.DATA = orig_research, orig_data
                action_catalog.clear_cache()
                blueprints._BUILTIN_SEEDED_CACHE.clear()


if __name__ == "__main__":
    unittest.main()
