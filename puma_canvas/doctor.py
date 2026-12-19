"""Read-only workstation diagnostics; no ADB command or driver session."""
from importlib import metadata
import json
from pathlib import Path
import os
import re
import shutil
import sys
from urllib.request import Request, ProxyHandler, HTTPRedirectHandler, build_opener


def _local_appium():
    url="http://127.0.0.1:4723/status"
    # No ambient proxies or off-loopback redirects.
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):
            return None
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(Request(url),timeout=.35) as response:
            payload=json.loads(response.read(32768))
        ready=payload.get("value",{}).get("ready")
        return {"status":"ready" if ready is True else "not_ready","session":"not_opened"}
    except (ValueError,OSError,AttributeError):
        return {"status":"not_reachable","session":"not_opened"}


def recorded_locale_status(locale=None):
    if locale is None:
        return {"status":"not_checked","reason":"No device was contacted"}
    if not isinstance(locale,str) or not re.fullmatch(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*",locale):
        return {"status":"unknown","source":"supplied_locale_record"}
    return {"status":"english" if re.split(r"[-_]",locale)[0].lower()=="en" else "non_english",
            "locale":locale,"source":"supplied_locale_record"}


def catalogue_status(root):
    from native_catalogue import REGISTER, build_register
    register = root / REGISTER
    if not register.is_file():
        return {"status": "missing", "next_step": "Prepare the pinned PUMA source and generated catalogue for this installation."}
    try:
        matches = json.loads(register.read_text(encoding="utf-8-sig")) == build_register(root)
    except (ValueError, OSError):
        matches = False
    return {"status": "verified" if matches else "different_or_unreadable",
            "next_step": "" if matches else "Keep this profile unchanged and review the pinned installation inputs."}


def diagnose(*, recorded_locale=None, research_root=None):
    sdk=os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME")
    adb_from_sdk=Path(sdk)/"platform-tools"/("adb.exe" if sys.platform=="win32" else "adb") if sdk else None
    adb=shutil.which("adb") or (str(adb_from_sdk) if adb_from_sdk and adb_from_sdk.is_file() else None)
    try:
        puma=metadata.version("pumapy")
    except metadata.PackageNotFoundError:
        puma=None
    tools=("tesseract","ffmpeg",*(("xcodebuild","xcrun") if sys.platform=="darwin" else ()))
    return {"python":{"version":sys.version.split()[0],"status":"supported" if sys.version_info>=(3,12) else "unsupported"},
            "pumapy":{"version":puma,"status":"matches" if puma=="7.1.0" else "differs" if puma else "missing"},
            "puma_catalogue":catalogue_status(Path(research_root)) if research_root is not None else {"status":"not_checked","next_step":""},
            "adb":{"status":"present" if adb else "missing"},"android_sdk":{"status":"present" if sdk and Path(sdk).is_dir() else "missing"},
            "appium":_local_appium(),"device_locale":recorded_locale_status(recorded_locale),
            "optional_tools":{n:("present" if shutil.which(n) else "missing") for n in tools},
            "physical_transport_qualified":False}
