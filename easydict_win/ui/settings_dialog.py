"""Settings dialog: general options, hotkeys, services, about."""

from __future__ import annotations

import asyncio
import copy
import html
import re
import threading
from concurrent.futures import Future
from typing import Any

from PySide6.QtCore import QLocale, QObject, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import Hotkeys, Settings
from ..i18n import N_, language, tr
from ..languages import LANGUAGE_CODES, LANGUAGES, display_name
from ..net import AsyncLoopThread, build_async_http_client, preload_async_http
from ..platform.hotkey import HotkeyParseError, parse_hotkey
from ..services import (
    CUSTOM_PREFIX,
    CUSTOM_PRESETS,
    AsyncQueryContext,
    BaseService,
    CancelEvent,
    Cancelled,
    ConfigField,
    QueryContext,
    ServiceError,
    new_custom_id,
    service_class,
    service_name,
    supports_native_async,
)

HOTKEY_LABELS = {
    "input_translate": N_("输入翻译"),
    "select_translate": N_("划词翻译（翻译选中文本）"),
    "snip_translate": N_("截图翻译"),
    "silent_ocr": N_("静默截图 OCR（结果复制到剪贴板）"),
    "show_window": N_("显示 / 隐藏窗口"),
    "clipboard_translate": N_("翻译剪贴板内容"),
}

REPO_URL = "https://github.com/farshore9212/EasyDict"
UPSTREAM_URL = "https://github.com/tisfeng/Easydict"


def _lang_combo(current: str) -> QComboBox:
    c = QComboBox()
    for code in LANGUAGE_CODES:
        c.addItem(display_name(code), code)
    c.setCurrentIndex(max(0, c.findData(current)))
    return c


def _choice_combo(items: list[tuple[str, str]], current: str) -> QComboBox:
    c = QComboBox()
    for value, label in items:
        c.addItem(label, value)
    c.setCurrentIndex(max(0, c.findData(current)))
    return c


def ocr_language_choices(current: str) -> list[tuple[str, str]]:
    """(value, label) for the OCR language box: automatic + the installed Windows recognizers."""
    from ..platform.ocr import windows_ocr_languages
    items = [("auto", tr("自动"))]
    installed = windows_ocr_languages()
    for tag in installed:
        name = QLocale(tag).nativeLanguageName()
        items.append((tag, f"{name} ({tag})" if name else tag))
    if current != "auto" and current not in installed:   # e.g. the language pack was removed
        items.append((current, tr("{current}（未安装）").format(current=current)))
    return items


class _TestBridge(QObject):
    done = Signal(str, bool, int)


class ServiceEditor(QWidget):
    """Form for one service's options."""

    enabled_changed = Signal(bool)

    def __init__(self, cls: type[BaseService], settings: Settings, http_factory,
                 enabled: bool = True, async_runner: AsyncLoopThread | None = None,
                 async_http_factory=None) -> None:
        super().__init__()
        self.cls, self.settings, self.http_factory = cls, settings, http_factory
        self._async_runner = async_runner
        self._async_http_factory = async_http_factory
        self.widgets: dict[str, QWidget] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel(f"<b>{html.escape(service_name(cls.id, settings))}</b>")
        self.enable_check = QCheckBox(tr("启用此服务"))
        self.enable_check.setChecked(enabled)
        self.enable_check.toggled.connect(self.enabled_changed)
        header.addWidget(self.title, 1)
        header.addWidget(self.enable_check)
        lay.addLayout(header)
        if cls.description:
            desc = QLabel(tr(cls.description))
            desc.setObjectName("Secondary")
            desc.setWordWrap(True)
            lay.addWidget(desc)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        # Labels differ a lot in length between languages and fonts: a row that does not
        # fit puts its field below the label instead of growing past the dialog.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for f in cls.config_fields:
            w = self._make_field(f)
            self.widgets[f.key] = w
            if f.kind == "bool":
                form.addRow("", w)
            else:
                form.addRow(tr(f.label) + ("*" if f.required else ""), w)
            if f.help:
                hl = QLabel(tr(f.help))
                hl.setObjectName("Secondary")
                hl.setWordWrap(True)
                form.addRow("", hl)
        lay.addLayout(form)
        if not cls.config_fields:
            note = QLabel(tr("该服务无需配置。"))
            note.setObjectName("Secondary")
            lay.addWidget(note)
        row = QHBoxLayout()
        self.test_btn = QPushButton(tr("测试"))
        self.test_btn.clicked.connect(self.run_test)
        self.cancel_test_btn = QPushButton(tr("取消测试"))
        self.cancel_test_btn.clicked.connect(self.cancel_test)
        self.cancel_test_btn.hide()
        self.test_result = QLabel("")
        self.test_result.setTextFormat(Qt.TextFormat.PlainText)
        self.test_result.setWordWrap(True)
        self.test_result.setObjectName("Secondary")
        row.addWidget(self.test_btn)
        row.addWidget(self.cancel_test_btn)
        row.addWidget(self.test_result, 1)
        lay.addLayout(row)
        lay.addStretch(1)
        self._bridge = _TestBridge(self)
        self._bridge.done.connect(self._test_done)
        self._test_cancel: CancelEvent | None = None
        self._test_seq = 0
        self._testing = False

    def _value(self, f: ConfigField):
        return self.settings.service_option(self.cls.id, f.key, f.default)

    def _make_field(self, f: ConfigField) -> QWidget:
        val = self._value(f)
        if f.kind == "bool":
            check = QCheckBox(tr(f.label))
            check.setChecked(bool(val))
            return check
        if f.kind == "choice":
            combo = QComboBox()
            combo.setEditable(True)
            combo.addItems(list(f.choices))
            combo.setCurrentText(str(val or ""))
            # do not demand the width of the longest model name
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
            line_edit = combo.lineEdit()
            if f.placeholder and line_edit is not None:
                line_edit.setPlaceholderText(tr(f.placeholder))
            return combo
        line = QLineEdit(str(val or ""))
        if f.placeholder:
            line.setPlaceholderText(tr(f.placeholder))
        if f.kind == "secret":
            line.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
        return line

    def apply(self) -> None:
        """Store what differs from the defaults. Defaults are not written, so a later
        version can change them (model names are retired every few months)."""
        options = self.settings.service_options.setdefault(self.cls.id, {})
        for f in self.cls.config_fields:
            w = self.widgets[f.key]
            value: bool | str
            if isinstance(w, QCheckBox):
                value = w.isChecked()
            elif isinstance(w, QComboBox):
                value = w.currentText().strip()
            elif isinstance(w, QLineEdit):
                value = w.text().strip()
            else:  # pragma: no cover - _make_field only creates the three kinds
                continue
            if value == f.default:
                options.pop(f.key, None)
            else:
                options[f.key] = value
        if not options:
            del self.settings.service_options[self.cls.id]

    def cancel_test(self) -> None:
        """Abort any in-flight connectivity test immediately."""
        self._test_seq += 1
        if self._test_cancel is not None:
            self._test_cancel.set()
            self._test_cancel = None
        if self._testing:
            self._testing = False
            try:
                self.test_btn.setEnabled(True)
                self.cancel_test_btn.hide()
                if self.test_result.text() == tr("测试中…"):
                    self.test_result.setText("")
            except RuntimeError:  # widget already destroyed
                pass

    def run_test(self) -> None:
        self.cancel_test()
        self.apply()
        service = self.cls(self.settings)
        self._test_seq += 1
        seq = self._test_seq
        self._testing = True
        self.test_btn.setEnabled(False)
        self.cancel_test_btn.show()
        self.test_result.setText(tr("测试中…"))
        from ..services import QueryRequest
        text = "hello" if service.kind == "dict" else "Hello, world! This is a test."
        req = QueryRequest(text, "en", "zh-Hans", "en")

        # Imports (HTTP client) happen here on the GUI thread, never first on the
        # worker thread (see BaseService.preload).
        self.cls.preload()
        cancel = CancelEvent()
        self._test_cancel = cancel
        bridge = self._bridge

        use_async = (
            self._async_runner is not None
            and not self._async_runner.closed
            and self._async_http_factory is not None
            and supports_native_async(self.cls)
            and self.cls.run is BaseService.run
        )
        if use_async:
            assert self._async_runner is not None
            assert self._async_http_factory is not None
            try:
                preload_async_http()
                ahttp = self._async_http_factory()
            except Exception as e:  # e.g. invalid proxy URL / missing SOCKS support
                self._test_done(tr("✘ 代理设置无效：{e}").format(e=e), False, seq)
                return

            async def awork() -> None:
                out: tuple[str, bool] | None = None
                try:
                    res = await service.run_async(req, AsyncQueryContext(ahttp, cancel_event=cancel))
                    msg = res.copy_text()[:120] or tr("（成功，但结果为空）")
                    out = (f"✔ {msg}", True)
                except (Cancelled, asyncio.CancelledError):
                    return
                except ServiceError as e:
                    out = (f"✘ {e}", False)
                except Exception as e:  # pragma: no cover
                    out = (f"✘ {e!r}", False)
                finally:
                    await ahttp.aclose()
                if out is None or cancel.is_set():
                    return
                try:
                    bridge.done.emit(*out, seq)
                except RuntimeError:  # dialog or custom service editor was closed/deleted while testing
                    pass

            fut: Future[Any] = self._async_runner.submit(awork())
            cancel.on_cancel(fut.cancel)
            return

        try:
            http = self.http_factory()
        except Exception as e:  # e.g. invalid proxy URL / missing SOCKS support
            self._test_done(tr("✘ 代理设置无效：{e}").format(e=e), False, seq)
            return

        def work():
            out: tuple[str, bool] | None = None
            try:
                res = service.run(req, QueryContext(http, cancel_event=cancel))
                msg = res.copy_text()[:120] or tr("（成功，但结果为空）")
                out = (f"✔ {msg}", True)
            except Cancelled:
                return
            except ServiceError as e:
                out = (f"✘ {e}", False)
            except Exception as e:  # pragma: no cover
                out = (f"✘ {e!r}", False)
            finally:
                http.close()
            if out is None or cancel.is_set():
                return
            try:
                bridge.done.emit(*out, seq)
            except RuntimeError:  # dialog or custom service editor was closed/deleted while testing
                pass

        threading.Thread(target=work, daemon=True).start()

    def _test_done(self, msg: str, ok: bool, seq: int | None = None) -> None:
        if seq is not None and seq != self._test_seq:
            return
        self._testing = False
        self._test_cancel = None
        try:
            self.test_btn.setEnabled(True)
            self.cancel_test_btn.hide()
            self.test_result.setText(msg)
        except RuntimeError:  # widget already destroyed
            pass


class _LazyEditors:
    """Dict-like view of service editors that creates each ServiceEditor on first access."""

    def __init__(self, dialog: SettingsDialog) -> None:
        self._dialog = dialog
        self._created: dict[str, ServiceEditor] = {}

    def __contains__(self, sid: object) -> bool:
        return isinstance(sid, str) and sid in self._dialog._service_items

    def __getitem__(self, sid: str) -> ServiceEditor:
        if sid not in self._dialog._service_items:
            raise KeyError(sid)
        return self._dialog._ensure_editor(sid)

    def get(self, sid: str, default: ServiceEditor | None = None) -> ServiceEditor | None:
        if sid not in self._dialog._service_items:
            return default
        return self._dialog._ensure_editor(sid)

    def pop(self, sid: str, default: ServiceEditor | None = None) -> ServiceEditor | None:
        return self._created.pop(sid, default)

    def values(self) -> list[ServiceEditor]:
        return [self._dialog._ensure_editor(sid) for sid in self._dialog._service_items]

    def created_values(self) -> list[ServiceEditor]:
        return list(self._created.values())

    def __len__(self) -> int:
        return len(self._dialog._service_items)

    def __iter__(self):
        return iter(self._dialog._service_items)


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, hotkey_errors: dict[str, str] | None = None,
                 parent: QWidget | None = None, async_runner: AsyncLoopThread | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SettingsDialog")
        self.setWindowTitle(tr("Easydict 设置"))
        self.resize(840 if language() == "en" else 780, 580)   # English labels are longer
        self.original = settings
        self.s = copy.deepcopy(settings)
        self.hotkey_errors = hotkey_errors or {}
        self._async_runner = async_runner

        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._general_tab(), tr("通用"))
        self.tabs.addTab(self._hotkey_tab(), tr("快捷键"))
        self.tabs.addTab(self._services_tab(), tr("服务"))
        self.tabs.addTab(self._about_tab(), tr("关于"))
        lay.addWidget(self.tabs)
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

    # ------------------------------------------------------------ general
    def _general_tab(self) -> QWidget:
        s = self.s
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(16, 16, 16, 16)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.first_lang = _lang_combo(s.first_language)
        self.second_lang = _lang_combo(s.second_language)
        form.addRow(tr("第一语言"), self.first_lang)
        form.addRow(tr("第二语言"), self.second_lang)
        hint = QLabel(tr("输入第一语言时翻译为第二语言，其他语言翻译为第一语言。"))
        hint.setWordWrap(True)
        hint.setObjectName("Secondary")
        form.addRow("", hint)

        self.checks: dict[str, QCheckBox] = {}
        for key, label in [
            ("mouse_select_translate", tr("鼠标划词后显示查询图标")),
            ("popup_query_on_hover", tr("鼠标悬停在图标上即查询（否则需点击）")),
            ("popup_require_text_cursor", tr("仅在文本光标（I 形）下划选时显示图标（避免拖动文件等误触发）")),
            ("window_follows_cursor", tr("划词 / 截图翻译时窗口显示在鼠标附近")),
            ("window_auto_height", tr("窗口高度随查询结果自动调整（最高不超过手动拖拽的高度）")),
            ("hide_on_deactivate", tr("窗口失去焦点时自动隐藏（固定时除外）")),
            ("clear_input_on_show", tr("输入翻译时清空上次的输入")),
            ("skip_collapsed_services", tr("折叠的服务不自动查询，展开时再查（节省付费 AI 服务的费用）")),
            ("auto_query_ocr", tr("截图识别后自动翻译")),
            ("auto_copy_ocr_text", tr("截图翻译时自动复制识别出的文字")),
            ("ocr_merge_lines", tr("文字识别时把自动换行的文字合并成段落")),
            ("auto_copy_first_result", tr("自动复制第一个翻译结果")),
            ("auto_play_word_audio", tr("查询单词时自动播放发音")),
            ("restore_clipboard", tr("划词取词后恢复剪贴板原有内容")),
            ("history_enabled", tr("记录查询历史（只保存在本机，可在“查询历史”窗口中搜索、收藏和清空）")),
            ("show_window_on_startup", tr("启动时显示窗口")),
            ("launch_at_login", tr("开机自动启动")),
        ]:
            cb = QCheckBox(label)
            cb.setChecked(bool(getattr(s, key)))
            self.checks[key] = cb
            form.addRow("", cb)

        # each language under its own name, whatever the current interface language is
        self.ui_language = _choice_combo(
            [("system", tr("跟随系统")), ("zh", LANGUAGES["zh-Hans"].name_zh), ("en", LANGUAGES["en"].name_en)],
            s.ui_language)
        form.addRow(tr("界面语言"), self.ui_language)
        language_hint = QLabel(tr("更改界面语言后需要重新启动 Easydict。"))
        language_hint.setWordWrap(True)
        language_hint.setObjectName("Secondary")
        form.addRow("", language_hint)
        self.theme = _choice_combo([("system", tr("跟随系统")), ("light", tr("浅色")), ("dark", tr("深色"))], s.theme)
        form.addRow(tr("外观"), self.theme)
        self.font_size = QSpinBox()
        self.font_size.setRange(11, 22)
        self.font_size.setValue(s.font_size)
        form.addRow(tr("字号"), self.font_size)
        self.tts = _choice_combo([("youdao", tr("有道在线发音（英文）+ 系统语音")), ("system", tr("仅系统语音"))], s.tts_engine)
        form.addRow(tr("发音"), self.tts)
        from ..platform.ocr import rapidocr_installed
        ocr_engines = [("auto", tr("自动（推荐）"))]
        # RapidOCR ships with the app; a source checkout may lack the packages.
        if rapidocr_installed() or s.ocr_engine == "rapidocr":
            ocr_engines.append(("rapidocr", tr("RapidOCR（离线，中文更准）") if rapidocr_installed()
                                else tr("RapidOCR（未安装）")))
        ocr_engines.append(("windows", tr("Windows 系统 OCR")))
        self.ocr = _choice_combo(ocr_engines,
                                 s.ocr_engine)
        form.addRow(tr("OCR 引擎"), self.ocr)
        self.ocr_language = _choice_combo(ocr_language_choices(s.ocr_language), s.ocr_language)
        form.addRow(tr("OCR 语言"), self.ocr_language)
        ocr_hint = QLabel(tr("“自动”引擎：第一、第二语言是中文、英文、日文或常见西欧语言时用 RapidOCR，"
                             "其他语言（如韩文、俄文）用 Windows 系统 OCR。OCR 语言只对 Windows 系统 OCR 生效，"
                             "列出的是系统已安装识别组件的语言。"))
        ocr_hint.setWordWrap(True)
        ocr_hint.setObjectName("Secondary")
        form.addRow("", ocr_hint)
        self.history_limit = QSpinBox()
        self.history_limit.setRange(100, 100000)
        self.history_limit.setSingleStep(500)
        self.history_limit.setSuffix(tr(" 条"))
        self.history_limit.setValue(s.history_limit)
        form.addRow(tr("历史记录上限"), self.history_limit)
        self.popup_ignored_apps = QLineEdit(", ".join(s.popup_ignored_apps))
        self.popup_ignored_apps.setPlaceholderText(tr("进程名用逗号分隔，例如 WindowsTerminal.exe, mstsc.exe"))
        form.addRow(tr("划词忽略应用"), self.popup_ignored_apps)
        self.proxy = QLineEdit(s.proxy)
        self.proxy.setPlaceholderText(tr("留空使用系统代理，例如 http://127.0.0.1:7890"))
        form.addRow(tr("网络代理"), self.proxy)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(3, 120)
        self.timeout.setSuffix(tr(" 秒"))
        self.timeout.setValue(s.timeout)
        form.addRow(tr("超时时间"), self.timeout)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        return scroll

    # ------------------------------------------------------------ hotkeys
    def _hotkey_tab(self) -> QWidget:
        page = QWidget()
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
        note = QLabel(tr("全局快捷键需至少包含 Ctrl / Alt / Shift / Win 之一（F1–F24 除外）。\n"
                      "划词翻译通过模拟 Ctrl+C 获取选中文本。"))
        note.setWordWrap(True)
        note.setObjectName("Secondary")
        form.addRow("", note)
        self.hotkey_status = QLabel("")
        self.hotkey_status.setObjectName("Error")
        form.addRow("", self.hotkey_status)

        from .query_window import IN_APP_SHORTCUTS
        rows = "".join(f"<tr><td style='padding-right:16px'><b>{' / '.join(keys)}</b></td><td>{tr(desc)}</td></tr>"
                       for keys, desc, _ in IN_APP_SHORTCUTS)
        in_app = QLabel(f"<p>{tr('<b>窗口内快捷键</b>（查询窗口激活时可用，不可修改）')}</p>"
                        "<table><tr><td style='padding-right:16px'><b>Enter / Shift+Enter</b></td>"
                        f"<td>{tr('查询 / 换行')}</td></tr>{rows}</table>")
        in_app.setTextFormat(Qt.TextFormat.RichText)
        in_app.setWordWrap(True)
        form.addRow("", in_app)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        return scroll

    # ----------------------------------------------------------- services
    def _services_tab(self) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        left = QVBoxLayout()
        tip = QLabel(tr("勾选启用，拖动排序"))
        tip.setObjectName("Secondary")
        left.addWidget(tip)
        self.service_list = QListWidget()
        self.service_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.service_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.service_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left.addWidget(self.service_list, 1)
        # several OpenAI-compatible services (Groq, SiliconFlow, a local server...) side by side
        self.add_custom_btn = QPushButton(tr("添加自定义服务"))
        menu = QMenu(self.add_custom_btn)
        menu.addAction(tr("空白（手动填写）")).triggered.connect(lambda _=False: self.add_custom_service("", ""))
        menu.addSeparator()
        for source_name, url in CUSTOM_PRESETS:
            name = tr(source_name)
            menu.addAction(name).triggered.connect(lambda _=False, n=name, u=url: self.add_custom_service(n, u))
        self.add_custom_btn.setMenu(menu)
        self.remove_custom_btn = QPushButton(tr("删除"))
        self.remove_custom_btn.setToolTip(tr("删除选中的自定义服务（内置服务不能删除，取消勾选即可停用）"))
        self.remove_custom_btn.clicked.connect(self.remove_current_service)
        row = QHBoxLayout()
        row.addWidget(self.add_custom_btn, 1)
        row.addWidget(self.remove_custom_btn)
        left.addLayout(row)
        lay.addLayout(left)
        self.service_stack = QStackedWidget()
        lay.addWidget(self.service_stack, 1)
        self._service_items: dict[str, QListWidgetItem] = {}
        self.editors = _LazyEditors(self)
        self.editor_pages: dict[str, QScrollArea] = {}
        self.removed_services: set[str] = set()
        enabled = set(self.s.enabled_services)
        for sid in self.s.service_order:
            self._add_service_row(sid, sid in enabled)
        # wide enough for the longest name (English names are longer), within reason
        self.service_list.setFixedWidth(min(270, max(210, self.service_list.sizeHintForColumn(0) + 28)))
        self.service_list.currentItemChanged.connect(self._on_service_selected)
        self.service_list.itemChanged.connect(self._on_service_item_changed)
        self.service_list.setCurrentRow(0)
        return page

    def _service_ids(self) -> list[str]:
        return [self.service_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.service_list.count())]

    def _add_service_row(self, sid: str, checked: bool) -> QListWidgetItem | None:
        cls = service_class(sid)
        if cls is None:
            return None
        item = QListWidgetItem(service_name(sid, self.s))
        item.setToolTip(item.text())
        item.setData(Qt.ItemDataRole.UserRole, sid)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.service_list.addItem(item)
        self._service_items[sid] = item
        return item

    def _ensure_editor(self, sid: str) -> ServiceEditor:
        editor = self.editors._created.get(sid)
        if editor is not None:
            return editor
        cls = service_class(sid)
        item = self._service_items[sid]
        if cls is None:  # pragma: no cover - _add_service_row validates service_class(sid)
            raise KeyError(sid)
        checked = item.checkState() == Qt.CheckState.Checked
        editor = ServiceEditor(
            cls, self.s, self._test_http_client, enabled=checked,
            async_runner=self._async_runner, async_http_factory=self._test_async_http_client,
        )

        def on_editor_toggled(on: bool, item=item) -> None:
            state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
            if item.checkState() != state:
                self.service_list.blockSignals(True)
                try:
                    item.setCheckState(state)
                finally:
                    self.service_list.blockSignals(False)

        editor.enabled_changed.connect(on_editor_toggled)
        name_edit = editor.widgets.get("name")
        if isinstance(name_edit, QLineEdit):  # custom services: the list follows the typed name
            fallback = tr(cls.name)

            def renamed(text: str, item=item, editor=editor, fallback=fallback) -> None:
                label = text.strip() or fallback
                self.service_list.blockSignals(True)
                try:
                    item.setText(label)
                    item.setToolTip(label)
                finally:
                    self.service_list.blockSignals(False)
                editor.title.setText(f"<b>{html.escape(label)}</b>")

            name_edit.textChanged.connect(renamed)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(editor)
        self.service_stack.addWidget(scroll)
        self.editors._created[sid] = editor
        self.editor_pages[sid] = scroll
        return editor

    def _on_service_item_changed(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        editor = self.editors._created.get(sid)
        if editor is None:
            return
        checked = item.checkState() == Qt.CheckState.Checked
        if editor.enable_check.isChecked() != checked:
            editor.enable_check.blockSignals(True)
            try:
                editor.enable_check.setChecked(checked)
            finally:
                editor.enable_check.blockSignals(False)

    def add_custom_service(self, name: str, base_url: str) -> str:
        """Add another OpenAI-compatible service (optionally from a preset); returns its id."""
        sid = new_custom_id(self._service_ids() + list(self.s.service_order) + list(self.removed_services))
        if name:
            self.s.set_service_option(sid, "name", name)
        if base_url:
            self.s.set_service_option(sid, "base_url", base_url)
        item = self._add_service_row(sid, True)
        if item is not None:
            self.service_list.setCurrentItem(item)
            self.service_list.scrollToItem(item)
        return sid

    def remove_current_service(self) -> None:
        item = self.service_list.currentItem()
        sid = item.data(Qt.ItemDataRole.UserRole) if item is not None else ""
        if not sid.startswith(CUSTOM_PREFIX):
            return
        self.service_list.takeItem(self.service_list.row(item))
        self._service_items.pop(sid, None)
        page = self.editor_pages.pop(sid, None)
        if page is not None:
            self.service_stack.removeWidget(page)
            page.deleteLater()
        editor = self.editors.pop(sid, None)
        if editor is not None:
            editor.cancel_test()
        self.removed_services.add(sid)
        self.s.service_options.pop(sid, None)

    def _on_service_selected(self, item: QListWidgetItem | None, _prev=None) -> None:
        if item is None:
            return
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid in self._service_items:
            self._ensure_editor(sid)
        page = self.editor_pages.get(sid)
        if page is not None:
            self.service_stack.setCurrentWidget(page)
        self.remove_custom_btn.setEnabled(sid.startswith(CUSTOM_PREFIX))

    def _test_http_client(self):
        """HTTP client for the 测试 button, using the proxy/timeout typed in this dialog."""
        from ..query import build_http_client
        self.s.proxy = self.proxy.text().strip()
        self.s.timeout = float(self.timeout.value())
        return build_http_client(self.s.proxy, self.s.timeout)

    def _test_async_http_client(self):
        """Async HTTP client for the 测试 button, using the proxy/timeout typed in this dialog."""
        self.s.proxy = self.proxy.text().strip()
        self.s.timeout = float(self.timeout.value())
        return build_async_http_client(self.s.proxy, self.s.timeout)

    # -------------------------------------------------------------- about
    def _about_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 24, 24, 24)
        version = tr("版本 {version}").format(version=__version__)
        lay.addWidget(QLabel(f"<h2>Easydict for Windows</h2><p>{version}</p>"))
        text = QLabel("<br>".join([
            tr("简洁优雅的查词翻译工具：输入翻译、划词翻译、截图 OCR 翻译，多服务同时查询。"), "",
            tr("Windows 版源码：{link}").format(link=f"<a href='{REPO_URL}'>{REPO_URL}</a>"),
            tr("灵感与设计来自 macOS 版 {link}（GPL-3.0）。").format(link=f"<a href='{UPSTREAM_URL}'>tisfeng/Easydict</a>"),
            "", tr("配置文件位置：{path}").format(path=f"<code>{html.escape(self._config_path())}</code>")]))
        text.setWordWrap(True)
        text.setOpenExternalLinks(True)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        lay.addWidget(text)
        lay.addStretch(1)
        return page

    @staticmethod
    def _config_path() -> str:
        from ..config import config_dir
        return str(config_dir() / "config.json")

    # --------------------------------------------------------------- save
    def collect(self) -> Settings | None:
        s = self.s
        s.first_language = self.first_lang.currentData()
        s.second_language = self.second_lang.currentData()
        if s.first_language == s.second_language:
            s.second_language = "en" if s.first_language != "en" else "zh-Hans"
        for key, cb in self.checks.items():
            setattr(s, key, cb.isChecked())
        s.ui_language = self.ui_language.currentData()
        s.theme = self.theme.currentData()
        s.font_size = self.font_size.value()
        s.tts_engine = self.tts.currentData()
        s.ocr_engine = self.ocr.currentData()
        s.ocr_language = self.ocr_language.currentData()
        s.history_limit = self.history_limit.value()
        s.popup_ignored_apps = list(dict.fromkeys(
            part.strip() for part in re.split(r"[,;，；\n]+", self.popup_ignored_apps.text()) if part.strip()
        ))
        s.proxy = self.proxy.text().strip()
        s.timeout = float(self.timeout.value())

        hk = Hotkeys()
        seen: dict[tuple[int, int], str] = {}
        for key, edit in self.hotkey_edits.items():
            seq = edit.keySequence().toString(QKeySequence.SequenceFormat.PortableText)
            if seq:
                try:
                    parsed = parse_hotkey(seq)
                except HotkeyParseError as e:
                    self.hotkey_status.setText(tr("{label}：{seq} 无效（{e}）").format(label=tr(HOTKEY_LABELS[key]), seq=seq, e=e))
                    self.tabs.setCurrentIndex(1)
                    return None
                if parsed in seen:
                    self.hotkey_status.setText(tr("{seq} 同时用于“{first}”和“{second}”").format(
                        seq=seq, first=tr(HOTKEY_LABELS[seen[parsed]]), second=tr(HOTKEY_LABELS[key])))
                    self.tabs.setCurrentIndex(1)
                    return None
                seen[parsed] = key
            setattr(hk, key, seq)
        s.hotkeys = hk

        order, enabled = [], []
        for i in range(self.service_list.count()):
            item = self.service_list.item(i)
            sid = item.data(Qt.ItemDataRole.UserRole)
            order.append(sid)
            if item.checkState() == Qt.CheckState.Checked:
                enabled.append(sid)
        gone = self.removed_services
        s.service_order = order + [x for x in s.service_order if x not in order and x not in gone]
        s.enabled_services = enabled
        s.collapsed_services = [x for x in s.collapsed_services if x not in gone]
        for sid in gone:
            s.service_options.pop(sid, None)
        for editor in self.editors.created_values():
            editor.apply()
        return s

    def _save(self) -> None:
        if self.collect() is not None:
            self.accept()

    def done(self, r: int) -> None:
        for editor in self.editors.created_values():
            editor.cancel_test()
        super().done(r)

    def result_settings(self) -> Settings:
        return self.s
