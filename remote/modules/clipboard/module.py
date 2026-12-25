"""clipboard.* ops: independent clipboard primitives plus in-memory snapshots."""
from __future__ import annotations

import asyncio
from typing import Any

from remote.core import InputCoordinator, KuukiError, OpRegistry, OpSpec, Param

MAX_SNAPSHOT_CHARS = 100000


def register_clipboard_ops(registry: OpRegistry, backend: Any, coordinator: InputCoordinator) -> None:
    snapshots: dict[str, str] = {}
    last_snapshot: list[str | None] = [None]
    counter = [0]

    async def get_text(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        async with coordinator.locked():
            text = await asyncio.to_thread(backend.get_text)
        return {"text": text, "chars": len(text)}

    async def set_text(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        text = args["text"]
        async with coordinator.locked():
            await asyncio.to_thread(backend.set_text, text)
        return {"set": True, "chars": len(text)}

    async def clear(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        async with coordinator.locked():
            await asyncio.to_thread(backend.clear)
        return {"cleared": True}

    async def snapshot(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        async with coordinator.locked():
            text = await asyncio.to_thread(backend.get_text)
        if len(text) > MAX_SNAPSHOT_CHARS:
            raise KuukiError("payload_too_large", "clipboard text too large to snapshot")
        counter[0] += 1
        sid = f"c{counter[0]}"
        snapshots[sid] = text
        # Bound memory in case a client never restores its snapshots.
        if len(snapshots) > 32:
            snapshots.pop(next(iter(snapshots)))
        last_snapshot[0] = sid
        return {"snapshot_id": sid, "chars": len(text)}

    async def restore(args: dict[str, Any], session_id: str) -> dict[str, Any]:
        sid = args.get("snapshot_id") or last_snapshot[0]
        if not sid or sid not in snapshots:
            raise KuukiError("not_found", "clipboard snapshot not found", details={"snapshot_id": sid})
        text = snapshots[sid]
        async with coordinator.locked():
            await asyncio.to_thread(backend.set_text, text)
        return {"restored": True, "snapshot_id": sid, "chars": len(text)}

    registry.register(OpSpec("clipboard.get_text", get_text, "读取剪贴板", "Read clipboard as UTF-16 text"))
    registry.register(OpSpec("clipboard.set_text", set_text, "写入剪贴板", "Write text to clipboard",
                             {"text": Param("string", required=True, max_len=100000)}))
    registry.register(OpSpec("clipboard.clear", clear, "清空剪贴板", "Empty clipboard"))
    registry.register(OpSpec("clipboard.snapshot", snapshot, "剪贴板快照", "Save current clipboard text in memory"))
    registry.register(OpSpec("clipboard.restore", restore, "恢复剪贴板快照", "Restore a saved clipboard snapshot",
                             {"snapshot_id": Param("string", min_len=1, max_len=32)}))