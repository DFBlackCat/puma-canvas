# Operation OBSERVER physical run card (Acceptance Case 12)

- **Purpose:** Field checklist for completing Acceptance Case 12 on physical Android and iOS test handsets
- **Prerequisite:** Dedicated test handsets only (never personal or case handsets), plus a second test handset for controlled out-of-scenario text delivery
- **Last updated:** 2026-12-31

> **Scope note:** Sending a controlled text message from a second test handset exercises the manual observation workflow and verifies Journal separation. It does not demonstrate automatic carrier message detection or continuous device monitoring.

## Preparation

1. Confirm both dedicated test handsets are disconnected from non-test accounts and backed up according to laboratory procedure.
2. Record synthetic handset aliases only (do not write raw serial numbers, International Mobile Equipment Identity (IMEI) numbers, Unique Device Identifiers (UDIDs), Apple Team IDs, or private local area network (LAN) Internet Protocol (IP) addresses into committed notes).
3. Record exact host Operating System (OS) version, PUMA Canvas revision or archive Secure Hash Algorithm 256-bit (SHA-256) digest, pinned NFI PUMA commit (`2692ddc896c624d12ea8f8c877948992375cb877`), Android Debug Bridge (ADB) version, Appium version, and (on macOS) Xcode version.
4. Confirm **Settings** > **General** > **Observer checkpoint collection** starts turned off (`false`).

## Part A: Matched baseline run (feature off)

Execute once on the physical Android handset and once on the physical iPhone (via macOS host with Xcode and WebDriverAgent (WDA)):

1. Run a short, known scenario with a fixed step count (for example, five to ten steps) while **Observer checkpoint collection** is turned off.
2. Record wall-clock start time, end time, elapsed duration, and any ADB, Appium, or `devicectl` errors.
3. Confirm Journal **Environment** shows zero new checkpoint rows created during the run and verify `observer_checkpoints` count did not increase.
4. Send one controlled text message from the second test handset during the run.
5. Select **Record observation** (from the run overlay, Device Manager > selected phone > **Actions**, or Journal > **Environment**) and log the Short Message Service (SMS) **banner** interaction with category `incoming_sms` and event source `carrier_sms_banner`, preserving the exact local timezone offset.
6. If the analyst opens the message afterwards, log that separately as a second observation with event source `carrier_sms_opened` so read-state side effects remain distinct from passive banner receipt.
7. Record Journal summary counts before and after logging the observations. Confirm scenario and manual-action counts did not change.

## Part B: Matched observer-enabled run (feature on)

Repeat the same scenario on both physical handsets:

1. Open **Settings** > **General** and turn on **Observer checkpoint collection**.
2. Execute the matched scenario while monitoring elapsed duration, USB stability, and any unexpected prompts or Appium restarts.
3. Confirm `before_run` and `after_run` checkpoints appear in Journal > **Environment** under the matching device and epoch.
4. On Android, where feasible with a dedicated test application, record one checkpoint before updating the test application, update the test application intentionally between two checkpoints, and record a second checkpoint (or run a second scenario). Confirm the analyser displays **Observed difference only**, preserves any intermediate non-observed status, and lists overlapping actions for that target only.
5. On iOS, inspect both a bundled Apple application (expected `observed` with OS-derived indicator when online via `devicectl`) and a third-party application (expected `unsupported` with `third_party_ios_requires_session`, not silently omitted or marked removed).
6. If an intermediate check fails or the cable is unplugged and reconnected, record the failure detail code and verify equal endpoints retain the gap warning ("Equal endpoints do not prove uninterrupted stability").
7. Record one append-only practitioner review decision via **Record review decision** (for example `retain_test` or `repeat_test`) and confirm the original snapshot remains unchanged.
8. Select **Export environment package** in Journal > **Environment** and save the companion `.zip`. Run `Export` in Journal for a full bundle and verify it separately with `check_package.py`.
9. Turn off **Observer checkpoint collection** after testing if laboratory policy requires the default disabled state.

## Evidence capture checklist

| Item | Android result | iOS result |
| --- | --- | --- |
| Exact host OS and tool versions recorded | Pending | Pending |
| Part A (off) duration and zero checkpoint delta confirmed | Pending | Pending |
| Controlled SMS banner logged (`carrier_sms_banner`) | Pending | Pending |
| Opened read-state logged separately (`carrier_sms_opened`) if performed | Pending | Pending |
| Journal counts unchanged after external observations | Pending | Pending |
| Part B (on) duration, side effects, and USB stability noted | Pending | Pending |
| Deliberate app update diff (Android) or bundled/third-party split (iOS) verified | Pending | Pending |
| Unsupported, unavailable, and failed statuses inspected honestly | Pending | Pending |
| Companion `.zip` `SHA256SUMS.txt` verified and scrubbed of private IDs | Pending | Pending |
| Observer ledger verification reported `valid: true` | Pending | Pending |

## Privacy reminder before filing evidence

Check every exported file and screenshot before placing it in shared storage: remove or redact raw handset serial numbers, IMEIs, UDIDs, phone numbers, real contact names, Apple Team IDs, credentials, private LAN IP addresses, and personal filesystem paths.
