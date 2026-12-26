"""CLI entrypoint: python -m remote.app — console pad controlled end.

Default: PeerJS only. No local HTTP server, no local WebSocket listener, no
port to open. The phone page is hosted on GitHub Pages and connects directly
to this process through the public PeerJS broker + WebRTC DataChannel.

Optional WS: pass ``--addr HOST:PORT`` to also open a local HTTP+WS listener on
that address. The same port serves the current ``web/`` phone page over HTTP
and Link v1 over ``/ws``; its connections join the same MultiSourceIngress and
classifier as PeerJS. Without ``--addr`` WS stays off.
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


def _av_stub_active() -> bool:
    """Import aiortc (and its av dependency) and report whether the slim stub is loaded.

    Also serves as a packaged-build smoke test: if the wheel/PYZ is missing any
    stub module that aiortc imports, --selftest fails instead of only failing
    when someone tries to start PeerJS.
    """
    import aiortc  # noqa: F401
    import av

    return bool(getattr(av, "__kuuki_av_stub__", False))


def gen_room_code() -> str:
    return "".join(secrets.choice(ROOM_ALPHABET) for _ in range(ROOM_LEN))


def _qr_png_selftest() -> bool:
    """Exercise the stdlib QR PNG renderer without touching Pillow or disk."""
    import qrcode

    from .qr_png import PNG_SIGNATURE, qr_png_bytes

    qr = qrcode.QRCode(border=2, box_size=4)
    qr.add_data(pair_url("SELFTEST", "token"))
    qr.make(fit=True)
    data = qr_png_bytes(qr)
    return data.startswith(PNG_SIGNATURE) and data.endswith(b"IEND" + b"\xae\x42\x60\x82")


def pair_url(room: str, token: str | None) -> str:
    """GitHub Pages URL with room code and token in the fragment (never sent to server)."""
    base = f"{PAGE_URL}#/{room}"
    if token:
        return base + "?token=" + quote(token, safe="")
    return base


def parse_ws_addr(value: str) -> tuple[str, int]:
    """Parse ``--addr HOST:PORT`` (also accepts ``:PORT`` / IPv6 ``[::1]:PORT``)."""
    text = str(value or "").strip()
    if not text:
        raise ValueError("--addr 不能为空，格式应为 HOST:PORT")
    if text.startswith("["):
        end = text.find("]")
        if end < 0 or end + 1 >= len(text) or text[end + 1] != ":":
            raise ValueError("--addr IPv6 格式应为 [地址]:端口")
        host, port_text = text[1:end], text[end + 2:]
    elif ":" in text:
        host, _, port_text = text.rpartition(":")
        host = host.strip() or "0.0.0.0"
    elif text.isdigit():
        host, port_text = "127.0.0.1", text
    else:
        raise ValueError("--addr 格式应为 HOST:PORT（例如 127.0.0.1:8788）")
    if not host or any(ch.isspace() for ch in host):
        raise ValueError("--addr 的主机地址无效")
    try:
        port = int(port_text)
    except (TypeError, ValueError):
        raise ValueError("--addr 的端口不是整数") from None
    if not 1 <= port <= 65535:
        raise ValueError("--addr 的端口必须在 1..65535")
    return host, port


def _ws_addr_arg(value: str) -> tuple[str, int]:
    try:
        return parse_ws_addr(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from None


def ws_pair_url(host: str, port: int, room: str, token: str | None) -> str:
    """Local HTTP page URL (same origin also serves /ws)."""
    shown = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    if ":" in shown and not shown.startswith("["):
        shown = f"[{shown}]"
    base = f"http://{shown}:{port}/#/{room}"
    if token:
        return base + "?token=" + quote(token, safe="")
    return base


def print_pairing(
    url: str,
    room: str,
    peer_id: str,
    config: AppConfig,
    *,
    peer_ready: bool = True,
    ws_url: str | None = None,
) -> None:
    print("\n" + "=" * 60, flush=True)
    if ws_url:
        print("kuuki-mouse 手机鼠标 pad 已启动 (PeerJS 主通道 + 本地 HTTP/WS)", flush=True)
    else:
        print("kuuki-mouse 手机鼠标 pad 已启动 (PeerJS · 无本机 HTTP 监听)", flush=True)
    if peer_ready:
        print(f"PeerJS ID : {peer_id} (公开 broker 0.peerjs.com)", flush=True)
        print(f"房间码    : {room}", flush=True)
        print(f"手机打开  : {url}", flush=True)
    else:
        print("PeerJS    : 当前未注册/离线（仅本地 HTTP/WS 可用）", flush=True)
    if ws_url:
        print(f"本地 WS   : {config.ws_host}:{config.ws_port} (同端口 HTTP 页面 + /ws)", flush=True)
        print(f"本机打开  : {ws_url}", flush=True)
    print("=" * 60, flush=True)
    if not config.qr:
        return
    qr_target = url if peer_ready else ws_url
    if not qr_target:
        return
    try:
        import qrcode

        from .qr_png import write_qr_png

        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(qr_target)
        qr.make(fit=True)
        out = Path(config.qr_file).resolve()
        write_qr_png(qr, out)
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
        description="kuuki-mouse 手机控制端 (受控端控制台程序：默认 PeerJS，不监听任何本机端口；仅 --addr 时额外开启本地 HTTP+WS)",
    )
    p.add_argument("--room", default=None, help="房间码（默认随机 10 位；PeerJS ID = kuuki-mouse-<房间码>）")
    p.add_argument("--token", default=None, help="固定 token（默认每次启动随机生成）")
    p.add_argument("--peer-prefix", default=DEFAULT_PEER_PREFIX, help="PeerJS id 前缀（默认 kuuki-mouse）")
    p.add_argument(
        "--addr", type=_ws_addr_arg, default=None, metavar="HOST:PORT",
        help="显式开启本地 HTTP+WS 通道并监听此地址（同端口同时 serve 手机页与 /ws）；默认不传=只开 PeerJS、不监听端口",
    )
    p.add_argument("--no-qr", action="store_true", help="不打印/保存二维码")
    p.add_argument("--qr-file", default="pair_pad.png", help="二维码 PNG 输出路径")
    p.add_argument("--selftest", action="store_true", help="只做离线信息输出，不连 broker")
    return p.parse_args(argv)


def make_config(args: argparse.Namespace) -> AppConfig:
    room = (args.room or "").strip().upper() or gen_room_code()
    token = (args.token or "").strip() or secrets.token_urlsafe(24)
    addr = getattr(args, "addr", None)
    ws_host, ws_port = addr if addr else (None, None)
    return AppConfig(
        room=room,
        token=token,
        token_required=True,
        peer_prefix=args.peer_prefix,
        qr=not args.no_qr,
        qr_file=args.qr_file,
        ws_host=ws_host,
        ws_port=ws_port,
    )


async def serve(
    config: AppConfig,
    transport: PeerJsPadTransport,
    ws_transport: WsPadTransport | None = None,
) -> int:
    ws_url = None
    if ws_transport is not None:
        try:
            await ws_transport.start()
        except Exception as exc:
            print(
                f"本地 HTTP+WS 监听失败 ({config.ws_host}:{config.ws_port}): {exc}",
                file=sys.stderr, flush=True,
            )
            await transport.close()
            return 2
        ws_url = ws_pair_url(config.ws_host, config.ws_port, config.room, config.token)
    failed_task = None
    rc = 0
    try:
        await transport.start()
        print(f"正在通过 PeerJS 公开 broker 注册 {transport.peer_id} …", flush=True)
        ready = await transport.wait_ready(timeout=25.0)
        if not ready:
            detail = f" ({transport.last_error})" if transport.last_error else ""
            if ws_transport is None:
                print(
                    f"PeerJS 注册失败或超时{detail}；检查网络/0.peerjs.com，或换一个 --room",
                    file=sys.stderr, flush=True,
                )
                rc = 2
                return rc
            print(
                f"PeerJS 注册失败或超时{detail}；本地 HTTP/WS 仍继续运行",
                file=sys.stderr, flush=True,
            )
        url = pair_url(config.room, config.token)
        print_pairing(url, config.room, transport.peer_id, config, peer_ready=ready, ws_url=ws_url)
        if not ready:
            await asyncio.Event().wait()
        failed_task = asyncio.create_task(transport.wait_failed())
        await failed_task
        detail = f" ({transport.last_error})" if transport.last_error else ""
        print(f"PeerJS 注册失败或超时{detail}；检查网络/0.peerjs.com，或换一个 --room", file=sys.stderr, flush=True)
        if ws_transport is None:
            rc = 2
            return rc
        print("PeerJS 通道失效；本地 HTTP/WS 继续运行", file=sys.stderr, flush=True)
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        if failed_task is not None and not failed_task.done():
            failed_task.cancel()
            try:
                await failed_task
            except (asyncio.CancelledError, Exception):
                pass
        if ws_transport is not None:
            try:
                await ws_transport.stop()
            except Exception:
                pass
        await transport.close()
        release_all = getattr(transport.coordinator, "release_all", None)
        if callable(release_all):
            try:
                await release_all()
            except Exception:
                pass
        cleanup_qr_file(config)
    return rc


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = parse_args(argv)
    config = make_config(args)
    runtime = build_runtime()
    transport = PeerJsPadTransport(config, runtime.router, runtime.coordinator)
    ws_transport = None
    if config.ws_host:
        from remote.transports.ws import WsPadTransport

        ws_transport = WsPadTransport(
            config, runtime.router, runtime.coordinator, ingress=transport.ingress,
        )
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
            "listening_socket": ws_transport is not None,
            "ws_addr": (
                f"{config.ws_host}:{config.ws_port}" if ws_transport is not None else None
            ),
            "ws_url": (
                ws_pair_url(config.ws_host, config.ws_port, config.room, config.token)
                if ws_transport is not None else None
            ),
            "ingress": transport.ingress.describe(),
            "av_stub": _av_stub_active(),
            "qr_png": _qr_png_selftest(),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    try:
        return asyncio.run(serve(config, transport, ws_transport))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())