"""Caiyun Xiaoyi (彩云小译) API."""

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

_MAP = {"zh-Hans": "zh", "zh-Hant": "zh-Hant", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
        "es": "es", "it": "it", "pt": "pt", "ru": "ru", "vi": "vi", "ar": "ar", "tr": "tr", "th": "th"}


class CaiyunService(BaseService):
    id = "caiyun"
    name = N_("彩云小译")
    description = N_("彩云小译 API，需要 Token（fanyi.caiyunapp.com）。")
    language_map = _MAP
    config_fields = [ConfigField("token", "Token", kind="secret", required=True)]

    def _prepare(self, req: QueryRequest) -> tuple[dict, dict[str, str]]:
        body = {
            "source": [req.text], "trans_type": f"{self.lang(req.source)}2{self.lang(req.target)}",
            "request_id": "easydict-win", "detect": True,
        }
        headers = {"x-authorization": f"token {self.option('token')}"}
        return body, headers

    def _parse(self, js: dict) -> QueryResult:
        if "target" not in js:
            msg = js.get("message") or js.get("msg") or js
            raise ServiceError(tr("彩云小译错误：{message}").format(message=msg))
        target = js["target"]
        text = "\n".join(target) if isinstance(target, list) else str(target)
        return QueryResult(self.id, translation=text)

    @builtin_sync_query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        body, headers = self._prepare(req)
        resp = ctx.http.post("https://api.interpreter.caiyunai.com/v1/translator", json=body, headers=headers)
        raise_for_status(resp)
        return self._parse(resp.json())

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        body, headers = self._prepare(req)
        resp = await ctx.http.post("https://api.interpreter.caiyunai.com/v1/translator", json=body, headers=headers)
        await araise_for_status(resp)
        return self._parse(resp.json())
