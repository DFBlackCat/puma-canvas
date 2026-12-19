"""Never resume the lost worker. Prepare a separate review draft only from positive queue records."""
from __future__ import annotations

import copy
from hashlib import sha256
import json
import re
import uuid

import farm_domain
import workbench as wb
from .models import normalize_scenario
from .manual_checkpoint import is_manual
from .recovery import read_attempts
from .recovery_view import receipt_status

PROTOCOL = "canvas-before-worker-entry-v1"
_MISSING = "This run has no complete matching before-start record. Do not infer that a missing receipt means an action did not run."
_SCOPE = "Only independent, untouched direct actions can be copied. Check starting conditions and choose phones again. No phone will be contacted."
_RECOVERED_ROW = "Execution owner was lost. Reconcile any dispatched actions before repeating them."


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                              allow_nan=False).encode()).hexdigest()


def ensure_schema(db):
    # Additive; never back-fill old runs.
    db.execute("""CREATE TABLE IF NOT EXISTS canvas_recovery_tickets(
        scenario_run_id TEXT NOT NULL, node_id TEXT NOT NULL,
        actor TEXT NOT NULL, recipient TEXT NOT NULL, snapshot_sha256 TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('queued','entered')),
        PRIMARY KEY(scenario_run_id,node_id))""")
    # Only a forward transition is meaningful. No actor can put an entered node back.
    db.execute("""CREATE TRIGGER IF NOT EXISTS canvas_recovery_ticket_immutable
       BEFORE UPDATE ON canvas_recovery_tickets
       WHEN NOT (OLD.state='queued' AND NEW.state='entered' AND
         NEW.scenario_run_id=OLD.scenario_run_id AND NEW.node_id=OLD.node_id AND
         NEW.actor=OLD.actor AND NEW.recipient=OLD.recipient AND NEW.snapshot_sha256=OLD.snapshot_sha256)
       BEGIN SELECT RAISE(ABORT, 'Recovery ticket cannot be reset or reassigned'); END""")
    # This also guards a future caller that forgets the separate worker-entry boundary.
    db.execute("""CREATE TRIGGER IF NOT EXISTS canvas_recovery_ticket_before_receipt
        BEFORE INSERT ON canvas_execution_receipts
        WHEN EXISTS(SELECT 1 FROM canvas_recovery_tickets WHERE scenario_run_id=NEW.scenario_run_id)
         AND NOT EXISTS(SELECT 1 FROM canvas_recovery_tickets t JOIN scenario_runs r
                        ON r.id=t.scenario_run_id WHERE t.scenario_run_id=NEW.scenario_run_id
                        AND t.node_id=NEW.node_id AND t.actor=NEW.actor_device_id
                        AND t.recipient=NEW.target_device_id AND t.state='entered' AND r.state='running')
        BEGIN SELECT RAISE(ABORT, 'Not an active, entered recovery ticket'); END""")
    # Additive blueprint binding table keeping existing 6-column ticket schema & triggers intact.
    db.execute("""CREATE TABLE IF NOT EXISTS canvas_recovery_ticket_blueprints(
        scenario_run_id TEXT NOT NULL,
        node_id TEXT NOT NULL,
        source_blueprint_node_id TEXT NOT NULL,
        blueprint_id TEXT NOT NULL,
        blueprint_revision INTEGER NOT NULL,
        blueprint_content_hash TEXT NOT NULL,
        expanded_node_id TEXT NOT NULL,
        snapshot_sha256 TEXT NOT NULL,
        PRIMARY KEY(scenario_run_id, node_id))""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS canvas_recovery_ticket_blueprints_no_update
        BEFORE UPDATE ON canvas_recovery_ticket_blueprints
        BEGIN SELECT RAISE(ABORT, 'Recovery ticket blueprint binding is immutable'); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS canvas_recovery_ticket_blueprints_no_delete
        BEFORE DELETE ON canvas_recovery_ticket_blueprints
        BEGIN SELECT RAISE(ABORT, 'Recovery ticket blueprint binding cannot be deleted'); END""")


def _collect_blueprint_bindings(body, active_nodes):
    """Verify deterministic blueprint expansion against the frozen revision and extract bindings."""
    body_nodes = body.get("nodes") or []
    bp_nodes = {n["id"]: n for n in body_nodes if isinstance(n, dict) and n.get("kind") == "blueprint"}
    if not bp_nodes:
        return None
    from .blueprint_compiler import expand_scenario_blueprints
    expanded = expand_scenario_blueprints(body)
    if expanded.get("nodes") != active_nodes:
        return None
    bindings = []
    for n in active_nodes:
        bp_prov = n.get("blueprint_provenance")
        if bp_prov is None:
            continue
        if not isinstance(bp_prov, dict):
            return None
        src_bp_nid = bp_prov.get("source_blueprint_node_id")
        bp_id = bp_prov.get("blueprint_id")
        bp_rev = bp_prov.get("blueprint_revision")
        bp_hash = bp_prov.get("blueprint_content_hash")
        if (not isinstance(src_bp_nid, str) or src_bp_nid not in bp_nodes
                or not isinstance(bp_id, str) or not bp_id
                or type(bp_rev) is not int or bp_rev <= 0
                or not isinstance(bp_hash, str) or not bp_hash):
            return None
        bp_cfg = bp_nodes[src_bp_nid].get("blueprint") or {}
        snap = bp_cfg.get("pinned_snapshot") if isinstance(bp_cfg.get("pinned_snapshot"), dict) else {}
        cfg_hash = bp_cfg.get("content_hash") or ""
        snap_hash = snap.get("content_hash") or ""
        if (cfg_hash and cfg_hash != bp_hash) or (snap_hash and snap_hash != bp_hash):
            return None
        bindings.append({
            "node_id": n["id"],
            "expanded_node_id": n["id"],
            "source_blueprint_node_id": src_bp_nid,
            "blueprint_id": bp_id,
            "blueprint_revision": bp_rev,
            "blueprint_content_hash": bp_hash,
        })
    if not bindings:
        return None
    return bindings


def enroll(db, run_id, scn, fit, active_nodes):
    """Run creation transaction; no inference from older databases or missing records."""
    if (fit.get("execution_mode") != "complete" or fit.get("iterations_requested") != 1
            or fit.get("execution_channel") not in {"physical", "synthetic"}
            or not active_nodes or len(active_nodes) > 500 or not all(
                n.get("kind") == "action" and n.get("device_id") for n in active_nodes)):
        return False
    rev = db.execute("SELECT body FROM scenario_revisions WHERE scenario_id=? AND revision=?",
                     (scn["id"], scn["revision"])).fetchone()
    if not rev:
        return False
    try:
        body = json.loads(rev["body"])
        if body["id"] != scn["id"] or type(body["revision"]) is not int or body["revision"] != scn["revision"]:
            return False
        if any(body.get(key) != scn.get(key) for key in ("edges", "defaults", "seed", "metadata", "groups")):
            return False
        snapshot = _digest(body)
        ordered = fit["ordered_node_ids"]
        if len(ordered) != len(active_nodes) or set(ordered) != {n["id"] for n in active_nodes}:
            return False
        if body.get("nodes") == active_nodes:
            fit["continuation_protocol"] = {
                "kind": PROTOCOL,
                "snapshot": snapshot,
                "plan": _digest([run_id, snapshot, fit["execution_channel"], ordered]),
            }
            db.executemany("INSERT INTO canvas_recovery_tickets VALUES (?,?,?,?,?,'queued')", [
                (run_id, n["id"], n["device_id"], n.get("target_device_id", ""), snapshot) for n in active_nodes
            ])
            return True
        # Blueprint-expanded plans: re-expand from the frozen revision and bind every expanded node
        # to its blueprint_content_hash + expanded_node_id alongside the frozen revision digest.
        bp_bindings = _collect_blueprint_bindings(body, active_nodes)
        if bp_bindings is None:
            return False
        ensure_schema(db)
        expanded_snapshot = _digest({
            "revision_snapshot": snapshot,
            "active_nodes": active_nodes,
            "blueprint_bindings": bp_bindings,
        })
        fit["continuation_protocol"] = {
            "kind": PROTOCOL,
            "snapshot": snapshot,
            "expanded_snapshot": expanded_snapshot,
            "blueprint_bindings": bp_bindings,
            "plan": _digest([run_id, snapshot, fit["execution_channel"], ordered, expanded_snapshot]),
        }
        db.executemany("INSERT INTO canvas_recovery_tickets VALUES (?,?,?,?,?,'queued')", [
            (run_id, n["id"], n["device_id"], n.get("target_device_id", ""), expanded_snapshot) for n in active_nodes
        ])
        db.executemany(
            """INSERT INTO canvas_recovery_ticket_blueprints (
                scenario_run_id, node_id, source_blueprint_node_id, blueprint_id,
                blueprint_revision, blueprint_content_hash, expanded_node_id, snapshot_sha256
            ) VALUES (?,?,?,?,?,?,?,?)""",
            [
                (
                    run_id,
                    b["node_id"],
                    b["source_blueprint_node_id"],
                    b["blueprint_id"],
                    b["blueprint_revision"],
                    b["blueprint_content_hash"],
                    b["expanded_node_id"],
                    expanded_snapshot,
                )
                for b in bp_bindings
            ],
        )
        return True
    except (KeyError, TypeError, ValueError, LookupError):
        return False


def enter_worker(run_id, node):
    # This separate transaction must commit before *any* compilation/dispatch/recording
    # may begin on the node. A crash immediately after this boundary is conservatively held.
    with wb.transaction() as db:
        changed = db.execute("""UPDATE canvas_recovery_tickets SET state='entered'
             WHERE scenario_run_id=? AND node_id=? AND actor=? AND recipient=? AND state='queued'
               AND EXISTS(SELECT 1 FROM scenario_runs WHERE id=? AND state IN ('running','cancelling'))""",
             (run_id, node["id"], node["device_id"], node.get("target_device_id", ""), run_id)).rowcount
        if changed != 1:
            raise ValueError("This action does not have an unused active worker ticket. No action can be dispatched.")


def _no(reason=_MISSING):
    return {"status":"unavailable","message":reason,"eligible":[],"held":[]}, None


def _permissions_or_bindings(node):
    # No implicit rebinding, grant or inherited historical output. Keep such nodes in
    # the original instead of making a subtly different plan. Simple typed inputs are fine.
    if is_manual(node) or node.get("session_inputs") or node.get("advanced") or node.get("control") or node.get("blueprint_provenance"):
        return True
    if (node.get("repeat") or {}).get("count", 1) != 1 or (node.get("retry") or {}).get("max_attempts", 1) != 1:
        return True
    def unsuitable(k, value):
        key = k.lower()
        if (key in {"approved", "confirmed", "binding", "pin", "previous_run"}
                or any(t in key for t in ("authoriz", "authoris", "recipient", "account", "contact_ref",
                        "token", "grant", "consent", "source_node", "binding", "artifact", "output_ref",
                        "attachment", "source_run", "session", "credential"))):
            return True
        # Structured data may carry a reference to another node or a previous run.
        # Only simple literal inputs can be carried by this version of the contract.
        return isinstance(value, (dict, list)) or (isinstance(value, str) and ("{{" in value or "${" in value))
    return any(unsuitable(k, v) for part in ("inputs", "assertions", "preconditions")
               for k, v in node.get(part, {}).items())


def _derive(db, run_id):
    row = db.execute("""SELECT r.*,v.body FROM scenario_runs r LEFT JOIN scenario_revisions v
           ON v.scenario_id=r.scenario_id AND v.revision=r.scenario_revision WHERE r.id=?""", (run_id,)).fetchone()
    if not row:
        raise LookupError("Historical run not found.")
    try:
        fit = json.loads(row["fitness_json"])
        if row["state"] != "completed_with_review" or fit.get("recovery_state") != "interrupted":
            return _no("No lost execution owner is recorded for this run.")
        if not (fit.get("owner_protocol") == 1 and fit.get("execution_mode") == "complete"
                and type(fit.get("iterations_requested")) is int and fit["iterations_requested"] == 1
                and not fit.get("selected_node_ids") and not fit.get("expanded_selected_node_ids")
                and not fit.get("excluded_node_ids") and not fit.get("excluded_nodes")
                and fit.get("execution_channel") in {"physical", "synthetic"}):
            return _no()
        validation=json.loads(row["validation_json"] or "{}")
        if (not isinstance(validation,dict) or (validation.get("fingerprint") and
                validation.get("fingerprint")!=fit.get("fingerprint"))):
            return _no()
        from .run_history import _recorded_execution_channel
        channel = fit["execution_channel"]
        if _recorded_execution_channel(fit) != channel:
            return _no()
        body = json.loads(row["body"])
        if not (body["id"] == row["scenario_id"] and type(body["revision"]) is int
                and body["revision"] == row["scenario_revision"] and isinstance(body.get("nodes"), list)
                and 0 < len(body["nodes"]) <= 500):
            return _no()
        snapshot = _digest(body)
        order = fit["ordered_node_ids"]
        if not isinstance(order,list) or not all(isinstance(x,str) and x for x in order):
            return _no()
        nodes = {n["id"]: n for n in body["nodes"]}
        if (len(nodes) != len(body["nodes"]) or len(nodes) != len(order) or set(order) != set(nodes)
                or not all(n.get("kind") == "action" and isinstance(n.get("device_id"),str) and n["device_id"]
                           and isinstance(n.get("target_device_id",""), str) for n in nodes.values())):
            return _no()
        if fit.get("continuation_protocol") != {"kind":PROTOCOL,"snapshot":snapshot,
                    "plan":_digest([run_id,snapshot,channel,order])}:
            return _no()
        tickets = {r["node_id"]:r for r in db.execute(
            "SELECT * FROM canvas_recovery_tickets WHERE scenario_run_id=?", (run_id,))}
        rows = {r["node_id"]:r for r in db.execute(
            "SELECT * FROM scenario_node_runs WHERE scenario_run_id=?", (run_id,))}
        if set(tickets)!=set(nodes) or set(rows)!=set(nodes):
            return _no()
        sources = {n:set() for n in nodes}
        rank = {key:i for i,key in enumerate(order)}
        for edge in body["edges"]:
            a, b = edge["from"], edge["to"]
            if a not in nodes or b not in nodes or rank[a] >= rank[b] or not isinstance(edge.get("condition"),str):
                return _no()
            sources[b].add(a)
        uncertain_phones = set()
        held = {}
        for nid in order:
            n, t, nr = nodes[nid], tickets[nid], rows[nid]
            atr, rec = n["device_id"], n.get("target_device_id","")
            if (t["snapshot_sha256"] != snapshot or (t["actor"],t["recipient"])!=(atr,rec)
                    or nr["device_id"] != atr or t["state"] not in ("queued","entered")):
                return _no()
            if t["state"]=="queued":
                # Under owner-loss recovery, a never-entered action has the *exact*
                # pending-row closure, no start/result/evidence. This corroborates the
                # positive ticket, it never supplies the proof by itself.
                if not (nr["state"]=="skipped" and not nr["started_at"] and nr["ended_at"]==row["ended_at"]
                        and nr["outcome"]==_RECOVERED_ROW and not any(nr[k] for k in
                        ("error","run_id","gtl_log","screenshot_path"))):
                    return _no()
            else:
                held[nid]="The earlier worker entered this action. It cannot be copied by recovery."
        receipts=read_attempts(db,run_id)
        per_node={nid:[] for nid in nodes}
        for receipt in receipts:
            nid=receipt["node_id"]
            if (nid not in tickets or tickets[nid]["state"] != "entered"
                    or (tickets[nid]["actor"],tickets[nid]["recipient"]) !=
                       (receipt["actor_device_id"],receipt["target_device_id"])
                    or receipt["execution_channel"] != channel):
                return _no()
            per_node[nid].append(receipt)
        # A queued ticket contradicted by any other retained activity is never actionable.
        for fact in fit.get("attempt_history") or []:
            if not isinstance(fact,dict) or fact.get("node_id") not in nodes or tickets[fact["node_id"]]["state"]=="queued":
                return _no()
        for source in ("node_repetition_outcomes","node_diagnostics","provenance"):
            reports=fit.get(source) or {}
            if not isinstance(reports,dict) or any(nid not in nodes or tickets[nid]["state"]=="queued" for nid in reports):
                return _no()
        # Pre-existing outputs without a scoped receipt cannot be placed reliably.
        raw_results=json.loads(row["run_ids_json"] or "[]")
        if not isinstance(raw_results,list) or not set(raw_results) <= {r["run_id"] for r in receipts if r["run_id"]}:
            return _no()
        for nid in held:
            rs=per_node[nid]
            # A clean single return is not a device observation. At most it permits
            # other independent work to be *drafted* after fresh phone assignment.
            nr=rows[nid]
            if (len(rs)==1 and rs[0]["iteration"]==rs[0]["repetition"]==rs[0]["attempt"]==1 and
                (nodes[nid].get("repeat") or {}).get("count",1)==1 and
                (nodes[nid].get("retry") or {}).get("max_attempts",1)==1 and
                receipt_status(rs[0])=="returned" and nr["state"] in ("passed","inconclusive") and
                not nr["error"] and nr["run_id"]==rs[0]["run_id"]):
                continue
            uncertain_phones.update(x for x in (tickets[nid]["actor"],tickets[nid]["recipient"]) if x)
        for nid in order:
            n=nodes[nid]
            if nid in held:
                continue
            if {n["device_id"],n.get("target_device_id","")} & uncertain_phones:
                held[nid]="First reconcile earlier activity on this phone or its recipient."
            elif _permissions_or_bindings(n):
                held[nid]="This action needs its original inputs, permissions or repeated context reviewed manually."
            elif any(p in held for p in sources[nid]):
                held[nid]="Its original predecessor or condition cannot be carried into a separate plan."
        eligible=[nid for nid in order if nid not in held]
        def item(nid):
            return {"node_id":nid,"label":nodes[nid].get("label") or nid}
        decision=_digest([run_id,fit["continuation_protocol"],[[nid,tickets[nid]["state"]] for nid in order],
                          receipts,[(nid,held.get(nid,"")) for nid in order],row["ended_at"]])
        info={"status":"can_draft" if eligible else "held","message":_SCOPE if eligible else
              "No independent, provably untouched actions can be copied. Review the original evidence.",
              "eligible":[item(nid) for nid in eligible],
              "held":[dict(item(nid),reason=held[nid]) for nid in order if nid in held],
              "basis_sha256":decision,"source_channel":channel,"source_scenario_revision":row["scenario_revision"]}
        # This records host worker entry only, not dispatch, device state or device observations.
        # Keep current child-draft existence out of the parent's export.
        info["worker_queue"] = {"protocol":PROTOCOL, "snapshot_sha256":snapshot, "basis_sha256":decision,
            "scope":"Host worker entry; not handset activity. Held actions must not be resumed.",
            "entries":[{"node_id":nid, "actor_device_id":tickets[nid]["actor"],
                        "recipient_device_id":tickets[nid]["recipient"], "state":tickets[nid]["state"],
                        "can_copy_to_new_unassigned_plan":nid not in held} for nid in order]}
        return info,body
    except (TypeError,ValueError,KeyError,AttributeError,IndexError,OverflowError,RecursionError):
        return _no()


def _new_id(run_id):
    return "scn-cont-" + uuid.uuid5(uuid.NAMESPACE_URL, "puma:continuation:1:" + run_id).hex


def status(db, run_id):
    info, _ = _derive(db, run_id)
    if info["status"] == "can_draft":
        plan_id = _new_id(run_id)
        current = db.execute("SELECT name FROM scenarios WHERE id=?", (plan_id,)).fetchone()
        prior = db.execute("SELECT 1 FROM scenario_revisions WHERE scenario_id=? LIMIT 1", (plan_id,)).fetchone()
        if current or prior:
            info = {**info, "status": "already_prepared", "message":
                    (f'A separate draft was already created. Open "{current["name"]}" under Load.' if current else
                     "The separate recovery draft was deleted. It will not be restored or recreated.")}
    return info


def create_draft(run_id, expected_basis):
    """One explicit new local saved plan per historical run. No dispatch, grants, phone access or history writes."""
    if not isinstance(expected_basis,str) or not re.fullmatch(r"[0-9a-f]{64}",expected_basis):
        raise ValueError("Reopen this interruption record to check the current eligible actions.")
    with wb.transaction() as db:
        db.execute("BEGIN IMMEDIATE")
        info,body=_derive(db,run_id)
        if info["status"]!="can_draft" or info["basis_sha256"]!=expected_basis:
            raise wb.ConflictError("The eligible work has changed or cannot be established. Reopen the interruption review.")
        new_id=_new_id(run_id)
        # Once materialised, a second click (including after edits, deletion or actual use)
        # cannot restore or replicate this work through recovery.
        if db.execute("SELECT 1 FROM scenarios WHERE id=? UNION ALL SELECT 1 FROM scenario_revisions WHERE scenario_id=?",
                      (new_id,new_id)).fetchone():
            raise wb.ConflictError("A recovery draft was already created for this run. Use Load to open it if it is still saved.")
        ids=[x["node_id"] for x in info["eligible"]]
        kept=set(ids)
        # Clearing both assignments and role bindings is intentional. This is not
        # the old accepted plan. Never carry grants, session configuration or lineages
        # that could silently rebind via current profiles.
        nodes=[]
        for old in body["nodes"]:
            if old["id"] not in kept:
                continue
            node=copy.deepcopy(old)
            node.update(device_id="",target_device_id="",session_inputs={},advanced={},control={})
            for field in ("device_role_id","target_device_role_id","blueprint","blueprint_provenance"):
                node.pop(field,None)
            node["preconditions"]["require_app_version"]=True
            node["overrides"]=list(dict.fromkeys([*node.get("overrides",[]),"require_app_version"]))
            nodes.append(node)
        defaults=copy.deepcopy(body.get("defaults",{}))
        defaults.update(writes_authorized=False,require_app_version=True,max_attempts=1,on_failure="stop",
                        interruption_policy={k:"stop" for k in defaults.get("interruption_policy",{})})
        saved=normalize_scenario({"id":new_id,"name":str(body.get("name") or "Scenario")[:88]+" · untouched actions",
             "seed":body["seed"],"defaults":defaults,"nodes":nodes,
             "edges":[e for e in body["edges"] if e["from"] in kept and e["to"] in kept],
             "metadata":{"continuation":{"source_run_id":run_id,"source_scenario_id":body["id"],
             "source_revision":body["revision"],"source_channel":info["source_channel"],"basis_sha256":expected_basis,"source_node_ids":ids}}})
        # Same initial shape as a standard local save; single transaction, no possibility of upsert.
        farm_domain.reject_secrets(saved)
        at=wb.now()
        saved.update(revision=1,created_at=at,updated_at=at)
        payload=json.dumps(saved,ensure_ascii=False)
        db.execute("INSERT INTO scenarios(id,name,revision,seed,body,updated_at,created_at) VALUES (?,?,1,?,?,?,?)",
                   (new_id,saved["name"],saved["seed"],payload,at,at))
        db.execute("INSERT INTO scenario_revisions(scenario_id,revision,name,body,saved_at) VALUES (?,1,?,?,?)",
                   (new_id,saved["name"],payload,at))
        return saved
