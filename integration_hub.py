"""Modular PUMA integration registry, bundle import/export, onboarding scaffold, and drift regression."""

import ast
import copy
import hashlib
import importlib
import json
import logging
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid

_LOG = logging.getLogger(__name__)
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from typing import Any

import action_catalog
import farm_domain
import presentation_catalog
import workbench as wb
from device_ownership import DeviceBusy, _held_claims
from upstream_snapshot import DEPENDENCY_FILES, PACKAGE

APP_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_RESERVED_PATH_STEMS = {
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
    *(f"COM{n}" for n in "123456789¹²³"), *(f"LPT{n}" for n in "123456789¹²³"),
}
REQUIRED_MANIFEST_KEYS = {
    "schema_version",
    "app_id",
    "name",
    "platform",
    "package",
    "integration_version",
    "supported_version",
    "entrypoint",
    "actions",
    "safety",
    "ground_truth",
}


def validate_integration_id(app_id: object) -> str:
    """Return a normalized integration identifier or raise ValueError."""
    if not isinstance(app_id, str):
        raise ValueError("Integration app_id must be a string.")
    value = app_id.strip()
    if not APP_ID_RE.fullmatch(value):
        raise ValueError("Integration app_id must match ^[a-z][a-z0-9_]*$.")
    return value


def safe_relative_path(value: object, *, label: str = "bundle file") -> Path:
    """Validate a nested relative filename without traversal components."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Unsafe {label} path: {value!r}")
    candidate = Path(value)
    if "\\" in value or any(
        not part or part in {".", ".."} or part.rstrip(" .") != part
        or any(ord(char) < 32 or char in ':<>|?*"' for char in part)
        or part.split(".", 1)[0].upper() in _RESERVED_PATH_STEMS
        for part in value.split("/")
    ):
        raise ValueError(f"Unsafe {label} path: {value!r}")
    if candidate.is_absolute() or candidate.drive or candidate.root:
        raise ValueError(f"Unsafe {label} path: {value!r}")
    if not candidate.parts or candidate == Path(".") or any(part in {"", ".", ".."} for part in candidate.parts):
        raise ValueError(f"Unsafe {label} path: {value!r}")
    return candidate


def contained_path(root: Path, relative: Path, *, strict: bool = True) -> Path:
    """Return a canonical destination guaranteed to remain strictly inside the root."""
    root_canonical = root.resolve()
    destination = (root_canonical / relative).resolve()
    if strict and destination == root_canonical:
        raise ValueError(f"Path must be strictly inside integration root: {relative}")
    try:
        destination.relative_to(root_canonical)
    except ValueError as err:
        raise ValueError(f"Path escapes integration root: {relative}") from err
    return destination


def assert_unaliased_directory(path: Path, *, label: str = "managed directory") -> Path:
    """Reject linked or aliased managed directories before replacement or removal."""
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise ValueError(f"Managed {label} must not be a link: {path}")
    if path.exists() and path.resolve() != path:
        raise ValueError(f"Managed {label} is aliased: {path}")
    return path


def history_label(version: object) -> str:
    """Derive a single contained history directory label from a manifest version."""
    raw = str(version or "prev").strip() or "prev"
    label = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._-") or "prev"
    return "prev" if label in {".", ".."} else label[:80]


def integrations_root() -> Path:
    """Return active storage directory for standalone modular integration bundles."""
    return wb.DATA / "integrations"


def _builtin_packs_root() -> Path:
    return wb.PROJECT / "integrations"


def disabled_builtins_path() -> Path:
    return integrations_root() / "_disabled_builtins.json"


def _integration_mutation_root() -> Path:
    if action_catalog.native_distribution(wb.RESEARCH):
        raise PermissionError("Custom registration is unavailable in the native-only installation.")
    data_root = wb.DATA.resolve()
    root = assert_unaliased_directory(data_root / "integrations", label="integration store")
    builtin_state = root / disabled_builtins_path().name
    if builtin_state.is_symlink() or (builtin_state.exists() and not builtin_state.is_file()):
        raise ValueError("The disabled integration registry must be a regular file.")
    return root


def disabled_builtins() -> set[str]:
    if action_catalog.native_distribution(wb.RESEARCH):
        return set()
    p = disabled_builtins_path()
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {str(x) for x in data if isinstance(x, str)}
    except (OSError, ValueError):
        return set()


def validate_manifest(manifest: object) -> dict:
    """Validate and normalize a modular PUMA integration manifest."""
    if not isinstance(manifest, dict):
        raise ValueError("Integration manifest must be a JSON object.")
    missing = sorted(REQUIRED_MANIFEST_KEYS - set(manifest.keys()))
    if missing:
        raise ValueError(f"Integration manifest missing required field(s): {', '.join(missing)}.")
    if manifest.get("schema_version") != 1:
        raise ValueError("Unsupported integration schema_version (expected 1).")
    app_id = validate_integration_id(manifest.get("app_id"))
    platform = str(manifest.get("platform") or "").strip().lower()
    if platform not in {"android", "ios"}:
        raise ValueError("Integration platform must be 'android' or 'ios'.")
    pkg = str(manifest.get("package") or "").strip()
    if "." not in pkg:
        raise ValueError("Integration package must be a valid Android package or iOS bundle ID.")
    ep = manifest.get("entrypoint")
    if not isinstance(ep, dict) or not ep.get("module") or not ep.get("class_name"):
        raise ValueError("Integration entrypoint requires 'module' and 'class_name'.")
    if ep.get("code_file"):
        safe_relative_path(ep.get("code_file"), label="entrypoint code_file")
    actions = manifest.get("actions")
    if not isinstance(actions, list) or not actions:
        raise ValueError("Integration manifest must declare at least one action.")
    for idx, act in enumerate(actions, 1):
        if not isinstance(act, dict) or not act.get("id") or not act.get("label"):
            raise ValueError(f"Integration action #{idx} requires 'id' and 'label'.")
    out = copy.deepcopy(manifest)
    out["app_id"] = app_id
    out["platform"] = platform
    out.setdefault("supported_builds", [])
    out.setdefault("verification_history", [])
    return out


def _inspect_bundle_python(bundle_dir: Path, manifest: dict) -> dict:
    """Inspect bundled Python StateGraph code for real states, transitions, and action signatures."""
    ep = manifest.get("entrypoint") or {}
    rel = str(ep.get("code_file") or (ep.get("module", "").replace(".", "/") + ".py"))
    try:
        code_path = contained_path(bundle_dir, safe_relative_path(rel, label="entrypoint code_file"))
    except ValueError:
        return {"states_map": {}, "initial_state": "", "is_state_graph": False, "action_specs": {}, "session_fields": []}
    if not code_path.is_file():
        return {"states_map": {}, "initial_state": "", "is_state_graph": False, "action_specs": {}, "session_fields": []}

    code_text = code_path.read_text(encoding="utf-8")
    tree = ast.parse(code_text, filename=str(code_path))
    methods_ast: dict[str, ast.FunctionDef] = {}
    owner_cls = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == ep["class_name"]:
            owner_cls = node
            for fn in node.body:
                if isinstance(fn, ast.FunctionDef):
                    methods_ast[fn.name] = fn

    states_map: dict[str, dict] = {}
    initial_id = ""
    is_sg = False
    ctx_params_by_state: dict[str, list[str]] = {}
    # Load module in isolated sys.path so bundle StateGraph works with zero stale/temp puma conflicts
    base_path = list(sys.path)
    mod_root = ep["module"].split(".")[0]
    for m in [k for k in list(sys.modules) if k == "puma" or k.startswith("puma.") or k == mod_root or k.startswith(mod_root + ".")]:
        sys.modules.pop(m, None)
    try:
        sys.path[:] = [str(bundle_dir), str(wb.RESEARCH / "puma")] + base_path
        importlib.invalidate_caches()
        mod = importlib.import_module(ep["module"])
        importlib.reload(mod)
        cls = getattr(mod, ep["class_name"], None)
        if cls and hasattr(cls, "states") and hasattr(cls, "initial_state"):
            is_sg = True
            initial_id = cls.initial_state.id
            sg_ctx = getattr(cls, "state_context_parameters", {})
            for st in cls.states:
                pnames = sorted(sg_ctx.get(st, ()))
                ctx_params_by_state[st.id] = pnames
                states_map[st.id] = {
                    "id": st.id,
                    "initial": bool(st.initial_state),
                    "recognize_only": bool(st.recognize_only),
                    "contextual": hasattr(st, "validate_context"),
                    "parent_state": st.parent_state.id if getattr(st, "parent_state", None) else "",
                    "transitions": [t.to_state.id for t in st.transitions],
                    "context_params": pnames,
                }
    except Exception as exc:
        _LOG.debug("Bundle state graph inspection fallback for %s: %s", mod_root, exc)
    finally:
        sys.path[:] = base_path
        # Evict bundle-local modules cleanly after inspection
        for m in [k for k in list(sys.modules) if k == mod_root or k.startswith(mod_root + ".")]:
            sys.modules.pop(m, None)

    doc_by_method: dict[str, dict] = {}
    for aid in methods_ast:
        fn = methods_ast[aid]
        doc_by_method[aid] = presentation_catalog.parse_python_docstring(ast.get_docstring(fn))
    known_states = set(states_map)
    action_specs: dict[str, dict] = {}
    for act in manifest.get("actions", []):
        aid = act["id"]
        if aid in methods_ast:
            spec = action_catalog._ast_method_analysis(methods_ast, aid, initial_id, known_states)
        else:
            spec = {
                "entry_state": str(act.get("entry_state") or ""),
                "end_state": str(act.get("end_state") or act.get("entry_state") or ""),
                "self_navigating": bool(act.get("self_navigating", False)),
                "navigation_mode": str(act.get("navigation_mode") or ("decorator" if act.get("entry_state") else "unknown")),
                "state_known": bool(act.get("entry_state") in known_states or not known_states),
                "effect": str(act.get("effect") or "unclassified"),
            }
        req_st = spec.get("entry_state", "")
        spec["entry_contextual"] = bool(req_st and states_map.get(req_st, {}).get("contextual"))
        spec["required_context_params"] = list(ctx_params_by_state.get(req_st, act.get("required_context_params") or []))
        action_specs[aid] = spec

    session_fields = []
    if owner_cls:
        session_fields, _ = action_catalog._session_fields(owner_cls)

    return {
        "states_map": states_map,
        "initial_state": initial_id,
        "is_state_graph": is_sg,
        "action_specs": action_specs,
        "doc_by_method": doc_by_method,
        "session_fields": session_fields,
        "shortest_paths": action_catalog._shortest_state_paths(states_map) if states_map else {},
    }


def load_bundle_records(*, roots: tuple[Path, ...] | None = None) -> dict[str, dict]:
    """Discover modular integration bundles from the installed or staged catalogue."""
    records: dict[str, dict] = {}
    if roots is None:
        if action_catalog.native_distribution(wb.RESEARCH):
            return records
        roots = (_builtin_packs_root(), integrations_root())
    for root in roots:
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or entry.name.startswith("_"):
                continue
            active_dir = entry / "active" if (entry / "active" / "manifest.json").is_file() else entry
            mf_path = active_dir / "manifest.json"
            if not mf_path.is_file():
                continue
            try:
                manifest = validate_manifest(json.loads(mf_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
            insp = _inspect_bundle_python(active_dir, manifest)
            app_id = manifest["app_id"]
            sg_fallback = manifest.get("state_graph") or {}
            states_map = insp["states_map"] or sg_fallback.get("states") or {}
            initial_id = insp["initial_state"] or sg_fallback.get("initial_state") or ""
            shortest = insp.get("shortest_paths") or sg_fallback.get("shortest_paths") or (
                action_catalog._shortest_state_paths(states_map) if states_map else {}
            )
            is_sg = bool(insp["is_state_graph"] or sg_fallback.get("is_state_graph") or states_map)

            actions_norm = []
            specs = insp["action_specs"] or {}
            for a in manifest.get("actions", []):
                fields = list(a.get("fields") or [])
                sp = specs.get(a["id"]) or {
                    "entry_state": str(a.get("entry_state") or ""),
                    "end_state": str(a.get("end_state") or a.get("entry_state") or ""),
                    "self_navigating": bool(a.get("self_navigating", False)),
                    "navigation_mode": str(a.get("navigation_mode") or ("decorator" if a.get("entry_state") else "unknown")),
                    "state_known": bool(a.get("entry_state")),
                    "effect": str(a.get("effect") or "unclassified"),
                    "entry_contextual": False,
                    "required_context_params": list(a.get("required_context_params") or []),
                }
                specs[a["id"]] = sp
                dmeta = (insp.get("doc_by_method") or {}).get(a["id"], {})
                act_entry = {
                    "id": a["id"],
                    "label": a["label"],
                    "kind": a.get("kind") or ("verification_predicate" if a["id"] in action_catalog.VERIFICATION_PREDICATES else "action"),
                    "description": str(a.get("description") or dmeta.get("summary") or "")[:300],
                    "fields": [dict(f) for f in fields],
                    "return_type": str(a.get("return_type") or "bool"),
                    "verification_capable": bool(a.get("assertions") or a.get("verification_capable", True)),
                    "requires_recipient": bool(a.get("requires_recipient") or any(f.get("name") in action_catalog.TARGETS and f.get("required") for f in fields)),
                    "requires_fixture": bool(any(f.get("name") in action_catalog.FIXTURE_PARAMS for f in fields)),
                }
                act_entry["output"] = action_catalog.action_output_spec(act_entry)
                presentation_catalog.enrich_action_presentation(
                    app_id,
                    act_entry,
                    param_docs=dmeta.get("params") or {},
                    return_doc=dmeta.get("return_doc") or "",
                    bundle_presentation=a.get("presentation") if isinstance(a.get("presentation"), dict) else None,
                )
                actions_norm.append(act_entry)

            safety = manifest.get("safety") or {}
            sess_fields = list(safety.get("account_session_fields") or insp.get("session_fields") or [])
            files = {}
            for fp in sorted(active_dir.rglob("*")):
                if fp.is_file() and "__pycache__" not in fp.parts:
                    try:
                        files[fp.relative_to(active_dir).as_posix()] = fp.read_bytes().decode("utf-8")
                    except UnicodeDecodeError:
                        pass

            bundle_hash = hashlib.sha256(mf_path.read_bytes()).hexdigest()[:12]
            records[app_id] = {
                "app_id": app_id,
                "bundle_dir": active_dir,
                "manifest": manifest,
                "files": files,
                "definition": {
                    "id": app_id,
                    "name": manifest["name"],
                    "package": manifest["package"],
                    "platform": manifest["platform"],
                    "version": manifest["supported_version"],
                    "integration_version": manifest["integration_version"],
                    "module": manifest["entrypoint"]["module"],
                    "class_name": manifest["entrypoint"]["class_name"],
                    "ref": f"bundle:{app_id}@{manifest['integration_version']}",
                    "commit": f"bundle-{bundle_hash}",
                    "actions": actions_norm,
                    "session_fields": sess_fields,
                    "needs_journal": True,
                    "requires_account": bool(safety.get("requires_account")),
                    "bundle_path": str(active_dir),
                    "source_kind": "modular_bundle",
                    "integration_class": "Custom",
                },
                "state_model": {
                    "app_id": app_id,
                    "is_state_graph": is_sg,
                    "initial_state": initial_id,
                    "states": states_map,
                    "shortest_paths": shortest,
                    "actions": specs,
                    "blockers": list(safety.get("blockers") or []),
                },
            }
    return records


def export_integration_bundle(app_id: str, research: Path) -> dict:
    """Export any PUMA app integration (modular bundle or baseline git integration) as a portable JSON bundle."""
    bundles = load_bundle_records()
    if app_id in bundles:
        b = bundles[app_id]
        return {
            "schema_version": 1,
            "manifest": b["manifest"],
            "files": {name: content for name, content in b["files"].items() if name != "manifest.json"},
        }

    defs = action_catalog.definitions(research)
    app_def = defs.get(app_id)
    if not app_def:
        raise LookupError(f"Integration '{app_id}' was not found.")
    models = action_catalog.app_state_models(research)
    model = models.get(app_id, {})
    specs = model.get("actions", {})
    files: dict[str, str] = {}
    repo = research / "puma"
    pkg_dir = "/".join(app_def["module"].split(".")[:-1])
    try:
        rel_files = subprocess.check_output(
            ["git", "-C", str(repo), "ls-tree", "-r", "--name-only", app_def["commit"], pkg_dir],
            encoding="utf-8", stderr=subprocess.DEVNULL, timeout=15,
        ).splitlines()
        for rf in rel_files:
            files[rf] = subprocess.check_output(
                ["git", "-C", str(repo), "show", f"{app_def['commit']}:{rf}"],
                encoding="utf-8", stderr=subprocess.DEVNULL, timeout=15,
            )
    except (OSError, subprocess.SubprocessError):
        pass

    actions_manifest = []
    for a in app_def["actions"]:
        sp = specs.get(a["id"], {})
        actions_manifest.append({
            "id": a["id"],
            "label": a["label"],
            "description": a.get("description", ""),
            "kind": a.get("kind", "action"),
            "entry_state": sp.get("entry_state", ""),
            "end_state": sp.get("end_state", ""),
            "self_navigating": bool(sp.get("self_navigating", False)),
            "navigation_mode": sp.get("navigation_mode", "unknown"),
            "effect": sp.get("effect", "unclassified"),
            "requires_recipient": bool(a.get("requires_recipient", False)),
            "required_context_params": list(sp.get("required_context_params") or []),
            "modifies_external_state": sp.get("effect") == "state_changing",
            "fields": a.get("fields", []),
            "preconditions": [f"StateGraph state '{sp['entry_state']}'"] if sp.get("entry_state") else [],
            "postconditions": [f"Resulting state '{sp['end_state']}'"] if sp.get("end_state") else [],
            "assertions": [a.get("return_type", "bool")],
            "presentation": a.get("presentation"),
        })

    manifest = validate_manifest({
        "schema_version": 1,
        "app_id": app_id,
        "name": app_def["name"],
        "platform": app_def.get("platform", "android"),
        "package": app_def["package"],
        "integration_version": "1.0.0",
        "supported_version": app_def["version"],
        "supported_builds": [],
        "entrypoint": {
            "module": app_def["module"],
            "class_name": app_def["class_name"],
            "code_file": app_def["module"].replace(".", "/") + ".py",
        },
        "safety": {
            "requires_account": bool(app_def.get("requires_account")),
            "writes_authorized_default": False,
            "account_session_fields": app_def.get("session_fields", []),
            "human_gates": [],
            "blockers": list(model.get("blockers") or []),
        },
        "ground_truth": {
            "records_gtl": True,
            "captures_screenshots": True,
            "evidence_notes": "Exported from PUMA capability baseline.",
        },
        "state_graph": {
            "is_state_graph": bool(model.get("is_state_graph")),
            "initial_state": model.get("initial_state", ""),
            "states": model.get("states", {}),
            "shortest_paths": model.get("shortest_paths", {}),
        },
        "actions": actions_manifest,
        "verification_history": [] if action_catalog.native_distribution(research) else [{
            "integration_version": "1.0.0",
            "app_version": app_def["version"],
            "status": "verified",
            "recorded_at": wb.now(),
            "device_model": "Baseline capability record",
            "pass_rate": 1.0,
            "notes": f"Baseline commit {app_def['commit'][:10]}",
        }],
    })
    return {"schema_version": 1, "manifest": manifest, "files": files}


@contextmanager
def integration_catalogue_lock():
    """Serialize catalogue publishers and execution admission across processes."""
    store = (assert_unaliased_directory(integrations_root(), label="integration store")
             if action_catalog.native_distribution(wb.RESEARCH) else _integration_mutation_root())
    locks = assert_unaliased_directory(store / "_locks", label="catalogue locks")
    marker = locks / "catalogue"
    if marker.is_symlink() or (marker.exists() and not marker.is_file()):
        raise ValueError("The catalogue lock must be a regular file.")
    with ExitStack() as lease:
        try:
            lease.enter_context(_held_claims(locks, ["catalogue"]))
        except DeviceBusy as exc:
            raise ValueError("The integration catalogue is in use. Retry after the current operation.") from exc
        yield


def _bundle_revision(manifest: dict, files: dict) -> str:
    revision = {k: v for k, v in manifest.items()
                if k not in {"verification_history", "imported_verification_history"}}
    return _review_digest("revision", revision, files)


def _review_digest(operation: str, *values) -> str:
    canonical = json.dumps([operation, *values], sort_keys=True, ensure_ascii=False,
                           separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _app_identity(manifest: dict) -> tuple[str, str]:
    return manifest["platform"], manifest["package"].strip().casefold()


def _bundle_input(payload: dict) -> tuple[dict, dict[str, str]]:
    if not isinstance(payload, dict):
        raise ValueError("Bundle payload must be a JSON object.")
    farm_domain.reject_secrets(payload)
    raw = payload.get("manifest", payload)
    manifest = validate_manifest(raw)
    manifest["package"] = manifest["package"].strip()
    if not PACKAGE.fullmatch(manifest["package"]):
        raise ValueError("Bundle package must be a valid Android package or iOS bundle ID.")
    if not isinstance(manifest["safety"], dict) or not isinstance(manifest["ground_truth"], dict):
        raise ValueError("Bundle safety and ground truth must be objects.")
    if any(not isinstance(action["id"], str) or not isinstance(action["label"], str)
           or not isinstance(action.get("fields", []), list)
           or any(not isinstance(field, dict) for field in action.get("fields", []))
           for action in manifest["actions"]):
        raise ValueError("Bundle actions must have string identifiers, labels and valid field lists.")
    ids = [action["id"] for action in manifest["actions"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Bundle action identifiers must be unique.")

    raw_files = payload.get("files")
    if not isinstance(raw_files, dict) or not raw_files:
        raise ValueError("A bundle must supply its implementation files.")
    files = {}
    names = set()
    for name, source in raw_files.items():
        dest = safe_relative_path(name)
        canonical = dest.as_posix()
        insensitive = canonical.casefold()
        if canonical == "manifest.json" and isinstance(source, str):
            # Older Canvas exports included a second copy in the files map.
            if validate_manifest(json.loads(source)) != manifest:
                raise ValueError("The bundle contains conflicting manifests.")
            continue
        if insensitive == "manifest.json" or "__pycache__" in dest.parts or insensitive in names:
            raise ValueError(f"Duplicate or reserved bundle filename: {name}.")
        if not isinstance(source, str):
            raise ValueError(f"Bundle file content must be text: {name}.")
        if dest.suffix.lower() == ".py":
            try:
                ast.parse(source, filename=canonical)
            except SyntaxError as exc:
                raise ValueError(f"Invalid Python in bundle file {canonical}: {exc.msg}.") from exc
        files[canonical] = source
        names.add(insensitive)
    for name in names:
        if any(parent.as_posix() in names for parent in Path(name).parents):
            raise ValueError(f"A bundle filename is also declared as a directory: {name}.")
    entry = manifest["entrypoint"]
    module = entry["module"]
    if not isinstance(module, str) or not isinstance(entry["class_name"], str):
        raise ValueError("The bundle entrypoint must contain a module and class name.")
    entry_file = safe_relative_path(entry.get("code_file") or module.replace(".", "/") + ".py",
                                    label="entrypoint code_file")
    if entry_file.as_posix() not in files:
        raise ValueError("Bundle files do not contain the declared entrypoint.")

    # Imported assertions stay as source material; only local review can grant credit.
    claims = raw.get("imported_verification_history") or manifest["verification_history"]
    if claims:
        manifest["imported_verification_history"] = claims
    manifest["verification_history"] = []
    manifest["safety"]["writes_authorized_default"] = False
    return manifest, files


def _stored_manifest(app_dir: Path) -> tuple[Path, dict] | None:
    assert_unaliased_directory(app_dir, label="integration directory")
    active = assert_unaliased_directory(app_dir / "active", label="active bundle directory")
    directory = active if (active / "manifest.json").is_file() else app_dir
    path = directory / "manifest.json"
    if path.is_symlink():
        raise ValueError("The integration manifest must be a regular file.")
    if not path.is_file():
        return None
    return directory, validate_manifest(json.loads(path.read_text(encoding="utf-8")))


def _stored_files(directory: Path, app_dir: Path) -> dict[str, str]:
    files = {}
    for path in sorted(directory.rglob("*")):
        rel = path.relative_to(directory)
        if (directory == app_dir and rel.parts[0] == "history") or "__pycache__" in rel.parts:
            continue
        if path.is_symlink() or path.is_junction():
            raise ValueError("A stored integration contains a linked file or directory.")
        if path.is_file() and rel.as_posix() != "manifest.json":
            files[rel.as_posix()] = path.read_bytes().decode("utf-8")
    return files


def _reserved_identity(app_id: str, identity: tuple[str, str]) -> bool:
    register = wb.RESEARCH / "docs" / "puma_app_capabilities.json"
    if register.is_file():
        rows = json.loads(register.read_text(encoding="utf-8-sig")).get("applications", [])
        if any(row["id"] == app_id or (
            identity[0] == "android"
            and str(row.get("android_package") or "").casefold() == identity[1]
        ) for row in rows):
            return True
    if identity[0] == "ios" or app_id.startswith("ios_"):
        ios, _ = action_catalog._local_ios_definitions(wb.RESEARCH / "puma", {})
        if any(row["id"] == app_id or _app_identity(row) == identity for row in ios.values()):
            return True
    shipped = _builtin_packs_root()
    if shipped.is_dir():
        for candidate in shipped.iterdir():
            if candidate.is_dir() and not candidate.name.startswith("_"):
                stored = _stored_manifest(candidate)
                if stored and (stored[1]["app_id"] == app_id or _app_identity(stored[1]) == identity):
                    return True
    return False


def _local_package_collision(app_id: str, identity: tuple[str, str], store: Path) -> bool:
    # Reserve a retired identity too; reusing it under a different ID would make
    # exact restoration ambiguous and could break saved scenarios.
    for root in (store, assert_unaliased_directory(store / "_retired", label="retired bundle store")):
        if root.is_dir():
            for candidate in root.iterdir():
                if candidate.is_dir() and candidate.name != app_id and not candidate.name.startswith("_"):
                    stored = _stored_manifest(candidate)
                    if stored and (stored[1]["app_id"] == app_id or _app_identity(stored[1]) == identity):
                        return True
    return False


def _bundle_paths(store: Path, app_id: str) -> tuple[Path, Path]:
    retired = assert_unaliased_directory(store / "_retired", label="retired bundle store")
    return (assert_unaliased_directory(store / app_id, label="integration directory"),
            assert_unaliased_directory(retired / app_id, label="retired integration directory"))


def _review_fields(manifest: dict) -> dict:
    return {
        **{key: manifest[key] for key in ("app_id", "platform", "package", "integration_version", "supported_version")},
        "action_count": len(manifest["actions"]),
        "integration_class": "Custom",
    }


def _import_review(manifest: dict, files: dict, store: Path) -> dict:
    app_id = manifest["app_id"]
    identity = _app_identity(manifest)
    app, retired = _bundle_paths(store, app_id)
    current_app = app if app.exists() else retired
    current = _stored_manifest(current_app)
    current_digest = _bundle_revision(current[1], _stored_files(current[0], current_app)) if current else ""
    candidate_digest = _bundle_revision(manifest, files)
    if _reserved_identity(app_id, identity):
        disposition, reason = "blocked", "This application identity is protected. Native and existing catalogue entries cannot be replaced by importing a bundle."
    elif _local_package_collision(app_id, identity, store):
        disposition, reason = "blocked", "Another Custom integration already owns this application identity."
    elif app.exists() and retired.exists():
        disposition, reason = "blocked", "Both active and retired paths exist for this integration. Review the catalogue before changing it."
    elif current_app.exists() and (not current or candidate_digest != current_digest):
        disposition, reason = "blocked", "Replacing a registered revision requires approved historical source binding."
    elif current:
        disposition, reason = ("duplicate", "This Custom revision is already registered.") if current_app == app else (
            "restore", "Restore the exact retired Custom revision with its original records.")
    else:
        disposition, reason = "new", "Register a standalone Custom application. Only register Python source you have reviewed."
    return {
        **_review_fields(manifest),
        "disposition": disposition,
        "reason": reason,
        "files": sorted(files),
        "dependency_files": sorted(name for name in files if Path(name).name in DEPENDENCY_FILES),
        "review_digest": _review_digest("import", manifest, files, current_digest, disposition),
    }


def preview_integration_bundle(bundle_payload: dict) -> dict:
    """Read the proposed source and current catalogue without installing or running code."""
    manifest, files = _bundle_input(bundle_payload)
    return _import_review(manifest, files, _integration_mutation_root())


def _check_review(review: dict, supplied: str | None, *, replay_digests=()) -> None:
    if supplied is not None and supplied not in (review["review_digest"], *replay_digests):
        raise ValueError("The integration review is stale. Preview the exact operation again.")
    if review["disposition"] == "blocked":
        raise ValueError(review["reason"])


def _require_idle_catalogue() -> None:
    path = wb.DATA / "workbench.sqlite3"
    if not path.is_file():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        checks = {
            "scenario_runs": "SELECT 1 FROM scenario_runs WHERE state IN ('running', 'cancelling') LIMIT 1",
            "scenario_tests": "SELECT 1 FROM scenario_tests WHERE status IN ('in_progress', 'paused') LIMIT 1",
            "jobs": "SELECT 1 FROM jobs WHERE state IN ('RUNNING', 'CANCEL_REQUESTED', 'QUEUED') LIMIT 1",
        }
        if any(db.execute(query).fetchone() for table, query in checks.items() if table in tables):
            raise ValueError("Reconcile active or paused execution before changing the integration catalogue.")


def import_integration_bundle(bundle_payload: dict, *, review_digest: str | None = None) -> dict:
    """Publish a reviewed new Custom bundle, or restore its exact archived revision."""
    manifest, files = _bundle_input(bundle_payload)
    app_id = manifest["app_id"]
    with integration_catalogue_lock():
        store = _integration_mutation_root()
        review = _import_review(manifest, files, store)
        app, retired = _bundle_paths(store, app_id)
        disposition = review["disposition"]
        replay_digests = ()
        if disposition == "duplicate":
            # Retrying a completed new install or restore cannot publish again.
            replay_digests = (
                _review_digest("import", manifest, files, "", "new"),
                _review_digest("import", manifest, files, _bundle_revision(manifest, files), "restore"),
            )
        _check_review(review, review_digest, replay_digests=replay_digests)
        history = (retired if disposition == "restore" else app) / "history"
        history_versions = sorted(path.name for path in history.iterdir()) if history.is_dir() else []
        if disposition != "duplicate":
            _require_idle_catalogue()
            if disposition == "restore":
                retired.rename(app)
            else:
                with tempfile.TemporaryDirectory(prefix="_staging-", dir=store) as stage:
                    staged_app = Path(stage) / app_id
                    active = staged_app / "active"
                    active.mkdir(parents=True)
                    for name, source in files.items():
                        path = contained_path(active, safe_relative_path(name))
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_text(source, encoding="utf-8", newline="")
                    (active / "manifest.json").write_text(
                        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8",
                    )
                    # Exercise the catalogue's static parser before making the
                    # directory visible. No package import or Python execution.
                    try:
                        staged = load_bundle_records(roots=(Path(stage),))
                    except (AttributeError, KeyError, TypeError, ValueError) as exc:
                        raise ValueError("The staged integration contract could not be read by the catalogue.") from exc
                    if app_id not in staged:
                        raise ValueError("The staged integration is missing from the catalogue.")
                    staged_app.rename(app)
            action_catalog.clear_cache()
        return {
            **review,
            "imported": disposition != "duplicate",
            "imported_interruption_rules": [],
            "history_versions": history_versions,
        }


def _removal_review(app_id: str, store: Path) -> dict:
    app, retired = _bundle_paths(store, app_id)
    stored = _stored_manifest(app)
    if not stored:
        if _reserved_identity(app_id, ("android", "")):
            return {"app_id": app_id, "disposition": "blocked", "review_digest": "",
                    "reason": "Native and existing catalogue entries are protected from removal."}
        raise LookupError(f"Custom integration '{app_id}' was not found.")
    directory, manifest = stored
    if (manifest["app_id"] != app_id or retired.exists()
            or _reserved_identity(app_id, _app_identity(manifest))):
        disposition, reason = "blocked", "This Custom revision overlaps a protected or archived identity. Keep its existing binding until independently reviewed."
    else:
        disposition, reason = "remove", "Retire this Custom application from the active catalogue and retain its files and history."
    return {
        **_review_fields(manifest),
        "disposition": disposition,
        "reason": reason,
        "review_digest": _review_digest("remove", manifest, _stored_files(directory, app), disposition),
    }


def preview_integration_removal(app_id: str) -> dict:
    """Review the current Custom identity and exact content selected for retirement."""
    return _removal_review(validate_integration_id(app_id), _integration_mutation_root())


def remove_integration_bundle(app_id: str, *, review_digest: str | None = None) -> dict:
    """Retire a Custom integration without deleting source or altering native registration."""
    app_id = validate_integration_id(app_id)
    with integration_catalogue_lock():
        store = _integration_mutation_root()
        review = _removal_review(app_id, store)
        _check_review(review, review_digest)
        _require_idle_catalogue()
        app, retired = _bundle_paths(store, app_id)
        retired.parent.mkdir(exist_ok=True)
        app.rename(retired)
        action_catalog.clear_cache()
        return {"removed": True, "app_id": app_id}


def discover_device_apps(device_id: str = "", research: Path | None = None) -> dict:
    """Compare installed packages on a device against all supported PUMA integrations."""
    research = research or wb.RESEARCH
    devs = wb.devices()
    dev = next((d for d in devs if d["id"] == device_id), None) or (devs[0] if devs else None)
    defs = action_catalog.definitions(research)
    reg = action_catalog.full_registry(research)
    by_pkg = {d["package"]: d for d in defs.values()}
    reg_by_pkg = {r["package"]: r for r in reg if r.get("package")}
    bundles = load_bundle_records()

    # Read latest per-app compatibility + regression rows from SQLite when available
    inst_db: dict[str, dict] = {}
    if dev:
        with wb.transaction() as db:
            for row in db.execute(
                "SELECT * FROM app_installations WHERE device_id = ? AND epoch_id = ?",
                (dev["id"], dev.get("active_epoch_id") or ""),
            ).fetchall():
                inst_db[row["package"]] = dict(row)

    supported: list[dict] = []
    version_mismatches: list[dict] = []
    unsupported: list[dict] = []

    pkgs = (dev or {}).get("packages") or []
    for p in pkgs:
        pkg_name = str(p.get("package") or "")
        ver = str(p.get("app_version") or "")
        build = str(p.get("app_build") or "")
        d = by_pkg.get(pkg_name)
        db_row = inst_db.get(pkg_name, {})
        if d:
            pinned = d["version"]
            matched = bool(not ver or ver == pinned or ver.startswith(pinned + "."))
            entry = {
                "app_id": d["id"],
                "name": d["name"],
                "package": pkg_name,
                "installed_version": ver or "unknown",
                "installed_build": build,
                "pinned_version": pinned,
                "integration_version": d.get("integration_version", "1.0.0"),
                "matched": matched,
                "regression_state": db_row.get("regression_state", "none"),
                "source_kind": d.get("source_kind", "baseline"),
                "action_count": len(d.get("actions", [])),
                "has_bundle": d["id"] in bundles,
            }
            supported.append(entry)
            if not matched:
                version_mismatches.append(entry)
        else:
            r = reg_by_pkg.get(pkg_name, {})
            unsupported.append({
                "app_id": r.get("id") or re.sub(r"[^a-z0-9]+", "_", (p.get("name") or pkg_name).lower()).strip("_"),
                "name": r.get("name") or p.get("name") or pkg_name,
                "package": pkg_name,
                "installed_version": ver or "unknown",
                "installed_build": build,
                "kind": p.get("kind", "Downloaded"),
                "blockers": list(r.get("limits") or []),
            })

    return {
        "device": {"id": dev["id"], "alias": dev["alias"], "state": dev.get("state", "offline")} if dev else None,
        "supported": supported,
        "version_mismatches": version_mismatches,
        "unsupported": unsupported,
        "total_registered_apps": len(defs),
    }


def scaffold_onboarding_kit(package: str, name: str = "", app_version: str = "", device_id: str = "") -> dict:
    """Generate a ready-to-run PUMA StateGraph skeleton bundle & agent prompt for an unsupported app."""
    pkg = package.strip()
    if "." not in pkg:
        raise ValueError("Enter a valid Android package name (e.g. org.thoughtcrime.securesms).")
    dev = next((d for d in wb.devices() if d["id"] == device_id), None)
    if dev and not app_version:
        pkg_row = next((p for p in (dev.get("packages") or []) if p.get("package") == pkg), None)
        if pkg_row:
            app_version = str(pkg_row.get("app_version") or "")
            name = name or str(pkg_row.get("name") or "")

    display_name = name.strip() or pkg.split(".")[-1].replace("_", " ").title()
    app_id = re.sub(r"[^a-z0-9]+", "_", display_name.lower()).strip("_") or "new_app"
    class_name = re.sub(r"[^a-zA-Z0-9]+", "", display_name.title()) or "NewApp"
    ver = app_version.strip() or "0.0.0-unverified"
    serial_hint = dev.get("serial", "<DEVICE_SERIAL>") if dev else "<DEVICE_SERIAL>"

    agent_prompt = (
        f"Follow ONBOARDING_AGENT.md to onboard Android package '{pkg}' ({display_name}, version {ver}) "
        f"on device '{serial_hint}'. Run tools/app_discovery.py --package {pkg}, capture UI XML/screenshots "
        f"with tools/capture_screen.py, implement real StateGraph states/transitions/@actions only (never invent "
        f"selectors or bypass login/registration/payment gates), verify with tools/verify_state_matrix.py and unit tests, "
        f"and package as a PUMA integration bundle for import into PUMA Canvas."
    )
    py_stub = (
        f'"""PUMA StateGraph skeleton for {display_name} ({pkg})."""\n'
        f"from puma.state_graph.action import action\n"
        f"from puma.state_graph.puma_driver import Platform, supported_version\n"
        f"from puma.state_graph.state import SimpleState\n"
        f"from puma.state_graph.state_graph import StateGraph\n\n"
        f"APPLICATION_PACKAGE = {pkg!r}\n\n\n"
        f"@supported_version({ver!r})\n"
        f"class {class_name}(StateGraph):\n"
        f'    """StateGraph scaffold for {display_name}. Replace selector with verified UI XPath before running."""\n'
        f"    platform = Platform.ANDROID\n\n"
        f"    home_state = SimpleState(\n"
        f"        xpaths=[f'//*[@package={{APPLICATION_PACKAGE!r}}]'],\n"
        f"        initial_state=True,\n"
        f"    )\n\n"
        f"    def __init__(self, device_udid: str, app_package: str = APPLICATION_PACKAGE, **kwargs) -> None:\n"
        f"        super().__init__(device_udid, app_package, **kwargs)\n\n"
        f"    @action(home_state)\n"
        f"    def inspect_home_screen(self) -> bool:\n"
        f'        """Capture active UI tree on the initial screen once selectors are verified."""\n'
        f"        return self.home_state.validate(self.driver)\n"
    )
    manifest = {
        "schema_version": 1,
        "app_id": app_id,
        "name": display_name,
        "platform": "android",
        "package": pkg,
        "integration_version": "0.1.0-scaffold",
        "supported_version": ver,
        "supported_builds": [],
        "entrypoint": {
            "module": f"puma_bundle_{app_id}",
            "class_name": class_name,
            "code_file": f"puma_bundle_{app_id}.py",
        },
        "safety": {
            "requires_account": False,
            "writes_authorized_default": False,
            "account_session_fields": [],
            "human_gates": ["Verify onboarding selectors and any required account login on test handset before marking verified."],
            "blockers": ["Scaffold generated from discovery — physical UI mapping required."],
        },
        "ground_truth": {"records_gtl": True, "captures_screenshots": True, "evidence_notes": "Generated onboarding scaffold."},
        "actions": [{
            "id": "inspect_home_screen",
            "label": "Inspect home screen",
            "description": "Scaffold verification placeholder; map real UI selectors via capture_screen.py.",
            "kind": "action",
            "entry_state": "home_state",
            "end_state": "home_state",
            "self_navigating": True,
            "navigation_mode": "decorator",
            "effect": "read_only",
            "fields": [],
            "preconditions": ["App installed and foregrounded"],
            "postconditions": ["Remains on home_state"],
            "assertions": ["bool"],
        }],
        "verification_history": [{
            "integration_version": "0.1.0-scaffold",
            "app_version": ver,
            "status": "unverified",
            "recorded_at": wb.now(),
            "device_model": dev.get("model", "") if dev else "",
            "pass_rate": 0.0,
            "notes": "Initial generated scaffold — unverified on physical hardware.",
        }],
    }
    return {
        "bundle": {"schema_version": 1, "manifest": manifest, "files": {f"puma_bundle_{app_id}.py": py_stub}},
        "agent_prompt": agent_prompt,
        "commands": [
            f".\\puma\\.venv\\Scripts\\python.exe ..\\tools\\app_discovery.py -s {serial_hint} --package {pkg} --json",
            f".\\puma\\.venv\\Scripts\\python.exe ..\\tools\\capture_screen.py --out exploration\\{app_id} --name 01_initial",
            f".\\puma\\.venv\\Scripts\\python.exe ..\\tools\\verify_state_matrix.py --module <module> --cls {class_name} --xml-dir exploration\\{app_id}",
        ],
    }


def _compat_records_path() -> Path:
    return wb.DATA / "compatibility_records.json"


def _load_compat_records() -> dict[str, dict]:
    p = _compat_records_path()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_compat_records(records: dict[str, dict]) -> None:
    p = _compat_records_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


def _compat_record_key(app_id: str, installed_ver: str, pinned_ver: str, commit: str) -> str:
    return f"{app_id}::{pinned_ver}::{installed_ver or pinned_ver}::{(commit or 'none')[:12]}"


def list_compatibility_history(app_id: str = "") -> list[dict]:
    """Return preserved historical compatibility verification records across versions."""
    recs = list(_load_compat_records().values())
    if app_id:
        recs = [r for r in recs if r.get("app_id") == app_id]
    recs.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
    return recs


def _derive_version_status(installed_ver: str, pinned_ver: str) -> tuple[str, bool]:
    if not installed_ver:
        return "version_unknown", False
    matched = installed_ver == pinned_ver
    return ("version_matched" if matched else "version_drift"), matched


def _safe_int_ver_status_label(version_status: str) -> str:
    return {
        "version_matched": "Version matches verified integration",
        "version_drift": "Version drift detected",
        "version_unknown": "Installed version unverified on device",
    }.get(version_status, version_status)


def _compat_status_label(status: str, exploratory: bool = False) -> str:
    base = {
        "compatibility_unverified": "Compatibility unverified",
        "regression_pending": "Regression test pending",
        "regression_passed": "Regression test passed",
        "regression_failed": "Regression test failed",
        "regression_blocked": "Regression test blocked",
    }.get(status, status)
    return f"Exploratory ({base})" if exploratory and status != "compatibility_unverified" else base


def run_integration_regression(app_id: str, device_id: str = "", mode: str = "offline") -> dict:
    """Evaluate integration contract soundness, version alignment, and real recorded compatibility tests.

    Never marks unattempted actions as failed due to version drift alone.
    """
    defs = action_catalog.definitions(wb.RESEARCH)
    app_def = defs.get(app_id)
    if not app_def:
        raise LookupError(f"Integration '{app_id}' is not registered.")
    models = action_catalog.app_state_models(wb.RESEARCH)
    model = models.get(app_id, {})
    devs = wb.devices()
    dev = next((d for d in devs if d["id"] == device_id), None)

    installed_ver = ""
    if dev:
        pkg_row = next((p for p in (dev.get("packages") or []) if p.get("package") == app_def["package"]), None)
        installed_ver = str((pkg_row or {}).get("app_version") or "")

    version_status, version_matched = _derive_version_status(installed_ver, app_def["version"])
    exploratory = bool(installed_ver and not version_matched)

    records = _load_compat_records()
    rec_key = _compat_record_key(app_id, installed_ver, app_def["version"], app_def.get("commit", ""))
    cur_record = records.get(rec_key) or {}
    action_runs: dict[str, dict] = cur_record.get("action_results") or {}

    contract_errors: list[dict] = []
    failing_actions: list[dict] = []
    passing_actions: list[str] = []
    blocked_actions: list[dict] = []
    pending_actions: list[str] = []
    action_statuses: list[dict] = []

    is_sg = bool(model.get("is_state_graph"))
    for act in app_def["actions"]:
        aid = act["id"]
        sp = (model.get("actions") or {}).get(aid, {})
        has_contract = not (sp.get("navigation_mode") == "unknown" and not is_sg)
        run_info = action_runs.get(aid)

        if not has_contract:
            contract_status = "contract_missing"
            contract_errors.append({
                "action_id": aid,
                "label": act["label"],
                "reason": "Legacy non-StateGraph integration lacks state contracts.",
            })
        else:
            contract_status = "valid"

        if run_info:
            tst = str(run_info.get("status") or "pending")
            reason = str(run_info.get("reason") or "")
            if tst == "passed":
                passing_actions.append(aid)
            elif tst == "failed":
                failing_actions.append({
                    "action_id": aid,
                    "label": act["label"],
                    "reason": reason or "Physical execution failed.",
                    "exception_type": run_info.get("exception_type", ""),
                    "exception_message": run_info.get("exception_message", ""),
                    "appium_error": run_info.get("appium_error", ""),
                    "duration_ms": run_info.get("duration_ms"),
                    "run_id": run_info.get("run_id", ""),
                    "screenshot_url": run_info.get("screenshot_url", ""),
                })
            elif tst == "blocked":
                blocked_actions.append({"action_id": aid, "label": act["label"], "reason": reason})
            else:
                pending_actions.append(aid)
        else:
            tst = "pending" if (not is_sg or version_status == "version_drift") else "unattempted"
            pending_actions.append(aid)
            reason = (
                f"Version drift ({installed_ver} vs pinned {app_def['version']}) — physical compatibility test pending."
                if version_status == "version_drift"
                else "Not physically tested on this build yet."
            )

        action_statuses.append({
            "action_id": aid,
            "label": act["label"],
            "contract_status": contract_status,
            "test_status": tst,
            "exploratory": bool(run_info.get("exploratory")) if run_info else exploratory,
            "reason": reason,
            "duration_ms": run_info.get("duration_ms") if run_info else None,
            "run_id": run_info.get("run_id", "") if run_info else "",
            "screenshot_url": run_info.get("screenshot_url", "") if run_info else "",
            "exception_type": run_info.get("exception_type", "") if run_info else "",
            "exception_message": run_info.get("exception_message", "") if run_info else "",
        })

    if failing_actions or contract_errors:
        status = "regression_failed"
    elif mode == "physical" and dev and dev.get("state") != "device":
        status = "regression_blocked"
        blocked_actions.append({"action_id": "_device", "label": "Device", "reason": f"Handset '{dev['alias']}' is {dev.get('state', 'offline')}."})
    elif len(passing_actions) == len(app_def["actions"]) and len(app_def["actions"]) > 0 and version_matched:
        status = "regression_passed"
    elif len(blocked_actions) > 0 and len(passing_actions) == 0:
        status = "regression_blocked"
    elif len(passing_actions) > 0 or version_status == "version_drift":
        status = "regression_pending"
    else:
        status = "compatibility_unverified"

    total = max(1, len(app_def["actions"]))
    tested_count = len(passing_actions) + len(failing_actions)
    pass_rate = round(len(passing_actions) / len(passing_actions), 3) if tested_count and len(failing_actions) == 0 else (
        round(len(passing_actions) / tested_count, 3) if tested_count else 0.0
    )

    if dev:
        reg_db_state = (
            "verified" if status == "regression_passed"
            else "failed" if status == "regression_failed"
            else "exploratory" if (exploratory and passing_actions)
            else "review_required" if version_status == "version_drift"
            else "unverified"
        )
        with wb.transaction() as db:
            db.execute(
                """UPDATE app_installations SET regression_state = ?, compatibility_state = ?
                   WHERE device_id = ? AND epoch_id = ? AND package = ?""",
                (reg_db_state,
                 "matched" if version_matched else ("unknown" if version_status == "version_unknown" else "mismatch"),
                 dev["id"], dev.get("active_epoch_id") or "", app_def["package"]),
            )

    return {
        "app_id": app_id,
        "name": app_def["name"],
        "package": app_def["package"],
        "pinned_version": app_def["version"],
        "installed_version": installed_ver or "Not observed",
        "version_matched": version_matched,
        "version_status": version_status,
        "version_status_label": _safe_int_ver_status_label(version_status),
        "compatibility_status": status,
        "status": status,
        "status_label": _compat_status_label(status, exploratory),
        "exploratory": exploratory,
        "is_state_graph": is_sg,
        "total_actions": len(app_def["actions"]),
        "tested_count": tested_count,
        "pass_rate": pass_rate,
        "passing_actions": passing_actions,
        "failing_actions": failing_actions,
        "blocked_actions": blocked_actions,
        "pending_actions": pending_actions,
        "contract_errors": contract_errors,
        "action_statuses": action_statuses,
        "history": list_compatibility_history(app_id),
        "checked_at": wb.now(),
    }


def run_physical_compatibility_test(app_id: str, device_id: str = "", **kwargs) -> dict:
    # Keep mutation and launch from resolving a different active revision.
    with integration_catalogue_lock():
        return _run_physical_compatibility_test(app_id, device_id, **kwargs)


def _run_physical_compatibility_test(
    app_id: str,
    device_id: str = "",
    *,
    scope: str = "scenario",
    action_id: str = "",
    scenario: dict | None = None,
    confirm_artefacts: bool = False,
    allow_drifted: bool = False,
    allow_state_changing: bool = False,
    inputs_override: dict[str, Any] | None = None,
    test_executor=None,
    batch_id="",
    stop=None,
    progress=None,
) -> dict:
    """Execute bounded physical compatibility tests using PUMA StateGraph infrastructure.

    Scopes: 'single', 'scenario', or 'all_eligible'.
    Never silently bumps pinned versions or approves untested actions.
    """
    import scenario_engine

    devs = {d["id"]: d for d in wb.devices()}
    dev = devs.get(device_id)
    if not dev:
        raise ValueError("Select a registered handset before running compatibility tests.")
    dev_origin = str(dev.get("device_origin") or ("synthetic" if dev.get("is_synthetic") else "unknown")).lower()
    if dev.get("is_synthetic") or dev_origin == "synthetic" or dev.get("transport") == "Simulated fixture":
        raise PermissionError("Compatibility execution is blocked for synthetic fixtures.")
    if int(dev.get("pending_reconciliation_count") or 0) > 0:
        raise PermissionError(f"Device '{dev.get('alias', device_id)}' has unresolved identity ambiguity.")
    if test_executor is None and dev_origin != "physical":
        raise PermissionError(
            f"Physical compatibility execution requires live hardware discovery for '{dev.get('alias', device_id)}' (origin={dev_origin})."
        )
    defs = action_catalog.definitions(wb.RESEARCH)
    app_def = defs.get(app_id)
    if not app_def:
        raise LookupError(f"Integration '{app_id}' is not registered.")
    models = action_catalog.app_state_models(wb.RESEARCH)
    model = models.get(app_id, {})
    specs = model.get("actions") or {}
    transport_ready = test_executor is not None or (
        dev.get("state") == "device" and wb.appium_health().get("ready")
    )

    pkgs = dev.get("packages") or []
    pkg_row = next((p for p in pkgs if p.get("package") == app_def["package"]), None)
    installed_ver = str((pkg_row or {}).get("app_version") or "")
    if pkgs and not pkg_row:
        raise ValueError(f"{app_def['name']} ({app_def['package']}) is not installed on '{dev['alias']}'.")
    version_status, version_matched = _derive_version_status(installed_ver, app_def["version"])
    exploratory = bool(installed_ver and not version_matched)

    if exploratory and not allow_drifted:
        raise PermissionError(
            f"Version drift detected: installed {installed_ver} differs from pinned {app_def['version']}. "
            "Enable 'Exploratory compatibility mode' to run bounded compatibility checks without changing the pinned version."
        )

    scn = scenario_engine.normalize_scenario(scenario or {"name": f"Compat {app_def['name']}", "nodes": [], "edges": []})
    scn_nodes_for_app = [n for n in scn["nodes"] if n.get("app_id") == app_id and n.get("kind") == "action"]
    act_map = {a["id"]: a for a in app_def["actions"]}

    candidates: list[dict] = []
    if scope == "single":
        if not action_id or action_id not in act_map:
            raise ValueError(f"Select a valid action for {app_def['name']}.")
        match_node = next((n for n in scn_nodes_for_app if n["action_id"] == action_id), None)
        base_inputs = dict(match_node["inputs"]) if match_node else {}
        if isinstance(inputs_override, dict):
            base_inputs.update({k: str(v) for k, v in inputs_override.items() if v is not None})
        candidates.append({"action_id": action_id, "node": match_node, "inputs": base_inputs})
    elif scope == "scenario":
        if not scn_nodes_for_app:
            raise ValueError(f"Current scenario has no {app_def['name']} action nodes. Pick 'Single action' or 'All eligible'.")
        seen = set()
        for n in scn_nodes_for_app:
            if n["action_id"] not in seen and n["action_id"] in act_map:
                seen.add(n["action_id"])
                candidates.append({"action_id": n["action_id"], "node": n, "inputs": dict(n.get("inputs") or {})})
    elif scope == "all_eligible":
        for act in app_def["actions"]:
            match_node = next((n for n in scn_nodes_for_app if n["action_id"] == act["id"]), None)
            candidates.append({"action_id": act["id"], "node": match_node, "inputs": dict((match_node or {}).get("inputs") or {})})
    else:
        raise ValueError(f"Unknown compatibility test scope {scope!r}.")

    records = _load_compat_records()
    rec_key = _compat_record_key(app_id, installed_ver, app_def["version"], app_def.get("commit", ""))
    rec_entry = records.get(rec_key) or {
        "record_id": rec_key,
        "app_id": app_id,
        "name": app_def["name"],
        "package": app_def["package"],
        "pinned_version": app_def["version"],
        "installed_version": installed_ver or app_def["version"],
        "integration_commit": app_def.get("commit", ""),
        "exploratory": exploratory,
        "action_results": {},
        "updated_at": wb.now(),
    }

    exec_fn = test_executor or scenario_engine._default_node_executor
    session_profile = wb.device_app_profile(dev["id"], app_def["package"])
    run_batch_id = batch_id or f"compat-{uuid.uuid4().hex}"
    stop = stop or scenario_engine.ExecutionStop()
    if not transport_ready:
        stop.block_transport()
    batch_results = []
    assessments = {}
    serials = [dev.get("serial", "")]
    for candidate in candidates:
        target_id = (candidate["node"] or {}).get("target_device_id")
        if target_id:
            serials.append(devs.get(target_id, {}).get("serial", ""))
    from device_ownership import claim_devices
    def publish(result):
        batch_results.append(result)
        if result["status"] in {"passed", "failed"} or (
            result["status"] == "blocked" and not rec_entry["action_results"].get(result["action_id"])
        ):
            assessments[result["action_id"]] = result
        if progress:
            progress(current_action=None, actions=list(batch_results), total=len(candidates))

    with claim_devices(serials):
        for cand in candidates:
            aid = cand["action_id"]
            act = act_map[aid]
            sp = specs.get(aid, {})
            if stop.is_set() or stop.transport_failed:
                publish({"action_id": aid, "status": "not_attempted", "attempted": False,
                         "reason": "Stopped before dispatch." if stop.is_set() else "Transport loss halted further dispatch."})
                continue
            if progress:
                progress(current_action=aid, total=len(candidates))
            is_mutating = sp.get("effect") == "state_changing" or bool(act.get("requires_recipient")) or act.get("kind") == "action" and any(
                tok in aid for tok in ("create_", "delete_", "remove_", "restore_", "send_", "reply_", "move_", "copy_", "rename_", "edit_", "clear_")
            )
            missing_req = [
                f["label"] for f in act.get("fields", [])
                if f.get("required") and not str(cand["inputs"].get(f["name"]) or "").strip()
            ]
            # Authorization gate for mutating or recipient actions
            if is_mutating and not confirm_artefacts:
                publish({
                    "action_id": aid,
                    "label": act["label"],
                    "status": "blocked",
                    "exploratory": exploratory,
                    "reason": "Authorisation required before testing actions that create artefacts, send messages, or mutate state.",
                    "tested_at": wb.now(), "attempted": False,
                })
                continue
            if scope == "all_eligible" and is_mutating and not allow_state_changing:
                publish({
                    "action_id": aid,
                    "label": act["label"],
                    "status": "blocked",
                    "exploratory": exploratory,
                    "reason": "Skipped mutating action in safe eligibility scan (enable state-changing test option to run).",
                    "tested_at": wb.now(), "attempted": False,
                })
                continue
            if missing_req:
                publish({
                    "action_id": aid,
                    "label": act["label"],
                    "status": "blocked",
                    "exploratory": exploratory,
                    "reason": f"Missing required input(s): {', '.join(missing_req)}.",
                    "tested_at": wb.now(), "attempted": False,
                })
                continue
            if act.get("requires_recipient") and str(session_profile.get("writes_authorized", "")).lower() != "true":
                publish({
                    "action_id": aid,
                    "label": act["label"],
                    "status": "blocked",
                    "exploratory": exploratory,
                    "reason": "Recipient writes are not authorized on this handset profile.",
                    "tested_at": wb.now(), "attempted": False,
                })
                continue

            synth_node = copy.deepcopy(cand["node"]) if cand["node"] else {
                "id": f"cmp-{aid}",
                "kind": act.get("kind", "action"),
                "app_id": app_id,
                "action_id": aid,
                "label": act["label"],
                "device_id": dev["id"],
                "inputs": cand["inputs"],
                "session_inputs": {},
                "timing": {"timeout_s": 120, "delay_before_ms": 0},
                "preconditions": {"require_app_version": not exploratory},
                "ground_truth": {"capture_screenshot": True, "record_gtl": True},
                "assertions": {"check": "manual", "target": "", "expected": ""},
                "overrides": ["require_app_version"] if exploratory else [],
            }
            synth_node["device_id"] = dev["id"]
            synth_node["inputs"] = cand["inputs"]
            if exploratory:
                synth_node.setdefault("preconditions", {})["require_app_version"] = False
                if "require_app_version" not in synth_node.get("overrides", []):
                    synth_node.setdefault("overrides", []).append("require_app_version")
            synth_scn = {
                **scn,
                "nodes": [synth_node] if not cand["node"] else [
                    synth_node if n["id"] == synth_node["id"] else n for n in scn["nodes"]
                ],
            }
            t0 = time.monotonic()
            node_out = wb.DATA / "executions" / f"{run_batch_id}_{aid}"
            attempted = False
            try:
                cfg = scenario_engine.compile_node_config(
                    synth_node, synth_scn, devs, 1,
                    runtime_outputs={}, runtime_states={}, strict_runtime=False,
                )
                cfg["policies"]["require_app_version"] = not exploratory
                if exploratory:
                    cfg["exploratory_installation"] = {
                        "version": installed_ver,
                        "build": next((p.get("app_build", "") for p in dev.get("packages", [])
                                       if p["package"] == app_def["package"]), ""),
                    }
                    target = devs.get(synth_node.get("target_device_id"))
                    if target:
                        installed = next((p for p in target.get("packages") or []
                                          if p["package"] == app_def["package"]), {})
                        if not installed.get("app_version") or not target.get("serial"):
                            raise PermissionError("Observe the target installation before exploratory testing.")
                        cfg["exploratory_target_installation"] = {
                            "serial": target["serial"], "version": installed["app_version"],
                            "build": installed.get("app_build", ""),
                        }
                scenario_engine._admit_dispatch(stop)
                attempted = True
                completion = exec_fn(cfg, dev.get("serial", ""), node_out, int(cfg["policies"].get("timeout_s", 120)), stop)
                rc, out_log = completion
            except scenario_engine.DispatchPrevented:
                publish({"action_id": aid, "status": "not_attempted", "attempted": False, "reason": "Stopped before dispatch."})
                continue
            except Exception as err:
                completion = None
                rc, out_log = None, f"{type(err).__name__}: {err}"
            dur_ms = int((time.monotonic() - t0) * 1000)

            if not attempted:
                publish({"action_id": aid, "label": act["label"], "status": "blocked", "attempted": False,
                         "reason": "The action could not be compiled.", "detail": out_log[-2500:]})
                continue
            result = scenario_engine._result_for_execution(
                node_out, synth_node, cfg, dev, dev.get("serial", ""), cfg.get("provenance") or {},
                rc, out_log, dur_ms, cancelled=stop.is_set(),
                termination_reason=getattr(completion, "termination_reason", ""),
            )
            diag = result.diagnostics
            if diag.get("transport_failure"):
                stop.block_transport()
            verdict = result.verdict
            status = {
                "passed": "passed", "failed": "failed", "cancelled": "not_attempted",
            }.get(verdict, "inconclusive")
            publish({
                "action_id": aid, "label": act["label"], "status": status, "exploratory": exploratory,
                "attempted": result.disposition not in {"pre_activity_not_started", "transport_unavailable", "cancelled"},
                "reason": result.message, "execution_disposition": result.disposition,
                "exception_type": diag["exception_type"], "exception_message": diag["exception_message"],
                "appium_error": diag["appium_error"], "duration_ms": dur_ms, "run_id": result.run_id,
                "screenshot_url": diag["screenshot_url"], "gtl_log": out_log[-2500:], "tested_at": wb.now(),
            })

    rec_entry["updated_at"] = wb.now()
    rec_entry["action_results"].update(assessments)
    records[rec_key] = rec_entry
    _save_compat_records(records)

    return run_integration_regression(app_id, device_id=device_id, mode="physical") | {
        "batch_id": run_batch_id, "batch_results": batch_results,
        "shared_transport_failed": stop.transport_failed,
        "batch_status": "inconclusive" if stop.transport_failed or (
            stop.is_set() and any(item.get("execution_disposition") in {"uncertain_outcome", "partial_completion"}
                                  for item in batch_results)
        ) else "stopped" if stop.is_set() else "completed",
    }


def generate_repair_commission(app_id: str, device_id: str = "") -> dict:
    """Generate a targeted AI coding-agent repair commission grounded in demonstrated test evidence."""
    reg_res = run_integration_regression(app_id, device_id=device_id, mode="offline")
    defs = action_catalog.definitions(wb.RESEARCH)
    app_def = defs[app_id]
    devs = wb.devices()
    dev = next((d for d in devs if d["id"] == device_id), None)
    serial_hint = dev.get("serial", "<DEVICE_SERIAL>") if dev else "<DEVICE_SERIAL>"

    if reg_res["failing_actions"]:
        lines = []
        for f in reg_res["failing_actions"]:
            lines.append(
                f"- **`{f['action_id']}`** ({f.get('label', f['action_id'])}): {f['reason']}\n"
                + (f"  - Exception: `{f['exception_type']}: {f['exception_message']}`\n" if f.get("exception_type") else "")
                + (f"  - Appium error: `{f['appium_error']}`\n" if f.get("appium_error") else "")
                + (f"  - Run ID: `{f['run_id']}` · Duration: {f.get('duration_ms', '—')}ms\n" if f.get("run_id") else "")
            )
        diag_block = "\n".join(lines)
        evidence_note = f"Based on **{len(reg_res['failing_actions'])} demonstrated failure(s)** across {reg_res['tested_count']} tested actions."
    elif reg_res["contract_errors"]:
        diag_block = "\n".join(f"- `{c['action_id']}`: {c['reason']}" for c in reg_res["contract_errors"])
        evidence_note = "Based on static StateGraph contract defects."
    else:
        diag_block = (
            f"- **No physical test failures demonstrated yet** ({reg_res['tested_count']}/{reg_res['total_actions']} actions tested).\n"
            f"- **Version status**: `{reg_res['version_status_label']}` (`{reg_res['installed_version']}` vs pinned `{reg_res['pinned_version']}`).\n"
            f"- Run targeted physical compatibility tests on `{serial_hint}` first so any repair targets observed failures."
        )
        evidence_note = "Preliminary commission (version alignment only — no runtime failures demonstrated yet)."

    prompt = (
        f"# PUMA Integration Repair Commission: {app_def['name']} ({app_def['package']})\n\n"
        f"- **Target Device**: {dev['alias'] if dev else 'Authorized test device'} (`{serial_hint}`)\n"
        f"- **Pinned PUMA Version**: `{reg_res['pinned_version']}` · Commit: `{app_def.get('commit', '')[:12]}`\n"
        f"- **Observed Installed Version**: `{reg_res['installed_version']}` (`{reg_res['version_status_label']}`)\n"
        f"- **Integration Module**: `{app_def['module']}.{app_def['class_name']}`\n"
        f"- **Compatibility Status**: `{reg_res['status_label']}` ({len(reg_res['passing_actions'])} passed, {len(reg_res['failing_actions'])} failed, {len(reg_res['pending_actions'])} unattempted/pending)\n"
        f"- **Diagnostic Basis**: {evidence_note}\n\n"
        f"## Observed Failures & Diagnostics\n{diag_block}\n\n"
        f"## Required Agent Steps (Retain Prior Version History)\n"
        f"1. Follow `ONBOARDING_AGENT.md`: capture updated screens with `tools/capture_screen.py` on `{serial_hint}`.\n"
        f"2. Repair only verified failing selectors (`xpaths.py`) or `StateGraph` transitions for `{reg_res['installed_version']}` without altering untested pinned history.\n"
        f"3. Run `tools/verify_state_matrix.py` (0 collisions) and unit tests (`python -m unittest discover test`).\n"
        f"4. Verify repaired actions physically with synthetic test data and preserve historical compatibility records.\n"
    )
    return {
        "app_id": app_id,
        "regression": reg_res,
        "commission_markdown": prompt,
    }
