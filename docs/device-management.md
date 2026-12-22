# Device management

The **Device Manager** workspace (`ui/modules/farm-workspace.js`, `puma_canvas/farm_service.py`, `puma_canvas/farm_routes.py`) manages physical Android handsets, virtual Android devices (AVDs), persistent device biographies, operational states, Appium sessions, leases, and host nodes.

## Workspace surfaces

**Device Manager** exposes three top-level tabs:

- **Device prep & info:** Physical and virtual device inventory with filters for kind (**All**, **Physical**, **Virtual**), operational state (**All states**, **Available**, **Reserved**, **Quarantined**, **Maintenance**), compatibility status (**All**, **Compatible**, **Partial**, **Version drift**, **Needs prep**, **Incompatible**, **Untested**), and archived devices. Includes **Refresh** (coalesced ADB probe and snapshots) and **+ Register device**.
- **Live operations:** Three sub-tabs:
  - **Active devices & screen:** Live status, saved screenshot gallery, and on-demand screen capture.
  - **Appium & connections:** Start or stop local loopback Appium (`127.0.0.1:4723`), inspect active leases, release individual leases, and reap stale leases.
  - **Hosts & nodes:** Manage host node records (`+ Add host node…`).
- **Virtual phones:** Discover Android SDK tooling, list AVDs, create disposable AVDs, start and stop emulators, and save or restore VM checkpoint snapshots.

## Persistent device profiles and biographies

Selecting any device opens a six-section drill-down:

| Section | Contents and actions |
| --- | --- |
| **Overview** | Three-column summary: **Phone information** (make, model, SKU, RAM, storage, carriers, numbers, IMEIs, serial, wireless endpoint, MACs, architecture, bootloader/root), **OS & primary account** (platform, OS version, build, security patch, locale, timezone, screen lock, vault reference, primary account), and **Lifecycle & actions** (connection status, operational state switcher with reason, baseline, clock offset + **Refresh clock**, **Capture state record**, **Start fresh generation…**, **Reconnect**, **Use in Canvas**, **Open in Journal →**, collapsible **Scenario role**, and **Advanced checks**) |
| **Apps** | Recorded package installations, version comparisons against NFI PUMA `7.1.0`, local APK installation (blocked in Demo mode), and app-version confirmation dates |
| **Accounts** | Accounts, aliases, confirmation state, contacts, and persona bindings |
| **State records** | Historical state snapshots and environment transitions captured across runs and manual checks |
| **Audit log** | Field-level audit diffs recording profile and operational-state changes with timestamps |
| **Provision & reset** | Controlled disposable-emulator synthetic fixture preview, provisioning, verification, and removal (blocked on physical handsets and in Demo mode) |

Device records also support **Edit phone**, **Edit OS**, **Edit app**, and **Report PUMA** compatibility modals, and an independent **Phones & accounts** configuration modal from **Build** (**Overview**, **Accounts**, **Applications**, **Recipients**, **Defaults**, **History**, plus **Manage personas**).

## Operational states

Operators can set any device to one of three persistent operational states with an optional reason:

- **Available:** Eligible for selection in **Library** and **Build**.
- **Quarantine:** Held out of use; persists across restarts and disables the handset in the **Library** launch modal with the recorded reason.
- **Maintenance:** Temporarily paused for servicing or updates; disables selection in the **Library** launch modal.

Active execution leases temporarily report as **Reserved**. All operational-state transitions emit field-level audit diffs.

## Epochs and guided Reset Readiness

Every device carries an integer generation counter (`device_epochs`) that isolates historical records across factory resets, OS upgrades, or repurposing. Older Journal rows retain their immutable device snapshots (`alias`, `model`, `manufacturer`, Android version, clock offset, timezone, and measurement time) and can be hidden or shown via **Hide archived phone lifecycles**.

Selecting **Start fresh generation…** queries `/api/farm/devices/<id>/reset-readiness` before advancing the epoch:

- **Blockers:** Flags active leases or running scenarios and blocks advancing the generation until cleared.
- **Warnings:** Highlights recorded accounts (including Factory Reset Protection reminders) before wiping or resetting a handset.

## Identity reconciliation

When ADB discovery sees an endpoint whose serial or properties could match more than one existing profile, Canvas does not auto-merge it (`device_reconciliations`). Pending reconciliations appear in the **Phones** popover and **Device Manager** so the operator can link the endpoint explicitly to an existing device or register it as a new profile.

## Virtual devices (AVDs)

`puma_canvas/avd_manager.py` manages local Android Virtual Devices using `emulator`, `avdmanager`, and `sdkmanager` discovered via `ANDROID_HOME`, `ANDROID_SDK_ROOT`, `ANDROID_EMULATOR_HOME`, `PUMA_FARM_AVD_DIRS`, or standard user locations:

- Default system image: `system-images;android-35;google_apis_playstore;x86_64`.
- Emulator port allocation: `5554`–`5682` (default `5556`).
- Managed metadata: `.puma_farm_managed.json`.
- **Protected AVD:** `Medium_Phone_API_35` is listed in `PROTECTED_AVD_NAMES` and protected against destructive operations.
- **Windows RAM headroom check:** Inspects host memory before launching emulators on Windows (`_MemoryStatusEx`).
- **Snapshot clock-delta handling:** Tracks environment transitions (`environment_lifecycle_events`) so restored snapshots record accurate clock-offset changes rather than freezing stale offsets.

## Controlled disposable-emulator provisioning

`puma_canvas/synthetic_provisioner.py` provisions generated datasets from **Library** > **Datasets & Packs** onto explicitly disposable emulators only (non-disposable and physical targets raise `ProvisioningSafetyError`; Demo mode blocks mutations):

- Uses `push_batch_tar()` by default for batch media pushes and canonical MediaStore scanning (`scan_mediastore_file()`).
- Renders vCard synthetic contacts (`render_synthetic_contacts_vcf()`) and handles Android 15 `raw_contacts` empty stdout on `content insert` and contact tombstones.
- Supports four explicit stages: `preview`, `provision`, `verify` (transfers and app visibility), and `remove`.

## Dual clocks and timezone tracking

Clock offset (`clock_offset_ms`) is measured against the workstation and recorded inside immutable Journal snapshots and environment transitions. Changing a device's offset later does not rewrite past Journal entries. Each device supports an independent timezone override alongside the global **Settings** timezone (default `Europe/London`, 419 offline IANA zones).
