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
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject, Signal

from .i18n import tr
from .services import QueryRequest, QueryResult, service_name

if TYPE_CHECKING:
    from .config import ConfigStore
    from .query import QueryController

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
CREATE INDEX IF NOT EXISTS history_non_fav_updated ON history (updated DESC, id DESC) WHERE favorite = 0;
"""

_FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS history_fts USING fts5(
    text, result, content='history', content_rowid='id', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS history_fts_ai AFTER INSERT ON history BEGIN
    INSERT INTO history_fts(rowid, text, result) VALUES (new.id, new.text, new.result);
END;
CREATE TRIGGER IF NOT EXISTS history_fts_ad AFTER DELETE ON history BEGIN
    INSERT INTO history_fts(history_fts, rowid, text, result) VALUES ('delete', old.id, old.text, old.result);
END;
CREATE TRIGGER IF NOT EXISTS history_fts_au AFTER UPDATE OF text, result ON history BEGIN
    INSERT INTO history_fts(history_fts, rowid, text, result) VALUES ('delete', old.id, old.text, old.result);
    INSERT INTO history_fts(rowid, text, result) VALUES (new.id, new.text, new.result);
END;
"""
_COLUMNS = "id, text, source, target, result, service, favorite, count, created, updated"
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: str) -> str:
    """Neutralize spreadsheet formula injection when exported CSV is opened in Excel."""
    return "'" + value if value and value[0] in _CSV_FORMULA_PREFIXES else value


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


def _entry(row: tuple[Any, ...]) -> HistoryEntry:
    return HistoryEntry(row[0], row[1], row[2], row[3], row[4], row[5], bool(row[6]), row[7], row[8], row[9])


class HistoryStore:
    """One row per (text, target language); querying the same thing again moves it to the top."""

    def __init__(self, path: Path | str | None) -> None:
        self.path = str(path) if path is not None else ":memory:"
        self._has_fts = False
        self._non_fav_count: int | None = None
        try:
            if path is not None:
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self._db, self._has_fts = self._open(self.path)
        except (sqlite3.Error, OSError):
            # A damaged or locked file must not take the translator down with it.
            log.exception("cannot open history database %s; history is kept in memory for this session", self.path)
            self._db, self._has_fts = self._open(":memory:")

    @staticmethod
    def _open(path: str) -> tuple[sqlite3.Connection, bool]:
        db = sqlite3.connect(path, timeout=3)
        has_fts = False
        try:
            if path != ":memory:":
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA secure_delete=ON")   # deleted queries are overwritten, not just unlinked
            had_fts = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'history_fts'"
            ).fetchone() is not None
            db.executescript(_SCHEMA)
            try:
                db.executescript(_FTS_SCHEMA)
                if not had_fts:
                    has_rows = db.execute("SELECT 1 FROM history LIMIT 1").fetchone() is not None
                    if has_rows:
                        db.execute("INSERT INTO history_fts(history_fts) VALUES ('rebuild')")
                has_fts = True
            except sqlite3.OperationalError:
                log.info("SQLite FTS5 trigram unavailable; falling back to LIKE search")
            db.commit()
        except sqlite3.Error:
            db.close()
            raise
        return db, has_fts

    def close(self) -> None:
        try:
            self._db.close()
        except sqlite3.Error:  # pragma: no cover
            pass

    def _get_non_fav_count(self) -> int:
        if self._non_fav_count is None:
            self._non_fav_count = int(self._db.execute("SELECT COUNT(*) FROM history WHERE favorite = 0").fetchone()[0])
        return self._non_fav_count

    # ------------------------------------------------------------- writing
    def add(self, text: str, source: str, target: str, now: float | None = None) -> int | None:
        """Record a query; returns the entry id (None when the text is not recorded)."""
        text = text.strip()
        if not text or len(text) > MAX_TEXT_LENGTH:
            return None
        now = time.time() if now is None else now
        with self._db:
            entry_id = self._add_in_tx(text, source, target, now)
        self._non_fav_count = None
        return entry_id

    def _add_in_tx(self, text: str, source: str, target: str, now: float) -> int | None:
        self._db.execute(
            "INSERT INTO history (text, source, target, created, updated) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT (text, target) DO UPDATE SET count = count + 1, updated = excluded.updated, "
            "source = excluded.source", (text, source, target, now, now))
        row = self._db.execute("SELECT id FROM history WHERE text = ? AND target = ?", (text, target)).fetchone()
        return int(row[0]) if row else None

    def record_start(self, text: str, source: str, target: str, limit: int,
                     discard_id: int | None = None, now: float | None = None,
                     discard_answered: bool = False) -> tuple[int | None, bool]:
        """Batch discard + add + conditional prune into a single SQLite transaction.

        Returns ``(entry_id, is_fresh)`` where ``is_fresh`` is True if the row was newly
        created (count == 1 and not starred).
        """
        text = text.strip()
        if not text or len(text) > MAX_TEXT_LENGTH:
            return None, False
        now = time.time() if now is None else now
        non_fav = self._get_non_fav_count()
        try:
            with self._db:
                if discard_id is not None:
                    if discard_answered:
                        cur = self._db.execute("DELETE FROM history WHERE id = ? AND favorite = 0", (discard_id,))
                    else:
                        cur = self._db.execute(
                            "DELETE FROM history WHERE id = ? AND favorite = 0 AND result = ''", (discard_id,))
                    non_fav = max(0, non_fav - cur.rowcount)
                entry_id = self._add_in_tx(text, source, target, now)
                fresh = False
                if entry_id is not None:
                    row = self._db.execute("SELECT count, favorite FROM history WHERE id = ?", (entry_id,)).fetchone()
                    fresh = row is not None and row[0] == 1 and not row[1]
                    if fresh:
                        non_fav += 1
                cap = max(0, limit)
                if non_fav > cap:
                    cur = self._db.execute(
                        "DELETE FROM history WHERE favorite = 0 AND id NOT IN "
                        "(SELECT id FROM history WHERE favorite = 0 ORDER BY updated DESC, id DESC LIMIT ?)",
                        (cap,))
                    non_fav = max(0, non_fav - cur.rowcount)
        except sqlite3.Error:
            self._non_fav_count = None
            raise
        self._non_fav_count = non_fav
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
        self._non_fav_count = None

    def set_favorites(self, entry_ids: list[int], favorite: bool) -> None:
        """Batch-update favorite status in a single SQLite transaction."""
        if not entry_ids:
            return
        flag = int(favorite)
        with self._db:
            self._db.executemany("UPDATE history SET favorite = ? WHERE id = ?", [(flag, i) for i in entry_ids])
        self._non_fav_count = None

    def delete(self, entry_ids: list[int]) -> None:
        with self._db:
            self._db.executemany("DELETE FROM history WHERE id = ?", [(i,) for i in entry_ids])
        self._non_fav_count = None
        self._scrub()

    def restore(self, entries: list[HistoryEntry]) -> int:
        """Put deleted entries back as they were; one queried again in the meantime stays as it is."""
        rows = [(e.id, e.text, e.source, e.target, e.result, e.service, int(e.favorite), e.count, e.created, e.updated)
                for e in entries]
        with self._db:
            cur = self._db.executemany(
                f"INSERT OR IGNORE INTO history ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        self._non_fav_count = None
        return cur.rowcount

    def discard_unused(self, entry_id: int) -> bool:
        """Delete an entry unless it is starred or has a result (an abandoned attempt)."""
        with self._db:
            cur = self._db.execute("DELETE FROM history WHERE id = ? AND favorite = 0 AND result = ''", (entry_id,))
        if cur.rowcount:
            self._non_fav_count = None
        return cur.rowcount > 0

    def clear(self, keep_favorites: bool = True) -> int:
        with self._db:
            cur = self._db.execute("DELETE FROM history" + (" WHERE favorite = 0" if keep_favorites else ""))
        self._non_fav_count = 0
        self._scrub(everything=True)
        return cur.rowcount

    def _scrub(self, everything: bool = False) -> None:
        """Remove what the user deleted from the files too. ``secure_delete`` misses the stale copies
        a page split leaves in unused page space, so rewrite the database (3 ms for 2,000 entries,
        125 ms for 100,000); old page images stay in the WAL until it is truncated. ``everything``
        also rebuilds the search index, which keeps the three-letter pieces of deleted text."""
        try:
            if everything and self._has_fts:
                with self._db:
                    self._db.execute("INSERT INTO history_fts(history_fts) VALUES ('rebuild')")
            self._db.execute("VACUUM")
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except sqlite3.Error:       # the entries are gone from the list in any case
            log.warning("could not scrub deleted history entries from the file", exc_info=True)

    def prune(self, limit: int) -> int:
        """Keep the ``limit`` most recent entries; favourites are never removed."""
        with self._db:
            cur = self._db.execute(
                "DELETE FROM history WHERE favorite = 0 AND id NOT IN "
                "(SELECT id FROM history WHERE favorite = 0 ORDER BY updated DESC, id DESC LIMIT ?)", (max(0, limit),))
        self._non_fav_count = None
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
        query = query.strip()
        # FTS5 trigram handles >= 3-char substring searches in O(matches) instead of scanning all rows.
        if query and self._has_fts and len(query) >= 3 and "\x00" not in query:
            fts_query = '"' + query.replace('"', '""') + '"'
            fav_clause = " AND h.favorite = 1" if favorites_only else ""
            cols = ", ".join(f"h.{c.strip()}" for c in _COLUMNS.split(","))
            sql = (
                f"SELECT {cols} FROM history h "
                f"JOIN history_fts f ON f.rowid = h.id "
                f"WHERE history_fts MATCH ?{fav_clause} "
                f"ORDER BY h.updated DESC, h.id DESC LIMIT ?"
            )
            try:
                return [_entry(r) for r in self._db.execute(sql, (fts_query, limit))]
            except sqlite3.OperationalError:
                log.warning("FTS5 search failed for query %r; falling back to LIKE", query, exc_info=True)
        where, params = [], []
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
        cur = self._db.execute(f"SELECT {_COLUMNS} FROM history ORDER BY updated DESC, id DESC")
        written = 0
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["time", "text", "result", "source", "target", "service", "favorite", "count"])
            for row in cur:
                e = _entry(row)
                stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(e.updated))
                writer.writerow([
                    stamp, _csv_safe(e.text), _csv_safe(e.result), e.source, e.target,
                    _csv_safe(e.service), int(e.favorite), e.count,
                ])
                written += 1
        return written


class HistoryRecorder(QObject):
    """Records queries from the controller: the text when a query starts, then the best
    result (preferring the user's configured service order) as a summary.
    ``settings.history_enabled`` turns recording off; favourites can still be added
    explicitly (including their current translation result)."""

    changed = Signal()

    def __init__(self, store: ConfigStore, history: HistoryStore, controller: QueryController,
                 parent: QObject | None = None) -> None:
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

    def _on_services_updated(self, qid: int, _req: QueryRequest, shown: list[str],
                             _added: list[str], _deferred: list[str]) -> None:
        if qid == self._qid:
            self._shown_rank = {sid: i for i, sid in enumerate(shown)}
            if self._best_sid is not None:
                self._best_rank = self._shown_rank.get(self._best_sid)
                if self._best_rank is None:
                    self._best_sid = None

    def _on_started(self, qid: int, req: QueryRequest, shown: list[str], _deferred: list[str]) -> None:
        redispatched = bool(getattr(self.controller, "redispatched", False))
        if (redispatched and self._entry_id is not None
                and (req.text, req.target) == (self._text, self._target)):
            # Re-dispatched with the same target (the applicable services changed after
            # re-detection): same history row, the query was not asked again.
            self._qid = qid
            self._shown_rank = {sid: i for i, sid in enumerate(shown)}
            self._set_source(req)
            return
        # Drop an abandoned mis-detected row: normally only if it never received a result,
        # or (on automatic target-flipping redispatch) even if a fast service replied to the wrong target.
        discard_answered = redispatched and self._fresh and self._text == req.text and req.target != self._target
        previous = (
            self._entry_id
            if self._fresh and self._text == req.text and (self._best_result is None or discard_answered)
            else None
        )
        self._qid, self._entry_id, self._text, self._target = qid, None, req.text, req.target
        self._fresh = False
        self._shown_rank = {sid: i for i, sid in enumerate(shown)}
        self._best_rank = None
        self._best_sid = None
        self._best_result = None
        s = self.store.settings
        if not s.history_enabled or getattr(self.store, "unreadable", False):
            # Unreadable settings are defaults: recording may be off in the file, and its limit
            # may be higher (pruning to the default would delete entries).
            return
        try:
            self._entry_id, self._fresh = self.history.record_start(
                req.text, req.from_lang, req.target, s.history_limit,
                discard_id=previous, discard_answered=discard_answered)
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
        if result.incomplete:       # any complete answer is a better summary
            rank += len(self._shown_rank) + 1
            text = f"{text}\n" + tr("（译文不完整）")
        # Allow a retry of the current winning service to refresh its stored summary.
        if self._best_rank is not None and (rank > self._best_rank or (rank == self._best_rank and sid != self._best_sid)):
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
