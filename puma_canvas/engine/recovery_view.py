"""Read-only interpretation of a frozen plan and host admission receipts. No I/O."""
from collections import defaultdict, deque
from datetime import datetime
import json

import action_catalog
from .blueprint_compiler import expand_scenario_blueprints


LABELS = {
    "returned": "Runner returned",
    "stopped": "Stopped before dispatch",
    "possible": "Activity may have happened",
    "unknown": "Outcome unknown",
}
HOLDS = {
    "predecessor": "Held for predecessor review",
    "phone": "Held for phone review",
}


def id_order(values):
    """Identifiers from a saved scope must be usable as-is, not coerced."""
    if (isinstance(values, list) and all(isinstance(v, str) and v for v in values)
            and len(values) == len(set(values))):
        return values
    return None


def _safe_nodes(nodes):
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        return False
    if id_order([n.get("id") for n in nodes]) is None:
        return False
    for n in nodes:
        for key in ("inputs", "session_inputs", "assertions", "repeat", "retry", "timing",
                    "ground_truth", "preconditions", "blueprint_provenance", "blueprint"):
            if key in n and not isinstance(n[key], dict):
                return False
        for key in ("kind", "label", "action_id", "app_id", "device_id", "target_device_id", "device_role_id"):
            if key in n and not isinstance(n[key], str):
                return False
        rep = n.get("repeat", {}).get("count", 1)
        if type(rep) is not int or not 1 <= rep <= 50:
            return False
        if any(key in n.get("assertions", {}) and not isinstance(n["assertions"][key], str)
               for key in ("target", "expected")):
            return False
        bp = n.get("blueprint_provenance", {})
        if any(key in bp and not isinstance(bp[key], str) for key in ("role_id", "source_blueprint_node_id")):
            return False
    return True


def _safe_edges(edges, nodes):
    if not isinstance(edges, list):
        return False
    ids = {n["id"] for n in nodes}
    return all(isinstance(e, dict) and all(isinstance(e.get(k), str) and e[k] in ids for k in ("from", "to"))
               for e in edges)


def frozen_graph(body_text, scenario_id, revision):
    """Only embedded pins are eligible. Never normalize away a malformed historical fact."""
    try:
        body = json.loads(body_text) if body_text else None
        if (not isinstance(body, dict) or body.get("id") != scenario_id
                or type(body.get("revision")) is not int or body["revision"] != revision):
            return None, None
        nodes = body.get("nodes")
        if not _safe_nodes(nodes) or not _safe_edges(body.get("edges", []), nodes):
            return None, None
        placed = [n.get("blueprint") or {} for n in nodes if n.get("kind") == "blueprint"]
        for bp in placed:
            pin = bp.get("pinned_snapshot")
            if (not isinstance(pin, dict) or not pin.get("steps")
                    or (bp.get("blueprint_id") and pin.get("id") != bp["blueprint_id"])
                    or (bp.get("revision") and pin.get("revision") != bp["revision"])
                    or (bp.get("content_hash") and pin.get("content_hash") != bp["content_hash"])
                    or not _safe_nodes(pin["steps"]) or not _safe_edges(pin.get("edges", []), pin["steps"])):
                return body, None
            if any(k in bp and not isinstance(bp[k], dict) for k in ("role_bindings", "param_values")):
                return body, None
        graph = expand_scenario_blueprints(body) if placed else body
        if not _safe_nodes(graph.get("nodes")) or not _safe_edges(graph.get("edges", []), graph["nodes"]):
            return body, None
        return body, graph
    except (TypeError, ValueError, KeyError, AttributeError, LookupError, OverflowError, RecursionError):
        return None, None


def _utc(value):
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return moment if "T" in value and moment.utcoffset() is not None and moment.utcoffset().total_seconds() == 0 else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def receipt_status(r):
    """A report is not an observation; admission, timeout and cleanup are not a return."""
    disp, stage, term = r["disposition"], r["stage"], r["termination_reason"]
    started = _utc(r["admitted_at"])
    ended = _utc(r["finished_at"])
    detected = _utc(r["recovered_at"])
    if (not started or (r["finished_at"] and (not ended or ended < started))
            or (r["recovered_at"] and (not detected or detected < started))
            or (r["native_attempt_id"] and not r["run_id"])):
        return "unknown"
    linked = bool(r["run_id"] or r["native_attempt_id"])
    duration = r["runner_duration_ms"]
    if duration is not None and (type(duration) is not int or duration < 0):
        return "unknown"
    if detected:
        return "possible" if (not ended and duration is None and not linked and not stage
                              and r["outcome_unknown"] and disp == "outcome_unknown"
                              and term == "owner_lost") else "unknown"
    if not ended:
        return "possible" if not any((disp, stage, term, linked, r["outcome_unknown"])) and duration is None else "unknown"
    if disp == "pre_activity_not_started":
        return "stopped" if (stage in {"dispatch_gate", "compile"} and not linked and duration is None
                             and not r["outcome_unknown"] and term in {"", "dispatch_prevented"}) else "unknown"
    if disp == "outcome_unknown" or term == "owner_lost":
        return "unknown"
    if r["outcome_unknown"]:
        return "possible"
    if (not term and stage in {"", "activity_returned", "activity_observed_completed"}
            and disp in {"activity_returned", "activity_observed_completed", "checks_passed", "reported_result"}):
        return "returned"
    return "unknown"


def _scope(fitness, graph, steps, order):
    """Resolve the exact saved run scope; conflicting selection is never expanded into a full run."""
    mode = fitness.get("execution_mode", "complete")
    if not order or mode not in {"step", "complete", "selected", "repeat"}:
        return None, {}, "not_established"
    nodes = {n["id"]: n for n in graph["nodes"]} if graph else {}
    rank = {nid: idx for idx, nid in enumerate(order)}
    if graph and (not rank.keys() <= nodes.keys()
                  or (mode in {"complete", "repeat"} and rank.keys() != nodes.keys())
                  or any(e["from"] in rank and e["to"] in rank and rank[e["from"]] >= rank[e["to"]]
                         for e in graph.get("edges", []))):
        return None, {}, "not_established"
    selection = id_order(fitness.get("selected_node_ids", []))
    selected_expanded = id_order(fitness.get("expanded_selected_node_ids", []))
    if selection is None or selected_expanded is None:
        return None, {}, "not_established"
    if mode == "selected":
        sources = {n["id"]: (n.get("blueprint_provenance") or {}).get("source_blueprint_node_id", "")
                   for n in nodes.values()}
        from_selection = {nid for nid, source in sources.items() if nid in selection or source in selection}
        if (not selection or not set(selection).issubset(set(sources) | set(sources.values()))
                or from_selection != set(order)
                or ("expanded_selected_node_ids" in fitness and set(selected_expanded) != from_selection)):
            return None, {}, "not_established"
    elif selection or selected_expanded:
        return None, {}, "not_established"
    if mode == "step" and steps:
        if list(steps) != order or any(n in nodes and any(steps[n].get(k, "") != nodes[n].get(k, "")
              for k in ("device_id", "target_device_id", "action_id")) for n in steps):
            return None, {}, "not_established"
        if not graph:
            return None, steps, "frozen_step_plan"
    return graph, nodes, "frozen_revision" if graph else "not_established"


def summarize(view):
    """Counts separate known receipt positions from unreceipted planned slots."""
    attempts = dict.fromkeys(LABELS, 0)
    unreceipted = 0
    for group in view["groups"]:
        for row in group["entries"]:
            if row["receipt_id"]:
                attempts[row["status"]] += 1
            else:
                unreceipted += row["last_repetition"] - row["repetition"] + 1
    return {"receipt_outcomes": attempts,
            "planned_slots_without_receipt": unreceipted if view["plan_scope"] != "not_established" else None}


def _successors(graph, members):
    children = defaultdict(set)
    if not graph:
        return children
    for edge in graph.get("edges") or []:
        if edge["from"] in members and edge["to"] in members:
            children[edge["from"]].add(edge["to"])
    for node in graph["nodes"]:
        if node["id"] not in members:
            continue
        # Same template syntax the executor recognises, without evaluating any values.
        fields = [*(node.get("inputs") or {}).values(), *(node.get("session_inputs") or {}).values(),
                  (node.get("assertions") or {}).get("target")]
        for value in fields:
            for token in action_catalog.extract_template_vars(value):
                parsed = action_catalog.parse_node_output_var(token)
                if parsed and parsed["source_node_id"] in members:
                    children[parsed["source_node_id"]].add(node["id"])
    return children


def _groups_of_consecutive(values):
    groups = []
    for n in values:
        if groups and n == groups[-1][1] + 1:
            groups[-1][1] = n
        else:
            groups.append([n, n])
    return groups


def project(*, fitness, graph, steps, receipts, detected_at, execution_channel="unknown"):
    """Describe each saved admission once, and represent gaps as planned slots, never attempts."""
    order = id_order(fitness.get("ordered_node_ids")) or []
    step_mode = fitness.get("execution_mode") == "step"
    graph, nodes, scope = _scope(fitness, graph, steps, order)
    requested = fitness.get("iterations_requested") if fitness.get("execution_mode") == "repeat" else 1
    cycles = requested if type(requested) is int and 1 <= requested <= 50 else 0
    if not cycles:
        graph, nodes, scope = None, {}, "not_established"
    spec = {nid: nodes[nid] for nid in order if nid in nodes and nodes[nid].get("kind", "action") == "action"}
    def reps(n):
        # Step performs a single dispatch for a cursor entry, not an expanded action repeat.
        v = 1 if step_mode else (n.get("repeat") or {}).get("count", 1)
        return v if type(v) is int and 1 <= v <= 50 else 0
    children = _successors(graph, set(order))
    rows, present, suspect, phones = [], set(), defaultdict(set), defaultdict(set)
    known_channels = {"synthetic", "physical"}
    for r in receipts:
        nid, it, rep = r["node_id"], r["iteration"], r["repetition"]
        n = spec.get(nid, {})
        scope_unknown = scope == "not_established"
        plan_conflict = not scope_unknown and (
            nid not in spec or str(n.get("device_id") or "") != r["actor_device_id"]
            or str(n.get("target_device_id") or "") != r["target_device_id"]
            or not (1 <= it <= cycles and 1 <= rep <= reps(n)))
        channel_conflict = (execution_channel in known_channels and r["execution_channel"] in known_channels
                            and execution_channel != r["execution_channel"])
        conflict = plan_conflict or channel_conflict
        state = "unknown" if conflict or scope_unknown else receipt_status(r)
        if state in {"possible", "unknown"}:
            suspect[it].add(nid)
            if not conflict:
                phones[it].add(r["actor_device_id"])
        role = "" if conflict else n.get("device_role_id") or (n.get("blueprint_provenance") or {}).get("role_id") or ""
        rows.append({
            "node_id": nid, "label": n.get("label", nid) if not conflict else nid,
            "actor_device_id": r["actor_device_id"], "role_id": role,
            "actor_epoch_id": r["actor_epoch_id"], "recipient_device_id": r["target_device_id"],
            "recipient_epoch_id": r["target_epoch_id"], "iteration": it, "repetition": rep,
            "last_repetition": rep, "attempt": r["attempt"], "receipt_id": r["receipt_id"],
            "status": state, "status_label": LABELS[state], "review_hold": "", "hold_label": "",
            "reason": ("The receipt's recorded source does not match this run." if channel_conflict else
                       "Receipt and frozen plan disagree." if plan_conflict else
                       "The receipt could not be placed in a confirmed plan scope." if scope_unknown else
                       "The saved host facts do not establish this outcome." if state == "unknown" else ""),
            "admitted_at": r["admitted_at"] if _utc(r["admitted_at"]) else "",
            "reported_at": r["finished_at"] if state != "unknown" else "",
            "runner_duration_ms": r["runner_duration_ms"] if state == "returned" else None,
            "recovery_detected_at": r["recovered_at"],
        })
        if not conflict and not scope_unknown:
            present.add((nid, it, rep))
    for it in range(1, cycles + 1):
        # Review holds describe why the operator cannot rely on an output. They are NOT
        # claims about scheduler decisions, current phone quarantine, or non-dispatch.
        blocked = set()
        frontier = deque(suspect[it])
        while frontier:
            for child in children[frontier.popleft()]:
                if child not in blocked:
                    blocked.add(child)
                    frontier.append(child)
        for nid, n in spec.items():
            missing = (r for r in range(1, reps(n) + 1) if (nid, it, r) not in present)
            for first, last in _groups_of_consecutive(missing):
                actor = n.get("device_id") or ""
                hold = "predecessor" if nid in blocked else ("phone" if actor in phones[it] else "")
                rows.append({
                    "node_id": nid, "label": n.get("label") or nid, "actor_device_id": actor,
                    "role_id": n.get("device_role_id") or (n.get("blueprint_provenance") or {}).get("role_id") or "",
                    "actor_epoch_id": "", "recipient_device_id": n.get("target_device_id") or "",
                    "recipient_epoch_id": "", "iteration": it, "repetition": first, "last_repetition": last,
                    "attempt": None, "receipt_id": "", "status": "unknown", "status_label": LABELS["unknown"],
                    "review_hold": hold, "hold_label": HOLDS.get(hold, ""),
                    "reason": "No matching receipt establishes whether this slot ran.", "admitted_at": "",
                    "reported_at": "", "runner_duration_ms": None, "recovery_detected_at": "",
                })
    rank = {nid: i for i, nid in enumerate(order)}
    groups = defaultdict(list)
    for row in sorted(rows, key=lambda x: (x["iteration"], rank.get(x["node_id"], len(rank)), x["node_id"],
                                           x["repetition"], x["attempt"] or 0)):
        groups[(row["actor_device_id"], row["role_id"])].append(row)
    return {"schema_version": 1, "plan_scope": scope, "recovery_detected_at": detected_at,
            "scope_note": "Host records, not phone observations. A review hold does not prove a step was skipped or authorise a retry.",
            "groups": [{"actor_device_id": phone, "role_id": role, "entries": entries}
                       for (phone, role), entries in groups.items()]}
