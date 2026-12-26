# PUMA Canvas — 18-Domain Forensic Research Blueprint Library

Every blueprint in `puma_canvas/ecosystem/blueprint_library.py` carries explicit forensic contracts: **prerequisites**, **typed parameters**, **expected observations**, **limitations**, **cleanup**, and **verification requirements**.

## Maturity Lifecycle Separation

| State | Meaning |
|---|---|
| `authored` | Blueprint structure, parameters, and forensic contract authored and schema-validated. |
| `compiled` | Compiled deterministically with resolved parameters, role bindings, and SHA-256 content digest. |
| `replayed` | Executed end-to-end against an authorized emulator or bench device with logged telemetry. |
| `independently_verified` | Independently extracted forensic artefacts reconciled against expected observations (never implied by automation pass alone). |

## Complete 18-Domain Index

| # | Blueprint ID | Domain | Target App(s) | Roles | Status |
|---:|---|---|---|---|---|
| 1 | `bp-res-message-lifecycle` | `message_lifecycle` | `whatsapp` | 1 | `authored` |
| 2 | `bp-res-message-edit-delete` | `message_editing_deletion` | `discord`, `whatsapp` | 1 | `authored` |
| 3 | `bp-res-media-sharing` | `media_sharing` | `open_camera`, `whatsapp` | 1 | `authored` |
| 4 | `bp-res-contact-lifecycle` | `contact_lifecycle` | `contacts` | 1 | `authored` |
| 5 | `bp-res-group-conversations` | `group_conversations` | `whatsapp`, `telegram` | 2 | `authored` |
| 6 | `bp-res-app-install-remove` | `app_install_removal` | `google_play_store`, `settings` | 1 | `authored` |
| 7 | `bp-res-browser-activity` | `browser_activity` | `google_chrome`, `firefox` | 1 | `authored` |
| 8 | `bp-res-search-history` | `search_history` | `google_maps`, `files_by_google` | 1 | `authored` |
| 9 | `bp-res-file-lifecycle` | `file_lifecycle` | `files_by_google`, `android_files` | 1 | `authored` |
| 10 | `bp-res-location-activity` | `location_activity` | `google_maps` | 1 | `authored` |
| 11 | `bp-res-calendar-events` | `calendar_events` | `calendar` | 1 | `authored` |
| 12 | `bp-res-notification-activity` | `notification_activity` | `google_messages`, `settings` | 1 | `authored` |
| 13 | `bp-res-account-lifecycle` | `account_lifecycle` | `discord`, `settings` | 1 | `authored` |
| 14 | `bp-res-multi-device-interactions` | `multi_device_interactions` | `whatsapp`, `google_chrome` | 2 | `authored` |
| 15 | `bp-res-interrupted-operations` | `interrupted_operations` | `settings`, `google_chrome` | 1 | `authored` |
| 16 | `bp-res-permission-behaviour` | `permission_behaviour` | `open_camera`, `settings` | 1 | `authored` |
| 17 | `bp-res-timestamp-research` | `timestamp_research` | `settings`, `google_chrome` | 1 | `authored` |
| 18 | `bp-res-app-version-regression` | `app_version_regression` | `settings`, `google_chrome` | 1 | `authored` |

## Portability & Testing

- Portable export encodes directly to Canvas's standard `PUMABP1:` string via `export_research_blueprint_portable()`.
- Automated tests: `tests/test_ecosystem_blueprints.py`.
