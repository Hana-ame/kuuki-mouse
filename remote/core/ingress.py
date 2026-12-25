"""Multi-source ingress and frame classifier shared by every pad transport.

Data flow:

    PeerJS DataConnection ─┐
    WS WebSocket (optional) ├─▶ IngressPacket ─▶ IngressChannel ─▶ FrameClassifier ─┬─▶ Link v1 LinkSession
    alpha / future source ──┘                                                       ├─▶ alpha ProtocolExtension
                                                                                    └─▶ rejected/invalid

Sources are intentionally thin: they only translate their native wire message
into `IngressPacket` / `IngressChannel.receive()` and provide a `send` callback.
Chunk reassembly, protocol classification, auth timeout, keepalive and idle
timeout all live here, so PeerJS / WS / future alpha sources cannot drift.

No networking or listener is created in this module.
"""
from __future__ import annotations

import asyncio
import inspect
import itertools
import json
import logging
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from .errors import KuukiError, SessionClose
from .protocol import DEFAULT_LIMITS, PROTOCOL, close_frame, error_frame
from .session import LinkSession

log = logging.getLogger("kuuki.agent.ingress")

# 1000 code points per chunk keeps worst-case JSON escaping below the 16 KiB
# browser/WebRTC SCTP per-message comfort limit.
CHUNK_CHARS = 1000
CHUNK_KEY = "__kuuki_chunk"
CHUNK_MAX_CID = 64
CHUNK_MAX_CHARS = 4096
CHUNK_MAX_PARTS = 1024
_CHUNK_SEQ = itertools.count(1)

BUILTIN_PROTOCOLS = ("link/1", "chunk/1", "legacy/peerjs", "binary", "invalid")


@dataclass
class IngressPacket:
    """One raw payload arriving from any ingress source."""

    source: str
    connection_id: str
    data: Any
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class ClassifiedFrame:
    protocol: str
    frame: Any = None
    reason: str = ""


@dataclass
class SourceSpec:
    name: str
    preferred: bool = False
    enabled: bool = True
    description: str = ""
    channels: set[str] = field(default_factory=set)


@dataclass
class ProtocolExtension:
    """Registration for an alpha / future protocol classifier + handler."""

    name: str
    detector: Callable[[Any], bool]
    handler: Callable[["IngressChannel", Any, dict[str, Any]], Any]
    source: str | None = None
    priority: int = 50


class FrameChunker:
    """Reassemble chunk envelopes from any source (shared with web/app.js)."""

    def __init__(
        self,
        max_pending: int = 8,
        max_age_s: float = 30.0,
        max_total_parts: int = CHUNK_MAX_PARTS,
        max_chunk_chars: int = CHUNK_MAX_CHARS,
        max_message_bytes: int = 1048576,
        max_pending_bytes: int = 1048576,
    ) -> None:
        self._pending: dict[str, dict[str, Any]] = {}
        self._max_pending = max_pending
        self._max_age_s = max_age_s
        self._max_total_parts = max_total_parts
        self._max_chunk_chars = max_chunk_chars
        self._max_message_bytes = max_message_bytes
        self._max_pending_bytes = max_pending_bytes
        self._pending_bytes = 0
        self.last_error: dict[str, Any] | None = None

    def pop_error(self) -> dict[str, Any] | None:
        err = self.last_error
        self.last_error = None
        return err

    def _reject(self, message: str, code: str = "protocol_error", close_code: int = 1002) -> None:
        if self.last_error is None:
            self.last_error = {"code": code, "message": message, "close_code": close_code}
        return None

    def _drop(self, cid: str) -> None:
        info = self._pending.pop(cid, None)
        if info is not None:
            self._pending_bytes = max(0, self._pending_bytes - int(info.get("bytes", 0)))

    def _expire(self) -> None:
        if self._max_age_s <= 0:
            return
        now = time.monotonic()
        stale = [cid for cid, info in self._pending.items()
                 if now - info.get("updated", now) > self._max_age_s]
        for cid in stale:
            self._drop(cid)
            log.warning("chunk cache expired %s", cid[:64])

    def feed(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, dict):
            return None
        if CHUNK_KEY not in message:
            return message
        self._expire()

        cid = message.get(CHUNK_KEY)
        if not isinstance(cid, str) or not cid or len(cid) > CHUNK_MAX_CID:
            return self._reject("invalid chunk id")
        n = message.get("n")
        total = message.get("total")
        if (not isinstance(n, int) or isinstance(n, bool)
                or not isinstance(total, int) or isinstance(total, bool)
                or total <= 0 or total > self._max_total_parts
                or n < 0 or n >= total):
            return self._reject("invalid chunk envelope")
        piece = message.get("d")
        if not isinstance(piece, str) or len(piece) > self._max_chunk_chars:
            return self._reject("invalid chunk piece", "payload_too_large", 1009)
        piece_bytes = len(piece.encode("utf-8"))
        if piece_bytes > self._max_message_bytes:
            return self._reject("chunked frame exceeds max message size", "payload_too_large", 1009)

        info = self._pending.get(cid)
        if info is None:
            if len(self._pending) >= self._max_pending:
                oldest = next(iter(self._pending))
                self._drop(oldest)
                log.warning("chunk cache full, dropped %s", oldest[:64])
            while self._pending and self._pending_bytes + piece_bytes > self._max_pending_bytes:
                oldest = next(iter(self._pending))
                self._drop(oldest)
                log.warning("chunk cache pending bytes exceeded, dropped %s", oldest[:64])
            if self._pending_bytes + piece_bytes > self._max_pending_bytes:
                return self._reject("chunk cache pending bytes exceeded", "payload_too_large", 1009)
            info = {"total": total, "parts": {}, "bytes": 0, "updated": time.monotonic()}
            self._pending[cid] = info
        if info["total"] != total:
            self._drop(cid)
            return self._reject("chunk total mismatch")

        old_piece = info["parts"].get(n)
        old_bytes = len(old_piece.encode("utf-8")) if isinstance(old_piece, str) else 0
        delta = piece_bytes - old_bytes
        if self._pending_bytes + delta > self._max_pending_bytes:
            self._drop(cid)
            return self._reject("chunk cache pending bytes exceeded", "payload_too_large", 1009)
        new_bytes = int(info.get("bytes", 0)) + delta
        if new_bytes > self._max_message_bytes:
            self._drop(cid)
            return self._reject("chunked frame exceeds max message size", "payload_too_large", 1009)
        info["parts"][n] = piece
        info["bytes"] = new_bytes
        info["updated"] = time.monotonic()
        self._pending_bytes = max(0, self._pending_bytes + delta)
        if len(info["parts"]) != total:
            return None

        self._drop(cid)
        text = "".join(info["parts"].get(i, "") for i in range(total))
        if len(text.encode("utf-8")) > self._max_message_bytes:
            return self._reject("chunked frame exceeds max message size", "payload_too_large", 1009)
        try:
            frame = json.loads(text)
        except Exception:
            log.warning("chunked frame is not valid JSON (id=%s)", cid[:64])
            return self._reject("chunked frame is not valid JSON")
        if not isinstance(frame, dict):
            return self._reject("chunked frame must be a JSON object")
        return frame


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


class FrameClassifier:
    """Classify raw ingress data into protocol buckets.

    Built-ins: `chunk/1`, `link/1`, `legacy/peerjs`, `binary`, `invalid`.
    `register_protocol()` adds alpha/custom detectors (evaluated before
    built-ins, higher priority first).
    """

    def __init__(self) -> None:
        self._extensions: list[ProtocolExtension] = []
        self._sorted = True

    def register_protocol(
        self,
        name: str,
        detector: Callable[[Any], bool],
        *,
        source: str | None = None,
        priority: int = 50,
        handler: Callable[..., Any] | None = None,
    ) -> ProtocolExtension:
        if name in BUILTIN_PROTOCOLS:
            raise ValueError(f"cannot override built-in protocol classifier: {name}")
        ext = ProtocolExtension(
            name=name,
            detector=detector,
            handler=handler or (lambda channel, frame, meta: None),
            source=source,
            priority=int(priority),
        )
        self._extensions = [e for e in self._extensions if e.name != name]
        self._extensions.append(ext)
        self._sorted = True
        return ext

    def unregister_protocol(self, name: str) -> None:
        self._extensions = [e for e in self._extensions if e.name != name]
        self._sorted = True

    def extensions(self) -> list[ProtocolExtension]:
        if self._sorted:
            self._extensions.sort(key=lambda e: e.priority, reverse=True)
            self._sorted = False
        return list(self._extensions)

    def extension_for(self, name: str) -> ProtocolExtension | None:
        for ext in self.extensions():
            if ext.name == name:
                return ext
        return None

    def is_valid_chunk(self, data: Any) -> bool:
        if not isinstance(data, dict) or CHUNK_KEY not in data:
            return False
        cid = data.get(CHUNK_KEY)
        n, total = data.get("n"), data.get("total")
        piece = data.get("d")
        return isinstance(cid, str) and 0 < len(cid) <= CHUNK_MAX_CID \
            and isinstance(n, int) and not isinstance(n, bool) \
            and isinstance(total, int) and not isinstance(total, bool) \
            and 0 < total <= CHUNK_MAX_PARTS and 0 <= n < total \
            and isinstance(piece, str) and len(piece) <= CHUNK_MAX_CHARS

    def classify(self, data: Any) -> ClassifiedFrame:
        # Alpha/custom protocols first (highest priority), then built-ins.
        for ext in self.extensions():
            try:
                matched = bool(ext.detector(data))
            except Exception:
                matched = False
            if matched:
                return ClassifiedFrame(ext.name, frame=data)

        raw = data
        if isinstance(raw, (bytes, bytearray)):
            return ClassifiedFrame("binary", frame=bytes(raw))
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                return ClassifiedFrame("invalid", frame=data, reason="invalid JSON")
        if not isinstance(raw, dict):
            return ClassifiedFrame("invalid", frame=data, reason="frame must be a JSON object")
        if CHUNK_KEY in raw:
            if not self.is_valid_chunk(raw):
                return ClassifiedFrame("invalid", frame=raw, reason="invalid chunk envelope")
            return ClassifiedFrame("chunk/1", frame=raw)
        if raw.get("v") == 1:
            return ClassifiedFrame("link/1", frame=raw)
        # Old main.py/web protocol used {"id": ..., "op": ..., "args": ...}
        if "op" in raw or ("id" in raw and "args" in raw):
            return ClassifiedFrame("legacy/peerjs", frame=raw)
        return ClassifiedFrame("invalid", frame=raw, reason="unrecognized frame")


class MultiSourceIngress:
    """Transport-agnostic multi-source ingress + classifier + channel manager."""

    def __init__(
        self,
        router: Any,
        coordinator: Any,
        *,
        token: str = "",
        token_required: bool = True,
        limits: dict[str, Any] | None = None,
    ) -> None:
        self.router = router
        self.coordinator = coordinator
        self.token = token or ""
        self.token_required = bool(token_required)
        self.limits = dict(DEFAULT_LIMITS)
        if limits:
            self.limits.update(limits)
        self.classifier = FrameClassifier()
        self.sources: dict[str, SourceSpec] = {}
        self.classification_counts: Counter[str] = Counter()
        self._channels: dict[tuple[str, str], IngressChannel] = {}
        self._conn_seq = itertools.count(1)

        # Built-in multi-source registry. WS is kept available but off by default.
        self.register_source("peerjs", preferred=True, enabled=True,
                             description="主通道：PeerJS 公开 broker + WebRTC DataChannel")
        self.register_source("ws", preferred=False, enabled=False,
                             description="保留通道：本地 WebSocket（当前不启用，不创建监听）")

    # ---------------- source / protocol registry ----------------
    def register_source(
        self,
        name: str,
        *,
        preferred: bool = False,
        enabled: bool = True,
        description: str = "",
    ) -> SourceSpec:
        spec = self.sources.get(name)
        if spec is None:
            spec = SourceSpec(name=name, preferred=preferred, enabled=enabled, description=description)
            self.sources[name] = spec
        else:
            spec.preferred = preferred
            spec.enabled = enabled
            if description:
                spec.description = description
        return spec

    def register_protocol(
        self,
        name: str,
        detector: Callable[[Any], bool],
        handler: Callable[[IngressChannel, Any, dict[str, Any]], Any],
        *,
        source: str | None = None,
        priority: int = 50,
    ) -> ProtocolExtension:
        """Add an alpha/future protocol classifier + handler (multi-source '+').

        Example:
            ingress.register_source("alpha", description="my custom tunnel")
            ingress.register_protocol("alpha/1", lambda d: isinstance(d, dict) and d.get("alpha") == 1, fn)
            ingress.ingest(IngressPacket("alpha", "conn-1", {"alpha": 1, "x": 1}))
        """
        return self.classifier.register_protocol(
            name, detector, source=source, priority=priority, handler=handler,
        )

    def classify(self, data: Any) -> ClassifiedFrame:
        classified = self.classifier.classify(data)
        self.classification_counts[classified.protocol] += 1
        return classified

    # ---------------- channels / ingestion ----------------
    def open_channel(
        self,
        source: str,
        connection_id: str | None = None,
        *,
        send: Callable[[Any], Awaitable[Any]] | None = None,
        close: Callable[[], Awaitable[Any]] | None = None,
        meta: dict[str, Any] | None = None,
        link_mode: bool = True,
        chunked: bool | None = None,
    ) -> "IngressChannel":
        spec = self.sources.get(source)
        if spec is None:
            raise KeyError(f"unknown ingress source {source!r}; register_source() first")
        if not spec.enabled:
            raise RuntimeError(f"ingress source {source!r} is disabled; enable it with register_source(..., enabled=True)")
        cid = connection_id or f"{source}-{next(self._conn_seq)}"
        key = (source, cid)
        old = self._channels.get(key)
        if old is not None and not old.closed:
            return old

        active = self.active_channels()
        max_total = int(self.limits.get("max_channels", 12))
        max_unauth = int(self.limits.get("max_unauth_channels", 4))

        def _is_unauth(ch: "IngressChannel") -> bool:
            return ch.session is None or not ch.session.authenticated

        if len(active) >= max_total:
            victims = [ch for ch in active if _is_unauth(ch)]
            if not victims:
                raise KuukiError("overloaded", "too many active channels", retryable=True)
            victims[0].evict("too many active channels")
            active = self.active_channels()
        if link_mode:
            unauth = [ch for ch in active if _is_unauth(ch)]
            if len(unauth) >= max_unauth:
                unauth[0].evict("too many unauthenticated channels")

        async def _noop_send(_obj: Any) -> None:
            return None

        async def _noop_close() -> None:
            return None

        channel = IngressChannel(
            hub=self,
            source=source,
            connection_id=cid,
            send=send or _noop_send,
            close_transport=close or _noop_close,
            link_mode=link_mode,
            chunked=(source == "peerjs") if chunked is None else bool(chunked),
            meta=dict(meta or {}),
        )
        self._channels[key] = channel
        self.sources[source].channels.add(cid)
        channel.start()
        return channel

    def ingest(self, packet: IngressPacket) -> "IngressChannel":
        """Feed raw data from any source into the classifier.

        If no channel was opened yet, a passive channel is auto-created (useful
        for tests or fire-and-forget alpha data sources).
        """
        spec = self.sources.get(packet.source)
        if spec is None:
            raise KeyError(f"unknown ingress source {packet.source!r}; register_source() first")
        if not spec.enabled:
            raise RuntimeError(f"ingress source {packet.source!r} is disabled; enable it with register_source(..., enabled=True)")
        channel = self._channels.get((packet.source, packet.connection_id))
        if channel is None:
            channel = self.open_channel(
                packet.source, packet.connection_id,
                link_mode=packet.source in ("peerjs", "ws"),
                meta=packet.meta,
            )
        channel.receive(packet.data)
        return channel

    def active_channels(self, source: str | None = None) -> list["IngressChannel"]:
        vals = [ch for ch in self._channels.values() if not ch.closed]
        if source is not None:
            vals = [ch for ch in vals if ch.source == source]
        return vals

    def sessions(self, source: str | None = None) -> list[LinkSession]:
        return [ch.session for ch in self.active_channels(source) if ch.session is not None]

    async def close_source(self, source: str) -> None:
        for ch in list(self.active_channels(source)):
            await ch.close()

    async def close(self) -> None:
        for ch in list(self.active_channels()):
            await ch.close()
        self._channels.clear()
        for spec in self.sources.values():
            spec.channels.clear()

    def _forget_channel(self, channel: "IngressChannel") -> None:
        key = (channel.source, channel.connection_id)
        if self._channels.get(key) is channel:
            self._channels.pop(key, None)
        spec = self.sources.get(channel.source)
        if spec is not None:
            spec.channels.discard(channel.connection_id)

    # ---------------- introspection ----------------
    def describe(self) -> dict[str, Any]:
        return {
            "sources": {
                name: {
                    "preferred": spec.preferred,
                    "enabled": spec.enabled,
                    "description": spec.description,
                    "active_channels": len([c for c in spec.channels
                                            if not (self._channels.get((name, c)) and self._channels[(name, c)].closed)]),
                }
                for name, spec in self.sources.items()
            },
            "protocols": list(BUILTIN_PROTOCOLS) + [e.name for e in self.classifier.extensions()],
            "classification_counts": dict(self.classification_counts),
            "active_channels": len(self.active_channels()),
        }


_CHANNEL_STOP = object()


class IngressChannel:
    """One logical connection from an ingress source, classified end-to-end."""

    def __init__(
        self,
        *,
        hub: MultiSourceIngress,
        source: str,
        connection_id: str,
        send: Callable[[Any], Awaitable[Any]],
        close_transport: Callable[[], Awaitable[Any]],
        link_mode: bool,
        chunked: bool,
        meta: dict[str, Any],
    ) -> None:
        self.hub = hub
        self.source = source
        self.connection_id = connection_id
        self.send = send
        self.close_transport = close_transport
        self.link_mode = bool(link_mode)
        self.chunked = bool(chunked)
        self.meta = meta
        self.session: LinkSession | None = None
        limits = hub.limits
        self.chunker = FrameChunker(
            max_total_parts=int(limits.get("max_chunk_parts", CHUNK_MAX_PARTS)),
            max_chunk_chars=int(limits.get("max_chunk_chars", CHUNK_MAX_CHARS)),
            max_message_bytes=int(limits.get("max_payload_bytes", 1048576)),
            max_pending_bytes=int(limits.get("max_chunk_pending_bytes", 1048576)),
        )
        self.closed = False
        self.created_at = time.monotonic()
        self._queue: asyncio.Queue = asyncio.Queue(
            maxsize=max(1, int(limits.get("max_channel_queue", 64)))
        )
        self._overflowed = False
        self._task: asyncio.Task[Any] | None = None
        self._close_lock = asyncio.Lock()
        self._transport_close_sent = False

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    def receive(self, data: Any) -> bool:
        if self.closed or self._overflowed:
            return False
        try:
            self._queue.put_nowait(data)
            return True
        except asyncio.QueueFull:
            self._overflowed = True
            return False

    def _signal_stop(self) -> None:
        try:
            self._queue.put_nowait(_CHANNEL_STOP)
        except asyncio.QueueFull:
            try:
                while not self._queue.empty():
                    self._queue.get_nowait()
                self._queue.put_nowait(_CHANNEL_STOP)
            except Exception:
                pass

    def evict(self, reason: str = "evicted") -> None:
        """Synchronously mark channel closed and schedule transport close."""
        if self.closed:
            return
        self.closed = True
        self._signal_stop()
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._call_transport_close())
        except RuntimeError:
            pass

    def remote_closed(self) -> None:
        if not self.closed:
            self._signal_stop()

    async def close(self, code: int | None = None, reason: str = "normal") -> None:
        """Local close: optionally send Link close frame, then close transport."""
        async with self._close_lock:
            if self.closed:
                return
            if code is not None and self.session is not None:
                try:
                    await self.session.emit(close_frame(code, reason))
                except Exception:
                    pass
            self.closed = True
        await self._call_transport_close()
        self._signal_stop()

    async def send_raw(self, obj: Any) -> None:
        """Direct send for alpha handlers (no Link envelope/chunking)."""
        if self.closed:
            return
        await self.send(obj)

    def _ensure_session(self) -> LinkSession:
        if self.session is None:
            self.session = LinkSession(
                token=self.hub.token,
                token_required=self.hub.token_required,
                router=self.hub.router,
                coordinator=self.hub.coordinator,
                send=self._send_link_frame,
            )
        return self.session

    async def _send_link_frame(self, frame: dict[str, Any]) -> None:
        text = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
        if len(text.encode("utf-8")) > self.hub.limits["max_frame_bytes"]:
            raise RuntimeError("outgoing frame exceeds max_frame_bytes")
        parts = encode_frames(frame) if self.chunked else [frame]
        for part in parts:
            if self.closed:
                return
            await self.send(part)

    async def _call_transport_close(self) -> None:
        if self._transport_close_sent:
            return
        self._transport_close_sent = True
        try:
            await self.close_transport()
        except Exception:
            pass

    async def _fail(self, err: KuukiError, close_code: int, close_reason: str) -> None:
        session = self._ensure_session()
        await session.emit(error_frame(None, err))
        await session.emit(close_frame(close_code, close_reason))
        await self._call_transport_close()

    async def _handle_data(self, data: Any) -> bool:
        """Returns False when the channel loop should stop."""
        # Byte-size safety for every decoded frame, including PeerJS JSON dicts.
        if self.link_mode:
            limits = self.hub.limits
            unauth = self.session is None or not self.session.authenticated
            if isinstance(data, str):
                size = len(data.encode("utf-8"))
                max_bytes = limits["max_frame_bytes"]
                if unauth:
                    max_bytes = min(max_bytes, limits["max_auth_frame_bytes"])
                if size > max_bytes:
                    await self._fail(KuukiError("payload_too_large", "frame too large"), 1009, "frame too large")
                    return False
            elif isinstance(data, (bytes, bytearray)):
                size = len(data)
                max_bytes = limits["max_frame_bytes"]
                if unauth:
                    max_bytes = min(max_bytes, limits["max_auth_frame_bytes"])
                if size > max_bytes:
                    await self._fail(KuukiError("payload_too_large", "frame too large"), 1009, "frame too large")
                    return False
            elif isinstance(data, dict):
                try:
                    size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                except Exception:
                    await self._fail(KuukiError("protocol_error", "frame is not serializable"), 1002, "protocol error")
                    return False
                max_bytes = limits["max_auth_frame_bytes"] if unauth else limits["max_payload_bytes"]
                if size > max_bytes:
                    await self._fail(KuukiError("payload_too_large", "frame too large"), 1009, "frame too large")
                    return False

        classified = self.hub.classify(data)

        if classified.protocol == "chunk/1":
            frame = self.chunker.feed(classified.frame)
            err = self.chunker.pop_error()
            if err is not None:
                await self._fail(KuukiError(err["code"], err["message"]), int(err["close_code"]), err["message"])
                return False
            if frame is None:
                return True  # wait for more chunks
            try:
                frame_size = len(json.dumps(frame, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            except Exception:
                await self._fail(KuukiError("protocol_error", "frame is not serializable"), 1002, "protocol error")
                return False
            if frame_size > self.hub.limits["max_payload_bytes"]:
                await self._fail(KuukiError("payload_too_large", "chunked frame too large"), 1009, "frame too large")
                return False
            classified = self.hub.classify(frame)
            if classified.protocol == "chunk/1":
                await self._fail(KuukiError("protocol_error", "nested chunk envelope"), 1002, "protocol error")
                return False

        # Alpha / custom protocol handler (registered via register_protocol).
        ext = self.hub.classifier.extension_for(classified.protocol)
        if ext is not None:
            if ext.source is not None and ext.source != self.source:
                await self._fail(KuukiError("protocol_error", "protocol not allowed on this source"),
                                 1002, "protocol error")
                return False
            try:
                result = ext.handler(self, classified.frame, self.meta)
                if inspect.isawaitable(result):
                    result = await result
                if result is not None:
                    await self.send_raw(result)
            except Exception:
                log.exception("alpha protocol handler failed: %s", classified.protocol)
                if self.link_mode:
                    await self._fail(KuukiError("internal", "handler failed"), 1011, "internal error")
                    return False
            return True

        if classified.protocol == "link/1":
            session = self._ensure_session()
            try:
                await session.handle_frame(classified.frame)
            except SessionClose as sc:
                await session.emit(close_frame(sc.code, sc.reason))
                await self._call_transport_close()
                return False
            except Exception:
                log.exception("session handling failed")
                await self._fail(KuukiError("internal", "internal error"), 1011, "internal error")
                return False
            return True

        if classified.protocol == "binary":
            if self.link_mode:
                await self._fail(KuukiError("protocol_error", "binary frames unsupported"), 1002, "binary unsupported")
                return False
            return True

        if classified.protocol == "legacy/peerjs":
            if self.link_mode:
                await self._fail(KuukiError("protocol_error", "legacy PeerJS protocol unsupported; use v2 page"),
                                 1002, "legacy protocol unsupported")
                return False
            return True

        # invalid
        if self.link_mode:
            await self._fail(KuukiError("protocol_error", classified.reason or "invalid frame"),
                             1002, classified.reason or "invalid frame")
            return False
        log.warning("ignored invalid alpha frame from %s/%s: %s",
                    self.source, self.connection_id, classified.reason)
        return True

    async def _loop(self) -> None:
        auth_deadline = self.created_at + self.hub.limits["auth_timeout_ms"] / 1000.0
        last_ping = time.monotonic()
        try:
            while not self.closed:
                if self._overflowed:
                    await self._fail(KuukiError("overloaded", "ingress queue overflow", retryable=True),
                                     1013, "queue overflow")
                    break
                now = time.monotonic()
                if self.link_mode and (self.session is None or not self.session.authenticated):
                    if now >= auth_deadline:
                        session = self._ensure_session()
                        await session.emit(error_frame(None, KuukiError("unauthorized", "auth timeout")))
                        await session.emit(close_frame(1008, "auth timeout"))
                        await self._call_transport_close()
                        break
                if self.session is not None and self.session.authenticated:
                    if now - last_ping >= self.hub.limits["ping_interval_ms"] / 1000.0:
                        last_ping = now
                        await self.session.send_ping()
                    if now - self.session.last_seen > self.hub.limits["idle_timeout_ms"] / 1000.0:
                        await self.session.emit(close_frame(1001, "idle timeout"))
                        await self._call_transport_close()
                        break

                try:
                    data = await asyncio.wait_for(self._queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                if data is _CHANNEL_STOP:
                    break
                keep_going = await self._handle_data(data)
                if not keep_going:
                    break
        finally:
            if self.session is not None:
                await self.session.close()
            self.closed = True
            self.hub._forget_channel(self)