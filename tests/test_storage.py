import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("summary_storage", Path(__file__).resolve().parents[1] / "plugin/storage.py")
storage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(storage)


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = storage.SummaryStore(self.temp.name)
        self.key = (0, 42, -100, 0)
        self.result = dict(key=self.key, title="Сводка непрочитанных", text="Решили встретиться 👋 [12]",
                           sources={12: "12: встреча"}, count=400, detailed=False)

    def test_survives_new_store_and_keeps_all_summaries(self):
        first = self.store.save(self.result)
        second = self.store.save(dict(self.result, text="Второй результат"))
        reopened = storage.SummaryStore(self.temp.name)
        self.assertEqual(reopened.load(self.key, first["id"])["text"], self.result["text"])
        self.assertEqual(reopened.load(self.key, first["id"])["sources"], {12: "12: встреча"})
        records, damaged = reopened.list(self.key)
        self.assertEqual([item["id"] for item in records], [second["id"], first["id"]])
        self.assertEqual(damaged, 0)
        self.assertNotIn("text", records[0])
        self.assertEqual(os.stat(self.store._path(self.key, first["id"])).st_mode & 0o777, 0o600)

    def test_delete_one_persists_without_affecting_others(self):
        first, second = self.store.save(self.result), self.store.save(self.result)
        self.store.delete(self.key, first["id"])
        self.store.delete(self.key, first["id"])
        reopened = storage.SummaryStore(self.temp.name)
        self.assertEqual([r["id"] for r in reopened.list(self.key)[0]], [second["id"]])
        with self.assertRaises(FileNotFoundError):
            reopened.load(self.key, first["id"])

    def test_separates_account_user_chat_and_topic(self):
        result = self.store.save(self.result)
        for key in [(1,42,-100,0), (0,43,-100,0), (0,42,-101,0), (0,42,-100,7)]:
            self.assertEqual(self.store.list(key), ([], 0))
            self.store.delete(key, result["id"])
            with self.assertRaises(FileNotFoundError):
                self.store.load(key, result["id"])
        self.assertEqual(self.store.load(self.key, result["id"])["key"], self.key)

    def test_failed_atomic_replace_preserves_previous_record(self):
        result = self.store.save(self.result)
        with patch.object(storage.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.save(dict(result, text="Incomplete"))
        self.assertEqual(self.store.load(self.key, result["id"])["text"], self.result["text"])
        self.assertFalse(list(Path(self.temp.name).rglob(".writing-*")))

    def test_corrupt_record_does_not_hide_other_records_or_get_deleted(self):
        good, bad = self.store.save(self.result), self.store.save(self.result)
        path = Path(self.store._path(self.key, bad["id"]))
        path.write_text("{broken")
        records, damaged = self.store.list(self.key)
        self.assertEqual([r["id"] for r in records], [good["id"]])
        self.assertEqual(damaged, 1)
        self.assertTrue(path.exists())

    def test_rejects_traversal_and_mismatched_scope_in_file(self):
        with self.assertRaises(ValueError):
            self.store.delete(self.key, "../outside")
        result = self.store.save(self.result)
        path = Path(self.store._path(self.key, result["id"]))
        content = json.loads(path.read_text())
        content["key"][1] = 43
        path.write_text(json.dumps(content))
        with self.assertRaises(ValueError):
            self.store.load(self.key, result["id"])
