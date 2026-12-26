"""The UI Automation walk of ``platform/selection.py`` against a fake COM with reference counts.

Real controls are covered by ``scripts/e2e_windows.py``; this checks on every platform what those
cannot show: failing calls, password fields and that every reference is released."""

import ctypes
from types import SimpleNamespace

import pytest

from easydict_win.platform import selection, win32

E_FAIL = -2147467259


class Element:
    def __init__(self, text=None, ranges=None, password=False, parent=None, cls="Edit"):
        self.ranges = ranges if ranges is not None else ([] if text is None else [text])
        self.supported = text is not None or ranges is not None
        self.password, self.parent, self.cls = password, parent, cls


class FakeCom:
    """``fails(name)`` decides whether a call returns an error."""

    def __init__(self, focused, fails=lambda name: False, coinit=0):
        self.focused, self.fails, self.coinit = focused, fails, coinit
        self.objects: dict[int, object] = {}
        self.refs: dict[int, int] = {}
        self.strings: dict[int, ctypes.Array] = {}
        self.initialized = 0

    def new(self, obj) -> int:
        handle = 1000 + len(self.objects)
        self.objects[handle], self.refs[handle] = obj, 1
        return handle

    def leaks(self) -> int:
        return sum(self.refs.values()) + len(self.strings) + self.initialized

    # ole32 / oleaut32
    def CoInitializeEx(self, _reserved, _mode):
        self.initialized += self.coinit in (0, 1)
        return self.coinit

    def CoUninitialize(self):
        self.initialized -= 1

    def CoCreateInstance(self, clsid, _outer, _ctx, _iid, out):
        name = "create8" if clsid._obj is selection._CLSID_CUIAUTOMATION8 else "create"
        return self._give(name, out, "uia")

    def SysStringLen(self, bstr):
        return len(self.strings[bstr.value].value)

    def SysFreeString(self, bstr):
        del self.strings[bstr.value]

    def _give(self, name, out, obj) -> int:
        if self.fails(name):
            return E_FAIL
        if obj is not None:
            out._obj.value = self.new(obj)
        return 0

    def _string(self, name, out, text) -> int:
        if self.fails(name):
            return E_FAIL
        buffer = ctypes.create_unicode_buffer(text)
        out._obj.value = ctypes.addressof(buffer)
        self.strings[out._obj.value] = buffer
        return 0

    def call(self, _proto, handle, slot, *args):
        assert self.refs.get(handle, 0) > 0, "call on a released object"
        obj = self.objects[handle]
        if slot == selection._VT_RELEASE:
            self.refs[handle] -= 1
            return self.refs[handle]
        if obj == "uia":
            if slot == selection._VT_UIA_GET_FOCUSED:
                return self._give("focus", args[0], self.focused)
            assert slot == selection._VT_UIA_GET_WALKER
            return self._give("walker", args[0], "walker")
        if obj == "walker":
            return self._give("parent", args[1], self.objects[args[0]].parent)
        if isinstance(obj, Element):
            return self._element(obj, slot, args)
        kind, ranges = obj
        if kind == "pattern":
            return self._give("selection", args[0], ("ranges", ranges))
        if kind == "ranges" and slot == selection._VT_ARRAY_GET_LENGTH:
            args[0]._obj.value = len(ranges)
            return E_FAIL if self.fails("length") else 0
        if kind == "ranges":
            return self._give("range", args[1], ("range", ranges[args[0]]))
        return self._string("text", args[1], ranges)

    def _element(self, elem, slot, args):
        if slot == selection._VT_ELEM_CLASS_NAME:
            return self._string("class", args[0], elem.cls)
        if slot == selection._VT_ELEM_IS_PASSWORD:
            args[0]._obj.value = int(elem.password)
            return E_FAIL if self.fails("password") else 0
        assert slot == selection._VT_ELEM_GET_PATTERN_AS
        return self._give(f"pattern{args[0]}", args[2], ("pattern", elem.ranges) if elem.supported else None)


def extract(monkeypatch, com, trace=None):
    monkeypatch.setattr(win32, "IS_WINDOWS", True)
    api = SimpleNamespace(CoInitializeEx=com.CoInitializeEx, CoUninitialize=com.CoUninitialize,
                          CoCreateInstance=com.CoCreateInstance)
    monkeypatch.setattr(win32, "ole32", api)
    monkeypatch.setattr(win32, "oleaut32",
                        SimpleNamespace(SysStringLen=com.SysStringLen, SysFreeString=com.SysFreeString))
    monkeypatch.setattr(selection, "_vtable_call", com.call)
    text = selection._uia_extract(trace)
    return text, selection._uia_state.password_blocked, selection._uia_state.text_pattern_empty


@pytest.mark.parametrize("trace", [None, []])
def test_uia_reads_the_nearest_selection_and_releases_everything(monkeypatch, trace):
    document = Element(ranges=["one\r\n", "two\0"], cls="Document")
    com = FakeCom(Element(cls="Span", parent=Element(text="", parent=document)))
    assert extract(monkeypatch, com, trace) == ("one\n\ntwo", False, False)
    assert com.leaks() == 0
    if trace is not None:
        assert "lvl0:cls='Span'" in trace and "lvl2:cls='Document'" in trace


def test_uia_never_reads_password_fields(monkeypatch):
    com = FakeCom(Element(text="secret", password=True, parent=Element(text="outer")))
    assert extract(monkeypatch, com) == ("", True, False)
    assert com.leaks() == 0


def test_uia_empty_selection_is_told_from_no_support(monkeypatch):
    com = FakeCom(Element(text="", parent=Element()))
    assert extract(monkeypatch, com) == ("", False, True)       # nothing selected: no Ctrl+C in terminals
    com = FakeCom(Element(parent=Element()))
    assert extract(monkeypatch, com) == ("", False, False)
    deep = Element(text="too far up")
    for _ in range(selection._UIA_MAX_ANCESTORS + 1):
        deep = Element(parent=deep)
    com = FakeCom(deep)
    assert extract(monkeypatch, com) == ("", False, False)
    assert com.leaks() == 0


@pytest.mark.parametrize("failing", ["create8", "focus", "class", "password", "pattern10014", "pattern10024",
                                     "selection", "length", "range", "text", "walker", "parent"])
def test_uia_failing_calls_are_not_fatal_and_leak_nothing(monkeypatch, failing):
    com = FakeCom(Element(cls="Span", parent=Element(text="found")), fails=lambda name: name == failing)
    text, blocked, _ = extract(monkeypatch, com, [])
    ends_the_search = {"focus", "selection", "length", "range", "text", "walker", "parent"}
    assert text == ("" if failing in ends_the_search else "found") and not blocked
    assert com.leaks() == 0


def test_uia_com_modes_and_exceptions(monkeypatch):
    changed_mode = selection._RPC_E_CHANGED_MODE - (1 << 32)
    com = FakeCom(Element(text="x"), coinit=changed_mode)       # the thread uses COM in another mode already
    assert extract(monkeypatch, com)[0] == "x" and com.initialized == 0
    com = FakeCom(Element(text="x"), coinit=E_FAIL)
    assert extract(monkeypatch, com)[0] == "" and not com.objects

    def broken(name):
        if name == "selection":
            raise OSError("null COM vtable")
        return False
    com, trace = FakeCom(Element(text="x"), fails=broken), []
    assert extract(monkeypatch, com, trace)[0] == "" and "exc=" in trace[-1]
    assert com.leaks() == 0
