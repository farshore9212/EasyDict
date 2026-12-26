# UI, Streaming & i18n

Read this document before changing Qt widgets/windows (`easydict_win/ui/`), Markdown rendering or streaming
updates, theme/QSS, shortcuts, tray/popup/history/settings flows, or UI translations (`i18n.py`, `locale_en.py`).

## Qt & PySide6 Traps

- **Never collide with built-in Qt property names** in `setProperty(...)`: `setProperty("iconSize", ...)` on
  a button collided with `QAbstractButton.iconSize` and crashed startup. Use the `ed` prefix for custom widget
  properties (`edIconName`, `edIconSize`). Enforced by `tests/test_invariants.py`.
- **PySide6 type stubs can disagree with runtime**: `QImage.save(device, "PNG")` requires a `str` format at
  runtime even though the stub declares `bytes` (kept with a commented `# type: ignore`). Always execute
  runtime checks when touching stub-related typing workarounds.
- `WA_TranslucentBackground` cannot be toggled after the native window handle exists, so `QueryWindow`
  decides painted vs. native Win11 DWM frame once in `__init__` via `win32.supports_native_corners()`.
- `theme.py` applies `* { color: {p.text}; }` globally: any top-level window (`#HistoryWindow`, etc.) or item
  view (`QTreeWidget`, `QHeaderView`) omitted from QSS becomes unreadable when the app theme differs from the
  OS theme.
- **Colors live in `theme.Palette` only**: `accent` is for text, `accent_fill` for backgrounds under
  `accent_text`, `control` for outlines that must be seen. `tests/test_theme.py` checks WCAG contrast (4.5:1 text,
  3:1 outlines). QSS icons are files named after their color: run `python scripts/make_icon.py` after changing
  `secondary` or `accent_text`.
- **QSS is not enough for a theme**: Qt takes link, placeholder and highlight colors from `QPalette` and title bars
  from the color scheme. `apply_theme()` sets all three; `sync_color_scheme()` must run before
  `current_palette("system")`, which reads the scheme back.
- A QSS rule on `QKeySequenceEdit` or on the text of a spin box has no effect: style the `QLineEdit` inside the former,
  use `lineEdit().setTextMargins()` for the latter. Hints under form fields are `widgets.Hint`, because
  `QFormLayout` reserves a word-wrapped `QLabel`'s size hint (1-2 empty lines).
- **Never clear `QApplication.setStyleSheet("")`** in Qt 6.12 (e.g. in test teardowns): unwrapping the global
  `QStyleSheetStyle` leaves stale style state that segfaults when a later `qapp.setStyleSheet(...)` runs;
  apply per-test QSS directly to the target widget (`dlg.setStyleSheet(...)`) instead.
- `ResultView(QTextBrowser)` (used for `ResultCard.content` with scrollbars disabled): in Qt 6,
  `QAbstractScrollArea::event` accepts `QEvent::Wheel` even when `wheelEvent()` calls `e.ignore()`. Ignore
  `QEvent::Wheel` in `event()`, `viewportEvent()` (returning `False`), and `wheelEvent()` so mouse-wheel
  scrolling passes through to `QueryWindow.results_scroll`. Also guard `doc.setTextWidth(w)` with
  `if doc.textWidth() != float(w)` and cache `(doc_rev, w) -> height`, because identical-width calls still
  trigger Qt layout work.

## Markdown & Incremental Streaming

- AI results render as Markdown (`ResultCard(markdown=True)`) via pure helpers in `ui/markdown_fmt.py`:
  - `markdown_with_line_breaks` inserts hard breaks so line-oriented output survives, **never inside lists**
    (Qt turns a hard break inside a list item into a separate numbered block; inline `<br>` is worse because
    Qt drops text after it).
  - Qt's Markdown importer interprets raw HTML (`<input>`, `List<String>` vanished and swallowed trailing
    text). Always normalize `\r\n`/`\r` before fence scanning and run `markdown_fmt._neutralize_markup`
    (escaping `<` and `![` outside code spans/fences) in front of any Markdown rendering path.
  - `markdown_style.style_markdown(doc, start, palette)` runs after **every** import: Qt computes paragraph spacing
    from the font's point size (-1 with pixel sizes, so 0), paints links with the application palette, and starts a
    table that follows a code block with an empty line in its first cell. It visits only what follows `start`, and
    formats runs of equal blocks with one edit (a code block may have 1000s of lines).
  - The document stylesheet (`ResultView.set_palette`) applies to HTML results only, not to imported Markdown.
- **Incremental streaming architecture**: completed top-level blocks before a safe blank-line boundary are
  committed once into `QTextDocument` via a sentinel-block `QTextDocumentFragment` (preserving heading, list,
  and table block formats); subsequent partials replace only the trailing block (~1.35 ms/update on an 18K-char
  answer vs. ~134 ms with `QLabel`).
- When `set_result()` arrives after streaming and there are no Markdown reference definitions, finish
  incrementally via `finish_streaming()` (0 ms no-op if unchanged) to avoid a full re-parse and preserve the
  user's text selection. `set_palette()` resets streaming state so theme switches re-color links cleanly.
- `ResultCard.set_partial` still coalesces and paces updates by `PARTIAL_PACING` x measured cost as a safety
  net for single unbreakable blocks (e.g. a giant code fence).
- **Never time UI work with `QAbstractEventDispatcher.aboutToBlock`**: the glib dispatcher on Linux emits it
  while events are still pending, whereas Windows emits it only right before blocking.

## Window Lifecycle, Tray, Popup, Settings & History UI

- **Auto window height**: driven by `LayoutRequest` events (event filter on the result list and root). Only
  user drags (not `_resize_programmatically`) update `_height_cap`, which is persisted; `_grip_held` tracks
  the size grip's press state so a drag still counts while a layout-driven fit (`_fit_pending`) is queued.
- **`QueryWindow.suppress_auto_hide` is a reference count**, not a plain bool (`_suppress_auto_hide_count`):
  setting `True` increments and `False` decrements. Every caller (e.g. `open_settings`, `snip_translate`,
  which can overlap) must pair `True`/`False` in `try/finally`.
- **Settings dialog lifecycle**: `open_settings()` must `deleteLater()` the dialog (its connections keep a
  closed one alive, ~190 widgets re-polished on every theme change). It takes over only the fields the user
  edited (`app.merge_edited_settings`), since the live settings can change meanwhile (tray toggle, geometry),
  and `apply_settings()` must not register hotkeys while `_settings_dialog` is set.
- **Screenshots hide the window**: `TextCapture._restore_later` (`capture.py`) brings it back (`QueryWindow.show_inactive()`, without
  taking focus) after silent, empty, failed or cancelled OCR.
- **Temporary target language**: a history re-query uses `LanguageBar.override_target()` (`window.languages`), which
  applies to that text only. Any new entry point that shows other text must call `languages.end_override()`.
- **IME safety**: an *active* `QueryWindow` is hidden only by losing activation; the mouse-hook "outside
  click" path applies only when shown without activation. Otherwise clicking an IME candidate window hides
  `QueryWindow` mid-typing.
- **Tray click & `toggle_window()` grace windows**: on Windows, clicking the tray icon deactivates
  `QueryWindow` before `Trigger` / `DoubleClick` fires. Keep `_on_tray_activated`'s `no_auto_hide_until`
  (`doubleClickInterval + 0.3s`) and `toggle_window()`'s `auto_hidden_at < 0.6s` / `deactivated_at < 0.5s`
  guards intact, or click-to-hide immediately reopens the window.
- **`PopupButton._hide_timer` explicit interval**: `leaveEvent()` calls `_hide_timer.start(1500)`, which
  permanently mutates the `QTimer`'s stored interval; `popup()` must explicitly call
  `_hide_timer.start(POPUP_TIMEOUT_MS)` rather than no-arg `start()`.
- **In-app shortcuts** live in one single table: `ui/shortcuts.py:IN_APP_SHORTCUTS` (drives the key
  bindings, the settings dialog list and, through `shortcut_of()`, the button tooltips).
- **Layout work that is easy to double** (guarded by event counts in `tests/test_layout_cost.py`):
  - Build windows from the outside in (`scroll.setWidget(page)`, `lay.addWidget(tabs)` before filling them): with
    an application stylesheet, reparenting a filled widget styles everything inside it again.
  - One `setStyleSheet()` sends each widget about seven rounds of font/style events, flipping between two fonts.
    `ResultView` only marks itself outdated there; its height cache is keyed by content, width and font.
  - `EasydictApp.apply_theme()` renders results again only when the colors change, not for another font size.
  - A scroll bar that appears after a long text was set narrows the view and lays the whole text out twice:
    `InputEdit` shows it before the text arrives. `QPlainTextEdit.setPlainText()` also lays a text out twice if
    the box was not empty, so `InputEdit` clears itself first.
- **Icon buttons need a name**: create them with `widgets.tool_button()` / `set_tip()`, which set the tooltip and
  the accessible name together. `tests/test_usability.py` walks all three windows and fails on an unnamed control.
- **Empty states**: `QueryWindow._update_empty_state()` is the only place that decides between the hotkey guide,
  "no enabled service fits" and nothing; do not append such messages to `detected_label` (it widens the window).
- **A card inserted into a visible layout is hidden until the next event pass** (Qt shows it with a queued call):
  tests must wait for it before checking `isVisible()` of anything inside.
- **Undo of a history delete** keeps the entries in memory only (`HistoryWindow._deleted`) and drops them on hide
  and on clear, because deleted text must not stay on disk (see `docs/services-and-network.md`).
- **`HistoryWindow` & z-order**: `refresh_if_visible()` uses a **leading + trailing** 100 ms throttle (first
  live signal refreshes synchronously; bursts within 100 ms coalesce into one trailing refresh with batched
  `addTopLevelItems`). `open_history()` hides an unpinned auto-hide `QueryWindow` or temporarily demotes its
  topmost flag when pinned, restoring topmost on close or re-show.
- **`ServiceEditor` test cancel & e2e button lookup**: `run_test()` shows a dedicated `取消测试` (`Cancel test`)
  button next to the disabled Test button (avoiding click races at test completion and preserving 2-arg
  `_test_done(msg, ok, seq=None)` compatibility). Keep its label distinct from the dialog's `"取消"` button
  because `scripts/e2e_windows.py` locates dialog buttons by Chinese label (and filters `isVisible()`).
- **Layout width in both languages**: English labels are much longer than Chinese and check boxes cannot wrap.
  Keep labels concise, set `setWordWrap(True)` on hint labels, and use `WrapLongRows` on service forms.

## UI Language (i18n)

- Source strings are Chinese; translate at runtime via `tr("…")` with `.format(...)` (never f-strings), and
  mark import-time values (class attributes, service names, `ConfigField` labels, `make_fields()` called via
  `__init_subclass__`) with `N_("…")` so they are translated where displayed. `tests/test_i18n.py` enforces
  completeness, unused entries, placeholder/newline parity, no unmarked Chinese, no import-time `tr()`, and
  zero Chinese in rendered English windows.
- `tr()` runs on worker threads (for service error messages), so `locale_en` is eagerly imported alongside
  `i18n`, never lazily (verified by `test_translation_table_is_loaded_with_the_module`).
- Never use `tr` as a variable, parameter, loop target, or exception name (shadowing it previously caused
  `UnboundLocalError` only on error paths). Enforced by AST check in `tests/test_i18n.py`.
- UI language is fixed at startup (`Settings.ui_language` in `main()`); `EasydictApp` constructed directly in
  unit tests and e2e defaults to Chinese. `tests/test_i18n.py` has an `autouse` fixture that restores
  `i18n.set_language("zh")`, but tests in **other** files that switch to `"en"` must restore `"zh"` in
  `try/finally`.
