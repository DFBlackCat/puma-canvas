# Canvas Candidate 2: practitioner stability pass

Base: Candidate 1, commit 0ed2fddace019f0e6862f1c5c007d6fcb8e07006. This is
an isolated development candidate for invented test material. It is not a
release or a validated method. Do not open an older installation's data folder.

## Try it

Use the fresh Demo launcher. **Phones**, **Library**, **Run records**, **Export**
and **Settings** now have labelled controls. The right-hand **Actions** list
still searches the native catalogue. Drag a Chrome action onto the existing
Infinite Canvas. Open **Library**, search for **Browser activity (Chrome)**, and
drag the existing blueprint onto the canvas. Check the phone/roles and the two
URL inputs. Adding, dragging, moving, configuring, importing, or downloading a
plan does not run it. An external file dropped on the canvas is not opened.
Use Library → Import to inspect a blueprint or Load → Check a saved run ZIP
to inspect a saved package; neither constitutes a replay or a device observation.

Draft JSON is the editable plan, portable JSON asks you to map roles again,
Python is source text and **Run records** is where you find past run files.
Recorder **Full review → Original time and source** keeps the exact reported
value separate from Canvas's UTC record timestamp. Corrections add a record;
they keep the first entry, its source value, author as entered and reason.
Export column order is unchanged up to the last former column; new audit
columns follow it. Files that depend on an exact number of CSV columns should
be checked against this candidate. UTC and the original offset are not the
same as a named display timezone; no timezone viewing preference is added.

## Identity and provenance

For the guarded single-recipient actions in the pinned catalogue, a plan
assigning a second phone must resolve the exact recipient to one configured app
account on that phone. Current sender/target generation, app/platform, account
and saved binding are checked. Duplicate display names are not unique IDs;
choose a unique address or app-visible test contact. Phones → Configure →
Recipients has an optional peer-account link scoped to the chosen app. A
practitioner confirms the test logins. Neither a profile match, a Send tap,
an upstream return, nor the presence of raw “PASS” proves delivery or
persistence. Existing unlinked contact text is still usable for ordinary plan
authoring; if used without a target phone it remains unbound. Multi-member
groups, unrecognised actions, imported actions, and runtime-supplied identities
are not covered by the paired-account check. This is not a universal recipient
detector or a new automation mode.

Imported files remain reported material with unestablished execution channel.
Their declared status/clock are retained as reported. Import again cannot
overwrite a stored record using the same path. A historical run lacking a
Canvas dispatch tie is unclassified rather than promoted using claims in old
file metadata. Hashes attest only to the checked bytes.

## Scope and next release gates

| Gate | Evidence this candidate can supply | Still needed |
| --- | --- | --- |
| Existing composition/restore, recorder and export | Actual local native entry point, Chromium pointer and keyboard, synthetic reference and negative controls | Test independent examiner workflow, including assistive technology as relevant |
| Native distribution | Pinned PUMA compatibility/catalogue and extracted content, PowerShell archive/list checks | Independent Windows clean-room installation and actual distribution checks |
| Real device/account | No send during this build; only compile/guard refusals, synthetic figures, and pinned catalogue | Explicitly authorised test phones, separate harmless Chrome and paired messaging fixtures, inspect both endpoints; no general Android/iOS claim |
| Record integrity | Synthetic amend/fault-recovery and timestamp/export projections | Independent evidence walkthrough, desk review of external export consumers, supported compatibility/rollback window |
| Release decision | Private candidate; original branch, package and user installation unchanged | Practitioner UAT and governance gates PV-003/PV-004/G0 before calling it stable or publishing |

No overlay redesign, phone installation, live account dispatch, remote Git
changes, autonomous runs, or Quest/OpenVAL changes. No publisher marks are
reintroduced. Earlier icons remain excluded pending rights confirmation.

## Next bounded design work

1. Keep one experiment canvas. An optional **Draft a thread** entry should
   show explicit sender/target names and stable app-account/phone choices,
   preview a small editable set of alternating draft blocks, and expose a
   visible **Exit thread drafting** button. Add no blocks or dispatch after exit.
   Reuse an existing verifiable observation action only where the actual pinned
   catalogue supports its stated meaning; otherwise leave a labelled original
   observation/manual check. A sent-state check is not a recipient delivery
   check. An attachment offered must exist in the pinned catalogue for that
   app, platform and version. No unbounded append or automatic dispatch.
2. Use the same preview and placement for one-app starters (Chrome, Files,
   Settings). Show which input still needs a value and offer the full real
   action list, not just what fits the recipe. No auto-run or forced setup.
3. Validate a named-timezone display separately from canonical timestamps and
   exports. Fixed UTC, Europe/London and America/Los_Angeles are different
   display choices. Test DST folds and gaps using independent exact samples.
4. Consider a revisioned opt-in runtime manifest check separately from updates:
   a mismatch can block or display, never install or change the verified
   environment by itself.

Design references: [W3C APG disclosure pattern](https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/)
for labelled, keyboard-reachable opening controls; [Android Debug Bridge](https://developer.android.com/tools/adb)
for the phone-side USB authorisation prompt and separate optional wireless setup;
[ECMA-402 Intl DateTimeFormat](https://tc39.es/ecma402/2025/) for the distinction
between named-zone presentation and captured timestamps. No completed UAT or
accessibility certification is implied by these references.
