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

为什么显式列一堆 hiddenimports: 下面这些 import 在函数体内，PyInstaller 静态分析
看不到；漏掉的表现是 exe --selftest 通过、真正连 broker 或按键/粘贴时才炸:
  1. remote/transports/peerjs/adapter.py -> peerjs.enums / peerjs.peer
     (peerjs 是仓库里无 __init__.py 的命名空间包，collect_submodules 不可靠)
  2. remote/transports/peerjs/adapter.py -> remote.ice
  3. remote/app/cli.py -> qrcode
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

# peerjs fork: 无 __init__.py 的命名空间包，显式列全
peerjs_hidden = [
    "peerjs.api",
    "peerjs.baseconnection",
    "peerjs.dataconnection",
    "peerjs.enums",
    "peerjs.negotiator",
    "peerjs.peer",
    "peerjs.peerroom",
    "peerjs.servermessage",
    "peerjs.socket",
    "peerjs.util",
    "peerjs.ext.http_proxy",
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
webrtc_hidden = (
    _collect("aiortc")
    + _collect("aioice")
    + _collect("aiohttp")
    + av_stub_hidden
    + [
        "pyee",
        "pyee.asyncio",
        "dataclasses_json",
        "loguru",
        "yaml",
        "cryptography",
        "OpenSSL",
        "websockets",
        "websockets.legacy",
        "pylibsrtp",
    ]
)

# 屏幕 + 输入 + 二维码
platform_hidden = [
    "PIL",
    "PIL.Image",
    "PIL.ImageGrab",
    "PIL.ImageOps",
    "pynput",
    # pynput 的 win32 后端是运行期按平台选的，静态分析选不出来
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pynput._util.win32",
    "qrcode",
    "qrcode.image.pil",
    "qrcode.image.base",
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
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# ---- 体积压缩：剔除 pad 永远用不到的 Pillow 可选插件/编解码二进制 ----
# pad 只做屏幕抓取(ImageGrab) / 核心 resize / QR 矩形绘制，不打开 AVIF/WebP、
# 不用 FreeType 字体渲染、不用 ImageCms/ImageTk。PyInstaller 的 PIL 收集逻辑
# 会把 site-packages/PIL 下全部扩展模块带进来，这里按文件名显式过滤，省约 6MB
# 压缩后体积（_avif 一个就 7.5MB 未压缩）。(本地已用 import blocker 验证截图/缩放/QR 正常)
_SKIP_PIL_BINARIES = {"_avif", "_imagingft", "_imagingcms", "_imagingtk", "_webp"}


def _keep_binary(entry):
    dest = str(entry[0]).replace("\\", "/")
    parts = dest.split("/")
    if len(parts) >= 2 and parts[-2].upper() == "PIL":
        stem = parts[-1].split(".")[0]
        if stem in _SKIP_PIL_BINARIES:
            return False
    return True


a.binaries = [entry for entry in a.binaries if _keep_binary(entry)]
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