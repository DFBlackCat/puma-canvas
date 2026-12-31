# macOS operator run card (`0.9.0-rc.4`)

Use this short run card on the physical Apple Silicon Mac to execute `DR-10` (Safari followed by independent Apple Maps checks).

**Estimated duration:** 20 to 30 minutes (unmeasured operator estimate).

**Important:** Do **not** run `git pull`. Branch `feat/drift-0.9.0-rc4` is an unpublished local branch. Transfer the built archive instead.

## 1. Prerequisites

- Apple Silicon Mac with Xcode installed and selected (`xcode-select -p`), plus Command Line Tools.
- Dedicated test iPhone (`DFU Phone 6` or authorised replacement), unlocked, trusted on this Mac, connected over a direct Universal Serial Bus (USB) data cable.
- Developer Mode and UI Automation turned on; no personal accounts or case data on the handset.
- Appium with the `xcuitest` driver available at `http://127.0.0.1:4723` (start with `appium --port 4723` in a separate Terminal tab when ready).
- Valid Apple Development WebDriverAgent (WDA) signing configured if starting cold. WDA starts on demand on a per-Unique Device Identifier (UDID) port (`8200–8999`).
- Do not disable Gatekeeper, System Integrity Protection, Developer Mode, or Transport Layer Security (TLS). Do not set `SYSTEM_VERSION_COMPAT`.

## 2. Transfer and verify archive (no `git pull`)

Copy these three files to `~/puma-rc4` using AirDrop, USB drive, or local copy:

- `PUMA-Canvas-0.9.0-rc.4-Source-<commit>.zip`
- `PUMA-Canvas-0.9.0-rc.4-Source-<commit>.zip.manifest.json`
- `PUMA-Canvas-0.9.0-rc.4-Source-<commit>.zip.sha256`

Keep the standalone five-stage acceptance kit (`PUMA-Canvas-Mac-Acceptance-*.zip`) separate; it omits `server.py`, `ui/`, and `docs/puma_app_capabilities.json` and is not the Release Candidate (RC) 4 Canvas User Interface (UI).

In Terminal, verify the Secure Hash Algorithm 256-bit (SHA-256) checksum and extract into `~/canvas-rc4` using `ditto -x -k` so POSIX executable bits remain intact:

```sh
cd ~/puma-rc4
shasum -a 256 -c PUMA-Canvas-0.9.0-rc.4-Source-<commit>.zip.sha256
ditto -x -k PUMA-Canvas-0.9.0-rc.4-Source-<commit>.zip ~/canvas-rc4
```

Confirm the digest matches `archive_sha256` inside the `.manifest.json` file. Do **not** overwrite `~/canvas-rc2`, `~/canvas-rc3`, or pinned `puma/`.

## 3. Preflight check and Python path proof

Run the RC4 launcher in read-only check mode, reusing your existing `~/canvas-rc2` virtual environment and pinned `puma/` checkout:

```sh
cd ~/canvas-rc4
bash scripts/mac_launch_rc4.sh --check-only --research-root ~/canvas-rc2
```

Confirm all five output lines before launching:

- `Canvas VERSION: 0.9.0-rc.4`.
- Healthy Python interpreter reports `pumapy 7.1.0 OK`.
- `puma_canvas.__file__` resolves **inside `~/canvas-rc4`** (for example `~/canvas-rc4/puma_canvas/__init__.py`), **not** inside `~/canvas-rc2` or `~/canvas-rc3`.
- Upstream `puma/` commit equals `2692ddc896c624d12ea8f8c877948992375cb877`.
- Zero `[BLOCK]` lines appear.

## 4. Launch with isolated RC4 data

Start Canvas with a fresh isolated profile at `~/canvas-rc4-data`:

```sh
cd ~/canvas-rc4
bash scripts/mac_launch_rc4.sh --research-root ~/canvas-rc2 --data-dir ~/canvas-rc4-data
```

Do **not** point `--data-dir` at `~/canvas-rc2-data` or `~/canvas-rc3-data`. Stop any running RC2 or RC3 server before copying an older profile into an empty `~/canvas-rc4-data` with `--import-rc3-data` or `--import-rc2-data`; the helper leaves the source intact and purges saved `local_version_exceptions`.

## 5. Safari test (`https://example.com` or unique reachable URL)

1. Open **Phones** and select **Find connected phones**. Confirm `DFU Phone 6` shows `Connected · USB`.
2. Build or open a Safari `Visit URL in new tab` plan targeting `https://example.com` (or one unique reachable test URL).
3. Select **Run**.
4. Confirm **Version mismatch review** appears **before** Appium launches and displays:
   - `Safari` and `DFU Phone 6`.
   - `OS-derived` badge.
   - `Pinned 26.2 vs observed 26.6.1`.
   - Exact provenance line: `iOS 26.6.1 reported for Safari (OS-derived; Safari is bundled with iOS)`.
   - Approval radio options: **Run once** and **Remember for this configuration**.
5. First verify **Cancel** stops with zero phone activity.
6. Select **Run** again, select **Run once**, and select **Start run** (tick the dedicated test-phone confirmation checkbox if shown).
7. Watch the iPhone screen and handle any manual trust or Safari onboarding popover yourself; record the interaction.
8. Open the suite switcher > **Journal** and select the completed Safari row. Confirm:
   - `Exploratory · once` badge appears.
   - Version decision shows `Pinned 26.2 vs observed 26.6.1` and `OS-derived`.
   - Linked parent run ID appears if launched from **Review mismatch**.
   - `android_release` is blank in exported records.

## 6. Independent Apple Maps test

Run Apple Maps separately from Safari so each result is recorded independently:

1. Create or open a plan with `ios_apple_maps.search_place` (`search_string`: `Enderby`).
2. Select **Run**, review `iOS 26.6.1 reported for Apple Maps (OS-derived; Apple Maps is bundled with iOS)` versus pinned `26.2`, select **Run once**, and confirm on the phone that `Enderby` search results open.
3. Separately run `ios_apple_maps.get_directions` (`search_string`: `Warwick`, `transport_type`: `CAR`).
4. Confirm on the phone whether `Warwick` route preview opens.
   - **Do not** start turn-by-turn navigation.
   - **Do not** assume `Enderby` is the route origin. Upstream `AppleMaps.get_directions` uses the iPhone's **current device location** unless specified inside the app.
5. Check each action independently in **Journal** (`Exploratory · once`, `android_release` blank) and export Comma-Separated Values (CSV) and JavaScript Object Notation for Linked Data (JSON-LD) bundles without Team IDs or personal identifiers.

## 7. Safe stops

Stop immediately (select **Stop** or press `Ctrl+C` in Terminal) if:

- Any trust dialogue, passcode prompt, Developer Mode prompt, location prompt, or Apple Account sign-in appears.
- WebDriverAgent signing fails with a provisioning or Team ID error (scrub any Team ID before sharing error text).
- Any step reports `uncertain_outcome` or hangs without progress (do not blind-retry).

## 8. Evidence to capture (scrubbed only)

Record without raw UDIDs, Team IDs, hostnames, accounts, or personal filesystem paths:

- Sanitised output of `bash scripts/mac_launch_rc4.sh --check-only --research-root ~/canvas-rc2`.
- Canvas `VERSION`, archive SHA-256, pinned `puma/` commit, macOS version, Xcode version, iOS version, Appium version, and `xcuitest` driver version.
- Pass or fail outcome and timestamp for:
  - Preflight **Cancel** check (zero phone dispatch).
  - Safari `visit_url_new_tab` (**Run once**).
  - Apple Maps `search_place` (`Enderby`).
  - Apple Maps `get_directions` (`Warwick`, `CAR`; route origin noted).
- Confirmation of `Exploratory · once` badge, `OS-derived` provenance label, blank `android_release`, and sanitised CSV and JSON-LD SHA-256 digests.

## 9. Rollback to RC3 or RC2

Stop the RC4 server (`Ctrl+C` in Terminal). Your older data directories remain untouched:

- Rollback to RC3: launch your existing RC3 checkout with `--data-dir ~/canvas-rc3-data`.
- Rollback to RC2: launch your existing RC2 checkout with `--data-dir ~/canvas-rc2-data`.
