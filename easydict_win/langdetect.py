"""Offline, dependency-free language detection.

It is intentionally simple: Unicode script statistics plus a few
stop-word / diacritic hints for Latin-script languages. Services that
return their own detected language (Google, DeepL ...) can refine it.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter

# A small set of characters that only exist in Traditional Chinese.
# (Not exhaustive; good enough to tell zh-Hans from zh-Hant in practice.)
_TRAD_ONLY = set(
    "們個這來時會說對從開關學國發後過還應裡麼將與義頭聽點樣門題問見間長電話認經動體幾"
    "車書東讓歡氣師買賣讀寫錢產業專實網際傳譯語詞簡辦處當號機場華藝劇視習區醫藥壓價"
    "線圖鐘錯飛鳥龍魚馬髮聲響雲風雙廣張計設論進運邊遠連達選陽隊雜難顯願類歲歷")
_SIMP_ONLY = set(
    "们个这来时会说对从开关学国发后过还应里么将与义头听点样门题问见间长电话认经动体几"
    "车书东让欢气师买卖读写钱产业专实网际传译语词简办处当号机场华艺剧视习区医药压价"
    "线图钟错飞鸟龙鱼马声响云风双广张计设论进运边远连达选阳队杂难显愿类岁历")

_LATIN_HINTS: list[tuple[str, re.Pattern[str], set[str]]] = [
    ("fr", re.compile(r"[àâæçéèêëîïôœùûüÿ]"), {"le", "la", "les", "est", "et", "un", "une", "des", "je", "vous", "pas", "pour", "dans", "que", "qui", "avec", "sur", "ce"}),
    ("de", re.compile(r"[äöüß]"), {"der", "die", "das", "und", "ist", "nicht", "ich", "sie", "es", "ein", "eine", "zu", "mit", "auf", "für", "den", "dem", "wir"}),
    ("es", re.compile(r"[áéíóúñ¿¡]"), {"el", "la", "los", "las", "es", "y", "que", "de", "en", "un", "una", "por", "con", "para", "no", "se", "lo", "muy"}),
    ("pt", re.compile(r"[ãõâêôáéíóúàç]"), {"o", "a", "os", "as", "é", "e", "que", "de", "não", "um", "uma", "com", "para", "em", "do", "da", "você"}),
    ("it", re.compile(r"[àèéìíîòóùú]"), {"il", "la", "le", "è", "e", "che", "di", "un", "una", "non", "per", "con", "sono", "gli", "della", "questo"}),
    ("nl", re.compile(r"ij"), {"de", "het", "een", "en", "is", "niet", "van", "ik", "je", "dat", "die", "zijn", "met", "voor", "op"}),
    ("vi", re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]"), {"và", "của", "là", "có", "không", "được", "này", "cho", "những", "một"}),
    ("tr", re.compile(r"[çğıöşü]"), {"ve", "bir", "bu", "da", "de", "için", "ile", "değil", "ben", "sen"}),
    ("pl", re.compile(r"[ąćęłńóśźż]"), {"i", "w", "nie", "na", "jest", "się", "to", "że", "z", "do"}),
    ("id", re.compile(r"$^"), {"yang", "dan", "di", "ini", "itu", "dengan", "untuk", "tidak", "dari", "saya", "akan", "ada"}),
]

_EN_WORDS = {"the", "a", "an", "is", "are", "and", "of", "to", "in", "it", "you", "that", "this", "for", "with", "i", "be", "on", "not", "have", "what", "how"}
# Hints that are plain ASCII letter sequences (Dutch "ij": hijack, Beijing, Fiji) rather than
# real diacritics: they only count together with stop-word context (3+ words).
_CONTEXT_ONLY_HINTS = {"nl"}


def _script_of(ch: str) -> str | None:
    cp = ord(ch)
    if cp < 0x80:
        if 0x41 <= cp <= 0x5A or 0x61 <= cp <= 0x7A:
            return "latin"
        return None
    if 0x00C0 <= cp <= 0x024F and cp not in (0x00D7, 0x00F7):
        return "latin"
    if 0x1E00 <= cp <= 0x1EFF:
        return "latin"
    if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0xF900 <= cp <= 0xFAFF or 0x20000 <= cp <= 0x2FA1F:
        return "han"
    if 0x3040 <= cp <= 0x30FF or 0x31F0 <= cp <= 0x31FF:
        return "kana"
    if 0xAC00 <= cp <= 0xD7AF or 0x1100 <= cp <= 0x11FF or 0x3130 <= cp <= 0x318F:
        return "hangul"
    if 0x0400 <= cp <= 0x04FF:
        return "cyrillic"
    if 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F:
        return "arabic"
    if 0x0E00 <= cp <= 0x0E7F:
        return "thai"
    if 0x0590 <= cp <= 0x05FF:
        return "hebrew"
    if 0x0370 <= cp <= 0x03FF:
        return "greek"
    if 0x0900 <= cp <= 0x097F:
        return "devanagari"
    if 0x0980 <= cp <= 0x09FF:
        return "bengali"
    if 0x0B80 <= cp <= 0x0BFF:
        return "tamil"
    if 0x1780 <= cp <= 0x17FF:
        return "khmer"
    if 0x0E80 <= cp <= 0x0EFF:
        return "lao"
    if 0x1000 <= cp <= 0x109F:
        return "myanmar"
    if ch.isalpha() and unicodedata.name(ch, "").startswith("LATIN"):
        return "latin"
    return None


def _chinese_variant(text: str) -> str:
    trad = sum(1 for c in text if c in _TRAD_ONLY)
    simp = sum(1 for c in text if c in _SIMP_ONLY)
    return "zh-Hant" if trad > simp else "zh-Hans"


def _detect_latin(text: str) -> str:
    lower = text.lower()
    words = re.findall(r"[^\W\d_]+", lower)
    if not words:
        return "en"
    # Stop words are only meaningful with some context: single short words such as
    # "do", "no", "die", "van" are far more likely to be English look-ups.
    use_stopwords = len(words) >= 3
    word_counts = Counter(words) if use_stopwords else None
    is_ascii = lower.isascii()
    best = "en"
    best_score = float(sum(word_counts[w] for w in _EN_WORDS if w in word_counts)) if word_counts else 0.0
    for code, diacritics, stopwords in _LATIN_HINTS:
        score = float(sum(word_counts[w] for w in stopwords if w in word_counts)) if word_counts else 0.0
        if code in _CONTEXT_ONLY_HINTS:
            if use_stopwords:
                score += len(diacritics.findall(lower)) * 0.8
        elif not is_ascii:
            score += len(diacritics.findall(lower)) * 0.8
        if score > best_score:
            best, best_score = code, score
    return best


#: Characters examined (half from the start, half from the end). Detection runs on the GUI
#: thread for every query and is linear in the length: a pasted document of 1M characters
#: took 0.7 s; a few thousand characters decide the language just as well.
DETECT_SAMPLE = 4000


def detect(text: str) -> str:
    """Return an internal language code for ``text`` (defaults to ``en``)."""
    text = text.strip()
    if not text:
        return "en"
    if len(text) > DETECT_SAMPLE:
        half = DETECT_SAMPLE // 2
        text = text[:half] + "\n" + text[-half:]
    if text.isascii():
        return _detect_latin(text) if any(c.isalpha() for c in text) else "en"
    counts: dict[str, int] = {}
    for ch in text:
        s = _script_of(ch)
        if s:
            counts[s] = counts.get(s, 0) + 1
    if not counts:
        return "en"

    script = max(counts, key=lambda k: counts[k])
    kana = counts.get("kana", 0)
    han = counts.get("han", 0)
    hangul = counts.get("hangul", 0)
    latin = counts.get("latin", 0)

    # Japanese mixes kana and han; any noticeable kana means Japanese, unless another
    # script dominates (e.g. an English paragraph mentioning one kana character).
    if kana and script in ("kana", "han", "latin") and kana * 10 >= (kana + han) and (kana + han) * 3 >= latin:
        return "ja"
    if hangul and script in ("hangul", "han", "latin") and hangul >= max(1, han // 2) and (hangul + han) * 3 >= latin:
        return "ko"

    # Chinese text often contains latin words; prefer han once it is significant,
    # but only when han or latin dominates (a lone Han char in Russian/Arabic/Thai is not Chinese).
    if han and script in ("han", "latin") and han * 3 >= latin:
        return _chinese_variant(text)

    mapping = {
        "han": None,
        "kana": "ja",
        "hangul": "ko",
        "thai": "th",
        "hebrew": "he",
        "greek": "el",
        "devanagari": "hi",
        "bengali": "bn",
        "tamil": "ta",
        "khmer": "km",
        "lao": "lo",
        "myanmar": "my",
    }
    if script == "cyrillic":
        return "uk" if re.search(r"[іїєґ]", text.lower()) else "ru"
    if script == "arabic":
        return "fa" if re.search(r"[پچژگ]", text) else ("ur" if re.search(r"[ٹڈڑںے]", text) else "ar")
    if script == "latin":
        return _detect_latin(text)
    code = mapping.get(script)
    return code or _chinese_variant(text)


_WORD_RE = re.compile(r"^[A-Za-z][A-Za-z'\-]*$")


def is_english_word(text: str) -> bool:
    """True for a single English word (e.g. ``hello``, ``well-known``)."""
    t = text.strip()
    return bool(t) and len(t) <= 45 and bool(_WORD_RE.match(t))


def is_short_chinese_word(text: str) -> bool:
    t = text.strip()
    return 0 < len(t) <= 6 and all(_script_of(c) == "han" for c in t)


def is_word_like(text: str) -> bool:
    """Something a dictionary can look up (single word or short phrase)."""
    t = text.strip()
    if is_english_word(t) or is_short_chinese_word(t):
        return True
    parts = t.split()
    return 1 < len(parts) <= 3 and all(_WORD_RE.match(p) for p in parts)
