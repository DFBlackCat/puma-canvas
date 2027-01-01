"""Read public PUMA action signatures from the capability register and local Git objects."""

import ast
import copy
import importlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import zipfile
from collections import OrderedDict, deque
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from puma_canvas.catalog.introspector import describe_method, find_method
import presentation_catalog

LABELS = {
    "url": "URL", "url_string": "URL", "expected_url": "Expected URL", "expected_title": "Expected page title",
    "conversation": "Recipient / conversation", "recipient": "Recipient", "recipients": "Recipients",
    "receiver": "Recipient", "message_text": "Message text", "message": "Message text",
    "to": "Recipient", "to_chat": "Destination conversation", "chat_name": "Recipient / chat",
    "attachment": "Attachment", "attachment_path": "Attachment path", "body": "Message body",
    "query": "Search query", "peer_display": "Recipient display name", "chat": "Recipient / chat",
    "own_display": "Signed-in test account display name", "own_username": "Signed-in test username",
    "peer_username": "Approved recipient username", "approved_username": "Approved recipient username",
    "writes_authorized": "Allow sending to approved test contacts",
}
REQUIRES_TARGET = re.compile(r"^(send|reply|forward|share|call|invite|start_voice|start_video)_")
TARGETS = {"conversation", "recipient", "recipients", "receiver", "to", "to_chat", "chat_name",
           "username", "user", "target", "email", "receivers", "address", "chat", "peer_display"}
# Recipient, contact, username, email, and telephone inputs. "address" and "target" stay out:
# maps uses address, and some actions use target for a message id rather than a person.
RECIPIENT_INPUTS = {
    "conversation", "recipient", "recipients", "receiver", "to", "to_chat", "chat_name",
    "chat", "contact", "contact_name", "peer_display", "peer_username", "approved_username",
    "username", "user", "email", "phone", "telephone", "phone_number", "mobile", "msisdn",
    "person", "receivers", "members", "new_members", "member", "teleguard_id",
}
ACCOUNT_INPUTS = {"own_username", "own_display"}
FIXTURE_PARAMS = {"attachment", "attachment_path", "file_path", "source_path", "destination_path",
                  "url", "url_string", "gpx_file", "media_path"}
DEVICE_LOCAL_FILE_FIELDS = {
    "attachment", "attachment_path", "file_path", "source_path", "destination_path",
    "gpx_file", "media_path", "filename", "filenames", "folder_path", "destination",
    "directory_name", "photo_dir_name",
}
DEVICE_LOCAL_FILE_OUTPUT_ACTIONS = {
    "create_folder", "search_file", "rename_file", "rename_folder", "copy_file", "move_file",
    "preview_png", "compress_files", "extract_zip", "move_to_bin", "restore_from_bin",
    "download_file",
}
URL_OUTPUT_ACTIONS = {"visit_url", "visit_url_private", "get_current_url"}
CHECKS = {"manual", "true", "false", "contains", "equals"}
GOOGLE_MAPS_TRANSPORT_ACTIONS = {"get_directions", "start_navigation", "start_route"}
TRANSPORT_TYPE_CHOICES = [
    {"value": "CAR", "label": "Driving"},
    {"value": "BIKE", "label": "Cycling"},
]
TEMPLATE_VAR_PATTERN = re.compile(r"\{\{([a-zA-Z0-9_.-]+)\}\}")
NODE_OUTPUT_VAR_PATTERN = re.compile(r"^node\.([a-zA-Z0-9_-]+)\.output(?:\.([a-zA-Z0-9_.-]+))?$")
PEER_DEVICE_VAR_PATTERN = re.compile(r"^peer\.([a-zA-Z0-9_-]+)\.(alias|persona\.name|account\.display|account\.login|contact\.display|contact\.identifier)$")
SUPPORTED_CONTEXT_VARS = {
    "seed": {"type": "integer", "source_group": "scenario", "label": "Scenario seed", "description": "Deterministic random integer derived from the scenario seed"},
    "seq": {"type": "integer", "source_group": "scenario", "label": "Step number", "description": "1-based step index inside the execution"},
    "rand_int": {"type": "integer", "source_group": "generated", "label": "Random integer", "description": "Deterministic integer generated from the scenario seed"},
    "rand_text": {"type": "string", "source_group": "generated", "label": "Random marker", "description": "Deterministic alphanumeric string from the scenario seed"},
    "run.id": {"type": "string", "source_group": "scenario", "label": "Run ID", "description": "Unique identifier assigned for the execution run"},
    "device.alias": {"type": "string", "source_group": "profile", "label": "Phone name", "description": "Friendly name of the assigned executing phone"},
    "device.serial": {"type": "string", "source_group": "profile", "label": "Phone serial", "description": "Hardware or ADB serial of the assigned phone"},
    "device.purpose": {"type": "string", "source_group": "profile", "label": "Phone purpose", "description": "Configured practitioner purpose for the assigned phone"},
    "persona.name": {"type": "string", "source_group": "profile", "label": "Assigned persona", "description": "Reusable test persona assigned to this device profile"},
    "account.login": {"type": "string", "source_group": "profile", "label": "Account login", "description": "Test account handle, number, or email from the device/app profile"},
    "account.display": {"type": "string", "source_group": "profile", "label": "Account display name", "description": "Test account display name from the device/app profile"},
    "contact.display": {"type": "string", "source_group": "profile", "label": "Configured recipient", "description": "Configured test recipient display name on the profile or target device"},
    "contact.identifier": {"type": "string", "source_group": "profile", "label": "Recipient identifier", "description": "Configured test recipient handle, telephone number, or username"},
    "target.device.alias": {"type": "string", "source_group": "profile", "label": "Target phone name", "description": "Friendly name of the linked target device"},
    "target.persona.name": {"type": "string", "source_group": "profile", "label": "Target persona", "description": "Assigned test persona of the linked target device"},
    "target.account.display": {"type": "string", "source_group": "profile", "label": "Target account display name", "description": "Configured account display name on the linked target device"},
    "target.account.login": {"type": "string", "source_group": "profile", "label": "Target account login", "description": "Configured account identifier on the linked target device"},
}

# Internal helper methods & StateGraph overrides that must never be exposed as user actions.
INTERNAL_HELPERS = {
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
}

# Post-action verification helpers (callable predicates rather than standalone flows).
VERIFICATION_PREDICATES = {
    "is_message_marked_sent",
    "is_message_marked_delivered",
    "is_message_marked_not_delivered",
    "is_message_marked_read",
    "in_connected_call",
    "group_exists",
    "is_page_title",
    "is_route_finished",
}
DRIVER_LOCATION_ROUTE_METHODS = (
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
DRIVER_TRANSPORT_MODE_CHOICES = [
    {"value": "car", "label": "Driving"},
    {"value": "bike", "label": "Cycling"},
    {"value": "foot", "label": "Walking"},
]
_MAPS_SESSION_STATEFUL_ACTIONS = frozenset({"start_navigation", "end_navigation", "start_route", "stop_route"})
_MAPS_SIMULATED_LOCATION_ACTIONS = frozenset({"start_route", "stop_route"})

_MAX_CACHE_ENTRIES = 16
_DEF_CACHE: OrderedDict[tuple, dict[str, dict]] = OrderedDict()
_REG_CACHE: OrderedDict[tuple, list[dict]] = OrderedDict()
_STATE_CACHE: OrderedDict[tuple, dict[str, dict]] = OrderedDict()
_REGISTER_NATIVE_CACHE: tuple[str, int, int, bool] | None = None
_CACHE_LOCK = threading.RLock()


def _cache_put(cache: OrderedDict, key: tuple, value: object) -> None:
    if key in cache:
        cache.move_to_end(key)
    elif len(cache) >= _MAX_CACHE_ENTRIES:
        cache.popitem(last=False)
    cache[key] = value


def clear_cache() -> None:
    """Clear cached capability definitions and registry metadata."""
    global _REGISTER_NATIVE_CACHE
    with _CACHE_LOCK:
        _DEF_CACHE.clear()
        _REG_CACHE.clear()
        _STATE_CACHE.clear()
        _REGISTER_NATIVE_CACHE = None


_GIT_SHA_RE = re.compile(r"[0-9a-f]{40,64}")


def _repo_head(repo: Path) -> str:
    repo = Path(repo)
    try:
        dot_git = repo / ".git"
        git_dir: Path | None = None
        common_dir: Path | None = None
        if dot_git.is_dir():
            git_dir = dot_git
            common_dir = dot_git
        elif dot_git.is_file():
            lines = dot_git.read_text(encoding="utf-8", errors="replace").splitlines()
            first = lines[0].strip() if lines else ""
            if first.startswith("gitdir:"):
                raw_git = first[7:].strip()
                if raw_git:
                    gpath = Path(raw_git)
                    git_dir = gpath if gpath.is_absolute() else (repo / gpath).resolve()
                    cfile = git_dir / "commondir"
                    if cfile.is_file():
                        raw_common = cfile.read_text(encoding="utf-8", errors="replace").strip()
                        if raw_common:
                            cpath = Path(raw_common)
                            common_dir = cpath if cpath.is_absolute() else (git_dir / cpath).resolve()
                        else:
                            common_dir = git_dir
                    else:
                        common_dir = git_dir
        if git_dir is not None and common_dir is not None:
            head_file = git_dir / "HEAD"
            if head_file.is_file():
                head_txt = head_file.read_text(encoding="utf-8", errors="replace").strip()
                if _GIT_SHA_RE.fullmatch(head_txt):
                    return head_txt
                if head_txt.startswith("ref: "):
                    ref = head_txt[5:].strip()
                    if ref and not ref.startswith("/") and ".." not in ref.split("/"):
                        loose_found = False
                        candidates = [git_dir / ref]
                        if common_dir != git_dir:
                            candidates.append(common_dir / ref)
                        for ref_path in candidates:
                            if ref_path.is_file():
                                loose_found = True
                                sha = ref_path.read_text(encoding="utf-8", errors="replace").strip()
                                if _GIT_SHA_RE.fullmatch(sha):
                                    return sha
                                break
                        if not loose_found:
                            packed = common_dir / "packed-refs"
                            if packed.is_file():
                                suffix = f" {ref}"
                                for line in packed.read_text(encoding="utf-8", errors="replace").splitlines():
                                    if not line or line[0] in "#^":
                                        continue
                                    if line.endswith(suffix):
                                        sha, _, target = line.partition(" ")
                                        if target == ref and _GIT_SHA_RE.fullmatch(sha):
                                            return sha
    except OSError:
        pass
    try:
        if not dot_git.exists():
            return ""
        return _git(repo, "rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return ""


_PROJECT_ROOT = Path(__file__).resolve().parent
_REGISTER_REL = Path("docs") / "puma_app_capabilities.json"


def resolve_capability_register(research: Path | None = None) -> Path:
    """Resolve docs/puma_app_capabilities.json in priority order.

    1. Explicit ``research`` argument (when supplied and containing the file).
    2. ``PUMA_RESEARCH_ROOT`` environment variable (when set and containing the file).
    3. Installed sibling layout ``PROJECT.parent / "docs" / "puma_app_capabilities.json"``.
    4. Repo-bundled ``PROJECT / "docs" / "puma_app_capabilities.json"``.
    """
    candidates: list[Path] = []
    if research is not None:
        candidates.append(Path(research) / _REGISTER_REL)
    env_raw = os.environ.get("PUMA_RESEARCH_ROOT", "").strip()
    if env_raw:
        env_path = Path(env_raw) / _REGISTER_REL
        if env_path not in candidates:
            candidates.append(env_path)
    sibling_path = _PROJECT_ROOT.parent / _REGISTER_REL
    if sibling_path not in candidates:
        candidates.append(sibling_path)
    bundled_path = _PROJECT_ROOT / _REGISTER_REL
    if bundled_path not in candidates:
        candidates.append(bundled_path)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0] if candidates else bundled_path


def native_distribution(research: Path) -> dict:
    register = resolve_capability_register(research)
    if not register.is_file():
        return {}
    return json.loads(register.read_text(encoding="utf-8-sig")).get("native_distribution") or {}


def _file_sig(path: Path) -> tuple[int, int]:
    try:
        st = path.stat()
    except OSError:
        return (0, 0)
    return (int(st.st_mtime_ns), int(st.st_size))


def _is_native_register(register: Path, reg_sig: tuple[int, int]) -> bool:
    global _REGISTER_NATIVE_CACHE
    if reg_sig == (0, 0):
        return False
    reg_str = str(register.resolve())
    with _CACHE_LOCK:
        cached = _REGISTER_NATIVE_CACHE
        if cached is not None and cached[0] == reg_str and cached[1] == reg_sig[0] and cached[2] == reg_sig[1]:
            return cached[3]
    try:
        raw = json.loads(register.read_text(encoding="utf-8-sig"))
        is_native = bool(raw.get("native_distribution"))
    except (OSError, ValueError, TypeError):
        is_native = False
    with _CACHE_LOCK:
        _REGISTER_NATIVE_CACHE = (reg_str, reg_sig[0], reg_sig[1], is_native)
    return is_native


def catalog_cache_key(research: Path) -> tuple:
    """Cache identity for definitions, the registry, and state models.

    The puma HEAD commit is included so local iOS sources invalidate the cache
    even when the Android capability register is unchanged.
    """
    register = resolve_capability_register(research)
    reg_sig = _file_sig(register) if register.is_file() else (0, 0)
    bundles = _bundles_root_str()
    bundles_dir = Path(bundles) if bundles else None
    bundle_mtime = bundles_dir.stat().st_mtime_ns if bundles_dir and bundles_dir.is_dir() else 0
    disabled_sig: tuple[int, int] = (0, 0)
    manifest_sigs: tuple[tuple[str, str, int, int], ...] = ()
    if not _is_native_register(register, reg_sig) and bundles_dir is not None and bundles_dir.is_dir():
        disabled_path = bundles_dir / "_disabled_builtins.json"
        if disabled_path.is_file():
            disabled_sig = _file_sig(disabled_path)
        sigs: list[tuple[str, str, int, int]] = []
        try:
            for child in sorted(bundles_dir.iterdir(), key=lambda p: p.name):
                if not child.is_dir():
                    continue
                for rel in ("manifest.json", "active/manifest.json"):
                    mf = child / rel
                    if mf.is_file():
                        ms = _file_sig(mf)
                        sigs.append((child.name, rel, ms[0], ms[1]))
        except OSError:
            pass
        manifest_sigs = tuple(sigs)
    return (
        str(Path(research).resolve()),
        str(register.resolve()),
        reg_sig,
        bundles,
        bundle_mtime,
        disabled_sig,
        manifest_sigs,
        _repo_head(Path(research) / "puma"),
        sys.platform,
    )


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(repo), *args], encoding="utf-8",
                                   stderr=subprocess.DEVNULL, timeout=15).strip()


def _unwrapped_annotation(node: ast.arg) -> str:
    annotation = ast.unparse(node.annotation) if node.annotation else ""
    annotation = annotation.strip("'\"").replace("typing.", "").replace("None | ", "").replace(" | None", "").strip()
    if annotation.startswith("Optional[") and annotation.endswith("]"):
        annotation = annotation[9:-1].strip()
    return annotation


def _field_kind(node: ast.arg, default: ast.expr | None) -> str:
    name = node.arg
    annotation = _unwrapped_annotation(node)
    if name in {"url", "url_string"} or name.endswith("_url"):
        return "url"
    if annotation in {"datetime", "datetime.datetime"}:
        return "text"
    if annotation in {"bool", "int", "float"}:
        return {"bool": "boolean", "int": "integer", "float": "number"}[annotation]
    if annotation and annotation != "str":
        return "json"
    if isinstance(default, ast.Constant) and type(default.value) in (bool, int, float):
        return {bool: "boolean", int: "integer", float: "number"}[type(default.value)]
    if name in {"receivers", "recipients"}:
        return "json"
    if name in {"message", "message_text", "body", "text", "caption", "description"}:
        return "multiline"
    return "text"


def _session_fields(owner: ast.ClassDef) -> tuple[list[dict], bool]:
    constructor = next((fn for fn in owner.body if isinstance(fn, ast.FunctionDef) and fn.name == "__init__"), None)
    fields = (_fields(constructor, "") or []) if constructor else []
    return ([field for field in fields if field["name"] not in {"device_udid", "app_package", "journal_dir"}
             and (field["required"] or field["name"] == "writes_authorized")],
            any(field["name"] == "journal_dir" for field in fields))


def _fields(method: ast.FunctionDef, action: str, *, class_name: str = "", app_id: str = "") -> list[dict] | None:
    args = method.args
    if args.posonlyargs or args.vararg:
        return None
    regular = len(args.args)
    aligned = [None] * (regular - len(args.defaults)) + args.defaults
    fields = []
    for node, default in [*zip(args.args[1:], aligned[1:]), *zip(args.kwonlyargs, args.kw_defaults)]:
        name = node.arg
        if name in {"verify_with", "predicate", "before_submit"} or (node.annotation and "Callable" in ast.unparse(node.annotation)):
            if default is None:
                return None
            continue
        optional_ios_conversation = (
            app_id.startswith("ios_")
            and name == "conversation"
            and isinstance(default, ast.Constant)
            and default.value is None
        )
        # Snapchat.send_snap supports my_story / public_story with recipients=None.
        # On iOS messaging apps, conversation=None defaults to the currently open chat.
        force_target = bool(REQUIRES_TARGET.match(action)) and name in TARGETS and not (
            (class_name == "Snapchat" and action == "send_snap" and name == "recipients")
            or optional_ios_conversation
        )
        field = {"name": name, "label": LABELS.get(name, name.replace("_", " ").capitalize()),
                 "kind": _field_kind(node, default),
                 "required": default is None or force_target}
        if _unwrapped_annotation(node) in {"datetime", "datetime.datetime"}:
            field["format"] = "datetime"
        if default is not None:
            field["default"] = ast.unparse(default)
        fields.append(field)
    return fields


APPLE_MAPS_TRANSPORT_CHOICES = [
    {"value": "CAR", "label": "Driving"},
    {"value": "WALK", "label": "Walking"},
    {"value": "TRANSIT", "label": "Transit"},
    {"value": "BIKE", "label": "Cycling"},
]
APPLE_MAPS_ROUTE_TRANSPORT_CHOICES = [
    {"value": "CAR", "label": "Driving"},
    {"value": "WALK", "label": "Walking"},
    {"value": "BIKE", "label": "Cycling"},
]
APPLE_MAPS_TRANSPORT_ACTIONS = {"get_directions", "start_navigation"}
APPLE_MAPS_ROUTE_TRANSPORT_ACTIONS = {"start_route"}
MESSAGES_REACTION_CHOICES = [
    {"value": "HEART", "label": "Heart"},
    {"value": "THUMBS_UP", "label": "Thumbs up"},
    {"value": "THUMBS_DOWN", "label": "Thumbs down"},
    {"value": "HAHA", "label": "Haha"},
    {"value": "EMPHASIZE", "label": "Emphasize"},
    {"value": "QUESTION", "label": "Question"},
]
WHATSAPP_ABOUT_DURATION_CHOICES = [
    {"value": "1 hour", "label": "1 hour"},
    {"value": "8 hours", "label": "8 hours"},
    {"value": "1 day", "label": "1 day"},
    {"value": "2 days", "label": "2 days"},
    {"value": "1 week", "label": "1 week"},
]


def _parse_iso_datetime(raw: str) -> datetime:
    text = str(raw).strip()
    if not text:
        raise ValueError("Enter an ISO-8601 date or date/time (e.g. 2026-12-31T10:00:00).")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text = f"{text}T00:00:00"
    elif text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            "Enter a valid ISO-8601 date or date/time (e.g. 2026-12-31T10:00:00, 2026-12-31T10:00:00Z, or 2026-12-31)."
        ) from None


def _apply_parameter_contract(app_id: str, action: str, fields: list[dict]) -> list[dict]:
    """Apply the bounded parameter contract for native actions on top of the AST defaults."""
    if not fields:
        return fields
    by_name = {field["name"]: field for field in fields}
    if app_id == "google_maps" and action in GOOGLE_MAPS_TRANSPORT_ACTIONS:
        transport = by_name.get("transport_type")
        if transport is not None:
            transport.update(
                kind="choice",
                choices=[dict(choice) for choice in TRANSPORT_TYPE_CHOICES],
                default="CAR",
                enum_class="TransportType",
            )
    if app_id == "ios_apple_maps" and action in APPLE_MAPS_TRANSPORT_ACTIONS:
        transport = by_name.get("transport_type")
        if transport is not None:
            transport.update(
                kind="choice",
                choices=[dict(choice) for choice in APPLE_MAPS_TRANSPORT_CHOICES],
                default="CAR",
                enum_class="TransportType",
            )
    if app_id == "ios_apple_maps" and action in APPLE_MAPS_ROUTE_TRANSPORT_ACTIONS:
        transport = by_name.get("transport_type")
        if transport is not None:
            transport.update(
                kind="choice",
                choices=[dict(choice) for choice in APPLE_MAPS_ROUTE_TRANSPORT_CHOICES],
                default="CAR",
                enum_class="TransportType",
                provider_constraint="AppleMaps.ROUTE_TRANSPORT_MODES (apple_maps.py:185; TRANSIT cannot be simulated) · NFI PUMA 7.1.0",
            )
        if "speed" in by_name:
            by_name["speed"].update(kind="integer", minimum=0)
    if app_id == "google_maps" and action == "start_route" and "speed" in by_name:
        by_name["speed"]["minimum"] = 0.0
    if app_id == "google_maps" and action == "start_navigation" and "time_to_wait" in by_name:
        by_name["time_to_wait"]["minimum"] = 1
    if app_id == "google_camera" and action in {"take_picture", "record_video"} and "front_camera" in by_name:
        by_name["front_camera"].update(nullable=True, default="None")
    if app_id == "google_camera" and action == "record_video" and "duration" in by_name:
        by_name["duration"].update(kind="integer", minimum=1, required=True)
    if app_id in {"telegram", "telegram_web"}:
        if action == "create_group" and "auto_delete" in by_name:
            by_name["auto_delete"].update(
                kind="integer",
                choices=[
                    {"value": "1", "label": "Option 1 (24 hours)"},
                    {"value": "2", "label": "Option 2 (1 week)"},
                    {"value": "3", "label": "Option 3 (1 month)"},
                ],
                minimum=1,
                maximum=3,
                provider_constraint="Telegram.create_group auto_delete in {1, 2, 3} · NFI PUMA 7.1.0",
            )
        if action == "send_live_location" and "duration_option" in by_name:
            by_name["duration_option"].update(union_accepts="pos_int_or_str", minimum=1)
        if action == "send_media_from_gallery":
            if "media_index" in by_name:
                by_name["media_index"].update(union_accepts="pos_int_or_pos_int_list", minimum=1)
            if "folder" in by_name:
                by_name["folder"].update(union_accepts="str_or_pos_int", minimum=1)
        if action in {"send_voice_message", "send_video_message"} and "duration" in by_name:
            by_name["duration"]["minimum"] = 1
        if action == "add_members" and "new_members" in by_name:
            by_name["new_members"]["min_items"] = 1
    if app_id == "whatsapp":
        if action in {"create_group", "group_exists"} and "members" in by_name:
            by_name["members"]["union_accepts"] = "str_or_str_list"
        if action == "send_voice_message" and "duration" in by_name:
            by_name["duration"]["minimum"] = 1
        if action in {"send_media", "change_profile_picture"} and "index" in by_name:
            by_name["index"]["minimum"] = 1
        if action == "send_broadcast" and "receivers" in by_name:
            by_name["receivers"]["min_items"] = 2
        if action in {"is_message_marked_sent", "is_message_marked_delivered", "is_message_marked_read", "in_connected_call"} and "implicit_wait" in by_name:
            by_name["implicit_wait"]["minimum"] = 0
    if app_id == "teleguard":
        if action == "send_picture" and "picture_id" in by_name:
            by_name["picture_id"]["minimum"] = 1
        if action == "invite_received" and "max_swipes" in by_name:
            by_name["max_swipes"]["minimum"] = 1
    if app_id == "google_play_store" and action in {"install_app", "update_app"} and "timeout" in by_name:
        by_name["timeout"]["minimum"] = 1
    if app_id == "ios_app_store" and action in {"install_app", "update_app"}:
        timeout = by_name.get("timeout")
        if timeout is not None:
            timeout.update(kind="integer", default="120", minimum=1)
    if app_id == "ios_messages" and action == "send_live_location":
        duration = by_name.get("duration")
        if duration is not None:
            duration.update(
                kind="choice",
                enum_class="LiveLocationDuration",
                choices=[
                    {"value": "ONE_HOUR", "label": "1 hour"},
                    {"value": "END_OF_DAY", "label": "Until end of day"},
                    {"value": "INDEFINITELY", "label": "Indefinitely"},
                ],
                default="ONE_HOUR",
            )
    if app_id == "ios_messages" and action == "react_to_message" and "reaction" in by_name:
        by_name["reaction"].update(
            kind="choice",
            enum_class="Reaction",
            choices=[dict(choice) for choice in MESSAGES_REACTION_CHOICES],
        )
    if app_id == "ios_messages" and action == "send_media" and "index" in by_name:
        by_name["index"]["minimum"] = 1
    if app_id == "ios_messages" and action == "send_voice_message" and "duration" in by_name:
        by_name["duration"]["minimum"] = 1
    if app_id == "ios_messages" and action == "create_group" and "members" in by_name:
        by_name["members"]["min_items"] = 2
    if app_id == "ios_messages" and action == "add_members" and "new_members" in by_name:
        by_name["new_members"]["min_items"] = 1
    if app_id == "ios_messages" and action in {"is_message_marked_delivered", "is_message_marked_read"} and "implicit_wait" in by_name:
        by_name["implicit_wait"]["minimum"] = 0
    if app_id == "ios_reminders" and "list_name" in by_name and by_name["list_name"].get("default") == "DEFAULT_LIST":
        by_name["list_name"]["default"] = "'Reminders'"
    if app_id == "ios_safari" and action in {"visit_url", "bookmark_page", "load_bookmark", "delete_bookmark"} and "tab_index" in by_name:
        by_name["tab_index"]["minimum"] = 1
    if app_id == "ios_telegram" and action == "send_media_from_gallery" and "media_index" in by_name:
        by_name["media_index"].update(minimum=1, union_accepts="pos_int_or_pos_int_list")
    if app_id == "ios_whatsapp" and action == "add_status" and "caption" in by_name:
        by_name["caption"]["required"] = True
        by_name["caption"].pop("default", None)
    if app_id == "ios_whatsapp" and action == "set_about" and "duration" in by_name:
        by_name["duration"].update(
            kind="choice",
            choices=[dict(choice) for choice in WHATSAPP_ABOUT_DURATION_CHOICES],
        )
    if app_id == "ios_whatsapp" and action in {"send_media", "change_profile_picture"} and "index" in by_name:
        by_name["index"]["minimum"] = 1
    if app_id == "ios_whatsapp" and action == "send_voice_message" and "duration" in by_name:
        by_name["duration"]["minimum"] = 1
    if app_id == "ios_whatsapp" and action == "send_broadcast" and "receivers" in by_name:
        by_name["receivers"]["min_items"] = 2
    if app_id == "ios_whatsapp" and action in {"create_group", "group_exists"} and "members" in by_name:
        by_name["members"]["union_accepts"] = "str_or_str_list"
    if app_id == "ios_whatsapp" and action in {"is_message_marked_sent", "is_message_marked_delivered", "is_message_marked_read", "in_connected_call"} and "implicit_wait" in by_name:
        by_name["implicit_wait"]["minimum"] = 0
    if app_id == "ios_whatsapp" and action in {"answer_call", "decline_call"} and "timeout" in by_name:
        by_name["timeout"]["minimum"] = 0
    # NFI PUMA 7.1.0 puma/apps/android/settings/settings.py:set_brightness
    # rejects percentage outside this closed interval before doing any work.
    if app_id == "settings" and action == "set_brightness" and "percentage" in by_name:
        by_name["percentage"].update(kind="integer", minimum=0, maximum=100)
    if app_id == "settings" and action == "set_screen_timeout" and "seconds" in by_name:
        by_name["seconds"]["choices"] = [{"value":str(value), "label":label} for value,label in (
            (15,"15 seconds"),(30,"30 seconds"),(60,"1 minute"),(120,"2 minutes"),(300,"5 minutes"),
            (600,"10 minutes"),(1800,"30 minutes"))]
        by_name["seconds"]["provider_constraint"] = "AndroidSettings.SCREEN_TIMEOUT_OPTIONS · NFI PUMA 7.1.0"
    if app_id == "ios_settings" and action == "set_auto_lock" and "seconds" in by_name:
        by_name["seconds"].update(kind="integer", choices=[
            {"value":str(value), "label":label} for value,label in (
                (30,"30 seconds"),(60,"1 minute"),(120,"2 minutes"),(180,"3 minutes"),
                (240,"4 minutes"),(300,"5 minutes"),("null","Never"))])
        by_name["seconds"]["provider_constraint"] = "IOSSettings.AUTO_LOCK_OPTIONS · NFI PUMA 7.1.0"
    if app_id == "slack" and action == "send_picture" and "picture_id" in by_name:
        by_name["picture_id"]["minimum"] = 1
    if app_id == "slack" and action in {"get_messages","export_messages"} and "message_count" in by_name:
        by_name["message_count"]["minimum"] = 1
    if app_id == "open_camera" and action in {"take_picture", "take_video"}:
        zoom = by_name.get("zoom_amount")
        if zoom is not None:
            zoom.update(
                label="Zoom",
                minimum=0.0,
                maximum=1.0,
                widget="range_slider",
                step=0.05,
                range_labels={
                    "min": "0.0 (Min)",
                    "mid": "0.5 (Mid-range)",
                    "max": "1.0 (Max)",
                },
            )
    if app_id == "open_camera" and action == "take_video" and "duration" in by_name:
        by_name["duration"]["minimum"] = 1
    if app_id in {"device_location", "ios_device_location"}:
        if action == "set_location":
            if "latitude" in by_name:
                by_name["latitude"].update(kind="number", minimum=-90.0, maximum=90.0)
            if "longitude" in by_name:
                by_name["longitude"].update(kind="number", minimum=-180.0, maximum=180.0)
            if "altitude" in by_name:
                by_name["altitude"].update(kind="number", nullable=True, default="None")
            if "speed" in by_name:
                by_name["speed"].update(kind="number", nullable=True, default="None", minimum=0.0)
        if action in {"start_route_with_points", "start_route_with_gpx", "start_route_with_queries", "update_route_speed"}:
            if "speed" in by_name:
                by_name["speed"].update(kind="number", minimum=0.0)
            if "variance_absolute" in by_name:
                by_name["variance_absolute"].update(kind="number", default="0", minimum=0.0)
            if "variance_relative" in by_name:
                by_name["variance_relative"].update(kind="number", default="0.0", minimum=0.0, maximum=1.0)
        if action == "start_route_with_points" and "points" in by_name:
            by_name["points"].update(kind="json", json_schema_kind="waypoints")
        if action == "start_route_with_gpx" and "gpx_file" in by_name:
            by_name["gpx_file"].update(kind="text", format="gpx_file")
        if action == "start_route_with_queries" and "transport_mode" in by_name:
            by_name["transport_mode"].update(
                kind="choice",
                choices=[dict(choice) for choice in DRIVER_TRANSPORT_MODE_CHOICES],
                provider_constraint="route_simulator.TRANSPORT_MODES ('car', 'bike', 'foot') · NFI PUMA 7.1.0",
            )
        if action == "wait_until_route_finished" and "timeout" in by_name:
            by_name["timeout"].update(kind="number", nullable=True, default="None", exclusive_minimum=0.0)
        if action == "stop_route" and "reset_location" in by_name:
            by_name["reset_location"].update(kind="boolean", default="True")
    return fields


def _has_verify_param(method: ast.FunctionDef) -> bool:
    return any(a.arg == "verify_with" for a in [*method.args.args, *method.args.kwonlyargs])


def _extract_class_actions(repo: Path, commit: str, path: str, class_name: str,
                           actions_meta: list[dict], files_cache: dict, *, app_id: str = "",
                           native_chrome: bool = False) -> tuple[str, list[dict], list[dict], bool]:
    """Inspect AST for an entrypoint's methods, excluding internal helpers."""
    actions: dict[str, dict] = {}
    module = ""
    session_fields: list[dict] = []
    needs_journal = False
    for item in actions_meta:
        name = item["name"]
        item_path = item["file"]
        if name.startswith("_") or name in INTERNAL_HELPERS or not item_path.endswith(".py"):
            continue
        key = (commit, item_path)
        if key not in files_cache:
            try:
                files_cache[key] = ast.parse(_git(repo, "show", f"{commit}:{item_path}"))
            except (OSError, subprocess.SubprocessError, SyntaxError):
                files_cache[key] = ast.Module(body=[], type_ignores=[])
        owner = next((cls for cls in files_cache[key].body if isinstance(cls, ast.ClassDef)
                      and cls.name == item["owner"]), None)
        if not owner:
            continue
        if owner.name == class_name:
            module = item_path[:-3].replace("/", ".")
            session_fields, needs_journal = _session_fields(owner)
        function = find_method(owner, name)
        fields = _fields(function, name, class_name=class_name, app_id=app_id) if function else None
        if fields is not None:
            if native_chrome:
                for field in fields:
                    if field["name"] == "tab_index" and field["kind"] == "integer":
                        field.update(required=True, minimum=1, label="Existing tab index")
                        if field.get("default") == "None":
                            field.pop("default")
            fields = _apply_parameter_contract(app_id, name, fields)
            label = name.replace("_", " ").capitalize().replace(" url", " URL")
            source = describe_method(function)
            ret = source["return_type"]
            doc_meta = presentation_catalog.parse_python_docstring(source["docstring"])
            desc_text = str(item.get("description") or doc_meta["summary"] or "")[:300]
            action_kind = "verification_predicate" if name in VERIFICATION_PREDICATES else "action"
            declaration = str(item.get("declaration") or ("state_graph_action" if source["stategraph_action"] else "public_method"))
            act_entry = {
                "id": name,
                "label": label,
                "kind": action_kind,
                "declaration": declaration,
                "description": desc_text,
                "fields": fields,
                "return_type": ret,
                "verification_capable": action_kind == "verification_predicate" or (bool(function) and _has_verify_param(function)) or ret not in {"None", "unknown"},
                "requires_recipient": any(f["name"] in TARGETS and f["required"] for f in fields),
                "requires_fixture": any(f["name"] in FIXTURE_PARAMS for f in fields),
            }
            if app_id in {"google_maps", "ios_apple_maps"}:
                if name in _MAPS_SESSION_STATEFUL_ACTIONS:
                    act_entry["session_stateful"] = True
                if name in _MAPS_SIMULATED_LOCATION_ACTIONS:
                    act_entry["simulated_location"] = True
            act_entry["output"] = action_output_spec(act_entry)
            presentation_catalog.enrich_action_presentation(
                app_id,
                act_entry,
                param_docs=doc_meta["params"],
                return_doc=doc_meta["return_doc"],
            )
            actions[name] = act_entry
    return module, list(actions.values()), session_fields, needs_journal


def definitions(research: Path) -> dict[str, dict]:
    """Return resolved Android and local iOS action definitions keyed by app ID."""
    register = resolve_capability_register(research)
    if not register.is_file():
        return {}
    cache_key = catalog_cache_key(research)
    with _CACHE_LOCK:
        if cache_key in _DEF_CACHE:
            return copy.deepcopy(_DEF_CACHE[cache_key])

    repo = Path(research) / "puma"
    explicit_register = (Path(research) / _REGISTER_REL).is_file()
    refs, files, apps = {}, {}, {}
    raw = json.loads(register.read_text(encoding="utf-8-sig"))
    native = raw.get("native_distribution") or {}
    if native and not (repo / ".git").exists() and (
        not explicit_register or Path(research).resolve() == _PROJECT_ROOT.resolve()
    ):
        with _CACHE_LOCK:
            _cache_put(_DEF_CACHE, cache_key, {})
        return {}
    for row in raw["applications"]:
        if native and not row.get("native_capability", {}).get("executable_on_host"):
            continue
        implementation = row.get("upstream_support") if native else row.get("local_implementation") or row.get("upstream_support")
        if not implementation or not row.get("android_package"):
            continue
        ref = implementation["ref"]
        if native and ref != native["revision"]:
            raise ValueError("Native catalogue contains an implementation outside the approved PUMA pin.")
        if ref not in refs:
            try:
                refs[ref] = _git(repo, "rev-parse", "--verify", ref + "^{commit}")
            except (OSError, subprocess.SubprocessError):
                refs[ref] = None
        commit = refs[ref]
        if not commit:
            continue
        tested = (row.get("historical_physical_verification") or {}).get("tested_app_version")
        entries = sorted(implementation["entrypoints"].items(), key=lambda item: (
            item[1].get("supported_version") == tested, "StateGraph" in item[1].get("bases", [])), reverse=True)
        for class_name, entry in entries:
            if not entry.get("actions"):
                continue
            android_actions = [a for a in entry["actions"] if a["file"].startswith("puma/apps/android/")]
            module, actions, session_fields, needs_journal = _extract_class_actions(
                repo, commit, android_actions[0]["file"] if android_actions else "", class_name, android_actions, files,
                app_id="telegram" if native and row["id"] == "telegram_web" else row["id"],
                native_chrome=bool(native and row["id"] == "google_chrome"
                                   and row["android_package"] == "com.android.chrome"),
            )
            if module and actions and entry.get("supported_version"):
                fixed_session = row.get("native_session_defaults", {}) if native else {}
                has_upstream = bool(row.get("upstream_support"))
                upstream_action_names = {
                    str(a.get("name"))
                    for ue in ((row.get("upstream_support") or {}).get("entrypoints") or {}).values()
                    for a in (ue.get("actions") or [])
                    if isinstance(a, dict) and a.get("name")
                } if has_upstream else set()
                if not native and row.get("local_implementation") and upstream_action_names:
                    app_origin = "Native"
                    for act in actions:
                        act["integration_class"] = "Native" if str(act.get("id") or "") in upstream_action_names else "Custom"
                elif not native and row.get("local_implementation"):
                    app_origin = "Custom"
                    for act in actions:
                        act["integration_class"] = "Custom"
                else:
                    app_origin = "Native"
                apps[row["id"]] = {
                    "id": row["id"], "name": row["name"], "package": row["android_package"],
                    "platform": "android", "version": entry["supported_version"], "module": module, "class_name": class_name,
                    "ref": ref, "commit": commit, "actions": actions,
                    "integration_class": app_origin,
                    "session_fields": [field for field in session_fields if field["name"] not in fixed_session], "needs_journal": needs_journal,
                    "requires_account": bool(session_fields) or row["id"] in {
                        "discord", "instagram", "facebook", "messenger", "gmail", "whatsapp",
                        "whatsapp_business", "telegram", "telegram_web", "teleguard", "slack", "snapchat", "tiktok", "google_play_store",
                    },
                }
                if fixed_session:
                    apps[row["id"]]["native_session_defaults"] = fixed_session
                break
    if native and _repo_head(repo) != native["revision"]:
        raise ValueError("The native PUMA checkout is not at the approved pin.")
    ios_apps, _ios_gaps = _local_ios_definitions(repo, files)
    taken_names = {row["name"] for row in apps.values()}
    for app_id, idef in ios_apps.items():
        if idef["name"] in taken_names:
            idef["name"] = f"{idef['name']} (iOS)"
        if native:
            idef.update(ref=native["revision"], integration_class="Native")
        apps[app_id] = idef
    if (repo / ".git").exists():
        driver_defs = _shared_driver_location_definitions(
            repo,
            files,
            ref=native["revision"] if native else "HEAD",
            version=str(native.get("version") or "7.1.0") if native else "7.1.0",
        )
        apps.update(driver_defs)
    if native:
        with _CACHE_LOCK:
            _cache_put(_DEF_CACHE, cache_key, copy.deepcopy(apps))
        return apps
    defs = {k: v for k, v in apps.items() if k not in _disabled_apps()}
    import integration_hub
    for app_id, brec in integration_hub.load_bundle_records().items():
        if brec["definition"].get("platform") == "android":
            defs[app_id] = brec["definition"]
    with _CACHE_LOCK:
        _cache_put(_DEF_CACHE, cache_key, copy.deepcopy(defs))
    return defs


def _bundles_root_str() -> str:
    try:
        import integration_hub
        return str(integration_hub.integrations_root().resolve())
    except Exception:
        return ""


def _disabled_apps() -> set[str]:
    try:
        import integration_hub
        return integration_hub.disabled_builtins()
    except Exception:
        return set()


from puma_canvas.ios_readiness import IOS_HOST_MESSAGE, IOS_MACOS_NOTE

_IOS_TITLES = {"AppleMaps": "Apple Maps", "AppStore": "App Store"}
_IOS_REQUIRES_ACCOUNT = {"app_store", "messages", "telegram", "whatsapp"}
_IOS_DEVICE_NOTES = {
    "app_store": "Simulators have no App Store. Requires an Apple Account (passwordless free downloads configured), a 2-letter storefront country code, and internet access to itunes.apple.com/lookup.",
    "apple_maps": "Turn-by-turn navigation (start_navigation) is only available on real devices, not the iOS simulator. Requires English device language.",
    "calendar": "Requires English device language.",
    "contacts": "Requires English device language.",
    "messages": "On a simulator, start_conversation works for pre-existing threads only; reply_to_message, edit_message, delete_message_for_everyone, send_voice_message, send_live_location, search_conversations, and group_exists require a real device. Real-device iMessage features require an iMessage account. Assumes English tapback verbs.",
    "reminders": "Requires English device language. Default list is 'Reminders'.",
    "safari": "On real devices, visit_url_private raises PrivateBrowsingLockedError when private browsing is locked with Face ID. Requires English device language.",
    "settings": "Simulators have no Display & Brightness or Auto-Lock; get_auto_lock and set_auto_lock only work on real devices.",
    "telegram": "Telegram cannot be installed on a simulator; requires a physical iPhone with a signed-in Telegram account. Assumes English month names for message timestamps.",
    "whatsapp": "WhatsApp cannot be installed on a simulator; requires a physical iPhone with a signed-in WhatsApp account. Requires English device language.",
}


def _is_action_decorator(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Name):
        return target.id == "action"
    return isinstance(target, ast.Attribute) and target.attr == "action"


def _supported_version(node: ast.ClassDef) -> str:
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and getattr(dec.func, "id", "") == "supported_version" and dec.args:
            try:
                return str(ast.literal_eval(dec.args[0]))
            except (ValueError, SyntaxError):
                return ""
    return ""


def _module_bundle_id(tree: ast.AST) -> str:
    for stmt in getattr(tree, "body", []):
        targets: list[ast.expr] = []
        value = None
        if isinstance(stmt, ast.Assign):
            targets = list(stmt.targets)
            value = stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            targets = [stmt.target]
            value = stmt.value
        if value is None:
            continue
        for tgt in targets:
            if isinstance(tgt, ast.Name) and tgt.id.endswith("BUNDLE_ID"):
                try:
                    return str(ast.literal_eval(value))
                except (ValueError, SyntaxError):
                    continue
    return ""


def _class_title(name: str) -> str:
    return _IOS_TITLES.get(name, name)


def _is_property_decorator(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Name):
        return target.id == "property"
    return isinstance(target, ast.Attribute) and target.attr == "property"


def _local_ios_definitions(repo: Path, files_cache: dict) -> tuple[dict[str, dict], list[str]]:
    """Read @action and undecorated public methods from the local puma checkout's iOS StateGraph apps."""
    gaps: list[str] = []
    try:
        commit = _git(repo, "rev-parse", "HEAD")
        paths = [p for p in _git(repo, "ls-tree", "-r", "--name-only", commit, "puma/apps/ios").splitlines() if p.endswith(".py")]
    except (OSError, subprocess.SubprocessError):
        return {}, ["puma/apps/ios is not readable from the local puma HEAD commit."]
    apps: dict[str, dict] = {}
    for path in sorted(paths):
        stem = Path(path).stem
        if stem == "__init__" or stem == "date_picker" or any(tok in stem for tok in ("xpath", "locator", "popup")):
            continue
        try:
            tree = ast.parse(_git(repo, "show", f"{commit}:{path}"))
        except (OSError, subprocess.SubprocessError, SyntaxError) as exc:
            gaps.append(f"{path}: {type(exc).__name__}")
            continue
        owner = next((
            node for node in tree.body
            if isinstance(node, ast.ClassDef)
            and any("StateGraph" in ast.unparse(base) for base in node.bases)
            and _supported_version(node)
        ), None)
        if owner is None:
            continue
        version = _supported_version(owner)
        meta = []
        action_names = []
        for fn in owner.body:
            if not isinstance(fn, ast.FunctionDef) or fn.name.startswith("_") or fn.name in INTERNAL_HELPERS:
                continue
            if any(_is_property_decorator(dec) for dec in fn.decorator_list):
                continue
            is_act = any(_is_action_decorator(dec) for dec in fn.decorator_list)
            action_names.append(fn.name)
            meta.append({
                "name": fn.name,
                "file": path,
                "owner": owner.name,
                "declaration": "state_graph_action" if is_act else "public_method",
            })
        app_id = "ios_" + stem
        module, actions, session_fields, needs_journal = _extract_class_actions(
            repo, commit, path, owner.name, meta, files_cache, app_id=app_id,
        )
        found = {act["id"] for act in actions}
        missing = [name for name in action_names if name not in found]
        if missing:
            gaps.append(f"{app_id}: unresolved methods {', '.join(missing)}")
        if not module or not version or not actions:
            gaps.append(f"{app_id}: no public methods with a resolvable contract")
            continue
        is_macos = sys.platform == "darwin"
        apps[app_id] = {
            "id": app_id,
            "name": _class_title(owner.name),
            "package": _module_bundle_id(tree),
            "platform": "ios",
            "version": version,
            "module": module,
            "class_name": owner.name,
            "ref": "HEAD",
            "commit": commit,
            "actions": actions,
            "session_fields": session_fields,
            "needs_journal": needs_journal,
            "requires_account": stem in _IOS_REQUIRES_ACCOUNT,
            "executable_on_host": is_macos,
            "execution_note": IOS_MACOS_NOTE if is_macos else IOS_HOST_MESSAGE,
            "device_note": _IOS_DEVICE_NOTES.get(stem, ""),
            "unresolved_actions": missing,
        }
    return apps, gaps


def _shared_driver_location_definitions(
    repo: Path,
    files_cache: dict,
    *,
    ref: str,
    version: str,
) -> dict[str, dict]:
    """Read shared PumaDriver location and route simulation methods for Android and iOS."""
    try:
        commit = _git(repo, "rev-parse", "HEAD")
    except (OSError, subprocess.SubprocessError):
        return {}
    driver_path = "puma/state_graph/puma_driver.py"
    key = (commit, driver_path)
    if key not in files_cache:
        try:
            files_cache[key] = ast.parse(_git(repo, "show", f"{commit}:{driver_path}"))
        except (OSError, subprocess.SubprocessError, SyntaxError):
            return {}
    owner = next(
        (cls for cls in files_cache[key].body if isinstance(cls, ast.ClassDef) and cls.name == "PumaDriver"),
        None,
    )
    if owner is None:
        return {}
    is_macos = sys.platform == "darwin"
    specs = (
        (
            "device_location",
            "Location & Route (Android)",
            "android",
            "puma.state_graph.android_driver",
            "AndroidPumaDriver",
            True,
            "Requires Appium Settings (io.appium.settings) configured as the mock location app. Emulators retain the last spoofed coordinates after reset_location().",
            "Simulated location is not physical travel.",
        ),
        (
            "ios_device_location",
            "Location & Route (iOS)",
            "ios",
            "puma.state_graph.ios_driver",
            "IOSPumaDriver",
            is_macos,
            "iOS physical vs simulator location spoofing is unverified on Windows; confirm on macOS/Xcode before relying on device behaviour.",
            IOS_MACOS_NOTE if is_macos else IOS_HOST_MESSAGE,
        ),
    )
    out: dict[str, dict] = {}
    for app_id, name, platform, module, class_name, exec_on_host, dev_note, exec_note in specs:
        actions: list[dict] = []
        for method_name in DRIVER_LOCATION_ROUTE_METHODS:
            function = find_method(owner, method_name)
            if function is None:
                continue
            fields = _fields(function, method_name, class_name=class_name, app_id=app_id)
            if fields is None:
                continue
            fields = _apply_parameter_contract(app_id, method_name, fields)
            source = describe_method(function)
            ret = source["return_type"]
            doc_meta = presentation_catalog.parse_python_docstring(source["docstring"])
            desc_text = str(doc_meta["summary"] or "")[:300]
            action_kind = "verification_predicate" if method_name in VERIFICATION_PREDICATES else "action"
            act_entry = {
                "id": method_name,
                "label": method_name.replace("_", " ").capitalize(),
                "kind": action_kind,
                "declaration": "driver_method",
                "integration_class": "Native",
                "session_stateful": True,
                "simulated_location": True,
                "description": desc_text,
                "fields": fields,
                "return_type": ret,
                "verification_capable": action_kind == "verification_predicate" or ret not in {"None", "unknown"},
                "requires_recipient": False,
                "requires_fixture": any(f["name"] in FIXTURE_PARAMS for f in fields),
            }
            act_entry["output"] = action_output_spec(act_entry)
            presentation_catalog.enrich_action_presentation(
                app_id,
                act_entry,
                param_docs=doc_meta["params"],
                return_doc=doc_meta["return_doc"],
            )
            actions.append(act_entry)
        if not actions:
            continue
        out[app_id] = {
            "id": app_id,
            "name": name,
            "platform": platform,
            "driver_capability": True,
            "package": "",
            "version": version,
            "module": module,
            "class_name": class_name,
            "ref": ref,
            "commit": commit,
            "integration_class": "Native",
            "executable_on_host": exec_on_host,
            "session_fields": [],
            "needs_journal": True,
            "requires_account": False,
            "execution_note": exec_note,
            "device_note": dev_note,
            "actions": actions,
        }
    return out


def _driver_registry_rows(driver_defs) -> list[dict]:
    """Registry rows for shared PumaDriver location & route simulation capabilities."""
    rows: list[dict] = []
    for d in driver_defs:
        exec_here = bool(d.get("executable_on_host"))
        is_ios = d.get("platform") == "ios"
        limits = [
            "Simulated location is never physical travel.",
            "start_route_with_queries depends on online OpenStreetMap Nominatim and FOSSGIS OSRM.",
        ]
        if d.get("device_note"):
            limits.append(d["device_note"])
        if is_ios and not exec_here:
            limits.insert(0, IOS_HOST_MESSAGE)
        callable_ids = [a["id"] for a in (d.get("actions") or [])] if exec_here else []
        rows.append({
            "id": d["id"],
            "name": d["name"],
            "platform": d["platform"],
            "driver_capability": True,
            "package": "",
            "branch": d.get("ref") or "",
            "source_kind": "upstream",
            "availability": "implemented" if exec_here else "upstream_ios_requires_macos",
            "executable_on_host": exec_here,
            "status": ["UPSTREAM_SUPPORTED", "DRIVER_CAPABILITY"] + (["IOS_REQUIRES_MACOS"] if (is_ios and not exec_here) else []),
            "pins": [d["version"]] if d.get("version") else [],
            "builder_version": d.get("version") or "",
            "upstream_version": d.get("version") or "",
            "local_version": "",
            "audited_version": "",
            "tested_version": "",
            "tested_build": "",
            "scope": "Shared PumaDriver location and route simulation capability pinned to pumapy.",
            "limits": limits,
            "commit": d.get("commit", ""),
            "ref": d.get("ref", ""),
            "module": d.get("module", ""),
            "class_name": d.get("class_name", ""),
            "actions": d.get("actions") or [],
            "action_count": len(d.get("actions") or []),
            "session_fields": [],
            "needs_journal": True,
            "requires_account": False,
            "verification_category": "upstream_only",
            "native_capability": {
                "declared": True,
                "discoverable": True,
                "driver_capability": True,
                "executable_on_host": exec_here,
                "callable": exec_here,
                "physically_verified": False,
                "callable_actions": callable_ids,
            },
        })
    return rows


def _ios_registry_rows(ios_defs) -> list[dict]:
    """Registry rows for local iOS apps, using the same action contracts as definitions()."""
    is_macos = sys.platform == "darwin"
    rows = []
    for d in ios_defs:
        exec_here = bool(d.get("executable_on_host", is_macos))
        limits = (
            [IOS_MACOS_NOTE, "Target app version is verified when the iOS session opens."]
            if is_macos
            else [IOS_HOST_MESSAGE, "Not physically verified in this local Windows workspace."]
        )
        if d.get("device_note"):
            limits.append(d["device_note"])
        if d.get("unresolved_actions"):
            limits.append("Unresolved methods: " + ", ".join(d["unresolved_actions"]))
        rows.append({
            "id": d["id"],
            "name": d["name"],
            "platform": "ios",
            "package": d.get("package") or "",
            "branch": "HEAD",
            "source_kind": "local",
            "availability": "implemented" if is_macos else "upstream_ios_requires_macos",
            "executable_on_host": exec_here,
            "status": ["UPSTREAM_SUPPORTED", "IOS_LOCAL_MACOS"] if is_macos else ["UPSTREAM_SUPPORTED", "IOS_REQUIRES_MACOS"],
            "pins": [d["version"]] if d.get("version") else [],
            "builder_version": d.get("version") or "",
            "upstream_version": d.get("version") or "",
            "local_version": d.get("version") or "",
            "audited_version": "",
            "tested_version": "",
            "tested_build": "",
            "scope": "Local iOS integration. Includes @action and undecorated public methods in this puma checkout.",
            "limits": limits,
            "commit": d.get("commit", ""),
            "module": d.get("module", ""),
            "class_name": d.get("class_name", ""),
            "actions": d.get("actions") or [],
            "action_count": len(d.get("actions") or []),
            "session_fields": d.get("session_fields") or [],
            "requires_account": bool(d.get("requires_account", False)),
            "verification_category": "upstream_only",
        })
    return rows


def full_registry(research: Path) -> list[dict]:
    """Return the capability registry: implemented Android, unimplemented Android, and local iOS."""
    register = resolve_capability_register(research)
    if not register.is_file():
        return []
    cache_key = catalog_cache_key(research)
    with _CACHE_LOCK:
        if cache_key in _REG_CACHE:
            return copy.deepcopy(_REG_CACHE[cache_key])

    raw = json.loads(register.read_text(encoding="utf-8-sig"))
    defs = definitions(research)
    native = raw.get("native_distribution") or {}
    import integration_hub
    bundles = {} if native else integration_hub.load_bundle_records()
    disabled = set() if native else integration_hub.disabled_builtins()
    entries: list[dict] = []

    for row in raw.get("applications", []):
        app_id = row["id"]
        if app_id in disabled:
            continue
        d = defs.get(app_id)
        pins_map = row.get("version_comparison") or {}
        pins = list(dict.fromkeys(pin for sup in pins_map.values() for pin in sup.get("declared_pins", [])))
        verif = row.get("historical_physical_verification") or {}
        has_local = bool(row.get("local_implementation"))
        has_upstream = bool(row.get("upstream_support"))
        status_flags = list(row.get("support_status") or [])

        if d:
            source_kind = "local_extension" if (has_local and has_upstream) else ("local_only" if has_local else "upstream")
            if "PHYSICALLY_VERIFIED" in status_flags:
                vcat = "physically_verified_bounded"
            elif has_local or has_upstream:
                vcat = "offline_or_implemented"
            else:
                vcat = "unknown"
            up_pins = (pins_map.get("upstream") or {}).get("declared_pins", [])
            loc_pins = (pins_map.get("local") or {}).get("declared_pins", [])
            entries.append({
                "id": app_id,
                "name": row["name"],
                "platform": "android",
                "package": row.get("android_package") or "",
                "branch": row.get("local_branch") or (d["ref"] if has_upstream else ""),
                "source_kind": source_kind,
                "availability": "implemented",
                "executable_on_host": True,
                "status": status_flags,
                "pins": pins,
                "upstream_version": up_pins[0] if up_pins else "",
                "local_version": loc_pins[0] if loc_pins else "",
                "audited_version": (row.get("device_installation") or {}).get("version") or "",
                "tested_version": verif.get("tested_app_version") or "",
                "tested_build": verif.get("tested_build") or "",
                "scope": verif.get("scope") or "",
                "limits": list(row.get("known_prerequisites_or_blockers") or []),
                "builder_version": d["version"],
                "module": d["module"],
                "class_name": d["class_name"],
                "ref": d["ref"],
                "commit": d["commit"],
                "actions": d["actions"],
                "action_count": len(d["actions"]),
                "session_fields": d["session_fields"],
                "needs_journal": d["needs_journal"],
                "requires_account": d["requires_account"],
                "verification_category": vcat,
            })
        else:
            entries.append({
                "id": app_id,
                "name": row["name"],
                "platform": "android",
                "package": row.get("android_package") or "",
                "branch": "",
                "source_kind": "proposed",
                "availability": "not_implemented",
                "executable_on_host": False,
                "status": status_flags or ["NOT_IMPLEMENTED"],
                "pins": pins,
                "upstream_version": "",
                "local_version": "",
                "audited_version": (row.get("device_installation") or {}).get("version") or "",
                "tested_version": "",
                "tested_build": "",
                "scope": "Not yet implemented in PUMA. Manual activity recording supported for ground truth.",
                "limits": list(row.get("known_prerequisites_or_blockers") or ["No PUMA StateGraph implementation exists."]),
                "builder_version": "",
                "module": "",
                "class_name": "",
                "ref": "",
                "commit": "",
                "actions": [],
                "action_count": 0,
                "session_fields": [],
                "needs_journal": False,
                "requires_account": False,
                "verification_category": "not_implemented",
            })

    if native:
        declared = {row["id"]: row for row in raw["applications"]}
        for entry in entries:
            row = declared[entry["id"]]
            capability = row.get("native_capability", {})
            entry.update(native_capability={
                **capability,
                "declared": True,
                "discoverable": bool(entry["package"]),
                "callable": bool(entry["actions"]),
                "physically_verified": False,
                "callable_actions": [action["id"] for action in entry["actions"]],
            })
            if not entry["actions"]:
                entry.update(source_kind="upstream", availability="inventory_only",
                             verification_category="upstream_only", upstream_version=entry["pins"][0] if entry["pins"] else "",
                             scope="Declared by official PUMA. Windows Canvas does not expose this entrypoint for execution.")
        ios_rows = {row["id"]: row for row in raw.get("ios_applications", [])}
        for entry in _ios_registry_rows(
            definition for definition in defs.values()
            if definition.get("platform") == "ios" and not definition.get("driver_capability")
        ):
            row = ios_rows.get(entry["id"], {})
            entry.update(source_kind="upstream", branch=native["revision"], local_version="",
                         native_capability={**row.get("native_capability", {}), "declared": True,
                                            "discoverable": bool(entry["package"]), "callable": False,
                                            "physically_verified": False, "callable_actions": []})
            entries.append(entry)
        entries.extend(_driver_registry_rows(
            definition for definition in defs.values() if definition.get("driver_capability")
        ))
        with _CACHE_LOCK:
            _cache_put(_REG_CACHE, cache_key, copy.deepcopy(entries))
        return entries

    seen_reg = {e["id"] for e in entries}
    for app_id, brec in bundles.items():
        if app_id in seen_reg:
            continue
        d = brec["definition"]
        mf = brec["manifest"]
        hist = list(mf.get("verification_history") or [])
        latest_v = hist[-1] if hist else {}
        entries.append({
            "id": app_id,
            "name": d["name"],
            "platform": d.get("platform", "android"),
            "package": d["package"],
            "branch": d["ref"],
            "source_kind": "modular_bundle",
            "availability": "implemented",
            "executable_on_host": True,
            "status": ["MODULAR_BUNDLE"] + (["PHYSICALLY_VERIFIED"] if latest_v.get("status") == "verified" else []),
            "pins": [d["version"]],
            "upstream_version": "",
            "local_version": d["version"],
            "audited_version": "",
            "tested_version": latest_v.get("app_version", "") if latest_v.get("status") == "verified" else "",
            "tested_build": "",
            "scope": (mf.get("ground_truth") or {}).get("evidence_notes") or "Modular PUMA integration bundle.",
            "limits": list((mf.get("safety") or {}).get("blockers") or []),
            "builder_version": d["version"],
            "integration_version": mf.get("integration_version", "1.0.0"),
            "verification_history": hist,
            "module": d["module"],
            "class_name": d["class_name"],
            "ref": d["ref"],
            "commit": d["commit"],
            "actions": d["actions"],
            "action_count": len(d["actions"]),
            "session_fields": d["session_fields"],
            "needs_journal": d["needs_journal"],
            "requires_account": d["requires_account"],
            "verification_category": "physically_verified_bounded" if latest_v.get("status") == "verified" else "offline_or_implemented",
        })

    entries.extend(_ios_registry_rows(
        d for d in defs.values() if d.get("platform") == "ios" and not d.get("driver_capability")
    ))
    entries.extend(_driver_registry_rows(d for d in defs.values() if d.get("driver_capability")))
    entries.sort(key=lambda item: (item["platform"] != "android", item["availability"] == "not_implemented", item["name"].casefold()))
    with _CACHE_LOCK:
        _cache_put(_REG_CACHE, cache_key, copy.deepcopy(entries))
    return entries


def action_output_spec(act_def: dict) -> dict:
    """Describe the honest runtime output contract of an action from its real Python return annotation."""
    ret = str(act_def.get("return_type") or "unknown").strip()
    aid = str(act_def.get("id") or "")
    norm_ret = ret.replace("typing.", "").strip()
    nullable = False
    if norm_ret.startswith("Optional[") and norm_ret.endswith("]"):
        nullable = True
        norm_ret = norm_ret[9:-1].strip()
    if " | None" in norm_ret or "None | " in norm_ret:
        nullable = True
        norm_ret = norm_ret.replace(" | None", "").replace("None | ", "").strip()
    if not ret or ret in {"None", "unknown"} or norm_ret == "None":
        return {
            "has_output": False,
            "type": "none",
            "return_type": ret or "unknown",
            "nullable": False,
            "subfields_allowed": False,
            "device_local_file": False,
            "reason": "This action does not return a typed programmatic output.",
        }
    if norm_ret == "str":
        out_type = "url" if aid in URL_OUTPUT_ACTIONS else "string"
    elif norm_ret == "bool":
        out_type = "boolean"
    elif norm_ret == "int":
        out_type = "integer"
    elif norm_ret == "float":
        out_type = "number"
    elif norm_ret == "dict" or norm_ret.startswith("dict["):
        out_type = "json"
    elif norm_ret == "list" or norm_ret.startswith("list[") or norm_ret.startswith("tuple["):
        out_type = "list"
    else:
        out_type = "string"
    return {
        "has_output": True,
        "type": out_type,
        "return_type": ret,
        "nullable": nullable,
        "subfields_allowed": out_type == "json",
        "device_local_file": aid in DEVICE_LOCAL_FILE_OUTPUT_ACTIONS,
        "reason": "",
    }


def is_file_like_field(field_name: str, app_id: str = "") -> bool:
    if field_name == "destination" and app_id == "google_maps":
        return False
    if field_name == "directory_name" and app_id == "ios_whatsapp":
        return False
    return field_name in DEVICE_LOCAL_FILE_FIELDS


def build_node_instruction_summary(
    app_def: dict | None,
    act_def: dict | None,
    resolved_inputs: dict | None = None,
    session_inputs: dict | None = None,
    *,
    device_alias: str = "",
    persona_name: str = "",
    mask_secrets: bool = True,
    mode: str = "detailed",
    input_sources: dict | None = None,
) -> dict:
    """Build deterministic Apple Shortcuts natural-language node instruction summary."""
    return presentation_catalog.build_node_instruction_summary(
        app_def,
        act_def,
        resolved_inputs,
        session_inputs,
        device_alias=device_alias,
        persona_name=persona_name,
        mask_secrets=mask_secrets,
        mode=mode,
        input_sources=input_sources,
    )


def build_action_sentence_spec(act_def: dict) -> dict:
    """Synthesize a schema-verified Apple Shortcuts sentence spec for an action."""
    aid = str(act_def.get("id") or "")
    label = str(act_def.get("label") or aid.replace("_", " ").capitalize())
    fields = act_def.get("fields") or []
    fmap = {f["name"]: f for f in fields}
    req_names = [f["name"] for f in fields if f.get("required")]

    def _seg_text(t: str) -> dict:
        return {"kind": "text", "text": t}

    def _seg_phone() -> dict:
        return {"kind": "phone"}

    def _seg_field(fname: str) -> dict:
        return {"kind": "field", "name": fname}

    def _finish(segments: list[dict], mode: str = "sentence") -> dict:
        shown = {s["name"] for s in segments if s["kind"] == "field"}
        essential = [f["name"] for f in fields if f["name"] in shown or f.get("required")]
        secondary = [f["name"] for f in fields if f["name"] not in essential]
        return {
            "mode": mode,
            "segments": segments,
            "inline_fields": [s["name"] for s in segments if s["kind"] == "field"],
            "essential_fields": essential,
            "secondary_fields": secondary,
        }

    if not fields or not req_names:
        return _finish([_seg_text(label), _seg_text("on"), _seg_phone()], "sentence")

    target_name = next((n for n in ("peer_display", "conversation", "chat", "to_chat", "person", "recipient", "to", "recipients", "contact", "email") if n in fmap), "")
    msg_name = next((n for n in ("body", "message_text", "text", "reply_text", "first_message") if n in fmap), "")

    if aid in {"send_message", "send_embedded_message"} and msg_name and target_name:
        return _finish([_seg_text("Send"), _seg_field(msg_name), _seg_text("from"), _seg_phone(), _seg_text("to"), _seg_field(target_name)])
    if aid == "reply_to_message" and msg_name and target_name:
        reply_ref = next((n for n in ("target", "message_to_reply_to") if n in fmap), "")
        if reply_ref:
            return _finish([_seg_text("Reply"), _seg_field(msg_name), _seg_text("to"), _seg_field(reply_ref), _seg_text("from"), _seg_phone(), _seg_text("in"), _seg_field(target_name)])
        return _finish([_seg_text("Reply"), _seg_field(msg_name), _seg_text("from"), _seg_phone(), _seg_text("in"), _seg_field(target_name)])
    if aid == "create_new_chat" and msg_name and target_name:
        return _finish([_seg_text("Start chat with"), _seg_field(target_name), _seg_text("sending"), _seg_field(msg_name), _seg_text("from"), _seg_phone()])
    if aid in {"visit_url", "visit_url_private"} and "url" in fmap:
        verb = "Visit privately" if aid == "visit_url_private" else "Visit"
        return _finish([_seg_text(verb), _seg_field("url"), _seg_text("on"), _seg_phone()])
    if aid in {"download_pdf", "download_file"} and "url" in fmap:
        obj = "PDF from" if aid == "download_pdf" else "file from"
        return _finish([_seg_text(f"Download {obj}"), _seg_field("url"), _seg_text("on"), _seg_phone()])
    if aid in {"has_bookmark", "delete_bookmark"} and "url" in fmap:
        verb = "Check bookmark" if aid == "has_bookmark" else "Delete bookmark"
        return _finish([_seg_text(verb), _seg_field("url"), _seg_text("on"), _seg_phone()])
    if aid in {"search", "search_people", "search_videos", "search_users"} and "query" in fmap:
        verb = "Search" if aid == "search" else label
        return _finish([_seg_text(verb), _seg_field("query"), _seg_text("on"), _seg_phone()])
    if aid == "search_file" and "filename" in fmap:
        return _finish([_seg_text("Find file"), _seg_field("filename"), _seg_text("on"), _seg_phone()])
    if aid == "create_folder" and "name" in fmap and "folder_path" in fmap:
        return _finish([_seg_text("Create folder"), _seg_field("name"), _seg_text("in"), _seg_field("folder_path"), _seg_text("on"), _seg_phone()])
    if aid == "rename_file" and {"filename", "new_name", "folder_path"} <= set(fmap):
        return _finish([_seg_text("Rename"), _seg_field("filename"), _seg_text("to"), _seg_field("new_name"), _seg_text("in"), _seg_field("folder_path"), _seg_text("on"), _seg_phone()])
    if aid == "rename_folder" and {"name", "new_name", "folder_path"} <= set(fmap):
        return _finish([_seg_text("Rename folder"), _seg_field("name"), _seg_text("to"), _seg_field("new_name"), _seg_text("in"), _seg_field("folder_path"), _seg_text("on"), _seg_phone()])
    if aid in {"copy_file", "move_file"} and {"filename", "folder_path", "destination"} <= set(fmap):
        verb = "Copy" if aid == "copy_file" else "Move"
        return _finish([_seg_text(verb), _seg_field("filename"), _seg_text("from"), _seg_field("folder_path"), _seg_text("to"), _seg_field("destination"), _seg_text("on"), _seg_phone()])
    if aid == "compose_draft" and "subject" in fmap and "body" in fmap:
        return _finish([_seg_text("Compose draft"), _seg_field("subject"), _seg_text("with"), _seg_field("body"), _seg_text("on"), _seg_phone()])
    if aid == "open_draft" and "subject" in fmap:
        return _finish([_seg_text("Open draft"), _seg_field("subject"), _seg_text("on"), _seg_phone()])
    if aid == "attach_file" and "filename" in fmap and (target_name or "subject" in fmap):
        dest = target_name or "subject"
        return _finish([_seg_text("Attach"), _seg_field("filename"), _seg_text("to"), _seg_field(dest), _seg_text("on"), _seg_phone()])
    if aid == "forward_message" and "message_contains" in fmap and "to_chat" in fmap:
        src_c = next((n for n in ("conversation", "from_chat") if n in fmap), "")
        if src_c:
            return _finish([_seg_text("Forward"), _seg_field("message_contains"), _seg_text("from"), _seg_field(src_c), _seg_text("to"), _seg_field("to_chat"), _seg_text("on"), _seg_phone()])
    if aid in {"open_conversation", "reopen_conversation", "verify_contact", "get_messages"} and target_name:
        return _finish([_seg_text(label), _seg_text("for"), _seg_field(target_name), _seg_text("on"), _seg_phone()])
    if aid == "list_files" and "folder_path" in fmap:
        return _finish([_seg_text("List files in"), _seg_field("folder_path"), _seg_text("on"), _seg_phone()])
    if len(req_names) == 1:
        f0 = req_names[0]
        return _finish([_seg_text(label), _seg_field(f0), _seg_text("on"), _seg_phone()], "sentence")
    return _finish([_seg_text(label), _seg_text("on"), _seg_phone()], "tokens")


def extract_template_vars(raw: object) -> list[str]:
    if not isinstance(raw, str):
        return []
    return [m.group(1) for m in TEMPLATE_VAR_PATTERN.finditer(raw)]


def parse_node_output_var(token: str) -> dict | None:
    m = NODE_OUTPUT_VAR_PATTERN.match(str(token or "").strip())
    if not m:
        return None
    return {"source_node_id": m.group(1), "field": m.group(2) or ""}


def parse_peer_device_var(token: str) -> dict | None:
    """Parse a connected/registered peer device profile variable (`peer.<device_id>.<field>`)."""
    m = PEER_DEVICE_VAR_PATTERN.match(str(token or "").strip())
    if not m:
        return None
    return {"device_id": m.group(1), "field": m.group(2)}


def serialize_runtime_output(value: object) -> str:
    """Serialize a Python return value into a typed string representation without inventing data."""
    if value is None:
        raise ValueError("Action output is empty/None.")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        norm = list(value) if isinstance(value, tuple) else value
        return json.dumps(norm, ensure_ascii=False)
    return str(value)


def is_variable_type_compatible(source_type: str, target_kind: str, *, full_token_only: bool = True) -> tuple[bool, str]:
    """Check whether a variable of `source_type` can validly populate a field of `target_kind`."""
    if source_type == "none":
        return False, "Source action has no programmatic output."
    if not full_token_only:
        if target_kind in {"text", "multiline"}:
            return True, ""
        if target_kind == "url" and source_type in {"string", "url", "integer", "scalar_field"}:
            return True, ""
        return False, f"Cannot embed variable inside '{target_kind}' input."
    if target_kind in {"text", "multiline"}:
        return True, ""
    if target_kind == "url":
        if source_type in {"url", "string", "scalar_field"}:
            return True, ""
        return False, f"Output type '{source_type}' cannot be used where a URL is required."
    if target_kind == "integer":
        if source_type in {"integer", "scalar_field"}:
            return True, ""
        return False, f"Output type '{source_type}' cannot be used where an integer is required."
    if target_kind == "number":
        if source_type in {"integer", "number", "scalar_field"}:
            return True, ""
        return False, f"Output type '{source_type}' cannot be used where a number is required."
    if target_kind == "boolean":
        if source_type in {"boolean", "scalar_field"}:
            return True, ""
        return False, f"Output type '{source_type}' cannot be used where a boolean is required."
    if target_kind == "choice":
        if source_type in {"string", "scalar_field"}:
            return True, ""
        return False, f"Output type '{source_type}' cannot be used where a choice is required."
    if target_kind == "json":
        if source_type in {"json", "list", "string", "scalar_field"}:
            return True, ""
        return False, f"Output type '{source_type}' is incompatible with JSON input."
    return True, ""


def contains_template_var(raw: str) -> bool:
    return bool(TEMPLATE_VAR_PATTERN.search(raw))


def resolve_bindings(raw: str, bindings: dict[str, str]) -> str:
    """Resolve {{var}} placeholders strictly from supplied bindings without eval."""
    def _sub(match: re.Match) -> str:
        key = match.group(1)
        if key not in bindings or not str(bindings[key]).strip():
            raise ValueError(f"Unresolved template variable '{{{{{key}}}}}'.")
        return str(bindings[key])
    return TEMPLATE_VAR_PATTERN.sub(_sub, raw)


def blueprint_parameter_text(value: object) -> str:
    """Lossless authoring text for declared or portable JSON values."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def blueprint_parameter_literal(field: dict, raw: str) -> object:
    """Apply the same literal rules as action inputs without inventing defaults."""
    return _value(field, raw)


def _finite_json_float(raw):
    value = float(raw)
    if not math.isfinite(value):
        return _invalid_number()
    return value


def _validate_waypoints(value: object) -> list:
    if type(value) is not list or len(value) < 2:
        raise ValueError("Enter a JSON array of at least 2 waypoints.")
    for idx, pt in enumerate(value, 1):
        if type(pt) is dict:
            extra = set(pt) - {"latitude", "longitude", "altitude"}
            if extra or "latitude" not in pt or "longitude" not in pt:
                raise ValueError(
                    f"Waypoint {idx} must have 'latitude' and 'longitude' (and optional 'altitude')."
                )
            lat, lon = pt["latitude"], pt["longitude"]
            alt = pt.get("altitude")
            if alt is not None and (type(alt) not in (int, float) or not math.isfinite(alt)):
                raise ValueError(f"Waypoint {idx} altitude must be a finite number.")
        elif type(pt) is list and len(pt) in {2, 3}:
            lat, lon = pt[0], pt[1]
            if len(pt) == 3:
                alt = pt[2]
                if alt is not None and (type(alt) not in (int, float) or not math.isfinite(alt)):
                    raise ValueError(f"Waypoint {idx} altitude must be a finite number.")
        else:
            raise ValueError(
                f'Waypoint {idx} must be {{"latitude": lat, "longitude": lon}} or [lat, lon] / [lat, lon, alt].'
            )
        if type(lat) not in (int, float) or not math.isfinite(lat) or not (-90.0 <= lat <= 90.0):
            raise ValueError(f"Waypoint {idx} latitude must be a finite number between -90 and 90.")
        if type(lon) not in (int, float) or not math.isfinite(lon) or not (-180.0 <= lon <= 180.0):
            raise ValueError(f"Waypoint {idx} longitude must be a finite number between -180 and 180.")
    return value


def _value(field: dict, raw: str, *, allow_vars: bool = False) -> object:
    if allow_vars and contains_template_var(raw):
        return raw
    if field.get("nullable") and raw.strip().lower() in {"null", "none"}:
        return None
    kind = field["kind"]
    if field.get("format") == "datetime":
        text = raw.strip()
        _parse_iso_datetime(text)
        return text
    if field.get("format") == "gpx_file":
        text = raw.strip()
        parts = re.split(r"[\\/]+", text)
        if (
            "\x00" in raw
            or not text
            or not text.lower().endswith(".gpx")
            or len(text) <= 4
            or text.endswith(("/.gpx", "\\.gpx"))
            or ".." in parts
        ):
            raise ValueError("Enter a non-empty path ending in .gpx without NUL bytes or '..' traversal segments.")
        return text
    choices = field.get("choices") or []
    if kind == "choice" or choices:
        allowed = [
            str(choice["value"])
            for choice in choices
            if isinstance(choice, dict) and choice.get("value")
        ]
        if not allowed:
            allowed = [choice["value"] for choice in TRANSPORT_TYPE_CHOICES]
        text = raw.strip()
        if text not in allowed:
            raise ValueError(f"Choose one of: {', '.join(allowed)}.")
        if kind not in {"integer","number"}:
            return text
        if text == "null" and "null" in allowed:
            return None
    if kind == "url":
        normalized = raw.strip()
        if any(ch.isspace() for ch in normalized) or "[" in normalized or "]" in normalized or normalized.endswith((")", "]", ">", ",")):
            raise ValueError("Use an HTTP(S) URL without whitespace, brackets or trailing punctuation (e.g. https://example.com).")
        if "://" not in normalized and not re.match(r"^(javascript|data|file|ftp|mailto|tel|about|intent|content):", normalized, re.I):
            normalized = "https://" + normalized
        parts = urlsplit(normalized)
        host = parts.hostname or ""
        if parts.scheme not in {"http", "https"} or not host or any(ch.isspace() for ch in host) or ("." not in host and host != "localhost" and ":" not in host) or parts.username or parts.password:
            raise ValueError("Use an HTTP(S) URL without embedded credentials (e.g. https://example.com or www.example.com).")
        return normalized
    elif kind in {"boolean", "integer", "number", "json"}:
        numeric = raw.strip()
        if kind == "boolean":
            low = numeric.lower()
            if low in {"true", "false"}:
                value = low == "true"
            else:
                raise ValueError("Enter true or false.")
        elif kind == "number" and re.fullmatch(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", numeric):
            value = _finite_json_float(numeric)
            if re.fullmatch(r"-?[0-9]+", numeric):
                value = int(numeric)
        elif kind == "integer" and re.fullmatch(r"-?[0-9]+", numeric):
            value = int(numeric)
        elif kind == "json" and field.get("union_accepts") == "str_or_str_list":
            if not numeric:
                raise ValueError("Enter a contact name or a JSON list of contact names.")
            if numeric.startswith("["):
                try:
                    value = json.loads(raw, parse_float=_finite_json_float, parse_constant=lambda _: _invalid_number())
                except json.JSONDecodeError as exc:
                    raise ValueError('Enter a contact name or a JSON list of contact names (e.g. ["Alice", "Bob"]).') from exc
                if type(value) is not list or not value or any(not isinstance(item, str) or not item.strip() for item in value):
                    raise ValueError('Enter a contact name or a non-empty JSON list of non-empty contact names (e.g. ["Alice", "Bob"]).')
            else:
                try:
                    parsed = json.loads(numeric, parse_float=_finite_json_float, parse_constant=lambda _: _invalid_number())
                except json.JSONDecodeError:
                    if numeric.startswith("{"):
                        raise ValueError('Enter a contact name or a JSON list of contact names (e.g. ["Alice", "Bob"]).') from None
                    value = numeric
                else:
                    if not isinstance(parsed, str) or not parsed.strip():
                        raise ValueError('Enter a contact name or a JSON list of contact names (e.g. ["Alice", "Bob"]).')
                    value = parsed
        elif kind == "json" and field.get("union_accepts") in {"pos_int_or_str", "str_or_pos_int"}:
            min_idx = int(field.get("minimum") or 1)
            msg = f"Enter a whole number of at least {min_idx} or a non-empty text label."
            if not numeric:
                raise ValueError(msg)
            if re.fullmatch(r"-?[0-9]+", numeric):
                value = int(numeric)
                if value < min_idx:
                    raise ValueError(msg)
            else:
                try:
                    parsed = json.loads(numeric, parse_float=_finite_json_float, parse_constant=lambda _: _invalid_number())
                except json.JSONDecodeError:
                    if numeric.startswith(("[", "{")):
                        raise ValueError(msg) from None
                    value = numeric
                else:
                    if type(parsed) is int:
                        if parsed < min_idx:
                            raise ValueError(msg)
                        value = parsed
                    elif isinstance(parsed, str) and parsed.strip():
                        value = parsed
                    else:
                        raise ValueError(msg)
        else:
            try:
                value = json.loads(raw, parse_float=_finite_json_float, parse_constant=lambda _: _invalid_number())
            except json.JSONDecodeError as exc:
                raise ValueError(f"Enter a valid {kind}.") from exc
        valid = {"boolean": type(value) is bool, "integer": type(value) is int,
                 "number": type(value) in {int, float}, "json": True}
        if not valid[kind]:
            raise ValueError(f"Enter a valid {kind}.")
        if kind == "json" and field.get("json_schema_kind") == "waypoints":
            return _validate_waypoints(value)
        if kind == "json" and field.get("union_accepts") == "pos_int_or_pos_int_list":
            min_idx = int(field.get("minimum") or 1)
            if type(value) is int:
                if value < min_idx:
                    raise ValueError(f"Enter a whole number of at least {min_idx} or a JSON list of indices (e.g. [1, 2]).")
            elif type(value) is list:
                if not value or any(type(item) is not int or item < min_idx for item in value):
                    raise ValueError(f"Enter a non-empty JSON list of whole numbers of at least {min_idx} (e.g. [1, 2]).")
            else:
                raise ValueError(f"Enter a whole number of at least {min_idx} or a JSON list of indices (e.g. [1, 2]).")
        if kind == "json" and field.get("min_items") is not None:
            min_items = int(field["min_items"])
            if type(value) is not list or len(value) < min_items or any(not isinstance(item, str) or not item.strip() for item in value):
                raise ValueError(f"Enter a JSON list of at least {min_items} non-empty items.")
        if kind in {"integer", "number"}:
            wording = "whole number" if kind == "integer" else "number"
            exclusive_min = field.get("exclusive_minimum")
            if exclusive_min is not None and value <= exclusive_min:
                raise ValueError(f"Enter a {wording} greater than {exclusive_min:g}.")
            minimum = field.get("minimum")
            maximum = field.get("maximum")
            if minimum is not None and maximum is not None:
                if value < minimum or value > maximum:
                    raise ValueError(f"Enter a {wording} between {minimum} and {maximum}.")
            elif minimum is not None:
                if value < minimum:
                    raise ValueError(f"Enter a {wording} of at least {minimum}.")
            elif maximum is not None:
                if value > maximum:
                    raise ValueError(f"Enter a {wording} of at most {maximum}.")
        return value
    return raw


def _invalid_number():
    raise ValueError("Enter a finite JSON number.")


# These pinned Discord methods never access a peer or perform a write.
DISCORD_PEER_FREE = frozenset({
    "inspect_account", "inspect_settings", "open_direct_messages",
    "inspect_message_requests", "inspect_notifications",
})


def session_fields_for_action(definition: dict, action: str) -> list[dict]:
    fields = definition.get("session_fields") or []
    if definition.get("id") != "discord" or action not in DISCORD_PEER_FREE:
        return fields
    return [f for f in fields if f["name"] not in {"peer_display", "peer_username", "writes_authorized"}
            and (action == "inspect_account" or f["name"] not in {"own_display", "own_username"})]


def validate_session(definition: dict, raw: object, *, allow_vars: bool = True) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("Invalid app session inputs.")
    fields = {item["name"]: item for item in definition["session_fields"]}
    if set(raw).difference(fields):
        raise ValueError("The session has an unrecognized input.")
    values = {}
    for name, field in fields.items():
        value = raw.get(name, "")
        if not isinstance(value, str) or len(value) > 120:
            raise ValueError(f"{field['label']} must be at most 120 characters.")
        if value.strip():
            parsed = _value(field, value.strip(), allow_vars=allow_vars)
            if (definition.get("id") == "ios_app_store" and name == "country"
                    and not (allow_vars and isinstance(parsed, str) and contains_template_var(parsed))):
                if not isinstance(parsed, str) or not re.fullmatch(r"[A-Za-z]{2}", parsed.strip()):
                    raise ValueError("Country must be a two-letter ISO storefront code (e.g. 'nl' or 'us').")
            values[name] = parsed
        elif field["required"]:
            raise ValueError(f"Enter {field['label']}.")
    return {"session_inputs": raw, "session": values}


def validate_steps(definition: dict, steps: object, *, allow_vars: bool = True) -> list[dict]:
    if not isinstance(steps, list) or not 1 <= len(steps) <= 40:
        raise ValueError("Add between 1 and 40 actions.")
    actions = {item["id"]: item for item in definition["actions"]}
    validated = []
    for index, step in enumerate(steps, 1):
        prefix = f"Step {index}"
        if not isinstance(step, dict):
            raise ValueError(f"{prefix} is invalid.")
        if step.get("action") == "manual_checkpoint" or step.get("kind") == "manual_checkpoint":
            raw = step.get("inputs", {}) if isinstance(step.get("inputs"), dict) else {}
            instruction = str(raw.get("instruction") or step.get("expected") or "").strip()
            if not instruction:
                raise ValueError(f"{prefix} manual checkpoint requires an instruction or expected observation.")
            if len(instruction) > 2000:
                raise ValueError(f"{prefix} instruction must be at most 2,000 characters.")
            expected = str(step.get("expected") or instruction).strip()[:600]
            validated.append({
                "kind": "manual_checkpoint",
                "action": "manual_checkpoint",
                "label": str(step.get("label") or "Manual checkpoint")[:90],
                "inputs": {"instruction": instruction},
                "arguments": {"instruction": instruction},
                "expected": expected,
                "check": "manual",
                "target": "",
                "screenshot": step.get("screenshot") is True,
            })
            continue
        action = actions.get(step.get("action")) if isinstance(step.get("action"), str) else None
        if not action:
            raise ValueError(f"{prefix} is unavailable for {definition['name']}.")
        raw = step.get("inputs", {})
        fields = {field["name"]: field for field in action["fields"]}
        if not isinstance(raw, dict) or set(raw).difference(fields):
            raise ValueError(f"{prefix} has an unrecognized input.")
        values, strings = {}, {}
        for name, field in fields.items():
            value = raw.get(name, "")
            if not isinstance(value, str) or len(value) > 6000:
                raise ValueError(f"{prefix} {field['label']} must be at most 6,000 characters.")
            if not value.strip():
                if field["required"]:
                    alternative = (
                        " Choose Visit URL new tab if the destination needs a new tab."
                        if field.get("minimum") == 1 and action["id"] == "visit_url" else ""
                    )
                    raise ValueError(f"{prefix} requires {field['label']}.{alternative}")
                continue
            try:
                if (value == "about:blank" and name == "url_string" and field["kind"] == "url"
                        and definition.get("id") == "google_chrome" and action["id"] == "visit_url_new_tab"
                        and definition.get("commit") == "2692ddc896c624d12ea8f8c877948992375cb877"
                        and definition.get("version") == "157.0.8103.80"):
                    values[name] = "about:blank"
                else:
                    values[name] = _value(field, value, allow_vars=allow_vars)
            except (ValueError, OverflowError) as err:
                raise ValueError(f"{prefix} {field['label']}: {err}") from err
            strings[name] = str(values[name]) if field["kind"] == "url" and isinstance(values[name], str) else value
        if definition.get("id") == "snapchat" and action["id"] == "send_snap":
            my_story = values.get("my_story") is True
            public_story = values.get("public_story") is True
            has_story_var = allow_vars and any(
                isinstance(values.get(k), str) and contains_template_var(values[k])
                for k in ("my_story", "public_story")
            )
            recipients = values.get("recipients")
            has_recipients = (
                (allow_vars and isinstance(recipients, str) and contains_template_var(recipients))
                or (isinstance(recipients, list) and any(isinstance(r, str) and r.strip() for r in recipients))
            )
            if my_story and public_story:
                raise ValueError(f"{prefix} Snapchat cannot post a snap to both My Story and Public Story.")
            if not my_story and not public_story and not has_story_var and not has_recipients:
                raise ValueError(f"{prefix} Snapchat Send snap requires at least one recipient, My Story, or Public Story.")
        check = step.get("check", "manual")
        target = step.get("target", "")
        expected = step.get("expected", "")
        if not isinstance(check, str) or check not in CHECKS or not isinstance(target, str) or not isinstance(expected, str):
            raise ValueError(f"{prefix} has an invalid outcome check.")
        if len(expected) > 600 or len(target) > 600 or (check in {"contains", "equals"} and not target.strip()):
            raise ValueError(f"{prefix} needs an outcome check value of up to 600 characters.")
        validated.append({
            "kind": action.get("kind", "action"),
            "action": action["id"],
            "label": action["label"],
            "inputs": strings,
            "arguments": values,
            "expected": expected.strip(),
            "check": check,
            "target": target if check in {"contains", "equals"} else "",
            "screenshot": step.get("screenshot") is True,
        })
    return validated


def _state_name_from_expr(expr: ast.expr | None) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, ast.Attribute) and isinstance(expr.value, ast.Name) and expr.value.id == "self":
        return expr.attr
    return ""


def _decorator_state_args(fn: ast.FunctionDef) -> tuple[str, str]:
    """Extract (entry_state, end_state) from @action(entry[, end_state=...]) decorators."""
    for dec in fn.decorator_list:
        if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == "action":
            entry = _state_name_from_expr(dec.args[0]) if dec.args else ""
            if not entry:
                for kw in dec.keywords:
                    if kw.arg == "state":
                        entry = _state_name_from_expr(kw.value)
            end = ""
            if len(dec.args) >= 2:
                end = _state_name_from_expr(dec.args[1])
            for kw in dec.keywords:
                if kw.arg == "end_state":
                    end = _state_name_from_expr(kw.value)
            return entry, end or entry
    return "", ""


def _ast_method_analysis(methods: dict[str, ast.FunctionDef], fn_name: str, initial_state: str, known_states: set[str]) -> dict:
    """Inspect real method AST (following up to 2 internal helper calls) without guessing."""
    fn = methods.get(fn_name)
    if not fn:
        return {
            "entry_state": "",
            "end_state": "",
            "self_navigating": False,
            "navigation_mode": "unknown",
            "state_known": False,
            "effect": "unclassified",
        }

    dec_entry, dec_end = _decorator_state_args(fn)
    visited = set()
    go_to_targets: list[str] = []
    delegated_dec: list[tuple[str, str]] = []
    calls_app_open = False
    mutating_signals = 0
    read_signals = 0

    def _walk(name: str, depth: int) -> None:
        nonlocal calls_app_open, mutating_signals, read_signals
        if depth > 2 or name in visited or name not in methods:
            return
        visited.add(name)
        fnode = methods[name]
        if depth > 0:
            sub_entry, sub_end = _decorator_state_args(fnode)
            if sub_entry:
                delegated_dec.append((sub_entry, sub_end or sub_entry))
        for node in ast.walk(fnode):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                owner_src = ast.unparse(node.func.value)
                if owner_src == "self" and attr == "go_to_state" and node.args:
                    st = _state_name_from_expr(node.args[0])
                    if st:
                        go_to_targets.append(st)
                elif owner_src == "self" and attr in methods and attr != name:
                    _walk(attr, depth + 1)
                elif owner_src.endswith("driver") and attr == "app_open":
                    calls_app_open = True
                elif attr in {"send_keys", "clear", "swipe_to_click_element", "long_click"} or attr.startswith("delete_") or attr.startswith("create_"):
                    mutating_signals += 1
                elif attr in {"is_present", "wait_until_present", "get_element", "get_elements"} or "page_source" in owner_src:
                    read_signals += 1

    _MUTATING_METHOD_PREFIXES = (
        "create_", "delete_", "remove_", "restore_", "rename_", "copy_", "move_",
        "compress_", "extract_", "send_", "reply_", "react_", "edit_", "forward_",
        "clear_", "leave_", "mute_", "unmute_", "end_", "stop_", "activate_",
        "deactivate_", "set_", "save_", "add_", "install", "uninstall", "take_",
        "record_", "start_", "post_", "upload_", "download_", "bookmark",
    )
    _READ_ONLY_METHOD_PREFIXES = (
        "get_", "list_", "inspect_", "view_", "browse_", "search_", "find_",
        "has_", "is_", "verify_", "scan_", "read_", "open_", "check_", "wait_",
    )
    _walk(fn_name, 0)
    delegates_action = False
    if not dec_entry and delegated_dec:
        dec_entry, dec_end = delegated_dec[0]
        delegates_action = True

    is_named_mutating = fn_name.startswith(_MUTATING_METHOD_PREFIXES) or any(
        tok in fn_name for tok in ("_to_bin", "from_bin", "leave_group", "clear_history", "delete_", "remove_", "restore_")
    )
    is_named_read = fn_name.startswith(_READ_ONLY_METHOD_PREFIXES) and not is_named_mutating

    if fn_name in VERIFICATION_PREDICATES:
        effect = "read_only"
    elif is_named_mutating or (dec_entry and dec_end and dec_end != dec_entry and not is_named_read):
        effect = "state_changing"
    elif mutating_signals > 0 and not is_named_read:
        effect = "state_changing"
    elif (read_signals > 0 or is_named_read) and mutating_signals == 0 and not is_named_mutating:
        effect = "read_only"
    else:
        effect = "unclassified"

    if dec_entry:
        return {
            "entry_state": dec_entry,
            "end_state": dec_end or dec_entry,
            "self_navigating": True,
            "navigation_mode": "decorator",
            "delegates_action": delegates_action,
            "state_known": dec_entry in known_states or not known_states,
            "effect": effect,
        }
    if go_to_targets:
        first_st = go_to_targets[0]
        last_st = go_to_targets[-1]
        return {
            "entry_state": first_st,
            "end_state": last_st,
            "self_navigating": True,
            "navigation_mode": "self_go_to_state",
            "state_known": first_st in known_states or not known_states,
            "effect": effect,
        }
    if calls_app_open and initial_state:
        return {
            "entry_state": initial_state,
            "end_state": initial_state,
            "self_navigating": True,
            "navigation_mode": "session_startup",
            "state_known": True,
            "effect": "read_only",
        }
    if fn_name in VERIFICATION_PREDICATES:
        return {
            "entry_state": "",
            "end_state": "",
            "self_navigating": False,
            "navigation_mode": "post_action_verification",
            "state_known": False,
            "effect": "read_only",
        }
    return {
        "entry_state": "",
        "end_state": "",
        "self_navigating": False,
        "navigation_mode": "unknown",
        "state_known": False,
        "effect": effect,
    }


def _shortest_state_paths(states_map: dict[str, dict]) -> dict[str, dict[str, list[str]]]:
    """Compute shortest transitions between reachable states on real StateGraph edges."""
    out: dict[str, dict[str, list[str]]] = {}
    for start_id in states_map:
        q = deque([(start_id, [start_id])])
        seen = {start_id}
        reach: dict[str, list[str]] = {start_id: [start_id]}
        while q:
            cur, path = q.popleft()
            for nxt in states_map.get(cur, {}).get("transitions", []):
                if nxt not in seen and not states_map.get(nxt, {}).get("recognize_only"):
                    seen.add(nxt)
                    nxt_path = path + [nxt]
                    reach[nxt] = nxt_path
                    q.append((nxt, nxt_path))
        out[start_id] = reach
    return out


def app_state_models(research: Path) -> dict[str, dict]:
    """Build pinned graph models with only one temporary importer per process."""
    with _CACHE_LOCK:
        return _app_state_models_locked(research)


def _app_state_models_locked(research: Path) -> dict[str, dict]:
    """Extract real StateGraph metadata and per-action state specs for all supported Android apps."""
    register = resolve_capability_register(research)
    if not register.is_file():
        return {}
    cache_key = catalog_cache_key(research)
    if cache_key in _STATE_CACHE:
        return copy.deepcopy(_STATE_CACHE[cache_key])

    defs = definitions(research)
    repo = research / "puma"
    has_git_repo = (repo / ".git").exists()
    by_commit: dict[str, list[tuple[str, dict]]] = {}
    for app_id, d in defs.items():
        if d.get("driver_capability") or d.get("bundle_path") or str(d.get("commit", "")).startswith("bundle-") or not has_git_repo:
            continue
        by_commit.setdefault(d["commit"], []).append((app_id, d))

    reg_apps = {r["id"]: r for r in json.loads(register.read_text(encoding="utf-8-sig")).get("applications", [])}
    models: dict[str, dict] = {}
    base_path = list(sys.path)
    saved_modules = {m: module for m, module in sys.modules.copy().items() if m == "puma" or m.startswith("puma.")}

    try:
        for commit, items in by_commit.items():
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                arc = Path(tmp) / "p.zip"
                subprocess.run(["git", "-C", str(repo), "archive", "--format=zip", "--output", str(arc), commit, "puma"],
                               check=True, capture_output=True, timeout=30)
                with zipfile.ZipFile(arc) as zf:
                    zf.extractall(tmp)
                for m in [x for x in list(sys.modules) if x == "puma" or x.startswith("puma.")]:
                    sys.modules.pop(m, None)
                sys.path[:] = [tmp] + base_path

                for app_id, d in items:
                    states_map: dict[str, dict] = {}
                    initial_id = ""
                    ctx_params_by_state: dict[str, list[str]] = {}
                    is_sg = False
                    import_error = ""
                    try:
                        cls = getattr(importlib.import_module(d["module"]), d["class_name"])
                        if hasattr(cls, "states") and hasattr(cls, "initial_state"):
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
                        else:
                            import_error = f"{d['class_name']} does not expose a StateGraph in the pinned implementation."
                    except Exception as exc:
                        states_map.clear()
                        ctx_params_by_state.clear()
                        initial_id = ""
                        is_sg = False
                        import_error = f"{type(exc).__name__}: {exc}"[:500]

                    # Collect AST methods from app file and any inherited implementation file
                    methods_ast: dict[str, ast.FunctionDef] = {}
                    mod_file = Path(tmp) / (d["module"].replace(".", "/") + ".py")
                    cand_files = [mod_file]
                    reg_row = reg_apps.get(app_id, {})
                    impl = reg_row.get("local_implementation") or reg_row.get("upstream_support") or {}
                    ep_meta = (impl.get("entrypoints") or {}).get(d["class_name"], {})
                    for a_meta in ep_meta.get("actions", []):
                        fpath = Path(tmp) / a_meta.get("file", "")
                        if fpath.is_file() and fpath not in cand_files:
                            cand_files.append(fpath)
                    for cf in reversed(cand_files):
                        if not cf.is_file():
                            continue
                        try:
                            tree = ast.parse(cf.read_text(encoding="utf-8"))
                            for node in tree.body:
                                if isinstance(node, ast.ClassDef):
                                    for fn in node.body:
                                        if isinstance(fn, ast.FunctionDef):
                                            methods_ast[fn.name] = fn
                        except SyntaxError:
                            continue

                    action_specs: dict[str, dict] = {}
                    known_states = set(states_map)
                    for act in d["actions"]:
                        spec = _ast_method_analysis(methods_ast, act["id"], initial_id, known_states)
                        req_st = spec["entry_state"]
                        declared = {f["name"] for f in act["fields"]}
                        req_ctx = [name for name in ctx_params_by_state.get(req_st, []) if name in declared]
                        spec["entry_contextual"] = bool(req_st and states_map.get(req_st, {}).get("contextual"))
                        spec["required_context_params"] = req_ctx
                        action_specs[act["id"]] = spec

                    models[app_id] = {
                        "app_id": app_id,
                        "is_state_graph": is_sg,
                        "initial_state": initial_id,
                        "states": states_map,
                        "shortest_paths": _shortest_state_paths(states_map) if states_map else {},
                        "actions": action_specs,
                        "blockers": list(reg_row.get("known_prerequisites_or_blockers") or []) + ([import_error] if import_error else []),
                        "import_error": import_error,
                    }
    finally:
        for m in [x for x in list(sys.modules) if x == "puma" or x.startswith("puma.")]:
            sys.modules.pop(m, None)
        sys.modules.update(saved_modules)
        sys.path[:] = base_path

    if native_distribution(research):
        _cache_put(_STATE_CACHE, cache_key, copy.deepcopy(models))
        return models

    import integration_hub
    disabled = integration_hub.disabled_builtins()
    models = {k: v for k, v in models.items() if k not in disabled}
    for app_id, brec in integration_hub.load_bundle_records().items():
        if brec["definition"].get("platform") == "android":
            models[app_id] = brec["state_model"]

    _cache_put(_STATE_CACHE, cache_key, copy.deepcopy(models))
    return models
