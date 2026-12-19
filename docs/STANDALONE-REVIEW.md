# PUMA Canvas: standalone review

Canvas lets you drag phone actions onto a board, save them as a plan, and
inspect what actually happened when you rehearse or run it. Start with Demo:
you can practise the whole workflow without connecting a phone.

**Release status:** unpublished preliminary candidate. The sealed Candidate 3
instructions describe a different, older build. The current source is **1.0.0 · Offline**. Use the reviewed **source commit** and retained archive SHA-256 to identify the exact candidate, not the label alone. No current Windows installer is supplied here.

## First exercise: two rehearsals, two distinct records

1. On an approved Windows x64 test computer, review the
   [separate-install and fallback process](CANVAS_NATIVE_INSTALL.md).
   Start **Demo** on the printed local address, not a tab left from an earlier
   install. No ADB, Appium, phone or internet connection is needed for this
   exercise once the installation exists.
2. Choose **Load → Open example → Rehearse → Inspect run**. The example checks a
   simulated display brightness and a test URL. Retain the run ID and plan
   revision. **Export → Full package · ZIP** keeps a copy you can inspect outside
   Canvas: extract it and open **OPEN-FIRST.html**. Save the ZIP SHA-256 from
   Canvas separately.
3. On the board, edit **Try a test URL** to `https://example.test/missing`,
   apply and save. Rehearse again. The second result should report that the
   simulated URL did not load. In **Run records**, the first run keeps its
   original URL and revision. An internally consistent ZIP can contain a
   failed step.
4. In **Load → Check a saved run ZIP…** on the Offline preview, use the separately recorded hash. The private rc.2 calls the same entry **Check a saved package…** and can also read .pumax separately.
   A match checks the package, not whether anything happened on a handset.
   Inspect the report for the difference between a returned result and a
   separately recorded observation.

## What you can do

| Where | Supported, tested workflow | Limit |
|---|---|---|
| **Clear Canvas**, **Actions** | Drag/search actions; use one plan across the board, Step Stack and, where assignments allow, Phone Lanes. | The catalogue describes pinned PUMA contracts. Appearance in it is not a compatibility or handset execution result. |
| **Blueprints** tab | Preview and drag a starter or blueprint, edit parameters, save to books, move a nested book as a bounded JSON file. | Imported plans and books never run automatically; mapped devices and permissions stay local. |
| **Phones** | Review planned device and role bindings. A configured contact can draft an optional reciprocal reply from its exact counterpart. | Demo does not touch phone accounts. An offered draft is not sent, delivered or observed. |
| **Run records**, **Export** | Reopen exact run/revision, inspect source and original time, and keep original records alongside any amendment. Choose editable plan, Python, or recorded run explicitly. | A portable plan is not a run. Imported or missing sources are not promoted to observations. |
| **Demo trial queues** | Save reviewed Blueprint trial rows in order; pause, rehearse one, or separately arm a local timer. Find saved queues in Run records. | A rehearsal receipt records only local queue progress. It contains neither a handset run nor a device observation. |

For a short authoring walkthrough, use **Quick guide** in Canvas. See
[known boundaries](../KNOWN_LIMITATIONS.md) and [diagnostics](../TROUBLESHOOTING.md).
On an occupied port use `-Port 0` with the same launcher. Keep distinct
installation roots and profile folders; use the reviewed install receipt and
[manual fallback steps](CANVAS_NATIVE_INSTALL.md) rather than replacing either.

## What must pass before release

- **Clean Windows:** from an approved disposable x64 computer, verify the
  exact source and inputs, do a separate offline or approved online install,
  actually launch and run the exercise above; test missing dependency and
  occupied port; fall back into the previous root and verify its recorded
  history. Test the same release files to be distributed, not the Linux stand-in.
- **Test phones and people:** document each authorised handset, app/PUMA
  version and exact supported action. Observe the outcome independently,
  exercise interruptions and a prolonged session, and track the separate, not-run post-preliminary examiner walkthrough. A timed synthetic receipt cannot pass these checks.
- **Distribution:** record the native compatibility scope, lint/test results,
  third-party notices, matching source, and who maintains and supports it.
  Confirm acceptance and publication separately. No vendor export, iOS or
  macOS compatibility is claimed from Android Demo evidence.

[Milestones](STANDALONE-MILESTONES.md) ·
[All 38 roadmap dispositions](PROGRAMME-GATE-MATRIX.md) ·
[Licence](../LICENSE) · [Third-party notices](../THIRD_PARTY_NOTICES.md).
