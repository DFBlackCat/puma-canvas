# macOS on-site run card (`0.9.0-rc.3`)

Use this short run card on the physical Apple Silicon Mac session to close `BR-05` (Safari) and `BR-06` (Apple Maps).

**Estimated session duration:** 25 to 40 minutes (unmeasured operator estimate).

**Important:** Do **not** run `git pull`. Branch `feat/bridge-0.9.0-rc3` is an unpublished local branch; transfer the built archive instead.

## 1. Prerequisites before starting

- Apple Silicon Mac with Xcode installed and selected (`xcode-select -p`), plus Command Line Tools.
- Dedicated test iPhone (`DFU Phone 6` or authorised replacement), unlocked, trusted on this Mac, connected over a direct USB data cable.
- Developer Mode and UI Automation turned on; no personal accounts or case data on the handset.
- Appium with the `xcuitest` driver available at `http://127.0.0.1:4723` (start in a separate Terminal tab with `appium --port 4723` when ready).
- Valid Apple Development WebDriverAgent (WDA) signing configured if running a cold start. WDA launches on demand on a per-UDID port (`8200–8999`); it does **not** listen before a session starts.
- Do not disable Gatekeeper, System Integrity Protection, Developer Mode, or Transport Layer Security (TLS). Do not set `SYSTEM_VERSION_COMPAT`.

## 2. Transfer and verify (no `git pull`)

Copy the release artefacts via AirDrop, USB drive, or local file copy into a clean workspace folder (for example, `~/puma-rc3`):

- **To launch the full Canvas UI checkout (`Start-Canvas-Mac.command`):** copy `PUMA-Canvas-0.9.0-rc.3-Source-<commit>.zip` and its `.manifest.json`.
- **To run the standalone five-stage acceptance kit (`Start.command`):** copy `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.3.zip` and `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.3.zip.sha256` (this kit unpacks to `PUMA-Canvas-Mac-Acceptance-0.9.0-rc.3/` and intentionally omits `server.py`, `ui/`, and `docs/puma_app_capabilities.json`).

Verify checksums and extract while preserving POSIX executable bits:

```sh
cd ~/puma-rc3
# Full Canvas UI checkout (contains Start-Canvas-Mac.command, server.py, ui/)
shasum -a 256 PUMA-Canvas-0.9.0-rc.3-Source-<commit>.zip
ditto -x -k PUMA-Canvas-0.9.0-rc.3-Source-<commit>.zip ./canvas-rc3

# Optional standalone five-stage acceptance kit (unpacks to PUMA-Canvas-Mac-Acceptance-0.9.0-rc.3/)
shasum -a 256 -c PUMA-Canvas-Mac-Acceptance-0.9.0-rc.3.zip.sha256
ditto -x -k PUMA-Canvas-Mac-Acceptance-0.9.0-rc.3.zip .
```

Confirm the source archive SHA-256 matches `archive_sha256` inside `.manifest.json`. Do not overwrite the RC2 checkout or `puma/`.

## 3. Preflight check (read-only)

Run the single launcher helper from the extracted full Canvas UI checkout (`~/puma-rc3/canvas-rc3`) in check-only mode first:

```sh
cd ~/puma-rc3/canvas-rc3
bash scripts/mac_launch_rc3.sh --check-only --research-root ~/canvas-rc2
```

(Replace `~/canvas-rc2` with the folder containing your existing pinned `puma/` checkout if stored elsewhere.)

Confirm:

- `VERSION` prints `0.9.0-rc.3`.
- A healthy managed Python virtual environment passes `plistlib` and `pumapy 7.1.0` checks (do not rely on a broken Homebrew `PATH` Python).
- Upstream `puma/` matches commit `2692ddc896c624d12ea8f8c877948992375cb877`.
- Zero `[BLOCK]` lines remain before launching.

## 4. Launch RC3 with an isolated data profile

Start Canvas using **one** launcher:

- **Finder:** double-click `Start-Canvas-Mac.command` (if Gatekeeper blocks it, right-click and select Open, or select Open Anyway in System Settings > Privacy & Security).
- **Terminal:** run `./Start-Canvas-Mac.command`.

Profile isolation rules:

- Default profile path: `../canvas-rc3-data` (separate from `../canvas-rc2-data`).
- Optional one-time read-only copy from RC2 into an **empty** RC3 data directory:

```sh
./Start-Canvas-Mac.command --import-rc2-data ../canvas-rc2-data
```

Never point `--data-dir` at `../canvas-rc2-data`.

## 5. Step sequence for `BR-05` and `BR-06`

1. **Discover phone:** In Canvas, open **Phones** and select **Find connected phones**.
2. **Verify reconciliation:** Confirm `DFU Phone 6` transitions from `Offline` (`Never connected` if newly registered) to `Connected` with `USB` transport. Confirm no duplicate handset row appears.
3. **Consent and Appium check:** Select **Run** on the saved plan. Confirm the modal does **not** display `"iOS requires a macOS host"`. Confirm the Appium URL (`http://127.0.0.1:4723`) and target phone UDID match the dedicated handset. Select the dedicated test-device pledge checkbox if shown.
4. **`BR-05` Safari test:** Run `ios_safari.visit_url_new_tab` with URL `https://example.com`. Dismiss any first-run Safari onboarding popover manually if prompted and record that interaction. Wait for completion and inspect the captured screenshot or device screen.
5. **`BR-06` Apple Maps test:** Run:
   - `S1 Search place`: `ios_apple_maps.search_place` with `search_string` set to `Enderby`.
   - `S2 Get directions`: `ios_apple_maps.get_directions` with `search_string` set to `Warwick` and `transport_type` set to `CAR`.
   - **Expected origin note:** Upstream `AppleMaps.get_directions` routes from the iPhone's **current device location**, not from the `Enderby` pin opened by `S1`. Verify whether `Warwick` directions open cleanly from current location.
6. **Version-drift handling (`26.6.1` vs `26.2`):** Bundled Apple apps report the device OS version (for example `26.6.1`) through upstream `IOSPumaDriver.get_app_version()`, while Canvas pins `26.2`. If the Quick Run modal displays a version-drift warning, verify both versions, select the explicit exploratory run-anyway checkbox only for that single test, and keep the evidence readback intact.
7. **Inspect Journal and exports:** Open the suite switcher and select **Journal**. Confirm entries exist for `visit_url_new_tab`, `search_place` (`Enderby`), and `get_directions` (`Warwick`), with `platform` set to `ios`, observed OS/app version fields populated, and `android_release` blank. Export comma-separated values (CSV) and JavaScript Object Notation for Linked Data (JSON-LD) bundles and verify the files open cleanly without leaking Team IDs or personal identifiers.

## 6. Safe stops and operator consent prompts

Stop immediately (select **Stop** or press `Ctrl+C` in Terminal) and record notes if any of these occur:

- An iPhone trust dialogue, passcode prompt, Developer Mode prompt, location permission prompt, or Apple Account sign-in appears (handle manually; never auto-grant permissions).
- Safari shows an unexpected onboarding sheet that blocks tab opening.
- WDA signing fails with a provisioning or Team ID error (capture only scrubbed error text; never share raw Team IDs or Apple credentials).
- An action hangs, disconnects, or ends as `uncertain_outcome` (do **not** blind-retry consequential actions).

## 7. Evidence required to close `BR-05` and `BR-06`

Save only scrubbed shareable artefacts (no raw UDIDs, hostnames, accounts, Team IDs, IMEIs, or personal paths):

- Output of `bash scripts/mac_launch_rc3.sh --check-only` (sanitised).
- Canvas `VERSION`, source commit/archive SHA-256, pinned `puma/` commit, Xcode version, macOS version, iOS version, Appium version, and `xcuitest` driver version.
- Pass/fail outcome plus timestamp for Safari (`visit_url_new_tab`) and Apple Maps (`S1 Search place` `Enderby`, `S2 Get directions` `Warwick`).
- Observed `device_os_version`, `observed_app_version`, `version_mode`, and confirmation that `android_release` is blank.
- Sanitised Journal CSV and JSON-LD export receipts plus SHA-256 digests.
- Note any manual dialogue handling (trust, consent, Safari onboarding, version-drift confirmation).

## 8. Rollback to RC2

RC2 remains untouched because RC3 uses a separate folder and `../canvas-rc3-data`:

1. Stop the RC3 server (`Ctrl+C` in the Terminal window launched by `Start-Canvas-Mac.command`).
2. Return to your existing RC2 checkout and start RC2 with its untouched `../canvas-rc2-data` directory.
3. Keep `../canvas-rc3-data` intact for post-run review, or archive it locally once evidence is verified.
