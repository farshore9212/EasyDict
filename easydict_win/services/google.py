"""Google Translate.

Without an API key it uses the public ``translate_a/single`` endpoint
(the one used by browser extensions). With a Cloud Translation API key it
uses the official v2 REST API instead.
"""

from __future__ import annotations

import html

from ..i18n import N_, language, tr
from .base import (
    AsyncQueryContext,
    BaseService,
    ConfigField,
    Definition,
    Phonetic,
    QueryContext,
    QueryRequest,
    QueryResult,
    ServiceError,
    araise_for_status,
    builtin_sync_query,
    raise_for_status,
)

_MAP = {
    "zh-Hans": "zh-CN", "zh-Hant": "zh-TW", "en": "en", "ja": "ja", "ko": "ko", "fr": "fr", "de": "de",
    "es": "es", "it": "it", "pt": "pt", "ru": "ru", "ar": "ar", "th": "th", "vi": "vi", "id": "id",
    "ms": "ms", "tr": "tr", "nl": "nl", "pl": "pl", "uk": "uk", "sv": "sv", "da": "da", "fi": "fi",
    "no": "no", "cs": "cs", "el": "el", "hu": "hu", "ro": "ro", "bg": "bg", "he": "iw", "hi": "hi",
    "fa": "fa", "bn": "bn", "ta": "ta", "ur": "ur", "km": "km", "lo": "lo", "my": "my", "mn": "mn",
    "fil": "tl",
}
_REVERSE = {v: k for k, v in _MAP.items()} | {"zh": "zh-Hans", "he": "he"}

_POS_ZH = {
    "noun": "n.", "verb": "v.", "adjective": "adj.", "adverb": "adv.", "pronoun": "pron.",
    "preposition": "prep.", "conjunction": "conj.", "interjection": "int.", "abbreviation": "abbr.",
    "phrase": "phr.", "prefix": "prefix", "suffix": "suffix", "article": "art.", "particle": "part.",
}


def _normalize_host(raw: str) -> str:
    host = raw.strip()
    for prefix in ("https://", "http://"):
        if host.lower().startswith(prefix):
            host = host[len(prefix):]
            break
    return host.split("/", 1)[0].strip() or "translate.googleapis.com"


class GoogleService(BaseService):
    id = "google"
    name = N_("Google 翻译")
    language_map = _MAP
    description = N_("免费可用；中国大陆需要代理，或填写可用的镜像域名。")
    config_fields = [
        ConfigField("host", N_("域名"), default="translate.googleapis.com", placeholder="translate.googleapis.com",
                    help=N_("使用镜像时修改此项")),
        ConfigField("api_key", N_("Cloud Translation API Key（可选）"), kind="secret",
                    help=N_("填写后改用 Google Cloud 官方 API")),
    ]

    def _free_request(self, req: QueryRequest) -> tuple[bool, str, list[tuple[str, str | int | float | bool | None]]]:
        host = _normalize_host(self.option("host") or "translate.googleapis.com")
        hl = "en" if language() == "en" else "zh-CN"
        params: list[tuple[str, str | int | float | bool | None]] = [
            ("client", "gtx"), ("sl", self.lang(req.source)), ("tl", self.lang(req.target)),
            ("hl", hl), ("dj", "1"), ("ie", "UTF-8"), ("oe", "UTF-8"),
            ("dt", "t"), ("dt", "bd"), ("dt", "rm"), ("q", req.text),
        ]
        url = f"https://{host}/translate_a/single"
        use_post = len(req.text) > 500 or len(req.text.encode("utf-8")) > 1200
        return use_post, url, params

    def _check_free_block(self, status_code: int) -> None:
        if status_code in (403, 429):
            # Not a key problem (there is no key): Google's anti-abuse page, served when the
            # network's public IP -- typically a shared proxy/VPN exit -- looks like a bot.
            raise ServiceError(tr(
                "Google 暂时拒绝了来自你网络的请求（HTTP {status}）。通常是代理或 VPN 节点的出口 IP "
                "被 Google 判定为异常流量，一般过一段时间会恢复；也可以换一个节点、在设置中填写 "
                "Cloud Translation API Key，或启用其他翻译服务。").format(status=status_code))

    def _finish_free(self, req: QueryRequest, data: dict) -> QueryResult:
        result = self.parse(data)
        source = result.detected_source or req.from_lang
        for ph in result.phonetics:  # the transliteration is of the source text
            ph.speak_text, ph.lang = req.text.strip(), source
        return result

    def _official_request(self, req: QueryRequest) -> tuple[str, dict[str, str], dict[str, str]]:
        body = {"q": req.text, "target": self.lang(req.target), "format": "text"}
        if req.source != "auto":
            body["source"] = self.lang(req.source)
        # header, not ?key=...: URLs end up in logs and proxy records
        headers = {"X-goog-api-key": self.option("api_key")}
        return "https://translation.googleapis.com/language/translate/v2", headers, body

    def _parse_official(self, data: dict) -> QueryResult:
        t = data["data"]["translations"][0]
        detected = t.get("detectedSourceLanguage")
        return QueryResult(
            self.id,
            translation=html.unescape(t["translatedText"]),
            detected_source=_REVERSE.get(detected) if detected else None,
        )

    @builtin_sync_query
    def query(self, req: QueryRequest, ctx: QueryContext) -> QueryResult:
        if self.option("api_key"):
            url, headers, body = self._official_request(req)
            resp = ctx.http.post(url, headers=headers, json=body)
            raise_for_status(resp)
            return self._parse_official(resp.json())
        use_post, url, params = self._free_request(req)
        if use_post:
            # long text (or CJK whose UTF-8 URL encoding is 9x wider) would make the URL too long
            resp = ctx.http.post(url, params=params[:-1], data={"q": req.text})
        else:
            resp = ctx.http.get(url, params=params)
        self._check_free_block(resp.status_code)
        raise_for_status(resp)
        return self._finish_free(req, resp.json())

    async def aquery(self, req: QueryRequest, ctx: AsyncQueryContext) -> QueryResult:
        if self.option("api_key"):
            url, headers, body = self._official_request(req)
            resp = await ctx.http.post(url, headers=headers, json=body)
            await araise_for_status(resp)
            return self._parse_official(resp.json())
        use_post, url, params = self._free_request(req)
        if use_post:
            resp = await ctx.http.post(url, params=params[:-1], data={"q": req.text})
        else:
            resp = await ctx.http.get(url, params=params)
        self._check_free_block(resp.status_code)
        await araise_for_status(resp)
        return self._finish_free(req, resp.json())

    def parse(self, data: dict) -> QueryResult:
        result = QueryResult(self.id)
        parts, translit = [], ""
        for s in data.get("sentences") or []:
            if not isinstance(s, dict):
                continue
            if "trans" in s and s["trans"] is not None:
                parts.append(str(s["trans"]))
            elif s.get("src_translit"):
                translit = str(s["src_translit"])
        result.translation = "".join(parts)
        if translit:
            result.phonetics.append(Phonetic(tr("音标"), translit))
        for d in data.get("dict") or []:
            if not isinstance(d, dict):
                continue
            raw_pos = str(d.get("pos") or "")
            pos = _POS_ZH.get(raw_pos, raw_pos)
            terms = d.get("terms") or [e.get("word") for e in (d.get("entry") or []) if isinstance(e, dict)]
            cleaned = [str(t) for t in terms if t]
            if cleaned:
                result.definitions.append(Definition(pos, "；".join(cleaned)))
        src = data.get("src")
        if src:
            result.detected_source = _REVERSE.get(src)
        return result
