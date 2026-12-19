# Read an interrupted run

Open **Run records → Inspect** and look at **What happened before interruption?**. Each group is the phone that was meant to do the work. A recipient is shown as the recipient, not as a second execution.

- **Runner returned:** Canvas has a host receipt for this attempt. It does not prove the change happened on the phone.
- **Stopped before dispatch:** the host recorded that it stopped before handing this attempt to the runner.
- **Activity may have happened:** an attempt was admitted and its effect is uncertain. Do not repeat the activity on this evidence.
- **Outcome unknown:** there is no conclusive receipt for this slot. Missing receipts, later observations and the saved step cursor are not proof that it didn't run.
- **Held for predecessor/phone review:** before considering a new run, reconcile the upstream result or the phone. This describes what needs review, not whether an earlier action was actually skipped, or whether a phone is now cleared.

The view uses the saved revision or its recorded step list, not today's blueprint book or draft. Missing revision, missing pins, or inconsistent evidence limit the claims it can make. Gaps in a repeat appear as planned positions, not invented attempts. The time an interruption was detected is not the action's end, duration or proof that two handsets ran together.

The same review is in the offline HTML and execution manifest. Original host receipts remain available separately. Opening this view never starts, resumes, retries, or clears a run.

The workbook counts host receipts separately from planned slots without a matching receipt. It never reports an interrupted run as a collection of passed or skipped steps. In v1 JSON, the legacy `outcome_counts` keys are retained for compatibility, but `outcome_counts_scope: not_a_verdict_after_interruption` means they are suppressed. Use `interruption_review.summary` instead. The raw host receipt stream remains unchanged even when it disagrees with the plan or itself.

Review record: the first private projection (`cb6ec3da7a9aa7811a3db910a7804317e6773548`) was **held**, not accepted. It leaked recovery bookkeeping into the workbook headline and could overstate malformed plan or contradictory receipt facts. The correction is for independent review only; neither revision is evidence of Windows or live handset acceptance.

Review record: `e8e9d1b3b30646ab57620e80d52af0229199d681` was also **held**, not accepted. It could repeat an excluded-by-selection claim for a node that had an admission or when selection scope was not established. It could also project a positive return when a receipt named a different source (physical versus synthetic). A disputed receipt remains in the raw record but cannot fill a planned slot. The correction describes an exclusion only as the scope of a confirmed saved selection, never as an execution finding.

## Make a new plan from untouched actions

After losing a worker, recent Complete runs can also show **Prepare untouched work** in **Runs → Inspect**. Use **Create new draft from untouched actions** to save the listed steps under **Load**. Your open canvas and the original run are not changed. Open the new draft, choose the phones again and check the starting conditions before making any decision to run it.

**What gets copied?** Only direct actions whose matching, saved queue record proves that the host worker never entered them. If an earlier action may have affected a phone or recipient, other actions on that phone are held. An action also stays out if its predecessor is held or if it depends on a previous output, session, approval or repeat. Conditional links are copied only with both ends. No earlier action, permission or phone assignment is restored. One recovery draft can be created per run; another click won't replace an edited or deleted draft.

A **queued** host record is not a handset observation. Older records, missing or conflicting records, selected/step/repeated runs and expanded blueprints remain review-only. The offline manifest includes the matching host checkpoint where available, not the later state of the draft. Nothing here establishes live handset acceptance.
