"""Unified error model for the new controlled-end core (Link v1 compatible)."""
from __future__ import annotations

from typing import Any

# Stable string code -> gRPC-style numeric code (see design §08).
ERROR_NUMS: dict[str, int] = {
    "cancelled": 1,
    "unknown": 2,
    "bad_request": 3,
    "timeout": 4,
    "not_found": 5,
    "already_exists": 6,
    "permission_denied": 7,
    "payload_too_large": 8,
    "resource_exhausted": 8,
    "overloaded": 8,
    "failed_precondition": 9,
    "aborted": 10,
    "out_of_range": 11,
    "unsupported": 12,
    "protocol_error": 13,
    "internal": 13,
    "unavailable": 14,
    "data_loss": 15,
    "disconnected": 14,
    "unauthorized": 16,
}


class KuukiError(Exception):
    """Expected, serializable failure with a stable code/message boundary."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
        num: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = bool(retryable)
        self.details = details
        self.num = ERROR_NUMS.get(code, 2) if num is None else int(num)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "code": self.code,
            "num": self.num,
            "message": self.message,
            "retryable": self.retryable,
        }
        # details is optional; keep explicit empty dict only when caller supplied it.
        if self.details is not None:
            data["details"] = self.details
        return data


class SessionClose(Exception):
    """Control-flow signal telling a transport to close the connection cleanly."""

    def __init__(self, code: int = 1000, reason: str = "normal") -> None:
        super().__init__(reason)
        self.code = int(code)
        self.reason = str(reason)