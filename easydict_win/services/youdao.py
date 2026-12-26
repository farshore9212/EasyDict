"""Youdao: free web dictionary (words) and the official text translation API."""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from collections.abc import Iterator
from typing import Any
from urllib.parse import quote

from ..i18n import N_, tr
from ..langdetect import is_word_like
from ..languages import is_chinese
from .base import (
    AsyncQueryContext,
    BaseService,
    ConfigField,
    Definition,
    Phonetic,
    QueryRequest,
    QueryResult,
    ServiceError,
    araise_for_status,
)

_POS_RE = re.compile(r"^([a-z]+\.(?:\s*&\s*[a-z]+\.)?)\s*(.*)$", re.S)


def voice_url(word: str, accent: int) -> str:
    """accent: 1 = UK, 2 = US"""
    return f"https://dict.youdao.com/dictvoice?audio={quote(word)}&type={accent}"


def _text_of(node: Any) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, dict):
        return str(node.get("#text", ""))
    if isinstance(node, list):
        return "".join(_text_of(n) for n in node)
    return ""


class YoudaoDictService(BaseService):
    id = "youdao_dict"
    name = N_("有道词典")
    kind = "dict"
    description = N_("免费，查询英文单词/短语和中文词语的释义、音标与发音。")
    language_map = {}

    def accepts(self, req: QueryRequest) -> bool:
        src, tgt = req.from_lang, req.target
        pair_ok = (src == "en" and is_chinese(tgt)) or (is_chinese(src) and tgt == "en")
        return pair_ok and is_word_like(req.text)

    def supports(self, req: QueryRequest) -> bool:
        return True

    def _finish(self, word: str, data: dict[str, Any]) -> QueryResult:
        result = self.parse(word, data)
        result.link = f"https://dict.youdao.com/result?word={quote(word)}&lang=en"
        return result

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        word = req.text.strip()
        resp = await ctx.http.get("https://dict.youdao.com/jsonapi", params={"q": word, "le": "eng"})
        await araise_for_status(resp)
        return self._finish(word, resp.json())

    def parse(self, word: str, data: dict[str, Any]) -> QueryResult:
        result = QueryResult(self.id, word=word)
        ec, ce = data.get("ec"), data.get("ce")
        if ec and ec.get("word"):
            _parse_english(result, word, _first(ec["word"]))
            result.tags = list(ec.get("exam_type") or [])
        elif ce and ce.get("word"):
            _parse_chinese(result, word, _first(ce["word"]))
        if not result.definitions and not result.phonetics:
            result.translation = _web_translation(data) or result.translation
        return result


def _first(entry: Any) -> Any:
    return entry[0] if isinstance(entry, list) else entry


def _senses(entry: dict[str, Any]) -> Iterator[dict[str, Any]]:
    for group in entry.get("trs") or []:
        for item in group.get("tr") or []:
            yield item.get("l") or {}


def _parse_english(result: QueryResult, word: str, entry: dict[str, Any]) -> None:
    head = _text_of(((entry.get("return-phrase") or {}).get("l") or {}).get("i", "")) or word
    result.word = head
    for key, label, accent in (("ukphone", tr("英"), 1), ("usphone", tr("美"), 2)):
        if entry.get(key):
            result.phonetics.append(Phonetic(label, f"/{entry[key]}/", voice_url(head, accent)))
    if not result.phonetics and entry.get("phone"):
        result.phonetics.append(Phonetic(tr("音标"), f"/{entry['phone']}/", voice_url(head, 2)))
    for sense in _senses(entry):
        raw = sense.get("i")
        for line in [raw] if isinstance(raw, str) else (raw or []):
            text = _text_of(line).strip()
            if text:
                m = _POS_RE.match(text)
                result.definitions.append(Definition(m.group(1), m.group(2)) if m else Definition("", text))
    for item in entry.get("wfs") or []:
        form = item.get("wf") or {}
        if form.get("name") and form.get("value"):
            result.forms.append((form["name"], form["value"]))


def _parse_chinese(result: QueryResult, word: str, entry: dict[str, Any]) -> None:
    if entry.get("phone"):
        result.phonetics.append(Phonetic(tr("拼音"), entry["phone"], lang="zh-Hans", speak_text=word))
    for sense in _senses(entry):
        english = _text_of(sense.get("i", "")).strip()
        if english:
            result.definitions.append(Definition(english, str(sense.get("#tran", "")).strip()))


def _web_translation(data: dict[str, Any]) -> str:
    """What the web says about a word without a dictionary entry."""
    for entry in ((data.get("web_trans") or {}).get("web-translation") or [])[:1]:
        values = [t.get("value", "") for t in (entry.get("trans") or []) if isinstance(t, dict) and t.get("value")]
        return "；".join(values[:5])
    return ""


_API_MAP = {
    "zh-Hans": "zh-CHS", "zh-Hant": "zh-CHT", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
    "es": "es", "it": "it", "pt": "pt", "ru": "ru", "ar": "ar", "th": "th", "vi": "vi", "id": "id",
    "ms": "ms", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "uk", "sv": "sv", "da": "da", "fi": "fi",
    "no": "no", "cs": "cs", "el": "el", "hu": "hu", "ro": "ro", "bg": "bg", "he": "he", "hi": "hi",
    "fa": "fa", "bn": "bn", "ta": "ta", "ur": "ur", "km": "km", "lo": "lo", "my": "my", "mn": "mn",
    "fil": "tl",
}
_API_REVERSE = {v: k for k, v in _API_MAP.items()}

_ERRORS = {
    "101": N_("缺少必填参数"),
    "102": N_("不支持的语言类型"),
    "103": N_("翻译文本过长"),
    "108": N_("应用 ID 无效，请检查设置"),
    "110": N_("应用未绑定文本翻译服务实例，请在有道智云控制台绑定"),
    "111": N_("开发者账号无效"),
    "113": N_("查询文本不能为空"),
    "202": N_("签名验证失败，请检查应用 ID 和应用密钥"),
    "203": N_("访问 IP 不在白名单内"),
    "206": N_("时间戳无效，请检查系统时间"),
    "301": N_("辞典查询失败"),
    "302": N_("翻译查询失败"),
    "303": N_("服务端异常"),
    "401": N_("账户已欠费，请充值"),
    "411": N_("访问频率受限，请稍后再试"),
    "412": N_("长请求过于频繁，请稍后再试"),
}


def youdao_sign(app_key: str, app_secret: str, q: str, salt: str, curtime: str) -> str:
    truncated = q if len(q) <= 20 else q[:10] + str(len(q)) + q[-10:]
    return hashlib.sha256((app_key + truncated + salt + curtime + app_secret).encode("utf-8")).hexdigest()


class YoudaoService(BaseService):
    id = "youdao"
    name = N_("有道翻译")
    description = N_("有道智云官方 API，需要应用 ID 与密钥（ai.youdao.com）。")
    language_map = _API_MAP
    config_fields = [
        ConfigField("app_key", N_("应用 ID"), required=True),
        ConfigField("app_secret", N_("应用密钥"), kind="secret", required=True),
    ]

    def _data(self, req: QueryRequest) -> dict[str, str]:
        app_key, app_secret = self.option("app_key"), self.option("app_secret")
        salt, curtime = uuid.uuid4().hex, str(int(time.time()))
        return {
            "q": req.text, "from": self.lang(req.source), "to": self.lang(req.target),
            "appKey": app_key, "salt": salt, "curtime": curtime, "signType": "v3",
            "sign": youdao_sign(app_key, app_secret, req.text, salt, curtime),
        }

    def _parse(self, req: QueryRequest, js: dict[str, Any]) -> QueryResult:
        code = str(js.get("errorCode", ""))
        if code != "0":
            if code in _ERRORS:
                raise ServiceError(tr("有道翻译错误 {code}：{message}").format(code=code, message=tr(_ERRORS[code])))
            raise ServiceError(tr("有道翻译错误码 {code}").format(code=code))
        lang_pair = str(js.get("l") or "")
        detected = _API_REVERSE.get(lang_pair.split("2", 1)[0]) if "2" in lang_pair else None
        result = QueryResult(self.id, translation="\n".join(js.get("translation") or []), detected_source=detected)
        basic = js.get("basic") or {}
        word = req.text.strip()
        if basic.get("uk-phonetic"):
            result.phonetics.append(Phonetic(tr("英"), f"/{basic['uk-phonetic']}/", voice_url(word, 1), speak_text=word))
        if basic.get("us-phonetic"):
            result.phonetics.append(Phonetic(tr("美"), f"/{basic['us-phonetic']}/", voice_url(word, 2), speak_text=word))
        for ex in basic.get("explains") or []:
            m = _POS_RE.match(ex)
            result.definitions.append(Definition(m.group(1), m.group(2)) if m else Definition("", ex))
        return result

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        resp = await ctx.http.post("https://openapi.youdao.com/api", data=self._data(req))
        await araise_for_status(resp)
        return self._parse(req, resp.json())
