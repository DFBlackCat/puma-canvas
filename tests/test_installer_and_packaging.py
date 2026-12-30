"""Tests for installer hardening, Darwin ARM64 lockfile/SBOM, and runtime_manager."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas import runtime_manager as rm  # noqa: E402

INSTALL_SCRIPT = REPO_ROOT / "scripts" / "install-mac-node.sh"
UNINSTALL_SCRIPT = REPO_ROOT / "scripts" / "uninstall-mac-node.sh"
DARWIN_LOCK = REPO_ROOT / "requirements-canvas-native-darwin-arm64-py312.lock"
GITATTRIBUTES = REPO_ROOT / ".gitattributes"


def _load_bundle_builder():
    spec = importlib.util.spec_from_file_location(
        "build_offline_bundle",
        REPO_ROOT / "scripts" / "build-offline-bundle.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_usable_bash() -> str | None:
    if os.name == "nt":
        git_bash = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
        if git_bash.is_file():
            return str(git_bash)
    found = shutil.which("bash")
    if found and "windowsapps" not in found.lower():
        return found
    return None


def _bash_path(path: Path, bash_exe: str) -> str:
    s = str(path)
    if os.name == "nt" and "git" in bash_exe.lower() and len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        rest = s[2:].replace("\\", "/")
        return f"/{drive}{rest}"
    return s.replace("\\", "/")


def _fake_probe_payload(version: str) -> dict:
    vparts = [int(p) for p in version.split(".")[:3]]
    return {
        "executable": f"/opt/test/bin/python{'.'.join(str(x) for x in vparts[:2])}",
        "real_path": f"/opt/test/bin/python{'.'.join(str(x) for x in vparts[:2])}",
        "version": version,
        "version_info": vparts,
        "architecture": "arm64",
        "pointer_bits": 64,
        "system": "Darwin",
        "release": "24.3.0",
        "mac_ver": ["15.3.1", ["", "", ""], "arm64"],
        "ensurepip": {"importable": True, "version": "25.0", "error_type": None, "error": None},
        "packaging_probe": {"status": "ok", "sample_tags": ["macosx_15_0_arm64"], "error_type": None, "error": None},
        "truststore_probe": {"status": "ok", "source": "truststore", "error_type": None, "error": None},
        "packages": {"pumapy": "7.1.0", "lxml": "6.2.1", "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"},
    }


def _make_probe_runner(version: str):
    payload = _fake_probe_payload(version)

    def runner(cmd: list[str], timeout_s: float = 15.0) -> tuple[int, str, str]:
        joined = " ".join(cmd)
        if "-m" in cmd and "ensurepip" in cmd:
            return 0, "pip 25.0\n", ""
        if cmd[:2] == ["sw_vers", "-productVersion"]:
            return 0, "15.3.1\n", ""
        if "puma.apps.ios.safari" in joined:
            return 0, json.dumps({"module": "puma.apps.ios.safari", "importable": False, "error_type": "ModuleNotFoundError", "error": "missing"}), ""
        if "mac_platforms" in joined:
            return 0, json.dumps(payload), ""
        return 127, "", f"unexpected: {cmd}"

    return runner


class TestGitAttributesAndShellHardening(unittest.TestCase):
    def test_gitattributes_enforces_lf_for_shell_and_command_scripts(self) -> None:
        raw = GITATTRIBUTES.read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("*.sh text eol=lf", text)
        self.assertIn("*.command text eol=lf", text)

    def test_shell_scripts_lf_only_and_sec_m05_tokens(self) -> None:
        forbidden = (
            (re.compile(r"\bsudo\b"), "sudo"),
            (re.compile(r"--trusted-host"), "--trusted-host"),
            (re.compile(r"--break-system-packages"), "--break-system-packages"),
            (re.compile(r"\bSYSTEM_VERSION_COMPAT\s*="), "SYSTEM_VERSION_COMPAT="),
            (re.compile(r"\bPYTHONPATH="), "PYTHONPATH="),
        )
        for script in (INSTALL_SCRIPT, UNINSTALL_SCRIPT):
            raw = script.read_bytes()
            self.assertNotIn(b"\r", raw, f"CR byte found in {script.name}; must be strict LF")
            text = raw.decode("utf-8")
            self.assertTrue(text.startswith("#!/usr/bin/env bash\n"))
            self.assertIn("set -euo pipefail", text)
            for pat, label in forbidden:
                self.assertIsNone(pat.search(text), f"Forbidden token {label!r} in {script.name}")
            self.assertIn("normalise_abs_path", text)
            self.assertIn("check_no_symlink_escape", text)
            self.assertIn("refusing empty or whitespace-only", text)

        install_text = INSTALL_SCRIPT.read_text(encoding="utf-8")
        self.assertIn("mktemp -d", install_text)
        self.assertIn("chmod 700", install_text)
        self.assertIn(">=3.12,<3.13", install_text)
        self.assertIn("(3, 12) <= sys.version_info[:2] < (3, 13)", install_text)
        self.assertNotIn(".staging-${TIMESTAMP}-$$", install_text)
        self.assertNotIn(".backup-${TIMESTAMP}-$$", install_text)
        self.assertIn("check_writable_destination", install_text)
        self.assertIn("trap cleanup_staging EXIT", install_text)

        uninstall_text = UNINSTALL_SCRIPT.read_text(encoding="utf-8")
        self.assertIn(".canvas-managed-runtime.json", uninstall_text)
        self.assertIn("--confirm", uninstall_text)
        self.assertIn("--dry-run", uninstall_text)
        self.assertIn('rm -rf -- "${TARGET_DIR}"', uninstall_text)

    def test_bash_live_edge_cases(self) -> None:
        bash = _find_usable_bash()
        if not bash:
            self.skipTest("No usable bash executable available.")

        for script in (INSTALL_SCRIPT, UNINSTALL_SCRIPT):
            proc = subprocess.run([bash, "-n", _bash_path(script, bash)], capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {script.name}: {proc.stderr}")

        install_sh = _bash_path(INSTALL_SCRIPT, bash)
        uninstall_sh = _bash_path(UNINSTALL_SCRIPT, bash)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Empty target rejected by both scripts.
            for sh in (install_sh, uninstall_sh):
                p_empty = subprocess.run([bash, sh, "--target-dir", ""], capture_output=True, text=True, check=False)
                self.assertNotEqual(p_empty.returncode, 0)
                self.assertIn("empty", (p_empty.stderr + p_empty.stdout).lower())

                p_ws = subprocess.run([bash, sh, "--target-dir", "   "], capture_output=True, text=True, check=False)
                self.assertNotEqual(p_ws.returncode, 0)
                self.assertIn("empty", (p_ws.stderr + p_ws.stdout).lower())

                p_rel = subprocess.run([bash, sh, "--target-dir", "relative/path"], capture_output=True, text=True, check=False)
                self.assertNotEqual(p_rel.returncode, 0)
                self.assertIn("relative", (p_rel.stderr + p_rel.stdout).lower())

                p_dot = subprocess.run([bash, sh, "--target-dir", "/tmp/a/../b"], capture_output=True, text=True, check=False)
                self.assertNotEqual(p_dot.returncode, 0)
                self.assertIn("dot segment", (p_dot.stderr + p_dot.stdout).lower())

                p_root = subprocess.run([bash, sh, "--target-dir", "/"], capture_output=True, text=True, check=False)
                self.assertNotEqual(p_root.returncode, 0)
                self.assertIn("dangerous", (p_root.stderr + p_root.stdout).lower())

            # Missing marker refusal (with spaces and Unicode in path).
            unmanaged = base / "space dir café"
            unmanaged.mkdir()
            (unmanaged / "keep.txt").write_text("keep", encoding="utf-8")
            unmanaged_posix = _bash_path(unmanaged, bash)
            for sh in (install_sh, uninstall_sh):
                p_unm = subprocess.run([bash, sh, "--target-dir", unmanaged_posix + "/"], capture_output=True, text=True, check=False)
                self.assertNotEqual(p_unm.returncode, 0)
                self.assertIn(".canvas-managed-runtime.json", p_unm.stderr + p_unm.stdout)
            self.assertTrue((unmanaged / "keep.txt").is_file())

            # Uninstall dry-run and missing --confirm on a managed directory with spaces and Unicode.
            managed = base / "managed node 日本語"
            managed.mkdir()
            marker = {
                "schema_version": "canvas.runtime/1",
                "managed_by": "puma_canvas.runtime_manager",
                "install_id": "test0001",
                "previous_backup_dir_name": None,
            }
            (managed / rm.MANAGED_MARKER_FILENAME).write_text(json.dumps(marker), encoding="utf-8")
            managed_posix = _bash_path(managed, bash)
            # Supply a tiny python3 shim wrapping sys.executable if host PATH lacks a working python3 (e.g. Git Bash on Windows).
            shim_dir = base / "py-shim"
            shim_dir.mkdir()
            shim_path = shim_dir / "python3"
            py_posix = _bash_path(Path(sys.executable), bash)
            shim_path.write_bytes(f'#!/usr/bin/env bash\nexec "{py_posix}" "$@"\n'.encode("utf-8"))
            os.chmod(shim_path, 0o755)
            test_env = dict(os.environ)
            test_env["PATH"] = f"{_bash_path(shim_dir, bash)}{os.pathsep}{test_env.get('PATH', '')}"

            p_dry = subprocess.run([bash, uninstall_sh, "--target-dir", managed_posix, "--dry-run"], env=test_env, capture_output=True, text=True, check=False)
            self.assertEqual(p_dry.returncode, 0, p_dry.stderr)
            self.assertIn("Dry run: would remove managed runtime directory:", p_dry.stdout)
            self.assertTrue(managed.is_dir())
            p_nc = subprocess.run([bash, uninstall_sh, "--target-dir", managed_posix], env=test_env, capture_output=True, text=True, check=False)
            self.assertEqual(p_nc.returncode, 2, p_nc.stderr)
            self.assertTrue(managed.is_dir())
            p_rm = subprocess.run([bash, uninstall_sh, "--target-dir", managed_posix, "--confirm"], env=test_env, capture_output=True, text=True, check=False)
            self.assertEqual(p_rm.returncode, 0, p_rm.stderr)
            self.assertFalse(managed.exists())

            # Also verify install-mac-node.sh passes path validation on spaces/Unicode and stops cleanly on non-Darwin.
            if sys.platform != "darwin":
                fresh = base / "fresh node café"
                p_inst = subprocess.run([bash, install_sh, "--target-dir", _bash_path(fresh, bash), "--dry-run"], env=test_env, capture_output=True, text=True, check=False)
                self.assertNotEqual(p_inst.returncode, 0)
                self.assertIn("supports macOS (Darwin) only", p_inst.stderr)
                self.assertFalse(fresh.exists())


class TestDarwinArm64LockAndSbom(unittest.TestCase):
    def test_darwin_lockfile_parses_pinned_and_hashed(self) -> None:
        self.assertTrue(DARWIN_LOCK.is_file(), f"Missing {DARWIN_LOCK}")
        raw = DARWIN_LOCK.read_bytes()
        self.assertNotIn(b"\r", raw, "Darwin lockfile should use LF endings")
        parsed = rm._parse_requirements_lock(DARWIN_LOCK)
        self.assertTrue(parsed["exists"])
        self.assertTrue(parsed["all_pinned_and_hashed"], parsed["issues"])
        self.assertGreaterEqual(parsed["package_count"], 31)

        by_name = {p["normalised_name"]: p for p in parsed["packages"]}
        self.assertEqual(by_name["pumapy"]["version"], "7.1.0")
        self.assertEqual(by_name["openpyxl"]["version"], "3.1.5")
        self.assertEqual(by_name["xlsxwriter"]["version"], "3.3.5")
        self.assertIn("lxml", by_name)
        for pkg in parsed["packages"]:
            self.assertTrue(pkg["hashes"], f"{pkg['name']} missing SHA-256 hash")
            for h in pkg["hashes"]:
                self.assertRegex(h, r"^[0-9a-f]{64}$")

    def test_generate_sbom_covers_all_darwin_lock_entries(self) -> None:
        parsed = rm._parse_requirements_lock(DARWIN_LOCK)
        sbom = rm.generate_sbom(REPO_ROOT, lock_file=DARWIN_LOCK)
        self.assertEqual(sbom["bomFormat"], "CycloneDX")
        self.assertEqual(sbom["specVersion"], "1.5")
        comp_names = {rm._normalise_pkg_name(c["name"]) for c in sbom["components"]}
        lock_names = {p["normalised_name"] for p in parsed["packages"]}
        self.assertEqual(comp_names, lock_names)
        for comp in sbom["components"]:
            self.assertTrue(comp.get("hashes"), f"SBOM component {comp['name']} missing hashes")
        by_name = {rm._normalise_pkg_name(c["name"]): c for c in sbom["components"]}
        self.assertEqual(by_name["pumapy"]["licenses"][0]["license"]["id"], "EUPL-1.2")

    def test_generate_sbom_prioritises_bundled_wheel_sha256(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            proj = base / "proj"
            proj.mkdir()
            (proj / "VERSION").write_text("0.9.0-rc.2\n", encoding="utf-8")
            alt_sha = "a" * 64
            wh = base / "wheelhouse"
            wh.mkdir()
            whl_path = wh / "sample_pkg-1.0.0-py3-none-any.whl"
            with zipfile.ZipFile(whl_path, "w") as zf:
                zf.writestr("sample_pkg-1.0.0.dist-info/METADATA", "Metadata-Version: 2.3\nName: sample-pkg\nVersion: 1.0.0\nLicense-Expression: MIT\n\n")
            bundled_sha = hashlib.sha256(whl_path.read_bytes()).hexdigest()
            lock = base / "req.lock"
            lock.write_text(
                f"sample-pkg==1.0.0 \\\n    --hash=sha256:{alt_sha} \\\n    --hash=sha256:{bundled_sha}\n",
                encoding="utf-8",
            )
            manifest = {"files": [{"path": f"wheelhouse/{whl_path.name}", "size_bytes": whl_path.stat().st_size, "sha256": bundled_sha, "role": "wheel"}]}
            sbom = rm.generate_sbom(proj, lock_file=lock, bundle_manifest=manifest, wheelhouse_dir=wh)
            comp = sbom["components"][0]
            self.assertEqual(comp["hashes"][0]["content"], bundled_sha)
            self.assertEqual(len(comp["hashes"]), 2)
            props = {p["name"]: p["value"] for p in comp["properties"]}
            self.assertEqual(props["canvas:bundled_wheel_sha256"], bundled_sha)


class TestRuntimeManagerHardening(unittest.TestCase):
    def test_python_version_pin_ge_312_lt_313(self) -> None:
        rep_311 = rm.probe_python_platform_metadata("/opt/py311", runner=_make_probe_runner("3.11.9"), env_override={})
        self.assertFalse(rep_311["interpreter"]["supports_canvas"])
        self.assertFalse(rep_311["ready_for_install"])

        rep_312 = rm.probe_python_platform_metadata("/opt/py312", runner=_make_probe_runner("3.12.7"), env_override={})
        self.assertTrue(rep_312["interpreter"]["supports_canvas"])
        self.assertTrue(rep_312["ready_for_install"])

        rep_313 = rm.probe_python_platform_metadata("/opt/py313", runner=_make_probe_runner("3.13.1"), env_override={})
        self.assertFalse(rep_313["interpreter"]["supports_canvas"])
        self.assertFalse(rep_313["ready_for_install"])
        self.assertIn("python_above_canvas_maximum", {f["code"] for f in rep_313["findings"]})

        diag_313 = rm.diagnose_runtime(REPO_ROOT, python_exe="/opt/py313", runner=_make_probe_runner("3.13.1"), env_override={}, scan_processes=False)
        self.assertEqual(diag_313["summary_status"], "blocked")
        self.assertIn("python_above_canvas_maximum", {i["code"] for i in diag_313["issues"]})

    def test_target_validation_rejects_empty_relative_dot_and_symlinks(self) -> None:
        for bad, expected_reason in (
            ("", "empty_target_directory"),
            ("   ", "empty_target_directory"),
            ("relative/dir", "relative_target_directory"),
            (str(Path(tempfile.gettempdir()) / "a" / ".." / "b"), "dot_segment_in_target_path"),
            (str(Path.home()), "dangerous_target_directory"),
        ):
            res = rm.stage_runtime_install(bad, dry_run=True)
            self.assertFalse(res["ok"], f"Should reject {bad!r}")
            self.assertEqual(res["reason"], expected_reason, res)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            real_dir = base / "real"
            real_dir.mkdir()
            link_target = base / "link-target"
            try:
                link_target.symlink_to(real_dir)
            except (OSError, NotImplementedError):
                self.skipTest("OS permissions do not allow creating symlinks in temp directory.")
            res_link = rm.stage_runtime_install(link_target, dry_run=True)
            self.assertFalse(res_link["ok"])
            self.assertEqual(res_link["reason"], "target_is_symlink_or_reparse_point")

            res_parent = rm.stage_runtime_install(link_target / "child", dry_run=True)
            self.assertFalse(res_parent["ok"])
            self.assertEqual(res_parent["reason"], "parent_symlink_escape")

            res_uni = rm.uninstall_runtime(link_target, confirm=True)
            self.assertFalse(res_uni["ok"])
            self.assertEqual(res_uni["reason"], "target_is_symlink_or_reparse_point")

    def test_stage_install_spaces_unicode_and_interrupted_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = base / "PUMA node café 日本語"
            observed_modes: list[int] = []

            def install_v(ver: str):
                def _fn(stage_dir: Path, **kwargs):
                    if os.name != "nt":
                        observed_modes.append(stat.S_IMODE(stage_dir.stat().st_mode))
                    self.assertIn(".staging.", stage_dir.name)
                    (stage_dir / "payload.txt").write_text(f"v={ver}\n", encoding="utf-8")
                    return {"ver": ver}
                return _fn

            def check_ok(stage_dir: Path) -> bool:
                return (stage_dir / "payload.txt").is_file()

            # Fresh install with trailing slash on target_dir.
            res1 = rm.stage_runtime_install(f"{target}{os.sep}", installer_fn=install_v("1"), validator_fn=check_ok)
            self.assertTrue(res1["ok"], res1)
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "v=1\n")
            if os.name != "nt":
                self.assertEqual(observed_modes, [0o700])

            # Simulated KeyboardInterrupt cleans up private staging dir and preserves v=1.
            def interrupt_fn(stage_dir: Path, **kwargs):
                (stage_dir / "partial.txt").write_text("boom", encoding="utf-8")
                raise KeyboardInterrupt("simulated interrupt")

            with self.assertRaises(KeyboardInterrupt):
                rm.stage_runtime_install(target, installer_fn=interrupt_fn, validator_fn=check_ok)

            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "v=1\n")
            leftovers = [p for p in base.iterdir() if ".staging." in p.name or ".backup." in p.name]
            self.assertEqual(leftovers, [])

            # Simulated read-only destination refused before creating temp dirs.
            with mock.patch("puma_canvas.runtime_manager.os.access", return_value=False):
                ro = rm.stage_runtime_install(target, installer_fn=install_v("2"), validator_fn=check_ok)
            self.assertFalse(ro["ok"])
            self.assertEqual(ro["reason"], "destination_not_writable")
            leftovers_ro = [p for p in base.iterdir() if ".staging." in p.name or ".backup." in p.name]
            self.assertEqual(leftovers_ro, [])

            # Upgrade, rollback, uninstall with spaces & Unicode.
            upg = rm.stage_runtime_install(target, installer_fn=install_v("2"), validator_fn=check_ok)
            self.assertTrue(upg["ok"], upg)
            self.assertIn(".backup.", Path(upg["backup_dir"]).name)
            rb = rm.rollback_runtime(target)
            self.assertTrue(rb["ok"], rb)
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "v=1\n")
            uni = rm.uninstall_runtime(target, confirm=True)
            self.assertTrue(uni["ok"], uni)
            self.assertFalse(target.exists())

    def test_bundle_builder_rejects_symlink_output_dir(self) -> None:
        builder = _load_bundle_builder()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            wh = base / "wh"
            wh.mkdir()
            lock = base / "req.lock"
            lock.write_text("pumapy==7.1.0 --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
            real_out = base / "real_out"
            real_out.mkdir()
            link_out = base / "link_out"
            try:
                link_out.symlink_to(real_out)
            except (OSError, NotImplementedError):
                self.skipTest("OS permissions do not allow creating symlinks in temp directory.")
            with self.assertRaises(ValueError):
                builder.build_offline_bundle(wheelhouse_dir=wh, lock_file=lock, output_dir=link_out)


if __name__ == "__main__":
    unittest.main()
