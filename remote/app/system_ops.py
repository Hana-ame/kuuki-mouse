"""System ops: info and schema-driven describe."""
from __future__ import annotations

import sys
from typing import Any

from remote.core import OpRegistry, OpSpec, Param, SERVER_INFO, PROTOCOL


def _screen_size() -> dict[str, int]:
    if sys.platform.startswith("win"):
        try:
            import ctypes
            u = ctypes.windll.user32
            w, h = int(u.GetSystemMetrics(0)), int(u.GetSystemMetrics(1))
            if w > 0 and h > 0:
                return {"width": w, "height": h}
        except Exception:
            pass
    return {"width": 1920, "height": 1080}


def register_system_ops(registry: OpRegistry, modules: list[str]) -> None:
    async def info(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        return {
            "server": SERVER_INFO,
            "protocol": PROTOCOL,
            "platform": sys.platform,
            "screen": _screen_size(),
            "modules": list(modules),
            "ops_count": len(registry.names()),
        }

    async def describe(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        return {"ops": registry.describe()}

    registry.register(OpSpec("system.info", info, "系统信息", "Server, protocol, screen size and modules"))
    registry.register(OpSpec("system.describe", describe, "能力描述", "Schema-generated op catalog"))
    # system.ping echoes explicit falsy values too
    async def ping(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        return {"ts": args.get("ts"), "echo": args.get("echo")}

    registry.register(OpSpec("system.ping", ping, "应用层 ping", "Echo ts and explicit falsy values",
                             params={"ts": Param("any"), "echo": Param("any")}))