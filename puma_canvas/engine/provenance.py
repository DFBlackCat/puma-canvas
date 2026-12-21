"""Protected binding redaction and synthetic provenance helpers."""

from __future__ import annotations

import copy
import re
from typing import Any

_SENSITIVE_BINDING_KEYS = re.compile(r"(password|secret|token|pin|cookie|credential|api_key)", re.I)
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def normalize_synthetic_provenance(
    raw: Any,
    *,
    require_explicit: bool = False,
) -> dict[str, Any] | None:
    """Validate and normalise explicit synthetic attribution metadata.

    Refuses any payload that claims ``is_synthetic`` is false or omits it when
    synthetic provenance metadata is present.
    """
    if raw is None:
        if require_explicit:
            raise ValueError("Synthetic provenance must explicitly declare is_synthetic: true.")
        return None
    if not isinstance(raw, dict):
        raise ValueError("synthetic_provenance must be a JSON object.")
    if raw.get("is_synthetic") is not True:
        raise ValueError("synthetic_provenance must explicitly set is_synthetic to true.")

    raw_sha = str(raw.get("manifest_sha256") or "").strip().lower()
    if raw_sha and not _HEX64_RE.fullmatch(raw_sha):
        raise ValueError("synthetic_provenance.manifest_sha256 must be a 64-character lowercase hex SHA-256 digest.")

    raw_seed = raw.get("seed")
    if isinstance(raw_seed, bool):
        seed_val: Any = None
    elif isinstance(raw_seed, int):
        seed_val = raw_seed
    elif raw_seed is None or raw_seed == "":
        seed_val = None
    else:
        seed_val = str(raw_seed).strip()[:64]

    raw_claims = raw.get("device_claims")
    device_claims = _redact_mapping(copy.deepcopy(raw_claims)) if isinstance(raw_claims, dict) else {}

    out: dict[str, Any] = {
        "is_synthetic": True,
        "generator": str(raw.get("generator") or "unknown").strip()[:120] or "unknown",
        "version": str(raw.get("version") or "").strip()[:64],
        "seed": seed_val,
        "manifest_sha256": raw_sha,
        "provenance_stage": str(raw.get("provenance_stage") or "generated").strip()[:64] or "generated",
        "device_claims": device_claims,
    }
    for extra_key in ("bundle_name", "bundle_id", "created_at", "generated_at", "blueprint_id", "description"):
        if raw.get(extra_key) not in (None, ""):
            out[extra_key] = str(raw[extra_key]).strip()[:240]
    return out


def _redact_mapping(data: dict) -> dict:
    cleaned = {}
    for k, v in data.items():
        if _SENSITIVE_BINDING_KEYS.search(str(k)):
            cleaned[k] = "[REDACTED]"
        elif isinstance(v, dict):
            cleaned[k] = _redact_mapping(v)
        else:
            cleaned[k] = v
    return cleaned


def _redact_provenance(prov: dict) -> dict:
    """Redact credential-like values if present in variable provenance before persisting."""
    out = dict(prov)
    clean_bindings = {}
    for k, meta in (prov.get("bindings_used") or {}).items():
        entry = dict(meta)
        if _SENSITIVE_BINDING_KEYS.search(k):
            entry["value"] = "[REDACTED]"
        clean_bindings[k] = entry
    out["bindings_used"] = clean_bindings
    for bucket in ("raw_inputs", "resolved_inputs", "effective_inputs"):
        if isinstance(prov.get(bucket), dict):
            out[bucket] = {
                k: ("[REDACTED]" if _SENSITIVE_BINDING_KEYS.search(str(k)) else v)
                for k, v in prov[bucket].items()
            }
    if isinstance(prov.get("configured_account"), dict):
        out["configured_account"] = {
            k: ("[REDACTED]" if _SENSITIVE_BINDING_KEYS.search(str(k)) else v)
            for k, v in prov["configured_account"].items()
        }
    if isinstance(prov.get("configuration_snapshot"), dict):
        out["configuration_snapshot"] = _redact_mapping(prov["configuration_snapshot"])
    if isinstance(prov.get("intended_activity"), dict):
        out["intended_activity"] = _redact_mapping(prov["intended_activity"])
    return out


def _is_sensitive_param(field_name: str, field_def: dict | None = None) -> bool:
    if _SENSITIVE_BINDING_KEYS.search(str(field_name or "")):
        return True
    pm = (field_def or {}).get("presentation") if isinstance((field_def or {}).get("presentation"), dict) else {}
    if pm.get("secret") or pm.get("masked"):
        return True
    try:
        import presentation_catalog
        return bool(presentation_catalog._is_secret_field(str(field_name or "")))
    except Exception:
        return False
