"""Application Integration Offensive — 21-Application Forensic Capability Audit & Maturity Matrix.

Ground-truth status separated strictly by evidence provenance:
  - upstream_pinned_7_1_0 : Declared in NFI PUMA 7.1.0 pinned native catalogue.
  - local_research_impl   : Implemented in local research branches (not in native 7.1.0 distribution).
  - candidate_documented  : Documented candidate adapter in Canvas (zero physical acceptance claimed).
  - blocked_or_gated      : Requires dedicated E2EE/account bench or hardware capability.

Never claims physical acceptance from synthetic, dry-run, or emulator tests.
"""

from __future__ import annotations

from typing import Any

CAPABILITY_TIERS = (
    "upstream_pinned_7_1_0",
    "local_research_impl",
    "candidate_documented",
    "blocked_or_gated",
)

# Evidence-grounded audit of all 21 target Android applications.
TARGET_21_APPLICATIONS: tuple[dict[str, Any], ...] = (
    {
        "id": "whatsapp",
        "name": "WhatsApp",
        "category": "messaging",
        "android_packages": ["com.whatsapp"],
        "tier": "upstream_pinned_7_1_0",
        "native_pinned_actions": 38,
        "local_research_actions": 40,
        "physical_acceptance": "historical_bounded_drift",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_explicit_intent_launch"],
        "supported_workflows": ["send_message", "reply_to_message", "forward_message", "send_media", "group_ops", "sent_tick_check"],
        "missing_actions": ["edit_sent_message", "delete_for_everyone_verify", "disappearing_timer_toggle", "reaction_emoji_toggle", "voice_note_record", "poll_create"],
        "unsupported_states": ["biometric_app_lock", "backup_restore_prompt", "linked_companion_qr", "meta_ai_onboarding_sheet"],
        "brittle_selectors": [
            "Conversation send button content-desc changes across locales and Meta A/B experiments.",
            "Single/double tick icon content-desc varies between Android 13 and Android 15 builds.",
            "Attachment picker bottom sheet switched from grid icons to Material 3 sheets in 2.24.x.",
        ],
        "blockers": ["Requires pre-enrolled dedicated research SIM/account (no personal accounts)."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "signal",
        "name": "Signal",
        "category": "messaging",
        "android_packages": ["org.thoughtcrime.securesms"],
        "tier": "candidate_documented",
        "native_pinned_actions": 0,
        "local_research_actions": 0,
        "physical_acceptance": "not_verified",
        "automation_mechanisms": ["appium_uiautomator2_candidate", "android_intent_send", "adb_read_only_package_probe"],
        "supported_workflows": [],
        "missing_actions": ["open_conversation", "send_message", "edit_message", "delete_for_everyone", "set_disappearing_timer", "send_attachment", "create_group", "inspect_safety_number"],
        "unsupported_states": ["signal_pin_challenge", "screen_security_flag_secure", "registration_captcha", "backup_passphrase_prompt"],
        "brittle_selectors": [
            "FLAG_SECURE enabled by default blocks ADB/Appium screenshots unless explicitly disabled in test-bench Signal Privacy settings.",
            "Compose fragment resource-ids refactored across Signal 7.x Jetpack Compose migration.",
        ],
        "blockers": ["Requires dedicated test phone number registration and test-bench disabling of Screen Security for screenshot capture."],
        "emulator_suitability": "candidate_with_test_account",
    },
    {
        "id": "telegram",
        "name": "Telegram",
        "category": "messaging",
        "android_packages": ["org.telegram.messenger", "org.telegram.messenger.web"],
        "tier": "upstream_pinned_7_1_0",
        "native_pinned_actions": 17,
        "local_research_actions": 18,
        "physical_acceptance": "historical_bounded_drift",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["send_message", "open_conversation", "group_create", "media_send"],
        "missing_actions": ["edit_message", "delete_message_both_sides", "start_secret_chat", "schedule_message", "pin_message", "export_chat_check"],
        "unsupported_states": ["two_step_cloud_password", "premium_upsell_modal", "passcode_lock"],
        "brittle_selectors": [
            "Telegram renders chat list and message cells via custom Android Canvas Views (RecyclerView items without standard child resource-ids).",
            "Secret chat timer UI uses custom drawables requiring accessibility content-desc fallbacks.",
        ],
        "blockers": ["Custom View rendering limits deep node introspection; requires dedicated test account."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "messenger",
        "name": "Messenger",
        "category": "messaging",
        "android_packages": ["com.facebook.orca"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 13,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["open_conversation", "send_message", "search_contact"],
        "missing_actions": ["edit_message", "unsend_message", "e2ee_pin_backup_verify", "vanish_mode_toggle", "send_media_attachment", "voice_clip"],
        "unsupported_states": ["e2ee_pin_migration_interstitial", "meta_account_centre_prompt", "chat_head_overlay"],
        "brittle_selectors": [
            "Litho UI framework strips stable resource-ids on feed and thread rows; relies on content-desc and bounds heuristics.",
            "Frequent server-driven UI experiments alter compose bar layout without APK version bump.",
        ],
        "blockers": ["Requires dedicated test Meta account; server-side A/B UI flags cause selector drift."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "instagram",
        "name": "Instagram",
        "category": "social",
        "android_packages": ["com.instagram.android"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 14,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["search_users", "browse_feed", "send_dm", "inspect_profile"],
        "missing_actions": ["unsend_dm", "send_disappearing_photo", "create_story_draft", "comment_and_delete", "save_bookmark_collection"],
        "unsupported_states": ["login_challenge_checkpoint", "notification_priming_dialog", "reels_autoplay_overlay"],
        "brittle_selectors": [
            "Direct inbox tab icon location shifts between top-right and bottom-nav across builds.",
            "Feed item containers dynamically recycle resource-ids.",
        ],
        "blockers": ["Strict anti-automation account checkpoints; test accounts only."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "snapchat",
        "name": "Snapchat",
        "category": "social",
        "android_packages": ["com.snapchat.android"],
        "tier": "upstream_pinned_7_1_0",
        "native_pinned_actions": 4,
        "local_research_actions": 9,
        "physical_acceptance": "historical_bounded_drift",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["send_message", "send_snap", "get_profile_info"],
        "missing_actions": ["save_chat_in_thread", "unsave_chat", "delete_chat_message", "view_snap_receipt", "set_retention_24h", "send_media_from_memories"],
        "unsupported_states": ["camera_permission_blocking_screen", "bitmoji_upsell", "snap_plus_banner", "unknown_runtime_state"],
        "brittle_selectors": [
            "OpenGL/camera-first launch surface causes intermittent Unknown State mismatches when camera HAL is slow.",
            "Chat navigation tabs use custom views sensitive to display density.",
        ],
        "blockers": ["Camera HAL required on emulator; Play Integrity/device attestation can block test logins."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "discord",
        "name": "Discord",
        "category": "messaging",
        "android_packages": ["com.discord"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 23,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["open_direct_messages", "send_message", "edit_message", "delete_message", "inspect_account", "inspect_notifications"],
        "missing_actions": ["attach_local_file", "create_thread", "add_reaction", "voice_channel_join_leave", "search_in_channel"],
        "unsupported_states": ["nitro_promo_sheet", "captcha_anti_spam_modal", "age_gate_dialog"],
        "brittle_selectors": [
            "React Native mobile rewrite changed accessibility labels across 2024–2026 releases.",
            "Server/DM drawer swipe targets vary by gesture-navigation bar height.",
        ],
        "blockers": ["Requires dedicated test Discord account; writes_authorized safety gate mandatory."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "tiktok",
        "name": "TikTok",
        "category": "social",
        "android_packages": ["com.zhiliaoapp.musically"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 17,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["browse_feed", "search_videos", "inspect_profile", "bookmark_video"],
        "missing_actions": ["send_dm_to_test_peer", "comment_and_delete", "draft_video_save", "clear_watch_history"],
        "unsupported_states": ["interest_picker_onboarding", "puzzle_captcha", "cookie_consent_region_modal"],
        "brittle_selectors": [
            "Obfuscated single-letter/short resource-ids change on nearly every APK build.",
            "Full-screen video player intercepts swipe gestures unless timed cleanly.",
        ],
        "blockers": ["Heavy obfuscation and anti-bot captchas on emulator IPs."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "facebook",
        "name": "Facebook",
        "category": "social",
        "android_packages": ["com.facebook.katana"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 9,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph"],
        "supported_workflows": ["browse_feed", "search_people", "inspect_profile"],
        "missing_actions": ["create_private_test_post", "edit_delete_post", "save_item", "view_activity_log", "group_post"],
        "unsupported_states": ["meta_login_approval", "contact_sync_prompt", "reels_tab_hijack"],
        "brittle_selectors": [
            "Litho-rendered feed lacks stable XML resource-ids; depends on content-desc matching.",
        ],
        "blockers": ["Requires dedicated test account; aggressive checkpointing on virtual devices."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "google_chrome",
        "name": "Google Chrome",
        "category": "browser",
        "android_packages": ["com.android.chrome"],
        "tier": "upstream_pinned_7_1_0",
        "native_pinned_actions": 6,
        "local_research_actions": 14,
        "physical_acceptance": "historical_bounded_drift",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_view_intent", "controlled_local_fixture_http"],
        "supported_workflows": ["visit_url", "visit_url_new_tab", "get_current_url", "is_page_title"],
        "missing_actions": ["visit_url_incognito", "add_delete_bookmark", "download_file_verify_sha", "clear_browsing_data_scoped", "inspect_history_list", "form_autofill_submission"],
        "unsupported_states": ["first_run_sign_in_fre", "enhanced_ad_privacy_dialog", "default_browser_prompt", "tab_group_grid_change"],
        "brittle_selectors": [
            "Omnibox resource-id url_bar stays stable, but tab switcher grid and incognito toggle vary between Chrome 125–157.",
            "Android 15 FRE sign-in sheet adds extra dismissal step before url_bar appears.",
        ],
        "blockers": ["None for local HTTP fixture testing on disposable AVDs."],
        "emulator_suitability": "emulator_ready",
    },
    {
        "id": "firefox",
        "name": "Firefox",
        "category": "browser",
        "android_packages": ["org.mozilla.firefox"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 22,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_view_intent", "controlled_local_fixture_http"],
        "supported_workflows": ["visit_url", "visit_url_private", "bookmark", "download_pdf", "history", "collection", "tab_switching"],
        "missing_actions": ["export_login_state_check", "install_extension_audit", "dns_over_https_toggle"],
        "unsupported_states": ["onboarding_carousel_v2", "notification_permission_sheet", "privacy_notice_update"],
        "brittle_selectors": [
            "Toolbar redesign (bottom vs top address bar) changes toolbar_wrapper coordinates across Fenix releases.",
        ],
        "blockers": ["None for local HTTP fixture testing on disposable AVDs."],
        "emulator_suitability": "emulator_ready",
    },
    {
        "id": "opera",
        "name": "Opera",
        "category": "browser",
        "android_packages": ["com.opera.browser"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 18,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_view_intent"],
        "supported_workflows": ["visit_url", "visit_url_private", "bookmark", "history", "search"],
        "missing_actions": ["toggle_built_in_vpn_state", "download_file_verify", "speed_dial_pin_unpin"],
        "unsupported_states": ["aria_ai_onboarding", "data_consent_modal", "news_feed_interstitial"],
        "brittle_selectors": [
            "Bottom action bar and private tab pill ids shift on major Opera UI refreshes.",
        ],
        "blockers": ["None for local fixture URLs on disposable AVDs."],
        "emulator_suitability": "emulator_ready",
    },
    {
        "id": "google_maps",
        "name": "Google Maps",
        "category": "location",
        "android_packages": ["com.google.android.apps.maps"],
        "tier": "upstream_pinned_7_1_0",
        "native_pinned_actions": 6,
        "local_research_actions": 25,
        "physical_acceptance": "historical_bounded_drift",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_geo_intent", "emulator_geo_fix_gpx"],
        "supported_workflows": ["search_place", "get_directions", "start_navigation", "start_route"],
        "missing_actions": ["save_place_to_list", "drop_pin_coordinates", "share_location_link_preview", "download_offline_area_check", "clear_recent_searches"],
        "unsupported_states": ["location_accuracy_dialog", "sign_in_prompt", "timeline_cloud_migration_sheet"],
        "brittle_selectors": [
            "Directions transport mode icons (CAR/BIKE/WALK) rely on content-desc strings that vary by locale.",
            "Bottom sheet peek heights differ across screen aspect ratios.",
        ],
        "blockers": ["Requires Play Services and mock/emulator GPS fixture (`geo fix`) for reproducible coordinates."],
        "emulator_suitability": "emulator_ready_with_gapps",
    },
    {
        "id": "gmail",
        "name": "Gmail",
        "category": "mail",
        "android_packages": ["com.google.android.gm"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 19,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_mailto_intent"],
        "supported_workflows": ["compose_draft", "open_draft", "attach_file", "send_email", "search_mail"],
        "missing_actions": ["delete_draft", "move_to_trash_and_empty", "star_unstar_thread", "download_attachment_check", "label_apply"],
        "unsupported_states": ["meet_tab_prompt", "smart_features_consent", "account_reauth_banner"],
        "brittle_selectors": [
            "Compose FAB and Send button resource-ids remain fairly stable (`compose_button`, `send`), while attachment picker follows Android Photo Picker changes on API 33+.",
        ],
        "blockers": ["Requires dedicated test mailbox account (never personal email)."],
        "emulator_suitability": "account_gated",
    },
    {
        "id": "google_photos",
        "name": "Google Photos",
        "category": "media",
        "android_packages": ["com.google.android.apps.photos"],
        "tier": "candidate_documented",
        "native_pinned_actions": 0,
        "local_research_actions": 0,
        "physical_acceptance": "not_verified",
        "automation_mechanisms": ["appium_uiautomator2_candidate", "android_mediastore_fixture", "adb_read_only_media_probe"],
        "supported_workflows": [],
        "missing_actions": ["open_library_folder", "inspect_photo_exif_details", "favorite_photo", "move_to_bin", "restore_from_bin", "create_local_album", "search_media_caption"],
        "unsupported_states": ["backup_sync_opt_in_sheet", "storage_full_upsell", "face_grouping_consent"],
        "brittle_selectors": [
            "Photo grid uses custom recycler tiles whose content-desc embeds formatted date/time strings.",
            "Info/EXIF swipe-up sheet layout differs between Photos 6.x and 7.x.",
        ],
        "blockers": ["Local-only mode (`Use without an account`) works cleanly on emulators with synthetic EXIF fixtures; cloud sync requires test account."],
        "emulator_suitability": "emulator_ready_local_mode",
    },
    {
        "id": "files_by_google",
        "name": "Files by Google",
        "category": "files",
        "android_packages": ["com.google.android.apps.nbu.files"],
        "tier": "local_research_impl",
        "native_pinned_actions": 0,
        "local_research_actions": 20,
        "physical_acceptance": "local_research_only",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "adb_fixture_push_and_hash"],
        "supported_workflows": ["create_folder", "search_file", "rename_file", "copy_file", "move_file", "compress_files", "extract_zip", "move_to_bin", "restore_from_bin"],
        "missing_actions": ["safe_folder_pin_create_audit", "permanent_delete_from_bin", "inspect_file_info_size"],
        "unsupported_states": ["all_files_access_permission_prompt", "clean_tab_onboarding"],
        "brittle_selectors": [
            "Overflow menu labels ('Move to Trash' vs 'Move to Bin') vary between en-US and en-GB locales.",
        ],
        "blockers": ["None for local storage fixtures on disposable AVDs."],
        "emulator_suitability": "emulator_ready",
    },
    {
        "id": "contacts",
        "name": "Contacts",
        "category": "pim",
        "android_packages": ["com.google.android.contacts", "com.android.contacts"],
        "tier": "candidate_documented",
        "native_pinned_actions": 0,
        "local_research_actions": 0,
        "physical_acceptance": "not_verified",
        "automation_mechanisms": ["appium_uiautomator2_candidate", "android_contacts_intent", "adb_content_provider_read_only"],
        "supported_workflows": [],
        "missing_actions": ["create_contact", "edit_contact_fields", "search_contact", "star_contact", "delete_contact", "export_vcf_fixture", "import_vcf_fixture"],
        "unsupported_states": ["default_account_picker_dialog", "contacts_permission_prompt", "merge_duplicates_banner"],
        "brittle_selectors": [
            "AOSP Contacts (`com.android.contacts`) vs Google Contacts (`com.google.android.contacts`) use distinct resource-id prefixes for Save/FAB buttons.",
        ],
        "blockers": ["None on disposable AVDs using device-local contact storage (zero cloud sync)."],
        "emulator_suitability": "emulator_ready",
    },
    {
        "id": "calendar",
        "name": "Calendar",
        "category": "pim",
        "android_packages": ["com.google.android.calendar", "com.android.calendar"],
        "tier": "candidate_documented",
        "native_pinned_actions": 0,
        "local_research_actions": 0,
        "physical_acceptance": "not_verified",
        "automation_mechanisms": ["appium_uiautomator2_candidate", "android_calendar_insert_intent", "adb_content_provider_read_only"],
        "supported_workflows": [],
        "missing_actions": ["create_event", "edit_event_time_location", "add_reminder_alert", "search_event", "delete_event", "create_recurring_event"],
        "unsupported_states": ["first_run_welcome_pager", "calendar_permission_prompt", "google_account_required_wall"],
        "brittle_selectors": [
            "Date/time Material pickers differ between API 33 and API 35.",
            "Google Calendar requires either a test account or local calendar provider; AOSP/Etar works offline.",
        ],
        "blockers": ["Offline local calendar provider or disposable test account required for persistence."],
        "emulator_suitability": "emulator_ready_local_provider",
    },
    {
        "id": "google_messages",
        "name": "Native Messaging (SMS/RCS)",
        "category": "messaging",
        "android_packages": ["com.google.android.apps.messaging", "com.android.messaging"],
        "tier": "candidate_documented",
        "native_pinned_actions": 0,
        "local_research_actions": 0,
        "physical_acceptance": "not_verified",
        "automation_mechanisms": ["appium_uiautomator2_candidate", "android_sendto_intent", "emulator_console_sms_inject"],
        "supported_workflows": [],
        "missing_actions": ["start_sms_conversation", "compose_sms_draft", "receive_simulated_emulator_sms", "search_messages", "archive_conversation", "delete_message_thread", "block_spam_check"],
        "unsupported_states": ["rcs_chat_features_prompt", "default_sms_app_dialog", "sign_in_google_messages_prompt"],
        "brittle_selectors": [
            "Google Messages (`com.google.android.apps.messaging`) compose field and send button IDs differ from AOSP Messaging (`com.android.messaging`).",
        ],
        "blockers": ["NEVER send real carrier SMS; use Android emulator console (`emu sms send`) exclusively for inbound synthetic SMS tests."],
        "emulator_suitability": "emulator_ready_console_sms",
    },
    {
        "id": "native_camera",
        "name": "Native Camera (Open Camera / Google Camera / AOSP)",
        "category": "media",
        "android_packages": ["net.sourceforge.opencamera", "com.google.android.GoogleCamera", "com.android.camera2"],
        "tier": "upstream_pinned_7_1_0",
        "native_pinned_actions": 4,
        "local_research_actions": 4,
        "physical_acceptance": "historical_bounded_drift",
        "automation_mechanisms": ["appium_uiautomator2_stategraph", "android_image_capture_intent", "emulator_virtual_scene_camera"],
        "supported_workflows": ["take_picture", "take_video"],
        "missing_actions": ["toggle_location_exif_tag", "switch_front_rear_lens", "inspect_dcim_file_and_exif", "burst_capture", "delete_captured_media"],
        "unsupported_states": ["camera_mic_location_permission_chain", "storage_access_framework_prompt", "low_storage_warning"],
        "brittle_selectors": [
            "OEM camera packages vary by vendor (Motorola, Pixel, Samsung); Open Camera offers the most stable open-source selectors across devices.",
        ],
        "blockers": ["Emulator virtual scene camera supported for synthetic verification; real lens EXIF requires dedicated physical test device."],
        "emulator_suitability": "emulator_ready_virtual_scene",
    },
    {
        "id": "android_files",
        "name": "Native File Management (DocumentsUI / Android Files)",
        "category": "files",
        "android_packages": ["com.google.android.documentsui", "com.android.documentsui"],
        "tier": "candidate_documented",
        "native_pinned_actions": 0,
        "local_research_actions": 0,
        "physical_acceptance": "not_verified",
        "automation_mechanisms": ["appium_uiautomator2_candidate", "android_open_document_intent", "adb_fixture_push_and_hash"],
        "supported_workflows": [],
        "missing_actions": ["open_downloads", "create_directory", "rename_document", "copy_move_document", "delete_document", "search_documents", "sort_by_modified_timestamp"],
        "unsupported_states": ["scoped_storage_folder_restriction", "sd_card_unmounted_state", "empty_downloads_placeholder"],
        "brittle_selectors": [
            "Package name is `com.google.android.documentsui` on GMS builds vs `com.android.documentsui` on AOSP builds.",
            "Navigation drawer toggle content-desc varies between 'Show roots' and 'Open navigation drawer'.",
        ],
        "blockers": ["None — built into every Android 13–15 emulator and handset with zero account requirement."],
        "emulator_suitability": "emulator_ready",
    },
)


def list_application_audits(
    *,
    category: str | None = None,
    tier: str | None = None,
) -> list[dict[str, Any]]:
    """Return deep copies of audited target applications, optionally filtered."""
    out: list[dict[str, Any]] = []
    for entry in TARGET_21_APPLICATIONS:
        if category and entry["category"] != category:
            continue
        if tier and entry["tier"] != tier:
            continue
        out.append(dict(entry))
    return out


def get_application_audit(app_id: str) -> dict[str, Any]:
    """Return a single application audit by ID or raise KeyError."""
    key = str(app_id or "").strip().lower()
    for entry in TARGET_21_APPLICATIONS:
        if entry["id"] == key:
            return dict(entry)
    raise KeyError(f"Unknown target application '{app_id}'.")


def build_capability_maturity_matrix() -> dict[str, Any]:
    """Compute summary counts and honest maturity breakdown across all 21 applications."""
    by_tier: dict[str, int] = {t: 0 for t in CAPABILITY_TIERS}
    by_category: dict[str, int] = {}
    emulator_ready = 0
    total_missing_actions = 0
    for app in TARGET_21_APPLICATIONS:
        by_tier[app["tier"]] = by_tier.get(app["tier"], 0) + 1
        by_category[app["category"]] = by_category.get(app["category"], 0) + 1
        if str(app["emulator_suitability"]).startswith("emulator_ready"):
            emulator_ready += 1
        total_missing_actions += len(app["missing_actions"])
    return {
        "schema_version": "puma-ecosystem-app-matrix-v1",
        "total_target_applications": len(TARGET_21_APPLICATIONS),
        "by_tier": by_tier,
        "by_category": by_category,
        "emulator_ready_count": emulator_ready,
        "total_identified_missing_actions": total_missing_actions,
        "physical_acceptance_claimed_from_synthetic": False,
        "applications": list_application_audits(),
    }
