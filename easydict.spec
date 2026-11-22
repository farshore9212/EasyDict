# -*- mode: python ; coding: utf-8 -*-
# Build:  pyinstaller easydict.spec   ->  dist/Easydict/Easydict.exe
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("winrt") + ["easydict_win.selftest"]

a = Analysis(
    ["scripts/run_easydict.py"],
    pathex=["."],
    datas=[("easydict_win/resources", "easydict_win/resources")],
    hiddenimports=hiddenimports,
    excludes=[
        # Development tools installed in the build environment. PyInstaller follows optional
        # imports (httpx's CLI -> rich/click/pygments -> Pillow; setuptools hooks; mypy's
        # compiled helpers), which shipped ~25 MB of unused code inside the app.
        "PIL", "pygments", "rich", "click", "pytest", "_pytest", "pytestqt", "pytest_cov", "coverage", "respx",
        "mypy", "mypyc", "ast_serialize", "librt", "ruff", "setuptools", "pkg_resources", "_distutils_hack", "pip",
        "wheel", "PyInstaller",
        "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
        "PySide6.QtQuick", "PySide6.QtQml", "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization",
        "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSql", "PySide6.QtDesigner",
    ],
    noarchive=False,
)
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
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Easydict")
