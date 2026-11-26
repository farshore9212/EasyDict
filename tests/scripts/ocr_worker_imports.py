"""Recognise a screenshot through the app's OCR path in a fresh interpreter and print, as JSON,
the text and every module imported for the first time on the OCR worker thread.

RapidOCR imports ~25 modules lazily while loading its ONNX models and decoding the first image
(PIL plugins, the onnxruntime engine module, decimal, subprocess...). With PySide loaded such
imports on a worker thread raced with the GC on the GUI thread (access violation on Windows),
so EasydictApp._ocr_image calls ocr.preload() and ocr.warm_up_rapidocr() on the GUI thread first.
Network access is blocked: the bundled models must be used, nothing downloaded.
"""

import json
import os
import socket
import sys
import tempfile
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASYDICT_CONFIG_DIR"] = tempfile.mkdtemp()


def no_network(self, *args, **kwargs):
    raise OSError(f"network access during OCR: {args}")


socket.socket.connect = no_network  # type: ignore[method-assign]

from PySide6.QtCore import QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from easydict_win.app import image_to_png  # noqa: E402
from easydict_win.platform import ocr  # noqa: E402

app = QApplication([])
TEXT = "截图翻译 Easydict 2026"
img = QImage(720, 120, QImage.Format.Format_RGB32)
img.fill(QColor("white"))
painter = QPainter(img)
font = QFont()
font.setFamilies(["Microsoft YaHei", "Noto Sans CJK SC", "WenQuanYi Micro Hei", "PingFang SC"])
font.setPixelSize(44)
painter.setFont(font)
painter.setPen(QColor("black"))
painter.drawText(QRect(0, 0, 720, 120), Qt.AlignmentFlag.AlignCenter, TEXT)
painter.end()
png = image_to_png(img)

# exactly what EasydictApp._ocr_image does on the GUI thread
ocr.preload("rapidocr")
ocr.warm_up_rapidocr()
engine = ocr._rapid_engine
models_loaded = {name: getattr(engine, name, None) is not None for name in ("text_det", "text_cls", "text_rec")}

worker_imports: list[str] = []


def hook(event, args):
    if event == "import" and threading.current_thread().name == "ocr-worker" and args[0] not in sys.modules:
        worker_imports.append(args[0])


sys.addaudithook(hook)
result: dict[str, str] = {}


def work():
    try:
        result["text"] = ocr.recognize(png, "rapidocr")
    except Exception as e:  # reported in the JSON
        result["error"] = repr(e)


t = threading.Thread(target=work, name="ocr-worker")
t.start()
t.join(120)
print(json.dumps({"result": result, "worker_imports": sorted(set(worker_imports)), "models_loaded": models_loaded},
                 ensure_ascii=False))
