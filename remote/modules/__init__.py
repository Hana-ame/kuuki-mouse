"""Independent primitive modules (mouse / keyboard / clipboard) for the local pad."""
from .clipboard import register_clipboard_ops
from .keyboard import register_keyboard_ops
from .mouse import register_mouse_ops

__all__ = ["register_mouse_ops", "register_keyboard_ops", "register_clipboard_ops"]