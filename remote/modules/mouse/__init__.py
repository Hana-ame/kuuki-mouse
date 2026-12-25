"""Mouse module public exports."""
from .base import MouseBackend
from .module import register_mouse_ops

__all__ = ["MouseBackend", "register_mouse_ops", "PynputMouseBackend"]


def __getattr__(name: str):
    # Lazy import keeps the cross-platform core free from pynput at import time.
    if name == "PynputMouseBackend":
        from .win32 import PynputMouseBackend
        return PynputMouseBackend
    raise AttributeError(name)