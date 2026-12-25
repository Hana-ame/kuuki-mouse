"""Regression tests for the PeerJS/aiortc first-frame race.

aiortc emits `datachannel` from inside SCTP packet processing. If binding the
DataChannel is deferred to a later event-loop tick, the browser's first message
(the v1 auth frame) can arrive before any `message` listener exists and be
silently dropped, leaving the phone stuck at "已连上，正在认证…" until the
server's 10s auth timeout. Binding must be synchronous and attach message
listeners before returning.
"""
import asyncio

from peerjs.dataconnection import DataConnection
from peerjs.enums import ConnectionEventType


class FakeTransport:
    def getCapabilities(self):
        return {"maxMessageSize": 65536}


class FakeDataChannel:
    def __init__(self, state="connecting"):
        self.readyState = state
        self.binaryType = None
        self.bufferedAmount = 0
        self.transport = FakeTransport()
        self.sent = []
        self._listeners = {}

    def on(self, event, fn=None):
        if fn is None:
            def decorator(func):
                self.on(event, func)
                return func
            return decorator
        self._listeners.setdefault(event, []).append(fn)
        return fn

    def remove_all_listeners(self):
        self._listeners.clear()

    def send(self, data):
        self.sent.append(data)

    def emit_now(self, event, *args):
        """JSON-like for in-flight data: message listener must already exist."""
        for fn in list(self._listeners.get(event, [])):
            res = fn(*args)
            if asyncio.iscoroutine(res):
                asyncio.ensure_future(res)


def test_bind_attaches_message_listener_synchronously_and_never_drops_first_frame():
    async def run():
        conn = DataConnection(
            peerId="peer-1",
            provider=None,
            connectionId="dc_firstframe",
            serialization="json",
            reliable=True,
        )
        received = []
        conn.on(ConnectionEventType.Data, received.append)

        dc = FakeDataChannel()
        # bind_data_channel must be synchronous and listener-ready immediately.
        conn.bind_data_channel(dc)
        assert conn._dc is dc
        assert len(dc._listeners.get("message", [])) == 1

        # Simulate aiortc processing DCEP open and the first DATA chunk inside
        # the same event-loop tick: message listener must already exist.
        dc.readyState = "open"
        auth = b'{"v":1,"k":"auth","id":1,"protocol":1,"token":"t"}'
        dc.emit_now("message", auth)
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert received == [{"v": 1, "k": "auth", "id": 1, "protocol": 1, "token": "t"}]

    asyncio.run(run())


def test_bind_on_already_open_channel_sets_open_and_keeps_message_listener():
    async def run():
        conn = DataConnection(
            peerId="peer-2",
            provider=None,
            connectionId="dc_open",
            serialization="json",
            reliable=True,
        )
        dc = FakeDataChannel(state="open")
        opened = []
        conn.on(ConnectionEventType.Open, lambda: opened.append(True))
        conn.bind_data_channel(dc)
        assert conn.open is True
        assert opened == [True]
        assert len(dc._listeners.get("message", [])) == 1

    asyncio.run(run())