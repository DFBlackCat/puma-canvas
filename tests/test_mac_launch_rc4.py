"""Tests for scripts/mac_launch_rc4.sh and Start-Canvas-Mac.command.

NOTE: Shell-execution tests run in Git Bash (MSYS2 POSIX shell) on Windows,
NOT on physical Apple Silicon macOS.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCH_SCRIPT = REPO_ROOT / "scripts" / "mac_launch_rc4.sh"
RC3_SCRIPT = REPO_ROOT / "scripts" / "mac_launch_rc3.sh"
COMMAND_WRAPPER = REPO_ROOT / "Start-Canvas-Mac.command"
PINNED_PUMA_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"


def _find_git_bash() -> str | None:
    if os.name == "nt":
        git_root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git"
        for rel in (Path("usr/bin/bash.exe"), Path("bin/bash.exe")):
            cand = git_root / rel
            if cand.is_file():
                return str(cand)
    found = shutil.which("bash")
    if found and "windowsapps" not in found.lower():
        return found
    return None


def _to_bash_path(path: Path, bash_exe: str) -> str:
    text = str(path)
    if os.name == "nt" and "git" in bash_exe.lower() and len(text) >= 2 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:].replace(chr(92), '/')}"
    return text.replace("\\", "/")


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


def _make_fake_git_stub(bin_dir: Path, puma_head: str = PINNED_PUMA_COMMIT) -> None:
    git_stub = bin_dir / "git"
    script = (
        "#!/usr/bin/env bash\n"
        "if [[ \"$1\" == \"-C\" && \"$3\" == \"rev-parse\" && \"$4\" == \"HEAD\" ]]; then\n"
        f"    printf '%s\\n' '{puma_head}'\n"
        "    exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    _write_lf(git_stub, script)
    os.chmod(git_stub, 0o755)


def _make_python_wrapper(
    wrapper_path: Path,
    bash_exe: str,
    *,
    decoy_root: Path | None = None,
    force_decoy: bool = False,
    pumapy_version: str = "7.1.0",
) -> None:
    real_py = _to_bash_path(Path(sys.executable), bash_exe)
    decoy_win = str(decoy_root.resolve()).replace("\\", "\\\\") if decoy_root else ""
    force_flag = "True" if force_decoy else "False"
    script = (
        "#!/usr/bin/env bash\n"
        "if [[ \"$1\" == \"-c\" ]]; then\n"
        f"    printf '%s\\n' '{pumapy_version}'\n"
        "    exit 0\n"
        "fi\n"
        "if [[ \"$1\" == \"-\" ]]; then\n"
        "    target=\"$2\"\n"
        "    SCRIPT_BODY=\"$(cat)\"\n"
        f"    exec \"{real_py}\" - \"${{target}}\" <<PYWRAP\n"
        "import os, sys\n"
        f"_decoy = r\"{decoy_win}\"\n"
        "if _decoy:\n"
        f"    if {force_flag}:\n"
        "        sys.path.insert(0, _decoy)\n"
        "    else:\n"
        "        sys.path.append(_decoy)\n"
        "${SCRIPT_BODY}\n"
        "PYWRAP\n"
        "fi\n"
        f"exec \"{real_py}\" \"$@\"\n"
    )
    _write_lf(wrapper_path, script)
    os.chmod(wrapper_path, 0o755)


def _make_synthetic_layout(
    base: Path,
    bash_exe: str,
    *,
    include_puma: bool = True,
    puma_head: str = PINNED_PUMA_COMMIT,
    caps_in_repo: bool = False,
    decoy_rc2: bool = False,
    force_decoy: bool = False,
) -> dict[str, Path]:
    parent = base / "ws"
    repo = parent / "canvas-rc4"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    shutil.copy2(LAUNCH_SCRIPT, scripts / "mac_launch_rc4.sh")
    shutil.copy2(COMMAND_WRAPPER, repo / "Start-Canvas-Mac.command")
    _write_lf(repo / "VERSION", "0.9.0-rc.4\n")
    _write_lf(repo / "puma_canvas" / "__init__.py", "SOURCE = 'rc4'\n")
    _write_lf(
        repo / "server.py",
        "import sys; print('SERVER_ARGS', sys.argv[1:])\n",
    )
    if caps_in_repo:
        _write_lf(repo / "docs" / "puma_app_capabilities.json", "{}\n")
    else:
        _write_lf(parent / "docs" / "puma_app_capabilities.json", "{}\n")

    bin_dir = base / "stub-bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    _make_fake_git_stub(bin_dir, puma_head=puma_head)
    curl_stub = bin_dir / "curl"
    _write_lf(curl_stub, "#!/usr/bin/env bash\nexit 7\n")
    os.chmod(curl_stub, 0o755)

    if include_puma:
        (parent / "puma" / ".git").mkdir(parents=True, exist_ok=True)

    decoy_dir = base / "canvas-rc2-decoy"
    if decoy_rc2:
        _write_lf(decoy_dir / "puma_canvas" / "__init__.py", "SOURCE = 'rc2-decoy'\n")
        fake_rc2_py = decoy_dir / ".venv" / "bin" / "python"
        _make_python_wrapper(fake_rc2_py, bash_exe, decoy_root=decoy_dir, force_decoy=force_decoy)
    else:
        fake_rc2_py = Path("")
        _make_python_wrapper(repo / ".venv" / "bin" / "python", bash_exe)

    return {
        "parent": parent,
        "repo": repo,
        "launch": scripts / "mac_launch_rc4.sh",
        "command": repo / "Start-Canvas-Mac.command",
        "bin_dir": bin_dir,
        "decoy_dir": decoy_dir,
        "fake_rc2_py": fake_rc2_py,
    }


def _bash_env(
    bash_exe: str,
    bin_dir: Path,
    *,
    extra_path_first: Path | None = None,
    puma_python: Path | None = None,
) -> dict[str, str]:
    env = dict(os.environ)
    bash_path = Path(bash_exe).resolve()
    if bash_path.parent.name.lower() == "bin" and bash_path.parent.parent.name.lower() == "usr":
        usr_bin = bash_path.parent
    else:
        usr_bin = bash_path.parents[1] / "usr" / "bin"
    parts: list[str] = []
    if extra_path_first is not None:
        parts.append(str(extra_path_first) if os.name == "nt" else _to_bash_path(extra_path_first, bash_exe))
    if os.name == "nt":
        parts.append(str(bin_dir))
        if usr_bin.is_dir():
            parts.append(str(usr_bin))
        env["PATH"] = os.pathsep.join(parts)
    else:
        parts.extend([_to_bash_path(bin_dir, bash_exe), "/usr/bin", "/bin"])
        env["PATH"] = ":".join(parts)
    env["HOME"] = _to_bash_path(bin_dir.parent / "empty-home", bash_exe)
    env.pop("PUMA_RESEARCH_ROOT", None)
    env.pop("PUMA_APPIUM_URL", None)
    env.pop("PYTHONPATH", None)
    if puma_python is not None:
        env["PUMA_PYTHON"] = _to_bash_path(puma_python, bash_exe)
    else:
        env.pop("PUMA_PYTHON", None)
    return env


def _seed_rc3_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE scenarios (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
        conn.execute("INSERT INTO scenarios (id, name) VALUES ('scn-1', 'Sample plan')")
        conn.execute(
            """CREATE TABLE local_version_exceptions (
                id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL,
                app_id TEXT NOT NULL,
                revoked_at TEXT NOT NULL DEFAULT ''
            )"""
        )
        conn.execute(
            "INSERT INTO local_version_exceptions (id, device_id, app_id) VALUES ('exc-1', 'dev-a', 'ios_safari')"
        )
        conn.execute(
            "INSERT INTO local_version_exceptions (id, device_id, app_id) VALUES ('exc-2', 'dev-b', 'android_maps')"
        )
        conn.commit()
    finally:
        conn.close()


class TestMacLaunchRc4Static(unittest.TestCase):
    def test_strict_lf_and_bash32_constraints(self) -> None:
        forbidden = (
            r"\bdeclare\s+-A\b",
            r"\bmapfile\b",
            r"\breadarray\b",
            r"\$\{[A-Za-z0-9_]+,,\}",
            r"\$\{[A-Za-z0-9_]+\^\^\}",
            r"\breadlink\s+-f\b",
            r"\bsudo\b",
            r"--trusted-host",
            r"--break-system-packages",
            r"SYSTEM_VERSION_COMPAT=",
            r"\bxattr\s+-cr\b",
            r"\bspctl\b",
            r"\bcsrutil\b",
            r"\bcurl\b[^\n]*(?:\s-k\b|--insecure)",
            r"\bprintenv\b",
            r"/Users/[A-Za-z0-9._-]+",
            r"/home/[A-Za-z0-9._-]+",
            r"\bgit\b[^\n]*\bpull\b",
        )
        for path in (LAUNCH_SCRIPT, COMMAND_WRAPPER):
            self.assertTrue(path.is_file(), f"Missing {path}")
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw, f"CR byte found in {path.name}")
            text = raw.decode("utf-8")
            self.assertTrue(text.startswith("#!/usr/bin/env bash\n"), f"Bad shebang in {path.name}")
            self.assertIn("set -euo pipefail", text, f"Missing strict mode in {path.name}")
            non_comment = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
            for pat in forbidden:
                self.assertIsNone(
                    re.search(pat, non_comment),
                    f"Forbidden pattern {pat!r} found in {path.name}",
                )

    def test_command_targets_rc4_and_rc3_preserved(self) -> None:
        self.assertTrue(RC3_SCRIPT.is_file(), "scripts/mac_launch_rc3.sh must remain intact for rollback")
        cmd_text = COMMAND_WRAPPER.read_text(encoding="utf-8")
        self.assertIn("scripts/mac_launch_rc4.sh", cmd_text)


class TestMacLaunchRc4GitBash(unittest.TestCase):
    def setUp(self) -> None:
        self.bash = _find_git_bash()
        if not self.bash:
            self.skipTest("Git Bash not installed on this host.")

    def test_bash_syntax(self) -> None:
        for path in (LAUNCH_SCRIPT, COMMAND_WRAPPER):
            proc = subprocess.run(
                [self.bash, "-n", _to_bash_path(path, self.bash)],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {path.name}: {proc.stderr}")

    def test_check_only_selects_rc4_module_even_with_decoy_rc2_venv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(
                Path(tmp),
                self.bash,
                include_puma=True,
                decoy_rc2=True,
                force_decoy=False,
            )
            env = _bash_env(
                self.bash,
                layout["bin_dir"],
                extra_path_first=layout["fake_rc2_py"].parent,
                puma_python=layout["fake_rc2_py"],
            )
            proc = subprocess.run(
                [self.bash, _to_bash_path(layout["command"], self.bash), "--check-only"],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            self.assertIn("0.9.0-rc.4", proc.stdout)
            self.assertIn("server.py:", proc.stdout)
            self.assertIn("puma_canvas.__file__:", proc.stdout)
            self.assertIn("canvas-rc4", proc.stdout)
            self.assertNotIn("canvas-rc2-decoy", proc.stdout.split("puma_canvas.__file__:", 1)[1].splitlines()[0])
            self.assertIn("Rollback to RC3", proc.stdout)
            self.assertIn("Rollback to RC2", proc.stdout)

    def test_check_only_blocks_if_puma_canvas_resolves_outside_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(
                Path(tmp),
                self.bash,
                include_puma=True,
                decoy_rc2=True,
                force_decoy=True,
            )
            env = _bash_env(self.bash, layout["bin_dir"], puma_python=layout["fake_rc2_py"])
            proc = subprocess.run(
                [self.bash, _to_bash_path(layout["launch"], self.bash), "--check-only"],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertNotEqual(proc.returncode, 0)
            combined = proc.stdout + "\n" + proc.stderr
            self.assertIn("[BLOCK]", combined)
            self.assertIn("resolved outside this repository", combined)

    def test_import_rc3_data_copies_safely_and_purges_saved_exceptions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(Path(tmp), self.bash, include_puma=True)
            rc3 = layout["parent"] / "canvas-rc3-data"
            rc4 = layout["parent"] / "canvas-rc4-data"
            _write_lf(rc3 / "sentinel.txt", "rc3-original\n")
            _seed_rc3_db(rc3 / "canvas.db")
            env = _bash_env(self.bash, layout["bin_dir"])

            # Check-only must not create RC4 directory or modify RC3.
            proc_chk = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(layout["launch"], self.bash),
                    "--check-only",
                    "--import-rc3-data",
                    _to_bash_path(rc3, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc_chk.returncode, 0, f"stdout={proc_chk.stdout}\nstderr={proc_chk.stderr}")
            self.assertFalse(rc4.exists())

            # Actual launch copies RC3 into empty RC4, leaves RC3 untouched, and purges exceptions.
            proc_run = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(layout["launch"], self.bash),
                    "--no-browser",
                    "--import-rc3-data",
                    _to_bash_path(rc3, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc_run.returncode, 0, f"stdout={proc_run.stdout}\nstderr={proc_run.stderr}")
            self.assertIn("Purged 2 remembered version exception row(s)", proc_run.stdout)
            self.assertEqual((rc4 / "sentinel.txt").read_text(encoding="utf-8"), "rc3-original\n")
            self.assertEqual((rc3 / "sentinel.txt").read_text(encoding="utf-8"), "rc3-original\n")

            src_conn = sqlite3.connect(rc3 / "canvas.db")
            dst_conn = sqlite3.connect(rc4 / "canvas.db")
            try:
                self.assertEqual(src_conn.execute("SELECT COUNT(*) FROM local_version_exceptions").fetchone()[0], 2)
                self.assertEqual(dst_conn.execute("SELECT COUNT(*) FROM local_version_exceptions").fetchone()[0], 0)
                self.assertEqual(dst_conn.execute("SELECT COUNT(*) FROM scenarios").fetchone()[0], 1)
            finally:
                src_conn.close()
                dst_conn.close()

            # Re-importing into populated RC4 must refuse to overwrite.
            _write_lf(rc4 / "sentinel.txt", "rc4-edited\n")
            proc_skip = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(layout["launch"], self.bash),
                    "--check-only",
                    "--import-rc3-data",
                    _to_bash_path(rc3, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc_skip.returncode, 0, f"stdout={proc_skip.stdout}\nstderr={proc_skip.stderr}")
            self.assertIn("refusing to overwrite", proc_skip.stdout)
            self.assertEqual((rc4 / "sentinel.txt").read_text(encoding="utf-8"), "rc4-edited\n")

    def test_missing_or_wrong_puma_commit_blocks_without_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout_missing = _make_synthetic_layout(Path(tmp) / "m", self.bash, include_puma=False)
            env_m = _bash_env(self.bash, layout_missing["bin_dir"])
            proc_m = subprocess.run(
                [self.bash, _to_bash_path(layout_missing["launch"], self.bash), "--check-only"],
                env=env_m,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertNotEqual(proc_m.returncode, 0)
            self.assertIn("Upstream puma/ checkout is missing", proc_m.stdout + proc_m.stderr)
            self.assertIn(PINNED_PUMA_COMMIT, proc_m.stdout + proc_m.stderr)

            bad_head = "0123456789abcdef0123456789abcdef01234567"
            layout_bad = _make_synthetic_layout(Path(tmp) / "b", self.bash, include_puma=True, puma_head=bad_head)
            env_b = _bash_env(self.bash, layout_bad["bin_dir"])
            proc_b = subprocess.run(
                [self.bash, _to_bash_path(layout_bad["launch"], self.bash), "--check-only"],
                env=env_b,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertNotEqual(proc_b.returncode, 0)
            combined_b = proc_b.stdout + "\n" + proc_b.stderr
            self.assertIn("commit mismatch", combined_b)
            self.assertIn(bad_head, combined_b)
            self.assertIn(PINNED_PUMA_COMMIT, combined_b)
            self.assertIn("intact", combined_b)

    def test_preserves_research_root_when_caps_in_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(Path(tmp), self.bash, include_puma=True, caps_in_repo=True)
            env = _bash_env(self.bash, layout["bin_dir"])
            proc = subprocess.run(
                [self.bash, _to_bash_path(layout["launch"], self.bash), "--check-only"],
                env=env,
                capture_output=True,
                text=True,
                timeout=25,
            )
            self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            self.assertIn("RESEARCH_ROOT=", proc.stdout)
            self.assertIn("canvas-rc4", proc.stdout.split("RESEARCH_ROOT=", 1)[1].splitlines()[0])


if __name__ == "__main__":
    unittest.main()
