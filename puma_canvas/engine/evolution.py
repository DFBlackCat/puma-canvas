"""Existing seeded authoring helpers, with no execution authority."""

import copy
import json
import random
import uuid

import action_catalog
import workbench as wb
from .models import normalize_scenario
from .validator import _topological_waves


def _sample_inputs(act_def: dict, rng: random.Random) -> dict[str, str]:
    words = ["forensic", "synthetic", "alpha", "evidence", "check", "timeline"]
    out = {}
    for f in act_def.get("fields", []):
        if not f["required"]:
            continue
        k = f["kind"]
        if k == "url":
            out[f["name"]] = f"https://example.test/{rng.choice(words)}/{rng.randint(1, 99)}"
        elif k == "boolean":
            out[f["name"]] = rng.choice(["true", "false"])
        elif k == "integer":
            out[f["name"]] = str(rng.randint(1, 5))
        elif k == "number":
            out[f["name"]] = str(round(rng.uniform(1.0, 5.0), 1))
        elif k == "json":
            out[f["name"]] = json.dumps([f"{rng.choice(words)}-{rng.randint(1, 9)}"])
        else:
            out[f["name"]] = f"PUMA-{rng.choice(words)}-{rng.randint(100, 999)}"
    return out


def generate_seeded_scenario(app_ids: list[str], device_ids: list[str], seed: int = 1, length: int = 3) -> dict:
    """Synthesize a valid reproducible scenario graph from real local PUMA action definitions."""
    defs = action_catalog.definitions(wb.RESEARCH)
    rng = random.Random(seed)
    chosen_apps = [aid for aid in app_ids if aid in defs] or sorted(defs)[:1]
    devs = device_ids or [""]
    nodes, edges = [], []
    for idx in range(1, max(1, min(12, length)) + 1):
        aid = rng.choice(chosen_apps)
        app_def = defs[aid]
        candidates = [a for a in app_def["actions"] if a.get("kind", "action") == "action"] or app_def["actions"]
        act = rng.choice(candidates)
        nid = f"n-{idx}"
        nodes.append({
            "id": nid, "kind": "action", "app_id": aid, "action_id": act["id"],
            "label": act["label"], "device_id": rng.choice(devs),
            "x": 140 + (idx - 1) * 230, "y": 240,
            "inputs": _sample_inputs(act, rng),
            "session_inputs": {f["name"]: ("false" if f["kind"] == "boolean" else "synthetic-user") for f in app_def.get("session_fields", [])},
        })
        if idx > 1:
            edges.append({"id": f"e-{idx-1}", "from": f"n-{idx-1}", "to": nid, "condition": "always"})
    return normalize_scenario({
        "name": f"Seeded Scenario #{seed}",
        "seed": seed,
        "nodes": nodes,
        "edges": edges,
        "metadata": {"generation": 1, "parent_ids": []},
    })


def mutate_scenario(raw: dict, seed: int | None = None) -> dict:
    """Produce a mutated descendant scenario using verified local PUMA actions."""
    scn = normalize_scenario(copy.deepcopy(raw))
    rng = random.Random(seed if seed is not None else int(scn["seed"]) + 101)
    defs = action_catalog.definitions(wb.RESEARCH)
    scn["id"] = f"scn-{uuid.uuid4().hex[:12]}"
    scn["seed"] = rng.randint(1, 999999)
    gen = int(scn["metadata"].get("generation") or 0) + 1
    scn["metadata"] = {"generation": gen, "parent_ids": [raw.get("id", "")]}
    scn["name"] = f"{scn['name']} (Gen {gen})"[:120]

    op = rng.choice(["insert_action", "mutate_inputs", "toggle_timing"])
    if op == "insert_action" and scn["nodes"]:
        anchor = rng.choice(scn["nodes"])
        app_def = defs.get(anchor["app_id"]) or next(iter(defs.values()))
        candidates = [a for a in app_def["actions"] if a.get("kind", "action") == "action"] or app_def["actions"]
        act = rng.choice(candidates)
        new_id = f"n-{uuid.uuid4().hex[:6]}"
        new_node = {
            "id": new_id, "kind": "action", "app_id": app_def["id"], "action_id": act["id"],
            "label": act["label"], "device_id": anchor["device_id"],
            "x": anchor["x"] + 210, "y": anchor["y"] + rng.choice([-70, 70]),
            "inputs": _sample_inputs(act, rng),
            "session_inputs": {f["name"]: ("false" if f["kind"] == "boolean" else "synthetic-user") for f in app_def.get("session_fields", [])},
        }
        scn["nodes"].append(new_node)
        scn["edges"].append({"id": f"e-{uuid.uuid4().hex[:6]}", "from": anchor["id"], "to": new_id, "condition": "always"})
    elif op == "mutate_inputs" and scn["nodes"]:
        target = rng.choice(scn["nodes"])
        app_def = defs.get(target["app_id"])
        act = next((a for a in (app_def or {}).get("actions", []) if a["id"] == target["action_id"]), None)
        if act:
            target["inputs"] = _sample_inputs(act, rng)
    elif scn["nodes"]:
        target = rng.choice(scn["nodes"])
        target["timing"]["delay_before_ms"] = rng.choice([500, 1000, 2500])

    return normalize_scenario(scn)


def crossover_scenarios(raw_a: dict, raw_b: dict, seed: int = 1) -> dict:
    """Splice prefix subgraph of scenario A with suffix subgraph of scenario B."""
    a = normalize_scenario(raw_a)
    b = normalize_scenario(raw_b)
    rng = random.Random(seed)
    waves_a, _ = _topological_waves(a["nodes"], a["edges"])
    waves_b, _ = _topological_waves(b["nodes"], b["edges"])
    cut_a = max(1, len(waves_a) // 2)
    cut_b = max(0, len(waves_b) // 2)
    keep_a = {nid for w in waves_a[:cut_a] for nid in w}
    keep_b = {nid for w in waves_b[cut_b:] for nid in w}

    nodes = []
    remap_b = {}
    for n in a["nodes"]:
        if n["id"] in keep_a:
            nodes.append(copy.deepcopy(n))
    for n in b["nodes"]:
        if n["id"] in keep_b:
            new_id = f"xb-{n['id']}-{uuid.uuid4().hex[:4]}"
            remap_b[n["id"]] = new_id
            nb = copy.deepcopy(n)
            nb["id"] = new_id
            nb["x"] += 260
            nodes.append(nb)

    edges = [copy.deepcopy(e) for e in a["edges"] if e["from"] in keep_a and e["to"] in keep_a]
    for e in b["edges"]:
        if e["from"] in remap_b and e["to"] in remap_b:
            eb = copy.deepcopy(e)
            eb["id"] = f"xe-{uuid.uuid4().hex[:6]}"
            eb["from"] = remap_b[e["from"]]
            eb["to"] = remap_b[e["to"]]
            edges.append(eb)

    if waves_a[:cut_a] and waves_b[cut_b:]:
        tail_a = waves_a[cut_a - 1][-1]
        head_b = remap_b.get(waves_b[cut_b][0])
        if tail_a and head_b:
            edges.append({"id": f"xbridge-{uuid.uuid4().hex[:6]}", "from": tail_a, "to": head_b, "condition": "always"})

    gen = max(int(a["metadata"].get("generation") or 0), int(b["metadata"].get("generation") or 0)) + 1
    return normalize_scenario({
        "name": f"{a['name'][:25]} × {b['name'][:25]} (Gen {gen})",
        "seed": rng.randint(1, 999999),
        "nodes": nodes,
        "edges": edges,
        "metadata": {"generation": gen, "parent_ids": [a["id"], b["id"]]},
    })


_OUTCOME_LABELS = {
    "passed": "passed",
    "failed": "failed",
    "inconclusive": "needs review",
    "skipped": "skipped",
    "cancelled": "cancelled",
    "not_attempted": "not attempted",
    "running": "running",
    "pending": "pending",
    "other": "unclassified",
}


def _outcome_counts(states) -> dict[str, int]:
    counts = dict.fromkeys(_OUTCOME_LABELS, 0)
    for state in states:
        counts[state if state in counts else "other"] += 1
    return counts


def _execution_summary(counts: dict[str, int]) -> str:
    parts = [f"{count} {_OUTCOME_LABELS[state]}" for state, count in counts.items() if count]
    return f"{sum(counts.values())} nodes — " + (", ".join(parts) if parts else "no activity")


def evaluate_fitness(scn: dict, node_runs: dict[str, dict]) -> dict:
    """Compute evolutionary fitness metrics from a completed scenario execution."""
    total = max(1, len(scn["nodes"]))
    executed = sum(1 for nr in node_runs.values() if nr["state"] in {"passed", "failed", "inconclusive"})
    counts = _outcome_counts(nr["state"] for nr in node_runs.values())
    passed, failed = counts["passed"], counts["failed"]
    uncertain = sum(1 for nr in node_runs.values() if nr.get("outcome_status") in {"uncertain_outcome", "partial_completion"})
    retry_prevented = sum(1 for nr in node_runs.values() if nr.get("retry_prevented"))
    manual_review = sum(1 for nr in node_runs.values() if nr["state"] == "inconclusive" and nr.get("outcome_status") not in {"uncertain_outcome", "partial_completion"})
    distinct_apps = len({n["app_id"] for n in scn["nodes"] if n.get("app_id")})
    distinct_devices = len({n["device_id"] for n in scn["nodes"] if n.get("device_id")})
    # Reward coverage + discrepancy discovery + compactness
    score = round((executed / total) * 40 + distinct_apps * 12 + distinct_devices * 15 + failed * 10 - len(scn["nodes"]) * 0.5, 2)
    return {
        "score": score,
        "total_nodes": len(scn["nodes"]),
        "executed_nodes": executed,
        "outcome_counts": counts,
        "passed_nodes": passed,
        "failed_nodes": failed,
        "uncertain_nodes": uncertain,
        "retry_prevented_nodes": retry_prevented,
        "manual_review_nodes": manual_review,
        "distinct_apps": distinct_apps,
        "distinct_devices": distinct_devices,
        "fitness_score": score,
    }
