"""Background checks and profile-local findings. This module has no activation API."""

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading

import location_provider
import workbench as wb
from upstream_comparison import available_applications, compare, impact, inventory
from upstream_snapshot import CheckError, GitSource


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def default_state():
    return {"automatic": False, "snapshot": None, "comparisons": [], "findings": {},
            "last_success": None, "last_attempt": None, "error": None}


class UpdateChecker:
    def __init__(self, data, research, *, source=None, offline=None, read_inventory=None):
        self.data = Path(data)
        self.research = Path(research)
        self.source = source or GitSource()
        self.offline = offline or (lambda: bool(location_provider.get_location_config()["offline"]))
        self.read_inventory = read_inventory or inventory
        self._lock = threading.Lock()
        self._running = False

    @property
    def store(self):
        return self.data / "upstream-check.sqlite3"

    def _read(self):
        if not self.store.is_file():
            return default_state()
        with closing(sqlite3.connect(self.store.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            try:
                result = db.execute("SELECT payload FROM upstream_state WHERE id = 1").fetchone()
            except sqlite3.OperationalError as error:
                if "no such table" not in str(error):
                    raise
                return default_state()
        return json.loads(result[0]) if result else default_state()

    def _update(self, change):
        self.data.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.store, timeout=10)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS upstream_state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
            result = db.execute("SELECT payload FROM upstream_state WHERE id = 1").fetchone()
            state = json.loads(result[0]) if result else default_state()
            change(state)
            db.execute("INSERT INTO upstream_state VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
                       (json.dumps(state, ensure_ascii=False),))

    def status(self):
        state = self._read()
        findings = sorted(state["findings"].values(),
                          key=lambda item: (item["first_seen"], item["label"]), reverse=True)
        snapshot = state["snapshot"] or {}
        return {"automatic": state["automatic"], "offline": self.offline(), "checking": self._running,
                "revision": snapshot.get("revision"), "last_success": state["last_success"],
                "last_attempt": state["last_attempt"], "error": state["error"],
                "unresolved_upstream": snapshot.get("unresolved", []), "unresolved_local": snapshot.get("local_unresolved", []),
                "findings": findings[:100], "comparisons": state["comparisons"], "applications": available_applications(snapshot),
                "unread": sum(not item.get("disposition") for item in findings)}

    def configure(self, automatic):
        if type(automatic) is not bool:
            raise ValueError("An explicit automatic-check setting is required.")
        self._update(lambda state: state.update(automatic=automatic))

    def acknowledge(self, key, disposition):
        if not isinstance(key, str) or disposition not in ("acknowledged", "dismissed", "kept_local"):
            raise ValueError("Choose a finding and a valid acknowledgement.")
        def change(state):
            entry = state["findings"].get(key)
            if not entry:
                raise LookupError("Update finding not found.")
            entry.update(disposition=disposition, acknowledged_at=now())
        self._update(change)

    def request(self, *, automatic=False):
        if self.offline() or (automatic and not self._read()["automatic"]):
            return False
        with self._lock:
            if self._running:
                return False
            self._running = True
            threading.Thread(target=self._run, name="canvas-upstream-check", daemon=True).start()
        return True

    def _run(self):
        attempt = now()
        try:
            before = self._read()["snapshot"]
            if self.offline():
                return
            revision = self.source.revision(lambda: not self.offline())
            if self.offline():
                return
            snapshot = (dict(before) if before and before["revision"] == revision
                        else self.source.snapshot(revision, lambda: not self.offline()))
            if self.offline():
                return
            if before and snapshot["revision"] != before["revision"]:
                retained = {identity: rows for identity, rows in before["apps"].items()
                            if identity not in snapshot["apps"] and any(
                                row["scope"] in snapshot["unresolved"] for row in rows)}
                snapshot["apps"].update(retained)
                snapshot["retained"] = sorted(retained)
            local = self.read_inventory(self.research, [wb.PROJECT / "integrations", self.data / "integrations"])
            findings, comparisons = compare(before, snapshot, local)
            impact(self.data / "workbench.sqlite3", findings)
            snapshot.update(local_apps=local["apps"], local_unresolved=local["unresolved"])

            def publish(state):
                if self.offline() or state["snapshot"] != before:
                    return
                for item in findings:
                    state["findings"].setdefault(item["key"], {**item, "first_seen": attempt})
                state.update(snapshot=snapshot, comparisons=comparisons, last_success=now(),
                             last_attempt=attempt, error=None)

            self._update(publish)
        except (CheckError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as error:
            if not self.offline():
                message = str(error) if isinstance(error, CheckError) else "The upstream comparison could not be completed."
                self._update(lambda state: state.update(last_attempt=attempt, error=message))
        finally:
            with self._lock:
                self._running = False


def build_checker():
    return UpdateChecker(wb.DATA, wb.RESEARCH)
