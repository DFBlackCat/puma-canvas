"""Declarative presentation contract & catalogue-wide parameter audit for PUMA actions.

Separates human-facing activity presentation (sentence layout, categories, units,
defaults, contextual help, output labels) from Python execution signatures while
letting modular integration bundles declare their own presentation metadata without
touching central UI or engine code.
"""

import json
import re
from typing import Any

PRESENTATION_SCHEMA_VERSION = 1

CATEGORIES = ("behavioural", "contextual", "execution", "evidence", "safety")
PLACEMENTS = ("primary", "advanced")

EXECUTION_PARAMS = {
    "timeout", "implicit_wait", "wait_until_sent", "need_to_scroll",
    "backoff_ms", "max_attempts", "delay_before_ms", "max_swipes", "scroll",
}
CONTEXTUAL_OPTIONAL_ADVANCED_PARAMS = {
    "tab_index",
    "origin_detail",
    "destination_detail",
    "suggestion",
    "suggestion_detail",
}
CONTEXTUAL_PARAMS = {
    "conversation", "chat", "from_chat", "mailbox", "folder", "folder_path",
    "tab_index", "package_name", "seen",
    "origin_detail", "destination_detail", "suggestion", "suggestion_detail",
}
SAFETY_PARAMS = {
    "writes_authorized", "own_display", "own_username", "peer_username", "approved_username",
}
RECIPIENT_PARAMS = {
    "conversation", "recipient", "recipients", "receiver", "to", "to_chat", "chat_name",
    "username", "user", "target", "email", "receivers", "address", "chat", "peer_display",
    "person", "contact", "contact_name", "members", "new_members", "member", "teleguard_id",
}

PARAM_DISPLAY_NAMES = {
    "count": "Videos",
    "watch_seconds": "Watch duration",
    "duration_seconds": "Watch duration",
    "duration": "Duration",
    "max_comments": "Comments limit",
    "url": "URL",
    "url_string": "URL",
    "query": "Search terms",
    "body": "Message",
    "message_text": "Message",
    "text": "Message",
    "reply_text": "Reply message",
    "first_message": "Opening message",
    "broadcast_text": "Broadcast message",
    "peer_display": "Recipient",
    "conversation": "Conversation",
    "chat": "Chat",
    "person": "Person",
    "recipient": "Recipient",
    "recipients": "Recipients",
    "folder_path": "Parent folder",
    "name": "Folder name",
    "new_name": "New name",
    "filename": "File",
    "filenames": "Files",
    "destination": "Destination",
    "front_camera": "Front camera",
    "zoom_amount": "Zoom",
    "private": "Private mode",
    "incognito": "Incognito",
    "wait_until_sent": "Wait until sent confirmation",
    "need_to_scroll": "Scroll to clear sharing",
    "implicit_wait": "Implicit UI wait",
    "timeout": "Action wait timeout",
    "tab_index": "Browser tab index",
    "max_swipes": "Max polling swipes",
    "scroll": "Scroll list while polling",
    "view_once": "View once",
    "video_call": "Video call",
    "my_story": "Post to My Story",
    "public_story": "Post to Public Story",
    "percentage": "Brightness",
    "seconds": "Screen timeout",
    "tab": "Results tab",
    "tab_name": "Profile tab",
    "mode": "Travel mode",
    "result_index": "Result position",
    "thumbnail": "Photo index",
    "origin_suggestion": "Start suggestion label",
    "destination_suggestion": "Destination suggestion label",
    "expected_origin": "Expected start label",
    "expected_destination": "Expected destination label",
    "origin_detail": "Start suggestion detail",
    "destination_detail": "Destination suggestion detail",
    "suggestion": "Picker suggestion label",
    "suggestion_detail": "Picker suggestion detail",
    "from_query": "From location",
    "to_query": "To location",
    "transport_type": "Transport mode",
    "transport_mode": "Transport mode",
    "speed": "Speed",
    "altitude": "Altitude",
    "variance_absolute": "Speed variance (± km/h)",
    "variance_relative": "Speed variance (ratio)",
    "gpx_file": "GPX route file",
    "points": "Waypoints",
    "reset_location": "Reset location after stopping",
    "auto_delete": "Auto-delete timer",
    "duration_option": "Duration option",
    "due_time": "Include due time",
    "bundle_id": "App bundle ID",
}

PARAM_PLACEHOLDERS = {
    "url": "Enter website URL",
    "url_string": "Enter website URL",
    "query": "Enter search terms",
    "body": "Enter message text",
    "message": "Enter message text",
    "message_text": "Enter message text",
    "text": "Enter message text",
    "reply_text": "Enter reply text",
    "first_message": "Enter message text",
    "broadcast_text": "Enter broadcast message",
    "caption": "Enter caption (optional)",
    "about_text": "Enter profile status text",
    "peer_display": "Select or enter recipient",
    "conversation": "Select or enter recipient",
    "chat": "Select or enter recipient",
    "person": "Select or enter person",
    "recipient": "Select or enter recipient",
    "recipients": 'Enter recipients JSON array (e.g. ["User"])',
    "receivers": 'Enter receivers JSON array (e.g. ["User"])',
    "contact": "Select or enter contact",
    "contact_name": "Enter contact name",
    "username": "Enter username",
    "to_chat": "Enter destination chat",
    "from_chat": "Enter source chat",
    "folder_path": "Enter folder path (e.g. Download)",
    "destination": "Enter destination",
    "name": "Enter folder or item name",
    "new_name": "Enter new name",
    "filename": "Enter filename",
    "filenames": 'Enter file list (e.g. ["doc.pdf"])',
    "subject": "Enter email subject",
    "new_subject": "Enter new subject (optional)",
    "title": "Enter title",
    "expected_title": "Enter expected place title",
    "expected_origin": "Enter expected origin",
    "expected_destination": "Enter expected destination",
    "origin": "Enter starting location",
    "origin_suggestion": "Enter origin suggestion",
    "destination_suggestion": "Enter destination suggestion",
    "latitude": "Enter latitude (e.g. 51.5074)",
    "longitude": "Enter longitude (e.g. -0.1278)",
    "ssid": "Enter Wi-Fi name",
    "password": "Enter network password",
    "package_name": "Enter Android package ID",
    "target": "Enter target message",
    "previous_body": "Enter existing message text",
    "message_to_reply_to": "Enter message to reply to",
    "message_contains": "Enter message snippet",
    "group_name": "Enter group name",
    "new_group_name": "Enter new group name",
    "members": 'Enter members JSON array (e.g. ["Alice"])',
    "member": "Select or enter recipient",
    "participants": 'Enter participants JSON array (e.g. ["Alice"])',
    "new_members": 'Enter members JSON array',
    "folder_name": "Enter bookmark folder",
    "run_marker": "Enter experiment marker",
    "teleguard_id": "Enter TeleGuard ID",
    "directory_name": "Enter media directory",
    "photo_dir_name": "Enter photo directory",
    "category": "Enter category (e.g. Downloads)",
    "order": "Enter sort order",
    "mailbox": "Enter mailbox name",
    "archive_stem": "Enter archive name",
    "expected_members": 'Enter expected members (e.g. ["a.txt"])',
    "seen": 'Enter seen IDs JSON (e.g. [])',
    "index": "Enter item index (e.g. 1)",
    "media_index": "Enter media indices (e.g. [1])",
    "duration": "Enter duration",
    "percentage": "Enter brightness %",
    "seconds": "Enter timeout seconds",
    "from_query": "Enter starting place",
    "to_query": "Enter destination place",
    "gpx_file": "Path to .gpx route file",
    "points": '[{"latitude": 52.37, "longitude": 4.90}, {"latitude": 52.38, "longitude": 4.91}]',
    "altitude": "Enter altitude in metres (optional)",
    "speed": "Enter speed in km/h (0 pauses)",
    "variance_absolute": "Enter ± km/h variance (default 0)",
    "variance_relative": "Enter ratio 0.0 to 1.0 (default 0.0)",
    "bundle_id": "Enter bundle ID (e.g. com.example.app)",
    "duration_option": 'Enter option index (e.g. 1) or UI text (e.g. "15 min")',
}

MISSING_PARAM_PLACEHOLDERS: dict[str, str] = {
    "from_query": "Choose start",
    "to_query": "Choose destination",
    "url": "Enter website",
    "url_string": "Enter website",
    "tab_index": "Enter tab number",
    "folder_name": "Enter bookmark folder",
    "conversation": "Select recipient",
    "receivers": "Select recipient",
    "members": "Select recipient",
    "new_members": "Select recipient",
    "member": "Select recipient",
    "contact_name": "Select recipient",
    "to_chat": "Select recipient",
    "recipients": "Select recipient",
    "peer_display": "Select recipient",
    "teleguard_id": "Select recipient",
    "recipient": "Select recipient",
    "receiver": "Select recipient",
    "chat": "Select recipient",
    "chat_name": "Select recipient",
    "message": "Enter message",
    "message_text": "Enter message",
    "body": "Enter message",
    "broadcast_text": "Enter message",
    "reply_text": "Enter message",
    "first_message": "Enter message",
    "caption": "Enter message",
    "text": "Enter message",
    "duration": "Enter duration",
    "zoom_amount": "Choose zoom",
    "percentage": "Enter brightness %",
    "seconds": "Enter timeout seconds",
    "ssid": "Enter Wi-Fi name",
}

CURATED_MISSING_PLACEHOLDERS: dict[tuple[str, str, str], str] = {
    ("google_maps", "search_place", "search_string"): "Choose place",
    ("google_maps", "search_place", "query"): "Choose place",
    ("google_maps", "get_directions", "search_string"): "Choose place",
    ("google_maps", "start_navigation", "search_string"): "Choose place",
    ("google_maps", "start_route", "from_query"): "Choose start",
    ("google_maps", "start_route", "to_query"): "Choose destination",
    ("open_camera", "take_picture", "zoom_amount"): "Choose zoom",
    ("open_camera", "take_video", "zoom_amount"): "Choose zoom",
    ("ios_apple_maps", "search_place", "search_string"): "Choose place",
    ("ios_apple_maps", "get_directions", "search_string"): "Choose place",
    ("ios_apple_maps", "start_navigation", "search_string"): "Choose place",
    ("ios_apple_maps", "start_route", "from_query"): "Choose start",
    ("ios_apple_maps", "start_route", "to_query"): "Choose destination",
    ("device_location", "start_route_with_queries", "from_query"): "Choose start",
    ("device_location", "start_route_with_queries", "to_query"): "Choose destination",
    ("ios_device_location", "start_route_with_queries", "from_query"): "Choose start",
    ("ios_device_location", "start_route_with_queries", "to_query"): "Choose destination",
    ("device_location", "start_route_with_gpx", "gpx_file"): "Choose GPX file",
    ("ios_device_location", "start_route_with_gpx", "gpx_file"): "Choose GPX file",
    ("device_location", "start_route_with_points", "points"): "Add waypoints",
    ("ios_device_location", "start_route_with_points", "points"): "Add waypoints",
    ("device_location", "set_location", "latitude"): "Enter latitude",
    ("device_location", "set_location", "longitude"): "Enter longitude",
    ("ios_device_location", "set_location", "latitude"): "Enter latitude",
    ("ios_device_location", "set_location", "longitude"): "Enter longitude",
    ("ios_app_store", "uninstall_app", "bundle_id"): "Enter bundle ID",
}

CURATED_PARAM_PLACEHOLDERS: dict[tuple[str, str, str], str] = {
    ("google_maps", "search_place", "query"): "Enter place to search",
    ("google_maps", "search_place", "search_string"): "Enter place to search",
    ("google_maps", "get_directions", "search_string"): "Enter place to search",
    ("google_maps", "start_navigation", "search_string"): "Enter place to search",
    ("google_maps", "start_navigation", "time_to_wait"): "Enter wait time in seconds",
    ("google_maps", "start_route", "from_query"): "Enter starting place",
    ("google_maps", "start_route", "to_query"): "Enter destination place",
    ("google_maps", "start_route", "speed"): "Enter speed in km/h",
    ("open_camera", "take_picture", "zoom_amount"): "0.0 to 1.0",
    ("open_camera", "take_video", "zoom_amount"): "0.0 to 1.0",
    ("ios_telegram", "send_media_from_gallery", "media_index"): "Enter 1 or a list like [1, 2]",
    ("telegram", "send_media_from_gallery", "media_index"): "Enter 1 or a list like [1, 2]",
    ("telegram", "send_media_from_gallery", "folder"): "Folder index (e.g. 2) or name (e.g. Camera)",
    ("telegram", "send_live_location", "duration_option"): 'Option index (e.g. 1) or label (e.g. "15 min")',
    ("ios_whatsapp", "create_group", "members"): 'Enter contact name or ["Alice", "Bob"]',
    ("whatsapp", "create_group", "members"): 'Enter contact name or ["Alice", "Bob"]',
    ("whatsapp", "group_exists", "members"): 'Enter contact name or ["Alice", "Bob"]',
    ("ios_whatsapp", "group_exists", "members"): 'Enter contact name or ["Alice", "Bob"]',
    ("ios_apple_maps", "search_place", "search_string"): "Enter place to search",
    ("ios_apple_maps", "get_directions", "search_string"): "Enter place to search",
    ("ios_apple_maps", "start_navigation", "search_string"): "Enter place to search",
    ("ios_apple_maps", "start_route", "from_query"): "Enter starting place",
    ("ios_apple_maps", "start_route", "to_query"): "Enter destination place",
    ("ios_apple_maps", "start_route", "speed"): "Whole-number speed in km/h (0 pauses)",
    ("google_maps", "start_route", "speed"): "Enter speed in km/h (0 pauses)",
}

CURATED_PARAM_UNITS = {
    ("tiktok", "scroll_to_next_video", "count"): "videos",
    ("tiktok", "scroll_to_next_video", "watch_seconds"): "seconds",
    ("tiktok", "watch_video", "duration_seconds"): "seconds",
    ("tiktok", "open_first_search_video", "watch_seconds"): "seconds",
    ("tiktok", "read_comments", "max_comments"): "comments",
    ("open_camera", "take_video", "duration"): "seconds",
    ("google_camera", "record_video", "duration"): "seconds",
    ("whatsapp", "send_voice_message", "duration"): "seconds",
    ("whatsapp_business", "send_voice_recording", "duration"): "ms",
    ("telegram", "send_voice_message", "duration"): "seconds",
    ("telegram", "send_video_message", "duration"): "seconds",
    ("settings", "set_brightness", "percentage"): "%",
    ("settings", "set_screen_timeout", "seconds"): "seconds",
    ("whatsapp", "is_message_marked_sent", "implicit_wait"): "seconds",
    ("whatsapp", "is_message_marked_delivered", "implicit_wait"): "seconds",
    ("whatsapp", "is_message_marked_read", "implicit_wait"): "seconds",
    ("whatsapp", "in_connected_call", "implicit_wait"): "seconds",
    ("discord", "wait_for_incoming_message", "timeout"): "seconds",
    ("opera", "download_file", "timeout"): "seconds",
    ("google_play_store", "install_app", "timeout"): "seconds",
    ("google_play_store", "update_app", "timeout"): "seconds",
    ("tiktok", "get_storage_usage", "timeout"): "seconds",
    ("google_maps", "start_navigation", "time_to_wait"): "seconds",
    ("google_maps", "start_route", "speed"): "km/h",
    ("open_camera", "take_picture", "zoom_amount"): "control fraction",
    ("open_camera", "take_video", "zoom_amount"): "control fraction",
    ("ios_apple_maps", "start_route", "speed"): "km/h",
    ("ios_messages", "is_message_marked_delivered", "implicit_wait"): "seconds",
    ("ios_messages", "is_message_marked_read", "implicit_wait"): "seconds",
    ("ios_messages", "send_voice_message", "duration"): "seconds",
    ("ios_whatsapp", "is_message_marked_sent", "implicit_wait"): "seconds",
    ("ios_whatsapp", "is_message_marked_delivered", "implicit_wait"): "seconds",
    ("ios_whatsapp", "is_message_marked_read", "implicit_wait"): "seconds",
    ("ios_whatsapp", "in_connected_call", "implicit_wait"): "seconds",
    ("ios_whatsapp", "answer_call", "timeout"): "seconds",
    ("ios_whatsapp", "decline_call", "timeout"): "seconds",
    ("ios_whatsapp", "send_voice_message", "duration"): "seconds",
    ("ios_app_store", "install_app", "timeout"): "seconds",
    ("ios_app_store", "update_app", "timeout"): "seconds",
    ("ios_settings", "set_auto_lock", "seconds"): "seconds",
    **{
        (dev_id, act_id, pname): unit
        for dev_id in ("device_location", "ios_device_location")
        for act_id, pname, unit in (
            ("set_location", "latitude", "degrees"),
            ("set_location", "longitude", "degrees"),
            ("set_location", "altitude", "m"),
            ("set_location", "speed", "km/h"),
            ("start_route_with_points", "speed", "km/h"),
            ("start_route_with_points", "variance_absolute", "km/h"),
            ("start_route_with_gpx", "speed", "km/h"),
            ("start_route_with_gpx", "variance_absolute", "km/h"),
            ("start_route_with_queries", "speed", "km/h"),
            ("start_route_with_queries", "variance_absolute", "km/h"),
            ("update_route_speed", "speed", "km/h"),
            ("update_route_speed", "variance_absolute", "km/h"),
            ("wait_until_route_finished", "timeout", "seconds"),
        )
    },
}

CURATED_PARAM_PICKERS: dict[tuple[str, str, str], dict[str, Any]] = {
    **{
        ("google_maps", aid, fname): {
            "type": "location",
            "mode": "query",
            "label": "Choose location on map",
            "accepted_formats": ["place_name", "address", "coordinates_text"],
            "supports_coordinates": True,
            "supports_pin": True,
            "supports_search": True,
            **({"sync_if_empty": {"expected_title": "title"}} if aid in {"open_place", "open_street_view", "open_place_photos", "adjust_map_view"} else {}),
            **({"sync_if_empty": {"title": "title"}} if aid == "save_place" else {}),
        }
        for aid, fname in [
            *((a, "query") for a in (
                "get_suggestions", "search_place", "get_search_results", "get_place_details",
                "open_place", "open_street_view", "open_place_photos", "adjust_map_view", "save_place",
            )),
            ("search_place", "search_string"),
        ]
    },
    ("google_maps", "search_address", "address"): {
        "type": "location",
        "mode": "address",
        "label": "Choose street address on map",
        "accepted_formats": ["address", "place_name"],
        "supports_coordinates": False,
        "supports_pin": True,
        "supports_search": True,
    },
    ("google_maps", "search_coordinates", "latitude"): {
        "type": "location",
        "mode": "coordinates",
        "label": "Pick coordinates on map",
        "accepted_formats": ["signed_decimal_degrees"],
        "pair_fields": {"lat": "latitude", "lng": "longitude"},
        "supports_coordinates": True,
        "supports_pin": True,
        "supports_search": True,
    },
    ("google_maps", "search_coordinates", "longitude"): {
        "type": "location",
        "mode": "coordinates",
        "label": "Pick coordinates on map",
        "accepted_formats": ["signed_decimal_degrees"],
        "pair_fields": {"lat": "latitude", "lng": "longitude"},
        "supports_coordinates": True,
        "supports_pin": True,
        "supports_search": True,
    },
    ("google_maps", "calculate_route", "origin"): {
        "type": "location",
        "mode": "query",
        "label": "Pick starting point on map",
        "accepted_formats": ["place_name", "address", "coordinates_text"],
        "supports_coordinates": True,
        "supports_pin": True,
        "supports_search": True,
        "sync_if_empty": {"origin_suggestion": "title", "expected_origin": "title"},
    },
    ("google_maps", "calculate_route", "destination"): {
        "type": "location",
        "mode": "query",
        "label": "Pick destination on map",
        "accepted_formats": ["place_name", "address", "coordinates_text"],
        "supports_coordinates": True,
        "supports_pin": True,
        "supports_search": True,
        "sync_if_empty": {"destination_suggestion": "title", "expected_destination": "title"},
    },
    **{
        (app_id, aid, fname): {
            "type": "location",
            "mode": "query",
            "label": "Choose location on map",
            "accepted_formats": ["place_name", "address", "coordinates_text"],
            "supports_coordinates": True,
            "supports_pin": True,
            "supports_search": True,
        }
        for app_id, aid, fname in (
            ("google_maps", "start_route", "from_query"),
            ("google_maps", "start_route", "to_query"),
            ("ios_apple_maps", "search_place", "search_string"),
            ("ios_apple_maps", "get_directions", "search_string"),
            ("ios_apple_maps", "start_navigation", "search_string"),
            ("ios_apple_maps", "start_route", "from_query"),
            ("ios_apple_maps", "start_route", "to_query"),
            ("device_location", "start_route_with_queries", "from_query"),
            ("device_location", "start_route_with_queries", "to_query"),
            ("ios_device_location", "start_route_with_queries", "from_query"),
            ("ios_device_location", "start_route_with_queries", "to_query"),
        )
    },
    **{
        (dev_id, "start_route_with_gpx", "gpx_file"): {
            "type": "gpx_file",
            "label": "Choose GPX route file",
            "accept": [".gpx"],
        }
        for dev_id in ("device_location", "ios_device_location")
    },
}

ROUTE_MATCHING_PARAMS = {
    "origin_suggestion",
    "destination_suggestion",
    "expected_origin",
    "expected_destination",
}

# Bounded transport options exposed by the pinned Native Google Maps transport enum.
# The value is the enum member name; the label is the wording shown to the user.
TRANSPORT_TYPE_CHOICES = (
    {"value": "CAR", "label": "Driving"},
    {"value": "BIKE", "label": "Cycling"},
)

CURATED_PARAM_CHOICES: dict[tuple[str, str, str], list[dict[str, str]]] = {
    **{
        ("google_maps", action_id, "transport_type"): [dict(choice) for choice in TRANSPORT_TYPE_CHOICES]
        for action_id in ("get_directions", "start_navigation", "start_route")
    },
    **{
        ("ios_apple_maps", action_id, "transport_type"): [
            {"value": "CAR", "label": "Driving"},
            {"value": "WALK", "label": "Walking"},
            {"value": "TRANSIT", "label": "Transit"},
            {"value": "BIKE", "label": "Cycling"},
        ]
        for action_id in ("get_directions", "start_navigation")
    },
    ("ios_apple_maps", "start_route", "transport_type"): [
        {"value": "CAR", "label": "Driving"},
        {"value": "WALK", "label": "Walking"},
        {"value": "BIKE", "label": "Cycling"},
    ],
    **{
        (dev_id, "start_route_with_queries", "transport_mode"): [
            {"value": "car", "label": "Driving"},
            {"value": "bike", "label": "Cycling"},
            {"value": "foot", "label": "Walking"},
        ]
        for dev_id in ("device_location", "ios_device_location")
    },
    ("telegram", "create_group", "auto_delete"): [
        {"value": "1", "label": "Option 1 (24 hours)"},
        {"value": "2", "label": "Option 2 (1 week)"},
        {"value": "3", "label": "Option 3 (1 month)"},
    ],
    ("ios_messages", "send_live_location", "duration"): [
        {"value": "ONE_HOUR", "label": "1 hour"},
        {"value": "END_OF_DAY", "label": "Until end of day"},
        {"value": "INDEFINITELY", "label": "Indefinitely"},
    ],
    ("ios_messages", "react_to_message", "reaction"): [
        {"value": "HEART", "label": "Heart"},
        {"value": "THUMBS_UP", "label": "Thumbs up"},
        {"value": "THUMBS_DOWN", "label": "Thumbs down"},
        {"value": "HAHA", "label": "Haha"},
        {"value": "EMPHASIZE", "label": "Emphasize"},
        {"value": "QUESTION", "label": "Question"},
    ],
    ("ios_whatsapp", "set_about", "duration"): [
        {"value": "1 hour", "label": "1 hour"},
        {"value": "8 hours", "label": "8 hours"},
        {"value": "1 day", "label": "1 day"},
        {"value": "2 days", "label": "2 days"},
        {"value": "1 week", "label": "1 week"},
    ],
}

# How a source default is worded when the raw default is not the user-facing text.
CURATED_PARAM_DEFAULT_DISPLAY: dict[tuple[str, str, str], str] = {
    ("google_maps", "get_directions", "transport_type"): "Driving",
    ("google_maps", "start_navigation", "transport_type"): "Driving",
    ("google_maps", "start_route", "transport_type"): "Driving",
    ("ios_apple_maps", "get_directions", "transport_type"): "Driving",
    ("ios_apple_maps", "start_navigation", "transport_type"): "Driving",
    ("ios_apple_maps", "start_route", "transport_type"): "Driving",
    ("ios_messages", "send_live_location", "duration"): "1 hour",
    ("google_camera", "take_picture", "front_camera"): "Keep current camera",
    ("google_camera", "record_video", "front_camera"): "Keep current camera",
}

# Display names that the generic field label gets wrong for a specific contract.
CURATED_PARAM_DISPLAY: dict[tuple[str, str, str], str] = {
    ("gmail", "compose_draft", "subject"): "New subject",
    ("gmail", "compose_draft", "body"): "Email body",
    ("gmail", "open_draft", "subject"): "Draft subject",
    ("gmail", "edit_draft", "subject"): "Current draft subject",
    ("gmail", "edit_draft", "body"): "Email body",
    ("gmail", "edit_draft", "new_subject"): "New draft subject",
    ("gmail", "save_draft", "subject"): "Draft subject",
    ("gmail", "attach_file", "subject"): "Draft subject",
    ("gmail", "attach_file", "filename"): "Downloads file",
    ("gmail", "inspect_draft_attachments", "subject"): "Draft subject",
    ("gmail", "search_messages", "subject"): "Message subject",
    ("gmail", "search_messages", "mailbox"): "Mailbox scope",
    ("gmail", "open_message", "subject"): "Message subject",
    ("gmail", "open_message", "mailbox"): "Mailbox scope",
    ("gmail", "get_message_details", "subject"): "Message subject",
    ("gmail", "get_message_details", "mailbox"): "Mailbox scope",
    ("gmail", "find_message", "subject"): "Message subject",
    ("gmail", "find_message", "mailbox"): "Mailbox scope",
    ("gmail", "send_email", "subject"): "Draft subject",
    ("gmail", "reply_to_message", "subject"): "Sent subject",
    ("gmail", "reply_to_message", "body"): "Reply text",
    ("gmail", "search_experiment", "run_marker"): "Experiment marker",
    ("gmail", "open_mailbox", "mailbox"): "Mailbox name",
    ("google_maps", "search_place", "query"): "Place to search",
    ("google_maps", "search_place", "search_string"): "Place to search",
    ("google_maps", "get_directions", "search_string"): "Destination",
    ("google_maps", "get_directions", "transport_type"): "Transport mode",
    ("google_maps", "start_navigation", "search_string"): "Destination",
    ("google_maps", "start_navigation", "transport_type"): "Transport mode",
    ("google_maps", "start_navigation", "time_to_wait"): "Wait time",
    ("google_maps", "start_route", "from_query"): "From location",
    ("google_maps", "start_route", "to_query"): "To location",
    ("google_maps", "start_route", "speed"): "Speed",
    ("google_maps", "start_route", "transport_type"): "Transport mode",
    ("open_camera", "take_picture", "zoom_amount"): "Zoom",
    ("open_camera", "take_video", "zoom_amount"): "Zoom",
    ("ios_apple_maps", "search_place", "search_string"): "Place to search",
    ("ios_apple_maps", "get_directions", "search_string"): "Destination",
    ("ios_apple_maps", "get_directions", "transport_type"): "Transport mode",
    ("ios_apple_maps", "start_navigation", "search_string"): "Destination",
    ("ios_apple_maps", "start_navigation", "transport_type"): "Transport mode",
    ("ios_apple_maps", "start_route", "from_query"): "From location",
    ("ios_apple_maps", "start_route", "to_query"): "To location",
    ("ios_apple_maps", "start_route", "speed"): "Speed",
    ("ios_apple_maps", "start_route", "transport_type"): "Transport mode",
}

CURATED_PARAM_HELP: dict[tuple[str, str, str], str] = {
    ("gmail", "compose_draft", "subject"): "New experiment subject matching PUMA-GTD-GMAIL-…-###. This starts a blank composer.",
    ("gmail", "compose_draft", "body"): "Synthetic body. Gmail requires it to begin with the subject and a space.",
    ("gmail", "send_email", "subject"): "Subject of a draft that already exists. The action opens that draft, addresses it to the signed-in account, and taps Send once.",
    ("gmail", "open_draft", "subject"): "Subject of the draft to find and open. It does not create a draft.",
    ("gmail", "edit_draft", "subject"): "Subject of the draft already stored. The body must still begin with the resulting subject.",
    ("gmail", "edit_draft", "body"): "Replacement body. It must begin with the resulting subject and a space.",
    ("gmail", "edit_draft", "new_subject"): "Optional replacement subject in the same experiment. Leave empty to keep the current subject.",
    ("gmail", "save_draft", "subject"): "Subject of the draft open in the composer. Save leaves that composer through Navigate up.",
    ("gmail", "attach_file", "subject"): "Subject of the open controlled draft the file is attached to.",
    ("gmail", "attach_file", "filename"): "PUMA-GTD-GMAIL file already in Android Downloads. This does not pick an arbitrary attachment.",
    ("gmail", "reply_to_message", "subject"): "Subject of the sent self-addressed message being replied to.",
    ("gmail", "reply_to_message", "body"): "Reply text. It must start with the original subject, then a different sequence marker from the same experiment.",
    ("gmail", "search_experiment", "run_marker"): "PUMA-GTD-GMAIL run prefix, without the three-digit sequence suffix.",
    ("firefox", "open_tab", "private"): "Off opens a normal blank tab. On opens a private blank tab.",
    ("firefox", "inspect_tabs", "private"): "Off reads normal tabs. On reads private tabs.",
    ("firefox", "switch_tab", "private"): "Off switches among normal tabs. On switches among private tabs.",
    ("firefox", "close_tab", "private"): "Off closes a normal tab. On closes a private tab.",
    ("google_maps", "search_place", "query"): "Place name, address, or coordinate text to look up in Google Maps.",
    ("google_maps", "search_place", "search_string"): "Place name, address, or coordinate text to look up in Google Maps.",
    ("google_maps", "get_directions", "search_string"): "Place to get directions to. Google Maps looks this text up and then shows the directions for the chosen transport mode.",
    ("google_maps", "get_directions", "transport_type"): "How the route is travelled. Driving is the source default; Cycling asks for a bicycle route.",
    ("google_maps", "start_navigation", "search_string"): "Place to navigate to. Google Maps looks this text up and then starts turn-by-turn navigation to the match.",
    ("google_maps", "start_navigation", "transport_type"): "How the route is travelled. Driving is the source default; Cycling asks for a bicycle route.",
    ("google_maps", "start_navigation", "time_to_wait"): "Optional wait in seconds. The source default is 10 seconds.",
    ("google_maps", "start_route", "from_query"): "Starting place of the route, given as a place name, address, or other place text.",
    ("google_maps", "start_route", "to_query"): "Destination place of the route, given as a place name, address, or other place text.",
    ("google_maps", "start_route", "speed"): "Travel speed in km/h for the simulated route. 0 km/h pauses at the starting location.",
    ("google_maps", "start_route", "transport_type"): "How the route is travelled. Driving is the source default; Cycling asks for a bicycle route.",
    ("open_camera", "take_picture", "zoom_amount"): "Normalised fraction (0.0 to 1.0) along Open Camera's zoom control bar; 0.5 is halfway through the bar, not 2x optical magnification.",
    ("open_camera", "take_video", "zoom_amount"): "Normalised fraction (0.0 to 1.0) along Open Camera's zoom control bar; 0.5 is halfway through the bar, not 2x optical magnification.",
    ("google_camera", "take_picture", "front_camera"): "Leave unset (or null) to keep the currently selected camera; set true for the front camera or false for the rear camera.",
    ("google_camera", "record_video", "front_camera"): "Leave unset (or null) to keep the currently selected camera; set true for the front camera or false for the rear camera.",
    ("ios_apple_maps", "start_route", "speed"): "Whole-number travel speed in km/h for the simulated route. 0 km/h pauses at the starting location.",
    ("ios_apple_maps", "start_route", "transport_type"): "CAR, WALK, or BIKE only. Public transit (TRANSIT) cannot be simulated (apple_maps.py:185 ROUTE_TRANSPORT_MODES).",
    ("ios_reminders", "add_reminder", "due_time"): "Only applies when a due date is set. Off creates a date-only reminder.",
    ("telegram", "create_group", "auto_delete"): "1-based auto-delete timer option: 1 (24 hours), 2 (1 week), or 3 (1 month). Values outside {1, 2, 3} are rejected.",
    ("telegram", "send_live_location", "duration_option"): 'Choose a 1-based UI option index (e.g. 1) or a visible UI label string (e.g. "15 min", "1 hour").',
    ("telegram", "send_media_from_gallery", "media_index"): "1-based gallery thumbnail index (e.g. 1) or a non-empty JSON list of indices (e.g. [1, 2]).",
    ("telegram", "send_media_from_gallery", "folder"): "Optional folder index (integer >= 1, preferred) or folder name string (falls back to unreliable OCR upstream).",
    **{
        (dev_id, act_id, pname): help_txt
        for dev_id in ("device_location", "ios_device_location")
        for act_id, pname, help_txt in (
            ("set_location", "latitude", "Simulated latitude in decimal degrees (-90 to 90)."),
            ("set_location", "longitude", "Simulated longitude in decimal degrees (-180 to 180)."),
            ("set_location", "altitude", "Optional simulated altitude in metres. Leave unset or null to omit."),
            ("set_location", "speed", "Optional simulated speed in km/h (>= 0). Leave unset or null to omit."),
            ("start_route_with_points", "points", 'JSON array of at least 2 waypoints: {"latitude": lat, "longitude": lon, "altitude"?: m} or [lat, lon] / [lat, lon, alt].'),
            ("start_route_with_points", "speed", "Average travel speed in km/h. 0 km/h pauses at the starting location."),
            ("start_route_with_points", "variance_absolute", "Optional speed variation in ± km/h around speed (>= 0). Overrides variance_relative when non-zero."),
            ("start_route_with_points", "variance_relative", "Optional proportional speed variation ratio from 0.0 to 1.0 (e.g. 0.05 = ±5%)."),
            ("start_route_with_gpx", "gpx_file", "Path to a local .gpx track file defining the simulated route."),
            ("start_route_with_gpx", "speed", "Average travel speed in km/h. 0 km/h pauses at the starting location."),
            ("start_route_with_gpx", "variance_absolute", "Optional speed variation in ± km/h around speed (>= 0)."),
            ("start_route_with_gpx", "variance_relative", "Optional proportional speed variation ratio from 0.0 to 1.0 (e.g. 0.05 = ±5%)."),
            ("start_route_with_queries", "from_query", "Starting place text geocoded online via OpenStreetMap Nominatim."),
            ("start_route_with_queries", "to_query", "Destination place text geocoded online via OpenStreetMap Nominatim."),
            ("start_route_with_queries", "transport_mode", "OSRM routing profile: car, bike, or foot."),
            ("start_route_with_queries", "speed", "Average travel speed in km/h. 0 km/h pauses at the starting location."),
            ("start_route_with_queries", "variance_absolute", "Optional speed variation in ± km/h around speed (>= 0)."),
            ("start_route_with_queries", "variance_relative", "Optional proportional speed variation ratio from 0.0 to 1.0 (e.g. 0.05 = ±5%)."),
            ("update_route_speed", "speed", "New average speed in km/h. 0 km/h pauses at the current simulated position."),
            ("update_route_speed", "variance_absolute", "Optional speed variation in ± km/h around speed (>= 0)."),
            ("update_route_speed", "variance_relative", "Optional proportional speed variation ratio from 0.0 to 1.0 (e.g. 0.05 = ±5%)."),
            ("wait_until_route_finished", "timeout", "Optional maximum wait time in seconds (must be > 0). Leave unset to wait until the route finishes."),
            ("stop_route", "reset_location", "When true (default), calls reset_location() after stopping the route. When false, holds the last simulated location."),
        )
    },
}

CURATED_PARAM_PLACEMENT: dict[tuple[str, str, str], str] = {
    ("ios_reminders", "add_reminder", "due_time"): "advanced",
    **{
        (dev_id, act_id, pname): "advanced"
        for dev_id in ("device_location", "ios_device_location")
        for act_id, pname in (
            ("set_location", "altitude"),
            ("set_location", "speed"),
            ("start_route_with_points", "variance_absolute"),
            ("start_route_with_points", "variance_relative"),
            ("start_route_with_gpx", "variance_absolute"),
            ("start_route_with_gpx", "variance_relative"),
            ("start_route_with_queries", "variance_absolute"),
            ("start_route_with_queries", "variance_relative"),
            ("update_route_speed", "variance_absolute"),
            ("update_route_speed", "variance_relative"),
        )
    },
}

CURATED_ACTION_LABELS = {
    ("gmail", "send_email"): "Send existing draft",
    ("gmail", "search_experiment"): "Search by experiment marker",
    ("firefox", "is_page_title"): "Check page title",
}

CURATED_ACTION_SUMMARIES = {
    ("gmail", "send_email"): "Opens the existing draft with this subject, addresses it to the signed-in account, and taps Send at most once. It does not compose a new message or accept a recipient.",
    ("gmail", "search_experiment"): "Reads visible Gmail subjects for one experiment marker. The marker is the PUMA-GTD-GMAIL run prefix, without the sequence number.",
    ("firefox", "is_page_title"): "Checks the title of the page already open in Firefox. It does not navigate.",
    ("firefox", "visit_url"): "Opens the URL in Firefox's normal browsing surface.",
    ("firefox", "visit_url_private"): "Opens the URL in Firefox's private browsing surface.",
    ("firefox", "search"): "Submits the query to Firefox's current default search engine.",
    ("firefox", "download_pdf"): "Opens a PDF in Firefox's viewer and requests a download. The method does not return a completed file.",
    ("google_chrome", "visit_url"): "Opens the URL in the tab already loaded in Chrome. It does not create a tab.",
    ("google_chrome", "delete_bookmark"): "Deletes the bookmark of the page in the current Chrome tab. It does not take a bookmark URL.",
    ("google_chrome", "bookmark_page"): "Bookmarks the page in the current Chrome tab.",
    ("opera", "visit_url"): "Opens the URL in the tab already loaded in Opera. It does not create a tab.",
    ("opera", "close_tab"): "Closes the normal tab with this title. When the title is empty, Opera closes the first visible tab.",
    ("duckduckgo", "open_tab"): "Opens a regular DuckDuckGo tab and reuses an already blank tab when the app allows it. The method returns to the browser. The catalogue end state recorded from the last go_to_state call is the menu.",
    ("duckduckgo", "add_bookmark"): "Saves the page already open in DuckDuckGo and checks the saved acknowledgement.",
    ("open_camera", "take_picture"): "Presses the Open Camera shutter. The method does not return a saved file path.",
    ("open_camera", "take_video"): "Records in Open Camera for the given duration. The method does not return a saved file path.",
    ("google_camera", "take_picture"): "Presses the Google Camera shutter. The method does not return a saved file path.",
    ("google_camera", "record_video"): "Records in Google Camera for the given duration. The method does not return a saved file path.",
    ("whatsapp", "start_video_call"): "Starts a WhatsApp video call to the named contact.",
    ("whatsapp", "start_voice_call"): "Starts a WhatsApp voice call to the named contact.",
    ("whatsapp", "is_message_marked_sent"): "Checks the sent mark for the given text in the current conversation. A sent mark is not a delivery or read receipt.",
    ("whatsapp", "is_message_marked_delivered"): "Checks the delivered mark for the given text in the current conversation.",
    ("whatsapp", "is_message_marked_read"): "Checks the read mark for the given text in the current conversation.",
    ("telegram", "send_media_from_gallery"): "Sends one or more pictures or videos from the gallery. An optional caption, folder, and conversation can be set. This action does not record a voice message.",
    ("google_maps", "search_place"): "Looks up a place in Google Maps and shows the matching result. It does not plan a route or start navigation.",
    ("google_maps", "get_directions"): "Looks up a place in Google Maps and shows the directions to it for the chosen transport mode. It does not start turn-by-turn navigation.",
    ("google_maps", "start_navigation"): "Looks up a place in Google Maps and starts turn-by-turn navigation to it for the chosen transport mode. It waits the given number of seconds before returning.",
    ("google_maps", "start_route"): "Starts a simulated route in Google Maps from the starting place to the destination and moves along it at the given speed in km/h. 0 km/h pauses at the starting location.",
    ("ios_apple_maps", "start_route"): "Starts a simulated route in Apple Maps from the starting place to the destination and moves along it at a whole-number speed in km/h. 0 km/h pauses at the starting location. TRANSIT is not supported.",
    ("ios_apple_maps", "stop_route"): "Stops the active simulated route, ends Apple Maps navigation if active, and resets the simulated device location.",
    ("ios_apple_maps", "end_navigation"): "Ends turn-by-turn navigation in Apple Maps if it is currently active.",
    ("ios_app_store", "uninstall_app"): "Removes the app with the given bundle ID via Appium without opening its App Store page.",
    ("ios_whatsapp", "group_exists"): "Checks whether the named WhatsApp group exists and includes all expected members.",
    ("ios_whatsapp", "in_connected_call"): "Checks whether an active voice or video call is currently connected.",
    ("ios_whatsapp", "answer_call"): "Accepts an incoming WhatsApp call from the iOS incoming-call screen.",
    ("ios_whatsapp", "decline_call"): "Declines an incoming WhatsApp call from the iOS incoming-call screen.",
    **{
        (dev_id, act_id): summary
        for dev_id in ("device_location", "ios_device_location")
        for act_id, summary in (
            ("set_location", "Spoofs the device GPS coordinates (and optional altitude and speed). Simulated location is never physical travel."),
            ("reset_location", "Stops spoofing location so the device reports its real GPS position again (Android emulators retain the last spoofed position)."),
            ("start_route_with_points", "Starts a background simulated route moving through explicit latitude/longitude waypoints at the given speed in km/h. 0 km/h pauses at the starting location."),
            ("start_route_with_gpx", "Starts a background simulated route following track points from a local .gpx file at the given speed in km/h. 0 km/h pauses at the starting location."),
            ("start_route_with_queries", "Plans a route online via OpenStreetMap Nominatim and OSRM and simulates movement along it at the given speed in km/h. 0 km/h pauses at the starting location."),
            ("update_route_speed", "Changes the speed (and optional variance) of the currently running simulated route. 0 km/h pauses in place."),
            ("is_route_finished", "Returns true when no simulated route is currently running (finished, stopped, or never started)."),
            ("wait_until_route_finished", "Waits until the active simulated route finishes or the optional timeout expires."),
            ("stop_route", "Stops the active simulated route and optionally resets the device location."),
        )
    },
}

_ANDROID_LOC_LIMITS = [
    "Simulated location is not physical travel and is intended strictly for controlled forensic testing.",
    "Requires Appium Settings (io.appium.settings) configured as the mock location app on Android.",
]
_IOS_LOC_LIMITS = [
    "Simulated location is not physical travel and is intended strictly for controlled forensic testing.",
    "iOS physical vs simulator location spoofing requires macOS/Xcode verification before relying on device behaviour.",
]
_OSM_ROUTE_LIMIT = "Plans routes online via OpenStreetMap Nominatim and FOSSGIS OSRM (routing.openstreetmap.de); paths may differ from native map apps."

CURATED_ACTION_LIMITATIONS: dict[tuple[str, str], list[str]] = {
    ("google_maps", "get_directions"): ["Uses the device's current GPS position (real or simulated) as the origin.", "Requires English device language."],
    ("google_maps", "start_navigation"): ["Uses the device's current GPS position (real or simulated) as the origin.", "Requires English device language."],
    ("google_maps", "start_route"): [
        _OSM_ROUTE_LIMIT,
        "0 km/h pauses at the starting location; TransportType supports CAR and BIKE only (no TRANSIT).",
        *_ANDROID_LOC_LIMITS,
    ],
    ("google_maps", "stop_route"): ["On Android emulators, reset_location() leaves the last spoofed coordinates active.", *_ANDROID_LOC_LIMITS],
    ("ios_apple_maps", "search_place"): [
        "Category searches select the first SearchCell result (apple_maps/locators.py).",
        "Requires English device language.",
    ],
    ("ios_apple_maps", "get_directions"): [
        "Uses the device's current GPS position (real or simulated) as the origin.",
        "Category searches select the first SearchCell result (apple_maps/locators.py).",
        "Requires English device language.",
    ],
    ("ios_apple_maps", "start_navigation"): [
        "Uses the device's current GPS position (real or simulated) as the origin.",
        "Turn-by-turn navigation requires a physical iOS device (unavailable on iOS simulators).",
        "Requires English device language.",
    ],
    ("ios_apple_maps", "start_route"): [
        _OSM_ROUTE_LIMIT,
        "TRANSIT cannot be simulated (apple_maps.py:185 ROUTE_TRANSPORT_MODES); speed must be a whole number (int), and 0 km/h pauses at the starting location.",
        "On iOS simulators, turn-by-turn navigation is unavailable and Apple Maps shows directions only.",
        "Requires English device language.",
        *_IOS_LOC_LIMITS,
    ],
    ("ios_apple_maps", "stop_route"): ["Calls mobile: resetSimulatedLocation and ends navigation if active.", *_IOS_LOC_LIMITS],
    ("ios_apple_maps", "end_navigation"): ["Turn-by-turn navigation requires a physical iOS device."],
    ("ios_app_store", "uninstall_app"): ["Simulators have no App Store; removes the app via Appium mobile: removeApp."],
    ("ios_whatsapp", "group_exists"): ["WhatsApp requires a physical iPhone with English device language (cannot run on simulators)."],
    ("ios_whatsapp", "in_connected_call"): ["WhatsApp requires a physical iPhone with English device language (cannot run on simulators)."],
    ("ios_whatsapp", "answer_call"): ["WhatsApp requires a physical iPhone; answers via the iOS system incoming-call screen."],
    ("ios_whatsapp", "decline_call"): ["WhatsApp requires a physical iPhone; declines via the iOS system incoming-call screen."],
    ("telegram", "send_media_from_gallery"): ["Passing a string folder name falls back to OCR, which upstream warns is unreliable; prefer a 1-based integer folder index."],
    ("telegram", "create_group"): ["auto_delete only accepts 1-based options 1 (24 hours), 2 (1 week), or 3 (1 month)."],
    ("settings", "set_brightness"): ["Targets Google Pixel Android 16 Settings layout; English device language required."],
    ("settings", "set_screen_timeout"): ["Targets Google Pixel Android 16 Settings layout; English device language required."],
    ("device_location", "set_location"): list(_ANDROID_LOC_LIMITS),
    ("device_location", "reset_location"): ["Stops io.appium.settings/.LocationService; Android emulators retain the last spoofed coordinates.", *_ANDROID_LOC_LIMITS],
    ("device_location", "start_route_with_points"): ["0 km/h pauses at the starting location. Only one simulated route may run per device at a time.", *_ANDROID_LOC_LIMITS],
    ("device_location", "start_route_with_gpx"): ["0 km/h pauses at the starting location. Only one simulated route may run per device at a time.", *_ANDROID_LOC_LIMITS],
    ("device_location", "start_route_with_queries"): [_OSM_ROUTE_LIMIT, "0 km/h pauses at the starting location. Only one simulated route may run per device at a time.", *_ANDROID_LOC_LIMITS],
    ("device_location", "update_route_speed"): ["0 km/h pauses at the current simulated position. Raises RuntimeError if no route is running.", *_ANDROID_LOC_LIMITS],
    ("device_location", "is_route_finished"): list(_ANDROID_LOC_LIMITS),
    ("device_location", "wait_until_route_finished"): list(_ANDROID_LOC_LIMITS),
    ("device_location", "stop_route"): ["On Android emulators, reset_location=True leaves the last spoofed coordinates active.", *_ANDROID_LOC_LIMITS],
    ("ios_device_location", "set_location"): list(_IOS_LOC_LIMITS),
    ("ios_device_location", "reset_location"): ["Calls mobile: resetSimulatedLocation.", *_IOS_LOC_LIMITS],
    ("ios_device_location", "start_route_with_points"): ["0 km/h pauses at the starting location. Only one simulated route may run per device at a time.", *_IOS_LOC_LIMITS],
    ("ios_device_location", "start_route_with_gpx"): ["0 km/h pauses at the starting location. Only one simulated route may run per device at a time.", *_IOS_LOC_LIMITS],
    ("ios_device_location", "start_route_with_queries"): [_OSM_ROUTE_LIMIT, "0 km/h pauses at the starting location. Only one simulated route may run per device at a time.", *_IOS_LOC_LIMITS],
    ("ios_device_location", "update_route_speed"): ["0 km/h pauses at the current simulated position. Raises RuntimeError if no route is running.", *_IOS_LOC_LIMITS],
    ("ios_device_location", "is_route_finished"): list(_IOS_LOC_LIMITS),
    ("ios_device_location", "wait_until_route_finished"): list(_IOS_LOC_LIMITS),
    ("ios_device_location", "stop_route"): ["Calls mobile: resetSimulatedLocation when reset_location is true.", *_IOS_LOC_LIMITS],
}

CURATED_SEARCH_ALIASES: dict[tuple[str, str], list[str]] = {
    ("open_camera", "take_picture"): ["zoom", "photo", "camera", "shutter", "front camera", "rear camera", "take_picture"],
    ("open_camera", "take_video"): ["zoom", "video", "record", "camera", "take_video"],
    ("google_camera", "take_picture"): ["photo", "camera", "shutter", "front camera", "rear camera", "current camera", "take_picture"],
    ("google_camera", "record_video"): ["video", "record", "camera", "duration", "front camera", "record_video"],
    ("google_maps", "start_route"): ["drive", "route", "simulate", "GPS", "spoof", "mock location", "OSRM", "start_route"],
    ("google_maps", "stop_route"): ["stop route", "reset GPS", "stop simulation", "stop_route"],
    ("google_maps", "start_navigation"): ["navigate", "turn by turn", "directions", "start_navigation"],
    ("google_maps", "end_navigation"): ["stop navigation", "exit navigation", "end_navigation"],
    ("ios_apple_maps", "start_route"): ["drive", "walk", "bike", "route", "simulate", "GPS", "spoof", "OSRM", "start_route"],
    ("ios_apple_maps", "stop_route"): ["stop route", "reset GPS", "stop simulation", "stop_route"],
    ("ios_apple_maps", "end_navigation"): ["stop navigation", "exit navigation", "end_navigation"],
    ("ios_app_store", "uninstall_app"): ["uninstall", "remove app", "delete app", "bundle_id", "uninstall_app"],
    ("ios_whatsapp", "group_exists"): ["verify group", "check group", "members", "group_exists"],
    ("ios_whatsapp", "in_connected_call"): ["call connected", "verify call", "active call", "in_connected_call"],
    ("ios_whatsapp", "answer_call"): ["accept call", "pick up call", "incoming call", "answer_call"],
    ("ios_whatsapp", "decline_call"): ["reject call", "hang up incoming", "incoming call", "decline_call"],
    ("telegram", "create_group"): ["group", "auto_delete", "disappearing messages", "create_group"],
    ("telegram", "send_live_location"): ["live location", "GPS", "share location", "send_live_location"],
    ("telegram", "send_media_from_gallery"): ["gallery", "photo", "video", "media_index", "folder", "send_media_from_gallery"],
    ("snapchat", "send_snap"): ["snap", "my story", "public story", "recipients", "send_snap"],
    **{
        (dev_id, act_id): aliases
        for dev_id in ("device_location", "ios_device_location")
        for act_id, aliases in (
            ("set_location", ["GPS", "spoof", "mock location", "simulate", "coordinates", "latitude", "longitude", "set_location"]),
            ("reset_location", ["GPS", "reset location", "stop spoof", "real location", "reset_location"]),
            ("start_route_with_points", ["route", "waypoints", "simulate", "drive", "GPS", "coordinates", "start_route_with_points"]),
            ("start_route_with_gpx", ["GPX", "track", "route", "simulate", "drive", "GPS", "start_route_with_gpx"]),
            ("start_route_with_queries", ["route", "simulate", "drive", "walk", "bike", "GPS", "OSRM", "Nominatim", "start_route_with_queries"]),
            ("update_route_speed", ["speed", "pause", "resume", "route", "km/h", "variance", "update_route_speed"]),
            ("is_route_finished", ["route done", "verify route", "finished", "check route", "is_route_finished"]),
            ("wait_until_route_finished", ["wait route", "block until arrival", "timeout", "wait_until_route_finished"]),
            ("stop_route", ["stop route", "reset GPS", "cancel route", "stop_route"]),
        )
    },
}

def _follow_on(app_id: str, action_id: str, label: str, reason: str) -> dict[str, str]:
    return {"app_id": app_id, "action_id": action_id, "label": label, "reason": reason}

CURATED_FOLLOW_ON_ACTIONS: dict[tuple[str, str], list[dict[str, str]]] = {
    ("google_maps", "start_route"): [
        _follow_on("device_location", "update_route_speed", "Update route speed", "Adjust speed or pause (0 km/h) along the active route."),
        _follow_on("device_location", "is_route_finished", "Is route finished", "Check whether the simulated route has reached its destination."),
        _follow_on("device_location", "wait_until_route_finished", "Wait until route finished", "Wait until the simulated route completes."),
        _follow_on("google_maps", "stop_route", "Stop route", "Stop the simulated route, exit navigation, and reset GPS."),
    ],
    ("ios_apple_maps", "start_route"): [
        _follow_on("ios_device_location", "update_route_speed", "Update route speed", "Adjust speed or pause (0 km/h) along the active route."),
        _follow_on("ios_device_location", "is_route_finished", "Is route finished", "Check whether the simulated route has reached its destination."),
        _follow_on("ios_device_location", "wait_until_route_finished", "Wait until route finished", "Wait until the simulated route completes."),
        _follow_on("ios_apple_maps", "stop_route", "Stop route", "Stop the simulated route, end Apple Maps navigation, and reset GPS."),
    ],
    **{
        (dev_id, start_act): [
            _follow_on(dev_id, "update_route_speed", "Update route speed", "Adjust speed or pause (0 km/h) while travelling the route."),
            _follow_on(dev_id, "is_route_finished", "Is route finished", "Check whether the simulated route has finished."),
            _follow_on(dev_id, "wait_until_route_finished", "Wait until route finished", "Wait until the route reaches its final waypoint."),
            _follow_on(dev_id, "stop_route", "Stop route", "Stop the route and optionally reset simulated location."),
        ]
        for dev_id in ("device_location", "ios_device_location")
        for start_act in ("start_route_with_points", "start_route_with_gpx", "start_route_with_queries")
    },
    ("device_location", "set_location"): [
        _follow_on("device_location", "reset_location", "Reset location", "Stop spoofing GPS coordinates after the test steps complete."),
    ],
    ("ios_device_location", "set_location"): [
        _follow_on("ios_device_location", "reset_location", "Reset location", "Stop spoofing simulated GPS coordinates."),
    ],
    ("google_maps", "start_navigation"): [
        _follow_on("google_maps", "end_navigation", "End navigation", "Exit turn-by-turn navigation when finished."),
    ],
    ("ios_apple_maps", "start_navigation"): [
        _follow_on("ios_apple_maps", "end_navigation", "End navigation", "Exit turn-by-turn navigation when finished."),
    ],
    ("whatsapp", "start_voice_call"): [
        _follow_on("whatsapp", "in_connected_call", "In connected call", "Verify the voice call connected."),
        _follow_on("whatsapp", "end_voice_call", "End voice call", "Hang up the voice call."),
    ],
    ("whatsapp", "start_video_call"): [
        _follow_on("whatsapp", "in_connected_call", "In connected call", "Verify the video call connected."),
        _follow_on("whatsapp", "end_video_call", "End video call", "Hang up the video call."),
    ],
    ("ios_whatsapp", "start_voice_call"): [
        _follow_on("ios_whatsapp", "in_connected_call", "In connected call", "Verify the voice call connected."),
        _follow_on("ios_whatsapp", "end_voice_call", "End voice call", "Hang up the voice call."),
    ],
    ("ios_whatsapp", "start_video_call"): [
        _follow_on("ios_whatsapp", "in_connected_call", "In connected call", "Verify the video call connected."),
        _follow_on("ios_whatsapp", "end_video_call", "End video call", "Hang up the video call."),
    ],
    ("telegram", "start_call"): [
        _follow_on("telegram", "mute_mic", "Mute mic", "Mute or unmute the microphone during the call."),
        _follow_on("telegram", "end_call", "End call", "End the active Telegram call."),
    ],
    ("whatsapp", "send_live_location"): [
        _follow_on("whatsapp", "stop_live_location", "Stop live location", "Stop live location sharing in the chat."),
    ],
    ("telegram", "send_live_location"): [
        _follow_on("telegram", "stop_live_location_sharing", "Stop live location sharing", "Stop live location sharing in the chat."),
    ],
    ("ios_messages", "send_live_location"): [
        _follow_on("ios_messages", "stop_live_location", "Stop live location", "Stop sharing live location in the conversation."),
    ],
}

_RECIPIENT_WORDS = {
    "recipient", "recipients", "conversation", "person", "contact", "username", "peer", "chat",
}
_NAMED_WORDS = {"file", "filename", "name", "title", "folder"}
_FOR_WORDS = {"query", "terms", "address", "marker", "package", "ssid"}


def role_phrase(label: str, display_name: str, field_name: str = "") -> str:
    """Words placed before an inline value so the value's role is visible after it is filled."""
    disp = (display_name or "").strip()
    label_words = set(re.findall(r"[a-z0-9]+", (label or "").lower()))
    disp_words = [w for w in re.findall(r"[a-z0-9]+", disp.lower()) if w not in {"a", "an", "the", "of"}]
    last = disp_words[-1] if disp_words else ""
    if last and last in label_words:
        return ""
    if disp and disp.lower() in (label or "").lower():
        return ""
    if field_name in RECIPIENT_PARAMS or last in _RECIPIENT_WORDS:
        if label_words.intersection({"with", "to", "for"}):
            return ""
        return "with"
    if field_name in {"query", "address", "package_name", "run_marker", "ssid"} or last in _FOR_WORDS:
        if "for" in label_words:
            return ""
        return "for"
    if field_name in {"name", "filename", "title", "new_name", "folder_name"} or last in _NAMED_WORDS:
        if any(w in label_words for w in disp_words if w not in _NAMED_WORDS):
            return ""
        if label_words.intersection({"named", "titled", "title"}):
            return ""
        return "named"
    if not disp:
        return ""
    lowered = disp[0].lower() + disp[1:]
    return f"with {lowered}"


CURATED_OUTPUT_LABELS = {
    ("tiktok", "get_current_video_metadata"): "Current video metadata",
    ("tiktok", "scroll_to_next_video"): "Watched videos metadata",
    ("tiktok", "watch_video"): "Watched video metadata",
    ("tiktok", "read_comments"): "Visible comments snapshot",
    ("tiktok", "search_videos"): "Video search results",
    ("tiktok", "search_users"): "User search results",
    ("tiktok", "open_first_search_video"): "Opened video metadata",
    ("tiktok", "get_profile_summary"): "Account profile summary",
    ("firefox", "visit_url"): "Displayed URL",
    ("firefox", "visit_url_private"): "Displayed private URL",
    ("firefox", "search"): "Displayed search URL or query",
    ("duckduckgo", "visit_url"): "Displayed URL",
    ("duckduckgo", "get_current_url"): "Current URL",
    ("duckduckgo", "search"): "Displayed search query or URL",
    ("files_by_google", "create_folder"): "Created folder path",
    ("files_by_google", "list_files"): "Visible file names",
    ("files_by_google", "get_file_info"): "Selected file details",
    ("files_by_google", "search_file"): "Matched file name",
    ("discord", "send_message"): "Sent message record",
    ("discord", "inspect_account"): "Verified account metadata",
    ("discord", "get_messages"): "Visible message history",
    ("google_maps", "search"): "Resolved map result",
    ("google_maps", "calculate_route"): "Calculated route details",
    ("gmail", "compose_draft"): "Draft metadata",
    ("ios_calendar", "get_event_details"): "Event details",
    ("ios_contacts", "get_contact_details"): "Contact details",
    ("ios_reminders", "get_reminder_details"): "Reminder details",
    ("ios_messages", "get_messages"): "Visible message history",
    ("ios_messages", "is_message_marked_delivered"): "Message delivery status",
    ("ios_messages", "is_message_marked_not_delivered"): "Message delivery failure status",
    ("ios_messages", "is_message_marked_read"): "Message read status",
    ("ios_messages", "stop_live_location"): "Live location stopped",
    ("ios_safari", "delete_bookmark"): "Bookmark deleted",
    ("ios_whatsapp", "group_exists"): "Group existence status",
    ("ios_whatsapp", "in_connected_call"): "Connected call status",
    ("device_location", "is_route_finished"): "Route finished status",
    ("device_location", "wait_until_route_finished"): "Route completion status",
    ("ios_device_location", "is_route_finished"): "Route finished status",
    ("ios_device_location", "wait_until_route_finished"): "Route completion status",
}

KNOWN_DICT_KEYS = {
    ("tiktok", "get_current_video_metadata"): ["author", "description", "likes", "comments", "favourites", "shares", "sound"],
    ("tiktok", "watch_video"): ["author", "description", "likes", "comments", "favourites", "shares", "sound"],
    ("tiktok", "open_first_search_video"): ["author", "description", "likes", "comments", "favourites", "shares", "sound"],
}


def parse_python_docstring(doc: str | None) -> dict[str, Any]:
    """Extract clean summary, :param <name>:, and :return: text from a PUMA docstring."""
    if not doc:
        return {"summary": "", "params": {}, "return_doc": ""}
    lines = [ln.strip() for ln in doc.strip().splitlines()]
    summary_lines: list[str] = []
    params: dict[str, str] = {}
    ret_lines: list[str] = []
    cur_kind = "summary"
    cur_param = ""
    for ln in lines:
        m_param = re.match(r"^:param\s+([a-zA-Z0-9_]+):\s*(.*)$", ln)
        m_ret = re.match(r"^:return:\s*(.*)$", ln)
        if m_param:
            cur_kind = "param"
            cur_param = m_param.group(1)
            params[cur_param] = m_param.group(2).strip()
        elif m_ret:
            cur_kind = "return"
            ret_lines = [m_ret.group(1).strip()]
        elif ln.startswith(":"):
            cur_kind = "other"
        elif ln:
            if cur_kind == "summary":
                summary_lines.append(ln)
            elif cur_kind == "param" and cur_param:
                params[cur_param] = (params[cur_param] + " " + ln).strip()
            elif cur_kind == "return":
                ret_lines.append(ln)
    summary = re.sub(r"``([^`]+)``", r"\1", " ".join(summary_lines)).strip()
    clean_params = {k: re.sub(r"``([^`]+)``", r"\1", v).strip() for k, v in params.items()}
    return_doc = re.sub(r"``([^`]+)``", r"\1", " ".join(ret_lines)).strip()
    return {"summary": summary, "params": clean_params, "return_doc": return_doc}


def clean_default_display(raw_default: Any) -> str:
    """Convert raw AST-unparsed default strings into clean editable user text."""
    if raw_default is None:
        return ""
    s = str(raw_default).strip()
    if not s or s == "None":
        return ""
    if s in {"True", "False"}:
        return s.lower()
    if (s.startswith("'") and s.endswith("'")) or (s.startswith('"') and s.endswith('"')):
        return s[1:-1]
    return s


def classify_parameter(app_id: str, action_id: str, field: dict, override: dict | None = None) -> dict[str, Any]:
    """Produce complete declarative presentation metadata for one action parameter."""
    ov = override or {}
    lookup_app = "telegram" if app_id == "telegram_web" else app_id
    fname = field["name"]
    fkind = field.get("kind", "text")
    required = bool(field.get("required"))
    def_disp = ov.get("default_display")
    if def_disp is None:
        def_disp = CURATED_PARAM_DEFAULT_DISPLAY.get((lookup_app, action_id, fname))
    if def_disp is None:
        def_disp = clean_default_display(field.get("default"))

    if ov.get("category") in CATEGORIES:
        category = ov["category"]
    elif fname in EXECUTION_PARAMS:
        category = "execution"
    elif fname in SAFETY_PARAMS:
        category = "safety"
    elif fname in CONTEXTUAL_PARAMS and not required:
        category = "contextual"
    else:
        category = "behavioural"

    if required:
        placement = "primary"
    elif ov.get("placement") in PLACEMENTS:
        placement = ov["placement"]
    elif (lookup_app, action_id, fname) in CURATED_PARAM_PLACEMENT:
        placement = CURATED_PARAM_PLACEMENT[(lookup_app, action_id, fname)]
    elif category in {"execution", "evidence"}:
        placement = "advanced"
    elif fname in CONTEXTUAL_OPTIONAL_ADVANCED_PARAMS and not required:
        placement = "advanced"
    elif category == "contextual" and not required and fname in {"conversation", "chat", "mailbox"}:
        # Optional targeting parameters remain quick-access on primary when relevant, or contextual row
        placement = "primary"
    else:
        placement = "primary"

    unit = str(ov.get("unit") or CURATED_PARAM_UNITS.get((lookup_app, action_id, fname), ""))
    if not unit and fname in {"watch_seconds", "duration_seconds", "seconds"}:
        unit = "seconds"

    display_name = str(
        ov.get("display_name")
        or CURATED_PARAM_DISPLAY.get((lookup_app, action_id, fname))
        or (field.get("label") if fname == "tab_index" and field.get("minimum") == 1 else None)
        or PARAM_DISPLAY_NAMES.get(fname)
        or field.get("label")
        or fname.replace("_", " ").capitalize()
    )
    help_text = str(ov.get("help") or CURATED_PARAM_HELP.get((lookup_app, action_id, fname)) or field.get("help") or "").strip()
    if fname == "tab_index" and field.get("minimum") == 1:
        placeholder = "Tab number"
        help_text = "Enter a whole number from 1 to the number of tabs in Chrome’s tab overview."
    elif ov.get("placeholder"):
        placeholder = str(ov["placeholder"])
    elif (lookup_app, action_id, fname) in CURATED_PARAM_PLACEHOLDERS:
        placeholder = CURATED_PARAM_PLACEHOLDERS[(lookup_app, action_id, fname)]
    elif field.get("format") == "datetime":
        placeholder = "Enter ISO-8601 date/time (e.g. 2026-12-31T10:00:00)"
    elif fname == "name" and action_id in {"create_folder", "rename_folder"}:
        placeholder = "Enter folder name"
    elif fname == "destination" and app_id == "files_by_google":
        placeholder = "Enter destination folder"
    elif app_id == "gmail" and fname == "subject":
        placeholder = "PUMA-GTD-GMAIL-EXAMPLE-001"
    elif app_id == "gmail" and fname == "body":
        placeholder = "Subject, then a space, then the synthetic text"
    elif app_id == "gmail" and fname == "run_marker":
        placeholder = "PUMA-GTD-GMAIL-EXAMPLE"
    elif fname in PARAM_PLACEHOLDERS:
        placeholder = PARAM_PLACEHOLDERS[fname]
    elif fkind == "url":
        placeholder = "Enter website URL"
    elif fkind == "json":
        placeholder = 'Enter JSON value (e.g. ["item"])'
    elif fkind == "integer":
        placeholder = "Enter whole number"
    elif fkind == "number":
        placeholder = "Enter number"
    else:
        lbl_lower = display_name.lower()
        placeholder = f"Enter {lbl_lower}" + ("" if required else " (optional)")

    if ov.get("missing_placeholder"):
        missing_placeholder = str(ov["missing_placeholder"])
    elif (lookup_app, action_id, fname) in CURATED_MISSING_PLACEHOLDERS:
        missing_placeholder = CURATED_MISSING_PLACEHOLDERS[(lookup_app, action_id, fname)]
    elif field.get("format") == "datetime":
        missing_placeholder = "Enter date/time"
    elif fname in MISSING_PARAM_PLACEHOLDERS:
        missing_placeholder = MISSING_PARAM_PLACEHOLDERS[fname]
    else:
        missing_placeholder = f"Enter {display_name.lower()}"

    supported_vars = ov.get("supported_variables")
    if not isinstance(supported_vars, list):
        supported_vars = ["fixed", "scenario", "output"]
        if fkind in {"integer", "number", "text", "multiline", "url"}:
            supported_vars.append("generated")

    visible_when = ov.get("visible_when")
    if not visible_when and app_id == "snapchat" and action_id == "send_snap" and fname == "recipients":
        visible_when = {"all": [{"field": "my_story", "not_equals": "true"}, {"field": "public_story", "not_equals": "true"}]}
    if not visible_when and app_id == "ios_reminders" and action_id == "add_reminder" and fname == "due_time":
        visible_when = {"all": [{"field": "due", "not_equals": ""}]}

    picker = ov.get("picker")
    if not isinstance(picker, dict):
        picker = CURATED_PARAM_PICKERS.get((lookup_app, action_id, fname))
    group = str(ov.get("group") or ("route_matching" if app_id == "google_maps" and action_id == "calculate_route" and fname in ROUTE_MATCHING_PARAMS else ""))

    raw_choices = ov.get("choices")
    if not isinstance(raw_choices, list) or not raw_choices:
        raw_choices = CURATED_PARAM_CHOICES.get((lookup_app, action_id, fname))
    choices = [
        {"value": str(choice["value"]), "label": str(choice["label"])}
        for choice in (raw_choices or [])
        if isinstance(choice, dict) and choice.get("value") and choice.get("label")
    ]

    result = {
        "name": fname,
        "display_name": display_name,
        "placeholder": placeholder,
        "missing_placeholder": missing_placeholder,
        "category": category,
        "placement": placement,
        "priority": int(ov.get("priority", 10 if required else 20)),
        "unit": unit,
        "default_display": str(def_disp),
        "help": help_text,
        "supported_variables": supported_vars,
        "visible_when": visible_when,
        "picker": dict(picker) if isinstance(picker, dict) else None,
        "choices": choices,
        "group": group,
    }
    if field.get("widget"):
        result["widget"] = str(field["widget"])
    if field.get("step") is not None:
        result["step"] = field["step"]
    if isinstance(field.get("range_labels"), dict):
        result["range_labels"] = dict(field["range_labels"])
    if field.get("nullable"):
        result["nullable"] = True
    return result


def output_presentation(app_id: str, action_id: str, out_spec: dict, return_doc: str = "", override: dict | None = None) -> dict[str, Any]:
    """Provide human-readable verified output metadata without inventing capabilities."""
    ov = override or {}
    if not out_spec.get("has_output"):
        return {
            **out_spec,
            "label": "",
            "description": return_doc or out_spec.get("reason") or "Does not produce a reusable output.",
            "fields": [],
        }
    curated = CURATED_OUTPUT_LABELS.get((app_id, action_id), "")
    desc = str(ov.get("description") or return_doc or "").strip()
    first_clause = ""
    if desc:
        first_clause = re.split(r"(?<!\be\.g)(?<!\bi\.e)\.(?:\s|$)", desc, maxsplit=1)[0].strip()
        if len(first_clause) > 64:
            cut = first_clause[:63]
            if " " in cut:
                cut = cut.rsplit(" ", 1)[0]
            first_clause = cut.rstrip(" ,;:-") + "…"
    fallback_by_type = {
        "url": "Observed URL",
        "boolean": "Verification result",
        "integer": "Numeric value",
        "number": "Numeric measurement",
        "string": "Returned text",
        "json": "Returned structured data",
        "list": "Returned items list",
    }
    label = str(ov.get("label") or curated or first_clause or fallback_by_type.get(out_spec["type"], "Action output"))
    fields = list(ov.get("fields") or KNOWN_DICT_KEYS.get((app_id, action_id), []))
    return {
        **out_spec,
        "label": label,
        "description": desc,
        "fields": fields,
    }


def _row_text(t: str) -> dict[str, str]:
    return {"kind": "text", "text": t}


def _row_phone() -> dict[str, str]:
    return {"kind": "phone"}


def _row_field(name: str, *, unit: str = "") -> dict[str, Any]:
    item: dict[str, Any] = {"kind": "field", "name": name}
    if unit:
        item["unit"] = unit
    return item


def build_sentence_rows(
    app_id: str,
    act_def: dict,
    param_meta: dict[str, dict[str, Any]],
    bundle_pres: dict | None = None,
) -> dict[str, Any]:
    """Build multi-row Apple Shortcuts instructions grounded in verified parameter names & categories."""
    aid = str(act_def.get("id") or "")
    label = str(act_def.get("label") or aid.replace("_", " ").capitalize())
    fields = act_def.get("fields") or []
    fmap = {f["name"]: f for f in fields}
    bp = bundle_pres or {}

    if isinstance(bp.get("sentence_rows"), list) and bp["sentence_rows"]:
        # Respect modular bundle declarative sentence layout verbatim (filtered strictly to real fields)
        rows = []
        shown: set[str] = set()
        for raw_row in bp["sentence_rows"]:
            if not isinstance(raw_row, list):
                continue
            row = []
            for seg in raw_row:
                if isinstance(seg, str):
                    row.append(_row_text(seg))
                elif isinstance(seg, dict):
                    sk = seg.get("kind")
                    if sk == "phone":
                        row.append(_row_phone())
                    elif sk == "field" and seg.get("name") in fmap:
                        fn = seg["name"]
                        shown.add(fn)
                        row.append(_row_field(fn, unit=seg.get("unit") or param_meta[fn]["unit"]))
                    elif sk == "text" and seg.get("text"):
                        row.append(_row_text(str(seg["text"])))
            if row:
                rows.append(row)
        if rows:
            primary_names = [
                f["name"] for f in sorted(fields, key=lambda x: param_meta[x["name"]]["priority"])
                if param_meta[f["name"]]["placement"] == "primary" and f["name"] not in shown
            ]
            return {"mode": "sentence", "rows": rows, "extra_primary": primary_names, "shown": sorted(shown)}

    # Curated verified multi-row instructions for high-frequency actions
    rows: list[list[dict[str, Any]]] | None = None

    if app_id == "gmail" and aid == "compose_draft" and {"subject", "body"} <= set(fmap):
        rows = [
            [_row_text("Compose a new draft with subject"), _row_field("subject")],
            [_row_text("and email body"), _row_field("body"), _row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "gmail" and aid == "send_email" and "subject" in fmap:
        rows = [[_row_text("Send the existing draft with subject"), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid == "open_draft" and "subject" in fmap:
        rows = [[_row_text("Open the existing draft with subject"), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid == "save_draft" and "subject" in fmap:
        rows = [[_row_text("Save the open draft with subject"), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid == "inspect_draft_attachments" and "subject" in fmap:
        rows = [[_row_text("Read attachments on the draft with subject"), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid == "edit_draft" and {"subject", "body"} <= set(fmap):
        rows = [
            [_row_text("Edit the draft with subject"), _row_field("subject")],
            [_row_text("and email body"), _row_field("body"), _row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "gmail" and aid == "attach_file" and {"subject", "filename"} <= set(fmap):
        rows = [[_row_text("Attach the Downloads file"), _row_field("filename"), _row_text("to the draft with subject"), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid == "search_messages" and "subject" in fmap:
        rows = [[_row_text("Search mail for subject"), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid in {"open_message", "get_message_details", "find_message"} and "subject" in fmap:
        verb = {"open_message": "Open the message with subject", "get_message_details": "Read the message with subject", "find_message": "Find the message with subject"}[aid]
        rows = [[_row_text(verb), _row_field("subject"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "gmail" and aid == "reply_to_message" and {"subject", "body"} <= set(fmap):
        rows = [
            [_row_text("Reply to the sent message with subject"), _row_field("subject")],
            [_row_text("using reply text"), _row_field("body"), _row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "gmail" and aid == "search_experiment" and "run_marker" in fmap:
        rows = [[_row_text("Search by experiment marker"), _row_field("run_marker"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "google_chrome" and aid == "visit_url" and "url_string" in fmap and fmap.get("tab_index", {}).get("required"):
        rows = [
            [_row_text("Visit"), _row_field("url_string")],
            [_row_text("in open tab number"), _row_field("tab_index"), _row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id in {"google_chrome", "opera"} and aid == "visit_url" and "url_string" in fmap:
        rows = [[_row_text("Visit"), _row_field("url_string"), _row_text("in the open tab on"), _row_phone(), _row_text(".")]]
    elif app_id == "tiktok" and aid == "scroll_to_next_video" and {"count", "watch_seconds"} <= set(fmap):
        rows = [
            [_row_text("Scroll through"), _row_field("count"), _row_text("videos.")],
            [_row_text("Watch each for"), _row_field("watch_seconds"), _row_text("seconds.")],
            [_row_text("On"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "tiktok" and aid == "watch_video" and "duration_seconds" in fmap:
        rows = [
            [_row_text("Watch current video for"), _row_field("duration_seconds"), _row_text("seconds.")],
            [_row_text("On"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "tiktok" and aid == "read_comments" and "max_comments" in fmap:
        rows = [
            [_row_text("Read up to"), _row_field("max_comments"), _row_text("comments on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "tiktok" and aid in {"search_videos", "search_users"} and {"query", "tab"} <= set(fmap):
        what = "videos" if aid == "search_videos" else "users"
        rows = [
            [_row_text(f"Search {what} for"), _row_field("query"), _row_text("in"), _row_field("tab"), _row_text("tab.")],
            [_row_text("On"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "tiktok" and aid == "open_first_search_video" and {"query", "watch_seconds", "tab"} <= set(fmap):
        rows = [
            [_row_text("Search"), _row_field("query"), _row_text("in"), _row_field("tab"), _row_text("and open first video.")],
            [_row_text("Watch for"), _row_field("watch_seconds"), _row_text("seconds on"), _row_phone(), _row_text(".")],
        ]
    elif app_id in {"google_camera", "open_camera"} and aid == "take_picture":
        rows = [[_row_text("Take a photograph on"), _row_phone(), _row_text(". No saved-file path is returned.")]]
    elif app_id in {"google_camera", "open_camera"} and aid in {"record_video", "take_video"} and "duration" in fmap:
        rows = [[_row_text("Record video for"), _row_field("duration"), _row_text("seconds on"), _row_phone(), _row_text(". No saved-file path is returned.")]]
    elif app_id == "firefox" and aid == "visit_url" and "url" in fmap:
        rows = [[_row_text("Visit"), _row_field("url"), _row_text("in normal browsing on"), _row_phone(), _row_text(".")]]
    elif app_id == "firefox" and aid == "visit_url_private" and "url" in fmap:
        rows = [[_row_text("Visit"), _row_field("url"), _row_text("in private browsing on"), _row_phone(), _row_text(".")]]
    elif app_id == "firefox" and aid == "search" and "query" in fmap:
        rows = [[_row_text("Search for"), _row_field("query"), _row_text("with the default search engine on"), _row_phone(), _row_text(".")]]
    elif app_id == "google_chrome" and aid == "delete_bookmark":
        rows = [[_row_text("Delete the bookmark of the page in the current tab on"), _row_phone(), _row_text(".")]]
    elif app_id == "google_chrome" and aid == "bookmark_page":
        rows = [[_row_text("Bookmark the page in the current tab on"), _row_phone(), _row_text(".")]]
    elif app_id == "opera" and aid == "close_tab" and "title" in fmap:
        rows = [[_row_text("Close the tab titled"), _row_field("title"), _row_text("or the first visible tab when the title is empty, on"), _row_phone(), _row_text(".")]]
    elif app_id == "firefox" and aid == "open_tab":
        rows = [[_row_text("Open a blank tab on"), _row_phone(), _row_text(". The private switch selects normal or private browsing.")]]
    elif app_id == "duckduckgo" and aid == "open_tab":
        rows = [[_row_text("Open a regular tab, reusing a blank tab when one is already open, on"), _row_phone(), _row_text(".")]]
    elif app_id == "duckduckgo" and aid == "add_bookmark":
        rows = [[_row_text("Save the current page as a bookmark on"), _row_phone(), _row_text(".")]]
    elif aid in {"visit_url", "visit_url_private"} and ("url" in fmap or "url_string" in fmap):
        uf = "url" if "url" in fmap else "url_string"
        verb = "Visit privately" if aid == "visit_url_private" else "Visit"
        rows = [[_row_text(verb), _row_field(uf), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid == "visit_url_new_tab" and "url_string" in fmap:
        rows = [[_row_text("Open new tab to"), _row_field("url_string"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid == "visit_url_incognito" and "url_string" in fmap:
        rows = [[_row_text("Open incognito tab to"), _row_field("url_string"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid in {"send_message", "send_embedded_message"}:
        target = next((n for n in ("peer_display", "conversation", "chat", "person", "recipient", "to", "contact") if n in fmap), "")
        msg = next((n for n in ("body", "message_text", "message", "text", "reply_text", "first_message") if n in fmap), "")
        if target and msg:
            rows = [[_row_text("Send"), _row_field(msg), _row_text("to"), _row_field(target), _row_text("from"), _row_phone(), _row_text(".")]]
    elif aid == "reply_to_message":
        target = next((n for n in ("peer_display", "conversation", "chat", "to_chat") if n in fmap), "")
        msg = next((n for n in ("body", "reply_text", "message_text", "text") if n in fmap), "")
        ref = next((n for n in ("target", "message_to_reply_to") if n in fmap), "")
        if target and msg and ref:
            rows = [
                [_row_text("Reply"), _row_field(msg), _row_text("to"), _row_field(ref)],
                [_row_text("in"), _row_field(target), _row_text("from"), _row_phone(), _row_text(".")],
            ]
    elif aid == "create_folder" and {"folder_path", "name"} <= set(fmap):
        rows = [[_row_text("Create folder named"), _row_field("name"), _row_text("inside"), _row_field("folder_path"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid in {"copy_file", "move_file"} and {"filename", "folder_path", "destination"} <= set(fmap):
        verb = "Copy" if aid == "copy_file" else "Move"
        rows = [
            [_row_text(verb), _row_field("filename"), _row_text("from"), _row_field("folder_path")],
            [_row_text("to"), _row_field("destination"), _row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif aid == "rename_file" and {"folder_path", "filename", "new_name"} <= set(fmap):
        rows = [[_row_text("Rename"), _row_field("filename"), _row_text("to"), _row_field("new_name"), _row_text("in"), _row_field("folder_path"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid == "list_files" and "folder_path" in fmap:
        rows = [[_row_text("List files in"), _row_field("folder_path"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "google_maps" and aid == "search_coordinates" and {"latitude", "longitude"} <= set(fmap):
        rows = [[_row_text("Search latitude"), _row_field("latitude"), _row_text("and longitude"), _row_field("longitude"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid == "calculate_route" and {"origin", "destination"} <= set(fmap):
        row1 = [_row_text("Route from"), _row_field("origin"), _row_text("to"), _row_field("destination")]
        row2 = []
        if "mode" in fmap:
            row2.extend([_row_text("by"), _row_field("mode")])
        row2.extend([_row_text("on"), _row_phone(), _row_text(".")])
        rows = [row1, row2]
    elif app_id == "google_maps" and aid == "search_place":
        place_field = next((n for n in ("query", "search_string") if n in fmap), "")
        if place_field:
            rows = [[_row_text("Search for"), _row_field(place_field), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "google_maps" and aid == "get_directions" and "search_string" in fmap:
        row2 = [_row_text("by"), _row_field("transport_type")] if "transport_type" in fmap else []
        rows = [
            [_row_text("Get directions to"), _row_field("search_string")],
            row2 + [_row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "google_maps" and aid == "start_navigation" and "search_string" in fmap:
        row2 = [_row_text("by"), _row_field("transport_type")] if "transport_type" in fmap else []
        rows = [
            [_row_text("Start navigation to"), _row_field("search_string")],
            row2 + [_row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "google_maps" and aid == "start_route" and {"from_query", "to_query"} <= set(fmap):
        row1 = [_row_text("Route from"), _row_field("from_query"), _row_text("to"), _row_field("to_query")]
        row2 = []
        if "transport_type" in fmap:
            row2.extend([_row_text("by"), _row_field("transport_type")])
        if "speed" in fmap:
            row2.extend([_row_text("at"), _row_field("speed", unit=param_meta["speed"]["unit"] or "km/h")])
        row2.extend([_row_text("on"), _row_phone(), _row_text(".")])
        rows = [row1, row2]
    elif app_id == "ios_apple_maps" and aid == "search_place" and "search_string" in fmap:
        rows = [[_row_text("Search Apple Maps for"), _row_field("search_string"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_apple_maps" and aid == "get_directions" and "search_string" in fmap:
        row2 = [_row_text("by"), _row_field("transport_type")] if "transport_type" in fmap else []
        rows = [
            [_row_text("Get directions to"), _row_field("search_string")],
            row2 + [_row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "ios_apple_maps" and aid == "start_navigation" and "search_string" in fmap:
        row2 = [_row_text("by"), _row_field("transport_type")] if "transport_type" in fmap else []
        rows = [
            [_row_text("Start navigation to"), _row_field("search_string")],
            row2 + [_row_text("on"), _row_phone(), _row_text(".")],
        ]
    elif app_id == "ios_apple_maps" and aid == "end_navigation":
        rows = [[_row_text("End Apple Maps navigation on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_apple_maps" and aid == "start_route" and {"from_query", "to_query"} <= set(fmap):
        row1 = [_row_text("Simulate route from"), _row_field("from_query"), _row_text("to"), _row_field("to_query")]
        row2 = []
        if "transport_type" in fmap:
            row2.extend([_row_text("by"), _row_field("transport_type")])
        if "speed" in fmap:
            row2.extend([_row_text("at"), _row_field("speed", unit=param_meta["speed"]["unit"] or "km/h")])
        row2.extend([_row_text("on"), _row_phone(), _row_text(".")])
        rows = [row1, row2]
    elif app_id == "ios_apple_maps" and aid == "stop_route":
        rows = [[_row_text("Stop Apple Maps route and reset location on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_app_store" and aid == "uninstall_app" and "bundle_id" in fmap:
        rows = [[_row_text("Uninstall app"), _row_field("bundle_id"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_whatsapp" and aid == "group_exists" and {"conversation", "members"} <= set(fmap):
        rows = [[_row_text("Check group"), _row_field("conversation"), _row_text("has members"), _row_field("members"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_whatsapp" and aid == "in_connected_call":
        rows = [[_row_text("Check if a WhatsApp call is connected on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_whatsapp" and aid == "answer_call":
        rows = [[_row_text("Answer incoming WhatsApp call on"), _row_phone(), _row_text(".")]]
    elif app_id == "ios_whatsapp" and aid == "decline_call":
        rows = [[_row_text("Decline incoming WhatsApp call on"), _row_phone(), _row_text(".")]]
    elif app_id in {"device_location", "ios_device_location"}:
        if aid == "set_location" and {"latitude", "longitude"} <= set(fmap):
            rows = [[_row_text("Set simulated location to"), _row_field("latitude"), _row_text(","), _row_field("longitude"), _row_text("on"), _row_phone(), _row_text(".")]]
        elif aid == "reset_location":
            rows = [[_row_text("Reset simulated location on"), _row_phone(), _row_text(".")]]
        elif aid == "start_route_with_points" and {"points", "speed"} <= set(fmap):
            rows = [
                [_row_text("Simulate route along"), _row_field("points")],
                [_row_text("at"), _row_field("speed", unit="km/h"), _row_text("on"), _row_phone(), _row_text(".")],
            ]
        elif aid == "start_route_with_gpx" and {"gpx_file", "speed"} <= set(fmap):
            rows = [
                [_row_text("Simulate route from GPX"), _row_field("gpx_file")],
                [_row_text("at"), _row_field("speed", unit="km/h"), _row_text("on"), _row_phone(), _row_text(".")],
            ]
        elif aid == "start_route_with_queries" and {"from_query", "to_query", "speed"} <= set(fmap):
            row2 = [_row_text("by"), _row_field("transport_mode")] if "transport_mode" in fmap else []
            row2.extend([_row_text("at"), _row_field("speed", unit="km/h"), _row_text("on"), _row_phone(), _row_text(".")])
            rows = [[_row_text("Simulate route from"), _row_field("from_query"), _row_text("to"), _row_field("to_query")], row2]
        elif aid == "update_route_speed" and "speed" in fmap:
            rows = [[_row_text("Change route speed to"), _row_field("speed", unit="km/h"), _row_text("on"), _row_phone(), _row_text(".")]]
        elif aid == "is_route_finished":
            rows = [[_row_text("Check whether simulated route is finished on"), _row_phone(), _row_text(".")]]
        elif aid == "wait_until_route_finished":
            rows = [[_row_text("Wait until simulated route finishes on"), _row_phone(), _row_text(".")]]
        elif aid == "stop_route":
            rows = [[_row_text("Stop simulated route on"), _row_phone(), _row_text(".")]]
    elif aid in {"search", "search_people", "search_place"} and "query" in fmap:
        verb = "Search people for" if aid == "search_people" else "Search for"
        rows = [[_row_text(verb), _row_field("query"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid == "search_file" and "filename" in fmap:
        rows = [[_row_text("Search for file"), _row_field("filename"), _row_text("on"), _row_phone(), _row_text(".")]]
    elif aid in {"open_conversation", "reopen_conversation", "verify_contact", "select_chat"}:
        target = next((n for n in ("peer_display", "conversation", "chat", "subject", "person") if n in fmap), "")
        if target:
            role = role_phrase(label, param_meta[target]["display_name"], target)
            row = [_row_text(label)]
            if role:
                row.append(_row_text(role))
            row.extend([_row_field(target), _row_text("on"), _row_phone(), _row_text(".")])
            rows = [row]

    if rows is None:
        primary_fields = [f for f in fields if param_meta[f["name"]]["placement"] == "primary"]
        if not primary_fields:
            rows = [[_row_text(label), _row_text("on"), _row_phone(), _row_text(".")]]
        elif len(primary_fields) == 1 and param_meta[primary_fields[0]["name"]]["category"] == "behavioural" and fmap[primary_fields[0]["name"]]["kind"] != "boolean":
            fn = primary_fields[0]["name"]
            unit = param_meta[fn]["unit"]
            role = role_phrase(label, param_meta[fn]["display_name"], fn)
            r = [_row_text(label)]
            if role:
                r.append(_row_text(role))
            r.append(_row_field(fn))
            if unit:
                r.append(_row_text(unit))
            r.extend([_row_text("on"), _row_phone(), _row_text(".")])
            rows = [r]
        else:
            required = [
                f for f in primary_fields
                if f.get("required") and param_meta[f["name"]]["category"] == "behavioural" and f["kind"] != "boolean"
            ]
            if not required:
                rows = [[_row_text(label), _row_text("on"), _row_phone(), _row_text(".")]]
                return {
                    "mode": "rows",
                    "rows": rows,
                    "extra_primary": [f["name"] for f in primary_fields],
                    "shown": [],
                }
            row = [_row_text(label)]
            for f in required:
                role = role_phrase(label, param_meta[f["name"]]["display_name"], f["name"])
                if role:
                    row.append(_row_text(role))
                row.append(_row_field(f["name"]))
                unit = param_meta[f["name"]]["unit"]
                if unit:
                    row.append(_row_text(unit))
            row.extend([_row_text("on"), _row_phone(), _row_text(".")])
            rows = [row]

    shown = {seg["name"] for r in rows for seg in r if seg.get("kind") == "field"}
    extra_primary = [
        f["name"] for f in sorted(fields, key=lambda x: (0 if x.get("required") else 1, param_meta[x["name"]]["priority"]))
        if param_meta[f["name"]]["placement"] == "primary" and f["name"] not in shown
    ]
    return {"mode": "sentence", "rows": rows, "extra_primary": extra_primary, "shown": sorted(shown)}


_TEMPLATE_VAR_RE = re.compile(r"\{\{([a-zA-Z0-9_.-]+)\}\}")
_SECRET_FIELD_TOKENS = ("password", "passcode", "pin", "otp", "secret", "token", "cookie")
_MESSAGING_APPS = frozenset({
    "whatsapp", "whatsapp_business", "telegram", "telegram_web", "slack",
    "snapchat", "teleguard", "discord", "ios_messages", "ios_whatsapp",
    "ios_telegram", "messenger",
})
_MESSAGING_RECIPIENT_CANDIDATES = (
    "peer_display", "conversation", "chat", "to_chat", "person", "recipient",
    "recipients", "receivers", "contact_name", "contact", "to", "teleguard_id",
    "members", "new_members", "member", "chat_name", "username", "email",
)
_MESSAGING_CONTENT_CANDIDATES = (
    "message", "message_text", "body", "text", "reply_text",
    "first_message", "broadcast_text", "caption",
)


def _truncate_display(text: str, limit: int = 28) -> str:
    s = " ".join(str(text or "").split())
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)].rstrip() + "…"


def _is_secret_field(field_name: str) -> bool:
    low = (field_name or "").strip().lower()
    if not low:
        return False
    tokens = set(re.split(r"[^a-z0-9]+", low))
    return bool(tokens.intersection(_SECRET_FIELD_TOKENS)) or any(
        tok in low for tok in ("password", "passcode", "secret", "token", "cookie")
    )


def _format_url_short(raw_url: str, limit: int = 28, *, strip_www: bool = False) -> str:
    s = str(raw_url or "").strip()
    s = re.sub(r"^https?://", "", s, flags=re.IGNORECASE)
    if strip_www:
        s = re.sub(r"^www\.", "", s, flags=re.IGNORECASE)
    if "/" in s:
        host, rest = s.split("/", 1)
        if not rest:
            s = host
    return _truncate_display(s, limit)


def _parse_bool_input(val: Any) -> tuple[bool, bool | None]:
    if isinstance(val, bool):
        return False, val
    if isinstance(val, str):
        if _TEMPLATE_VAR_RE.search(val):
            return True, None
        low = val.strip().lower()
        if low in {"true", "1", "yes"}:
            return False, True
        if low in {"false", "0", "no"}:
            return False, False
        if not low:
            return False, None
    if val is None:
        return False, None
    return False, bool(val)


def _format_field_value(fname: str, field: dict, pm: dict, raw_val: Any) -> str:
    if isinstance(raw_val, (list, tuple)):
        joined = ", ".join(str(x).strip() for x in raw_val if str(x).strip())
        return _truncate_display(joined, 28)
    s = str(raw_val).strip()
    if field.get("kind") == "json" or (s.startswith("[") and s.endswith("]")):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                joined = ", ".join(str(x).strip() for x in parsed if str(x).strip())
                if joined:
                    return _truncate_display(joined, 28)
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    if field.get("kind") == "choice" or pm.get("choices"):
        for ch in (pm.get("choices") or field.get("choices") or []):
            if str(ch.get("value")) == s:
                return _truncate_display(str(ch.get("label") or s), 28)
    if field.get("kind") == "url" or fname in {"url", "url_string"}:
        return _format_url_short(s, 28)
    if isinstance(raw_val, bool):
        return "true" if raw_val else "false"
    return _truncate_display(s, 28)


def _lookup_input(
    fname: str,
    resolved_inputs: dict[str, Any],
    session_inputs: dict[str, Any],
) -> tuple[bool, Any, str]:
    if fname in resolved_inputs:
        val = resolved_inputs[fname]
        if val is not None and (not isinstance(val, str) or val.strip() != ""):
            return True, val, "input"
    if fname in session_inputs:
        val = session_inputs[fname]
        if val is not None and (not isinstance(val, str) or val.strip() != ""):
            return True, val, "session"
    return False, None, "input"


def _normalize_value_origin(raw_src: str) -> str:
    s = str(raw_src or "").strip().lower()
    if s in {"variable", "magic", "magic_variable"}:
        return "magic"
    if s in {"blueprint", "blueprint_input"}:
        return "blueprint"
    if s in {"scenario", "scenario_input"}:
        return "scenario"
    if s in {"inherited", "device", "device_profile", "device_default", "app_profile", "persona", "account", "app_default", "session"}:
        return "inherited"
    if s in {"default", "schema_default"}:
        return "default"
    if s in {"missing"}:
        return "missing"
    return "fixed"


def _seg_text(text: str) -> dict[str, Any]:
    return {"kind": "text", "text": text, "field": "", "source": "", "origin": "", "missing": False}


def _seg_value(text: str, field: str, source: str = "input") -> dict[str, Any]:
    return {"kind": "value", "text": text, "field": field, "source": source, "origin": _normalize_value_origin(source), "missing": False}


def _seg_masked(field: str, source: str = "input") -> dict[str, Any]:
    return {"kind": "masked", "text": "••••", "field": field, "source": source, "origin": _normalize_value_origin(source), "missing": False}


def _seg_var(text: str, field: str) -> dict[str, Any]:
    return {"kind": "var", "text": text, "field": field, "source": "variable", "origin": "magic", "missing": False}


def _seg_placeholder(placeholder: str, field: str, source: str = "input", *, missing: bool = True) -> dict[str, Any]:
    return {
        "kind": "placeholder",
        "text": placeholder,
        "placeholder": placeholder,
        "field": field,
        "source": source,
        "origin": "missing" if missing else _normalize_value_origin(source),
        "missing": missing,
    }


def _join_segments(segments: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for seg in segments:
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        if not parts:
            parts.append(txt)
        elif txt[0] in ".,;:!?)%":
            parts[-1] = parts[-1] + txt
        else:
            parts.append(" " + txt)
    return "".join(parts).strip()


def _build_field_segment(
    app_id: str,
    aid: str,
    fname: str,
    fmap: dict[str, dict[str, Any]],
    param_meta: dict[str, dict[str, Any]],
    resolved_inputs: dict[str, Any],
    session_inputs: dict[str, Any],
    *,
    mask_secrets: bool = True,
    quote: bool = False,
    suffix: str = "",
    url_mode: bool = False,
    strip_www: bool = False,
    force_missing_if_empty: bool = False,
    default_placeholder: str = "",
    input_sources: dict[str, str] | None = None,
) -> dict[str, Any]:
    present, raw_val, src = _lookup_input(fname, resolved_inputs, session_inputs)
    if input_sources and fname in input_sources and input_sources[fname]:
        src = str(input_sources[fname])
    fld = fmap.get(fname, {"name": fname, "kind": "url" if url_mode else "text", "required": force_missing_if_empty})
    pm = fld.get("presentation") or param_meta.get(fname) or classify_parameter(app_id, aid, fld)

    if present:
        if mask_secrets and _is_secret_field(fname):
            return _seg_masked(fname, src)
        if isinstance(raw_val, str) and _TEMPLATE_VAR_RE.search(raw_val):
            vtxt = _truncate_display(raw_val, 28)
            if suffix:
                vtxt = f"{vtxt}{suffix}"
            var_s = _seg_var(vtxt, fname)
            raw_low = raw_val.strip().lower()
            if raw_low.startswith("{{scenario.") or raw_low.startswith("{{input."):
                var_s["origin"] = "scenario"
            elif raw_low.startswith("{{blueprint.") or raw_low.startswith("{{bp."):
                var_s["origin"] = "blueprint"
            return var_s
        formatted = (
            _format_url_short(str(raw_val), 28, strip_www=strip_www)
            if url_mode
            else _format_field_value(fname, fld, pm, raw_val)
        )
        if quote:
            txt = f'"{formatted}"'
        else:
            txt = f"{formatted}{suffix}" if suffix else formatted
        return _seg_value(txt, fname, src)

    is_req = bool(fld.get("required") or force_missing_if_empty)
    if not is_req and pm.get("default_display"):
        dtxt = _truncate_display(str(pm["default_display"]), 28)
        return _seg_value(f"{dtxt}{suffix}" if suffix else dtxt, fname, "default")
    mp = default_placeholder or str(pm.get("missing_placeholder") or f"Enter {pm['display_name'].lower()}")
    return _seg_placeholder(mp, fname, src, missing=is_req)


def build_node_instruction_summary(
    app_def: dict | None,
    act_def: dict | None,
    resolved_inputs: dict[str, Any] | None = None,
    session_inputs: dict[str, Any] | None = None,
    *,
    device_alias: str = "",
    persona_name: str = "",
    mask_secrets: bool = True,
    mode: str = "detailed",
    input_sources: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build deterministic Apple Shortcuts natural-language node instruction summary."""
    if not act_def:
        return {
            "compact_label": "",
            "compact_instruction": "",
            "detailed_instruction": "",
            "instruction": "",
            "segments": [],
            "compact_segments": [],
            "compact_pills": [],
            "missing_fields": [],
            "has_missing": False,
            "template_kind": "empty",
        }

    app_id = str((app_def or {}).get("id") or (app_def or {}).get("app_id") or "")
    aid = str(act_def.get("id") or "")
    compact_label = str(act_def.get("label") or CURATED_ACTION_LABELS.get((app_id, aid)) or aid.replace("_", " ").capitalize())
    r_inputs = dict(resolved_inputs or {})
    s_inputs = dict(session_inputs or {})

    fields = list(act_def.get("fields") or [])
    fmap: dict[str, dict[str, Any]] = {f["name"]: f for f in fields if isinstance(f, dict) and f.get("name")}
    smap: dict[str, dict[str, Any]] = {
        f["name"]: f
        for f in ((app_def or {}).get("session_fields") or [])
        if isinstance(f, dict) and f.get("name")
    }
    all_fields = {**smap, **fmap}
    pres_params = (act_def.get("presentation") or {}).get("parameters") or {}
    param_meta: dict[str, dict[str, Any]] = {}
    for fn, fld in all_fields.items():
        if isinstance(fld.get("presentation"), dict):
            param_meta[fn] = fld["presentation"]
        elif isinstance(pres_params.get(fn), dict):
            param_meta[fn] = pres_params[fn]
        else:
            param_meta[fn] = classify_parameter(app_id, aid, fld)

    segments: list[dict[str, Any]] | None = None
    compact_segments: list[dict[str, Any]] | None = None
    compact_pills: list[dict[str, Any]] = []
    template_kind = "curated"

    def _fseg(fname: str, **kw: Any) -> dict[str, Any]:
        return _build_field_segment(
            app_id, aid, fname, all_fields, param_meta, r_inputs, s_inputs,
            mask_secrets=mask_secrets, input_sources=input_sources, **kw,
        )

    if aid == "manual_checkpoint" or act_def.get("kind") == "manual_checkpoint":
        inst_seg = _fseg("instruction", force_missing_if_empty=True, default_placeholder="Enter manual instruction")
        segments = [_seg_text("Manual step:"), inst_seg]
        compact_segments = [_seg_text(compact_label)] if inst_seg["missing"] else [inst_seg]

    elif app_id == "google_maps" and aid == "search_place":
        place_field = next((n for n in ("search_string", "query") if n in fmap), "search_string")
        place_seg = _fseg(place_field, force_missing_if_empty=True, default_placeholder="Choose place")
        segments = [_seg_text("Search for"), place_seg]
        compact_segments = [place_seg] if place_seg["missing"] else [_seg_text("Search for"), place_seg]

    elif aid == "visit_url" and (app_id == "google_chrome" or "tab_index" in fmap):
        url_field = next((n for n in ("url_string", "url") if n in fmap), "url_string")
        url_seg = _fseg(url_field, url_mode=True, force_missing_if_empty=True, default_placeholder="Enter website")
        compact_url_seg = _fseg(url_field, url_mode=True, strip_www=True, force_missing_if_empty=True, default_placeholder="Enter website")
        tab_fld = fmap.get("tab_index", {})
        tab_req = bool(tab_fld.get("required", app_id == "google_chrome"))
        present_tab, _, _ = _lookup_input("tab_index", r_inputs, s_inputs)
        if present_tab or tab_req:
            tab_seg = _fseg("tab_index", force_missing_if_empty=tab_req, default_placeholder="Enter tab number")
            segments = [_seg_text("Visit"), url_seg, _seg_text("in tab"), tab_seg]
            compact_pills.append({
                "kind": "placeholder" if tab_seg["missing"] else tab_seg["kind"],
                "text": tab_seg["text"] if tab_seg["missing"] else f"Tab {tab_seg['text']}",
                "field": "tab_index",
                "source": tab_seg["source"],
                "origin": tab_seg.get("origin", "fixed"),
                "missing": bool(tab_seg["missing"]),
            })
        else:
            segments = [_seg_text("Visit"), url_seg]
        compact_segments = [compact_url_seg] if url_seg["missing"] else [_seg_text("Visit"), compact_url_seg]

    elif aid == "visit_url_new_tab":
        url_field = next((n for n in ("url_string", "url") if n in fmap), "url_string")
        url_seg = _fseg(url_field, url_mode=True, force_missing_if_empty=True, default_placeholder="Enter website")
        compact_url_seg = _fseg(url_field, url_mode=True, strip_www=True, force_missing_if_empty=True, default_placeholder="Enter website")
        segments = [_seg_text("Open"), url_seg, _seg_text("in a new tab")]
        compact_segments = [compact_url_seg] if url_seg["missing"] else [_seg_text("Visit"), compact_url_seg]
        compact_pills.append({"kind": "value", "text": "New tab", "field": "", "source": "fixed", "origin": "fixed", "missing": False})

    elif aid == "visit_url_incognito":
        url_field = next((n for n in ("url_string", "url") if n in fmap), "url_string")
        url_seg = _fseg(url_field, url_mode=True, force_missing_if_empty=True, default_placeholder="Enter website")
        compact_url_seg = _fseg(url_field, url_mode=True, strip_www=True, force_missing_if_empty=True, default_placeholder="Enter website")
        segments = [_seg_text("Open"), url_seg, _seg_text("in incognito")]
        compact_segments = [compact_url_seg] if url_seg["missing"] else [_seg_text("Visit"), compact_url_seg]
        compact_pills.append({"kind": "value", "text": "Incognito", "field": "", "source": "fixed", "origin": "fixed", "missing": False})

    elif aid in {"send_message", "send_embedded_message"} and (
        app_id in _MESSAGING_APPS
        or any(n in all_fields for n in _MESSAGING_CONTENT_CANDIDATES)
        or any(n in all_fields for n in _MESSAGING_RECIPIENT_CANDIDATES)
    ):
        msg_field = next((n for n in _MESSAGING_CONTENT_CANDIDATES if n in fmap), "message")
        recip_field = next((n for n in _MESSAGING_RECIPIENT_CANDIDATES if n in fmap), "")
        if not recip_field:
            recip_field = next((n for n in _MESSAGING_RECIPIENT_CANDIDATES if n in smap), "recipient")
        msg_seg = _fseg(msg_field, quote=True, force_missing_if_empty=True, default_placeholder="Enter message")
        recip_seg = _fseg(recip_field, force_missing_if_empty=True, default_placeholder="Select recipient")
        segments = [_seg_text("Send"), msg_seg, _seg_text("to"), recip_seg]
        if msg_seg["missing"] and recip_seg["missing"]:
            compact_segments = [msg_seg]
            compact_pills.append(recip_seg)
        elif recip_seg["missing"]:
            compact_segments = [_seg_text("Send"), msg_seg]
            compact_pills.append(recip_seg)
        elif msg_seg["missing"]:
            compact_segments = [msg_seg]
            compact_pills.append({"kind": recip_seg["kind"], "text": f"To {recip_seg['text']}", "field": recip_seg["field"], "source": recip_seg["source"], "origin": recip_seg.get("origin", "fixed"), "missing": False})
        else:
            compact_segments = [_seg_text("Send"), msg_seg, _seg_text("to"), recip_seg]

    elif app_id in {"open_camera", "google_camera"} and aid == "take_picture":
        present_fc, fc_val, fc_src = _lookup_input("front_camera", r_inputs, s_inputs)
        is_null_fc = present_fc and (fc_val is None or (isinstance(fc_val, str) and fc_val.strip().lower() in {"null", "none"}))
        is_var, bval = _parse_bool_input(fc_val) if (present_fc and not is_null_fc) else (False, None if app_id == "google_camera" else False)
        if is_var:
            cam_seg = _seg_var(_truncate_display(str(fc_val), 28), "front_camera")
            segments = [_seg_text("Take a photo using camera"), cam_seg]
            compact_segments = [_seg_text("Take photo")]
        elif bval is None:
            src = fc_src if present_fc else "default"
            cam_seg = _seg_value("current camera", "front_camera" if "front_camera" in all_fields else "", src)
            segments = [_seg_text("Take a photo using the"), cam_seg]
            compact_segments = [_seg_text("Take photo (current)")]
        else:
            side = "front camera" if bval else "rear camera"
            src = fc_src if present_fc else "default"
            cam_seg = _seg_value(side, "front_camera" if "front_camera" in all_fields else "", src)
            segments = [_seg_text("Take a photo using the"), cam_seg]
            compact_segments = [_seg_text(f"Take photo ({'front' if bval else 'rear'})")]
        if app_id == "open_camera":
            present_z, z_val, z_src = _lookup_input("zoom_amount", r_inputs, s_inputs)
            if present_z:
                is_zvar = isinstance(z_val, str) and bool(_TEMPLATE_VAR_RE.search(z_val))
                z_nonzero = is_zvar
                if not z_nonzero:
                    try:
                        z_nonzero = float(z_val) != 0.0
                    except (TypeError, ValueError):
                        z_nonzero = False
                if z_nonzero:
                    z_seg = _seg_var(_truncate_display(str(z_val), 28), "zoom_amount") if is_zvar else _seg_value(_truncate_display(str(z_val), 28), "zoom_amount", z_src)
                    segments.extend([_seg_text("at zoom"), z_seg])
                    compact_pills.append({"kind": z_seg["kind"], "text": f"Zoom {z_seg['text']}", "field": "zoom_amount", "source": z_seg["source"], "origin": z_seg.get("origin", "fixed"), "missing": False})

    elif app_id in {"open_camera", "google_camera"} and aid in {"take_video", "record_video"}:
        dur_field = next((n for n in ("duration", "duration_seconds") if n in fmap), "duration")
        dur_seg = _fseg(dur_field, suffix="s", force_missing_if_empty=True, default_placeholder="Enter duration")
        present_fc, fc_val, fc_src = _lookup_input("front_camera", r_inputs, s_inputs)
        is_null_fc = present_fc and (fc_val is None or (isinstance(fc_val, str) and fc_val.strip().lower() in {"null", "none"}))
        is_var, bval = _parse_bool_input(fc_val) if (present_fc and not is_null_fc) else (False, None if app_id == "google_camera" else False)
        if is_var:
            cam_seg = _seg_var(_truncate_display(str(fc_val), 28), "front_camera")
            segments = [_seg_text("Record"), dur_seg, _seg_text("video using camera"), cam_seg]
        elif bval is None:
            src = fc_src if present_fc else "default"
            cam_seg = _seg_value("current camera", "front_camera" if "front_camera" in all_fields else "", src)
            segments = [_seg_text("Record"), dur_seg, _seg_text("video using the"), cam_seg]
        else:
            side = "front camera" if bval else "rear camera"
            src = fc_src if present_fc else "default"
            cam_seg = _seg_value(side, "front_camera" if "front_camera" in all_fields else "", src)
            segments = [_seg_text("Record"), dur_seg, _seg_text("video using the"), cam_seg]
        if app_id == "open_camera":
            present_z, z_val, z_src = _lookup_input("zoom_amount", r_inputs, s_inputs)
            if present_z:
                is_zvar = isinstance(z_val, str) and bool(_TEMPLATE_VAR_RE.search(z_val))
                z_nonzero = is_zvar
                if not z_nonzero:
                    try:
                        z_nonzero = float(z_val) != 0.0
                    except (TypeError, ValueError):
                        z_nonzero = False
                if z_nonzero:
                    z_seg = _seg_var(_truncate_display(str(z_val), 28), "zoom_amount") if is_zvar else _seg_value(_truncate_display(str(z_val), 28), "zoom_amount", z_src)
                    segments.extend([_seg_text("at zoom"), z_seg])
                    compact_pills.append({"kind": z_seg["kind"], "text": f"Zoom {z_seg['text']}", "field": "zoom_amount", "source": z_seg["source"], "origin": z_seg.get("origin", "fixed"), "missing": False})
        compact_segments = [_seg_text(compact_label)] if dur_seg["missing"] else [_seg_text("Record"), dur_seg, _seg_text("video")]

    elif app_id == "settings" and aid == "get_brightness":
        segments = [_seg_text("Read screen brightness")]
        compact_segments = [_seg_text("Read brightness")]

    elif app_id == "settings" and aid == "set_brightness":
        pct_seg = _fseg("percentage", suffix="%", force_missing_if_empty=True, default_placeholder="Enter brightness %")
        segments = [_seg_text("Set brightness to"), pct_seg]
        compact_segments = [_seg_text(compact_label)] if pct_seg["missing"] else [_seg_text("Brightness"), pct_seg]

    elif app_id == "settings" and aid == "connect_to_wifi":
        ssid_seg = _fseg("ssid", quote=True, force_missing_if_empty=True, default_placeholder="Enter Wi-Fi name")
        segments = [_seg_text("Connect to Wi-Fi"), ssid_seg]
        present_pwd, _, _ = _lookup_input("password", r_inputs, s_inputs)
        if present_pwd:
            pwd_seg = _fseg("password")
            segments.extend([_seg_text("with password"), pwd_seg])
        compact_segments = [_seg_text(compact_label)] if ssid_seg["missing"] else [_seg_text("Wi-Fi"), ssid_seg]

    if segments is None:
        template_kind = "sentence_fallback"
        rows = (act_def.get("sentence") or {}).get("rows")
        if not isinstance(rows, list) or not rows:
            rows = build_sentence_rows(app_id, act_def, param_meta).get("rows") or []

        segments = []
        alias_text = _truncate_display(device_alias, 28) if device_alias else ""
        for row in rows:
            if not isinstance(row, list):
                continue
            skip_indices: set[int] = set()
            for idx, raw_seg in enumerate(row):
                if idx in skip_indices or not isinstance(raw_seg, dict):
                    continue
                sk = raw_seg.get("kind")
                if sk == "text":
                    txt = str(raw_seg.get("text") or "").strip()
                    if txt:
                        segments.append(_seg_text(txt))
                elif sk == "phone":
                    if alias_text:
                        segments.append(_seg_value(alias_text, "", "device"))
                    else:
                        if segments and segments[-1]["kind"] == "text":
                            cleaned = re.sub(r"(?:,\s*)?\b(?:on|from)$", "", segments[-1]["text"], flags=re.IGNORECASE).strip()
                            if cleaned:
                                segments[-1]["text"] = cleaned
                            else:
                                segments.pop()
                        # Skip a standalone trailing period directly following the omitted phone token
                        if idx + 1 < len(row) and isinstance(row[idx + 1], dict) and row[idx + 1].get("kind") == "text" and str(row[idx + 1].get("text") or "").strip() == ".":
                            skip_indices.add(idx + 1)
                elif sk == "field":
                    fn = str(raw_seg.get("name") or "")
                    if not fn:
                        continue
                    unit = str(raw_seg.get("unit") or "")
                    next_txt = ""
                    if idx + 1 < len(row) and isinstance(row[idx + 1], dict) and row[idx + 1].get("kind") == "text":
                        next_txt = str(row[idx + 1].get("text") or "").strip().lower()
                    suffix = ""
                    if unit and not next_txt.startswith(unit.lower()):
                        suffix = unit if unit in {"%", "s"} else f" {unit}"
                    fseg = _fseg(fn, suffix=suffix)
                    segments.append(fseg)

        while segments and segments[-1]["kind"] == "text" and segments[-1]["text"] == ".":
            segments.pop()
        if not segments:
            segments = [_seg_text(compact_label)]

        compact_segments = [_seg_text(compact_label)]
        configured_preview = _join_segments(segments)
        if configured_preview and len(configured_preview) <= 42 and not any(s.get("missing") for s in segments):
            compact_segments = list(segments)

    if compact_segments is None:
        compact_segments = [_seg_text(compact_label)]

    detailed_instruction = _join_segments(segments)
    compact_instruction = _join_segments(compact_segments)
    missing_fields = [seg["field"] for seg in segments if seg.get("missing") and seg.get("field")]
    return {
        "compact_label": compact_label,
        "compact_instruction": compact_instruction,
        "detailed_instruction": detailed_instruction,
        "instruction": compact_instruction if mode == "compact" else detailed_instruction,
        "segments": segments,
        "compact_segments": compact_segments,
        "compact_pills": compact_pills,
        "missing_fields": missing_fields,
        "has_missing": bool(missing_fields),
        "template_kind": template_kind,
    }


def enrich_action_presentation(
    app_id: str,
    act_def: dict,
    *,
    param_docs: dict[str, str] | None = None,
    return_doc: str = "",
    bundle_presentation: dict | None = None,
) -> dict[str, Any]:
    """Attach declarative presentation, parameter classification, and output semantics to `act_def`."""
    bp = bundle_presentation if isinstance(bundle_presentation, dict) else {}
    bp_params = bp.get("parameters") if isinstance(bp.get("parameters"), dict) else {}
    pdocs = param_docs or {}
    renamed = CURATED_ACTION_LABELS.get((app_id, act_def.get("id") or ""))
    if renamed:
        act_def["label"] = renamed
    summary_override = CURATED_ACTION_SUMMARIES.get((app_id, act_def.get("id") or ""))
    if summary_override:
        act_def["description"] = summary_override

    param_meta: dict[str, dict[str, Any]] = {}
    for idx, fld in enumerate(act_def.get("fields") or []):
        fn = fld["name"]
        enriched_fld = dict(fld)
        if fn in pdocs and not enriched_fld.get("help"):
            enriched_fld["help"] = pdocs[fn]
        ov = dict(bp_params.get(fn) or {})
        ov.setdefault("priority", (idx + 1) * 10 if fld.get("required") else 100 + idx)
        meta = classify_parameter(app_id, act_def["id"], enriched_fld, ov)
        param_meta[fn] = meta
        fld["presentation"] = meta

    sentence = build_sentence_rows(app_id, act_def, param_meta, bp)
    out_meta = output_presentation(
        app_id,
        act_def["id"],
        act_def.get("output") or {},
        return_doc=return_doc,
        override=bp.get("output") if isinstance(bp.get("output"), dict) else None,
    )
    act_def["output"] = out_meta
    # Preserve backwards compatibility for tests/consumers reading `act_def["sentence"]`
    flat_segments = [seg for row in sentence["rows"] for seg in row]
    essential = [f["name"] for f in act_def.get("fields") or [] if param_meta[f["name"]]["placement"] == "primary"]
    secondary = [f["name"] for f in act_def.get("fields") or [] if param_meta[f["name"]]["placement"] == "advanced"]
    act_def["sentence"] = {
        "mode": "sentence" if sentence["mode"] == "sentence" else "tokens",
        "rows": sentence["rows"],
        "segments": flat_segments,
        "extra_primary": sentence["extra_primary"],
        "inline_fields": sentence["shown"],
        "essential_fields": essential,
        "secondary_fields": secondary,
    }
    node_summary = build_node_instruction_summary({"id": app_id}, act_def, {})
    lookup_app = "telegram" if app_id == "telegram_web" else app_id
    aid = str(act_def.get("id") or "")
    limitations = list(bp.get("limitations") or act_def.get("limitations") or CURATED_ACTION_LIMITATIONS.get((lookup_app, aid), []))
    search_aliases = list(bp.get("search_aliases") or act_def.get("search_aliases") or CURATED_SEARCH_ALIASES.get((lookup_app, aid), []))
    follow_ons = [dict(item) for item in (bp.get("follow_on_actions") or act_def.get("follow_on_actions") or CURATED_FOLLOW_ON_ACTIONS.get((lookup_app, aid), []))]
    if limitations:
        act_def["limitations"] = limitations
    if search_aliases:
        act_def["search_aliases"] = search_aliases
    if follow_ons:
        act_def["follow_on_actions"] = follow_ons
    act_def["presentation"] = {
        "schema_version": PRESENTATION_SCHEMA_VERSION,
        "summary": str(bp.get("summary") or act_def.get("description") or "").strip(),
        "sentence": sentence,
        "parameters": param_meta,
        "output": out_meta,
        "limitations": limitations,
        "search_aliases": search_aliases,
        "follow_on_actions": follow_ons,
        "node_summary_template": {
            "compact_label": node_summary["compact_label"],
            "compact_instruction": node_summary["compact_instruction"],
            "detailed_instruction": node_summary["detailed_instruction"],
            "segments": node_summary["segments"],
            "missing_fields": node_summary["missing_fields"],
            "template_kind": node_summary["template_kind"],
        },
    }
    return act_def


def audit_catalog(defs: dict[str, dict]) -> dict[str, Any]:
    """Produce a full machine-readable + human-readable audit across every registered action and parameter."""
    rows: list[dict[str, Any]] = []
    ambiguities: list[str] = []
    stats = {
        "apps": len(defs),
        "actions": 0,
        "parameters": 0,
        "by_category": {c: 0 for c in CATEGORIES},
        "by_placement": {p: 0 for p in PLACEMENTS},
        "optional_behavioural_exposed_primary": 0,
        "optional_execution_kept_advanced": 0,
        "actions_with_output": 0,
        "actions_without_output": 0,
    }
    for app_id, app_def in sorted(defs.items()):
        for act in app_def.get("actions", []):
            stats["actions"] += 1
            pres = act.get("presentation") or {}
            out = pres.get("output") or act.get("output") or {}
            if out.get("has_output"):
                stats["actions_with_output"] += 1
            else:
                stats["actions_without_output"] += 1
            for fld in act.get("fields", []):
                pm = fld.get("presentation") or {}
                cat = pm.get("category", "behavioural")
                plc = pm.get("placement", "primary")
                stats["parameters"] += 1
                stats["by_category"][cat] = stats["by_category"].get(cat, 0) + 1
                stats["by_placement"][plc] = stats["by_placement"].get(plc, 0) + 1
                if not fld.get("required") and cat == "behavioural" and plc == "primary":
                    stats["optional_behavioural_exposed_primary"] += 1
                if not fld.get("required") and cat == "execution" and plc == "advanced":
                    stats["optional_execution_kept_advanced"] += 1
                amb = ""
                if not pm.get("help") and not act.get("description"):
                    amb = "No docstring help/description on method"
                elif cat == "behavioural" and not fld.get("required") and fld.get("default") == "None" and not pm.get("default_display"):
                    amb = "Optional behavioural parameter defaults to None"
                if amb:
                    ambiguities.append(f"{app_id}.{act['id']}.{fld['name']}: {amb}")
                rows.append({
                    "app_id": app_id,
                    "app_name": app_def["name"],
                    "action_id": act["id"],
                    "action_label": act["label"],
                    "param": fld["name"],
                    "kind": fld["kind"],
                    "required": bool(fld["required"]),
                    "raw_default": fld.get("default"),
                    "default_display": pm.get("default_display", ""),
                    "category": cat,
                    "display_name": pm.get("display_name", fld["label"]),
                    "unit": pm.get("unit", ""),
                    "placement": plc,
                    "conditional_visibility": pm.get("visible_when"),
                    "supported_variables": pm.get("supported_variables", []),
                    "output_available": bool(out.get("has_output")),
                    "output_label": out.get("label", ""),
                    "ambiguity": amb,
                })
    return {
        "schema_version": PRESENTATION_SCHEMA_VERSION,
        "summary": stats,
        "entries": rows,
        "ambiguities_count": len(ambiguities),
        "sample_ambiguities": ambiguities[:40],
    }
