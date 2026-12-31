"""Local, append-only operator pledges for one previously discovered test identity.

A pledge is not transport admission. These helpers never touch a device.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json

PLEDGE = "TEST DEVICE ONLY"


class UnregisteredTestDeviceError(PermissionError):
    """The requested target does not have a current test-device pledge."""


@dataclass(frozen=True)
class _Binding:
    device_id: str
    epoch_id: str
    serial: str
    source_observation: str

    @property
    def serial_hash(self):
        return sha256(self.serial.encode("utf-8")).hexdigest()


def _binding(db, device_id, *, now):
    row = db.execute("SELECT serial, details, last_seen FROM devices WHERE id=?", (device_id,)).fetchone()
    if row is None:
        raise LookupError("Phone record not found.")
    details = json.loads(row["details"])
    serial = row["serial"]
    origin_prov = str(details.get("origin_provenance") or "").strip()
    if (not serial or details.get("is_synthetic") or details.get("state") != "device"
            or origin_prov not in {"adb_discovery", "ios_discovery"}
            or details.get("device_origin") != "physical"
            or serial.casefold().startswith(("emulator-", "synth"))):
        raise UnregisteredTestDeviceError("Use a currently discovered dedicated physical test phone.")
    epoch = db.execute("SELECT id FROM device_epochs WHERE device_id=? AND is_active=1",
                       (device_id,)).fetchall()
    if len(epoch) != 1:
        raise UnregisteredTestDeviceError("Confirm the phone's current hardware period first.")
    check = db.execute("""SELECT id, observed_at, connection_state, summary_json FROM discovery_snapshots
                        WHERE device_id=? AND epoch_id=? AND source=?
                        ORDER BY observed_at DESC, rowid DESC LIMIT 1""",
                       (device_id, epoch[0]["id"], origin_prov)).fetchone()
    try:
        observed = datetime.fromisoformat(check["observed_at"]) if check else None
        fresh = observed is not None and timedelta(0) <= now - observed <= timedelta(minutes=15)
    except (ValueError, TypeError):
        fresh = False
    if not fresh or check["connection_state"] != "device":
        raise UnregisteredTestDeviceError("Refresh the discovery record before confirming the test phone.")
    summary = json.loads(check["summary_json"] or "{}")
    expected_endpoint = sha256(serial.encode("utf-8")).hexdigest()
    if (check["observed_at"] != row["last_seen"] or not isinstance(summary, dict)
            or summary.get("selected_endpoint_sha256") != expected_endpoint):
        raise UnregisteredTestDeviceError("Rediscover the exact selected endpoint before confirming this test phone.")
    pending = db.execute("""SELECT candidate_serial, matched_device_ids_json FROM device_reconciliations
                            WHERE status='pending'""").fetchall()
    if any(r["candidate_serial"] == serial or device_id in json.loads(r["matched_device_ids_json"])
           for r in pending):
        raise UnregisteredTestDeviceError("Resolve the phone's identity before confirming it.")
    if db.execute("SELECT COUNT(*) FROM devices WHERE serial=?", (serial,)).fetchone()[0] != 1:
        raise UnregisteredTestDeviceError("This transport does not identify exactly one phone.")
    return _Binding(device_id, epoch[0]["id"], serial, check["id"])


def record_pledge(db, device_id, *, confirmed_serial, pledge, now=None):
    now = now or datetime.now(timezone.utc)
    binding = _binding(db, device_id, now=now)
    if confirmed_serial != binding.serial or pledge != PLEDGE:
        raise UnregisteredTestDeviceError("Type the exact phone identifier and confirm TEST DEVICE ONLY.")
    db.execute("""INSERT INTO test_device_pledges
                  (device_id, epoch_id, serial_sha256, discovery_snapshot_id, recorded_at, actor_kind)
                  VALUES (?, ?, ?, ?, ?, 'local_operator')""",
               (binding.device_id, binding.epoch_id, binding.serial_hash,
                binding.source_observation, now.isoformat()))
    return {"test_device_pledged": True, "driver_status": "not_qualified"}


def has_saved_pledge(db, device_id):
    """Historical dedication may be revoked even while discovery is stale."""
    row = db.execute("SELECT record_kind FROM test_device_pledges WHERE device_id=? ORDER BY id DESC LIMIT 1",
                     (device_id,)).fetchone()
    return bool(row and row["record_kind"] == "pledge")


def revoke_pledge(db, device_id, *, now=None):
    """Revoke all prior dedication receipts for this phone without contacting it."""
    if not db.execute("SELECT 1 FROM devices WHERE id=?", (device_id,)).fetchone():
        raise LookupError("Phone record not found.")
    now = now or datetime.now(timezone.utc)
    db.execute("""INSERT INTO test_device_pledges
                  (device_id, epoch_id, serial_sha256, discovery_snapshot_id, recorded_at, actor_kind, record_kind)
                  VALUES (?, '', '', '', ?, 'local_operator', 'revoked')""",
               (device_id, now.isoformat()))
    return {"test_device_pledged": False, "driver_status": "not_qualified"}


def require_current_pledge(db, device_id, *, serial, now=None):
    binding = _binding(db, device_id, now=now or datetime.now(timezone.utc))
    pledge = db.execute(
        """SELECT p.id FROM test_device_pledges p WHERE p.device_id=? AND p.epoch_id=?
           AND p.serial_sha256=? AND p.record_kind='pledge'
           AND p.id > COALESCE((SELECT MAX(id) FROM test_device_pledges
                                WHERE device_id=p.device_id AND record_kind='revoked'), 0)
           ORDER BY p.id DESC LIMIT 1""",
        (binding.device_id, binding.epoch_id, binding.serial_hash),
    ).fetchone()
    if serial != binding.serial or pledge is None:
        raise UnregisteredTestDeviceError("This exact test phone has no current safety pledge.")
    return pledge["id"]
