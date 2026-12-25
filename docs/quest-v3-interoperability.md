# PUMA Canvas — PUMA Quest v3 Interoperability Contracts

PUMA Canvas interoperates directly with **PUMA Quest v3** without modifying Quest's repository or inventing a second incompatible ground-truth schema.

## Supported Quest v3 Schemas & Explicit Negotiation

`puma_canvas/interop/quest_v3.py` (`negotiate_compatibility()`) negotiates explicit major/minor compatibility across:

| Schema | Supported Major / Minor | Interop Behaviour |
|---|---|---|
| `hybrid-gt-v1` | `1.0` – `1.1` | OpenVAL-compatible hybrid ground-truth manifest with canonical `content_sha256` verification. |
| `quest-bridge-v2` | `2.0` | Offline desktop bridge envelope compatibility. |
| `quest-candidate-action-v02` | `0.2` | Codegen candidate action dossier & strict projection import (`physical_acceptance_claimed=False`). |
| `quest-replay-plan-v1` | `1.0` | Verified replay plan import with `source_recording_sha256` validation. |
| `known-data-logger` | `4.0` | KDL export manifest and unbroken `hash_chain` verification (`first_break_seq is None`). |
| `puma-blueprint-v1` | `1.0` | Bidirectional `PUMABP1:` compressed portable blueprint exchange. |

Major version mismatches fail closed (`compatible: false`). Newer minor extension fields are preserved cleanly with explicit negotiation warnings.

## Nine Covered Interoperability Surfaces

1. **Quest-generated datasets** (`parse_quest_dataset_manifest`) — path confinement + per-file & bundle SHA-256 verification.
2. **Synthetic personas** (`normalize_synthetic_persona`) — secret-rejection guard + explicit `is_synthetic=True`.
3. **Signed execution receipts** (`verify_signed_execution_receipt`) — canonical SHA-256 digest, HMAC-SHA256 verification, and KDL hash-chain continuity.
4. **Codegen candidate actions** (`import_codegen_candidate_action`) — `quest-candidate-action-v02` & `quest-replay-plan-v1`.
5. **Portable blueprints** (`exchange_portable_blueprint`) — `PUMABP1:` roundtrip with secret scanning.
6. **Device metadata** (`normalize_quest_device_metadata`) — `deviceIdentity` + `clock` offset alignment.
7. **Research missions** (`normalize_research_mission`) — `quest_meta.json` objective & `capture_gaps` preservation.
8. **Hybrid ground truth manifests** (`build_hybrid_gt_manifest`, `parse_hybrid_gt_manifest`) — exact `hybrid-gt-v1` schema.
9. **Observed outcomes** (`map_observed_outcomes`) — maps Quest outcomes onto Canvas epistemic states without fabricating independent artefact proof.

Automated verification: `tests/test_quest_v3_interop.py`.
