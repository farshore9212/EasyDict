"""Run queries through the *real* HTTP stacks in a fresh interpreter and print, as JSON,
every module imported for the first time on a query worker thread.

With PySide loaded, such imports go through shiboken's import hook and raced with the
garbage collector on the GUI thread (access violation on Windows), so the app must do
them on the GUI thread first (QueryController.warm_up, BaseService.preload/prepare).

No mocks: a local HTTP server answers the Anthropic Messages API (Claude, httpx2 stack)
and an OpenAI-compatible endpoint (httpx stack), so real transports and sockets are used.
"""

import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["EASYDICT_CONFIG_DIR"] = tempfile.mkdtemp()

from PySide6.QtWidgets import QApplication  # noqa: E402

from easydict_win.config import ConfigStore  # noqa: E402
from easydict_win.query import QueryController  # noqa: E402

CLAUDE_SSE = (
    'event: content_block_delta\n'
    'data: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"ok"}}\n\n'
    'event: message_stop\n'
    'data: {"type":"message_stop"}\n\n'
)
OPENAI_SSE = "".join(f"data: {json.dumps({'choices': [{'delta': {'content': t}}]})}\n\n" for t in ("你", "好"))
OPENAI_SSE += "data: [DONE]\n\n"


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        self.rfile.read(int(self.headers.get("content-length") or 0))
        body = (CLAUDE_SSE if self.path.startswith("/v1/messages") else OPENAI_SSE).encode()
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, name="test-server", daemon=True).start()
base = f"http://127.0.0.1:{server.server_address[1]}"

app = QApplication([])
worker_imports: list[str] = []


def hook(event, args):
    if event == "import" and threading.current_thread().name.startswith("query-"):
        worker_imports.append(args[0])


# httpx loads its transport (httpcore, certifi) lazily; the controller must do that on this thread.
httpcore_before = "httpcore" in sys.modules

store = ConfigStore()
s = store.settings
s.enabled_services = ["claude", "custom_openai", "deepl"]
s.set_service_option("claude", "api_key", "sk-test")
s.set_service_option("claude", "base_url", base)
s.set_service_option("custom_openai", "base_url", base + "/v1")
s.set_service_option("custom_openai", "model", "test-model")
sys.addaudithook(hook)
ctrl = QueryController(store)
httpcore_after_controller = "httpcore" in sys.modules

done: dict[str, str] = {}
ctrl.finished.connect(lambda qid, sid, r: done.__setitem__(sid, "ok:" + r.copy_text()))
ctrl.failed.connect(lambda qid, sid, m: done.__setitem__(sid, "failed"))
ctrl.query("hello world, how are you")
deadline = time.monotonic() + 30
while len(done) < 3 and time.monotonic() < deadline:
    app.processEvents()
    time.sleep(0.01)
ctrl.shutdown()
server.shutdown()

print(json.dumps({"done": done, "worker_imports": worker_imports,
                  "httpcore_before": httpcore_before, "httpcore_after_controller": httpcore_after_controller}))
