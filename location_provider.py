"""Configurable map tile & geocoding backend proxy with offline/manual fallback and policy controls."""

from __future__ import annotations

import copy
import json
import math
import os
import threading
import time
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

import workbench as wb

USER_AGENT = "PUMA-Script-Creator/1.0 (https://github.com/NetherlandsForensicInstitute/puma; forensic-workbench)"
DEFAULT_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
DEFAULT_GEOCODER_URL = "https://nominatim.openstreetmap.org"
DEFAULT_ATTRIBUTION = "© OpenStreetMap contributors"
DEFAULT_POLICY_NOTICE = (
    "Maps & geocoding via configured OpenStreetMap-compatible provider. "
    "Respect provider rate limits (≤1 req/s geocoding); manual entry works offline."
)

_LOCK = threading.Lock()
_LAST_GEO_TS = 0.0
_GEO_CACHE: dict[tuple[str, str], tuple[float, Any]] = {}
_TILE_CACHE: dict[tuple[str, int, int, int], tuple[float, bytes]] = {}
_CACHE_TTL_S = 600.0
_MAX_GEO_CACHE = 256
_MAX_TILE_CACHE = 256


def _validate_http_url(url: str) -> str:
    s = (url or "").strip()
    if not s:
        return ""
    u = urlsplit(s)
    if u.scheme not in {"http", "https"} or not u.hostname:
        raise ValueError(f"Location provider URL must use http or https: {url!r}")
    return s


def _config_file() -> Path:
    return wb.DATA / "location_provider.json"


def get_location_config() -> dict[str, Any]:
    """Return active map & geocoding provider settings (without mutating external state)."""
    force_offline = os.environ.get("PUMA_MAP_OFFLINE", "").strip().lower() in {"1", "true", "yes"}
    cfg: dict[str, Any] = {
        "provider_id": os.environ.get("PUMA_MAP_PROVIDER", "openstreetmap").strip() or "openstreetmap",
        "provider_name": "OpenStreetMap / Nominatim",
        "tile_url": os.environ.get("PUMA_MAP_TILE_URL", DEFAULT_TILE_URL).strip() or DEFAULT_TILE_URL,
        "geocoder_url": os.environ.get("PUMA_GEOCODER_URL", DEFAULT_GEOCODER_URL).strip() or DEFAULT_GEOCODER_URL,
        "attribution": os.environ.get("PUMA_MAP_ATTRIBUTION", DEFAULT_ATTRIBUTION).strip() or DEFAULT_ATTRIBUTION,
        "policy_notice": DEFAULT_POLICY_NOTICE,
        "offline": False,
        "max_zoom": 19,
        "default_center": [52.0907, 5.1214],
        "default_zoom": 6,
    }
    p = _config_file()
    if p.is_file():
        try:
            saved = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for key in ("provider_id", "provider_name", "tile_url", "geocoder_url", "attribution", "policy_notice", "offline", "max_zoom"):
                    if key in saved and saved[key] not in (None, ""):
                        cfg[key] = saved[key]
        except (OSError, json.JSONDecodeError):
            pass
    if force_offline:
        cfg["offline"] = True
    return {
        **cfg,
        "proxy_tile_url": "/api/pickers/location/tile/{z}/{x}/{y}.png",
        "geocoding_enabled": not bool(cfg["offline"]) and bool(cfg["geocoder_url"]),
        "tiles_enabled": not bool(cfg["offline"]) and bool(cfg["tile_url"]),
    }


def save_location_config(updates: dict[str, Any]) -> dict[str, Any]:
    """Persist custom map/geocoder provider settings inside the isolated workbench DATA directory."""
    cur = get_location_config()
    tile_url = _validate_http_url(str(updates.get("tile_url", cur["tile_url"])))
    geo_url = _validate_http_url(str(updates.get("geocoder_url", cur["geocoder_url"])))
    payload = {
        "provider_id": str(updates.get("provider_id", cur["provider_id"]) or "custom")[:64],
        "provider_name": str(updates.get("provider_name", cur["provider_name"]) or "Custom Map Provider")[:120],
        "tile_url": tile_url,
        "geocoder_url": geo_url.rstrip("/"),
        "attribution": str(updates.get("attribution", cur["attribution"]) or DEFAULT_ATTRIBUTION)[:240],
        "policy_notice": str(updates.get("policy_notice", cur["policy_notice"]) or DEFAULT_POLICY_NOTICE)[:300],
        "offline": bool(updates.get("offline", cur["offline"])),
        "max_zoom": max(1, min(20, int(updates.get("max_zoom", cur["max_zoom"]) or 19))),
    }
    p = _config_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    clear_cache()
    return get_location_config()


def clear_cache() -> None:
    """Clear cached geocoding and tile responses."""
    with _LOCK:
        _GEO_CACHE.clear()
        _TILE_CACHE.clear()


def _http_get_bytes(url: str, *, accept: str = "application/json", timeout: float = 5.0) -> bytes:
    _validate_http_url(url)
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _throttle_geocode() -> None:
    global _LAST_GEO_TS
    with _LOCK:
        now = time.monotonic()
        wait = 1.02 - (now - _LAST_GEO_TS)
        if wait > 0:
            time.sleep(min(wait, 1.05))
        _LAST_GEO_TS = time.monotonic()


def _format_place_record(item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        lat = round(float(item["lat"]), 6)
        lon = round(float(item["lon"]), 6)
    except (KeyError, TypeError, ValueError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        return None

    display = str(item.get("display_name") or "").strip()
    addr = item.get("address") if isinstance(item.get("address"), dict) else {}
    short_title = str(
        item.get("name")
        or item.get("title")
        or addr.get("amenity")
        or addr.get("tourism")
        or addr.get("building")
        or (display.split(",")[0].strip() if display else "")
        or f"{lat}, {lon}"
    ).strip()

    street_parts = [
        " ".join(x for x in (addr.get("road"), addr.get("house_number")) if x).strip(),
        addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or "",
        addr.get("country") or "",
    ]
    formatted_address = ", ".join(p for p in street_parts if p) or display or short_title
    return {
        "title": short_title,
        "display_name": display or formatted_address,
        "address": formatted_address,
        "lat": lat,
        "lon": lon,
        "coordinates_text": f"{lat:.5f}, {lon:.5f}",
        "category": str(item.get("type") or item.get("class") or ""),
    }


def search_places(query: str, limit: int = 6) -> dict[str, Any]:
    """Query configured Nominatim/compatible geocoder; fail gracefully into manual fallback when offline."""
    q = (query or "").strip()
    cfg = get_location_config()
    if not q:
        return {"available": cfg["geocoding_enabled"], "fallback": not cfg["geocoding_enabled"], "results": [], "attribution": cfg["attribution"]}
    if cfg["offline"] or not cfg["geocoder_url"]:
        return {
            "available": False,
            "fallback": True,
            "results": [],
            "attribution": cfg["attribution"],
            "reason": "External location lookup is disabled (offline mode). Enter a place name, address, or drop a pin manually.",
        }

    lim = max(1, min(10, int(limit or 6)))
    cache_key = (cfg["geocoder_url"], f"search:{q.lower()}:{lim}")
    now = time.monotonic()
    with _LOCK:
        hit = _GEO_CACHE.get(cache_key)
        if hit and now - hit[0] < _CACHE_TTL_S:
            return copy.deepcopy(hit[1])

    try:
        base = cfg["geocoder_url"].rstrip("/")
        qs = urlencode({"q": q, "format": "jsonv2", "addressdetails": "1", "limit": str(lim)})
        _throttle_geocode()
        raw = json.loads(_http_get_bytes(f"{base}/search?{qs}", timeout=6.0).decode("utf-8"))
        results = [rec for item in (raw if isinstance(raw, list) else []) if (rec := _format_place_record(item))]
        payload = {
            "available": True,
            "fallback": False,
            "results": results,
            "attribution": cfg["attribution"],
            "provider_id": cfg["provider_id"],
        }
        with _LOCK:
            if cache_key not in _GEO_CACHE and len(_GEO_CACHE) >= _MAX_GEO_CACHE:
                _GEO_CACHE.pop(next(iter(_GEO_CACHE)))
            _GEO_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(payload))
        return payload
    except (URLError, OSError, ValueError, json.JSONDecodeError) as exc:
        return {
            "available": False,
            "fallback": True,
            "results": [],
            "attribution": cfg["attribution"],
            "reason": f"Geocoding service unreachable ({exc}). Enter place name, address, or coordinates manually.",
        }


def reverse_geocode(lat: float, lon: float) -> dict[str, Any]:
    """Reverse-geocode a pinned coordinate into place name + address when service is available."""
    if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError("Coordinates must be finite latitude (-90..90) and longitude (-180..180).")
    rlat, rlon = round(float(lat), 5), round(float(lon), 5)
    coord_text = f"{rlat:.5f}, {rlon:.5f}"
    cfg = get_location_config()
    if cfg["offline"] or not cfg["geocoder_url"]:
        return {
            "available": False,
            "fallback": True,
            "lat": rlat,
            "lon": rlon,
            "coordinates_text": coord_text,
            "title": coord_text,
            "address": "",
            "display_name": "",
            "attribution": cfg["attribution"],
            "reason": "Offline mode: using exact pinned coordinates (enter a street address manually if needed).",
        }

    cache_key = (cfg["geocoder_url"], f"rev:{rlat:.5f},{rlon:.5f}")
    now = time.monotonic()
    with _LOCK:
        hit = _GEO_CACHE.get(cache_key)
        if hit and now - hit[0] < _CACHE_TTL_S:
            return copy.deepcopy(hit[1])

    try:
        base = cfg["geocoder_url"].rstrip("/")
        qs = urlencode({"lat": str(rlat), "lon": str(rlon), "format": "jsonv2", "addressdetails": "1"})
        _throttle_geocode()
        raw = json.loads(_http_get_bytes(f"{base}/reverse?{qs}", timeout=5.0).decode("utf-8"))
        rec = _format_place_record(raw) if isinstance(raw, dict) else None
        payload = {
            "available": True,
            "fallback": False,
            "lat": rlat,
            "lon": rlon,
            "coordinates_text": coord_text,
            "title": rec["title"] if rec else coord_text,
            "address": rec["address"] if rec else "",
            "display_name": rec["display_name"] if rec else "",
            "attribution": cfg["attribution"],
        }
        with _LOCK:
            if cache_key not in _GEO_CACHE and len(_GEO_CACHE) >= _MAX_GEO_CACHE:
                _GEO_CACHE.pop(next(iter(_GEO_CACHE)))
            _GEO_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(payload))
        return payload
    except (URLError, OSError, ValueError, json.JSONDecodeError):
        return {
            "available": False,
            "fallback": True,
            "lat": rlat,
            "lon": rlon,
            "coordinates_text": coord_text,
            "title": coord_text,
            "address": "",
            "display_name": "",
            "attribution": cfg["attribution"],
            "reason": "Reverse geocoding unavailable; coordinates retained.",
        }


def fetch_tile(z: int, x: int, y: int) -> bytes | None:
    """Fetch a map tile through the configured provider URL; returns None smoothly if disabled or offline."""
    cfg = get_location_config()
    if cfg["offline"] or not cfg["tile_url"]:
        return None
    if z < 0 or z > int(cfg["max_zoom"]) or x < 0 or y < 0 or x >= (1 << z) or y >= (1 << z):
        return None
    ck = (cfg["tile_url"], z, x, y)
    now = time.monotonic()
    with _LOCK:
        hit = _TILE_CACHE.get(ck)
        if hit and now - hit[0] < _CACHE_TTL_S:
            return hit[1]
    url = cfg["tile_url"].format(z=z, x=x, y=y)
    try:
        data = _http_get_bytes(url, accept="image/png,image/*,*/*", timeout=4.0)
        with _LOCK:
            if len(_TILE_CACHE) >= _MAX_TILE_CACHE:
                _TILE_CACHE.pop(next(iter(_TILE_CACHE)))
            _TILE_CACHE[ck] = (time.monotonic(), data)
        return data
    except (URLError, OSError, ValueError):
        return None
