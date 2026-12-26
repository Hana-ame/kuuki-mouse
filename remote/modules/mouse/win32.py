"""Win32 mouse backend using pynput (kept out of core; imported only on Windows)."""
from __future__ import annotations

import time

from pynput.mouse import Button, Controller


class PynputMouseBackend:
    _BUTTONS = {"left": Button.left, "right": Button.right, "middle": Button.middle}

    def __init__(self) -> None:
        self._mouse = Controller()
        # Clear any synthetic button that a previous crashed session left down
        # (especially the middle/wheel button). Sending button-up is harmless.
        for button in (Button.left, Button.middle, Button.right):
            try:
                self._mouse.release(button)
            except Exception:
                pass

    @staticmethod
    def _button(name: str) -> Button:
        try:
            return PynputMouseBackend._BUTTONS[name]
        except KeyError:
            raise ValueError(f"unsupported mouse button: {name!r}")

    def position(self) -> dict[str, int]:
        x, y = self._mouse.position
        return {"x": int(x), "y": int(y)}

    def move_rel(self, dx: float, dy: float) -> None:
        x, y = self._mouse.position
        self._mouse.position = (int(round(x + dx)), int(round(y + dy)))

    def click(self, button: str, count: int = 1) -> None:
        b = self._button(button)
        for _ in range(max(1, int(count))):
            self._mouse.press(b)
            try:
                time.sleep(0.03)
            finally:
                self._mouse.release(b)

    def down(self, button: str) -> None:
        self._mouse.press(self._button(button))

    def up(self, button: str) -> None:
        self._mouse.release(self._button(button))

    def scroll(self, dx: int, dy: int) -> None:
        self._mouse.scroll(int(dx), int(dy))