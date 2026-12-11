"""Offline regression tests: real temporary files/SQLite, no services or network."""
import ast
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import socket
import sqlite3
import stat
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch


BACKEND = Path(__file__).resolve().parents[1]
SOURCE = BACKEND / "proxy115.py"


def load_backend():
    spec = importlib.util.spec_from_file_location("storage_safety_backend", SOURCE)
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, "argv", [str(SOURCE)]), \
            patch.object(sys, "path", [str(BACKEND)] + sys.path), \
            patch.object(sys, "dont_write_bytecode", True), \
            patch.dict(os.environ):
        spec.loader.exec_module(module)
    return module


class StorageSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = load_backend()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        plaintext = patch.object(self.backend, "ALLOW_CLI_PLAINTEXT_CONFIG", True)
        plaintext.start()
        self.addCleanup(plaintext.stop)
        diagnostics = patch.object(self.backend, "DIAGNOSTIC_LOG_FILE",
                                   str(self.root / "diagnostics.jsonl"))
        diagnostics.start()
        self.addCleanup(diagnostics.stop)
        # Fail closed if a future code change accidentally tries any network I/O.
        for target in ("socket.create_connection", "socket.socket.connect",
                       "socket.socket.connect_ex", "socket.socket.bind"):
            blocker = patch(target, side_effect=AssertionError("network forbidden"))
            blocker.start()
            self.addCleanup(blocker.stop)

    def test_concurrent_save_keeps_complete_json_and_cleans_temps(self):
        path = self.root / "secret.json"
        self.backend.save_secret_config(path, {"writer": -1, "payload": "初始"})
        start = threading.Barrier(9)
        done = threading.Event()
        payloads = [{"writer": i, "payload": "秘密" * 2048} for i in range(8)]

        def writer(i):
            start.wait(timeout=10)
            for _ in range(12):
                self.backend.save_secret_config(path, payloads[i])

        def reader():
            start.wait(timeout=10)
            count = 0
            while not done.is_set():
                value = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn(value, payloads + [{"writer": -1, "payload": "初始"}])
                count += 1
            return count

        with ThreadPoolExecutor(max_workers=9) as pool:
            reading = pool.submit(reader)
            writers = [pool.submit(writer, i) for i in range(8)]
            try:
                for future in writers:
                    future.result(timeout=30)
            finally:
                done.set()
            self.assertGreater(reading.result(timeout=10), 0)
        self.assertIn(json.loads(path.read_text(encoding="utf-8")), payloads)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_temp_is_private_at_creation_and_target_is_private(self):
        path = self.root / "secret.json"
        path.write_text("old", encoding="utf-8")
        path.chmod(0o644)
        dump = json.dump
        seen = []

        def inspect_dump(data, stream, **kwargs):
            self.assertEqual(stat.S_IMODE(os.fstat(stream.fileno()).st_mode), 0o600)
            self.assertEqual(Path(stream.name).parent, path.parent)
            seen.append(stream.name)
            return dump(data, stream, **kwargs)

        previous_umask = os.umask(0)
        try:
            with patch.object(self.backend.json, "dump", side_effect=inspect_dump):
                self.backend.save_secret_config(path, {"token": "test-only"})
                self.backend.save_secret_config(path, {"token": "test-only-2"})
        finally:
            os.umask(previous_umask)
        self.assertEqual(len(set(seen)), 2)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_failed_serialization_preserves_old_file_and_removes_temp(self):
        path = self.root / "secret.json"
        self.backend.save_secret_config(path, {"old": True})
        before = path.read_bytes()
        with self.assertRaises(TypeError):
            self.backend.save_secret_config(path, {"partial": "written", "bad": object()})
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(self.root.iterdir()), [path])

    def test_failed_replace_or_sync_preserves_old_file_and_foreign_temp(self):
        path = self.root / "secret.json"
        self.backend.save_secret_config(path, {"old": True})
        before = path.read_bytes()
        foreign = Path(str(path) + ".tmp")
        foreign.write_text("other writer", encoding="utf-8")
        for operation in ("replace", "fsync"):
            with self.subTest(operation=operation):
                with patch.object(self.backend.os, operation, side_effect=OSError("injected")):
                    with self.assertRaises(OSError):
                        self.backend.save_secret_config(path, {"new": True})
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(foreign.read_text(encoding="utf-8"), "other writer")
                self.assertEqual(set(self.root.iterdir()), {path, foreign})

    def test_job_failure_does_not_remove_foreign_legacy_temp(self):
        for name, persist in (("AUTO_CONFIG_FILE", self.backend._persist_auto_job),
                              ("WATCH_CONFIG_FILE", self.backend._persist_watch_job)):
            with self.subTest(config=name):
                path = self.root / name
                foreign = Path(str(path) + ".tmp")
                foreign.write_text("not ours", encoding="utf-8")
                with patch.object(self.backend, name, str(path)), \
                        patch.object(self.backend, "save_secret_config", side_effect=OSError("injected")):
                    persist(True, {"cookie": "test-only"})
                self.assertEqual(foreign.read_text(encoding="utf-8"), "not ours")

    def database_cases(self):
        return (("ORGANIZER_DB_FILE", self.backend._organizer_db, "file_index"),
                ("NOTIFY_DB_FILE", self.backend._notify_db, "notices"))

    def test_databases_reinitialize_after_same_path_recreation(self):
        for name, opener, table in self.database_cases():
            with self.subTest(database=name), patch.object(self.backend, name, str(self.root / name)):
                for generation in range(3):
                    if generation:
                        (self.root / name).unlink()
                    with opener() as db:
                        db.execute("SELECT * FROM " + table).fetchall()
                        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],
                                         self.backend._DB_SCHEMA_VERSION)
                        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                        self.assertEqual(db.execute("PRAGMA synchronous").fetchone()[0], 1)

    def test_every_connection_reads_version_without_repeating_schema(self):
        for name, opener, _ in self.database_cases():
            init_name = ("_init_organizer_schema" if name == "ORGANIZER_DB_FILE"
                         else "_init_notify_schema")
            with self.subTest(database=name), patch.object(self.backend, name, str(self.root / name)), \
                    patch.object(self.backend, init_name, wraps=getattr(self.backend, init_name)) as init:
                with opener():
                    pass
                with opener() as db:
                    db.execute("PRAGMA user_version = 0")
                with opener():
                    pass
                self.assertEqual(init.call_count, 2)

    def test_concurrent_database_schema_initialization(self):
        for name, opener, table in self.database_cases():
            with self.subTest(database=name), patch.object(self.backend, name, str(self.root / name)):
                start = threading.Barrier(6)

                def query(_):
                    start.wait(timeout=10)
                    with opener() as db:
                        return db.execute("SELECT COUNT(*) FROM " + table).fetchone()[0]

                with ThreadPoolExecutor(max_workers=6) as pool:
                    self.assertEqual(list(pool.map(query, range(6))), [0] * 6)

    def test_connection_context_commits_rolls_back_and_closes(self):
        for name, opener, _ in self.database_cases():
            with self.subTest(database=name), patch.object(self.backend, name, str(self.root / name)):
                with opener() as db:
                    db.execute("CREATE TABLE safety_probe (value TEXT)")
                    db.execute("INSERT INTO safety_probe VALUES ('committed')")
                with self.assertRaises(sqlite3.ProgrammingError):
                    db.execute("SELECT 1")
                with self.assertRaisesRegex(RuntimeError, "rollback"):
                    with opener() as failed:
                        failed.execute("INSERT INTO safety_probe VALUES ('not committed')")
                        raise RuntimeError("rollback")
                with self.assertRaises(sqlite3.ProgrammingError):
                    failed.execute("SELECT 1")
                with opener() as check:
                    self.assertEqual([row[0] for row in check.execute("SELECT value FROM safety_probe")],
                                     ["committed"])

    def test_initialization_failure_closes_connection_and_can_retry(self):
        path = str(self.root / "broken.db")
        db = self.backend._open_db(path)
        with patch.object(self.backend, "_open_db", return_value=db):
            with self.assertRaisesRegex(RuntimeError, "schema failed"):
                self.backend._schema_db(path, Mock(side_effect=RuntimeError("schema failed")))
        with self.assertRaises(sqlite3.ProgrammingError):
            db.execute("SELECT 1")
        with patch.object(self.backend, "NOTIFY_DB_FILE", path):
            with self.backend._notify_db() as retried:
                retried.execute("SELECT * FROM notices")

    def test_config_entrypoints_lock_load_and_preserve_masked_secrets(self):
        cases = (("NOTIFY_CONFIG_FILE", "_load_notify_config", "_save_notify_config", "spt"),
                 ("AI_CONFIG_FILE", "_load_ai_config", "_save_ai_config", "api_key"),
                 ("MEDIA_HOOK_CONFIG_FILE", "_load_media_hook_config", "_save_media_hook_config", "token"))
        for path_name, load_name, save_name, secret in cases:
            with self.subTest(config=path_name), \
                    patch.object(self.backend, path_name, str(self.root / path_name)):
                path = self.root / path_name
                self.backend.save_secret_config(path, {secret: "test-only"})
                lock = self.backend._secret_config_lock(path)
                load = getattr(self.backend, load_name)

                def probe_lock():
                    acquired = lock.acquire(blocking=False)
                    if acquired:
                        lock.release()
                    return acquired

                def checked_load():
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        self.assertFalse(pool.submit(probe_lock).result(timeout=5))
                    return load()

                with patch.object(self.backend, load_name, side_effect=checked_load) as reading:
                    saved = getattr(self.backend, save_name)({secret: "••••"})
                reading.assert_called_once()
                self.assertEqual(saved[secret], "test-only")
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))[secret], "test-only")

    def test_different_paths_can_write_independently(self):
        barrier = threading.Barrier(2)
        dump = json.dump

        def overlapping_dump(data, stream, **kwargs):
            barrier.wait(timeout=10)
            return dump(data, stream, **kwargs)

        with patch.object(self.backend.json, "dump", side_effect=overlapping_dump):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(self.backend.save_secret_config, self.root / str(i), {"i": i})
                           for i in range(2)]
                for future in futures:
                    future.result(timeout=15)
        for i in range(2):
            self.assertEqual(json.loads((self.root / str(i)).read_text()), {"i": i})

    def test_organize_stops_before_remote_work_when_batch_cannot_be_written(self):
        p = self.backend
        item = self.organize_fixture()
        with patch.object(p, "UNDO_LOG_PATH", str(self.root / "undo.json")), \
                patch.object(p, "_undo_write", return_value=False), \
                patch.object(p, "_ensure_115_folder") as folder, \
                patch.object(p, "_115_json") as request:
            with self.assertRaisesRegex(ValueError, "无法创建整理撤销记录"):
                p.organize_tmdb_items("", [item], "20", "30", record_failures=False)
            folder.assert_not_called()
            request.assert_not_called()

    def organize_fixture(self):
        return {"fid": "1", "media_type": "movie", "source_cid": "10",
                "original": "old.mkv", "new_name": "new.mkv", "matched_title": "Fixture"}

    def test_organize_does_not_send_request_when_file_intent_write_fails(self):
        p = self.backend
        item = self.organize_fixture()
        real_write = p._undo_write

        def fail_on_intent(batches):
            if any(batch.get("items") for batch in batches):
                return False
            return real_write(batches)

        with patch.object(p, "UNDO_LOG_PATH", str(self.root / "undo.json")), \
                patch.object(p, "_undo_write", side_effect=fail_on_intent), \
                patch.object(p, "_ensure_115_folder", return_value=("21", "Fixture")), \
                patch.object(p, "_list_115_dir", return_value=[{"fid": "1", "n": "old.mkv"}]), \
                patch.object(p, "_115_json") as request:
            result = p.organize_tmdb_items("", [item], "20", "30", record_failures=False)
            self.assertEqual(result["failed"], 1)
            self.assertIn("撤销记录", result["results"][0]["message"])
            request.assert_not_called()

    def test_unknown_remote_result_keeps_intent_even_if_retry_is_rejected(self):
        p = self.backend
        for error, retained in ((TimeoutError("fixture timeout"), True),
                                (p._115MutationRejected("fixture rejection"), False)):
            with self.subTest(error=error):
                path = self.root / "undo.json"
                with patch.object(p, "UNDO_LOG_PATH", str(path)), \
                        patch.object(p, "_ensure_115_folder", return_value=("21", "Fixture")), \
                        patch.object(p, "_list_115_dir", return_value=[{"fid": "1", "n": "old.mkv"}]), \
                        patch.object(p, "_115_json", side_effect=[
                            error, p._115MutationRejected("fixture second rejection")]) as request, \
                        patch.object(p, "_locate_115_file", return_value=None), \
                        patch.object(p.SERVER_STOPPING, "wait", return_value=False):
                    result = p.organize_tmdb_items("", [self.organize_fixture()], "20", "30",
                                                   record_failures=False)
                    self.assertEqual(result["failed"], 1)
                    self.assertEqual(request.call_count, 2 if retained else 1)
                    batches = p._read_undo_log()
                    if retained:
                        self.assertTrue(result["results"][0]["partial"])
                        self.assertEqual(batches[0]["items"][0]["partial"], "planned")
                        with patch.object(p, "_locate_115_file", side_effect=[
                                None, {"cid": "10", "name": "old.mkv"}]):
                            undone = p.undo_tmdb_batch("", result["batch_id"])
                        self.assertEqual(undone["success"], 1)
                        self.assertEqual(request.call_count, 2)
                    else:
                        self.assertEqual(batches, [])

    def test_subtitle_write_requires_a_saved_intent(self):
        p = self.backend
        subtitle = {"fid": "2", "original": "old.srt", "suffix": "", "ext": ".srt"}
        with patch.object(p, "UNDO_LOG_PATH", str(self.root / "undo.json")), \
                patch.object(p, "_sidecar_subtitles", return_value=[subtitle]), \
                patch.object(p, "_115_json") as request:
            batch = p._undo_batch_open()
            with patch.object(p, "_undo_write", return_value=False):
                result = p._rename_sidecars("", "10", "old.mkv", "new.mkv", "20",
                                            undo_batch_id=batch)
            self.assertEqual(result[0]["state"], 0)
            self.assertIn("撤销记录", result[0]["message"])
            request.assert_not_called()

    def test_corrupt_undo_log_is_preserved(self):
        p = self.backend
        path = self.root / "undo.json"
        path.write_text("{invalid", encoding="utf-8")
        with patch.object(p, "UNDO_LOG_PATH", str(path)):
            with self.assertRaisesRegex(ValueError, "无法读取整理撤销记录"):
                p._undo_batch_open()
        self.assertEqual(path.read_text(encoding="utf-8"), "{invalid")

    def test_embedded_fixed_port_and_cli_fallback(self):
        # Execute the actual main block with a fake server, stopping before workers/DB setup.
        # No real socket or service is opened, and no application data directory is touched.
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"), filename=str(SOURCE))
        main = next(node for node in tree.body if isinstance(node, ast.If)
                    and ast.unparse(node.test) == "__name__ == '__main__'")
        main_code = compile(ast.Module(body=main.body, type_ignores=[]), str(SOURCE), "exec")

        class Bound(Exception):
            pass

        for embedded in (True, False):
            for occupied in (True, False):
                with self.subTest(embedded=embedded, occupied=occupied):
                    attempts = []

                    def bind(address, handler):
                        attempts.append(address)
                        if occupied and (embedded or address[1] == 8090):
                            raise OSError("occupied")
                        return object()

                    namespace = dict(vars(self.backend))
                    namespace.update(PORT=8090, BASE_DIR=str(self.root),
                                     ALLOWED_ORIGINS=self.backend._build_allowed_origins(8090),
                                     LocalHTTPServer=bind, print=Mock(),
                                     _load_persisted_diagnostics=Mock(), _record_diagnostic=Mock(),
                                     _organizer_db=Mock(side_effect=Bound))
                    with patch.dict(os.environ):
                        os.environ.pop("CK115_EMBEDDED", None)
                        if embedded:
                            os.environ["CK115_EMBEDDED"] = "1"
                        if embedded and occupied:
                            with self.assertRaises(SystemExit) as exited:
                                exec(main_code, namespace)
                            self.assertEqual(exited.exception.code, 1)
                        else:
                            with self.assertRaises(Bound):
                                exec(main_code, namespace)
                    expected = [("127.0.0.1", 8090)]
                    if occupied and not embedded:
                        expected.append(("127.0.0.1", 8091))
                    self.assertEqual(attempts, expected)
                    active_port = expected[-1][1]
                    self.assertEqual(namespace["ALLOWED_ORIGINS"],
                                     self.backend._build_allowed_origins(active_port))
                    self.assertEqual(list(self.root.iterdir()), [])
        self.assertNotIn("actual_port.txt", SOURCE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
