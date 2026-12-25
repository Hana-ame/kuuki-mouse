// 前端安全冒烟：生产调试面关闭、地址栏去 token、sessionStorage 刷新恢复、1008 清配对
// 从仓库根跑: node tests/web_security.test.js
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..');
const src = fs.readFileSync(path.join(ROOT, 'web', 'app.js'), 'utf8');

let fail = 0;
function check(name, got, want) {
    const ok = JSON.stringify(got) === JSON.stringify(want);
    if (!ok) {
        fail += 1;
        console.log(`  FAIL ${name}\n       得到 ${JSON.stringify(got)}\n       期望 ${JSON.stringify(want)}`);
    } else console.log(`  ok   ${name}`);
}

function makeEnv({ hash = '', search = '', seed = null } = {}) {
    const els = {};
    const handlers = {};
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
            addEventListener(ev, fn) { handlers[ev] = fn; },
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
    const store = new Map();
    if (seed) store.set('kuuki_pair_v1', JSON.stringify(seed));
    const historyCalls = [];
    const location = { hash, pathname: '/v2/', search };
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
            this.conn = new FakeConn(); FakePeer.lastConn = this.conn; return this.conn;
        }
        destroy() { this.destroyed = true; }
        reconnect() {}
    }
    const sandbox = {
        console, setTimeout, clearTimeout, setInterval, clearInterval,
        URLSearchParams, TextEncoder,
        document: {
            getElementById: (id) => (els[id] = els[id] || mkEl('div')),
            createElement: mkEl,
            querySelectorAll: () => [],
            activeElement: null,
        },
        window: { addEventListener() {}, removeEventListener() {}, isSecureContext: true },
        location, history: { replaceState(...args) { historyCalls.push(args); } },
        sessionStorage: {
            getItem: (k) => (store.has(k) ? store.get(k) : null),
            setItem: (k, v) => store.set(k, String(v)),
            removeItem: (k) => store.delete(k),
        },
        navigator: { vibrate() {} },
        requestAnimationFrame: (fn) => setTimeout(fn, 0),
        Peer: FakePeer,
    };
    vm.runInNewContext(src, sandbox);
    return { sandbox, els, store, historyCalls, FakePeer, location };
}

console.log('--- 生产模式：扫码后清地址栏、无调试面、仍可认证 ---');
{
    const env = makeEnv({ hash: '#/ABCDE?token=s3cret', search: '' });
    check('调试面默认不挂载', env.sandbox.window.__kuukiPad, undefined);
    check('history.replaceState 清除 hash/token', env.historyCalls[0], [null, '', '/v2/']);
    check('配对写入 sessionStorage', JSON.parse(env.store.get('kuuki_pair_v1')), { room: 'ABCDE', token: 's3cret' });
    const peer = env.FakePeer.last;
    peer.handlers.open();
    peer.conn.handlers.open();
    check('peer.connect 仍连正确房间', peer.targetId, 'kuuki-mouse-ABCDE');
    check('auth 首帧仍携带 token', peer.conn.sent[0].token, 's3cret');
}

console.log('--- 刷新页面（无 hash）从 sessionStorage 恢复 ---');
{
    const env = makeEnv({ hash: '', search: '', seed: { room: 'ABCDE', token: 's3cret' } });
    check('无 hash 不调用 replaceState', env.historyCalls.length, 0);
    const peer = env.FakePeer.last;
    peer.handlers.open();
    peer.conn.handlers.open();
    check('从 sessionStorage 恢复房间', peer.targetId, 'kuuki-mouse-ABCDE');
    check('从 sessionStorage 恢复 token 认证', peer.conn.sent[0].token, 's3cret');
}

console.log('--- 1008 未授权：停止重连并清除本地配对 ---');
{
    const env = makeEnv({ hash: '#/ABCDE?token=wrong', search: '' });
    const peer = env.FakePeer.last;
    peer.handlers.open();
    peer.conn.handlers.open();
    peer.conn.handlers.data({ v: 1, k: 'close', code: 1008, reason: 'unauthorized' });
    check('1008 后清除 sessionStorage 配对', env.store.has('kuuki_pair_v1'), false);
    check('显示重新扫码提示', String(env.els.authBanner.textContent).includes('重新扫最新二维码'), true);
    check('状态显示未授权', String(env.els.statusText.textContent).includes('未授权'), true);
}

console.log(fail ? `\n${fail} 项失败` : '\n全部通过');
process.exit(fail ? 1 : 0);