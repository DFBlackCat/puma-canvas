"""Shared source for generated PUMA action scripts."""

import argparse
import enum
import hashlib
import importlib
import inspect
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import typing
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree


class InterruptionError(RuntimeError):
    """Raised when an operator interruption policy, missing authorisation, or repeat-prompt guard halts execution."""

    def __init__(self, message: str, *, category: str = "unknown", title: str = "",
                 rule_id: str = "", rule_version: int = 1, matched_signals: list | None = None,
                 authorisation_required: bool = False):
        super().__init__(message)
        self.category = category
        self.title = title
        self.rule_id = rule_id
        self.rule_version = rule_version
        self.matched_signals = matched_signals or []
        self.authorisation_required = authorisation_required


class RunnerCancelledError(RuntimeError):
    """Raised cleanly when execution is cancelled before or during interruption handling."""


class RunnerUncertainOutcomeError(RuntimeError):
    """Raised when an attempted action encounters an error/interruption with uncertain side effects."""

    def __init__(self, message: str, *, execution_stage: str = "activity_attempted",
                 outcome_status: str = "uncertain_outcome"):
        super().__init__(message)
        self.execution_stage = execution_stage
        self.outcome_status = outcome_status


_SECRET_KEY_RE = re.compile(
    r"(?i)(password|passcode|cookie|secret|token|(^|_)pin($|_)|credential|api_key|private_key|auth|"
    r"xcode_?org_?id|xcode_?signing_?id|updated_?wda_?bundle_?id|development_?team|team_?id|signing_?identity)"
)
_SECRET_VALUE_RE = re.compile(
    r"(?i)(bearer\s+[A-Za-z0-9._\-]{8,}|token=[A-Za-z0-9._\-]{6,}|password=\S+|"
    r"(?:DEVELOPMENT_TEAM|team[_ -]?id|team|xcode[_ -]?org[_ -]?id|appium:xcodeOrgId|xcode[_ -]?signing[_ -]?id|appium:xcodeSigningId)\s*[:=]\s*['\"]?[^\s'\",;}\]]+)"
)
_SIGNING_IDENTITY_RE = re.compile(
    r"(?i)\b(?:Apple\s+(?:Development|Distribution)|iPhone\s+(?:Developer|Distribution))\s*:[^\r\n\"';]*(?:\([A-Z0-9]{10}\))?"
)
_IOS_MODERN_UDID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{8}-[0-9A-Fa-f]{16}(?![0-9A-Fa-f])")

ALLOWLISTED_DRIVER_LOCATION_METHODS = frozenset({
    "set_location",
    "reset_location",
    "start_route_with_points",
    "start_route_with_gpx",
    "start_route_with_queries",
    "update_route_speed",
    "is_route_finished",
    "wait_until_route_finished",
    "stop_route",
})

SIMULATED_LOCATION_ACTIONS = frozenset({
    "start_route",
    "stop_route",
    "set_location",
    "reset_location",
    "start_route_with_points",
    "start_route_with_gpx",
    "start_route_with_queries",
    "update_route_speed",
    "is_route_finished",
    "wait_until_route_finished",
})

DRIVER_LOCATION_APP_IDS = frozenset({"device_location", "ios_device_location"})
DEFAULT_MAX_ROUTE_WAIT_S = 600.0
_ROUTE_WAIT_POLL_INTERVAL_S = 0.25
_EMULATOR_RESET_CAVEAT = (
    "On Android emulators, reset_location stops the Appium mock location service "
    "but the emulator retains the last spoofed coordinates because it has no real GPS hardware."
)
_PLANNED_LOCATION_SOURCE_BY_ACTION = {
    "start_route": "openstreetmap_query",
    "start_route_with_queries": "openstreetmap_query",
    "start_route_with_points": "explicit_waypoints",
    "start_route_with_gpx": "gpx_file",
    "set_location": "explicit_coordinates",
    "reset_location": "location_reset",
    "update_route_speed": "route_speed_update",
    "is_route_finished": "route_status_query",
    "wait_until_route_finished": "route_status_query",
    "stop_route": "route_stop",
}

_DEFAULT_INTERRUPTION_POLICY = {
    "default_app": "dismiss",
    "notifications": "dismiss",
    "permissions": "stop",
    "whats_new": "dismiss",
    "onboarding": "dismiss",
    "updates": "dismiss",
    "consent": "stop",
    "payments": "stop",
    "account": "stop",
    "security": "stop",
    "session": "stop",
}

_SAFE_DISMISS_LABELS = ("Not now", "Don't allow", "Deny", "Cancel", "No thanks", "Skip", "Close", "Later", "Use without an account", "Got it")
_FORBIDDEN_GRANT_LABELS = {"allow", "grant", "turn on", "turn on notifications", "set as default", "yes", "ok", "accept", "continue", "agree", "allow all"}
_SENSITIVE_CATEGORIES = {"permissions", "consent", "payments", "session", "account", "security"}

_INTERRUPTION_RULES = [
    ("session", re.compile(r"(?i)(session expired|sign in required|verify it'?s you|log in again|two-factor|2fa)"), [], False),
    ("consent", re.compile(r"(?i)(choose your ad experience|pick your plan|personalised ads|privacy choices)"), [], False),
    ("permissions", re.compile(r"(?i)(allow .+ to access|while using the app|only this time)"), ["Don't allow", "Deny"], False),
    ("notifications", re.compile(r"(?i)(notifications help you stay safer|allow .+ to send you notifications|turn on notifications)"), ["Not now", "Don't allow", "Deny", "No thanks"], True),
    ("default_app", re.compile(r"(?i)(set .+ as your default|open all your links with built-in privacy|make .+ your default)"), ["Not now", "Cancel", "No thanks", "Skip"], True),
    ("whats_new", re.compile(r"(?i)(what'?s new|release notes)"), ["Close", "Not now", "Got it", "Skip"], True),
    ("updates", re.compile(r"(?i)(update available|new version available|app update)"), ["Not now", "Later", "Skip", "No thanks"], True),
]


def _redact_text(text: str) -> str:
    out = str(text or "")
    if not out:
        return out
    env_team = str(os.environ.get("PUMA_IOS_XCODE_ORG_ID") or "").strip()
    if len(env_team) >= 6:
        out = re.sub(re.escape(env_team), "[REDACTED_TEAM_ID]", out, flags=re.IGNORECASE)
    out = _SIGNING_IDENTITY_RE.sub("[REDACTED_SIGNING_ID]", out)
    out = _IOS_MODERN_UDID_RE.sub("<DEVICE_ID>", out)
    return _SECRET_VALUE_RE.sub("[REDACTED]", out)


def _redact_secrets(value):
    if isinstance(value, enum.Enum):
        return value.name
    if isinstance(value, dict):
        return {
            k: ("[REDACTED]" if _SECRET_KEY_RE.search(str(k)) else _redact_secrets(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_secrets(v) for v in value]
    if isinstance(value, str):
        return _redact_text(value)
    return value


def _extract_appium_error(err: Exception) -> str:
    parts = [getattr(err, "msg", "") or ""]
    text = str(err or "")
    for line in text.splitlines():
        low = line.lower()
        if any(tok in low for tok in ("webdriverexception", "original error", "socket hang up", "uiautomator2", "session not created", "stale element", "no such element", "timeout")):
            parts.append(line.strip())
    joined = " | ".join(p.strip() for p in parts if p and p.strip())
    return _redact_text(joined)[:800]


def _check_cancelled(output_dir: Path | None) -> None:
    if not output_dir:
        return
    for sentinel in (output_dir / ".cancel", output_dir.parent / ".cancel"):
        if sentinel.is_file():
            raise RunnerCancelledError("Execution cancelled by operator (sentinel detected).")


def _admit_activity(output, on_admitted=None):
    # The listener publishes the stop request under this same cross-process gate.
    # After admission, the activity is already in flight for reconciliation purposes.
    from device_ownership import runner_activity_gate
    with runner_activity_gate(output.parent):
        _check_cancelled(output)
        if on_admitted is not None:
            on_admitted()


def _matches_exploratory_installation(package, approved):
    active_section = re.split(
        r"(?m)^(?:Hidden system packages:|Disabled system packages:|Dexopt state:)",
        str(package or ""),
        maxsplit=1,
    )[0]
    version = re.search(r"(?m)^\s*versionName=(.+)$", active_section)
    build = re.search(r"(?m)^\s*versionCode=(\d+)", active_section)
    return bool(version and version.group(1).strip() == approved["version"] and (
        not approved["build"] or (build and build.group(1) == str(approved["build"]))
    ))


def _write_preflight_rejection(config, output_root, message, version="", *, observed_build=""):
    run_id = "WB-" + uuid4().hex[:12]
    output = output_root / run_id
    output.mkdir(parents=True)
    plat = str(config.get("platform") or "android").strip().lower()
    metadata = {
        "run_id": run_id, "app_package": config.get("package", ""), "app_id": config.get("id", ""),
        "platform": plat, "android_release": "",
        "started_utc": _now(), "observed_app_version": version,
        "observed_app_build": str(observed_build or "").strip(),
        "supported_version": config.get("version", ""),
        "commit": config.get("commit", ""), "version_mode": "preflight_blocked",
    }
    report = {"preflight": {
        "action": "Installation check", "status": "FAIL", "observation_code": message,
        "execution_stage": "pre_activity_not_started", "outcome_status": "pre_activity_not_started",
        "exception_message": message, "retry_eligible": False, "app_version": version,
    }}
    _write_report(output, metadata, report)
    logging.warning("%s", message)
    return 2


def _get_action_end_state(method):
    """Extract optional ``end_state`` captured in PUMA's @action decorator closure."""
    end_st = getattr(method, "end_state", None)
    if end_st is not None:
        return end_st
    try:
        return inspect.getclosurevars(method).nonlocals.get("end_state")
    except Exception:
        return None


def _run_verify_with(app, action_name: str, verify_with, arguments: dict) -> bool:
    """Execute PUMA verify_with contract safely without permitting duplicate action retry."""
    if not callable(verify_with):
        raise TypeError(f"'verify_with' must be a callable, instead is: {type(verify_with)}")
    sig = inspect.signature(verify_with)
    if "verify_with" in inspect.signature(getattr(app, action_name, lambda: None)).parameters:
        raise ValueError(f"Action '{action_name}' cannot declare a parameter named 'verify_with'.")
    before_state = getattr(app, "current_state", None)
    try:
        from puma.state_graph.utils import filter_arguments
        bound = filter_arguments(verify_with, app=app, **arguments)
        kw = bound.arguments
    except Exception:
        kw = {k: v for k, v in ({"app": app} | arguments).items() if k in sig.parameters}
    try:
        ok = verify_with(**kw)
    except Exception as exc:
        logging.warning("Verification '%s' failed with exception (no retry authorised): %s", getattr(verify_with, "__name__", verify_with), exc)
        return False
    if not isinstance(ok, bool):
        raise ValueError(f"result of 'verify_with' should be a bool, instead is: {type(ok)}, with value: {ok}")
    logging.info("Action '%s' verify_with returned %s", action_name, ok)
    if before_state is not None and hasattr(app, "go_to_state"):
        app.go_to_state(before_state, **arguments)
    return ok


def _harden_nested_actions(app, controller, output, ledger=None, *, check_owner=None) -> list[str]:
    """Wrap all @action-decorated methods on app so nested calls never trigger upstream bare except: retries."""
    if getattr(app, "_canvas_nested_hardened", False):
        return []
    hardened: list[str] = []
    cls = type(app)
    for attr in dir(cls):
        if attr.startswith("_"):
            continue
        cls_attr = getattr(cls, attr, None)
        raw_fn = getattr(cls_attr, "action_function", None)
        state_req = getattr(cls_attr, "action_state", None)
        if not callable(raw_fn) or state_req is None:
            continue
        end_st = _get_action_end_state(cls_attr)

        def _make_safe_bound(act_name=attr, fn=raw_fn, req=state_req, end_s=end_st):
            sig = inspect.signature(fn)

            def _safe_bound(*args, **kwargs):
                step_ctx = getattr(app, "_canvas_step_ctx", None) or {}
                eff_controller = step_ctx.get("controller", controller)
                eff_output = step_ctx.get("output", output)
                eff_ledger = step_ctx.get("ledger", ledger)
                eff_check_owner = step_ctx.get("check_owner", check_owner)
                verify_with = kwargs.pop("verify_with", None)
                if verify_with is not None and not callable(verify_with):
                    raise TypeError(f"'verify_with' must be a callable, instead is: {type(verify_with)}")
                if "verify_with" in sig.parameters:
                    raise ValueError(f"the action '{act_name}' can't contain a parameter named 'verify_with'")
                bound = sig.bind(app, *args, **kwargs)
                bound.apply_defaults()
                bound_args = dict(bound.arguments)
                bound_args.pop("self", None)
                prev_stage = getattr(app, "_current_exec_stage", "activity_attempted")
                _check_cancelled(eff_output)
                if eff_controller is not None:
                    eff_controller.inspect_and_handle(app, stage="pre_activity_navigation")
                if hasattr(app, "go_to_state"):
                    if eff_check_owner is not None: eff_check_owner()
                    app.go_to_state(req, **bound_args)
                _admit_activity(eff_output, eff_check_owner)
                app._current_exec_stage = "activity_attempted"
                try:
                    res = fn(app, *args, **kwargs)
                except (InterruptionError, RunnerCancelledError, RunnerUncertainOutcomeError):
                    raise
                except Exception as exc:
                    if type(exc).__name__ == "UncertainActionOutcomeError":
                        raise
                    if eff_ledger is not None:
                        eff_ledger.append("nested_action_retry_blocked", {
                            "action": act_name,
                            "error": f"{type(exc).__name__}: {_redact_text(str(exc))}",
                        })
                    raise RunnerUncertainOutcomeError(
                        f"Nested action '{act_name}' raised {type(exc).__name__}: {_redact_text(str(exc))} [blind retry blocked]",
                        execution_stage="activity_attempted",
                        outcome_status="uncertain_outcome",
                    ) from exc
                finally:
                    app._current_exec_stage = prev_stage
                if verify_with is not None:
                    _run_verify_with(app, act_name, verify_with, bound_args)
                if end_s is not None:
                    app.current_state = end_s
                return res

            _safe_bound.action_state = req
            _safe_bound.action_function = fn
            _safe_bound.end_state = end_s
            return _safe_bound

        setattr(app, attr, _make_safe_bound())
        hardened.append(attr)
    try:
        app._canvas_nested_hardened = True
    except Exception:
        pass
    return hardened


def _harden_puma_popups(app) -> list[str]:
    """Quarantine unconditional permission-granting handlers in both platform globals and app instances."""
    quarantined = []
    grant_re = re.compile(r"(?i)(permission_allow|permissioncontroller|@text=['\"]allow|@text=['\"]grant)")
    ios_grant_labels = frozenset({"allow while using app", "allow full access", "allow", "ok"})

    def _permission_grant_desc(handler) -> str | None:
        rec_xps = list(getattr(handler, "recognize_xpaths", None) or [])
        dis_xps = list(getattr(handler, "dismiss_xpaths", None) or [])
        click_btns = list(getattr(handler, "click_buttons", None) or [])
        joined = " ".join(str(v) for v in (rec_xps + dis_xps + click_btns))
        if grant_re.search(joined):
            return joined[:80]
        if any(str(btn).strip().casefold() in ios_grant_labels for btn in click_btns):
            return joined[:80]
        return None

    try:
        import puma.state_graph.popup_handler as ph
        for list_name in ("known_android_popups", "known_ios_popups"):
            lst = getattr(ph, list_name, None)
            if isinstance(lst, list):
                kept = []
                for h in lst:
                    matched = _permission_grant_desc(h)
                    if matched is not None:
                        quarantined.append(f"{list_name}:{matched}")
                    else:
                        kept.append(h)
                lst[:] = kept
    except Exception as exc:
        logging.debug("Quarantine popup scan skipped for app handlers: %s", exc)
    app_popups = getattr(app, "app_popups", None)
    if isinstance(app_popups, list):
        kept_app = []
        for h in app_popups:
            matched = _permission_grant_desc(h)
            if matched is not None:
                quarantined.append(f"app_popup:{matched}")
            else:
                kept_app.append(h)
        app_popups[:] = kept_app
    return quarantined


class _InterruptionController:
    """Reusable policy-controlled interruption handler backed by the versioned interruption registry."""

    def __init__(self, policy: dict | None, output_dir: Path | None = None, *, context: dict | None = None,
                 ledger=None, registry_rules: list | None = None, cancel_check=None):
        raw = policy if isinstance(policy, dict) else {}
        self.policy = dict(_DEFAULT_INTERRUPTION_POLICY)
        for cat, default_act in _DEFAULT_INTERRUPTION_POLICY.items():
            req = str(raw.get(cat) or default_act).strip().lower()
            if cat == "permissions" and req not in {"stop", "deny", "manual"}:
                req = "stop"
            elif cat in {"session", "consent", "payments", "account", "security"} and req not in {"stop", "manual"}:
                req = "stop"
            elif req not in {"dismiss", "deny", "stop", "manual"}:
                req = default_act
            self.policy[cat] = req
        self.seen_counts: dict[tuple[str, str], int] = {}
        self.step_events: list[dict] = []
        self.last_pending_interruption: dict | None = None
        self.output_dir = output_dir
        self.context = dict(context or {})
        self.ledger = ledger
        self.registry_rules = registry_rules
        self.cancel_check = cancel_check
        self._reg_mod = None
        try:
            import interruption_registry as _ir
            self._reg_mod = _ir
        except Exception:
            self._reg_mod = None

    def reset_step_events(self) -> list[dict]:
        self.step_events = []
        self.last_pending_interruption = None
        return self.step_events

    def _screen_texts(self, remote) -> tuple[str, dict]:
        xml = remote.page_source or ""
        nodes = []
        root = ElementTree.fromstring(xml)
        is_ios = self.context.get("platform", "android") == "ios"
        for el in root.iter():
            t = (el.get("text") or (el.get("label") if is_ios else "") or "").strip()
            d = (el.get("content-desc") or (el.get("name") if is_ios else "") or "").strip()
            rid = (el.get("resource-id") or "").strip()
            cls_name = (el.get("class") or el.tag or "").strip()
            clickable = el.get("clickable") == "true" or (is_ios and "Button" in el.tag)
            focused = el.get("focused") == "true" or (is_ios and el.get("hasKeyboardFocus") == "true")
            if t or d or rid or focused:
                nodes.append({"text": t, "desc": d, "rid": rid, "cls": cls_name, "clickable": clickable, "focused": focused})
        pkg = nodes[0]["rid"].split(":", 1)[0] if nodes and ":" in nodes[0].get("rid", "") else ""
        try:
            cur_pkg = str(getattr(remote, "current_package", "") or pkg) if not is_ios else str(self.context.get("app_package") or "")
            cur_act = str(getattr(remote, "current_activity", "") or "") if not is_ios else ""
        except Exception:
            cur_pkg, cur_act = pkg, ""
        combined = "\n".join(filter(None, [n["text"] or n["desc"] for n in nodes]))
        return xml, {"package": cur_pkg or pkg, "activity": cur_act, "nodes": nodes, "combined_text": combined}

    def _find_safe_button(self, remote, candidates: list[str]) -> tuple[str, str]:
        for label in candidates:
            if label.lower() in _FORBIDDEN_GRANT_LABELS:
                continue
            if label.startswith("//"):
                els = remote.find_elements("xpath", label)
                if els:
                    return label, label
                continue
            if label not in _SAFE_DISMISS_LABELS:
                continue
            xp = f"//*[@text={json.dumps(label)} or @content-desc={json.dumps(label)}]"
            els = remote.find_elements("xpath", xp)
            if els:
                return label, xp
        return "", ""

    def check_unexpected_keyboard(self, app, *, editor_open: bool = False) -> dict | None:
        """Close soft keyboard only if it cannot accidentally submit or interrupt an active input."""
        if self.context.get("platform", "android") != "android":
            return None
        drv = getattr(app, "driver", None)
        if drv is None or not hasattr(drv, "is_keyboard_shown"):
            return None
        try:
            if not drv.is_keyboard_shown():
                return None
        except Exception:
            return None
        if hasattr(drv, "safe_dismiss_unexpected_keyboard"):
            res = drv.safe_dismiss_unexpected_keyboard(editor_open=editor_open)
        else:
            # Compatibility fallback for archived commits lacking safe_dismiss_unexpected_keyboard
            remote = _remote(app)
            active_input = editor_open
            try:
                _, snap = self._screen_texts(remote)
                for n in snap["nodes"]:
                    if n.get("focused") and ("edittext" in n.get("cls", "").lower() or "search" in n.get("rid", "").lower() or "address" in n.get("rid", "").lower()):
                        active_input = True
                        break
            except Exception as exc:
                logging.debug("Active-input XML check skipped during keyboard guard: %s", exc)
            if active_input:
                res = {"keyboard_was_shown": True, "action": "skipped_active_input", "reason": "Focused input detected; keyboard kept."}
            else:
                closed = bool(drv.close_keyboard(timeout=3))
                res = {"keyboard_was_shown": True, "action": "hidden" if closed else "failed", "reason": "Dismissed unexpected keyboard safely."}
        ev = {
            "category": "keyboard", "title": "Soft keyboard shown", "policy": "safe_keyboard_check",
            "action_taken": res["action"], "reason": res["reason"], "repeat_count": 1,
            "state_changed": res["action"] == "hidden", "utc": _now(),
        }
        self.step_events.append(ev)
        if self.ledger:
            self.ledger.append("keyboard_check", ev)
        return ev

    def inspect_and_handle(self, app, *, stage: str = "unknown") -> bool:
        """Inspect live screen against registry & policy; return True on safe dismissal, raise InterruptionError if blocked."""
        _check_cancelled(self.output_dir)
        if callable(self.cancel_check):
            self.cancel_check()
        try:
            remote = _remote(app)
            before_xml, snap = self._screen_texts(remote)
        except Exception:
            return False

        before_hash = hashlib.sha256(before_xml.encode("utf-8", errors="replace")).hexdigest()
        matched_info = None
        if self._reg_mod is not None:
            reg_res = self._reg_mod.evaluate_screen_rules(
                snap, self.context, self.policy, extra_rules=self.registry_rules,
            )
            if reg_res.get("matched") and reg_res.get("winner"):
                w = reg_res["winner"]
                rule = w["rule"]
                matched_info = {
                    "category": w["category"],
                    "title": w["matched_title"],
                    "rule_id": w["rule_id"],
                    "rule_version": w["rule_version"],
                    "registry_version": w["registry_version"],
                    "trust_level": w["trust_level"],
                    "matched_signals": w["matched_signals"],
                    "effective_action": w["effective_action"],
                    "blocked_reason": w["blocked_reason"],
                    "authorisation_ref": w.get("authorisation_ref", ""),
                    "selectors": list((rule.get("resolution") or {}).get("selectors") or []),
                    "allow_back": bool((rule.get("resolution") or {}).get("allow_back", False)),
                    "conflict_candidates": reg_res.get("candidates", []),
                }

        if matched_info is None and snap["package"] == self.context.get("package"):
            logged_out = {
                "com.whatsapp": "Agree and continue",
                "com.whatsapp.w4b": "Agree and continue",
                "org.telegram.messenger": "Start Messaging",
            }.get(snap["package"])
            if logged_out and any(
                n.get("text", "").casefold() == logged_out.casefold() for n in snap["nodes"]
            ):
                matched_info = {
                    "category": "session", "title": logged_out,
                    "rule_id": "builtin-signed-out", "rule_version": 1,
                    "registry_version": 0, "trust_level": "builtin",
                    "matched_signals": [f"package:{snap['package']}", f"text:{logged_out}"],
                    "effective_action": "stop", "blocked_reason": "Sign in to the configured test account.",
                    "selectors": [], "allow_back": False,
                }

        if matched_info is None:
            combined = snap["combined_text"]
            pkg = snap["package"]
            for cat, pattern, buttons, allow_back in _INTERRUPTION_RULES:
                m = pattern.search(combined)
                if not m and cat == "permissions" and "permissioncontroller" in pkg:
                    m = re.search(r"(?i)(allow|access)", combined)
                if m:
                    matched_info = {
                        "category": cat, "title": m.group(0)[:120],
                        "rule_id": f"fallback-{cat}", "rule_version": 1, "registry_version": 0,
                        "trust_level": "builtin",
                        "matched_signals": [f"package:{pkg}"] if pkg else [] + [f"text:{m.group(0)[:60]}"],
                        "effective_action": self.policy.get(cat, "stop"),
                        "blocked_reason": "", "authorisation_ref": "",
                        "selectors": buttons, "allow_back": allow_back, "conflict_candidates": [],
                    }
                    break

        if not matched_info:
            return False

        cat = matched_info["category"]
        title = matched_info["title"]
        act = matched_info["effective_action"]
        key = (cat, title.casefold())
        self.seen_counts[key] = self.seen_counts.get(key, 0) + 1
        repeat_count = self.seen_counts[key]

        base_ev = {
            "stage": stage, "category": cat, "title": title,
            "rule_id": matched_info["rule_id"], "rule_version": matched_info["rule_version"],
            "registry_version": matched_info["registry_version"], "trust_level": matched_info["trust_level"],
            "matched_signals": matched_info["matched_signals"], "policy": act,
            "authorisation_ref": matched_info["authorisation_ref"],
            "package": snap["package"], "before_xml_sha256": before_hash,
            "conflict_candidates": matched_info["conflict_candidates"], "repeat_count": repeat_count, "utc": _now(),
        }

        if self.ledger:
            self.ledger.append("interruption_detected", base_ev)

        if repeat_count > 2:
            ev = {**base_ev, "action_taken": "abort_repeat_loop", "state_changed": False}
            self.step_events.append(ev)
            self.last_pending_interruption = {**ev, "ui_hierarchy_xml": before_xml[:12000], "reason": f"Repeat loop ({repeat_count} hits)"}
            if self.ledger:
                self.ledger.append("intervention_aborted", ev)
            logging.error("Interruption loop detected: %s", json.dumps(ev))
            raise InterruptionError(
                f"Interruption loop aborted after {repeat_count} occurrences of {cat} prompt: '{title}'.",
                category=cat, title=title, rule_id=matched_info["rule_id"],
                rule_version=matched_info["rule_version"], matched_signals=matched_info["matched_signals"],
            )

        if matched_info["blocked_reason"] or act in {"stop", "manual"}:
            reason_msg = matched_info["blocked_reason"] or f"Interruption '{title}' ({cat}) halted under policy '{act}'."
            ev = {**base_ev, "action_taken": f"abort_{act}", "state_changed": False, "reason": reason_msg}
            self.step_events.append(ev)
            self.last_pending_interruption = {**ev, "ui_hierarchy_xml": before_xml[:12000], "reason": reason_msg}
            if self.ledger:
                self.ledger.append("authorisation_or_policy_stop", ev)
            logging.warning("Interruption stopped by policy/gate: %s", json.dumps(ev))
            raise InterruptionError(
                reason_msg,
                category=cat, title=title, rule_id=matched_info["rule_id"],
                rule_version=matched_info["rule_version"], matched_signals=matched_info["matched_signals"],
                authorisation_required=(cat in _SENSITIVE_CATEGORIES or "untrusted" in reason_msg.lower()),
            )

        _check_cancelled(self.output_dir)
        btn_label, btn_xp = self._find_safe_button(remote, matched_info["selectors"])
        action_taken = "none"
        if btn_xp:
            remote.find_element("xpath", btn_xp).click()
            action_taken = f"clicked:{btn_label}"
        elif matched_info["allow_back"] and cat not in _SENSITIVE_CATEGORIES and self.context.get("platform", "android") == "android":
            app.driver.back()
            action_taken = "pressed_back"
        else:
            reason_msg = f"Interruption '{title}' ({cat}) could not be safely dismissed without granting permissions/consent."
            ev = {**base_ev, "action_taken": "abort_no_safe_dismiss", "state_changed": False, "reason": reason_msg}
            self.step_events.append(ev)
            self.last_pending_interruption = {**ev, "ui_hierarchy_xml": before_xml[:12000], "reason": reason_msg}
            if self.ledger:
                self.ledger.append("intervention_aborted", ev)
            raise InterruptionError(
                reason_msg, category=cat, title=title, rule_id=matched_info["rule_id"],
                rule_version=matched_info["rule_version"], matched_signals=matched_info["matched_signals"],
                authorisation_required=True,
            )

        time.sleep(0.35)
        _check_cancelled(self.output_dir)
        try:
            after_xml = remote.page_source or ""
        except Exception:
            after_xml = ""
        after_hash = hashlib.sha256(after_xml.encode("utf-8", errors="replace")).hexdigest() if after_xml else ""
        state_changed = bool(after_hash and after_hash != before_hash)
        ev = {**base_ev, "action_taken": action_taken, "after_xml_sha256": after_hash, "state_changed": state_changed}
        self.step_events.append(ev)
        if self.ledger:
            self.ledger.append("intervention_applied", ev)
        logging.info("Interruption handled: %s", json.dumps(ev))
        return True


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _remote(app):
    driver = app.driver
    return getattr(driver, "driver", driver)


def _outcome(step, result):
    check = step["check"]
    if check == "manual":
        if result is False:
            if step.get("action") in {"is_route_finished", "wait_until_route_finished"}:
                return (
                    "INCONCLUSIVE",
                    "The action returned false (route is still active or wait timed out).",
                )
            return "FAIL", "The action returned false."
        return "INCONCLUSIVE", "The action returned. The expected result needs operator review."
    if check in {"true", "false"}:
        verified = result is (check == "true")
    else:
        observed = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        verified = step["target"] in observed if check == "contains" else step["target"] == observed
    return (
        ("PASS", "The selected return-value check matched.")
        if verified else ("FAIL", "The selected return-value check did not match.")
    )


def _write_json(path, payload):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=_json_default), encoding="utf-8")
    pending.replace(path)


def _json_default(value):
    if isinstance(value, enum.Enum):
        return value.name
    return str(value)


def _write_report(output, metadata, scenarios):
    _write_json(output / "results.json", {"metadata": metadata, "scenarios": scenarios})


def _write_heartbeat(output, index, total, label):
    _write_json(output / "heartbeat.json", {
        "step_index": index, "step_count": total, "current_action": label, "heartbeat_utc": _now(),
    })


def _enum_class_from_annotation(annotation, target_fn):
    """Resolve an Enum subclass from a type hint, handling Optional/Union and forward references."""
    if isinstance(annotation, type) and issubclass(annotation, enum.Enum):
        return annotation
    for arg in getattr(annotation, "__args__", ()):
        if isinstance(arg, type) and issubclass(arg, enum.Enum):
            return arg
    if isinstance(annotation, str):
        token = annotation.strip()
        for wrapper in ("typing.Optional[", "Optional[", "typing.Union[", "Union["):
            if token.startswith(wrapper) and token.endswith("]"):
                token = token[len(wrapper):-1]
        token = token.replace("None | ", "").replace(" | None", "")
        token = token.split(",")[0].strip().split(".")[-1]
        candidate = (getattr(target_fn, "__globals__", {}) or {}).get(token)
        if isinstance(candidate, type) and issubclass(candidate, enum.Enum):
            return candidate
    return None


def _coerce_enum_value(enum_cls, value):
    text = str(value).strip()
    name = text.split(".")[-1]
    if name in enum_cls.__members__:
        return enum_cls[name]
    name_cf = name.casefold()
    for member_name, member in enum_cls.__members__.items():
        if member_name.casefold() == name_cf:
            return member
    try:
        return enum_cls(text)
    except ValueError:
        allowed = ", ".join(enum_cls.__members__)
        raise ValueError(f"Invalid value '{value}' for {enum_cls.__name__}. Choose one of: {allowed}.") from None


def _is_datetime_annotation(annotation) -> bool:
    """Return True if a type hint declares datetime (including Optional/Union or forward ref)."""
    if annotation is datetime:
        return True
    for arg in getattr(annotation, "__args__", ()):
        if _is_datetime_annotation(arg):
            return True
    if isinstance(annotation, str):
        token = annotation.strip()
        for wrapper in ("typing.Optional[", "Optional[", "typing.Union[", "Union["):
            if token.startswith(wrapper) and token.endswith("]"):
                token = token[len(wrapper):-1]
        token = token.replace("None | ", "").replace(" | None", "")
        parts = [part.strip().split(".")[-1] for part in token.split(",")]
        return "datetime" in parts
    return False


def _parse_iso_datetime(value: str) -> datetime:
    text = str(value).strip()
    if not text:
        raise ValueError("Invalid ISO-8601 date/time: value is empty.")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text = f"{text}T00:00:00"
    elif text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"Invalid ISO-8601 date/time '{value}'. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS (optional Z or offset)."
        ) from None


def _is_driver_capability(config) -> bool:
    """Return True when config targets a shared PumaDriver capability rather than an app package."""
    if not isinstance(config, dict):
        return False
    return bool(
        config.get("driver_capability") is True
        or str(config.get("id") or "") in DRIVER_LOCATION_APP_IDS
    )


def _is_simulated_location_step(config, step) -> bool:
    if not isinstance(step, dict):
        return False
    app_id = str((config or {}).get("id") or "")
    action = str(step.get("action") or "")
    return app_id in DRIVER_LOCATION_APP_IDS or action in SIMULATED_LOCATION_ACTIONS


def _location_planned_source(action: str) -> str:
    return _PLANNED_LOCATION_SOURCE_BY_ACTION.get(str(action or ""), "driver_location_capability")


def _is_finite_number(value) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)


def _validate_waypoint(item) -> str:
    """Validate one waypoint entry for start_route_with_points; return error string or ''."""
    if isinstance(item, dict):
        if "latitude" not in item or "longitude" not in item:
            return "Each waypoint must include latitude and longitude."
        lat = item.get("latitude")
        lon = item.get("longitude")
        alt = item.get("altitude")
        if not _is_finite_number(lat) or not (-90.0 <= float(lat) <= 90.0):
            return "Waypoint latitude must be a finite number between -90 and 90."
        if not _is_finite_number(lon) or not (-180.0 <= float(lon) <= 180.0):
            return "Waypoint longitude must be a finite number between -180 and 180."
        if alt is not None and not _is_finite_number(alt):
            return "Waypoint altitude must be a finite number when provided."
        return ""
    if isinstance(item, (list, tuple)) and len(item) in (2, 3):
        lat, lon = item[0], item[1]
        alt = item[2] if len(item) == 3 else None
        if not _is_finite_number(lat) or not (-90.0 <= float(lat) <= 90.0):
            return "Waypoint latitude must be a finite number between -90 and 90."
        if not _is_finite_number(lon) or not (-180.0 <= float(lon) <= 180.0):
            return "Waypoint longitude must be a finite number between -180 and 180."
        if alt is not None and not _is_finite_number(alt):
            return "Waypoint altitude must be a finite number when provided."
        return ""
    return "Each waypoint must be a {latitude, longitude, altitude?} object or a 2- or 3-element coordinate list."


def _parse_gpx_points(gpx_file: str):
    """Parse a GPX file with pinned puma.utils.route_simulator.read_gpx."""
    from puma.utils.route_simulator import read_gpx
    return read_gpx(str(gpx_file))


def _validate_gpx_parse_if_exists(gpx_file: str) -> str:
    """Validate GPX parse when the file already exists locally (without blocking offline paths)."""
    p = Path(gpx_file)
    try:
        exists = p.is_file()
    except OSError:
        return ""
    if not exists:
        return ""
    try:
        points = _parse_gpx_points(str(p))
    except ImportError:
        return ""
    except Exception as exc:
        return f"Could not parse GPX file '{p.name}': {type(exc).__name__}: {_redact_text(str(exc))[:180]}"
    if not points:
        return f"GPX file '{p.name}' contains no track points."
    return ""


_GPX_MAX_BYTES = 16 * 1024 * 1024


def _validate_live_gpx_file(gpx_file: str, *, base_dir: Path | None = None) -> str:
    """Validate GPX path safety, symlink containment, size ceiling, existence, and parseability right before live execution."""
    if not isinstance(gpx_file, str) or not gpx_file.strip():
        return "Provide a non-empty .gpx file path."
    raw = gpx_file.strip()
    if not raw.lower().endswith(".gpx"):
        return "GPX route file must end with '.gpx'."
    parts = re.split(r"[\\/]+", raw)
    if ".." in parts:
        return "GPX route path must not contain parent-directory traversal ('..')."
    p = Path(raw)
    if os.path.islink(p):
        try:
            target = p.resolve(strict=True)
        except OSError:
            return f"GPX route symlink could not be resolved: {_redact_text(raw)[:200]}"
        if not target.name.lower().endswith(".gpx"):
            return "GPX route symlink target must end with '.gpx'."
        gpx_root_env = str(os.environ.get("PUMA_GPX_ROOT") or "").strip()
        allowed_root = (base_dir or (Path(gpx_root_env) if gpx_root_env else p.parent)).resolve()
        try:
            target.relative_to(allowed_root)
        except ValueError:
            return "GPX route symlink target escapes the allowed GPX directory."
        p = target
    else:
        gpx_root_env = str(os.environ.get("PUMA_GPX_ROOT") or "").strip()
        eff_root = base_dir or (Path(gpx_root_env) if gpx_root_env else None)
        if eff_root is not None:
            try:
                p.resolve().relative_to(eff_root.resolve())
            except ValueError:
                return "GPX route file path escapes the allowed GPX directory."
    if not p.exists():
        return f"GPX route file was not found: {_redact_text(raw)[:200]}"
    if not p.is_file():
        return f"GPX route path is not a regular file: {_redact_text(raw)[:200]}"
    try:
        file_size = p.stat().st_size
    except OSError as exc:
        return f"Could not inspect GPX file '{p.name}': {type(exc).__name__}"
    if file_size > _GPX_MAX_BYTES:
        return f"GPX file '{p.name}' exceeds the 16 MiB size ceiling."
    try:
        points = _parse_gpx_points(str(p))
    except Exception as exc:
        return f"Could not parse GPX file '{p.name}': {type(exc).__name__}: {_redact_text(str(exc))[:180]}"
    if not points:
        return f"GPX file '{p.name}' contains no track points."
    return ""


def _to_geopy_point(item):
    """Convert a validated waypoint dict/list/tuple into a geopy.Point(lat, lon, alt)."""
    if hasattr(item, "latitude") and hasattr(item, "longitude"):
        return item
    from geopy import Point
    if isinstance(item, dict):
        lat = float(item["latitude"])
        lon = float(item["longitude"])
        raw_alt = item.get("altitude")
    else:
        lat = float(item[0])
        lon = float(item[1])
        raw_alt = item[2] if len(item) == 3 else None
    alt = float(raw_alt) if raw_alt is not None else 0.0
    return Point(lat, lon, alt)


class _DriverCapabilityApp:
    """Thin allowlisted adapter exposing only approved PumaDriver location/route methods."""

    def __init__(self, driver) -> None:
        self.driver = driver
        self.states: list = []
        self.app_popups: list = []
        self.gtl_logger = getattr(driver, "gtl_logger", logging.getLogger("action_runner.driver"))
        for method_name in ALLOWLISTED_DRIVER_LOCATION_METHODS:
            if hasattr(driver, method_name):
                setattr(self, method_name, self._make_proxy(method_name))

    def _make_proxy(self, method_name: str):
        if method_name not in ALLOWLISTED_DRIVER_LOCATION_METHODS:
            raise PermissionError(f"Driver method '{method_name}' is not allowlisted.")

        def _call(*args, **kwargs):
            fn = getattr(self.driver, method_name)
            return fn(*args, **kwargs)

        return _call


def _instantiate_driver_capability(cls, device: str, config: dict, session: dict):
    """Instantiate a PumaDriver (AndroidPumaDriver/IOSPumaDriver) for driver_capability configs."""
    platform_name = str(config.get("platform") or "android").strip().lower()
    if isinstance(cls, _DriverCapabilityApp):
        return cls
    # Allow tests to pass an already-constructed driver factory or a PumaDriver subclass/class.
    sig = inspect.signature(cls)
    params = sig.parameters
    kwargs = dict(session)
    if "appium_server" in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        kwargs.setdefault("appium_server", config["appium"])
    if "platform" in params:
        try:
            from puma.state_graph.puma_driver import Platform
            kwargs.setdefault("platform", Platform.IOS if platform_name == "ios" else Platform.ANDROID)
        except Exception:
            kwargs.setdefault("platform", "iOS" if platform_name == "ios" else "Android")
    if "app_package" in params:
        drv = cls(udid=device, app_package="", **kwargs)
    elif "udid" in params:
        drv = cls(udid=device, **kwargs)
    else:
        drv = cls(device, **kwargs)
    if hasattr(drv, "driver") and all(not hasattr(drv, m) for m in ("set_location", "reset_location")):
        return drv
    return _DriverCapabilityApp(drv)


def _cancel_aware_wait_until_route_finished(
    driver,
    *,
    timeout: float | None = None,
    max_cap_s: float = DEFAULT_MAX_ROUTE_WAIT_S,
    output_dir: Path | None = None,
    cancel_check=None,
) -> bool:
    """Poll driver.is_route_finished() with cancellation checks and a bounded wait cap."""
    eff_cap = max(0.01, float(max_cap_s)) if max_cap_s is not None else DEFAULT_MAX_ROUTE_WAIT_S
    if timeout is None:
        deadline = time.monotonic() + eff_cap
    else:
        deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        _check_cancelled(output_dir)
        if callable(cancel_check):
            cancel_check()
        if bool(driver.is_route_finished()):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(_ROUTE_WAIT_POLL_INTERVAL_S, remaining))


def _coerce_driver_arguments(config, cls, step):
    """Coerce geopy.Point waypoints and ISO-8601 datetimes for driver and iOS calendar/reminders actions."""
    if not isinstance(step, dict) or step.get("kind") == "manual_checkpoint" or step.get("action") == "manual_checkpoint":
        return step
    app_id = str((config or {}).get("id") or "")
    action = str(step.get("action") or "")
    arguments = dict(step.get("arguments") or {})
    changed = False
    if (_is_driver_capability(config) or app_id in DRIVER_LOCATION_APP_IDS) and action == "start_route_with_points":
        raw_pts = arguments.get("points")
        if isinstance(raw_pts, list):
            arguments["points"] = [_to_geopy_point(pt) for pt in raw_pts]
            changed = True
    if app_id in {"ios_calendar", "ios_reminders"}:
        for dt_key in ("start", "end", "due", "date"):
            if dt_key in arguments and isinstance(arguments[dt_key], str):
                arguments[dt_key] = _parse_iso_datetime(arguments[dt_key])
                changed = True
    if changed:
        step = dict(step)
        step["arguments"] = arguments
    return step


def _coerce_enum_arguments(cls, step):
    """Coerce string arguments into Enum members or datetimes declared by the target action signature."""
    if step.get("kind") == "manual_checkpoint" or step.get("action") == "manual_checkpoint":
        return step
    try:
        method = getattr(cls, step["action"])
    except (AttributeError, KeyError, TypeError):
        return step
    target_fn = getattr(method, "action_function", method)
    try:
        sig = inspect.signature(target_fn)
    except (TypeError, ValueError):
        return step
    try:
        hints = typing.get_type_hints(target_fn)
    except Exception:
        hints = {}
    arguments = dict(step.get("arguments") or {})
    changed = False
    for name, value in list(arguments.items()):
        if not isinstance(value, str):
            continue
        param = sig.parameters.get(name)
        if param is None:
            continue
        annotation = hints.get(name, param.annotation)
        if _is_datetime_annotation(annotation):
            arguments[name] = _parse_iso_datetime(value)
            changed = True
            continue
        enum_cls = _enum_class_from_annotation(annotation, target_fn)
        if enum_cls is None and isinstance(param.default, enum.Enum):
            enum_cls = type(param.default)
        if enum_cls is None:
            continue
        arguments[name] = _coerce_enum_value(enum_cls, value)
        changed = True
    if changed:
        step = dict(step)
        step["arguments"] = arguments
    return step


def _bind_action_signature(cls, step, *, config=None):
    if step.get("kind") == "manual_checkpoint" or step.get("action") == "manual_checkpoint":
        return
    if _is_driver_capability(config) and step.get("action") not in ALLOWLISTED_DRIVER_LOCATION_METHODS:
        raise PermissionError(f"Driver capability action '{step.get('action')}' is not allowlisted.")
    method = getattr(cls, step["action"])
    # Unwrap @action decorator if present because PUMA's wrapper does not preserve __wrapped__.
    target_fn = getattr(method, "action_function", method)
    bound_step = _coerce_enum_arguments(cls, step)
    bound_step = _coerce_driver_arguments(config, cls, bound_step)
    inspect.signature(target_fn).bind(None, **bound_step["arguments"])


def _observe_app_states(app) -> tuple[list[str], str]:
    """Observe active PUMA StateGraph states and foreground package safely."""
    states_matched: list[str] = []
    fg_pkg = ""
    try:
        fg_pkg = str(getattr(_remote(app), "current_package", "") or "")
    except Exception as exc:
        logging.debug("Foreground package read skipped during failure snapshot: %s", exc)
    try:
        for st in (getattr(app, "states", None) or []):
            if st.validate(app.driver):
                states_matched.append(str(getattr(st, "id", st)))
    except Exception as exc:
        logging.debug("State validation snapshot aborted during failure inspection: %s", exc)
    return states_matched, fg_pkg


def _read_only_discord_session(config: dict, session: dict) -> dict:
    if config["id"] != "discord":
        return session
    from action_catalog import DISCORD_PEER_FREE
    if not config["steps"] or any(step["action"] not in DISCORD_PEER_FREE for step in config["steps"]):
        return session
    # The pinned constructor requires a distinct pair even for reads.
    # These unused values cannot authorize a peer operation.
    adapted = {
        "own_display": "Canvas read-only", "own_username": "canvas_read_only",
        **session, "peer_display": "Canvas unused peer", "peer_username": "canvas_unused_peer",
        "writes_authorized": False,
    }
    if adapted["own_username"] == adapted["peer_username"]:
        adapted["peer_username"] += "_unused"
    return adapted


_PROTECTED_AVD_NAMES_FOLDED = frozenset({"medium_phone_api_35"})
_AVD_IDENTITY_KEYS = (
    "avd_name",
    "disposable_avd_name",
    "target_avd",
    "emulator_avd_name",
    "virtual_avd_name",
    "avd_id",
    "avd",
)


def _iter_avd_identity_values(config: dict) -> list[tuple[str, str]]:
    """Collect AVD identity strings from top-level and nested config mappings."""
    found: list[tuple[str, str]] = []
    if not isinstance(config, dict):
        return found
    for key in _AVD_IDENTITY_KEYS:
        val = config.get(key)
        if isinstance(val, str) and val.strip():
            found.append((key, val.strip()))
    for nested_key in ("device", "virtual_environment", "emulator"):
        nested = config.get(nested_key)
        if isinstance(nested, dict):
            for key in _AVD_IDENTITY_KEYS:
                val = nested.get(key)
                if isinstance(val, str) and val.strip():
                    found.append((f"{nested_key}.{key}", val.strip()))
    return found


def validate_disposable_emulator_route(config: dict, device: str) -> dict:
    """Validate explicit, audited disposable-emulator execution guards.

    Enforces:
    - Mutual exclusion with ``normal_bench_sha256`` and ``direct_local_run``.
    - Device serial must start with ``emulator-`` (rejects physical USB serials).
    - Refuses protected host AVD ``Medium_Phone_API_35`` across AVD identity fields.
    - Requires ``disposable_emulator_authorised is True`` or
      ``device_environment == "virtual"``.
    """
    if config.get("normal_bench_sha256") or config.get("direct_local_run") is True:
        raise PermissionError(
            "Cannot combine disposable emulator route with normal_bench_sha256 or direct_local_run."
        )
    serial = str(device or "").strip()
    if not serial.startswith("emulator-"):
        raise PermissionError(
            "Disposable emulator route requires an 'emulator-' serial; physical or non-emulator targets are refused."
        )
    avd_entries = _iter_avd_identity_values(config)
    resolved_avd_name = ""
    for field_name, value in avd_entries:
        folded = value.casefold()
        if folded in _PROTECTED_AVD_NAMES_FOLDED or any(
            prot in folded for prot in _PROTECTED_AVD_NAMES_FOLDED
        ):
            raise PermissionError(
                f"Refused protected AVD identity in '{field_name}': '{value}'. "
                "Medium_Phone_API_35 may never be targeted by the disposable emulator route."
            )
        if not resolved_avd_name:
            resolved_avd_name = value
    explicitly_authorised = config.get("disposable_emulator_authorised") is True
    virtual_env = str(config.get("device_environment") or "").strip().casefold() == "virtual"
    if not (explicitly_authorised or virtual_env):
        raise PermissionError(
            "Disposable emulator route requires explicit disposable_emulator_authorised=True "
            "or device_environment='virtual'."
        )
    return {
        "execution_route": "disposable_emulator",
        "device_environment": "virtual",
        "execution_method": "puma_behavioural",
        "avd_name": resolved_avd_name,
    }


def _persistent_appium_options(config: dict, *, owned_dispatch: bool) -> dict:
    """Resolve optional persistent Appium reuse configuration for non-owned runs."""
    if owned_dispatch:
        return {"enabled": False}
    raw_setting = config.get("persistent_appium_session")
    cfg_dict = raw_setting if isinstance(raw_setting, dict) else {}
    ext_sid = str(config.get("reusable_session_id") or cfg_dict.get("session_id") or "").strip()
    ext_endpoint = str(
        config.get("reusable_session_endpoint")
        or cfg_dict.get("server_url")
        or config.get("appium")
        or ""
    ).strip()
    enabled = (
        raw_setting is True
        or (isinstance(raw_setting, dict) and bool(raw_setting.get("enabled", True)))
        or bool(ext_sid)
        or bool(config.get("reusable_session_endpoint"))
    )
    if not enabled:
        return {"enabled": False}
    return {
        "enabled": True,
        "server_url": ext_endpoint,
        "external_session_id": ext_sid or None,
        "wait_for_idle_timeout_ms": cfg_dict.get("wait_for_idle_timeout_ms"),
        "timeouts": cfg_dict.get("timeouts"),
        "settings": cfg_dict.get("settings"),
        "reservation_owner": str(
            cfg_dict.get("reservation_owner")
            or config.get("reservation_owner")
            or config.get("attempt_id")
            or ""
        ).strip(),
        "environment_epoch_id": str(
            cfg_dict.get("environment_epoch_id")
            or config.get("environment_epoch_id")
            or config.get("epoch_id")
            or "default"
        ).strip() or "default",
    }


def _read_ios_observed_versions(app, config: dict) -> dict:
    """Query live observed iOS OS and app versions from app.driver without inferring pinned versions."""
    drv = getattr(app, "driver", None)
    remote = _remote(app) if app is not None else None
    obs_os_ver = ""
    obs_os_src = "unavailable"
    obs_app_ver = ""
    obs_app_src = "unavailable"
    obs_at = _now()

    if drv is not None:
        ios_ver_fn = getattr(drv, "_ios_version", None)
        if callable(ios_ver_fn):
            try:
                raw_os = ios_ver_fn()
                if raw_os is not None and str(raw_os).strip():
                    obs_os_ver = str(raw_os).strip()
                    obs_os_src = "ios_driver._ios_version"
            except Exception as exc:
                obs_os_src = f"error:{type(exc).__name__}"
        if not obs_os_ver:
            caps = getattr(drv, "capabilities", None)
            if not isinstance(caps, dict):
                caps = getattr(remote, "capabilities", None) if remote is not None else None
            if isinstance(caps, dict):
                raw_cap_ver = caps.get("platformVersion") or caps.get("appium:platformVersion")
                if raw_cap_ver is not None and str(raw_cap_ver).strip():
                    obs_os_ver = str(raw_cap_ver).strip()
                    # User-supplied capability is not a verified live device OS reading.
                    obs_os_src = "appium_capability_unverified"

        get_ver_fn = getattr(drv, "get_app_version", None)
        if callable(get_ver_fn):
            try:
                sig = inspect.signature(get_ver_fn)
                req_params = [
                    p for p in sig.parameters.values()
                    if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
                    and p.default is inspect.Parameter.empty
                ]
                if req_params and config.get("package"):
                    raw_app_ver = get_ver_fn(config["package"])
                else:
                    raw_app_ver = get_ver_fn()
                if raw_app_ver is not None and str(raw_app_ver).strip():
                    obs_app_ver = str(raw_app_ver).strip()
                    obs_app_src = "ios_driver.get_app_version"
                else:
                    obs_app_ver = ""
                    obs_app_src = "unavailable"
            except Exception as exc:
                obs_app_ver = ""
                obs_app_src = f"error:{type(exc).__name__}"

    return {
        "device_os_version": obs_os_ver,
        "device_os_version_source": obs_os_src,
        "observed_app_version": obs_app_ver,
        "observed_app_version_source": obs_app_src,
        "observed_at_utc": obs_at,
    }


def _build_runner_version_decision(
    config: dict,
    *,
    platform_name: str,
    observed_version: str,
    device_os_version: str,
    observation_source: str,
    observed_at_utc: str,
    version_decision_mode: str,
    remembered_exception_id: str,
    parent_scenario_run_id: str,
    approved_version: str = "",
) -> dict:
    app_id = str(config.get("id") or "").strip()
    app_name = str(config.get("name") or app_id or "app").strip()
    pkg = str(config.get("package") or "").strip()
    pinned = str(config.get("version") or "").strip()
    obs_ver = str(observed_version or "").strip()
    obs_src = str(observation_source or "").strip()
    is_os_derived = bool(
        config.get("is_os_derived") is True
        or obs_src == "ios_os_derived_bundled_app"
    )
    if not is_os_derived and platform_name == "ios" and obs_ver:
        try:
            from puma_canvas import version_policy as _vp
            is_os_derived = bool(
                _vp.is_bundled_ios_app(app_id, pkg)
                and device_os_version
                and obs_ver == device_os_version
                and (
                    str(config.get("observation_source") or "").strip() == "ios_os_derived_bundled_app"
                    or obs_src == "ios_driver.get_app_version"
                )
            )
            obs_label = _vp.build_observation_label(
                platform=platform_name,
                app_id=app_id,
                app_name=app_name,
                observed_version=obs_ver,
                observation_source=("ios_os_derived_bundled_app" if is_os_derived else obs_src),
                is_os_derived=is_os_derived,
            )
            schema_ver = _vp.SCHEMA_VERSION
        except Exception:
            obs_label = f"{app_name} {obs_ver}" if obs_ver else f"No trusted version reading for {app_name}"
            schema_ver = "canvas.version-decision/1"
    else:
        try:
            from puma_canvas import version_policy as _vp
            obs_label = _vp.build_observation_label(
                platform=platform_name,
                app_id=app_id,
                app_name=app_name,
                observed_version=obs_ver,
                observation_source=obs_src,
                is_os_derived=is_os_derived,
            )
            schema_ver = _vp.SCHEMA_VERSION
        except Exception:
            if not obs_ver:
                obs_label = f"No trusted version reading for {app_name}"
            elif platform_name == "ios" and is_os_derived:
                obs_label = f"iOS {obs_ver} reported for {app_name} (OS-derived; {app_name} is bundled with iOS)"
            else:
                obs_label = f"{app_name} {obs_ver}"
            schema_ver = "canvas.version-decision/1"
    return {
        "schema_version": schema_ver,
        "version_decision_mode": version_decision_mode,
        "platform": platform_name,
        "app_id": app_id,
        "app_name": app_name,
        "package_name": pkg,
        "pinned_version": pinned,
        "observed_version": obs_ver,
        "device_os_version": str(device_os_version or "").strip(),
        "observation_source": obs_src,
        "observation_label": obs_label,
        "is_os_derived": is_os_derived,
        "observed_at": str(observed_at_utc or "").strip(),
        "approved_version": str(approved_version or "").strip(),
        "remembered_exception_id": str(remembered_exception_id or "").strip(),
        "parent_scenario_run_id": str(parent_scenario_run_id or "").strip(),
    }


def _execute(
    config,
    cls,
    session,
    device,
    output,
    version,
    android,
    *,
    direct_hw_sha="",
    observed_build="",
    shared_session_state=None,
):
    disposable_route = None
    if config.get("allow_disposable_emulator") is True:
        disposable_route = validate_disposable_emulator_route(config, device)
    is_driver_cap = _is_driver_capability(config)
    worker_state = shared_session_state if isinstance(shared_session_state, dict) else None
    retain_for_worker = bool(config.get("retain_session_for_worker") is True or worker_state is not None)
    worker_session_uid = str(
        config.get("worker_session_uid")
        or (worker_state.get("session_uid") if worker_state is not None else "")
        or ""
    ).strip()
    worker_cancel_event = worker_state.get("cancel_event") if worker_state is not None else None
    def _worker_cancel_check():
        if worker_cancel_event is not None and worker_cancel_event.is_set():
            raise RunnerCancelledError("Execution cancelled by operator (worker cancel signal).")
    run_id = "WB-" + uuid4().hex[:12]
    output = output / run_id
    output.mkdir(parents=True)
    platform_name = str(config.get("platform") or "android").strip().lower()
    is_ios = platform_name == "ios"
    if is_ios:
        android = ""
    dev_env_name = str(
        config.get("device_environment")
        or (worker_state.get("device_environment") if worker_state is not None else "")
        or ""
    ).strip().lower()
    is_emulator_android = (not is_ios) and (dev_env_name == "virtual" or str(device or "").strip().startswith("emulator-"))
    req_ver = bool((config.get("policies") or {}).get("require_app_version", True))
    ver_drifted = bool((not is_driver_cap) and version and config.get("version") and version != config["version"])
    approved_inst = config.get("exploratory_installation") if isinstance(config.get("exploratory_installation"), dict) else {}
    approved_ver = str(approved_inst.get("version") or "").strip()
    remembered_exc_id = str(
        config.get("remembered_exception_id")
        or approved_inst.get("exception_id")
        or ""
    ).strip()
    parent_srun_id = str(
        config.get("parent_scenario_run_id")
        or (config.get("provenance") or {}).get("parent_scenario_run_id")
        or ""
    ).strip()
    reg_snap = config.get("interruption_registry_snapshot") if isinstance(config.get("interruption_registry_snapshot"), dict) else {}
    init_obs_src = "" if is_ios else ("adb_dumpsys_package" if version else "")
    init_obs_at = "" if is_ios else (_now() if (version or android) else "")
    init_vd_mode = (
        ("exploratory_remembered" if remembered_exc_id else "exploratory_once")
        if (ver_drifted and not req_ver)
        else ("version_unavailable" if (is_ios and not version) else ("pinned_mismatch" if ver_drifted else "strict_match"))
    )
    init_vd = _build_runner_version_decision(
        config,
        platform_name=platform_name,
        observed_version=("" if is_ios else version),
        device_os_version=("" if is_ios else str(android or "")),
        observation_source=init_obs_src,
        observed_at_utc=init_obs_at,
        version_decision_mode=init_vd_mode,
        remembered_exception_id=remembered_exc_id,
        parent_scenario_run_id=parent_srun_id,
        approved_version=approved_ver,
    )
    metadata = {
        "run_id": run_id, "app_package": config["package"], "app_id": config["id"], "started_utc": _now(),
        "platform": platform_name,
        "device_os_version": ("" if is_ios else str(android or "")),
        "device_os_version_source": ("" if is_ios else ("adb_getprop_release" if android else "")),
        "observed_app_version": ("" if is_ios else version),
        "observed_app_build": ("" if is_ios else str(observed_build or "").strip()),
        "observed_app_version_source": init_obs_src,
        "observed_at_utc": init_obs_at,
        "supported_version": config["version"], "android_release": ("" if is_ios else android),
        "template_revision": config["revision"], "commit": config["commit"],
        "registry_version": int(reg_snap.get("registry_version") or 1),
        "version_mode": ("exploratory_drifted" if (ver_drifted and not req_ver) else ("version_unavailable" if (is_ios and not version) else "pinned_match")),
        "version_decision_mode": init_vd_mode,
        "observation_label": init_vd["observation_label"],
        "is_os_derived": init_vd["is_os_derived"],
        "remembered_exception_id": remembered_exc_id,
        "parent_scenario_run_id": parent_srun_id,
        "version_decision": init_vd,
        "interruption_policy": (config.get("policies") or {}).get("interruption_policy") or _DEFAULT_INTERRUPTION_POLICY,
        "predicted_entry_state": config.get("predicted_entry_state", ""),
        "predicted_end_state": config.get("predicted_end_state", ""),
        "attempt_id": str(config.get("attempt_id") or "att-1"),
        "evidence_scope": "PUMA action returns, append-only hash-chained ledger, UI trees and screenshots. Host filesystem integrity is local tamper-detection only.",
    }
    if disposable_route is not None:
        metadata["execution_route"] = disposable_route["execution_route"]
        metadata["device_environment"] = disposable_route["device_environment"]
        metadata["execution_method"] = disposable_route["execution_method"]
        if disposable_route["avd_name"]:
            metadata["disposable_avd_name"] = disposable_route["avd_name"]
    bp_prov = config.get("blueprint_provenance") or (config.get("provenance") or {}).get("blueprint")
    if isinstance(bp_prov, dict) and bp_prov:
        metadata["blueprint_provenance"] = bp_prov
    scenarios, app = {}, None
    preparation = False
    bench_supervised = bool(config.get("normal_bench_sha256"))
    is_direct = (config.get("direct_local_run") is True) and not bench_supervised
    owned_dispatch = bench_supervised or is_direct
    supervised = bench_supervised
    owned_session = None
    reviewed_remote = None
    reviewed_sid = ""
    owned_claim = ""
    persistent_opts = _persistent_appium_options(config, owned_dispatch=owned_dispatch)
    persistent_manager = config.pop("_private_persistent_appium_manager", None)
    owns_persistent_manager = False
    driver_uses_persistent_session = False
    persistent_external_owned = False
    persistent_fallback_reason = ""
    initial_session_reused = False
    initial_new_session_ms = 0.0
    initial_set_timeouts_ms = 0.0
    initial_settings_ms = 0.0
    initial_session_id_hash = ""
    def require_owned_transport():
        # Never inspect a replacement object, even when it repeats the original device and session strings.
        if reviewed_remote is None or _remote(app) is not reviewed_remote:
            raise PermissionError("The driver is not the original reviewed session. No further device access is admitted.")
        if bench_supervised and owned_session is None:
            raise PermissionError("The driver is not the original reviewed session. No further device access is admitted.")
        caps = getattr(reviewed_remote, "capabilities", {}) or {}
        if ((caps.get("udid") or caps.get("appium:udid")) != device
                or getattr(reviewed_remote, "session_id", "") != reviewed_sid
                or (owned_session is not None and not owned_session.owns_handle(reviewed_sid))):
            raise PermissionError("The original driver, listener or phone no longer matches. No further device access is admitted.")
    def recheck_opened(phase, *, step=None):
        require_owned_transport()
        return check_owned_dispatch(config, device, phase, step=step, claim=owned_claim, session_id=reviewed_sid)
    action_returned_normally = False
    direct_step_completed_cleanly = False
    scoped_bench = config.pop("_private_normal_bench_context", None)

    teardown = "not_required_no_preparation"
    location_reset_verified_in_run: bool | None = None
    _write_report(output, metadata, scenarios)
    root_logger = logging.getLogger()
    if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
        root_logger.setLevel(logging.INFO)
    gtl_handler = logging.FileHandler(output / "puma_gtl.log", encoding="utf-8")
    gtl_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    root_logger.addHandler(gtl_handler)
    res_root = Path(config.get("research") or ".")
    for wb_candidate in (Path(config.get("workbench_dir") or Path.cwd()), res_root / "puma-workbench", res_root.parent / "puma-workbench"):
        if wb_candidate.is_dir():
            if str(wb_candidate) not in sys.path:
                sys.path.insert(0, str(wb_candidate))
            break
    ledger = None
    try:
        import execution_ledger
        ledger = execution_ledger.AppendOnlyLedger(output, metadata)
        run_started_ev = {"run_id": run_id, "app_id": config["id"], "app_version": version, "commit": config["commit"]}
        if disposable_route is not None:
            run_started_ev.update({
                "execution_route": disposable_route["execution_route"],
                "device_environment": disposable_route["device_environment"],
                "execution_method": disposable_route["execution_method"],
            })
        ledger.append("run_started", run_started_ev)
    except Exception as err:
        logging.warning("AppendOnlyLedger unavailable: %s", err)
        ledger = None

    ctx = {
        "platform": str(config.get("platform") or "android").strip().lower(),
        "app_id": config["id"],
        "app_package": config["package"],
        "package": config["package"],
        "app_version": version,
        "device_id": str(config.get("device_id") or ""),
        "account_id": str(config.get("account_id") or ""),
        "authorisation_ref": str(config.get("authorisation_ref") or ""),
    }
    def _combined_cancel_check():
        _worker_cancel_check()
        if supervised:
            require_owned_transport()

    controller = _InterruptionController(
        ({key: "stop" for key in _DEFAULT_INTERRUPTION_POLICY} if supervised else
          (config.get("policies") or {}).get("interruption_policy")),
        output,
        context=ctx,
        ledger=ledger,
        registry_rules=reg_snap.get("rules"),
        cancel_check=_combined_cancel_check if (supervised or worker_cancel_event is not None) else None,
    )
    try:
        from contextlib import ExitStack, nullcontext
        from puma_canvas.compatibility.adapters import apply_runtime_adapters as _apply_runtime_adapters
    except Exception:
        from contextlib import ExitStack, nullcontext
        _apply_runtime_adapters = None
    try:
        from puma_canvas.compatibility.diagnostics import diagnose_failure as _diagnose_failure
    except Exception:
        _diagnose_failure = None

    adapter_applied: list[str] = []
    adapter_ctx_obj = None
    adapter_stack = ExitStack()
    metadata["compatibility_adapters_applied"] = adapter_applied
    total = len(config["steps"])
    try:
        if supervised and ledger is None:
            raise PermissionError("An append-only ledger is required before supervised device activity.")
        try:
            _check_cancelled(output)
            _worker_cancel_check()
            session = _read_only_discord_session(config, session)
            if owned_dispatch:
                from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
                owned_claim = check_owned_dispatch(config, device, 'before_session')
            preparation = True
            if ledger:
                ledger.append("driver_preparation_started", {"intended_action_attempted": False})
                ledger.write_manifest()
            if _apply_runtime_adapters is not None:
                adapter_ctx_obj = adapter_stack.enter_context(
                    _apply_runtime_adapters(
                        config["id"],
                        os_version=str(android or ""),
                        app_version=str(version or ""),
                        locale=str(config.get("device_locale") or ""),
                        environment_kind=str(config.get("environment_kind") or "unknown"),
                        allow_fre_dismiss=bool(config.get("allow_fre_dismiss", False)),
                    )
                )
                adapter_applied[:] = list(getattr(adapter_ctx_obj, "applied_adapter_ids", None) or [])
                metadata["compatibility_adapters_applied"] = list(adapter_applied)
                if ledger and adapter_applied:
                    ledger.append("compatibility_adapters_applied", {
                        "app_id": config["id"],
                        "os_version": str(android or ""),
                        "app_version": str(version or ""),
                        "adapters_applied": list(adapter_applied),
                    })
            else:
                adapter_stack.enter_context(nullcontext(None))
            if retain_for_worker:
                # Persistent per-device worker path: reuse process-local driver/app instances keyed by
                # (appium_server, udid) so puma_driver.__drivers and _routes[udid] survive across steps.
                session_key = (str(config.get("appium") or ""), str(device or ""))
                app_key = (session_key[0], session_key[1], str(config.get("id") or ""))
                ws_apps = worker_state.setdefault("apps", {}) if worker_state is not None else None
                ws_drivers = worker_state.setdefault("drivers", {}) if worker_state is not None else None
                ws_remotes = worker_state.setdefault("remotes", {}) if worker_state is not None else None
                cached_app = ws_apps.get(app_key) if ws_apps is not None else None
                if cached_app is not None:
                    app = cached_app
                    initial_session_reused = True
                elif is_driver_cap and ws_drivers is not None and session_key in ws_drivers:
                    app = _DriverCapabilityApp(ws_drivers[session_key])
                    initial_session_reused = True
                else:
                    drv_t0 = time.perf_counter()
                    if is_driver_cap:
                        app = _instantiate_driver_capability(cls, device, config, session)
                    else:
                        app = cls(device, appium_server=config["appium"], **session)
                    initial_new_session_ms = max(0.0, (time.perf_counter() - drv_t0) * 1000.0)
                    initial_session_reused = bool(ws_remotes is not None and session_key in ws_remotes)
                if ws_apps is not None and not is_driver_cap:
                    ws_apps[app_key] = app
                elif ws_apps is not None and is_driver_cap:
                    ws_apps[app_key] = app
                _drv_obj = getattr(app, "driver", None)
                if ws_drivers is not None and _drv_obj is not None:
                    ws_drivers[session_key] = _drv_obj
                _rem_obj = _remote(app)
                if ws_remotes is not None and _rem_obj is not None:
                    ws_remotes[session_key] = _rem_obj
                _sid_val = str(getattr(_rem_obj, "session_id", "") or "")
                if _sid_val:
                    initial_session_id_hash = hashlib.sha256(_sid_val.encode("utf-8")).hexdigest()
                driver_uses_persistent_session = True
                persistent_external_owned = True
                persistent_fallback_reason = ""
                metadata["persistent_appium"] = {
                    "enabled": True,
                    "session_reused": initial_session_reused,
                    "session_id_hash": initial_session_id_hash,
                    "fallback_reason": "",
                    "environment_epoch_id": str(config.get("environment_epoch_id") or config.get("epoch_id") or "default"),
                    "worker_retained": True,
                    "worker_pid": os.getpid(),
                    "session_uid": worker_session_uid,
                }
            elif persistent_opts["enabled"] and persistent_opts["server_url"]:
                from puma_canvas.persistent_appium import (
                    AppiumSessionError,
                    LeaseIsolationError,
                    PersistentAppiumSessionManager,
                )
                cls_params = inspect.signature(cls).parameters
                reuse_param = (
                    "persistent_session" if "persistent_session" in cls_params
                    else "existing_session_id" if "existing_session_id" in cls_params
                    else "reusable_session_id" if "reusable_session_id" in cls_params
                    else ""
                )
                if not reuse_param:
                    persistent_fallback_reason = "driver_class_does_not_support_session_reuse"
                    initial_session_reused = False
                    drv_t0 = time.perf_counter()
                    if is_driver_cap:
                        app = _instantiate_driver_capability(cls, device, config, session)
                    else:
                        app = cls(device, appium_server=config["appium"], **session)
                    initial_new_session_ms = max(0.0, (time.perf_counter() - drv_t0) * 1000.0)
                else:
                    if persistent_manager is None:
                        persistent_manager = PersistentAppiumSessionManager(
                            wait_for_idle_timeout_ms=persistent_opts["wait_for_idle_timeout_ms"],
                        )
                        owns_persistent_manager = True
                    res_owner = persistent_opts["reservation_owner"] or run_id
                    try:
                        acq_record, acq_timing = persistent_manager.acquire_session(
                            device_serial=device,
                            server_url=persistent_opts["server_url"],
                            reservation_owner=res_owner,
                            capabilities=session.get("desired_capabilities"),
                            environment_epoch_id=persistent_opts["environment_epoch_id"],
                            timeouts=persistent_opts["timeouts"],
                            settings=persistent_opts["settings"],
                            wait_for_idle_timeout_ms=persistent_opts["wait_for_idle_timeout_ms"],
                            external_session_id=persistent_opts["external_session_id"],
                            cancel_check=lambda: _check_cancelled(output),
                        )
                        initial_session_reused = bool(acq_timing["session_reused"])
                        initial_new_session_ms = float(acq_timing["new_session_ms"])
                        initial_set_timeouts_ms = float(acq_timing["set_timeouts_ms"])
                        initial_settings_ms = float(acq_timing["settings_ms"])
                        initial_session_id_hash = str(acq_timing["session_id_hash"])
                        persistent_external_owned = not bool(acq_record.owned)
                        reuse_value = acq_record if reuse_param == "persistent_session" else acq_record.session_id
                        app = cls(device, appium_server=persistent_opts["server_url"], **session, **{reuse_param: reuse_value})
                        driver_uses_persistent_session = True
                    except (LeaseIsolationError, RunnerCancelledError):
                        raise
                    except (AppiumSessionError, OSError, ValueError) as p_err:
                        persistent_fallback_reason = f"{type(p_err).__name__}: {_redact_text(str(p_err))[:200]}"
                        initial_session_reused = False
                        drv_t0 = time.perf_counter()
                        if is_driver_cap:
                            app = _instantiate_driver_capability(cls, device, config, session)
                        else:
                            app = cls(device, appium_server=config["appium"], **session)
                        initial_new_session_ms = max(0.0, (time.perf_counter() - drv_t0) * 1000.0)
                metadata["persistent_appium"] = {
                    "enabled": True,
                    "session_reused": initial_session_reused,
                    "session_id_hash": initial_session_id_hash,
                    "fallback_reason": persistent_fallback_reason,
                    "environment_epoch_id": persistent_opts["environment_epoch_id"],
                }
            else:
                drv_t0 = time.perf_counter()
                if is_driver_cap:
                    app = _instantiate_driver_capability(cls, device, config, session)
                else:
                    app = cls(device, appium_server=config["appium"], **session)
                initial_new_session_ms = max(0.0, (time.perf_counter() - drv_t0) * 1000.0)
            if owned_dispatch:
                driver = _remote(app)
                caps = getattr(driver, "capabilities", {}) or {}
                actual_endpoint = caps.get("udid") or caps.get("appium:udid")
                sid = getattr(driver, "session_id", "")
                if actual_endpoint != device or not isinstance(sid, str) or not sid:
                    raise PermissionError("Appium did not independently return the exact reviewed endpoint and a session identifier.")
                reviewed_remote, reviewed_sid = driver, sid
                session_binding = {"session_sha256": hashlib.sha256(sid.encode("utf-8")).hexdigest(),
                    "endpoint_sha256": hashlib.sha256(actual_endpoint.encode("utf-8")).hexdigest(),
                    "clock_scope": str(config.get("supervised_clock_scope") or "")}
                if bench_supervised:
                    if not isinstance(scoped_bench, dict):
                        raise PermissionError("No reviewed session owner is available. No intended action was attempted.")
                    from puma_canvas.normal_bench import _single_process
                    from puma_canvas.normal_session_cleanup import OwnedSession
                    owned_session = OwnedSession(sid, scoped_bench, locator=_single_process)
                metadata["reviewed_driver_session"] = session_binding
                if ledger:
                    ledger.append("driver_session_opened", {
                        **session_binding,
                        "host_monotonic_ns": time.monotonic_ns(), "opened_utc": _now(),
                        "source": "Appium returned capabilities", "intended_action_attempted": False,
                    })
                    ledger.write_manifest()
                recheck_opened('session_opened')

        except Exception as err:
            stopped = isinstance(err, RunnerCancelledError)
            reason = ("Stopped before opening a driver session. No intended action was attempted."
                      if stopped else
                      "The driver returned a session but Canvas could not admit it. No intended action was attempted; cleanup requires review."
                      if app is not None else
                      "Review stopped before driver preparation. No session or intended action was started."
                      if not preparation else
                      "Driver session did not start. No intended action was attempted; preparation may have occurred.")
            detail = _redact_text(str(err))[:500]
            status = "INCONCLUSIVE" if stopped else "FAIL"
            disposition = "cancelled" if stopped else "driver_start_failed"
            row = {
                "action": config["steps"][0]["label"] if config["steps"] else "Start driver",
                "expected": "An admitted driver session before the intended action.",
                "status": status, "utc": _now(), "observed": {},
                "attempt_id": metadata["attempt_id"], "app_version": version,
                "supported_version": config["version"],
                "execution_stage": "pre_activity_not_started", "outcome_status": disposition,
                "observation_code": reason, "retry_eligible": False,
                "reconciliation_reason": reason,
                "compatibility_adapters_applied": list(adapter_applied),
                "diagnostics": {"exception_type": type(err).__name__, "exception_message": detail,
                                "execution_stage": "pre_activity_not_started", "outcome_status": disposition,
                                "reconciliation_reason": reason, "retry_eligible": False,
                                "compatibility_adapters_applied": list(adapter_applied)},
            }
            if _diagnose_failure is not None and "unknown state, cannot recover" in detail.lower():
                _ds_diag = _diagnose_failure(
                    app_id=config["id"],
                    error_text=detail,
                    os_version=str(android or ""),
                    installed_version=str(version or ""),
                    reference_version=str(config.get("version") or ""),
                    manufacturer=str(config.get("device_manufacturer") or ""),
                    locale=str(config.get("device_locale") or ""),
                ).to_dict()
                row["compatibility_diagnostic"] = _ds_diag
                row["diagnostics"]["compatibility_diagnostic"] = _ds_diag
            scenarios["driver-start"] = row
            _write_report(output, metadata, scenarios)
            if ledger:
                ledger.append("driver_not_admitted", {"attempt_id":metadata["attempt_id"],"disposition":disposition,
                                                      "stage":"pre_activity_not_started","retry_eligible":False})
                ledger.write_manifest()
            print(reason, flush=True)
            return 2
        if is_ios and not is_driver_cap:
            ios_obs = _read_ios_observed_versions(app, config)
            version = ios_obs["observed_app_version"]
            ver_drifted = bool(version and config.get("version") and version != config["version"])
            approval_changed = bool(not req_ver and approved_ver and version != approved_ver)
            if approval_changed:
                vd_mode = "approval_version_changed"
            elif ver_drifted and req_ver:
                vd_mode = "pinned_mismatch"
            elif ver_drifted and not req_ver:
                vd_mode = "exploratory_remembered" if remembered_exc_id else "exploratory_once"
            elif not version:
                vd_mode = "version_unavailable"
            else:
                vd_mode = "strict_match"
            ios_vd = _build_runner_version_decision(
                config,
                platform_name="ios",
                observed_version=version,
                device_os_version=ios_obs["device_os_version"],
                observation_source=ios_obs["observed_app_version_source"],
                observed_at_utc=ios_obs["observed_at_utc"],
                version_decision_mode=vd_mode,
                remembered_exception_id=remembered_exc_id,
                parent_scenario_run_id=parent_srun_id,
                approved_version=approved_ver,
            )
            metadata.update({
                "platform": "ios",
                "device_os_version": ios_obs["device_os_version"],
                "device_os_version_source": ios_obs["device_os_version_source"],
                "observed_app_version": ios_obs["observed_app_version"],
                "observed_app_version_source": ios_obs["observed_app_version_source"],
                "observed_at_utc": ios_obs["observed_at_utc"],
                "android_release": "",
                "version_mode": (
                    "approval_version_changed" if approval_changed
                    else ("exploratory_drifted" if (ver_drifted and not req_ver)
                          else ("version_unavailable" if not version else ("pinned_mismatch" if ver_drifted else "pinned_match")))
                ),
                "version_decision_mode": vd_mode,
                "observation_label": ios_vd["observation_label"],
                "is_os_derived": ios_vd["is_os_derived"],
                "remembered_exception_id": remembered_exc_id,
                "parent_scenario_run_id": parent_srun_id,
                "version_decision": ios_vd,
            })
            ctx["app_version"] = version
            _write_report(output, metadata, scenarios)
            if ledger:
                ledger.append("ios_version_observed", {
                    **ios_obs,
                    "supported_version": config["version"],
                    "version_mode": metadata["version_mode"],
                    "version_decision_mode": vd_mode,
                    "observation_label": ios_vd["observation_label"],
                    "is_os_derived": ios_vd["is_os_derived"],
                    "remembered_exception_id": remembered_exc_id,
                    "parent_scenario_run_id": parent_srun_id,
                })
                ledger.write_manifest()
            if approval_changed and config.get("steps"):
                changed_msg = (
                    f"Live observed iOS app version '{version or 'unavailable'}' does not match "
                    f"approved version '{approved_ver}' (approval_version_changed)."
                )
                scenarios["version-check"] = {
                    "action": "Observed iOS version check",
                    "expected": f"Approved version {approved_ver}",
                    "status": "FAIL", "utc": _now(),
                    "observed": {"observed_app_version": version, "approved_version": approved_ver},
                    "attempt_id": metadata["attempt_id"],
                    "platform": "ios",
                    "device_os_version": ios_obs["device_os_version"],
                    "device_os_version_source": ios_obs["device_os_version_source"],
                    "observed_app_version": version,
                    "observed_app_version_source": ios_obs["observed_app_version_source"],
                    "observed_at_utc": ios_obs["observed_at_utc"],
                    "app_version": version,
                    "supported_version": config["version"],
                    "version_decision_mode": vd_mode,
                    "observation_label": ios_vd["observation_label"],
                    "is_os_derived": ios_vd["is_os_derived"],
                    "remembered_exception_id": remembered_exc_id,
                    "parent_scenario_run_id": parent_srun_id,
                    "version_decision": ios_vd,
                    "execution_stage": "pre_activity_not_started",
                    "outcome_status": "approval_version_changed",
                    "observation_code": changed_msg,
                    "retry_eligible": False,
                    "reconciliation_reason": changed_msg,
                    "diagnostics": {
                        "exception_type": "VersionMismatchError",
                        "exception_message": changed_msg,
                        "execution_stage": "pre_activity_not_started",
                        "outcome_status": "approval_version_changed",
                        "reconciliation_reason": changed_msg,
                        "retry_eligible": False,
                    },
                }
                _write_report(output, metadata, scenarios)
                print(changed_msg, flush=True)
                return 2
            if ver_drifted and req_ver and config.get("steps"):
                mismatch_msg = (
                    f"Observed iOS app version '{version}' does not match pinned version '{config['version']}' "
                    "(require_app_version=True)."
                )
                scenarios["version-check"] = {
                    "action": "Observed iOS version check",
                    "expected": f"Version {config['version']}",
                    "status": "FAIL", "utc": _now(), "observed": {"observed_app_version": version},
                    "attempt_id": metadata["attempt_id"],
                    "platform": "ios",
                    "device_os_version": ios_obs["device_os_version"],
                    "device_os_version_source": ios_obs["device_os_version_source"],
                    "observed_app_version": version,
                    "observed_app_version_source": ios_obs["observed_app_version_source"],
                    "observed_at_utc": ios_obs["observed_at_utc"],
                    "app_version": version,
                    "supported_version": config["version"],
                    "version_decision_mode": vd_mode,
                    "observation_label": ios_vd["observation_label"],
                    "is_os_derived": ios_vd["is_os_derived"],
                    "remembered_exception_id": remembered_exc_id,
                    "parent_scenario_run_id": parent_srun_id,
                    "version_decision": ios_vd,
                    "execution_stage": "pre_activity_not_started",
                    "outcome_status": "pre_activity_not_started",
                    "observation_code": mismatch_msg,
                    "retry_eligible": False,
                    "reconciliation_reason": mismatch_msg,
                    "diagnostics": {
                        "exception_type": "VersionMismatchError",
                        "exception_message": mismatch_msg,
                        "execution_stage": "pre_activity_not_started",
                        "outcome_status": "pre_activity_not_started",
                        "reconciliation_reason": mismatch_msg,
                        "retry_eligible": False,
                    },
                }
                _write_report(output, metadata, scenarios)
                print(mismatch_msg, flush=True)
                return 2
        try:
            app._canvas_step_ctx = {
                "controller": controller,
                "output": output,
                "ledger": ledger,
                "check_owner": require_owned_transport if supervised else None,
            }
        except Exception:
            pass
        quarantined = _harden_puma_popups(app)
        hardened_actions = _harden_nested_actions(app, controller, output, ledger=ledger,
                                               check_owner=require_owned_transport if supervised else None)
        if ledger and quarantined:
            ledger.append("permission_handlers_quarantined", {"quarantined": quarantined})
        if ledger and hardened_actions:
            ledger.append("nested_actions_hardened", {"actions": hardened_actions})

        orig_handle_popups = getattr(app, "_handle_popups", None)
        if callable(orig_handle_popups) and not getattr(app, "_canvas_popup_guarded", False):
            def _guarded_popups():
                _sctx = getattr(app, "_canvas_step_ctx", None) or {}
                _eff_out = _sctx.get("output", output)
                _eff_ctrl = _sctx.get("controller", controller)
                _eff_ledger = _sctx.get("ledger", ledger)
                _check_cancelled(_eff_out)
                _worker_cancel_check()
                if supervised:
                    from puma.state_graph.state_graph import known_popups_for
                    require_owned_transport()
                    def owned_popup(handler):
                        require_owned_transport()
                        return handler.is_popup_window(app.driver)
                    if any(owned_popup(handler) for handler in known_popups_for(app.driver.platform) + app.app_popups):
                        raise InterruptionError("An unexpected browser or device prompt stopped the supervised test.")
                    _eff_ctrl.inspect_and_handle(app, stage="supervised_navigation")
                    return
                if _eff_ctrl.inspect_and_handle(app, stage=getattr(app, "_current_exec_stage", "navigation")):
                    return
                kbd_ev = _eff_ctrl.check_unexpected_keyboard(app)
                if kbd_ev and kbd_ev.get("action") == "hidden":
                    return
                try:
                    before_src = _remote(app).page_source or ""
                except Exception:
                    before_src = ""
                orig_handle_popups()
                try:
                    after_src = _remote(app).page_source or ""
                except Exception:
                    after_src = ""
                if before_src and after_src and before_src != after_src:
                    ev = {
                        "category": "app_popup_handler", "title": "Native PUMA popup handler",
                        "policy": "app_handler", "action_taken": "state_graph_popup_handler",
                        "repeat_count": 1, "state_changed": True, "utc": _now(),
                    }
                    _eff_ctrl.step_events.append(ev)
                    if _eff_ledger:
                        _eff_ledger.append("native_popup_handled", ev)
                    logging.info("Interruption handled: %s", json.dumps(ev))
            app._handle_popups = _guarded_popups
            try:
                app._canvas_popup_guarded = True
            except Exception:
                pass

        for index, step in enumerate(config["steps"], 1):
            name = f"step-{index:02d}-{step['action']}"
            _write_heartbeat(output, index, total, step["label"])
            step_t0 = time.monotonic()
            step_perf_t0 = time.perf_counter()
            step_session_reused = initial_session_reused if index == 1 else True
            step_new_session_ms = initial_new_session_ms if index == 1 else 0.0
            step_set_timeouts_ms = initial_set_timeouts_ms if index == 1 else 0.0
            step_settings_ms = initial_settings_ms if index == 1 else 0.0
            nav_ms = None
            act_ms = None
            act_perf_ms = 0.0
            evd_ms = None
            ui_xml_elapsed = 0.0
            step_interruptions = controller.reset_step_events()
            redacted_args = _redact_secrets(step.get("arguments") or {})
            is_sim_loc = _is_simulated_location_step(config, step)
            loc_provenance = None
            if is_sim_loc:
                loc_provenance = {
                    "planned_source": _location_planned_source(step["action"]),
                    "requested_parameters": redacted_args,
                    "observed_driver_status": "pending",
                    "worker_pid": os.getpid(),
                    "session_uid": worker_session_uid,
                    "physical_travel_claim": False,
                }
                if is_emulator_android and step["action"] in {"stop_route", "reset_location"}:
                    loc_provenance["environment_caveat"] = _EMULATOR_RESET_CAVEAT
            row = {
                "action": step["label"], "expected": step["expected"], "utc": _now(),
                "observed": {}, "status": "INCONCLUSIVE",
                "attempt_id": metadata["attempt_id"],
                "parameters": redacted_args,
                "app_version": version, "supported_version": config["version"], "commit": config["commit"],
                "registry_version": metadata["registry_version"],
                "predicted_entry_state": config.get("predicted_entry_state", ""),
                "predicted_end_state": config.get("predicted_end_state", ""),
                "observed_states": [],
                "execution_stage": "pre_activity_navigation",
                "outcome_status": "pending",
                "retry_eligible": False,
                "reconciliation_reason": "",
                "interruptions": step_interruptions,
                "compatibility_adapters_applied": list(adapter_applied),
            }
            if is_sim_loc and loc_provenance is not None:
                row["simulated_location"] = True
                row["location_provenance"] = loc_provenance
            if disposable_route is not None:
                row["execution_route"] = disposable_route["execution_route"]
                row["device_environment"] = disposable_route["device_environment"]
                row["execution_method"] = disposable_route["execution_method"]
            scenarios[name] = row
            if ledger:
                start_ev = {
                    "step": name, "attempt_id": metadata["attempt_id"], "action": step["action"],
                    "redacted_parameters": redacted_args, "predicted_entry_state": row["predicted_entry_state"],
                    "predicted_end_state": row["predicted_end_state"],
                }
                if is_sim_loc and loc_provenance is not None:
                    start_ev["simulated_location"] = True
                    start_ev["location_provenance"] = dict(loc_provenance)
                if isinstance(bp_prov, dict) and bp_prov:
                    start_ev["blueprint_provenance"] = bp_prov
                ledger.append("attempt_started", start_ev)
            try:
                print(f"{index}. {step['label']}", flush=True)
                _check_cancelled(output)
                _worker_cancel_check()
                raw_step = step
                step = _coerce_enum_arguments(cls, step)
                step = _coerce_driver_arguments(config, cls, step)
                if is_driver_cap and step["action"] not in ALLOWLISTED_DRIVER_LOCATION_METHODS:
                    raise PermissionError(f"Driver capability action '{step['action']}' is not allowlisted.")
                if is_driver_cap and step["action"] == "start_route_with_gpx":
                    gpx_err = _validate_live_gpx_file(step["arguments"].get("gpx_file"))
                    if gpx_err:
                        raise ValueError(gpx_err)
                if step.get("kind") == "manual_checkpoint" or step["action"] == "manual_checkpoint":
                    row["observed"] = {"instruction": step.get("arguments", {}).get("instruction", step["expected"])}
                    row["status"] = "INCONCLUSIVE"
                    row["execution_stage"] = "activity_attempted"
                    row["outcome_status"] = "manual_checkpoint"
                    row["observation_code"] = "Manual checkpoint requires operator verification."
                else:
                    method = getattr(app, step["action"])
                    state_req = getattr(method, "action_state", None)
                    raw_fn = getattr(method, "action_function", None)
                    outer_end_state = _get_action_end_state(method)
                    app._current_exec_stage = "pre_activity_navigation"
                    controller.inspect_and_handle(app, stage="pre_activity_navigation")

                    def note_activity_admitted():
                        if owned_dispatch:
                            recheck_opened("admit_action", step=raw_step)
                        app._current_exec_stage = "activity_attempted"
                        row["execution_stage"] = "activity_attempted"
                        ev = {"step": name, "action": step["action"]}
                        if owned_dispatch:
                            row["host_activity_started_ns"] = time.monotonic_ns()
                            ev.update(metadata["reviewed_driver_session"], host_monotonic_ns=row["host_activity_started_ns"])
                        if ledger:
                            ledger.append("activity_attempted", ev)
                            if supervised:
                                ledger.write_manifest()

                    # Phase 1: Navigation before intended activity begins
                    if state_req is not None and callable(raw_fn) and hasattr(app, "go_to_state"):
                        app.try_restart = not bench_supervised
                        if ledger:
                            ledger.append("navigation_started", {"step": name, "target_state": str(getattr(state_req, "id", state_req))})
                        navigation_arguments = step["arguments"]
                        if config["id"] == "google_chrome" and step["action"] == "visit_url":
                            navigation_arguments = {"tab_index": None, **navigation_arguments}
                        nav_t0 = time.monotonic()
                        _driver = getattr(app, "driver", None)
                        _orig_restart_app = getattr(_driver, "restart_app", None) if app.try_restart else None
                        if callable(_orig_restart_app):
                            def _logged_pre_activity_restart(*r_args, **r_kwargs):
                                _orig_restart_app(*r_args, **r_kwargs)
                                row["pre_activity_restarts"] = int(row.get("pre_activity_restarts") or 0) + 1
                                if ledger:
                                    ledger.append("app_restarted_pre_activity", {
                                        "step": name,
                                        "action": step["action"],
                                        "app_package": config["package"],
                                        "reason": "unknown_ui_state_before_activity",
                                    })
                            _driver.restart_app = _logged_pre_activity_restart
                        try:
                            if owned_dispatch:
                                recheck_opened('before_navigation')
                            app.go_to_state(state_req, **navigation_arguments)
                            _check_cancelled(output)
                            controller.inspect_and_handle(app, stage="pre_activity_navigation")
                        finally:
                            if callable(_orig_restart_app):
                                _driver.restart_app = _orig_restart_app
                            nav_ms = int((time.monotonic() - nav_t0) * 1000)

                        # Pre-consume verification for exact device-produced file bindings (fail-closed)
                        _verify_consumer_file_bindings(
                            config=config,
                            step=step,
                            device=device,
                            scoped_bench=scoped_bench,
                            direct_hw_sha=direct_hw_sha,
                            row=row,
                            ledger=ledger,
                            name=name,
                        )
                        # Phase 2: Intended activity execution WITHOUT blind @action re-invocation or restarts
                        app.try_restart = not owned_dispatch
                        _admit_activity(output, note_activity_admitted)
                        act_t0 = time.monotonic()
                        act_perf_t0 = time.perf_counter()
                        try:
                            result = raw_fn(app, **step["arguments"])
                        finally:
                            act_ms = int((time.monotonic() - act_t0) * 1000)
                            act_perf_ms = max(0.0, (time.perf_counter() - act_perf_t0) * 1000.0)
                        if outer_end_state is not None:
                            app.current_state = outer_end_state
                        app.try_restart = not owned_dispatch
                    else:
                        _verify_consumer_file_bindings(
                            config=config,
                            step=step,
                            device=device,
                            scoped_bench=scoped_bench,
                            direct_hw_sha=direct_hw_sha,
                            row=row,
                            ledger=ledger,
                            name=name,
                        )
                        _admit_activity(output, note_activity_admitted)
                        act_t0 = time.monotonic()
                        act_perf_t0 = time.perf_counter()
                        try:
                            if is_driver_cap and step["action"] == "wait_until_route_finished":
                                _drv_for_wait = getattr(app, "driver", app)
                                _max_cap = float(config.get("max_route_wait_s") or DEFAULT_MAX_ROUTE_WAIT_S)
                                result = _cancel_aware_wait_until_route_finished(
                                    _drv_for_wait,
                                    timeout=step["arguments"].get("timeout"),
                                    max_cap_s=_max_cap,
                                    output_dir=output,
                                    cancel_check=_worker_cancel_check if worker_cancel_event is not None else None,
                                )
                            else:
                                result = method(**step["arguments"])
                        finally:
                            act_ms = int((time.monotonic() - act_t0) * 1000)
                            act_perf_ms = max(0.0, (time.perf_counter() - act_perf_t0) * 1000.0)

                    # Track active simulated-location & route lifecycle state for worker cleanup and provenance.
                    _act_name = step["action"]
                    _drv_inst = getattr(app, "driver", None)
                    if is_sim_loc and loc_provenance is not None:
                        if _act_name in {"start_route", "start_route_with_points", "start_route_with_gpx", "start_route_with_queries"}:
                            loc_provenance["observed_driver_status"] = "route_started"
                            if worker_state is not None:
                                worker_state["route_started"] = True
                                worker_state["route_active"] = True
                                worker_state["route_stopped"] = False
                                worker_state["route_owner_app"] = app
                                worker_state["location_spoofed"] = True
                                worker_state["location_reset_confirmed"] = False
                        elif _act_name == "set_location":
                            loc_provenance["observed_driver_status"] = "location_set_call_returned"
                            if worker_state is not None:
                                worker_state["location_spoofed"] = True
                                worker_state["location_reset_confirmed"] = False
                        elif _act_name == "update_route_speed":
                            loc_provenance["observed_driver_status"] = "route_speed_updated"
                        elif _act_name in {"is_route_finished", "wait_until_route_finished"}:
                            _finished_flag = bool(result)
                            loc_provenance["observed_driver_status"] = (
                                "route_finished" if _finished_flag else "route_active_or_timeout"
                            )
                            if worker_state is not None and _finished_flag:
                                worker_state["route_active"] = False
                        elif _act_name == "stop_route":
                            _reset_requested = bool(step["arguments"].get("reset_location", True))
                            _fin_ok = False
                            if _drv_inst is not None and callable(getattr(_drv_inst, "is_route_finished", None)):
                                try:
                                    _fin_ok = bool(_drv_inst.is_route_finished())
                                except Exception:
                                    _fin_ok = False
                            _reset_verified = bool(_reset_requested and _fin_ok)
                            loc_provenance["observed_driver_status"] = (
                                "stopped_and_reset_call_confirmed" if _reset_verified
                                else ("stopped_without_reset" if not _reset_requested else "stop_returned_unverified")
                            )
                            loc_provenance["location_reset_verified"] = _reset_verified
                            location_reset_verified_in_run = _reset_verified
                            if worker_state is not None:
                                worker_state["route_active"] = not _fin_ok
                                worker_state["route_stopped"] = _fin_ok
                                if _fin_ok:
                                    worker_state["route_owner_app"] = None
                                if _reset_requested:
                                    worker_state["location_reset_attempted"] = True
                                    worker_state["location_reset_confirmed"] = _reset_verified
                                    if _reset_verified:
                                        worker_state["location_spoofed"] = False
                        elif _act_name == "reset_location":
                            _fin_ok = False
                            if _drv_inst is not None and callable(getattr(_drv_inst, "is_route_finished", None)):
                                try:
                                    _fin_ok = bool(_drv_inst.is_route_finished())
                                except Exception:
                                    _fin_ok = False
                            loc_provenance["observed_driver_status"] = (
                                "reset_call_confirmed" if _fin_ok else "reset_returned_route_still_active"
                            )
                            loc_provenance["location_reset_verified"] = _fin_ok
                            location_reset_verified_in_run = _fin_ok
                            if worker_state is not None:
                                worker_state["location_reset_attempted"] = True
                                worker_state["location_reset_confirmed"] = _fin_ok
                                if _fin_ok:
                                    worker_state["location_spoofed"] = False
                        else:
                            loc_provenance["observed_driver_status"] = "returned_ok"
                        row["location_provenance"] = dict(loc_provenance)

                    if supervised:
                        row["host_activity_returned_ns"] = time.monotonic_ns()
                        if ledger:
                            ledger.append("supervised_activity_returned", {
                                **metadata["reviewed_driver_session"], "step": name, "action": step["action"],
                                "host_monotonic_ns": row["host_activity_returned_ns"],
                                "independently_observed": False,
                            })
                            ledger.write_manifest()
                    row["execution_stage"] = "activity_returned"
                    row["outcome_status"] = "activity_returned"
                    if supervised:
                        require_owned_transport()
                    row["observed"]["returned"] = result
                    row["observed_states"], row["foreground_package"] = _observe_app_states(app)
                    if step_interruptions:
                        row["observed"]["interruptions"] = list(step_interruptions)
                    row["status"], row["observation_code"] = _outcome(step, result)
                    row["reconciliation_reason"] = "Activity returned cleanly and observed screen state recorded."
                    if row["status"] == "PASS" or (row["outcome_status"] == "activity_returned" and not row.get("error")):
                        _record_step_produced_files(
                            result=result,
                            config=config,
                            step=raw_step,
                            device=device,
                            scoped_bench=scoped_bench,
                            direct_hw_sha=direct_hw_sha,
                            metadata=metadata,
                            row=row,
                            ledger=ledger,
                            name=name,
                        )
            except Exception as err:
                # A scoped child never probes a failed or unowned session for extra diagnostics.
                if not supervised and not isinstance(err, (InterruptionError, RunnerCancelledError, RunnerUncertainOutcomeError)):
                    try:
                        controller.inspect_and_handle(app, stage=row["execution_stage"])
                    except (InterruptionError, RunnerCancelledError) as int_err:
                        err = int_err
                exc_type = type(err).__name__
                exc_msg = _redact_text(str(err))
                if is_sim_loc and loc_provenance is not None:
                    loc_provenance["observed_driver_status"] = (
                        "cancelled"
                        if (isinstance(err, RunnerCancelledError) or "cancelled" in exc_type.lower())
                        else f"error:{exc_type}"
                    )
                    if step["action"] in {"start_route", "start_route_with_points", "start_route_with_gpx", "start_route_with_queries"} and worker_state is not None:
                        _d_err = getattr(app, "driver", None) if app is not None else None
                        if _d_err is not None and callable(getattr(_d_err, "is_route_finished", None)):
                            try:
                                if not _d_err.is_route_finished():
                                    worker_state["route_started"] = True
                                    worker_state["route_active"] = True
                                    worker_state["route_owner_app"] = app
                                    worker_state["location_spoofed"] = True
                                    worker_state["location_reset_confirmed"] = False
                            except Exception:
                                worker_state["location_spoofed"] = True
                                worker_state["location_reset_confirmed"] = False
                    row["location_provenance"] = dict(loc_provenance)
                appium_err = _extract_appium_error(err)
                obs_states, fg_pkg = _observe_app_states(app) if app is not None and not supervised else ([], "")
                row["observed_states"] = obs_states
                row["foreground_package"] = fg_pkg

                # Reconcile execution stage & outcome contract strictly (NEVER blindly retry attempted activity)
                if isinstance(err, RunnerCancelledError) or "cancelled" in exc_type.lower():
                    outcome_st = "cancelled"
                    status_val = "FAIL"
                    retry_elig = False
                    reconcile_msg = ("Stop arrived after activity admission. Reconcile any effects before repeating."
                                     if row["execution_stage"] != "pre_activity_navigation"
                                     else "Stopped before the intended activity. Review navigation effects if relevant.")
                elif row["execution_stage"] == "pre_activity_navigation":
                    outcome_st = "interruption_blocked" if isinstance(err, InterruptionError) else "pre_activity_not_started"
                    status_val = "FAIL"
                    retry_elig = not owned_dispatch and not isinstance(err, InterruptionError)
                    reconcile_msg = "Stopped during pre-activity navigation before intended activity started."
                else:
                    outcome_st = "uncertain_outcome"
                    status_val = "INCONCLUSIVE" if outcome_st == "uncertain_outcome" else "FAIL"
                    retry_elig = False
                    reconcile_msg = (
                        "Activity was attempted before interruption/error; outcome uncertain so blind retry is prohibited to protect ground-truth integrity."
                    )

                ui_xml = ""
                raw_xml = ""
                if app is not None and not supervised:
                    ui_t0 = time.monotonic()
                    try:
                        raw_xml = _remote(app).page_source or ""
                        ui_xml = raw_xml[:12000]
                        (output / f"{name}.xml").write_text(raw_xml, encoding="utf-8")
                    except Exception as exc:
                        logging.debug("UI XML snapshot capture skipped for %s: %s", name, exc)
                    ui_xml_elapsed += time.monotonic() - ui_t0
                tb_excerpt = _redact_text(traceback.format_exc()[-2500:])
                compat_diag = None
                if _diagnose_failure is not None and (
                    "unknown state, cannot recover" in exc_msg.lower()
                    or "unknown state, cannot recover" in appium_err.lower()
                ):
                    compat_diag = _diagnose_failure(
                        app_id=config["id"],
                        error_text=exc_msg,
                        page_source=raw_xml or ui_xml,
                        os_version=str(android or ""),
                        installed_version=str(version or ""),
                        reference_version=str(config.get("version") or ""),
                        manufacturer=str(config.get("device_manufacturer") or ""),
                        locale=str(config.get("device_locale") or ""),
                        expected_state=str(row.get("predicted_entry_state") or ""),
                        actual_state=",".join(obs_states),
                    ).to_dict()
                row.update(
                    status=status_val,
                    outcome_status=outcome_st,
                    retry_eligible=retry_elig,
                    reconciliation_reason=reconcile_msg,
                    observation_code=(f"{exc_type}: {exc_msg}" if exc_msg else exc_type)[:180],
                    error=f"{exc_type}: {exc_msg}",
                    pending_interruption=controller.last_pending_interruption,
                    compatibility_adapters_applied=list(adapter_applied),
                    **({"compatibility_diagnostic": compat_diag} if compat_diag is not None else {}),
                    diagnostics={
                        "exception_type": exc_type,
                        "exception_message": exc_msg,
                        "appium_error": appium_err,
                        "traceback": tb_excerpt,
                        "parameters": redacted_args,
                        "app_version": version,
                        "supported_version": config["version"],
                        "commit": config["commit"],
                        "registry_version": metadata["registry_version"],
                        "execution_stage": row["execution_stage"],
                        "outcome_status": outcome_st,
                        "retry_eligible": retry_elig,
                        "reconciliation_reason": reconcile_msg,
                        "predicted_entry_state": row["predicted_entry_state"],
                        "predicted_end_state": row["predicted_end_state"],
                        "observed_states": obs_states,
                        "foreground_package": fg_pkg,
                        "interruptions": list(step_interruptions),
                        "pending_interruption": controller.last_pending_interruption,
                        "ui_hierarchy_xml": ui_xml,
                        "compatibility_adapters_applied": list(adapter_applied),
                        **({"simulated_location": True, "location_provenance": dict(loc_provenance)} if (is_sim_loc and loc_provenance is not None) else {}),
                        **({"compatibility_diagnostic": compat_diag} if compat_diag is not None else {}),
                    },
                )
            finally:
                evd_t0 = time.monotonic()
                row["interruptions"] = list(step_interruptions)
                if step.get("screenshot") and app is not None and not supervised:
                    try:
                        if _remote(app).save_screenshot(str(output / f"{name}.png")):
                            row["capture"] = "Screenshot taken"
                        else:
                            row["capture"] = "Screenshot failed"
                    except Exception as err:
                        row.update(capture="Screenshot failed", capture_error=f"{type(err).__name__}: {err}")
                row["utc"] = _now()
                evd_ms = int((ui_xml_elapsed + (time.monotonic() - evd_t0)) * 1000)
                row["duration_ms"] = int((time.monotonic() - step_t0) * 1000)
                total_step_ms = max(0.0, (time.perf_counter() - step_perf_t0) * 1000.0)
                row["timing"] = {
                    "runner_duration_ms": row["duration_ms"],
                    "navigation_ms": nav_ms,
                    "activity_ms": act_ms,
                    "evidence_ms": evd_ms,
                    "session_reused": step_session_reused,
                    "new_session_ms": step_new_session_ms,
                    "set_timeouts_ms": step_set_timeouts_ms,
                    "settings_ms": step_settings_ms,
                    "action_dispatch_ms": act_perf_ms,
                    "total_step_ms": total_step_ms,
                    "persistent_session_enabled": bool(persistent_opts["enabled"]),
                    "timing_source": "monotonic_runner",
                    "timestamp_source": "host_utc",
                }
                if initial_session_id_hash:
                    row["timing"]["session_id_hash"] = initial_session_id_hash
                if persistent_fallback_reason:
                    row["timing"]["persistent_fallback_reason"] = persistent_fallback_reason
                if isinstance(row.get("diagnostics"), dict):
                    row["diagnostics"]["timing"] = dict(row["timing"])
                _write_report(output, metadata, scenarios)
                if ledger:
                    reconcile_ev = {
                        "step": name, "status": row["status"], "execution_stage": row["execution_stage"],
                        "outcome_status": row["outcome_status"], "retry_eligible": row["retry_eligible"],
                        "reconciliation_reason": row["reconciliation_reason"],
                        "observed_states": row["observed_states"], "duration_ms": row["duration_ms"],
                        "timing": row["timing"],
                        "compatibility_adapters_applied": list(adapter_applied),
                    }
                    if isinstance(row.get("compatibility_diagnostic"), dict):
                        reconcile_ev["compatibility_diagnostic"] = row["compatibility_diagnostic"]
                    ledger.append("outcome_reconciled", reconcile_ev)
                    ledger.write_manifest()
            if row["status"] in {"FAIL", "INCONCLUSIVE"} and row.get("outcome_status") in {"uncertain_outcome", "interruption_blocked", "cancelled", "pre_activity_not_started"}:
                print(f"Stopped after {row['outcome_status']}.", flush=True)
                return 1
            if row["status"] == "FAIL":
                print("Stopped after a failed action.", flush=True)
                return 1
        action_returned_normally = (len(scenarios) == 1 and all(
            row.get("status") == "PASS" and row.get("outcome_status") in {"activity_returned","activity_observed_completed"}
            for row in scenarios.values()
        ))
        direct_step_completed_cleanly = (len(scenarios) == 1 and all(
            row.get("status") in {"PASS", "INCONCLUSIVE"}
            and row.get("outcome_status") in {"activity_returned", "activity_observed_completed"}
            and not row.get("error")
            for row in scenarios.values()
        ))
        return 0
    finally:
        try:
            adapter_stack.close()
        except Exception as exc:
            logging.warning("Compatibility adapter restore encountered error: %s", type(exc).__name__)
        root_logger.removeHandler(gtl_handler)
        try:
            gtl_handler.close()
        except Exception as exc:
            logging.debug("GTL log handler close ignored exception: %s", exc)
        if preparation:
            teardown = "unknown_driver_preparation_incomplete"
        if app is not None:
            teardown_allowed = True
            if driver_uses_persistent_session and (persistent_external_owned or not owns_persistent_manager):
                teardown_allowed = False
                teardown = "persistent_session_retained_for_owner"
            elif owned_dispatch:
                try:
                    require_owned_transport()
                except Exception:
                    # No command, including quit, is safe on an unverified or changed handle.
                    teardown_allowed = False
                    teardown = ("unverified_returned_session_no_cleanup_attempted"
                                if reviewed_remote is None or (bench_supervised and owned_session is None) else
                                "owned_session_identity_changed_cleanup_not_verified")
            if teardown_allowed:
                try:
                    (reviewed_remote if owned_dispatch else _remote(app)).quit()
                    teardown = "driver_quit_returned_cleanup_not_verified"
                except Exception as exc:
                    teardown = "driver_quit_failed_cleanup_not_verified"
                    logging.warning("Driver teardown did not establish cleanup: %s", type(exc).__name__)
        if owns_persistent_manager and persistent_manager is not None:
            try:
                persistent_manager.close_all()
            except Exception as exc:
                logging.warning("Persistent Appium session cleanup encountered error: %s", type(exc).__name__)
        if is_direct and direct_hw_sha and reviewed_sid:
            quit_returned = (teardown == "driver_quit_returned_cleanup_not_verified")
            session_absent_verified = False
            if quit_returned:
                try:
                    from urllib.error import HTTPError
                    from urllib.parse import quote, urlparse
                    from urllib.request import Request, urlopen
                    parsed_ap = urlparse(str(config.get("appium") or ""))
                    if (parsed_ap.scheme in {"http", "https"}
                            and (parsed_ap.hostname or "").lower() in {"127.0.0.1", "::1", "localhost"}):
                        check_url = f"{str(config['appium']).rstrip('/')}/session/{quote(reviewed_sid, safe='')}"
                        req = Request(check_url, method="GET")
                        def _json_has_invalid_session(raw_bytes):
                            try:
                                body_obj = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                            except (ValueError, TypeError):
                                return False
                            return "invalid session id" in json.dumps(body_obj).lower()
                        try:
                            with urlopen(req, timeout=5) as resp:
                                raw_body = resp.read(65536)
                                if resp.status == 404 or _json_has_invalid_session(raw_body):
                                    session_absent_verified = True
                        except HTTPError as http_err:
                            raw_body = b""
                            try:
                                raw_body = http_err.read(65536)
                            except Exception:
                                pass
                            if http_err.code == 404 or _json_has_invalid_session(raw_body):
                                session_absent_verified = True
                except Exception:
                    session_absent_verified = False
            try:
                import workbench as _wb_exit
                from puma_canvas.normal_lifecycle import record_direct_session_exit
                _proof = config.get("owned_plan_dispatch") or {}
                _srun = str(_proof.get("run") or (config.get("provenance") or {}).get("scenario_run_id") or "")
                _digest = str(_proof.get("digest") or "")
                if _srun and _digest:
                    record_direct_session_exit(
                        _wb_exit.DATA,
                        serial=device,
                        hardware_sha256=direct_hw_sha,
                        attempt=str(config.get("attempt_id") or output.parent.name),
                        scenario_run_id=_srun,
                        owned_plan_digest=_digest,
                        session_id_sha256=hashlib.sha256(reviewed_sid.encode("utf-8")).hexdigest(),
                        quit_returned=quit_returned,
                        action_returned_normally=direct_step_completed_cleanly,
                        session_absent_verified=session_absent_verified,
                    )
            except Exception as exc:
                session_absent_verified = False
                logging.warning("Direct session exit record failed; quarantine retained: %s", type(exc).__name__)
        if owned_session is not None:
            quit_returned_utc = _now()
            cleanup = owned_session.stop(action_returned_normally=action_returned_normally,
                         driver_quit_returned=teardown=="driver_quit_returned_cleanup_not_verified")
            if cleanup.get("status") == "invalid_session_id" and scoped_bench:
                from puma_canvas.normal_lifecycle import record_session_absence
                try:
                    record_session_absence(
                        Path(scoped_bench["data_dir"]), serial=device,
                        hardware_sha256=scoped_bench["hardware_serial_sha256"],
                        attempt=str(config.get("attempt_id") or output.parent.name), cleanup=cleanup,
                        quit_returned_utc=quit_returned_utc,machine_before=scoped_bench.get("reviewed_machine_before"),
                    )
                except (OSError,ValueError,KeyError,TypeError):
                    # Failure to persist cannot promote cleanup or permit reuse.
                    pass
        metadata["driver_lifecycle"] = {"preparation_started": preparation,
            "teardown": teardown, "independent_cleanup_verified": False,
            **({"location_reset_verified": location_reset_verified_in_run} if location_reset_verified_in_run is not None else {}),
            "host_monotonic_ns": time.monotonic_ns(), "closed_utc": _now()}
        _write_report(output, metadata, scenarios)
        if ledger:
            ledger.append("driver_lifecycle_closed", metadata["driver_lifecycle"])
            ledger.write_manifest()


def _resolve_device_serial_sha256(device: str, config: dict, scoped_bench: dict | None, direct_hw_sha: str) -> str:
    explicit = str((scoped_bench or {}).get("hardware_serial_sha256") or direct_hw_sha or config.get("device_serial_sha256") or "").strip().lower()
    if explicit:
        return explicit
    return hashlib.sha256(str(device).encode("utf-8")).hexdigest() if device else ""


def _verify_consumer_file_bindings(
    *,
    config: dict,
    step: dict,
    device: str,
    scoped_bench: dict | None,
    direct_hw_sha: str,
    row: dict,
    ledger: typing.Any,
    name: str,
) -> list[dict]:
    """Fail-closed verification for exact device-produced file bindings before dispatch."""
    bindings = config.get("device_file_bindings") or []
    if not bindings:
        return []
    import workbench as _wb_df
    from puma_canvas.engine.device_file_chain import probe_device_file_adb, resolve_and_verify_consumer_input

    def _live_probe(dev_path: str, content_uri: str) -> dict | None:
        return probe_device_file_adb(device, dev_path, content_uri)

    serial_sha = _resolve_device_serial_sha256(device, config, scoped_bench, direct_hw_sha)
    verified_list: list[dict] = []
    with _wb_df.transaction() as _df_db:
        for binding in bindings:
            if not isinstance(binding, dict) or not binding.get("receipt_id"):
                continue
            verified = resolve_and_verify_consumer_input(
                _df_db,
                receipt_id=str(binding["receipt_id"]),
                consumer_device_id=str(config.get("device_id") or ""),
                consumer_device_serial_sha256=serial_sha,
                consumer_app_id=str(config.get("id") or ""),
                consumer_action_id=str(step["action"]),
                consumer_field=str(binding["field"]),
                live_probe=_live_probe,
            )
            verified_list.append(verified)
            if ledger:
                ledger.append("consumed_file_verified", {
                    "step": name,
                    "receipt_id": verified["receipt_id"],
                    "producer_node_id": verified["producer_node_id"],
                    "consumer_field": verified["consumer_field"],
                    "sha256": verified["sha256"],
                    "size_bytes": verified["size_bytes"],
                })
    if verified_list:
        row["consumed_file_verifications"] = verified_list
        row.setdefault("observed", {})["consumed_file_verifications"] = verified_list
    return verified_list


def _record_step_produced_files(
    *,
    result: typing.Any,
    config: dict,
    step: dict,
    device: str,
    scoped_bench: dict | None,
    direct_hw_sha: str,
    metadata: dict,
    row: dict,
    ledger: typing.Any,
    name: str,
) -> list[dict]:
    """Persist immutable device-file receipts for any on-device file produced by a succeeded step."""
    from puma_canvas.engine.device_file_chain import (
        extract_produced_file_candidates,
        probe_device_file_adb,
        record_produced_file,
    )

    candidates = extract_produced_file_candidates(result, step=step, config=config)
    if not candidates:
        return []
    prov = config.get("provenance") if isinstance(config.get("provenance"), dict) else {}
    snap = prov.get("configuration_snapshot") if isinstance(prov.get("configuration_snapshot"), dict) else {}
    srun_id = str(
        prov.get("scenario_run_id")
        or (config.get("owned_plan_dispatch") or {}).get("run")
        or config.get("scenario_run_id")
        or ""
    ).strip()
    node_id = str(prov.get("node_id") or config.get("node_id") or "").strip()
    device_id = str(config.get("device_id") or snap.get("device_id") or "").strip()
    serial_sha = _resolve_device_serial_sha256(device, config, scoped_bench, direct_hw_sha)
    epoch_id = str(config.get("epoch_id") or snap.get("epoch_id") or "default").strip() or "default"
    attempt_receipt_id = str(config.get("attempt_receipt_id") or metadata.get("attempt_id") or name).strip()
    if not (srun_id and node_id and device_id and serial_sha):
        return []

    import workbench as _wb_df

    receipts: list[dict] = []
    with _wb_df.transaction() as _df_db:
        for cand in candidates:
            dev_path = str(cand.get("device_path") or "")
            content_uri = str(cand.get("content_uri") or "")
            probed = probe_device_file_adb(device, dev_path, content_uri) if dev_path else None
            if isinstance(probed, dict):
                size_bytes = probed.get("size_bytes")
                sha256_hex = str(probed.get("sha256") or "").strip().lower()
            else:
                size_bytes = cand.get("size_bytes")
                sha256_hex = str(cand.get("sha256") or "").strip().lower()
            if type(size_bytes) is not int or size_bytes < 0 or not sha256_hex:
                logging.warning(
                    "Skipping device file receipt for %s/%s port=%s: live probe did not provide size_bytes and sha256.",
                    srun_id, node_id, cand.get("port"),
                )
                continue
            receipt = record_produced_file(
                _df_db,
                scenario_run_id=srun_id,
                node_id=node_id,
                attempt_receipt_id=attempt_receipt_id,
                device_id=device_id,
                device_serial_sha256=serial_sha,
                epoch_id=epoch_id,
                port=str(cand.get("port") or "output"),
                device_path=dev_path,
                content_uri=content_uri,
                mime=str(cand.get("mime") or "application/octet-stream"),
                size_bytes=size_bytes,
                sha256=sha256_hex,
                captured_utc=_now(),
            )
            receipts.append(receipt)
            if ledger:
                ledger.append("produced_file_recorded", {
                    "step": name,
                    "receipt_id": receipt["receipt_id"],
                    "port": receipt["port"],
                    "device_path": receipt["device_path"],
                    "content_uri": receipt["content_uri"],
                    "sha256": receipt["sha256"],
                    "size_bytes": receipt["size_bytes"],
                })
    if receipts:
        row["produced_file_receipts"] = receipts
        row.setdefault("observed", {})["produced_file_receipts"] = receipts
    return receipts


def _copy_native_gtl(isolation: Path, output_root: Path) -> None:
    """Preserve PUMA's native GTL file before the temporary git archive directory is removed."""
    for log_file in sorted(isolation.rglob("*_gtl.log")):
        for run_dir in sorted(output_root.glob("WB-*")):
            if run_dir.is_dir():
                shutil.copy2(log_file, run_dir / "puma_native_gtl.log")
                return


def _native_chrome_tab_error(config):
    """Validate generated PUMA 7.1.0 Chrome templates before opening a device."""
    if (config.get("integration_class") != "Native" or config.get("id") != "google_chrome"
            or config.get("package") != "com.android.chrome"
            or config.get("commit") != "2692ddc896c624d12ea8f8c877948992375cb877"):
        return ""
    existing_tab_actions = {"visit_url", "bookmark_page", "load_first_bookmark", "delete_bookmark"}
    for step in config["steps"]:
        if step["action"] in existing_tab_actions:
            index = step["arguments"].get("tab_index")
            if type(index) is not int or index < 1:
                return "Use a positive index for the existing Chrome tab. Use Visit URL new tab to open a new tab."
    return ""


def _native_parameter_bounds_error(config):
    """Validate bounded native action parameters before any device is opened."""
    app_id = str(config.get("id") or "")
    for step in config.get("steps") or []:
        action = step.get("action")
        arguments = step.get("arguments") or {}
        if app_id == "open_camera" and action in {"take_picture", "take_video"}:
            if "zoom_amount" in arguments:
                zoom = arguments.get("zoom_amount")
                if isinstance(zoom, bool) or not isinstance(zoom, (int, float)) or not math.isfinite(zoom) or not 0.0 <= zoom <= 1.0:
                    return "Enter a zoom fraction between 0.0 and 1.0 for Open Camera."
            if action == "take_video" and "duration" in arguments:
                duration = arguments.get("duration")
                if isinstance(duration, bool) or not isinstance(duration, int) or duration < 1:
                    return "Enter a whole number of at least 1 for the Open Camera recording duration."
        if app_id == "settings" and action == "set_screen_timeout" and "seconds" in arguments:
            seconds = arguments["seconds"]
            if type(seconds) is not int or seconds not in {15,30,60,120,300,600,1800}:
                return "Choose a supported Android screen timeout: 15, 30, 60, 120, 300, 600 or 1800 seconds."
        if app_id == "ios_settings" and action == "set_auto_lock" and "seconds" in arguments:
            seconds = arguments["seconds"]
            if seconds is not None and (type(seconds) is not int or seconds not in {30,60,120,180,240,300}):
                return "Choose a supported iOS Auto-Lock interval or Never."
        if app_id == "slack":
            key = "picture_id" if action == "send_picture" else "message_count" if action in {"get_messages","export_messages"} else ""
            if key and key in arguments and (key == "picture_id" or arguments[key] is not None):
                if type(arguments[key]) is not int or arguments[key] < 1:
                    return f"Enter a whole number of at least 1 for Slack {key.replace('_',' ')}."
        if app_id == "google_maps":
            if action == "start_route" and "speed" in arguments:
                speed = arguments.get("speed")
                if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed) or speed < 0:
                    return "Enter a number of at least 0 for the Google Maps speed."
            if action == "start_navigation" and "time_to_wait" in arguments:
                wait = arguments.get("time_to_wait")
                if isinstance(wait, bool) or not isinstance(wait, int) or wait < 1:
                    return "Enter a whole number of at least 1 for the Google Maps wait time."
            if action in {"get_directions", "start_navigation", "start_route"} and "transport_type" in arguments:
                tval = arguments.get("transport_type")
                tname = tval.name if isinstance(tval, enum.Enum) else tval
                if tname not in {"CAR", "BIKE"}:
                    return "Choose a Google Maps transport mode: CAR or BIKE."
        if app_id == "ios_apple_maps":
            if action in {"get_directions", "start_navigation"} and "transport_type" in arguments:
                tval = arguments.get("transport_type")
                tname = tval.name if isinstance(tval, enum.Enum) else str(tval or "").strip().split(".")[-1].upper()
                if tname and tname not in {"CAR", "WALK", "TRANSIT", "BIKE"}:
                    return "Choose an Apple Maps transport mode: CAR, WALK, TRANSIT or BIKE."
            if action == "start_route":
                if "speed" not in arguments:
                    return "Enter a whole number of at least 0 for Apple Maps start_route speed."
                speed = arguments.get("speed")
                if isinstance(speed, bool) or type(speed) is not int or speed < 0:
                    return "Enter a whole number of at least 0 for Apple Maps start_route speed."
                if "transport_type" in arguments:
                    tval = arguments.get("transport_type")
                    tname = tval.name if isinstance(tval, enum.Enum) else str(tval or "").strip().split(".")[-1].upper()
                    if tname not in {"CAR", "WALK", "BIKE"}:
                        return "Choose an Apple Maps route transport mode: CAR, WALK or BIKE (TRANSIT cannot be simulated)."
        if app_id in DRIVER_LOCATION_APP_IDS or config.get("driver_capability") is True:
            if action not in ALLOWLISTED_DRIVER_LOCATION_METHODS:
                return f"Driver location action '{action}' is not allowlisted."
            if action == "set_location":
                if "latitude" not in arguments or not _is_finite_number(arguments.get("latitude")) or not (-90.0 <= float(arguments["latitude"]) <= 90.0):
                    return "Enter a finite latitude between -90 and 90."
                if "longitude" not in arguments or not _is_finite_number(arguments.get("longitude")) or not (-180.0 <= float(arguments["longitude"]) <= 180.0):
                    return "Enter a finite longitude between -180 and 180."
            else:
                if "latitude" in arguments and arguments["latitude"] is not None:
                    if not _is_finite_number(arguments["latitude"]) or not (-90.0 <= float(arguments["latitude"]) <= 90.0):
                        return "Enter a finite latitude between -90 and 90."
                if "longitude" in arguments and arguments["longitude"] is not None:
                    if not _is_finite_number(arguments["longitude"]) or not (-180.0 <= float(arguments["longitude"]) <= 180.0):
                        return "Enter a finite longitude between -180 and 180."
            if "altitude" in arguments and arguments["altitude"] is not None and not _is_finite_number(arguments["altitude"]):
                return "Enter a finite number for altitude."
            if "speed" in arguments and arguments["speed"] is not None:
                if not _is_finite_number(arguments["speed"]) or float(arguments["speed"]) < 0:
                    return "Enter a finite speed of at least 0."
            if "variance_absolute" in arguments and arguments["variance_absolute"] is not None:
                if not _is_finite_number(arguments["variance_absolute"]) or float(arguments["variance_absolute"]) < 0:
                    return "Enter a finite variance_absolute of at least 0."
            if "variance_relative" in arguments and arguments["variance_relative"] is not None:
                if not _is_finite_number(arguments["variance_relative"]) or not (0.0 <= float(arguments["variance_relative"]) <= 1.0):
                    return "Enter a finite variance_relative between 0.0 and 1.0."
            if action == "wait_until_route_finished" and "timeout" in arguments and arguments["timeout"] is not None:
                if not _is_finite_number(arguments["timeout"]) or float(arguments["timeout"]) <= 0:
                    return "Enter a finite timeout greater than 0 for wait_until_route_finished."
            if action == "start_route_with_queries":
                if "transport_mode" in arguments:
                    tmode = arguments.get("transport_mode")
                    if not isinstance(tmode, str) or tmode not in {"car", "bike", "foot"}:
                        return "Choose a transport_mode for start_route_with_queries: car, bike or foot."
                if "speed" in arguments and (not _is_finite_number(arguments.get("speed")) or float(arguments["speed"]) < 0):
                    return "Enter a finite speed of at least 0."
            if action == "start_route_with_points":
                pts = arguments.get("points")
                if not isinstance(pts, list) or len(pts) < 2:
                    return "Provide a list of at least 2 valid waypoints for start_route_with_points."
                for pt in pts:
                    pt_err = _validate_waypoint(pt)
                    if pt_err:
                        return pt_err
                if "speed" in arguments and (not _is_finite_number(arguments.get("speed")) or float(arguments["speed"]) < 0):
                    return "Enter a finite speed of at least 0."
            if action == "start_route_with_gpx":
                gpx_file = arguments.get("gpx_file")
                if not isinstance(gpx_file, str) or not gpx_file.strip() or not gpx_file.strip().lower().endswith(".gpx"):
                    return "Provide a non-empty .gpx file path for start_route_with_gpx."
                parse_err = _validate_gpx_parse_if_exists(gpx_file.strip())
                if parse_err:
                    return parse_err
                if "speed" in arguments and (not _is_finite_number(arguments.get("speed")) or float(arguments["speed"]) < 0):
                    return "Enter a finite speed of at least 0."
            if action == "update_route_speed" and "speed" in arguments:
                if not _is_finite_number(arguments.get("speed")) or float(arguments["speed"]) < 0:
                    return "Enter a finite speed of at least 0."
        if app_id == "google_camera" and action == "record_video" and "duration" in arguments:
            duration = arguments.get("duration")
            if isinstance(duration, bool) or type(duration) is not int or duration < 1:
                return "Enter a whole number of at least 1 for the Google Camera recording duration."
        if app_id in {"telegram", "telegram_web"}:
            if action == "create_group" and "auto_delete" in arguments and arguments["auto_delete"] is not None:
                auto_del = arguments.get("auto_delete")
                if isinstance(auto_del, bool) or type(auto_del) is not int or auto_del not in {1, 2, 3}:
                    return "Choose a supported Telegram auto_delete option: 1, 2 or 3."
            if action == "send_live_location" and "duration_option" in arguments and arguments["duration_option"] is not None:
                dur_opt = arguments.get("duration_option")
                if isinstance(dur_opt, bool):
                    return "Enter a positive integer or non-empty label for Telegram duration_option."
                if isinstance(dur_opt, int):
                    if dur_opt < 1:
                        return "Enter a whole number of at least 1 for Telegram duration_option."
                elif isinstance(dur_opt, str):
                    if not dur_opt.strip():
                        return "Enter a non-empty label for Telegram duration_option."
                else:
                    return "Enter a positive integer or non-empty label for Telegram duration_option."
            if action == "send_media_from_gallery":
                if "media_index" in arguments and arguments["media_index"] is not None:
                    media_index = arguments.get("media_index")
                    if type(media_index) is int:
                        if media_index < 1:
                            return "Enter a whole number of at least 1 for the Telegram media index."
                    elif type(media_index) is list:
                        if not media_index or any(type(i) is not int or i < 1 for i in media_index):
                            return "Provide a non-empty list of whole numbers of at least 1 for the Telegram media index."
                    else:
                        return "Enter a whole number of at least 1 or a list of indices for the Telegram media index."
                if "folder" in arguments and arguments["folder"] is not None:
                    folder = arguments.get("folder")
                    if isinstance(folder, bool):
                        return "Enter a positive folder index or non-empty folder name for Telegram."
                    if isinstance(folder, int):
                        if folder < 1:
                            return "Enter a whole number of at least 1 for the Telegram folder index."
                    elif isinstance(folder, str):
                        if not folder.strip():
                            return "Enter a non-empty folder name for Telegram."
                    else:
                        return "Enter a positive folder index or non-empty folder name for Telegram."
            if action in {"send_voice_message", "send_video_message"} and "duration" in arguments and arguments["duration"] is not None:
                if type(arguments["duration"]) is not int or arguments["duration"] < 1:
                    return f"Enter a whole number of at least 1 for the Telegram {action.replace('send_', '').replace('_', ' ')} duration."
            if action == "add_members" and "new_members" in arguments:
                new_members = arguments.get("new_members")
                if not isinstance(new_members, list) or len(new_members) < 1 or any(not isinstance(m, str) or not m.strip() for m in new_members):
                    return "Provide at least 1 non-empty member for Telegram add_members."
        if app_id == "snapchat" and action == "send_snap":
            my_story = arguments.get("my_story")
            public_story = arguments.get("public_story")
            if my_story is True and public_story is True:
                return "Choose either my_story or public_story for Snapchat send_snap, not both."
            if not my_story and not public_story:
                recipients = arguments.get("recipients")
                if not isinstance(recipients, list) or len(recipients) < 1 or any(not isinstance(r, str) or not r.strip() for r in recipients):
                    return "Provide at least 1 non-empty recipient when neither my_story nor public_story is selected for Snapchat send_snap."
        if app_id == "whatsapp":
            if action == "send_voice_message" and "duration" in arguments and arguments["duration"] is not None:
                if type(arguments["duration"]) is not int or arguments["duration"] < 1:
                    return "Enter a whole number of at least 1 for the WhatsApp voice duration."
            if action in {"send_media", "change_profile_picture"} and "index" in arguments and arguments["index"] is not None:
                if type(arguments["index"]) is not int or arguments["index"] < 1:
                    return "Enter a whole number of at least 1 for the WhatsApp media index."
            if action == "send_broadcast" and "receivers" in arguments:
                receivers = arguments.get("receivers")
                if not isinstance(receivers, list) or len(receivers) < 2 or any(not isinstance(r, str) or not r.strip() for r in receivers):
                    return "Provide at least 2 non-empty receivers for WhatsApp send_broadcast."
            if action in {"create_group", "group_exists"} and "members" in arguments:
                members = arguments.get("members")
                valid_str = isinstance(members, str) and bool(members.strip())
                valid_list = isinstance(members, list) and len(members) >= 1 and all(isinstance(m, str) and m.strip() for m in members)
                if not (valid_str or valid_list):
                    return "Provide a non-empty member name or non-empty list of member names for WhatsApp."
            if "implicit_wait" in arguments and arguments["implicit_wait"] is not None:
                if not _is_finite_number(arguments["implicit_wait"]) or float(arguments["implicit_wait"]) < 0:
                    return "Enter a non-negative implicit_wait value for WhatsApp."
        if app_id == "teleguard":
            if action == "send_picture" and "picture_id" in arguments and arguments["picture_id"] is not None:
                if type(arguments["picture_id"]) is not int or arguments["picture_id"] < 1:
                    return "Enter a whole number of at least 1 for TeleGuard picture_id."
            if action == "invite_received" and "max_swipes" in arguments and arguments["max_swipes"] is not None:
                if type(arguments["max_swipes"]) is not int or arguments["max_swipes"] < 1:
                    return "Enter a whole number of at least 1 for TeleGuard max_swipes."
        if app_id == "google_play_store" and action in {"install_app", "update_app"} and "timeout" in arguments and arguments["timeout"] is not None:
            if type(arguments["timeout"]) is not int or arguments["timeout"] < 1:
                return "Enter a whole number of at least 1 for the Google Play Store timeout."
        if app_id == "ios_app_store" and action in {"install_app", "update_app"} and "timeout" in arguments:
            timeout = arguments.get("timeout")
            if isinstance(timeout, bool) or not isinstance(timeout, int) or timeout < 1:
                return "Enter a whole number of at least 1 for the App Store timeout."
        if app_id == "ios_safari" and action in {"visit_url", "bookmark_page", "load_bookmark", "delete_bookmark"}:
            if "tab_index" in arguments and arguments["tab_index"] is not None:
                tab_index = arguments["tab_index"]
                if isinstance(tab_index, bool) or not isinstance(tab_index, int) or tab_index < 1:
                    return "Enter a whole number of at least 1 for the Safari tab index."
        if app_id == "ios_messages":
            if action == "send_media" and "index" in arguments and arguments["index"] is not None:
                if type(arguments["index"]) is not int or arguments["index"] < 1:
                    return "Enter a whole number of at least 1 for the Messages media index."
            if action == "send_voice_message" and "duration" in arguments and arguments["duration"] is not None:
                if type(arguments["duration"]) is not int or arguments["duration"] < 1:
                    return "Enter a whole number of at least 1 for the Messages voice duration."
            if action == "create_group" and "members" in arguments:
                members = arguments["members"]
                if type(members) is not list or len(members) < 2 or any(not isinstance(m, str) or not m.strip() for m in members):
                    return "Provide at least 2 non-empty members for an iOS Messages group."
            if action == "add_members" and "new_members" in arguments:
                new_members = arguments.get("new_members")
                if not isinstance(new_members, list) or len(new_members) < 1 or any(not isinstance(m, str) or not m.strip() for m in new_members):
                    return "Provide at least 1 non-empty member for iOS Messages add_members."
            if "implicit_wait" in arguments and arguments["implicit_wait"] is not None:
                if not _is_finite_number(arguments["implicit_wait"]) or float(arguments["implicit_wait"]) < 0:
                    return "Enter a non-negative implicit_wait value for iOS Messages."
        if app_id == "ios_whatsapp":
            if action in {"send_media", "change_profile_picture"} and "index" in arguments and arguments["index"] is not None:
                if type(arguments["index"]) is not int or arguments["index"] < 1:
                    return "Enter a whole number of at least 1 for the WhatsApp media index."
            if action == "send_voice_message" and "duration" in arguments and arguments["duration"] is not None:
                if type(arguments["duration"]) is not int or arguments["duration"] < 1:
                    return "Enter a whole number of at least 1 for the WhatsApp voice duration."
            if action == "send_broadcast" and "receivers" in arguments:
                receivers = arguments["receivers"]
                if type(receivers) is not list or len(receivers) < 2 or any(not isinstance(r, str) or not r.strip() for r in receivers):
                    return "Provide at least 2 non-empty receivers for a WhatsApp broadcast."
            if action == "set_about" and "duration" in arguments and arguments["duration"] is not None:
                if arguments["duration"] not in {"1 hour", "8 hours", "1 day", "2 days", "1 week"}:
                    return "Choose a supported WhatsApp About duration: 1 hour, 8 hours, 1 day, 2 days or 1 week."
            if action == "add_status":
                caption = arguments.get("caption")
                if not isinstance(caption, str) or not caption.strip():
                    return "Enter a caption for the iOS WhatsApp text status."
            if action == "group_exists" and "members" in arguments:
                members = arguments.get("members")
                valid_str = isinstance(members, str) and bool(members.strip())
                valid_list = isinstance(members, list) and len(members) >= 1 and all(isinstance(m, str) and m.strip() for m in members)
                if not (valid_str or valid_list):
                    return "Provide a non-empty member name or non-empty list of member names for iOS WhatsApp."
            if action in {"answer_call", "decline_call"} and "timeout" in arguments and arguments["timeout"] is not None:
                if not _is_finite_number(arguments["timeout"]) or float(arguments["timeout"]) < 0:
                    return "Enter a non-negative timeout for iOS WhatsApp call handling."
            if "implicit_wait" in arguments and arguments["implicit_wait"] is not None:
                if not _is_finite_number(arguments["implicit_wait"]) or float(arguments["implicit_wait"]) < 0:
                    return "Enter a non-negative implicit_wait value for iOS WhatsApp."
        if app_id == "ios_telegram" and action == "send_media_from_gallery" and "media_index" in arguments:
            media_index = arguments["media_index"]
            if type(media_index) is int:
                if media_index < 1:
                    return "Enter a whole number of at least 1 for the Telegram media index."
            elif type(media_index) is list:
                if not media_index or any(type(i) is not int or i < 1 for i in media_index):
                    return "Provide a non-empty list of whole numbers of at least 1 for the Telegram media index."
            else:
                return "Enter a whole number of at least 1 or a list of indices for the Telegram media index."
    return ""


def _ios_execution_blockers(config, *, allow_ios_execution: bool = False) -> list[str]:
    """Return honest host and prerequisite blockers before attempting live iOS execution."""
    if sys.platform != "darwin":
        return [
            f"iOS execution requires macOS, Xcode, and WebDriverAgent (current host platform: {sys.platform}). "
            "Use --validate for offline checks on non-macOS hosts."
        ]
    import urllib.error
    import urllib.parse
    import urllib.request

    blockers: list[str] = []
    if not shutil.which("xcrun"):
        blockers.append("Required macOS tool 'xcrun' was not found on PATH.")
    if not shutil.which("xcodebuild"):
        blockers.append(
            "Required macOS tool 'xcodebuild' was not found on PATH "
            "(install Xcode and select it with xcode-select)."
        )
    appium_url = str(config.get("appium") or "http://127.0.0.1:4723").strip().rstrip("/")
    parsed = urllib.parse.urlsplit(appium_url)
    safe_url = f"{parsed.scheme}://{parsed.hostname or ''}{f':{parsed.port}' if parsed.port else ''}{parsed.path}"
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        blockers.append(f"Invalid Appium server URL configured for iOS execution: {_redact_text(safe_url or appium_url)}.")
    else:
        status_url = f"{appium_url}/status"
        try:
            with urllib.request.urlopen(status_url, timeout=2.0) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(raw_body) if raw_body.strip() else {}
            if isinstance(payload, dict) and isinstance(payload.get("value"), dict):
                if payload["value"].get("ready") is False:
                    blockers.append(f"Appium server at {safe_url}/status reported ready=false.")
        except (OSError, urllib.error.URLError, ValueError) as exc:
            blockers.append(
                f"Appium server is not reachable at {safe_url}/status ({type(exc).__name__}). "
                "Start Appium with the XCUITest driver before live iOS execution."
            )
    if not allow_ios_execution:
        blockers.append(
            "Live iOS execution requires explicit --allow-ios-execution after macOS, Xcode, "
            "and WebDriverAgent qualification. Use --validate for offline checks."
        )
    return blockers


def main(config):
    parser = argparse.ArgumentParser(description="Run the generated PUMA template.")
    parser.add_argument("--device", help="ADB serial of the authorized test device")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--research-root", type=Path, default=Path(config["research"]))
    parser.add_argument("--validate", action="store_true", help="Resolve the pinned code and validate the action signatures offline")
    parser.add_argument("--confirm-synthetic", action="store_true",
                        help="Confirm the device, accounts, targets and data are reserved for this test")
    parser.add_argument("--allow-ios-execution", action="store_true",
                        help="Explicitly permit live iOS execution on a qualified macOS host with Xcode, WebDriverAgent, and Appium")
    args = parser.parse_args()
    if str(config.get("platform") or "").strip().lower() == "ios" and not args.validate:
        ios_blockers = _ios_execution_blockers(
            config,
            allow_ios_execution=bool(getattr(args, "allow_ios_execution", False)),
        )
        if ios_blockers:
            parser.error(" ".join(ios_blockers))
    if not args.validate and (not args.device or not args.output or not args.confirm_synthetic):
        parser.error("Use --device, --output and --confirm-synthetic to run actions.")
    reviewed_bench = None
    disposable_route = None
    direct_hw_sha = ""
    if not args.validate:
        launch_source = Path(config.get("workbench_dir") or Path.cwd())
        if (launch_source / "device_ownership.py").is_file():
            sys.path.insert(0, str(launch_source))
        try:
            from device_ownership import require_qualified_physical_transport
            import workbench
            if config.get("normal_bench_sha256") and config.get("direct_local_run") is True:
                raise PermissionError("Cannot combine a strict bench profile with direct local run.")
            if config.get("allow_disposable_emulator") is True:
                disposable_route = validate_disposable_emulator_route(config, args.device)
            elif config.get("normal_bench_sha256"):
                from puma_canvas.normal_bench import check_compiled, load_profile, target_profile
                reviewed_bench = load_profile(workbench.DATA, project=workbench.PROJECT)
                reviewed_bench = target_profile(reviewed_bench, config.get("device_id"))
                check_compiled(config, args.device, reviewed_bench)
                from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch
                check_owned_dispatch(config, args.device, 'child_start')
            elif config.get("direct_local_run") is True:
                from puma_canvas.normal_owned_dispatch import check as check_owned_dispatch, direct_hardware_sha256
                check_owned_dispatch(config, args.device, 'child_start')
                direct_hw_sha = direct_hardware_sha256(config.get("device_id") or "")
                if not direct_hw_sha and str(config.get("platform") or "").strip().lower() == "ios":
                    with workbench.transaction() as db:
                        alias_row = db.execute(
                            """SELECT alias_value FROM device_identifier_aliases
                               WHERE device_id = ? AND alias_type IN ('hardware_serial', 'udid', 'ios_udid')
                                 AND confirmed = 1 AND alias_value = ?
                               ORDER BY last_seen DESC, rowid DESC LIMIT 1""",
                            (config.get("device_id") or "", str(args.device or "").strip()),
                        ).fetchone()
                    if alias_row and alias_row["alias_value"]:
                        direct_hw_sha = hashlib.sha256(str(alias_row["alias_value"]).strip().encode("utf-8")).hexdigest()
                if not direct_hw_sha:
                    raise PermissionError("Hardware identity is not established for this phone.")
            else:
                require_qualified_physical_transport()
            if disposable_route is None:
                from puma_canvas.test_device_registry import require_current_pledge
                with workbench.transaction() as db:
                    require_current_pledge(db, config.get("device_id") or "", serial=args.device)
        except (PermissionError, LookupError) as err:
            parser.error(str(err))
        except ImportError:
            parser.error("Use the reviewed Canvas installation; the local safety gates are unavailable.")
    preflight_error = _native_chrome_tab_error(config) or _native_parameter_bounds_error(config)
    if not preflight_error and not args.validate and _is_driver_capability(config):
        for step in config.get("steps") or []:
            if step.get("action") == "start_route_with_gpx":
                preflight_error = _validate_live_gpx_file((step.get("arguments") or {}).get("gpx_file"))
                if preflight_error:
                    break
    if preflight_error:
        if args.validate:
            parser.error(preflight_error)
        return _write_preflight_rejection(config, args.output.resolve(), preflight_error)
    bundle_dir = Path(config["bundle_path"]).resolve() if config.get("bundle_path") else None
    repo = args.research_root / "puma"
    for wb_dir in (Path(config.get("workbench_dir") or Path.cwd()), args.research_root / "puma-workbench", args.research_root.parent / "puma-workbench"):
        if wb_dir.is_dir():
            if str(wb_dir) not in sys.path:
                sys.path.insert(0, str(wb_dir))
            break
    with tempfile.TemporaryDirectory(prefix="puma-template-", ignore_cleanup_errors=True) as temp:
        isolation = Path(temp)
        if bundle_dir and bundle_dir.is_dir():
            sys.path.insert(0, str(repo))
            sys.path.insert(0, str(bundle_dir))
        else:
            if not re.fullmatch("[a-f0-9]{40}", config["commit"]):
                parser.error("The template does not specify a valid PUMA commit.")
            archive = isolation / "puma.zip"
            subprocess.run(["git", "-C", str(repo), "archive", "--format=zip", "--output", str(archive),
                            config["commit"], "puma"], check=True, timeout=30)
            with zipfile.ZipFile(archive) as sources:
                sources.extractall(isolation)
            sys.path.insert(0, str(isolation))
        cls = getattr(importlib.import_module(config["module"]), config["class_name"])
        session = _read_only_discord_session(config, dict(config.get("session", {})))
        session.update(config.get("native_session_defaults") or {})
        if str(config.get("platform") or "").strip().lower() == "ios":
            _ios_env_caps = {}
            for _ek, _ck in (
                ("PUMA_IOS_XCODE_ORG_ID", "appium:xcodeOrgId"),
                ("PUMA_IOS_XCODE_SIGNING_ID", "appium:xcodeSigningId"),
                ("PUMA_IOS_UPDATED_WDA_BUNDLE_ID", "appium:updatedWDABundleId"),
            ):
                _ev = str(os.environ.get(_ek) or "").strip()
                if _ev:
                    _ios_env_caps[_ck] = _ev
            if _ios_env_caps:
                _dc = dict(session.get("desired_capabilities") or {})
                for _ck, _ev in _ios_env_caps.items():
                    _dc.setdefault(_ck, _ev)
                session["desired_capabilities"] = _dc
        if reviewed_bench:
            session["desired_capabilities"] = {"appium:systemPort": reviewed_bench["system_port"]}
        if config.get("needs_journal"):
            participants = {key: str(value).casefold() for key, value in session.items() if "username" in key}
            fingerprint = hashlib.sha256(json.dumps(participants, sort_keys=True).encode()).hexdigest()[:20]
            session["journal_dir"] = Path(config["journal_root"]) / config["id"] / fingerprint
        if _is_driver_capability(config):
            _dc_params = inspect.signature(cls).parameters
            _dc_kwargs = dict(session)
            if "appium_server" in _dc_params:
                _dc_kwargs["appium_server"] = config["appium"]
            if "platform" in _dc_params:
                _plat_val = str(config.get("platform") or "android").strip().lower()
                try:
                    from puma.state_graph.puma_driver import Platform
                    _dc_kwargs.setdefault("platform", Platform.IOS if _plat_val == "ios" else Platform.ANDROID)
                except Exception:
                    _dc_kwargs.setdefault("platform", "iOS" if _plat_val == "ios" else "Android")
            if "app_package" in _dc_params:
                inspect.signature(cls).bind(udid=args.device or "validation", app_package="", **_dc_kwargs)
            else:
                inspect.signature(cls).bind(args.device or "validation", **_dc_kwargs)
        else:
            inspect.signature(cls).bind(args.device or "validation", appium_server=config["appium"], **session)
        for step in config["steps"]:
            _bind_action_signature(cls, step, config=config)
        if args.validate:
            print(f"Validated {len(config['steps'])} actions on {config['name']} {config['version']} without a device.")
            return 0
        out_root = args.output.resolve()
        platform_name = str(config.get("platform") or "android").strip().lower()
        if platform_name == "ios":
            # Skip Android ADB shell preflight on iOS; upstream IOSPumaDriver handles app inspection over XCUITest.
            try:
                _check_cancelled(out_root)
            except RunnerCancelledError:
                return _write_preflight_rejection(config, out_root, "Stopped before application startup.", "")
            try:
                return _execute(config, cls, session, args.device, out_root, "", "", direct_hw_sha=direct_hw_sha)
            finally:
                _copy_native_gtl(isolation, out_root)
                logging.shutdown()
        prefix = ["adb", "-s", args.device, "shell"]
        expected_hw_sha = reviewed_bench["hardware_serial_sha256"] if reviewed_bench else direct_hw_sha
        if expected_hw_sha:
            try:
                hardware = subprocess.check_output(
                    [*prefix, "getprop", "ro.serialno"], text=True, encoding="utf-8", timeout=8,
                ).strip()
            except (OSError, UnicodeError, subprocess.SubprocessError):
                hardware = ""
            if not hardware:
                try:
                    boot_hw = subprocess.check_output(
                        [*prefix, "getprop", "ro.boot.serialno"], text=True, encoding="utf-8", timeout=8,
                    ).strip()
                except (OSError, UnicodeError, subprocess.SubprocessError):
                    boot_hw = ""
                if boot_hw and boot_hw.casefold() not in {"unknown", "0123456789abcdef", "0000000000000000", "emulator", "none", "null"}:
                    hardware = boot_hw
            if not hardware or hashlib.sha256(hardware.encode("utf-8")).hexdigest() != expected_hw_sha:
                return _write_preflight_rejection(
                    config, args.output.resolve(), "The selected phone no longer matches its independently reviewed hardware identity.",
                )
        if _is_driver_capability(config):
            # Driver capabilities have no target app package to pin via dumpsys package.
            observed = ""
            observed_build = ""
        else:
            package = subprocess.check_output([*prefix, "dumpsys", "package", config["package"]],
                                              text=True, encoding="utf-8", errors="replace", timeout=15)
            from puma_canvas.observer_collector import parse_dumpsys_package_version
            parsed_pkg = parse_dumpsys_package_version(package)
            req_ver = bool((config.get("policies") or {}).get("require_app_version", True))
            observed = parsed_pkg["version_name"] if parsed_pkg["found"] else ""
            observed_build = parsed_pkg["version_code"] if parsed_pkg["found"] else ""
            if not observed or (req_ver and observed != config["version"]):
                return _write_preflight_rejection(
                    config, out_root, f"Install {config['name']} {config['version']} on the selected device.", observed,
                    observed_build=observed_build,
                )
            target = config.get("exploratory_target_installation")
            if target:
                target_package = subprocess.check_output(
                    ["adb", "-s", target["serial"], "shell", "dumpsys", "package", config["package"]],
                    text=True, encoding="utf-8", errors="replace", timeout=15,
                )
                if not _matches_exploratory_installation(target_package, target):
                    return _write_preflight_rejection(
                        config, out_root, "Target installation changed after exploratory authorisation.", observed,
                        observed_build=observed_build,
                    )
            approved = config.get("exploratory_installation")
            if approved and not _matches_exploratory_installation(package, approved):
                return _write_preflight_rejection(
                    config, out_root, "Installed application changed after exploratory authorisation.", observed,
                    observed_build=observed_build,
                )
        android = subprocess.check_output([*prefix, "getprop", "ro.build.version.release"], text=True, timeout=10).strip()
        try:
            _check_cancelled(out_root)
        except RunnerCancelledError:
            return _write_preflight_rejection(
                config, out_root, "Stopped before application startup.", observed, observed_build=observed_build,
            )
        if reviewed_bench:
            config["_private_normal_bench_context"] = reviewed_bench
        try:
            return _execute(
                config, cls, session, args.device, out_root, observed, android,
                direct_hw_sha=direct_hw_sha, observed_build=observed_build,
            )
        finally:
            _copy_native_gtl(isolation, out_root)
            logging.shutdown()
