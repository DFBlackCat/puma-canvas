"""Allow ``python -m puma_canvas.synthetic_core`` CLI invocation."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
