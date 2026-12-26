# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec —— 构建 v2 受控端 ``kuuki-pad.exe`` (仅 Windows)。

定位: feat/peerjs-ingress-v2 的 pad 受控端 (``python -m remote.app``)。
控制端默认是 GitHub Pages 手机 Web；``--addr`` 本地 HTTP+WS 页面与 GitHub Pages
共用仓库 ``web/`` 静态树，因此把 ``web/`` 一起打进包，默认不监听任何端口。

为什么是 onedir: 除 PyAV 外的 WebRTC 依赖 (cryptography/pylibsrtp 等) 仍带原生扩展，
onefile 每次启动都解压到临时目录，冷启动慢且容易被杀软拦截；onedir 解压即用。

为什么用 packaging/slim_av: aiortc 在 import 时无条件 import PyAV (av)，但 kuuki-pad
只用 WebRTC DataChannel，从不收发音视频。这里把精简的 ``av`` stub 放到 pathex 最前面
替代真实 PyAV，剔除 av.libs 下约 29 MiB 的 FFmpeg DLL；任何媒体 codec 调用都会显式报错。

为什么用 hookspath: 除空覆盖 hook-av 外，还用 packaging/pyinstaller_hooks 覆盖
hook-websockets（只收 asyncio 客户端）、hook-pynput（只收 win32 后端）、
hook-dns.rdata（aioice mDNS 只用 GenericRdata，不需要收集 ~100 个 rdtypes）。

为什么显式列一堆 hiddenimports: 下面这些 import 在函数体内，PyInstaller 静态分析
看不到；漏掉的表现是 exe --selftest 通过、真正连 broker 或按键/粘贴时才炸:
  1. remote/transports/peerjs/adapter.py -> peerjs.enums / peerjs.peer
     (peerjs 是仓库里无 __init__.py 的命名空间包，collect_submodules 不可靠)
  2. remote/transports/peerjs/adapter.py -> remote.ice
  3. remote/app/cli.py -> qrcode (PNG 由 remote.app.qr_png 用标准库写，不需要 PIL)
  4. remote/app/bootstrap.py -> remote.modules.*.win32 (pynput / ctypes 后端)

构建::

    pyinstaller packaging/kuuki-pad.spec --noconfirm --distpath dist --workpath build/pad
"""

import os
import re

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

# SPECPATH 由 PyInstaller 注入，指向 packaging/；仓库根是上一级。
ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))
SLIM_AV_DIR = os.path.join(SPECPATH, "slim_av")


def _collect(name):
    try:
        return collect_submodules(name)
    except Exception:  # noqa: BLE001 - 构建期尽力而为
        return []


def _libs(name):
    try:
        return collect_dynamic_libs(name)
    except Exception:  # noqa: BLE001
        return []


def _data(name):
    try:
        return collect_data_files(name)
    except Exception:  # noqa: BLE001
        return []


# 只收 v2 运行链用到的 remote 子包，避免把 legacy grpc/ws 的依赖拖进来。
project_hidden = (
    _collect("remote.app")
    + _collect("remote.core")
    + _collect("remote.modules")
    + _collect("remote.transports.peerjs")
    + _collect("remote.transports.ws")
    + [
        # 函数体内 import，静态分析抓不到
        "remote.ice",
    ]
)

# peerjs fork: 无 __init__.py 的命名空间包，显式列全（不含 CLI 示例 peerroom / http_proxy）
peerjs_hidden = [
    "peerjs.api",
    "peerjs.baseconnection",
    "peerjs.dataconnection",
    "peerjs.enums",
    "peerjs.negotiator",
    "peerjs.peer",
    "peerjs.servermessage",
    "peerjs.socket",
    "peerjs.util",
]

# aiortc 在 import 期就会 import av；pathex 里的 packaging/slim_av 提供
# DataChannel-only 的 av stub，阻止 PyInstaller 收集 site-packages 的真实 PyAV/FFmpeg。
av_stub_hidden = [
    "av",
    "av.container",
    "av.frame",
    "av.logging",
    "av.packet",
    "av.audio",
    "av.audio.codeccontext",
    "av.audio.stream",
    "av.video",
    "av.video.codeccontext",
    "av.video.frame",
    "av.video.stream",
]

# peerjs fork 拉进来的 WebRTC 栈
# - aiortc: 只收核心，不要 contrib（media/signaling 是示例/测试用途）
# - aiohttp: peerjs.api 需要客户端；--addr 本地页需要 web。不再 collect_submodules，
#   避免顺带拖入 aiohttp.test_utils / worker / pytest_plugin（以及 unittest）。
# - pylibsrtp 是 CFFI 扩展：只保留编译好的 _cffi_backend，不需要纯 Python cffi/pycparser。
webrtc_hidden = (
    [m for m in _collect("aiortc") if not m.startswith("aiortc.contrib")]
    + _collect("aioice")
    + av_stub_hidden
    + [
        "aiohttp",
        "aiohttp.web",
        "pyee",
        "pyee.asyncio",
        "dataclasses_json",
        "cryptography",
        "OpenSSL",
        "websockets",
        "pylibsrtp",
        "_cffi_backend",
    ]
)

# 输入 + 二维码（pad 只用标准库写 QR PNG，不依赖 Pillow；Web 静态资源在 datas）
platform_hidden = [
    "pynput",
    # pynput 的 win32 后端是运行期按平台选的，静态分析选不出来
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pynput._util.win32",
    "qrcode",
]

hiddenimports = list(
    dict.fromkeys(
        project_hidden + peerjs_hidden + webrtc_hidden + platform_hidden
    )
)

binaries = _libs("aiortc") + _libs("aioice") + _libs("pylibsrtp")
datas = (
    _data("aiortc")
    # --addr 本地 HTTP+WS 页面直接复用 GitHub Pages 的 web/ 静态树
    + [(os.path.join(ROOT, "web"), "web")]
)

a = Analysis(
    [os.path.join(SPECPATH, "pad_entry.py")],
    # 必须把 slim_av 放在最前：aiortc 的 av import 会解析到 stub，而不是已安装的 PyAV。
    pathex=[SLIM_AV_DIR, ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    # 覆盖 hooks-contrib 的 hook-av.py（否则它会把真实 site-packages/av.libs 全收进来）
    hookspath=[os.path.join(SPECPATH, "pyinstaller_hooks")],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "tkinter",
        "IPython",
        "notebook",
        # legacy 受控端的可选传输，v2 控制台程序不启动它们
        "grpc",
        "google.protobuf",
        # pad 的二维码用标准库写 PNG；旧版截屏模块也不进 pad
        "PIL",
        "qrcode.image.pil",
        "qrcode.image.styledpil",
        "qrcode.image.styles.colormasks",
        "qrcode.image.styles.moduledrawers.pil",
        # 不再从包根 eager import legacy remote 模块
        "remote.calibrate",
        "remote.errors",
        "remote.input",
        "remote.monitor",
        "remote.ocr",
        "remote.op_registry",
        "remote.ops",
        "remote.params",
        "remote.screen",
        "remote.service",
        "remote.toast",
        "remote.vision",
        "remote.window",
        # 未使用的构建/打包运行时（避免 cffi -> setuptools -> pydoc_data 链）
        "cffi",
        "pycparser",
        "setuptools",
        "pkg_resources",
        "_distutils_hack",
        "distutils",
        "packaging",
        "pydoc",
        "pydoc_data",
        "unittest",
        # 只有 peerjs CLI 示例才用的旁路依赖
        "peerjs.ext.http_proxy",
        "peerjs.peerroom",
        "loguru",
        "yaml",
        "aiortc.contrib",
        # pynput 非 Windows 后端
        "pynput.keyboard._xorg",
        "pynput.keyboard._darwin",
        "pynput.keyboard._uinput",
        "pynput.keyboard._dummy",
        "pynput.mouse._xorg",
        "pynput.mouse._darwin",
        "pynput.mouse._dummy",
        "pynput._util.xorg",
        "pynput._util.xorg_keysyms",
        "pynput._util.darwin",
        "pynput._util.darwin_vks",
        "pynput._util.uinput",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# Belt-and-suspenders: even if a hook still tries to inject PyAV/FFmpeg, drop it.
_AV_DLL_RE = re.compile(
    r"^(avcodec|avdevice|avfilter|avformat|avutil|swresample|swscale).*\.(dll|pyd)$",
    re.IGNORECASE,
)


def _keep_av(entry):
    dest = str(entry[0]).replace("\\", "/")
    parts = dest.split("/")
    if "av.libs" in parts:
        return False
    return not _AV_DLL_RE.match(parts[-1])


a.binaries = [entry for entry in a.binaries if _keep_av(entry)]
a.datas = [entry for entry in a.datas if _keep_av(entry)]

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="kuuki-pad",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,  # 受控端是命令行程序: 要 QR/日志输出，要 Ctrl+C 停
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="kuuki-pad",
)