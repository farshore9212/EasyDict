"""Microsoft Translator (Azure AI Translator) official API."""

from __future__ import annotations

from ..i18n import N_
from .base import BaseService, ConfigField, QueryContext, QueryRequest, QueryResult, raise_for_status

_MAP = {
    "zh-Hans": "zh-Hans", "zh-Hant": "zh-Hant", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
    "es": "es", "it": "it", "pt": "pt", "ru": "ru", "ar": "ar", "th": "th", "vi": "vi", "id": "id",
    "ms": "ms", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "uk", "sv": "sv", "da": "da", "fi": "fi",
    "no": "nb", "cs": "cs", "el": "el", "hu": "hu", "ro": "ro", "bg": "bg", "he": "he", "hi": "hi",
    "fa": "fa", "bn": "bn", "ta": "ta", "ur": "ur", "km": "km", "lo": "lo", "my": "my", "mn": "mn-Cyrl",
    "fil": "fil",
}
_REVERSE = {v: k for k, v in _MAP.items()}


class AzureService(BaseService):
    id = "azure"
    name = N_("微软翻译 (Azure)")
    description = N_("Azure AI Translator，需要资源密钥与区域。")
    language_map = _MAP
    auto_code = ""
    config_fields = [
        ConfigField("api_key", N_("资源密钥"), kind="secret", required=True),
        ConfigField("region", N_("区域"), placeholder="eastasia",
                    help=N_("区域资源（如 eastasia）必填；全局（Global）资源留空")),
        ConfigField("endpoint", N_("终结点"), default="https://api.cognitive.microsofttranslator.com"),
    ]

    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        params = {"api-version": "3.0", "to": self.lang(req.target)}
        src = self.lang(req.source)
        if src:
            params["from"] = src
        headers = {"Ocp-Apim-Subscription-Key": self.option("api_key")}
        if self.option("region"):
            headers["Ocp-Apim-Subscription-Region"] = self.option("region")
        endpoint = self.option("endpoint").rstrip("/")
        resp = ctx.http.post(f"{endpoint}/translate", params=params, headers=headers, json=[{"Text": req.text}])
        raise_for_status(resp)
        item = resp.json()[0]
        detected = (item.get("detectedLanguage") or {}).get("language")
        return QueryResult(self.id, translation=item["translations"][0]["text"],
                           detected_source=_REVERSE.get(detected) if detected else None)
