"""PeerJS (WebRTC DataChannel) transport for the phone pad.

This transport opens NO listening socket. The console process registers a
peer id on the public PeerJS broker over an outbound secure connection, then
waits for the browser controller (GitHub Pages) to connect directly via
WebRTC. Link v1 frames are carried as JSON messages on the DataChannel.

PeerJS data channels are reliable/ordered here (`serialization: json`). To
stay below browser SCTP per-message limits we add a tiny app-level chunking
envelope shared with `web/app.js`:

    {"__kuuki_chunk": "<id>", "n": 0, "total": 2, "d": "<json slice>"}

Both ends reassemble a chunked frame before passing it to Link v1.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
import uuid
from typing import Any, Awaitable, Callable

from remote.core import (
    DEFAULT_LIMITS,
    InputCoordinator,
    KuukiError,
    LinkSession,
    Router,
    SessionClose,
)
from remote.core.protocol import close_frame, error_frame

log = logging.getLogger("kuuki.agent.peerjs")

# 1000 code points per chunk keeps even worst-case JSON escaping (e.g. emoji
# as \uXXXX surrogate pairs) under the 16 KiB SCTP message limit.
CHUNK_CHARS = 1000
CHUNK_KEY = "__kuuki_chunk"
_CHUNK_SEQ = itertools.count(1)


class FrameChunker:
    """Reassemble incoming chunk envelopes from the browser."""

    def __init__(self, max_pending: int = 8) -> None:
        self._pending: dict[str, dict[str, Any]] = {}
        self._max_pending = max_pending

    def feed(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return None
        if CHUNK_KEY not in message:
            return message

        cid = str(message.get(CHUNK_KEY) or "")
        if not cid:
            return None
        n = message.get("n")
        total = message.get("total")
        if (not isinstance(n, int) or isinstance(n, bool)
                or not isinstance(total, int) or isinstance(total, bool)
                or total <= 0 or n < 0 or n >= total):
            log.warning("invalid chunk envelope: %r", message)
            return None

        info = self._pending.get(cid)
        if info is None:
            if len(self._pending) >= self._max_pending:
                oldest = next(iter(self._pending))
                self._pending.pop(oldest, None)
                log.warning("chunk cache full, dropped %s", oldest)
            info = {"total": total, "parts": {}}
            self._pending[cid] = info
        if info["total"] != total:
            self._pending.pop(cid, None)
            log.warning("chunk total mismatch for %s", cid)
            return None
        info["parts"][n] = str(message.get("d") or "")
        if len(info["parts"]) != total:
            return None

        self._pending.pop(cid, None)
        text = "".join(info["parts"].get(i, "") for i in range(total))
        try:
            frame = json.loads(text)
        except Exception:
            log.warning("chunked frame is not valid JSON (id=%s)", cid)
            return None
        return frame if isinstance(frame, dict) else None


def encode_frames(frame: dict[str, Any], chunk_chars: int = CHUNK_CHARS) -> list[dict[str, Any]]:
    """Split one Link v1 frame into DataChannel-safe JSON objects."""
    text = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
    if len(text) <= chunk_chars:
        return [frame]
    cid = f"c{next(_CHUNK_SEQ)}-{uuid.uuid4().hex[:8]}"
    parts = [text[i:i + chunk_chars] for i in range(0, len(text), chunk_chars)]
    return [
        {CHUNK_KEY: cid, "n": i, "total": len(parts), "d": piece}
        for i, piece in enumerate(parts)
    ]


class PeerJsPadTransport:
    """Link v1 over PeerJS DataChannels; no local HTTP/WS listener."""

    def __init__(
        self,
        config: Any,
        router: Router,
        coordinator: InputCoordinator,
        *,
        peer_factory: Callable[[str, Any], Any] | None = None,
    ) -> None:
        self.config = config
        self.router = router
        self.coordinator = coordinator
        self.limits = dict(DEFAULT_LIMITS)
        self.peer_id = f"{config.peer_prefix}-{config.room}"
        self.sessions: set[LinkSession] = set()
        self._peer_factory = peer_factory
        self._peer: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = asyncio.Event()
        self._started = False
        self._connections: dict[Any, dict[str, Any]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self.last_error: str | None = None

    # ---------------- lifecycle ----------------
    async def start(self) -> None:
        """Register the fixed peer id on the PeerJS broker (outbound only)."""
        from peerjs.enums import ConnectionEventType, PeerEventType

        from remote.ice import build_peer_options, patch_aioice_addresses

        patch_aioice_addresses()
        opts = build_peer_options(
            secure=bool(getattr(self.config, "secure", True)),
            peer_host=getattr(self.config, "peer_host", None),
            peer_port=getattr(self.config, "peer_port", None),
            peer_path=getattr(self.config, "peer_path", None),
            ice_servers=getattr(self.config, "ice_servers", None),
        )
        if self._peer_factory is not None:
            self._peer = self._peer_factory(self.peer_id, opts)
        else:
            from peerjs.peer import Peer

            self._peer = Peer(self.peer_id, opts)
        self._loop = asyncio.get_running_loop()
        self._peer.on(PeerEventType.Connection, self._on_connection)
        self._peer.on(PeerEventType.Open, self._on_open)
        self._peer.on(PeerEventType.Error, self._on_error)
        await self._peer.start()
        self._started = True

    def _on_open(self, peer_id: Any = None) -> None:
        log.info("PeerJS 主机已注册: %s (公开 broker)", peer_id or self.peer_id)
        self._ready.set()

    def _on_error(self, err: Any = None) -> None:
        self.last_error = f"{err.__class__.__name__}: {err}"
        log.warning("PeerJS 错误: %s", self.last_error)

    async def wait_ready(self, timeout: float = 25.0) -> bool:
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False

    async def close(self) -> None:
        for task in list(self._tasks):
            if not task.done():
                task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        for conn in list(self._connections):
            await self._close_conn(conn)
        for session in list(self.sessions):
            await session.close()
        self.sessions.clear()
        self._connections.clear()
        if self._peer is not None:
            try:
                await self._peer.destroy()
            except Exception:
                pass
            self._peer = None
        self._started = False
        self._ready.clear()

    @property
    def ready(self) -> bool:
        return self._ready.is_set()

    @property
    def clients(self) -> int:
        return len(self._connections)

    # ---------------- connection handling ----------------
    def _on_connection(self, conn: Any) -> None:
        """PeerJS incoming DataConnection callback (sync emitter hook)."""
        self._attach_connection(conn)

    def _attach_connection(self, conn: Any) -> LinkSession:
        """Bind one DataConnection to a Link v1 LinkSession."""
        from peerjs.enums import ConnectionEventType

        loop = self._loop or asyncio.get_running_loop()
        self._loop = loop

        session = LinkSession(
            token=getattr(self.config, "token", "") or "",
            token_required=bool(getattr(self.config, "token_required", True)),
            router=self.router,
            coordinator=self.coordinator,
            send=lambda frame, c=conn: self._send_frame(c, frame),
        )
        state: dict[str, Any] = {
            "session": session,
            "chunker": FrameChunker(),
            "queue": asyncio.Queue(),
        }
        self.sessions.add(session)
        self._connections[conn] = state

        def on_data(data: Any) -> None:
            if isinstance(data, (bytes, bytearray)):
                log.warning("忽略二进制 DataChannel 帧 (Link v1 只收 JSON)")
                return
            frame = state["chunker"].feed(data)
            if frame is not None:
                state["queue"].put_nowait(frame)

        def on_close(*_args: Any) -> None:
            log.info("PeerJS 连接断开: %s", getattr(conn, "peerId", "?"))
            state["queue"].put_nowait(None)

        def on_error(err: Any) -> None:
            log.warning("PeerJS 数据连接错误: %s", err)

        conn.on(ConnectionEventType.Data, on_data)
        conn.on(ConnectionEventType.Close, on_close)
        conn.on(ConnectionEventType.Error, on_error)

        task = loop.create_task(self._session_loop(conn, session, state))
        self._tasks.add(task)
        task.add_done_callback(lambda t: self._tasks.discard(t))
        return session

    async def _session_loop(self, conn: Any, session: LinkSession, state: dict[str, Any]) -> None:
        queue: asyncio.Queue = state["queue"]
        auth_deadline = time.monotonic() + self.limits["auth_timeout_ms"] / 1000.0
        last_ping = time.monotonic()
        try:
            while not session.closed:
                now = time.monotonic()
                if not session.authenticated and now >= auth_deadline:
                    await session.emit(error_frame(None, KuukiError("unauthorized", "auth timeout")))
                    await session.emit(close_frame(1008, "auth timeout"))
                    await self._close_conn(conn)
                    break
                if session.authenticated:
                    if now - last_ping >= self.limits["ping_interval_ms"] / 1000.0:
                        last_ping = now
                        await session.send_ping()
                    if now - session.last_seen > self.limits["idle_timeout_ms"] / 1000.0:
                        await session.emit(close_frame(1001, "idle timeout"))
                        await self._close_conn(conn)
                        break

                try:
                    frame = await asyncio.wait_for(queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if frame is None:
                    break
                try:
                    await session.handle_frame(frame)
                except SessionClose as sc:
                    await session.emit(close_frame(sc.code, sc.reason))
                    await self._close_conn(conn)
                    break
                except Exception:
                    log.exception("PeerJS session crashed")
                    await session.emit(error_frame(None, KuukiError("internal", "internal error")))
                    await self._close_conn(conn)
                    break
        finally:
            await session.close()
            self.sessions.discard(session)
            self._connections.pop(conn, None)

    async def _send_frame(self, conn: Any, frame: dict[str, Any]) -> None:
        text = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode("utf-8")) > self.limits["max_frame_bytes"]:
            raise RuntimeError("outgoing frame exceeds max_frame_bytes")
        for part in encode_frames(frame):
            await conn.send(part)

    @staticmethod
    async def _close_conn(conn: Any) -> None:
        try:
            await conn.close()
        except Exception:
            pass

    # ---------------- description ----------------
    def describe(self) -> dict[str, Any]:
        return {
            "transport": "peerjs",
            "peer_id": self.peer_id,
            "room": getattr(self.config, "room", ""),
            "broker": "0.peerjs.com:443 (Public PeerJS broker)",
            "listening_socket": False,
            "ready": self.ready,
            "clients": self.clients,
            "token_required": bool(getattr(self.config, "token_required", True)),
        }