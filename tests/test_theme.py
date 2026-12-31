"""Colors, stylesheet assets, Markdown document styling and the loading placeholder."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication, QPalette, QTextCursor, QTextDocument, QTextFormat
from PySide6.QtWidgets import QApplication

from easydict_win.services import QueryResult
from easydict_win.ui import theme
from easydict_win.ui.markdown_style import PARAGRAPH_GAP, style_markdown
from easydict_win.ui.result_card import ResultCard
from easydict_win.ui.theme import DARK, LIGHT


def _contrast(a: str, b: str) -> float:
    def luminance(color: str) -> float:
        c = QColor(color)
        r, g, bl = (x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
                    for x in (c.redF(), c.greenF(), c.blueF()))
        return 0.2126 * r + 0.7152 * g + 0.0722 * bl
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("p", [LIGHT, DARK], ids=lambda p: p.name)
def test_contrast_meets_wcag_aa(p):
    text_pairs = {
        "text on card": (p.text, p.card), "text on window": (p.text, p.window), "text on badge": (p.text, p.badge),
        "text on code_bg": (p.text, p.code_bg), "text on chip_bg": (p.text, p.chip_bg), "text on btn_bg": (p.text, p.btn_bg),
        "secondary on card": (p.secondary, p.card), "secondary on window": (p.secondary, p.window),
        "secondary on hover": (p.secondary, p.hover), "secondary on code_bg": (p.secondary, p.code_bg),
        "secondary on chip_bg": (p.secondary, p.chip_bg), "secondary on btn_bg": (p.secondary, p.btn_bg),
        "accent on card": (p.accent, p.card), "accent on badge": (p.accent, p.badge), "accent on chip_bg": (p.accent, p.chip_bg),
        "button text": (p.accent_text, p.accent_fill), "button text hover": (p.accent_text, p.accent_hover),
        "error on card": (p.error, p.card), "error on error_bg": (p.error, p.error_bg),
        "success on card": (p.success, p.card), "success on success_bg": (p.success, p.success_bg),
        "warning on card": (p.warning, p.card), "warning on warning_bg": (p.warning, p.warning_bg),
        "star on card": (p.star, p.card),
    }
    low = {k: round(_contrast(*v), 2) for k, v in text_pairs.items() if _contrast(*v) < 4.5}
    outlines = {"control on card": (p.control, p.card), "control on input": (p.control, p.input),
                "control on window": (p.control, p.window), "accent fill on card": (p.accent_fill, p.card)}
    low |= {k: round(_contrast(*v), 2) for k, v in outlines.items() if _contrast(*v) < 3}
    assert not low


def test_stylesheet_icons_are_bundled_and_current():
    """The frozen app must not depend on writing icons to the config folder. After a color change:
    python scripts/make_icon.py"""
    wanted = {theme.qss_icon_filename(*i): theme.qss_icon_markup(*i) for p in (LIGHT, DARK) for i in theme.qss_icons(p)}
    bundled = {f.name: f.read_text("utf-8") for f in theme._icons_dir().glob("*.svg")}
    assert bundled == wanted


def test_disabled_and_focused_states_are_styled():
    qss = theme.stylesheet(DARK)
    for selector in ("QPushButton:disabled", "QPushButton:focus", "QToolButton:focus", "QComboBox:focus",
                     "QCheckBox::indicator:focus", "QCheckBox::indicator:checked",
                     "QMenu::indicator:checked:selected", "QComboBox:editable"):
        assert selector in qss, selector


def test_app_palette_and_scheme_follow_the_app_theme(store, qapp, monkeypatch):
    from easydict_win.app import EasydictApp
    schemes = []
    monkeypatch.setattr("easydict_win.app.sync_color_scheme", schemes.append)
    before = QApplication.palette()
    app = EasydictApp(qapp, store, background=True)
    try:
        store.settings.theme = "dark"
        app.apply_theme()
        pal = QGuiApplication.palette()
        assert pal.color(QPalette.ColorRole.Link).name() == DARK.accent
        assert pal.color(QPalette.ColorRole.Window).name() == DARK.window
        assert schemes[-1] == "dark"
    finally:
        store.settings.theme = "light"
        app.apply_theme()
        app._cleanup()
        qapp.setPalette(before)


def test_sync_color_scheme(monkeypatch):
    """Recorded calls: the offscreen platform has no color scheme to read back."""
    calls = []

    class Hints:
        def setColorScheme(self, scheme):
            calls.append(scheme)

        def unsetColorScheme(self):
            calls.append(None)

    class App:
        hints: object = Hints()

        @classmethod
        def styleHints(cls):
            return cls.hints
    monkeypatch.setattr(theme, "QGuiApplication", App)
    for name in ("dark", "light", "system"):
        theme.sync_color_scheme(name)
    assert calls == [Qt.ColorScheme.Dark, Qt.ColorScheme.Light, None]
    App.hints = object()                    # Qt < 6.8
    theme.sync_color_scheme("dark")
    assert len(calls) == 3


MARKDOWN = ("First\n\nSecond with `code` and [link](https://example.com)\n\n1. one\n2. two\n\n> quoted\n\n"
            "```python\na = 1\nb = 2\n```\n\n| H1 | H2 |\n|---|---|\n| x | y |\n\nLast")


def _describe(doc: QTextDocument) -> list[tuple]:
    out = []
    block = doc.begin()
    while block.isValid():
        f = block.blockFormat()
        colors = []
        it = block.begin()
        while not it.atEnd():
            cf = it.fragment().charFormat()
            colors.append((it.fragment().text(), cf.foreground().color().name() if cf.isAnchor() else "",
                           cf.fontWeight()))
            it += 1
        out.append((block.text(), f.topMargin(), f.bottomMargin(), f.leftMargin(),
                    f.background().style() != Qt.BrushStyle.NoBrush,
                    QTextCursor(block).currentTable() is not None, tuple(colors)))
        block = block.next()
    return out


@pytest.mark.parametrize("p", [LIGHT, DARK], ids=lambda p: p.name)
def test_markdown_blocks_are_spaced_and_colored(qapp, p):
    doc = QTextDocument()
    doc.setMarkdown(MARKDOWN)
    style_markdown(doc, 0, p)
    blocks = {b[0]: b for b in _describe(doc) if b[0]}
    assert blocks["First"][1] == 0 and blocks["Last"][1] == PARAGRAPH_GAP
    assert blocks["a = 1"][1] == PARAGRAPH_GAP and blocks["b = 2"][1] == 0          # one block of code
    assert blocks["a = 1"][4] and blocks["b = 2"][4] and not blocks["First"][4]     # with a background
    assert blocks["quoted"][3] == 14                                              # Qt's default is 40
    assert ("link", p.accent, 400) in blocks["Second with code and link"][6]        # not Qt's #0000ff
    # Qt puts an empty line into the first cell of a table that follows a code block
    assert [b[0] for b in _describe(doc) if b[5]] == ["H1", "H2", "x", "y"]
    assert blocks["H1"][6][0][2] == 700 and blocks["x"][6][0][2] == 400


def test_streamed_markdown_ends_up_styled_like_a_complete_answer(qtbot):
    streamed, complete = (ResultCard("openai", "OpenAI", LIGHT, markdown=True) for _ in range(2))
    qtbot.addWidget(streamed)
    qtbot.addWidget(complete)
    for end in range(1, len(MARKDOWN) + 1, 3):
        streamed.content.set_streaming_markdown(MARKDOWN[:end])
    streamed.set_result(QueryResult("openai", translation=MARKDOWN), "en")
    complete.set_result(QueryResult("openai", translation=MARKDOWN), "en")
    def visible(card):
        return [b for b in _describe(card.content.document()) if b[0]]
    assert visible(streamed) == visible(complete)
    fence = QTextFormat.Property.BlockCodeFence
    assert streamed.content.document().findBlockByNumber(5).blockFormat().hasProperty(fence)


def test_loading_placeholder_runs_only_while_loading_and_visible(qtbot):
    card = ResultCard("openai", "OpenAI", LIGHT, markdown=True)
    qtbot.addWidget(card)
    assert not card.skeleton.is_animating()                 # not on screen yet
    card.show()
    assert card.skeleton.isVisible() and card.skeleton.is_animating()
    card.skeleton.grab()                                    # paints without errors
    card.hide()
    assert not card.skeleton.is_animating()                 # no CPU use behind the scenes
    card.show()
    for leave in (lambda: card.set_partial("x"), lambda: card.set_error("x"), card.set_pending,
                  lambda: card.set_result(QueryResult("openai", translation="x"), "en")):
        card.set_loading()
        assert card.skeleton.is_animating()
        leave()
        assert not card.skeleton.isVisible() and not card.skeleton.is_animating()


def test_query_window_starts_with_the_focus_in_the_input_box(store, qtbot):
    from easydict_win.query import QueryController
    from easydict_win.ui.query_window import QueryWindow
    from easydict_win.ui.tts import Speaker
    ctrl = QueryController(store)
    w = QueryWindow(store, ctrl, Speaker(store.settings), LIGHT)
    qtbot.addWidget(w)
    w.show_at(None)     # e.g. for a selection: a ring around the first button would look odd
    assert w.focusWidget() is w.input
    ctrl.shutdown()
