"""Query history and favourites window."""

from __future__ import annotations

import logging
import sqlite3
import time
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QKeySequence, QResizeEvent, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..history import HistoryEntry, HistoryStore
from ..i18n import N_, tr
from ..languages import display_name

log = logging.getLogger(__name__)

STAR, NO_STAR = "★", "☆"
COLUMNS = ["", N_("原文"), N_("结果"), N_("语言"), N_("次数"), N_("时间")]


def _one_line(text: str, limit: int = 200) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "…"


class HistoryWindow(QWidget):
    """Lists recorded queries: search, re-query (double click / Enter), star, delete, export."""

    requery = Signal(str)
    requery_entry = Signal(str, str)
    changed = Signal()  # entries were starred, unstarred or deleted here
    closed = Signal()   # window was hidden / closed

    def __init__(self, history: HistoryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window)
        self.setObjectName("HistoryWindow")
        self.setWindowTitle(tr("Easydict 查询历史"))
        self.resize(760, 520)
        self.history = history
        self._deleted: list[HistoryEntry] = []      # in memory only: the file no longer has them
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.addLayout(self._create_filters())
        lay.addWidget(self._create_list(), 1)
        lay.addLayout(self._create_buttons())
        # typing refreshes after a short pause, not on every key
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(200)
        self._search_timer.timeout.connect(self.refresh)
        # live updates from concurrent query signals coalesce bursts within 100 ms
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(100)
        self._live_timer.timeout.connect(self._flush_live_refresh)
        self._pending_live_refresh = False
        self._connect_controls()
        self._loaded_fresh = False
        self.refresh()
        self._loaded_fresh = True

    def _create_filters(self) -> QHBoxLayout:
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("搜索原文或结果"))
        self.search.setAccessibleName(tr("搜索原文或结果"))
        self.search.setClearButtonEnabled(True)
        self.favorites_only = QCheckBox(tr("只看收藏"))
        top.addWidget(self.search, 1)
        top.addWidget(self.favorites_only)
        return top

    def _create_list(self) -> QTreeWidget:
        self.tree = QTreeWidget()
        self.tree.setAccessibleName(tr("查询历史"))
        self.tree.setColumnCount(len(COLUMNS))
        self.tree.setHeaderLabels([tr(c) for c in COLUMNS])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for col in (3, 4, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        self.empty = QLabel(self.tree.viewport())
        self.empty.setObjectName("Secondary")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.tree.viewport().installEventFilter(self)
        return self.tree

    def _create_buttons(self) -> QHBoxLayout:
        bottom = QHBoxLayout()
        self.status = QLabel("")
        self.status.setObjectName("Secondary")
        self.requery_btn = QPushButton(tr("重新查询"))
        self.requery_btn.setObjectName("Primary")
        self.favorite_btn = QPushButton(tr("收藏 / 取消收藏"))
        self.delete_btn = QPushButton(tr("删除"))
        self.undo_btn = QPushButton(tr("撤销删除"))
        self.undo_btn.hide()        # only offered right after deleting
        self.export_btn = QPushButton(tr("导出 CSV…"))
        self.clear_btn = QPushButton(tr("清空…"))
        bottom.addWidget(self.status, 1)
        for b in (self.undo_btn, self.requery_btn, self.favorite_btn, self.delete_btn, self.export_btn, self.clear_btn):
            bottom.addWidget(b)
        return bottom

    def _connect_controls(self) -> None:
        self.search.textChanged.connect(lambda _: self._search_timer.start())
        self.favorites_only.toggled.connect(lambda _: self.refresh())
        self.tree.itemActivated.connect(lambda item, _col: self._requery_item(item))
        self.tree.itemClicked.connect(self._on_item_clicked)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.requery_btn.clicked.connect(self.requery_selected)
        self.favorite_btn.clicked.connect(self.toggle_favorite_selected)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.export_btn.clicked.connect(self.export)
        self.clear_btn.clicked.connect(self.clear)
        self.undo_btn.clicked.connect(self.undo_delete)
        delete = QShortcut(QKeySequence(Qt.Key.Key_Delete), self.tree)
        delete.setContext(Qt.ShortcutContext.WidgetShortcut)
        delete.activated.connect(self.delete_selected)
        undo = QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self)
        undo.activated.connect(self.undo_delete)
        QShortcut(QKeySequence("Ctrl+F"), self).activated.connect(self.search.setFocus)
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self).activated.connect(self.close)

    # ------------------------------------------------------------- content
    def refresh_if_visible(self) -> None:
        if not self.isVisible():
            self._loaded_fresh = False
            self._pending_live_refresh = False
            self._live_timer.stop()
            return
        if not self._live_timer.isActive():
            # Leading edge: refresh right away, then coalesce burst signals during the window.
            self._pending_live_refresh = False
            self._live_timer.start()
            self.refresh()
        else:
            self._pending_live_refresh = True

    def _flush_live_refresh(self) -> None:
        if self._pending_live_refresh and self.isVisible():
            self._pending_live_refresh = False
            self._live_timer.start()
            self.refresh()

    def refresh(self) -> None:
        selected = {e.id for e in self.selected_entries()}
        try:
            entries = self.history.search(self.search.text(), self.favorites_only.isChecked())
            total = self.history.count()
        except sqlite3.Error:  # e.g. the database was closed while the app is quitting
            log.exception("could not read the history")
            return
        items: list[QTreeWidgetItem] = []
        to_select: list[QTreeWidgetItem] = []
        for e in entries:
            item = QTreeWidgetItem([
                STAR if e.favorite else NO_STAR, _one_line(e.text), _one_line(e.result),
                f"{display_name(e.source)} → {display_name(e.target)}", str(e.count),
                time.strftime("%Y-%m-%d %H:%M", time.localtime(e.updated))])
            item.setData(0, Qt.ItemDataRole.UserRole, e)
            item.setToolTip(1, e.text[:2000])
            item.setToolTip(2, e.result)
            item.setTextAlignment(0, Qt.AlignmentFlag.AlignCenter)
            item.setTextAlignment(4, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            items.append(item)
            if e.id in selected:
                to_select.append(item)
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            if items:
                self.tree.addTopLevelItems(items)
            for item in to_select:
                item.setSelected(True)
        finally:
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
        shown = len(entries)
        self.status.setText(tr("共 {total} 条").format(total=total) if shown == total else tr("显示 {shown} / {total} 条").format(shown=shown, total=total))
        if not shown:
            self.empty.setText(tr("还没有记录：查询过的文字会出现在这里") if not total else tr("没有符合条件的记录"))
        self.empty.setVisible(not shown)
        self._update_buttons()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if obj is self.tree.viewport() and isinstance(event, QResizeEvent):
            self.empty.resize(event.size())
        return super().eventFilter(obj, event)

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if self._loaded_fresh:
            self._loaded_fresh = False
        else:
            self.refresh()

    def hideEvent(self, event: QHideEvent) -> None:
        self._search_timer.stop()  # no refresh behind the scenes (the store may be closed by then)
        self._live_timer.stop()
        self._pending_live_refresh = False
        self._loaded_fresh = False
        self._set_undo([])
        super().hideEvent(event)
        self.closed.emit()

    def selected_entries(self) -> list[HistoryEntry]:
        return [item.data(0, Qt.ItemDataRole.UserRole) for item in self.tree.selectedItems()]

    def _update_buttons(self) -> None:
        n = len(self.tree.selectedItems())
        self.requery_btn.setEnabled(n == 1)
        self.favorite_btn.setEnabled(n > 0)
        self.delete_btn.setEnabled(n > 0)

    # ------------------------------------------------------------- actions
    def _requery_item(self, item: QTreeWidgetItem) -> None:
        entry: HistoryEntry = item.data(0, Qt.ItemDataRole.UserRole)
        self.requery.emit(entry.text)
        self.requery_entry.emit(entry.text, entry.target)

    def requery_selected(self) -> None:
        items = self.tree.selectedItems()
        if len(items) == 1:
            self._requery_item(items[0])

    def _on_item_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 0:  # the star column toggles directly
            entry: HistoryEntry = item.data(0, Qt.ItemDataRole.UserRole)
            self._mutate(lambda: self.history.set_favorite(entry.id, not entry.favorite))

    def toggle_favorite_selected(self) -> None:
        entries = self.selected_entries()
        if not entries:
            return
        favorite = not all(e.favorite for e in entries)   # mixed selection: star them all
        self._mutate(lambda: self.history.set_favorites([e.id for e in entries], favorite))

    def delete_selected(self) -> None:
        entries = self.selected_entries()
        if entries and self._mutate(lambda: self.history.delete([e.id for e in entries])):
            self._set_undo(entries)
            self.status.setText(tr("已删除 {n} 条").format(n=len(entries)))

    def undo_delete(self) -> None:
        entries = self._deleted
        if entries and self._mutate(lambda: self.history.restore(entries)):
            self._set_undo([])

    def _set_undo(self, entries: list[HistoryEntry]) -> None:
        self._deleted = entries
        self.undo_btn.setVisible(bool(entries))

    def _mutate(self, change: Callable[[], object]) -> bool:
        """Run a database change, refresh, and tell the app (the query window's star may follow)."""
        ok = True
        try:
            change()
        except sqlite3.Error:
            log.exception("could not change the history")
            ok = False
        self.refresh()
        self.changed.emit()
        return ok

    def export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, tr("导出查询历史"), "easydict-history.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            n = self.history.export_csv(path)
        except (OSError, sqlite3.Error) as e:
            QMessageBox.warning(self, tr("导出失败"), str(e))
            return
        self.status.setText(tr("已导出 {n} 条到 {path}").format(n=n, path=path))

    def clear(self) -> None:
        answer = QMessageBox.question(self, tr("清空查询历史"), tr("删除全部历史记录？收藏的条目会保留。"))
        if answer == QMessageBox.StandardButton.Yes:
            self._set_undo([])
            self._mutate(lambda: self.history.clear(keep_favorites=True))
