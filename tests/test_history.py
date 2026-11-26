import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("summary_history", ROOT / "plugin/history.py")
history = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = history
spec.loader.exec_module(history)


def message(mid, text=None, **kwargs):
    return dict(id=mid, text=f"Сообщение {mid}" if text is None else text,
                date=1700000000 + mid, author="Анна", **kwargs)


class HistoryTests(unittest.TestCase):
    def test_thousands_of_unread_not_only_the_loaded_page(self):
        window = history.HistoryWindow(lower=500, upper=5000)
        for start in range(5000, 500, -100):
            window.accept([message(mid) for mid in range(start, max(500, start - 100), -1)])
        self.assertFalse(window.done)
        window.accept([])
        self.assertTrue(window.done)
        self.assertEqual([m["id"] for m in window.chronological()], list(range(501, 5001)))

    def test_snapshot_excludes_new_messages_and_already_read(self):
        window = history.HistoryWindow(lower=10, upper=15)
        window.accept([message(mid) for mid in range(18, 8, -1)])
        self.assertEqual(list(window.messages), [15, 14, 13, 12, 11])
        self.assertTrue(window.done)

    def test_short_pages_and_gaps_are_not_end_of_history(self):
        window = history.HistoryWindow(lower=10, upper=1000)
        window.accept([message(1000), message(999)])
        self.assertFalse(window.done)
        window.accept([message(100), message(50)])
        self.assertFalse(window.done)
        window.accept([])
        self.assertEqual([m["id"] for m in window.chronological()], [50, 100, 999, 1000])

    def test_duplicate_pages_cannot_loop_forever(self):
        window = history.HistoryWindow(upper=10)
        page = [message(10), message(9)]
        window.accept(page)
        with self.assertRaisesRegex(RuntimeError, "HISTORY_STALLED"):
            window.accept(page)

    def test_overlapping_page_deduplicates_and_keeps_progress(self):
        window = history.HistoryWindow(upper=10)
        window.accept([message(10), message(9)])
        window.accept([message(9), message(8)])
        self.assertEqual(len(window.messages), 3)
        self.assertEqual(window.cursor, 8)

    def test_latest_limit_counts_media_as_messages(self):
        window = history.HistoryWindow(limit=3)
        window.accept([message(20, ""), message(19, ""), message(18), message(17)])
        self.assertEqual([m["id"] for m in window.chronological()], [18, 19, 20])
        self.assertTrue(window.done)

    def test_anchor_is_included_and_older_messages_are_excluded(self):
        window = history.HistoryWindow(lower=14, upper=20)
        window.accept([message(mid) for mid in range(20, 10, -1)])
        self.assertEqual([m["id"] for m in window.chronological()], list(range(15, 21)))

    def test_first_page_freezes_unknown_top(self):
        window = history.HistoryWindow()
        window.accept([message(50), message(49)])
        window.accept([message(51), message(48)])
        self.assertEqual(window.upper, 50)
        self.assertNotIn(51, window.messages)

    def test_empty_media_service_counts_and_long_text(self):
        long_text = "Русский текст 👋 " * 10000
        blocks, skipped = history.source_blocks([
            message(1, long_text, reply=7), message(2, ""), message(3, "Сервис", service=True)])
        self.assertEqual(blocks[0]["text"], long_text.strip())
        self.assertIn("ответ на [7]", blocks[0]["label"])
        self.assertEqual(skipped, {"media": 1, "service": 1})

    def test_snapshot_is_immutable_and_account_scoped(self):
        a = history.UnreadSnapshot(0, 42, -100, 5, 10, 20, 7)
        b = history.UnreadSnapshot(1, 43, -100, 5, 10, 20, 7)
        self.assertNotEqual(a, b)
        with self.assertRaises(AttributeError):
            a.read_max = 20


if __name__ == "__main__":
    unittest.main()
