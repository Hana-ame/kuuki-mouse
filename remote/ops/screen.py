"""截屏 / 视觉 / OCR 类 op (``screen.*``)。

包含: ``screen.size`` / ``monitors`` / ``screenshot`` / ``ocr`` /
``find_text`` / ``click_text`` / ``calibrate``, 以及三个传输共用的抓帧入口
``capture(service, args)`` (WS 二进制帧、gRPC 与 ``--selftest`` 都走它 ——
``RemoteService.capture`` 只是这函数的薄门面)。
"""

from __future__ import annotations

import base64
from typing import Any, Dict, List, Tuple

from ..errors import RemoteError
from ..params import (
    as_bool,
    as_float,
    as_int,
    as_str,
    click_plan,
)
from ..screen import Capture


def capture(service: Any, args: dict) -> Tuple[Capture, bytes]:
    """抓一帧, 返回 (元数据, 图片字节)。WS 二进制帧与 gRPC 都走这里。"""
    # monitor / all_screens: 抓哪一块。索引 0 是合法值 (第一块屏), 所以只能判
    # None, 不能 `or 默认` —— 否则"抓第一块屏"会被当成"没给"。
    shot_kwargs: Dict[str, object] = {}
    if args.get("monitor") is not None:
        shot_kwargs["monitor"] = as_int(args.get("monitor"), "monitor")
    if args.get("all_screens") is not None:
        shot_kwargs["all_screens"] = as_bool(args.get("all_screens"), False)

    capture_result = service.screen.capture(
        region=args.get("region"),
        fmt=as_str(args.get("format", args.get("fmt")), "format", "png"),
        quality=as_int(args.get("quality"), "quality", 80),
        max_width=args.get("max_width"),
        max_height=args.get("max_height"),
        scale=args.get("scale"),
        allow_upscale=bool(args.get("allow_upscale", False)),
        draw_cursor=bool(args.get("draw_cursor", False)),
        **shot_kwargs,
    )
    return capture_result, capture_result.data


def size(service: Any, args: dict) -> dict:
    width, height = service.screen.screen_size()
    return {"width": width, "height": height}


def monitors(service: Any, args: dict) -> dict:
    """显示器与虚拟桌面边界 —— 多屏机器上校准/定位的前置信息。

    不给 ``x``/``y`` 就是列全部; 给了就只回「这个点在哪块屏上」(点不在任何
    一块屏上时报错, 而不是猜一个)。两种调用的返回结构一致, 调用方不必分支。
    """
    from .. import monitor

    if not monitor.monitor_supported():
        raise RemoteError("unsupported", "显示器枚举需要被控端是 Windows")
    x = args.get("x")
    y = args.get("y")
    try:
        if x is not None and y is not None:
            item = monitor.monitor_at(as_int(x, "x"), as_int(y, "y"))
            # 单点查询不给 primary_index / virtual_screen: 两块屏的信息在这
            # 种调用里没意义, 而 proto 的 optional 字段"没设"会被省略 ——
            # 塞个 None 进去反而让两条传输的返回值对不上
            return {"count": 1, "monitors": [item]}
        return monitor.list_monitors()
    except monitor.MonitorError as exc:
        raise RemoteError(exc.code, exc.message)


def screenshot(service: Any, args: dict) -> dict:
    capture_result, data = capture(service, args)
    payload = capture_result.to_dict()
    if args.get("include_image", True):
        payload["image_b64"] = base64.b64encode(data).decode("ascii")
    payload["ok"] = True
    return payload


def ocr(service: Any, args: dict) -> dict:
    """认出这一屏上的**文字** (Windows 内置 OCR) —— 见 ``remote/ocr.py``。

    视觉定位 (``locate`` / ``remote/vision.py``) 只能说"这里有一块像输入框的
    东西", 说不出里面写着什么。这一层把"图上有什么字"补上, 而且每行都给出
    **能直接点的屏幕坐标**, 于是"找到写着'发送'的那块并点它"一次调用就能闭环。

    坐标换算的三步 (缩放 / 裁剪 / 帧原点) 全在这里做掉: 调用方拿到的是鼠标
    坐标系里的数, 不需要自己再乘系数 —— 那个乘法漏一次就点偏一整块屏 (踩过,
    见 ``docs/knowledge/gui-screenshot-scale.md``)。
    """
    from .. import ocr as ocr_module

    if not ocr_module.ocr_supported():
        raise RemoteError("unsupported", "文字识别需要被控端是 Windows (走系统内置 OCR)")
    # OCR 吃的帧强制 png: 调用方指定 jpeg/webp 是为了省带宽, 但压缩噪声会直接
    # 变成认错的字。这一帧不回给调用方, 编码格式的取舍只该由识别质量决定。
    shot = dict(args)
    shot["format"] = "png"
    capture_result, data = capture(service, shot)
    try:
        result = ocr_module.recognize(data, lang=as_str(args.get("lang"), "lang", ""))
    except ocr_module.OcrError as exc:
        raise RemoteError(exc.code, exc.message)

    include_words = as_bool(args.get("include_words"), True)
    offset = (
        (capture_result.region.left, capture_result.region.top)
        if capture_result.region
        else (0, 0)
    )
    lines = []
    for line in result.get("lines") or []:
        item: Dict[str, Any] = {
            "text": line["text"],
            "x": line["x"],
            "y": line["y"],
            "w": line["w"],
            "h": line["h"],
            # 行中心那一点的屏幕坐标 —— 大多数时候要点的就是这个
            "screen": ocr_module.to_screen_rect(
                line, capture_result.scale, capture_result.origin, offset
            ),
        }
        # "词"这个键**永远给** (不要词的时候给空列表): protobuf 的空 repeated
        # 字段在 MessageToDict 里照样会出现 (``"words": []``), 而 WS 侧是普通
        # dict —— 一边给空列表、一边不给键, 跨传输比对就红了 (就是
        # test_new_ops_agree_across_transports 抓出来的那种不一致)。
        item["words"] = (
            [
                {
                    "text": word["text"],
                    "x": word["x"],
                    "y": word["y"],
                    "w": word["w"],
                    "h": word["h"],
                    "screen": ocr_module.to_screen_rect(
                        word, capture_result.scale, capture_result.origin, offset
                    ),
                }
                for word in line.get("words") or []
            ]
            if include_words
            else []
        )
        lines.append(item)
    return {
        "ok": True,
        "text": result.get("text", ""),
        "language": result.get("language", ""),
        "lines": lines,
        "count": len(lines),
        "width": capture_result.width,
        "height": capture_result.height,
        "scale": round(float(capture_result.scale), 4),
        "origin": {
            "x": int(capture_result.origin[0]),
            "y": int(capture_result.origin[1]),
        },
    }


def find_text(service: Any, args: dict) -> dict:
    """在屏幕上找**写着某段文字的那块**, 回它能直接点的坐标。

    ``screen.ocr`` 把整屏的字都认出来, 但调用方多半只要一句"『发送』在哪" ——
    这一层把"认 + 筛 + 排序 + 算中心点"合成一次调用, 省得每个调用方都自己
    把行过滤一遍再算中点 (那个中点是**屏幕坐标**上的中点, 不是图坐标上的,
    自己算就得先把缩放/裁剪/原点三步重做一遍 —— 见 ``ocr.to_screen_rect``)。

    两个默认值是挑过的:

    * ``unit`` 默认 ``line`` —— 中文会被引擎**逐字**切成很多"词", 词级匹配
      在这种文本上几乎命中不了; 要更紧的框 (比如只框住"发送"两个字而不是
      整行"发送(S)") 再显式给 ``word``。
    * ``all`` 默认 False —— 只回**最靠上**的那个 (阅读顺序排序后第一个),
      因为"找按钮"要的是那一个, 不是一屏里所有同名的。

    没找到**不报错**: 屏幕上没有这个字是正常结果, 不是调用方的错 —— 用
    ``found`` 表示。报错留给"参数不对 / 平台不支持"这类真的出错的场合。
    """
    from .. import ocr as ocr_module

    if not ocr_module.ocr_supported():
        raise RemoteError("unsupported", "文字识别需要被控端是 Windows (走系统内置 OCR)")
    query = as_str(args.get("query", args.get("text")), "query", "")
    if not query.strip():
        raise RemoteError("bad_request", "find_text 需要 query (要找的文字)")
    mode = as_str(args.get("match") or "contains", "match", "contains").strip().lower()
    unit = as_str(args.get("unit") or "line", "unit", "line").strip().lower()
    if unit not in ("line", "word"):
        raise RemoteError("bad_request", f"unit 只能是 line / word, 收到 {unit!r}")
    case_sensitive = as_bool(args.get("case_sensitive"), False)
    want_all = as_bool(args.get("all"), False)
    # limit 0 / 没给 = 不限。这里不能用 ``or`` 兜底: 0 是"不限"的意思
    limit = as_int(args.get("limit"), 0) if args.get("limit") is not None else 0
    try:
        matches = ocr_module.compile_matcher(query, mode, case_sensitive)
    except ocr_module.OcrError as exc:
        raise RemoteError(exc.code, exc.message)

    # 复用 screen.ocr 那一层 (坐标换算的三步都在里面做掉了), 词矩形这一路
    # 要用到词, 所以强制 include_words —— 这一路不序列化, 没有体积代价
    report = ocr(service, dict(args, include_words=True))

    items: List[Dict[str, Any]] = []
    for line in report.get("lines") or []:
        candidates = [line] if unit == "line" else (line.get("words") or [])
        for found in candidates:
            if not matches(found.get("text", "")):
                continue
            screen = found.get("screen") or {}
            left = int(screen.get("x", 0))
            top = int(screen.get("y", 0))
            width = int(screen.get("w", 0))
            height = int(screen.get("h", 0))
            items.append(
                {
                    "text": found.get("text", ""),
                    "x": found.get("x", 0),
                    "y": found.get("y", 0),
                    "w": found.get("w", 0),
                    "h": found.get("h", 0),
                    "screen": screen,
                    # 中心点: 调用方要点的就是它, 这里算好省得每人再算一遍
                    "center": {
                        "x": left + int(round(width / 2.0)),
                        "y": top + int(round(height / 2.0)),
                    },
                }
            )
    # 阅读顺序: 从上到下、从左到右 —— 只回一个时那就是"最靠上的那个"
    items.sort(
        key=lambda item: (
            (item["screen"] or {}).get("y", 0),
            (item["screen"] or {}).get("x", 0),
        )
    )
    if not want_all:
        items = items[:1]
    if limit > 0:
        items = items[:limit]
    return {
        "ok": True,
        "query": query,
        "match": mode,
        "unit": unit,
        "case_sensitive": bool(case_sensitive),
        "language": report.get("language", ""),
        "found": bool(items),
        "count": len(items),
        # 没找到时给空列表而不是报错 (上面说过)。空 repeated 在 protobuf 的
        # MessageToDict 里照样会出现, 所以 WS 侧也必须是 [] 而不是"不给键"
        "items": items,
        "scale": report.get("scale", 1.0),
        "origin": report.get("origin") or {"x": 0, "y": 0},
    }


def click_text(service: Any, args: dict) -> dict:
    """找到写着某段文字的那块**并点它** —— ``find_text`` + ``click`` 合成一次。

    为什么要合成: 分成两次调用的话, 找和点之间隔着一整个来回, 而这期间屏幕
    可能已经变了 (会滚动的列表、会刷新的页面) —— 点在"刚才那一帧的坐标"上,
    点中的可能已经不是那一行了。合成之后, 找与点落在同一帧上。

    三条与 ``find_text`` 不同的口径:

    * **没找到要报错** (``not_found``): 调用方要求的是"点它", 做不到必须说
      清楚; 静默回个 ``found=false`` 会被当成"点了" —— 查询可以空手而归,
      动作不行。
    * ``index`` 选第几个匹配 (默认 0 = 最靠上的那个), 越界报 ``bad_request``。
    * ``dry_run`` 只报坐标不点 —— 先看清楚会点在哪, 再真的点。
    """
    from .. import ocr as ocr_module

    if not ocr_module.ocr_supported():
        raise RemoteError("unsupported", "文字识别需要被控端是 Windows (走系统内置 OCR)")
    # index 要按匹配列表取, 所以这里必须先要全部匹配 (find_text 默认只给一个)
    found = find_text(service, dict(args, all=True))
    items = found["items"]
    if not items:
        raise RemoteError(
            "not_found", f"屏幕上没有写着 {found.get('query')!r} 的文字"
        )
    index = as_int(args.get("index"), 0) if args.get("index") is not None else 0
    if index < 0 or index >= len(items):
        raise RemoteError(
            "bad_request",
            f"只找到 {len(items)} 处, 取不到第 {index} 个 (0 起算)",
        )
    target = items[index]
    plan = click_plan(args)
    dry_run = as_bool(args.get("dry_run"), False)
    if not dry_run:
        service.controller.click(
            plan["button"],
            plan["clicks"],
            plan["interval"],
            plan["hold"],
            target["center"]["x"],
            target["center"]["y"],
            plan["move_duration"],
        )
    return {
        "ok": True,
        "found": True,
        "clicked": not dry_run,
        "dry_run": bool(dry_run),
        "query": found["query"],
        "match": found["match"],
        "unit": found["unit"],
        "language": found.get("language", ""),
        "index": index,
        "matches": len(items),
        "item": target,
        # 点击参数一律回显 (含 dry_run): 不回显就测不出"某条传输把它们丢了",
        # 而 dry_run 时更糟 —— 调用方会以为自己看清了将要发生什么
        "button": plan["button"],
        "clicks": plan["clicks"],
        "interval": plan["interval"],
        "hold": plan["hold"],
        "positioned_at": dict(target["center"]),
    }


def calibrate(service: Any, args: dict) -> dict:
    """跑一次坐标校准 —— 见 ``remote/calibrate.py`` 的模块说明。

    **会动鼠标**: 要移过去才知道"图上的 (x,y)"到底对应"屏幕的哪个点"。
    默认 ``restore=true`` 把光标挪回原位。
    """
    from .. import calibrate as calibrate_module

    return calibrate_module.run(
        service.screen,
        service.controller,
        cols=as_int(args.get("cols"), "cols", 3),
        rows=as_int(args.get("rows"), "rows", 3),
        margin=as_float(args.get("margin"), "margin", 0.12),
        settle=as_float(args.get("settle"), "settle", 0.1),
        tolerance=as_float(args.get("tolerance"), "tolerance", 2.0),
        # 0 与 None 都表示"不缩放": 这里不存在"显式 0 是别的意思",
        # 直接用 0 当缺省, 免得又搞一个 optional 字段
        max_width=as_int(args.get("max_width"), "max_width", 0) or None,
        restore=as_bool(args.get("restore"), True),
    )


#: 本模块声明的 op: (handler, aliases)
OPS = (
    ("screen.size", size, ("size",)),
    ("screen.monitors", monitors, ("monitors", "monitor", "screens")),
    ("screen.screenshot", screenshot, ("screenshot", "capture")),
    ("screen.ocr", ocr, ("ocr", "read")),
    ("screen.find_text", find_text, ("find_text", "find", "findtext")),
    ("screen.click_text", click_text, ("click_text", "clicktext")),
    ("screen.calibrate", calibrate, ("calibrate", "calib")),
)