"""检查 v2 ``kuuki-pad.exe`` 产物里运行期依赖是否真的打进去了。

读 PyInstaller 构建目录里的 PYZ-*.toc，不需要网络/桌面/真实输入。

用法::

    python packaging/check_pad_bundle.py build/pad/kuuki-pad

退出码: 0 全部命中 / 1 有缺失 / 2 读不出 TOC
"""

from __future__ import annotations

import argparse
import ast
import os
import pickle
import sys


REQUIRED = {
    "v2 核心": [
        "remote.app.cli",
        "remote.app.bootstrap",
        "remote.app.config",
        "remote.app.system_ops",
        "remote.app.qr_png",
        "remote.core.ingress",
        "remote.core.coordinator",
        "remote.core.router",
        "remote.core.schema",
        "remote.core.session",
        "remote.transports.peerjs.adapter",
        "remote.transports.ws.adapter",
        "remote.ice",
    ],
    "四大模块": [
        "remote.modules.mouse.win32",
        "remote.modules.keyboard.win32",
        "remote.modules.keyboard.keys",
        "remote.modules.clipboard.win32",
    ],
    "PeerJS": [
        "peerjs",
        "peerjs.api",
        "peerjs.dataconnection",
        "peerjs.enums",
        "peerjs.peer",
        "peerjs.socket",
        "peerjs.util",
    ],
    "WebRTC 栈": [
        "aiortc",
        "av",
        "av.audio.codeccontext",
        "av.video.codeccontext",
        "aioice",
        "pyee.asyncio",
        "aiohttp",
        "aiohttp.web",
        "websockets.asyncio.client",
        "pylibsrtp",
    ],
    "输入与二维码": [
        "pynput",
        "pynput.keyboard._win32",
        "pynput.mouse._win32",
        "qrcode",
        "qrcode.image.pure",
    ],
}

# 体积精简/隔离回归闸门：这些模块不应出现在 pad 的 PYZ 里。
FORBIDDEN = {
    "Pillow 已彻底移除": [
        "PIL",
        "PIL.Image",
        "PIL.ImageGrab",
        "PIL._imaging",
    ],
    "legacy remote 懒加载隔离": [
        "remote.service",
        "remote.screen",
        "remote.ocr",
        "remote.vision",
        "remote.calibrate",
        "remote.window",
        "remote.toast",
        "remote.monitor",
        "remote.ops",
        "remote.op_registry",
        "remote.params",
        "remote.input",
    ],
    "打包/编译运行时链": [
        "setuptools",
        "pkg_resources",
        "distutils",
        "_distutils_hack",
        "cffi",
        "pycparser",
        "packaging",
        "pydoc",
        "pydoc_data",
    ],
    "未用旁路/变体": [
        "unittest",
        "loguru",
        "yaml",
        "peerjs.ext.http_proxy",
        "peerjs.peerroom",
        "aiortc.contrib",
        "aiortc.contrib.media",
        "aiortc.contrib.signaling",
        "websockets.legacy",
        "websockets.sync",
        "websockets.trio",
        "qrcode.image.pil",
        "qrcode.image.styledpil",
        "qrcode.image.styles.colormasks",
        "qrcode.image.styles.moduledrawers.pil",
    ],
}


def find_toc(build_dir: str) -> str | None:
    if not os.path.isdir(build_dir):
        return None
    candidates = sorted(
        os.path.join(build_dir, name)
        for name in os.listdir(build_dir)
        if name.startswith("PYZ-") and name.endswith(".toc")
    )
    return candidates[-1] if candidates else None


def load_modules(toc_path: str) -> set[str]:
    raw = open(toc_path, encoding="utf-8", errors="replace").read()
    try:
        data = ast.literal_eval(raw)
    except Exception:  # noqa: BLE001
        data = pickle.loads(open(toc_path, "rb").read())
    entries = data[1] if isinstance(data, tuple) and len(data) > 1 else data
    names = set()
    for entry in entries:
        if isinstance(entry, (tuple, list)) and entry:
            names.add(str(entry[0]))
        elif isinstance(entry, str):
            names.add(entry)
    return names


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="检查 kuuki-pad PyInstaller 产物依赖")
    parser.add_argument(
        "build_dir",
        nargs="?",
        default=os.path.join("build", "pad", "kuuki-pad"),
        help="PyInstaller 构建中间目录 (含 PYZ-*.toc)",
    )
    args = parser.parse_args(argv)

    toc = find_toc(args.build_dir)
    if toc is None:
        print(f"找不到 PYZ-*.toc: {args.build_dir}", file=sys.stderr)
        return 2
    try:
        modules = load_modules(toc)
    except Exception as exc:  # noqa: BLE001
        print(f"读不出 {toc}: {exc}", file=sys.stderr)
        return 2

    missing_total: list[str] = []
    for group, names in REQUIRED.items():
        present = [n for n in names if n in modules]
        missing = [n for n in names if n not in modules]
        missing_total.extend(missing)
        flag = "ok  " if not missing else "MISS"
        print(f"  {flag} {group}: {len(present)}/{len(names)}")
        for name in missing:
            print(f"        缺 {name}")
    forbidden_hits: list[str] = []
    for group, names in FORBIDDEN.items():
        hits = [n for n in names if n in modules]
        forbidden_hits.extend(hits)
        flag = "ok  " if not hits else "BAD "
        print(f"  {flag} 不该进包 {group}: {len(hits)} 命中")
        for name in hits:
            print(f"        多 {name}")
    print(
        f"\n共 {len(modules)} 个模块; 结果: "
        f"{'PASS' if not missing_total and not forbidden_hits else 'FAIL'}"
    )
    return 0 if not missing_total and not forbidden_hits else 1


if __name__ == "__main__":
    raise SystemExit(main())