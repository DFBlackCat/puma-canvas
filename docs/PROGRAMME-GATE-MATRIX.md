# Standalone Canvas against the 38-package programme

Source: the exact authored backlog and definitive roadmap, 16 Dec 2026. Bench means bounded evidence, not package completion. Separate means another scoped workstream. No G0–G5 release gates are claimed. See PRODUCT-ACCEPTANCE.md for standalone proofs.

| Package | Scope | Disposition | Evidence or missing gate |
|---|---|---|---|
| PV-001 | Reconcile exact baselines and release evidence | Bench | Public alpha `9c000a8` and sealed Candidate 3 `a2aba75`; bench receipt `242b113`. Independent native qualification open. |
| PV-002 | Reproduce release quality without feature edits | Bench | Frozen `05af73d`: 68 unit tests and seven browser journeys. Native Windows Demo and rollback `b70a0577`; physical not run. |
| PV-003 | Complete P02B isolated demo corpus and protect P02A | Separate | OpenVAL P02A/B preservation/corpus; isolated Canvas fixtures provide no substitute. |
| PV-004 | Human task-based usability and product decision | External | Scripted visible-flow browser proof only; uncoached independent examiner tasks not run. |
| PV-005 | Freeze shared interfaces and operational boundaries | Partial | Read-only binding/pin checks `07f9e59`, `6bb3797`; `test_launch`. Shared schema and authority not frozen. |
| PV-006 | Unify OpenVAL shell and navigation | Separate | OpenVAL shell/navigation outside standalone branch. |
| PV-007 | Practitioner-first workspace vocabulary and hierarchy | Bench | First use `93970df`; Clear Canvas / Step Stack / Phone Lanes `140027c`; `cold_start_browser.py` and `clear_canvas_skin_browser.py`. |
| PV-008 | Incremental CI, packaging and maintenance contracts | Partial | `10608c0` with `test_launch`, `installer_refusals.ps1`, `install_switch_review.ps1`. Native offline install and fallback `b70a0577`; public distribution and CI not run. |
| PV-009 | Canonical events & source custody contract | Partial | `8733268`/ `0b9940e` for timestamp and export; `test_recorder_provenance`. Shared event custody not frozen. |
| PV-010 | Portable .pumax v1 and .pumatrace contract | Not qualified | `66a95ad` and `a1b7809`; `test_handoffs` / `test_package` demonstrate standalone formats only. .pumax/.pumatrace not qualified. |
| PV-011 | Dex compatible capability catalogue | Partial | Pinned catalogue exposed locally; Dex integration not proved. |
| PV-012 | Evidence-integrity assurance & gated candidate review | Partial | `ee6e390`/ `a1b7809`; `test_package` and missing linked result control. Independent scientific approval open. |
| PV-013 | Audit and freeze Verify assertion semantics | Separate | Verify assertion semantics belong to OpenVAL. |
| PV-014 | Deterministic match engine qualification | Gated | Match-engine authority/corpus are not part of scoped Canvas. |
| PV-015 | Read-only real parser adapter pilot | Gated | No qualified vendor corpus, parser interface or permissions acquired. |
| PV-016 | Regress axis-aware comparisons | Separate | Regress axis comparisons not touched. |
| PV-017 | First end-to-end scientific pilot and G2 | External | No independent lab scientific pilot or G2 approval. |
| PV-018 | KDL coexistence and manual capture boundary | Separate | KDL and Quest manual capture not within standalone branch. |
| PV-019 | Complete hybrid checkpoints and trace inspection | Bench | `2f69037`/ `ac0a8f8`; `recorder_reopen_browser.py`. Physical endurance untested. |
| PV-020 | Parameterised reusable blueprints and pre-flight | Partial | `66a95ad` / `07f9e59`; `test_handoffs`, `blueprint_book_browser.py`. Hardware runtime not qualified. |
| PV-021 | Bounded capture-to-StateGraph compiler pilot | Separate | Quest/StateGraph compiler outside branch. |
| PV-022 | Practitioner pilot, Library exchange and G3 | External | Book exchange tested locally; independent practitioner pilot and G3 outstanding. |
| PV-023 | Local multi-actor execution and causal ordering | Partial | `dbea230` and `5e5a320`; `practitioner_browser.py` and `test_trial_queue`. Exact synthetic role assignments and no dispatch; receiving-phone observation and physical causal time unproven. |
| PV-024 | Durable local campaign execution | Partial | `045602b` / `5e5a320`; seven `test_trial_queue` tests and 19 cold Chromium assertions. Durable offline Demo timing/recovery, no physical scheduler or Farm interoperability. |
| PV-025 | Seeded realistic scenario plans (sample, inspect, freeze) | Partial | `a1b7809` and `5e5a320`; `test_handoffs` and `test_trial_queue`. Explicit seeded rows frozen; autonomous generation deferred. |
| PV-026 | Commercial export profile qualification (opt-in) | External | No genuine commercial export qualification. |
| PV-027 | Training and competency exercise mode | Not built | Demo and guide are not training competency assessment. |
| PV-028 | macOS / iOS scoped qualification | External | No authorised native Mac/iOS tests. |
| PV-029 | Optional Appium Device Farm adapter | Deferred | No optional Device Farm adapter. |
| PV-030 | Beta candidate and independent pilots | External | No independent sites or beta release. |
| PV-031 | Static community catalogue and contribution governance | Deferred | No community launch or public catalogue contributions. |
| PV-032 | Notebook and portable research publication finish | Separate | Notebook publication belongs to OpenVAL. |
| PV-033 | Hardening, migration, performance and maintenance | Partial | `10608c0`; disposable PowerShell switch fixture and six `test_launch` checks. Real Windows Demo fallback `b70a0577`; physical endurance outstanding. |
| PV-034 | Property-based and metamorphic forensic tests | Partial | `66a95ad`, `ee6e390`, `5e5a320`; `test_handoffs`, `test_package`, `test_trial_queue`. No broad property campaign. |
| PV-035 | Advisory locator repair and bounded Quest AI | Deferred | No AI selector repair or Quest admission. |
| PV-036 | Passive state learning and canary artefact discovery | Deferred | No unseen app state learning. |
| PV-037 | Release candidate, maintainership and adoption assessment | External | Maintainer, independent acceptance and release approval absent. |
| PV-038 | Post-publication chaos / failure injection discovery | Deferred | Chaos is post-publication only. |
