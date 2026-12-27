#!/usr/bin/env python3
"""Real browser touch E2E for the kuuki-mouse v2 phone touchpad.

Runs against Edge already exposed on the local 9413 CDP daemon, creates a
temporary tab with mobile touch emulation, serves web/ locally, and drives
real Input.dispatchTouchEvent -> browser pointer events.

Usage (Windows, with 9413 daemon running):
    .venv-win\\Scripts\\python.exe tests\\e2e_touch_9413.py
"""
from __future__ import annotations

import asyncio
import functools
import http.server
import json
import socketserver
import threading
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
CDP_VERSION_URL = "http://127.0.0.1:9413/json/version"

FAKE_WS = r"""
(() => {
  window.__fakeWsSent = [];
  class FakeWebSocket {
    constructor(url) {
      this.url = url;
      this.readyState = 0;
      window.__fakeWs = this;
      setTimeout(() => {
        this.readyState = 1;
        if (typeof this.onopen === 'function') this.onopen({ type: 'open' });
      }, 0);
    }
    send(data) {
      try { window.__fakeWsSent.push(JSON.parse(data)); }
      catch (e) { window.__fakeWsSent.push(String(data)); }
    }
    close() {
      if (this.readyState === 3) return;
      this.readyState = 3;
      if (typeof this.onclose === 'function') this.onclose({ type: 'close', code: 1000 });
    }
  }
  window.WebSocket = FakeWebSocket;
})();
"""


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self.next_id = 0

    async def send(self, method, params=None, session_id=None, timeout=30):
        self.next_id += 1
        mid = self.next_id
        msg = {"id": mid, "method": method, "params": params or {}}
        if session_id:
            msg["sessionId"] = session_id
        await self.ws.send(json.dumps(msg))
        while True:
            raw = await asyncio.wait_for(self.ws.recv(), timeout)
            data = json.loads(raw)
            if data.get("id") == mid:
                if "error" in data:
                    raise RuntimeError(f"{method}: {data['error']}")
                return data.get("result", {})


async def main():
    handler = functools.partial(QuietHandler, directory=str(WEB))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    ver = json.load(urllib.request.urlopen(CDP_VERSION_URL, timeout=5))
    ws = await websockets.connect(ver["webSocketDebuggerUrl"], max_size=40 * 1024 * 1024)
    cdp = CDP(ws)
    target_id = (await cdp.send("Target.createTarget", {"url": "about:blank"}))["targetId"]
    sid = (await cdp.send("Target.attachToTarget", {"targetId": target_id, "flatten": True}))["sessionId"]
    failures = []

    def check(name, got, want):
        ok = got == want
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
        if not ok:
            failures.append(name)
            print(f"       得到 {json.dumps(got, ensure_ascii=False)}")
            print(f"       期望 {json.dumps(want, ensure_ascii=False)}")

    async def ev(expr):
        r = await cdp.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, sid)
        if "exceptionDetails" in r:
            raise RuntimeError(json.dumps(r["exceptionDetails"], ensure_ascii=False)[:1200])
        return r.get("result", {}).get("value")

    async def frames():
        raw = await ev("JSON.stringify(window.__fakeWsSent)")
        return json.loads(raw or "[]")

    async def reset():
        await ev("""(() => {
            const t = window.__kuukiPad;
            t.cancelPadGesture();
            t.state.authed = true;
            t.state.dragLocked = false;
            t.state.dragPending = false;
            t.state.tapDragging = false;
            window.__fakeWsSent.length = 0;
            window.__pointerLog.length = 0;
            return true;
        })()""")

    async def touch(typ, points):
        await cdp.send("Input.dispatchTouchEvent", {"type": typ, "touchPoints": points}, sid)

    def pt(x, y, i):
        return {"x": round(x, 1), "y": round(y, 1), "id": i, "radiusX": 4, "radiusY": 4, "force": 1}

    def dy_sum(fr):
        return sum((f.get("args") or {}).get("dy", 0) or 0 for f in fr if f.get("op") == "mouse.scroll")

    def dx_sum(fr):
        return sum((f.get("args") or {}).get("dx", 0) or 0 for f in fr if f.get("op") == "mouse.scroll")

    def clicks(fr):
        return [(f.get("args") or {}) for f in fr if f.get("op") == "mouse.click"]

    def keys(fr):
        return [(f.get("args") or {}) for f in fr if f.get("op") == "keyboard.key"]

    def scrolls(fr):
        return [(f.get("args") or {}) for f in fr if f.get("op") == "mouse.scroll"]

    try:
        await cdp.send("Page.enable", {}, sid)
        await cdp.send("Runtime.enable", {}, sid)
        await cdp.send("Emulation.setDeviceMetricsOverride", {
            "width": 390, "height": 844, "deviceScaleFactor": 2, "mobile": True,
            "screenWidth": 390, "screenHeight": 844,
        }, sid)
        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5}, sid)
        await cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": FAKE_WS}, sid)
        url = f"http://127.0.0.1:{port}/index.html?debug=1#/ABCDE?token=testtoken"
        await cdp.send("Page.navigate", {"url": url}, sid)

        for _ in range(100):
            ok = await ev("!!(window.__kuukiPad && window.__fakeWs && window.__fakeWs.readyState === 1)")
            if ok:
                break
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError("page did not become ready")

        setup_raw = await ev(r"""(() => {
            const t = window.__kuukiPad;
            if (t.state.pending) {
                for (const item of t.state.pending.values()) clearTimeout(item.timer);
                t.state.pending.clear();
            }
            t.state.authed = true;
            t.state.stoppedReconnect = true;
            const tab = [...document.querySelectorAll('.tab')].find(b => b.dataset.tab === 'mouse');
            if (tab && !tab.classList.contains('active')) tab.click();
            const pad = document.getElementById('touchpad');
            window.__pointerLog = [];
            ['pointerdown','pointermove','pointerup','pointercancel','lostpointercapture'].forEach(type => {
                pad.addEventListener(type, e => {
                    if (window.__pointerLog.length < 400) {
                        window.__pointerLog.push({type, id:e.pointerId, x:Math.round(e.clientX), y:Math.round(e.clientY), pt:e.pointerType});
                    }
                }, true);
            });
            const r = pad.getBoundingClientRect();
            const wb = document.getElementById('btn-wheel-up').getBoundingClientRect();
            window.__fakeWsSent.length = 0;
            return JSON.stringify({
                vw: innerWidth, vh: innerHeight, touch: 'ontouchstart' in window,
                pad: {x:r.x, y:r.y, w:r.width, h:r.height},
                wheel: {x:wb.x, y:wb.y, w:wb.width, h:wb.height},
                active: document.getElementById('view-mouse').classList.contains('active'),
                connOpen: !!(t.state.conn && t.state.conn.open),
            });
        })()""")
        setup = json.loads(setup_raw)
        print("--- 真实 Edge 移动端触控 E2E（9413 CDP） ---")
        print("  setup", json.dumps(setup, ensure_ascii=False))
        check("移动端视口 390x844", [setup["vw"], setup["vh"]], [390, 844])
        check("浏览器开启触摸事件", setup["touch"], True)
        check("触摸板可见且在鼠标页", setup["pad"]["w"] > 200 and setup["pad"]["h"] > 200 and setup["active"], True)

        r = setup["pad"]
        cx = r["x"] + r["w"] / 2
        cy = r["y"] + r["h"] / 2
        p1x, p2x = cx - 35, cx + 35

        async def start_two(y=cy):
            await touch("touchStart", [pt(p1x, y, 1)])
            await touch("touchStart", [pt(p1x, y, 1), pt(p2x, y, 2)])
            await touch("touchMove", [pt(p1x, y, 1), pt(p2x, y, 2)])  # 基线

        async def two_finger_swipe(steps=12, step=9, pause_before_end=0.0):
            y = cy
            for i in range(steps):
                y += step
                await asyncio.sleep(0.016)
                await touch("touchMove", [pt(p1x, y, 1), pt(p2x, y, 2)])
            if pause_before_end:
                await asyncio.sleep(pause_before_end)
            before = await frames()
            await touch("touchEnd", [])
            return before, y

        # 1) 双指快滑后停住 70ms 再松手：真实浏览器不补发惯性
        print("  -- 双指停顿后松手 --")
        await reset()
        await start_two()
        before, _ = await two_finger_swipe(pause_before_end=0.07)
        await asyncio.sleep(0.14)
        after = await frames()
        check("真实双指滑动产生了滚轮事件", dy_sum(before) > 0, True)
        check("真实双指滑动不误发右键", clicks(before), [])
        check("停住 70ms 再松手不补发惯性滚动", dy_sum(after), dy_sum(before))
        log = json.loads(await ev("JSON.stringify(window.__pointerLog.filter(x=>x.type==='pointerdown'||x.type==='pointerup'))"))
        check("CDP 产生真实 touch 类型 pointer 事件", [x["pt"] for x in log], ["touch", "touch", "touch", "touch"])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 2) 双指快滑立即松手：真实浏览器惯性续滚
        print("  -- 双指快速甩动惯性 --")
        await reset()
        await start_two()
        _, _ = await two_finger_swipe()
        at_release_before = await frames()
        await asyncio.sleep(0.14)
        after_inertia = await frames()
        check("真实双指快滑松手后惯性续滚", dy_sum(after_inertia) > dy_sum(at_release_before), True)
        check("真实惯性滚动不误发右键", clicks(after_inertia), [])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 3) 双指轻放后抬起一指，剩余手指滑动 > 8px：不误发右键
        print("  -- 双指转单指滑动 --")
        await reset()
        await touch("touchStart", [pt(p1x, cy, 11)])
        await touch("touchStart", [pt(p1x, cy, 11), pt(p2x, cy, 12)])
        await touch("touchMove", [pt(p1x, cy, 11), pt(p2x, cy, 12)])
        # 抬起第一指：CDP touchEnd 的 touchPoints 是要结束的手指，只结束 id=11
        await touch("touchEnd", [pt(p1x, cy, 11)])
        await asyncio.sleep(0.02)
        await touch("touchMove", [pt(p2x, cy + 35, 12)])
        await asyncio.sleep(0.02)
        await touch("touchEnd", [])
        await asyncio.sleep(0.03)
        fr = await frames()
        check("真实双指转单指滑动后松手不误发右键", clicks(fr), [])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 4) 单手锚定张开：优先捏合 Ctrl 按下 + 正向缩放，结束后释放
        print("  -- 单手锚定捏合 --")
        await reset()
        await touch("touchStart", [pt(cx - 20, cy, 21)])
        await touch("touchStart", [pt(cx - 20, cy, 21), pt(cx + 20, cy, 22)])
        await touch("touchMove", [pt(cx - 20, cy, 21), pt(cx + 20, cy, 22)])  # 基线间距 40
        await asyncio.sleep(0.016)
        await touch("touchMove", [pt(cx - 60, cy, 21), pt(cx + 20, cy, 22)])  # 间距 80，平均位移 20
        await asyncio.sleep(0.016)
        fr = await frames()
        check("真实单手锚定张开优先进入捏合并按下 Ctrl", keys(fr), [{"key": "ctrl", "action": "press"}])
        await touch("touchMove", [pt(cx - 80, cy, 21), pt(cx + 20, cy, 22)])  # 间距 100 -> 放大
        await asyncio.sleep(0.016)
        fr = await frames()
        check("真实锚定捏合发送正向滚轮缩放", dy_sum(fr) > 0, True)
        await touch("touchEnd", [])
        fr = await frames()
        check("真实捏合松手释放 Ctrl 且不误发右键",
              [keys(fr), clicks(fr)],
              [[{"key": "ctrl", "action": "press"}, {"key": "ctrl", "action": "release"}], []])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 5) 双指滚动中 touchCancel：不补发惯性/右键
        print("  -- 真实 touchCancel --")
        await reset()
        await start_two()
        for i in range(12):
            y = cy + (i + 1) * 9
            await asyncio.sleep(0.016)
            await touch("touchMove", [pt(p1x, y, 31), pt(p2x, y, 32)])
        before_cancel = await frames()
        await touch("touchCancel", [])
        await asyncio.sleep(0.14)
        after_cancel = await frames()
        check("真实 touchCancel 后不补发惯性、不误发右键",
              [dy_sum(after_cancel), clicks(after_cancel)], [dy_sum(before_cancel), []])
        log_cancel = json.loads(await ev("JSON.stringify(window.__pointerLog.filter(x=>x.type==='pointercancel'))"))
        check("真实 touchCancel 产生 pointercancel", len(log_cancel) >= 1, True)
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 6) 惯性中真实触摸滚轮按钮：立即停止惯性
        wheel = setup["wheel"]
        if wheel["w"] > 0 and wheel["y"] >= 0 and wheel["y"] + wheel["h"] <= setup["vh"]:
            print("  -- 滚轮按钮打断惯性 --")
            await reset()
            await start_two()
            await two_finger_swipe()
            await asyncio.sleep(0.024)
            await touch("touchStart", [pt(wheel["x"] + wheel["w"] / 2, wheel["y"] + wheel["h"] / 2, 41)])
            after_press = await frames()
            await asyncio.sleep(0.14)
            after_wait = await frames()
            check("真实按下滚轮按钮后惯性停止且不叠加滚动", dy_sum(after_wait), dy_sum(after_press))
            await touch("touchEnd", [])
            await ev("window.__kuukiPad.cancelPadGesture()")
        else:
            print("  skip 滚轮按钮不在当前视口内", wheel)

        # 7) 边界情况：板外起手、贴边拖出、圆角内起手、双指滑出底边
        print("  -- 边界：板外起手不误触 --")
        await reset()
        await touch("touchStart", [pt(r["x"] - 6, cy, 71)])
        await asyncio.sleep(0.016)
        await touch("touchMove", [pt(r["x"] - 6, cy + 20, 71)])
        await asyncio.sleep(0.016)
        await touch("touchEnd", [])
        await asyncio.sleep(0.03)
        fr = await frames()
        active_outside = await ev("document.getElementById('touchpad').classList.contains('active')")
        plog = json.loads(await ev("JSON.stringify(window.__pointerLog)"))
        check("从触摸板外起手不触发触摸板/不发帧", [fr, active_outside, plog], [[], False, []])

        print("  -- 边界：贴右边缘起手并拖出板外 --")
        await reset()
        right = r["x"] + r["w"]
        edge_x = right - 6
        await touch("touchStart", [pt(edge_x, cy, 72)])
        for nx in (edge_x + 5, edge_x + 10, edge_x + 14):
            await asyncio.sleep(0.016)
            await touch("touchMove", [pt(nx, cy, 72)])
        await asyncio.sleep(0.05)
        fr = await frames()
        active_mid = await ev("document.getElementById('touchpad').classList.contains('active')")
        plog = json.loads(await ev("JSON.stringify(window.__pointerLog)"))
        moves = [(f.get("args") or {}) for f in fr if f.get("op") == "mouse.move_rel"]
        out_moves = [x for x in plog if x["type"] == "pointermove" and x["x"] > right]
        check("贴右边缘起手可正常移动光标", any((m.get("dx") or 0) > 0 for m in moves), True)
        check("拖出触摸板右侧仍收到 pad pointermove（指针捕获）", len(out_moves) >= 1, True)
        await touch("touchEnd", [])
        await asyncio.sleep(0.03)
        fr = await frames()
        active_after = await ev("document.getElementById('touchpad').classList.contains('active')")
        check("拖出板外松开不误发点击且 active 清理", [clicks(fr), active_mid, active_after], [[], True, False])
        await ev("window.__kuukiPad.cancelPadGesture()")

        print("  -- 边界：圆角内起手斜向拖动 --")
        await reset()
        corner_x, corner_y = r["x"] + 12, r["y"] + 12
        await touch("touchStart", [pt(corner_x, corner_y, 73)])
        for i in range(1, 5):
            await asyncio.sleep(0.016)
            await touch("touchMove", [pt(corner_x + i * 9, corner_y + i * 7, 73)])
        await asyncio.sleep(0.05)
        fr = await frames()
        moves = [(f.get("args") or {}) for f in fr if f.get("op") == "mouse.move_rel"]
        check("圆角内起手斜向拖动产生 dx/dy 位移",
              [any((m.get("dx") or 0) > 0 for m in moves), any((m.get("dy") or 0) > 0 for m in moves)],
              [True, True])
        check("圆角内拖动不误发左键 click", clicks(fr), [])
        await touch("touchEnd", [])
        await asyncio.sleep(0.03)
        check("圆角拖动松开后不误发 click", clicks(await frames()), [])
        await ev("window.__kuukiPad.cancelPadGesture()")

        print("  -- 边界：双指滑出底边仍继续滚动 --")
        await reset()
        bottom = r["y"] + r["h"]
        ty = bottom - 22
        await touch("touchStart", [pt(p1x, ty, 74)])
        await touch("touchStart", [pt(p1x, ty, 74), pt(p2x, ty, 75)])
        await touch("touchMove", [pt(p1x, ty, 74), pt(p2x, ty, 75)])
        await asyncio.sleep(0.016)
        before_outside = None
        for _ in range(10):
            ty += 9
            if ty > bottom and before_outside is None:
                before_outside = dy_sum(await frames())
            await asyncio.sleep(0.016)
            await touch("touchMove", [pt(p1x, ty, 74), pt(p2x, ty, 75)])
        await asyncio.sleep(0.03)
        fr = await frames()
        active_out = await ev("document.getElementById('touchpad').classList.contains('active')")
        if before_outside is None:
            before_outside = 0
        check("双指越过底边后仍继续发送滚轮", dy_sum(fr) > before_outside, True)
        out_moves = json.loads(await ev(f"JSON.stringify(window.__pointerLog.filter(x=>x.type==='pointermove' && x.y > {bottom}))"))
        check("双指越过底边后仍收到 pad pointermove", len(out_moves) >= 1, True)
        await asyncio.sleep(0.05)
        await touch("touchEnd", [])
        await asyncio.sleep(0.04)
        fr = await frames()
        active_after = await ev("document.getElementById('touchpad').classList.contains('active')")
        check("双指从板外松开不误发右键且清理 active", [clicks(fr), active_out, active_after], [[], True, False])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 8) 边界：圆角附近 tap-then-drag
        print("  -- 边界：角落轻击后拖动 --")
        await reset()
        tx, ty2 = r["x"] + r["w"] - 30, r["y"] + r["h"] - 30
        await touch("touchStart", [pt(tx, ty2, 76)])
        await asyncio.sleep(0.02)
        await touch("touchEnd", [])
        await asyncio.sleep(0.04)
        first_tap_frames = await frames()
        await touch("touchStart", [pt(tx, ty2, 77)])
        await asyncio.sleep(0.02)
        await touch("touchMove", [pt(tx - 12, ty2 - 8, 77)])
        await asyncio.sleep(0.03)
        await touch("touchMove", [pt(tx - 30, ty2 - 20, 77)])
        await asyncio.sleep(0.05)
        await touch("touchEnd", [])
        await asyncio.sleep(0.04)
        fr = await frames()
        ops = [f.get("op") for f in fr]
        tap_dragging_after = await ev("window.__kuukiPad.state.tapDragging")
        check("角落第一击待定时不提前发 click", clicks(first_tap_frames), [])
        check("角落轻击后拖动发 down→move_rel→up 且不发 click",
              [ops.count("mouse.down"), any(op == "mouse.move_rel" for op in ops),
               ops[-1] if ops else None, clicks(fr), tap_dragging_after],
              [1, True, "mouse.up", [], False])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 9) 边界：第二指落在板外不应被当成双指手势
        print("  -- 边界：第二指落在板外 --")
        await reset()
        await touch("touchStart", [pt(cx, cy, 78)])
        await asyncio.sleep(0.016)
        outside_x = r["x"] - 5
        await touch("touchStart", [pt(cx, cy, 78), pt(outside_x, cy, 79)])
        await asyncio.sleep(0.016)
        await touch("touchMove", [pt(cx, cy + 45, 78), pt(outside_x, cy, 79)])
        await asyncio.sleep(0.05)
        fr = await frames()
        plog = json.loads(await ev("JSON.stringify(window.__pointerLog)"))
        pad_downs = [x for x in plog if x["type"] == "pointerdown"]
        check("第二指在板外时 pad 只收到单指 down", len(pad_downs), 1)
        check("第二指在板外不误触发滚轮，仍按单指移动光标",
              [scrolls(fr), any(f.get("op") == "mouse.move_rel" for f in fr)],
              [[], True])
        await touch("touchEnd", [])
        await asyncio.sleep(0.04)
        fr = await frames()
        check("第二指在板外松开不误发右键/滚轮", [clicks(fr), scrolls(fr)], [[], []])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 10) 边界：捏合中第三指介入，3→2 后重新建基线再滚动
        print("  -- 边界：三指介入后 3→2 重基线 --")
        await reset()
        await touch("touchStart", [pt(cx - 20, cy, 81)])
        await touch("touchStart", [pt(cx - 20, cy, 81), pt(cx + 20, cy, 82)])
        await touch("touchMove", [pt(cx - 20, cy, 81), pt(cx + 20, cy, 82)])
        await asyncio.sleep(0.016)
        await touch("touchMove", [pt(cx - 60, cy, 81), pt(cx + 20, cy, 82)])
        await asyncio.sleep(0.016)
        await touch("touchMove", [pt(cx - 80, cy, 81), pt(cx + 20, cy, 82)])
        await asyncio.sleep(0.016)
        fr_pinch = await frames()
        check("三指介入前已进入捏合并按下 Ctrl",
              [keys(fr_pinch), dy_sum(fr_pinch) > 0],
              [[{"key": "ctrl", "action": "press"}], True])
        await touch("touchStart", [pt(cx - 80, cy, 81), pt(cx + 20, cy, 82), pt(cx, cy + 45, 83)])
        await asyncio.sleep(0.016)
        fr_three_down = await frames()
        check("第三指落下立刻释放 Ctrl", keys(fr_three_down),
              [{"key": "ctrl", "action": "press"}, {"key": "ctrl", "action": "release"}])
        dy_before_three_move = dy_sum(fr_three_down)
        for i in range(1, 4):
            await asyncio.sleep(0.016)
            await touch("touchMove", [pt(cx - 80, cy + i * 10, 81),
                                      pt(cx + 20, cy + i * 10, 82),
                                      pt(cx, cy + 45 + i * 10, 83)])
        fr_three = await frames()
        check("三指阶段不再继续缩放滚轮", dy_sum(fr_three), dy_before_three_move)
        # 只抬起第三指，留两指
        await touch("touchEnd", [pt(cx, cy + 75, 83)])
        await asyncio.sleep(0.03)
        plog = json.loads(await ev("JSON.stringify(window.__pointerLog.filter(x=>x.type==='pointerup'))"))
        check("3→2 仅抬起第三指，前两指仍保持", len(plog), 1)
        dy_before_rebase = dy_sum(await frames())
        base_y = cy + 30
        for i in range(1, 6):
            await asyncio.sleep(0.016)
            await touch("touchMove", [pt(cx - 80, base_y + i * 7, 81), pt(cx + 20, base_y + i * 7, 82)])
        await asyncio.sleep(0.03)
        fr_rebased = await frames()
        check("3→2 重基线后双指同向滑动重新产生滚轮", dy_sum(fr_rebased) > dy_before_rebase, True)
        check("3→2 重基线后不重复按下 Ctrl", keys(fr_rebased),
              [{"key": "ctrl", "action": "press"}, {"key": "ctrl", "action": "release"}])
        await touch("touchEnd", [])
        await asyncio.sleep(0.04)
        fr_rebased_up = await frames()
        check("3→2 收尾松开不误发右键", clicks(fr_rebased_up), [])
        await ev("window.__kuukiPad.cancelPadGesture()")

        # 11) 真实连接断开（fake WS close 触发 onConnGone）：清理 active/手势
        print("  -- 真实断连清理 --")
        await reset()
        await touch("touchStart", [pt(cx - 20, cy, 51)])
        await touch("touchStart", [pt(cx - 20, cy, 51), pt(cx + 20, cy, 52)])
        await touch("touchMove", [pt(cx - 20, cy, 51), pt(cx + 20, cy, 52)])
        await touch("touchMove", [pt(cx - 60, cy, 51), pt(cx + 20, cy, 52)])
        await ev("window.__fakeWs.close()")
        await asyncio.sleep(0.05)
        state_after = json.loads(await ev("""JSON.stringify({
            conn: window.__kuukiPad.state.conn,
            active: document.getElementById('touchpad').classList.contains('active'),
            authed: window.__kuukiPad.state.authed
        })"""))
        check("真实连接关闭后清理 conn/authed/触摸板 active",
              [state_after["conn"], state_after["authed"], state_after["active"]],
              [None, False, False])

        print("\n全部通过" if not failures else f"\n{len(failures)} 项失败")
        return 1 if failures else 0
    finally:
        try:
            await cdp.send("Target.closeTarget", {"targetId": target_id}, timeout=5)
        except Exception:
            pass
        try:
            await ws.close()
        except Exception:
            pass
        httpd.shutdown()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))