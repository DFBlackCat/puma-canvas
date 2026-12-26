"""Android Virtual Device (AVD) lifecycle manager for PUMA Canvas Farm.

Manages isolated, disposable AVDs inside an explicit ``avd_home`` directory
using Python's standard library only. Works even when ``avdmanager`` and
``cmdline-tools`` are not installed by writing valid ``.ini`` and
``config.ini`` descriptors directly against installed SDK system images.

Host AVDs (including ``Medium_Phone_API_35``) are treated as protected and
read-only: create, start, and delete operations strictly refuse to touch
protected names, host AVD directories, or any path escaping ``avd_home``.
"""

from __future__ import annotations

import ctypes
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import time
from typing import Any


PROTECTED_AVD_NAMES = frozenset({"Medium_Phone_API_35"})
PROTECTED_AVD_NAMES_FOLDED = frozenset(name.casefold() for name in PROTECTED_AVD_NAMES)
FARM_MARKER_FILENAME = ".puma_farm_managed.json"
DEFAULT_EMULATOR_PORT = 5556
MIN_EMULATOR_PORT = 5554
MAX_EMULATOR_PORT = 5682
DEFAULT_SYSTEM_IMAGE_ID = "system-images;android-35;google_apis_playstore;x86_64"

_VALID_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_RESERVED_WIN_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)
_EMU_VERSION_RE = re.compile(r"Android emulator version\s+([0-9]+(?:\.[0-9]+)*)")
_EMU_BUILD_RE = re.compile(r"build_id\s+([0-9A-Za-z._-]+)")
_ADB_VERSION_RE = re.compile(r"Android Debug Bridge version\s+([0-9]+(?:\.[0-9]+)*)")
_RAM_UNIT_RE = re.compile(r"^\s*([0-9]+)\s*([KMGkmg]?)\s*$")


class AvdSafetyError(ValueError):
    """Raised when an operation would touch a protected or out-of-scope AVD."""


class AvdError(RuntimeError):
    """Raised when an Android SDK, emulator, or snapshot command fails."""


class AvdStartError(AvdError):
    """Raised when an emulator fails to boot, including virtualisation diagnostics."""

    def __init__(
        self,
        message: str,
        *,
        diagnosis: dict[str, Any] | None = None,
        log_excerpt: str = "",
        log_path: str = "",
    ) -> None:
        super().__init__(message)
        self.diagnosis = diagnosis or {}
        self.log_excerpt = log_excerpt
        self.log_path = log_path


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _validate_avd_name(name: str, *, allow_protected: bool = False) -> str:
    cleaned = str(name or "").strip()
    if not cleaned:
        raise AvdSafetyError("AVD name must not be empty.")
    if cleaned.endswith((".", " ")) or ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise AvdSafetyError(f"AVD name '{cleaned}' contains disallowed path characters.")
    if not _VALID_NAME_RE.match(cleaned):
        raise AvdSafetyError(
            f"AVD name '{cleaned}' must start with an alphanumeric character and use only "
            "letters, digits, '.', '_', or '-' (max 64 characters)."
        )
    if cleaned.split(".", 1)[0].upper() in _RESERVED_WIN_NAMES:
        raise AvdSafetyError(f"AVD name '{cleaned}' is reserved on Windows.")
    if not allow_protected and cleaned.casefold() in PROTECTED_AVD_NAMES_FOLDED:
        raise AvdSafetyError(
            f"AVD '{cleaned}' is protected and cannot be modified, started, or deleted by Farm."
        )
    return cleaned


def _validate_snapshot_name(name: str) -> str:
    raw = str(name or "")
    cleaned = raw.strip()
    if (
        not cleaned
        or raw.endswith((".", " "))
        or cleaned.endswith((".", " "))
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or not _VALID_NAME_RE.match(cleaned)
    ):
        raise ValueError(
            f"Snapshot name '{cleaned}' must start with an alphanumeric character and use only "
            "letters, digits, '.', '_', or '-' (max 64 characters), without trailing '.' or space."
        )
    if cleaned.split(".", 1)[0].upper() in _RESERVED_WIN_NAMES:
        raise ValueError(f"Snapshot name '{cleaned}' is reserved on Windows.")
    return cleaned


def validate_emulator_port(port: int) -> int:
    """Validate an emulator console port (even integer within 5554..5682)."""
    try:
        value = int(port)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Emulator port must be an integer, got {port!r}.") from exc
    if value < MIN_EMULATOR_PORT or value > MAX_EMULATOR_PORT:
        raise ValueError(
            f"Emulator port {value} must be between {MIN_EMULATOR_PORT} and {MAX_EMULATOR_PORT}."
        )
    if value % 2 != 0:
        raise ValueError(f"Emulator console port {value} must be even (adb uses port + 1).")
    return value


def discover_host_avd_home() -> Path:
    """Return the user's default host AVD directory (never mutated by Farm)."""
    env_home = os.environ.get("ANDROID_EMULATOR_HOME", "").strip()
    if env_home:
        return (Path(env_home) / "avd").resolve(strict=False)
    user_profile = os.environ.get("USERPROFILE", "").strip()
    if user_profile:
        return (Path(user_profile) / ".android" / "avd").resolve(strict=False)
    return (Path.home() / ".android" / "avd").resolve(strict=False)


def _is_within(candidate: Path, root: Path) -> bool:
    cand = candidate.resolve(strict=False)
    base = root.resolve(strict=False)
    try:
        cand.relative_to(base)
        return True
    except ValueError:
        return False


def _ensure_isolated_avd_home(
    avd_home: str | Path,
    *,
    host_avd_home: str | Path | None = None,
) -> Path:
    if avd_home is None or not str(avd_home).strip():
        raise AvdSafetyError("An explicit isolated avd_home directory is required.")
    resolved = Path(avd_home).expanduser().resolve(strict=False)
    host_resolved = (
        Path(host_avd_home).expanduser().resolve(strict=False)
        if host_avd_home is not None
        else discover_host_avd_home()
    )
    if _is_within(resolved, host_resolved) or _is_within(host_resolved, resolved):
        raise AvdSafetyError(
            f"Refusing to mutate avd_home '{resolved}' because it overlaps host AVD directory "
            f"'{host_resolved}'."
        )
    return resolved


def _is_reparse_point(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    if callable(is_junction):
        try:
            if is_junction():
                return True
        except OSError:
            pass
    if os.name == "nt":
        try:
            st = os.lstat(path)
            return bool(getattr(st, "st_file_attributes", 0) & 0x0400)
        except OSError:
            return False
    return False


def _resolve_contained_child(base_dir: Path, child_name: str) -> Path:
    base_resolved = base_dir.resolve(strict=False)
    candidate = base_resolved / child_name
    if _is_reparse_point(candidate):
        raise AvdSafetyError(f"Path '{candidate}' is a symlink or junction and is disallowed inside avd_home.")
    resolved = candidate.resolve(strict=False)
    if resolved == base_resolved or not _is_within(resolved, base_resolved):
        raise AvdSafetyError(f"Path '{child_name}' escapes avd_home '{base_resolved}'.")
    return resolved


def _parse_kv_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.is_file():
        return data
    text = path.read_text(encoding="utf-8", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", ";")) or "=" not in line:
            continue
        key, value = line.split("=", 1)
        data[key.strip()] = value.strip()
    return data


def _format_kv_file(pairs: list[tuple[str, str]]) -> str:
    lines: list[str] = []
    for k, v in pairs:
        ks = str(k)
        vs = str(v)
        if any(ch in ks for ch in ("\r", "\n", "\x00", "=")):
            raise ValueError(f"Invalid INI key {ks!r}: control characters and '=' are disallowed.")
        if any(ch in vs for ch in ("\r", "\n", "\x00")):
            raise ValueError(f"INI value for '{ks}' must not contain control characters (CR, LF, or NUL).")
        lines.append(f"{ks}={vs}")
    return "\n".join(lines) + "\n"


def _run_subprocess(
    command: list[str],
    *,
    timeout: float = 15.0,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        check=False,
    )


def _candidate_sdk_roots(sdk_root: str | Path | None = None) -> list[Path]:
    candidates: list[Path] = []
    if sdk_root:
        candidates.append(Path(sdk_root).expanduser())
    for env_key in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(Path(val).expanduser())
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app_data:
        candidates.append(Path(local_app_data) / "Android" / "Sdk")
    home = Path.home()
    candidates.extend([
        home / "AppData" / "Local" / "Android" / "Sdk",
        home / "Android" / "Sdk",
        home / "Library" / "Android" / "sdk",
    ])
    seen: set[str] = set()
    unique: list[Path] = []
    for cand in candidates:
        key = str(cand.resolve(strict=False)).casefold()
        if key not in seen:
            seen.add(key)
            unique.append(cand)
    return unique


def _find_avdmanager(sdk_path: Path) -> Path | None:
    names = ("avdmanager.bat", "avdmanager") if os.name == "nt" else ("avdmanager",)
    search_dirs: list[Path] = []
    cmdline_tools = sdk_path / "cmdline-tools"
    if cmdline_tools.is_dir():
        latest = cmdline_tools / "latest" / "bin"
        if latest.is_dir():
            search_dirs.append(latest)
        for child in sorted(cmdline_tools.iterdir(), reverse=True):
            bin_dir = child / "bin"
            if child.is_dir() and bin_dir != latest and bin_dir.is_dir():
                search_dirs.append(bin_dir)
    tools_bin = sdk_path / "tools" / "bin"
    if tools_bin.is_dir():
        search_dirs.append(tools_bin)
    for directory in search_dirs:
        for name in names:
            cand = directory / name
            if cand.is_file():
                return cand
    for name in names:
        which_hit = shutil.which(name)
        if which_hit:
            return Path(which_hit)
    return None


def _resolve_sdk_path(sdk_root: str | Path | None = None) -> Path | None:
    for cand in _candidate_sdk_roots(sdk_root):
        if cand.is_dir():
            return cand.resolve(strict=False)
    return None


def _tool_paths(sdk_path: Path | None) -> tuple[Path | None, Path | None, Path | None]:
    emu_name = "emulator.exe" if os.name == "nt" else "emulator"
    adb_name = "adb.exe" if os.name == "nt" else "adb"
    emulator_path: Path | None = None
    adb_path: Path | None = None
    avdmanager_path: Path | None = None
    if sdk_path is not None:
        emu_cand = sdk_path / "emulator" / emu_name
        if emu_cand.is_file():
            emulator_path = emu_cand
        adb_cand = sdk_path / "platform-tools" / adb_name
        if adb_cand.is_file():
            adb_path = adb_cand
        avdmanager_path = _find_avdmanager(sdk_path)
    if emulator_path is None:
        hit = shutil.which(emu_name) or shutil.which("emulator")
        if hit:
            emulator_path = Path(hit)
    if adb_path is None:
        hit = shutil.which(adb_name) or shutil.which("adb")
        if hit:
            adb_path = Path(hit)
    return emulator_path, adb_path, avdmanager_path


def _parse_emulator_version(output: str) -> tuple[str, str]:
    ver_match = _EMU_VERSION_RE.search(output or "")
    build_match = _EMU_BUILD_RE.search(output or "")
    return (
        ver_match.group(1) if ver_match else "",
        build_match.group(1) if build_match else "",
    )


def _parse_adb_version(output: str) -> str:
    match = _ADB_VERSION_RE.search(output or "")
    return match.group(1) if match else ""


def _parse_accel_check(output: str, returncode: int) -> dict[str, Any]:
    text = (output or "").strip()
    low = text.casefold()
    explicitly_unusable = (
        "unusable" in low
        or "not usable" in low
        or "not installed" in low
        or "no acceleration" in low
        or "cannot be used" in low
    )
    usable = (not explicitly_unusable) and (
        ("whpx" in low and "is installed and usable" in low)
        or ("kvm" in low and "can be used" in low)
        or ("haxm" in low and "is installed and usable" in low)
        or ("hypervisor.framework" in low and "installed and usable" in low)
        or (returncode == 0 and "usable" in low)
    )
    accelerator = ""
    for label in ("WHPX", "KVM", "HAXM", "Hypervisor.Framework", "AEHD"):
        if label.casefold() in low:
            accelerator = label
            break
    hyperv_warning = "disable hyper-v" in low
    return {
        "checked": True,
        "usable": bool(usable),
        "accelerator": accelerator,
        "hyperv_warning": hyperv_warning,
        "returncode": returncode,
        "summary": " ".join(line.strip() for line in text.splitlines() if line.strip())[:400],
    }


def list_system_images(sdk_root: str | Path | None = None) -> list[dict[str, Any]]:
    """Discover installed Android system images under ``system-images/<api>/<tag>/<abi>``."""
    sdk_path = _resolve_sdk_path(sdk_root)
    if sdk_path is None:
        return []
    images_root = sdk_path / "system-images"
    if not images_root.is_dir():
        return []

    found: list[dict[str, Any]] = []
    for api_dir in sorted(images_root.iterdir()):
        if not api_dir.is_dir():
            continue
        for tag_dir in sorted(api_dir.iterdir()):
            if not tag_dir.is_dir():
                continue
            for abi_dir in sorted(tag_dir.iterdir()):
                if not abi_dir.is_dir():
                    continue
                sys_img = abi_dir / "system.img"
                props_file = abi_dir / "source.properties"
                if not sys_img.is_file() and not props_file.is_file():
                    continue
                props = _parse_kv_file(props_file)
                target = api_dir.name
                tag = props.get("SystemImage.TagId") or tag_dir.name
                abi = props.get("SystemImage.Abi") or abi_dir.name
                api_raw = props.get("AndroidVersion.ApiLevel") or ""
                if not api_raw and target.startswith("android-"):
                    api_raw = target.split("-", 1)[1]
                api_level: int | None = int(api_raw) if api_raw.isdigit() else None
                rel_parts = ("system-images", target, tag_dir.name, abi_dir.name)
                sysdir = os.sep.join(rel_parts) + os.sep
                package_id = f"system-images;{target};{tag_dir.name};{abi_dir.name}"
                found.append({
                    "id": package_id,
                    "target": target,
                    "api_level": api_level,
                    "tag": tag,
                    "tag_display": props.get("SystemImage.TagDisplay") or tag,
                    "abi": abi,
                    "vendor_display": props.get("Addon.VendorDisplay") or "",
                    "revision": props.get("Pkg.Revision") or "",
                    "description": props.get("Pkg.Desc") or "",
                    "gpu_support": props.get("SystemImage.GpuSupport", "").casefold() == "true",
                    "has_system_img": sys_img.is_file(),
                    "sysdir": sysdir,
                    "path": str(abi_dir.resolve(strict=False)),
                })
    return found


def discover_sdk(
    sdk_root: str | Path | None = None,
    *,
    probe_tools: bool = True,
    probe_accel: bool = False,
) -> dict[str, Any]:
    """Locate the Android SDK, emulator, adb, optional avdmanager, and system images."""
    errors: list[str] = []
    sdk_path = _resolve_sdk_path(sdk_root)
    emulator_path, adb_path, avdmanager_path = _tool_paths(sdk_path)

    emulator_version = ""
    emulator_build_id = ""
    adb_version = ""
    accel: dict[str, Any] = {"checked": False, "usable": None, "accelerator": "", "summary": ""}

    if probe_tools and emulator_path is not None:
        try:
            proc = _run_subprocess([str(emulator_path), "-version"], timeout=15.0)
            combined = f"{proc.stdout}\n{proc.stderr}"
            emulator_version, emulator_build_id = _parse_emulator_version(combined)
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"Could not query emulator version: {exc}")

    if probe_tools and adb_path is not None:
        try:
            proc = _run_subprocess([str(adb_path), "version"], timeout=10.0)
            adb_version = _parse_adb_version(f"{proc.stdout}\n{proc.stderr}")
        except (OSError, subprocess.SubprocessError) as exc:
            errors.append(f"Could not query adb version: {exc}")

    if probe_accel and emulator_path is not None:
        try:
            proc = _run_subprocess([str(emulator_path), "-accel-check"], timeout=15.0)
            accel = _parse_accel_check(f"{proc.stdout}\n{proc.stderr}", proc.returncode)
        except (OSError, subprocess.SubprocessError) as exc:
            accel = {"checked": True, "usable": False, "accelerator": "", "summary": str(exc)}
            errors.append(f"Could not run emulator acceleration check: {exc}")

    images = list_system_images(sdk_root=sdk_path) if sdk_path is not None else []
    if sdk_path is None:
        errors.append("Android SDK directory was not found.")
    if emulator_path is None:
        errors.append("Android emulator executable was not found.")
    if adb_path is None:
        errors.append("Android adb executable was not found.")

    return {
        "found": sdk_path is not None,
        "sdk_root": str(sdk_path) if sdk_path is not None else "",
        "emulator_path": str(emulator_path) if emulator_path is not None else "",
        "emulator_available": emulator_path is not None,
        "emulator_version": emulator_version,
        "emulator_build_id": emulator_build_id,
        "adb_path": str(adb_path) if adb_path is not None else "",
        "adb_available": adb_path is not None,
        "adb_version": adb_version,
        "avdmanager_path": str(avdmanager_path) if avdmanager_path is not None else "",
        "avdmanager_available": avdmanager_path is not None,
        "system_images": images,
        "system_image_count": len(images),
        "host_avd_home": str(discover_host_avd_home()),
        "acceleration": accel,
        "errors": errors,
    }


def _parse_single_avd_ini(ini_path: Path, *, isolated: bool, source: str) -> dict[str, Any]:
    name = ini_path.stem
    ini_data = _parse_kv_file(ini_path)
    raw_dir = ini_data.get("path") or ""
    avd_dir = Path(raw_dir) if raw_dir else (ini_path.parent / f"{name}.avd")
    config = _parse_kv_file(avd_dir / "config.ini")
    marker_path = avd_dir / FARM_MARKER_FILENAME
    managed_marker: dict[str, Any] = {}
    if marker_path.is_file():
        try:
            loaded = json.loads(marker_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                managed_marker = loaded
        except (OSError, json.JSONDecodeError):
            managed_marker = {}

    is_named_protected = name.casefold() in PROTECTED_AVD_NAMES_FOLDED
    is_protected = (not isolated) or is_named_protected
    protected_reason = ""
    if is_named_protected:
        protected_reason = "Named host AVD is explicitly protected."
    elif not isolated:
        protected_reason = "Host AVDs outside Farm avd_home are read-only."

    ram_raw = config.get("hw.ramSize", "")
    ram_mb = _parse_ram_mb(ram_raw)
    return {
        "name": name,
        "display_name": config.get("avd.ini.displayname") or name,
        "target": ini_data.get("target") or "",
        "abi": config.get("abi.type") or config.get("hw.cpu.arch") or "",
        "tag": config.get("tag.id") or "",
        "tag_display": config.get("tag.display") or "",
        "playstore_enabled": config.get("PlayStore.enabled", "").casefold() == "true",
        "system_image_dir": config.get("image.sysdir.1") or "",
        "ram_raw": ram_raw,
        "ram_mb": ram_mb,
        "cpu_cores": int(config["hw.cpu.ncore"]) if config.get("hw.cpu.ncore", "").isdigit() else None,
        "lcd_width": int(config["hw.lcd.width"]) if config.get("hw.lcd.width", "").isdigit() else None,
        "lcd_height": int(config["hw.lcd.height"]) if config.get("hw.lcd.height", "").isdigit() else None,
        "lcd_density": int(config["hw.lcd.density"]) if config.get("hw.lcd.density", "").isdigit() else None,
        "data_partition_size": config.get("disk.dataPartition.size") or "",
        "gpu_mode": config.get("hw.gpu.mode") or "",
        "snapshot_present": config.get("snapshot.present", "").casefold() == "yes",
        "ini_path": str(ini_path.resolve(strict=False)),
        "avd_dir": str(avd_dir.resolve(strict=False)),
        "avd_home": str(ini_path.parent.resolve(strict=False)),
        "config_present": (avd_dir / "config.ini").is_file(),
        "farm_managed": bool(managed_marker),
        "isolated": bool(isolated and not is_named_protected),
        "protected": is_protected,
        "protected_reason": protected_reason,
        "source": source,
        "environment_kind": "virtual",
    }


def _parse_ram_mb(raw: str) -> int | None:
    match = _RAM_UNIT_RE.match(str(raw or ""))
    if not match:
        return None
    amount = int(match.group(1))
    unit = match.group(2).upper()
    if unit == "G":
        return amount * 1024
    if unit == "K":
        return max(1, amount // 1024)
    return amount


def discover_extra_farm_avd_homes(
    extra_avd_homes: list[str | Path] | tuple[str | Path, ...] | None = None,
    *,
    registry_path: str | Path | None = None,
    host_avd_home: str | Path | None = None,
) -> list[Path]:
    """Return validated, non-host extra isolated Farm AVD root directories.

    Reads explicit ``extra_avd_homes``, the ``PUMA_FARM_AVD_DIRS`` environment
    variable (delimited by ``os.pathsep``), and an optional JSON registry file
    containing either a list of directory paths or ``{"roots": [...]}``.
    """
    host_dir = (
        Path(host_avd_home).expanduser().resolve(strict=False)
        if host_avd_home is not None
        else discover_host_avd_home()
    )
    raw_items: list[str | Path] = []
    if extra_avd_homes:
        raw_items.extend(extra_avd_homes)
    env_dirs = os.environ.get("PUMA_FARM_AVD_DIRS", "").strip()
    if env_dirs:
        raw_items.extend(part.strip() for part in env_dirs.split(os.pathsep) if part.strip())
    if registry_path is not None:
        reg_file = Path(registry_path).expanduser().resolve(strict=False)
        if reg_file.is_file():
            try:
                loaded = json.loads(reg_file.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    raw_items.extend(str(p).strip() for p in loaded if str(p).strip())
                elif isinstance(loaded, dict) and isinstance(loaded.get("roots"), list):
                    raw_items.extend(str(p).strip() for p in loaded["roots"] if str(p).strip())
            except (OSError, json.JSONDecodeError):
                pass

    resolved_roots: list[Path] = []
    seen: set[str] = set()
    for item in raw_items:
        text = str(item or "").strip()
        if not text:
            continue
        root = Path(text).expanduser().resolve(strict=False)
        key = str(root).casefold()
        if key in seen:
            continue
        if _is_within(root, host_dir) or _is_within(host_dir, root):
            continue
        seen.add(key)
        resolved_roots.append(root)
    return resolved_roots


def _probe_live_avd_ports_from_adb(timeout_s: float = 1.5) -> dict[str, tuple[int, str]]:
    """Best-effort, fast non-blocking map of folded AVD name -> (port, serial) from ADB."""
    _, adb_path, _ = _tool_paths(_resolve_sdk_path())
    if adb_path is None:
        return {}
    mapping: dict[str, tuple[int, str]] = {}
    try:
        proc = _run_subprocess([str(adb_path), "devices"], timeout=timeout_s)
    except (OSError, subprocess.SubprocessError):
        return {}
    if proc.returncode != 0:
        return {}
    emu_serials: list[tuple[int, str]] = []
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device" and parts[0].startswith("emulator-"):
            raw_port = parts[0].split("-", 1)[1]
            if raw_port.isdigit():
                emu_serials.append((int(raw_port), parts[0]))
    for port, serial in emu_serials:
        try:
            name_proc = _run_subprocess(
                build_adb_command(["emu", "avd", "name"], serial=serial, adb_path=adb_path),
                timeout=timeout_s,
            )
            if name_proc.returncode == 0:
                avd_name = next(
                    (ln.strip() for ln in name_proc.stdout.splitlines() if ln.strip() and ln.strip() != "OK"),
                    "",
                )
                if avd_name:
                    mapping[avd_name.casefold()] = (port, serial)
        except (OSError, subprocess.SubprocessError):
            continue
    return mapping


def _enrich_avd_live_state(entry: dict[str, Any], adb_live_map: dict[str, tuple[int, str]]) -> dict[str, Any]:
    running = False
    live_port: int | None = None
    live_serial = ""
    avd_name_folded = str(entry.get("name") or "").casefold()
    avd_dir = Path(str(entry.get("avd_dir") or ""))
    if avd_dir.is_dir() and not _is_reparse_point(avd_dir):
        for cand in sorted(avd_dir.glob("puma_emulator_*.pid.json")):
            match = _PID_FILE_RE.fullmatch(cand.name)
            if not match or _is_reparse_point(cand) or not cand.is_file():
                continue
            file_port = int(match.group(1))
            try:
                data = json.loads(cand.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            rec_name = str(data.get("name") or "").strip()
            if rec_name.casefold() != avd_name_folded:
                continue
            try:
                rec_port = validate_emulator_port(data.get("port"))
                rec_pid = int(data.get("pid") or 0)
            except (TypeError, ValueError):
                continue
            if rec_port == file_port and rec_pid > 0 and _pid_is_alive(rec_pid):
                running = True
                live_port = rec_port
                live_serial = f"emulator-{rec_port}"
                break
    if not running and avd_name_folded in adb_live_map:
        live_port, live_serial = adb_live_map[avd_name_folded]
        running = True
    entry["running"] = running
    entry["state"] = "running" if running else "stopped"
    entry["port"] = live_port
    entry["serial"] = live_serial
    return entry


def list_avds(
    avd_home: str | Path | None = None,
    *,
    include_host: bool = True,
    host_avd_home: str | Path | None = None,
    extra_avd_homes: list[str | Path] | tuple[str | Path, ...] | None = None,
    registry_path: str | Path | None = None,
    probe_live: bool = True,
) -> list[dict[str, Any]]:
    """List isolated Farm AVDs (default and extra roots) and optionally read-only host AVDs."""
    results: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    host_dir = (
        Path(host_avd_home).expanduser().resolve(strict=False)
        if host_avd_home is not None
        else discover_host_avd_home()
    )

    if avd_home is not None and str(avd_home).strip():
        farm_dir = Path(avd_home).expanduser().resolve(strict=False)
        overlaps_host = _is_within(farm_dir, host_dir) or _is_within(host_dir, farm_dir)
        if farm_dir.is_dir():
            for ini_path in sorted(farm_dir.glob("*.ini")):
                if not ini_path.is_file():
                    continue
                key = str(ini_path.resolve(strict=False)).casefold()
                seen_paths.add(key)
                results.append(
                    _parse_single_avd_ini(
                        ini_path,
                        isolated=not overlaps_host,
                        source="host" if overlaps_host else "farm",
                    )
                )

    for extra_dir in discover_extra_farm_avd_homes(
        extra_avd_homes,
        registry_path=registry_path,
        host_avd_home=host_dir,
    ):
        if not extra_dir.is_dir():
            continue
        for ini_path in sorted(extra_dir.glob("*.ini")):
            if not ini_path.is_file():
                continue
            key = str(ini_path.resolve(strict=False)).casefold()
            if key in seen_paths:
                continue
            seen_paths.add(key)
            results.append(_parse_single_avd_ini(ini_path, isolated=True, source="farm_extra"))

    if include_host and host_dir.is_dir():
        for ini_path in sorted(host_dir.glob("*.ini")):
            if not ini_path.is_file():
                continue
            key = str(ini_path.resolve(strict=False)).casefold()
            if key in seen_paths:
                continue
            seen_paths.add(key)
            results.append(_parse_single_avd_ini(ini_path, isolated=False, source="host"))

    adb_live_map = _probe_live_avd_ports_from_adb() if (probe_live and results) else {}
    for entry in results:
        _enrich_avd_live_state(entry, adb_live_map)

    return results


def resolve_farm_avd_home(
    name: str,
    default_avd_home: str | Path,
    *,
    extra_avd_homes: list[str | Path] | tuple[str | Path, ...] | None = None,
    registry_path: str | Path | None = None,
    host_avd_home: str | Path | None = None,
) -> Path:
    """Resolve the isolated AVD root containing disposable AVD ``name``."""
    safe_name = _validate_avd_name(name)
    default_dir = _ensure_isolated_avd_home(default_avd_home, host_avd_home=host_avd_home)
    if (default_dir / f"{safe_name}.ini").is_file():
        return default_dir
    for extra_dir in discover_extra_farm_avd_homes(
        extra_avd_homes,
        registry_path=registry_path,
        host_avd_home=host_avd_home,
    ):
        if (extra_dir / f"{safe_name}.ini").is_file():
            return _ensure_isolated_avd_home(extra_dir, host_avd_home=host_avd_home)
    return default_dir


def _resolve_system_image(
    system_image: str | dict[str, Any],
    *,
    sdk_root: str | Path | None = None,
) -> dict[str, Any]:
    images = list_system_images(sdk_root=sdk_root)
    if isinstance(system_image, dict):
        wanted = str(system_image.get("id") or system_image.get("sysdir") or "").strip()
    else:
        wanted = str(system_image or "").strip()
    if not wanted:
        raise ValueError("system_image is required.")

    normalised = wanted.replace("\\", "/").strip("/")
    parts_semi = [p for p in wanted.split(";") if p]
    parts_slash = [p for p in normalised.split("/") if p]
    if len(parts_slash) == 3 and parts_slash[0] != "system-images":
        normalised_with_prefix = "system-images/" + normalised
    else:
        normalised_with_prefix = normalised

    for img in images:
        img_sysdir = img["sysdir"].replace("\\", "/").strip("/")
        if (
            wanted == img["id"]
            or normalised_with_prefix.casefold() == img_sysdir.casefold()
            or (len(parts_semi) == 4 and ";".join(parts_semi).casefold() == img["id"].casefold())
            or (len(parts_semi) == 3 and f"system-images;{wanted}".casefold() == img["id"].casefold())
        ):
            if not img["has_system_img"]:
                raise AvdError(f"System image '{img['id']}' is missing system.img.")
            return img

    available = ", ".join(img["id"] for img in images) or "none"
    raise ValueError(
        f"System image '{wanted}' was not found in the Android SDK. Installed images: {available}."
    )


def create_disposable_avd(
    name: str,
    system_image: str | dict[str, Any],
    avd_home: str | Path,
    *,
    display_name: str = "",
    ram_mb: int = 2048,
    cpu_cores: int = 4,
    data_partition_size: str = "2G",
    sdcard_size: str = "512M",
    lcd_width: int = 1080,
    lcd_height: int = 2400,
    lcd_density: int = 420,
    gpu_mode: str = "swiftshader_indirect",
    heap_mb: int = 336,
    overwrite: bool = False,
    sdk_root: str | Path | None = None,
    host_avd_home: str | Path | None = None,
) -> dict[str, Any]:
    """Create a disposable AVD directly inside an isolated ``avd_home`` directory."""
    safe_name = _validate_avd_name(name)
    farm_dir = _ensure_isolated_avd_home(avd_home, host_avd_home=host_avd_home)
    host_dir = (
        Path(host_avd_home).expanduser().resolve(strict=False)
        if host_avd_home is not None
        else discover_host_avd_home()
    )
    if (host_dir / f"{safe_name}.ini").exists() or (host_dir / f"{safe_name}.avd").exists():
        raise AvdSafetyError(
            f"Refusing to create Farm AVD '{safe_name}' because it shadows an existing host AVD."
        )

    image = _resolve_system_image(system_image, sdk_root=sdk_root)
    if ram_mb < 512 or ram_mb > 32768:
        raise ValueError(f"ram_mb must be between 512 and 32768, got {ram_mb}.")
    if cpu_cores < 1 or cpu_cores > 16:
        raise ValueError(f"cpu_cores must be between 1 and 16, got {cpu_cores}.")

    ini_path = _resolve_contained_child(farm_dir, f"{safe_name}.ini")
    avd_dir = _resolve_contained_child(farm_dir, f"{safe_name}.avd")

    if (ini_path.exists() or avd_dir.exists()) and not overwrite:
        raise FileExistsError(
            f"Disposable AVD '{safe_name}' already exists in '{farm_dir}'. "
            "Pass overwrite=True to recreate it."
        )

    farm_dir.mkdir(parents=True, exist_ok=True)
    if overwrite and (ini_path.exists() or avd_dir.exists()):
        delete_disposable_avd(safe_name, farm_dir, host_avd_home=host_dir, force=False)

    avd_dir.mkdir(parents=True, exist_ok=True)
    rel_avd = f"avd{os.sep}{safe_name}.avd"
    ini_pairs = [
        ("avd.ini.encoding", "UTF-8"),
        ("path", str(avd_dir)),
        ("path.rel", rel_avd),
        ("target", str(image["target"])),
    ]
    ini_path.write_text(_format_kv_file(ini_pairs), encoding="utf-8")

    playstore = str(image["tag"]).casefold() == "google_apis_playstore"
    skin = f"{int(lcd_width)}x{int(lcd_height)}"
    config_pairs = [
        ("AvdId", safe_name),
        ("PlayStore.enabled", "true" if playstore else "false"),
        ("abi.type", str(image["abi"])),
        ("avd.ini.displayname", display_name.strip() or safe_name),
        ("avd.ini.encoding", "UTF-8"),
        ("disk.dataPartition.size", str(data_partition_size)),
        ("fastboot.forceColdBoot", "no"),
        ("hw.accelerometer", "yes"),
        ("hw.arc", "false"),
        ("hw.audioInput", "no"),
        ("hw.battery", "yes"),
        ("hw.camera.back", "none"),
        ("hw.camera.front", "none"),
        ("hw.cpu.arch", str(image["abi"])),
        ("hw.cpu.ncore", str(int(cpu_cores))),
        ("hw.dPad", "no"),
        ("hw.device.manufacturer", "Generic"),
        ("hw.device.name", "medium_phone"),
        ("hw.gps", "yes"),
        ("hw.gpu.enabled", "yes"),
        ("hw.gpu.mode", str(gpu_mode)),
        ("hw.keyboard", "yes"),
        ("hw.lcd.density", str(int(lcd_density))),
        ("hw.lcd.height", str(int(lcd_height))),
        ("hw.lcd.width", str(int(lcd_width))),
        ("hw.mainKeys", "no"),
        ("hw.ramSize", f"{int(ram_mb)}M"),
        ("hw.sdCard", "yes"),
        ("hw.sensors.orientation", "yes"),
        ("hw.sensors.proximity", "yes"),
        ("hw.trackBall", "no"),
        ("image.sysdir.1", str(image["sysdir"])),
        ("runtime.network.latency", "none"),
        ("runtime.network.speed", "full"),
        ("sdcard.size", str(sdcard_size)),
        ("showDeviceFrame", "no"),
        ("skin.name", skin),
        ("skin.path", skin),
        ("snapshot.present", "no"),
        ("tag.display", str(image["tag_display"])),
        ("tag.displaynames", str(image["tag_display"])),
        ("tag.id", str(image["tag"])),
        ("tag.ids", str(image["tag"])),
        ("vm.heapSize", str(int(heap_mb))),
    ]
    (avd_dir / "config.ini").write_text(_format_kv_file(config_pairs), encoding="utf-8")

    marker = {
        "managed_by": "puma_canvas.avd_manager",
        "name": safe_name,
        "system_image_id": image["id"],
        "system_image_sysdir": image["sysdir"],
        "created_at": _utc_now_iso(),
        "isolated": True,
        "environment_kind": "virtual",
    }
    (avd_dir / FARM_MARKER_FILENAME).write_text(json.dumps(marker, indent=2), encoding="utf-8")

    info = _parse_single_avd_ini(ini_path, isolated=True, source="farm")
    info["system_image_id"] = image["id"]
    return info


def assert_disposable_avd_target(
    name: str,
    *,
    action: str = "operation",
    disposable: bool = True,
    allow_non_disposable: bool = False,
) -> str:
    """Validate that an AVD target is disposable and never a protected host AVD.

    Protected AVDs such as ``Medium_Phone_API_35`` are always hard-refused inside
    disposable helper paths, regardless of ``allow_non_disposable``.
    """
    safe_name = _validate_avd_name(name, allow_protected=False)
    if not disposable and not allow_non_disposable:
        raise AvdSafetyError(
            f"Refusing {action} on non-disposable AVD '{safe_name}' without explicit authorisation."
        )
    return safe_name


def _should_omit_snapshot_save(
    *,
    disposable: bool,
    save_snapshot: bool | None,
    no_snapshot_save: bool | None,
) -> bool:
    if no_snapshot_save is not None:
        return bool(no_snapshot_save)
    if save_snapshot is False:
        return True
    if disposable and save_snapshot is not True:
        return True
    return False


_DISALLOWED_EXTRA_ARGS = frozenset({
    "-avd",
    "-port",
    "-ports",
    "-save-snapshot",
    "-snapshot",
    "-datadir",
    "-sysdir",
    "-system",
    "-data",
    "-cache",
    "-ramdisk",
    "-kernel",
    "-initdata",
    "-wipe-data",
    "-writable-system",
})


def _validate_extra_args(extra_args: list[str] | tuple[str, ...] | None) -> list[str]:
    validated: list[str] = []
    for raw in extra_args or ():
        arg = str(raw)
        if any(ch in arg for ch in ("\r", "\n", "\x00")):
            raise ValueError(f"Emulator extra_arg {arg!r} must not contain control characters.")
        flag = arg.strip().split("=", 1)[0].casefold()
        if flag in _DISALLOWED_EXTRA_ARGS:
            raise AvdSafetyError(
                f"Emulator extra_arg '{flag}' is reserved and cannot be overridden via extra_args."
            )
        validated.append(arg)
    return validated


def build_start_command(
    name: str,
    *,
    port: int = DEFAULT_EMULATOR_PORT,
    headless: bool = True,
    gpu_mode: str = "swiftshader_indirect",
    no_snapshot_load: bool = True,
    disposable: bool = False,
    save_snapshot: bool | None = None,
    no_snapshot_save: bool | None = None,
    writable_system: bool = False,
    emulator_path: str | Path | None = None,
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """Construct the ``emulator`` command list for launching a disposable AVD.

    Always appends ``-no-snapshot-save`` by default when ``disposable=True`` or
    ``save_snapshot=False`` so laboratory baselines are not mutated on exit.
    """
    safe_name = _validate_avd_name(name)
    valid_port = validate_emulator_port(port)
    clean_gpu = str(gpu_mode or "swiftshader_indirect")
    if any(ch in clean_gpu for ch in ("\r", "\n", "\x00")):
        raise ValueError("gpu_mode must not contain control characters.")
    exe = str(emulator_path) if emulator_path else "emulator"
    extra_list = _validate_extra_args(extra_args)
    cmd = [
        exe,
        "-avd",
        safe_name,
        "-port",
        str(valid_port),
        "-no-audio",
        "-no-boot-anim",
        "-gpu",
        clean_gpu,
    ]
    if headless:
        cmd.append("-no-window")
    if no_snapshot_load:
        cmd.append("-no-snapshot-load")
    if _should_omit_snapshot_save(
        disposable=disposable,
        save_snapshot=save_snapshot,
        no_snapshot_save=no_snapshot_save,
    ) and "-no-snapshot-save" not in extra_list:
        cmd.append("-no-snapshot-save")
    if writable_system:
        cmd.append("-writable-system")
    if extra_list:
        cmd.extend(extra_list)
    return cmd


def build_disposable_start_command(
    name: str,
    *,
    port: int = DEFAULT_EMULATOR_PORT,
    headless: bool = True,
    gpu_mode: str = "swiftshader_indirect",
    no_snapshot_load: bool = True,
    save_snapshot: bool | None = False,
    no_snapshot_save: bool | None = None,
    writable_system: bool = False,
    emulator_path: str | Path | None = None,
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> list[str]:
    """Build a launch command for a disposable Farm AVD with ``-no-snapshot-save`` enabled."""
    safe_name = assert_disposable_avd_target(name, action="disposable launch", disposable=True)
    return build_start_command(
        safe_name,
        port=port,
        headless=headless,
        gpu_mode=gpu_mode,
        no_snapshot_load=no_snapshot_load,
        disposable=True,
        save_snapshot=save_snapshot,
        no_snapshot_save=no_snapshot_save,
        writable_system=writable_system,
        emulator_path=emulator_path,
        extra_args=extra_args,
    )


def build_adb_command(
    args: list[str] | tuple[str, ...],
    *,
    port: int | None = None,
    serial: str | None = None,
    adb_path: str | Path | None = None,
) -> list[str]:
    """Construct an ``adb`` command list scoped to an emulator serial or port."""
    exe = str(adb_path) if adb_path else "adb"
    cmd = [exe]
    target_serial = str(serial or "").strip()
    if not target_serial and port is not None:
        target_serial = f"emulator-{validate_emulator_port(port)}"
    if target_serial:
        cmd.extend(["-s", target_serial])
    cmd.extend(str(a) for a in args)
    return cmd


def build_stop_command(
    port: int = DEFAULT_EMULATOR_PORT,
    *,
    adb_path: str | Path | None = None,
) -> list[str]:
    """Construct the ``adb emu kill`` command list."""
    return build_adb_command(["emu", "kill"], port=port, adb_path=adb_path)


def build_snapshot_command(
    action: str,
    name: str = "",
    *,
    port: int = DEFAULT_EMULATOR_PORT,
    adb_path: str | Path | None = None,
    avd_name: str = "",
    disposable: bool | None = None,
    authorised: bool = False,
) -> list[str]:
    """Construct an ``adb emu avd snapshot <action>`` command list.

    Refuses mutating snapshot actions against protected AVDs (including
    ``Medium_Phone_API_35``) or non-disposable targets without explicit authorisation.
    """
    act = str(action or "").strip().lower()
    if act == "list":
        return build_adb_command(["emu", "avd", "snapshot", "list"], port=port, adb_path=adb_path)
    if act in {"save", "load", "delete"}:
        if avd_name:
            assert_disposable_avd_target(
                avd_name,
                action=f"snapshot {act}",
                disposable=disposable is not False,
                allow_non_disposable=authorised,
            )
        elif disposable is not True and not authorised:
            raise AvdSafetyError(
                f"Refusing snapshot {act} without a validated avd_name or explicit authorisation "
                "(pass avd_name, disposable=True, or authorised=True)."
            )
        snap = _validate_snapshot_name(name)
        return build_adb_command(
            ["emu", "avd", "snapshot", act, snap],
            port=port,
            adb_path=adb_path,
        )
    raise ValueError(f"Unsupported snapshot action '{action}'. Choose list, save, load, or delete.")


def _diagnose_emulator_error(log_text: str) -> dict[str, Any]:
    low = (log_text or "").casefold()
    category = "unknown"
    hint = "Inspect the emulator log excerpt for details."
    if any(tok in low for tok in ("whpx", "hyper-v", "haxm", "virtualization", "vt-x", "svm", "aehd", "kvm")):
        if any(tok in low for tok in ("failed", "error", "cannot", "not supported", "disabled", "unavailable", "no acceleration")):
            category = "virtualisation"
            hint = (
                "Host virtualisation acceleration (WHPX/Hyper-V/KVM) reported an error. "
                "Verify Windows Hypervisor Platform is enabled and no conflicting hypervisor blocks WHPX."
            )
    if category == "unknown" and any(tok in low for tok in ("cannot allocate memory", "out of memory", "not enough memory", "paging file")):
        category = "memory"
        hint = "The host ran out of available RAM or paging space while starting the emulator."
    if category == "unknown" and ("lock" in low and "already running" in low or "multiple emulators" in low):
        category = "avd_locked"
        hint = "Another emulator process holds a lock on this AVD directory."
    if category == "unknown" and any(tok in low for tok in ("vulkan", "egl", "swiftshader", "gfxstream", "gpu")):
        if any(tok in low for tok in ("error", "failed", "fatal")):
            category = "graphics"
            hint = "The graphics backend failed to initialise. Try gpu_mode='swiftshader_indirect'."
    return {"category": category, "hint": hint}


def _tail_text(path: Path, max_chars: int = 3000) -> str:
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if len(text) <= max_chars:
        return text
    return text[-max_chars:]


def _pid_is_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong(0)
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok) and exit_code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _serial_online_set(adb_path: Path) -> set[str]:
    proc = _run_subprocess([str(adb_path), "devices"], timeout=10.0)
    online: set[str] = set()
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2 and parts[1] == "device":
            online.add(parts[0])
    return online


def _serial_present_set(adb_path: Path) -> set[str]:
    proc = _run_subprocess([str(adb_path), "devices"], timeout=10.0)
    present: set[str] = set()
    for line in proc.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            present.add(parts[0])
    return present


def start_avd(
    name: str,
    avd_home: str | Path,
    *,
    port: int = DEFAULT_EMULATOR_PORT,
    headless: bool = True,
    timeout_s: float = 180.0,
    gpu_mode: str = "swiftshader_indirect",
    no_snapshot_load: bool = True,
    disposable: bool = True,
    save_snapshot: bool | None = None,
    no_snapshot_save: bool | None = None,
    writable_system: bool = False,
    min_free_ram_mb: int | None = None,
    sdk_root: str | Path | None = None,
    host_avd_home: str | Path | None = None,
    log_path: str | Path | None = None,
    extra_args: list[str] | tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Launch a disposable AVD with isolated ``ANDROID_AVD_HOME`` and wait for boot."""
    safe_name = assert_disposable_avd_target(
        name,
        action="launch",
        disposable=disposable,
        allow_non_disposable=False,
    )
    valid_port = validate_emulator_port(port)
    farm_dir = _ensure_isolated_avd_home(avd_home, host_avd_home=host_avd_home)
    ini_path = _resolve_contained_child(farm_dir, f"{safe_name}.ini")
    avd_dir = _resolve_contained_child(farm_dir, f"{safe_name}.avd")
    if not ini_path.is_file() or not (avd_dir / "config.ini").is_file():
        raise FileNotFoundError(
            f"Disposable AVD '{safe_name}' does not exist in isolated avd_home '{farm_dir}'."
        )

    sdk_path = _resolve_sdk_path(sdk_root)
    emulator_path, adb_path, _ = _tool_paths(sdk_path)
    if emulator_path is None:
        raise AvdError("Android emulator executable was not found.")
    if adb_path is None:
        raise AvdError("Android adb executable was not found.")

    if min_free_ram_mb is not None:
        resources = get_host_resources()
        avail = resources.get("available_ram_mb")
        if avail is not None and avail < min_free_ram_mb:
            raise AvdStartError(
                f"Insufficient available host RAM ({avail} MB free; minimum required {min_free_ram_mb} MB).",
                diagnosis={
                    "category": "memory",
                    "hint": "Close unused applications or reduce concurrent AVDs before starting another emulator.",
                },
            )

    serial = f"emulator-{valid_port}"
    if serial in _serial_present_set(adb_path):
        raise AvdStartError(
            f"Port {valid_port} is already occupied by running device '{serial}'.",
            diagnosis={"category": "port_in_use", "hint": "Choose another even emulator port or stop the running instance."},
        )

    actual_log_path = (
        Path(log_path).expanduser().resolve(strict=False)
        if log_path is not None
        else (avd_dir / f"emulator-{valid_port}.log")
    )
    actual_log_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = build_start_command(
        safe_name,
        port=valid_port,
        headless=headless,
        gpu_mode=gpu_mode,
        no_snapshot_load=no_snapshot_load,
        disposable=disposable,
        save_snapshot=save_snapshot,
        no_snapshot_save=no_snapshot_save,
        writable_system=writable_system,
        emulator_path=emulator_path,
        extra_args=extra_args,
    )
    env = os.environ.copy()
    env["ANDROID_AVD_HOME"] = str(farm_dir)
    if sdk_path is not None:
        env["ANDROID_SDK_ROOT"] = str(sdk_path)
        env["ANDROID_HOME"] = str(sdk_path)

    started_at = time.monotonic()
    deadline = started_at + float(timeout_s)
    log_handle = actual_log_path.open("w", encoding="utf-8", errors="replace")
    creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(farm_dir),
            creationflags=creationflags,
        )
    except OSError as exc:
        log_handle.close()
        raise AvdStartError(f"Failed to launch emulator executable: {exc}", log_path=str(actual_log_path)) from exc

    pid_file = avd_dir / f"puma_emulator_{valid_port}.pid.json"
    pid_payload = {
        "name": safe_name,
        "port": valid_port,
        "serial": serial,
        "pid": proc.pid,
        "avd_home": str(farm_dir),
        "log_path": str(actual_log_path),
        "started_at": _utc_now_iso(),
    }
    pid_file.write_text(json.dumps(pid_payload, indent=2), encoding="utf-8")

    cleaned_up = False
    try:
        device_online = False
        boot_completed = False
        while time.monotonic() < deadline:
            exit_code = proc.poll()
            if exit_code is not None:
                log_handle.flush()
                log_handle.close()
                excerpt = _tail_text(actual_log_path)
                diagnosis = _diagnose_emulator_error(excerpt)
                pid_file.unlink(missing_ok=True)
                cleaned_up = True
                raise AvdStartError(
                    f"Emulator exited early with code {exit_code} ({diagnosis['category']}). {diagnosis['hint']}",
                    diagnosis=diagnosis,
                    log_excerpt=excerpt,
                    log_path=str(actual_log_path),
                )
            if not device_online:
                try:
                    state_proc = _run_subprocess(
                        build_adb_command(["get-state"], serial=serial, adb_path=adb_path),
                        timeout=5.0,
                    )
                    if state_proc.returncode == 0 and state_proc.stdout.strip() == "device":
                        device_online = True
                except subprocess.TimeoutExpired:
                    pass
            if device_online:
                try:
                    prop_proc = _run_subprocess(
                        build_adb_command(
                            ["shell", "getprop", "sys.boot_completed"],
                            serial=serial,
                            adb_path=adb_path,
                        ),
                        timeout=5.0,
                    )
                    if prop_proc.returncode == 0 and prop_proc.stdout.strip() == "1":
                        boot_completed = True
                        break
                except subprocess.TimeoutExpired:
                    pass
            time.sleep(2.0)

        log_handle.flush()
        log_handle.close()
        if not boot_completed:
            excerpt = _tail_text(actual_log_path)
            diagnosis = _diagnose_emulator_error(excerpt)
            cleaned_up = True
            stop_avd(port=valid_port, timeout_s=20.0, pid=proc.pid, sdk_root=sdk_path, avd_home=farm_dir, name=safe_name)
            raise AvdStartError(
                f"AVD '{safe_name}' did not finish booting within {timeout_s:.0f}s "
                f"({diagnosis['category']}). {diagnosis['hint']}",
                diagnosis=diagnosis,
                log_excerpt=excerpt,
                log_path=str(actual_log_path),
            )
    except BaseException:
        if not log_handle.closed:
            log_handle.close()
        if not cleaned_up:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3.0)
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                pid_file.unlink(missing_ok=True)
            except OSError:
                pass
        raise

    return {
        "name": safe_name,
        "serial": serial,
        "port": valid_port,
        "pid": proc.pid,
        "avd_home": str(farm_dir),
        "headless": bool(headless),
        "gpu_mode": str(gpu_mode),
        "command": cmd,
        "boot_completed": True,
        "boot_elapsed_s": round(time.monotonic() - started_at, 2),
        "log_path": str(actual_log_path),
        "environment_kind": "virtual",
        "isolated": True,
        "disposable": bool(disposable),
        "no_snapshot_save": "-no-snapshot-save" in cmd,
    }


_PID_FILE_RE = re.compile(r"^puma_emulator_(\d+)\.pid\.json$")


def resolve_running_disposable_avd_port(
    name: str,
    avd_home: str | Path,
    *,
    port: int | None = None,
    host_avd_home: str | Path | None = None,
) -> int:
    """Resolve and verify the console port owned by a running disposable Farm AVD.

    Refuses protected host AVDs, non-isolated directories, unmanaged AVDs lacking
    the Farm marker, missing/stale PID records, ambiguous multi-instance targets,
    and explicitly supplied ports not owned by the named disposable AVD.
    """
    safe_name = assert_disposable_avd_target(name, action="emulator port lookup", disposable=True)
    farm_dir = _ensure_isolated_avd_home(avd_home, host_avd_home=host_avd_home)
    avd_dir = _resolve_contained_child(farm_dir, f"{safe_name}.avd")
    if not avd_dir.is_dir() or _is_reparse_point(avd_dir):
        raise AvdSafetyError(f"Disposable AVD directory for '{safe_name}' is unavailable or unsafe.")
    if not (avd_dir / FARM_MARKER_FILENAME).is_file():
        raise AvdSafetyError(
            f"Refusing operation on AVD '{safe_name}' because '{FARM_MARKER_FILENAME}' is missing."
        )

    live_ports: dict[int, int] = {}
    for cand in sorted(avd_dir.glob("puma_emulator_*.pid.json")):
        match = _PID_FILE_RE.fullmatch(cand.name)
        if not match or _is_reparse_point(cand) or not cand.is_file():
            continue
        file_port = int(match.group(1))
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        rec_name = str(data.get("name") or "").strip()
        rec_home_raw = str(data.get("avd_home") or "").strip()
        if rec_name.casefold() != safe_name.casefold() or not rec_home_raw:
            continue
        if Path(rec_home_raw).expanduser().resolve(strict=False) != farm_dir:
            continue
        try:
            rec_port = validate_emulator_port(data.get("port"))
            rec_pid = int(data.get("pid") or 0)
        except (TypeError, ValueError):
            continue
        if rec_port != file_port:
            continue
        rec_serial = str(data.get("serial") or "").strip()
        if rec_serial and rec_serial != f"emulator-{rec_port}":
            continue
        if rec_pid > 0 and _pid_is_alive(rec_pid):
            live_ports[rec_port] = rec_pid

    if port is not None:
        requested = validate_emulator_port(port)
        if requested not in live_ports:
            raise AvdSafetyError(
                f"Refusing operation on port {requested}: it is not owned by running disposable AVD '{safe_name}'."
            )
        return requested

    if not live_ports:
        raise AvdError(f"No running disposable instance was found for AVD '{safe_name}'.")
    if len(live_ports) > 1:
        ports_text = ", ".join(str(p) for p in sorted(live_ports))
        raise AvdError(
            f"Multiple running instances were found for AVD '{safe_name}' (ports {ports_text}); "
            "specify an explicit port."
        )
    return next(iter(live_ports))


def stop_avd(
    port: int | None = None,
    *,
    timeout_s: float = 30.0,
    pid: int | None = None,
    sdk_root: str | Path | None = None,
    avd_home: str | Path | None = None,
    name: str | None = None,
    host_avd_home: str | Path | None = None,
    authorised: bool = False,
) -> dict[str, Any]:
    """Stop a verified running disposable emulator cleanly via ``adb emu kill`` and wait for exit."""
    pid_file: Path | None = None
    tracked_pid = pid
    if name:
        safe_name = assert_disposable_avd_target(name, action="stop", disposable=True)
        if avd_home is None:
            raise AvdSafetyError("An isolated avd_home is required to verify ownership before stopping an AVD.")
        farm_dir = _ensure_isolated_avd_home(avd_home, host_avd_home=host_avd_home)
        if port is None:
            valid_port = resolve_running_disposable_avd_port(
                safe_name,
                farm_dir,
                host_avd_home=host_avd_home,
            )
        else:
            valid_port = validate_emulator_port(port)
        cand = _resolve_contained_child(farm_dir, f"{safe_name}.avd") / f"puma_emulator_{valid_port}.pid.json"
        if tracked_pid is None:
            valid_port = resolve_running_disposable_avd_port(
                safe_name,
                farm_dir,
                port=valid_port,
                host_avd_home=host_avd_home,
            )
        if cand.is_file() and not _is_reparse_point(cand):
            pid_file = cand
            if tracked_pid is None:
                try:
                    data = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(data, dict) and data.get("pid"):
                        tracked_pid = int(data["pid"])
                except (OSError, ValueError, json.JSONDecodeError):
                    pass
    else:
        if port is None:
            raise ValueError("Specify an explicit emulator port or disposable AVD name and avd_home.")
        valid_port = validate_emulator_port(port)
        if not authorised:
            raise AvdSafetyError(
                f"Refusing to stop emulator-{valid_port} without a verified disposable AVD name and avd_home "
                "(or explicit authorised=True)."
            )
    serial = f"emulator-{valid_port}"
    sdk_path = _resolve_sdk_path(sdk_root)
    _, adb_path, _ = _tool_paths(sdk_path)
    if not name and adb_path is not None:
        try:
            name_proc = _run_subprocess(
                build_adb_command(["emu", "avd", "name"], serial=serial, adb_path=adb_path),
                timeout=5.0,
            )
            if name_proc.returncode == 0:
                live_name = next(
                    (ln.strip() for ln in name_proc.stdout.splitlines() if ln.strip() and ln.strip() != "OK"),
                    "",
                )
                if live_name.casefold() in PROTECTED_AVD_NAMES_FOLDED:
                    raise AvdSafetyError(
                        f"Refusing to stop emulator-{valid_port} because it is protected AVD '{live_name}'."
                    )
        except (OSError, subprocess.SubprocessError):
            pass

    kill_output = ""
    kill_sent = False
    if adb_path is not None:
        try:
            proc = _run_subprocess(build_stop_command(valid_port, adb_path=adb_path), timeout=10.0)
            kill_output = f"{proc.stdout}\n{proc.stderr}".strip()
            kill_sent = proc.returncode == 0
        except (OSError, subprocess.SubprocessError) as exc:
            kill_output = str(exc)

    deadline = time.monotonic() + float(timeout_s)
    adb_gone = adb_path is None
    pid_gone = tracked_pid is None or not _pid_is_alive(tracked_pid)
    while time.monotonic() < deadline and (not adb_gone or not pid_gone):
        if adb_path is not None and not adb_gone:
            try:
                adb_gone = serial not in _serial_present_set(adb_path)
            except (OSError, subprocess.SubprocessError):
                adb_gone = False
        if tracked_pid is not None and not pid_gone:
            pid_gone = not _pid_is_alive(tracked_pid)
        if adb_gone and pid_gone:
            break
        time.sleep(1.0)

    force_terminated = False
    if tracked_pid is not None and not pid_gone:
        try:
            if os.name == "nt":
                _run_subprocess(["taskkill", "/PID", str(tracked_pid), "/T", "/F"], timeout=10.0)
            else:
                os.kill(int(tracked_pid), 15)
            force_terminated = True
            time.sleep(1.0)
            pid_gone = not _pid_is_alive(tracked_pid)
        except (OSError, subprocess.SubprocessError):
            pass

    if pid_file is not None and pid_gone:
        pid_file.unlink(missing_ok=True)

    return {
        "serial": serial,
        "port": valid_port,
        "kill_sent": kill_sent,
        "kill_output": kill_output,
        "adb_disconnected": adb_gone,
        "process_exited": pid_gone,
        "force_terminated": force_terminated,
        "clean_exit": bool(adb_gone and pid_gone and not force_terminated),
    }


def _adb_shell_value(adb_path: Path, serial: str, args: list[str], *, timeout: float = 10.0) -> str:
    proc = _run_subprocess(build_adb_command(["shell", *args], serial=serial, adb_path=adb_path), timeout=timeout)
    if proc.returncode != 0:
        raise AvdError(f"adb shell {' '.join(args)} failed on {serial}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def _parse_wm_size(raw: str) -> dict[str, str]:
    physical = ""
    override = ""
    for line in (raw or "").splitlines():
        clean = line.strip()
        low = clean.casefold()
        if low.startswith("physical size:"):
            physical = clean.split(":", 1)[1].strip()
        elif low.startswith("override size:"):
            override = clean.split(":", 1)[1].strip()
    return {"physical_size": physical, "override_size": override}


def get_virtual_device_identity(
    port: int = DEFAULT_EMULATOR_PORT,
    *,
    sdk_root: str | Path | None = None,
) -> dict[str, Any]:
    """Read identity properties from a running emulator and mark ``environment_kind='virtual'``."""
    valid_port = validate_emulator_port(port)
    serial = f"emulator-{valid_port}"
    sdk_path = _resolve_sdk_path(sdk_root)
    _, adb_path, _ = _tool_paths(sdk_path)
    if adb_path is None:
        raise AvdError("Android adb executable was not found.")

    prop_map = {
        "manufacturer": "ro.product.manufacturer",
        "model": "ro.product.model",
        "android_release": "ro.build.version.release",
        "sdk_int": "ro.build.version.sdk",
        "build_fingerprint": "ro.build.fingerprint",
        "kernel_qemu": "ro.kernel.qemu",
        "timezone": "persist.sys.timezone",
    }
    values: dict[str, str] = {}
    for key, prop in prop_map.items():
        values[key] = _adb_shell_value(adb_path, serial, ["getprop", prop])

    raw_wm_size = _adb_shell_value(adb_path, serial, ["wm", "size"])
    parsed_size = _parse_wm_size(raw_wm_size)

    return {
        "serial": serial,
        "port": valid_port,
        "manufacturer": values["manufacturer"],
        "model": values["model"],
        "android_release": values["android_release"],
        "sdk_int": values["sdk_int"],
        "build_fingerprint": values["build_fingerprint"],
        "kernel_qemu": values["kernel_qemu"],
        "timezone": values["timezone"],
        "screen_size": parsed_size["override_size"] or parsed_size["physical_size"],
        "physical_screen_size": parsed_size["physical_size"],
        "override_screen_size": parsed_size["override_size"],
        "raw_wm_size": raw_wm_size,
        "environment_kind": "virtual",
        "captured_at": _utc_now_iso(),
    }


def _run_emu_snapshot(
    action: str,
    name: str = "",
    *,
    port: int = DEFAULT_EMULATOR_PORT,
    sdk_root: str | Path | None = None,
    timeout_s: float = 60.0,
    avd_name: str = "",
    disposable: bool | None = None,
    authorised: bool = False,
) -> str:
    sdk_path = _resolve_sdk_path(sdk_root)
    _, adb_path, _ = _tool_paths(sdk_path)
    if adb_path is None:
        raise AvdError("Android adb executable was not found.")
    cmd = build_snapshot_command(
        action,
        name,
        port=port,
        adb_path=adb_path,
        avd_name=avd_name,
        disposable=disposable,
        authorised=authorised,
    )
    proc = _run_subprocess(cmd, timeout=timeout_s)
    combined = f"{proc.stdout}\n{proc.stderr}".strip()
    if proc.returncode != 0 or any(line.strip().startswith("KO:") for line in combined.splitlines()):
        raise AvdError(f"Snapshot command '{action}' failed on emulator-{port}: {combined}")
    return combined


_SNAPSHOT_ROW_RE = re.compile(
    r"^\s*(\S+)\s+(\S+)\s+(\S+)\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+(\S+)\s*$"
)


def parse_snapshot_list(output: str) -> list[dict[str, str]]:
    """Parse stdout from ``adb emu avd snapshot list``."""
    snapshots: list[dict[str, str]] = []
    header_seen = False
    for raw_line in (output or "").splitlines():
        line = raw_line.strip()
        if not line or line == "OK" or line.startswith("List of snapshots"):
            continue
        if line.startswith("ID") and "TAG" in line:
            header_seen = True
            continue
        if line.startswith("There is no snapshot"):
            return []
        if line.startswith("KO:") or line.startswith("INFO") or line.startswith("WARNING"):
            continue
        if set(line) <= {"-", " ", "\t"}:
            continue
        match = _SNAPSHOT_ROW_RE.match(line)
        if match:
            snapshots.append({
                "id": match.group(1),
                "tag": match.group(2),
                "vm_size": match.group(3),
                "date": match.group(4),
                "vm_clock": match.group(5),
            })
            continue
        parts = [p.strip() for p in re.split(r"\t+|\s{2,}", line) if p.strip()]
        if len(parts) >= 2 and (parts[0].isdigit() or parts[0] == "--" or header_seen):
            snapshots.append({
                "id": parts[0],
                "tag": parts[1],
                "vm_size": parts[2] if len(parts) > 2 else "",
                "date": parts[3] if len(parts) > 3 else "",
                "vm_clock": parts[4] if len(parts) > 4 else "",
            })
            continue
        toks = line.split()
        if len(toks) >= 2 and (toks[0].isdigit() or toks[0] == "--" or header_seen):
            snapshots.append({
                "id": toks[0],
                "tag": toks[1],
                "vm_size": toks[2] if len(toks) > 2 else "",
                "date": " ".join(toks[3:5]) if len(toks) > 4 else (toks[3] if len(toks) > 3 else ""),
                "vm_clock": toks[5] if len(toks) > 5 else "",
            })
    return snapshots


def list_snapshots(
    port: int = DEFAULT_EMULATOR_PORT,
    *,
    sdk_root: str | Path | None = None,
    timeout_s: float = 20.0,
) -> list[dict[str, str]]:
    """List snapshots available on a running emulator instance."""
    output = _run_emu_snapshot("list", port=port, sdk_root=sdk_root, timeout_s=timeout_s)
    return parse_snapshot_list(output)


def save_snapshot(
    name: str,
    port: int = DEFAULT_EMULATOR_PORT,
    *,
    sdk_root: str | Path | None = None,
    timeout_s: float = 90.0,
    avd_name: str = "",
    disposable: bool | None = None,
    authorised: bool = False,
) -> dict[str, Any]:
    """Save a named snapshot on a running emulator instance."""
    snap = _validate_snapshot_name(name)
    output = _run_emu_snapshot(
        "save",
        snap,
        port=port,
        sdk_root=sdk_root,
        timeout_s=timeout_s,
        avd_name=avd_name,
        disposable=disposable,
        authorised=authorised,
    )
    return {
        "action": "save",
        "name": snap,
        "port": validate_emulator_port(port),
        "output": output,
        "environment_kind": "virtual",
    }


def load_snapshot(
    name: str,
    port: int = DEFAULT_EMULATOR_PORT,
    *,
    sdk_root: str | Path | None = None,
    timeout_s: float = 90.0,
    clock_reader: Any = None,
    avd_name: str = "",
    disposable: bool | None = None,
    authorised: bool = False,
) -> dict[str, Any]:
    """Restore a named snapshot on a running emulator instance and record restore timing & clock delta."""
    snap = _validate_snapshot_name(name)
    if avd_name:
        assert_disposable_avd_target(
            avd_name,
            action="snapshot load",
            disposable=disposable is not False,
            allow_non_disposable=authorised,
        )
    elif disposable is not True and not authorised:
        raise AvdSafetyError(
            "Refusing snapshot load without a validated avd_name or explicit authorisation "
            "(pass avd_name, disposable=True, or authorised=True)."
        )
    before_utc = ""
    after_utc = ""
    clock_delta_s: float | None = None
    if callable(clock_reader):
        before_utc = str(clock_reader() or "")
    t0 = time.monotonic()
    output = _run_emu_snapshot(
        "load",
        snap,
        port=port,
        sdk_root=sdk_root,
        timeout_s=timeout_s,
        avd_name=avd_name,
        disposable=disposable,
        authorised=authorised,
    )
    restore_ms = int(round((time.monotonic() - t0) * 1000))
    if callable(clock_reader):
        after_utc = str(clock_reader() or "")
        if before_utc and after_utc:
            try:
                from datetime import datetime
                b_dt = datetime.fromisoformat(before_utc.replace("Z", "+00:00"))
                a_dt = datetime.fromisoformat(after_utc.replace("Z", "+00:00"))
                clock_delta_s = round((a_dt - b_dt).total_seconds(), 3)
            except ValueError:
                clock_delta_s = None
    return {
        "action": "load",
        "name": snap,
        "port": validate_emulator_port(port),
        "output": output,
        "restore_ms": restore_ms,
        "clock_before_utc": before_utc,
        "clock_after_utc": after_utc,
        "clock_delta_s": clock_delta_s,
        "environment_kind": "virtual",
    }


def delete_snapshot(
    name: str,
    port: int = DEFAULT_EMULATOR_PORT,
    *,
    sdk_root: str | Path | None = None,
    timeout_s: float = 30.0,
    avd_name: str = "",
    disposable: bool | None = None,
    authorised: bool = False,
) -> dict[str, Any]:
    """Delete a named snapshot on a running emulator instance."""
    snap = _validate_snapshot_name(name)
    output = _run_emu_snapshot(
        "delete",
        snap,
        port=port,
        sdk_root=sdk_root,
        timeout_s=timeout_s,
        avd_name=avd_name,
        disposable=disposable,
        authorised=authorised,
    )
    return {
        "action": "delete",
        "name": snap,
        "port": validate_emulator_port(port),
        "output": output,
        "environment_kind": "virtual",
    }


def delete_disposable_avd(
    name: str,
    avd_home: str | Path,
    *,
    host_avd_home: str | Path | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Delete a disposable AVD strictly contained within an isolated ``avd_home``."""
    safe_name = _validate_avd_name(name)
    farm_dir = _ensure_isolated_avd_home(avd_home, host_avd_home=host_avd_home)
    ini_path = _resolve_contained_child(farm_dir, f"{safe_name}.ini")
    avd_dir = _resolve_contained_child(farm_dir, f"{safe_name}.avd")

    if not ini_path.exists() and not avd_dir.exists():
        return {"name": safe_name, "deleted": False, "reason": "not_found", "avd_home": str(farm_dir)}

    if _is_reparse_point(ini_path) or _is_reparse_point(avd_dir):
        raise AvdSafetyError(
            f"Refusing to delete '{safe_name}' because its entry is a symlink or reparse point."
        )

    marker_path = avd_dir / FARM_MARKER_FILENAME
    if avd_dir.exists() and not marker_path.is_file() and not force:
        raise AvdSafetyError(
            f"Refusing to delete AVD '{safe_name}' because '{FARM_MARKER_FILENAME}' is missing. "
            "Pass force=True only for verified disposable AVDs inside avd_home."
        )

    if avd_dir.exists():
        shutil.rmtree(avd_dir)
    if ini_path.exists():
        ini_path.unlink()

    return {
        "name": safe_name,
        "deleted": True,
        "avd_home": str(farm_dir),
        "environment_kind": "virtual",
    }


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _read_windows_memory_mb() -> tuple[int | None, int | None, int | None]:
    try:
        status = _MemoryStatusEx()
        status.dwLength = ctypes.sizeof(_MemoryStatusEx)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            total_mb = int(status.ullTotalPhys // (1024 * 1024))
            avail_mb = int(status.ullAvailPhys // (1024 * 1024))
            return total_mb, avail_mb, int(status.dwMemoryLoad)
    except Exception:
        pass
    try:
        proc = _run_subprocess(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "$os = Get-CimInstance Win32_OperatingSystem; "
                "Write-Output \"$($os.TotalVisibleMemorySize),$($os.FreePhysicalMemory)\"",
            ],
            timeout=10.0,
        )
        if proc.returncode == 0 and "," in proc.stdout:
            total_kb_s, free_kb_s = proc.stdout.strip().splitlines()[-1].split(",", 1)
            total_mb = int(total_kb_s.strip()) // 1024
            avail_mb = int(free_kb_s.strip()) // 1024
            used_pct = round(100 * (total_mb - avail_mb) / total_mb) if total_mb else None
            return total_mb, avail_mb, used_pct
    except Exception:
        pass
    return None, None, None


def _read_posix_memory_mb() -> tuple[int | None, int | None, int | None]:
    meminfo = Path("/proc/meminfo")
    if not meminfo.is_file():
        return None, None, None
    values: dict[str, int] = {}
    for line in meminfo.read_text(encoding="utf-8", errors="replace").splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        toks = rest.strip().split()
        if toks and toks[0].isdigit():
            values[key.strip()] = int(toks[0])
    total_kb = values.get("MemTotal")
    avail_kb = values.get("MemAvailable", values.get("MemFree"))
    if not total_kb or avail_kb is None:
        return None, None, None
    total_mb = total_kb // 1024
    avail_mb = avail_kb // 1024
    used_pct = round(100 * (total_mb - avail_mb) / total_mb) if total_mb else None
    return total_mb, avail_mb, used_pct


def recommended_max_concurrent_avds(
    host_resources: dict[str, Any] | None = None,
    *,
    avd_ram_mb: int = 2048,
    host_reserve_mb: int = 4096,
    cores_per_avd: int = 2,
) -> int:
    """Estimate a conservative concurrent AVD ceiling based on free RAM and CPUs."""
    resources = host_resources if host_resources is not None else get_host_resources()
    cpu_count = int(resources.get("cpu_count") or 1)
    avail_ram_mb = resources.get("available_ram_mb")
    cpu_cap = max(0, (cpu_count - 2) // max(1, cores_per_avd)) if cpu_count > 2 else 1
    if avail_ram_mb is None:
        return max(0, min(1, cpu_cap))
    usable_ram = max(0, int(avail_ram_mb) - int(host_reserve_mb))
    ram_cap = usable_ram // max(512, int(avd_ram_mb))
    return max(0, min(cpu_cap, ram_cap))


def get_host_resources() -> dict[str, Any]:
    """Return host CPU count and memory headroom for guarding emulator launches."""
    if os.name == "nt":
        total_mb, avail_mb, used_pct = _read_windows_memory_mb()
    else:
        total_mb, avail_mb, used_pct = _read_posix_memory_mb()
    info = {
        "platform": platform.platform(),
        "python_version": sys.version.split()[0],
        "cpu_count": os.cpu_count() or 1,
        "total_ram_mb": total_mb,
        "available_ram_mb": avail_mb,
        "used_ram_percent": used_pct,
        "measured_at": _utc_now_iso(),
    }
    info["recommended_max_concurrent_avds"] = recommended_max_concurrent_avds(info)
    return info


def get_sdk_status(
    sdk_root: str | Path | None = None,
    *,
    probe_accel: bool = False,
) -> dict[str, Any]:
    """Service helper returning Android SDK readiness and host resource headroom."""
    sdk = discover_sdk(sdk_root=sdk_root, probe_tools=True, probe_accel=probe_accel)
    return {
        "sdk": sdk,
        "host_resources": get_host_resources(),
        "protected_avd_names": sorted(PROTECTED_AVD_NAMES),
    }


def list_all_avds(
    avd_home: str | Path | None = None,
    *,
    include_host: bool = True,
    host_avd_home: str | Path | None = None,
    extra_avd_homes: list[str | Path] | tuple[str | Path, ...] | None = None,
    registry_path: str | Path | None = None,
) -> dict[str, Any]:
    """Service helper returning grouped Farm and read-only host AVD records."""
    avds = list_avds(
        avd_home=avd_home,
        include_host=include_host,
        host_avd_home=host_avd_home,
        extra_avd_homes=extra_avd_homes,
        registry_path=registry_path,
    )
    extra_roots = discover_extra_farm_avd_homes(
        extra_avd_homes,
        registry_path=registry_path,
        host_avd_home=host_avd_home,
    )
    return {
        "avd_home": str(Path(avd_home).expanduser().resolve(strict=False)) if avd_home else "",
        "extra_avd_homes": [str(p) for p in extra_roots],
        "host_avd_home": str(
            Path(host_avd_home).expanduser().resolve(strict=False)
            if host_avd_home is not None
            else discover_host_avd_home()
        ),
        "avds": avds,
        "farm_count": sum(1 for item in avds if item["isolated"]),
        "host_count": sum(1 for item in avds if not item["isolated"]),
        "protected_count": sum(1 for item in avds if item["protected"]),
    }


def build_service_payload(
    avd_home: str | Path | None = None,
    *,
    sdk_root: str | Path | None = None,
    include_host: bool = True,
    probe_accel: bool = False,
    extra_avd_homes: list[str | Path] | tuple[str | Path, ...] | None = None,
    registry_path: str | Path | None = None,
) -> dict[str, Any]:
    """Combined JSON-serialisable AVD service payload for Farm API routes."""
    status = get_sdk_status(sdk_root=sdk_root, probe_accel=probe_accel)
    inventory = list_all_avds(
        avd_home=avd_home,
        include_host=include_host,
        extra_avd_homes=extra_avd_homes,
        registry_path=registry_path,
    )
    return {
        "environment_kind": "virtual",
        "sdk": status["sdk"],
        "host_resources": status["host_resources"],
        "protected_avd_names": status["protected_avd_names"],
        **inventory,
    }


def get_avd_farm_overview(
    avd_home: str | Path | None = None,
    *,
    sdk_root: str | Path | None = None,
    include_host: bool = True,
    extra_avd_homes: list[str | Path] | tuple[str | Path, ...] | None = None,
    registry_path: str | Path | None = None,
) -> dict[str, Any]:
    """Alias for ``build_service_payload`` for Farm route integration."""
    return build_service_payload(
        avd_home=avd_home,
        sdk_root=sdk_root,
        include_host=include_host,
        extra_avd_homes=extra_avd_homes,
        registry_path=registry_path,
    )


__all__ = [
    "AvdError",
    "AvdSafetyError",
    "AvdStartError",
    "DEFAULT_EMULATOR_PORT",
    "DEFAULT_SYSTEM_IMAGE_ID",
    "FARM_MARKER_FILENAME",
    "PROTECTED_AVD_NAMES",
    "assert_disposable_avd_target",
    "build_adb_command",
    "build_disposable_start_command",
    "build_service_payload",
    "build_snapshot_command",
    "build_start_command",
    "build_stop_command",
    "create_disposable_avd",
    "delete_disposable_avd",
    "delete_snapshot",
    "discover_extra_farm_avd_homes",
    "discover_host_avd_home",
    "discover_sdk",
    "get_avd_farm_overview",
    "get_host_resources",
    "get_sdk_status",
    "get_virtual_device_identity",
    "list_all_avds",
    "list_avds",
    "list_snapshots",
    "list_system_images",
    "load_snapshot",
    "parse_snapshot_list",
    "recommended_max_concurrent_avds",
    "resolve_farm_avd_home",
    "resolve_running_disposable_avd_port",
    "save_snapshot",
    "start_avd",
    "stop_avd",
    "validate_emulator_port",
]
