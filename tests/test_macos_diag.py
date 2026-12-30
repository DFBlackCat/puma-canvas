"""Tests for read-only macOS environment diagnostics (puma_canvas/macos_diag.py)."""

from __future__ import annotations

import ast
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from puma_canvas import macos_diag

REPO_ROOT = Path(__file__).resolve().parent.parent
DIAG_PATH = REPO_ROOT / "puma_canvas" / "macos_diag.py"

# Baseline modules guaranteed in Python 3.9 standard library (excluding tomllib, etc.).
PY39_ALLOWED_STDLIB = frozenset(
    {
        "__future__",
        "argparse",
        "datetime",
        "getpass",
        "importlib",
        "json",
        "os",
        "pathlib",
        "platform",
        "plistlib",
        "re",
        "shutil",
        "subprocess",
        "sys",
        "typing",
        "uuid",
        "xml",
    }
)


def _assert_invariants(tc: unittest.TestCase, report: dict) -> None:
    tc.assertEqual(report["schema_version"], "canvas.macos-diag/1")
    tc.assertIn(report["diagnosis_category"], macos_diag.DIAGNOSIS_CATEGORIES)
    tc.assertIs(report["managed_interpreter_success_is_recovery_only"], True)
    tc.assertIs(report["fg018_closed"], False)
    tc.assertIs(report["os_version_spoofed"], False)
    tc.assertIs(report["tls_verification_weakened"], False)
    tc.assertIs(report["full_env_dumped"], False)


def _make_probe_payload(
    *,
    executable: str,
    version: str,
    version_info: list[int],
    mac_ver_release: str,
    system: str = "Darwin",
    architecture: str = "arm64",
    real_path: str | None = None,
    ensurepip_ok: bool = True,
    ensurepip_error: str | None = None,
    pip_ok: bool = True,
    pip_error: str | None = None,
    packaging_status: str = "ok",
    packaging_error_type: str | None = None,
    packaging_error: str | None = None,
    truststore_status: str = "ok",
    truststore_source: str = "pip._vendor.truststore",
    truststore_error_type: str | None = None,
    truststore_error: str | None = None,
    pumapy_installed: bool = True,
    pumapy_version: str | None = "7.1.0",
    ios_importable: bool = True,
    ios_error: str | None = None,
) -> dict:
    return {
        "executable": executable,
        "real_path": real_path or executable,
        "version": version,
        "sys_version": f"{version} (fake)",
        "version_info": version_info,
        "architecture": architecture,
        "system": system,
        "release": "24.3.0" if system == "Darwin" else "11",
        "mac_ver": [mac_ver_release, ["", "", ""], architecture if system == "Darwin" else ""],
        "mac_ver_error_type": None,
        "mac_ver_error": None,
        "ensurepip": {
            "importable": ensurepip_ok,
            "version": "24.3.1" if ensurepip_ok else None,
            "error_type": None if ensurepip_ok else "ValueError",
            "error": ensurepip_error,
        },
        "pip": {
            "importable": pip_ok,
            "version": "24.3.1" if pip_ok else None,
            "error_type": None if pip_ok else "RuntimeError",
            "error": pip_error,
        },
        "packaging_tags": {
            "status": packaging_status,
            "sample_tags": ["macosx_15_0_arm64"] if packaging_status == "ok" else [],
            "error_type": packaging_error_type,
            "error": packaging_error,
        },
        "truststore": {
            "status": truststore_status,
            "source": truststore_source,
            "error_type": truststore_error_type,
            "error": truststore_error,
            "probes": {
                truststore_source: {
                    "status": truststore_status,
                    "error_type": truststore_error_type,
                    "error": truststore_error,
                }
            },
        },
        "pumapy": {
            "installed": pumapy_installed,
            "version": pumapy_version if pumapy_installed else None,
            "metadata_error_type": None,
            "metadata_error": None,
            "ios_module": "puma.apps.ios",
            "ios_importable": ios_importable,
            "ios_error_type": None if ios_importable else "ModuleNotFoundError",
            "ios_error": ios_error if not ios_importable else None,
        },
    }


def _make_fake_runner(
    *,
    sw_vers_rc: int = 0,
    sw_vers_out: str = "15.3\n",
    sw_vers_err: str = "",
    uname_m: str = "arm64\n",
    probes: dict[str, dict | Exception],
    ensurepip_cli: dict[str, tuple[int, str, str] | Exception] | None = None,
    pip_cli: dict[str, tuple[int, str, str] | Exception] | None = None,
) -> macos_diag.RunnerFn:
    ep_map = ensurepip_cli or {}
    pip_map = pip_cli or {}

    def runner(cmd: list[str], timeout_s: float) -> tuple[int, str, str]:
        if cmd == ["sw_vers", "-productVersion"]:
            return sw_vers_rc, sw_vers_out, sw_vers_err
        if cmd == ["uname", "-m"]:
            return 0, uname_m, ""
        exe = cmd[0]
        if "-c" in cmd:
            outcome = probes[exe]
            if isinstance(outcome, Exception):
                raise outcome
            return 0, json.dumps(outcome), ""
        if cmd[1:4] == ["-I", "-m", "ensurepip"]:
            if exe in ep_map:
                ep_outcome = ep_map[exe]
                if isinstance(ep_outcome, Exception):
                    raise ep_outcome
                return ep_outcome
            return 0, "pip 24.3.1\n", ""
        if cmd[1:4] == ["-I", "-m", "pip"]:
            if exe in pip_map:
                pip_outcome = pip_map[exe]
                if isinstance(pip_outcome, Exception):
                    raise pip_outcome
                return pip_outcome
            return 0, f"pip 24.3.1 from {exe}\n", ""
        return 127, "", f"unexpected command: {cmd}"

    return runner


class TestPython39AstAndStdlibCompliance(unittest.TestCase):
    def _check_source_py39(
        self,
        source: str,
        label: str,
        allowed_imports: frozenset[str] = PY39_ALLOWED_STDLIB,
    ) -> None:
        tree = ast.parse(source, filename=label)

        # Ensure `from __future__ import annotations` is present in module source.
        if label == "macos_diag.py":
            has_future_annotations = any(
                isinstance(node, ast.ImportFrom)
                and node.module == "__future__"
                and any(alias.name == "annotations" for alias in node.names)
                for node in tree.body
            )
            self.assertTrue(has_future_annotations, "Missing `from __future__ import annotations`")

        # Collect annotation node ids so we only flag runtime `|` unions outside annotations.
        annotation_nodes: set[int] = set()

        def _mark_subtree(node: ast.AST | None) -> None:
            if node is None:
                return
            for sub in ast.walk(node):
                annotation_nodes.add(id(sub))

        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                _mark_subtree(node.returns)
                for arg in (
                    list(node.args.posonlyargs)
                    + list(node.args.args)
                    + list(node.args.kwonlyargs)
                ):
                    _mark_subtree(arg.annotation)
                if node.args.vararg:
                    _mark_subtree(node.args.vararg.annotation)
                if node.args.kwarg:
                    _mark_subtree(node.args.kwarg.annotation)
            elif isinstance(node, ast.AnnAssign):
                _mark_subtree(node.annotation)

        match_cls = getattr(ast, "Match", None)
        for node in ast.walk(tree):
            if match_cls is not None:
                self.assertNotIsInstance(node, match_cls, f"match/case forbidden in {label}")
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    self.assertIn(top, allowed_imports, f"Non-3.9/non-stdlib import {alias.name!r} in {label}")
                    self.assertNotEqual(top, "tomllib", f"tomllib forbidden in {label}")
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    top = node.module.split(".")[0]
                    self.assertIn(top, allowed_imports, f"Non-3.9/non-stdlib import {node.module!r} in {label}")
                    self.assertNotEqual(top, "tomllib", f"tomllib forbidden in {label}")
            elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
                self.assertIn(
                    id(node),
                    annotation_nodes,
                    f"Runtime `|` operator forbidden outside annotations in {label} (line {node.lineno})",
                )

    def test_module_and_probe_script_are_pure_py39_stdlib(self) -> None:
        source = DIAG_PATH.read_text(encoding="utf-8")
        self._check_source_py39(source, "macos_diag.py")
        probe_allowed = PY39_ALLOWED_STDLIB | frozenset({"ensurepip", "pip", "packaging"})
        self._check_source_py39(
            macos_diag._INTERPRETER_PROBE_SCRIPT,
            "_INTERPRETER_PROBE_SCRIPT",
            allowed_imports=probe_allowed,
        )


class TestMacosDiagScenarios(unittest.TestCase):
    def test_blank_sw_vers_and_mac_ver_diagnosed_as_metadata_missing(self) -> None:
        exe = "/opt/homebrew/bin/python3.12"
        payload = _make_probe_payload(
            executable=exe,
            version="3.12.16",
            version_info=[3, 12, 16],
            mac_ver_release="",
            packaging_status="value_error",
            packaging_error_type="ValueError",
            packaging_error="invalid literal for int() with base 10: ''",
            truststore_status="value_error",
            truststore_error_type="ValueError",
            truststore_error="invalid literal for int() with base 10: ''",
        )
        runner = _make_fake_runner(sw_vers_out="\n", probes={exe: payload})
        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=lambda _p: {
                "ProductVersion": "15.3",
                "ProductUserVisibleVersion": "15.3",
                "ProductBuildVersion": "24D60",
            },
            env_override={},
            interpreters=[exe],
            os_system_override="Darwin",
            arch_override="arm64",
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "metadata_missing")
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("sw_vers_missing", codes)
        self.assertIn("mac_ver_empty", codes)
        self.assertEqual(report["interpreters"][0]["mac_ver_parsed"]["error_type"], "ValueError")

    def test_missing_plist_product_version_diagnosed_as_metadata_missing(self) -> None:
        exe = "/opt/homebrew/bin/python3.12"
        payload = _make_probe_payload(
            executable=exe,
            version="3.12.6",
            version_info=[3, 12, 6],
            mac_ver_release="15.3",
        )
        runner = _make_fake_runner(sw_vers_out="15.3\n", probes={exe: payload})
        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=lambda _p: {"ProductVersion": "", "ProductBuildVersion": "24D60"},
            env_override={},
            interpreters=[exe],
            os_system_override="Darwin",
            arch_override="arm64",
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "metadata_missing")
        self.assertEqual(report["system_version_plist"]["status"], "missing")

    def test_plist_permission_error_handled_gracefully(self) -> None:
        exe = "/opt/homebrew/bin/python3.12"
        payload = _make_probe_payload(
            executable=exe,
            version="3.12.6",
            version_info=[3, 12, 6],
            mac_ver_release="15.3",
        )
        runner = _make_fake_runner(sw_vers_out="15.3\n", probes={exe: payload})

        def denied(_path: str) -> dict:
            raise PermissionError("Operation not permitted")

        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=denied,
            env_override={},
            interpreters=[exe],
            os_system_override="Darwin",
            arch_override="arm64",
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "metadata_missing")
        self.assertEqual(report["system_version_plist"]["status"], "permission_denied")

    def test_malformed_version_string_diagnosed_as_metadata_malformed(self) -> None:
        exe = "/opt/homebrew/bin/python3.12"
        payload = _make_probe_payload(
            executable=exe,
            version="3.12.16",
            version_info=[3, 12, 16],
            mac_ver_release="abc..1",
            packaging_status="value_error",
            packaging_error_type="ValueError",
            packaging_error="invalid literal for int() with base 10: 'abc'",
        )
        runner = _make_fake_runner(sw_vers_out="abc..1\n", probes={exe: payload})
        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=lambda _p: {
                "ProductVersion": "abc..1",
                "ProductUserVisibleVersion": "abc..1",
                "ProductBuildVersion": "24D60",
            },
            env_override={},
            interpreters=[exe],
            os_system_override="Darwin",
            arch_override="arm64",
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "metadata_malformed")
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("sw_vers_malformed", codes)
        self.assertIn("system_version_plist_malformed", codes)
        self.assertIn("mac_ver_malformed", codes)

    def test_conflicting_sw_vers_and_plist_with_system_version_compat_no_env_leak(self) -> None:
        exe = "/opt/homebrew/bin/python3.12"
        secret_sentinel = "SUPER_SECRET_UNRELATED_VALUE_9981"
        payload = _make_probe_payload(
            executable=exe,
            version="3.12.6",
            version_info=[3, 12, 6],
            mac_ver_release="10.16",
        )
        runner = _make_fake_runner(sw_vers_out="10.16\n", probes={exe: payload})
        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=lambda _p: {
                "ProductVersion": "26.2",
                "ProductUserVisibleVersion": "26.2",
                "ProductBuildVersion": "25C50",
                "UnexpectedSecretPlistKey": "PLIST_EXTRA_KEY_SENTINEL",
            },
            env_override={
                "SYSTEM_VERSION_COMPAT": "1",
                "AWS_SECRET_ACCESS_KEY": secret_sentinel,
                "GITHUB_TOKEN": "ghp_" + "a" * 32,
                "UNRELATED_FLAG": "must_not_appear",
            },
            interpreters=[exe],
            os_system_override="Darwin",
            arch_override="arm64",
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "metadata_conflict")
        self.assertEqual(
            report["system_version_compat"],
            {"present": True, "value": "1", "observation_mode": "read_only"},
        )
        serialized = json.dumps(report)
        self.assertNotIn(secret_sentinel, serialized)
        self.assertNotIn("AWS_SECRET_ACCESS_KEY", serialized)
        self.assertNotIn("GITHUB_TOKEN", serialized)
        self.assertNotIn("UNRELATED_FLAG", serialized)
        self.assertNotIn("PLIST_EXTRA_KEY_SENTINEL", serialized)
        self.assertNotIn("UnexpectedSecretPlistKey", serialized)
        self.assertEqual(
            set(report["system_version_plist"]["fields"].keys()),
            {"ProductVersion", "ProductUserVisibleVersion", "ProductBuildVersion"},
        )

    def test_multi_interpreter_split_recovery_only(self) -> None:
        sys_py = "/usr/bin/python3"
        brew_py = "/opt/homebrew/bin/python3.12"
        uv_py = "/Users/alice/.local/share/uv/python/cpython-3.12.6/bin/python3.12"

        probes = {
            sys_py: _make_probe_payload(
                executable=sys_py,
                version="3.9.6",
                version_info=[3, 9, 6],
                mac_ver_release="15.3",
                pumapy_installed=True,
                pumapy_version="6.9.0",
                ios_importable=False,
                ios_error="No module named 'puma.apps.ios'",
            ),
            brew_py: _make_probe_payload(
                executable=brew_py,
                version="3.12.16",
                version_info=[3, 12, 16],
                mac_ver_release="",
                ensurepip_ok=False,
                ensurepip_error="ValueError: invalid literal for int() with base 10: ''",
                packaging_status="value_error",
                packaging_error_type="ValueError",
                packaging_error="invalid literal for int() with base 10: ''",
                truststore_status="value_error",
                truststore_error_type="ValueError",
                truststore_error="invalid literal for int() with base 10: ''",
                pumapy_installed=False,
                pumapy_version=None,
                ios_importable=False,
            ),
            uv_py: _make_probe_payload(
                executable=uv_py,
                version="3.12.6",
                version_info=[3, 12, 6],
                mac_ver_release="15.3",
                ensurepip_ok=True,
                pip_ok=True,
                packaging_status="ok",
                truststore_status="ok",
                pumapy_installed=True,
                pumapy_version="7.1.0",
                ios_importable=True,
            ),
        }
        runner = _make_fake_runner(
            sw_vers_out="15.3\n",
            probes=probes,
            ensurepip_cli={brew_py: (1, "", "ValueError: invalid literal for int() with base 10: ''")},
        )
        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=lambda _p: {
                "ProductVersion": "15.3",
                "ProductUserVisibleVersion": "15.3",
                "ProductBuildVersion": "24D60",
            },
            env_override={},
            interpreters=[sys_py, brew_py, uv_py],
            os_system_override="Darwin",
            arch_override="arm64",
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "interpreter_specific_failure")
        self.assertEqual(report["healthy_interpreters"], [uv_py])

        sys_findings = [f for f in report["findings"] if f["interpreter"] == sys_py]
        self.assertTrue(any(f["category"] == "package_incompatibility" for f in sys_findings))

        brew_findings = [f for f in report["findings"] if f["interpreter"] == brew_py]
        self.assertTrue(any(f["code"] == "ensurepip_failed" and f["category"] == "interpreter_specific_failure" for f in brew_findings))
        self.assertTrue(any(f["code"] == "packaging_tags_failed" and f["category"] == "interpreter_specific_failure" for f in brew_findings))
        self.assertTrue(any(f["code"] == "truststore_probe_failed" and f["category"] == "interpreter_specific_failure" for f in brew_findings))

    def test_healthy_darwin_with_system_python_alias_dedup(self) -> None:
        alias_a = "/opt/homebrew/bin/python3"
        alias_b = "/opt/homebrew/Cellar/python@3.12/3.12.6/bin/python3.12"
        sys_py = "/usr/bin/python3"

        real_map = {
            alias_a: alias_b,
            alias_b: alias_b,
            sys_py: sys_py,
        }
        probes = {
            alias_a: _make_probe_payload(
                executable=alias_a,
                real_path=alias_b,
                version="3.12.6",
                version_info=[3, 12, 6],
                mac_ver_release="15.3",
                pumapy_installed=True,
                pumapy_version="7.1.0",
                ios_importable=True,
            ),
            sys_py: _make_probe_payload(
                executable=sys_py,
                real_path=sys_py,
                version="3.9.6",
                version_info=[3, 9, 6],
                mac_ver_release="15.3",
                pumapy_installed=True,
                pumapy_version="6.9.0",
                ios_importable=False,
            ),
        }
        runner = _make_fake_runner(sw_vers_out="15.3\n", probes=probes)
        with mock.patch.object(macos_diag.os.path, "realpath", side_effect=lambda p: real_map.get(p, p)):
            report = macos_diag.diagnose_macos_environment(
                runner=runner,
                plist_reader=lambda _p: {
                    "ProductVersion": "15.3",
                    "ProductUserVisibleVersion": "15.3",
                    "ProductBuildVersion": "24D60",
                },
                env_override={},
                interpreters=[alias_a, alias_b, sys_py],
                os_system_override="Darwin",
                arch_override="arm64",
            )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "healthy")
        self.assertEqual(len(report["interpreters"]), 2)
        self.assertEqual(report["interpreters"][0]["observed_paths"], [alias_a, alias_b])
        self.assertEqual(report["healthy_interpreters"], [alias_a])

    def test_timeout_on_hung_interpreter_probe_does_not_abort_peers(self) -> None:
        hung_py = "/opt/homebrew/bin/python3.12"
        ok_py = "/Users/alice/uv/python3.12"
        probes: dict[str, dict | Exception] = {
            hung_py: subprocess.TimeoutExpired(cmd=[hung_py, "-I"], timeout=2.0),
            ok_py: _make_probe_payload(
                executable=ok_py,
                version="3.12.6",
                version_info=[3, 12, 6],
                mac_ver_release="15.3",
            ),
        }
        runner = _make_fake_runner(sw_vers_out="15.3\n", probes=probes)
        report = macos_diag.diagnose_macos_environment(
            runner=runner,
            plist_reader=lambda _p: {
                "ProductVersion": "15.3",
                "ProductUserVisibleVersion": "15.3",
                "ProductBuildVersion": "24D60",
            },
            env_override={},
            interpreters=[hung_py, ok_py],
            os_system_override="Darwin",
            arch_override="arm64",
            timeout_s=2.0,
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "unconfirmed_root_cause")
        hung_entry = report["interpreters"][0]
        self.assertEqual(hung_entry["probe_status"], "timeout")
        self.assertTrue(hung_entry["probe_timed_out"])
        self.assertEqual(hung_entry["ensurepip"]["status"], "skipped_after_probe_timeout")
        self.assertTrue(report["interpreters"][1]["is_healthy"])

    def test_non_darwin_live_run_reports_unconfirmed_root_cause(self) -> None:
        if sys.platform == "darwin":
            self.skipTest("Non-Darwin live check applies on Windows/Linux hosts")
        report = macos_diag.diagnose_macos_environment(
            interpreters=[sys.executable],
            timeout_s=8.0,
        )
        _assert_invariants(self, report)
        self.assertEqual(report["diagnosis_category"], "unconfirmed_root_cause")
        self.assertEqual(report["sw_vers"]["status"], "not_applicable")
        self.assertEqual(report["system_version_plist"]["status"], "not_applicable")
        self.assertEqual(len(report["interpreters"]), 1)
        self.assertEqual(report["interpreters"][0]["probe_status"], "ok")

    def test_sanitise_diag_report_scrubs_homes_usernames_and_tokens(self) -> None:
        raw = {
            "schema_version": "canvas.macos-diag/1",
            "diagnosis_category": "unconfirmed_root_cause",
            "path_mac": "/Users/jdoe/.local/share/uv/python/3.12/bin/python3",
            "path_win": r"C:\Users\jdoe\AppData\Local\Programs\Python\python.exe",
            "path_linux": "/home/bobsmith/venv/bin/python",
            "note": "Owner jdoe hit error with bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abcdefghijkl.mnopqrstuvwx and ghp_1234567890abcdef1234567890",
            "url": "https://jdoe:supersecretpass@internal.example.invalid/api?token=abcdef123456",
            "api_key": "sk-1234567890abcdef123456",
            "environ": {"FOO": "BAR"},
            "managed_interpreter_success_is_recovery_only": False,
            "fg018_closed": True,
            "os_version_spoofed": True,
            "tls_verification_weakened": True,
            "full_env_dumped": True,
        }
        cleaned = macos_diag.sanitise_diag_report(
            raw,
            extra_usernames=["jdoe"],
            extra_home_paths=["/Users/jdoe", r"C:\Users\jdoe"],
        )
        # Ensure original report was not mutated.
        self.assertIn("jdoe", raw["path_mac"])
        dump = json.dumps(cleaned)
        self.assertNotIn("jdoe", dump)
        self.assertNotIn("bobsmith", dump)
        self.assertNotIn("supersecretpass", dump)
        self.assertNotIn("ghp_1234567890abcdef1234567890", dump)
        self.assertNotIn("sk-1234567890abcdef123456", dump)
        self.assertNotIn("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", dump)
        self.assertNotIn("abcdef123456", dump)
        self.assertNotIn("BAR", dump)
        self.assertEqual(cleaned["api_key"], "<REDACTED_TOKEN>")
        self.assertEqual(cleaned["environ"], "<REDACTED_TOKEN>")
        _assert_invariants(self, cleaned)

    def test_standalone_cli_json_and_output_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = Path(tmpdir) / "diag.json"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(DIAG_PATH),
                    "--json",
                    "--output",
                    str(out_path),
                    "--timeout",
                    "8",
                    "--interpreter",
                    sys.executable,
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            stdout_report = json.loads(proc.stdout)
            file_report = json.loads(out_path.read_text(encoding="utf-8"))
            _assert_invariants(self, stdout_report)
            _assert_invariants(self, file_report)
            self.assertEqual(stdout_report["diagnosis_category"], file_report["diagnosis_category"])
            self.assertEqual(len(stdout_report["interpreters"]), 1)

    def test_invalid_timeout_rejected(self) -> None:
        with self.assertRaises(ValueError):
            macos_diag.diagnose_macos_environment(timeout_s=0)
        proc = subprocess.run(
            [sys.executable, str(DIAG_PATH), "--timeout", "0"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
