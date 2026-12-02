"""Windows plumbing for the desktop app: one copy at a time, a quit signal, DPAPI, start on sign-in and idle time."""

import ctypes
import hashlib
import sys
import time
import winreg
from ctypes import wintypes
from pathlib import Path

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_crypt = ctypes.WinDLL("crypt32", use_last_error=True)
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.OpenEventW.restype = wintypes.HANDLE
_k32.LocalFree.argtypes = [ctypes.c_void_p]
ERROR_ALREADY_EXISTS = 183
EVENT_MODIFY_STATE = 0x0002
INFINITE = 0xFFFFFFFF

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "WorkStation"
OLD_RUN_VALUES = ("Station @ Work",)  # before the rename (0.6.0)


def _name(kind: str, home: Path) -> str:
    # Per user (Local\) and per app folder, so a test copy with SAW_HOME doesn't collide with the real one.
    return f"Local\\StationAtWork-{kind}-{hashlib.sha1(str(home).lower().encode()).hexdigest()[:12]}"


_held = []


def claim_single_instance(home: Path) -> bool:
    """True if this is the only copy running on this app folder. The mutex is held until the process exits."""
    h = _k32.CreateMutexW(None, False, _name("app", home))
    _held.append(h)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def quit_event(home: Path) -> int:
    """An event another process can set (WorkStation.exe --quit, or an installer) to ask this one to stop."""
    h = _k32.CreateEventW(None, True, False, _name("quit", home))
    _held.append(h)
    return h


def wait(handle: int) -> None:
    _k32.WaitForSingleObject(handle, INFINITE)


def release() -> None:
    """Let go of the one-copy lock and the quit event, so a new copy (after Update now) can take them."""
    while _held:
        _k32.CloseHandle(_held.pop())


def signal_quit(home: Path) -> bool:
    h = _k32.OpenEventW(EVENT_MODIFY_STATE, False, _name("quit", home))
    if not h:
        return False
    _k32.SetEvent(h)
    _k32.CloseHandle(h)
    return True


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(fn, data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    # CRYPTPROTECT_UI_FORBIDDEN: never prompt.
    if not fn(ctypes.byref(inp), None, None, None, None, 0x1, ctypes.byref(out)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        _k32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(data: bytes) -> bytes:
    """Encrypt for the signed-in Windows user only (DPAPI)."""
    return _dpapi(lambda i, d, e, r, p, f, o: _crypt.CryptProtectData(i, d, e, r, p, f, o), data)


def unprotect(data: bytes) -> bytes:
    return _dpapi(lambda i, d, e, r, p, f, o: _crypt.CryptUnprotectData(i, d, e, r, p, f, o), data)


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float | None:
    """How long since the last keyboard or mouse input in this Windows session, or None if Windows won't say."""
    u32 = ctypes.WinDLL("user32", use_last_error=True)  # own prototypes, so pystray's aren't disturbed
    u32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LastInput)]
    u32.GetLastInputInfo.restype = wintypes.BOOL
    _k32.GetTickCount.restype = wintypes.DWORD
    info = _LastInput(ctypes.sizeof(_LastInput), 0)
    if not u32.GetLastInputInfo(ctypes.byref(info)):
        return None
    return ((_k32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000  # both wrap every 49.7 days


def copy_text(text: str) -> None:
    """Put text on the Windows clipboard."""
    u32 = ctypes.WinDLL("user32", use_last_error=True)  # own prototypes, so pystray's aren't disturbed
    u32.OpenClipboard.argtypes = [wintypes.HWND]
    u32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    u32.SetClipboardData.restype = ctypes.c_void_p
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    k32.GlobalAlloc.restype = ctypes.c_void_p
    k32.GlobalLock.argtypes = [ctypes.c_void_p]
    k32.GlobalLock.restype = ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    data = text.encode("utf-16-le") + b"\0\0"
    h = k32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE; the clipboard owns it once set
    ctypes.memmove(k32.GlobalLock(h), data, len(data))
    k32.GlobalUnlock(h)
    for _ in range(10):  # another app may have the clipboard open for a moment
        if u32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        u32.EmptyClipboard()
        u32.SetClipboardData(13, h)  # CF_UNICODETEXT
    finally:
        u32.CloseClipboard()


def launch_command() -> str:
    """How Windows should start this app at sign-in (in the background, no window)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return f'"{pythonw}" "{Path(__file__).with_name("launcher.py")}" --background'


def starts_on_sign_in() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, RUN_VALUE)[0] == launch_command()
    except OSError:
        return False


def set_start_on_sign_in(on: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, RUN_VALUE)
            except FileNotFoundError:
                pass


def rename_start_on_sign_in() -> bool:
    """Start at sign-in, if it was on under the old name, stays on under the new one (and points at this exe)."""
    found = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
            for old in OLD_RUN_VALUES:
                try:
                    winreg.QueryValueEx(k, old)
                except FileNotFoundError:
                    continue
                winreg.DeleteValue(k, old)
                found = True
    except OSError:
        return False
    if found:
        set_start_on_sign_in(True)
    return found


# Settings > Apps entries: the installer's (Inno Setup), or the one Install.cmd made (named StationAtWork before 0.6.0).
UNINSTALL_KEYS = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6E4C2A1B-5D7F-4B0E-9C3A-2F8D1E6B7A40}_is1",
                  r"Software\Microsoft\Windows\CurrentVersion\Uninstall\WorkStation",
                  r"Software\Microsoft\Windows\CurrentVersion\Uninstall\StationAtWork")


def set_installed_version(version: str, app: Path) -> None:
    """After Update now, Settings > Apps shows the new version, as it would after the installer: only the entry for this
    app folder (a test copy elsewhere leaves the real one alone)."""
    for key in UNINSTALL_KEYS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
                where = str(winreg.QueryValueEx(k, "InstallLocation")[0]).rstrip("\\/")
                if Path(where).resolve() != app.resolve():
                    continue
                winreg.SetValueEx(k, "DisplayVersion", 0, winreg.REG_SZ, version)
        except OSError:
            continue
