"""Isolated command-line interface for standalone synthetic core.

Supports both::

    python -m puma_canvas.synthetic_core.cli generate|import|inspect ...
    python -I <path>/puma_canvas/synthetic_core/cli.py generate|import|inspect ...

Zero dependencies outside the Python standard library and ``synthetic_core``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

if __package__ in (None, ""):
    _repo_root = Path(__file__).resolve().parents[2]
    if (_repo_root / "puma_canvas" / "synthetic_core" / "__init__.py").is_file():
        _root_str = str(_repo_root)
        if _root_str not in sys.path:
            sys.path.insert(0, _root_str)
    from puma_canvas.synthetic_core.generator import generate_bundle, inspect_bundle
    from puma_canvas.synthetic_core.importers import SUPPORTED_KINDS, import_dataset
    from puma_canvas.synthetic_core.spec import GenerationSpec
else:
    from .generator import generate_bundle, inspect_bundle
    from .importers import SUPPORTED_KINDS, import_dataset
    from .spec import GenerationSpec


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="synthetic_core",
        description="Standalone deterministic synthetic data generator and safe user-data importer.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Generate a deterministic synthetic bundle.")
    p_gen.add_argument("--seed", type=int, default=42, help="Deterministic PRNG seed (default: 42).")
    p_gen.add_argument("--out", required=True, help="Output directory for the generated bundle.")
    p_gen.add_argument("--personas", type=int, default=None, help="Number of fictional personas.")
    p_gen.add_argument("--messages", type=int, default=None, help="Number of conversation messages.")
    p_gen.add_argument("--media", type=int, default=None, help="Number of PNG images to generate.")
    p_gen.add_argument("--audio", type=int, default=None, help="Number of WAV audio fixtures to generate.")
    p_gen.add_argument("--svg", type=int, default=None, help="Number of SVG fixtures to generate.")
    p_gen.add_argument("--documents", type=int, default=None, help="Number of TXT/CSV/JSONL documents.")
    p_gen.add_argument("--calendar-events", type=int, default=None, help="Number of calendar events.")
    p_gen.add_argument("--notes", type=int, default=None, help="Number of note records.")
    p_gen.add_argument("--spec", default=None, help="Optional JSON specification file.")
    p_gen.add_argument("--reference-time", default=None, help="Explicit UTC ISO-8601 anchor time.")
    p_gen.add_argument("--theme", default=None, help="Optional conversation theme.")
    p_gen.add_argument("--watermark", default=None, help="Optional visible watermark marker text.")

    p_imp = sub.add_parser("import", help="Import user-supplied data tagged content_origin='user_supplied'.")
    p_imp.add_argument("--input", required=True, help="Path to user-supplied file or directory.")
    p_imp.add_argument("--out", required=True, help="Output directory for the normalised import bundle.")
    p_imp.add_argument(
        "--kind",
        choices=list(SUPPORTED_KINDS),
        default="auto",
        help="Input format (default: auto).",
    )
    p_imp.add_argument(
        "--copy-files",
        action="store_true",
        help="Safely copy source file(s) into imported_files/ inside --out.",
    )
    p_imp.add_argument(
        "--allowed-root",
        default=None,
        help="Optional directory root constraining input resolution.",
    )

    p_ins = sub.add_parser("inspect", help="Inspect a bundle manifest and optionally verify SHA-256 digests.")
    p_ins.add_argument("target", help="Bundle directory or manifest.json path.")
    p_ins.add_argument(
        "--verify-hashes",
        action="store_true",
        help="Verify byte size and SHA-256 of every file referenced by the manifest.",
    )
    return parser


def _print_json(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "generate":
            spec_data: dict[str, Any] = {}
            if args.spec:
                spec_path = Path(args.spec).resolve()
                spec_data = json.loads(spec_path.read_text(encoding="utf-8-sig"))
                if not isinstance(spec_data, dict):
                    raise ValueError("Specification JSON file must contain an object.")
            spec_data["seed"] = args.seed
            overrides = {
                "persona_count": args.personas,
                "message_count": args.messages,
                "media_count": args.media,
                "audio_count": args.audio,
                "svg_count": args.svg,
                "document_count": args.documents,
                "calendar_event_count": args.calendar_events,
                "note_count": args.notes,
                "reference_time_utc": args.reference_time,
                "theme": args.theme,
                "watermark_text": args.watermark,
            }
            for key, value in overrides.items():
                if value is not None:
                    spec_data[key] = value
            spec = GenerationSpec.from_dict(spec_data)
            result = generate_bundle(spec, args.out)
            _print_json(
                {
                    "ok": True,
                    "command": "generate",
                    "output_dir": result["output_dir"],
                    "manifest_path": result["manifest_path"],
                    "manifest_sha256": result["manifest_sha256"],
                    "spec_sha256": result["spec_sha256"],
                    "content_digest_sha256": result["content_digest_sha256"],
                    "content_origin": spec.content_origin,
                    "seed": spec.seed,
                    "summary_counts": result["summary_counts"],
                }
            )
            return 0

        if args.command == "import":
            dataset = import_dataset(
                args.input,
                args.out,
                kind=args.kind,
                copy_files=args.copy_files,
                allowed_root=args.allowed_root,
            )
            _print_json(
                {
                    "ok": True,
                    "command": "import",
                    "output_dir": dataset.output_dir,
                    "detected_kind": dataset.detected_kind,
                    "content_origin": dataset.content_origin,
                    "imported_item_count": len(dataset.imported_items),
                    "suggested_action_count": len(dataset.suggested_actions),
                    "source_file_count": len(dataset.files),
                    "warning_count": len(dataset.warnings),
                    "warnings": dataset.warnings,
                }
            )
            return 0

        if args.command == "inspect":
            report = inspect_bundle(args.target, verify_hashes=bool(args.verify_hashes))
            _print_json(report)
            return 0 if report["ok"] else 1

        raise ValueError(f"Unknown command: {args.command!r}")
    except (ValueError, FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        sys.stderr.write(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False) + "\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
