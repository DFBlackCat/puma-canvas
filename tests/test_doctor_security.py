"""Regression tests for Doctor scoping, scoped approval tokens, and redaction."""

from __future__ import annotations

import ast
import base64
import builtins
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

from puma_canvas import doctor, doctor_remediation

REPO_ROOT = Path(__file__).resolve().parents[1]


def _base_probes(**overrides: object) -> dict[str, object]:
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
        "android_auth_detail": "Synthetic authorised probe.",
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
        "ios_pairing_detail": "Synthetic paired probe.",
        "ios_dev_mode_status": "passed",
        "ios_dev_mode_detail": "Synthetic Developer Mode probe.",
        "ios_signing_ok": True,
        "ios_signing_identities": ["Apple Development: Lab Example (SYNTH12345)"],
        "wda_build_status": "passed",
        "wda_build_detail": "Synthetic WDA build probe.",
        "wda_health_status": "passed",
        "wda_health_detail": "Synthetic WDA health probe.",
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


def _cmap(report: dict[str, object]) -> dict[str, dict[str, object]]:
    return {c["id"]: c for c in report["checks"]}  # type: ignore[index]


class StdlibPurityTests(unittest.TestCase):
    def test_top_level_imports_remain_stdlib_only(self) -> None:
        stdlib = set(sys.stdlib_module_names)
        for rel in ("puma_canvas/doctor.py", "puma_canvas/doctor_remediation.py"):
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel)
            for node in tree.body:
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertIn(alias.name.split(".")[0], stdlib, rel)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    self.assertIn(node.module.split(".")[0], stdlib, rel)


class QualM01DoctorScopingTests(unittest.TestCase):
    def test_non_darwin_all_marks_ios_appium_and_xcuitest_na_without_probing(self) -> None:
        probes = _base_probes(os_name="Windows", sys_platform="win32", arch="AMD64")
        probes.pop("ios_appium_status", None)
        probes.pop("xcuitest_ok", None)
        with (
            mock.patch("puma_canvas.doctor._local_appium", side_effect=AssertionError("must not probe Appium for iOS on Windows")),
            mock.patch("puma_canvas.doctor.shutil.which", return_value="C:\\bin\\appium.cmd"),
            mock.patch("puma_canvas.doctor._safe_run", side_effect=AssertionError("must not query xcuitest on Windows")),
        ):
            report = doctor.run_full_doctor(probes=probes, platform_filter="all")
        checks = _cmap(report)
        for cid in ("IOS-APPIUM", "IOS-XCUITEST"):
            self.assertEqual(checks[cid]["status"], "not_applicable")
            self.assertFalse(checks[cid]["blocking"])
            self.assertEqual(
                checks[cid]["explanation"],
                "macOS/XCUITest checks do not apply to non-Darwin host 'Windows'.",
            )
        self.assertEqual(report["readiness"]["node_readiness"]["status"], "passed")
        self.assertEqual(report["readiness"]["node_readiness"]["blocking_checks"], [])

    def test_non_darwin_linux_also_marks_ios_appium_and_xcuitest_na(self) -> None:
        probes = _base_probes(os_name="Linux", sys_platform="linux", arch="x86_64")
        report = doctor.run_full_doctor(probes=probes, platform_filter="all")
        checks = _cmap(report)
        for cid in ("IOS-APPIUM", "IOS-XCUITEST"):
            self.assertEqual(checks[cid]["status"], "not_applicable")
            self.assertFalse(checks[cid]["blocking"])
            self.assertIn("non-Darwin host 'Linux'", checks[cid]["explanation"])
        self.assertEqual(report["readiness"]["node_readiness"]["status"], "passed")

    def test_non_darwin_explicit_ios_filter_keeps_ios_appium_and_xcuitest_blocking(self) -> None:
        probes = _base_probes(
            os_name="Windows",
            sys_platform="win32",
            arch="AMD64",
            ios_appium_status="not_reachable",
            xcuitest_ok=False,
        )
        report = doctor.run_full_doctor(probes=probes, platform_filter="ios")
        checks = _cmap(report)
        self.assertEqual(checks["IOS-APPIUM"]["status"], "not_tested")
        self.assertTrue(checks["IOS-APPIUM"]["blocking"])
        self.assertEqual(checks["IOS-XCUITEST"]["status"], "failed")
        self.assertTrue(checks["IOS-XCUITEST"]["blocking"])
        self.assertEqual(report["readiness"]["node_readiness"]["status"], "failed")

    def test_darwin_keeps_all_missing_ios_checks_active_and_blocking(self) -> None:
        probes = _base_probes(
            os_name="Darwin",
            sys_platform="darwin",
            arch="arm64",
            xcode_ok=False,
            developer_dir=None,
            xcrun_ok=False,
            ios_appium_status="not_reachable",
            xcuitest_ok=False,
            puma_ios_import_ok=False,
            ios_signing_ok=False,
        )
        report = doctor.run_full_doctor(probes=probes)
        checks = _cmap(report)
        for cid in (
            "IOS-XCODE",
            "IOS-DEV-DIR",
            "IOS-XCRUN",
            "IOS-APPIUM",
            "IOS-XCUITEST",
            "IOS-PUMA-IOS-IMPORT",
            "IOS-SIGNING",
        ):
            self.assertNotEqual(checks[cid]["status"], "not_applicable")
            self.assertTrue(checks[cid]["blocking"])
        self.assertEqual(report["overall_status"], "failed")

    def test_target_host_os_overrides_scoping_without_spoofing_host_os(self) -> None:
        probes = _base_probes(os_name="Windows", sys_platform="win32", arch="AMD64", xcode_ok=False)
        report = doctor.run_full_doctor(probes=probes, target_host_os="macos")
        checks = _cmap(report)
        self.assertEqual(report["host_os"], "Windows")
        self.assertEqual(report["target_host_os"], "Darwin")
        self.assertEqual(checks["IOS-XCODE"]["status"], "failed")
        self.assertTrue(checks["IOS-XCODE"]["blocking"])

    def test_py_packaging_tags_falls_back_to_pip_vendor_packaging_tags(self) -> None:
        orig_import = builtins.__import__

        def _hide_standalone_packaging(name: str, globals_=None, locals_=None, fromlist=(), level: int = 0):
            if name == "packaging" or name.startswith("packaging."):
                raise ModuleNotFoundError("Simulated missing standalone packaging")
            return orig_import(name, globals_, locals_, fromlist, level)

        with (
            mock.patch.dict(sys.modules, {"puma_canvas.runtime_manager": None}),
            mock.patch("builtins.__import__", side_effect=_hide_standalone_packaging),
        ):
            meta = doctor._probe_python_platform_metadata({"sys_platform": "win32"})
        self.assertTrue(meta["packaging_available"])
        self.assertGreater(len(meta["packaging_tags_sample"]), 0)
        self.assertEqual(meta["packaging_tags_source"], "pip._vendor.packaging.tags")

        probes = _base_probes(os_name="Windows", sys_platform="win32", arch="AMD64")
        probes.pop("packaging_available", None)
        probes.pop("packaging_tags", None)
        probes["python_metadata"] = meta
        report = doctor.run_full_doctor(probes=probes)
        chk = _cmap(report)["PY-PACKAGING-TAGS"]
        self.assertEqual(chk["status"], "passed")
        self.assertTrue(len(chk["observed"]) > 0)
        self.assertIn("pip._vendor.packaging.tags", chk["evidence"])

    def test_runtime_manager_not_applicable_packaging_triggers_fallback_but_error_does_not(self) -> None:
        fake_rm_na = type("FakeRM", (), {})()
        fake_rm_na.probe_python_platform_metadata = lambda: {
            "interpreter": {"version": "3.12.6"},
            "mac_ver": {"release": ""},
            "packaging_probe": {"status": "not_applicable", "sample_tags": [], "error_type": None, "error": None},
            "truststore_probe": {"status": "present_non_darwin"},
            "ensurepip": {"available": True},
        }
        with mock.patch.dict(sys.modules, {"puma_canvas.runtime_manager": fake_rm_na}):
            meta = doctor._probe_python_platform_metadata({"sys_platform": "win32"})
        self.assertTrue(meta["packaging_available"])
        self.assertTrue(len(meta["packaging_tags_sample"]) > 0)
        self.assertIn(meta["packaging_tags_source"], {"packaging.tags", "pip._vendor.packaging.tags"})

        fake_rm_err = type("FakeRMErr", (), {})()
        fake_rm_err.probe_python_platform_metadata = lambda: {
            "interpreter": {"version": "3.12.6"},
            "mac_ver": {"release": ""},
            "packaging_probe": {"status": "error", "sample_tags": [], "error_type": "ValueError", "error": "empty mac_ver"},
            "truststore_probe": {"status": "error"},
            "ensurepip": {"available": True},
        }
        with mock.patch.dict(sys.modules, {"puma_canvas.runtime_manager": fake_rm_err}):
            meta_err = doctor._probe_python_platform_metadata({"sys_platform": "darwin"})
        self.assertFalse(meta_err["packaging_available"])
        self.assertEqual(meta_err["packaging_tags_sample"], [])

    def test_mission_scope_android_excludes_unrelated_ios_checks_on_darwin(self) -> None:
        probes = _base_probes(
            os_name="Darwin",
            sys_platform="darwin",
            arch="arm64",
            ios_signing_ok=False,
            wda_build_status="failed",
            wda_health_status="failed",
            puma_ios_import_ok=False,
        )
        mission = {
            "id": "mission-android-smoke",
            "target_platform": "android",
            "steps": [{"intent": "browser.visit_url"}],
        }
        report = doctor.run_full_doctor(probes=probes, mission=mission)
        ms = report["mission_scope"]
        self.assertIsNotNone(ms)
        self.assertEqual(ms["target_platform"], "android")
        self.assertTrue(ms["preflight_available"])
        self.assertTrue(ms["compatible"])
        self.assertIn("IOS-SIGNING", ms["excluded_checks"])
        self.assertIn("IOS-WDA-BUILD", ms["excluded_checks"])
        self.assertEqual(report["readiness"]["mission_compatibility"]["status"], "passed")
        self.assertEqual(report["readiness"]["mission_compatibility"]["blocking_checks"], [])

    def test_mission_scope_ios_on_windows_fails_honestly(self) -> None:
        probes = _base_probes(os_name="Windows", sys_platform="win32", arch="AMD64")
        mission = {
            "id": "mission-ios-smoke",
            "target_platform": "ios",
            "steps": [{"intent": "browser.visit_url_new_tab"}],
        }
        report = doctor.run_full_doctor(probes=probes, mission=mission)
        ms = report["mission_scope"]
        self.assertEqual(ms["preflight_status"], "incompatible")
        self.assertFalse(ms["compatible"])
        self.assertTrue(any("Darwin" in b for b in ms["blockers"]))
        mc = report["readiness"]["mission_compatibility"]
        self.assertEqual(mc["status"], "failed")
        self.assertIn("MISSION-PREFLIGHT", mc["blocking_checks"])

    def test_mission_scope_invalid_type_and_preflight_import_failure(self) -> None:
        with self.assertRaises(TypeError):
            doctor.run_full_doctor(probes=_base_probes(), mission="not-a-dict")  # type: ignore[arg-type]

        with mock.patch.dict(sys.modules, {"puma_canvas.capability_model": None}):
            report = doctor.run_full_doctor(
                probes=_base_probes(),
                mission={"target_platform": "ios", "steps": [{"intent": "browser.visit_url"}]},
            )
        self.assertFalse(report["mission_scope"]["preflight_available"])
        self.assertEqual(report["mission_scope"]["preflight_status"], "unavailable")

    def test_legacy_diagnose_still_backward_compatible(self) -> None:
        with mock.patch("puma_canvas.doctor._local_appium", return_value={"status": "not_reachable", "session": "not_opened"}):
            legacy = doctor.diagnose(recorded_locale="en-US")
        self.assertEqual(legacy["python"]["status"], "supported")
        self.assertEqual(legacy["device_locale"]["status"], "english")
        self.assertFalse(legacy["physical_transport_qualified"])


class SecM03ApprovalTokenTests(unittest.TestCase):
    _TEST_SECRET = b"puma-unit-test-hmac-secret-32"

    def test_dry_run_attaches_approval_and_is_side_effect_free_on_existing_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "existing-data"
            existing.mkdir()
            preview = doctor_remediation.apply_remediation(
                "create_data_dirs",
                dry_run=True,
                context={"data_dir": str(existing)},
                approval_secret=self._TEST_SECRET,
            )
            self.assertEqual(preview["status"], "dry_run")
            self.assertIsNone(preview["log_path"])
            self.assertEqual(list(existing.iterdir()), [])
            approval = preview["approval"]
            for key in (
                "approval_token",
                "remediation_id",
                "data_dir",
                "prerequisites_digest",
                "issued_at_utc",
                "expires_at_epoch",
                "ttl_s",
            ):
                self.assertIn(key, approval)
            self.assertEqual(approval["remediation_id"], "create_data_dirs")
            self.assertEqual(approval["data_dir"], str(existing.resolve()))
            self.assertEqual(approval["ttl_s"], 300)

            explicit_log = Path(tmp) / "preview.jsonl"
            doctor_remediation.apply_remediation(
                "create_data_dirs",
                dry_run=True,
                log_path=explicit_log,
                context={"data_dir": str(existing)},
                approval_secret=self._TEST_SECRET,
            )
            self.assertTrue(explicit_log.is_file())
            self.assertEqual(list(existing.iterdir()), [])

    def test_approval_token_happy_path_create_dirs_and_quarantine_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            preview = doctor_remediation.apply_remediation(
                "create_data_dirs",
                dry_run=True,
                context={"data_dir": str(data_dir)},
                approval_secret=self._TEST_SECRET,
            )
            token = preview["approval"]["approval_token"]
            applied = doctor_remediation.apply_remediation(
                "create_data_dirs",
                authorize=True,
                context={"data_dir": str(data_dir)},
                approval_token=token,
                require_approval_token=True,
                approval_secret=self._TEST_SECRET,
            )
            self.assertEqual(applied["status"], "applied")
            for sub in doctor_remediation.DEFAULT_DATA_SUBDIRS:
                self.assertTrue((data_dir / sub).is_dir())

            # Quarantine stale lock with approval token.
            stale = data_dir / "node_locks" / "dead.lock"
            stale.write_text("999999\n", encoding="utf-8")
            ctx_lock = {"data_dir": str(data_dir), "pid_alive_probe": lambda _pid: "dead"}
            lock_preview = doctor_remediation.apply_remediation(
                "check_clear_stale_node_lock",
                dry_run=True,
                context=ctx_lock,
                approval_secret=self._TEST_SECRET,
            )
            lock_applied = doctor_remediation.apply_remediation(
                "check_clear_stale_node_lock",
                authorize=True,
                context=ctx_lock,
                approval_token=lock_preview["approval"]["approval_token"],
                require_approval_token=True,
                approval_secret=self._TEST_SECRET,
            )
            self.assertEqual(lock_applied["status"], "applied")
            self.assertFalse(stale.exists())
            self.assertTrue(Path(lock_applied["backup_path"]).is_file())

    def test_approval_token_rejects_missing_tampered_expired_wrong_action_dir_and_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dir_a = root / "dir_a"
            dir_b = root / "dir_b"
            dir_a.mkdir()
            dir_b.mkdir()
            log_file = root / "audit.jsonl"

            valid_approval = doctor_remediation.issue_remediation_approval(
                "create_data_dirs",
                {"data_dir": str(dir_a)},
                ttl_s=60,
                secret=self._TEST_SECRET,
            )
            valid_tok = valid_approval["approval_token"]

            # 1. Missing token when require_approval_token=True
            with self.assertRaisesRegex(PermissionError, "missing_approval_token"):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    require_approval_token=True,
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=self._TEST_SECRET,
                )

            # 2. Whitespace-only token
            with self.assertRaisesRegex(PermissionError, "invalid_approval_token"):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    approval_token="   ",
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=self._TEST_SECRET,
                )

            # 3. Wrong secret / tampered signature / tampered payload
            with self.assertRaisesRegex(PermissionError, "invalid_approval_signature"):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    approval_token=valid_tok,
                    require_approval_token=False,  # non-empty token is always validated
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=b"different-secret-value-000000000",
                )
            parts = valid_tok.split(".")
            tampered_payload = base64.urlsafe_b64encode(b'{"v":1,"rid":"create_data_dirs"}').rstrip(b"=").decode("ascii")
            tampered_tok = f"{parts[0]}.{tampered_payload}.{parts[2]}"
            with self.assertRaisesRegex(PermissionError, "invalid_approval_signature"):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    approval_token=tampered_tok,
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=self._TEST_SECRET,
                )

            # 4. Expired token
            with mock.patch("puma_canvas.doctor_remediation.time.time", return_value=valid_approval["expires_at_epoch"] + 5):
                with self.assertRaisesRegex(PermissionError, "expired_approval_token"):
                    doctor_remediation.apply_remediation(
                        "create_data_dirs",
                        authorize=True,
                        approval_token=valid_tok,
                        require_approval_token=True,
                        log_path=log_file,
                        context={"data_dir": str(dir_a)},
                        approval_secret=self._TEST_SECRET,
                    )

            # 5. Wrong remediation_id
            with self.assertRaisesRegex(PermissionError, "approval_remediation_mismatch"):
                doctor_remediation.apply_remediation(
                    "check_clear_stale_node_lock",
                    authorize=True,
                    approval_token=valid_tok,
                    require_approval_token=True,
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=self._TEST_SECRET,
                )

            # 6. Wrong data_dir
            with self.assertRaisesRegex(PermissionError, "approval_data_dir_mismatch"):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    approval_token=valid_tok,
                    require_approval_token=True,
                    log_path=log_file,
                    context={"data_dir": str(dir_b)},
                    approval_secret=self._TEST_SECRET,
                )

            # 7. authorize=False even with valid token
            with self.assertRaises(PermissionError):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=False,
                    approval_token=valid_tok,
                    require_approval_token=True,
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=self._TEST_SECRET,
                )

            # 8. Stale prerequisite: target subdir created after issuance
            (dir_a / "journal").mkdir()
            with self.assertRaisesRegex(PermissionError, "approval_prerequisites_stale"):
                doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    approval_token=valid_tok,
                    require_approval_token=True,
                    log_path=log_file,
                    context={"data_dir": str(dir_a)},
                    approval_secret=self._TEST_SECRET,
                )

            # Verify audit log recorded refusals without leaking the raw token string.
            log_text = log_file.read_text(encoding="utf-8")
            self.assertNotIn(valid_tok, log_text)
            outcomes = [json.loads(line)["outcome"] for line in log_text.splitlines()]
            self.assertIn("refused_missing_approval_token", outcomes)
            self.assertIn("refused_invalid_approval_signature", outcomes)
            self.assertIn("refused_expired_approval_token", outcomes)
            self.assertIn("refused_approval_remediation_mismatch", outcomes)
            self.assertIn("refused_approval_data_dir_mismatch", outcomes)
            self.assertIn("refused_approval_prerequisites_stale", outcomes)

    def test_prerequisites_digest_tracks_lock_and_db_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "node-data"
            locks = data_dir / "node_locks"
            locks.mkdir(parents=True)
            d0 = doctor_remediation.compute_prerequisites_digest("check_clear_stale_node_lock", {"data_dir": str(data_dir)})
            lock_file = locks / "worker.lock"
            lock_file.write_text("12345\n", encoding="utf-8")
            d1 = doctor_remediation.compute_prerequisites_digest("check_clear_stale_node_lock", {"data_dir": str(data_dir)})
            self.assertNotEqual(d0, d1)

            lock_file.write_text("54321\n", encoding="utf-8")
            d2 = doctor_remediation.compute_prerequisites_digest("check_clear_stale_node_lock", {"data_dir": str(data_dir)})
            self.assertNotEqual(d1, d2)

            db_path = data_dir / "workbench.sqlite3"
            conn = sqlite3.connect(str(db_path))
            conn.execute("CREATE TABLE t (id INTEGER)")
            conn.commit()
            conn.close()
            d3 = doctor_remediation.compute_prerequisites_digest("init_journal_schema_check", {"data_dir": str(data_dir)})
            conn = sqlite3.connect(str(db_path))
            conn.execute("INSERT INTO t (id) VALUES (1)")
            conn.commit()
            conn.close()
            # Ensure size/mtime change triggers new digest even if SQLite keeps page size identical.
            old_stat = db_path.stat()
            os.utime(db_path, ns=(old_stat.st_atime_ns, old_stat.st_mtime_ns + 1_000_000))
            d4 = doctor_remediation.compute_prerequisites_digest("init_journal_schema_check", {"data_dir": str(data_dir)})
            self.assertNotEqual(d3, d4)

    def test_issue_approval_validates_inputs(self) -> None:
        with self.assertRaises(ValueError):
            doctor_remediation.issue_remediation_approval("bogus_action")
        with self.assertRaises(ValueError):
            doctor_remediation.issue_remediation_approval("create_data_dirs", ttl_s=0)
        with self.assertRaises(ValueError):
            doctor_remediation.issue_remediation_approval("create_data_dirs", ttl_s=99999)
        with self.assertRaises(ValueError):
            doctor_remediation.issue_remediation_approval("create_data_dirs", secret=b"")

    def test_create_data_dirs_partial_failure_and_total_failure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "partial-data"
            real_mkdir = Path.mkdir

            def _partial_mkdir(self: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
                if self.name in {"runs", "tmp"} and self.parent == data_dir.resolve():
                    raise PermissionError(f"Blocked creating {self.name}")
                real_mkdir(self, mode=mode, parents=parents, exist_ok=exist_ok)

            with mock.patch.object(Path, "mkdir", _partial_mkdir):
                res = doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    context={"data_dir": str(data_dir)},
                )
            self.assertEqual(res["status"], "partial_failure")
            created_names = {Path(p).name for p in res["created_paths"]}
            failed_names = {Path(item["path"]).name for item in res["failed_paths"]}
            self.assertIn("journal", created_names)
            self.assertIn("exports", created_names)
            self.assertEqual(failed_names, {"runs", "tmp"})

            fail_dir = Path(tmp) / "total-fail"
            with mock.patch.object(Path, "mkdir", side_effect=PermissionError("disk read-only")):
                res_fail = doctor_remediation.apply_remediation(
                    "create_data_dirs",
                    authorize=True,
                    context={"data_dir": str(fail_dir)},
                )
            self.assertEqual(res_fail["status"], "failed")
            self.assertEqual(res_fail["created_paths"], [])
            self.assertEqual(len(res_fail["failed_paths"]), 6)


class SecH01FreshRedactionRecheckTests(unittest.TestCase):
    def test_fresh_seeded_values_zero_leaks_and_safe_metadata_preserved(self) -> None:
        seeded_serial = "K9LM7744QQ2"
        seeded_udid_modern = "00008120-00AA11BB22CC33DD"
        seeded_udid_legacy = "9f8e7d6c5b4a3210fedcba9876543210abcdef01"
        seeded_user = "zoe_lab_ops"
        seeded_host = "lab-mini-07.internal.local"
        seeded_access_tok = "atk_sample_4829_fresh"
        seeded_client_secret = "cls_sample_9173_fresh"
        seeded_session_id = "sid_sample_6641_fresh"
        seeded_url_user = "svc_uploader_99"
        seeded_url_pass = "P@ssSample!77"
        seeded_team = "Z9Y8X7W6V5"
        seeded_dev_repo = "OtherTool-PrivateVault"
        keep_commit = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"

        report = {
            "schema_version": "canvas.doctor/2",
            "git_commit": keep_commit,
            "host": {
                "hostname": seeded_host,
                "username": seeded_user,
                "device_serial": seeded_serial,
                "udid": seeded_udid_modern,
            },
            "session_id": seeded_session_id,
            "client_secret": seeded_client_secret,
            "session": "not_opened",
            "checks": [
                {
                    "id": "IOS-SIGNING",
                    "domain": "ios",
                    "status": "failed",
                    "observed": f"log_{seeded_serial}_{seeded_user}.json",
                    "expected": "clean",
                    "evidence": (
                        f"GET https://{seeded_url_user}:{seeded_url_pass}@api.example.test/oauth"
                        f"?access_token={seeded_access_tok}&client_secret={seeded_client_secret}&session_id={seeded_session_id}\n"
                        f"Path C:\\Dev\\{seeded_dev_repo}\\captures\\dump_{seeded_udid_modern}_{seeded_serial}.bin\n"
                        f"Legacy dump_{seeded_udid_legacy}_raw.log\n"
                        f"POSIX /Users/bob_other_proj/proj/trace_{seeded_user}.txt\n"
                        f"Traceback (most recent call last):\n"
                        f'  File "C:\\Users\\{seeded_user}\\repo\\runner.py", line 42, in run\n'
                        f"    raise RuntimeError('host={seeded_host} adb -s {seeded_serial} team={seeded_team}')\n"
                        f"loopback=127.0.0.1 rfc5737=192.0.2.10 lan=10.24.36.48"
                    ),
                    "nested": {
                        f"capture_{seeded_serial}_{seeded_user}.log": [
                            {"detail": f"client_secret={seeded_client_secret}; session_id={seeded_session_id}"},
                            {"udid_file": f"snap_{seeded_udid_modern}.png"},
                        ]
                    },
                    "explanation": "Simulated redaction recheck.",
                    "remediation": "",
                    "blocking": True,
                }
            ],
        }

        with tempfile.TemporaryDirectory(prefix="puma-doc-sec-") as td:
            out_file = Path(td) / f"bundle_{seeded_serial}.json"
            bundle = doctor_remediation.export_sanitised_bundle(report, output_path=out_file)
            written_text = out_file.read_text(encoding="utf-8")
            written_obj = json.loads(written_text)

        forbidden = (
            seeded_serial,
            seeded_udid_modern,
            seeded_udid_legacy,
            seeded_user,
            seeded_host,
            seeded_access_tok,
            seeded_client_secret,
            seeded_session_id,
            seeded_url_user,
            seeded_url_pass,
            seeded_team,
            seeded_dev_repo,
            "bob_other_proj",
            "10.24.36.48",
            td,
        )
        for value in forbidden:
            self.assertNotIn(value, written_text, f"Leaked seeded secret/identifier: {value!r}")

        # Verify safe metadata preserved verbatim.
        self.assertEqual(written_obj["schema_version"], "canvas.doctor.bundle/1")
        canonical = json.dumps(written_obj["report"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        expected_sha = hashlib.sha256(canonical).hexdigest()
        self.assertEqual(written_obj["sanitised_sha256"], expected_sha)
        self.assertEqual(bundle["sanitised_sha256"], expected_sha)
        self.assertEqual(written_obj["report"]["schema_version"], "canvas.doctor/2")
        self.assertEqual(written_obj["report"]["git_commit"], keep_commit)
        self.assertEqual(written_obj["report"]["session"], "not_opened")
        self.assertEqual(written_obj["report"]["checks"][0]["id"], "IOS-SIGNING")
        self.assertEqual(written_obj["report"]["checks"][0]["status"], "failed")
        evidence = written_obj["report"]["checks"][0]["evidence"]
        self.assertIn("127.0.0.1", evidence)
        self.assertIn("192.0.2.10", evidence)
        self.assertIn("<DEV_WORKSPACE>", evidence)
        self.assertIn("<USER_HOME>", evidence)
        self.assertIn("<DEVICE_ID>", evidence)
        self.assertIn("<LAN_IP>", evidence)
        self.assertIn("<EXPORT_DIR>", written_obj["output_path"])
        self.assertNotIn(seeded_serial, written_obj["output_path"])

    def test_prefixed_keys_link_local_userinfo_project_paths_and_short_username_scrubbed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-doc-redact-") as td:
            out_path = Path(td) / "diag_bob_export.json"
            sample = {
                "schema_version": "canvas.doctor/2",
                "phone_serial": "R5CW9123XYZ",
                "local_hostname": "LabForensicBox",
                "owner_username": "bob",
                "target_udid": "synthetic-udid-9988",
                "ios_hint": "ios",
                "details": (
                    "Echo phone=R5CW9123XYZ host=LabForensicBox user=bob udid=synthetic-udid-9988 "
                    "ll4=169.254.12.34 ll6=fe80::1a2b:3c4d%en0 "
                    "url=https://alice@example.org/api path=C:\\Projects\\Case42\\notes.txt"
                ),
            }
            bundle = doctor_remediation.export_sanitised_bundle(sample, output_path=out_path)
            written = out_path.read_text(encoding="utf-8")
            for forbidden in (
                "R5CW9123XYZ",
                "LabForensicBox",
                "synthetic-udid-9988",
                "169.254.12.34",
                "fe80::1a2b:3c4d",
                "alice@",
                "C:\\Projects\\Case42\\notes.txt",
                "diag_bob_export.json",
                "bob",
            ):
                self.assertNotIn(forbidden, written, f"Residual leak: {forbidden!r}")
            self.assertEqual(bundle["report"]["ios_hint"], "ios")
            self.assertIn("<USERNAME>", bundle["output_path"])


class TestServerDoctorAuthAndApproval(unittest.TestCase):
    """HTTP integration tests for GET token gating and remediation preview/approval enforcement."""

    def setUp(self) -> None:
        import threading
        import server as srv
        import workbench as wb

        self._srv = srv
        self._wb = wb
        self._tmpdir = tempfile.TemporaryDirectory(prefix="puma-doc-http-")
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        self.httpd = srv.FarmHTTPServer(("127.0.0.1", 0), srv.Handler)
        self.httpd.preview = False
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)
        self._wb.DATA = self._orig_data
        self._wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None, *, token: str | None = None):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        headers = {"Host": f"127.0.0.1:{self.port}"}
        if token is not None:
            headers["X-PUMA-Token"] = token
        data = None
        if method == "POST":
            headers["Content-Type"] = "application/json"
            data = json.dumps(body or {}).encode("utf-8")
        req = Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=15) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_doctor_full_and_runtime_status_require_token(self) -> None:
        for route in ("/api/doctor/full", "/api/runtime/status"):
            st_none, _ = self._req("GET", route, token=None)
            self.assertEqual(st_none, 403, route)
            st_bad, _ = self._req("GET", route, token="wrong-token")
            self.assertEqual(st_bad, 403, route)
            st_ok, payload = self._req("GET", route, token=self._srv.TOKEN)
            self.assertEqual(st_ok, 200, route)
            self.assertIsInstance(payload, dict)

    def test_remediate_preview_guard_dry_run_side_effect_free_and_approval_token(self) -> None:
        log_file = Path(self._tmpdir.name) / "doctor_remediation.jsonl"

        # Preview mode blocks mutating remediations but permits side-effect-free dry_run.
        self.httpd.preview = True
        st_block, _ = self._req(
            "POST",
            "/api/doctor/remediate",
            {"remediation_id": "create_data_dirs", "authorize": True, "dry_run": False},
            token=self._srv.TOKEN,
        )
        self.assertEqual(st_block, 403)
        st_prev_dry, prev_dry = self._req(
            "POST",
            "/api/doctor/remediate",
            {"remediation_id": "create_data_dirs", "authorize": False, "dry_run": True},
            token=self._srv.TOKEN,
        )
        self.assertEqual(st_prev_dry, 200)
        self.assertEqual(prev_dry["status"], "dry_run")
        self.assertFalse(log_file.exists())

        # Normal mode requires approval_token issued by dry_run for non-guidance actions.
        self.httpd.preview = False
        st_missing, _ = self._req(
            "POST",
            "/api/doctor/remediate",
            {"remediation_id": "create_data_dirs", "authorize": True, "dry_run": False},
            token=self._srv.TOKEN,
        )
        self.assertEqual(st_missing, 403)
        self.assertTrue(log_file.exists())
        log_before_dry = log_file.read_bytes()

        st_dry, dry = self._req(
            "POST",
            "/api/doctor/remediate",
            {"remediation_id": "create_data_dirs", "authorize": False, "dry_run": True},
            token=self._srv.TOKEN,
        )
        self.assertEqual(st_dry, 200)
        tok = dry["approval"]["approval_token"]
        self.assertTrue(tok)
        self.assertEqual(log_file.read_bytes(), log_before_dry)

        st_apply, applied = self._req(
            "POST",
            "/api/doctor/remediate",
            {
                "remediation_id": "create_data_dirs",
                "authorize": True,
                "dry_run": False,
                "approval_token": tok,
            },
            token=self._srv.TOKEN,
        )
        self.assertEqual(st_apply, 200)
        self.assertIn(applied["status"], ("applied", "already_satisfied", "no_op"))

        st_guid, guid = self._req(
            "POST",
            "/api/doctor/remediate",
            {"remediation_id": "guidance_apple_signing", "authorize": True, "dry_run": False},
            token=self._srv.TOKEN,
        )
        self.assertEqual(st_guid, 200)
        self.assertEqual(guid["status"], "guidance")


if __name__ == "__main__":
    unittest.main()
