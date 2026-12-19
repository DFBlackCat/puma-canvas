"""Two bounded, workstation-local preparation actions, not Android dispatch.

Create one generated PNG for a saved plan step; its exact returned receipt can
be consumed to check and pack that same image. No caller paths or file uploads,
no gallery search, no reads/observations/writes on the intended phone.
"""
from __future__ import annotations

import binascii
from dataclasses import dataclass
from hashlib import sha256
import io
import json
import re
import sqlite3
import struct
from uuid import uuid4
import zipfile
import zlib

SCHEMA = "canvas.prepared-test-image/1"
LIMIT = 1024
MIME = "image/png"
# A friendly filename is not a key. Different runs may deliberately use it.
FILENAME = "puma-test-image.png"
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
REQUEST = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")
SCOPE_KEYS = {"scenario_id", "revision", "node_id", "actor_id", "epoch_id"}
PORT = {"producer": "prepare_test_image", "port": "image", "consumer": "check_and_pack_test_image"}
SOURCE = "workstation_preparation"
STORAGE = "Canvas workspace on this computer"
NOT_HARDWARE = "No handset file, delivery or observation is asserted."


def _require(condition, why):
    if not condition:
        raise ValueError(why)


def _json(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def _keys(value, keys, why):
    _require(isinstance(value, dict) and set(value) == set(keys), why)


def _token(values, regex):
    return all(isinstance(v, str) and regex.fullmatch(v) for v in values)


def _prepare_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS canvas_prepared_test_images(
        request_id TEXT PRIMARY KEY, preparation_id TEXT NOT NULL UNIQUE,
        scope_key TEXT NOT NULL, receipt TEXT NOT NULL, image BLOB NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS canvas_prepared_image_scope ON canvas_prepared_test_images(scope_key)")


def _selector(scope):
    _keys(scope, SCOPE_KEYS, "Select the saved step, current revision and exact phone registration.")
    _require(_token((scope[k] for k in SCOPE_KEYS - {"revision"}), TOKEN)
             and type(scope["revision"]) is int and 0 < scope["revision"] < 2**31,
             "Invalid saved step or phone binding.")


def _current_source(db, scope) -> str:
    """Read the saved draft and the unique active registration, never probe devices."""
    _selector(scope)
    saved = db.execute("""SELECT s.body,v.body FROM scenarios s
        JOIN scenario_revisions v ON v.scenario_id=s.id AND v.revision=s.revision
        WHERE s.id=? AND s.revision=?""", (scope["scenario_id"], scope["revision"])).fetchone()
    _require(saved and isinstance(saved[0], str) and saved[0] == saved[1],
             "Save the exact plan revision before preparing its test picture.")
    plan = json.loads(saved[0])
    _require(isinstance(plan, dict) and plan.get("id") == scope["scenario_id"]
             and type(plan.get("revision")) is int and plan["revision"] == scope["revision"],
             "The saved plan and its revision disagree.")
    matches = [n for n in plan.get("nodes", ()) if isinstance(n, dict) and n.get("id") == scope["node_id"]]
    _require(len(matches) == 1 and matches[0].get("kind") == "action"
             and matches[0].get("device_id") == scope["actor_id"],
             "The saved step must name this one intended phone.")
    actors = db.execute("""SELECT e.id FROM device_epochs e JOIN devices d ON d.id=e.device_id
        WHERE e.device_id=? AND e.is_active=1 AND e.ended_at='' LIMIT 2""", (scope["actor_id"],)).fetchall()
    _require(len(actors) == 1 and actors[0][0] == scope["epoch_id"],
             "The original phone registration changed or is ambiguous.")
    return sha256(saved[0].encode("utf-8")).hexdigest()


def _png(seed: int) -> bytes:
    """Tiny, reproducible 48x48 RGB study card. No source images or personal metadata."""
    pattern = sha256(f"canvas-owned-card/1/{seed}".encode("ascii")).digest()
    rows = bytearray()
    for y in range(48):
        rows.append(0)
        for x in range(48):
            n = (y//6)*8 + x//6
            bright = (pattern[n//8] >> (n%8)) & 1
            rows.extend((72, 157, 178) if bright else (32, 48, 64))
    def chunk(tag, body):
        return struct.pack(">I",len(body)) + tag + body + struct.pack(">I",binascii.crc32(tag+body)&0xffffffff)
    # One uncompressed DEFLATE block: independent of compression library version.
    size = len(rows)
    encoded = b"\x78\x01\x01" + struct.pack("<HH", size, 0xffff^size) + bytes(rows) + struct.pack(">I",zlib.adler32(rows)&0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">IIBBBBB",48,48,8,2,0,0,0))
            + chunk(b"IDAT",encoded) + chunk(b"IEND",b""))


def produce(db: sqlite3.Connection, payload: dict) -> dict:
    _keys(payload, {"scope","seed","request_id"}, "Only a saved step, seed and request ID are accepted.")
    scope, seed, req = payload["scope"], payload["seed"], payload["request_id"]
    _require(type(seed) is int and 0 <= seed <= 2147483647 and _token((req,), REQUEST), "Invalid seed or request ID.")
    _require(not db.in_transaction, "Open a separate workspace transaction for preparation.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        plan_hash = _current_source(db, scope)
        _prepare_table(db)
        prior = db.execute("SELECT receipt FROM canvas_prepared_test_images WHERE request_id=?", (req,)).fetchone()
        if prior:
            receipt = json.loads(prior[0])
            _require(receipt.get("scope") == scope and receipt.get("seed") == seed
                     and receipt.get("plan_sha256") == plan_hash,
                     "That request already belongs to a different preparation.")
            return receipt
        _require(db.execute("SELECT count(*) FROM canvas_prepared_test_images").fetchone()[0] < LIMIT,
                 "This workspace has reached its limit of 1,024 prepared test pictures.")
        data = _png(seed)
        ident = uuid4().hex
        receipt = {"schema": SCHEMA, "source": SOURCE, "preparation_id": ident,
                   "scope": dict(scope), "plan_sha256": plan_hash, "seed": seed, "attempt":1,
                   **PORT, "mime": MIME, "size":len(data), "sha256":sha256(data).hexdigest()}
        db.execute("INSERT INTO canvas_prepared_test_images VALUES(?,?,?,?,?)",
                   (req, ident, _scope_key(scope, plan_hash), _json(receipt), data))
        return receipt


def _scope_key(scope, plan_hash):
    return sha256(_json([scope,plan_hash]).encode("ascii")).hexdigest()


def available(db: sqlite3.Connection, payload: dict) -> dict:
    """Exact step/registration only. Never select or consume 'most recent'."""
    _keys(payload, {"scope"}, "Choose the exact saved step and intended phone.")
    scope=payload["scope"]
    _require(not db.in_transaction, "Open a separate workspace transaction for listing.")
    with db:
        db.execute("BEGIN")
        key=_scope_key(scope, _current_source(db,scope))
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='canvas_prepared_test_images'").fetchone():
            return {"items":[]}
        rows=db.execute("SELECT receipt FROM canvas_prepared_test_images WHERE scope_key=? AND length(receipt)<4096 ORDER BY rowid DESC LIMIT ?",(key,LIMIT))
        return {"items":[json.loads(row[0]) for row in rows]}



@dataclass(frozen=True)
class CheckedPack:
    data: bytes
    manifest: dict


def consume(db: sqlite3.Connection, payload: dict) -> CheckedPack:
    _keys(payload, {"scope","receipt"}, "Use the exact image receipt and the current saved phone binding.")
    scope, ref = payload["scope"], payload["receipt"]
    _selector(scope)
    _keys(ref, {"schema","source","preparation_id","scope","plan_sha256","seed","attempt",
                *PORT,"mime","size","sha256"}, "This is not a complete prepared-image receipt.")
    ident = ref["preparation_id"]
    _require(_token((ident,),REQUEST) and type(ref["attempt"]) is int and ref["attempt"]==1
             and type(ref["seed"]) is int and 0<=ref["seed"]<=2147483647
             and _token((ref["plan_sha256"],ref["sha256"]),DIGEST)
             and type(ref["size"]) is int and 0<ref["size"]<32768 and ref["scope"]==scope
             and ref["schema"]==SCHEMA and ref["source"]==SOURCE and ref["mime"]==MIME
             and all(ref[k]==v for k,v in PORT.items()), "The exact prepared image, role or port differs.")
    _require(not db.in_transaction, "Open a separate workspace transaction for this check.")
    with db:
        db.execute("BEGIN")
        _require(_current_source(db, scope) == ref["plan_sha256"], "The exact saved plan changed.")
        _require(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='canvas_prepared_test_images'").fetchone(),
                 "No prepared image was found in this workspace.")
        row = db.execute("""SELECT receipt,image FROM canvas_prepared_test_images
            WHERE preparation_id=? AND length(image)=? AND length(receipt)<4096""", (ident,ref["size"])).fetchone()
        _require(row and row[0] == _json(ref) and isinstance(row[1],bytes),
                 "No exact matching prepared image in this workspace.")
        data = row[1]
        _require(sha256(data).hexdigest()==ref["sha256"] and data==_png(ref["seed"]),
                 "Prepared image bytes differ; nothing was exported.")
    # Shared receipts omit the private local device ID, epoch and node IDs.
    manifest = {"schema":SCHEMA, "source":SOURCE, "preparation_id":ident, **PORT,
                "file":FILENAME,"mime":MIME,"size":len(data),"sha256":ref["sha256"],
                "generator":"canvas-owned-card/1","seed":ref["seed"],"checked_against":"original local preparation",
                "phone_execution":False,"phone_observation":False,"scope_note":NOT_HARDWARE}
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        for name, item in ((FILENAME,data),("reference.json",(_json(manifest)+"\n").encode("utf-8"))):
            z.writestr(zipfile.ZipInfo(name,(1980,1,1,0,0,0)),item)
    return CheckedPack(out.getvalue(),manifest)
