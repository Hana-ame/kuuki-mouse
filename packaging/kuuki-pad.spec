# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec —— 构建 v2 受控端 ``kuuki-pad.exe`` (仅 Windows)。

定位: feat/peerjs-ingress-v2 的 pad 受控端 (``python -m remote.app``)。
控制端默认是 GitHub Pages 手机 Web；``--addr`` 本地 HTTP+WS 页面与 GitHub Pages
共用仓库 ``web/`` 静态树，因此把 ``web/`` 一起打进包，默认不监听任何端口。

为什么是 onedir: aiortc / av 带大量 DLL，onefile 每次启动都解压到临时目录，
冷启动慢且容易被杀软拦截；onedir 解压即用。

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

from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

# SPECPATH 由 PyInstaller 注入，指向 packaging/；仓库根是上一级。
ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))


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

# peerjs fork 拉进来的 WebRTC 栈
webrtc_hidden = (
    _collect("aiortc")
    + _collect("av")
    + _collect("aioice")
    + _collect("aiohttp")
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

binaries = _libs("av") + _libs("aiortc") + _libs("aioice") + _libs("pylibsrtp")
datas = (
    _data("av")
    + _data("aiortc")
    # --addr 本地 HTTP+WS 页面直接复用 GitHub Pages 的 web/ 静态树
    + [(os.path.join(ROOT, "web"), "web")]
)

a = Analysis(
    [os.path.join(SPECPATH, "pad_entry.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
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