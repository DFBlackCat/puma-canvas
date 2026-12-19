# Standalone Canvas: acceptance cards

**Status: not run.** Neither a phone nor an examiner has been enrolled. This
protocol adds no approval to act. Use only synthetic work on explicitly
authorised test devices; no live police data, personal accounts or outbound
messages. Source for the qualified Windows app: `b70a0577e144221c851ae2a2b9b833d88fde0887`.
See the [native Windows bench](NATIVE-WINDOWS-BENCH.md) and
[staging/fallback guide](CANVAS_NATIVE_INSTALL.md). If the runtime or candidate
source changes, record the new identity and repeat the relevant checks.

## A. Windows examiner walkthrough (no phone)

**Set-up for observer only:** use the exact Windows QA installation's
`Start-PUMA-Canvas-Demo.ps1 -Port 0` in a **new separate Demo data folder**.
Use the newly printed address. Start empty. Give the examiner only the bold
task statement below; the observer must not coach. This tests findability and
understanding, not examiner competency. Set a 15 min observation limit; record
times, abandoned attempts, and any help given before retrying.

**Build a phone activity plan from the example, save it, and keep a record of
what happened. Try it again with the test URL ending in `/missing`. Show me
where the earlier result went, then explain what either record proves about a
real phone.**

Observer checks (don't read these out):

- Finds the editable plan and records two distinct test attempts. Success path
  can say `completed_with_review`; the changed plan must show the deliberate
  failure once, not the previous result. Keeps exact run IDs/plan revisions
  and recognises that a valid ZIP can contain a failed step.
- Finds **Run records** and reopens the original. Exports one full ZIP via
  **Inspect run → Export → Full package · ZIP**; opens `OPEN-FIRST.html`
  and verifies separately recorded ZIP SHA-256. Compare exact test URL,
  synthetic origin, run ID and revision against the screen.
- Explains plainly that the first result is a synthetic return, not evidence
  that a real browser loaded a page. Record their own words; do not rely on
  terminology recall. If a point required help, record it as assisted and
  rerun separately after discussing friction, not as an uncoached pass.

## B. Optional physical bench, only with separate approval

**Bounded Moto G32 choice:** first approve one owned, inventoried test handset,
one action, no accounts and a separate Normal test profile. Use
**Android Settings → Read brightness** (`settings/get_brightness`); allow only
opening Settings and reading the displayed percentage. No permitted change to
brightness, adaptive mode, radio/network state or permissions by the run.
The separately consenting owner handles device authorisation; don't change
debugging or local security controls on their behalf. Appium/PUMA readiness
and the installed Settings contract are checked first. This action's pinned
upstream method reads the *displayed Settings percentage*; raw Android
brightness values are not equivalent. If Settings doesn't display a stable
numeric percentage when observed by the witness, do not run this case and
mark it unsupported on that version.

| Step | Operator and independent witness | Pass / stop |
|---|---|---|
| Set identity | Record software hashes/pins, OS and Settings versions, the agreed test-phone alias and restricted bench asset ID. Disconnect/unlist any other device from this procedure without modifying it; leave out personal accounts. In the plan open **More → Review planned phone bindings**. | The authorised ID and origin match exactly. An aliased name, serial fragment, or mode label alone is insufficient. Stop on ambiguity or unexpected scope. |
| Negative first | In a separate disposable draft leave the action unassigned. Try the local plan check only. Then use the offline Demo profile to confirm real-device execution is unavailable/refused. If testing a wrong physical role binding, select only an explicitly authorised second blank test device and use *read-only* binding review; don't dispatch to it. | Missing identity or wrong origin blocks/unassigns the plan. A second valid physical device is not inherently unauthorised by Canvas: if its exact ID is not the intended one, the witness catches the displayed mismatch, stops and records no dispatch. Record interface wording and verify there is no extra run. No unsupported claim that a same-origin device always triggers automatic refusal. |
| Observe, then run | Independent witness privately records the visible numeric Settings percentage (e.g. 45% only if actually shown), phone identity, timestamp with offset and screen used. Operator saves the plan and explicitly authorises the single read on this ID. Record driver access only if authorised; use no preview data to set the expectation. | Compare precise displayed percentage to the recorded PUMA return. If the screen changed on its own, point-in-time comparison is inconclusive; do not pick a convenient later read or call it independent evidence. A matching return does not prove a durable app artefact. |
| Interruption | In a separately authorised dry branch, approve disconnect or cancel at a known safe boundary **before** the read, or cancel an in-progress read if observable and explicitly agreed. No mid-write interruption is part of this card. Record whether the attempt existed, time and owner. Reopen the record following the approved bench procedure; do not auto-replay a lost or unknown attempt. | No dispatcher loss becomes success. Any unfinished or unavailable result remains interrupted, unknown or not attempted as appropriate. Earlier completed records and ZIP hashes remain identical. If the action completed before the interruption, record that attempt as not testing the intended boundary. |
| Seal records | Retain plan ID/revision/hash, run and attempt IDs, display reading and evidence reference, exact check time(s), runtime/profile manifest, exported full ZIP and separately retained SHA-256, package checker output and unmodified earlier record. Record refusal/no-dispatch trace if applicable. | Package consistency and independent observation are separate results. Preserve failures and notes. No operational identifiers or account data in anything shared publicly. |

### Optional second handset: only after the single-read gate

Approve both blank test devices, exact role IDs and a witness for both screens.
Save a two-step plan with independent Settings reads, binding **Read A** and
**Read B** to their respective devices. If both visible percentages happen to
match, mark the swap-discrimination control unavailable, or choose separately
authorised fixtures whose starting values already differ. The app must not
change either phone to manufacture separation. Use explicit ordering only if
the saved contract supports it; otherwise run the exact reads as two separately
reviewed steps and do not claim automated ordered multi-device execution.
Compare expected/returned/observed for each ID separately. Repeat the same
device assigned to both **distinct** roles in a draft plan where the respective
binding control supports that refusal. A mismatch, unsupported or unavailable
order, or uncertain interruption is a documented limitation, not a pass.

## Blank record (do not prefill outcome)

| Run card | Mode / exact build | Profile + plan / revision | Approved scope and witness | Expected independent reading | Observed source and clock | Runner return / refusal | Run/attempt IDs + ZIP SHA-256 | Status / friction |
|---|---|---|---|---|---|---|---|---|
| A examiner | | | | | | | | Not run |
| B physical A | | | | | | | | Not run |
| B interruption | | | | | | | | Not run |
| B physical A/B optional | | | | | | | | Not run |
