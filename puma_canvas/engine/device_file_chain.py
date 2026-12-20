"""Immutable receipts for genuine on-device files produced by executed actions.

Distinct from workstation-staged preparation (`puma_canvas.prepared_file_chain`):
this module never accepts workstation-origin markers, host file paths, or
gallery-position consumer fields, and requires a live size + SHA-256 probe on
the same physical/logical device immediately before consumer dispatch.
"""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import hmac
import json
import re
import shlex
import sqlite3
import subprocess
from typing import Any, Callable

from .file_input_contract import (
    exact_file_identity_inputs,
    gallery_input_notes,
    is_gallery_position_field,
)

SCHEMA = "canvas.device-file-receipt/1"
SOURCE = "device_produced_action"

_DIGEST_RE = re.compile(r"[0-9a-f]{64}")
_WIN_PATH_RE = re.compile(r"^[A-Za-z]:[\\/]")
_WORKSTATION_MARKERS = (
    "workstation_preparation",
    "workstation",
    "canvas.prepared-test-image",
    "prepare_test_image",
    "check_and_pack_test_image",
    "canvas_prepared_test_images",
)
_RECEIPT_COLUMNS = (
    "receipt_id",
    "scenario_run_id",
    "node_id",
    "attempt_receipt_id",
    "device_id",
    "device_serial_sha256",
    "epoch_id",
    "port",
    "device_path",
    "content_uri",
    "mime",
    "size_bytes",
    "sha256",
    "captured_utc",
    "source",
    "record_digest",
)


def _canonical_digest(value: Any) -> str:
    payload = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return sha256(payload).hexdigest()


def _require_non_empty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or value.strip() != value:
        raise ValueError(f"{label} must be a non-empty string without leading or trailing whitespace.")
    return value


def _require_hex64(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ValueError(f"{label} must be a 64-character lowercase hex SHA-256 digest.")
    return value


def _require_utc(value: Any, label: str) -> str:
    text = _require_non_empty(value, label)
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be a valid ISO-8601 UTC timestamp.") from exc
    if "T" not in text or dt.tzinfo is None or dt.utcoffset().total_seconds() != 0:
        raise ValueError(f"{label} must include 'T' and a UTC offset of zero.")
    return text


def _reject_workstation_origin(value: str, label: str) -> None:
    lowered = value.lower()
    for marker in _WORKSTATION_MARKERS:
        if marker in lowered:
            raise ValueError(
                f"{label} carries workstation-origin marker '{marker}' and cannot be recorded "
                "as a device-produced file receipt."
            )


_SAFE_DEVICE_PATH_RE = re.compile(r"^/[A-Za-z0-9._/\- +@:]+$")


def _validate_device_locations(device_path: Any, content_uri: Any) -> tuple[str, str]:
    if not isinstance(device_path, str) or not isinstance(content_uri, str):
        raise ValueError("device_path and content_uri must be strings.")
    if device_path.strip() != device_path or content_uri.strip() != content_uri:
        raise ValueError("device_path and content_uri must not have leading or trailing whitespace.")
    if not device_path and not content_uri:
        raise ValueError("At least one of device_path or content_uri is required.")
    if device_path:
        _reject_workstation_origin(device_path, "device_path")
        if _WIN_PATH_RE.match(device_path) or device_path.startswith("\\\\"):
            raise ValueError("device_path must be an on-device path, not a Windows workstation path.")
        if device_path.startswith("file://") or "://" in device_path:
            raise ValueError("device_path must be an absolute on-device POSIX path, not a URI.")
        if not device_path.startswith("/") or ".." in device_path.split("/"):
            raise ValueError("device_path must be a normalized absolute on-device path without '..'.")
        if not _SAFE_DEVICE_PATH_RE.match(device_path):
            raise ValueError("device_path contains disallowed shell metacharacters or control characters.")
    if content_uri:
        _reject_workstation_origin(content_uri, "content_uri")
        if not content_uri.startswith("content://"):
            raise ValueError("content_uri must use the Android 'content://' scheme.")
        if any(ord(ch) < 32 or ch in ";|&$`<>\"'\\" for ch in content_uri):
            raise ValueError("content_uri contains disallowed shell metacharacters or control characters.")
    return device_path, content_uri


def _compute_receipt_id(
    scenario_run_id: str,
    node_id: str,
    attempt_receipt_id: str,
    port: str,
) -> str:
    return "dfr-" + _canonical_digest([SCHEMA, scenario_run_id, node_id, attempt_receipt_id, port])


def _compute_record_digest(record: dict[str, Any]) -> str:
    body = {col: record[col] for col in _RECEIPT_COLUMNS if col != "record_digest"}
    body["schema"] = SCHEMA
    return _canonical_digest(body)


def ensure_schema(db: sqlite3.Connection) -> None:
    """Create the immutable device-produced file receipt table (additive, no implicit commit)."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS canvas_device_file_receipts (
            receipt_id TEXT PRIMARY KEY,
            scenario_run_id TEXT NOT NULL,
            node_id TEXT NOT NULL,
            attempt_receipt_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            device_serial_sha256 TEXT NOT NULL,
            epoch_id TEXT NOT NULL,
            port TEXT NOT NULL,
            device_path TEXT NOT NULL,
            content_uri TEXT NOT NULL,
            mime TEXT NOT NULL,
            size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
            sha256 TEXT NOT NULL,
            captured_utc TEXT NOT NULL,
            source TEXT NOT NULL CHECK(source = 'device_produced_action'),
            record_digest TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE INDEX IF NOT EXISTS canvas_device_file_receipts_run_node
        ON canvas_device_file_receipts(scenario_run_id, node_id)
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS canvas_device_file_receipts_no_update
        BEFORE UPDATE ON canvas_device_file_receipts
        BEGIN SELECT RAISE(ABORT, 'Device file receipt is immutable'); END
    """)
    db.execute("""
        CREATE TRIGGER IF NOT EXISTS canvas_device_file_receipts_no_delete
        BEFORE DELETE ON canvas_device_file_receipts
        BEGIN SELECT RAISE(ABORT, 'Device file receipt cannot be deleted'); END
    """)


def _row_to_dict(row: sqlite3.Row | tuple) -> dict[str, Any]:
    if isinstance(row, sqlite3.Row):
        return {col: row[col] for col in _RECEIPT_COLUMNS}
    return {col: row[idx] for idx, col in enumerate(_RECEIPT_COLUMNS)}


def record_produced_file(
    db: sqlite3.Connection,
    *,
    scenario_run_id: str,
    node_id: str,
    attempt_receipt_id: str,
    device_id: str,
    device_serial_sha256: str,
    epoch_id: str,
    port: str = "output",
    device_path: str = "",
    content_uri: str = "",
    mime: str = "application/octet-stream",
    size_bytes: int,
    sha256: str,
    captured_utc: str,
    source: str = SOURCE,
) -> dict[str, Any]:
    """Record an immutable on-device produced file receipt. Idempotent on exact duplicate."""
    ensure_schema(db)
    scenario_run_id = _require_non_empty(scenario_run_id, "scenario_run_id")
    node_id = _require_non_empty(node_id, "node_id")
    attempt_receipt_id = _require_non_empty(attempt_receipt_id, "attempt_receipt_id")
    device_id = _require_non_empty(device_id, "device_id")
    device_serial_sha256 = _require_hex64(device_serial_sha256, "device_serial_sha256")
    epoch_id = _require_non_empty(epoch_id, "epoch_id")
    port = _require_non_empty(port, "port")
    mime = _require_non_empty(mime, "mime")
    captured_utc = _require_utc(captured_utc, "captured_utc")
    if source != SOURCE:
        if isinstance(source, str):
            _reject_workstation_origin(source, "source")
        raise ValueError(f"source must be '{SOURCE}', never workstation preparation or another origin.")
    _reject_workstation_origin(attempt_receipt_id, "attempt_receipt_id")
    _reject_workstation_origin(port, "port")
    _reject_workstation_origin(mime, "mime")
    device_path, content_uri = _validate_device_locations(device_path, content_uri)
    if type(size_bytes) is not int or size_bytes < 0:
        raise ValueError("size_bytes must be a non-negative integer.")
    sha256_hex = _require_hex64(sha256, "sha256")

    receipt_id = _compute_receipt_id(scenario_run_id, node_id, attempt_receipt_id, port)
    record: dict[str, Any] = {
        "receipt_id": receipt_id,
        "scenario_run_id": scenario_run_id,
        "node_id": node_id,
        "attempt_receipt_id": attempt_receipt_id,
        "device_id": device_id,
        "device_serial_sha256": device_serial_sha256,
        "epoch_id": epoch_id,
        "port": port,
        "device_path": device_path,
        "content_uri": content_uri,
        "mime": mime,
        "size_bytes": size_bytes,
        "sha256": sha256_hex,
        "captured_utc": captured_utc,
        "source": SOURCE,
    }
    record["record_digest"] = _compute_record_digest(record)

    existing = db.execute(
        f"SELECT {','.join(_RECEIPT_COLUMNS)} FROM canvas_device_file_receipts WHERE receipt_id=?",
        (receipt_id,),
    ).fetchone()
    if existing is not None:
        existing_record = _row_to_dict(existing)
        if existing_record == record:
            return {"schema": SCHEMA, **existing_record}
        raise ValueError(
            f"Conflicting device file receipt already exists for receipt_id '{receipt_id}'."
        )

    placeholders = ",".join("?" for _ in _RECEIPT_COLUMNS)
    db.execute(
        f"INSERT INTO canvas_device_file_receipts({','.join(_RECEIPT_COLUMNS)}) VALUES ({placeholders})",
        tuple(record[col] for col in _RECEIPT_COLUMNS),
    )
    return {"schema": SCHEMA, **record}


def _table_exists(db: sqlite3.Connection, table_name: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def resolve_and_verify_consumer_input(
    db: sqlite3.Connection,
    *,
    receipt_id: str,
    consumer_device_id: str,
    consumer_device_serial_sha256: str,
    consumer_app_id: str,
    consumer_action_id: str,
    consumer_field: str,
    live_probe: Callable[[str, str], dict[str, Any]],
    target: dict[str, Any] | None = None,
    definition: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fail-closed binding check before dispatching a device-produced file to a consumer."""
    receipt_id = _require_non_empty(receipt_id, "receipt_id")
    consumer_device_id = _require_non_empty(consumer_device_id, "consumer_device_id")
    consumer_device_serial_sha256 = _require_hex64(
        consumer_device_serial_sha256, "consumer_device_serial_sha256"
    )
    consumer_app_id = _require_non_empty(consumer_app_id, "consumer_app_id")
    consumer_action_id = _require_non_empty(consumer_action_id, "consumer_action_id")
    consumer_field = _require_non_empty(consumer_field, "consumer_field")
    if not callable(live_probe):
        raise ValueError("live_probe must be a callable returning {'size_bytes': int, 'sha256': str}.")

    if target is not None:
        if not isinstance(target, dict):
            raise ValueError("target must be a dict when supplied.")
        tgt_app = target.get("app_id")
        tgt_act = target.get("action_id")
        if (tgt_app is not None and tgt_app != consumer_app_id) or (
            tgt_act is not None and tgt_act != consumer_action_id
        ):
            raise ValueError("target app_id/action_id does not match consumer app/action identity.")
        eff_target = dict(target)
        eff_target.setdefault("app_id", consumer_app_id)
        eff_target.setdefault("action_id", consumer_action_id)
    else:
        eff_target = {"app_id": consumer_app_id, "action_id": consumer_action_id}

    if is_gallery_position_field(
        consumer_app_id, consumer_action_id, consumer_field, definition=definition
    ) or (
        isinstance(definition, dict)
        and consumer_field in gallery_input_notes(eff_target, definition)
        and consumer_field not in exact_file_identity_inputs(eff_target, definition)
    ):
        raise ValueError(
            f"Gallery-position field '{consumer_field}' on '{consumer_app_id}.{consumer_action_id}' "
            "cannot consume an exact device-file receipt."
        )

    if not _table_exists(db, "canvas_device_file_receipts"):
        raise ValueError(f"Device file receipt '{receipt_id}' not found.")

    row = db.execute(
        f"SELECT {','.join(_RECEIPT_COLUMNS)} FROM canvas_device_file_receipts WHERE receipt_id=?",
        (receipt_id,),
    ).fetchone()
    if row is None:
        raise ValueError(f"Device file receipt '{receipt_id}' not found.")

    record = _row_to_dict(row)
    if record["source"] != SOURCE:
        raise ValueError("Device file receipt has invalid source; refusing non-device origin.")
    _reject_workstation_origin(str(record["source"]), "source")
    _reject_workstation_origin(str(record["device_path"]), "device_path")
    _reject_workstation_origin(str(record["content_uri"]), "content_uri")

    if type(record["size_bytes"]) is not int or record["size_bytes"] < 0:
        raise ValueError("Stored device file receipt has invalid size_bytes.")
    _require_hex64(record["sha256"], "stored sha256")
    _require_hex64(record["device_serial_sha256"], "stored device_serial_sha256")
    if not record["device_path"] and not record["content_uri"]:
        raise ValueError("Stored device file receipt has neither device_path nor content_uri.")

    expected_id = _compute_receipt_id(
        record["scenario_run_id"],
        record["node_id"],
        record["attempt_receipt_id"],
        record["port"],
    )
    expected_digest = _compute_record_digest(record)
    if not (
        hmac.compare_digest(str(record["receipt_id"]), expected_id)
        and isinstance(record["record_digest"], str)
        and hmac.compare_digest(record["record_digest"], expected_digest)
    ):
        raise ValueError("Device file receipt integrity check failed (tampered receipt record).")

    if record["device_id"] != consumer_device_id:
        raise ValueError(
            f"Cross-device file receipt rejected: produced on '{record['device_id']}', "
            f"consumer is '{consumer_device_id}'."
        )
    if not hmac.compare_digest(record["device_serial_sha256"], consumer_device_serial_sha256):
        raise ValueError("Cross-device file receipt rejected: device_serial_sha256 mismatch.")

    probe = live_probe(record["device_path"], record["content_uri"])
    if not isinstance(probe, dict):
        raise ValueError("Live device file probe failed: expected a dict with size_bytes and sha256.")
    probe_size = probe.get("size_bytes")
    probe_sha = probe.get("sha256")
    if type(probe_size) is not int or probe_size < 0:
        raise ValueError("Live device file probe failed: missing or invalid size_bytes.")
    if not isinstance(probe_sha, str) or not _DIGEST_RE.fullmatch(probe_sha):
        raise ValueError("Live device file probe failed: missing or invalid sha256.")
    if probe_size != record["size_bytes"]:
        raise ValueError(
            f"Live device file size mismatch: expected {record['size_bytes']}, observed {probe_size}."
        )
    if not hmac.compare_digest(probe_sha, record["sha256"]):
        raise ValueError("Live device file SHA-256 mismatch: file on device drifted from receipt.")

    return {
        "schema": SCHEMA,
        "verified": True,
        "receipt_id": record["receipt_id"],
        "record_digest": record["record_digest"],
        "source": record["source"],
        "scenario_run_id": record["scenario_run_id"],
        "producer_node_id": record["node_id"],
        "attempt_receipt_id": record["attempt_receipt_id"],
        "port": record["port"],
        "device_id": record["device_id"],
        "device_serial_sha256": record["device_serial_sha256"],
        "epoch_id": record["epoch_id"],
        "device_path": record["device_path"],
        "content_uri": record["content_uri"],
        "mime": record["mime"],
        "size_bytes": record["size_bytes"],
        "sha256": record["sha256"],
        "captured_utc": record["captured_utc"],
        "consumer_app_id": consumer_app_id,
        "consumer_action_id": consumer_action_id,
        "consumer_field": consumer_field,
        "live_probe_verified": True,
    }


def probe_device_file_adb(
    serial: str,
    device_path: str,
    content_uri: str = "",
) -> dict[str, Any] | None:
    """Measure live size_bytes and SHA-256 of an on-device POSIX file via ADB."""
    target_path = str(device_path or "").strip()
    if not target_path:
        return None
    if not serial or not str(serial).strip():
        raise ValueError("ADB serial is required for live device file probing.")
    _validate_device_locations(target_path, "")
    quoted_path = shlex.quote(target_path)
    sz = int(
        subprocess.check_output(
            ["adb", "-s", str(serial).strip(), "shell", "stat", "-c", "%s", quoted_path],
            text=True,
            encoding="utf-8",
            timeout=10,
        ).strip()
    )
    dg_line = subprocess.check_output(
        ["adb", "-s", str(serial).strip(), "shell", "sha256sum", quoted_path],
        text=True,
        encoding="utf-8",
        timeout=20,
    ).strip()
    dg = dg_line.split()[0].lower() if dg_line else ""
    return {"size_bytes": sz, "sha256": dg}


def _looks_like_device_path_or_uri(value: str) -> tuple[str, str]:
    text = value.strip()
    if not text or any(ord(ch) < 32 for ch in text):
        return "", ""
    if text.startswith("content://"):
        return "", text
    if (
        text.startswith("/")
        and not text.startswith("//")
        and not _WIN_PATH_RE.match(text)
        and "://" not in text
        and ".." not in text.split("/")
        and _SAFE_DEVICE_PATH_RE.match(text)
    ):
        return text, ""
    return "", ""


def _candidate_from_mapping(raw: dict[str, Any], default_port: str = "output") -> dict[str, Any] | None:
    dev_path = str(
        raw.get("device_path")
        or raw.get("output_path")
        or raw.get("file_path")
        or raw.get("path")
        or ""
    ).strip()
    content_uri = str(
        raw.get("content_uri")
        or raw.get("uri")
        or ""
    ).strip()
    if not dev_path and not content_uri:
        nested = raw.get("produced_file")
        if isinstance(nested, dict):
            return _candidate_from_mapping(nested, default_port=default_port)
        if isinstance(nested, str):
            dev_path, content_uri = _looks_like_device_path_or_uri(nested)
    if dev_path and dev_path.startswith("content://") and not content_uri:
        content_uri, dev_path = dev_path, ""
    if dev_path:
        clean_p, _ = _looks_like_device_path_or_uri(dev_path)
        dev_path = clean_p
    if content_uri and not content_uri.startswith("content://"):
        content_uri = ""
    if not dev_path and not content_uri:
        return None
    cand: dict[str, Any] = {
        "port": str(raw.get("port") or default_port).strip() or default_port,
        "device_path": dev_path,
        "content_uri": content_uri,
        "mime": str(raw.get("mime") or raw.get("mime_type") or "application/octet-stream").strip() or "application/octet-stream",
    }
    raw_size = raw.get("size_bytes")
    if type(raw_size) is int and raw_size >= 0:
        cand["size_bytes"] = raw_size
    raw_sha = raw.get("sha256")
    if isinstance(raw_sha, str) and _DIGEST_RE.fullmatch(raw_sha.strip().lower()):
        cand["sha256"] = raw_sha.strip().lower()
    return cand


def extract_produced_file_candidates(
    result: Any,
    *,
    step: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Extract on-device produced file candidates from action return values and producer metadata."""
    candidates: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()

    def _add(item: dict[str, Any] | None) -> None:
        if not item:
            return
        key = (item["port"], item["device_path"], item["content_uri"])
        if key not in seen:
            seen.add(key)
            candidates.append(item)

    if isinstance(result, str):
        dev_path, content_uri = _looks_like_device_path_or_uri(result)
        if dev_path or content_uri:
            _add({
                "port": "output",
                "device_path": dev_path,
                "content_uri": content_uri,
                "mime": "application/octet-stream",
            })
    elif isinstance(result, dict):
        nested_list = result.get("produced_files")
        if isinstance(nested_list, list):
            for entry in nested_list:
                if isinstance(entry, dict):
                    _add(_candidate_from_mapping(entry))
                elif isinstance(entry, str):
                    dev_path, content_uri = _looks_like_device_path_or_uri(entry)
                    if dev_path or content_uri:
                        _add({
                            "port": "output",
                            "device_path": dev_path,
                            "content_uri": content_uri,
                            "mime": "application/octet-stream",
                        })
        _add(_candidate_from_mapping(result))
    elif isinstance(result, (tuple, list)):
        for idx, elem in enumerate(result):
            port_name = "output" if idx == 0 else f"output_{idx}"
            if isinstance(elem, dict):
                _add(_candidate_from_mapping(elem, default_port=port_name))
            elif isinstance(elem, str):
                dev_path, content_uri = _looks_like_device_path_or_uri(elem)
                if dev_path or content_uri:
                    _add({
                        "port": port_name,
                        "device_path": dev_path,
                        "content_uri": content_uri,
                        "mime": "application/octet-stream",
                    })

    for meta_src in (
        (step or {}).get("produced_file_output") if isinstance(step, dict) else None,
        (config or {}).get("producer_outputs") if isinstance(config, dict) else None,
    ):
        if isinstance(meta_src, dict):
            _add(_candidate_from_mapping(meta_src))
        elif isinstance(meta_src, list):
            for idx, entry in enumerate(meta_src):
                if isinstance(entry, dict):
                    _add(_candidate_from_mapping(entry, default_port="output" if idx == 0 else f"output_{idx}"))
    return candidates


def list_produced_files(db: sqlite3.Connection, scenario_run_id: str, node_id: str = "") -> list[dict[str, Any]]:
    """List immutable device-produced file receipts recorded for a run (optionally filtered by node)."""
    if not _table_exists(db, "canvas_device_file_receipts"):
        return []
    if node_id:
        rows = db.execute(
            f"SELECT {','.join(_RECEIPT_COLUMNS)} FROM canvas_device_file_receipts "
            "WHERE scenario_run_id=? AND node_id=? ORDER BY port ASC",
            (scenario_run_id, node_id),
        ).fetchall()
    else:
        rows = db.execute(
            f"SELECT {','.join(_RECEIPT_COLUMNS)} FROM canvas_device_file_receipts "
            "WHERE scenario_run_id=? ORDER BY node_id ASC, port ASC",
            (scenario_run_id,),
        ).fetchall()
    return [{"schema": SCHEMA, **_row_to_dict(r)} for r in rows]
