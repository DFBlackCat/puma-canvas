"""Route lifecycle characterization & persistent worker contract suite (Operation PARITY).

Covers:
- ``TestParityRouteLifecycleCharacterization``: regression proof documenting legacy
  per-step non-persistent ``action_runner._execute()`` teardown behavior (cb0be0c).
- ``TestParityRouteLifecycleContracts``: persistent session worker contracts via
  ``PersistentSessionWorkerClient`` / ``WorkerRuntime`` AND real child subprocess IPC
  across ALL 3 mandatory operator workflows on Android & iOS doubles:
    * Workflow 1: ``google_maps.search_place("Enderby")`` -> ``get_directions("Warwick")``
      (actual origin is current device GPS, NOT prior search).
    * Workflow 2 (Android & iOS): explicit route ``"Enderby" -> "Warwick"`` at ``30 km/h``,
      ``update_route_speed(50)``, ``is_route_finished()`` (``False``), interleaved
      independent app step (``google_chrome.visit_url`` / ``ios_safari.visit_url``),
      ``wait_until_route_finished``, ``stop_route``, verified ``cleanup_evidence``,
      plus ``speed=0`` pause/resume.
    * Workflow 3: temporary ``.gpx`` file & ordered ``points`` list -> speed update ->
      cancel during ``wait_until_route_finished`` -> reconnect in new worker verifying
      NO stale route reused -> real subprocess IPC workflow -> forced child subprocess
      crash verifying ``location_reset_confirmed=False`` and
      ``residual_location_state_possible=True``.
    * Journal & export propagation: ``simulated_location``, ``location_provenance``,
      and ``cleanup_evidence`` flowing into ``journal_store.record_automated_action()``
      and ``export.export_journal_bundle()``.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import sys
import tempfile
import threading
import time
import unittest
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_runner  # noqa: E402
import export  # noqa: E402
import journal_store  # noqa: E402
import workbench as wb  # noqa: E402
from puma_canvas.engine.persistent_session_worker import (  # noqa: E402
    PersistentSessionWorkerClient,
    WorkerRuntime,
)

SYNTH_UDID = "SYNTH-ROUTE-DEV-001"
SYNTH_IOS_UDID = "00008110-0000000000000042"
PINNED_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
GMAPS_PACKAGE = "com.google.android.apps.maps"
GMAPS_VERSION = "26.47.00"
CHROME_PACKAGE = "com.android.chrome"
CHROME_VERSION = "131.0.6778.39"
APPLE_MAPS_PACKAGE = "com.apple.Maps"
SAFARI_PACKAGE = "com.apple.mobilesafari"
IOS_VERSION = "18.2"

_VALID_GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="puma-canvas-parity-test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk>
    <name>Enderby to Warwick Synthetic</name>
    <trkseg>
      <trkpt lat="52.5830" lon="-1.2130"><ele>80.0</ele></trkpt>
      <trkpt lat="52.4500" lon="-1.3900"><ele>85.0</ele></trkpt>
      <trkpt lat="52.2820" lon="-1.5840"><ele>70.0</ele></trkpt>
    </trkseg>
  </trk>
</gpx>
"""


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


@dataclass
class _FakePoint:
    latitude: float
    longitude: float
    altitude: float = 0.0


class _FakeRouteSimulator:
    """Lifecycle-aware double mirroring puma.utils.route_simulator.RouteSimulator."""

    def __init__(
        self,
        driver: _FakePumaDriver,
        runtime: _SimulatedProcessRuntime,
        location_update_interval: float = 1.0,
    ) -> None:
        self.driver = driver
        self.runtime = runtime
        self.location_update_interval = location_update_interval
        self._current_speed: float = 0.0
        self._current_location: _FakePoint | None = None
        self._next_locations: list[_FakePoint] | None = []
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self.stop_route_calls = 0
        self.speed_updates: list[float] = []
        self.wait_timeouts: list[float | None] = []
        self.killed_by_process_exit = False
        self.source_kind = ""

    def update_speed(
        self,
        speed: float,
        variance_absolute: float = 0,
        variance_relative: float = 0.0,
    ) -> None:
        self._current_speed = float(speed)
        self.speed_updates.append(float(speed))
        self.runtime.events.append(("simulator_update_speed", {"speed": float(speed)}))

    def execute_route_with_points(self, point_list: list[_FakePoint], *, source_kind: str = "points") -> None:
        if not point_list:
            raise ValueError("A route needs at least one point")
        self.source_kind = source_kind
        self._next_locations = list(point_list)
        self._current_location = self._next_locations.pop(0)
        self.driver.set_location(
            self._current_location.latitude,
            self._current_location.longitude,
            self._current_location.altitude,
            self._current_speed,
        )
        self._start_route()

    def _start_route(self) -> None:
        self._threads = [
            threading.Thread(target=self._daemon_loop, args=(name,), daemon=True)
            for name in ("route_loop", "appium_loop")
        ]
        for thread in self._threads:
            thread.start()
        self.runtime.events.append(
            (
                "route_threads_started",
                {"daemon": all(t.daemon for t in self._threads), "count": len(self._threads)},
            )
        )

    def _daemon_loop(self, name: str) -> None:
        self._stop_event.wait(timeout=5.0)
        self.runtime.events.append(("route_thread_exited", {"name": name}))

    def is_route_finished(self) -> bool:
        return not self._next_locations

    def wait_until_route_finished(self, timeout: float = None) -> bool:
        self.wait_timeouts.append(timeout)
        if self.is_route_finished():
            return True
        if self.runtime.wait_blocks_until_cancel is not None:
            # Block until cancelled or short safety timeout so cancel_active() can interrupt mid-wait.
            cancelled = self.runtime.wait_blocks_until_cancel.wait(timeout=2.0)
            if cancelled:
                self.runtime.events.append(("wait_interrupted_by_cancel", {"timeout": timeout}))
            return self.is_route_finished()
        wait_s = 0.02 if timeout is None else min(max(float(timeout), 0.0), 0.02)
        self._stop_event.wait(timeout=wait_s)
        return self.is_route_finished()

    def stop_route(self) -> None:
        self.stop_route_calls += 1
        self._next_locations = None
        self._current_location = None
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=1.0)
        self.runtime.events.append(("simulator_stop_route", {"calls": self.stop_route_calls}))

    def abort_for_process_exit(self) -> None:
        self.killed_by_process_exit = True
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=1.0)

    def has_live_daemon_threads(self) -> bool:
        return bool(self._threads) and all(t.is_alive() for t in self._threads)


class _SimulatedProcessRuntime:
    """Models module-level ``puma_driver._routes`` inside a single runner/worker process."""

    def __init__(self, *, platform: str = "android") -> None:
        self.platform = platform
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.routes: dict[str, _FakeRouteSimulator] = {}
        self.routes_lock = threading.Lock()
        self.all_simulators: list[_FakeRouteSimulator] = []
        self.drivers: list[_FakePumaDriver] = []
        self.remotes: list[_FakeRemoteWebDriver] = []
        self.reset_location_calls = 0
        self.spoofed_location: tuple[float, float, float | None, float | None] | None = None
        self.current_device_gps: tuple[float, float] = (51.5074, -0.1278)
        self.last_search_query: str = ""
        self.last_directions_origin: str = ""
        self.visited_urls: list[str] = []
        self.process_generation = 0
        self.wait_blocks_until_cancel: threading.Event | None = None

    def simulate_runner_process_exit(self) -> list[_FakeRouteSimulator]:
        self.process_generation += 1
        with self.routes_lock:
            orphaned = list(self.routes.values())
            self.routes.clear()
        for sim in orphaned:
            sim.abort_for_process_exit()
        self.events.append(
            (
                "process_exit_routes_destroyed",
                {"generation": self.process_generation, "orphaned_count": len(orphaned)},
            )
        )
        return orphaned

    def cleanup_all(self) -> None:
        with self.routes_lock:
            remaining = list(self.routes.values())
            self.routes.clear()
        for sim in self.all_simulators:
            sim.abort_for_process_exit()
        for sim in remaining:
            sim.abort_for_process_exit()


class _FakeRemoteWebDriver:
    def __init__(self, runtime: _SimulatedProcessRuntime, udid: str) -> None:
        self.runtime = runtime
        self.session_id = f"synth-session-{len(runtime.remotes) + 1}"
        self.capabilities = {"udid": udid, "platformName": "iOS" if runtime.platform == "ios" else "Android"}
        self.current_package = APPLE_MAPS_PACKAGE if runtime.platform == "ios" else GMAPS_PACKAGE
        self.current_activity = ".MapsActivity"
        self.page_source = "<hierarchy/>"
        self.quit_calls = 0
        self.session_alive = True
        runtime.remotes.append(self)

    def quit(self) -> None:
        self.quit_calls += 1
        self.session_alive = False
        self.runtime.events.append(("driver_quit", {"session_id": self.session_id, "quit_calls": self.quit_calls}))

    def save_screenshot(self, _path: str) -> bool:
        return False


class _FakeOptions:
    def __init__(self, udid: str) -> None:
        self.udid = udid


class _FakePumaDriver:
    """Lifecycle-aware double mirroring puma.state_graph.puma_driver.PumaDriver."""

    def __init__(self, runtime: _SimulatedProcessRuntime, udid: str) -> None:
        self.runtime = runtime
        self.options = _FakeOptions(udid)
        self.udid = udid
        self.driver = _FakeRemoteWebDriver(runtime, udid)
        self.gtl_logger = logging.getLogger("test.parity.route")
        runtime.drivers.append(self)
        runtime.events.append(("driver_init", {"udid": udid, "session_id": self.driver.session_id}))

    def _route(self) -> _FakeRouteSimulator | None:
        return self.runtime.routes.get(self.options.udid)

    def _check_no_route_running(self) -> None:
        if not self.is_route_finished():
            raise RuntimeError(
                f"Device {self.options.udid} is already traveling a route. Stop it first with stop_route()"
            )

    def set_location(
        self,
        latitude: float,
        longitude: float,
        altitude: float = None,
        speed: float = None,
    ) -> None:
        self.runtime.spoofed_location = (float(latitude), float(longitude), altitude, speed)
        self.runtime.events.append(("set_location", {"lat": float(latitude), "lon": float(longitude), "speed": speed}))

    def reset_location(self) -> None:
        self.runtime.reset_location_calls += 1
        self.runtime.spoofed_location = None
        self.runtime.events.append(("reset_location", {"calls": self.runtime.reset_location_calls}))

    def start_route_with_queries(
        self,
        from_query: str,
        to_query: str,
        transport_mode: str,
        speed: float,
        variance_absolute: float = 0,
        variance_relative: float = 0.0,
    ) -> None:
        self._check_no_route_running()
        points = [_FakePoint(52.583, -1.213, 80.0), _FakePoint(52.450, -1.390, 85.0), _FakePoint(52.282, -1.584, 70.0)]
        self._start_sim(points, speed, variance_absolute, variance_relative, source_kind="queries")
        self.runtime.events.append(
            ("start_route_with_queries", {"from": from_query, "to": to_query, "mode": transport_mode, "speed": speed})
        )

    def start_route_with_points(
        self,
        points: list[Any],
        speed: float,
        variance_absolute: float = 0,
        variance_relative: float = 0.0,
    ) -> None:
        self._check_no_route_running()
        converted = [
            _FakePoint(float(p.latitude), float(p.longitude), float(getattr(p, "altitude", 0.0) or 0.0))
            for p in points
        ]
        self._start_sim(converted, speed, variance_absolute, variance_relative, source_kind="points")
        self.runtime.events.append(("start_route_with_points", {"count": len(converted), "speed": speed}))

    def start_route_with_gpx(
        self,
        gpx_file: str,
        speed: float,
        variance_absolute: float = 0,
        variance_relative: float = 0.0,
    ) -> None:
        self._check_no_route_running()
        if not Path(gpx_file).is_file():
            raise FileNotFoundError(f"GPX file not found: {gpx_file}")
        points = [_FakePoint(52.583, -1.213, 80.0), _FakePoint(52.450, -1.390, 85.0), _FakePoint(52.282, -1.584, 70.0)]
        self._start_sim(points, speed, variance_absolute, variance_relative, source_kind="gpx")
        self.runtime.events.append(("start_route_with_gpx", {"gpx_file": gpx_file, "speed": speed}))

    def _start_sim(
        self,
        points: list[_FakePoint],
        speed: float,
        variance_absolute: float,
        variance_relative: float,
        *,
        source_kind: str,
    ) -> None:
        with self.runtime.routes_lock:
            self._check_no_route_running()
            sim = _FakeRouteSimulator(self, self.runtime)
            sim.update_speed(speed, variance_absolute, variance_relative)
            sim.execute_route_with_points(points, source_kind=source_kind)
            self.runtime.routes[self.options.udid] = sim
            self.runtime.all_simulators.append(sim)

    def update_route_speed(
        self,
        speed: float,
        variance_absolute: float = 0,
        variance_relative: float = 0.0,
    ) -> None:
        route = self._route()
        if route is None:
            raise RuntimeError(
                "No route is being traveled. Start one with one of the start_route_... methods"
            )
        route.update_speed(speed, variance_absolute, variance_relative)
        self.runtime.events.append(("update_route_speed", {"speed": speed}))

    def is_route_finished(self) -> bool:
        route = self._route()
        result = route is None or route.is_route_finished()
        self.runtime.events.append(("is_route_finished", {"route_present": route is not None, "result": result}))
        return result

    def wait_until_route_finished(self, timeout: float = None) -> bool:
        route = self._route()
        result = route is None or route.wait_until_route_finished(timeout)
        self.runtime.events.append(
            ("wait_until_route_finished", {"route_present": route is not None, "timeout": timeout, "result": result})
        )
        return result

    def stop_route(self, reset_location: bool = True) -> None:
        with self.runtime.routes_lock:
            route = self.runtime.routes.pop(self.options.udid, None)
        if route is not None:
            route.stop_route()
        self.runtime.events.append(
            ("driver_stop_route", {"route_present": route is not None, "reset_location": reset_location})
        )
        if reset_location:
            self.reset_location()


def _make_shared_driver_getter(runtime: _SimulatedProcessRuntime):
    holder: dict[str, _FakePumaDriver] = {}

    def _get(udid: str) -> _FakePumaDriver:
        if udid not in holder:
            holder[udid] = _FakePumaDriver(runtime, udid)
        return holder[udid]

    return _get


def _make_google_maps_double_cls(runtime: _SimulatedProcessRuntime, get_driver=None):
    driver_fn = get_driver or (lambda udid: _FakePumaDriver(runtime, udid))

    class _FakeGoogleMaps:
        def __init__(self, device_udid: str, appium_server: str = "http://127.0.0.1:4723", **kwargs: Any) -> None:
            self.driver = driver_fn(device_udid)
            self.states: list[Any] = []
            self.app_popups: list[Any] = []
            self.gtl_logger = logging.getLogger("test.parity.gmaps")

        def search_place(self, search_string: str) -> None:
            runtime.last_search_query = search_string
            runtime.events.append(("search_place", {"search_string": search_string}))

        def get_directions(self, search_string: str, transport_type: Any = "CAR") -> None:
            # Mirrors real Google Maps behavior: directions start from current GPS, NOT prior search_place.
            origin = f"current_gps:{runtime.current_device_gps[0]},{runtime.current_device_gps[1]}"
            runtime.last_directions_origin = origin
            runtime.events.append(
                ("get_directions", {"search_string": search_string, "origin": origin, "transport_type": str(transport_type)})
            )

        def start_navigation(self, search_string: str, transport_type: Any = "CAR", time_to_wait: int = 10) -> None:
            runtime.events.append(
                ("start_navigation", {"search_string": search_string, "transport_type": str(transport_type)})
            )

        def end_navigation(self) -> None:
            runtime.events.append(("end_navigation", {}))

        def start_route(
            self,
            from_query: str,
            to_query: str,
            speed: float,
            transport_type: Any = "CAR",
        ) -> None:
            self.driver.start_route_with_queries(from_query, to_query, "car", 0)
            try:
                self.start_navigation(to_query, transport_type)
            except Exception:
                self.driver.stop_route()
                raise
            self.driver.update_route_speed(speed)
            runtime.events.append(("start_route_returned", {"speed": speed}))

        def stop_route(self) -> None:
            self.driver.stop_route()
            self.end_navigation()

    return _FakeGoogleMaps


def _make_apple_maps_double_cls(runtime: _SimulatedProcessRuntime, get_driver):
    class _FakeAppleMaps:
        def __init__(self, device_udid: str, appium_server: str = "http://127.0.0.1:4723", **kwargs: Any) -> None:
            self.driver = get_driver(device_udid)
            self.states: list[Any] = []
            self.app_popups: list[Any] = []
            self.gtl_logger = logging.getLogger("test.parity.amaps")

        def start_navigation(self, search_string: str, transport_type: Any = "CAR") -> None:
            runtime.events.append(("ios_start_navigation", {"search_string": search_string, "transport_type": str(transport_type)}))

        def end_navigation(self) -> None:
            runtime.events.append(("ios_end_navigation", {}))

        def start_route(self, from_query: str, to_query: str, speed: int, transport_type: Any = "CAR") -> None:
            if type(speed) is not int:
                raise TypeError(f"AppleMaps.start_route requires int speed, got {type(speed).__name__}")
            self.driver.start_route_with_queries(from_query, to_query, "car", 0)
            self.start_navigation(to_query, transport_type)
            self.driver.update_route_speed(speed)
            runtime.events.append(("ios_start_route_returned", {"speed": speed}))

        def stop_route(self) -> None:
            self.driver.stop_route()
            self.end_navigation()

    return _FakeAppleMaps


def _make_browser_double_cls(runtime: _SimulatedProcessRuntime, get_driver, *, label: str):
    class _FakeBrowser:
        def __init__(self, device_udid: str, appium_server: str = "http://127.0.0.1:4723", **kwargs: Any) -> None:
            self.driver = get_driver(device_udid)
            self.states: list[Any] = []
            self.app_popups: list[Any] = []
            self.gtl_logger = logging.getLogger(f"test.parity.{label}")

        def visit_url(self, url: str, tab_index: int = 1) -> None:
            runtime.visited_urls.append(url)
            runtime.events.append((f"{label}_visit_url", {"url": url, "tab_index": tab_index}))

    return _FakeBrowser


def _make_driver_cap_double_cls(runtime: _SimulatedProcessRuntime, get_driver):
    class _FakeDriverCap:
        def __init__(self, device_udid: str, appium_server: str = "http://127.0.0.1:4723", **kwargs: Any) -> None:
            self.driver = get_driver(device_udid)
            self.states: list[Any] = []
            self.app_popups: list[Any] = []
            self.gtl_logger = logging.getLogger("test.parity.driver_cap")

        def set_location(self, latitude: float, longitude: float, altitude: float = None, speed: float = None) -> None:
            self.driver.set_location(latitude, longitude, altitude, speed)

        def reset_location(self) -> None:
            self.driver.reset_location()

        def start_route_with_points(self, points: list[Any], speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
            self.driver.start_route_with_points(points, speed, variance_absolute, variance_relative)

        def start_route_with_gpx(self, gpx_file: str, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
            self.driver.start_route_with_gpx(gpx_file, speed, variance_absolute, variance_relative)

        def start_route_with_queries(self, from_query: str, to_query: str, transport_mode: str, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
            self.driver.start_route_with_queries(from_query, to_query, transport_mode, speed, variance_absolute, variance_relative)

        def update_route_speed(self, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
            self.driver.update_route_speed(speed, variance_absolute, variance_relative)

        def is_route_finished(self) -> bool:
            return self.driver.is_route_finished()

        def wait_until_route_finished(self, timeout: float = None) -> bool:
            return self.driver.wait_until_route_finished(timeout)

        def stop_route(self, reset_location: bool = True) -> None:
            self.driver.stop_route(reset_location=reset_location)

    return _FakeDriverCap


def _make_step_config(
    step: dict[str, Any],
    *,
    app_id: str = "google_maps",
    name: str = "Google Maps",
    package: str = GMAPS_PACKAGE,
    platform: str = "android",
    version: str = GMAPS_VERSION,
    driver_capability: bool = False,
    persistent_appium_session: bool = False,
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "id": app_id,
        "name": name,
        "package": package,
        "platform": platform,
        "version": version,
        "commit": PINNED_COMMIT,
        "revision": 1,
        "appium": "http://127.0.0.1:4723",
        "research": str(REPO_ROOT),
        "steps": [step],
        "policies": {"require_app_version": False},
    }
    if driver_capability:
        cfg["driver_capability"] = True
    if persistent_appium_session:
        cfg["persistent_appium_session"] = True
    return cfg


def _step(action: str, arguments: dict[str, Any], *, label: str = "", check: str = "manual") -> dict[str, Any]:
    return {
        "action": action,
        "label": label or action.replace("_", " ").capitalize(),
        "arguments": arguments,
        "expected": f"Execute {action}",
        "check": check,
        "target": "",
        "screenshot": False,
    }


def _load_single_report(out_dir: Path) -> dict[str, Any]:
    reports = list(out_dir.glob("WB-*/results.json"))
    if len(reports) != 1:
        raise AssertionError(f"Expected 1 results.json under {out_dir}, found {len(reports)}")
    return json.loads(reports[0].read_text(encoding="utf-8"))


def _write_subprocess_double_module(mod_dir: Path) -> None:
    """Write a self-contained synthetic module for real subprocess IPC tests."""
    (mod_dir / "synth_worker_doubles.py").write_text(
        '''"""Synthetic IPC test doubles for PersistentSessionWorkerClient subprocess tests."""
from __future__ import annotations

import logging
import os
import threading
import time

_ROUTES: dict[str, dict] = {}
_REMOTES: dict[str, object] = {}


class _FakeRemote:
    def __init__(self, udid: str) -> None:
        self.udid = udid
        self.session_id = f"ipc-sess-{os.getpid()}"
        self.current_package = "com.example.synth"
        self.current_activity = ".Main"
        self.page_source = "<hierarchy/>"
        self.quit_calls = 0

    def quit(self) -> None:
        self.quit_calls += 1


class _FakeDriver:
    def __init__(self, udid: str) -> None:
        self.udid = udid
        self.driver = _REMOTES.setdefault(udid, _FakeRemote(udid))

    def start_route_with_queries(self, from_query: str, to_query: str, transport_mode: str, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
        _ROUTES[self.udid] = {"from": from_query, "to": to_query, "mode": transport_mode, "speed": float(speed), "finished": False}

    def update_route_speed(self, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
        if self.udid not in _ROUTES:
            raise RuntimeError("No route is being traveled. Start one with one of the start_route_... methods")
        _ROUTES[self.udid]["speed"] = float(speed)

    def is_route_finished(self) -> bool:
        r = _ROUTES.get(self.udid)
        return r is None or bool(r["finished"])

    def wait_until_route_finished(self, timeout: float = None) -> bool:
        if self.is_route_finished():
            return True
        time.sleep(min(float(timeout or 0.05), 0.05))
        return self.is_route_finished()

    def stop_route(self, reset_location: bool = True) -> None:
        _ROUTES.pop(self.udid, None)

    def reset_location(self) -> None:
        pass


class _BaseApp:
    def __init__(self, device_udid: str, appium_server: str = "", **kwargs) -> None:
        # Mirror real PumaDriver (self.driver IS the WebDriver remote handle).
        self.driver = _REMOTES.setdefault(device_udid, _FakeRemote(device_udid))
        self._udid = device_udid
        self.states = []
        self.app_popups = []
        self.gtl_logger = logging.getLogger("synth.ipc")

    def start_route_with_queries(self, from_query: str, to_query: str, transport_mode: str, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
        _ROUTES[self._udid] = {"from": from_query, "to": to_query, "mode": transport_mode, "speed": float(speed), "finished": False}

    def update_route_speed(self, speed: float, variance_absolute: float = 0, variance_relative: float = 0.0) -> None:
        if self._udid not in _ROUTES:
            raise RuntimeError("No route is being traveled. Start one with one of the start_route_... methods")
        _ROUTES[self._udid]["speed"] = float(speed)

    def is_route_finished(self) -> bool:
        r = _ROUTES.get(self._udid)
        return r is None or bool(r["finished"])

    def wait_until_route_finished(self, timeout: float = None) -> bool:
        if self.is_route_finished():
            return True
        time.sleep(min(float(timeout or 0.05), 0.05))
        return self.is_route_finished()

    def stop_route(self, reset_location: bool = True) -> None:
        _ROUTES.pop(self._udid, None)

    def reset_location(self) -> None:
        pass


class SynthDriverCap(_BaseApp):
    pass
''',
        encoding="utf-8",
    )


class _BaseRouteLifecycleTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.runtime = _SimulatedProcessRuntime()
        self.tmp = tempfile.TemporaryDirectory(prefix="puma-parity-route-")
        self.out_root = Path(self.tmp.name)
        self.addCleanup(self.runtime.cleanup_all)
        self.addCleanup(self.tmp.cleanup)
        self.gmaps_cls = _make_google_maps_double_cls(self.runtime)

    def _run_start_route_step(self, *, name: str = "step1", persistent: bool = False) -> tuple[int, dict[str, Any]]:
        step = _step(
            "start_route",
            {
                "from_query": "Louvre, Paris",
                "to_query": "Eiffel Tower, Paris",
                "speed": 30,
                "transport_type": "CAR",
            },
            label="Start route",
        )
        step_out = self.out_root / name
        rc = action_runner._execute(
            _make_step_config(step, persistent_appium_session=persistent),
            self.gmaps_cls,
            {},
            SYNTH_UDID,
            step_out,
            GMAPS_VERSION,
            "15",
        )
        return rc, _load_single_report(step_out)


class TestParityRouteLifecycleCharacterization(_BaseRouteLifecycleTestCase):
    """Regression proof of legacy non-persistent per-step teardown (cb0be0c)."""

    def test_cb0be0c_quits_immediately_and_destroys_route_between_steps(self) -> None:
        rc1, report1 = self._run_start_route_step()
        self.assertEqual(rc1, 0)
        self.assertEqual(len(self.runtime.all_simulators), 1)
        sim1 = self.runtime.all_simulators[0]

        event_names = [name for name, _ in self.runtime.events]
        returned_idx = event_names.index("start_route_returned")
        quit_idx = event_names.index("driver_quit")
        self.assertGreater(quit_idx, returned_idx)
        self.assertEqual(event_names[returned_idx + 1], "driver_quit")
        self.assertEqual(self.runtime.remotes[0].quit_calls, 1)
        self.assertFalse(self.runtime.remotes[0].session_alive)

        lifecycle1 = report1["metadata"]["driver_lifecycle"]
        self.assertEqual(lifecycle1["teardown"], "driver_quit_returned_cleanup_not_verified")
        self.assertFalse(lifecycle1["independent_cleanup_verified"])
        self.assertEqual(sim1.stop_route_calls, 0)
        self.assertEqual(self.runtime.reset_location_calls, 0)
        self.assertIsNotNone(self.runtime.spoofed_location)

        orphaned = self.runtime.simulate_runner_process_exit()
        self.assertEqual(orphaned, [sim1])
        self.assertFalse(sim1.has_live_daemon_threads())
        self.assertNotIn(SYNTH_UDID, self.runtime.routes)

        step2_driver = _FakePumaDriver(self.runtime, SYNTH_UDID)
        with self.assertRaisesRegex(RuntimeError, "No route is being traveled"):
            step2_driver.update_route_speed(50)
        self.assertTrue(step2_driver.is_route_finished())
        self.assertTrue(step2_driver.wait_until_route_finished(timeout=5))

        step2_driver.stop_route()
        self.assertEqual(sim1.stop_route_calls, 0)
        self.assertEqual(self.runtime.reset_location_calls, 1)


class TestParityRouteLifecycleContracts(unittest.TestCase):
    """PersistentSessionWorkerClient / WorkerRuntime contracts for Workflows 1, 2, 3, and Journal."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="puma-parity-worker-")
        self.out_root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _build_inproc_client(
        self,
        runtime: _SimulatedProcessRuntime,
        *,
        run_id: str,
        device_id: str,
        serial: str,
        platform: str = "android",
    ) -> PersistentSessionWorkerClient:
        get_driver = _make_shared_driver_getter(runtime)
        classes = {
            "google_maps": _make_google_maps_double_cls(runtime, get_driver),
            "google_chrome": _make_browser_double_cls(runtime, get_driver, label="chrome"),
            "ios_apple_maps": _make_apple_maps_double_cls(runtime, get_driver),
            "ios_safari": _make_browser_double_cls(runtime, get_driver, label="safari"),
            "device_location": _make_driver_cap_double_cls(runtime, get_driver),
            "ios_device_location": _make_driver_cap_double_cls(runtime, get_driver),
        }
        worker_rt = WorkerRuntime(class_resolver=lambda cfg: classes[str(cfg["id"])])
        return PersistentSessionWorkerClient(
            scenario_run_id=run_id,
            device_id=device_id,
            serial=serial,
            hardware_serial_sha256=_sha256(serial),
            platform=platform,
            appium_server="http://127.0.0.1:4723",
            runtime=worker_rt,
        )

    def test_workflow_1_search_then_directions_uses_current_gps_not_search(self) -> None:
        sim_rt = _SimulatedProcessRuntime(platform="android")
        self.addCleanup(sim_rt.cleanup_all)
        client = self._build_inproc_client(sim_rt, run_id="srun-wf1", device_id="dev-a1", serial=SYNTH_UDID)
        try:
            rc1, _log1, _ = client.run_step(
                _make_step_config(_step("search_place", {"search_string": "Enderby"})),
                self.out_root / "wf1-1",
                version=GMAPS_VERSION,
                android="15",
            )
            rc2, _log2, _ = client.run_step(
                _make_step_config(_step("get_directions", {"search_string": "Warwick", "transport_type": "CAR"})),
                self.out_root / "wf1-2",
                version=GMAPS_VERSION,
                android="15",
            )
            self.assertEqual((rc1, rc2), (0, 0))
            self.assertEqual(sim_rt.last_search_query, "Enderby")
            # Origin is current device GPS, NOT prior search_place("Enderby").
            self.assertTrue(sim_rt.last_directions_origin.startswith("current_gps:"))
            self.assertNotIn("Enderby", sim_rt.last_directions_origin)
            self.assertIsNone(sim_rt.spoofed_location)
        finally:
            ev = client.cleanup_and_close()
            self.assertFalse(ev["residual_location_state_possible"])

    def test_workflow_2_android_and_ios_route_with_interleaved_app_and_pause_resume(self) -> None:
        specs = (
            ("android", SYNTH_UDID, "google_maps", GMAPS_PACKAGE, GMAPS_VERSION, "device_location", "google_chrome", CHROME_PACKAGE, CHROME_VERSION),
            ("ios", SYNTH_IOS_UDID, "ios_apple_maps", APPLE_MAPS_PACKAGE, IOS_VERSION, "ios_device_location", "ios_safari", SAFARI_PACKAGE, IOS_VERSION),
        )
        for plat, serial, maps_id, maps_pkg, maps_ver, loc_id, browser_id, browser_pkg, browser_ver in specs:
            with self.subTest(platform=plat):
                sim_rt = _SimulatedProcessRuntime(platform=plat)
                self.addCleanup(sim_rt.cleanup_all)
                client = self._build_inproc_client(sim_rt, run_id=f"srun-wf2-{plat}", device_id=f"dev-{plat}", serial=serial, platform=plat)
                try:
                    # 1. Start route Enderby -> Warwick at 30 km/h.
                    rc1, _, _ = client.run_step(
                        _make_step_config(
                            _step("start_route", {"from_query": "Enderby", "to_query": "Warwick", "speed": 30, "transport_type": "CAR"}),
                            app_id=maps_id, name=maps_id, package=maps_pkg, platform=plat, version=maps_ver,
                        ),
                        self.out_root / f"wf2-{plat}-1",
                        version=maps_ver,
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual(rc1, 0)
                    r1 = _load_single_report(self.out_root / f"wf2-{plat}-1")
                    s1 = next(iter(r1["scenarios"].values()))
                    self.assertIs(s1["simulated_location"], True)
                    self.assertIs(s1["location_provenance"]["physical_travel_claim"], False)
                    self.assertEqual(len(sim_rt.all_simulators), 1)
                    sim1 = sim_rt.all_simulators[0]
                    self.assertTrue(sim1.has_live_daemon_threads())
                    self.assertEqual(sim_rt.remotes[0].quit_calls, 0)

                    # 2. update_route_speed(50) on SAME simulator.
                    rc2, _, _ = client.run_step(
                        _make_step_config(
                            _step("update_route_speed", {"speed": 50}),
                            app_id=loc_id, name=loc_id, package="", platform=plat, version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf2-{plat}-2",
                        version="7.1.0",
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual(rc2, 0)
                    self.assertIn(50.0, sim1.speed_updates)

                    # 3. is_route_finished() returns False while route active.
                    rc3, _, _ = client.run_step(
                        _make_step_config(
                            _step("is_route_finished", {}, check="false"),
                            app_id=loc_id, name=loc_id, package="", platform=plat, version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf2-{plat}-3",
                        version="7.1.0",
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual(rc3, 0)
                    r3 = _load_single_report(self.out_root / f"wf2-{plat}-3")
                    self.assertIs(next(iter(r3["scenarios"].values()))["observed"]["returned"], False)

                    # 4. Interleaved independent browser step while route remains alive.
                    rc4, _, _ = client.run_step(
                        _make_step_config(
                            _step("visit_url", {"url": "https://example.invalid/during-route"}),
                            app_id=browser_id, name=browser_id, package=browser_pkg, platform=plat, version=browser_ver,
                        ),
                        self.out_root / f"wf2-{plat}-4",
                        version=browser_ver,
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual(rc4, 0)
                    self.assertEqual(sim_rt.visited_urls, ["https://example.invalid/during-route"])
                    self.assertTrue(sim1.has_live_daemon_threads())

                    # 5. wait_until_route_finished(timeout=1) uses cancel-aware polling over is_route_finished().
                    polls_before = sum(1 for name, _ in sim_rt.events if name == "is_route_finished")
                    rc5, _, _ = client.run_step(
                        _make_step_config(
                            _step("wait_until_route_finished", {"timeout": 1}),
                            app_id=loc_id, name=loc_id, package="", platform=plat, version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf2-{plat}-5",
                        version="7.1.0",
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual(rc5, 0)
                    r5 = _load_single_report(self.out_root / f"wf2-{plat}-5")
                    s5 = next(iter(r5["scenarios"].values()))
                    self.assertIs(s5["observed"]["returned"], False)
                    self.assertEqual(s5["location_provenance"]["observed_driver_status"], "route_active_or_timeout")
                    polls_after = sum(1 for name, _ in sim_rt.events if name == "is_route_finished")
                    self.assertGreater(polls_after, polls_before)

                    # 6. Pause with speed=0 then resume at 30 km/h.
                    rc_pause, _, _ = client.run_step(
                        _make_step_config(
                            _step("update_route_speed", {"speed": 0}),
                            app_id=loc_id, name=loc_id, package="", platform=plat, version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf2-{plat}-pause",
                        version="7.1.0",
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    rc_resume, _, _ = client.run_step(
                        _make_step_config(
                            _step("update_route_speed", {"speed": 30}),
                            app_id=loc_id, name=loc_id, package="", platform=plat, version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf2-{plat}-resume",
                        version="7.1.0",
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual((rc_pause, rc_resume), (0, 0))
                    self.assertEqual(sim1.speed_updates[-2:], [0.0, 30.0])

                    # 7. Stop route cleanly.
                    rc6, _, _ = client.run_step(
                        _make_step_config(
                            _step("stop_route", {}),
                            app_id=maps_id, name=maps_id, package=maps_pkg, platform=plat, version=maps_ver,
                        ),
                        self.out_root / f"wf2-{plat}-6",
                        version=maps_ver,
                        android=IOS_VERSION if plat == "ios" else "15",
                    )
                    self.assertEqual(rc6, 0)
                    self.assertEqual(sim1.stop_route_calls, 1)
                    self.assertEqual(sim_rt.reset_location_calls, 1)
                    self.assertIsNone(sim_rt.spoofed_location)
                finally:
                    ev = client.cleanup_and_close()
                self.assertTrue(ev["route_stopped"])
                self.assertTrue(ev["location_reset_confirmed"])
                self.assertFalse(ev["residual_location_state_possible"])
                self.assertTrue(ev["driver_quit_returned"])
                self.assertEqual(sim_rt.remotes[0].quit_calls, 1)

    def test_workflow_2_start_paused_at_speed_zero_then_update(self) -> None:
        sim_rt = _SimulatedProcessRuntime(platform="android")
        self.addCleanup(sim_rt.cleanup_all)
        client = self._build_inproc_client(sim_rt, run_id="srun-wf2-zero", device_id="dev-a", serial=SYNTH_UDID)
        try:
            rc1, _, _ = client.run_step(
                _make_step_config(
                    _step("start_route_with_queries", {"from_query": "Enderby", "to_query": "Warwick", "transport_mode": "car", "speed": 0}),
                    app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                ),
                self.out_root / "zero-1",
                version="7.1.0",
                android="15",
            )
            rc2, _, _ = client.run_step(
                _make_step_config(
                    _step("update_route_speed", {"speed": 30}),
                    app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                ),
                self.out_root / "zero-2",
                version="7.1.0",
                android="15",
            )
            self.assertEqual((rc1, rc2), (0, 0))
            self.assertEqual(sim_rt.all_simulators[0].speed_updates, [0.0, 30.0])
        finally:
            ev = client.cleanup_and_close()
            self.assertTrue(ev["route_stopped"])
            self.assertTrue(ev["location_reset_confirmed"])
            self.assertFalse(ev["residual_location_state_possible"])

    def test_workflow_3_gpx_and_points_cancel_and_reconnect_no_stale_route(self) -> None:
        gpx_path = self.out_root / "enderby_warwick.gpx"
        gpx_path.write_text(_VALID_GPX, encoding="utf-8")
        pts = [{"latitude": 52.583, "longitude": -1.213}, {"latitude": 52.282, "longitude": -1.584}]

        for mode, action_id, args in (
            ("gpx", "start_route_with_gpx", {"gpx_file": str(gpx_path), "speed": 30}),
            ("points", "start_route_with_points", {"points": pts, "speed": 30}),
        ):
            with self.subTest(source=mode):
                sim_rt = _SimulatedProcessRuntime(platform="android")
                cancel_unblock = threading.Event()
                sim_rt.wait_blocks_until_cancel = cancel_unblock
                self.addCleanup(sim_rt.cleanup_all)
                client1 = self._build_inproc_client(sim_rt, run_id=f"srun-wf3-{mode}-1", device_id="dev-wf3", serial=SYNTH_UDID)

                rc1, _, _ = client1.run_step(
                    _make_step_config(
                        _step(action_id, args),
                        app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                    ),
                    self.out_root / f"wf3-{mode}-1",
                    version="7.1.0",
                    android="15",
                )
                self.assertEqual(rc1, 0)
                rc2, _, _ = client1.run_step(
                    _make_step_config(
                        _step("update_route_speed", {"speed": 45}),
                        app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                    ),
                    self.out_root / f"wf3-{mode}-2",
                    version="7.1.0",
                    android="15",
                )
                self.assertEqual(rc2, 0)

                # Cancel during wait_until_route_finished(timeout=10) from a background thread.
                wait_result: dict[str, Any] = {}

                def _run_wait() -> None:
                    wait_result["res"] = client1.run_step(
                        _make_step_config(
                            _step("wait_until_route_finished", {"timeout": 10}),
                            app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf3-{mode}-wait",
                        version="7.1.0",
                        android="15",
                    )

                wt = threading.Thread(target=_run_wait, daemon=True)
                wt.start()
                time.sleep(0.05)
                self.assertTrue(client1.cancel_active())
                cancel_unblock.set()
                wt.join(timeout=5.0)
                self.assertFalse(wt.is_alive())
                ev1 = client1.cleanup_and_close()
                self.assertTrue(ev1["route_stopped"])
                self.assertTrue(ev1["location_reset_confirmed"])
                self.assertFalse(ev1["residual_location_state_possible"])
                self.assertEqual(sim_rt.all_simulators[0].stop_route_calls, 1)

                # Reconnect in a NEW PersistentSessionWorkerClient and confirm NO stale route exists.
                client2 = self._build_inproc_client(sim_rt, run_id=f"srun-wf3-{mode}-2", device_id="dev-wf3", serial=SYNTH_UDID)
                self.assertNotEqual(client1.session_uid, client2.session_uid)
                try:
                    rc_fin, _, _ = client2.run_step(
                        _make_step_config(
                            _step("is_route_finished", {}, check="true"),
                            app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf3-{mode}-reconnect-fin",
                        version="7.1.0",
                        android="15",
                    )
                    self.assertEqual(rc_fin, 0)
                    r_fin = _load_single_report(self.out_root / f"wf3-{mode}-reconnect-fin")
                    self.assertIs(next(iter(r_fin["scenarios"].values()))["observed"]["returned"], True)
                    rc_upd, _, _ = client2.run_step(
                        _make_step_config(
                            _step("update_route_speed", {"speed": 40}),
                            app_id="device_location", name="device_location", package="", version="7.1.0", driver_capability=True,
                        ),
                        self.out_root / f"wf3-{mode}-reconnect-upd",
                        version="7.1.0",
                        android="15",
                    )
                    self.assertNotEqual(rc_upd, 0, "Stale route must not be reusable in a new worker session")
                finally:
                    client2.cleanup_and_close()

    def test_real_subprocess_ipc_lifecycle_and_forced_crash_honesty(self) -> None:
        mod_dir = self.out_root / "ipc_mods"
        mod_dir.mkdir()
        _write_subprocess_double_module(mod_dir)

        # Build a minimal fake puma tree inside temp dir so WorkerRuntime resolves our synthetic class cleanly.
        fake_research = self.out_root / "fake_research"
        fake_repo = fake_research / "puma"
        pkg_dir = fake_repo / "puma" / "state_graph"
        pkg_dir.mkdir(parents=True)
        (fake_repo / "puma" / "__init__.py").write_text("", encoding="utf-8")
        (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
        (pkg_dir / "android_driver.py").write_text(
            "from synth_worker_doubles import SynthDriverCap as AndroidPumaDriver\n",
            encoding="utf-8",
        )
        env_over = {"PYTHONPATH": f"{mod_dir}{os.pathsep}{REPO_ROOT}"}

        def _ipc_cfg(step: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": "device_location",
                "name": "Location & Route (Android)",
                "package": "",
                "platform": "android",
                "driver_capability": True,
                "module": "puma.state_graph.android_driver",
                "class_name": "AndroidPumaDriver",
                "bundle_path": str(fake_repo),
                "research": str(fake_research),
                "version": "7.1.0",
                "commit": PINNED_COMMIT,
                "revision": 1,
                "appium": "http://127.0.0.1:4723",
                "steps": [step],
                "policies": {"require_app_version": False},
            }

        # Part A: Real subprocess IPC full route lifecycle (same worker_pid across steps).
        client_ok = PersistentSessionWorkerClient(
            scenario_run_id="srun-ipc-ok",
            device_id="dev-ipc",
            serial=SYNTH_UDID,
            hardware_serial_sha256=_sha256(SYNTH_UDID),
            platform="android",
            appium_server="http://127.0.0.1:4723",
            project_root=REPO_ROOT,
            env_overrides=env_over,
        )
        try:
            hello = client_ok.start()
            pid1 = hello["worker_pid"]
            rc1, log1, _ = client_ok.run_step(
                _ipc_cfg(_step("start_route_with_queries", {"from_query": "Enderby", "to_query": "Warwick", "transport_mode": "car", "speed": 30})),
                self.out_root / "ipc-ok-1",
                version="7.1.0",
                android="15",
            )
            rc2, log2, _ = client_ok.run_step(
                _ipc_cfg(_step("update_route_speed", {"speed": 50})),
                self.out_root / "ipc-ok-2",
                version="7.1.0",
                android="15",
            )
            rc3, _, _ = client_ok.run_step(
                _ipc_cfg(_step("is_route_finished", {}, check="false")),
                self.out_root / "ipc-ok-3",
                version="7.1.0",
                android="15",
            )
            self.assertEqual((rc1, rc2, rc3), (0, 0, 0), f"IPC logs: {log1} | {log2}")
            self.assertIn(f"pid={pid1}", log1)
            self.assertIn(f"pid={pid1}", log2)
            ev_ok = client_ok.cleanup_and_close()
        finally:
            ev_ok = client_ok.cleanup_and_close()
        self.assertTrue(ev_ok["route_stopped"])
        self.assertTrue(ev_ok["location_reset_confirmed"])
        self.assertFalse(ev_ok["residual_location_state_possible"])
        self.assertTrue(ev_ok["driver_quit_returned"])

        # Part B: Forced subprocess crash before cleanup MUST report unconfirmed reset + residual possible.
        client_crash = PersistentSessionWorkerClient(
            scenario_run_id="srun-ipc-crash",
            device_id="dev-ipc",
            serial=SYNTH_UDID,
            hardware_serial_sha256=_sha256(SYNTH_UDID),
            platform="android",
            appium_server="http://127.0.0.1:4723",
            project_root=REPO_ROOT,
            env_overrides=env_over,
        )
        try:
            client_crash.start()
            rc_start, _, _ = client_crash.run_step(
                _ipc_cfg(_step("start_route_with_queries", {"from_query": "Enderby", "to_query": "Warwick", "transport_mode": "car", "speed": 30})),
                self.out_root / "ipc-crash-1",
                version="7.1.0",
                android="15",
            )
            self.assertEqual(rc_start, 0)
            self.assertIsNotNone(client_crash._proc)
            assert client_crash._proc is not None
            client_crash._proc.kill()
            client_crash._proc.wait(timeout=5.0)
        finally:
            ev_crash = client_crash.cleanup_and_close()

        self.assertFalse(ev_crash["route_stopped"])
        self.assertFalse(ev_crash["location_reset_confirmed"])
        self.assertTrue(ev_crash["residual_location_state_possible"])
        self.assertFalse(ev_crash["driver_quit_returned"])

    def test_journal_and_export_preserve_simulated_location_and_cleanup_evidence(self) -> None:
        prev_data = wb.DATA
        prev_preview = wb.PREVIEW_ONLY
        data_dir = self.out_root / "journal_data"
        data_dir.mkdir()
        wb.DATA = data_dir
        wb.PREVIEW_ONLY = False
        try:
            wb.setup()
            with wb.transaction() as db:
                journal_store.ensure_schema(db)

            clean_ev = {
                "route_active_at_end": False,
                "route_stopped": True,
                "location_reset_attempted": True,
                "location_reset_confirmed": True,
                "residual_location_state_possible": False,
                "worker_pid": 4242,
                "session_uid": "sess-clean",
                "driver_quit_returned": True,
            }
            crash_ev = {
                "route_active_at_end": True,
                "route_stopped": False,
                "location_reset_attempted": False,
                "location_reset_confirmed": False,
                "residual_location_state_possible": True,
                "worker_pid": 5353,
                "session_uid": "sess-crash",
                "driver_quit_returned": False,
                "error": "worker_exited_before_cleanup_confirmation",
            }
            e_android = journal_store.record_automated_action(
                scenario_run_id="srun-jrn-parity",
                run_id="run-jrn-android",
                node_id="n1",
                device_id="dev-a",
                device_label="Synth Android",
                device_platform="android",
                scenario_id="scn-jrn",
                scenario_name="Parity Route Export",
                app_id="device_location",
                app_name="Location & Route (Android)",
                action_id="start_route_with_queries",
                action_label="Start route with queries",
                intended_activity="Simulated route Enderby to Warwick",
                started_at="2026-12-31T10:00:00Z",
                finished_at="2026-12-31T10:00:10Z",
                state="passed",
                execution_outcome="returned",
                exit_code=0,
                simulated_location=True,
                location_provenance={
                    "planned_source": "osrm_query_route",
                    "physical_travel_claim": False,
                    "worker_pid": 4242,
                    "cleanup_evidence": clean_ev,
                },
                source_key="parity:jrn:android",
            )
            e_ios = journal_store.record_automated_action(
                scenario_run_id="srun-jrn-parity",
                run_id="run-jrn-ios",
                node_id="n2",
                device_id="dev-i",
                device_label="Synth iOS",
                device_platform="ios",
                scenario_id="scn-jrn",
                scenario_name="Parity Route Export",
                app_id="ios_device_location",
                app_name="Location & Route (iOS)",
                action_id="start_route_with_queries",
                action_label="Start route with queries",
                intended_activity="Simulated route crashed before cleanup",
                started_at="2026-12-31T10:01:00Z",
                finished_at="2026-12-31T10:01:10Z",
                state="failed",
                execution_outcome="error",
                exit_code=1,
                simulated_location=True,
                location_provenance={
                    "planned_source": "osrm_query_route",
                    "physical_travel_claim": False,
                    "worker_pid": 5353,
                    "cleanup_evidence": crash_ev,
                },
                residual_location_state_possible=True,
                source_key="parity:jrn:ios",
            )

            got_a = journal_store.get_entry(e_android["id"])
            got_i = journal_store.get_entry(e_ios["id"])
            self.assertIs(got_a["simulated_location"], True)
            self.assertIs(got_a["location_provenance"]["physical_travel_claim"], False)
            self.assertFalse(got_a["residual_location_state_possible"])
            self.assertEqual(got_a["location_provenance"]["cleanup_evidence"]["route_stopped"], True)

            self.assertIs(got_i["simulated_location"], True)
            self.assertIs(got_i["location_provenance"]["physical_travel_claim"], False)
            self.assertTrue(got_i["residual_location_state_possible"])
            self.assertEqual(got_i["location_provenance"]["cleanup_evidence"]["location_reset_confirmed"], False)

            _fname, _ctype, bundle_bytes = export.export_journal_bundle(
                scope="filtered",
                formats=["csv", "html_dossier", "jsonl", "manifest"],
                scenario_run_id="srun-jrn-parity",
            )
            with zipfile.ZipFile(io.BytesIO(bundle_bytes)) as zf:
                names = zf.namelist()
                csv_name = next(n for n in names if n.endswith(".csv"))
                html_name = next(n for n in names if n.endswith(".html"))
                jsonl_name = next(n for n in names if n.endswith(".jsonl"))
                csv_text = zf.read(csv_name).decode("utf-8-sig")
                html_text = zf.read(html_name).decode("utf-8")
                jsonl_rows = [json.loads(line) for line in zf.read(jsonl_name).decode("utf-8").splitlines() if line.strip()]

            rows = list(csv.DictReader(io.StringIO(csv_text)))
            self.assertEqual(len(rows), 2)
            self.assertIn("Simulated location (not physical travel)", csv_text)
            self.assertIn("Simulated location", html_text)
            self.assertTrue(any(r.get("simulated_location") is True for r in jsonl_rows))
            self.assertTrue(any(r.get("residual_location_state_possible") is True for r in jsonl_rows))
        finally:
            wb.DATA = prev_data
            wb.PREVIEW_ONLY = prev_preview

    def test_gate_i_remediations_residual_flags_gpx_allowlist_and_amendments(self) -> None:
        import action_catalog
        from puma_canvas.engine.persistent_session_worker import PersistentSessionWorkerError

        # PAR-M01: emulator virtual env keeps residual=True even if driver reports reset verified.
        emu_sim, _emu_lp, emu_res = journal_store._normalise_location_provenance(
            app_id="device_location",
            action_id="stop_route",
            diagnostics={
                "driver_lifecycle": {
                    "location_reset_verified": True,
                    "independent_cleanup_verified": False,
                }
            },
            row_data={"device_environment": "virtual"},
        )
        self.assertTrue(emu_sim)
        self.assertTrue(emu_res)

        # PAR-M01: generic verified=True without reset confirmation keeps residual=True.
        _gen_sim, _gen_lp, gen_res = journal_store._normalise_location_provenance(
            app_id="device_location",
            action_id="set_location",
            diagnostics={
                "cleanup_evidence": {
                    "verified": True,
                    "location_reset_attempted": False,
                    "location_reset_confirmed": False,
                }
            },
        )
        self.assertTrue(gen_res)
        _ov_sim, _ov_lp, ov_res = journal_store._normalise_location_provenance(
            app_id="device_location",
            action_id="set_location",
            diagnostics={"cleanup_evidence": {"verified": True}},
        )
        self.assertTrue(ov_res)

        # PAR-L01: preflight rejects '..' and NUL in gpx_file; live check enforces base_dir & 16 MiB cap.
        loc_def = {
            "id": "device_location",
            "name": "Location & Route (Android)",
            "actions": [
                {
                    "id": "start_route_with_gpx",
                    "label": "Start route with GPX",
                    "fields": [
                        {"name": "gpx_file", "label": "GPX file", "kind": "string", "format": "gpx_file", "required": True},
                        {"name": "speed", "label": "Speed", "kind": "float", "required": True},
                    ],
                }
            ],
        }
        with self.assertRaises(ValueError):
            action_catalog.validate_steps(loc_def, [{"action": "start_route_with_gpx", "inputs": {"gpx_file": "../../etc/evil.gpx", "speed": "10"}}], allow_vars=False)
        with self.assertRaises(ValueError):
            action_catalog.validate_steps(loc_def, [{"action": "start_route_with_gpx", "inputs": {"gpx_file": "bad\x00path.gpx", "speed": "10"}}], allow_vars=False)

        with tempfile.TemporaryDirectory(prefix="puma-gpx-sec-") as gtmp:
            groot = Path(gtmp) / "allowed"
            groot.mkdir()
            outside = Path(gtmp) / "outside.gpx"
            outside.write_text(_VALID_GPX, encoding="utf-8")
            self.assertIn("escapes", action_runner._validate_live_gpx_file(str(outside), base_dir=groot))
            big = groot / "huge.gpx"
            with big.open("wb") as fh:
                fh.seek(action_runner._GPX_MAX_BYTES + 1)
                fh.write(b"x")
            self.assertIn("16 MiB", action_runner._validate_live_gpx_file(str(big), base_dir=groot))

        # PAR-L03: WorkerRuntime rejects non-app puma modules such as puma.utils.debug.
        wr = WorkerRuntime()
        wr._ensure_puma_import_path = lambda _cfg: None  # type: ignore[method-assign]
        with self.assertRaises(PersistentSessionWorkerError):
            wr._resolve_target_class({"app_id": "whatsapp", "module": "puma.utils.debug", "class_name": "DebugHelper"})

        # PAR-L04: _native_parameter_bounds_error reports missing required speed on ios_apple_maps.start_route.
        self.assertIn(
            "speed",
            action_runner._native_parameter_bounds_error(
                {"id": "ios_apple_maps", "steps": [{"action": "start_route", "arguments": {"from_query": "A", "to_query": "B", "transport_type": "CAR"}}]}
            ),
        )

        # PAR-L02: amend_entry updating residual_location_state_possible without cleanup_evidence hydrates cleanly.
        data_dir = self.out_root / "gate_i_amend_data"
        data_dir.mkdir(parents=True, exist_ok=True)
        prev_data = wb.DATA
        prev_preview = wb.PREVIEW_ONLY
        wb.DATA = data_dir
        wb.PREVIEW_ONLY = False
        try:
            wb.setup()
            with wb.transaction() as db:
                journal_store.ensure_schema(db)
            entry = journal_store.record_automated_action(
                scenario_run_id="srun-gate-i",
                run_id="run-gate-i",
                node_id="n1",
                device_id="dev-a",
                device_label="Synth Android",
                device_platform="android",
                scenario_id="scn-gate-i",
                scenario_name="Gate I Amend",
                app_id="device_location",
                app_name="Location & Route (Android)",
                action_id="set_location",
                action_label="Set location",
                intended_activity="Check amendment hydration",
                started_at="2026-12-31T10:00:00Z",
                finished_at="2026-12-31T10:00:02Z",
                state="passed",
                execution_outcome="returned",
                exit_code=0,
                simulated_location=True,
                residual_location_state_possible=True,
                source_key="parity:gate_i:amend",
            )
            self.assertTrue(journal_store.get_entry(entry["id"])["residual_location_state_possible"])
            journal_store.amend_entry(
                entry["id"],
                {
                    "reason": "Independent GPS verification completed after manual reset.",
                    "note": "Operator independently reset device location and verified GPS.",
                    "residual_location_state_possible": False,
                },
            )
            self.assertFalse(journal_store.get_entry(entry["id"])["residual_location_state_possible"])
        finally:
            wb.DATA = prev_data
            wb.PREVIEW_ONLY = prev_preview


if __name__ == "__main__":
    unittest.main()
