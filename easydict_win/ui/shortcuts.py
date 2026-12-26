"""The keyboard shortcuts of the query window: one table for the bindings, tooltips and settings."""

from __future__ import annotations

from ..i18n import N_

#: In-app shortcuts (active while the query window has focus), mirroring the
#: macOS app with Cmd -> Ctrl. Ctrl+Y is redo in the input box, so "hide" is Ctrl+W.
#: (key sequences, description, QueryWindow method)
IN_APP_SHORTCUTS: list[tuple[tuple[str, ...], str, str]] = [
    (("Ctrl+K",), N_("清空输入"), "clear_input"),
    (("Ctrl+Shift+K",), N_("清空输入和结果"), "clear"),
    (("Ctrl+Shift+C",), N_("复制查询文字"), "copy_query"),
    (("Ctrl+Shift+J",), N_("复制第一个结果"), "copy_first_result"),
    (("Ctrl+I",), N_("聚焦输入框"), "focus_input"),
    (("Ctrl+S",), N_("朗读查询文字"), "speak_input"),
    (("Ctrl+R",), N_("重新查询"), "requery"),
    (("Ctrl+T",), N_("交换源语言和目标语言"), "swap_languages"),
    (("Ctrl+P",), N_("固定 / 取消固定窗口"), "toggle_pin"),
    (("Ctrl+D",), N_("收藏 / 取消收藏当前查询"), "toggle_favorite"),
    (("Ctrl+H",), N_("打开查询历史"), "show_history"),
    (("Ctrl+,",), N_("打开设置"), "show_settings"),
    (("Ctrl+W",), N_("隐藏窗口（也可按 Esc）"), "hide"),
    (("Ctrl+=", "Ctrl++"), N_("增大字号"), "increase_font"),
    (("Ctrl+-",), N_("减小字号"), "decrease_font"),
    (("Ctrl+Return", "Ctrl+Enter"), N_("用 Google 搜索输入内容"), "search_web"),
]


def shortcut_of(method: str) -> str:
    """The first key sequence of a window action, for tooltips."""
    return next((keys[0] for keys, _desc, name in IN_APP_SHORTCUTS if name == method), "")
