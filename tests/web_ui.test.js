// web/ 手机 pad 前端逻辑测试（GitHub Pages + PeerJS 传输，不依赖真实浏览器/网络）
//
// 从仓库根跑: node tests/web_ui.test.js
'use strict';

const fs = require('fs');
const path = require('path');

const ROOT = path.resolve(__dirname, '..');
const HTML = path.join(ROOT, 'web', 'index.html');
const CSS = path.join(ROOT, 'web', 'style.css');
const APP = path.join(ROOT, 'web', 'app.js');

const html = fs.readFileSync(HTML, 'utf8');
const css = fs.readFileSync(CSS, 'utf8');
const src = fs.readFileSync(APP, 'utf8');

let fail = 0;
function check(name, got, want) {
    const ok = JSON.stringify(got) === JSON.stringify(want);
    if (!ok) {
        fail += 1;
        console.log(`  FAIL ${name}\n       得到 ${JSON.stringify(got)}\n       期望 ${JSON.stringify(want)}`);
    } else {
        console.log(`  ok   ${name}`);
    }
}

// ---------------- 静态资源与 PeerJS-only 检查 ----------------
console.log('--- GitHub Pages 静态资源 ---');
check('index.html 引用 style.css', html.includes('href="style.css"'), true);
check('index.html 引用 vendor/peerjs.min.js', html.includes('src="vendor/peerjs.min.js"'), true);
check('index.html 引用 app.js', html.includes('src="app.js"'), true);
check('index.html 不再引用 /static/ 或 mqtt', html.includes('/static/') || html.includes('mqtt'), false);
check('index.html 无第三方 CDN 回退', /unpkg|cdn\.|document\.write/.test(html), false);
check('index.html 包含 CSP', html.includes('Content-Security-Policy') && html.includes("script-src 'self'"), true);
check('vendor/peerjs.min.js 存在', fs.existsSync(path.join(ROOT, 'web', 'vendor', 'peerjs.min.js')), true);
check('app.js 不包含 WebSocket / /ws / location.host',
    /WebSocket|\/ws\b|location\.host/.test(src), false);
check('app.js 使用 PeerJS 建立 DataConnection',
    src.includes('new Peer()') && src.includes('peer.connect(') && src.includes("serialization: 'json'"), true);
check('style.css 包含手机键盘样式', css.includes('.kbd-row'), true);
check('键盘页所有键平铺铺满（无滚动/拖动，上方不留空）',
    /#view-keys \{[^}]*overflow: hidden/.test(css)
    && /\.mod-strip \{[^}]*display: grid/.test(css)
    && /\.kbd-row \{[^}]*flex: 1 1 0/.test(css)
    && /\.kbd \{[^}]*flex: 1 1 auto/.test(css)
    && !css.includes('overflow-x: auto')
    && !css.includes('margin-top: auto'), true);
check('键盘页没有任何提示文字（Google 拼音布局等）', html.includes('kbdHint') || html.includes('Google 拼音式布局') || src.includes('Google 拼音式布局') || src.includes('kbdHint') || css.includes('.keyboard-hint'), false);

// ---------------- PWA 安装条件（manifest + 192/512 PNG 图标 + service worker） ----------------
console.log('--- PWA installability ---');
check('index.html 引用 manifest.json', html.includes('rel="manifest" href="manifest.json"'), true);
check('index.html 引用 apple-touch-icon', html.includes('rel="apple-touch-icon"'), true);
const manifestPath = path.join(ROOT, 'web', 'manifest.json');
const swPath = path.join(ROOT, 'web', 'sw.js');
check('manifest.json 存在', fs.existsSync(manifestPath), true);
const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8'));
check('manifest display=standalone', manifest.display, 'standalone');
check('manifest start_url/scope 相对当前目录', [manifest.start_url, manifest.scope], ['./', './']);
const iconSpecs = [
    ['icons/icon-192.png', 192],
    ['icons/icon-512.png', 512],
    ['icons/maskable-512.png', 512],
    ['icons/apple-touch-icon.png', 180],
];
for (const [rel, size] of iconSpecs) {
    const p = path.join(ROOT, 'web', rel);
    let dims = null;
    if (fs.existsSync(p)) {
        const b = fs.readFileSync(p);
        if (b.slice(1, 4).toString() === 'PNG') dims = [b.readUInt32BE(16), b.readUInt32BE(20)];
    }
    check(`${rel} 存在且为 ${size}x${size} PNG`, dims, [size, size]);
}
const iconPurposes = (manifest.icons || []).map((i) => `${i.sizes}:${i.purpose || 'any'}:${i.type}`);
check('manifest icons 覆盖 192/512 any + maskable', iconPurposes.includes('192x192:any:image/png') && iconPurposes.includes('512x512:any:image/png') && iconPurposes.includes('512x512:maskable:image/png'), true);
check('sw.js 存在并实现 fetch handler', fs.existsSync(swPath) && fs.readFileSync(swPath, 'utf8').includes("addEventListener('fetch'"), true);
check('app.js 注册 ./sw.js', src.includes("register('./sw.js'"), true);

// ---------------- 最小 DOM 桩 ----------------
const els = {};
function mkEl(tag) {
    const cls = new Set();
    const el = {
        tagName: tag, children: [], dataset: {}, style: {}, value: '', innerHTML: '',
        checked: false, disabled: false, listeners: {},
        classList: {
            add: (...c) => c.forEach((x) => cls.add(x)),
            remove: (...c) => c.forEach((x) => cls.delete(x)),
            toggle: (c, on) => { if (on === undefined ? !cls.has(c) : on) cls.add(c); else cls.delete(c); },
            contains: (c) => cls.has(c),
        },
        appendChild(c) { this.children.push(c); return c; },
        addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
        emit(type, ev = {}) { for (const fn of (this.listeners[type] || [])) fn(ev); },
        contains() { return false; },
        focus(opts) {
            this.focused = true;
            this.focusCount = (this.focusCount || 0) + 1;
            this.lastFocusOpts = opts;
        },
        blur() {
            this.focused = false;
            this.blurCount = (this.blurCount || 0) + 1;
        },
        setPointerCapture(id) { this.captured = id; },
        releasePointerCapture(id) { this.released = id; },
        getBoundingClientRect() { return { width: 320, height: 320, left: 0, top: 0, right: 320, bottom: 320 }; },
    };
    Object.defineProperty(el, 'className', {
        get: () => [...cls].join(' '),
        set: (v) => { cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => cls.add(c)); },
    });
    Object.defineProperty(el, 'textContent', {
        get: () => el._text || '',
        set: (v) => { el._text = String(v); if (v === '') el.children.length = 0; },
    });
    return el;
}
const TAB_NAMES = ['mouse', 'keys', 'text', 'air'];
const tabs = TAB_NAMES.map((name, i) => {
    const b = mkEl('button');
    b.dataset.tab = name;
    if (i === 0) b.classList.add('active');
    return b;
});
const views = TAB_NAMES.map((name, i) => {
    const v = mkEl('section');
    v.id = 'view-' + name;
    if (i === 0) v.classList.add('active');
    return v;
});
global.document = {
    getElementById: (id) => (els[id] = els[id] || mkEl('div')),
    createElement: mkEl,
    querySelectorAll: (sel) => {
        if (sel === '.tab') return tabs;
        if (sel === '.view') return views;
        return [];
    },
    activeElement: null,
};
global.window = {
    listeners: {},
    addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
    removeEventListener(type, fn) {
        const a = this.listeners[type] || [];
        const i = a.indexOf(fn);
        if (i >= 0) a.splice(i, 1);
    },
    emit(type, ev = {}) { for (const fn of [...(this.listeners[type] || [])]) fn(ev); },
    isSecureContext: true,
    DeviceMotionEvent: undefined, DeviceOrientationEvent: undefined,
};
const store = new Map();
global.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
};
const localStore = new Map();
global.localStorage = {
    getItem: (k) => (localStore.has(k) ? localStore.get(k) : null),
    setItem: (k, v) => localStore.set(k, String(v)),
    removeItem: (k) => localStore.delete(k),
    clear: () => localStore.clear(),
};
global.history = {
    calls: [],
    replaceState(...args) { this.calls.push(args); },
};
global.location = { hash: '#/ABCDE?token=s3cret', pathname: '/v2/', search: '?debug=1' };
Object.defineProperty(global, 'navigator', { value: { vibrate() {} }, configurable: true, writable: true });
global.requestAnimationFrame = (fn) => setTimeout(fn, 0);

// ---------------- 假 PeerJS ----------------
class FakeConn {
    constructor() { this.handlers = {}; this.sent = []; this.open = true; }
    on(ev, fn) { this.handlers[ev] = fn; }
    send(m) { this.sent.push(m); }
    close() { this.open = false; if (this.handlers.close) this.handlers.close(); }
}
class FakePeer {
    constructor() { this.handlers = {}; this.destroyed = false; FakePeer.last = this; }
    on(ev, fn) { this.handlers[ev] = fn; }
    connect(id, opts) {
        this.targetId = id; this.opts = opts;
        this.conn = new FakeConn();
        FakePeer.lastConn = this.conn;
        return this.conn;
    }
    destroy() { this.destroyed = true; }
    reconnect() {}
}
global.Peer = FakePeer;

// 加载真实 app.js（IIFE 内的调试面 __kuukiPad 会挂到 window 上）
eval(src);
const t = global.window.__kuukiPad;
const peer = FakePeer.last;

console.log('--- 配对解析 / 地址栏清理 / token 隔离 ---');
check('boot 解析 room', t.state.room, 'ABCDE');
check('地址栏 hash 已清除', global.history.calls[0], [null, '', '/v2/?debug=1']);
check('配对暂存 sessionStorage', JSON.parse(store.get('kuuki_pair_v1')), { room: 'ABCDE', token: 's3cret' });
check('调试 state 不含 token', Object.prototype.hasOwnProperty.call(t.state, 'token'), false);
check('调试面不暴露 parseToken/parsePairing', ['parseToken', 'parsePairing'].some((k) => k in t), false);

console.log('--- 点击文本 tab 自动 focus 调起手机键盘 ---');
const textTab = tabs.find((tab) => tab.dataset.tab === 'text');
const mouseTab = tabs.find((tab) => tab.dataset.tab === 'mouse');
const textInput = els.textInput;
check('初始不抢焦点', textInput.focused || false, false);
textTab.emit('click', {});
check('点击文本 tab 同步 focus textInput', [textInput.focused, textInput.focusCount, textInput.lastFocusOpts], [true, 1, { preventScroll: true }]);
check('文本 view 激活且鼠标 view 隐藏', [
    views.find((v) => v.id === 'view-text').classList.contains('active'),
    views.find((v) => v.id === 'view-mouse').classList.contains('active'),
], [true, false]);
mouseTab.emit('click', {});
check('切回鼠标 tab 时 blur textInput', [textInput.focused, textInput.blurCount], [false, 1]);

console.log('--- PeerJS 连接 + auth 握手 ---');
peer.handlers.open();
check('peer.connect 目标 ID', peer.targetId, 'kuuki-mouse-ABCDE');
check('serialization=json/reliable', [peer.opts.serialization, peer.opts.reliable], ['json', true]);
const conn = FakePeer.lastConn;
conn.handlers.open();
check('首帧是 Link v1 auth', conn.sent[0], {
    v: 1, k: 'auth', id: 1, protocol: 1, token: 's3cret',
    client: { name: 'web-pad', version: '0.2.0' }, limits: { max_frame_bytes: 131072 },
});
check('auth 回包前不放行', t.state.authed, false);
conn.handlers.data({ v: 1, k: 'res', id: 1, ok: true, result: { session: 's-test', server: { name: 'kuuki-agent' }, protocol: 1 } });
check('收到 auth ok 后放行', t.state.authed, true);
check('状态栏显示会话', els.statusText.textContent.includes('s-test'), true);

console.log('--- ping 回应 ---');
conn.handlers.data({ v: 1, k: 'ping', ts: 123 });
check('ping -> pong', conn.sent[conn.sent.length - 1], { v: 1, k: 'pong', ts: 123 });

console.log('--- 大帧分块（与 Python 端 __kuuki_chunk 对齐） ---');
const big = { v: 1, k: 'req', id: 999, op: 'keyboard.paste', args: { text: '你好世界😀'.repeat(400) } };
const before = conn.sent.length;
t.peerSend(big);
const chunks = conn.sent.slice(before);
check('大帧被拆成多块', chunks.length > 1 && chunks.every((c) => c.__kuuki_chunk), true);
check('每块 d <= 1000 字符', chunks.every((c) => String(c.d || '').length <= 1000), true);
// 用同一个 feedChunk 重组（方向无关，格式相同）
let rebuilt = null;
for (const c of chunks) {
    const r = t.feedChunk(c);
    if (r !== null) rebuilt = r;
}
check('重组后与原帧一致', rebuilt, big);
check('超大 total 注入被拒', t.feedChunk({ __kuuki_chunk: 'x', n: 0, total: 2147483647, d: 'a' }), null);
check('total 超上限被拒', t.feedChunk({ __kuuki_chunk: 'x', n: 0, total: 257, d: 'a' }), null);
check('超大单分片被拒', t.feedChunk({ __kuuki_chunk: 'x', n: 0, total: 1, d: 'a'.repeat(4097) }), null);
check('非法 cid 类型被拒', t.feedChunk({ __kuuki_chunk: 123, n: 0, total: 1, d: 'a' }), null);
check('重复分片不重复计数（凑齐才解析）', (() => {
    t.feedChunk({ __kuuki_chunk: 'dup', n: 0, total: 2, d: '{"a":' });
    check('  dup 重复包仍不完成', t.feedChunk({ __kuuki_chunk: 'dup', n: 0, total: 2, d: '{"a":' }), null);
    return t.feedChunk({ __kuuki_chunk: 'dup', n: 1, total: 2, d: '1}' });
})(), { a: 1 });

console.log('--- 未授权 close -> 停止重连并显示 banner ---');
t.handleFrame({ v: 1, k: 'close', code: 1008, reason: 'unauthorized' });
check('stoppedReconnect = true', t.state.stoppedReconnect, true);
check('显示认证失败 banner', String(els.authBanner.textContent).includes('拒绝认证'), true);

console.log('--- Google 拼音式键盘布局 ---');
const kbdButtons = [];
(function walk(el) {
    if (!el || !el.children) return;
    for (const c of el.children) {
        if (typeof c.textContent === 'string' && c.textContent) kbdButtons.push(c.textContent);
        walk(c);
    }
})(els.keyboard);
for (const expected of ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p', 'a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l', '⇧', 'z', 'x', 'c', 'v', 'b', 'n', 'm', '⌫', '?123', '，', '空格', '。', '回车']) {
    if (!kbdButtons.includes(expected)) {
        fail += 1;
        console.log(`  FAIL 键盘缺少按键 ${expected}`);
    }
}
check('主层键位数量', kbdButtons.length, 10 + 9 + 9 + 5);

console.log('--- 空气鼠标：beatrift 姿态解算与方向 ---');
const deg = Math.PI / 180;
const approx = (a, b, eps = 1.5) => Math.abs(a - b) <= eps;
check('quatFromAccel 不再 180° 翻转（平放朝上 z=+9.8 -> 单位四元数）', t.quatFromAccel({ x: 0, y: 0, z: 9.8 }).w > 0.9, true);
const [azFlat, elFlat] = t.airAngles(t.quatFromDeviceEuler(0, 0, 0));
check('平放长轴水平 el≈0 / az≈0', approx(azFlat, 0) && approx(elFlat, 0), true);
const [, elTilt20] = t.airAngles(t.quatFromDeviceEuler(0, 20, 0));
check('deviceorientation beta=20° -> 长轴仰角 +20°（上抬为正）', approx(elTilt20, 20), true);

// 在隔离控制面中跑一次真实事件序列：先绝对姿态平放，再上抬 20°。
Object.assign(t.air, {
    enabled: true, inited: false, lastTs: 0, gyroLive: false, stillSince: null,
    lastAz: null, lastEl: null, refAz: null, refEl: null,
    deviceQ: null, deviceQAbs: false, lastSend: -1, sens: 1.0,
    pos: { x: 960, y: 540 },
});
t.state.screen = { width: 1920, height: 1080 };
t.state.authed = true;
const airSent = [];
t.state.conn = { open: true, send: (m) => airSent.push(m) };
const motionAt = (betaDeg) => t.onDeviceMotion({
    accelerationIncludingGravity: {
        x: 0,
        y: Math.sin(betaDeg * deg) * 9.8,
        z: Math.cos(betaDeg * deg) * 9.8,
    },
    rotationRate: { alpha: 0, beta: 0, gamma: 0 },
});
t.onDeviceOrientation({ alpha: 0, beta: 0, gamma: 0, absolute: true }, true);
motionAt(0);
check('初始化使用绝对姿态源', [t.air.deviceQAbs, t.air.inited], [true, true]);
t.air.lastSend = -1;
t.onDeviceOrientation({ alpha: 0, beta: 20, gamma: 0, absolute: true }, true);
motionAt(20);
const upMove = airSent.filter((f) => f.k === 'req' && f.op === 'mouse.move_rel').pop();
check('长轴上抬 -> 光标向上 (dy < 0)', !!upMove && upMove.args.dy < 0, true);
check('上抬 20° 目标位移符合 1080px/60° 量程', upMove && upMove.args.dy, -360);

// 有 deviceorientation 绝对姿态后，陀螺噪声不得再积分出漂移。
const beforeDrift = airSent.length;
t.air.lastSend = -1;
motionAt(20);
check('静止重复帧不漂移', airSent.length, beforeDrift);
// 相对姿态事件不得覆盖绝对姿态。
t.onDeviceOrientation({ alpha: 0, beta: 55, gamma: 0, absolute: false }, false);
t.air.lastSend = -1;
motionAt(20);
check('绝对姿态不被相对事件覆盖', [t.air.deviceQAbs, approx(t.airAngles()[1], 20), airSent.length], [true, true, beforeDrift]);

console.log('--- 滚轮按钮必须可靠 release ---');
const wheelUp = els['btn-wheel-up'];
t.state.authed = true;
t.state.conn = { open: true, send() {} };
wheelUp.emit('pointerdown', { pointerId: 11, pointerType: 'touch', button: 0, preventDefault() {} });
check('滚轮按下：捕获指针 + pressed', [wheelUp.captured, wheelUp.classList.contains('pressed')], [11, true]);
wheelUp.emit('pointerup', { pointerId: 11, preventDefault() {} });
check('pointerup 后停止并取消 pressed', wheelUp.classList.contains('pressed'), false);
wheelUp.emit('pointerdown', { pointerId: 12, pointerType: 'touch', button: 0, preventDefault() {} });
global.window.emit('blur', {});
check('window blur 强制停止滚轮（防卡死）', wheelUp.classList.contains('pressed'), false);
const wheelDown = els['btn-wheel-down'];
wheelDown.emit('pointerdown', { pointerId: 13, pointerType: 'touch', button: 0, preventDefault() {} });
wheelDown.emit('lostpointercapture', { pointerId: 13 });
check('lostpointercapture 也会停止滚轮', wheelDown.classList.contains('pressed'), false);
t.air.enabled = false;

console.log('--- 触摸板双指滚轮死区 ---');
const padSent = [];
t.state.authed = true;
t.state.conn = { open: true, send: (m) => padSent.push(m) };
const padEl = els.touchpad;
const padEv = (x, y, id) => ({ pointerId: id, clientX: x, clientY: y, preventDefault() {} });
const padScrollSum = () => padSent.filter((m) => m.op === 'mouse.scroll').reduce((sum, m) => sum + (m.args.dy || 0), 0);
const padClicks = () => padSent.filter((m) => m.op === 'mouse.click').map((m) => m.args);
// 1) 双指 13.5px 微漂移（在 14px 死区内）不触发滚轮
padEl.emit('pointerdown', padEv(100, 100, 21));
padEl.emit('pointerdown', padEv(140, 100, 22));
for (let i = 1; i <= 45; i++) {
    const y = 100 + i * 0.3;
    padEl.emit('pointermove', padEv(100, y, 21));
    padEl.emit('pointermove', padEv(140, y, 22));
}
padEl.emit('pointerup', padEv(100, 113.5, 21));
padEl.emit('pointerup', padEv(140, 113.5, 22));
check('双指 13.5px 微漂移不触发滚轮', padScrollSum(), 0);
// 2) 双指 30px 明确下滑：越过 14px 死区后再累计 12px，滚 1 格且不误发右键
padSent.length = 0;
padEl.emit('pointerdown', padEv(100, 100, 23));
padEl.emit('pointerdown', padEv(140, 100, 24));
for (let i = 1; i <= 100; i++) {
    const y = 100 + i * 0.3;
    padEl.emit('pointermove', padEv(100, y, 23));
    padEl.emit('pointermove', padEv(140, y, 24));
}
padEl.emit('pointerup', padEv(100, 130, 23));
padEl.emit('pointerup', padEv(140, 130, 24));
check('双指缓慢下滑 30px 只滚 1 格（死区生效）', padScrollSum(), 1);
check('滚轮触发后不误发右键', padClicks(), []);
// 3) 明确双指滑动：15px 越过死区 + 24px 滚动，方向为 dy 正向，且不误发右键
padSent.length = 0;
padEl.emit('pointerdown', padEv(100, 100, 25));
padEl.emit('pointerdown', padEv(140, 100, 26));
padEl.emit('pointermove', padEv(100, 101, 25));
padEl.emit('pointermove', padEv(140, 101, 26));
padEl.emit('pointermove', padEv(100, 116, 25));
padEl.emit('pointermove', padEv(140, 116, 26));
padEl.emit('pointermove', padEv(100, 140, 25));
padEl.emit('pointermove', padEv(140, 140, 26));
padEl.emit('pointerup', padEv(100, 140, 25));
padEl.emit('pointerup', padEv(140, 140, 26));
check('明确双指下滑触发 2 格滚轮', padScrollSum(), 2);
check('明确双指滚动后不误发右键', padClicks(), []);
// 4) 三指以上不触发滚轮（防手掌/第三指误触）
padSent.length = 0;
padEl.emit('pointerdown', padEv(100, 100, 27));
padEl.emit('pointerdown', padEv(140, 100, 28));
padEl.emit('pointerdown', padEv(180, 100, 29));
for (let i = 1; i <= 30; i++) {
    const y = 100 + i * 2;
    padEl.emit('pointermove', padEv(100, y, 27));
    padEl.emit('pointermove', padEv(140, y, 28));
    padEl.emit('pointermove', padEv(180, y, 29));
}
padEl.emit('pointerup', padEv(100, 160, 27));
padEl.emit('pointerup', padEv(140, 160, 28));
padEl.emit('pointerup', padEv(180, 160, 29));
check('三指滑动不触发滚轮', padScrollSum(), 0);

console.log('--- 修饰键 stickyMods 生命周期与拖拽竞态防卡键 ---');
const modSent = [];
t.state.authed = true;
t.state.conn = { open: true, send: (m) => modSent.push(m) };
const altBtn = els.modStrip.children.find((b) => b.textContent === 'Alt');
check('找到 Alt 粘滞键按钮', !!altBtn, true);
const qKey = els.keyboard.children.flatMap((row) => row.children).find((b) => b.textContent === 'q');
check('键盘渲染出 q 按键', !!qKey, true);
qKey.emit('click', {});
const keyClickFrame = modSent[modSent.length - 1];
check('点击屏幕按键发送 keyboard.key', [keyClickFrame && keyClickFrame.op, keyClickFrame && keyClickFrame.args], ['keyboard.key', { key: 'q' }]);
const currentKbdButtons = () => els.keyboard.children.flatMap((row) => row.children);
modSent.length = 0;
currentKbdButtons().find((b) => b.textContent === '?123').emit('click', {});
check('?123 切到符号层并显示 @ 键', currentKbdButtons().some((b) => b.textContent === '@'), true);
currentKbdButtons().find((b) => b.textContent === '1').emit('click', {});
let symFrame = modSent[modSent.length - 1];
check('符号层数字键直发 keyboard.key', [symFrame && symFrame.op, symFrame && symFrame.args], ['keyboard.key', { key: '1' }]);
modSent.length = 0;
currentKbdButtons().find((b) => b.textContent === '@').emit('click', {});
symFrame = modSent[modSent.length - 1];
check('符号键 @ 改走剪贴板粘贴确保可输入', [symFrame && symFrame.op, symFrame && symFrame.args], ['keyboard.paste', { text: '@' }]);
currentKbdButtons().find((b) => b.textContent === 'ABC').emit('click', {});
check('符号层 ABC 可切回主键盘', currentKbdButtons().some((b) => b.textContent === 'q'), true);

console.log('--- 文本 tab 回车快捷键与历史记录 ---');
modSent.length = 0;
els['btn-text-enter'].emit('click', {});
let enterFrame = modSent[modSent.length - 1];
check('文本 tab 回车按钮发送 enter', [enterFrame && enterFrame.op, enterFrame && enterFrame.args], ['keyboard.key', { key: 'enter' }]);
t.addTextHistory('第一段历史');
t.addTextHistory('second history');
check('文本历史写入 localStorage', JSON.parse(localStore.get('kuuki_text_history_v1:ABCDE')).map((x) => x.text), ['second history', '第一段历史']);
check('文本历史渲染两条', els.textHistory.children.length, 2);
els.textHistory.children[0].emit('click', {});
check('点击历史记录回填文本框', textInput.value, 'second history');
els['btn-clear-text-history'].emit('click', {});
check('清空历史后显示空提示', [els.textHistory.children.length, els.textHistory.children[0].textContent], [1, '暂无历史记录']);
// 1) 选中 Alt 后 blur 必须清掉 stickyMods，后续按 t 发 keyboard.key 而非 chord
altBtn.emit('click', {});
check('点击 Alt 后按钮进入待命态（无文字提示）', els.modStrip.children.find((b) => b.textContent === 'Alt').classList.contains('on'), true);
global.window.emit('blur', {});
check('blur 后 Alt 待命态清除', els.modStrip.children.find((b) => b.textContent === 'Alt').classList.contains('on'), false);
t.tapChar('t');
const afterBlur = modSent[modSent.length - 1];
check('blur 后清空 Alt 粘滞键（后续发 keyboard.key）', [afterBlur && afterBlur.op, afterBlur && afterBlur.args], ['keyboard.key', { key: 't' }]);
// 2) 选中 Alt 后点非 ASCII 字符（，），清掉 stickyMods，后续按 a 发 keyboard.key
els.modStrip.children.find((b) => b.textContent === 'Alt').emit('click', {});
t.tapChar('，');
t.tapChar('a');
const afterCjk = modSent[modSent.length - 1];
check('非 ASCII 字符后清空 Alt 粘滞键', [afterCjk && afterCjk.op, afterCjk && afterCjk.args], ['keyboard.key', { key: 'a' }]);
// 3) 选中 Shift 后 blur 清空 shiftOn
t.onKeyToken('@shift');
global.window.emit('blur', {});
t.tapChar('b');
const afterShiftBlur = modSent[modSent.length - 1];
check('blur 后清空 shiftOn', [afterShiftBlur && afterShiftBlur.op, afterShiftBlur && afterShiftBlur.args], ['keyboard.key', { key: 'b' }]);
// 4) toggleDrag 在 mouse.down 回包未到时 blur -> 必须发 mouse.up 且不进入 dragLocked
const dragSent = [];
t.state.authed = true;
t.state.dragLocked = false;
t.state.dragPending = false;
t.state.conn = { open: true, send: (m) => dragSent.push(m) };
const dragPromise = t.toggleDrag();
check('toggleDrag 发出 mouse.down 且进入 dragPending', [t.state.dragPending, dragSent[0] && dragSent[0].op], [true, 'mouse.down']);
global.window.emit('blur', {});
check('blur 期间立即补发 mouse.up 并清 dragPending', [t.state.dragPending, dragSent.some((m) => m.op === 'mouse.up')], [false, true]);
const downId = dragSent[0].id;
t.handleFrame({ v: 1, k: 'res', id: downId, ok: true, result: { button: 'left', down: true } });
dragPromise.then(() => {
    check('迟到的 mouse.down 回包不会重新锁死 dragLocked', t.state.dragLocked, false);
    console.log(fail ? `\n${fail} 项失败` : '\n全部通过');
    process.exit(fail ? 1 : 0);
});
return;
console.log(fail ? `\n${fail} 项失败` : '\n全部通过');
process.exit(fail ? 1 : 0);