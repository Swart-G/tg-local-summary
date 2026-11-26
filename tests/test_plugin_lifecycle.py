"""Exercise production lifecycle methods with framework boundaries replaced by small fakes."""
import ast
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from test_history import history, ROOT
from test_storage import storage


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.users = {0: 42, 1: 43}
        self.cancels = []
        accounts = SimpleNamespace(getInstance=lambda account: SimpleNamespace(
            getClientUserId=lambda: self.users[account]))
        namespace = dict(BasePlugin=object, UserConfig=accounts, re=re,
            run_on_queue=lambda fn: fn(), run_on_ui_thread=lambda fn: fn(),
            System=SimpleNamespace(identityHashCode=id),
            Process=SimpleNamespace(myUid=lambda: 10042),
            ConnectionsManager=SimpleNamespace(getInstance=lambda account: SimpleNamespace(
                cancelRequest=lambda request, notify: self.cancels.append((account, request)))))
        tree = ast.parse((ROOT / "plugin/local_summary.plugin").read_text())
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "LocalSummaryPlugin")
        exec(compile(ast.Module(body=[cls], type_ignores=[]), "production_plugin", "exec"), namespace)
        self.plugin = namespace["LocalSummaryPlugin"]()
        self.plugin.active = True
        self.plugin.snapshots = {}
        self.snapshot = history.UnreadSnapshot(0, 42, -100, 0, 10, 50, 30)
        self.plugin.pending = dict(snapshot=self.snapshot, token="new", sequence=2, status="", text_view=None)

    def event(self, uid=10042, token="new", sequence=3):
        data = SimpleNamespace(getString=lambda key, default="": token if key == "request_id" else "progress",
                               getInt=lambda key, default=0: sequence)
        return SimpleNamespace(sendingUid=uid, getData=lambda: data, what=101)

    def test_capture_precedes_client_read_updates(self):
        fragment = object()
        current = [self.snapshot]
        self.plugin._snapshot = lambda fragment, creating=False: current[0]
        self.plugin._capture(fragment)
        current[0] = history.UnreadSnapshot(0, 42, -100, 0, 50, 50, 0)
        self.assertEqual(self.plugin.snapshots[id(fragment)].count, 30)
        self.assertEqual(self.plugin.snapshots[id(fragment)].read_max, 10)

    def test_wrong_uid_cannot_update_result(self):
        self.plugin._event(self.event(uid=999))
        self.assertEqual(self.plugin.pending["sequence"], 2)

    def test_old_nonce_does_not_cancel_new_job(self):
        self.plugin._event(self.event(token="old"))
        self.assertEqual(self.plugin.pending["token"], "new")
        self.assertEqual(self.plugin.pending["status"], "")

    def test_duplicate_sequence_is_ignored(self):
        self.plugin._event(self.event(sequence=2))
        self.assertEqual(self.plugin.pending["status"], "")
        self.plugin._event(self.event(sequence=3))
        self.assertEqual(self.plugin.pending["status"], "progress")

    def test_logging_out_rejects_pending_events(self):
        self.users[0] = 99
        cancelled = []
        self.plugin._cancel = lambda: cancelled.append(True)
        self.plugin._event(self.event())
        self.assertEqual(cancelled, [True])
        self.assertEqual(self.plugin.pending["status"], "")

    def test_cancellation_releases_state_even_if_engine_has_died(self):
        def broken(*args):
            raise RuntimeError("dead binder")
        self.plugin.engine = SimpleNamespace(cancel=broken)
        self.plugin.pending.update(request=17, timeout=None, dialog=None, path=None)
        self.plugin._cancel()
        self.assertIsNone(self.plugin.pending)
        self.assertEqual(self.cancels, [(0, 17)])

    def test_engine_completion_is_saved_and_can_be_reopened(self):
        with tempfile.TemporaryDirectory() as root:
            self.plugin.store = storage.SummaryStore(root)
            self.plugin.results = {}
            self.plugin.pending.update(fragment=object(), mode="unread", detailed=True,
                window=SimpleNamespace(chronological=lambda: [{"id": 11}, {"id": 50}]),
                skipped={"media": 0, "service": 0}, text_count=2, ids={11: "11: source"},
                timeout=None, dialog=None, path=None)
            shown = []
            self.plugin._is_visible = lambda *_: True
            self.plugin._show_result = lambda fragment, result: shown.append(result)
            data = SimpleNamespace(getString=lambda key, default="": "new" if key == "request_id" else "Итог [11]",
                                   getInt=lambda key, default=0: 3)
            self.plugin._event(SimpleNamespace(sendingUid=10042, what=103, getData=lambda: data))
            self.assertIsNone(self.plugin.pending)
            self.assertEqual(len(shown), 1)
            reopened = storage.SummaryStore(root).load(self.plugin._key(self.snapshot), shown[0]["id"])
            self.assertEqual(reopened["body"], "Итог [11]")
            self.assertEqual(reopened["sources"], {11: "11: source"})
            self.assertTrue(reopened["detailed"])
            self.assertEqual(self.plugin.results, {})

    def test_result_cannot_be_opened_in_another_account_or_topic(self):
        for snapshot in (history.UnreadSnapshot(1, 43, -100, 0, 0, 0, 0),
                         history.UnreadSnapshot(0, 42, -100, 7, 0, 0, 0)):
            self.plugin._snapshot = lambda fragment: snapshot
            # No Android UI objects exist in this test: any attempt to create one fails.
            self.plugin._show_result(object(), dict(key=self.plugin._key(self.snapshot)))


if __name__ == "__main__":
    unittest.main()
