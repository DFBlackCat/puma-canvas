#!/usr/bin/env python3
"""Build and verify the standalone PUMA Canvas macOS Acceptance Kit archive.

Produces ``PUMA-Canvas-Mac-Acceptance-<kit-version>.zip`` and a companion
``.zip.sha256`` checksum file with:
- strict LF (``\\n``) line endings on all ``.command``, ``.sh``, and text scripts
- POSIX ``0o755`` executable bits (``create_system=3``) on every ``.command`` and ``.sh``
- POSIX ``0o644`` bits on regular files
- deterministic sorted entries and fixed ZIP timestamps
- ``manifest.json`` (schema ``canvas.mac-acceptance-kit/1``)
- ``SHA256SUMS.txt`` covering every packaged file (except itself)
- optional embedded ``darwin-arm64-bundle/`` offline wheelhouse

Pure Python standard library only (Python 3.9+).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import sys
from typing import Any
import zipfile

SCHEMA_VERSION = "canvas.mac-acceptance-kit/1"
DEFAULT_KIT_VERSION = "0.9.0-rc.4"
FIXED_ZIP_DATE_TIME = (2026, 12, 29, 0, 0, 0)
UNIX_CREATE_SYSTEM = 3
MODE_EXEC = (stat.S_IFREG | 0o755) << 16
MODE_FILE = (stat.S_IFREG | 0o644) << 16

MAC_ACCEPTANCE_FILES: tuple[str, ...] = (
    "Start.command",
    "01-Diagnose.command",
    "02-Provision.command",
    "03-Test-Native-PUMA.command",
    "04-Test-Canvas.command",
    "05-Export-Evidence.command",
    "README.md",
)

ROOT_SCRIPTS: tuple[str, ...] = (
    "Start-Canvas-Mac.command",
    "scripts/install-mac-node.sh",
    "scripts/mac_launch_rc3.sh",
    "scripts/mac_launch_rc4.sh",
    "scripts/uninstall-mac-node.sh",
)

REQUIRED_RUNTIME_MODULES: tuple[str, ...] = (
    "puma_canvas/__init__.py",
    "puma_canvas/runtime_manager.py",
    "puma_canvas/doctor.py",
    "puma_canvas/doctor_remediation.py",
    "puma_canvas/remote_node.py",
    "puma_canvas/ios_smoke.py",
    "puma_canvas/ios_discovery.py",
    "puma_canvas/ios_readiness.py",
    "puma_canvas/capability_model.py",
    "puma_canvas/version_policy.py",
)

OPTIONAL_RUNTIME_MODULES: tuple[str, ...] = (
    "puma_canvas/macos_diag.py",
    "puma_canvas/local_test_page.py",
)

OPTIONAL_ROOT_FILES: tuple[str, ...] = (
    "VERSION",
    "requirements-canvas-native-darwin-arm64-py312.lock",
)

LF_NORMALISE_SUFFIXES = frozenset({".command", ".sh", ".py", ".md", ".txt", ".json", ".lock"})
SCRIPT_SUFFIXES = frozenset({".command", ".sh"})


def _default_output_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "dist"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalise_lf_if_text(rel_posix: str, raw: bytes) -> bytes:
    suffix = PurePosixPath(rel_posix).suffix.lower()
    if suffix in LF_NORMALISE_SUFFIXES:
        return raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return raw


def _is_executable_entry(rel_posix: str) -> bool:
    return PurePosixPath(rel_posix).suffix.lower() in SCRIPT_SUFFIXES


def _validate_rel_posix(rel_posix: str) -> None:
    if not rel_posix or rel_posix.startswith("/") or "\\" in rel_posix:
        raise ValueError(f"Unsafe archive entry path: {rel_posix!r}")
    parts = PurePosixPath(rel_posix).parts
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Archive entry contains invalid path segment: {rel_posix!r}")


def _verify_darwin_bundle_dir(bundle_dir: Path) -> list[tuple[str, Path]]:
    """Verify bundle-manifest.json and SHA-256 digests for all files inside bundle_dir."""
    manifest_path = bundle_dir / "bundle-manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Darwin offline bundle manifest missing: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "canvas.offline-bundle/1":
        raise ValueError(
            f"Unsupported bundle manifest schema_version: {manifest.get('schema_version')!r}"
        )
    entries: list[tuple[str, Path]] = [("bundle-manifest.json", manifest_path)]
    seen = {"bundle-manifest.json"}
    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise ValueError("Darwin offline bundle manifest lists no files.")
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("Invalid file record in bundle-manifest.json.")
        rel = str(item.get("path") or "").replace("\\", "/")
        _validate_rel_posix(rel)
        if rel in seen:
            raise ValueError(f"Duplicate file path in bundle-manifest.json: {rel}")
        src = bundle_dir / Path(*PurePosixPath(rel).parts)
        if not src.is_file() or src.is_symlink():
            raise FileNotFoundError(f"Bundle file missing or symlink: {src}")
        expected_sha = str(item.get("sha256") or "").lower()
        actual_sha = _sha256_file(src)
        if expected_sha and actual_sha != expected_sha:
            raise ValueError(
                f"SHA-256 mismatch for bundle file {rel}: expected {expected_sha}, got {actual_sha}"
            )
        expected_size = item.get("size_bytes")
        if isinstance(expected_size, int) and src.stat().st_size != expected_size:
            raise ValueError(
                f"Size mismatch for bundle file {rel}: expected {expected_size}, got {src.stat().st_size}"
            )
        seen.add(rel)
        entries.append((rel, src))
    return sorted(entries, key=lambda pair: pair[0])


def _make_zip_info(arcname: str, *, executable: bool) -> zipfile.ZipInfo:
    zi = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_DATE_TIME)
    zi.create_system = UNIX_CREATE_SYSTEM
    zi.compress_type = zipfile.ZIP_DEFLATED
    zi.external_attr = MODE_EXEC if executable else MODE_FILE
    return zi


def build_kit(
    *,
    repo_root: Path,
    output_dir: Path,
    kit_version: str = DEFAULT_KIT_VERSION,
    darwin_bundle_dir: Path | None = None,
    require_optional_modules: bool = False,
) -> dict[str, Any]:
    """Assemble and self-verify ``PUMA-Canvas-Mac-Acceptance-<version>.zip``."""
    root = repo_root.resolve()
    out_dir = output_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    bundle_root_name = f"PUMA-Canvas-Mac-Acceptance-{kit_version}"
    zip_path = out_dir / f"{bundle_root_name}.zip"
    sha_path = out_dir / f"{bundle_root_name}.zip.sha256"

    payload_map: dict[str, bytes] = {}
    included_optional: list[str] = []
    missing_optional: list[str] = []

    mac_dir = root / "scripts" / "mac_acceptance"
    for name in MAC_ACCEPTANCE_FILES:
        src = mac_dir / name
        if not src.is_file():
            raise FileNotFoundError(f"Required macOS acceptance file missing: {src}")
        payload_map[name] = _normalise_lf_if_text(name, src.read_bytes())

    for rel in ROOT_SCRIPTS:
        src = root / Path(*PurePosixPath(rel).parts)
        if not src.is_file():
            raise FileNotFoundError(f"Required shell script missing: {src}")
        payload_map[rel] = _normalise_lf_if_text(rel, src.read_bytes())

    for rel in REQUIRED_RUNTIME_MODULES:
        src = root / Path(*PurePosixPath(rel).parts)
        if not src.is_file():
            raise FileNotFoundError(f"Required runtime module missing: {src}")
        payload_map[rel] = _normalise_lf_if_text(rel, src.read_bytes())

    for rel in OPTIONAL_RUNTIME_MODULES:
        src = root / Path(*PurePosixPath(rel).parts)
        if src.is_file():
            payload_map[rel] = _normalise_lf_if_text(rel, src.read_bytes())
            included_optional.append(rel)
        else:
            missing_optional.append(rel)

    if require_optional_modules and missing_optional:
        raise FileNotFoundError(
            f"Optional modules required by flag are missing: {', '.join(missing_optional)}"
        )

    source_version = "unknown"
    for rel in OPTIONAL_ROOT_FILES:
        src = root / Path(*PurePosixPath(rel).parts)
        if src.is_file():
            raw = _normalise_lf_if_text(rel, src.read_bytes())
            payload_map[rel] = raw
            if rel == "VERSION":
                source_version = raw.decode("utf-8", errors="replace").strip() or "unknown"

    darwin_bundle_included = False
    darwin_bundle_file_count = 0
    if darwin_bundle_dir is not None:
        bdir = darwin_bundle_dir.resolve()
        bundle_entries = _verify_darwin_bundle_dir(bdir)
        for rel, src in bundle_entries:
            arc_rel = f"darwin-arm64-bundle/{rel}"
            _validate_rel_posix(arc_rel)
            raw = src.read_bytes()
            # Keep wheels and verified bundle manifest files byte-for-byte identical.
            payload_map[arc_rel] = raw
        darwin_bundle_included = True
        darwin_bundle_file_count = len(bundle_entries)

    # Confirm zero CR bytes in every executable script before writing archive.
    for rel, data in sorted(payload_map.items()):
        if _is_executable_entry(rel) and b"\r" in data:
            raise ValueError(f"CR byte detected in script entry after LF normalisation: {rel}")

    files_meta: list[dict[str, Any]] = []
    for rel in sorted(payload_map):
        data = payload_map[rel]
        is_exec = _is_executable_entry(rel)
        files_meta.append(
            {
                "path": rel,
                "size_bytes": len(data),
                "sha256": _sha256_bytes(data),
                "mode": "0755" if is_exec else "0644",
            }
        )

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kit_name": "PUMA-Canvas-Mac-Acceptance",
        "kit_version": kit_version,
        "source_version": source_version,
        "root_folder": bundle_root_name,
        "created_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "darwin_bundle_included": darwin_bundle_included,
        "darwin_bundle_file_count": darwin_bundle_file_count,
        "included_optional_modules": included_optional,
        "missing_optional_modules": missing_optional,
        "files": files_meta,
    }
    manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    payload_map["manifest.json"] = manifest_bytes

    checksum_lines = [
        f"{_sha256_bytes(payload_map[rel])}  {rel}"
        for rel in sorted(payload_map)
    ]
    checksums_bytes = ("\n".join(checksum_lines) + "\n").encode("utf-8")
    payload_map["SHA256SUMS.txt"] = checksums_bytes

    tmp_zip = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in sorted(payload_map):
            _validate_rel_posix(rel)
            arcname = f"{bundle_root_name}/{rel}"
            zi = _make_zip_info(arcname, executable=_is_executable_entry(rel))
            zf.writestr(zi, payload_map[rel])
    tmp_zip.replace(zip_path)

    zip_sha = _sha256_file(zip_path)
    sha_path.write_text(f"{zip_sha}  {zip_path.name}\n", encoding="utf-8", newline="\n")

    verification = verify_kit(zip_path)
    if not verification["valid"]:
        raise RuntimeError(f"Built kit failed self-verification: {verification['errors']}")

    return {
        "zip_path": str(zip_path),
        "sha256_path": str(sha_path),
        "zip_sha256": zip_sha,
        "entry_count": len(payload_map),
        "darwin_bundle_included": darwin_bundle_included,
        "included_optional_modules": included_optional,
        "missing_optional_modules": missing_optional,
        "verification": verification,
    }


def verify_kit(zip_path: Path) -> dict[str, Any]:
    """Verify manifest, checksums, POSIX permission bits, LF endings, and path safety."""
    target = zip_path.resolve()
    errors: list[str] = []
    if not target.is_file():
        return {"valid": False, "zip_path": str(target), "errors": ["Archive file does not exist."]}

    checked_scripts = 0
    checked_files = 0
    manifest_data: dict[str, Any] | None = None

    with zipfile.ZipFile(target, mode="r") as zf:
        bad_member = zf.testzip()
        if bad_member is not None:
            errors.append(f"Corrupt ZIP member CRC: {bad_member}")

        infos = zf.infolist()
        if not infos:
            return {"valid": False, "zip_path": str(target), "errors": ["Archive is empty."]}

        seen_names: set[str] = set()
        root_prefix = ""
        by_rel: dict[str, tuple[zipfile.ZipInfo, bytes]] = {}

        for zi in infos:
            if zi.filename in seen_names:
                errors.append(f"Duplicate archive entry: {zi.filename}")
                continue
            seen_names.add(zi.filename)
            if zi.is_dir():
                continue
            if "\\" in zi.filename or zi.filename.startswith("/"):
                errors.append(f"Unsafe archive entry path: {zi.filename}")
                continue
            parts = PurePosixPath(zi.filename).parts
            if any(p in ("", ".", "..") for p in parts):
                errors.append(f"Invalid path segment in archive entry: {zi.filename}")
                continue
            if len(parts) < 2:
                errors.append(f"Archive entry missing top-level kit folder: {zi.filename}")
                continue
            if not root_prefix:
                root_prefix = parts[0]
            elif parts[0] != root_prefix:
                errors.append(f"Multiple top-level folders in archive: {root_prefix} and {parts[0]}")
                continue
            rel = "/".join(parts[1:])
            raw = zf.read(zi.filename)
            by_rel[rel] = (zi, raw)
            checked_files += 1

            mode = (zi.external_attr >> 16) & 0o777
            if _is_executable_entry(rel):
                checked_scripts += 1
                if zi.create_system != UNIX_CREATE_SYSTEM:
                    errors.append(f"Script create_system is {zi.create_system}, expected 3: {rel}")
                if mode != 0o755:
                    errors.append(f"Script mode is {oct(mode)}, expected 0o755: {rel}")
                if b"\r" in raw:
                    errors.append(f"Script contains CR byte (non-LF line ending): {rel}")
            else:
                if zi.create_system != UNIX_CREATE_SYSTEM:
                    errors.append(f"File create_system is {zi.create_system}, expected 3: {rel}")
                if mode != 0o644:
                    errors.append(f"File mode is {oct(mode)}, expected 0o644: {rel}")

        if "manifest.json" not in by_rel:
            errors.append("Missing manifest.json in archive.")
        else:
            try:
                manifest_data = json.loads(by_rel["manifest.json"][1].decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                errors.append(f"Invalid manifest.json: {exc}")
                manifest_data = None

        if manifest_data is not None:
            if manifest_data.get("schema_version") != SCHEMA_VERSION:
                errors.append(f"Unexpected manifest schema_version: {manifest_data.get('schema_version')!r}")
            files_list = manifest_data.get("files")
            if not isinstance(files_list, list):
                errors.append("manifest.json 'files' field is not a list.")
            else:
                manifest_rels: set[str] = set()
                for entry in files_list:
                    rel = str(entry.get("path") or "")
                    manifest_rels.add(rel)
                    if rel not in by_rel:
                        errors.append(f"manifest.json lists missing file: {rel}")
                        continue
                    data = by_rel[rel][1]
                    if _sha256_bytes(data) != entry.get("sha256"):
                        errors.append(f"manifest.json SHA-256 mismatch: {rel}")
                    if len(data) != entry.get("size_bytes"):
                        errors.append(f"manifest.json size mismatch: {rel}")
                    expected_mode = "0755" if _is_executable_entry(rel) else "0644"
                    if entry.get("mode") != expected_mode:
                        errors.append(f"manifest.json mode mismatch for {rel}: {entry.get('mode')!r}")
                extra_rels = sorted(set(by_rel) - manifest_rels - {"manifest.json", "SHA256SUMS.txt"})
                for rel in extra_rels:
                    errors.append(f"Unlisted archive file missing from manifest.json: {rel}")

        if "SHA256SUMS.txt" not in by_rel:
            errors.append("Missing SHA256SUMS.txt in archive.")
        else:
            sums_text = by_rel["SHA256SUMS.txt"][1].decode("utf-8", errors="replace")
            if "\r" in sums_text:
                errors.append("SHA256SUMS.txt contains CR characters.")
            sum_rels: set[str] = set()
            for lineno, line in enumerate(sums_text.splitlines(), start=1):
                if not line.strip():
                    continue
                parts = line.split("  ", 1)
                if len(parts) != 2:
                    errors.append(f"Malformed SHA256SUMS.txt line {lineno}: {line!r}")
                    continue
                expected_sha, rel = parts
                sum_rels.add(rel)
                if rel not in by_rel:
                    errors.append(f"SHA256SUMS.txt lists missing file: {rel}")
                    continue
                actual_sha = _sha256_bytes(by_rel[rel][1])
                if actual_sha != expected_sha:
                    errors.append(f"SHA256SUMS.txt mismatch for {rel}: expected {expected_sha}, got {actual_sha}")
            missing_from_sums = sorted(set(by_rel) - sum_rels - {"SHA256SUMS.txt"})
            for rel in missing_from_sums:
                errors.append(f"Archive entry missing from SHA256SUMS.txt: {rel}")

    return {
        "valid": len(errors) == 0,
        "zip_path": str(target),
        "zip_sha256": _sha256_file(target),
        "checked_files": checked_files,
        "checked_scripts": checked_scripts,
        "errors": errors,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build or verify PUMA-Canvas-Mac-Acceptance-<version>.zip.",
    )
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", type=Path, default=_default_output_dir())
    parser.add_argument("--darwin-bundle", type=Path, default=None)
    parser.add_argument("--kit-version", default=DEFAULT_KIT_VERSION)
    parser.add_argument("--require-optional-modules", action="store_true")
    parser.add_argument("--verify", type=Path, default=None, help="Verify an existing acceptance kit ZIP.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.verify is not None:
        result = verify_kit(args.verify)
        print(json.dumps(result, indent=2))
        return 0 if result["valid"] else 1
    result = build_kit(
        repo_root=args.repo_root,
        output_dir=args.output_dir,
        kit_version=args.kit_version,
        darwin_bundle_dir=args.darwin_bundle,
        require_optional_modules=bool(args.require_optional_modules),
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
