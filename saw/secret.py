"""Secrets saved in the database: encrypted for the signed-in Windows user (DPAPI) on Windows, as given elsewhere.

On Windows (the desktop app) only this user on this machine can read them back. Elsewhere (tests, the demo) there's
no equivalent, so they're stored as given, as they are in .env; the database only listens on 127.0.0.1.
"""

import base64
import ctypes
import os

DPAPI, PLAIN = "dpapi:", "plain:"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(protect: bool, data: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN: never prompt.
    if not fn(ctypes.byref(inp), None, None, None, None, 0x1, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def encrypted() -> bool:
    return os.name == "nt"


def protect(text: str) -> str:
    if encrypted():
        return DPAPI + base64.b64encode(_dpapi(True, text.encode())).decode()
    return PLAIN + text


def unprotect(value: str) -> str:
    """Raises ValueError if it can't be read here (e.g. encrypted by another Windows user or machine)."""
    if value.startswith(PLAIN):
        return value[len(PLAIN):]
    if value.startswith(DPAPI):
        if not encrypted():
            raise ValueError("encrypted on Windows; can't be read here")
        try:
            return _dpapi(False, base64.b64decode(value[len(DPAPI):])).decode()
        except OSError as e:
            raise ValueError(f"can't be decrypted by this Windows user: {e}") from e
    raise ValueError("unknown format")
