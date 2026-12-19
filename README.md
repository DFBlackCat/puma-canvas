<p align="center">
  <img src="ui/assets/canvas-mark.png" alt="PUMA Canvas" width="320" />
</p>

# PUMA Canvas · private 1.0.0-rc.2 qualification

**A saved plan is not a run. A run is not proof.** Build a sequence of phone activities, check its inputs, and review a record of exactly which revision was attempted. Keep that record when the plan changes.

**Private qualification, not a release.** Use invented material in an isolated test environment. Normal can author scenarios, but physical PUMA execution has not passed the required qualification and the current build refuses dispatch. The archived Offline preview, public alpha, and Candidate 3 are different builds; keep
their installations and data unchanged.

For this qualification build see [Windows Normal authoring and readiness](GETTING_STARTED.md). The [offline preview review](docs/STANDALONE-REVIEW.md) describes the prior build, not this candidate.

## Start with Normal on Windows

1. [Check and install the candidate](GETTING_STARTED.md) in a new folder on a Windows x64 test computer. Online setup requires Python 3.12 x64 with the Python launcher, Git, and access to GitHub and PyPI.
2. Use the [Normal launcher](GETTING_STARTED.md) from the **installed** `canvas` directory with a fresh separate profile. Author, check and save a plan. The candidate blocks physical dispatch; Normal does not fall back to Demo.

### Optional software-only exercise

Start the explicit Demo launcher separately if you need to verify Canvas record and export machinery with fixtures. This is not part of Normal qualification.
1. **Load → Open example → Rehearse → Inspect run → Export**. Save the ZIP digest separately. Extract the ZIP and open `OPEN-FIRST.html` locally. Then deliberately make step 2 fail by changing the URL to `https://example.test/missing`.
2. Use **Run records** to reopen the first record. Compare its original URL, revision and run ID with the second. A package containing a failure can pass every file check.

### Which part is real?

| Component | What it does |
| --- | --- |
| Independent Canvas workbench | Edits plans and blueprints, checks inputs, schedules actions, stores runs, and assembles review packages locally. |
| [NFI PUMA 7.1.0](https://github.com/NetherlandsForensicInstitute/puma/tree/2692ddc896c624d12ea8f8c877948992375cb877) | Supplies application contracts. Its pinned source is installed separately. The normal physical path uses the PUMA automation runtime; this package does not demonstrate its operation on a phone. |
| Offline rehearsal | Uses the real Canvas save, check, scheduler, history and export paths. A small, local fixture replaces the final device action. It cannot prove a page loaded, a message arrived, or an artefact was stored or decoded. |
| Practitioner and independent reviewer | Decide whether any observation supports a claim and whether an independent check is sufficient. This is not automated by Canvas. |

For applications outside the two rehearsal actions, edit and check the plan but do not expect a synthetic run. Rehearsal is not a general Android simulator. An isolated Windows Demo installation passed for the earlier Offline preview; that does not qualify these bytes. Current Windows, physical execution, historical profile migration and examiner acceptance remain separate gates. Read [the limitations](KNOWN_LIMITATIONS.md) and [security notes](SECURITY.md) first.

## What changed

- An empty run history replaces the pre-filled result. Each rehearsal has its own ID and checked revision.
- Slow save responses cannot silently mark newer edits as saved. Stale rehearsals are refused rather than creating another revision.
- **Load → Check a saved package…** checks a Canvas run ZIP or .pumax against an optional separately recorded archive digest. `check_package.py` handles run ZIPs; `puma-canvas verify-chain` checks .pumax files. These checks do not establish that a phone action happened.
- Portable plans require local assignment and new permissions. Unavailable parameter values keep their JSON types. Application monograms replace publisher icons in candidate archives.
- Selection and view can be restored for the saved revision. Wheel zoom need not rebuild every card when density stays the same.

## Read next

[First run](GETTING_STARTED.md) · [Using Canvas](USER_GUIDE.md) · [Installation and rollback](docs/CANVAS_NATIVE_INSTALL.md) · [Troubleshooting](TROUBLESHOOTING.md) · [Changes](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

PUMA Canvas is independent of NFI; no endorsement is implied. Only share synthetic, checked material. Never attach account details, handset IDs, operational records or unreviewed logs to an issue.

[Licence: EUPL-1.2](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
