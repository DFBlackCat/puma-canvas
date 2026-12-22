# Execution and recovery

This guide covers execution modes, safety gates, concurrency locking, live monitoring, interruption handling, Phase-1 app recovery, manual checkpoint resumption, and reading interrupted runs in PUMA Canvas `0.8.0-beta.7`.

## Execution modes and transport gates

In `0.8.0-beta.7`, the unscoped physical-execution path (`device_ownership.require_qualified_physical_transport()`) fails closed unconditionally and raises `PermissionError`. `puma-canvas doctor` accordingly reports `physical_transport_qualified: false`. Two gated paths reach `action_runner.py`, alongside two offline paths:

| Mode | Trigger | Target | Key behaviour |
| --- | --- | --- | --- |
| **Quick Run** (direct local) | **Run** in Normal mode (non-Demo) | Connected Android handset or managed AVD | Requires saved plan, confirmed `hardware_serial`, saved operator pledge (`test_device_pledges`), cooperative OS lock, and sealed dispatch (`canvas.owned-dispatch/1`). Non-blocking teardown warnings on unclean exits |
| **Strict reviewed bench profile** | `Start-PUMA-Canvas.ps1 -ReviewedBenchProfileSha256 <sha256>` | Exact pinned USB or Wireless ADB endpoint | Enforces `normal-bench-profile.json` (v1/v2), exact Appium listener and driver pin, and hard quarantine blocks until independently cleared. See [Strict bench Windows eligibility](WINDOWS-NORMAL-ELIGIBILITY.md) |
| **Demo rehearsal** | **Run** in Demo mode (`rehearsal.py`) | Static fixtures (`SYNTH-DEMO-001`, `SYNTH-DEMO-002`) | Executes offline through the real scheduler with no ADB or network access. Supports only `settings.get_brightness` and `google_chrome.visit_url_new_tab` on `https://example.test/...` |
| **Trial queue** | `/api/trial-queues` (Demo only) | Synthetic local queue | Schedules delayed/spaced synthetic rehearsal trials (5–3,600 seconds) with lease authority and cold-start foreign-schedule disarming |

Run options inside the **Run** split button (**Build**):

- **Run complete scenario:** Executes the full compiled DAG in topological waves.
- **Step through scenario:** Pauses after each step with the `#test-stepper` bar for advancing, pausing, or aborting.
- **Repeat scenario:** Repeats the full scenario 2–50 times (default 3).
- **Run selected actions:** Runs only the currently selected subset (on Windows strict bench checks, complete-plan execution is required).

## Scheduler, locking, and Appium management

- **Topological wave scheduler (`puma_canvas/engine/scheduler.py`):** Computes concurrent waves across independent phone tracks, evaluates AND-joins and edge conditions (`always`, `on_success`, `on_failure`), honours muted tracks, and supports `halt_all_phones` abort propagation.
- **Cooperative OS locking (`device_ownership.py`):** Uses `msvcrt.locking` on Windows (`fcntl.flock` on POSIX) with UUID fencing tokens and isolated lock namespaces for synthetic profiles. Prevents concurrent runs from driving the same handset simultaneously.
- **Saved-plan integrity (`normal_saved_plan.py`):** Seals the saved graph revision before execution and blocks mid-run overwrites or drift.
- **`DeviceProvider` seam (`puma_canvas/device_provider.py`):** Abstracts reservation leases and immutable environment snapshots across `LocalAdbDeviceProvider` and `FarmDeviceProvider`.
- **Persistent Appium manager (`puma_canvas/persistent_appium.py`):** Thread-safe, lease-aware W3C/Appium session manager supporting session reuse across steps within one lease while enforcing session-ID hashing and loopback URL normalisation.
- **No automatic post-activity retry:** Once an action starts on a device, Canvas never retries it automatically, preventing duplicate messages, posts, or deletions.

## Live execution monitoring

While a run is active, **Build** displays:

- A floating execution overlay (`#run-overlay-pill`) with live elapsed timers, progress indicators, and status borders (blue running, green returned/confirmed, amber stopped/review required or version drift, red failed/rejected).
- An always-visible **Stop** button across the top bar, overlay pill, and run inspector with immediate **Stopping…** feedback.
- **Long-running step prompt:** Steps running past 60 seconds show a warning state; past 120 seconds, a critical state with a floating `?` prompt letting the operator log a dismissed system prompt, stop the run, or dismiss and reopen via the `? Slow` chip.
- **Halted-run status and Journal jump:** Stopped or review-needed runs display **Stopped · review required** with an amber indicator, inline stop reason, and direct **View failure & logs** buttons on the overlay, step popover (`#exec-node-popover`), and right-click execution context menu (`#exec-step-ctx-menu`), jumping directly to the matching **Journal** entry on the **Evidence** tab.

## Interruption handling

PUMA Canvas implements a layered interruption architecture:

- **Declarative registry (`interruption_registry.py`):** Stores nine built-in multi-signal rules in `interruption_registry.json` with versioned approve and rollback support. Explicit trust ranks separate safe dismissal categories from sensitive categories.
- **Forbidden-grant guard:** `FORBIDDEN_GRANT_LABELS` and `selector_has_forbidden_grant()` block automated clicking of permission grants or consent confirmations (such as `Allow`, `Grant`, `Accept`, or Chrome EEA privacy opt-in `Turn it on`).
- **Optional AI interruption classifier (`interruption_classifier.py`, experimental):** Disabled by default (`PUMA_AI_CLASSIFIER_PROVIDER=none`). When explicitly configured for `ollama` or `openai_compatible`, it strips secrets, scans for prompt injection, wraps untrusted UI XML inside `<UNTRUSTED_UI_DATA>`, forbids grant strategies, and always returns `trust_level="ai_proposed_pending"` with `requires_operator_approval=True`. The classifier has zero ADB or Appium access.

## Phase-1 app-restart recovery and manual checkpoints

- **One-shot pre-activity restart (Quick Run only):** If an app opens on an unrecognised screen outside PUMA's `StateGraph` before an action starts, Quick Run performs one logged restart of that app (`app_restarted_pre_activity`). Strict bench profiles remain pause-on-unknown-state.
- **Manual checkpoints (`puma_canvas/engine/manual_checkpoint.py`):** When execution reaches a `manual_checkpoint` step, Canvas pauses at the boundary, displays elapsed time, target phone, instructions, operator note field, and optional evidence attachment, and offers **Confirm completed & resume**, **Skip step**, or **Stop scenario**. Resuming via `POST /api/scenario-runs/<id>/resume` verifies `fresh_state_sha256` and `device_epoch_id` using constant-time `hmac.compare_digest` without consuming the single-use resume token on mismatch.

## Teardown notices versus strict quarantine holds

- **Standard Quick Run:** If an Appium session does not close cleanly, Canvas records a non-blocking teardown warning pointing to the affected action. Operators can confirm the phone is idle and clear the check under **Settings** > **Runtime & about** > **Strict bench cleanup checks** (**Mark phone idle & clear check**).
- **Strict reviewed bench profile:** Unclean teardown or ambiguous state writes durable quarantine markers (`.pending` / `.jsonl` and `cleanup-audit.sqlite3`) that block unattended reuse across transports until reviewed independently via the interactive cleanup tooling.

## Reading an interrupted run

Open a run from **Journal** or **Library** > **Operations** and review the interruption summary (**What happened before interruption?**). Groups correspond to the phone assigned to perform the action; receiving handsets are not counted as duplicate executions.

| Status label | Meaning |
| --- | --- |
| **Runner returned** | The host recorded a receipt for this attempt; does not independently confirm the on-device change |
| **Stopped before dispatch** | The host stopped before handing the attempt to the runner |
| **Activity may have happened** | The attempt was admitted and its effect is uncertain; do not repeat on this evidence alone |
| **Outcome unknown** | No conclusive receipt exists for this slot; missing receipts or cursor positions do not prove non-execution |
| **Held for predecessor/phone review** | Upstream result or handset state requires reconciliation before scheduling a new run |

The interruption view projects from the saved scenario revision and recorded host receipts, never from the current draft. The same projection appears in the offline HTML dossier and execution manifest (in JSON v1, `outcome_counts_scope: not_a_verdict_after_interruption` marks legacy `outcome_counts` suppressed; read `interruption_review.summary` instead).

### Creating a draft from untouched actions

After losing a worker process on a complete run, **Prepare untouched work** > **Create new draft from untouched actions** saves eligible steps as a new draft without altering the original run or open board. Only direct actions whose saved queue record proves the worker never entered them are copied; actions downstream of an uncertain step, dependent on prior outputs/sessions/approvals/repeats, or on a held handset are excluded. Canvas never auto-resumes a lost worker process.

## Controlled browser witness harness

`puma_canvas/controlled_browser_harness.py` provides a loopback-only (`127.0.0.1`) HTTP witness server with nonce tracking and routes `ok`, `redir`, `missing`, `download`, and `control` for repeatable browser experiments. Receipts prove server-side receipt only (`SERVER_RECEIPT_ONLY_DISCLAIMER`) and do not establish browser caching, rendering, or device persistence.

## Execution ledger

Run events are written to `AppendOnlyLedger` (`ledger.jsonl` plus atomic `ledger_manifest.json`) using canonical JSON SHA-256 hash chaining from `GENESIS_HASH = "0" * 64` (optional `durable=True` fsync). Because the ledger has no off-host signing or anchoring, local rewrite remains technically possible if an attacker controls the host filesystem.
