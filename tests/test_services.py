import asyncio
import http.server
import json
import threading
import time

import httpx
import pytest
import respx

from easydict_win.config import Settings
from easydict_win.net import build_async_http_client
from easydict_win.services import (
    SERVICE_CLASSES,
    AsyncQueryContext,
    NotConfigured,
    QueryContext,
    QueryRequest,
    ServiceError,
    UnsupportedLanguage,
)
from easydict_win.services.baidu import baidu_sign
from easydict_win.services.llm import build_prompt
from easydict_win.services.tencent import tc3_headers
from easydict_win.services.youdao import youdao_sign


def make(sid, **options):
    s = Settings()
    for k, v in options.items():
        s.set_service_option(sid, k, v)
    return SERVICE_CLASSES[sid](s)


def ctx(partials=None):
    return QueryContext(httpx.Client(), on_partial=(partials.append if partials is not None else None))


EN_ZH = QueryRequest("hello", "auto", "zh-Hans", "en")
SENT = QueryRequest("How are you today?", "auto", "zh-Hans", "en")


def sse(events):
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"


def test_all_services_have_metadata():
    for sid, cls in SERVICE_CLASSES.items():
        assert cls.id == sid and cls.name
        assert cls.kind in ("translate", "dict", "ai")


@respx.mock
def test_google_free():
    route = respx.get("https://translate.googleapis.com/translate_a/single").mock(return_value=httpx.Response(200, json={
        "sentences": [{"trans": "你好", "orig": "hello"}, {"src_translit": "həˈlō"}],
        "dict": [{"pos": "noun", "terms": ["你好", "招呼"]}],
        "src": "en",
    }))
    r = make("google").run(EN_ZH, ctx())
    assert r.translation == "你好"
    assert r.definitions[0].pos == "n." and "招呼" in r.definitions[0].meaning
    assert r.detected_source == "en"
    q = route.calls[0].request.url.params
    assert q["sl"] == "auto" and q["tl"] == "zh-CN" and q.get_list("dt") == ["t", "bd", "rm"]


@respx.mock
def test_google_official_api():
    respx.post("https://translation.googleapis.com/language/translate/v2").mock(return_value=httpx.Response(200, json={
        "data": {"translations": [{"translatedText": "你好 &amp; 世界", "detectedSourceLanguage": "en"}]}}))
    r = make("google", api_key="k").run(EN_ZH, ctx())
    assert r.translation == "你好 & 世界"
    request = respx.calls.last.request
    assert request.headers["X-goog-api-key"] == "k" and "key" not in request.url.params


@respx.mock
def test_youdao_dict_english_word():
    respx.get("https://dict.youdao.com/jsonapi").mock(return_value=httpx.Response(200, json={
        "ec": {"exam_type": ["CET4"], "word": [{
            "usphone": "həˈloʊ", "ukphone": "həˈləʊ",
            "trs": [{"tr": [{"l": {"i": ["int. 喂，你好"]}}]}, {"tr": [{"l": {"i": ["n. 招呼，问候"]}}]}],
            "wfs": [{"wf": {"name": "复数", "value": "hellos"}}],
            "return-phrase": {"l": {"i": "hello"}},
        }]}}))
    svc = make("youdao_dict")
    assert svc.accepts(EN_ZH)
    assert not svc.accepts(SENT)
    r = svc.run(EN_ZH, ctx())
    assert [p.label for p in r.phonetics] == ["英", "美"]
    assert r.phonetics[1].audio_url.endswith("audio=hello&type=2")
    assert r.definitions[0].pos == "int." and r.definitions[0].meaning == "喂，你好"
    assert r.forms == [("复数", "hellos")] and r.tags == ["CET4"]


@respx.mock
def test_youdao_dict_chinese_word():
    respx.get("https://dict.youdao.com/jsonapi").mock(return_value=httpx.Response(200, json={
        "ce": {"word": [{"phone": "nǐ hǎo", "trs": [{"tr": [{"l": {
            "i": ["", {"#text": "hello"}], "#tran": "喂，你好"}}]}]}]}}))
    req = QueryRequest("你好", "auto", "en", "zh-Hans")
    r = make("youdao_dict").run(req, ctx())
    assert r.phonetics[0].text == "nǐ hǎo"
    assert r.definitions[0].pos == "hello"


@respx.mock
def test_deepl_free_endpoint_and_quota():
    route = respx.post("https://api-free.deepl.com/v2/translate").mock(return_value=httpx.Response(200, json={
        "translations": [{"text": "你今天好吗？", "detected_source_language": "EN"}]}))
    r = make("deepl", api_key="xyz:fx").run(SENT, ctx())
    assert r.translation == "你今天好吗？" and r.detected_source == "en"
    body = json.loads(route.calls[0].request.content)
    assert body == {"text": [SENT.text], "target_lang": "ZH-HANS"}
    assert route.calls[0].request.headers["Authorization"] == "DeepL-Auth-Key xyz:fx"
    route.mock(return_value=httpx.Response(456))
    with pytest.raises(ServiceError, match="额度"):
        make("deepl", api_key="xyz:fx").run(SENT, ctx())


@respx.mock
def test_deeplx():
    respx.post("http://127.0.0.1:1188/translate").mock(return_value=httpx.Response(200, json={"code": 200, "data": "好"}))
    r = make("deepl", endpoint="http://127.0.0.1:1188/translate").run(SENT, ctx())
    assert r.translation == "好"


def test_not_configured_and_unsupported():
    with pytest.raises(NotConfigured):
        make("baidu").run(SENT, ctx())
    with pytest.raises(UnsupportedLanguage):
        make("caiyun", token="t").run(QueryRequest("x", "auto", "fil", "en"), ctx())


def test_signatures():
    assert baidu_sign("2015063000000001", "apple", "1435660288", "12345678") == "f89f9594663708c1605f3d736d01d2d4"
    assert len(youdao_sign("k", "s", "a" * 30, "salt", "1")) == 64
    h = tc3_headers("AKID", "SECRET", "TextTranslate", "2018-03-21", "ap-guangzhou", "{}", timestamp=1700000000)
    assert h["Authorization"].startswith("TC3-HMAC-SHA256 Credential=AKID/2023-11-14/tmt/tc3_request")
    assert h["X-TC-Timestamp"] == "1700000000"


@respx.mock
def test_baidu_error_code():
    respx.post("https://fanyi-api.baidu.com/api/trans/vip/translate").mock(
        return_value=httpx.Response(200, json={"error_code": "54001", "error_msg": "Invalid Sign"}))
    with pytest.raises(ServiceError, match="签名错误"):
        make("baidu", app_id="a", secret="b").run(SENT, ctx())


@respx.mock
def test_http_errors_are_mapped():
    respx.post("https://api.niutrans.com/NiuTransServer/translation").mock(return_value=httpx.Response(401, text="bad key"))
    with pytest.raises(ServiceError, match="认证失败"):
        make("niutrans", api_key="k").run(SENT, ctx())
    respx.post("https://api.niutrans.com/NiuTransServer/translation").mock(side_effect=httpx.ConnectTimeout("t"))
    with pytest.raises(ServiceError, match="超时"):
        make("niutrans", api_key="k").run(SENT, ctx())


@respx.mock
def test_openai_streaming():
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(
        200, headers={"content-type": "text/event-stream"},
        text=sse([{"choices": [{"delta": {"role": "assistant"}}]},
                  {"choices": [{"delta": {"content": "你今天"}}]},
                  {"choices": [{"delta": {"content": "好吗？"}}]}])))
    partials = []
    r = make("openai", api_key="sk").run(SENT, ctx(partials))
    assert r.translation == "你今天好吗？"
    assert partials[-1] == "你今天好吗？"
    body = json.loads(route.calls[0].request.content)
    assert body["stream"] is True and body["messages"][0]["role"] == "system"
    assert "Simplified Chinese" in body["messages"][0]["content"]
    assert route.calls[0].request.headers["Authorization"] == "Bearer sk"


@respx.mock
def test_ollama_needs_no_key_and_custom_base():
    respx.post("http://localhost:11434/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    assert make("ollama").run(SENT, ctx()).translation == "好"
    respx.post("https://my.host/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "ok"}}]}])))
    svc = make("custom_openai", base_url="https://my.host/v1", model="m")
    assert svc.is_configured()
    assert svc.run(SENT, ctx()).translation == "ok"
    assert not make("custom_openai").is_configured()


@respx.mock
def test_gemini_streaming():
    route = respx.post("https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent").mock(
        return_value=httpx.Response(200, text=sse([
            {"candidates": [{"content": {"parts": [{"text": "你"}]}}]},
            {"candidates": [{"content": {"parts": [{"text": "好"}]}}]}])))
    assert make("gemini", api_key="g").run(SENT, ctx()).translation == "你好"
    assert route.calls[0].request.headers["x-goog-api-key"] == "g"
    assert "generationConfig" not in json.loads(route.calls[0].request.content)  # default temperature


@respx.mock
def test_claude_streaming():
    events = [
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
            "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 10, "output_tokens": 0}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "你今天"}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "好吗？"}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 5}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    body = "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)
    route = respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body))
    partials = []
    r = make("claude", api_key="sk-ant").run(SENT, ctx(partials))
    assert r.translation == "你今天好吗？"
    assert partials
    req = route.calls[0].request
    assert req.headers["x-api-key"] == "sk-ant"
    assert req.headers["anthropic-version"] == "2023-06-01"
    sent = json.loads(req.content)
    assert sent["model"] == "claude-haiku-5-5" and sent["stream"] is True
    assert sent["output_config"] == {"effort": "low"}
    assert "fallbacks" not in sent and "anthropic-beta" not in req.headers      # none for Haiku
    make("claude", api_key="sk-ant", model="claude-opus-5-6").run(SENT, ctx())
    req = route.calls[1].request
    assert json.loads(req.content)["fallbacks"] == "default"
    assert req.headers["anthropic-beta"] == "server-side-fallback-2026-07-01"


def test_llm_dict_mode_prompt():
    system, user = build_prompt(EN_ZH, dict_mode=True)
    assert "dictionary" in system and user == "hello"
    system, _ = build_prompt(SENT, dict_mode=True)
    assert "translation engine" in system


# ---- regressions from the review -------------------------------------------
def test_reasoning_models_get_no_temperature():
    from easydict_win.services.llm import supports_temperature
    assert supports_temperature("gpt-4.1-mini") and supports_temperature("qwen2.5")
    for m in ("gpt-5-mini", "o3-mini", "o4-mini", "deepseek-reasoner", "openai/gpt-5", "gpt-6-luna", "gpt-6.2-sol"):
        assert not supports_temperature(m)


@respx.mock
def test_reasoning_effort_only_for_reasoning_models():
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    make("openai", api_key="k").run(SENT, ctx())  # default model is a reasoning model
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == "gpt-6-luna" and body["reasoning_effort"] == "low" and "temperature" not in body
    make("openai", api_key="k", model="gpt-4.1-mini").run(SENT, ctx())
    body = json.loads(route.calls[1].request.content)
    assert "reasoning_effort" not in body and body["temperature"] == 0.2
    # custom endpoints: only when the user asked for it, whatever the model is called
    custom = respx.post("https://my.host/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    make("custom_openai", base_url="https://my.host/v1", model="gpt-6-luna").run(SENT, ctx())
    assert "reasoning_effort" not in json.loads(custom.calls[0].request.content)
    make("custom_openai", base_url="https://my.host/v1", model="m", reasoning_effort="high").run(SENT, ctx())
    assert json.loads(custom.calls[1].request.content)["reasoning_effort"] == "high"


@respx.mock
def test_deepseek_thinking_is_off_unless_enabled():
    route = respx.post("https://api.deepseek.com/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    make("deepseek", api_key="k").run(SENT, ctx())
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == "deepseek-flash" and body["thinking"] == {"type": "disabled"}
    make("deepseek", api_key="k", thinking=True).run(SENT, ctx())
    assert json.loads(route.calls[1].request.content)["thinking"] == {"type": "enabled"}
    ollama = respx.post("http://localhost:11434/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    make("ollama").run(SENT, ctx())
    sent = json.loads(ollama.calls[0].request.content)
    assert "thinking" not in sent and "reasoning_effort" not in sent


@respx.mock
def test_gpt5_request_has_no_temperature():
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    make("openai", api_key="k", model="gpt-5-mini").run(SENT, ctx())
    assert "temperature" not in json.loads(route.calls[0].request.content)


def test_auto_source_prompt_does_not_assert_language():
    system, _ = build_prompt(QueryRequest("el gato negro", "auto", "zh-Hans", "en"), dict_mode=False)
    assert "English" not in system and "Simplified Chinese" in system
    system, _ = build_prompt(QueryRequest("el gato negro", "es", "zh-Hans", "es"), dict_mode=False)
    assert "Spanish" in system


def test_auto_source_not_rejected_by_small_language_maps():
    # offline guess "fil" is not in Caiyun's map, but with auto the service gets "auto"
    svc = make("caiyun", token="t")
    assert svc.supports(QueryRequest("x", "auto", "zh-Hans", "fil"))
    assert not svc.supports(QueryRequest("x", "fil", "zh-Hans", "fil"))


@respx.mock
def test_google_long_text_uses_post():
    route = respx.post("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "长"}], "src": "en"}))
    long_text = "word " * 400
    r = make("google").run(QueryRequest(long_text, "auto", "zh-Hans", "en"), ctx())
    assert r.translation == "长"
    req = route.calls[0].request
    assert "q" not in req.url.params and b"q=word" in req.content


@respx.mock
def test_azure_region_can_be_empty():
    route = respx.post("https://api.cognitive.microsofttranslator.com/translate").mock(
        return_value=httpx.Response(200, json=[{"translations": [{"text": "好"}]}]))
    make("azure", api_key="k", region="").run(SENT, ctx())
    assert "Ocp-Apim-Subscription-Region" not in route.calls[0].request.headers
    make("azure", api_key="k", region="eastasia").run(SENT, ctx())
    assert route.calls[1].request.headers["Ocp-Apim-Subscription-Region"] == "eastasia"


def test_relay_error_strings_are_shown():
    from easydict_win.services.llm import _error_text
    assert _error_text({"message": "quota exceeded"}) == "quota exceeded"
    assert _error_text("quota exceeded") == "quota exceeded"


@respx.mock
def test_openai_stream_with_string_error():
    respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(
        200, text='data: {"error": "quota exceeded"}\n\n'))
    with pytest.raises(ServiceError, match="quota exceeded"):
        make("openai", api_key="k").run(SENT, ctx())


def test_no_temperature_for_claude_models_via_relay():
    from easydict_win.services.llm import supports_temperature
    for m in ("claude-sonnet-5-5", "anthropic/claude-haiku-5-5"):
        assert not supports_temperature(m)


def test_build_http_client_bypasses_proxy_for_loopback():
    from easydict_win.query import build_http_client
    client = build_http_client("127.0.0.1:7890", 7.0)
    try:
        assert client.timeout.connect == 7.0
        for url in ("http://localhost:11434/v1/chat/completions", "http://127.0.0.1:1188/translate", "http://[::1]:8080/v1"):
            transport = client._transport_for_url(httpx.URL(url))
            assert type(transport._pool).__name__ == "ConnectionPool"
        ext = client._transport_for_url(httpx.URL("https://api.anthropic.com/v1/messages"))
        assert type(ext._pool).__name__ == "HTTPProxy"
    finally:
        client.close()


def test_build_http_client_rejects_invalid_proxy():
    from easydict_win.query import build_http_client
    with pytest.raises((ValueError, httpx.InvalidURL)):
        build_http_client("socks9://bad", 5.0)
    with pytest.raises((ValueError, httpx.InvalidURL)):
        build_http_client("http://127.0.0.1:abc", 5.0)


@respx.mock
def test_claude_refusal_custom_base_and_errors():
    # Custom base URL ending with /v1 must not duplicate /v1
    route = respx.post("https://relay.example/v1/messages").mock(return_value=httpx.Response(
        200, text=(
            'event: content_block_delta\ndata: {"type":"content_block_delta","delta":{"type":"text_delta","text":"好"}}\n\n'
            'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}\n\n'
        )))
    assert make("claude", api_key="k", base_url="https://relay.example/v1").run(SENT, ctx()).translation == "好"
    assert route.called

    # Refusal stop_reason raises a readable error
    respx.post("https://api.anthropic.com/v1/messages").mock(return_value=httpx.Response(
        200, text='event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"refusal"}}\n\n'))
    with pytest.raises(ServiceError, match="拒绝"):
        make("claude", api_key="k").run(SENT, ctx())

    # Streaming error event surfaces its message
    respx.post("https://api.anthropic.com/v1/messages").mock(return_value=httpx.Response(
        200, text='event: error\ndata: {"type":"error","error":{"message":"overloaded"}}\n\n'))
    with pytest.raises(ServiceError, match="overloaded"):
        make("claude", api_key="k").run(SENT, ctx())

    # HTTP 401 goes through shared raise_for_status
    respx.post("https://api.anthropic.com/v1/messages").mock(return_value=httpx.Response(
        401, json={"error": {"message": "invalid x-api-key"}}))
    with pytest.raises(ServiceError, match="认证失败.*invalid x-api-key"):
        make("claude", api_key="k").run(SENT, ctx())


def test_strip_reasoning():
    from easydict_win.services.llm import strip_reasoning
    assert strip_reasoning("<think>\nlet me see...\n</think>\n\n你好") == "你好"
    assert strip_reasoning("<think>still thinking") == ""              # streaming: block not closed yet
    assert strip_reasoning("<THINKING>x</THINKING>ok") == "ok"
    assert strip_reasoning("你好 <think> 不在开头的保持原样") == "你好 <think> 不在开头的保持原样"
    assert strip_reasoning("plain") == "plain"


def test_reasoning_filter_matches_strip_reasoning_for_every_prefix():
    import random

    from easydict_win.services.llm import ReasoningFilter, strip_reasoning
    pieces = ["<think>", "</think>", "<THINKING>", "</Thinking>", "<thi", "nk>", "</th", "ink>", "<", ">",
              "think", "ing>", " ", "\n", "a", "你好"]
    rng = random.Random(7)
    for _ in range(3000):
        deltas = [rng.choice(pieces) for _ in range(rng.randint(1, 10))]
        for split in (deltas, list("".join(deltas))):     # as streamed, and one character at a time
            f, raw = ReasoningFilter(), ""
            for d in split:
                raw += d
                f.feed(d)
                assert f.text() == strip_reasoning(raw), repr(raw)
                assert f.visible() in ("", f.text())        # nothing shown while it may be a tag


def test_long_think_block_is_not_rescanned_per_delta():
    import threading
    import time

    from easydict_win.services.llm import LLMService

    class Thinker(LLMService):
        id, name, config_fields = "thinker", "Thinker", []

        def stream(self, system, user, ctx):
            yield "<think>"
            for _ in range(20_000):
                yield "word "
            yield "</think>\n\n你好"

    # Nothing is shown while thinking, so the partial throttle never applied and the joined
    # text was re-scanned per delta: ~2.5 s of CPU here (100K characters); now milliseconds.
    partials: list[str] = []
    context = QueryContext(httpx.Client(), threading.Event(), partials.append, partial_interval=0.06)
    start = time.perf_counter()
    result = Thinker(Settings()).run(SENT, context)
    assert result.translation == "你好" and partials == ["你好"]
    assert time.perf_counter() - start < 0.5


@respx.mock
def test_local_model_think_block_is_hidden():
    chunks = ["<think>", "The user wants", " a translation.</think>", "\n\n你今天", "好吗？"]
    respx.post("http://localhost:11434/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": c}}]} for c in chunks])))
    partials = []
    r = make("ollama").run(SENT, ctx(partials))
    assert r.translation == "你今天好吗？"
    assert partials == ["你今天", "你今天好吗？"]                         # nothing shown while thinking


# ---- several custom OpenAI-compatible services ------------------------------
@respx.mock
def test_custom_instances_have_their_own_options_and_names():
    from easydict_win.services import (
        CUSTOM_PRESETS,
        is_custom_instance,
        new_custom_id,
        secret_keys,
        service_class,
        service_name,
    )
    s = Settings()
    s.service_options = {
        "custom_openai": {"base_url": "https://one.host/v1", "model": "m1", "api_key": "k1"},
        "custom_openai:2": {"name": "Groq", "base_url": "https://two.host/openai/v1", "model": "m2", "api_key": "k2"},
    }
    first, second = service_class("custom_openai"), service_class("custom_openai:2")
    assert second is not first and second is service_class("custom_openai:2") and second.id == "custom_openai:2"
    assert issubclass(second, first) and [f.key for f in second.config_fields][0] == "name"
    assert service_name("custom_openai", s) == "自定义 OpenAI 兼容" and service_name("custom_openai:2", s) == "Groq"
    assert service_name("google", s) == "Google 翻译" and service_name("nope", s) == "nope"
    assert service_class("custom_openai:") is None and service_class("unknown:2") is None
    assert is_custom_instance("custom_openai:2") and not is_custom_instance("openai")
    assert secret_keys("custom_openai:2") == {"api_key"}
    assert new_custom_id(["custom_openai", "custom_openai:2", "custom_openai:3"]) == "custom_openai:4"
    assert all(url.startswith("http") and name for name, url in CUSTOM_PRESETS)

    one = respx.post("https://one.host/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "一"}}]}])))
    two = respx.post("https://two.host/openai/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "二"}}]}])))
    r1, r2 = first(s).run(SENT, ctx()), second(s).run(SENT, ctx())
    assert (r1.translation, r1.service_id) == ("一", "custom_openai")
    assert (r2.translation, r2.service_id) == ("二", "custom_openai:2")
    assert json.loads(one.calls[0].request.content)["model"] == "m1"
    assert json.loads(two.calls[0].request.content)["model"] == "m2"
    assert two.calls[0].request.headers["Authorization"] == "Bearer k2"
    assert not service_class("custom_openai:9")(s).is_configured()       # a new, empty instance


def test_reasoning_model_detection_edge_cases():
    from easydict_win.services.llm import is_reasoning_model
    for name in ("gpt-5", "gpt-5.4-mini", "gpt-6-luna", "openai/gpt-6.2-sol", "o3-mini", "GPT-5-mini"):
        assert is_reasoning_model(name), name
    # Azure deployment names: "gpt-35-turbo" is GPT-3.5, not GPT-35
    for name in ("gpt-35-turbo", "gpt-4.1-mini", "gpt-4o", "gpt-4-32k", "qwen3", "deepseek-flash", ""):
        assert not is_reasoning_model(name), name


@respx.mock
def test_reasoning_effort_can_be_left_to_the_model():
    route = respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": "好"}}]}])))
    make("openai", api_key="k", reasoning_effort="default").run(SENT, ctx())
    body = json.loads(route.calls[0].request.content)
    assert "reasoning_effort" not in body and "temperature" not in body


def test_editor_stores_only_what_differs_from_the_defaults(qtbot):
    from easydict_win.services import service_class
    from easydict_win.ui.settings_dialog import ServiceEditor
    s = Settings()
    editor = ServiceEditor(service_class("openai"), s, lambda: None)
    qtbot.addWidget(editor)
    editor.apply()
    assert "openai" not in s.service_options                 # nothing typed: nothing pinned
    editor.widgets["api_key"].setText("sk-1")
    editor.widgets["model"].setCurrentText("gpt-6.2-sol")
    editor.widgets["dict_mode"].setChecked(False)
    editor.apply()
    assert s.service_options["openai"] == {"api_key": "sk-1", "model": "gpt-6.2-sol", "dict_mode": False}
    editor.widgets["model"].setCurrentText("gpt-6-luna")     # back to the default: no longer stored
    editor.widgets["dict_mode"].setChecked(True)
    editor.apply()
    assert s.service_options["openai"] == {"api_key": "sk-1"}
    assert service_class("openai")(s).option("model") == "gpt-6-luna"


@respx.mock
def test_google_and_youdao_phonetics_have_speak_text():
    respx.get("https://translate.googleapis.com/translate_a/single").mock(return_value=httpx.Response(
        200, json={"sentences": [{"trans": "Hello"}, {"src_translit": "Nǐ hǎo"}], "src": "zh-CN"}))
    g_res = make("google").run(QueryRequest("你好", "auto", "en", "zh-Hans"), ctx())
    assert len(g_res.phonetics) == 1
    assert g_res.phonetics[0].speak_text == "你好" and g_res.phonetics[0].lang == "zh-Hans"

    respx.post("https://openapi.youdao.com/api").mock(return_value=httpx.Response(200, json={
        "errorCode": "0", "translation": ["你好"],
        "basic": {"uk-phonetic": "həˈləʊ", "us-phonetic": "həˈloʊ", "explains": ["int. 你好"]},
    }))
    y_res = make("youdao", app_key="id", app_secret="sec").run(QueryRequest("hello", "en", "zh-Hans", "en"), ctx())
    assert [p.speak_text for p in y_res.phonetics] == ["hello", "hello"]


@respx.mock
def test_youdao_errors_detected_source_and_dict_string_i():
    # Known Youdao error code returns a human-readable message
    respx.post("https://openapi.youdao.com/api").mock(return_value=httpx.Response(200, json={"errorCode": "401"}))
    with pytest.raises(ServiceError, match="401.*欠费"):
        make("youdao", app_key="id", app_secret="sec").run(SENT, ctx())

    # Unknown Youdao error code falls back cleanly
    respx.post("https://openapi.youdao.com/api").mock(return_value=httpx.Response(200, json={"errorCode": "9999"}))
    with pytest.raises(ServiceError, match="9999"):
        make("youdao", app_key="id", app_secret="sec").run(SENT, ctx())

    # Successful Youdao API response parses detected source from "l" ("en2zh-CHS")
    respx.post("https://openapi.youdao.com/api").mock(return_value=httpx.Response(200, json={
        "errorCode": "0", "translation": ["你好"], "l": "en2zh-CHS",
    }))
    r = make("youdao", app_key="id", app_secret="sec").run(QueryRequest("hello", "auto", "zh-Hans", "es"), ctx())
    assert r.detected_source == "en"

    # YoudaoDictService handles string (non-list) "i" fields without iterating per character
    parsed = make("youdao_dict").parse("apple", {
        "ec": {"word": [{"trs": [{"tr": [{"l": {"i": "n. apple"}}]}]}]},
    })
    assert len(parsed.definitions) == 1 and parsed.definitions[0].meaning == "apple"


@respx.mock
def test_caiyun_error_and_google_host_sanitization_and_hl():
    from easydict_win import i18n
    respx.post("https://api.interpreter.caiyunai.com/v1/translator").mock(
        return_value=httpx.Response(200, json={"message": "invalid token"}))
    with pytest.raises(ServiceError, match="彩云小译错误：invalid token"):
        make("caiyun", token="bad").run(SENT, ctx())

    # Host with https:// prefix and trailing path is normalized safely
    route = respx.get("https://mirror.example/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "你好"}], "src": "en"}))
    prev = i18n.language()
    try:
        i18n.set_language("en")
        r = make("google", host="https://mirror.example/extra/path").run(SENT, ctx())
        assert r.translation == "你好"
        assert route.calls[0].request.url.params["hl"] == "en"
    finally:
        i18n.set_language(prev)


@respx.mock
def test_split_think_tag_across_streaming_chunks_stays_hidden():
    # Opening "<think>" split across two chunks must not prematurely disable think stripping
    chunks = ["<", "think>", "internal reasoning</think>\n\n", "结果"]
    respx.post("http://localhost:11434/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([{"choices": [{"delta": {"content": c}}]} for c in chunks])))
    partials = []
    r = make("ollama").run(SENT, ctx(partials))
    assert r.translation == "结果"
    assert partials == ["结果"]


def test_custom_service_errors_use_custom_name():
    from easydict_win.services import service_class
    from easydict_win.services.base import NotConfigured
    s = Settings()
    s.service_options["custom_openai:2"] = {"name": "Groq"}
    with pytest.raises(NotConfigured, match="Groq"):
        service_class("custom_openai:2")(s).run(SENT, ctx())


GOOGLE_SORRY = ("<html><head><meta http-equiv=\"content-type\" content=\"text/html; charset=utf-8\"/>"
                "<title>Sorry...</title><style> body { font-family: verdana, arial, sans-serif; } </style></head>"
                "<body><div><table><tr><td><b><font face=sans-serif size=10><font color=#4285f4>G</font>"
                "</font></b></td></tr></table></div><div>Our systems have detected unusual traffic from your "
                "computer network.</div></body></html>")


@respx.mock
def test_google_rate_limit_page_gives_an_explanation_not_html():
    """Regression: the 429 error showed Google's whole "Sorry..." HTML page in the card."""
    respx.get("https://translate.googleapis.com/translate_a/single").mock(return_value=httpx.Response(
        429, headers={"content-type": "text/html; charset=UTF-8"}, text=GOOGLE_SORRY))
    with pytest.raises(ServiceError) as info:
        make("google").run(SENT, ctx())
    message = str(info.value)
    assert "<" not in message and "font" not in message
    assert "429" in message and "代理" in message and "API Key" in message
    respx.get("https://translate.googleapis.com/translate_a/single").mock(return_value=httpx.Response(
        403, headers={"content-type": "text/html"}, text=GOOGLE_SORRY))
    with pytest.raises(ServiceError, match="403") as info:
        make("google").run(SENT, ctx())
    assert "检查 API Key" not in str(info.value)          # the free endpoint has no key to check


@respx.mock
def test_error_details_are_short_and_readable():
    from easydict_win.services.base import MAX_ERROR_DETAIL, error_detail
    cases = [
        (httpx.Response(502, headers={"content-type": "text/html"},
                        text="<html><head><title>502 Bad &amp; Gateway</title></head><body>x</body></html>"),
         "502 Bad & Gateway"),
        (httpx.Response(500, text="<!DOCTYPE html><html><body><h1>oops</h1></body></html>"), ""),
        (httpx.Response(400, json={"error": {"message": "model not found"}}), "model not found"),
        (httpx.Response(400, json={"error": "quota exceeded"}), "quota exceeded"),
        (httpx.Response(400, json={"message": "bad\n  request"}), "bad request"),
        (httpx.Response(400, text="plain   text\nreason"), "plain text reason"),
        (httpx.Response(400, text=""), ""),
    ]
    for resp, expected in cases:
        assert error_detail(resp) == expected
    long = error_detail(httpx.Response(400, text="x" * 1000))
    assert len(long) == MAX_ERROR_DETAIL and long.endswith("…")
    route = respx.post("https://api.deepl.com/v2/translate").mock(return_value=httpx.Response(
        502, headers={"content-type": "text/html"}, text="<html><title>Bad gateway</title><body>...</body></html>"))
    with pytest.raises(ServiceError) as info:
        make("deepl", api_key="k").run(SENT, ctx())
    assert route.called and str(info.value) == "HTTP 502: Bad gateway"


@respx.mock
def test_llm_null_tail_chunks_gemini_prefix_claude3_and_deeplx_zh_hant():
    # OpenAI stream ending with {"choices": null, "usage": {...}} must not crash
    respx.post("https://api.openai.com/v1/chat/completions").mock(return_value=httpx.Response(
        200, text=sse([
            {"choices": [{"delta": {"content": "你好"}}]},
            {"choices": None, "usage": {"total_tokens": 10}},
        ])))
    assert make("openai", api_key="k").run(SENT, ctx()).translation == "你好"

    # Gemini strips accidental "models/" prefix and tolerates null candidates/parts
    g_route = respx.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:streamGenerateContent"
    ).mock(return_value=httpx.Response(
        200, text=sse([
            {"candidates": [{"content": {"parts": [{"text": "世界"}]}}]},
            {"candidates": None},
        ])))
    assert make("gemini", api_key="k", model="models/gemini-3.5-flash-lite").run(SENT, ctx()).translation == "世界"
    assert g_route.called

    # Legacy claude-3-* omits output_config and caps max_tokens <= 8192
    c_route = respx.post("https://api.anthropic.com/v1/messages").mock(return_value=httpx.Response(
        200, text=sse([{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "好"}}])))
    assert make("claude", api_key="k", model="claude-3-5-sonnet-20241022").run(SENT, ctx()).translation == "好"
    c_body = json.loads(c_route.calls[0].request.content)
    assert "output_config" not in c_body and c_body["max_tokens"] <= 8192

    # DeepLX preserves ZH-HANT instead of truncating to ZH
    dx = respx.post("https://deeplx.example/translate").mock(return_value=httpx.Response(
        200, json={"code": 200, "data": "你好"}))
    req_hant = QueryRequest("hello", "en", "zh-Hant", "en")
    assert make("deepl", endpoint="https://deeplx.example/translate").run(req_hant, ctx()).translation == "你好"
    assert json.loads(dx.calls[0].request.content)["target_lang"] == "ZH-HANT"

    # Google free switches to POST for long CJK text (> 1200 UTF-8 bytes even with < 500 chars)
    g_post = respx.post("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "ok"}], "src": "zh-CN"}))
    long_zh = QueryRequest("测" * 450, "zh-Hans", "en", "zh-Hans")
    assert make("google").run(long_zh, ctx()).translation == "ok"
    assert g_post.called


def test_cancel_event_closes_tracked_response_immediately():
    from easydict_win.services.base import CancelEvent, Cancelled

    closed = []

    class FakeResp:
        def close(self):
            closed.append(1)

    cancel = CancelEvent()
    qctx = QueryContext(None, cancel_event=cancel)
    with qctx.track_response(FakeResp()):
        cancel.set()
        assert closed == [1]
        with pytest.raises(Cancelled):
            qctx.check()


def test_gemini_endpoint_handles_existing_version_and_option_none_uses_default():
    s = Settings()
    s.set_service_option("gemini", "api_key", "k")
    s.set_service_option("gemini", "model", None)  # explicit null in JSON falls back to default
    svc = SERVICE_CLASSES["gemini"](s)
    default_model = next(f.default for f in svc.config_fields if f.key == "model")
    assert svc.option("model") == default_model

    s.set_service_option("gemini", "model", "gemini-3.5-flash-lite")
    for base, expected_prefix in [
        ("https://relay.example/v1beta", "https://relay.example/v1beta/models/"),
        ("https://relay.example/v1beta/", "https://relay.example/v1beta/models/"),
        ("https://relay.example/v1", "https://relay.example/v1/models/"),
        ("https://relay.example/proxy", "https://relay.example/proxy/v1beta/models/"),
    ]:
        s.set_service_option("gemini", "base_url", base)
        assert svc.endpoint().startswith(expected_prefix), (base, svc.endpoint())


def test_abort_sync_response_unblocks_stalled_sse_stream_immediately():
    """Real loopback TCP server stalling mid-SSE: CancelEvent aborts via socket.shutdown without waiting."""
    import socket
    import threading
    import time

    from easydict_win.services.base import CancelEvent, Cancelled

    streaming = threading.Event()
    release = threading.Event()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    def serve() -> None:
        try:
            conn, _ = srv.accept()
            conn.recv(4096)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: text/event-stream\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
                b'39\r\ndata: {"choices":[{"delta":{"content":"hi"}}]}\n\n\r\n'
            )
            streaming.set()
            release.wait(10)
            conn.close()
        except OSError:
            pass

    server_t = threading.Thread(target=serve, daemon=True)
    server_t.start()

    cancel = CancelEvent()
    outcome: list[object] = []

    def worker() -> None:
        with httpx.Client(timeout=20.0) as client:
            try:
                make("ollama", base_url=f"http://127.0.0.1:{port}/v1").run(
                    SENT, QueryContext(client, cancel_event=cancel)
                )
                outcome.append("done")
            except Cancelled:
                outcome.append("cancelled")
            except Exception as e:
                outcome.append(e)

    worker_t = threading.Thread(target=worker, daemon=True)
    worker_t.start()
    try:
        assert streaming.wait(5), "server never started streaming"
        time.sleep(0.05)  # let client read first chunk and block on the next read
        t0 = time.monotonic()
        cancel.set()
        worker_t.join(2.0)
        elapsed = time.monotonic() - t0
        assert not worker_t.is_alive(), "sync stream worker stayed blocked after cancel"
        assert outcome == ["cancelled"] and elapsed < 0.8, (outcome, elapsed)
    finally:
        release.set()
        srv.close()
        server_t.join(2)


# ---- answers that were cut off, connection reuse, proxies ---------------------

def arun(service, req, handler, partials=None):
    """Run ``service`` through the async path the app uses, against ``handler(request)``."""
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await service.run_async(req, AsyncQueryContext(
                http, on_partial=partials.append if partials is not None else None))
    return asyncio.run(go())


def _openai(finish=None, text="half", done=True):
    events = [{"choices": [{"delta": {"content": text}}]}]
    if finish:
        events.append({"choices": [{"delta": {}, "finish_reason": finish}]})
    body = sse(events)
    return body if done else body.removesuffix("data: [DONE]\n\n")


def _gemini(finish=None, text="half", **extra):
    return f"data: {json.dumps({'candidates': [{'content': {'parts': [{'text': text}]}, 'finishReason': finish}], **extra})}\n\n"


def _claude(stop=None, end=True):
    events = [{"type": "content_block_delta", "delta": {"type": "text_delta", "text": "half"}}]
    if stop:
        events.append({"type": "message_delta", "delta": {"stop_reason": stop}})
    if end:
        events.append({"type": "message_stop"})
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events)


@pytest.mark.parametrize(("sid", "body", "reason"), [
    ("openai", _openai("stop"), ""),
    ("openai", _openai(None), ""),                          # a relay that only sends [DONE]
    ("openai", _openai("stop", done=False), ""),            # ... or only finish_reason
    ("openai", _openai("some_new_reason"), ""),
    ("openai", _openai("length"), "长度上限"),
    ("openai", _openai("content_filter"), "安全策略"),
    ("openai", _openai(None, done=False), "连接提前结束"),
    ("custom_openai", _openai(None, done=False), ""),       # unknown server: not strict
    ("custom_openai", _openai("length"), "长度上限"),
    ("gemini", _gemini("STOP"), ""),
    ("gemini", _gemini("MAX_TOKENS"), "长度上限"),
    ("gemini", _gemini("SAFETY"), "安全策略"),
    ("gemini", _gemini(None), "连接提前结束"),
    ("claude", _claude("end_turn"), ""),
    ("claude", _claude("end_turn", end=False), ""),
    ("claude", _claude("max_tokens"), "长度上限"),
    ("claude", _claude(None, end=False), "连接提前结束"),
])
def test_cut_off_answers_are_reported(sid, body, reason):
    service = make(sid, api_key="k", **({"base_url": "https://x.test/v1", "model": "m"} if sid == "custom_openai" else {}))
    r = arun(service, SENT, lambda request: httpx.Response(200, text=body))
    assert r.translation == "half"
    assert reason in r.incomplete and bool(r.incomplete) == bool(reason)


def test_empty_answers_say_why():
    blocked = f"data: {json.dumps({'promptFeedback': {'blockReason': 'SAFETY'}})}\n\n"
    with pytest.raises(ServiceError, match="没有返回内容.*安全策略"):
        arun(make("gemini", api_key="k"), SENT, lambda request: httpx.Response(200, text=blocked))
    with pytest.raises(ServiceError, match="没有返回内容.*长度上限"):     # all tokens went into reasoning
        arun(make("openai", api_key="k"), SENT, lambda request: httpx.Response(200, text=_openai("length", text="")))


@pytest.mark.parametrize("sid", ["openai", "claude"])
def test_streamed_queries_reuse_the_connection(sid):
    """Stopping at the end marker left the body unread, which cost a new handshake per query."""
    connections = []

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            connections.append(1)
            super().setup()

        def log_message(self, *args):
            pass

        def do_POST(self):  # noqa: N802
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            self.send_header("transfer-encoding", "chunked")
            self.end_headers()
            for event in (_openai("stop") if sid == "openai" else _claude("end_turn")).split("\n\n")[:-1]:
                data = (event + "\n\n").encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()
            time.sleep(0.02)        # the end of the body arrives after the end marker
            self.wfile.write(b"0\r\n\r\n")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()

    async def go():
        async with build_async_http_client("", 5) as client:
            for _ in range(4):
                r = await make(sid, api_key="k", base_url=f"http://127.0.0.1:{server.server_port}").run_async(
                    SENT, AsyncQueryContext(client))
                assert r.translation == "half" and not r.incomplete
    try:
        asyncio.run(go())
    finally:
        server.shutdown()
        server.server_close()
    assert len(connections) == 1


def test_a_connection_held_open_after_the_end_marker_does_not_delay_the_answer():
    async def go():
        async def body():
            yield _openai("stop").encode()
            await asyncio.sleep(30)

        transport = httpx.MockTransport(lambda request: httpx.Response(200, content=body()))
        async with httpx.AsyncClient(transport=transport) as client:
            start = time.monotonic()
            r = await make("openai", api_key="k").run_async(SENT, AsyncQueryContext(client))
            return r, time.monotonic() - start
    r, took = asyncio.run(go())
    assert r.translation == "half" and not r.incomplete and took < 2


def _pool(client, url):
    return type(client._transport_for_url(httpx.URL(url))._pool).__name__


@pytest.mark.parametrize("proxy", ["", "127.0.0.1:7890"])
def test_local_services_bypass_system_and_explicit_proxies(monkeypatch, proxy):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
        monkeypatch.setenv(name, "http://127.0.0.1:7890")
    for name in ("NO_PROXY", "no_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    client = build_async_http_client(proxy, 5)
    for url in ("http://localhost:11434/v1", "http://127.0.0.1:1188/translate", "http://[::1]:8080/v1"):
        assert _pool(client, url) == "AsyncConnectionPool"
    assert _pool(client, "https://api.anthropic.com/v1/messages") == "AsyncHTTPProxy"
