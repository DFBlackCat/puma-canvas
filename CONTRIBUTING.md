# Contributing to PUMA Canvas

Thank you for your interest in **PUMA Canvas**. Canvas is an **independent companion workspace** to the Netherlands Forensic Institute's [PUMA framework](https://github.com/NetherlandsForensicInstitute/puma), not an official NFI product or validation service.

> **Experimental Alpha (`0.1.0-alpha.0`):** Licensed under [`EUPL-1.2`](LICENSE) for compatibility with NFI PUMA. Schemas and interfaces remain subject to change in subsequent alpha releases.

---

## Scope Boundaries

- **Canvas vs Upstream NFI PUMA:**
  - Changes to visual workflow authoring, blueprints, Magic Variables, execution overlays, practitioner review controls, execution history, session recording, and exports belong in PUMA Canvas.
  - Changes to Android/iOS application `StateGraph` models, selectors, or upstream action implementations belong upstream in `NetherlandsForensicInstitute/puma`. Do not silently mutate a pinned `pumapy 7.1.0` checkout inside Canvas patches.

---

## Asset, Privacy & Sanitisation Rules

1. **Third-Party Artwork & Exclusions:** Existing third-party application icons in `ui/assets/app-icons/` are explicitly excluded from the Canvas `EUPL-1.2` licence grant with unresolved redistribution rights documented in `THIRD_PARTY_NOTICES.md` and `ui/assets/app-icons/NOTICE.md`. Do not add new trademarked publisher artwork without recording rights-holder provenance and explicit licence exclusion; built-in monogram badges cover unmapped apps automatically.
2. **No Forensic Evidence, PII, or Local Paths:** Never commit live handset serials (`adb devices`), LAN IP addresses (`192.168.x.x`), personal local filesystem paths, real accounts, police/case references, or captured handset screenshots. Use `[SIMULATION]` fixtures and RFC 5737 addresses (`192.0.2.x`).
3. **Licensed Dependencies & Media:** Any bundled asset or library must carry a verified OSI or `CC0-1.0` notice recorded in `THIRD_PARTY_NOTICES.md`.

---

## Verification Before Submitting Changes

Verify syntax, isolated Demonstration mode, and clean archive assembly locally before opening changes:

```powershell
python -m py_compile (Get-ChildItem -Filter '*.py' -Name)
powershell -NoProfile -ExecutionPolicy Bypass -File .\Start-PUMA-Canvas-Demo.ps1
```

If working from the full development checkout containing regression suites, run offline verification in isolated temporary directories (`PUMA_RUN_PHYSICAL_ACCEPTANCE=0`, `PUMA_MAP_OFFLINE=1`) pointing `PUMA_RESEARCH_ROOT` at a clean NFI PUMA `7.1.0` installation (`python -m unittest discover -s . -p "test_*.py"`).

Maintain the strict separation between **execution returned**, **observed outcome**, **practitioner confirmation**, and **independent verification** — never promote exit code `0` alone into verified device behaviour.
