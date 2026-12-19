"""Cooperative OS-backed handset and scenario ownership."""

from contextlib import ExitStack, contextmanager
from hashlib import sha256
import os
import time
from pathlib import Path
from tempfile import gettempdir
from uuid import uuid4


class DeviceBusy(ValueError):
    """Another PUMA execution holds the resource."""


def require_qualified_physical_transport() -> None:
    # Production transport qualification is source-reviewed, not a runtime flag
    # or a user declaration. The current pinned NFI/Appium route has no proven
    # session startup that satisfies the no-protected-change bench boundary.
    raise PermissionError(
        "Physical PUMA transport is not qualified on this build. A reachable Appium server "
        "does not establish safe driver-session admission. No handset action was started."
    )


def _device_key(serial):
    return sha256(serial.strip().encode()).hexdigest()


@contextmanager
def _held_claims(directory, keys):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with ExitStack() as stack:
        held = {}
        for key in sorted(set(keys)):
            path = directory / key
            path.touch(mode=0o600, exist_ok=True)
            handle = stack.enter_context(path.open("r+b"))
            try:
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except (OSError, PermissionError) as err:
                raise DeviceBusy("A handset or execution is already reserved by another PUMA workflow.") from err
            held[key] = handle
        yield held


@contextmanager
def claim_devices(serials, *, synthetic_profile=None):
    """Claim the complete transport set and fence subsequent owners across processes."""
    default = str(Path(gettempdir()) / "puma-canvas-device-ownership")
    directory = Path(os.environ.get("PUMA_DEVICE_OWNERSHIP_DIR") or default).resolve()
    # Fictional transports are local to their immutable profile namespace.
    # Real device claims always retain the shared cross-workflow lock.
    if synthetic_profile is not None:
        directory = directory / "synthetic" / sha256(os.fsencode(Path(synthetic_profile).resolve())).hexdigest()
    keys = [_device_key(serial) for serial in serials if serial and serial.strip()]
    with _held_claims(directory, keys) as held:
        fences = {}
        for key, handle in held.items():
            handle.seek(0)
            previous = handle.read(64).decode("ascii", errors="replace")
            current = uuid4().hex
            handle.seek(0)
            handle.write(current.encode("ascii"))
            handle.truncate()
            handle.flush()
            os.fsync(handle.fileno())
            fences[key] = {"previous": previous, "current": current}
        yield fences


@contextmanager
def claim_scenario_owner(data_dir, run_id):
    """Keep an execution alive independently of its device claim."""
    key = sha256(run_id.encode()).hexdigest()
    with _held_claims(Path(data_dir) / "scenario-owners", [key]):
        yield

@contextmanager
def runner_activity_gate(output_dir):
    """Order stop publication against activity admission in the child process."""
    deadline = time.monotonic() + 10
    while True:
        stack = ExitStack()
        try:
            stack.enter_context(_held_claims(Path(output_dir), [".activity-gate"]))
        except DeviceBusy:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)
        else:
            break
    with stack:
        yield
