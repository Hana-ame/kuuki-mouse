"""End-to-end tests for the new local pad server (Link v1 over local WebSocket).

Runs against an ephemeral 127.0.0.1 port with fake input backends, so it never
touches the real mouse/keyboard/clipboard.
"""
from __future__ import annotations

import asyncio
import json
import time

import aiohttp
import pytest

from remote.app.bootstrap import build_runtime
from remote.app.config import AppConfig
from remote.transports.ws import WsPadTransport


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


class Harness:
    def __init__(self, token="tok-123", token_required=True):
        self.mouse = FakeMouse()
        self.keyboard = FakeKeyboard()
        self.clipboard = FakeClipboard("initial-clip")
        self.runtime = build_runtime(
            mouse_backend=self.mouse,
            keyboard_backend=self.keyboard,
            clipboard_backend=self.clipboard,
        )
        self.config = AppConfig(host="127.0.0.1", port=0, token=token,
                                token_required=token_required, qr=False)
        self.transport = WsPadTransport(self.config, self.runtime.router, self.runtime.coordinator)
        self.runner = None
        self.site = None
        self.base_url = ""
        self.client_sessions: list[aiohttp.ClientSession] = []

    async def start(self):
        self.runner = aiohttp.web.AppRunner(
            self.transport.make_app(), access_log=None, shutdown_timeout=0.2
        )
        await self.runner.setup()
        self.site = aiohttp.web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        port = self.site._server.sockets[0].getsockname()[1]
        self.base_url = f"http://127.0.0.1:{port}"
        return self

    async def stop(self):
        for s in self.client_sessions:
            try:
                await s.close()
            except Exception:
                pass
        self.client_sessions.clear()
        if self.runner is not None:
            await self.runner.cleanup()


class Client:
    def __init__(self, ws):
        self.ws = ws
        self.seen: list[dict] = []
        self._id = 0

    @classmethod
    async def connect(cls, harness: Harness, path="/ws"):
        session = aiohttp.ClientSession()
        harness.client_sessions.append(session)
        ws = await session.ws_connect(
            harness.base_url + path, timeout=aiohttp.ClientWSTimeout(ws_close=1.0)
        )
        c = cls(ws)
        c._session = session
        return c

    async def close(self):
        await self.ws.close()
        await self._session.close()

    async def send(self, frame):
        await self.ws.send_str(json.dumps(frame, ensure_ascii=False))

    async def recv(self, timeout=3.0):
        msg = await self.ws.receive(timeout=timeout)
        assert msg.type == aiohttp.WSMsgType.TEXT, f"unexpected ws msg: {msg.type} {msg.data!r}"
        frame = json.loads(msg.data)
        self.seen.append(frame)
        return frame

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


async def _start(harness: Harness):
    return await harness.start()


async def _stop(h: Harness):
    await h.stop()
    await asyncio.sleep(0.05)


# ---------------- static page / health ----------------
def test_static_pages_and_health():
    async def go():
        h = await _start(Harness(token="secret-token"))
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(h.base_url + "/") as r:
                    assert r.status == 200
                    html = await r.text()
                    assert "kuuki pad" in html
                    assert "Google 拼音" in html
                    assert 'id="touchpad"' in html
                    assert 'id="keyboard"' in html
                    assert 'id="airToggle"' in html
                async with s.get(h.base_url + "/static/style.css") as r:
                    assert r.status == 200
                    assert ".kbd-row" in await r.text()
                async with s.get(h.base_url + "/static/app.js") as r:
                    assert r.status == 200
                    js = await r.text()
                    assert "Mahony" in js
                    assert "device" in js and "motion" in js
                async with s.get(h.base_url + "/health") as r:
                    assert r.status == 200
                    body = await r.text()
                    assert "secret-token" not in body
                    assert json.loads(body)["ok"] is True
                async with s.get(h.base_url + "/static/../app.py") as r:
                    assert r.status == 404
        finally:
            await _stop(h)
    run(go())


# ---------------- auth ----------------
def test_auth_bad_token_closes_1008():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
            res = await c.auth(token="wrong", expect_ok=False)
            assert res["error"]["code"] == "unauthorized"
            close = await c.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1008
            await c.close()
        finally:
            await _stop(h)
    run(go())


def test_auth_success_and_no_token_server():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
            result = await c.auth()
            assert result["protocol"] == 1
            assert result["session"].startswith("s-")
            assert result["server"]["name"] == "kuuki-agent"
            await c.close()
        finally:
            await _stop(h)

        h2 = await _start(Harness(token="", token_required=False))
        try:
            c2 = await Client.connect(h2)
            result = await c2.auth(token="")
            assert result["session"].startswith("s-")
            await c2.close()
        finally:
            await _stop(h2)
    run(go())


def test_auth_required_first_frame_and_timeout():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
            await c.send({"v": 1, "k": "req", "id": 99, "op": "system.info", "args": {}})
            res = await c.recv_until(lambda f: f.get("k") == "res" and f.get("id") == 99)
            assert res["ok"] is False and res["error"]["code"] == "unauthorized"
            close = await c.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1008
            await c.close()
        finally:
            await _stop(h)

        h2 = Harness()
        h2.transport.limits["auth_timeout_ms"] = 180
        await _start(h2)
        try:
            c2 = await Client.connect(h2)
            res = await c2.recv_until(lambda f: f.get("k") == "res", timeout=2.0)
            assert res["ok"] is False and res["error"]["code"] == "unauthorized"
            close = await c2.recv_until(lambda f: f.get("k") == "close", timeout=2.0)
            assert close["code"] == 1008
            await c2.close()
        finally:
            await _stop(h2)
    run(go())


# ---------------- request ops ----------------
def test_ping_info_describe_and_errors():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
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
            # explicit falsy args accepted in system.ping
            pong2 = await c.request("system.ping", {"ts": 0, "echo": ""})
            assert pong2 == {"ts": 0, "echo": ""}
            await c.close()
        finally:
            await _stop(h)
    run(go())


def test_mouse_keyboard_clipboard_ops_over_ws():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
            await c.auth()
            # mouse
            r = await c.request("mouse.move_rel", {"dx": 10.6, "dy": -5.2})
            assert h.mouse.calls[-1] == ("move_rel", 10.6, -5.2)
            assert r["position"] == {"x": 111, "y": 195}
            await c.request("mouse.click", {"button": "right", "count": 2})
            assert h.mouse.calls[-1] == ("click", "right", 2)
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
            # last chord presses ctrl then c, releases c then ctrl
            tail = [(k, getattr(v, "name", v)) for k, v in h.keyboard.calls[-4:]]
            assert tail == [("press", "ctrl"), ("press", "c"), ("release", "c"), ("release", "ctrl")]

            # keyboard.paste uses clipboard + ctrl+v
            h.keyboard.calls.clear()
            r = await c.request("keyboard.paste", {"text": "你好，世界"})
            assert r == {"pasted": 5, "method": "clipboard", "restored": False}
            assert h.clipboard.text == "你好，世界"
            seq = [(k, getattr(v, "name", v)) for k, v in h.keyboard.calls]
            assert seq == [("press", "ctrl"), ("press", "v"), ("release", "v"), ("release", "ctrl")]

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

            # rejected key name
            err = await c.request("keyboard.key", {"key": "not-a-key"}, expect_ok=False)
            assert err["code"] == "bad_request"
            await c.close()
        finally:
            await _stop(h)
    run(go())


def test_disconnect_releases_pressed_buttons_and_keys():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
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
            await _stop(h)
    run(go())


def test_cancel_and_protocol_errors_and_ping():
    async def go():
        h = await _start(Harness())
        try:
            c = await Client.connect(h)
            await c.auth()
            # cancel keyboard.hold
            await c.send({"v": 1, "k": "req", "id": 50, "op": "keyboard.hold",
                          "args": {"key": "a", "ms": 1000}, "deadline_ms": 5000})
            await asyncio.sleep(0.05)
            await c.send({"v": 1, "k": "cancel", "id": 50})
            res = await c.recv_until(lambda f: f.get("k") == "res" and f.get("id") == 50)
            assert res["ok"] is False and res["error"]["code"] == "cancelled"
            # key has been released by finally
            assert any(k == "release" and getattr(v, "name", v) == "a" for k, v in h.keyboard.calls)

            # invalid json -> protocol error + close
            await c.ws.send_str("{not json")
            res = await c.recv_until(lambda f: f.get("k") == "res")
            assert res["ok"] is False and res["error"]["code"] == "protocol_error"
            close = await c.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1002
            await c.close()
        finally:
            await _stop(h)

        # server ping
        h2 = Harness()
        h2.transport.limits["ping_interval_ms"] = 120
        h2.transport.limits["idle_timeout_ms"] = 5000
        await _start(h2)
        try:
            c2 = await Client.connect(h2)
            await c2.auth()
            ping = await c2.recv_until(lambda f: f.get("k") == "ping", auto_pong=True, timeout=2)
            assert "ts" in ping
            r = await c2.request("system.ping", {"ts": 1, "echo": "ok"})
            assert r == {"ts": 1, "echo": "ok"}
            await c2.close()
        finally:
            await _stop(h2)

        # binary rejected
        h3 = await _start(Harness())
        try:
            c3 = await Client.connect(h3)
            await c3.auth()
            await c3.ws.send_bytes(b"\x00\x01")
            res = await c3.recv_until(lambda f: f.get("k") == "res")
            assert res["ok"] is False and res["error"]["code"] == "protocol_error"
            close = await c3.recv_until(lambda f: f.get("k") == "close")
            assert close["code"] == 1002
            await c3.close()
        finally:
            await _stop(h3)
    run(go())