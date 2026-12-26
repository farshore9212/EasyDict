"""Settings dialog: general options, hotkeys, services, about."""

from __future__ import annotations

import copy
import html

import httpx
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QPushButton,
    QScrollArea,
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
from .widgets import Hint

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
        self.resize(840 if language() == "en" else 780, 580)   # English labels are longer
        self.s = copy.deepcopy(settings)
        self.hotkey_errors = hotkey_errors or {}
        self._own_runner = async_runner is None
        self._async_runner = async_runner or AsyncLoopThread(name="settings-io")    # starts on first use

        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        # Outer widgets first, here and in the pages: with an application stylesheet, putting a widget
        # into another one styles everything inside it again.
        lay.addWidget(self.tabs)
        self.general = GeneralPage(self.s)
        self.services = ServicesPage(self.s, self._async_runner, self._test_http_client)
        self.tabs.addTab(self.general, tr("通用"))
        self.tabs.addTab(self._hotkey_tab(), tr("快捷键"))
        self.tabs.addTab(self.services, tr("服务"))
        self.tabs.addTab(self._about_tab(), tr("关于"))
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(tr("取消"))
        cancel.clicked.connect(self.reject)
        save = QPushButton(tr("保存"))
        save.setObjectName("Primary")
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
        form.setContentsMargins(16, 16, 16, 16)
        self.hotkey_edits: dict[str, QKeySequenceEdit] = {}
        for key, source_label in HOTKEY_LABELS.items():
            label = tr(source_label)
            edit = QKeySequenceEdit(QKeySequence(getattr(self.s.hotkeys, key)))
            try:
                edit.setMaximumSequenceLength(1)
            except AttributeError:  # Qt < 6.5
                pass
            clear = QToolButton()
            clear.setText(tr("清除"))
            clear.clicked.connect(edit.clear)
            row = QHBoxLayout()
            row.addWidget(edit, 1)
            row.addWidget(clear)
            wrapper = QWidget()
            wrapper.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            form.addRow(label, wrapper)
            if key in self.hotkey_errors:
                err = QLabel(self.hotkey_errors[key])
                err.setObjectName("Error")
                form.addRow("", err)
            self.hotkey_edits[key] = edit
        note = Hint(tr("全局快捷键需至少包含 Ctrl / Alt / Shift / Win 之一（F1–F24 除外）。\n"
                        "划词翻译优先直接读取选中的文字，程序不支持时才模拟 Ctrl+C。"))
        form.addRow("", note)
        self.hotkey_status = QLabel("")
        self.hotkey_status.setObjectName("Error")
        form.addRow("", self.hotkey_status)

        rows = "".join(f"<tr><td style='padding-right:16px'><b>{' / '.join(keys)}</b></td><td>{tr(desc)}</td></tr>"
                       for keys, desc, _ in IN_APP_SHORTCUTS)
        in_app = QLabel(f"<p>{tr('<b>窗口内快捷键</b>（查询窗口激活时可用，不可修改）')}</p>"
                        "<table><tr><td style='padding-right:16px'><b>Enter / Shift+Enter</b></td>"
                        f"<td>{tr('查询 / 换行')}</td></tr>{rows}</table>")
        in_app.setTextFormat(Qt.TextFormat.RichText)
        in_app.setWordWrap(True)
        form.addRow("", in_app)
        return scroll

    # -------------------------------------------------------------- about
    def _about_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 24, 24, 24)
        version = tr("版本 {version}").format(version=__version__)
        lay.addWidget(QLabel(f"<h2>Easydict for Windows</h2><p>{version}</p>"))
        config_path = html.escape(str(config_dir() / "config.json"))
        text = QLabel("<br>".join([
            tr("简洁优雅的查词翻译工具：输入翻译、划词翻译、截图 OCR 翻译，多服务同时查询。"), "",
            tr("Windows 版源码：{link}").format(link=f"<a href='{REPO_URL}'>{REPO_URL}</a>"),
            tr("灵感与设计来自 macOS 版 {link}（GPL-3.0）。").format(link=f"<a href='{UPSTREAM_URL}'>tisfeng/Easydict</a>"),
            "", tr("配置文件位置：{path}").format(path=f"<code>{config_path}</code>")]))
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        lay.addWidget(text)
        lay.addStretch(1)
        return page

    # --------------------------------------------------------------- save
    def _test_http_client(self) -> httpx.AsyncClient:
        """HTTP client for the connection test, using the proxy/timeout typed in this dialog."""
        self.general.collect_network()
        return build_async_http_client(self.s.proxy, self.s.timeout)

    def _collect_hotkeys(self) -> Hotkeys | None:
        """The shortcuts, or ``None`` after showing which one is wrong."""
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
                    return None
                if parsed in seen:
                    self.hotkey_status.setText(tr("{seq} 同时用于“{first}”和“{second}”").format(
                        seq=seq, first=tr(HOTKEY_LABELS[seen[parsed]]), second=label))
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
