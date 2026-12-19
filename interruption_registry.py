"""Declarative, versioned multi-signal interruption registry with deterministic safety precedence."""

from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path
from typing import Any

import workbench as wb

SENSITIVE_CATEGORIES = frozenset({"permissions", "consent", "payments", "session", "account", "security"})
SAFE_CATEGORIES = frozenset({"notifications", "default_app", "whats_new", "onboarding", "updates", "app_popup", "keyboard"})
ALL_CATEGORIES = SENSITIVE_CATEGORIES | SAFE_CATEGORIES

SAFE_STRATEGIES = frozenset({"dismiss", "deny", "click_selector", "click_label", "press_back", "close_keyboard", "stop", "manual"})
SENSITIVE_GRANT_STRATEGIES = frozenset({"allow", "grant", "accept", "consent"})
ALL_STRATEGIES = SAFE_STRATEGIES | SENSITIVE_GRANT_STRATEGIES

FORBIDDEN_GRANT_LABELS = frozenset({
    "allow", "grant", "turn on", "turn on notifications", "set as default", "yes", "ok",
    "accept", "continue", "agree", "allow all", "allow while using the app", "always allow",
    "pay", "purchase", "subscribe", "confirm payment", "confirm", "delete", "erase",
})

TRUST_RANK = {
    "operator_approved": 40,
    "ai_proposed_approved": 35,
    "builtin": 30,
    "reviewed_bundle": 20,
    "untrusted_bundle": 0,
    "ai_proposed_pending": 0,
}


def registry_path() -> Path:
    return wb.DATA / "interruption_registry.json"


def _builtin_rules() -> list[dict[str, Any]]:
    """Seed deterministic versioned built-in rules covering Android/iOS OS & observed app interruptions."""
    return [
        {
            "rule_id": "builtin-android-perm-dialog",
            "rule_version": 1,
            "platform": "android",
            "category": "permissions",
            "side_effect_risk": "permission_grant",
            "requires_explicit_authorisation": True,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": ["com.android.permissioncontroller", "com.google.android.permissioncontroller", "com.android.packageinstaller"],
                "resource_ids": [
                    "com.android.permissioncontroller:id/permission_message",
                    "com.android.permissioncontroller:id/permission_allow_button",
                    "com.android.permissioncontroller:id/permission_allow_foreground_only_button",
                    "com.android.permissioncontroller:id/permission_deny_button",
                ],
                "text_patterns": [r"(?i)allow .+ to (?:access|take|record|manage|make|send(?! you notifications))"],
                "hierarchy_signature": {"min_clickable": 2, "excluded_text_patterns": [r"(?i)send you notifications"]},
            },
            "resolution": {
                "strategy": "stop",
                "selectors": ["//*[@resource-id='com.android.permissioncontroller:id/permission_deny_button' or @text=\"Don't allow\" or @text='Deny']"],
                "allow_back": False,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-android-notif-perm",
            "rule_version": 1,
            "platform": "android",
            "category": "notifications",
            "side_effect_risk": "benign_dismiss",
            "requires_explicit_authorisation": False,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": ["com.android.permissioncontroller", "com.google.android.permissioncontroller"],
                "resource_ids": ["com.android.permissioncontroller:id/permission_message"],
                "text_patterns": [r"(?i)allow .+ to send you notifications"],
                "hierarchy_signature": {"min_clickable": 2},
            },
            "resolution": {
                "strategy": "deny",
                "selectors": ["//*[@resource-id='com.android.permissioncontroller:id/permission_deny_button' or @text=\"Don't allow\" or @text='Deny']"],
                "allow_back": False,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-firefox-notif-promo",
            "rule_version": 1,
            "platform": "android",
            "category": "notifications",
            "side_effect_risk": "benign_dismiss",
            "requires_explicit_authorisation": False,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "firefox", "package": "org.mozilla.firefox", "app_version_spec": "160.0.1", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": ["org.mozilla.firefox"],
                "resource_ids": [],
                "text_patterns": [r"(?i)notifications help you stay safer with firefox", r"(?i)turn on notifications"],
                "hierarchy_signature": {"min_clickable": 2},
            },
            "resolution": {
                "strategy": "click_label",
                "selectors": ["Not now", "No thanks", "Don't allow"],
                "allow_back": True,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-default-app-prompt",
            "rule_version": 1,
            "platform": "android",
            "category": "default_app",
            "side_effect_risk": "benign_dismiss",
            "requires_explicit_authorisation": False,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": ["android", "com.android.settings", "org.mozilla.firefox", "com.android.chrome"],
                "resource_ids": ["android:id/button2"],
                "text_patterns": [r"(?i)set .+ as your default", r"(?i)open all your links with built-in privacy", r"(?i)make .+ your default"],
                "hierarchy_signature": {"min_clickable": 1},
            },
            "resolution": {
                "strategy": "click_label",
                "selectors": ["Cancel", "Not now", "Skip", "No thanks"],
                "allow_back": True,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-whats-new",
            "rule_version": 1,
            "platform": "android",
            "category": "whats_new",
            "side_effect_risk": "benign_dismiss",
            "requires_explicit_authorisation": False,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": [],
                "resource_ids": [],
                "text_patterns": [r"(?i)what'?s new", r"(?i)release notes"],
                "hierarchy_signature": {"min_clickable": 1},
            },
            "resolution": {
                "strategy": "click_label",
                "selectors": ["Close", "Not now", "Got it", "Skip"],
                "allow_back": True,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-updates",
            "rule_version": 1,
            "platform": "android",
            "category": "updates",
            "side_effect_risk": "benign_dismiss",
            "requires_explicit_authorisation": False,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": [],
                "resource_ids": [],
                "text_patterns": [r"(?i)update available", r"(?i)new version available", r"(?i)app update"],
                "hierarchy_signature": {"min_clickable": 1},
            },
            "resolution": {
                "strategy": "click_label",
                "selectors": ["Not now", "Later", "Skip", "No thanks", "Dismiss update dialog"],
                "allow_back": True,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-onboarding",
            "rule_version": 2,
            "platform": "android",
            "category": "onboarding",
            "side_effect_risk": "benign_dismiss",
            "requires_explicit_authorisation": False,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "firefox", "package": "org.mozilla.firefox", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": [],
                "resource_ids": [],
                "text_patterns": [r"(?im)^welcome to firefox\s*$"],
                "hierarchy_signature": {"min_clickable": 1},
            },
            "resolution": {
                "strategy": "click_label",
                "selectors": ["Not now", "Skip", "No thanks", "Use without an account"],
                "allow_back": False,
                "max_repeats_per_run": 2,
            },
            "verification": {"must_disappear": True, "require_screen_hash_change": True, "recheck_state_graph": True},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-consent-ad-tier",
            "rule_version": 1,
            "platform": "*",
            "category": "consent",
            "side_effect_risk": "consent_acceptance",
            "requires_explicit_authorisation": True,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": [],
                "resource_ids": [],
                "text_patterns": [r"(?i)choose your ad experience", r"(?i)pick your plan", r"(?i)personalised ads", r"(?i)privacy choices"],
                "hierarchy_signature": {"min_clickable": 1},
            },
            "resolution": {
                "strategy": "stop",
                "selectors": [],
                "allow_back": False,
                "max_repeats_per_run": 1,
            },
            "verification": {"must_disappear": False, "require_screen_hash_change": False, "recheck_state_graph": False},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
        {
            "rule_id": "builtin-session-expired",
            "rule_version": 1,
            "platform": "*",
            "category": "session",
            "side_effect_risk": "session_change",
            "requires_explicit_authorisation": True,
            "trust_level": "builtin",
            "enabled": True,
            "scope": {"app_id": "*", "package": "*", "app_version_spec": "*", "device_id": "*", "account_id": "*"},
            "signals": {
                "package_names": [],
                "resource_ids": [],
                "text_patterns": [r"(?i)session expired", r"(?i)sign in required", r"(?i)verify it'?s you", r"(?i)log in again", r"(?i)two-factor"],
                "hierarchy_signature": {"min_clickable": 1},
            },
            "resolution": {
                "strategy": "stop",
                "selectors": [],
                "allow_back": False,
                "max_repeats_per_run": 1,
            },
            "verification": {"must_disappear": False, "require_screen_hash_change": False, "recheck_state_graph": False},
            "provenance": {"source": "builtin", "approved_by": "system", "approved_at": "2026-01-01T00:00:00Z"},
            "revisions": [],
        },
    ]


def selector_has_forbidden_grant(selector: str) -> bool:
    low = str(selector or "").strip().lower()
    if not low:
        return False
    if "permission_allow" in low:
        return True
    if low in FORBIDDEN_GRANT_LABELS:
        return True
    return any(re.search(rf"@(?:text|content-desc)=['\"]{re.escape(lbl)}['\"]", low) for lbl in FORBIDDEN_GRANT_LABELS)


def normalize_rule(raw: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a declarative interruption rule, enforcing safety constraints."""
    cat = str(raw.get("category") or "app_popup").strip().lower()
    if cat not in ALL_CATEGORIES:
        raise ValueError(f"Unsupported interruption category '{cat}'.")
    raw_scope = raw.get("scope") if isinstance(raw.get("scope"), dict) else {}
    scope = {
        "app_id": str(raw_scope.get("app_id") or "*"),
        "package": str(raw_scope.get("package") or "*"),
        "app_version_spec": str(raw_scope.get("app_version_spec") or "*"),
        "device_id": str(raw_scope.get("device_id") or "*"),
        "account_id": str(raw_scope.get("account_id") or "*"),
    }
    raw_sig = raw.get("signals") if isinstance(raw.get("signals"), dict) else {}
    signals = {
        "package_names": [str(x).strip() for x in (raw_sig.get("package_names") or []) if str(x).strip()],
        "activity_patterns": [str(x).strip() for x in (raw_sig.get("activity_patterns") or []) if str(x).strip()],
        "resource_ids": [str(x).strip() for x in (raw_sig.get("resource_ids") or []) if str(x).strip()],
        "text_patterns": [str(x).strip() for x in (raw_sig.get("text_patterns") or []) if str(x).strip()],
        "hierarchy_signature": dict(raw_sig.get("hierarchy_signature") or {}),
    }
    raw_res = raw.get("resolution") if isinstance(raw.get("resolution"), dict) else {}
    strat = str(raw_res.get("strategy") or "stop").strip().lower()
    if strat not in ALL_STRATEGIES:
        raise ValueError(f"Unsupported resolution strategy '{strat}'.")
    selectors = [str(s).strip() for s in (raw_res.get("selectors") or []) if str(s).strip()]

    prov = dict(raw.get("provenance") or {})
    auth_ref = str(prov.get("authorisation_ref") or "").strip()
    trust = str(raw.get("trust_level") or prov.get("source") or "operator_approved")
    if trust not in TRUST_RANK:
        trust = "untrusted_bundle"

    is_sensitive = cat in SENSITIVE_CATEGORIES
    if strat in SENSITIVE_GRANT_STRATEGIES or any(selector_has_forbidden_grant(s) for s in selectors):
        if not auth_ref:
            raise PermissionError(
                f"Sensitive grant resolution for category '{cat}' requires explicit authorisation_ref; blanket grants are prohibited."
            )
    if is_sensitive and scope["app_id"] == "*" and strat not in {"stop", "manual", "deny"} and not auth_ref:
        raise PermissionError(f"Cannot create global permissive rule for sensitive category '{cat}'.")

    # Sensitive or app-specific operator rules must bind to an explicit version or narrow scope unless strictly non-mutating safe global stop/deny
    if is_sensitive and strat in SENSITIVE_GRANT_STRATEGIES and scope["app_version_spec"] == "*":
        raise ValueError("Authorised sensitive-grant rules cannot extrapolate indefinitely across '*' versions.")

    side_risk = str(raw.get("side_effect_risk") or (
        "permission_grant" if cat == "permissions" else
        "consent_acceptance" if cat == "consent" else
        "session_change" if cat == "session" else
        "account_or_billing" if cat in {"account", "payments", "security"} else
        "benign_dismiss"
    ))
    return {
        "rule_id": str(raw.get("rule_id") or f"ir-{uuid.uuid4().hex[:10]}"),
        "rule_version": max(1, int(raw.get("rule_version") or 1)),
        "platform": str(raw.get("platform") or "android").lower(),
        "category": cat,
        "side_effect_risk": side_risk,
        "requires_explicit_authorisation": bool(raw.get("requires_explicit_authorisation", is_sensitive)),
        "trust_level": trust,
        "enabled": bool(raw.get("enabled", True)),
        "scope": scope,
        "signals": signals,
        "resolution": {
            "strategy": strat,
            "selectors": selectors,
            "allow_back": bool(raw_res.get("allow_back", False)) if not is_sensitive else False,
            "max_repeats_per_run": max(1, min(5, int(raw_res.get("max_repeats_per_run") or 2))),
        },
        "verification": {
            "must_disappear": bool((raw.get("verification") or {}).get("must_disappear", True)),
            "require_screen_hash_change": bool((raw.get("verification") or {}).get("require_screen_hash_change", True)),
            "recheck_state_graph": bool((raw.get("verification") or {}).get("recheck_state_graph", True)),
        },
        "provenance": {
            "source": str(prov.get("source") or trust),
            "approved_by": str(prov.get("approved_by") or ""),
            "approved_at": str(prov.get("approved_at") or ""),
            "authorisation_ref": auth_ref,
            "notes": str(prov.get("notes") or "")[:400],
            "classifier_meta": prov.get("classifier_meta") if isinstance(prov.get("classifier_meta"), dict) else {},
        },
        "revisions": list(raw.get("revisions") or []),
    }


def load_registry() -> dict[str, Any]:
    """Read persisted rules; a fresh profile uses built-ins without a write."""
    p = registry_path()
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"schema_version": 1, "registry_version": 1, "rules": _builtin_rules()}
    rules = raw.get("rules") or []
    # Existing databases contain the original broad built-in. Replace that
    # version at load time, preserving operator rules and later revisions.
    onboarding = next(r for r in _builtin_rules() if r["rule_id"] == "builtin-onboarding")
    rules = [
        {**onboarding, "enabled": r.get("enabled", True)}
        if isinstance(r, dict) and r.get("rule_id") == onboarding["rule_id"]
        and r.get("trust_level") == "builtin" and r.get("rule_version", 1) == 1
        else r for r in rules
    ]
    return {
        "schema_version": int(raw.get("schema_version") or 1),
        "registry_version": int(raw.get("registry_version") or 1),
        "rules": [r for r in rules if isinstance(r, dict)],
    }


def save_registry(data: dict[str, Any]) -> dict[str, Any]:
    p = registry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    finally:
        tmp.unlink(missing_ok=True)
    return data


def upsert_rule(raw_rule: dict[str, Any], *, actor: str = "operator", reason: str = "") -> dict[str, Any]:
    """Add or version-bump a rule cleanly with full revision snapshot history."""
    reg = load_registry()
    norm = normalize_rule(raw_rule)
    if not norm["provenance"]["approved_at"] and norm["trust_level"] in {"operator_approved", "ai_proposed_approved", "reviewed_bundle"}:
        norm["provenance"]["approved_at"] = wb.now()
    if not norm["provenance"]["approved_by"]:
        norm["provenance"]["approved_by"] = actor

    rules = list(reg["rules"])
    existing_idx = next((i for i, r in enumerate(rules) if r["rule_id"] == norm["rule_id"]), None)
    if existing_idx is not None:
        prev = rules[existing_idx]
        prev_snap = copy.deepcopy(prev)
        revs = list(prev.get("revisions") or [])
        prev_snap.pop("revisions", None)
        revs.append({
            "version": int(prev.get("rule_version") or 1),
            "updated_at": wb.now(),
            "actor": actor,
            "change_reason": reason or "Updated rule",
            "snapshot": prev_snap,
        })
        norm["rule_version"] = int(prev.get("rule_version") or 1) + 1
        norm["revisions"] = revs
        rules[existing_idx] = norm
    else:
        rules.append(norm)

    reg["rules"] = rules
    reg["registry_version"] = int(reg.get("registry_version") or 1) + 1
    save_registry(reg)
    return norm


def approve_rule(rule_id: str, *, actor: str = "operator", authorisation_ref: str = "", notes: str = "") -> dict[str, Any]:
    """Promote an untrusted bundle rule or pending AI proposal after operator review."""
    reg = load_registry()
    cur = next((r for r in reg["rules"] if r["rule_id"] == rule_id), None)
    if not cur:
        raise LookupError(f"Interruption rule '{rule_id}' not found.")
    updated = copy.deepcopy(cur)
    if cur.get("trust_level") == "untrusted_bundle":
        updated["trust_level"] = "reviewed_bundle"
    elif str(cur.get("trust_level") or "").startswith("ai_"):
        updated["trust_level"] = "ai_proposed_approved"
    else:
        updated["trust_level"] = "operator_approved"
    updated.setdefault("provenance", {})
    updated["provenance"]["approved_by"] = actor
    updated["provenance"]["approved_at"] = wb.now()
    if authorisation_ref:
        updated["provenance"]["authorisation_ref"] = authorisation_ref
    if notes:
        updated["provenance"]["notes"] = notes
    return upsert_rule(updated, actor=actor, reason=notes or "Operator approved rule")


def rollback_rule(rule_id: str, target_version: int, *, actor: str = "operator") -> dict[str, Any]:
    """Roll a rule back to a recorded historical revision (recording a new monotonic revision number)."""
    reg = load_registry()
    cur = next((r for r in reg["rules"] if r["rule_id"] == rule_id), None)
    if not cur:
        raise LookupError(f"Interruption rule '{rule_id}' not found.")
    snap = next((rv["snapshot"] for rv in (cur.get("revisions") or []) if int(rv["version"]) == int(target_version)), None)
    if not snap:
        raise LookupError(f"Revision v{target_version} not found for rule '{rule_id}'.")
    restored = copy.deepcopy(snap)
    restored["rule_id"] = rule_id
    return upsert_rule(restored, actor=actor, reason=f"Rollback to v{target_version}")


def import_bundle_rules(app_id: str, package: str, bundle_rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Register bundle interruption rules as UNTRUSTED until reviewed by an operator."""
    out = []
    for idx, raw in enumerate(bundle_rules or [], 1):
        if not isinstance(raw, dict):
            continue
        r = copy.deepcopy(raw)
        r.setdefault("rule_id", f"bundle-{app_id}-{idx}")
        r["trust_level"] = "untrusted_bundle"
        r.setdefault("scope", {})
        r["scope"].setdefault("app_id", app_id)
        if package and r["scope"].get("package", "*") == "*":
            r["scope"]["package"] = package
        r.setdefault("provenance", {})["source"] = "untrusted_bundle"
        out.append(upsert_rule(r, actor="bundle_import", reason=f"Imported with {app_id} (requires review)"))
    return out


def _scope_matches(rule: dict[str, Any], ctx: dict[str, str]) -> tuple[bool, int, bool]:
    """Return (scope_matches, specificity_score, version_reverification_needed)."""
    if not rule.get("enabled", True):
        return False, 0, False
    plat = str(rule.get("platform") or "*")
    if plat != "*" and ctx.get("platform") and plat != ctx["platform"]:
        return False, 0, False
    sc = rule.get("scope") or {}
    spec = 0
    for key in ("app_id", "package", "device_id", "account_id"):
        want = str(sc.get(key) or "*")
        have = str(ctx.get(key) or "")
        if want != "*":
            if not have or want != have:
                return False, 0, False
            spec += 2
    ver_want = str(sc.get("app_version_spec") or "*")
    ver_have = str(ctx.get("app_version") or "")
    reverify = False
    if ver_want != "*":
        if ver_have and ver_want == ver_have:
            spec += 3
        elif ver_have:
            # Rule scoped to a different app version MUST NOT silently apply cleanly without re-verification
            reverify = True
    return True, spec, reverify


def evaluate_screen_rules(
    snapshot: dict[str, Any],
    context: dict[str, str],
    policy: dict[str, str] | None = None,
    extra_rules: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deterministically match UI snapshot against active registry rules & apply safety-first precedence."""
    reg = load_registry()
    all_rules = list(reg["rules"]) + list(extra_rules or [])
    pol = dict(policy or {})
    pkg_now = str(snapshot.get("package") or "")
    act_now = str(snapshot.get("activity") or "")
    nodes = snapshot.get("nodes") or []
    rids = {str(n.get("rid") or "") for n in nodes if n.get("rid")}
    text_now = str(snapshot.get("combined_text") or "")
    clickable_count = sum(1 for n in nodes if n.get("clickable"))

    candidates = []
    for r in all_rules:
        ok_scope, spec, reverify = _scope_matches(r, context)
        if not ok_scope:
            continue
        scope_package = (r.get("scope") or {}).get("package")
        if scope_package not in {None, "", "*"} and pkg_now != scope_package:
            continue
        sigs = r.get("signals") or {}
        matched_signals: list[str] = []
        sig_pkgs = sigs.get("package_names") or []
        if sig_pkgs and pkg_now in sig_pkgs:
            matched_signals.append(f"package:{pkg_now}")
        for ap in (sigs.get("activity_patterns") or []):
            if act_now and re.search(ap, act_now):
                matched_signals.append(f"activity:{ap}")
        matched_rids = [rid for rid in (sigs.get("resource_ids") or []) if rid in rids]
        for rid in matched_rids:
            matched_signals.append(f"resource_id:{rid}")
        matched_texts = []
        for tp in (sigs.get("text_patterns") or []):
            m = re.search(tp, text_now)
            if m:
                matched_texts.append(m.group(0)[:80])
                matched_signals.append(f"text:{tp}")
        hsig = sigs.get("hierarchy_signature") or {}
        if any(re.search(ep, text_now) for ep in (hsig.get("excluded_text_patterns") or [])):
            continue
        min_click = int(hsig.get("min_clickable") or 0)
        if min_click > 0 and clickable_count >= min_click and (matched_rids or matched_texts):
            matched_signals.append(f"structure:clickable>={min_click}")

        # Require multi-signal recognition for permissive dismissals; allow single strong signal for mandatory sensitive safety rules
        strong_sig = len(matched_signals) >= 2 or bool(matched_rids) or (r["category"] in SENSITIVE_CATEGORIES and bool(matched_texts))
        if not strong_sig:
            continue

        trust = str(r.get("trust_level") or "untrusted_bundle")
        untrusted = TRUST_RANK.get(trust, 0) <= 0
        cat = r["category"]
        configured_pol = str(pol.get(cat) or r["resolution"]["strategy"]).lower()
        is_sensitive = cat in SENSITIVE_CATEGORIES or r.get("requires_explicit_authorisation")
        auth_ref = str((r.get("provenance") or {}).get("authorisation_ref") or context.get("authorisation_ref") or "")

        # Mandatory safety precedence: safety stops, missing auth, untrusted bundles, and version drift block convenience actions
        blocked_reason = ""
        effective_action = configured_pol
        if untrusted:
            blocked_reason = f"Untrusted bundle rule '{r['rule_id']}' requires operator approval before execution."
            effective_action = "stop"
        elif reverify:
            blocked_reason = f"Rule '{r['rule_id']}' verified for app version '{r['scope']['app_version_spec']}', invalid under '{context.get('app_version')}'."
            effective_action = "stop"
        elif is_sensitive and effective_action in {"allow", "grant", "accept", "consent", "dismiss"} and not auth_ref:
            if cat == "permissions":
                effective_action = "stop" if configured_pol in {"stop", "manual"} else configured_pol
            elif cat != "notifications":
                blocked_reason = f"Category '{cat}' requires explicit operator authorisation."
                effective_action = "stop"
        elif configured_pol in {"stop", "manual"}:
            blocked_reason = f"Operator policy '{configured_pol}' halts on category '{cat}'."

        safety_rank = 100 if (effective_action in {"stop", "manual"} or blocked_reason) else 10
        candidates.append({
            "rule": r,
            "rule_id": r["rule_id"],
            "rule_version": r["rule_version"],
            "category": cat,
            "trust_level": trust,
            "registry_version": reg["registry_version"],
            "matched_signals": matched_signals,
            "matched_title": matched_texts[0] if matched_texts else (matched_rids[0] if matched_rids else r["rule_id"]),
            "effective_action": effective_action,
            "blocked_reason": blocked_reason,
            "reverification_required": reverify,
            "untrusted_blocked": untrusted,
            "authorisation_ref": auth_ref,
            "_sort_key": (safety_rank, TRUST_RANK.get(trust, 0), spec, len(matched_signals), r["rule_version"]),
        })

    if not candidates:
        return {"matched": False, "registry_version": reg["registry_version"], "winner": None, "candidates": []}

    candidates.sort(key=lambda c: c["_sort_key"], reverse=True)
    winner = dict(candidates[0])
    winner.pop("_sort_key", None)
    summaries = [
        {
            "rule_id": c["rule_id"], "rule_version": c["rule_version"], "category": c["category"],
            "trust_level": c["trust_level"], "effective_action": c["effective_action"],
            "matched_signals": c["matched_signals"], "blocked_reason": c["blocked_reason"],
        }
        for c in candidates
    ]
    return {
        "matched": True,
        "registry_version": reg["registry_version"],
        "winner": winner,
        "candidates": summaries,
    }
