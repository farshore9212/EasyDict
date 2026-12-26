"""Render the app icon to resources/easydict.ico (+ a 256px PNG) and the stylesheet's SVG icons.

Usage: python scripts/make_icon.py
"""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QGuiApplication, QImageWriter  # noqa: E402

from easydict_win.ui.theme import (  # noqa: E402
    DARK,
    LIGHT,
    app_icon,
    qss_icon_filename,
    qss_icon_markup,
    qss_icons,
)

app = QGuiApplication([])
out = Path(__file__).resolve().parents[1] / "easydict_win" / "resources"
out.mkdir(exist_ok=True)
icon = app_icon()
icon.pixmap(256, 256).save(str(out / "easydict.png"))
try:  # multi-resolution .ico via Pillow when available
    from PIL import Image

    Image.open(out / "easydict.png").save(out / "easydict.ico",
                                          sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
except ImportError as err:
    writer = QImageWriter(str(out / "easydict.ico"), b"ico")
    if not writer.write(icon.pixmap(256, 256).toImage()):
        raise SystemExit(f"failed to write ico: {writer.errorString()}") from err
wanted = {qss_icon_filename(*i): qss_icon_markup(*i) for palette in (LIGHT, DARK) for i in qss_icons(palette)}
for old in (out / "icons").glob("*.svg"):
    if old.name not in wanted:
        old.unlink()
for filename, markup in wanted.items():
    (out / "icons" / filename).write_text(markup, encoding="utf-8")
print("written", out)
