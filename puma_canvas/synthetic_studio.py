"""Self-contained offline synthetic studio generator and Canvas route dispatcher.

Pure Python standard library only: zero generative AI, zero cloud APIs, and zero
external dependencies. Works in clean recipient installs without requiring
``puma-synthetic-090`` to be present on disk.

All generated identifiers stay strictly fictional:
- UK Ofcom drama mobile numbers (``07700 900000``-``07700 900999``).
- RFC 2606 ``.example`` email addresses (and ``example.org`` sample URLs).
- Unallocated ``ZZ99`` postcode markers.

Explicit dual-attribution layers are recorded separately in every bundle so
synthetic content generation, automated scenario execution, manual practitioner
activity, and controlled disposable provisioning are never conflated.

Typical 2-line mount in ``server.py``::

    from puma_canvas.synthetic_studio import handle_synthetic_studio_route
    status, payload, ctype = handle_synthetic_studio_route(method, route, body)
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import html
import json
import math
import random
import re
import struct
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

OPENLY_SYNTHETIC_TAG = "OPENLY_SYNTHETIC"
STUDIO_VERSION = "0.8.0-b3"
STUDIO_SCHEMA = "puma-synthetic-studio-config-v1"
MANIFEST_SCHEMA = "puma-synthetic-ground-truth-v1"
MANIFEST_FILENAME = "synthetic_ground_truth_manifest.json"
SCENARIO_SCHEMA = "puma-scenario-v1"
SCENARIO_FILENAME = "canvas_scenario.json"
IMPORT_BUNDLE_SCHEMA = "puma-synthetic-import-bundle-v1"
IMPORT_BUNDLE_FILENAME = "synthetic_import_bundle.json"
RELATIONSHIPS_FILENAME = "relationships.json"
PREVIEW_FILENAME = "preview.html"
PROVISIONING_MANIFEST_FILENAME = "provisioning_manifest.json"

PINNED_PUMA_VERSION = "7.1.0"
PINNED_PUMA_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
DEFAULT_HOST_PORT = 18990
DEFAULT_BASE_UTC = "2026-06-15T09:00:00Z"
DEFAULT_BRIGHTNESS_PCT = 55
DEFAULT_CHROME_TAB_INDEX = 1
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
BANNER_TEXT = "SYNTHETIC TEST FIXTURE \u2014 NOT REAL DATA"

DRAMA_PHONE_PREFIX = "07700 900"
DRAMA_PHONE_RE = re.compile(r"^07700 900\d{3}$")
EXAMPLE_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.example$")
ZZ99_POSTCODE_RE = re.compile(r"^ZZ99 \d[A-Z]{2}$")
SAFE_BUNDLE_ID_RE = re.compile(r"^studio_s\d+_[0-9a-f]{12}$")
SAFE_ROLE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
ALLOWED_BRIEF_URL_RE = re.compile(
    r"^(?:http://(?:10\.0\.2\.2|127\.0\.0\.1):\d{1,5}/[^\s\"'<>]+|https://example\.org/[^\s\"'<>]+)$"
)

ALLOWED_RELATION_TYPES: tuple[str, ...] = (
    "colleague",
    "neighbour",
    "friend",
    "contact",
    "household",
)

ALLOWED_APPLICATIONS: tuple[str, ...] = (
    "settings",
    "google_chrome",
    "open_camera",
)

SUPPORTED_NATIVE_ACTIONS: dict[tuple[str, str], dict[str, tuple[str, ...]]] = {
    ("settings", "set_brightness"): {"required": ("percentage",), "allowed": ("percentage",)},
    ("settings", "get_brightness"): {"required": (), "allowed": ()},
    ("google_chrome", "visit_url"): {"required": ("url_string", "tab_index"), "allowed": ("url_string", "tab_index")},
    ("open_camera", "take_picture"): {"required": (), "allowed": ("front_camera", "zoom_amount")},
    ("open_camera", "take_video"): {"required": ("duration",), "allowed": ("duration", "front_camera", "zoom_amount")},
}

CONVERSATION_THEMES: tuple[str, ...] = (
    "harbour bench kit check",
    "north locker inventory",
    "morning route sheet",
    "spare cable tray count",
    "test van checklist",
    "docking bay signage",
)

ATTRIBUTION_LAYERS: dict[str, dict[str, Any]] = {
    "synthetic_content": {
        "label": "Synthetic content",
        "origin": "offline_deterministic_generator",
        "provenance_stage": "generated",
        "description": (
            "Fictional personas, relationships, messages, placeholder PNGs, AVI fixture videos, "
            "notes, documents, and offline HTML briefs created on the host from a seed."
        ),
    },
    "automated_behaviour": {
        "label": "Automated behaviour",
        "origin": "canvas_scenario_engine",
        "provenance_stage": "planned_not_executed",
        "description": (
            "Structured Canvas scenario actions targeting pinned NFI PUMA 7.1.0 contracts "
            "(settings, google_chrome, open_camera); separate from file provisioning."
        ),
    },
    "manual_activity": {
        "label": "Manual activity",
        "origin": "practitioner_journal",
        "provenance_stage": "external_to_generator",
        "description": (
            "Human operator actions recorded separately in Canvas Journal; never fabricated "
            "or merged into synthetic generator output."
        ),
    },
    "provisioned_fixture": {
        "label": "Provisioned fixture",
        "origin": "controlled_disposable_provisioner",
        "provenance_stage": "separate_provisioning_stage",
        "description": (
            "Controlled placement of synthetic files onto an explicitly disposable emulator "
            "via synthetic_provisioner.py. Provisioning is not forensic extraction and never "
            "conceals synthetic origin."
        ),
    },
}

# Mirrors farm_domain.FORBIDDEN_SECRET_KEY so generated bundles pass import_synthetic_bundle().
_FORBIDDEN_SECRET_KEY_RE = re.compile(
    r"(?i)^(?:.*_)?(password|passcode|pin|otp|secret|api_key|client_secret|"
    r"auth_token|access_token|refresh_token|session_token|bearer_token|"
    r"private_key|cookie|credential_value|secret_ref)(?:_.*)?$"
)

_FIRST_NAMES = (
    "Alice", "Bob", "Clara", "David", "Elinor", "Fraser", "Gemma", "Harriet",
    "Ian", "Jodie", "Kieran", "Lydia", "Martin", "Nadia", "Owen", "Priya",
    "Rowan", "Samira", "Tariq", "Una",
)
_SURNAMES = (
    "Alder", "Bramwell", "Caldwell", "Darnell", "Ellison", "Fenwick",
    "Grantham", "Hawthorn", "Irving", "Kestrel", "Larkin", "Mercer",
    "Northwood", "Oakley", "Pemberton", "Quarry", "Redfern", "Sutton",
    "Thornton", "Waverley",
)
_ORGANISATIONS = (
    ("Northgate Example Supplies Ltd", "northgate-supplies.example"),
    ("Brackenridge Test Logistics Ltd", "brackenridge-logistics.example"),
    ("Severn Quay Mock Studio", "severn-quay.example"),
    ("Pennine Synthetic Services", "pennine-services.example"),
    ("Cinderford Demo Workshops", "cinderford-workshops.example"),
    ("Alderney Fixture Co", "alderney-fixture.example"),
)
_STREETS = (
    "Example Quay", "Fiction Lane", "Placeholder Parade",
    "Sandbox Row", "Testbed Close", "Fixture Terrace",
)
_TOWNS = (
    "Brackenbridge", "Westford", "Larkmoor", "Cinderford", "Millhaven", "Redbrook",
)
_ROLE_LABELS = (
    "alice_primary", "bob_primary", "coordinator",
    "depot_contact", "courier_contact", "reviewer_contact",
)
_RELATION_NOTES: dict[str, str] = {
    "colleague": "Fictional workplace contact sharing dry-run bench schedules.",
    "neighbour": "Fictional local resident on the placeholder estate street.",
    "friend": "Fictional social acquaintance referenced in training notes.",
    "contact": "Fictional general directory entry kept for scenario messaging.",
    "household": "Fictional shared-address household member for fixture testing.",
}
_RELATION_COLOURS: dict[str, str] = {
    "colleague": "#2563eb",
    "neighbour": "#0d9488",
    "friend": "#7c3aed",
    "contact": "#475569",
    "household": "#d97706",
}

_GLYPHS_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "10000", "11110", "00001", "00001", "11110"),
    "6": ("01110", "10000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00001", "01110"),
}

_FOLLOW_UP_PROMPTS = (
    "Confirmed the draft pack reference matches item {code} ({theme}). Please log a note once checked.",
    "Left the synthetic worksheet for {theme} in the shared folder under ref {code}. No live data attached.",
    "Checking whether slot {code} still fits the afternoon dry-run schedule for {theme}.",
    "Updated placeholder tag {code} so the {theme} training checklist stays aligned.",
)

_FOLLOW_UP_REPLIES = (
    "Acknowledged ref {code}. Keeping everything on the {theme} dry-run sheet until tomorrow.",
    "Seen and noted for {code}. The fictional checklist for {theme} looks consistent from my side.",
    "Works for me on slot {code}. Let me know if the {theme} bench layout changes.",
    "Got it for {code}. Ready to compare notes during the next {theme} practice slot.",
)


def _derive_rng(seed: int, domain: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}:{domain}".encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", ".", value.strip().lower()).strip(".") or "persona"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_compact_sha256(payload: dict[str, Any]) -> str:
    """Match scenario_engine.import_synthetic_bundle() canonical manifest digest."""
    raw = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return _sha256_bytes(raw)


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n").encode("utf-8")


def _parse_utc(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"UTC timestamp must be a non-empty string, got {value!r}")
    norm = value.strip()
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    dt = datetime.fromisoformat(norm)
    if dt.tzinfo is None:
        raise ValueError(f"UTC timestamp must include timezone offset or trailing 'Z': {value!r}")
    return dt.astimezone(timezone.utc)


def _format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _reject_secret_keys(payload: Any, *, path: str = "") -> None:
    if isinstance(payload, dict):
        for key, value in payload.items():
            ks = str(key).strip()
            if ks != "vault_reference" and _FORBIDDEN_SECRET_KEY_RE.match(ks):
                raise ValueError(
                    f"Config field '{path + ks}' cannot hold credentials or secrets; use vault_reference: null only."
                )
            _reject_secret_keys(value, path=f"{path}{ks}.")
    elif isinstance(payload, list):
        for idx, item in enumerate(payload):
            _reject_secret_keys(item, path=f"{path}[{idx}].")


def _generate_default_participants(seed: int, count: int = 4) -> list[dict[str, Any]]:
    rng = _derive_rng(seed, "studio_personas")
    used_phones: set[int] = set()
    used_names: set[tuple[str, str]] = set()
    participants: list[dict[str, Any]] = []

    for index in range(count):
        if index == 0:
            first_name, slot = "Alice", "alice"
        elif index == 1:
            first_name, slot = "Bob", "bob"
        else:
            first_name = rng.choice([n for n in _FIRST_NAMES if n not in ("Alice", "Bob")])
            slot = f"contact_{index + 1:02d}"

        surname = rng.choice(_SURNAMES)
        while (first_name, surname) in used_names:
            surname = rng.choice(_SURNAMES)
        used_names.add((first_name, surname))

        suffix = rng.randrange(0, 1000)
        while suffix in used_phones:
            suffix = rng.randrange(0, 1000)
        used_phones.add(suffix)

        phone_number = f"{DRAMA_PHONE_PREFIX}{suffix:03d}"
        org_name, org_domain = rng.choice(_ORGANISATIONS)
        street_num = rng.randint(1, 98)
        street = rng.choice(_STREETS)
        town = rng.choice(_TOWNS)
        postcode = f"ZZ99 {rng.randint(1, 9)}{''.join(rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ') for _ in range(2))}"

        display_name = f"{first_name} {surname}"
        slug = _slugify(display_name)
        handle = f"@{slug}.{slot}.s{abs(seed)}" if index >= 2 else f"@{slug}.s{abs(seed)}"
        email = f"{slug}.{index + 1:02d}@{org_domain}"
        role_label = _ROLE_LABELS[index] if index < len(_ROLE_LABELS) else f"participant_{index + 1:02d}"

        participants.append(
            {
                "persona_id": f"p_{index + 1:02d}",
                "blueprint_slot": slot,
                "display_name": display_name,
                "handle": handle,
                "role_label": role_label,
                "bio": f"Fictional {role_label.replace('_', ' ')} profile at {org_name} (seed {seed}).",
                "tags": ["synthetic", slot],
                "phone_number": phone_number,
                "email": email,
                "organisation": org_name,
                "address": {
                    "line1": f"{street_num} {street}",
                    "town": town,
                    "postcode": postcode,
                    "country": "United Kingdom (Fictional)",
                },
                "vault_reference": None,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return participants


def _generate_default_relationships(
    seed: int,
    participants: list[dict[str, Any]],
    *,
    base_utc: str = DEFAULT_BASE_UTC,
) -> list[dict[str, Any]]:
    rng = _derive_rng(seed, "studio_relationships")
    count = len(participants)
    edge_pairs: list[tuple[int, int]] = [(0, 1)]
    for idx in range(2, count):
        edge_pairs.append((0 if idx % 2 == 0 else 1, idx))
    if count >= 4:
        edge_pairs.append((2, 3))

    relationships: list[dict[str, Any]] = []
    for edge_index, (src_idx, dst_idx) in enumerate(edge_pairs, start=1):
        src, dst = participants[src_idx], participants[dst_idx]
        if edge_index == 1:
            relation_type = "colleague"
        elif edge_index - 1 < len(ALLOWED_RELATION_TYPES):
            relation_type = ALLOWED_RELATION_TYPES[edge_index - 1]
        else:
            relation_type = rng.choice(ALLOWED_RELATION_TYPES)
        offset_s = -rng.randint(86400, 86400 * 90)
        relationships.append(
            {
                "edge_id": f"edge_{edge_index:02d}",
                "source_id": src["persona_id"],
                "target_id": dst["persona_id"],
                "relation_type": relation_type,
                "established_offset_s": offset_s,
                "established_utc": _format_utc(_parse_utc(base_utc) + timedelta(seconds=offset_s)),
                "notes": _RELATION_NOTES[relation_type],
                "exact_display_name": dst["display_name"],
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return relationships


def default_studio_config(*, seed: int = 42) -> dict[str, Any]:
    """Return a validated, editable default configuration for Synthetic Studio."""
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError(f"seed must be an integer, got {seed!r}")
    participants = _generate_default_participants(seed, count=4)
    relationships = _generate_default_relationships(seed, participants, base_utc=DEFAULT_BASE_UTC)
    return {
        "schema_version": STUDIO_SCHEMA,
        "seed": seed,
        "conversation_theme": CONVERSATION_THEMES[0],
        "message_count": 10,
        "media_count": 2,
        "document_count": 2,
        "video_count": 1,
        "relative_timeline_hours": 6,
        "base_utc": DEFAULT_BASE_UTC,
        "host_port": DEFAULT_HOST_PORT,
        "brightness_pct": DEFAULT_BRIGHTNESS_PCT,
        "chrome_tab_index": DEFAULT_CHROME_TAB_INDEX,
        "applications": ["settings", "google_chrome"],
        "target_devices": [
            {
                "role_id": "device_a",
                "label": "Primary Test Device (Android 15 AVD)",
                "platform": "android",
                "persona_slot": "alice",
                "serial": "",
            }
        ],
        "role_bindings": {"device_a": ""},
        "participants": participants,
        "relationships": relationships,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }


def _validate_int_range(value: Any, name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer between {lo} and {hi}, got {value!r}")
    if value < lo or value > hi:
        raise ValueError(f"{name} must be between {lo} and {hi}, got {value}")
    return value


def _validate_participant(
    idx: int,
    raw: dict[str, Any],
    *,
    seed: int,
    strict_safety: bool,
    warnings: list[str],
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"participants[{idx}] must be an object")
    if raw.get("synthetic") is False or raw.get("is_synthetic") is False:
        raise ValueError(f"participants[{idx}] cannot set synthetic to false")
    if raw.get("vault_reference") is not None:
        raise ValueError(f"participants[{idx}].vault_reference must remain null in synthetic studio configs")

    pid = str(raw.get("persona_id") or f"p_{idx + 1:02d}").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", pid):
        raise ValueError(f"participants[{idx}].persona_id has invalid characters: {pid!r}")

    display_name = str(raw.get("display_name") or "").strip()
    if not display_name:
        raise ValueError(f"participants[{idx}].display_name must be a non-empty string")
    display_name = display_name[:120]

    slot = str(raw.get("blueprint_slot") or ("alice" if idx == 0 else "bob" if idx == 1 else f"contact_{idx + 1:02d}")).strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", slot):
        raise ValueError(f"participants[{idx}].blueprint_slot is invalid: {slot!r}")

    raw_handle = str(raw.get("handle") or f"@{_slugify(display_name)}.s{abs(seed)}").strip()
    if not raw_handle.startswith("@"):
        raw_handle = f"@{raw_handle}"
        warnings.append(f"participants[{idx}].handle normalised with leading '@'")
    handle = raw_handle[:80]

    role_label = str(raw.get("role_label") or f"participant_{idx + 1:02d}").strip()[:64]
    bio = str(raw.get("bio") or f"Fictional {role_label.replace('_', ' ')} profile (seed {seed}).").strip()[:400]
    organisation = str(raw.get("organisation") or "Northgate Example Supplies Ltd").strip()[:120]

    raw_tags = raw.get("tags", ["synthetic", slot])
    if not isinstance(raw_tags, list) or not all(isinstance(t, str) and t.strip() for t in raw_tags):
        raise ValueError(f"participants[{idx}].tags must be a list of non-empty strings")
    tags = [t.strip()[:48] for t in raw_tags]
    if "synthetic" not in [t.lower() for t in tags]:
        tags.append("synthetic")

    phone = str(raw.get("phone_number") or f"{DRAMA_PHONE_PREFIX}{(abs(seed) * 17 + idx) % 1000:03d}").strip()
    if not DRAMA_PHONE_RE.fullmatch(phone):
        msg = (
            f"participants[{idx}].phone_number ({phone!r}) is outside the UK drama range "
            "07700 900000-07700 900999"
        )
        if strict_safety:
            raise ValueError(msg)
        warnings.append(msg)

    email = str(raw.get("email") or f"{_slugify(display_name)}.{idx + 1:02d}@example.example").strip().lower()
    if not EXAMPLE_EMAIL_RE.fullmatch(email):
        msg = f"participants[{idx}].email ({email!r}) must use the RFC 2606 .example domain"
        if strict_safety:
            raise ValueError(msg)
        warnings.append(msg)

    raw_addr = raw.get("address")
    if raw_addr is None:
        raw_addr = {
            "line1": f"{idx + 1} Example Quay",
            "town": "Brackenbridge",
            "postcode": f"ZZ99 {(idx % 9) + 1}AA",
            "country": "United Kingdom (Fictional)",
        }
    if not isinstance(raw_addr, dict):
        raise ValueError(f"participants[{idx}].address must be an object")
    postcode = str(raw_addr.get("postcode") or f"ZZ99 {(idx % 9) + 1}AA").strip()
    if not ZZ99_POSTCODE_RE.fullmatch(postcode):
        msg = f"participants[{idx}].address.postcode ({postcode!r}) must use unallocated ZZ99 prefix"
        if strict_safety:
            raise ValueError(msg)
        warnings.append(msg)
    address = {
        "line1": str(raw_addr.get("line1") or f"{idx + 1} Example Quay").strip()[:120],
        "town": str(raw_addr.get("town") or "Brackenbridge").strip()[:80],
        "postcode": postcode[:16],
        "country": str(raw_addr.get("country") or "United Kingdom (Fictional)").strip()[:80],
    }

    return {
        "persona_id": pid,
        "blueprint_slot": slot,
        "display_name": display_name,
        "exact_display_name": display_name,
        "handle": handle,
        "role_label": role_label,
        "bio": bio,
        "tags": tags,
        "phone_number": phone,
        "email": email,
        "organisation": organisation,
        "address": address,
        "vault_reference": None,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }


def validate_studio_config(
    config: dict[str, Any] | None,
    *,
    strict_safety: bool = True,
) -> dict[str, Any]:
    """Validate and normalise a Synthetic Studio practitioner configuration."""
    if config is None:
        return default_studio_config()
    if not isinstance(config, dict):
        raise ValueError("Studio config must be a JSON object.")

    _reject_secret_keys(config)

    if config.get("synthetic") is False or config.get("is_synthetic") is False:
        raise ValueError("Studio config cannot disable synthetic attribution (synthetic must be true).")

    raw_seed = config.get("seed", 42)
    if isinstance(raw_seed, bool) or not isinstance(raw_seed, int):
        raise ValueError(f"seed must be an integer, got {raw_seed!r}")
    seed = raw_seed

    defaults = default_studio_config(seed=seed)
    warnings: list[str] = []

    theme = str(config.get("conversation_theme", defaults["conversation_theme"]) or "").strip()
    if not theme:
        raise ValueError("conversation_theme must be a non-empty string")
    theme = theme[:120]

    message_count = _validate_int_range(config.get("message_count", defaults["message_count"]), "message_count", 1, 200)
    media_count = _validate_int_range(config.get("media_count", defaults["media_count"]), "media_count", 1, 24)
    document_count = _validate_int_range(config.get("document_count", defaults["document_count"]), "document_count", 1, 16)
    video_count = _validate_int_range(config.get("video_count", defaults["video_count"]), "video_count", 0, 8)
    timeline_hours = _validate_int_range(
        config.get("relative_timeline_hours", defaults["relative_timeline_hours"]),
        "relative_timeline_hours",
        1,
        720,
    )
    host_port = _validate_int_range(config.get("host_port", defaults["host_port"]), "host_port", 1, 65535)
    brightness_pct = _validate_int_range(config.get("brightness_pct", defaults["brightness_pct"]), "brightness_pct", 0, 100)
    chrome_tab_index = _validate_int_range(
        config.get("chrome_tab_index", defaults["chrome_tab_index"]),
        "chrome_tab_index",
        1,
        20,
    )

    base_utc = _format_utc(_parse_utc(str(config.get("base_utc", DEFAULT_BASE_UTC))))

    raw_apps = config.get("applications", defaults["applications"])
    if not isinstance(raw_apps, list) or not raw_apps:
        raise ValueError("applications must be a non-empty list")
    applications: list[str] = []
    for app_id in raw_apps:
        cleaned_app = str(app_id).strip()
        if cleaned_app not in ALLOWED_APPLICATIONS:
            raise ValueError(
                f"Unsupported application {cleaned_app!r}; allowed: {', '.join(ALLOWED_APPLICATIONS)}"
            )
        if cleaned_app not in applications:
            applications.append(cleaned_app)

    raw_participants = config.get("participants")
    if raw_participants is None:
        participant_count = _validate_int_range(config.get("participant_count", 4), "participant_count", 2, 20)
        participants = _generate_default_participants(seed, count=participant_count)
        for p in participants:
            p["exact_display_name"] = p["display_name"]
    else:
        if not isinstance(raw_participants, list) or len(raw_participants) < 2:
            raise ValueError("participants must be a list containing at least 2 fictional personas")
        if len(raw_participants) > 50:
            raise ValueError("participants cannot exceed 50 entries")
        participants = [
            _validate_participant(i, entry, seed=seed, strict_safety=strict_safety, warnings=warnings)
            for i, entry in enumerate(raw_participants)
        ]

    seen_pids: set[str] = set()
    seen_slots: set[str] = set()
    for p in participants:
        if p["persona_id"] in seen_pids:
            raise ValueError(f"Duplicate persona_id: {p['persona_id']!r}")
        if p["blueprint_slot"] in seen_slots:
            raise ValueError(f"Duplicate blueprint_slot: {p['blueprint_slot']!r}")
        seen_pids.add(p["persona_id"])
        seen_slots.add(p["blueprint_slot"])

    by_id = {p["persona_id"]: p for p in participants}
    raw_rels = config.get("relationships")
    if raw_rels is None:
        relationships = _generate_default_relationships(seed, participants, base_utc=base_utc)
    else:
        if not isinstance(raw_rels, list) or not raw_rels:
            raise ValueError("relationships must be a non-empty list")
        relationships = []
        seen_eids: set[str] = set()
        for ridx, entry in enumerate(raw_rels):
            if not isinstance(entry, dict):
                raise ValueError(f"relationships[{ridx}] must be an object")
            if entry.get("synthetic") is False:
                raise ValueError(f"relationships[{ridx}] cannot set synthetic to false")
            eid = str(entry.get("edge_id") or f"edge_{ridx + 1:02d}").strip()
            if eid in seen_eids:
                raise ValueError(f"Duplicate edge_id: {eid!r}")
            seen_eids.add(eid)
            src_id = str(entry.get("source_id") or "").strip()
            dst_id = str(entry.get("target_id") or "").strip()
            if src_id not in by_id or dst_id not in by_id:
                raise ValueError(f"relationships[{ridx}] references unknown persona ({src_id!r} -> {dst_id!r})")
            if src_id == dst_id:
                raise ValueError(f"relationships[{ridx}] cannot link a persona to itself ({src_id!r})")
            rel_type = str(entry.get("relation_type") or "").strip()
            if rel_type not in ALLOWED_RELATION_TYPES:
                raise ValueError(
                    f"relationships[{ridx}].relation_type {rel_type!r} unsupported; "
                    f"allowed: {', '.join(ALLOWED_RELATION_TYPES)}"
                )
            offset_s = entry.get("established_offset_s", -86400 * (ridx + 1))
            if isinstance(offset_s, bool) or not isinstance(offset_s, int):
                raise ValueError(f"relationships[{ridx}].established_offset_s must be an integer")
            relationships.append(
                {
                    "edge_id": eid,
                    "source_id": src_id,
                    "target_id": dst_id,
                    "relation_type": rel_type,
                    "established_offset_s": offset_s,
                    "established_utc": _format_utc(_parse_utc(base_utc) + timedelta(seconds=offset_s)),
                    "notes": str(entry.get("notes") or _RELATION_NOTES[rel_type]).strip()[:300],
                    "exact_display_name": by_id[dst_id]["display_name"],
                    "synthetic": True,
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                }
            )

    raw_targets = config.get("target_devices", defaults["target_devices"])
    if not isinstance(raw_targets, list) or not raw_targets:
        raise ValueError("target_devices must be a non-empty list")
    target_devices: list[dict[str, Any]] = []
    seen_roles: set[str] = set()
    for tidx, td in enumerate(raw_targets):
        if not isinstance(td, dict):
            raise ValueError(f"target_devices[{tidx}] must be an object")
        role_id = str(td.get("role_id") or "").strip()
        if not SAFE_ROLE_ID_RE.fullmatch(role_id):
            raise ValueError(f"target_devices[{tidx}].role_id is invalid: {role_id!r}")
        if role_id in seen_roles:
            raise ValueError(f"Duplicate target_devices role_id: {role_id!r}")
        seen_roles.add(role_id)
        target_devices.append(
            {
                "role_id": role_id,
                "label": str(td.get("label") or f"Test Device ({role_id})").strip()[:120],
                "platform": str(td.get("platform") or "android").strip()[:32],
                "persona_slot": str(td.get("persona_slot") or participants[0]["blueprint_slot"]).strip()[:40],
                "serial": str(td.get("serial") or "").strip()[:80],
            }
        )

    raw_bindings = config.get("role_bindings", {})
    if not isinstance(raw_bindings, dict):
        raise ValueError("role_bindings must be an object mapping role_id to device serial or ID")
    role_bindings = {str(k).strip(): str(v or "").strip()[:120] for k, v in raw_bindings.items()}
    for td in target_devices:
        role_bindings.setdefault(td["role_id"], td["serial"])

    explicit_url = config.get("case_brief_url")
    resolved_brief_url = build_case_brief_url(
        seed,
        port=host_port,
        explicit_url=str(explicit_url).strip() if explicit_url is not None and str(explicit_url).strip() else None,
    )

    return {
        "schema_version": STUDIO_SCHEMA,
        "seed": seed,
        "conversation_theme": theme,
        "message_count": message_count,
        "media_count": media_count,
        "document_count": document_count,
        "video_count": video_count,
        "relative_timeline_hours": timeline_hours,
        "base_utc": base_utc,
        "host_port": host_port,
        "brightness_pct": brightness_pct,
        "chrome_tab_index": chrome_tab_index,
        "case_brief_url": resolved_brief_url,
        "applications": applications,
        "target_devices": target_devices,
        "role_bindings": role_bindings,
        "participants": participants,
        "relationships": relationships,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        "validation_warnings": warnings,
    }


def case_brief_html_relative_path(seed: int) -> str:
    return f"web/synth_s{abs(seed)}_case_brief.html"


def build_case_brief_url(seed: int, *, port: int = DEFAULT_HOST_PORT, explicit_url: str | None = None) -> str:
    if explicit_url is not None:
        candidate = explicit_url.strip()
        if not ALLOWED_BRIEF_URL_RE.fullmatch(candidate):
            raise ValueError(
                "case_brief_url must target Android loopback (http://10.0.2.2:<port>/...), "
                f"host loopback (http://127.0.0.1:<port>/...), or https://example.org/..., got {candidate!r}"
            )
        return candidate
    _validate_int_range(port, "host_port", 1, 65535)
    return f"http://10.0.2.2:{port}/{case_brief_html_relative_path(seed)}"


def _build_sample_url(seed: int) -> str:
    token = hashlib.sha256(f"puma-studio-url:{seed}".encode("utf-8")).hexdigest()[:8]
    return f"https://example.org/puma-synthetic/seed-{seed}/{token}"


def _primary_media_filename(seed: int) -> str:
    return f"synth_s{abs(seed)}_img_01.png"


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = binascii.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _text_chunk(keyword: str, value: str) -> bytes:
    return _png_chunk(b"tEXt", keyword.encode("latin-1") + b"\x00" + value.encode("latin-1", errors="replace"))


def _draw_pixel(buf: bytearray, width: int, height: int, x: int, y: int, rgb: tuple[int, int, int]) -> None:
    if 0 <= x < width and 0 <= y < height:
        idx = (y * width + x) * 3
        buf[idx] = rgb[0]
        buf[idx + 1] = rgb[1]
        buf[idx + 2] = rgb[2]


def _draw_bitmap_label(
    buf: bytearray,
    width: int,
    height: int,
    text: str,
    start_x: int,
    start_y: int,
    scale: int,
    rgb: tuple[int, int, int],
) -> None:
    cursor_x = start_x
    for ch in text.upper():
        glyph = _GLYPHS_5X7.get(ch, _GLYPHS_5X7[" "])
        for row_idx, row in enumerate(glyph):
            for col_idx, bit in enumerate(row):
                if bit == "1":
                    for dy in range(scale):
                        for dx in range(scale):
                            _draw_pixel(
                                buf,
                                width,
                                height,
                                cursor_x + col_idx * scale + dx,
                                start_y + row_idx * scale + dy,
                                rgb,
                            )
        cursor_x += 6 * scale


def render_placeholder_png(
    seed: int,
    asset_id: str,
    asset_index: int,
    represented_scenario_time: str,
    *,
    width: int = 160,
    height: int = 120,
) -> tuple[bytes, dict[str, Any]]:
    """Render a deterministic stdlib PNG tagged with ``OPENLY_SYNTHETIC`` metadata."""
    rng = _derive_rng(seed, f"studio_media:{asset_index}")
    primary = (rng.randint(32, 110), rng.randint(80, 170), rng.randint(130, 220))
    accent = (rng.randint(180, 238), rng.randint(110, 185), rng.randint(45, 115))
    bg = (242, 245, 248)
    ink = (24, 34, 48)

    buf = bytearray(width * height * 3)
    for y in range(height):
        for x in range(width):
            if x < 4 or x >= width - 4 or y < 4 or y >= height - 4 or y < 26:
                rgb = primary
            elif y >= height - 22:
                rgb = accent if ((x + y) // 8) % 2 == 0 else primary
            elif (x // 16 + y // 16) % 2 == 0:
                rgb = bg
            else:
                rgb = (bg[0] - 10, bg[1] - 10, bg[2] - 8)
            idx = (y * width + x) * 3
            buf[idx] = rgb[0]
            buf[idx + 1] = rgb[1]
            buf[idx + 2] = rgb[2]

    label = f"S{abs(seed) % 10000:04d}-{asset_index:02d}"
    _draw_bitmap_label(buf, width, height, "SYNTHETIC", 12, 8, 2, (255, 255, 255))
    _draw_bitmap_label(buf, width, height, label, 14, 52, 2, ink)

    rgb_bytes = bytes(buf)
    pixel_sha = _sha256_bytes(rgb_bytes)
    metadata = {
        "Classification": OPENLY_SYNTHETIC_TAG,
        "Generator": f"puma_canvas.synthetic_studio/{STUDIO_VERSION}",
        "Synthetic-Asset-ID": asset_id,
        "Synthetic-Pixel-SHA256": pixel_sha,
        "Synthetic-Scenario-Time": represented_scenario_time,
        "Synthetic-Seed": str(seed),
    }

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = bytearray()
    stride = width * 3
    for y in range(height):
        raw_scanlines.append(0)
        start = y * stride
        raw_scanlines.extend(rgb_bytes[start : start + stride])
    compressed = zlib.compress(bytes(raw_scanlines), level=9)

    parts = [PNG_SIGNATURE, _png_chunk(b"IHDR", ihdr)]
    for key in sorted(metadata):
        parts.append(_text_chunk(key, metadata[key]))
    parts.append(_png_chunk(b"IDAT", compressed))
    parts.append(_png_chunk(b"IEND", b""))
    png_bytes = b"".join(parts)

    return png_bytes, {
        "asset_id": asset_id,
        "width": width,
        "height": height,
        "backend_used": "stdlib",
        "accent_rgb": list(accent),
        "pixel_sha256": pixel_sha,
        "sha256": _sha256_bytes(png_bytes),
        "size_bytes": len(png_bytes),
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        "attribution_category": "synthetic_content",
        "synthetic": True,
    }


def _riff_chunk(fourcc: bytes, payload: bytes) -> bytes:
    pad = b"\x00" if len(payload) % 2 else b""
    return fourcc + struct.pack("<I", len(payload)) + payload + pad


def _riff_list(list_type: bytes, chunks: list[bytes]) -> bytes:
    return _riff_chunk(b"LIST", list_type + b"".join(chunks))


def render_synthetic_video_avi(
    seed: int,
    asset_id: str,
    asset_index: int,
    represented_scenario_time: str,
    *,
    width: int = 64,
    height: int = 48,
    frame_count: int = 2,
    fps: int = 2,
) -> tuple[bytes, dict[str, Any]]:
    """Render a deterministic valid uncompressed RIFF/AVI video fixture.

    Carries real 24-bit BI_RGB bottom-up BGR frames and an ``INFO/ICMT`` chunk
    clearly identifying the file as ``OPENLY_SYNTHETIC``.
    """
    if width % 4 != 0:
        raise ValueError("AVI synthetic frame width must be a multiple of 4")
    rng = _derive_rng(seed, f"studio_video:{asset_index}")
    bar_colour = (rng.randint(40, 140), rng.randint(90, 180), rng.randint(140, 230))
    alt_colour = (rng.randint(170, 235), rng.randint(100, 175), rng.randint(40, 110))

    stride = width * 3
    frame_size = stride * height
    frames_bytes: list[bytes] = []
    for fidx in range(frame_count):
        buf = bytearray(frame_size)
        for y in range(height):
            for x in range(width):
                shift = fidx * 8
                band = ((x + shift) // 16 + (y // 16)) % 2 == 0
                if y < 8:
                    r, g, b = bar_colour
                elif y >= height - 8:
                    r, g, b = alt_colour
                elif band:
                    r, g, b = (238, 242, 246)
                else:
                    r, g, b = (205, 215, 228)
                # DIB frames are stored bottom-up in BGR order.
                dib_y = height - 1 - y
                pos = dib_y * stride + x * 3
                buf[pos] = b
                buf[pos + 1] = g
                buf[pos + 2] = r
        frames_bytes.append(bytes(buf))

    usec_per_frame = max(1, 1_000_000 // max(fps, 1))
    avih = struct.pack(
        "<14I",
        usec_per_frame,
        frame_size * fps,
        0,
        0x10,  # AVIF_HASINDEX
        frame_count,
        0,
        1,
        frame_size,
        width,
        height,
        0,
        0,
        0,
        0,
    )
    strh = struct.pack(
        "<4s4sIHHIII4I2H4h",
        b"vids",
        b"DIB ",
        0,
        0,
        0,
        0,
        1,
        fps,
        0,
        frame_count,
        frame_size,
        0,
        0,
        0,
        0,
        0,
        width,
        height,
    )
    strf = struct.pack(
        "<IiiHHIIiiII",
        40,
        width,
        height,
        1,
        24,
        0,  # BI_RGB uncompressed
        frame_size,
        0,
        0,
        0,
        0,
    )
    strl = _riff_list(b"strl", [_riff_chunk(b"strh", strh), _riff_chunk(b"strf", strf)])
    hdrl = _riff_list(b"hdrl", [_riff_chunk(b"avih", avih), strl])

    comment = (
        f"{OPENLY_SYNTHETIC_TAG} fixture seed={seed} asset={asset_id} "
        f"time={represented_scenario_time} - not real device video"
    ).encode("ascii", errors="replace") + b"\x00"
    info = _riff_list(b"INFO", [_riff_chunk(b"ICMT", comment)])

    movi_chunks = [_riff_chunk(b"00db", fb) for fb in frames_bytes]
    movi = _riff_list(b"movi", movi_chunks)

    idx_entries = []
    offset = 4  # Offset from 'movi' list type tag
    for fb in frames_bytes:
        idx_entries.append(struct.pack("<4sIII", b"00db", 0x10, offset, len(fb)))
        offset += 8 + len(fb) + (len(fb) % 2)
    idx1 = _riff_chunk(b"idx1", b"".join(idx_entries))

    avi_body = b"AVI " + hdrl + info + movi + idx1
    avi_bytes = b"RIFF" + struct.pack("<I", len(avi_body)) + avi_body

    return avi_bytes, {
        "asset_id": asset_id,
        "format": "avi",
        "content_type": "video/x-msvideo",
        "width": width,
        "height": height,
        "frame_count": frame_count,
        "fps": fps,
        "sha256": _sha256_bytes(avi_bytes),
        "size_bytes": len(avi_bytes),
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        "attribution_category": "synthetic_content",
        "synthetic": True,
    }


def _generate_conversations(
    cfg: dict[str, Any],
    staged_media_filename: str,
    sample_url: str,
) -> dict[str, Any]:
    seed = cfg["seed"]
    theme = cfg["conversation_theme"]
    message_count = cfg["message_count"]
    timeline_hours = cfg["relative_timeline_hours"]
    base_dt = _parse_utc(cfg["base_utc"])
    rng = _derive_rng(seed, f"studio_conversations:{theme}:{message_count}:{timeline_hours}")

    by_id = {p["persona_id"]: p for p in cfg["participants"]}
    relationships = cfg["relationships"]
    total_span_s = max(60, timeline_hours * 3600)
    step_s = max(15, total_span_s // max(message_count, 1))

    threads_map: dict[str, dict[str, Any]] = {}
    for tidx, edge in enumerate(relationships, start=1):
        thread_id = f"thread_{tidx:02d}"
        threads_map[thread_id] = {
            "thread_id": thread_id,
            "edge_id": edge["edge_id"],
            "participant_ids": [edge["source_id"], edge["target_id"]],
            "topic": theme if tidx == 1 else f"{theme} ({edge['relation_type']})",
            "messages": [],
            "synthetic": True,
            "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        }

    min_delta: int | None = None
    max_delta: int | None = None
    current_delta = 60

    for msg_global in range(message_count):
        edge_idx = msg_global % len(relationships)
        edge = relationships[edge_idx]
        thread_id = f"thread_{edge_idx + 1:02d}"
        thread = threads_map[thread_id]
        src = by_id[edge["source_id"]]
        dst = by_id[edge["target_id"]]
        local_idx = len(thread["messages"])
        sender, recipient = (src, dst) if local_idx % 2 == 0 else (dst, src)
        code = f"REF-{abs(seed) % 997:03d}-{edge_idx + 1:02d}"

        if msg_global == 0:
            body = (
                f"[SYNTHETIC {code}] Hi {recipient['display_name'].split()[0]}, "
                f"please check the fictional {theme} summary at {sample_url} "
                f"and match it against placeholder file {staged_media_filename}."
            )
        elif msg_global == 1:
            body = (
                f"[SYNTHETIC {code}] Thanks {recipient['display_name'].split()[0]}, "
                f"received {staged_media_filename} for {theme} and opened the example reference. "
                "Logging this against the dry-run sheet."
            )
        else:
            tmpl = _FOLLOW_UP_PROMPTS if local_idx % 2 == 0 else _FOLLOW_UP_REPLIES
            body = f"[SYNTHETIC {code}] " + rng.choice(tmpl).format(code=code, theme=theme)

        if msg_global > 0:
            jitter = rng.randint(0, max(1, step_s // 4))
            current_delta = min(total_span_s, current_delta + step_s + jitter)
        min_delta = current_delta if min_delta is None else min(min_delta, current_delta)
        max_delta = current_delta if max_delta is None else max(max_delta, current_delta)

        thread["messages"].append(
            {
                "message_id": f"{thread_id}_m{local_idx + 1:02d}",
                "sender_id": sender["persona_id"],
                "recipient_id": recipient["persona_id"],
                "body": body,
                "delta_s": current_delta,
                "timestamp_utc": _format_utc(base_dt + timedelta(seconds=current_delta)),
                "attribution_category": "synthetic_content",
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )

    active_threads = [t for t in threads_map.values() if t["messages"]]
    assert min_delta is not None and max_delta is not None
    return {
        "schema_version": "puma-synthetic-conversations-v1",
        "seed": seed,
        "theme": theme,
        "base_utc": _format_utc(base_dt),
        "earliest_delta_s": min_delta,
        "latest_delta_s": max_delta,
        "earliest_event_utc": _format_utc(base_dt + timedelta(seconds=min_delta)),
        "latest_event_utc": _format_utc(base_dt + timedelta(seconds=max_delta)),
        "relative_timeline_hours": timeline_hours,
        "sample_url": sample_url,
        "threads": active_threads,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }


def _render_text_documents(
    cfg: dict[str, Any],
    conversations_bundle: dict[str, Any],
    staged_media_filename: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    seed = cfg["seed"]
    base_utc = cfg["base_utc"]
    theme = cfg["conversation_theme"]
    brief_url = cfg["case_brief_url"]
    sample_url = conversations_bundle["sample_url"]
    personas = cfg["participants"]
    edges = cfg["relationships"]
    primary_thread = conversations_bundle["threads"][0]
    alice, bob = personas[0], personas[1]
    total_messages = sum(len(t["messages"]) for t in conversations_bundle["threads"])

    notes: list[dict[str, Any]] = []
    for ext, ctype in (("txt", "text/plain; charset=utf-8"), ("md", "text/markdown; charset=utf-8")):
        note_id = f"note_01_{ext}"
        if ext == "txt":
            body_text = "\n".join(
                [
                    f"Summary: Fictional dry-run note for {theme} (seed {seed}).",
                    f"Primary Contact A: {alice['display_name']} ({alice['phone_number']}, {alice['email']})",
                    f"Primary Contact B: {bob['display_name']} ({bob['phone_number']}, {bob['email']})",
                    f"Linked Thread: {primary_thread['thread_id']} ({primary_thread['topic']})",
                    f"Reference URL: {sample_url}",
                    f"Staged Media File: {staged_media_filename}",
                    "Notice: Generated offline for synthetic testing only; not device evidence.",
                ]
            ) + "\n"
            header = "\n".join(
                [
                    f"classification: {OPENLY_SYNTHETIC_TAG}",
                    "synthetic: true",
                    "attribution_category: synthetic_content",
                    f"note_id: {note_id}",
                    f"seed: {seed}",
                    f"represented_scenario_time: {base_utc}",
                    f"content_sha256: {_sha256_bytes(body_text.encode('utf-8'))}",
                    "---",
                ]
            )
        else:
            body_text = "\n".join(
                [
                    f"# Synthetic Fixture Note \u2014 Seed {seed}",
                    "",
                    "> **SYNTHETIC TEST FIXTURE \u2014 NOT REAL DATA**",
                    "",
                    f"- **Theme**: {theme}",
                    f"- **Primary Contact A**: {alice['display_name']} (`{alice['phone_number']}`, `{alice['email']}`)",
                    f"- **Primary Contact B**: {bob['display_name']} (`{bob['phone_number']}`, `{bob['email']}`)",
                    f"- **Reference URL**: {sample_url}",
                    f"- **Staged Media File**: `{staged_media_filename}`",
                    "",
                    "Generated offline by `puma_canvas.synthetic_studio`. Provisioning is separate from forensic extraction.",
                ]
            ) + "\n"
            header = "\n".join(
                [
                    "---",
                    f"classification: {OPENLY_SYNTHETIC_TAG}",
                    "synthetic: true",
                    "attribution_category: synthetic_content",
                    f"note_id: {note_id}",
                    f"seed: {seed}",
                    f"represented_scenario_time: {base_utc}",
                    f"content_sha256: {_sha256_bytes(body_text.encode('utf-8'))}",
                    "---",
                ]
            )
        raw = (header + "\n" + body_text).encode("utf-8")
        filename = f"synth_s{abs(seed)}_note_01.{ext}"
        notes.append(
            {
                "bytes": raw,
                "metadata": {
                    "note_id": note_id,
                    "filename": filename,
                    "relative_path": f"notes/{filename}",
                    "content_type": ctype,
                    "sha256": _sha256_bytes(raw),
                    "size_bytes": len(raw),
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                    "attribution_category": "synthetic_content",
                    "synthetic": True,
                },
            }
        )

    documents: list[dict[str, Any]] = []
    # Always emit case_brief.txt and case_brief.md; add extra worksheets up to document_count.
    txt_body = "\n".join(
        [
            f"SYNTHETIC TEST FIXTURE - NOT REAL DATA (seed {seed})",
            f"Theme: {theme}",
            f"Scenario Reference Time: {base_utc}",
            f"Reference URL (loopback): {brief_url}",
            f"Staged Media File: {staged_media_filename}",
            "",
            "Participants:",
            *[
                f"  - {p['persona_id']} ({p['blueprint_slot']}): {p['display_name']} | "
                f"{p['handle']} | {p['phone_number']} | {p['email']} | {p['role_label']}"
                for p in personas
            ],
            "",
            "Relationships:",
            *[
                f"  - {e['edge_id']}: {e['source_id']} -> {e['target_id']} [{e['relation_type']}] offset={e['established_offset_s']}s"
                for e in edges
            ],
            "",
            f"Conversations: {len(conversations_bundle['threads'])} thread(s), {total_messages} message(s).",
            "Attribution note: synthetic_content, automated_behaviour, manual_activity, and provisioned_fixture stay distinct.",
        ]
    ) + "\n"
    txt_raw = (
        f"classification: {OPENLY_SYNTHETIC_TAG}\nsynthetic: true\nseed: {seed}\n"
        f"content_sha256: {_sha256_bytes(txt_body.encode('utf-8'))}\n---\n{txt_body}"
    ).encode("utf-8")
    brief_txt_name = f"synth_s{abs(seed)}_case_brief.txt"
    documents.append(
        {
            "bytes": txt_raw,
            "metadata": {
                "doc_id": "case_brief_txt",
                "filename": brief_txt_name,
                "relative_path": f"documents/{brief_txt_name}",
                "content_type": "text/plain; charset=utf-8",
                "sha256": _sha256_bytes(txt_raw),
                "size_bytes": len(txt_raw),
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                "attribution_category": "synthetic_content",
                "synthetic": True,
            },
        }
    )

    if cfg["document_count"] >= 2:
        md_lines = [
            f"# Synthetic Case Brief \u2014 Seed {seed}",
            "",
            "> **SYNTHETIC TEST FIXTURE \u2014 NOT REAL DATA**",
            "",
            f"- **Theme**: {theme}",
            f"- **Scenario Reference Time**: `{base_utc}`",
            f"- **AVD-Reachable Brief URL**: `{brief_url}`",
            f"- **Conversation Summary**: {len(conversations_bundle['threads'])} thread(s), {total_messages} message(s)",
            "",
            "## Participants",
            "",
            "| ID | Display Name | Handle | Drama Phone | Email | Role |",
            "| :--- | :--- | :--- | :--- | :--- | :--- |",
            *[
                f"| `{p['persona_id']}` | {p['display_name']} | `{p['handle']}` | `{p['phone_number']}` | `{p['email']}` | {p['role_label']} |"
                for p in personas
            ],
            "",
            "## Relationships",
            "",
            "| Edge | Source | Target | Type | Offset (s) |",
            "| :--- | :--- | :--- | :--- | ---: |",
            *[
                f"| `{e['edge_id']}` | `{e['source_id']}` | `{e['target_id']}` | `{e['relation_type']}` | {e['established_offset_s']} |"
                for e in edges
            ],
            "",
            "Provisioning is separate from forensic extraction and never conceals synthetic origin.",
        ]
        md_body = "\n".join(md_lines) + "\n"
        md_raw = (
            f"---\nclassification: {OPENLY_SYNTHETIC_TAG}\nsynthetic: true\nseed: {seed}\n"
            f"content_sha256: {_sha256_bytes(md_body.encode('utf-8'))}\n---\n{md_body}"
        ).encode("utf-8")
        brief_md_name = f"synth_s{abs(seed)}_case_brief.md"
        documents.append(
            {
                "bytes": md_raw,
                "metadata": {
                    "doc_id": "case_brief_md",
                    "filename": brief_md_name,
                    "relative_path": f"documents/{brief_md_name}",
                    "content_type": "text/markdown; charset=utf-8",
                    "sha256": _sha256_bytes(md_raw),
                    "size_bytes": len(md_raw),
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                    "attribution_category": "synthetic_content",
                    "synthetic": True,
                },
            }
        )

    for extra_idx in range(3, cfg["document_count"] + 1):
        ext = "md" if extra_idx % 2 == 0 else "txt"
        ctype = "text/markdown; charset=utf-8" if ext == "md" else "text/plain; charset=utf-8"
        extra_name = f"synth_s{abs(seed)}_worksheet_{extra_idx:02d}.{ext}"
        p = personas[(extra_idx - 1) % len(personas)]
        body = (
            f"classification: {OPENLY_SYNTHETIC_TAG}\nsynthetic: true\nseed: {seed}\n"
            f"worksheet_index: {extra_idx}\ntheme: {theme}\n---\n"
            f"Synthetic worksheet #{extra_idx} for {p['display_name']} ({p['phone_number']}).\n"
            f"Linked media placeholder: {staged_media_filename}\n"
            "Generated offline; not device evidence.\n"
        ).encode("utf-8")
        documents.append(
            {
                "bytes": body,
                "metadata": {
                    "doc_id": f"worksheet_{extra_idx:02d}",
                    "filename": extra_name,
                    "relative_path": f"documents/{extra_name}",
                    "content_type": ctype,
                    "sha256": _sha256_bytes(body),
                    "size_bytes": len(body),
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                    "attribution_category": "synthetic_content",
                    "synthetic": True,
                },
            }
        )

    return notes, documents


def _safe_json_for_script(payload: Any) -> str:
    return (
        json.dumps(payload, indent=None, sort_keys=True, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _png_data_uri(png_bytes: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def _render_android_case_brief_html(
    *,
    cfg: dict[str, Any],
    conversations_bundle: dict[str, Any],
    primary_image_bytes: bytes,
    primary_image_meta: dict[str, Any],
    content_digest_sha256: str,
) -> bytes:
    esc = html.escape
    seed = cfg["seed"]
    personas = cfg["participants"]
    edges = cfg["relationships"]
    threads = conversations_bundle["threads"]
    total_messages = sum(len(t["messages"]) for t in threads)
    img_uri = _png_data_uri(primary_image_bytes)

    persona_rows = "".join(
        "<tr>"
        f"<td><code>{esc(p['persona_id'])}</code></td>"
        f"<td><strong>{esc(p['display_name'])}</strong><br><span class=\"muted\">{esc(p['handle'])}</span></td>"
        f"<td>{esc(p['role_label'])}</td>"
        f"<td><code>{esc(p['phone_number'])}</code></td>"
        f"<td><code>{esc(p['email'])}</code></td>"
        f"<td>{esc(p['organisation'])}<br><span class=\"muted\">{esc(p['address']['postcode'])}</span></td>"
        "</tr>"
        for p in personas
    )
    edge_rows = "".join(
        "<tr>"
        f"<td><code>{esc(e['edge_id'])}</code></td>"
        f"<td><code>{esc(e['source_id'])}</code> &rarr; <code>{esc(e['target_id'])}</code></td>"
        f"<td><span class=\"pill\" style=\"background:{_RELATION_COLOURS.get(e['relation_type'], '#475569')}\">{esc(e['relation_type'])}</span></td>"
        f"<td>{esc(e['established_utc'])}</td>"
        f"<td>{esc(e['notes'])}</td>"
        "</tr>"
        for e in edges
    )
    doc = f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Synthetic Case Brief &mdash; Seed {seed}</title>
<style>
  :root {{ color-scheme: light; --bg:#f4f6f9; --card:#fff; --ink:#16202e; --muted:#526173; --line:#d6dde6; --banner:#8a2c0d; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; background:var(--bg); color:var(--ink); line-height:1.45; }}
  .banner {{ background:var(--banner); color:#fff; padding:12px 16px; font-weight:700; text-align:center; letter-spacing:.04em; }}
  main {{ max-width:960px; margin:0 auto; padding:16px; }}
  .card {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:16px; margin-bottom:16px; }}
  .hero {{ display:flex; flex-wrap:wrap; gap:16px; align-items:center; justify-content:space-between; }}
  table {{ width:100%; border-collapse:collapse; font-size:.88rem; }}
  th,td {{ text-align:left; padding:8px; border-bottom:1px solid var(--line); vertical-align:top; }}
  th {{ background:#eef2f7; }}
  code {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:.82rem; word-break:break-all; }}
  .muted {{ color:var(--muted); font-size:.8rem; }}
  .pill {{ display:inline-block; color:#fff; border-radius:999px; padding:2px 8px; font-size:.75rem; font-weight:600; }}
</style>
</head>
<body>
  <div class="banner" role="alert">{esc(BANNER_TEXT)}</div>
  <main>
    <section class="card hero">
      <div>
        <h1>Synthetic Case Brief &mdash; Seed {seed}</h1>
        <p class="muted">Theme: <strong>{esc(cfg['conversation_theme'])}</strong> &middot; {len(personas)} participants &middot; {len(edges)} edges &middot; {len(threads)} threads ({total_messages} messages)</p>
        <p class="muted">AVD Loopback URL: <code>{esc(cfg['case_brief_url'])}</code><br>Core Content Digest (SHA-256): <code>{esc(content_digest_sha256)}</code></p>
      </div>
      <img src="{img_uri}" alt="Synthetic placeholder thumbnail for seed {seed}" width="160" height="120">
    </section>
    <section class="card">
      <h2>Participants</h2>
      <table><thead><tr><th>ID</th><th>Name &amp; Handle</th><th>Role</th><th>Drama Phone</th><th>Example Email</th><th>Organisation</th></tr></thead><tbody>{persona_rows}</tbody></table>
    </section>
    <section class="card">
      <h2>Relationships</h2>
      <table><thead><tr><th>Edge</th><th>Link</th><th>Type</th><th>Established</th><th>Notes</th></tr></thead><tbody>{edge_rows}</tbody></table>
    </section>
    <section class="card">
      <h2>Attribution Notice</h2>
      <p class="muted">Classification: <code>{OPENLY_SYNTHETIC_TAG}</code> &middot; Primary PNG SHA-256: <code>{esc(primary_image_meta['sha256'])}</code>.<br>
      Generated offline (<code>provenance_stage: generated</code>). Provisioning onto a disposable emulator is separate from behavioural scenario execution and manual activity, and is not forensic extraction.</p>
    </section>
  </main>
</body>
</html>
"""
    return doc.encode("utf-8")


def _render_local_preview_html(
    *,
    cfg: dict[str, Any],
    conversations_bundle: dict[str, Any],
    images: list[dict[str, Any]],
    notes: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    videos: list[dict[str, Any]],
    canvas_scenario: dict[str, Any],
    content_digest_sha256: str,
) -> bytes:
    esc = html.escape
    seed = cfg["seed"]
    personas = cfg["participants"]
    edges = cfg["relationships"]
    threads = conversations_bundle["threads"]

    cx, cy, radius = 320.0, 170.0, 118.0
    id_to_pos = {
        p["persona_id"]: (
            round(cx + radius * math.cos(-math.pi / 2.0 + 2.0 * math.pi * idx / max(len(personas), 1)), 1),
            round(cy + radius * math.sin(-math.pi / 2.0 + 2.0 * math.pi * idx / max(len(personas), 1)), 1),
        )
        for idx, p in enumerate(personas)
    }
    svg_edges = []
    for e in edges:
        x1, y1 = id_to_pos[e["source_id"]]
        x2, y2 = id_to_pos[e["target_id"]]
        mx, my = round((x1 + x2) / 2.0, 1), round((y1 + y2) / 2.0, 1)
        col = _RELATION_COLOURS.get(e["relation_type"], "#475569")
        svg_edges.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="2.5" stroke-opacity=".85" />'
            f'<rect x="{mx - 36}" y="{my - 10}" width="72" height="19" rx="9" fill="#fff" stroke="{col}" />'
            f'<text x="{mx}" y="{my + 3}" text-anchor="middle" font-size="10" fill="{col}" font-weight="600">{esc(e["relation_type"])}</text>'
        )
    svg_nodes = []
    for p in personas:
        px, py = id_to_pos[p["persona_id"]]
        svg_nodes.append(
            f'<circle cx="{px}" cy="{py}" r="22" fill="#1e3a8a" stroke="#fff" stroke-width="2" />'
            f'<text x="{px}" y="{py + 4}" text-anchor="middle" font-size="10" fill="#fff" font-weight="700">{esc(p["persona_id"])}</text>'
            f'<text x="{px}" y="{py + 36}" text-anchor="middle" font-size="10" fill="#16202e" font-weight="600">{esc(p["display_name"])}</text>'
        )

    payload = {
        "seed": seed,
        "theme": cfg["conversation_theme"],
        "case_brief_url": cfg["case_brief_url"],
        "content_digest_sha256": content_digest_sha256,
        "participants": personas,
        "relationships": edges,
        "threads": threads,
        "images": [
            {
                "filename": img["metadata"]["filename"],
                "sha256": img["metadata"]["sha256"],
                "data_uri": _png_data_uri(img["bytes"]),
            }
            for img in images
        ],
        "videos": [v["metadata"] for v in videos],
        "documents": [
            {
                "relative_path": item["metadata"]["relative_path"],
                "sha256": item["metadata"]["sha256"],
                "content": item["bytes"].decode("utf-8"),
            }
            for item in (*notes, *documents)
        ],
        "scenario_nodes": canvas_scenario["nodes"],
        "attribution_layers": ATTRIBUTION_LAYERS,
    }
    embedded = _safe_json_for_script(payload)

    doc = f"""<!DOCTYPE html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PUMA Synthetic Studio Preview &mdash; Seed {seed}</title>
<style>
  body {{ margin:0; font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; background:#f1f5f9; color:#0f172a; line-height:1.45; }}
  .banner {{ background:#9a3412; color:#fff; padding:10px 16px; text-align:center; font-weight:700; letter-spacing:.04em; }}
  header {{ background:#0f172a; color:#f8fafc; padding:16px 20px; }}
  main {{ max-width:1120px; margin:0 auto; padding:16px 20px 32px; }}
  .card {{ background:#fff; border:1px solid #cbd5e1; border-radius:8px; padding:14px; margin-bottom:14px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit, minmax(240px,1fr)); gap:12px; }}
  pre {{ background:#f8fafc; border:1px solid #cbd5e1; border-radius:6px; padding:10px; overflow:auto; white-space:pre-wrap; font-size:.82rem; }}
  code {{ font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; font-size:.82rem; }}
  .muted {{ color:#475569; font-size:.82rem; }}
</style>
</head>
<body>
  <div class="banner" role="alert">{esc(BANNER_TEXT)}</div>
  <header>
    <h1>PUMA Synthetic Studio Preview &mdash; Seed {seed}</h1>
    <div class="muted" style="color:#cbd5e1">Theme: {esc(cfg['conversation_theme'])} &middot; Pinned PUMA {PINNED_PUMA_VERSION} &middot; Stage: generated &middot; Offline self-contained HTML</div>
  </header>
  <main>
    <section class="card">
      <h2>Summary &amp; Dual Attribution</h2>
      <p class="muted">Content Digest: <code>{esc(content_digest_sha256)}</code><br>Android Case Brief: <a href="{esc(case_brief_html_relative_path(seed))}">{esc(case_brief_html_relative_path(seed))}</a> (<code>{esc(cfg['case_brief_url'])}</code>)</p>
      <div class="grid" id="layers"></div>
    </section>
    <section class="card">
      <h2>Relationship Graph ({len(edges)} edges)</h2>
      <svg viewBox="0 0 640 340" width="640" height="340" style="max-width:100%;height:auto;background:#f8fafc;border-radius:6px">{''.join(svg_edges)}{''.join(svg_nodes)}</svg>
    </section>
    <section class="card"><h2>Participants ({len(personas)})</h2><div class="grid" id="personas"></div></section>
    <section class="card"><h2>Conversations ({len(threads)} threads)</h2><div id="threads"></div></section>
    <section class="card"><h2>Media &amp; Videos</h2><div class="grid" id="media"></div></section>
    <section class="card"><h2>Documents &amp; Notes</h2><div id="docs"></div></section>
    <section class="card"><h2>Canvas Scenario Actions (PUMA {PINNED_PUMA_VERSION})</h2><div class="grid" id="actions"></div></section>
  </main>
  <script id="studio-data" type="application/json">{embedded}</script>
  <script>
  (function () {{
    var data = JSON.parse(document.getElementById("studio-data").textContent);
    function el(tag, attrs, text) {{
      var n = document.createElement(tag);
      if (attrs) Object.keys(attrs).forEach(function (k) {{ n.setAttribute(k, attrs[k]); }});
      if (text !== undefined && text !== null) n.textContent = String(text);
      return n;
    }}
    var layers = document.getElementById("layers");
    Object.keys(data.attribution_layers).forEach(function (k) {{
      var l = data.attribution_layers[k];
      var c = el("div", {{class: "card"}});
      c.appendChild(el("strong", null, l.label + " (" + k + ")"));
      c.appendChild(el("div", {{class: "muted"}}, l.description));
      layers.appendChild(c);
    }});
    var pGrid = document.getElementById("personas");
    data.participants.forEach(function (p) {{
      var c = el("div", {{class: "card"}});
      c.appendChild(el("strong", null, p.display_name + " (" + p.persona_id + ")"));
      c.appendChild(el("div", {{class: "muted"}}, p.handle + " · " + p.role_label));
      c.appendChild(el("div", {{class: "muted"}}, p.phone_number + " · " + p.email));
      pGrid.appendChild(c);
    }});
    var tDiv = document.getElementById("threads");
    data.threads.forEach(function (t) {{
      var c = el("div", {{class: "card"}});
      c.appendChild(el("strong", null, t.thread_id + " — " + t.topic));
      t.messages.forEach(function (m) {{
        c.appendChild(el("div", {{class: "muted"}}, m.timestamp_utc + " · " + m.sender_id + " → " + m.recipient_id + ": " + m.body));
      }});
      tDiv.appendChild(c);
    }});
    var mGrid = document.getElementById("media");
    data.images.forEach(function (img) {{
      var c = el("div", {{class: "card"}});
      c.appendChild(el("img", {{src: img.data_uri, alt: img.filename, width: "160", height: "120"}}));
      c.appendChild(el("div", {{class: "muted"}}, img.filename + " · " + img.sha256.slice(0, 16) + "..."));
      mGrid.appendChild(c);
    }});
    data.videos.forEach(function (v) {{
      var c = el("div", {{class: "card"}});
      c.appendChild(el("strong", null, v.filename + " (AVI fixture)"));
      c.appendChild(el("div", {{class: "muted"}}, v.width + "x" + v.height + " · " + v.frame_count + " frames · " + v.sha256.slice(0, 16) + "..."));
      mGrid.appendChild(c);
    }});
    var dDiv = document.getElementById("docs");
    data.documents.forEach(function (d) {{
      var c = el("div", {{class: "card"}});
      c.appendChild(el("strong", null, d.relative_path));
      c.appendChild(el("pre", null, d.content));
      dDiv.appendChild(c);
    }});
    var aGrid = document.getElementById("actions");
    data.scenario_nodes.forEach(function (n) {{
      var c = el("div", {{class: "card"}});
      c.appendChild(el("strong", null, n.id + ": " + n.label));
      c.appendChild(el("div", {{class: "muted"}}, n.app_id + "." + n.action_id));
      c.appendChild(el("pre", null, JSON.stringify(n.inputs, null, 2)));
      aGrid.appendChild(c);
    }});
  }})();
  </script>
</body>
</html>
"""
    return doc.encode("utf-8")


def _build_canvas_scenario(
    cfg: dict[str, Any],
    *,
    manifest_bytes_sha256: str,
) -> dict[str, Any]:
    seed = cfg["seed"]
    primary_role = cfg["target_devices"][0]["role_id"]
    apps = cfg["applications"]
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    def _add_node(
        node_id: str,
        app_id: str,
        action_id: str,
        label: str,
        inputs: dict[str, Any],
        *,
        expected: str,
        check: str = "manual",
        target: str = "",
        tag: str,
        timeout_s: int = 90,
        delay_ms: int = 1000,
    ) -> None:
        if (app_id, action_id) not in SUPPORTED_NATIVE_ACTIONS:
            raise ValueError(f"Unsupported pinned PUMA {PINNED_PUMA_VERSION} action: {app_id}.{action_id}")
        spec = SUPPORTED_NATIVE_ACTIONS[(app_id, action_id)]
        missing = set(spec["required"]) - set(inputs)
        extra = set(inputs) - set(spec["allowed"])
        if missing or extra:
            raise ValueError(f"Action {app_id}.{action_id} param mismatch: missing={sorted(missing)}, extra={sorted(extra)}")
        x_pos = 160 + len(nodes) * 360
        if nodes:
            prev_id = nodes[-1]["id"]
            edges.append(
                {
                    "id": f"e{len(edges) + 1:02d}",
                    "from": prev_id,
                    "to": node_id,
                    "condition": "on_success",
                }
            )
        nodes.append(
            {
                "id": node_id,
                "kind": "action",
                "role_id": primary_role,
                "app_id": app_id,
                "action_id": action_id,
                "label": label,
                "x": x_pos,
                "y": 140,
                "inputs": inputs,
                "timing": {"delay_before_ms": 0 if not nodes else delay_ms, "timeout_s": timeout_s},
                "assertions": {"check": check, "target": target, "expected": expected},
                "ground_truth": {
                    "capture_screenshot": True,
                    "record_gtl": True,
                    "tag": tag,
                },
                "attribution_category": "automated_behaviour",
            }
        )

    if "settings" in apps:
        pct = cfg["brightness_pct"]
        _add_node(
            "n01_set_brightness",
            "settings",
            "set_brightness",
            f"Set screen brightness ({pct}%)",
            {"percentage": pct},
            expected=f"Android Settings sets display brightness to {pct}% (PUMA {PINNED_PUMA_VERSION} percentage 0..100).",
            tag=f"synth-s{abs(seed)}-brightness-set",
        )
        _add_node(
            "n02_get_brightness",
            "settings",
            "get_brightness",
            "Read screen brightness",
            {},
            expected=f"Android Settings reports brightness percentage matching {pct}%.",
            check="equals",
            target=str(pct),
            tag=f"synth-s{abs(seed)}-brightness-get",
        )

    if "google_chrome" in apps:
        _add_node(
            f"n{len(nodes) + 1:02d}_visit_case_brief",
            "google_chrome",
            "visit_url",
            "Visit synthetic HTML case brief",
            {"url_string": cfg["case_brief_url"], "tab_index": cfg["chrome_tab_index"]},
            expected="Google Chrome loads the local loopback synthetic case brief page showing the synthetic banner.",
            target=cfg["case_brief_url"],
            tag=f"synth-s{abs(seed)}-chrome-brief",
            timeout_s=120,
        )

    if "open_camera" in apps:
        _add_node(
            f"n{len(nodes) + 1:02d}_take_picture",
            "open_camera",
            "take_picture",
            "Capture synthetic bench photo (Open Camera)",
            {"front_camera": False, "zoom_amount": 0.0},
            expected="Open Camera captures a controlled test photograph on the disposable environment.",
            tag=f"synth-s{abs(seed)}-camera-photo",
            timeout_s=120,
        )

    if not nodes:
        raise ValueError("Selected applications produced zero scenario actions")

    synthetic_provenance = {
        "is_synthetic": True,
        "generator": "puma-canvas-synthetic-studio",
        "version": STUDIO_VERSION,
        "seed": seed,
        "manifest_sha256": manifest_bytes_sha256,
        "provenance_stage": "generated",
        "content_origin": "offline_deterministic_generator",
        "device_claims": {
            "provisioned_on_device": False,
            "executed_on_device": False,
            "verified_on_device": False,
        },
        "attribution_layers": copy.deepcopy(ATTRIBUTION_LAYERS),
    }

    return {
        "schema_version": SCENARIO_SCHEMA,
        "id": f"synth-s{abs(seed)}-studio-scenario",
        "name": f"Synthetic Studio Seed {seed} \u2014 {cfg['conversation_theme']}"[:120],
        "description": (
            f"Offline-generated Canvas scenario targeting pinned NFI PUMA {PINNED_PUMA_VERSION}. "
            "Synthetic content generation, automated scenario actions, manual activity, and "
            "disposable provisioning remain distinctly attributed."
        ),
        "seed": seed,
        "target_puma_version": PINNED_PUMA_VERSION,
        "target_puma_commit": PINNED_PUMA_COMMIT,
        "defaults": {"writes_authorized": False},
        "roles": [
            {
                "role_id": td["role_id"],
                "label": td["label"],
                "platform": td["platform"],
                "persona_slot": td["persona_slot"],
            }
            for td in cfg["target_devices"]
        ],
        "role_bindings": copy.deepcopy(cfg["role_bindings"]),
        "nodes": nodes,
        "edges": edges,
        "attribution_layers": copy.deepcopy(ATTRIBUTION_LAYERS),
        "layer_boundary": {
            "generator_layer": "synthetic_content",
            "scenario_layer": "automated_behaviour",
            "manual_layer": "manual_activity",
            "provisioning_layer": "provisioned_fixture",
            "adb_push_performed": False,
            "provisioning_is_forensic_extraction": False,
        },
        "synthetic_provenance": synthetic_provenance,
    }


def _write_rel(root: Path, rel_path: str, raw: bytes) -> None:
    target = (root / Path(rel_path)).resolve()
    root_resolved = root.resolve()
    if root_resolved not in target.parents:
        raise ValueError(f"Output path escapes bundle root: {rel_path!r}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)


def generate_studio_bundle(
    config: dict[str, Any] | None,
    output_dir: str | Path,
    *,
    strict_safety: bool = True,
    generation_time: str | None = None,
) -> dict[str, Any]:
    """Generate a deterministic self-contained Synthetic Studio bundle on disk.

    Emits personas, relationships, conversations, PNG media (``OPENLY_SYNTHETIC``
    ``tEXt`` chunks + SHA-256), optional AVI synthetic fixture video, TXT/MD notes
    and documents, Android-reachable ``web/synth_s<seed>_case_brief.html``,
    offline ``preview.html``, ``canvas_scenario.json``,
    ``synthetic_ground_truth_manifest.json``, and ``synthetic_import_bundle.json``
    (compatible with ``scenario_engine.import_synthetic_bundle()``).
    """
    cfg = validate_studio_config(config, strict_safety=strict_safety)
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    seed = cfg["seed"]
    base_utc = cfg["base_utc"]
    gen_time = _format_utc(_parse_utc(generation_time)) if generation_time else base_utc
    staged_png = _primary_media_filename(seed)
    sample_url = _build_sample_url(seed)

    conversations_bundle = _generate_conversations(cfg, staged_png, sample_url)

    images: list[dict[str, Any]] = []
    for idx in range(1, cfg["media_count"] + 1):
        filename = staged_png if idx == 1 else f"synth_s{abs(seed)}_img_{idx:02d}.png"
        png_bytes, meta = render_placeholder_png(seed, f"img_{idx:02d}", idx, base_utc)
        meta["filename"] = filename
        meta["relative_path"] = f"media/{filename}"
        images.append({"bytes": png_bytes, "metadata": meta})

    videos: list[dict[str, Any]] = []
    for vidx in range(1, cfg["video_count"] + 1):
        filename = f"synth_s{abs(seed)}_vid_{vidx:02d}.avi"
        avi_bytes, vmeta = render_synthetic_video_avi(seed, f"vid_{vidx:02d}", vidx, base_utc)
        vmeta["filename"] = filename
        vmeta["relative_path"] = f"videos/{filename}"
        videos.append({"bytes": avi_bytes, "metadata": vmeta})

    notes, documents = _render_text_documents(cfg, conversations_bundle, staged_png)

    personas_payload = {
        "schema_version": "puma-synthetic-personas-v1",
        "seed": seed,
        "personas": cfg["participants"],
        "relationships": cfg["relationships"],
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        "attribution_category": "synthetic_content",
    }
    relationships_payload = {
        "schema_version": "puma-synthetic-relationships-v1",
        "seed": seed,
        "base_utc": base_utc,
        "allowed_relation_types": list(ALLOWED_RELATION_TYPES),
        "node_ids": [p["persona_id"] for p in cfg["participants"]],
        "nodes": [
            {
                "persona_id": p["persona_id"],
                "blueprint_slot": p["blueprint_slot"],
                "display_name": p["display_name"],
                "handle": p["handle"],
                "role_label": p["role_label"],
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
            for p in cfg["participants"]
        ],
        "edges": cfg["relationships"],
        "edge_count": len(cfg["relationships"]),
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }
    studio_config_payload = {k: v for k, v in cfg.items() if k != "validation_warnings"}

    core_files: list[tuple[str, str, bytes]] = [
        ("studio_config.json", "studio_config", _canonical_json_bytes(studio_config_payload)),
        ("personas.json", "personas", _canonical_json_bytes(personas_payload)),
        (RELATIONSHIPS_FILENAME, "relationships", _canonical_json_bytes(relationships_payload)),
        ("conversations.json", "conversations", _canonical_json_bytes(conversations_bundle)),
    ]
    for item in images:
        core_files.append((item["metadata"]["relative_path"], "media_png", item["bytes"]))
    for item in videos:
        core_files.append((item["metadata"]["relative_path"], "media_video_avi", item["bytes"]))
    for item in notes:
        core_files.append((item["metadata"]["relative_path"], "note", item["bytes"]))
    for item in documents:
        core_files.append((item["metadata"]["relative_path"], "document", item["bytes"]))

    pre_digest_entries = [
        {"relative_path": rel, "sha256": _sha256_bytes(raw)}
        for rel, _, raw in sorted(core_files, key=lambda rec: rec[0])
    ]
    pre_digest = _sha256_bytes(
        json.dumps(pre_digest_entries, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    )

    brief_rel = case_brief_html_relative_path(seed)
    brief_bytes = _render_android_case_brief_html(
        cfg=cfg,
        conversations_bundle=conversations_bundle,
        primary_image_bytes=images[0]["bytes"],
        primary_image_meta=images[0]["metadata"],
        content_digest_sha256=pre_digest,
    )
    core_files.append((brief_rel, "web_evidence_page", brief_bytes))

    prelim_scenario = _build_canvas_scenario(cfg, manifest_bytes_sha256="0" * 64)
    preview_bytes = _render_local_preview_html(
        cfg=cfg,
        conversations_bundle=conversations_bundle,
        images=images,
        notes=notes,
        documents=documents,
        videos=videos,
        canvas_scenario=prelim_scenario,
        content_digest_sha256=pre_digest,
    )
    core_files.append((PREVIEW_FILENAME, "local_preview", preview_bytes))

    file_records: list[dict[str, Any]] = []
    for rel, role, raw in sorted(core_files, key=lambda rec: rec[0]):
        _write_rel(out_root, rel, raw)
        file_records.append(
            {
                "relative_path": rel,
                "role": role,
                "size_bytes": len(raw),
                "sha256": _sha256_bytes(raw),
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                "attribution_category": "synthetic_content",
            }
        )

    content_digest = _sha256_bytes(
        json.dumps(
            [{"relative_path": r["relative_path"], "sha256": r["sha256"]} for r in file_records],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    )
    total_messages = sum(len(t["messages"]) for t in conversations_bundle["threads"])
    manifest: dict[str, Any] = {
        "manifest_schema": MANIFEST_SCHEMA,
        "generator": "puma-canvas-synthetic-studio",
        "generator_name": "puma_canvas.synthetic_studio",
        "generator_version": STUDIO_VERSION,
        "name": f"Synthetic Studio Seed {seed} \u2014 {cfg['conversation_theme']}"[:120],
        "seed": seed,
        "is_synthetic": True,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        "provenance_stage": "generated",
        "generation_time": gen_time,
        "content_digest_sha256": content_digest,
        "case_brief_url": cfg["case_brief_url"],
        "attribution_layers": copy.deepcopy(ATTRIBUTION_LAYERS),
        "device_claims": {
            "provisioned": False,
            "read_back_confirmed": False,
            "extracted_or_parsed": False,
        },
        "represented_scenario_time": {
            "base_utc": conversations_bundle["base_utc"],
            "earliest_event_utc": conversations_bundle["earliest_event_utc"],
            "latest_event_utc": conversations_bundle["latest_event_utc"],
            "duration_seconds": conversations_bundle["latest_delta_s"] - conversations_bundle["earliest_delta_s"],
            "is_simulated": True,
        },
        "summary_counts": {
            "participants": len(cfg["participants"]),
            "relationships": len(cfg["relationships"]),
            "threads": len(conversations_bundle["threads"]),
            "messages": total_messages,
            "images": len(images),
            "videos": len(videos),
            "notes": len(notes),
            "documents": len(documents),
            "web_pages": 1,
            "preview_pages": 1,
        },
        "envelope_outputs": [SCENARIO_FILENAME, IMPORT_BUNDLE_FILENAME],
        "files": file_records,
    }
    manifest_bytes = _canonical_json_bytes(manifest)
    manifest_file_sha = _sha256_bytes(manifest_bytes)
    _write_rel(out_root, MANIFEST_FILENAME, manifest_bytes)

    canvas_scenario = _build_canvas_scenario(cfg, manifest_bytes_sha256=manifest_file_sha)
    _write_rel(out_root, SCENARIO_FILENAME, _canonical_json_bytes(canvas_scenario))

    # Top-level manifest_sha256 uses scenario_engine.import_synthetic_bundle()'s compact canonical digest.
    manifest_canonical_sha = _canonical_compact_sha256(manifest)
    import_bundle = {
        "schema_version": IMPORT_BUNDLE_SCHEMA,
        "manifest": manifest,
        "manifest_sha256": manifest_canonical_sha,
        "scenario": canvas_scenario,
        "blueprint_parameter_overrides": {
            "seed": seed,
            "conversation_theme": cfg["conversation_theme"],
            "primary_contact_name": cfg["participants"][0]["display_name"],
            "primary_contact_phone": cfg["participants"][0]["phone_number"],
            "secondary_contact_name": cfg["participants"][1]["display_name"],
            "secondary_contact_phone": cfg["participants"][1]["phone_number"],
            "case_brief_url": cfg["case_brief_url"],
            "brightness_pct": cfg["brightness_pct"],
        },
        "synthetic_provenance": copy.deepcopy(canvas_scenario["synthetic_provenance"]),
        "attribution_layers": copy.deepcopy(ATTRIBUTION_LAYERS),
    }
    import_bundle["synthetic_provenance"]["manifest_canonical_sha256"] = manifest_canonical_sha
    _write_rel(out_root, IMPORT_BUNDLE_FILENAME, _canonical_json_bytes(import_bundle))

    return {
        "output_dir": str(out_root),
        "config": studio_config_payload,
        "warnings": cfg["validation_warnings"],
        "manifest": manifest,
        "manifest_sha256": manifest_file_sha,
        "manifest_canonical_sha256": manifest_canonical_sha,
        "content_digest_sha256": content_digest,
        "canvas_scenario": canvas_scenario,
        "synthetic_import_bundle": import_bundle,
        "case_brief_rel_path": brief_rel,
        "case_brief_url": cfg["case_brief_url"],
        "preview_rel_path": PREVIEW_FILENAME,
        "attribution_layers": copy.deepcopy(ATTRIBUTION_LAYERS),
        "preview": {
            "participants": cfg["participants"],
            "relationships": cfg["relationships"],
            "conversations": conversations_bundle,
            "images": [
                {
                    **img["metadata"],
                    "data_uri": _png_data_uri(img["bytes"]),
                }
                for img in images
            ],
            "videos": [v["metadata"] for v in videos],
            "notes": [n["metadata"] for n in notes],
            "documents": [d["metadata"] for d in documents],
        },
    }


def _default_output_root() -> Path:
    try:
        import workbench as wb
        return Path(wb.DATA).resolve() / "synthetic_studio"
    except Exception:
        return Path.cwd() / ".puma_synthetic_studio"


def _resolve_bundle_dir(output_root: Path, bundle_id: str) -> Path:
    cleaned = str(bundle_id or "").strip()
    if not SAFE_BUNDLE_ID_RE.fullmatch(cleaned):
        raise ValueError(f"Invalid synthetic studio bundle_id: {cleaned!r}")
    root_res = output_root.resolve()
    candidate = (root_res / cleaned).resolve()
    if root_res not in candidate.parents:
        raise ValueError("Bundle path escapes synthetic studio root")
    return candidate


def _bundle_id_for_config(cfg: dict[str, Any]) -> str:
    seed = cfg["seed"]
    digest = _canonical_compact_sha256({k: v for k, v in cfg.items() if k != "validation_warnings"})[:12]
    return f"studio_s{abs(seed)}_{digest}"


def handle_synthetic_studio_route(
    method: str,
    route: str,
    body: dict[str, Any] | None = None,
    *,
    query: dict[str, Any] | None = None,
    output_root: str | Path | None = None,
    import_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    adb_runner: Callable[[list[str]], tuple[int, str, str]] | None = None,
) -> tuple[int, dict[str, Any] | bytes, str]:
    """HTTP route dispatcher for ``/api/synthetic-studio/*`` endpoints.

    Returns ``(status_code, payload_or_html_bytes, content_type)`` so ``server.py``
    can mount all Synthetic Studio and disposable provisioning routes in 2 lines.
    """
    _ = query
    upper_method = str(method or "").upper()
    clean_route = str(route or "").split("?", 1)[0]
    root = Path(output_root).resolve() if output_root is not None else _default_output_root()
    payload = body if isinstance(body, dict) else {}

    try:
        if upper_method == "GET" and clean_route == "/api/synthetic-studio/defaults":
            return (
                200,
                {
                    "config": default_studio_config(),
                    "allowed_relation_types": list(ALLOWED_RELATION_TYPES),
                    "allowed_applications": list(ALLOWED_APPLICATIONS),
                    "conversation_themes": list(CONVERSATION_THEMES),
                    "pinned_puma_version": PINNED_PUMA_VERSION,
                    "pinned_puma_commit": PINNED_PUMA_COMMIT,
                    "attribution_layers": copy.deepcopy(ATTRIBUTION_LAYERS),
                },
                "application/json",
            )

        if upper_method == "GET" and clean_route == "/api/synthetic-studio/bundles":
            bundles: list[dict[str, Any]] = []
            if root.is_dir():
                for child in sorted(root.iterdir()):
                    if not child.is_dir() or not SAFE_BUNDLE_ID_RE.fullmatch(child.name):
                        continue
                    mf = child / MANIFEST_FILENAME
                    if not mf.is_file():
                        continue
                    manifest = json.loads(mf.read_text(encoding="utf-8"))
                    bundles.append(
                        {
                            "bundle_id": child.name,
                            "seed": manifest.get("seed"),
                            "name": manifest.get("name"),
                            "summary_counts": manifest.get("summary_counts", {}),
                            "content_digest_sha256": manifest.get("content_digest_sha256", ""),
                            "case_brief_url": manifest.get("case_brief_url", ""),
                            "preview_url": f"/api/synthetic-studio/preview/{child.name}/preview.html",
                            "case_brief_local_url": f"/api/synthetic-studio/preview/{child.name}/case_brief.html",
                        }
                    )
            return 200, {"bundles": bundles}, "application/json"

        m_prev = re.fullmatch(r"/api/synthetic-studio/preview/([^/]+)/(preview\.html|case_brief\.html)", clean_route)
        if upper_method == "GET" and m_prev:
            bundle_id, kind = m_prev.group(1), m_prev.group(2)
            bdir = _resolve_bundle_dir(root, bundle_id)
            if not bdir.is_dir():
                return 404, {"error": f"Synthetic studio bundle {bundle_id!r} not found."}, "application/json"
            if kind == "preview.html":
                target = bdir / PREVIEW_FILENAME
            else:
                mf = json.loads((bdir / MANIFEST_FILENAME).read_text(encoding="utf-8"))
                target = bdir / case_brief_html_relative_path(int(mf["seed"]))
            if not target.is_file():
                return 404, {"error": f"Preview file {kind!r} missing."}, "application/json"
            return 200, target.read_bytes(), "text/html; charset=utf-8"

        if upper_method == "POST" and clean_route == "/api/synthetic-studio/validate":
            strict = payload.get("strict_safety", True)
            if not isinstance(strict, bool):
                raise ValueError("strict_safety must be a boolean")
            cfg_in = payload.get("config") if "config" in payload else payload
            cfg = validate_studio_config(cfg_in, strict_safety=strict)
            return (
                200,
                {"valid": True, "config": cfg, "warnings": cfg.get("validation_warnings", [])},
                "application/json",
            )

        if upper_method == "POST" and clean_route == "/api/synthetic-studio/generate":
            strict = payload.get("strict_safety", True)
            if not isinstance(strict, bool):
                raise ValueError("strict_safety must be a boolean")
            cfg_in = payload.get("config") if "config" in payload else payload
            cfg = validate_studio_config(cfg_in, strict_safety=strict)
            bundle_id = _bundle_id_for_config(cfg)
            bdir = _resolve_bundle_dir(root, bundle_id)
            result = generate_studio_bundle(cfg, bdir, strict_safety=strict)
            result["bundle_id"] = bundle_id
            result["preview_url"] = f"/api/synthetic-studio/preview/{bundle_id}/preview.html"
            result["case_brief_local_url"] = f"/api/synthetic-studio/preview/{bundle_id}/case_brief.html"
            return 201, result, "application/json"

        if upper_method == "POST" and clean_route == "/api/synthetic-studio/import":
            bundle_id = str(payload.get("bundle_id") or "").strip()
            if bundle_id:
                bdir = _resolve_bundle_dir(root, bundle_id)
                ib_path = bdir / IMPORT_BUNDLE_FILENAME
                if not ib_path.is_file():
                    return 404, {"error": f"Import bundle not found for {bundle_id!r}."}, "application/json"
                import_payload = json.loads(ib_path.read_text(encoding="utf-8"))
            elif isinstance(payload.get("synthetic_import_bundle"), dict):
                import_payload = payload["synthetic_import_bundle"]
            else:
                cfg_in = payload.get("config") if isinstance(payload.get("config"), dict) else None
                cfg = validate_studio_config(cfg_in)
                bundle_id = _bundle_id_for_config(cfg)
                bdir = _resolve_bundle_dir(root, bundle_id)
                gen = generate_studio_bundle(cfg, bdir)
                import_payload = gen["synthetic_import_bundle"]

            if import_fn is None:
                import scenario_engine
                import_fn = scenario_engine.import_synthetic_bundle
            imported = import_fn(import_payload)
            return 201, {**imported, "bundle_id": bundle_id}, "application/json"

        if upper_method == "POST" and clean_route == "/api/synthetic-studio/provision-preview":
            from puma_canvas.synthetic_provisioner import plan_provisioning

            bundle_id = str(payload.get("bundle_id") or "").strip()
            bdir = _resolve_bundle_dir(root, bundle_id)
            target = payload.get("target")
            manifest = plan_provisioning(
                bdir,
                target,
                include_videos=bool(payload.get("include_videos", True)),
                include_vcf=bool(payload.get("include_vcf", True)),
                include_content_provider_contacts=bool(payload.get("include_content_provider_contacts", False)),
                allow_disposable_only=True,
            )
            return 200, {"dry_run": True, "manifest": manifest}, "application/json"

        if upper_method == "POST" and clean_route == "/api/synthetic-studio/provision":
            from puma_canvas.synthetic_provisioner import provision_studio_bundle

            if payload.get("confirm_disposable") is not True:
                raise PermissionError("Controlled provisioning requires confirm_disposable: true.")
            bundle_id = str(payload.get("bundle_id") or "").strip()
            bdir = _resolve_bundle_dir(root, bundle_id)
            target = payload.get("target")
            dry_run = bool(payload.get("dry_run", False))
            manifest = provision_studio_bundle(
                bdir,
                target,
                adb_runner=adb_runner,
                dry_run=dry_run,
                include_videos=bool(payload.get("include_videos", True)),
                include_vcf=bool(payload.get("include_vcf", True)),
                include_content_provider_contacts=bool(payload.get("include_content_provider_contacts", False)),
                allow_disposable_only=True,
                manifest_out_path=bdir / PROVISIONING_MANIFEST_FILENAME,
            )
            return 200, {"dry_run": dry_run, "manifest": manifest}, "application/json"

        if upper_method == "POST" and clean_route == "/api/synthetic-studio/remove":
            from puma_canvas.synthetic_provisioner import remove_provisioned_resources

            if payload.get("confirm_disposable") is not True:
                raise PermissionError("Removing provisioned fixtures requires confirm_disposable: true.")
            bundle_id = str(payload.get("bundle_id") or "").strip()
            bdir = _resolve_bundle_dir(root, bundle_id)
            pm_path = bdir / PROVISIONING_MANIFEST_FILENAME
            if isinstance(payload.get("manifest"), dict):
                manifest_in = payload["manifest"]
            elif pm_path.is_file():
                manifest_in = json.loads(pm_path.read_text(encoding="utf-8"))
            else:
                return 404, {"error": "provisioning_manifest.json not found for bundle."}, "application/json"
            updated = remove_provisioned_resources(
                manifest_in,
                adb_runner=adb_runner,
                dry_run=bool(payload.get("dry_run", False)),
                allow_disposable_only=True,
                manifest_out_path=pm_path if pm_path.parent.is_dir() else None,
            )
            return 200, {"manifest": updated}, "application/json"

        return 404, {"error": f"Unknown synthetic studio route: {upper_method} {clean_route}"}, "application/json"
    except PermissionError as exc:
        return 403, {"error": str(exc)}, "application/json"
    except FileNotFoundError as exc:
        return 404, {"error": str(exc)}, "application/json"
    except ValueError as exc:
        return 400, {"error": str(exc)}, "application/json"
