"""Upstream NFI PUMA (pumapy) AST + signature inventory and parity CI gate.

Reads pinned ``NetherlandsForensicInstitute/puma`` sources strictly read-only,
cross-checks installed ``pumapy`` metadata and signatures without side effects,
compares against the live PUMA Canvas catalogue (``action_catalog`` and
``presentation_catalog``), and emits three machine-readable parity artefacts:

1. ``docs/parity/PUMAPY_API_INVENTORY.json`` (operation-level inventory)
2. ``docs/parity/PUMAPY_PARAMETER_MATRIX.csv`` (parameter and option matrix)
3. ``docs/parity/PUMAPY_WORKFLOW_MATRIX.csv`` (multi-step stateful workflows)
"""

from __future__ import annotations

import ast
import csv
import enum
import hashlib
import importlib
import importlib.metadata
import inspect
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "parity"
DEFAULT_PINNED_VERSION = "7.1.0"
DEFAULT_PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
UPSTREAM_BLOB_BASE = "https://github.com/NetherlandsForensicInstitute/puma/blob"

DRIVER_LOCATION_ROUTE_METHODS: tuple[str, ...] = (
    "set_location",
    "reset_location",
    "start_route_with_points",
    "start_route_with_gpx",
    "start_route_with_queries",
    "update_route_speed",
    "is_route_finished",
    "wait_until_route_finished",
    "stop_route",
)

PRIVATE_ACTION_BACKING_MAP: dict[tuple[str, str], str] = {
    ("settings", "_set_brightness"): "set_brightness",
    ("settings", "_set_screen_timeout"): "set_screen_timeout",
    ("slack", "_send_picture"): "send_picture",
    ("slack", "_get_messages"): "get_messages",
}

ANDROID_INTERNAL_HELPERS: frozenset[str] = frozenset({
    "is_supported_version",
    "recover_state",
    "open_more_options",
    "open_external_compose",
    "currently_at_homescreen",
    "currently_in_conversation_overview",
    "currently_in_conversation",
    "return_to_homescreen",
    "get_conversation_row_elements",
    "navigate_to_call_tab",
    "open_settings_you",
    "get_route_simulator",
})

VERIFICATION_PREDICATES: frozenset[str] = frozenset({
    "is_message_marked_sent",
    "is_message_marked_delivered",
    "is_message_marked_not_delivered",
    "is_message_marked_read",
    "in_connected_call",
    "group_exists",
    "is_page_title",
})

LEGACY_APP_IDS: frozenset[str] = frozenset({"whatsapp_business"})

PARAMETER_CSV_COLUMNS: tuple[str, ...] = (
    "operation_id",
    "platform",
    "app_id",
    "method",
    "param_name",
    "python_annotation",
    "canvas_kind",
    "units",
    "omitted_vs_null",
    "default_raw",
    "default_display",
    "zero_negative_handling",
    "min_bound",
    "max_bound",
    "enum_members",
    "valid_combinations",
    "conditional_visibility",
    "collection_ordering",
    "constraints",
    "output_mapping",
    "canvas_exposed",
    "round_trip_status",
    "unsupported_or_gap_reason",
)

WORKFLOW_CSV_COLUMNS: tuple[str, ...] = (
    "workflow_id",
    "platform",
    "app_ids",
    "operations",
    "session_lifetime",
    "state_carried",
    "cleanup_required",
    "simulated_location",
    "canvas_preset_id",
    "canvas_status",
    "notes",
)

# Known parameter-level upstream units (derived from pinned docstrings).
UPSTREAM_UNITS: dict[tuple[str, str], str] = {
    ("duration", "google_camera"): "seconds",
    ("duration", "open_camera"): "seconds",
    ("duration", "telegram"): "seconds",
    ("duration", "whatsapp"): "seconds",
    ("duration", "ios_messages"): "seconds",
    ("duration", "ios_whatsapp"): "seconds",
    ("duration", "whatsapp_business"): "milliseconds",
    ("time_to_wait", "google_maps"): "seconds",
    ("timeout", "google_play_store"): "seconds",
    ("timeout", "ios_app_store"): "seconds",
    ("timeout", "ios_whatsapp"): "seconds",
    ("timeout", "driver"): "seconds",
    ("timeout", "framework"): "seconds",
    ("implicit_wait", "whatsapp"): "seconds",
    ("implicit_wait", "ios_messages"): "seconds",
    ("implicit_wait", "ios_whatsapp"): "seconds",
    ("implicit_wait", "driver"): "seconds",
    ("percentage", "settings"): "percent (0-100)",
    ("seconds", "settings"): "seconds",
    ("seconds", "ios_settings"): "seconds",
    ("speed", "google_maps"): "km/h",
    ("speed", "ios_apple_maps"): "km/h",
    ("speed", "driver"): "km/h",
    ("variance_absolute", "driver"): "km/h",
    ("variance_relative", "driver"): "ratio (0.0-1.0+)",
    ("latitude", "driver"): "degrees",
    ("longitude", "driver"): "degrees",
    ("altitude", "driver"): "metres",
    ("zoom_amount", "open_camera"): "scroll-bar fraction (0.0-1.0)",
    ("location_update_interval", "framework"): "seconds",
}

LIMITATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("simulator_restriction", re.compile(r"\bsimulator\b", re.I)),
    ("real_device_only", re.compile(r"real device|physical iPhone", re.I)),
    ("english_locale", re.compile(r"\bEnglish\b")),
    ("osm_osrm_online", re.compile(r"OpenStreetMap|OSRM|nominatim", re.I)),
    ("mock_location", re.compile(r"mock location|spoof", re.I)),
    ("search_cell_locator", re.compile(r"SearchCell", re.I)),
    ("todo_unverified", re.compile(r"TODO:?\s*not verified|not verified on a device", re.I)),
    ("deprecated", re.compile(r"@deprecated|deprecated since", re.I)),
    ("ocr_dependency", re.compile(r"\bOCR\b")),
    ("pixel_layout_only", re.compile(r"Google Pixel|Pixel device", re.I)),
    ("itunes_lookup_online", re.compile(r"itunes\.apple\.com|look up the App Store id", re.I)),
    ("face_id_lock", re.compile(r"Face ID", re.I)),
    ("ffmpeg_required", re.compile(r"\bffmpeg\b", re.I)),
)


def resolve_research_root(research_root: Path | str | None = None) -> Path:
    """Resolve the read-only staging/research root containing ``puma/``.

    Priority: explicit argument, ``PUMA_RESEARCH_ROOT``, sibling directory of
    the Canvas repository containing ``puma/``.
    """
    candidates: list[Path] = []
    if research_root is not None and str(research_root).strip():
        candidates.append(Path(research_root).expanduser())
    env_raw = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env_raw:
        env_path = Path(env_raw).expanduser()
        if env_path not in candidates:
            candidates.append(env_path)
    sibling = REPO_ROOT.parent
    if sibling not in candidates:
        candidates.append(sibling)
    for cand in candidates:
        if (cand / "puma" / "puma").is_dir():
            return cand.resolve()
    return candidates[0].resolve() if candidates else sibling.resolve()


def _is_action_decorator(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Name):
        return target.id == "action"
    return isinstance(target, ast.Attribute) and target.attr == "action"


def _decorator_basename(dec: ast.expr) -> str:
    target = dec.func if isinstance(dec, ast.Call) else dec
    return getattr(target, "id", None) or getattr(target, "attr", None) or ast.unparse(target)


def _decorator_state_args(fn: ast.FunctionDef) -> tuple[str, str]:
    for dec in fn.decorator_list:
        if _is_action_decorator(dec) and isinstance(dec, ast.Call):
            entry = ast.unparse(dec.args[0]) if dec.args else ""
            if not entry:
                for kw in dec.keywords:
                    if kw.arg == "state":
                        entry = ast.unparse(kw.value)
            end = ""
            if len(dec.args) >= 2:
                end = ast.unparse(dec.args[1])
            for kw in dec.keywords:
                if kw.arg == "end_state":
                    end = ast.unparse(kw.value)
            return entry, end or entry
    return "", ""


def _parse_docstring_fields(doc: str) -> tuple[str, dict[str, str], str]:
    if not doc:
        return "", {}, ""
    lines = [ln.strip() for ln in doc.splitlines()]
    summary_parts: list[str] = []
    params: dict[str, str] = {}
    ret_parts: list[str] = []
    cur_key = ""
    cur_target = "summary"
    for line in lines:
        if not line:
            if cur_target == "summary" and summary_parts:
                cur_target = "body"
            continue
        m_param = re.match(r"^:param\s+([a-zA-Z0-9_]+):\s*(.*)$", line)
        m_ret = re.match(r"^:return\s*:?\s*(.*)$", line)
        if m_param:
            cur_target = "param"
            cur_key = m_param.group(1)
            params[cur_key] = m_param.group(2).strip()
        elif m_ret:
            cur_target = "return"
            cur_key = ""
            if m_ret.group(1).strip():
                ret_parts.append(m_ret.group(1).strip())
        elif line.startswith((":raises", ":rtype", ":type")):
            cur_target = "other"
            cur_key = ""
        elif cur_target == "summary":
            summary_parts.append(line)
        elif cur_target == "param" and cur_key:
            params[cur_key] = (params[cur_key] + " " + line).strip()
        elif cur_target == "return":
            ret_parts.append(line)
    summary = " ".join(summary_parts)[:360]
    return summary, params, " ".join(ret_parts)[:300]


def _extract_params(fn: ast.FunctionDef, *, is_method: bool) -> list[dict[str, Any]]:
    args = fn.args
    regular = list(args.args)
    aligned: list[ast.expr | None] = [None] * (len(regular) - len(args.defaults)) + list(args.defaults)
    start_idx = 1 if is_method and regular and regular[0].arg in {"self", "cls"} else 0
    params: list[dict[str, Any]] = []
    for node, default in zip(regular[start_idx:], aligned[start_idx:]):
        params.append({
            "name": node.arg,
            "kind": "positional_or_keyword",
            "annotation": ast.unparse(node.annotation) if node.annotation else "",
            "default_raw": ast.unparse(default) if default is not None else "",
            "has_default": default is not None,
            "required": default is None,
        })
    if args.vararg is not None:
        params.append({
            "name": f"*{args.vararg.arg}",
            "kind": "var_positional",
            "annotation": ast.unparse(args.vararg.annotation) if args.vararg.annotation else "",
            "default_raw": "",
            "has_default": False,
            "required": False,
        })
    for node, default in zip(args.kwonlyargs, args.kw_defaults):
        params.append({
            "name": node.arg,
            "kind": "keyword_only",
            "annotation": ast.unparse(node.annotation) if node.annotation else "",
            "default_raw": ast.unparse(default) if default is not None else "",
            "has_default": default is not None,
            "required": default is None,
        })
    if args.kwarg is not None:
        params.append({
            "name": f"**{args.kwarg.arg}",
            "kind": "var_keyword",
            "annotation": ast.unparse(args.kwarg.annotation) if args.kwarg.annotation else "",
            "default_raw": "",
            "has_default": False,
            "required": False,
        })
    return params


def _supported_version_from_class(cls_node: ast.ClassDef) -> str:
    for dec in cls_node.decorator_list:
        if isinstance(dec, ast.Call) and _decorator_basename(dec) == "supported_version" and dec.args:
            try:
                return str(ast.literal_eval(dec.args[0]))
            except (ValueError, SyntaxError):
                return ast.unparse(dec.args[0])
    return ""


def _class_is_deprecated(cls_node: ast.ClassDef) -> bool:
    return any(_decorator_basename(dec) == "deprecated" for dec in cls_node.decorator_list)


def _git_head(repo: Path) -> str:
    if not (repo / ".git").exists():
        return ""
    try:
        return subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            encoding="utf-8",
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _tree_sha256(base: Path, rel_paths: list[str]) -> str:
    hasher = hashlib.sha256()
    for rel in sorted(rel_paths):
        digest = hashlib.sha256((base / rel).read_bytes()).hexdigest()
        hasher.update(f"{rel}:{digest}\n".encode("utf-8"))
    return hasher.hexdigest()


def _detect_file_limitations(text: str) -> list[str]:
    found: list[str] = []
    for tag, pattern in LIMITATION_PATTERNS:
        if pattern.search(text):
            found.append(tag)
    return found


def _module_bundle_id(tree: ast.Module) -> str:
    for stmt in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(stmt, ast.Assign):
            targets = list(stmt.targets)
            value = stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets = [stmt.target]
            value = stmt.value
        if value is None:
            continue
        for tgt in targets:
            if isinstance(tgt, ast.Name) and (tgt.id.endswith("BUNDLE_ID") or tgt.id.endswith("PACKAGE")):
                try:
                    return str(ast.literal_eval(value))
                except (ValueError, SyntaxError):
                    continue
    return ""


def _detect_version(puma_pkg: Path) -> str:
    ver_file = puma_pkg / "version.py"
    if not ver_file.is_file():
        return ""
    tree = ast.parse(ver_file.read_text(encoding="utf-8"))
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for tgt in stmt.targets:
                if isinstance(tgt, ast.Name) and tgt.id == "version":
                    try:
                        return str(ast.literal_eval(stmt.value))
                    except (ValueError, SyntaxError):
                        return ""
    return ""


def _verify_installed_pumapy(puma_repo: Path, staged_rel_files: list[str], staged_version: str) -> dict[str, Any]:
    """Compare staged source files against installed ``pumapy`` without side effects."""
    info: dict[str, Any] = {
        "installed_version": "",
        "available": False,
        "staged_py_count": len(staged_rel_files),
        "installed_py_count": 0,
        "identical_py_files": 0,
        "mismatched_py_files": [],
        "only_in_installed": [],
        "only_in_staged": [],
        "byte_identical": False,
        "signature_checks": 0,
        "signature_mismatches": [],
    }
    try:
        inst_ver = importlib.metadata.version("pumapy")
    except importlib.metadata.PackageNotFoundError:
        return info
    info["installed_version"] = inst_ver
    info["available"] = True
    try:
        puma_mod = importlib.import_module("puma")
    except Exception as exc:
        info["import_error"] = f"{type(exc).__name__}: {exc}"
        return info
    if not getattr(puma_mod, "__file__", None):
        return info
    sp_pkg = Path(puma_mod.__file__).resolve().parent
    st_pkg = (puma_repo / "puma").resolve()
    sp_rel = sorted(p.relative_to(sp_pkg).as_posix() for p in sp_pkg.rglob("*.py") if "__pycache__" not in p.parts)
    st_rel = sorted(p.relative_to(st_pkg).as_posix() for p in st_pkg.rglob("*.py") if "__pycache__" not in p.parts)
    info["installed_py_count"] = len(sp_rel)
    info["only_in_installed"] = sorted(set(sp_rel) - set(st_rel))
    info["only_in_staged"] = sorted(set(st_rel) - set(sp_rel))
    common = sorted(set(sp_rel) & set(st_rel))
    mismatched: list[str] = []
    for rel in common:
        h_sp = hashlib.sha256((sp_pkg / rel).read_bytes()).digest()
        h_st = hashlib.sha256((st_pkg / rel).read_bytes()).digest()
        if h_sp == h_st:
            info["identical_py_files"] += 1
        else:
            mismatched.append(rel)
    info["mismatched_py_files"] = mismatched
    info["byte_identical"] = (
        inst_ver == staged_version
        and not info["only_in_installed"]
        and not info["only_in_staged"]
        and not mismatched
    )
    return info


def _inspect_live_signature(module_name: str, class_name: str | None, member_name: str, expected_params: list[dict[str, Any]]) -> str:
    """Side-effect-free ``inspect.signature`` verification against installed ``pumapy``."""
    try:
        mod = importlib.import_module(module_name)
    except Exception as exc:
        return f"import_skipped:{type(exc).__name__}"
    obj: Any = mod
    if class_name:
        obj = getattr(mod, class_name, None)
        if obj is None:
            return "missing_class"
    attr = getattr(obj, member_name, None)
    if attr is None:
        return "missing_attr"
    if isinstance(attr, property):
        return "verified_property"
    target = getattr(attr, "action_function", attr)
    try:
        sig = inspect.signature(target)
    except (TypeError, ValueError):
        return "signature_unavailable"
    actual_names = [
        (f"*{p.name}" if p.kind == inspect.Parameter.VAR_POSITIONAL else f"**{p.name}" if p.kind == inspect.Parameter.VAR_KEYWORD else p.name)
        for p in sig.parameters.values()
    ]
    if class_name and actual_names and actual_names[0] in {"self", "cls"}:
        actual_names = actual_names[1:]
    expected_names = [p["name"] for p in expected_params]
    if actual_names == expected_names:
        return "verified_exact"
    return f"mismatch:actual={actual_names},ast={expected_names}"


def scan_upstream_source(puma_repo: Path, *, compare_installed: bool = True) -> dict[str, Any]:
    """Scan every ``.py`` file inside ``<puma_repo>/puma`` using AST (zero execution)."""
    puma_repo = Path(puma_repo).resolve()
    puma_pkg = puma_repo / "puma"
    if not puma_pkg.is_dir():
        raise FileNotFoundError(f"Expected PUMA package directory at {puma_pkg}")

    rel_files = sorted(
        p.relative_to(puma_repo).as_posix()
        for p in puma_pkg.rglob("*.py")
        if "__pycache__" not in p.parts
    )
    version = _detect_version(puma_pkg)
    commit = _git_head(puma_repo)
    tree_hash = _tree_sha256(puma_repo, rel_files)

    enums: dict[str, dict[str, Any]] = {}
    classes: dict[str, dict[str, Any]] = {}
    top_functions: list[dict[str, Any]] = []
    file_limitations: dict[str, list[str]] = {}
    module_ids: dict[str, str] = {}

    for rel in rel_files:
        text = (puma_repo / rel).read_text(encoding="utf-8")
        tree = ast.parse(text, filename=rel)
        module_name = rel[:-3].replace("/", ".")
        if module_name.endswith(".__init__"):
            module_name = module_name[:-9]
        lims = _detect_file_limitations(text)
        # Also pick up adjacent README limitations for app modules
        readme = (puma_repo / rel).parent / "README.md"
        if readme.is_file() and rel.startswith("puma/apps/"):
            lims = sorted(set(lims) | set(_detect_file_limitations(readme.read_text(encoding="utf-8"))))
        file_limitations[rel] = lims
        pkg_id = _module_bundle_id(tree)
        if pkg_id:
            module_ids[rel] = pkg_id

        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b) for b in node.bases]
                if any("Enum" in b for b in bases):
                    members: list[dict[str, str]] = []
                    for item in node.body:
                        if isinstance(item, ast.Assign):
                            for tgt in item.targets:
                                if isinstance(tgt, ast.Name) and not tgt.id.startswith("_"):
                                    members.append({"name": tgt.id, "value": ast.unparse(item.value)})
                    enum_key = f"{module_name}.{node.name}"
                    enums[enum_key] = {
                        "enum_id": enum_key,
                        "name": node.name,
                        "module": module_name,
                        "source_path": rel,
                        "source_line": node.lineno,
                        "members": members,
                        "docstring": (ast.get_docstring(node) or "").splitlines()[0] if ast.get_docstring(node) else "",
                    }
                    continue

                methods: list[dict[str, Any]] = []
                for item in node.body:
                    if not isinstance(item, ast.FunctionDef):
                        continue
                    is_act = any(_is_action_decorator(d) for d in item.decorator_list)
                    is_prop = any(_decorator_basename(d) == "property" for d in item.decorator_list)
                    is_static = any(_decorator_basename(d) == "staticmethod" for d in item.decorator_list)
                    is_cls = any(_decorator_basename(d) == "classmethod" for d in item.decorator_list)
                    if item.name != "__init__" and item.name.startswith("_") and not is_act:
                        continue
                    doc = ast.get_docstring(item) or ""
                    summary, param_docs, ret_doc = _parse_docstring_fields(doc)
                    entry_st, end_st = _decorator_state_args(item)
                    methods.append({
                        "name": item.name,
                        "line": item.lineno,
                        "is_action": is_act,
                        "is_property": is_prop,
                        "is_staticmethod": is_static,
                        "is_classmethod": is_cls,
                        "is_private_backing": item.name.startswith("_") and is_act,
                        "decorators": [_decorator_basename(d) for d in item.decorator_list],
                        "params": _extract_params(item, is_method=not is_static),
                        "return_annotation": ast.unparse(item.returns) if item.returns else "",
                        "summary": summary,
                        "param_docs": param_docs,
                        "return_doc": ret_doc,
                        "entry_state": entry_st,
                        "end_state": end_st,
                        "source_limitations": _detect_file_limitations(doc),
                        "has_todo": "TODO" in doc or "TODO" in ast.get_source_segment(text, item) if hasattr(ast, "get_source_segment") else "TODO" in doc,
                    })
                cls_key = f"{module_name}.{node.name}"
                classes[cls_key] = {
                    "class_key": cls_key,
                    "name": node.name,
                    "module": module_name,
                    "source_path": rel,
                    "source_line": node.lineno,
                    "bases": bases,
                    "supported_version": _supported_version_from_class(node),
                    "deprecated": _class_is_deprecated(node),
                    "decorators": [_decorator_basename(d) for d in node.decorator_list],
                    "app_identifier": pkg_id,
                    "docstring": _parse_docstring_fields(ast.get_docstring(node) or "")[0],
                    "methods": methods,
                }
            elif isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                doc = ast.get_docstring(node) or ""
                summary, param_docs, ret_doc = _parse_docstring_fields(doc)
                top_functions.append({
                    "name": node.name,
                    "module": module_name,
                    "source_path": rel,
                    "source_line": node.lineno,
                    "params": _extract_params(node, is_method=False),
                    "return_annotation": ast.unparse(node.returns) if node.returns else "",
                    "summary": summary,
                    "param_docs": param_docs,
                    "return_doc": ret_doc,
                    "decorators": [_decorator_basename(d) for d in node.decorator_list],
                    "source_limitations": _detect_file_limitations(doc),
                })

    installed_info = (
        _verify_installed_pumapy(puma_repo, rel_files, version)
        if compare_installed
        else {"available": False, "byte_identical": False, "skipped": True}
    )

    # Identify upstream Android and iOS app directories
    android_dir = puma_pkg / "apps" / "android"
    ios_dir = puma_pkg / "apps" / "ios"
    android_apps = sorted(p.name for p in android_dir.iterdir() if p.is_dir() and p.name != "__pycache__") if android_dir.is_dir() else []
    ios_apps = sorted(p.name for p in ios_dir.iterdir() if p.is_dir() and p.name != "__pycache__") if ios_dir.is_dir() else []

    return {
        "puma_repo": str(puma_repo),
        "version": version,
        "commit": commit,
        "py_file_count": len(rel_files),
        "py_files": rel_files,
        "tree_sha256": tree_hash,
        "android_app_dirs": android_apps,
        "ios_app_dirs": ios_apps,
        "enums": enums,
        "classes": classes,
        "top_functions": top_functions,
        "file_limitations": file_limitations,
        "module_ids": module_ids,
        "installed_pumapy_check": installed_info,
    }


def _app_specific_limitations(platform: str, app_id: str, method: str, file_lims: list[str], method_lims: list[str]) -> list[str]:
    notes: list[str] = []
    tags = set(file_lims) | set(method_lims)
    if platform == "ios" and app_id == "ios_apple_maps":
        notes.append("SearchCell XPath selector: category searches click (//XCUIElementTypeTable[@name=\"ResultsViewTable\"]//XCUIElementTypeButton[@name=\"SearchCell\"])[1] in locators.py.")
        notes.append("Requires English device language.")
        if method in {"start_navigation", "start_route"}:
            notes.append("Turn-by-turn navigation is unavailable on iOS simulators (real device required; start_route shows directions only on simulator).")
        if method == "start_route":
            notes.append("Route planned online via OpenStreetMap Nominatim and OSRM (may differ from Apple Maps). TRANSIT cannot be simulated; speed is annotated as int.")
    elif platform == "android" and app_id == "google_maps":
        if method == "start_route":
            notes.append("Requires Appium Settings (io.appium.settings) allowed as mock location app.")
            notes.append("Route planned online via OpenStreetMap Nominatim and OSRM (may differ from Google Maps). TransportType supports CAR and BIKE only (no TRANSIT); speed is annotated as float.")
    elif platform == "ios" and app_id == "ios_messages":
        notes.append("Simulator supports pre-existing threads only; new recipients cannot be messaged on a simulator.")
        if method in {"create_group", "edit_group_name", "add_members", "remove_member", "leave_group", "group_exists"}:
            notes.append("Upstream source contains TODO: not verified on a real device yet (see puma/apps/ios/messages/README.md).")
        if method in {"reply_to_message", "edit_message", "delete_message_for_everyone", "send_voice_message", "send_live_location", "search_conversations"}:
            notes.append("Real device only; unavailable on iOS simulator.")
        if "english_locale" in tags:
            notes.append("Assumes English tapback verbs and interface labels.")
    elif platform == "ios" and app_id == "ios_app_store":
        notes.append("Simulators have no App Store; requires physical iPhone signed into an Apple Account with passwordless free downloads.")
        notes.append("Requires online host access to itunes.apple.com/lookup to resolve bundle IDs to App Store IDs.")
    elif platform == "ios" and app_id == "ios_settings":
        notes.append("Simulators have no Display & Brightness or Auto-Lock; real device required.")
    elif platform == "ios" and app_id == "ios_telegram":
        notes.append("Telegram cannot be installed on a simulator; requires physical iPhone. Assumes English month names for timestamps.")
        notes.append("Telegram draws most of its interface directly; app updates can break locators.")
    elif platform == "ios" and app_id == "ios_whatsapp":
        notes.append("WhatsApp cannot be installed on a simulator; requires physical iPhone. Requires English device language.")
        if method == "add_status":
            notes.append("iOS creates text-only status updates and raises ValueError if caption is empty (unlike Android camera status).")
    elif platform == "ios" and app_id == "ios_safari":
        notes.append("Requires English device language and iOS 26 compact tab layout.")
        if method == "visit_url_private":
            notes.append("Raises PrivateBrowsingLockedError on real devices when Private Browsing is locked with Face ID.")
    elif platform == "ios" and app_id in {"ios_calendar", "ios_contacts", "ios_reminders"}:
        notes.append("Requires English device language.")
    elif platform == "android" and app_id == "settings":
        notes.append("Targets Google Pixel Android 16 Settings layout; OEM Settings layouts (such as Samsung) are unsupported. Requires English device language.")
    elif platform == "android" and app_id == "google_play_store":
        notes.append("Requires signed-in Google account and English device language.")
    elif platform == "android" and app_id == "telegram":
        notes.append("Requires English device language.")
        if method == "send_media_from_gallery":
            notes.append("Passing a string folder name falls back to OCR, which upstream warns is unreliable; integer folder index is preferred.")
        if method == "create_group":
            notes.append("auto_delete only accepts 1-based options 1, 2, or 3 (raises ValueError otherwise).")
    elif platform == "android" and app_id == "slack":
        if method in {"get_messages", "export_messages"}:
            notes.append("Messages taller than roughly 70% of the conversation viewport may be missed during scrolling.")
    elif platform == "android" and app_id == "whatsapp_business":
        notes.append("Deprecated since PUMA 3.0.0: does not use StateGraph and is not maintained upstream.")
    elif platform == "shared_driver" and method in DRIVER_LOCATION_ROUTE_METHODS:
        if "osm_osrm_online" in tags or method == "start_route_with_queries":
            notes.append("Requires online access to OpenStreetMap Nominatim and FOSSGIS OSRM routing servers.")
        if method == "reset_location":
            notes.append("On Android, stops io.appium.settings/.LocationService (emulators retain spoofed location). On iOS, calls mobile: resetSimulatedLocation.")
        if method in {"start_route_with_points", "start_route_with_gpx", "start_route_with_queries"}:
            notes.append("Spawns daemon RouteSimulator threads bound to device UDID; only one route per device may run at a time.")
    return notes


def _permalink(commit: str, rel_path: str, line: int) -> str:
    ref = commit or DEFAULT_PINNED_COMMIT
    return f"{UPSTREAM_BLOB_BASE}/{ref}/{rel_path}#L{line}"


def _derive_canvas_kind(param: dict[str, Any]) -> str:
    ann = param["annotation"].replace("typing.", "").replace("None | ", "").replace(" | None", "").strip()
    if ann.startswith("Optional[") and ann.endswith("]"):
        ann = ann[9:-1].strip()
    name = param["name"]
    if name in {"url", "url_string"} or name.endswith("_url"):
        return "url"
    if ann in {"datetime", "datetime.datetime"}:
        return "datetime"
    if ann == "bool":
        return "boolean"
    if ann == "int":
        return "integer"
    if ann == "float":
        return "number"
    if ann in {"str"}:
        return "multiline" if name in {"message", "message_text", "body", "text", "caption", "description"} else "text"
    if ann in {"TransportType", "AppState", "Reaction", "LiveLocationDuration", "Service", "Platform"}:
        return "enum"
    if "list" in ann or "List" in ann or "Union" in ann or "|" in ann or "Dict" in ann or "dict" in ann:
        return "json"
    if param["default_raw"] in {"True", "False"}:
        return "boolean"
    if re.fullmatch(r"-?\d+", param["default_raw"] or ""):
        return "integer"
    if re.fullmatch(r"-?\d+\.\d+", param["default_raw"] or ""):
        return "number"
    return "untyped"


def _canvas_runner_supports_driver_routes() -> bool:
    runner_path = REPO_ROOT / "action_runner.py"
    if not runner_path.is_file():
        return False
    text = runner_path.read_text(encoding="utf-8")
    return any(
        tok in text
        for tok in ("start_route_with_points", "start_route_with_gpx", "start_route_with_queries", "update_route_speed")
    )


def _check_camera_presentation_mismatch(canvas_defs: dict[str, dict], app_id: str, action_id: str) -> bool:
    """Return True when presentation_catalog renders omitted front_camera=None as 'rear camera'."""
    if app_id != "google_camera" or action_id not in {"take_picture", "record_video"}:
        return False
    app_def = canvas_defs.get(app_id)
    if not app_def:
        return False
    act_def = next((a for a in app_def.get("actions", []) if a["id"] == action_id), None)
    if not act_def:
        return False
    try:
        import action_catalog
        sample_inputs = {"duration": "5"} if action_id == "record_video" else {}
        summary = action_catalog.build_node_instruction_summary(app_def, act_def, sample_inputs, {})
        return "rear camera" in str(summary.get("instruction") or "").lower()
    except Exception:
        return False


def _check_open_camera_zoom_gap(canvas_defs: dict[str, dict], action_id: str) -> list[str]:
    gaps: list[str] = []
    app_def = canvas_defs.get("open_camera")
    if not app_def:
        return gaps
    act_def = next((a for a in app_def.get("actions", []) if a["id"] == action_id), None)
    if not act_def:
        return gaps
    zoom = next((f for f in act_def.get("fields", []) if f["name"] == "zoom_amount"), None)
    if zoom is None:
        return ["zoom_amount field missing from open_camera action"]
    if zoom.get("label") == "Zoom amount":
        gaps.append("Field label remains raw 'Zoom amount' instead of scroll-bar fraction wording.")
    if zoom.get("widget") not in {"slider", "range", "range_slider"}:
        gaps.append("Canvas renders zoom_amount as a decimal text field rather than a bounded 0.0-1.0 slider.")
    try:
        import action_catalog
        summary = action_catalog.build_node_instruction_summary(app_def, act_def, {"zoom_amount": "0.7"}, {})
        if "zoom" not in str(summary.get("instruction") or "").lower():
            gaps.append("Instruction summary omits zoom_amount even when set.")
    except Exception:
        pass
    return gaps


def _validate_sample(app_def: dict, action_id: str, inputs: dict[str, str]) -> bool:
    """Return True if ``action_catalog.validate_steps`` accepts the sample inputs."""
    import action_catalog
    try:
        action_catalog.validate_steps(app_def, [{"action": action_id, "inputs": inputs}])
        return True
    except ValueError:
        return False


def _inspect_action_contract_gaps(canvas_defs: dict[str, dict], app_id: str, method: str, upstream_params: list[dict[str, Any]]) -> tuple[dict[str, str], list[str]]:
    """Probe the live Canvas catalogue for parameter-level parity gaps."""
    param_gaps: dict[str, str] = {}
    op_gaps: list[str] = []
    app_def = canvas_defs.get(app_id)
    if not app_def:
        return param_gaps, [f"Application '{app_id}' is absent from action_catalog.definitions()."]
    act_def = next((a for a in app_def.get("actions", []) if a["id"] == method), None)
    if not act_def:
        return param_gaps, [f"Method '{app_id}.{method}' is absent from action_catalog.definitions()."]
    fields = {f["name"]: f for f in act_def.get("fields", [])}

    for up in upstream_params:
        pname = up["name"]
        if pname.startswith("*"):
            continue
        if pname not in fields:
            param_gaps[pname] = "Parameter absent from Canvas field schema."
            continue
        f = fields[pname]
        if app_id == "google_camera" and method == "record_video" and pname == "duration":
            if f.get("kind") == "text" or _validate_sample(app_def, method, {"duration": "-3"}):
                param_gaps[pname] = "Untyped upstream parameter mapped to kind='text'; accepts negative and non-numeric strings ('-3', 'abc')."
        if app_id == "google_camera" and pname == "front_camera":
            if _check_camera_presentation_mismatch(canvas_defs, app_id, method):
                param_gaps[pname] = "Tri-state bool|None=None default is mislabelled as 'rear camera' in presentation_catalog instruction summaries."
        if app_id == "open_camera" and pname == "zoom_amount":
            z_gaps = _check_open_camera_zoom_gap(canvas_defs, method)
            if z_gaps:
                param_gaps[pname] = " ".join(z_gaps)
        if app_id == "telegram" and method == "create_group" and pname == "auto_delete":
            if not f.get("choices") or _validate_sample(app_def, method, {"group_name": "G", "auto_delete": "999"}):
                param_gaps[pname] = "Missing choices [1, 2, 3]; Canvas accepts invalid integers (0, 999) that upstream rejects with ValueError."
        if app_id == "telegram" and method == "send_live_location" and pname == "duration_option":
            if f.get("kind") == "json" and (
                f.get("union_accepts") != "pos_int_or_str"
                or not _validate_sample(app_def, method, {"conversation": "Alice", "duration_option": "15 minutes"})
                or _validate_sample(app_def, method, {"conversation": "Alice", "duration_option": "0"})
            ):
                param_gaps[pname] = "Exposed as raw JSON; rejects bare UI label strings ('15 minutes') and accepts invalid ints (0, 99)."
        if app_id == "telegram" and method == "send_media_from_gallery" and pname == "media_index":
            if f.get("minimum") is None or _validate_sample(app_def, method, {"conversation": "Alice", "media_index": "0"}):
                param_gaps[pname] = "Exposed as unconstrained JSON; lacks minimum=1 and pos_int_or_pos_int_list check (unlike ios_telegram)."
        if app_id == "telegram" and method == "send_media_from_gallery" and pname == "folder":
            if f.get("kind") == "json" and (
                f.get("union_accepts") != "str_or_pos_int"
                or not _validate_sample(app_def, method, {"conversation": "Alice", "media_index": "1", "folder": "Camera"})
                or _validate_sample(app_def, method, {"conversation": "Alice", "media_index": "1", "folder": "0"})
            ):
                param_gaps[pname] = "Exposed as raw JSON; rejects bare folder strings ('Camera') and accepts 0."
        if app_id == "whatsapp" and method == "create_group" and pname == "members":
            if f.get("union_accepts") != "str_or_str_list":
                param_gaps[pname] = "Missing union_accepts='str_or_str_list'; rejects bare contact string (inconsistent with ios_whatsapp.create_group)."
        if app_id == "whatsapp" and method == "send_voice_message" and pname == "duration" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=1 bound; Canvas accepts zero and negative durations."
        if app_id == "telegram" and method in {"send_voice_message", "send_video_message"} and pname == "duration" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=1 bound; Canvas accepts zero and negative durations."
        if app_id == "whatsapp" and method in {"send_media", "change_profile_picture"} and pname == "index" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=1 bound; Canvas accepts index <= 0."
        if app_id == "teleguard" and method == "send_picture" and pname == "picture_id" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=1 bound; Canvas accepts picture_id <= 0."
        if app_id == "teleguard" and method == "invite_received" and pname == "max_swipes" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=1 bound; Canvas accepts negative max_swipes."
        if app_id == "google_play_store" and method in {"install_app", "update_app"} and pname == "timeout" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=1 bound; Canvas accepts negative timeout."
        if app_id == "whatsapp" and method == "send_broadcast" and pname == "receivers" and f.get("min_items") is None:
            param_gaps[pname] = "Missing min_items check; Canvas accepts empty receivers list []."
        if app_id == "telegram" and method == "add_members" and pname == "new_members" and f.get("min_items") is None:
            param_gaps[pname] = "Missing min_items=1 check; Canvas accepts empty new_members list []."
        if pname == "implicit_wait" and f.get("minimum") is None:
            param_gaps[pname] = "Missing minimum=0 bound; Canvas accepts negative implicit_wait values."

    if app_id == "snapchat" and method == "send_snap":
        if _validate_sample(app_def, method, {}):
            op_gaps.append("Missing at-least-one target validation: empty {} passes Canvas validation though upstream raises ValueError.")
        if _validate_sample(app_def, method, {"my_story": "true", "public_story": "true"}):
            op_gaps.append("Missing mutual-exclusion validation: my_story=True and public_story=True both accepted though upstream raises ValueError.")
        if _validate_sample(app_def, method, {"recipients": "[]"}):
            op_gaps.append("Empty recipients=[] accepted without target error.")

    if app_id == "google_maps" and method == "start_route" and not _canvas_runner_supports_driver_routes():
        op_gaps.append("Per-step action_runner.py teardown calls driver.quit() at end of step, terminating daemon RouteSimulator threads before follow-up speed/wait/stop nodes can execute.")

    for pname, reason in param_gaps.items():
        if pname not in op_gaps:
            op_gaps.append(f"{pname}: {reason}")
    return param_gaps, op_gaps


def _load_canvas_catalogue(research_root: Path) -> tuple[dict[str, dict], list[dict], dict[str, Any]]:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import action_catalog
    cap_path = REPO_ROOT / "docs" / "puma_app_capabilities.json"
    cap_doc = json.loads(cap_path.read_text(encoding="utf-8-sig")) if cap_path.is_file() else {}
    defs = action_catalog.definitions(research_root)
    reg = action_catalog.full_registry(research_root)
    return defs, reg, cap_doc


def _starter_csv_cross_check(starter_csv: Path | None, operations: list[dict[str, Any]]) -> dict[str, Any]:
    if starter_csv is None or not starter_csv.is_file():
        return {"provided": False, "rows": 0, "matched": 0, "missing_from_audit": []}
    with starter_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    audit_keys = {
        (op["canvas_id"], op["owner"], op["method"])
        for op in operations
    }
    audit_keys_relaxed = {
        (op["canvas_id"], op["method"])
        for op in operations
    }
    missing: list[str] = []
    matched = 0
    for r in rows:
        cid = r.get("Canvas ID", "").strip()
        owner = r.get("Owner", "").strip()
        method = r.get("Method", "").strip()
        if (cid, owner, method) in audit_keys or (cid, method) in audit_keys_relaxed:
            matched += 1
        else:
            missing.append(f"{cid}:{owner}.{method}")
    return {
        "provided": True,
        "rows": len(rows),
        "matched": matched,
        "missing_from_audit": missing,
    }


def _build_workflows(operations: list[dict[str, Any]], canvas_supports_routes: bool) -> list[dict[str, Any]]:
    route_status = "exposed_partial" if canvas_supports_routes else "missing_lifecycle_support"
    return [
        {
            "workflow_id": "wf:android:google_maps_simulated_route",
            "platform": "android",
            "app_ids": "google_maps",
            "operations": "android:google_maps:start_route;driver:shared:update_route_speed;driver:shared:is_route_finished;driver:shared:wait_until_route_finished;android:google_maps:stop_route",
            "session_lifetime": "multi_step_shared_driver",
            "state_carried": "Active RouteSimulator threads keyed by device UDID and GoogleMaps.navigation_state",
            "cleanup_required": "android:google_maps:stop_route (stops threads, exits navigation, stops io.appium.settings/.LocationService)",
            "simulated_location": "true (OSM Nominatim + OSRM; CAR or BIKE only; mock location required)",
            "canvas_preset_id": "None",
            "canvas_status": route_status,
            "notes": "Per-step action_runner.py teardown quits driver and breaks multi-step route continuity on cb0be0c.",
        },
        {
            "workflow_id": "wf:ios:apple_maps_simulated_route",
            "platform": "ios",
            "app_ids": "ios_apple_maps",
            "operations": "ios:ios_apple_maps:start_route;driver:shared:update_route_speed;driver:shared:wait_until_route_finished;ios:ios_apple_maps:stop_route",
            "session_lifetime": "multi_step_shared_driver",
            "state_carried": "Active RouteSimulator threads keyed by device UDID and AppleMaps.navigation_state (real device only)",
            "cleanup_required": "ios:ios_apple_maps:stop_route (stops threads, ends navigation if active, calls mobile: resetSimulatedLocation)",
            "simulated_location": "true (OSM Nominatim + OSRM; CAR, WALK, or BIKE; TRANSIT rejected)",
            "canvas_preset_id": "None",
            "canvas_status": "missing_from_catalog",
            "notes": "start_route, end_navigation, and stop_route are absent from Canvas iOS catalogue; simulator shows directions only.",
        },
        {
            "workflow_id": "wf:shared:driver_gpx_route",
            "platform": "shared",
            "app_ids": "driver",
            "operations": "driver:shared:start_route_with_gpx;driver:shared:update_route_speed;driver:shared:wait_until_route_finished;driver:shared:stop_route",
            "session_lifetime": "multi_step_shared_driver",
            "state_carried": "RouteSimulator threads keyed by device UDID",
            "cleanup_required": "driver:shared:stop_route (reset_location=True)",
            "simulated_location": "true (local GPX track points; offline)",
            "canvas_preset_id": "None",
            "canvas_status": "missing_from_runner",
            "notes": "No GPX route step or persistent RouteSimulator exists in Canvas runner.",
        },
        {
            "workflow_id": "wf:shared:driver_points_route",
            "platform": "shared",
            "app_ids": "driver",
            "operations": "driver:shared:start_route_with_points;driver:shared:update_route_speed;driver:shared:is_route_finished;driver:shared:stop_route",
            "session_lifetime": "multi_step_shared_driver",
            "state_carried": "RouteSimulator threads keyed by device UDID",
            "cleanup_required": "driver:shared:stop_route (reset_location=True)",
            "simulated_location": "true (explicit waypoint list; offline)",
            "canvas_preset_id": "None",
            "canvas_status": "missing_from_runner",
            "notes": "Requires structured list[Point] input schema not yet exposed in Canvas.",
        },
        {
            "workflow_id": "wf:shared:driver_queries_route",
            "platform": "shared",
            "app_ids": "driver",
            "operations": "driver:shared:start_route_with_queries;driver:shared:update_route_speed;driver:shared:wait_until_route_finished;driver:shared:stop_route",
            "session_lifetime": "multi_step_shared_driver",
            "state_carried": "RouteSimulator threads keyed by device UDID",
            "cleanup_required": "driver:shared:stop_route (reset_location=True)",
            "simulated_location": "true (OSM Nominatim + OSRM; 'car', 'foot', or 'bike')",
            "canvas_preset_id": "None",
            "canvas_status": "missing_from_runner",
            "notes": "Online geocoding and routing dependency; driver API absent from Canvas runner.",
        },
        {
            "workflow_id": "wf:ios:messages_live_location_and_group",
            "platform": "ios",
            "app_ids": "ios_messages,ios_apple_maps",
            "operations": "driver:shared:set_location;ios:ios_messages:create_group;ios:ios_messages:send_live_location;ios:ios_messages:edit_group_name;ios:ios_messages:add_members;ios:ios_messages:stop_live_location;ios:ios_messages:leave_group",
            "session_lifetime": "multi_step_shared_driver",
            "state_carried": "Open conversation context and active location sharing (real device only)",
            "cleanup_required": "ios:ios_messages:stop_live_location;driver:shared:reset_location",
            "simulated_location": "optional (upstream recommends setting location first)",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "Group methods carry upstream TODOs (not verified on device). set_location/reset_location missing in Canvas.",
        },
        {
            "workflow_id": "wf:android:telegram_live_location",
            "platform": "android",
            "app_ids": "telegram",
            "operations": "driver:shared:set_location;android:telegram:send_live_location;android:telegram:stop_live_location_sharing",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "Active Telegram live-location share in conversation",
            "cleanup_required": "android:telegram:stop_live_location_sharing;driver:shared:reset_location",
            "simulated_location": "optional (recommended for repeatable coordinates)",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "duration_option uses raw JSON; driver set_location/reset_location absent from Canvas.",
        },
        {
            "workflow_id": "wf:android:whatsapp_call_and_verification",
            "platform": "android",
            "app_ids": "whatsapp",
            "operations": "android:whatsapp:start_voice_call;android:whatsapp:in_connected_call;android:whatsapp:end_voice_call",
            "session_lifetime": "multi_device_coordinated",
            "state_carried": "Active call state across caller and callee devices",
            "cleanup_required": "android:whatsapp:end_voice_call",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "Peer device must invoke answer_call or decline_call. implicit_wait lacks minimum=0 bound.",
        },
        {
            "workflow_id": "wf:ios:whatsapp_call_and_verification",
            "platform": "ios",
            "app_ids": "ios_whatsapp",
            "operations": "ios:ios_whatsapp:start_voice_call;ios:ios_whatsapp:answer_call;ios:ios_whatsapp:in_connected_call;ios:ios_whatsapp:end_voice_call",
            "session_lifetime": "multi_device_coordinated",
            "state_carried": "Active call state across caller and callee iOS devices (physical iPhone required)",
            "cleanup_required": "ios:ios_whatsapp:end_voice_call",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "missing_from_catalog",
            "notes": "answer_call, decline_call, in_connected_call, and group_exists are absent from Canvas iOS catalogue.",
        },
        {
            "workflow_id": "wf:android:whatsapp_group_lifecycle",
            "platform": "android",
            "app_ids": "whatsapp",
            "operations": "android:whatsapp:create_group;android:whatsapp:set_group_description;android:whatsapp:group_exists;android:whatsapp:remove_member_from_group;android:whatsapp:leave_group;android:whatsapp:delete_group",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "Created group conversation name",
            "cleanup_required": "android:whatsapp:leave_group;android:whatsapp:delete_group",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "Android create_group.members rejects bare strings unlike iOS WhatsApp.",
        },
        {
            "workflow_id": "wf:android:chrome_tab_and_bookmark",
            "platform": "android",
            "app_ids": "google_chrome",
            "operations": "android:google_chrome:visit_url_new_tab;android:google_chrome:bookmark_page;android:google_chrome:load_first_bookmark;android:google_chrome:delete_bookmark",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "Open Chrome tab index (1-based) and saved bookmark state",
            "cleanup_required": "android:google_chrome:delete_bookmark",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_complete",
            "notes": "Canvas requires tab_index >= 1 on existing-tab operations.",
        },
        {
            "workflow_id": "wf:ios:app_store_lifecycle",
            "platform": "ios",
            "app_ids": "ios_app_store",
            "operations": "ios:ios_app_store:get_app_state;ios:ios_app_store:install_app;ios:ios_app_store:update_app;ios:ios_app_store:uninstall_app",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "App installation state and storefront country constructor parameter",
            "cleanup_required": "ios:ios_app_store:uninstall_app",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "missing_from_catalog",
            "notes": "uninstall_app is undecorated in upstream AppStore and absent from Canvas iOS catalogue.",
        },
        {
            "workflow_id": "wf:android:slack_message_export",
            "platform": "android",
            "app_ids": "slack",
            "operations": "android:slack:send_message;android:slack:get_messages;android:slack:export_messages",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "Signed-in Slack workspace and target conversation",
            "cleanup_required": "None (read/export step writes local file path)",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_complete",
            "notes": "Messages exceeding roughly 70% viewport height can be skipped during collection.",
        },
        {
            "workflow_id": "wf:android:settings_read_modify_restore",
            "platform": "android",
            "app_ids": "settings",
            "operations": "android:settings:get_brightness;android:settings:set_brightness;android:settings:get_screen_timeout;android:settings:set_screen_timeout",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "Original device brightness and screen timeout values",
            "cleanup_required": "Restore captured brightness and screen timeout",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_complete",
            "notes": "Google Pixel Android 16 layout and English locale required.",
        },
        {
            "workflow_id": "wf:android:snapchat_camera_and_snap",
            "platform": "android",
            "app_ids": "snapchat",
            "operations": "android:snapchat:flip_camera;android:snapchat:send_snap",
            "session_lifetime": "multi_step_same_app",
            "state_carried": "Last-selected front/rear camera state persisted by Snapchat",
            "cleanup_required": "None",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "send_snap lacks target presence and my_story/public_story mutual-exclusion validation in Canvas.",
        },
        {
            "workflow_id": "wf:android:google_camera_capture",
            "platform": "android",
            "app_ids": "google_camera",
            "operations": "android:google_camera:take_picture;android:google_camera:record_video",
            "session_lifetime": "single_or_multi_step",
            "state_carried": "Active camera lens when front_camera is omitted (None)",
            "cleanup_required": "None",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "duration is untyped text accepting negative values; omitted front_camera=None renders as 'rear camera'.",
        },
        {
            "workflow_id": "wf:android:open_camera_capture",
            "platform": "android",
            "app_ids": "open_camera",
            "operations": "android:open_camera:take_picture;android:open_camera:take_video",
            "session_lifetime": "single_or_multi_step",
            "state_carried": "Camera mode and seekbar zoom fraction",
            "cleanup_required": "None",
            "simulated_location": "false",
            "canvas_preset_id": "None",
            "canvas_status": "exposed_partial",
            "notes": "zoom_amount lacks slider UI widget, scroll-bar fraction label, and summary display.",
        },
    ]


def _make_param_rows(
    op: dict[str, Any],
    canvas_defs: dict[str, dict],
    enum_lookup: dict[str, list[str]],
    param_gaps: dict[str, str],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if op["canvas_id"] == "driver" and op["method"] in DRIVER_LOCATION_ROUTE_METHODS:
        app_def = canvas_defs.get("device_location") or canvas_defs.get("ios_device_location") or {}
    else:
        app_def = canvas_defs.get(op["canvas_id"]) or {}
    act_def = next((a for a in app_def.get("actions", []) if a["id"] == op["method"]), None)
    fields = {f["name"]: f for f in (act_def or {}).get("fields", [])}
    session_fields = {f["name"]: f for f in app_def.get("session_fields", [])}
    out_spec = (act_def or {}).get("output") or {}

    for p in op["parameters"]:
        pname = p["name"]
        ann = p["annotation"]
        ckind = _derive_canvas_kind(p)
        units = UPSTREAM_UNITS.get((pname, op["canvas_id"]), "") or UPSTREAM_UNITS.get((pname, op["platform"]), "None")
        if not units:
            units = "None"
        enum_members = "None"
        for ek, vals in enum_lookup.items():
            if ek == ann or ek.endswith(f".{ann}"):
                # Prefer matching platform enum for TransportType / AppState
                if op["platform"] == "ios" and ".ios." in ek:
                    enum_members = "|".join(vals)
                    break
                if op["platform"] == "android" and ".android." in ek:
                    enum_members = "|".join(vals)
                    break
                if enum_members == "None":
                    enum_members = "|".join(vals)

        omitted_vs_null = "required" if p["required"] else (
            "default_is_none" if p["default_raw"] == "None" else f"default={p['default_raw']}"
        )
        default_display = p["default_raw"] if p["has_default"] else "None"
        min_bound = "None"
        max_bound = "None"
        constraints = "None"
        valid_combos = "None"
        cond_vis = "None"
        coll_order = "ordered (1-based index semantics)" if pname in {"media_index", "index", "picture_id", "tab_index", "auto_delete"} else (
            "ordered list" if "list" in ann.lower() or pname in {"points", "members", "new_members", "receivers", "recipients"} else "None"
        )
        zero_neg = "Not applicable"
        if ckind in {"integer", "number"} or pname in {"duration", "speed", "index", "media_index", "picture_id", "tab_index", "timeout", "implicit_wait", "max_swipes"}:
            if op["canvas_id"] == "ios_messages" and op["method"] == "send_live_location" and pname == "duration":
                units = "enum_option"
                zero_neg = "Not applicable (enum)"
            elif op["canvas_id"] == "ios_whatsapp" and op["method"] == "set_about" and pname == "duration":
                units = "choice_option"
                zero_neg = "Not applicable (duration label)"
            elif pname in {"percentage"}:
                zero_neg = "0 allowed; negative rejected"
                min_bound, max_bound = "0", "100"
            elif pname == "zoom_amount":
                zero_neg = "0.0 allowed (zoomed out); negative rejected"
                min_bound, max_bound = "0.0", "1.0"
            elif pname == "speed" and op["canvas_id"] in {"google_maps", "ios_apple_maps", "driver"}:
                zero_neg = "0 allowed (stationary/pause); negative rejected"
                min_bound = "0" if ckind == "integer" else "0.0"
            elif pname == "implicit_wait":
                zero_neg = "0 allowed (single poll); negative invalid"
            elif pname in {"duration", "time_to_wait", "timeout", "tab_index", "index", "picture_id", "media_index", "max_swipes"}:
                zero_neg = "must be >= 1"

        if op["canvas_id"] == "telegram" and op["method"] == "create_group" and pname == "auto_delete":
            constraints = "Upstream accepts 1, 2, or 3 only (raises ValueError otherwise); Canvas currently lacks choices or bounds"
            min_bound, max_bound = "1", "3"
        elif op["canvas_id"] == "snapchat" and op["method"] == "send_snap":
            valid_combos = "At least one of recipients (non-empty), my_story, or public_story; my_story and public_story are mutually exclusive"
            cond_vis = "recipients optional when my_story or public_story is true"
        elif op["canvas_id"] == "ios_whatsapp" and op["method"] == "add_status" and pname == "caption":
            omitted_vs_null = "upstream default None raises ValueError; required on iOS"
            constraints = "non-empty string required"
        elif op["canvas_id"] == "ios_apple_maps" and op["method"] == "start_route" and pname == "transport_type":
            constraints = "TRANSIT excluded by ROUTE_TRANSPORT_MODES"
            enum_members = "CAR|WALK|BIKE"
        elif op["canvas_id"] == "settings" and op["method"] == "set_screen_timeout" and pname == "seconds":
            constraints = "15|30|60|120|300|600|1800"
        elif op["canvas_id"] == "ios_settings" and op["method"] == "set_auto_lock" and pname == "seconds":
            omitted_vs_null = "None selects Never"
            constraints = "30|60|120|180|240|300|None"
        elif op["canvas_id"] == "ios_app_store" and op["method"] == "__init__" and pname == "country":
            constraints = "2-letter ISO storefront code (for example 'nl' or 'us')"
        elif op["canvas_id"] == "google_camera" and pname == "front_camera":
            omitted_vs_null = "None keeps current camera (no switch); False=rear; True=front"
        elif op["canvas_id"] == "ios_whatsapp" and op["method"] == "set_about" and pname == "duration":
            constraints = "1 hour|8 hours|1 day|2 days|1 week"
        elif op["canvas_id"] == "ios_reminders" and pname == "list_name":
            default_display = "'Reminders' (DEFAULT_LIST)"

        f_obj = fields.get(pname) or session_fields.get(pname)
        native_defaults = app_def.get("native_session_defaults") or {}
        if f_obj:
            if f_obj.get("minimum") is not None:
                min_bound = str(f_obj["minimum"])
            if f_obj.get("maximum") is not None:
                max_bound = str(f_obj["maximum"])
            if f_obj.get("kind"):
                ckind = str(f_obj["kind"])
            canvas_exposed = "yes"
        elif op["public_status"] == "constructor" and pname in native_defaults:
            canvas_exposed = "preset"
        elif op["public_status"] == "constructor" and pname == "app_package" and app_def.get("package"):
            canvas_exposed = "preset"
        elif op["public_status"] == "constructor" and pname in {"device_udid", "**kwargs"} and op["canvas_status"] == "exposed_complete":
            canvas_exposed = "managed"
        elif op["canvas_status"] in {"deduplicated_alias", "deduplicated_backing"}:
            canvas_exposed = "alias"
        elif op["canvas_status"] in {"excluded_by_design", "inventory_only"}:
            canvas_exposed = "no"
        else:
            canvas_exposed = "no"

        gap = param_gaps.get(pname, "")
        if op["canvas_status"] == "missing_from_catalog":
            rt_status = "missing_action"
            gap = gap or "Method absent from Canvas catalogue."
        elif op["canvas_status"] == "missing_from_runner":
            rt_status = "missing_driver_api"
            gap = gap or "Shared PumaDriver method absent from Canvas runner."
        elif op["canvas_status"] == "deduplicated_alias":
            rt_status = "alias_traced"
            gap = f"Alias of {op['alias_of']}."
        elif op["canvas_status"] == "deduplicated_backing":
            rt_status = "backing_traced"
            gap = f"Private @action backing method for {op['backing_for']}."
        elif op["canvas_status"] in {"excluded_by_design", "inventory_only"}:
            rt_status = "excluded"
            gap = op["disposition_rationale"]
        elif gap:
            rt_status = "gap"
        elif f_obj is not None:
            rt_status = "ok"
        elif canvas_exposed in {"preset", "managed"}:
            rt_status = "ok"
        else:
            rt_status = "unmapped"
            gap = "Parameter not present in Canvas action or session schema."

        rows.append({
            "operation_id": op["operation_id"],
            "platform": op["platform"],
            "app_id": op["canvas_id"],
            "method": op["method"],
            "param_name": pname,
            "python_annotation": ann or "untyped",
            "canvas_kind": ckind,
            "units": units,
            "omitted_vs_null": omitted_vs_null,
            "default_raw": p["default_raw"] if p["has_default"] else "None",
            "default_display": default_display,
            "zero_negative_handling": zero_neg,
            "min_bound": min_bound,
            "max_bound": max_bound,
            "enum_members": enum_members,
            "valid_combinations": valid_combos,
            "conditional_visibility": cond_vis,
            "collection_ordering": coll_order,
            "constraints": constraints,
            "output_mapping": str(out_spec.get("type") or op["return_value"] or "none"),
            "canvas_exposed": canvas_exposed,
            "round_trip_status": rt_status,
            "unsupported_or_gap_reason": gap or "None",
        })
    return rows


def _canvas_baseline_commit() -> str:
    return _git_head(REPO_ROOT) or "unknown"


def _app_dir_to_canvas(platform: str, app_dir: str) -> str:
    return f"ios_{app_dir}" if platform == "ios" else app_dir


def build_parity_artifacts(
    research_root: Path | str | None = None,
    *,
    starter_csv: Path | str | None = None,
    compare_installed: bool = True,
) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, Any]]]:
    """Generate the three parity artefacts strictly from read-only upstream & live Canvas state."""
    root = resolve_research_root(research_root)
    puma_repo = root / "puma"
    scan = scan_upstream_source(puma_repo, compare_installed=compare_installed)
    canvas_defs, canvas_reg, cap_doc = _load_canvas_catalogue(root)
    commit = scan["commit"] or DEFAULT_PINNED_COMMIT
    canvas_supports_routes = _canvas_runner_supports_driver_routes()

    # Register check
    cap_android = {a["id"] for a in cap_doc.get("applications", [])}
    cap_ios = {a["id"] for a in cap_doc.get("ios_applications", [])}
    missing_android_apps = sorted(set(scan["android_app_dirs"]) - cap_android)
    missing_ios_apps = sorted({f"ios_{d}" for d in scan["ios_app_dirs"]} - cap_ios)

    # Enum lookup map
    enum_lookup: dict[str, list[str]] = {}
    enums_out: list[dict[str, Any]] = []
    for ek in sorted(scan["enums"]):
        e = scan["enums"][ek]
        mnames = [m["name"] for m in e["members"]]
        enum_lookup[ek] = mnames
        enum_lookup.setdefault(e["name"], mnames)
        enums_out.append({
            "enum_id": ek,
            "name": e["name"],
            "module": e["module"],
            "source_path": e["source_path"],
            "source_line": e["source_line"],
            "source_permalink": _permalink(commit, e["source_path"], e["source_line"]),
            "members": e["members"],
            "reviewed": True,
        })

    installed_ok = bool(scan["installed_pumapy_check"].get("byte_identical"))
    operations: list[dict[str, Any]] = []
    param_rows: list[dict[str, str]] = []
    aliases: list[dict[str, str]] = []
    constructors: list[dict[str, Any]] = []

    def _sig_status(mod: str, cls: str | None, mname: str, params: list[dict[str, Any]]) -> str:
        if not installed_ok:
            return "ast_only"
        status = _inspect_live_signature(mod, cls, mname, params)
        scan["installed_pumapy_check"]["signature_checks"] += 1
        if status.startswith("mismatch:"):
            scan["installed_pumapy_check"]["signature_mismatches"].append(f"{mod}.{cls or ''}.{mname}: {status}")
        return status

    def _emit_op(op: dict[str, Any], param_gaps: dict[str, str]) -> None:
        operations.append(op)
        param_rows.extend(_make_param_rows(op, canvas_defs, enum_lookup, param_gaps))

    # Build lookup of WhatsAppCommon methods for WhatsappBusinessActions inheritance
    wa_common = next((c for c in scan["classes"].values() if c["name"] == "WhatsAppCommon"), None)

    # 1. Process app classes (android & ios)
    for cls_key in sorted(scan["classes"]):
        cls = scan["classes"][cls_key]
        rel = cls["source_path"]
        is_app_file = rel.startswith("puma/apps/android/") or rel.startswith("puma/apps/ios/")
        if not is_app_file:
            continue
        is_ios = rel.startswith("puma/apps/ios/")
        platform = "ios" if is_ios else "android"
        parts = rel.split("/")
        if len(parts) < 5:
            # Direct files under apps/android/ (appium_actions.py) or apps/ios/ (date_picker.py)
            if cls["name"] == "AndroidAppiumActions":
                for m in cls["methods"]:
                    if m["name"] == "__init__":
                        constructors.append({
                            "constructor_id": "ctor:android:appium_actions:__init__",
                            "owner": cls["name"],
                            "platform": "android",
                            "source_path": rel,
                            "source_line": m["line"],
                            "parameters": m["params"],
                            "notes": "Deprecated since PUMA 3.0.0.",
                        })
                        continue
                    op = {
                        "operation_id": f"framework:android_appium_actions:{m['name']}",
                        "owner": cls["name"],
                        "platform": "android",
                        "app_id": "appium_actions",
                        "canvas_id": "framework",
                        "method": m["name"],
                        "source_path": rel,
                        "source_line": m["line"],
                        "source_permalink": _permalink(commit, rel, m["line"]),
                        "public_status": "deprecated_class_method",
                        "implementation_maturity": "legacy_deprecated",
                        "preconditions": "Legacy Android Appium session (deprecated since PUMA 3.0.0).",
                        "side_effects": "UI automation via raw Appium without StateGraph.",
                        "return_value": m["return_annotation"] or "None",
                        "required_state": "Not applicable",
                        "postcondition": "Not guaranteed (no StateGraph).",
                        "session_lifetime": "single_driver",
                        "cleanup": "driver.quit()",
                        "known_upstream_limitations": ["Deprecated since PUMA 3.0.0; replaced by StateGraph and PumaDriver."],
                        "canvas_status": "excluded_by_design",
                        "disposition": "deferred_legacy",
                        "disposition_rationale": "Deprecated base class replaced by StateGraph/AndroidPumaDriver.",
                        "denominator_class": "legacy_deprecated_excluded",
                        "alias_of": "",
                        "backing_for": "",
                        "parameters": m["params"],
                        "parameter_count": len(m["params"]),
                        "verified_signature": _sig_status(cls["module"], cls["name"], m["name"], m["params"]),
                    }
                    _emit_op(op, {})
            continue

        app_dir = parts[3]
        canvas_id = _app_dir_to_canvas(platform, app_dir)
        is_state_graph = any("StateGraph" in b for b in cls["bases"])
        is_legacy_wb = cls["name"] == "WhatsappBusinessActions"
        is_wb_common = cls["name"] == "WhatsAppCommon"
        if not (is_state_graph or is_legacy_wb):
            if is_wb_common:
                continue  # Handled via WhatsappBusinessActions inheritance below
            # Helper classes (State subclasses, PopUpHandler subclasses, Exception, dataclass Message)
            for m in cls["methods"]:
                if m["name"] == "__init__":
                    continue
                op = {
                    "operation_id": f"framework:{platform}_{app_dir}_{cls['name']}:{m['name']}",
                    "owner": cls["name"],
                    "platform": platform,
                    "app_id": app_dir,
                    "canvas_id": "framework",
                    "method": m["name"],
                    "source_path": rel,
                    "source_line": m["line"],
                    "source_permalink": _permalink(commit, rel, m["line"]),
                    "public_status": "internal_helper",
                    "implementation_maturity": "internal_only",
                    "preconditions": "Internal StateGraph state/popup/model helper.",
                    "side_effects": "Internal navigation or parsing helper.",
                    "return_value": m["return_annotation"] or "None",
                    "required_state": "Internal",
                    "postcondition": "Internal",
                    "session_lifetime": "within_action",
                    "cleanup": "None",
                    "known_upstream_limitations": [],
                    "canvas_status": "excluded_by_design",
                    "disposition": "internal_non_user_facing",
                    "disposition_rationale": "Internal state, popup handler, exception, or dataclass helper; not a user-facing app action.",
                    "denominator_class": "framework_internal_excluded",
                    "alias_of": "",
                    "backing_for": "",
                    "parameters": m["params"],
                    "parameter_count": len(m["params"]),
                    "verified_signature": _sig_status(cls["module"], cls["name"], m["name"], m["params"]),
                }
                _emit_op(op, {})
            continue

        file_lims = scan["file_limitations"].get(rel, [])
        methods_to_emit = [(cls, m) for m in cls["methods"]]
        if is_legacy_wb and wa_common is not None:
            own_names = {m["name"] for m in cls["methods"]}
            for inherited in wa_common["methods"]:
                if inherited["name"] == "__init__" or inherited["name"] in own_names:
                    continue
                methods_to_emit.append((wa_common, inherited))

        for owner_cls, m in methods_to_emit:
            mname = m["name"]
            if mname == "__init__":
                ctor_op = {
                    "operation_id": f"ctor:{platform}:{canvas_id}:__init__",
                    "owner": owner_cls["name"],
                    "platform": platform,
                    "app_id": app_dir,
                    "canvas_id": canvas_id,
                    "method": "__init__",
                    "source_path": owner_cls["source_path"],
                    "source_line": m["line"],
                    "source_permalink": _permalink(commit, owner_cls["source_path"], m["line"]),
                    "public_status": "constructor",
                    "implementation_maturity": "legacy_deprecated" if is_legacy_wb else "active",
                    "preconditions": f"Appium session and installed {canvas_id} ({cls['supported_version'] or 'unpinned'}).",
                    "side_effects": "Opens/attaches Appium driver session and registers popup handlers.",
                    "return_value": "instance",
                    "required_state": "initial_state",
                    "postcondition": "App object initialised.",
                    "session_lifetime": "session_open_until_quit",
                    "cleanup": "driver.quit()",
                    "known_upstream_limitations": _app_specific_limitations(platform, canvas_id, "__init__", file_lims, m["source_limitations"]),
                    "canvas_status": "inventory_only" if is_legacy_wb else "exposed_complete",
                    "disposition": "deferred_legacy" if is_legacy_wb else "covered",
                    "disposition_rationale": (
                        "Legacy deprecated constructor (not exposed for execution)."
                        if is_legacy_wb
                        else "Constructor options mapped through Canvas session_fields or native_session_defaults."
                    ),
                    "denominator_class": "legacy_deprecated_excluded" if is_legacy_wb else "eligible_constructor_option",
                    "alias_of": "",
                    "backing_for": "",
                    "parameters": m["params"],
                    "parameter_count": len(m["params"]),
                    "verified_signature": _sig_status(owner_cls["module"], owner_cls["name"], mname, m["params"]),
                }
                constructors.append({
                    "constructor_id": ctor_op["operation_id"],
                    "owner": owner_cls["name"],
                    "platform": platform,
                    "canvas_id": canvas_id,
                    "source_path": owner_cls["source_path"],
                    "source_line": m["line"],
                    "parameters": m["params"],
                    "notes": ctor_op["disposition_rationale"],
                })
                _emit_op(ctor_op, {})
                continue

            op_id = f"{platform}:{canvas_id}:{mname}"
            lims = _app_specific_limitations(platform, canvas_id, mname, file_lims, m["source_limitations"])
            param_gaps: dict[str, str] = {}

            if is_legacy_wb:
                wb_internal_helpers = {
                    "currently_at_homescreen",
                    "currently_in_conversation",
                    "currently_in_conversation_overview",
                    "get_conversation_row_elements",
                    "return_to_homescreen",
                }
                if mname in wb_internal_helpers:
                    pub_status = "internal_helper"
                    maturity = "internal_only"
                    c_status = "excluded_by_design"
                    disposition = "internal_non_user_facing"
                    rationale = "Internal navigation helper on deprecated WhatsAppCommon base class."
                    denom_class = "framework_internal_excluded"
                else:
                    pub_status = "legacy_method"
                    maturity = "legacy_deprecated"
                    c_status = "inventory_only"
                    disposition = "deferred_legacy"
                    rationale = "Deprecated since PUMA 3.0.0 (WhatsappBusinessActions/WhatsAppCommon does not use StateGraph); kept inventory_only in Canvas."
                    denom_class = "legacy_deprecated_excluded"
            elif m["is_private_backing"]:
                target_method = PRIVATE_ACTION_BACKING_MAP.get((app_dir, mname), mname.lstrip("_"))
                pub_status = "private_action_backing"
                maturity = "internal_only"
                c_status = "deduplicated_backing"
                disposition = "alias_traced"
                rationale = f"Private @action backing method invoked by public wrapper {platform}:{canvas_id}:{target_method}."
                denom_class = "private_backing_deduplicated"
                aliases.append({
                    "source_id": op_id,
                    "target_id": f"{platform}:{canvas_id}:{target_method}",
                    "kind": "private_action_backing",
                    "reason": rationale,
                })
            elif mname in ANDROID_INTERNAL_HELPERS and platform == "android":
                pub_status = "internal_helper"
                maturity = "internal_only"
                c_status = "excluded_by_design"
                disposition = "internal_non_user_facing"
                rationale = "Excluded internal StateGraph/navigation helper (listed in action_catalog.INTERNAL_HELPERS)."
                denom_class = "framework_internal_excluded"
            else:
                is_pred = mname in VERIFICATION_PREDICATES
                pub_status = "verification_predicate" if is_pred else ("state_graph_action" if m["is_action"] else "public_method")
                maturity = "real_device_only" if any("real device" in ln.lower() or "physical iphone" in ln.lower() for ln in lims) else (
                    "simulator_restricted" if any("simulator" in ln.lower() for ln in lims) else "unverified_on_device"
                )
                denom_class = "eligible_verification_predicate" if is_pred else "eligible_app_action"
                in_defs = canvas_id in canvas_defs and any(a["id"] == mname for a in canvas_defs[canvas_id].get("actions", []))
                if not in_defs:
                    c_status = "missing_from_catalog"
                    disposition = "unresolved"
                    rationale = (
                        "Undecorated public iOS method skipped by _local_ios_definitions() which filters strictly for @action decorators."
                        if is_ios and not m["is_action"]
                        else "Public upstream method absent from action_catalog.definitions()."
                    )
                else:
                    param_gaps, op_gaps = _inspect_action_contract_gaps(canvas_defs, canvas_id, mname, m["params"])
                    if op_gaps:
                        c_status = "exposed_partial"
                        disposition = "unresolved"
                        rationale = " | ".join(op_gaps)
                    else:
                        c_status = "exposed_complete"
                        disposition = "covered"
                        rationale = "Exposed in action_catalog.definitions() with matching upstream parameter signature and bounded contract."

            op = {
                "operation_id": op_id,
                "owner": owner_cls["name"],
                "platform": platform,
                "app_id": app_dir,
                "canvas_id": canvas_id,
                "method": mname,
                "source_path": owner_cls["source_path"],
                "source_line": m["line"],
                "source_permalink": _permalink(commit, owner_cls["source_path"], m["line"]),
                "public_status": pub_status,
                "implementation_maturity": maturity,
                "preconditions": f"Installed {canvas_id} ({cls['supported_version'] or 'unpinned'}) and active Appium session.",
                "side_effects": "Mutates device/app state or reads UI hierarchy depending on action.",
                "return_value": m["return_annotation"] or "None",
                "required_state": m["entry_state"] or ("not_decorated" if not m["is_action"] else "unspecified"),
                "postcondition": m["end_state"] or m["entry_state"] or "unspecified",
                "session_lifetime": "multi_step_shared_driver" if mname == "start_route" else "single_action_or_shared",
                "cleanup": "stop_route() required" if mname == "start_route" else ("end_call() / decline" if "start_" in mname and "call" in mname else "None"),
                "known_upstream_limitations": lims,
                "canvas_status": c_status,
                "disposition": disposition,
                "disposition_rationale": rationale,
                "denominator_class": denom_class,
                "alias_of": "",
                "backing_for": f"{platform}:{canvas_id}:{PRIVATE_ACTION_BACKING_MAP[(app_dir, mname)]}" if m["is_private_backing"] and (app_dir, mname) in PRIVATE_ACTION_BACKING_MAP else "",
                "parameters": m["params"],
                "parameter_count": len(m["params"]),
                "verified_signature": _sig_status(owner_cls["module"], owner_cls["name"], mname, m["params"]),
            }
            _emit_op(op, param_gaps)

            # Emit explicit alias traceability for telegram_web (same Telegram class, telegram_web_version=True)
            if platform == "android" and canvas_id == "telegram" and not m["is_private_backing"]:
                alias_id = f"android:telegram_web:{mname}"
                aliases.append({
                    "source_id": alias_id,
                    "target_id": op_id,
                    "kind": "package_alias",
                    "reason": "org.telegram.messenger.web uses the same Telegram class with telegram_web_version=True.",
                })
                _emit_op({
                    **op,
                    "operation_id": alias_id,
                    "canvas_id": "telegram_web",
                    "canvas_status": "deduplicated_alias",
                    "disposition": "alias_traced",
                    "disposition_rationale": "Package alias of android:telegram using Telegram(telegram_web_version=True).",
                    "denominator_class": "alias_deduplicated",
                    "alias_of": op_id,
                }, {})

    # 2. Process non-app classes (PumaDriver, AndroidPumaDriver, IOSPumaDriver, StateGraph, RouteSimulator, OCR, etc.)
    for cls_key in sorted(scan["classes"]):
        cls = scan["classes"][cls_key]
        rel = cls["source_path"]
        if rel.startswith("puma/apps/"):
            continue
        is_driver = cls["name"] in {"PumaDriver", "AndroidPumaDriver", "IOSPumaDriver"}
        is_template = cls["name"] == "TemplateApp"
        file_lims = scan["file_limitations"].get(rel, [])
        platform_scope = (
            "android" if cls["name"] == "AndroidPumaDriver" else
            "ios" if cls["name"] == "IOSPumaDriver" else
            "shared_driver" if cls["name"] == "PumaDriver" else
            "shared"
        )
        for m in cls["methods"]:
            mname = m["name"]
            if mname == "__init__":
                ctor_id = f"ctor:{'driver' if is_driver else 'util'}:{cls['name']}:__init__"
                constructors.append({
                    "constructor_id": ctor_id,
                    "owner": cls["name"],
                    "platform": platform_scope,
                    "source_path": rel,
                    "source_line": m["line"],
                    "parameters": m["params"],
                    "notes": "Core framework constructor.",
                })
                _emit_op({
                    "operation_id": ctor_id,
                    "owner": cls["name"],
                    "platform": platform_scope,
                    "app_id": cls["name"].lower(),
                    "canvas_id": "driver" if is_driver else "framework",
                    "method": "__init__",
                    "source_path": rel,
                    "source_line": m["line"],
                    "source_permalink": _permalink(commit, rel, m["line"]),
                    "public_status": "constructor",
                    "implementation_maturity": "template_example" if is_template else "internal_only",
                    "preconditions": "Appium server reachable for driver/StateGraph instances.",
                    "side_effects": "Creates or reuses cached Appium driver session per (appium_server, udid).",
                    "return_value": "instance",
                    "required_state": "Not applicable",
                    "postcondition": "Initialised.",
                    "session_lifetime": "session_open_until_quit",
                    "cleanup": "driver.quit()",
                    "known_upstream_limitations": [],
                    "canvas_status": "excluded_by_design",
                    "disposition": "internal_non_user_facing",
                    "disposition_rationale": "Framework/driver constructor managed internally by action_runner.py.",
                    "denominator_class": "framework_internal_excluded",
                    "alias_of": "",
                    "backing_for": "",
                    "parameters": m["params"],
                    "parameter_count": len(m["params"]),
                    "verified_signature": _sig_status(cls["module"], cls["name"], mname, m["params"]),
                }, {})
                continue

            if is_driver:
                if cls["name"] == "PumaDriver":
                    op_id = f"driver:shared:{mname}"
                elif cls["name"] == "AndroidPumaDriver":
                    op_id = f"driver:android:{mname}"
                else:
                    op_id = f"driver:ios:{mname}"

                is_loc_route = cls["name"] == "PumaDriver" and mname in DRIVER_LOCATION_ROUTE_METHODS
                is_override_reset = cls["name"] in {"AndroidPumaDriver", "IOSPumaDriver"} and mname == "reset_location"
                pub_status = "driver_property" if m["is_property"] else "driver_method"
                param_gaps = {}
                if is_loc_route:
                    in_android_drv = "device_location" in canvas_defs and any(
                        a["id"] == mname for a in canvas_defs["device_location"].get("actions", [])
                    )
                    in_ios_drv = "ios_device_location" in canvas_defs and any(
                        a["id"] == mname for a in canvas_defs["ios_device_location"].get("actions", [])
                    )
                    if not (in_android_drv and in_ios_drv):
                        c_status = "missing_from_catalog"
                        disposition = "unresolved"
                        missing_targets = [
                            cid for cid, ok in (("device_location", in_android_drv), ("ios_device_location", in_ios_drv)) if not ok
                        ]
                        rationale = f"Shared PumaDriver location/route simulation API absent from {', '.join(missing_targets)} in action_catalog.definitions()."
                    else:
                        pg_a, og_a = _inspect_action_contract_gaps(canvas_defs, "device_location", mname, m["params"])
                        pg_i, og_i = _inspect_action_contract_gaps(canvas_defs, "ios_device_location", mname, m["params"])
                        param_gaps = {**pg_a, **pg_i}
                        drv_op_gaps = list(dict.fromkeys([*og_a, *og_i]))
                        if drv_op_gaps:
                            c_status = "exposed_partial"
                            disposition = "unresolved"
                            rationale = " | ".join(drv_op_gaps)
                        elif not canvas_supports_routes:
                            c_status = "exposed_partial"
                            disposition = "unresolved"
                            rationale = "Catalogue contracts exposed on device_location and ios_device_location; multi-step runner support in action_runner.py still pending."
                        else:
                            c_status = "exposed_complete"
                            disposition = "covered"
                            rationale = "Exposed on device_location and ios_device_location with matching upstream signature and multi-step runner support."
                    denom_class = "eligible_driver_location_route"
                    maturity = "unverified_on_device"
                elif is_override_reset:
                    c_status = "deduplicated_alias"
                    disposition = "alias_traced"
                    rationale = f"Concrete platform override of abstract driver:shared:reset_location for {platform_scope}."
                    denom_class = "alias_deduplicated"
                    maturity = "unverified_on_device"
                    aliases.append({
                        "source_id": op_id,
                        "target_id": "driver:shared:reset_location",
                        "kind": "platform_override",
                        "reason": rationale,
                    })
                else:
                    c_status = "excluded_by_design"
                    disposition = "internal_non_user_facing"
                    rationale = "Low-level Appium/UI/key/screen driver plumbing used internally by StateGraph actions."
                    denom_class = "driver_plumbing_excluded"
                    maturity = "internal_only"

                op = {
                    "operation_id": op_id,
                    "owner": cls["name"],
                    "platform": platform_scope,
                    "app_id": "driver",
                    "canvas_id": "driver",
                    "method": mname,
                    "source_path": rel,
                    "source_line": m["line"],
                    "source_permalink": _permalink(commit, rel, m["line"]),
                    "public_status": pub_status,
                    "implementation_maturity": maturity,
                    "preconditions": "Active Appium session (mock location app on Android for location/route methods).",
                    "side_effects": "Controls simulated GPS, RouteSimulator threads, screen recording, or UI events.",
                    "return_value": m["return_annotation"] or "None",
                    "required_state": "Any",
                    "postcondition": "Location spoof active until stop_route()/reset_location()." if is_loc_route else "Driver state updated.",
                    "session_lifetime": "multi_step_shared_driver" if is_loc_route else "single_driver",
                    "cleanup": "stop_route(reset_location=True) / reset_location()" if is_loc_route else "None",
                    "known_upstream_limitations": _app_specific_limitations(platform_scope, "driver", mname, file_lims, m["source_limitations"]),
                    "canvas_status": c_status,
                    "disposition": disposition,
                    "disposition_rationale": rationale,
                    "denominator_class": denom_class,
                    "alias_of": "driver:shared:reset_location" if is_override_reset else "",
                    "backing_for": "",
                    "parameters": m["params"],
                    "parameter_count": len(m["params"]),
                    "verified_signature": _sig_status(cls["module"], cls["name"], mname, m["params"]),
                }
                _emit_op(op, param_gaps)

                # Also add explicit per-platform alias rows for the 9 shared location/route methods
                if is_loc_route:
                    for plat_tok in ("android", "ios"):
                        if mname == "reset_location":
                            continue  # concrete override row emitted directly from Android/IOSPumaDriver
                        plat_id = f"driver:{plat_tok}:{mname}"
                        aliases.append({
                            "source_id": plat_id,
                            "target_id": op_id,
                            "kind": "inherited_driver_method",
                            "reason": f"Inherited from PumaDriver.{mname} by {plat_tok} driver.",
                        })
                        _emit_op({
                            **op,
                            "operation_id": plat_id,
                            "platform": plat_tok,
                            "canvas_status": "deduplicated_alias",
                            "disposition": "alias_traced",
                            "disposition_rationale": f"Inherited alias of {op_id}.",
                            "denominator_class": "alias_deduplicated",
                            "alias_of": op_id,
                        }, {})
            else:
                slug = cls["module"].replace("puma.", "").replace(".", "_")
                op_id = f"framework:{slug}:{cls['name']}.{mname}"
                is_debug_or_unsafe = "debug" in rel or is_template
                _emit_op({
                    "operation_id": op_id,
                    "owner": cls["name"],
                    "platform": "shared",
                    "app_id": cls["name"].lower(),
                    "canvas_id": "framework",
                    "method": mname,
                    "source_path": rel,
                    "source_line": m["line"],
                    "source_permalink": _permalink(commit, rel, m["line"]),
                    "public_status": "framework_api",
                    "implementation_maturity": "template_example" if is_template else "internal_only",
                    "preconditions": "Framework authoring or internal runtime context.",
                    "side_effects": "Framework helper operation.",
                    "return_value": m["return_annotation"] or "None",
                    "required_state": "Not applicable",
                    "postcondition": "Not applicable",
                    "session_lifetime": "within_call",
                    "cleanup": "None",
                    "known_upstream_limitations": _app_specific_limitations("shared", "framework", mname, file_lims, m["source_limitations"]),
                    "canvas_status": "excluded_by_design",
                    "disposition": "internal_non_user_facing",
                    "disposition_rationale": (
                        "Developer template/debug API; not a user-facing workflow action."
                        if is_debug_or_unsafe
                        else "Internal StateGraph/RouteSimulator/utility API used by app implementations or PumaDriver."
                    ),
                    "denominator_class": "unsafe_or_dev_only_excluded" if is_debug_or_unsafe else "framework_internal_excluded",
                    "alias_of": "",
                    "backing_for": "",
                    "parameters": m["params"],
                    "parameter_count": len(m["params"]),
                    "verified_signature": _sig_status(cls["module"], cls["name"], mname, m["params"]),
                }, {})

    # 3. Process top-level public functions (ocr, locators, popup_handler, video_utils, wait, xpath_utils, debug, gtl_logging, route_simulator, date_picker, etc.)
    for fn in scan["top_functions"]:
        rel = fn["source_path"]
        slug = fn["module"].replace("puma.", "").replace(".", "_")
        is_dev_only = "debug" in rel or "app_template" in rel or "appium_actions" in rel
        op_id = f"framework:{slug}:{fn['name']}"
        _emit_op({
            "operation_id": op_id,
            "owner": fn["module"],
            "platform": "ios" if "/ios/" in rel else ("android" if "/android/" in rel else "shared"),
            "app_id": slug,
            "canvas_id": "framework",
            "method": fn["name"],
            "source_path": rel,
            "source_line": fn["source_line"],
            "source_permalink": _permalink(commit, rel, fn["source_line"]),
            "public_status": "utility_function",
            "implementation_maturity": "internal_only",
            "preconditions": "Python library context.",
            "side_effects": "Opens UI popup/window for debug helpers; otherwise helper/IO/network call.",
            "return_value": fn["return_annotation"] or "None",
            "required_state": "Not applicable",
            "postcondition": "Not applicable",
            "session_lifetime": "within_call",
            "cleanup": "None",
            "known_upstream_limitations": _app_specific_limitations("shared", "framework", fn["name"], scan["file_limitations"].get(rel, []), fn["source_limitations"]),
            "canvas_status": "excluded_by_design",
            "disposition": "internal_non_user_facing",
            "disposition_rationale": (
                "Developer/debug helper not safe or meaningful as a headless workflow action."
                if is_dev_only
                else "Library helper invoked internally by StateGraph modules or PumaDriver."
            ),
            "denominator_class": "unsafe_or_dev_only_excluded" if is_dev_only else "framework_internal_excluded",
            "alias_of": "",
            "backing_for": "",
            "parameters": fn["params"],
            "parameter_count": len(fn["params"]),
            "verified_signature": _sig_status(fn["module"], None, fn["name"], fn["params"]),
        }, {})

    # Denominator rollups
    eligible_classes = {
        "eligible_app_action",
        "eligible_verification_predicate",
        "eligible_driver_location_route",
    }
    by_app: dict[str, dict[str, int]] = {}
    by_platform: dict[str, dict[str, int]] = {}
    for op in operations:
        cid = op["canvas_id"]
        plat = op["platform"]
        for bucket_map, key in ((by_app, cid), (by_platform, plat)):
            b = bucket_map.setdefault(key, {
                "raw": 0,
                "eligible": 0,
                "covered": 0,
                "unresolved": 0,
                "exposed_complete": 0,
                "exposed_partial": 0,
                "missing": 0,
            })
            b["raw"] += 1
            if op["denominator_class"] in eligible_classes:
                b["eligible"] += 1
                if op["disposition"] == "covered":
                    b["covered"] += 1
                elif op["disposition"] == "unresolved":
                    b["unresolved"] += 1
                if op["canvas_status"] == "exposed_complete":
                    b["exposed_complete"] += 1
                elif op["canvas_status"] == "exposed_partial":
                    b["exposed_partial"] += 1
                elif op["canvas_status"] in {"missing_from_catalog", "missing_from_runner"}:
                    b["missing"] += 1

    eligible_ops = [op for op in operations if op["denominator_class"] in eligible_classes]
    denominators = {
        "raw_total_operations": len(operations),
        "eligible_total_operations": len(eligible_ops),
        "eligible_covered": sum(1 for op in eligible_ops if op["disposition"] == "covered"),
        "eligible_unresolved": sum(1 for op in eligible_ops if op["disposition"] == "unresolved"),
        "by_denominator_class": dict(sorted(Counter(op["denominator_class"] for op in operations).items())),
        "by_canvas_status": dict(sorted(Counter(op["canvas_status"] for op in operations).items())),
        "by_disposition": dict(sorted(Counter(op["disposition"] for op in operations).items())),
        "by_platform": dict(sorted(by_platform.items())),
        "by_app": dict(sorted(by_app.items())),
    }

    workflows = _build_workflows(operations, canvas_supports_routes)
    starter_check = _starter_csv_cross_check(
        Path(starter_csv) if starter_csv else None,
        operations,
    )

    inventory_doc: dict[str, Any] = {
        "schema_version": 1,
        "canvas_baseline_commit": _canvas_baseline_commit(),
        "pinned_upstream": {
            "repository": "https://github.com/NetherlandsForensicInstitute/puma",
            "version": scan["version"],
            "commit": commit,
            "py_file_count": scan["py_file_count"],
            "tree_sha256": scan["tree_sha256"],
            "installed_pumapy_check": scan["installed_pumapy_check"],
            "upstream_app_dirs_android": scan["android_app_dirs"],
            "upstream_app_dirs_ios": scan["ios_app_dirs"],
            "missing_from_capability_register": {
                "android": missing_android_apps,
                "ios": missing_ios_apps,
            },
        },
        "starter_csv_cross_check": starter_check,
        "denominators": denominators,
        "enums": enums_out,
        "constructors": constructors,
        "aliases": aliases,
        "operations": operations,
        "canvas_registry_summary": {
            "definitions_count": len(canvas_defs),
            "full_registry_count": len(canvas_reg),
            "runner_supports_driver_routes": canvas_supports_routes,
        },
    }
    return inventory_doc, param_rows, workflows


def write_parity_artifacts(
    inventory_doc: dict[str, Any],
    param_rows: list[dict[str, str]],
    workflows: list[dict[str, Any]],
    out_dir: Path | str = DEFAULT_OUT_DIR,
) -> dict[str, Path]:
    """Write the three machine-readable parity artefacts deterministically."""
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    inv_path = target / "PUMAPY_API_INVENTORY.json"
    param_path = target / "PUMAPY_PARAMETER_MATRIX.csv"
    wf_path = target / "PUMAPY_WORKFLOW_MATRIX.csv"

    inv_path.write_text(json.dumps(inventory_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    with param_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(PARAMETER_CSV_COLUMNS))
        writer.writeheader()
        writer.writerows(param_rows)
    with wf_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(WORKFLOW_CSV_COLUMNS))
        writer.writeheader()
        writer.writerows(workflows)
    return {"inventory": inv_path, "parameters": param_path, "workflows": wf_path}


def load_committed_artifacts(out_dir: Path | str = DEFAULT_OUT_DIR) -> tuple[dict[str, Any], list[dict[str, str]], list[dict[str, str]]]:
    """Load previously generated parity artefacts from disk."""
    target = Path(out_dir)
    inv = json.loads((target / "PUMAPY_API_INVENTORY.json").read_text(encoding="utf-8"))
    with (target / "PUMAPY_PARAMETER_MATRIX.csv").open("r", encoding="utf-8", newline="") as fh:
        params = list(csv.DictReader(fh))
    with (target / "PUMAPY_WORKFLOW_MATRIX.csv").open("r", encoding="utf-8", newline="") as fh:
        wfs = list(csv.DictReader(fh))
    return inv, params, wfs


def _scan_methods_index(scan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Build a canonical method index from an AST scan for drift comparison."""
    index: dict[str, dict[str, Any]] = {}
    for cls in scan["classes"].values():
        rel = cls["source_path"]
        is_app = rel.startswith("puma/apps/android/") or rel.startswith("puma/apps/ios/")
        is_sg = any("StateGraph" in b for b in cls["bases"])
        if is_app and is_sg:
            plat = "ios" if rel.startswith("puma/apps/ios/") else "android"
            app_dir = rel.split("/")[3]
            cid = _app_dir_to_canvas(plat, app_dir)
            for m in cls["methods"]:
                if m["name"] == "__init__":
                    continue
                op_id = f"{plat}:{cid}:{m['name']}"
                index[op_id] = m
        elif cls["name"] == "PumaDriver":
            for m in cls["methods"]:
                if m["name"] in DRIVER_LOCATION_ROUTE_METHODS:
                    index[f"driver:shared:{m['name']}"] = m
    return index


def evaluate_parity_gate(
    upstream_scan: dict[str, Any],
    inventory_doc: dict[str, Any],
    param_rows: list[dict[str, str]],
    *,
    canvas_defs: dict[str, dict] | None = None,
    allow_unresolved: bool = False,
) -> dict[str, Any]:
    """Evaluate CI parity gate checks against upstream AST, committed inventory, and Canvas defs.

    Returns ``{"ok": bool, "failures": list[dict], "summary": dict}``.
    """
    failures: list[dict[str, str]] = []
    inv_ops = {op["operation_id"]: op for op in inventory_doc.get("operations", [])}
    inv_enums = {e["enum_id"]: e for e in inventory_doc.get("enums", [])}
    params_by_op: dict[str, dict[str, dict[str, str]]] = {}
    for row in param_rows:
        params_by_op.setdefault(row["operation_id"], {})[row["param_name"]] = row

    live_index = _scan_methods_index(upstream_scan)

    # 1. Unmapped new upstream methods
    for op_id in sorted(live_index):
        if op_id not in inv_ops:
            failures.append({
                "code": "unmapped_upstream_method",
                "operation_id": op_id,
                "detail": f"Upstream method {op_id} is absent from PUMAPY_API_INVENTORY.json.",
            })

    # 2. Lost parameters & 3. Changed defaults & 6. Silently dropped arguments
    for op_id, live_m in sorted(live_index.items()):
        inv_op = inv_ops.get(op_id)
        if inv_op is None:
            continue
        recorded_params = {p["name"]: p for p in inv_op.get("parameters", [])}
        matrix_params = params_by_op.get(op_id, {})
        for lp in live_m["params"]:
            pname = lp["name"]
            if pname not in recorded_params:
                failures.append({
                    "code": "lost_parameter",
                    "operation_id": op_id,
                    "detail": f"Upstream parameter '{pname}' missing from inventory operation {op_id}.",
                })
                continue
            rp = recorded_params[pname]
            if lp.get("default_raw", "") != rp.get("default_raw", ""):
                failures.append({
                    "code": "changed_default",
                    "operation_id": op_id,
                    "detail": (
                        f"Default for {op_id}.{pname} changed from "
                        f"{rp.get('default_raw')!r} to {lp.get('default_raw')!r}."
                    ),
                })
            if pname not in matrix_params:
                failures.append({
                    "code": "lost_parameter_matrix_row",
                    "operation_id": op_id,
                    "detail": f"Parameter '{pname}' missing from PUMAPY_PARAMETER_MATRIX.csv for {op_id}.",
                })

            # Silently dropped argument check against live Canvas definitions
            if canvas_defs is not None and inv_op.get("canvas_status") in {"exposed_complete", "exposed_partial"}:
                if not pname.startswith("*") and pname not in {"verify_with", "predicate", "before_submit"}:
                    target_cids = (
                        ("device_location", "ios_device_location")
                        if inv_op.get("canvas_id") == "driver" and inv_op.get("method") in DRIVER_LOCATION_ROUTE_METHODS
                        else (inv_op["canvas_id"],)
                    )
                    for target_cid in target_cids:
                        c_app = canvas_defs.get(target_cid)
                        c_act = next((a for a in (c_app or {}).get("actions", []) if a["id"] == inv_op["method"]), None)
                        c_fields = {f["name"] for f in (c_act or {}).get("fields", [])}
                        if c_act is not None and pname not in c_fields:
                            failures.append({
                                "code": "silently_dropped_argument",
                                "operation_id": op_id,
                                "detail": f"Upstream argument '{pname}' dropped from Canvas definition {target_cid}.{inv_op['method']}.",
                            })

    # 4. Unreviewed enum members
    for enum_id, live_e in sorted(upstream_scan.get("enums", {}).items()):
        rec_e = inv_enums.get(enum_id)
        if rec_e is None:
            failures.append({
                "code": "unreviewed_enum",
                "operation_id": enum_id,
                "detail": f"New upstream enum {enum_id} is absent from inventory.",
            })
            continue
        live_members = {m["name"]: m["value"] for m in live_e["members"]}
        rec_members = {m["name"]: m["value"] for m in rec_e["members"]}
        for mname, mval in live_members.items():
            if mname not in rec_members or rec_members[mname] != mval:
                failures.append({
                    "code": "unreviewed_enum_member",
                    "operation_id": enum_id,
                    "detail": f"Enum {enum_id}.{mname} ({mval}) is new or changed vs reviewed value {rec_members.get(mname)!r}.",
                })
        if not rec_e.get("reviewed", False):
            failures.append({
                "code": "unreviewed_enum",
                "operation_id": enum_id,
                "detail": f"Enum {enum_id} is marked unreviewed.",
            })

    # 5. Unsupported claims & 7. Unresolved disposition gate
    unresolved_count = 0
    for op_id, inv_op in sorted(inv_ops.items()):
        c_status = inv_op.get("canvas_status", "")
        disp = inv_op.get("disposition", "")
        if disp == "unresolved":
            unresolved_count += 1
            if not allow_unresolved:
                failures.append({
                    "code": "unresolved_gap",
                    "operation_id": op_id,
                    "detail": inv_op.get("disposition_rationale", "Unresolved parity gap."),
                })
        if c_status == "exposed_complete" or disp == "covered":
            if inv_op.get("public_status") == "constructor":
                continue
            if canvas_defs is not None:
                target_cids = (
                    ("device_location", "ios_device_location")
                    if inv_op.get("canvas_id") == "driver" and inv_op.get("method") in DRIVER_LOCATION_ROUTE_METHODS
                    else (inv_op.get("canvas_id", ""),)
                )
                for target_cid in target_cids:
                    c_app = canvas_defs.get(target_cid)
                    c_act = next((a for a in (c_app or {}).get("actions", []) if a["id"] == inv_op.get("method")), None)
                    if c_act is None:
                        failures.append({
                            "code": "unsupported_claim",
                            "operation_id": op_id,
                            "detail": f"{op_id} claims '{c_status}' / '{disp}' but is absent from {target_cid} in action_catalog.definitions().",
                        })
            for pname, prow in params_by_op.get(op_id, {}).items():
                if prow.get("round_trip_status") not in {"ok", "alias_traced", "backing_traced", "excluded"}:
                    failures.append({
                        "code": "unsupported_claim",
                        "operation_id": op_id,
                        "detail": f"{op_id} claims '{c_status}' / '{disp}' yet parameter '{pname}' has round_trip_status='{prow.get('round_trip_status')}'.",
                    })

    counts = dict(sorted(Counter(f["code"] for f in failures).items()))
    return {
        "ok": len(failures) == 0,
        "failures": failures,
        "summary": {
            "total_failures": len(failures),
            "unresolved_entries": unresolved_count,
            "failure_counts_by_code": counts,
            "allow_unresolved": allow_unresolved,
        },
    }
