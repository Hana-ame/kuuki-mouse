"""Runtime config for the local phone pad controlled end (PeerJS + optional WS)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class AppConfig:
    room: str = ""
    token: str | None = None
    token_required: bool = True
    peer_prefix: str = "kuuki-mouse"
    secure: bool = True
    peer_host: str | None = None
    peer_port: int | None = None
    peer_path: str | None = None
    ice_servers: Any = None
    qr: bool = True
    qr_file: str = "pair_pad.png"
    # Optional local HTTP+WS listener. None = disabled (default PeerJS-only).
    ws_host: str | None = None
    ws_port: int | None = None