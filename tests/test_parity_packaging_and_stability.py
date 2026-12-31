"""Packaging, fallback, process-stability, and platform-isolation tests (Operation PARITY).

Covers:
1. Absent/failing Android ``adb`` does NOT block iOS discovery or iOS catalog
   authoring/validation.
2. Excel-independent exports (``csv``, ``html_dossier``, ``jsonl``, ``manifest``,
   ``package``, plus ``xlsxwriter`` fallback) succeed with ``openpyxl`` blocked
   in ``builtins.__import__``, and fail cleanly with an explicit message when
   both Excel libraries are unavailable.
3. Repeated ``PersistentSessionWorkerClient`` lifecycles leave zero orphan child
   processes and zero stale ``_routes`` / ``__drivers`` entries.
4. Extracted release archive smoke & parity gate check against
   ``C:\\Dev\\Canvas-Parity-Artifacts-0.9.0-rc5\\PUMA-Canvas-0.9.0-rc.5-Source-*.zip``
   (skips cleanly when the Wave 5 archive has not been built yet).
"""

from __future__ import annotations

import builtins
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog  # noqa: E402
import export  # noqa: E402
import journal_store  # noqa: E402
import workbench as wb  # noqa: E402
from puma_canvas import ios_discovery  # noqa: E402
from puma_canvas.engine.persistent_session_worker import PersistentSessionWorkerClient  # noqa: E402

DEFAULT_STAGING_ROOT = Path(r"C:\Dev\Canvas-v1-Candidate-Staging\Clean-Recipient-Beta080-b6")
ARTIFACTS_DIR = Path(r"C:\Dev\Canvas-Parity-Artifacts-0.9.0-rc5")
PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _find_staging_root() -> Path | None:
    candidates: list[Path] = []
    env_root = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env_root:
        candidates.append(Path(env_root))
    candidates.append(DEFAULT_STAGING_ROOT)
    for root in candidates:
        if (root / "puma" / "puma" / "apps" / "ios").is_dir() and (root / "puma" / ".git").exists():
            return root
    return None


def _find_release_archive() -> Path | None:
    if not ARTIFACTS_DIR.is_dir():
        return None
    matches = sorted(ARTIFACTS_DIR.glob("PUMA-Canvas-0.9.0-rc.5-Source-*.zip"))
    return matches[-1] if matches else None


class TestParityPackagingAndStability(unittest.TestCase):
    def test_absent_adb_does_not_block_ios_discovery_or_authoring(self) -> None:
        staging = _find_staging_root()
        if staging is None:
            self.skipTest("Pinned NFI PUMA staging checkout absent.")

        def _fake_devicectl(cmd: list[str], timeout: float):
            if "devicectl" in " ".join(cmd):
                payload = {
                    "result": {
                        "devices": [
                            {
                                "identifier": "00000000-0000-4000-8000-000000000077",
                                "hardwareProperties": {
                                    "udid": "00008110-0000000000000077",
                                    "platform": "iOS",
                                    "deviceType": "iPhone",
                                    "marketingName": "iPhone 15 Test",
                                    "productType": "iPhone15,4",
                                },
                                "deviceProperties": {
                                    "name": "Parity iPhone",
                                    "osVersionNumber": "18.2",
                                    "osBuildUpdate": "22C152",
                                },
                                "connectionProperties": {
                                    "pairingState": "paired",
                                    "tunnelState": "connected",
                                    "transportType": "wired",
                                },
                            }
                        ]
                    }
                }
                if "--json-output" in cmd:
                    out_file = Path(cmd[cmd.index("--json-output") + 1])
                    out_file.write_text(json.dumps(payload), encoding="utf-8")

                class _Res:
                    returncode = 0
                    stderr = ""
                    stdout = json.dumps(payload)

                return _Res()
            raise FileNotFoundError("adb unavailable")

        with mock.patch.object(wb, "_adb", side_effect=FileNotFoundError("adb missing")), \
                mock.patch("shutil.which", side_effect=lambda name, *a, **kw: None if "adb" in str(name).lower() else "/usr/bin/xcrun"):
            disc = ios_discovery.discover_ios_devices(run_cmd=_fake_devicectl, platform_override="darwin")
            self.assertEqual(disc["status"], "ok")
            self.assertEqual(len(disc["devices"]), 1)
            self.assertEqual(disc["devices"][0]["udid"], "00008110-0000000000000077")

            action_catalog.clear_cache()
            defs = action_catalog.definitions(staging)
            self.assertIn("ios_apple_maps", defs)
            self.assertIn("ios_whatsapp", defs)
            self.assertIn("ios_device_location", defs)
            res = action_catalog.validate_steps(
                defs["ios_apple_maps"],
                [{"action": "start_route", "inputs": {"from_query": "Enderby", "to_query": "Warwick", "speed": "30", "transport_type": "CAR"}}],
            )
            self.assertEqual(res[0]["arguments"]["speed"], 30)

    def test_excel_independent_exports_and_xlsxwriter_fallback_without_openpyxl(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-parity-exp-") as tmp:
            data_dir = Path(tmp) / "data"
            data_dir.mkdir()
            prev_data = wb.DATA
            prev_preview = wb.PREVIEW_ONLY
            wb.DATA = data_dir
            wb.PREVIEW_ONLY = False
            try:
                wb.setup()
                with wb.transaction() as db:
                    journal_store.ensure_schema(db)
                journal_store.record_automated_action(
                    scenario_run_id="srun-no-openpyxl",
                    run_id="run-no-openpyxl",
                    node_id="n1",
                    device_id="dev-a",
                    device_label="Synth Android",
                    device_platform="android",
                    scenario_id="scn-exp",
                    scenario_name="Export Fallback",
                    app_id="device_location",
                    app_name="Location & Route (Android)",
                    action_id="start_route_with_queries",
                    action_label="Start route with queries",
                    intended_activity="Test export without openpyxl",
                    started_at="2026-12-31T10:00:00Z",
                    finished_at="2026-12-31T10:00:05Z",
                    state="passed",
                    execution_outcome="returned",
                    exit_code=0,
                    simulated_location=True,
                    location_provenance={"planned_source": "osrm_query_route", "physical_travel_claim": False},
                    source_key="parity:export:no_openpyxl",
                )

                real_import = builtins.__import__

                def _block_openpyxl(name, globals=None, locals=None, fromlist=(), level=0):
                    if name == "openpyxl" or name.startswith("openpyxl."):
                        raise ImportError("openpyxl blocked for Excel-independence test")
                    return real_import(name, globals, locals, fromlist, level)

                def _block_both(name, globals=None, locals=None, fromlist=(), level=0):
                    if name in {"openpyxl", "xlsxwriter"} or name.startswith(("openpyxl.", "xlsxwriter.")):
                        raise ImportError(f"{name} blocked for missing-excel test")
                    return real_import(name, globals, locals, fromlist, level)

                # All standard formats + xlsxwriter fallback succeed without openpyxl.
                with mock.patch("builtins.__import__", side_effect=_block_openpyxl):
                    _fname, _ctype, bundle = export.export_journal_bundle(
                        scope="filtered",
                        formats=["csv", "html_dossier", "jsonl", "manifest", "package", "xlsx"],
                        scenario_run_id="srun-no-openpyxl",
                    )
                with zipfile.ZipFile(io.BytesIO(bundle)) as zf:
                    names = zf.namelist()
                    self.assertTrue(any(n.endswith(".csv") for n in names), names)
                    self.assertTrue(any(n.endswith(".html") for n in names), names)
                    self.assertTrue(any(n.endswith(".jsonl") for n in names), names)
                    self.assertTrue(any("manifest" in n.lower() for n in names), names)
                    self.assertTrue(any(n.endswith(".xlsx") for n in names), names)
                    xlsx_bytes = zf.read(next(n for n in names if n.endswith(".xlsx")))
                    self.assertTrue(xlsx_bytes.startswith(b"PK"), "Fallback XLSX must be a valid zip workbook")

                # When BOTH openpyxl and xlsxwriter are missing, raise a clear explicit message.
                with mock.patch("builtins.__import__", side_effect=_block_both):
                    with self.assertRaisesRegex(RuntimeError, "openpyxl.*xlsxwriter"):
                        export.export_journal_bundle(
                            scope="filtered",
                            formats=["xlsx"],
                            scenario_run_id="srun-no-openpyxl",
                        )
            finally:
                wb.DATA = prev_data
                wb.PREVIEW_ONLY = prev_preview

    def test_repeated_worker_lifecycles_leave_no_orphans_or_stale_registries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="puma-parity-stab-") as tmp:
            root = Path(tmp)
            mod_dir = root / "mods"
            mod_dir.mkdir()
            (mod_dir / "stab_doubles.py").write_text(
                """import logging
_ROUTES = {}
class _Rem:
    current_package = "com.example"
    current_activity = ".Main"
    page_source = "<hierarchy/>"
    def quit(self): pass
class _Drv:
    def __init__(self, udid):
        self.udid = udid
        self.driver = _Rem()
    def start_route_with_queries(self, from_query, to_query, transport_mode, speed, variance_absolute=0, variance_relative=0.0):
        _ROUTES[self.udid] = True
    def is_route_finished(self):
        return self.udid not in _ROUTES
    def stop_route(self, reset_location=True):
        _ROUTES.pop(self.udid, None)
    def reset_location(self):
        pass
class StabDriverCap:
    def __init__(self, device_udid, appium_server="", **kw):
        self.driver = _Drv(device_udid)
        self.states = []
        self.app_popups = []
        self.gtl_logger = logging.getLogger("stab")
    def start_route_with_queries(self, from_query, to_query, transport_mode, speed, variance_absolute=0, variance_relative=0.0):
        self.driver.start_route_with_queries(from_query, to_query, transport_mode, speed, variance_absolute, variance_relative)
    def is_route_finished(self):
        return self.driver.is_route_finished()
    def stop_route(self, reset_location=True):
        self.driver.stop_route(reset_location=reset_location)
    def reset_location(self):
        self.driver.reset_location()
""",
                encoding="utf-8",
            )
            fake_research = root / "research"
            fake_repo = fake_research / "puma"
            sg = fake_repo / "puma" / "state_graph"
            sg.mkdir(parents=True)
            (fake_repo / "puma" / "__init__.py").write_text("", encoding="utf-8")
            (sg / "__init__.py").write_text("", encoding="utf-8")
            (sg / "android_driver.py").write_text("from stab_doubles import StabDriverCap as AndroidPumaDriver\n", encoding="utf-8")
            (sg / "puma_driver.py").write_text("_routes = {}\n_PumaDriver__drivers = {}\n", encoding="utf-8")

            spawned_procs: list[subprocess.Popen] = []
            seen_uids: set[str] = set()
            for idx in range(5):
                serial = f"SYNTH-STAB-{idx:03d}"
                client = PersistentSessionWorkerClient(
                    scenario_run_id=f"srun-stab-{idx}",
                    device_id=f"dev-stab-{idx}",
                    serial=serial,
                    hardware_serial_sha256=_sha256(serial),
                    platform="android",
                    appium_server="http://127.0.0.1:4723",
                    project_root=REPO_ROOT,
                    env_overrides={"PYTHONPATH": f"{mod_dir}{os.pathsep}{REPO_ROOT}"},
                )
                seen_uids.add(client.session_uid)
                try:
                    client.start()
                    if client._proc is not None:
                        spawned_procs.append(client._proc)
                    cfg = {
                        "id": "device_location",
                        "name": "Location & Route (Android)",
                        "package": "",
                        "platform": "android",
                        "driver_capability": True,
                        "module": "puma.state_graph.android_driver",
                        "class_name": "AndroidPumaDriver",
                        "bundle_path": str(fake_repo),
                        "research": str(fake_research),
                        "version": "7.1.0",
                        "commit": PINNED_COMMIT,
                        "revision": 1,
                        "appium": "http://127.0.0.1:4723",
                        "steps": [{
                            "action": "start_route_with_queries",
                            "label": "Start route",
                            "arguments": {"from_query": "Enderby", "to_query": "Warwick", "transport_mode": "car", "speed": 30},
                            "expected": "Started",
                            "check": "manual",
                            "target": "",
                            "screenshot": False,
                        }],
                        "policies": {"require_app_version": False},
                    }
                    rc, log_txt, _ = client.run_step(cfg, root / f"out-{idx}", version="7.1.0", android="15")
                    self.assertEqual(rc, 0, log_txt)
                finally:
                    ev = client.cleanup_and_close()
                self.assertTrue(ev["route_stopped"], f"Cycle {idx} failed to stop route: {ev}")
                self.assertTrue(ev["location_reset_confirmed"], f"Cycle {idx} failed reset confirmation: {ev}")
                self.assertFalse(ev["residual_location_state_possible"])

            self.assertEqual(len(seen_uids), 5)
            self.assertEqual(len(spawned_procs), 5)
            for proc in spawned_procs:
                self.assertIsNotNone(proc.poll(), f"Orphan worker subprocess still alive: pid={proc.pid}")

    def test_extracted_release_archive_smoke_and_parity_gate(self) -> None:
        archive = _find_release_archive()
        if archive is None:
            self.skipTest(f"Release archive not built yet under {ARTIFACTS_DIR} (Wave 5 will run with archive present).")

        with tempfile.TemporaryDirectory(prefix="puma-parity-zip-") as tmp:
            extract_dir = Path(tmp) / "extracted"
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(extract_dir)

            # Support archives with or without a single top-level wrapper folder.
            if (extract_dir / "VERSION").is_file():
                app_root = extract_dir
            else:
                children = [p for p in extract_dir.iterdir() if p.is_dir()]
                self.assertEqual(len(children), 1, f"Unexpected archive layout: {children}")
                app_root = children[0]

            self.assertTrue((app_root / "VERSION").is_file())
            self.assertEqual((app_root / "VERSION").read_text(encoding="utf-8").strip(), "0.9.0-rc.5")
            self.assertTrue((app_root / "docs" / "parity" / "PUMAPY_API_INVENTORY.json").is_file())

            env = {**os.environ}
            staging = _find_staging_root()
            if staging is not None:
                env["PUMA_RESEARCH_ROOT"] = str(staging)
            smoke = subprocess.run(
                [
                    sys.executable,
                    "-X",
                    "utf8",
                    "-c",
                    "import action_catalog, action_runner, export, journal_store, server; "
                    "from puma_canvas.parity.presets import list_parity_presets; "
                    "p = list_parity_presets(); assert len(p) == 5, len(p)",
                ],
                cwd=str(app_root),
                env=env,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(smoke.returncode, 0, f"Extracted archive import smoke failed:\n{smoke.stderr}")

            audit_script = app_root / "scripts" / "generate_pumapy_parity_audit.py"
            self.assertTrue(audit_script.is_file())
            if staging is not None:
                chk = subprocess.run(
                    [sys.executable, "-X", "utf8", str(audit_script), "--check"],
                    cwd=str(app_root),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=60,
                )
                self.assertEqual(chk.returncode, 0, f"Parity audit --check failed:\n{chk.stdout}\n{chk.stderr}")


if __name__ == "__main__":
    unittest.main()
