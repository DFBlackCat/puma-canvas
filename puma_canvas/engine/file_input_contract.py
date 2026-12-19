"""What reviewed Android and iOS gallery inputs actually accept. This does not add a provider."""

from __future__ import annotations

from typing import Any

# Semantics of the reviewed integration, not a claim about all app versions.
REVIEWED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
_GALLERY_POSITION: dict[tuple[str, str], set[str]] = {
    ("whatsapp", "send_media"): {"index"},
    ("whatsapp", "change_profile_picture"): {"index"},
    ("telegram", "send_media_from_gallery"): {"media_index"},
    ("telegram_web", "send_media_from_gallery"): {"media_index"},
    ("slack", "send_picture"): {"picture_id"},
    ("teleguard", "send_picture"): {"picture_id"},
    ("ios_whatsapp", "send_media"): {"index"},
    ("ios_telegram", "send_media_from_gallery"): {"media_index"},
    ("ios_messages", "send_media"): {"index"},
}


def gallery_input_notes(target: dict, definition: dict) -> dict[str, str]:
    """Context-only hints. A gallery position is a valid input, not an exact file ID."""
    platform = str((definition or {}).get("platform") or "").lower()
    if platform not in {"android", "ios"} or (definition or {}).get("commit") != REVIEWED_COMMIT:
        return {}
    app_id = str((target or {}).get("app_id") or "")
    action_id = str((target or {}).get("action_id") or "")
    if (platform == "ios") != app_id.startswith("ios_"):
        return {}
    fields = _GALLERY_POSITION.get((app_id, action_id), ())
    if not fields:
        return {}
    library = "photo library" if platform == "ios" else "gallery"
    return {
        field: (
            f"This input selects a position in the phone’s {library}, not an exact file. "
            "A picture created by an earlier action cannot be attached by its receipt here."
        )
        for field in sorted(fields)
    }


def is_gallery_position_field(
    app_id: str,
    action_id: str,
    field_name: str,
    *,
    definition: dict | None = None,
) -> bool:
    """Return True when the target field selects a gallery/photo-library position."""
    if not app_id or not action_id or not field_name:
        return False
    if field_name in _GALLERY_POSITION.get((app_id, action_id), ()):
        return True
    if isinstance(definition, dict):
        return field_name in gallery_input_notes({"app_id": app_id, "action_id": action_id}, definition)
    return False


def exact_file_identity_inputs(target: dict, definition: dict) -> list[str]:
    """Return ONLY input field names explicitly declared as exact-file-identity consumers.

    Gallery-position fields are never returned even if misdeclared. For current
    gallery-only PUMA 7.1.0 consumers this returns an empty list.
    """
    if not isinstance(target, dict) or not isinstance(definition, dict):
        return []
    app_id = str(target.get("app_id") or "")
    action_id = str(target.get("action_id") or "")
    if not app_id or not action_id:
        return []
    action = next(
        (
            a for a in (definition.get("actions") or ())
            if isinstance(a, dict) and a.get("id") == action_id
        ),
        None,
    )
    if not action:
        return []
    gallery_fields = set(_GALLERY_POSITION.get((app_id, action_id), ())) | set(
        gallery_input_notes(target, definition).keys()
    )
    declared: set[str] = set()
    for field in action.get("fields") or ():
        if not isinstance(field, dict):
            continue
        name = field.get("name")
        if not isinstance(name, str) or not name:
            continue
        if field.get("exact_file_identity") is True or field.get("input_contract") == "exact_device_file_identity":
            declared.add(name)
    raw_list = action.get("exact_file_identity_inputs")
    if isinstance(raw_list, (list, tuple, set)):
        for name in raw_list:
            if isinstance(name, str) and name:
                declared.add(name)
    return sorted(declared - gallery_fields)


def catalogue_device_file_chain_audit(definitions: dict[str, dict]) -> dict[str, Any]:
    """Honestly audit action definitions for native device-produced file chaining support."""
    native_file_producers: list[dict[str, Any]] = []
    exact_file_consumers: list[dict[str, Any]] = []
    gallery_position_consumers: list[dict[str, Any]] = []
    output_spec_fn = None

    for key, defn in sorted((definitions or {}).items()):
        if not isinstance(defn, dict):
            continue
        app_id = str(defn.get("id") or key)
        platform = str(defn.get("platform") or "").lower()
        commit = str(defn.get("commit") or "")
        for act in defn.get("actions") or ():
            if not isinstance(act, dict):
                continue
            action_id = str(act.get("id") or "")
            if not action_id:
                continue
            target = {"app_id": app_id, "action_id": action_id}
            out = act.get("output")
            if not isinstance(out, dict):
                if output_spec_fn is None:
                    import action_catalog
                    output_spec_fn = action_catalog.action_output_spec
                out = output_spec_fn(act)
            if out.get("has_output") is True and out.get("device_local_file") is True:
                native_file_producers.append({
                    "app_id": app_id,
                    "action_id": action_id,
                    "platform": platform,
                    "commit": commit,
                    "return_type": str(out.get("return_type") or "unknown"),
                })
            exact_fields = exact_file_identity_inputs(target, defn)
            if exact_fields:
                exact_file_consumers.append({
                    "app_id": app_id,
                    "action_id": action_id,
                    "platform": platform,
                    "commit": commit,
                    "fields": exact_fields,
                })
            gallery_notes = gallery_input_notes(target, defn)
            if gallery_notes:
                gallery_position_consumers.append({
                    "app_id": app_id,
                    "action_id": action_id,
                    "platform": platform,
                    "commit": commit,
                    "fields": sorted(gallery_notes.keys()),
                })

    producer_platforms = {p["platform"] or "unknown" for p in native_file_producers}
    consumer_platforms = {c["platform"] or "unknown" for c in exact_file_consumers}
    end_to_end_supported = bool(producer_platforms & consumer_platforms)
    if end_to_end_supported:
        limitation_note = (
            f"Catalogue at {REVIEWED_COMMIT} declares {len(native_file_producers)} native device-file "
            f"producer(s) and {len(exact_file_consumers)} exact-file-identity consumer(s) "
            f"({len(gallery_position_consumers)} gallery-position consumer(s)). "
            "Live on-device SHA-256 verification is still required before consumer dispatch."
        )
    else:
        limitation_note = (
            f"Reviewed PUMA commit {REVIEWED_COMMIT} exposes {len(native_file_producers)} native "
            f"device-file producer(s) and {len(exact_file_consumers)} exact-file-identity consumer(s) "
            f"({len(gallery_position_consumers)} gallery-position consumer(s)). "
            "End-to-end device-produced file chaining is not supported natively in this catalogue."
        )
    return {
        "reviewed_commit": REVIEWED_COMMIT,
        "native_file_producers": native_file_producers,
        "exact_file_consumers": exact_file_consumers,
        "gallery_position_consumers": gallery_position_consumers,
        "end_to_end_supported": end_to_end_supported,
        "limitation_note": limitation_note,
    }
