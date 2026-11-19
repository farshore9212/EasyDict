"""Run one query per service kind in a fresh interpreter and print, as JSON, every
module that was imported for the *first time* on a non-main thread.

With PySide loaded, such imports go through shiboken's import hook and raced with
the garbage collector on the GUI thread (access violation on Windows), so the
app must do them on the GUI thread first (QueryController.warm_up / preload).
"""

import json
import os
import sys
import tempfile
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASYDICT_CONFIG_DIR"] = tempfile.mkdtemp()

from PySide6.QtWidgets import QApplication  # noqa: E402

from easydict_win.config import ConfigStore  # noqa: E402
from easydict_win.query import QueryController  # noqa: E402
from easydict_win.services.llm import ClaudeService  # noqa: E402

# httpx loads its transport (httpcore, certifi) lazily; the controller must do that on
# this thread. Checked before respx is imported, because respx loads httpcore itself.
httpcore_before = "httpcore" in sys.modules

app = QApplication([])
worker_imports: list[str] = []


def hook(event, args):
    if event == "import" and threading.current_thread() is not threading.main_thread():
        worker_imports.append(args[0])


store = ConfigStore()
sys.addaudithook(hook)
ctrl = QueryController(store)
httpcore_after_controller = "httpcore" in sys.modules

import httpx  # noqa: E402
import httpx2  # noqa: E402
import respx  # noqa: E402

s = store.settings
s.enabled_services = ["youdao_dict", "google", "claude", "deepl"]
s.set_service_option("claude", "api_key", "sk-test")
from easydict_win.services.llm import _PRELOAD_SSE  # noqa: E402

ClaudeService.transport = httpx2.MockTransport(lambda request: httpx2.Response(
    200, headers={"content-type": "text/event-stream"}, content=_PRELOAD_SSE.encode()))

done: set[str] = set()
with respx.mock:
    respx.get("https://dict.youdao.com/jsonapi").mock(return_value=httpx.Response(200, json={}))
    respx.get("https://translate.googleapis.com/translate_a/single").mock(
        return_value=httpx.Response(200, json={"sentences": [{"trans": "你好"}], "src": "en"}))
    ctrl.finished.connect(lambda qid, sid, r: done.add(f"{sid}:ok"))
    ctrl.failed.connect(lambda qid, sid, m: done.add(f"{sid}:failed"))
    ctrl.query("hello")
    import time
    deadline = time.monotonic() + 30
    while len(done) < 4 and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    ctrl.shutdown()

print(json.dumps({"done": sorted(done), "worker_imports": worker_imports,
                  "httpcore_before": httpcore_before, "httpcore_after_controller": httpcore_after_controller}))
