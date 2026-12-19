"""Single-instance local IPC (QLocalServer / QLocalSocket)."""

from __future__ import annotations

import getpass
import hashlib
import os
from collections.abc import Callable
from pathlib import Path

from PySide6.QtNetwork import QLocalServer, QLocalSocket


def server_name() -> str:
    """Named pipes are machine-wide on Windows: include the user (and a hash of
    EASYDICT_CONFIG_DIR when overridden) so concurrent users or isolated test configs
    each talk to their own instance."""
    try:
        user = getpass.getuser()
    except Exception:  # pragma: no cover - no user name available
        user = "user"
    safe = "".join(c if c.isalnum() else "_" for c in user)[:40]
    override = os.environ.get("EASYDICT_CONFIG_DIR")
    if override:
        digest = hashlib.sha256(str(Path(override).resolve()).encode("utf-8")).hexdigest()[:8]
        return f"EasydictWin-SingleInstance-{safe}-{digest}"
    return f"EasydictWin-SingleInstance-{safe}"


_default_server_name = server_name


def send_to_running_instance(message: str, server_name: str | None = None) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(server_name or _default_server_name())
    if not sock.waitForConnected(300):
        return False
    sock.write(message.encode("utf-8"))
    sock.flush()
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    if sock.state() != QLocalSocket.LocalSocketState.UnconnectedState:
        sock.waitForDisconnected(1000)
    return True


def accept_messages(server: QLocalServer, handle: Callable[[str], None]) -> None:
    """Read each pending connection's message (one per connection, complete on disconnect)."""
    while (sock := server.nextPendingConnection()) is not None:
        read_message(sock, handle)


def read_message(sock: QLocalSocket, handle: Callable[[str], None]) -> None:
    chunks: list[bytes] = []
    done = False

    def read() -> None:
        chunks.append(bytes(sock.readAll().data()))

    def finished() -> None:
        nonlocal done
        if done:
            return
        done = True
        read()
        data = b"".join(chunks).decode("utf-8", "replace")
        sock.deleteLater()
        if data:
            handle(data)

    sock.readyRead.connect(read)
    sock.disconnected.connect(finished)
    # The client writes and disconnects right away: both may have happened already,
    # and then no signal would ever arrive for this socket.
    if sock.state() == QLocalSocket.LocalSocketState.UnconnectedState:
        finished()
    elif sock.bytesAvailable():
        read()
