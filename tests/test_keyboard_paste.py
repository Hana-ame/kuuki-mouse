"""Regression tests for keyboard.paste clipboard race (old clipboard must never be pasted)."""
from __future__ import annotations

import asyncio
import time

import pytest

from remote.app.bootstrap import build_runtime
from remote.core import KuukiError


class FakeMouse:
    def move_rel(self, dx, dy): pass
    def move_to(self, x, y): pass
    def click(self, button="left", count=1): pass
    def down(self, button="left"): pass
    def up(self, button="left"): pass
    def scroll(self, dx=0, dy=0): pass
    def position(self): return {"x": 0, "y": 0}
    def screen_size(self): return {"width": 1920, "height": 1080}


class TimedKeyboard:
    def __init__(self):
        self.events = []

    def _name(self, key):
        return getattr(key, "name", str(key))

    def press_resolved(self, key):
        self.events.append(("press", time.monotonic(), self._name(key)))

    def release_resolved(self, key):
        self.events.append(("release", time.monotonic(), self._name(key)))

    def tap(self, key): pass
    def press(self, key): pass
    def release(self, key): pass
    def tap_resolved(self, key): pass
    def type_text(self, text, interval=0.0): return len(text)


class TimedClipboard:
    def __init__(self, text="old-clipboard"):
        self.text = text
        self.events = []
        self.stale_reads = 0

    def get_text(self):
        self.events.append(("get", time.monotonic(), self.text))
        if self.stale_reads > 0:
            self.stale_reads -= 1
            # Simulate an app/backend that briefly still sees the old clipboard.
            return "old-clipboard"
        return self.text

    def set_text(self, text):
        self.text = str(text)
        self.events.append(("set", time.monotonic(), self.text))
        return True

    def clear(self):
        self.text = ""
        return True


class StuckClipboard(TimedClipboard):
    def get_text(self):
        self.events.append(("get", time.monotonic(), self.text))
        return "stale-forever"


def run(coro):
    return asyncio.run(coro)


def test_paste_verifies_and_settles_clipboard_before_ctrl_v():
    async def go():
        kb = TimedKeyboard()
        clip = TimedClipboard("old-clipboard")
        clip.stale_reads = 2  # first verification reads are stale; loop must wait for new text
        rt = build_runtime(mouse_backend=FakeMouse(), keyboard_backend=kb, clipboard_backend=clip)
        out = await rt.router.dispatch("keyboard.paste", {"text": "你好，世界😀"}, session_id="s1")
        assert out == {"pasted": 6, "method": "clipboard", "restored": False}
        assert clip.text == "你好，世界😀"
        assert kb.events, "Ctrl+V must have been sent"
        names = [name for _, _, name in kb.events]
        assert names == ["ctrl_l", "v", "v", "ctrl_l"]
        assert [kind for kind, _, _ in kb.events] == ["press", "press", "release", "release"]
        first_press = kb.events[0][1]
        set_time = next(t for kind, t, _ in clip.events if kind == "set")
        new_reads = [e for e in clip.events if e[0] == "get" and e[2] == "你好，世界😀"]
        assert new_reads, "paste must verify clipboard readback equals new text"
        assert first_press > new_reads[-1][1], "Ctrl+V must happen after successful readback"
        assert first_press - set_time >= 0.15, "must leave settle window after writing clipboard"
        press_v = kb.events[1][1]
        release_v = kb.events[2][1]
        assert release_v - press_v >= 0.04, "V key must be held long enough to be processed"

    run(go())


def test_paste_aborts_instead_of_pasting_when_clipboard_verification_fails():
    async def go():
        kb = TimedKeyboard()
        clip = StuckClipboard("old-clipboard")
        rt = build_runtime(mouse_backend=FakeMouse(), keyboard_backend=kb, clipboard_backend=clip)
        with pytest.raises(KuukiError) as exc:
            await rt.router.dispatch("keyboard.paste", {"text": "new-text"}, session_id="s1")
        assert exc.value.code == "internal"
        assert "避免粘贴旧内容" in exc.value.message
        assert kb.events == [], "must not send Ctrl+V with stale clipboard"

    run(go())


def test_paste_restore_clipboard_restores_old_after_paste():
    async def go():
        kb = TimedKeyboard()
        clip = TimedClipboard("old-clipboard")
        rt = build_runtime(mouse_backend=FakeMouse(), keyboard_backend=kb, clipboard_backend=clip)
        out = await rt.router.dispatch("keyboard.paste", {"text": "new-text", "restore_clipboard": True}, session_id="s1")
        assert out == {"pasted": 8, "method": "clipboard", "restored": True}
        assert clip.text == "old-clipboard"
        sets = [e for e in clip.events if e[0] == "set"]
        assert [s[2] for s in sets] == ["new-text", "old-clipboard"]
        assert sets[-1][1] - kb.events[-1][1] >= 0.12

    run(go())