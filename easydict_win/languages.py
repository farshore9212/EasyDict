"""Language definitions shared by the whole app.

Internal language codes are BCP-47-ish tags (``zh-Hans``, ``en`` ...).
Each translation service maps these to its own codes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .i18n import language

AUTO = "auto"


@dataclass(frozen=True)
class Language:
    code: str
    name_zh: str
    name_en: str
    flag: str = ""
    tts_locale: str = ""  # QLocale name for text-to-speech


_LANGS: list[Language] = [
    Language("zh-Hans", "简体中文", "Simplified Chinese", "🇨🇳", "zh_CN"),
    Language("zh-Hant", "繁体中文", "Traditional Chinese", "🇭🇰", "zh_TW"),
    Language("en", "英语", "English", "🇬🇧", "en_US"),
    Language("ja", "日语", "Japanese", "🇯🇵", "ja_JP"),
    Language("ko", "韩语", "Korean", "🇰🇷", "ko_KR"),
    Language("fr", "法语", "French", "🇫🇷", "fr_FR"),
    Language("de", "德语", "German", "🇩🇪", "de_DE"),
    Language("es", "西班牙语", "Spanish", "🇪🇸", "es_ES"),
    Language("it", "意大利语", "Italian", "🇮🇹", "it_IT"),
    Language("pt", "葡萄牙语", "Portuguese", "🇵🇹", "pt_PT"),
    Language("ru", "俄语", "Russian", "🇷🇺", "ru_RU"),
    Language("ar", "阿拉伯语", "Arabic", "🇸🇦", "ar_SA"),
    Language("th", "泰语", "Thai", "🇹🇭", "th_TH"),
    Language("vi", "越南语", "Vietnamese", "🇻🇳", "vi_VN"),
    Language("id", "印尼语", "Indonesian", "🇮🇩", "id_ID"),
    Language("ms", "马来语", "Malay", "🇲🇾", "ms_MY"),
    Language("tr", "土耳其语", "Turkish", "🇹🇷", "tr_TR"),
    Language("nl", "荷兰语", "Dutch", "🇳🇱", "nl_NL"),
    Language("pl", "波兰语", "Polish", "🇵🇱", "pl_PL"),
    Language("uk", "乌克兰语", "Ukrainian", "🇺🇦", "uk_UA"),
    Language("sv", "瑞典语", "Swedish", "🇸🇪", "sv_SE"),
    Language("da", "丹麦语", "Danish", "🇩🇰", "da_DK"),
    Language("fi", "芬兰语", "Finnish", "🇫🇮", "fi_FI"),
    Language("no", "挪威语", "Norwegian", "🇳🇴", "nb_NO"),
    Language("cs", "捷克语", "Czech", "🇨🇿", "cs_CZ"),
    Language("el", "希腊语", "Greek", "🇬🇷", "el_GR"),
    Language("hu", "匈牙利语", "Hungarian", "🇭🇺", "hu_HU"),
    Language("ro", "罗马尼亚语", "Romanian", "🇷🇴", "ro_RO"),
    Language("bg", "保加利亚语", "Bulgarian", "🇧🇬", "bg_BG"),
    Language("he", "希伯来语", "Hebrew", "🇮🇱", "he_IL"),
    Language("hi", "印地语", "Hindi", "🇮🇳", "hi_IN"),
    Language("fa", "波斯语", "Persian", "🇮🇷", "fa_IR"),
    Language("bn", "孟加拉语", "Bengali", "🇧🇩", "bn_BD"),
    Language("ta", "泰米尔语", "Tamil", "🇮🇳", "ta_IN"),
    Language("ur", "乌尔都语", "Urdu", "🇵🇰", "ur_PK"),
    Language("km", "高棉语", "Khmer", "🇰🇭", "km_KH"),
    Language("lo", "老挝语", "Lao", "🇱🇦", "lo_LA"),
    Language("my", "缅甸语", "Burmese", "🇲🇲", "my_MM"),
    Language("mn", "蒙古语", "Mongolian", "🇲🇳", "mn_MN"),
    Language("fil", "菲律宾语", "Filipino", "🇵🇭", "fil_PH"),
]

LANGUAGES: dict[str, Language] = {lang.code: lang for lang in _LANGS}
LANGUAGE_CODES: list[str] = [lang.code for lang in _LANGS]


def display_name(code: str) -> str:
    """Name shown in the UI (follows the UI language)."""
    english = language() == "en"
    if code == AUTO:
        return "Auto detect" if english else "自动检测"
    lang = LANGUAGES.get(code)
    if lang is None:
        return code
    return lang.name_en if english else lang.name_zh


def english_name(code: str) -> str:
    """English name, used in LLM prompts."""
    if code == AUTO:
        return "the detected language"
    lang = LANGUAGES.get(code)
    return lang.name_en if lang else code


def is_chinese(code: str) -> bool:
    return code in ("zh-Hans", "zh-Hant")


def pick_target(source: str, first: str, second: str) -> str:
    """Easydict's auto target rule.

    If the text is in the user's first language, translate it into the second
    language; otherwise translate into the first language.
    """
    if source == first:
        return second
    if source == second:
        return first
    if is_chinese(source) and is_chinese(first):
        return second
    return first
