"""The "general" page of the settings, grouped into sections."""

from __future__ import annotations

import re

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QScrollArea,
    QSpinBox,
    QWidget,
)

from ..config import Settings
from ..i18n import tr
from ..languages import LANGUAGE_CODES, LANGUAGES, display_name
from ..platform import ocr
from .widgets import Hint, divider


def _lang_combo(current: str) -> QComboBox:
    c = QComboBox()
    for code in LANGUAGE_CODES:
        c.addItem(display_name(code), code)
    c.setCurrentIndex(max(0, c.findData(current)))
    c.setMaximumWidth(280)
    return c


def _choice_combo(items: list[tuple[str, str]], current: str, max_width: int = 340) -> QComboBox:
    c = QComboBox()
    for value, label in items:
        c.addItem(label, value)
    c.setCurrentIndex(max(0, c.findData(current)))
    c.setMaximumWidth(max_width)
    return c


def _init_spin(box: QSpinBox | QDoubleSpinBox, value: float) -> None:
    box.setValue(value)  # type: ignore[arg-type]
    box.setMaximumWidth(160)


def ocr_language_choices(current: str) -> list[tuple[str, str]]:
    """(value, label) for the OCR language box: automatic + the installed Windows recognizers."""
    items = [("auto", tr("自动"))]
    installed = ocr.windows_ocr_languages()
    for tag in installed:
        name = QLocale(tag).nativeLanguageName()
        items.append((tag, f"{name} ({tag})" if name else tag))
    if current != "auto" and current not in installed:   # e.g. the language pack was removed
        items.append((current, tr("{current}（未安装）").format(current=current)))
    return items


class GeneralPage(QScrollArea):
    """Shows ``settings``; :meth:`collect` writes the choices back to it."""

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        #: check boxes by the name of their setting
        self.checks: dict[str, QCheckBox] = {}
        page = QWidget()
        self.setWidgetResizable(True)
        self.setWidget(page)
        form = QFormLayout(page)
        form.setContentsMargins(22, 12, 22, 20)
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sections = (
            (tr("语言"), self._language_rows),
            (tr("划词翻译"), self._selection_rows),
            (tr("截图与文字识别"), self._ocr_rows),
            (tr("查询结果"), self._result_rows),
            (tr("窗口与外观"), self._window_rows),
            (tr("查询历史"), self._history_rows),
            (tr("启动与网络"), self._system_rows),
        )
        for idx, (title, add_rows) in enumerate(sections):
            if idx > 0:
                form.addRow(divider())
            heading = QLabel(title)
            heading.setObjectName("Section")
            form.addRow(heading)
            add_rows(form)

    def _add_check(self, form: QFormLayout, key: str, label: str, needs: str = "") -> None:
        """A check box for the bool setting ``key``; grayed out while the one of ``needs`` is off."""
        box = QCheckBox(label)
        box.setChecked(bool(getattr(self.settings, key)))
        self.checks[key] = box
        if needs:
            indent = QWidget()
            row = QHBoxLayout(indent)
            row.setContentsMargins(20, 0, 0, 0)
            row.setSpacing(0)
            form.addRow("", indent)
            row.addWidget(box)
            self._enable_with(needs, box)
        else:
            form.addRow("", box)

    def _enable_with(self, key: str, widget: QWidget) -> None:
        self.checks[key].toggled.connect(widget.setEnabled)
        widget.setEnabled(self.checks[key].isChecked())

    def _language_rows(self, form: QFormLayout) -> None:
        self.first_lang = _lang_combo(self.settings.first_language)
        self.second_lang = _lang_combo(self.settings.second_language)
        form.addRow(tr("第一语言"), self.first_lang)
        form.addRow(tr("第二语言"), self.second_lang)
        form.addRow("", Hint(tr("输入第一语言时翻译为第二语言，其他语言翻译为第一语言。")))
        # each language under its own name, whatever the current interface language is
        self.ui_language = _choice_combo(
            [("system", tr("跟随系统")), ("zh", LANGUAGES["zh-Hans"].name_zh), ("en", LANGUAGES["en"].name_en)],
            self.settings.ui_language, max_width=280)
        form.addRow(tr("界面语言"), self.ui_language)
        form.addRow("", Hint(tr("更改界面语言后需要重新启动 Easydict。")))

    def _selection_rows(self, form: QFormLayout) -> None:
        mouse = "mouse_select_translate"
        self._add_check(form, mouse, tr("鼠标划词后显示查询图标"))
        self._add_check(form, "popup_query_on_hover", tr("鼠标悬停在图标上即查询（否则需点击）"), needs=mouse)
        self._add_check(form, "popup_require_text_cursor",
                        tr("仅在文本光标（I 形）下划选时显示图标（避免拖动文件等误触发）"), needs=mouse)
        self.popup_ignored_apps = QLineEdit(", ".join(self.settings.popup_ignored_apps))
        self.popup_ignored_apps.setPlaceholderText(tr("进程名用逗号分隔，例如 WindowsTerminal.exe, mstsc.exe"))
        self.popup_ignored_apps.setMaximumWidth(420)
        form.addRow(tr("划词忽略应用"), self.popup_ignored_apps)
        self._enable_with(mouse, self.popup_ignored_apps)
        self._add_check(form, "restore_clipboard", tr("划词取词后恢复剪贴板原有内容"))

    def _ocr_rows(self, form: QFormLayout) -> None:
        self._add_check(form, "auto_query_ocr", tr("截图识别后自动翻译"))
        self._add_check(form, "auto_copy_ocr_text", tr("截图翻译时自动复制识别出的文字"))
        self._add_check(form, "ocr_merge_lines", tr("文字识别时把自动换行的文字合并成段落"))
        engine = self.settings.ocr_engine
        engines = [("auto", tr("自动（推荐）"))]
        # RapidOCR ships with the app; a source checkout may lack the packages.
        if ocr.rapidocr_installed() or engine == "rapidocr":
            engines.append(("rapidocr", tr("RapidOCR（离线，中文更准）") if ocr.rapidocr_installed()
                            else tr("RapidOCR（未安装）")))
        engines.append(("windows", tr("Windows 系统 OCR")))
        self.ocr = _choice_combo(engines, engine, max_width=340)
        form.addRow(tr("OCR 引擎"), self.ocr)
        self.ocr_language = _choice_combo(ocr_language_choices(self.settings.ocr_language),
                                          self.settings.ocr_language, max_width=340)
        form.addRow(tr("OCR 语言"), self.ocr_language)
        form.addRow("", Hint(tr("“自动”引擎：第一、第二语言是中文、英文、日文或常见西欧语言时用 RapidOCR，"
                                "其他语言（如韩文、俄文）用 Windows 系统 OCR。OCR 语言只对 Windows 系统 OCR 生效，"
                                "列出的是系统已安装识别组件的语言。")))

    def _result_rows(self, form: QFormLayout) -> None:
        self._add_check(form, "skip_collapsed_services", tr("折叠的服务不自动查询，展开时再查（节省付费 AI 服务的费用）"))
        self._add_check(form, "auto_copy_first_result", tr("自动复制第一个翻译结果"))
        self._add_check(form, "auto_play_word_audio", tr("查询单词时自动播放发音"))
        self.tts = _choice_combo([("youdao", tr("有道在线发音（英文）+ 系统语音")), ("system", tr("仅系统语音"))],
                                 self.settings.tts_engine, max_width=340)
        form.addRow(tr("发音"), self.tts)

    def _window_rows(self, form: QFormLayout) -> None:
        self.theme = _choice_combo([("system", tr("跟随系统")), ("light", tr("浅色")), ("dark", tr("深色"))],
                                   self.settings.theme, max_width=280)
        form.addRow(tr("外观"), self.theme)
        self.font_size = QSpinBox()
        self.font_size.setRange(11, 22)
        _init_spin(self.font_size, self.settings.font_size)
        form.addRow(tr("字号"), self.font_size)
        self._add_check(form, "window_follows_cursor", tr("划词 / 截图翻译时窗口显示在鼠标附近"))
        self._add_check(form, "window_auto_height", tr("窗口高度随查询结果自动调整（最高不超过手动拖拽的高度）"))
        self._add_check(form, "hide_on_deactivate", tr("窗口失去焦点时自动隐藏（固定时除外）"))
        self._add_check(form, "clear_input_on_show", tr("输入翻译时清空上次的输入"))

    def _history_rows(self, form: QFormLayout) -> None:
        self._add_check(form, "history_enabled",
                        tr("记录查询历史（只保存在本机，可在“查询历史”窗口中搜索、收藏和清空）"))
        self.history_limit = QSpinBox()
        self.history_limit.setRange(100, 100000)
        self.history_limit.setSingleStep(500)
        self.history_limit.setSuffix(tr(" 条"))
        _init_spin(self.history_limit, self.settings.history_limit)
        form.addRow(tr("历史记录上限"), self.history_limit)
        self._enable_with("history_enabled", self.history_limit)

    def _system_rows(self, form: QFormLayout) -> None:
        self._add_check(form, "launch_at_login", tr("开机自动启动"))
        self._add_check(form, "show_window_on_startup", tr("启动时显示窗口"))
        self.proxy = QLineEdit(self.settings.proxy)
        self.proxy.setPlaceholderText(tr("留空使用系统代理，例如 http://127.0.0.1:7890"))
        self.proxy.setMaximumWidth(420)
        form.addRow(tr("网络代理"), self.proxy)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(3, 120)
        self.timeout.setDecimals(1)
        self.timeout.setSuffix(tr(" 秒"))
        _init_spin(self.timeout, self.settings.timeout)
        form.addRow(tr("超时时间"), self.timeout)

    def collect(self) -> None:
        s = self.settings
        s.first_language = self.first_lang.currentData()
        s.second_language = self.second_lang.currentData()
        if s.first_language == s.second_language:
            s.second_language = "en" if s.first_language != "en" else "zh-Hans"
        for key, box in self.checks.items():
            setattr(s, key, box.isChecked())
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
        self.collect_network()

    def collect_network(self) -> None:
        """Also used by the connection test, before anything is saved."""
        self.settings.proxy = self.proxy.text().strip()
        self.settings.timeout = float(self.timeout.value())
