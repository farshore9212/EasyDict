"""Protect secrets (API keys) at rest with the Windows Data Protection API.

``CryptProtectData`` encrypts with a key derived from the user's Windows login, so the
config file is useless to other users of the machine and when copied elsewhere. Values are
stored as ``dpapi:<base64>``. On other platforms this module is a no-op (plaintext).
"""

from __future__ import annotations

import base64
import binascii
import ctypes
import logging
import sys
from typing import Any

log = logging.getLogger(__name__)

PREFIX = "dpapi:"
CRYPTPROTECT_UI_FORBIDDEN = 0x1
# Not a secret: only keeps other programs' blobs from being mistaken for ours.
_ENTROPY = b"Easydict for Windows config v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def _make_blob(data: bytes) -> tuple[_Blob, ctypes.Array[ctypes.c_char]]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))), buf  # keep ``buf`` alive


_functions: tuple[Any, Any, Any] | None = None


def _load() -> tuple[Any, Any, Any]:  # pragma: no cover - Windows only
    global _functions
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    if _functions is None:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        blob_p = ctypes.POINTER(_Blob)
        for fn in (crypt32.CryptProtectData, crypt32.CryptUnprotectData):
            fn.argtypes = [blob_p, ctypes.c_void_p, blob_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, blob_p]
            fn.restype = ctypes.c_int
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        _functions = (crypt32.CryptProtectData, crypt32.CryptUnprotectData, kernel32.LocalFree)
    return _functions


def available() -> bool:
    return sys.platform == "win32"


def _crypt(encrypt: bool, data: bytes) -> bytes | None:  # pragma: no cover - Windows only
    protect_fn, unprotect_fn, local_free = _load()
    blob_in, _keep = _make_blob(data)
    entropy, _keep_entropy = _make_blob(_ENTROPY)
    out = _Blob()
    fn = protect_fn if encrypt else unprotect_fn
    if not fn(ctypes.byref(blob_in), None, ctypes.byref(entropy), None, None, CRYPTPROTECT_UI_FORBIDDEN,
              ctypes.byref(out)):
        return None
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        local_free(ctypes.cast(out.pbData, ctypes.c_void_p))


def is_protected(value: object) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def protect(text: str) -> str:
    """Encrypt ``text`` for the current Windows user. Returns it unchanged when empty,
    already protected, not on Windows, or if the API fails (never loses the value)."""
    if not text or is_protected(text) or not available():
        return text
    try:
        blob = _crypt(True, text.encode("utf-8"))
    except Exception:  # pragma: no cover - broken crypt32?
        log.exception("CryptProtectData raised")
        blob = None
    if blob is None:  # pragma: no cover
        log.warning("could not encrypt a secret; it is stored as plain text")
        return text
    return PREFIX + base64.b64encode(blob).decode("ascii")


def unprotect(value: str) -> str | None:
    """Decrypt a ``dpapi:`` value. None when it cannot be decrypted: another user or
    machine, a damaged value, or not on Windows."""
    if not is_protected(value):
        return value
    if not available():
        return None
    try:
        raw = base64.b64decode(value[len(PREFIX):], validate=True)
        blob = _crypt(False, raw)
        return None if blob is None else blob.decode("utf-8")
    except (binascii.Error, ValueError, OSError):
        return None
