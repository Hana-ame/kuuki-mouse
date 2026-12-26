"""CLI entrypoint: python -m remote.app — console pad controlled end over PeerJS.

No local HTTP server, no local WebSocket listener, no port to open. The phone
page is hosted on GitHub Pages and connects directly to this process through
the public PeerJS broker + WebRTC DataChannel.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import secrets
import sys
from pathlib import Path
from urllib.parse import quote

from .bootstrap import build_runtime
from .config import AppConfig
from remote.transports.peerjs import PeerJsPadTransport

DEFAULT_PEER_PREFIX = "kuuki-mouse"
PAGE_URL = "https://hana-ame.github.io/kuuki-mouse/v2/"
ROOM_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
ROOM_LEN = 10


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def gen_room_code() -> str:
    return "".join(secrets.choice(ROOM_ALPHABET) for _ in range(ROOM_LEN))


def pair_url(room: str, token: str | None) -> str:
    """GitHub Pages URL with room code and token in the fragment (never sent to server)."""
    base = f"{PAGE_URL}#/{room}"
    if token:
        return base + "?token=" + quote(token, safe="")
    return base


def print_pairing(url: str, room: str, peer_id: str, config: AppConfig) -> None:
    print("\n" + "=" * 60, flush=True)
    print("kuuki-mouse 手机鼠标 pad 已启动 (PeerJS · 无本机 HTTP 监听)", flush=True)
    print(f"PeerJS ID : {peer_id} (公开 broker 0.peerjs.com)", flush=True)
    print(f"房间码    : {room}", flush=True)
    print(f"手机打开  : {url}", flush=True)
    print("=" * 60, flush=True)
    if not config.qr:
        return
    try:
        import qrcode

        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(url)
        qr.make(fit=True)
        out = Path(config.qr_file).resolve()
        qr.make_image().save(out)
        try:
            out.chmod(0o600)
        except Exception:
            pass
        print(f"二维码图片: {out}", flush=True)
        print("注意：二维码含访问 token，请勿分享；服务退出时会自动删除该图片。", flush=True)
        try:
            qr.print_ascii(tty=False)
        except Exception:
            pass
    except Exception as exc:  # pragma: no cover - optional display aid
        print(f"(二维码生成失败: {exc})", flush=True)


def cleanup_qr_file(config: AppConfig) -> None:
    if not config.qr:
        return
    try:
        Path(config.qr_file).unlink()
    except FileNotFoundError:
        pass
    except Exception:
        pass


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m remote.app",
        description="kuuki-mouse 手机控制端 (受控端控制台程序：PeerJS/WebRTC，不监听任何本机端口)",
    )
    p.add_argument("--room", default=None, help="房间码（默认随机 10 位；PeerJS ID = kuuki-mouse-<房间码>）")
    p.add_argument("--token", default=None, help="固定 token（默认每次启动随机生成）")
    p.add_argument("--peer-prefix", default=DEFAULT_PEER_PREFIX, help="PeerJS id 前缀（默认 kuuki-mouse）")
    p.add_argument("--no-qr", action="store_true", help="不打印/保存二维码")
    p.add_argument("--qr-file", default="pair_pad.png", help="二维码 PNG 输出路径")
    p.add_argument("--selftest", action="store_true", help="只做离线信息输出，不连 broker")
    return p.parse_args(argv)


def make_config(args: argparse.Namespace) -> AppConfig:
    room = (args.room or "").strip().upper() or gen_room_code()
    token = (args.token or "").strip() or secrets.token_urlsafe(24)
    return AppConfig(
        room=room,
        token=token,
        token_required=True,
        peer_prefix=args.peer_prefix,
        qr=not args.no_qr,
        qr_file=args.qr_file,
    )


async def serve(config: AppConfig, transport: PeerJsPadTransport) -> int:
    await transport.start()
    print(f"正在通过 PeerJS 公开 broker 注册 {transport.peer_id} …", flush=True)
    if not await transport.wait_ready(timeout=25.0):
        detail = f" ({transport.last_error})" if transport.last_error else ""
        print(f"PeerJS 注册失败或超时{detail}；检查网络/0.peerjs.com，或换一个 --room", file=sys.stderr, flush=True)
        await transport.close()
        return 2
    url = pair_url(config.room, config.token)
    print_pairing(url, config.room, transport.peer_id, config)
    failed_task = asyncio.create_task(transport.wait_failed())
    try:
        await failed_task
        detail = f" ({transport.last_error})" if transport.last_error else ""
        print(f"PeerJS 注册失败或超时{detail}；检查网络/0.peerjs.com，或换一个 --room", file=sys.stderr, flush=True)
        return 2
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        if not failed_task.done():
            failed_task.cancel()
            try:
                await failed_task
            except (asyncio.CancelledError, Exception):
                pass
        await transport.close()
        release_all = getattr(transport.coordinator, "release_all", None)
        if callable(release_all):
            try:
                await release_all()
            except Exception:
                pass
        cleanup_qr_file(config)
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = parse_args(argv)
    config = make_config(args)
    runtime = build_runtime()
    transport = PeerJsPadTransport(config, runtime.router, runtime.coordinator)
    if args.selftest:
        info = {
            "service": "kuuki-agent-pad",
            "transport": "peerjs",
            "platform": sys.platform,
            "modules": runtime.modules,
            "ops": runtime.registry.names(),
            "ops_count": len(runtime.registry.names()),
            "peer_id": transport.peer_id,
            "room": config.room,
            "pair_url": pair_url(config.room, config.token),
            "listening_socket": False,
            "ingress": transport.ingress.describe(),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    try:
        return asyncio.run(serve(config, transport))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())