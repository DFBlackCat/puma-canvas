# PUMA Canvas documentation

This index maps the documentation estate for PUMA Canvas `0.9.0-rc.7` by topic type. Each topic serves as the single source of truth for its subject.

## Getting started and user guides

| Document | Topic type | Contents |
| --- | --- | --- |
| [README](../README.md) | Overview | Complete product overview, capability inventory, platform matrix, screenshots, and architecture diagram |
| [Getting started](../GETTING_STARTED.md) | Task | Windows x64 prerequisites, installation, Demo mode, and first scenario run, review, and export |
| [User guide](../USER_GUIDE.md) | Task hub | Navigation across Home, Library, Build, Journal, and Device Manager, linking to deep topic guides |
| [Installation and configuration](installation-and-configuration.md) | Task and reference | Online and offline installation, all PowerShell scripts, `server.py` flags, ports, data directories, and all 25 environment variables |
| [Native Windows installation](CANVAS_NATIVE_INSTALL.md) | Task | Archive digest checks, `-ReviewOnly` dry run, air-gapped setup, side-by-side upgrades, and receipt-verified rollback |
| [macOS and physical iPhone setup](IOS_MACOS_SETUP.md) | Task and troubleshooting | Apple Silicon macOS prerequisites, `uv`-managed Python `3.12` (`pyexpat` caveat), side-by-side install, `devicectl`/`xctrace` discovery, Appium/WDA ports, version drift, and troubleshooting matrix |
| [Scenario authoring](scenario-authoring.md) | Task and concept | Build workspace (`Canvas`, `Step stack`, `Phone lanes`), Magic Variables, edge conditions, phone roles, location picker, file chains, and portable plans |
| [Execution and recovery](execution-and-recovery.md) | Task and concept | Execution modes, locking, persistent Appium, monitoring, interruption handling, Phase-1 recovery, manual checkpoints, and reading interrupted runs |
| [Device management](device-management.md) | Task and concept | Device Manager, persistent biographies, operational states, Reset Readiness, identity reconciliation, Appium pool, AVDs, and disposable synthetic provisioning |
| [PUMA Journal](journal.md) | Task and reference | Clean Sheet, Detailed, and Technical views, `WHERE` query language, Quick Record, Session Recorder, inline GTL viewer, dual clocks, and exports |
| [Library and Datasets & Packs](library.md) | Task and concept | Shelves, smart and custom collections, notes and tags, guided launch, Synthetic Studio presets, seeds, and user-supplied dataset imports |
| [Blueprint development](blueprint-development.md) | Task and reference | Strict JSON-subset YAML structure, all 12 built-in blueprints, conditional seeding, portability, `PUMABP1:` sharing, campaign contracts, and version diffs |

## Reference and troubleshooting

| Document | Topic type | Contents |
| --- | --- | --- |
| [Feature reference](feature-reference.md) | Reference | Complete capability inventory with status labels, CLI subcommands (`puma-canvas`, `synthetic_core`, `profile_preservation`), keyboard shortcuts, theme matrix, audio cues, and Settings tabs |
| [Application compatibility](application-compatibility.md) | Reference | Complete 23-application / 252-action register for NFI PUMA `7.1.0`, seven-state honesty matrix, nine diagnostic categories, runtime adapters, Integration Hub, and upstream tracking |
| [Troubleshooting](../TROUBLESHOOTING.md) | Troubleshooting | Symptom-based error index covering installation, startup, ADB/Appium, execution holds, locale and version drift, Journal, exports, and offline mode |
| [Known limitations](../KNOWN_LIMITATIONS.md) | Reference | Platform boundaries, upstream app quirks, experimental and gated paths, and remaining `0.9.0-rc.7` quirks |
| [Strict bench Windows eligibility](WINDOWS-NORMAL-ELIGIBILITY.md) | Reference | Optional strict reviewed Windows bench profile procedure, observation tools, and authenticated cleanup reconciliation boundary |

## Architecture, development, and governance

| Document | Topic type | Contents |
| --- | --- | --- |
| [Technical architecture](technical-architecture.md) | Concept and reference | Component and execution diagrams, Python module map (122 modules), frontend architecture (65 JS files), SQLite `v13` schema, HTTP API surface, ledger, provenance, and security boundaries |
| [Distributed execution ADR](DISTRIBUTED_EXECUTION_ADR.md) | Architecture and procedure | Experimental `canvas.remote-node/1` decision record (Option A versus B versus C), security boundaries, clock semantics, macOS acceptance procedure, and Acceptance Ladder status |
| [Development and contribution](development-and-contribution.md) | Task | Local development setup, test suites, archive packaging, receipt auditing, documentation checks, and upstream NFI PUMA boundary |
| [Contributing](../CONTRIBUTING.md) | Policy | Scope rules, asset and privacy hygiene, documentation requirement, and pull-request checks |
| [Release notes](release-notes.md) | Release | Current `0.9.0-rc.7` summary, tagged release history, release-stage rules, and schema migration notes |
| [macOS acceptance kit](macos-acceptance-kit.md) | Task | Guide for verifying, extracting, and running `Start.command` in `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.4.zip` |
| [Changelog](../CHANGELOG.md) | Release | Chronological version-by-version change record |
| [Roadmap](roadmap.md) | Planning | Distinct record of released, experimental, partial or gated, and unimplemented capabilities |
| [Security policy](../SECURITY.md) | Policy | Loopback trust model, containment safeguards, upstream `pumapy==7.1.0` advisory reachability, and private reporting |
| [Code of conduct](../CODE_OF_CONDUCT.md) | Policy | Expected behaviour and enforcement |
| [Third-party notices](../THIRD_PARTY_NOTICES.md) | Legal | `EUPL-1.2` licensing, Leaflet `1.9.4`, 24 `CC0-1.0` audio cues, original icons, 33 locked wheels, and IANA timezone data |
| [Repository agent guidance](../AGENTS.md) | Policy | Permanent documentation maintenance policy, technical writing rules, and verification commands |

## Operation KEYSTONE (`0.9.0-rc.7`)

| Document | Topic type | Contents |
| --- | --- | --- |
| [Execution policy matrix](keystone/EXECUTION_POLICY_MATRIX.md) | Specification | Authoritative numbered precedence rules, policy by `on_failure` by fallback edge matrix, launch paths, execution conditions, `BAS-L07(a)` escalation, and `CE1` to `CE19` closure table |
| [Dependency security report](keystone/DEPENDENCY_SECURITY_REPORT.md) | Security audit | Live `2027-01-01T16:29:21Z` OSV and PyPI audit, `pip-audit` availability disclosure, WIN/DAR wheel parity, `pumapy==7.1.0` advisories including `pillow==13.0.0`, CycloneDX 1.5 SBOM licence gap, and full 33-package register |
| [Performance and correctness](keystone/PERFORMANCE_CORRECTNESS.md) | Engineering audit | Full 19-cache inventory, baseline `6459b10` cold/warm benchmarks with honest root-cause attribution, cache hazard audit, and Wave 2 fixes |
| [Residual risk register](keystone/RESIDUAL_RISK_REGISTER.md) | Governance | Consolidated BASTION (`BAS-L01` to `BAS-L07`), KEYSTONE (`CE1` to `CE19`, cache defects), and deployment findings (`F-01` to `F-07`) with `CLOSED` versus `DEFERRED` rationale |
| [Physical acceptance pack](keystone/PHYSICAL_ACCEPTANCE_PACK.md) | Task | Practical Tier 1 to Tier 4 lab runbook linking four schema-validated JSON scenarios under `docs/keystone/acceptance_scenarios/`, preflight checks, pass/fail criteria, evidence retention, and rollback |
| [Final independent review](keystone/FINAL_INDEPENDENT_REVIEW.md) | Assurance | Zero-authoring adversarial review of Operation KEYSTONE fixes, executable probes, `KEY-M01` and `KEY-L01` to `KEY-L06`, and closure record |
| [Final release assurance](keystone/FINAL_RELEASE_ASSURANCE.md) | Assurance | Consolidated `0.9.0-rc.7` assurance report with five separate readiness verdicts, final regression evidence, and release identity |

## Operation INTERVENTION (`0.9.0-rc.7`)

| Document | Topic type | Contents |
| --- | --- | --- |
| [INTERVENTION design and audit](intervention/INTERVENTION_DESIGN_AND_AUDIT.md) | Design and audit | Honest baseline discovery, requirement-by-requirement audit matrix, state-machine and HTTP API contract, seven-principle HCI design rationale, and Gate J hardware boundary |
| [PARITY and INTERVENTION reconciliation](intervention/PARITY_AND_INTERVENTION_RECONCILIATION.md) | Reconciliation | Full reconciliation of `OPERATION_PARITY.md` Sections 1 through 5 and Operation INTERVENTION against RC7 code and tests, practitioner parity boundary table, and Foundation Gates A through J status |

## Operation CLARITY (`0.9.0-rc.6`)

| Document | Topic type | Contents |
| --- | --- | --- |
| [CLARITY design and audit](clarity/CLARITY_DESIGN_AND_AUDIT.md) | Design and audit | HCI design rationale, Worker A/B/C change summary, multi-viewport and zoom verification matrix, and Priority 10 integration audit for INTERVENTION, OBSERVER, and PARITY |

## Operation PARITY (`0.9.0-rc.5`)

| Document | Topic type | Contents |
| --- | --- | --- |
| [Practitioner parity summary](parity/PRACTITIONER_PARITY_SUMMARY.md) | Reference | Single-page answer to what a practitioner can do in native `pumapy==7.1.0` that remains outside Canvas |
| [Physical acceptance card](parity/PHYSICAL_ACCEPTANCE_CARD.md) | Task | Risk-ranked Gate J physical acceptance card for dedicated Apple Silicon Mac, iPhone, and Android test devices |
| [Upstream `pumapy` gap register](parity/PUMAPY_GAP_REGISTER.md) | Analysis | Pre-fix gap audit across all 94 Python files (`578` raw operations, `207` eligible, `47` pre-fix gaps) |
| [Upstream release delta](parity/UPSTREAM_RELEASE_DELTA.md) | Governance | Verified offline pinning record for `pumapy==7.1.0` and non-upstream local clone separation |
| [Parity API inventory](parity/PUMAPY_API_INVENTORY.json) | Data | Machine-readable operation inventory showing `207/207` eligible operations covered |
| [Parity parameter matrix](parity/PUMAPY_PARAMETER_MATRIX.csv) | Data | Per-parameter validation and traceability matrix (`921` rows) |
| [Parity workflow matrix](parity/PUMAPY_WORKFLOW_MATRIX.csv) | Data | Pre-fix `cb0be0c` baseline snapshot of multi-step stateful workflows and cleanup requirements (`17` rows; post-fix coverage is in `PUMAPY_API_INVENTORY.json`) |

## Operation OBSERVER

| Document | Topic type | Contents |
| --- | --- | --- |
| [Operation OBSERVER architecture and review](observer/OBSERVER_ARCHITECTURE_AND_REVIEW.md) | Architecture and review | Executive decision, baseline empirical proof on `3e24fd0e358b`, append-only schema and ledger, six-status taxonomy, attribution table, upstream assessment, rollback, and platform readiness |
| [Operation OBSERVER physical run card](observer/OBSERVER_PHYSICAL_RUN_CARD.md) | Task | Matched physical Android and iOS operator checklist for Acceptance Case 12 |
| [Operation OBSERVER acceptance evidence](observer/OBSERVER_ACCEPTANCE_EVIDENCE.md) | Evidence | Acceptance Matrix 01 through 12 ledger covering unit tests, HTTP checks, controlled browser doubles, screenshots, and pending physical hardware gate |
| [Operation OBSERVER independent review](observer/OBSERVER_INDEPENDENT_REVIEW.md) | Assurance | Zero-authoring adversarial review, findings `OBS-M1` through `OBS-M4` and `OBS-L1` through `OBS-L6`, and post-remediation closure addendum |

## Version drift remediation (`0.9.0-rc.4`)

| Document | Topic type | Contents |
| --- | --- | --- |
| [Drift root-cause report](drift/DRIFT_ROOT_CAUSE_REPORT.md) | Analysis | Five-link RC3 causal chain, unmodified-RC3 reproduction, and `canvas.version-decision/1` remediation summary |
| [Drift Mac run card](drift/DRIFT_MAC_RUN_CARD.md) | Task | Short physical Apple Silicon Mac acceptance procedure using `Start-Canvas-Mac.command` and `scripts/mac_launch_rc4.sh` |
| [Drift test evidence index](drift/DRIFT_TEST_EVIDENCE_INDEX.md) | Evidence | Controlled reproduction, unit, browser end-to-end, screenshot, and packaging verification records |
| [Drift gate decision](drift/DRIFT_GATE_DECISION.md) | Governance | Preserved Foundation Gates A to J crosswalk and readiness decision for controlled physical testing |
| [Drift independent review](drift/DRIFT_INDEPENDENT_REVIEW.md) | Assurance | Wave 6 independent assurance review (Gate I), negative-control verdicts, findings, and remediation verification |

## macOS and iOS bridge sweep (`0.9.0-rc.3`)

| Document | Topic type | Contents |
| --- | --- | --- |
| [macOS and iOS compatibility sweep](bridge/MAC_IOS_SWEEP.md) | Reference | Full sweep findings, denominator reconciliation (`102` declared versus `94` `@action`), Sweep Leads 1 to 6, and upstream caveats |
| [iOS action matrix](bridge/IOS_ACTION_MATRIX.csv) | Data | Mechanical per-action audit across all 94 decorated iOS `@action` methods |
| [Bridge issue register](bridge/BRIDGE_ISSUE_REGISTER.md) | Tracking | Defects `BR-01` to `BR-09`, 17 remediated matrix defect groups, cross-module fixes, and residual risks |
| [Mac on-site run card](bridge/MAC_ONSITE_RUN_CARD.md) | Task | Phone-readable physical Apple Silicon Mac acceptance procedure using `Start-Canvas-Mac.command` |
| [Bridge gate decision](bridge/BRIDGE_GATE_DECISION.md) | Governance | FOUNDATION Gates A to J crosswalk with reassessed Gate C and four separate readiness decisions |
| [Bridge test evidence index](bridge/BRIDGE_TEST_EVIDENCE_INDEX.md) | Evidence | Baseline results, unmodified RC2 failing trace, operator observations, and automated suite outputs |
| [Bridge independent review](bridge/BRIDGE_INDEPENDENT_REVIEW.md) | Assurance | Wave 4 independent review, negative-control verdicts, findings, and four separate readiness decisions |

## Preserved research notes and upstream artefacts

The following files remain at fixed paths referenced by the installer and receipt checker:

- [`docs/puma_app_capabilities.json`](puma_app_capabilities.json): Machine-readable capability register generated from pinned NFI PUMA `7.1.0`.
- [`docs/research_notes/android_brightness_gamma_mapping.md`](research_notes/android_brightness_gamma_mapping.md): Technical note on Android 15 raw `screen_brightness` integers (`0 to 255`) versus Settings slider percentage gamma mapping.
- [`docs/upstream_contributions/UPSTREAM_CONTRIBUTION_CANDIDATES.md`](upstream_contributions/UPSTREAM_CONTRIBUTION_CANDIDATES.md): Candidate upstream findings against NFI PUMA `7.1.0`.
- [`docs/upstream_contributions/nfi_puma_android15_settings_search_bar.patch`](upstream_contributions/nfi_puma_android15_settings_search_bar.patch): Minimal patch candidate for Android 15 Settings search bar selector.
- [`docs/upstream_contributions/nfi_puma_snapchat_send_to_case.patch`](upstream_contributions/nfi_puma_snapchat_send_to_case.patch): Minimal patch candidate for Snapchat `Send To` case sensitivity.
