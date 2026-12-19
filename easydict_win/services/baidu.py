"""Baidu Fanyi official API (fanyi-api.baidu.com)."""

from __future__ import annotations

import hashlib
import random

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
    "zh-Hans": "zh", "zh-Hant": "cht", "en": "en", "ja": "jp", "ko": "kor", "fr": "fra", "de": "de",
    "es": "spa", "it": "it", "pt": "pt", "ru": "ru", "ar": "ara", "th": "th", "vi": "vie", "id": "id",
    "ms": "may", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "ukr", "sv": "swe", "da": "dan", "fi": "fin",
    "no": "nor", "cs": "cs", "el": "el", "hu": "hu", "ro": "rom", "bg": "bul", "he": "heb", "hi": "hi",
    "fa": "per", "bn": "ben", "ta": "tam", "ur": "urd", "km": "hkm", "lo": "lao", "my": "bur", "mn": "mon",
    "fil": "fil",
}
_REVERSE = {v: k for k, v in _MAP.items()}

_ERRORS = {
    "52001": N_("请求超时"), "52002": N_("系统错误"), "52003": N_("未授权用户，请检查 APP ID"),
    "54000": N_("必填参数为空"), "54001": N_("签名错误，请检查密钥"), "54003": N_("访问频率受限"),
    "54004": N_("账户余额不足"), "58001": N_("不支持的语言方向"), "58002": N_("服务已关闭"), "90107": N_("认证未通过或未生效"),
}


def baidu_sign(appid: str, q: str, salt: str, secret: str) -> str:
    return hashlib.md5((appid + q + salt + secret).encode("utf-8")).hexdigest()


class BaiduService(BaseService):
    id = "baidu"
    name = N_("百度翻译")
    description = N_("百度翻译开放平台通用文本翻译 API。")
    language_map = _MAP
    config_fields = [
        ConfigField("app_id", "APP ID", required=True),
        ConfigField("secret", N_("密钥"), kind="secret", required=True),
    ]

    def _params(self, req: QueryRequest) -> dict[str, str]:
        appid, secret = self.option("app_id"), self.option("secret")
        salt = str(random.randint(32768, 65536))
        return {
            "q": req.text, "from": self.lang(req.source), "to": self.lang(req.target),
            "appid": appid, "salt": salt, "sign": baidu_sign(appid, req.text, salt, secret),
        }

    def _parse(self, js: dict) -> QueryResult:
        if "error_code" in js and str(js["error_code"]) != "52000":
            code = str(js["error_code"])
            raise ServiceError(tr("百度翻译错误 {code}：{message}").format(
                code=code, message=tr(_ERRORS[code]) if code in _ERRORS else js.get("error_msg", "")))
        text = "\n".join(item["dst"] for item in js["trans_result"])
        return QueryResult(self.id, translation=text, detected_source=_REVERSE.get(js.get("from", "")))

    @builtin_sync_query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        resp = ctx.http.post("https://fanyi-api.baidu.com/api/trans/vip/translate", data=self._params(req))
        raise_for_status(resp)
        return self._parse(resp.json())

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        resp = await ctx.http.post("https://fanyi-api.baidu.com/api/trans/vip/translate", data=self._params(req))
        await araise_for_status(resp)
        return self._parse(resp.json())
