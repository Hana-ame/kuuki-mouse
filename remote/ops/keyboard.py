"""键盘类 op (``keyboard.*``): 文本 / 单键 / 组合键 / 长按 / 粘贴 / 预检。"""

from __future__ import annotations

from typing import Any

from ..errors import RemoteError
from ..params import as_float, as_str
from .system import kuuki


def type_text(service: Any, args: dict) -> dict:
    text = as_str(args.get("text", args.get("message")), "text", "")
    interval = as_float(args.get("interval"), "interval", 0.0)
    count = service.controller.type_text(text, interval)
    return {"chars": count}


def key(service: Any, args: dict) -> dict:
    key_name = as_str(args.get("key"), "key", "")
    if not key_name:
        raise RemoteError("bad_request", "缺少参数 key")
    # 兼容 kuuki 老协议: key == "calibrate" 时交给姿态校准
    if key_name.lower() in ("calibrate", "recenter") and args.get("route_calibrate", True):
        return kuuki(service, {"message": {"t": "calibrate"}})
    action = as_str(args.get("action"), "action", "tap")
    modifiers = args.get("modifiers") or []
    if isinstance(modifiers, str):
        modifiers = [m for m in modifiers.replace(" ", "").split("+") if m]
    return service.controller.key_action(key_name, action, modifiers)


def hotkey(service: Any, args: dict) -> dict:
    keys = args.get("keys") or args.get("combo") or args.get("key")
    if not keys:
        raise RemoteError("bad_request", "缺少参数 keys (例如 \"ctrl+shift+s\")")
    hold_ms = as_float(args.get("hold_ms", args.get("hold")), "hold_ms", 0.0)
    return service.controller.hotkey(keys, hold_ms)


def combo(service: Any, args: dict) -> dict:
    """组合键 + 按住时长。与 ``keyboard.hotkey`` 是同一个实现。

    分开只是因为语义: ``hotkey`` 是"敲一下这个组合", ``combo`` 是"按住这个组合
    一段时间" —— 后者在菜单快捷键、游戏按键这类需要持续按下的场景才生效。
    """
    keys = args.get("keys") or args.get("combo") or args.get("key")
    if not keys:
        raise RemoteError("bad_request", "缺少参数 keys (例如 \"ctrl+shift+s\")")
    hold_ms = as_float(args.get("hold_ms", args.get("hold")), "hold_ms", 0.0)
    result = service.controller.hotkey(keys, hold_ms)
    result["op"] = "keyboard.combo"
    return result


def hold(service: Any, args: dict) -> dict:
    """按住单个键 ``ms`` 毫秒再松开 (F2 重命名这类长按场景)。"""
    key_name = as_str(args.get("key"), "key", "")
    if not key_name:
        raise RemoteError("bad_request", "缺少参数 key")
    ms = as_float(args.get("ms", args.get("hold_ms", args.get("duration"))), "ms", 0.0)
    return service.controller.hold_key(key_name, ms)


def paste(service: Any, args: dict) -> dict:
    text = as_str(args.get("text", args.get("message")), "text", "")
    return service.controller.paste_text(text)


def check(service: Any, args: dict) -> dict:
    """查询键能不能发 (不实际按键)。给 agent 在动手前自检用。"""
    keys = args.get("keys")
    if keys is None:
        keys = [args.get("key")] if args.get("key") else []
    if isinstance(keys, str):
        keys = [keys]
    return service.controller.check_keys(keys)


#: 本模块声明的 op: (handler, aliases)
OPS = (
    ("keyboard.type", type_text, ("type", "text")),
    ("keyboard.key", key, ("key",)),
    ("keyboard.hotkey", hotkey, ("hotkey",)),
    ("keyboard.combo", combo, ("combo",)),
    ("keyboard.hold", hold, ("hold",)),
    ("keyboard.paste", paste, ("paste",)),
    ("keyboard.check", check, ("check", "keys")),
)