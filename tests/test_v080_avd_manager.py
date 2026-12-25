"""Unit tests for ``puma_canvas.avd_manager`` (Workstream 6)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas import avd_manager as am


def _make_fake_sdk(root: Path, *, include_avdmanager: bool = False) -> Path:
    (root / "emulator").mkdir(parents=True, exist_ok=True)
    emu_name = "emulator.exe" if os.name == "nt" else "emulator"
    adb_name = "adb.exe" if os.name == "nt" else "adb"
    (root / "emulator" / emu_name).write_text("stub", encoding="utf-8")
    (root / "platform-tools").mkdir(parents=True, exist_ok=True)
    (root / "platform-tools" / adb_name).write_text("stub", encoding="utf-8")
    if include_avdmanager:
        bin_dir = root / "cmdline-tools" / "latest" / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        name = "avdmanager.bat" if os.name == "nt" else "avdmanager"
        (bin_dir / name).write_text("stub", encoding="utf-8")

    img_dir = root / "system-images" / "android-35" / "google_apis_playstore" / "x86_64"
    img_dir.mkdir(parents=True, exist_ok=True)
    (img_dir / "system.img").write_bytes(b"img")
    (img_dir / "source.properties").write_text(
        "\n".join([
            "Pkg.Desc=System Image x86_64 with Google Play.",
            "Pkg.Revision=8",
            "AndroidVersion.ApiLevel=35",
            "SystemImage.Abi=x86_64",
            "SystemImage.TagId=google_apis_playstore",
            "SystemImage.TagDisplay=Google Play",
            "SystemImage.GpuSupport=true",
            "Addon.VendorDisplay=Google Inc.",
        ]) + "\n",
        encoding="utf-8",
    )
    return root


def _make_host_avd(host_dir: Path, name: str = "Medium_Phone_API_35") -> Path:
    host_dir.mkdir(parents=True, exist_ok=True)
    avd_dir = host_dir / f"{name}.avd"
    avd_dir.mkdir(parents=True, exist_ok=True)
    (host_dir / f"{name}.ini").write_text(
        f"avd.ini.encoding=UTF-8\npath={avd_dir}\ntarget=android-35\n",
        encoding="utf-8",
    )
    (avd_dir / "config.ini").write_text(
        "AvdId=Medium_Phone_API_35\n"
        "abi.type=x86_64\n"
        "hw.ramSize=2G\n"
        "hw.cpu.ncore=8\n"
        "tag.id=google_apis_playstore\n"
        "PlayStore.enabled=true\n",
        encoding="utf-8",
    )
    return avd_dir


class TestAvdManager(unittest.TestCase):
    def test_discover_sdk_mocked_without_avdmanager(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sdk = _make_fake_sdk(Path(tmp) / "Sdk", include_avdmanager=False)

            def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
                if "-version" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        "Android emulator version 35.1.20.0 (build_id 12234392) (CL:N/A)\n",
                        "",
                    )
                if "version" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        "Android Debug Bridge version 1.0.41\nVersion 35.0.2-12147458\n",
                        "",
                    )
                if "-accel-check" in cmd:
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        "accel:\n0\nPlease disable Hyper-V before using the Android Emulator."
                        "WHPX (10.0.26300) is installed and usable.\naccel\n",
                        "",
                    )
                raise AssertionError(f"Unexpected command: {cmd}")

            with mock.patch.object(am, "_run_subprocess", side_effect=fake_run):
                info = am.discover_sdk(sdk_root=sdk, probe_tools=True, probe_accel=True)

            self.assertTrue(info["found"])
            self.assertTrue(info["emulator_available"])
            self.assertEqual(info["emulator_version"], "35.1.20.0")
            self.assertEqual(info["emulator_build_id"], "12234392")
            self.assertTrue(info["adb_available"])
            self.assertEqual(info["adb_version"], "1.0.41")
            self.assertFalse(info["avdmanager_available"])
            self.assertEqual(info["system_image_count"], 1)
            self.assertTrue(info["acceleration"]["usable"])
            self.assertEqual(info["acceleration"]["accelerator"], "WHPX")
            self.assertTrue(info["acceleration"]["hyperv_warning"])

            img = info["system_images"][0]
            self.assertEqual(img["id"], "system-images;android-35;google_apis_playstore;x86_64")
            self.assertEqual(img["target"], "android-35")
            self.assertEqual(img["api_level"], 35)
            self.assertEqual(img["tag"], "google_apis_playstore")
            self.assertEqual(img["abi"], "x86_64")
            self.assertTrue(img["has_system_img"])

    def test_discover_sdk_real_host_read_only(self) -> None:
        info = am.discover_sdk(probe_tools=True, probe_accel=False)
        if not info["found"]:
            self.skipTest("Android SDK not installed on this host")
        self.assertTrue(info["emulator_available"])
        self.assertTrue(info["adb_available"])
        self.assertGreaterEqual(info["system_image_count"], 1)
        host_avds = am.list_avds(include_host=True)
        protected = [a for a in host_avds if a["name"] == "Medium_Phone_API_35"]
        if protected:
            self.assertTrue(protected[0]["protected"])
            self.assertFalse(protected[0]["isolated"])
            self.assertEqual(protected[0]["environment_kind"], "virtual")

    def test_create_list_and_delete_disposable_avd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sdk = _make_fake_sdk(base / "Sdk")
            host_dir = base / "host_avd"
            _make_host_avd(host_dir, "Medium_Phone_API_35")
            farm_dir = base / "farm_avd"

            created = am.create_disposable_avd(
                "PUMA_Test_API35",
                "android-35/google_apis_playstore/x86_64",
                farm_dir,
                ram_mb=1536,
                cpu_cores=2,
                sdk_root=sdk,
                host_avd_home=host_dir,
            )
            self.assertEqual(created["name"], "PUMA_Test_API35")
            self.assertTrue(created["isolated"])
            self.assertFalse(created["protected"])
            self.assertTrue(created["farm_managed"])
            self.assertEqual(created["environment_kind"], "virtual")
            self.assertEqual(created["ram_mb"], 1536)
            self.assertEqual(created["cpu_cores"], 2)
            self.assertTrue(created["playstore_enabled"])

            ini_text = (farm_dir / "PUMA_Test_API35.ini").read_text(encoding="utf-8")
            self.assertIn("avd.ini.encoding=UTF-8", ini_text)
            self.assertIn("target=android-35", ini_text)
            self.assertIn(str(farm_dir / "PUMA_Test_API35.avd"), ini_text)

            cfg_text = (farm_dir / "PUMA_Test_API35.avd" / "config.ini").read_text(encoding="utf-8")
            self.assertIn("AvdId=PUMA_Test_API35", cfg_text)
            self.assertIn("hw.ramSize=1536M", cfg_text)
            self.assertIn("image.sysdir.1=", cfg_text)
            self.assertIn("PlayStore.enabled=true", cfg_text)

            marker = json.loads(
                (farm_dir / "PUMA_Test_API35.avd" / am.FARM_MARKER_FILENAME).read_text(encoding="utf-8")
            )
            self.assertEqual(marker["environment_kind"], "virtual")
            self.assertTrue(marker["isolated"])

            with self.assertRaises(FileExistsError):
                am.create_disposable_avd(
                    "PUMA_Test_API35",
                    "system-images;android-35;google_apis_playstore;x86_64",
                    farm_dir,
                    sdk_root=sdk,
                    host_avd_home=host_dir,
                )

            all_avds = am.list_avds(farm_dir, include_host=True, host_avd_home=host_dir)
            by_name = {entry["name"]: entry for entry in all_avds}
            self.assertTrue(by_name["PUMA_Test_API35"]["isolated"])
            self.assertFalse(by_name["PUMA_Test_API35"]["protected"])
            self.assertFalse(by_name["Medium_Phone_API_35"]["isolated"])
            self.assertTrue(by_name["Medium_Phone_API_35"]["protected"])

            deleted = am.delete_disposable_avd("PUMA_Test_API35", farm_dir, host_avd_home=host_dir)
            self.assertTrue(deleted["deleted"])
            self.assertFalse((farm_dir / "PUMA_Test_API35.ini").exists())
            self.assertFalse((farm_dir / "PUMA_Test_API35.avd").exists())

    def test_refuses_protected_and_escaping_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sdk = _make_fake_sdk(base / "Sdk")
            host_dir = base / "host_avd"
            _make_host_avd(host_dir, "Medium_Phone_API_35")
            _make_host_avd(host_dir, "User_Personal_AVD")
            farm_dir = base / "farm_avd"

            for bad_name in (
                "Medium_Phone_API_35",
                "medium_phone_api_35",
                "User_Personal_AVD",
                "../escape",
                "dir/name",
                "dir\\name",
                "CON",
                "bad.",
                "",
            ):
                with self.subTest(bad_name=bad_name):
                    with self.assertRaises(am.AvdSafetyError):
                        am.create_disposable_avd(
                            bad_name,
                            am.DEFAULT_SYSTEM_IMAGE_ID,
                            farm_dir,
                            sdk_root=sdk,
                            host_avd_home=host_dir,
                        )

            for overlapping_home in (host_dir, host_dir / "nested", base):
                with self.subTest(overlapping_home=overlapping_home):
                    with self.assertRaises(am.AvdSafetyError):
                        am.create_disposable_avd(
                            "Safe_Name",
                            am.DEFAULT_SYSTEM_IMAGE_ID,
                            overlapping_home,
                            sdk_root=sdk,
                            host_avd_home=host_dir,
                        )
                    with self.assertRaises(am.AvdSafetyError):
                        am.delete_disposable_avd("Safe_Name", overlapping_home, host_avd_home=host_dir)

            with self.assertRaises(am.AvdSafetyError):
                am.delete_disposable_avd("Medium_Phone_API_35", farm_dir, host_avd_home=host_dir)

            # Unmanaged AVD inside farm_dir cannot be deleted without force=True
            unmanaged = farm_dir / "Unmanaged.avd"
            unmanaged.mkdir(parents=True)
            (farm_dir / "Unmanaged.ini").write_text("target=android-35\n", encoding="utf-8")
            with self.assertRaises(am.AvdSafetyError):
                am.delete_disposable_avd("Unmanaged", farm_dir, host_avd_home=host_dir)
            self.assertTrue(unmanaged.exists())
            self.assertTrue((host_dir / "Medium_Phone_API_35.ini").exists())

    def test_command_builders_and_port_validation(self) -> None:
        start_cmd = am.build_start_command(
            "PUMA_Farm_Disposable_API35",
            port=5556,
            headless=True,
            gpu_mode="swiftshader_indirect",
            emulator_path="C:\\Android\\emulator.exe",
        )
        self.assertEqual(
            start_cmd,
            [
                "C:\\Android\\emulator.exe",
                "-avd",
                "PUMA_Farm_Disposable_API35",
                "-port",
                "5556",
                "-no-audio",
                "-no-boot-anim",
                "-gpu",
                "swiftshader_indirect",
                "-no-window",
                "-no-snapshot-load",
            ],
        )
        with self.assertRaises(am.AvdSafetyError):
            am.build_start_command("Medium_Phone_API_35", port=5556)
        with self.assertRaises(ValueError):
            am.build_start_command("PUMA_OK", port=5555)
        with self.assertRaises(ValueError):
            am.build_start_command("PUMA_OK", port=4000)

        self.assertEqual(
            am.build_stop_command(5556, adb_path="adb"),
            ["adb", "-s", "emulator-5556", "emu", "kill"],
        )
        self.assertEqual(
            am.build_snapshot_command("list", port=5556, adb_path="adb"),
            ["adb", "-s", "emulator-5556", "emu", "avd", "snapshot", "list"],
        )
        self.assertEqual(
            am.build_snapshot_command("save", "clean_baseline", port=5556, adb_path="adb", disposable=True),
            ["adb", "-s", "emulator-5556", "emu", "avd", "snapshot", "save", "clean_baseline"],
        )
        self.assertEqual(
            am.build_snapshot_command("load", "clean_baseline", port=5556, adb_path="adb", disposable=True),
            ["adb", "-s", "emulator-5556", "emu", "avd", "snapshot", "load", "clean_baseline"],
        )
        with self.assertRaises(am.AvdSafetyError):
            am.build_snapshot_command("save", "clean_baseline", port=5556, adb_path="adb")
        with self.assertRaises(ValueError):
            am.build_snapshot_command("save", "../bad", port=5556, adb_path="adb", disposable=True)

    def test_snapshot_parsing_and_ko_rejection(self) -> None:
        raw = (
            "List of snapshots present on all disks:\n\n"
            "ID        TAG                 VM SIZE                DATE       VM CLOCK\n\n"
            "--        clean_baseline          68M 2026-12-20 13:21:50   00:00:46.712\n"
            "1         second_snap            12M 2026-12-20 13:22:00   00:01:02.000\n\n"
            "OK\n"
        )
        snaps = am.parse_snapshot_list(raw)
        self.assertEqual(len(snaps), 2)
        self.assertEqual(snaps[0]["id"], "--")
        self.assertEqual(snaps[0]["tag"], "clean_baseline")
        self.assertEqual(snaps[0]["vm_size"], "68M")
        self.assertEqual(snaps[0]["date"], "2026-12-20 13:21:50")
        self.assertEqual(snaps[0]["vm_clock"], "00:00:46.712")
        self.assertEqual(snaps[1]["tag"], "second_snap")

        with tempfile.TemporaryDirectory() as tmp:
            sdk = _make_fake_sdk(Path(tmp) / "Sdk")
            ko = subprocess.CompletedProcess([], 0, "KO: Snapshot 'missing' does not exist\n", "")
            with mock.patch.object(am, "_run_subprocess", return_value=ko):
                with self.assertRaises(am.AvdError):
                    am.load_snapshot("missing", port=5556, sdk_root=sdk, disposable=True)

    def test_identity_and_virtualisation_diagnosis(self) -> None:
        responses = {
            "ro.product.manufacturer": "Google",
            "ro.product.model": "sdk_gphone64_x86_64",
            "ro.build.version.release": "15",
            "ro.build.version.sdk": "35",
            "ro.build.fingerprint": "google/sdk_gphone64_x86_64/emu64xa:15/AE3A.240806.005/12345:user/release-keys",
            "ro.kernel.qemu": "1",
            "persist.sys.timezone": "Europe/London",
        }

        def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            if cmd[-2:] == ["wm", "size"]:
                return subprocess.CompletedProcess(cmd, 0, "Physical size: 1080x2400\n", "")
            prop = cmd[-1]
            return subprocess.CompletedProcess(cmd, 0, f"{responses[prop]}\n", "")

        with tempfile.TemporaryDirectory() as tmp:
            sdk = _make_fake_sdk(Path(tmp) / "Sdk")
            with mock.patch.object(am, "_run_subprocess", side_effect=fake_run):
                ident = am.get_virtual_device_identity(port=5556, sdk_root=sdk)

        self.assertEqual(ident["environment_kind"], "virtual")
        self.assertEqual(ident["serial"], "emulator-5556")
        self.assertEqual(ident["kernel_qemu"], "1")
        self.assertEqual(ident["android_release"], "15")
        self.assertEqual(ident["screen_size"], "1080x2400")

        diag = am._diagnose_emulator_error("ERROR | x86_64 emulation currently requires hardware acceleration! WHPX failed")
        self.assertEqual(diag["category"], "virtualisation")

    def test_start_avd_memory_guard_and_service_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sdk = _make_fake_sdk(base / "Sdk")
            host_dir = base / "host_avd"
            _make_host_avd(host_dir, "Medium_Phone_API_35")
            farm_dir = base / "farm_avd"
            am.create_disposable_avd(
                "PUMA_Guard_AVD",
                am.DEFAULT_SYSTEM_IMAGE_ID,
                farm_dir,
                sdk_root=sdk,
                host_avd_home=host_dir,
            )
            with mock.patch.object(am, "get_host_resources", return_value={"available_ram_mb": 512, "cpu_count": 8}):
                with self.assertRaises(am.AvdStartError) as ctx:
                    am.start_avd(
                        "PUMA_Guard_AVD",
                        farm_dir,
                        port=5556,
                        min_free_ram_mb=2048,
                        sdk_root=sdk,
                        host_avd_home=host_dir,
                    )
                self.assertEqual(ctx.exception.diagnosis["category"], "memory")

            resources = am.get_host_resources()
            self.assertGreaterEqual(resources["cpu_count"], 1)
            self.assertIsInstance(am.recommended_max_concurrent_avds({"cpu_count": 12, "available_ram_mb": 10000}), int)
            self.assertEqual(am.recommended_max_concurrent_avds({"cpu_count": 12, "available_ram_mb": 1000}), 0)

            with mock.patch.object(am, "_run_subprocess", return_value=subprocess.CompletedProcess([], 0, "", "")):
                payload = am.build_service_payload(farm_dir, sdk_root=sdk, include_host=False)
            self.assertEqual(payload["environment_kind"], "virtual")
            self.assertEqual(payload["farm_count"], 1)
            self.assertIn("host_resources", payload)
            self.assertIn("sdk", payload)


if __name__ == "__main__":
    unittest.main()
