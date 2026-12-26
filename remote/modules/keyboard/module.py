"""keyboard.* ops: key taps, chords, hold, typing, and clipboard paste."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from remote.core import InputCoordinator, KuukiError, OpRegistry, OpSpec, Param

from .keys import MODIFIER_NAMES, canonical_name, parse_chord, resolve_key

log = logging.getLogger("kuuki.agent.keyboard")

# Pasting is not "write clipboard + Ctrl+V" back-to-back: Windows delivers
# WM_CLIPBOARDUPDATE asynchronously, and apps that cache clipboard text may
# still paste the OLD clipboard if Ctrl+V arrives immediately. Set, verify,
# settle, then hold Ctrl+V long enough for the target app to process it.
CLIPBOARD_READY_TIMEOUT_S = 0.6
CLIPBOARD_SETTLE_S = 0.18
PASTE_MODIFIER_GAP_S = 0.02
PASTE_HOLD_S = 0.05
PASTE_RESTORE_DELAY_S = 0.15


def _ensure_modifiers_clean(backend: Any, *, had_modifier: bool, release_failed: bool) -> None:
    """Fallback modifier cleanup when release failed or OS still reports a modifier down."""
    stuck: list[str] = []
    if had_modifier:
        checker = getattr(backend, "stuck_modifiers", None)
        if callable(checker):
            try:
                stuck = list(checker() or [])
            except Exception as exc:
                log.warning("stuck_modifiers check failed: %s", exc)
    if release_failed or stuck:
        log.warning(
            "triggering release_all_modifiers fallback (release_failed=%s, stuck=%s)",
            release_failed, stuck,
        )
        cleaner = getattr(backend, "release_all_modifiers", None)
        if callable(cleaner):
            try:
                cleaner()
            except Exception as exc:
                log.warning("release_all_modifiers fallback failed: %s", exc)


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
                try:
                    backend.release(name)
                finally:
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
        had_modifier = any(name in MODIFIER_NAMES for name in names)
        async with coordinator.locked():
            pressed: list[tuple[str, Any]] = []
            release_failed = False
            try:
                for name, key in zip(names, resolved):
                    backend.press_resolved(key)
                    pressed.append((name, key))
                    coordinator.note_key_down(session_id, name)
                await asyncio.sleep(max(0, hold_ms) / 1000.0)
            finally:
                for name, key in reversed(pressed):
                    try:
                        backend.release_resolved(key)
                    except Exception as exc:
                        release_failed = True
                        log.warning("chord release(%s) failed: %s", name, exc)
                    finally:
                        coordinator.note_key_up(session_id, name)
                if pressed:
                    _ensure_modifiers_clean(
                        backend, had_modifier=had_modifier, release_failed=release_failed,
                    )
        return {"keys": names, "hold_ms": hold_ms}

    async def hold_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        raw = args["key"]
        ms = int(args["ms"])
        try:
            name = canonical_name(raw)
            resolved = resolve_key(name)
        except ValueError as exc:
            raise KuukiError("bad_request", str(exc), details={"key": raw})
        had_modifier = name in MODIFIER_NAMES
        async with coordinator.locked():
            backend.press_resolved(resolved)
            coordinator.note_key_down(session_id, name)
            release_failed = False
            try:
                await asyncio.sleep(max(0, ms) / 1000.0)
            finally:
                try:
                    backend.release_resolved(resolved)
                except Exception as exc:
                    release_failed = True
                    log.warning("hold release(%s) failed: %s", name, exc)
                finally:
                    coordinator.note_key_up(session_id, name)
                _ensure_modifiers_clean(
                    backend, had_modifier=had_modifier, release_failed=release_failed,
                )
        return {"key": name, "ms": ms}

    async def _await_clipboard_text(text: str) -> None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CLIPBOARD_READY_TIMEOUT_S
        while True:
            try:
                current = await asyncio.to_thread(clipboard_backend.get_text)
            except Exception:
                current = None
            if current == text:
                break
            if loop.time() >= deadline:
                raise KuukiError("internal", "剪贴板写入后校验失败，已取消粘贴（避免粘贴旧内容）")
            await asyncio.sleep(0.02)
        await asyncio.sleep(CLIPBOARD_SETTLE_S)

    async def paste_op(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        text = args["text"]
        restore = bool(args.get("restore_clipboard", False))
        async with coordinator.locked():
            old = await asyncio.to_thread(clipboard_backend.get_text) if restore else None
            await asyncio.to_thread(clipboard_backend.set_text, text)
            await _await_clipboard_text(text)
            ctrl = resolve_key("ctrl")
            v = resolve_key("v")
            pressed: list[tuple[str, Any]] = []
            release_failed = False
            try:
                backend.press_resolved(ctrl)
                pressed.append(("ctrl", ctrl))
                coordinator.note_key_down(session_id, "ctrl")
                await asyncio.sleep(PASTE_MODIFIER_GAP_S)
                backend.press_resolved(v)
                pressed.append(("v", v))
                coordinator.note_key_down(session_id, "v")
                await asyncio.sleep(PASTE_HOLD_S)
            finally:
                for name, key in reversed(pressed):
                    try:
                        backend.release_resolved(key)
                    except Exception as exc:
                        release_failed = True
                        log.warning("paste release(%s) failed: %s", name, exc)
                    finally:
                        coordinator.note_key_up(session_id, name)
                if pressed:
                    _ensure_modifiers_clean(
                        backend, had_modifier=True, release_failed=release_failed,
                    )
            if restore:
                # Give the focused app time to read CF_UNICODETEXT after key-up.
                await asyncio.sleep(PASTE_RESTORE_DELAY_S)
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