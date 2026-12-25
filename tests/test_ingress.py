"""Tests for the multi-source ingress classifier (peerjs + ws + alpha)."""
from __future__ import annotations

import asyncio
import time

from remote.app.bootstrap import build_runtime
from remote.core.ingress import (
    CHUNK_KEY,
    FrameClassifier,
    IngressPacket,
    MultiSourceIngress,
    encode_frames,
)


def run(coro):
    return asyncio.run(coro)


def _runtime():
    class M:
        pass
    return build_runtime()


def test_classifier_builtin_matrix_and_alpha_extension():
    fc = FrameClassifier()
    assert fc.classify({"v": 1, "k": "auth", "id": 1}).protocol == "link/1"
    assert fc.classify({"v": 1, "k": "whatever"}).protocol == "link/1"  # session validates kind
    chunk = encode_frames({"v": 1, "k": "res", "id": 1, "ok": True, "result": "x" * 5000})
    assert len(chunk) > 1 and CHUNK_KEY in chunk[0]
    c = fc.classify(chunk[0])
    assert c.protocol == "chunk/1" and c.frame is chunk[0]
    assert fc.classify({CHUNK_KEY: "id", "n": 0, "total": 0, "d": ""}).protocol == "invalid"
    # old main.py/web PeerJS request shape
    leg = fc.classify({"id": 7, "op": "mouse.move_rel", "args": {"dx": 1, "dy": 2}})
    assert leg.protocol == "legacy/peerjs"
    assert fc.classify('{"v":1,"k":"ping"}').protocol == "link/1"
    assert fc.classify(b"\x00\x01").protocol == "binary"
    bad = fc.classify("{not json")
    assert bad.protocol == "invalid" and "JSON" in bad.reason
    assert fc.classify([1, 2, 3]).protocol == "invalid"
    assert fc.classify({"hello": "world"}).protocol == "invalid"

    # alpha plugin classifier registers and is evaluated before built-ins
    ext = fc.register_protocol(
        "alpha/telemetry",
        lambda d: isinstance(d, dict) and d.get("alpha") == "telemetry",
        handler=lambda channel, frame, meta: None,
        priority=100,
    )
    assert ext.name == "alpha/telemetry"
    assert fc.classify({"alpha": "telemetry", "x": 1}).protocol == "alpha/telemetry"
    assert fc.classify({"v": 1, "k": "ping"}).protocol == "link/1"
    fc.unregister_protocol("alpha/telemetry")
    assert fc.classify({"alpha": "telemetry", "x": 1}).protocol == "invalid"
    try:
        fc.register_protocol("link/1", lambda d: True)
        assert False, "built-in protocol must not be overridable"
    except ValueError:
        pass


def test_multi_source_registry_peerjs_preferred_ws_retained_alpha_added():
    ingress = MultiSourceIngress(_runtime().router, _runtime().coordinator, token="t")
    desc = ingress.describe()
    assert set(desc["sources"]) == {"peerjs", "ws"}
    assert desc["sources"]["peerjs"]["preferred"] is True
    assert desc["sources"]["peerjs"]["enabled"] is True
    assert desc["sources"]["ws"]["preferred"] is False
    assert desc["sources"]["ws"]["enabled"] is False

    ingress.register_source("alpha", description="custom tunnel")
    desc = ingress.describe()
    assert set(desc["sources"]) == {"peerjs", "ws", "alpha"}
    assert desc["sources"]["alpha"]["enabled"] is True
    assert "link/1" in desc["protocols"] and "chunk/1" in desc["protocols"]
    assert "legacy/peerjs" in desc["protocols"]
    # disabled source refuses channels/ingest until explicitly enabled
    try:
        ingress.open_channel("ws", "w-blocked")
        assert False, "disabled source must not open a channel"
    except RuntimeError:
        pass
    try:
        ingress.ingest(IngressPacket("ws", "w-blocked", {"v": 1, "k": "ping"}))
        assert False, "disabled source must not ingest"
    except RuntimeError:
        pass
    # preferred flag can be downgraded explicitly (no sticky or)
    ingress.register_source("alpha", preferred=True)
    ingress.register_source("alpha", preferred=False)
    assert ingress.describe()["sources"]["alpha"]["preferred"] is False


def test_ingest_from_peerjs_ws_and_alpha_feeds_same_classifier():
    async def go():
        rt = _runtime()
        ingress = MultiSourceIngress(rt.router, rt.coordinator, token="tok", token_required=True)
        # WS is retained but disabled by default; enable explicitly for this test.
        ingress.register_source("ws", enabled=True)

        # 1) peerjs source: auth through ingress.ingest(auto channel with noop send)
        p_ch = ingress.ingest(IngressPacket("peerjs", "p1", {
            "v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "tok",
            "client": {"name": "test"},
        }))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not (p_ch.session and p_ch.session.authenticated):
            await asyncio.sleep(0.01)
        assert p_ch.session is not None and p_ch.session.authenticated

        # 2) ws source: same Link v1 auth frame through the same ingress
        w_ch = ingress.ingest(IngressPacket("ws", "w1", {
            "v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "tok",
            "client": {"name": "test-ws"},
        }))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not (w_ch.session and w_ch.session.authenticated):
            await asyncio.sleep(0.01)
        assert w_ch.session is not None and w_ch.session.authenticated
        assert not w_ch.chunked and p_ch.chunked  # PeerJS gets app-level chunking

        # 3) alpha source: registered protocol handler receives data + replies
        seen = []
        replies = []

        async def alpha_handler(channel, frame, meta):
            seen.append((channel.source, channel.connection_id, frame, meta))
            return {"alpha": "ack", "got": frame["x"]}

        ingress.register_source("alpha", description="custom tunnel")
        ingress.register_protocol(
            "alpha/hello",
            lambda d: isinstance(d, dict) and d.get("alpha") == "hello",
            alpha_handler,
            source="alpha",
        )
        alpha_ch = ingress.open_channel(
            "alpha", "a1", send=lambda obj: _collect(replies, obj),
            link_mode=False, chunked=False, meta={"tag": "test-alpha"},
        )
        assert ingress.ingest(IngressPacket("alpha", "a1", {"alpha": "hello", "x": 42})).closed is False
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not replies:
            await asyncio.sleep(0.01)
        assert len(seen) == 1
        src, cid, frame, meta = seen[0]
        assert (src, cid, frame["x"], meta["tag"]) == ("alpha", "a1", 42, "test-alpha")
        assert replies == [{"alpha": "ack", "got": 42}]

        desc = ingress.describe()
        assert desc["classification_counts"].get("link/1", 0) >= 2
        assert desc["classification_counts"].get("alpha/hello", 0) == 1
        assert desc["active_channels"] >= 3
        assert desc["sources"]["peerjs"]["active_channels"] == 1
        assert desc["sources"]["ws"]["active_channels"] == 1
        assert desc["sources"]["alpha"]["active_channels"] == 1

        # alpha handler is source-scoped: same frame from peerjs is rejected
        await ingress.close()
    run(go())


async def _collect(lst, obj):
    lst.append(obj)


def test_ws_source_parse_invalid_json_and_classifier_stats():
    async def go():
        rt = _runtime()
        ingress = MultiSourceIngress(rt.router, rt.coordinator, token="tok")
        ingress.register_source("ws", enabled=True)
        sent = []

        async def send(obj):
            sent.append(obj)

        ch = ingress.open_channel("ws", "w-bad", send=send, link_mode=True, chunked=False)
        ch.receive("{not json")
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not sent:
            await asyncio.sleep(0.01)
        assert any(f.get("k") == "res" and f.get("error", {}).get("code") == "protocol_error" for f in sent)
        assert any(f.get("k") == "close" and f.get("code") == 1002 for f in sent)
        assert ingress.classification_counts["invalid"] >= 1
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not ch.closed:
            await asyncio.sleep(0.01)
        assert ch.closed
        await ingress.close()
    run(go())


def test_ws_ingress_source_can_authenticate_and_request_without_http_server():
    async def go():
        rt = build_runtime()
        ingress = MultiSourceIngress(rt.router, rt.coordinator, token="tok")
        ingress.register_source("ws", enabled=True)
        sent = []

        async def send(obj):
            sent.append(obj)

        ch = ingress.open_channel("ws", "w-ok", send=send, link_mode=True, chunked=False)
        ch.receive({"v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "tok"})
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not (ch.session and ch.session.authenticated):
            await asyncio.sleep(0.01)
        assert ch.session and ch.session.authenticated
        ch.receive({"v": 1, "k": "req", "id": 2, "op": "system.ping", "args": {"ts": 1, "echo": "ws"}})
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not any(f.get("id") == 2 for f in sent):
            await asyncio.sleep(0.01)
        assert any(f.get("k") == "res" and f.get("id") == 2 and f.get("result") == {"ts": 1, "echo": "ws"}
                   for f in sent)
        await ingress.close()
    run(go())