"""Generate docs/bridge/IOS_ACTION_MATRIX.csv by sweeping every iOS app and @action.

Read-only against the staged PUMA checkout: never modifies upstream files, never
contacts a handset or Appium server, and uses only synthetic identifiers.
"""

from __future__ import annotations

import argparse
import ast
import csv
import enum
import importlib
import inspect
import json
import os
import re
import sys
import tempfile
import typing
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

CSV_COLUMNS = (
    "app_id",
    "app_name",
    "bundle_id",
    "class_name",
    "module",
    "pinned_version",
    "action_id",
    "method_signature",
    "param_types",
    "optional_params",
    "device_note",
    "consequential_flag",
    "import_ok",
    "authorable",
    "compilable",
    "signature_bind_ok",
    "double_dispatch_status",
    "physically_observed",
    "prior_operator_cli_observation",
    "unsupported_reason",
    "defect_detail",
)

# Explicit classification of consequential vs benign actions across the 94 @action methods.
# true: send/post/call/delete/install/update/create/edit/account/profile/settings-mutating/leave/consume-once.
# false: benign read/search/open/view/navigate-preview.
CONSEQUENTIAL_ACTIONS: dict[tuple[str, str], bool] = {
    # ios_app_store
    ("ios_app_store", "get_app_state"): False,
    ("ios_app_store", "install_app"): True,
    ("ios_app_store", "update_all_apps"): True,
    ("ios_app_store", "update_app"): True,
    # ios_apple_maps
    ("ios_apple_maps", "get_directions"): False,
    ("ios_apple_maps", "search_place"): False,
    ("ios_apple_maps", "start_navigation"): False,
    # ios_calendar
    ("ios_calendar", "add_event"): True,
    ("ios_calendar", "delete_event"): True,
    ("ios_calendar", "get_event_details"): False,
    # ios_contacts
    ("ios_contacts", "add_contact"): True,
    ("ios_contacts", "delete_contact"): True,
    ("ios_contacts", "get_contact_details"): False,
    # ios_messages
    ("ios_messages", "add_members"): True,
    ("ios_messages", "create_group"): True,
    ("ios_messages", "delete_conversation"): True,
    ("ios_messages", "delete_message"): True,
    ("ios_messages", "delete_message_for_everyone"): True,
    ("ios_messages", "edit_group_name"): True,
    ("ios_messages", "edit_message"): True,
    ("ios_messages", "forward_message"): True,
    ("ios_messages", "get_messages"): False,
    ("ios_messages", "get_service"): False,
    ("ios_messages", "group_exists"): False,
    ("ios_messages", "is_message_marked_delivered"): False,
    ("ios_messages", "is_message_marked_not_delivered"): False,
    ("ios_messages", "is_message_marked_read"): False,
    ("ios_messages", "leave_group"): True,
    ("ios_messages", "react_to_message"): True,
    ("ios_messages", "remove_member"): True,
    ("ios_messages", "reply_to_message"): True,
    ("ios_messages", "search_conversations"): False,
    ("ios_messages", "send_live_location"): True,
    ("ios_messages", "send_media"): True,
    ("ios_messages", "send_message"): True,
    ("ios_messages", "send_voice_message"): True,
    ("ios_messages", "start_conversation"): True,
    ("ios_messages", "stop_live_location"): True,
    # ios_reminders
    ("ios_reminders", "add_list"): True,
    ("ios_reminders", "add_reminder"): True,
    ("ios_reminders", "complete_reminder"): True,
    ("ios_reminders", "delete_list"): True,
    ("ios_reminders", "delete_reminder"): True,
    ("ios_reminders", "get_reminder_details"): False,
    ("ios_reminders", "get_reminders"): False,
    # ios_safari
    ("ios_safari", "bookmark_page"): True,
    ("ios_safari", "delete_bookmark"): True,
    ("ios_safari", "load_bookmark"): False,
    ("ios_safari", "visit_url"): False,
    ("ios_safari", "visit_url_new_tab"): False,
    ("ios_safari", "visit_url_private"): False,
    # ios_settings
    ("ios_settings", "get_auto_lock"): False,
    ("ios_settings", "set_auto_lock"): True,
    # ios_telegram
    ("ios_telegram", "get_messages"): False,
    ("ios_telegram", "send_current_location"): True,
    ("ios_telegram", "send_media_from_gallery"): True,
    ("ios_telegram", "send_message"): True,
    # ios_whatsapp
    ("ios_whatsapp", "activate_disappearing_messages"): True,
    ("ios_whatsapp", "add_status"): True,
    ("ios_whatsapp", "archive_conversation"): True,
    ("ios_whatsapp", "change_profile_picture"): True,
    ("ios_whatsapp", "create_group"): True,
    ("ios_whatsapp", "create_new_chat"): True,
    ("ios_whatsapp", "deactivate_disappearing_messages"): True,
    ("ios_whatsapp", "delete_group"): True,
    ("ios_whatsapp", "delete_message_for_everyone"): True,
    ("ios_whatsapp", "delete_status"): True,
    ("ios_whatsapp", "end_video_call"): True,
    ("ios_whatsapp", "end_voice_call"): True,
    ("ios_whatsapp", "forward_message"): True,
    ("ios_whatsapp", "get_messages"): False,
    ("ios_whatsapp", "is_message_marked_delivered"): False,
    ("ios_whatsapp", "is_message_marked_read"): False,
    ("ios_whatsapp", "is_message_marked_sent"): False,
    ("ios_whatsapp", "leave_group"): True,
    ("ios_whatsapp", "open_view_once_photo"): True,
    ("ios_whatsapp", "remove_member_from_group"): True,
    ("ios_whatsapp", "reply_to_message"): True,
    ("ios_whatsapp", "send_broadcast"): True,
    ("ios_whatsapp", "send_contact"): True,
    ("ios_whatsapp", "send_current_location"): True,
    ("ios_whatsapp", "send_emoji"): True,
    ("ios_whatsapp", "send_live_location"): True,
    ("ios_whatsapp", "send_media"): True,
    ("ios_whatsapp", "send_message"): True,
    ("ios_whatsapp", "send_sticker"): True,
    ("ios_whatsapp", "send_voice_message"): True,
    ("ios_whatsapp", "set_about"): True,
    ("ios_whatsapp", "set_group_description"): True,
    ("ios_whatsapp", "start_video_call"): True,
    ("ios_whatsapp", "start_voice_call"): True,
    ("ios_whatsapp", "stop_live_location"): True,
    ("ios_whatsapp", "unarchive_conversation"): True,
    ("ios_whatsapp", "view_contact_profile_picture"): False,
}

# Prior operator CLI observation (distinct from Canvas UI acceptance, which is never claimed here).
PRIOR_OPERATOR_CLI_OBSERVATIONS: dict[tuple[str, str], str] = {
    ("ios_safari", "visit_url_new_tab"): (
        "2026-12-31 operator CLI observation only (not Canvas UI acceptance)"
    ),
}

# Apps requiring a signed-in account for live use (checked against action_catalog.requires_account).
APPS_REQUIRING_ACCOUNT: dict[str, str] = {
    "ios_app_store": "Apple Account required (and passwordless free downloads configured)",
    "ios_messages": "iMessage account required for real-device send/reply/edit/unsend/location/group actions",
    "ios_telegram": "Signed-in Telegram account required on a physical iPhone",
    "ios_whatsapp": "Signed-in WhatsApp account required on a physical iPhone",
}

# Upstream-documented locale/region assumptions observed in puma/apps/ios source and READMEs.
APP_LOCALE_NOTES: dict[str, str] = {
    "ios_app_store": "Requires 2-letter storefront country code and internet access to itunes.apple.com/lookup",
    "ios_apple_maps": "Requires English device language",
    "ios_calendar": "Requires English device language",
    "ios_contacts": "Requires English device language",
    "ios_messages": "Assumes English tapback verbs (_REACTION_VERBS, 'You') for message parsing",
    "ios_reminders": "Requires English device language; DEFAULT_LIST='Reminders'",
    "ios_safari": "Requires English device language",
    "ios_telegram": "Assumes English month names in _DATE regex for message timestamps",
    "ios_whatsapp": "Requires English device language; status parsing normalizes 'Red' to 'Read'",
}

# Action-specific upstream constraints not yet encoded in action_catalog.
UPSTREAM_ACTION_DEVICE_NOTES: dict[tuple[str, str], str] = {
    ("ios_apple_maps", "start_navigation"): "Turn-by-turn navigation is not available on the iOS simulator, only on real devices.",
    ("ios_messages", "start_conversation"): "Cannot send to new recipients on a simulator; pre-existing simulator threads only.",
    ("ios_messages", "reply_to_message"): "iMessage only; not available on a simulator.",
    ("ios_messages", "edit_message"): "iMessage only (within 15 min); not available on a simulator.",
    ("ios_messages", "delete_message_for_everyone"): "iMessage only (within 2 min); not available on a simulator.",
    ("ios_messages", "send_voice_message"): "Only available on real devices (simulator records silent audio).",
    ("ios_messages", "send_live_location"): "Only available on real devices.",
    ("ios_messages", "search_conversations"): "Searching only works on real devices (simulator does not index messages).",
    ("ios_messages", "group_exists"): "Searching only works on real devices.",
    ("ios_safari", "visit_url_private"): "On real devices, private browsing locked with Face ID raises PrivateBrowsingLockedError.",
    ("ios_settings", "get_auto_lock"): "Only available on real devices; simulators have no Display & Brightness / Auto-Lock.",
    ("ios_settings", "set_auto_lock"): "Only available on real devices; simulators have no Display & Brightness / Auto-Lock.",
}


def _clean_text(value: object) -> str:
    """Normalize text for deterministic single-line ASCII-safe CSV cells without em dashes."""
    text = str(value or "")
    text = text.replace("\u2014", " - ").replace("\u2013", "-").replace("\u2019", "'")
    text = re.sub(r"\s+", " ", text).strip()
    return text or "none"


def _fmt_bool(flag: bool) -> str:
    return "true" if flag else "false"


def _format_type_expr(annotation: Any) -> str:
    if annotation is inspect.Parameter.empty or annotation is None:
        return "Any"
    if isinstance(annotation, str):
        return _clean_text(annotation)
    if isinstance(annotation, type):
        return annotation.__name__
    raw = str(annotation).replace("typing.", "").replace("NoneType", "None")
    raw = re.sub(r"<class '([^']+)'>", r"\1", raw)
    return _clean_text(raw)


def _format_method_signature(sig: inspect.Signature, hints: dict[str, Any]) -> str:
    parts: list[str] = []
    for name, param in sig.parameters.items():
        if name == "self":
            continue
        ann = hints.get(name, param.annotation)
        part = f"{name}: {_format_type_expr(ann)}" if ann is not inspect.Parameter.empty else name
        if param.default is not inspect.Parameter.empty:
            if isinstance(param.default, enum.Enum):
                default_repr = f"{type(param.default).__name__}.{param.default.name}"
            else:
                default_repr = repr(param.default)
            part += f" = {default_repr}"
        parts.append(part)
    ret = hints.get("return", sig.return_annotation)
    ret_part = f" -> {_format_type_expr(ret)}" if ret is not inspect.Parameter.empty else ""
    return _clean_text(f"({', '.join(parts)}){ret_part}")


def _is_action_decorator(dec: ast.expr) -> bool:
    target = dec.func if isinstance(dec, ast.Call) else dec
    if isinstance(target, ast.Name):
        return target.id == "action"
    return isinstance(target, ast.Attribute) and target.attr == "action"


def _ast_supported_version(cls_node: ast.ClassDef) -> str:
    for dec in cls_node.decorator_list:
        if isinstance(dec, ast.Call) and getattr(dec.func, "id", "") == "supported_version" and dec.args:
            try:
                return str(ast.literal_eval(dec.args[0]))
            except (ValueError, SyntaxError):
                return ""
    return ""


def _ast_bundle_id(tree: ast.Module) -> str:
    for stmt in tree.body:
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


def _inspect_upstream_ast(research_root: Path) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """Inspect puma/puma/apps/ios/*.py via AST for @action and undecorated public methods."""
    ios_root = research_root / "puma" / "puma" / "apps" / "ios"
    apps: dict[str, dict[str, Any]] = {}
    undecorated: list[dict[str, Any]] = []
    for py_path in sorted(ios_root.rglob("*.py")):
        stem = py_path.stem
        if stem in {"__init__", "date_picker"} or any(tok in stem for tok in ("xpath", "locator", "popup")):
            continue
        tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        owner = next(
            (
                node
                for node in tree.body
                if isinstance(node, ast.ClassDef)
                and any("StateGraph" in ast.unparse(base) for base in node.bases)
                and _ast_supported_version(node)
            ),
            None,
        )
        if owner is None:
            continue
        app_id = f"ios_{stem}"
        rel_module = ".".join(py_path.relative_to(research_root / "puma").with_suffix("").parts)
        bundle_id = _ast_bundle_id(tree)
        version = _ast_supported_version(owner)
        actions: dict[str, dict[str, Any]] = {}
        for item in owner.body:
            if not isinstance(item, ast.FunctionDef) or item.name.startswith("_"):
                continue
            doc = ast.get_docstring(item) or ""
            is_act = any(_is_action_decorator(dec) for dec in item.decorator_list)
            if is_act:
                actions[item.name] = {
                    "name": item.name,
                    "lineno": item.lineno,
                    "docstring": doc,
                }
            else:
                undecorated.append({
                    "app_id": app_id,
                    "class_name": owner.name,
                    "method": item.name,
                    "lineno": item.lineno,
                })
        apps[app_id] = {
            "app_id": app_id,
            "class_name": owner.name,
            "module": rel_module,
            "bundle_id": bundle_id,
            "pinned_version": version,
            "class_doc": ast.get_docstring(owner) or "",
            "actions": actions,
        }
    return apps, undecorated


def _synthetic_input_value(app_id: str, action_id: str, field: dict[str, Any], ann: Any) -> str:
    """Produce a deterministic synthetic input matching the declared field schema."""
    fname = field["name"]
    fkind = field["kind"]
    choices = field.get("choices") or []
    if fkind == "choice" or choices:
        return str(choices[0]["value"])
    if field.get("format") == "datetime":
        return "2026-12-31T10:00:00"
    if fkind == "url":
        return "https://example.test/synthetic"
    if fkind == "boolean":
        return "false"
    if fkind == "integer":
        return str(max(1, int(field.get("minimum") or 1)))
    if fkind == "number":
        return "5"
    if fkind == "json":
        if field.get("union_accepts") == "pos_int_or_pos_int_list":
            return "1"
        if field.get("union_accepts") == "str_or_str_list":
            return "Synthetic Peer A"
        ann_str = _format_type_expr(ann)
        if "datetime" in ann_str:
            return '"2026-12-31T10:00:00"'
        if "Reaction" in ann_str:
            return '"HEART"'
        if "list[str]" in ann_str or fname in {"members", "new_members", "receivers"}:
            return '["Synthetic Peer A", "Synthetic Peer B"]'
        if "int" in ann_str:
            return "1"
        return '["synthetic"]'
    if app_id == "ios_whatsapp" and action_id == "set_about" and fname == "duration":
        return "1 day"
    if fname == "bundle_id":
        return "com.example.synthetic"
    return "Synthetic Test Value"


def _annotation_contains_type(ann: Any, target_type: type) -> bool:
    if ann is target_type:
        return True
    for arg in typing.get_args(ann):
        if _annotation_contains_type(arg, target_type):
            return True
    return False


def _find_enum_type(ann: Any) -> type[enum.Enum] | None:
    if isinstance(ann, type) and issubclass(ann, enum.Enum):
        return ann
    for arg in typing.get_args(ann):
        found = _find_enum_type(arg)
        if found is not None:
            return found
    return None


def _run_inert_double_dispatch(
    action_runner_mod: Any,
    real_cls: type,
    action_id: str,
    bound_kwargs: dict[str, Any],
    tmp_dir: Path,
) -> tuple[str, str]:
    """Verify action_runner._harden_nested_actions dispatches coerced args to an inert spy."""
    real_attr = getattr(real_cls, action_id)
    raw_fn = getattr(real_attr, "action_function", None)
    action_state = getattr(real_attr, "action_state", None)
    if not callable(raw_fn) or action_state is None:
        return "double_failed", f"missing @action metadata on {real_cls.__name__}.{action_id}"

    observed: list[dict[str, Any]] = []
    raw_sig = inspect.signature(raw_fn)

    def _spy(self: Any, *args: Any, **kwargs: Any) -> str:
        bound = raw_sig.bind(self, *args, **kwargs)
        bound.apply_defaults()
        captured = dict(bound.arguments)
        captured.pop("self", None)
        observed.append(captured)
        return "inert_double_ok"

    _spy.__signature__ = raw_sig  # type: ignore[attr-defined]
    _spy.action_function = _spy  # type: ignore[attr-defined]
    _spy.action_state = action_state  # type: ignore[attr-defined]
    _spy.end_state = getattr(real_attr, "end_state", None)  # type: ignore[attr-defined]

    class _InertApp:
        def __init__(self) -> None:
            self.current_state = action_state
            self.states: list[Any] = []
            self.app_popups: list[Any] = []

        def go_to_state(self, _state: Any, **_kw: Any) -> None:
            return None

    setattr(_InertApp, action_id, _spy)
    inert = _InertApp()
    out_dir = tmp_dir / f"double-{real_cls.__name__}-{action_id}"
    out_dir.mkdir(parents=True, exist_ok=True)
    hardened = action_runner_mod._harden_nested_actions(inert, None, out_dir)
    if action_id not in hardened:
        return "double_failed", f"_harden_nested_actions did not wrap {action_id}"
    result = getattr(inert, action_id)(**bound_kwargs)
    if result != "inert_double_ok" or len(observed) != 1:
        return "double_failed", f"unexpected inert double result={result!r} calls={len(observed)}"
    return "ok_inert_double", ""


@contextmanager
def _isolated_workbench(research_root: Path):
    import journal_store
    import workbench as wb

    old_research = wb.RESEARCH
    old_data = wb.DATA
    with tempfile.TemporaryDirectory(prefix="puma-ios-matrix-") as tmp:
        wb.RESEARCH = research_root
        wb.DATA = Path(tmp) / "data"
        wb.setup()
        try:
            yield wb, Path(tmp)
        finally:
            journal_store.clear_dataset_meta_cache()
            wb.RESEARCH = old_research
            wb.DATA = old_data


def _collect_defects_for_action(
    *,
    action_catalog_mod: Any,
    action_runner_mod: Any,
    app_id: str,
    app_def: dict[str, Any],
    act_def: dict[str, Any],
    ast_action: dict[str, Any],
    hints: dict[str, Any],
    sig: inspect.Signature,
    cls: type | None,
    summary_empty: dict[str, Any] | None,
) -> list[str]:
    """Run mechanical contract checks that reveal real Canvas/upstream mismatches."""
    defects: list[str] = []
    aid = act_def["id"]
    doc = ast_action.get("docstring", "")

    # 1. requires_account hardcoded False in action_catalog._local_ios_definitions
    if app_id in APPS_REQUIRING_ACCOUNT and not app_def.get("requires_account"):
        defects.append(f"requires_account=false despite account requirement ({APPS_REQUIRING_ACCOUNT[app_id]})")

    # 2. Missing simulator/device_note in action_catalog._IOS_DEVICE_NOTES
    if (app_id, aid) in UPSTREAM_ACTION_DEVICE_NOTES and not app_def.get("device_note"):
        defects.append("action_catalog.device_note empty despite upstream real-device/simulator caveat")

    # 3. Upstream TODO / unverified marker in method docstring
    if "TODO:" in doc or "not verified on a device yet" in doc.lower():
        defects.append("upstream docstring flags action as TODO / not yet verified on a device")

    # 4. Field-level defects
    for f in act_def.get("fields") or []:
        fn = f["name"]
        fk = f.get("kind")
        param = sig.parameters.get(fn)
        ann = hints.get(fn, param.annotation if param is not None else inspect.Parameter.empty)
        default_raw = f.get("default")
        default_disp = (f.get("presentation") or {}).get("default_display", "")

        # Forced-required optional conversation/target due to REQUIRES_TARGET regex
        if f.get("required") and default_raw == "None":
            defects.append(f"field '{fn}' marked required=true despite upstream default=None")

        # Raw AST constant leaked into default_display (e.g. DEFAULT_LIST)
        if default_disp in {"DEFAULT_LIST", "INSTALL_TIMEOUT"} or (
            isinstance(default_disp, str)
            and re.fullmatch(r"[A-Z][A-Z0-9_]{2,}", default_disp)
            and fk != "choice"
        ):
            defects.append(f"raw AST constant '{default_disp}' leaked as default_display for '{fn}'")

        # Enum choice default_display shows member name instead of label
        if fk == "choice" and f.get("choices") and default_disp in {c["value"] for c in f["choices"]}:
            defects.append(f"choice default_display for '{fn}' shows raw enum '{default_disp}' instead of label")

        # Uncurated Enum typed as json (rejects plain member name)
        enum_cls = _find_enum_type(ann)
        if enum_cls is not None and fk == "json":
            sample_member = next(iter(enum_cls.__members__))
            try:
                base_inputs = {
                    fld["name"]: _synthetic_input_value(app_id, aid, fld, hints.get(fld["name"], ""))
                    for fld in act_def.get("fields") or []
                    if fld.get("required")
                }
                base_inputs[fn] = sample_member
                action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": base_inputs}])
            except ValueError as err:
                defects.append(f"enum '{enum_cls.__name__}' param '{fn}' typed as json; plain '{sample_member}' rejected ({err})")

        # Uncurated datetime typed as json (no str->datetime coercion)
        if _annotation_contains_type(ann, datetime) and fk == "json":
            defects.append(f"datetime param '{fn}' typed as json with no str-to-datetime coercion in action_runner")
        elif _annotation_contains_type(ann, datetime):
            try:
                base_inputs = {
                    fld["name"]: _synthetic_input_value(app_id, aid, fld, hints.get(fld["name"], ""))
                    for fld in act_def.get("fields") or []
                    if fld.get("required")
                }
                for good_dt in ("2026-12-31T10:00:00", "2026-12-31T10:00:00Z", "2026-12-31"):
                    action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": {**base_inputs, fn: good_dt}}])
                try:
                    action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": {**base_inputs, fn: "not-a-date"}}])
                    defects.append(f"datetime param '{fn}' accepted invalid 'not-a-date'")
                except ValueError:
                    pass
            except ValueError as err:
                defects.append(f"datetime param '{fn}' rejected valid ISO-8601 string ({err})")

        # Union/list json ergonomics check
        if fk == "json" and enum_cls is None and not _annotation_contains_type(ann, datetime):
            ann_text = _format_type_expr(ann)
            union_mode = f.get("union_accepts")
            if ("Union" in ann_text or "|" in ann_text) and not union_mode:
                defects.append(f"union param '{fn}' ({ann_text}) requires raw JSON authoring")
            elif union_mode == "pos_int_or_pos_int_list":
                base_inputs = {
                    fld["name"]: _synthetic_input_value(app_id, aid, fld, hints.get(fld["name"], ""))
                    for fld in act_def.get("fields") or []
                    if fld.get("required")
                }
                for good in ("1", "[1, 2]"):
                    try:
                        action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": {**base_inputs, fn: good}}])
                    except ValueError as err:
                        defects.append(f"union param '{fn}' rejected valid '{good}' ({err})")
                for bad in ("0", "-1", "[]"):
                    try:
                        action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": {**base_inputs, fn: bad}}])
                        defects.append(f"union param '{fn}' accepted invalid '{bad}'")
                    except ValueError:
                        pass
            elif union_mode == "str_or_str_list":
                base_inputs = {
                    fld["name"]: _synthetic_input_value(app_id, aid, fld, hints.get(fld["name"], ""))
                    for fld in act_def.get("fields") or []
                    if fld.get("required")
                }
                for good in ("Synthetic Peer A", '["Synthetic Peer A", "Synthetic Peer B"]'):
                    try:
                        action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": {**base_inputs, fn: good}}])
                    except ValueError as err:
                        defects.append(f"union param '{fn}' rejected valid '{good}' ({err})")
                try:
                    action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": {**base_inputs, fn: "[]"}}])
                    defects.append(f"union param '{fn}' accepted empty list '[]'")
                except ValueError:
                    pass
            elif fn in {"members", "receivers"} and aid in {"create_group", "send_broadcast"}:
                try:
                    base_inputs = {
                        fld["name"]: _synthetic_input_value(app_id, aid, fld, hints.get(fld["name"], ""))
                        for fld in act_def.get("fields") or []
                        if fld.get("required")
                    }
                    base_inputs[fn] = '["Only One"]'
                    action_catalog_mod.validate_steps(app_def, [{"action": aid, "inputs": base_inputs}])
                    defects.append(f"param '{fn}' accepts 1-item list though upstream requires >=2")
                except ValueError:
                    pass

        # Album name falsely classified as device-local file
        if action_catalog_mod.is_file_like_field(fn, app_id) and "album" in ((f.get("presentation") or {}).get("help") or "").lower():
            defects.append(f"album param '{fn}' misclassified by is_file_like_field() as device-local file")

        # Missing minimum=1 validation on 1-based indices / tab_index / duration
        if fn in {"index", "tab_index", "duration", "media_index"} and fk in {"integer", "json"} and f.get("minimum") is None:
            if (app_id, aid, fn) in {
                ("ios_safari", "visit_url", "tab_index"),
                ("ios_safari", "bookmark_page", "tab_index"),
                ("ios_safari", "load_bookmark", "tab_index"),
                ("ios_safari", "delete_bookmark", "tab_index"),
                ("ios_messages", "send_media", "index"),
                ("ios_messages", "send_voice_message", "duration"),
                ("ios_whatsapp", "send_media", "index"),
                ("ios_whatsapp", "send_voice_message", "duration"),
                ("ios_whatsapp", "change_profile_picture", "index"),
                ("ios_telegram", "send_media_from_gallery", "media_index"),
            }:
                defects.append(f"missing minimum=1 guard for 1-based/positive param '{fn}'")

        # ios_whatsapp.set_about duration lacks choices enum/constraint
        if (app_id, aid, fn) == ("ios_whatsapp", "set_about", "duration") and not f.get("choices"):
            defects.append("optional duration lacks choices for documented options (1 hour..1 week)")

        # ios_app_store timeout minimum enforced only in catalog, not action_runner._native_parameter_bounds_error
        if app_id == "ios_app_store" and aid in {"install_app", "update_app"} and fn == "timeout":
            berr = action_runner_mod._native_parameter_bounds_error(
                {"id": app_id, "steps": [{"action": aid, "arguments": {"bundle_id": "com.example.synthetic", "timeout": 0}}]}
            )
            if not berr:
                defects.append("action_runner._native_parameter_bounds_error does not enforce timeout>=1")

    # 5. ios_whatsapp.add_status caption marked optional though upstream raises ValueError when empty
    if (app_id, aid) == ("ios_whatsapp", "add_status"):
        cap = next((f for f in act_def.get("fields") or [] if f["name"] == "caption"), None)
        if cap is not None and not cap.get("required"):
            defects.append("caption marked required=false though upstream raises ValueError when empty on iOS")

    # 6. ios_app_store session country lacks 2-letter ISO validation
    if app_id == "ios_app_store":
        try:
            action_catalog_mod.validate_session(app_def, {"country": "INVALID123"})
            defects.append("validate_session accepts non-ISO country='INVALID123'")
        except ValueError:
            pass

    # 7. Verification predicate classification gap
    if aid == "is_message_marked_not_delivered" and act_def.get("kind") != "verification_predicate":
        defects.append("kind='action' instead of 'verification_predicate' (missing from VERIFICATION_PREDICATES)")

    # 8. Optional[...] return_type not unwrapped in action_output_spec()
    ret_type = str(act_def.get("return_type") or "")
    out_spec = act_def.get("output") or {}
    if ret_type.startswith("Optional[") and ret_type.endswith("]"):
        inner_type = ret_type[9:-1].strip()
        expected_out = {"bool": "boolean", "int": "integer", "float": "number"}.get(inner_type)
        if not out_spec.get("nullable") or (expected_out and out_spec.get("type") != expected_out):
            defects.append(
                f"return_type='{ret_type}' mapped to output.type='{out_spec.get('type')}' nullable={out_spec.get('nullable')} (Optional[...] not unwrapped)"
            )

    # 9. Summary text leaks raw AST constant
    if summary_empty and "DEFAULT_LIST" in str(summary_empty.get("detailed_instruction") or ""):
        defects.append(f"instruction summary renders raw '{summary_empty['detailed_instruction']}'")

    # 10. Truncated output label (e.g. 'e.g.' period split or 64-char mid-word cut)
    out_label = str(out_spec.get("label") or "")
    if out_label.endswith(", e") or (len(out_label) == 64 and not out_label.endswith((".", "s", "t"))):
        defects.append(f"output.label truncated: '{out_label}'")

    # 11. Unchecked enum/type presence for live binding note
    if cls is None:
        defects.append("upstream class not importable")

    return defects


def generate_matrix(research_root: Path, output_csv: Path) -> tuple[list[dict[str, str]], dict[str, Any]]:
    research_root = research_root.resolve()
    puma_dir = research_root / "puma"
    if not (puma_dir / "puma" / "apps" / "ios").is_dir():
        raise FileNotFoundError(f"Staged iOS source tree not found under {puma_dir}")

    # Load staged puma read-only without editing or installing anything into it.
    puma_str = str(puma_dir)
    if puma_str not in sys.path:
        sys.path.insert(0, puma_str)

    import action_catalog
    import action_runner
    import presentation_catalog
    import scenario_engine
    from puma_canvas.engine import compiler, validator

    action_catalog.clear_cache()
    register_path = action_catalog.resolve_capability_register(research_root)
    register_data = json.loads(register_path.read_text(encoding="utf-8-sig"))
    reg_ios_apps = {row["id"]: row for row in register_data.get("ios_applications") or []}

    ast_apps, undecorated_methods = _inspect_upstream_ast(research_root)

    rows: list[dict[str, str]] = []
    with _isolated_workbench(research_root) as (wb, tmp_path):
        synth_dev = {
            "id": "dev-ios-synth-matrix-1",
            "serial": "SYNTH-IOS-MATRIX-0001",
            "alias": "Synthetic iPhone",
            "platform": "ios",
            "state": "device",
            "device_origin": "synthetic",
            "is_synthetic": True,
            "packages": [],
        }
        with wb.transaction() as db:
            db.execute(
                "INSERT OR REPLACE INTO devices (id, serial, alias, last_seen, details) VALUES (?, ?, ?, ?, ?)",
                (synth_dev["id"], synth_dev["serial"], synth_dev["alias"], wb.now(), json.dumps(synth_dev)),
            )
        device_map = {synth_dev["id"]: synth_dev}

        all_defs = action_catalog.definitions(research_root)
        ios_defs = {k: v for k, v in all_defs.items() if v.get("platform") == "ios"}
        pres_audit = presentation_catalog.audit_catalog(ios_defs)

        for app_id in sorted(ios_defs):
            app_def = ios_defs[app_id]
            ast_app = ast_apps.get(app_id, {})
            module_name = str(app_def.get("module") or ast_app.get("module") or "")
            class_name = str(app_def.get("class_name") or ast_app.get("class_name") or "")
            bundle_id = str(app_def.get("package") or ast_app.get("bundle_id") or "")
            pinned_version = str(app_def.get("version") or ast_app.get("pinned_version") or "")
            app_name = str(app_def.get("name") or class_name)

            try:
                mod = importlib.import_module(module_name)
                cls = getattr(mod, class_name)
            except Exception as exc:
                mod = None
                cls = None
                import_exc = f"{type(exc).__name__}: {exc}"
            else:
                import_exc = ""

            session_inputs = {
                sf["name"]: "nl" if sf["name"] == "country" else "synthetic"
                for sf in (app_def.get("session_fields") or [])
                if sf.get("required")
            }

            for act_def in sorted(app_def.get("actions") or [], key=lambda a: a["id"]):
                aid = act_def["id"]
                ast_action = (ast_app.get("actions") or {}).get(aid, {})

                import_ok = False
                method_sig_text = "unresolved"
                param_types_parts: list[str] = []
                optional_parts: list[str] = []
                sig = inspect.Signature()
                hints: dict[str, Any] = {}
                bind_ok = False
                authorable = False
                compilable = False
                double_status = "skipped_import_failed"
                defects: list[str] = []
                unsupported_parts = [
                    "Requires macOS, Xcode, and WebDriverAgent (not executable on Windows host)"
                ]

                if cls is not None:
                    method = getattr(cls, aid, None)
                    raw_fn = getattr(method, "action_function", method)
                    if callable(raw_fn):
                        import_ok = True
                        sig = inspect.signature(raw_fn)
                        try:
                            hints = typing.get_type_hints(raw_fn)
                        except Exception as exc:
                            hints = {}
                            defects.append(f"get_type_hints failed: {type(exc).__name__}: {exc}")
                        method_sig_text = _format_method_signature(sig, hints)
                        for pname, param in sig.parameters.items():
                            if pname == "self":
                                continue
                            ann = hints.get(pname, param.annotation)
                            param_types_parts.append(f"{pname}:{_format_type_expr(ann)}")
                            if param.default is not inspect.Parameter.empty:
                                optional_parts.append(pname)
                    else:
                        defects.append(f"method '{aid}' missing or not callable on {class_name}")
                else:
                    defects.append(f"import failed: {import_exc}")

                # Construct synthetic required-only inputs for authoring/validation/compile/bind checks
                inputs: dict[str, str] = {}
                for f in act_def.get("fields") or []:
                    if f.get("required"):
                        fn = f["name"]
                        ann = hints.get(fn, sig.parameters[fn].annotation if fn in sig.parameters else "")
                        inputs[fn] = _synthetic_input_value(app_id, aid, f, ann)

                # UI / authoring check: presentation summaries, sentence spec, save/reopen JSON round-trip, validator
                summary_empty: dict[str, Any] | None = None
                author_ok_steps = True
                try:
                    summary_empty = action_catalog.build_node_instruction_summary(
                        app_def, act_def, {}, session_inputs
                    )
                    summary_filled = action_catalog.build_node_instruction_summary(
                        app_def, act_def, inputs, session_inputs, device_alias=synth_dev["alias"]
                    )
                    sentence_spec = action_catalog.build_action_sentence_spec(act_def)
                    if not summary_filled.get("detailed_instruction") or not sentence_spec.get("segments"):
                        author_ok_steps = False
                        defects.append("empty summary or sentence spec")
                except Exception as exc:
                    author_ok_steps = False
                    defects.append(f"presentation error: {type(exc).__name__}: {exc}")

                node = {
                    "id": f"n-{app_id}-{aid}",
                    "kind": "action",
                    "label": act_def["label"],
                    "app_id": app_id,
                    "action_id": aid,
                    "device_id": synth_dev["id"],
                    "inputs": inputs,
                    "session_inputs": session_inputs,
                    "assertions": {"check": "manual", "target": "", "expected": "Synthetic check"},
                }
                scn = {
                    "id": f"scn-{app_id}-{aid}",
                    "name": f"Synthetic {app_id} {aid}",
                    "seed": 42,
                    "nodes": [node],
                    "edges": [],
                }
                try:
                    saved = scenario_engine.save_scenario(scn)
                    reopened = scenario_engine.get_scenario(saved["id"])
                    roundtrip = json.loads(json.dumps(reopened))
                    if roundtrip["nodes"][0]["inputs"] != saved["nodes"][0]["inputs"]:
                        author_ok_steps = False
                        defects.append("JSON save/reopen round-trip altered inputs")
                except Exception as exc:
                    author_ok_steps = False
                    defects.append(f"save/reopen error: {type(exc).__name__}: {exc}")

                try:
                    vres = validator.validate_scenario(scn, require_live_devices=False)
                    if not vres.get("logical_valid"):
                        author_ok_steps = False
                        errs = (vres.get("layers") or {}).get("semantic", {}).get("errors", []) + (
                            vres.get("layers") or {}
                        ).get("configuration", {}).get("errors", [])
                        defects.append(f"validate_scenario logical_valid=false: {errs}")
                except Exception as exc:
                    author_ok_steps = False
                    defects.append(f"validate_scenario error: {type(exc).__name__}: {exc}")
                authorable = author_ok_steps

                # Compile check
                compiled_cfg: dict[str, Any] | None = None
                try:
                    compiled_cfg = compiler.compile_node_config(node, scn, device_map, 1)
                    bounds_err = action_runner._native_parameter_bounds_error(compiled_cfg)
                    if bounds_err:
                        defects.append(f"native bounds error: {bounds_err}")
                    else:
                        compilable = True
                except Exception as exc:
                    defects.append(f"compile_node_config error: {type(exc).__name__}: {exc}")

                # Real upstream signature bind + Enum coercion + runtime type check + inert double dispatch
                if import_ok and cls is not None and compiled_cfg is not None:
                    step = compiled_cfg["steps"][0]
                    try:
                        sess = dict(compiled_cfg.get("session") or {})
                        inspect.signature(cls).bind(
                            synth_dev["serial"], appium_server=compiled_cfg["appium"], **sess
                        )
                        action_runner._bind_action_signature(cls, step)
                        coerced_step = action_runner._coerce_enum_arguments(cls, step)
                        bind_ok = True
                    except Exception as exc:
                        bind_ok = False
                        double_status = "bind_failed"
                        defects.append(f"signature bind error: {type(exc).__name__}: {exc}")
                    else:
                        type_gaps: list[str] = []
                        for k, v in (coerced_step.get("arguments") or {}).items():
                            param = sig.parameters.get(k)
                            ann = hints.get(k, param.annotation if param is not None else None)
                            if _annotation_contains_type(ann, datetime) and v is not None and not isinstance(v, datetime):
                                type_gaps.append(f"{k}: got {type(v).__name__}, expected datetime")
                            enum_cls = _find_enum_type(ann)
                            if enum_cls is not None and v is not None and not isinstance(v, enum_cls):
                                type_gaps.append(f"{k}: got {type(v).__name__}, expected {enum_cls.__name__}")
                        d_status, d_err = _run_inert_double_dispatch(
                            action_runner, cls, aid, dict(coerced_step.get("arguments") or {}), tmp_path
                        )
                        if d_status != "ok_inert_double":
                            double_status = d_status
                            defects.append(d_err)
                        elif type_gaps:
                            double_status = "ok_with_type_gap"
                            defects.append(f"runtime type gap: {', '.join(type_gaps)}")
                        else:
                            double_status = "ok_inert_double"
                elif import_ok and compiled_cfg is None:
                    double_status = "bind_failed"

                # Collect contract/catalog/locale/device_note defects
                defects.extend(
                    _collect_defects_for_action(
                        action_catalog_mod=action_catalog,
                        action_runner_mod=action_runner,
                        app_id=app_id,
                        app_def=app_def,
                        act_def=act_def,
                        ast_action=ast_action,
                        hints=hints,
                        sig=sig,
                        cls=cls,
                        summary_empty=summary_empty,
                    )
                )

                cat_note = str(app_def.get("device_note") or "").strip()
                up_note = UPSTREAM_ACTION_DEVICE_NOTES.get((app_id, aid), "")
                note_parts: list[str] = []
                if cat_note:
                    note_parts.append(cat_note)
                if up_note:
                    note_parts.append(f"[upstream] {up_note}")
                if app_id in APP_LOCALE_NOTES:
                    note_parts.append(f"[locale] {APP_LOCALE_NOTES[app_id]}")
                device_note_text = _clean_text(" | ".join(note_parts))

                if cat_note:
                    unsupported_parts.append(cat_note)
                if up_note and "simulator" in up_note.lower():
                    unsupported_parts.append(up_note)
                if "TODO:" in (ast_action.get("docstring") or ""):
                    unsupported_parts.append("Upstream TODO: not yet verified on a physical device")

                consequential = CONSEQUENTIAL_ACTIONS[(app_id, aid)]
                prior_cli = PRIOR_OPERATOR_CLI_OBSERVATIONS.get((app_id, aid), "none")

                rows.append({
                    "app_id": app_id,
                    "app_name": _clean_text(app_name),
                    "bundle_id": _clean_text(bundle_id),
                    "class_name": _clean_text(class_name),
                    "module": _clean_text(module_name),
                    "pinned_version": _clean_text(pinned_version),
                    "action_id": aid,
                    "method_signature": method_sig_text,
                    "param_types": _clean_text("; ".join(param_types_parts)),
                    "optional_params": _clean_text("; ".join(optional_parts)),
                    "device_note": device_note_text,
                    "consequential_flag": _fmt_bool(consequential),
                    "import_ok": _fmt_bool(import_ok),
                    "authorable": _fmt_bool(authorable),
                    "compilable": _fmt_bool(compilable),
                    "signature_bind_ok": _fmt_bool(bind_ok),
                    "double_dispatch_status": double_status,
                    "physically_observed": "false",
                    "prior_operator_cli_observation": _clean_text(prior_cli),
                    "unsupported_reason": _clean_text("; ".join(unsupported_parts)),
                    "defect_detail": _clean_text("; ".join(dict.fromkeys(defects))),
                })

        # Denominator reconciliation
        reg_total = sum(
            len(ep.get("actions") or [])
            for row in reg_ios_apps.values()
            for ep in ((row.get("upstream_support") or {}).get("entrypoints") or {}).values()
        )
        reg_action_pairs = {
            (app_id, a["name"], a.get("declaration", ""))
            for app_id, row in reg_ios_apps.items()
            for ep in ((row.get("upstream_support") or {}).get("entrypoints") or {}).values()
            for a in (ep.get("actions") or [])
        }
        ast_total = sum(len(a["actions"]) for a in ast_apps.values())
        catalog_total = sum(len(v["actions"]) for v in ios_defs.values())
        summary = {
            "register_ios_apps": len(reg_ios_apps),
            "register_ios_actions_total": reg_total,
            "register_state_graph_actions": sum(1 for _, _, d in reg_action_pairs if d == "state_graph_action"),
            "register_public_methods": sum(1 for _, _, d in reg_action_pairs if d == "public_method"),
            "ast_ios_apps": len(ast_apps),
            "ast_at_action_count": ast_total,
            "ast_undecorated_public_methods": undecorated_methods,
            "action_catalog_ios_apps": len(ios_defs),
            "action_catalog_ios_actions": catalog_total,
            "csv_rows": len(rows),
            "presentation_audit_summary": pres_audit["summary"],
            "presentation_ambiguities_count": pres_audit["ambiguities_count"],
            "counts_by_double_dispatch_status": {
                st: sum(1 for r in rows if r["double_dispatch_status"] == st)
                for st in sorted({r["double_dispatch_status"] for r in rows})
            },
            "consequential_true": sum(1 for r in rows if r["consequential_flag"] == "true"),
            "consequential_false": sum(1 for r in rows if r["consequential_flag"] == "false"),
            "rows_with_defects": sum(1 for r in rows if r["defect_detail"] != "none"),
        }

    # Ensure deterministic row order by (app_id, action_id).
    rows.sort(key=lambda r: (r["app_id"], r["action_id"]))

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CSV_COLUMNS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)

    return rows, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate docs/bridge/IOS_ACTION_MATRIX.csv")
    parser.add_argument(
        "--research-root",
        type=Path,
        default=Path(os.environ.get("PUMA_RESEARCH_ROOT") or REPO_ROOT.parent),
        help="Path to read-only staged research root containing puma/ and docs/puma_app_capabilities.json",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "docs" / "bridge" / "IOS_ACTION_MATRIX.csv",
        help="Output CSV path",
    )
    parser.add_argument("--json-summary", action="store_true", help="Print reconciliation summary as JSON")
    args = parser.parse_args(argv)

    rows, summary = generate_matrix(args.research_root, args.output)
    if args.json_summary:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Wrote {len(rows)} rows to {args.output.relative_to(REPO_ROOT) if args.output.is_relative_to(REPO_ROOT) else args.output.name} "
            f"(register={summary['register_ios_apps']} apps/{summary['register_ios_actions_total']} declared: "
            f"{summary['register_state_graph_actions']} @action + {summary['register_public_methods']} public_method; "
            f"catalog={summary['action_catalog_ios_apps']} apps/{summary['action_catalog_ios_actions']} @action; "
            f"defects_rows={summary['rows_with_defects']})."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
