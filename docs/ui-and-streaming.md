# UI, Streaming & i18n

Read this before changing `easydict_win/ui/`, `app.py`, `i18n.py` or `locale_en.py`.

## Widgets & Theme

- **A new top-level window or item view needs its own rules in `theme.py`**: `* { color: ... }` applies everywhere,
  so without a background it becomes unreadable when the app theme differs from the system's.
- Colors come only from `theme.Palette`: `accent` for text, `accent_fill` for backgrounds under `accent_text`,
  `control` for outlines, `chip_bg` for elevated chips/pills on cards (lighter than `card` in dark mode),
  `code_bg` strictly for recessed surfaces (code fences, `#InfoCard`, alternating rows), and `btn_bg` for
  secondary push buttons. Run `python scripts/make_icon.py` after changing `secondary`, `accent`, `accent_text`,
  or `APP_ICON_SVG`: the stylesheet's icons are files named after their color.
- Service brand badges live in `easydict_win/ui/service_icons.py` (cached HiDPI vector SVGs keyed by base service id,
  falling back cleanly for custom/unknown services).
- A stylesheet rule for `QKeySequenceEdit` has no effect: style the `QLineEdit` inside it. The document stylesheet of
  `ResultView` affects only HTML results, not imported Markdown.
- **Never call `QApplication.setStyleSheet("")`** (e.g. in a test's teardown): with Qt 6.12 a later
  `setStyleSheet()` segfaults. Style the widget under test instead, or set `" "`.
- Build windows from the outside in (`scroll.setWidget(page)` before filling `page`): with an application
  stylesheet, moving a filled widget into another one styles everything in it again.
- Create icon buttons with `widgets.tool_button()` / `set_tip()`, which also set the name for screen readers.
  Use `widgets.TrayMenu` (storing shortcuts in `edShortcut`) for the tray menu so right-aligned muted shortcuts and
  themed hover icons coexist with QSS.
- Custom widget properties start with `ed` (`edIconName`, `edFocused`, `edStatus`, `edError`, `edShortcut`):
  `iconSize` collided with a Qt property and crashed the start.
- English labels are much longer than Chinese ones, and check boxes cannot wrap. Keep labels short and set
  `setWordWrap(True)` on hints (`widgets.Hint`). Do not use `Hint()` outside `QFormLayout` (its `sizeHint()` reports
  one line height and clips wrapped text inside `EmptyState` / `FloatingWindow.desired_height()`).

## Markdown & Streaming

- **Text from a service never goes to Qt's Markdown importer directly.** Pass it through
  `markdown_fmt.markdown_with_line_breaks()`, which normalizes line ends and escapes `<` and `![`: Qt interprets raw
  HTML, swallows the text after it and loads local images. Then call `markdown_style.style_markdown()`, because Qt
  leaves out spacing and colors and enables `nonBreakableLines` on fenced code blocks (which clips long lines when
  horizontal scrollbars are off).
- `ResultView` paints rounded code-block containers behind text and borders/blockquote bars on top using
  `documentLayout().blockBoundingRect(block)` directly (which already excludes `topMargin` / `bottomMargin`).
- While streaming, `ResultView` commits finished blocks once and replaces only the last one. Do not set the whole
  answer again per chunk, or when the final result arrives: that is about 100 times slower and drops the user's
  selection.

## Windows

- **`suppress_auto_hide` is a reference count**: pair every `True` with a `False` in `try/finally`. A missing one
  keeps the window open for good.
- **A target language from the history applies to that text only**: every new entry point that shows other text must
  call `window.languages.end_override()`.
- **An active `QueryWindow` hides only when it loses the activation.** The mouse hook's "outside click" is for a
  window shown without activation; otherwise a click on an IME candidate list hides it while the user types.
- The settings dialog edits a copy, and `app.merge_edited_settings` takes over only what the user changed: the live
  settings can change meanwhile (tray, window geometry). It must be destroyed after closing (`deleteLater()`).
- The delays in `toggle_window()`, `_on_tray_activated()` and `PopupButton` look arbitrary but are needed on Windows,
  where a click on the tray icon deactivates the window first. Tests cover them.
- In-app shortcuts live only in `ui/shortcuts.py:IN_APP_SHORTCUTS`. `QueryWindow._update_empty_state()` alone decides
  what an empty window shows; such a message in `detected_label` would widen the window.
- Deleted history entries that can be undone stay in memory only, never on disk.

## Translations

- Source strings are Chinese: `tr("…").format(...)` at runtime, never an f-string; `N_("…")` for values created at
  import time. Do not use `tr` as a name for anything else. `tests/test_i18n.py` checks this and the completeness of
  `locale_en.py`.

## Tests

- A card added to a visible layout stays hidden until the next event pass: wait before checking `isVisible()`.
- Tests outside `test_i18n.py` that switch to English must restore `set_language("zh")` in `try/finally`.
- The e2e script finds buttons by their Chinese label: labels in one dialog must differ (`取消测试` vs. `取消`).
- Do not time UI work with `QAbstractEventDispatcher.aboutToBlock`: on Linux it fires while events are pending.
