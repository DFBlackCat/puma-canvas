"""Tests for W7 Synthetic Studio and W8 Controlled Disposable Provisioning."""

from __future__ import annotations

import hashlib
import json
import os
import re
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Ensure workbench resolves isolated temp storage if imported for bundle round-trip tests.
_BOOT_TMP = tempfile.TemporaryDirectory(prefix="puma_synth_test_db_")
os.environ.setdefault("PUMA_WORKBENCH_DATA", _BOOT_TMP.name)

from puma_canvas import synthetic_provisioner as prov  # noqa: E402
from puma_canvas import synthetic_studio as studio  # noqa: E402

DISALLOWED_TERM_RE = re.compile(r"\b(?:fsr|iso|accredit\w*)\b", re.IGNORECASE)
CDN_ATTR_RE = re.compile(r"""(?:src|href)\s*=\s*["']https?://""", re.IGNORECASE)


def _parse_png_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    if not data.startswith(studio.PNG_SIGNATURE):
        raise AssertionError("Missing PNG signature")
    pos = len(studio.PNG_SIGNATURE)
    chunks: list[tuple[bytes, bytes]] = []
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        chunks.append((ctype, payload))
    return chunks


class _FakeAdb:
    """In-memory mock ADB runner tracking directories, pushed files, hashes, and contacts."""

    def __init__(self, *, corrupt_suffix: str = "") -> None:
        self.commands: list[list[str]] = []
        self.dirs: set[str] = set()
        self.files: dict[str, bytes] = {}
        self.contacts: list[dict[str, str]] = []
        self.corrupt_suffix = corrupt_suffix
        self._next_contact_id = 1

    def __call__(self, args: list[str]) -> tuple[int, str, str]:
        self.commands.append(list(args))
        if len(args) >= 4 and args[0] == "-s" and args[2] == "push":
            local_p = Path(args[3])
            remote = args[4]
            self.files[remote] = local_p.read_bytes()
            return 0, f"1 file pushed: {remote}", ""
        if len(args) >= 4 and args[0] == "-s" and args[2] == "shell":
            cmd = args[3:]
            if cmd[:2] == ["mkdir", "-p"]:
                self.dirs.add(cmd[2])
                return 0, "", ""
            if cmd[:2] == ["test", "-d"]:
                return (0, "", "") if cmd[2] in self.dirs else (1, "", "missing dir")
            if cmd[0] == "sha256sum":
                target = cmd[1]
                if target not in self.files:
                    return 1, "", f"sha256sum: {target}: No such file"
                raw = self.files[target]
                digest = hashlib.sha256(raw).hexdigest()
                if self.corrupt_suffix and target.endswith(self.corrupt_suffix):
                    digest = ("0" if digest[0] != "0" else "1") + digest[1:]
                return 0, f"{digest}  {target}\n", ""
            if cmd[:2] == ["rm", "-f"]:
                self.files.pop(cmd[2], None)
                return 0, "", ""
            if cmd[0] == "rmdir":
                target = cmd[1]
                has_child_file = any(p.startswith(target + "/") for p in self.files)
                has_child_dir = any(d.startswith(target + "/") for d in self.dirs)
                if has_child_file or has_child_dir:
                    return 1, "", f"rmdir: {target}: Directory not empty"
                self.dirs.discard(target)
                return 0, "", ""
            if cmd[:2] == ["content", "insert"]:
                joined = " ".join(cmd)
                if "raw_contacts" in joined:
                    cid = self._next_contact_id
                    self._next_contact_id += 1
                    self.contacts.append({"id": str(cid), "raw": joined})
                    return 0, f"Row: 0 content://com.android.contacts/raw_contacts/{cid}\n", ""
                return 0, "Row: 0 content://com.android.contacts/data/1\n", ""
            if cmd[:2] == ["content", "query"]:
                lines = [f"Row: {i} _id={c['id']}, account_name=PUMA_SYNTHETIC_S42" for i, c in enumerate(self.contacts)]
                return 0, "\n".join(lines) + ("\n" if lines else ""), ""
            if cmd[:2] == ["content", "delete"]:
                self.contacts.clear()
                return 0, "", ""
        return 1, "", f"Unsupported mock adb command: {args!r}"


class SyntheticStudioTests(unittest.TestCase):
    def test_default_config_and_strict_validation(self) -> None:
        cfg = studio.default_studio_config(seed=42)
        cleaned = studio.validate_studio_config(cfg)
        self.assertTrue(cleaned["synthetic"])
        self.assertEqual(cleaned["seed"], 42)
        self.assertEqual(len(cleaned["participants"]), 4)
        self.assertEqual(cleaned["validation_warnings"], [])
        self.assertIn("http://10.0.2.2:18990/web/synth_s42_case_brief.html", cleaned["case_brief_url"])

        # Reject real-looking UK phone number.
        bad_phone = studio.default_studio_config(seed=42)
        bad_phone["participants"][0]["phone_number"] = "07712 345678"
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_phone, strict_safety=True)
        warn_res = studio.validate_studio_config(bad_phone, strict_safety=False)
        self.assertTrue(warn_res["synthetic"])
        self.assertTrue(any("drama range" in w for w in warn_res["validation_warnings"]))

        # Reject non-.example email and non-ZZ99 postcode.
        bad_email = studio.default_studio_config(seed=42)
        bad_email["participants"][0]["email"] = "alice@gmail.com"
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_email)

        bad_pc = studio.default_studio_config(seed=42)
        bad_pc["participants"][0]["address"]["postcode"] = "SW1A 1AA"
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_pc)

        # Reject disabling synthetic attribution and secret keys.
        bad_syn = studio.default_studio_config(seed=42)
        bad_syn["synthetic"] = False
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_syn)

        bad_secret = studio.default_studio_config(seed=42)
        bad_secret["participants"][0]["password"] = "abc"
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_secret)

        bad_secret_ref = studio.default_studio_config(seed=42)
        bad_secret_ref["participants"][0]["secret_ref"] = None
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_secret_ref)

        # Reject unsupported apps, relation types, and self-loops.
        bad_app = studio.default_studio_config(seed=42)
        bad_app["applications"] = ["unknown_app"]
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_app)

        bad_rel = studio.default_studio_config(seed=42)
        bad_rel["relationships"][0]["relation_type"] = "stranger"
        with self.assertRaises(ValueError):
            studio.validate_studio_config(bad_rel)

        self_loop = studio.default_studio_config(seed=42)
        self_loop["relationships"][0]["target_id"] = self_loop["relationships"][0]["source_id"]
        with self.assertRaises(ValueError):
            studio.validate_studio_config(self_loop)

    def test_determinism_media_documents_and_attribution_layers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = studio.default_studio_config(seed=77)
            cfg["conversation_theme"] = "north locker inventory"
            cfg["message_count"] = 6
            cfg["media_count"] = 2
            cfg["document_count"] = 3
            cfg["video_count"] = 1
            cfg["applications"] = ["settings", "google_chrome", "open_camera"]

            out_a = Path(tmp) / "run_a"
            out_b = Path(tmp) / "run_b"
            res_a = studio.generate_studio_bundle(cfg, out_a)
            res_b = studio.generate_studio_bundle(cfg, out_b)

            self.assertEqual(res_a["manifest_sha256"], res_b["manifest_sha256"])
            self.assertEqual(res_a["content_digest_sha256"], res_b["content_digest_sha256"])

            # Verify PNG signature and OPENLY_SYNTHETIC tEXt chunk.
            png_bytes = (out_a / "media" / "synth_s77_img_01.png").read_bytes()
            chunks = _parse_png_chunks(png_bytes)
            self.assertEqual(chunks[0][0], b"IHDR")
            self.assertEqual(chunks[-1][0], b"IEND")
            text_chunks = [p.decode("latin-1") for t, p in chunks if t == b"tEXt"]
            self.assertTrue(any("OPENLY_SYNTHETIC" in entry for entry in text_chunks))

            # Verify deterministic AVI synthetic video header and OPENLY_SYNTHETIC ICMT tag.
            avi_a = (out_a / "videos" / "synth_s77_vid_01.avi").read_bytes()
            avi_b = (out_b / "videos" / "synth_s77_vid_01.avi").read_bytes()
            self.assertEqual(avi_a, avi_b)
            self.assertTrue(avi_a.startswith(b"RIFF"))
            self.assertEqual(avi_a[8:12], b"AVI ")
            self.assertIn(b"OPENLY_SYNTHETIC", avi_a)

            # Verify offline HTML pages have zero external CDN links.
            brief_html = (out_a / "web" / "synth_s77_case_brief.html").read_text(encoding="utf-8")
            preview_html = (out_a / "preview.html").read_text(encoding="utf-8")
            self.assertIn("http://10.0.2.2:18990/web/synth_s77_case_brief.html", brief_html)
            self.assertIsNone(CDN_ATTR_RE.search(brief_html))
            self.assertIsNone(CDN_ATTR_RE.search(preview_html))

            # Verify explicit dual-attribution layers and provenance stage.
            manifest = res_a["manifest"]
            self.assertTrue(manifest["is_synthetic"])
            self.assertTrue(manifest["synthetic"])
            self.assertEqual(manifest["provenance_stage"], "generated")
            for layer in ("synthetic_content", "automated_behaviour", "manual_activity", "provisioned_fixture"):
                self.assertIn(layer, manifest["attribution_layers"])

            # Verify pinned PUMA 7.1.0 actions.
            nodes = res_a["canvas_scenario"]["nodes"]
            pairs = [(n["app_id"], n["action_id"], n["inputs"]) for n in nodes]
            self.assertEqual(pairs[0], ("settings", "set_brightness", {"percentage": 55}))
            self.assertEqual(pairs[1], ("settings", "get_brightness", {}))
            self.assertEqual(
                pairs[2],
                ("google_chrome", "visit_url", {"url_string": "http://10.0.2.2:18990/web/synth_s77_case_brief.html", "tab_index": 1}),
            )
            self.assertEqual(pairs[3], ("open_camera", "take_picture", {"front_camera": False, "zoom_amount": 0.0}))

            # Distinct seed gives distinct digest.
            cfg_other = studio.default_studio_config(seed=99)
            res_other = studio.generate_studio_bundle(cfg_other, Path(tmp) / "run_other")
            self.assertNotEqual(res_a["manifest_sha256"], res_other["manifest_sha256"])

    def test_import_synthetic_bundle_round_trip(self) -> None:
        import scenario_engine
        import workbench as wb

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "wb_data"
            data_dir.mkdir(parents=True, exist_ok=True)
            out = Path(tmp) / "bundle"
            res = studio.generate_studio_bundle(studio.default_studio_config(seed=42), out)
            import_payload = json.loads((out / studio.IMPORT_BUNDLE_FILENAME).read_text(encoding="utf-8"))

            with mock.patch.object(wb, "DATA", data_dir):
                wb.setup()
                imported = scenario_engine.import_synthetic_bundle(import_payload)

            saved = imported["scenario"]
            self.assertTrue(saved["synthetic_provenance"]["is_synthetic"])
            self.assertEqual(saved["synthetic_provenance"]["provenance_stage"], "generated")
            self.assertEqual(imported["manifest_sha256"], import_payload["manifest_sha256"])
            self.assertEqual(len(saved["nodes"]), 3)
            xs = [n["x"] for n in saved["nodes"]]
            ys = [n["y"] for n in saved["nodes"]]
            self.assertEqual(ys, [140, 140, 140])
            self.assertTrue(all(xs[i + 1] - xs[i] >= 320 for i in range(len(xs) - 1)), f"Node spacing too narrow: {xs}")
            self.assertEqual(saved["nodes"][0]["inputs"], {"percentage": 55})
            self.assertEqual(saved["nodes"][2]["inputs"]["tab_index"], 1)

    def test_no_disallowed_terms_in_owned_files(self) -> None:
        for rel in (
            "puma_canvas/synthetic_studio.py",
            "puma_canvas/synthetic_provisioner.py",
            "ui/modules/synthetic-drawer.js",
        ):
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            match = DISALLOWED_TERM_RE.search(text)
            self.assertIsNone(match, f"Disallowed term {match.group(0) if match else ''} found in {rel}")


class SyntheticProvisionerTests(unittest.TestCase):
    def test_refuses_non_disposable_and_protected_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "bundle"
            studio.generate_studio_bundle(studio.default_studio_config(seed=42), bdir)

            bad_targets = [
                None,
                {"serial": "R58M12345AB", "disposable": True, "environment_kind": "virtual"},
                {"serial": "127.0.0.1:5555", "disposable": True, "environment_kind": "virtual"},
                {"serial": "emulator-5556", "disposable": False, "environment_kind": "virtual"},
                {"serial": "emulator-5556", "disposable": True, "protected": True, "environment_kind": "virtual"},
                {"serial": "emulator-5556", "disposable": True, "is_physical": True, "environment_kind": "virtual"},
                {"serial": "emulator-5556", "disposable": True, "environment_kind": "physical"},
                {"serial": "emulator-5556", "disposable": True, "avd_name": "Medium_Phone_API_35", "environment_kind": "virtual"},
            ]
            for target in bad_targets:
                with self.assertRaises(prov.ProvisioningSafetyError, msg=f"Should refuse {target!r}"):
                    prov.plan_provisioning(bdir, target)

            good = {"serial": "emulator-5556", "disposable": True, "avd_name": "PUMA_Farm_Disposable_01", "environment_kind": "virtual"}
            with self.assertRaises(prov.ProvisioningSafetyError):
                prov.plan_provisioning(bdir, good, allow_disposable_only=False)

    def test_refuses_path_traversal_and_outside_puma_synthetic(self) -> None:
        bad_paths = [
            "/sdcard/DCIM/Camera/real.jpg",
            "/sdcard/Documents/PUMA_SYNTHETIC/../../DCIM/real.jpg",
            "/sdcard/Pictures/PUMA_SYNTHETIC/../other.png",
            "/sdcard/Documents/PUMA_SYNTHETIC/bad;rm -rf /.txt",
            "relative/path.txt",
            "/sdcard/Documents/PUMA_SYNTHETIC/sub\\win.txt",
        ]
        for bad in bad_paths:
            with self.assertRaises(prov.ProvisioningSafetyError, msg=f"Should reject {bad!r}"):
                prov._validate_safe_remote_path(bad)

        self.assertEqual(
            prov._validate_safe_remote_path("/sdcard/Pictures/PUMA_SYNTHETIC/synth_s42_img_01.png"),
            "/sdcard/Pictures/PUMA_SYNTHETIC/synth_s42_img_01.png",
        )
        self.assertEqual(
            prov._validate_safe_remote_path("/sdcard/Documents/PUMA_SYNTHETIC", allow_root=True),
            "/sdcard/Documents/PUMA_SYNTHETIC",
        )

    def test_dry_run_plan_is_read_only_and_touches_no_adb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "bundle"
            cfg = studio.default_studio_config(seed=42)
            cfg["video_count"] = 0
            studio.generate_studio_bundle(cfg, bdir)
            before = sorted(str(p.relative_to(bdir)) for p in bdir.rglob("*") if p.is_file())

            target = {"serial": "emulator-5556", "disposable": True, "avd_name": "Farm_Temp_01", "environment_kind": "virtual"}
            plan = prov.plan_provisioning(bdir, target, include_videos=True, include_vcf=True)
            after = sorted(str(p.relative_to(bdir)) for p in bdir.rglob("*") if p.is_file())

            self.assertEqual(before, after)
            self.assertTrue(plan["dry_run"])
            self.assertFalse(plan["provisioning_is_forensic_extraction"])
            self.assertTrue(any(r["resource_type"] == "video" for r in plan["resources"]))
            self.assertTrue(any(r["resource_type"] == "contacts_vcf" for r in plan["resources"]))
            self.assertEqual(plan["summary_counts"]["skipped"], len(plan["resources"]))

    def test_mock_adb_provision_verify_mismatch_and_clean_removal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = Path(tmp) / "bundle"
            studio.generate_studio_bundle(studio.default_studio_config(seed=42), bdir)
            target = {"serial": "emulator-5556", "disposable": True, "avd_name": "Farm_Temp_01", "environment_kind": "virtual"}

            fake_adb = _FakeAdb()
            manifest_path = bdir / prov.PROVISIONING_MANIFEST_FILENAME
            manifest = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=fake_adb,
                include_videos=True,
                include_vcf=True,
                include_content_provider_contacts=True,
                manifest_out_path=manifest_path,
            )

            self.assertTrue(manifest_path.is_file())
            self.assertEqual(manifest["summary_counts"]["failed"], 0)
            self.assertEqual(manifest["summary_counts"]["mismatch"], 0)
            self.assertEqual(manifest["summary_counts"]["verified"], len(manifest["resources"]))
            self.assertEqual(manifest["attribution_category"], "provisioned_fixture")
            self.assertFalse(manifest["provisioning_is_forensic_extraction"])

            # Verify pushed VCF contains fictional markers only.
            vcf_remote = "/sdcard/Documents/PUMA_SYNTHETIC/contacts/contacts_s42.vcf"
            vcf_text = fake_adb.files[vcf_remote].decode("utf-8")
            self.assertIn("OPENLY_SYNTHETIC fixture seed=42", vcf_text)
            self.assertIn("07700 900", vcf_text)
            self.assertIn(".example", vcf_text)
            self.assertTrue(fake_adb.contacts)

            # Corrupt read-back on PNG and confirm mismatch detection.
            corrupt_adb = _FakeAdb(corrupt_suffix="synth_s42_img_01.png")
            corrupt_adb.files = dict(fake_adb.files)
            corrupt_adb.dirs = set(fake_adb.dirs)
            rechecked = prov.verify_provisioned_resources(manifest, adb_runner=corrupt_adb)
            self.assertEqual(rechecked["summary_counts"]["mismatch"], 1)
            bad_entry = next(r for r in rechecked["resources"] if r["destination"].endswith("synth_s42_img_01.png"))
            self.assertEqual(bad_entry["result"], "mismatch")

            # Tampered manifest refusal must stop BEFORE any rm command runs.
            tampered = json.loads(json.dumps(manifest))
            tampered["resources"].append(
                {
                    "resource_id": "evil",
                    "seed": 42,
                    "resource_type": "photo",
                    "local_source": "",
                    "original_sha256": "0" * 64,
                    "target_environment": "emulator-5556",
                    "destination": "/sdcard/DCIM/real_user_photo.jpg",
                    "method": "adb_push",
                    "provisioned_at": "",
                    "verification_method": "adb_sha256sum_readback",
                    "readback_sha256": "",
                    "result": "verified",
                    "removal_status": "present",
                    "error": "",
                }
            )
            guard_adb = _FakeAdb()
            with self.assertRaises(prov.ProvisioningSafetyError):
                prov.remove_provisioned_resources(tampered, adb_runner=guard_adb)
            self.assertEqual(guard_adb.commands, [])

            # Clean removal removes every synthetic file, contact, and directory.
            removed = prov.remove_provisioned_resources(manifest, adb_runner=fake_adb, manifest_out_path=manifest_path)
            self.assertEqual(removed["summary_counts"]["removed"], len(removed["resources"]))
            self.assertEqual(removed["summary_counts"]["removal_failed"], 0)
            self.assertEqual(fake_adb.files, {})
            self.assertEqual(fake_adb.dirs, set())
            self.assertEqual(fake_adb.contacts, [])


class SyntheticRouteDispatcherTests(unittest.TestCase):
    def test_route_lifecycle_and_safety_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "studio_root"
            fake_adb = _FakeAdb()

            st, defaults, ctype = studio.handle_synthetic_studio_route("GET", "/api/synthetic-studio/defaults", output_root=root)
            self.assertEqual((st, ctype), (200, "application/json"))
            cfg = defaults["config"]

            st, val_ok, _ = studio.handle_synthetic_studio_route(
                "POST", "/api/synthetic-studio/validate", {"config": cfg}, output_root=root
            )
            self.assertEqual(st, 200)
            self.assertTrue(val_ok["valid"])

            bad_cfg = json.loads(json.dumps(cfg))
            bad_cfg["participants"][0]["email"] = "real@company.co.uk"
            st, _, _ = studio.handle_synthetic_studio_route(
                "POST", "/api/synthetic-studio/validate", {"config": bad_cfg}, output_root=root
            )
            self.assertEqual(st, 400)

            st, gen, _ = studio.handle_synthetic_studio_route(
                "POST", "/api/synthetic-studio/generate", {"config": cfg}, output_root=root
            )
            self.assertEqual(st, 201)
            bid = gen["bundle_id"]

            st, listing, _ = studio.handle_synthetic_studio_route("GET", "/api/synthetic-studio/bundles", output_root=root)
            self.assertEqual(st, 200)
            self.assertEqual(listing["bundles"][0]["bundle_id"], bid)

            st, brief_bytes, btype = studio.handle_synthetic_studio_route(
                "GET", f"/api/synthetic-studio/preview/{bid}/case_brief.html", output_root=root
            )
            self.assertEqual((st, btype), (200, "text/html; charset=utf-8"))
            self.assertIn(b"SYNTHETIC TEST FIXTURE", brief_bytes)

            st, _, _ = studio.handle_synthetic_studio_route(
                "GET", "/api/synthetic-studio/preview/../../etc/passwd/preview.html", output_root=root
            )
            self.assertEqual(st, 404)

            target = {"serial": "emulator-5556", "disposable": True, "avd_name": "Farm_Temp_01", "environment_kind": "virtual"}
            st, prev_plan, _ = studio.handle_synthetic_studio_route(
                "POST",
                "/api/synthetic-studio/provision-preview",
                {"bundle_id": bid, "target": target},
                output_root=root,
            )
            self.assertEqual(st, 200)
            self.assertTrue(prev_plan["dry_run"])

            # Without confirm_disposable=true, provisioning is refused (403).
            st, _, _ = studio.handle_synthetic_studio_route(
                "POST",
                "/api/synthetic-studio/provision",
                {"bundle_id": bid, "target": target},
                output_root=root,
                adb_runner=fake_adb,
            )
            self.assertEqual(st, 403)

            st, prov_res, _ = studio.handle_synthetic_studio_route(
                "POST",
                "/api/synthetic-studio/provision",
                {"bundle_id": bid, "target": target, "confirm_disposable": True},
                output_root=root,
                adb_runner=fake_adb,
            )
            self.assertEqual(st, 200)
            self.assertEqual(prov_res["manifest"]["summary_counts"]["verified"], len(prov_res["manifest"]["resources"]))

            st, rm_res, _ = studio.handle_synthetic_studio_route(
                "POST",
                "/api/synthetic-studio/remove",
                {"bundle_id": bid, "confirm_disposable": True},
                output_root=root,
                adb_runner=fake_adb,
            )
            self.assertEqual(st, 200)
            self.assertEqual(rm_res["manifest"]["summary_counts"]["removed"], len(rm_res["manifest"]["resources"]))

            captured = {}

            def _stub_import(bundle: dict) -> dict:
                captured["seed"] = bundle["manifest"]["seed"]
                return {"scenario": {"id": "scn-test", "name": "Imported"}}

            st, imp_res, _ = studio.handle_synthetic_studio_route(
                "POST",
                "/api/synthetic-studio/import",
                {"bundle_id": bid},
                output_root=root,
                import_fn=_stub_import,
            )
            self.assertEqual(st, 201)
            self.assertEqual(captured["seed"], 42)
            self.assertEqual(imp_res["scenario"]["id"], "scn-test")

            st, _, _ = studio.handle_synthetic_studio_route("GET", "/api/synthetic-studio/nope", output_root=root)
            self.assertEqual(st, 404)


if __name__ == "__main__":
    unittest.main()
