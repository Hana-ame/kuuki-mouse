"""Regression tests: middle/wheel click must always release, even when cancelled."""
from __future__ import annotations

import asyncio

from remote.app.bootstrap import build_runtime


class FakeMouse:
    def __init__(self):
        self.calls = []

    def move_rel(self, dx, dy): pass
    def move_to(self, x, y): pass
    def click(self, button="left", count=1): self.calls.append(("click", button, count))
    def down(self, button="left"): self.calls.append(("down", button))
    def up(self, button="left"): self.calls.append(("up", button))
    def scroll(self, dx=0, dy=0): pass
    def position(self): return {"x": 0, "y": 0}
    def screen_size(self): return {"width": 1920, "height": 1080}


class FakeKeyboard:
    def tap(self, key): pass
    def press(self, key): pass
    def release(self, key): pass
    def tap_resolved(self, key): pass
    def press_resolved(self, key): pass
    def release_resolved(self, key): pass
    def type_text(self, text, interval=0.0): return len(text)


class FakeClipboard:
    def get_text(self): return ""
    def set_text(self, text): return True
    def clear(self): return True


def test_middle_click_presses_and_releases_every_click():
    async def go():
        mouse = FakeMouse()
        rt = build_runtime(mouse_backend=mouse, keyboard_backend=FakeKeyboard(), clipboard_backend=FakeClipboard())
        out = await rt.router.dispatch("mouse.click", {"button": "middle", "count": 2}, session_id="s1")
        assert out == {"button": "middle", "count": 2}
        assert mouse.calls == [
            ("down", "middle"), ("up", "middle"),
            ("down", "middle"), ("up", "middle"),
        ]
        assert rt.coordinator.pressed("s1") == {"mouse": [], "keys": []}

    asyncio.run(go())


def test_middle_click_releases_when_task_cancelled_mid_hold():
    async def go():
        mouse = FakeMouse()
        rt = build_runtime(mouse_backend=mouse, keyboard_backend=FakeKeyboard(), clipboard_backend=FakeClipboard())
        task = asyncio.create_task(
            rt.router.dispatch("mouse.click", {"button": "middle"}, session_id="s1")
        )
        await asyncio.sleep(0.005)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        assert mouse.calls == [("down", "middle"), ("up", "middle")]
        assert rt.coordinator.pressed("s1") == {"mouse": [], "keys": []}

    asyncio.run(go())


def test_session_release_still_releases_held_button():
    async def go():
        mouse = FakeMouse()
        rt = build_runtime(mouse_backend=mouse, keyboard_backend=FakeKeyboard(), clipboard_backend=FakeClipboard())
        await rt.router.dispatch("mouse.down", {"button": "middle"}, session_id="s1")
        released = await rt.coordinator.release_session("s1")
        assert released["mouse"] == ["middle"]
        assert mouse.calls == [("down", "middle"), ("up", "middle")]

    asyncio.run(go())