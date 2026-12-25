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
        self._started = False
        self._conn_channels: dict[Any, IngressChannel] = {}
        self._conn_seq = itertools.count(1)
        self.last_error: str | None = None

    # ---------------- lifecycle ----------------
    async def start(self) -> None:
        """Register the fixed peer id on the PeerJS broker (outbound only)."""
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
            self._peer = self._peer_factory(self.peer_id, opts)
        else:
            from peerjs.peer import Peer

            self._peer = Peer(self.peer_id, opts)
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

    def _attach_connection(self, conn: Any) -> IngressChannel:
        """Wrap one DataConnection as an ingress channel (source=peerjs)."""
        from peerjs.enums import ConnectionEventType

        cid = f"{getattr(conn, 'peerId', 'peer')}#{next(self._conn_seq)}"
        channel = self.ingress.open_channel(
            "peerjs",
            cid,
            send=conn.send,
            close=conn.close,
            meta={"peerId": getattr(conn, "peerId", None)},
        )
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