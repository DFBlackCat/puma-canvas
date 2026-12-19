"""What reviewed Android gallery inputs actually accept. This does not add a provider."""

# Semantics of the reviewed integration, not a claim about all app versions.
REVIEWED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
_GALLERY_POSITION = {
    ("whatsapp", "send_media"): {"index"},
    ("telegram", "send_media_from_gallery"): {"media_index"},
    ("slack", "send_picture"): {"picture_id"},
    ("teleguard", "send_picture"): {"picture_id"},
}


def gallery_input_notes(target: dict, definition: dict) -> dict[str, str]:
    """Context-only hints. A gallery position is a valid input, not an exact file ID."""
    if definition.get("platform") != "android" or definition.get("commit") != REVIEWED_COMMIT:
        return {}
    fields = _GALLERY_POSITION.get((target.get("app_id"), target.get("action_id")), ())
    return {field: "This input selects a position in the phone’s gallery, not an exact file. "
                   "A picture created by an earlier action cannot be attached by its receipt here."
            for field in fields}
