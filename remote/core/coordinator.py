"""Global input coordinator: serializes hardware input and tracks pressed state."""
from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any


class InputCoordinator:
    """One lock for all hardware mutations, plus per-session pressed-state cleanup."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._mouse_backend: Any = None
        self._keyboard_backend: Any = None
        self._pressed_mouse: dict[str, set[str]] = defaultdict(set)
        self._pressed_keys: dict[str, set[str]] = defaultdict(set)

    def bind(self, mouse_backend: Any, keyboard_backend: Any) -> None:
        self._mouse_backend = mouse_backend
        self._keyboard_backend = keyboard_backend

    def locked(self) -> asyncio.Lock:
        """`async with coordinator.locked():` serializes a hardware operation."""
        return self._lock

    def note_mouse_down(self, session_id: str, button: str) -> None:
        self._pressed_mouse[session_id].add(button)

    def note_mouse_up(self, session_id: str, button: str) -> None:
        self._pressed_mouse[session_id].discard(button)

    def note_key_down(self, session_id: str, key: str) -> None:
        self._pressed_keys[session_id].add(key)

    def note_key_up(self, session_id: str, key: str) -> None:
        self._pressed_keys[session_id].discard(key)

    def pressed(self, session_id: str) -> dict[str, list[str]]:
        return {
            "mouse": sorted(self._pressed_mouse.get(session_id, set())),
            "keys": sorted(self._pressed_keys.get(session_id, set())),
        }

    async def release_session(self, session_id: str) -> dict[str, list[str]]:
        """Release every mouse button/key held by this session (disconnect safety)."""
        async with self._lock:
            buttons = sorted(self._pressed_mouse.pop(session_id, set()))
            keys = sorted(self._pressed_keys.pop(session_id, set()))
            for button in buttons:
                try:
                    if self._mouse_backend is not None:
                        self._mouse_backend.up(button)
                except Exception:
                    pass
            for key in reversed(keys):
                try:
                    if self._keyboard_backend is not None:
                        self._keyboard_backend.release(key)
                except Exception:
                    pass
            return {"mouse": buttons, "keys": keys}