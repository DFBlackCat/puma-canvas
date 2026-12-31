# Upstream pumapy parity gap register

Baseline commit: `cb0be0c1a1bc09d79a8c272966c8bd0ffa078b1a`
Pinned upstream source: `NetherlandsForensicInstitute/puma` (`pumapy==7.1.0`, commit `2692ddc896c624d12ea8f8c877948992375cb877`)
Audit date: 31 December 2026

This register records every verified pre-fix gap discovered by running `action_catalog.definitions()`, `action_catalog.full_registry()`, `action_catalog.validate_steps()`, `compile_node_config()`, and `action_catalog.build_node_instruction_summary()` against all 94 Python files in pinned `pumapy==7.1.0`. Machine-readable outputs are stored in [PUMAPY_API_INVENTORY.json](PUMAPY_API_INVENTORY.json), [PUMAPY_PARAMETER_MATRIX.csv](PUMAPY_PARAMETER_MATRIX.csv), and [PUMAPY_WORKFLOW_MATRIX.csv](PUMAPY_WORKFLOW_MATRIX.csv). Note that `PUMAPY_WORKFLOW_MATRIX.csv` is preserved as the pre-fix `cb0be0c` baseline snapshot (`exposed_partial`, `missing_from_catalog`, `missing_from_runner`, and `canvas_preset_id=None`), whereas `PUMAPY_API_INVENTORY.json` holds the post-fix `0.9.0-rc.5` coverage (`207` of `207` eligible operations covered).

## Summary denominators

| Metric | Value | Notes |
| --- | --- | --- |
| Upstream Python files audited | 94 | Byte-for-byte SHA-256 identical to installed `pumapy==7.1.0` |
| Live `inspect.signature` checks | 545 | Zero mismatches against abstract syntax tree extraction |
| Starter inventory CSV cross-check | 261 of 261 matched | Zero missing rows (150 Android, 102 iOS, nine shared base) |
| Raw operations catalogued | 578 | Includes actions, constructors, aliases, backing methods, helpers, and deprecated classes |
| Eligible operations | 207 | 184 app actions, 14 verification predicates, and nine shared driver location/route methods |
| Eligible operations covered | 160 | Status `exposed_complete` with no detected schema or validation defect |
| Eligible operations unresolved | 47 | Eight missing iOS methods, nine missing driver methods, and 30 `exposed_partial` operations |
| Upstream apps absent from register | 0 | All 12 Android app directories and 10 iOS app directories are present in `docs/puma_app_capabilities.json` |
| Parameter matrix rows | 921 | Covers action parameters, constructor options, driver options, and alias/excluded traceability |
| Workflow matrix rows | 17 | Multi-step stateful flows across Android, iOS, and shared driver APIs |

## Disposition summary for non-eligible operations

| Denominator class | Count | Disposition | Rationale |
| --- | --- | --- | --- |
| `eligible_constructor_option` | 21 | `covered` | App constructors mapped via `session_fields`, `native_session_defaults`, or package metadata |
| `alias_deduplicated` | 35 | `alias_traced` | `telegram_web` (17 methods) aliases `telegram` via `telegram_web_version=True`; driver platform entries (18 rows) alias `PumaDriver` |
| `private_backing_deduplicated` | 4 | `alias_traced` | Private `@action` methods (`settings._set_brightness`, `settings._set_screen_timeout`, `slack._send_picture`, `slack._get_messages`) back public wrappers |
| `legacy_deprecated_excluded` | 50 | `deferred_legacy` | 33 `whatsapp_business` legacy methods plus constructor (deprecated since PUMA 3.0.0) and 16 `AndroidAppiumActions` methods |
| `driver_plumbing_excluded` | 63 | `internal_non_user_facing` | Low-level Appium clicks, keycodes, XPath queries, and recording plumbing on `PumaDriver`, `AndroidPumaDriver`, and `IOSPumaDriver` |
| `framework_internal_excluded` | 195 | `internal_non_user_facing` | `StateGraph` internals, state classes, pop-up handlers, `RouteSimulator` internals, `ocr`, `locators`, `xpath_utils`, `video_utils`, `wait`, `gtl_logging`, and five `WhatsAppCommon` helpers |
| `unsafe_or_dev_only_excluded` | 3 | `internal_non_user_facing` | Developer template and visual debugging helpers (`debug.show_elements_as_picture_popups` and `TemplateApp`) |

## Ranked pre-fix gaps

### Critical impact

| Gap ID | Affected operations | Observed pre-fix behaviour on `cb0be0c` | Verified counterexample | Upstream source reference |
| --- | --- | --- | --- | --- |
| GAP-C01 | Eight undecorated public iOS methods (`ios:ios_app_store:uninstall_app`, `ios:ios_apple_maps:end_navigation`, `ios:ios_apple_maps:start_route`, `ios:ios_apple_maps:stop_route`, `ios:ios_whatsapp:group_exists`, `ios:ios_whatsapp:in_connected_call`, `ios:ios_whatsapp:answer_call`, `ios:ios_whatsapp:decline_call`) | `_local_ios_definitions()` in `action_catalog.py` filters strictly for `@action` decorators and omits all undecorated public methods | `action_catalog.definitions()` omits all eight methods; `validate_steps()` reports each as unavailable | [app_store.py#L305](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/ios/app_store/app_store.py#L305), [apple_maps.py#L153](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/ios/apple_maps/apple_maps.py#L153), [whatsapp.py#L1029](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/ios/whatsapp/whatsapp.py#L1029) |
| GAP-C02 | Nine shared `PumaDriver` location and route methods (`set_location`, `reset_location`, `start_route_with_points`, `start_route_with_gpx`, `start_route_with_queries`, `update_route_speed`, `is_route_finished`, `wait_until_route_finished`, `stop_route`) | None of the nine shared driver methods exist in `action_catalog.definitions()` or `action_runner.py` | No Canvas action or runner command can invoke `set_location`, GPX/point/query routes, speed updates, completion checks, or resets | [puma_driver.py#L737](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/state_graph/puma_driver.py#L737) |
| GAP-C03 | `android:google_maps:start_route` and multi-step route workflows | `action_runner.py` line 2035 executes driver teardown (`quit()`) at the end of a single step, terminating background daemon `RouteSimulator` threads before follow-up speed, wait, or stop steps can run | `wf:android:google_maps_simulated_route` cannot persist across separate Canvas nodes without persistent route/session lifecycle support | [google_maps.py#L156](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/google_maps/google_maps.py#L156), [route_simulator.py#L143](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/utils/route_simulator.py#L143) |

### High impact

| Gap ID | Affected operations | Observed pre-fix behaviour on `cb0be0c` | Verified counterexample | Upstream source reference |
| --- | --- | --- | --- | --- |
| GAP-H01 | `android:snapchat:send_snap` | Canvas validates individual fields only and omits cross-field checks for target presence and mutual exclusion | `validate_steps()` and `compile_node_config()` accept `{}`, `{"recipients": "[]"}`, and `{"my_story": "true", "public_story": "true"}`, all of which raise `ValueError` upstream | [snapchat.py#L249](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/snapchat/snapchat.py#L249) |
| GAP-H02 | `android:google_camera:record_video` | Untyped upstream `duration` parameter defaults to `kind="text"` with no numeric validation or minimum bound | `validate_steps()` accepts `{"duration": "-3"}` and `{"duration": "abc"}`; `compile_node_config()` passes string `'-3'` through | [google_camera.py#L110](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/google_camera/google_camera.py#L110) |
| GAP-H03 | `android:telegram:create_group` (`auto_delete`) | Exposed as unbounded `integer` without choices `[1, 2, 3]` | `validate_steps()` and `compile_node_config()` accept `{"group_name": "G", "auto_delete": "999"}` and `"0"`; upstream rejects values outside `[1, 2, 3]` | [telegram.py#L306](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/telegram/telegram.py#L306) |
| GAP-H04 | `android:telegram:send_live_location` (`duration_option`) | Exposed as raw `json` with no union/choice helper | `{"conversation": "Alice", "duration_option": "15 minutes"}` is rejected (`Enter a valid json.`), while `"99"` and `"0"` are accepted | [telegram.py#L258](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/telegram/telegram.py#L258) |
| GAP-H05 | `android:telegram:send_media_from_gallery` (`media_index`, `folder`) | Both fields are exposed as unconstrained raw `json` (unlike `ios_telegram.send_media_from_gallery.media_index`, which enforces `minimum=1` and `pos_int_or_pos_int_list`) | `media_index` accepts `"0"`, `"-1"`, `'"bad"'`, and `"[]"`; `folder` accepts `"0"` and rejects bare `"Camera"` (`Enter a valid json.`) | [telegram.py#L156](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/telegram/telegram.py#L156) |
| GAP-H06 | Cross-platform maps parity (`android:google_maps:start_route` versus `ios:ios_apple_maps:start_route`) | Android `TransportType` defines `CAR` and `BIKE` only (no `TRANSIT`) and annotates `speed: float`. iOS `TransportType` defines `CAR`, `WALK`, `TRANSIT`, and `BIKE`, excludes `TRANSIT` in `ROUTE_TRANSPORT_MODES`, and annotates `speed: int` | Android rejects `TRANSIT` (`Choose one of: CAR, BIKE.`); iOS `start_navigation` accepts `TRANSIT`; iOS `start_route` is missing entirely (GAP-C01) | [google_maps.py#L11](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/google_maps/google_maps.py#L11), [apple_maps.py#L15](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/ios/apple_maps/apple_maps.py#L15) |

### Medium impact

| Gap ID | Affected operations | Observed pre-fix behaviour on `cb0be0c` | Verified counterexample | Upstream source reference |
| --- | --- | --- | --- | --- |
| GAP-M01 | `android:google_camera:take_picture`, `android:google_camera:record_video` (`front_camera`) | Upstream default `front_camera: bool = None` means keep the currently selected camera, yet `presentation_catalog.py` lines 1457–1475 render omitted values as rear camera | `build_node_instruction_summary()` for `{}` outputs `"Take a photo using the rear camera"` and `"Take photo (rear)"` | [google_camera.py#L98](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/google_camera/google_camera.py#L98) |
| GAP-M02 | `android:open_camera:take_picture`, `android:open_camera:take_video` (`zoom_amount`) | Field label remains raw `"Zoom amount"`, editor renders a decimal text box (`inputmode="decimal"`) rather than a bounded `0.0–1.0` slider, and instruction summary omits zoom even when provided | `build_node_instruction_summary()` with `{"zoom_amount": "0.7"}` outputs `"Take a photo using the rear camera"` | [open_camera.py#L46](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/open_camera/open_camera.py#L46) |
| GAP-M03 | `android:whatsapp:create_group` (`members`) | Missing `union_accepts="str_or_str_list"` contract that iOS WhatsApp already enforces | `whatsapp.create_group` rejects `{"conversation": "G", "members": "Alice"}`, whereas `ios_whatsapp.create_group` accepts it | [whatsapp.py#L246](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/whatsapp/whatsapp.py#L246) |
| GAP-M04 | Android positive-integer bounds (`whatsapp.send_voice_message`, `telegram.send_voice_message`, `telegram.send_video_message`, `whatsapp.send_media`, `whatsapp.change_profile_picture`, `teleguard.send_picture`, `teleguard.invite_received`, `google_play_store.install_app`, `google_play_store.update_app`) | Missing `minimum=1` bounds in `_apply_parameter_contract()` | `validate_steps()` accepts `duration="-2"`, `duration="0"`, `index="0"`, `picture_id="0"`, `max_swipes="-1"`, and `timeout="-1"` | [whatsapp.py#L362](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/whatsapp/whatsapp.py#L362), [google_play_store.py#L230](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/google_play_store/google_play_store.py#L230) |
| GAP-M05 | Non-negative `implicit_wait` bounds (`whatsapp.is_message_marked_*`, `whatsapp.in_connected_call`, `ios_messages.is_message_marked_delivered`, `ios_messages.is_message_marked_read`, `ios_whatsapp.is_message_marked_*`) | Missing `minimum=0` bound on `implicit_wait` | `validate_steps()` accepts `{"message_text": "hi", "implicit_wait": "-1"}` | [messages.py#L961](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/ios/messages/messages.py#L961) |
| GAP-M06 | Empty collection checks (`whatsapp.send_broadcast.receivers`, `telegram.add_members.new_members`) | Missing `min_items=1` constraint | `validate_steps()` accepts `{"receivers": "[]", "broadcast_text": "hi"}` | [whatsapp.py#L212](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/whatsapp/whatsapp.py#L212), [telegram.py#L321](https://github.com/NetherlandsForensicInstitute/puma/blob/2692ddc896c624d12ea8f8c877948992375cb877/puma/apps/android/telegram/telegram.py#L321) |

### Low impact and disposition decisions

| Gap ID | Affected operations | Disposition | Rationale and notes |
| --- | --- | --- | --- |
| GAP-L01 | `android:whatsapp_business` (33 legacy methods plus constructor) | `deferred_legacy` (`inventory_only`) | Upstream marks `WhatsappBusinessActions` and `WhatsAppCommon` with `@deprecated` since PUMA 3.0.0 because they do not use `StateGraph`. Keep explicitly marked as legacy and unmaintained rather than silently dropping or exposing as supported. |
| GAP-L02 | `android:settings:_set_brightness`, `_set_screen_timeout`, `android:slack:_send_picture`, `_get_messages` | `alias_traced` | Private `@action`-decorated backing methods exist only to separate pre-action validation from `StateGraph` transition retries. Public wrappers are exposed in Canvas. |
| GAP-L03 | `android:telegram_web` (17 alias entries) | `alias_traced` | Shares the `Telegram` class with `android:telegram` using `native_session_defaults={"telegram_web_version": True}` and package `org.telegram.messenger.web`. |
| GAP-L04 | `android:google_maps:start_route` (`speed=0`) | Documented semantics | `speed=0` is explicitly permitted (`minimum=0.0`) to pause or hold at the start location, matching `PumaDriver.start_route_with_points`. Ensure UI help text makes pause behaviour clear. |

## Verified upstream caveats carried into the inventory

The following upstream limitations are verified in pinned `pumapy==7.1.0` source and recorded in `known_upstream_limitations`:

- **Apple Maps `SearchCell` selector:** Category searches click `(//XCUIElementTypeTable[@name="ResultsViewTable"]//XCUIElementTypeButton[@name="SearchCell"])[1]` in `puma/apps/ios/apple_maps/locators.py`.
- **iOS Messages group TODOs:** `create_group`, `edit_group_name`, `add_members`, `remove_member`, `leave_group`, and `group_exists` carry `TODO: not verified on a device yet` comments in `puma/apps/ios/messages/messages.py`.
- **iOS simulator restrictions:** App Store, Telegram, and WhatsApp cannot run on simulators; Messages supports pre-existing simulator threads only; Settings Auto-Lock and Apple Maps turn-by-turn navigation require physical iOS devices.
- **English locale assumptions:** Google Play Store, Android Settings, Android Telegram, Apple Maps, Calendar, Contacts, Messages tapbacks, Reminders, Safari, iOS Telegram month names, and iOS WhatsApp assume English device language.
- **Online external dependencies:** `plan_route()` uses OpenStreetMap Nominatim and FOSSGIS OSRM (`routing.openstreetmap.de`); iOS App Store uses `itunes.apple.com/lookup`.
- **Android mock-location and device-layout constraints:** Android route spoofing requires Appium Settings (`io.appium.settings`) as mock location app (emulators retain spoofed locations after `reset_location()`). Android Settings targets Google Pixel Android 16 only.
- **OCR and viewport constraints:** Android Telegram `send_media_from_gallery` falls back to unreliable OCR when `folder` is a string; Android Slack message collection can miss messages taller than roughly 70% of the viewport height.

## Pre-fix parity gate status

Running `scripts/generate_pumapy_parity_audit.py --check` on `cb0be0c` exits with status `1` and reports 47 `unresolved_gap` failures (zero `unmapped_upstream_method`, zero `lost_parameter`, zero `changed_default`, zero `unreviewed_enum_member`, zero `silently_dropped_argument`, and zero `unsupported_claim` errors). Passing `--allow-unresolved` exits with status `0` for baseline reporting only.
