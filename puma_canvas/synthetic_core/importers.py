"""Safe importers for user-supplied datasets and local media files.

Every imported record and bundle item is strictly tagged with
``content_origin="user_supplied"`` so user-provided material is never silently
relabelled as synthetically generated.
"""

from __future__ import annotations

import csv
import io
import json
import mimetypes
import re
from pathlib import Path
from typing import Any

from .spec import (
    CORE_IMPORT_MANIFEST_SCHEMA,
    CORE_VERSION,
    MANIFEST_FILENAME,
    NO_IMPORT_MUTATION_STATEMENT,
    BundleItem,
    ImportedDataset,
    Manifest,
    ProvenanceRecord,
    canonical_compact_sha256,
    canonical_json_bytes,
    ensure_within_directory,
    sanitise_filename,
    sha256_bytes,
    sha256_file,
    validate_relative_bundle_path,
)

MAX_TEXT_BYTES = 20 * 1024 * 1024  # 20 MiB
MAX_MEDIA_BYTES = 100 * 1024 * 1024  # 100 MiB
MAX_ROWS = 50_000
MAX_DIR_FILES = 500

SUPPORTED_KINDS: tuple[str, ...] = ("auto", "csv", "json", "jsonl", "text", "media")
TEXT_EXTENSIONS = frozenset({".txt", ".md"})
MEDIA_EXTENSIONS = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".wav", ".mp3", ".mp4", ".svg", ".pdf"}
)

_MIME_MAP: dict[str, str] = {
    ".csv": "text/csv; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".jsonl": "application/x-ndjson; charset=utf-8",
    ".ndjson": "application/x-ndjson; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
    ".svg": "image/svg+xml",
    ".pdf": "application/pdf",
}

_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "sender": ("sender", "from", "author", "sender_id", "sender_name"),
    "recipient": ("recipient", "to", "recipient_id", "recipient_name", "target"),
    "body": ("body", "message", "text", "content", "note", "summary"),
    "timestamp": ("timestamp", "timestamp_utc", "time", "date", "datetime", "created_at", "sent_at"),
    "app": ("app", "app_id", "application", "channel", "source_app"),
    "action": ("action", "action_id", "event", "event_type", "activity"),
    "url": ("url", "url_string", "link", "href"),
    "role": ("role", "target_role", "device_role", "role_id"),
}


def _guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _MIME_MAP:
        return _MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _user_supplied_provenance(*, activity_outcome: str = "not_attempted") -> ProvenanceRecord:
    return ProvenanceRecord(
        content_origin="user_supplied",
        execution_method="not_executed",
        device_environment="none",
        activity_outcome=activity_outcome,
        observed_evidence=[],
        practitioner_verdict="unreviewed",
    )


def _warning(
    code: str,
    message: str,
    *,
    source: str,
    row_index: int | None = None,
    severity: str = "warning",
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "code": code,
        "severity": severity,
        "message": message,
        "source": source,
    }
    if row_index is not None:
        entry["row_index"] = row_index
    return entry


def detect_import_kind(path: str | Path) -> str:
    """Detect import kind (``csv``, ``json``, ``jsonl``, ``text``, or ``media``)."""
    target = Path(path)
    if target.is_dir():
        return "media"
    ext = target.suffix.lower()
    if ext == ".csv":
        return "csv"
    if ext == ".json":
        return "json"
    if ext in (".jsonl", ".ndjson"):
        return "jsonl"
    if ext in TEXT_EXTENSIONS:
        return "text"
    if ext in MEDIA_EXTENSIONS:
        return "media"
    raise ValueError(
        f"Unsupported input file extension {ext!r} for {target.name!r}. "
        "Specify --kind explicitly or provide a CSV, JSON, JSONL, TXT, MD, or supported media file."
    )


def _read_safe_text(path: Path, *, max_bytes: int) -> tuple[bytes, str]:
    size = path.stat().st_size
    if size > max_bytes:
        raise ValueError(
            f"Text input {path.name!r} ({size} bytes) exceeds maximum limit of {max_bytes} bytes."
        )
    raw = path.read_bytes()
    if b"\x00" in raw[:8192]:
        raise ValueError(
            f"Input {path.name!r} contains null bytes and appears to be binary rather than text."
        )
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"Input {path.name!r} is not valid UTF-8 or UTF-8-SIG text: {exc}"
        ) from exc
    return raw, decoded


def _normalise_key(key: str) -> str:
    return re.sub(r"[\s\-]+", "_", key.lstrip("\ufeff").strip().lower())


def _extract_normalised_fields(raw_row: dict[str, Any]) -> dict[str, Any]:
    lowered = {_normalise_key(str(k)): v for k, v in raw_row.items() if k is not None}
    normalised: dict[str, Any] = {}
    for canonical_name, aliases in _COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in lowered and lowered[alias] not in (None, ""):
                normalised[canonical_name] = lowered[alias]
                break
    return normalised


def _build_imported_record(
    *,
    item_index: int,
    source_filename: str,
    raw_row: Any,
    row_index: int | None,
    default_role: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    item_id = f"imp_{item_index:04d}"
    normalised = _extract_normalised_fields(raw_row) if isinstance(raw_row, dict) else {}

    if "body" in normalised and ("sender" in normalised or "recipient" in normalised):
        record_kind = "conversation_message"
    elif "app" in normalised or "action" in normalised or "url" in normalised:
        record_kind = "activity_event"
    elif isinstance(raw_row, dict):
        record_kind = "record"
    else:
        record_kind = "text_block"

    record: dict[str, Any] = {
        "item_id": item_id,
        "record_kind": record_kind,
        "content_origin": "user_supplied",
        "is_synthetic": False,
        "source_filename": source_filename,
        "row_index": row_index,
        "normalised": normalised,
        "raw_row": raw_row,
    }

    suggested: dict[str, Any] | None = None
    role = str(normalised.get("role") or default_role)
    prov = _user_supplied_provenance(activity_outcome="planned").to_dict()
    if "url" in normalised:
        suggested = {
            "action_intent_id": f"act_{item_index:04d}",
            "source_item_id": item_id,
            "target_role": role,
            "app_id": str(normalised.get("app") or "google_chrome"),
            "action_id": str(normalised.get("action") or "visit_url"),
            "inputs": {"url_string": str(normalised["url"])},
            "label": f"Review imported URL action ({item_id})",
            "provenance": prov,
        }
    elif "app" in normalised and "action" in normalised:
        suggested = {
            "action_intent_id": f"act_{item_index:04d}",
            "source_item_id": item_id,
            "target_role": role,
            "app_id": str(normalised["app"]),
            "action_id": str(normalised["action"]),
            "inputs": {
                k: v for k, v in normalised.items() if k not in ("app", "action", "role")
            },
            "label": f"Review imported {normalised['app']}.{normalised['action']} ({item_id})",
            "provenance": prov,
        }
    elif "body" in normalised:
        suggested = {
            "action_intent_id": f"act_{item_index:04d}",
            "source_item_id": item_id,
            "target_role": role,
            "app_id": str(normalised.get("app") or "messages"),
            "action_id": str(normalised.get("action") or "compose_draft"),
            "inputs": {
                k: v for k, v in normalised.items() if k in ("sender", "recipient", "body", "timestamp")
            },
            "label": f"Review imported message draft ({item_id})",
            "provenance": prov,
        }
    return record, suggested


def _parse_csv(
    text: str,
    source_name: str,
    warnings: list[dict[str, Any]],
) -> list[tuple[int, dict[str, Any]]]:
    rows: list[tuple[int, dict[str, Any]]] = []
    if not text.strip():
        warnings.append(
            _warning("csv_empty", f"CSV file {source_name!r} contained no records.", source=source_name)
        )
        return rows

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header_row = next(reader)
    except (StopIteration, csv.Error) as exc:
        warnings.append(
            _warning("csv_header_error", f"Could not parse CSV header: {exc}", source=source_name, row_index=1)
        )
        return rows

    headers = [h.strip() if h.strip() else f"column_{idx + 1}" for idx, h in enumerate(header_row)]

    def _consume_cells(line_no: int, cells: list[str]) -> None:
        if not cells or all(not c.strip() for c in cells):
            return
        row_dict: dict[str, Any] = {}
        for idx, col_name in enumerate(headers):
            row_dict[col_name] = cells[idx] if idx < len(cells) else ""
        if len(cells) > len(headers):
            extras = cells[len(headers) :]
            row_dict["_extra_columns"] = extras
            warnings.append(
                _warning(
                    "csv_extra_columns",
                    f"Row {line_no} has {len(cells)} columns; header has {len(headers)}.",
                    source=source_name,
                    row_index=line_no,
                )
            )
        elif len(cells) < len(headers):
            warnings.append(
                _warning(
                    "csv_missing_columns",
                    f"Row {line_no} has {len(cells)} columns; header has {len(headers)}.",
                    source=source_name,
                    row_index=line_no,
                )
            )
        rows.append((line_no, row_dict))

    last_physical_line = reader.line_num
    try:
        while True:
            if len(rows) >= MAX_ROWS:
                warnings.append(
                    _warning(
                        "row_limit_reached",
                        f"Stopped after {MAX_ROWS} rows in {source_name!r}.",
                        source=source_name,
                        row_index=last_physical_line,
                    )
                )
                break
            try:
                cells = next(reader)
            except StopIteration:
                break
            last_physical_line = reader.line_num
            _consume_cells(last_physical_line, cells)
    except csv.Error as exc:
        # Fall back to line-by-line recovery so malformed quoting never discards valid lines.
        err_line = max(last_physical_line + 1, reader.line_num)
        warnings.append(
            _warning(
                "csv_parse_error",
                f"Malformed CSV quoting near line {err_line}: {exc}",
                source=source_name,
                row_index=err_line,
            )
        )
        physical_lines = text.splitlines()
        for fallback_no in range(last_physical_line + 1, len(physical_lines) + 1):
            if len(rows) >= MAX_ROWS:
                break
            raw_line = physical_lines[fallback_no - 1]
            if not raw_line.strip():
                continue
            try:
                parsed_line = next(csv.reader([raw_line], strict=True))
                _consume_cells(fallback_no, parsed_line)
            except csv.Error as line_exc:
                warnings.append(
                    _warning(
                        "csv_row_skipped",
                        f"Skipped malformed row {fallback_no}: {line_exc}",
                        source=source_name,
                        row_index=fallback_no,
                    )
                )
                rows.append((fallback_no, {"_raw_line": raw_line, "_malformed": True}))

    return rows


def _parse_json(
    text: str,
    source_name: str,
    warnings: list[dict[str, Any]],
) -> list[tuple[int, Any]]:
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {source_name!r}: {exc}") from exc

    if isinstance(parsed, list):
        if len(parsed) > MAX_ROWS:
            warnings.append(
                _warning(
                    "row_limit_reached",
                    f"Truncated JSON list after {MAX_ROWS} entries in {source_name!r}.",
                    source=source_name,
                )
            )
            parsed = parsed[:MAX_ROWS]
        return [(idx + 1, entry) for idx, entry in enumerate(parsed)]
    if isinstance(parsed, dict):
        for list_key in ("items", "records", "messages", "events", "rows"):
            if isinstance(parsed.get(list_key), list):
                seq = parsed[list_key][:MAX_ROWS]
                if len(parsed[list_key]) > MAX_ROWS:
                    warnings.append(
                        _warning(
                            "row_limit_reached",
                            f"Truncated '{list_key}' list after {MAX_ROWS} entries in {source_name!r}.",
                            source=source_name,
                        )
                    )
                return [(idx + 1, entry) for idx, entry in enumerate(seq)]
        return [(1, parsed)]
    warnings.append(
        _warning(
            "json_scalar_root",
            f"JSON root in {source_name!r} was {type(parsed).__name__}; wrapped as value.",
            source=source_name,
            row_index=1,
        )
    )
    return [(1, {"value": parsed})]


def _parse_jsonl(
    text: str,
    source_name: str,
    warnings: list[dict[str, Any]],
) -> list[tuple[int, Any]]:
    rows: list[tuple[int, Any]] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        if len(rows) >= MAX_ROWS:
            warnings.append(
                _warning(
                    "row_limit_reached",
                    f"Stopped after {MAX_ROWS} lines in {source_name!r}.",
                    source=source_name,
                    row_index=line_no,
                )
            )
            break
        try:
            value = json.loads(raw_line)
        except json.JSONDecodeError as exc:
            warnings.append(
                _warning(
                    "jsonl_parse_error",
                    f"Malformed JSON on line {line_no}: {exc}",
                    source=source_name,
                    row_index=line_no,
                )
            )
            rows.append((line_no, {"_raw_line": raw_line, "_malformed": True}))
            continue
        rows.append((line_no, value if isinstance(value, dict) else {"value": value}))
    return rows


def _parse_text(text: str, source_name: str) -> list[tuple[int, dict[str, Any]]]:
    rows: list[tuple[int, dict[str, Any]]] = []
    blocks = [b.strip() for b in re.split(r"\r?\n\s*\r?\n", text) if b.strip()]
    if not blocks and text.strip():
        blocks = [text.strip()]
    for idx, block in enumerate(blocks[:MAX_ROWS], start=1):
        rows.append((idx, {"body": block, "source": source_name}))
    return rows


def _allocate_unique_rel_path(dest_root: Path, base_rel: str, used: set[str]) -> str:
    norm = validate_relative_bundle_path(base_rel)
    if norm not in used:
        used.add(norm)
        return norm
    path_obj = Path(norm)
    stem = path_obj.stem
    suffix = path_obj.suffix
    parent = path_obj.parent
    counter = 2
    while True:
        candidate = (parent / f"{stem}_{counter}{suffix}").as_posix()
        if candidate not in used:
            used.add(candidate)
            return candidate
        counter += 1


def _write_bundle_file(root: Path, rel_path: str, payload: bytes) -> Path:
    norm = validate_relative_bundle_path(rel_path)
    target = ensure_within_directory(root, root / Path(norm))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target


def _collect_media_files(
    source_path: Path,
    allowed_root: Path,
    warnings: list[dict[str, Any]],
) -> list[Path]:
    if source_path.is_file():
        return [source_path]
    collected: list[Path] = []
    for candidate in sorted(source_path.rglob("*")):
        if len(collected) >= MAX_DIR_FILES:
            warnings.append(
                _warning(
                    "dir_file_limit_reached",
                    f"Stopped scanning after {MAX_DIR_FILES} files inside {source_path.name!r}.",
                    source=str(source_path),
                )
            )
            break
        if candidate.is_symlink():
            try:
                resolved = ensure_within_directory(allowed_root, candidate)
            except ValueError as exc:
                warnings.append(
                    _warning(
                        "path_traversal_blocked",
                        f"Skipped symlink escaping allowed root: {exc}",
                        source=str(candidate),
                    )
                )
                continue
            if not resolved.is_file():
                continue
            candidate = resolved
        if not candidate.is_file():
            continue
        ext = candidate.suffix.lower()
        if ext not in MEDIA_EXTENSIONS and ext not in TEXT_EXTENSIONS:
            warnings.append(
                _warning(
                    "unsupported_media_extension",
                    f"Skipped unsupported file {candidate.name!r} (extension {ext!r}).",
                    source=candidate.name,
                )
            )
            continue
        ensure_within_directory(allowed_root, candidate)
        collected.append(candidate)
    return collected


def import_dataset(
    input_path: str | Path,
    output_dir: str | Path | None = None,
    *,
    kind: str = "auto",
    copy_files: bool = False,
    allowed_root: str | Path | None = None,
    max_text_bytes: int = MAX_TEXT_BYTES,
    max_media_bytes: int = MAX_MEDIA_BYTES,
    target_role: str = "device_a",
) -> ImportedDataset:
    """Import user-supplied CSV, JSON, JSONL, text, or media into a safe dataset.

    Every resulting item is tagged strictly with ``content_origin="user_supplied"``.
    """
    if kind not in SUPPORTED_KINDS:
        raise ValueError(f"Unsupported kind {kind!r}; expected one of {list(SUPPORTED_KINDS)}")

    raw_input = Path(input_path)
    if "\x00" in str(input_path):
        raise ValueError("input_path contains a null byte")

    if allowed_root is not None:
        root_guard = Path(allowed_root).resolve()
        source = ensure_within_directory(root_guard, raw_input)
    else:
        source = raw_input.resolve()
        root_guard = source if source.is_dir() else source.parent

    if not source.exists():
        raise FileNotFoundError(f"Import source does not exist: {source}")

    detected_kind = detect_import_kind(source) if kind == "auto" else kind
    warnings: list[dict[str, Any]] = []
    imported_items: list[dict[str, Any]] = []
    suggested_actions: list[dict[str, Any]] = []
    file_items: list[BundleItem] = []
    copied_rel_paths: set[str] = set()

    out_root: Path | None = Path(output_dir).resolve() if output_dir is not None else None
    if out_root is not None:
        out_root.mkdir(parents=True, exist_ok=True)

    if detected_kind == "media":
        media_paths = _collect_media_files(source, root_guard, warnings)
        for idx, file_path in enumerate(media_paths, start=1):
            size = file_path.stat().st_size
            if size > max_media_bytes:
                raise ValueError(
                    f"Media file {file_path.name!r} ({size} bytes) exceeds maximum limit of {max_media_bytes} bytes."
                )
            digest = sha256_file(file_path)
            mime_type = _guess_mime(file_path)
            safe_name = sanitise_filename(file_path.name, fallback=f"media_{idx:03d}")
            rel_hint = f"imported_files/{safe_name}"
            if source.is_dir():
                sub_rel = file_path.relative_to(source).as_posix()
                safe_parts = [sanitise_filename(part, fallback="part") for part in sub_rel.split("/") if part]
                rel_hint = validate_relative_bundle_path("imported_files/" + "/".join(safe_parts))
            rel_path = _allocate_unique_rel_path(out_root or source.parent, rel_hint, copied_rel_paths)

            if copy_files and out_root is not None:
                dest_path = ensure_within_directory(out_root, out_root / Path(rel_path))
                dest_path.parent.mkdir(parents=True, exist_ok=True)
                dest_path.write_bytes(file_path.read_bytes())
                copied_sha = sha256_file(dest_path)
                if copied_sha != digest:
                    raise ValueError(f"Copied file hash mismatch for {file_path.name!r}")

            item_warnings: list[str] = []
            bundle_item = BundleItem(
                item_id=f"media_imp_{idx:04d}",
                relative_path=rel_path,
                filename=Path(rel_path).name,
                original_filename=file_path.name,
                target_role=target_role,
                recommended_destination="imported_files",
                mime_type=mime_type,
                byte_size=size,
                sha256=digest,
                content_origin="user_supplied",
                provenance=_user_supplied_provenance(),
                warnings=item_warnings,
                metadata={"copied_into_bundle": bool(copy_files and out_root is not None)},
            )
            file_items.append(bundle_item)
            imported_items.append(
                {
                    "item_id": f"imp_{idx:04d}",
                    "record_kind": "media_file",
                    "content_origin": "user_supplied",
                    "is_synthetic": False,
                    "original_filename": file_path.name,
                    "relative_path": rel_path,
                    "byte_size": size,
                    "sha256": digest,
                    "mime_type": mime_type,
                }
            )
    else:
        if source.is_dir():
            raise ValueError(f"Expected a file for kind={detected_kind!r}, got directory: {source}")
        raw_bytes, decoded_text = _read_safe_text(source, max_bytes=max_text_bytes)
        source_sha = sha256_bytes(raw_bytes)
        mime_type = _guess_mime(source)

        if detected_kind == "csv":
            parsed_rows = _parse_csv(decoded_text, source.name, warnings)
        elif detected_kind == "json":
            parsed_rows = _parse_json(decoded_text, source.name, warnings)
        elif detected_kind == "jsonl":
            parsed_rows = _parse_jsonl(decoded_text, source.name, warnings)
        elif detected_kind == "text":
            parsed_rows = _parse_text(decoded_text, source.name)
        else:
            raise ValueError(f"Unhandled import kind: {detected_kind!r}")

        for item_idx, (row_no, raw_row) in enumerate(parsed_rows, start=1):
            record, suggested = _build_imported_record(
                item_index=item_idx,
                source_filename=source.name,
                raw_row=raw_row,
                row_index=row_no,
                default_role=target_role,
            )
            imported_items.append(record)
            if suggested is not None:
                suggested_actions.append(suggested)

        safe_name = sanitise_filename(source.name, fallback=f"source.{detected_kind}")
        rel_path = validate_relative_bundle_path(f"imported_files/{safe_name}")
        if copy_files and out_root is not None:
            _write_bundle_file(out_root, rel_path, raw_bytes)

        file_items.append(
            BundleItem(
                item_id="source_0001",
                relative_path=rel_path,
                filename=Path(rel_path).name,
                original_filename=source.name,
                target_role=target_role,
                recommended_destination="imported_files",
                mime_type=mime_type,
                byte_size=len(raw_bytes),
                sha256=source_sha,
                content_origin="user_supplied",
                provenance=_user_supplied_provenance(),
                warnings=[w["message"] for w in warnings[:20]],
                metadata={
                    "detected_kind": detected_kind,
                    "copied_into_bundle": bool(copy_files and out_root is not None),
                },
            )
        )

    manifest_obj: Manifest | None = None
    if out_root is not None:
        manifest_items: list[BundleItem] = []
        if copy_files:
            manifest_items.extend(file_items)

        structured_outputs = [
            (
                "imported_items_json",
                "imported_items.json",
                "imported_items",
                canonical_json_bytes(
                    {
                        "schema_version": "puma-synthetic-core-imported-items-v1",
                        "content_origin": "user_supplied",
                        "is_synthetic": False,
                        "detected_kind": detected_kind,
                        "items": imported_items,
                    }
                ),
            ),
            (
                "suggested_actions_json",
                "suggested_actions.json",
                "suggested_actions",
                canonical_json_bytes(
                    {
                        "schema_version": "puma-synthetic-core-suggested-actions-v1",
                        "content_origin": "user_supplied",
                        "is_synthetic": False,
                        "device_mutation_statement": NO_IMPORT_MUTATION_STATEMENT,
                        "suggested_actions": suggested_actions,
                    }
                ),
            ),
            (
                "import_warnings_json",
                "import_warnings.json",
                "import_warnings",
                canonical_json_bytes(
                    {
                        "schema_version": "puma-synthetic-core-import-warnings-v1",
                        "content_origin": "user_supplied",
                        "warnings": warnings,
                    }
                ),
            ),
        ]
        for item_id, rel_path, destination, payload_bytes in structured_outputs:
            _write_bundle_file(out_root, rel_path, payload_bytes)
            manifest_items.append(
                BundleItem(
                    item_id=item_id,
                    relative_path=rel_path,
                    filename=Path(rel_path).name,
                    target_role=target_role,
                    recommended_destination=destination,
                    mime_type="application/json; charset=utf-8",
                    byte_size=len(payload_bytes),
                    sha256=sha256_bytes(payload_bytes),
                    content_origin="user_supplied",
                    provenance=_user_supplied_provenance(),
                )
            )

        manifest_items_sorted = sorted(manifest_items, key=lambda item: item.relative_path)
        content_digest = canonical_compact_sha256(
            [{"relative_path": item.relative_path, "sha256": item.sha256} for item in manifest_items_sorted]
        )
        manifest_obj = Manifest(
            schema_version=CORE_IMPORT_MANIFEST_SCHEMA,
            generator_name="puma_canvas.synthetic_core",
            generator_version=CORE_VERSION,
            seed=None,
            spec_sha256=None,
            reference_time_utc=None,
            content_origin="user_supplied",
            provenance=_user_supplied_provenance(),
            items=manifest_items_sorted,
            summary_counts={
                "imported_items": len(imported_items),
                "suggested_actions": len(suggested_actions),
                "source_files": len(file_items),
                "warnings": len(warnings),
                "bundle_files": len(manifest_items_sorted),
            },
            content_digest_sha256=content_digest,
            device_mutation_statement=NO_IMPORT_MUTATION_STATEMENT,
            openly_synthetic_tag="",
            warnings=[w["message"] for w in warnings],
            metadata={
                "detected_kind": detected_kind,
                "source_name": source.name,
                "copy_files": copy_files,
                "source_file_records": [entry.to_dict() for entry in file_items],
            },
        )
        _write_bundle_file(out_root, MANIFEST_FILENAME, canonical_json_bytes(manifest_obj.to_dict()))

    return ImportedDataset(
        source_path=str(source),
        detected_kind=detected_kind,
        imported_items=imported_items,
        suggested_actions=suggested_actions,
        files=file_items,
        warnings=warnings,
        content_origin="user_supplied",
        manifest=manifest_obj,
        output_dir=str(out_root) if out_root is not None else None,
        metadata={"copy_files": copy_files, "target_role": target_role},
    )
