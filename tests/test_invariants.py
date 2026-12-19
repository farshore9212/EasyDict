"""Mechanized architectural invariants enforced via AST and metadata inspection."""

import ast
import re
from pathlib import Path

from PySide6.QtCore import QObject
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QToolButton,
    QWidget,
)

from easydict_win.config import DEFAULT_SERVICE_ORDER
from easydict_win.services import SERVICE_CLASSES

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "easydict_win"
PLATFORM_DIR = PACKAGE / "platform"


def _package_name(spec: str) -> str:
    return re.split(r"[\s\[=<>!~;]", spec.strip(), maxsplit=1)[0].lower()


def _pyproject_dependencies() -> list[str]:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    try:
        import tomllib
    except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
        m = re.search(r"dependencies\s*=\s*\[(.*?)\]", text, re.S)
        assert m, "dependencies array not found in pyproject.toml"
        return re.findall(r'"([^"]+)"', m.group(1))
    return list(tomllib.loads(text)["project"]["dependencies"])


def test_no_bare_pyside6_meta_package():
    """The bare PySide6 meta-package pulls WebEngine/PDF wheels; depend only on Essentials + Addons."""
    req_lines = [
        line.split("#", 1)[0].strip()
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    ]
    req_pkgs = {_package_name(line) for line in req_lines if line}
    pyproject_pkgs = {_package_name(dep) for dep in _pyproject_dependencies()}

    for source, pkgs in (("requirements.txt", req_pkgs), ("pyproject.toml", pyproject_pkgs)):
        assert "pyside6" not in pkgs, f"{source} must not depend on the bare PySide6 meta-package"
        assert {"pyside6-essentials", "pyside6-addons"} <= pkgs, (
            f"{source} must list both PySide6-Essentials and PySide6-Addons"
        )


def test_service_registry_and_default_order_match():
    """Every built-in service must be registered in both SERVICE_CLASSES and DEFAULT_SERVICE_ORDER."""
    assert len(DEFAULT_SERVICE_ORDER) == len(set(DEFAULT_SERVICE_ORDER)), (
        f"duplicate entries in DEFAULT_SERVICE_ORDER: {DEFAULT_SERVICE_ORDER}"
    )
    assert set(SERVICE_CLASSES) == set(DEFAULT_SERVICE_ORDER), (
        f"SERVICE_CLASSES ({sorted(SERVICE_CLASSES)}) != DEFAULT_SERVICE_ORDER ({sorted(DEFAULT_SERVICE_ORDER)})"
    )


def test_no_direct_service_classes_lookup_outside_registry():
    """Dynamic custom services (custom_openai:2+) require services.service_class(), not SERVICE_CLASSES[id]."""
    registry_file = PACKAGE / "services" / "__init__.py"
    problems: list[str] = []

    def is_service_classes(node: ast.AST) -> bool:
        return (
            (isinstance(node, ast.Name) and node.id == "SERVICE_CLASSES")
            or (isinstance(node, ast.Attribute) and node.attr == "SERVICE_CLASSES")
        )

    for path in sorted(PACKAGE.rglob("*.py")):
        if path == registry_file:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript) and is_service_classes(node.value):
                problems.append(f"{path.relative_to(ROOT)}:{node.lineno}: SERVICE_CLASSES[...]")
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and is_service_classes(node.func.value)
            ):
                problems.append(f"{path.relative_to(ROOT)}:{node.lineno}: SERVICE_CLASSES.get(...)")
    assert not problems, "use services.service_class() / service_name() instead: " + "; ".join(problems)


def test_qt_dynamic_properties_do_not_collide_with_builtin_properties():
    """Calling setProperty() with a built-in Qt property name (e.g. 'iconSize') corrupts widget state."""
    qt_classes = (
        QObject, QWidget, QFrame, QAbstractButton, QPushButton, QToolButton, QLabel,
        QLineEdit, QPlainTextEdit, QTextBrowser, QComboBox, QCheckBox, QSpinBox, QDialog, QMainWindow,
    )
    builtin_props: set[str] = set()
    for cls in qt_classes:
        meta = cls.staticMetaObject
        for i in range(meta.propertyCount()):
            builtin_props.add(meta.property(i).name())
    assert "iconSize" in builtin_props  # sanity check that Qt metadata was actually inspected

    problems: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "setProperty"):
                continue
            if not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str) and first.value in builtin_props:
                problems.append(f"{path.relative_to(ROOT)}:{node.lineno}: setProperty({first.value!r}, ...)")
    assert not problems, "custom Qt dynamic properties must not collide with built-in properties: " + "; ".join(problems)


def test_platform_ctypes_structs_use_fixed_width_types():
    """Win32 ctypes structs in platform/ must use fixed-width ctypes (never wintypes.* or c_long/c_ulong)
    so struct sizes stay identical on LP64 Linux and LLP64 Windows."""
    problems: list[str] = []
    for path in sorted(PLATFORM_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        wintypes_aliases: set[str] = {"wintypes"}
        wintypes_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "ctypes.wintypes":
                        wintypes_aliases.add(alias.asname or alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module == "ctypes":
                    for alias in node.names:
                        if alias.name == "wintypes":
                            wintypes_aliases.add(alias.asname or "wintypes")
                elif node.module == "ctypes.wintypes":
                    for alias in node.names:
                        wintypes_names.add(alias.asname or alias.name)

        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            is_ctypes_struct = any(
                (isinstance(b, ast.Name) and b.id in ("Structure", "Union"))
                or (isinstance(b, ast.Attribute) and b.attr in ("Structure", "Union"))
                for b in cls.bases
            )
            if not is_ctypes_struct:
                continue
            for stmt in cls.body:
                is_fields = (
                    isinstance(stmt, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "_fields_" for t in stmt.targets)
                ) or (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id == "_fields_"
                    and stmt.value is not None
                )
                if not is_fields:
                    continue
                val = stmt.value
                assert val is not None
                for sub in ast.walk(val):
                    if isinstance(sub, ast.Attribute):
                        if isinstance(sub.value, ast.Name) and sub.value.id in wintypes_aliases:
                            problems.append(
                                f"{path.name}:{sub.lineno}: {cls.name}._fields_ uses {sub.value.id}.{sub.attr}"
                            )
                        elif sub.attr in ("c_long", "c_ulong"):
                            problems.append(f"{path.name}:{sub.lineno}: {cls.name}._fields_ uses {sub.attr}")
                    elif isinstance(sub, ast.Name) and (sub.id in wintypes_names or sub.id in ("c_long", "c_ulong")):
                        problems.append(f"{path.name}:{sub.lineno}: {cls.name}._fields_ uses {sub.id}")
    assert not problems, "use fixed-width ctypes in Structure/Union _fields_: " + "; ".join(problems)
