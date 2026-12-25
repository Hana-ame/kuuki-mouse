"""Runtime config for the local phone pad server."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class AppConfig:
    host: str = "0.0.0.0"
    port: int = 8788
    token: str | None = None
    token_required: bool = True
    advertise_ip: str | None = None
    qr: bool = True
    qr_file: str = "pair_pad.png"