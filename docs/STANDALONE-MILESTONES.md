# Standalone Canvas milestones

These eight gates interpret the standalone work in the 38-package programme. A pass is recorded once with tested source and outcome. Full evidence and explicit separate scope are in PROGRAMME-GATE-MATRIX.md. OpenVAL, Farm fleet ownership, Verify, Regress, Dex, Quest and optional research cannot be counted as standalone passes.

| Gate | Relevant programme work | Current result and completion evidence |
|---|---|---|
| M1 Reproducible baseline | PV-001, 002, 008 | Offline baseline passed on 05af73d: 68 unit tests and all seven clean Chromium journeys. Native Windows is M5. |
| M2 Supported editor, device and blueprint workflow | PV-007, 011, 019, 020 | Supported offline authoring passed on 05af73d and the recovered alternate-view/skin checks passed on the later source documented below: actual pointer and keyboard, explicit test phones, exact reciprocal contact authoring with no dispatch, individual and atomic whole-book transfer. Live authoring acceptance is deferred with M6. |
| M3 Immutable recorder, run receipts and portable round-trips | PV-009, 010, 012, 018, 019, 020 | Standalone M3 passed on a1b7809 (26/26 receipt and handoff tests). Existing standalone receipts and explicit plan/book round-trips verified, including corruption and no-observation controls. Cross-product .pumax/.pumatrace and KDL/Quest scope remain separate and are not represented by these files. The missing-linked-result regression reproduced against sealed Candidate 3 and passed after fix ee6e390: history marks the gap and the package remains incomplete. |
| M4 Durable multi-device and campaign planning/recovery | PV-023, 024, 025 | Offline Demo gate passed at 5e5a320: durable pinned rows, timed opt-in, separate due and actual times, paused restart, uncertainty review without replay and exact dual synthetic assignments. Farm queue, causal claims and receipt observation depend on authoritative shared contracts and external hardware controls. |
| M5 Clean Windows and staged fallback | PV-002, 005, 008, 033 | Native Windows Demo passed at `b70a0577` and exact integrated RC `5de2f9f`: fresh staged install, 33/33 pins, installed PowerShell launcher, occupied port, exact receipt and independent scratch fallback. See [bench proof](NATIVE-WINDOWS-BENCH.md). Normal physical and final distribution remain separate. |
| M6 Independently witnessed physical and practitioner workflow | PV-003, 004, 012, 017, 022, 023, 028, 030 | Explicitly deferred beyond offline v1; not run and not passed. |
| M7 Distribution, compatibility, community, training and maintenance | PV-008, 026–033, 034 | Not passed. Build eligible local maintainer/tests; separate genuine vendor profile, iOS/macOS, community/licence approval and publication decisions. |
| M8 Final release decision and sign-offs | PV-030, 033, 037 | Not passed. Record any excluded work and applicable gate owner sign-offs before scheduling public release. |

PV-013–016, 021, 029, 031–032, 035–036 and 038 are explained item by item in the programme matrix; no external deliverable or optional research is silently promoted into a Canvas pass. Desktop-runner expansion (Windows/Linux/macOS as subjects, not the Windows installer) is a future product-boundary question, not an assumption of Canvas v1.

Design lineage (Canvas-Design-Review.pdf, p.2): **Clear Canvas** remains the default dotted drag-and-drop work surface; **Step Stack** and **Phone Lanes** are alternate projections of the same plan, not separate drafts or execution permissions. Current guided reply/observe and editable Chrome starter stay opt-in, alongside the full action catalogue and Factorio-style nested books. Step Stack and Phone Lanes are now tested optional projections; activating them never saves a plan or starts a run. The alternate Blueprint blue skin uses the original slate/cyan light/dark palette and softened card treatment only on the authoring board; Standard appearance remains the default. Chromium checked 1366×768 light and 1024×720 dark for fitted card and text bounds, measured label contrast, keyboard focus ring, hover and selection, and retained genuine pointer drag, plan and run identity. Independent examiner testing remains M6.

### M4: local Demo queue increment

Library → Blueprint Preview → Preview trial rows → Check these rows → Save paused
rehearsal queue. Reopen it from Run records → Demo trial queues. Review the exact
saved plan and SHA-256, then resume and explicitly rehearse one row at a time.
This queue survives closing the server, including when paused. Manual mode has
no timer; neither mode initiates a PUMA action, Appium, handset call, run record
or device observation. Receipt fields for run and observation stay null.

The SQLite queue freezes the revision, seed, ordered rows, planned bindings and
preview fingerprint. Re-saving the same reviewed material returns the same
queue; a stale control/event sequence is refused. An OS ownership lock separates
live handling from recovery. An interrupted row becomes uncertain, not retried.
If its original local rehearsal receipt exists and matches the pinned trial,
review returns the queue to paused (or complete for the last row). If no receipt
exists, that queue remains held. Later rows cannot bypass it. Receipt IDs,
attempt IDs and planned row digests are inspectable alongside the event history.
This is not a signed or tamper-proof database.

Reproduce storage controls with `python -m unittest test_trial_queue -v` (put
`tests` on PYTHONPATH), and use `tests/cold_start_browser.py` for a two-server
browser check. This proves standalone Demo queue mechanics only; operational
campaign scheduling, capture/replay of effects, actual supported multi-device
runs and independent practitioner qualification remain separate.

Timed Demo rehearsal is a separate explicit opt-in on the saved queue. Choose
how many seconds until the first row and between rows (5–3600 each); it shows
the next due UTC time and can be paused. One profile owner admits one due row
at a time, ordered by due time then arm event. Actual admission and receipt
times remain separate from due time. Late rows are spaced from the actual
receipt and cannot burst-catch-up. Closing the owning server cancels armed
future work at the next clean start. An interrupted in-flight effect follows
the same hold-and-review policy. This does not schedule execution on any device.

### Preliminary product-consistency evidence (M2/M7; not release approval)

The Lichess planning indicator describes whether a proposed action can logically
follow from the model, not configuration, device readiness, execution or
evidence. Known same-app follow-ons rank ahead of eligible app switches.
Unknown, context needed and blocked verification remain distinct. A blueprint
classification checks entry compatibility and later steps against the saved template; device bindings and outcomes are not promised.

The provider contracts and no-dispatch Chromium check in
`tests/test_product_consistency.py` and `tests/consistency_browser.py` cover
the pinned same-app order, visible light/dark labels, exact timeout and nullable
iOS Auto-Lock choices, Slack positive indices/counts and the distinction between
board zoom (200%) and Open Camera zoom (0–1). UAT-081 is the original Open
Camera regression. Inputs like `.5` are canonicalised before saving the draft;
a rejected number remains visible without replacing the existing configuration.
The inventory in `tests/action_contract_inventory.py` describes exposed pinned
interfaces. It is not physical testing of each action and does not extrapolate
bounds for undocumented fields.

The separately frozen source `76e5e62` identifies itself as preliminary
`1.0.0-rc.1` and passed an isolated clean Windows install with 33 pinned wheels,
source-manifest checks and exact Demo receipt/export identity. A blocked-port
start and fallback into the earlier separate scratch installation were checked.
An empty Normal profile reported readiness not checked with no runs; this is
not a PUMA physical or a multi-device pass. Replaying the three revised
installation-document command blocks in PowerShell ReviewOnly resolved the
archive and manifest across separate download, staging and current directories;
no target was installed. Requalification is required on the integrated source.
