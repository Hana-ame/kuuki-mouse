"""Tests for the new controlled-end pad (Link v1 over PeerJS; optional local HTTP+WS).

These tests use an in-memory fake PeerJS Peer/DataConnection so they never
touch the public broker, the network, or the real mouse/keyboard/clipboard.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from peerjs.enums import ConnectionEventType, PeerEventType

from remote.app.bootstrap import build_runtime
from remote.app.cli import PAGE_URL, make_config, pair_url, parse_args, parse_ws_addr, ws_pair_url
from remote.app.config import AppConfig
from remote.transports.peerjs import FrameChunker, PeerJsPadTransport
from remote.transports.peerjs.adapter import CHUNK_CHARS, encode_frames


class FakeMouse:
    def __init__(self) -> None:
        self.x, self.y = 100.0, 200.0
        self.calls: list[tuple] = []

    def position(self):
        return {"x": int(round(self.x)), "y": int(round(self.y))}

    def move_rel(self, dx, dy):
        self.calls.append(("move_rel", dx, dy))
        self.x += dx
        self.y += dy

    def click(self, button, count=1):
        self.calls.append(("click", button, count))

    def down(self, button):
        self.calls.append(("down", button))

    def up(self, button):
        self.calls.append(("up", button))

    def scroll(self, dx, dy):
        self.calls.append(("scroll", dx, dy))


class FakeKeyboard:
    def __init__(self) -> None:
        self.calls: list[tuple] = []
        self.down: list = []

    @staticmethod
    def _name(key):
        return getattr(key, "name", key)

    def tap(self, key):
        self.calls.append(("tap", key))

    def press(self, key):
        self.calls.append(("press", key))

    def release(self, key):
        self.calls.append(("release", key))

    def tap_resolved(self, key):
        self.calls.append(("tap", key))

    def press_resolved(self, key):
        self.calls.append(("press", key))
        self.down.append(key)

    def release_resolved(self, key):
        self.calls.append(("release", key))
        if key in self.down:
            self.down.remove(key)

    def type_text(self, text, interval=0.0):
        self.calls.append(("type_text", text))
        return len(text.replace("\r", ""))


class FakeClipboard:
    def __init__(self, text=""):
        self.text = text

    def get_text(self):
        return self.text

    def set_text(self, text):
        self.text = text
        return True

    def clear(self):
        self.text = ""
        return True


class FakeConn:
    """Minimal PeerJS DataConnection: server->client via send(), client->server via emit(Data)."""

    def __init__(self, peer_id="phone"):
        self.peerId = peer_id
        self.handlers: dict = {}
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list[dict] = []
        self.open = True
        self.closed = False

    def on(self, ev, fn):
        self.handlers.setdefault(ev, []).append(fn)

    def emit(self, ev, *args):
        for fn in list(self.handlers.get(ev, [])):
            fn(*args)

    async def send(self, data):
        assert self.open, "fake connection is not open"
        self.sent.append(data)
        self.inbox.put_nowait(data)

    async def close(self):
        if self.closed:
            return
        self.closed = True
        self.open = False
        self.emit(ConnectionEventType.Close)


class FakePeer:
    def __init__(self, peer_id, opts):
        self.peer_id = peer_id
        self.opts = opts
        self.handlers: dict = {}
        self.destroyed = False
        self.started = False

    def on(self, ev, fn):
        self.handlers.setdefault(ev, []).append(fn)

    def emit(self, ev, *args):
        for fn in list(self.handlers.get(ev, [])):
            fn(*args)

    async def start(self):
        self.started = True
        self.emit(PeerEventType.Open, self.peer_id)

    async def destroy(self):
        self.destroyed = True


class Harness:
    def __init__(self, token="tok-123", token_required=True, room="ABCDE"):
        self.mouse = FakeMouse()
        self.keyboard = FakeKeyboard()
        self.clipboard = FakeClipboard("initial-clip")
        self.runtime = build_runtime(
            mouse_backend=self.mouse,
            keyboard_backend=self.keyboard,
            clipboard_backend=self.clipboard,
        )
        self.config = AppConfig(room=room, token=token,
                                token_required=token_required, qr=False)
        self.peers: list[FakePeer] = []

        def factory(pid, opts):
            p = FakePeer(pid, opts)
            self.peers.append(p)
            return p

        self.transport = PeerJsPadTransport(
            self.config, self.runtime.router, self.runtime.coordinator,
            peer_factory=factory,
        )

    async def start(self):
        await self.transport.start()
        assert await self.transport.wait_ready(timeout=1.0)
        return self

    async def stop(self):
        await self.transport.close()
        await asyncio.sleep(0.02)

    def connect(self, peer_id="phone") -> "Client":
        assert self.peers, "fake peer was not created"
        conn = FakeConn(peer_id)
        self.peers[-1].emit(PeerEventType.Connection, conn)
        return Client(conn)


class Client:
    def __init__(self, conn: FakeConn):
        self.conn = conn
        self.seen: list[dict] = []
        self._chunker = FrameChunker()
        self._id = 0

    async def close(self):
        await self.conn.close()
        await asyncio.sleep(0.02)

    def send_chunks(self, frame):
        """Simulate the browser's peerSend(): split large frames with __kuuki_chunk."""
        for part in encode_frames(frame):
            self.conn.emit(ConnectionEventType.Data, part)

    async def send(self, frame):
        self.send_chunks(frame)
        await asyncio.sleep(0)

    async def recv(self, timeout=3.0):
        deadline = time.monotonic() + timeout
        while True:
            left = deadline - time.monotonic()
            assert left > 0, f"timed out waiting for frame; sent={self.conn.sent[-5:]}"
            raw = await asyncio.wait_for(self.conn.inbox.get(), timeout=left)
            msg = self._chunker.feed(raw)
            if msg is None:
                continue
            self.seen.append(msg)
            return msg

    async def recv_until(self, predicate, timeout=4.0, auto_pong=True):
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while True:
            left = end - loop.time()
            assert left > 0, f"timed out waiting; seen={self.seen[-10:]}"
            frame = await self.recv(left)
            if auto_pong and frame.get("k") == "ping":
                await self.send({"v": 1, "k": "pong", "ts": frame.get("ts")})
            if predicate(frame):
                return frame

    async def next_id(self):
        self._id += 1
        return self._id

    async def auth(self, token="tok-123", expect_ok=True, protocol=1):
        rid = await self.next_id()
        await self.send({"v": 1, "k": "auth", "id": rid, "protocol": protocol,
                         "token": token, "client": {"name": "pytest"}})
        res = await self.recv_until(lambda f: f.get("k") == "res" and f.get("id") == rid)
        if expect_ok:
            assert res.get("ok") is True, res
            return res["result"]
        assert res.get("ok") is False, res
        return res

    async def request(self, op, args=None, expect_ok=True, deadline_ms=3000):
        rid = await self.next_id()
        frame = {"v": 1, "k": "req", "id": rid, "op": op}
        if args is not None:
            frame["args"] = args
        if deadline_ms is not None:
            frame["deadline_ms"] = deadline_ms
        await self.send(frame)
        res = await self.recv_until(lambda f: f.get("k") == "res" and f.get("id") == rid)
        if expect_ok:
            assert res.get("ok") is True, res
            return res["result"]
        assert res.get("ok") is False, res
        return res["error"]


def run(coro):
    return asyncio.run(coro)


# ---------------- static web page / pairing URL ----------------
def test_github_pages_assets_and_pairing_url():
    from pathlib import Path

    web = Path(__file__).resolve().parent.parent / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    css = (web / "style.css").read_text(encoding="utf-8")
    js = (web / "app.js").read_text(encoding="utf-8")
    assert "kuuki pad" in html
    assert "Google 拼音" in html
    assert 'id="touchpad"' in html and 'id="keyboard"' in html and 'id="airToggle"' in html
    assert 'href="style.css' in html and 'src="app.js' in html
    assert 'src="vendor/peerjs.min.js"' in html
    assert "/static/" not in html
    assert ".kbd-row" in css
    assert "Mahony" in js
    assert "new Peer()" in js and "peer.connect(" in js
    assert "serialization: 'json'" in js
    # Optional same-origin WS for --addr local page; GitHub Pages stays PeerJS.
    assert "new WebSocket(" in js and "/ws" in js and "location.host" in js
    assert "WS_MODE" in js
    assert "ws: wss:" in html
    assert (web / "vendor" / "peerjs.min.js").stat().st_size > 50000
    assert pair_url("ABCDE", "tok-1") == f"{PAGE_URL}#/ABCDE?token=tok-1"
    assert PAGE_URL == "https://hana-ame.github.io/kuuki-mouse/v2/"
    desc = PeerJsPadTransport(
        AppConfig(room="ABCDE", token="x", token_required=True),
        _dummy_router(), _dummy_coordinator(),
    ).describe()
    assert desc["transport"] == "peerjs"
    assert desc["listening_socket"] is False
    assert desc["peer_id"] == "kuuki-mouse-ABCDE"
    assert desc["ingress"]["sources"]["peerjs"]["preferred"] is True
    assert desc["ingress"]["sources"]["ws"]["enabled"] is False


def test_cli_ws_addr_is_explicit_opt_in_and_shares_peerjs_ingress():
    # default: no --addr -> no WS listener / source disabled
    default_args = parse_args(["--room", "abcd", "--token", "tok", "--no-qr"])
    default_cfg = make_config(default_args)
    assert default_cfg.ws_host is None and default_cfg.ws_port is None
    # --addr allows host:port, :port, [ipv6]:port; invalid forms are rejected
    assert parse_ws_addr("127.0.0.1:8788") == ("127.0.0.1", 8788)
    assert parse_ws_addr(":8788") == ("0.0.0.0", 8788)
    assert parse_ws_addr("[::1]:8788") == ("::1", 8788)
    for bad in ("", "not-an-addr", "127.0.0.1:0", "127.0.0.1:99999", "[::1]8788"):
        try:
            parse_ws_addr(bad)
            assert False, f"expected ValueError for {bad!r}"
        except ValueError:
            pass
    args = parse_args(["--room", "abcde", "--token", "tok", "--addr", "127.0.0.1:8788", "--no-qr"])
    cfg = make_config(args)
    assert (cfg.ws_host, cfg.ws_port) == ("127.0.0.1", 8788)
    assert ws_pair_url("127.0.0.1", 8788, "ABCDE", "tok") == "http://127.0.0.1:8788/#/ABCDE?token=tok"
    assert ws_pair_url("0.0.0.0", 8788, "ABCDE", None) == "http://127.0.0.1:8788/#/ABCDE"
    # WsPadTransport enables the ws source on the shared MultiSourceIngress; peerjs stays preferred
    rt = build_runtime()
    peer = PeerJsPadTransport(cfg, rt.router, rt.coordinator)
    assert peer.ingress.describe()["sources"]["ws"]["enabled"] is False
    from remote.transports.ws import WsPadTransport

    ws = WsPadTransport(cfg, rt.router, rt.coordinator, ingress=peer.ingress)
    assert ws.ingress is peer.ingress
    desc = peer.ingress.describe()
    assert desc["sources"]["peerjs"]["preferred"] is True
    assert desc["sources"]["peerjs"]["enabled"] is True
    assert desc["sources"]["ws"]["preferred"] is False
    assert desc["sources"]["ws"]["enabled"] is True


def test_ws_http_listener_serves_current_web_page_and_links_v1():
    async def go():
        import aiohttp

        rt = build_runtime()
        cfg = AppConfig(
            room="ABCDE", token="tok", token_required=True,
            ws_host="127.0.0.1", ws_port=0,
        )
        peer = PeerJsPadTransport(cfg, rt.router, rt.coordinator)
        from remote.transports.ws import WsPadTransport

        ws = WsPadTransport(cfg, rt.router, rt.coordinator, ingress=peer.ingress)
        await ws.start()
        try:
            port = ws.bound_port
            assert port > 0
            async with aiohttp.ClientSession() as session:
                async with session.get(f"http://127.0.0.1:{port}/") as resp:
                    assert resp.status == 200
                    page = await resp.text()
                    assert "kuuki pad" in page and "app.js?v=" in page
                async with session.get(f"http://127.0.0.1:{port}/app.js") as resp:
                    assert resp.status == 200
                    assert "new WebSocket(" in await resp.text()
                async with session.get(f"http://127.0.0.1:{port}/%2e%2e/README.md") as resp:
                    assert resp.status == 404
                async with session.ws_connect(f"ws://127.0.0.1:{port}/ws") as sock:
                    await sock.send_json({
                        "v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "tok",
                        "client": {"name": "test-ws"},
                    })
                    msg = await sock.receive_json(timeout=2)
                    assert msg["k"] == "res" and msg["ok"] is True
        finally:
            await ws.stop()

    run(go())


def _dummy_router():
    return object()


def _dummy_coordinator():
    return object()


# ---------------- auth ----------------
def test_auth_bad_token_closes_1008():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            res = await c.auth(token="wrong", expect_ok=False)
            assert res["error"]["code"] == "unauthorized"
            close = await c.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1008
            await c.close()
        finally:
            await h.stop()
    run(go())


def test_auth_success_and_no_token_server():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            result = await c.auth()
            assert result["protocol"] == 1
            assert result["session"].startswith("s-")
            assert result["server"]["name"] == "kuuki-agent"
            await c.close()
        finally:
            await h.stop()

        h2 = await Harness(token="", token_required=False).start()
        try:
            c2 = h2.connect()
            result = await c2.auth(token="")
            assert result["session"].startswith("s-")
            await c2.close()
        finally:
            await h2.stop()
    run(go())


def test_auth_required_first_frame_and_timeout():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            await c.send({"v": 1, "k": "req", "id": 99, "op": "system.info", "args": {}})
            res = await c.recv_until(lambda f: f.get("k") == "res" and f.get("id") == 99)
            assert res["ok"] is False and res["error"]["code"] == "unauthorized"
            close = await c.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1008
            await c.close()
        finally:
            await h.stop()

        h2 = Harness()
        h2.transport.limits["auth_timeout_ms"] = 180
        await h2.start()
        try:
            c2 = h2.connect()
            res = await c2.recv_until(lambda f: f.get("k") == "res", timeout=2.5)
            assert res["ok"] is False and res["error"]["code"] == "unauthorized"
            close = await c2.recv_until(lambda f: f.get("k") == "close", timeout=2.5)
            assert close["code"] == 1008
            await c2.close()
        finally:
            await h2.stop()
    run(go())


# ---------------- request ops ----------------
def test_ping_info_describe_and_errors():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            await c.auth()
            pong = await c.request("system.ping", {"ts": 123, "echo": False})
            assert pong == {"ts": 123, "echo": False}
            info = await c.request("system.info", {})
            assert info["screen"]["width"] > 0 and info["screen"]["height"] > 0
            assert info["ops_count"] == 20
            desc = await c.request("system.describe", {})
            names = [o["name"] for o in desc["ops"]]
            assert "mouse.move_rel" in names and "keyboard.paste" in names and "clipboard.get_text" in names
            err = await c.request("nope.op", {}, expect_ok=False)
            assert err["code"] == "not_found"
            err = await c.request("mouse.click", {"button": "left", "bad": 1}, expect_ok=False)
            assert err["code"] == "bad_request"
            err = await c.request("mouse.click", {"button": "side"}, expect_ok=False)
            assert err["code"] == "bad_request"
            err = await c.request("mouse.move_rel", {"dx": "x", "dy": 1}, expect_ok=False)
            assert err["code"] == "bad_request"
            pong2 = await c.request("system.ping", {"ts": 0, "echo": ""})
            assert pong2 == {"ts": 0, "echo": ""}
            await c.close()
        finally:
            await h.stop()
    run(go())


def test_mouse_keyboard_clipboard_ops_over_peerjs_fake():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            await c.auth()
            # mouse
            r = await c.request("mouse.move_rel", {"dx": 10.6, "dy": -5.2})
            assert h.mouse.calls[-1] == ("move_rel", 10.6, -5.2)
            assert r["position"] == {"x": 111, "y": 195}
            await c.request("mouse.click", {"button": "right", "count": 2})
            assert h.mouse.calls[-4:] == [
                ("down", "right"), ("up", "right"),
                ("down", "right"), ("up", "right"),
            ]
            await c.request("mouse.down", {"button": "left"})
            await c.request("mouse.up", {"button": "left"})
            await c.request("mouse.scroll", {"dx": 1, "dy": -2})
            assert ("scroll", 1, -2) in h.mouse.calls
            pos = await c.request("mouse.position", {})
            assert pos == {"x": 111, "y": 195}

            # keyboard
            r = await c.request("keyboard.key", {"key": "enter"})
            assert r["key"] == "enter"
            await c.request("keyboard.key", {"key": "a", "action": "press"})
            await c.request("keyboard.key", {"key": "a", "action": "release"})
            r = await c.request("keyboard.chord", {"keys": ["ctrl", "c"], "hold_ms": 0})
            assert r["keys"] == ["ctrl", "c"]
            tail = [(k, getattr(v, "name", v)) for k, v in h.keyboard.calls[-4:]]
            assert tail == [("press", "ctrl_l"), ("press", "c"), ("release", "c"), ("release", "ctrl_l")]

            # keyboard.paste uses clipboard + ctrl+v
            h.keyboard.calls.clear()
            r = await c.request("keyboard.paste", {"text": "你好，世界"})
            assert r == {"pasted": 5, "method": "clipboard", "restored": False}
            assert h.clipboard.text == "你好，世界"
            seq = [(k, getattr(v, "name", v)) for k, v in h.keyboard.calls]
            assert seq == [("press", "ctrl_l"), ("press", "v"), ("release", "v"), ("release", "ctrl_l")]

            # clipboard primitives + snapshot/restore
            r = await c.request("clipboard.get_text", {})
            assert r == {"text": "你好，世界", "chars": 5}
            await c.request("clipboard.set_text", {"text": "abc"})
            assert h.clipboard.text == "abc"
            snap = await c.request("clipboard.snapshot", {})
            sid = snap["snapshot_id"]
            await c.request("clipboard.set_text", {"text": "changed"})
            r = await c.request("clipboard.restore", {"snapshot_id": sid})
            assert r["restored"] is True and h.clipboard.text == "abc"
            await c.request("clipboard.clear", {})
            assert h.clipboard.text == ""

            # keyboard.check
            r = await c.request("keyboard.check", {"keys": ["ctrl", "nope", "f13"]})
            supported = {x["key"]: x["supported"] for x in r["keys"]}
            assert supported == {"ctrl": True, "nope": False, "f13": True}

            err = await c.request("keyboard.key", {"key": "not-a-key"}, expect_ok=False)
            assert err["code"] == "bad_request"
            await c.close()
        finally:
            await h.stop()
    run(go())


def test_chunked_frames_both_directions():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            await c.auth()
            text = ("你好世界😀" * 600) + "END"
            assert len(json.dumps(text, ensure_ascii=False)) > CHUNK_CHARS * 2
            await c.request("clipboard.set_text", {"text": text}, deadline_ms=10000)
            assert h.clipboard.text == text
            r = await c.request("clipboard.get_text", {}, deadline_ms=10000)
            assert r["text"] == text and r["chars"] == len(text)
            # server actually split the large response into chunk envelopes
            assert any(isinstance(m, dict) and "__kuuki_chunk" in m for m in c.conn.sent)
            await c.close()
        finally:
            await h.stop()
    run(go())


def test_disconnect_releases_pressed_buttons_and_keys():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            await c.auth()
            await c.request("mouse.down", {"button": "left"})
            await c.request("keyboard.key", {"key": "shift", "action": "press"})
            assert ("down", "left") in h.mouse.calls
            assert ("press", "shift") in h.keyboard.calls
            await c.close()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if ("up", "left") in h.mouse.calls and ("release", "shift") in h.keyboard.calls:
                    break
                await asyncio.sleep(0.02)
            assert ("up", "left") in h.mouse.calls
            assert ("release", "shift") in h.keyboard.calls
        finally:
            await h.stop()
    run(go())


def test_multiple_clients_connect_concurrently_and_disconnect_independently():
    async def go():
        h = await Harness().start()
        try:
            a = h.connect("phone-a")
            b = h.connect("phone-b")
            ra, rb = await asyncio.gather(a.auth(), b.auth())
            assert ra["session"] != rb["session"]
            assert h.transport.clients == 2

            # Both sessions work at the same time (requests serialize through coordinator).
            pa, pb = await asyncio.gather(
                a.request("system.ping", {"ts": 1, "echo": False}),
                b.request("system.ping", {"ts": 2, "echo": "b"}),
            )
            assert pa == {"ts": 1, "echo": False}
            assert pb == {"ts": 2, "echo": "b"}
            await asyncio.gather(
                a.request("mouse.click", {"button": "left"}),
                b.request("keyboard.key", {"key": "enter"}),
            )
            assert ("down", "left") in h.mouse.calls and ("up", "left") in h.mouse.calls
            assert ("tap", "enter") in h.keyboard.calls

            # A disconnects; B stays connected and authenticated, and C can join later.
            await a.close()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and h.transport.clients != 1:
                await asyncio.sleep(0.02)
            assert h.transport.clients == 1
            assert await b.request("system.ping", {"ts": 3}) == {"ts": 3, "echo": None}

            c = h.connect("phone-c")
            rc = await c.auth()
            assert rc["session"] not in (ra["session"], rb["session"])
            assert h.transport.clients == 2
            await asyncio.gather(c.close(), b.close())
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and h.transport.clients != 0:
                await asyncio.sleep(0.02)
            assert h.transport.clients == 0
        finally:
            await h.stop()
    run(go())


def test_multiple_clients_share_held_state_without_early_release():
    async def go():
        h = await Harness().start()
        try:
            a = h.connect("phone-a")
            b = h.connect("phone-b")
            await asyncio.gather(a.auth(), b.auth())
            await a.request("mouse.down", {"button": "left"})
            await b.request("mouse.down", {"button": "left"})
            await a.request("keyboard.key", {"key": "alt", "action": "press"})
            await b.request("keyboard.key", {"key": "alt", "action": "press"})

            await a.close()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and h.transport.clients != 1:
                await asyncio.sleep(0.02)
            # B still holds left + alt, so A's disconnect must not release hardware state.
            assert ("up", "left") not in h.mouse.calls
            assert ("release", "alt") not in h.keyboard.calls
            assert await b.request("system.ping", {"ts": 4}) == {"ts": 4, "echo": None}

            await b.close()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if ("up", "left") in h.mouse.calls and ("release", "alt") in h.keyboard.calls:
                    break
                await asyncio.sleep(0.02)
            assert ("up", "left") in h.mouse.calls
            assert ("release", "alt") in h.keyboard.calls
        finally:
            await h.stop()
    run(go())


def test_cancel_protocol_errors_ping_and_binary_ignored():
    async def go():
        h = await Harness().start()
        try:
            c = h.connect()
            await c.auth()
            # cancel keyboard.hold
            await c.send({"v": 1, "k": "req", "id": 50, "op": "keyboard.hold",
                          "args": {"key": "a", "ms": 1000}, "deadline_ms": 5000})
            await asyncio.sleep(0.05)
            await c.send({"v": 1, "k": "cancel", "id": 50})
            res = await c.recv_until(lambda f: f.get("k") == "res" and f.get("id") == 50)
            assert res["ok"] is False and res["error"]["code"] == "cancelled"
            assert any(k == "release" and getattr(v, "name", v) == "a" for k, v in h.keyboard.calls)

            # unexpected frame kind -> protocol_error + close 1002
            await c.send({"v": 1, "k": "bogus", "id": 51})
            res = await c.recv_until(lambda f: f.get("k") == "res" and f.get("id") == 51)
            assert res["ok"] is False and res["error"]["code"] == "protocol_error"
            close = await c.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1002
            await c.close()
        finally:
            await h.stop()

        # server ping
        h2 = Harness()
        h2.transport.limits["ping_interval_ms"] = 120
        h2.transport.limits["idle_timeout_ms"] = 5000
        await h2.start()
        try:
            c2 = h2.connect()
            await c2.auth()
            ping = await c2.recv_until(lambda f: f.get("k") == "ping", auto_pong=True, timeout=3)
            assert "ts" in ping
            r = await c2.request("system.ping", {"ts": 1, "echo": "ok"})
            assert r == {"ts": 1, "echo": "ok"}
            await c2.close()
        finally:
            await h2.stop()

        # binary DataChannel data is classified as binary and rejected by Link mode
        h3 = await Harness().start()
        try:
            c3 = h3.connect()
            await c3.auth()
            c3.conn.emit(ConnectionEventType.Data, b"\x00\x01")
            res = await c3.recv_until(lambda f: f.get("k") == "res")
            assert res["ok"] is False and res["error"]["code"] == "protocol_error"
            close = await c3.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1002
            assert h3.transport.ingress.classification_counts["binary"] >= 1
            await c3.close()
        finally:
            await h3.stop()
    run(go())


def test_remote_root_is_lazy_and_qr_png_needs_no_pillow():
    """Pad packaging relies on these two properties to keep legacy/Pillow out of PYZ."""
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root)
    code = textwrap.dedent(
        """
        import importlib.util
        import io
        import struct
        import sys

        # Simulate a bundle with PIL excluded: importlib.util.find_spec("PIL")
        # returns None (qrcode 8.3+ checks this at import time), and any real
        # import of PIL fails with ModuleNotFoundError like PyInstaller's loader.
        _real_find_spec = importlib.util.find_spec

        class BlockPIL:
            def find_spec(self, name, path=None, target=None):
                if name == "PIL" or name.startswith("PIL."):
                    raise ModuleNotFoundError("No module named 'PIL'", name="PIL")
                return None

        _block_pil = BlockPIL()
        sys.meta_path.insert(0, _block_pil)

        def _find_spec_without_pil(name, package=None):
            if name == "PIL" or name.startswith("PIL."):
                return None
            return _real_find_spec(name, package)

        importlib.util.find_spec = _find_spec_without_pil

        import remote
        assert "remote.service" not in sys.modules
        assert "remote.screen" not in sys.modules
        assert "PIL" not in sys.modules

        import qrcode
        from remote.app.cli import _qr_png_selftest
        from remote.app.qr_png import PNG_SIGNATURE, qr_png_bytes

        qr = qrcode.QRCode(border=2, box_size=8)
        qr.add_data("https://example.com/pad")
        qr.make(fit=True)
        data = qr_png_bytes(qr)
        assert data.startswith(PNG_SIGNATURE)
        assert data[12:16] == b"IHDR"
        width, height = struct.unpack(">II", data[16:24])
        side = len(qr.get_matrix()) * 8
        assert (width, height) == (side, side), (width, height, side)
        buf = io.StringIO()
        qr.print_ascii(out=buf, tty=False)
        assert len(buf.getvalue()) > 0
        assert _qr_png_selftest() is True
        assert "PIL" not in sys.modules

        # Lazy exports still resolve in a normal environment (legacy screen needs Pillow).
        importlib.util.find_spec = _real_find_spec
        sys.meta_path.remove(_block_pil)
        from remote import RemoteError, ScreenCapture
        assert RemoteError is not None and ScreenCapture is not None
        print("LAZY_QR_OK")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "LAZY_QR_OK" in proc.stdout


def test_slim_av_stub_supports_aiortc_datachannel_in_clean_process():
    """kuuki-pad.spec swaps PyAV for packaging/slim_av; keep it aiortc-compatible."""
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        [str(root / "packaging" / "slim_av"), str(root)]
    )
    code = textwrap.dedent(
        """
        import asyncio
        import aiortc
        import av

        assert getattr(av, "__kuuki_av_stub__", False) is True, av.__file__
        assert "site-packages" not in (av.__file__ or "")
        from aiortc import RTCPeerConnection

        async def main():
            a = RTCPeerConnection()
            b = RTCPeerConnection()
            a.createDataChannel("kuuki")
            await a.setLocalDescription(await a.createOffer())
            await b.setRemoteDescription(a.localDescription)
            await b.setLocalDescription(await b.createAnswer())
            await a.setRemoteDescription(b.localDescription)
            await a.close()
            await b.close()

        asyncio.run(main())
        print("SLIM_AV_OK")
        """
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(root),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    assert "SLIM_AV_OK" in proc.stdout