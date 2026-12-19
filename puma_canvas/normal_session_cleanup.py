"""Least-privilege exact owned-session readback (raw handle stays in memory)."""
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import re
from urllib.parse import quote

from puma_canvas.normal_bench import APPROVED_PORT_RANGE

_ALLOWED = re.compile(r"[A-Za-z0-9_-]{8,128}")
_HEX = re.compile(r"[a-f0-9]{64}")


def _identity(bench, locator):
    port=bench.get("appium_port",4723)
    if type(port) is not int or port not in APPROVED_PORT_RANGE:
        raise PermissionError("Appium port is outside the approved 4723..4799 loopback range.")
    observed=locator(bench["appium_pid"],port)
    expected=bench["host_files"]["node"]["path"]
    if (Path(observed["exe"]).resolve()!=Path(expected).resolve()
            or sha256(observed["argv"].encode()).hexdigest()!=bench["appium_command_sha256"]):
        raise PermissionError("The exact reviewed listener identity changed.")
    return sha256(json.dumps([port,bench["appium_pid"],expected,bench["appium_command_sha256"],
                              bench["appium_cli_sha256"]],separators=(",",":")).encode()).hexdigest()


def bounded_session_query(port, session):
    """One exact loopback read; no redirects, retries, lists or distinct endpoint."""
    if (type(port) is not int or port not in APPROVED_PORT_RANGE
            or not isinstance(session, str) or not _ALLOWED.fullmatch(session)):
        raise ValueError("Unsupported exact loopback session reference.")
    conn=HTTPConnection("127.0.0.1",port,timeout=4)
    try:
        conn.request("GET","/session/"+quote(session,safe="")+"/timeouts",headers={"Accept":"application/json"})
        response=conn.getresponse()
        data=response.read(16385)
        if len(data)>16384:
            raise ValueError("Unexpected session response.")
        value=json.loads(data).get("value")
        if response.status==404 and isinstance(value,dict) and value.get("error")=="invalid session id":
            return "invalid_session_id"
        return "presence_not_excluded"
    finally:
        conn.close()


class OwnedSession:
    """A raw driver/session handle never enters a receipt, log or portable export."""
    __slots__=("_session","_bench","_locator","_read","_listener","_supported")

    def __init__(self,session,bench,*,locator,read=bounded_session_query):
        if not isinstance(session,str) or not _ALLOWED.fullmatch(session):
            raise ValueError("The exact owned session reference was not usable.")
        self._session=session
        self._bench=bench
        self._locator=locator
        self._read=read
        self._listener=_identity(bench,locator)
        self._supported=True

    def owns_handle(self, session):
        """Local comparison only: do not query any session to decide whether to touch it."""
        if not self._session or not isinstance(session, str) or self._session != session:
            return False
        try:
            return _identity(self._bench, self._locator) == self._listener
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            return False

    def stop(self,*,action_returned_normally,driver_quit_returned,now=None):
        """Verify independently *after* quit and forget the raw handle even on failure."""
        sid=self._session
        self._session=None
        refusal={"status":"not_established","reason":"Independent exact-session absence was not established."}
        if not sid or action_returned_normally is not True or driver_quit_returned is not True:
            return refusal
        try:
            if _identity(self._bench,self._locator)!=self._listener:
                return refusal
            state=self._read(self._bench.get("appium_port",4723),sid)
            if _identity(self._bench,self._locator)!=self._listener or state!="invalid_session_id":
                return refusal
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            return refusal
        return {"status":state,"source":"exact_owned_webdriver_session_readback","same_listener_verified":True,
                "session_sha256":sha256(sid.encode()).hexdigest(),"listener_identity_sha256":self._listener,
                "observed_utc":(now or datetime.now(timezone.utc)).isoformat()}
