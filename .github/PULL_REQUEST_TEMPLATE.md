## Summary

<!-- What changed and why? -->

## Scope

- [ ] This change belongs in `puma-canvas` (app-specific XPaths and StateGraphs belong upstream in `NetherlandsForensicInstitute/puma`).

## Checks

- [ ] All UI JavaScript files pass `node --check`.
- [ ] All Python files pass `py_compile`.
- [ ] Unit tests pass (`$env:PUMA_MAP_OFFLINE='1'; $env:PUMA_RUN_PHYSICAL_ACCEPTANCE='0'; python -m unittest discover -s tests -p "test_*.py"`).
- [ ] No handset serials, private LAN IPs, personal filesystem paths, or secrets included.
