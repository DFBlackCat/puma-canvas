# Windows Normal release eligibility

| Check | Verified evidence | Remaining |
| --- | --- | --- |
| Real Normal editing, Blueprints, save/reopen/export | d7dafaa started a genuine Normal server with a fresh local profile. Both 1366-light and 1024-dark placed one pinned Chrome blueprint, saved and reopened the named revision, and downloaded an editable draft. No physical, rehearsal, discovery or off-host call. | Recheck the exact frozen successor under its Windows install receipt. |
| Supported Windows install and scope | Prior independently run ed64f29 Windows snapshot used an isolated install, matching source/receipt and existing pins. This is not evidence for later commits. | Exact final source install, Normal launch, profile preservation and rollback on Windows. |
| Physical PUMA, no exploratory override | Scoped read-only USB metadata: Moto G32 Settings 13 vs pinned Pixel Settings 16; Chrome 152.0.7977.75 vs pin 157.0.8103.80; no intended action or driver session. | A genuinely eligible, authorised test app, or separately reviewed provider support. The current exact Moto probe cannot qualify the Pixel-only Settings action. A future compatible Pixel would need new, explicit endpoint scope and approval; the existing Moto approval does not cover it. |
| Result, interruption and recovery | Normal protocol blocks stale approval, a changed primary/receiving phone, and reused grants. Host fixture records preparation and cleanup uncertainty separately and does not release quarantined targets. | Real supported PUMA action independently observed; before/after proof, cleanup reconciliation, interrupted recovery and multi-device order. |
| Historical public Alpha | Historic supported/explicitly exploratory hardware evidence remains separate. | It does not qualify this successor or show that present app pins match. |

No supported handset result is presently established for this successor. A working localhost UI, an Appium health response, a version match by itself, or a runnable software fixture does not clear the release gate.

## Physical acceptance is not yet ready for operator handoff

Ordinary Normal launch can edit, save, reopen and export plans. It does not
create a live phone approval. The private bench code can bind one reviewed
Chrome step, or two independent steps with separate exact endpoint, profile,
Appium listener and driver port assumptions. The literal action is opening
`about:blank` in a new Chrome tab. Recorded differences from the pinned
Chrome version can be tested only in those deliberately scoped, reviewed
profiles; this never declares the installed versions generally compatible.

The operator tools prepare launch inputs from measured evidence without
editing manifests. The browser reviews records only. For routine reuse after
a clean solo action, use the separate interactive Windows terminal review
below. Uncertain cleanup is not eligible. Do not hand-edit internal
manifests or delete quarantine markers. The full physical sequence is not
yet independently accepted.

### Cleanup review is separate from a returned action
The read-only review status looks up the selected endpoint and stable registered handset identity. A different transport cannot evade an unresolved stable handset marker. An unreadable or conflicting record remains blocked; no marker is not approval to start.

Before authorising reuse, an independent examiner must retain and bind the exact handset identity, attempt and marker digest, original before-state digest, the exact owned listener/session, and a timestamped post-run comparison against the reviewed pre-state. Verify no active session remains; compare the captured policy and helper versions; independently determine the scoped app outcome and any unexpected activity. The reviewer must establish that the retained observations were actually made, not just that two documents agree. Any missing or adverse fact stays open. Scope and approve a subsequent run afresh; no old approval transfers. This build offers no marker-release operation and never treats process exit or successful driver teardown as independent proof.

### Operator-only preflight evidence tools (not yet physically qualified)

The native archive includes `Invoke-PUMA-Canvas-BenchReview.ps1` under
`canvas`. Run it with no arguments for help, or use
`-Tool ObservePhone`, `-Tool ComposeObservation`, or `-Tool CompareReadbacks`
without additional arguments for targeted help and no device access. To avoid
PowerShell treating CLI flags as script parameters, pass command arguments
as an explicit `-ToolArguments @(...)` string array.
For direct invocation, use the existing pinned interpreter. In
PowerShell, set `$Install` to the intended isolated installation folder and
run `Set-Location -LiteralPath (Join-Path $Install 'canvas')`. Define
`$CanvasPython = Join-Path $Install 'puma\.venv\Scripts\python.exe'`.
Run the commands below as `& $CanvasPython -m puma_canvas.cli <command>`.
The native installer does not install a bare `puma-canvas` executable.

1. In an isolated reviewed Windows installation, use the launcher's
   `-ReviewedDiscoveryOnly` with the exact reviewed USB endpoint and/or
   Wi-Fi endpoint plus independently known hardware serial. Register and
   pledge only those exact phones in Setup. The switch cannot be combined
   with a live bench SHA and never grants driver admission.
2. `observe-normal-phone --help` describes the operator's
   one-phone metadata readback and mandatory dedicated-phone confirmation.
   It needs a current exact registered identity and paired endpoint,
   the existing ADB executable's separately retained SHA-256, and a new
   output location. Retain the printed SHA-256 independently. This tool
   does not observe app screens or certify whether the app is clean.
3. Only after independently observing the exact test phone's clean,
   signed-out, offline app with no prompts, use
   `compose-normal-observation --help`. Provide the preceding
   machine record plus digest, human observation reference and explicit
   confirmation, and exact existing trusted Node/Appium/driver file digests
   and loopback listener and driver port. This checks an existing listener;
   it will not start one. It writes two new files in a new output folder
   and prints their SHA-256 values. No hand-editing of bench JSON is needed.
4. In Normal Settings, choose the registered roles, import those retained
   observations, digests and original before-state files. The scoped launch
   input ZIP is downloadable only with explicit lifecycle approval and
   matching reviewed inputs. It is not a run approval or proof of handset
   behavior. Startup still performs independent binding checks, and a new
   exact live run requires a fresh confirmation.
5. After any separately authorised run, repeat metadata readback against the
   same identity for a new output file. `compare-normal-readbacks --help` compares before/after raw digests and machine metadata only. Even
   full parity does not prove the Appium session closed, that the expected app
   action occurred, or that the handset may be reused. No automatic release.

### Authenticated cleanup reconciliation remains staged

The cleanup reviewer requires distinct independently trusted witness and
reviewer identities and detached signatures from an approved lab trust
source; neither Canvas nor a profile can invent those identities. Both
signatures must bind the exact prior attempt, stable handset, registration,
driver session, original/reconciled readbacks and unresolved marker.
There is no production trust source provisioned for this authenticated
exception path, and that path has no retirement operation. The separate
routine command below is restricted to a known clean owned session and
fresh machine-backed state; a bare comparison or exit message is not enough.

For a local host identity review, separately retain the Appium CLI digest as
well as the package and executable digests. Canvas checks the existing process
against the canonical local Appium entrypoint, loopback address, fixed port
and explicit UiAutomator2 driver choice. This binds the declared command; it
does not independently verify what driver bytes the running Node process
loaded, or that the driver is ready on a phone.

#### Provisioning cleanup trust for an independent lab review
An authorized local lab administrator, separate from the bench operator,
controls a read-only trust record anchored under a protected Windows location.
The record uses schema `canvas.local-cleanup-trust/1` with a non-empty
`lab_scope` and a `signers` object containing exactly `cleanup_observer` and
`cleanup_reviewer`. Each has `principal` and `certificate_sha256`. Use
distinct principals and certificates with separately controlled private keys;
never store the private keys in Canvas. Retain the trust record SHA-256
through an independent approval channel, not alongside unauthenticated
submissions. With the native interpreter invocation above,
`inspect-cleanup-trust --config <approved-record> --expect-sha256 <retained-digest>`
validates the shape and anchor; it does not install trust or change anything.

Production enrollment would also need approved key issuance/revocation,
native detached CMS verification qualification, and a separately retained
original owned-session anchor. The authenticated exception path stores a staged decision,
not a retirement: the SQLite transaction commits the exact marker pair and
metadata together; previously staged conflicting reviews roll back. No new
run is admitted. A trusted future retirement consumer would have to recheck
the unchanged marker bytes under both owner locks and prove the matching
original owner/session ended before retiring them. This cut does not implement that exception consumer; see the separate
routine case below.

#### Routine reuse after a clean solo run
The operator runs the shipped `ReviewCleanup` tool from the exact isolated
Windows install. Use the previously retained platform-tools ADB digest, and
the exact previously registered role and selected endpoint; the live
collector will not accept a different ADB binary from the original baseline.
The tool is help-only without arguments:

```powershell
& .\Invoke-PUMA-Canvas-BenchReview.ps1 -Tool ReviewCleanup
```

For one matching dedicated test phone, pass the values already recorded for
the solo bench, without editing any JSON:

```powershell
$reviewArgs = @('--data-dir', $DedicatedData, '--device-id', $RegisteredId,
  '--endpoint', $ExactEndpoint, '--hardware', $ExactHardware,
  '--adb', $PinnedAdbExe, '--adb-sha256', $RetainedAdbSha256,
  '--confirm-dedicated-test-phone')
& .\Invoke-PUMA-Canvas-BenchReview.ps1 -Tool ReviewCleanup -ToolArguments $reviewArgs
```

The first run reviews only. On a matching result, independently check the
expected app outcome and no unexpected change. Repeat the same command with
`-ToolArguments ($reviewArgs + '--confirm')`. Read the result, then type the
exact new confirmation shown in the local terminal only if appropriate. This
does not reuse a run approval: after cleanup and a fresh reviewed plan select
and explicitly approve the paired run separately. Missing exact private
session absence, abnormal worker exit, stale run, reused confirmation, altered
baseline or changed warm readback leaves quarantine in place. This route is
not exposed over the browser.

### One inventory of the existing Windows runtime
The application does not install Appium, its Android driver, Node or Android
platform-tools. This bench requires the exact existing Node 24.19.0, Appium
3.6.0, and UiAutomator2 8.5.0 installations. Use the known installed files
that actually service the bench, not an arbitrary global executable or
another Appium home. If any are absent, stop; this workflow does not choose
or install replacement dependencies.

In the exact installed `canvas` directory, use the installed wrapper:

```powershell
& .\Invoke-PUMA-Canvas-BenchReview.ps1 -Tool InspectRuntime
$pinArgs = @('--adb', $ExistingAdbExe, '--node', $ExistingAppiumNodeExe,
  '--appium-manifest', $ExistingAppiumPackageJson,
  '--driver-manifest', $ExistingUiAutomator2PackageJson,
  '--output', $RuntimePinRecord, '--confirm-reviewed-installation')
& .\Invoke-PUMA-Canvas-BenchReview.ps1 -Tool InspectRuntime -ToolArguments $pinArgs
```

Selecting the four already installed files once is enough. The inspection
uses metadata and locally hashes their bytes; it starts nothing. Retain the
single printed inventory SHA-256 separately. Use `--runtime-pins
<inventory path> --expect-runtime-pins-sha256 <retained digest>` with
`ObservePhone`, `ComposeObservation`, and `ReviewCleanup` instead of manually
computing or entering individual executable digests. Each tool still rechecks
the executable it uses. The inventory gives the canonical command for the
already reviewed listeners; launching or operating those listeners belongs
only to the authorized operator. The presence of expected local files, or a
matching command line, does not verify which driver code a running process
actually loaded.

### Walk through the isolated Windows Normal bench
1. From the paired private source ZIP and source manifest, follow
   `GETTING_STARTED.md` and the native install guide using their absolute
   file paths and retained manifest SHA. This installs the pinned PUMA
   Python environment only. Keep the existing Canvas install unchanged.
   Use a fresh, explicitly chosen dedicated data folder for test registration
   and all subsequent steps.
2. Generate the installed-file inventory described above. With the
   existing approved Appium installation, the authorized operator (not
   Canvas) starts one reviewed loopback listener on port 4723 for the solo
   run and separate loopback listeners on 4723 and 4725 for the paired run.
   The inventory shows the exact allowed command lines and selected local
   package paths. Keep the intended existing Appium driver home and verify
   its runtime independently. An installed driver is not evidence it loaded
   correctly; stop if it cannot be identified.
3. Start Normal in `-ReviewedDiscoveryOnly` with the exact approved USB
   and/or enrolled Wi-Fi endpoint(s) and `-DataDir $DedicatedData`. In Setup,
   discover only the proposed test phones and register their exact identities;
   confirm the test-device pledge on each. Use distinct actual phones, not
   USB and Wi-Fi transports to the same physical phone.
4. For the solo target, use the wrapper's ObservePhone and ComposeObservation
   steps above, passing the same retained inventory and digest, exact phone
   identity and the known listener PID and ports. Record the separately
   observed clean signed-out offline app and no pending prompts. Review
   Normal setup and download the solo launch ZIP using the true machine
   records. Retain the archive SHA-256 shown alongside the download.
5. In the installed Canvas directory, stage the download. This does not
   launch any runtime and preserves older solo or paired launch files.

```powershell
$stageArgs = @('--data-dir', $DedicatedData, '--archive', $ReviewedZip,
  '--expect-archive-sha256', $RetainedZipSha256)
$reviewed = & .\Invoke-PUMA-Canvas-BenchReview.ps1 -Tool StageReviewedInputs -ToolArguments $stageArgs |
  ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$reviewed) { throw 'Reviewed input staging failed.' }
$launch = @{}
$reviewed.PSObject.Properties | ForEach-Object { $launch[$_.Name] = $_.Value }
& .\Start-PUMA-Canvas.ps1 @launch
```

6. Use the isolated Normal page it opens. Add the pinned Chrome **Visit URL
   in new tab** action with only `about:blank`, bind the exact test phone,
   no screenshot, and no attached session recorder for this narrow
   supervised compatibility proof. Save, check, and approve that exact run
   (including any explicit app-version drift grant), then independently
   inspect the phone outcome. In **Runs**, retain the exact run receipt and
   export its portable package. Runner return does not prove success.
7. After a normally observed solo return, use ReviewCleanup in review-only
   mode with the same inventory; confirm separately with the shown challenge
   only if the manual and machine observations agree. Do not try to reuse an
   uncertain or interrupted phone. No new approval belongs to the cleanup.
8. Independently repeat the operator readback and preparation for both exact
   phones and distinct listeners. Generate, stage and use the paired ZIP
   after stopping only your prior isolated Normal instance. Author two
   separately assigned eligible blank-tab actions with no dependency edge,
   run by explicit approval, and inspect both phones. The run export reports
   recorded host action overlap only if the exact sessions establish it;
   independently confirm outcomes and cleanup separately. Do not report a
   hardware or concurrency pass if either phone or overlap is unobserved.
