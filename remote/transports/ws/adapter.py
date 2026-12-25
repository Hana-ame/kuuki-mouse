"""Retained WebSocket source adapter (kept, but disabled by default).

The CLI no longer starts this listener — PeerJS is the active source and the
local machine opens no port. If WS is enabled in the future, every WebSocket
connection feeds the same `MultiSourceIngress` + classifier as PeerJS.
"""
from __future__ import annotations

import itertools
import json
import logging
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web

from remote.core.ingress import MultiSourceIngress

log = logging.getLogger("kuuki.agent.ws")
STATIC_DIR = Path(__file__).with_name("static")


class WsPadTransport:
    """Optional local HTTP+WS listener feeding `source="ws"` into the ingress."""

    def __init__(
        self,
        config: Any,
        router: Any,
        coordinator: Any,
        *,
        ingress: MultiSourceIngress | None = None,
    ) -> None:
        self.config = config
        self.router = router
        self.coordinator = coordinator
        self.ingress = ingress or MultiSourceIngress(
            router,
            coordinator,
            token=getattr(config, "token", "") or "",
            token_required=bool(getattr(config, "token_required", True)),
        )
        self.limits = self.ingress.limits
        if "ws" not in self.ingress.sources:
            self.ingress.register_source("ws", preferred=False, enabled=False,
                                         description="保留通道：本地 WebSocket（当前不启用）")
        self.host = getattr(config, "host", "127.0.0.1")
        self.port = int(getattr(config, "port", 0) or 0)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._seq = itertools.count(1)

    def make_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/health", self._health)
        app.router.add_get("/ws", self._websocket)
        app.router.add_get("/static/{name}", self._static)
        return app

    async def _index(self, request: web.Request) -> web.StreamResponse:
        return web.FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    async def _static(self, request: web.Request) -> web.StreamResponse:
        name = request.match_info.get("name", "")
        if "/" in name or "\\" in name or name.startswith("."):
            raise web.HTTPNotFound()
        path = STATIC_DIR / name
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})

    async def _health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "service": "kuuki-agent-pad", "protocol": 1})

    async def start(self) -> None:
        self._runner = web.AppRunner(self.make_app(), access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        await self.ingress.close_source("ws")

    def attach_websocket(self, ws: web.WebSocketResponse, remote: str | None = None):
        """Wrap any prepared aiohttp WebSocket as an ingress `ws` channel."""
        async def send_frame(frame: dict[str, Any]) -> None:
            if ws.closed:
                return
            await ws.send_str(json.dumps(frame, ensure_ascii=False, separators=(",", ":")))

        async def close_ws() -> None:
            if not ws.closed:
                try:
                    await ws.close()
                except Exception:
                    pass

        channel = self.ingress.open_channel(
            "ws",
            f"ws-{next(self._seq)}",
            send=send_frame,
            close=close_ws,
            meta={"remote": remote or (ws._req.remote if getattr(ws, "_req", None) else None)},
            link_mode=True,
            chunked=False,
        )
        return channel

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=None, max_msg_size=2 * 1024 * 1024)
        await ws.prepare(request)
        channel = self.attach_websocket(ws, request.remote)
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    channel.receive(msg.data)
                elif msg.type == WSMsgType.BINARY:
                    # Let the classifier reject binary with Link protocol error.
                    channel.receive(msg.data)
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
        finally:
            channel.remote_closed()
        return ws