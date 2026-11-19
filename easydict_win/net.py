"""Small networking helpers shared by the query engine and services."""

from __future__ import annotations


def normalize_proxy(proxy: str | None) -> str | None:
    """``127.0.0.1:7890`` -> ``http://127.0.0.1:7890``; empty -> None (system proxy)."""
    proxy = (proxy or "").strip()
    if not proxy:
        return None
    if "://" not in proxy:
        proxy = "http://" + proxy
    return proxy
