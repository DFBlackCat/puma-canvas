# Contributing to PUMA Canvas

**PUMA Canvas** is an independent open-source companion workbench for the Netherlands Forensic Institute's [PUMA framework](https://github.com/NetherlandsForensicInstitute/puma). It is not an official NFI product or validation service.

> **Note:** PUMA Canvas (`0.1.0-alpha.1+candidate.3`) is licensed under [`EUPL-1.2`](LICENSE) for compatibility with NFI PUMA. Schemas and interfaces may change in subsequent alpha releases.

---

## 1. Scope boundaries

Keep changes aligned with the project's architectural boundary:

- **Belongs in PUMA Canvas:** Visual workflow authoring, blueprints, Magic Variables, execution overlays, practitioner review controls, execution history, session recording, and evidence exports.
- **Belongs upstream in `NetherlandsForensicInstitute/puma`:** Android or iOS application `StateGraph` models, UI selectors, and upstream action implementations. Do not mutate a pinned `pumapy 7.1.0` checkout inside Canvas patches.

---

## 2. Asset, privacy, and sanitisation rules

1. **Third-party artwork and exclusions:** The `33` existing third-party application and platform icons in `ui/assets/app-icons/` (alongside locally drawn `android_settings.png`) are explicitly excluded from the Canvas `EUPL-1.2` licence grant and carry unresolved redistribution rights (documented in [Third-party notices](THIRD_PARTY_NOTICES.md) and [`ui/assets/app-icons/NOTICE.md`](ui/assets/app-icons/NOTICE.md)). Do not add new trademarked publisher artwork without recording rights-holder provenance and an explicit licence exclusion. Built-in monogram badges cover unmapped applications automatically.
2. **No forensic evidence, PII, or local paths:** Never commit handset serials (`adb devices`), LAN IP addresses (`192.168.x.x`), personal filesystem paths, real accounts, case references, or captured handset screenshots. Use `[SIMULATION]` fixtures and RFC 5737 addresses (`192.0.2.x`).
3. **Licensed dependencies and media:** Every bundled library or media asset must include a verified OSI-approved or `CC0-1.0` notice in [Third-party notices](THIRD_PARTY_NOTICES.md).

---

## 3. Verification before submitting changes

For a source build, see `tests/README.md` for the reproducible candidate checks. Run syntax compilation, verify **Demonstration mode**, and verify clean recipient archive assembly locally before submitting a pull request:

```powershell
python -m py_compile (Get-ChildItem -Filter '*.py' -Name)
powershell -NoProfile -File .\Start-PUMA-Canvas-Demo.ps1
powershell -NoProfile -File .\New-PUMA-Canvas-NativeArchive.ps1 -Commit HEAD -OutputArchive .\test-recipient.zip
```

If you are working from a development checkout that includes the regression suite, run offline verification in isolated temporary directories (`PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, `PUMA_MAP_OFFLINE=1`) with `PUMA_RESEARCH_ROOT` pointed at a clean NFI PUMA `7.1.0` installation:

```powershell
python -m unittest discover -s tests -p "test_*.py"
```

Always preserve the strict separation between **runner return**, **observed outcome**, **practitioner confirmation**, and **independent verification**. Exit code `0` indicates only reported successful runner completion, not proof of successful device activity.
