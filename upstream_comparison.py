"""Compare snapshot material without loading an active integration."""

from contextlib import closing
import json
import sqlite3

from upstream_snapshot import (
    APP_ROOT, DEPENDENCY_FILES, PACKAGE, RUNTIME_SUFFIXES, CheckError,
    digest, git, parse_requirements, scan_family, source_files,
)


def _json(path):
    if not path.is_file():
        return {}
    try:
        if path.stat().st_size > 4_000_000:
            raise CheckError("A local integration metadata file exceeds the inspection size limit.")
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as error:
        raise CheckError("Local integration metadata could not be read.") from error


def _local_catalogue(research):
    metadata = _json(research / "docs/puma_app_capabilities.json")
    repo = research / "puma"
    refs = {}
    apps = {}
    unresolved = []
    for row in metadata.get("applications", []):
        implementation = row.get("local_implementation") or row.get("upstream_support")
        package = row.get("android_package")
        if not implementation or not isinstance(package, str) or not PACKAGE.fullmatch(package):
            continue
        identity = f"android:{package}"
        ref = implementation.get("ref", "")
        if not ref:
            continue
        if ref not in refs:
            refs[ref] = git(repo, "rev-parse", "--verify", "--end-of-options",
                            ref + "^{commit}", optional=True)
        revision = refs[ref]
        paths = {action.get("file", "") for details in implementation.get("entrypoints", {}).values()
                 for action in details.get("actions", [])}
        folders = {"/".join(path.split("/")[:4]) for path in paths if path.startswith(APP_ROOT + "/android/")}
        alternatives = []
        if revision:
            revision = revision.decode().strip()
            for folder in sorted(folders):
                files = source_files(repo, revision, folder)
                candidates, _ = scan_family(files, folder, "android", package)
                alternatives.extend({**item, "app_id": row["id"], "origin": "installed catalogue", "pin": revision,
                                        "classification": "Custom" if row.get("local_implementation") else "Native"}
                                    for item in candidates if item["identity"] == identity)
        if alternatives:
            apps.setdefault(identity, []).extend(alternatives)
        else:
            unresolved.append(identity)
    if (repo / ".git").exists():
        head = git(repo, "rev-parse", "HEAD^{commit}", optional=True)
        if head:
            revision = head.decode().strip()
            files = source_files(repo, revision, APP_ROOT + "/ios")
            folders = {"/".join(path.split("/")[:4]) for path in files}
            for folder in sorted(folders):
                candidates, incomplete = scan_family(
                    {path: data for path, data in files.items() if path.startswith(folder + "/")}, folder, "ios")
                if incomplete:
                    unresolved.append(folder)
                for item in candidates:
                    app_id = "ios_" + folder.rsplit("/", 1)[-1]
                    apps.setdefault(item["identity"], []).append(
                        {**item, "app_id": app_id, "origin": "installed catalogue", "pin": revision,
                         "classification": "Custom"})
    return apps, unresolved


def _bundle_files(directory):
    files, total = {}, 0
    resolved = directory.resolve()
    for path in sorted(directory.rglob("*")):
        if (not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(resolved)
                or path.name == "manifest.json" or path.suffix.lower() not in RUNTIME_SUFFIXES
                or any(part in {"__pycache__", ".git", "history"} for part in path.relative_to(directory).parts)):
            continue
        total += path.stat().st_size
        if path.stat().st_size > 2_000_000 or total > 20_000_000 or len(files) >= 800:
            raise CheckError("A local integration bundle exceeds the inspection size limit.")
        files["bundle/" + path.relative_to(directory).as_posix()] = path.read_bytes()
    return files


def inventory(research, roots):
    apps, unresolved = _local_catalogue(research)
    for root in roots:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or entry.is_symlink() or entry.name.startswith("_"):
                continue
            directory = entry / "active" if (entry / "active" / "manifest.json").is_file() else entry
            if directory.is_symlink() or not directory.resolve().is_relative_to(root.resolve()):
                continue
            manifest = _json(directory / "manifest.json")
            platform, package = manifest.get("platform"), manifest.get("package")
            if platform not in {"android", "ios"} or not isinstance(package, str) or not PACKAGE.fullmatch(package):
                continue
            identity = f"{platform}:{package}"
            files = _bundle_files(directory)
            candidates, _ = scan_family(files, "bundle", platform, package)
            entrypoint = manifest.get("entrypoint") or {}
            candidates = [item for item in candidates if item["identity"] == identity
                          and item["label"] == entrypoint.get("class_name")]
            if len(candidates) == 1:
                definition = candidates[0]
            else:
                definition = {
                    "identity": identity, "label": str(manifest.get("name") or package), "scope": "bundle",
                    "version": str(manifest.get("supported_version") or ""),
                    "actions": {item["id"]: {key: value for key, value in item.items()
                                            if key not in {"id", "label", "description"}}
                                for item in manifest.get("actions", []) if isinstance(item, dict) and item.get("id")},
                    "implementation": digest({path: digest(data.hex()) for path, data in files.items()}),
                    "uncertain": True,
                }
            declared = {action["id"]: {key: value for key, value in action.items()
                                      if key not in {"id", "label", "description"}}
                        for action in manifest.get("actions", []) if isinstance(action, dict) and action.get("id")}
            deps = parse_requirements({path.removeprefix("bundle/"): data for path, data in files.items()
                                       if path.removeprefix("bundle/") in DEPENDENCY_FILES})
            # Compare explicit bundle requirements and overrides without treating display text as material.
            definition.update(app_id=manifest.get("app_id"), origin="local bundle", classification="Custom",
                              version=str(manifest.get("supported_version") or definition["version"]),
                              dependencies=deps,
                              declaration=digest([declared, manifest.get("entrypoint"), deps,
                                                  manifest.get("safety"), manifest.get("state_graph")]))
            apps.setdefault(identity, []).append(definition)
    return {"apps": apps, "unresolved": sorted(set(unresolved))}


def material(app):
    return {key: app.get(key) for key in ("version", "actions", "implementation", "declaration", "dependencies", "uncertain")}


def overlaps(local, upstream):
    old, new = local["actions"], upstream["actions"]
    if local.get("uncertain") or upstream.get("uncertain"):
        return "differing", [], sorted(set(old) & set(new))
    changes = sorted(key for key in old.keys() & new.keys() if old[key] != new[key])
    if changes:
        return "incompatible", changes, []
    if local["version"] != upstream["version"]:
        return "differing", [], []
    if old.keys() != new.keys():
        return "complementary", [], []
    if local["implementation"] == upstream["implementation"]:
        return "equivalent", [], []
    return "differing", [], []


def compare(previous, current, local):
    """Return findings grouped by app, and non-notifying comparison rows."""
    findings, comparisons = [], []
    prior_apps = previous["apps"] if previous else {}
    prior_local = previous.get("local_apps", {}) if previous else {}
    for identity in sorted(prior_apps.keys() | current["apps"].keys() | local["apps"].keys() | prior_local.keys()):
        new = current["apps"].get(identity, [])
        old = prior_apps.get(identity, [])
        installed = local["apps"].get(identity, [])
        if len(new) > 1 or len(old) > 1:
            comparisons.append({"identity": identity, "label": identity, "relations": ["ambiguous"]})
            continue
        if identity in current.get("retained", []) or (not new and old and old[0]["scope"] in current["unresolved"]):
            comparisons.append({"identity": identity, "label": identity, "relations": ["uncertain"]})
            continue
        active = new[0] if new else None
        old_actions = old[0]["actions"] if old else {}
        new_actions = active["actions"] if active else {}
        kinds, relations, detail = [], [], []
        added, removed, changed = [], [], []
        if previous:
            if not old and new:
                kinds.append("Native option added" if installed else "New Native application")
                added = sorted(new_actions)
            elif old and not new:
                kinds.append("Native integration removed")
                removed = sorted(old_actions)
            elif old and new and material(old[0]) != material(active):
                kinds.append("Native integration updated")
                added = sorted(new_actions.keys() - old_actions.keys())
                if active["scope"] not in current["unresolved"]:
                    removed = sorted(old_actions.keys() - new_actions.keys())
                changed = sorted(key for key in new_actions.keys() & old_actions.keys()
                                 if new_actions[key] != old_actions[key])
        aliases = sorted({str(app["app_id"]) for app in installed if app.get("app_id")})
        aliases.extend(sorted({str(app["app_id"]) for app in prior_local.get(identity, []) if app.get("app_id")
                               and str(app["app_id"]) not in aliases}))
        new_local = sorted(digest(material(app)) for app in installed)
        old_local = sorted(digest(material(app)) for app in prior_local.get(identity, []))
        if active and installed:
            for app in installed:
                relation, conflicts, unknown = overlaps(app, active)
                relations.append(relation)
                detail.append({"label": app["label"], "origin": app["origin"], "version": app["version"],
                               "classification": app.get("classification", "Custom"),
                               "relation": relation, "actions": sorted(app["actions"]),
                               "changed_contracts": conflicts, "uncertain_actions": unknown})
        if previous and old_local != new_local:
            kinds.append("Custom integration changed")
        if added:
            kinds.append("Added actions")
        if removed:
            kinds.append("Removed actions")
        if changed:
            kinds.append("Changed action contracts")
        representative = active or (old or installed or prior_local[identity])[0]
        entry = {"identity": identity, "label": representative["label"], "relations": sorted(set(relations)),
                 "aliases": aliases, "alternatives": detail, "upstream_actions": sorted(new_actions),
                 "upstream_version": active["version"] if active else None,
                 "revision": current["revision"]}
        if relations:
            comparisons.append(entry)
        if old and active and old[0].get("dependencies") != active.get("dependencies"):
            kinds.append("Integration dependency changes")
            before_deps = old[0].get("dependencies") or {"entries": [], "unknown": []}
            after_deps = active.get("dependencies") or {"entries": [], "unknown": []}
            entry.update(dependency_added=[item for item in after_deps["entries"] if item not in before_deps["entries"]],
                         dependency_removed=[item for item in before_deps["entries"] if item not in after_deps["entries"]],
                         uncertain_dependencies=after_deps["unknown"])
        if kinds:
            key = digest([identity, material(active) if active else None, new_local,
                          material(old[0]) if old and not active else None])
            findings.append({**entry, "key": key, "kinds": kinds, "added": added, "removed": removed,
                             "changed": changed, "before_revision": previous["revision"] if previous else None,
                             "affected_actions": sorted(set(removed + changed + [
                                 action for app in detail for action in app["changed_contracts"]
                             ]))})
    if previous and previous["dependencies"] != current["dependencies"]:
        before, after = previous["dependencies"], current["dependencies"]
        before_rows = {json.dumps(row, sort_keys=True) for row in before["entries"]}
        after_rows = {json.dumps(row, sort_keys=True) for row in after["entries"]}
        findings.append({"identity": "dependencies", "label": "Upstream dependencies",
                         "revision": current["revision"], "before_revision": previous["revision"],
                         "key": digest(["dependencies", before, after]), "kinds": ["Dependency changes"],
                         "dependency_added": [json.loads(row) for row in sorted(after_rows - before_rows)],
                         "dependency_removed": [json.loads(row) for row in sorted(before_rows - after_rows)],
                         "uncertain_dependencies": after["unknown"],
                         "aliases": [], "affected_actions": [], "relations": []})
    if previous and previous.get("shared_source") != current.get("shared_source"):
        findings.append({"identity": "shared-source", "label": "Shared PUMA source",
                         "revision": current["revision"], "before_revision": previous["revision"],
                         "key": digest(["shared-source", previous.get("shared_source"), current.get("shared_source")]),
                         "kinds": ["Shared implementation changed; impact needs review"],
                         "aliases": [], "affected_actions": [], "relations": []})
    return findings, comparisons


def available_applications(snapshot):
    """One family row with Native and Custom options. Selection is read-only."""
    local = snapshot.get("local_apps", {})
    upstream = snapshot.get("apps", {})
    result = []
    for identity in sorted(local.keys() | upstream.keys()):
        installed = local.get(identity, [])
        available = upstream.get(identity, []) if identity not in snapshot.get("retained", []) else []
        options = []
        for item in installed:
            native = item.get("classification") == "Native" or (
                item.get("origin") == "installed catalogue" and identity.startswith("ios:") and any(
                    item["version"] == candidate["version"] and
                    item["implementation"] == candidate["implementation"] for candidate in available))
            options.append({"classification": "Native" if native else "Custom",
                            "installed": True, "version": item["version"], "actions": sorted(item["actions"]),
                            "label": item["label"]})
        for item in available:
            # Keep a verified installed Native option as a single row if upstream still
            # publishes that same material. A Custom copy remains a separate option.
            if any(option["classification"] == "Native" and record["version"] == item["version"]
                   and record["implementation"] == item["implementation"]
                   for option, record in zip(options, installed)):
                continue
            options.append({"classification": "Native", "installed": False, "version": item["version"],
                            "actions": sorted(item["actions"]), "label": item["label"]})
        if options:
            result.append({"identity": identity, "label": (available or installed)[0]["label"], "options": options})
    return result


def _references(body, inherited_pin=""):
    if isinstance(body, dict):
        pin = body.get("commit") or body.get("app_commit") or inherited_pin
        if body.get("app_id") and body.get("action_id"):
            yield body["app_id"], body["action_id"], pin
        for value in body.values():
            yield from _references(value, pin)
    elif isinstance(body, list):
        for value in body:
            yield from _references(value, inherited_pin)


def impact(database, findings):
    for finding in findings:
        finding["impact"] = []
    if not database.is_file():
        return
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        for table, id_column in (("blueprint_revisions", "blueprint_id"), ("scenario_revisions", "scenario_id"),
                                 ("blueprints", "id"), ("scenarios", "id")):
            rows = db.execute(f"SELECT {id_column}, revision, body FROM {table}").fetchall()
            for obj_id, revision, body in rows:
                refs = list(_references(json.loads(body)))
                for finding in findings:
                    matches = sorted({(str(app), str(action), str(pin)) for app, action, pin in refs
                                      if finding["identity"] in ("dependencies", "shared-source") or (
                                          app in finding["aliases"] and
                                          (not finding["affected_actions"] or action in finding["affected_actions"])
                                          and not (finding["kinds"] == ["New Native application", "Added actions"]))})
                    if not matches:
                        continue
                    item = {"type": "blueprint" if table.startswith("blueprint") else "scenario",
                            "id": obj_id, "revision": revision,
                            "references": [{"app": app, "action": action, "pin": pin or None}
                                           for app, action, pin in matches]}
                    if item not in finding["impact"]:
                        finding["impact"].append(item)
