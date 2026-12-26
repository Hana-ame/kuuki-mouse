"""Central key-name parser shared by keyboard ops and capability checks."""
from __future__ import annotations

from pynput.keyboard import Key

SPECIAL_NAMES: dict[str, str] = {
    "backspace": "backspace", "bksp": "backspace",
    "enter": "enter", "return": "enter",
    "tab": "tab", "space": "space", "spacebar": "space", " ": "space",
    "esc": "esc", "escape": "esc",
    "delete": "delete", "del": "delete",
    "insert": "insert", "ins": "insert",
    "home": "home", "end": "end",
    "page_up": "page_up", "pageup": "page_up", "pgup": "page_up",
    "page_down": "page_down", "pagedown": "page_down", "pgdn": "page_down",
    "up": "up", "down": "down", "left": "left", "right": "right",
    "shift": "shift", "ctrl": "ctrl", "control": "ctrl",
    "alt": "alt", "cmd": "cmd", "win": "cmd", "super": "cmd", "command": "cmd", "meta": "cmd",
    "caps_lock": "caps_lock", "capslock": "caps_lock",
    "menu": "menu", "print_screen": "print_screen", "prtsc": "print_screen",
    "pause": "pause",
    **{f"f{i}": f"f{i}" for i in range(1, 25)},
}

# Convenience aliases accepted only in chord lists.
_MOD_ALIASES = {"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift", "cmd": "cmd", "win": "cmd"}

# Resolve generic modifier names to explicit left-side Win32 virtual keys so
# press/release pairs stay consistent with VK_LMENU / VK_LCONTROL / VK_LSHIFT / VK_LWIN.
_MODIFIER_KEY_ATTRS: dict[str, str] = {
    "alt": "alt_l",
    "ctrl": "ctrl_l",
    "shift": "shift_l",
    "cmd": "cmd_l",
}
MODIFIER_NAMES: frozenset[str] = frozenset(_MODIFIER_KEY_ATTRS)


def canonical_name(raw: str) -> str:
    if not isinstance(raw, str) or raw == "":
        raise ValueError("key must be a non-empty string")
    low = raw.strip().lower()
    if low in _MOD_ALIASES:
        return _MOD_ALIASES[low]
    if low in SPECIAL_NAMES:
        return SPECIAL_NAMES[low]
    if len(raw) == 1 and raw.isprintable():
        return raw
    raise ValueError(f"unsupported key: {raw!r}")


def resolve_key(raw: str):
    """Return a pynput Key / single-char string; raise ValueError on unknown names."""
    name = canonical_name(raw)
    if name in _MODIFIER_KEY_ATTRS:
        return getattr(Key, _MODIFIER_KEY_ATTRS[name], getattr(Key, name))
    if name in ("backspace", "enter", "tab", "space", "esc", "delete", "insert", "home", "end",
                "page_up", "page_down", "up", "down", "left", "right", "shift", "ctrl", "alt",
                "cmd", "caps_lock", "menu", "print_screen", "pause") or (
            name.startswith("f") and name[1:].isdigit() and 1 <= int(name[1:]) <= 24):
        return getattr(Key, name)
    if len(name) == 1 and name.isprintable():
        return name
    raise ValueError(f"unsupported key: {raw!r}")


def parse_chord(raw: object) -> list[str]:
    """Normalize a chord given as 'ctrl+shift+t' or ['ctrl', 'shift', 't']."""
    if isinstance(raw, str):
        if len(raw) > 256:
            raise ValueError("chord string is too long")
        parts = [p.strip() for p in raw.split("+")]
    elif isinstance(raw, list):
        if len(raw) > 8:
            raise ValueError("chord has too many keys (max 8)")
        if not all(isinstance(p, str) for p in raw):
            raise ValueError("chord keys must be strings")
        parts = [p.strip() for p in raw]
    else:
        raise ValueError("keys must be a string or an array of strings")
    parts = [p for p in parts if p]
    if not parts:
        raise ValueError("chord must contain at least one key")
    if len(parts) > 8:
        raise ValueError("chord has too many keys (max 8)")
    return [canonical_name(p) for p in parts]