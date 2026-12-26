"""mouse.* ops: relative movement, clicks, buttons, wheel."""
from __future__ import annotations

import asyncio
from typing import Any

from remote.core import InputCoordinator, KuukiError, OpRegistry, OpSpec, Param

_BUTTONS = ("left", "right", "middle")
CLICK_HOLD_SECONDS = 0.03


def register_mouse_ops(registry: OpRegistry, backend: Any, coordinator: InputCoordinator) -> None:
    async def move_rel(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        async with coordinator.locked():
            backend.move_rel(float(args["dx"]), float(args["dy"]))
            pos = backend.position()
        return {"moved": {"dx": args["dx"], "dy": args["dy"]}, "position": pos}

    async def position(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        async with coordinator.locked():
            return backend.position()

    async def click(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        button = args.get("button", "left")
        count = max(1, int(args.get("count", 1)))
        async with coordinator.locked():
            for _ in range(count):
                backend.down(button)
                coordinator.note_mouse_down(session_id, button)
                try:
                    # A visible press window; release is guaranteed in finally so
                    # a dropped connection / cancellation cannot leave the wheel
                    # button (middle) stuck down on Windows.
                    await asyncio.sleep(CLICK_HOLD_SECONDS)
                finally:
                    try:
                        backend.up(button)
                    finally:
                        coordinator.note_mouse_up(session_id, button)
        return {"button": button, "count": count}

    async def down(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        button = args["button"]
        async with coordinator.locked():
            backend.down(button)
            coordinator.note_mouse_down(session_id, button)
        return {"button": button, "down": True}

    async def up(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        button = args["button"]
        async with coordinator.locked():
            backend.up(button)
            coordinator.note_mouse_up(session_id, button)
        return {"button": button, "down": False}

    async def scroll(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        dx = int(args.get("dx", 0))
        dy = int(args.get("dy", 0))
        async with coordinator.locked():
            backend.scroll(dx, dy)
        return {"dx": dx, "dy": dy}

    button_param = Param("string", required=True, choices=_BUTTONS)
    registry.register(OpSpec("mouse.move_rel", move_rel, "鼠标相对移动", "Touchpad relative move",
                             {"dx": Param("number", required=True, min=-10000, max=10000),
                              "dy": Param("number", required=True, min=-10000, max=10000)}))
    registry.register(OpSpec("mouse.position", position, "鼠标位置", "Current cursor position"))
    registry.register(OpSpec("mouse.click", click, "鼠标点击", "Click a mouse button",
                             {"button": Param("string", default="left", choices=_BUTTONS),
                              "count": Param("integer", default=1, min=1, max=5)}))
    registry.register(OpSpec("mouse.down", down, "按下鼠标键", "Press and hold a mouse button",
                             {"button": button_param}))
    registry.register(OpSpec("mouse.up", up, "松开鼠标键", "Release a mouse button",
                             {"button": button_param}))
    registry.register(OpSpec("mouse.scroll", scroll, "滚轮滚动", "Vertical/horizontal wheel steps",
                             {"dx": Param("integer", default=0, min=-1000, max=1000),
                              "dy": Param("integer", default=0, min=-1000, max=1000)}))