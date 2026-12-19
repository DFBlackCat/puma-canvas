"""Named phones in a plan. Only an explicit local registry ID binds a role.

The role table is the source of truth; device_id on a linked step is a derived
compatibility projection used by the existing executor, validator and ledger.
No discovery, name/transport lookup or actual driver operation occurs here.
"""

def normalise_slots(rows):
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError("Use a list of up to 128 phone roles in this plan.")
    result, names, ids, assigned = [], set(), set(), set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("A phone role must have an ID and a name.")
        rid, label, did, platform = (row.get(k, "") for k in ("role_id", "label", "device_id", "platform"))
        if not all(isinstance(s, str) for s in (rid, label, did, platform)):
            raise ValueError("Invalid phone role or local device ID.")
        if not rid.strip() or rid != rid.strip() or len(rid) > 128 or rid in ids:
            raise ValueError("Each phone role needs a unique identifier.")
        label = label.strip()
        if not label or len(label) > 80 or label.casefold() in names:
            raise ValueError("Give every phone role a different, non-empty name (up to 80 characters).")
        if did and (did != did.strip() or did in assigned):
            raise ValueError("Two phone roles cannot use the same registered handset.")
        if platform not in ("", "android", "ios"):
            raise ValueError("Choose Android, iOS or any platform for a phone role.")
        ids.add(rid)
        names.add(label.casefold())
        if did:
            assigned.add(did)
        result.append(dict(role_id=rid, label=label, device_id=did, platform=platform))
    return result


def apply_to_nodes(slots, nodes):
    by_role = {r["role_id"]: r["device_id"] for r in slots}
    def bound(ref):
        if not isinstance(ref, str) or ref not in by_role:
            raise ValueError("A step refers to a phone role that no longer exists.")
        return by_role[ref]
    for n in nodes:
        for ref, field in (("device_role_id", "device_id"), ("target_device_role_id", "target_device_id")):
            if n.get(ref):
                n[field] = bound(n[ref])
        bp = n.get("blueprint")
        if bp and bp.get("scenario_role_ids"):
            allowed = {r["id"] for r in (bp.get("pinned_snapshot") or {}).get("roles", [])}
            for key, ref in bp["scenario_role_ids"].items():
                if key not in allowed:
                    raise ValueError("A phone role refers to a missing Blueprint slot.")
                bp["role_bindings"][key] = bound(ref)
            primary = next(iter((bp.get("pinned_snapshot") or {}).get("roles", [])), {}).get("id")
            if primary:
                n["device_id"] = bp["role_bindings"].get(primary, "")


def unresolved(scn, devices):
    """Return per-step blockers including a missing optional peer explicitly requested by the author."""
    by_role = {row["role_id"]: row for row in scn.get("phone_roles", [])}
    for n in scn["nodes"]:
        used = [n.get("device_role_id"), n.get("target_device_role_id"),
                *((n.get("blueprint") or {}).get("scenario_role_ids") or {}).values()]
        for ref in dict.fromkeys(r for r in used if r):
            if ref not in by_role:
                yield n["id"], "This older plan has an unresolved phone role. Choose a role or an explicit handset."
                continue
            row = by_role[ref]
            phone = devices.get(row["device_id"])
            if not phone:
                yield n["id"], f"Choose a registered phone for the {row['label']} role."
            elif phone.get("pending_reconciliation_count", 0):
                yield n["id"], f"Resolve the identity of the {row['label']} handset before running."
            elif row["platform"] and (phone.get("platform") or "android").lower() != row["platform"]:
                yield n["id"], f"Choose a {row['platform']} phone for the {row['label']} role."



def expanded_scope(expanded, selected=None):
    """Read-only, exact actor and peer role projection shared with Normal admission."""
    import scenario_engine as eng
    subset = set(eng._expand_selected_node_ids(expanded, selected)) if selected else None
    labels = {r["role_id"]: r["label"] for r in expanded.get("phone_roles", [])}
    scope = {}
    for n in expanded["nodes"]:
        if n["kind"] != "action" or (subset is not None and n["id"] not in subset):
            continue
        for key, ref, purpose in (("device_id","device_role_id","acts"), ("target_device_id","target_device_role_id","receiving context")):
            did = n.get(key)
            if did:
                item = scope.setdefault(did, {"device_id": did, "roles": [], "uses": []})
                name = labels.get(n.get(ref))
                if name and name not in item["roles"]:
                    item["roles"].append(name)
                if purpose not in item["uses"]:
                    item["uses"].append(purpose)
    return list(scope.values())


def review_scope(scn, selected):
    import scenario_engine as eng
    if selected:
        review = eng.validate_selected_subset(scn, selected)
        if not review["valid"]:
            raise ValueError(review["message"])
    return {"phones":expanded_scope(eng.expand_scenario_blueprints(scn), selected)}
