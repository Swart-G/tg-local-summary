"""Synthetic UI/archive fixture. Uses a separate private cache, never real message content."""
from android.util import Log


class SummaryUiProbe(BasePlugin, SummaryAdapter):
    def on_plugin_load(self):
        self.active, self.pending, self.engine = True, None, None
        self.snapshots, self.results = {}, {}
        self.main = Handler(Looper.getMainLooper())
        self.store = SummaryStore(os.path.join(str(ApplicationLoader.applicationContext
            .getCacheDir().getAbsolutePath()), "local_summary_ui_probe"))
        self.fixture_snapshot = UnreadSnapshot(0, 123456, -987654, 0, 1, 400, 399)
        run_on_ui_thread(self._test)

    def _snapshot(self, fragment, creating=False):
        return self.fixture_snapshot

    def _test(self):
        try:
            fragment = get_last_fragment()
            key = self._key(self.fixture_snapshot)
            if UI_MODE == "cleanup":
                import shutil
                shutil.rmtree(self.store.root, ignore_errors=True)
                Log.i("LocalSummaryUI", "cleanup PASS")
                return
            if UI_MODE == "history":
                records, damaged = self.store.list(key)
                Log.i("LocalSummaryUI", f"reload records={len(records)} damaged={damaged}")
                self._history(fragment)
            else:
                self._compose(fragment, [("Непрочитанные: 399", self.fixture_snapshot, "unread", None)] +
                    [(f"Последние {n} сообщений", self.fixture_snapshot, "latest", n) for n in (100,500,1000)])
            Log.i("LocalSummaryUI", "native UI PASS")
        except Exception as error:
            import traceback
            Log.e("LocalSummaryUI", traceback.format_exc())

    def _begin(self, fragment, snapshot, mode, value=None, detailed=False):
        if mode == "probe":
            self._text_dialog(fragment, "Проверка интерфейса", "Тестовая сводка использует вымышленные сообщения.")
            return
        text = ("**Главное**\nКоманда согласовала встречу в субботу в 14:00.\n\n"
                "**Что нужно сделать**\n• Анна подготовит список задач к пятнице.\n"
                "• Максим уточнит место встречи.\n\n**Открытый вопрос**\nБюджет ещё не согласован.")
        result = dict(title="Тестовая сводка", text=text, body=text, coverage="Обработано 399 сообщений.",
            sources={}, key=self._key(snapshot), count=399, detailed=detailed)
        self._store_task(fragment, result["key"], lambda: self.store.save(result),
            lambda saved: self._show_result(fragment, saved))
