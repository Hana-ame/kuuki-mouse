"""Link v1 frame helpers and defaults shared by local WS transport."""
from __future__ import annotations

import math
import time
from typing import Any

from .errors import KuukiError

V = 1
PROTOCOL = 1
SERVER_INFO = {"name": "kuuki-agent", "version": "0.2.0-pad"}

# Local WS uses larger single frames than the 16 KiB PeerJS default because
# clipboard paste text is sent as one JSON string. Keep generous hard caps.
DEFAULT_LIMITS: dict[str, Any] = {
    "max_frame_bytes": 131072,
    "max_payload_bytes": 1048576,
    "max_auth_frame_bytes": 4096,
    "max_inflight_requests": 32,
    "max_deadline_ms": 60000,
    "max_channels": 12,
    "max_unauth_channels": 4,
    "max_channel_queue": 64,
    "max_chunk_parts": 1024,
    "max_chunk_chars": 4096,
    "max_chunk_pending_bytes": 1048576,
    "auth_timeout_ms": 10000,
    "ping_interval_ms": 15000,
    "idle_timeout_ms": 45000,
    "protocol": PROTOCOL,
}


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_number(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(float(value)))


def validate_envelope(frame: Any) -> dict[str, Any]:
    if not isinstance(frame, dict):
        raise KuukiError("protocol_error", "frame must be a JSON object")
    if not is_int(frame.get("v")) or frame.get("v") != V:
        raise KuukiError("protocol_error", "unsupported or missing v (expected 1)")
    kind = frame.get("k")
    if not isinstance(kind, str) or not kind:
        raise KuukiError("protocol_error", "missing frame kind k")
    return frame


def error_frame(request_id: Any, err: KuukiError) -> dict[str, Any]:
    return {"v": V, "k": "res", "id": request_id, "ok": False, "error": err.to_dict()}


def ok_frame(request_id: Any, result: Any) -> dict[str, Any]:
    # Never coerce falsy results (0 / False / "" / [] / null): result is kept verbatim.
    return {"v": V, "k": "res", "id": request_id, "ok": True, "result": result}


def close_frame(code: int = 1000, reason: str = "normal") -> dict[str, Any]:
    return {"v": V, "k": "close", "code": int(code), "reason": str(reason)}


def now_ms() -> int:
    return int(time.time() * 1000)