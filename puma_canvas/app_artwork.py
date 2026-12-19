"""Serve only the reviewed original artwork. No publisher assets or uploaded SVGs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

# Fingerprint of the reviewed private original-symbol pack. Never infer permission from filenames.
REGISTRY_SHA256 = "68f0abfa729d2ef6024fe36bce3a98c12b2d7f182551e0ab5477322e0122dc7a"
GEAR_SHA256 = "962556b28ad841768be3a61809fa17d1b29da360077d5d114d963a7f66b20897"


def read_asset(root: Path, name: str) -> tuple[bytes, str] | None:
    if '/' in name or '\\' in name or name in ('', '.', '..'):
        return None
    try:
        raw = (root / 'registry.json').read_bytes()
        if hashlib.sha256(raw).hexdigest() != REGISTRY_SHA256:
            return None
        if name == 'registry.json':
            return raw, 'application/json; charset=utf-8'
        if name == 'android_settings.png':
            digest, mime = GEAR_SHA256, 'image/png'
        else:
            match = next((entry for entry in json.loads(raw)['packages'].values()
                          if entry['file'] == name), None)
            if match is None:
                return None
            digest, mime = match['sha256_svg'], 'image/svg+xml'
        data = (root / name).read_bytes()
        # Verify the same bytes that will be served, not a prior observation.
        return (data, mime) if hashlib.sha256(data).hexdigest() == digest else None
    except (OSError, KeyError, ValueError, TypeError):
        return None
