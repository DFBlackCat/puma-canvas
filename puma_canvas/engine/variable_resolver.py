"""Seed and bound-context interpolation for the Canvas scenario compiler."""

import random
from typing import Any

import action_catalog


def _resolve_seeded_value(raw: Any, rng: random.Random, bindings: dict[str, str], seq: int, *,
                          strict: bool = False, trace: dict[str, dict] | None = None) -> Any:
    if not isinstance(raw, str):
        return raw
    out = raw
    seed_tokens = {
        "seed": lambda: str(rng.randint(1000, 999999)),
        "seq": lambda: str(seq),
        "rand_int": lambda: str(rng.randint(1, 10000)),
        "rand_text": lambda: f"{rng.choice(['alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'forensic', 'truth'])}-{rng.randint(10, 99)}",
    }
    for tok, gen_fn in seed_tokens.items():
        needle = f"{{{{{tok}}}}}"
        if needle in out:
            val = gen_fn()
            out = out.replace(needle, val)
            if trace is not None:
                trace[tok] = {"source": "seed", "value": val}
    if action_catalog.contains_template_var(out):
        used_keys = [k for k in action_catalog.extract_template_vars(out)]
        try:
            out = action_catalog.resolve_bindings(out, bindings)
        except ValueError:
            if strict:
                raise
        else:
            if trace is not None:
                for k in used_keys:
                    if k in bindings:
                        parsed = action_catalog.parse_node_output_var(k)
                        if parsed:
                            trace[k] = {
                                "source": "upstream_output",
                                "source_node_id": parsed["source_node_id"],
                                "source_field": parsed["field"],
                                "value": str(bindings[k]),
                            }
                        else:
                            trace[k] = {"source": "context", "value": str(bindings[k])}
    return out
