"""Schemas, provenance constants, and canonical hashing for standalone synthetic core.

This module uses the Python standard library exclusively and defines the six
independent provenance dimensions so content origin, execution method, device
environment, activity outcome, observed evidence, and practitioner verdict are
never conflated.
"""

from __future__ import annotations

import hashlib
import json
import random
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CORE_VERSION = "0.1.0"
OPENLY_SYNTHETIC_TAG = "OPENLY_SYNTHETIC"
CORE_SPEC_SCHEMA = "puma-synthetic-core-spec-v1"
CORE_MANIFEST_SCHEMA = "puma-synthetic-core-manifest-v1"
CORE_IMPORT_MANIFEST_SCHEMA = "puma-synthetic-core-import-manifest-v1"
MANIFEST_FILENAME = "manifest.json"
DEFAULT_REFERENCE_TIME_UTC = "2026-01-15T09:00:00Z"
BANNER_TEXT = "SYNTHETIC TEST FIXTURE \u2014 NOT REAL DATA"

NO_DEVICE_MUTATION_STATEMENT = (
    "Synthetic generation never selects, connects to, provisions, or mutates "
    "any physical or virtual device."
)
NO_IMPORT_MUTATION_STATEMENT = (
    "User-supplied import never selects, connects to, provisions, or mutates "
    "any device, and never relabels imported data as generated."
)

# Six independent provenance dimensions.
CONTENT_ORIGINS: tuple[str, ...] = (
    "generated",
    "user_supplied",
    "template_derived",
    "real_observed",
    "unknown",
)
EXECUTION_METHODS: tuple[str, ...] = (
    "not_executed",
    "puma_behavioural",
    "farm_provisioned",
    "manual_user",
    "assisted_hybrid",
    "service_api",
)
DEVICE_ENVIRONMENTS: tuple[str, ...] = (
    "physical",
    "virtual",
    "none",
)
ACTIVITY_OUTCOMES: tuple[str, ...] = (
    "planned",
    "succeeded",
    "failed",
    "partial",
    "uncertain",
    "skipped",
    "not_attempted",
)
PRACTITIONER_VERDICTS: tuple[str, ...] = (
    "unreviewed",
    "confirmed",
    "discrepancy",
    "inconclusive",
    "not_applicable",
)

PROVENANCE_DIMENSIONS: dict[str, dict[str, Any]] = {
    "content_origin": {
        "type": "enum",
        "allowed_values": CONTENT_ORIGINS,
        "description": "Where the artefact or record content originated.",
    },
    "execution_method": {
        "type": "enum",
        "allowed_values": EXECUTION_METHODS,
        "description": "How an activity or step was performed, if at all.",
    },
    "device_environment": {
        "type": "enum",
        "allowed_values": DEVICE_ENVIRONMENTS,
        "description": "Type of target device environment involved, if any.",
    },
    "activity_outcome": {
        "type": "enum",
        "allowed_values": ACTIVITY_OUTCOMES,
        "description": "Observed or planned outcome state of the activity.",
    },
    "observed_evidence": {
        "type": "list",
        "description": "Captured evidence references, counts, and summaries.",
    },
    "practitioner_verdict": {
        "type": "enum",
        "allowed_values": PRACTITIONER_VERDICTS,
        "description": "Independent human practitioner review judgement.",
    },
}

RECOMMENDED_DESTINATIONS: tuple[str, ...] = (
    "spec",
    "personas",
    "relationships",
    "contacts",
    "conversations",
    "calendar",
    "notes",
    "media",
    "audio",
    "documents",
    "variation_matrix",
    "action_intents",
    "imported_items",
    "suggested_actions",
    "import_warnings",
    "imported_files",
    "manifest",
)

ALLOWED_RELATION_TYPES: tuple[str, ...] = (
    "colleague",
    "neighbour",
    "friend",
    "contact",
    "household",
)

DRAMA_PHONE_PREFIX = "07700 900"
DRAMA_PHONE_RE = re.compile(r"^07700 900\d{3}$")
EXAMPLE_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.example$")
ZZ99_POSTCODE_RE = re.compile(r"^ZZ99 \d[A-Z]{2}$")
SAFE_ROLE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")

# Matches synthetic_studio's secret-key filter so generated bundles stay credential-free.
FORBIDDEN_SECRET_KEY_RE = re.compile(
    r"(?i)^(?:.*_)?(password|passcode|pin|otp|secret|api_key|client_secret|"
    r"auth_token|access_token|refresh_token|session_token|bearer_token|"
    r"private_key|cookie|credential_value|secret_ref)(?:_.*)?$"
)

_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)


def sha256_bytes(data: bytes) -> str:
    """Return the lowercase hexadecimal SHA-256 digest of ``data``."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path, *, chunk_size: int = 65536) -> str:
    """Compute the SHA-256 digest of a file using bounded memory."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def canonical_json_bytes(
    payload: Any,
    *,
    indent: int | None = 2,
    ensure_ascii: bool = False,
    trailing_newline: bool = True,
) -> bytes:
    """Serialise ``payload`` to deterministic UTF-8 JSON bytes."""
    separators = (",", ":") if indent is None else (",", ": ")
    text = json.dumps(
        payload,
        indent=indent,
        sort_keys=True,
        ensure_ascii=ensure_ascii,
        separators=separators,
        allow_nan=False,
    )
    if trailing_newline:
        text += "\n"
    return text.encode("utf-8")


def canonical_compact_json_bytes(payload: Any) -> bytes:
    """Serialise ``payload`` to compact canonical UTF-8 JSON bytes for hashing."""
    return canonical_json_bytes(payload, indent=None, ensure_ascii=False, trailing_newline=False)


def canonical_compact_sha256(payload: Any) -> str:
    """Return SHA-256 of compact canonical JSON matching Canvas manifest digests."""
    return sha256_bytes(canonical_compact_json_bytes(payload))


def derive_rng(seed: int, domain: str) -> random.Random:
    """Derive a domain-separated deterministic PRNG from ``seed`` and ``domain``."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}")
    digest = hashlib.sha256(f"{seed}:{domain}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def parse_utc(value: str) -> datetime:
    """Parse an ISO-8601 timestamp with explicit timezone offset or trailing ``Z``."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"UTC timestamp must be a non-empty string, got {value!r}")
    normalised = value.strip()
    if normalised.endswith("Z"):
        normalised = normalised[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalised)
    if dt.tzinfo is None:
        raise ValueError(
            f"UTC timestamp must include a timezone offset or trailing 'Z': {value!r}"
        )
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    """Format a timezone-aware datetime as second-precision ISO-8601 UTC (``...Z``)."""
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def reject_secret_keys(payload: Any, *, path: str = "") -> None:
    """Recursively reject credential-like mapping keys inside specifications."""
    if isinstance(payload, dict):
        for key, value in payload.items():
            key_str = str(key).strip()
            if key_str != "vault_reference" and FORBIDDEN_SECRET_KEY_RE.match(key_str):
                raise ValueError(
                    f"Field '{path + key_str}' cannot hold credentials or secrets; "
                    "use vault_reference: null only."
                )
            reject_secret_keys(value, path=f"{path}{key_str}.")
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            reject_secret_keys(item, path=f"{path}[{idx}].")


def _validate_enum(value: Any, allowed: tuple[str, ...], field_name: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(
            f"{field_name} must be one of {list(allowed)}, got {value!r}"
        )
    return value


def _validate_int_range(value: Any, field_name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(
            f"{field_name} must be an integer between {lo} and {hi}, got {value!r}"
        )
    if value < lo or value > hi:
        raise ValueError(f"{field_name} must be between {lo} and {hi}, got {value}")
    return value


def ensure_within_directory(base_dir: Path, candidate: Path) -> Path:
    """Resolve ``candidate`` and verify it remains strictly within ``base_dir``."""
    base_resolved = base_dir.resolve()
    cand_resolved = candidate.resolve()
    if cand_resolved == base_resolved:
        raise ValueError(f"Path must point inside {base_resolved}, not the directory itself.")
    try:
        cand_resolved.relative_to(base_resolved)
    except ValueError as exc:
        raise ValueError(
            f"Path escapes allowed directory {base_resolved}: {candidate}"
        ) from exc
    return cand_resolved


def validate_relative_bundle_path(rel_path: str) -> str:
    """Validate and normalise a POSIX-style relative path inside a bundle."""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError(f"Bundle relative path must be a non-empty string, got {rel_path!r}")
    if "\x00" in rel_path:
        raise ValueError(f"Bundle relative path contains a null byte: {rel_path!r}")
    cleaned = rel_path.replace("\\", "/")
    if cleaned.startswith("/") or re.match(r"^[A-Za-z]:", cleaned):
        raise ValueError(f"Bundle relative path cannot be absolute: {rel_path!r}")
    parts = [p for p in cleaned.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Bundle relative path cannot traverse upward: {rel_path!r}")
    return "/".join(parts)


def sanitise_filename(name: str, *, fallback: str = "item") -> str:
    """Return a filesystem-safe single filename component."""
    raw = str(name or "").replace("\\", "/").split("/")[-1]
    raw = raw.replace("\x00", "").strip()
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", raw).strip(" .")
    if not cleaned:
        return fallback
    stem = cleaned.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned[:180]


@dataclass
class ProvenanceRecord:
    """Container separating all six independent provenance dimensions."""

    content_origin: str = "generated"
    execution_method: str = "not_executed"
    device_environment: str = "none"
    activity_outcome: str = "not_attempted"
    observed_evidence: list[dict[str, Any]] = field(default_factory=list)
    practitioner_verdict: str = "unreviewed"

    def __post_init__(self) -> None:
        self.content_origin = _validate_enum(
            self.content_origin, CONTENT_ORIGINS, "content_origin"
        )
        self.execution_method = _validate_enum(
            self.execution_method, EXECUTION_METHODS, "execution_method"
        )
        self.device_environment = _validate_enum(
            self.device_environment, DEVICE_ENVIRONMENTS, "device_environment"
        )
        self.activity_outcome = _validate_enum(
            self.activity_outcome, ACTIVITY_OUTCOMES, "activity_outcome"
        )
        self.practitioner_verdict = _validate_enum(
            self.practitioner_verdict, PRACTITIONER_VERDICTS, "practitioner_verdict"
        )
        if not isinstance(self.observed_evidence, list):
            raise ValueError("observed_evidence must be a list of evidence records")
        for idx, entry in enumerate(self.observed_evidence):
            if not isinstance(entry, dict):
                raise ValueError(
                    f"observed_evidence[{idx}] must be a dictionary, got {type(entry).__name__}"
                )

    def evidence_summary(self) -> dict[str, Any]:
        """Return a compact count and kind summary for ``observed_evidence``."""
        kinds = sorted({str(item.get("kind", "unspecified")) for item in self.observed_evidence})
        return {
            "count": len(self.observed_evidence),
            "kinds": kinds,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "content_origin": self.content_origin,
            "execution_method": self.execution_method,
            "device_environment": self.device_environment,
            "activity_outcome": self.activity_outcome,
            "observed_evidence": list(self.observed_evidence),
            "observed_evidence_summary": self.evidence_summary(),
            "practitioner_verdict": self.practitioner_verdict,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProvenanceRecord:
        if not isinstance(data, dict):
            raise ValueError("Provenance record must be a mapping")
        return cls(
            content_origin=data.get("content_origin", "unknown"),
            execution_method=data.get("execution_method", "not_executed"),
            device_environment=data.get("device_environment", "none"),
            activity_outcome=data.get("activity_outcome", "not_attempted"),
            observed_evidence=list(data.get("observed_evidence", [])),
            practitioner_verdict=data.get("practitioner_verdict", "unreviewed"),
        )


@dataclass
class GenerationSpec:
    """Deterministic specification for offline synthetic dataset generation."""

    seed: int = 42
    persona_count: int = 4
    message_count: int = 12
    media_count: int = 2
    audio_count: int = 1
    svg_count: int = 1
    document_count: int = 3
    calendar_event_count: int = 4
    note_count: int = 3
    timeline_hours: int = 24
    reference_time_utc: str = DEFAULT_REFERENCE_TIME_UTC
    theme: str = "harbour bench kit check"
    locale: str = "en-GB"
    include_unicode: bool = True
    include_variations: bool = True
    include_action_intents: bool = True
    watermark_text: str = OPENLY_SYNTHETIC_TAG
    image_width: int = 160
    image_height: int = 120
    audio_duration_ms: int = 750
    audio_sample_rate: int = 8000
    target_role: str = "device_a"
    content_origin: str = "generated"
    strict_safety: bool = True
    custom_participants: list[dict[str, Any]] | None = None
    custom_variables: dict[str, list[Any]] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise ValueError(f"seed must be an integer, got {self.seed!r}")
        self.persona_count = _validate_int_range(self.persona_count, "persona_count", 2, 50)
        self.message_count = _validate_int_range(self.message_count, "message_count", 0, 1000)
        self.media_count = _validate_int_range(self.media_count, "media_count", 0, 50)
        self.audio_count = _validate_int_range(self.audio_count, "audio_count", 0, 20)
        self.svg_count = _validate_int_range(self.svg_count, "svg_count", 0, 20)
        self.document_count = _validate_int_range(self.document_count, "document_count", 0, 20)
        self.calendar_event_count = _validate_int_range(
            self.calendar_event_count, "calendar_event_count", 0, 100
        )
        self.note_count = _validate_int_range(self.note_count, "note_count", 0, 100)
        self.timeline_hours = _validate_int_range(self.timeline_hours, "timeline_hours", 1, 8760)
        self.image_width = _validate_int_range(self.image_width, "image_width", 16, 2048)
        self.image_height = _validate_int_range(self.image_height, "image_height", 16, 2048)
        self.audio_duration_ms = _validate_int_range(
            self.audio_duration_ms, "audio_duration_ms", 50, 30000
        )
        self.audio_sample_rate = _validate_int_range(
            self.audio_sample_rate, "audio_sample_rate", 4000, 48000
        )
        self.reference_time_utc = format_utc(parse_utc(self.reference_time_utc))
        if not isinstance(self.theme, str) or not self.theme.strip():
            raise ValueError("theme must be a non-empty string")
        self.theme = self.theme.strip()[:120]
        self.locale = str(self.locale or "en-GB").strip()[:32]
        self.watermark_text = str(self.watermark_text or OPENLY_SYNTHETIC_TAG).strip()[:64]
        if not SAFE_ROLE_ID_RE.fullmatch(str(self.target_role or "").strip()):
            raise ValueError(f"target_role is invalid: {self.target_role!r}")
        self.target_role = str(self.target_role).strip()
        if self.content_origin not in ("generated", "template_derived"):
            raise ValueError(
                "GenerationSpec.content_origin must be 'generated' or 'template_derived', "
                f"got {self.content_origin!r}"
            )
        if not isinstance(self.strict_safety, bool):
            raise ValueError("strict_safety must be a boolean")
        for bool_name in ("include_unicode", "include_variations", "include_action_intents"):
            if not isinstance(getattr(self, bool_name), bool):
                raise ValueError(f"{bool_name} must be a boolean")
        if self.custom_participants is not None:
            if not isinstance(self.custom_participants, list) or len(self.custom_participants) < 2:
                raise ValueError("custom_participants must be a list of at least 2 participants")
            reject_secret_keys(self.custom_participants, path="custom_participants.")
        if self.custom_variables is not None:
            if not isinstance(self.custom_variables, dict):
                raise ValueError("custom_variables must be a mapping of axis name to value list")
            for axis, values in self.custom_variables.items():
                if not isinstance(values, list) or not values:
                    raise ValueError(f"custom_variables[{axis!r}] must be a non-empty list")
            reject_secret_keys(self.custom_variables, path="custom_variables.")
        if not isinstance(self.metadata, dict):
            raise ValueError("metadata must be a dictionary")
        reject_secret_keys(self.metadata, path="metadata.")

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "schema_version": CORE_SPEC_SCHEMA,
            "seed": self.seed,
            "persona_count": self.persona_count,
            "message_count": self.message_count,
            "media_count": self.media_count,
            "audio_count": self.audio_count,
            "svg_count": self.svg_count,
            "document_count": self.document_count,
            "calendar_event_count": self.calendar_event_count,
            "note_count": self.note_count,
            "timeline_hours": self.timeline_hours,
            "reference_time_utc": self.reference_time_utc,
            "theme": self.theme,
            "locale": self.locale,
            "include_unicode": self.include_unicode,
            "include_variations": self.include_variations,
            "include_action_intents": self.include_action_intents,
            "watermark_text": self.watermark_text,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "audio_duration_ms": self.audio_duration_ms,
            "audio_sample_rate": self.audio_sample_rate,
            "target_role": self.target_role,
            "content_origin": self.content_origin,
            "strict_safety": self.strict_safety,
            "metadata": dict(self.metadata),
        }
        if self.custom_participants is not None:
            payload["custom_participants"] = list(self.custom_participants)
        if self.custom_variables is not None:
            payload["custom_variables"] = {k: list(v) for k, v in self.custom_variables.items()}
        return payload

    def spec_sha256(self) -> str:
        """Return canonical SHA-256 digest of this specification."""
        return canonical_compact_sha256(self.to_dict())

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> GenerationSpec:
        if data is None:
            return cls()
        if not isinstance(data, dict):
            raise ValueError("GenerationSpec payload must be a JSON object")
        reject_secret_keys(data)
        known_fields = {
            "seed", "persona_count", "message_count", "media_count",
            "audio_count", "svg_count", "document_count", "calendar_event_count",
            "note_count", "timeline_hours", "reference_time_utc", "theme",
            "locale", "include_unicode", "include_variations",
            "include_action_intents", "watermark_text", "image_width",
            "image_height", "audio_duration_ms", "audio_sample_rate",
            "target_role", "content_origin", "strict_safety",
            "custom_participants", "custom_variables", "metadata",
        }
        kwargs = {k: v for k, v in data.items() if k in known_fields}
        return cls(**kwargs)


@dataclass
class BundleItem:
    """Manifest entry describing one generated or imported file in a bundle."""

    item_id: str
    relative_path: str
    filename: str
    target_role: str
    recommended_destination: str
    mime_type: str
    byte_size: int
    sha256: str
    content_origin: str
    provenance: ProvenanceRecord
    original_filename: str | None = None
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.relative_path = validate_relative_bundle_path(self.relative_path)
        self.content_origin = _validate_enum(
            self.content_origin, CONTENT_ORIGINS, "BundleItem.content_origin"
        )
        if self.provenance.content_origin != self.content_origin:
            raise ValueError(
                f"BundleItem '{self.item_id}' content_origin ({self.content_origin!r}) "
                f"does not match provenance.content_origin ({self.provenance.content_origin!r})"
            )
        if isinstance(self.byte_size, bool) or not isinstance(self.byte_size, int) or self.byte_size < 0:
            raise ValueError(f"byte_size must be a non-negative integer, got {self.byte_size!r}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(self.sha256 or "")):
            raise ValueError(f"sha256 must be a 64-character lowercase hex digest, got {self.sha256!r}")

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "item_id": self.item_id,
            "relative_path": self.relative_path,
            "filename": self.filename,
            "target_role": self.target_role,
            "recommended_destination": self.recommended_destination,
            "mime_type": self.mime_type,
            "byte_size": self.byte_size,
            "sha256": self.sha256,
            "content_origin": self.content_origin,
            "provenance": self.provenance.to_dict(),
            "warnings": list(self.warnings),
        }
        if self.original_filename is not None:
            payload["original_filename"] = self.original_filename
        if self.width is not None:
            payload["width"] = self.width
        if self.height is not None:
            payload["height"] = self.height
        if self.duration_ms is not None:
            payload["duration_ms"] = self.duration_ms
        if self.metadata:
            payload["metadata"] = dict(self.metadata)
        return payload

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BundleItem:
        return cls(
            item_id=str(data["item_id"]),
            relative_path=str(data["relative_path"]),
            filename=str(data.get("filename") or Path(data["relative_path"]).name),
            target_role=str(data.get("target_role", "device_a")),
            recommended_destination=str(data.get("recommended_destination", "documents")),
            mime_type=str(data.get("mime_type", "application/octet-stream")),
            byte_size=int(data["byte_size"]),
            sha256=str(data["sha256"]),
            content_origin=str(data["content_origin"]),
            provenance=ProvenanceRecord.from_dict(data["provenance"]),
            original_filename=data.get("original_filename"),
            width=data.get("width"),
            height=data.get("height"),
            duration_ms=data.get("duration_ms"),
            warnings=list(data.get("warnings", [])),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class Manifest:
    """Self-describing manifest for a generated or user-supplied bundle."""

    schema_version: str
    generator_name: str
    generator_version: str
    content_origin: str
    provenance: ProvenanceRecord
    items: list[BundleItem]
    summary_counts: dict[str, int]
    content_digest_sha256: str
    device_mutation_statement: str
    seed: int | None = None
    spec_sha256: str | None = None
    reference_time_utc: str | None = None
    openly_synthetic_tag: str = ""
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.content_origin = _validate_enum(
            self.content_origin, CONTENT_ORIGINS, "Manifest.content_origin"
        )
        if self.provenance.content_origin != self.content_origin:
            raise ValueError(
                f"Manifest content_origin ({self.content_origin!r}) does not match "
                f"provenance.content_origin ({self.provenance.content_origin!r})"
            )

    def to_dict(self) -> dict[str, Any]:
        is_synthetic = self.content_origin in ("generated", "template_derived")
        return {
            "schema_version": self.schema_version,
            "generator_name": self.generator_name,
            "generator_version": self.generator_version,
            "seed": self.seed,
            "spec_sha256": self.spec_sha256,
            "reference_time_utc": self.reference_time_utc,
            "content_origin": self.content_origin,
            "is_synthetic": is_synthetic,
            "openly_synthetic_tag": self.openly_synthetic_tag,
            "provenance_dimensions": {
                name: {"type": spec["type"], "allowed_values": list(spec["allowed_values"])}
                if "allowed_values" in spec
                else {"type": spec["type"]}
                for name, spec in PROVENANCE_DIMENSIONS.items()
            },
            "provenance": self.provenance.to_dict(),
            "device_mutation_statement": self.device_mutation_statement,
            "device_claims": {
                "device_selected": False,
                "provisioned_on_device": False,
                "executed_on_device": False,
                "verified_on_device": False,
            },
            "summary_counts": dict(self.summary_counts),
            "content_digest_sha256": self.content_digest_sha256,
            "warnings": list(self.warnings),
            "metadata": dict(self.metadata),
            "items": [item.to_dict() for item in self.items],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Manifest:
        return cls(
            schema_version=str(data["schema_version"]),
            generator_name=str(data.get("generator_name", "puma_canvas.synthetic_core")),
            generator_version=str(data.get("generator_version", CORE_VERSION)),
            seed=data.get("seed"),
            spec_sha256=data.get("spec_sha256"),
            reference_time_utc=data.get("reference_time_utc"),
            content_origin=str(data["content_origin"]),
            provenance=ProvenanceRecord.from_dict(data["provenance"]),
            items=[BundleItem.from_dict(entry) for entry in data.get("items", [])],
            summary_counts={k: int(v) for k, v in data.get("summary_counts", {}).items()},
            content_digest_sha256=str(data.get("content_digest_sha256", "")),
            device_mutation_statement=str(data.get("device_mutation_statement", "")),
            openly_synthetic_tag=str(data.get("openly_synthetic_tag", "")),
            warnings=list(data.get("warnings", [])),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class ImportedDataset:
    """Result of importing user-supplied data without relabelling it as generated."""

    source_path: str
    detected_kind: str
    imported_items: list[dict[str, Any]]
    suggested_actions: list[dict[str, Any]]
    files: list[BundleItem]
    warnings: list[dict[str, Any]]
    content_origin: str = "user_supplied"
    manifest: Manifest | None = None
    output_dir: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.content_origin != "user_supplied":
            raise ValueError(
                "ImportedDataset.content_origin must remain 'user_supplied', "
                f"got {self.content_origin!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "detected_kind": self.detected_kind,
            "content_origin": self.content_origin,
            "is_synthetic": False,
            "output_dir": self.output_dir,
            "imported_items": list(self.imported_items),
            "suggested_actions": list(self.suggested_actions),
            "files": [entry.to_dict() for entry in self.files],
            "warnings": list(self.warnings),
            "manifest": self.manifest.to_dict() if self.manifest is not None else None,
            "metadata": dict(self.metadata),
        }
