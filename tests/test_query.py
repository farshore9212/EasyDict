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
    ctrl.started.connect(lambda qid, req, sids: started.append(req))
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
    ctrl.started.connect(lambda qid, req, sids: started.append(req))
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
