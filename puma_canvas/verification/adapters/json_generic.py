"""Map flat JSON record arrays by exact member name, preserving source pointers."""
import json
from hashlib import sha256

from ..models import Artefact, MAX_ROWS
from ..report import _reject_constant, _unique
from .csv_generic import MAX_COLUMNS, MAX_INPUT, _recipe


def map_json(raw, mapping_raw):
    recipe, doc, columns, rules = _recipe(mapping_raw, json_input=True)
    if not isinstance(raw, bytes) or len(raw) > MAX_INPUT:
        raise ValueError("Selected JSON exceeds the size limit.")
    rows = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_reject_constant)
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise ValueError("Select a bounded top-level JSON array of records.")
    source_rows, ids = [], set()
    for index, row in enumerate(rows):
        try:
            if not isinstance(row, dict) or len(row) > MAX_COLUMNS:
                raise ValueError("Each item must be a bounded JSON object.")
            required = set(columns.values()) | {rule["column"] for rule in rules.values()}
            missing = required.difference(row)
            if missing:
                raise ValueError("Exact JSON members are absent: " + ", ".join(sorted(missing)))
            record = {key: row[member] for key, member in columns.items()
                      if key != "occurrence" or row[member] is not None}
            values = {}
            for name, rule in rules.items():
                value = row[rule["column"]]
                if not (
                    (rule["type"] == "text" and type(value) is str)
                    or (rule["type"] == "integer" and type(value) is int)
                    or (rule["type"] == "boolean" and type(value) is bool)
                    or (rule["type"] == "nullable_text" and (value is None or type(value) is str))
                ):
                    raise ValueError(f"JSON member for '{name}' is not exact {rule['type']}.")
                values[name] = value
            record["fields"] = values
            assessed = Artefact.read(record)
            if assessed.id in ids:
                raise ValueError("Source record IDs must be unique.")
        except ValueError as error:
            raise ValueError(f"Source item /{index}: {error}") from error
        ids.add(assessed.id)
        doc["records"].append(record)
        source_rows.append({"id": assessed.id, "pointer": f"/{index}"})
    return doc, {"schema": "canvas.verification.json-mapping-receipt/1",
                 "source_sha256": sha256(raw).hexdigest(), "mapping_sha256": sha256(mapping_raw).hexdigest(),
                 "source_format": recipe["format"], "source_rows": source_rows,
                 "mapped_content_fields": sorted(rules), "vendor_identity_verified": False,
                 "limits": ["Only selected top-level record members are mapped; JSON values are not coerced.",
                            "Supplied identity, source and timestamps have not been independently verified."]}
