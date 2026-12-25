# PUMA Canvas — 21-Application Capability Audit & Candidate Integration Offensive

> **Epistemic Boundary:** This catalogue separates pinned upstream NFI PUMA `7.1.0` capabilities, local research implementations, and documented candidate integrations. Candidate adapters and emulator fixtures **never** constitute physical handset acceptance.

## 1. Maturity Breakdown (21 Target Applications)

| Tier | Count | Applications |
|---|---:|---|
| **Upstream Pinned (`NFI PUMA 7.1.0`)** | 6 | `whatsapp` (38), `telegram` (17), `google_chrome` (6), `google_maps` (6), `snapchat` (4), `native_camera` (`open_camera` 2 + `google_camera` 2) |
| **Local Research Implemented** | 9 | `discord` (23), `firefox` (22), `files_by_google` (20), `gmail` (19), `opera` (18), `tiktok` (17), `instagram` (14), `messenger` (13), `facebook` (9) |
| **Documented Candidate Adapters (New)** | 6 | `android_files`, `contacts`, `calendar`, `google_messages`, `google_photos`, `signal` |

## 2. Full 21-Application Audit Matrix

| App ID | Package(s) | Tier | Emulator Suitability | Key Missing Forensic Actions | Primary Selector / State Risks |
|---|---|---|---|---|---|
| `whatsapp` | `com.whatsapp` | Upstream 7.1.0 | Account-gated | Edit message, delete-for-everyone verify, disappearing timer, reactions | Locale-dependent send/tick `content-desc`; Material 3 sheet drift |
| `signal` | `org.thoughtcrime.securesms` | Candidate | Test account | Open chat, send/edit/delete, disappearing timer, safety number | `FLAG_SECURE` blocks screenshots unless disabled in test-bench Privacy |
| `telegram` | `org.telegram.messenger` | Upstream 7.1.0 | Account-gated | Edit/delete both sides, secret chat, schedule/pin message | Custom Canvas `RecyclerView` cells lack standard XML child IDs |
| `messenger` | `com.facebook.orca` | Local research | Account-gated | Edit/unsend, E2EE PIN backup, vanish mode, media send | Litho strips stable resource-ids; server-driven A/B UI flags |
| `instagram` | `com.instagram.android` | Local research | Account-gated | Unsend DM, disappearing photo, story draft, comment/delete | Dynamic DM tab placement; login checkpoints |
| `snapchat` | `com.snapchat.android` | Upstream 7.1.0 | Account-gated | Save/unsave chat, delete chat, 24h retention, Memories media | Camera-first OpenGL surface triggers Unknown State if HAL stalls |
| `discord` | `com.discord` | Local research | Account-gated | Local file attach, threads, reactions, voice channel join/leave | React Native accessibility label drift; `writes_authorized` mandatory |
| `tiktok` | `com.zhiliaoapp.musically` | Local research | Account-gated | Test peer DM, comment/delete, video draft, watch history clear | Obfuscated short resource-ids change nearly every APK release |
| `facebook` | `com.facebook.katana` | Local research | Account-gated | Private test post, edit/delete post, activity log, saved items | Litho feed containers; anti-automation checkpoints |
| `google_chrome` | `com.android.chrome` | Upstream 7.1.0 | Emulator-ready | Incognito URL, bookmarks, SHA-verified downloads, history inspect | API 35 FRE sign-in sheet; tab grid changes |
| `firefox` | `org.mozilla.firefox` | Local research | Emulator-ready | Login state audit, extension audit, DoH toggle | Bottom vs top toolbar redesign across Fenix versions |
| `opera` | `com.opera.browser` | Local research | Emulator-ready | Built-in VPN toggle, SHA-verified downloads, speed dial | Aria AI onboarding modal; bottom bar ID churn |
| `google_maps` | `com.google.android.apps.maps` | Upstream 7.1.0 | Emulator-ready (GApps) | Save place, drop pin coords, offline map check, search clear | Locale-dependent transport `content-desc`; timeline migration sheet |
| `gmail` | `com.google.android.gm` | Local research | Account-gated | Delete draft, trash/empty, star thread, download attachment | Android 13+ Photo Picker changes; account re-auth banner |
| `google_photos` | `com.google.android.apps.photos` | Candidate | Emulator-ready (local) | Inspect EXIF sheet, favorite, move to Bin, restore, local album | Recycler tile date strings; cloud backup opt-in sheet |
| `files_by_google` | `com.google.android.apps.nbu.files` | Local research | Emulator-ready | Safe Folder audit, permanent bin purge, file info check | Locale labels (`Trash` vs `Bin`); All Files permission prompt |
| `contacts` | `com.google.android.contacts` / `com.android.contacts` | Candidate | Emulator-ready | Create/edit/search/star/delete local contact, VCF import/export | GMS vs AOSP resource-id prefix split |
| `calendar` | `com.google.android.calendar` / `com.android.calendar` | Candidate | Emulator-ready (local) | Create/edit/delete event, reminder alert, recurring event | Material date/time pickers differ across API 33–35 |
| `google_messages` | `com.google.android.apps.messaging` / `com.android.messaging` | Candidate | Emulator console SMS | Inbound emulator SMS, unsent draft, search, archive, delete thread | NEVER real carrier SMS; RCS & default-SMS prompts |
| `native_camera` | `net.sourceforge.opencamera` / `GoogleCamera` / `camera2` | Upstream 7.1.0 | Emulator virtual scene | EXIF geotag toggle, lens switch, DCIM/EXIF verify, burst | Vendor OEM camera fragmentation; Open Camera recommended |
| `android_files` | `com.google.android.documentsui` / `com.android.documentsui` | Candidate | Emulator-ready | Open Downloads, create folder, rename/copy/move/delete, search | GMS vs AOSP package split; Scoped Storage limits |

## 3. Programmatic Interfaces

- Registry & Maturity Matrix: `puma_canvas/ecosystem/app_catalogue.py` (`TARGET_21_APPLICATIONS`, `build_capability_maturity_matrix()`)
- Candidate Dry-Run Adapters: `puma_canvas/ecosystem/candidate_integrations.py` (`CANDIDATE_INTEGRATIONS`, `build_candidate_action_plan()`)
- Automated Tests: `tests/test_ecosystem_app_catalogue.py`
