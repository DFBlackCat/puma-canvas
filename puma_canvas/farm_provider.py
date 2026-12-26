"""Farm-backed DeviceProvider implementation for PUMA Canvas."""

from __future__ import annotations

from collections.abc import Sequence
import copy
import shutil
import threading
from typing import Any
import uuid

from puma_canvas import device_provider as dp
from puma_canvas import farm_service


def _to_provider_device(record: dict[str, Any]) -> dict[str, Any]:
    """Adapt a farm_devices record to include standard workbench keys alongside farm fields."""
    avail = str(record.get("availability") or "offline")
    last_state = str((record.get("details") or {}).get("last_state") or "").lower()
    if avail in {"ready", "busy"}:
        state = "device"
    elif last_state:
        state = last_state
    else:
        state = "offline"
    return copy.deepcopy({
        **record,
        "alias": record.get("friendly_name") or record.get("model") or record.get("id") or "",
        "android": record.get("android_version") or "",
        "transport": record.get("connection_type") or "unknown",
        "state": state,
        "battery": record.get("battery_pct"),
        "last_seen": record.get("last_seen_at") or "",
    })


class FarmDeviceProvider(dp.DeviceProvider):
    """DeviceProvider backed by ``puma_canvas.farm_service``."""

    def __init__(self, service: Any = farm_service) -> None:
        self._service = service
        self._lock = threading.Lock()
        self._lease_map: dict[str, tuple[str, ...]] = {}

    def list_devices(self) -> list[dict[str, Any]]:
        """Return saved non-archived farm devices without probing ADB or creating snapshots."""
        farm_all = self._service.list_devices(include_archived=True)
        known_ids = {str(d.get("id") or "") for d in farm_all}
        rows = [_to_provider_device(d) for d in farm_all if not d.get("archived")]
        if self._service is farm_service:
            import workbench as wb
            for wb_dev in (wb.devices() or []):
                did = str(wb_dev.get("id") or "")
                if did and did not in known_ids:
                    rows.append(copy.deepcopy(wb_dev))
                    known_ids.add(did)
        return rows

    def discover_devices(self) -> list[dict[str, Any]]:
        result = self._service.refresh_inventory(probe_adb=True, create_snapshots=True)
        return [_to_provider_device(d) for d in (result.get("devices") or []) if not d.get("archived")]

    def resolve_identity(self, device_ref: str) -> dict[str, Any]:
        ref = str(device_ref or "").strip()
        if not ref:
            raise ValueError("Device reference is required.")

        devices = self._service.list_devices(include_archived=True)
        id_matches = [d for d in devices if str(d.get("id") or "") == ref]
        if len(id_matches) == 1:
            dev = _to_provider_device(id_matches[0])
            return {**dev, "device_id": dev["id"], "matched_by": "device_id"}

        serial_matches = [d for d in devices if str(d.get("serial") or "") == ref]
        if len(serial_matches) > 1:
            raise ValueError(f"Device reference '{ref}' matches multiple farm device records.")
        if len(serial_matches) == 1:
            dev = _to_provider_device(serial_matches[0])
            return {**dev, "device_id": dev["id"], "matched_by": "serial"}

        name_matches = [
            d for d in devices
            if str(d.get("friendly_name") or "").strip().casefold() == ref.casefold()
        ]
        if len(name_matches) > 1:
            raise ValueError(f"Device name '{ref}' matches multiple farm device records.")
        if len(name_matches) == 1:
            dev = _to_provider_device(name_matches[0])
            return {**dev, "device_id": dev["id"], "matched_by": "friendly_name"}

        raise LookupError(f"Device '{ref}' was not found in PUMA Farm.")

    def check_readiness(self, device_ids: Sequence[str]) -> dict[str, Any]:
        ids: list[str] = []
        for raw in device_ids:
            val = str(raw or "").strip()
            if val and val not in ids:
                ids.append(val)

        appium = copy.deepcopy(self._service.appium_status(probe=False))
        checked_at = str(appium.get("checked_at") or dp._utc_now_iso())
        if not ids:
            return {
                "overall": "not_checked",
                "ready": False,
                "appium": appium,
                "devices": {},
                "checked_at": checked_at,
                "blockers": ["No devices were specified."],
            }

        device_reports: dict[str, dict[str, Any]] = {}
        blockers: list[str] = []
        any_blocked = False
        any_needs_prep = False

        for did in ids:
            try:
                resolved = self.resolve_identity(did)
                canonical_id = str(resolved["id"])
                report = self._service.evaluate_prep_profile(canonical_id)
            except LookupError as err:
                any_blocked = True
                msg = str(err)
                blockers.append(msg)
                device_reports[did] = {
                    "device_id": did,
                    "found": False,
                    "online": False,
                    "overall": "blocked",
                    "ready": False,
                    "gates": [],
                    "prep_profile": None,
                    "error": msg,
                }
                continue

            op_state = str(resolved.get("operational_state") or "available").strip().lower()
            overall_state = str(report.get("overall") or "needs_prep")
            is_ready = bool(report.get("ready")) and op_state == "available"
            if op_state != "available":
                overall_state = op_state
                blockers.append(f"Device '{did}' is in '{op_state}' operational state.")
            if overall_state in {"offline", "archived", "quarantined", "maintenance"}:
                any_blocked = True
            elif not is_ready:
                any_needs_prep = True

            device_reports[did] = {
                "device_id": canonical_id,
                "found": True,
                "online": str(resolved.get("availability") or "") in {"ready", "busy"},
                "overall": overall_state,
                "ready": is_ready,
                "gates": copy.deepcopy(report.get("checks") or []),
                "prep_profile": copy.deepcopy(report),
            }

        overall = "blocked" if any_blocked else ("needs_prep" if any_needs_prep else "ready")
        return {
            "overall": overall,
            "ready": overall == "ready",
            "appium": appium,
            "devices": device_reports,
            "checked_at": checked_at,
            "blockers": blockers,
        }

    def get_app_inventory(self, device_id: str) -> list[dict[str, Any]]:
        resolved = self.resolve_identity(device_id)
        return copy.deepcopy(list(resolved.get("packages") or []))

    def acquire_reservation(
        self,
        device_ids: Sequence[str],
        owner: str = "",
    ) -> dp.ReservationLease:
        ids: list[str] = []
        for raw in device_ids:
            val = str(raw or "").strip()
            if val and val not in ids:
                ids.append(val)
        if not ids:
            raise ValueError("Provide at least one device ID to reserve.")

        try:
            resolved = [self.resolve_identity(did) for did in ids]
        except LookupError:
            if self._service is not farm_service:
                raise
            import workbench as wb
            wb_ids = {str(d.get("id") or "") for d in (wb.devices() or [])}
            wb_serials = {str(d.get("serial") or "") for d in (wb.devices() or []) if d.get("serial")}
            if not any(did in wb_ids or did in wb_serials for did in ids):
                raise
            self._service.refresh_inventory(probe_adb=False, create_snapshots=False)
            resolved = [self.resolve_identity(did) for did in ids]
        canonical_ids = tuple(dict.fromkeys(str(item["id"]) for item in resolved))
        serials = tuple(
            dict.fromkeys(
                str(item.get("serial") or "").strip()
                for item in resolved
                if str(item.get("serial") or "").strip()
            )
        )
        clean_owner = str(owner or "canvas").strip() or "canvas"
        acquired: list[dict[str, Any]] = []
        try:
            for cid in canonical_ids:
                acquired.append(self._service.acquire_lease(cid, owner=clean_owner))
        except BaseException:
            for lease_row in reversed(acquired):
                try:
                    self._service.release_lease(lease_row["id"], reason="multi_device_rollback")
                except (LookupError, ValueError):
                    pass
            raise

        lease_id = acquired[0]["id"] if len(acquired) == 1 else f"fgroup-{uuid.uuid4().hex[:12]}"
        farm_lease_ids = tuple(str(item["id"]) for item in acquired)
        fences = {
            str(item["device_id"]): {
                "lease_id": str(item["id"]),
                "appium_port": str(item["appium_port"]) if item.get("appium_port") is not None else "",
                "expires_at": str(item.get("expires_at") or ""),
            }
            for item in acquired
        }
        lease = dp.ReservationLease(
            lease_id=lease_id,
            owner=clean_owner,
            device_ids=canonical_ids,
            serials=serials,
            fences=fences,
            acquired_at=str(acquired[0].get("created_at") or dp._utc_now_iso()),
            provider="farm",
        )
        with self._lock:
            self._lease_map[lease.lease_id] = farm_lease_ids
        return lease

    def release_reservation(self, lease: dp.ReservationLease) -> None:
        if lease is None or not getattr(lease, "lease_id", ""):
            raise ValueError("A valid ReservationLease is required.")
        with self._lock:
            farm_ids = self._lease_map.pop(lease.lease_id, None)
        if not farm_ids:
            fences = getattr(lease, "fences", {}) or {}
            extracted = tuple(
                dict.fromkeys(
                    str(meta.get("lease_id") or "")
                    for meta in fences.values()
                    if isinstance(meta, dict) and meta.get("lease_id")
                )
            )
            farm_ids = extracted or (str(lease.lease_id),)

        first_err: Exception | None = None
        for flid in farm_ids:
            try:
                self._service.release_lease(flid, reason="provider_release")
            except LookupError:
                continue
            except Exception as exc:
                if first_err is None:
                    first_err = exc
        if first_err is not None:
            raise first_err

    def capture_environment_snapshot(self, device_id: str) -> dict[str, Any]:
        resolved = self.resolve_identity(device_id)
        record = self._service.capture_snapshot(str(resolved["id"]), reason="provider")
        snap = record.get("snapshot") or {}
        return copy.deepcopy({
            "snapshot_id": record.get("id", ""),
            "sha256": record.get("sha256", ""),
            "device_id": snap.get("device_id", resolved["id"]),
            "serial": snap.get("serial", ""),
            "alias": snap.get("friendly_name", ""),
            "manufacturer": snap.get("manufacturer", ""),
            "model": snap.get("model", ""),
            "android_version": snap.get("android_version", ""),
            "build_fingerprint": snap.get("build_fingerprint", ""),
            "clock_offset_ms": snap.get("clock_offset_ms"),
            "timezone": snap.get("timezone", ""),
            "clock_measured_at": snap.get("captured_at", ""),
            "apps": copy.deepcopy(snap.get("packages") or []),
            "captured_at": record.get("captured_at", ""),
        })

    def get_capabilities(self, device_id: str) -> dict[str, Any]:
        resolved = self.resolve_identity(device_id)
        adb_available = bool(shutil.which("adb"))
        appium_port = resolved.get("appium_port")
        status = self._service.appium_status(probe=False)
        appium_reachable = bool(status.get("any_reachable"))
        if appium_port is not None:
            for port_info in status.get("ports") or []:
                if port_info.get("port") == appium_port:
                    appium_reachable = bool(port_info.get("reachable"))
                    break
        return {
            "device_id": str(resolved["id"]),
            "transport": str(resolved.get("connection_type") or "unknown"),
            "adb_available": adb_available,
            "screencap_available": adb_available and str(resolved.get("availability") or "") in {"ready", "busy"},
            "appium_reachable": appium_reachable,
            "appium_port": appium_port,
            "environment_kind": str(resolved.get("environment_kind") or "unknown"),
        }


def install_farm_provider(*, service: Any = farm_service) -> FarmDeviceProvider:
    """Instantiate and register a FarmDeviceProvider as the active provider."""
    provider = FarmDeviceProvider(service=service)
    dp.set_device_provider(provider)
    return provider
