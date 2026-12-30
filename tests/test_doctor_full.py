"""Unit and CLI tests for PUMA Doctor (canvas.doctor/2) and scoped remediation."""

from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from puma_canvas import doctor, doctor_remediation

REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_CHECK_IDS: tuple[str, ...] = (
    # host (9)
    "HOST-OS",
    "HOST-ARCH",
    "HOST-DISK",
    "HOST-PERMS",
    "HOST-PATH",
    "HOST-PORTS",
    "HOST-ENV",
    "HOST-FS-WRITE",
    "HOST-LOOPBACK",
    # python (11)
    "PY-INTERPRETER",
    "PY-VENV",
    "PY-PIP",
    "PY-ENSUREPIP",
    "PY-MAC-VER",
    "PY-PACKAGING-TAGS",
    "PY-TRUSTSTORE",
    "PY-TLS",
    "PY-DEPS",
    "PY-PUMA-IMPORT",
    "PY-PUMA-VERSION",
    # android (5)
    "AND-ADB",
    "AND-SDK",
    "AND-DRIVER",
    "AND-AUTH",
    "AND-OS",
    # ios (12)
    "IOS-XCODE",
    "IOS-DEV-DIR",
    "IOS-XCRUN",
    "IOS-APPIUM",
    "IOS-XCUITEST",
    "IOS-PUMA-IOS-IMPORT",
    "IOS-SIMCTL",
    "IOS-PAIRING",
    "IOS-DEV-MODE",
    "IOS-SIGNING",
    "IOS-WDA-BUILD",
    "IOS-WDA-HEALTH",
    # canvas (6)
    "CANVAS-ASSETS",
    "CANVAS-ADAPTER",
    "CANVAS-NODE",
    "CANVAS-JOURNAL",
    "CANVAS-SCHEMA",
    "CANVAS-OUTPUTS",
)

REQUIRED_CHECK_FIELDS: frozenset[str] = frozenset({
    "id",
    "domain",
    "severity",
    "status",
    "observed",
    "expected",
    "evidence",
    "explanation",
    "remediation",
    "automation_eligible",
    "blocking",
    "remediation_id",
})

REQUIRED_PILLARS: frozenset[str] = frozenset({
    "application_available",
    "runtime_ready",
    "node_readiness",
    "device_detection",
    "mission_compatibility",
})


def _all_green_darwin_probes(**overrides: object) -> dict[str, object]:
    """Return deterministic all-passing Darwin probes; override fields per test."""
    base: dict[str, object] = {
        "os_name": "Darwin",
        "os_release": "24.2.0",
        "sys_platform": "darwin",
        "arch": "arm64",
        "disk_free_bytes": 20 * 1024 * 1024 * 1024,
        "data_dir_writable": True,
        "data_dir_mode": "0o755",
        "path_entries": ["/usr/bin", "/usr/local/bin"],
        "port_states": {8765: "free", 4723: "free", 8100: "free"},
        "env": {"ANDROID_SDK_ROOT": "/opt/android-sdk"},
        "fs_write_ok": True,
        "loopback_ok": True,
        "python_version": "3.12.6",
        "python_version_info": (3, 12, 6),
        "in_venv": True,
        "pip_ok": True,
        "pip_version": "24.2",
        "ensurepip_ok": True,
        "mac_ver": "15.2",
        "packaging_available": True,
        "packaging_tags": ["cp312-cp312-macosx_14_0_arm64"],
        "truststore_available": True,
        "truststore_version": "0.10.0",
        "tls_ok": True,
        "deps": {"lxml": "5.3.0", "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"},
        "puma_import_ok": True,
        "puma_version": "7.1.0",
        "android_sdk_path": "/opt/android-sdk",
        "android_sdk_exists": True,
        "adb_path": "/opt/android-sdk/platform-tools/adb",
        "adb_version": "1.0.41",
        "appium_status": "ready",
        "uiautomator2_version": "3.8.0",
        "android_auth_status": "passed",
        "android_auth_detail": "Supplied synthetic authorised probe.",
        "android_os_status": "passed",
        "android_os_version": "15",
        "xcode_ok": True,
        "xcode_version": "Xcode 16.2",
        "developer_dir": "/Applications/Xcode.app/Contents/Developer",
        "xcrun_ok": True,
        "xcrun_version": "xcrun version 70",
        "ios_appium_status": "ready",
        "xcuitest_ok": True,
        "xcuitest_version": "7.30.0",
        "puma_ios_import_ok": True,
        "simctl_ok": True,
        "simctl_runtimes": [{"identifier": "com.apple.CoreSimulator.SimRuntime.iOS-18-2"}],
        "simctl_devices": [{"name": "iPhone 16", "state": "Shutdown"}],
        "ios_pairing_status": "passed",
        "ios_pairing_detail": "Supplied synthetic paired probe.",
        "ios_dev_mode_status": "passed",
        "ios_dev_mode_detail": "Supplied synthetic Developer Mode probe.",
        "ios_signing_ok": True,
        "ios_signing_identities": ["Apple Development: Lab Example (SYNTH12345)"],
        "wda_build_status": "passed",
        "wda_build_detail": "Supplied synthetic WDA build probe.",
        "wda_health_status": "passed",
        "wda_health_detail": "Supplied synthetic WDA health probe.",
        "canvas_assets_ok": True,
        "canvas_assets_missing": [],
        "canvas_adapter_ok": True,
        "canvas_node_ok": True,
        "canvas_node_stale_locks": [],
        "canvas_journal_status": "passed",
        "canvas_journal_detail": "PRAGMA quick_check=ok",
        "canvas_schema_ok": True,
        "canvas_schema_detail": "Valid schema.",
        "canvas_outputs_writable": True,
    }
    base.update(overrides)
    return base


def _check_map(report: dict[str, object]) -> dict[str, dict[str, object]]:
    checks = report["checks"]
    assert isinstance(checks, list)
    return {c["id"]: c for c in checks}


class PureStdlibImportTests(unittest.TestCase):
    def test_top_level_imports_are_stdlib_only(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        for rel in ("puma_canvas/doctor.py", "puma_canvas/doctor_remediation.py"):
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel)
            for node in tree.body:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        self.assertIn(top, stdlib, f"Non-stdlib top-level import {alias.name!r} in {rel}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level == 0 and node.module:
                        top = node.module.split(".")[0]
                        self.assertIn(top, stdlib, f"Non-stdlib top-level import {node.module!r} in {rel}")


class LegacyDiagnoseCompatibilityTests(unittest.TestCase):
    def test_diagnose_preserves_exact_legacy_keys_and_semantics(self) -> None:
        with mock.patch("puma_canvas.doctor._local_appium", return_value={"status": "not_reachable", "session": "not_opened"}):
            result = doctor.diagnose(recorded_locale="en_GB", research_root=None)
        self.assertEqual(
            set(result.keys()),
            {
                "python",
                "pumapy",
                "puma_catalogue",
                "adb",
                "android_sdk",
                "appium",
                "device_locale",
                "optional_tools",
                "physical_transport_qualified",
            },
        )
        self.assertEqual(result["python"]["status"], "supported")
        self.assertIn(result["pumapy"]["status"], {"matches", "differs", "missing"})
        self.assertEqual(result["puma_catalogue"], {"status": "not_checked", "next_step": ""})
        self.assertEqual(result["device_locale"]["status"], "english")
        self.assertEqual(result["device_locale"]["locale"], "en_GB")
        self.assertFalse(result["physical_transport_qualified"])

    def test_recorded_locale_status_variants(self) -> None:
        self.assertEqual(doctor.recorded_locale_status(None)["status"], "not_checked")
        self.assertEqual(doctor.recorded_locale_status("en-US")["status"], "english")
        self.assertEqual(doctor.recorded_locale_status("fr_FR")["status"], "non_english")
        self.assertEqual(doctor.recorded_locale_status("invalid locale!")["status"], "unknown")


class FullDoctorSchemaAndInvariantsTests(unittest.TestCase):
    def test_schema_domains_check_ids_and_pillars(self) -> None:
        report = doctor.run_full_doctor(probes=_all_green_darwin_probes())
        self.assertEqual(report["schema_version"], "canvas.doctor/2")
        self.assertEqual(report["overall_status"], "passed")
        self.assertFalse(report["physical_transport_qualified"])

        checks = report["checks"]
        self.assertEqual(len(checks), len(EXPECTED_CHECK_IDS))
        self.assertEqual([c["id"] for c in checks], list(EXPECTED_CHECK_IDS))

        domains_seen = set()
        for chk in checks:
            self.assertEqual(set(chk.keys()), REQUIRED_CHECK_FIELDS)
            self.assertIn(chk["domain"], doctor.DOMAINS)
            self.assertIn(chk["severity"], doctor.SEVERITIES)
            self.assertIn(chk["status"], doctor.STATUSES)
            self.assertIsInstance(chk["automation_eligible"], bool)
            self.assertIsInstance(chk["blocking"], bool)
            self.assertIsInstance(chk["remediation_id"], str)
            domains_seen.add(chk["domain"])
        self.assertEqual(domains_seen, set(doctor.DOMAINS))

        self.assertEqual(set(report["readiness"].keys()), REQUIRED_PILLARS)
        for pillar in report["readiness"].values():
            self.assertEqual(set(pillar.keys()), {"status", "summary", "blocking_checks"})
            self.assertEqual(pillar["status"], "passed")
            self.assertEqual(pillar["blocking_checks"], [])

        summary = report["summary"]
        self.assertEqual(summary["total_checks"], 43)
        self.assertEqual(sum(summary["status_counts"].values()), summary["total_checks"])
        self.assertEqual(summary["blocking_failed_count"], 0)
        self.assertEqual(summary["blocking_unknown_count"], 0)

    def test_blocking_unknown_not_tested_blocked_failed_never_pass(self) -> None:
        cases = (
            ({"android_auth_status": "unknown"}, "unknown", 3),
            ({"android_auth_status": "not_tested"}, "not_tested", 3),
            ({"android_auth_status": "blocked"}, "blocked", 2),
            ({"android_auth_status": "failed"}, "failed", 2),
        )
        for override, expected_overall, expected_exit in cases:
            with self.subTest(expected_overall=expected_overall):
                report = doctor.run_full_doctor(probes=_all_green_darwin_probes(**override))
                self.assertNotEqual(report["overall_status"], "passed")
                self.assertEqual(report["overall_status"], expected_overall)
                self.assertEqual(doctor._exit_code_for_report(report), expected_exit)

    def test_warning_only_yields_warning_and_exit_zero(self) -> None:
        report = doctor.run_full_doctor(probes=_all_green_darwin_probes(in_venv=False))
        self.assertEqual(report["overall_status"], "warning")
        self.assertEqual(report["summary"]["warning"], 1)
        self.assertEqual(report["summary"]["blocking_failed_count"], 0)
        self.assertEqual(report["summary"]["blocking_unknown_count"], 0)
        self.assertEqual(doctor._exit_code_for_report(report), 0)

    def test_all_seven_statuses_are_reachable(self) -> None:
        probes = _all_green_darwin_probes(
            os_name="Windows",
            sys_platform="win32",
            arch="AMD64",
            in_venv=False,                # warning
            adb_path=None,                # failed
            puma_ios_import_ok=False,     # failed (non-blocking on Windows all)
            android_auth_status="blocked",
            android_os_status="unknown",
            appium_status="not_reachable",  # not_tested
        )
        report = doctor.run_full_doctor(probes=probes)
        seen = {c["status"] for c in report["checks"]}
        self.assertEqual(seen, set(doctor.STATUSES))

    def test_simulated_failure_modes(self) -> None:
        probes = _all_green_darwin_probes(
            mac_ver="",
            ensurepip_ok=False,
            ensurepip_error="ensurepip disabled",
            puma_ios_import_ok=False,
            puma_ios_import_error="ModuleNotFoundError: puma.apps.ios",
            xcode_ok=False,
            ios_signing_ok=False,
            ios_signing_error="No Apple Development identity",
            port_states={8765: "conflict", 4723: "free", 8100: "free"},
            disk_free_bytes=128 * 1024 * 1024,
            canvas_outputs_writable=False,
            canvas_outputs_error="PermissionError: read-only",
            env={"SYSTEM_VERSION_COMPAT": "1"},
        )
        report = doctor.run_full_doctor(probes=probes)
        cmap = _check_map(report)
        self.assertEqual(cmap["PY-MAC-VER"]["status"], "failed")
        self.assertTrue(cmap["PY-MAC-VER"]["blocking"])
        self.assertEqual(cmap["PY-ENSUREPIP"]["status"], "failed")
        self.assertTrue(cmap["PY-ENSUREPIP"]["blocking"])
        self.assertEqual(cmap["IOS-PUMA-IOS-IMPORT"]["status"], "failed")
        self.assertTrue(cmap["IOS-PUMA-IOS-IMPORT"]["blocking"])
        self.assertEqual(cmap["IOS-XCODE"]["status"], "failed")
        self.assertTrue(cmap["IOS-XCODE"]["blocking"])
        self.assertEqual(cmap["IOS-SIGNING"]["status"], "failed")
        self.assertTrue(cmap["IOS-SIGNING"]["blocking"])
        self.assertEqual(cmap["HOST-PORTS"]["status"], "failed")
        self.assertTrue(cmap["HOST-PORTS"]["blocking"])
        self.assertEqual(cmap["HOST-DISK"]["status"], "failed")
        self.assertTrue(cmap["HOST-DISK"]["blocking"])
        self.assertEqual(cmap["CANVAS-OUTPUTS"]["status"], "failed")
        self.assertTrue(cmap["CANVAS-OUTPUTS"]["blocking"])
        self.assertEqual(cmap["HOST-ENV"]["status"], "warning")
        self.assertEqual(report["overall_status"], "failed")

    def test_darwin_untested_physical_checks_stay_not_tested(self) -> None:
        probes = _all_green_darwin_probes()
        for key in (
            "android_auth_status",
            "android_os_status",
            "ios_pairing_status",
            "ios_dev_mode_status",
            "ios_signing_ok",
            "ios_signing_identities",
            "wda_build_status",
            "wda_health_status",
        ):
            probes.pop(key, None)
        report = doctor.run_full_doctor(probes=probes)
        cmap = _check_map(report)
        for cid in ("AND-AUTH", "AND-OS", "IOS-PAIRING", "IOS-DEV-MODE", "IOS-SIGNING", "IOS-WDA-BUILD", "IOS-WDA-HEALTH"):
            self.assertEqual(cmap[cid]["status"], "not_tested")
            self.assertTrue(cmap[cid]["blocking"])
        self.assertEqual(report["overall_status"], "not_tested")
        self.assertEqual(doctor._exit_code_for_report(report), 3)

    def test_non_darwin_marks_darwin_only_checks_not_applicable(self) -> None:
        probes = _all_green_darwin_probes(os_name="Windows", sys_platform="win32", arch="AMD64")
        report = doctor.run_full_doctor(probes=probes)
        cmap = _check_map(report)
        for cid in (
            "PY-MAC-VER",
            "IOS-XCODE",
            "IOS-DEV-DIR",
            "IOS-XCRUN",
            "IOS-SIMCTL",
            "IOS-PAIRING",
            "IOS-DEV-MODE",
            "IOS-SIGNING",
            "IOS-WDA-BUILD",
            "IOS-WDA-HEALTH",
        ):
            self.assertEqual(cmap[cid]["status"], "not_applicable")
            self.assertFalse(cmap[cid]["blocking"])

    def test_disk_warning_threshold(self) -> None:
        report = doctor.run_full_doctor(probes=_all_green_darwin_probes(disk_free_bytes=1024 * 1024 * 1024))
        self.assertEqual(_check_map(report)["HOST-DISK"]["status"], "warning")

    def test_platform_filter_and_invalid_filter(self) -> None:
        report_and = doctor.run_full_doctor(probes=_all_green_darwin_probes(), platform_filter="android")
        cmap_and = _check_map(report_and)
        self.assertEqual(cmap_and["IOS-XCODE"]["status"], "not_applicable")
        self.assertEqual(cmap_and["AND-ADB"]["status"], "passed")

        report_ios = doctor.run_full_doctor(probes=_all_green_darwin_probes(), platform_filter="ios")
        cmap_ios = _check_map(report_ios)
        self.assertEqual(cmap_ios["AND-ADB"]["status"], "not_applicable")
        self.assertEqual(cmap_ios["IOS-XCODE"]["status"], "passed")

        with self.assertRaises(ValueError):
            doctor.run_full_doctor(platform_filter="windows")

    def test_runtime_manager_lazy_integration_and_fallback(self) -> None:
        fake_mod = types.ModuleType("puma_canvas.runtime_manager")
        fake_mod.probe_python_platform_metadata = lambda: {  # type: ignore[attr-defined]
            "interpreter": {"version": "3.12.6"},
            "mac_ver": {"release": "15.2"},
            "ensurepip": {"available": False, "failure_detail": "bundled wheel missing"},
            "packaging_probe": {"status": "ok", "sample_tags": ["cp312-cp312-macosx_15_0_arm64"]},
            "truststore_probe": {"status": "present_non_darwin"},
        }
        with mock.patch.dict(sys.modules, {"puma_canvas.runtime_manager": fake_mod}):
            meta = doctor._probe_python_platform_metadata({})
        self.assertEqual(meta["source"], "runtime_manager")
        self.assertEqual(meta["mac_ver"], "15.2")
        self.assertEqual(meta["python_version"], "3.12.6")
        self.assertFalse(meta["ensurepip_ok"])
        self.assertTrue(meta["packaging_available"])
        self.assertTrue(meta["truststore_available"])

        with mock.patch.dict(sys.modules, {"puma_canvas.runtime_manager": None}):
            meta_fb = doctor._probe_python_platform_metadata({})
        self.assertEqual(meta_fb["source"], "doctor_stdlib_fallback")


class RemediationTests(unittest.TestCase):
    def test_list_remediations_contains_expected_scoped_actions(self) -> None:
        items = doctor_remediation.list_remediations()
        ids = {item["id"] for item in items}
        self.assertEqual(
            ids,
            {
                "create_data_dirs",
                "check_clear_stale_node_lock",
                "init_journal_schema_check",
                "export_diagnostics",
                "guidance_apple_signing",
                "guidance_macos_python_probe",
            },
        )
        for item in items:
            self.assertTrue(item["idempotent"])
            self.assertTrue(item["reversible"])
            self.assertTrue(item["requires_authorization"])
            self.assertNotIn("run sudo", item["description"].lower())
            self.assertNotIn("use sudo", item["description"].lower())
            self.assertNotIn("install system", item["description"].lower())

    def test_unknown_remediation_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            doctor_remediation.apply_remediation("run_sudo_install", authorize=True)

    def test_refuses_without_authorize_or_dry_run_and_logs_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            log_file = tmp_path / "audit.jsonl"
            with self.assertRaises(PermissionError):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=False,
                    dry_run=False,
                    log_path=log_file,
                    context={"data_dir": str(tmp_path / "data")},
                )
            self.assertFalse((tmp_path / "data").exists())
            rows = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["outcome"], "refused_unauthorised")

    def test_create_data_dirs_dry_run_and_idempotence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "canvas-data"
            preview = doctor_remediation.apply_remediation(
                "create_data_dirs",
                dry_run=True,
                context={"data_dir": str(data_dir)},
            )
            self.assertEqual(preview["status"], "dry_run")
            self.assertFalse(data_dir.exists())

            first = doctor_remediation.apply_remediation(
                "create_data_dirs",
                authorize=True,
                context={"data_dir": str(data_dir)},
            )
            self.assertEqual(first["status"], "applied")
            for sub in doctor_remediation.DEFAULT_DATA_SUBDIRS:
                self.assertTrue((data_dir / sub).is_dir())
            log_path = data_dir / doctor_remediation.DEFAULT_LOG_FILENAME
            self.assertTrue(log_path.is_file())

            second = doctor_remediation.apply_remediation(
                "create_data_dirs",
                authorize=True,
                context={"data_dir": str(data_dir)},
            )
            self.assertEqual(second["status"], "no_op")
            entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(entries), 2)

    def test_quarantine_stale_node_lock_is_reversible_and_preserves_live_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            locks = data_dir / "node_locks"
            locks.mkdir()
            stale = locks / "stale.lock"
            alive = locks / "alive.lock"
            stale.write_text("999999\n", encoding="utf-8")
            alive.write_text(f"{os.getpid()}\n", encoding="utf-8")

            def fake_pid_probe(pid: int) -> str:
                return "dead" if pid == 999999 else "alive"

            res = doctor_remediation.apply_remediation(
                "check_clear_stale_node_lock",
                authorize=True,
                context={"data_dir": str(data_dir), "pid_alive_probe": fake_pid_probe},
            )
            self.assertEqual(res["status"], "applied")
            self.assertFalse(stale.exists())
            self.assertTrue(alive.exists())
            backup = Path(res["backup_path"])
            self.assertTrue(backup.is_file())
            self.assertTrue(res["rollback_hint"])

            # Idempotent second run leaves live lock untouched.
            res2 = doctor_remediation.apply_remediation(
                "check_clear_stale_node_lock",
                authorize=True,
                context={"data_dir": str(data_dir), "pid_alive_probe": fake_pid_probe},
            )
            self.assertEqual(res2["status"], "no_op")
            self.assertTrue(alive.exists())

    def test_init_journal_schema_check_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            absent = doctor_remediation.apply_remediation(
                "init_journal_schema_check",
                authorize=True,
                context={"data_dir": str(data_dir)},
            )
            self.assertEqual(absent["status"], "not_initialized")

            db_path = data_dir / "workbench.sqlite3"
            conn = sqlite3.connect(str(db_path))
            try:
                for table in doctor_remediation._REQUIRED_JOURNAL_TABLES:
                    conn.execute(f"CREATE TABLE {table} (id TEXT PRIMARY KEY)")
                conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY)")
                conn.execute("INSERT INTO schema_migrations (version) VALUES (13)")
                conn.commit()
            finally:
                conn.close()

            checked = doctor_remediation.apply_remediation(
                "init_journal_schema_check",
                authorize=True,
                context={"data_dir": str(data_dir)},
            )
            self.assertEqual(checked["status"], "checked")
            self.assertEqual(checked["changes"][0]["schema_version"], 13)

    def test_guidance_remediations(self) -> None:
        for rid in ("guidance_apple_signing", "guidance_macos_python_probe"):
            res = doctor_remediation.apply_remediation(rid, authorize=True)
            self.assertEqual(res["status"], "guidance")
            self.assertGreaterEqual(len(res["steps"]), 4)


class SanitisedExportTests(unittest.TestCase):
    def test_scrubs_secrets_paths_ips_team_ids_and_device_ids(self) -> None:
        raw_report = {
            "schema_version": "canvas.doctor/2",
            "host_os": "Windows",
            "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.supersecret.payload",
            "api_key": "sk-test-secret-123456",
            "password": "correct-horse-battery",
            "cookie": "session=abc123def456",
            "team_id": "ABCDE12345",
            "serial": "ZX1G223344",
            "git_commit": "a0f03d2e84b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5",
            "checks": [
                {
                    "id": "IOS-SIGNING",
                    "status": "failed",
                    "domain": "ios",
                    "observed": "Apple Development: Jane Doe (ABCDE12345)",
                    "evidence": (
                        r"Path C:\Users\alice\Documents\key.pem; "
                        r"worktree C:\Dev\Canvas-Secret-Branch\src; "
                        "mac=/Users/bob/Library; linux=/home/carol/.venv; "
                        "lan=192.168.1.42 and 10.0.0.9 and 172.16.5.4; "
                        "loopback=127.0.0.1; rfc=192.0.2.10; "
                        "token=tok_live_987654321; Bearer secret_bearer_token_value; "
                        "DEVELOPMENT_TEAM=XYZ9876543; "
                        "udid=00008110-001234567890001E; "
                        "legacy=11223344556677889900aabbccddeeff11223344; "
                        "adb -s R5CX99999AA shell echo ok; emulator-5554"
                    ),
                    "error_class": "SigningError",
                    "version": "16.2",
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "bundle.json"
            bundle = doctor_remediation.export_sanitised_bundle(raw_report, output_path=out_path)
            self.assertTrue(out_path.is_file())
            written = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(written["sanitised_sha256"], bundle["sanitised_sha256"])

        sanitised = bundle["report"]
        canonical = json.dumps(sanitised, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertEqual(hashlib.sha256(canonical).hexdigest(), bundle["sanitised_sha256"])

        blob = json.dumps(sanitised)
        forbidden = (
            "eyJhbGciOiJIUzI1NiJ9",
            "sk-test-secret-123456",
            "correct-horse-battery",
            "abc123def456",
            "tok_live_987654321",
            "secret_bearer_token_value",
            "alice",
            "bob",
            "carol",
            "Canvas-Secret-Branch",
            "192.168.1.42",
            "10.0.0.9",
            "172.16.5.4",
            "ABCDE12345",
            "XYZ9876543",
            "Jane Doe",
            "00008110-001234567890001E",
            "11223344556677889900aabbccddeeff11223344",
            "ZX1G223344",
            "R5CX99999AA",
            "emulator-5554",
        )
        for item in forbidden:
            self.assertNotIn(item, blob, f"Sensitive token leaked in sanitised bundle: {item!r}")

        # Preserved safe metadata.
        self.assertEqual(sanitised["schema_version"], "canvas.doctor/2")
        self.assertEqual(sanitised["host_os"], "Windows")
        self.assertEqual(sanitised["git_commit"], "a0f03d2e84b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5")
        chk = sanitised["checks"][0]
        self.assertEqual(chk["id"], "IOS-SIGNING")
        self.assertEqual(chk["status"], "failed")
        self.assertEqual(chk["error_class"], "SigningError")
        self.assertEqual(chk["version"], "16.2")
        self.assertIn("127.0.0.1", chk["evidence"])
        self.assertIn("192.0.2.10", chk["evidence"])
        self.assertIn("<USER_HOME>", chk["evidence"])
        self.assertIn("<CANVAS_REPO>", chk["evidence"])
        self.assertIn("<LAN_IP>", chk["evidence"])
        self.assertIn("<DEVICE_ID>", chk["evidence"])

    def test_sec_h01_extra_redactions_and_output_path_scrubbing(self) -> None:
        raw_report = {
            "schema_version": "canvas.doctor/2",
            "host": {
                "hostname": "lab-mac-01.local",
                "username": "alice_researcher",
                "device_id": "00008120-0011223344556677",
                "adb_serial": "ZY22HANDSET99",
            },
            "checks": [
                {
                    "id": "PY-TLS",
                    "domain": "python",
                    "status": "failed",
                    "observed": "https://alice:S3cretPass!@example.test/api?access_token=TOK_AAA_111&auth_token=TOK_BBB_222",
                    "expected": "clean",
                    "evidence": r"C:\Dev\OtherPrivateRepo\notes.txt",
                    "explanation": "token=inline_val",
                    "remediation": "",
                    "blocking": True,
                }
            ],
        }
        with tempfile.TemporaryDirectory(prefix="puma-sec-h01-") as td:
            out_file = Path(td) / "diag.json"
            bundle = doctor_remediation.export_sanitised_bundle(raw_report, output_path=out_file)
            written_text = out_file.read_text(encoding="utf-8")
        self.assertEqual(bundle["output_path"], "<EXPORT_DIR>/diag.json")
        self.assertNotIn(td, written_text)
        self.assertNotIn("S3cretPass!", written_text)
        self.assertNotIn("TOK_AAA_111", written_text)
        self.assertNotIn("TOK_BBB_222", written_text)
        self.assertNotIn("OtherPrivateRepo", written_text)
        self.assertNotIn("lab-mac-01.local", written_text)
        self.assertNotIn("alice_researcher", written_text)
        self.assertNotIn("ZY22HANDSET99", written_text)
        self.assertNotIn("00008120-0011223344556677", written_text)
        self.assertIn("<DEV_WORKSPACE>", written_text)


class StandaloneCliTests(unittest.TestCase):
    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PUMA_MAP_OFFLINE"] = "1"
        env["PUMA_RUN_PHYSICAL_ACCEPTANCE"] = "0"
        env["PUMA_RESEARCH_ROOT"] = ""
        return env

    def test_standalone_cli_full_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "puma_canvas.doctor", "--full", "--json"],
            cwd=str(REPO_ROOT),
            env=self._env(),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertIn(proc.returncode, {0, 2, 3}, msg=f"stderr={proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["schema_version"], "canvas.doctor/2")
        self.assertEqual(payload["summary"]["total_checks"], 43)
        self.assertEqual(set(payload["readiness"].keys()), REQUIRED_PILLARS)

    def test_cli_export_and_remediation_refusal_and_invalid_args(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bundle_path = Path(tmp) / "doctor-export.json"
            exp = subprocess.run(
                [sys.executable, "-m", "puma_canvas.doctor", "--full", "--json", "--export", str(bundle_path)],
                cwd=str(REPO_ROOT),
                env=self._env(),
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertIn(exp.returncode, {0, 2, 3}, msg=f"stderr={exp.stderr}")
            self.assertTrue(bundle_path.is_file())
            exp_data = json.loads(bundle_path.read_text(encoding="utf-8"))
            self.assertEqual(exp_data["schema_version"], "canvas.doctor.bundle/1")

            refused = subprocess.run(
                [sys.executable, "-m", "puma_canvas.doctor", "--remediate", "create_data_dirs", "--json"],
                cwd=str(REPO_ROOT),
                env=self._env(),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(refused.returncode, 4, msg=f"stdout={refused.stdout}; stderr={refused.stderr}")

            dry = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "puma_canvas.doctor",
                    "--remediate",
                    "create_data_dirs",
                    "--dry-run",
                    "--data-dir",
                    str(Path(tmp) / "never-created"),
                    "--json",
                ],
                cwd=str(REPO_ROOT),
                env=self._env(),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(dry.returncode, 0, msg=f"stderr={dry.stderr}")
            self.assertFalse((Path(tmp) / "never-created").exists())

            bad = subprocess.run(
                [sys.executable, "-m", "puma_canvas.doctor", "--platform", "windows"],
                cwd=str(REPO_ROOT),
                env=self._env(),
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(bad.returncode, 4)


if __name__ == "__main__":
    unittest.main()
