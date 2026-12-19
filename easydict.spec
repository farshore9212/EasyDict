# -*- mode: python ; coding: utf-8 -*-
# Build:  pyinstaller easydict.spec   ->  dist/Easydict/Easydict.exe
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("winrt") + ["easydict_win.selftest"]

_RES_DIR = Path("easydict_win/resources")
_OCR_DIR = _RES_DIR / "ocr"
_OCR_REQUIRED = ("rapidocrlite.dll", "PP-OCRv6_det_tiny.onnx", "PP-OCRv6_rec_small.onnx", "ppocrv6_dict.txt")
_missing_ocr = [name for name in _OCR_REQUIRED if not (_OCR_DIR / name).is_file()]
if _missing_ocr:
    raise SystemExit(
        f"Missing offline OCR assets in {_OCR_DIR}: {_missing_ocr}. "
        "Run `python scripts/fetch_ocr_assets.py` first."
    )
# Bundle exact resource files so non-Windows binaries (e.g. librapidocrlite.so) or stray files never ship.
datas = [
    (str(_RES_DIR / "easydict.ico"), "easydict_win/resources"),
    (str(_RES_DIR / "easydict.png"), "easydict_win/resources"),
    (str(_RES_DIR / "icons"), "easydict_win/resources/icons"),
    *[(str(_OCR_DIR / name), "easydict_win/resources/ocr") for name in _OCR_REQUIRED],
]
if (_OCR_DIR / "LICENSE-rapidocrlite.txt").is_file():
    datas.append((str(_OCR_DIR / "LICENSE-rapidocrlite.txt"), "easydict_win/resources/ocr"))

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
        # Development tools and unused scientific packages installed in the build environment.
        # PyInstaller follows optional imports (httpx's CLI -> rich/click/pygments -> Pillow;
        # setuptools hooks; mypy's compiled helpers); native RapidOCRLite needs none of them.
        "PIL", "pygments", "rich", "click", "pytest", "_pytest", "pytestqt", "pytest_cov", "coverage", "respx",
        "mypy", "mypyc", "ast_serialize", "librt", "ruff", "setuptools", "pkg_resources", "_distutils_hack", "pip",
        "wheel", "PyInstaller", "numpy", "pandas", "scipy", "matplotlib", "yaml", "IPython",
        "rapidocr", "rapidocr_onnxruntime", "onnxruntime", "cv2", "shapely", "pyclipper", "omegaconf", "requests",
        "openvino", "paddle", "torch", "tensorrt", "MNN",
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
_DROP_LIBS = ("qt6pdf", "qt6virtualkeyboard", "opengl32sw")   # opengl32sw: 20 MB software OpenGL, unused by widgets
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
