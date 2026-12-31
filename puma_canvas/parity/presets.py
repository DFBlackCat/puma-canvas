"""Built-in, inspectable, editable multi-step workflow presets for Operation PARITY.

Every preset is composed strictly of ordinary visible Canvas ``action`` nodes
connected by ordinary edges. No step is hidden behind an opaque macro so
practitioners can inspect, edit, or remove any parameter before executing.

Simulated-location presets explicitly declare ``simulated_location=True`` and
``physical_travel_claim=False`` so callers, journals, and exports never
represent software-injected coordinates or routes as physical travel.
"""

from __future__ import annotations

import copy
from typing import Any

SIMULATED_LOCATION_LABEL = "Simulated location (not physical travel)"
NO_SIMULATED_TRAVEL_LABEL = "No simulated travel requested (uses current device GPS location)"


def _action_node(
    node_id: str,
    app_id: str,
    action_id: str,
    label: str,
    inputs: dict[str, Any],
    *,
    x: float,
    y: float = 140.0,
    expected: str = "",
    timeout_s: int = 120,
    on_failure: str = "stop",
) -> dict[str, Any]:
    """Build a single ordinary, editable Canvas action node."""
    import action_catalog
    normalised_inputs = {
        k: action_catalog.blueprint_parameter_text(v)
        for k, v in inputs.items()
    }
    return {
        "id": node_id,
        "kind": "action",
        "app_id": app_id,
        "action_id": action_id,
        "label": label,
        "device_id": "",
        "target_device_id": "",
        "x": float(x),
        "y": float(y),
        "inputs": normalised_inputs,
        "session_inputs": {},
        "timing": {"delay_before_ms": 0, "timeout_s": int(timeout_s)},
        "preconditions": {"require_app_version": True, "require_logged_in": False},
        "assertions": {"check": "manual", "target": "", "expected": expected},
        "retry": {"max_attempts": 1, "backoff_ms": 500},
        "repeat": {"count": 1, "delay_ms": 0},
        "on_failure": on_failure,
        "ground_truth": {"capture_screenshot": True, "record_gtl": True, "tag": ""},
        "advanced": {},
        "control": {},
    }


def _edge(edge_id: str, src: str, dst: str, condition: str = "on_success") -> dict[str, str]:
    """Build an ordinary Canvas graph edge."""
    return {"id": edge_id, "from": src, "to": dst, "condition": condition}


def _default_scenario_defaults() -> dict[str, Any]:
    return {
        "timeout_s": 120,
        "delay_before_ms": 0,
        "max_attempts": 1,
        "backoff_ms": 500,
        "on_failure": "stop",
        "capture_screenshot": True,
        "record_gtl": True,
        "require_app_version": True,
        "writes_authorized": False,
        "interruption_policy": {
            "default_app": "dismiss",
            "notifications": "dismiss",
            "permissions": "stop",
            "whats_new": "dismiss",
            "onboarding": "dismiss",
            "updates": "dismiss",
            "session": "stop",
        },
    }


def _build_preset(
    *,
    preset_id: str,
    name: str,
    platform: str,
    workflow_id: str,
    description: str,
    limitations: list[str],
    simulated_location: bool,
    requires_persistent_session: bool,
    cleanup_step_id: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, str]],
) -> dict[str, Any]:
    label = SIMULATED_LOCATION_LABEL if simulated_location else NO_SIMULATED_TRAVEL_LABEL
    return {
        "id": preset_id,
        "name": name,
        "platform": platform,
        "workflow_id": workflow_id,
        "description": description,
        "limitations": list(limitations),
        "simulated_location": bool(simulated_location),
        "simulated_location_label": label,
        "physical_travel_claim": False,
        "editable": True,
        "builtin": True,
        "preset_kind": "visible_steps",
        "requires_persistent_session": bool(requires_persistent_session),
        "cleanup_step_id": cleanup_step_id,
        "defaults": _default_scenario_defaults(),
        "nodes": nodes,
        "edges": edges,
        "groups": [],
        "metadata": {
            "preset_id": preset_id,
            "preset_kind": "visible_steps",
            "workflow_id": workflow_id,
            "platform": platform,
            "simulated_location": bool(simulated_location),
            "simulated_location_label": label,
            "physical_travel_claim": False,
            "source": "puma_canvas.parity.presets",
        },
    }


_PARITY_PRESETS: tuple[dict[str, Any], ...] = (
    _build_preset(
        preset_id="preset-route-queries-android",
        name="Simulated travel by place queries (Android)",
        platform="android",
        workflow_id="wf:shared:driver_queries_route",
        description=(
            "Simulated location (not physical travel). Starts a software-simulated "
            "Android route from Enderby to Warwick by place query (car, 30 km/h), "
            "updates speed to 50 km/h, checks completion status, waits up to 120 s "
            "for completion, and stops the route with reset_location=true. Every step "
            "is visible and editable before running."
        ),
        limitations=[
            "Simulated location (not physical travel): coordinates are injected via mock location APIs, not GPS hardware movement.",
            "Requires a persistent route worker/driver session so subsequent steps share the active RouteSimulator state.",
            "Depends on online OpenStreetMap Nominatim geocoding and OSRM routing services.",
            "Android transport_mode accepts 'car', 'foot', or 'bike' (lowercase).",
            "Android mock-location permission and io.appium.settings must be configured on the target device.",
            "Cleanup step device_location.stop_route (reset_location=true) uses an 'always' edge; verify mock location cleared after interruption.",
        ],
        simulated_location=True,
        requires_persistent_session=True,
        cleanup_step_id="n5",
        nodes=[
            _action_node(
                "n1",
                "device_location",
                "start_route_with_queries",
                "Start simulated route (Enderby to Warwick)",
                {
                    "from_query": "Enderby",
                    "to_query": "Warwick",
                    "transport_mode": "car",
                    "speed": 30,
                },
                x=120.0,
                expected="Simulated route starts in persistent worker; not physical travel.",
            ),
            _action_node(
                "n2",
                "device_location",
                "update_route_speed",
                "Update route speed to 50 km/h",
                {"speed": 50},
                x=380.0,
                expected="Active simulated route speed updated to 50 km/h.",
            ),
            _action_node(
                "n3",
                "device_location",
                "is_route_finished",
                "Check if simulated route finished",
                {},
                x=640.0,
                expected="Reports whether the active simulated route has completed.",
            ),
            _action_node(
                "n4",
                "device_location",
                "wait_until_route_finished",
                "Wait until simulated route finishes (120 s)",
                {"timeout": 120},
                x=900.0,
                timeout_s=180,
                expected="Blocks up to 120 s for the active simulated route to finish.",
            ),
            _action_node(
                "n5",
                "device_location",
                "stop_route",
                "Stop route and reset location",
                {"reset_location": True},
                x=1160.0,
                on_failure="continue",
                expected="Stops route simulator threads and requests mock location reset.",
            ),
        ],
        edges=[
            _edge("e1", "n1", "n2", "on_success"),
            _edge("e2", "n2", "n3", "on_success"),
            _edge("e3", "n3", "n4", "on_success"),
            _edge("e4", "n4", "n5", "always"),
        ],
    ),
    _build_preset(
        preset_id="preset-route-gpx-android",
        name="Simulated travel by GPX route (Android)",
        platform="android",
        workflow_id="wf:shared:driver_gpx_route",
        description=(
            "Simulated location (not physical travel). Starts a software-simulated "
            "Android route from a practitioner-selected local .gpx file at 30 km/h, "
            "updates speed to 50 km/h, and stops the route with reset_location=true. "
            "Select a .gpx file in step 1 before running."
        ),
        limitations=[
            "Simulated location (not physical travel): track points are replayed via mock location APIs, not GPS hardware movement.",
            "gpx_file is intentionally blank — choose a local .gpx track file before executing step 1.",
            "Requires a persistent route worker/driver session so subsequent steps share the active RouteSimulator state.",
            "Offline-capable once a local .gpx track file is provided (no Nominatim/OSRM call required).",
            "Android mock-location permission and io.appium.settings must be configured on the target device.",
            "Cleanup step device_location.stop_route (reset_location=true) uses an 'always' edge; verify mock location cleared after interruption.",
        ],
        simulated_location=True,
        requires_persistent_session=True,
        cleanup_step_id="n3",
        nodes=[
            _action_node(
                "n1",
                "device_location",
                "start_route_with_gpx",
                "Start simulated GPX route (pick .gpx file)",
                {"gpx_file": "", "speed": 30},
                x=120.0,
                expected="Simulated GPX route starts from the chosen local file; not physical travel.",
            ),
            _action_node(
                "n2",
                "device_location",
                "update_route_speed",
                "Update route speed to 50 km/h",
                {"speed": 50},
                x=420.0,
                expected="Active simulated route speed updated to 50 km/h.",
            ),
            _action_node(
                "n3",
                "device_location",
                "stop_route",
                "Stop route and reset location",
                {"reset_location": True},
                x=720.0,
                on_failure="continue",
                expected="Stops route simulator threads and requests mock location reset.",
            ),
        ],
        edges=[
            _edge("e1", "n1", "n2", "on_success"),
            _edge("e2", "n2", "n3", "always"),
        ],
    ),
    _build_preset(
        preset_id="preset-route-google-maps-android",
        name="Simulated travel in Google Maps (Android)",
        platform="android",
        workflow_id="wf:android:google_maps_simulated_route",
        description=(
            "Simulated location (not physical travel). Starts simulated Google Maps "
            "navigation from Enderby to Warwick (CAR, 30 km/h), updates route speed "
            "to 50 km/h, waits up to 120 s for route completion, and calls "
            "google_maps.stop_route to stop simulator threads and exit navigation."
        ),
        limitations=[
            "Simulated location (not physical travel): Google Maps navigation consumes injected mock coordinates, not physical travel.",
            "Requires a persistent route worker/driver session so route simulator threads survive across steps.",
            "Depends on online OpenStreetMap Nominatim geocoding and OSRM routing services.",
            "google_maps.start_route supports transport_type 'CAR' or 'BIKE' only.",
            "Android mock-location permission and io.appium.settings/.LocationService are required.",
            "Cleanup step google_maps.stop_route uses an 'always' edge; verify navigation exited and mock location cleared if interrupted.",
        ],
        simulated_location=True,
        requires_persistent_session=True,
        cleanup_step_id="n4",
        nodes=[
            _action_node(
                "n1",
                "google_maps",
                "start_route",
                "Start Google Maps simulated route",
                {
                    "from_query": "Enderby",
                    "to_query": "Warwick",
                    "transport_type": "CAR",
                    "speed": 30,
                },
                x=120.0,
                expected="Google Maps starts simulated CAR navigation from Enderby to Warwick.",
            ),
            _action_node(
                "n2",
                "device_location",
                "update_route_speed",
                "Update route speed to 50 km/h",
                {"speed": 50},
                x=400.0,
                expected="Active simulated route speed updated to 50 km/h.",
            ),
            _action_node(
                "n3",
                "device_location",
                "wait_until_route_finished",
                "Wait until simulated route finishes (120 s)",
                {"timeout": 120},
                x=680.0,
                timeout_s=180,
                expected="Blocks up to 120 s for the active simulated route to finish.",
            ),
            _action_node(
                "n4",
                "google_maps",
                "stop_route",
                "Stop Google Maps simulated route",
                {},
                x=960.0,
                on_failure="continue",
                expected="Stops route simulator threads, exits navigation, and stops LocationService.",
            ),
        ],
        edges=[
            _edge("e1", "n1", "n2", "on_success"),
            _edge("e2", "n2", "n3", "on_success"),
            _edge("e3", "n3", "n4", "always"),
        ],
    ),
    _build_preset(
        preset_id="preset-route-apple-maps-ios",
        name="Simulated travel in Apple Maps (iOS)",
        platform="ios",
        workflow_id="wf:ios:apple_maps_simulated_route",
        description=(
            "Simulated location (not physical travel). Starts simulated Apple Maps "
            "navigation from Enderby to Warwick (CAR, integer speed=30 km/h), updates "
            "route speed to 50 km/h, waits up to 120 s for completion, and calls "
            "ios_apple_maps.stop_route to stop threads and reset simulated location."
        ),
        limitations=[
            "Simulated location (not physical travel): Apple Maps consumes injected simulated location coordinates, not physical travel.",
            "Requires a physical iPhone (real device only); upstream simulator support shows directions only.",
            "ios_apple_maps.start_route requires an integer speed (e.g. 30, not 30.5).",
            "ios_apple_maps.start_route supports 'CAR', 'WALK', or 'BIKE' only ('TRANSIT' is rejected).",
            "Requires a persistent route worker/driver session and online OSM Nominatim + OSRM services.",
            "Cleanup step ios_apple_maps.stop_route uses an 'always' edge to stop threads, end navigation, and call mobile: resetSimulatedLocation.",
        ],
        simulated_location=True,
        requires_persistent_session=True,
        cleanup_step_id="n4",
        nodes=[
            _action_node(
                "n1",
                "ios_apple_maps",
                "start_route",
                "Start Apple Maps simulated route",
                {
                    "from_query": "Enderby",
                    "to_query": "Warwick",
                    "transport_type": "CAR",
                    "speed": 30,
                },
                x=120.0,
                expected="Apple Maps starts simulated CAR navigation from Enderby to Warwick (integer speed=30).",
            ),
            _action_node(
                "n2",
                "ios_device_location",
                "update_route_speed",
                "Update route speed to 50 km/h",
                {"speed": 50},
                x=400.0,
                expected="Active iOS simulated route speed updated to 50 km/h.",
            ),
            _action_node(
                "n3",
                "ios_device_location",
                "wait_until_route_finished",
                "Wait until simulated route finishes (120 s)",
                {"timeout": 120},
                x=680.0,
                timeout_s=180,
                expected="Blocks up to 120 s for the active simulated route to finish.",
            ),
            _action_node(
                "n4",
                "ios_apple_maps",
                "stop_route",
                "Stop Apple Maps simulated route",
                {},
                x=960.0,
                on_failure="continue",
                expected="Stops route simulator threads, ends navigation, and resets simulated location.",
            ),
        ],
        edges=[
            _edge("e1", "n1", "n2", "on_success"),
            _edge("e2", "n2", "n3", "on_success"),
            _edge("e3", "n3", "n4", "always"),
        ],
    ),
    _build_preset(
        preset_id="preset-maps-search-then-directions-android",
        name="Search place then directions (Android)",
        platform="android",
        workflow_id="wf:android:google_maps_search_then_directions",
        description=(
            "Searches for Enderby in Google Maps and then requests CAR directions to "
            "Warwick. Important: google_maps.get_directions routes from the current "
            "device GPS location, NOT the prior search_place pin."
        ),
        limitations=[
            "google_maps.get_directions routes from the current device GPS location, NOT the prior search_place pin.",
            "This preset does not inject or simulate location; if mock location is active separately, Google Maps will use that mocked origin.",
            "google_maps.get_directions supports transport_type 'CAR' or 'BIKE' only.",
            "To simulate travel between two explicit place queries (Enderby to Warwick), use preset-route-google-maps-android or preset-route-queries-android instead.",
        ],
        simulated_location=False,
        requires_persistent_session=False,
        cleanup_step_id="",
        nodes=[
            _action_node(
                "n1",
                "google_maps",
                "search_place",
                "Search place (Enderby)",
                {"search_string": "Enderby"},
                x=160.0,
                expected="Google Maps displays search results/pin for Enderby (does not set directions origin).",
            ),
            _action_node(
                "n2",
                "google_maps",
                "get_directions",
                "Get directions to Warwick (from current GPS)",
                {"search_string": "Warwick", "transport_type": "CAR"},
                x=480.0,
                expected="Google Maps shows CAR directions to Warwick from the device's current GPS location, not the Enderby pin.",
            ),
        ],
        edges=[
            _edge("e1", "n1", "n2", "on_success"),
        ],
    ),
)

PRESET_IDS: tuple[str, ...] = tuple(p["id"] for p in _PARITY_PRESETS)


def list_parity_presets(platform: str | None = None) -> list[dict[str, Any]]:
    """Return deep copies of built-in inspectable workflow presets.

    Args:
        platform: Optional filter (``"android"`` or ``"ios"``, case-insensitive).
    """
    plat = str(platform or "").strip().lower()
    if not plat:
        return [copy.deepcopy(p) for p in _PARITY_PRESETS]
    return [copy.deepcopy(p) for p in _PARITY_PRESETS if p["platform"] == plat]


def get_parity_preset(preset_id: str) -> dict[str, Any] | None:
    """Return a deep copy of a single built-in preset by ID, or ``None``."""
    target = str(preset_id or "").strip()
    if not target:
        return None
    for preset in _PARITY_PRESETS:
        if preset["id"] == target:
            return copy.deepcopy(preset)
    return None
