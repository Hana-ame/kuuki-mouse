"""受控端核心门面: 一个 op 注册表, WS / gRPC / PeerJS 三种传输共用。

架构 (``refactor/agent-core`` 之后)
----------------------------------
* ``remote/ops/*.py`` 按域声明 op (系统 / 屏幕 / 鼠标 / 键盘 / 窗口), 每条是
  ``(op 名, handler(service, args), (别名...))``; handler 与传输无关。
* ``remote/op_registry.py`` 把目录校验并绑定到 ``RemoteService`` 实例上, 生成
  **可变**的 ``handlers`` / ``aliases`` 两张表 (与旧实现形态一致, 测试可注入临时 op)。
* 本文件只留: 构造、延迟创建 controller、op 解析、请求信封 (``id/op/args/batch``)
  与全局异常归一 (``RemoteError`` / ``ValueError`` -> ``bad_request`` / 其他 -> ``internal``)。

op 命名约定: ``域.动作``, 例如 ``mouse.move`` / ``keyboard.type`` / ``screen.screenshot``。
另有一批短别名 (``move`` / ``click`` / ``screenshot``…) 方便手写调试。

为什么要有这一层
----------------
WebSocket / gRPC / PeerJS 只是**传输**, 真正的动作 (移动鼠标 / 输入 / 截屏) 只应该
有一份实现。三条传输都调用 ``RemoteService.handle(op, args)``, 返回 JSON 可序列化
的 dict; gRPC 侧再把 dict 映射进 protobuf 消息 (见 ``grpc_server.py``)。
"""

from __future__ import annotations

from typing import Callable, Dict, Optional, Tuple

from .errors import RemoteError
from .op_registry import OpRegistry
from .ops import OPS
from .ops.screen import capture as _capture
from .params import (
    as_bool,
    as_float,
    as_int,
    as_str,
    click_plan,
    parse_points,
)
from .screen import Capture, ScreenCapture
from .version import VERSION

__all__ = ["RemoteError", "RemoteService", "VERSION"]

# 旧名再导出: 兼容既有 `from remote.service import _click_plan` 等写法与文档引用。
_as_int = as_int
_as_float = as_float
_as_str = as_str
_as_bool = as_bool
_click_plan = click_plan

#: 默认 op 目录 (校验一次, 所有受控端实例共享)
DEFAULT_REGISTRY = OpRegistry(OPS)


class RemoteService:
    """把输入控制与截屏包装成一组命名操作。"""

    def __init__(
        self,
        screen: Optional[ScreenCapture] = None,
        controller=None,
        token: Optional[str] = None,
    ):
        self.screen = screen or ScreenCapture()
        self._controller = controller
        self.token = token
        self._registry = DEFAULT_REGISTRY
        # handlers / aliases 是实例自己的可变表: 运行期可注入临时 op, 但目录本身
        # (DEFAULT_REGISTRY) 不会被某个实例的改动污染。
        self.handlers: Dict[str, Callable[[dict], dict]]
        self.aliases: Dict[str, str]
        self.handlers, self.aliases = self._registry.bind(self)

    # ---------------- 控制器 (延迟创建, 避免只截屏的场景也去加载 pynput) ----------------
    @property
    def controller(self):
        if self._controller is None:
            from .input import InputController

            self._controller = InputController()
        return self._controller

    # ---------------- 调度 ----------------
    def resolve_op(self, op: str) -> str:
        try:
            return self._registry.resolve(op, handlers=self.handlers, aliases=self.aliases)
        except KeyError as exc:
            if str(exc.args[0]) == "缺少 op 字段":
                raise RemoteError("bad_request", "缺少 op 字段")
            raise RemoteError("unknown_op", f"未知操作 {op!r}")

    def handle(self, op: str, args: Optional[dict] = None) -> dict:
        """执行一个操作。异常统一转成 ``RemoteError``。"""
        resolved = self.resolve_op(op)
        args = dict(args or {})
        try:
            return self.handlers[resolved](args)
        except RemoteError:
            raise
        except ValueError as exc:
            raise RemoteError("bad_request", str(exc))
        except Exception as exc:  # noqa: BLE001 - 传输层需要拿到稳定的错误码
            raise RemoteError("internal", f"{exc.__class__.__name__}: {exc}")

    def handle_request(self, request: dict) -> dict:
        """处理一条请求信封: ``{"id":..., "op":..., "args":{...}}``。

        ``args`` 之外的顶层键会被并入 args (``{"op":"mouse.move","x":1,"y":2}`` 也认)。
        """
        if not isinstance(request, dict):
            raise RemoteError("bad_request", "请求必须是 JSON 对象")
        if "batch" in request:
            items = request.get("batch") or []
            results = []
            for item in items:
                try:
                    results.append({"ok": True, "result": self.handle_request(item)})
                except RemoteError as exc:
                    results.append({"ok": False, "error": exc.to_dict()})
            return {"results": results}
        op = request.get("op")
        args = dict(request.get("args") or {})
        reserved = {"op", "args", "id", "batch"}
        for key, value in request.items():
            if key not in reserved:
                args.setdefault(key, value)
        result = self.handle(op, args)
        if isinstance(result, dict) and "ok" not in result:
            result = {"ok": True, **result}
        return result

    # ---------------- 截屏 (传输层/自检共用的抓帧入口) ----------------
    def capture(self, args: dict) -> Tuple[Capture, bytes]:
        """抓一帧, 返回 (元数据, 图片字节)。WS 二进制帧与 gRPC 都走这里。"""
        return _capture(self, args)