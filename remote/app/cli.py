"""CLI entrypoint: python -m remote.app — local HTTP+WS phone pad server."""
from __future__ import annotations

import argparse
import asyncio
import secrets
import socket
import sys
from pathlib import Path
from urllib.parse import quote

from .bootstrap import build_runtime
from .config import AppConfig
from remote.transports.ws import WsPadTransport

DEFAULT_PORT = 8788


def _utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def detect_lan_ip() -> str:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("10.255.255.255", 1))
        ip = probe.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        probe.close()
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


def pair_url(config: AppConfig, host_for_url: str, token: str | None) -> str:
    base = f"http://{host_for_url}:{config.port}/"
    if config.token_required and token:
        return base + "#token=" + quote(token, safe="")
    return base


def print_pairing(url: str, config: AppConfig, qr_file: str = "pair_pad.png") -> None:
    print("\n" + "=" * 52, flush=True)
    print("kuuki-mouse 手机鼠标 pad 已启动", flush=True)
    print(f"听地址 : {config.host}:{config.port}", flush=True)
    print(f"手机打开: {url}", flush=True)
    if config.token_required:
        print("token  : 已写入二维码 hash；也可手动从上一条 URL 复制", flush=True)
    print("=" * 52, flush=True)
    if not config.qr:
        return
    try:
        import qrcode
        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data(url)
        qr.make(fit=True)
        out = Path(qr_file).resolve()
        qr.make_image().save(out)
        print(f"二维码图片: {out}", flush=True)
        try:
            qr.print_ascii(tty=False)
        except Exception:
            pass
    except Exception as exc:  # pragma: no cover - optional display aid
        print(f"(二维码生成失败: {exc})", flush=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m remote.app",
        description="本机手机鼠标 pad: 本地 HTTP 托管手机页 + WebSocket Link v1 控制受控端",
    )
    p.add_argument("--host", default="0.0.0.0", help="监听地址 (默认 0.0.0.0 供手机局域网访问)")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"端口 (默认 {DEFAULT_PORT})")
    p.add_argument("--token", default=None, help="固定 token (默认每次启动随机 128-bit)")
    p.add_argument("--no-auth", action="store_true", help="关闭 token 认证 (仅允许绑回环地址)")
    p.add_argument("--advertise-ip", default=None, help="二维码使用的本机局域网 IP (默认自动探测)")
    p.add_argument("--no-qr", action="store_true", help="不打印/保存二维码")
    p.add_argument("--qr-file", default="pair_pad.png", help="二维码 PNG 输出路径")
    p.add_argument("--selftest", action="store_true", help="只做离线自检, 不启动监听/不动鼠标")
    return p.parse_args(argv)


def make_config(args: argparse.Namespace) -> AppConfig:
    token_required = not args.no_auth
    if not token_required and args.host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("拒绝: --no-auth 只能配合回环地址 (127.0.0.1/localhost), 否则必须 token")
    token = (args.token or "").strip()
    if token_required and not token:
        token = secrets.token_urlsafe(24)
    return AppConfig(
        host=args.host,
        port=int(args.port),
        token=token if token_required else "",
        token_required=token_required,
        advertise_ip=args.advertise_ip,
        qr=not args.no_qr,
        qr_file=args.qr_file,
    )


async def serve(config: AppConfig, transport: WsPadTransport) -> None:
    await transport.start()
    scheme_host = config.advertise_ip or detect_lan_ip()
    lan_url = pair_url(config, scheme_host, config.token)
    print_pairing(lan_url, config, qr_file=config.qr_file)
    if config.host in ("127.0.0.1", "localhost", "::1") and scheme_host != "127.0.0.1":
        local = pair_url(config, "127.0.0.1", config.token)
        print(f"本机也可打开: {local}", flush=True)
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await transport.stop()


def main(argv: list[str] | None = None) -> int:
    _utf8_stdio()
    args = parse_args(argv)
    config = make_config(args)
    runtime = build_runtime()
    transport = WsPadTransport(config, runtime.router, runtime.coordinator)
    if args.selftest:
        import json
        info = {
            "service": "kuuki-agent-pad",
            "platform": sys.platform,
            "modules": runtime.modules,
            "ops": runtime.registry.names(),
            "ops_count": len(runtime.registry.names()),
            "token_required": config.token_required,
            "lan_ip": detect_lan_ip(),
        }
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    try:
        asyncio.run(serve(config, transport))
    except OSError as exc:
        print(f"启动失败: {exc} (端口 {config.port} 是否被占用? 用 --port 换一个)", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())