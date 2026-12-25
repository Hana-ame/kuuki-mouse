"""Op schema, validation, registry and router.

Ops are declared once as OpSpec; describe() is generated from the same objects
used for argument validation and dispatch.
"""
from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .errors import KuukiError
from .protocol import is_int, is_number

log = logging.getLogger("kuuki.agent.schema")
Handler = Callable[[dict[str, Any], str], Awaitable[Any]]


@dataclass(frozen=True)
class Param:
    type: str = "any"
    required: bool = False
    default: Any = None
    choices: tuple[Any, ...] | None = None
    min: float | None = None
    max: float | None = None
    min_len: int | None = None
    max_len: int | None = None

    def describe(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type, "required": self.required}
        if self.default is not None:
            out["default"] = self.default
        if self.choices is not None:
            out["choices"] = list(self.choices)
        if self.min is not None:
            out["min"] = self.min
        if self.max is not None:
            out["max"] = self.max
        if self.min_len is not None:
            out["min_len"] = self.min_len
        if self.max_len is not None:
            out["max_len"] = self.max_len
        return out


@dataclass(frozen=True)
class OpSpec:
    name: str
    handler: Handler
    title: str = ""
    description: str = ""
    params: dict[str, Param] = field(default_factory=dict)

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title or self.name,
            "description": self.description,
            "params": {k: p.describe() for k, p in self.params.items()},
        }


def validate_args(spec: OpSpec, raw: Any) -> dict[str, Any]:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise KuukiError("bad_request", f"{spec.name}: args must be an object")
    unknown = sorted(set(raw) - set(spec.params))
    if unknown:
        raise KuukiError("bad_request", f"{spec.name}: unknown argument(s): {', '.join(unknown)}",
                         details={"unknown": unknown})
    out: dict[str, Any] = {}
    for name, param in spec.params.items():
        if name in raw:
            value = raw[name]
        elif param.required:
            raise KuukiError("bad_request", f"{spec.name}: missing required argument '{name}'",
                             details={"field": name})
        elif param.default is not None:
            value = param.default
        else:
            continue
        _check_type(spec.name, name, param, value)
        out[name] = value
    return out


def _check_type(op: str, name: str, param: Param, value: Any) -> None:
    kind = param.type
    valid = True
    if kind == "integer":
        valid = is_int(value)
    elif kind == "number":
        valid = is_number(value)
    elif kind == "string":
        valid = isinstance(value, str)
    elif kind == "boolean":
        valid = isinstance(value, bool)
    elif kind == "array":
        valid = isinstance(value, list)
    elif kind == "object":
        valid = isinstance(value, dict)
    elif kind == "any":
        valid = True
    if not valid:
        raise KuukiError("bad_request", f"{op}: argument '{name}' must be {kind}",
                         details={"field": name, "expected": kind})
    if param.choices is not None and value not in param.choices:
        raise KuukiError("bad_request", f"{op}: argument '{name}' must be one of {list(param.choices)}",
                         details={"field": name, "choices": list(param.choices)})
    if kind in ("integer", "number") and (param.min is not None or param.max is not None):
        num = float(value)
        if param.min is not None and num < param.min:
            raise KuukiError("bad_request", f"{op}: argument '{name}' is below minimum {param.min}",
                             details={"field": name, "min": param.min})
        if param.max is not None and num > param.max:
            raise KuukiError("bad_request", f"{op}: argument '{name}' exceeds maximum {param.max}",
                             details={"field": name, "max": param.max})
    if isinstance(value, (str, list)) and (param.min_len is not None or param.max_len is not None):
        size = len(value)
        if param.min_len is not None and size < param.min_len:
            raise KuukiError("bad_request", f"{op}: argument '{name}' is too short",
                             details={"field": name, "min_len": param.min_len})
        if param.max_len is not None and size > param.max_len:
            raise KuukiError("payload_too_large", f"{op}: argument '{name}' is too long",
                             details={"field": name, "max_len": param.max_len, "len": size})


class OpRegistry:
    def __init__(self) -> None:
        self._ops: dict[str, OpSpec] = {}

    def register(self, spec: OpSpec) -> None:
        if spec.name in self._ops:
            raise ValueError(f"duplicate op: {spec.name}")
        self._ops[spec.name] = spec

    def get(self, name: str) -> OpSpec:
        try:
            return self._ops[name]
        except KeyError:
            raise KuukiError("not_found", f"unknown op: {name}", details={"op": name})

    def names(self) -> list[str]:
        return sorted(self._ops)

    def describe(self) -> list[dict[str, Any]]:
        return [self._ops[name].describe() for name in self.names()]


class Router:
    def __init__(self, registry: OpRegistry) -> None:
        self.registry = registry

    async def dispatch(self, op: Any, args: Any, *, session_id: str) -> Any:
        if not isinstance(op, str) or not op:
            raise KuukiError("bad_request", "req.op must be a non-empty string")
        spec = self.registry.get(op)
        normalized = validate_args(spec, args)
        try:
            result = spec.handler(normalized, session_id)
            if inspect.isawaitable(result):
                result = await result
            return result
        except KuukiError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - normalize unexpected backend errors
            log.exception("op %s failed", op)
            raise KuukiError("internal", f"{op} failed") from None