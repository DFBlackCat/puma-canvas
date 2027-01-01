"""Unit tests for managed runtime probes, offline packaging, and macOS node scripts."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

import importlib.util  # noqa: E402

from puma_canvas import runtime_manager as rm  # noqa: E402


def _load_bundle_builder():
    spec = importlib.util.spec_from_file_location(
        "build_offline_bundle",
        REPO_ROOT / "scripts" / "build-offline-bundle.py",
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_synthetic_wheel(
    wheelhouse: Path,
    *,
    dist_name: str,
    version: str,
    license_header: str | None = None,
    license_expression: str | None = None,
) -> tuple[Path, str]:
    filename = f"{dist_name.replace('-', '_')}-{version}-py3-none-any.whl"
    whl_path = wheelhouse / filename
    dist_info = f"{dist_name.replace('-', '_')}-{version}.dist-info"
    meta_lines = [
        "Metadata-Version: 2.3",
        f"Name: {dist_name}",
        f"Version: {version}",
    ]
    if license_expression is not None:
        meta_lines.append(f"License-Expression: {license_expression}")
    if license_header is not None:
        meta_lines.append(f"License: {license_header}")
    meta_lines.extend(["", "Synthetic test wheel metadata.", ""])
    with zipfile.ZipFile(whl_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{dist_info}/METADATA", "\n".join(meta_lines))
        zf.writestr(f"{dist_info}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        zf.writestr(f"{dist_info}/RECORD", "")
    return whl_path, _sha256_file(whl_path)


def _fake_probe_payload(
    *,
    version: str = "3.12.6",
    system: str = "Darwin",
    mac_ver: list | None = None,
    ensurepip: dict | None = None,
    packaging_probe: dict | None = None,
    truststore_probe: dict | None = None,
    packages: dict | None = None,
) -> dict:
    vparts = [int(p) for p in version.split(".")[:3]]
    return {
        "executable": "/opt/test/bin/python3.12",
        "real_path": "/opt/test/bin/python3.12",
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


def _make_runner(
    *,
    probe_payload: dict | None = None,
    ensurepip_rc: int = 0,
    ensurepip_out: str = "pip 25.0",
    ensurepip_err: str = "",
    sw_vers_rc: int = 0,
    sw_vers_out: str = "15.3.1\n",
    ios_probe: dict | None = None,
    ps_out: str = "",
):
    payload = probe_payload or _fake_probe_payload()
    ios_obj = ios_probe or {
        "module": "puma.apps.ios.safari",
        "importable": False,
        "error_type": "ModuleNotFoundError",
        "error": "No module named 'puma'",
    }

    def runner(cmd: list[str], timeout_s: float = 15.0) -> tuple[int, str, str]:
        joined = " ".join(cmd)
        if "-m" in cmd and "ensurepip" in cmd:
            return ensurepip_rc, ensurepip_out, ensurepip_err
        if cmd[:2] == ["sw_vers", "-productVersion"]:
            return sw_vers_rc, sw_vers_out, ""
        if "puma.apps.ios.safari" in joined:
            return 0, json.dumps(ios_obj), ""
        if "mac_platforms" in joined:
            return 0, json.dumps(payload), ""
        if "--version" in cmd and os.path.basename(cmd[0]).lower().startswith("uv"):
            return 0, "uv 0.6.12\n", ""
        if "--version" in cmd and "appium" in os.path.basename(cmd[0]).lower():
            return 0, "2.15.0\n", ""
        if "driver" in cmd and "list" in cmd:
            return 0, json.dumps({"xcuitest": {"pkgName": "appium-xcuitest-driver"}}), ""
        if cmd[0] == "ps" or "Get-CimInstance" in joined:
            return 0, ps_out, ""
        return 127, "", f"Unexpected command in test runner: {cmd}"

    return runner


class TestPlatformProbes(unittest.TestCase):
    def test_ensurepip_failure_reproduced_deterministically(self) -> None:
        payload = _fake_probe_payload(
            ensurepip={
                "importable": False,
                "version": None,
                "error_type": "ModuleNotFoundError",
                "error": "No module named 'ensurepip'",
            }
        )
        runner = _make_runner(
            probe_payload=payload,
            ensurepip_rc=1,
            ensurepip_out="",
            ensurepip_err="No module named ensurepip",
        )
        report = rm.probe_python_platform_metadata(
            "/opt/test/bin/python3.12",
            runner=runner,
            env_override={},
        )
        self.assertEqual(report["schema_version"], "canvas.runtime/1")
        self.assertFalse(report["ensurepip"]["available"])
        self.assertEqual(report["ensurepip"]["status"], "failed")
        self.assertFalse(report["ready_for_install"])
        codes = {f["code"] for f in report["findings"]}
        self.assertIn("ensurepip_unavailable", codes)
        diags = "\n".join(report["recommended_diagnostics"])
        for expected in (
            "sw_vers -productVersion",
            "SYSTEM_VERSION_COMPAT",
            "/System/Library/CoreServices/SystemVersion.plist",
            "python3 -m platform",
            "uv",
        ):
            self.assertIn(expected, diags)

    def test_empty_mac_ver_value_error_and_no_spoofing(self) -> None:
        before_env = os.environ.get("SYSTEM_VERSION_COMPAT")
        payload = _fake_probe_payload(
            system="Darwin",
            mac_ver=["", ["", "", ""], "arm64"],
            packaging_probe={
                "status": "error",
                "sample_tags": [],
                "error_type": "ValueError",
                "error": "invalid literal for int() with base 10: ''",
            },
            truststore_probe={
                "status": "error",
                "source": "pip._vendor.truststore._macos",
                "error_type": "ValueError",
                "error": "invalid literal for int() with base 10: ''",
            },
        )
        runner = _make_runner(probe_payload=payload, sw_vers_out="15.3.1\n")
        report = rm.probe_python_platform_metadata(
            "/opt/test/bin/python3.12",
            runner=runner,
            mac_ver_override=("", ("", "", ""), "arm64"),
            sw_vers_override="15.3.1",
            env_override={"SYSTEM_VERSION_COMPAT": "1"},
        )
        self.assertEqual(os.environ.get("SYSTEM_VERSION_COMPAT"), before_env)
        self.assertFalse(report["os_version_spoofed"])
        self.assertFalse(report["system_version_compat_modified"])
        self.assertFalse(report["ready_for_install"])
        self.assertTrue(report["mac_ver"]["empty_release"])
        self.assertFalse(report["mac_ver"]["int_parse_ok"])
        self.assertEqual(report["packaging_probe"]["status"], "error")
        self.assertEqual(report["truststore_probe"]["status"], "error")
        self.assertEqual(report["system_version_compat"]["value"], "1")
        self.assertEqual(report["system_version_compat"]["observation_mode"], "read_only")

        mac_findings = [f for f in report["findings"] if f["code"] == "macos_empty_version_string"]
        self.assertEqual(len(mac_findings), 1)
        finding = mac_findings[0]
        self.assertIn("ValueError: invalid literal for int() with base 10: ''", finding["error_signature"])
        self.assertTrue(finding["confirmed_observations"])
        self.assertTrue(finding["unconfirmed_root_causes"])
        self.assertTrue(all("Unconfirmed" in line for line in finding["unconfirmed_root_causes"]))

    def test_empty_mac_ver_override_on_windows_host_payload(self) -> None:
        payload = _fake_probe_payload(
            system="Windows",
            mac_ver=["", ["", "", ""], ""],
            packaging_probe={"status": "not_applicable", "sample_tags": [], "error_type": None, "error": None},
            truststore_probe={"status": "present_non_darwin", "source": "truststore", "error_type": None, "error": None},
        )
        runner = _make_runner(probe_payload=payload)
        report = rm.probe_python_platform_metadata(
            sys.executable,
            runner=runner,
            mac_ver_override="",
            sw_vers_override="14.7",
            env_override={},
        )
        self.assertFalse(report["ready_for_install"])
        self.assertEqual(report["packaging_probe"]["error_type"], "ValueError")
        self.assertIn("invalid literal for int() with base 10: ''", report["packaging_probe"]["error"])
        self.assertEqual(report["truststore_probe"]["error_type"], "ValueError")
        self.assertIn("invalid literal for int() with base 10: ''", report["truststore_probe"]["error"])


class TestDiagnoseRuntime(unittest.TestCase):
    def test_flags_python_below_311_and_scans_orphans_read_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wheelhouse = root / "wheelhouse"
            wheelhouse.mkdir()
            _, pumapy_sha = _make_synthetic_wheel(
                wheelhouse,
                dist_name="pumapy",
                version="7.1.0",
                license_expression="EUPL-1.2",
            )
            lock_path = root / "test.lock"
            lock_path.write_text(
                f"pumapy==7.1.0 \\\n    --hash=sha256:{pumapy_sha}\n",
                encoding="utf-8",
            )
            payload = _fake_probe_payload(
                version="3.10.14",
                system="Darwin",
                mac_ver=["15.2", ["", "", ""], "arm64"],
                packages={"pumapy": "7.1.0", "lxml": None, "openpyxl": "3.1.5", "XlsxWriter": "3.3.5"},
            )
            ps_json = json.dumps([
                {
                    "ProcessId": 999991,
                    "ParentProcessId": 1,
                    "Name": "python.exe",
                    "CommandLine": "python -m puma_canvas.remote_node --node-id mac-01",
                }
            ])
            runner = _make_runner(
                probe_payload=payload,
                ios_probe={"module": "puma.apps.ios.safari", "importable": True, "error_type": None, "error": None},
                ps_out=ps_json if sys.platform == "win32" else "999991 1 python3 python3 -m puma_canvas.remote_node --node-id mac-01\n",
            )
            diag = rm.diagnose_runtime(
                root,
                wheelhouse_dir=wheelhouse,
                lock_file=lock_path,
                python_exe="/opt/py310/bin/python",
                runner=runner,
                env_override={},
            )
            self.assertEqual(diag["summary_status"], "blocked")
            issue_codes = {i["code"] for i in diag["issues"]}
            self.assertIn("python_below_pumapy_minimum", issue_codes)
            self.assertTrue(diag["wheelhouse"]["verified"])
            self.assertTrue(diag["ios_readiness"]["importable"])
            self.assertEqual(diag["orphaned_processes"]["mode"], "read_only_scan")
            self.assertFalse(diag["orphaned_processes"]["processes_killed"])
            self.assertEqual(diag["orphaned_processes"]["count"], 1)

    def test_diagnose_flags_python_311_for_canvas(self) -> None:
        payload = _fake_probe_payload(version="3.11.9")
        runner = _make_runner(probe_payload=payload)
        diag = rm.diagnose_runtime(
            REPO_ROOT,
            python_exe="/opt/py311/bin/python",
            runner=runner,
            env_override={},
            scan_processes=False,
        )
        issue_codes = {i["code"] for i in diag["issues"]}
        self.assertIn("python_below_canvas_minimum", issue_codes)
        self.assertNotIn("python_below_pumapy_minimum", issue_codes)
        self.assertTrue(diag["interpreter"]["supports_pumapy"])
        self.assertFalse(diag["interpreter"]["supports_canvas"])


class TestOfflineBundleAndSbom(unittest.TestCase):
    def _build_fixture_bundle(self, base: Path) -> tuple[Path, Path, Path]:
        project_root = base / "proj"
        project_root.mkdir()
        (project_root / "VERSION").write_text("0.9.0-rc.1\n", encoding="utf-8")

        src_wheels = base / "src_wheels"
        src_wheels.mkdir()
        _, sha_puma = _make_synthetic_wheel(src_wheels, dist_name="pumapy", version="7.1.0")
        _, sha_cert = _make_synthetic_wheel(src_wheels, dist_name="certifi", version="2026.11.20")
        _, sha_mystery = _make_synthetic_wheel(src_wheels, dist_name="mystery-pkg", version="1.0.0")
        _, sha_mit = _make_synthetic_wheel(
            src_wheels,
            dist_name="sample-mit",
            version="2.0.0",
            license_expression="MIT",
        )
        lock_file = base / "requirements-test.lock"
        lock_file.write_text(
            "\n".join([
                f"pumapy==7.1.0 --hash=sha256:{sha_puma}",
                f"certifi==2026.11.20 --hash=sha256:{sha_cert}",
                f"mystery-pkg==1.0.0 --hash=sha256:{sha_mystery}",
                f"sample-mit==2.0.0 --hash=sha256:{sha_mit}",
                "",
            ]),
            encoding="utf-8",
        )
        bundle_dir = base / "bundle"
        builder = _load_bundle_builder()
        res = builder.build_offline_bundle(
            wheelhouse_dir=src_wheels,
            lock_file=lock_file,
            output_dir=bundle_dir,
            project_root=project_root,
        )
        self.assertTrue(res["ok"])
        return project_root, lock_file, bundle_dir

    def test_build_verify_sbom_and_licence_register(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, bundle_dir = self._build_fixture_bundle(Path(tmp))
            verification = rm.verify_offline_bundle(bundle_dir)
            self.assertTrue(verification["verified"], verification)
            self.assertEqual(verification["wheel_count"], 4)
            self.assertTrue(all(verification["required_artifacts"].values()))

            sbom = json.loads((bundle_dir / "sbom.cdx.json").read_text(encoding="utf-8"))
            self.assertEqual(sbom["bomFormat"], "CycloneDX")
            self.assertEqual(sbom["specVersion"], "1.5")
            self.assertEqual(sbom["metadata"]["component"]["licenses"][0]["license"]["id"], "EUPL-1.2")
            by_name = {c["name"]: c for c in sbom["components"]}
            self.assertEqual(by_name["pumapy"]["licenses"][0]["license"]["id"], "EUPL-1.2")
            self.assertEqual(by_name["certifi"]["licenses"][0]["license"]["id"], "MPL-2.0")
            self.assertEqual(by_name["sample-mit"]["licenses"][0]["license"]["id"], "MIT")
            self.assertEqual(by_name["mystery-pkg"]["licenses"][0]["license"]["name"], "unknown")

            reg = (bundle_dir / "LICENCE_REGISTER.md").read_text(encoding="utf-8")
            self.assertIn("`mystery-pkg`", reg)
            self.assertIn("`unknown`", reg)
            for row in reg.splitlines():
                if row.startswith("|"):
                    cells = [c.strip() for c in row.strip("|").split("|")]
                    self.assertTrue(all(cells), f"Blank table cell found: {row}")

    def test_rejects_tampered_sha256_missing_and_extra_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, bundle_dir = self._build_fixture_bundle(Path(tmp))
            whl = next((bundle_dir / "wheelhouse").glob("mystery_pkg-*.whl"))
            whl.write_bytes(whl.read_bytes() + b"tamper")
            res_tamper = rm.verify_offline_bundle(bundle_dir)
            self.assertFalse(res_tamper["verified"])
            self.assertTrue(res_tamper["hash_mismatches"])

        with tempfile.TemporaryDirectory() as tmp:
            _, _, bundle_dir = self._build_fixture_bundle(Path(tmp))
            extra = bundle_dir / "wheelhouse" / "rogue-0.1-py3-none-any.whl"
            extra.write_bytes(b"rogue")
            res_extra = rm.verify_offline_bundle(bundle_dir)
            self.assertFalse(res_extra["verified"])
            self.assertIn("wheelhouse/rogue-0.1-py3-none-any.whl", res_extra["unverified_extra_files"])

        with tempfile.TemporaryDirectory() as tmp:
            _, _, bundle_dir = self._build_fixture_bundle(Path(tmp))
            missing = next((bundle_dir / "wheelhouse").glob("certifi-*.whl"))
            missing.unlink()
            res_missing = rm.verify_offline_bundle(bundle_dir)
            self.assertFalse(res_missing["verified"])
            self.assertTrue(res_missing["missing_files"])

    def test_rejects_path_traversal_in_manifest(self) -> None:
        bad_paths = (
            "../escape.whl",
            "wheelhouse/../../secret.whl",
            "/etc/passwd",
            "C:/Windows/win.ini",
            "wheelhouse\\escape.whl",
        )
        for bad_path in bad_paths:
            with tempfile.TemporaryDirectory() as tmp:
                _, _, bundle_dir = self._build_fixture_bundle(Path(tmp))
                manifest_path = bundle_dir / "bundle-manifest.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["files"].append({
                    "path": bad_path,
                    "size_bytes": 1,
                    "sha256": "0" * 64,
                    "role": "wheel",
                })
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                res_trav = rm.verify_offline_bundle(bundle_dir)
                self.assertFalse(res_trav["verified"], f"Should reject {bad_path}")
                self.assertTrue(res_trav["path_violations"], f"Expected path_violations for {bad_path}")

    def test_rejects_symlink_escape(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            _, _, bundle_dir = self._build_fixture_bundle(base)
            outside = base / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            link = bundle_dir / "escape_link.txt"
            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("OS permissions do not allow creating symlinks in temp directory.")
            res_sym = rm.verify_offline_bundle(bundle_dir)
            self.assertFalse(res_sym["verified"])
            self.assertIn("escape_link.txt", res_sym["symlink_violations"])

    def test_generate_sbom_on_repo_lock_file(self) -> None:
        win_sbom = rm.generate_sbom(REPO_ROOT)
        dar_lock = REPO_ROOT / "requirements-canvas-native-darwin-arm64-py312.lock"
        dar_sbom = rm.generate_sbom(REPO_ROOT, lock_file=dar_lock)

        for label, sbom, expected_count in (
            ("win", win_sbom, 33),
            ("darwin", dar_sbom, 31),
        ):
            with self.subTest(lock=label):
                self.assertEqual(sbom["bomFormat"], "CycloneDX")
                self.assertEqual(sbom["specVersion"], "1.5")
                comps = sbom["components"]
                self.assertEqual(len(comps), expected_count)

                bom_refs = [c["bom-ref"] for c in comps]
                purls = [c["purl"] for c in comps]
                self.assertEqual(len(bom_refs), len(set(bom_refs)))
                self.assertEqual(len(purls), len(set(purls)))

                unknowns = []
                for c in comps:
                    lic_entry = c["licenses"][0]
                    if "expression" in lic_entry:
                        expr = lic_entry["expression"]
                        self.assertTrue(" OR " in expr or " AND " in expr, f"Unexpected expression: {expr}")
                    else:
                        lic_id = lic_entry["license"].get("id")
                        if not lic_id or lic_entry["license"].get("name") == "unknown":
                            unknowns.append(c["name"])
                        else:
                            self.assertRegex(lic_id, rm.SPDX_SIMPLE_RE)
                    props = {p["name"]: p["value"] for p in c.get("properties") or []}
                    self.assertEqual(props.get("canvas:licence_source"), "repository_attested")
                    hashes = c.get("hashes") or []
                    self.assertGreaterEqual(len(hashes), 1)
                    for h in hashes:
                        self.assertEqual(h["alg"], "SHA-256")
                        self.assertRegex(h["content"], rm.SHA256_RE)
                self.assertEqual(unknowns, [], f"Unexpected unknown licences in {label}: {unknowns}")

                by_name = {c["name"]: c for c in comps}
                self.assertEqual(by_name["pumapy"]["licenses"][0]["license"]["id"], "EUPL-1.2")
                self.assertEqual(by_name["adb-pywrapper"]["licenses"][0]["license"]["id"], "EUPL-1.2")
                self.assertEqual(by_name["certifi"]["licenses"][0]["license"]["id"], "MPL-2.0")
                self.assertEqual(by_name["attrs"]["licenses"][0]["license"]["id"], "MIT")
                self.assertEqual(by_name["pysocks"]["licenses"][0]["license"]["id"], "BSD-3-Clause")
                self.assertEqual(by_name["outcome"]["licenses"][0]["expression"], "MIT OR Apache-2.0")
                self.assertEqual(by_name["sniffio"]["licenses"][0]["expression"], "MIT OR Apache-2.0")
                self.assertEqual(by_name["trio"]["licenses"][0]["expression"], "MIT OR Apache-2.0")
                self.assertEqual(by_name["packaging"]["licenses"][0]["expression"], "Apache-2.0 OR BSD-2-Clause")
                st_props = {p["name"]: p["value"] for p in by_name["setuptools"]["properties"]}
                self.assertEqual(
                    st_props.get("canvas:vendored_copyleft_notice"),
                    "autocommand==2.2.2 (LGPL-3.0-only; EUPL-1.2 Appendix-compatible)",
                )

        win_by_name = {c["name"]: c for c in win_sbom["components"]}
        dar_by_name = {c["name"]: c for c in dar_sbom["components"]}
        self.assertEqual(win_by_name["cffi"]["licenses"][0]["license"]["id"], "MIT-0")
        self.assertEqual(win_by_name["pycparser"]["licenses"][0]["license"]["id"], "BSD-3-Clause")
        self.assertNotIn("cffi", dar_by_name)
        self.assertNotIn("pycparser", dar_by_name)
        self.assertEqual(rm._resolve_licence("mystery-pkg"), ("unknown", "unverified"))
        mod = _load_bundle_builder()
        win_reg = mod._format_licence_register(
            sbom=win_sbom,
            canvas_version="0.9.0-rc.7",
            lock_name="requirements-canvas-native-win-amd64-py312.lock",
            created_iso="2027-01-01T00:00:00Z",
        )
        self.assertIn("`outcome` | `1.3.0.post0` | `MIT OR Apache-2.0`", win_reg)
        self.assertIn("`packaging` | `26.4` | `Apache-2.0 OR BSD-2-Clause`", win_reg)
        self.assertNotIn("| `unknown` |", win_reg)


class TestStagedLifecycle(unittest.TestCase):
    def test_install_upgrade_partial_failure_repair_rollback_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            target = base / "managed-node"

            def write_version(ver: str):
                def _installer(stage_dir: Path, **kwargs):
                    (stage_dir / "payload.txt").write_text(f"version={ver}\n", encoding="utf-8")
                    return {"payload_version": ver}
                return _installer

            def always_ok(stage_dir: Path) -> bool:
                return (stage_dir / "payload.txt").is_file()

            # Dry run leaves disk untouched.
            dry = rm.stage_runtime_install(target, installer_fn=write_version("1.0"), validator_fn=always_ok, dry_run=True)
            self.assertTrue(dry["ok"])
            self.assertEqual(dry["status"], "dry_run")
            self.assertFalse(target.exists())

            # Fresh install.
            inst = rm.stage_runtime_install(target, installer_fn=write_version("1.0"), validator_fn=always_ok)
            self.assertTrue(inst["ok"])
            self.assertEqual(inst["status"], "installed")
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "version=1.0\n")
            self.assertTrue((target / rm.MANAGED_MARKER_FILENAME).is_file())
            self.assertTrue((target / rm.RECEIPT_FILENAME).is_file())

            # Partial install failure preserves v1.0 and removes staging dir.
            def failing_installer(stage_dir: Path, **kwargs):
                (stage_dir / "payload.txt").write_text("partial", encoding="utf-8")
                raise RuntimeError("simulated network drop")

            fail = rm.stage_runtime_install(target, installer_fn=failing_installer, validator_fn=always_ok)
            self.assertFalse(fail["ok"])
            self.assertEqual(fail["status"], "failed")
            self.assertTrue(fail["target_preserved"])
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "version=1.0\n")
            leftover_staging = list(base.glob(".managed-node.staging-*"))
            self.assertEqual(leftover_staging, [])

            # Validation failure preserves v1.0.
            bad_val = rm.stage_runtime_install(
                target,
                installer_fn=write_version("1.9"),
                validator_fn=lambda _: False,
            )
            self.assertFalse(bad_val["ok"])
            self.assertEqual(bad_val["status"], "validation_failed")
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "version=1.0\n")

            # Atomic upgrade to v2.0 keeps v1.0 backup.
            upg = rm.stage_runtime_install(target, installer_fn=write_version("2.0"), validator_fn=always_ok)
            self.assertTrue(upg["ok"])
            self.assertEqual(upg["status"], "upgraded")
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "version=2.0\n")
            self.assertIsNotNone(upg["backup_dir"])
            self.assertTrue(Path(upg["backup_dir"]).is_dir())

            # Rollback restores v1.0 atomically.
            rb = rm.rollback_runtime(target)
            self.assertTrue(rb["ok"])
            self.assertEqual(rb["status"], "rolled_back")
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "version=1.0\n")

            # Staged repair rebuilds managed install.
            rep = rm.repair_runtime(target, installer_fn=write_version("1.0-repaired"), validator_fn=always_ok)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["operation"], "repair")
            self.assertEqual((target / "payload.txt").read_text(encoding="utf-8"), "version=1.0-repaired\n")

            # Guarded uninstall refuses confirm=False, supports dry_run, then deletes with confirm=True.
            ref_nc = rm.uninstall_runtime(target, confirm=False)
            self.assertFalse(ref_nc["ok"])
            self.assertEqual(ref_nc["reason"], "confirmation_required")
            self.assertTrue(target.exists())

            u_dry = rm.uninstall_runtime(target, dry_run=True)
            self.assertTrue(u_dry["ok"])
            self.assertEqual(u_dry["status"], "dry_run")
            self.assertTrue(target.exists())

            u_ok = rm.uninstall_runtime(target, confirm=True)
            self.assertTrue(u_ok["ok"])
            self.assertEqual(u_ok["status"], "uninstalled")
            self.assertFalse(target.exists())

    def test_refuses_unmanaged_directory_for_install_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            unrelated = Path(tmp) / "personal-dir"
            unrelated.mkdir()
            (unrelated / "keep.txt").write_text("important", encoding="utf-8")

            ins = rm.stage_runtime_install(unrelated, dry_run=True)
            self.assertFalse(ins["ok"])
            self.assertEqual(ins["reason"], "unmanaged_existing_directory")

            uni = rm.uninstall_runtime(unrelated, confirm=True)
            self.assertFalse(uni["ok"])
            self.assertEqual(uni["reason"], "unmanaged_directory")
            self.assertTrue((unrelated / "keep.txt").is_file())

    def test_command_builder_never_uses_unsafe_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "stage"
            lock = Path(tmp) / "req.lock"
            wh = Path(tmp) / "wh"
            with mock.patch("puma_canvas.runtime_manager.shutil.which", return_value="/usr/local/bin/uv"):
                backend_uv, cmds_uv = rm._build_install_commands(
                    stage,
                    python_exe="/usr/bin/python3.12",
                    wheelhouse_dir=wh,
                    lock_file=lock,
                    prefer_uv=True,
                )
            self.assertEqual(backend_uv, "uv")
            backend_pip, cmds_pip = rm._build_install_commands(
                stage,
                python_exe="/usr/bin/python3.12",
                wheelhouse_dir=wh,
                lock_file=lock,
                prefer_uv=False,
            )
            self.assertEqual(backend_pip, "stdlib_venv_pip")
            for cmd in cmds_uv + cmds_pip:
                joined = " ".join(cmd)
                self.assertNotIn("--break-system-packages", joined)
                self.assertNotIn("--trusted-host", joined)
                self.assertNotIn("SYSTEM_VERSION_COMPAT", joined)


class TestShellScriptsStatic(unittest.TestCase):
    SCRIPTS = (
        REPO_ROOT / "scripts" / "install-mac-node.sh",
        REPO_ROOT / "scripts" / "uninstall-mac-node.sh",
    )

    def test_shell_scripts_safety_and_strict_mode(self) -> None:
        forbidden_patterns = (
            (re.compile(r"\bsudo\b"), "sudo"),
            (re.compile(r"--trusted-host"), "--trusted-host"),
            (re.compile(r"--break-system-packages"), "--break-system-packages"),
            (re.compile(r"\bSYSTEM_VERSION_COMPAT\s*="), "SYSTEM_VERSION_COMPAT="),
        )
        for script_path in self.SCRIPTS:
            raw = script_path.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF line endings found in {script_path.name}")
            text = raw.decode("utf-8")
            self.assertTrue(text.startswith("#!/usr/bin/env bash\n"), f"Unexpected shebang in {script_path.name}")
            self.assertIn("set -euo pipefail", text, f"Missing strict mode in {script_path.name}")
            for pat, label in forbidden_patterns:
                self.assertIsNone(pat.search(text), f"Forbidden token '{label}' found in {script_path.name}")
        install_text = (REPO_ROOT / "scripts" / "install-mac-node.sh").read_text(encoding="utf-8")
        self.assertNotIn("PYTHONPATH=", install_text)
        uninstall_text = (REPO_ROOT / "scripts" / "uninstall-mac-node.sh").read_text(encoding="utf-8")
        self.assertIn(".canvas-managed-runtime.json", uninstall_text)
        self.assertIn("--confirm", uninstall_text)

    def test_bash_syntax_if_available(self) -> None:
        candidates: list[str] = []
        if os.name == "nt":
            git_bash = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe"
            if git_bash.is_file():
                candidates.append(str(git_bash))
        found = shutil.which("bash")
        if found and "windowsapps" not in found.lower():
            candidates.append(found)
        if not candidates:
            self.skipTest("Usable bash executable not installed on this host.")
        bash = candidates[0]
        for script_path in self.SCRIPTS:
            proc = subprocess.run(
                [bash, "-n", str(script_path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"bash -n failed for {script_path.name}: {proc.stderr}")


class TestCliEntryPoint(unittest.TestCase):
    def test_cli_probe_and_sbom_and_verify(self) -> None:
        env = dict(os.environ)
        env["PUMA_MAP_OFFLINE"] = "1"
        env["PUMA_RUN_PHYSICAL_ACCEPTANCE"] = "0"
        env["PUMA_RESEARCH_ROOT"] = ""

        proc_probe = subprocess.run(
            [sys.executable, "-m", "puma_canvas.runtime_manager", "probe"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        probe_obj = json.loads(proc_probe.stdout)
        self.assertEqual(probe_obj["schema_version"], "canvas.runtime/1")
        self.assertFalse(probe_obj["os_version_spoofed"])

        proc_sbom = subprocess.run(
            [sys.executable, "-m", "puma_canvas.runtime_manager", "sbom", "--project-root", str(REPO_ROOT)],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc_sbom.returncode, 0, proc_sbom.stderr)
        sbom_obj = json.loads(proc_sbom.stdout)
        self.assertEqual(sbom_obj["bomFormat"], "CycloneDX")
        self.assertEqual(sbom_obj["specVersion"], "1.5")

        with tempfile.TemporaryDirectory() as tmp:
            proc_bad = subprocess.run(
                [sys.executable, "-m", "puma_canvas.runtime_manager", "verify-bundle", tmp],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_bad.returncode, 1)
            bad_obj = json.loads(proc_bad.stdout)
            self.assertFalse(bad_obj["verified"])


if __name__ == "__main__":
    unittest.main()
