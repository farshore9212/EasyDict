"""Caiyun Xiaoyi (彩云小译) API."""

from __future__ import annotations

from ..i18n import N_
from .base import BaseService, ConfigField, QueryContext, QueryRequest, QueryResult, raise_for_status

_MAP = {"zh-Hans": "zh", "zh-Hant": "zh-Hant", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
        "es": "es", "it": "it", "pt": "pt", "ru": "ru", "vi": "vi", "ar": "ar", "tr": "tr", "th": "th"}


class CaiyunService(BaseService):
    id = "caiyun"
    name = N_("彩云小译")
    description = N_("彩云小译 API，需要 Token（fanyi.caiyunapp.com）。")
    language_map = _MAP
    config_fields = [ConfigField("token", "Token", kind="secret", required=True)]

    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        body = {
            "source": [req.text], "trans_type": f"{self.lang(req.source)}2{self.lang(req.target)}",
            "request_id": "easydict-win", "detect": True,
        }
        resp = ctx.http.post("https://api.interpreter.caiyunai.com/v1/translator", json=body,
                             headers={"x-authorization": f"token {self.option('token')}"})
        raise_for_status(resp)
        return QueryResult(self.id, translation="\n".join(resp.json()["target"]))
