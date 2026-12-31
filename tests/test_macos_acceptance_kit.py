"""Tests for the macOS acceptance kit scripts and archive builder.

NOTE ON EXECUTION ENVIRONMENT:
Shell-execution tests run in Git Bash (MSYS2 POSIX shell) on Windows, NOT on
physical Apple Silicon macOS. Physical macOS execution with a trusted iPhone,
Xcode, Appium XCUITest, and WebDriverAgent remains required for hardware
qualification.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
MAC_KIT_DIR = REPO_ROOT / "scripts" / "mac_acceptance"
BUILDER_PATH = REPO_ROOT / "scripts" / "build-mac-acceptance-kit.py"

COMMAND_SCRIPTS: tuple[str, ...] = (
    "Start.command",
    "01-Diagnose.command",
    "02-Provision.command",
    "03-Test-Native-PUMA.command",
    "04-Test-Canvas.command",
    "05-Export-Evidence.command",
)


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_mac_acceptance_kit", BUILDER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _find_git_bash() -> str | None:
    if os.name == "nt":
        cand = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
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


def _no_python_env(bash_exe: str) -> dict[str, str]:
    """Return an environment whose PATH exposes POSIX coreutils without Python."""
    env = dict(os.environ)
    if os.name == "nt" and "git" in bash_exe.lower():
        git_root = Path(bash_exe).resolve().parents[1]
        usr_bin = git_root / "usr" / "bin"
        env["PATH"] = str(usr_bin)
    else:
        env["PATH"] = "/usr/bin:/bin"
    env.pop("PYTHONPATH", None)
    env["PUMA_MAP_OFFLINE"] = "1"
    env["PUMA_RUN_PHYSICAL_ACCEPTANCE"] = "0"
    return env


def _verify_sha256sums_file(sums_path: Path, base_dir: Path) -> None:
    lines = [ln for ln in sums_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert lines, "SHA256SUMS.txt is empty"
    for line in lines:
        expected, rel = line.split("  ", 1)
        target = base_dir / Path(*rel.split("/"))
        assert target.is_file(), f"Missing checksum target: {target}"
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual == expected, f"Checksum mismatch for {rel}: {actual} != {expected}"


def _read_all_shareable_text(shareable_dir: Path) -> str:
    chunks: list[str] = []
    for path in sorted(shareable_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix in {".zip", ".gz", ".tgz"}:
            continue
        chunks.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks)


def _create_synthetic_darwin_bundle(bundle_dir: Path) -> None:
    wheelhouse = bundle_dir / "wheelhouse"
    wheelhouse.mkdir(parents=True, exist_ok=True)
    whl = wheelhouse / "dummy_pkg-1.0.0-py3-none-any.whl"
    whl_bytes = b"PK\x05\x06" + (b"\x00" * 18)
    whl.write_bytes(whl_bytes)
    lock_file = bundle_dir / "requirements-canvas-native-darwin-arm64-py312.lock"
    lock_bytes = b"dummy-pkg==1.0.0\n"
    lock_file.write_bytes(lock_bytes)
    manifest = {
        "schema_version": "canvas.offline-bundle/1",
        "lock_file": lock_file.name,
        "wheelhouse_dir": "wheelhouse",
        "files": [
            {
                "path": lock_file.name,
                "size_bytes": len(lock_bytes),
                "sha256": hashlib.sha256(lock_bytes).hexdigest(),
                "role": "lock",
            },
            {
                "path": f"wheelhouse/{whl.name}",
                "size_bytes": len(whl_bytes),
                "sha256": hashlib.sha256(whl_bytes).hexdigest(),
                "role": "wheel",
            },
        ],
    }
    (bundle_dir / "bundle-manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


class TestStaticRulesAndReadme(unittest.TestCase):
    def test_scripts_lf_and_safety_invariants(self) -> None:
        forbidden_patterns = (
            r"\bsudo\b",
            r"--trusted-host",
            r"--break-system-packages",
            r"SYSTEM_VERSION_COMPAT=",
            r"\bxattr\s+-cr\b",
            r"\bspctl\b",
            r"\bcsrutil\b",
            r"\bcurl\b[^\n]*(?:\s-k\b|--insecure)",
            r"\bprintenv\b",
            r"\bdeclare\s+-A\b",
            r"\bmapfile\b",
            r"\breadarray\b",
            r"\$\{[A-Za-z0-9_]+,,\}",
            r"\$\{[A-Za-z0-9_]+\^\^\}",
        )
        for name in COMMAND_SCRIPTS:
            path = MAC_KIT_DIR / name
            self.assertTrue(path.is_file(), f"Missing {path}")
            raw = path.read_bytes()
            self.assertNotIn(b"\r", raw, f"CR byte found in {name}")
            text = raw.decode("utf-8")
            self.assertTrue(text.startswith("#!/usr/bin/env bash\n"), f"Bad shebang in {name}")
            self.assertIn("set -euo pipefail", text, f"Missing strict mode in {name}")
            non_comment = "\n".join(
                ln for ln in text.splitlines() if not ln.lstrip().startswith("#")
            )
            for pat in forbidden_patterns:
                self.assertIsNone(re.search(pat, non_comment), f"Forbidden pattern {pat!r} matched in {name}")

    def test_readme_writing_standards(self) -> None:
        readme = (MAC_KIT_DIR / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("\u2014", readme, "Em dash found in README.md")
        for bad in (r"\be\.g\.", r"\bi\.e\.", r"\betc\.", r"\b192\.168\.", r"\b10\.\d+\.\d+\.\d+"):
            self.assertIsNone(re.search(bad, readme), f"Disallowed token {bad!r} in README.md")
        for contraction in (r"\bdon't\b", r"\bcan't\b", r"\bwon't\b", r"\bisn't\b", r"\bit's\b", r"\bdoesn't\b"):
            self.assertIsNone(
                re.search(contraction, readme, flags=re.IGNORECASE),
                f"Contraction {contraction!r} in README.md",
            )

    def test_execution_scopes_match_ios_smoke_contract(self) -> None:
        smoke_src = (REPO_ROOT / "puma_canvas" / "ios_smoke.py").read_text(encoding="utf-8")
        self.assertIn('"native_puma"', smoke_src)
        self.assertIn('"canvas_local"', smoke_src)
        s03 = (MAC_KIT_DIR / "03-Test-Native-PUMA.command").read_text(encoding="utf-8")
        s04 = (MAC_KIT_DIR / "04-Test-Canvas.command").read_text(encoding="utf-8")
        self.assertIn('--execution-scope "native_puma"', s03)
        self.assertIn('--execution-scope "canvas_local"', s04)


class TestKitBuilderAndVerifier(unittest.TestCase):
    def test_build_extract_and_verify_without_and_with_bundle(self) -> None:
        builder = _load_builder()
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out_plain = tmp_path / "out-plain"
            res = builder.build_kit(repo_root=REPO_ROOT, output_dir=out_plain)
            zip_path = Path(res["zip_path"])
            sha_path = Path(res["sha256_path"])
            self.assertTrue(zip_path.is_file())
            self.assertTrue(sha_path.is_file())
            self.assertTrue(res["verification"]["valid"])
            self.assertEqual(sha_path.read_text(encoding="utf-8").split()[0], res["zip_sha256"])

            # Verify POSIX modes, create_system=3, and zero CR inside scripts.
            with zipfile.ZipFile(zip_path, "r") as zf:
                root_folder = "PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4"
                for zi in zf.infolist():
                    self.assertEqual(zi.create_system, 3, f"Bad create_system for {zi.filename}")
                    mode = (zi.external_attr >> 16) & 0o777
                    if zi.filename.endswith((".command", ".sh")):
                        self.assertEqual(mode, 0o755, f"Expected 0755 for {zi.filename}, got {oct(mode)}")
                        self.assertNotIn(b"\r", zf.read(zi.filename), f"CR in {zi.filename}")
                    else:
                        self.assertEqual(mode, 0o644, f"Expected 0644 for {zi.filename}, got {oct(mode)}")
                manifest = json.loads(zf.read(f"{root_folder}/manifest.json").decode("utf-8"))
                self.assertEqual(manifest["schema_version"], "canvas.mac-acceptance-kit/1")
                self.assertFalse(manifest["darwin_bundle_included"])

            extract_dir = tmp_path / "extracted"
            with zipfile.ZipFile(zip_path, "r") as zf:
                zf.extractall(extract_dir)
            kit_root = extract_dir / "PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4"
            _verify_sha256sums_file(kit_root / "SHA256SUMS.txt", kit_root)

            # Build with synthetic darwin-arm64-bundle.
            syn_bundle = tmp_path / "darwin-arm64-bundle"
            _create_synthetic_darwin_bundle(syn_bundle)
            out_bundled = tmp_path / "out-bundled"
            res_b = builder.build_kit(
                repo_root=REPO_ROOT,
                output_dir=out_bundled,
                darwin_bundle_dir=syn_bundle,
                require_optional_modules=True,
            )
            self.assertTrue(res_b["darwin_bundle_included"])
            self.assertEqual(res_b["missing_optional_modules"], [])
            self.assertTrue(res_b["verification"]["valid"])

            # Verify --verify catches tampered script mode and CRLF.
            bad_zip = tmp_path / "tampered.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zi = zipfile.ZipInfo("PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4/Start.command")
                zi.create_system = 3
                zi.external_attr = (0o100644) << 16
                zf.writestr(zi, b"#!/usr/bin/env bash\r\necho hi\r\n")
            bad_report = builder.verify_kit(bad_zip)
            self.assertFalse(bad_report["valid"])
            joined = " ".join(bad_report["errors"])
            self.assertIn("0o755", joined)
            self.assertIn("CR", joined)


class TestGitBashExecution(unittest.TestCase):
    """Real bash execution checks run under Git Bash (MSYS2 POSIX shell, NOT macOS)."""

    def setUp(self) -> None:
        self.bash = _find_git_bash()
        if not self.bash:
            self.skipTest("Git Bash not installed on this host.")
        builder = _load_builder()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        out_dir = self.tmp_path / "dist"
        res = builder.build_kit(repo_root=REPO_ROOT, output_dir=out_dir)
        extract_dir = self.tmp_path / "kit extract"
        with zipfile.ZipFile(res["zip_path"], "r") as zf:
            zf.extractall(extract_dir)
        self.kit_root = extract_dir / "PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_bash_syntax_all_command_scripts(self) -> None:
        for name in COMMAND_SCRIPTS:
            script_posix = _to_bash_path(self.kit_root / name, self.bash)
            proc = subprocess.run(
                [self.bash, "-n", script_posix],
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {name}: {proc.stderr}")

    def test_stage01_diagnose_no_python_with_spaces_and_unicode(self) -> None:
        state_dir = self.tmp_path / "evidence café test"
        env = _no_python_env(self.bash)
        proc = subprocess.run(
            [
                self.bash,
                _to_bash_path(self.kit_root / "01-Diagnose.command", self.bash),
                "--non-interactive",
                "--kit-state-dir",
                _to_bash_path(state_dir, self.bash),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        host_json = state_dir / "raw" / "01-host-diag.json"
        host_log = state_dir / "raw" / "01-host-diag.log"
        self.assertTrue(host_json.is_file())
        self.assertTrue(host_log.is_file())
        payload = json.loads(host_json.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema_version"], "canvas.mac-host-diag/1")
        self.assertTrue(payload["captured_without_python"])
        self.assertEqual(payload["selected_diag_python"], "")
        self.assertFalse((state_dir / "raw" / "01-macos-diag.json").exists())
        self.assertIn("01-Diagnose\tpassed\t0", (state_dir / "raw" / "run-state.tsv").read_text(encoding="utf-8"))

    def test_start_stops_after_stage02_failure_and_auto_exports_without_python(self) -> None:
        state_dir = self.tmp_path / "fail flow state"
        env = _no_python_env(self.bash)
        proc = subprocess.run(
            [
                self.bash,
                _to_bash_path(self.kit_root / "Start.command", self.bash),
                "--non-interactive",
                "--yes",
                "--kit-state-dir",
                _to_bash_path(state_dir, self.bash),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=45,
        )
        self.assertNotEqual(proc.returncode, 0, "Expected non-zero exit when Stage 02 fails on non-Darwin.")
        combined = proc.stdout + "\n" + proc.stderr
        self.assertIn("Failed stage:", combined)
        self.assertIn("02-Provision", combined)
        self.assertIn("Next action:", combined)
        self.assertIn("Output location:", combined)

        # Dependent stages 03 and 04 must NOT have executed.
        self.assertFalse((state_dir / "raw" / "03-native-outcome.json").exists())
        self.assertFalse((state_dir / "raw" / "04-canvas-outcome.json").exists())

        # Stage 05 must have run automatically without Python and emitted valid shareable artifacts.
        share_dir = state_dir / "shareable"
        summary = share_dir / "SUMMARY.md"
        report_path = share_dir / "evidence_report.json"
        sums_path = share_dir / "SHA256SUMS.txt"
        self.assertTrue(summary.is_file())
        self.assertTrue(report_path.is_file())
        self.assertTrue(sums_path.is_file())

        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["schema_version"], "canvas.mac-acceptance-evidence/1")
        self.assertFalse(report["python_used"])
        self.assertTrue(report["raw_excluded"])
        self.assertEqual(report["failed_stage"], "02-Provision")
        self.assertEqual(report["overall_status"], "failed")
        _verify_sha256sums_file(sums_path, share_dir)

    def test_stage05_pure_posix_redaction_and_raw_isolation(self) -> None:
        state_dir = self.tmp_path / "redact test"
        raw_dir = state_dir / "raw"
        raw_dir.mkdir(parents=True)
        sha64 = "deadbeefcafe00112233445566778899deadbeefcafe00112233445566778899"
        seeded_secrets = [
            "00008110-001A2B3C4D5E6F78",
            "0123456789abcdef0123456789abcdef01234567",
            "356789012345678",
            "super_secret_token_987654321",
            "abcXYZ123secret",
            "tok_xyz_999",
            "cs_secret_888",
            "MyPlainPassword!42",
            "key_secret_777",
            "sess_secret_666",
            "topsecret",
            "/Users/alice/Documents/case1",
            "/home/alice/.local/share/test",
            r"C:\Users\alice\Desktop\evidence.txt",
            "192.168.1.42",
            "10.0.0.15",
            "172.16.4.9",
            "AB12CD34EF",
            "Jane Example",
        ]
        seeded_text = "\n".join(
            [
                "modern_udid=00008110-001A2B3C4D5E6F78",
                "legacy_udid=0123456789abcdef0123456789abcdef01234567",
                "imei=356789012345678",
                "Authorization: Bearer super_secret_token_987654321",
                "access_token=abcXYZ123secret",
                "auth_token=tok_xyz_999",
                "client_secret=cs_secret_888",
                "password=MyPlainPassword!42",
                "api_key=key_secret_777",
                "session_id=sess_secret_666",
                "url=https://alice:topsecret@example.invalid/api",
                "mac_path=/Users/alice/Documents/case1",
                "linux_path=/home/alice/.local/share/test",
                r"win_path=C:\Users\alice\Desktop\evidence.txt",
                "lan_a=192.168.1.42 lan_b=10.0.0.15 lan_c=172.16.4.9",
                "doc_ip=192.0.2.10 loopback=127.0.0.1",
                "DEVELOPMENT_TEAM=AB12CD34EF",
                "team_id=AB12CD34EF",
                "OU=AB12CD34EF",
                "Apple Development: Jane Example (AB12CD34EF)",
                f"digest_sha256={sha64}",
                "",
            ]
        )
        (raw_dir / "01-host-diag.log").write_text(seeded_text, encoding="utf-8", newline="\n")
        (raw_dir / "run-state.tsv").write_text(
            "01-Diagnose\tpassed\t0\t2026-12-29T19:00:00Z\ttoken=tok_xyz_999 path=/Users/alice/work\n",
            encoding="utf-8",
            newline="\n",
        )
        # Unallowlisted sensitive screenshot file must NOT be copied into shareable/.
        (raw_dir / "private_capture.png").write_bytes(b"\x89PNG\r\n\x1a\nSECRET")

        env = _no_python_env(self.bash)
        proc = subprocess.run(
            [
                self.bash,
                _to_bash_path(self.kit_root / "05-Export-Evidence.command", self.bash),
                "--non-interactive",
                "--kit-state-dir",
                _to_bash_path(state_dir, self.bash),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")

        share_dir = state_dir / "shareable"
        all_shareable = _read_all_shareable_text(share_dir)
        for secret in seeded_secrets:
            self.assertNotIn(secret, all_shareable, f"Unredacted secret leaked into shareable/: {secret!r}")

        # Verify positive preservation of SHA-256 digest and RFC 5737 / loopback IPs.
        scrubbed_log = (share_dir / "logs" / "01-host-diag.log").read_text(encoding="utf-8")
        self.assertIn(sha64, scrubbed_log)
        self.assertIn("192.0.2.10", scrubbed_log)
        self.assertIn("127.0.0.1", scrubbed_log)
        self.assertIn("<USER_HOME>", scrubbed_log)
        self.assertIn("<DEVICE_ID>", scrubbed_log)
        self.assertIn("<LAN_IP>", scrubbed_log)
        self.assertIn("<TEAM_ID>", scrubbed_log)
        self.assertIn("<SIGNING_IDENTITY>", scrubbed_log)
        self.assertIn("[REDACTED]", scrubbed_log)

        # Raw file must remain untouched and separate.
        self.assertIn("super_secret_token_987654321", (raw_dir / "01-host-diag.log").read_text(encoding="utf-8"))
        self.assertFalse((share_dir / "logs" / "private_capture.png").exists())

        # Verify archive contents exclude raw/ and state/.
        tar_path = share_dir / "PUMA-Canvas-Mac-Evidence-0.9.0-rc.4.tar.gz"
        zip_path = share_dir / "PUMA-Canvas-Mac-Evidence-0.9.0-rc.4.zip"
        if zip_path.is_file():
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
        elif tar_path.is_file():
            with tarfile.open(tar_path, "r:gz") as tf:
                names = tf.getnames()
        else:
            self.fail("Expected shareable archive (.zip or .tar.gz)")
        for name in names:
            self.assertFalse(name.startswith("raw/") or name == "raw", f"raw/ leaked into archive: {name}")
            self.assertFalse(name.startswith("state/") or name == "state", f"state/ leaked into archive: {name}")
            self.assertNotIn("private_capture.png", name)

        _verify_sha256sums_file(share_dir / "SHA256SUMS.txt", share_dir)

    def test_stage03_and_04_resume_without_replay(self) -> None:
        state_dir = self.tmp_path / "resume state"
        marker_dir = state_dir / "state"
        raw_dir = state_dir / "raw"
        marker_dir.mkdir(parents=True)
        raw_dir.mkdir(parents=True)

        sentinel_03 = json.dumps({"status": "passed", "run_marker": "PUMA-NATIVE-PRIOR"}) + "\n"
        (raw_dir / "03-native-outcome.json").write_text(sentinel_03, encoding="utf-8", newline="\n")
        (marker_dir / "03-completed.marker").write_text(
            "stage=03-Test-Native-PUMA\nstatus=passed\nrun_marker=PUMA-NATIVE-PRIOR\n",
            encoding="utf-8",
            newline="\n",
        )
        sentinel_04 = json.dumps({"status": "passed", "run_marker": "PUMA-CANVAS-PRIOR"}) + "\n"
        (raw_dir / "04-canvas-outcome.json").write_text(sentinel_04, encoding="utf-8", newline="\n")
        (marker_dir / "04-completed.marker").write_text(
            "stage=04-Test-Canvas\nstatus=passed\nrun_marker=PUMA-CANVAS-PRIOR\n",
            encoding="utf-8",
            newline="\n",
        )

        env = _no_python_env(self.bash)
        for script_name, outcome_file, sentinel, stage_id in (
            ("03-Test-Native-PUMA.command", "03-native-outcome.json", sentinel_03, "03-Test-Native-PUMA"),
            ("04-Test-Canvas.command", "04-canvas-outcome.json", sentinel_04, "04-Test-Canvas"),
        ):
            proc = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(self.kit_root / script_name, self.bash),
                    "--non-interactive",
                    "--kit-state-dir",
                    _to_bash_path(state_dir, self.bash),
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, f"stderr={proc.stderr}")
            self.assertIn("Skipping replay", proc.stdout)
            self.assertEqual((raw_dir / outcome_file).read_text(encoding="utf-8"), sentinel)
            self.assertIn(
                f"{stage_id}\tskipped_already_completed\t0",
                (raw_dir / "run-state.tsv").read_text(encoding="utf-8"),
            )

    def test_stage04_controller_url_validation_and_omitted_honesty(self) -> None:
        env = _no_python_env(self.bash)
        for bad_url in (
            "http://192.0.2.10:8765",
            "https://user:pass@192.0.2.10:8765",
            "https://169.254.169.254/latest/meta-data",
            "https://0.0.0.0:8765",
            "https://[::]:8765",
            "https://[fe80::1]:8765",
        ):
            state_dir = self.tmp_path / f"ctrl-bad-{abs(hash(bad_url))}"
            proc = subprocess.run(
                [
                    self.bash,
                    _to_bash_path(self.kit_root / "04-Test-Canvas.command", self.bash),
                    "--non-interactive",
                    "--kit-state-dir",
                    _to_bash_path(state_dir, self.bash),
                    "--controller-url",
                    bad_url,
                ],
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertNotEqual(proc.returncode, 0, f"Should reject {bad_url}")
            outcome = json.loads((state_dir / "raw" / "04-canvas-outcome.json").read_text(encoding="utf-8"))
            self.assertEqual(outcome["remote_controller_test"]["status"], "rejected_invalid_url")

        state_omitted = self.tmp_path / "ctrl-omitted"
        proc_ok = subprocess.run(
            [
                self.bash,
                _to_bash_path(self.kit_root / "04-Test-Canvas.command", self.bash),
                "--non-interactive",
                "--kit-state-dir",
                _to_bash_path(state_omitted, self.bash),
            ],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc_ok.returncode, 0, f"stderr={proc_ok.stderr}")
        outcome_ok = json.loads((state_omitted / "raw" / "04-canvas-outcome.json").read_text(encoding="utf-8"))
        self.assertEqual(outcome_ok["status"], "skipped")
        self.assertEqual(outcome_ok["remote_controller_test"]["status"], "not_requested_omitted")
        self.assertFalse(outcome_ok["remote_controller_test"]["controller_supplied"])


if __name__ == "__main__":
    unittest.main()
