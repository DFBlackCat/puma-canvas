"""Chaos, security, and performance baseline suite for remote nodes and Doctor (0.9.0-rc.1).

Exercises real production modules directly with deterministic fault injection,
in-process loopback HTTP/TLS servers, temporary SQLite databases, and synthetic
identifiers only. Never touches physical handsets or commits host state.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import journal_store
import workbench as wb
from puma_canvas import (
    capability_model,
    doctor,
    doctor_remediation,
    farm_service,
    ios_smoke,
    remote_client,
    remote_node,
    runtime_manager as rm,
)


def _process_rss_bytes() -> int | None:
    """Return current process RSS in bytes via OS API without external deps."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            class _ProcessMemoryCounters(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = _ProcessMemoryCounters()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.windll.kernel32
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            handle = kernel32.GetCurrentProcess()
            fn = getattr(kernel32, "K32GetProcessMemoryInfo", None) or ctypes.windll.psapi.GetProcessMemoryInfo
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wintypes.DWORD]
            fn.restype = wintypes.BOOL
            if fn(handle, ctypes.byref(counters), counters.cb):
                return int(counters.WorkingSetSize)
        except Exception:
            return None
        return None
    try:
        import resource

        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(rss if sys.platform == "darwin" else rss * 1024)
    except Exception:
        return None


def _all_green_darwin_probes(**overrides: object) -> dict[str, object]:
    """Deterministic all-passing Darwin probes; override fields per scenario."""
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


def _check_map(report: dict[str, object]) -> dict[str, dict[str, object]]:
    checks = report["checks"]
    assert isinstance(checks, list)
    return {str(c["id"]): c for c in checks}


def _fake_probe_payload(
    *,
    executable: str = "/opt/test/bin/python3.12",
    version: str = "3.12.6",
    system: str = "Darwin",
    mac_ver: list | None = None,
    ensurepip: dict | None = None,
    packaging_probe: dict | None = None,
    truststore_probe: dict | None = None,
    packages: dict | None = None,
) -> dict[str, object]:
    vparts = [int(p) for p in version.split(".")[:3]]
    return {
        "executable": executable,
        "real_path": executable,
        "version": version,
        "version_info": vparts,
        "architecture": "arm64" if system == "Darwin" else "AMD64",
        "pointer_bits": 64,
        "system": system,
        "release": "24.3.0" if system == "Darwin" else "11",
        "mac_ver": mac_ver if mac_ver is not None else ["15.3.1", ["", "", ""], "arm64"],
        "ensurepip": ensurepip
        if ensurepip is not None
        else {"importable": True, "version": "25.0", "error_type": None, "error": None},
        "packaging_probe": packaging_probe
        if packaging_probe is not None
        else {"status": "ok", "sample_tags": ["macosx_15_0_arm64"], "error_type": None, "error": None},
        "truststore_probe": truststore_probe
        if truststore_probe is not None
        else {"status": "ok", "source": "truststore", "error_type": None, "error": None},
        "packages": packages
        if packages is not None
        else {"pumapy": "7.1.0", "lxml": "6.2.1", "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"},
    }


def _make_runtime_runner(
    *,
    probe_payload: dict[str, object] | None = None,
    probe_rc: int = 0,
    probe_err: str = "",
    ensurepip_rc: int = 0,
    ensurepip_out: str = "pip 25.0",
    ensurepip_err: str = "",
    sw_vers_out: str = "15.3.1\n",
    ios_probe: dict[str, object] | None = None,
):
    payload = probe_payload or _fake_probe_payload()
    ios_obj = ios_probe or {
        "module": "puma.apps.ios.safari",
        "importable": True,
        "error_type": None,
        "error": None,
    }

    def runner(cmd: list[str], timeout_s: float = 15.0) -> tuple[int, str, str]:
        joined = " ".join(cmd)
        if "-m" in cmd and "ensurepip" in cmd:
            return ensurepip_rc, ensurepip_out, ensurepip_err
        if cmd[:2] == ["sw_vers", "-productVersion"]:
            return 0, sw_vers_out, ""
        if "puma.apps.ios.safari" in joined:
            if probe_rc != 0:
                return probe_rc, "", probe_err
            return 0, json.dumps(ios_obj), ""
        if "mac_platforms" in joined:
            if probe_rc != 0:
                return probe_rc, "", probe_err
            return 0, json.dumps(payload), ""
        if "--version" in cmd and os.path.basename(cmd[0]).lower().startswith("uv"):
            return 0, "uv 0.6.12\n", ""
        if "--version" in cmd and "appium" in os.path.basename(cmd[0]).lower():
            return 0, "2.15.0\n", ""
        if "driver" in cmd and "list" in cmd:
            return 0, json.dumps({"xcuitest": {"pkgName": "appium-xcuitest-driver"}}), ""
        if cmd[0] == "ps" or "Get-CimInstance" in joined:
            return 0, "", ""
        return 127, "", f"Unexpected command in test runner: {cmd}"

    return runner


def _make_synthetic_bundle(bundle_dir: Path) -> tuple[Path, Path]:
    """Create a valid minimal offline bundle matching canvas.offline-bundle/1."""
    wheels_dir = bundle_dir / "wheels"
    wheels_dir.mkdir(parents=True, exist_ok=True)
    whl_path = wheels_dir / "demo_pkg-1.0.0-py3-none-any.whl"
    with zipfile.ZipFile(whl_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("demo_pkg-1.0.0.dist-info/METADATA", "Metadata-Version: 2.3\nName: demo-pkg\nVersion: 1.0.0\nLicense-Expression: MIT\n\n")
        zf.writestr("demo_pkg-1.0.0.dist-info/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        zf.writestr("demo_pkg-1.0.0.dist-info/RECORD", "")
    whl_sha = hashlib.sha256(whl_path.read_bytes()).hexdigest()

    lock_path = bundle_dir / "requirements.lock"
    lock_path.write_text(f"demo-pkg==1.0.0 \\\n    --hash=sha256:{whl_sha}\n", encoding="utf-8")

    sbom_path = bundle_dir / "sbom.cdx.json"
    sbom_path.write_text(
        json.dumps(rm.generate_sbom(REPO_ROOT, lock_file=lock_path, wheelhouse_dir=wheels_dir), indent=2) + "\n",
        encoding="utf-8",
    )
    licence_path = bundle_dir / "LICENCE_REGISTER.md"
    licence_path.write_text("# Licence register\n\n- demo-pkg==1.0.0: MIT\n", encoding="utf-8")

    entries = []
    for rel in ("wheels/demo_pkg-1.0.0-py3-none-any.whl", "requirements.lock", "sbom.cdx.json", "LICENCE_REGISTER.md"):
        p = bundle_dir / Path(*rel.split("/"))
        raw = p.read_bytes()
        entries.append({
            "path": rel,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "size_bytes": len(raw),
            "role": "wheel" if rel.endswith(".whl") else "metadata",
        })
    manifest = {
        "schema_version": rm.BUNDLE_SCHEMA_VERSION,
        "lock_file": "requirements.lock",
        "wheelhouse_dir": "wheels",
        "sbom_file": "sbom.cdx.json",
        "licence_register_file": "LICENCE_REGISTER.md",
        "files": entries,
    }
    (bundle_dir / rm.BUNDLE_MANIFEST_FILENAME).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return bundle_dir, whl_path


class _IsolatedControllerMixin:
    """Isolate workbench.DATA and farm/journal schemas in a temp directory."""

    def _setup_controller(self) -> Path:
        self._tmp = tempfile.TemporaryDirectory(prefix="puma-chaos-")
        self.tmp_dir = Path(self._tmp.name).resolve()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = self.tmp_dir / "controller-data"
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.PREVIEW_ONLY = False
        wb.setup()
        farm_service.ensure_schema()
        with wb.transaction() as db:
            journal_store.ensure_schema(db)
        return wb.DATA

    def _teardown_controller(self) -> None:
        journal_store.clear_dataset_meta_cache()
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmp.cleanup()


class _LoopbackNodeServer:
    """Manage an in-process ThreadingHTTPServer for fast, deterministic node tests."""

    def __init__(
        self,
        workdir: Path,
        *,
        node_id: str = "node-chaos-1",
        token: str = "synthetic-node-token-9999",
        allow_fault_injection: bool = True,
        platform_target: str = "ios",
    ) -> None:
        self.runtime = remote_node.RemoteNodeRuntime(
            node_id=node_id,
            platform_target=platform_target,
            workdir=workdir,
            auth_token=token,
            allow_fault_injection=allow_fault_injection,
        )
        self.server = remote_node.build_http_server("127.0.0.1", 0, self.runtime)
        self.port = int(self.server.server_address[1])
        self.url = f"http://127.0.0.1:{self.port}"
        self.token = token
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "_LoopbackNodeServer":
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._thread.join(timeout=5.0)


class TestRuntimePythonChaos(unittest.TestCase):
    """Runtime and Python fault injection across runtime_manager, doctor, and capability_model."""

    def test_missing_python_executable_fails_actionably(self) -> None:
        runner = _make_runtime_runner(probe_rc=127, probe_err="Executable not found: /missing/python3.12")
        report = rm.diagnose_runtime(
            project_root=REPO_ROOT,
            python_exe="/missing/python3.12",
            runner=runner,
            scan_processes=False,
        )
        self.assertEqual(report["summary_status"], "blocked")
        self.assertFalse(report["platform_probe"]["ready_for_install"])
        finding_codes = {f["code"] for f in report["platform_probe"]["findings"]}
        issue_codes = {i["code"] for i in report["issues"]}
        self.assertIn("interpreter_probe_failed", finding_codes)
        self.assertIn("python_version_unknown", issue_codes)

    def test_wrong_python_below_311_rejected(self) -> None:
        payload = _fake_probe_payload(executable="/usr/bin/python3", version="3.9.6")
        runner = _make_runtime_runner(probe_payload=payload)
        rt = rm.diagnose_runtime(
            project_root=REPO_ROOT,
            python_exe="/usr/bin/python3",
            runner=runner,
            scan_processes=False,
        )
        self.assertEqual(rt["summary_status"], "blocked")
        self.assertFalse(rt["interpreter"]["supports_pumapy"])
        self.assertFalse(rt["interpreter"]["supports_canvas"])
        self.assertFalse(rt["platform_probe"]["ready_for_install"])
        self.assertIn("python_below_pumapy_minimum", {i["code"] for i in rt["issues"]})

        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(python_version="3.9.6", python_version_info=(3, 9, 6)))
        self.assertEqual(doc["overall_status"], "failed")
        chk = _check_map(doc)["PY-INTERPRETER"]
        self.assertEqual(chk["status"], "failed")
        self.assertTrue(chk["blocking"])
        self.assertTrue(chk["remediation"])

    def test_multiple_interpreters_explicit_selection_no_silent_fallback(self) -> None:
        py39 = _fake_probe_payload(executable="/usr/bin/python3", version="3.9.6")
        py312 = _fake_probe_payload(executable="/opt/venv/bin/python3.12", version="3.12.6")

        def multi_runner(cmd: list[str], timeout_s: float = 15.0) -> tuple[int, str, str]:
            if cmd[0] == "/usr/bin/python3":
                return _make_runtime_runner(probe_payload=py39)(cmd, timeout_s)
            if cmd[0] == "/opt/venv/bin/python3.12":
                return _make_runtime_runner(probe_payload=py312)(cmd, timeout_s)
            return 127, "", f"Unexpected interpreter: {cmd[0]}"

        bad = rm.diagnose_runtime(project_root=REPO_ROOT, python_exe="/usr/bin/python3", runner=multi_runner, scan_processes=False)
        good = rm.diagnose_runtime(project_root=REPO_ROOT, python_exe="/opt/venv/bin/python3.12", runner=multi_runner, scan_processes=False)
        self.assertEqual(bad["interpreter"]["version"], "3.9.6")
        self.assertEqual(bad["summary_status"], "blocked")
        self.assertEqual(good["interpreter"]["version"], "3.12.6")
        self.assertEqual(good["summary_status"], "ready")

    def test_missing_pip_and_ensurepip_failure(self) -> None:
        doc_no_pip = doctor.run_full_doctor(probes=_all_green_darwin_probes(pip_ok=False, pip_version="missing"))
        self.assertEqual(_check_map(doc_no_pip)["PY-PIP"]["status"], "warning")
        self.assertNotEqual(doc_no_pip["overall_status"], "passed")

        payload = _fake_probe_payload(
            ensurepip={"importable": False, "version": None, "error_type": "ModuleNotFoundError", "error": "No module named 'ensurepip'"}
        )
        runner = _make_runtime_runner(probe_payload=payload, ensurepip_rc=1, ensurepip_out="", ensurepip_err="No module named ensurepip")
        probe = rm.probe_python_platform_metadata("/opt/test/bin/python3.12", runner=runner, env_override={})
        self.assertFalse(probe["ensurepip"]["available"])
        self.assertEqual(probe["ensurepip"]["status"], "failed")
        self.assertFalse(probe["ready_for_install"])
        self.assertIn("ensurepip_unavailable", {f["code"] for f in probe["findings"]})

        doc_no_ep = doctor.run_full_doctor(probes=_all_green_darwin_probes(ensurepip_ok=False, ensurepip_error="ensurepip missing"))
        self.assertEqual(_check_map(doc_no_ep)["PY-ENSUREPIP"]["status"], "failed")
        self.assertEqual(doc_no_ep["overall_status"], "failed")

    def test_empty_mac_ver_triggers_value_error_without_spoofing(self) -> None:
        payload = _fake_probe_payload(
            system="Darwin",
            mac_ver=["", ["", "", ""], "arm64"],
            packaging_probe={"status": "error", "sample_tags": [], "error_type": "ValueError", "error": "invalid literal for int() with base 10: ''"},
            truststore_probe={"status": "error", "source": "pip._vendor.truststore._macos", "error_type": "ValueError", "error": "invalid literal for int() with base 10: ''"},
        )
        runner = _make_runtime_runner(probe_payload=payload, sw_vers_out="15.3.1\n")
        probe = rm.probe_python_platform_metadata(
            "/opt/test/bin/python3.12",
            runner=runner,
            mac_ver_override=("", ("", "", ""), "arm64"),
            sw_vers_override="15.3.1",
            env_override={},
        )
        self.assertFalse(probe["ready_for_install"])
        self.assertFalse(probe["os_version_spoofed"])
        self.assertFalse(probe["system_version_compat_modified"])
        mac_findings = [f for f in probe["findings"] if f["code"] == "macos_empty_version_string"]
        self.assertEqual(len(mac_findings), 1)
        self.assertIn("ValueError: invalid literal for int() with base 10: ''", mac_findings[0]["error_signature"])

        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(mac_ver=""))
        self.assertEqual(_check_map(doc)["PY-MAC-VER"]["status"], "failed")
        self.assertEqual(doc["overall_status"], "failed")
        self.assertEqual(doctor._exit_code_for_report(doc), 2)

    def test_unsupported_pumapy_version_mismatch(self) -> None:
        payload = _fake_probe_payload(packages={"pumapy": "6.0.0", "lxml": "6.2.1", "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"})
        runner = _make_runtime_runner(probe_payload=payload)
        rt = rm.diagnose_runtime(project_root=REPO_ROOT, python_exe="/opt/test/bin/python3.12", runner=runner, scan_processes=False)
        self.assertNotEqual(rt["summary_status"], "ready")
        self.assertFalse(rt["packages"]["pumapy"]["matches_pin"])
        self.assertIn("pumapy_version_mismatch", {i["code"] for i in rt["issues"]})

        # Doctor fails closed on pumapy pin mismatch (blocking=True, exit code 2).
        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(puma_version="6.0.0"))
        pv = _check_map(doc)["PY-PUMA-VERSION"]
        self.assertEqual(pv["status"], "failed")
        self.assertEqual(doc["overall_status"], "failed")
        self.assertTrue(pv["blocking"])
        self.assertEqual(doctor._exit_code_for_report(doc), 2)
        qstate, _constraints = remote_node.compute_qualification_state(doc)
        self.assertNotEqual(qstate, "qualified")

        # Capability preflight rejects mismatched pumapy strictly as incompatible.
        pre = capability_model.preflight_mission(
            {"steps": [{"intent": "browser.visit_url_new_tab"}]},
            target_platform="ios",
            node_capabilities={"host_os": "Darwin", "platforms": ["ios"], "pumapy_version": "6.0.0"},
        )
        self.assertFalse(pre["compatible"])
        self.assertEqual(pre["status"], "incompatible")

    def test_missing_puma_ios_import_blocks_ios_readiness(self) -> None:
        runner = _make_runtime_runner(
            ios_probe={
                "module": "puma.apps.ios.safari",
                "importable": False,
                "error_type": "ModuleNotFoundError",
                "error": "No module named 'puma.apps.ios'",
            }
        )
        rt = rm.diagnose_runtime(project_root=REPO_ROOT, python_exe="/opt/test/bin/python3.12", runner=runner, scan_processes=False)
        self.assertFalse(rt["ios_readiness"]["importable"])

        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(puma_ios_import_ok=False, puma_ios_import_error="ModuleNotFoundError"))
        self.assertEqual(_check_map(doc)["IOS-PUMA-IOS-IMPORT"]["status"], "failed")
        self.assertEqual(doc["overall_status"], "failed")

        with tempfile.TemporaryDirectory(prefix="puma-ios-miss-") as tmp:
            orig_ver = ios_smoke.importlib.metadata.version

            def _missing_puma(pkg: str) -> str:
                if pkg == "pumapy":
                    raise ios_smoke.importlib.metadata.PackageNotFoundError("pumapy")
                return orig_ver(pkg)

            with mock.patch("puma_canvas.ios_smoke.importlib.metadata.version", side_effect=_missing_puma):
                res = ios_smoke.run_safari_smoke(
                    udid="SYNTH-UDID-0001",
                    output_dir=Path(tmp) / "out",
                    host_platform="darwin",
                    which_fn=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None,
                    appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                    safari_factory=None,
                )
            self.assertNotEqual(res["status"], "passed")
            self.assertEqual(res["status"], "blocked_prerequisites")

    def test_dependency_incompatibility_and_failed_validation_preserve_runtime(self) -> None:
        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(deps={"lxml": None, "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"}))
        self.assertEqual(_check_map(doc)["PY-DEPS"]["status"], "failed")
        self.assertEqual(doc["overall_status"], "failed")

        with tempfile.TemporaryDirectory(prefix="puma-rt-val-") as tmp:
            target = Path(tmp) / "managed-rt"
            init = rm.stage_runtime_install(
                target,
                installer_fn=lambda d, **_kw: (d / "sentinel.txt").write_text("v1", encoding="utf-8"),
                validator_fn=lambda _d: True,
            )
            self.assertTrue(init["ok"])

            def _bad_validator(_staging: Path) -> dict[str, object]:
                return {"ok": False, "reason": "pip check: lxml 4.0 conflicts with pumapy 7.1.0"}

            upgraded = rm.stage_runtime_install(
                target,
                installer_fn=lambda d, **_kw: (d / "sentinel.txt").write_text("v2", encoding="utf-8"),
                validator_fn=_bad_validator,
            )
            self.assertFalse(upgraded["ok"])
            self.assertEqual(upgraded["status"], "validation_failed")
            self.assertTrue(upgraded["target_preserved"])
            self.assertEqual((target / "sentinel.txt").read_text(encoding="utf-8"), "v1")
            leftovers = [p for p in Path(tmp).iterdir() if ".staging-" in p.name]
            self.assertEqual(leftovers, [])

    def test_corrupt_bundle_hash_mismatch_and_interrupted_install(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-bundle-bad-") as tmp:
            root = Path(tmp)
            bundle_dir, whl_path = _make_synthetic_bundle(root / "bundle")
            good = rm.verify_offline_bundle(bundle_dir)
            self.assertTrue(good["verified"])

            # Flip bytes in the wheel to simulate interrupted/corrupted transfer.
            whl_path.write_bytes(whl_path.read_bytes() + b"CORRUPT")
            bad = rm.verify_offline_bundle(bundle_dir)
            self.assertFalse(bad["verified"])
            self.assertTrue(bad["hash_mismatches"])

            target = root / "rt"
            refused = rm.stage_runtime_install(target, bundle_dir=bundle_dir)
            self.assertFalse(refused["ok"])
            self.assertEqual(refused["reason"], "offline_bundle_verification_failed")
            self.assertFalse(target.exists())

            # Interrupted installer mid-upgrade preserves prior managed runtime.
            ok_init = rm.stage_runtime_install(
                target,
                installer_fn=lambda d, **_kw: (d / "state.txt").write_text("good", encoding="utf-8"),
                validator_fn=lambda _d: True,
            )
            self.assertTrue(ok_init["ok"])

            def _crash_installer(_d: Path, **_kw: object) -> None:
                raise RuntimeError("Simulated interrupted extraction")

            crashed = rm.stage_runtime_install(target, installer_fn=_crash_installer, validator_fn=lambda _d: True)
            self.assertFalse(crashed["ok"])
            self.assertEqual(crashed["status"], "failed")
            self.assertTrue(crashed["target_preserved"])
            self.assertEqual((target / "state.txt").read_text(encoding="utf-8"), "good")


class TestHostAppiumIosChaos(unittest.TestCase):
    """Host, Appium, signing, disk, and output directory fault scenarios."""

    def test_missing_appium_never_passes(self) -> None:
        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(appium_status="not_reachable", ios_appium_status="not_reachable"))
        cmap = _check_map(doc)
        self.assertEqual(cmap["AND-DRIVER"]["status"], "not_tested")
        self.assertEqual(cmap["IOS-APPIUM"]["status"], "not_tested")
        self.assertNotEqual(doc["overall_status"], "passed")
        self.assertEqual(doctor._exit_code_for_report(doc), 3)

    def test_port_conflict_blocks_doctor(self) -> None:
        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(port_states={8765: "conflict", 4723: "free", 8100: "free"}))
        chk = _check_map(doc)["HOST-PORTS"]
        self.assertEqual(chk["status"], "failed")
        self.assertTrue(chk["blocking"])
        self.assertEqual(doc["overall_status"], "failed")
        self.assertIn("8765", chk["explanation"])

    def test_missing_xcuitest_driver_blocks_ios(self) -> None:
        doc = doctor.run_full_doctor(probes=_all_green_darwin_probes(xcuitest_ok=False))
        chk = _check_map(doc)["IOS-XCUITEST"]
        self.assertEqual(chk["status"], "failed")
        self.assertTrue(chk["blocking"])
        self.assertEqual(doc["overall_status"], "failed")

    def test_wda_and_signing_failure_blocks_mission_pillar(self) -> None:
        doc = doctor.run_full_doctor(
            probes=_all_green_darwin_probes(
                ios_signing_ok=False,
                ios_signing_error="No Apple Development identity found.",
                wda_build_status="failed",
                wda_build_detail="Signing failed.",
                wda_health_status="failed",
                wda_health_detail="Loopback 8100 refused connection.",
            )
        )
        cmap = _check_map(doc)
        for cid in ("IOS-SIGNING", "IOS-WDA-BUILD", "IOS-WDA-HEALTH"):
            self.assertEqual(cmap[cid]["status"], "failed")
            self.assertEqual(cmap[cid]["remediation_id"], "guidance_apple_signing")
        self.assertEqual(doc["readiness"]["mission_compatibility"]["status"], "failed")
        self.assertEqual(doc["overall_status"], "failed")

    def test_disk_exhaustion_warning_and_critical_floor(self) -> None:
        low_warn = doctor.run_full_doctor(probes=_all_green_darwin_probes(disk_free_bytes=1024 * 1024 * 1024))
        self.assertEqual(_check_map(low_warn)["HOST-DISK"]["status"], "warning")
        self.assertNotEqual(low_warn["overall_status"], "passed")

        low_fail = doctor.run_full_doctor(probes=_all_green_darwin_probes(disk_free_bytes=128 * 1024 * 1024))
        chk = _check_map(low_fail)["HOST-DISK"]
        self.assertEqual(chk["status"], "failed")
        self.assertEqual(chk["severity"], "critical")
        self.assertEqual(low_fail["readiness"]["runtime_ready"]["status"], "failed")
        self.assertEqual(low_fail["overall_status"], "failed")

    def test_inaccessible_output_directory_fails_canvas_outputs(self) -> None:
        injected = doctor.run_full_doctor(probes=_all_green_darwin_probes(canvas_outputs_writable=False, canvas_outputs_error="PermissionError: Read-only volume"))
        chk = _check_map(injected)["CANVAS-OUTPUTS"]
        self.assertEqual(chk["status"], "failed")
        self.assertTrue(chk["blocking"])
        self.assertEqual(chk["remediation_id"], "create_data_dirs")
        self.assertEqual(injected["overall_status"], "failed")

        # Verify live _probe_dir_writable OSError path without relying on POSIX chmod semantics.
        with tempfile.TemporaryDirectory(prefix="puma-ro-out-") as tmp:
            target = Path(tmp) / "ro-data"
            target.mkdir()
            with mock.patch("puma_canvas.doctor.tempfile.NamedTemporaryFile", side_effect=PermissionError("Read-only filesystem")):
                live = doctor.run_full_doctor(data_dir=target, probes={"os_name": "Windows", "sys_platform": "win32", "arch": "AMD64"})
            live_chk = _check_map(live)["CANVAS-OUTPUTS"]
            self.assertEqual(live_chk["status"], "failed")
            self.assertIn("PermissionError", live_chk["evidence"])
            self.assertEqual(live["overall_status"], "failed")

    def test_ios_smoke_exception_cleans_up_and_attributes_upstream(self) -> None:
        quit_called = {"count": 0}

        class _BrokenSafari:
            def __init__(self, *_args: object, **_kwargs: object) -> None:
                self.driver = type("D", (), {"driver": self})()
                self.app_popups = []

            def visit_url_new_tab(self, _url: str) -> None:
                raise RuntimeError("Simulated WDA session crash")

            def quit(self) -> None:
                quit_called["count"] += 1

        with tempfile.TemporaryDirectory(prefix="puma-ios-fail-") as tmp:
            res = ios_smoke.run_safari_smoke(
                udid="SYNTH-IOS-0002",
                output_dir=Path(tmp) / "out",
                host_platform="darwin",
                which_fn=lambda name: f"/usr/bin/{name}" if name in {"xcrun", "xcodebuild"} else None,
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=lambda *a, **kw: _BrokenSafari(*a, **kw),
            )
            self.assertEqual(res["status"], "failed")
            self.assertEqual(res["native"]["teardown_status"], "quit_ok")
            self.assertEqual(quit_called["count"], 1)
            self.assertEqual(res["divergence_classification"], "native_failure_upstream_or_env")


class TestDeviceNodeNetworkChaos(_IsolatedControllerMixin, unittest.TestCase):
    """Device disconnect, offline node, mid-action drop, dedup, partial, journal, and restart chaos."""

    def setUp(self) -> None:
        self.data_dir = self._setup_controller()

    def tearDown(self) -> None:
        self._teardown_controller()

    def test_device_disconnect_lock_trust_revocation_and_offline_host(self) -> None:
        doc = doctor.run_full_doctor(
            probes=_all_green_darwin_probes(
                android_auth_status="failed",
                android_auth_detail="ADB device unauthorized.",
                ios_pairing_status="failed",
                ios_pairing_detail="Trust revoked by user.",
                ios_dev_mode_status="failed",
                ios_dev_mode_detail="Developer Mode disabled.",
            )
        )
        self.assertEqual(doc["readiness"]["device_detection"]["status"], "failed")
        self.assertEqual(doc["overall_status"], "failed")

        # Register offline remote host and verify probe_host + get_host_readiness never fabricate online/qualified.
        farm_service.upsert_host({
            "id": "node-offline-1",
            "name": "Offline Lab Node",
            "platform": "ios",
            "endpoint_url": "http://127.0.0.1:1",
            "status": "planned",
        })
        probe_res = farm_service.probe_host("node-offline-1", timeout_s=1.0)
        self.assertFalse(probe_res["reachable"])
        self.assertEqual(probe_res["host"]["status"], "offline")
        self.assertEqual(probe_res["host"]["qualification_state"], "offline")

        readiness = farm_service.get_host_readiness("node-offline-1")
        self.assertFalse(readiness["overall_qualified"])
        self.assertEqual(readiness["pillars"]["session_health"]["status"], "failed")
        self.assertEqual(readiness["pillars"]["node_readiness"]["status"], "failed")
        self.assertIn("host_offline", readiness["blocking_issues"])

    def test_offline_node_executor_returns_remote_unavailable(self) -> None:
        executor = remote_client.make_remote_node_executor(
            {"id": "node-dead", "endpoint_url": "http://127.0.0.1:1", "platform": "ios"},
            token="synthetic-token",
        )
        out_dir = self.tmp_dir / "exec-offline"
        comp = executor(
            {"id": "synthetic", "scenario_run_id": "sr-off", "node_id": "st-1", "steps": [{"action": "synthetic.echo_observation"}]},
            "SYNTH-DEV-1",
            out_dir,
            2.0,
            None,
        )
        self.assertNotEqual(comp.exit_code, 0)
        self.assertEqual(comp.termination_reason, "remote_unavailable")
        bundle = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
        case = next(iter(bundle["scenarios"].values()))
        self.assertEqual(case["status"], "FAIL")
        self.assertEqual(case["observed"]["outcome_status"], "pre_activity_not_started")

    def test_network_interruption_mid_action_is_inconclusive_with_zero_auto_retry(self) -> None:
        # Case A: live loopback node injected with disconnect_mid_action.
        with _LoopbackNodeServer(self.tmp_dir / "node-drop") as srv:
            executor = remote_client.make_remote_node_executor(
                {"id": "node-chaos-1", "endpoint_url": srv.url, "platform": "ios"},
                token=srv.token,
                poll_interval_s=0.02,
            )
            out_a = self.tmp_dir / "exec-drop-a"
            comp_a = executor(
                {
                    "id": "synthetic",
                    "scenario_run_id": "sr-drop",
                    "node_id": "st-drop",
                    "fault": "disconnect_mid_action",
                    "steps": [{"action": "synthetic.echo_observation", "inputs": {"value": "hi"}}],
                },
                "SYNTH-DEV-DROP",
                out_a,
                5.0,
                None,
            )
            self.assertEqual(comp_a.exit_code, 1)
            self.assertEqual(comp_a.termination_reason, "remote_uncertain")
            res_a = json.loads((out_a / "results.json").read_text(encoding="utf-8"))
            case_a = next(iter(res_a["scenarios"].values()))
            self.assertEqual(case_a["status"], "INCONCLUSIVE")
            self.assertEqual(len(srv.runtime._jobs_by_id), 1)

        # Case B: transport ConnectionResetError mid-poll verifies submit_job called exactly once.
        submit_calls = {"count": 0}
        with (
            mock.patch.object(remote_client.RemoteNodeClient, "health", return_value={"ok": True, "contract": remote_node.CONTRACT_VERSION}),
            mock.patch.object(
                remote_client.RemoteNodeClient,
                "submit_job",
                side_effect=lambda _payload: (
                    submit_calls.__setitem__("count", submit_calls["count"] + 1)
                    or (202, {"job_id": "job-drop-poll", "state": "running", "source_occurred_at": "2026-12-29T12:00:00Z", "source_monotonic_seq": 1})
                ),
            ),
            mock.patch.object(remote_client.RemoteNodeClient, "get_job", side_effect=ConnectionResetError("TCP reset mid-poll")),
        ):
            executor = remote_client.make_remote_node_executor(
                {"id": "node-drop-b", "endpoint_url": "http://127.0.0.1:9999", "platform": "ios"},
                token="synthetic-token",
                poll_interval_s=0.01,
            )
            out_b = self.tmp_dir / "exec-drop-b"
            comp_b = executor(
                {"id": "synthetic", "scenario_run_id": "sr-drop-b", "node_id": "st-drop-b", "steps": [{"action": "synthetic.echo_observation"}]},
                "SYNTH-DEV-DROPB",
                out_b,
                3.0,
                None,
            )
            self.assertEqual(comp_b.termination_reason, "remote_disconnect")
            self.assertEqual(submit_calls["count"], 1)
            res_b = json.loads((out_b / "results.json").read_text(encoding="utf-8"))
            case_b = next(iter(res_b["scenarios"].values()))
            self.assertEqual(case_b["status"], "INCONCLUSIVE")

    def test_corrupt_artifact_digest_mismatch_fails_closed_inconclusive(self) -> None:
        with _LoopbackNodeServer(self.tmp_dir / "node-corrupt") as srv:
            executor = remote_client.make_remote_node_executor(
                {"id": "node-chaos-1", "endpoint_url": srv.url, "platform": "ios"},
                token=srv.token,
                poll_interval_s=0.02,
            )
            out_dir = self.tmp_dir / "exec-corrupt"
            comp = executor(
                {
                    "id": "synthetic",
                    "scenario_run_id": "sr-corrupt",
                    "node_id": "st-corrupt",
                    "fault": "corrupt_artifact",
                    "steps": [{"action": "synthetic.write_artifact", "inputs": {"filename": "obs.txt", "content": "clean"}}],
                },
                "SYNTH-DEV-CORR",
                out_dir,
                5.0,
                None,
            )
            self.assertEqual(comp.termination_reason, "artifact_transfer_failed")
            res = json.loads((out_dir / "results.json").read_text(encoding="utf-8"))
            case = next(iter(res["scenarios"].values()))
            self.assertEqual(case["status"], "INCONCLUSIVE")
            self.assertFalse((out_dir / "obs.txt").exists())

    def test_cancellation_mid_delay_never_overwrites_to_passed(self) -> None:
        with _LoopbackNodeServer(self.tmp_dir / "node-cancel") as srv:
            client = remote_client.RemoteNodeClient(srv.url, token=srv.token)
            code, job = client.submit_job({
                "scenario_run_id": "sr-cancel",
                "step_id": "st-1",
                "device_id": "dev-c1",
                "idempotency_key": "idem-cancel-1",
                "action_id": "synthetic.delay",
                "parameters": {"delay_s": 5.0},
            })
            self.assertEqual(code, 202)
            jid = job["job_id"]
            time.sleep(0.08)
            c_code, c_obj = client.cancel_job(jid)
            self.assertEqual(c_code, 200)
            self.assertEqual(c_obj["state"], "cancelled")
            time.sleep(0.15)
            p_code, p_obj = client.get_job(jid)
            self.assertEqual(p_code, 200)
            self.assertEqual(p_obj["state"], "cancelled")
            self.assertEqual(p_obj["execution_outcome"], "cancelled")

    def test_duplicate_dispatch_dedup_and_conflict_409(self) -> None:
        with _LoopbackNodeServer(self.tmp_dir / "node-dedup") as srv:
            client = remote_client.RemoteNodeClient(srv.url, token=srv.token)
            payload = {
                "scenario_run_id": "sr-dup",
                "step_id": "st-1",
                "device_id": "dev-dup",
                "idempotency_key": "idem-dup-key",
                "action_id": "synthetic.echo_observation",
                "parameters": {"value": "first"},
            }
            c1, j1 = client.submit_job(payload)
            self.assertEqual(c1, 202)
            c2, j2 = client.submit_job(payload)
            self.assertEqual(c2, 200)
            self.assertTrue(j2["deduplicated"])
            self.assertEqual(j2["job_id"], j1["job_id"])

            conflicting = dict(payload, parameters={"value": "different"})
            c3, err3 = client.submit_job(conflicting)
            self.assertEqual(c3, 409)
            self.assertIn("Idempotency key", err3["error"])

    def test_partial_execution_never_reports_successful(self) -> None:
        rec = journal_store.record_automated_action(
            device_id="dev-partial-1",
            action_id="synthetic.send",
            intended_activity="Send partial batch",
            state="returned",
            partial_completion=True,
        )
        stages = rec["epistemic_stages"]
        self.assertTrue(stages["intended"])
        self.assertTrue(stages["dispatched"])
        self.assertFalse(stages["reported_successful"])
        self.assertFalse(stages["independently_observed"])
        self.assertFalse(stages["artefact_independently_verified"])
        self.assertFalse(stages["automation_success_is_artefact_proof"])

    def test_journal_append_only_triggers_and_invalid_mission_sha256_rejected(self) -> None:
        rec = journal_store.record_automated_action(
            device_id="dev-jfail",
            action_id="synthetic.send",
            state="returned",
            mission_sha256="b" * 64,
        )
        with wb.transaction() as db:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE journal_entries SET run_outcome = 'tampered' WHERE id = ?", (rec["id"],))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("DELETE FROM journal_entries WHERE id = ?", (rec["id"],))

        with self.assertRaises(ValueError):
            journal_store.record_automated_action(
                device_id="dev-jfail",
                action_id="synthetic.send",
                state="returned",
                mission_sha256="INVALID-SHA",
            )

        # Corrupt SQLite file check fails safely without mutating the file.
        corrupt_dir = self.tmp_dir / "corrupt-journal-dir"
        corrupt_dir.mkdir()
        corrupt_db = corrupt_dir / "workbench.sqlite3"
        corrupt_bytes = b"not a valid sqlite database payload"
        corrupt_db.write_bytes(corrupt_bytes)
        check_res = doctor_remediation.apply_remediation(
            "init_journal_schema_check",
            authorize=True,
            context={"data_dir": str(corrupt_dir)},
        )
        self.assertEqual(check_res["status"], "failed")
        self.assertEqual(corrupt_db.read_bytes(), corrupt_bytes)

    def test_restart_mid_run_recovers_node_and_journal_durably(self) -> None:
        workdir = self.tmp_dir / "node-restart"
        jobs_dir = workdir / "jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        in_flight = {
            "job_id": "job-crash-mid",
            "idempotency_key": "idem-crash-mid",
            "node_id": "node-restart",
            "scenario_run_id": "sr-restart",
            "step_id": "st-1",
            "attempt_index": 1,
            "device_id": "dev-r1",
            "platform": "ios",
            "action_id": "synthetic.delay",
            "state": "running",
            "execution_outcome": "running",
            "source_occurred_at": "2026-12-29T12:00:00.000Z",
            "source_monotonic_seq": 7,
            "observation": {},
            "artifacts": [],
            "error": "",
        }
        (jobs_dir / (hashlib.sha256(b"idem-crash-mid").hexdigest()[:32] + ".json")).write_text(
            json.dumps(in_flight),
            encoding="utf-8",
        )
        (workdir / "events.jsonl").write_text(
            json.dumps({"seq": 4, "event_type": "job.submitted", "timestamp_utc": "2026-12-29T12:00:00Z", "payload": {"job_id": "job-crash-mid"}}) + "\n",
            encoding="utf-8",
        )

        recovered_rt = remote_node.RemoteNodeRuntime(
            node_id="node-restart",
            platform_target="ios",
            workdir=workdir,
            auth_token="synthetic-token",
        )
        rec = recovered_rt.get_job("job-crash-mid")
        self.assertIsNotNone(rec)
        assert rec is not None
        self.assertEqual(rec["state"], "uncertain")
        self.assertEqual(rec["execution_outcome"], "uncertain")
        self.assertEqual(recovered_rt._seq, 7)
        events = recovered_rt.list_events()
        self.assertEqual(events["count"], 2)
        event_types = [ev["event_type"] for ev in events["events"]]
        self.assertIn("job.recovered_uncertain", event_types)
        self.assertIn("node.started", event_types)

        # Persistent SQLite Journal survives cache clear and fresh read.
        msha = hashlib.sha256(b"mission-restart").hexdigest()
        saved = journal_store.record_automated_action(
            device_id="dev-r1",
            action_id="synthetic.send",
            intended_activity="Pre-restart action",
            state="returned",
            mission_sha256=msha,
        )
        journal_store.clear_dataset_meta_cache()
        reloaded = journal_store.list_entries(limit=10)["entries"]
        hit = next(e for e in reloaded if e["id"] == saved["id"])
        self.assertEqual(hit["mission_sha256"], msha)
        self.assertFalse(hit["epistemic_stages"]["artefact_independently_verified"])


class TestFoundationSecurity(_IsolatedControllerMixin, unittest.TestCase):
    """Authentication, minimal /health, bundle scrubbing, uninstall guards, and injection defence."""

    def setUp(self) -> None:
        self.data_dir = self._setup_controller()

    def tearDown(self) -> None:
        self._teardown_controller()

    def test_unauthenticated_endpoints_return_401_and_minimal_health_leaks_nothing(self) -> None:
        secret_tok = "synthetic-ultra-secret-bearer-token"
        with _LoopbackNodeServer(self.tmp_dir / "node-sec", token=secret_tok) as srv:
            with urlopen(Request(srv.url + "/health", method="GET"), timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                raw = resp.read().decode("utf-8")
                health = json.loads(raw)
            self.assertEqual(set(health.keys()), {"ok", "contract", "supported_contracts", "node_id", "status"})
            self.assertNotIn(secret_tok, raw)
            for forbidden in ("pid", "host_os", "host_boot_id", "monotonic_seq", "persisted_jobs", "active_leases", str(self.tmp_dir)):
                self.assertNotIn(forbidden, raw)

            endpoints = [
                ("GET", "/capabilities", None),
                ("POST", "/qualify", b"{}"),
                ("POST", "/v1/jobs", b"{}"),
                ("GET", "/v1/events", None),
                ("POST", "/v1/leases", b"{}"),
            ]
            for method, path, data in endpoints:
                for hdr in ({}, {"Authorization": "Bearer wrong-token"}):
                    req_hdrs = dict(hdr)
                    if data is not None:
                        req_hdrs["Content-Type"] = "application/json"
                    req = Request(srv.url + path, data=data, headers=req_hdrs, method=method)
                    with self.assertRaises(HTTPError, msg=f"{method} {path} must return 401") as ctx:
                        urlopen(req, timeout=3)
                    self.assertEqual(ctx.exception.code, 401)

    def test_export_sanitised_bundle_scrubs_secrets_paths_ips_team_ids_and_serials(self) -> None:
        win_user = "C:\\" + "Users\\" + "synthetic_acct\\docs\\run.log"
        win_worktree = "C:\\" + "Dev\\" + "Canvas-ExampleWorktree\\repo"
        posix_user = "/" + "Users/" + "synthetic_acct/Library/Logs/app.log"
        lan_a = ".".join(("192", "168", "10", "25"))
        lan_b = ".".join(("10", "20", "30", "40"))
        lan_c = ".".join(("172", "16", "4", "8"))
        doc_ip = "192.0.2.10"
        team_id = "AB12CD34EF"
        serial = "SYNTHSER998877"
        udid = "00008110-0011223344556677"
        imei = "123456789012345"
        secret_val = "SuperSecretTokValue123"
        keep_sha = "c" * 64

        dirty_report = {
            "schema_version": "canvas.doctor/2",
            "api_token": secret_val,
            "sha256": keep_sha,
            "evidence": (
                f"Bearer {secret_val}; password=inlineSecret99; "
                f"paths: {win_user}, {win_worktree}, {posix_user}; "
                f"hosts: {lan_a}, {lan_b}, {lan_c}, {doc_ip}; "
                f"DEVELOPMENT_TEAM={team_id}; Apple Development: Synthetic Lab ({team_id}); "
                f"adb -s {serial} shell getprop; udid={udid}; imei={imei}"
            ),
            "team_id": team_id,
            "serial": serial,
        }
        bundle = doctor_remediation.export_sanitised_bundle(dirty_report, output_path=self.tmp_dir / "sanitised.json")
        rendered = json.dumps(bundle["report"])
        for sensitive in (secret_val, "inlineSecret99", "synthetic_acct", "Canvas-ExampleWorktree", lan_a, lan_b, lan_c, team_id, serial, udid, imei):
            self.assertNotIn(sensitive, rendered, f"Sensitive literal leaked: {sensitive}")
        self.assertIn(doc_ip, rendered)
        self.assertIn(keep_sha, rendered)
        self.assertTrue(bundle["redaction_counts"])
        canonical = json.dumps(bundle["report"], sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        self.assertEqual(bundle["sanitised_sha256"], hashlib.sha256(canonical).hexdigest())

    def test_uninstall_runtime_refuses_missing_marker_tampered_marker_or_unconfirmed(self) -> None:
        unmanaged = self.tmp_dir / "unmanaged-dir"
        unmanaged.mkdir()
        (unmanaged / "keep.txt").write_text("do-not-delete", encoding="utf-8")
        r1 = rm.uninstall_runtime(unmanaged, confirm=True)
        self.assertFalse(r1["ok"])
        self.assertEqual(r1["reason"], "unmanaged_directory")
        self.assertTrue((unmanaged / "keep.txt").exists())

        tampered = self.tmp_dir / "tampered-dir"
        tampered.mkdir()
        (tampered / rm.MANAGED_MARKER_FILENAME).write_text(json.dumps({"schema_version": rm.SCHEMA_VERSION, "managed_by": "other"}), encoding="utf-8")
        r2 = rm.uninstall_runtime(tampered, confirm=True)
        self.assertFalse(r2["ok"])
        self.assertEqual(r2["reason"], "unmanaged_directory")
        self.assertTrue(tampered.exists())

        managed = self.tmp_dir / "managed-dir"
        init = rm.stage_runtime_install(managed, installer_fn=lambda d, **_kw: (d / "ok.txt").write_text("1", encoding="utf-8"), validator_fn=lambda _d: True)
        self.assertTrue(init["ok"])
        r3 = rm.uninstall_runtime(managed, confirm=False)
        self.assertFalse(r3["ok"])
        self.assertEqual(r3["reason"], "confirmation_required")
        self.assertTrue(managed.exists())

        r4 = rm.uninstall_runtime(managed, confirm=True, dry_run=True)
        self.assertTrue(r4["ok"])
        self.assertEqual(r4["status"], "dry_run")
        self.assertTrue(managed.exists())

    def test_remote_node_rejects_shell_commands_and_path_traversal(self) -> None:
        rt = remote_node.RemoteNodeRuntime(
            node_id="node-sec-inj",
            platform_target="ios",
            workdir=self.tmp_dir / "node-inj",
            auth_token="synthetic-token",
        )
        for forbidden_key in ("script", "command", "cmd", "shell", "python_code", "exec"):
            res, _dedup, status = rt.submit_job({
                "scenario_run_id": "sr-inj",
                "step_id": "st-1",
                "device_id": "dev-1",
                "idempotency_key": f"idem-{forbidden_key}",
                "action_id": "synthetic.echo_observation",
                forbidden_key: "echo pwned",
            })
            self.assertEqual(status, 400)
            self.assertIn("Forbidden field", res["error"])

        bad_act, _dedup, bad_status = rt.submit_job({
            "scenario_run_id": "sr-inj",
            "step_id": "st-1",
            "device_id": "dev-1",
            "idempotency_key": "idem-bad-act",
            "action_id": "shell.exec",
        })
        self.assertEqual(bad_status, 400)
        self.assertIn("non-allowlisted", bad_act["error"])

        bad_dev, _dedup, dev_status = rt.submit_job({
            "scenario_run_id": "sr-inj",
            "step_id": "st-1",
            "device_id": "../../escape",
            "idempotency_key": "idem-bad-dev",
            "action_id": "synthetic.echo_observation",
        })
        self.assertEqual(dev_status, 400)
        self.assertIn("Invalid device_id", bad_dev["error"])

        for bad_name in ("../secret.txt", "..\\secret.txt", "sub/file.txt", "/etc/passwd"):
            with self.assertRaises(ValueError):
                rt.read_artifact("job-1234", bad_name)

        # Verify write_artifact rejects traversal filenames cleanly without escaping artifact root.
        res_w, _dedup, status_w = rt.submit_job({
            "scenario_run_id": "sr-trav",
            "step_id": "st-1",
            "device_id": "dev-1",
            "idempotency_key": "idem-trav-write",
            "action_id": "synthetic.write_artifact",
            "parameters": {"filename": "../../escape.txt", "content": "nope"},
        })
        self.assertEqual(status_w, 202)
        deadline = time.monotonic() + 3.0
        cur = res_w
        while cur["state"] in {"pending", "running"} and time.monotonic() < deadline:
            time.sleep(0.02)
            cur = rt.get_job(res_w["job_id"]) or cur
        self.assertEqual(cur["state"], "failed")
        self.assertFalse((self.tmp_dir / "escape.txt").exists())

        # Controller refuses direct qualified state and secret fields in SQLite.
        with self.assertRaises(ValueError):
            farm_service.upsert_host({"id": "bad-qual", "name": "Bad Qual", "qualification_state": "qualified"})
        with self.assertRaises(ValueError):
            farm_service.upsert_host({"id": "bad-tok", "name": "Bad Tok", "token": "never-store-this"})


class TestFoundationPerformanceBaselines(_IsolatedControllerMixin, unittest.TestCase):
    """Timed baseline measurements with tracemalloc and generous CI-safe bounds."""

    def setUp(self) -> None:
        self.data_dir = self._setup_controller()

    def tearDown(self) -> None:
        self._teardown_controller()

    def test_measure_foundation_performance_baselines(self) -> None:
        metrics: dict[str, dict[str, object]] = {}

        def _measure(label: str, fn, *, max_ms: float) -> object:
            rss_before = _process_rss_bytes()
            tracemalloc.start()
            t0 = time.perf_counter()
            try:
                out = fn()
            finally:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                _cur, peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()
            rss_after = _process_rss_bytes()
            metrics[label] = {
                "duration_ms": round(elapsed_ms, 3),
                "peak_alloc_kib": round(peak / 1024.0, 2),
                "rss_before_mib": round(rss_before / (1024 * 1024), 2) if rss_before is not None else None,
                "rss_after_mib": round(rss_after / (1024 * 1024), 2) if rss_after is not None else None,
            }
            self.assertLess(elapsed_ms, max_ms, f"{label} exceeded sanity bound ({elapsed_ms:.1f} ms >= {max_ms} ms)")
            return out

        # 1. run_full_doctor() – injected probes and live read-only
        doc_inj = _measure("run_full_doctor_injected_probes", lambda: doctor.run_full_doctor(probes=_all_green_darwin_probes()), max_ms=5000.0)
        self.assertEqual(doc_inj["overall_status"], "passed")
        doc_live = _measure("run_full_doctor_live_readonly", lambda: doctor.run_full_doctor(data_dir=self.data_dir), max_ms=30000.0)
        self.assertEqual(doc_live["schema_version"], "canvas.doctor/2")

        # 2. diagnose_runtime() (scan_processes=False for deterministic non-WMI overhead)
        rt = _measure(
            "diagnose_runtime_no_proc_scan",
            lambda: rm.diagnose_runtime(project_root=REPO_ROOT, scan_processes=False),
            max_ms=30000.0,
        )
        self.assertEqual(rt["schema_version"], "canvas.runtime/1")

        # 3. farm_service.register_device() + get_host_readiness("local")
        def _reg_and_readiness() -> dict[str, object]:
            dev = farm_service.register_device({
                "id": "farm-bench-1",
                "friendly_name": "Benchmark Synthetic Handset",
                "serial": "synthetic-bench-001",
                "environment_kind": "virtual",
                "platform": "android",
            })
            readiness = farm_service.get_host_readiness("local")
            return {"device": dev, "readiness": readiness}

        rr = _measure("farm_register_device_and_host_readiness", _reg_and_readiness, max_ms=5000.0)
        self.assertEqual(rr["device"]["id"], "farm-bench-1")
        self.assertIn("pillars", rr["readiness"])

        # 4. capability_model.preflight_mission()
        mission = {
            "steps": [
                {"intent": "browser.visit_url_new_tab"},
                {"intent": "contacts.create_contact"},
                {"intent": "calendar.create_event"},
                {"intent": "device.observe_state"},
            ]
        }
        pre = _measure(
            "capability_preflight_mission_4_steps",
            lambda: capability_model.preflight_mission(
                mission,
                target_platform="ios",
                node_capabilities={"host_os": "Darwin", "platforms": ["ios"], "pumapy_version": "7.1.0"},
                device_info={"platform": "ios", "is_simulator": True, "os_version": "26.2"},
            ),
            max_ms=2000.0,
        )
        self.assertTrue(pre["compatible"])

        # 5. journal_store.record_automated_action() + derive_epistemic_stages() across 50 entries
        recorded_entries: list[dict[str, object]] = []

        def _record_50() -> list[dict[str, object]]:
            for idx in range(50):
                recorded_entries.append(
                    journal_store.record_automated_action(
                        device_id="dev-bench-1",
                        action_id="synthetic.send",
                        intended_activity=f"Benchmark action {idx}",
                        state="returned",
                        mission_sha256="d" * 64,
                    )
                )
            return recorded_entries

        _measure("journal_record_automated_action_50x", _record_50, max_ms=20000.0)
        self.assertEqual(len(recorded_entries), 50)
        metrics["journal_record_automated_action_per_entry_ms"] = {
            "duration_ms": round(float(metrics["journal_record_automated_action_50x"]["duration_ms"]) / 50.0, 3),
        }

        def _derive_50() -> int:
            ok_count = 0
            for entry in recorded_entries:
                st = journal_store.derive_epistemic_stages(entry)
                if st["reported_successful"] and not st["artefact_independently_verified"]:
                    ok_count += 1
            return ok_count

        derived_count = _measure("journal_derive_epistemic_stages_50x", _derive_50, max_ms=2000.0)
        self.assertEqual(derived_count, 50)
        metrics["journal_derive_epistemic_stages_per_entry_ms"] = {
            "duration_ms": round(float(metrics["journal_derive_epistemic_stages_50x"]["duration_ms"]) / 50.0, 3),
        }

        # 6. runtime_manager.generate_sbom()
        sbom = _measure("runtime_generate_sbom_repo_lock", lambda: rm.generate_sbom(REPO_ROOT), max_ms=5000.0)
        self.assertEqual(sbom["bomFormat"], "CycloneDX")
        self.assertEqual(sbom["specVersion"], "1.5")
        metrics["runtime_generate_sbom_repo_lock"]["component_count"] = len(sbom["components"])

        print("\n[BENCHMARK] " + json.dumps(metrics, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
