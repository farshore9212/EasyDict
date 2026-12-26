"""The form with the options of one service, and its connection test."""

from __future__ import annotations

import asyncio
import html
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any

import httpx
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..i18n import tr
from ..net import AsyncLoopThread, preload_async_http
from ..services import (
    AsyncQueryContext,
    BaseService,
    CancelEvent,
    Cancelled,
    ConfigField,
    QueryRequest,
    ServiceError,
    service_name,
)
from .widgets import Hint


class _TestBridge(QObject):
    done = Signal(str, bool, int)


class ServiceEditor(QWidget):
    """Form for one service's options."""

    enabled_changed = Signal(bool)

    def __init__(self, cls: type[BaseService], settings: Settings, runner: AsyncLoopThread,
                 http_factory: Callable[[], httpx.AsyncClient], enabled: bool = True) -> None:
        super().__init__()
        self.cls, self.settings, self.http_factory = cls, settings, http_factory
        self._runner = runner
        self.widgets: dict[str, QWidget] = {}
        self._bridge = _TestBridge(self)
        self._bridge.done.connect(self._test_done)
        self._test_cancel: CancelEvent | None = None
        self._test_seq = 0
        self._testing = False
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
            lay.addWidget(Hint(tr(cls.description)))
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
                form.addRow("", Hint(tr(f.help)))
        lay.addLayout(form)
        if not cls.config_fields:
            lay.addWidget(Hint(tr("该服务无需配置。")))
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

    def _value(self, f: ConfigField) -> Any:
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
        text = "hello" if service.kind == "dict" else "Hello, world! This is a test."
        req = QueryRequest(text, "en", "zh-Hans", "en")

        # Imports (HTTP client) happen here on the GUI thread, never first on the
        # worker thread (see BaseService.preload).
        self.cls.preload()
        cancel = CancelEvent()
        self._test_cancel = cancel
        bridge = self._bridge

        try:
            preload_async_http()
            http = self.http_factory()
        except Exception as e:  # e.g. invalid proxy URL / missing SOCKS support
            self._test_done(tr("✘ 代理设置无效：{e}").format(e=e), False, seq)
            return

        async def work() -> None:
            out: tuple[str, bool] | None = None
            try:
                res = await service.run_async(req, AsyncQueryContext(http, cancel_event=cancel))
                msg = res.copy_text()[:120] or tr("（成功，但结果为空）")
                out = (f"✔ {msg}", True)
            except (Cancelled, asyncio.CancelledError):
                return
            except ServiceError as e:
                out = (f"✘ {e}", False)
            except Exception as e:  # pragma: no cover
                out = (f"✘ {e!r}", False)
            finally:
                await http.aclose()
            if out is None or cancel.is_set():
                return
            try:
                bridge.done.emit(*out, seq)
            except RuntimeError:  # dialog or custom service editor was closed/deleted while testing
                pass

        fut: Future[Any] = self._runner.submit(work())
        cancel.on_cancel(fut.cancel)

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
