"""Owned compatibility batches and persistent attempt status."""

import json
import re
import threading
import uuid

import integration_hub
import scenario_engine
import workbench as wb

_LOCK = threading.Lock()
_ACTIVE: dict = {}


def _path(batch_id):
    if not re.fullmatch(r"compat-[0-9a-f]{32}", batch_id):
        raise LookupError("Compatibility run not found.")
    return wb.DATA / "compatibility-attempts" / f"{batch_id}.json"


def _write(batch):
    path = _path(batch["id"])
    path.parent.mkdir(exist_ok=True)
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
    staged.replace(path)


def get(batch_id):
    with _LOCK:
        path = _path(batch_id)
        if not path.is_file():
            raise LookupError("Compatibility run not found.")
        result = json.loads(path.read_text(encoding="utf-8"))
        if result["state"] in {"running", "cancelling"} and batch_id not in _ACTIVE:
            return result | {"previous_state": result["state"], "state": "owner_unconfirmed",
                             "error": "This listener cannot establish the batch owner. Reconcile unfinished activity before running again."}
        return result


def owned_batch():
    with _LOCK:
        return next((batch["id"] for _, batch in _ACTIVE.values() if batch["state"] in {"running", "cancelling"}), "")


def start(app_id, **kwargs):
    batch_id = f"compat-{uuid.uuid4().hex}"
    stop = scenario_engine.ExecutionStop()
    batch = {"id": batch_id, "app_id": app_id, "state": "running", "started_at": wb.now(), "actions": []}

    def update(**values):
        with _LOCK:
            batch.update(values)
            _write(batch)

    def execute():
        try:
            result = integration_hub.run_physical_compatibility_test(
                app_id, **kwargs, batch_id=batch_id, stop=stop, progress=update,
            )
            state = {"inconclusive": "needs_review", "stopped": "stopped", "completed": "completed"}[result["batch_status"]]
            update(state=state, result=result, ended_at=wb.now())
        except Exception as error:
            update(state="needs_review" if batch["actions"] else "blocked",
                   error=str(error), ended_at=wb.now())
        finally:
            with _LOCK:
                _ACTIVE.pop(batch_id, None)

    with _LOCK:
        _write(batch)
        _ACTIVE[batch_id] = (stop, batch)
    try:
        threading.Thread(target=execute, daemon=True).start()
    except RuntimeError:
        update(state="blocked", error="Could not start compatibility worker.", ended_at=wb.now())
        with _LOCK:
            _ACTIVE.pop(batch_id, None)
        raise
    return get(batch_id)


def cancel(batch_id):
    with _LOCK:
        entry = _ACTIVE.get(batch_id)
        if entry:
            stop, batch = entry
            stop.set()
            if batch["state"] == "running":
                batch["state"] = "cancelling"
                _write(batch)
    result = get(batch_id)
    if not entry and result["state"] == "owner_unconfirmed":
        raise PermissionError("This listener does not own the compatibility run. Reconcile the owner first.")
    return result
