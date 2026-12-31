"""Spacing and colors for Markdown documents, which Qt's importer leaves mostly unstyled.

The importer derives paragraph spacing from the font's *point* size, which is -1 for the pixel
sizes our stylesheet uses, so paragraphs came out with no space between them. It also colors
links with the application palette and has no style for code, quotes and table headers.
"""

from __future__ import annotations

from collections.abc import Iterator

from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QTextBlock,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextFrameFormat,
    QTextLength,
    QTextTable,
)

from .theme import Palette

PARAGRAPH_GAP, HEADING_GAP, ITEM_GAP = 8, 11, 3
INDENT_WIDTH = 22       # of one list level; Qt's default is 40
CODE_FONTS = ["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "monospace", "Microsoft YaHei UI"]


def _kind(block: QTextBlock) -> str:
    fmt = block.blockFormat()
    if fmt.hasProperty(QTextFormat.Property.BlockCodeFence):
        return "code"
    if not block.text():
        return "empty"
    level = fmt.headingLevel()
    if level:
        return f"heading{level}"
    if block.textList() is not None:
        return "item"
    return "quote" if fmt.hasProperty(QTextFormat.Property.BlockQuoteLevel) else "text"


def _fragments(block: QTextBlock) -> Iterator[tuple[int, int, QTextCharFormat]]:
    it = block.begin()
    while not it.atEnd():
        fragment = it.fragment()
        if fragment.isValid():
            yield fragment.position(), fragment.length(), fragment.charFormat()
        it += 1


def _select(cur: QTextCursor, start: int, end: int) -> None:
    cur.setPosition(start)
    cur.setPosition(end, QTextCursor.MoveMode.KeepAnchor)


def _style_text(cur: QTextCursor, blocks: list[QTextBlock], p: Palette) -> None:
    """Links and inline code inside ``blocks``."""
    link, code = QTextCharFormat(), QTextCharFormat()
    link.setForeground(QColor(p.accent))
    code.setFontFamilies(CODE_FONTS)
    code.setFontStyleHint(QFont.StyleHint.Monospace)
    code.setBackground(QColor(p.chip_bg))
    # collected first: changing a format invalidates the fragment iterators
    changes = [(pos, length, link if fmt.isAnchor() else code) for block in blocks
               for pos, length, fmt in _fragments(block) if fmt.isAnchor() or fmt.fontFixedPitch()]
    for pos, length, fmt in changes:
        _select(cur, pos, pos + length)
        cur.mergeCharFormat(fmt)


def _heading_char_format(block: QTextBlock) -> QTextCharFormat:
    """Keep Markdown headings proportional inside a compact translator card."""
    level = block.blockFormat().headingLevel()
    chars = QTextCharFormat()
    chars.setFontWeight(QFont.Weight.Bold)
    chars.setProperty(QTextFormat.Property.FontSizeAdjustment, 2 if level <= 1 else 1 if level <= 3 else 0)
    return chars


def _style_run(cur: QTextCursor, kind: str, first: QTextBlock, last: QTextBlock, p: Palette) -> None:
    """Neighbouring blocks of one kind are formatted with one edit: a code block may have 1000s."""
    fmt, start, end = QTextBlockFormat(), first.position(), last.position() + last.length() - 1
    chars: QTextCharFormat | None = None
    is_heading = kind.startswith("heading")
    gap = HEADING_GAP if is_heading else {"item": ITEM_GAP, "code": 0, "empty": 0}.get(kind, PARAGRAPH_GAP)
    fmt.setTopMargin(gap)
    fmt.setBottomMargin(0)
    if kind == "empty":     # Qt puts one after every table
        fmt.setLineHeight(1, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
    elif is_heading:
        chars = _heading_char_format(first)
    elif kind == "code":
        # Qt's Markdown importer enables non-breakable lines on code fences, which clips long lines
        # when horizontal scrollbars are disabled.
        fmt.setNonBreakableLines(False)
        fmt.setBackground(QColor(p.code_bg))
        fmt.setLeftMargin(10)
        fmt.setRightMargin(10)
        chars = QTextCharFormat()
        chars.setFontFamilies(CODE_FONTS)
        chars.setFontStyleHint(QFont.StyleHint.Monospace)
    elif kind == "quote":
        fmt.setLeftMargin(14)
        chars = QTextCharFormat()
        chars.setForeground(QColor(p.secondary))
    _select(cur, start, end)
    cur.mergeBlockFormat(fmt)
    if chars is not None:
        cur.mergeCharFormat(chars)
    edge = QTextBlockFormat()   # the first line of a run is where the space above belongs
    edge.setTopMargin(0 if start == 0 else HEADING_GAP if is_heading else 0 if kind == "empty" else PARAGRAPH_GAP)
    cur.setPosition(start)
    cur.mergeBlockFormat(edge)


def _style_table(cur: QTextCursor, table: QTextTable, p: Palette) -> None:
    corner = table.cellAt(0, 0)
    if corner.firstCursorPosition().block() != corner.lastCursorPosition().block():
        # Qt starts a table that follows a code block with an empty line in its first cell
        first = corner.firstCursorPosition()
        if not first.block().text():
            first.deleteChar()
    fmt = table.format()
    fmt.setBorder(1)
    fmt.setBorderBrush(QBrush(QColor(p.border)))
    fmt.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
    fmt.setBorderCollapse(True)
    fmt.setCellPadding(6)
    fmt.setCellSpacing(0)
    fmt.setTopMargin(10)
    fmt.setBottomMargin(2)
    fmt.setWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
    table.setFormat(fmt)
    flat, bold = QTextBlockFormat(), QTextCharFormat()
    flat.setTopMargin(0)
    flat.setBottomMargin(0)
    bold.setFontWeight(QFont.Weight.Bold)
    _select(cur, table.firstPosition(), table.lastPosition())
    cur.mergeBlockFormat(flat)
    for column in range(table.columns()):
        cell = table.cellAt(0, column)
        cell_format = cell.format()
        cell_format.setBackground(QColor(p.chip_bg))
        cell.setFormat(cell_format)
        _select(cur, cell.firstPosition(), cell.lastPosition())
        cur.mergeCharFormat(bold)
        cur.mergeBlockFormat(flat)


def style_markdown(doc: QTextDocument, start: int, p: Palette) -> None:
    """Style the blocks of an imported Markdown document from position ``start`` on.

    Only what follows ``start`` is visited, so a streamed answer costs the same per update
    however long it already is."""
    cur = QTextCursor(doc)
    cur.beginEditBlock()
    try:
        block = doc.findBlock(start)
        run: list[QTextBlock] = []
        texts: list[QTextBlock] = []
        run_kind = ""

        def flush() -> None:
            if run:
                _style_run(cur, run_kind, run[0], run[-1], p)
                run.clear()

        while block.isValid():
            table = QTextCursor(block).currentTable()
            if table is not None:
                flush()
                _style_table(cur, table, p)
                block = doc.findBlock(table.lastPosition() + 1)
                continue
            kind = _kind(block)
            if kind != run_kind:
                flush()
                run_kind = kind
            run.append(block)
            if kind not in ("code", "empty"):
                texts.append(block)
            block = block.next()
        flush()
        _style_text(cur, texts, p)
    finally:
        cur.endEditBlock()
