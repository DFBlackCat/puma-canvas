#!/usr/bin/env python3
"""Build and verify a self-contained PUMA Canvas offline bundle.

Generates:
- ``wheelhouse/`` (copied wheel artefacts matching the lock file)
- ``<lock-filename>`` (verbatim copy of the hash-pinned requirements lock file)
- ``sbom.cdx.json`` (CycloneDX 1.5 JSON SBOM)
- ``LICENCE_REGISTER.md`` (evidence-backed licence register)
- ``bundle-manifest.json`` (SHA-256 digests and sizes for every bundled file)

Pure Python 3.12 standard library only (via ``puma_canvas.runtime_manager``).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from puma_canvas.runtime_manager import (  # noqa: E402
    BUNDLE_MANIFEST_FILENAME,
    BUNDLE_SCHEMA_VERSION,
    LICENCE_REGISTER_FILENAME,
    SBOM_FILENAME,
    _atomic_write_json,
    _atomic_write_text,
    _is_reparse_or_symlink,
    _normalise_pkg_name,
    _parse_requirements_lock,
    _read_version_file,
    _sha256_file,
    _wheel_name_and_version,
    generate_sbom,
    verify_offline_bundle,
)


def _format_licence_register(
    *,
    canvas_version: str,
    created_iso: str,
    lock_name: str,
    sbom: dict[str, Any],
) -> str:
    """Render LICENCE_REGISTER.md following repository technical writing rules."""
    lines: list[str] = [
        "# Offline bundle licence register",
        "",
        f"Generated for PUMA Canvas `{canvas_version}` on `{created_iso}` from lock file `{lock_name}`.",
        "",
        "Unknown licences are recorded explicitly as `unknown` rather than inferred. Redistributed offline bundles must preserve every wheel's `.dist-info` licence metadata alongside upstream `EUPL-1.2` notices.",
        "",
        "| Component | Version | Licence | Evidence source | SHA-256 |",
        "| --- | --- | --- | --- | --- |",
        f"| `puma-canvas` | `{canvas_version}` | `EUPL-1.2` | `repository_attested` | Not applicable |",
    ]
    for comp in sbom.get("components") or []:
        name = str(comp.get("name") or "unknown")
        version = str(comp.get("version") or "unknown")
        lic_entries = comp.get("licenses") or []
        lic_val = "unknown"
        if lic_entries and isinstance(lic_entries[0], dict):
            expr = str(lic_entries[0].get("expression") or "").strip()
            if expr:
                lic_val = expr
            else:
                lic_obj = lic_entries[0].get("license") or {}
                lic_val = str(lic_obj.get("id") or lic_obj.get("name") or "unknown")
        source = "unverified"
        for prop in comp.get("properties") or []:
            if isinstance(prop, dict) and prop.get("name") == "canvas:licence_source":
                source = str(prop.get("value") or "unverified")
                break
        hashes = comp.get("hashes") or []
        sha_val = str(hashes[0].get("content")) if hashes else "Not recorded"
        lines.append(f"| `{name}` | `{version}` | `{lic_val}` | `{source}` | `{sha_val}` |")
    lines.append("")
    return "\n".join(lines)


def build_offline_bundle(
    *,
    wheelhouse_dir: Path,
    lock_file: Path,
    output_dir: Path,
    project_root: Path | None = None,
) -> dict[str, Any]:
    """Assemble and self-verify an offline bundle directory."""
    raw_wheels = Path(wheelhouse_dir)
    raw_lock = Path(lock_file)
    raw_out = Path(output_dir)
    if _is_reparse_or_symlink(raw_wheels):
        raise ValueError(f"Wheelhouse directory must not be a symlink or reparse point: {raw_wheels}")
    if _is_reparse_or_symlink(raw_lock):
        raise ValueError(f"Lock file must not be a symlink or reparse point: {raw_lock}")
    if raw_out.exists() or raw_out.is_symlink():
        if _is_reparse_or_symlink(raw_out):
            raise ValueError(f"Output directory must not be a symlink or reparse point: {raw_out}")

    src_wheels = raw_wheels.resolve()
    src_lock = raw_lock.resolve()
    out_dir = raw_out.resolve()
    root = Path(project_root).resolve() if project_root is not None else REPO_ROOT

    if not src_wheels.is_dir():
        raise FileNotFoundError(f"Wheelhouse directory not found: {src_wheels}")
    lock_info = _parse_requirements_lock(src_lock)
    if not lock_info["all_pinned_and_hashed"]:
        raise ValueError(f"Lock file failed integrity validation: {lock_info['issues']}")

    if out_dir.exists():
        if not out_dir.is_dir() or any(out_dir.iterdir()):
            raise FileExistsError(f"Output directory must not already contain files: {out_dir}")
    else:
        out_dir.mkdir(parents=True, exist_ok=True)

    # Index available source wheels by normalised package name and verify against lock hashes.
    source_wheel_map: dict[str, list[tuple[Path, str]]] = {}
    for entry in sorted(src_wheels.iterdir(), key=lambda p: p.name):
        if entry.is_file() and entry.suffix == ".whl":
            parsed = _wheel_name_and_version(entry.name)
            if parsed is None:
                raise ValueError(f"Unexpected wheel filename format: {entry.name}")
            source_wheel_map.setdefault(_normalise_pkg_name(parsed[0]), []).append(
                (entry, _sha256_file(entry))
            )

    bundle_wheelhouse = out_dir / "wheelhouse"
    bundle_wheelhouse.mkdir(parents=True, exist_ok=True)

    selected_wheels: list[Path] = []
    for pkg in lock_info["packages"]:
        norm = pkg["normalised_name"]
        allowed = {h.lower() for h in pkg["hashes"]}
        candidates = source_wheel_map.get(norm) or []
        chosen: tuple[Path, str] | None = None
        for cand in candidates:
            if cand[1].lower() in allowed:
                chosen = cand
                break
        if chosen is None:
            raise ValueError(
                f"No hash-matching wheel found in {src_wheels} for {pkg['name']}=={pkg['version']}."
            )
        dest_whl = bundle_wheelhouse / chosen[0].name
        shutil.copy2(chosen[0], dest_whl)
        selected_wheels.append(dest_whl)

    lock_dest = out_dir / src_lock.name
    shutil.copy2(src_lock, lock_dest)

    # Prepare preliminary file list for SBOM correlation.
    prelim_manifest: dict[str, Any] = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "files": [
            {
                "path": f"wheelhouse/{whl.name}",
                "size_bytes": whl.stat().st_size,
                "sha256": _sha256_file(whl),
                "role": "wheel",
            }
            for whl in selected_wheels
        ],
    }

    canvas_version = _read_version_file(root)
    created_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    sbom = generate_sbom(
        root,
        lock_file=lock_dest,
        bundle_manifest=prelim_manifest,
        wheelhouse_dir=bundle_wheelhouse,
    )
    sbom_path = out_dir / SBOM_FILENAME
    _atomic_write_json(sbom_path, sbom)

    licence_text = _format_licence_register(
        canvas_version=canvas_version,
        created_iso=created_iso,
        lock_name=lock_dest.name,
        sbom=sbom,
    )
    licence_path = out_dir / LICENCE_REGISTER_FILENAME
    _atomic_write_text(licence_path, licence_text)

    files_records: list[dict[str, Any]] = []
    for whl in sorted(selected_wheels, key=lambda p: p.name):
        files_records.append({
            "path": f"wheelhouse/{whl.name}",
            "size_bytes": whl.stat().st_size,
            "sha256": _sha256_file(whl),
            "role": "wheel",
        })
    for role, path_obj in (
        ("lock", lock_dest),
        ("sbom", sbom_path),
        ("licence_register", licence_path),
    ):
        files_records.append({
            "path": path_obj.name,
            "size_bytes": path_obj.stat().st_size,
            "sha256": _sha256_file(path_obj),
            "role": role,
        })
    files_records.sort(key=lambda item: item["path"])

    manifest: dict[str, Any] = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "created_at": created_iso,
        "canvas_version": canvas_version,
        "lock_file": lock_dest.name,
        "wheelhouse_dir": "wheelhouse",
        "sbom_file": SBOM_FILENAME,
        "licence_register_file": LICENCE_REGISTER_FILENAME,
        "files": files_records,
    }
    manifest_path = out_dir / BUNDLE_MANIFEST_FILENAME
    _atomic_write_json(manifest_path, manifest)

    verification = verify_offline_bundle(out_dir)
    if not verification["verified"]:
        raise RuntimeError(f"Self-verification failed for newly built bundle: {verification}")
    return {
        "ok": True,
        "output_dir": str(out_dir),
        "manifest_path": str(manifest_path),
        "sbom_path": str(sbom_path),
        "licence_register_path": str(licence_path),
        "file_count": len(files_records),
        "wheel_count": len(selected_wheels),
        "verification": verification,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build or verify a PUMA Canvas offline bundle (manifest, SBOM, licence register).",
    )
    parser.add_argument("--verify", type=Path, default=None, help="Verify an existing bundle directory.")
    parser.add_argument("--wheelhouse", type=Path, default=None, help="Source wheelhouse directory.")
    parser.add_argument("--lock-file", type=Path, default=None, help="Hash-pinned requirements lock file.")
    parser.add_argument("--output-dir", type=Path, default=None, help="New empty destination bundle directory.")
    parser.add_argument("--project-root", type=Path, default=REPO_ROOT, help="PUMA Canvas repository root.")
    args = parser.parse_args(argv)

    if args.verify is not None:
        report = verify_offline_bundle(args.verify)
        print(json.dumps(report, indent=2))
        return 0 if report["verified"] else 1

    if args.wheelhouse is None or args.lock_file is None or args.output_dir is None:
        parser.error("Provide --wheelhouse, --lock-file, and --output-dir, or pass --verify <bundle_dir>.")

    result = build_offline_bundle(
        wheelhouse_dir=args.wheelhouse,
        lock_file=args.lock_file,
        output_dir=args.output_dir,
        project_root=args.project_root,
    )
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
