"""kuuki-mouse 的远程控制扩展 (鼠标/键盘控制 + 截屏), 通过 WebSocket / gRPC / PeerJS 暴露。

**受控端 (服务端) 只支持 Windows** —— 它指"被操作的那台机器", 非 Windows 会拒绝启动
(见 ``remote/__main__.py`` 的 ``platform_refusal()``)。命令行客户端不挑平台。

模块
----
``screen``    截屏 (只有一个后端: ``PIL.ImageGrab``) 与裁剪、缩放、编码
``input``     鼠标键盘控制 (扩展项目根的 ``controller.PynputMouseController``)
``service``   受控端核心门面 (``RemoteService``: op 解析 / 请求信封 / 异常归一)
``op_registry`` / ``ops``  op 目录与分域实现 (system / screen / mouse / keyboard / window)
``params``    参数解析助手 (``as_int`` / ``as_bool`` / ``click_plan`` / ``parse_points``)
``errors``     ``RemoteError``
``ws_server`` WebSocket 服务端 (JSON 请求 + 二进制截屏帧 + 流式推帧)
``grpc_server`` gRPC 服务端 (protobuf 强类型 + 服务端流式截屏)
``peerjs_server`` PeerJS 服务端 (公开 broker + 房间码, 自带应用层分块)
``peerjs_client`` / ``client`` PeerJS 客户端与命令行客户端 (调试/冒烟用)
``peerjs_selftest`` PeerJS 真机自检 (连公开 broker, 假屏幕假输入:
``python -m remote.peerjs_selftest``)
``ctl``           **多机控制端**: registry + 别名/组/广播分发 + 结果汇总 (``-m remote.ctl``)
``win``       WSL → Windows 的实验性 PowerShell 桥 (未接入服务端, 见 ``win/host.py``)

公开名字按需加载 (PEP 562)：仅 ``import remote.app.*`` 的 v2 pad 进程不会因为
包根 eager import ``service``/``screen`` 而把旧版截屏/OCR/ops 和 Pillow 一起拖进 PYZ。

快速开始::

    python -m remote                  # 默认只开 PeerJS (房间码配对, 不需要端口)
    python -m remote --ws --grpc      # 本机两个端口: WS 8765 + gRPC 50051
    python -m remote.client ws ping
    python -m remote.client ws screenshot shot.png
"""
from __future__ import annotations

from importlib import import_module

__all__ = [
    "RemoteError",
    "RemoteService",
    "VERSION",
    "Capture",
    "Region",
    "ScreenCapture",
]

_LAZY_EXPORTS = {
    "RemoteError": ".service",
    "RemoteService": ".service",
    "VERSION": ".service",
    "Capture": ".screen",
    "Region": ".screen",
    "ScreenCapture": ".screen",
}


def __getattr__(name: str):
    module_name = _LAZY_EXPORTS.get(name)
    if module_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module_name, __name__), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY_EXPORTS))
