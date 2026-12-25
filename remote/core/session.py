"""Per-WebSocket-connection Link v1 session."""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
import time
from typing import Any, Awaitable, Callable

from .errors import KuukiError, SessionClose
from .protocol import (
    DEFAULT_LIMITS,
    PROTOCOL,
    SERVER_INFO,
    V,
    close_frame,
    error_frame,
    is_int,
    is_number,
    now_ms,
    ok_frame,
    validate_envelope,
)
from .schema import Router

log = logging.getLogger("kuuki.agent.session")
Sender = Callable[[dict[str, Any]], Awaitable[None]]


class LinkSession:
    def __init__(
        self,
        *,
        token: str,
        token_required: bool,
        router: Router,
        coordinator: Any,
        send: Sender,
        session_id: str | None = None,
    ) -> None:
        self.session_id = session_id or f"s-{secrets.token_hex(4)}"
        self.token = token
        self.token_required = token_required
        self.router = router
        self.coordinator = coordinator
        self._send = send
        self._send_lock = asyncio.Lock()
        self.authenticated = False
        self.closed = False
        self.last_seen = time.monotonic()
        self.inflight: dict[int, asyncio.Task[Any]] = {}
        self.limits: dict[str, Any] = dict(DEFAULT_LIMITS)

    async def emit(self, frame: dict[str, Any]) -> None:
        if self.closed:
            return
        async with self._send_lock:
            try:
                await self._send(frame)
            except Exception:
                # Transport lost; cleanup happens on the read loop exit.
                self.closed = True

    async def send_ping(self) -> None:
        await self.emit({"v": V, "k": "ping", "ts": now_ms()})

    async def send_close(self, code: int, reason: str) -> None:
        if self.closed:
            return
        await self.emit(close_frame(code, reason))
        self.closed = True

    def _verify_token(self, presented: Any) -> bool:
        if not self.token_required:
            return True
        if not isinstance(presented, str):
            return False
        return hmac.compare_digest(presented.encode("utf-8"), self.token.encode("utf-8"))

    async def handle_frame(self, frame: Any) -> None:
        self.last_seen = time.monotonic()
        try:
            frame = validate_envelope(frame)
        except KuukiError as err:
            request_id = frame.get("id") if isinstance(frame, dict) else None
            await self.emit(error_frame(request_id, err))
            raise SessionClose(1002, err.message)

        kind = frame["k"]
        if kind == "auth":
            await self._handle_auth(frame)
            return
        if not self.authenticated:
            request_id = frame.get("id")
            await self.emit(error_frame(request_id, KuukiError("unauthorized", "auth must be the first frame")))
            raise SessionClose(1008, "unauthorized")

        if kind == "req":
            await self._accept_request(frame)
        elif kind == "cancel":
            self._cancel(frame)
        elif kind == "ping":
            pong: dict[str, Any] = {"v": V, "k": "pong", "ts": frame.get("ts")}
            if "seq" in frame:
                pong["seq"] = frame["seq"]
            await self.emit(pong)
        elif kind == "pong":
            pass
        elif kind == "close":
            raw_code = frame.get("code", 1000)
            code = raw_code if is_int(raw_code) and 1000 <= raw_code <= 4999 else 1000
            raise SessionClose(code, str(frame.get("reason", "normal"))[:200])
        elif kind == "goaway":
            raise SessionClose(1001, "remote requested goaway")
        else:
            await self.emit(error_frame(frame.get("id"), KuukiError("protocol_error", f"unexpected frame kind: {kind}")))
            raise SessionClose(1002, f"unexpected frame kind: {kind}")

    async def _handle_auth(self, frame: dict[str, Any]) -> None:
        request_id = frame.get("id")
        if self.authenticated:
            err = KuukiError("protocol_error", "duplicate auth")
            await self.emit(error_frame(request_id, err))
            raise SessionClose(1002, err.message)
        if not is_int(request_id):
            raise SessionClose(1002, "auth frame requires integer id")
        if frame.get("protocol") != PROTOCOL:
            err = KuukiError("protocol_error", f"unsupported protocol {frame.get('protocol')!r}")
            await self.emit(error_frame(request_id, err))
            raise SessionClose(1002, err.message)
        if not self._verify_token(frame.get("token")):
            err = KuukiError("unauthorized", "invalid or missing token")
            await self.emit(error_frame(request_id, err))
            raise SessionClose(1008, "unauthorized")

        client_limits = frame.get("limits")
        if isinstance(client_limits, dict):
            requested = client_limits.get("max_frame_bytes")
            if is_number(requested) and requested > 0:
                self.limits["max_frame_bytes"] = min(
                    int(self.limits["max_frame_bytes"]), max(16384, int(requested))
                )
        self.authenticated = True
        await self.emit(ok_frame(request_id, {
            "session": self.session_id,
            "protocol": PROTOCOL,
            "server": SERVER_INFO,
            "limits": self.limits,
        }))

    async def _accept_request(self, frame: dict[str, Any]) -> None:
        request_id = frame.get("id")
        if not is_int(request_id):
            await self.emit(error_frame(request_id, KuukiError("bad_request", "req requires integer id")))
            return
        if abs(request_id) > (1 << 63) - 1:
            await self.emit(error_frame(request_id, KuukiError("bad_request", "req id is out of range")))
            return
        if request_id in self.inflight:
            await self.emit(error_frame(request_id, KuukiError("bad_request", "duplicate request id")))
            return
        if frame.get("batch") is not None:
            # Batch is a Link-level concept; keep it explicit rather than silently wrong.
            await self.emit(error_frame(request_id, KuukiError("unsupported", "batch is not supported on this endpoint")))
            return
        op = frame.get("op")
        if not isinstance(op, str) or not op:
            await self.emit(error_frame(request_id, KuukiError("bad_request", "req.op must be a non-empty string")))
            return
        if len(self.inflight) >= int(self.limits["max_inflight_requests"]):
            await self.emit(error_frame(request_id, KuukiError("overloaded", "too many in-flight requests", retryable=True)))
            return
        deadline_ms = frame.get("deadline_ms", 30000)
        max_deadline = float(self.limits.get("max_deadline_ms", 60000))
        if not is_number(deadline_ms) or deadline_ms <= 0:
            await self.emit(error_frame(request_id, KuukiError("bad_request", "deadline_ms must be a positive number")))
            return
        if float(deadline_ms) > max_deadline:
            await self.emit(error_frame(request_id, KuukiError(
                "bad_request", f"deadline_ms must be <= {int(max_deadline)}",
            )))
            return
        args = frame.get("args", {})
        task = asyncio.create_task(self._run_request(request_id, op, args, float(deadline_ms)))
        self.inflight[request_id] = task
        task.add_done_callback(lambda _t, rid=request_id: self.inflight.pop(rid, None))

    async def _run_request(self, request_id: int, op: str, args: Any, deadline_ms: float) -> None:
        try:
            result = await asyncio.wait_for(
                self.router.dispatch(op, args, session_id=self.session_id),
                timeout=deadline_ms / 1000.0,
            )
            await self.emit(ok_frame(request_id, result))
        except asyncio.TimeoutError:
            await self.emit(error_frame(request_id, KuukiError("timeout", f"{op} timed out")))
        except asyncio.CancelledError:
            if not self.closed:
                await self.emit(error_frame(request_id, KuukiError("cancelled", f"{op} cancelled")))
            raise
        except KuukiError as err:
            await self.emit(error_frame(request_id, err))
        except Exception:  # noqa: BLE001
            log.exception("request %s %s failed", request_id, op)
            await self.emit(error_frame(request_id, KuukiError("internal", f"{op} failed")))

    def _cancel(self, frame: dict[str, Any]) -> None:
        request_id = frame.get("id")
        if not is_int(request_id):
            return
        task = self.inflight.get(request_id)
        if task is not None and not task.done():
            task.cancel()

    async def close(self) -> None:
        self.closed = True
        tasks = list(self.inflight.values())
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.inflight.clear()
        try:
            await self.coordinator.release_session(self.session_id)
        except Exception:
            log.exception("release_session failed for %s", self.session_id)