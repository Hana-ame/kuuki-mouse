"""keyboard.* ops: key taps, chords, hold, typing, and clipboard paste."""
from __future__ import annotations

import asyncio
from typing import Any

from remote.core import InputCoordinator, KuukiError, OpRegistry, OpSpec, Param

from .keys import canonical_name, parse_chord, resolve_key


def register_keyboard_ops(
    registry: OpRegistry,
    backend: Any,
    clipboard_backend: Any,
    coordinator: InputCoordinator,
) -> None:
    async def key_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        raw = args["key"]
        action = args.get("action", "tap")
        try:
            name = canonical_name(raw)
            resolve_key(name)
        except ValueError as exc:
            raise KuukiError("bad_request", str(exc), details={"key": raw})
        async with coordinator.locked():
            if action == "press":
                backend.press(name)
                coordinator.note_key_down(session_id, name)
            elif action == "release":
                backend.release(name)
                coordinator.note_key_up(session_id, name)
            else:
                backend.tap(name)
        return {"key": name, "action": action}

    async def type_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        text = args["text"]
        interval = max(0.0, float(args.get("interval_ms", 0)) / 1000.0)
        chars = 0
        async with coordinator.locked():
            for ch in text:
                typed = backend.type_text(ch, interval=0.0)
                chars += int(typed) if isinstance(typed, int) else (0 if ch == "\r" else 1)
                if interval > 0:
                    await asyncio.sleep(interval)
        return {"chars": chars}

    async def chord_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        try:
            names = parse_chord(args["keys"])
            resolved = [resolve_key(name) for name in names]
        except ValueError as exc:
            raise KuukiError("bad_request", str(exc), details={"keys": args["keys"]})
        hold_ms = int(args.get("hold_ms", 50))
        async with coordinator.locked():
            pressed: list[str] = []
            try:
                for name, key in zip(names, resolved):
                    backend.press_resolved(key)
                    pressed.append(name)
                    coordinator.note_key_down(session_id, name)
                await asyncio.sleep(max(0, hold_ms) / 1000.0)
            finally:
                for name, key in zip(reversed(pressed), reversed(resolved[: len(pressed)])):
                    try:
                        backend.release_resolved(key)
                        coordinator.note_key_up(session_id, name)
                    except Exception:
                        pass
        return {"keys": names, "hold_ms": hold_ms}

    async def hold_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        raw = args["key"]
        ms = int(args["ms"])
        try:
            name = canonical_name(raw)
            resolved = resolve_key(name)
        except ValueError as exc:
            raise KuukiError("bad_request", str(exc), details={"key": raw})
        async with coordinator.locked():
            backend.press_resolved(resolved)
            coordinator.note_key_down(session_id, name)
            try:
                await asyncio.sleep(max(0, ms) / 1000.0)
            finally:
                try:
                    backend.release_resolved(resolved)
                    coordinator.note_key_up(session_id, name)
                except Exception:
                    pass
        return {"key": name, "ms": ms}

    async def paste_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        text = args["text"]
        restore = bool(args.get("restore_clipboard", False))
        async with coordinator.locked():
            old = await asyncio.to_thread(clipboard_backend.get_text) if restore else None
            await asyncio.to_thread(clipboard_backend.set_text, text)
            ctrl = resolve_key("ctrl")
            v = resolve_key("v")
            try:
                backend.press_resolved(ctrl)
                backend.press_resolved(v)
            finally:
                try:
                    backend.release_resolved(v)
                    backend.release_resolved(ctrl)
                except Exception:
                    pass
            if restore:
                # Give the focused app a moment to read CF_UNICODETEXT before restoring.
                await asyncio.sleep(0.08)
                if old is not None:
                    await asyncio.to_thread(clipboard_backend.set_text, old)
        return {"pasted": len(text), "method": "clipboard", "restored": restore}

    async def check_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        out = []
        for raw in args["keys"]:
            try:
                resolve_key(raw)
                out.append({"key": raw, "supported": True})
            except ValueError as exc:
                out.append({"key": raw, "supported": False, "reason": str(exc)})
        return {"keys": out}

    registry.register(OpSpec("keyboard.key", key_op, "单键操作", "Tap, press, or release a key",
                             {"key": Param("string", required=True, max_len=32),
                              "action": Param("string", default="tap", choices=("tap", "press", "release"))}))
    registry.register(OpSpec("keyboard.type", type_op, "文本输入", "Type short text char by char",
                             {"text": Param("string", required=True, max_len=4000),
                              "interval_ms": Param("number", default=0, min=0, max=1000)}))
    registry.register(OpSpec("keyboard.chord", chord_op, "组合键", "Press keys in order, release reversed",
                             {"keys": Param("any", required=True),
                              "hold_ms": Param("integer", default=50, min=0, max=5000)}))
    registry.register(OpSpec("keyboard.hold", hold_op, "单键长按", "Hold a key for ms then release",
                             {"key": Param("string", required=True, max_len=32),
                              "ms": Param("integer", required=True, min=1, max=10000)}))
    registry.register(OpSpec("keyboard.paste", paste_op, "剪贴板粘贴输入",
                             "Write clipboard then send Ctrl+V (compound op)",
                             {"text": Param("string", required=True, max_len=100000),
                              "restore_clipboard": Param("boolean", default=False)}))
    registry.register(OpSpec("keyboard.check", check_op, "键位能力预检", "Check whether key names are supported",
                             {"keys": Param("array", required=True, max_len=64)}))