"""Scoped persistent per-device session worker for stateful PUMA route/location runs.

Each ``(scenario_run_id, device_id)`` whose scheduled steps include any session-stateful
operation (routes, navigation, or simulated location) gets ONE isolated child worker
subprocess speaking newline-delimited JSON-RPC over stdin/stdout. Inside that worker:

- ``puma.state_graph.puma_driver.__drivers`` and ``_routes[udid]`` remain alive across
  steps so ``update_route_speed``, ``is_route_finished``, ``wait_until_route_finished``,
  ``stop_route``, and interleaved ordinary app steps share the exact same driver session.
- Cleanup runs explicitly on normal completion, failure, or operator cancel, stopping
  any active route, attempting ``reset_location``, verifying ``is_route_finished()``,
  and quitting retained WebDriver handles once.
- If the worker crashes, hangs, or returns malformed IPC before confirming cleanup,
  ONLY the owned child PID is terminated and ``cleanup_evidence`` honestly records
  ``location_reset_confirmed=False`` and ``residual_location_state_possible=True``.
"""

from __future__ import annotations

import atexit
import importlib
import inspect
import json
import logging
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable
from uuid import uuid4
import zipfile

import action_runner

ALLOWLISTED_DRIVER_LOCATION_METHODS = action_runner.ALLOWLISTED_DRIVER_LOCATION_METHODS
SIMULATED_LOCATION_ACTIONS = action_runner.SIMULATED_LOCATION_ACTIONS
DRIVER_LOCATION_APP_IDS = action_runner.DRIVER_LOCATION_APP_IDS

SESSION_STATEFUL_ACTIONS = frozenset({
    "start_route",
    "stop_route",
    "end_navigation",
    "start_navigation",
    "set_location",
    "reset_location",
    "start_route_with_points",
    "start_route_with_gpx",
    "start_route_with_queries",
    "update_route_speed",
    "is_route_finished",
    "wait_until_route_finished",
})

_EMULATOR_RESET_CAVEAT = (
    "On Android emulators, reset_location stops the Appium mock location service "
    "but the emulator retains the last spoofed coordinates because it has no real GPS hardware."
)
_ROUTE_START_ACTIONS = frozenset({
    "start_route",
    "start_route_with_points",
    "start_route_with_gpx",
    "start_route_with_queries",
})


class PersistentSessionWorkerError(RuntimeError):
    """Raised on IPC protocol errors, binding mismatches, or worker lifecycle failures."""


def scenario_device_needs_persistent_worker(nodes: list[dict[str, Any]], device_id: str) -> bool:
    """Return True if any action node assigned to ``device_id`` requires persistent session state."""
    target = str(device_id or "").strip()
    if not target:
        return False
    for node in nodes or ():
        if not isinstance(node, dict) or node.get("kind") != "action":
            continue
        if str(node.get("device_id") or "").strip() != target:
            continue
        app_id = str(node.get("app_id") or "").strip()
        action_id = str(node.get("action_id") or "").strip()
        if app_id in DRIVER_LOCATION_APP_IDS or action_id in SESSION_STATEFUL_ACTIONS:
            return True
    return False


def _public_binding(binding: dict[str, Any]) -> dict[str, str]:
    """Return a non-secret summary binding (omitting raw serial)."""
    return {
        "scenario_run_id": str(binding.get("scenario_run_id") or ""),
        "device_id": str(binding.get("device_id") or ""),
        "hardware_serial_sha256": str(binding.get("hardware_serial_sha256") or ""),
        "session_uid": str(binding.get("session_uid") or ""),
    }


def _copy_native_gtl_to_output(isolation: Path | None, output_root: Path) -> None:
    if isolation is None or not isolation.is_dir():
        return
    try:
        for log_file in sorted(isolation.rglob("*_gtl.log")):
            for run_dir in sorted(output_root.glob("WB-*")):
                if run_dir.is_dir():
                    shutil.copy2(log_file, run_dir / "puma_native_gtl.log")
                    return
    except OSError:
        pass


def _write_worker_preflight_rejection(
    config: dict[str, Any],
    output_root: Path,
    message: str,
    version: str = "",
    *,
    observed_build: str = "",
) -> int:
    output_root.mkdir(parents=True, exist_ok=True)
    return action_runner._write_preflight_rejection(
        config, output_root, message, version, observed_build=observed_build,
    )


def _check_driver_route_finished(drv: Any) -> bool | None:
    if drv is None:
        return None
    fn = getattr(drv, "is_route_finished", None)
    if not callable(fn):
        return None
    try:
        return bool(fn())
    except Exception:
        return None


def _is_emulator_env(binding: dict[str, Any], config: dict[str, Any] | None = None) -> bool:
    plat = str((config or {}).get("platform") or binding.get("platform") or "android").strip().lower()
    if plat == "ios":
        return False
    serial = str(binding.get("serial") or "").strip()
    env_val = str((config or {}).get("device_environment") or binding.get("device_environment") or "").strip().lower()
    return env_val == "virtual" or serial.startswith("emulator-")


def _clean_puma_driver_module_caches(appium_server: str, udid: str) -> None:
    """Remove only this worker's (appium_server, udid) entries from puma_driver module globals."""
    pd_mod = sys.modules.get("puma.state_graph.puma_driver")
    if pd_mod is None:
        return
    key = f"{appium_server}${udid}"
    drivers_map = getattr(pd_mod, "_PumaDriver__drivers", None)
    if not isinstance(drivers_map, dict):
        drivers_map = getattr(pd_mod, "__drivers", None)
    if isinstance(drivers_map, dict):
        drivers_map.pop(key, None)
    routes_map = getattr(pd_mod, "_routes", None)
    routes_lock = getattr(pd_mod, "_routes_lock", None)
    if isinstance(routes_map, dict):
        if routes_lock is not None:
            with routes_lock:
                routes_map.pop(udid, None)
        else:
            routes_map.pop(udid, None)


class WorkerRuntime:
    """Process-local runtime owning retained driver/app sessions for one device in one run."""

    def __init__(
        self,
        *,
        class_resolver: Callable[[dict[str, Any]], type] | None = None,
    ) -> None:
        self._class_resolver = class_resolver
        self._lock = threading.RLock()
        self._binding: dict[str, str] | None = None
        self._isolation_tmp: tempfile.TemporaryDirectory[str] | None = None
        self._isolation_dir: Path | None = None
        self._isolated_commit: str = ""
        self._isolated_bundle: str = ""
        self._cleaned_up = False
        self._cleanup_evidence: dict[str, Any] | None = None
        self._current_output_dir: Path | None = None
        self._appium_server = ""
        self._last_device_env = ""
        self._state: dict[str, Any] = {
            "session_uid": "",
            "worker_pid": os.getpid(),
            "binding": {},
            "drivers": {},
            "apps": {},
            "remotes": {},
            "route_started": False,
            "route_active": False,
            "route_stopped": False,
            "route_owner_app": None,
            "location_spoofed": False,
            "location_reset_attempted": False,
            "location_reset_confirmed": False,
            "cancel_event": threading.Event(),
        }

    @property
    def state(self) -> dict[str, Any]:
        return self._state

    @property
    def binding(self) -> dict[str, str]:
        return dict(self._binding or {})

    def _validate_and_bind(self, raw_binding: Any) -> dict[str, str]:
        if not isinstance(raw_binding, dict):
            raise PersistentSessionWorkerError("Missing worker session binding.")
        required = ("scenario_run_id", "device_id", "serial", "hardware_serial_sha256", "session_uid")
        norm = {k: str(raw_binding.get(k) or "").strip() for k in required}
        norm["platform"] = str(raw_binding.get("platform") or "android").strip().lower()
        norm["appium_server"] = str(raw_binding.get("appium_server") or "").strip()
        norm["device_environment"] = str(raw_binding.get("device_environment") or "").strip().lower()
        if not norm["scenario_run_id"] or not norm["device_id"] or not norm["session_uid"]:
            raise PersistentSessionWorkerError("Worker binding requires scenario_run_id, device_id, and session_uid.")
        with self._lock:
            if self._binding is None:
                self._binding = norm
                self._state["session_uid"] = norm["session_uid"]
                self._state["binding"] = _public_binding(norm)
                self._appium_server = norm["appium_server"]
                self._last_device_env = norm["device_environment"]
                self._state["device_environment"] = norm["device_environment"]
                return norm
            for key in required:
                if self._binding.get(key) != norm.get(key):
                    raise PersistentSessionWorkerError(
                        f"Worker binding mismatch on '{key}'. Refusing cross-run or cross-device reuse."
                    )
            return self._binding

    def _ensure_puma_import_path(self, config: dict[str, Any]) -> None:
        if self._class_resolver is not None:
            return
        bundle_path = str(config.get("bundle_path") or "").strip()
        research_root = Path(str(config.get("research") or "."))
        repo = research_root / "puma"
        wb_dir = Path(str(config.get("workbench_dir") or Path.cwd()))
        for cand in (wb_dir, research_root / "puma-workbench", research_root.parent / "puma-workbench"):
            if cand.is_dir() and str(cand) not in sys.path:
                sys.path.insert(0, str(cand))
                break
        if bundle_path and Path(bundle_path).is_dir():
            if self._isolated_bundle != bundle_path:
                sys.path.insert(0, str(repo))
                sys.path.insert(0, str(Path(bundle_path).resolve()))
                self._isolated_bundle = bundle_path
            return
        commit = str(config.get("commit") or "").strip()
        if not re.fullmatch(r"[a-f0-9]{40}", commit):
            raise PersistentSessionWorkerError("Worker config does not specify a valid 40-hex PUMA commit.")
        if self._isolated_commit == commit and self._isolation_dir is not None:
            return
        if self._isolated_commit and self._isolated_commit != commit:
            raise PersistentSessionWorkerError(
                f"Worker pinned to PUMA commit {self._isolated_commit}; cannot switch to {commit} mid-run."
            )
        tmp = tempfile.TemporaryDirectory(prefix="puma-worker-", ignore_cleanup_errors=True)
        iso = Path(tmp.name)
        archive = iso / "puma.zip"
        subprocess.run(
            ["git", "-C", str(repo), "archive", "--format=zip", "--output", str(archive), commit, "puma"],
            check=True,
            timeout=30,
        )
        with zipfile.ZipFile(archive) as sources:
            sources.extractall(iso)
        sys.path.insert(0, str(iso))
        self._isolation_tmp = tmp
        self._isolation_dir = iso
        self._isolated_commit = commit

    def _resolve_target_class(self, config: dict[str, Any]) -> type:
        if self._class_resolver is not None:
            return self._class_resolver(config)
        self._ensure_puma_import_path(config)
        mod_name = str(config.get("module") or "").strip()
        cls_name = str(config.get("class_name") or "").strip()
        if not mod_name or not cls_name:
            raise PersistentSessionWorkerError("Worker config is missing module or class_name.")
        if action_runner._is_driver_capability(config):
            if mod_name not in {
                "puma.state_graph.puma_driver",
                "puma.state_graph.android_driver",
                "puma.state_graph.ios_driver",
            }:
                raise PersistentSessionWorkerError(f"Non-allowlisted driver module '{mod_name}'.")
        elif not re.fullmatch(r"puma\.apps\.(?:android|ios)\.[a-z_]+\.[a-z_]+", mod_name):
            raise PersistentSessionWorkerError(f"Non-allowlisted app module '{mod_name}'.")
        return getattr(importlib.import_module(mod_name), cls_name)

    def _status_snapshot(self) -> dict[str, Any]:
        return {
            "route_started": bool(self._state["route_started"]),
            "route_active": bool(self._state["route_active"]),
            "route_stopped": bool(self._state["route_stopped"]),
            "location_spoofed": bool(self._state["location_spoofed"]),
            "location_reset_attempted": bool(self._state["location_reset_attempted"]),
            "location_reset_confirmed": bool(self._state["location_reset_confirmed"]),
            "driver_count": len(self._state["drivers"]),
            "app_count": len(self._state["apps"]),
            "cleaned_up": bool(self._cleaned_up),
        }

    def handle_command(self, request: dict[str, Any]) -> dict[str, Any]:
        cmd = str(request.get("cmd") or "").strip().lower()
        req_id = request.get("id")
        try:
            binding = self._validate_and_bind(request.get("binding"))
            if cmd == "ping":
                return self._ok(req_id, {"pong": True, "state": self._status_snapshot()})
            if cmd == "cancel":
                return self._handle_cancel(req_id)
            if cmd == "run_step":
                return self._handle_run_step(req_id, request, binding)
            if cmd == "cleanup":
                ev = self.cleanup()
                return self._ok(req_id, {"cleanup_evidence": ev, "state": self._status_snapshot()})
            if cmd == "shutdown":
                ev = self.cleanup()
                self._dispose_isolation()
                return self._ok(req_id, {"cleanup_evidence": ev, "shutting_down": True, "state": self._status_snapshot()})
            raise PersistentSessionWorkerError(f"Unknown worker command '{cmd}'.")
        except Exception as exc:
            return {
                "id": req_id,
                "ok": False,
                "error_type": type(exc).__name__,
                "error": action_runner._redact_text(str(exc))[:800],
                "session_uid": str((self._binding or {}).get("session_uid") or ""),
                "worker_pid": os.getpid(),
                "binding": _public_binding(self._binding or {}),
            }

    def _ok(self, req_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": req_id,
            "ok": True,
            "session_uid": str((self._binding or {}).get("session_uid") or ""),
            "worker_pid": os.getpid(),
            "binding": _public_binding(self._binding or {}),
            **payload,
        }

    def _handle_cancel(self, req_id: Any) -> dict[str, Any]:
        self._state["cancel_event"].set()
        out_dir = self._current_output_dir
        if out_dir is not None:
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / ".cancel").write_text("cancelled", encoding="utf-8")
            except OSError:
                pass
        return self._ok(req_id, {"cancelled": True, "state": self._status_snapshot()})

    def _handle_run_step(self, req_id: Any, request: dict[str, Any], binding: dict[str, str]) -> dict[str, Any]:
        if self._cleaned_up:
            raise PersistentSessionWorkerError("Worker session has already been cleaned up; create a new worker.")
        config = request.get("config")
        if not isinstance(config, dict):
            raise PersistentSessionWorkerError("run_step requires a dict config.")
        raw_out = str(request.get("output_dir") or "").strip()
        if not raw_out:
            raise PersistentSessionWorkerError("run_step requires output_dir.")
        output_root = Path(raw_out).resolve()
        output_root.mkdir(parents=True, exist_ok=True)
        version = str(request.get("version") or "")
        android = str(request.get("android") or "")
        direct_hw_sha = str(request.get("direct_hw_sha") or "")
        observed_build = str(request.get("observed_build") or "")

        if config.get("device_environment"):
            self._last_device_env = str(config["device_environment"]).strip().lower()
            self._state["device_environment"] = self._last_device_env
        if config.get("appium"):
            self._appium_server = str(config["appium"]).strip()

        # Always run parameter bounds, Chrome tab, and live GPX checks before opening any device.
        if self._class_resolver is None and str(config.get("platform") or binding["platform"]).strip().lower() == "ios":
            ios_blockers = action_runner._ios_execution_blockers(
                config,
                allow_ios_execution=bool(request.get("allow_ios_execution", False)),
            )
            if ios_blockers:
                msg = " ".join(ios_blockers)
                rc = _write_worker_preflight_rejection(config, output_root, msg, version, observed_build=observed_build)
                return self._ok(req_id, {"exit_code": rc, "preflight_error": msg, "state": self._status_snapshot()})

        preflight_err = (
            action_runner._native_chrome_tab_error(config)
            or action_runner._native_parameter_bounds_error(config)
        )
        if not preflight_err and action_runner._is_driver_capability(config):
            for step in config.get("steps") or []:
                if step.get("action") == "start_route_with_gpx":
                    preflight_err = action_runner._validate_live_gpx_file((step.get("arguments") or {}).get("gpx_file"))
                    if preflight_err:
                        break
        if preflight_err:
            rc = _write_worker_preflight_rejection(config, output_root, preflight_err, version, observed_build=observed_build)
            return self._ok(req_id, {"exit_code": rc, "preflight_error": preflight_err, "state": self._status_snapshot()})

        if self._state["cancel_event"].is_set():
            rc = _write_worker_preflight_rejection(
                config, output_root, "Execution cancelled by operator before step dispatch.", version, observed_build=observed_build,
            )
            return self._ok(req_id, {"exit_code": rc, "cancelled": True, "state": self._status_snapshot()})

        cfg = dict(config)
        cfg["retain_session_for_worker"] = True
        cfg["worker_session_uid"] = binding["session_uid"]
        if str(cfg.get("platform") or binding["platform"]).strip().lower() == "ios":
            _ios_env_caps: dict[str, str] = {}
            for _ek, _ck in (
                ("PUMA_IOS_XCODE_ORG_ID", "appium:xcodeOrgId"),
                ("PUMA_IOS_XCODE_SIGNING_ID", "appium:xcodeSigningId"),
                ("PUMA_IOS_UPDATED_WDA_BUNDLE_ID", "appium:updatedWDABundleId"),
            ):
                _ev = str(os.environ.get(_ek) or "").strip()
                if _ev:
                    _ios_env_caps[_ck] = _ev
            if _ios_env_caps:
                _ns = dict(cfg.get("native_session_defaults") or {})
                _dc = dict(_ns.get("desired_capabilities") or {})
                for _ck, _ev in _ios_env_caps.items():
                    _dc.setdefault(_ck, _ev)
                _ns["desired_capabilities"] = _dc
                cfg["native_session_defaults"] = _ns

        session = action_runner._read_only_discord_session(cfg, dict(cfg.get("session") or {}))
        session.update(cfg.get("native_session_defaults") or {})
        if cfg.get("needs_journal") and cfg.get("journal_root"):
            import hashlib
            participants = {key: str(value).casefold() for key, value in session.items() if "username" in key}
            fingerprint = hashlib.sha256(json.dumps(participants, sort_keys=True).encode()).hexdigest()[:20]
            session["journal_dir"] = Path(cfg["journal_root"]) / cfg["id"] / fingerprint

        cls = self._resolve_target_class(cfg)
        for step in cfg.get("steps") or []:
            action_runner._bind_action_signature(cls, step, config=cfg)

        self._current_output_dir = output_root
        try:
            rc = action_runner._execute(
                cfg,
                cls,
                session,
                binding["serial"],
                output_root,
                version,
                android,
                direct_hw_sha=direct_hw_sha,
                observed_build=observed_build,
                shared_session_state=self._state,
            )
        finally:
            self._current_output_dir = None
            _copy_native_gtl_to_output(self._isolation_dir, output_root)
        return self._ok(req_id, {"exit_code": int(rc), "state": self._status_snapshot()})

    def cleanup(self) -> dict[str, Any]:
        """Explicitly stop any active route, attempt location reset, verify, and quit retained drivers once."""
        with self._lock:
            if self._cleaned_up and self._cleanup_evidence is not None:
                return dict(self._cleanup_evidence)

            binding = self._binding or {}
            st = self._state
            drivers = list(st["drivers"].values())
            primary_driver = drivers[0] if drivers else None
            owner_app = st.get("route_owner_app")
            route_started = bool(st.get("route_started"))
            route_stopped = bool(st.get("route_stopped"))
            location_spoofed = bool(st.get("location_spoofed"))
            location_reset_attempted = bool(st.get("location_reset_attempted"))
            location_reset_confirmed = bool(st.get("location_reset_confirmed"))
            residual = False
            errors: list[str] = []
            notes: list[str] = []

            live_finished = _check_driver_route_finished(primary_driver)
            route_active_at_end = bool(
                st.get("route_active")
                or (live_finished is False)
            )

            # 1. Stop any started/active route that has not yet been confirmed stopped.
            needs_route_stop = (route_started and not route_stopped) or (live_finished is False)
            if needs_route_stop:
                location_reset_attempted = True
                stop_ok = False
                reset_executed = False
                try:
                    if owner_app is not None and callable(getattr(owner_app, "stop_route", None)):
                        stop_fn = owner_app.stop_route
                        sig = inspect.signature(stop_fn)
                        if "reset_location" in sig.parameters:
                            stop_fn(reset_location=True)
                            reset_executed = True
                        else:
                            stop_fn()
                            if primary_driver is not None and callable(getattr(primary_driver, "reset_location", None)):
                                primary_driver.reset_location()
                                reset_executed = True
                        stop_ok = True
                    elif primary_driver is not None and callable(getattr(primary_driver, "stop_route", None)):
                        primary_driver.stop_route(reset_location=True)
                        reset_executed = True
                        stop_ok = True
                    else:
                        errors.append("no_route_stop_method_on_owned_driver")
                except Exception as exc:
                    errors.append(f"stop_route_failed:{type(exc).__name__}:{action_runner._redact_text(str(exc))[:200]}")
                post_finished = _check_driver_route_finished(primary_driver)
                if stop_ok and reset_executed and post_finished is True:
                    route_stopped = True
                    location_reset_confirmed = True
                    location_spoofed = False
                    st["route_active"] = False
                    st["route_stopped"] = True
                    st["location_spoofed"] = False
                    st["location_reset_confirmed"] = True
                else:
                    if stop_ok and post_finished is True:
                        route_stopped = True
                        st["route_active"] = False
                        st["route_stopped"] = True
                    location_reset_confirmed = False
                    residual = True
                    if stop_ok and not reset_executed:
                        errors.append("reset_location_not_explicitly_executed")
                        notes.append("App stop_route() does not accept reset_location=True and driver reset_location() was unavailable; residual location state remains possible.")
                    elif stop_ok and post_finished is None:
                        errors.append("is_route_finished_unavailable_after_stop")
                    elif stop_ok and post_finished is False:
                        errors.append("route_still_active_after_stop")

            # 2. If set_location was called without a route (or route stop didn't run) and not yet reset.
            elif location_spoofed and not location_reset_confirmed:
                location_reset_attempted = True
                reset_ok = False
                try:
                    if primary_driver is not None and callable(getattr(primary_driver, "reset_location", None)):
                        primary_driver.reset_location()
                        reset_ok = True
                    else:
                        errors.append("no_reset_location_method_on_owned_driver")
                except Exception as exc:
                    errors.append(f"reset_location_failed:{type(exc).__name__}:{action_runner._redact_text(str(exc))[:200]}")
                post_finished = _check_driver_route_finished(primary_driver)
                if reset_ok and post_finished is True:
                    location_reset_confirmed = True
                    location_spoofed = False
                else:
                    location_reset_confirmed = False
                    residual = True
                    if reset_ok and post_finished is None:
                        errors.append("is_route_finished_unavailable_after_reset")
                        notes.append("Driver reset_location returned without error, but is_route_finished() is unavailable; residual location state remains possible.")

            st["location_reset_attempted"] = location_reset_attempted
            st["location_reset_confirmed"] = location_reset_confirmed
            st["route_owner_app"] = None

            if (location_reset_attempted or route_started or location_spoofed) and _is_emulator_env(
                binding, {"device_environment": self._last_device_env}
            ):
                residual = True
                notes.append(_EMULATOR_RESET_CAVEAT)
            if location_reset_confirmed and not notes:
                notes.append("Confirmed from driver return and is_route_finished() check; not physical GPS verification.")

            # 3. Quit retained Appium/WebDriver remote handles cleanly once.
            driver_quit_attempted = False
            driver_quit_returned = False
            seen_remotes: set[int] = set()
            for rem in list(st["remotes"].values()):
                if rem is None or id(rem) in seen_remotes:
                    continue
                seen_remotes.add(id(rem))
                driver_quit_attempted = True
                try:
                    rem.quit()
                    driver_quit_returned = True
                except Exception as exc:
                    driver_quit_returned = False
                    errors.append(f"driver_quit_failed:{type(exc).__name__}:{action_runner._redact_text(str(exc))[:200]}")

            # 4. Clear module-level and worker-local registries for our (appium_server, udid).
            for (srv, udid) in list(st["drivers"].keys()) + list(st["remotes"].keys()):
                _clean_puma_driver_module_caches(srv, udid)
            st["drivers"].clear()
            st["apps"].clear()
            st["remotes"].clear()

            evidence = {
                "route_active_at_end": route_active_at_end,
                "route_stopped": route_stopped,
                "location_reset_attempted": location_reset_attempted,
                "location_reset_confirmed": location_reset_confirmed,
                "residual_location_state_possible": residual,
                "worker_pid": os.getpid(),
                "session_uid": str(binding.get("session_uid") or ""),
                "driver_quit_attempted": driver_quit_attempted,
                "driver_quit_returned": driver_quit_returned,
                "error": "; ".join(errors),
                "note": " ".join(notes),
                "binding": _public_binding(binding),
            }
            self._cleaned_up = True
            self._cleanup_evidence = evidence
            return dict(evidence)

    def _dispose_isolation(self) -> None:
        if self._isolation_tmp is not None:
            try:
                self._isolation_tmp.cleanup()
            except OSError:
                pass
            self._isolation_tmp = None
            self._isolation_dir = None


class PersistentSessionWorkerClient:
    """Host-side controller for one scoped persistent worker subprocess per (run, device)."""

    def __init__(
        self,
        *,
        scenario_run_id: str,
        device_id: str,
        serial: str,
        hardware_serial_sha256: str,
        platform: str = "android",
        appium_server: str = "",
        device_environment: str = "",
        python_executable: str | Path | None = None,
        project_root: str | Path | None = None,
        log_dir: str | Path | None = None,
        env_overrides: dict[str, str] | None = None,
        runtime: WorkerRuntime | None = None,
    ) -> None:
        self.scenario_run_id = str(scenario_run_id or "").strip()
        self.device_id = str(device_id or "").strip()
        self.serial = str(serial or "").strip()
        self.hardware_serial_sha256 = str(hardware_serial_sha256 or "").strip()
        self.platform = str(platform or "android").strip().lower()
        self.appium_server = str(appium_server or "").strip()
        self.device_environment = str(device_environment or "").strip().lower()
        self.session_uid = uuid4().hex
        self.binding = {
            "scenario_run_id": self.scenario_run_id,
            "device_id": self.device_id,
            "serial": self.serial,
            "hardware_serial_sha256": self.hardware_serial_sha256,
            "session_uid": self.session_uid,
            "platform": self.platform,
            "appium_server": self.appium_server,
            "device_environment": self.device_environment,
        }
        self._python_exe = str(python_executable or sys.executable)
        self._project_root = Path(project_root or Path(__file__).resolve().parents[2]).resolve()
        self._log_dir = Path(log_dir).resolve() if log_dir else None
        self._env_overrides = dict(env_overrides or {})
        self._in_process_runtime = runtime

        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._worker_pid: int | None = None
        self._stderr_file: Any = None
        self._reader_thread: threading.Thread | None = None
        self._resp_queues: dict[int, queue.Queue[dict[str, Any] | None]] = {}
        self._next_id = 1
        self._broken = False
        self._closed = False
        self._last_route_active = False
        self._cleanup_evidence: dict[str, Any] | None = None

    @property
    def worker_pid(self) -> int | None:
        if self._in_process_runtime is not None:
            return os.getpid()
        if self._worker_pid is not None:
            return self._worker_pid
        return self._proc.pid if self._proc is not None else None

    @property
    def cleanup_evidence(self) -> dict[str, Any] | None:
        return dict(self._cleanup_evidence) if self._cleanup_evidence is not None else None

    def start(self, *, ping_timeout_s: float = 10.0) -> dict[str, Any]:
        with self._lock:
            if self._in_process_runtime is not None:
                resp = self._in_process_runtime.handle_command({"id": 0, "cmd": "ping", "binding": self.binding})
                if not resp.get("ok"):
                    raise PersistentSessionWorkerError(resp.get("error") or "In-process worker handshake failed.")
                return resp
            if self._proc is not None:
                if self._proc.poll() is not None:
                    raise PersistentSessionWorkerError("Persistent worker subprocess already exited.")
                return {"ok": True, "session_uid": self.session_uid, "worker_pid": self._proc.pid}
            if self._closed:
                raise PersistentSessionWorkerError("Persistent worker client is already closed.")

            stderr_target: Any = subprocess.PIPE
            if self._log_dir is not None:
                self._log_dir.mkdir(parents=True, exist_ok=True)
                self._stderr_file = (self._log_dir / f"worker-{self.session_uid[:8]}.stderr.log").open(
                    "w", encoding="utf-8", errors="replace",
                )
                stderr_target = self._stderr_file

            env = {**os.environ, **self._env_overrides}
            existing_pp = str(env.get("PYTHONPATH") or "").strip()
            env["PYTHONPATH"] = (
                f"{self._project_root}{os.pathsep}{existing_pp}"
                if existing_pp
                else str(self._project_root)
            )
            cmd = [self._python_exe, "-X", "utf8", "-u", "-m", "puma_canvas.engine.persistent_session_worker"]
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(self._project_root),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=stderr_target,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
            )
            self._reader_thread = threading.Thread(
                target=self._stdout_reader_loop,
                args=(self._proc,),
                name=f"puma-worker-ipc-{self.session_uid[:8]}",
                daemon=True,
            )
            self._reader_thread.start()

        try:
            resp = self._send_and_wait("ping", {}, timeout_s=ping_timeout_s, is_handshake=True)
        except BaseException:
            self._terminate_owned_child()
            self._close_handles()
            raise
        if not resp.get("ok"):
            self.cleanup_and_close(timeout_s=5.0)
            raise PersistentSessionWorkerError(f"Worker handshake failed: {resp.get('error')}")
        return resp

    def _stdout_reader_loop(self, proc: subprocess.Popen[str]) -> None:
        stdout = proc.stdout
        if stdout is None:
            return
        try:
            for raw_line in stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    # Malformed IPC from child corrupts protocol trust; mark broken and wake waiters.
                    self._broken = True
                    self._wake_all_waiters({"ok": False, "error": "malformed_worker_ipc", "error_type": "ProtocolError"})
                    return
                if not isinstance(msg, dict) or "id" not in msg:
                    self._broken = True
                    self._wake_all_waiters({"ok": False, "error": "malformed_worker_ipc", "error_type": "ProtocolError"})
                    return
                req_id = msg.get("id")
                with self._lock:
                    q = self._resp_queues.pop(req_id, None)
                if q is not None:
                    q.put(msg)
        except Exception:
            self._broken = True
        finally:
            self._wake_all_waiters(None)

    def _wake_all_waiters(self, item: dict[str, Any] | None) -> None:
        with self._lock:
            queues = list(self._resp_queues.values())
            self._resp_queues.clear()
        for q in queues:
            q.put(item)

    def _verify_response_binding(self, resp: dict[str, Any], *, is_handshake: bool = False) -> None:
        if resp.get("session_uid") != self.session_uid:
            raise PersistentSessionWorkerError("Worker response session_uid mismatch.")
        reported_pid = resp.get("worker_pid")
        if is_handshake:
            # Windows venv python.exe is a trampoline stub whose Popen.pid can differ from the
            # child worker's os.getpid(); lock onto the authenticated worker PID at handshake.
            if type(reported_pid) is not int or reported_pid <= 0:
                raise PersistentSessionWorkerError("Worker handshake returned an invalid worker_pid.")
            self._worker_pid = reported_pid
        else:
            expected_pid = self._worker_pid if self._worker_pid is not None else self.worker_pid
            if expected_pid is not None and reported_pid != expected_pid:
                raise PersistentSessionWorkerError("Worker response worker_pid mismatch.")
        rbind = resp.get("binding")
        if isinstance(rbind, dict):
            if rbind.get("scenario_run_id") and rbind.get("scenario_run_id") != self.scenario_run_id:
                raise PersistentSessionWorkerError("Worker response scenario_run_id mismatch.")
            if rbind.get("device_id") and rbind.get("device_id") != self.device_id:
                raise PersistentSessionWorkerError("Worker response device_id mismatch.")

    def _send_and_wait(
        self,
        cmd: str,
        payload: dict[str, Any],
        *,
        timeout_s: float,
        is_handshake: bool = False,
    ) -> dict[str, Any]:
        if self._in_process_runtime is not None:
            with self._lock:
                req_id = self._next_id
                self._next_id += 1
            resp = self._in_process_runtime.handle_command(
                {"id": req_id, "cmd": cmd, "binding": self.binding, **payload}
            )
            self._verify_response_binding(resp, is_handshake=is_handshake)
            st = resp.get("state")
            if isinstance(st, dict) and "route_active" in st:
                self._last_route_active = bool(st["route_active"])
            return resp

        with self._lock:
            proc = self._proc
            if proc is None or proc.poll() is not None or self._broken:
                raise PersistentSessionWorkerError("worker_exited_before_response")
            req_id = self._next_id
            self._next_id += 1
            q: queue.Queue[dict[str, Any] | None] = queue.Queue(maxsize=1)
            self._resp_queues[req_id] = q
        msg = json.dumps({"id": req_id, "cmd": cmd, "binding": self.binding, **payload}, ensure_ascii=False) + "\n"
        try:
            with self._write_lock:
                assert proc.stdin is not None
                proc.stdin.write(msg)
                proc.stdin.flush()
        except (OSError, ValueError) as exc:
            with self._lock:
                self._resp_queues.pop(req_id, None)
            self._broken = True
            raise PersistentSessionWorkerError(f"worker_write_failed:{type(exc).__name__}") from exc

        try:
            resp = q.get(timeout=max(0.05, float(timeout_s)))
        except queue.Empty as exc:
            with self._lock:
                self._resp_queues.pop(req_id, None)
            raise TimeoutError(f"Persistent worker timed out after {timeout_s}s waiting for '{cmd}'.") from exc
        if resp is None:
            raise PersistentSessionWorkerError("worker_exited_before_response")
        if resp.get("error") == "malformed_worker_ipc":
            raise PersistentSessionWorkerError("malformed_worker_ipc")
        self._verify_response_binding(resp, is_handshake=is_handshake)
        st = resp.get("state")
        if isinstance(st, dict) and "route_active" in st:
            self._last_route_active = bool(st["route_active"])
        return resp

    def cancel_active(self) -> bool:
        """Send an immediate non-blocking cancel signal to the worker."""
        if self._in_process_runtime is not None:
            resp = self._in_process_runtime.handle_command({"id": 0, "cmd": "cancel", "binding": self.binding})
            return bool(resp.get("ok"))
        proc = self._proc
        if proc is None or proc.poll() is not None or self._broken:
            return False
        msg = json.dumps({"id": -1, "cmd": "cancel", "binding": self.binding}, ensure_ascii=False) + "\n"
        try:
            with self._write_lock:
                if proc.stdin is not None:
                    proc.stdin.write(msg)
                    proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    def run_step(
        self,
        config: dict[str, Any],
        output_dir: Path,
        *,
        timeout_s: float = 180.0,
        cancel_event: threading.Event | None = None,
        version: str = "",
        android: str = "",
        direct_hw_sha: str = "",
        observed_build: str = "",
        allow_ios_execution: bool = False,
    ) -> tuple[int, str, str]:
        """Dispatch one step to the owned persistent worker; return (rc, log_text, termination_reason)."""
        self.start()
        if cancel_event is not None and cancel_event.is_set():
            return 1, "Execution cancelled before worker dispatch.", "stop_requested"

        result_holder: dict[str, Any] = {}
        err_holder: list[BaseException] = []

        def _invoke() -> None:
            try:
                result_holder["resp"] = self._send_and_wait(
                    "run_step",
                    {
                        "config": config,
                        "output_dir": str(Path(output_dir).resolve()),
                        "version": version,
                        "android": android,
                        "direct_hw_sha": direct_hw_sha,
                        "observed_build": observed_build,
                        "allow_ios_execution": bool(allow_ios_execution),
                    },
                    timeout_s=timeout_s,
                )
            except BaseException as exc:
                err_holder.append(exc)

        if self._in_process_runtime is not None:
            _invoke()
        else:
            t = threading.Thread(target=_invoke, daemon=True)
            t.start()
            sent_cancel = False
            deadline = time.monotonic() + max(0.5, float(timeout_s)) + 5.0
            while t.is_alive():
                if cancel_event is not None and cancel_event.is_set() and not sent_cancel:
                    sent_cancel = True
                    self.cancel_active()
                    deadline = min(deadline, time.monotonic() + 5.0)
                if time.monotonic() >= deadline:
                    self._terminate_owned_child()
                    return 1, "Persistent worker timed out and owned child was terminated.", (
                        "stop_requested" if sent_cancel else "host_timeout"
                    )
                t.join(timeout=0.1)

        if err_holder:
            exc = err_holder[0]
            if isinstance(exc, TimeoutError):
                self._terminate_owned_child()
                return 1, str(exc), "host_timeout"
            self._broken = True
            self._terminate_owned_child()
            return 1, f"Persistent worker failed: {type(exc).__name__}: {exc}", "worker_error"

        resp = result_holder.get("resp") or {}
        if not resp.get("ok"):
            return 1, f"Worker rejected step: {resp.get('error_type')}: {resp.get('error')}", "worker_error"
        rc = int(resp.get("exit_code") if resp.get("exit_code") is not None else 1)
        term = "stop_requested" if resp.get("cancelled") else ""
        msg = f"Persistent worker (pid={resp.get('worker_pid')}, session_uid={self.session_uid}) completed step with exit={rc}."
        if resp.get("preflight_error"):
            msg += f" {resp['preflight_error']}"
        return rc, msg, term

    def _terminate_owned_child(self) -> None:
        """Terminate/kill ONLY our owned child subprocess handle and authenticated grandchild PID."""
        proc = self._proc
        worker_pid = self._worker_pid
        if proc is None:
            return
        if proc.poll() is None:
            if sys.platform == "win32":
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5.0,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                except OSError:
                    pass
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    pass
        if worker_pid and proc is not None and worker_pid != proc.pid:
            if sys.platform == "win32":
                try:
                    subprocess.run(
                        ["taskkill", "/PID", str(worker_pid), "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5.0,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
            else:
                try:
                    import signal
                    os.kill(worker_pid, signal.SIGKILL)
                except OSError:
                    pass
        self._broken = True

    def _close_handles(self) -> None:
        proc = self._proc
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
        if self._stderr_file is not None:
            try:
                self._stderr_file.close()
            except OSError:
                pass
            self._stderr_file = None

    def _unconfirmed_cleanup_evidence(self, error_code: str, note: str = "") -> dict[str, Any]:
        return {
            "route_active_at_end": bool(self._last_route_active),
            "route_stopped": False,
            "location_reset_attempted": False,
            "location_reset_confirmed": False,
            "residual_location_state_possible": True,
            "worker_pid": self.worker_pid,
            "session_uid": self.session_uid,
            "driver_quit_attempted": False,
            "driver_quit_returned": False,
            "error": error_code,
            "note": note or "Worker exited, hung, or returned malformed IPC before confirming route stop and location reset.",
            "binding": _public_binding(self.binding),
        }

    def cleanup_and_close(self, *, timeout_s: float = 15.0) -> dict[str, Any]:
        """Request verified cleanup and shutdown; recover honestly if worker crashed or hung."""
        with self._lock:
            if self._closed and self._cleanup_evidence is not None:
                return dict(self._cleanup_evidence)

        if self._in_process_runtime is not None:
            try:
                resp = self._in_process_runtime.handle_command({"id": -2, "cmd": "shutdown", "binding": self.binding})
                if resp.get("ok") and isinstance(resp.get("cleanup_evidence"), dict):
                    ev = dict(resp["cleanup_evidence"])
                else:
                    ev = self._unconfirmed_cleanup_evidence(str(resp.get("error") or "shutdown_failed"))
            except Exception as exc:
                ev = self._unconfirmed_cleanup_evidence(f"shutdown_exception:{type(exc).__name__}")
            self._cleanup_evidence = ev
            self._closed = True
            return dict(ev)

        proc = self._proc
        if proc is None:
            ev = {
                "route_active_at_end": False,
                "route_stopped": False,
                "location_reset_attempted": False,
                "location_reset_confirmed": False,
                "residual_location_state_possible": False,
                "worker_pid": None,
                "session_uid": self.session_uid,
                "driver_quit_attempted": False,
                "driver_quit_returned": False,
                "error": "",
                "note": "Worker subprocess was never started.",
                "binding": _public_binding(self.binding),
            }
            self._cleanup_evidence = ev
            self._closed = True
            return dict(ev)

        if proc.poll() is not None or self._broken:
            self._terminate_owned_child()
            self._close_handles()
            ev = self._unconfirmed_cleanup_evidence("worker_exited_before_cleanup_confirmation")
            self._cleanup_evidence = ev
            self._closed = True
            return dict(ev)

        try:
            resp = self._send_and_wait("shutdown", {}, timeout_s=timeout_s)
            if not resp.get("ok") or not isinstance(resp.get("cleanup_evidence"), dict):
                ev = self._unconfirmed_cleanup_evidence(str(resp.get("error") or "worker_cleanup_failed"))
            else:
                ev = dict(resp["cleanup_evidence"])
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._terminate_owned_child()
        except TimeoutError:
            self._terminate_owned_child()
            ev = self._unconfirmed_cleanup_evidence(
                "worker_cleanup_timeout",
                f"Worker did not confirm cleanup within {timeout_s}s; only the owned child PID was terminated.",
            )
        except PersistentSessionWorkerError as exc:
            self._terminate_owned_child()
            code = str(exc) if "malformed" in str(exc) else "worker_exited_before_cleanup_confirmation"
            ev = self._unconfirmed_cleanup_evidence(code)
        finally:
            self._close_handles()
            self._closed = True

        self._cleanup_evidence = ev
        return dict(ev)


def run_stdio_worker() -> int:
    """Entry point for ``python -m puma_canvas.engine.persistent_session_worker``."""
    # Reserve original stdout fd strictly for JSON-RPC protocol frames; redirect stray prints to stderr.
    proto_fd = os.dup(sys.stdout.fileno())
    proto_out = os.fdopen(proto_fd, "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr
    write_lock = threading.Lock()

    def _emit(obj: dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False, default=action_runner._json_default) + "\n"
        with write_lock:
            proto_out.write(line)
            proto_out.flush()

    runtime = WorkerRuntime()
    cmd_queue: queue.Queue[dict[str, Any] | None] = queue.Queue()
    stop_flag = threading.Event()

    def _cleanup_atexit() -> None:
        try:
            runtime.cleanup()
        except Exception:
            pass
        try:
            runtime._dispose_isolation()
        except Exception:
            pass

    atexit.register(_cleanup_atexit)

    def _reader() -> None:
        try:
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    req = json.loads(line)
                except ValueError as exc:
                    _emit({
                        "id": None,
                        "ok": False,
                        "error_type": "JSONDecodeError",
                        "error": f"Malformed IPC request: {exc}",
                        "session_uid": str(runtime.binding.get("session_uid") or ""),
                        "worker_pid": os.getpid(),
                        "binding": _public_binding(runtime.binding),
                    })
                    continue
                if not isinstance(req, dict):
                    _emit({
                        "id": None,
                        "ok": False,
                        "error_type": "ValueError",
                        "error": "IPC request must be a JSON object.",
                        "session_uid": str(runtime.binding.get("session_uid") or ""),
                        "worker_pid": os.getpid(),
                        "binding": _public_binding(runtime.binding),
                    })
                    continue
                cmd = str(req.get("cmd") or "").strip().lower()
                if cmd == "cancel":
                    # Handle cancel out-of-band so an active wait_until_route_finished unblocks immediately.
                    resp = runtime.handle_command(req)
                    if req.get("id") != -1:
                        _emit(resp)
                    continue
                cmd_queue.put(req)
                if cmd == "shutdown":
                    return
        finally:
            cmd_queue.put(None)

    reader = threading.Thread(target=_reader, name="puma-worker-stdin", daemon=True)
    reader.start()
    try:
        while not stop_flag.is_set():
            req = cmd_queue.get()
            if req is None:
                runtime.cleanup()
                runtime._dispose_isolation()
                break
            resp = runtime.handle_command(req)
            _emit(resp)
            if resp.get("shutting_down"):
                stop_flag.set()
                break
    finally:
        try:
            proto_out.close()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(run_stdio_worker())
