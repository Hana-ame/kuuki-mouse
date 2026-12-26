"""Win32 keyboard backend using pynput with Win32 modifier safety cleanup."""
from __future__ import annotations

import ctypes
import logging
import sys
import time

from pynput.keyboard import Controller, Key

from .keys import resolve_key

log = logging.getLogger("kuuki.agent.keyboard")

_KEYEVENTF_KEYUP = 0x0002
_WIN32_MODIFIER_VKS: tuple[tuple[str, int], ...] = (
    ("alt_l", 0xA4),    # VK_LMENU
    ("alt_r", 0xA5),    # VK_RMENU
    ("alt", 0x12),      # VK_MENU
    ("ctrl_l", 0xA2),   # VK_LCONTROL
    ("ctrl_r", 0xA3),   # VK_RCONTROL
    ("ctrl", 0x11),     # VK_CONTROL
    ("shift_l", 0xA0),  # VK_LSHIFT
    ("shift_r", 0xA1),  # VK_RSHIFT
    ("shift", 0x10),    # VK_SHIFT
    ("cmd_l", 0x5B),    # VK_LWIN
    ("cmd_r", 0x5C),    # VK_RWIN
)
_PYNPUT_MODIFIER_ATTRS: tuple[str, ...] = (
    "alt_l", "alt_r", "alt",
    "ctrl_l", "ctrl_r", "ctrl",
    "shift_l", "shift_r", "shift",
    "cmd_l", "cmd_r", "cmd",
)


class PynputKeyboardBackend:
    def __init__(self) -> None:
        self._kb = Controller()
        self._user32 = (
            ctypes.WinDLL("user32", use_last_error=True)
            if sys.platform.startswith("win")
            else None
        )
        # Clear any synthetic modifier left down by a prior crashed session.
        self.release_all_modifiers()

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

    def stuck_modifiers(self) -> list[str]:
        """Return Win32 modifier names currently reported down by GetAsyncKeyState."""
        if self._user32 is None:
            return []
        stuck: list[str] = []
        for name, vk in _WIN32_MODIFIER_VKS:
            try:
                if self._user32.GetAsyncKeyState(vk) & 0x8000:
                    stuck.append(name)
            except Exception as exc:
                log.warning("GetAsyncKeyState(%s=0x%02X) failed: %s", name, vk, exc)
        return stuck

    def release_all_modifiers(self) -> list[str]:
        """Force-release all modifier keys via pynput and Win32 keybd_event KEYUP."""
        released: list[str] = []
        seen: set[object] = set()
        for attr in _PYNPUT_MODIFIER_ATTRS:
            key = getattr(Key, attr, None)
            if key is None or key in seen:
                continue
            seen.add(key)
            try:
                self._kb.release(key)
                released.append(attr)
            except Exception as exc:
                log.warning("pynput modifier release(%s) failed: %s", attr, exc)

        if self._user32 is not None:
            for name, vk in _WIN32_MODIFIER_VKS:
                try:
                    self._user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)
                except Exception as exc:
                    log.warning("keybd_event KEYUP(%s=0x%02X) failed: %s", name, vk, exc)
            remaining = self.stuck_modifiers()
            if remaining:
                log.warning("modifiers still reported down after cleanup: %s", remaining)
        return released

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