# Upstream release delta and pinning status

Audit date: 31 December 2026
Canvas baseline commit: `cb0be0c1a1bc09d79a8c272966c8bd0ffa078b1a`

This note records strictly what was verified offline against the pinned upstream `NetherlandsForensicInstitute/puma` checkout and the installed `pumapy` package in the development environment. No network fetches were performed against GitHub or PyPI, and no unverified upstream release notes are inferred.

## Verified pinned release facts

| Attribute | Verified value | Verification method |
| --- | --- | --- |
| Upstream repository | `https://github.com/NetherlandsForensicInstitute/puma` | Read-only Git metadata and `docs/puma_app_capabilities.json` |
| Pinned commit | `2692ddc896c624d12ea8f8c877948992375cb877` | `git rev-parse HEAD` (PR #349 merge) |
| Pinned Git tag | `7.1.0` | `git tag --sort=-creatordate` |
| `puma/version.py` | `version = "7.1.0"` | Abstract syntax tree read |
| Installed package metadata | `pumapy==7.1.0` | `importlib.metadata.version("pumapy")` |
| Package Python file count | 94 `.py` files | Recursive scan excluding `__pycache__` |
| Deterministic `.py` tree SHA-256 | `0c16bc1ae2f8b8b2c416cc69df705e4fc443f42f451c529c4c0686a85668105c` | Sorted relative path plus file SHA-256 digest |
| Installed versus staged parity | 94 of 94 identical, zero mismatches | Byte-for-byte SHA-256 comparison |
| Live signature verification | 545 checks, zero mismatches | Side-effect-free `inspect.signature()` on imported `pumapy==7.1.0` |

## Separate local research clone delta (non-upstream)

A separate local research clone outside the clean pinned staging root sits at local commit `f58b877596130d4ddd2e66e122cd119944263c87` (dated 24 November 2026), one commit ahead of `2692ddc896c624d12ea8f8c877948992375cb877`.

Read-only inspection (`git diff --stat 2692ddc896c624d12ea8f8c877948992375cb877..f58b877596130d4ddd2e66e122cd119944263c87`) confirms that commit is a local integration commit, not an official upstream NFI release tag:

- Adds `puma/apps/android/files_by_google/` (`README.md`, `__init__.py`, `files_by_google.py`, `xpaths.py`) plus unit and script tests (10 files changed, 1,269 insertions, one deletion).
- Updates `README.md` and `RELEASE_NOTES` with a local `Version 7.2.0` entry for Files by Google.
- Bumps `puma/version.py` locally from `"7.1.0"` to `"7.2.0"`.

That local commit is excluded from the `pumapy==7.1.0` parity audit so the denominator reflects only the pinned official NFI commit `2692ddc896c624d12ea8f8c877948992375cb877`.

## Unverified upstream releases beyond `7.1.0`

| Check item | Status | Action required before pin upgrade |
| --- | --- | --- |
| Official GitHub releases or tags after `7.1.0` | Not checked offline | Query `NetherlandsForensicInstitute/puma` tags/releases online in an authorised upgrade step |
| PyPI `pumapy` versions after `7.1.0` | Not checked offline | Verify published wheels, checksums, and changelog online before changing any pin |
| Impact of any newer upstream commit on `docs/puma_app_capabilities.json` | Not applicable while pinned to `7.1.0` | Re-run `scripts/generate_pumapy_parity_audit.py --write --check` immediately after any pin bump |

## Governance note

Do not modify pinned `puma/` files inside Canvas commits or pull requests. Keep compatibility patches in `docs/upstream_contributions/` and non-invasive runtime overrides in `puma_canvas/compatibility/adapters.py`. Do not conflate local research-clone version strings with official upstream NFI releases.
