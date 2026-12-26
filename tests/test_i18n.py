"""The English UI: every marked string is translated, nothing Chinese is left unmarked."""

import ast
import re
import string
import sys
from pathlib import Path

import pytest

from easydict_win import i18n
from easydict_win.locale_en import EN

PACKAGE = Path(i18n.__file__).parent
HAN = re.compile(r"[㐀-鿿]")
# Not UI text: language data, detection tables, the self-test's sample texts, the table itself.
DATA_FILES = {"langdetect.py", "languages.py", "selftest.py", "locale_en.py"}
DATA_NAMES = {"DICT_PROMPT", "_NOSPACE", "_SENTENCE_END", "_PUNCT_END", "_NO_LINE_START", "_LIST_RE"}
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical"}


@pytest.fixture(autouse=True)
def restore_language():
    yield
    i18n.set_language("zh")


def _trees():
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        yield path, tree, parents


def _marked_strings() -> dict[str, str]:
    """literal -> where, for every tr("...") / N_("...") call in the package."""
    found: dict[str, str] = {}
    for path, tree, _ in _trees():
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("tr", "N_"):
                arg = node.args[0]
                assert not isinstance(arg, ast.JoinedStr), f"{path.name}:{node.lineno}: f-string passed to tr()"
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    found.setdefault(arg.value, f"{path.name}:{node.lineno}")
    return found


def test_every_marked_string_has_an_english_translation():
    marked = _marked_strings()
    missing = {where: text for text, where in marked.items() if text not in EN}
    assert not missing, f"add these to locale_en.EN: {missing}"
    unused = sorted(set(EN) - set(marked))
    assert not unused, f"no longer used, remove from locale_en.EN: {unused}"


def test_translations_keep_the_placeholders():
    def fields(text):
        return sorted(name + ("!" + conv if conv else "") for _, name, _, conv in string.Formatter().parse(text) if name)

    for source, english in EN.items():
        assert fields(source) == fields(english), source
        assert english.strip(), source
        assert not HAN.search(english), f"untranslated text in the English entry for {source!r}"
        # surrounding spaces and line breaks carry layout ("识别为 " + name, "…：\n" + list)
        assert source.endswith("\n") == english.endswith("\n"), source


def test_no_chinese_ui_text_outside_tr():
    """A Chinese literal that is not passed to tr()/N_() would stay Chinese in the English UI."""
    problems = []
    for path, tree, parents in _trees():
        if path.name in DATA_FILES:
            continue
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                    docstrings.add(first.value)

        def exempt(node, parents=parents):
            while node in parents:
                parent = parents[node]
                if isinstance(parent, ast.Call):
                    func = parent.func
                    if isinstance(func, ast.Name) and func.id in ("tr", "N_"):
                        return True
                    if isinstance(func, ast.Attribute) and func.attr in LOG_METHODS:
                        return True
                if isinstance(parent, ast.Assign) and any(
                        isinstance(t, ast.Name) and t.id in DATA_NAMES for t in parent.targets):
                    return True
                node = parent
            return False

        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings
                    and HAN.search(node.value) and not exempt(node)):
                problems.append(f"{path.name}:{node.lineno}: {node.value[:40]!r}")
    assert not problems, "wrap with tr() (or N_() for import-time values): " + "; ".join(problems)


def test_tr_is_not_evaluated_at_import_time():
    """At import time the language is not chosen yet: module/class level values and default
    arguments must use N_() and be translated where they are displayed."""
    problems = []
    for path, tree, parents in _trees():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "tr"):
                continue
            child, inside_function = node, False
            while child in parents:
                parent = parents[child]
                if isinstance(parent, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
                    inside_function = child not in parent.args.defaults and child not in parent.args.kw_defaults
                    break
                child = parent
            if not inside_function:
                problems.append(f"{path.name}:{node.lineno}")
    assert not problems, problems


def test_tr_is_not_shadowed_by_local_names():
    """Shadowing `tr` with a loop/local/argument name causes UnboundLocalError on translated error paths."""
    problems: list[str] = []
    for path, tree, _ in _trees():
        if path.name == "i18n.py":
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "tr" and isinstance(node.ctx, ast.Store):
                problems.append(f"{path.name}:{node.lineno}: assignment/target named `tr`")
            elif isinstance(node, ast.arg) and node.arg == "tr":
                problems.append(f"{path.name}:{node.lineno}: parameter named `tr`")
            elif isinstance(node, ast.ExceptHandler) and node.name == "tr":
                problems.append(f"{path.name}:{node.lineno}: except handler named `tr`")
            elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and node.name == "tr":
                problems.append(f"{path.name}:{node.lineno}: definition named `tr`")
            elif isinstance(node, ast.ImportFrom) and not (node.module or "").endswith("i18n"):
                for alias in node.names:
                    if (alias.asname or alias.name) == "tr":
                        problems.append(f"{path.name}:{node.lineno}: non-i18n import bound to `tr`")
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if (alias.asname or alias.name) == "tr":
                        problems.append(f"{path.name}:{node.lineno}: import bound to `tr`")
    assert not problems, "do not shadow tr(): " + "; ".join(problems)


def test_language_selection():
    assert i18n.resolve("zh", "en_US") == "zh" and i18n.resolve("en", "zh_CN") == "en"
    assert i18n.resolve("system", "zh_CN") == "zh" and i18n.resolve("system", "zh_TW") == "zh"
    assert i18n.resolve("system", "en_US") == "en" and i18n.resolve("system", "de_DE") == "en"
    assert i18n.resolve("bogus", "") == "en"
    assert i18n.tr("设置") == "设置" and i18n.N_("设置") == "设置"
    i18n.set_language("en")
    assert i18n.language() == "en" and i18n.tr("设置") == "Settings"
    assert i18n.tr("没有翻译的字符串") == "没有翻译的字符串" and i18n.tr("") == ""
    assert i18n.tr("共 {total} 条").format(total=3) == "3 entries"
    i18n.set_language("fr")                                   # unknown: the source language
    assert i18n.language() == "zh"


def test_translation_table_is_loaded_with_the_module():
    # services call tr() on worker threads: a lazy import there would break the
    # "no first import on a worker thread" rule
    import subprocess
    import sys
    code = "import sys, easydict_win.i18n; sys.exit(0 if 'easydict_win.locale_en' in sys.modules else 1)"
    assert subprocess.run([sys.executable, "-c", code], cwd=PACKAGE.parent, timeout=60).returncode == 0


def test_service_errors_and_names_follow_the_language():
    import asyncio

    from easydict_win.config import Settings
    from easydict_win.languages import display_name
    from easydict_win.services import AsyncQueryContext, QueryRequest, ServiceError, service_class, service_name
    req = QueryRequest("hello", "auto", "zh-Hans", "en")
    deepl = service_class("deepl")(Settings())
    with pytest.raises(ServiceError, match="尚未配置"):
        asyncio.run(deepl.run_async(req, AsyncQueryContext(None)))
    assert service_name("google") == "Google 翻译" and display_name("auto") == "自动检测"
    i18n.set_language("en")
    with pytest.raises(ServiceError, match="DeepL is not configured"):
        asyncio.run(deepl.run_async(req, AsyncQueryContext(None)))
    assert service_name("google") == "Google Translate" and service_name("baidu") == "Baidu Translate"
    assert display_name("auto") == "Auto detect" and display_name("zh-Hans") == "Simplified Chinese"
    s = Settings()
    s.set_service_option("custom_openai:2", "name", "我的服务")     # user-chosen names are never translated
    assert service_name("custom_openai:2", s) == "我的服务"


def _ui_texts(widget) -> list[str]:
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (
        QAbstractButton,
        QComboBox,
        QLabel,
        QLineEdit,
        QListWidget,
        QPlainTextEdit,
        QSpinBox,
        QTabWidget,
        QTextBrowser,
        QTreeWidget,
        QWidget,
    )
    texts = [widget.windowTitle()]
    for w in [widget, *widget.findChildren(QWidget)]:
        texts.append(w.toolTip())
        if isinstance(w, QLabel | QAbstractButton):
            texts.append(w.text())
        elif isinstance(w, QTextBrowser):
            texts.append(w.toPlainText())
        elif isinstance(w, QLineEdit | QPlainTextEdit):
            texts.append(w.placeholderText())
        elif isinstance(w, QComboBox):
            texts += [w.itemText(i) for i in range(w.count())]
        elif isinstance(w, QTabWidget):
            texts += [w.tabText(i) for i in range(w.count())]
        elif isinstance(w, QListWidget):
            texts += [w.item(i).text() for i in range(w.count())]
        elif isinstance(w, QTreeWidget):
            texts += [w.headerItem().text(i) for i in range(w.columnCount())]
        elif isinstance(w, QSpinBox):
            texts.append(w.suffix())
    texts += [a.text() for a in widget.findChildren(QAction)]
    return [t for t in texts if t]


def _chinese(texts: list[str]) -> list[str]:
    return [t for t in texts if HAN.search(t.replace("简体中文", ""))]      # the language's own name stays


def test_english_ui_shows_no_chinese(qtbot, store, qapp):
    """Builds every window in English and looks at what is actually displayed: catches
    import-time strings (service names, field labels...) that are not passed to tr()."""
    from easydict_win.history import HistoryStore
    from easydict_win.query import QueryController
    from easydict_win.services import QueryResult
    from easydict_win.services.base import Definition, Phonetic
    from easydict_win.ui.history_window import HistoryWindow
    from easydict_win.ui.popup_button import PopupButton
    from easydict_win.ui.query_window import QueryWindow
    from easydict_win.ui.settings_dialog import SettingsDialog
    from easydict_win.ui.theme import LIGHT
    from easydict_win.ui.tts import Speaker
    i18n.set_language("en")

    dlg = SettingsDialog(store.settings, {"input_translate": i18n.tr("{seq} 已被其他程序占用").format(seq="Ctrl+Alt+E")})
    qtbot.addWidget(dlg)
    dlg.services.add_custom_service(i18n.tr("智谱 AI"), "https://open.bigmodel.cn/api/paas/v4")
    for sid in dlg.services._service_ids():
        dlg.services.editor(sid)  # materialize all lazy service editors so every label is inspected
    texts = _ui_texts(dlg)
    assert not _chinese(texts), _chinese(texts)
    assert {"General", "Hotkeys", "Services", "About", "Save", "Cancel", "Google Translate", "Zhipu AI", "Enable"} <= set(texts)
    assert any("API key" in t for t in texts) and any("<p>Version " in t for t in texts)

    ctrl = QueryController(store)
    win = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(win)
    req = ctrl.make_request("hello")
    store.settings.collapsed_services = ["deepl"]
    ctrl.current_id, ctrl.current_request = 1, req                     # results of other queries are dropped
    win._on_started(1, req, ["youdao_dict", "google", "deepl", "baidu", "openai"], ["deepl"])
    win._on_finished(1, "youdao_dict", QueryResult(
        "youdao_dict", word="hello", phonetics=[Phonetic(i18n.tr("英"), "/həˈləʊ/")],
        definitions=[Definition("int.", "greeting")]))
    win._on_finished(1, "google", QueryResult("google"))                # "no result"
    win._on_failed(1, "baidu", "boom")
    win._on_partial(1, "openai", "partial")
    texts = _ui_texts(win)
    assert not _chinese(texts), _chinese(texts)
    assert "Detected English → Simplified Chinese" in texts
    assert {"Youdao Dictionary", "Google Translate", "Failed", "Retry", "Generating…"} <= set(texts)
    assert any("No result" in t for t in texts) and "Collapsed; expand to query" in texts
    ctrl.shutdown()

    history = HistoryStore(None)
    history.add("hello", "en", "zh-Hans")
    hwin = HistoryWindow(history)
    qtbot.addWidget(hwin)
    hwin.show()
    texts = _ui_texts(hwin)
    assert not _chinese(texts), _chinese(texts)
    assert "1 entries" in texts and "Favorites only" in texts
    assert hwin.tree.topLevelItem(0).text(3) == "English → Simplified Chinese"
    history.close()

    popup = PopupButton(LIGHT)
    qtbot.addWidget(popup)
    assert not _chinese(_ui_texts(popup))


def test_english_tray_menu_and_restart_notice(store, qtbot, qapp, monkeypatch):
    from easydict_win.app import EasydictApp
    i18n.set_language("en")
    store.settings.enabled_services = []
    store.settings.show_window_on_startup = False
    app = EasydictApp(qapp, store, background=True)
    try:
        labels = [a.text().split("\t")[0] for a in app.tray.contextMenu().actions() if a.text()]
        assert not _chinese(labels), labels
        assert labels[0] == "Input translate" and "History…" in labels and labels[-1] == "Quit"
        notices = []
        monkeypatch.setattr(app, "notify", lambda message, *a: notices.append(message))
        app.capture._ocr_done("", silent=False)
        assert notices == ["No text was recognized"]
    finally:
        app.hotkeys.stop()
        app.selection_popup.watcher.stop()
        app.controller.shutdown()
        app.history.close()
        app.tray.hide()
        app.window.hide()


def test_settings_store_the_interface_language(qtbot, store):
    from easydict_win.ui.settings_dialog import SettingsDialog
    assert store.settings.ui_language == "system"
    dlg = SettingsDialog(store.settings)
    qtbot.addWidget(dlg)
    assert [dlg.general.ui_language.itemData(i) for i in range(dlg.general.ui_language.count())] == ["system", "zh", "en"]
    dlg.general.ui_language.setCurrentIndex(dlg.general.ui_language.findData("en"))
    assert dlg.collect().ui_language == "en"


@pytest.mark.skipif(sys.platform == "win32", reason="the offscreen platform has no real fonts on Windows; "
                    "the e2e scenario settings_pages_fit_in_both_languages checks the real desktop")
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_settings_pages_fit_without_horizontal_scrolling(qtbot, store, qapp, lang):
    """Check boxes and labels that are too long (English is longer) would be cut off at
    the right edge behind a horizontal scroll bar."""
    from PySide6.QtWidgets import QScrollArea, QTabWidget

    from easydict_win.ui.settings_dialog import SettingsDialog
    from easydict_win.ui.theme import LIGHT, stylesheet
    i18n.set_language(lang)
    # Two sizes up from the default 14 px: fonts differ between machines (the first version of
    # this test passed locally and failed by 8 px on CI), so the layout must have room to spare.
    # Apply to the dialog instead of toggling qapp.setStyleSheet(""): clearing QApplication's
    # stylesheet in Qt 6.12 unwraps QStyleSheetStyle and can segfault on later setStyleSheet() calls.
    dlg = SettingsDialog(store.settings)
    dlg.setStyleSheet(stylesheet(LIGHT, 16))
    qtbot.addWidget(dlg)
    dlg.show()
    qtbot.waitExposed(dlg)
    tabs = dlg.findChildren(QTabWidget)[0]
    overflow = {}
    for index in range(tabs.count()):
        tabs.setCurrentIndex(index)
        services_tab = index == 2
        for row in (range(dlg.services.service_list.count()) if services_tab else [0]):
            if services_tab:
                dlg.services.service_list.setCurrentRow(row)
            qapp.processEvents()
            page = tabs.currentWidget()
            for area in [page, *page.findChildren(QScrollArea)]:
                if isinstance(area, QScrollArea) and area.isVisible() and area.horizontalScrollBar().maximum() > 0:
                    overflow[(tabs.tabText(index), row)] = area.horizontalScrollBar().maximum()
    assert not overflow, f"too wide by (px): {overflow}"
    assert dlg.services.service_list.horizontalScrollBar().maximum() == 0
