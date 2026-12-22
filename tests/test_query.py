import json

import httpx
import respx

from easydict_win.query import QueryController


@respx.mock
def test_redetect_requeries_with_corrected_language(store, qtbot):
    # "Gift" looks English offline, but Google says German -> target stays zh-Hans;
    # a word that the heuristic thinks is English while Google says Chinese would flip the target.
    store.settings.enabled_services = ["google"]
    respx.get("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "hi"}], "src": "zh-CN"}))
    ctrl = QueryController(store)
    started = []
    ctrl.started.connect(lambda qid, req, sids, deferred: started.append(req))
    ctrl.query("abc")
    qtbot.waitUntil(lambda: len(started) == 2, timeout=5000)
    assert started[0].detected == "en" and started[0].target == "zh-Hans"
    assert started[1].detected == "zh-Hans" and started[1].target == "en"
    ctrl.shutdown()


@respx.mock
def test_no_redetect_when_target_fixed(store, qtbot):
    store.settings.enabled_services = ["google"]
    respx.get("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "x"}], "src": "zh-CN"}))
    ctrl = QueryController(store)
    started, finished = [], []
    ctrl.started.connect(lambda qid, req, sids, deferred: started.append(req))
    ctrl.finished.connect(lambda qid, sid, r: finished.append(r))
    ctrl.query("abc", target="ja")
    qtbot.waitUntil(lambda: bool(finished), timeout=5000)
    qtbot.wait(100)
    assert len(started) == 1
    ctrl.shutdown()


def test_cancelled_results_are_dropped(store, qtbot):
    store.settings.enabled_services = []
    ctrl = QueryController(store)
    assert ctrl.query("   ") == 0
    qid = ctrl.query("hello")
    assert qid == ctrl.current_id and ctrl.current_request.target == "zh-Hans"


def test_bad_proxy_reports_error_instead_of_hanging(store, qtbot):
    store.settings.enabled_services = ["google"]
    store.settings.proxy = "socks9://bad"
    ctrl = QueryController(store)
    failed = []
    ctrl.failed.connect(lambda qid, sid, msg: failed.append(msg))
    ctrl.query("hello")
    qtbot.waitUntil(lambda: bool(failed), timeout=5000)
    assert "代理" in failed[0] or "proxy" in failed[0].lower()
    ctrl.shutdown()


def test_proxy_without_scheme_is_accepted():
    from easydict_win.query import build_http_client, normalize_proxy
    assert normalize_proxy("127.0.0.1:7890") == "http://127.0.0.1:7890"
    assert normalize_proxy(" ") is None
    build_http_client("127.0.0.1:7890", 5).close()
    build_http_client("socks5://127.0.0.1:1080", 5).close()  # httpx[socks] installed


# ---- single-service retry, collapsed services, stale queued jobs -----------
def _count_jobs(monkeypatch, ctrl):
    started = []
    real_start = ctrl._start_job

    def spy(qid, service, req, job_cancel):
        started.append(service.id)
        return real_start(qid, service, req, job_cancel)
    monkeypatch.setattr(ctrl, "_start_job", spy)
    return started


def test_run_service_retries_only_one(store, qtbot, monkeypatch):
    store.settings.enabled_services = ["google", "deepl", "baidu"]  # deepl/baidu fail fast: not configured
    ctrl = QueryController(store)
    jobs = _count_jobs(monkeypatch, ctrl)
    failed = []
    ctrl.failed.connect(lambda qid, sid, msg: failed.append(sid))
    with respx.mock:
        respx.get("https://translate.googleapis.com/translate_a/single").mock(
            return_value=httpx.Response(200, json={"sentences": [{"trans": "x"}], "src": "en"}))
        qid = ctrl.query("hello")
        qtbot.waitUntil(lambda: {"deepl", "baidu"} <= set(failed), timeout=5000)
        assert sorted(jobs) == ["baidu", "deepl", "google"]
        assert not ctrl.run_service("deepl")          # already ran: no duplicate without force
        assert ctrl.run_service("deepl", force=True)  # retry button
        qtbot.waitUntil(lambda: failed.count("deepl") == 2, timeout=5000)
        assert jobs.count("deepl") == 2 and jobs.count("google") == 1 and jobs.count("baidu") == 1
        assert ctrl.current_id == qid
    ctrl.shutdown()


def test_collapsed_services_are_deferred(store, qtbot, monkeypatch):
    store.settings.enabled_services = ["deepl", "baidu"]
    store.settings.collapsed_services = ["baidu"]
    ctrl = QueryController(store)
    jobs = _count_jobs(monkeypatch, ctrl)
    events = []
    ctrl.started.connect(lambda qid, req, sids, deferred: events.append((sids, deferred)))
    ctrl.query("hello")
    assert events == [(["deepl", "baidu"], ["baidu"])]
    assert jobs == ["deepl"]
    assert ctrl.run_service("baidu")  # card expanded
    assert jobs == ["deepl", "baidu"]
    store.settings.skip_collapsed_services = False
    ctrl.query("again")
    assert events[-1] == (["deepl", "baidu"], [])
    ctrl.shutdown()


def test_new_query_drops_queued_jobs(store, qtbot, monkeypatch):
    import threading
    gate = threading.Event()
    ran = []
    store.settings.enabled_services = ["google"]
    ctrl = QueryController(store)
    ctrl.pool.set_max_threads(1)
    from easydict_win.services.google import GoogleService

    def slow_query(self, req, ctx):
        ran.append(req.text)
        gate.wait(5)
        from easydict_win.services import QueryResult
        return QueryResult("google", translation="ok")
    monkeypatch.setattr(GoogleService, "query", slow_query)
    ctrl.query("first")                 # occupies the only thread
    qtbot.waitUntil(lambda: ran == ["first"], timeout=3000)
    ctrl.query("second")                # queued behind it
    ctrl.query("third")                 # clears "second" from the queue
    gate.set()
    qtbot.waitUntil(lambda: "third" in ran, timeout=5000)
    ctrl.pool.wait_for_done(3000)
    assert ran == ["first", "third"]
    ctrl.shutdown()


# ---- worker pool (replaces QThreadPool/QRunnable, which crashed under GC on Windows)
def test_worker_pool_runs_clears_and_waits():
    import threading

    from easydict_win.query import WorkerPool
    pool = WorkerPool(1)
    gate, ran = threading.Event(), []

    class Job:
        def __init__(self, name, block=False):
            self.name, self.block = name, block

        def run(self):
            if self.block:
                gate.wait(5)
            ran.append(self.name)

    pool.start(Job("first", block=True))
    pool.start(Job("queued-1"))
    pool.start(Job("queued-2"))
    assert not pool.wait_for_done(50)          # still busy
    assert pool.clear() == 2                   # the two queued jobs are dropped
    gate.set()
    assert pool.wait_for_done(3000)
    assert ran == ["first"]


def test_many_queries_with_gc_pressure(store, qtbot):
    """Regression for a crash in the cyclic GC while query jobs ran (Windows)."""
    import gc
    store.settings.enabled_services = ["deepl", "baidu", "caiyun"]  # unconfigured: fail fast, no network
    ctrl = QueryController(store)
    failed = []
    ctrl.failed.connect(lambda qid, sid, msg: failed.append(qid))
    last = 0
    for i in range(40):
        last = ctrl.query(f"hello {i}")
        gc.collect()
        qtbot.wait(1)
    qtbot.waitUntil(lambda: failed.count(last) == 3, timeout=10000)
    for _ in range(5):
        gc.collect()
        qtbot.wait(5)
    assert ctrl.wait_for_done(5000)
    ctrl.shutdown()


def test_no_first_imports_on_worker_threads():
    """Fresh interpreter: every service kind must import its modules on the GUI thread."""
    import json
    import subprocess
    import sys
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.run([sys.executable, str(root / "tests" / "scripts" / "worker_imports.py")],
                          cwd=root, capture_output=True, text=True, timeout=120,
                          env={**__import__("os").environ, "PYTHONPATH": str(root)})
    assert proc.returncode == 0, proc.stderr[-2000:]
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    # real transports against a local server; deepl is unconfigured (fails before any HTTP)
    assert report["done"] == {"claude": "ok:ok", "custom_openai": "ok:你好", "deepl": "failed"}
    assert report["worker_imports"] == [], report["worker_imports"]
    # the HTTP transport (httpcore/certifi: the import that crashed) loads while constructing the controller
    assert report["httpcore_before"] is False and report["httpcore_after_controller"] is True


def test_invalid_proxy_url_reports_proxy_error(store, qtbot):
    store.settings.enabled_services = ["google"]
    store.settings.proxy = "http://127.0.0.1:abc"     # httpx.InvalidURL, not a ValueError
    ctrl = QueryController(store)                      # warm_up falls back to a plain client
    failed = []
    ctrl.failed.connect(lambda qid, sid, msg: failed.append(msg))
    ctrl.query("hello")
    qtbot.waitUntil(lambda: bool(failed), timeout=5000)
    assert failed[0].startswith("代理设置无效")
    ctrl.shutdown()


def test_worker_pool_reuses_idle_threads():
    import threading

    from easydict_win.query import WorkerPool
    pool = WorkerPool(32)

    class Quick:
        def run(self):
            pass

    for _ in range(20):
        pool.start(Quick())
        assert pool.wait_for_done(2000)
    assert pool.thread_count <= 2                 # was 20: one new thread per job

    gate = threading.Event()
    running = []

    class Blocking:
        def run(self):
            running.append(1)
            gate.wait(5)

    for _ in range(5):                            # concurrent jobs still get their own threads
        pool.start(Blocking())
    deadline = __import__("time").monotonic() + 3
    while len(running) < 5 and __import__("time").monotonic() < deadline:
        __import__("time").sleep(0.01)
    assert len(running) == 5
    gate.set()
    assert pool.wait_for_done(3000)


def test_cancel_drops_results_already_on_their_way(store, qtbot):
    """A result emitted just before cancel() must not re-trigger a re-detection query."""
    from easydict_win.services import QueryResult
    store.settings.enabled_services = []
    ctrl = QueryController(store)
    started = []
    ctrl.started.connect(lambda *a: started.append(1))
    qid = ctrl.query("abc")
    ctrl.cancel()                                 # e.g. the user cleared the window
    ctrl.finished.emit(qid, "google", QueryResult("google", translation="x", detected_source="zh-Hans"))
    assert len(started) == 1 and ctrl.current_id == 0
    assert not ctrl.run_service("google")
    ctrl.shutdown()


def test_bad_proxy_warns_once(store, qtbot, caplog):
    import logging
    store.settings.proxy = "socks9://bad"
    with caplog.at_level(logging.WARNING, logger="easydict_win.query"):
        ctrl = QueryController(store)
        for _ in range(5):
            ctrl.warm_up()
    assert sum("could not create the HTTP client" in r.message for r in caplog.records) == 1
    ctrl.shutdown()


@respx.mock
def test_custom_instances_are_queried_side_by_side(store, qtbot):
    s = store.settings
    s.service_order = ["custom_openai", "custom_openai:2", *s.service_order]
    s.enabled_services = ["custom_openai:2", "custom_openai"]
    s.service_options = {
        "custom_openai": {"base_url": "https://one.host/v1", "model": "m1"},
        "custom_openai:2": {"name": "Groq", "base_url": "https://two.host/v1", "model": "m2"},
    }
    for host, text in (("one", "first"), ("two", "second")):
        respx.post(f"https://{host}.host/v1/chat/completions").mock(return_value=httpx.Response(
            200, text='data: {"choices": [{"delta": {"content": "' + text + '"}}]}\n\ndata: [DONE]\n\n'))
    ctrl = QueryController(store)
    started, finished = [], {}
    ctrl.started.connect(lambda qid, req, sids, deferred: started.append(sids))
    ctrl.finished.connect(lambda qid, sid, r: finished.__setitem__(sid, r.translation))
    ctrl.query("How are you today?")
    qtbot.waitUntil(lambda: len(finished) == 2, timeout=5000)
    assert started == [["custom_openai", "custom_openai:2"]]
    assert finished == {"custom_openai": "first", "custom_openai:2": "second"}
    ctrl.shutdown()


@respx.mock
def test_redetect_incrementally_adds_newly_accepted_services(store, qtbot):
    """If a trusted detector corrects the source language with the same target and a
    previously skipped service (such as the English-only Youdao dictionary) now applies,
    the controller adds only that service without cancelling or re-querying Google."""
    store.settings.enabled_services = ["youdao_dict", "google"]
    g_route = respx.get("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "咖啡馆"}], "src": "en"}))
    y_route = respx.get("https://dict.youdao.com/jsonapi").mock(
        return_value=httpx.Response(200, json={"ec": {"word": [{"trs": [{"tr": [{"l": {"i": ["n. 咖啡馆"]}}]}]}]}}))
    ctrl = QueryController(store)
    started, updated, finished = [], [], {}
    ctrl.started.connect(lambda qid, req, sids, deferred: started.append((req.detected, sids)))
    ctrl.services_updated.connect(lambda qid, req, sids, added, deferred: updated.append((req.detected, sids, added)))
    ctrl.finished.connect(lambda qid, sid, r: finished.__setitem__(sid, r))
    # "no problem man" is guessed Spanish offline -> youdao_dict skips es; Google corrects to en -> same target zh-Hans
    ctrl.query("no problem man")
    qtbot.waitUntil(lambda: "youdao_dict" in finished and "google" in finished, timeout=5000)
    assert started == [("es", ["google"])]
    assert updated == [("en", ["youdao_dict", "google"], ["youdao_dict"])]
    assert g_route.call_count == 1 and y_route.call_count == 1
    assert ctrl.redispatched is False
    ctrl.shutdown()


def test_cancel_service_stops_single_inflight_job_and_allows_rerun(store, qtbot):
    import threading

    from easydict_win.services import QueryContext, QueryResult

    class SlowService:
        id = "google"
        kind = "translate"

        def __init__(self, settings):
            self.settings = settings

        @classmethod
        def preload(cls):
            pass

        def accepts(self, req):
            return True

        def run(self, req, ctx: QueryContext):
            started_ev.set()
            while not ctx.cancelled:
                ctx.check()
                release_ev.wait(0.02)
            return QueryResult("google", translation="done")

    started_ev = threading.Event()
    release_ev = threading.Event()
    store.settings.enabled_services = ["google"]
    ctrl = QueryController(store)
    from easydict_win import query as query_mod
    orig_sc = query_mod.service_class
    query_mod.service_class = lambda sid: SlowService if sid == "google" else orig_sc(sid)
    try:
        finished = []
        ctrl.finished.connect(lambda qid, sid, r: finished.append(sid))
        ctrl.query("hello")
        assert started_ev.wait(2)
        assert ctrl.cancel_service("google") is True
        assert ctrl.cancel_service("google") is False
        release_ev.set()
        qtbot.wait(50)
        assert finished == []
        # After cancelling, the service can be run again on expand
        assert ctrl.run_service("google") is True
    finally:
        query_mod.service_class = orig_sc
        ctrl.shutdown()


def test_worker_pool_reclaims_idle_threads():
    import threading
    import time

    from easydict_win.query import WorkerPool
    pool = WorkerPool(max_threads=4, idle_timeout=0.05, min_threads=1)
    gate = threading.Event()
    ready = threading.Barrier(4)

    class _Task:
        def run(self) -> None:
            ready.wait(2)
            gate.wait(2)

    for _ in range(4):
        pool.start(_Task())
    gate.set()
    assert pool.wait_for_done(2000)
    assert pool.thread_count == 4
    deadline = time.monotonic() + 1.5
    while pool.thread_count > 1 and time.monotonic() < deadline:
        time.sleep(0.02)
    assert pool.thread_count == 1


@respx.mock
def test_result_cache_hits_repeat_query_and_respects_bypass_and_force(store, qtbot):
    store.settings.enabled_services = ["google"]
    route = respx.get("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "你好"}], "src": "en"}))
    ctrl = QueryController(store)
    results = []
    ctrl.finished.connect(lambda qid, sid, r: results.append((qid, sid, r.translation)))
    try:
        ctrl.query("hello")
        qtbot.waitUntil(lambda: len(results) == 1, timeout=5000)
        assert route.call_count == 1

        # Same query hits in-memory cache (0 extra HTTP requests)
        ctrl.query("hello")
        qtbot.waitUntil(lambda: len(results) == 2, timeout=5000)
        assert route.call_count == 1 and results[-1][2] == "你好"

        # bypass_cache=True (e.g. Ctrl+R requery) fetches fresh
        ctrl.query("hello", bypass_cache=True)
        qtbot.waitUntil(lambda: len(results) == 3, timeout=5000)
        assert route.call_count == 2

        # Single-card retry (force=True) also bypasses cache
        ctrl.run_service("google", force=True)
        qtbot.waitUntil(lambda: len(results) == 4, timeout=5000)
        assert route.call_count == 3
    finally:
        ctrl.shutdown()


def test_async_query_cancellation_aborts_slow_tcp_server_immediately(store, qtbot):
    """Real loopback TCP server that stalls before sending HTTP headers: cancel() must abort in < 0.5 s."""
    import socket
    import threading
    import time

    accepted = threading.Event()
    release = threading.Event()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    def serve() -> None:
        try:
            conn, _ = srv.accept()
            accepted.set()
            release.wait(10)
            conn.close()
        except OSError:
            pass

    t = threading.Thread(target=serve, daemon=True)
    t.start()

    store.settings.enabled_services = ["ollama"]
    store.settings.timeout = 20.0
    store.settings.set_service_option("ollama", "base_url", f"http://127.0.0.1:{port}/v1")
    ctrl = QueryController(store)
    try:
        ctrl.query("hello")
        assert accepted.wait(5), "async client never connected to local server"
        t0 = time.monotonic()
        ctrl.cancel()
        assert ctrl.wait_for_done(2000), "async task did not terminate after cancel()"
        elapsed = time.monotonic() - t0
        assert elapsed < 0.8, f"cancellation took too long: {elapsed:.2f}s"
    finally:
        release.set()
        srv.close()
        ctrl.shutdown()
        t.join(2)


@respx.mock
def test_redetect_target_flip_preserves_bypass_cache(store, qtbot):
    """Ctrl+R (bypass_cache=True) must stay bypassed after an auto target-flipping redetect."""
    from easydict_win.services import QueryRequest, QueryResult
    store.settings.enabled_services = ["google"]
    # First call: offline detects "en" -> target "zh-Hans", Google reports src="zh-CN" -> flips target to "en".
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        tl = request.url.params.get("tl")
        calls.append(tl)
        if tl == "zh-Hans" or tl == "zh-CN":
            return httpx.Response(200, json={"sentences": [{"trans": "hello"}], "src": "zh-CN"})
        return httpx.Response(200, json={"sentences": [{"trans": f"fresh-{len(calls)}"}], "src": "zh-CN"})

    respx.get("https://translate.googleapis.com/translate_a/single").mock(side_effect=handler)
    ctrl = QueryController(store)
    results = []
    ctrl.finished.connect(lambda qid, sid, r: results.append((qid, sid, r.translation)))
    try:
        # Seed cache for ("google", "hello", "zh-Hans", "en") with a stale cached value.
        key = ctrl._cache_key("google", QueryRequest("hello", "auto", "en", "zh-Hans"))
        ctrl._cache.put(key, QueryResult("google", translation="stale-cached"))

        ctrl.query("hello", bypass_cache=True)
        qtbot.waitUntil(lambda: any(t.startswith("fresh-") for _, _, t in results), timeout=5000)
        assert not any(t == "stale-cached" for _, _, t in results), results
    finally:
        ctrl.shutdown()


def test_http_client_follows_the_system_proxy(store, monkeypatch):
    """Autostart runs before the user's proxy program: the client must not keep the first state."""
    from easydict_win import net
    proxies: dict[str, str] = {}
    monkeypatch.setattr(net, "getproxies", lambda: dict(proxies))
    ctrl = QueryController(store)
    try:
        first = ctrl.async_http()
        assert ctrl.async_http() is first
        proxies["https"] = "http://127.0.0.1:7890"                  # switched on
        second = ctrl.async_http()
        assert second is not first and ctrl.async_http() is second
        store.settings.proxy = "127.0.0.1:1080"                     # explicit: the system's is irrelevant
        explicit = ctrl.async_http()
        proxies.clear()
        assert ctrl.async_http() is explicit
    finally:
        ctrl.shutdown()


def test_incomplete_answers_are_not_cached(store, qtbot):
    store.settings.enabled_services = ["openai"]
    store.settings.set_service_option("openai", "api_key", "k")
    calls = []

    def answer(request):
        calls.append(1)
        reason = "length" if len(calls) == 1 else "stop"
        chunk = {"choices": [{"delta": {"content": f"answer {len(calls)}"}, "finish_reason": reason}]}
        return httpx.Response(200, text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")

    ctrl = QueryController(store)
    ctrl.transport = httpx.MockTransport(answer)
    results = []
    ctrl.finished.connect(lambda qid, sid, r: results.append((r.translation, bool(r.incomplete))))
    try:
        for n in range(1, 4):
            ctrl.query("How are you today?")
            qtbot.waitUntil(lambda n=n: len(results) == n, timeout=5000)
    finally:
        ctrl.shutdown()
    assert results == [("answer 1", True), ("answer 2", False), ("answer 2", False)] and len(calls) == 2


def test_deepl_does_not_turn_traditional_chinese_into_simplified(store, qtbot):
    """With zh-Hans/zh-Hant as the language pair, "ZH" used to flip the target to the source's script."""
    store.settings.enabled_services = ["deepl"]
    store.settings.first_language, store.settings.second_language = "zh-Hans", "zh-Hant"
    store.settings.set_service_option("deepl", "api_key", "k:fx")
    sent = []

    def answer(request):
        sent.append(json.loads(request.content)["target_lang"])
        return httpx.Response(200, json={"translations": [{"text": "译文", "detected_source_language": "ZH"}]})

    ctrl = QueryController(store)
    ctrl.transport = httpx.MockTransport(answer)
    results = []
    ctrl.finished.connect(lambda qid, sid, r: results.append(r.detected_source))
    try:
        ctrl.query("這個問題應該怎麼解決呢？")
        qtbot.waitUntil(lambda: bool(results), timeout=5000)
        ctrl.query("这个问题应该怎么解决呢？")
        qtbot.waitUntil(lambda: len(results) == 2, timeout=5000)
        qtbot.wait(50)
    finally:
        ctrl.shutdown()
    assert sent == ["ZH-HANS", "ZH-HANT"] and results == ["zh-Hant", "zh-Hans"]
