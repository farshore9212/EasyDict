# -*- mode: python ; coding: utf-8 -*-
# Build:  pyinstaller easydict.spec   ->  dist/Easydict/Easydict.exe
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# RapidOCR: its __init__ imports .main lazily (invisible to PyInstaller); only the ONNX Runtime
# engine is used, not the optional Paddle/PyTorch/OpenVINO/TensorRT/MNN ones.
_OTHER_ENGINES = tuple(f"rapidocr.inference_engine.{e}" for e in ("openvino", "paddle", "pytorch", "tensorrt", "mnn"))
hiddenimports = (collect_submodules("winrt") + ["easydict_win.selftest"]
                 + collect_submodules("rapidocr", filter=lambda name: not name.startswith(_OTHER_ENGINES)))
# the PP-OCRv6 models (~31 MB) and rapidocr's YAML configuration
datas = [("easydict_win/resources", "easydict_win/resources")] + collect_data_files("rapidocr")

# Version resource (Explorer > Properties > Details), generated from the package version.
VERSION = re.search(r'__version__ = "([^"]+)"', Path("easydict_win/__init__.py").read_text(encoding="utf-8")).group(1)
_numbers = tuple(int(n) for n in (re.findall(r"\d+", VERSION) + ["0"] * 4)[:4])
_strings = {
    "CompanyName": "Easydict for Windows contributors",
    "FileDescription": "Easydict",
    "FileVersion": VERSION,
    "InternalName": "Easydict",
    "LegalCopyright": "GPL-3.0",
    "OriginalFilename": "Easydict.exe",
    "ProductName": "Easydict for Windows",
    "ProductVersion": VERSION,
}
Path("build").mkdir(exist_ok=True)
VERSION_FILE = Path("build") / "version_info.txt"
VERSION_FILE.write_text(
    "VSVersionInfo(\n"
    f"  ffi=FixedFileInfo(filevers={_numbers}, prodvers={_numbers}, mask=0x3f, flags=0x0, OS=0x40004,\n"
    "                    fileType=0x1, subtype=0x0, date=(0, 0)),\n"
    "  kids=[StringFileInfo([StringTable('040904B0', ["
    + ", ".join(f"StringStruct({k!r}, {v!r})" for k, v in _strings.items())
    + "])]),\n        VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n", encoding="utf-8")

a = Analysis(
    ["scripts/run_easydict.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=[
        # Development tools installed in the build environment. PyInstaller follows optional
        # imports (httpx's CLI -> rich/click/pygments; setuptools hooks; mypy's compiled
        # helpers), which shipped ~25 MB of unused code inside the app. (Pillow, numpy, PyYAML,
        # cv2 and onnxruntime are needed by RapidOCR.)
        "pygments", "rich", "click", "pytest", "_pytest", "pytestqt", "pytest_cov", "coverage", "respx",
        "mypy", "mypyc", "ast_serialize", "librt", "ruff", "setuptools", "pkg_resources", "_distutils_hack", "pip",
        "wheel", "PyInstaller", "pandas", "scipy", "matplotlib", "IPython",
        # RapidOCR's optional engines and the old 1.x package, should they be installed
        "rapidocr_onnxruntime", "openvino", "paddle", "torch", "tensorrt", "MNN",
        "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization",
        "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSql", "PySide6.QtDesigner",
    ],
    noarchive=False,
)

# ---- trim the Qt runtime ---------------------------------------------------
# The PySide6 hook collects whole plugin families, and each plugin drags its Qt libraries
# in: the PDF image format -> Qt6Pdf, the virtual keyboard input context -> Qt6VirtualKeyboard.
# None of that is loaded by this app. Qt6Quick/Qt6Qml must stay: the FFmpeg multimedia
# plugin links against them (removing them silently broke audio playback; the selftest's
# "media" check and scripts/check_bundle.py in CI guard this).
_DROP_PLUGINS = ("qpdf", "qtvirtualkeyboardplugin", "qtexttospeech_mock", "qicns", "qtga", "qwbmp")
# opengl32sw: 20 MB software OpenGL, unused by widgets. opencv_videoio_ffmpeg: ~25 MB, video files
# only (OpenCV loads it on demand for VideoCapture); RapidOCR decodes still images.
_DROP_LIBS = ("qt6pdf", "qt6virtualkeyboard", "opengl32sw", "opencv_videoio_ffmpeg")
_KEEP_TRANSLATIONS = ("qtbase_zh_", "qt_zh_", "qtmultimedia_zh_")   # the UI is Chinese or English (Qt's source)


def _keep(entry) -> bool:
    name = entry[0].replace("\\", "/").lower()
    base = name.rsplit("/", 1)[-1]
    stem = base.split(".", 1)[0].removeprefix("lib")
    if base.endswith(".qm") and "/translations/" in name:
        return stem.startswith(_KEEP_TRANSLATIONS)
    if "/plugins/" in name:
        return stem not in _DROP_PLUGINS
    return not stem.startswith(_DROP_LIBS)


_before = len(a.binaries) + len(a.datas)
a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]
print(f"easydict.spec: dropped {_before - len(a.binaries) - len(a.datas)} unused files")

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Easydict",
    icon="easydict_win/resources/easydict.ico",
    console=False,
    upx=False,
    version=str(VERSION_FILE),
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Easydict")
