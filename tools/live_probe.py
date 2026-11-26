"""Headless production-adapter integration test; actual chat text never leaves the phone/logs."""
from android.util import Log


class LiveSummaryProbe(BasePlugin, SummaryAdapter):
    def on_plugin_load(self):
        self.active, self.pending, self.engine = True, None, None
        self.snapshots, self.results = {}, {}
        self.store = SummaryStore(os.path.join(str(ApplicationLoader.applicationContext
            .getCacheDir().getAbsolutePath()), "local_summary_live_probe"))
        self.main = Handler(Looper.getMainLooper())
        run_on_ui_thread(self._test)

    def _report(self, **data):
        Log.i("LocalSummaryLive", json.dumps(data, ensure_ascii=False))

    def _test(self):
        try:
            fragment = get_last_fragment()
            if not hasattr(fragment, "getDialogId"):
                launch = find_class("org.telegram.ui.LaunchActivity")
                stack = launch.mainFragmentsStack
                fragment = next(stack.get(i) for i in range(stack.size() - 1, -1, -1)
                    if str(stack.get(i).getClass().getName()) == "org.telegram.ui.ChatActivity")
            snapshot = self._snapshot(fragment)
            view = self._text_view(fragment.getParentActivity(), "**Проверка 👋**: русский текст")
            assert str(view.getText()) == "Проверка 👋: русский текст"
            self._report(native_text_view="PASS")
            import gc
            saved = None
            for plugin in gc.get_objects():
                if type(plugin).__name__ == "LocalSummaryPlugin" and getattr(plugin, "active", False):
                    saved = plugin.snapshots.get(plugin._identity(fragment))
                    self._report(unread_snapshot_captured=bool(saved),
                        unread_at_open=saved.count if saved else 0,
                        boundary_preserved_after_read=bool(saved and saved.count > 0 and snapshot.read_max > saved.read_max))
            if LIVE_MODE == "unread":
                snapshot = saved if saved and saved.count > 0 else snapshot
                assert snapshot.count > 0, "NO_UNREAD_SNAPSHOT"
            self._report(state="START", topic=bool(snapshot.topic), mode=LIVE_MODE,
                         unreadCount=snapshot.count if LIVE_MODE == "unread" else None)
            self._begin(fragment, snapshot, LIVE_MODE, 100 if LIVE_MODE == "latest" else None)
        except Exception as error:
            self._report(suite="FAIL", error=type(error).__name__ + ": " + str(error))

    def _show_progress(self):
        pass

    def _notice(self, text):
        self._report(notice=text)

    def _status(self, text):
        if self.pending:
            self.pending["status"] = text
            self._report(state=text, messages=len(self.pending["window"].messages))

    def _is_visible(self, *args):
        return True

    def _show_result(self, fragment, result):
        self._report(suite="PASS", outputCharacters=len(result["text"]),
                     sources=len(result["sources"]), coverage=result["text"].split("\n", 2)[:2])
        self.results.clear()
        self.store.delete(result["key"], result["id"])
        if self.engine:
            self.engine.close()
            self.engine = None

    def _fail(self, token, text):
        self._report(suite="FAIL", error=text)
        self._cancel_if(token)

    def on_plugin_unload(self):
        SummaryAdapter.on_plugin_unload(self)
