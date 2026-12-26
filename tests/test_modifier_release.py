"""Regression tests for modifier key resolution, stuck-key fallback, and cleanup paths."""
from __future__ import annotations

import asyncio
import logging

import pytest

from remote.core import InputCoordinator, OpRegistry, Router
from remote.modules.keyboard import keys as kb_keys
from remote.modules.keyboard import module as kb_module
from remote.modules.keyboard import win32 as kb_win32


class RecordingKeyboardBackend:
    def __init__(self, *, fail_on_release: bool = False, stuck: list[str] | None = None) -> None:
        self.events: list[tuple[str, str]] = []
        self.fail_on_release = fail_on_release
        self._stuck = list(stuck or [])
        self.release_all_calls = 0

    def press(self, name: str) -> None:
        self.events.append(("press", name))

    def release(self, name: str) -> None:
        self.events.append(("release", name))
        if self.fail_on_release:
            raise RuntimeError(f"release failed for {name}")

    def tap(self, name: str) -> None:
        self.events.append(("tap", name))

    def press_resolved(self, key) -> None:
        self.events.append(("press_resolved", getattr(key, "name", str(key))))

    def release_resolved(self, key) -> None:
        name = getattr(key, "name", str(key))
        self.events.append(("release_resolved", name))
        if self.fail_on_release:
            raise RuntimeError(f"release_resolved failed for {name}")

    def type_text(self, text: str, interval: float = 0.0) -> int:
        self.events.append(("type", text))
        return len(text)

    def stuck_modifiers(self) -> list[str]:
        return list(self._stuck)

    def release_all_modifiers(self) -> None:
        self.release_all_calls += 1
        self.events.append(("release_all_modifiers", ""))
        self._stuck.clear()


class RecordingMouseBackend:
    def __init__(self) -> None:
        self.ups: list[str] = []

    def up(self, button: str) -> None:
        self.ups.append(button)


class FakeClipboard:
    def __init__(self) -> None:
        self.text = ""

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


def _make_router(kb: RecordingKeyboardBackend):
    reg = OpRegistry()
    coord = InputCoordinator()
    cb = FakeClipboard()
    coord.bind(RecordingMouseBackend(), kb)
    kb_module.register_keyboard_ops(reg, kb, cb, coord)
    return Router(reg), coord


def test_modifiers_resolve_to_explicit_left_keys_while_keeping_protocol_names():
    for proto_name, expected_attr in (
        ("alt", "alt_l"),
        ("ctrl", "ctrl_l"),
        ("shift", "shift_l"),
        ("cmd", "cmd_l"),
    ):
        assert kb_keys.canonical_name(proto_name) == proto_name
        resolved = kb_keys.resolve_key(proto_name)
        # pynput on Windows aliases shift_l->shift and cmd_l->cmd, so compare
        # against the enum member itself rather than its canonical .name.
        assert resolved == getattr(kb_keys.Key, expected_attr)


def test_chord_op_cancelled_mid_hold_releases_keys_and_clears_coordinator():
    async def run() -> None:
        kb = RecordingKeyboardBackend()
        router, coord = _make_router(kb)

        task = asyncio.create_task(
            router.dispatch("keyboard.chord", {"keys": ["alt", "tab"], "hold_ms": 5000}, session_id="s1")
        )
        await asyncio.sleep(0.02)
        assert coord.pressed("s1")["keys"] == ["alt", "tab"]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert coord.pressed("s1")["keys"] == []
        rel_events = [e for e in kb.events if e[0] == "release_resolved"]
        assert [e[1] for e in rel_events] == ["tab", "alt_l"]

    asyncio.run(run())


def test_chord_op_triggers_release_all_modifiers_when_release_fails(caplog):
    async def run() -> None:
        kb = RecordingKeyboardBackend(fail_on_release=True)
        router, coord = _make_router(kb)

        with caplog.at_level(logging.WARNING, logger="kuuki.agent.keyboard"):
            await router.dispatch("keyboard.chord", {"keys": ["alt", "t"], "hold_ms": 1}, session_id="s1")

        assert kb.release_all_calls == 1
        assert coord.pressed("s1")["keys"] == []
        assert any("chord release" in r.message for r in caplog.records)

    asyncio.run(run())


def test_chord_op_triggers_release_all_modifiers_when_os_reports_stuck_modifier():
    async def run() -> None:
        kb = RecordingKeyboardBackend(stuck=["alt"])
        router, coord = _make_router(kb)

        await router.dispatch("keyboard.chord", {"keys": ["alt", "t"], "hold_ms": 1}, session_id="s1")

        assert kb.release_all_calls == 1
        assert coord.pressed("s1")["keys"] == []

    asyncio.run(run())


def test_hold_op_cancelled_and_stuck_triggers_fallback():
    async def run() -> None:
        kb = RecordingKeyboardBackend(stuck=["alt"])
        router, coord = _make_router(kb)

        task = asyncio.create_task(
            router.dispatch("keyboard.hold", {"key": "alt", "ms": 5000}, session_id="s1")
        )
        await asyncio.sleep(0.02)
        assert coord.pressed("s1")["keys"] == ["alt"]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert kb.release_all_calls == 1
        assert coord.pressed("s1")["keys"] == []

    asyncio.run(run())


def test_paste_op_cancelled_mid_hold_releases_ctrl_and_v(monkeypatch):
    monkeypatch.setattr(kb_module, "CLIPBOARD_SETTLE_S", 0.0)
    monkeypatch.setattr(kb_module, "PASTE_MODIFIER_GAP_S", 0.0)
    monkeypatch.setattr(kb_module, "PASTE_HOLD_S", 5.0)

    async def run() -> None:
        kb = RecordingKeyboardBackend()
        router, coord = _make_router(kb)

        task = asyncio.create_task(
            router.dispatch("keyboard.paste", {"text": "你好"}, session_id="s1")
        )
        await asyncio.sleep(0.05)
        assert coord.pressed("s1")["keys"] == ["ctrl", "v"]
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        assert coord.pressed("s1")["keys"] == []
        rel_events = [e[1] for e in kb.events if e[0] == "release_resolved"]
        assert rel_events == ["v", "ctrl_l"]

    asyncio.run(run())


def test_coordinator_release_session_and_release_all():
    async def run() -> None:
        coord = InputCoordinator()
        mouse = RecordingMouseBackend()
        kb = RecordingKeyboardBackend()
        coord.bind(mouse, kb)

        coord.note_key_down("s1", "alt")
        coord.note_key_down("s2", "ctrl")
        coord.note_mouse_down("s1", "left")

        # s1 disconnects while s2 still holds ctrl -> should NOT sweep all OS modifiers yet.
        res1 = await coord.release_session("s1")
        assert res1 == {"mouse": ["left"], "keys": ["alt"]}
        assert kb.release_all_calls == 0

        # s2 disconnects -> no remaining sessions hold keys -> sweep OS modifiers.
        res2 = await coord.release_session("s2")
        assert res2 == {"mouse": [], "keys": ["ctrl"]}
        assert kb.release_all_calls == 1

        # release_all unconditionally releases left/middle/right mouse buttons and OS modifiers.
        mouse.ups.clear()
        coord.note_key_down("s3", "shift")
        res_all = await coord.release_all()
        assert res_all["mouse"] == ["left", "middle", "right"]
        assert res_all["keys"] == ["shift"]
        assert mouse.ups == ["left", "middle", "right"]
        assert kb.release_all_calls == 2
        assert coord.pressed("s3") == {"mouse": [], "keys": []}

    asyncio.run(run())


def test_release_session_does_not_release_shared_hardware_state():
    async def run() -> None:
        coord = InputCoordinator()
        mouse = RecordingMouseBackend()
        kb = RecordingKeyboardBackend()
        coord.bind(mouse, kb)
        coord.note_key_down("s1", "alt")
        coord.note_key_down("s2", "alt")
        coord.note_mouse_down("s1", "left")
        coord.note_mouse_down("s2", "left")

        r1 = await coord.release_session("s1")
        assert r1 == {"mouse": [], "keys": []}
        assert mouse.ups == []
        assert ("release", "alt") not in kb.events
        assert kb.release_all_calls == 0
        assert coord.pressed("s2") == {"mouse": ["left"], "keys": ["alt"]}

        r2 = await coord.release_session("s2")
        assert r2 == {"mouse": ["left"], "keys": ["alt"]}
        assert mouse.ups == ["left"]
        assert ("release", "alt") in kb.events
        assert kb.release_all_calls == 1

    asyncio.run(run())


def test_win32_backend_startup_releases_modifiers_and_reports_stuck(monkeypatch):
    released_keys: list[str] = []
    keybd_ups: list[int] = []

    class FakeController:
        def release(self, key) -> None:
            released_keys.append(key)

        def press(self, key) -> None:
            pass

        def type(self, text: str) -> None:
            pass

    class FakeUser32:
        def __init__(self) -> None:
            self.down_vks = {0x12, 0xA4}

        def GetAsyncKeyState(self, vk: int) -> int:
            return 0x8000 if vk in self.down_vks else 0

        def keybd_event(self, vk: int, scan: int, flags: int, extra: int) -> None:
            if flags & kb_win32._KEYEVENTF_KEYUP:
                keybd_ups.append(vk)
                self.down_vks.discard(vk)

    monkeypatch.setattr(kb_win32, "Controller", FakeController)
    backend = kb_win32.PynputKeyboardBackend()
    assert kb_win32.Key.alt_l in released_keys
    assert kb_win32.Key.ctrl_l in released_keys
    assert kb_win32.Key.shift_l in released_keys
    assert kb_win32.Key.cmd_l in released_keys

    # Inject fake user32 to verify GetAsyncKeyState detection and Win32 KEYUP cleanup.
    backend._user32 = FakeUser32()
    assert set(backend.stuck_modifiers()) == {"alt", "alt_l"}
    backend.release_all_modifiers()
    assert 0x12 in keybd_ups and 0xA4 in keybd_ups
    assert backend.stuck_modifiers() == []
