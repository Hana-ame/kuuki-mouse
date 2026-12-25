"""Build the new local controlled-end runtime object graph."""
from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any

from remote.core import InputCoordinator, OpRegistry, Router
from remote.modules import register_clipboard_ops, register_keyboard_ops, register_mouse_ops

from .system_ops import register_system_ops


@dataclass
class PadRuntime:
    registry: OpRegistry
    router: Router
    coordinator: InputCoordinator
    mouse_backend: Any
    keyboard_backend: Any
    clipboard_backend: Any
    modules: list[str]


def create_win32_backends() -> tuple[Any, Any, Any]:
    if not sys.platform.startswith("win"):
        raise RuntimeError("本机 pad 受控端只支持 Windows (需要 Win32 鼠标/键盘/剪贴板)")
    from remote.modules.clipboard.win32 import Win32ClipboardBackend
    from remote.modules.keyboard.win32 import PynputKeyboardBackend
    from remote.modules.mouse.win32 import PynputMouseBackend
    return PynputMouseBackend(), PynputKeyboardBackend(), Win32ClipboardBackend()


def build_runtime(
    *,
    mouse_backend: Any = None,
    keyboard_backend: Any = None,
    clipboard_backend: Any = None,
) -> PadRuntime:
    if mouse_backend is None or keyboard_backend is None or clipboard_backend is None:
        m, k, c = create_win32_backends()
        mouse_backend = mouse_backend if mouse_backend is not None else m
        keyboard_backend = keyboard_backend if keyboard_backend is not None else k
        clipboard_backend = clipboard_backend if clipboard_backend is not None else c

    coordinator = InputCoordinator()
    coordinator.bind(mouse_backend, keyboard_backend)
    registry = OpRegistry()
    modules = ["mouse", "keyboard", "clipboard"]
    register_system_ops(registry, modules)
    register_clipboard_ops(registry, clipboard_backend, coordinator)
    register_mouse_ops(registry, mouse_backend, coordinator)
    register_keyboard_ops(registry, keyboard_backend, clipboard_backend, coordinator)
    router = Router(registry)
    return PadRuntime(registry, router, coordinator, mouse_backend, keyboard_backend, clipboard_backend, modules)