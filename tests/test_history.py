import csv
import sqlite3

from easydict_win.history import MAX_TEXT_LENGTH, HistoryRecorder, HistoryStore
from easydict_win.query import QueryController
from easydict_win.services import QueryRequest, QueryResult
from easydict_win.ui.history_window import STAR, HistoryWindow


def test_add_updates_existing_entry_and_orders_by_recency():
    h = HistoryStore(None)
    a = h.add("hello", "en", "zh-Hans", now=100)
    b = h.add("world", "en", "zh-Hans", now=200)
    assert h.add(" hello ", "en", "zh-Hans", now=300) == a          # same text + target: one row
    assert h.add("hello", "en", "ja", now=400) not in (a, b)        # another target language: its own row
    assert h.count() == 3
    entries = h.search()
    assert [(e.text, e.target, e.count) for e in entries] == [("hello", "ja", 1), ("hello", "zh-Hans", 2),
                                                              ("world", "zh-Hans", 1)]
    assert entries[1].created == 100 and entries[1].updated == 300
    assert h.add("", "en", "zh-Hans") is None and h.add("x" * (MAX_TEXT_LENGTH + 1), "en", "zh-Hans") is None
    assert h.count() == 3


def test_search_favorites_prune_and_clear():
    h = HistoryStore(None)
    ids = [h.add(f"word {i}", "en", "zh-Hans", now=i) for i in range(10)]
    h.set_result(ids[3], "Google 翻译", "  100% 的_结果  ")
    assert h.get(ids[3]).result == "100% 的_结果" and h.get(ids[3]).service == "Google 翻译"
    assert [e.text for e in h.search("word 3")] == ["word 3"]
    assert [e.id for e in h.search("的_结")] == [ids[3]]               # the result is searched as well
    assert h.search("100%") and not h.search("1_0")                    # LIKE wildcards are literal
    assert [e.id for e in h.search("%")] == [ids[3]]                   # a literal %, not "everything"
    h.set_favorite(ids[0], True)
    assert [e.text for e in h.search(favorites_only=True)] == ["word 0"]
    assert h.find("word 0", "zh-Hans").favorite and h.find("word 0", "ja") is None
    assert h.prune(3) == 6                                             # the oldest, except the favourite
    assert sorted(e.text for e in h.search()) == ["word 0", "word 7", "word 8", "word 9"]
    h.delete([ids[9]])
    assert h.clear() == 2 and [e.text for e in h.search()] == ["word 0"]
    assert h.clear(keep_favorites=False) == 1 and h.count() == 0


def test_history_persists_and_exports(tmp_path):
    path = tmp_path / "sub" / "history.db"
    h = HistoryStore(path)
    entry_id = h.add("你好，世界", "zh-Hans", "en", now=1000)
    h.set_result(entry_id, "Google 翻译", "Hello, world")
    h.set_favorite(entry_id, True)
    h.add("second", "en", "zh-Hans", now=2000)
    h.close()
    again = HistoryStore(path)
    assert again.find("你好，世界", "en").favorite and again.count() == 2
    out = tmp_path / "history.csv"
    assert again.export_csv(out) == 2
    raw = out.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                           # BOM: Excel reads the Chinese text
    rows = list(csv.reader(raw.decode("utf-8-sig").splitlines()))
    assert rows[0][:3] == ["time", "text", "result"]
    assert rows[1][1] == "second" and rows[2][1:3] == ["你好，世界", "Hello, world"] and rows[2][6] == "1"
    again.close()


def test_damaged_database_falls_back_to_memory(tmp_path):
    path = tmp_path / "history.db"
    path.write_bytes(b"this is not a sqlite database" * 50)
    h = HistoryStore(path)                                             # must not raise
    assert h.add("still works", "en", "zh-Hans") is not None and h.count() == 1
    h.close()
    assert path.read_bytes().startswith(b"this is not")                # the file is left alone


def _recorder(store):
    ctrl = QueryController(store)
    history = HistoryStore(None)
    return ctrl, history, HistoryRecorder(store, history, ctrl)


def test_recorder_stores_query_and_first_result(store):
    ctrl, history, rec = _recorder(store)
    changes = []
    rec.changed.connect(lambda: changes.append(1))
    req = QueryRequest("hello", "auto", "zh-Hans", "en")
    ctrl.started.emit(1, req, ["google", "deepl"], [])
    ctrl.finished.emit(1, "youdao_dict", QueryResult("youdao_dict"))                 # empty result: skipped
    ctrl.finished.emit(1, "google", QueryResult("google", translation="你好"))
    ctrl.finished.emit(1, "deepl", QueryResult("deepl", translation="您好"))           # only the first is kept
    ctrl.finished.emit(99, "deepl", QueryResult("deepl", translation="stale"))        # another query's result
    entry = history.find("hello", "zh-Hans")
    assert (entry.source, entry.result, entry.service, entry.count) == ("en", "你好", "Google 翻译", 1)
    assert len(changes) == 2
    ctrl.started.emit(2, req, ["google"], [])                                         # asked again later
    assert history.find("hello", "zh-Hans").count == 2 and history.count() == 1
    ctrl.shutdown()


def test_recorder_drops_the_attempt_replaced_by_redetection(store):
    ctrl, history, rec = _recorder(store)
    # offline guess: English -> Chinese; Google then says it is Chinese, the query is re-dispatched to English
    ctrl.started.emit(1, QueryRequest("abc", "auto", "zh-Hans", "en"), ["google"], [])
    ctrl.started.emit(2, QueryRequest("abc", "auto", "en", "zh-Hans"), ["google"], [])
    ctrl.finished.emit(2, "google", QueryResult("google", translation="x"))
    assert [(e.text, e.target) for e in history.search()] == [("abc", "en")]
    # but an entry that already existed (or has a result) is never removed this way
    ctrl.started.emit(3, QueryRequest("abc", "auto", "ja", "zh-Hans"), ["google"], [])
    assert {(e.text, e.target) for e in history.search()} == {("abc", "en"), ("abc", "ja")}
    ctrl.shutdown()


def test_recording_can_be_turned_off_and_respects_the_limit(store):
    ctrl, history, rec = _recorder(store)
    store.settings.history_limit = 3
    for i in range(5):
        ctrl.started.emit(i + 1, QueryRequest(f"q{i}", "auto", "zh-Hans", "en"), [], [])
        ctrl.finished.emit(i + 1, "google", QueryResult("google", translation="r"))
    assert sorted(e.text for e in history.search()) == ["q2", "q3", "q4"]
    store.settings.history_enabled = False
    req = QueryRequest("private", "auto", "zh-Hans", "en")
    ctrl.started.emit(9, req, [], [])
    ctrl.finished.emit(9, "google", QueryResult("google", translation="r"))
    assert history.find("private", "zh-Hans") is None
    # starring still works: it is an explicit request to keep this one
    assert rec.toggle_favorite(req) is True and rec.is_favorite(req)
    assert rec.toggle_favorite(req) is False and not rec.is_favorite(req)
    ctrl.shutdown()


def test_recorder_survives_database_errors(store, caplog):
    ctrl, history, rec = _recorder(store)
    history.close()                                                    # every statement now raises
    try:
        history.count()
        raise AssertionError("expected the closed database to raise")
    except sqlite3.Error:
        pass
    ctrl.started.emit(1, QueryRequest("hello", "auto", "zh-Hans", "en"), [], [])
    ctrl.finished.emit(1, "google", QueryResult("google", translation="你好"))
    assert "could not record the query" in caplog.text
    ctrl.shutdown()


def test_history_window_lists_searches_and_edits(qtbot, monkeypatch):
    h = HistoryStore(None)
    for i, text in enumerate(["apple", "banana", "cherry"]):
        h.set_result(h.add(text, "en", "zh-Hans", now=1000 + i), "Google 翻译", f"结果{i}")
    win = HistoryWindow(h)
    qtbot.addWidget(win)
    win.show()
    texts = lambda: [win.tree.topLevelItem(i).text(1) for i in range(win.tree.topLevelItemCount())]  # noqa: E731
    assert texts() == ["cherry", "banana", "apple"] and "3" in win.status.text()
    assert not win.requery_btn.isEnabled() and not win.delete_btn.isEnabled()
    win.search.setText("结果1")
    win.refresh()
    assert texts() == ["banana"]
    win.search.setText("")
    win.refresh()
    asked = []
    win.requery.connect(asked.append)
    win.tree.topLevelItem(1).setSelected(True)
    assert win.requery_btn.isEnabled()
    win.requery_selected()
    assert asked == ["banana"]
    win.toggle_favorite_selected()                                     # star the selection
    assert win.tree.topLevelItem(1).text(0) == STAR and h.find("banana", "zh-Hans").favorite
    assert win.tree.topLevelItem(1).isSelected()                       # the selection survives a refresh
    win._on_item_clicked(win.tree.topLevelItem(0), 0)                  # clicking the star column toggles too
    assert h.find("cherry", "zh-Hans").favorite
    win.favorites_only.setChecked(True)
    assert texts() == ["cherry", "banana"]
    win.favorites_only.setChecked(False)
    win.tree.clearSelection()
    win.tree.topLevelItem(2).setSelected(True)
    win.delete_selected()
    assert texts() == ["cherry", "banana"] and h.count() == 2
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    h.add("temporary", "en", "zh-Hans")
    win.clear()
    assert sorted(texts()) == ["banana", "cherry"]                     # favourites are kept
    h.close()


def test_starred_or_answered_entries_survive_a_repeated_dispatch(store):
    """Regression: a query that got no result, was starred and then queried again lost its star
    (the 'abandoned attempt' cleanup deleted the row)."""
    ctrl, history, rec = _recorder(store)
    req = QueryRequest("serendipity", "auto", "zh-Hans", "en")
    ctrl.started.emit(1, req, [], [])                        # offline: no result arrives
    assert rec.toggle_favorite(req) is True
    ctrl.started.emit(2, req, [], [])                        # Enter again / Ctrl+R / settings saved
    entry = history.find("serendipity", "zh-Hans")
    assert entry is not None and entry.favorite and entry.count == 2
    ctrl.started.emit(3, QueryRequest("serendipity", "auto", "en", "zh-Hans"), [], [])   # re-detected
    assert history.find("serendipity", "zh-Hans").favorite   # the starred attempt is kept as well
    assert history.discard_unused(entry.id) is False
    ctrl.shutdown()


def test_unstarring_while_recording_is_off_removes_the_entry(store):
    ctrl, history, rec = _recorder(store)
    store.settings.history_enabled = False
    req = QueryRequest("private", "auto", "zh-Hans", "en")
    assert rec.toggle_favorite(req) is True and history.count() == 1
    assert rec.toggle_favorite(req) is False and history.count() == 0     # it was only kept for the star
    store.settings.history_enabled = True
    ctrl.started.emit(1, req, [], [])
    rec.toggle_favorite(req)
    assert rec.toggle_favorite(req) is False and history.count() == 1     # recorded history stays
    ctrl.shutdown()


def test_a_broken_database_does_not_break_the_query_window(qtbot, store):
    """Regression: is_favorite() raised inside QueryWindow._on_started, before the cards were built."""
    from easydict_win.ui.query_window import QueryWindow
    from easydict_win.ui.theme import LIGHT
    from easydict_win.ui.tts import Speaker
    ctrl, history, rec = _recorder(store)
    win = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(win)
    win.recorder = rec
    history.close()                                          # every statement raises sqlite3.Error now
    req = ctrl.make_request("hello")
    ctrl.current_id, ctrl.current_request = 1, req
    win.set_text("hello")
    ctrl.started.emit(1, req, ["google"], [])
    assert list(win.cards) == ["google"]
    assert rec.is_favorite(req) is False and rec.toggle_favorite(req) is False
    win.toggle_favorite()
    assert not win.favorite
    ctrl.shutdown()


def test_recorder_updates_source_on_redetection_and_same_target_redispatch(store):
    ctrl, history, rec = _recorder(store)
    req = QueryRequest("no problem at all", "auto", "zh-Hans", "es")
    ctrl.started.emit(1, req, ["google"], [])
    assert history.find("no problem at all", "zh-Hans").source == "es"
    ctrl.redetected.emit(1, QueryRequest("no problem at all", "auto", "zh-Hans", "en"))
    entry = history.find("no problem at all", "zh-Hans")
    assert entry.source == "en" and entry.count == 1
    # Same-target re-dispatch reuses the current row without double-counting
    ctrl.redispatched = True
    ctrl.started.emit(2, QueryRequest("no problem at all", "auto", "zh-Hans", "fr"), ["google"], [])
    entry = history.find("no problem at all", "zh-Hans")
    assert entry.source == "fr" and entry.count == 1
    ctrl.shutdown()


def test_history_window_emits_changed_and_survives_sqlite_errors(qtbot, monkeypatch, tmp_path):
    h = HistoryStore(None)
    h.add("hello", "en", "zh-Hans")
    win = HistoryWindow(h)
    qtbot.addWidget(win)
    emitted = []
    win.changed.connect(lambda: emitted.append(1))
    win._on_item_clicked(win.tree.topLevelItem(0), 0)
    assert len(emitted) == 1
    win.tree.topLevelItem(0).setSelected(True)
    win.toggle_favorite_selected()
    assert len(emitted) == 2
    # Closed database: mutations and export must not raise unhandled sqlite3.Error
    h.close()
    win.tree.topLevelItem(0).setSelected(True)
    win.delete_selected()
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    warnings = []
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "out.csv"), "CSV"))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a))
    win.export()
    assert len(warnings) == 1


def test_history_wal_mode_and_favorite_keeps_summary_when_history_disabled(store, tmp_path):
    from easydict_win.query import QueryController
    h = HistoryStore(tmp_path / "wal.db")
    try:
        mode = h._db.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"
    finally:
        h.close()

    # When history_enabled=False, starring a completed query still stores its translation summary
    store.settings.history_enabled = False
    store.settings.enabled_services = []
    ctrl = QueryController(store)
    mem = HistoryStore(None)
    rec = HistoryRecorder(store, mem, ctrl)
    req = QueryRequest("ephemeral", "auto", "zh-Hans", "en")
    ctrl.started.emit(1, req, ["youdao_dict", "google"], [])
    # Second-ranked service finishes first, then #1 service finishes -> #1 summary wins
    ctrl.finished.emit(1, "google", QueryResult("google", translation="短暂的"))
    ctrl.finished.emit(1, "youdao_dict", QueryResult("youdao_dict", translation="adj. 短暂的"))
    assert mem.count() == 0
    assert rec.toggle_favorite(req) is True
    entry = mem.find("ephemeral", "zh-Hans")
    assert entry is not None and entry.favorite
    assert entry.result == "adj. 短暂的" and entry.service == "有道词典"
    mem.close()
    ctrl.shutdown()


def test_history_fts5_migration_batch_favorites_and_csv_formula_neutralization(tmp_path):
    import csv
    import sqlite3

    db_path = tmp_path / "legacy.db"
    # Simulate an older history.db created before FTS5 existed
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL,
            result TEXT NOT NULL DEFAULT '', service TEXT NOT NULL DEFAULT '',
            favorite INTEGER NOT NULL DEFAULT 0, count INTEGER NOT NULL DEFAULT 1,
            created REAL NOT NULL, updated REAL NOT NULL,
            UNIQUE(text, target)
        )
    """)
    conn.execute(
        "INSERT INTO history (text, source, target, result, service, favorite, count, created, updated) "
        "VALUES ('=SUM(A1:A2)', 'en', 'zh-Hans', '+cmd|calc', 'google', 0, 1, 1.0, 1.0),"
        "('serendipity', 'en', 'zh-Hans', '意外发现', 'google', 0, 1, 2.0, 2.0)"
    )
    conn.commit()
    conn.close()

    h = HistoryStore(db_path)
    try:
        # FTS5 trigram search finds migrated rows (and short <3-char queries fall back cleanly)
        assert [e.text for e in h.search("endip")] == ["serendipity"]
        assert [e.text for e in h.search("意外")] == ["serendipity"]

        ids = [e.id for e in h.search()]
        h.set_favorites(ids, True)
        assert all(e.favorite for e in h.search())
        h.set_favorites(ids, False)
        assert not any(e.favorite for e in h.search())

        out_csv = tmp_path / "export.csv"
        h.export_csv(out_csv)
        with out_csv.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        formula_row = next(r for r in rows if "SUM" in r["text"])
        assert formula_row["text"].startswith("'=")
        assert formula_row["result"].startswith("'+")
    finally:
        h.close()


def test_recorder_retry_updates_winner_and_redispatch_cleans_wrong_target_row(store):
    ctrl, history, rec = _recorder(store)
    req = QueryRequest("bonjour", "auto", "zh-Hans", "fr")
    ctrl.started.emit(1, req, ["google", "deepl"], [])
    ctrl.finished.emit(1, "google", QueryResult("google", translation="旧译文"))
    assert history.find("bonjour", "zh-Hans").result == "旧译文"
    # Retrying the #1 service must update the stored summary in history.db
    ctrl.finished.emit(1, "google", QueryResult("google", translation="新译文"))
    assert history.find("bonjour", "zh-Hans").result == "新译文"

    # Automatic target-flipping re-dispatch removes the mis-detected unstarred fresh row
    # even if a fast service already answered on the wrong target
    wrong = QueryRequest("你好 world", "auto", "zh-Hans", "en")
    ctrl.started.emit(2, wrong, ["google"], [])
    ctrl.finished.emit(2, "google", QueryResult("google", translation="你好 世界"))
    assert history.find("你好 world", "zh-Hans") is not None
    ctrl.redispatched = True
    right = QueryRequest("你好 world", "auto", "en", "zh-Hans")
    ctrl.started.emit(3, right, ["google"], [])
    assert history.find("你好 world", "zh-Hans") is None
    assert history.find("你好 world", "en") is not None
    ctrl.shutdown()


def test_history_search_handles_nul_and_fts5_operational_error_fallback():
    h = HistoryStore(None)
    try:
        eid = h.add("serendipity", "en", "zh-Hans")
        assert eid is not None
        h.set_result(eid, "google", "意外发现")
        # NUL byte skips FTS5 cleanly without raising sqlite3.OperationalError
        assert h.search("ser\x00end") == []
        # Dropping history_fts simulates FTS5 index corruption -> OperationalError falls back to LIKE
        h._db.execute("DROP TABLE history_fts")
        assert [e.text for e in h.search("endip")] == ["serendipity"]
    finally:
        h.close()


def _on_disk(directory, needle: str) -> int:
    return sum(f.read_bytes().count(needle.encode()) for f in directory.iterdir())


def test_deleted_history_is_removed_from_the_files(tmp_path):
    store = HistoryStore(tmp_path / "history.db")
    ids = [store.record_start(f"PRIVATE{i} text " + "x" * 100, "en", "zh-Hans", 1000)[0] for i in range(200)]
    for i in ids:
        store.set_result(i, "s", "ANSWER " + "y" * 100)
    store.set_favorite(ids[7], True)
    assert _on_disk(tmp_path, "PRIVATE12 ")
    store.delete([ids[12]])
    assert not _on_disk(tmp_path, "PRIVATE12 ") and _on_disk(tmp_path, "PRIVATE13 ")
    assert store.clear() == 198
    assert not _on_disk(tmp_path, "PRIVATE13 ") and _on_disk(tmp_path, "PRIVATE7 ")
    assert [e.id for e in store.search("PRIVATE7")] == [ids[7]] and store.search("PRIVATE13") == []
    store.clear(keep_favorites=False)
    assert not _on_disk(tmp_path, "PRIVATE") and not _on_disk(tmp_path, "ANSWER")
    assert store.add("after clearing", "en", "zh-Hans") and store.search("clearing")
    store.close()


def test_clearing_also_removes_leftovers_of_older_versions(tmp_path):
    """Free pages written without secure_delete still hold the text."""
    import sqlite3
    path = tmp_path / "history.db"
    store = HistoryStore(path)
    store._db.execute("PRAGMA secure_delete=OFF")
    for i in range(300):
        store.add(f"LEFTOVER{i} " + "z" * 200, "en", "zh-Hans")
    store._db.execute("DELETE FROM history")
    store._db.commit()
    store.close()
    assert _on_disk(tmp_path, "LEFTOVER")
    store = HistoryStore(path)
    store.clear()
    store.close()
    assert not _on_disk(tmp_path, "LEFTOVER")
    assert sqlite3.connect(path).execute("PRAGMA integrity_check").fetchone() == ("ok",)
