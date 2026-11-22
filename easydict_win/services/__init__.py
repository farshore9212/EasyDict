"""Service registry."""

from __future__ import annotations

from .azure import AzureService
from .baidu import BaiduService
from .base import (
    BaseService,
    Cancelled,
    ConfigField,
    Definition,
    NotConfigured,
    Phonetic,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    UnsupportedLanguage,
)
from .caiyun import CaiyunService
from .deepl import DeepLService
from .google import GoogleService
from .llm import ClaudeService, CustomOpenAIService, DeepSeekService, GeminiService, OllamaService, OpenAICompatService
from .niutrans import NiutransService
from .tencent import TencentService
from .youdao import YoudaoDictService, YoudaoService

SERVICE_CLASSES: dict[str, type[BaseService]] = {
    cls.id: cls
    for cls in (
        YoudaoDictService, GoogleService, DeepLService, OpenAICompatService, ClaudeService, GeminiService,
        DeepSeekService, OllamaService, CustomOpenAIService, AzureService, BaiduService, TencentService,
        CaiyunService, NiutransService, YoudaoService,
    )
}



def service_class(service_id: str) -> type[BaseService] | None:
    return SERVICE_CLASSES.get(service_id)


def secret_keys(service_id: str) -> set[str]:
    """Option keys of a service that hold secrets (stored encrypted, see config.ConfigStore)."""
    cls = service_class(service_id)
    return {f.key for f in cls.config_fields if f.kind == "secret"} if cls is not None else set()


__all__ = [
    "SERVICE_CLASSES", "BaseService", "Cancelled", "ConfigField", "Definition", "NotConfigured", "Phonetic",
    "QueryContext", "QueryRequest", "QueryResult", "ServiceError", "UnsupportedLanguage", "secret_keys", "service_class",
]
