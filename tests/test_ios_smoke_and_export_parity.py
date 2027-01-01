"""Tests for local_test_page, ios_smoke four-stage evidence, redaction, and export parity."""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
import shutil
import sys
import tempfile
import types
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from openpyxl import load_workbook

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import export
import journal_store
import workbench as wb
from puma_canvas import ios_smoke, local_test_page


def _top_level_imports(py_path: Path) -> set[str]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _isolated_data(tc: unittest.TestCase) -> Path:
    tmp = tempfile.TemporaryDirectory(prefix="puma-smoke-exp-")
    old_data = wb.DATA
    wb.DATA = Path(tmp.name).resolve()
    wb.setup()

    def _cleanup() -> None:
        journal_store.clear_dataset_meta_cache()
        wb.DATA = old_data
        tmp.cleanup()

    tc.addCleanup(_cleanup)
    return wb.DATA


def _seed_ios_device(device_id: str = "dev-synth-ios-1") -> None:
    details = {
        "platform": "ios",
        "model": "iPhone 16",
        "manufacturer": "Apple",
        "os_version": "26.2",
        "timezone": "UTC",
        "clock_offset_ms": 0,
        "state": "device",
    }
    with wb.transaction() as db:
        journal_store.ensure_schema(db)
        db.execute(
            "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
            (device_id, "IOS-SYNTH-001", "Lab iPhone", "2026-12-29T18:00:00.000Z", json.dumps(details)),
        )


def _verify_sha256sums(directory: Path) -> list[str]:
    sums_path = directory / "SHA256SUMS.txt"
    assert sums_path.is_file(), "SHA256SUMS.txt missing"
    checked: list[str] = []
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, name = line.split("  ", 1)
        target = directory / name
        assert target.is_file(), f"Missing checksummed file: {name}"
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        assert actual == digest, f"SHA-256 mismatch for {name}: {actual} != {digest}"
        checked.append(name)
    return checked


class TestLocalTestPage(unittest.TestCase):
    def test_pure_stdlib_top_level_imports(self) -> None:
        imports = _top_level_imports(REPO_ROOT / "puma_canvas" / "local_test_page.py")
        stdlib = set(sys.stdlib_module_names)
        self.assertTrue(imports.issubset(stdlib), f"Non-stdlib imports: {imports - stdlib}")

    def test_loopback_server_serves_marker_and_records_sanitised_receipts(self) -> None:
        marker = local_test_page.generate_run_marker("PUMA")
        self.assertRegex(marker, r"^PUMA-[0-9A-F]{12}$")

        with tempfile.TemporaryDirectory(prefix="puma-ltp-") as tmp:
            receipts_file = Path(tmp) / "receipts.jsonl"
            srv = local_test_page.LocalTestPageServer(
                run_marker=marker,
                bind_host="127.0.0.1",
                port=0,
                receipts_path=receipts_file,
            )
            with srv:
                self.assertFalse(srv.bound_non_loopback)
                self.assertEqual(srv.warnings, [])

                # /health
                with urllib.request.urlopen(f"{srv.base_url}/health", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    health = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(health["ok"])
                self.assertEqual(health["marker_path"], f"/marker/{marker}")

                # / landing page (without ?marker= does not falsely count as matched)
                with urllib.request.urlopen(f"{srv.base_url}/", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    root_html = resp.read().decode("utf-8")
                self.assertIn(marker, root_html)

                # /marker/<wrong> returns 404 and marker_matched=False
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"{srv.base_url}/marker/WRONG-000000000000", timeout=5)
                self.assertEqual(ctx.exception.code, 404)
                ctx.exception.close()

                # /marker/<exact> with seeded secret and LAN IP in User-Agent
                req = urllib.request.Request(
                    srv.url_for_marker(),
                    headers={"User-Agent": "MobileSafari/26.2 token=TOPSECRET99 192.168.10.44"},
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("X-PUMA-Run-Marker"), marker)
                    page_html = resp.read().decode("utf-8")
                self.assertIn(marker, page_html)
                self.assertIn("MARKER MATCHED", page_html)

                receipts = srv.get_receipts()
                self.assertEqual(len(receipts), 4)
                self.assertEqual(len(srv.matched_receipts()), 1)

            # Confirm clean shutdown (connection refused after context exit).
            with self.assertRaises((OSError, urllib.error.URLError)):
                urllib.request.urlopen(f"{srv.base_url}/health", timeout=0.5)

            # Verify JSONL receipts contain only remote_addr_class and no raw IP or secret.
            raw_jsonl = receipts_file.read_text(encoding="utf-8")
            self.assertNotIn("127.0.0.1", raw_jsonl)
            self.assertNotIn("192.168.10.44", raw_jsonl)
            self.assertNotIn("TOPSECRET99", raw_jsonl)
            parsed = [json.loads(line) for line in raw_jsonl.splitlines() if line.strip()]
            self.assertEqual(len(parsed), 4)
            for item in parsed:
                self.assertIn(item["remote_addr_class"], {"loopback", "non_loopback"})
                self.assertEqual(item["remote_addr_class"], "loopback")
                self.assertIn("hit_id", item)
                self.assertIn("received_at_utc", item)
                self.assertIn("path", item)
                self.assertIn("method", item)
                self.assertIn("user_agent", item)
                self.assertNotIn("remote_addr", item)

    def test_reachability_honesty_warnings(self) -> None:
        # example.test must never be assumed resolvable.
        ex = local_test_page.assess_url_reachability("https://example.test/marker/PUMA-1234567890AB")
        self.assertEqual(ex["address_class"], "reserved_non_routable")
        self.assertIs(ex["reachable_from_host"], False)
        self.assertIs(ex["reachable_from_device_assumed"], False)
        self.assertTrue(any("example.test" in w for w in ex["warnings"]))

        # localhost / 127.0.0.1 on physical iPhone must warn clearly and never assume reachability.
        for loopback_url in (
            "http://127.0.0.1:8765/marker/PUMA-1234567890AB",
            "http://localhost:8765/marker/PUMA-1234567890AB",
        ):
            res = local_test_page.assess_url_reachability(loopback_url, target_is_physical_device=True)
            self.assertEqual(res["address_class"], "loopback")
            self.assertIs(res["reachable_from_device_assumed"], False)
            self.assertFalse(res["internet_required"])
            joined = " ".join(res["warnings"])
            self.assertIn("NOT reachable from a physical", joined)

        # Simulator also never assumes reachability without receipt.
        sim = local_test_page.assess_url_reachability(
            "http://127.0.0.1:8765/marker/PUMA-1234567890AB", target_is_simulator=True
        )
        self.assertIs(sim["reachable_from_device_assumed"], False)

        # Private LAN IP is scrubbed in returned summary and warns to stop after run.
        lan = local_test_page.assess_url_reachability(
            "http://192.168.50.12:8765/marker/PUMA-1234567890AB", target_is_physical_device=True
        )
        self.assertEqual(lan["address_class"], "private_lan")
        self.assertIs(lan["reachable_from_device_assumed"], False)
        self.assertNotIn("192.168.50.12", json.dumps(lan))
        self.assertTrue(any("stop" in w.lower() for w in lan["warnings"]))

        # Non-loopback bind emits explicit operator warning.
        non_loop = local_test_page.LocalTestPageServer(bind_host="0.0.0.0", port=0)
        self.assertTrue(non_loop.bound_non_loopback)
        self.assertTrue(non_loop.warnings)
        self.assertIn("stop", " ".join(non_loop.warnings).lower())

        # classify_remote_addr covers loopback, IPv4-mapped loopback, and LAN.
        self.assertEqual(local_test_page.classify_remote_addr("127.0.0.1"), "loopback")
        self.assertEqual(local_test_page.classify_remote_addr("::1"), "loopback")
        self.assertEqual(local_test_page.classify_remote_addr("::ffff:127.0.0.1"), "loopback")
        self.assertEqual(local_test_page.classify_remote_addr("192.168.1.42"), "non_loopback")


class TestIosSmokeEvidence(unittest.TestCase):
    def test_pure_stdlib_top_level_imports(self) -> None:
        imports = _top_level_imports(REPO_ROOT / "puma_canvas" / "ios_smoke.py")
        stdlib = set(sys.stdlib_module_names)
        self.assertTrue(imports.issubset(stdlib), f"Non-stdlib imports: {imports - stdlib}")

    def _make_fake_safari(self, *, on_visit=None, raise_on_visit=None):
        png_bytes = b"\x89PNG\r\n\x1a\npuma-synthetic"

        class _FakeRawDriver:
            def quit(self) -> None:
                pass

            def get_screenshot_as_png(self) -> bytes:
                return png_bytes

        class _FakeInnerDriver:
            def __init__(self) -> None:
                self.driver = _FakeRawDriver()

            def _device_info(self) -> dict:
                return {
                    "isSimulator": True,
                    "lockdownInfo": {"ProductVersion": "26.2", "ProductType": "iPhone17,1"},
                }

            def get_app_version(self, _bundle_id: str) -> str:
                return "26.2"

        class _FakeSafari:
            def __init__(self, _udid: str, **_kw) -> None:
                self.driver = _FakeInnerDriver()
                self.app_popups = []

            def visit_url_new_tab(self, url_string: str) -> None:
                if raise_on_visit is not None:
                    raise raise_on_visit
                if on_visit is not None:
                    on_visit(url_string)

        return _FakeSafari

    def test_four_stage_separation_command_return_is_not_display_or_artefact_proof(self) -> None:
        raw_udid = "00008110-0011223344556677"
        marker = "PUMA-AABBCCDDEEFF"
        with tempfile.TemporaryDirectory(prefix="puma-smoke-4s-") as tmp:
            out_dir = Path(tmp) / "run1"
            res = ios_smoke.run_safari_smoke(
                udid=raw_udid,
                output_dir=out_dir,
                host_platform="darwin",
                simulator=True,
                serve_test_page=True,
                run_marker=marker,
                execution_scope="native_puma",
                git_revision="a9a6a77",
                which_fn=lambda _n: "/usr/bin/fake",
                runner_fn=lambda cmd, **_kw: types.SimpleNamespace(returncode=0, stdout="Xcode 26.2", stderr=""),
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=self._make_fake_safari(),
            )
            # Safari launched and navigation returned, but NO HTTP hit receipt arrived!
            self.assertEqual(res["status"], "passed")
            self.assertIs(res["stages"]["safari_launched"]["confirmed"], True)
            self.assertIs(res["stages"]["navigation_requested"]["confirmed"], True)
            self.assertIsNone(res["stages"]["page_displayed"]["confirmed"])
            self.assertIsNone(res["stages"]["artefact_verified"]["confirmed"])
            self.assertIs(res["epistemic_stages"]["reported_successful"], True)
            self.assertIs(res["epistemic_stages"]["independently_observed"], False)
            self.assertIs(res["epistemic_stages"]["artefact_independently_verified"], False)
            self.assertIs(res["epistemic_stages"]["automation_success_is_artefact_proof"], False)
            self.assertIs(res["cleanup"]["test_page_stopped"], True)
            self.assertTrue(res["device_ref"].startswith("dev-"))
            self.assertEqual(res["git_revision"], "a9a6a77")

            # Verify raw/ vs shareable/ separation and copy integrity.
            raw_dir = out_dir / "raw"
            shareable_dir = out_dir / "shareable"
            self.assertTrue((raw_dir / "smoke.log").is_file())
            self.assertTrue((out_dir / "smoke.log").is_file())
            self.assertTrue((out_dir / "smoke_result.json").is_file())
            self.assertFalse((shareable_dir / "smoke.log").exists())

            checked = _verify_sha256sums(shareable_dir)
            self.assertEqual(sorted(checked), ["smoke_report.md", "smoke_result.json"])

            # Copy shareable/ elsewhere and re-verify checksums.
            copied = Path(tmp) / "copied_shareable"
            shutil.copytree(shareable_dir, copied)
            self.assertEqual(sorted(_verify_sha256sums(copied)), ["smoke_report.md", "smoke_result.json"])

            # Verify raw UDID and private paths absent from shareable/.
            share_json = (copied / "smoke_result.json").read_text(encoding="utf-8")
            share_md = (copied / "smoke_report.md").read_text(encoding="utf-8")
            for blob in (share_json, share_md):
                self.assertNotIn(raw_udid, blob)
                self.assertNotIn(raw_udid[-6:], blob)
                self.assertNotIn(str(tmp), blob)
                self.assertIn(res["device_ref"], blob)
                self.assertIn(marker, blob)
            self.assertIn("Observable Execution Stages", share_md)
            self.assertIn("Five-Level Epistemic Separation", share_md)

    def test_http_hit_receipt_confirms_page_displayed_but_not_artefact_verified_until_verified(self) -> None:
        raw_udid = "00008110-9988776655443322"
        marker = "PUMA-112233445566"
        expected_sha = hashlib.sha256(b"independent-acquisition-bytes").hexdigest()

        def _hit_page(url: str) -> None:
            with urllib.request.urlopen(url, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                resp.read()

        with tempfile.TemporaryDirectory(prefix="puma-smoke-hit-") as tmp:
            # First run: HTTP hit confirms page_displayed, still no independent artefact verifier.
            res_hit = ios_smoke.run_safari_smoke(
                udid=raw_udid,
                output_dir=Path(tmp) / "hit_only",
                host_platform="darwin",
                simulator=True,
                serve_test_page=True,
                run_marker=marker,
                which_fn=lambda _n: "/usr/bin/fake",
                runner_fn=lambda _cmd, **_kw: types.SimpleNamespace(returncode=0, stdout="", stderr=""),
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=self._make_fake_safari(on_visit=_hit_page),
            )
            self.assertIs(res_hit["stages"]["page_displayed"]["confirmed"], True)
            self.assertIsNone(res_hit["stages"]["artefact_verified"]["confirmed"])
            self.assertIs(res_hit["epistemic_stages"]["independently_observed"], True)
            self.assertIs(res_hit["epistemic_stages"]["artefact_independently_verified"], False)
            self.assertEqual(res_hit["test_page"]["matched_hits"], 1)

            # Second run: HTTP hit + valid independent SHA-256 verifier sets artefact_verified=True.
            res_ver = ios_smoke.run_safari_smoke(
                udid=raw_udid,
                output_dir=Path(tmp) / "verified",
                host_platform="darwin",
                simulator=True,
                serve_test_page=True,
                run_marker="PUMA-223344556677",
                which_fn=lambda _n: "/usr/bin/fake",
                runner_fn=lambda _cmd, **_kw: types.SimpleNamespace(returncode=0, stdout="", stderr=""),
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=self._make_fake_safari(on_visit=_hit_page),
                independent_artefact_verifier=lambda _ctx: {
                    "verified": True,
                    "sha256": expected_sha,
                    "filename": "acquired.plist",
                    "byte_size": 29,
                },
            )
            self.assertIs(res_ver["stages"]["page_displayed"]["confirmed"], True)
            self.assertIs(res_ver["stages"]["artefact_verified"]["confirmed"], True)
            self.assertIs(res_ver["epistemic_stages"]["artefact_independently_verified"], True)
            self.assertIs(res_ver["epistemic_stages"]["automation_success_is_artefact_proof"], False)
            _verify_sha256sums(Path(tmp) / "verified" / "shareable")

    def test_native_canvas_local_and_remote_distinct_markers_and_seeded_redaction(self) -> None:
        raw_udid = "00008110-DEADBEEF12345678"
        seeded_secret = "sk-sample-SUPERSECRET9876"
        seeded_lan = "192.168.77.88"
        seeded_path = r"C:\Users\forensic-alice\private\evidence.log"
        seeded_filename = f"capture_token={seeded_secret}_{seeded_lan}_{raw_udid}.bin"

        with tempfile.TemporaryDirectory(prefix="puma-smoke-redact-") as tmp:
            res = ios_smoke.run_safari_smoke(
                udid=raw_udid,
                output_dir=Path(tmp) / "native_vs_canvas",
                host_platform="darwin",
                execution_scope="native_puma",
                run_marker="PUMA-NATIVE000001",
                canvas_url="http://127.0.0.1:8787/",
                compare_canvas=True,
                which_fn=lambda _n: "/usr/bin/fake",
                runner_fn=lambda _cmd, **_kw: types.SimpleNamespace(returncode=0, stdout="", stderr=""),
                appium_status_probe=lambda _url: {"reachable": True, "ready": True, "error": ""},
                safari_factory=self._make_fake_safari(),
                canvas_runner=lambda ctx: {
                    "status": "failed",
                    "execution_scope": "canvas_remote",
                    "run_marker": ctx["run_marker"],
                    "error": {
                        "message": f"failed token={seeded_secret} at {seeded_lan} path={seeded_path} udid={raw_udid}",
                        "nested": {
                            "filename": seeded_filename,
                            "api_key": seeded_secret,
                            f"log_{seeded_lan}": f"Bearer {seeded_secret}",
                        },
                    },
                },
            )
            self.assertEqual(res["divergence_classification"], "canvas_adapter_defect")
            self.assertTrue(res["comparison"]["markers_distinct"])
            self.assertNotEqual(res["comparison"]["native_run_marker"], res["comparison"]["canvas_run_marker"])
            self.assertEqual(res["comparison"]["native_scope"], "native_puma")
            self.assertEqual(res["comparison"]["canvas_scope"], "canvas_remote")

            # Verify seeded redaction across filenames, nested error dicts, and markdown report.
            shareable_dir = Path(tmp) / "native_vs_canvas" / "shareable"
            for name in ("smoke_result.json", "smoke_report.md"):
                content = (shareable_dir / name).read_text(encoding="utf-8")
                self.assertNotIn(seeded_secret, content, msg=name)
                self.assertNotIn(seeded_lan, content, msg=name)
                self.assertNotIn("forensic-alice", content, msg=name)
                self.assertNotIn(raw_udid, content, msg=name)
                self.assertNotIn(raw_udid[-6:], content, msg=name)
            _verify_sha256sums(shareable_dir)

            # Explicit warning when native and canvas accidentally share a marker.
            same = ios_smoke.compare_native_and_canvas(
                {"status": "passed", "run_marker": "PUMA-SAME11111111", "execution_scope": "native_puma"},
                {"status": "passed", "run_marker": "PUMA-SAME11111111", "execution_scope": "canvas_local"},
            )
            self.assertIs(same["markers_distinct"], False)
            self.assertTrue(same["marker_warning"])


class TestExportPartialRunParity(unittest.TestCase):
    def setUp(self) -> None:
        _isolated_data(self)
        _seed_ios_device("dev-synth-ios-1")

    def test_partial_failed_cancelled_uncertain_parity_across_jsonld_csv_xlsx_zip(self) -> None:
        entries_spec = [
            ("partial_returned", "returned", True, False, "a" * 64, "1" * 64, ""),
            ("failed_run", "failed", False, False, "b" * 64, "2" * 64, ""),
            ("cancelled_run", "cancelled", False, True, "c" * 64, "3" * 64, ""),
            ("uncertain_run", "uncertain", False, False, "d" * 64, "4" * 64, ""),
        ]
        for label, state, partial_flag, cancelled_flag, p_sha, m_sha, src_ts in entries_spec:
            journal_store.record_automated_action(
                device_id="dev-synth-ios-1",
                action_id=f"ios.safari.{label}",
                intended_activity=f"Sample {label}",
                state=state,
                partial_completion=partial_flag,
                cancelled=cancelled_flag,
                payload_sha256=p_sha,
                mission_sha256=m_sha,
                source_occurred_at=src_ts,
                device_os_version="",
                device_platform="ios",
            )

        _, _, csv_raw = export.export_journal_bundle(scope="all_phones", formats=["csv"], tz_name="UTC")
        _, _, xlsx_raw = export.export_journal_bundle(scope="all_phones", formats=["xlsx"], tz_name="UTC")
        _, _, jsonld_raw = export.export_journal_bundle(scope="all_phones", formats=["jsonld"], tz_name="UTC")
        _, _, zip_raw = export.export_journal_bundle(
            scope="all_phones", formats=["package", "manifest", "csv", "xlsx", "jsonld"], tz_name="UTC"
        )

        # CSV rows
        csv_rows = list(csv.reader(io.StringIO(csv_raw.decode("utf-8-sig"))))
        csv_hdrs = csv_rows[0]
        csv_data = [dict(zip(csv_hdrs, row)) for row in csv_rows[1:]]
        self.assertEqual(len(csv_data), 4)

        # XLSX rows
        book = load_workbook(io.BytesIO(xlsx_raw), data_only=True)
        ws = book["Journal Activities"]
        xlsx_hdrs = [ws.cell(4, c).value for c in range(1, ws.max_column + 1)]
        xlsx_data = [
            {xlsx_hdrs[i]: ws.cell(r, i + 1).value for i in range(len(xlsx_hdrs))}
            for r in range(5, ws.max_row + 1)
            if ws.cell(r, 1).value is not None
        ]
        self.assertEqual(len(xlsx_data), 4)

        # Overview sheet must NOT count partial_completion=True (even with run_outcome='returned') as Returned!
        ws_ov = book["Overview"]
        ov_map = {ws_ov.cell(r, 1).value: ws_ov.cell(r, 2).value for r in range(5, ws_ov.max_row + 1)}
        self.assertEqual(ov_map["Returned"], 0)
        self.assertEqual(ov_map["Partial"], 1)

        # JSON-LD nodes
        ld = json.loads(jsonld_raw.decode("utf-8"))
        action_nodes = [
            n for n in ld["@graph"]
            if isinstance(n.get("@type"), list) and "case-investigation:InvestigativeAction" in n["@type"]
        ]
        self.assertEqual(len(action_nodes), 4)

        csv_by_sha = {r["Payload SHA-256"]: r for r in csv_data}
        xlsx_by_sha = {r["Payload SHA-256"]: r for r in xlsx_data}
        ld_by_sha = {n["puma:payloadSha256"]: n for n in action_nodes}
        self.assertEqual(set(csv_by_sha), set(xlsx_by_sha))
        self.assertEqual(set(csv_by_sha), set(ld_by_sha))

        for _label, _state, partial_flag, cancelled_flag, p_sha, m_sha, _src_ts in entries_spec:
            cr = csv_by_sha[p_sha]
            xr = xlsx_by_sha[p_sha]
            ln = ld_by_sha[p_sha]

            self.assertEqual(cr["Mission SHA-256"], m_sha)
            self.assertEqual(xr["Mission SHA-256"], m_sha)
            self.assertEqual(ln["puma:missionSha256"], m_sha)
            self.assertEqual(cr["Epistemic Summary"], xr["Epistemic Summary"])

            stages = ln["puma:epistemicStages"]
            self.assertIs(stages["reported_successful"], False)
            self.assertIs(stages["artefact_independently_verified"], False)
            self.assertIs(ln["puma:automationSuccessIsArtefactProof"], False)
            self.assertIs(ln["puma:partialCompletion"], partial_flag)
            self.assertIs(ln["puma:cancelled"], cancelled_flag)
            self.assertIn("reported_successful=false", cr["Epistemic Summary"])
            self.assertIn("artefact_independently_verified=false", cr["Epistemic Summary"])

        # ZIP package SHA256SUMS.txt covers every archived member.
        with zipfile.ZipFile(io.BytesIO(zip_raw), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("journal.csv", names)
            self.assertIn("journal.xlsx", names)
            self.assertIn("gtd-provenance.jsonld", names)
            self.assertIn("SHA256SUMS.txt", names)
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            self.assertEqual(manifest["summary"]["returned"], 0)
            self.assertEqual(manifest["summary"]["partial"], 1)
            self.assertEqual(manifest["summary"]["cancelled"], 1)
            sums_checked = 0
            for line in zf.read("SHA256SUMS.txt").decode("utf-8").splitlines():
                if not line.strip():
                    continue
                digest, member = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(zf.read(member)).hexdigest(), digest, msg=member)
                sums_checked += 1
            self.assertGreaterEqual(sums_checked, 4)

    def test_exec_state_key_and_missing_optional_fields(self) -> None:
        self.assertEqual(
            export._journal_exec_state_key({"run_outcome": "returned", "partial_completion": True}),
            "partial",
        )
        self.assertEqual(
            export._journal_exec_state_key({"run_outcome": "returned", "cancelled": True}),
            "skipped",
        )
        # Missing optional numeric fields encoded as "" must not raise ValueError.
        ctx = {
            "tz_name": "UTC",
            "scope": "all_phones",
            "scope_label": "All phones",
            "scope_detail": "test",
            "generated_at": "2026-12-29T18:00:00.000Z",
            "stem": "test-partial",
            "summary": {"total": 1},
            "phones": [],
            "directions": [],
            "amendment_rows": [],
            "entries": [
                {
                    "id": "j-missing-1",
                    "seq": 1,
                    "entry_kind": "automated_action",
                    "run_outcome": "uncertain",
                    "partial_completion": True,
                    "source_occurred_at": None,
                    "app_version": None,
                    "device_os_version": None,
                    "source_monotonic_seq": "",
                    "clock_offset_ms": "",
                    "clock_uncertainty_ms": "",
                    "payload_sha256": "e" * 64,
                    "mission_sha256": "f" * 64,
                }
            ],
        }
        csv_bytes = export._journal_csv_bytes_from_ctx(ctx)
        xlsx_bytes = export._journal_xlsx_bytes_from_ctx(ctx)
        jsonld_bytes = export._journal_case_uco_jsonld_bytes_from_ctx(ctx, [])
        self.assertIn(b"reported_successful=false", csv_bytes)
        self.assertTrue(len(xlsx_bytes) > 0)
        ld = json.loads(jsonld_bytes.decode("utf-8"))
        action_node = next(
            n for n in ld["@graph"]
            if isinstance(n.get("@type"), list) and "case-investigation:InvestigativeAction" in n["@type"]
        )
        self.assertIs(action_node["puma:partialCompletion"], True)
        self.assertNotIn("puma:appVersion", action_node)
        self.assertNotIn("puma:deviceOsVersion", action_node)
        self.assertNotIn("puma:sourceMonotonicSeq", action_node)

    def test_cli_flags_smoke_dry_run_and_local_test_page(self) -> None:
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            rc_ltp = local_test_page.main([
                "--marker", "PUMA-CLI000001",
                "--bind", "127.0.0.1",
                "--port", "0",
                "--duration-s", "0.05",
            ])
        self.assertEqual(rc_ltp, 0)
        lines = [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]
        self.assertEqual(lines[0]["status"], "listening")
        self.assertEqual(lines[0]["run_marker"], "PUMA-CLI000001")
        self.assertEqual(lines[-1]["total_hits"], 0)

        with tempfile.TemporaryDirectory(prefix="puma-cli-smoke-") as tmp:
            out_dir = Path(tmp) / "cli_out"
            buf2 = io.StringIO()
            with mock.patch("sys.stdout", buf2):
                rc_smoke = ios_smoke.main([
                    "--udid", "00008110-CLI000000000001",
                    "--output", str(out_dir),
                    "--dry-run",
                    "--serve-test-page",
                    "--bind-test-page", "127.0.0.1",
                    "--test-page-port", "0",
                    "--run-marker", "PUMA-CLI000002",
                    "--execution-scope", "canvas_local",
                    "--canvas-url", "http://127.0.0.1:8787/",
                ])
            self.assertEqual(rc_smoke, 2)
            payload = json.loads(buf2.getvalue())
            self.assertEqual(payload["status"], "pending_physical_hardware")
            self.assertEqual(payload["execution_scope"], "canvas_local")
            self.assertEqual(payload["run_marker"], "PUMA-CLI000002")
            self.assertIs(payload["cleanup"]["test_page_stopped"], True)
            self.assertIsNone(payload["stages"]["page_displayed"]["confirmed"])
            self.assertIsNone(payload["stages"]["artefact_verified"]["confirmed"])
            _verify_sha256sums(out_dir / "shareable")


if __name__ == "__main__":
    unittest.main()
