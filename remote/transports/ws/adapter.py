"""Optional local HTTP+WS source adapter for the phone pad.

Disabled by default: the v2 controlled end is PeerJS-only and opens no local
port unless the operator explicitly passes ``--addr HOST:PORT``. When enabled,
one aiohttp server on that address serves BOTH the current ``web/`` phone page
over HTTP and the Link v1 WebSocket endpoint at ``/ws``. Every WebSocket
connection feeds the shared ``MultiSourceIngress`` + classifier, the same one
PeerJS uses, so the two sources share auth/session/chunk/protocol handling.

The served page is ``web/`` (same files as GitHub Pages). On an HTTP origin the
page auto-selects same-origin WebSocket; on GitHub Pages (HTTPS) it keeps
using PeerJS.
"""
from __future__ import annotations

import itertools
import json
import logging
import sys
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web

from remote.core.ingress import MultiSourceIngress

log = logging.getLogger("kuuki.agent.ws")


def _default_web_dir() -> Path:
    """Locate the shared phone page in source checkout and PyInstaller bundle."""
    frozen = getattr(sys, "frozen", False)
    meipass = getattr(sys, "_MEIPASS", None)
    if frozen and meipass:
        bundled = Path(meipass) / "web"
        if bundled.is_dir():
            return bundled
    # remote/transports/ws/adapter.py -> repo root/web
    return Path(__file__).resolve().parents[3] / "web"


class WsPadTransport:
    """Optional local HTTP+WS listener feeding ``source="ws"`` into the ingress."""

    def __init__(
        self,
        config: Any,
        router: Any,
        coordinator: Any,
        *,
        ingress: MultiSourceIngress | None = None,
        static_dir: Path | str | None = None,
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
        # Constructing this adapter means WS was explicitly requested via --addr:
        # enable the retained "ws" source on the (possibly shared) ingress.
        self.ingress.register_source(
            "ws", preferred=False, enabled=True,
            description="可选通道：本地 HTTP+WS（仅 --addr 显式开启，与 PeerJS 共用分类器）",
        )
        self.host = str(getattr(config, "ws_host", None) or getattr(config, "host", "127.0.0.1"))
        self.port = int(getattr(config, "ws_port", None) or getattr(config, "port", 0) or 0)
        self.static_dir = Path(static_dir) if static_dir is not None else _default_web_dir()
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._seq = itertools.count(1)

    def make_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/health", self._health)
        app.router.add_get("/ws", self._websocket)
        # Same static tree as GitHub Pages (style.css / app.js / vendor / icons / ...).
        app.router.add_get("/{path:.*}", self._asset)
        return app

    async def _index(self, request: web.Request) -> web.StreamResponse:
        return web.FileResponse(self.static_dir / "index.html", headers={"Cache-Control": "no-store"})

    async def _health(self, request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "service": "kuuki-agent-pad", "protocol": 1})

    async def _asset(self, request: web.Request) -> web.StreamResponse:
        rel = request.match_info.get("path", "")
        if not rel or rel.endswith("/") or "\\" in rel:
            raise web.HTTPNotFound()
        root = self.static_dir.resolve()
        target = (root / rel).resolve()
        if target != root and root not in target.parents:
            raise web.HTTPNotFound()
        if not target.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(target, headers={"Cache-Control": "no-store"})

    async def start(self) -> None:
        self._runner = web.AppRunner(self.make_app(), access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.host, self.port)
        await self._site.start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        self._site = None
        await self.ingress.close_source("ws")

    @property
    def bound_port(self) -> int:
        """Actual listening port (useful when constructed with port 0 in tests)."""
        server = getattr(self._site, "_server", None)
        if server is None or not server.sockets:
            return self.port
        return int(server.sockets[0].getsockname()[1])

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