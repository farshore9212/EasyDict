"""DeepL official API (Free / Pro) and DeepLX-compatible endpoints."""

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

_TARGET = {
    "zh-Hans": "ZH-HANS", "zh-Hant": "ZH-HANT", "en": "EN-US", "ja": "JA", "ko": "KO", "fr": "FR",
    "de": "DE", "es": "ES", "it": "IT", "pt": "PT-BR", "ru": "RU", "ar": "AR", "id": "ID", "tr": "TR",
    "nl": "NL", "pl": "PL", "uk": "UK", "sv": "SV", "da": "DA", "fi": "FI", "no": "NB", "cs": "CS",
    "el": "EL", "hu": "HU", "ro": "RO", "bg": "BG", "vi": "VI", "th": "TH", "he": "HE",
}
_SOURCE = {k: v.split("-")[0] for k, v in _TARGET.items()}
_REVERSE = {"ZH": "zh-Hans", "EN": "en", "PT": "pt", "NB": "no"} | {v: k for k, v in _SOURCE.items() if v not in ("ZH", "EN", "PT", "NB")}


class DeepLService(BaseService):
    id = "deepl"
    name = "DeepL"
    description = N_("官方 API（以 :fx 结尾的 Key 自动使用免费版端点），或填写 DeepLX 地址。")
    language_map = _TARGET
    auto_code = None  # handled manually: omit source_lang
    config_fields = [
        ConfigField("api_key", "Auth Key", kind="secret"),
        ConfigField("endpoint", N_("自定义地址（可选）"), placeholder="https://api-free.deepl.com/v2/translate",
                    help=N_("DeepLX 用户填写其完整地址，例如 http://127.0.0.1:1188/translate")),
    ]

    def is_configured(self) -> bool:
        return bool(self.option("api_key") or self.option("endpoint"))

    def supports(self, req: QueryRequest) -> bool:
        return req.target in _TARGET and (req.source == "auto" or req.source in _SOURCE)

    def _prepare(self, req: QueryRequest) -> tuple[bool, str, dict, dict[str, str]]:
        key, endpoint = self.option("api_key"), self.option("endpoint")
        source = None if req.source == "auto" else _SOURCE[req.source]
        target = _TARGET[req.target]
        if endpoint and not key:
            deeplx_target = target if target == "ZH-HANT" else target.split("-")[0]
            body: dict = {"text": req.text, "source_lang": source or "auto", "target_lang": deeplx_target}
            return True, endpoint, body, {}
        if not endpoint:
            endpoint = "https://api-free.deepl.com/v2/translate" if key.endswith(":fx") else "https://api.deepl.com/v2/translate"
        body = {"text": [req.text], "target_lang": target}
        if source:
            body["source_lang"] = source
        return False, endpoint, body, {"Authorization": f"DeepL-Auth-Key {key}"}

    def _parse(self, is_deeplx: bool, js: dict, req: QueryRequest) -> QueryResult:
        if is_deeplx:
            if js.get("code", 200) != 200 or "data" not in js:
                raise ServiceError(tr("DeepLX 返回错误：{message}").format(message=js.get("message") or js))
            return QueryResult(self.id, translation=js["data"])
        t = js["translations"][0]
        detected = _REVERSE.get(t.get("detected_source_language", ""))
        if detected == "zh-Hans" and req.detected == "zh-Hant":
            detected = "zh-Hant"        # DeepL only says "ZH": keep the script found offline
        return QueryResult(self.id, translation=t["text"], detected_source=detected)

    @builtin_sync_query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        is_deeplx, endpoint, body, headers = self._prepare(req)
        resp = ctx.http.post(endpoint, json=body, headers=headers or None)
        if not is_deeplx and resp.status_code == 456:
            raise ServiceError(tr("DeepL 本月额度已用完 (HTTP 456)"))
        raise_for_status(resp)
        return self._parse(is_deeplx, resp.json(), req)

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        is_deeplx, endpoint, body, headers = self._prepare(req)
        resp = await ctx.http.post(endpoint, json=body, headers=headers or None)
        if not is_deeplx and resp.status_code == 456:
            raise ServiceError(tr("DeepL 本月额度已用完 (HTTP 456)"))
        await araise_for_status(resp)
        return self._parse(is_deeplx, resp.json(), req)
