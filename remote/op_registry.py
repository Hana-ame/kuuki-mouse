"""把 ``remote.ops.OPS`` 目录变成可调度的 ``handlers`` + ``aliases`` 两张表。

单独一层的目的
--------------
1. **唯一来源**: op 名、别名、实现函数只在 ``remote/ops/*.py`` 声明一次, 由目录
   统一校验 (重名 / 别名抢 op 名都直接报错, 而不是后注册的静默覆盖前一个)。
2. **可绑定**: ``bind(service)`` 把每个 ``(service, args)`` 函数绑定成
   ``callable(args)``, 放进 ``RemoteService.handlers`` —— 与旧实现里
   ``self._op_xxx`` 的可变 dict 形态保持兼容 (测试会直接往 ``service.handlers``
   里塞临时 op, 运行期也会就地改这张表)。
3. **零循环导入**: 本模块不 import ``service`` / 各域实现; 只认目录里的函数。

注意: ``RemoteService.resolve_op`` 必须查实例自己的 ``handlers``/``aliases``
(不能只查目录), 因为调用方可以在运行期往 ``service.handlers`` 加自定义 op。
"""

from __future__ import annotations

from functools import partial
from typing import Any, Callable, Dict, Iterable, Mapping, Tuple

from .ops import OPS, OpSpec

__all__ = ["OpRegistry"]


class OpRegistry:
    """一份经过校验的 op 目录, 可给任意多个 ``RemoteService`` 实例绑定。"""

    def __init__(self, specs: Iterable[OpSpec] = OPS):
        specs = tuple(specs)
        if not specs:
            raise ValueError("op 目录不能为空")
        handlers: Dict[str, Callable[..., dict]] = {}
        aliases: Dict[str, str] = {}
        for spec in specs:
            if not spec.name or spec.name != spec.name.strip():
                raise ValueError(f"op 名不能为空或带首尾空白: {spec.name!r}")
            if spec.name in handlers:
                raise ValueError(f"op 重复声明: {spec.name!r}")
            if spec.name in aliases:
                raise ValueError(f"op 名与既有别名冲突: {spec.name!r}")
            if not callable(spec.handler):
                raise ValueError(f"op {spec.name!r} 的 handler 不可调用")
            handlers[spec.name] = spec.handler
            for alias in spec.aliases:
                if not alias or alias != alias.strip():
                    raise ValueError(f"op {spec.name!r} 的别名非法: {alias!r}")
                if alias in handlers:
                    raise ValueError(
                        f"别名 {alias!r} (属于 {spec.name!r}) 与已声明的 op 名冲突"
                    )
                if alias in aliases:
                    raise ValueError(
                        f"别名 {alias!r} 重复声明 ({aliases[alias]!r} 与 {spec.name!r})"
                    )
                aliases[alias] = spec.name
        self.specs: Tuple[OpSpec, ...] = specs
        self._handlers = handlers
        self._aliases = aliases

    @property
    def names(self) -> Tuple[str, ...]:
        return tuple(self._handlers)

    @property
    def aliases(self) -> Dict[str, str]:
        """别名 -> 规范 op 名的副本 (调用方拿到的是自己的 dict, 改不坏目录)。"""
        return dict(self._aliases)

    def bind(self, service: Any) -> Tuple[Dict[str, Callable[[dict], dict]], Dict[str, str]]:
        """绑定到一个 service 实例, 返回 (handlers, aliases) 两张新表。"""
        bound = {name: partial(handler, service) for name, handler in self._handlers.items()}
        return bound, dict(self._aliases)

    def resolve(self, op: Any, handlers: Mapping[str, Any] = None,
                aliases: Mapping[str, str] = None) -> str:
        """把用户给的 op (或别名) 解析成规范 op 名。

        ``handlers`` / ``aliases`` 可传实例上的运行时表 (recognize 动态注入的
        自定义 op); 不传则只用目录本身。
        """
        if not op:
            raise KeyError("缺少 op 字段")
        key = str(op).strip()
        table = self._handlers if handlers is None else handlers
        alias_table = self._aliases if aliases is None else aliases
        if key in table:
            return key
        if key in alias_table:
            # 与旧实现一致: 别名直接映射成规范名, 不在这里校验目标是否存在
            # (目标若被动过, 由 handle() 的异常归一负责兜底)
            return alias_table[key]
        raise KeyError(key)