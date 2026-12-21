"""Tests for Pod C5-04 standalone ``puma_canvas.synthetic_core`` package."""

from __future__ import annotations

import ast
import binascii
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

WORKTREE_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = WORKTREE_ROOT / "puma_canvas" / "synthetic_core"
CLI_PATH = CORE_DIR / "cli.py"

if str(WORKTREE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKTREE_ROOT))

from puma_canvas.synthetic_core import (  # noqa: E402
    ACTIVITY_OUTCOMES,
    CONTENT_ORIGINS,
    CORE_IMPORT_MANIFEST_SCHEMA,
    CORE_MANIFEST_SCHEMA,
    DEFAULT_REFERENCE_TIME_UTC,
    DEVICE_ENVIRONMENTS,
    EXECUTION_METHODS,
    MANIFEST_FILENAME,
    NO_DEVICE_MUTATION_STATEMENT,
    OPENLY_SYNTHETIC_TAG,
    PRACTITIONER_VERDICTS,
    GenerationSpec,
    ImportedDataset,
    ProvenanceRecord,
    generate_bmp,
    generate_bundle,
    generate_csv_document,
    generate_jsonl_document,
    generate_png,
    generate_svg,
    generate_text_document,
    generate_wav,
    import_dataset,
    inspect_bundle,
    sha256_file,
)

FORBIDDEN_IMPORT_NAMES = (
    "avd_manager",
    "synthetic_provisioner",
    "synthetic_studio",
    "workbench",
    "server",
    "action_runner",
    "scenario_engine",
    "journal_store",
    "export",
    "appium",
    "adb",
    "pumapy",
    "selenium",
    "PIL",
    "openpyxl",
    "requests",
    "socket",
    "subprocess",
)


def _snapshot_tree_hashes(root: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            snapshot[rel] = sha256_file(path)
    return snapshot


def _clean_neutral_env(*, include_pythonpath: bool = False) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("PUMA_RESEARCH_ROOT", "PYTHONPATH", "PYTHONHOME")
    }
    if include_pythonpath:
        env["PYTHONPATH"] = str(WORKTREE_ROOT)
    return env


def _verify_png_bytes(data: bytes) -> tuple[int, int, dict[str, str]]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise AssertionError("Missing PNG signature")
    pos = 8
    ihdr_info: tuple[int, int] | None = None
    idat_parts: list[bytes] = []
    texts: dict[str, str] = {}
    saw_iend = False
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        chunk_type = data[pos + 4 : pos + 8]
        chunk_data = data[pos + 8 : pos + 8 + length]
        stored_crc = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])[0]
        actual_crc = binascii.crc32(chunk_type + chunk_data) & 0xFFFFFFFF
        if stored_crc != actual_crc:
            raise AssertionError(f"CRC mismatch for PNG chunk {chunk_type!r}")
        if chunk_type == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, interlace = struct.unpack(
                ">IIBBBBB", chunk_data
            )
            if (bit_depth, color_type, comp, filt, interlace) != (8, 2, 0, 0, 0):
                raise AssertionError("Unexpected PNG IHDR format")
            ihdr_info = (width, height)
        elif chunk_type == b"tEXt":
            key, value = chunk_data.split(b"\x00", 1)
            texts[key.decode("latin-1")] = value.decode("latin-1")
        elif chunk_type == b"IDAT":
            idat_parts.append(chunk_data)
        elif chunk_type == b"IEND":
            saw_iend = True
        pos += 12 + length
    if not ihdr_info or not idat_parts or not saw_iend:
        raise AssertionError("PNG missing required IHDR, IDAT, or IEND chunk")
    decompressed = zlib.decompress(b"".join(idat_parts))
    width, height = ihdr_info
    expected_len = height * (1 + width * 3)
    if len(decompressed) != expected_len:
        raise AssertionError(f"Unexpected decompressed PNG size {len(decompressed)} != {expected_len}")
    return width, height, texts


def _verify_wav_bytes(data: bytes) -> dict[str, int]:
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise AssertionError("Missing RIFF/WAVE header")
    riff_size = struct.unpack("<I", data[4:8])[0]
    if riff_size + 8 != len(data):
        raise AssertionError(f"RIFF length mismatch: {riff_size + 8} != {len(data)}")
    pos = 12
    fmt_info: dict[str, int] | None = None
    data_len: int | None = None
    saw_icmt = False
    while pos < len(data):
        fourcc = data[pos : pos + 4]
        size = struct.unpack("<I", data[pos + 4 : pos + 8])[0]
        payload = data[pos + 8 : pos + 8 + size]
        if fourcc == b"fmt ":
            audio_fmt, channels, sample_rate, byte_rate, block_align, bits = struct.unpack(
                "<HHIIHH", payload[:16]
            )
            if audio_fmt != 1:
                raise AssertionError(f"Expected PCM format 1, got {audio_fmt}")
            if byte_rate != sample_rate * block_align:
                raise AssertionError("WAV byte_rate mismatch")
            fmt_info = {
                "channels": channels,
                "sample_rate": sample_rate,
                "bits_per_sample": bits,
                "block_align": block_align,
            }
        elif fourcc == b"data":
            data_len = size
        elif fourcc == b"LIST" and payload[:4] == b"INFO" and b"ICMT" in payload:
            saw_icmt = True
        pos += 8 + size + (size % 2)
    if fmt_info is None or data_len is None or data_len == 0 or not saw_icmt:
        raise AssertionError("WAV missing valid fmt, data, or INFO/ICMT chunk")
    fmt_info["data_bytes"] = data_len
    return fmt_info


class TestIsolationAndProvenance(unittest.TestCase):
    def test_ast_zero_forbidden_imports_and_stdlib_only(self) -> None:
        stdlib_names = set(sys.stdlib_module_names)
        py_files = sorted(CORE_DIR.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 6)
        for py_file in py_files:
            source = py_file.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".", 1)[0]
                        self.assertIn(
                            top,
                            stdlib_names,
                            f"{py_file.name} imports non-stdlib module {alias.name!r}",
                        )
                        for forbidden in FORBIDDEN_IMPORT_NAMES:
                            self.assertNotIn(forbidden, alias.name)
                        self.assertFalse(alias.name.startswith("puma_canvas.farm_"))
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    for forbidden in FORBIDDEN_IMPORT_NAMES:
                        self.assertNotIn(forbidden, mod, f"{py_file.name} imports {mod!r}")
                    self.assertFalse(mod.startswith("puma_canvas.farm_"))
                    if node.level == 0 and mod:
                        top = mod.split(".", 1)[0]
                        if top != "puma_canvas":
                            self.assertIn(
                                top,
                                stdlib_names,
                                f"{py_file.name} imports non-stdlib module {mod!r}",
                            )
                        else:
                            self.assertTrue(
                                mod.startswith("puma_canvas.synthetic_core"),
                                f"{py_file.name} imports sibling Canvas module {mod!r}",
                            )

    def test_runtime_isolation_no_forbidden_sys_modules(self) -> None:
        code = (
            "import json, sys; "
            f"sys.path.insert(0, {str(WORKTREE_ROOT)!r}); "
            "import puma_canvas.synthetic_core as sc; "
            "print(json.dumps(sorted(sys.modules.keys())))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=tempfile.gettempdir(),
            env=_clean_neutral_env(),
            capture_output=True,
            text=True,
            check=True,
        )
        loaded = set(json.loads(proc.stdout))
        for mod_name in loaded:
            self.assertFalse(mod_name.startswith("puma_canvas.farm_"), mod_name)
            for forbidden in FORBIDDEN_IMPORT_NAMES:
                self.assertNotEqual(mod_name, forbidden)
                self.assertFalse(mod_name.endswith(f".{forbidden}"), mod_name)

    def test_six_dimension_provenance_validation(self) -> None:
        self.assertEqual(
            CONTENT_ORIGINS,
            ("generated", "user_supplied", "template_derived", "real_observed", "unknown"),
        )
        self.assertIn("puma_behavioural", EXECUTION_METHODS)
        self.assertIn("none", DEVICE_ENVIRONMENTS)
        self.assertIn("planned", ACTIVITY_OUTCOMES)
        self.assertIn("unreviewed", PRACTITIONER_VERDICTS)

        record = ProvenanceRecord(
            content_origin="generated",
            execution_method="not_executed",
            device_environment="none",
            activity_outcome="planned",
            observed_evidence=[{"kind": "sha256", "value": "abc"}],
            practitioner_verdict="unreviewed",
        )
        as_dict = record.to_dict()
        self.assertEqual(as_dict["observed_evidence_summary"]["count"], 1)
        self.assertEqual(ProvenanceRecord.from_dict(as_dict).content_origin, "generated")

        with self.assertRaises(ValueError):
            ProvenanceRecord(content_origin="invalid_origin")
        with self.assertRaises(ValueError):
            GenerationSpec(content_origin="user_supplied")
        with self.assertRaises(ValueError):
            ImportedDataset(
                source_path="a.csv",
                detected_kind="csv",
                imported_items=[],
                suggested_actions=[],
                files=[],
                warnings=[],
                content_origin="generated",
            )


class TestDeterminismAndMedia(unittest.TestCase):
    def test_three_runs_seed_42_bit_for_bit_identical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            spec = GenerationSpec(
                seed=42,
                persona_count=4,
                message_count=12,
                media_count=2,
                audio_count=1,
                svg_count=1,
                document_count=3,
                calendar_event_count=3,
                note_count=2,
                reference_time_utc=DEFAULT_REFERENCE_TIME_UTC,
            )
            snapshots: list[dict[str, str]] = []
            results: list[dict] = []
            for run_idx in range(3):
                out_dir = base / f"run_{run_idx}"
                res = generate_bundle(spec, out_dir)
                results.append(res)
                snapshots.append(_snapshot_tree_hashes(out_dir))

            self.assertEqual(snapshots[0], snapshots[1])
            self.assertEqual(snapshots[1], snapshots[2])
            self.assertIn(MANIFEST_FILENAME, snapshots[0])
            self.assertEqual(results[0]["manifest_sha256"], results[2]["manifest_sha256"])

            manifest = json.loads((base / "run_0" / MANIFEST_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], CORE_MANIFEST_SCHEMA)
            self.assertEqual(manifest["content_origin"], "generated")
            self.assertEqual(manifest["seed"], 42)
            self.assertEqual(manifest["spec_sha256"], spec.spec_sha256())
            self.assertEqual(manifest["device_mutation_statement"], NO_DEVICE_MUTATION_STATEMENT)
            self.assertEqual(manifest["provenance"]["execution_method"], "not_executed")
            self.assertEqual(manifest["provenance"]["device_environment"], "none")
            self.assertEqual(manifest["provenance"]["activity_outcome"], "not_attempted")
            self.assertEqual(manifest["provenance"]["practitioner_verdict"], "unreviewed")

            personas = json.loads((base / "run_0" / "personas.json").read_text(encoding="utf-8"))["personas"]
            for persona in personas:
                self.assertTrue(persona["email"].endswith(".example"))
                self.assertTrue(persona["phone_number"].startswith("07700 900"))
                self.assertTrue(persona["address"]["postcode"].startswith("ZZ99 "))
                self.assertIsNone(persona["vault_reference"])

            conv = json.loads((base / "run_0" / "conversations.json").read_text(encoding="utf-8"))
            thread_kinds = {t["thread_kind"] for t in conv["threads"]}
            self.assertIn("group", thread_kinds)
            all_msgs = [m for t in conv["threads"] for m in t["messages"]]
            self.assertTrue(any(m["edited"] for m in all_msgs))
            self.assertTrue(any(m["deleted"] for m in all_msgs))
            self.assertTrue(any(any(ord(ch) > 127 for ch in m["body"]) for m in all_msgs))

            intents = json.loads((base / "run_0" / "action_intents.json").read_text(encoding="utf-8"))["intents"]
            self.assertGreaterEqual(len(intents), 3)
            self.assertTrue(all(i["provenance"]["execution_method"] == "not_executed" for i in intents))

    def test_png_wav_svg_bmp_and_documents_validity(self) -> None:
        png_bytes, png_meta = generate_png(42, asset_id="img_t", nonce="NONCE-42", width=160, height=120)
        width, height, texts = _verify_png_bytes(png_bytes)
        self.assertEqual((width, height), (160, 120))
        self.assertEqual(texts["Classification"], OPENLY_SYNTHETIC_TAG)
        self.assertEqual(texts["Synthetic-Nonce"], "NONCE-42")
        self.assertEqual(png_meta["sha256"], hashlib.sha256(png_bytes).hexdigest())
        self.assertEqual(png_meta["byte_size"], len(png_bytes))
        self.assertEqual(png_meta["mime_type"], "image/png")

        wav_bytes, wav_meta = generate_wav(42, asset_id="aud_t", duration_ms=500, sample_rate=8000, nonce="A42")
        wav_info = _verify_wav_bytes(wav_bytes)
        self.assertEqual(wav_info["sample_rate"], 8000)
        self.assertEqual(wav_info["channels"], 1)
        self.assertEqual(wav_info["bits_per_sample"], 16)
        self.assertEqual(wav_meta["duration_ms"], 500)
        self.assertEqual(wav_meta["sha256"], hashlib.sha256(wav_bytes).hexdigest())

        svg_bytes, svg_meta = generate_svg(42, asset_id="vec_t", nonce="V42")
        root = ET.fromstring(svg_bytes.decode("utf-8"))
        self.assertTrue(root.tag.endswith("svg"))
        self.assertIn("V42", svg_bytes.decode("utf-8"))
        self.assertEqual(svg_meta["mime_type"], "image/svg+xml")

        bmp_bytes, bmp_meta = generate_bmp(42, asset_id="bmp_t", width=64, height=48)
        self.assertEqual(bmp_bytes[:2], b"BM")
        self.assertEqual(bmp_meta["byte_size"], len(bmp_bytes))

        txt_bytes, txt_meta = generate_text_document("Title", ["Line café ✅"], seed=42)
        self.assertIn("café", txt_bytes.decode("utf-8"))
        self.assertEqual(txt_meta["sha256"], hashlib.sha256(txt_bytes).hexdigest())

        csv_bytes, csv_meta = generate_csv_document(("a", "b"), ([1, "café"], [2, "plain"]))
        self.assertEqual(csv_meta["row_count"], 2)
        self.assertNotIn(b"\r\n", csv_bytes)

        jsonl_bytes, jsonl_meta = generate_jsonl_document([{"k": "v"}, {"u": "日本語"}])
        self.assertEqual(jsonl_meta["record_count"], 2)
        self.assertEqual(len(jsonl_bytes.decode("utf-8").splitlines()), 2)


class TestImporters(unittest.TestCase):
    def test_csv_utf8_sig_malformed_diagnostics_and_action_normalisation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            csv_path = base / "messages.csv"
            csv_content = (
                "sender,recipient,message,timestamp,app,action,url,role\n"
                "Alice,Bob,\"Hello café ✅\",2026-01-15T10:00:00Z,google_chrome,visit_url,https://example.org/test,device_a\n"
                "Bob,Alice,Extra col row,2026-01-15T10:05:00Z,messages,compose_draft,,device_a,SURPLUS\n"
                "Carol,Dave,\"Bad\"quote row,2026-01-15T10:10:00Z,messages,compose_draft,,device_b\n"
                "Eve,Frank,Missing cols\n"
            )
            csv_path.write_bytes(b"\xef\xbb\xbf" + csv_content.encode("utf-8"))
            out_dir = base / "out_csv"
            dataset = import_dataset(csv_path, out_dir, copy_files=True)

            self.assertEqual(dataset.detected_kind, "csv")
            self.assertEqual(dataset.content_origin, "user_supplied")
            self.assertGreaterEqual(len(dataset.imported_items), 3)
            self.assertTrue(all(item["content_origin"] == "user_supplied" for item in dataset.imported_items))
            self.assertTrue(all(item["is_synthetic"] is False for item in dataset.imported_items))
            self.assertGreaterEqual(len(dataset.warnings), 2)
            warning_codes = {w["code"] for w in dataset.warnings}
            self.assertIn("csv_extra_columns", warning_codes)
            self.assertIn("csv_parse_error", warning_codes)

            first = dataset.imported_items[0]
            self.assertEqual(first["normalised"]["sender"], "Alice")
            self.assertEqual(first["normalised"]["body"], "Hello café ✅")
            self.assertIn("message", first["raw_row"])
            self.assertGreaterEqual(len(dataset.suggested_actions), 2)
            self.assertEqual(dataset.suggested_actions[0]["action_id"], "visit_url")
            self.assertEqual(dataset.suggested_actions[0]["provenance"]["content_origin"], "user_supplied")

            self.assertEqual(dataset.files[0].sha256, sha256_file(csv_path))
            self.assertEqual(dataset.files[0].original_filename, "messages.csv")
            self.assertTrue(inspect_bundle(out_dir, verify_hashes=True)["ok"])

            manifest = json.loads((out_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], CORE_IMPORT_MANIFEST_SCHEMA)
            self.assertEqual(manifest["content_origin"], "user_supplied")
            self.assertFalse(manifest["is_synthetic"])

    def test_json_jsonl_text_and_media_imports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            json_file = base / "events.json"
            json_file.write_text(
                json.dumps(
                    {
                        "records": [
                            {"from": "Alice", "to": "Bob", "text": "JSON note", "created_at": "2026-01-15T11:00:00Z"}
                        ]
                    }
                ),
                encoding="utf-8",
            )
            ds_json = import_dataset(json_file, base / "out_json")
            self.assertEqual(ds_json.detected_kind, "json")
            self.assertEqual(ds_json.content_origin, "user_supplied")
            self.assertEqual(ds_json.imported_items[0]["normalised"]["body"], "JSON note")

            jsonl_file = base / "lines.jsonl"
            jsonl_file.write_text(
                '{"author":"Alice","body":"Line 1"}\n'
                '{not valid json}\n'
                '{"author":"Bob","body":"Line 3"}\n',
                encoding="utf-8",
            )
            ds_jsonl = import_dataset(jsonl_file, base / "out_jsonl")
            self.assertEqual(ds_jsonl.detected_kind, "jsonl")
            self.assertEqual(len(ds_jsonl.imported_items), 3)
            self.assertEqual(ds_jsonl.warnings[0]["code"], "jsonl_parse_error")

            txt_file = base / "notes.txt"
            txt_file.write_text("First paragraph café.\n\nSecond paragraph ✅.\n", encoding="utf-8")
            ds_txt = import_dataset(txt_file, base / "out_txt")
            self.assertEqual(ds_txt.detected_kind, "text")
            self.assertEqual(len(ds_txt.imported_items), 2)
            self.assertEqual(ds_txt.content_origin, "user_supplied")

            media_dir = base / "media_in"
            media_dir.mkdir()
            png_bytes, _ = generate_png(99, asset_id="u_png", width=64, height=48)
            png_path = media_dir / "sample.png"
            png_path.write_bytes(png_bytes)
            ds_media = import_dataset(media_dir, base / "out_media", kind="media", copy_files=True)
            self.assertEqual(len(ds_media.files), 1)
            self.assertEqual(ds_media.files[0].content_origin, "user_supplied")
            self.assertEqual(ds_media.files[0].sha256, hashlib.sha256(png_bytes).hexdigest())
            self.assertEqual(ds_media.files[0].mime_type, "image/png")
            self.assertTrue(inspect_bundle(base / "out_media", verify_hashes=True)["ok"])

    def test_rejects_binary_masquerading_oversized_and_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            allowed = base / "allowed"
            allowed.mkdir()
            outside = base / "secret.csv"
            outside.write_text("sender,body\nX,Outside\n", encoding="utf-8")

            with self.assertRaises(ValueError):
                import_dataset(allowed / ".." / "secret.csv", allowed_root=allowed)

            binary_csv = allowed / "fake.csv"
            binary_csv.write_bytes(b"col1,col2\n\x00\x01\x02\x03")
            with self.assertRaises(ValueError):
                import_dataset(binary_csv, allowed_root=allowed)

            big_txt = allowed / "big.txt"
            big_txt.write_text("hello world" * 10, encoding="utf-8")
            with self.assertRaises(ValueError):
                import_dataset(big_txt, allowed_root=allowed, max_text_bytes=20)

            bad_manifest_dir = base / "tampered_manifest"
            bad_manifest_dir.mkdir()
            (bad_manifest_dir / MANIFEST_FILENAME).write_text(
                json.dumps(
                    {
                        "schema_version": CORE_MANIFEST_SCHEMA,
                        "content_origin": "generated",
                        "items": [
                            {
                                "relative_path": "../secret.csv",
                                "sha256": "0" * 64,
                                "byte_size": 10,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            report = inspect_bundle(bad_manifest_dir, verify_hashes=True)
            self.assertFalse(report["ok"])
            self.assertEqual(report["failures"][0]["reason"], "unsafe_path")


class TestInspectAndCLI(unittest.TestCase):
    def test_cli_isolated_mode_and_module_mode_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle_iso = base / "bundle_iso"
            bundle_mod = base / "bundle_mod"
            import_src = base / "input.csv"
            import_out = base / "imported"
            import_src.write_text("sender,recipient,body\nAlice,Bob,CLI test\n", encoding="utf-8")

            proc_iso = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(CLI_PATH),
                    "generate",
                    "--seed",
                    "42",
                    "--out",
                    str(bundle_iso),
                    "--personas",
                    "3",
                    "--messages",
                    "6",
                    "--media",
                    "1",
                ],
                cwd=tempfile.gettempdir(),
                env=_clean_neutral_env(include_pythonpath=False),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_iso.returncode, 0, msg=proc_iso.stderr)
            iso_summary = json.loads(proc_iso.stdout)
            self.assertTrue(iso_summary["ok"])
            self.assertEqual(iso_summary["seed"], 42)
            self.assertEqual(iso_summary["content_origin"], "generated")

            proc_mod = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "puma_canvas.synthetic_core.cli",
                    "generate",
                    "--seed",
                    "42",
                    "--out",
                    str(bundle_mod),
                    "--personas",
                    "3",
                    "--messages",
                    "6",
                    "--media",
                    "1",
                ],
                cwd=tempfile.gettempdir(),
                env=_clean_neutral_env(include_pythonpath=True),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_mod.returncode, 0, msg=proc_mod.stderr)
            self.assertEqual(_snapshot_tree_hashes(bundle_iso), _snapshot_tree_hashes(bundle_mod))

            proc_imp = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(CLI_PATH),
                    "import",
                    "--input",
                    str(import_src),
                    "--out",
                    str(import_out),
                    "--copy-files",
                ],
                cwd=tempfile.gettempdir(),
                env=_clean_neutral_env(include_pythonpath=False),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_imp.returncode, 0, msg=proc_imp.stderr)
            self.assertEqual(json.loads(proc_imp.stdout)["content_origin"], "user_supplied")

            proc_ok = subprocess.run(
                [sys.executable, "-I", str(CLI_PATH), "inspect", str(bundle_iso), "--verify-hashes"],
                cwd=tempfile.gettempdir(),
                env=_clean_neutral_env(include_pythonpath=False),
                capture_output=True,
                text=True,
            )
            self.assertEqual(proc_ok.returncode, 0, msg=proc_ok.stderr)
            self.assertTrue(json.loads(proc_ok.stdout)["ok"])

            # Alter 1 byte in a generated file and confirm non-zero failure.
            victim = bundle_iso / "personas.json"
            raw = bytearray(victim.read_bytes())
            raw[0] = raw[0] ^ 0x01
            victim.write_bytes(bytes(raw))

            proc_bad = subprocess.run(
                [sys.executable, "-I", str(CLI_PATH), "inspect", str(bundle_iso), "--verify-hashes"],
                cwd=tempfile.gettempdir(),
                env=_clean_neutral_env(include_pythonpath=False),
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc_bad.returncode, 0)
            bad_report = json.loads(proc_bad.stdout)
            self.assertFalse(bad_report["ok"])
            self.assertEqual(bad_report["failures"][0]["reason"], "sha256_mismatch")


if __name__ == "__main__":
    unittest.main()
