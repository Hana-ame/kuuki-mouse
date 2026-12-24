"""受控端 op 目录 (single source of truth for operation names & aliases)。

为什么要单独一个目录
--------------------
``RemoteService`` 原来把 30 个 op 实现全塞在一个 929 行的类里 (调度 + 分发表 +
截屏 + OCR + 鼠标 + 键盘 + 窗口 + 通知 + 老协议透传), 加一个 op 要在三处不同
位置改同一个类。现在按**域**拆到 ``remote/ops/`` 下的各模块:

* ``system.py``    ``ping`` / ``info`` / ``notify`` / ``kuuki``
* ``screen.py``    ``screen.*`` (含 OCR / find_text / click_text / calibrate)
* ``mouse.py``     ``mouse.*``
* ``keyboard.py``  ``keyboard.*``
* ``window.py``    ``window.*``

每个模块导出 ``OPS = ((op 名, handler, (别名, ...)), ...)``; handler 统一签名
``(service, args) -> dict``。本文件把它们汇成 ``OPS`` 目录, ``remote/op_registry.py``
负责校验唯一性并绑定到具体 ``RemoteService`` 实例。

传输层 (WS / gRPC / PeerJS) 仍然只调 ``RemoteService.handle(op, args)`` ——
目录只描述"受控端有哪些 op", 不含任何传输细节。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Tuple

#: handler 统一签名: 第一个参数是 RemoteService 实例, 第二个是 args dict
Handler = Callable[[Any, dict], dict]


@dataclass(frozen=True)
class OpSpec:
    """一条 op 的声明: 规范名 + 实现函数 + 可选短别名 (别名不重复声明 op)。"""

    name: str
    handler: Handler
    aliases: Tuple[str, ...] = ()


def _collect() -> Tuple[OpSpec, ...]:
    from . import keyboard, mouse, screen, system, window

    specs = []
    for module in (system, screen, mouse, keyboard, window):
        for name, handler, aliases in module.OPS:
            specs.append(OpSpec(name=name, handler=handler, aliases=tuple(aliases)))
    return tuple(specs)


#: 受控端全部 op 的目录 (顺序: 基础 -> 屏幕 -> 鼠标 -> 键盘 -> 窗口)
OPS: Tuple[OpSpec, ...] = _collect()

__all__ = ["Handler", "OpSpec", "OPS"]