"""Wave 5 tests: deterministic packaging, manifest schema, installer review gate, and profile preservation."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import profile_preservation  # noqa: E402

ARCHIVE_SCRIPT = REPO_ROOT / "New-PUMA-Canvas-NativeArchive.ps1"
INSTALL_SCRIPT = REPO_ROOT / "Install-PUMA-Canvas-Native.ps1"
REVIEW_SCRIPT = REPO_ROOT / "Review-PUMA-Canvas-Install.ps1"
START_NORMAL_SCRIPT = REPO_ROOT / "Start-PUMA-Canvas.ps1"
START_NATIVE_SCRIPT = REPO_ROOT / "Start-PUMA-Canvas-Native.ps1"
VERSION_FILE = REPO_ROOT / "VERSION"

EXPECTED_PUMA_REVISION = "2692ddc896c624d12ea8f8c877948992375cb877"
EXPECTED_PUMA_TREE = "8336f526e5e216a666745e0f697bad457e2009ef"
EXPECTED_MANIFEST_KEYS = [
    "format",
    "stage",
    "version",
    "source_git_commit",
    "archive_sha256",
    "archive_bytes",
    "ui_files",
    "canvas_non_ui_files",
]
REQUIRED_SUMMARY_KEYS = {
    "archive_path",
    "archive_sha256",
    "manifest_path",
    "manifest_sha256",
    "source_git_commit",
    "source_git_tree",
    "ui_file_count",
    "non_ui_file_count",
    "total_files",
}
EXCLUDED_SEGMENTS = {
    ".git",
    ".github",
    "tests",
    "__pycache__",
    "native-data",
    "demo-data",
    "local-data",
    ".venv",
    "venv",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "scratch",
    "tmp",
    "temp",
}


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_ps1(script: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    cmd = [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        *args,
    ]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _extract_runtime_canvas_entries(script: Path) -> set[str]:
    text = script.read_text(encoding="utf-8")
    return set(re.findall(r"'(canvas/[^']+)'", text))


def _create_workbench_db(db_path: Path, *, wal: bool = False) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        if wal:
            conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(
            """
            CREATE TABLE devices (
                id TEXT PRIMARY KEY,
                alias TEXT,
                serial TEXT,
                details TEXT
            );
            CREATE TABLE runs (
                id TEXT PRIMARY KEY,
                name TEXT
            );
            CREATE TABLE canvas_recording_sessions (
                id TEXT PRIMARY KEY
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


class TestWave5PackagingAndPreservation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp_dirs: list[Path] = []

    def tearDown(self) -> None:
        def _clear_readonly(func, path, _exc):
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            func(path)

        for d in reversed(self._tmp_dirs):
            if d.exists():
                shutil.rmtree(d, onexc=_clear_readonly)

    def _make_temp_dir(self, prefix: str) -> Path:
        path = Path(tempfile.mkdtemp(prefix=prefix))
        self._tmp_dirs.append(path)
        return path

    def test_version_and_normal_mode_gates(self) -> None:
        version = VERSION_FILE.read_text(encoding="utf-8").strip()
        self.assertEqual(version, "0.9.0-rc.6")
        self.assertRegex(version, r"^\d+\.\d+\.\d+-(?:beta|rc)\.\d+$")

        install_text = INSTALL_SCRIPT.read_text(encoding="utf-8")
        review_text = REVIEW_SCRIPT.read_text(encoding="utf-8")
        start_normal_text = START_NORMAL_SCRIPT.read_text(encoding="utf-8")
        start_native_text = START_NATIVE_SCRIPT.read_text(encoding="utf-8")

        self.assertIn(EXPECTED_PUMA_REVISION, install_text)
        self.assertIn(EXPECTED_PUMA_TREE, install_text)
        self.assertIn(EXPECTED_PUMA_REVISION, review_text)
        self.assertIn(EXPECTED_PUMA_TREE, review_text)
        self.assertIn("-notmatch '-(?:beta|rc)\\.'", start_normal_text)
        self.assertIn("-notmatch '-(?:beta|rc)\\.'", start_native_text)
        self.assertIn("if ($verifiedStage -eq 'offline_v1' -and $Mode -ne 'Demo')", review_text)

    def test_runtime_allowlists_synchronized_and_existing_entries_present(self) -> None:
        install_entries = _extract_runtime_canvas_entries(INSTALL_SCRIPT)
        review_entries = _extract_runtime_canvas_entries(REVIEW_SCRIPT)
        target = "canvas/puma_canvas/engine/device_file_chain.py"

        self.assertIn(target, install_entries)
        self.assertIn(target, review_entries)
        self.assertEqual(review_entries - install_entries, set())
        self.assertEqual(
            install_entries - review_entries,
            {"canvas/Invoke-PUMA-Canvas-BenchReview.ps1"},
        )

        # Every existing baseline entry must exist right now; tolerate only W4's parallel file.
        missing_non_w4 = sorted(
            entry
            for entry in (install_entries | review_entries)
            if entry != target and not (REPO_ROOT / entry[len("canvas/"):]).is_file()
        )
        self.assertEqual(missing_non_w4, [], f"Missing runtime files: {missing_non_w4}")

    def test_device_file_chain_present_on_disk(self) -> None:
        path = REPO_ROOT / "puma_canvas" / "engine" / "device_file_chain.py"
        if not path.is_file():
            self.skipTest("W4 parallel file puma_canvas/engine/device_file_chain.py not on disk yet.")
        self.assertTrue(path.is_file())

    def test_archive_script_validation_and_review_only(self) -> None:
        # Reject OutputDir inside SourceDir.
        inside = REPO_ROOT / "tests" / "_should_never_be_created"
        res_inside = _run_ps1(
            ARCHIVE_SCRIPT,
            ["-SourceDir", str(REPO_ROOT), "-OutputDir", str(inside), "-ReviewOnly"],
        )
        self.assertNotEqual(res_inside.returncode, 0)
        self.assertIn("outside SourceDir", res_inside.stderr + res_inside.stdout)
        self.assertFalse(inside.exists())

        # Reject stage mismatch (offline_v1 against 0.8.0-rc.1).
        out_root = self._make_temp_dir("puma-w5-review-")
        nonexistent_out = out_root / "never-created"
        res_stage = _run_ps1(
            ARCHIVE_SCRIPT,
            [
                "-SourceDir",
                str(REPO_ROOT),
                "-OutputDir",
                str(nonexistent_out),
                "-Stage",
                "offline_v1",
                "-ReviewOnly",
            ],
        )
        self.assertNotEqual(res_stage.returncode, 0)
        self.assertFalse(nonexistent_out.exists())

        # Valid -ReviewOnly writes nothing and returns full summary JSON.
        res_ok = _run_ps1(
            ARCHIVE_SCRIPT,
            ["-SourceDir", str(REPO_ROOT), "-OutputDir", str(nonexistent_out), "-ReviewOnly"],
        )
        self.assertEqual(res_ok.returncode, 0, msg=res_ok.stderr or res_ok.stdout)
        summary = json.loads(res_ok.stdout)
        self.assertEqual(summary["status"], "review_only")
        self.assertTrue(REQUIRED_SUMMARY_KEYS.issubset(summary.keys()))
        self.assertEqual(summary["version"], "0.9.0-rc.6")
        self.assertEqual(summary["stage"], "preliminary_v1_candidate")
        self.assertRegex(summary["source_git_commit"], r"^[a-f0-9]{40}$")
        self.assertRegex(summary["source_git_tree"], r"^[a-f0-9]{40}$")
        self.assertEqual(
            summary["total_files"],
            summary["ui_file_count"] + summary["non_ui_file_count"],
        )
        self.assertFalse(nonexistent_out.exists())

    def test_archive_determinism_manifest_schema_and_installer_review_only(self) -> None:
        out_a = self._make_temp_dir("puma-w5-arch-a-")
        out_b = self._make_temp_dir("puma-w5-arch-b-")
        extract_dir = self._make_temp_dir("puma-w5-extract-")
        fake_inputs = self._make_temp_dir("puma-w5-fake-")
        fake_bundle = fake_inputs / "puma-7.1.0.bundle"
        fake_wheelhouse = fake_inputs / "wheels"
        fake_bundle.write_bytes(b"placeholder-not-executed")
        fake_wheelhouse.mkdir()
        install_dest = fake_inputs / "install-dest-never-created"

        res_a = _run_ps1(
            ARCHIVE_SCRIPT,
            ["-SourceDir", str(REPO_ROOT), "-OutputDir", str(out_a), "-ArchiveName", "det-check.zip"],
        )
        self.assertEqual(res_a.returncode, 0, msg=res_a.stderr or res_a.stdout)
        time.sleep(2.1)
        res_b = _run_ps1(
            ARCHIVE_SCRIPT,
            ["-SourceDir", str(REPO_ROOT), "-OutputDir", str(out_b), "-ArchiveName", "det-check.zip"],
        )
        self.assertEqual(res_b.returncode, 0, msg=res_b.stderr or res_b.stdout)

        sum_a = json.loads(res_a.stdout)
        sum_b = json.loads(res_b.stdout)
        for sum_obj in (sum_a, sum_b):
            self.assertTrue(REQUIRED_SUMMARY_KEYS.issubset(sum_obj.keys()))
            self.assertEqual(sum_obj["total_files"], sum_obj["ui_file_count"] + sum_obj["non_ui_file_count"])

        arch_a = Path(sum_a["archive_path"])
        arch_b = Path(sum_b["archive_path"])
        man_a = Path(sum_a["manifest_path"])
        man_b = Path(sum_b["manifest_path"])

        self.assertEqual(sum_a["archive_sha256"], sum_b["archive_sha256"])
        self.assertEqual(sum_a["manifest_sha256"], sum_b["manifest_sha256"])
        self.assertEqual(arch_a.read_bytes(), arch_b.read_bytes())
        self.assertEqual(man_a.read_bytes(), man_b.read_bytes())
        self.assertEqual(_sha256_file(arch_a), sum_a["archive_sha256"])
        self.assertEqual(_sha256_file(man_a), sum_a["manifest_sha256"])

        manifest = json.loads(man_a.read_text(encoding="utf-8"))
        self.assertEqual(list(manifest.keys()), EXPECTED_MANIFEST_KEYS)
        self.assertEqual(manifest["format"], "canvas-native-source-manifest-v1")
        self.assertEqual(manifest["stage"], "preliminary_v1_candidate")
        self.assertEqual(manifest["version"], "0.9.0-rc.6")
        self.assertEqual(manifest["source_git_commit"], sum_a["source_git_commit"])
        self.assertEqual(manifest["archive_sha256"], sum_a["archive_sha256"])
        self.assertEqual(manifest["archive_bytes"], arch_a.stat().st_size)

        ui_files = manifest["ui_files"]
        non_ui_files = manifest["canvas_non_ui_files"]
        self.assertEqual(len(ui_files), sum_a["ui_file_count"])
        self.assertEqual(len(non_ui_files), sum_a["non_ui_file_count"])
        self.assertEqual([e["file"] for e in ui_files], sorted(e["file"] for e in ui_files))
        self.assertEqual([e["file"] for e in non_ui_files], sorted(e["file"] for e in non_ui_files))

        expected_hashes: dict[str, str] = {}
        for entry in ui_files + non_ui_files:
            self.assertEqual(list(entry.keys()), ["file", "sha256"])
            rel = entry["file"]
            self.assertRegex(entry["sha256"], r"^[a-f0-9]{64}$")
            self.assertNotIn("\\", rel)
            self.assertTrue(set(seg.lower() for seg in rel.split("/")).isdisjoint(EXCLUDED_SEGMENTS), rel)
            self.assertFalse(rel.lower().endswith((".pyc", ".zip", ".manifest.json", ".tmp")), rel)
            expected_hashes[rel] = entry["sha256"]

        # Verify ZIP internals, fixed timestamp, sorted POSIX names, and every extracted file hash.
        with zipfile.ZipFile(arch_a, "r") as zf:
            infos = zf.infolist()
            names = [info.filename for info in infos]
            self.assertEqual(names, sorted(names))
            self.assertEqual(len(names), len(set(names)))
            for info in infos:
                self.assertEqual(info.date_time, (2026, 1, 1, 0, 0, 0))
            zf.extractall(extract_dir)

        extracted_files = sorted(
            p.relative_to(extract_dir).as_posix()
            for p in extract_dir.rglob("*")
            if p.is_file()
        )
        self.assertEqual(extracted_files, sorted(expected_hashes.keys()))
        for rel, expected_sha in expected_hashes.items():
            self.assertEqual(_sha256_file(extract_dir / rel), expected_sha, msg=rel)

        # Install-PUMA-Canvas-Native.ps1 -ReviewOnly dry-run with paired archive + manifest.
        res_rev = _run_ps1(
            INSTALL_SCRIPT,
            [
                "-CanvasArchive", str(arch_a),
                "-CanvasArchiveSha256", sum_a["archive_sha256"],
                "-SourceManifest", str(man_a),
                "-SourceManifestSha256", sum_a["manifest_sha256"],
                "-PumaBundle", str(fake_bundle),
                "-Wheelhouse", str(fake_wheelhouse),
                "-Destination", str(install_dest),
                "-ReviewOnly",
            ],
        )
        self.assertEqual(res_rev.returncode, 0, msg=res_rev.stderr or res_rev.stdout)
        review_out = json.loads(res_rev.stdout)
        self.assertEqual(review_out["status"], "review_only")
        self.assertEqual(review_out["input_type"], "archive")
        self.assertTrue(review_out["canvas_archive_sha256_matched"])
        self.assertTrue(review_out["source_manifest_sha256_verified"])
        self.assertEqual(review_out["canvas_version"], "0.9.0-rc.6")
        self.assertEqual(review_out["source_git_commit"], sum_a["source_git_commit"])
        self.assertEqual(review_out["install_mode"], "offline_if_later_installed")
        self.assertEqual(review_out["expected_puma_version"], "7.1.0")
        self.assertEqual(review_out["expected_puma_revision"], EXPECTED_PUMA_REVISION)
        self.assertEqual(review_out["expected_puma_tree"], EXPECTED_PUMA_TREE)
        self.assertFalse(review_out["active_profile_changed"])
        self.assertFalse(install_dest.exists())

        # Fail-closed on mismatched archive hash and mismatched manifest hash.
        bad_sha = "0" * 64
        res_bad_arch = _run_ps1(
            INSTALL_SCRIPT,
            [
                "-CanvasArchive", str(arch_a),
                "-CanvasArchiveSha256", bad_sha,
                "-SourceManifest", str(man_a),
                "-SourceManifestSha256", sum_a["manifest_sha256"],
                "-PumaBundle", str(fake_bundle),
                "-Wheelhouse", str(fake_wheelhouse),
                "-Destination", str(install_dest),
                "-ReviewOnly",
            ],
        )
        self.assertNotEqual(res_bad_arch.returncode, 0)
        res_bad_man = _run_ps1(
            INSTALL_SCRIPT,
            [
                "-CanvasArchive", str(arch_a),
                "-CanvasArchiveSha256", sum_a["archive_sha256"],
                "-SourceManifest", str(man_a),
                "-SourceManifestSha256", bad_sha,
                "-PumaBundle", str(fake_bundle),
                "-Wheelhouse", str(fake_wheelhouse),
                "-Destination", str(install_dest),
                "-ReviewOnly",
            ],
        )
        self.assertNotEqual(res_bad_man.returncode, 0)
        self.assertFalse(install_dest.exists())

    def test_archive_excludes_dev_artifacts_and_ignores_mtime(self) -> None:
        src = self._make_temp_dir("puma-w5-synth-repo-")
        out1 = self._make_temp_dir("puma-w5-synth-out1-")
        out2 = self._make_temp_dir("puma-w5-synth-out2-")

        required = {
            "VERSION": "1.0.0-rc.3\n",
            "server.py": "# server\n",
            "scenario_engine.py": "# engine\n",
            "Start-PUMA-Canvas-Demo.ps1": "# demo\n",
            "Start-PUMA-Canvas.ps1": "# normal\n",
            "puma_canvas/cli.py": "# cli\n",
            "puma_canvas/verification/core.py": "# core\n",
            "requirements-canvas-native-win-amd64-py312.lock": "# lock\n",
            "ui/canvas.html": "<html></html>\n",
            "ui/canvas.js": "// js\n",
            "ui/canvas.css": "/* css */\n",
            "ui/concept-shell.css": "/* shell */\n",
        }
        excluded = {
            "tests/test_dummy.py": "# test\n",
            "__pycache__/server.cpython-312.pyc": "pyc",
            "extra.pyc": "pyc",
            "native-data/workbench.sqlite3": "db",
            ".venv/Scripts/python.exe": "exe",
            "scratch/notes.txt": "scratch",
            "temp_output.tmp": "tmp",
            "old.zip": "zip",
            "old.zip.manifest.json": "{}",
        }
        for rel, content in {**required, **excluded}.items():
            target = src / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        subprocess.run(["git", "-C", str(src), "init", "-q"], check=True)
        subprocess.run(["git", "-C", str(src), "config", "user.email", "test@example.invalid"], check=True)
        subprocess.run(["git", "-C", str(src), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(src), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(src), "commit", "-q", "-m", "init"], check=True)

        r1 = _run_ps1(ARCHIVE_SCRIPT, ["-SourceDir", str(src), "-OutputDir", str(out1), "-ArchiveName", "s.zip"])
        self.assertEqual(r1.returncode, 0, msg=r1.stderr or r1.stdout)
        s1 = json.loads(r1.stdout)

        # Shift mtime of a packaged file without changing its bytes.
        server_file = src / "server.py"
        new_ts = server_file.stat().st_mtime + 3600
        os.utime(server_file, (new_ts, new_ts))

        r2 = _run_ps1(ARCHIVE_SCRIPT, ["-SourceDir", str(src), "-OutputDir", str(out2), "-ArchiveName", "s.zip"])
        self.assertEqual(r2.returncode, 0, msg=r2.stderr or r2.stdout)
        s2 = json.loads(r2.stdout)

        self.assertEqual(s1["archive_sha256"], s2["archive_sha256"])
        with zipfile.ZipFile(s1["archive_path"], "r") as zf:
            self.assertEqual(sorted(zf.namelist()), sorted(required.keys()))

    def test_profile_preservation_fail_closed_and_synthetic_empty(self) -> None:
        base = self._make_temp_dir("puma-w5-profiles-")
        archives = base / "archives"
        preview_root = base / "previews"

        # 1. Absent profile.
        absent = base / "does-not-exist"
        info_absent = profile_preservation.inspect_profile(absent)
        self.assertEqual(info_absent["classification"], "absent")
        self.assertFalse(profile_preservation.delete_disposable_profile(absent)["deleted"])

        # 2. Populated practitioner profile (no marker, physical device, run, artifact file).
        populated = base / "populated-profile"
        populated.mkdir()
        db_pop = populated / "workbench.sqlite3"
        _create_workbench_db(db_pop, wal=True)
        conn = sqlite3.connect(str(db_pop))
        try:
            conn.execute(
                "INSERT INTO devices (id, alias, serial, details) VALUES (?, ?, ?, ?)",
                ("dev-1", "Pixel Lab", "LAB123456", json.dumps({"transport": "USB"})),
            )
            conn.execute("INSERT INTO runs (id, name) VALUES (?, ?)", ("run-1", "Real Run"))
            conn.commit()
        finally:
            conn.close()
        exec_dir = populated / "executions"
        exec_dir.mkdir()
        (exec_dir / "run-1.json").write_text('{"ok": true}\n', encoding="utf-8")

        info_pop = profile_preservation.inspect_profile(populated)
        self.assertEqual(info_pop["classification"], "protected")
        self.assertGreater(info_pop["counts"]["physical_or_unknown_devices"], 0)
        self.assertEqual(info_pop["counts"]["runs"], 1)
        self.assertEqual(info_pop["counts"]["artifact_files"], 1)

        with self.assertRaises(PermissionError):
            profile_preservation.delete_disposable_profile(populated)
        self.assertTrue((exec_dir / "run-1.json").is_file())

        with self.assertRaises(PermissionError):
            profile_preservation.prepare_preview_profile(
                preview_root,
                existing_profile=populated,
                archive_root=None,
            )

        prep = profile_preservation.prepare_preview_profile(
            preview_root,
            prefix="w5-preview",
            existing_profile=populated,
            archive_root=archives,
            reason="W5 fail-closed preservation test",
        )
        self.assertIsNotNone(prep["archive"])
        verify_res = profile_preservation.verify_archive_manifest(Path(prep["archive"]["archive_dir"]))
        self.assertTrue(verify_res["ok"])
        self.assertTrue(Path(prep["profile_dir"]).is_dir())
        self.assertEqual(list(Path(prep["profile_dir"]).iterdir()), [])
        self.assertTrue((exec_dir / "run-1.json").is_file())

        # 3. Synthetic marker combined with physical device must still fail closed.
        spoofed = base / "spoofed-synthetic"
        profile_preservation.mark_synthetic_profile(spoofed, created_by="unittest", note="spoof")
        _create_workbench_db(spoofed / "workbench.sqlite3")
        conn = sqlite3.connect(str(spoofed / "workbench.sqlite3"))
        try:
            conn.execute(
                "INSERT INTO devices (id, alias, serial, details) VALUES (?, ?, ?, ?)",
                ("dev-real", "Real", "REAL999999", json.dumps({"device_origin": "physical"})),
            )
            conn.commit()
        finally:
            conn.close()
        self.assertEqual(profile_preservation.inspect_profile(spoofed)["classification"], "protected")
        with self.assertRaises(PermissionError):
            profile_preservation.delete_disposable_profile(spoofed)

        # 4. Synthetic marker with corrupted WAL sidecar must fail closed.
        bad_wal = base / "bad-wal-synthetic"
        profile_preservation.mark_synthetic_profile(bad_wal, created_by="unittest", note="bad-wal")
        _create_workbench_db(bad_wal / "workbench.sqlite3")
        (bad_wal / "workbench.sqlite3-wal").write_bytes(b"corrupt-wal-bytes")
        self.assertEqual(profile_preservation.inspect_profile(bad_wal)["classification"], "protected")
        with self.assertRaises(PermissionError):
            profile_preservation.delete_disposable_profile(bad_wal)

        # 5. Clean synthetic empty profile qualifies as disposable_synthetic and can be deleted.
        syn_empty = base / "synthetic-empty"
        profile_preservation.mark_synthetic_profile(syn_empty, created_by="unittest", note="empty")
        _create_workbench_db(syn_empty / "workbench.sqlite3")
        info_syn = profile_preservation.inspect_profile(syn_empty)
        self.assertEqual(info_syn["classification"], "disposable_synthetic", msg=info_syn)
        del_res = profile_preservation.delete_disposable_profile(syn_empty)
        self.assertTrue(del_res["deleted"])
        self.assertFalse(syn_empty.exists())


if __name__ == "__main__":
    unittest.main()
