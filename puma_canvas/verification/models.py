"""Bounded versioned data contracts. Files, time zones and identity are not guessed."""
from dataclasses import dataclass
from datetime import datetime, timezone
import re

UTC = timezone.utc
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
UTC_MS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?Z")
MAX_ROWS = 5000
MAX_VALUE = 4096
MAX_FIELDS = 64


def utc_ms(value):
    if not isinstance(value, str) or not UTC_MS.fullmatch(value):
        raise ValueError("Timestamps require explicit UTC (Z) and up to three fractional digits.")
    try:
        delta = datetime.fromisoformat(value[:-1] + "+00:00") - EPOCH
    except ValueError as error:
        raise ValueError("Timestamp is not a valid UTC date and time.") from error
    return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000


def _string(value, field, max_length=200):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length or "\x00" in value:
        raise ValueError(f"Supply bounded text for {field}.")
    return value


def _object(value, allowed):
    if not isinstance(value, dict) or set(value) != allowed:
        raise ValueError("Missing or unknown record fields.")
    return value


@dataclass(frozen=True)
class Artefact:
    id: str
    kind: str
    identity: str
    timestamp: str
    timestamp_ms: int
    fields: dict
    occurrence: str | None

    @classmethod
    def read(cls, raw):
        keys = {"id", "kind", "identity", "timestamp", "fields"}
        if not isinstance(raw, dict):
            raise ValueError("Expected an artefact object.")
        raw = _object(raw, keys | ({"occurrence"} if "occurrence" in raw else set()))
        fields = raw["fields"]
        if not isinstance(fields, dict) or len(fields) > MAX_FIELDS:
            raise ValueError("Supply a bounded typed field map.")
        for key, value in fields.items():
            _string(key, "field name")
            if type(value) not in (str, int, bool, type(None)):
                raise ValueError("Fields support exact text, integer, boolean or null; no implicit coercion.")
            if isinstance(value, str) and (len(value) > MAX_VALUE or "\x00" in value):
                raise ValueError("Field text is too long or contains a null character.")
            if type(value) is int and not -(2**63) <= value < 2**63:
                raise ValueError("Integer field is outside signed 64-bit range.")
        return cls(_string(raw["id"], "record ID"), _string(raw["kind"], "artefact kind"),
                   _string(raw["identity"], "source identity"), raw["timestamp"],
                   utc_ms(raw["timestamp"]), dict(fields),
                   _string(raw["occurrence"], "independent occurrence") if "occurrence" in raw else None)


@dataclass(frozen=True)
class Scope:
    experiment: str
    specimen: str
    identity_namespace: str
    kinds: frozenset[str]
    clock_offset_ms: int
    tolerance_ms: int
    occurrence_basis: str | None

    @classmethod
    def read(cls, raw):
        keys = {"experiment", "specimen", "identity_namespace", "kinds", "clock_offset_ms", "tolerance_ms"}
        if not isinstance(raw, dict):
            raise ValueError("Expected a comparison scope object.")
        r = _object(raw, keys | ({"occurrence_basis"} if "occurrence_basis" in raw else set()))
        kinds = r["kinds"]
        if not isinstance(kinds, list) or not 1 <= len(kinds) <= 35:
            raise ValueError("Declare at least one comparison kind.")
        checked = frozenset(_string(kind, "comparison kind") for kind in kinds)
        if len(checked) != len(kinds):
            raise ValueError("Comparison kinds must be unique.")
        if type(r["clock_offset_ms"]) is not int or not -86_400_000 <= r["clock_offset_ms"] <= 86_400_000:
            raise ValueError("Supply an explicit clock offset in milliseconds; do not infer one.")
        if type(r["tolerance_ms"]) is not int or not 0 <= r["tolerance_ms"] <= 60_000:
            raise ValueError("Specify an explicit UTC tolerance between 0 ms and 60000 ms.")
        return cls(_string(r["experiment"], "experiment"), _string(r["specimen"], "specimen"),
                   _string(r["identity_namespace"], "label for the supplied shared identity namespace"), checked,
                   r["clock_offset_ms"], r["tolerance_ms"],
                   _string(r["occurrence_basis"], "independent occurrence source") if "occurrence_basis" in r else None)


def decoded_coverage(raw):
    if not isinstance(raw, dict) or "mapped_content_fields" not in raw:
        return None
    values = raw["mapped_content_fields"]
    if not isinstance(values, list) or len(values) > MAX_FIELDS:
        raise ValueError("Supply an explicit bounded list of mapped content fields.")
    names = frozenset(_string(field, "mapped content field") for field in values)
    if len(names) != len(values):
        raise ValueError("Mapped content fields must be unique.")
    return names


def read_input(raw, *, role, scope):
    base = {"schema", "experiment", "specimen", "identity_namespace", "records"}
    mapped = role == "decoded" and isinstance(raw, dict) and "mapped_content_fields" in raw
    p = _object(raw, base | ({"mapped_content_fields"} if mapped else set()))
    if p["schema"] != "canvas.verification." + role + "/1":
        raise ValueError("Choose the proper exact expectation or decoder report document.")
    if (p["experiment"], p["specimen"]) != (scope.experiment, scope.specimen):
        raise ValueError("Both documents must identify the exact selected experiment and specimen.")
    if p["identity_namespace"] != scope.identity_namespace:
        raise ValueError("Both sources must explicitly declare the same supplied identity namespace.")
    if not isinstance(p["records"], list) or len(p["records"]) > MAX_ROWS:
        raise ValueError("The document exceeds the bounded row limit.")
    result = [Artefact.read(x) for x in p["records"]]
    if len({r.id for r in result}) != len(result):
        raise ValueError("Record IDs must be unique within each document.")
    return result
