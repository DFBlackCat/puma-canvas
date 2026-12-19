# Native Windows Demo and fallback bench

**Passed 17 December 2026** for source `b70a0577e144221c851ae2a2b9b833d88fde0887`
on Windows AMD64 with CPython 3.12.6. Scope: clean application directories on
one existing Windows host, offline installation and Demo only. Not a factory
clean Windows host or an independent physical-phone test.

| Check | Result |
|---|---|
| Software inputs | Exact current and sealed Candidate 3 `a2aba75e317ffdb48fe5f1dc76bfbf463cbf1196` source archives verified. Complete NFI 7.1.0 Git history matched commit `2692ddc896c624d12ea8f8c877948992375cb877` and tree `8336f526e5e216a666745e0f697bad457e2009ef`. Both installs resolved all 33 checked wheels offline and passed pip check. |
| Build and launch | Separate fresh scratch roots and matching install receipts. Native Demo ran on Windows-assigned loopback ports. Actual installed PowerShell Demo launcher also reached HTTP 200 using `-Port 0 -NoBrowser` in a third fresh Demo data folder. |
| Port negative | An owned, unrelated loopback listener remained up; Canvas refused its selected port and did not create a profile. |
| Exact receipts | Both Demo runs independently verified by run ID, revision and separate ZIP digest. Current run `srun-0075d2c6cbb4` r1: SHA-256 `9aeca88429892140f55b5228259285b7346730167300ff548d5b9a9968001c7a`. Baseline `srun-4ad442e8eb38` r1: `9da25f893432c03274a8d5e2edbcbda6ebd5059e45eb6bda2bb4ffac2ca8c3fe`. Both completed with review, not physical observations. |
| Fallback | Reopening scratch Candidate 3 retained its original exact run and did not merge the current run. Previously installed Candidate 3 was not launched or modified; its receipt was independently hashed before and after. |
| Discovery edge | The Windows launcher could not find Jake's existing interpreter from the executor account. `-PythonExe` resolved the approved executable, checked Windows/AMD64/CPython 3.12/64 bit and avoided registration or machine changes. |
| Offline bundle edge | The first bundle exported from a shallow checkout lacked a parent and was refused. Rebuild from complete upstream history and prove a clean clone, not just matching tag text. Do not continue a partial installation. |

No user browser, operational data, live handset, new machine dependencies,
profile migration or installed/default shortcut changes. Actual distributable
files, release identity and release approval remain separate.

## Exact newer runtime qualification

Source `515696c3624c3358cc4c96c1a8d78c41a5e91548` passed on Windows x64 in
another clean install using the existing approved interpreter and complete
offline inputs. Internal archive SHA-256
`c4fd0aa33c3bb0f46b77c0205656d46033b1f9714d77038d3109eb1591eb4b0a`;
all 93 installed archive files matched, and all 33 runtime pins matched.
The installed Demo PowerShell launcher reached HTTP 200 on an OS-selected
loopback port. Demo return stayed `completed_with_review`; full run ZIP and
portable export were verified and re-import preview created no extra run.
The empty Normal profile had zero devices and zero runs and reported
driver status `not_checked`. Occupied port was refused without touching
the other listener or creating a profile. Original verified scratch
fallback preserved its exact run. The active/installed baseline receipt
was unchanged. No device was accessed and no browser opened.

## Next witness tasks, not yet performed

Use the [recordable examiner and test-phone cards](STANDALONE-ACCEPTANCE-CARDS.md).

1. **Physical supported action:** on an independently authorised test handset
   and a separate Normal profile, pin phone/app/PUMA versions, establish an
   independent pre-state, label the intended action, and record the independent
   post-state with source and time. Start with a benign non-messaging action.
2. **Interruption and absence:** plan a recoverable pause or disconnect at an
   agreed point. Keep earlier observations and retained run attempt. A missing
   outcome must stay missing. Preserve clocks and distinguish an interrupted
   runner from a device-side change.
3. **Two devices, if separately authorised:** bind each exact test phone and,
   if needed, each consenting test account once. Refuse duplicate assignments.
   Plan a dependent observation with its own source; do not infer receipt,
   delivery or causal timing from sender return or wall-clock order.
4. **Uncoached examiner in Demo first:** find and edit the example, make one
   success and one deliberate failure, preserve and reopen the first record,
   and explain what independent observation would be needed. Record steps
   missed, coaching, time and concrete friction without treating a scripted
   browser test as practitioner acceptance.
