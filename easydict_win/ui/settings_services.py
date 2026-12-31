"""The "services" page of the settings: enable, order, configure and add services."""

from __future__ import annotations

import html
from collections.abc import Callable

import httpx
from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..config import Settings
from ..i18n import tr
from ..net import AsyncLoopThread
from ..services import CUSTOM_PREFIX, CUSTOM_PRESETS, new_custom_id, service_class, service_name
from .service_editor import ServiceEditor
from .service_icons import service_icon
from .theme import Palette, current_palette


class ServicesPage(QWidget):
    """Changes ``settings`` (the dialog's copy) in place; :meth:`collect` writes the forms to it."""

    def __init__(self, settings: Settings, runner: AsyncLoopThread,
                 http_factory: Callable[[], httpx.AsyncClient],
                 palette: Palette | None = None) -> None:
        super().__init__()
        self.settings, self._runner, self._http_factory = settings, runner, http_factory
        self._palette = palette or current_palette(settings.theme)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(12)
        lay.addLayout(self._service_column())
        self.service_stack = QStackedWidget()
        lay.addWidget(self.service_stack, 1)
        self._service_items: dict[str, QListWidgetItem] = {}
        self._editors: dict[str, ServiceEditor] = {}
        self.editor_pages: dict[str, QScrollArea] = {}
        self.removed_services: set[str] = set()
        enabled = set(settings.enabled_services)
        for sid in settings.service_order:
            self._add_service_row(sid, sid in enabled)
        # wide enough for checkbox + icon + the longest name + scrollbar gutter, within reason
        self.service_list.setFixedWidth(min(294, max(234, self.service_list.sizeHintForColumn(0) + 50)))
        self.service_list.currentItemChanged.connect(self._on_service_selected)
        self.service_list.itemChanged.connect(self._on_service_item_changed)
        self.service_list.setCurrentRow(0)

    def _service_column(self) -> QVBoxLayout:
        left = QVBoxLayout()
        left.setSpacing(8)
        tip = QLabel(tr("勾选启用，拖动排序"))
        tip.setObjectName("Secondary")
        left.addWidget(tip)
        self.service_list = QListWidget()
        self.service_list.setIconSize(QSize(16, 16))
        self.service_list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.service_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.service_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left.addWidget(self.service_list, 1)
        # several OpenAI-compatible services (Groq, SiliconFlow, a local server...) side by side
        self.add_custom_btn = QPushButton(tr("添加自定义服务"))
        self.add_custom_btn.setObjectName("MenuBtn")
        self.add_custom_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(self.add_custom_btn)
        menu.addAction(tr("空白（手动填写）")).triggered.connect(lambda _=False: self.add_custom_service("", ""))
        menu.addSeparator()
        for source_name, url in CUSTOM_PRESETS:
            name = tr(source_name)
            menu.addAction(name).triggered.connect(lambda _=False, n=name, u=url: self.add_custom_service(n, u))
        self.add_custom_btn.setMenu(menu)
        self.remove_custom_btn = QPushButton(tr("删除"))
        self.remove_custom_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.remove_custom_btn.setToolTip(tr("删除选中的自定义服务（内置服务不能删除，取消勾选即可停用）"))
        self.remove_custom_btn.clicked.connect(self.remove_current_service)
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.add_custom_btn, 1)
        row.addWidget(self.remove_custom_btn)
        left.addLayout(row)
        return left

    def show_service(self, sid: str) -> None:
        """Select a service and put the cursor into its first field, usually the API key."""
        item = self._service_items.get(sid)
        if item is not None:
            self.service_list.setCurrentItem(item)
            self.service_list.scrollToItem(item)
            field = next((w for w in self.editor(sid).widgets.values() if isinstance(w, QLineEdit)), None)
            if field is not None:
                field.setFocus()

    def _service_ids(self) -> list[str]:
        return [self.service_list.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.service_list.count())]

    def _add_service_row(self, sid: str, checked: bool) -> QListWidgetItem | None:
        cls = service_class(sid)
        if cls is None:
            return None
        item = QListWidgetItem(service_icon(sid, 16, dark=self._palette.name == "dark"),
                               service_name(sid, self.settings))
        item.setToolTip(item.text())
        item.setData(Qt.ItemDataRole.UserRole, sid)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.service_list.addItem(item)
        self._service_items[sid] = item
        return item

    def editor(self, sid: str) -> ServiceEditor:
        """The form of a service, created when it is first needed."""
        editor = self._editors.get(sid)
        if editor is not None:
            return editor
        cls = service_class(sid)
        item = self._service_items[sid]
        if cls is None:  # pragma: no cover - _add_service_row validates service_class(sid)
            raise KeyError(sid)
        checked = item.checkState() == Qt.CheckState.Checked
        editor = ServiceEditor(cls, self.settings, self._runner, self._http_factory,
                               enabled=checked, palette=self._palette)

        editor.enabled_changed.connect(lambda on: self._show_enabled(item, on))
        name_edit = editor.widgets.get("name")
        if isinstance(name_edit, QLineEdit):  # custom services: the list follows the typed name
            fallback = tr(cls.name)
            name_edit.textChanged.connect(lambda text: self._show_name(item, editor, text.strip() or fallback))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(editor)
        self.service_stack.addWidget(scroll)
        self._editors[sid] = editor
        self.editor_pages[sid] = scroll
        return editor

    def _show_enabled(self, item: QListWidgetItem, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        if item.checkState() != state:
            with QSignalBlocker(self.service_list):
                item.setCheckState(state)

    def _show_name(self, item: QListWidgetItem, editor: ServiceEditor, name: str) -> None:
        with QSignalBlocker(self.service_list):
            item.setText(name)
            item.setToolTip(name)
        editor.title.setText(f"<b>{html.escape(name)}</b>")

    def _on_service_item_changed(self, item: QListWidgetItem) -> None:
        sid = item.data(Qt.ItemDataRole.UserRole)
        editor = self._editors.get(sid)
        if editor is None:
            return
        checked = item.checkState() == Qt.CheckState.Checked
        if editor.enable_check.isChecked() != checked:
            with QSignalBlocker(editor.enable_check):
                editor.enable_check.setChecked(checked)

    def add_custom_service(self, name: str, base_url: str) -> str:
        """Add another OpenAI-compatible service (optionally from a preset); returns its id."""
        sid = new_custom_id(self._service_ids() + list(self.settings.service_order) + list(self.removed_services))
        if name:
            self.settings.set_service_option(sid, "name", name)
        if base_url:
            self.settings.set_service_option(sid, "base_url", base_url)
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
        editor = self._editors.pop(sid, None)
        if editor is not None:
            editor.cancel_test()
        self.removed_services.add(sid)
        self.settings.service_options.pop(sid, None)

    def _on_service_selected(self, item: QListWidgetItem | None, _prev: QListWidgetItem | None = None) -> None:
        if item is None:
            return
        sid = item.data(Qt.ItemDataRole.UserRole)
        if sid in self._service_items:
            self.editor(sid)
        page = self.editor_pages.get(sid)
        if page is not None:
            self.service_stack.setCurrentWidget(page)
        self.remove_custom_btn.setEnabled(sid.startswith(CUSTOM_PREFIX))

    def collect(self) -> None:
        """Write the order, the enabled services and every opened form to the settings."""
        s, gone, order = self.settings, self.removed_services, self._service_ids()
        s.service_order = order + [x for x in s.service_order if x not in order and x not in gone]
        s.enabled_services = [sid for sid in order
                              if self._service_items[sid].checkState() == Qt.CheckState.Checked]
        s.collapsed_services = [x for x in s.collapsed_services if x not in gone]
        for sid in gone:
            s.service_options.pop(sid, None)
        for editor in self._editors.values():
            editor.apply()

    def cancel_tests(self) -> None:
        for editor in self._editors.values():
            editor.cancel_test()
