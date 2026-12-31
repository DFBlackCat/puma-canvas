"""Tests for scripts/mac_launch_rc3.sh and Start-Canvas-Mac.command.

NOTE: Shell-execution tests run in Git Bash (MSYS2 POSIX shell) on Windows,
NOT on physical Apple Silicon macOS.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
LAUNCH_SCRIPT = REPO_ROOT / "scripts" / "mac_launch_rc3.sh"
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


def _make_fake_python_stub(venv_python: Path, *, healthy: bool, version: str = "7.1.0") -> None:
    if healthy:
        script = (
            "#!/usr/bin/env bash\n"
            f"printf '%s\\n' '{version}'\n"
            "exit 0\n"
        )
    else:
        script = "#!/usr/bin/env bash\nexit 1\n"
    _write_lf(venv_python, script)
    os.chmod(venv_python, 0o755)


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


def _make_synthetic_layout(
    base: Path,
    *,
    include_puma: bool = True,
    puma_head: str = PINNED_PUMA_COMMIT,
    healthy_venv: bool = True,
    broken_puma_python: bool = False,
) -> dict[str, Path]:
    parent = base / "ws"
    repo = parent / "canvas-rc3"
    scripts = repo / "scripts"
    scripts.mkdir(parents=True, exist_ok=True)
    shutil.copy2(LAUNCH_SCRIPT, scripts / "mac_launch_rc3.sh")
    shutil.copy2(COMMAND_WRAPPER, repo / "Start-Canvas-Mac.command")
    _write_lf(repo / "VERSION", "0.9.0-rc.3\n")
    _write_lf(
        repo / "server.py",
        "import sys; print('SERVER_ARGS', sys.argv[1:])\n",
    )
    _write_lf(parent / "docs" / "puma_app_capabilities.json", "{}\n")

    bin_dir = base / "stub-bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    _make_fake_git_stub(bin_dir, puma_head=puma_head)
    # Stub curl so tests never touch the network.
    curl_stub = bin_dir / "curl"
    _write_lf(curl_stub, "#!/usr/bin/env bash\nexit 7\n")
    os.chmod(curl_stub, 0o755)

    if include_puma:
        (parent / "puma" / ".git").mkdir(parents=True, exist_ok=True)

    if healthy_venv:
        _make_fake_python_stub(repo / ".venv" / "bin" / "python", healthy=True)
    if broken_puma_python:
        broken = base / "broken-python"
        _make_fake_python_stub(broken, healthy=False)
    else:
        broken = Path("")

    return {
        "parent": parent,
        "repo": repo,
        "launch": scripts / "mac_launch_rc3.sh",
        "command": repo / "Start-Canvas-Mac.command",
        "bin_dir": bin_dir,
        "broken_python": broken,
    }


def _bash_env(bash_exe: str, bin_dir: Path, *, puma_python: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    bash_path = Path(bash_exe).resolve()
    if bash_path.parent.name.lower() == "bin" and bash_path.parent.parent.name.lower() == "usr":
        usr_bin = bash_path.parent
    else:
        usr_bin = bash_path.parents[1] / "usr" / "bin"
    if os.name == "nt":
        parts = [str(bin_dir)]
        if usr_bin.is_dir():
            parts.append(str(usr_bin))
        env["PATH"] = os.pathsep.join(parts)
    else:
        env["PATH"] = f"{_to_bash_path(bin_dir, bash_exe)}:/usr/bin:/bin"
    env["HOME"] = _to_bash_path(bin_dir.parent / "empty-home", bash_exe)
    env.pop("PUMA_RESEARCH_ROOT", None)
    env.pop("PUMA_APPIUM_URL", None)
    if puma_python is not None:
        env["PUMA_PYTHON"] = _to_bash_path(puma_python, bash_exe)
    else:
        env.pop("PUMA_PYTHON", None)
    return env


class TestMacLaunchHelperStatic(unittest.TestCase):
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


class TestMacLaunchHelperGitBash(unittest.TestCase):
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

    def test_check_only_reports_missing_upstream_puma_with_repair(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(Path(tmp), include_puma=False, healthy_venv=True)
            env = _bash_env(self.bash, layout["bin_dir"])
            proc = subprocess.run(
                [self.bash, _to_bash_path(layout["launch"], self.bash), "--check-only"],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(proc.returncode, 0)
            combined = proc.stdout + "\n" + proc.stderr
            self.assertIn("Upstream puma/ checkout is missing", combined)
            self.assertIn(PINNED_PUMA_COMMIT, combined)
            self.assertIn("Repair:", combined)

    def test_check_only_reports_wrong_puma_commit_without_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_head = "0123456789abcdef0123456789abcdef01234567"
            layout = _make_synthetic_layout(Path(tmp), include_puma=True, puma_head=bad_head, healthy_venv=True)
            env = _bash_env(self.bash, layout["bin_dir"])
            proc = subprocess.run(
                [self.bash, _to_bash_path(layout["launch"], self.bash), "--check-only"],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertNotEqual(proc.returncode, 0)
            combined = proc.stdout + "\n" + proc.stderr
            self.assertIn("commit mismatch", combined)
            self.assertIn(bad_head, combined)
            self.assertIn(PINNED_PUMA_COMMIT, combined)
            self.assertIn("intact", combined)

    def test_check_only_passes_with_synthetic_layout_and_broken_puma_python_env(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(
                Path(tmp),
                include_puma=True,
                healthy_venv=True,
                broken_puma_python=True,
            )
            env = _bash_env(self.bash, layout["bin_dir"], puma_python=layout["broken_python"])
            proc = subprocess.run(
                [self.bash, _to_bash_path(layout["command"], self.bash), "--check-only"],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
            self.assertIn("0.9.0-rc.3", proc.stdout)
            self.assertIn("repo .venv", proc.stdout)
            self.assertIn(PINNED_PUMA_COMMIT, proc.stdout)
            self.assertIn("Appium is not reachable", proc.stdout)
            self.assertIn("Rollback to RC2", proc.stdout)
            self.assertIn("Preflight passed (--check-only)", proc.stdout)

    def test_import_rc2_copies_without_modifying_rc2_and_refuses_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            layout = _make_synthetic_layout(Path(tmp), include_puma=True, healthy_venv=True)
            rc2 = layout["parent"] / "canvas-rc2-data"
            rc3 = layout["parent"] / "canvas-rc3-data"
            _write_lf(rc2 / "sentinel.txt", "rc2-original\n")
            _write_lf(rc2 / "sub" / "nested.txt", "nested-value\n")
            env = _bash_env(self.bash, layout["bin_dir"])

            # Check-only must NOT copy or create RC3 dir.
            proc_chk = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(layout["launch"], self.bash),
                    "--check-only",
                    "--import-rc2-data",
                    _to_bash_path(rc2, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc_chk.returncode, 0, f"stdout={proc_chk.stdout}\nstderr={proc_chk.stderr}")
            self.assertFalse(rc3.exists(), "--check-only must not create RC3 data directory")

            # Launch path with stub python copies RC2 into empty RC3 without modifying RC2.
            proc_run = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(layout["launch"], self.bash),
                    "--no-browser",
                    "--import-rc2-data",
                    _to_bash_path(rc2, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc_run.returncode, 0, f"stdout={proc_run.stdout}\nstderr={proc_run.stderr}")
            self.assertEqual((rc3 / "sentinel.txt").read_text(encoding="utf-8"), "rc2-original\n")
            self.assertEqual((rc3 / "sub" / "nested.txt").read_text(encoding="utf-8"), "nested-value\n")
            self.assertEqual((rc2 / "sentinel.txt").read_text(encoding="utf-8"), "rc2-original\n")

            # Subsequent import must refuse to overwrite populated RC3 directory.
            _write_lf(rc3 / "sentinel.txt", "rc3-edited\n")
            proc_skip = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(layout["launch"], self.bash),
                    "--check-only",
                    "--import-rc2-data",
                    _to_bash_path(rc2, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(proc_skip.returncode, 0, f"stdout={proc_skip.stdout}\nstderr={proc_skip.stderr}")
            self.assertIn("refusing to overwrite", proc_skip.stdout)
            self.assertEqual((rc3 / "sentinel.txt").read_text(encoding="utf-8"), "rc3-edited\n")
            self.assertEqual((rc2 / "sentinel.txt").read_text(encoding="utf-8"), "rc2-original\n")


if __name__ == "__main__":
    unittest.main()
