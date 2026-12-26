"""Documented Candidate Integration Adapters for Missing Android Applications.

Covers the 6 target applications not yet implemented in native or local PUMA:
  1. signal           (org.thoughtcrime.securesms)
  2. google_photos    (com.google.android.apps.photos)
  3. contacts         (com.google.android.contacts / com.android.contacts)
  4. calendar         (com.google.android.calendar / com.android.calendar)
  5. google_messages  (com.google.android.apps.messaging / com.android.messaging)
  6. android_files    (com.google.android.documentsui / com.android.documentsui)

Each candidate declares:
  - Legitimate documented automation mechanisms (UiAutomator2 fallback locator stacks,
    explicit Android Intents, ContentProvider read-only queries, emulator console hooks)
  - Strict safety policies (no personal accounts, no real carrier SMS, read-only probes)
  - Dry-run plan compiler (`build_candidate_action_plan`) for deterministic validation
  - Honest verification status (`candidate_unverified_physically`)
"""

from __future__ import annotations

import copy
import re
from typing import Any

_SAFE_TOKEN_RE = re.compile(r"^[\w .,:;@#/+?=&()'-]{1,240}$")


def _loc(strategy: str, value: str, *, note: str = "") -> dict[str, str]:
    out = {"strategy": strategy, "value": value}
    if note:
        out["note"] = note
    return out


CANDIDATE_INTEGRATIONS: dict[str, dict[str, Any]] = {
    "android_files": {
        "id": "android_files",
        "name": "Android Files (DocumentsUI)",
        "packages": ["com.google.android.documentsui", "com.android.documentsui"],
        "platform": "android",
        "android_api_range": "API 33-35 (Android 13-15)",
        "verification_status": "candidate_unverified_physically",
        "requires_account": False,
        "emulator_compatible": True,
        "safety_policy": {
            "personal_account_access": "forbidden",
            "network_egress_required": False,
            "scoped_storage_only": True,
        },
        "states": ["roots_drawer", "directory_listing", "search_results", "file_detail"],
        "actions": {
            "open_downloads": {
                "label": "Open Downloads directory",
                "mechanism": "android_intent_plus_uiautomator2",
                "intent": {"action": "android.intent.action.VIEW_DOWNLOADS"},
                "params": {},
                "locators": [
                    _loc("id", "com.google.android.documentsui:id/dir_list", note="GMS DocumentsUI"),
                    _loc("id", "com.android.documentsui:id/dir_list", note="AOSP DocumentsUI"),
                    _loc("accessibility_id", "Downloads"),
                ],
                "expected_observation": "Downloads directory listing visible in DocumentsUI.",
            },
            "create_directory": {
                "label": "Create folder in Downloads",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"folder_name": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "More options"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)New folder")'),
                    _loc("id", "android:id/text1"),
                    _loc("id", "android:id/button1", note="OK confirmation"),
                ],
                "expected_observation": "New folder appears in current DocumentsUI listing.",
            },
            "search_documents": {
                "label": "Search local documents",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"query": {"type": "string", "required": True}},
                "locators": [
                    _loc("id", "com.google.android.documentsui:id/option_menu_search"),
                    _loc("id", "com.android.documentsui:id/option_menu_search"),
                    _loc("accessibility_id", "Search"),
                ],
                "expected_observation": "Filtered results matching query displayed.",
            },
            "delete_document": {
                "label": "Delete fixture file",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"filename": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "Delete"),
                    _loc("id", "android:id/button1", note="Confirm delete"),
                ],
                "expected_observation": "Target fixture file removed from directory listing.",
            },
        },
    },
    "contacts": {
        "id": "contacts",
        "name": "Contacts (Device-Local)",
        "packages": ["com.google.android.contacts", "com.android.contacts"],
        "platform": "android",
        "android_api_range": "API 33-35 (Android 13-15)",
        "verification_status": "candidate_unverified_physically",
        "requires_account": False,
        "emulator_compatible": True,
        "safety_policy": {
            "personal_account_access": "forbidden",
            "synthetic_contacts_only": True,
            "cloud_sync_disabled": True,
        },
        "states": ["contacts_list", "contact_editor", "contact_detail", "search_view"],
        "actions": {
            "create_contact": {
                "label": "Create synthetic local contact",
                "mechanism": "android_insert_intent_plus_uiautomator2",
                "intent": {
                    "action": "android.intent.action.INSERT",
                    "mime_type": "vnd.android.cursor.dir/raw_contact",
                },
                "params": {
                    "display_name": {"type": "string", "required": True},
                    "phone_number": {"type": "string", "required": False},
                    "email": {"type": "string", "required": False},
                },
                "locators": [
                    _loc("id", "com.google.android.contacts:id/toolbar_button", note="Save button GMS"),
                    _loc("id", "com.android.contacts:id/editor_menu_save_button", note="Save button AOSP"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Save")'),
                ],
                "expected_observation": "Synthetic contact saved and visible in contact detail view.",
            },
            "search_contact": {
                "label": "Search contacts by display name",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"query": {"type": "string", "required": True}},
                "locators": [
                    _loc("id", "com.google.android.contacts:id/open_search_bar"),
                    _loc("id", "com.android.contacts:id/menu_search"),
                    _loc("accessibility_id", "Search contacts"),
                ],
                "expected_observation": "Matching synthetic contact row displayed.",
            },
            "delete_contact": {
                "label": "Delete synthetic contact",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"display_name": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "More options"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Delete|Move to Trash")'),
                    _loc("id", "android:id/button1"),
                ],
                "expected_observation": "Contact removed from active contact list (verify ContactsProvider SQLite separately).",
            },
        },
    },
    "calendar": {
        "id": "calendar",
        "name": "Calendar (Local Event Provider)",
        "packages": ["com.google.android.calendar", "com.android.calendar"],
        "platform": "android",
        "android_api_range": "API 33-35 (Android 13-15)",
        "verification_status": "candidate_unverified_physically",
        "requires_account": False,
        "emulator_compatible": True,
        "safety_policy": {
            "personal_account_access": "forbidden",
            "synthetic_events_only": True,
            "external_attendee_invites": "forbidden",
        },
        "states": ["schedule_view", "event_editor", "event_detail", "search_view"],
        "actions": {
            "create_event": {
                "label": "Create synthetic calendar event",
                "mechanism": "android_calendar_insert_intent",
                "intent": {
                    "action": "android.intent.action.INSERT",
                    "data_uri": "content://com.android.calendar/events",
                },
                "params": {
                    "title": {"type": "string", "required": True},
                    "location": {"type": "string", "required": False},
                    "description": {"type": "string", "required": False},
                    "begin_epoch_ms": {"type": "integer", "required": True},
                    "end_epoch_ms": {"type": "integer", "required": True},
                },
                "locators": [
                    _loc("id", "com.google.android.calendar:id/save"),
                    _loc("id", "com.android.calendar:id/action_done"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Save")'),
                ],
                "expected_observation": "Event appears on schedule timeline at specified timestamp window.",
            },
            "delete_event": {
                "label": "Delete synthetic calendar event",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"title": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "More options"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Delete")'),
                    _loc("id", "android:id/button1"),
                ],
                "expected_observation": "Event disappears from schedule view.",
            },
        },
    },
    "google_messages": {
        "id": "google_messages",
        "name": "Native Messaging (Emulator Synthetic SMS)",
        "packages": ["com.google.android.apps.messaging", "com.android.messaging"],
        "platform": "android",
        "android_api_range": "API 33-35 (Android 13-15)",
        "verification_status": "candidate_unverified_physically",
        "requires_account": False,
        "emulator_compatible": True,
        "safety_policy": {
            "real_carrier_sms": "forbidden",
            "outbound_sms_requires_emulator_only": True,
            "inbound_mechanism": "adb_emu_sms_send_only",
        },
        "states": ["conversation_list", "conversation_thread", "search_view"],
        "actions": {
            "inject_emulator_inbound_sms": {
                "label": "Inject synthetic inbound SMS on disposable emulator",
                "mechanism": "emulator_console_sms",
                "params": {
                    "sender_number": {"type": "string", "required": True},
                    "body": {"type": "string", "required": True},
                },
                "locators": [
                    _loc("id", "com.google.android.apps.messaging:id/conversation_snippet"),
                    _loc("id", "com.android.messaging:id/conversation_snippet"),
                ],
                "expected_observation": "Synthetic inbound SMS arrives in messaging inbox (disposable emulator only; never real network).",
            },
            "compose_sms_draft": {
                "label": "Compose unsent SMS draft",
                "mechanism": "android_sendto_intent",
                "intent": {"action": "android.intent.action.SENDTO", "uri_scheme": "smsto:"},
                "params": {
                    "recipient_number": {"type": "string", "required": True},
                    "draft_text": {"type": "string", "required": True},
                },
                "locators": [
                    _loc("id", "com.google.android.apps.messaging:id/compose_message_text"),
                    _loc("id", "com.android.messaging:id/compose_message_text"),
                ],
                "expected_observation": "Draft text populated in compose box without sending over carrier network.",
            },
            "delete_thread": {
                "label": "Delete synthetic SMS thread",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"sender_number": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "Delete"),
                    _loc("id", "android:id/button1"),
                ],
                "expected_observation": "Conversation removed from visible thread list.",
            },
        },
    },
    "google_photos": {
        "id": "google_photos",
        "name": "Google Photos (Local Offline Mode)",
        "packages": ["com.google.android.apps.photos"],
        "platform": "android",
        "android_api_range": "API 33-35 (Android 13-15)",
        "verification_status": "candidate_unverified_physically",
        "requires_account": False,
        "emulator_compatible": True,
        "safety_policy": {
            "personal_account_access": "forbidden",
            "cloud_backup_disabled": True,
            "synthetic_exif_media_only": True,
        },
        "states": ["photos_grid", "library_tab", "photo_viewer", "exif_sheet", "bin_view"],
        "actions": {
            "inspect_photo_details": {
                "label": "Inspect local photo EXIF details",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"media_filename": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "More options"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Details|Info")'),
                ],
                "expected_observation": "Filename, resolution, capture timestamp, and GPS metadata panel visible.",
            },
            "move_to_bin": {
                "label": "Move local fixture photo to Bin",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"media_filename": {"type": "string", "required": True}},
                "locators": [
                    _loc("accessibility_id", "Delete"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Move to (bin|trash)")'),
                ],
                "expected_observation": "Photo moved from active grid into Bin.",
            },
            "restore_from_bin": {
                "label": "Restore local fixture photo from Bin",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"media_filename": {"type": "string", "required": True}},
                "locators": [
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Restore")'),
                ],
                "expected_observation": "Photo restored to active device folder.",
            },
        },
    },
    "signal": {
        "id": "signal",
        "name": "Signal (Dedicated Test Bench Candidate)",
        "packages": ["org.thoughtcrime.securesms"],
        "platform": "android",
        "android_api_range": "API 33-35 (Android 13-15)",
        "verification_status": "candidate_unverified_physically",
        "requires_account": True,
        "emulator_compatible": False,
        "safety_policy": {
            "personal_account_access": "forbidden",
            "approved_test_peer_only": True,
            "writes_authorized_required": True,
            "flag_secure_note": "Screen Security must be disabled on dedicated test device for UI screenshots.",
        },
        "states": ["conversation_list", "conversation_thread", "conversation_settings", "safety_number_view"],
        "actions": {
            "open_conversation": {
                "label": "Open approved test conversation",
                "mechanism": "uiautomator2_selector_stack",
                "params": {"peer_display": {"type": "string", "required": True}},
                "locators": [
                    _loc("id", "org.thoughtcrime.securesms:id/toolbar_search_button"),
                    _loc("accessibility_id", "Search"),
                ],
                "expected_observation": "Conversation thread with approved test peer displayed.",
            },
            "send_message": {
                "label": "Send synthetic message to approved test peer",
                "mechanism": "uiautomator2_selector_stack",
                "params": {
                    "peer_display": {"type": "string", "required": True},
                    "message_text": {"type": "string", "required": True},
                    "writes_authorized": {"type": "boolean", "required": True},
                },
                "locators": [
                    _loc("id", "org.thoughtcrime.securesms:id/embedded_text_editor"),
                    _loc("id", "org.thoughtcrime.securesms:id/send_button"),
                    _loc("accessibility_id", "Send"),
                ],
                "expected_observation": "Message bubble rendered in thread (requires separate artefact extraction to confirm SQLCipher persistence).",
            },
            "set_disappearing_timer": {
                "label": "Configure disappearing message timer",
                "mechanism": "uiautomator2_selector_stack",
                "params": {
                    "peer_display": {"type": "string", "required": True},
                    "timer_label": {"type": "string", "required": True},
                },
                "locators": [
                    _loc("accessibility_id", "More options"),
                    _loc("uiautomator", 'new UiSelector().textMatches("(?i)Disappearing messages")'),
                ],
                "expected_observation": "Disappearing message timer banner updates in conversation.",
            },
        },
    },
}


def list_candidate_integrations() -> list[dict[str, Any]]:
    """Return deep copies of all candidate integrations."""
    return [copy.deepcopy(CANDIDATE_INTEGRATIONS[k]) for k in sorted(CANDIDATE_INTEGRATIONS)]


def get_candidate_integration(app_id: str) -> dict[str, Any]:
    """Return a single candidate integration by ID or raise KeyError."""
    key = str(app_id or "").strip().lower()
    if key not in CANDIDATE_INTEGRATIONS:
        raise KeyError(f"No candidate integration registered for '{app_id}'.")
    return copy.deepcopy(CANDIDATE_INTEGRATIONS[key])


def build_candidate_action_plan(
    app_id: str,
    action_id: str,
    params: dict[str, Any] | None = None,
    *,
    environment_kind: str = "virtual",
) -> dict[str, Any]:
    """Compile a deterministic, validated dry-run action plan for a candidate integration.

    Enforces safety policies (e.g. blocks real carrier SMS on physical devices and
    requires explicit `writes_authorized=True` for account-gated writes).
    """
    integ = get_candidate_integration(app_id)
    act = integ["actions"].get(str(action_id or "").strip())
    if not act:
        raise ValueError(f"Action '{action_id}' is not defined on candidate integration '{app_id}'.")
    supplied = dict(params or {})
    validated: dict[str, Any] = {}

    for pname, spec in (act.get("params") or {}).items():
        if pname not in supplied or supplied[pname] in (None, ""):
            if spec.get("required"):
                raise ValueError(f"Missing required parameter '{pname}' for '{app_id}.{action_id}'.")
            continue
        val = supplied[pname]
        ptype = spec.get("type", "string")
        if ptype == "integer":
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"Parameter '{pname}' must be an integer.")
            validated[pname] = val
        elif ptype == "boolean":
            if not isinstance(val, bool):
                raise ValueError(f"Parameter '{pname}' must be a boolean.")
            validated[pname] = val
        else:
            text = str(val).strip()
            if not _SAFE_TOKEN_RE.match(text):
                raise ValueError(f"Parameter '{pname}' contains disallowed control characters or exceeds 240 chars.")
            validated[pname] = text

    # Safety guards
    policy = integ.get("safety_policy") or {}
    if policy.get("outbound_sms_requires_emulator_only") and environment_kind != "virtual":
        raise PermissionError("Synthetic SMS candidate actions are restricted to disposable virtual emulators.")
    if policy.get("writes_authorized_required") and "writes_authorized" in (act.get("params") or {}):
        if validated.get("writes_authorized") is not True:
            raise PermissionError(f"Action '{app_id}.{action_id}' requires explicit writes_authorized=True.")

    return {
        "schema_version": "puma-candidate-action-plan-v1",
        "app_id": integ["id"],
        "app_name": integ["name"],
        "action_id": action_id,
        "label": act["label"],
        "packages": list(integ["packages"]),
        "mechanism": act["mechanism"],
        "intent": copy.deepcopy(act.get("intent")),
        "locators": copy.deepcopy(act.get("locators") or []),
        "parameters": validated,
        "environment_kind": environment_kind,
        "verification_status": integ["verification_status"],
        "physical_acceptance_claimed": False,
        "expected_observation": act["expected_observation"],
        "epistemic_note": (
            "Candidate automation plan only. Execution success indicates UI/intent dispatch "
            "and does not independently prove forensic artefact persistence."
        ),
    }
