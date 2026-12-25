"""Cross-Platform Automation Boundaries & Reusable Host-Agnostic Interfaces.

Product Ownership Boundary:
  - **PUMA Canvas** remains primarily a mobile orchestration workbench
    (Android execution primary; iOS authoring + macOS/Xcode/XCUITest handoff).
  - **OpenVAL** owns broader desktop & cross-platform forensic validation
    (Windows, macOS, Linux).

Never claims platform support without actual execution evidence on the host OS.
"""

from __future__ import annotations

import platform as _platform
import shutil
from abc import ABC, abstractmethod
from typing import Any

PLATFORM_BOUNDARIES: dict[str, dict[str, Any]] = {
    "android": {
        "platform": "android",
        "owner": "puma_canvas",
        "support_tier": "primary_mobile_orchestration",
        "mechanisms": ["ADB (Android Debug Bridge)", "Appium UiAutomator2", "Android explicit Intents", "Disposable Android Emulator (AVD)"],
        "required_host_tools": ["adb"],
        "supported_host_os": ["Windows", "Linux", "Darwin"],
        "limitations": [
            "Physical handset runs require explicit hardware qualification and exclusive device leases.",
            "Virtual emulator tests never substitute for physical handset acceptance evidence.",
        ],
    },
    "ios": {
        "platform": "ios",
        "owner": "puma_canvas",
        "support_tier": "authoring_cross_platform_execution_macos_only",
        "mechanisms": ["Appium XCUITest (WebDriverAgent)", "Xcode / simctl (Simulators)", "libimobiledevice / ideviceinfo (diagnostics)"],
        "required_host_tools": ["xcrun", "xcodebuild"],
        "supported_host_os": ["Darwin"],
        "limitations": [
            "Windows and Linux hosts can plan/validate iOS scenarios but CANNOT execute live iOS XCUITest runs.",
            "Apple developer signing and WebDriverAgent provisioning are required on macOS for physical iOS devices.",
            "Simulators lack App Store, WhatsApp, and Telegram binaries.",
        ],
    },
    "windows": {
        "platform": "windows",
        "owner": "openval",
        "support_tier": "openval_validation_boundary_interface_only",
        "mechanisms": ["Windows UI Automation (UIA)", "PowerShell / WinRT", "Playwright (web apps)"],
        "required_host_tools": ["powershell"],
        "supported_host_os": ["Windows"],
        "limitations": [
            "Desktop Windows forensic validation belongs to OpenVAL; Canvas provides reusable interface contracts only.",
            "No Canvas desktop execution support is claimed without dedicated OpenVAL execution evidence.",
        ],
    },
    "macos": {
        "platform": "macos",
        "owner": "openval",
        "support_tier": "openval_validation_boundary_interface_only",
        "mechanisms": ["macOS Accessibility API (AXUIElement)", "XCUITest", "AppleScript / JXA"],
        "required_host_tools": ["osascript"],
        "supported_host_os": ["Darwin"],
        "limitations": [
            "Requires macOS TCC Accessibility & Screen Recording permissions on dedicated test hosts.",
            "Owned by OpenVAL; Canvas does not execute macOS desktop workflows directly.",
        ],
    },
    "linux": {
        "platform": "linux",
        "owner": "openval",
        "support_tier": "openval_validation_boundary_interface_only",
        "mechanisms": ["AT-SPI2 (Accessibility)", "Wayland/X11 headless harness", "Playwright / CLI"],
        "required_host_tools": ["dbus-send"],
        "supported_host_os": ["Linux"],
        "limitations": [
            "Wayland restricts global input injection by design; requires compositor portals or dedicated headless test sessions.",
            "Owned by OpenVAL; Canvas exposes interface contracts only.",
        ],
    },
}


class CrossPlatformAutomationBoundary(ABC):
    """Reusable host-agnostic contract shared between PUMA Canvas (mobile) and OpenVAL (desktop)."""

    @property
    @abstractmethod
    def platform_id(self) -> str:
        """Canonical platform identifier (`android`, `ios`, `windows`, `macos`, `linux`)."""

    @abstractmethod
    def probe_host_feasibility(self) -> dict[str, Any]:
        """Return honest, real-time host prerequisite availability without fabricating support."""

    def refuse_if_unexecutable(self) -> None:
        """Fail closed whenever the current host lacks verified execution prerequisites."""
        probe = self.probe_host_feasibility()
        if not probe["executable_on_this_host"]:
            raise RuntimeError(
                f"Platform '{self.platform_id}' cannot execute on host OS '{probe['host_os']}': "
                f"{'; '.join(probe['blockers'])}"
            )


class DefaultPlatformBoundary(CrossPlatformAutomationBoundary):
    """Read-only feasibility prober for a declared cross-platform boundary."""

    def __init__(self, platform_name: str, *, host_os_override: str | None = None) -> None:
        key = str(platform_name or "").strip().lower()
        if key not in PLATFORM_BOUNDARIES:
            raise ValueError(f"Unsupported platform boundary '{platform_name}'.")
        self._spec = PLATFORM_BOUNDARIES[key]
        self._host_os_override = host_os_override

    @property
    def platform_id(self) -> str:
        return self._spec["platform"]

    def probe_host_feasibility(self) -> dict[str, Any]:
        host_os = self._host_os_override or _platform.system()
        os_ok = host_os in self._spec["supported_host_os"]
        tools = {t: bool(shutil.which(t)) for t in self._spec["required_host_tools"]}
        blockers: list[str] = []
        if not os_ok:
            blockers.append(
                f"Requires host OS in {self._spec['supported_host_os']} (current host: {host_os})."
            )
        if self._spec["owner"] != "puma_canvas":
            blockers.append(
                f"Execution owned by {self._spec['owner']} (Canvas provides boundary contract only; no execution evidence claimed)."
            )
        for tool, present in tools.items():
            if os_ok and not present:
                blockers.append(f"Required host binary '{tool}' not found on PATH.")
        executable = os_ok and self._spec["owner"] == "puma_canvas" and all(tools.values())
        return {
            "platform": self._spec["platform"],
            "owner": self._spec["owner"],
            "support_tier": self._spec["support_tier"],
            "host_os": host_os,
            "os_supported": os_ok,
            "required_tools_present": tools,
            "executable_on_this_host": executable,
            "execution_evidence_claimed": False,
            "blockers": blockers,
            "mechanisms": list(self._spec["mechanisms"]),
            "limitations": list(self._spec["limitations"]),
        }


def list_platform_boundaries(*, host_os_override: str | None = None) -> list[dict[str, Any]]:
    """Probe all 5 platform boundaries honestly without modifying host state."""
    return [
        DefaultPlatformBoundary(p, host_os_override=host_os_override).probe_host_feasibility()
        for p in ("android", "ios", "windows", "macos", "linux")
    ]
