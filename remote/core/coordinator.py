"""Global input coordinator: serializes hardware input and tracks pressed state."""
from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

log = logging.getLogger("kuuki.agent.coordinator")
_ALL_MOUSE_BUTTONS = ("left", "middle", "right")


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

    def _release_all_modifiers_locked(self) -> None:
        cleaner = getattr(self._keyboard_backend, "release_all_modifiers", None)
        if callable(cleaner):
            try:
                cleaner()
            except Exception as exc:
                log.warning("release_all_modifiers failed: %s", exc)

    async def release_session(self, session_id: str) -> dict[str, list[str]]:
        """Release every mouse button/key held by this session (disconnect safety).

        Multi-controller safety: if another live session still holds the same
        hardware button/key, only drop this session's ownership instead of
        sending a physical key-up/button-up that would break the other user.
        """
        async with self._lock:
            owned_buttons = self._pressed_mouse.pop(session_id, set())
            owned_keys = self._pressed_keys.pop(session_id, set())
            held_by_others_mouse = set().union(*self._pressed_mouse.values()) if self._pressed_mouse else set()
            held_by_others_keys = set().union(*self._pressed_keys.values()) if self._pressed_keys else set()
            buttons = sorted(owned_buttons - held_by_others_mouse)
            keys = sorted(owned_keys - held_by_others_keys)
            for button in buttons:
                try:
                    if self._mouse_backend is not None:
                        self._mouse_backend.up(button)
                except Exception as exc:
                    log.warning("release_session mouse.up(%s) failed: %s", button, exc)
            for key in reversed(keys):
                try:
                    if self._keyboard_backend is not None:
                        self._keyboard_backend.release(key)
                except Exception as exc:
                    log.warning("release_session keyboard.release(%s) failed: %s", key, exc)
            # When no remaining session holds any keys, sweep OS-level modifiers
            # in case a UIPI/focus transition dropped an earlier key-up.
            if not any(self._pressed_keys.values()):
                self._release_all_modifiers_locked()
            return {"mouse": buttons, "keys": keys}

    async def release_all(self) -> dict[str, list[str]]:
        """Unconditionally release all mouse buttons, tracked keys, and OS modifiers."""
        async with self._lock:
            tracked_buttons: set[str] = set()
            for btns in self._pressed_mouse.values():
                tracked_buttons.update(btns)
            self._pressed_mouse.clear()

            tracked_keys: set[str] = set()
            for ks in self._pressed_keys.values():
                tracked_keys.update(ks)
            self._pressed_keys.clear()

            released_mouse: list[str] = []
            if self._mouse_backend is not None:
                for button in _ALL_MOUSE_BUTTONS:
                    try:
                        self._mouse_backend.up(button)
                        released_mouse.append(button)
                    except Exception as exc:
                        log.warning("release_all mouse.up(%s) failed: %s", button, exc)

            released_keys: list[str] = []
            if self._keyboard_backend is not None:
                for key in sorted(tracked_keys, reverse=True):
                    try:
                        self._keyboard_backend.release(key)
                        released_keys.append(key)
                    except Exception as exc:
                        log.warning("release_all keyboard.release(%s) failed: %s", key, exc)
                self._release_all_modifiers_locked()

            return {"mouse": released_mouse, "keys": released_keys}