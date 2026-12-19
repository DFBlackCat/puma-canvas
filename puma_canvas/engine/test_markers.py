"""Planned searchable values. Nothing in this module runs or observes a phone."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets

SCHEMA = "puma-canvas-planned-test-markers/1"
LIMIT = 10000
# Never enable a token merely because an unreviewed field happens to be text.
# A filename is only a name, not a file, a path, or evidence that a file exists.
KINDS = {
    "message": ("MSG", "", "Message marker"),
    "image": ("IMG", ".jpg", "Image filename marker"),
    "search": ("WEB", "", "Search query marker"),
    "contact": ("CON", "", "Contact name marker"),
}
SLOTS = {
    **{(a, "send_message", "message"): "message"
       for a in ("slack", "snapchat", "telegram", "telegram_web", "teleguard", "ios_messages", "ios_telegram")},
    **{(a, "send_message", "message_text"): "message" for a in ("whatsapp", "ios_whatsapp")},
    ("google_maps", "search_place", "search_string"): "search",
    ("ios_apple_maps", "search_place", "search_string"): "search",
    ("ios_messages", "search_conversations", "query"): "search",
    ("ios_contacts", "add_contact", "first_name"): "contact",
}
# No reviewed file-producing action with a filename field in Native 7.1.0.
# Do not turn a path, attachment selector, or recipient into a marker destination.


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(canonical(obj).encode("ascii")).hexdigest()


def _safe_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9_.:-]{1,160}", value))


def _fingerprint(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-f0-9]{64}", value))


def marker_kind(node, field):
    return SLOTS.get((node.get("app_id"), node.get("action_id"), field))


def options(node, fields):
    """Picker uses the exact declared app/action and actual catalogue parameters."""
    return {f["name"]: {"token": "marker." + k, "label": KINDS[k][2]}
            for f in fields if f.get("kind") in {"text", "multiline"}
            and (k := marker_kind(node, f.get("name")))}


def marker_input(node, field, raw):
    """A literal whole-field choice; no interpolation, recipient, URL, or inherited substitution."""
    if not isinstance(raw, str) or "{{marker." not in raw:
        return None
    kind = marker_kind(node, field)
    if not kind or raw != "{{marker." + kind + "}}" or (node.get("inputs") or {}).get(field) != raw:
        raise ValueError("Choose a test marker explicitly in a supported activity input, not a target, path, URL, or profile.")
    return kind


def plan(nodes, iterations=1, *, stepped=False):
    """Create deterministic mappings before execution, including actions never reached."""
    if type(iterations) is not int or not 1 <= iterations <= 50:
        raise ValueError("Invalid scenario iteration count.")
    selected = []
    for n in nodes:
        slots = []
        for field, raw in (n.get("inputs") or {}).items():
            if k := marker_input(n, field, raw):
                slots.append((field, k))
        if not slots:
            continue
        if not _safe_id(n.get("id")):
            raise ValueError("Use a stable node identifier for planned markers.")
        reps = (n.get("repeat") or {}).get("count", 1)
        if type(reps) is not int or not 1 <= reps <= 50:
            raise ValueError("Invalid action repetition count.")
        selected.append((n["id"], 1 if stepped else reps, sorted(slots)))
    count = iterations * sum(r * len(s) for _, r, s in selected)
    if count > LIMIT:
        raise ValueError(f"Use at most {LIMIT} marker slots per run.")
    layout = [[node, it, rep, field, kind] for it in range(1, iterations + 1)
              for node, reps, slots in selected for rep in range(1, reps + 1) for field, kind in slots]
    if len(set(tuple(p[:4]) for p in layout)) != count:
        raise ValueError("Duplicate planned marker slot.")
    return layout


def format_value(run_number, ordinal, kind, tag):
    """Numeric prefix is human-readable; the suffix distinguishes independent workspace lineages."""
    if (type(run_number) is not int or run_number < 1 or type(ordinal) is not int or not 1 <= ordinal <= LIMIT
            or kind not in KINDS or not isinstance(tag, str) or not re.fullmatch(r"[A-Z2-7]{16}", tag)):
        raise ValueError("Invalid marker specification.")
    code, extension, _ = KINDS[kind]
    return f"PUMA-R{run_number:03d}-{code}{ordinal:03d}-{tag}{extension}"


def ensure_tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS planned_marker_manifests(
        number INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL UNIQUE,
        allocation_tag TEXT NOT NULL UNIQUE, plan_sha TEXT NOT NULL,
        manifest_json TEXT NOT NULL DEFAULT '', manifest_sha TEXT NOT NULL DEFAULT '')""")


def retained(db, run_id):
    """Read only; old no-marker runs must not write or migrate their workspace on export."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='planned_marker_manifests'").fetchone():
        return None
    row = db.execute("SELECT manifest_json,manifest_sha FROM planned_marker_manifests WHERE run_id=?", (run_id,)).fetchone()
    if row is None:
        return None
    obj = json.loads(row[0])
    if not isinstance(obj, dict) or obj.get("run_id") != run_id or obj.get("schema") != SCHEMA or digest(obj) != row[1]:
        raise ValueError("The retained marker manifest did not pass its integrity check.")
    return {**obj, "manifest_sha256": row[1]}


def reserve(db, run_id, fingerprint, layout, *, replay=None):
    """Call inside the same open transaction that inserts the owning scenario run.

    replay is an explicit (source_run_id, source_manifest_sha256) pair from this workspace.
    No re-reading a mutable scenario or importing arbitrary marker values.
    """
    if not layout:
        if replay:
            raise ValueError("This plan has no test markers to replay.")
        return None
    if not _safe_id(run_id) or not _fingerprint(fingerprint) or len(layout) > LIMIT:
        raise ValueError("Invalid marker run, fingerprint, or slot count.")
    if not db.in_transaction:
        raise RuntimeError("Marker reservation requires a caller-owned write transaction.")
    if not db.execute("SELECT 1 FROM scenario_runs WHERE id=?", (run_id,)).fetchone():
        raise ValueError("Unknown owning scenario run.")
    ensure_tables(db)
    plan_sha = digest({"fingerprint": fingerprint, "layout": layout})
    source = None
    if replay is not None:
        if (not isinstance(replay, (list, tuple)) or len(replay) != 2 or not _safe_id(replay[0])
                or not _fingerprint(replay[1]) or replay[0] == run_id):
            raise ValueError("Select a different retained run and its exact manifest digest.")
        source = retained(db, replay[0])
        if not source or source["manifest_sha256"] != replay[1] or source["plan_sha256"] != plan_sha:
            raise ValueError("The retained source, digest, or exact plan differs. Do not reuse its markers.")
    previous = retained(db, run_id)
    lineage = None if source is None else {"run_id": replay[0], "manifest_sha256": replay[1]}
    if previous is not None:
        if previous["plan_sha256"] != plan_sha or previous["replay_of"] != lineage:
            raise ValueError("This run already reserved a different marker set.")
        return previous
    # SQLite enforces unique run/namespace allocation. Retry genuine tag collisions only.
    for _ in range(5):
        tag = base64.b32encode(secrets.token_bytes(10)).decode("ascii")
        allocated = db.execute("""INSERT INTO planned_marker_manifests(run_id,allocation_tag,plan_sha)
            VALUES(?,?,?) ON CONFLICT(allocation_tag) DO NOTHING""", (run_id, tag, plan_sha))
        if allocated.rowcount == 1:
            break
    else:
        raise ValueError("Could not allocate a distinct marker namespace.")
    number = allocated.lastrowid
    if source is not None:
        entries = source["entries"]
    else:
        entries = [{"node_id": n, "scenario_iteration": it, "action_repetition": rep, "field": field,
                    "kind": k, "value": format_value(number, i, k, tag)}
                   for i, (n, it, rep, field, k) in enumerate(layout, 1)]
    obj = {"schema": SCHEMA, "run_id": run_id, "plan_sha256": plan_sha, "replay_of": lineage,
           "meaning": "Planned inputs, not evidence of execution, observation, delivery, or recovery.", "entries": entries}
    db.execute("UPDATE planned_marker_manifests SET manifest_json=?,manifest_sha=? WHERE run_id=?",
               (canonical(obj), digest(obj), run_id))
    return {**obj, "manifest_sha256": digest(obj)}


def lookup(manifest):
    """Build an indexed, read-only-in-practice run mapping once, not once per parallel action."""
    if manifest is None:
        return {}
    return {(e["node_id"], e["scenario_iteration"], e["action_repetition"], e["field"], e["kind"]): e["value"]
            for e in manifest["entries"]}


def bind_inputs(node, inputs, marker_map, iteration, repetition):
    effective = dict(inputs)
    for field, raw in inputs.items():
        if k := marker_input(node, field, raw):
            key = (node["id"], iteration, repetition, field, k)
            if not marker_map or key not in marker_map:
                raise ValueError("No reserved marker for this exact action and iteration. Nothing was substituted.")
            effective[field] = marker_map[key]
    return effective
