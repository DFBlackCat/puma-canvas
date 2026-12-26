# PUMA Canvas — Forensic Research Blueprint Practitioner Handbook

**Library Module:** `puma_canvas/ecosystem/blueprint_library.py`  
**Wire Format:** `PUMABP1:` (URL-safe Base64 + zlib level 9 over canonical JSON envelope)  
**Current Maturity Distribution:** `18` authored & compiled, `0` replayed on physical hardware, `0` independently verified (honest strict tiering — never inflated).

---

## 1. Blueprint Maturity Lifecycle

Every forensic research blueprint advances strictly through four audited tiers:

| Tier | Meaning | Required Evidence |
|---|---|---|
| `authored` | Structured specification authored with prerequisites, typed params, expected observations, limitations, cleanup, and verification checks | Schema validation + static lint |
| `compiled` | Deterministically compiled into executable step graphs (`compile_research_blueprint`) and exported to `PUMABP1:` portable payloads | `test_ecosystem_blueprints.py` + `POST /api/ecosystem/scenarios/rehearse` |
| `replayed` | Executed end-to-end on a clean physical handset or approved emulator with signed execution receipt & Journal correlation | Signed `quest-bridge-v2` / Canvas execution receipt + non-mutated baseline snapshot |
| `independently_verified` | Independently acquired from device storage and reconciled against expected ground truth by an independent parser / examiner (OpenVAL + SYNOD) | OpenVAL `verify_evidence_bundle_zip` + SYNOD `reconciliation_result` (`authoritative_source: null`) |

---

## 2. Complete 18-Domain Forensic Blueprint Catalogue

| # | Domain Key | Focus & Forensic Question | Key Artefact Targets | Mandatory Safety / Cleanup Gate |
|---:|---|---|---|---|
| 1 | `message_lifecycle` | Send/receive delivery, read receipts, local DB write timing | Messaging SQLite + `-wal`/`-shm` | Synthetic test accounts only; snapshot pre/post DB hashes |
| 2 | `message_edit_delete` | Edit history retention vs delete-for-everyone tombstones | Message revision tables & uncheckpointed WAL frames | Preserve `-wal`/`-shm` before checkpointing |
| 3 | `media_sharing` | Standard share (EXIF strip/re-encode) vs document share (byte-exact) | Media folders + thumbnails + SQLite attachment refs | Verify SHA-256 of source vs received media |
| 4 | `contact_lifecycle` | Contact creation, edit, merge, and soft-delete persistence | `contacts2.db` (`raw_contacts`, `deleted_contacts`) | Isolated test profile only |
| 5 | `group_conversations` | Multi-participant membership changes & system events | Group metadata & participant role tables | Requires 2+ test identities or synthetic fixture |
| 6 | `app_install_removal` | APK install, update, uninstall, and residual data directories | `packages.xml`, `/data/app`, usage stats | Non-destructive test APK only |
| 7 | `browser_activity` | History, tabs, downloads, and private/incognito boundaries | Chrome/Firefox SQLite (`History`, `places.sqlite`) | Flush/observe WAL without forcing checkpoint |
| 8 | `search_history` | On-device & browser search query persistence | Search history tables & autocomplete caches | Synthetic query strings with deterministic seed |
| 9 | `file_lifecycle` | File create, rename, move, trash, and permanent delete | MediaStore DB + Downloads/Documents + recycle metadata | Cleanup test files inside scoped sandbox folder |
| 10 | `location_activity` | Map search, pin drop, and permission-gated location logs | Maps caches, EXIF GPS, location provider logs | Mock/synthetic coordinates only |
| 11 | `calendar_events` | Recurring events, reminders, attendees, and deletion | `calendar.db` (`Events`, `Instances`) | Dedicated test calendar account |
| 12 | `notification_activity` | Notification arrival, dismissal, and reply latency | Notification listener logs + Android notification history | Verify lockscreen/DND state before run |
| 13 | `account_lifecycle` | Account sign-in metadata, sync intervals, and removal | `accounts_ce.db` / `accounts_de.db` | **NEVER** use personal accounts; `secret_ref` only |
| 14 | `multi_device_interactions` | Synchronized 2-phone barrier exchange & clock-skew analysis | Correlated sender/receiver DBs + RTT clock offset | Record verbatim timestamps; never rewrite raw UTC |
| 15 | `interrupted_operations` | Mid-transfer network drop / force-stop / crash recovery | Partial temp files, WAL frames, retry queues | Confirm safe app state recovery post-run |
| 16 | `permission_dependent` | Runtime permission grant/deny/revoke impact on artefacts | AppOps logs + permission state snapshots | Restore original permission state on cleanup |
| 17 | `timestamp_research` | Device clock offset vs host UTC, timezone shifts, monotonic vs wall clock | RTT offset log + SQLite epoch columns | Record `host_ntp_verified` honestly |
| 18 | `app_version_regression` | Schema/selector drift across consecutive app versions | Versioned schema snapshots + parser diff matrix | Pin `versionName`/`versionCode` in manifest |

---

## 3. Reproducible Offline Inspection & Export

```powershell
# List all 18 blueprints via live Canvas API
Invoke-RestMethod http://127.0.0.1:50450/api/ecosystem/blueprints

# Rehearse a compiled scenario completely offline (zero devices required)
# POST http://127.0.0.1:50450/api/ecosystem/scenarios/rehearse
```

Every blueprint export embeds deterministic parameter placeholders (`{{seed}}`, `{{bp_in.*}}`) resolved in canonical order (`bp_in` first, then `seed`), plus a `limitations` block so practitioners see known caveats alongside expected observations before executing any run.
