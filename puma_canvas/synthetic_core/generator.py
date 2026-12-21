"""Deterministic offline synthetic dataset generator and bundle inspector.

Pure Python standard library only. Never selects, contacts, provisions, or
mutates any physical or virtual device, and never uses wall-clock time inside
generated payloads unless ``reference_time_utc`` is explicitly supplied by the
caller.
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from .media import (
    generate_csv_document,
    generate_jsonl_document,
    generate_png,
    generate_svg,
    generate_text_document,
    generate_wav,
)
from .spec import (
    ALLOWED_RELATION_TYPES,
    CORE_IMPORT_MANIFEST_SCHEMA,
    CORE_MANIFEST_SCHEMA,
    CORE_VERSION,
    DRAMA_PHONE_PREFIX,
    DRAMA_PHONE_RE,
    EXAMPLE_EMAIL_RE,
    MANIFEST_FILENAME,
    NO_DEVICE_MUTATION_STATEMENT,
    OPENLY_SYNTHETIC_TAG,
    ZZ99_POSTCODE_RE,
    BundleItem,
    GenerationSpec,
    Manifest,
    ProvenanceRecord,
    canonical_compact_sha256,
    canonical_json_bytes,
    derive_rng,
    ensure_within_directory,
    format_utc,
    parse_utc,
    reject_secret_keys,
    sha256_bytes,
    sha256_file,
    validate_relative_bundle_path,
)

_FIRST_NAMES = (
    "Alice", "Bob", "Clara", "David", "Elinor", "Fraser", "Gemma", "Harriet",
    "Ian", "Jodie", "Kieran", "Lydia", "Martin", "Nadia", "Owen", "Priya",
    "Rowan", "Samira", "Tariq", "Una", "Amina", "Tomasz", "Mei", "Soren",
)
_SURNAMES = (
    "Alder", "Bramwell", "Caldwell", "Darnell", "Ellison", "Fenwick",
    "Grantham", "Hawthorn", "Irving", "Kestrel", "Larkin", "Mercer",
    "Northwood", "Oakley", "Pemberton", "Quarry", "Redfern", "Sutton",
    "Thornton", "Waverley", "Okafor", "Kowalski", "Lindholm", "Patel",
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
_TOWNS_AND_REGIONS = (
    ("Brackenbridge", "United Kingdom (Fictional)", "en-GB", "Europe/London"),
    ("Westford", "United Kingdom (Fictional)", "en-GB", "Europe/London"),
    ("Larkmoor", "Ireland (Fictional)", "en-IE", "Europe/Dublin"),
    ("Port Verden", "Netherlands (Fictional)", "nl-NL", "Europe/Amsterdam"),
    ("Bergstad", "Switzerland (Fictional)", "de-CH", "Europe/Zurich"),
    ("Kitsune Bay", "Japan (Fictional)", "ja-JP", "Asia/Tokyo"),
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
_UNICODE_SNIPPETS = (
    "Café briefing checked in Zürich — naïve count matched ✅",
    "日本語テスト memo attached for {theme} 📋",
    "Spätschicht checklist updated: rôle & résumé verified 🔧",
    "Morning handover note ☕ — all placeholder tags aligned.",
)


def _slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", ".", value.strip().lower()).strip(".") or "persona"


def _sample_url(seed: int) -> str:
    token = sha256_bytes(f"puma-synthetic-core-url:{seed}".encode("utf-8"))[:8]
    return f"https://example.org/puma-synthetic/seed-{seed}/{token}"


def _coerce_spec(spec: GenerationSpec | dict[str, Any] | None) -> GenerationSpec:
    if spec is None:
        return GenerationSpec()
    if isinstance(spec, GenerationSpec):
        return spec
    if isinstance(spec, dict):
        return GenerationSpec.from_dict(spec)
    raise ValueError(f"spec must be GenerationSpec, dict, or None, got {type(spec).__name__}")


def _validate_custom_participant(
    idx: int,
    raw: dict[str, Any],
    *,
    seed: int,
    content_origin: str,
    strict_safety: bool,
    warnings: list[str],
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"custom_participants[{idx}] must be a dictionary")
    reject_secret_keys(raw, path=f"custom_participants[{idx}].")
    if raw.get("synthetic") is False or raw.get("is_synthetic") is False:
        raise ValueError(f"custom_participants[{idx}] cannot set synthetic to false")
    if raw.get("vault_reference") is not None:
        raise ValueError(f"custom_participants[{idx}].vault_reference must remain null")

    display_name = str(raw.get("display_name") or "").strip()[:120]
    if not display_name:
        raise ValueError(f"custom_participants[{idx}].display_name must be non-empty")

    persona_id = str(raw.get("persona_id") or f"p_{idx + 1:02d}").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", persona_id):
        raise ValueError(f"custom_participants[{idx}].persona_id is invalid: {persona_id!r}")

    slot = str(
        raw.get("blueprint_slot")
        or ("alice" if idx == 0 else "bob" if idx == 1 else f"contact_{idx + 1:02d}")
    ).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", slot):
        raise ValueError(f"custom_participants[{idx}].blueprint_slot is invalid: {slot!r}")

    phone = str(
        raw.get("phone_number") or f"{DRAMA_PHONE_PREFIX}{(abs(seed) * 17 + idx) % 1000:03d}"
    ).strip()
    if not DRAMA_PHONE_RE.fullmatch(phone):
        msg = (
            f"custom_participants[{idx}].phone_number ({phone!r}) is outside the UK "
            "Ofcom drama range 07700 900000-07700 900999"
        )
        if strict_safety:
            raise ValueError(msg)
        warnings.append(msg)

    email = str(
        raw.get("email") or f"{_slugify(display_name)}.{idx + 1:02d}@example.example"
    ).strip().lower()
    if not EXAMPLE_EMAIL_RE.fullmatch(email):
        msg = f"custom_participants[{idx}].email ({email!r}) must use an RFC 2606 .example domain"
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
        raise ValueError(f"custom_participants[{idx}].address must be a dictionary")
    postcode = str(raw_addr.get("postcode") or f"ZZ99 {(idx % 9) + 1}AA").strip()
    if not ZZ99_POSTCODE_RE.fullmatch(postcode):
        msg = f"custom_participants[{idx}].address.postcode ({postcode!r}) must use ZZ99 prefix"
        if strict_safety:
            raise ValueError(msg)
        warnings.append(msg)

    raw_handle = str(raw.get("handle") or f"@{_slugify(display_name)}.s{abs(seed)}").strip()
    if not raw_handle.startswith("@"):
        raw_handle = f"@{raw_handle}"
    role_label = str(raw.get("role_label") or f"participant_{idx + 1:02d}").strip()[:64]
    organisation = str(raw.get("organisation") or "Northgate Example Supplies Ltd").strip()[:120]

    return {
        "persona_id": persona_id,
        "blueprint_slot": slot,
        "display_name": display_name,
        "exact_display_name": display_name,
        "handle": raw_handle[:80],
        "role_label": role_label,
        "bio": str(raw.get("bio") or f"Fictional {role_label.replace('_', ' ')} profile (seed {seed}).").strip()[:400],
        "tags": list(raw.get("tags") or ["synthetic", slot]),
        "phone_number": phone,
        "email": email,
        "organisation": organisation,
        "locale": str(raw.get("locale") or "en-GB").strip()[:32],
        "timezone": str(raw.get("timezone") or "Europe/London").strip()[:64],
        "address": {
            "line1": str(raw_addr.get("line1") or f"{idx + 1} Example Quay").strip()[:120],
            "town": str(raw_addr.get("town") or "Brackenbridge").strip()[:80],
            "postcode": postcode[:16],
            "country": str(raw_addr.get("country") or "United Kingdom (Fictional)").strip()[:80],
        },
        "vault_reference": None,
        "content_origin": content_origin,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }


def generate_personas(
    spec: GenerationSpec | dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Generate deterministic fictional UK/international personas with zero real PII."""
    cfg = _coerce_spec(spec)
    if cfg.custom_participants is not None:
        warnings: list[str] = []
        return [
            _validate_custom_participant(
                idx,
                entry,
                seed=cfg.seed,
                content_origin=cfg.content_origin,
                strict_safety=cfg.strict_safety,
                warnings=warnings,
            )
            for idx, entry in enumerate(cfg.custom_participants)
        ]

    rng = derive_rng(cfg.seed, "synthetic_core_personas")
    used_phones: set[int] = set()
    used_names: set[tuple[str, str]] = set()
    personas: list[dict[str, Any]] = []

    for idx in range(cfg.persona_count):
        if idx == 0:
            first_name, slot = "Alice", "alice"
        elif idx == 1:
            first_name, slot = "Bob", "bob"
        else:
            first_name = rng.choice([name for name in _FIRST_NAMES if name not in ("Alice", "Bob")])
            slot = f"contact_{idx + 1:02d}"

        surname = rng.choice(_SURNAMES)
        while (first_name, surname) in used_names:
            surname = rng.choice(_SURNAMES)
        used_names.add((first_name, surname))

        suffix = rng.randrange(0, 1000)
        while suffix in used_phones:
            suffix = rng.randrange(0, 1000)
        used_phones.add(suffix)

        phone = f"{DRAMA_PHONE_PREFIX}{suffix:03d}"
        org_name, org_domain = rng.choice(_ORGANISATIONS)
        street_num = rng.randint(1, 98)
        street = rng.choice(_STREETS)
        town, country, locale, tz_name = _TOWNS_AND_REGIONS[idx % len(_TOWNS_AND_REGIONS)]
        postcode = (
            f"ZZ99 {rng.randint(1, 9)}"
            f"{''.join(rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ') for _ in range(2))}"
        )

        display_name = f"{first_name} {surname}"
        slug = _slugify(display_name)
        handle = f"@{slug}.{slot}.s{abs(cfg.seed)}" if idx >= 2 else f"@{slug}.s{abs(cfg.seed)}"
        email = f"{slug}.{idx + 1:02d}@{org_domain}"
        role_label = _ROLE_LABELS[idx] if idx < len(_ROLE_LABELS) else f"participant_{idx + 1:02d}"

        personas.append(
            {
                "persona_id": f"p_{idx + 1:02d}",
                "blueprint_slot": slot,
                "display_name": display_name,
                "exact_display_name": display_name,
                "handle": handle,
                "role_label": role_label,
                "bio": f"Fictional {role_label.replace('_', ' ')} profile at {org_name} (seed {cfg.seed}).",
                "tags": ["synthetic", slot],
                "phone_number": phone,
                "email": email,
                "organisation": org_name,
                "locale": locale,
                "timezone": tz_name,
                "address": {
                    "line1": f"{street_num} {street}",
                    "town": town,
                    "postcode": postcode,
                    "country": country,
                },
                "vault_reference": None,
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return personas


def generate_relationships(
    spec: GenerationSpec | dict[str, Any] | None,
    personas: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build a deterministic connected relationship graph over ``personas``."""
    cfg = _coerce_spec(spec)
    if len(personas) < 2:
        raise ValueError("At least 2 personas are required to build relationships")
    rng = derive_rng(cfg.seed, "synthetic_core_relationships")
    base_dt = parse_utc(cfg.reference_time_utc)

    edge_pairs: list[tuple[int, int]] = [(0, 1)]
    for idx in range(2, len(personas)):
        edge_pairs.append((0 if idx % 2 == 0 else 1, idx))
    if len(personas) >= 4:
        edge_pairs.append((2, 3))

    relationships: list[dict[str, Any]] = []
    for edge_index, (src_idx, dst_idx) in enumerate(edge_pairs, start=1):
        src, dst = personas[src_idx], personas[dst_idx]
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
                "established_utc": format_utc(base_dt + timedelta(seconds=offset_s)),
                "notes": _RELATION_NOTES[relation_type],
                "exact_display_name": dst["display_name"],
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return relationships


def generate_conversations(
    spec: GenerationSpec | dict[str, Any] | None,
    personas: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
    *,
    referenced_media: str = "",
    sample_url: str = "",
) -> dict[str, Any]:
    """Generate deterministic multi-party threaded conversations with edits/deletions."""
    cfg = _coerce_spec(spec)
    base_dt = parse_utc(cfg.reference_time_utc)
    resolved_url = sample_url or _sample_url(cfg.seed)
    by_id = {p["persona_id"]: p for p in personas}
    rng = derive_rng(
        cfg.seed,
        f"synthetic_core_conversations:{cfg.theme}:{cfg.message_count}:{cfg.timeline_hours}",
    )

    threads: list[dict[str, Any]] = []
    for tidx, edge in enumerate(relationships, start=1):
        threads.append(
            {
                "thread_id": f"thread_{tidx:02d}",
                "thread_kind": "direct",
                "edge_id": edge["edge_id"],
                "participant_ids": [edge["source_id"], edge["target_id"]],
                "topic": cfg.theme if tidx == 1 else f"{cfg.theme} ({edge['relation_type']})",
                "messages": [],
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )

    if len(personas) >= 3:
        threads.append(
            {
                "thread_id": f"thread_{len(threads) + 1:02d}",
                "thread_kind": "group",
                "edge_id": None,
                "participant_ids": [p["persona_id"] for p in personas[: min(4, len(personas))]],
                "topic": f"{cfg.theme} — group coordination",
                "messages": [],
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )

    total_span_s = max(60, cfg.timeline_hours * 3600)
    step_s = max(15, total_span_s // max(cfg.message_count, 1))
    current_delta = 60
    min_delta: int | None = None
    max_delta: int | None = None
    channels = ("chat_fixture", "sms_fixture", "email_fixture")

    for msg_idx in range(cfg.message_count):
        thread_idx = msg_idx % len(threads)
        thread = threads[thread_idx]
        pids = thread["participant_ids"]
        local_idx = len(thread["messages"])
        sender = by_id[pids[local_idx % len(pids)]]
        recipients = [by_id[pid] for pid in pids if pid != sender["persona_id"]]
        primary_recipient = recipients[0] if recipients else sender
        code = f"REF-{abs(cfg.seed) % 997:03d}-{thread_idx + 1:02d}"

        if msg_idx > 0:
            jitter = rng.randint(0, max(1, step_s // 4))
            current_delta = min(total_span_s, current_delta + step_s + jitter)
        min_delta = current_delta if min_delta is None else min(min_delta, current_delta)
        max_delta = current_delta if max_delta is None else max(max_delta, current_delta)
        sent_dt = base_dt + timedelta(seconds=current_delta)

        media_hint = f" against {referenced_media}" if referenced_media else ""
        if msg_idx == 0:
            body = (
                f"[SYNTHETIC {code}] Hi {primary_recipient['display_name'].split()[0]}, "
                f"please check the fictional {cfg.theme} summary at {resolved_url}{media_hint}."
            )
        elif msg_idx == 1:
            body = (
                f"[SYNTHETIC {code}] Thanks {primary_recipient['display_name'].split()[0]}, "
                f"logged the dry-run reference for {cfg.theme}{media_hint}."
            )
        elif cfg.include_unicode and msg_idx % 4 == 2:
            snippet = _UNICODE_SNIPPETS[(msg_idx // 4) % len(_UNICODE_SNIPPETS)].format(theme=cfg.theme)
            body = f"[SYNTHETIC {code}] {snippet}"
        else:
            tmpl = _FOLLOW_UP_PROMPTS if local_idx % 2 == 0 else _FOLLOW_UP_REPLIES
            body = f"[SYNTHETIC {code}] " + rng.choice(tmpl).format(code=code, theme=cfg.theme)

        edited = cfg.message_count >= 5 and msg_idx == 3
        deleted = cfg.message_count >= 7 and msg_idx == 5
        message_record: dict[str, Any] = {
            "message_id": f"{thread['thread_id']}_m{local_idx + 1:02d}",
            "thread_id": thread["thread_id"],
            "sender_id": sender["persona_id"],
            "recipient_id": primary_recipient["persona_id"],
            "recipient_ids": [r["persona_id"] for r in recipients],
            "channel": channels[thread_idx % len(channels)],
            "body": "[deleted synthetic message]" if deleted else body,
            "delta_s": current_delta,
            "timestamp_utc": format_utc(sent_dt),
            "edited": edited,
            "deleted": deleted,
            "attachments": [referenced_media] if (referenced_media and msg_idx == 0) else [],
            "content_origin": cfg.content_origin,
            "synthetic": True,
            "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
        }
        if edited:
            edited_dt = sent_dt + timedelta(seconds=95)
            message_record["edited_utc"] = format_utc(edited_dt)
            message_record["revision_history"] = [
                {
                    "revision": 1,
                    "timestamp_utc": format_utc(sent_dt),
                    "body": f"[SYNTHETIC {code}] Initial draft before typo fix.",
                },
                {
                    "revision": 2,
                    "timestamp_utc": format_utc(edited_dt),
                    "body": body,
                },
            ]
        if deleted:
            message_record["deleted_utc"] = format_utc(sent_dt + timedelta(seconds=120))
            message_record["tombstone_reason"] = "synthetic_retraction"
        thread["messages"].append(message_record)

    active_threads = [t for t in threads if t["messages"]]
    earliest_utc = format_utc(base_dt + timedelta(seconds=min_delta)) if min_delta is not None else cfg.reference_time_utc
    latest_utc = format_utc(base_dt + timedelta(seconds=max_delta)) if max_delta is not None else cfg.reference_time_utc

    return {
        "schema_version": "puma-synthetic-core-conversations-v1",
        "seed": cfg.seed,
        "theme": cfg.theme,
        "reference_time_utc": cfg.reference_time_utc,
        "earliest_delta_s": min_delta if min_delta is not None else 0,
        "latest_delta_s": max_delta if max_delta is not None else 0,
        "earliest_event_utc": earliest_utc,
        "latest_event_utc": latest_utc,
        "timeline_hours": cfg.timeline_hours,
        "sample_url": resolved_url,
        "threads": active_threads,
        "content_origin": cfg.content_origin,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }


def generate_calendar_events(
    spec: GenerationSpec | dict[str, Any] | None,
    personas: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate deterministic fictional calendar records anchored to ``reference_time_utc``."""
    cfg = _coerce_spec(spec)
    base_dt = parse_utc(cfg.reference_time_utc)
    rng = derive_rng(cfg.seed, "synthetic_core_calendar")
    titles = (
        "Bench kit dry-run",
        "Inventory reconciliation",
        "Draft route review",
        "Signage handover check",
        "Practice checklist briefing",
    )
    locations = (
        "Room B (Fictional)",
        "Harbour Annexe (Placeholder)",
        "Sandbox Meeting Room 2",
        "Online — example.org/meeting",
    )
    statuses = ("planned", "confirmed", "cancelled")

    events: list[dict[str, Any]] = []
    for idx in range(cfg.calendar_event_count):
        start_dt = base_dt + timedelta(hours=2 + idx * max(1, cfg.timeline_hours // max(cfg.calendar_event_count, 1)))
        duration_min = rng.choice((30, 45, 60, 90))
        end_dt = start_dt + timedelta(minutes=duration_min)
        organiser = personas[idx % len(personas)]
        attendees = [
            p["persona_id"] for p in personas if p["persona_id"] != organiser["persona_id"]
        ][:3]
        title = titles[idx % len(titles)]
        if cfg.include_unicode and idx == 0:
            title = f"{title} — Café review 📅"
        events.append(
            {
                "event_id": f"cal_{idx + 1:02d}",
                "title": f"[SYNTHETIC] {title} ({cfg.theme})",
                "organiser_id": organiser["persona_id"],
                "attendee_ids": attendees,
                "start_utc": format_utc(start_dt),
                "end_utc": format_utc(end_dt),
                "duration_minutes": duration_min,
                "location": locations[idx % len(locations)],
                "reminder_minutes_before": rng.choice((10, 15, 30)),
                "status": statuses[idx % len(statuses)] if idx > 1 else "planned",
                "notes": f"Fictional calendar entry for seed {cfg.seed}; no real appointment.",
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return events


def generate_notes(
    spec: GenerationSpec | dict[str, Any] | None,
    personas: list[dict[str, Any]],
    *,
    referenced_media: str = "",
) -> list[dict[str, Any]]:
    """Generate deterministic structured fictional notes."""
    cfg = _coerce_spec(spec)
    base_dt = parse_utc(cfg.reference_time_utc)
    notes: list[dict[str, Any]] = []
    for idx in range(cfg.note_count):
        owner = personas[idx % len(personas)]
        created_dt = base_dt + timedelta(minutes=idx * 35)
        body_lines = [
            f"Fictional working note #{idx + 1} for {cfg.theme} (seed {cfg.seed}).",
            f"Owner: {owner['display_name']} ({owner['email']}).",
        ]
        if referenced_media and idx == 0:
            body_lines.append(f"Linked synthetic fixture: {referenced_media}.")
        if cfg.include_unicode and idx == 1:
            body_lines.append("Unicode check: naïve résumé in Zürich — 日本語メモ ✅")
        body_lines.append("Origin: offline deterministic generator; not observed device data.")
        notes.append(
            {
                "note_id": f"note_{idx + 1:02d}",
                "owner_id": owner["persona_id"],
                "title": f"[SYNTHETIC] Note {idx + 1:02d} — {cfg.theme}",
                "body": "\n".join(body_lines),
                "tags": ["synthetic", f"seed-{abs(cfg.seed)}"],
                "created_utc": format_utc(created_dt),
                "updated_utc": format_utc(created_dt + timedelta(minutes=5)),
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return notes


def generate_contacts(
    spec: GenerationSpec | dict[str, Any] | None,
    personas: list[dict[str, Any]],
    relationships: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Generate normalised fictional contact directory records from personas."""
    cfg = _coerce_spec(spec)
    rel_labels: dict[str, set[str]] = {p["persona_id"]: set() for p in personas}
    for edge in relationships:
        rel_labels.setdefault(edge["source_id"], set()).add(edge["relation_type"])
        rel_labels.setdefault(edge["target_id"], set()).add(edge["relation_type"])

    contacts: list[dict[str, Any]] = []
    for idx, p in enumerate(personas, start=1):
        contacts.append(
            {
                "contact_id": f"contact_{idx:02d}",
                "persona_id": p["persona_id"],
                "display_name": p["display_name"],
                "phone_number": p["phone_number"],
                "email": p["email"],
                "organisation": p["organisation"],
                "address": dict(p["address"]),
                "relation_labels": sorted(rel_labels.get(p["persona_id"], set())),
                "note": f"{OPENLY_SYNTHETIC_TAG} fictional directory entry (seed {cfg.seed}).",
                "content_origin": cfg.content_origin,
                "synthetic": True,
                "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
            }
        )
    return contacts


def generate_variation_matrix(
    spec: GenerationSpec | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a controlled, reproducible test-variation matrix."""
    cfg = _coerce_spec(spec)
    axes: dict[str, list[Any]] = (
        {k: list(v) for k, v in cfg.custom_variables.items()}
        if cfg.custom_variables
        else {
            "locale": [cfg.locale, "en-IE"],
            "unicode_mode": ["utf8_emoji", "ascii_only"],
            "attachment_state": ["with_media", "text_only"],
            "thread_shape": ["direct", "group"],
        }
    )
    axis_names = sorted(axes.keys())
    all_combos = list(itertools.product(*(axes[name] for name in axis_names)))
    max_cases = 32
    if len(all_combos) > max_cases:
        rng = derive_rng(cfg.seed, "synthetic_core_variation_matrix")
        chosen_indices = sorted(rng.sample(range(len(all_combos)), max_cases))
        selected = [all_combos[i] for i in chosen_indices]
    else:
        selected = all_combos

    cases = [
        {
            "case_id": f"var_{idx + 1:02d}",
            "parameters": dict(zip(axis_names, combo)),
            "content_origin": cfg.content_origin,
            "synthetic": True,
        }
        for idx, combo in enumerate(selected)
    ]
    return {
        "schema_version": "puma-synthetic-core-variation-matrix-v1",
        "seed": cfg.seed,
        "axes": axes,
        "total_combinations": len(all_combos),
        "selected_count": len(cases),
        "cases": cases,
        "content_origin": cfg.content_origin,
        "synthetic": True,
        "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
    }


def generate_action_intents(
    spec: GenerationSpec | dict[str, Any] | None,
    personas: list[dict[str, Any]],
    *,
    sample_url: str = "",
) -> list[dict[str, Any]]:
    """Produce declarative, unexecuted action intents editable in Canvas."""
    cfg = _coerce_spec(spec)
    if not cfg.include_action_intents:
        return []
    resolved_url = sample_url or _sample_url(cfg.seed)
    brightness_pct = 35 + (abs(cfg.seed) * 13) % 50
    base_prov = ProvenanceRecord(
        content_origin=cfg.content_origin,
        execution_method="not_executed",
        device_environment="none",
        activity_outcome="planned",
        observed_evidence=[],
        practitioner_verdict="unreviewed",
    ).to_dict()

    primary_recipient = personas[1]["display_name"] if len(personas) > 1 else personas[0]["display_name"]
    return [
        {
            "intent_id": "intent_01_set_brightness",
            "target_role": cfg.target_role,
            "app_id": "settings",
            "action_id": "set_brightness",
            "label": f"Set screen brightness ({brightness_pct}%)",
            "inputs": {"percentage": brightness_pct},
            "description": "Editable declarative intent; synthetic_core never executes device actions.",
            "expected_observation": f"Display brightness updated to {brightness_pct}% if executed later.",
            "provenance": dict(base_prov),
        },
        {
            "intent_id": "intent_02_get_brightness",
            "target_role": cfg.target_role,
            "app_id": "settings",
            "action_id": "get_brightness",
            "label": "Read screen brightness",
            "inputs": {},
            "description": "Editable verification step matching the planned brightness setting.",
            "expected_observation": f"Reported brightness equals {brightness_pct}% if executed later.",
            "provenance": dict(base_prov),
        },
        {
            "intent_id": "intent_03_visit_url",
            "target_role": cfg.target_role,
            "app_id": "google_chrome",
            "action_id": "visit_url",
            "label": "Open synthetic example URL",
            "inputs": {"url_string": resolved_url, "tab_index": 1},
            "description": "Editable navigation intent pointing solely at an RFC 2606 example URL.",
            "expected_observation": "Browser loads the configured reference URL if executed later.",
            "provenance": dict(base_prov),
        },
        {
            "intent_id": "intent_04_compose_draft",
            "target_role": cfg.target_role,
            "app_id": "messages",
            "action_id": "compose_draft",
            "label": f"Draft follow-up note for {primary_recipient}",
            "inputs": {
                "recipient_display_name": primary_recipient,
                "body": f"[SYNTHETIC seed={cfg.seed}] Draft reminder for {cfg.theme}.",
            },
            "description": "Editable message intent derived from synthetic personas.",
            "expected_observation": "Draft text appears for review if mapped to a messaging action.",
            "provenance": dict(base_prov),
        },
    ]


def _build_item_provenance(content_origin: str) -> ProvenanceRecord:
    return ProvenanceRecord(
        content_origin=content_origin,
        execution_method="not_executed",
        device_environment="none",
        activity_outcome="not_attempted",
        observed_evidence=[],
        practitioner_verdict="unreviewed",
    )


def _write_bundle_file(root: Path, rel_path: str, payload: bytes) -> Path:
    norm_rel = validate_relative_bundle_path(rel_path)
    target = ensure_within_directory(root, root / Path(norm_rel))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(payload)
    return target


def generate_bundle(
    spec: GenerationSpec | dict[str, Any] | None,
    output_dir: str | Path,
) -> dict[str, Any]:
    """Generate a complete, reproducible offline synthetic bundle on disk."""
    cfg = _coerce_spec(spec)
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    spec_payload = cfg.to_dict()
    spec_digest = cfg.spec_sha256()
    url = _sample_url(cfg.seed)
    primary_png_name = f"synth_s{abs(cfg.seed)}_img_01.png" if cfg.media_count > 0 else ""

    personas = generate_personas(cfg)
    relationships = generate_relationships(cfg, personas)
    contacts = generate_contacts(cfg, personas, relationships)
    conversations = generate_conversations(
        cfg,
        personas,
        relationships,
        referenced_media=primary_png_name,
        sample_url=url,
    )
    calendar_events = generate_calendar_events(cfg, personas)
    notes = generate_notes(cfg, personas, referenced_media=primary_png_name)
    variation_matrix = generate_variation_matrix(cfg) if cfg.include_variations else {"cases": [], "selected_count": 0}
    action_intents = generate_action_intents(cfg, personas, sample_url=url)

    staged: list[tuple[str, str, str, str, bytes, dict[str, Any]]] = [
        (
            "spec_json",
            "spec.json",
            "spec",
            "application/json; charset=utf-8",
            canonical_json_bytes(spec_payload),
            {},
        ),
        (
            "personas_json",
            "personas.json",
            "personas",
            "application/json; charset=utf-8",
            canonical_json_bytes(
                {
                    "schema_version": "puma-synthetic-core-personas-v1",
                    "seed": cfg.seed,
                    "personas": personas,
                    "content_origin": cfg.content_origin,
                    "synthetic": True,
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                }
            ),
            {},
        ),
        (
            "relationships_json",
            "relationships.json",
            "relationships",
            "application/json; charset=utf-8",
            canonical_json_bytes(
                {
                    "schema_version": "puma-synthetic-core-relationships-v1",
                    "seed": cfg.seed,
                    "reference_time_utc": cfg.reference_time_utc,
                    "edges": relationships,
                    "content_origin": cfg.content_origin,
                    "synthetic": True,
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                }
            ),
            {},
        ),
        (
            "contacts_json",
            "contacts.json",
            "contacts",
            "application/json; charset=utf-8",
            canonical_json_bytes(
                {
                    "schema_version": "puma-synthetic-core-contacts-v1",
                    "seed": cfg.seed,
                    "contacts": contacts,
                    "content_origin": cfg.content_origin,
                    "synthetic": True,
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                }
            ),
            {},
        ),
        (
            "conversations_json",
            "conversations.json",
            "conversations",
            "application/json; charset=utf-8",
            canonical_json_bytes(conversations),
            {},
        ),
        (
            "calendar_events_json",
            "calendar_events.json",
            "calendar",
            "application/json; charset=utf-8",
            canonical_json_bytes(
                {
                    "schema_version": "puma-synthetic-core-calendar-v1",
                    "seed": cfg.seed,
                    "events": calendar_events,
                    "content_origin": cfg.content_origin,
                    "synthetic": True,
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                }
            ),
            {},
        ),
        (
            "notes_json",
            "notes.json",
            "notes",
            "application/json; charset=utf-8",
            canonical_json_bytes(
                {
                    "schema_version": "puma-synthetic-core-notes-v1",
                    "seed": cfg.seed,
                    "notes": notes,
                    "content_origin": cfg.content_origin,
                    "synthetic": True,
                    "openly_synthetic_tag": OPENLY_SYNTHETIC_TAG,
                }
            ),
            {},
        ),
    ]

    if cfg.include_variations:
        staged.append(
            (
                "variation_matrix_json",
                "variation_matrix.json",
                "variation_matrix",
                "application/json; charset=utf-8",
                canonical_json_bytes(variation_matrix),
                {},
            )
        )
    if cfg.include_action_intents:
        staged.append(
            (
                "action_intents_json",
                "action_intents.json",
                "action_intents",
                "application/json; charset=utf-8",
                canonical_json_bytes(
                    {
                        "schema_version": "puma-synthetic-core-action-intents-v1",
                        "seed": cfg.seed,
                        "intents": action_intents,
                        "content_origin": cfg.content_origin,
                        "device_mutation_statement": NO_DEVICE_MUTATION_STATEMENT,
                    }
                ),
                {},
            )
        )

    for idx in range(1, cfg.media_count + 1):
        png_bytes, meta = generate_png(
            cfg.seed,
            asset_id=f"img_{idx:02d}",
            index=idx,
            width=cfg.image_width,
            height=cfg.image_height,
            watermark_text=cfg.watermark_text,
            reference_time_utc=cfg.reference_time_utc,
        )
        fname = f"synth_s{abs(cfg.seed)}_img_{idx:02d}.png"
        staged.append(
            (
                f"img_{idx:02d}",
                f"media/{fname}",
                "media",
                meta["mime_type"],
                png_bytes,
                {
                    "width": meta["width"],
                    "height": meta["height"],
                    "pixel_sha256": meta["pixel_sha256"],
                    "watermark_text": meta["watermark_text"],
                    "nonce": meta["nonce"],
                },
            )
        )

    for idx in range(1, cfg.svg_count + 1):
        svg_bytes, meta = generate_svg(
            cfg.seed,
            asset_id=f"vec_{idx:02d}",
            index=idx,
            title=f"Synthetic Vector {idx:02d}",
            watermark_text=cfg.watermark_text,
            reference_time_utc=cfg.reference_time_utc,
        )
        fname = f"synth_s{abs(cfg.seed)}_vec_{idx:02d}.svg"
        staged.append(
            (
                f"vec_{idx:02d}",
                f"media/{fname}",
                "media",
                meta["mime_type"],
                svg_bytes,
                {
                    "width": meta["width"],
                    "height": meta["height"],
                    "watermark_text": meta["watermark_text"],
                    "nonce": meta["nonce"],
                },
            )
        )

    for idx in range(1, cfg.audio_count + 1):
        wav_bytes, meta = generate_wav(
            cfg.seed,
            asset_id=f"audio_{idx:02d}",
            index=idx,
            duration_ms=cfg.audio_duration_ms,
            sample_rate=cfg.audio_sample_rate,
            watermark_text=cfg.watermark_text,
            reference_time_utc=cfg.reference_time_utc,
        )
        fname = f"synth_s{abs(cfg.seed)}_audio_{idx:02d}.wav"
        staged.append(
            (
                f"audio_{idx:02d}",
                f"audio/{fname}",
                "audio",
                meta["mime_type"],
                wav_bytes,
                {
                    "duration_ms": meta["duration_ms"],
                    "sample_rate": meta["sample_rate"],
                    "channels": meta["channels"],
                    "watermark_text": meta["watermark_text"],
                    "nonce": meta["nonce"],
                },
            )
        )

    all_messages = [m for t in conversations["threads"] for m in t["messages"]]
    if cfg.document_count >= 1:
        txt_lines = [
            f"Theme: {cfg.theme}",
            f"Reference time (UTC): {cfg.reference_time_utc}",
            f"Personas: {len(personas)} | Messages: {len(all_messages)} | Calendar events: {len(calendar_events)}",
            f"Sample URL: {url}",
            NO_DEVICE_MUTATION_STATEMENT,
        ]
        txt_bytes, txt_meta = generate_text_document(
            f"Synthetic Bundle Brief — Seed {cfg.seed}",
            txt_lines,
            seed=cfg.seed,
            doc_id="doc_brief_txt",
            watermark_text=cfg.watermark_text,
            reference_time_utc=cfg.reference_time_utc,
        )
        staged.append(
            (
                "doc_brief_txt",
                f"documents/synth_s{abs(cfg.seed)}_brief.txt",
                "documents",
                txt_meta["mime_type"],
                txt_bytes,
                {"watermark_text": txt_meta["watermark_text"], "nonce": txt_meta["nonce"]},
            )
        )

    if cfg.document_count >= 2:
        csv_rows = [
            [
                m["message_id"],
                m["thread_id"],
                m["sender_id"],
                m["recipient_id"],
                m["timestamp_utc"],
                m["channel"],
                m["body"],
            ]
            for m in all_messages
        ]
        csv_bytes, csv_meta = generate_csv_document(
            ("message_id", "thread_id", "sender_id", "recipient_id", "timestamp_utc", "channel", "body"),
            csv_rows,
            doc_id="doc_messages_csv",
        )
        staged.append(
            (
                "doc_messages_csv",
                f"documents/synth_s{abs(cfg.seed)}_messages.csv",
                "documents",
                csv_meta["mime_type"],
                csv_bytes,
                {"row_count": csv_meta["row_count"]},
            )
        )

    if cfg.document_count >= 3:
        jsonl_records = [
            {
                "record_type": "message",
                "id": m["message_id"],
                "timestamp_utc": m["timestamp_utc"],
                "sender_id": m["sender_id"],
                "content_origin": cfg.content_origin,
                "body": m["body"],
            }
            for m in all_messages
        ] + [
            {
                "record_type": "calendar_event",
                "id": ev["event_id"],
                "timestamp_utc": ev["start_utc"],
                "organiser_id": ev["organiser_id"],
                "content_origin": cfg.content_origin,
                "title": ev["title"],
            }
            for ev in calendar_events
        ]
        jsonl_bytes, jsonl_meta = generate_jsonl_document(jsonl_records, doc_id="doc_events_jsonl")
        staged.append(
            (
                "doc_events_jsonl",
                f"documents/synth_s{abs(cfg.seed)}_events.jsonl",
                "documents",
                jsonl_meta["mime_type"],
                jsonl_bytes,
                {"record_count": jsonl_meta["record_count"]},
            )
        )

    for extra_idx in range(4, cfg.document_count + 1):
        extra_owner = personas[(extra_idx - 1) % len(personas)]
        extra_bytes, extra_meta = generate_text_document(
            f"Synthetic Worksheet {extra_idx:02d} — Seed {cfg.seed}",
            [
                f"Assigned persona: {extra_owner['display_name']} ({extra_owner['email']})",
                f"Theme: {cfg.theme}",
                NO_DEVICE_MUTATION_STATEMENT,
            ],
            seed=cfg.seed,
            doc_id=f"doc_extra_{extra_idx:02d}",
            watermark_text=cfg.watermark_text,
            reference_time_utc=cfg.reference_time_utc,
        )
        staged.append(
            (
                f"doc_extra_{extra_idx:02d}",
                f"documents/synth_s{abs(cfg.seed)}_worksheet_{extra_idx:02d}.txt",
                "documents",
                extra_meta["mime_type"],
                extra_bytes,
                {"watermark_text": extra_meta["watermark_text"], "nonce": extra_meta["nonce"]},
            )
        )

    items: list[BundleItem] = []
    for item_id, rel_path, destination, mime_type, raw_bytes, extra_meta in sorted(
        staged, key=lambda rec: rec[1]
    ):
        _write_bundle_file(out_root, rel_path, raw_bytes)
        items.append(
            BundleItem(
                item_id=item_id,
                relative_path=rel_path,
                filename=Path(rel_path).name,
                target_role=cfg.target_role,
                recommended_destination=destination,
                mime_type=mime_type,
                byte_size=len(raw_bytes),
                sha256=sha256_bytes(raw_bytes),
                content_origin=cfg.content_origin,
                provenance=_build_item_provenance(cfg.content_origin),
                width=extra_meta.get("width"),
                height=extra_meta.get("height"),
                duration_ms=extra_meta.get("duration_ms"),
                metadata={
                    k: v
                    for k, v in extra_meta.items()
                    if k not in ("width", "height", "duration_ms")
                },
            )
        )

    content_digest = canonical_compact_sha256(
        [{"relative_path": item.relative_path, "sha256": item.sha256} for item in items]
    )
    summary_counts = {
        "personas": len(personas),
        "relationships": len(relationships),
        "contacts": len(contacts),
        "threads": len(conversations["threads"]),
        "messages": len(all_messages),
        "calendar_events": len(calendar_events),
        "notes": len(notes),
        "images": cfg.media_count,
        "svgs": cfg.svg_count,
        "audio_files": cfg.audio_count,
        "documents": cfg.document_count,
        "variation_cases": len(variation_matrix.get("cases", [])),
        "action_intents": len(action_intents),
        "bundle_files": len(items),
    }

    manifest = Manifest(
        schema_version=CORE_MANIFEST_SCHEMA,
        generator_name="puma_canvas.synthetic_core",
        generator_version=CORE_VERSION,
        seed=cfg.seed,
        spec_sha256=spec_digest,
        reference_time_utc=cfg.reference_time_utc,
        content_origin=cfg.content_origin,
        provenance=_build_item_provenance(cfg.content_origin),
        items=items,
        summary_counts=summary_counts,
        content_digest_sha256=content_digest,
        device_mutation_statement=NO_DEVICE_MUTATION_STATEMENT,
        openly_synthetic_tag=OPENLY_SYNTHETIC_TAG,
        metadata={"theme": cfg.theme, "locale": cfg.locale, "target_role": cfg.target_role},
    )
    manifest_bytes = canonical_json_bytes(manifest.to_dict())
    manifest_path = _write_bundle_file(out_root, MANIFEST_FILENAME, manifest_bytes)
    manifest_sha = sha256_bytes(manifest_bytes)

    return {
        "output_dir": str(out_root),
        "manifest_path": str(manifest_path),
        "manifest_sha256": manifest_sha,
        "spec_sha256": spec_digest,
        "content_digest_sha256": content_digest,
        "manifest": manifest.to_dict(),
        "summary_counts": summary_counts,
        "personas": personas,
        "relationships": relationships,
        "contacts": contacts,
        "conversations": conversations,
        "calendar_events": calendar_events,
        "notes": notes,
        "variation_matrix": variation_matrix,
        "action_intents": action_intents,
    }


def inspect_bundle(
    bundle_or_manifest_path: str | Path,
    *,
    verify_hashes: bool = True,
) -> dict[str, Any]:
    """Inspect a bundle manifest and optionally verify SHA-256 digests on disk."""
    target = Path(bundle_or_manifest_path).resolve()
    if target.is_dir():
        manifest_path = target / MANIFEST_FILENAME
        if not manifest_path.is_file():
            legacy = target / "synthetic_ground_truth_manifest.json"
            if legacy.is_file():
                manifest_path = legacy
            else:
                raise FileNotFoundError(
                    f"No {MANIFEST_FILENAME} found in bundle directory: {target}"
                )
        bundle_root = target
    elif target.is_file():
        manifest_path = target
        bundle_root = target.parent
    else:
        raise FileNotFoundError(f"Bundle or manifest path does not exist: {target}")

    manifest_raw = manifest_path.read_bytes()
    manifest_data = json.loads(manifest_raw.decode("utf-8-sig"))
    if not isinstance(manifest_data, dict):
        raise ValueError("Manifest JSON must be an object")

    schema_version = str(
        manifest_data.get("schema_version") or manifest_data.get("manifest_schema") or "unknown"
    )
    entries = manifest_data.get("items")
    if entries is None:
        entries = manifest_data.get("files", [])
    if not isinstance(entries, list):
        raise ValueError("Manifest entries ('items' or 'files') must be a list")

    failures: list[dict[str, Any]] = []
    verified_count = 0
    if verify_hashes:
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                failures.append(
                    {"index": idx, "reason": "invalid_entry", "message": "Entry is not an object"}
                )
                continue
            rel_raw = entry.get("relative_path", "")
            expected_sha = str(entry.get("sha256", "")).lower()
            expected_size = entry.get("byte_size", entry.get("size_bytes"))
            try:
                norm_rel = validate_relative_bundle_path(str(rel_raw))
                file_path = ensure_within_directory(bundle_root, bundle_root / Path(norm_rel))
            except ValueError as exc:
                failures.append(
                    {
                        "index": idx,
                        "relative_path": rel_raw,
                        "reason": "unsafe_path",
                        "message": str(exc),
                    }
                )
                continue

            if not file_path.is_file():
                failures.append(
                    {
                        "index": idx,
                        "relative_path": norm_rel,
                        "reason": "missing_file",
                        "message": f"Referenced file is missing: {norm_rel}",
                    }
                )
                continue

            actual_size = file_path.stat().st_size
            actual_sha = sha256_file(file_path)
            if expected_size is not None and actual_size != int(expected_size):
                failures.append(
                    {
                        "index": idx,
                        "relative_path": norm_rel,
                        "reason": "size_mismatch",
                        "expected_byte_size": int(expected_size),
                        "actual_byte_size": actual_size,
                    }
                )
                continue
            if actual_sha != expected_sha:
                failures.append(
                    {
                        "index": idx,
                        "relative_path": norm_rel,
                        "reason": "sha256_mismatch",
                        "expected_sha256": expected_sha,
                        "actual_sha256": actual_sha,
                    }
                )
                continue
            verified_count += 1

    ok = len(failures) == 0
    return {
        "ok": ok,
        "manifest_path": str(manifest_path),
        "bundle_root": str(bundle_root),
        "manifest_sha256": sha256_bytes(manifest_raw),
        "schema_version": schema_version,
        "generator_version": manifest_data.get("generator_version"),
        "seed": manifest_data.get("seed"),
        "spec_sha256": manifest_data.get("spec_sha256"),
        "content_origin": manifest_data.get("content_origin")
        or manifest_data.get("provenance_stage"),
        "provenance": manifest_data.get("provenance"),
        "is_core_manifest": schema_version in (CORE_MANIFEST_SCHEMA, CORE_IMPORT_MANIFEST_SCHEMA),
        "item_count": len(entries),
        "verified_hashes": verify_hashes,
        "verified_count": verified_count if verify_hashes else None,
        "failures": failures,
        "summary_counts": manifest_data.get("summary_counts", {}),
        "device_mutation_statement": manifest_data.get("device_mutation_statement"),
    }
