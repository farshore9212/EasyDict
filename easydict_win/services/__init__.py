"""Service registry."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..i18n import N_, tr
from .azure import AzureService
from .baidu import BaiduService
from .base import (
    AsyncQueryContext,
    BaseService,
    CancelEvent,
    Cancelled,
    ConfigField,
    Definition,
    NotConfigured,
    Phonetic,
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

if TYPE_CHECKING:
    from ..config import Settings

SERVICE_CLASSES: dict[str, type[BaseService]] = {
    cls.id: cls
    for cls in (
        YoudaoDictService, GoogleService, DeepLService, OpenAICompatService, ClaudeService, GeminiService,
        DeepSeekService, OllamaService, CustomOpenAIService, AzureService, BaiduService, TencentService,
        CaiyunService, NiutransService, YoudaoService,
    )
}


# Extra instances of the custom OpenAI-compatible service: "custom_openai:2", ...
CUSTOM_ID = CustomOpenAIService.id
CUSTOM_PREFIX = CUSTOM_ID + ":"
_instance_classes: dict[str, type[BaseService]] = {}

# (name, base URL) for "add custom service". No model names: they change too often.
CUSTOM_PRESETS: list[tuple[str, str]] = [
    ("Groq", "https://api.groq.com/openai/v1"),
    ("OpenRouter", "https://openrouter.ai/api/v1"),
    (N_("硅基流动 SiliconFlow"), "https://api.siliconflow.cn/v1"),
    (N_("智谱 AI"), "https://open.bigmodel.cn/api/paas/v4"),
    ("Moonshot (Kimi)", "https://api.moonshot.cn/v1"),
    (N_("阿里云百炼（通义千问）"), "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    (N_("火山方舟（豆包）"), "https://ark.cn-beijing.volces.com/api/v3"),
    (N_("LM Studio（本地）"), "http://localhost:1234/v1"),
]


def is_custom_instance(service_id: str) -> bool:
    return service_id == CUSTOM_ID or service_id.startswith(CUSTOM_PREFIX)


def service_class(service_id: str) -> type[BaseService] | None:
    """The class for a service id; custom instances get their own subclass (services
    read their options by class id)."""
    cls = SERVICE_CLASSES.get(service_id)
    if cls is None and service_id.startswith(CUSTOM_PREFIX) and len(service_id) > len(CUSTOM_PREFIX):
        cls = _instance_classes.get(service_id)
        if cls is None:
            cls = type("CustomOpenAIInstance", (CustomOpenAIService,), {"id": service_id})
            _instance_classes[service_id] = cls
    return cls


def service_name(service_id: str, settings: Settings | None = None) -> str:
    """Display name: custom instances are named by the user."""
    cls = service_class(service_id)
    if cls is None:
        return service_id
    if settings is not None and is_custom_instance(service_id):
        custom = str(settings.service_option(service_id, "name") or "").strip()
        if custom:
            return custom
    return tr(cls.name)


def new_custom_id(existing: list[str]) -> str:
    n = 2
    while f"{CUSTOM_PREFIX}{n}" in existing:
        n += 1
    return f"{CUSTOM_PREFIX}{n}"


# Values that an earlier version stored as its defaults (0.1.0 wrote every field on Save) and
# that have been retired by the provider since: dropped on load so the current default applies.
RETIRED_DEFAULTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("openai", "model"): ("gpt-4.1-mini",),
    ("gemini", "model"): ("gemini-2.5-flash",),
    ("deepseek", "model"): ("deepseek-chat", "deepseek-reasoner"),
    ("deepseek", "base_url"): ("https://api.deepseek.com/v1",),
}


def normalize_options(service_id: str, options: dict[str, Any]) -> bool:
    """Drop stored options that only repeat a default (current or retired), so that defaults
    updated in a later version reach existing users. Returns True if anything changed."""
    cls = service_class(service_id)
    if cls is None:
        return False
    changed = False
    if service_id == "deepseek" and options.get("model") == "deepseek-reasoner":
        options["thinking"] = True          # the reasoner model is now a request parameter
    for f in cls.config_fields:
        if f.key in options and (options[f.key] == f.default
                                 or options[f.key] in RETIRED_DEFAULTS.get((service_id, f.key), ())):
            del options[f.key]
            changed = True
    return changed


def secret_keys(service_id: str) -> set[str]:
    """Option keys of a service that hold secrets (stored encrypted, see config.ConfigStore)."""
    cls = service_class(service_id)
    return {f.key for f in cls.config_fields if f.kind == "secret"} if cls is not None else set()


__all__ = [
    "SERVICE_CLASSES", "AsyncQueryContext", "BaseService", "CancelEvent", "Cancelled", "ConfigField", "Definition",
    "NotConfigured", "Phonetic", "QueryRequest", "QueryResult", "ServiceError", "UnsupportedLanguage",
    "CUSTOM_ID", "CUSTOM_PREFIX", "CUSTOM_PRESETS", "RETIRED_DEFAULTS", "is_custom_instance", "new_custom_id",
    "normalize_options", "secret_keys", "service_class", "service_name",
]
