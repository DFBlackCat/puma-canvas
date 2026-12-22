# Strict bench Windows Normal eligibility

This reference documents the optional strict reviewed Windows bench profile mechanism (`Start-PUMA-Canvas.ps1 -ReviewedBenchProfileSha256 <sha256>`). Standard local authoring, Demo mode, and Quick Run workflows do not require a strict bench profile; see [Execution and recovery](execution-and-recovery.md) for the comparison of all execution modes.

## When strict bench profiles apply

Unscoped physical execution in `0.8.0-beta.7` fails closed (`device_ownership.require_qualified_physical_transport()` raises `PermissionError`). Strict bench profiles bind a run to:

- An exact reviewed `normal-bench-profile.json` (v1 or v2 schema) verified against its separately retained lowercase SHA-256 (`PUMA_NORMAL_BENCH_PROFILE_SHA256`).
- Exact USB serial (`-ReviewedProbeUsbSerial`) and/or Wireless ADB endpoint plus independent hardware serial (`-ReviewedProbeWifiEndpoint`, `-ReviewedProbeHardwareSerial`).
- Exact pinned ADB, Node.js, Appium entrypoint, and UiAutomator2 driver inventory digests.
- Durable quarantine markers (`.pending` / `.jsonl` and `cleanup-audit.sqlite3`) that block unattended handset reuse across transports until reviewed independently.

## Operator preflight evidence tools

Invoke these tools through `Invoke-PUMA-Canvas-BenchReview.ps1` under `<install-root>\canvas\` (pass CLI flags via `-ToolArguments @(...)`), or directly with `& $CanvasPython -m puma_canvas.cli <command>`:

| Step | Tool / subcommand | Purpose |
| --- | --- | --- |
| 1 | `Start-PUMA-Canvas.ps1 -ReviewedDiscoveryOnly` | Scoped read-only discovery for exact reviewed endpoints; cannot be combined with a live bench digest and grants no driver admission |
| 2 | `inspect-normal-runtime` (`-Tool InspectRuntime`) | Records exact ADB, Node, Appium manifest, and driver manifest digests |
| 3 | `observe-normal-phone` (`-Tool ObservePhone`) | Captures one-phone metadata readback against a dedicated-phone confirmation and retained ADB SHA-256 |
| 4 | `compose-normal-observation` (`-Tool ComposeObservation`) | Combines the machine record, independent visual clean-state observation, and existing loopback Appium listener details into launch-review JSON files |
| 5 | `stage-normal-launch-inputs` (`-Tool StageReviewedInputs`) | Stages an immutable reviewed launch input ZIP (max 200,000 bytes) under `<data-dir>\reviewed-inputs\<sha256>` |
| 6 | `compare-normal-readbacks` (`-Tool CompareReadbacks`) | Compares before and after raw metadata readback digests (does not establish session closure or app outcome) |
| 7 | `review-normal-cleanup` (`-Tool ReviewCleanup`) | Interactive TTY-only review of clean owned-session cleanup records |

Inside **Settings** > **Runtime & about**, **Strict bench setup review** validates imported observation files and downloads scoped launch profiles (hidden in Demo mode).

## Cleanup review and authenticated reconciliation

- **No automatic marker release:** Exiting a process or completing driver teardown does not clear a strict bench quarantine marker. Never hand-edit internal manifests or delete quarantine files.
- **Unresolved cross-transport lookup:** Cleanup status resolves against both the endpoint and stable registered hardware identity so switching between USB and Wireless ADB cannot bypass an open hold.
- **Staged dual-signature exception path:** `normal_trust.py` and `inspect-cleanup-trust` validate `canvas.local-cleanup-trust/1` records declaring distinct `cleanup_observer` and `cleanup_reviewer` principals and certificate SHA-256 hashes (no private keys are stored in Canvas). The exception path stages decisions in `canvas_staged_cleanup_reviews`; an independent retirement consumer for that exception path is not implemented in `0.8.0-beta.7`.

## Related documentation

- [Execution and recovery](execution-and-recovery.md)
- [Installation and configuration](installation-and-configuration.md)
- [Known limitations](../KNOWN_LIMITATIONS.md)
