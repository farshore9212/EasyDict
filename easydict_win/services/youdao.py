"""Youdao: free web dictionary (words) and the official text translation API."""

from __future__ import annotations

import hashlib
import re
import time
import uuid
from urllib.parse import quote

from ..i18n import N_, tr
from ..langdetect import is_word_like
from ..languages import is_chinese
from .base import (
    BaseService,
    ConfigField,
    Definition,
    Phonetic,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    raise_for_status,
)

_POS_RE = re.compile(r"^([a-z]+\.(?:\s*&\s*[a-z]+\.)?)\s*(.*)$", re.S)


def voice_url(word: str, accent: int) -> str:
    """accent: 1 = UK, 2 = US"""
    return f"https://dict.youdao.com/dictvoice?audio={quote(word)}&type={accent}"


def _text_of(node) -> str:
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

    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        word = req.text.strip()
        resp = ctx.http.get("https://dict.youdao.com/jsonapi", params={"q": word, "le": "eng"})
        raise_for_status(resp)
        result = self.parse(word, resp.json())
        result.link = f"https://dict.youdao.com/result?word={quote(word)}&lang=en"
        return result

    def parse(self, word: str, data: dict) -> QueryResult:
        result = QueryResult(self.id, word=word)
        ec = data.get("ec")
        ce = data.get("ce")
        if ec and ec.get("word"):
            w = ec["word"][0] if isinstance(ec["word"], list) else ec["word"]
            head = _text_of((w.get("return-phrase") or {}).get("l", {}).get("i", "")) or word
            result.word = head
            if w.get("ukphone"):
                result.phonetics.append(Phonetic(tr("英"), f"/{w['ukphone']}/", voice_url(head, 1)))
            if w.get("usphone"):
                result.phonetics.append(Phonetic(tr("美"), f"/{w['usphone']}/", voice_url(head, 2)))
            if not result.phonetics and w.get("phone"):
                result.phonetics.append(Phonetic(tr("音标"), f"/{w['phone']}/", voice_url(head, 2)))
            for group in w.get("trs", []):
                for item in group.get("tr", []):
                    for line in item.get("l", {}).get("i", []):
                        text = _text_of(line).strip()
                        if not text:
                            continue
                        m = _POS_RE.match(text)
                        if m:
                            result.definitions.append(Definition(m.group(1), m.group(2)))
                        else:
                            result.definitions.append(Definition("", text))
            for wf in w.get("wfs", []) or []:
                f = wf.get("wf", {})
                if f.get("name") and f.get("value"):
                    result.forms.append((f["name"], f["value"]))
            result.tags = list(ec.get("exam_type", []) or [])
        elif ce and ce.get("word"):
            w = ce["word"][0] if isinstance(ce["word"], list) else ce["word"]
            if w.get("phone"):
                result.phonetics.append(Phonetic(tr("拼音"), w["phone"], lang="zh-Hans", speak_text=word))
            for group in w.get("trs", []):
                for item in group.get("tr", []):
                    entry = item.get("l", {})
                    en = _text_of(entry.get("i", "")).strip()
                    tran = str(entry.get("#tran", "")).strip()
                    if en:
                        result.definitions.append(Definition(en, tran))
        if result.definitions or result.phonetics:
            return result
        # fall back to web translations
        for wt in (data.get("web_trans") or {}).get("web-translation", [])[:1]:
            values = [t.get("value", "") for t in wt.get("trans", []) if t.get("value")]
            if values:
                result.translation = "；".join(values[:5])
        return result


_API_MAP = {
    "zh-Hans": "zh-CHS", "zh-Hant": "zh-CHT", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
    "es": "es", "it": "it", "pt": "pt", "ru": "ru", "ar": "ar", "th": "th", "vi": "vi", "id": "id",
    "ms": "ms", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "uk", "sv": "sv", "da": "da", "fi": "fi",
    "no": "no", "cs": "cs", "el": "el", "hu": "hu", "ro": "ro", "bg": "bg", "he": "he", "hi": "hi",
    "fa": "fa", "bn": "bn", "ta": "ta", "ur": "ur", "km": "km", "lo": "lo", "my": "my", "mn": "mn",
    "fil": "tl",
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

    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        app_key, app_secret = self.option("app_key"), self.option("app_secret")
        salt, curtime = uuid.uuid4().hex, str(int(time.time()))
        data = {
            "q": req.text, "from": self.lang(req.source), "to": self.lang(req.target),
            "appKey": app_key, "salt": salt, "curtime": curtime, "signType": "v3",
            "sign": youdao_sign(app_key, app_secret, req.text, salt, curtime),
        }
        resp = ctx.http.post("https://openapi.youdao.com/api", data=data)
        raise_for_status(resp)
        js = resp.json()
        if str(js.get("errorCode")) != "0":
            raise ServiceError(tr("有道翻译错误码 {code}").format(code=js.get('errorCode')))
        result = QueryResult(self.id, translation="\n".join(js.get("translation", [])))
        basic = js.get("basic") or {}
        word = req.text.strip()
        if basic.get("uk-phonetic"):
            result.phonetics.append(Phonetic(tr("英"), f"/{basic['uk-phonetic']}/", voice_url(word, 1), speak_text=word))
        if basic.get("us-phonetic"):
            result.phonetics.append(Phonetic(tr("美"), f"/{basic['us-phonetic']}/", voice_url(word, 2), speak_text=word))
        for ex in basic.get("explains", []) or []:
            m = _POS_RE.match(ex)
            result.definitions.append(Definition(m.group(1), m.group(2)) if m else Definition("", ex))
        return result
