"""Small networking helpers shared by the query engine and services."""

from __future__ import annotations

import httpx

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "[::1]")


def normalize_proxy(proxy: str | None) -> str | None:
    """``127.0.0.1:7890`` -> ``http://127.0.0.1:7890``; empty -> None (system proxy)."""
    proxy = (proxy or "").strip()
    if not proxy:
        return None
    if "://" not in proxy:
        proxy = "http://" + proxy
    return proxy


def loopback_bypass_mounts() -> dict[str, httpx.BaseTransport]:
    """Direct transports for local services (Ollama, LM Studio, DeepLX) when an explicit proxy is set."""
    return {f"all://{host}": httpx.HTTPTransport() for host in LOOPBACK_HOSTS}

