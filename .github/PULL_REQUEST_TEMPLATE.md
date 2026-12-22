## Summary

<!-- Describe what changed and why. -->

## Scope

- [ ] This change belongs in `puma-canvas` (app-specific XPaths and `StateGraph` models belong upstream in `NetherlandsForensicInstitute/puma`).
- [ ] Experimental, gated, or unimplemented functionality is labelled accurately.

## Documentation

- [ ] `README.md`, `docs/feature-reference.md`, and affected topic guides are updated in this PR (per `AGENTS.md`).
- [ ] Affected screenshots under `docs/media/` are recaptured from Demo mode if UI layout or navigation changed.

## Checks

- [ ] All UI JavaScript files pass `node --check`.
- [ ] All Python files pass `py_compile`.
- [ ] Unit and documentation-integrity tests pass (`$env:PUMA_MAP_OFFLINE='1'; $env:PUMA_RUN_PHYSICAL_ACCEPTANCE='0'; python -m unittest discover -s tests -p "test_*.py"`).
- [ ] No handset serials, private LAN IPs, personal filesystem paths, internal document IDs, or secrets are included.
