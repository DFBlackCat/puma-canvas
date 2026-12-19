"""Enforceable practitioner profile preservation, provenance inspection, and WAL-safe archiving."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import struct
import tempfile
import time
from typing import Any
import uuid

SYNTHETIC_PROFILE_MARKER = ".canvas-synthetic-profile.json"
ARCHIVE_MANIFEST_JSON = "SHA256SUMS.json"
ARCHIVE_MANIFEST_TXT = "SHA256SUMS.txt"
ARCHIVE_META_JSON = "ARCHIVE_METADATA.json"

_DB_CANDIDATES = ("workbench.sqlite3", "workbench.sqlite")
_PROTECTED_ARTIFACT_DIRS = (
    "executions",
    "runs",
    "recordings",
    "recording-sessions",
    "manual-evidence",
    "runner-journals",
    "compatibility-attempts",
    "exports",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_slug() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _find_db_file(profile_dir: Path) -> Path | None:
    for name in _DB_CANDIDATES:
        cand = profile_dir / name
        if cand.is_file():
            return cand
    return None


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _wal_checksum(data: bytes, endian: str, s0: int = 0, s1: int = 0) -> tuple[int, int]:
    """Compute SQLite cumulative 32-bit WAL checksum over 8-byte-aligned blocks."""
    words = struct.unpack(f"{endian}{len(data) // 4}I", data)
    for i in range(0, len(words), 2):
        s0 = (s0 + words[i] + s1) & 0xFFFFFFFF
        s1 = (s1 + words[i + 1] + s0) & 0xFFFFFFFF
    return s0, s1


def _validate_wal_sidecar(wal_path: Path) -> None:
    """Verify SQLite WAL header, frame alignment, and cumulative frame checksums fail-closed."""
    data = wal_path.read_bytes()
    wal_size = len(data)
    if wal_size == 0:
        return
    if wal_size < 32:
        raise sqlite3.DatabaseError("Corrupted or truncated WAL sidecar header; failing closed.")
    magic = data[:4]
    if magic == b"\x37\x7f\x06\x82":
        endian = "<"
    elif magic == b"\x37\x7f\x06\x83":
        endian = ">"
    else:
        raise sqlite3.DatabaseError("Corrupted or invalid WAL sidecar magic; failing closed.")
    fmt_ver, raw_page_size = struct.unpack(">II", data[4:12])
    if fmt_ver != 3007000:
        raise sqlite3.DatabaseError("Unsupported or corrupted WAL format version; failing closed.")
    page_size = 65536 if raw_page_size == 1 else raw_page_size
    if page_size < 512 or page_size > 65536 or (page_size & (page_size - 1)) != 0:
        raise sqlite3.DatabaseError("Corrupted WAL page size; failing closed.")
    salt1, salt2 = data[16:20], data[20:24]
    h_csum0, h_csum1 = struct.unpack(">II", data[24:32])
    s0, s1 = _wal_checksum(data[:24], endian, 0, 0)
    if (s0, s1) != (h_csum0, h_csum1):
        raise sqlite3.DatabaseError("Corrupted WAL header checksum; failing closed.")
    frame_stride = 24 + page_size
    if (wal_size - 32) % frame_stride != 0:
        raise sqlite3.DatabaseError("Truncated WAL sidecar frame; failing closed.")
    offset = 32
    while offset < wal_size:
        fh = data[offset:offset + 24]
        pgno, _db_size = struct.unpack(">II", fh[0:8])
        if (fh[8:12], fh[12:16]) != (salt1, salt2):
            break
        if pgno == 0:
            raise sqlite3.DatabaseError("Corrupted WAL frame page number; failing closed.")
        f_csum0, f_csum1 = struct.unpack(">II", fh[16:24])
        s0, s1 = _wal_checksum(fh[0:8], endian, s0, s1)
        s0, s1 = _wal_checksum(data[offset + 24:offset + frame_stride], endian, s0, s1)
        if (s0, s1) != (f_csum0, f_csum1):
            raise sqlite3.DatabaseError("Corrupted WAL frame checksum; failing closed.")
        offset += frame_stride


def _consolidate_sqlite_to_temp(db_path: Path, tmp_dir: Path, target_name: str | None = None) -> Path:
    """Copy db (+ -wal/-shm if present) to tmp_dir and consolidate via sqlite3.backup without touching source."""
    stage_dir = tmp_dir / "stage"
    stage_dir.mkdir(parents=True, exist_ok=True)
    staged_src = stage_dir / db_path.name
    wal_src = Path(str(db_path) + "-wal")
    for attempt in range(4):
        pre_stat = (wal_src.stat().st_size, wal_src.stat().st_mtime_ns) if wal_src.is_file() else None
        shutil.copy2(db_path, staged_src)
        for suffix in ("-wal",):
            sidecar = Path(str(db_path) + suffix)
            staged_sidecar = Path(str(staged_src) + suffix)
            if sidecar.is_file():
                try:
                    shutil.copy2(sidecar, staged_sidecar)
                except PermissionError:
                    staged_sidecar.write_bytes(sidecar.read_bytes())
            elif staged_sidecar.exists():
                staged_sidecar.unlink()
        post_stat = (wal_src.stat().st_size, wal_src.stat().st_mtime_ns) if wal_src.is_file() else None
        if pre_stat == post_stat or attempt == 3:
            break
        time.sleep(0.02)

    staged_wal = Path(str(staged_src) + "-wal")
    if staged_wal.is_file():
        _validate_wal_sidecar(staged_wal)

    out_path = tmp_dir / (target_name or db_path.name)
    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(staged_src), timeout=10.0)
        dst_conn = sqlite3.connect(str(out_path), timeout=10.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
        check = dst_conn.execute("PRAGMA integrity_check").fetchone()
        if not check or str(check[0]).lower() != "ok":
            raise sqlite3.DatabaseError(f"SQLite integrity_check failed: {check}")
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()
    return out_path


def mark_synthetic_profile(
    profile_dir: Path,
    *,
    created_by: str,
    note: str = "",
    allow_automated_reset: bool = True,
) -> Path:
    """Write explicit synthetic-only provenance marker for disposable preview/test profiles."""
    profile_dir = Path(profile_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "synthetic_only": True,
        "allow_automated_reset": bool(allow_automated_reset),
        "created_at": _utc_now(),
        "created_by": str(created_by or "unknown"),
        "note": str(note or ""),
    }
    marker_path = profile_dir / SYNTHETIC_PROFILE_MARKER
    marker_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return marker_path


def inspect_profile(profile_dir: Path) -> dict[str, Any]:
    """Fail-closed classification of a Workbench profile directory.

    Only explicitly marked synthetic profiles with zero physical devices,
    zero physical discovery events, zero non-synthetic runs/jobs, zero recordings,
    and intact SQLite databases qualify as ``disposable_synthetic``.
    Any ambiguity, missing marker, DB error, WAL sidecar corruption, or real
    evidence returns ``protected``.
    """
    profile_dir = Path(profile_dir)
    reasons: list[str] = []
    evidence_counts: dict[str, int] = {
        "physical_or_unknown_devices": 0,
        "synthetic_devices": 0,
        "discovery_snapshots": 0,
        "reconciliations": 0,
        "runs": 0,
        "jobs": 0,
        "scenario_runs": 0,
        "scenario_tests": 0,
        "evidence_artifacts": 0,
        "recording_sessions": 0,
        "recording_activities": 0,
        "artifact_files": 0,
    }

    if not profile_dir.exists():
        return {
            "exists": False,
            "path": str(profile_dir),
            "classification": "absent",
            "reasons": ["Directory does not exist."],
            "counts": evidence_counts,
        }

    marker_path = profile_dir / SYNTHETIC_PROFILE_MARKER
    marker_ok = False
    if not marker_path.is_file():
        reasons.append(f"Missing explicit synthetic marker ({SYNTHETIC_PROFILE_MARKER}); provenance unknown.")
    else:
        try:
            marker_data = json.loads(marker_path.read_text(encoding="utf-8"))
            if marker_data.get("synthetic_only") is True and marker_data.get("allow_automated_reset") is True:
                marker_ok = True
            else:
                reasons.append("Synthetic profile marker does not authorise automated reset.")
        except (OSError, ValueError, TypeError) as exc:
            reasons.append(f"Unreadable synthetic marker ({exc}); failing closed as protected.")

    if (profile_dir / ".canvas-native-profile.json").exists():
        reasons.append("Contains explicit native practitioner profile marker (.canvas-native-profile.json).")

    for sub in _PROTECTED_ARTIFACT_DIRS:
        subdir = profile_dir / sub
        if subdir.exists():
            files = [p for p in subdir.rglob("*") if p.is_file()]
            if files:
                evidence_counts["artifact_files"] += len(files)
                reasons.append(f"Contains {len(files)} execution/recording file(s) under '{sub}/'.")

    known_root_files = {
        SYNTHETIC_PROFILE_MARKER,
        ".canvas-native-profile.json",
        *(name + suf for name in _DB_CANDIDATES for suf in ("", "-wal", "-shm", "-journal")),
    }
    known_dirs = set(_PROTECTED_ARTIFACT_DIRS)
    unexpected_files: list[str] = []
    for child in sorted(profile_dir.iterdir(), key=lambda p: p.name):
        if child.is_file() and child.name not in known_root_files:
            unexpected_files.append(child.name)
        elif child.is_dir() and child.name not in known_dirs:
            sub_files = [p for p in child.rglob("*") if p.is_file()]
            if sub_files:
                evidence_counts["artifact_files"] += len(sub_files)
                unexpected_files.append(f"{child.name}/ ({len(sub_files)} file(s))")
    if unexpected_files:
        evidence_counts["artifact_files"] += sum(1 for ch in unexpected_files if not ch.endswith("file(s))"))
        reasons.append(f"Contains non-disposable practitioner artifact(s): {', '.join(unexpected_files[:5])}.")

    db_path = _find_db_file(profile_dir)
    if db_path is None:
        reasons.append("Missing Workbench SQLite database; provenance cannot be established.")
    else:
        with tempfile.TemporaryDirectory(prefix="puma-inspect-") as tmp:
            try:
                consolidated = _consolidate_sqlite_to_temp(db_path, Path(tmp))
                conn = sqlite3.connect(str(consolidated), timeout=5.0)
                conn.row_factory = sqlite3.Row
                try:
                    if _table_exists(conn, "devices"):
                        for row in conn.execute("SELECT id, alias, serial, details FROM devices").fetchall():
                            try:
                                det = json.loads(row["details"] or "{}")
                            except (ValueError, TypeError):
                                det = {}
                            origin = str(det.get("device_origin") or "").strip().lower()
                            is_syn = bool(det.get("is_synthetic") or det.get("transport") == "Simulated fixture" or origin == "synthetic")
                            if is_syn:
                                evidence_counts["synthetic_devices"] += 1
                            else:
                                evidence_counts["physical_or_unknown_devices"] += 1
                        if evidence_counts["physical_or_unknown_devices"] > 0:
                            reasons.append(
                                f"Contains {evidence_counts['physical_or_unknown_devices']} physical or unknown-origin device(s)."
                            )

                    if _table_exists(conn, "discovery_snapshots"):
                        cnt = int(conn.execute("SELECT COUNT(*) FROM discovery_snapshots").fetchone()[0])
                        evidence_counts["discovery_snapshots"] = cnt
                        if cnt > 0:
                            reasons.append(f"Contains {cnt} hardware discovery snapshot(s).")

                    if _table_exists(conn, "device_reconciliations"):
                        cnt = int(conn.execute("SELECT COUNT(*) FROM device_reconciliations").fetchone()[0])
                        evidence_counts["reconciliations"] = cnt
                        if cnt > 0:
                            reasons.append(f"Contains {cnt} device reconciliation record(s).")

                    if _table_exists(conn, "activity_events"):
                        act_cnt = int(conn.execute("SELECT COUNT(*) FROM activity_events").fetchone()[0])
                        evidence_counts["activity_events"] = act_cnt
                        if act_cnt > 0:
                            reasons.append(f"Contains {act_cnt} device/practitioner activity event(s).")

                    for tbl in ("runs", "jobs", "scenario_runs", "scenario_tests", "evidence_artifacts"):
                        if _table_exists(conn, tbl):
                            cnt = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                            evidence_counts[tbl] = cnt
                            if cnt > 0:
                                reasons.append(f"Contains {cnt} row(s) in '{tbl}'.")

                    for tbl in (
                        "scenarios", "scenario_revisions", "templates", "accounts",
                        "contact_bindings", "device_app_profiles", "device_profiles",
                        "device_config_fields", "test_personas", "step_verifications",
                        "review_tasks",
                    ):
                        if _table_exists(conn, tbl):
                            cnt = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                            if cnt > 0:
                                evidence_counts[tbl] = cnt
                                reasons.append(f"Contains {cnt} practitioner record(s) in '{tbl}'.")

                    if _table_exists(conn, "blueprints"):
                        cols = {r["name"] for r in conn.execute("PRAGMA table_info(blueprints)").fetchall()}
                        if "origin" in cols:
                            bp_cnt = int(conn.execute("SELECT COUNT(*) FROM blueprints WHERE COALESCE(origin, '') != 'builtin'").fetchone()[0])
                        else:
                            bp_cnt = int(conn.execute("SELECT COUNT(*) FROM blueprints").fetchone()[0])
                        if bp_cnt > 0:
                            evidence_counts["custom_blueprints"] = bp_cnt
                            reasons.append(f"Contains {bp_cnt} custom blueprint(s).")

                    for tbl, key in (
                        ("canvas_recording_sessions", "recording_sessions"),
                        ("canvas_recording_activities", "recording_activities"),
                    ):
                        if _table_exists(conn, tbl):
                            cnt = int(conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0])
                            evidence_counts[key] = cnt
                            if cnt > 0:
                                reasons.append(f"Contains {cnt} practitioner recording row(s) in '{tbl}'.")
                finally:
                    conn.close()
            except (OSError, sqlite3.DatabaseError, ValueError) as exc:
                reasons.append(f"Database inspection/integrity failed ({exc}); failing closed as protected.")

    classification = "disposable_synthetic" if (marker_ok and not reasons) else "protected"
    return {
        "exists": True,
        "path": str(profile_dir),
        "classification": classification,
        "reasons": reasons or ["Verified synthetic-only profile with zero physical discovery, runs, or recordings."],
        "counts": evidence_counts,
    }


def archive_profile(
    profile_dir: Path,
    archive_root: Path,
    *,
    reason: str = "",
) -> dict[str, Any]:
    """Archive a profile with WAL-consistent SQLite consolidation and verified SHA-256 manifest."""
    profile_dir = Path(profile_dir)
    if not profile_dir.is_dir():
        raise FileNotFoundError(f"Profile directory does not exist: {profile_dir}")

    inspection = inspect_profile(profile_dir)
    archive_root = Path(archive_root)
    archive_root.mkdir(parents=True, exist_ok=True)
    archive_name = f"{profile_dir.name}-{_utc_slug()}-{uuid.uuid4().hex[:6]}"
    archive_dir = archive_root / archive_name
    payload_dir = archive_dir / "profile"
    payload_dir.mkdir(parents=True, exist_ok=False)

    sqlite_names = set(_DB_CANDIDATES)
    wal_skip_names = {f"{name}-wal" for name in _DB_CANDIDATES} | {f"{name}-shm" for name in _DB_CANDIDATES}
    consolidated_dbs: list[str] = []

    with tempfile.TemporaryDirectory(prefix="puma-archive-") as tmp:
        tmp_path = Path(tmp)
        for src in sorted(profile_dir.rglob("*")):
            if not src.is_file():
                continue
            rel = src.relative_to(profile_dir)
            rel_posix = rel.as_posix()
            if "/" not in rel_posix and rel.name in wal_skip_names:
                continue
            dst = payload_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if "/" not in rel_posix and rel.name in sqlite_names:
                consolidated = _consolidate_sqlite_to_temp(src, tmp_path / rel.name)
                shutil.copy2(consolidated, dst)
                consolidated_dbs.append(f"profile/{rel_posix}")
            else:
                shutil.copy2(src, dst)

    manifest_entries: list[dict[str, Any]] = []
    txt_lines: list[str] = []
    for file_path in sorted(payload_dir.rglob("*")):
        if not file_path.is_file():
            continue
        rel_arch = file_path.relative_to(archive_dir).as_posix()
        digest = _sha256_file(file_path)
        size = file_path.stat().st_size
        manifest_entries.append({"path": rel_arch, "sha256": digest, "size": size})
        txt_lines.append(f"{digest}  {rel_arch}")

    metadata = {
        "schema_version": 1,
        "archived_at": _utc_now(),
        "source_path": str(profile_dir.resolve()),
        "reason": str(reason or "Mandatory preservation prior to preview replacement"),
        "source_inspection": inspection,
        "consolidated_sqlite": consolidated_dbs,
        "file_count": len(manifest_entries),
    }
    (archive_dir / ARCHIVE_META_JSON).write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (archive_dir / ARCHIVE_MANIFEST_JSON).write_text(
        json.dumps({"files": manifest_entries}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (archive_dir / ARCHIVE_MANIFEST_TXT).write_text("\n".join(txt_lines) + ("\n" if txt_lines else ""), encoding="utf-8")

    verification = verify_archive_manifest(archive_dir)
    return {
        "archive_dir": str(archive_dir),
        "manifest_json": str(archive_dir / ARCHIVE_MANIFEST_JSON),
        "manifest_txt": str(archive_dir / ARCHIVE_MANIFEST_TXT),
        "metadata_json": str(archive_dir / ARCHIVE_META_JSON),
        "verification": verification,
    }


def verify_archive_manifest(archive_dir: Path) -> dict[str, Any]:
    """Verify every file digest in SHA256SUMS.json and SQLite integrity in the archive."""
    archive_dir = Path(archive_dir)
    manifest_path = archive_dir / ARCHIVE_MANIFEST_JSON
    if not manifest_path.is_file():
        raise RuntimeError(f"Missing archive manifest: {manifest_path}")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = data.get("files")
    if not isinstance(files, list):
        raise RuntimeError("Invalid archive manifest format.")

    expected_paths = {str(entry["path"]) for entry in files}
    payload_dir = archive_dir / "profile"
    actual_paths = {
        p.relative_to(archive_dir).as_posix()
        for p in payload_dir.rglob("*")
        if p.is_file()
    } if payload_dir.exists() else set()
    extra_files = sorted(actual_paths - expected_paths)
    if extra_files:
        raise RuntimeError(f"Archive contains unlisted file(s): {extra_files}")

    verified = 0
    for entry in files:
        rel = str(entry["path"])
        target = archive_dir / rel
        if not target.is_file():
            raise RuntimeError(f"Archived file missing: {rel}")
        actual_sha = _sha256_file(target)
        if actual_sha != str(entry["sha256"]):
            raise RuntimeError(f"SHA-256 mismatch for {rel}: expected {entry['sha256']}, got {actual_sha}")
        if target.name in _DB_CANDIDATES:
            conn = sqlite3.connect(str(target), timeout=5.0)
            try:
                chk = conn.execute("PRAGMA integrity_check").fetchone()
                if not chk or str(chk[0]).lower() != "ok":
                    raise RuntimeError(f"Archived SQLite failed integrity_check: {chk}")
            finally:
                conn.close()
        verified += 1
    return {"ok": True, "verified_files": verified, "archive_dir": str(archive_dir)}


def delete_disposable_profile(profile_dir: Path) -> dict[str, Any]:
    """Allow deletion ONLY after inspect_profile confirms disposable_synthetic."""
    profile_dir = Path(profile_dir)
    info = inspect_profile(profile_dir)
    if info["classification"] == "absent":
        return {"deleted": False, "inspection": info}
    if info["classification"] != "disposable_synthetic":
        raise PermissionError(
            "Refused to delete protected profile "
            f"'{profile_dir}': " + "; ".join(info["reasons"])
        )
    shutil.rmtree(profile_dir)
    return {"deleted": True, "inspection": info}


def prepare_preview_profile(
    profiles_root: Path,
    *,
    prefix: str = "preview",
    existing_profile: Path | None = None,
    archive_root: Path | None = None,
    reason: str = "",
) -> dict[str, Any]:
    """Archive any existing protected profile cleanly and allocate a unique empty directory."""
    profiles_root = Path(profiles_root)
    profiles_root.mkdir(parents=True, exist_ok=True)
    archive_result = None
    existing_info = None
    if existing_profile is not None:
        existing_profile = Path(existing_profile)
        existing_info = inspect_profile(existing_profile)
        if existing_info["exists"] and existing_info["classification"] == "protected":
            if archive_root is None:
                raise PermissionError(
                    f"Existing profile '{existing_profile}' is protected and archive_root was not supplied."
                )
            archive_result = archive_profile(existing_profile, Path(archive_root), reason=reason)
        elif existing_info["exists"] and existing_info["classification"] == "disposable_synthetic" and archive_root is not None:
            archive_result = archive_profile(existing_profile, Path(archive_root), reason=reason or "Pre-rotation snapshot")

    new_name = f"{prefix}-{_utc_slug()}-{uuid.uuid4().hex[:6]}"
    new_dir = profiles_root / new_name
    new_leases = profiles_root / f"{new_name}-leases"
    new_dir.mkdir(parents=True, exist_ok=False)
    new_leases.mkdir(parents=True, exist_ok=False)
    return {
        "profile_dir": str(new_dir),
        "leases_dir": str(new_leases),
        "existing_inspection": existing_info,
        "archive": archive_result,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PUMA Canvas profile preservation utility")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_insp = sub.add_parser("inspect")
    p_insp.add_argument("profile_dir", type=Path)

    p_arch = sub.add_parser("archive")
    p_arch.add_argument("profile_dir", type=Path)
    p_arch.add_argument("archive_root", type=Path)
    p_arch.add_argument("--reason", default="")

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("archive_dir", type=Path)

    p_del = sub.add_parser("delete-disposable")
    p_del.add_argument("profile_dir", type=Path)

    p_prep = sub.add_parser("prepare-preview")
    p_prep.add_argument("profiles_root", type=Path)
    p_prep.add_argument("--prefix", default="preview")
    p_prep.add_argument("--existing-profile", type=Path, default=None)
    p_prep.add_argument("--archive-root", type=Path, default=None)
    p_prep.add_argument("--reason", default="")

    p_mark = sub.add_parser("mark-synthetic")
    p_mark.add_argument("profile_dir", type=Path)
    p_mark.add_argument("--created-by", default="preview_seed")
    p_mark.add_argument("--note", default="")

    args = parser.parse_args(argv)
    if args.cmd == "inspect":
        res = inspect_profile(args.profile_dir)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "archive":
        res = archive_profile(args.profile_dir, args.archive_root, reason=args.reason)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "verify":
        res = verify_archive_manifest(args.archive_dir)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "delete-disposable":
        res = delete_disposable_profile(args.profile_dir)
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "prepare-preview":
        res = prepare_preview_profile(
            args.profiles_root,
            prefix=args.prefix,
            existing_profile=args.existing_profile,
            archive_root=args.archive_root,
            reason=args.reason,
        )
        print(json.dumps(res, indent=2))
        return 0
    if args.cmd == "mark-synthetic":
        out = mark_synthetic_profile(args.profile_dir, created_by=args.created_by, note=args.note)
        print(json.dumps({"marker": str(out)}, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
