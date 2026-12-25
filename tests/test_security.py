"""Red-team / blue-team regression tests for the kuuki-mouse pad boundary."""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from peerjs.peer import Peer
from remote.app.bootstrap import build_runtime
from remote.core import InputCoordinator, KuukiError, OpRegistry, OpSpec, Param, Router
from remote.core.ingress import (
    CHUNK_KEY,
    FrameChunker,
    IngressPacket,
    MultiSourceIngress,
)
from remote.modules import register_clipboard_ops, register_keyboard_ops, register_mouse_ops
from remote.modules.keyboard.keys import parse_chord, resolve_key
from remote.transports.peerjs.adapter import PeerJsPadTransport


def run(coro):
    return asyncio.run(coro)


class FakeMouse:
    def __init__(self):
        self.calls = []
    def move_rel(self, dx, dy): self.calls.append(("move_rel", dx, dy))
    def move_to(self, x, y): self.calls.append(("move_to", x, y))
    def click(self, button="left", count=1): self.calls.append(("click", button))
    def down(self, button="left"): self.calls.append(("down", button))
    def up(self, button="left"): self.calls.append(("up", button))
    def scroll(self, dx=0, dy=0): self.calls.append(("scroll", dx, dy))
    def position(self): return {"x": 0, "y": 0}
    def screen_size(self): return {"width": 1920, "height": 1080}


class FakeKeyboard:
    def __init__(self):
        self.calls = []
    def tap(self, key): self.calls.append(("tap", key))
    def press(self, key): self.calls.append(("press", key))
    def release(self, key): self.calls.append(("release", key))
    def tap_resolved(self, key): self.calls.append(("tap", str(key)))
    def press_resolved(self, key): self.calls.append(("press", str(key)))
    def release_resolved(self, key): self.calls.append(("release", str(key)))
    def type_text(self, text, interval=0.0):
        self.calls.append(("type_text", text))
        return len(text)


class FakeClipboard:
    def __init__(self):
        self.text = ""
    def get_text(self): return self.text
    def set_text(self, text): self.text = str(text); return True
    def clear(self): self.text = ""; return True


async def _runtime_with_fakes():
    rt = build_runtime(mouse_backend=FakeMouse(), keyboard_backend=FakeKeyboard(), clipboard_backend=FakeClipboard())
    return rt


def test_chunk_bomb_limits_and_error_reporting():
    ch = FrameChunker(max_pending=2, max_age_s=30.0, max_total_parts=4,
                      max_chunk_chars=12, max_message_bytes=16, max_pending_bytes=20)
    # 单分片过大
    assert ch.feed({CHUNK_KEY: "c1", "n": 0, "total": 2, "d": "x" * 13}) is None
    assert ch.pop_error()["code"] == "payload_too_large"
    # total 超上限
    assert ch.feed({CHUNK_KEY: "c2", "n": 0, "total": 5, "d": "x"}) is None
    assert ch.pop_error()["code"] == "protocol_error"
    # cid 类型/长度
    assert ch.feed({CHUNK_KEY: 123, "n": 0, "total": 1, "d": "x"}) is None
    assert ch.pop_error() is not None
    assert ch.feed({CHUNK_KEY: "x" * 65, "n": 0, "total": 1, "d": "x"}) is None
    assert ch.pop_error() is not None
    # 单条消息累计字节超过 max_message_bytes：第 1 片 8 字节后，第 2 片 9 字节 -> >16
    assert ch.feed({CHUNK_KEY: "c3", "n": 0, "total": 2, "d": "a" * 8}) is None
    assert ch.feed({CHUNK_KEY: "c3", "n": 1, "total": 2, "d": "b" * 9}) is None
    assert ch.pop_error()["code"] == "payload_too_large"
    assert "c3" not in ch._pending and ch._pending_bytes == 0
    # 全局 pending 预算：8 + 8 + 8 但 max_pending_bytes=20 -> 推进时淘汰最旧，不无限增长
    ch2 = FrameChunker(max_pending=8, max_total_parts=4, max_chunk_chars=16,
                       max_message_bytes=100, max_pending_bytes=20)
    ch2.feed({CHUNK_KEY: "a", "n": 0, "total": 2, "d": "a" * 8})
    ch2.feed({CHUNK_KEY: "b", "n": 0, "total": 2, "d": "b" * 8})
    ch2.feed({CHUNK_KEY: "c", "n": 0, "total": 2, "d": "c" * 8})
    assert ch2._pending_bytes <= 20
    # 正常重组仍可用
    ch3 = FrameChunker()
    frame = {"v": 1, "k": "ping", "ts": 1, "pad": "x" * 50}
    text = json.dumps(frame, separators=(",", ":"))
    parts = [text[i:i + 20] for i in range(0, len(text), 20)]
    out = None
    for i, piece in enumerate(parts):
        out = ch3.feed({CHUNK_KEY: "ok", "n": i, "total": len(parts), "d": piece})
    assert out == frame and not ch3._pending


def test_unauth_frame_size_cap_and_queue_overflow_and_channel_caps():
    async def go():
        rt = await _runtime_with_fakes()
        ingress = MultiSourceIngress(rt.router, rt.coordinator, token="tok")
        ingress.register_source("alpha", description="test alpha")

        # 未认证 dict 大帧（> max_auth_frame_bytes=4096）直接 1009 关断
        sent = []
        async def send(obj): sent.append(obj)
        ch = ingress.open_channel("peerjs", "p-big", send=send, link_mode=True, chunked=False)
        big = {"v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "x", "pad": "a" * 5000}
        assert ch.receive(big)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not any(f.get("k") == "close" for f in sent):
            await asyncio.sleep(0.01)
        assert any(f.get("k") == "close" and f.get("code") == 1009 for f in sent)

        # 队列有界：alpha 通道 link_mode=False，一次灌入 200 帧
        ch_q = ingress.open_channel("alpha", "q1", link_mode=False, chunked=False)
        accepted = [ch_q.receive({"alpha": i}) for i in range(200)]
        assert accepted.count(True) <= 64 and False in accepted
        assert ch_q._overflowed is True
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not ch_q.closed:
            await asyncio.sleep(0.01)
        assert ch_q.closed

        # 连接上限 + 未认证淘汰：最多 4 条未认证 link 通道
        conns = []
        for i in range(6):
            c = ingress.open_channel("peerjs", f"p{i}", link_mode=True, chunked=False)
            conns.append(c)
        active = ingress.active_channels("peerjs")
        assert len(active) <= 4
        assert conns[0].closed and conns[1].closed

        # 总通道上限：未认证可淘汰，全部已认证且打满时返回 overloaded
        rt2 = await _runtime_with_fakes()
        ing2 = MultiSourceIngress(rt2.router, rt2.coordinator, token="tok",
                                  limits={"max_channels": 3, "max_unauth_channels": 4})
        ing2.register_source("alpha", description="test alpha")
        for i in range(3):
            c = ing2.open_channel("alpha", f"a{i}", link_mode=False, chunked=False)
            c._ensure_session().authenticated = True
        with pytest.raises(KuukiError) as ei:
            ing2.open_channel("alpha", "a3", link_mode=False, chunked=False)
        assert ei.value.code == "overloaded"
        await ingress.close()
        await ing2.close()
    run(go())


def test_session_deadline_id_close_redaction():
    async def go():
        reg = OpRegistry()

        async def boom(args, session_id):
            raise RuntimeError("SECRET_PATH=/tmp/secret")

        reg.register(OpSpec("test.boom", boom, "boom", "boom", {}))
        reg.register(OpSpec("test.ping", lambda args, sid: _ok({"pong": True}), "ping", "ping", {}))
        router = Router(reg)
        sent = []
        async def send(obj): sent.append(obj)
        from remote.core.session import LinkSession
        s = LinkSession(token="tok", token_required=True, router=router, coordinator=InputCoordinator(), send=send)
        await s.handle_frame({"v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "tok"})
        assert s.authenticated
        # deadline 上限
        await s.handle_frame({"v": 1, "k": "req", "id": 2, "op": "test.ping", "args": {}, "deadline_ms": 60001})
        assert sent[-1]["id"] == 2 and sent[-1]["error"]["code"] == "bad_request"
        # request id 越界
        await s.handle_frame({"v": 1, "k": "req", "id": 1 << 64, "op": "test.ping", "args": {}})
        assert sent[-1]["error"]["code"] == "bad_request"
        # 内部异常脱敏
        await s.handle_frame({"v": 1, "k": "req", "id": 3, "op": "test.boom", "args": {}})
        await asyncio.sleep(0.05)
        resp = [f for f in sent if f.get("id") == 3][-1]
        assert resp["error"]["code"] == "internal"
        assert "SECRET_PATH" not in resp["error"]["message"]
        assert resp["error"]["message"] == "test.boom failed"
        # close.code 非法类型不产生 1011
        try:
            await s.handle_frame({"v": 1, "k": "close", "code": "abc", "reason": "x"})
        except Exception as exc:
            from remote.core.errors import SessionClose
            assert isinstance(exc, SessionClose) and exc.code == 1000
        else:
            assert False, "close frame must raise SessionClose"
    run(go())


async def _ok(x):
    return x


def test_keyboard_type_nonblocking_and_clipboard_snapshot_limit():
    async def go():
        rt = await _runtime_with_fakes()
        # 记录事件循环心跳：typing interval_ms=500 期间 50ms tick 不被阻塞
        task = asyncio.create_task(rt.router.dispatch(
            "keyboard.type", {"text": "abc", "interval_ms": 500}, session_id="s1"
        ))
        await asyncio.sleep(0.05)
        t0 = time.monotonic()
        await asyncio.sleep(0.02)
        assert time.monotonic() - t0 < 0.15
        # 并且键盘输入期间仍可并发响应其他 op（coordinator 锁会串行化输入，但 ping 不占锁）
        pong = await asyncio.wait_for(
            rt.router.dispatch("system.ping", {"ts": 1}, session_id="s1"), timeout=0.3
        )
        assert pong["ts"] == 1
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        rt.clipboard_backend.text = "x" * 100001
        with pytest.raises(KuukiError) as ei:
            await rt.router.dispatch("clipboard.snapshot", {}, session_id="s1")
        assert ei.value.code == "payload_too_large"
        # 控制字符键名被拒
        with pytest.raises(ValueError):
            resolve_key("\x00")
        with pytest.raises(ValueError):
            parse_chord(["ctrl", 1])
    run(go())


def test_peer_taken_no_reregister_and_lost_messages_bounds():
    cfg = SimpleNamespace(room="ROOM", token="tok", token_required=True, peer_prefix="kuuki-mouse",
                          secure=True, peer_host=None, peer_port=None, peer_path=None, ice_servers=None)
    rt = build_runtime(mouse_backend=FakeMouse(), keyboard_backend=FakeKeyboard(), clipboard_backend=FakeClipboard())
    tr = PeerJsPadTransport(cfg, rt.router, rt.coordinator, peer_factory=lambda pid, opts: None)
    tr._on_error(RuntimeError("ID is taken"))
    assert tr._failed.is_set()
    assert tr._reregister_task is None
    assert run(tr.wait_ready(timeout=0.05)) is False
    # PeerJS 信令积压消息有上限
    p = object.__new__(Peer)
    p._lostMessages = {}
    for i in range(100):
        for j in range(40):
            p._storeMessage(f"c{i}", {"type": "x", "n": j})
    assert len(p._lostMessages) <= 32
    assert all(len(v) <= 16 for v in p._lostMessages.values())


def test_peerjs_adapter_connection_flood_eviction():
    async def go():
        rt = await _runtime_with_fakes()
        cfg = SimpleNamespace(room="ROOM", token="tok", token_required=True, peer_prefix="kuuki-mouse",
                              secure=True, peer_host=None, peer_port=None, peer_path=None, ice_servers=None)
        tr = PeerJsPadTransport(cfg, rt.router, rt.coordinator, peer_factory=lambda pid, opts: None)

        class FakeConn:
            def __init__(self, pid):
                self.peerId = pid
                self.handlers = {}
                self.closed = False
                self.sent = []
            def on(self, ev, fn): self.handlers[ev] = fn
            async def send(self, obj): self.sent.append(obj)
            async def close(self):
                self.closed = True
                if "close" in self.handlers:
                    self.handlers["close"]()

        conns = [FakeConn(f"peer{i}") for i in range(15)]
        for c in conns:
            tr._on_connection(c)
        active = tr.ingress.active_channels("peerjs")
        assert len(active) <= 4
        assert tr.clients <= 4
        await asyncio.sleep(0.05)
        assert sum(1 for c in conns if c.closed) >= 11
        await tr.close()
    run(go())