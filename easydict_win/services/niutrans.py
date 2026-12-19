"""NiuTrans (小牛翻译) API."""

from __future__ import annotations

from ..i18n import N_, tr
from .base import (
    AsyncQueryContext,
    BaseService,
    ConfigField,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    araise_for_status,
    builtin_sync_query,
    raise_for_status,
)

_MAP = {
    "zh-Hans": "zh", "zh-Hant": "cht", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
    "es": "es", "it": "it", "pt": "pt", "ru": "ru", "ar": "ar", "th": "th", "vi": "vi", "id": "id",
    "ms": "ms", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "uk", "sv": "sv", "da": "da", "fi": "fi",
    "no": "no", "cs": "cs", "el": "el", "hu": "hu", "ro": "ro", "bg": "bg", "he": "he", "hi": "hi",
    "fa": "fa", "bn": "bn", "ta": "ta", "ur": "ur", "km": "km", "lo": "lo", "my": "my", "mn": "mn",
    "fil": "fil",
}


class NiutransService(BaseService):
    id = "niutrans"
    name = N_("小牛翻译")
    description = N_("小牛翻译开放平台 API Key（niutrans.com）。")
    language_map = _MAP
    config_fields = [ConfigField("api_key", "API Key", kind="secret", required=True)]

    def _data(self, req: QueryRequest) -> dict[str, str]:
        return {"from": self.lang(req.source), "to": self.lang(req.target),
                "apikey": self.option("api_key"), "src_text": req.text}

    def _parse(self, js: dict) -> QueryResult:
        if "error_code" in js:
            raise ServiceError(tr("小牛翻译错误 {code}：{message}").format(
                code=js["error_code"], message=js.get("error_msg", "")))
        return QueryResult(self.id, translation=js["tgt_text"])

    @builtin_sync_query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        resp = ctx.http.post("https://api.niutrans.com/NiuTransServer/translation", data=self._data(req))
        raise_for_status(resp)
        return self._parse(resp.json())

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        resp = await ctx.http.post("https://api.niutrans.com/NiuTransServer/translation", data=self._data(req))
        await araise_for_status(resp)
        return self._parse(resp.json())
