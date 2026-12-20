"""Offline IANA timezone listing, validation, and UTC conversion utilities.

Windows Python builds without the external ``tzdata`` package report an empty
``zoneinfo.available_timezones()``. This module prefers ``zoneinfo`` when the
requested zone is available locally and otherwise consults the bundled,
offline ``iana_tz_data.json`` transition table (covering 2020–2035 across
all IANA zones plus ``UTC``).
"""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import json
from pathlib import Path
from typing import Any

DEFAULT_TIMEZONE = "Europe/London"
_DATA_PATH = Path(__file__).with_name("iana_tz_data.json")
_PRIORITY_ZONES = (
    ("Europe/London", "London (UK — GMT/BST)"),
    ("UTC", "UTC (Coordinated Universal Time)"),
)


@lru_cache(maxsize=1)
def _load_tz_data() -> dict[str, Any]:
    with _DATA_PATH.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)
    zones = payload.get("zones")
    if not isinstance(zones, dict) or "UTC" not in zones or "Europe/London" not in zones:
        raise RuntimeError("Bundled IANA timezone data is missing required zones.")
    return zones


def _offset_str(offset_minutes: int) -> str:
    sign = "+" if offset_minutes >= 0 else "-"
    total = abs(int(offset_minutes))
    return f"{sign}{total // 60:02d}:{total % 60:02d}"


def _format_zone_label(tz_name: str) -> str:
    if tz_name == "Europe/London":
        return "Europe/London (UK — GMT/BST)"
    if tz_name == "UTC":
        return "UTC (Coordinated Universal Time)"
    parts = tz_name.split("/")
    city = parts[-1].replace("_", " ")
    if len(parts) >= 2:
        region = parts[0].replace("_", " ")
        return f"{tz_name} ({city}, {region})"
    return tz_name.replace("_", " ")


def _zone_group(tz_name: str) -> str:
    if tz_name in ("Europe/London", "UTC"):
        return "Common"
    return tz_name.split("/", 1)[0] if "/" in tz_name else "Other"


@lru_cache(maxsize=256)
def _resolve_zoneinfo(tz_name: str):
    if not isinstance(tz_name, str) or not tz_name:
        return None
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except Exception:
        return None
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return None
    except Exception:
        return None


def is_valid_timezone(tz_name: str | None) -> bool:
    if not isinstance(tz_name, str):
        return False
    name = tz_name.strip()
    if not name or len(name) > 80:
        return False
    if name in _load_tz_data():
        return True
    return _resolve_zoneinfo(name) is not None


def normalize_timezone(tz_name: str | None, *, default: str = "UTC") -> str:
    """Validate and return a canonical IANA timezone name, or ``default`` if empty."""
    if tz_name is None:
        return default
    if not isinstance(tz_name, str):
        raise ValueError("Timezone must be a string.")
    name = tz_name.strip()
    if not name:
        return default
    zones = _load_tz_data()
    if name in zones:
        return name
    # Case-insensitive convenience match against bundled canonical names.
    lowered = {k.lower(): k for k in zones}
    if name.lower() in lowered:
        return lowered[name.lower()]
    if _resolve_zoneinfo(name) is not None:
        return name
    raise ValueError(f"Unknown timezone: {name!r}. Choose a valid IANA timezone such as 'Europe/London' or 'UTC'.")


def list_timezones() -> list[dict[str, str]]:
    """Return full IANA timezone listing with UK ``Europe/London`` and ``UTC`` first."""
    zones = _load_tz_data()
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for tz_id, label in _PRIORITY_ZONES:
        if tz_id in zones:
            items.append({"id": tz_id, "label": label, "group": "Common"})
            seen.add(tz_id)
    for tz_id in sorted(zones.keys()):
        if tz_id in seen:
            continue
        items.append({
            "id": tz_id,
            "label": _format_zone_label(tz_id),
            "group": _zone_group(tz_id),
        })
    return items


@lru_cache(maxsize=256)
def _tz_entry_and_keys(tz_name: str) -> tuple[int, str, list[Any], list[int]]:
    zones = _load_tz_data()
    entry = zones[tz_name]
    init_off = int(entry[0])
    init_abbr = str(entry[1])
    if len(entry) >= 3 and entry[2]:
        transitions = entry[2]
        keys = [t[0] for t in transitions]
        return init_off, init_abbr, transitions, keys
    return init_off, init_abbr, [], []


def _lookup_bundled(dt_utc: datetime, tz_name: str) -> tuple[datetime, str, int]:
    init_off, init_abbr, transitions, keys = _tz_entry_and_keys(tz_name)
    if transitions:
        ts = int(dt_utc.timestamp())
        idx = bisect_right(keys, ts) - 1
        if idx >= 0:
            _, off_min, abbr = transitions[idx]
            offset_min = int(off_min)
            abbr_str = str(abbr)
        else:
            offset_min = init_off
            abbr_str = init_abbr
    else:
        offset_min = init_off
        abbr_str = init_abbr
    tz_obj = timezone(timedelta(minutes=offset_min), name=abbr_str)
    return dt_utc.astimezone(tz_obj), abbr_str, offset_min


def convert_utc_datetime(dt_utc: datetime, tz_name: str) -> tuple[datetime, str, int]:
    """Convert an aware or naive-UTC datetime into ``tz_name``.

    Returns ``(converted_aware_datetime, short_abbr, offset_minutes)``.
    """
    canonical = normalize_timezone(tz_name, default="UTC")
    if dt_utc.tzinfo is None:
        dt_utc = dt_utc.replace(tzinfo=timezone.utc)
    else:
        dt_utc = dt_utc.astimezone(timezone.utc)
    if canonical == "UTC":
        return dt_utc, "UTC", 0
    zi = _resolve_zoneinfo(canonical)
    if zi is not None:
        converted = dt_utc.astimezone(zi)
        offset = converted.utcoffset() or timedelta(0)
        offset_min = int(round(offset.total_seconds() / 60))
        abbr = converted.tzname() or _offset_str(offset_min)
        return converted, abbr, offset_min
    return _lookup_bundled(dt_utc, canonical)


def convert_iso_to_naive_excel(iso_str: str, tz_name: str) -> datetime | None:
    """Parse an ISO timestamp string and return a naive datetime in ``tz_name`` for Excel cells."""
    raw = str(iso_str or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    converted, _, _ = convert_utc_datetime(parsed, tz_name)
    return converted.replace(tzinfo=None)


def excel_date_number_format(tz_name: str = "UTC") -> str:
    """Return UK day-first Excel format for local timezones and ISO format for UTC."""
    canonical = normalize_timezone(tz_name, default="UTC")
    return "yyyy-mm-dd hh:mm:ss.000" if canonical == "UTC" else "dd/mm/yyyy hh:mm:ss.000"


def format_timestamp(iso_str: str, tz_name: str = "UTC") -> str:
    """Format an ISO 8601 timestamp string in ``tz_name`` with abbreviation and offset.

    Non-UTC zones use UK day-first order (``dd/mm/yyyy HH:MM:SS.mmm ABBR (+HH:MM)``).
    """
    raw = str(iso_str or "").strip()
    if not raw:
        return ""
    canonical = normalize_timezone(tz_name, default="UTC")
    if canonical == "UTC":
        return raw
    candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return raw
    converted, abbr, offset_min = convert_utc_datetime(parsed, canonical)
    ms = converted.microsecond // 1000
    stamp = (
        f"{converted.day:02d}/{converted.month:02d}/{converted.year:04d} "
        f"{converted.hour:02d}:{converted.minute:02d}:{converted.second:02d}"
    )
    return f"{stamp}.{ms:03d} {abbr} ({_offset_str(offset_min)})"
