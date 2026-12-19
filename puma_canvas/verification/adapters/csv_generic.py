"""Strict local typed mapping for CSV and TSV with original source row locations."""
from csv import Error as CsvError, reader
from hashlib import sha256
from io import StringIO
import json
import re

from ..models import Artefact, MAX_ROWS, _object, _string
from ..report import _reject_constant, _unique

MAX_INPUT = 4 * 1024 * 1024
MAX_COLUMNS = 120
INTEGER = re.compile(r"-?(0|[1-9][0-9]{0,18})")


def _parse_value(cell, kind, field):
    if kind == "text":
        return cell
    if kind == "integer" and INTEGER.fullmatch(cell):
        return int(cell)
    if kind == "boolean" and cell in {"true", "false"}:
        return cell == "true"
    if kind == "empty_to_null":
        return cell if cell else None
    raise ValueError(f"Column for field '{field}' does not contain an exact {kind} value.")


def _recipe(mapping_raw, *, json_input=False):
    if not isinstance(mapping_raw, bytes) or len(mapping_raw) > 128 * 1024:
        raise ValueError("Comparison mapping exceeds the size limit.")
    m = json.loads(mapping_raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant)
    m = _object(m, {"schema", "format", "experiment", "specimen", "identity_namespace", "columns", "fields"})
    schema = "canvas.verification.json-mapping/1" if json_input else "canvas.verification.csv-mapping/1"
    formats = ("json",) if json_input else ("csv", "tsv")
    if m["schema"] != schema or m["format"] not in formats:
        raise ValueError("Choose an explicit Canvas mapping for the selected format.")
    doc = {"schema": "canvas.verification.decoded/1", "records": []}
    for key in ("experiment", "specimen", "identity_namespace"):
        doc[key] = _string(m[key], key)
    columns = m["columns"]
    required = {"id", "identity", "kind", "timestamp"}
    columns = _object(columns, required | ({"occurrence"} if isinstance(columns, dict) and "occurrence" in columns else set()))
    for key in columns:
        _string(columns[key], f"source column for {key}")
    if len(set(columns.values())) != len(columns):
        raise ValueError("Select a distinct explicit column for each source role.")
    rules = m["fields"]
    if not isinstance(rules, dict) or len(rules) > 64:
        raise ValueError("Field rules must be a bounded object.")
    measured = set()
    for field, rule in rules.items():
        _string(field, "field name")
        _object(rule, {"column", "type"})
        column = _string(rule["column"], f"measured content column for {field}")
        if column in columns.values():
            raise ValueError("A matching identity, kind or time column cannot also be mapped as measured content.")
        if column in measured:
            raise ValueError("Do not reuse one source content column as multiple measured fields.")
        measured.add(column)
        optional_text = "nullable_text" if json_input else "empty_to_null"
        if rule["type"] not in ("text", "integer", "boolean", optional_text):
            raise ValueError("Choose a supported explicit field type.")
    doc["mapped_content_fields"] = sorted(rules)
    return m, doc, columns, rules


def _source_header(raw, format_name, columns, rules):
    if not isinstance(raw, bytes) or len(raw) > MAX_INPUT:
        raise ValueError("Selected input exceeds the size limit.")
    parsed = reader(StringIO(raw.decode("utf-8-sig"), newline=""),
                    delimiter="," if format_name == "csv" else "\t", strict=True)
    try:
        header = next(parsed, None)
    except CsvError as error:
        raise ValueError("Malformed delimited header.") from error
    if not header or len(header) > MAX_COLUMNS or any(not h.strip() or len(h)>200 for h in header) or len(header) != len(set(header)):
        raise ValueError("Input requires unique, nonblank, bounded column headers.")
    indexes = {h: i for i, h in enumerate(header)}
    needed = set(columns.values()) | {r["column"] for r in rules.values()}
    if not needed.issubset(indexes):
        raise ValueError("Exact mapped column headers are absent: " + ", ".join(sorted(needed.difference(indexes))))
    return parsed, indexes


def preview_mapping(raw, mapping_raw, source_format):
    m, _, columns, rules = _recipe(mapping_raw)
    if m["format"] != source_format:
        raise ValueError("The selected source format differs from the explicit mapping.")
    _, indexes = _source_header(raw, m["format"], columns, rules)
    roles = [{"role": key, "column": columns[key], "type": "explicit_utc" if key=="timestamp" else "text"}
             for key in sorted(columns)]
    fields = [{"role": key, **rules[key]} for key in sorted(rules)]
    used = set(columns.values()) | {r["column"] for r in rules.values()}
    return {"source_sha256": sha256(raw).hexdigest(), "mapping_sha256": sha256(mapping_raw).hexdigest(),
            "format": m["format"], "identity_namespace": m["identity_namespace"], "identity_and_time_columns": roles,
            "mapped_content": fields, "unmapped_source_columns": [name for name in indexes if name not in used],
            "rows_checked": False, "vendor_identity_verified": False}


def map_csv(raw, mapping_raw):
    m, doc, columns, rules = _recipe(mapping_raw)
    parsed, indexes = _source_header(raw, m["format"], columns, rules)
    source_rows = []
    source_ids = set()
    try:
        prior_line = parsed.line_num
        for values in parsed:
            start, end = prior_line + 1, parsed.line_num
            prior_line = end
            if len(values) != len(indexes):
                raise ValueError(f"Source record at line {start} does not match the header width.")
            if len(doc["records"]) >= MAX_ROWS:
                raise ValueError("Selected report exceeds the row limit.")
            get = lambda key: values[indexes[key]]
            try:
                record = {key: get(col) for key, col in columns.items()
                          if key != "occurrence" or get(col)}
                record["fields"] = {name: _parse_value(get(rule["column"]), rule["type"], name)
                                    for name, rule in rules.items()}
                reviewed = Artefact.read(record)
                if reviewed.id in source_ids:
                    raise ValueError("Source record IDs must be unique.")
            except ValueError as error:
                raise ValueError(f"Source row at line {start}: {error}") from error
            source_ids.add(reviewed.id)
            doc["records"].append(record)
            source_rows.append({"id": reviewed.id, "physical_start_line": start, "physical_end_line": end})
    except CsvError as error:
        raise ValueError(f"Malformed delimited text near physical line {parsed.line_num}.") from error
    return doc, {"schema": "canvas.verification.csv-mapping-receipt/1", "source_sha256": sha256(raw).hexdigest(),
                 "mapping_sha256": sha256(mapping_raw).hexdigest(), "source_format": m["format"],
                 "source_rows": source_rows, "mapped_content_fields": sorted(rules), "vendor_identity_verified": False,
                 "limits": ["No columns are guessed. Source timestamps must already be explicit UTC.",
                            "Mapping assertions and identity namespace are supplied by the practitioner.",
                            "This is not a supported vendor-specific profile or a forensic outcome."]}


def compare_mapped_blobs(blobs, source_format, *, max_input_bytes):
    from ..report import compare_blobs

    if source_format == "json":
        from .json_generic import map_json
        adapter = map_json
    else:
        adapter = map_csv
    typed, ingress = adapter(blobs["source"], blobs["mapping"])
    if ingress["source_format"] != source_format:
        raise ValueError("The selected source format differs from the explicit mapping.")
    canonical = json.dumps(typed, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    result = compare_blobs({"expected": blobs["expected"], "decoded": canonical, "scope": blobs["scope"]},
                           max_input_bytes=max_input_bytes, mapped_content_fields=frozenset(ingress["mapped_content_fields"]))
    result["mapped_ingress"] = ingress
    result["input_files"]["decoded"]["role_note"] = "Canonical typed derivative; see mapped ingress for original source."
    return result
