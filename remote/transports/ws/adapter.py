"""Local HTTP + WebSocket transport adapter for the phone pad."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

from aiohttp import WSMsgType, web

from remote.core import (
    DEFAULT_LIMITS,
    InputCoordinator,
    KuukiError,
    LinkSession,
    Router,
    SessionClose,
)
from remote.core.protocol import V, close_frame, error_frame

log = logging.getLogger("kuuki.agent.ws")
STATIC_DIR = Path(__file__).with_name("static")


class WsPadTransport:
    def __init__(self, config: Any, router: Router, coordinator: InputCoordinator) -> None:
        self.config = config
        self.router = router
        self.coordinator = coordinator
        self.limits = dict(DEFAULT_LIMITS)
        self.sessions: set[LinkSession] = set()
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None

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
        # Never expose the token or session info on an unauthenticated HTTP route.
        return web.json_response({"ok": True, "service": "kuuki-agent-pad", "protocol": 1})

    async def start(self) -> None:
        self._runner = web.AppRunner(self.make_app(), access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self.config.host, self.config.port)
        await self._site.start()

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=None, max_msg_size=2 * 1024 * 1024)
        await ws.prepare(request)

        async def send(frame: dict[str, Any]) -> None:
            if ws.closed:
                return
            text = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
            if len(text.encode("utf-8")) > self.limits["max_frame_bytes"]:
                raise RuntimeError("outgoing frame exceeds max_frame_bytes")
            await ws.send_str(text)

        session = LinkSession(
            token=self.config.token or "",
            token_required=bool(self.config.token_required),
            router=self.router,
            coordinator=self.coordinator,
            send=send,
        )
        self.sessions.add(session)
        close_code, close_reason = 1000, "normal"
        now = time.monotonic()
        auth_deadline = now + self.limits["auth_timeout_ms"] / 1000.0
        last_ping = now
        try:
            while not ws.closed:
                now = time.monotonic()
                if not session.authenticated and now >= auth_deadline:
                    await session.emit(error_frame(None, KuukiError("unauthorized", "auth timeout")))
                    close_code, close_reason = 1008, "auth timeout"
                    break
                if session.authenticated:
                    if now - last_ping >= self.limits["ping_interval_ms"] / 1000.0:
                        await session.send_ping()
                        last_ping = now
                    if now - session.last_seen > self.limits["idle_timeout_ms"] / 1000.0:
                        close_code, close_reason = 1001, "idle timeout"
                        break
                timeout = 1.0
                if not session.authenticated:
                    timeout = max(0.05, min(1.0, auth_deadline - now))
                try:
                    msg = await ws.receive(timeout=timeout)
                except asyncio.TimeoutError:
                    continue
                if msg.type == WSMsgType.TEXT:
                    raw = msg.data
                    if len(raw.encode("utf-8")) > self.limits["max_frame_bytes"]:
                        await session.emit(error_frame(None, KuukiError("payload_too_large", "frame too large")))
                        close_code, close_reason = 1009, "frame too large"
                        break
                    try:
                        frame = json.loads(raw)
                    except Exception:
                        await session.emit(error_frame(None, KuukiError("protocol_error", "invalid JSON")))
                        close_code, close_reason = 1002, "invalid JSON"
                        break
                    await session.handle_frame(frame)
                elif msg.type == WSMsgType.BINARY:
                    await session.emit(error_frame(None, KuukiError("protocol_error", "binary frames unsupported")))
                    close_code, close_reason = 1002, "binary unsupported"
                    break
                elif msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING):
                    break
                elif msg.type == WSMsgType.ERROR:
                    break
        except SessionClose as sc:
            close_code, close_reason = sc.code, sc.reason
        except Exception:
            log.exception("ws session crashed")
            close_code, close_reason = 1011, "internal error"
        finally:
            try:
                if not ws.closed:
                    await session.emit(close_frame(close_code, close_reason))
                    await ws.close(code=close_code, message=close_reason.encode("utf-8")[:120])
            except Exception:
                pass
            await session.close()
            self.sessions.discard(session)
        return ws