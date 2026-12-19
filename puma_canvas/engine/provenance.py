"""Protected binding redaction, unchanged from the scenario engine."""

import re

_SENSITIVE_BINDING_KEYS = re.compile(r"(password|secret|token|pin|cookie|credential|api_key)", re.I)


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
