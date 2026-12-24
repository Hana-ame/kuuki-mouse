"""受控端各 op 共用的参数解析助手。

为什么单独一层
--------------
``0`` 是合法值 (``--interval 0`` / ``--hold 0`` / ``--monitor 0``), 而
``if value:`` 会把它吞掉; 跨 JSON / protobuf 两道序列化之后 bool 还可能变成
字符串 ``"false"``。把「怎么从 args 里取一个整数 / 浮点 / 字符串 / bool」收在
一处, 各域 op 模块与服务层用的是同一套语义, 才不会出现"这条传输把 0 当没给,
那条传输保留 0"的静默偏差 (踩过的坑见 ``docs/knowledge/protocol-zero-is-valid-value.md``)。

域名函数用无下划线的公开名 (``as_int`` 等); ``remote.service`` 里仍以旧名
``_as_int`` / ``_click_plan`` 再导出, 兼容既有 import 与测试。
"""

from __future__ import annotations

from typing import Any, List, Optional

from .errors import RemoteError

__all__ = [
    "as_int",
    "as_float",
    "as_str",
    "as_bool",
    "click_plan",
    "parse_points",
]


def as_int(value: Any, name: str, default: Optional[int] = None) -> int:
    if value is None:
        if default is None:
            raise RemoteError("bad_request", f"缺少参数 {name}")
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise RemoteError("bad_request", f"参数 {name} 必须是整数, 收到 {value!r}")


def as_float(value: Any, name: str, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise RemoteError("bad_request", f"参数 {name} 必须是数字, 收到 {value!r}")


def as_str(value: Any, name: str, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def as_bool(value: Any, default: bool = False) -> bool:
    """把 ``True`` / ``1`` / ``"true"`` / ``"no"`` 这类写法归一成 bool。

    不能只写 ``bool(args.get("x"))``: 那样 ``"false"`` 也会被判成 True。跨了
    JSON / protobuf 两道序列化之后 bool 变字符串是很常见的事 (PeerJS 只走 JSON,
    手写调试也常常给 ``--restore false``), 所以显式认一遍再报错。
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("true", "1", "yes", "y", "on"):
        return True
    if text in ("false", "0", "no", "n", "off", ""):
        return False
    raise RemoteError("bad_request", f"参数应是 true/false, 收到 {value!r}")


def click_plan(args: dict) -> dict:
    """解析出"这一下怎么点" —— ``mouse.click`` 与 ``screen.click_text`` 共用。

    两处各写一份默认值的话, "改了默认 hold 只改了一边"这种偏差根本进不了比对
    (两条传输一起错, 看上去是一致的)。而且 ``click_text`` 在 ``dry_run`` 时也要
    把这些值**回显** —— 回显的与真点的必须是同一份解析结果。
    """
    return {
        "button": as_str(args.get("button"), "button", "left"),
        "clicks": as_int(args.get("clicks", args.get("count")), "clicks", 1),
        "interval": as_float(args.get("interval"), "interval", 0.05),
        # hold 默认 60ms: 瞬时 down/up 会被某些前端框架当成无效点击 (实测见
        # input.click 的注释, 与 remote/win 那个瞬时连击是同一个坑)
        "hold": as_float(args.get("hold"), "hold", 0.06),
        "move_duration": as_float(args.get("move_duration"), "move_duration", 0.0),
    }


def parse_points(value: Any) -> List[List[int]]:
    """把路径点归一成 ``[[x, y], ...]``。

    包内共享: 服务端要解析请求里的 points, gRPC 客户端也要把同样的写法填进
    protobuf, 两边用同一份实现才不会出现"WS 认得、gRPC 不认得"的偏差。

    接受两种写法 (手写调试时后者省事):
    - ``[[100, 200], [300, 400]]`` / ``[{"x":100,"y":200}, ...]``
    - ``"100,200;300,400"``
    """
    if isinstance(value, str):
        text = value.replace(" ", "")
        if not text:
            return []
        raw: list = []
        for chunk in text.split(";"):
            if not chunk:
                continue
            parts = chunk.split(",")
            if len(parts) != 2:
                raise RemoteError(
                    "bad_request", f"路径点格式应为 x,y;x,y, 收到 {chunk!r}"
                )
            raw.append(parts)
        value = raw
    if not isinstance(value, (list, tuple)):
        raise RemoteError("bad_request", f"points 必须是列表, 收到 {type(value).__name__}")
    out: List[List[int]] = []
    for item in value:
        if isinstance(item, dict):
            px, py = item.get("x"), item.get("y")
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            px, py = item
        else:
            raise RemoteError("bad_request", f"每个路径点应为 [x, y], 收到 {item!r}")
        try:
            out.append([int(px), int(py)])
        except (TypeError, ValueError):
            raise RemoteError("bad_request", f"路径点坐标必须是整数, 收到 {item!r}")
    return out