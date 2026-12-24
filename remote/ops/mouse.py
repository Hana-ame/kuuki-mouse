"""鼠标类 op (``mouse.*``): 定位 / 移动 / 按键 / 滚动 / 拖拽。"""

from __future__ import annotations

from typing import Any

from ..errors import RemoteError
from ..params import (
    as_float,
    as_int,
    as_str,
    click_plan,
    parse_points,
)


def position(service: Any, args: dict) -> dict:
    x, y = service.controller.position()
    return {"x": x, "y": y}


def move(service: Any, args: dict) -> dict:
    x = as_int(args.get("x"), "x")
    y = as_int(args.get("y"), "y")
    duration = as_float(args.get("duration"), "duration", 0.0)
    service.controller.move_smooth(x, y, duration)
    return {"x": x, "y": y, "duration": duration}


def move_rel(service: Any, args: dict) -> dict:
    dx = as_int(args.get("dx", args.get("x")), "dx")
    dy = as_int(args.get("dy", args.get("y")), "dy")
    duration = as_float(args.get("duration"), "duration", 0.0)
    x, y = service.controller.move_relative_smooth(dx, dy, duration)
    return {"x": x, "y": y, "dx": dx, "dy": dy}


def click(service: Any, args: dict) -> dict:
    plan = click_plan(args)
    # x / y 可选: 先定位再点。缺省表示点当前位置。以前这里两个参数被忽略了,
    # 传 {"x":..,"y":..} 会静默点在当前光标处 (后来才发现的 bug, 见
    # docs/knowledge/protocol-mouse-click-ignores-xy.md)。
    x = args.get("x")
    y = args.get("y")
    x = as_int(x, "x") if x is not None else None
    y = as_int(y, "y") if y is not None else None
    done = service.controller.click(
        plan["button"], plan["clicks"], plan["interval"], plan["hold"],
        x, y, plan["move_duration"],
    )
    # interval 也回进返回值: 它是"这次点击怎么执行的"的一部分, 而且只有回进来
    # 才能跨传输比对 —— 否则 gRPC 侧把显式 0 换成默认值这种偏差测不出来
    # (hold 同理, 它就是在补 hold 字段时靠返回值抓出来的)
    result = {
        "button": plan["button"],
        "clicks": done,
        "hold": plan["hold"],
        "interval": plan["interval"],
    }
    if x is not None or y is not None:
        result["positioned_at"] = {"x": x, "y": y}
    return result


def down(service: Any, args: dict) -> dict:
    button = as_str(args.get("button"), "button", "left")
    service.controller.press_mouse(button)
    return {"button": button, "state": "down"}


def up(service: Any, args: dict) -> dict:
    button = as_str(args.get("button"), "button", "left")
    service.controller.release_mouse(button)
    return {"button": button, "state": "up"}


def scroll(service: Any, args: dict) -> dict:
    # 兼容 kuuki 老协议: {"t":"scroll","delta":N} 里 delta>0 表示向上
    if "delta" in args and "dy" not in args:
        dy = as_int(args.get("delta"), "delta", 0)
        dx = 0
    else:
        dx = as_int(args.get("dx"), "dx", 0)
        dy = as_int(args.get("dy", args.get("delta")), "dy", 0)
    steps = as_int(args.get("steps"), "steps", 1)
    interval = as_float(args.get("interval"), "interval", 0.05)
    # x / y 可选: 先定位再滚。缺省表示保持当前坐标 (不是 0)
    x = args.get("x")
    y = args.get("y")
    x = as_int(x, "x") if x is not None else None
    y = as_int(y, "y") if y is not None else None
    result = service.controller.scroll(dx, dy, steps, interval, x, y)
    if x is not None or y is not None:
        result["positioned_at"] = {"x": x, "y": y}
    return result


def scroll_h(service: Any, args: dict) -> dict:
    """横向滚动 (= ``mouse.scroll`` 的 dx)。

    单独给个 op 是为了让控制端能写 ``scroll_h --dx 3`` 而不必记"横向要传 dx、
    dy 留 0" —— 参数名即语义。``delta`` 也认, 按横向处理。
    """
    merged = dict(args)
    if "dx" not in merged:
        merged["dx"] = merged.pop("delta", 0)
    merged.setdefault("dy", 0)
    result = scroll(service, merged)
    result["axis"] = "h"
    return result


def drag(service: Any, args: dict) -> dict:
    button = as_str(args.get("button"), "button", "left")
    duration = as_float(args.get("duration"), "duration", 0.3)
    points = args.get("points")
    if points is None and args.get("path") is not None:
        points = args.get("path")
    if points is not None:
        # path 字符串写法 "x1,y1;x2,y2;x3,y3" 便于手写调试
        points = parse_points(points)
        if len(points) < 2:
            raise RemoteError("bad_request", "points 至少需要两个点 (起点与终点)")
        return service.controller.drag(button=button, duration=duration, points=points)
    x1 = as_int(args.get("x1", args.get("from_x")), "x1")
    y1 = as_int(args.get("y1", args.get("from_y")), "y1")
    x2 = as_int(args.get("x2", args.get("to_x")), "x2")
    y2 = as_int(args.get("y2", args.get("to_y")), "y2")
    return service.controller.drag(x1, y1, x2, y2, button, duration)


#: 本模块声明的 op: (handler, aliases)
OPS = (
    ("mouse.position", position, ("position",)),
    ("mouse.move", move, ("move",)),
    ("mouse.move_rel", move_rel, ("move_rel",)),
    ("mouse.click", click, ("click",)),
    ("mouse.down", down, ("mousedown",)),
    ("mouse.up", up, ("mouseup",)),
    ("mouse.scroll", scroll, ("scroll",)),
    ("mouse.scroll_h", scroll_h, ("scroll_h",)),
    ("mouse.drag", drag, ("drag", "dragp")),
)