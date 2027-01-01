"""Regression tests for Operation KEYSTONE cache correctness, bounds, and Mac launcher fixes."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import action_catalog
import blueprints
import integration_hub
import journal_store
import location_provider
import workbench as wb
from puma_canvas import farm_service
from puma_canvas.engine import validator as val_mod


def _find_git_bash() -> str | None:
    if os.name == "nt":
        git_root = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git"
        for rel in (Path("usr/bin/bash.exe"), Path("bin/bash.exe")):
            cand = git_root / rel
            if cand.is_file():
                return str(cand)
    found = shutil.which("bash")
    if found and "windowsapps" not in found.lower():
        return found
    return None


def _to_bash_path(path: Path, bash_exe: str) -> str:
    text = str(path)
    if os.name == "nt" and "git" in bash_exe.lower() and len(text) >= 2 and text[1] == ":":
        return f"/{text[0].lower()}{text[2:].replace(chr(92), '/')}"
    return text.replace("\\", "/")


def _write_lf(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")


class TestJournalStoreCacheCorrectness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self._tmp.name) / "data"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._orig_data = wb.DATA
        wb.DATA = self.data_dir
        wb.setup()
        with journal_store._DATASET_META_LOCK:
            journal_store._DATASET_META_CACHE.clear()
        with journal_store._SCHEMA_CACHE_LOCK:
            journal_store._SCHEMA_READY.clear()

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        with journal_store._DATASET_META_LOCK:
            journal_store._DATASET_META_CACHE.clear()
        with journal_store._SCHEMA_CACHE_LOCK:
            journal_store._SCHEMA_READY.clear()
        self._tmp.cleanup()

    def _seed_journal_db(self, db_path: Path, *, entry_id: str, app_name: str, session_id: str = "sess-1") -> None:
        conn = sqlite3.connect(str(db_path))
        try:
            journal_store.ensure_schema(conn)
            conn.execute(
                """INSERT INTO journal_entries(
                    id, seq, entry_kind, device_id, device_label, session_id, session_name,
                    app_id, app_name, action_id, intended_activity, root_entry_id, revision_n,
                    started_at, recorded_at, run_outcome, practitioner_outcome, retracted
                ) VALUES (?, 1, 'automated_action', 'dev-1', 'Pixel', ?, 'Session 1', ?, ?, 'act_1', 'Test', ?, 1,
                          '2027-01-01T00:00:00.000+00:00', '2027-01-01T00:00:00.000+00:00', 'returned', 'confirmed', 0)""",
                (entry_id, session_id, app_name.lower(), app_name, entry_id),
            )
            conn.commit()
        finally:
            conn.close()

    def test_dataset_meta_sup_ids_override_does_not_poison_cache(self) -> None:
        db_path = self.data_dir / "workbench.sqlite3"
        self._seed_journal_db(db_path, entry_id="ent-1", app_name="WhatsApp")
        conn = sqlite3.connect(str(db_path))
        try:
            poisoned = journal_store._get_dataset_meta_cached(conn, sup_ids={"ent-1"})
            self.assertEqual(poisoned["eff_total"], 0)
            self.assertEqual(poisoned["sup_ids"], {"ent-1"})
            with journal_store._DATASET_META_LOCK:
                self.assertEqual(len(journal_store._DATASET_META_CACHE), 0)

            clean = journal_store._get_dataset_meta_cached(conn)
            self.assertEqual(clean["eff_total"], 1)
            self.assertEqual(clean["sup_ids"], set())
        finally:
            conn.close()

    def test_dead_known_apps_cache_removed(self) -> None:
        self.assertFalse(hasattr(journal_store, "_KNOWN_APPS_CACHE"))
        journal_store.clear_dataset_meta_cache()

    def test_dataset_meta_invalidates_on_inplace_backup_same_shape_and_length(self) -> None:
        # Both DBs created identically so byte size matches strictly after backup().
        db_path = self.data_dir / "journal_a.sqlite3"
        self._seed_journal_db(db_path, entry_id="ent-same", app_name="AppAlpha")
        orig_stat = os.stat(db_path)

        conn1 = sqlite3.connect(str(db_path))
        try:
            m1 = journal_store._get_dataset_meta_cached(conn1)
            self.assertEqual([a["name"] for a in m1["known_apps"]], ["AppAlpha"])
        finally:
            conn1.close()

        # In-place SQLite backup preserves (st_ino, st_ctime_ns); same entry_id, seq, count, and string length.
        alt_db = self.data_dir / "journal_b.sqlite3"
        self._seed_journal_db(alt_db, entry_id="ent-same", app_name="AppOmega")
        src = sqlite3.connect(str(alt_db))
        dst = sqlite3.connect(str(db_path))
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        # Force identical mtime tick as well to prove invalidation does not depend on mtime alone.
        os.utime(db_path, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
        after_stat = os.stat(db_path)
        self.assertEqual(after_stat.st_ino, orig_stat.st_ino)
        self.assertEqual(after_stat.st_ctime_ns, orig_stat.st_ctime_ns)
        self.assertEqual(after_stat.st_mtime_ns, orig_stat.st_mtime_ns)
        self.assertEqual(after_stat.st_size, orig_stat.st_size)

        conn2 = sqlite3.connect(str(db_path))
        try:
            m2 = journal_store._get_dataset_meta_cached(conn2)
            self.assertEqual([a["name"] for a in m2["known_apps"]], ["AppOmega"])
            # Also verify invalidation even if file fingerprint were completely frozen.
            frozen_fp = (
                (os.path.normcase(os.path.abspath(str(db_path))), int(orig_stat.st_ino), int(orig_stat.st_ctime_ns)),
                (int(orig_stat.st_mtime_ns), int(orig_stat.st_size), b"\x00" * 20, (0, 0, b"", b""), 1),
            )
            with mock.patch.object(journal_store, "_db_file_fingerprint", return_value=frozen_fp):
                m_f1 = journal_store._get_dataset_meta_cached(conn2)
                self.assertEqual([a["name"] for a in m_f1["known_apps"]], ["AppOmega"])
                conn_a = sqlite3.connect(str(db_path))
                try:
                    conn_a.execute("DROP TRIGGER trg_journal_entries_no_update")
                    conn_a.execute(
                        "UPDATE journal_entries SET app_id = 'appalpha', app_name = 'AppAlpha' WHERE id = 'ent-same'"
                    )
                    conn_a.commit()
                finally:
                    conn_a.close()
                m_f2 = journal_store._get_dataset_meta_cached(conn2)
                self.assertEqual([a["name"] for a in m_f2["known_apps"]], ["AppAlpha"])
        finally:
            conn2.close()

    def test_dataset_meta_invalidates_on_external_connection_modification(self) -> None:
        db_path = self.data_dir / "workbench.sqlite3"
        conn1 = sqlite3.connect(str(db_path))
        try:
            conn1.execute("PRAGMA journal_mode=WAL")
            journal_store.ensure_schema(conn1)
            rows = [
                (
                    f"ent-{i:04d}",
                    i,
                    "automated_action",
                    "dev-1",
                    "Pixel",
                    "sess-1",
                    "Session 1",
                    "appalpha",
                    "AppAlpha",
                    "act_1",
                    "Test",
                    f"ent-{i:04d}",
                    1,
                    "2027-01-01T00:00:00.000+00:00",
                    "2027-01-01T00:00:00.000+00:00",
                    "returned",
                    "confirmed",
                    0,
                )
                for i in range(1, 21)
            ]
            conn1.executemany(
                """INSERT INTO journal_entries(
                    id, seq, entry_kind, device_id, device_label, session_id, session_name,
                    app_id, app_name, action_id, intended_activity, root_entry_id, revision_n,
                    started_at, recorded_at, run_outcome, practitioner_outcome, retracted
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                rows,
            )
            conn1.commit()
            m1 = journal_store._get_dataset_meta_cached(conn1)
            self.assertEqual([a["name"] for a in m1["known_apps"]], ["AppAlpha"])

            # External second connection modifies a middle row (not head, not tail) with identical length.
            conn2 = sqlite3.connect(str(db_path))
            try:
                conn2.execute("DROP TRIGGER trg_journal_entries_no_update")
                conn2.execute(
                    "UPDATE journal_entries SET app_id = 'appomega', app_name = 'AppOmega' WHERE seq = 10"
                )
                conn2.commit()
            finally:
                conn2.close()

            m2 = journal_store._get_dataset_meta_cached(conn1)
            self.assertEqual([a["name"] for a in m2["known_apps"]], ["AppAlpha", "AppOmega"])
        finally:
            conn1.close()

    def test_dataset_meta_concurrent_reads_and_clear_cache_stress(self) -> None:
        db_path = self.data_dir / "workbench.sqlite3"
        self._seed_journal_db(db_path, entry_id="ent-conc", app_name="AppAlpha")
        errors: list[BaseException] = []
        stop = threading.Event()

        def reader(idx: int) -> None:
            tconn = sqlite3.connect(str(db_path), timeout=10.0)
            try:
                for _ in range(30):
                    m = journal_store._get_dataset_meta_cached(tconn)
                    assert m["raw_total"] == 1
                    assert m["known_apps"] == [{"id": "appalpha", "name": "AppAlpha"}]
                    m["known_apps"][0]["name"] = f"mut-{idx}"
            except BaseException as exc:
                errors.append(exc)
            finally:
                tconn.close()

        def clearer() -> None:
            try:
                while not stop.wait(0.001):
                    journal_store.clear_dataset_meta_cache()
            except BaseException as exc:
                errors.append(exc)

        threads = [threading.Thread(target=reader, args=(i,)) for i in range(6)]
        clr = threading.Thread(target=clearer)
        clr.start()
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
            self.assertFalse(t.is_alive(), "reader thread timed out")
        stop.set()
        clr.join(timeout=5)
        self.assertFalse(clr.is_alive(), "clearer thread timed out")
        self.assertEqual(errors, [])

    def test_dataset_meta_invalidates_on_db_replace_with_same_shape(self) -> None:
        db_path = self.data_dir / "workbench.sqlite3"
        self._seed_journal_db(db_path, entry_id="ent-same", app_name="Signal")
        conn1 = sqlite3.connect(str(db_path))
        try:
            m1 = journal_store._get_dataset_meta_cached(conn1)
            self.assertEqual([a["name"] for a in m1["known_apps"]], ["Signal"])
        finally:
            conn1.close()

        # Replace DB file on disk with identical (count=1, max_seq=1, tail_id='ent-same')
        alt_db = self.data_dir / "replacement.sqlite3"
        self._seed_journal_db(alt_db, entry_id="ent-same", app_name="Telegram")
        os.replace(alt_db, db_path)

        conn2 = sqlite3.connect(str(db_path))
        try:
            m2 = journal_store._get_dataset_meta_cached(conn2)
            self.assertEqual([a["name"] for a in m2["known_apps"]], ["Telegram"])
        finally:
            conn2.close()

    def test_dataset_meta_mutation_safe_and_concurrent(self) -> None:
        db_path = self.data_dir / "workbench.sqlite3"
        self._seed_journal_db(db_path, entry_id="ent-m", app_name="Discord")
        conn = sqlite3.connect(str(db_path))
        try:
            first = journal_store._get_dataset_meta_cached(conn)
            first["sup_ids"].add("corrupt")
            first["known_apps"].append({"id": "fake", "name": "Fake"})
            first["known_apps"][0]["name"] = "Corrupted"
            first["sess_counts"]["sess-1"] = 999
            first["run_counts"][("sess-1", "r1")] = 999

            second = journal_store._get_dataset_meta_cached(conn)
            self.assertEqual(second["sup_ids"], set())
            self.assertEqual(second["known_apps"], [{"id": "discord", "name": "Discord"}])
            self.assertEqual(second["sess_counts"]["sess-1"], 1)
            self.assertEqual(second["run_counts"], {})
        finally:
            conn.close()

        errors: list[BaseException] = []

        def worker(idx: int) -> None:
            tconn = sqlite3.connect(str(db_path), timeout=10.0)
            try:
                for _ in range(15):
                    m = journal_store._get_dataset_meta_cached(tconn)
                    m["sup_ids"].add(f"bad-{idx}")
                    m["sess_counts"]["sess-1"] = idx + 100
                    assert m["raw_total"] == 1
                    assert m["known_apps"][0]["name"] == "Discord"
            except BaseException as exc:
                errors.append(exc)
            finally:
                tconn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)
        self.assertEqual(errors, [])

    def test_ensure_schema_rebuilds_dropped_triggers_and_missing_columns_on_cache_hit(self) -> None:
        db_path = self.data_dir / "workbench.sqlite3"
        conn = sqlite3.connect(str(db_path))
        try:
            journal_store.ensure_schema(conn)
            # Drop append-only triggers while schema cache entry stays warm.
            conn.execute("DROP TRIGGER trg_journal_entries_no_update")
            conn.execute("DROP TRIGGER trg_journal_entries_no_delete")
            conn.commit()

            journal_store.ensure_schema(conn)
            trgs = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='journal_entries'"
                ).fetchall()
            }
            self.assertTrue({"trg_journal_entries_no_update", "trg_journal_entries_no_delete"}.issubset(trgs))

            # Recreate journal_entries without v13 root_entry_id or v14 execution_host_id while keeping cache key warm.
            base_cols = [
                f"{r[1]} {r[2]}"
                + (" PRIMARY KEY" if r[5] else "")
                + (" NOT NULL" if r[3] else "")
                + (f" DEFAULT {r[4]}" if r[4] is not None else "")
                for r in conn.execute("PRAGMA table_info(journal_entries)").fetchall()
                if r[1] not in {"root_entry_id", "execution_host_id"}
            ]
            conn.execute("DROP TABLE journal_entries")
            conn.execute(f"CREATE TABLE journal_entries ({', '.join(base_cols)})")
            conn.commit()
            journal_store.ensure_schema(conn)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(journal_entries)").fetchall()}
            self.assertIn("root_entry_id", cols)
            self.assertIn("execution_host_id", cols)
            trgs_after = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='journal_entries'"
                ).fetchall()
            }
            self.assertTrue({"trg_journal_entries_no_update", "trg_journal_entries_no_delete"}.issubset(trgs_after))
        finally:
            conn.close()


class TestActionCatalogCacheCorrectness(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.res_root = self.root / "research"
        (self.res_root / "docs").mkdir(parents=True, exist_ok=True)
        self.register_path = self.res_root / "docs" / "puma_app_capabilities.json"
        self.bundles_dir = self.root / "integrations"
        self.bundles_dir.mkdir(parents=True, exist_ok=True)
        self.register_path.write_text(json.dumps({"applications": []}), encoding="utf-8")
        action_catalog.clear_cache()

    def tearDown(self) -> None:
        action_catalog.clear_cache()
        self._tmp.cleanup()

    def test_caller_mutation_and_empty_dict_do_not_corrupt_cache(self) -> None:
        with mock.patch.object(integration_hub, "integrations_root", return_value=self.bundles_dir):
            # Empty definitions() warm hit
            d0 = action_catalog.definitions(self.res_root)
            self.assertEqual(d0, {})
            d0["injected"] = {"id": "injected"}
            d1 = action_catalog.definitions(self.res_root)
            self.assertEqual(d1, {})

            # Non-empty definitions(), full_registry(), app_state_models()
            key = action_catalog.catalog_cache_key(self.res_root)
            with action_catalog._CACHE_LOCK:
                action_catalog._DEF_CACHE[key] = {"app_a": {"id": "app_a", "actions": [{"id": "go"}]}}
                action_catalog._REG_CACHE[key] = [{"id": "app_a", "actions": [{"id": "go"}]}]
                action_catalog._STATE_CACHE[key] = {"app_a": {"states": {"s0": {"id": "s0"}}}}

            got_d = action_catalog.definitions(self.res_root)
            got_d["app_a"]["actions"].append({"id": "evil"})
            got_d["extra"] = {}
            self.assertEqual(action_catalog.definitions(self.res_root), {"app_a": {"id": "app_a", "actions": [{"id": "go"}]}})

            got_r = action_catalog.full_registry(self.res_root)
            got_r[0]["actions"].append({"id": "evil"})
            got_r.append({"id": "extra"})
            self.assertEqual(action_catalog.full_registry(self.res_root), [{"id": "app_a", "actions": [{"id": "go"}]}])

            got_s = action_catalog.app_state_models(self.res_root)
            got_s["app_a"]["states"]["evil"] = {}
            got_s["extra"] = {}
            self.assertEqual(action_catalog.app_state_models(self.res_root), {"app_a": {"states": {"s0": {"id": "s0"}}}})

    def test_cache_caps_enforced_at_16(self) -> None:
        with action_catalog._CACHE_LOCK:
            for i in range(25):
                k = ("k", i)
                action_catalog._cache_put(action_catalog._DEF_CACHE, k, {"i": i})
                action_catalog._cache_put(action_catalog._REG_CACHE, k, [{"i": i}])
                action_catalog._cache_put(action_catalog._STATE_CACHE, k, {"i": i})
            self.assertLessEqual(len(action_catalog._DEF_CACHE), 16)
            self.assertLessEqual(len(action_catalog._REG_CACHE), 16)
            self.assertLessEqual(len(action_catalog._STATE_CACHE), 16)
            self.assertIn(("k", 24), action_catalog._DEF_CACHE)
            self.assertNotIn(("k", 0), action_catalog._DEF_CACHE)

    def test_non_native_disabled_and_manifest_rewrite_invalidates_key(self) -> None:
        disabled = self.bundles_dir / "_disabled_builtins.json"
        child_mf = self.bundles_dir / "custom_app" / "manifest.json"
        child_mf.parent.mkdir(parents=True, exist_ok=True)
        disabled.write_text('["a"]', encoding="utf-8")
        child_mf.write_text('{"id":"custom_app","v":1}', encoding="utf-8")

        with mock.patch.object(integration_hub, "integrations_root", return_value=self.bundles_dir):
            k1 = action_catalog.catalog_cache_key(self.res_root)
            # In-place rewrite with different length (same parent directory mtime on NTFS)
            disabled.write_text('["a", "b"]', encoding="utf-8")
            k2 = action_catalog.catalog_cache_key(self.res_root)
            self.assertNotEqual(k1, k2)

            child_mf.write_text('{"id":"custom_app","v":12345}', encoding="utf-8")
            k3 = action_catalog.catalog_cache_key(self.res_root)
            self.assertNotEqual(k2, k3)

            # Same-length rewrite with bumped mtime_ns
            old_ns = child_mf.stat().st_mtime_ns
            child_mf.write_text('{"id":"custom_app","v":99999}', encoding="utf-8")
            os.utime(child_mf, ns=(old_ns + 1_000_000, old_ns + 1_000_000))
            k4 = action_catalog.catalog_cache_key(self.res_root)
            self.assertNotEqual(k3, k4)

    def test_concurrent_reads_and_mutations_safe(self) -> None:
        with mock.patch.object(integration_hub, "integrations_root", return_value=self.bundles_dir):
            key = action_catalog.catalog_cache_key(self.res_root)
            with action_catalog._CACHE_LOCK:
                action_catalog._DEF_CACHE[key] = {"x": {"id": "x", "actions": [{"id": "a"}]}}
            errors: list[BaseException] = []

            def worker(idx: int) -> None:
                try:
                    for _ in range(25):
                        d = action_catalog.definitions(self.res_root)
                        assert list(d.keys()) == ["x"]
                        assert len(d["x"]["actions"]) == 1
                        d["x"]["actions"].append({"id": f"m-{idx}"})
                except BaseException as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=15)
            self.assertEqual(errors, [])


class TestOtherCachesAndEquivalence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self._orig_data = wb.DATA
        self._orig_research = wb.RESEARCH
        wb.DATA = self.base / "data"
        wb.DATA.mkdir(parents=True, exist_ok=True)
        wb.setup()
        blueprints.clear_builtin_seed_cache()
        location_provider.clear_cache()
        with farm_service._CAPABILITIES_REGISTER_LOCK:
            farm_service._CAPABILITIES_REGISTER_CACHE = None
        with farm_service._REFRESH_LOCK:
            farm_service._REFRESH_CACHE.clear()
        with wb._DISCOVER_LOCK:
            wb._DISCOVER_CACHE.clear()
            wb._LAST_DISCOVERY_STATUS.clear()
        with wb._ICON_REGISTRY_LOCK:
            wb._ICON_REGISTRY_CACHE = None

    def tearDown(self) -> None:
        wb.DATA = self._orig_data
        wb.RESEARCH = self._orig_research
        blueprints.clear_builtin_seed_cache()
        location_provider.clear_cache()
        with farm_service._CAPABILITIES_REGISTER_LOCK:
            farm_service._CAPABILITIES_REGISTER_CACHE = None
        with farm_service._REFRESH_LOCK:
            farm_service._REFRESH_CACHE.clear()
        with wb._DISCOVER_LOCK:
            wb._DISCOVER_CACHE.clear()
            wb._LAST_DISCOVERY_STATUS.clear()
        with wb._ICON_REGISTRY_LOCK:
            wb._ICON_REGISTRY_CACHE = None
        self._tmp.cleanup()

    def test_farm_service_capability_register_and_refresh_cap(self) -> None:
        res_a = self.base / "res_a"
        (res_a / "docs").mkdir(parents=True, exist_ok=True)
        reg_a = res_a / "docs" / "puma_app_capabilities.json"
        reg_a.write_text(json.dumps({
            "applications": [{
                "id": "demo_app",
                "name": "Demo App",
                "android_package": "com.example.demo",
                "upstream_support": {"entrypoints": {"Demo": {"supported_version": "1.2.3", "actions": [{"name": "open"}]}}},
            }]
        }), encoding="utf-8")

        with mock.patch.dict(os.environ, {"PUMA_RESEARCH_ROOT": str(res_a)}):
            wb.RESEARCH = self.base / "missing_research"
            idx1 = farm_service._load_capability_register_index()
            self.assertIn("demo_app", idx1)
            snap1 = farm_service._CAPABILITIES_REGISTER_CACHE
            self.assertIsInstance(snap1, tuple)
            self.assertEqual(len(snap1), 4)
            # Mutate returned copy
            idx1["demo_app"]["supported_actions"].append("evil")
            idx1["fake"] = {}
            idx2 = farm_service._load_capability_register_index()
            self.assertEqual(idx2["demo_app"]["supported_actions"], ["open"])
            self.assertNotIn("fake", idx2)

        # Verify _REFRESH_CACHE cap <= 64 via refresh_inventory
        now_m = time.monotonic()
        with farm_service._REFRESH_LOCK:
            for i in range(80):
                farm_service._REFRESH_CACHE[(f"data-{i}", True)] = (now_m, {"devices": []})
        with mock.patch.object(farm_service, "_refresh_inventory_impl", return_value={"devices": []}):
            farm_service.refresh_inventory(probe_adb=True, force=False)
        with farm_service._REFRESH_LOCK:
            self.assertLessEqual(len(farm_service._REFRESH_CACHE), 64)

    def test_location_provider_geo_cache_cap_and_mutation_safe(self) -> None:
        cfg = {
            "offline": False,
            "geocoder_url": "https://geo.example.test",
            "attribution": "Test",
            "provider_id": "test",
            "tile_url": "",
            "max_zoom": 19,
        }
        calls = {"n": 0}

        def fake_http(url: str, **kwargs) -> bytes:
            calls["n"] += 1
            return json.dumps([{
                "name": f"Place {calls['n']}",
                "display_name": f"Place {calls['n']}",
                "lat": "52.0",
                "lon": "5.0",
                "address": {"road": "Main"},
            }]).encode("utf-8")

        with (
            mock.patch.object(location_provider, "get_location_config", return_value=cfg),
            mock.patch.object(location_provider, "_throttle_geocode"),
            mock.patch.object(location_provider, "_http_get_bytes", side_effect=fake_http),
        ):
            r1 = location_provider.search_places("utrecht")
            r1["results"].append({"title": "Injected"})
            r2 = location_provider.search_places("utrecht")
            self.assertEqual(len(r2["results"]), 1)
            self.assertEqual(calls["n"], 1)
            for i in range(270):
                location_provider.search_places(f"q-{i}")
            with location_provider._LOCK:
                self.assertLessEqual(len(location_provider._GEO_CACHE), 256)

    def test_blueprints_seed_cache_rebuilds_dropped_tables_and_caps_256(self) -> None:
        with (
            mock.patch.object(action_catalog, "definitions", return_value={}),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
            mock.patch.object(blueprints, "_builtin_blueprint_specs", return_value=[]),
        ):
            blueprints.ensure_builtin_books_and_blueprints()
            with blueprints._BUILTIN_SEEDED_LOCK:
                self.assertEqual(len(blueprints._BUILTIN_SEEDED_CACHE), 1)
            # Drop blueprints table while cache stays populated
            with wb.transaction() as db:
                db.execute("DROP TABLE blueprints")
            blueprints.ensure_builtin_books_and_blueprints()
            with wb.transaction() as db:
                tbls = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            self.assertIn("blueprint_books", tbls)
            self.assertIn("blueprints", tbls)

            # Cap <= 256 (fill to exact cap then insert one new key; oldest evicted)
            with blueprints._BUILTIN_SEEDED_LOCK:
                blueprints._BUILTIN_SEEDED_CACHE.clear()
                for i in range(256):
                    blueprints._BUILTIN_SEEDED_CACHE[f"db-{i}"] = ((i, i), ("k",))
            blueprints.ensure_builtin_books_and_blueprints()
            with blueprints._BUILTIN_SEEDED_LOCK:
                self.assertLessEqual(len(blueprints._BUILTIN_SEEDED_CACHE), 256)
                self.assertNotIn("db-0", blueprints._BUILTIN_SEEDED_CACHE)

    def test_workbench_discover_and_status_caps_and_icon_copy_safe(self) -> None:
        now_m = time.monotonic()
        with wb._DISCOVER_LOCK:
            for i in range(80):
                wb._DISCOVER_CACHE[f"d-{i}"] = (now_m, [])
                wb._LAST_DISCOVERY_STATUS[f"s-{i}"] = {"adb": {"status": "ok"}}
        with mock.patch.object(wb, "_discover_devices_impl", return_value=[]):
            wb.discover_devices(force=True)
        with wb._DISCOVER_LOCK:
            wb._cap_discovery_status_locked("new-status")
            wb._LAST_DISCOVERY_STATUS["new-status"] = {"adb": {"status": "ok"}}
            self.assertLessEqual(len(wb._DISCOVER_CACHE), 64)
            self.assertLessEqual(len(wb._LAST_DISCOVERY_STATUS), 64)
            self.assertIn("new-status", wb._LAST_DISCOVERY_STATUS)
            self.assertNotIn("s-0", wb._LAST_DISCOVERY_STATUS)

        ic1 = wb._icon_registry_names()
        ic1["com.example.injected"] = "Injected"
        ic2 = wb._icon_registry_names()
        self.assertNotIn("com.example.injected", ic2)

    def test_validator_live_vs_offline_fingerprint_and_version_decisions(self) -> None:
        fake_defs = {
            "demo_app": {
                "id": "demo_app",
                "name": "Demo App",
                "package": "com.example.demo",
                "platform": "android",
                "version": "1.0.0",
                "actions": [{"id": "open_home", "label": "Open Home", "fields": []}],
                "session_fields": [],
                "needs_journal": False,
                "requires_account": False,
            }
        }
        fake_dev = {
            "id": "dev-1",
            "alias": "Pixel Test",
            "label": "Pixel Test",
            "model": "Pixel 8",
            "serial": "SERIAL123",
            "platform": "android",
            "origin_provenance": "adb_discovery",
            "state": "device",
            "transport": "usb",
            "details": {
                "installed_apps": {"com.example.demo": {"version": "1.0.0"}},
                "packages": [{"package": "com.example.demo", "version": "1.0.0"}],
            },
            "apps": {"com.example.demo": {"version": "1.0.0"}},
        }
        scenario = {
            "id": "scn-eq-1",
            "name": "Equivalence Test",
            "revision": 1,
            "nodes": [{
                "id": "n1",
                "kind": "action",
                "app_id": "demo_app",
                "action_id": "open_home",
                "device_id": "dev-1",
                "inputs": {},
            }],
            "edges": [],
        }
        with (
            mock.patch.object(action_catalog, "definitions", return_value=fake_defs),
            mock.patch.object(action_catalog, "app_state_models", return_value={}),
            mock.patch.object(wb, "devices", return_value=[fake_dev]),
            mock.patch.object(
                wb,
                "appium_health",
                return_value={
                    "reachable": True,
                    "ready": True,
                    "checked": "2027-01-01T00:00:00.000+00:00",
                    "version": "2.15.0",
                    "message": "The server is ready to accept new connections",
                },
            ),
        ):
            offline = val_mod.validate_scenario(scenario, require_live_devices=False)
            live = val_mod.validate_scenario(scenario, require_live_devices=True)
        self.assertEqual(offline["fingerprint"], live["fingerprint"])
        self.assertEqual(offline["version_decisions"], live["version_decisions"])


class TestMacLauncherKeystoneFixes(unittest.TestCase):
    def test_lf_only_and_venv_candidate_order(self) -> None:
        cmd_path = REPO_ROOT / "Start-Canvas-Mac.command"
        rc4_path = REPO_ROOT / "scripts" / "mac_launch_rc4.sh"
        for p in (cmd_path, rc4_path):
            raw = p.read_bytes()
            self.assertNotIn(b"\r", raw, f"CR byte found in {p.name}")
        rc4_text = rc4_path.read_text(encoding="utf-8")
        idx_venv = rc4_text.find("${HOME}/.local/share/puma-canvas-node/venv/bin/python")
        idx_dotvenv = rc4_text.find("${HOME}/.local/share/puma-canvas-node/.venv/bin/python")
        self.assertGreater(idx_venv, -1)
        self.assertGreater(idx_dotvenv, -1)
        self.assertLess(idx_venv, idx_dotvenv)

    def test_command_injects_version_tag_data_dir_and_respects_override(self) -> None:
        bash = _find_git_bash()
        if not bash:
            self.skipTest("Git Bash not available.")
        cmd_src = REPO_ROOT / "Start-Canvas-Mac.command"
        rc4_src = REPO_ROOT / "scripts" / "mac_launch_rc4.sh"
        for p in (cmd_src, rc4_src):
            proc = subprocess.run([bash, "-n", _to_bash_path(p, bash)], capture_output=True, text=True, timeout=15)
            self.assertEqual(proc.returncode, 0, proc.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "ws"
            repo = parent / "canvas-rc7"
            scripts = repo / "scripts"
            scripts.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cmd_src, repo / "Start-Canvas-Mac.command")
            _write_lf(repo / "VERSION", "0.9.0-rc.7\n")
            _write_lf(scripts / "mac_launch_rc4.sh", "#!/usr/bin/env bash\nprintf '%s\\n' \"$@\"\n")
            os.chmod(scripts / "mac_launch_rc4.sh", 0o755)

            # Prepend Git usr/bin so dirname/sed/tr resolve even when host PATH omits MSYS2 tools.
            bash_env = dict(os.environ)
            if os.name == "nt":
                usr_bin = str(Path(bash).resolve().parent.parent / "usr" / "bin")
                if not Path(usr_bin).is_dir():
                    usr_bin = str(Path(bash).resolve().parent)
                bash_env["PATH"] = f"{usr_bin}{os.pathsep}{bash_env.get('PATH', '')}"

            # Default invocation injects ../canvas-rc7-data
            p_def = subprocess.run(
                [bash, _to_bash_path(repo / "Start-Canvas-Mac.command", bash), "--check-only"],
                env=bash_env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(p_def.returncode, 0, p_def.stderr)
            args_def = p_def.stdout.splitlines()
            self.assertEqual(args_def[0], "--data-dir")
            self.assertTrue(args_def[1].endswith("/canvas-rc7-data"), args_def)
            self.assertIn("--check-only", args_def)

            # Explicit --data-dir is preserved without injection
            p_exp = subprocess.run(
                [bash, _to_bash_path(repo / "Start-Canvas-Mac.command", bash), "--data-dir", "/tmp/custom-d", "--check-only"],
                env=bash_env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(p_exp.returncode, 0, p_exp.stderr)
            self.assertEqual(p_exp.stdout.splitlines(), ["--data-dir", "/tmp/custom-d", "--check-only"])

            # Explicit --data-dir=... is also preserved without injection
            p_eq = subprocess.run(
                [bash, _to_bash_path(repo / "Start-Canvas-Mac.command", bash), "--data-dir=/tmp/custom-eq"],
                env=bash_env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(p_eq.returncode, 0, p_eq.stderr)
            self.assertEqual(p_eq.stdout.splitlines(), ["--data-dir=/tmp/custom-eq"])


if __name__ == "__main__":
    unittest.main()
