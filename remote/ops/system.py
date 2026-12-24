"""系统类 op: 连通性 (``ping``)、能力清单 (``info``)、角标通知 (``notify``)、
老空气鼠标协议透传 (``kuuki``)。

每个 handler 的签名统一为 ``(service, args) -> dict``; 注册由
``remote/ops/__init__.py`` 的 ``OpSpec`` 目录声明, 由 ``remote/op_registry.py``
绑定到 ``RemoteService`` 实例上 (见 ``remote/service.py``)。
"""

from __future__ import annotations

import os
import platform
import sys
import time
from typing import Any, Dict

from ..errors import RemoteError
from ..params import as_float, as_str
from ..version import VERSION

#: 服务启动时间, 用于 uptime (模块随受控端 service 导入时开始计时)
_STARTED_AT = time.time()


def ping(service: Any, args: dict) -> dict:
    return {
        "pong": True,
        "ts": time.time(),
        "uptime_s": round(time.time() - _STARTED_AT, 3),
        "version": VERSION,
    }


def info(service: Any, args: dict) -> dict:
    from ..input import clipboard_tool

    info = {
        "version": VERSION,
        "os": platform.system(),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "hostname": platform.node(),
        "user": os.environ.get("USER") or os.environ.get("USERNAME") or "",
        "cwd": os.getcwd(),
        "display": os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY") or "",
        "clipboard_tool": (clipboard_tool() or (None, None))[0],
        "token_required": bool(service.token),
        "uptime_s": round(time.time() - _STARTED_AT, 3),
        "capabilities": sorted(service.handlers) + sorted(service.aliases),
    }
    try:
        info["cursor"] = dict(zip(("x", "y"), service.controller.position()))
    except Exception as exc:
        info["cursor_error"] = f"{exc.__class__.__name__}: {exc}"
    return info


def notify(service: Any, args: dict) -> dict:
    """在被控端屏幕角落弹一个无焦点角标 (只通知, 不等确认, 不阻塞)。

    用自绘窗口而不是 Windows 系统弹窗 —— 系统弹窗会抢前台焦点, 把控制端
    正要输入的内容带到别处。角标不抢焦点, 位置可选四个角, 多个通知纵向堆叠。
    """
    from ..toast import notify as show_toast, notify_supported

    if not notify_supported():
        raise RemoteError("unsupported", "角标通知需要被控端有 tkinter 图形环境")
    message = as_str(args.get("message", args.get("text")), "message", "")
    if not message:
        raise RemoteError("bad_request", "缺少参数 message")
    detail = as_str(args.get("detail"), "detail", "")
    seconds = as_float(args.get("seconds"), "seconds", 6.0)
    corner = as_str(args.get("corner"), "corner", "br")
    if corner not in ("br", "tr", "tl", "bl"):
        raise RemoteError("bad_request", "corner 必须是 br / tr / tl / bl 之一")
    shown = show_toast(message, detail, seconds, corner)
    return {"shown": shown, "corner": corner, "seconds": seconds}


def kuuki(service: Any, args: dict) -> dict:
    """把一条消息交给 ``app.handle_message`` (空气鼠标的姿态/鼠标/文本路由)。

    ``app`` 模块级会创建 ``App()`` (含 Mahony 姿态解算 + pynput 控制器),
    所以这里**延迟导入** —— 只用远程控制功能时不加载它。
    """
    message = args.get("message")
    if message is None:
        message = {k: v for k, v in args.items() if k not in ("op", "args")}
    if not isinstance(message, dict):
        raise RemoteError("bad_request", "kuuki 透传需要 message 是 JSON 对象")

    try:  # pragma: no cover - 取决于启动方式
        from app import handle_message
    except ImportError:  # pragma: no cover
        import pathlib

        # remote/ops/system.py -> remote/ops -> remote -> 仓库根
        root = str(pathlib.Path(__file__).resolve().parent.parent.parent)
        if root not in sys.path:
            sys.path.insert(0, root)
        from app import handle_message

    handled = bool(handle_message(message))
    return {"handled": handled, "message": message}


#: 本模块声明的 op: (handler, aliases)
OPS = (
    ("ping", ping, ()),
    ("info", info, ()),
    ("kuuki", kuuki, ("sensor",)),
    ("notify", notify, ("popup",)),
)