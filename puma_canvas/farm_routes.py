"""HTTP route dispatcher for PUMA Farm compatibility, APK install, and reconnect routes.

Mounted cleanly from ``server.py`` via:
    if farm_routes.handle_get(self, route, query):
        return
    if farm_routes.handle_post(self, route, body):
        return
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote

from puma_canvas import farm_service

_GET_DEVICE_COMPAT_RE = re.compile(r"/api/farm/devices/([^/]+)/compatibility")
_POST_INSTALL_APK_RE = re.compile(r"/api/farm/devices/([^/]+)/install-apk")
_POST_RECONNECT_RE = re.compile(r"/api/farm/devices/([^/]+)/reconnect")


def _parse_app_ids(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(x).strip() for x in raw if str(x).strip()]
    if isinstance(raw, str):
        return [part.strip() for part in raw.split(",") if part.strip()]
    return []


def handle_get(handler: Any, route: str, query: dict[str, Any] | None = None) -> bool:
    """Handle Farm compatibility GET routes. Returns True when matched."""
    q = query if isinstance(query, dict) else {}

    m_compat = _GET_DEVICE_COMPAT_RE.fullmatch(route)
    if m_compat:
        dev_id = unquote(m_compat.group(1))
        classification = str(q.get("classification") or "").strip()
        app_id = str(q.get("app_id") or "").strip()
        handler._json(
            farm_service.list_compatibility_matrix(
                dev_id,
                classification=classification,
                app_id=app_id,
            )
        )
        return True

    if route == "/api/farm/compatibility/matrix":
        dev_id = str(q.get("device_id") or "").strip()
        classification = str(q.get("classification") or "").strip()
        app_id = str(q.get("app_id") or "").strip()
        handler._json(
            farm_service.list_compatibility_matrix(
                dev_id,
                classification=classification,
                app_id=app_id,
            )
        )
        return True

    if route == "/api/farm/compatibility/readiness":
        dev_id = str(q.get("device_id") or "").strip()
        if not dev_id:
            raise ValueError("device_id is required.")
        app_ids = _parse_app_ids(q.get("app_ids") or q.get("apps") or "")
        handler._json(farm_service.get_compatibility_readiness_issues(dev_id, app_ids))
        return True

    return False


def handle_post(handler: Any, route: str, body: dict[str, Any] | None = None) -> bool:
    """Handle Farm compatibility, APK install, and reconnect POST routes. Returns True when matched."""
    payload = body if isinstance(body, dict) else {}

    if route == "/api/farm/compatibility/record":
        dev_id = str(payload.get("device_id") or "").strip()
        app_id = str(payload.get("app_id") or "").strip()
        if not dev_id:
            raise ValueError("device_id is required.")
        if not app_id:
            raise ValueError("app_id is required.")
        raw_passed = payload.get("passed")
        if raw_passed is not None and not isinstance(raw_passed, bool):
            raise ValueError("passed must be a boolean or null.")
        sup_actions = payload.get("supported_actions")
        if sup_actions is not None and not isinstance(sup_actions, list):
            raise ValueError("supported_actions must be a list.")
        prep_reqs = payload.get("prep_requirements")
        if prep_reqs is not None and not isinstance(prep_reqs, list):
            raise ValueError("prep_requirements must be a list.")
        adapters = payload.get("adapters_applied")
        if adapters is not None and not isinstance(adapters, list):
            raise ValueError("adapters_applied must be a list.")
        record, created = farm_service.record_compatibility_result(
            dev_id,
            app_id,
            action_id=str(payload.get("action_id") or ""),
            passed=raw_passed,
            package_name=str(payload.get("package_name") or ""),
            installed_version=str(payload.get("installed_version") or ""),
            reference_version=str(payload.get("reference_version") or ""),
            supported_actions=sup_actions,
            prep_requirements=prep_reqs,
            limitations=str(payload.get("limitations") or ""),
            error_text=str(payload.get("error_text") or ""),
            page_source=str(payload.get("page_source") or ""),
            diagnostic_category=str(payload.get("diagnostic_category") or ""),
            diagnostic_summary=str(payload.get("diagnostic_summary") or ""),
            diagnostic_technical=str(payload.get("diagnostic_technical") or ""),
            adapters_applied=adapters,
            verified_incompatibility=payload.get("verified_incompatibility") is True,
            explicit_classification=str(payload.get("classification") or ""),
            tested_config=payload.get("tested_config") if isinstance(payload.get("tested_config"), dict) else None,
            actor=str(payload.get("actor") or "practitioner"),
        )
        handler._json({"record": record, "created": created}, 201 if created else 200)
        return True

    if route == "/api/farm/compatibility/readiness":
        dev_id = str(payload.get("device_id") or "").strip()
        if not dev_id:
            raise ValueError("device_id is required.")
        app_ids = _parse_app_ids(payload.get("app_ids") or payload.get("apps") or [])
        action_map = payload.get("action_map") if isinstance(payload.get("action_map"), dict) else None
        handler._json(
            farm_service.get_compatibility_readiness_issues(
                dev_id,
                app_ids,
                action_map=action_map,
            )
        )
        return True

    m_apk = _POST_INSTALL_APK_RE.fullmatch(route)
    if m_apk:
        server_obj = getattr(handler, "server", None)
        if server_obj is not None and getattr(server_obj, "preview", False):
            raise PermissionError("APK installation is disabled in demonstration mode.")
        dev_id = unquote(m_apk.group(1))
        apk_path = str(payload.get("apk_path") or "").strip()
        allow_physical = payload.get("allow_physical") is True
        replace = payload.get("replace", True) is not False
        actor = str(payload.get("actor") or "practitioner")
        handler._json(
            farm_service.install_local_apk(
                dev_id,
                apk_path,
                allow_physical=allow_physical,
                replace=replace,
                actor=actor,
            )
        )
        return True

    m_reconnect = _POST_RECONNECT_RE.fullmatch(route)
    if m_reconnect:
        server_obj = getattr(handler, "server", None)
        if server_obj is not None and getattr(server_obj, "preview", False):
            raise PermissionError("ADB reconnect is disabled in demonstration mode.")
        dev_id = unquote(m_reconnect.group(1))
        actor = str(payload.get("actor") or "practitioner")
        handler._json(farm_service.reconnect_device(dev_id, actor=actor))
        return True

    return False


__all__ = ["handle_get", "handle_post"]
