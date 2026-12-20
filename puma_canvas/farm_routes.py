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
_GET_ENV_TRANSITIONS_RE = re.compile(r"/api/farm/devices/([^/]+)/environment-transitions")
_POST_INSTALL_APK_RE = re.compile(r"/api/farm/devices/([^/]+)/install-apk")
_POST_RECONNECT_RE = re.compile(r"/api/farm/devices/([^/]+)/reconnect")
_POST_ENV_TRANSITIONS_RE = re.compile(r"/api/farm/devices/([^/]+)/environment-transitions")
_POST_POPULATE_PREVIEW_RE = re.compile(r"/api/farm/devices/([^/]+)/populate/preview")
_POST_POPULATE_EXECUTE_RE = re.compile(r"/api/farm/devices/([^/]+)/populate/execute")
_POST_POPULATE_VERIFY_RE = re.compile(r"/api/farm/devices/([^/]+)/populate/verify")
_POST_POPULATE_REMOVE_RE = re.compile(r"/api/farm/devices/([^/]+)/populate/remove")
_POST_READINESS_REFRESH_RE = re.compile(r"/api/farm/devices/([^/]+)/readiness/refresh")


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

    m_trans = _GET_ENV_TRANSITIONS_RE.fullmatch(route)
    if m_trans:
        dev_id = unquote(m_trans.group(1))
        raw_limit = q.get("limit")
        limit = int(raw_limit) if raw_limit is not None and str(raw_limit).strip().isdigit() else 100
        transitions = farm_service.list_environment_transitions(dev_id, limit=limit)
        handler._json({"device_id": dev_id, "transitions": transitions, "count": len(transitions)})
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

    m_trans_post = _POST_ENV_TRANSITIONS_RE.fullmatch(route)
    if m_trans_post:
        dev_id = unquote(m_trans_post.group(1))
        event_type = str(payload.get("event_type") or "").strip()
        if not event_type:
            raise ValueError("event_type is required.")
        rec = farm_service.record_environment_transition(
            dev_id,
            event_type,
            snapshot_name=str(payload.get("snapshot_name") or ""),
            details=payload.get("details") if isinstance(payload.get("details"), dict) else None,
            actor=str(payload.get("actor") or "practitioner"),
        )
        handler._json({"transition": rec}, 201)
        return True

    m_pop_prev = _POST_POPULATE_PREVIEW_RE.fullmatch(route)
    if m_pop_prev:
        dev_id = unquote(m_pop_prev.group(1))
        bundle_dir = str(payload.get("bundle_dir") or "").strip()
        if not bundle_dir:
            raise ValueError("bundle_dir is required.")
        handler._json(
            farm_service.preview_synthetic_population(
                dev_id,
                bundle_dir,
                include_videos=payload.get("include_videos", True) is not False,
                include_vcf=payload.get("include_vcf", True) is not False,
                include_content_provider_contacts=payload.get("include_content_provider_contacts") is True,
                use_tar_stream=payload.get("use_tar_stream") is True,
                content_origin=str(payload.get("content_origin") or ""),
                confirm_disposable=payload.get("confirm_disposable", True) is not False,
            )
        )
        return True

    m_pop_exec = _POST_POPULATE_EXECUTE_RE.fullmatch(route)
    if m_pop_exec:
        server_obj = getattr(handler, "server", None)
        if server_obj is not None and getattr(server_obj, "preview", False):
            raise PermissionError("Synthetic provisioning is disabled in demonstration mode.")
        dev_id = unquote(m_pop_exec.group(1))
        bundle_dir = str(payload.get("bundle_dir") or "").strip()
        if not bundle_dir:
            raise ValueError("bundle_dir is required.")
        raw_api = payload.get("api_level")
        api_level = int(raw_api) if isinstance(raw_api, int) and not isinstance(raw_api, bool) else None
        handler._json(
            farm_service.execute_synthetic_population(
                dev_id,
                bundle_dir,
                confirm_disposable=payload.get("confirm_disposable") is True,
                include_videos=payload.get("include_videos", True) is not False,
                include_vcf=payload.get("include_vcf", True) is not False,
                include_content_provider_contacts=payload.get("include_content_provider_contacts") is True,
                use_tar_stream=payload.get("use_tar_stream") is True,
                content_origin=str(payload.get("content_origin") or ""),
                index_media=payload.get("index_media", True) is not False,
                api_level=api_level,
                manifest_out_path=str(payload["manifest_out_path"]).strip() if payload.get("manifest_out_path") else None,
                actor=str(payload.get("actor") or "practitioner"),
            )
        )
        return True

    m_pop_ver = _POST_POPULATE_VERIFY_RE.fullmatch(route)
    if m_pop_ver:
        dev_id = unquote(m_pop_ver.group(1))
        manifest = payload.get("manifest")
        if not isinstance(manifest, dict):
            raise ValueError("manifest must be a JSON object.")
        raw_api = payload.get("api_level")
        api_level = int(raw_api) if isinstance(raw_api, int) and not isinstance(raw_api, bool) else None
        handler._json(
            farm_service.verify_synthetic_population(
                dev_id,
                manifest,
                app_package=str(payload.get("app_package") or ""),
                observed_in_app_db=payload.get("observed_in_app_db") is True,
                observation_evidence=str(payload.get("observation_evidence") or ""),
                api_level=api_level,
                actor=str(payload.get("actor") or "practitioner"),
            )
        )
        return True

    m_pop_rm = _POST_POPULATE_REMOVE_RE.fullmatch(route)
    if m_pop_rm:
        server_obj = getattr(handler, "server", None)
        if server_obj is not None and getattr(server_obj, "preview", False):
            raise PermissionError("Synthetic fixture removal is disabled in demonstration mode.")
        dev_id = unquote(m_pop_rm.group(1))
        manifest = payload.get("manifest")
        if not isinstance(manifest, dict):
            raise ValueError("manifest must be a JSON object.")
        raw_api = payload.get("api_level")
        api_level = int(raw_api) if isinstance(raw_api, int) and not isinstance(raw_api, bool) else None
        handler._json(
            farm_service.remove_synthetic_population(
                dev_id,
                manifest,
                confirm_disposable=payload.get("confirm_disposable") is True,
                dry_run=payload.get("dry_run") is True,
                api_level=api_level,
                manifest_out_path=str(payload["manifest_out_path"]).strip() if payload.get("manifest_out_path") else None,
                actor=str(payload.get("actor") or "practitioner"),
            )
        )
        return True

    m_refresh = _POST_READINESS_REFRESH_RE.fullmatch(route)
    if m_refresh:
        dev_id = unquote(m_refresh.group(1))
        handler._json(
            farm_service.refresh_device_readiness(
                dev_id,
                profile_id=str(payload.get("profile_id") or ""),
                probe_adb=payload.get("probe_adb", True) is not False,
                actor=str(payload.get("actor") or "practitioner"),
            )
        )
        return True

    return False


__all__ = ["handle_get", "handle_post"]
