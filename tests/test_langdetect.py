import pytest

from easydict_win.langdetect import detect, is_english_word, is_word_like
from easydict_win.languages import pick_target


@pytest.mark.parametrize("text,lang", [
    ("hello", "en"),
    ("The quick brown fox jumps over the lazy dog", "en"),
    ("你好，世界", "zh-Hans"),
    ("這是一個繁體中文的句子，我們來測試", "zh-Hant"),
    ("これは日本語の文章です", "ja"),
    ("안녕하세요 세계", "ko"),
    ("Привет, как дела?", "ru"),
    ("Je ne sais pas pourquoi il est là", "fr"),
    ("Ich weiß nicht, warum das so ist", "de"),
    ("¿Dónde está la biblioteca?", "es"),
    ("مرحبا بالعالم", "ar"),
    ("สวัสดีครับ", "th"),
    ("Python 是一种编程语言", "zh-Hans"),
    ("", "en"),
    ("12345", "en"),
])
def test_detect(text, lang):
    assert detect(text) == lang


def test_word_like():
    assert is_english_word("hello")
    assert is_english_word("well-known")
    assert not is_english_word("hello world")
    assert is_word_like("look up")
    assert is_word_like("苹果")
    assert not is_word_like("This is a whole sentence with many words.")


@pytest.mark.parametrize("src,expected", [
    ("zh-Hans", "en"), ("en", "zh-Hans"), ("ja", "zh-Hans"), ("zh-Hant", "en"),
])
def test_pick_target(src, expected):
    assert pick_target(src, "zh-Hans", "en") == expected


def test_pick_target_second_language_traditional():
    assert pick_target("zh-Hant", "zh-Hans", "zh-Hant") == "zh-Hans"


@pytest.mark.parametrize("word", ["do", "as", "no", "die", "van", "per", "con", "dan", "pain", "chat", "gift"])
def test_short_english_words_stay_english(word):
    # these collide with foreign stop words; as single words they are English look-ups
    assert detect(word) == "en"


@pytest.mark.parametrize("text,lang", [("café", "fr"), ("Straße", "de"), ("¿Qué?", "es")])
def test_diacritics_still_count_for_single_words(text, lang):
    assert detect(text) == lang


@pytest.mark.parametrize("word", ["hijack", "Beijing", "Fiji", "marijuana", "Dijkstra"])
def test_english_words_with_ij_stay_english(word):
    assert detect(word) == "en"


def test_dutch_sentence_still_detected():
    assert detect("Ik weet het niet, hij is bij mij") == "nl"


@pytest.mark.parametrize("text,lang", [
    ("Привет, это русский текст с 中 символом", "ru"),
    ("مرحبا بالعالم هذا نص عربي مع 中", "ar"),
    ("สวัสดีครับ นี่คือข้อความภาษาไทย 中", "th"),
    ("Python 是一种编程语言", "zh-Hans"),
])
def test_stray_han_does_not_override_other_non_latin_scripts(text, lang):
    assert detect(text) == lang
