"""PeerJS 客户端: 连到 ``PeerJsServer`` 并调用同一套 op。

用途有两个:
1. **端到端测试** —— 用两个 Peer 通过公开 broker 互连, 验证整条链路。
2. **实际控制** —— 从另一台机器/另一个进程发 ``mouse.move`` / ``screen.screenshot``。

注意: Python 版 fork 只能 ``serialization: "json"``, 且库内分块被注释掉,
所以接收大响应(截图)时要用 ``PeerJsChunker`` 自己重组。
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional, Sequence

from .peerjs_server import PeerJsChunker

log = logging.getLogger("kuuki.remote.peerjs.client")

__all__ = ["PeerJsClient"]


class PeerJsClient:
    """连到 kuuki-mouse 的 PeerJS 主机并收发消息。"""

    def __init__(
        self,
        peer_id: str,
        token: Optional[str] = None,
        secure: bool = True,
        timeout: float = 30.0,
        serialization: str = "json",
        peer_host: Optional[str] = None,
        peer_port: Optional[int] = None,
        peer_path: Optional[str] = None,
        ice_servers=None,
        retries: Optional[int] = None,
        retry_delay: float = 1.5,
    ):
        self.peer_id = peer_id  # 目标主机 id, 形如 kuuki-mouse-ABCDE
        self.token = token
        self.secure = secure
        self.timeout = timeout
        self.serialization = serialization
        self.peer_host = peer_host
        self.peer_port = peer_port
        self.peer_path = peer_path
        self.ice_servers = ice_servers
        if retries is None:
            env_retries = os.environ.get("KUUKI_PEER_RETRIES")
            retries = int(env_retries) if env_retries else 0
        self.retries = max(0, int(retries))
        self.retry_delay = max(0.0, float(retry_delay))

        self._peer = None
        self._conn = None
        self._chunker = PeerJsChunker()
        self._inbox: asyncio.Queue = asyncio.Queue()
        self._next_id = 0
        self._connected = asyncio.Event()
        #: 最近一次截图的元数据 (不含图片本身), 见 screenshot()
        self.last_capture: Optional[dict] = None

    # ---------------- 连接 ----------------
    async def connect(self, timeout: Optional[float] = None, retries: Optional[int] = None) -> None:
        max_retries = self.retries if retries is None else max(0, int(retries))
        last_exc: Optional[BaseException] = None
        for attempt in range(max_retries + 1):
            try:
                await self._connect_once(timeout=timeout)
                return
            except Exception as exc:
                last_exc = exc
                await self.close()
                if attempt < max_retries:
                    delay = self.retry_delay * (2 ** attempt)
                    log.warning(
                        "PeerJS 连接 %s 失败 (%s), %.1fs 后第 %d/%d 次重试",
                        self.peer_id, exc, delay, attempt + 1, max_retries,
                    )
                    await asyncio.sleep(delay)
        assert last_exc is not None
        raise last_exc

    async def _connect_once(self, timeout: Optional[float] = None) -> None:
        from peerjs.enums import ConnectionEventType, PeerEventType
        from peerjs.peer import Peer

        from .ice import build_peer_options, patch_aioice_addresses

        patch_aioice_addresses()
        self._connected.clear()

        # 客户端用随机 id (空 id 让 broker 分配)
        opts = build_peer_options(
            secure=self.secure,
            peer_host=self.peer_host,
            peer_port=self.peer_port,
            peer_path=self.peer_path,
            ice_servers=self.ice_servers,
        )
        self._peer = Peer(None, opts)

        def on_open(_peer_id):
            log.debug("客户端 peer 已注册: %s", _peer_id)

        def on_error(err):
            log.warning("PeerJS 客户端错误: %s", err)

        self._peer.on(PeerEventType.Open, on_open)
        self._peer.on(PeerEventType.Error, on_error)
        await self._peer.start()

        conn = await self._peer.connect(self.peer_id, {"serialization": self.serialization})
        self._conn = conn

        def on_data(data):
            if isinstance(data, (bytes, bytearray)):
                log.warning("忽略二进制帧 (本端只支持 JSON)")
                return
            if not isinstance(data, dict):
                return
            msg = self._chunker.feed(data)
            if msg is not None:
                self._inbox.put_nowait(msg)

        def on_conn_open():
            self._connected.set()

        def on_close(*_):
            self._connected.clear()

        conn.on(ConnectionEventType.Data, on_data)
        conn.on(ConnectionEventType.Open, on_conn_open)
        conn.on(ConnectionEventType.Close, on_close)

        try:
            await asyncio.wait_for(self._connected.wait(), timeout=timeout or self.timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(f"连接 PeerJS 主机 {self.peer_id} 超时")

        if self.token:
            await self.call("auth", {"token": self.token})

    async def close(self) -> None:
        if self._conn is not None:
            try:
                await self._conn.close()
            except Exception:
                pass
            self._conn = None
        if self._peer is not None:
            try:
                await self._peer.destroy()
            except Exception:
                pass
            self._peer = None

    async def __aenter__(self) -> "PeerJsClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    # ---------------- 调用 ----------------
    async def call(
        self,
        op: str,
        args: Optional[dict] = None,
        timeout: Optional[float] = None,
        top: Optional[dict] = None,
    ) -> dict:
        """发一条请求, 等对应 id 的响应 (自动跳过分块中间态)。

        ``top`` 里的键会并到信封**顶层** —— 有些字段只有在顶层才被认:
        ``service.handle_request`` 看的是 ``request["batch"]``, 塞进 ``args``
        里只会得到一个 ``unknown_op: 未知操作 'batch'``。
        """
        self._next_id += 1
        req_id = self._next_id
        request: dict = {"id": req_id, "op": op, "args": args or {}}
        if top:
            request.update(top)
        await self._conn.send(request)

        deadline = asyncio.get_running_loop().time() + (timeout or self.timeout)
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError(f"{op} 等待响应超时")
            msg = await asyncio.wait_for(self._inbox.get(), timeout=remaining)
            if msg.get("id") != req_id:
                continue  # 不是这条请求的响应
            if not msg.get("ok"):
                error = msg.get("error") or {}
                raise RuntimeError(f"{error.get('code')}: {error.get('message')}")
            # 不能用 `or {}`: 那样会把 0 / False / "" / [] 这类**合法**的假值结果
            # 吞成空 dict, 而 WS 传输是照实返回的 —— 三传输形状必须一致。
            return msg["result"] if "result" in msg else {}

    async def batch(self, items: Sequence[dict], timeout: Optional[float] = None) -> dict:
        """一次下发多个 op: ``[{"op": "ping"}, {"op": "screen.size"}]``。

        PeerJS 的每个请求都要等一整轮 (broker + 通道), 批量能把 N 次往返压成 1 次,
        在高延迟链路上差别很明显。
        """
        return await self.call("batch", {}, timeout=timeout, top={"batch": items})

    async def screenshot(self, args: Optional[dict] = None) -> bytes:
        """抓一帧, 返回图片字节 (服务端返回 base64, 这里解码)。

        解码前的元数据 (format/width/height/duration_ms …) 留在 ``last_capture``,
        控制端要用它拼出和 WS / gRPC 同形状的 meta。
        """
        import base64

        result = await self.call("screen.screenshot", args or {})
        self.last_capture = {k: v for k, v in result.items() if k != "image_b64"}
        return base64.b64decode(result["image_b64"])
