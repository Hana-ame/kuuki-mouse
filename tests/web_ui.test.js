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
check('键盘页内容贴屏幕下方', css.includes('#view-keys > .mod-strip { margin-top: auto; }'), true);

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
        tagName: tag, children: [], dataset: {}, style: {}, value: '', textContent: '', innerHTML: '',
        checked: false, disabled: false,
        classList: {
            add: (...c) => c.forEach((x) => cls.add(x)),
            remove: (...c) => c.forEach((x) => cls.delete(x)),
            toggle: (c, on) => { if (on === undefined ? !cls.has(c) : on) cls.add(c); else cls.delete(c); },
            contains: (c) => cls.has(c),
        },
        appendChild(c) { this.children.push(c); return c; },
        addEventListener() {},
        contains() { return false; },
        focus() {}, blur() {},
        setPointerCapture() {}, releasePointerCapture() {},
        getBoundingClientRect() { return { width: 320, height: 320, left: 0, top: 0, right: 320, bottom: 320 }; },
    };
    Object.defineProperty(el, 'className', {
        get: () => [...cls].join(' '),
        set: (v) => { cls.clear(); String(v).split(/\s+/).filter(Boolean).forEach((c) => cls.add(c)); },
    });
    return el;
}
global.document = {
    getElementById: (id) => (els[id] = els[id] || mkEl('div')),
    createElement: mkEl,
    querySelectorAll: () => [],
    activeElement: null,
};
global.window = {
    addEventListener() {}, removeEventListener() {}, isSecureContext: true,
    DeviceMotionEvent: undefined, DeviceOrientationEvent: undefined,
};
const store = new Map();
global.sessionStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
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

console.log(fail ? `\n${fail} 项失败` : '\n全部通过');
process.exit(fail ? 1 : 0);