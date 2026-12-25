"""Win32 clipboard backend (UTF-16 CF_UNICODETEXT via ctypes, no clip.exe)."""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes


class Win32ClipboardBackend:
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        u, k = self._user32, self._kernel32
        u.OpenClipboard.argtypes = (wintypes.HWND,)
        u.OpenClipboard.restype = wintypes.BOOL
        u.CloseClipboard.restype = wintypes.BOOL
        u.EmptyClipboard.restype = wintypes.BOOL
        u.GetClipboardData.argtypes = (wintypes.UINT,)
        u.GetClipboardData.restype = wintypes.HANDLE
        u.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
        u.SetClipboardData.restype = wintypes.HANDLE
        k.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
        k.GlobalAlloc.restype = wintypes.HANDLE
        k.GlobalFree.argtypes = (wintypes.HANDLE,)
        k.GlobalFree.restype = wintypes.HANDLE
        k.GlobalLock.argtypes = (wintypes.HANDLE,)
        k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalUnlock.argtypes = (wintypes.HANDLE,)
        k.GlobalUnlock.restype = wintypes.BOOL

    def _open(self, retries: int = 10, delay: float = 0.05) -> bool:
        for _ in range(max(1, retries)):
            if self._user32.OpenClipboard(None):
                return True
            time.sleep(delay)
        return False

    def get_text(self) -> str:
        if not self._open():
            raise RuntimeError("OpenClipboard failed while reading clipboard")
        try:
            handle = self._user32.GetClipboardData(self.CF_UNICODETEXT)
            if not handle:
                return ""
            ptr = self._kernel32.GlobalLock(handle)
            if not ptr:
                return ""
            try:
                return ctypes.wstring_at(ptr)
            finally:
                self._kernel32.GlobalUnlock(handle)
        finally:
            self._user32.CloseClipboard()

    def set_text(self, text: str) -> bool:
        encoded = str(text).encode("utf-16-le") + b"\x00\x00"
        if not self._open():
            raise RuntimeError("OpenClipboard failed while writing clipboard")
        try:
            handle = self._kernel32.GlobalAlloc(self.GMEM_MOVEABLE, len(encoded))
            if not handle:
                raise RuntimeError("GlobalAlloc failed for clipboard text")
            locked = self._kernel32.GlobalLock(handle)
            if not locked:
                self._kernel32.GlobalFree(handle)
                raise RuntimeError("GlobalLock failed for clipboard text")
            try:
                ctypes.memmove(locked, encoded, len(encoded))
            finally:
                self._kernel32.GlobalUnlock(handle)
            if not self._user32.EmptyClipboard():
                self._kernel32.GlobalFree(handle)
                raise RuntimeError("EmptyClipboard failed")
            if not self._user32.SetClipboardData(self.CF_UNICODETEXT, handle):
                self._kernel32.GlobalFree(handle)
                raise RuntimeError("SetClipboardData failed")
            # After SetClipboardData succeeds the system owns the handle; do not free it.
            return True
        finally:
            self._user32.CloseClipboard()

    def clear(self) -> bool:
        if not self._open():
            raise RuntimeError("OpenClipboard failed while clearing clipboard")
        try:
            if not self._user32.EmptyClipboard():
                raise RuntimeError("EmptyClipboard failed")
            return True
        finally:
            self._user32.CloseClipboard()