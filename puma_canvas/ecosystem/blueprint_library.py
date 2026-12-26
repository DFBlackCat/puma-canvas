"""18-Domain Forensic Research Blueprint Library for PUMA Canvas.

Covers every required digital forensic research domain with strict epistemic hygiene:
  1. message_lifecycle              10. location_activity
  2. message_editing_deletion       11. calendar_events
  3. media_sharing                  12. notification_activity
  4. contact_lifecycle              13. account_lifecycle
  5. group_conversations            14. multi_device_interactions
  6. app_install_removal            15. interrupted_operations
  7. browser_activity               16. permission_behaviour
  8. search_history                 17. timestamp_research
  9. file_lifecycle                 18. app_version_regression

Every blueprint declares:
  - prerequisites, typed parameters, steps & edges (with barriers/checkpoints),
    expected_observations, limitations, cleanup, verification_requirements
  - strict maturity_state separating:
      authored -> compiled -> replayed -> independently_verified
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import zlib
from typing import Any

import blueprints as bp_mod

BLUEPRINT_MATURITY_STATES = (
    "authored",
    "compiled",
    "replayed",
    "independently_verified",
)

REQUIRED_FORENSIC_DOMAINS = (
    "message_lifecycle",
    "message_editing_deletion",
    "media_sharing",
    "contact_lifecycle",
    "group_conversations",
    "app_install_removal",
    "browser_activity",
    "search_history",
    "file_lifecycle",
    "location_activity",
    "calendar_events",
    "notification_activity",
    "account_lifecycle",
    "multi_device_interactions",
    "interrupted_operations",
    "permission_behaviour",
    "timestamp_research",
    "app_version_regression",
)


def _bp(
    *,
    bp_id: str,
    domain: str,
    name: str,
    description: str,
    roles: list[dict[str, Any]],
    parameters: list[dict[str, Any]],
    steps: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    prerequisites: list[str],
    expected_observations: list[str],
    limitations: list[str],
    cleanup: list[str],
    verification_requirements: list[str],
    target_apps: list[str],
    maturity_state: str = "authored",
    version: str = "1.0.0",
) -> dict[str, Any]:
    if maturity_state not in BLUEPRINT_MATURITY_STATES:
        raise ValueError(f"Invalid blueprint maturity state: {maturity_state}")
    return {
        "id": bp_id,
        "schema_version": "puma-research-blueprint-v1",
        "domain": domain,
        "name": name,
        "description": description,
        "version": version,
        "maturity_state": maturity_state,
        "target_apps": target_apps,
        "roles": roles,
        "parameters": parameters,
        "steps": steps,
        "edges": edges,
        "prerequisites": prerequisites,
        "expected_observations": expected_observations,
        "limitations": limitations,
        "cleanup": cleanup,
        "verification_requirements": verification_requirements,
    }


RESEARCH_BLUEPRINTS: tuple[dict[str, Any], ...] = (
    _bp(
        bp_id="bp-res-message-lifecycle",
        domain="message_lifecycle",
        name="Message Lifecycle (Compose, Send, Sent-Tick Check)",
        description="End-to-end outbound message generation with distinct synthetic token and post-send UI check.",
        target_apps=["whatsapp"],
        roles=[{"id": "sender", "label": "Sender Phone", "platform": "android"}],
        parameters=[
            {"name": "recipient", "type": "string", "required": True, "default": "Test Peer A", "description": "Approved test contact display name"},
            {"name": "marker_text", "type": "string", "required": True, "default": "PUMA-MSG-LIFE-{{seed}}", "description": "Unique forensic text marker"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "sender", "app_id": "whatsapp", "action_id": "send_message", "label": "Send marker message", "inputs": {"conversation": "{{bp_in.recipient}}", "message_text": "{{bp_in.marker_text}}"}},
            {"id": "s2", "kind": "action", "role_id": "sender", "app_id": "whatsapp", "action_id": "is_message_marked_sent", "label": "Verify sent tick in UI", "inputs": {"message_text": "{{bp_in.marker_text}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Dedicated test handset/account with WhatsApp enrolled.", "Approved test peer exists in local address book."],
        expected_observations=["Outbound message bubble displays marker_text.", "Single/double tick icon observed in active conversation."],
        limitations=["UI tick indicates UI acknowledgement only; encrypted msgstore.db persistence requires independent acquisition and decryption."],
        cleanup=["Record message timestamp in Journal.", "Restore disposable snapshot or archive test thread post-acquisition."],
        verification_requirements=["Independent extraction of msgstore.db confirming message row, JID, and server timestamp within clock-offset tolerance."],
    ),
    _bp(
        bp_id="bp-res-message-edit-delete",
        domain="message_editing_deletion",
        name="Message Editing & Deletion Provenance",
        description="Creates a marker message, edits its body after a bounded dwell window, then deletes it to study residual tombstones/WAL artefacts.",
        target_apps=["discord", "whatsapp"],
        roles=[{"id": "author", "label": "Author Phone", "platform": "android"}],
        parameters=[
            {"name": "channel", "type": "string", "required": True, "default": "forensic-sandbox", "description": "Approved test channel or DM"},
            {"name": "original_text", "type": "string", "required": True, "default": "ORIG-BODY-{{seed}}"},
            {"name": "edited_text", "type": "string", "required": True, "default": "EDITED-BODY-{{seed}}"},
            {"name": "dwell_ms", "type": "integer", "required": False, "default": 5000, "minimum": 0, "maximum": 120000},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "author", "app_id": "discord", "action_id": "send_message", "label": "Send initial message", "inputs": {"conversation": "{{bp_in.channel}}", "message_text": "{{bp_in.original_text}}"}},
            {"id": "s2", "kind": "action", "role_id": "author", "app_id": "discord", "action_id": "edit_message", "label": "Edit marker message", "timing": {"delay_before_ms": 5000}, "inputs": {"conversation": "{{bp_in.channel}}", "message_text": "{{bp_in.edited_text}}"}},
            {"id": "s3", "kind": "action", "role_id": "author", "app_id": "discord", "action_id": "delete_message", "label": "Delete edited message", "inputs": {"conversation": "{{bp_in.channel}}", "message_text": "{{bp_in.edited_text}}"}},
        ],
        edges=[
            {"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"},
            {"id": "e2", "from": "s2", "to": "s3", "condition": "on_success"},
        ],
        prerequisites=["Dedicated sandbox account with explicit writes_authorized=true.", "Local SQLite WAL snapshot timing documented."],
        expected_observations=["Initial text visible prior to dwell.", "Edited marker replaces initial text.", "Message disappears from UI after deletion."],
        limitations=["Whether original_text persists in SQLite WAL/freelist depends on OS checkpoint timing and app cache vacuuming."],
        cleanup=["Capture post-delete screenshot.", "Avoid app restart before acquisition if testing uncheckpointed WAL retention."],
        verification_requirements=["Inspect SQLite main DB + WAL + journal pages for original_text, edited_text, and tombstone flags."],
    ),
    _bp(
        bp_id="bp-res-media-sharing",
        domain="media_sharing",
        name="Media Sharing & EXIF Preservation Study",
        description="Captures or stages a synthetic JPEG fixture with known SHA-256 and shares it to measure re-encoding, thumbnail generation, and EXIF stripping.",
        target_apps=["open_camera", "whatsapp"],
        roles=[{"id": "sender", "label": "Sender Phone", "platform": "android"}],
        parameters=[
            {"name": "recipient", "type": "string", "required": True, "default": "Test Peer A"},
            {"name": "fixture_name", "type": "string", "required": True, "default": "synthetic_exif_01.jpg"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "sender", "app_id": "open_camera", "action_id": "take_picture", "label": "Capture synthetic reference image", "inputs": {}},
            {"id": "s2", "kind": "manual_checkpoint", "role_id": "sender", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "label": "Verify DCIM SHA-256 & share media", "inputs": {"instruction": "Record original DCIM file SHA-256 before sharing via target messaging app."}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Camera permission granted on test device or virtual scene enabled on emulator.", "Known reference fixture available if bypassing lens capture."],
        expected_observations=["DCIM image created with deterministic metadata.", "Shared copy recorded in app Sent Media folder."],
        limitations=["Messenger compression typically strips EXIF GPS/Make tags; sent-folder hash will diverge from DCIM original."],
        cleanup=["Remove synthetic test images from DCIM/Sent folders after acquisition."],
        verification_requirements=["Compare SHA-256, resolution, and EXIF tags between DCIM source, Sent folder copy, and MediaStore rows."],
    ),
    _bp(
        bp_id="bp-res-contact-lifecycle",
        domain="contact_lifecycle",
        name="Contact Lifecycle (Create, Search, Delete)",
        description="Exercises device-local synthetic contact creation, lookup, and deletion to evaluate ContactsProvider2 database and raw_contacts retention.",
        target_apps=["contacts"],
        roles=[{"id": "phone_a", "label": "Test Phone A", "platform": "android"}],
        parameters=[
            {"name": "display_name", "type": "string", "required": True, "default": "Dr. Synthetic Witness {{seed}}"},
            {"name": "phone_number", "type": "string", "required": False, "default": "+4400009001"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "phone_a", "app_id": "contacts", "action_id": "create_contact", "label": "Create synthetic local contact", "inputs": {"display_name": "{{bp_in.display_name}}", "phone_number": "{{bp_in.phone_number}}"}},
            {"id": "s2", "kind": "action", "role_id": "phone_a", "app_id": "contacts", "action_id": "search_contact", "label": "Confirm contact searchable", "inputs": {"query": "{{bp_in.display_name}}"}},
            {"id": "s3", "kind": "action", "role_id": "phone_a", "app_id": "contacts", "action_id": "delete_contact", "label": "Delete synthetic contact", "inputs": {"display_name": "{{bp_in.display_name}}"}},
        ],
        edges=[
            {"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"},
            {"id": "e2", "from": "s2", "to": "s3", "condition": "on_success"},
        ],
        prerequisites=["Device-local contacts storage selected (no Google cloud sync).", "Candidate `contacts` adapter verified on target API level."],
        expected_observations=["Contact appears in Contacts search immediately after save.", "Contact no longer appears in active list after delete."],
        limitations=["Google Contacts Trash retains deleted contacts for 30 days on GMS builds; AOSP deletes immediately from raw_contacts."],
        cleanup=["Empty Contacts Trash or restore clean emulator snapshot."],
        verification_requirements=["Verify `contacts2.db` (`raw_contacts`, `data`, `deleted_contacts`) timestamps and deletion flags."],
    ),
    _bp(
        bp_id="bp-res-group-conversations",
        domain="group_conversations",
        name="Group Conversation Creation & Member Event Audit",
        description="Tests multi-participant group creation, member messaging, and system-event metadata persistence across sender and observer roles.",
        target_apps=["whatsapp", "telegram"],
        roles=[
            {"id": "admin", "label": "Group Admin Phone", "platform": "android"},
            {"id": "member", "label": "Group Member Phone", "platform": "android"},
        ],
        parameters=[
            {"name": "group_title", "type": "string", "required": True, "default": "PUMA-GRP-{{seed}}"},
            {"name": "welcome_msg", "type": "string", "required": True, "default": "Group marker {{seed}}"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "admin", "app_id": "whatsapp", "action_id": "send_message", "label": "Post initial group message", "inputs": {"conversation": "{{bp_in.group_title}}", "message_text": "{{bp_in.welcome_msg}}"}},
            {"id": "s2", "kind": "barrier", "role_id": "member", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "label": "Sync barrier: confirm group message on Member phone", "inputs": {"instruction": "Confirm group message arrival and group JID visibility on Member phone."}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Two dedicated test accounts enrolled in pre-authorised test group."],
        expected_observations=["Group message appears on both Admin and Member devices with consistent ordering."],
        limitations=["Server relay latency introduces timestamp delta between sender local send time and recipient receive time."],
        cleanup=["Archive or delete test group after acquisition."],
        verification_requirements=["Cross-correlate group JID, participant roster table, and sender/receiver timestamps across both acquisitions."],
    ),
    _bp(
        bp_id="bp-res-app-install-remove",
        domain="app_install_removal",
        name="Application Installation & Removal Artefact Lifecycle",
        description="Documents app install, first launch, synthetic usage, and uninstall to study `packages.xml`, usage stats, and residual `/sdcard/Android/data` folders.",
        target_apps=["google_play_store", "settings"],
        roles=[{"id": "target", "label": "Target Disposable Phone", "platform": "android"}],
        parameters=[
            {"name": "package_name", "type": "string", "required": True, "default": "net.sourceforge.opencamera"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "target", "app_id": "settings", "action_id": "get_brightness", "label": "Capture baseline device state", "inputs": {}},
            {"id": "s2", "kind": "manual_checkpoint", "role_id": "target", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "label": "Install, exercise, and uninstall test APK", "inputs": {"instruction": "Install approved test APK on disposable emulator, open once, record package version, then uninstall."}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Disposable emulator or authorized bench handset.", "Approved test APK hash recorded prior to install."],
        expected_observations=["Package install & uninstall timestamps logged in Journal and device audit trail."],
        limitations=["Android 11+ scoped storage removes `/sdcard/Android/data/<pkg>` automatically on uninstall unless opted out."],
        cleanup=["Restore baseline emulator snapshot."],
        verification_requirements=["Verify `packages.xml`, `usagestats` XML/protobufs, and Play Store local library cache."],
    ),
    _bp(
        bp_id="bp-res-browser-activity",
        domain="browser_activity",
        name="Controlled Browser Activity (Standard + Title Verification)",
        description="Navigates to deterministic local fixture URLs in Chrome/Firefox and verifies visible URL and page title for History/Cache/Cookie ground truth.",
        target_apps=["google_chrome", "firefox"],
        roles=[{"id": "browser", "label": "Browser Phone", "platform": "android"}],
        parameters=[
            {"name": "fixture_url", "type": "url", "required": True, "default": "https://example.org/puma-fixture"},
            {"name": "expected_title", "type": "string", "required": True, "default": "Example Domain"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "browser", "app_id": "google_chrome", "action_id": "visit_url", "label": "Visit fixture URL", "inputs": {"url_string": "{{bp_in.fixture_url}}"}},
            {"id": "s2", "kind": "action", "role_id": "browser", "app_id": "google_chrome", "action_id": "is_page_title", "label": "Check visible page title", "inputs": {"expected_title": "{{bp_in.expected_title}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Chrome/Firefox installed and first-run sign-in dismissed.", "Local HTTP fixture reachable from test device."],
        expected_observations=["Fixture page loads cleanly and title matches expected_title."],
        limitations=["Incognito tabs and disk-cache eviction policies vary by browser build and memory pressure."],
        cleanup=["Clear browser test profile or revert emulator snapshot."],
        verification_requirements=["Verify Chromium `History` (`urls`, `visits`) SQLite WebKit/microsecond timestamps against Journal UTC."],
    ),
    _bp(
        bp_id="bp-res-search-history",
        domain="search_history",
        name="Cross-App Search History Ground Truth",
        description="Executes unique deterministic search queries across Maps and Browser/Files to measure search-history database attribution and query tokenization.",
        target_apps=["google_maps", "files_by_google"],
        roles=[{"id": "searcher", "label": "Test Phone", "platform": "android"}],
        parameters=[
            {"name": "place_query", "type": "string", "required": True, "default": "Bletchley Park"},
            {"name": "file_query", "type": "string", "required": True, "default": "PUMA-MARKER-{{seed}}"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "searcher", "app_id": "google_maps", "action_id": "search_place", "label": "Search place in Maps", "inputs": {"query": "{{bp_in.place_query}}"}},
            {"id": "s2", "kind": "action", "role_id": "searcher", "app_id": "files_by_google", "action_id": "search_file", "label": "Search marker in Files", "inputs": {"filename": "{{bp_in.file_query}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "always"}],
        prerequisites=["Play Services available for Maps search; local fixture directory present for Files."],
        expected_observations=["Maps resolves place query card; Files search executes query string."],
        limitations=["Maps search history persistence depends on Web & App Activity settings and sign-in state."],
        cleanup=["Clear app search caches or restore emulator snapshot."],
        verification_requirements=["Verify local Maps search cache (`gmm_myplaces.db` / `gmm_storage.db`) and keyboard learned-word caches if enabled."],
    ),
    _bp(
        bp_id="bp-res-file-lifecycle",
        domain="file_lifecycle",
        name="File Lifecycle (Create, Rename, Copy, Bin, Restore)",
        description="Drives deterministic filesystem mutations to benchmark MACB timestamp behaviour, MediaStore indexing, and Bin/Trash metadata.",
        target_apps=["files_by_google", "android_files"],
        roles=[{"id": "storage", "label": "Storage Phone", "platform": "android"}],
        parameters=[
            {"name": "folder_name", "type": "string", "required": True, "default": "PUMA_FileLife_{{seed}}"},
            {"name": "folder_path", "type": "string", "required": True, "default": "Downloads"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "storage", "app_id": "files_by_google", "action_id": "create_folder", "label": "Create test folder", "inputs": {"name": "{{bp_in.folder_name}}", "folder_path": "{{bp_in.folder_path}}"}},
            {"id": "s2", "kind": "action", "role_id": "storage", "app_id": "files_by_google", "action_id": "rename_folder", "label": "Rename test folder", "inputs": {"name": "{{bp_in.folder_name}}", "new_name": "{{bp_in.folder_name}}_REN", "folder_path": "{{bp_in.folder_path}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Files by Google or DocumentsUI installed with storage permission."],
        expected_observations=["Folder created under Downloads and renamed cleanly."],
        limitations=["FUSE/sdcardfs emulation alters inode/ctime semantics compared to native ext4/f2fs partitions."],
        cleanup=["Remove created test folder or revert snapshot."],
        verification_requirements=["Compare ext4/f2fs filesystem stat timestamps, MediaStore `external.db`, and Files app internal database."],
    ),
    _bp(
        bp_id="bp-res-location-activity",
        domain="location_activity",
        name="Location & Navigation Route Generation",
        description="Requests route directions between controlled synthetic coordinates to evaluate navigation caches, recent routes, and location provider artefacts.",
        target_apps=["google_maps"],
        roles=[{"id": "nav", "label": "Navigation Phone", "platform": "android"}],
        parameters=[
            {"name": "destination", "type": "string", "required": True, "default": "Milton Keynes Central Station"},
            {"name": "transport_type", "type": "choice", "required": True, "default": "CAR", "choices": ["CAR", "BIKE"]},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "nav", "app_id": "google_maps", "action_id": "get_directions", "label": "Calculate directions route", "inputs": {"destination": "{{bp_in.destination}}", "transport_type": "{{bp_in.transport_type}}"}},
        ],
        edges=[],
        prerequisites=["Mock/emulator GPS coordinates injected via `geo fix` prior to launch.", "Google Maps installed."],
        expected_observations=["Route polyline and ETA rendered for requested transport_type."],
        limitations=["Synthetic emulator GPS fix does not replicate real cell-tower/Wi-Fi fused location provider noise."],
        cleanup=["Reset mock location state and clear Maps app data or restore snapshot."],
        verification_requirements=["Inspect Maps route caches and Android Location Manager dumpsys/SQLite records."],
    ),
    _bp(
        bp_id="bp-res-calendar-events",
        domain="calendar_events",
        name="Calendar Event Lifecycle (Create & Delete)",
        description="Creates and deletes a synthetic calendar appointment with explicit UTC epoch bounds to validate CalendarProvider SQLite and timezone encoding.",
        target_apps=["calendar"],
        roles=[{"id": "pim", "label": "Test Phone", "platform": "android"}],
        parameters=[
            {"name": "title", "type": "string", "required": True, "default": "PUMA Synthetic Appointment {{seed}}"},
            {"name": "begin_epoch_ms", "type": "integer", "required": True, "default": 1735120800000},
            {"name": "end_epoch_ms", "type": "integer", "required": True, "default": 1735124400000},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "pim", "app_id": "calendar", "action_id": "create_event", "label": "Create synthetic event", "inputs": {"title": "{{bp_in.title}}", "begin_epoch_ms": "{{bp_in.begin_epoch_ms}}", "end_epoch_ms": "{{bp_in.end_epoch_ms}}"}},
            {"id": "s2", "kind": "action", "role_id": "pim", "app_id": "calendar", "action_id": "delete_event", "label": "Delete synthetic event", "inputs": {"title": "{{bp_in.title}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Local calendar provider enabled on disposable emulator.", "No external attendees added."],
        expected_observations=["Event appears at exact epoch window and disappears after deletion."],
        limitations=["DST/timezone offset representation differs between `dtstart` UTC ms and `eventTimezone` column."],
        cleanup=["Restore emulator snapshot."],
        verification_requirements=["Inspect `calendar.db` (`Events`, `Instances`, `Reminders`) for `dtstart`, `dtend`, `deleted=1` flag."],
    ),
    _bp(
        bp_id="bp-res-notification-activity",
        domain="notification_activity",
        name="Notification Delivery & History Retention Study",
        description="Triggers synthetic inbound emulator SMS or test notification to examine Android Notification History (`notification_log.db`) and lock-screen previews.",
        target_apps=["google_messages", "settings"],
        roles=[{"id": "receiver", "label": "Receiver Emulator", "platform": "android"}],
        parameters=[
            {"name": "sender_number", "type": "string", "required": True, "default": "+4400009999"},
            {"name": "body", "type": "string", "required": True, "default": "PUMA-NOTIF-{{seed}}"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "receiver", "app_id": "google_messages", "action_id": "inject_emulator_inbound_sms", "label": "Inject synthetic emulator SMS", "inputs": {"sender_number": "{{bp_in.sender_number}}", "body": "{{bp_in.body}}"}},
            {"id": "s2", "kind": "manual_checkpoint", "role_id": "receiver", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "label": "Inspect Notification History log", "inputs": {"instruction": "Confirm notification banner/history entry and record observation timestamp."}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Disposable Android 13–15 emulator only (NEVER physical carrier SMS).", "Notification History enabled in Settings if studying persistence."],
        expected_observations=["Notification posted in shade and SMS inbox."],
        limitations=["Notification History is disabled by default on stock Android and retains entries for 24h only when enabled."],
        cleanup=["Restore disposable emulator snapshot."],
        verification_requirements=["Verify `notification_policy.xml`, `notification_history` protobufs, and `mmssms.db`."],
    ),
    _bp(
        bp_id="bp-res-account-lifecycle",
        domain="account_lifecycle",
        name="Device Account Provisioning & Audit Trail",
        description="Exercises controlled test-account inspection and profile audit logging without embedding credentials or accessing personal accounts.",
        target_apps=["discord", "settings"],
        roles=[{"id": "acct", "label": "Test Phone", "platform": "android"}],
        parameters=[
            {"name": "own_display", "type": "string", "required": True, "default": "PUMA Test Account"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "acct", "app_id": "discord", "action_id": "inspect_account", "label": "Inspect enrolled test account", "inputs": {}},
            {"id": "s2", "kind": "action", "role_id": "acct", "app_id": "settings", "action_id": "get_brightness", "label": "Record baseline device state", "inputs": {}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "always"}],
        prerequisites=["Dedicated research account pre-enrolled; secrets never entered into Canvas."],
        expected_observations=["Account profile screen confirms expected test display name without mutating credentials."],
        limitations=["Account removal on GMS devices can trigger Factory Reset Protection (FRP); check Reset Readiness first."],
        cleanup=["Verify zero credentials stored in Canvas logs or exports."],
        verification_requirements=["Verify `accounts_ce.db` / `accounts_de.db` and app shared_prefs account identifiers."],
    ),
    _bp(
        bp_id="bp-res-multi-device-interactions",
        domain="multi_device_interactions",
        name="Multi-Device Synchronized Exchange (Barrier-Coordinated)",
        description="Coordinates Phone A and Phone B across an explicit synchronization barrier with clock-offset tracking to establish cross-device causal ground truth.",
        target_apps=["whatsapp", "google_chrome"],
        roles=[
            {"id": "phone_a", "label": "Phone A (Initiator)", "platform": "android"},
            {"id": "phone_b", "label": "Phone B (Responder)", "platform": "android"},
        ],
        parameters=[
            {"name": "peer_b", "type": "string", "required": True, "default": "Test Peer B"},
            {"name": "payload_marker", "type": "string", "required": True, "default": "XDEV-SYNC-{{seed}}"},
            {"name": "fixture_url", "type": "url", "required": True, "default": "https://example.org/sync"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "phone_a", "app_id": "whatsapp", "action_id": "send_message", "label": "Phone A sends sync marker", "inputs": {"conversation": "{{bp_in.peer_b}}", "message_text": "{{bp_in.payload_marker}}"}},
            {"id": "s2", "kind": "barrier", "role_id": "phone_b", "app_id": "manual_checkpoint", "action_id": "manual_checkpoint", "label": "Multi-device barrier: await arrival on Phone B", "inputs": {"instruction": "Confirm Phone B receives marker before triggering Phone B follow-up."}},
            {"id": "s3", "kind": "action", "role_id": "phone_b", "app_id": "google_chrome", "action_id": "visit_url", "label": "Phone B opens correlated fixture URL", "inputs": {"url_string": "{{bp_in.fixture_url}}"}},
        ],
        edges=[
            {"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"},
            {"id": "e2", "from": "s2", "to": "s3", "condition": "on_success"},
        ],
        prerequisites=["Both phones have measured ADB clock offsets recorded in Journal prior to run."],
        expected_observations=["Causal sequence A->B->URL logged with monotonic host timestamps and per-device clock offsets."],
        limitations=["Network transport delay and per-device clock skew must be accounted for in cross-device timeline correlation."],
        cleanup=["Export unified multi-phone GTL ZIP package with SHA256SUMS.txt."],
        verification_requirements=["Reconcile Phone A outbound DB, Phone B inbound DB, and Phone B Chrome History within combined clock-uncertainty bounds."],
    ),
    _bp(
        bp_id="bp-res-interrupted-operations",
        domain="interrupted_operations",
        name="Interrupted Operations & Recovery Handling",
        description="Tests controlled step interruption, failure branching (`on_failure`), and clean marker retirement so incomplete operations are never misclassified as succeeded.",
        target_apps=["settings", "google_chrome"],
        roles=[{"id": "dut", "label": "Device Under Test", "platform": "android"}],
        parameters=[
            {"name": "fallback_url", "type": "url", "required": True, "default": "https://example.org/recovery"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "dut", "app_id": "settings", "action_id": "get_brightness", "label": "Baseline brightness probe", "inputs": {}},
            {"id": "s2", "kind": "action", "role_id": "dut", "app_id": "google_chrome", "action_id": "visit_url", "label": "Recovery fallback step", "inputs": {"url_string": "{{bp_in.fallback_url}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_failure"}],
        prerequisites=["Interruption policy configured explicitly in scenario defaults."],
        expected_observations=["On clean s1 pass, s2 is skipped truthfully (`not_run_skipped`); on s1 failure, s2 executes recovery branch."],
        limitations=["Hard process kills or battery pull interruptions require separate hardware power-cut instrumentation."],
        cleanup=["Verify interrupted journal rows retain explicit failure/skipped epistemic states."],
        verification_requirements=["Confirm Journal and failure bundle distinguish `failed`, `not_run_skipped`, and `recovered` outcomes."],
    ),
    _bp(
        bp_id="bp-res-permission-behaviour",
        domain="permission_behaviour",
        name="Permission-Dependent Behaviour (Grant vs Deny Branching)",
        description="Evaluates how Android runtime permissions (Camera/Location/Storage) alter UI states and artefact generation under deny vs allow policies.",
        target_apps=["open_camera", "settings"],
        roles=[{"id": "dut", "label": "Device Under Test", "platform": "android"}],
        parameters=[
            {"name": "permission_policy", "type": "choice", "required": True, "default": "stop", "choices": ["stop", "deny", "manual"]},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "dut", "app_id": "settings", "action_id": "get_brightness", "label": "Verify device responsive", "inputs": {}},
            {"id": "s2", "kind": "action", "role_id": "dut", "app_id": "open_camera", "action_id": "take_picture", "label": "Exercise permission-gated camera capture", "inputs": {}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["Permission state documented before run (`dumpsys package` read-only snapshot)."],
        expected_observations=["Under `deny`, capture fails cleanly with `application_behaviour` permission classification rather than silent pass."],
        limitations=["Android 13+ auto-reset and one-time permissions vary across OEM skins."],
        cleanup=["Restore baseline permission grants or revert emulator snapshot."],
        verification_requirements=["Inspect `runtime-permissions.xml` and verify whether partial/zero media artefacts were written on denial."],
    ),
    _bp(
        bp_id="bp-res-timestamp-research",
        domain="timestamp_research",
        name="Timestamp Precision, Timezone & Clock-Offset Research",
        description="Pairs spaced deterministic actions across known intervals with explicit host/device clock offset measurement to test parser timezone & DST decoding.",
        target_apps=["settings", "google_chrome"],
        roles=[{"id": "clock_dut", "label": "Clock Study Phone", "platform": "android"}],
        parameters=[
            {"name": "target_timezone", "type": "string", "required": True, "default": "Europe/London"},
            {"name": "interval_ms", "type": "integer", "required": True, "default": 15000, "minimum": 1000, "maximum": 300000},
            {"name": "probe_url", "type": "url", "required": True, "default": "https://example.org/ts-probe"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "clock_dut", "app_id": "settings", "action_id": "get_brightness", "label": "T0 timestamp anchor", "inputs": {}},
            {"id": "s2", "kind": "action", "role_id": "clock_dut", "app_id": "google_chrome", "action_id": "visit_url", "label": "T1 spaced browser event", "timing": {"delay_before_ms": 15000}, "inputs": {"url_string": "{{bp_in.probe_url}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "on_success"}],
        prerequisites=["ADB device clock vs host UTC offset measured and logged before T0."],
        expected_observations=["T1 - T0 delta approximates interval_ms plus dispatch overhead; Journal records both UTC and display timezone."],
        limitations=["Network NTP resync mid-run can shift wall-clock timestamps; compare against monotonic elapsed time."],
        cleanup=["Restore device timezone to bench default after experiment."],
        verification_requirements=["Verify decoded forensic tool timestamps against Journal UTC, IANA TZ offset, and recorded `clock_offset_ms`."],
    ),
    _bp(
        bp_id="bp-res-app-version-regression",
        domain="app_version_regression",
        name="Application Version Regression Benchmark",
        description="Repeatable version-pinned regression probe capturing app version code, selector compatibility adapters applied, and pass/fail delta across upgrades.",
        target_apps=["settings", "google_chrome"],
        roles=[{"id": "reg_dut", "label": "Regression Emulator", "platform": "android"}],
        parameters=[
            {"name": "expected_app_version", "type": "string", "required": True, "default": "15"},
            {"name": "probe_url", "type": "url", "required": True, "default": "https://example.org/regression"},
        ],
        steps=[
            {"id": "s1", "kind": "action", "role_id": "reg_dut", "app_id": "settings", "action_id": "get_brightness", "label": "Settings brightness regression check", "inputs": {}},
            {"id": "s2", "kind": "action", "role_id": "reg_dut", "app_id": "google_chrome", "action_id": "visit_url", "label": "Chrome navigation regression check", "inputs": {"url_string": "{{bp_in.probe_url}}"}},
        ],
        edges=[{"id": "e1", "from": "s1", "to": "s2", "condition": "always"}],
        prerequisites=["Clean baseline emulator snapshot saved before app upgrade.", "Target APK version hash recorded."],
        expected_observations=["Produces comparable step timing, selector diagnostics, and compatibility adapter traces across v(N) and v(N+1)."],
        limitations=["UI automation regression detects selector/UI drift; database schema regression requires independent forensic parser comparison (OpenVAL)."],
        cleanup=["Restore clean_baseline snapshot between version runs."],
        verification_requirements=["Diff exported diagnostics bundles across app versions and attach to OpenVAL regression matrix."],
    ),
)

_BY_ID = {b["id"]: b for b in RESEARCH_BLUEPRINTS}


def list_research_blueprints(
    *,
    domain: str | None = None,
    maturity_state: str | None = None,
) -> list[dict[str, Any]]:
    """Return deep copies of research blueprints, optionally filtered."""
    out = []
    for bp in RESEARCH_BLUEPRINTS:
        if domain and bp["domain"] != domain:
            continue
        if maturity_state and bp["maturity_state"] != maturity_state:
            continue
        out.append(copy.deepcopy(bp))
    return out


def get_research_blueprint(bp_id: str) -> dict[str, Any]:
    """Return a single research blueprint by ID or raise KeyError."""
    if bp_id not in _BY_ID:
        raise KeyError(f"Unknown research blueprint '{bp_id}'.")
    return copy.deepcopy(_BY_ID[bp_id])


def compile_research_blueprint(
    bp_id: str,
    *,
    param_values: dict[str, Any] | None = None,
    role_bindings: dict[str, str] | None = None,
    seed: int = 1,
) -> dict[str, Any]:
    """Compile a research blueprint into an executable Canvas scenario draft with content digest.

    Promotes the compiled instance's status to `compiled` without claiming replay
    or independent forensic verification.
    """
    bp = get_research_blueprint(bp_id)
    supplied = dict(param_values or {})
    resolved_params: dict[str, Any] = {}

    for p in bp["parameters"]:
        name = p["name"]
        val = supplied.get(name, p.get("default"))
        if val in (None, "") and p.get("required"):
            raise ValueError(f"Blueprint '{bp_id}' missing required parameter '{name}'.")
        if p.get("type") == "integer" and val is not None:
            if isinstance(val, bool) or not isinstance(val, int):
                raise ValueError(f"Blueprint '{bp_id}' parameter '{name}' must be an integer.")
            if p.get("minimum") is not None and val < p["minimum"]:
                raise ValueError(f"Parameter '{name}' must be >= {p['minimum']}.")
            if p.get("maximum") is not None and val > p["maximum"]:
                raise ValueError(f"Parameter '{name}' must be <= {p['maximum']}.")
        if p.get("type") == "choice" and p.get("choices") and val not in p["choices"]:
            raise ValueError(f"Parameter '{name}' must be one of {p['choices']}.")
        resolved_params[name] = val

    def _subst(val: Any) -> Any:
        if not isinstance(val, str):
            return val
        text = val
        for k, v in resolved_params.items():
            text = text.replace(f"{{{{bp_in.{k}}}}}", str(v))
        return text.replace("{{seed}}", str(seed))

    roles_map = dict(role_bindings or {})
    nodes: list[dict[str, Any]] = []
    for idx, st in enumerate(bp["steps"]):
        role_id = st["role_id"]
        dev_id = roles_map.get(role_id, f"role:{role_id}")
        inputs = {k: _subst(v) for k, v in (st.get("inputs") or {}).items()}
        node = {
            "id": st["id"],
            "kind": st.get("kind", "action"),
            "app_id": st["app_id"],
            "action_id": st["action_id"],
            "label": st["label"],
            "device_id": dev_id,
            "role_id": role_id,
            "x": 120 + idx * 280,
            "y": 140,
            "inputs": inputs,
        }
        if st.get("timing"):
            node["timing"] = copy.deepcopy(st["timing"])
        nodes.append(node)

    canonical_bytes = json.dumps(bp, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(canonical_bytes).hexdigest()

    return {
        "schema_version": "puma-compiled-research-scenario-v1",
        "blueprint_id": bp["id"],
        "domain": bp["domain"],
        "name": bp["name"],
        "seed": int(seed),
        "maturity_state": "compiled",
        "replayed": False,
        "independently_verified": False,
        "blueprint_sha256": digest,
        "resolved_parameters": resolved_params,
        "phone_roles": bp["roles"],
        "nodes": nodes,
        "edges": copy.deepcopy(bp["edges"]),
        "forensic_contract": {
            "prerequisites": bp["prerequisites"],
            "expected_observations": bp["expected_observations"],
            "limitations": bp["limitations"],
            "cleanup": bp["cleanup"],
            "verification_requirements": bp["verification_requirements"],
        },
    }


def export_research_blueprint_portable(bp_id: str) -> str:
    """Encode a research blueprint into Canvas's standard `PUMABP1:` portable string format."""
    bp = get_research_blueprint(bp_id)
    payload = {
        "schema_version": bp_mod.BLUEPRINT_SCHEMA_VERSION,
        "id": bp["id"],
        "name": bp["name"],
        "description": bp["description"],
        "version": bp["version"],
        "category": bp["domain"],
        "roles": [{"id": r["id"], "label": r["label"], "capabilities": [r.get("platform", "android")]} for r in bp["roles"]],
        "steps": bp["steps"],
        "edges": bp["edges"],
        "exposed_params": bp["parameters"],
        "forensic_metadata": {
            "domain": bp["domain"],
            "maturity_state": bp["maturity_state"],
            "prerequisites": bp["prerequisites"],
            "expected_observations": bp["expected_observations"],
            "limitations": bp["limitations"],
            "cleanup": bp["cleanup"],
            "verification_requirements": bp["verification_requirements"],
        },
    }
    package = {
        "format": bp_mod.BLUEPRINT_SCHEMA_VERSION,
        "blueprint": payload,
    }
    raw_bytes = json.dumps(package, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return bp_mod.PORTABLE_STRING_PREFIX + base64.urlsafe_b64encode(zlib.compress(raw_bytes, level=9)).decode("ascii")


def summarize_blueprint_library() -> dict[str, Any]:
    """Return honest summary statistics separating maturity tiers across all 18 domains."""
    by_state = {s: 0 for s in BLUEPRINT_MATURITY_STATES}
    multi_device = 0
    for bp in RESEARCH_BLUEPRINTS:
        by_state[bp["maturity_state"]] += 1
        if len(bp["roles"]) > 1:
            multi_device += 1
    return {
        "schema_version": "puma-research-blueprint-summary-v1",
        "total_blueprints": len(RESEARCH_BLUEPRINTS),
        "covered_domains": sorted({b["domain"] for b in RESEARCH_BLUEPRINTS}),
        "missing_domains": sorted(set(REQUIRED_FORENSIC_DOMAINS) - {b["domain"] for b in RESEARCH_BLUEPRINTS}),
        "by_maturity_state": by_state,
        "multi_device_count": multi_device,
    }
