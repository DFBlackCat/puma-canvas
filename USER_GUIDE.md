# PUMA Canvas user guide

This guide provides the task overview for PUMA Canvas `0.9.0-rc.5` on Windows x64 (local release candidate pending physical Mac, iPhone, and Android acceptance). Deep procedures, parameter tables, and edge cases live in the linked workspace guides under `docs/`.

## Workspace navigation

Switch between the five primary workspaces from the bottom bar or the top-left suite menu:

| Workspace | Primary tasks | Detailed guide |
| --- | --- | --- |
| **Home** | View live counts across devices, Library, Build, and Journal; follow the four-step optional setup checklist; control **Show Home on launch** | This guide |
| **Library** | Organise scenarios, blueprints, smart and custom collections, notes, tags, and **Datasets & Packs** (Synthetic Studio generation and uploads) | [Library and Datasets & Packs](docs/library.md) |
| **Build** | Author single-phone and multi-phone plans in **Canvas**, **Step stack**, and **Phone lanes**; configure Magic Variables and edge conditions; run scenarios | [Scenario authoring](docs/scenario-authoring.md), [Execution and recovery](docs/execution-and-recovery.md) |
| **Journal** | Review automated and manual entries, inspect screenshots and inline `.gtl` logs, record verdicts, filter with `WHERE`, and export multi-phone bundles | [PUMA Journal](docs/journal.md) |
| **Device Manager** | Maintain persistent device biographies, operational states, **Reset Readiness**, identity reconciliations, Appium, leases, host nodes, and AVDs | [Device management](docs/device-management.md) |

Global utilities remain accessible in the top bar: **Phones** (quick discovery, phone roles, personas, and offline phone entry), **Help** (`/help.html`), and **Settings** (appearance, board colours, smart snap, timezone, audio cues, workstation doctor, and optional strict bench controls). Press **Ctrl**+**K** (or **Cmd**+**K**) outside **Journal** to open the global Quick Jump palette; inside **Journal**, **Ctrl**+**K** opens the Journal command palette.

## Common workflows

### Authoring and reusing plans

1. In **Build**, drag actions or blueprints onto **Canvas**, or double-click empty space to search.
2. Select a card to open the step inspector, assign its target phone or role, enter parameters (or insert Magic Variables), and select **Apply**. Secondary optional action parameters live inside the collapsible **More options** drawer (showing how many are set), and contextual **Next steps** chips suggest follow-on actions where applicable.
3. Expand **Overrides & run settings** to configure per-step repeat, wait delay, timeout, failure behaviour, pinned-version enforcement, screenshot capture, and GTL recording.
4. For simulated location or route workflows, note that `device_location` (Android) and `ios_device_location` (iOS) steps inject software coordinates (not physical travel) inside a scoped persistent per-device session worker. Inspect cleanup outcomes and any `residual_location_state_possible` warning before trusting subsequent location state.
5. Save reusable multi-step graphs as versioned blueprints in **Blueprints** > **Save as blueprint**. See [Blueprint development](docs/blueprint-development.md).

### Preparing devices and test data

1. Use **Device Manager** > **Device prep & info** to inspect hardware details, installed app versions, recorded accounts, clock offset, and state records.
2. Set a handset to **Quarantine** or **Maintenance** with an optional reason to prevent accidental selection in the **Library** launch modal.
3. Open **Library** > **Datasets & Packs** to generate seeded synthetic packs or import user-supplied CSV, JSON, JSONL, text, or media datasets.

### Running and monitoring

1. Confirm the plan is saved, then select **Run** (or open **Run options** for **Step through scenario**, **Repeat scenario**, or **Run selected actions**).
2. Watch status borders, elapsed timers, and long-running prompts (`60 s` warning, `120 s` critical) during execution.
3. If an interruption or failure occurs, select **View failure & logs** to jump directly to the matching **Journal** entry. See [Execution and recovery](docs/execution-and-recovery.md).

### Reviewing and exporting records

1. In **Journal**, toggle **Quick Record** (**Shift**+**M**) to log manual or retrospective entries and capture live ADB screenshots without Appium.
2. Select an evidence chip to inspect images or inline `.gtl` logs (including plain-English 0-byte fallback diagnostics from `results.json`).
3. Use **Export** to produce `.xlsx`, `.csv`, `.jsonl`, `.json`, `gtd-dossier.html`, `gtd-provenance.jsonld`, or full `.zip` packages with `OPEN-FIRST.html` and `SHA256SUMS.txt`. All timestamps default to `Europe/London` and support 419 offline IANA timezones.

## Related references

- [Feature reference](docs/feature-reference.md) for keyboard shortcuts, CLI subcommands, theme matrix, audio cues, and Settings tabs
- [Application compatibility](docs/application-compatibility.md) for the 23-application / 252-action register, shared location/route APIs, and version-drift handling
- [Practitioner parity summary](docs/parity/PRACTITIONER_PARITY_SUMMARY.md) for what remains outside Canvas compared with native `pumapy==7.1.0`
- [Physical acceptance card](docs/parity/PHYSICAL_ACCEPTANCE_CARD.md) for dedicated Mac, iPhone, and Android Gate J checks
- [Troubleshooting](TROUBLESHOOTING.md) for installation, connection, execution, and export issues
- [Known limitations](KNOWN_LIMITATIONS.md) for current platform and beta boundaries
