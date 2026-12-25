"""Win32 keyboard backend using pynput."""
from __future__ import annotations

import time

from pynput.keyboard import Controller

from .keys import resolve_key


class PynputKeyboardBackend:
    def __init__(self) -> None:
        self._kb = Controller()

    def tap(self, key: str) -> None:
        self._kb.tap(resolve_key(key))

    def press(self, key: str) -> None:
        self._kb.press(resolve_key(key))

    def release(self, key: str) -> None:
        self._kb.release(resolve_key(key))

    def tap_resolved(self, resolved) -> None:
        self._kb.tap(resolved)

    def press_resolved(self, resolved) -> None:
        self._kb.press(resolved)

    def release_resolved(self, resolved) -> None:
        self._kb.release(resolved)

    def type_text(self, text: str, interval: float = 0.0) -> int:
        count = 0
        for ch in text:
            if ch == "\n":
                self._kb.tap(resolve_key("enter"))
            elif ch == "\t":
                self._kb.tap(resolve_key("tab"))
            elif ch == "\r":
                continue
            else:
                self._kb.type(ch)
            count += 1
            if interval > 0:
                time.sleep(interval)
        # Exclude skipped '\r' from the reported count to keep chars == typed.
        return len(text.replace("\r", ""))