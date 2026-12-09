"""Query history and favourites, stored locally in SQLite (``history.db`` next to the config).

:class:`HistoryStore` is plain sqlite3 (GUI thread only); :class:`HistoryRecorder` feeds it
from the query controller's signals.
"""

from __future__ import annotations

import csv
import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .services import QueryRequest, QueryResult, service_name

log = logging.getLogger(__name__)

MAX_TEXT_LENGTH = 10_000      # longer queries (whole documents) are not recorded
MAX_RESULT_LENGTH = 2_000     # the stored result is a summary for the list, not a cache

_SCHEMA = """
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL DEFAULT '',
    service TEXT NOT NULL DEFAULT '',
    favorite INTEGER NOT NULL DEFAULT 0,
    count INTEGER NOT NULL DEFAULT 1,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    UNIQUE (text, target)
);
CREATE INDEX IF NOT EXISTS history_updated ON history (updated DESC);
"""
_COLUMNS = "id, text, source, target, result, service, favorite, count, created, updated"


@dataclass
class HistoryEntry:
    id: int
    text: str
    source: str
    target: str
    result: str
    service: str
    favorite: bool
    count: int
    created: float
    updated: float


def _entry(row: tuple) -> HistoryEntry:
    return HistoryEntry(row[0], row[1], row[2], row[3], row[4], row[5], bool(row[6]), row[7], row[8], row[9])


class HistoryStore:
    """One row per (text, target language); querying the same thing again moves it to the top."""

    def __init__(self, path: Path | str | None) -> None:
        self.path = str(path) if path is not None else ":memory:"
        try:
            if path is not None:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._db = self._open(self.path)
        except (sqlite3.Error, OSError):
            # A damaged or locked file must not take the translator down with it.
            log.exception("cannot open history database %s; history is kept in memory for this session", self.path)
            self._db = self._open(":memory:")

    @staticmethod
    def _open(path: str) -> sqlite3.Connection:
        db = sqlite3.connect(path, timeout=3)
        try:
            if path != ":memory:":
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=NORMAL")
            db.executescript(_SCHEMA)
            db.commit()
        except sqlite3.Error:
            db.close()
            raise
        return db

    def close(self) -> None:
        try:
            self._db.close()
        except sqlite3.Error:  # pragma: no cover
            pass

    # ------------------------------------------------------------- writing
    def add(self, text: str, source: str, target: str, now: float | None = None) -> int | None:
        """Record a query; returns the entry id (None when the text is not recorded)."""
        text = text.strip()
        if not text or len(text) > MAX_TEXT_LENGTH:
            return None
        now = time.time() if now is None else now
        with self._db:
            return self._add_in_tx(text, source, target, now)

    def _add_in_tx(self, text: str, source: str, target: str, now: float) -> int | None:
        self._db.execute(
            "INSERT INTO history (text, source, target, created, updated) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (text, target) DO UPDATE SET count = count + 1, updated = excluded.updated, "
            "source = excluded.source", (text, source, target, now, now))
        row = self._db.execute("SELECT id FROM history WHERE text = ? AND target = ?", (text, target)).fetchone()
        return int(row[0]) if row else None

    def record_start(self, text: str, source: str, target: str, limit: int,
                     discard_id: int | None = None, now: float | None = None) -> tuple[int | None, bool]:
        """Batch discard + add + conditional prune into a single SQLite transaction.

        Returns ``(entry_id, is_fresh)`` where ``is_fresh`` is True if the row was newly
        created (count == 1 and not starred).
        """
        text = text.strip()
        if not text or len(text) > MAX_TEXT_LENGTH:
            return None, False
        now = time.time() if now is None else now
        with self._db:
            if discard_id is not None:
                self._db.execute("DELETE FROM history WHERE id = ? AND favorite = 0 AND result = ''", (discard_id,))
            entry_id = self._add_in_tx(text, source, target, now)
            fresh = False
            if entry_id is not None:
                row = self._db.execute("SELECT count, favorite FROM history WHERE id = ?", (entry_id,)).fetchone()
                fresh = row is not None and row[0] == 1 and not row[1]
            # Only run the prune DELETE when non-favorite rows actually exceed the limit.
            non_fav = int(self._db.execute("SELECT COUNT(*) FROM history WHERE favorite = 0").fetchone()[0])
            if non_fav > max(0, limit):
                self._db.execute(
                    "DELETE FROM history WHERE favorite = 0 AND id NOT IN "
                    "(SELECT id FROM history WHERE favorite = 0 ORDER BY updated DESC, id DESC LIMIT ?)",
                    (max(0, limit),))
        return entry_id, fresh

    def set_result(self, entry_id: int, service: str, result: str) -> None:
        with self._db:
            self._db.execute("UPDATE history SET result = ?, service = ? WHERE id = ?",
                             (result.strip()[:MAX_RESULT_LENGTH], service, entry_id))

    def set_source(self, entry_id: int, source: str) -> None:
        with self._db:
            self._db.execute("UPDATE history SET source = ? WHERE id = ?", (source, entry_id))

    def set_favorite(self, entry_id: int, favorite: bool) -> None:
        with self._db:
            self._db.execute("UPDATE history SET favorite = ? WHERE id = ?", (int(favorite), entry_id))

    def delete(self, entry_ids: list[int]) -> None:
        with self._db:
            self._db.executemany("DELETE FROM history WHERE id = ?", [(i,) for i in entry_ids])

    def discard_unused(self, entry_id: int) -> bool:
        """Delete an entry unless it is starred or has a result (an abandoned attempt)."""
        with self._db:
            cur = self._db.execute("DELETE FROM history WHERE id = ? AND favorite = 0 AND result = ''", (entry_id,))
        return cur.rowcount > 0

    def clear(self, keep_favorites: bool = True) -> int:
        with self._db:
            cur = self._db.execute("DELETE FROM history" + (" WHERE favorite = 0" if keep_favorites else ""))
        return cur.rowcount

    def prune(self, limit: int) -> int:
        """Keep the ``limit`` most recent entries; favourites are never removed."""
        with self._db:
            cur = self._db.execute(
                "DELETE FROM history WHERE favorite = 0 AND id NOT IN "
                "(SELECT id FROM history WHERE favorite = 0 ORDER BY updated DESC, id DESC LIMIT ?)", (max(0, limit),))
        return cur.rowcount

    # ------------------------------------------------------------- reading
    def get(self, entry_id: int) -> HistoryEntry | None:
        row = self._db.execute(f"SELECT {_COLUMNS} FROM history WHERE id = ?", (entry_id,)).fetchone()
        return _entry(row) if row else None

    def find(self, text: str, target: str) -> HistoryEntry | None:
        row = self._db.execute(f"SELECT {_COLUMNS} FROM history WHERE text = ? AND target = ?",
                               (text.strip(), target)).fetchone()
        return _entry(row) if row else None

    def search(self, query: str = "", favorites_only: bool = False, limit: int = 500) -> list[HistoryEntry]:
        where, params = [], []
        query = query.strip()
        if query:
            pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(text LIKE ? ESCAPE '\\' OR result LIKE ? ESCAPE '\\')")
            params += [pattern, pattern]
        if favorites_only:
            where.append("favorite = 1")
        sql = f"SELECT {_COLUMNS} FROM history"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated DESC, id DESC LIMIT ?"
        return [_entry(r) for r in self._db.execute(sql, (*params, limit))]

    def count(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM history").fetchone()[0])

    def export_csv(self, path: Path | str) -> int:
        """Write every entry (newest first) as CSV; utf-8-sig so Excel reads Chinese correctly."""
        rows = self._db.execute(f"SELECT {_COLUMNS} FROM history ORDER BY updated DESC, id DESC").fetchall()
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["time", "text", "result", "source", "target", "service", "favorite", "count"])
            for row in rows:
                e = _entry(row)
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.updated))
                writer.writerow([stamp, e.text, e.result, e.source, e.target, e.service, int(e.favorite), e.count])
        return len(rows)


class HistoryRecorder(QObject):
    """Records queries from the controller: the text when a query starts, then the best
    result (preferring the user's configured service order) as a summary.
    ``settings.history_enabled`` turns recording off; favourites can still be added
    explicitly (including their current translation result)."""

    changed = Signal()

    def __init__(self, store, history: HistoryStore, controller, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store, self.history, self.controller = store, history, controller
        self._qid = 0
        self._entry_id: int | None = None
        self._text = ""
        self._target = ""
        self._fresh = False           # the entry was created by the current query
        self._shown_rank: dict[str, int] = {}
        self._best_rank: int | None = None
        self._best_sid: str | None = None
        self._best_result: tuple[str, str] | None = None  # (service_name, text) kept even if recording is off
        controller.started.connect(self._on_started)
        controller.finished.connect(self._on_finished)
        controller.redetected.connect(self._on_redetected)
        if hasattr(controller, "services_updated"):
            controller.services_updated.connect(self._on_services_updated)

    def _on_services_updated(self, qid: int, _req: QueryRequest, shown: list,
                             _added: list, _deferred: list) -> None:
        if qid == self._qid:
            self._shown_rank = {sid: i for i, sid in enumerate(shown)}
            if self._best_sid is not None:
                self._best_rank = self._shown_rank.get(self._best_sid)

    def _on_started(self, qid: int, req: QueryRequest, shown: list, _deferred: list) -> None:
        if (getattr(self.controller, "redispatched", False) and self._entry_id is not None
                and (req.text, req.target) == (self._text, self._target)):
            # Re-dispatched with the same target (the applicable services changed after
            # re-detection): same history row, the query was not asked again.
            self._qid = qid
            self._shown_rank = {sid: i for i, sid in enumerate(shown)}
            self._set_source(req)
            return
        previous = self._entry_id if self._fresh and self._best_result is None and self._text == req.text else None
        self._qid, self._entry_id, self._text, self._target = qid, None, req.text, req.target
        self._fresh = False
        self._shown_rank = {sid: i for i, sid in enumerate(shown)}
        self._best_rank = None
        self._best_sid = None
        self._best_result = None
        s = self.store.settings
        if not s.history_enabled:
            return
        try:
            self._entry_id, self._fresh = self.history.record_start(
                req.text, req.from_lang, req.target, s.history_limit, discard_id=previous)
        except sqlite3.Error:
            log.exception("could not record the query")
        self.changed.emit()

    def _on_redetected(self, qid: int, req: QueryRequest) -> None:
        if qid == self._qid:
            self._set_source(req)

    def _set_source(self, req: QueryRequest) -> None:
        if self._entry_id is None:
            return
        try:
            self.history.set_source(self._entry_id, req.from_lang)
        except sqlite3.Error:
            log.exception("could not record the detected language")
            return
        self.changed.emit()

    def _on_finished(self, qid: int, sid: str, result: QueryResult) -> None:
        if qid != self._qid:
            return
        text = result.copy_text()
        if not text:
            return
        rank = self._shown_rank.get(sid, len(self._shown_rank))
        if self._best_rank is not None and rank >= self._best_rank:
            return
        svc_name = service_name(sid, self.store.settings)
        self._best_rank = rank
        self._best_sid = sid
        self._best_result = (svc_name, text)
        if self._entry_id is None:
            return
        try:
            self.history.set_result(self._entry_id, svc_name, text)
        except sqlite3.Error:
            log.exception("could not record the result")
        self.changed.emit()

    def is_favorite(self, req: QueryRequest) -> bool:
        try:
            entry = self.history.find(req.text, req.target)
        except sqlite3.Error:  # a damaged database must not break the query window
            log.exception("could not read the history")
            return False
        return entry is not None and entry.favorite

    def toggle_favorite(self, req: QueryRequest) -> bool:
        """Star / unstar a query (adds it even when recording is off, preserving its
        current translation summary). Returns the new state."""
        try:
            entry = self.history.find(req.text, req.target)
            entry_id = entry.id if entry is not None else self.history.add(req.text, req.from_lang, req.target)
            if entry_id is None:
                return False
            favorite = not (entry is not None and entry.favorite)
            if not favorite and not self.store.settings.history_enabled:
                self.history.delete([entry_id])      # recording is off: it was only kept for the star
                if self._entry_id == entry_id:
                    self._entry_id = None
            else:
                self.history.set_favorite(entry_id, favorite)
                if favorite and (req.text.strip(), req.target) == (self._text, self._target):
                    if self._entry_id is None:
                        self._entry_id = entry_id    # late results will populate this starred row too
                    if self._best_result is not None and (entry is None or not entry.result):
                        self.history.set_result(entry_id, *self._best_result)
        except sqlite3.Error:
            log.exception("could not update the history")
            return False
        self.changed.emit()
        return favorite
