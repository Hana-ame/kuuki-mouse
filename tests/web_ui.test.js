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

// ---------------- 静态资源与传输检查（默认 PeerJS；--addr 本地页可选同源 WS） ----------------
console.log('--- GitHub Pages 静态资源 ---');
check('index.html 引用 style.css', /href="style\.css(\?[^"]*)?"/.test(html), true);
check('index.html 引用 vendor/peerjs.min.js', html.includes('src="vendor/peerjs.min.js"'), true);
check('index.html 引用 app.js', /src="app\.js(\?[^"]*)?"/.test(html), true);
check('index.html 不再引用 /static/ 或 mqtt', html.includes('/static/') || html.includes('mqtt'), false);
check('index.html 无第三方 CDN 回退', /unpkg|cdn\.|document\.write/.test(html), false);
check('index.html 包含 CSP', html.includes('Content-Security-Policy') && html.includes("script-src 'self'"), true);
check('index.html CSP 允许 WS 连接（本地 --addr 页同源 /ws）',
    html.includes("connect-src 'self'") && html.includes('ws: wss:'), true);
check('vendor/peerjs.min.js 存在', fs.existsSync(path.join(ROOT, 'web', 'vendor', 'peerjs.min.js')), true);
check('app.js 默认 PeerJS，同时支持 --addr 本地页同源 WS',
    src.includes('new Peer()') && src.includes('peer.connect(') && src.includes("serialization: 'json'")
    && src.includes('new WebSocket(') && src.includes('/ws') && src.includes('location.host')
    && src.includes('WS_MODE'), true);
check('style.css 包含手机键盘样式', css.includes('.kbd-row'), true);
check('键盘页布局：16 列 × 5 行紧凑 extra-keys（38px 行高）贴主键盘上方，左侧全键盘左缘 + 右侧导航/方向键，无宽 ⌫/Enter',
    /#view-keys \{[^}]*justify-content: flex-end/.test(css)
    && /#view-keys \{[^}]*overflow: hidden/.test(css)
    && /#view-keys \{[^}]*gap: 6px/.test(css)
    && /\.mod-strip \{[^}]*display: grid/.test(css)
    && /\.mod-strip \{[^}]*grid-template-columns: repeat\(16/.test(css)
    && /\.mod-strip \{[^}]*grid-template-rows: repeat\(5, 38px\)/.test(css)
    && css.includes('". . . . . . . . . . ins ins home home pgup pgup"')
    && css.includes('"esc esc . . . . . . . . del del end end pgdn pgdn"')
    && css.includes('"tab tab tab . . . . . . . . . . . . ."')
    && css.includes('"shift shift shift . . . . . . . . . up up . ."')
    && css.includes('"ctrl ctrl win win alt alt . . . . left left down down right right"')
    && !css.includes('"win shift bksp bksp bksp enter enter enter"')
    && /\.mod-strip \{[^}]*flex: 0 0 auto/.test(css)
    && /\.mod-strip button \{[^}]*height: 38px/.test(css)
    && !/\.mod-strip \{[^}]*overflow-x: auto/.test(css)
    && !/\.mod-strip \{[^}]*flex: 1 1 auto/.test(css)
    && !/\.kbd \{[^}]*margin-top: auto/.test(css)
    && /\.kbd \{[^}]*flex: 0 0 auto/.test(css)
    && /\.kbd-row \{[^}]*display: flex/.test(css)
    && /\.kbd-row \{[^}]*flex: 0 0 auto/.test(css)
    && /\.kbd-spacer \{[^}]*flex: \.42/.test(css)
    && /\.key \{[^}]*flex: 1 1 0/.test(css)
    && /\.key \{[^}]*height: 46px/.test(css)
    && !/\.kbd-row \{[^}]*flex: 1 1 0/.test(css)
    && !/\.key \{[^}]*height: auto/.test(css), true);
check('主键盘只收窄第二行：第二行键宽对齐第三行字母，使 s-z / k-m 同列，其余行保持 flex 原样',
    /\.main-row-1 \.kbd-spacer \{[^}]*calc\(\(100% - 58px\) \/ 10\.25 \* \.55 - 5px\)/.test(css)
    && /\.main-row-1 \.key \{[^}]*calc\(\(100% - 58px\) \/ 10\.25 \+ 2px\)/.test(css)
    && /\.key\.fn \{[^}]*flex: 1\.35 1 0/.test(css)
    && /\.key\.wide \{[^}]*flex: 1\.9 1 0/.test(css)
    && /\.key\.space \{[^}]*flex: 4\.2 1 0/.test(css)
    && src.includes("symLayer ? 'sym' : 'main'") && src.includes("-row-${idx}"), true);
check('文本 tab：单行说明、单行四辅助按钮、输入框可收缩且页面可滚、--app-h 适配软键盘',
    /\.text-head \{[^}]*white-space: nowrap/.test(css)
    && /\.text-actions \{[^}]*grid-template-columns: 1\.45fr 1\.45fr \.65fr \.65fr/.test(css)
    && /#textInput \{[^}]*min-height: 72px/.test(css)
    && /#view-text \{[^}]*overflow-y: auto/.test(css)
    && /#app \{[^}]*height: var\(--app-h, 100dvh\)/.test(css)
    && src.includes("root.style.setProperty('--app-h'") && src.includes('visualViewport'), true);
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
    documentElement: { style: { props: {}, setProperty(k, v) { this.props[k] = v; } } },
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
    innerHeight: 844,
    visualViewport: {
        height: 500,
        listeners: {},
        addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); },
        emit(type, ev = {}) { for (const fn of [...(this.listeners[type] || [])]) fn(ev); },
    },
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

console.log('--- 软键盘 visualViewport 高度适配 ---');
check('启动时按 visualViewport 高度设置 --app-h', document.documentElement.style.props['--app-h'], '500px');
window.visualViewport.height = 380;
window.visualViewport.emit('resize', {});
check('软键盘弹出 viewport 变矮时 --app-h 同步缩小', document.documentElement.style.props['--app-h'], '380px');
window.visualViewport.height = 844;
window.visualViewport.emit('resize', {});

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
check('双指 13.5px 微漂移松手不误发右键', padClicks(), []);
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
// 5) 三指快速轻点不触发右键（只有恰好双指轻点才是右键）
padSent.length = 0;
padEl.emit('pointerdown', padEv(100, 100, 31));
padEl.emit('pointerdown', padEv(140, 100, 32));
padEl.emit('pointerdown', padEv(180, 100, 33));
padEl.emit('pointerup', padEv(100, 100, 31));
padEl.emit('pointerup', padEv(140, 100, 32));
padEl.emit('pointerup', padEv(180, 100, 33));
check('三指快速轻点不误发右键', padClicks(), []);
// 6) 双指原位轻点仍是右键
padSent.length = 0;
padEl.emit('pointerdown', padEv(100, 100, 34));
padEl.emit('pointerdown', padEv(140, 100, 35));
padEl.emit('pointerup', padEv(100, 100, 34));
padEl.emit('pointerup', padEv(140, 100, 35));
check('双指原位轻点发右键', padClicks(), [{ button: 'right' }]);
// 7) 双指滚动轴锁：主方向锁定后副轴抖动不滚
padSent.length = 0;
padEl.emit('pointerdown', padEv(100, 100, 41));
padEl.emit('pointerdown', padEv(140, 100, 42));
padEl.emit('pointermove', padEv(100, 100, 41)); // 建立双指基线
padEl.emit('pointermove', padEv(101, 108, 41));
padEl.emit('pointermove', padEv(141, 108, 42));
padEl.emit('pointermove', padEv(102, 116, 41));
padEl.emit('pointermove', padEv(142, 116, 42)); // 越过死区，垂直轴锁定
padEl.emit('pointermove', padEv(112, 122, 41));
padEl.emit('pointermove', padEv(152, 134, 42)); // 副轴明显抖动也不横向滚
const padScrollDxSum = () => padSent.filter((m) => m.op === 'mouse.scroll').reduce((sum, m) => sum + (m.args.dx || 0), 0);
check('双指滚动轴锁：锁定垂直后忽略副轴抖动', [padScrollDxSum(), padScrollSum()], [0, 1]);
padEl.emit('pointerup', padEv(112, 122, 41));
padEl.emit('pointerup', padEv(152, 128, 42));
// 8) 双指捏合缩放：Ctrl 按下 -> 滚轮缩放 -> 抬起释放 Ctrl
padSent.length = 0;
padEl.emit('pointerdown', padEv(140, 150, 43));
padEl.emit('pointerdown', padEv(180, 150, 44));
padEl.emit('pointermove', padEv(140, 150, 43)); // 基线间距 40px
padEl.emit('pointermove', padEv(128, 150, 43)); // 间距 52px，进入捏合
const keyOps = () => padSent.filter((m) => m.op === 'keyboard.key').map((m) => m.args);
check('双指张开启动捏合发送 Ctrl 按下', keyOps(), [{ key: 'ctrl', action: 'press' }]);
padEl.emit('pointermove', padEv(108, 150, 43)); // 间距 72px -> 放大 2 格
check('双指张开通过 Ctrl+滚轮放大', padScrollSum(), 2);
padEl.emit('pointerup', padEv(108, 150, 43));
check('捏合一指抬起立刻释放 Ctrl', keyOps(), [{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }]);
padEl.emit('pointerup', padEv(180, 150, 44));
check('捏合结束不误发右键', padClicks(), []);
// 9) 捏合 pointercancel 也必须释放 Ctrl
padSent.length = 0;
padEl.emit('pointerdown', padEv(140, 150, 45));
padEl.emit('pointerdown', padEv(180, 150, 46));
padEl.emit('pointermove', padEv(140, 150, 45));
padEl.emit('pointermove', padEv(126, 150, 45)); // 进入捏合
padEl.emit('pointercancel', Object.assign(padEv(126, 150, 45), { type: 'pointercancel' }));
check('捏合 pointercancel 也释放 Ctrl', keyOps(), [{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }]);
padEl.emit('pointerup', padEv(180, 150, 46));

console.log('--- 修饰键 stickyMods 生命周期与拖拽竞态防卡键 ---');
const modSent = [];
t.state.authed = true;
t.state.conn = { open: true, send: (m) => modSent.push(m) };
const altBtn = els.modStrip.children.find((b) => b.textContent === 'Alt');
check('找到 Alt 粘滞键按钮', !!altBtn, true);
const qKey = els.keyboard.children.flatMap((row) => row.children).find((b) => b.textContent === 'q');
check('键盘渲染出 q 按键', !!qKey, true);
const shiftBtn = els.modStrip.children.find((b) => b.textContent === 'Shift');
check('功能键条有 Shift 且不再写成中/英', !!shiftBtn && !els.modStrip.children.some((b) => b.textContent.includes('中/英')), true);
check('功能键区 16 个功能键全部平铺可见（含 Ins，无 ⌫/Enter）', [els.modStrip.children.length, els.modStrip.children.some((b) => b.textContent === 'Ins'), els.modStrip.children.some((b) => b.textContent === '⌫' || b.textContent === 'Enter')], [16, true, false]);
const modAreas = Object.fromEntries(els.modStrip.children.map((b) => [b.textContent, b.style.gridArea]));
check('方向键按凸字形（↑ 在上中，← ↓ → 在下）', [modAreas['↑'], modAreas['←'], modAreas['↓'], modAreas['→']], ['up', 'left', 'down', 'right']);
check('导航六键按全键盘 2×3（Ins/Home/PgUp 上排，Del/End/PgDn 下排）',
    [modAreas['Ins'], modAreas['Home'], modAreas['PgUp'], modAreas['Del'], modAreas['End'], modAreas['PgDn']],
    ['ins', 'home', 'pgup', 'del', 'end', 'pgdn']);
check('左侧全键盘左缘：Esc / Tab / Shift / Ctrl Win Alt',
    [modAreas['Esc'], modAreas['Tab'], modAreas['Shift'], modAreas['Ctrl'], modAreas['Win'], modAreas['Alt']],
    ['esc', 'tab', 'shift', 'ctrl', 'win', 'alt']);
shiftBtn.emit('click', {});
qKey.emit('click', {});
const shiftFrame = modSent[modSent.length - 1];
check('Shift 粘滞键 + q 发 keyboard.chord', [shiftFrame && shiftFrame.op, shiftFrame && shiftFrame.args], ['keyboard.chord', { keys: ['shift', 'q'], hold_ms: 35 }]);
modSent.length = 0;
qKey.emit('click', {});
const keyClickFrame = modSent[modSent.length - 1];
check('点击屏幕按键发送 keyboard.key', [keyClickFrame && keyClickFrame.op, keyClickFrame && keyClickFrame.args], ['keyboard.key', { key: 'q' }]);
const currentKbdButtons = () => els.keyboard.children.flatMap((row) => row.children);
modSent.length = 0;
currentKbdButtons().find((b) => b.textContent === '?123').emit('click', {});
check('?123 切到符号层并显示 @ 键', currentKbdButtons().some((b) => b.textContent === '@'), true);
const symAt = els.keyboard.children[1].children[0];
check('符号层 @ 位于第二行最左且使用普通按键样式', [symAt.textContent, symAt.className], ['@', 'key']);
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
dragPromise.then(async () => {
    check('迟到的 mouse.down 回包不会重新锁死 dragLocked', t.state.dragLocked, false);
    console.log('--- 触摸板轻击后拖动（tap-then-drag） ---');
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
    const padDownEv = (x, y, id) => Object.assign(padEv(x, y, id), { type: 'pointerdown', pointerType: 'touch', button: 0 });
    const padMoveEv = (x, y, id) => Object.assign(padEv(x, y, id), { type: 'pointermove', pointerType: 'touch' });
    const padUpEv = (x, y, id, type = 'pointerup') => Object.assign(padEv(x, y, id), { type, pointerType: 'touch' });
    const tapSent = [];
    t.state.conn = { open: true, send: (m) => tapSent.push(m) };
    t.state.authed = true;
    t.state.dragLocked = false;
    t.state.dragPending = false;
    t.state.tapDragging = false;
    padEl.classList.remove('dragging', 'tap-dragging');
    t.cancelPadGesture();

    // 1) 普通轻点：先进入 200ms 待定窗，未等到第二击才补发左键
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 101));
    padEl.emit('pointerup', padUpEv(100, 100, 101));
    check('普通轻点在待定窗内不立即发 click', tapSent.filter((m) => m.op === 'mouse.click').length, 0);
    await sleep(240);
    check('待定窗结束后补发左键 click', tapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), [{ button: 'left' }]);

    // 2) 轻击后 200ms 内原地再落指并拖动：取消第一击 click，发 down -> move -> up
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 102));
    padEl.emit('pointerup', padUpEv(100, 100, 102));
    await sleep(50);
    padEl.emit('pointerdown', padDownEv(102, 101, 103));
    check('第二击落指进入 armed，尚未发 mouse.down', tapSent.filter((m) => m.op === 'mouse.down').length, 0);
    padEl.emit('pointermove', padMoveEv(115, 108, 103));
    const downFrame = tapSent.find((m) => m.op === 'mouse.down');
    check('越过 6px 阈值发 mouse.down(left) 并点亮 tap-dragging',
        [downFrame && downFrame.args, t.state.tapDragging, padEl.classList.contains('tap-dragging'), padEl.classList.contains('dragging')],
        [{ button: 'left' }, true, true, false]);
    await sleep(30);
    padEl.emit('pointerup', padUpEv(115, 108, 103));
    const dragOps = tapSent.filter((m) => ['mouse.down', 'mouse.move_rel', 'mouse.up'].includes(m.op)).map((m) => m.op);
    check('拖动顺序 down -> move_rel -> up，抬起后清理拖动状态',
        [dragOps[0], dragOps.includes('mouse.move_rel'), dragOps[dragOps.length - 1], t.state.tapDragging, padEl.classList.contains('tap-dragging')],
        ['mouse.down', true, 'mouse.up', false, false]);
    check('轻击后拖动不提前发左键 click', tapSent.filter((m) => m.op === 'mouse.click').length, 0);

    // 3) 轻击后第二次按住不移动，160ms 也进入拖动并可在松手时释放
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 104));
    padEl.emit('pointerup', padUpEv(100, 100, 104));
    await sleep(30);
    padEl.emit('pointerdown', padDownEv(101, 100, 105));
    await sleep(190);
    check('第二击按住 160ms 未移动也发 mouse.down 进入拖动',
        [tapSent.filter((m) => m.op === 'mouse.down').length, t.state.tapDragging], [1, true]);
    padEl.emit('pointerup', padUpEv(101, 100, 105));
    check('按住转拖动后松手发 mouse.up', [tapSent.filter((m) => m.op === 'mouse.up').length, t.state.tapDragging], [1, false]);

    // 4) 原地快速二击（无移动）发 count:2，不发 down/up
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 106));
    padEl.emit('pointerup', padUpEv(100, 100, 106));
    await sleep(40);
    padEl.emit('pointerdown', padDownEv(101, 101, 107));
    padEl.emit('pointerup', padUpEv(101, 101, 107));
    check('原地快速二击发 mouse.click count=2 且不发 down/up',
        [tapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), tapSent.some((m) => m.op === 'mouse.down' || m.op === 'mouse.up')],
        [[{ button: 'left', count: 2 }], false]);

    // 5) 远距离第二次落指：先补发第一次 click，不误判拖动
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 108));
    padEl.emit('pointerup', padUpEv(100, 100, 108));
    await sleep(30);
    padEl.emit('pointerdown', padDownEv(200, 200, 109));
    check('远距离第二次落指立刻补发第一次左键 click',
        tapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), [{ button: 'left' }]);
    padEl.emit('pointermove', padMoveEv(210, 210, 109));
    await sleep(30);
    padEl.emit('pointerup', padUpEv(210, 210, 109));
    check('远距离第二指不进入拖动', tapSent.filter((m) => m.op === 'mouse.down').length, 0);

    // 6) ARMED 阶段第二指落下：撤销拖动意图，双指轻点仍为右键，不发 mouse.down
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 110));
    padEl.emit('pointerup', padUpEv(100, 100, 110));
    await sleep(30);
    padEl.emit('pointerdown', padDownEv(101, 100, 111));
    padEl.emit('pointerdown', padDownEv(140, 100, 112));
    padEl.emit('pointerup', padUpEv(101, 100, 111));
    padEl.emit('pointerup', padUpEv(140, 100, 112));
    check('ARMED 状态第二指落下不发 mouse.down，双指轻点发右键',
        [tapSent.some((m) => m.op === 'mouse.down'), tapSent.filter((m) => m.op === 'mouse.click').pop()?.args],
        [false, { button: 'right' }]);

    // 7) ACTIVE 阶段第二指介入：立即 mouse.up，抬起后不误发右键
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 113));
    padEl.emit('pointerup', padUpEv(100, 100, 113));
    await sleep(30);
    padEl.emit('pointerdown', padDownEv(102, 101, 114));
    padEl.emit('pointermove', padMoveEv(115, 108, 114));
    padEl.emit('pointerdown', padDownEv(140, 101, 115));
    check('拖动中第二指介入立刻 mouse.up 并清拖动状态',
        [tapSent.filter((m) => m.op === 'mouse.up').length, t.state.tapDragging, padEl.classList.contains('tap-dragging')],
        [1, false, false]);
    padEl.emit('pointerup', padUpEv(102, 101, 114));
    padEl.emit('pointerup', padUpEv(140, 101, 115));
    check('拖动取消后双指抬起不误发右键', tapSent.filter((m) => m.op === 'mouse.click').length, 0);

    // 8) lostpointercapture / pointercancel / blur：拖动中必须立刻释放左键
    const cancelCases = [
        ['lostpointercapture', 120, (id) => padEl.emit('lostpointercapture', padUpEv(115, 108, id, 'lostpointercapture'))],
        ['pointercancel', 121, (id) => padEl.emit('pointercancel', padUpEv(115, 108, id, 'pointercancel'))],
        ['window blur', 122, () => global.window.emit('blur', {})],
    ];
    for (const [label, baseId, cancel] of cancelCases) {
        tapSent.length = 0;
        padEl.emit('pointerdown', padDownEv(100, 100, baseId));
        padEl.emit('pointerup', padUpEv(100, 100, baseId));
        await sleep(30);
        padEl.emit('pointerdown', padDownEv(102, 101, baseId + 30));
        padEl.emit('pointermove', padMoveEv(115, 108, baseId + 30));
        check(`${label}: 先进入拖动`, t.state.tapDragging, true);
        cancel(baseId + 30);
        check(`${label}: 中断立刻 mouse.up 并关闭拖动`,
            [tapSent.filter((m) => m.op === 'mouse.up').length, t.state.tapDragging, padEl.classList.contains('tap-dragging')],
            [1, false, false]);
        await sleep(20);
    }

    // 9) 拖动锁定开启时单指轻点仍直接解锁，不进入待定左键
    tapSent.length = 0;
    t.state.dragLocked = true;
    padEl.classList.add('dragging');
    padEl.emit('pointerdown', padDownEv(100, 100, 130));
    padEl.emit('pointerup', padUpEv(100, 100, 130));
    const unlockFrame = tapSent.find((m) => m.op === 'mouse.up');
    check('拖动锁定下单指轻点直接解锁发 mouse.up（不进入待定 click）',
        [!!unlockFrame, tapSent.filter((m) => m.op === 'mouse.click').length], [true, 0]);
    if (unlockFrame) t.handleFrame({ v: 1, k: 'res', id: unlockFrame.id, ok: true, result: {} });
    await sleep(10);
    check('解锁后 dragLocked 复位且无延迟左键',
        [t.state.dragLocked, tapSent.filter((m) => m.op === 'mouse.click').length], [false, 0]);

    // 10) 拖动中切 Tab：自动清理并释放左键
    tapSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 131));
    padEl.emit('pointerup', padUpEv(100, 100, 131));
    await sleep(30);
    padEl.emit('pointerdown', padDownEv(102, 101, 132));
    padEl.emit('pointermove', padMoveEv(115, 108, 132));
    check('切 Tab 前拖动已激活', t.state.tapDragging, true);
    tabs.find((tab) => tab.dataset.tab === 'keys').emit('click', {});
    check('拖动中切到键盘 Tab 自动 mouse.up 并清理',
        [tapSent.filter((m) => m.op === 'mouse.up').length, t.state.tapDragging], [1, false]);
    tabs.find((tab) => tab.dataset.tab === 'mouse').emit('click', {});
    t.cancelPadGesture();

    console.log('--- 触摸板速度自适应加速度 ---');
    const accelSent = [];
    t.state.conn = { open: true, send: (m) => accelSent.push(m) };
    t.state.authed = true;
    const moveAbsSum = (arr) => arr.filter((m) => m.op === 'mouse.move_rel')
        .reduce((s, m) => s + Math.abs(m.args.dx || 0), 0);
    // 慢速：5 次 2px，每次间隔 30ms，总位移 10px
    accelSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 201));
    for (let i = 1; i <= 5; i++) {
        await sleep(30);
        padEl.emit('pointermove', padMoveEv(100 + i * 2, 100, 201));
    }
    await sleep(50);
    padEl.emit('pointerup', padUpEv(110, 100, 201));
    const slowSum = moveAbsSum(accelSent);
    // 快速：立即一次 40px 位移（不依赖 1ms 定时器精度，避免 CI 抖动误报）
    accelSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 202));
    padEl.emit('pointermove', padMoveEv(140, 100, 202));
    await sleep(50);
    padEl.emit('pointerup', padUpEv(140, 100, 202));
    const fastSum = moveAbsSum(accelSent);
    check('速度自适应加速度：快速 40px 单位位移增益高于慢速 10px',
        fastSum / 40 > (slowSum / 10) * 1.25, true);

    console.log('--- 触摸板停顿后重新起手 ---');
    accelSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 203));
    await sleep(150);
    padEl.emit('pointermove', padMoveEv(130, 100, 203));
    await sleep(40);
    padEl.emit('pointerup', padUpEv(130, 100, 203));
    const afterPauseGain = moveAbsSum(accelSent) / (30 * (1920 / 320) * 1.3);
    check('落指停顿 150ms 后快滑首帧给足加速度（gain > 1.3）', afterPauseGain > 1.3, true);

    console.log('--- 触摸板双指滚动惯性与清理 ---');
    const inertSent = [];
    t.state.conn = { open: true, send: (m) => inertSent.push(m) };
    t.cancelPadGesture();
    const inertScroll = () => inertSent.filter((m) => m.op === 'mouse.scroll')
        .reduce((s, m) => s + (m.args.dy || 0), 0);
    padEl.emit('pointerdown', padDownEv(100, 100, 211));
    padEl.emit('pointerdown', padDownEv(140, 100, 212));
    let py = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        py += 9;
        padEl.emit('pointermove', padMoveEv(100, py, 211));
        padEl.emit('pointermove', padMoveEv(140, py, 212));
    }
    padEl.emit('pointerup', padUpEv(100, py, 211));
    padEl.emit('pointerup', padUpEv(140, py, 212));
    const atRelease = inertScroll();
    await sleep(140);
    const afterInertia = inertScroll();
    check('快速双指滚动松手后惯性续滚', afterInertia > atRelease, true);
    t.cancelPadGesture();
    const stoppedAt = inertScroll();
    await sleep(100);
    check('取消/新触摸立即停止惯性滚动', inertScroll(), stoppedAt);

    // 真实新触摸 pointerdown（不是只调 cancelPadGesture）立即打断惯性
    inertSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 213));
    padEl.emit('pointerdown', padDownEv(140, 100, 214));
    let pyNew = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyNew += 9;
        padEl.emit('pointermove', padMoveEv(100, pyNew, 213));
        padEl.emit('pointermove', padMoveEv(140, pyNew, 214));
    }
    padEl.emit('pointerup', padUpEv(100, pyNew, 213));
    padEl.emit('pointerup', padUpEv(140, pyNew, 214));
    await sleep(24);
    padEl.emit('pointerdown', padDownEv(200, 200, 215));
    const stoppedAtNewTouch = inertScroll();
    await sleep(110);
    check('新触摸 pointerdown 立即停止惯性滚动', inertScroll(), stoppedAtNewTouch);
    padEl.emit('pointerup', padUpEv(200, 200, 215));
    t.cancelPadGesture();

    console.log('--- 触摸板误触发回归（审计 56cf04b） ---');
    const dyScroll = (arr) => arr.filter((m) => m.op === 'mouse.scroll').reduce((s, m) => s + (m.args.dy || 0), 0);
    const clickArgs = (arr) => arr.filter((m) => m.op === 'mouse.click').map((m) => m.args);
    const keyArgs = (arr) => arr.filter((m) => m.op === 'keyboard.key').map((m) => m.args);

    // 1) 双指快滑后停住 60ms 再松手：不得按旧速度补发惯性
    const pauseSent = [];
    t.state.conn = { open: true, send: (m) => pauseSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 301));
    padEl.emit('pointerdown', padDownEv(140, 100, 302));
    let pyPause = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyPause += 9;
        padEl.emit('pointermove', padMoveEv(100, pyPause, 301));
        padEl.emit('pointermove', padMoveEv(140, pyPause, 302));
    }
    await sleep(60);
    const beforePauseRelease = dyScroll(pauseSent);
    padEl.emit('pointerup', padUpEv(100, pyPause, 301));
    padEl.emit('pointerup', padUpEv(140, pyPause, 302));
    await sleep(140);
    check('双指快滑后停住 60ms 再松手不补发惯性滚动', dyScroll(pauseSent), beforePauseRelease);

    // 2) 双指滚动中一指 pointercancel：另一指正常抬起不得补发惯性或右键
    const cancelSent = [];
    t.state.conn = { open: true, send: (m) => cancelSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 311));
    padEl.emit('pointerdown', padDownEv(140, 100, 312));
    let pyCancel = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyCancel += 9;
        padEl.emit('pointermove', padMoveEv(100, pyCancel, 311));
        padEl.emit('pointermove', padMoveEv(140, pyCancel, 312));
    }
    padEl.emit('pointercancel', Object.assign(padEv(100, pyCancel, 311), { type: 'pointercancel' }));
    const afterCancel = dyScroll(cancelSent);
    padEl.emit('pointerup', padUpEv(140, pyCancel, 312));
    await sleep(140);
    check('双指滚动中一指 pointercancel：另一指抬起不补发惯性/右键',
        [dyScroll(cancelSent), clickArgs(cancelSent)], [afterCancel, []]);

    // 2b) 双指轻放未移动时一指 pointercancel：另一指抬起不得误发右键
    cancelSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 313));
    padEl.emit('pointerdown', padDownEv(140, 100, 314));
    padEl.emit('pointercancel', Object.assign(padEv(100, 100, 313), { type: 'pointercancel' }));
    padEl.emit('pointerup', padUpEv(140, 100, 314));
    await sleep(10);
    check('双指轻放中一指 pointercancel：另一指抬起不误发右键', clickArgs(cancelSent), []);
    t.cancelPadGesture();

    // 3) suppressSingle：双指转单指后剩余手指滑动超过阈值，不误发右键
    cancelSent.length = 0;
    padEl.emit('pointerdown', padDownEv(100, 100, 321));
    padEl.emit('pointerdown', padDownEv(140, 100, 322));
    padEl.emit('pointerup', padUpEv(100, 100, 321));
    padEl.emit('pointermove', padMoveEv(140, 135, 322));
    padEl.emit('pointerup', padUpEv(140, 135, 322));
    await sleep(10);
    check('双指转单指后剩余手指滑动超过 8px，松手不误发右键', clickArgs(cancelSent), []);
    t.cancelPadGesture();

    // 4) 2 -> 1 -> 2 二次落指：清空上一次 2->1 保存的惯性快照
    const staleSent = [];
    t.state.conn = { open: true, send: (m) => staleSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 331));
    padEl.emit('pointerdown', padDownEv(140, 100, 332));
    let pyStale = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyStale += 9;
        padEl.emit('pointermove', padMoveEv(100, pyStale, 331));
        padEl.emit('pointermove', padMoveEv(140, pyStale, 332));
    }
    padEl.emit('pointerup', padUpEv(100, pyStale, 331));
    padEl.emit('pointerdown', padDownEv(180, pyStale, 333));
    padEl.emit('pointerup', padUpEv(140, pyStale, 332));
    padEl.emit('pointerup', padUpEv(180, pyStale, 333));
    const staleRelease = dyScroll(staleSent);
    await sleep(140);
    check('2→1→2 二次落指清空旧惯性快照，不再补发惯性', dyScroll(staleSent), staleRelease);
    t.cancelPadGesture();

    // 5) 单手锚定张开：平均位移越过滚动死区时仍优先判为捏合
    const pinchSent = [];
    t.state.conn = { open: true, send: (m) => pinchSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 150, 341));
    padEl.emit('pointerdown', padDownEv(180, 150, 342));
    padEl.emit('pointermove', padMoveEv(100, 150, 341)); // 基线间距 80
    padEl.emit('pointermove', padMoveEv(40, 150, 341)); // 间距 140，平均位移 30（越过滚动死区）
    check('单指锚定张开：平均位移越过死区仍优先判为捏合（Ctrl 按下）',
        keyArgs(pinchSent), [{ key: 'ctrl', action: 'press' }]);
    padEl.emit('pointermove', padMoveEv(20, 150, 341)); // 间距 160 -> 放大 1 格
    check('单指锚定捏合进入缩放并滚轮放大 1 格', dyScroll(pinchSent), 1);
    padEl.emit('pointerup', padUpEv(20, 150, 341));
    padEl.emit('pointerup', padUpEv(180, 150, 342));
    check('单指锚定捏合结束释放 Ctrl 且不误发右键',
        [keyArgs(pinchSent), clickArgs(pinchSent)],
        [[{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }], []]);
    t.cancelPadGesture();

    // 6) 惯性滚动期间按滚轮按钮：立即停止惯性，避免叠加上下滚
    const wheelSent = [];
    t.state.conn = { open: true, send: (m) => wheelSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 351));
    padEl.emit('pointerdown', padDownEv(140, 100, 352));
    let pyWheel = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyWheel += 9;
        padEl.emit('pointermove', padMoveEv(100, pyWheel, 351));
        padEl.emit('pointermove', padMoveEv(140, pyWheel, 352));
    }
    padEl.emit('pointerup', padUpEv(100, pyWheel, 351));
    padEl.emit('pointerup', padUpEv(140, pyWheel, 352));
    await sleep(24);
    wheelUp.emit('pointerdown', { pointerId: 77, pointerType: 'touch', button: 0, preventDefault() {} });
    const afterWheelPress = dyScroll(wheelSent);
    await sleep(140);
    check('惯性滚动期间按下滚轮按钮立即停止惯性（不继续叠加滚动）', dyScroll(wheelSent), afterWheelPress);
    wheelUp.emit('pointerup', { pointerId: 77, preventDefault() {} });
    t.cancelPadGesture();

    // 7) 断连 onConnGone：残余惯性、滚轮重复、触摸板 active、捏合 Ctrl 状态全部清理
    console.log('--- 断连 onConnGone 清理回归 ---');
    const goneSent = [];
    t.state.conn = { open: true, send: (m) => goneSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 361));
    padEl.emit('pointerdown', padDownEv(140, 100, 362));
    let pyGone = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyGone += 9;
        padEl.emit('pointermove', padMoveEv(100, pyGone, 361));
        padEl.emit('pointermove', padMoveEv(140, pyGone, 362));
    }
    padEl.emit('pointerup', padUpEv(100, pyGone, 361));
    padEl.emit('pointerup', padUpEv(140, pyGone, 362));
    t.state.conn = conn;
    conn.open = true;
    t.state.authed = true;
    t.state.stoppedReconnect = true;
    conn.handlers.close();
    const freshSent = [];
    t.state.conn = { open: true, send: (m) => freshSent.push(m) };
    t.state.authed = true;
    await sleep(120);
    check('断连后残余惯性不会发到重连后的新连接', dyScroll(freshSent), 0);

    wheelUp.emit('pointerdown', { pointerId: 78, pointerType: 'touch', button: 0, preventDefault() {} });
    check('断连前滚轮按钮处于 pressed', wheelUp.classList.contains('pressed'), true);
    t.state.conn = conn;
    conn.open = true;
    t.state.authed = true;
    t.state.stoppedReconnect = true;
    conn.handlers.close();
    check('断连强制停止滚轮按钮重复（pressed 清除）', wheelUp.classList.contains('pressed'), false);
    wheelUp.emit('pointerup', { pointerId: 78, preventDefault() {} });

    conn.sent.length = 0;
    t.state.conn = conn;
    conn.open = true;
    t.state.authed = true;
    t.cancelPadGesture(); // 只清理上一次 sub-test 的本地状态，本次从干净状态开始捏合
    padEl.emit('pointerdown', padDownEv(100, 150, 401));
    padEl.emit('pointerdown', padDownEv(140, 150, 402));
    padEl.emit('pointermove', padMoveEv(100, 150, 401));
    padEl.emit('pointermove', padMoveEv(88, 150, 401)); // 间距 40 -> 52，进入捏合
    check('断连前捏合已发送 Ctrl 按下', keyArgs(conn.sent), [{ key: 'ctrl', action: 'press' }]);
    conn.open = false;
    t.state.stoppedReconnect = true;
    conn.handlers.close();
    check('断连清理触摸板 active 状态', padEl.classList.contains('active'), false);
    const pinchFresh = [];
    t.state.conn = { open: true, send: (m) => pinchFresh.push(m) };
    t.state.authed = true;
    // 故意复用同样的 pointerId：如果旧手势/旧 Ctrl 状态没清，会先向新连接发 release。
    padEl.emit('pointerdown', padDownEv(100, 150, 401));
    padEl.emit('pointerdown', padDownEv(140, 150, 402));
    padEl.emit('pointermove', padMoveEv(100, 150, 401));
    padEl.emit('pointermove', padMoveEv(88, 150, 401));
    check('断连后重连再捏合：只发 Ctrl 按下，无残留旧手势/释放事件',
        keyArgs(pinchFresh), [{ key: 'ctrl', action: 'press' }]);
    padEl.emit('pointercancel', Object.assign(padEv(88, 150, 401), { type: 'pointercancel' }));
    padEl.emit('pointerup', padUpEv(140, 150, 402));
    t.cancelPadGesture();

    console.log('--- 审计必测项补充 ---');
    // 捏合缩小 + 第三指介入释放 Ctrl + 不再继续缩放
    const shrinkSent = [];
    t.state.conn = { open: true, send: (m) => shrinkSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 150, 501));
    padEl.emit('pointerdown', padDownEv(140, 150, 502));
    padEl.emit('pointermove', padMoveEv(100, 150, 501)); // 基线间距 40
    padEl.emit('pointermove', padMoveEv(112, 150, 501)); // 间距 28 -> 捏合
    check('捏合缩小启动 Ctrl 按下', keyArgs(shrinkSent), [{ key: 'ctrl', action: 'press' }]);
    padEl.emit('pointermove', padMoveEv(124, 150, 501)); // 间距 16 -> 连续缩小
    check('捏合缩小发 dy<0 的滚轮缩放', dyScroll(shrinkSent) < 0, true);
    padEl.emit('pointerdown', padDownEv(200, 150, 503)); // 2 -> 3 指
    check('捏合中第三指落下立刻释放 Ctrl', keyArgs(shrinkSent),
        [{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }]);
    const shrinkBefore = dyScroll(shrinkSent);
    padEl.emit('pointermove', padMoveEv(100, 150, 501));
    padEl.emit('pointermove', padMoveEv(220, 150, 503));
    padEl.emit('pointermove', padMoveEv(140, 150, 502));
    check('第三指落下后不再继续缩放滚轮', dyScroll(shrinkSent), shrinkBefore);
    padEl.emit('pointerup', padUpEv(100, 150, 501));
    padEl.emit('pointerup', padUpEv(200, 150, 503));
    padEl.emit('pointerup', padUpEv(140, 150, 502));
    check('三指结束不误发右键', clickArgs(shrinkSent), []);
    t.cancelPadGesture();

    // 捏合中 window blur 释放 Ctrl
    const blurPadSent = [];
    t.state.conn = { open: true, send: (m) => blurPadSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 150, 511));
    padEl.emit('pointerdown', padDownEv(140, 150, 512));
    padEl.emit('pointermove', padMoveEv(100, 150, 511));
    padEl.emit('pointermove', padMoveEv(112, 150, 511));
    check('blur 前捏合已按下 Ctrl', keyArgs(blurPadSent), [{ key: 'ctrl', action: 'press' }]);
    global.window.emit('blur', {});
    check('捏合中 window blur 立即释放 Ctrl', keyArgs(blurPadSent),
        [{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }]);
    t.cancelPadGesture();

    // 双指滚动中 lostpointercapture：不得补发惯性或误发右键
    const lostSent = [];
    t.state.conn = { open: true, send: (m) => lostSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 521));
    padEl.emit('pointerdown', padDownEv(140, 100, 522));
    let pyLost = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyLost += 9;
        padEl.emit('pointermove', padMoveEv(100, pyLost, 521));
        padEl.emit('pointermove', padMoveEv(140, pyLost, 522));
    }
    padEl.emit('lostpointercapture', padUpEv(100, pyLost, 521, 'lostpointercapture'));
    const afterLost = dyScroll(lostSent);
    padEl.emit('pointerup', padUpEv(140, pyLost, 522));
    await sleep(140);
    check('双指滚动中一指 lostpointercapture：另一指抬起不补发惯性/右键',
        [dyScroll(lostSent), clickArgs(lostSent)], [afterLost, []]);
    t.cancelPadGesture();

    // 高刷新率采样：160 个事件 / 160ms，旧 16 条缓冲会截断，新 48 条/120ms 窗保持惯性
    const highSent = [];
    t.state.conn = { open: true, send: (m) => highSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    const realNow = performance.now;
    let fakeNow = 10000;
    performance.now = () => fakeNow;
    try {
        padEl.emit('pointerdown', padDownEv(100, 100, 531));
        padEl.emit('pointerdown', padDownEv(140, 100, 532));
        let highY = 100;
        for (let i = 0; i < 80; i++) {
            fakeNow += 2;
            highY += 1.5;
            padEl.emit('pointermove', padMoveEv(100, highY, 531));
            padEl.emit('pointermove', padMoveEv(140, highY, 532));
        }
        padEl.emit('pointerup', padUpEv(100, highY, 531));
        padEl.emit('pointerup', padUpEv(140, highY, 532));
        const highAtRelease = dyScroll(highSent);
        fakeNow += 32;
        await sleep(40);
        check('240Hz+ 高频双指采样（160 事件/160ms）松手仍能触发惯性', dyScroll(highSent) > highAtRelease, true);
    } finally {
        performance.now = realNow;
        t.cancelPadGesture();
    }

    // 横向轴锁 + 松手惯性只滚 dx，dy 始终为 0
    const horizSent = [];
    t.state.conn = { open: true, send: (m) => horizSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(50, 150, 541));
    padEl.emit('pointerdown', padDownEv(90, 150, 542));
    padEl.emit('pointermove', padMoveEv(50, 150, 541)); // 基线 avg(70,150) dist40
    for (let i = 1; i <= 12; i++) {
        await sleep(16);
        padEl.emit('pointermove', padMoveEv(50 + i * 9, 150 + (i % 2), 541));
        padEl.emit('pointermove', padMoveEv(90 + i * 9, 150 + (i % 2), 542));
    }
    const dxSumOf = (arr) => arr.filter((m) => m.op === 'mouse.scroll').reduce((s, m) => s + (m.args.dx || 0), 0);
    const horizDxAtRelease = dxSumOf(horizSent);
    padEl.emit('pointerup', padUpEv(158, 150, 541));
    padEl.emit('pointerup', padUpEv(198, 150, 542));
    await sleep(140);
    check('横向轴锁惯性：松手后只续滚 dx，dy 始终为 0',
        [dxSumOf(horizSent) > horizDxAtRelease, dyScroll(horizSent)], [true, 0]);
    t.cancelPadGesture();

    // 惯性最长 640ms 自动停止
    const capSent = [];
    t.state.conn = { open: true, send: (m) => capSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 100, 551));
    padEl.emit('pointerdown', padDownEv(140, 100, 552));
    let pyCap = 100;
    for (let i = 0; i < 12; i++) {
        await sleep(16);
        pyCap += 9;
        padEl.emit('pointermove', padMoveEv(100, pyCap, 551));
        padEl.emit('pointermove', padMoveEv(140, pyCap, 552));
    }
    padEl.emit('pointerup', padUpEv(100, pyCap, 551));
    padEl.emit('pointerup', padUpEv(140, pyCap, 552));
    await sleep(700);
    const capAt700 = dyScroll(capSent);
    await sleep(100);
    check('惯性滚动超过 640ms 后自动停止（700ms 后不再滚动）', dyScroll(capSent), capAt700);
    t.cancelPadGesture();

    // 真实触屏：第二指落下后不会先发一个“原位 pointermove”基线，首帧移动必须立即生效
    const baseSent = [];
    t.state.conn = { open: true, send: (m) => baseSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 150, 561));
    padEl.emit('pointerdown', padDownEv(140, 150, 562));
    padEl.emit('pointermove', padMoveEv(60, 150, 561)); // p1 100->60：dist 40->80，平均位移 20
    check('真实触屏无原位 pointermove：第二指落下即建基线，首帧移动即识别捏合',
        keyArgs(baseSent), [{ key: 'ctrl', action: 'press' }]);
    padEl.emit('pointercancel', Object.assign(padEv(60, 150, 561), { type: 'pointercancel' }));
    padEl.emit('pointerup', padUpEv(140, 150, 562));
    t.cancelPadGesture();

    console.log('--- 触摸板边界情况 ---');
    // 3→2 指重新基线：捏合中第三指介入释放 Ctrl；抬走第三指后剩余两指同向滑动重新滚动
    const b32Sent = [];
    t.state.conn = { open: true, send: (m) => b32Sent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    padEl.emit('pointerdown', padDownEv(100, 150, 601));
    padEl.emit('pointerdown', padDownEv(140, 150, 602));
    padEl.emit('pointermove', padMoveEv(60, 150, 601)); // dist 40->80，平均位移 20 -> 捏合
    check('3→2 前置：捏合启动 Ctrl', keyArgs(b32Sent), [{ key: 'ctrl', action: 'press' }]);
    padEl.emit('pointerdown', padDownEv(120, 190, 603));
    check('3→2 前置：第三指介入释放 Ctrl', keyArgs(b32Sent),
        [{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }]);
    const b32Before = dyScroll(b32Sent);
    padEl.emit('pointermove', padMoveEv(60, 160, 601));
    padEl.emit('pointermove', padMoveEv(140, 160, 602));
    padEl.emit('pointermove', padMoveEv(120, 200, 603));
    check('三指阶段不继续缩放滚轮', dyScroll(b32Sent), b32Before);
    padEl.emit('pointerup', padUpEv(120, 200, 603)); // 3 → 2
    let b32y = 160;
    for (let i = 1; i <= 5; i++) {
        b32y = 160 + i * 7;
        padEl.emit('pointermove', padMoveEv(60, b32y, 601));
        padEl.emit('pointermove', padMoveEv(140, b32y, 602));
    }
    check('3→2 重基线后剩余双指同向滑动重新产生滚轮', dyScroll(b32Sent) > b32Before, true);
    check('3→2 重基线后不重复按下 Ctrl', keyArgs(b32Sent),
        [{ key: 'ctrl', action: 'press' }, { key: 'ctrl', action: 'release' }]);
    padEl.emit('pointerup', padUpEv(60, b32y, 601));
    padEl.emit('pointerup', padUpEv(140, b32y, 602));
    check('3→2 收尾松开不误发右键', clickArgs(b32Sent), []);
    t.cancelPadGesture();

    // tap-then-drag 时间与距离边界（<=200ms 且 <=36px 才算第二击；轻点 <=219ms 且位移 <=8px）
    const bTapSent = [];
    t.state.conn = { open: true, send: (m) => bTapSent.push(m) };
    t.state.authed = true;
    t.cancelPadGesture();
    const realPerfNow2 = performance.now;
    let bNow = 30000;
    performance.now = () => bNow;
    try {
        padEl.emit('pointerdown', padDownEv(100, 100, 611));
        bNow = 30000;
        padEl.emit('pointerup', padUpEv(100, 100, 611));
        bNow = 30200; // 精确 200ms
        padEl.emit('pointerdown', padDownEv(136, 100, 612)); // 精确 36px
        check('200ms/36px 边界内：第二击落指进入 tap-drag armed 且未先发 click',
            bTapSent.filter((m) => m.op === 'mouse.click').length, 0);
        padEl.emit('pointermove', padMoveEv(150, 100, 612));
        check('200ms/36px 边界内：移动超过 6px 发 mouse.down(left)',
            bTapSent.filter((m) => m.op === 'mouse.down').map((m) => m.args), [{ button: 'left' }]);
        padEl.emit('pointerup', padUpEv(150, 100, 612));
        check('200ms/36px 边界 tap-drag 结束发 mouse.up 且无 click',
            [bTapSent.filter((m) => m.op === 'mouse.up').length, bTapSent.filter((m) => m.op === 'mouse.click').length],
            [1, 0]);
        t.cancelPadGesture();

        bTapSent.length = 0;
        bNow = 40000;
        padEl.emit('pointerdown', padDownEv(100, 100, 613));
        padEl.emit('pointerup', padUpEv(100, 100, 613));
        bNow = 40201; // 201ms 超过边界
        padEl.emit('pointerdown', padDownEv(136, 100, 614));
        check('201ms 超过边界：第二击落指前先补发第一次 click，不进入拖动',
            [bTapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), bTapSent.some((m) => m.op === 'mouse.down')],
            [[{ button: 'left' }], false]);
        padEl.emit('pointermove', padMoveEv(150, 100, 614));
        padEl.emit('pointerup', padUpEv(150, 100, 614));
        check('201ms 越界后的移动不作为 tap-drag 发 mouse.down', bTapSent.some((m) => m.op === 'mouse.down'), false);
        t.cancelPadGesture();

        bTapSent.length = 0;
        bNow = 50000;
        padEl.emit('pointerdown', padDownEv(100, 100, 615));
        padEl.emit('pointerup', padUpEv(100, 100, 615));
        bNow = 50050;
        padEl.emit('pointerdown', padDownEv(137, 100, 616)); // 37px 超过 36px 边界
        check('37px 超过边界：先补发第一次 click，不进入拖动',
            [bTapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), bTapSent.some((m) => m.op === 'mouse.down')],
            [[{ button: 'left' }], false]);
        padEl.emit('pointerup', padUpEv(137, 100, 616));
        t.cancelPadGesture();

        bTapSent.length = 0;
        bNow = 60000;
        padEl.emit('pointerdown', padDownEv(100, 100, 617));
        bNow = 60219; // 219ms < 220ms
        padEl.emit('pointerup', padUpEv(100, 100, 617));
        t.flushPendingTap();
        check('219ms 轻点（<220ms）仍发左键 click',
            bTapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), [{ button: 'left' }]);
        t.cancelPadGesture();

        bTapSent.length = 0;
        bNow = 70000;
        padEl.emit('pointerdown', padDownEv(100, 100, 618));
        bNow = 70220; // 220ms 不满足 <220ms
        padEl.emit('pointerup', padUpEv(100, 100, 618));
        t.flushPendingTap();
        check('220ms 按住（不满足 <220ms）不发 click', bTapSent.filter((m) => m.op === 'mouse.click').length, 0);
        t.cancelPadGesture();

        bTapSent.length = 0;
        bNow = 80000;
        padEl.emit('pointerdown', padDownEv(100, 100, 619));
        bNow = 80050;
        padEl.emit('pointermove', padMoveEv(108, 100, 619)); // 精确 8px
        padEl.emit('pointerup', padUpEv(108, 100, 619));
        t.flushPendingTap();
        check('单指移动 8px（不满足 >8px）仍算轻点发 click',
            bTapSent.filter((m) => m.op === 'mouse.click').map((m) => m.args), [{ button: 'left' }]);
        t.cancelPadGesture();

        bTapSent.length = 0;
        bNow = 90000;
        padEl.emit('pointerdown', padDownEv(100, 100, 620));
        bNow = 90050;
        padEl.emit('pointermove', padMoveEv(108.5, 100, 620)); // 8.5px > 8px
        padEl.emit('pointerup', padUpEv(108.5, 100, 620));
        t.flushPendingTap();
        check('单指移动 8.5px（>8px）不算轻点，不补发 click', bTapSent.filter((m) => m.op === 'mouse.click').length, 0);
    } finally {
        performance.now = realPerfNow2;
        t.cancelPadGesture();
    }

    console.log(fail ? `\n${fail} 项失败` : '\n全部通过');
    process.exit(fail ? 1 : 0);
});
return;
console.log(fail ? `\n${fail} 项失败` : '\n全部通过');
process.exit(fail ? 1 : 0);