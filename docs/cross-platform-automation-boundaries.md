# PUMA Canvas — Cross-Platform Automation Boundaries

## Ownership Split (Canvas vs. OpenVAL)

- **PUMA Canvas** remains primarily a **mobile orchestration workbench** (Android execution primary; iOS scenario authoring & macOS host handoff).
- **OpenVAL** owns broader **cross-platform desktop validation** (Windows, macOS, Linux). Canvas exposes clean, host-agnostic interface contracts (`puma_canvas/platform_boundaries.py`) without duplicating OpenVAL or claiming unverified execution support.

## Platform Boundary Matrix

| Platform | Owner | Automation Mechanisms | Host Requirement | Honest Execution Status |
|---|---|---|---|---|
| **Android** | PUMA Canvas | ADB, Appium UiAutomator2, Intents, Disposable AVDs | Windows / Linux / macOS + `adb` | Primary mobile orchestration target (emulator ≠ physical acceptance) |
| **iOS** | PUMA Canvas | Appium XCUITest (WebDriverAgent), Xcode `simctl`, `libimobiledevice` | macOS (`Darwin`) + Xcode | Authoring cross-platform; live execution refused on Windows/Linux |
| **Windows** | OpenVAL | Windows UI Automation (UIA), PowerShell, Playwright | Windows | Boundary interface only; execution owned by OpenVAL |
| **macOS** | OpenVAL | Accessibility API (`AXUIElement`), XCUITest, AppleScript | macOS (`Darwin`) + TCC grants | Boundary interface only; execution owned by OpenVAL |
| **Linux** | OpenVAL | AT-SPI2, Wayland/X11 portals, Playwright/CLI | Linux | Boundary interface only; execution owned by OpenVAL |

Every `DefaultPlatformBoundary.probe_host_feasibility()` call reports `execution_evidence_claimed: false` and fails closed via `refuse_if_unexecutable()` whenever host OS, ownership, or binary prerequisites are unmet.

Automated verification: `tests/test_scientific_integrity_and_xplat.py`.
