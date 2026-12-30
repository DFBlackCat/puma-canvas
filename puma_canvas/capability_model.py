"""Three-layer cross-platform capability model for PUMA Canvas.

Separates three distinct concerns without forcing breaking migrations on
existing Canvas mission JSON schemas:

1. **Intent layer**: platform-independent action intents (for example
   ``browser.visit_url``, ``messaging.send_message``, ``contacts.create_contact``,
   ``calendar.create_event``, ``settings.toggle_wifi``, ``device.observe_state``).
2. **Binding layer**: platform-specific ``pumapy==7.1.0`` application and method
   bindings (Android versus iOS), recording exact ``@supported_version`` pins,
   decorator kind (``state_graph_action`` versus undecorated ``public_method``),
   simulator support, account requirements, and honest parity gaps.
3. **Preflight layer**: runtime, node, device, and version compatibility checks
   via ``preflight_mission(...)``, returning ``compatible``, ``status``
   (``"compatible"``, ``"incompatible"``, or ``"unknown"``), ``blockers``,
   ``warnings``, and ``per_step`` details.

Uses pure Python standard-library imports at module load time.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

MODEL_VERSION = "canvas.capability-model/1"
PINNED_PUMA_VERSION = "7.1.0"
PINNED_PUMA_COMMIT = "2692ddc896c624d12ea8f8c877948992375cb877"
SUPPORTED_PLATFORMS = ("android", "ios")

# Layer 1: Platform-independent intents.
INTENTS: dict[str, dict[str, Any]] = {
    "browser.visit_url": {
        "intent": "browser.visit_url",
        "domain": "browser",
        "description": "Open a URL in an existing browser tab.",
        "parameters": ["url_string", "tab_index"],
    },
    "browser.visit_url_new_tab": {
        "intent": "browser.visit_url_new_tab",
        "domain": "browser",
        "description": "Open a new browser tab and navigate to a URL.",
        "parameters": ["url_string"],
    },
    "browser.visit_url_private": {
        "intent": "browser.visit_url_private",
        "domain": "browser",
        "description": "Open a private or incognito tab and navigate to a URL.",
        "parameters": ["url_string"],
    },
    "browser.bookmark_page": {
        "intent": "browser.bookmark_page",
        "domain": "browser",
        "description": "Bookmark the currently displayed browser page.",
        "parameters": ["tab_index"],
    },
    "messaging.send_message": {
        "intent": "messaging.send_message",
        "domain": "messaging",
        "description": "Send a text message in a messaging application.",
        "parameters": ["recipient_or_conversation", "message"],
    },
    "contacts.create_contact": {
        "intent": "contacts.create_contact",
        "domain": "contacts",
        "description": "Create a new entry in the platform native Contacts application.",
        "parameters": ["contact_fields"],
    },
    "calendar.create_event": {
        "intent": "calendar.create_event",
        "domain": "calendar",
        "description": "Create a calendar event in the platform native Calendar application.",
        "parameters": ["event_fields"],
    },
    "reminders.create_reminder": {
        "intent": "reminders.create_reminder",
        "domain": "reminders",
        "description": "Create a reminder entry in the platform native Reminders application.",
        "parameters": ["reminder_fields"],
    },
    "maps.search_place": {
        "intent": "maps.search_place",
        "domain": "maps",
        "description": "Search for a location in the platform maps application.",
        "parameters": ["query"],
    },
    "settings.toggle_wifi": {
        "intent": "settings.toggle_wifi",
        "domain": "settings",
        "description": "Enable or connect Wi-Fi through platform Settings.",
        "parameters": ["ssid"],
    },
    "settings.get_screen_timeout": {
        "intent": "settings.get_screen_timeout",
        "domain": "settings",
        "description": "Read the screen timeout or Auto-Lock interval in Settings.",
        "parameters": [],
    },
    "settings.set_screen_timeout": {
        "intent": "settings.set_screen_timeout",
        "domain": "settings",
        "description": "Set the screen timeout or Auto-Lock interval in Settings.",
        "parameters": ["timeout"],
    },
    "camera.take_picture": {
        "intent": "camera.take_picture",
        "domain": "camera",
        "description": "Capture a still photograph using a device camera application.",
        "parameters": [],
    },
    "app_store.get_app_state": {
        "intent": "app_store.get_app_state",
        "domain": "app_store",
        "description": "Inspect the installation or update state of an app in the platform store.",
        "parameters": ["app_identifier"],
    },
    "device.observe_state": {
        "intent": "device.observe_state",
        "domain": "device",
        "description": "Collect read-only device metadata, OS version, and screen state.",
        "parameters": [],
    },
}

# Layer 2: Platform-specific bindings grounded in pinned pumapy==7.1.0.
BINDINGS: dict[str, dict[str, dict[str, Any]]] = {
    "browser.visit_url": {
        "android": {
            "supported": True,
            "app_id": "google_chrome",
            "package_or_bundle": "com.android.chrome",
            "class_name": "GoogleChrome",
            "method": "visit_url",
            "method_kind": "state_graph_action",
            "supported_version": "157.0.8103.80",
            "version_basis": "app_version",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "Android Chrome exposes 6 @action methods; bookmark loading uses folder-based load_first_bookmark instead of title-based load_bookmark."
            ],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_safari",
            "package_or_bundle": "com.apple.mobilesafari",
            "class_name": "Safari",
            "method": "visit_url",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "iOS Safari exposes 6 @action methods targeting the iOS 26 compact bottom address bar; load_bookmark takes a title rather than a folder name."
            ],
            "alternatives": [],
        },
    },
    "browser.visit_url_new_tab": {
        "android": {
            "supported": True,
            "app_id": "google_chrome",
            "package_or_bundle": "com.android.chrome",
            "class_name": "GoogleChrome",
            "method": "visit_url_new_tab",
            "method_kind": "state_graph_action",
            "supported_version": "157.0.8103.80",
            "version_basis": "app_version",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_safari",
            "package_or_bundle": "com.apple.mobilesafari",
            "class_name": "Safari",
            "method": "visit_url_new_tab",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "Primary read-only/low-risk smoke candidate for iOS."
            ],
            "alternatives": [],
        },
    },
    "browser.visit_url_private": {
        "android": {
            "supported": True,
            "app_id": "google_chrome",
            "package_or_bundle": "com.android.chrome",
            "class_name": "GoogleChrome",
            "method": "visit_url_incognito",
            "method_kind": "state_graph_action",
            "supported_version": "157.0.8103.80",
            "version_basis": "app_version",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "Named visit_url_incognito on Android Chrome versus visit_url_private on iOS Safari."
            ],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_safari",
            "package_or_bundle": "com.apple.mobilesafari",
            "class_name": "Safari",
            "method": "visit_url_private",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "Raises PrivateBrowsingLockedError on real iOS devices when Face ID locks private tabs."
            ],
            "alternatives": [],
        },
    },
    "browser.bookmark_page": {
        "android": {
            "supported": True,
            "app_id": "google_chrome",
            "package_or_bundle": "com.android.chrome",
            "class_name": "GoogleChrome",
            "method": "bookmark_page",
            "method_kind": "state_graph_action",
            "supported_version": "157.0.8103.80",
            "version_basis": "app_version",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["Returns False when the page is already bookmarked."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_safari",
            "package_or_bundle": "com.apple.mobilesafari",
            "class_name": "Safari",
            "method": "bookmark_page",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 6,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["Safari allows adding duplicate bookmarks for the same page."],
            "alternatives": [],
        },
    },
    "messaging.send_message": {
        "android": {
            "supported": True,
            "app_id": "whatsapp",
            "package_or_bundle": "com.whatsapp",
            "class_name": "WhatsApp",
            "method": "send_message",
            "method_kind": "state_graph_action",
            "supported_version": "2.26.45.99",
            "version_basis": "app_version",
            "app_action_count": 31,
            "undecorated_public_methods": [
                "answer_call",
                "decline_call",
                "group_exists",
                "in_connected_call",
                "is_message_marked_delivered",
                "is_message_marked_read",
                "is_message_marked_sent",
            ],
            "simulator_supported": False,
            "requires_account": True,
            "parity_notes": [
                "pumapy==7.1.0 provides no Android native SMS/Messages module; messaging uses third-party apps."
            ],
            "alternatives": [
                {"app_id": "telegram", "method": "send_message", "method_kind": "state_graph_action", "supported_version": "13.3.1"},
                {"app_id": "slack", "method": "send_message", "method_kind": "state_graph_action", "supported_version": "26.11.30.0"},
                {"app_id": "snapchat", "method": "send_message", "method_kind": "state_graph_action", "supported_version": "14.33.1.0"},
                {"app_id": "teleguard", "method": "send_message", "method_kind": "state_graph_action", "supported_version": "4.0.12"},
                {"app_id": "whatsapp_business", "method": "send_message", "method_kind": "public_method", "supported_version": "2.25.24.78"},
            ],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_messages",
            "package_or_bundle": "com.apple.MobileSMS",
            "class_name": "Messages",
            "method": "send_message",
            "method_kind": "state_graph_action",
            "supported_version": "26.6",
            "version_basis": "ios_release",
            "app_action_count": 25,
            "undecorated_public_methods": [],
            "simulator_supported": "partial",
            "requires_account": False,
            "parity_notes": [
                "Native iOS Messages supports existing threads only on simulators; several group actions carry TODO comments in upstream source."
            ],
            "alternatives": [
                {"app_id": "ios_whatsapp", "method": "send_message", "method_kind": "state_graph_action", "supported_version": "26.38.74"},
                {"app_id": "ios_telegram", "method": "send_message", "method_kind": "state_graph_action", "supported_version": "13.0"},
            ],
        },
    },
    "contacts.create_contact": {
        "android": {
            "supported": False,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": None,
            "method": None,
            "method_kind": None,
            "supported_version": None,
            "version_basis": None,
            "reason": "pumapy==7.1.0 includes no Android native Contacts StateGraph module.",
            "parity_notes": ["iOS-only native binding in pumapy==7.1.0."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_contacts",
            "package_or_bundle": "com.apple.MobileAddressBook",
            "class_name": "Contacts",
            "method": "add_contact",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 3,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["No Android Contacts counterpart exists in pumapy==7.1.0."],
            "alternatives": [],
        },
    },
    "calendar.create_event": {
        "android": {
            "supported": False,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": None,
            "method": None,
            "method_kind": None,
            "supported_version": None,
            "version_basis": None,
            "reason": "pumapy==7.1.0 includes no Android native Calendar StateGraph module.",
            "parity_notes": ["iOS-only native binding in pumapy==7.1.0."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_calendar",
            "package_or_bundle": "com.apple.mobilecal",
            "class_name": "Calendar",
            "method": "add_event",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 3,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["Search does not find all-day events in upstream iOS Calendar."],
            "alternatives": [],
        },
    },
    "reminders.create_reminder": {
        "android": {
            "supported": False,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": None,
            "method": None,
            "method_kind": None,
            "supported_version": None,
            "version_basis": None,
            "reason": "pumapy==7.1.0 includes no Android native Reminders StateGraph module.",
            "parity_notes": ["iOS-only native binding in pumapy==7.1.0."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_reminders",
            "package_or_bundle": "com.apple.reminders",
            "class_name": "Reminders",
            "method": "add_reminder",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 7,
            "undecorated_public_methods": [],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["Upstream Reminders invokes known_ios_popups after its notifications intro."],
            "alternatives": [],
        },
    },
    "maps.search_place": {
        "android": {
            "supported": True,
            "app_id": "google_maps",
            "package_or_bundle": "com.google.android.apps.maps",
            "class_name": "GoogleMaps",
            "method": "search_place",
            "method_kind": "state_graph_action",
            "supported_version": "26.47.00",
            "version_basis": "app_version",
            "app_action_count": 3,
            "undecorated_public_methods": ["end_navigation", "start_route", "stop_route"],
            "simulator_supported": "partial",
            "requires_account": False,
            "parity_notes": ["end_navigation, start_route, and stop_route are undecorated public methods."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_apple_maps",
            "package_or_bundle": "com.apple.Maps",
            "class_name": "AppleMaps",
            "method": "search_place",
            "method_kind": "state_graph_action",
            "supported_version": "26.2",
            "version_basis": "ios_release",
            "app_action_count": 3,
            "undecorated_public_methods": ["end_navigation", "start_route", "stop_route"],
            "simulator_supported": "partial",
            "requires_account": False,
            "parity_notes": [
                "No turn-by-turn navigation on simulator; end_navigation, start_route, and stop_route are undecorated public methods."
            ],
            "alternatives": [],
        },
    },
    "settings.toggle_wifi": {
        "android": {
            "supported": True,
            "app_id": "settings",
            "package_or_bundle": "com.android.settings",
            "class_name": "AndroidSettings",
            "method": "connect_to_wifi",
            "method_kind": "state_graph_action",
            "supported_version": "16",
            "version_basis": "os_release",
            "app_action_count": 5,
            "undecorated_public_methods": ["set_brightness", "set_screen_timeout"],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "Upstream AndroidSettings.connect_to_wifi turns Wi-Fi on and connects to a named SSID; no generic disable toggle is provided."
            ],
            "alternatives": [],
        },
        "ios": {
            "supported": False,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": None,
            "method": None,
            "method_kind": None,
            "supported_version": None,
            "version_basis": None,
            "reason": "pumapy==7.1.0 ios_settings exposes only get_auto_lock and set_auto_lock; Wi-Fi control is not implemented.",
            "parity_notes": ["Android-only binding in pumapy==7.1.0."],
            "alternatives": [],
        },
    },
    "settings.get_screen_timeout": {
        "android": {
            "supported": True,
            "app_id": "settings",
            "package_or_bundle": "com.android.settings",
            "class_name": "AndroidSettings",
            "method": "get_screen_timeout",
            "method_kind": "state_graph_action",
            "supported_version": "16",
            "version_basis": "os_release",
            "app_action_count": 5,
            "undecorated_public_methods": ["set_brightness", "set_screen_timeout"],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_settings",
            "package_or_bundle": "com.apple.Preferences",
            "class_name": "Settings",
            "method": "get_auto_lock",
            "method_kind": "state_graph_action",
            "supported_version": "26.6",
            "version_basis": "ios_release",
            "app_action_count": 2,
            "undecorated_public_methods": [],
            "simulator_supported": False,
            "requires_account": False,
            "parity_notes": ["Display & Brightness / Auto-Lock is absent on iOS simulators; physical device required."],
            "alternatives": [],
        },
    },
    "settings.set_screen_timeout": {
        "android": {
            "supported": True,
            "app_id": "settings",
            "package_or_bundle": "com.android.settings",
            "class_name": "AndroidSettings",
            "method": "set_screen_timeout",
            "method_kind": "public_method",
            "supported_version": "16",
            "version_basis": "os_release",
            "app_action_count": 5,
            "undecorated_public_methods": ["set_brightness", "set_screen_timeout"],
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["set_screen_timeout is an undecorated public wrapper around _set_screen_timeout."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_settings",
            "package_or_bundle": "com.apple.Preferences",
            "class_name": "Settings",
            "method": "set_auto_lock",
            "method_kind": "state_graph_action",
            "supported_version": "26.6",
            "version_basis": "ios_release",
            "app_action_count": 2,
            "undecorated_public_methods": [],
            "simulator_supported": False,
            "requires_account": False,
            "parity_notes": ["Display & Brightness / Auto-Lock is absent on iOS simulators; physical device required."],
            "alternatives": [],
        },
    },
    "camera.take_picture": {
        "android": {
            "supported": True,
            "app_id": "google_camera",
            "package_or_bundle": "com.google.android.GoogleCamera",
            "class_name": "GoogleCamera",
            "method": "take_picture",
            "method_kind": "state_graph_action",
            "supported_version": "10.3.183.888945295.14",
            "version_basis": "app_version",
            "app_action_count": 2,
            "undecorated_public_methods": [],
            "simulator_supported": False,
            "requires_account": False,
            "parity_notes": [],
            "alternatives": [
                {"app_id": "open_camera", "method": "take_picture", "method_kind": "state_graph_action", "supported_version": "1.56.2"}
            ],
        },
        "ios": {
            "supported": False,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": None,
            "method": None,
            "method_kind": None,
            "supported_version": None,
            "version_basis": None,
            "reason": "pumapy==7.1.0 includes no iOS Camera StateGraph module.",
            "parity_notes": ["Android-only binding in pumapy==7.1.0."],
            "alternatives": [],
        },
    },
    "app_store.get_app_state": {
        "android": {
            "supported": True,
            "app_id": "google_play_store",
            "package_or_bundle": "com.android.vending",
            "class_name": "GooglePlayStore",
            "method": "get_app_state",
            "method_kind": "state_graph_action",
            "supported_version": "54.3.07-34",
            "version_basis": "app_version",
            "app_action_count": 5,
            "undecorated_public_methods": [],
            "simulator_supported": False,
            "requires_account": True,
            "parity_notes": [],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": "ios_app_store",
            "package_or_bundle": "com.apple.AppStore",
            "class_name": "AppStore",
            "method": "get_app_state",
            "method_kind": "state_graph_action",
            "supported_version": "27.2",
            "version_basis": "ios_release",
            "app_action_count": 4,
            "undecorated_public_methods": ["uninstall_app"],
            "simulator_supported": False,
            "requires_account": True,
            "parity_notes": [
                "Upstream AppStore pin '27.2' conflicts with iOS 26 built-in app documentation; uninstall_app is an undecorated public method."
            ],
            "alternatives": [],
        },
    },
    "device.observe_state": {
        "android": {
            "supported": True,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": "AndroidPumaDriver",
            "method": "observe_state",
            "method_kind": "runtime_probe",
            "supported_version": PINNED_PUMA_VERSION,
            "version_basis": "runtime",
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": ["Uses ADB shell (getprop, dumpsys package) and Appium screenshot capture."],
            "alternatives": [],
        },
        "ios": {
            "supported": True,
            "app_id": None,
            "package_or_bundle": None,
            "class_name": "IOSPumaDriver",
            "method": "observe_state",
            "method_kind": "runtime_probe",
            "supported_version": PINNED_PUMA_VERSION,
            "version_basis": "runtime",
            "simulator_supported": True,
            "requires_account": False,
            "parity_notes": [
                "Uses mobile: deviceInfo and mobile: listApps on physical devices, or local xcrun simctl on macOS for simulators."
            ],
            "alternatives": [],
        },
    },
}

_LEGACY_APP_ACTION_TO_INTENT: dict[tuple[str, str, str], str] = {
    ("android", "google_chrome", "visit_url"): "browser.visit_url",
    ("android", "google_chrome", "visit_url_new_tab"): "browser.visit_url_new_tab",
    ("android", "google_chrome", "visit_url_incognito"): "browser.visit_url_private",
    ("android", "google_chrome", "bookmark_page"): "browser.bookmark_page",
    ("ios", "ios_safari", "visit_url"): "browser.visit_url",
    ("ios", "ios_safari", "visit_url_new_tab"): "browser.visit_url_new_tab",
    ("ios", "ios_safari", "visit_url_private"): "browser.visit_url_private",
    ("ios", "ios_safari", "bookmark_page"): "browser.bookmark_page",
    ("android", "whatsapp", "send_message"): "messaging.send_message",
    ("android", "telegram", "send_message"): "messaging.send_message",
    ("android", "telegram_web", "send_message"): "messaging.send_message",
    ("android", "slack", "send_message"): "messaging.send_message",
    ("android", "snapchat", "send_message"): "messaging.send_message",
    ("android", "teleguard", "send_message"): "messaging.send_message",
    ("android", "whatsapp_business", "send_message"): "messaging.send_message",
    ("ios", "ios_messages", "send_message"): "messaging.send_message",
    ("ios", "ios_whatsapp", "send_message"): "messaging.send_message",
    ("ios", "ios_telegram", "send_message"): "messaging.send_message",
    ("ios", "ios_contacts", "add_contact"): "contacts.create_contact",
    ("ios", "ios_calendar", "add_event"): "calendar.create_event",
    ("ios", "ios_reminders", "add_reminder"): "reminders.create_reminder",
    ("android", "google_maps", "search_place"): "maps.search_place",
    ("ios", "ios_apple_maps", "search_place"): "maps.search_place",
    ("android", "settings", "connect_to_wifi"): "settings.toggle_wifi",
    ("android", "settings", "get_screen_timeout"): "settings.get_screen_timeout",
    ("android", "settings", "set_screen_timeout"): "settings.set_screen_timeout",
    ("ios", "ios_settings", "get_auto_lock"): "settings.get_screen_timeout",
    ("ios", "ios_settings", "set_auto_lock"): "settings.set_screen_timeout",
    ("android", "google_camera", "take_picture"): "camera.take_picture",
    ("android", "open_camera", "take_picture"): "camera.take_picture",
    ("android", "google_play_store", "get_app_state"): "app_store.get_app_state",
    ("ios", "ios_app_store", "get_app_state"): "app_store.get_app_state",
}

_KNOWN_APP_REQUIREMENTS: dict[str, dict[str, Any]] = {
    "ios_app_store": {"simulator_supported": False, "requires_account": True},
    "ios_apple_maps": {"simulator_supported": "partial", "requires_account": False},
    "ios_calendar": {"simulator_supported": True, "requires_account": False},
    "ios_contacts": {"simulator_supported": True, "requires_account": False},
    "ios_messages": {"simulator_supported": "partial", "requires_account": False},
    "ios_reminders": {"simulator_supported": True, "requires_account": False},
    "ios_safari": {"simulator_supported": True, "requires_account": False},
    "ios_settings": {"simulator_supported": False, "requires_account": False},
    "ios_telegram": {"simulator_supported": False, "requires_account": True},
    "ios_whatsapp": {"simulator_supported": False, "requires_account": True},
    "google_play_store": {"simulator_supported": False, "requires_account": True},
    "whatsapp": {"simulator_supported": False, "requires_account": True},
    "whatsapp_business": {"simulator_supported": False, "requires_account": True},
    "telegram": {"simulator_supported": False, "requires_account": True},
    "telegram_web": {"simulator_supported": False, "requires_account": True},
    "slack": {"simulator_supported": False, "requires_account": True},
    "snapchat": {"simulator_supported": False, "requires_account": True},
    "teleguard": {"simulator_supported": False, "requires_account": True},
}


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _load_upstream_app_index() -> dict[str, dict[str, Any]]:
    path = _repo_root() / "docs" / "puma_app_capabilities.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    index: dict[str, dict[str, Any]] = {}
    for bucket in ("applications", "ios_applications"):
        for item in raw.get(bucket) or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            app_id = str(item["id"])
            entrypoints = (item.get("upstream_support") or {}).get("entrypoints") or {}
            actions: dict[str, dict[str, Any]] = {}
            supported_version = None
            class_name = None
            for cls_name, ep in entrypoints.items():
                class_name = cls_name
                supported_version = ep.get("supported_version")
                for act in ep.get("actions") or []:
                    if isinstance(act, dict) and act.get("name"):
                        actions[str(act["name"])] = {
                            "name": str(act["name"]),
                            "declaration": str(act.get("declaration") or "unknown"),
                            "stategraph_action": bool(act.get("stategraph_action")),
                        }
            index[app_id] = {
                "id": app_id,
                "platform": str(item.get("platform") or "").strip().lower(),
                "package_or_bundle": item.get("package"),
                "class_name": class_name,
                "supported_version": supported_version,
                "actions": actions,
                "stategraph_action_count": sum(1 for a in actions.values() if a["stategraph_action"]),
                "undecorated_public_methods": sorted(
                    name for name, a in actions.items() if not a["stategraph_action"]
                ),
            }
    return index


def _normalise_platform(platform: str | None) -> str:
    return str(platform or "").strip().lower()


def _extract_mission_steps(scenario_or_mission: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(scenario_or_mission, dict):
        return []
    top_steps = scenario_or_mission.get("steps")
    if isinstance(top_steps, list):
        return [s for s in top_steps if isinstance(s, dict)]
    collected: list[dict[str, Any]] = []
    for key in ("lanes", "scenarios", "missions"):
        items = scenario_or_mission.get(key)
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict) and isinstance(entry.get("steps"), list):
                    collected.extend(s for s in entry["steps"] if isinstance(s, dict))
    return collected


def _version_matches_pin(observed: str, pin: str) -> bool:
    obs = str(observed or "").strip()
    target = str(pin or "").strip()
    if not obs or not target:
        return False
    return obs == target or obs.startswith(f"{target}.")


def _resolve_step_binding(
    step: dict[str, Any],
    platform: str,
    app_index: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    intent = str(step.get("intent") or "").strip()
    app_id = str(step.get("app_id") or step.get("app") or "").strip()
    action = str(step.get("action") or "").strip()

    if intent:
        intent_entry = BINDINGS.get(intent)
        if intent_entry is None:
            return {
                "intent": intent,
                "supported": False,
                "method_kind": None,
                "app_id": app_id or None,
                "method": action or None,
                "supported_version": None,
                "version_basis": None,
                "package_or_bundle": None,
                "simulator_supported": None,
                "requires_account": None,
                "reason": f"Unknown capability intent '{intent}'.",
                "parity_notes": [],
            }
        binding = copy.deepcopy(intent_entry.get(platform))
        if binding is None:
            return {
                "intent": intent,
                "supported": False,
                "method_kind": None,
                "app_id": None,
                "method": None,
                "supported_version": None,
                "version_basis": None,
                "package_or_bundle": None,
                "simulator_supported": None,
                "requires_account": None,
                "reason": f"Intent '{intent}' has no binding defined for platform '{platform}'.",
                "parity_notes": [],
            }
        binding["intent"] = intent
        return binding

    mapped_intent = _LEGACY_APP_ACTION_TO_INTENT.get((platform, app_id, action))
    app_entry = app_index.get(app_id)
    if app_entry is not None:
        if app_entry["platform"] != platform:
            return {
                "intent": mapped_intent,
                "supported": False,
                "app_id": app_id,
                "method": action or None,
                "method_kind": None,
                "supported_version": app_entry["supported_version"],
                "version_basis": "ios_release" if app_entry["platform"] == "ios" else "app_version",
                "package_or_bundle": app_entry["package_or_bundle"],
                "simulator_supported": _KNOWN_APP_REQUIREMENTS.get(app_id, {}).get("simulator_supported"),
                "requires_account": _KNOWN_APP_REQUIREMENTS.get(app_id, {}).get("requires_account"),
                "reason": (
                    f"App '{app_id}' targets platform '{app_entry['platform']}', "
                    f"not requested target platform '{platform}'."
                ),
                "parity_notes": [],
            }
        act_info = app_entry["actions"].get(action)
        if act_info is None:
            return {
                "intent": mapped_intent,
                "supported": False,
                "app_id": app_id,
                "method": action or None,
                "method_kind": None,
                "supported_version": app_entry["supported_version"],
                "version_basis": "ios_release" if platform == "ios" else "app_version",
                "package_or_bundle": app_entry["package_or_bundle"],
                "simulator_supported": _KNOWN_APP_REQUIREMENTS.get(app_id, {}).get("simulator_supported"),
                "requires_account": _KNOWN_APP_REQUIREMENTS.get(app_id, {}).get("requires_account"),
                "reason": f"Action '{action}' is not declared on '{app_id}' in pumapy=={PINNED_PUMA_VERSION}.",
                "parity_notes": [],
            }
        reqs = _KNOWN_APP_REQUIREMENTS.get(app_id, {})
        notes: list[str] = []
        if not act_info["stategraph_action"]:
            notes.append(
                f"Method '{app_id}.{action}' is an undecorated public method in pumapy=={PINNED_PUMA_VERSION}, not @action."
            )
        return {
            "intent": mapped_intent,
            "supported": True,
            "app_id": app_id,
            "class_name": app_entry["class_name"],
            "method": action,
            "method_kind": act_info["declaration"],
            "supported_version": app_entry["supported_version"],
            "version_basis": "ios_release" if platform == "ios" else "app_version",
            "package_or_bundle": app_entry["package_or_bundle"],
            "simulator_supported": reqs.get("simulator_supported"),
            "requires_account": reqs.get("requires_account"),
            "parity_notes": notes,
        }

    if mapped_intent:
        binding = copy.deepcopy(BINDINGS[mapped_intent][platform])
        binding["intent"] = mapped_intent
        return binding

    return {
        "intent": None,
        "supported": False,
        "app_id": app_id or None,
        "method": action or None,
        "method_kind": None,
        "supported_version": None,
        "version_basis": None,
        "package_or_bundle": None,
        "simulator_supported": None,
        "requires_account": None,
        "reason": f"No binding found for app '{app_id}' action '{action}' on platform '{platform}'.",
        "parity_notes": [],
    }


def map_legacy_step(step: dict[str, Any], platform: str) -> dict[str, Any]:
    """Preview a lossless mapping from a legacy Canvas step dict to the 3-layer model."""
    plat = _normalise_platform(platform or step.get("platform"))
    original = copy.deepcopy(step)
    app_index = _load_upstream_app_index()
    binding = _resolve_step_binding(step, plat, app_index)
    warnings: list[str] = list(binding.get("parity_notes") or [])
    if binding.get("intent") is None and binding.get("supported"):
        warnings.append(
            "Step remains bound directly to its platform-specific legacy app/action; no generic cross-platform intent is assigned."
        )
    if not binding.get("supported"):
        warnings.append(str(binding.get("reason") or "Unsupported binding on target platform."))
    return {
        "original_step": original,
        "platform": plat,
        "intent": binding.get("intent"),
        "binding": {
            "app_id": binding.get("app_id"),
            "package_or_bundle": binding.get("package_or_bundle"),
            "class_name": binding.get("class_name"),
            "method": binding.get("method"),
            "supported": bool(binding.get("supported")),
        },
        "method_kind": binding.get("method_kind"),
        "supported_version": binding.get("supported_version"),
        "parity_notes": list(binding.get("parity_notes") or []),
        "lossless": True,
        "migration_warnings": warnings,
    }


def describe_capability_model() -> dict[str, Any]:
    """Return the complete 3-layer capability model grounded in pinned pumapy==7.1.0."""
    app_index = _load_upstream_app_index()
    upstream_summary = {
        app_id: {
            "platform": entry["platform"],
            "package_or_bundle": entry["package_or_bundle"],
            "supported_version": entry["supported_version"],
            "stategraph_action_count": entry["stategraph_action_count"],
            "undecorated_public_methods": list(entry["undecorated_public_methods"]),
        }
        for app_id, entry in sorted(app_index.items())
    }
    return {
        "schema": MODEL_VERSION,
        "pinned_upstream": {
            "package": "pumapy",
            "version": PINNED_PUMA_VERSION,
            "commit": PINNED_PUMA_COMMIT,
        },
        "layers": {
            "1_intents": copy.deepcopy(INTENTS),
            "2_platform_bindings": copy.deepcopy(BINDINGS),
            "3_preflight_contract": {
                "function": "preflight_mission",
                "statuses": ["compatible", "incompatible", "unknown"],
                "required_puma_version": PINNED_PUMA_VERSION,
                "preserves_legacy_mission_schema": True,
            },
        },
        "upstream_app_index_summary": upstream_summary,
    }


def preflight_mission(
    scenario_or_mission: dict[str, Any],
    *,
    target_platform: str,
    node_capabilities: dict[str, Any] | None = None,
    device_info: dict[str, Any] | None = None,
    puma_version: str | None = None,
) -> dict[str, Any]:
    """Evaluate mission compatibility across intent, platform binding, and runtime layers."""
    platform = _normalise_platform(target_platform)
    blockers: list[str] = []
    warnings: list[str] = []
    per_step: list[dict[str, Any]] = []
    has_unknown = False

    if platform not in SUPPORTED_PLATFORMS:
        return {
            "compatible": False,
            "status": "incompatible",
            "target_platform": platform,
            "blockers": [f"Unsupported target platform '{target_platform}'; expected 'android' or 'ios'."],
            "warnings": [],
            "per_step": [],
        }

    # Check pinned pumapy version from explicit arg or node probe.
    observed_puma = puma_version
    if observed_puma is None and isinstance(node_capabilities, dict):
        observed_puma = (
            node_capabilities.get("pumapy_version")
            or node_capabilities.get("puma_version")
        )
    if observed_puma is None:
        has_unknown = True
        warnings.append(
            f"pumapy version was not supplied; pinned version {PINNED_PUMA_VERSION} could not be verified."
        )
    elif str(observed_puma).strip() != PINNED_PUMA_VERSION:
        blockers.append(
            f"Incompatible pumapy version '{observed_puma}'; Canvas requires pinned '{PINNED_PUMA_VERSION}'."
        )

    # Check node capabilities layer.
    if node_capabilities is None:
        has_unknown = True
        warnings.append("Node capabilities were not supplied; host feasibility remains unknown.")
    elif isinstance(node_capabilities, dict):
        host_os = node_capabilities.get("host_os")
        if platform == "ios" and host_os and str(host_os) != "Darwin":
            blockers.append(
                f"Target platform 'ios' requires a macOS ('Darwin') host node (observed host_os='{host_os}')."
            )
        supported_plats = node_capabilities.get("platforms") or node_capabilities.get("supported_platforms")
        if isinstance(supported_plats, (list, tuple, set)):
            norm_plats = {_normalise_platform(p) for p in supported_plats}
            if platform not in norm_plats:
                blockers.append(
                    f"Node does not advertise support for platform '{platform}' (advertised: {sorted(norm_plats)})."
                )
        if node_capabilities.get("executable_on_host") is False:
            blockers.append(f"Node reports executable_on_host=False for platform '{platform}'.")
        tools = node_capabilities.get("required_tools_present") or node_capabilities.get("tools")
        if isinstance(tools, dict):
            required_tools = ("xcrun", "xcodebuild") if platform == "ios" else ("adb",)
            for tool in required_tools:
                if tool in tools and not tools[tool]:
                    blockers.append(f"Node is missing required tool '{tool}' for platform '{platform}'.")

    # Check device metadata layer.
    dev = device_info if isinstance(device_info, dict) else {}
    dev_platform = _normalise_platform(dev.get("platform"))
    if dev_platform and dev_platform != platform:
        blockers.append(
            f"Device platform '{dev_platform}' does not match mission target platform '{platform}'."
        )
    is_sim = dev.get("is_simulator")
    if is_sim is None and str(dev.get("device_type") or "").strip().lower() == "simulator":
        is_sim = True
    installed_apps = dev.get("installed_apps")
    installed_set = {str(x) for x in installed_apps} if isinstance(installed_apps, (list, tuple, set, dict)) else None
    app_versions_map = installed_apps if isinstance(installed_apps, dict) else {}

    steps = _extract_mission_steps(scenario_or_mission)
    app_index = _load_upstream_app_index()
    node_apps = (
        {str(x) for x in node_capabilities["apps"]}
        if isinstance(node_capabilities, dict) and isinstance(node_capabilities.get("apps"), (list, tuple, set))
        else None
    )
    node_intents = (
        {str(x) for x in node_capabilities["intents"]}
        if isinstance(node_capabilities, dict) and isinstance(node_capabilities.get("intents"), (list, tuple, set))
        else None
    )

    for idx, step in enumerate(steps, 1):
        step_blockers: list[str] = []
        step_warnings: list[str] = []
        step_plat = _normalise_platform(step.get("platform"))
        if step_plat and step_plat != platform:
            step_blockers.append(
                f"Step {idx} targets platform '{step_plat}', which conflicts with target platform '{platform}'."
            )

        binding = _resolve_step_binding(step, platform, app_index)
        if not binding.get("supported"):
            step_blockers.append(str(binding.get("reason") or f"Step {idx} is unsupported on '{platform}'."))
        else:
            step_warnings.extend(binding.get("parity_notes") or [])
            if binding.get("method_kind") == "public_method":
                msg = (
                    f"Step {idx} calls undecorated public method '{binding.get('app_id')}.{binding.get('method')}' "
                    f"(not @action) in pumapy=={PINNED_PUMA_VERSION}."
                )
                if msg not in step_warnings:
                    step_warnings.append(msg)

            app_id = binding.get("app_id")
            intent_id = binding.get("intent")
            if node_apps is not None and app_id and app_id not in node_apps:
                step_blockers.append(f"Step {idx} requires app '{app_id}', which the node does not advertise.")
            if node_intents is not None and intent_id and intent_id not in node_intents:
                step_blockers.append(f"Step {idx} requires intent '{intent_id}', which the node does not advertise.")

            sim_support = binding.get("simulator_supported")
            if is_sim is True:
                if sim_support is False:
                    step_blockers.append(
                        f"Step {idx} ('{app_id or intent_id}') is incompatible with simulators; physical hardware is required."
                    )
                elif sim_support == "partial":
                    step_warnings.append(
                        f"Step {idx} ('{app_id or intent_id}') has partial simulator support only."
                    )

            if binding.get("requires_account") is True and dev.get("account_available") is False:
                step_blockers.append(
                    f"Step {idx} ('{app_id or intent_id}') requires a signed-in account, which is unavailable on this device."
                )

            pkg = binding.get("package_or_bundle")
            if installed_set is not None and pkg and pkg not in installed_set:
                step_blockers.append(
                    f"Step {idx} requires '{pkg}', which is not reported as installed on the target device."
                )

            pin = binding.get("supported_version")
            basis = binding.get("version_basis")
            if pin and basis == "ios_release" and dev.get("os_version"):
                obs_os = str(dev["os_version"])
                if not _version_matches_pin(obs_os, str(pin)):
                    step_warnings.append(
                        f"Step {idx} pins iOS release '{pin}', whereas device reports iOS '{obs_os}'."
                    )
            elif pin and basis in {"app_version", "os_release"}:
                obs_ver = app_versions_map.get(pkg) if pkg else None
                if basis == "os_release" and not obs_ver:
                    obs_ver = dev.get("os_version")
                if obs_ver and not _version_matches_pin(str(obs_ver), str(pin)):
                    step_warnings.append(
                        f"Step {idx} pins version '{pin}', whereas target reports '{obs_ver}'."
                    )

        step_status = "incompatible" if step_blockers else ("unknown" if has_unknown else "compatible")
        blockers.extend(step_blockers)
        warnings.extend(step_warnings)
        per_step.append(
            {
                "index": idx,
                "label": step.get("label") or step.get("intent") or step.get("action") or f"step-{idx}",
                "intent": binding.get("intent"),
                "app_id": binding.get("app_id"),
                "method": binding.get("method"),
                "method_kind": binding.get("method_kind"),
                "supported_version": binding.get("supported_version"),
                "status": step_status,
                "blockers": step_blockers,
                "warnings": step_warnings,
            }
        )

    if blockers:
        status = "incompatible"
        compatible = False
    elif has_unknown:
        status = "unknown"
        compatible = False
    else:
        status = "compatible"
        compatible = True

    return {
        "compatible": compatible,
        "status": status,
        "target_platform": platform,
        "blockers": blockers,
        "warnings": warnings,
        "per_step": per_step,
    }
