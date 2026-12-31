"""Settings dialog: general options, hotkeys, services, about."""

from __future__ import annotations

import copy
import html

import httpx
from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import Hotkeys, Settings, config_dir
from ..i18n import N_, language, tr
from ..net import AsyncLoopThread, build_async_http_client
from ..platform.hotkey import HotkeyParseError, parse_hotkey
from .settings_general import GeneralPage
from .settings_services import ServicesPage
from .shortcuts import IN_APP_SHORTCUTS
from .theme import app_icon, current_palette, icon
from .widgets import Hint, divider, keycap_label, repolish

HOTKEY_LABELS = {
    "input_translate": N_("输入翻译"),
    "select_translate": N_("划词翻译（翻译选中文本）"),
    "snip_translate": N_("截图翻译"),
    "silent_ocr": N_("静默截图 OCR（结果复制到剪贴板）"),
    "show_window": N_("显示 / 隐藏窗口"),
    "clipboard_translate": N_("翻译剪贴板内容"),
}

GENERAL_TAB, HOTKEYS_TAB, SERVICES_TAB, ABOUT_TAB = range(4)

REPO_URL = "https://github.com/farshore9212/EasyDict"
UPSTREAM_URL = "https://github.com/tisfeng/Easydict"


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, hotkey_errors: dict[str, str] | None = None,
                 parent: QWidget | None = None, async_runner: AsyncLoopThread | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsDialog")
        self.setWindowTitle(tr("Easydict 设置"))
        self.resize(860 if language() == "en" else 800, 600)   # English labels are longer
        self.s = copy.deepcopy(settings)
        self._palette = current_palette(self.s.theme)
        self.hotkey_errors = hotkey_errors or {}
        self._own_runner = async_runner is None
        self._async_runner = async_runner or AsyncLoopThread(name="settings-io")    # starts on first use

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(12)
        self.tabs = QTabWidget()
        # Outer widgets first, here and in the pages: with an application stylesheet, putting a widget
        # into another one styles everything inside it again.
        lay.addWidget(self.tabs)
        self.general = GeneralPage(self.s)
        self.services = ServicesPage(self.s, self._async_runner, self._test_http_client, palette=self._palette)
        self.tabs.addTab(self.general, tr("通用"))
        self.tabs.addTab(self._hotkey_tab(), tr("快捷键"))
        self.tabs.addTab(self.services, tr("服务"))
        self.tabs.addTab(self._about_tab(), tr("关于"))
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(tr("取消"))
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.setMinimumWidth(82)
        cancel.clicked.connect(self.reject)
        save = QPushButton(tr("保存"))
        save.setObjectName("Primary")
        save.setCursor(Qt.CursorShape.PointingHandCursor)
        save.setMinimumWidth(82)
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        lay.addLayout(buttons)

    def show_service(self, sid: str = "") -> None:
        """Open the services page, at one service if its id is given."""
        self.tabs.setCurrentIndex(SERVICES_TAB)
        self.services.show_service(sid)

    # ------------------------------------------------------------ hotkeys
    def _hotkey_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        page = QWidget()
        scroll.setWidget(page)
        form = QFormLayout(page)
        form.setContentsMargins(20, 14, 20, 16)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.hotkey_edits: dict[str, QKeySequenceEdit] = {}
        for key, source_label in HOTKEY_LABELS.items():
            label = tr(source_label)
            wrapper = QWidget()
            col = QVBoxLayout(wrapper)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(3)
            form.addRow(label, wrapper)

            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            col.addLayout(row)

            edit = QKeySequenceEdit(QKeySequence(getattr(self.s.hotkeys, key)))
            try:
                edit.setMaximumSequenceLength(1)
            except AttributeError:  # Qt < 6.5
                pass
            inner = edit.findChild(QLineEdit)
            if inner is not None:
                inner.setPlaceholderText(tr("按下快捷键"))
                if key in self.hotkey_errors:
                    inner.setProperty("edError", True)
                    repolish(inner)
            clear = QToolButton()
            clear.setObjectName("ClearHotkeyBtn")
            clear.setCursor(Qt.CursorShape.PointingHandCursor)
            clear.setText(tr("清除"))
            clear.setEnabled(not edit.keySequence().isEmpty())
            clear.clicked.connect(edit.clear)
            edit.keySequenceChanged.connect(lambda seq, b=clear: b.setEnabled(not seq.isEmpty()))
            row.addWidget(edit, 1)
            row.addWidget(clear)
            if key in self.hotkey_errors:
                err = QLabel(self.hotkey_errors[key])
                err.setObjectName("Error")
                col.addWidget(err)
            self.hotkey_edits[key] = edit
        note = Hint(tr("全局快捷键需至少包含 Ctrl / Alt / Shift / Win 之一（F1–F24 除外）。\n"
                        "划词翻译优先直接读取选中的文字，程序不支持时才模拟 Ctrl+C。"))
        form.addRow("", note)
        self.hotkey_status = QLabel("")
        self.hotkey_status.setObjectName("Error")
        self.hotkey_status.hide()
        form.addRow("", self.hotkey_status)

        form.addRow(divider())
        self._add_in_app_shortcuts(form)
        return scroll

    @staticmethod
    def _shortcut_keys_widget(keys: list[str]) -> QWidget:
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addStretch(1)
        for idx, seq in enumerate(keys):
            if idx > 0:
                sep = QLabel("/")
                sep.setObjectName("Secondary")
                row.addWidget(sep)
            row.addWidget(keycap_label(seq))
        return holder

    def _add_in_app_shortcuts(self, form: QFormLayout) -> None:
        section = QWidget()
        vbox = QVBoxLayout(section)
        vbox.setContentsMargins(0, 2, 0, 0)
        vbox.setSpacing(8)
        form.addRow(section)

        heading = QLabel(tr("<b>窗口内快捷键</b>（查询窗口激活时可用，不可修改）"))
        heading.setTextFormat(Qt.TextFormat.RichText)
        heading.setWordWrap(True)
        vbox.addWidget(heading)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(0, 1)
        grid.setColumnMinimumWidth(2, 22)  # crisp visual gutter between left and right columns
        grid.setColumnStretch(3, 1)
        vbox.addLayout(grid)

        entries: list[tuple[list[str], str]] = [(["Enter", "Shift+Enter"], tr("查询 / 换行"))] + [
            (list(keys), tr(desc)) for keys, desc, _ in IN_APP_SHORTCUTS
        ]
        mid = (len(entries) + 1) // 2
        for r in range(mid):
            for c_idx, entry_idx in enumerate((r, r + mid)):
                if entry_idx >= len(entries):
                    continue
                keys, desc = entries[entry_idx]
                base_col = 0 if c_idx == 0 else 3
                desc_lbl = QLabel(desc)
                desc_lbl.setObjectName("Secondary")
                desc_lbl.setWordWrap(True)
                grid.addWidget(desc_lbl, r, base_col, Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(self._shortcut_keys_widget(keys), r, base_col + 1, Qt.AlignmentFlag.AlignVCenter)

    # -------------------------------------------------------------- about
    def _about_tab(self) -> QWidget:
        p = self._palette
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(28, 24, 28, 24)
        lay.setSpacing(16)

        hero = QHBoxLayout()
        hero.setContentsMargins(0, 0, 0, 0)
        hero.setSpacing(16)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(64, 64))
        logo.setFixedSize(64, 64)
        hero.addWidget(logo, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 4, 0, 0)
        title_col.setSpacing(6)
        app_title = QLabel("<b>Easydict for Windows</b>")
        app_title.setObjectName("Headword")
        version = tr("版本 {version}").format(version=__version__)
        ver_pill = QLabel(f"<style>p{{margin:0;}}</style><p>{version}</p>")
        ver_pill.setObjectName("VersionPill")
        ver_pill.setTextFormat(Qt.TextFormat.RichText)
        ver_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        title_col.addWidget(app_title)
        title_col.addWidget(ver_pill)
        title_col.addStretch(1)
        hero.addLayout(title_col)
        hero.addStretch(1)
        lay.addLayout(hero)

        tagline = QLabel(tr("简洁优雅的查词翻译工具：输入翻译、划词翻译、截图 OCR 翻译，多服务同时查询。"))
        tagline.setWordWrap(True)
        lay.addWidget(tagline)
        lay.addWidget(divider())

        info = QFrame()
        info.setObjectName("InfoCard")
        lay.addWidget(info)
        info_lay = QVBoxLayout(info)
        info_lay.setContentsMargins(16, 14, 16, 14)
        info_lay.setSpacing(10)

        links = QLabel("<br>".join([
            tr("Windows 版源码：{link}").format(
                link=f"<a style='color:{p.accent};' href='{REPO_URL}'>{REPO_URL}</a>"),
            tr("灵感与设计来自 macOS 版 {link}（GPL-3.0）。").format(
                link=f"<a style='color:{p.accent};' href='{UPSTREAM_URL}'>tisfeng/Easydict</a>"),
        ]))
        links.setWordWrap(True)
        links.setOpenExternalLinks(True)
        links.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        info_lay.addWidget(links)
        info_lay.addWidget(divider())

        cfg_row = QHBoxLayout()
        cfg_row.setContentsMargins(0, 0, 0, 0)
        cfg_row.setSpacing(10)
        config_path = html.escape(str(config_dir() / "config.json"))
        cfg_lbl = QLabel(tr("配置文件位置：{path}").format(
            path=f"<code style='font-family:Consolas,monospace; color:{p.text};'>{config_path}</code>"))
        cfg_lbl.setWordWrap(True)
        cfg_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        open_dir_btn = QPushButton(tr("打开所在目录"))
        open_dir_btn.setIcon(icon("folder", p.secondary, 14))
        open_dir_btn.setIconSize(QSize(14, 14))
        open_dir_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_dir_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(config_dir()))))
        cfg_row.addWidget(cfg_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
        cfg_row.addWidget(open_dir_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        info_lay.addLayout(cfg_row)
        lay.addStretch(1)
        return page

    # --------------------------------------------------------------- save
    def _test_http_client(self) -> httpx.AsyncClient:
        """HTTP client for the connection test, using the proxy/timeout typed in this dialog."""
        self.general.collect_network()
        return build_async_http_client(self.s.proxy, self.s.timeout)

    def _collect_hotkeys(self) -> Hotkeys | None:
        """The shortcuts, or ``None`` after showing which one is wrong."""
        self.hotkey_status.setText("")
        self.hotkey_status.hide()
        hotkeys = Hotkeys()
        seen: dict[tuple[int, int], str] = {}
        for key, edit in self.hotkey_edits.items():
            seq = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            if seq:
                label = tr(HOTKEY_LABELS[key])
                try:
                    parsed = parse_hotkey(seq)
                except HotkeyParseError as e:
                    self.hotkey_status.setText(tr("{label}：{seq} 无效（{e}）").format(label=label, seq=seq, e=e))
                    self.hotkey_status.show()
                    return None
                if parsed in seen:
                    self.hotkey_status.setText(tr("{seq} 同时用于“{first}”和“{second}”").format(
                        seq=seq, first=tr(HOTKEY_LABELS[seen[parsed]]), second=label))
                    self.hotkey_status.show()
                    return None
                seen[parsed] = key
            setattr(hotkeys, key, seq)
        return hotkeys

    def collect(self) -> Settings | None:
        self.general.collect()
        hotkeys = self._collect_hotkeys()
        if hotkeys is None:
            self.tabs.setCurrentIndex(HOTKEYS_TAB)
            return None
        self.s.hotkeys = hotkeys
        self.services.collect()
        return self.s

    def _save(self) -> None:
        if self.collect() is not None:
            self.accept()

    def done(self, r: int) -> None:
        self.services.cancel_tests()
        if self._own_runner:
            self._async_runner.shutdown()
        super().done(r)

    def result_settings(self) -> Settings:
        return self.s
