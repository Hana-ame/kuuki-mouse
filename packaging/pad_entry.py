"""``kuuki-pad.exe`` 的 PyInstaller 入口 (v2 PeerJS pad 受控端)。

等价于源码运行时的 ``python -m remote.app``，参数完全一致::

    kuuki-pad.exe --room XVGMRVKCP3 --token <token>
    kuuki-pad.exe --no-qr --selftest

控制端 (手机 Web) 仍由 GitHub Pages 提供，不打包进这个 exe。
不要直接拿 ``remote/app/__main__.py`` 当脚本: 打包后 ``__package__`` / sys.path
语义和源码直跑不同，这里显式从包里 import，语义唯一。
"""

from __future__ import annotations

from remote.app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())