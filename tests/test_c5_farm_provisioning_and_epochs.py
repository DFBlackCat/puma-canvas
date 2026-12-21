"""Cycle 5 unit tests for Pod C5-06: device origin, provisioning, AVD guards, and epochs.

All ADB and emulator subprocess calls are fully mocked; no AVD is booted and no
connected device is touched.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_BOOT_TMP = tempfile.TemporaryDirectory(prefix="puma_c5_farm_test_")
os.environ.setdefault("PUMA_WORKBENCH_DATA", _BOOT_TMP.name)

import farm_domain  # noqa: E402
from puma_canvas import avd_manager as am  # noqa: E402
from puma_canvas import compatibility as compat  # noqa: E402
from puma_canvas import farm_routes  # noqa: E402
from puma_canvas import farm_service as fs  # noqa: E402
from puma_canvas import synthetic_provisioner as prov  # noqa: E402
from puma_canvas import synthetic_studio as studio  # noqa: E402
from puma_canvas.compatibility.adapters import (  # noqa: E402
    ENVIRONMENT_PREPARATION_NOTES,
    _make_prefer_no_thanks_handler_cls,
)
from puma_canvas.compatibility.matrix import get_preparation_compatibility_entries  # noqa: E402
import workbench as wb  # noqa: E402


class _FakeHandler:
    def __init__(self, *, preview: bool = False) -> None:
        self.server = mock.Mock(preview=preview)
        self.status: int | None = None
        self.payload: dict | None = None

    def _json(self, payload: dict, status: int = 200) -> None:
        self.payload = payload
        self.status = status


class _Android15MockAdb:
    """Mock ADB runner modelling Android 15 empty-stdout contacts and MediaStore rows."""

    def __init__(
        self,
        *,
        empty_contact_stdout: bool = True,
        drop_raw_contact_insert: bool = False,
        fail_content_call_scan: bool = False,
        media_is_pending: str = "0",
        media_owner: str = "com.android.shell",
        leave_orphan_on_delete: bool = False,
        canonicalise_mediastore: bool = False,
        tombstone_without_syncadapter: bool = False,
        reject_syncadapter_delete: bool = False,
    ) -> None:
        self.commands: list[list[str]] = []
        self.dirs: set[str] = set()
        self.files: dict[str, bytes] = {}
        self.mediastore: dict[str, dict[str, str]] = {}
        self.raw_contacts: list[dict[str, str]] = []
        self.contact_data: list[dict[str, str]] = []
        self._next_raw_id = 1
        self._next_media_id = 100
        self.empty_contact_stdout = empty_contact_stdout
        self.drop_raw_contact_insert = drop_raw_contact_insert
        self.fail_content_call_scan = fail_content_call_scan
        self.media_is_pending = media_is_pending
        self.media_owner = media_owner
        self.leave_orphan_on_delete = leave_orphan_on_delete
        self.canonicalise_mediastore = canonicalise_mediastore
        self.tombstone_without_syncadapter = tombstone_without_syncadapter
        self.reject_syncadapter_delete = reject_syncadapter_delete

    def _mediastore_key(self, path: str) -> str:
        if self.canonicalise_mediastore and path.startswith("/sdcard/"):
            return "/storage/emulated/0/" + path[len("/sdcard/") :]
        return path

    def __call__(self, args: list[str]) -> tuple[int, str, str]:
        self.commands.append(list(args))
        if len(args) >= 5 and args[0] == "-s" and args[2] == "push":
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
                digest = hashlib.sha256(self.files[target]).hexdigest()
                return 0, f"{digest}  {target}\n", ""
            if cmd[:2] == ["rm", "-f"]:
                self.files.pop(cmd[2], None)
                return 0, "", ""
            if cmd[0] == "rmdir":
                target = cmd[1]
                if any(p.startswith(target + "/") for p in self.files) or any(d.startswith(target + "/") for d in self.dirs):
                    return 1, "", f"rmdir: {target}: Directory not empty"
                self.dirs.discard(target)
                return 0, "", ""
            if cmd[:2] == ["content", "call"] and "--method" in cmd and "scan_file" in cmd:
                if self.fail_content_call_scan:
                    return 1, "", "Unsupported operation: scan_file"
                arg_idx = cmd.index("--arg") + 1
                path = cmd[arg_idx]
                ms_key = self._mediastore_key(path)
                if path in self.files:
                    if ms_key not in self.mediastore:
                        self.mediastore[ms_key] = {
                            "row_id": str(self._next_media_id),
                            "is_pending": self.media_is_pending,
                            "owner_package_name": self.media_owner,
                        }
                        self._next_media_id += 1
                elif not self.leave_orphan_on_delete:
                    self.mediastore.pop(ms_key, None)
                return 0, "Result: Bundle[{...}]\n", ""
            if cmd[:2] == ["am", "broadcast"] and "android.intent.action.MEDIA_SCANNER_SCAN_FILE" in cmd:
                d_idx = cmd.index("-d") + 1
                path = cmd[d_idx].removeprefix("file://")
                ms_key = self._mediastore_key(path)
                if path in self.files and ms_key not in self.mediastore:
                    self.mediastore[ms_key] = {
                        "row_id": str(self._next_media_id),
                        "is_pending": self.media_is_pending,
                        "owner_package_name": self.media_owner,
                    }
                    self._next_media_id += 1
                return 0, "Broadcast completed: result=0\n", ""
            if cmd[:2] == ["content", "insert"]:
                joined = " ".join(cmd)
                if "content://com.android.contacts/raw_contacts" in joined:
                    if self.drop_raw_contact_insert:
                        return 0, "", ""
                    rid = str(self._next_raw_id)
                    self._next_raw_id += 1
                    self.raw_contacts.append({"_id": rid, "account_name": "PUMA_SYNTHETIC_S42", "deleted": "0"})
                    if self.empty_contact_stdout:
                        return 0, "", ""
                    return 0, f"Row: 0 content://com.android.contacts/raw_contacts/{rid}\n", ""
                if "content://com.android.contacts/data" in joined:
                    m_rid = re.search(r"raw_contact_id:i:(\d+)", joined)
                    m_mime = re.search(r"mimetype:s:'?([^'\s]+)'?", joined)
                    m_d1 = re.search(r"data1:s:(\S+.*)", joined)
                    self.contact_data.append({
                        "raw_contact_id": m_rid.group(1) if m_rid else "",
                        "mimetype": m_mime.group(1) if m_mime else "",
                        "data1": m_d1.group(1) if m_d1 else "",
                    })
                    return 0, "", ""
            if cmd[:2] == ["content", "query"]:
                uri = cmd[cmd.index("--uri") + 1]
                if uri == "content://com.android.contacts/raw_contacts":
                    where = cmd[cmd.index("--where") + 1] if "--where" in cmd else ""
                    where_text = shlex.split(where)[0] if where else ""
                    filter_deleted_zero = "deleted=0" in where_text
                    rows = [
                        c for c in self.raw_contacts
                        if not filter_deleted_zero or c.get("deleted", "0") == "0"
                    ]
                    lines = [
                        f"Row: {i} _id={c['_id']}, account_name={c['account_name']}, deleted={c.get('deleted', '0')}"
                        for i, c in enumerate(rows)
                    ]
                    return 0, "\n".join(lines) + ("\n" if lines else ""), ""
                if uri == "content://media/external/file":
                    where = cmd[cmd.index("--where") + 1] if "--where" in cmd else ""
                    m_path = re.search(r"_data='([^']+)'", shlex.split(where)[0] if where else "")
                    target = m_path.group(1) if m_path else ""
                    if target in self.mediastore:
                        row = self.mediastore[target]
                        return (
                            0,
                            f"Row: 0 _id={row['row_id']}, _data={target}, is_pending={row['is_pending']}, owner_package_name={row['owner_package_name']}\n",
                            "",
                        )
                    return 0, "No result found.\n", ""
            if cmd[:2] == ["content", "delete"]:
                uri = cmd[cmd.index("--uri") + 1]
                if uri.startswith("content://com.android.contacts/raw_contacts"):
                    is_syncadapter = "caller_is_syncadapter=true" in uri
                    if is_syncadapter and self.reject_syncadapter_delete:
                        return 1, "", "Unsupported query param caller_is_syncadapter"
                    if is_syncadapter or not self.tombstone_without_syncadapter:
                        self.raw_contacts.clear()
                        self.contact_data.clear()
                    else:
                        for c in self.raw_contacts:
                            c["deleted"] = "1"
                    return 0, "", ""
                if uri == "content://media/external/file":
                    if not self.leave_orphan_on_delete:
                        where = cmd[cmd.index("--where") + 1] if "--where" in cmd else ""
                        m_path = re.search(r"_data='([^']+)'", shlex.split(where)[0] if where else "")
                        if m_path:
                            self.mediastore.pop(m_path.group(1), None)
                    return 0, "", ""
        return 1, "", f"Unsupported mock adb command: {args!r}"


class DeviceOriginClassificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def test_classify_device_origin_never_stamps_emulator_physical(self) -> None:
        self.assertEqual(farm_domain.classify_device_origin("emulator-5554"), "virtual")
        self.assertEqual(farm_domain.classify_device_origin("emulator-5556"), "virtual")
        self.assertEqual(farm_domain.classify_device_origin("127.0.0.1:5555", transport="Emulator"), "virtual")
        self.assertEqual(
            farm_domain.classify_device_origin("serial-x", props={"ro.kernel.qemu": "1"}),
            "virtual",
        )
        self.assertEqual(
            farm_domain.classify_device_origin("serial-y", props={"model": "sdk_gphone64_x86_64"}),
            "virtual",
        )
        self.assertEqual(
            farm_domain.classify_device_origin("emulator-5554", props={"device_origin": "physical"}),
            "virtual",
        )
        self.assertEqual(
            farm_domain.classify_device_origin("emulator-5554", is_synthetic=True),
            "synthetic",
        )
        self.assertEqual(
            farm_domain.classify_device_origin("R58M12345AB", transport="USB", props={"model": "SM-G991B"}),
            "physical",
        )

    def test_reconciliation_links_and_creates_emulator_as_virtual(self) -> None:
        with wb.transaction() as db:
            # Create a manual target device without synthetic flag.
            ts = wb.now()
            db.execute(
                "INSERT INTO devices VALUES (?, ?, ?, ?, ?)",
                (
                    "pf-manual-emu",
                    "",
                    "Lab Emulator",
                    ts,
                    json.dumps({"state": "unknown", "transport": "Manual registration", "is_synthetic": False, "device_origin": "unknown"}),
                ),
            )
            farm_domain.record_identity_ambiguity(
                db,
                "emulator-5554",
                "Emulator",
                "sdk_gphone64_x86_64",
                {"model": "sdk_gphone64_x86_64", "android": "15", "ro.kernel.qemu": "1"},
                ["pf-manual-emu"],
                ts,
            )
            rec_link_id = db.execute(
                "SELECT id FROM device_reconciliations WHERE candidate_serial = 'emulator-5554'"
            ).fetchone()["id"]

        farm_domain.resolve_reconciliation(rec_link_id, {"action": "link_existing", "device_id": "pf-manual-emu"})
        with wb.transaction() as db:
            det_linked = json.loads(db.execute("SELECT details FROM devices WHERE id = 'pf-manual-emu'").fetchone()["details"])
        self.assertEqual(det_linked["device_origin"], "virtual")
        self.assertEqual(det_linked["form_factor"], "virtual")
        self.assertNotEqual(det_linked["device_origin"], "physical")

        with wb.transaction() as db:
            ts2 = wb.now()
            farm_domain.record_identity_ambiguity(
                db,
                "emulator-5556",
                "USB",  # Even if transport were misreported, emulator-* MUST still be virtual.
                "Android SDK built for x86_64",
                {"model": "Android SDK built for x86_64", "android": "15"},
                [],
                ts2,
            )
            rec_new_id = db.execute(
                "SELECT id FROM device_reconciliations WHERE candidate_serial = 'emulator-5556'"
            ).fetchone()["id"]

        created = farm_domain.resolve_reconciliation(rec_new_id, {"action": "create_new", "alias": "New Emu"})
        with wb.transaction() as db:
            det_new = json.loads(db.execute("SELECT details FROM devices WHERE id = ?", (created["device_id"],)).fetchone()["details"])
        self.assertEqual(det_new["device_origin"], "virtual")
        self.assertEqual(det_new["form_factor"], "virtual")

    def test_farm_service_blocks_emulator_as_physical(self) -> None:
        dev = fs.register_device({
            "friendly_name": "Mislabelled Emu",
            "serial": "emulator-5554",
            "environment_kind": "physical",
            "device_origin": "physical",
            "availability": "ready",
        })
        self.assertEqual(dev["environment_kind"], "virtual")
        with self.assertRaises(ValueError):
            fs.update_device(dev["id"], {"environment_kind": "physical"})

        with mock.patch.object(shutil_mod := __import__("shutil"), "which", return_value="adb"):
            with mock.patch.object(
                wb,
                "discover_devices",
                return_value=[{
                    "id": dev["id"],
                    "serial": "emulator-5554",
                    "state": "device",
                    "transport": "Emulator",
                    "device_origin": "physical",
                    "model": "sdk_gphone64_x86_64",
                }],
            ):
                with mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 100, "charging": True}):
                    with mock.patch.object(fs, "_probe_storage_free_mb", return_value=4096):
                        with mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"):
                            with mock.patch.object(fs, "_probe_build_fingerprint", return_value="google/sdk_gphone64_x86_64:15"):
                                fs.refresh_inventory(probe_adb=True, create_snapshots=False)
        refreshed = fs.get_device(dev["id"])
        self.assertEqual(refreshed["environment_kind"], "virtual")
        self.assertEqual(refreshed["details"]["device_origin"], "virtual")


class ProvisionerCycle5Tests(unittest.TestCase):
    def _make_bundle(self, root: Path, *, content_origin: str = "") -> Path:
        bdir = root / "bundle"
        cfg = studio.default_studio_config(seed=42)
        studio.generate_studio_bundle(cfg, bdir)
        if content_origin:
            mp = bdir / "synthetic_ground_truth_manifest.json"
            data = json.loads(mp.read_text(encoding="utf-8"))
            data["content_origin"] = content_origin
            mp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return bdir

    def test_android15_empty_stdout_contacts_assigns_distinct_ids_and_fails_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = self._make_bundle(Path(tmp))
            target = {"serial": "emulator-5562", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}
            fake_adb = _Android15MockAdb(empty_contact_stdout=True)
            manifest = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=fake_adb,
                include_videos=True,
                include_vcf=False,
                include_content_provider_contacts=True,
                api_level=35,
            )
            contact_items = [r for r in manifest["resources"] if r["method"] == "adb_content_insert"]
            self.assertGreaterEqual(len(contact_items), 2)
            ids = [r["raw_contact_id"] for r in contact_items]
            self.assertEqual(len(ids), len(set(ids)), f"Contact IDs collided: {ids}")
            self.assertTrue(all(r["raw_contact_id_source"] == "pre_post_diff" for r in contact_items))
            self.assertTrue(all(r["result"] == "verified" for r in contact_items))
            name_rows = [d for d in fake_adb.contact_data if "vnd.android.cursor.item/name" in d["mimetype"]]
            self.assertEqual(len({d["raw_contact_id"] for d in name_rows}), len(contact_items))

            # If raw_contacts insert produces no new _id, fail explicitly and write ZERO data rows.
            broken_adb = _Android15MockAdb(empty_contact_stdout=True, drop_raw_contact_insert=True)
            broken_manifest = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=broken_adb,
                include_videos=False,
                include_vcf=False,
                include_content_provider_contacts=True,
                api_level=35,
            )
            broken_contacts = [r for r in broken_manifest["resources"] if r["method"] == "adb_content_insert"]
            self.assertTrue(all(r["result"] == "failed" for r in broken_contacts))
            self.assertTrue(all("refusing to guess _id=1" in r["error"] for r in broken_contacts))
            self.assertEqual(broken_adb.contact_data, [])

    def test_mediastore_scan_file_fallback_and_orphan_removal_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = self._make_bundle(Path(tmp), content_origin="user_supplied")
            target = {"serial": "emulator-5562", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}

            # Primary API 35 content call scan_file verifies is_pending=0.
            adb_ok = _Android15MockAdb(media_is_pending="0", leave_orphan_on_delete=False)
            manifest = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=adb_ok,
                include_videos=True,
                include_vcf=True,
                api_level=35,
            )
            self.assertEqual(manifest["execution_method"], "farm_provisioned")
            self.assertEqual(manifest["content_origin"], "user_supplied")
            photos = [r for r in manifest["resources"] if r["resource_type"] == "photo"]
            self.assertTrue(photos)
            self.assertTrue(all(r["media_index_status"] == "indexed_verified" for r in photos))
            self.assertTrue(all(r["media_scan_method"] == "content_call_scan_file" for r in photos))
            self.assertTrue(any("content" in c and "scan_file" in c for c in adb_ok.commands))
            self.assertIn("owner_package_name", photos[0])
            self.assertIn("com.android.shell", manifest["owner_package_caveat"])

            # Verify transfer and honest app visibility.
            vt = prov.verify_transfer(manifest, adb_runner=adb_ok, api_level=35)
            self.assertTrue(vt["transfer_verified"])
            vis_unobs = prov.verify_app_visibility(manifest, app_package="com.example.gallery", adb_runner=adb_ok)
            self.assertEqual(vis_unobs["app_db_visibility"], "not_observed")
            self.assertEqual(vis_unobs["mediastore_status"], "indexed_verified")
            vis_obs = prov.verify_app_visibility(
                manifest,
                app_package="com.example.gallery",
                observed_in_app_db=True,
                observation_evidence="sqlite row_id=7 observed in media_items table",
                adb_runner=adb_ok,
            )
            self.assertEqual(vis_obs["app_db_visibility"], "observed")

            # Clean removal writes fresh removed_at and reports orphan_mediastore_rows == 0.
            manifest["removed_at"] = "1999-01-01T00:00:00Z"
            removed_clean = prov.remove_provisioned_resources(manifest, adb_runner=adb_ok, api_level=35)
            self.assertEqual(removed_clean["removed_count"], len(removed_clean["resources"]))
            self.assertNotEqual(removed_clean["removed_at"], "1999-01-01T00:00:00Z")
            self.assertEqual(removed_clean["orphan_mediastore_rows"], 0)
            self.assertTrue(removed_clean["removal_verified"])

            # Legacy broadcast fallback when content call fails.
            adb_fb = _Android15MockAdb(fail_content_call_scan=True, media_is_pending="0")
            m_fb = prov.provision_studio_bundle(bdir, target, adb_runner=adb_fb, include_videos=False, include_vcf=False, api_level=35)
            photo_fb = next(r for r in m_fb["resources"] if r["resource_type"] == "photo")
            self.assertEqual(photo_fb["media_scan_method"], "legacy_media_scanner_broadcast")
            self.assertEqual(photo_fb["media_index_status"], "indexed_verified")

            # Orphan MediaStore row left behind after delete MUST be flagged honestly.
            adb_orphan = _Android15MockAdb(leave_orphan_on_delete=True, media_is_pending="0")
            m_orph = prov.provision_studio_bundle(bdir, target, adb_runner=adb_orphan, include_videos=False, include_vcf=False, api_level=35)
            rm_orph = prov.remove_provisioned_resources(m_orph, adb_runner=adb_orphan, api_level=35)
            self.assertGreater(rm_orph["orphan_mediastore_rows"], 0)
            self.assertFalse(rm_orph["removal_verified"])

    def test_safe_paths_tar_stream_and_fallback(self) -> None:
        self.assertEqual(
            prov._validate_safe_remote_path("/sdcard/Download/PUMA_Synthetic/brief.txt"),
            "/sdcard/Download/PUMA_Synthetic/brief.txt",
        )
        self.assertEqual(
            prov._validate_safe_remote_path("/sdcard/Pictures/PUMA_Synthetic/img.png"),
            "/sdcard/Pictures/PUMA_Synthetic/img.png",
        )
        for bad in (
            "/system/bin/sh",
            "/sdcard/Download/PUMA_Synthetic/../../system/etc/hosts",
            "/sdcard/Pictures/PUMA_Synthetic/../escape.png",
            "/data/local/tmp/file.txt",
        ):
            with self.assertRaises(prov.ProvisioningSafetyError):
                prov._validate_safe_remote_path(bad)

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            f1 = troot / "a.txt"
            f2 = troot / "b.txt"
            f1.write_bytes(b"hello synthetic tar 1")
            f2.write_bytes(b"hello synthetic tar 2")
            target = {"serial": "emulator-5562", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}
            fake_adb = _Android15MockAdb()

            def _tar_ok(args: list[str], payload: bytes) -> tuple[int, str, str]:
                dest_root = args[args.index("-C") + 1]
                with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as tf:
                    for member in tf.getmembers():
                        data = tf.extractfile(member).read()
                        fake_adb.files[f"{dest_root}/{member.name}"] = data
                return 0, "", ""

            res = prov.push_batch_tar(
                [
                    (f1, "/sdcard/Download/PUMA_Synthetic/a.txt"),
                    (f2, "/sdcard/Download/PUMA_Synthetic/b.txt"),
                ],
                target,
                adb_runner=fake_adb,
                tar_stream_runner=_tar_ok,
            )
            self.assertEqual(res["transfer_method"], "adb_tar_stream")
            self.assertFalse(res["fallback_used"])
            self.assertEqual(res["verified_count"], 2)

            # Reject unsafe destination before running tar or push.
            guard_adb = _Android15MockAdb()
            with self.assertRaises(prov.ProvisioningSafetyError):
                prov.push_batch_tar([(f1, "/system/x.txt")], target, adb_runner=guard_adb, tar_stream_runner=_tar_ok)
            self.assertEqual(guard_adb.commands, [])

            # Fallback to per-file adb push when tar stream fails.
            fb_adb = _Android15MockAdb()
            res_fb = prov.push_batch_tar(
                [(f1, "/sdcard/Download/PUMA_Synthetic/a.txt")],
                target,
                adb_runner=fb_adb,
                tar_stream_runner=lambda _a, _b: (1, "", "tar not supported"),
            )
            self.assertEqual(res_fb["transfer_method"], "adb_push_fallback")
            self.assertTrue(res_fb["fallback_used"])
            self.assertEqual(res_fb["verified_count"], 1)

    def test_preview_provisioning_plan_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = self._make_bundle(Path(tmp))
            target = {"serial": "emulator-5562", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}
            preview = prov.preview_provisioning_plan(bdir, target, use_tar_stream=True)
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["execution_method"], "farm_provisioned")
            self.assertEqual(preview["content_origin"], "generated")
            self.assertEqual(preview["transfer_mode"], "adb_tar_stream_with_push_fallback")
            self.assertGreater(preview["file_count"], 0)
            self.assertIn("PUMA_Lab_35", preview["practitioner_summary"])

    def test_mediastore_canonical_storage_emulated_path_matching(self) -> None:
        self.assertEqual(
            prov._mediastore_data_candidates("/sdcard/Pictures/PUMA_SYNTHETIC/c5_diag2.png"),
            (
                "/sdcard/Pictures/PUMA_SYNTHETIC/c5_diag2.png",
                "/storage/emulated/0/Pictures/PUMA_SYNTHETIC/c5_diag2.png",
            ),
        )
        self.assertEqual(
            prov._mediastore_data_candidates("/storage/emulated/0/Pictures/PUMA_SYNTHETIC/c5_diag2.png"),
            (
                "/storage/emulated/0/Pictures/PUMA_SYNTHETIC/c5_diag2.png",
                "/sdcard/Pictures/PUMA_SYNTHETIC/c5_diag2.png",
            ),
        )
        self.assertEqual(
            prov._mediastore_data_candidates("/sdcard2/other.png"),
            ("/sdcard2/other.png",),
        )

        with tempfile.TemporaryDirectory() as tmp:
            bdir = self._make_bundle(Path(tmp))
            target = {"serial": "emulator-5556", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}
            fake_adb = _Android15MockAdb(canonicalise_mediastore=True, media_is_pending="0")
            # Seed an unrelated sibling file to confirm exact-match queries never match it.
            unrelated = "/storage/emulated/0/Pictures/PUMA_SYNTHETIC/unrelated_user.png"
            fake_adb.mediastore[unrelated] = {
                "row_id": "999",
                "is_pending": "0",
                "owner_package_name": "com.android.camera",
            }

            manifest = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=fake_adb,
                include_videos=True,
                include_vcf=False,
                api_level=35,
            )
            media_items = [r for r in manifest["resources"] if r["resource_type"] in {"photo", "video"}]
            self.assertTrue(media_items)
            self.assertTrue(all(r["media_index_status"] == "indexed_verified" for r in media_items))
            self.assertTrue(all(r["destination"].startswith("/sdcard/") for r in media_items))
            self.assertTrue(any(k.startswith("/storage/emulated/0/") for k in fake_adb.mediastore))
            # Never emit LIKE in MediaStore queries or deletes.
            ms_cmds = [c for c in fake_adb.commands if "content://media/external/file" in c]
            self.assertTrue(ms_cmds)
            self.assertTrue(all("LIKE" not in " ".join(c).upper() for c in ms_cmds))

            vt = prov.verify_transfer(manifest, adb_runner=fake_adb, api_level=35)
            self.assertTrue(vt["transfer_verified"])
            self.assertEqual(vt["media_index_summary"]["indexed_verified"], len(media_items))

            vis = prov.verify_app_visibility(manifest, app_package="com.example.gallery", adb_runner=fake_adb)
            self.assertEqual(vis["mediastore_status"], "indexed_verified")

            removed = prov.remove_provisioned_resources(manifest, adb_runner=fake_adb, api_level=35)
            self.assertTrue(removed["removal_verified"])
            self.assertEqual(removed["orphan_mediastore_rows"], 0)
            self.assertEqual(removed["orphan_mediastore_file_rows"], 0)
            self.assertEqual(removed["orphan_mediastore_dir_rows"], 0)
            # Unrelated row untouched.
            self.assertIn(unrelated, fake_adb.mediastore)

            # Orphan row stored under /storage/emulated/0/... MUST be detected and flagged honestly.
            adb_orph = _Android15MockAdb(canonicalise_mediastore=True, leave_orphan_on_delete=True)
            m_orph = prov.provision_studio_bundle(bdir, target, adb_runner=adb_orph, include_videos=False, include_vcf=False, api_level=35)
            rm_orph = prov.remove_provisioned_resources(m_orph, adb_runner=adb_orph, api_level=35)
            self.assertGreater(rm_orph["orphan_mediastore_file_rows"], 0)
            self.assertEqual(rm_orph["orphan_mediastore_rows"], rm_orph["orphan_mediastore_file_rows"])
            self.assertFalse(rm_orph["removal_verified"])
            self.assertTrue(
                any(
                    row["data"].startswith("/storage/emulated/0/")
                    for d in rm_orph["orphan_mediastore_details"]
                    for row in d["rows"]
                )
            )
            # Confirm delete attempt targeted the canonical /storage/emulated/0/... exact path.
            del_cmds = [c for c in adb_orph.commands if c[3:5] == ["content", "delete"] and "content://media/external/file" in c]
            self.assertTrue(any("/storage/emulated/0/" in " ".join(c) for c in del_cmds))

    def test_provision_studio_bundle_tar_stream_default_vs_mock_adb_runner(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bdir = self._make_bundle(Path(tmp))
            target = {"serial": "emulator-5556", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}

            # 1. adb_runner=None + tar_stream_runner=None -> uses _default_tar_stream_runner (adb_tar_stream).
            default_adb = _Android15MockAdb(canonicalise_mediastore=True)
            tar_calls: list[list[str]] = []

            def _default_tar_ok(args: list[str], payload: bytes) -> tuple[int, str, str]:
                tar_calls.append(list(args))
                dest_root = args[args.index("-C") + 1]
                with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as tf:
                    for member in tf.getmembers():
                        data = tf.extractfile(member).read()
                        default_adb.files[f"{dest_root}/{member.name}"] = data
                return 0, "", ""

            with mock.patch.object(prov, "_default_adb_runner", return_value=default_adb):
                with mock.patch.object(prov, "_default_tar_stream_runner", return_value=_default_tar_ok) as mock_tar_factory:
                    manifest = prov.provision_studio_bundle(
                        bdir,
                        target,
                        use_tar_stream=True,
                        include_videos=True,
                        include_vcf=True,
                        api_level=35,
                    )
            mock_tar_factory.assert_called_once()
            self.assertTrue(tar_calls)
            push_items = [r for r in manifest["resources"] if r["method"] == "adb_push"]
            self.assertTrue(push_items)
            self.assertTrue(all(r["transfer_method"] == "adb_tar_stream" for r in push_items))
            self.assertTrue(all(r["result"] == "verified" for r in push_items))

            # 2. If default tar stream genuinely fails, falls back cleanly to per-file adb push.
            fb_adb = _Android15MockAdb(canonicalise_mediastore=True)
            with mock.patch.object(prov, "_default_adb_runner", return_value=fb_adb):
                with mock.patch.object(
                    prov,
                    "_default_tar_stream_runner",
                    return_value=lambda _a, _b: (1, "", "exec-in unsupported"),
                ):
                    manifest_fb = prov.provision_studio_bundle(
                        bdir,
                        target,
                        use_tar_stream=True,
                        include_videos=False,
                        include_vcf=False,
                        api_level=35,
                    )
            fb_push_items = [r for r in manifest_fb["resources"] if r["method"] == "adb_push"]
            self.assertTrue(fb_push_items)
            self.assertTrue(all(r["transfer_method"] == "adb_push_fallback" for r in fb_push_items))
            self.assertTrue(all(r["result"] == "verified" for r in fb_push_items))

            # 3. Custom/mock adb_runner with tar_stream_runner=None skips _default_tar_stream_runner completely.
            custom_adb = _Android15MockAdb(canonicalise_mediastore=True)
            with mock.patch.object(prov, "_default_tar_stream_runner") as mock_tar_unused:
                manifest_mock = prov.provision_studio_bundle(
                    bdir,
                    target,
                    adb_runner=custom_adb,
                    use_tar_stream=True,
                    include_videos=False,
                    include_vcf=False,
                    api_level=35,
                )
            mock_tar_unused.assert_not_called()
            mock_push_items = [r for r in manifest_mock["resources"] if r["method"] == "adb_push"]
            self.assertTrue(mock_push_items)
            self.assertTrue(all(r["transfer_method"] == "adb_push_fallback" for r in mock_push_items))
            self.assertTrue(all(r["result"] == "verified" for r in mock_push_items))

    def test_contact_sync_tombstones_and_managed_dir_mediastore_orphans(self) -> None:
        # Parser excludes deleted=1 tombstones while retaining deleted=0 and rows omitting deleted=.
        parsed = prov._parse_raw_contact_ids(
            "Row: 0 _id=10, account_name=PUMA_SYNTHETIC_S42, deleted=1\n"
            "Row: 1 _id=11, account_name=PUMA_SYNTHETIC_S42, deleted=0\n"
            "Row: 2 _id=12, account_name=PUMA_SYNTHETIC_S42\n"
            "No result found.\n"
        )
        self.assertEqual(parsed, {"11", "12"})

        with tempfile.TemporaryDirectory() as tmp:
            bdir = self._make_bundle(Path(tmp))
            target = {"serial": "emulator-5556", "disposable": True, "avd_name": "PUMA_Lab_35", "environment_kind": "virtual"}

            # 1. Existing deleted=1 tombstone is ignored by _query_raw_contact_ids; removal uses caller_is_syncadapter=true.
            adb_sync = _Android15MockAdb(
                empty_contact_stdout=True,
                canonicalise_mediastore=True,
                tombstone_without_syncadapter=True,
            )
            adb_sync.raw_contacts.append({"_id": "99", "account_name": "PUMA_SYNTHETIC_S42", "deleted": "1"})
            manifest = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=adb_sync,
                include_videos=False,
                include_vcf=False,
                include_content_provider_contacts=True,
                api_level=35,
            )
            q_cmds = [c for c in adb_sync.commands if c[3:5] == ["content", "query"] and "content://com.android.contacts/raw_contacts" in c]
            self.assertTrue(q_cmds)
            self.assertTrue(all("deleted=0" in " ".join(c) for c in q_cmds))
            self.assertTrue(all("_id:account_name:deleted" in c for c in q_cmds))
            contacts = [r for r in manifest["resources"] if r["method"] == "adb_content_insert"]
            self.assertTrue(all(r["result"] == "verified" for r in contacts))
            self.assertNotIn("99", [r["raw_contact_id"] for r in contacts])

            # Add stale managed directory row + unrelated parent directory row in canonical MediaStore form.
            managed_subdir_canonical = "/storage/emulated/0/Documents/PUMA_SYNTHETIC/briefs"
            parent_dir_canonical = "/storage/emulated/0/Pictures"
            adb_sync.mediastore[managed_subdir_canonical] = {"row_id": "501", "is_pending": "0", "owner_package_name": "com.android.shell"}
            adb_sync.mediastore[parent_dir_canonical] = {"row_id": "502", "is_pending": "0", "owner_package_name": "android"}

            removed = prov.remove_provisioned_resources(manifest, adb_runner=adb_sync, api_level=35)
            self.assertTrue(removed["removal_verified"])
            self.assertEqual(removed["orphan_mediastore_dir_rows"], 0)
            self.assertEqual(removed["orphan_mediastore_rows"], 0)
            self.assertNotIn(managed_subdir_canonical, adb_sync.mediastore)
            self.assertIn(parent_dir_canonical, adb_sync.mediastore)
            parent_cmds = [c for c in adb_sync.commands if "content://media/external/file" in c and "_data='/storage/emulated/0/Pictures'" in " ".join(c)]
            self.assertEqual(parent_cmds, [])
            parent_cmds_sd = [c for c in adb_sync.commands if "content://media/external/file" in c and "_data='/sdcard/Pictures'" in " ".join(c)]
            self.assertEqual(parent_cmds_sd, [])

            # Syncadapter delete hard-deleted all contacts (no tombstones left).
            del_contact_cmds = [c for c in adb_sync.commands if c[3:5] == ["content", "delete"] and any("raw_contacts" in part for part in c)]
            self.assertEqual(len(del_contact_cmds), 1)
            self.assertIn("content://com.android.contacts/raw_contacts?caller_is_syncadapter=true", del_contact_cmds[0])
            self.assertEqual(adb_sync.raw_contacts, [])
            rm_contacts = [r for r in removed["resources"] if r["method"] == "adb_content_insert"]
            self.assertTrue(all(r["contact_delete_method"] == "content_delete_syncadapter" for r in rm_contacts))

            # 2. If device rejects ?caller_is_syncadapter=true, fall back cleanly to standard delete URI.
            adb_fb = _Android15MockAdb(
                empty_contact_stdout=True,
                canonicalise_mediastore=True,
                tombstone_without_syncadapter=True,
                reject_syncadapter_delete=True,
            )
            m_fb = prov.provision_studio_bundle(
                bdir,
                target,
                adb_runner=adb_fb,
                include_videos=False,
                include_vcf=False,
                include_content_provider_contacts=True,
                api_level=35,
            )
            rm_fb = prov.remove_provisioned_resources(m_fb, adb_runner=adb_fb, api_level=35)
            self.assertTrue(rm_fb["removal_verified"])
            fb_del_cmds = [c for c in adb_fb.commands if c[3:5] == ["content", "delete"] and any("raw_contacts" in part for part in c)]
            self.assertEqual(len(fb_del_cmds), 2)
            self.assertIn("caller_is_syncadapter=true", " ".join(fb_del_cmds[0]))
            self.assertNotIn("caller_is_syncadapter=true", " ".join(fb_del_cmds[1]))
            self.assertTrue(
                all(
                    r["contact_delete_method"] == "content_delete_fallback"
                    for r in rm_fb["resources"]
                    if r["method"] == "adb_content_insert"
                )
            )
            # Tombstones left by fallback are still ignored on subsequent query.
            ok, ids, _, _ = prov._query_raw_contact_ids("emulator-5556", "PUMA_SYNTHETIC_S42", adb_fb)
            self.assertTrue(ok)
            self.assertEqual(ids, set())

            # 3. Stuck managed directory orphan row is counted honestly alongside file orphans.
            adb_dir_orph = _Android15MockAdb(canonicalise_mediastore=True, leave_orphan_on_delete=True)
            m_do = prov.provision_studio_bundle(bdir, target, adb_runner=adb_dir_orph, include_videos=False, include_vcf=False, api_level=35)
            adb_dir_orph.mediastore[managed_subdir_canonical] = {"row_id": "601", "is_pending": "0", "owner_package_name": "com.android.shell"}
            adb_dir_orph.mediastore[parent_dir_canonical] = {"row_id": "602", "is_pending": "0", "owner_package_name": "android"}
            rm_do = prov.remove_provisioned_resources(m_do, adb_runner=adb_dir_orph, api_level=35)
            self.assertGreater(rm_do["orphan_mediastore_file_rows"], 0)
            self.assertEqual(rm_do["orphan_mediastore_dir_rows"], 1)
            self.assertEqual(
                rm_do["orphan_mediastore_rows"],
                rm_do["orphan_mediastore_file_rows"] + rm_do["orphan_mediastore_dir_rows"],
            )
            self.assertFalse(rm_do["removal_verified"])
            self.assertTrue(any(d["kind"] == "directory" and d["destination"] == "/sdcard/Documents/PUMA_SYNTHETIC/briefs" for d in rm_do["orphan_mediastore_details"]))
            self.assertIn(parent_dir_canonical, adb_dir_orph.mediastore)


class AvdDisposableGuardsTests(unittest.TestCase):
    def test_disposable_launch_includes_no_snapshot_save_and_refuses_protected_avd(self) -> None:
        cmd_disp = am.build_start_command("PUMA_Lab_API35", port=5556, disposable=True)
        self.assertIn("-no-snapshot-save", cmd_disp)

        cmd_nosave = am.build_start_command("PUMA_Lab_API35", port=5556, save_snapshot=False)
        self.assertIn("-no-snapshot-save", cmd_nosave)

        cmd_helper = am.build_disposable_start_command("PUMA_Lab_API35", port=5556)
        self.assertIn("-no-snapshot-save", cmd_helper)

        for protected_name in ("Medium_Phone_API_35", "medium_phone_api_35"):
            with self.assertRaises(am.AvdSafetyError):
                am.build_disposable_start_command(protected_name, port=5556)
            with self.assertRaises(am.AvdSafetyError):
                am.assert_disposable_avd_target(
                    protected_name,
                    action="wipe",
                    disposable=True,
                    allow_non_disposable=True,
                )
            with self.assertRaises(am.AvdSafetyError):
                am.build_snapshot_command("delete", "baseline", port=5556, avd_name=protected_name, authorised=True)
            with self.assertRaises(am.AvdSafetyError):
                am.load_snapshot("baseline", port=5556, avd_name=protected_name, authorised=True)

        # Non-disposable snapshot mutation refused unless explicitly authorised.
        with self.assertRaises(am.AvdSafetyError):
            am.build_snapshot_command("save", "baseline", port=5556, avd_name="Lab_Persistent", disposable=False)
        ok_cmd = am.build_snapshot_command("save", "baseline", port=5556, avd_name="Lab_Persistent", disposable=False, authorised=True)
        self.assertIn("save", ok_cmd)


class EnvironmentTransitionAndRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_data = wb.DATA
        self._orig_preview = wb.PREVIEW_ONLY
        wb.DATA = Path(self._tmpdir.name)
        wb.PREVIEW_ONLY = False
        wb.setup()
        fs.ensure_schema()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.PREVIEW_ONLY = self._orig_preview
        self._tmpdir.cleanup()

    def test_consecutive_snapshot_restores_mint_fresh_epochs_and_never_reuse_stale_clock(self) -> None:
        dev = fs.register_device({
            "friendly_name": "PUMA_Epoch_AVD",
            "environment_kind": "virtual",
            "serial": "emulator-5564",
            "availability": "ready",
            "clock_offset_ms": -3073531,  # Legacy frozen offset from Cycle 4!
        })
        t1 = fs.record_environment_transition(
            dev["id"],
            "snapshot_restored",
            snapshot_name="clean_baseline",
            measure_clock_fn=lambda: {"clock_offset_ms": -420, "clock_source": "test_probe_1"},
        )
        t2 = fs.record_environment_transition(
            dev["id"],
            "snapshot_restored",
            snapshot_name="clean_baseline",
            measure_clock_fn=lambda: {"clock_offset_ms": 150, "clock_source": "test_probe_2"},
        )
        self.assertNotEqual(t1["environment_epoch_id"], t2["environment_epoch_id"])
        self.assertEqual(t2["previous_epoch_id"], t1["environment_epoch_id"])
        self.assertEqual(t1["clock_offset_ms"], -420)
        self.assertEqual(t2["clock_offset_ms"], 150)

        # When clock measurement fails, clock_offset_ms MUST be None (never previous 150 or -3073531!).
        def _boom() -> int:
            raise RuntimeError("guest clock unreachable")

        t3 = fs.record_environment_transition(
            dev["id"],
            "epoch_reset",
            measure_clock_fn=_boom,
        )
        self.assertNotEqual(t3["environment_epoch_id"], t2["environment_epoch_id"])
        self.assertIsNone(t3["clock_offset_ms"])
        self.assertIn("unreachable", t3["clock_measurement_error"])
        stored = fs.get_device(dev["id"])
        self.assertIsNone(stored["clock_offset_ms"])

        history = fs.list_environment_transitions(dev["id"])
        self.assertEqual(len(history), 3)

        # Live ADB date probe fallback works when mocked.
        with mock.patch.object(wb, "_adb", return_value=str(int(round(__import__("time").time() * 1000)) + 250)):
            t4 = fs.record_environment_transition(dev["id"], "wipe")
        self.assertEqual(t4["clock_source"], "adb_date_epoch_ms")
        self.assertIsNotNone(t4["clock_offset_ms"])
        self.assertNotEqual(t4["environment_epoch_id"], t3["environment_epoch_id"])

    def test_farm_routes_populate_prepare_transitions_and_refresh(self) -> None:
        dev = fs.register_device({
            "friendly_name": "PUMA_Route_AVD",
            "environment_kind": "virtual",
            "serial": "emulator-5568",
            "android_version": "15",
            "availability": "ready",
        })
        bdir = Path(self._tmpdir.name) / "bundle"
        studio.generate_studio_bundle(studio.default_studio_config(seed=42), bdir)
        fake_adb = _Android15MockAdb()
        h = _FakeHandler()

        # Preview route.
        self.assertTrue(farm_routes.handle_post(h, f"/api/farm/devices/{dev['id']}/populate/preview", {"bundle_dir": str(bdir)}))
        self.assertEqual(h.status, 200)
        self.assertEqual(h.payload["execution_method"], "farm_provisioned")
        self.assertTrue(h.payload["dry_run"])

        # Execute route via mocked provisioner.
        orig_exec = fs.execute_synthetic_population
        with mock.patch.object(
            fs,
            "execute_synthetic_population",
            side_effect=lambda *args, **kwargs: orig_exec(*args, adb_runner=fake_adb, **kwargs),
        ):
            self.assertTrue(
                farm_routes.handle_post(
                    h,
                    f"/api/farm/devices/{dev['id']}/populate/execute",
                    {"bundle_dir": str(bdir), "confirm_disposable": True, "api_level": 35},
                )
            )
        self.assertEqual(h.status, 200)
        manifest = h.payload["manifest"]
        self.assertEqual(manifest["execution_method"], "farm_provisioned")

        # Verify route.
        orig_ver = fs.verify_synthetic_population
        with mock.patch.object(
            fs,
            "verify_synthetic_population",
            side_effect=lambda *args, **kwargs: orig_ver(*args, adb_runner=fake_adb, **kwargs),
        ):
            self.assertTrue(
                farm_routes.handle_post(
                    h,
                    f"/api/farm/devices/{dev['id']}/populate/verify",
                    {"manifest": manifest, "app_package": "com.example.gallery", "api_level": 35},
                )
            )
        self.assertEqual(h.status, 200)
        self.assertTrue(h.payload["transfer"]["transfer_verified"])
        self.assertEqual(h.payload["app_visibility"]["app_db_visibility"], "not_observed")

        # Remove route.
        orig_rm = fs.remove_synthetic_population
        with mock.patch.object(
            fs,
            "remove_synthetic_population",
            side_effect=lambda *args, **kwargs: orig_rm(*args, adb_runner=fake_adb, **kwargs),
        ):
            self.assertTrue(
                farm_routes.handle_post(
                    h,
                    f"/api/farm/devices/{dev['id']}/populate/remove",
                    {"manifest": manifest, "confirm_disposable": True, "api_level": 35},
                )
            )
        self.assertEqual(h.status, 200)
        self.assertTrue(h.payload["manifest"]["removal_verified"])

        # Preview mode refuses mutating populate routes.
        hp = _FakeHandler(preview=True)
        with self.assertRaises(PermissionError):
            farm_routes.handle_post(hp, f"/api/farm/devices/{dev['id']}/populate/execute", {"bundle_dir": str(bdir), "confirm_disposable": True})
        with self.assertRaises(PermissionError):
            farm_routes.handle_post(hp, f"/api/farm/devices/{dev['id']}/populate/remove", {"manifest": manifest, "confirm_disposable": True})

        # Transitions POST/GET routes.
        with mock.patch.object(wb, "_adb", return_value=str(int(round(__import__("time").time() * 1000)))):
            self.assertTrue(
                farm_routes.handle_post(
                    h,
                    f"/api/farm/devices/{dev['id']}/environment-transitions",
                    {"event_type": "snapshot_restored", "snapshot_name": "snap_a"},
                )
            )
        self.assertEqual(h.status, 201)
        self.assertTrue(farm_routes.handle_get(h, f"/api/farm/devices/{dev['id']}/environment-transitions", {"limit": "10"}))
        self.assertEqual(h.status, 200)
        self.assertEqual(h.payload["count"], 1)

        # Readiness refresh route.
        with mock.patch.object(fs, "_probe_battery", return_value={"battery_pct": 85, "charging": True}):
            with mock.patch.object(fs, "_probe_storage_free_mb", return_value=4096):
                with mock.patch.object(fs, "_probe_resolution", return_value="1080x2400"):
                    with mock.patch.object(wb, "_adb", side_effect=RuntimeError("clock offline")):
                        self.assertTrue(farm_routes.handle_post(h, f"/api/farm/devices/{dev['id']}/readiness/refresh", {}))
        self.assertEqual(h.status, 200)
        self.assertIsNone(h.payload["clock"]["clock_offset_ms"])
        self.assertTrue(h.payload["preparation_notes"])

    def test_compatibility_preparation_notes_and_ack_button_guard(self) -> None:
        self.assertIn("mediastore_scan_file", ENVIRONMENT_PREPARATION_NOTES)
        self.assertIn("android15_contacts_empty_stdout", ENVIRONMENT_PREPARATION_NOTES)
        self.assertIn("chrome_124_ua_masking", ENVIRONMENT_PREPARATION_NOTES)
        self.assertIn("Android 10; K", compat.CHROME_124_COMPATIBILITY_NOTES["ua_masking_note"])

        entries = get_preparation_compatibility_entries(os_version="15", api_level=35, app_version="124.0.6367.219")
        by_id = {e["id"]: e for e in entries}
        self.assertEqual(by_id["mediastore_scan_file_api_level"]["status"], "active_primary_scan_file")
        self.assertEqual(by_id["android15_contacts_empty_stdout"]["status"], "active_workaround")
        self.assertEqual(by_id["chrome_124_ua_masking"]["status"], "active_caveat")

        # 4-level readiness preserved.
        caps = compat.evaluate_capability_levels(declared=True, available=True, operational=False, demonstrated=False)
        self.assertEqual(caps["highest_level"], "available")

        # Chrome ack_button ("Turn it on") is NEVER auto-clicked.
        class _Base:
            def __init__(self, xps):
                self.dismiss_xpaths = xps

        class _Driver:
            def __init__(self):
                self.clicked = []

            def is_present(self, _xp):
                return False

            def get_element(self, _xp):
                return mock.Mock(text="Turn it on")

            def click(self, xp):
                self.clicked.append(xp)

        cls = _make_prefer_no_thanks_handler_cls(_Base)
        drv = _Driver()
        with self.assertRaises(PermissionError):
            cls(['//*[@resource-id="com.android.chrome:id/ack_button"]']).dismiss_popup(drv)
        self.assertEqual(drv.clicked, [])


if __name__ == "__main__":
    unittest.main()
