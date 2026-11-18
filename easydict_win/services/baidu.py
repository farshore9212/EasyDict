"""Baidu Fanyi official API (fanyi-api.baidu.com)."""

from __future__ import annotations

import hashlib
import random

from .base import BaseService, ConfigField, QueryContext, QueryRequest, QueryResult, ServiceError, raise_for_status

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
    "52001": "请求超时", "52002": "系统错误", "52003": "未授权用户，请检查 APP ID",
    "54000": "必填参数为空", "54001": "签名错误，请检查密钥", "54003": "访问频率受限",
    "54004": "账户余额不足", "58001": "不支持的语言方向", "58002": "服务已关闭", "90107": "认证未通过或未生效",
}


def baidu_sign(appid: str, q: str, salt: str, secret: str) -> str:
    return hashlib.md5((appid + q + salt + secret).encode("utf-8")).hexdigest()


class BaiduService(BaseService):
    id = "baidu"
    name = "百度翻译"
    description = "百度翻译开放平台通用文本翻译 API。"
    language_map = _MAP
    config_fields = [
        ConfigField("app_id", "APP ID", required=True),
        ConfigField("secret", "密钥", kind="secret", required=True),
    ]

    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        appid, secret = self.option("app_id"), self.option("secret")
        salt = str(random.randint(32768, 65536))
        params = {
            "q": req.text, "from": self.lang(req.source), "to": self.lang(req.target),
            "appid": appid, "salt": salt, "sign": baidu_sign(appid, req.text, salt, secret),
        }
        resp = ctx.http.post("https://fanyi-api.baidu.com/api/trans/vip/translate", data=params)
        raise_for_status(resp)
        js = resp.json()
        if "error_code" in js and str(js["error_code"]) != "52000":
            code = str(js["error_code"])
            raise ServiceError(f"百度翻译错误 {code}：{_ERRORS.get(code, js.get('error_msg', ''))}")
        text = "\n".join(item["dst"] for item in js["trans_result"])
        return QueryResult(self.id, translation=text, detected_source=_REVERSE.get(js.get("from", "")))
