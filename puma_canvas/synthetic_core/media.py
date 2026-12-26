"""Pure standard-library deterministic media and document generators.

Generates valid PNG, BMP, PCM WAV, SVG, TXT, CSV, and JSONL fixtures with zero
external package requirements, optional visible watermark/nonce markers, and
exact SHA-256, byte-size, MIME type, and dimensional or duration metadata.
"""

from __future__ import annotations

import binascii
import csv
import html
import io
import math
import struct
import zlib
from typing import Any, Sequence

from .spec import (
    CORE_VERSION,
    DEFAULT_REFERENCE_TIME_UTC,
    OPENLY_SYNTHETIC_TAG,
    canonical_compact_json_bytes,
    derive_rng,
    sha256_bytes,
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

_GLYPHS_5X7: dict[str, tuple[str, ...]] = {
    "A": ("01110", "10001", "10001", "11111", "10001", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01111", "10000", "10000", "10000", "10000", "10000", "01111"),
    "D": ("11110", "10001", "10001", "10001", "10001", "10001", "11110"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
    "G": ("01111", "10000", "10000", "10111", "10001", "10001", "01110"),
    "H": ("10001", "10001", "10001", "11111", "10001", "10001", "10001"),
    "I": ("11111", "00100", "00100", "00100", "00100", "00100", "11111"),
    "J": ("00111", "00010", "00010", "00010", "10010", "10010", "01100"),
    "K": ("10001", "10010", "10100", "11000", "10100", "10010", "10001"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "Q": ("01110", "10001", "10001", "10001", "10101", "10010", "01101"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "U": ("10001", "10001", "10001", "10001", "10001", "10001", "01110"),
    "V": ("10001", "10001", "10001", "10001", "10001", "01010", "00100"),
    "W": ("10001", "10001", "10001", "10101", "10101", "11011", "10001"),
    "X": ("10001", "10001", "01010", "00100", "01010", "10001", "10001"),
    "Y": ("10001", "10001", "01010", "00100", "00100", "00100", "00100"),
    "Z": ("11111", "00001", "00010", "00100", "01000", "10000", "11111"),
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
    "-": ("00000", "00000", "00000", "11111", "00000", "00000", "00000"),
    "_": ("00000", "00000", "00000", "00000", "00000", "00000", "11111"),
    ":": ("00000", "00100", "00100", "00000", "00100", "00100", "00000"),
    ".": ("00000", "00000", "00000", "00000", "00000", "01100", "01100"),
    "/": ("00001", "00010", "00010", "00100", "01000", "01000", "10000"),
    " ": ("00000", "00000", "00000", "00000", "00000", "00000", "00000"),
}


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = binascii.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _png_text_chunk(keyword: str, value: str) -> bytes:
    key_bytes = keyword.encode("latin-1", errors="replace")
    val_bytes = value.encode("latin-1", errors="replace")
    return _png_chunk(b"tEXt", key_bytes + b"\x00" + val_bytes)


def _riff_chunk(fourcc: bytes, payload: bytes) -> bytes:
    pad = b"\x00" if len(payload) % 2 else b""
    return fourcc + struct.pack("<I", len(payload)) + payload + pad


def _riff_list(list_type: bytes, chunks: Sequence[bytes]) -> bytes:
    return _riff_chunk(b"LIST", list_type + b"".join(chunks))


def _draw_pixel(
    buf: bytearray, width: int, height: int, x: int, y: int, rgb: tuple[int, int, int]
) -> None:
    if 0 <= x < width and 0 <= y < height:
        pos = (y * width + x) * 3
        buf[pos] = rgb[0]
        buf[pos + 1] = rgb[1]
        buf[pos + 2] = rgb[2]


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
        if cursor_x >= width - 4:
            break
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


def _render_rgb_canvas(
    seed: int,
    index: int,
    width: int,
    height: int,
    watermark_text: str,
    nonce: str,
) -> tuple[bytes, tuple[int, int, int], tuple[int, int, int]]:
    rng = derive_rng(seed, f"synthetic_core_media:{index}")
    primary = (rng.randint(24, 96), rng.randint(76, 156), rng.randint(128, 212))
    accent = (rng.randint(182, 236), rng.randint(108, 178), rng.randint(42, 112))
    ink = (20, 30, 44)
    header_h = min(max(18, height // 5), 28)
    footer_h = min(max(14, height // 6), 22)
    border = 3

    buf = bytearray(width * height * 3)
    w_denom = max(width - 1, 1)
    h_denom = max(height - 1, 1)
    for y in range(height):
        y_frac = y / h_denom
        for x in range(width):
            if x < border or x >= width - border or y < border or y >= height - border or y < header_h:
                rgb = primary
            elif y >= height - footer_h:
                rgb = accent if ((x + y) // 8) % 2 == 0 else primary
            else:
                x_frac = x / w_denom
                base_r = int(218 + 26 * x_frac - 18 * y_frac)
                base_g = int(226 + 20 * (1.0 - x_frac) - 16 * y_frac)
                base_b = int(234 + 14 * y_frac)
                if (x // 16 + y // 16) % 2 == 0:
                    rgb = (max(0, min(255, base_r)), max(0, min(255, base_g)), max(0, min(255, base_b)))
                else:
                    rgb = (
                        max(0, min(255, base_r - 12)),
                        max(0, min(255, base_g - 12)),
                        max(0, min(255, base_b - 10)),
                    )
            pos = (y * width + x) * 3
            buf[pos] = rgb[0]
            buf[pos + 1] = rgb[1]
            buf[pos + 2] = rgb[2]

    header_label = (watermark_text or OPENLY_SYNTHETIC_TAG).replace("_", " ")
    top_scale = 2 if width >= 150 and header_h >= 22 else 1
    _draw_bitmap_label(buf, width, height, header_label, 8, 6, top_scale, (255, 255, 255))

    marker = nonce or f"S{abs(seed) % 10000:04d}-{index:02d}"
    mid_y = max(header_h + 6, (height - footer_h + header_h) // 2 - 7)
    mid_scale = 2 if width >= 140 else 1
    _draw_bitmap_label(buf, width, height, marker, 10, mid_y, mid_scale, ink)

    return bytes(buf), primary, accent


def generate_png(
    seed: int,
    *,
    asset_id: str = "img_01",
    index: int = 1,
    width: int = 160,
    height: int = 120,
    watermark_text: str = OPENLY_SYNTHETIC_TAG,
    nonce: str = "",
    reference_time_utc: str = DEFAULT_REFERENCE_TIME_UTC,
) -> tuple[bytes, dict[str, Any]]:
    """Render a valid 24-bit RGB PNG using only Python stdlib."""
    if not (16 <= width <= 2048 and 16 <= height <= 2048):
        raise ValueError(f"PNG dimensions must be between 16 and 2048, got {width}x{height}")

    rgb_bytes, primary, accent = _render_rgb_canvas(seed, index, width, height, watermark_text, nonce)
    pixel_sha = sha256_bytes(rgb_bytes)
    effective_nonce = nonce or f"s{abs(seed)}-{index:02d}"

    metadata = {
        "Classification": OPENLY_SYNTHETIC_TAG,
        "Generator": f"puma_canvas.synthetic_core/{CORE_VERSION}",
        "Synthetic-Asset-ID": asset_id,
        "Synthetic-Nonce": effective_nonce,
        "Synthetic-Pixel-SHA256": pixel_sha,
        "Synthetic-Reference-Time": reference_time_utc,
        "Synthetic-Seed": str(seed),
        "Synthetic-Watermark": watermark_text or OPENLY_SYNTHETIC_TAG,
    }

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw_scanlines = bytearray()
    stride = width * 3
    for y in range(height):
        raw_scanlines.append(0)
        start = y * stride
        raw_scanlines.extend(rgb_bytes[start : start + stride])
    compressed = zlib.compress(bytes(raw_scanlines), level=9)

    chunks = [PNG_SIGNATURE, _png_chunk(b"IHDR", ihdr)]
    for key in sorted(metadata):
        chunks.append(_png_text_chunk(key, metadata[key]))
    chunks.append(_png_chunk(b"IDAT", compressed))
    chunks.append(_png_chunk(b"IEND", b""))
    png_bytes = b"".join(chunks)

    return png_bytes, {
        "asset_id": asset_id,
        "mime_type": "image/png",
        "width": width,
        "height": height,
        "byte_size": len(png_bytes),
        "sha256": sha256_bytes(png_bytes),
        "pixel_sha256": pixel_sha,
        "primary_rgb": list(primary),
        "accent_rgb": list(accent),
        "watermark_text": watermark_text or OPENLY_SYNTHETIC_TAG,
        "nonce": effective_nonce,
        "backend": "stdlib",
    }


def generate_bmp(
    seed: int,
    *,
    asset_id: str = "bmp_01",
    index: int = 1,
    width: int = 64,
    height: int = 48,
    watermark_text: str = OPENLY_SYNTHETIC_TAG,
    nonce: str = "",
) -> tuple[bytes, dict[str, Any]]:
    """Render a valid uncompressed 24-bit Windows BMP using only Python stdlib."""
    if not (16 <= width <= 2048 and 16 <= height <= 2048):
        raise ValueError(f"BMP dimensions must be between 16 and 2048, got {width}x{height}")

    rgb_bytes, primary, accent = _render_rgb_canvas(seed, index, width, height, watermark_text, nonce)
    row_bytes = width * 3
    row_pad = (4 - (row_bytes % 4)) % 4
    pixel_array = bytearray()
    for y in range(height - 1, -1, -1):
        row_start = y * row_bytes
        for x in range(width):
            pos = row_start + x * 3
            pixel_array.extend((rgb_bytes[pos + 2], rgb_bytes[pos + 1], rgb_bytes[pos]))
        if row_pad:
            pixel_array.extend(b"\x00" * row_pad)

    dib_header = struct.pack(
        "<IiiHHIIiiII",
        40,
        width,
        height,
        1,
        24,
        0,
        len(pixel_array),
        2835,
        2835,
        0,
        0,
    )
    pixel_offset = 14 + len(dib_header)
    file_size = pixel_offset + len(pixel_array)
    file_header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, pixel_offset)
    bmp_bytes = file_header + dib_header + bytes(pixel_array)

    return bmp_bytes, {
        "asset_id": asset_id,
        "mime_type": "image/bmp",
        "width": width,
        "height": height,
        "byte_size": len(bmp_bytes),
        "sha256": sha256_bytes(bmp_bytes),
        "pixel_sha256": sha256_bytes(rgb_bytes),
        "primary_rgb": list(primary),
        "accent_rgb": list(accent),
        "watermark_text": watermark_text or OPENLY_SYNTHETIC_TAG,
        "nonce": nonce or f"s{abs(seed)}-{index:02d}",
        "backend": "stdlib",
    }


def generate_wav(
    seed: int,
    *,
    asset_id: str = "audio_01",
    index: int = 1,
    duration_ms: int = 750,
    sample_rate: int = 8000,
    channels: int = 1,
    watermark_text: str = OPENLY_SYNTHETIC_TAG,
    nonce: str = "",
    reference_time_utc: str = DEFAULT_REFERENCE_TIME_UTC,
) -> tuple[bytes, dict[str, Any]]:
    """Render a valid uncompressed 16-bit PCM RIFF/WAVE pulse-tone fixture."""
    if not (50 <= duration_ms <= 30000):
        raise ValueError(f"WAV duration_ms must be between 50 and 30000, got {duration_ms}")
    if not (4000 <= sample_rate <= 48000):
        raise ValueError(f"WAV sample_rate must be between 4000 and 48000, got {sample_rate}")
    if channels not in (1, 2):
        raise ValueError(f"WAV channels must be 1 or 2, got {channels}")

    rng = derive_rng(seed, f"synthetic_core_audio:{index}")
    base_freq = rng.choice((392.0, 440.0, 493.88, 523.25, 587.33, 659.25))
    harmonic_freq = base_freq * 1.25
    frame_count = max(1, int(round(sample_rate * (duration_ms / 1000.0))))
    actual_duration_ms = int(round((frame_count * 1000.0) / sample_rate))
    fade_frames = max(1, min(frame_count // 12, int(sample_rate * 0.015)))
    effective_nonce = nonce or f"s{abs(seed)}-a{index:02d}"

    pcm = bytearray()
    for frame in range(frame_count):
        t = frame / sample_rate
        # Two-step deterministic pulse tone so fixtures are audibly distinct.
        pulse_window = (t * 4.0) % 1.0
        pulse_gain = 1.0 if pulse_window < 0.65 else 0.18
        freq = base_freq if (int(t * 2.0) % 2 == 0) else harmonic_freq
        env = pulse_gain
        if frame < fade_frames:
            env *= frame / fade_frames
        elif frame >= frame_count - fade_frames:
            env *= (frame_count - 1 - frame) / fade_frames
        sample_val = int(round(14000.0 * env * math.sin(2.0 * math.pi * freq * t)))
        sample_val = max(-32767, min(32767, sample_val))
        packed = struct.pack("<h", sample_val)
        for _ in range(channels):
            pcm.extend(packed)

    bits_per_sample = 16
    block_align = channels * (bits_per_sample // 8)
    byte_rate = sample_rate * block_align
    fmt_payload = struct.pack(
        "<HHIIHH",
        1,  # PCM uncompressed
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
    )
    comment = (
        f"{watermark_text or OPENLY_SYNTHETIC_TAG} seed={seed} asset={asset_id} "
        f"nonce={effective_nonce} time={reference_time_utc} - synthetic tone fixture"
    ).encode("ascii", errors="replace") + b"\x00"
    info_list = _riff_list(b"INFO", [_riff_chunk(b"ICMT", comment)])

    wave_body = (
        b"WAVE"
        + _riff_chunk(b"fmt ", fmt_payload)
        + _riff_chunk(b"data", bytes(pcm))
        + info_list
    )
    wav_bytes = b"RIFF" + struct.pack("<I", len(wave_body)) + wave_body

    return wav_bytes, {
        "asset_id": asset_id,
        "mime_type": "audio/wav",
        "duration_ms": actual_duration_ms,
        "sample_rate": sample_rate,
        "channels": channels,
        "bits_per_sample": bits_per_sample,
        "frame_count": frame_count,
        "frequency_hz": base_freq,
        "byte_size": len(wav_bytes),
        "sha256": sha256_bytes(wav_bytes),
        "watermark_text": watermark_text or OPENLY_SYNTHETIC_TAG,
        "nonce": effective_nonce,
        "backend": "stdlib",
    }


def generate_svg(
    seed: int,
    *,
    asset_id: str = "vec_01",
    index: int = 1,
    width: int = 320,
    height: int = 180,
    title: str = "Synthetic Test Fixture",
    watermark_text: str = OPENLY_SYNTHETIC_TAG,
    nonce: str = "",
    reference_time_utc: str = DEFAULT_REFERENCE_TIME_UTC,
) -> tuple[bytes, dict[str, Any]]:
    """Render a deterministic UTF-8 SVG graphic with visible watermark and metadata."""
    if not (32 <= width <= 4096 and 32 <= height <= 4096):
        raise ValueError(f"SVG dimensions must be between 32 and 4096, got {width}x{height}")

    rng = derive_rng(seed, f"synthetic_core_svg:{index}")
    c1 = f"rgb({rng.randint(24, 92)},{rng.randint(72, 148)},{rng.randint(132, 214)})"
    c2 = f"rgb({rng.randint(18, 70)},{rng.randint(120, 180)},{rng.randint(140, 200)})"
    accent = f"rgb({rng.randint(190, 240)},{rng.randint(112, 174)},{rng.randint(44, 108)})"
    effective_nonce = nonce or f"s{abs(seed)}-v{index:02d}"
    watermark = watermark_text or OPENLY_SYNTHETIC_TAG

    circles: list[str] = []
    for circle_idx in range(4):
        cx = rng.randint(40, max(41, width - 40))
        cy = rng.randint(52, max(53, height - 38))
        radius = rng.randint(10, max(11, min(width, height) // 5))
        fill = accent if circle_idx % 2 == 0 else "#ffffff"
        opacity = f"{0.16 + 0.08 * circle_idx:.2f}"
        circles.append(
            f'  <circle cx="{cx}" cy="{cy}" r="{radius}" fill="{fill}" fill-opacity="{opacity}" />'
        )

    esc = html.escape
    svg_text = "\n".join(
        [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
            f'viewBox="0 0 {width} {height}" role="img" aria-label="{esc(title)}">',
            f"  <title>{esc(title)} ({esc(effective_nonce)})</title>",
            "  <metadata>",
            f"    classification={esc(OPENLY_SYNTHETIC_TAG)} seed={seed} asset_id={esc(asset_id)} "
            f"nonce={esc(effective_nonce)} reference_time_utc={esc(reference_time_utc)}",
            "  </metadata>",
            "  <defs>",
            '    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">',
            f'      <stop offset="0%" stop-color="{c1}" />',
            f'      <stop offset="100%" stop-color="{c2}" />',
            "    </linearGradient>",
            "  </defs>",
            f'  <rect width="{width}" height="{height}" fill="url(#bg)" rx="8" />',
            *circles,
            f'  <rect x="0" y="0" width="{width}" height="30" fill="#102030" fill-opacity="0.82" />',
            f'  <text x="12" y="20" fill="#ffffff" font-family="sans-serif" font-size="12" font-weight="700">'
            f"{esc(watermark)}</text>",
            f'  <text x="{width // 2}" y="{height // 2 + 4}" text-anchor="middle" fill="#ffffff" '
            f'font-family="monospace" font-size="15" font-weight="700">{esc(effective_nonce)}</text>',
            f'  <text x="{width // 2}" y="{height - 16}" text-anchor="middle" fill="#f1f5f9" '
            f'font-family="sans-serif" font-size="11">{esc(title)} · seed {seed}</text>',
            "</svg>",
            "",
        ]
    )
    svg_bytes = svg_text.encode("utf-8")

    return svg_bytes, {
        "asset_id": asset_id,
        "mime_type": "image/svg+xml",
        "width": width,
        "height": height,
        "byte_size": len(svg_bytes),
        "sha256": sha256_bytes(svg_bytes),
        "watermark_text": watermark,
        "nonce": effective_nonce,
        "backend": "stdlib",
    }


def generate_text_document(
    title: str,
    lines: Sequence[str],
    *,
    seed: int,
    doc_id: str = "doc_01",
    watermark_text: str = OPENLY_SYNTHETIC_TAG,
    nonce: str = "",
    reference_time_utc: str = DEFAULT_REFERENCE_TIME_UTC,
) -> tuple[bytes, dict[str, Any]]:
    """Render a deterministic UTF-8 plain-text document with synthetic header."""
    body_text = "\n".join([title, "=" * min(len(title), 72), "", *lines]) + "\n"
    body_sha = sha256_bytes(body_text.encode("utf-8"))
    effective_nonce = nonce or f"s{abs(seed)}-{doc_id}"
    header = "\n".join(
        [
            f"classification: {OPENLY_SYNTHETIC_TAG}",
            f"watermark: {watermark_text or OPENLY_SYNTHETIC_TAG}",
            "content_origin: generated",
            f"generator: puma_canvas.synthetic_core/{CORE_VERSION}",
            f"doc_id: {doc_id}",
            f"seed: {seed}",
            f"nonce: {effective_nonce}",
            f"reference_time_utc: {reference_time_utc}",
            f"body_sha256: {body_sha}",
            "---",
        ]
    )
    raw = (header + "\n" + body_text).encode("utf-8")
    return raw, {
        "asset_id": doc_id,
        "mime_type": "text/plain; charset=utf-8",
        "byte_size": len(raw),
        "sha256": sha256_bytes(raw),
        "body_sha256": body_sha,
        "watermark_text": watermark_text or OPENLY_SYNTHETIC_TAG,
        "nonce": effective_nonce,
        "backend": "stdlib",
    }


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _neutralize_csv_cell(value: Any) -> Any:
    if isinstance(value, str) and value and value[0] in _CSV_FORMULA_PREFIXES:
        return "'" + value
    return value


def generate_csv_document(
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    doc_id: str = "csv_01",
) -> tuple[bytes, dict[str, Any]]:
    """Render a deterministic UTF-8 CSV document using LF line endings."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow([_neutralize_csv_cell(h) for h in headers])
    for row in rows:
        writer.writerow([_neutralize_csv_cell(v) for v in row])
    raw = buf.getvalue().encode("utf-8")
    return raw, {
        "asset_id": doc_id,
        "mime_type": "text/csv; charset=utf-8",
        "row_count": len(rows),
        "column_count": len(headers),
        "byte_size": len(raw),
        "sha256": sha256_bytes(raw),
        "backend": "stdlib",
    }


def generate_jsonl_document(
    records: Sequence[dict[str, Any]],
    *,
    doc_id: str = "jsonl_01",
) -> tuple[bytes, dict[str, Any]]:
    """Render a deterministic UTF-8 JSON Lines document."""
    lines = [canonical_compact_json_bytes(record) for record in records]
    raw = b"\n".join(lines) + (b"\n" if lines else b"")
    return raw, {
        "asset_id": doc_id,
        "mime_type": "application/x-ndjson; charset=utf-8",
        "record_count": len(records),
        "byte_size": len(raw),
        "sha256": sha256_bytes(raw),
        "backend": "stdlib",
    }
