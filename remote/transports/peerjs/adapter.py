"""PeerJS (WebRTC DataChannel) source adapter for the multi-source ingress.

This transport opens NO listening socket. It registers a fixed peer id on the
public PeerJS broker over an outbound secure connection, then attaches every
incoming DataConnection as an `IngressChannel(source="peerjs")`. All protocol
classification, chunk reassembly, auth/heartbeat/idle handling happens in
`remote.core.ingress`, exactly like WS or any future alpha source.

PeerJS is the preferred source: JSON serialization + reliable ordered
DataChannel + app-level 1000-char chunk envelopes (`__kuuki_chunk`).
"""
from __future__ import annotations

import asyncio
import itertools
import logging
import time
from collections import deque
from typing import Any, Callable

from remote.core.ingress import (
    CHUNK_CHARS,
    CHUNK_KEY,
    FrameChunker,
    IngressChannel,
    MultiSourceIngress,
    encode_frames,
)

log = logging.getLogger("kuuki.agent.peerjs")


async def _graceful_close_conn(conn: Any, grace_s: float = 0.2) -> None:
    """Let queued DataChannel frames (error/close) drain before teardown.

    aiortc's RTCPeerConnection.close() tears the SCTP association down
    immediately, so frames passed to RTCDataChannel.send() just before close
    can be dropped before hitting the wire. Wait briefly for bufferedAmount to
    reach zero, then give SCTP a short send window, and only then close.
    """
    deadline = time.monotonic() + 0.3
    try:
        dc = getattr(conn, "dataChannel", None)
        while dc is not None and getattr(dc, "bufferedAmount", 0) > 0 and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        await asyncio.sleep(max(0.0, grace_s))
    except Exception:
        pass
    try:
        await conn.close()
    except Exception:
        pass


class PeerJsPadTransport:
    """Thin PeerJS source: broker registration + DataConnection -> ingress."""

    def __init__(
        self,
        config: Any,
        router: Any,
        coordinator: Any,
        *,
        peer_factory: Callable[[str, Any], Any] | None = None,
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
        # Prefer the shared ingress limits so tests/config changes propagate.
        self.limits = self.ingress.limits
        if "peerjs" not in self.ingress.sources:
            self.ingress.register_source(
                "peerjs", preferred=True, enabled=True,
                description="主通道：PeerJS 公开 broker + WebRTC DataChannel",
            )
        self.peer_id = f"{config.peer_prefix}-{config.room}"
        self._peer_factory = peer_factory
        self._peer: Any = None
        self._ready = asyncio.Event()
        self._failed = asyncio.Event()
        self._started = False
        self._conn_channels: dict[Any, IngressChannel] = {}
        self._conn_seq = itertools.count(1)
        self._peer_attempts: dict[str, deque[float]] = {}
        self.last_error: str | None = None
        self._closing = False
        self._reregister_task: asyncio.Task[Any] | None = None

    # ---------------- lifecycle ----------------
    def _build_peer(self) -> Any:
        from peerjs.enums import PeerEventType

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
            peer = self._peer_factory(self.peer_id, opts)
        else:
            from peerjs.peer import Peer

            peer = Peer(self.peer_id, opts)
        peer.on(PeerEventType.Connection, self._on_connection)
        peer.on(PeerEventType.Open, self._on_open)
        peer.on(PeerEventType.Error, self._on_error)
        return peer

    async def start(self) -> None:
        """Register the fixed peer id on the PeerJS broker (outbound only)."""
        self._closing = False
        self._ready.clear()
        self._failed.clear()
        self._peer = self._build_peer()
        await self._peer.start()
        self._started = True
        # Avoid printing a ready URL / QR before registration actually succeeds.
        await self.wait_ready(timeout=20.0)

    def _on_open(self, peer_id: Any = None) -> None:
        log.info("PeerJS 主机已注册: %s (公开 broker)", peer_id or self.peer_id)
        self._ready.set()

    def _on_error(self, err: Any = None) -> None:
        self.last_error = f"{err.__class__.__name__}: {err}"
        log.warning("PeerJS 错误: %s", self.last_error)
        msg = str(err).lower()
        if "taken" in msg or "unavailable-id" in msg or "id is taken" in msg:
            log.error("PeerJS ID %s 已被占用；停止自动顶号，请更换 --room", self.peer_id)
            self._ready.clear()
            self._failed.set()
            return
        if self._closing or self._peer_factory is not None:
            return
        if any(token in msg for token in (
            "lost connection to server", "socket closed",
            "connection error", "network",
        )):
            self._ready.clear()
            self._schedule_reregister()

    def _schedule_reregister(self) -> None:
        if self._reregister_task is not None and not self._reregister_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._reregister_task = loop.create_task(self._reregister_loop())

    async def _reregister_loop(self) -> None:
        """Re-establish the PeerJS signaling socket if the public broker drops it.

        Existing WebRTC DataChannels stay attached to the ingress; this only
        restores the host's presence on the broker so new phone connections
        can be signaled. Bounded backoff; room id is stable.
        """
        delay = 1.0
        for _ in range(20):
            if self._closing or self._failed.is_set():
                return
            await asyncio.sleep(delay)
            if self._closing or self._failed.is_set():
                return
            old = self._peer
            if old is not None:
                # Keep live WebRTC DataConnections alive across a signaling-only
                # re-register: detach them from the old Peer before destroy() so
                # its _cleanupPeer() does not close active phone connections.
                try:
                    old_conns = getattr(old, "_connections", None)
                    if isinstance(old_conns, dict):
                        old_conns.clear()
                except Exception:
                    pass
                try:
                    await old.destroy()
                except Exception:
                    pass
            try:
                peer = self._build_peer()
                self._peer = peer
                await peer.start()
                # Wait until the broker actually acknowledges Open before
                # returning (start() itself does not wait for the WS 'open' msg).
                await asyncio.wait_for(self._ready.wait(), timeout=15.0)
                return
            except Exception as exc:
                self.last_error = f"{exc.__class__.__name__}: {exc}"
                log.warning("PeerJS 重新注册失败: %s", self.last_error)
                if self._failed.is_set():
                    return
                delay = min(8.0, delay * 1.8)

    async def wait_ready(self, timeout: float = 25.0) -> bool:
        if self._ready.is_set():
            return True
        if self._failed.is_set():
            return False
        t_ready = asyncio.create_task(self._ready.wait())
        t_failed = asyncio.create_task(self._failed.wait())
        try:
            await asyncio.wait(
                {t_ready, t_failed}, timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            return self._ready.is_set()
        finally:
            for task in (t_ready, t_failed):
                task.cancel()
            await asyncio.gather(t_ready, t_failed, return_exceptions=True)

    async def wait_failed(self) -> None:
        """Wait until a fatal transport error (e.g. ID taken) occurs."""
        await self._failed.wait()

    async def close(self) -> None:
        self._closing = True
        if self._reregister_task is not None and not self._reregister_task.done():
            self._reregister_task.cancel()
            try:
                await self._reregister_task
            except (asyncio.CancelledError, Exception):
                pass
        self._reregister_task = None
        await self.ingress.close_source("peerjs")
        self._conn_channels.clear()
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
        return len([ch for ch in self._conn_channels.values() if not ch.closed])

    @property
    def sessions(self):
        return self.ingress.sessions("peerjs")

    # ---------------- connection handling ----------------
    def _on_connection(self, conn: Any) -> None:
        """PeerJS incoming DataConnection callback (sync emitter hook)."""
        self._attach_connection(conn)

    def _attach_connection(self, conn: Any) -> IngressChannel | None:
        """Wrap one DataConnection as an ingress channel (source=peerjs)."""
        from peerjs.enums import ConnectionEventType

        peer_id = getattr(conn, "peerId", None)
        if self._closing:
            self._close_conn_soon(conn, "transport closing")
            return None
        # Light per-peer connection rate limit; global caps + unauth eviction
        # live in MultiSourceIngress.open_channel so a flood cannot lock out
        # a legitimate phone.
        now = time.monotonic()
        key = str(peer_id or "?")
        attempts = self._peer_attempts.setdefault(key, deque())
        while attempts and now - attempts[0] > 10.0:
            attempts.popleft()
        if len(attempts) >= 5:
            self._close_conn_soon(conn, f"peer {key} rate limit")
            return None
        attempts.append(now)
        if len(self._peer_attempts) > 64:
            cutoff = now - 30.0
            for k in list(self._peer_attempts):
                dq = self._peer_attempts[k]
                if not dq or dq[-1] < cutoff:
                    self._peer_attempts.pop(k, None)

        cid = f"{peer_id or 'peer'}#{next(self._conn_seq)}"
        last_send = 0.0

        async def send_conn(obj: Any) -> None:
            nonlocal last_send
            last_send = time.monotonic()
            await conn.send(obj)

        async def close_conn() -> None:
            if last_send and time.monotonic() - last_send < 1.0:
                await _graceful_close_conn(conn)
                return
            try:
                await conn.close()
            except Exception:
                pass

        try:
            channel = self.ingress.open_channel(
                "peerjs",
                cid,
                send=send_conn,
                close=close_conn,
                meta={"peerId": peer_id},
            )
        except Exception as exc:
            log.warning("拒绝 PeerJS 连接 %s: %s", cid, exc)
            self._close_conn_soon(conn, "ingress rejected connection")
            return None
        self._conn_channels[conn] = channel

        def on_data(data: Any) -> None:
            channel.receive(data)

        def on_close(*_args: Any) -> None:
            log.info("PeerJS 连接断开: %s", getattr(conn, "peerId", "?"))
            self._conn_channels.pop(conn, None)
            channel.remote_closed()

        def on_error(err: Any) -> None:
            log.warning("PeerJS 数据连接错误: %s", err)

        conn.on(ConnectionEventType.Data, on_data)
        conn.on(ConnectionEventType.Close, on_close)
        conn.on(ConnectionEventType.Error, on_error)
        return channel

    def _close_conn_soon(self, conn: Any, reason: str) -> None:
        log.warning("PeerJS 连接限流关闭 (%s): %s", reason, getattr(conn, "peerId", "?"))
        async def _close() -> None:
            try:
                await conn.close()
            except Exception:
                pass
        try:
            asyncio.get_running_loop().create_task(_close())
        except RuntimeError:
            pass

    # ---------------- description ----------------
    def describe(self) -> dict[str, Any]:
        return {
            "transport": "peerjs",
            "preferred": True,
            "peer_id": self.peer_id,
            "room": getattr(self.config, "room", ""),
            "broker": "0.peerjs.com:443 (Public PeerJS broker)",
            "listening_socket": False,
            "ready": self.ready,
            "clients": self.clients,
            "token_required": bool(getattr(self.config, "token_required", True)),
            "ingress": self.ingress.describe(),
        }


__all__ = [
    "CHUNK_CHARS",
    "CHUNK_KEY",
    "FrameChunker",
    "PeerJsPadTransport",
    "encode_frames",
]