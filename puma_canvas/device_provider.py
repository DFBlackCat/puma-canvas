"""Device provider abstraction for PUMA Canvas.

This module defines a backend-neutral provider contract for device discovery,
identity resolution, readiness checks, app inventory, cross-process
reservations, immutable environment snapshots, and capability probing.
The default implementation delegates to the local ADB modules without
importing optional runtime libraries at module import time.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from contextlib import ExitStack
import copy
from dataclasses import dataclass
from datetime import datetime, timezone
import shutil
import subprocess
import threading
from typing import Any
import uuid


_REQUIRED_PROVIDER_METHODS = (
    "discover_devices",
    "resolve_identity",
    "check_readiness",
    "get_app_inventory",
    "acquire_reservation",
    "release_reservation",
    "capture_environment_snapshot",
    "get_capabilities",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@dataclass(frozen=True)
class ReservationLease:
    """Opaque lease returned when a provider reserves one or more devices."""

    lease_id: str
    owner: str
    device_ids: tuple[str, ...]
    serials: tuple[str, ...]
    fences: dict[str, dict[str, str]]
    acquired_at: str
    provider: str = "local_adb"


class DeviceProvider(ABC):
    """Contract implemented by local ADB and future Farm-backed providers."""

    @abstractmethod
    def discover_devices(self) -> list[dict[str, Any]]:
        """Discover connected devices and return fresh device records."""

    @abstractmethod
    def resolve_identity(self, device_ref: str) -> dict[str, Any]:
        """Resolve a device ID, serial, or confirmed alias to one device record."""

    @abstractmethod
    def check_readiness(self, device_ids: Sequence[str]) -> dict[str, Any]:
        """Assess execution readiness across the requested device IDs."""

    @abstractmethod
    def get_app_inventory(self, device_id: str) -> list[dict[str, Any]]:
        """Return a deep-copied app inventory list for the specified device."""

    @abstractmethod
    def acquire_reservation(
        self,
        device_ids: Sequence[str],
        owner: str = "",
    ) -> ReservationLease:
        """Reserve the specified devices and return a releaseable lease."""

    @abstractmethod
    def release_reservation(self, lease: ReservationLease) -> None:
        """Release a previously acquired device reservation lease."""

    @abstractmethod
    def capture_environment_snapshot(self, device_id: str) -> dict[str, Any]:
        """Capture an isolated, deep-copied environment snapshot for a device."""

    @abstractmethod
    def get_capabilities(self, device_id: str) -> dict[str, Any]:
        """Report transport, host tooling, Appium reachability, and environment kind."""


def _is_virtual_device(device: dict[str, Any], *, qemu_prop: str = "") -> bool:
    serial_low = str(device.get("serial") or "").strip().casefold()
    transport_low = str(device.get("transport") or "").strip().casefold()
    form_factor_low = str(device.get("form_factor") or "").strip().casefold()
    origin_low = str(device.get("device_origin") or "").strip().casefold()
    is_synthetic = bool(
        device.get("is_synthetic")
        or origin_low == "synthetic"
        or transport_low == "simulated fixture"
    )
    effective_qemu = str(
        qemu_prop
        or device.get("ro.kernel.qemu")
        or device.get("kernel_qemu")
        or ""
    ).strip()
    return (
        serial_low.startswith("emulator-")
        or transport_low == "emulator"
        or form_factor_low == "virtual"
        or is_synthetic
        or effective_qemu == "1"
    )


def _normalize_device_ids(device_ids: Sequence[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in device_ids:
        value = str(raw or "").strip()
        if value and value not in cleaned:
            cleaned.append(value)
    return cleaned


class LocalAdbDeviceProvider(DeviceProvider):
    """Default provider delegating to local workbench, farm, ownership, and readiness modules."""

    def __init__(self) -> None:
        self._lease_lock = threading.Lock()
        self._active_leases: dict[str, tuple[ExitStack, ReservationLease]] = {}

    def discover_devices(self) -> list[dict[str, Any]]:
        import workbench as wb

        return copy.deepcopy(wb.discover_devices())

    def resolve_identity(self, device_ref: str) -> dict[str, Any]:
        ref = str(device_ref or "").strip()
        if not ref:
            raise ValueError("Device reference is required.")

        import workbench as wb

        devices = wb.devices()
        id_matches = [d for d in devices if str(d.get("id") or "") == ref]
        if len(id_matches) == 1:
            device = copy.deepcopy(id_matches[0])
            return {**device, "device_id": device["id"], "matched_by": "device_id"}

        serial_matches = [d for d in devices if str(d.get("serial") or "") == ref]
        if len(serial_matches) > 1:
            raise ValueError(f"Device reference '{ref}' matches multiple device records.")
        if len(serial_matches) == 1:
            device = copy.deepcopy(serial_matches[0])
            return {**device, "device_id": device["id"], "matched_by": "serial"}

        with wb.transaction() as db:
            rows = db.execute(
                """SELECT device_id, alias_type
                     FROM device_identifier_aliases
                    WHERE alias_value = ? AND confirmed = 1""",
                (ref,),
            ).fetchall()

        matched_ids = list(dict.fromkeys(str(r["device_id"]) for r in rows if r["device_id"]))
        if len(matched_ids) > 1:
            raise ValueError(f"Device alias '{ref}' matches multiple device records.")
        if len(matched_ids) == 1:
            target_id = matched_ids[0]
            alias_type = str(rows[0]["alias_type"] or "")
            for candidate in devices:
                if str(candidate.get("id") or "") == target_id:
                    device = copy.deepcopy(candidate)
                    return {
                        **device,
                        "device_id": device["id"],
                        "matched_by": "alias",
                        "alias_type": alias_type,
                    }

        raise LookupError(f"Device '{ref}' was not found.")

    def check_readiness(self, device_ids: Sequence[str]) -> dict[str, Any]:
        import farm_domain
        from puma_canvas import normal_readiness
        from puma_canvas import test_device_registry
        import workbench as wb

        ids = _normalize_device_ids(device_ids)
        appium = copy.deepcopy(wb.appium_health())
        checked_at = str(appium.get("checked") or _utc_now_iso())
        if not ids:
            return {
                "overall": "not_checked",
                "ready": False,
                "appium": appium,
                "devices": {},
                "checked_at": checked_at,
                "blockers": ["No devices were specified."],
            }

        appium_command = shutil.which("appium") or ""
        by_id = {str(d.get("id") or ""): d for d in wb.devices()}
        device_reports: dict[str, dict[str, Any]] = {}
        blockers: list[str] = []
        any_blocked = False
        any_unknown = False

        for did in ids:
            device = by_id.get(did)
            if device is None:
                any_blocked = True
                msg = f"Device '{did}' was not found."
                blockers.append(msg)
                device_reports[did] = {
                    "device_id": did,
                    "found": False,
                    "online": False,
                    "overall": "blocked",
                    "ready": False,
                    "gates": [],
                    "preflight": None,
                    "normal_readiness": None,
                    "error": msg,
                }
                continue

            preflight = copy.deepcopy(farm_domain.compute_preflight(did, device=copy.deepcopy(device)))
            overall_state = str(preflight.get("overall") or "not_checked")
            is_online = device.get("state") == "device"
            is_synthetic = bool(
                device.get("is_synthetic")
                or str(device.get("device_origin") or "").strip().lower() == "synthetic"
                or str(device.get("transport") or "").strip().lower() == "simulated fixture"
            )
            pledges: dict[str, str] = {}
            if not is_synthetic:
                try:
                    with wb.transaction() as db:
                        if test_device_registry.has_saved_pledge(db, did):
                            pledges[did] = "recorded"
                except Exception:
                    pledges = {}

            readiness = copy.deepcopy(
                normal_readiness.describe(
                    logical_valid=True,
                    errors=[],
                    physical_targets=[] if is_synthetic else [did],
                    reviewed=False,
                    rejected="",
                    discovery_scope=False,
                    profile_configured=False,
                    health=appium,
                    appium_command=appium_command,
                    pledges=pledges,
                    pins=[],
                    cleanup={},
                    online=is_online,
                    appium_url=wb.APPIUM,
                )
            )

            if overall_state == "blocked":
                any_blocked = True
            elif overall_state != "ready":
                any_unknown = True

            device_reports[did] = {
                "device_id": did,
                "found": True,
                "online": is_online,
                "overall": overall_state,
                "ready": overall_state == "ready",
                "gates": copy.deepcopy(preflight.get("gates") or []),
                "preflight": preflight,
                "normal_readiness": readiness,
            }

        overall = "blocked" if any_blocked else ("not_checked" if any_unknown else "ready")
        return {
            "overall": overall,
            "ready": overall == "ready",
            "appium": appium,
            "devices": device_reports,
            "checked_at": checked_at,
            "blockers": blockers,
        }

    def get_app_inventory(self, device_id: str) -> list[dict[str, Any]]:
        import farm_domain

        device = self.resolve_identity(device_id)
        canonical_id = str(device["id"])
        apps: list[dict[str, Any]] = []
        try:
            workspace = farm_domain.get_device_workspace(canonical_id, profile_only=True)
            if isinstance(workspace, dict):
                raw_apps = workspace.get("apps")
                if raw_apps is None:
                    raw_apps = workspace.get("applications")
                if isinstance(raw_apps, list) and raw_apps:
                    apps = raw_apps
        except LookupError:
            apps = []

        if not apps:
            fallback = device.get("packages")
            if fallback is None:
                fallback = device.get("apps")
            if isinstance(fallback, list):
                apps = fallback

        return copy.deepcopy(apps)

    def acquire_reservation(
        self,
        device_ids: Sequence[str],
        owner: str = "",
    ) -> ReservationLease:
        import device_ownership
        import workbench as wb

        ids = _normalize_device_ids(device_ids)
        if not ids:
            raise ValueError("Provide at least one device ID to reserve.")

        resolved = [self.resolve_identity(did) for did in ids]
        canonical_ids = tuple(dict.fromkeys(str(item["id"]) for item in resolved))
        serials = tuple(
            dict.fromkeys(
                str(item.get("serial") or "").strip()
                for item in resolved
                if str(item.get("serial") or "").strip()
            )
        )
        all_synthetic = all(
            bool(
                item.get("is_synthetic")
                or str(item.get("device_origin") or "").strip().lower() == "synthetic"
                or str(item.get("transport") or "").strip().lower() == "simulated fixture"
            )
            for item in resolved
        )
        claim_kwargs: dict[str, Any] = {}
        if all_synthetic:
            claim_kwargs["synthetic_profile"] = wb.DATA

        stack = ExitStack()
        try:
            fences = stack.enter_context(device_ownership.claim_devices(serials, **claim_kwargs))
        except BaseException:
            stack.close()
            raise

        lease = ReservationLease(
            lease_id=f"lease-{uuid.uuid4().hex[:12]}",
            owner=str(owner or "").strip(),
            device_ids=canonical_ids,
            serials=serials,
            fences=copy.deepcopy(dict(fences or {})),
            acquired_at=_utc_now_iso(),
            provider="local_adb",
        )
        with self._lease_lock:
            self._active_leases[lease.lease_id] = (stack, lease)
        return lease

    def release_reservation(self, lease: ReservationLease) -> None:
        if lease is None or not getattr(lease, "lease_id", ""):
            raise ValueError("A valid ReservationLease is required.")
        with self._lease_lock:
            entry = self._active_leases.pop(lease.lease_id, None)
        if entry is not None:
            stack, _ = entry
            stack.close()

    def capture_environment_snapshot(self, device_id: str) -> dict[str, Any]:
        import workbench as wb

        device = self.resolve_identity(device_id)
        canonical_id = str(device["id"])
        apps = self.get_app_inventory(canonical_id)

        has_manual_offset = device.get("manual_clock_offset_ms") is not None
        if has_manual_offset:
            clock_offset_ms = copy.deepcopy(device.get("manual_clock_offset_ms"))
            clock_measured_at = str(
                device.get("manual_clock_set_at")
                or device.get("clock_measured_at")
                or device.get("clock_observed_utc")
                or ""
            )
        else:
            clock_offset_ms = copy.deepcopy(device.get("clock_offset_ms"))
            clock_measured_at = str(
                device.get("clock_measured_at")
                or device.get("clock_observed_utc")
                or ""
            )

        snapshot: dict[str, Any] = {
            "device_id": canonical_id,
            "serial": str(device.get("serial") or ""),
            "alias": str(device.get("alias") or ""),
            "manufacturer": str(device.get("manufacturer") or ""),
            "model": str(device.get("model") or ""),
            "android_version": str(device.get("android") or device.get("os_version") or ""),
            "build_fingerprint": str(
                device.get("build_fingerprint")
                or device.get("android_build")
                or device.get("os_build")
                or ""
            ),
            "clock_offset_ms": clock_offset_ms,
            "timezone": str(device.get("manual_timezone") or device.get("timezone") or ""),
            "clock_measured_at": clock_measured_at,
            "apps": apps,
            "captured_at": wb.now(),
        }
        return copy.deepcopy(snapshot)

    def get_capabilities(self, device_id: str) -> dict[str, Any]:
        import workbench as wb

        device = self.resolve_identity(device_id)
        canonical_id = str(device["id"])
        serial = str(device.get("serial") or "").strip()
        transport = str(device.get("transport") or "unknown").strip() or "unknown"
        state = str(device.get("state") or "unknown").strip().lower()
        is_synthetic = bool(
            device.get("is_synthetic")
            or str(device.get("device_origin") or "").strip().lower() == "synthetic"
            or transport.casefold() == "simulated fixture"
        )

        adb_available = bool(shutil.which("adb"))
        can_probe_adb = adb_available and state == "device" and bool(serial) and not is_synthetic

        qemu_prop = str(device.get("ro.kernel.qemu") or device.get("kernel_qemu") or "").strip()
        if not qemu_prop and can_probe_adb and not _is_virtual_device(device):
            try:
                qemu_prop = str(
                    wb._adb("-s", serial, "shell", "getprop", "ro.kernel.qemu", timeout=5) or ""
                ).strip()
            except (OSError, ValueError, subprocess.SubprocessError):
                qemu_prop = ""

        screencap_available = False
        if can_probe_adb:
            try:
                screencap_path = str(
                    wb._adb("-s", serial, "shell", "which", "screencap", timeout=5) or ""
                ).strip()
                screencap_available = bool(screencap_path)
            except (OSError, ValueError, subprocess.SubprocessError):
                screencap_available = False

        if _is_virtual_device(device, qemu_prop=qemu_prop):
            environment_kind = "virtual"
        elif (
            wb.recorded_device_kind(device) == "physical"
            or str(device.get("device_origin") or "").strip().lower() == "physical"
        ):
            environment_kind = "physical"
        else:
            environment_kind = "unknown"

        appium_health = wb.appium_health() or {}
        appium_reachable = bool(appium_health.get("reachable"))

        return {
            "device_id": canonical_id,
            "transport": transport,
            "adb_available": adb_available,
            "screencap_available": screencap_available,
            "appium_reachable": appium_reachable,
            "environment_kind": environment_kind,
        }


_PROVIDER_LOCK = threading.Lock()
_DEFAULT_PROVIDER: DeviceProvider | None = None
_ACTIVE_PROVIDER: DeviceProvider | None = None


def _get_default_provider_locked() -> DeviceProvider:
    global _DEFAULT_PROVIDER
    if _DEFAULT_PROVIDER is None:
        _DEFAULT_PROVIDER = LocalAdbDeviceProvider()
    return _DEFAULT_PROVIDER


def get_device_provider() -> DeviceProvider:
    """Return the active device provider, defaulting to LocalAdbDeviceProvider."""
    with _PROVIDER_LOCK:
        if _ACTIVE_PROVIDER is not None:
            return _ACTIVE_PROVIDER
        return _get_default_provider_locked()


def set_device_provider(provider: DeviceProvider) -> DeviceProvider:
    """Replace the active device provider (for example, with a Farm-backed provider)."""
    if provider is None:
        raise TypeError("Provider must not be None; call reset_device_provider() instead.")
    missing = [name for name in _REQUIRED_PROVIDER_METHODS if not callable(getattr(provider, name, None))]
    if missing:
        raise TypeError(
            "Device provider is missing required callable method(s): " + ", ".join(missing) + "."
        )
    global _ACTIVE_PROVIDER
    with _PROVIDER_LOCK:
        _ACTIVE_PROVIDER = provider
        return _ACTIVE_PROVIDER


def reset_device_provider() -> DeviceProvider:
    """Restore the default LocalAdbDeviceProvider singleton."""
    global _ACTIVE_PROVIDER
    with _PROVIDER_LOCK:
        _ACTIVE_PROVIDER = None
        return _get_default_provider_locked()
