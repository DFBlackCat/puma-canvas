"""Append-only hash-chained attempt & interruption ledger with honest integrity verification."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

GENESIS_HASH = "0" * 64
INTEGRITY_LIMITATIONS = (
    "Local append-only JSONL ledger with SHA-256 hash-chaining and artifact digests. "
    "This detects accidental alteration or post-hoc partial edits, but does not prevent "
    "an adversary with unrestricted local filesystem write access from rewriting the full "
    "chain unless anchored off-host."
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


class AppendOnlyLedger:
    """Append-only hash-chained JSONL recorder for execution attempts, interruptions, and reconciliations."""

    def __init__(self, run_dir: Path, run_metadata: dict[str, Any] | None = None, *, durable: bool = False):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.run_dir / "ledger.jsonl"
        self.manifest_path = self.run_dir / "ledger_manifest.json"
        self.run_metadata = dict(run_metadata or {})
        self.durable = durable
        self.seq = 0
        self.head_sha256 = GENESIS_HASH
        self.first_utc = ""
        if self.ledger_path.is_file():
            for line in self.ledger_path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                self.seq = int(row.get("seq") or (self.seq + 1))
                self.head_sha256 = str(row.get("entry_sha256") or self.head_sha256)
                if not self.first_utc and row.get("utc"):
                    self.first_utc = str(row["utc"])

    def append(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Append one hash-chained event row cleanly to ledger.jsonl."""
        self.seq += 1
        utc = _now()
        if not self.first_utc:
            self.first_utc = utc
        body = {
            "seq": self.seq,
            "utc": utc,
            "event_type": str(event_type),
            "prev_sha256": self.head_sha256,
            **{k: v for k, v in payload.items() if k not in {"seq", "utc", "event_type", "prev_sha256", "entry_sha256"}},
        }
        entry_sha256 = hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()
        row = {**body, "entry_sha256": entry_sha256}
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            fh.flush()
            if self.durable:
                os.fsync(fh.fileno())
        self.head_sha256 = entry_sha256
        return row

    def write_manifest(self) -> dict[str, Any]:
        """Write/update ledger_manifest.json with current chain head and artifact SHA-256 digests."""
        if self.durable and self.ledger_path.is_file():
            with self.ledger_path.open("r+b") as stream:
                os.fsync(stream.fileno())
        artifacts: dict[str, str] = {}
        for p in sorted(self.run_dir.iterdir()):
            if not p.is_file() or p.name in {"ledger_manifest.json", "ledger_manifest.tmp"}:
                continue
            artifacts[p.name] = _file_sha256(p)
        manifest = {
            "schema_version": 1,
            "storage_kind": "append_only_hash_chained_jsonl",
            "run_id": self.run_metadata.get("run_id") or self.run_dir.name,
            "app_id": self.run_metadata.get("app_id", ""),
            "app_package": self.run_metadata.get("app_package", ""),
            "app_version": self.run_metadata.get("observed_app_version", ""),
            "supported_version": self.run_metadata.get("supported_version", ""),
            "commit": self.run_metadata.get("commit", ""),
            "registry_version": self.run_metadata.get("registry_version", 1),
            "entry_count": self.seq,
            "head_sha256": self.head_sha256,
            "first_utc": self.first_utc,
            "last_utc": _now(),
            "artifact_sha256": artifacts,
            "integrity_guarantee": INTEGRITY_LIMITATIONS,
        }
        tmp = self.manifest_path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            json.dump(manifest, stream, indent=2, ensure_ascii=False)
            if self.durable:
                stream.flush()
                os.fsync(stream.fileno())
        tmp.replace(self.manifest_path)
        return manifest


def verify_ledger(run_dir: Path, *, check_manifest: bool = True) -> dict[str, Any]:
    """Verify hash-chain integrity of ledger.jsonl and artifact digests recorded in ledger_manifest.json."""
    run_dir = Path(run_dir)
    ledger_path = run_dir / "ledger.jsonl"
    manifest_path = run_dir / "ledger_manifest.json"
    if not ledger_path.is_file():
        return {"present": False, "valid": False, "entry_count": 0, "head_sha256": "", "errors": ["ledger.jsonl not present"]}

    errors: list[str] = []
    expected_prev = GENESIS_HASH
    expected_seq = 0
    for line_no, raw_line in enumerate(ledger_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        if not raw_line.strip():
            continue
        try:
            row = json.loads(raw_line)
        except ValueError as err:
            errors.append(f"Line {line_no}: invalid JSON ({err})")
            break
        expected_seq += 1
        if int(row.get("seq") or 0) != expected_seq:
            errors.append(f"Line {line_no}: expected seq {expected_seq}, got {row.get('seq')}")
        if row.get("prev_sha256") != expected_prev:
            errors.append(f"Line {line_no}: prev_sha256 mismatch (expected {expected_prev[:12]}...)")
        recorded_hash = str(row.get("entry_sha256") or "")
        body = {k: v for k, v in row.items() if k != "entry_sha256"}
        recomputed = hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()
        if recorded_hash != recomputed:
            errors.append(f"Line {line_no}: entry_sha256 tampered or corrupted")
        expected_prev = recorded_hash

    if check_manifest and manifest_path.is_file():
        try:
            mf = json.loads(manifest_path.read_text(encoding="utf-8"))
            if mf.get("head_sha256") != expected_prev:
                errors.append("Manifest head_sha256 does not match ledger.jsonl head.")
            if int(mf.get("entry_count") or 0) != expected_seq:
                errors.append("Manifest entry_count mismatch.")
            for name, exp_sha in (mf.get("artifact_sha256") or {}).items():
                if name == "ledger.jsonl":
                    # ledger.jsonl hash is recorded at manifest write time; still verify on disk
                    pass
                target = run_dir / name
                if not target.is_file():
                    errors.append(f"Missing artifact '{name}' recorded in manifest.")
                elif _file_sha256(target) != exp_sha:
                    errors.append(f"Artifact digest mismatch for '{name}'.")
        except (OSError, ValueError) as err:
            errors.append(f"Manifest read error: {err}")

    return {
        "present": True,
        "valid": len(errors) == 0,
        "entry_count": expected_seq,
        "head_sha256": expected_prev,
        "errors": errors,
        "integrity_guarantee": INTEGRITY_LIMITATIONS,
    }
