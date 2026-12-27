// kuuki-mouse phone pad — GitHub Pages / local HTTP client
// (Link v1 over PeerJS DataChannel by default; same-origin WS on the optional --addr page)
(() => {
  'use strict';

  const PEER_PREFIX = 'kuuki-mouse';
  const CHUNK_CHARS = 1000;
  const CHUNK_KEY = '__kuuki_chunk';
  const MAX_CHUNK_PARTS = 256;
  const MAX_CHUNK_CHARS = 4096;
  const MAX_CHUNK_BYTES = 1048576;
  const CHUNK_TTL_MS = 30000;
  const MAX_CHUNK_SESSIONS = 8;
  const PAIR_STORAGE_KEY = 'kuuki_pair_v1';
  // GitHub Pages 是 https → PeerJS；--addr 本地页是 http → 同源 /ws。
  // 也允许 ?transport=ws 显式指定（测试 / 反代 HTTPS 场景）。
  const WS_MODE = location.protocol === 'http:'
    || new URLSearchParams(location.search || '').get('transport') === 'ws';

  const $ = (id) => document.getElementById(id);
  const DEG = Math.PI / 180;
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
  let authToken = '';

  // ---------------- UI helpers ----------------
  const toastEl = $('toast');
  let toastTimer = null;
  function toast(text, isError = false) {
    if (!toastEl) return;
    toastEl.textContent = text;
    toastEl.classList.toggle('error', !!isError);
    toastEl.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove('show'), 2200);
  }
  function setStatus(text) { $('statusText').textContent = text; }
  function setDot(cls) { $('connDot').className = 'dot ' + cls; }
  function buzz(ms = 8) {
    if (navigator.vibrate) { try { navigator.vibrate(ms); } catch {} }
  }
  function showBanner(text) {
    const el = $('authBanner');
    if (!text) { el.classList.add('hidden'); return; }
    el.textContent = text;
    el.classList.remove('hidden');
  }

  // 手机软键盘弹出时 visualViewport 会变矮（iOS 尤甚）；同步成 --app-h 让整个
  // pad 布局缩进键盘上方，而不是让键盘盖住底部按钮半行。
  function syncViewportHeight() {
    const vv = window.visualViewport;
    const h = (vv && vv.height) || window.innerHeight || 0;
    const root = document.documentElement;
    if (!h || !root || !root.style) return;
    root.style.setProperty('--app-h', Math.round(h) + 'px');
  }
  syncViewportHeight();
  window.addEventListener('resize', syncViewportHeight);
  if (window.visualViewport) {
    window.visualViewport.addEventListener('resize', syncViewportHeight);
  }

  // ---------------- protocol / transport (PeerJS default; optional same-origin WS) ----------------
  const state = {
    room: '', authed: false, peer: null, conn: null, seq: 0, pending: new Map(),
    reconnectMs: 600, reconnectTimer: null, stoppedReconnect: false,
    screen: { width: 1920, height: 1080 }, session: '', server: null,
    dragLocked: false, dragPending: false, tapDragging: false, chunkIn: new Map(), chunkSeq: 0,
  };

  function normalizePairing(room, token) {
    return { room: String(room || '').trim().toUpperCase(), token: String(token || '') };
  }

  function readStoredPairing() {
    try {
      const raw = sessionStorage.getItem(PAIR_STORAGE_KEY);
      if (!raw) return null;
      const obj = JSON.parse(raw);
      if (!obj || typeof obj !== 'object') return null;
      const p = normalizePairing(obj.room, obj.token);
      return p.room ? p : null;
    } catch { return null; }
  }

  function storePairing(pairing) {
    try { sessionStorage.setItem(PAIR_STORAGE_KEY, JSON.stringify(pairing)); } catch {}
  }

  function clearStoredPairing() {
    try { sessionStorage.removeItem(PAIR_STORAGE_KEY); } catch {}
  }

  function parsePairing() {
    // URL format: https://hana-ame.github.io/kuuki-mouse/#/<ROOM>?token=<TOKEN>
    const raw = location.hash.replace(/^#\/?/, '');
    if (!raw) return readStoredPairing() || { room: '', token: '' };
    if (raw.includes('=') && !raw.includes('?')) {
      const params = new URLSearchParams(raw);
      return normalizePairing(params.get('room'), params.get('token'));
    }
    const q = raw.indexOf('?');
    const room = q >= 0 ? raw.slice(0, q) : raw;
    const params = new URLSearchParams(q >= 0 ? raw.slice(q + 1) : '');
    return normalizePairing(room, params.get('token'));
  }

  function sendRaw(obj) {
    try { state.conn.send(obj); return true; } catch { return false; }
  }

  function peerSend(obj) {
    if (!state.conn || !state.conn.open) return false;
    const text = JSON.stringify(obj);
    if (text.length <= CHUNK_CHARS) return sendRaw(obj);
    const id = 'c' + (++state.chunkSeq) + '-' + Math.random().toString(36).slice(2, 8);
    const total = Math.ceil(text.length / CHUNK_CHARS);
    for (let i = 0; i < total; i++) {
      const part = {
        [CHUNK_KEY]: id, n: i, total,
        d: text.slice(i * CHUNK_CHARS, (i + 1) * CHUNK_CHARS),
      };
      if (!sendRaw(part)) return false;
    }
    return true;
  }

  function utf8Len(str) {
    if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(str).length;
    return str.length * 3;
  }

  function cleanupChunks(now = Date.now()) {
    let total = 0;
    for (const [id, info] of state.chunkIn) {
      if (now - (info.updated || 0) > CHUNK_TTL_MS) {
        state.chunkIn.delete(id);
        continue;
      }
      total += info.bytes || 0;
    }
    while (total > MAX_CHUNK_BYTES && state.chunkIn.size) {
      const oldest = state.chunkIn.keys().next().value;
      total -= state.chunkIn.get(oldest).bytes || 0;
      state.chunkIn.delete(oldest);
    }
  }

  function feedChunk(msg) {
    if (!msg || typeof msg !== 'object' || !(CHUNK_KEY in msg)) return msg;
    const id = msg[CHUNK_KEY];
    const n = msg.n, total = msg.total, piece = msg.d;
    if (typeof id !== 'string' || !id || id.length > 64) return null;
    if (!Number.isInteger(n) || !Number.isInteger(total) || total <= 0
        || total > MAX_CHUNK_PARTS || n < 0 || n >= total) return null;
    if (typeof piece !== 'string' || piece.length > MAX_CHUNK_CHARS) return null;
    cleanupChunks();
    let info = state.chunkIn.get(id);
    if (!info) {
      if (state.chunkIn.size >= MAX_CHUNK_SESSIONS) {
        const oldest = state.chunkIn.keys().next().value;
        state.chunkIn.delete(oldest);
      }
      info = { total, parts: new Map(), count: 0, bytes: 0, updated: Date.now() };
      state.chunkIn.set(id, info);
    }
    if (info.total !== total) { state.chunkIn.delete(id); return null; }
    const old = info.parts.get(n);
    const oldBytes = typeof old === 'string' ? utf8Len(old) : 0;
    const newBytes = utf8Len(piece);
    const nextBytes = info.bytes - oldBytes + newBytes;
    if (nextBytes > MAX_CHUNK_BYTES) { state.chunkIn.delete(id); return null; }
    if (typeof old !== 'string') info.count += 1;
    info.parts.set(n, piece);
    info.bytes = nextBytes;
    info.updated = Date.now();
    if (info.count < total) return null;
    state.chunkIn.delete(id);
    let text = '';
    for (let i = 0; i < total; i++) {
      const p = info.parts.get(i);
      if (typeof p !== 'string') return null;
      text += p;
    }
    try { return JSON.parse(text); } catch { return null; }
  }

  function req(op, args = {}, opts = {}) {
    return new Promise((resolve, reject) => {
      if (!state.authed || !state.conn || !state.conn.open) {
        reject(new Error('未连接')); return;
      }
      const id = ++state.seq;
      const frame = { v: 1, k: 'req', id, op, args };
      if (opts.deadline_ms) frame.deadline_ms = opts.deadline_ms;
      const timer = setTimeout(() => {
        state.pending.delete(id);
        reject(new Error(op + ' 超时'));
      }, opts.timeout || Math.max(4000, (opts.deadline_ms || 0) + 1000));
      state.pending.set(id, { resolve, reject, timer });
      if (!peerSend(frame)) {
        clearTimeout(timer); state.pending.delete(id); reject(new Error('未连接'));
      }
    });
  }

  function fire(op, args = {}) {
    if (!state.authed || !state.conn || !state.conn.open) return false;
    return peerSend({ v: 1, k: 'req', id: ++state.seq, op, args });
  }

  function rejectPending(reason) {
    for (const [, item] of state.pending) {
      clearTimeout(item.timer);
      item.reject(new Error(reason));
    }
    state.pending.clear();
  }

  function cleanupTransport() {
    state.authed = false;
    state.chunkIn.clear();
    stopAllRepeats();
    cancelPadGesture(); // clears pending tap / tap-drag timers; server releases held buttons on disconnect
    state.dragPending = false;
    if (state.dragLocked) resetDragUI();
    else syncPadDragClasses();
    state.pending.forEach((item) => clearTimeout(item.timer));
    if (state.conn) {
      const conn = state.conn;
      state.conn = null;
      try { conn.close(); } catch {}
    }
    if (state.peer) {
      const peer = state.peer;
      state.peer = null;
      try { peer.destroy(); } catch {}
    }
  }

  function handleFrame(msg) {
    if (!msg || typeof msg !== 'object' || msg.v !== 1) return;
    const kind = msg.k;
    if (kind === 'res') {
      const item = state.pending.get(msg.id);
      if (!item) return; // fire-and-forget response
      clearTimeout(item.timer);
      state.pending.delete(msg.id);
      if (msg.ok === true) item.resolve(msg.result);
      else {
        const err = msg.error || { code: 'unknown', message: '请求失败' };
        const e = new Error(err.message || err.code || '请求失败');
        e.error = err;
        item.reject(e);
      }
    } else if (kind === 'ping') {
      const pong = { v: 1, k: 'pong', ts: msg.ts };
      if (Object.prototype.hasOwnProperty.call(msg, 'seq')) pong.seq = msg.seq;
      peerSend(pong);
    } else if (kind === 'pong') {
      // server keepalive acknowledgement
    } else if (kind === 'evt') {
      // v1 phone pad has no server-push streams yet
    } else if (kind === 'close') {
      state.serverClose = { code: msg.code, reason: msg.reason };
      if (msg.code === 1008) {
        clearStoredPairing();
        state.stoppedReconnect = true;
        setDot('off'); setStatus('已断开（未授权）');
        showBanner(WS_MODE
          ? '服务器拒绝认证（token 无效或已过期）。请重新打开电脑终端里打印/二维码的最新本机地址。'
          : '服务器拒绝认证（token 无效或已过期）。请重新扫最新二维码。');
      } else if (msg.code === 1002) {
        state.stoppedReconnect = true;
        setDot('off'); setStatus('协议错误');
        showBanner(`协议错误：${msg.reason || 'invalid frame'}。请刷新页面重试。`);
      }
    }
  }

  function beginAuth(conn) {
    setStatus('已连上，正在认证…');
    const id = ++state.seq;
    const authFrame = {
      v: 1, k: 'auth', id, protocol: 1, token: authToken,
      client: { name: 'web-pad', version: '0.2.0' },
      limits: { max_frame_bytes: 131072 },
    };
    const timer = setTimeout(() => {
      if (state.pending.has(id)) {
        state.pending.delete(id);
        toast('认证超时', true);
        try { conn.close(); } catch {}
      }
    }, 10000);
    state.pending.set(id, {
      timer,
      resolve: (result) => {
        state.authed = true;
        state.session = (result && result.session) || '';
        state.server = (result && result.server) || null;
        state.reconnectMs = 600;
        state.stoppedReconnect = false;
        setDot('on');
        setStatus(`已连接 · 会话 ${state.session}`);
        refreshScreenInfo();
      },
      reject: (err) => {
        const code = err && err.error && err.error.code;
        setDot('off'); setStatus('认证失败');
        if (code === 'unauthorized') {
          clearStoredPairing();
          state.stoppedReconnect = true;
          showBanner('认证失败：token 不正确或已过期。请重新扫描电脑终端/二维码里的最新配对地址。');
        } else toast(err.message || '认证失败', true);
      },
    });
    if (!peerSend(authFrame)) {
      clearTimeout(timer);
      state.pending.delete(id);
      toast('发送认证失败', true);
    }
  }

  function onConnData(conn, data) {
    if (state.conn !== conn) return;
    const msg = feedChunk(data);
    if (msg) handleFrame(msg);
  }

  function onConnGone(conn) {
    if (state.conn !== conn) return;
    state.authed = false;
    cancelPadGesture();
    stopAllRepeats();
    rejectPending('连接断开');
    state.dragPending = false;
    resetDragUI();
    resetKeyboardMods();
    state.conn = null;
    if (state.serverClose && state.serverClose.code === 1008) state.stoppedReconnect = true;
    if (state.stoppedReconnect) {
      setDot('off');
      if (!state.serverClose || state.serverClose.code !== 1008) setStatus('已断开');
      return;
    }
    setDot('warn');
    setStatus(WS_MODE ? '连接断开，重连 WS 中…' : '连接断开，重连中…');
    scheduleReconnect();
  }

  function dialHost(peer) {
    if (state.peer !== peer || state.conn) return;
    setStatus('PeerJS 已就绪，正在连接电脑…');
    let conn;
    try {
      conn = peer.connect(`${PEER_PREFIX}-${state.room}`, {
        serialization: 'json', reliable: true, metadata: { role: 'pad' },
      });
    } catch (err) { scheduleReconnect(); return; }
    state.conn = conn;

    conn.on('open', () => {
      if (state.conn !== conn) return;
      beginAuth(conn);
    });
    conn.on('data', (data) => onConnData(conn, data));
    conn.on('close', () => onConnGone(conn));
    conn.on('error', () => onConnGone(conn));
  }

  function connectWs() {
    showBanner('');
    setDot('warn'); setStatus('正在连接本机 WS…');
    state.authed = false;
    state.serverClose = null;
    const proto = location.protocol === 'https:' ? 'wss://' : 'ws://';
    let ws;
    try { ws = new WebSocket(`${proto}${location.host}/ws`); }
    catch (err) { setStatus('WS 初始化失败'); scheduleReconnect(); return; }
    const conn = {
      get open() { return ws.readyState === 1; },
      send(obj) { ws.send(JSON.stringify(obj)); },
      close() { try { ws.close(); } catch {} },
    };
    state.conn = conn;
    ws.onopen = () => { if (state.conn === conn) beginAuth(conn); };
    ws.onmessage = (ev) => {
      if (state.conn !== conn) return;
      let data;
      try { data = JSON.parse(ev.data); } catch { return; }
      onConnData(conn, data);
    };
    ws.onclose = () => onConnGone(conn);
    ws.onerror = () => onConnGone(conn);
  }

  function connect() {
    if (state.stoppedReconnect) return;
    clearTimeout(state.reconnectTimer);
    if (state.conn) return;
    if (WS_MODE) {
      connectWs();
      return;
    }
    if (!state.room) {
      setDot('off'); setStatus('缺少房间码');
      showBanner('缺少房间码：请扫描电脑终端/二维码里的 GitHub Pages 配对地址（形如 https://hana-ame.github.io/kuuki-mouse/v2/#/ABCDE?token=…），不要直接打开裸页面。');
      return;
    }
    if (state.peer) return;
    showBanner('');
    setDot('warn'); setStatus('正在连接 PeerJS…');
    if (typeof Peer === 'undefined') {
      setDot('off'); setStatus('PeerJS 库未加载');
      showBanner('PeerJS 库加载失败：请刷新页面重试。');
      return;
    }
    state.authed = false;
    state.serverClose = null;

    let peer;
    try { peer = new Peer(); } // 随机 peer id，走 PeerJS 公开 broker 与电脑端直连
    catch (err) { setStatus('PeerJS 初始化失败'); scheduleReconnect(); return; }
    state.peer = peer;

    peer.on('open', () => {
      if (state.peer !== peer) return;
      dialHost(peer);
    });

    peer.on('error', (err) => {
      if (state.peer !== peer) return;
      const type = (err && err.type) || '';
      if (type === 'peer-unavailable') {
        // 电脑端还没注册/已离线：保留当前信令 Peer 与 peer id，只重试.connect()
        state.lastPeerError = type;
        setDot('warn'); setStatus('等待电脑端上线（PeerJS 房间未找到）…');
        scheduleReconnect(true);
        return;
      }
      state.lastPeerError = type || String(err);
      setDot('off'); setStatus('PeerJS 错误：' + (type || 'network'));
      if (type === 'unavailable-id') state.stoppedReconnect = true;
      else scheduleReconnect();
    });
    peer.on('disconnected', () => {
      if (state.peer !== peer || state.stoppedReconnect) return;
      setStatus('PeerJS 信令断开，重连中…');
      try { peer.reconnect(); } catch {}
    });
    peer.on('close', () => {
      if (state.peer !== peer) return;
      state.peer = null;
      if (!state.stoppedReconnect) scheduleReconnect();
    });
  }

  function scheduleReconnect(keepPeer = false) {
    if (state.stoppedReconnect) return;
    if (keepPeer) state.reconnectKeepPeer = true;
    clearTimeout(state.reconnectTimer);
    const delay = state.reconnectMs;
    state.reconnectMs = Math.min(8000, Math.round(state.reconnectMs * 1.6));
    state.reconnectTimer = setTimeout(() => {
      const keep = state.reconnectKeepPeer;
      state.reconnectKeepPeer = false;
      if (keep && state.peer && !state.peer.destroyed && state.peer.open) {
        state.conn = null;
        dialHost(state.peer);
        return;
      }
      cleanupTransport();
      connect();
    }, delay);
  }

  async function refreshScreenInfo() {
    try {
      const info = await req('system.info', {}, { timeout: 8000 });
      if (info && info.screen && info.screen.width > 0) {
        state.screen = { width: info.screen.width, height: info.screen.height };
        $('padStat').textContent = `屏幕 ${info.screen.width}×${info.screen.height}`;
      }
    } catch { /* status line already shows connection */ }
  }

  // ---------------- touch mouse pad ----------------
  const pad = $('touchpad');
  const pointers = new Map();
  let padRect = null;
  let gesture = null;
  let pendingMoveX = 0, pendingMoveY = 0, moveScheduled = false;
  let padSens = 1.3;
  const SCROLL_DEADZONE = 14;
  const SCROLL_STEP = 12;
  const SCROLL_AXIS_LOCK_RATIO = 1.5;
  const SCROLL_INERTIA_MIN_SPEED = 0.25; // px/ms
  const SCROLL_INERTIA_STOP_SPEED = 0.05;
  const SCROLL_INERTIA_DECAY = 0.92; // per 16ms
  const SCROLL_INERTIA_MAX_MS = 640;
  const PINCH_DEADZONE_PX = 10;
  const PINCH_DEADZONE_RATIO = 0.08;
  const PINCH_LOG_STEP = 0.12;
  const PAD_ACCEL_MIN = 0.8;
  const PAD_ACCEL_MAX = 1.45;
  const PAD_ACCEL_SLOW_SPEED = 0.04; // px/ms, below this fully precision gain
  const PAD_ACCEL_FAST_SPEED = 0.8;
  const TAP_MAX_MS = 220;
  const TAP_MOVE_PX = 8;
  const TAP_DRAG_WINDOW_MS = 200;
  const TAP_DRAG_MAX_DIST = 36;
  const TAP_DRAG_START_PX = 6;
  const TAP_DRAG_HOLD_MS = 160;

  let pendingTap = null; // { x, y, tUp, timer } — first tap waiting to see if it is tap-then-drag
  let tapDragHoldTimer = null;
  let scrollInertia = null;
  let pinchCtrlDown = false;

  function stopScrollInertia() {
    if (!scrollInertia) return;
    clearTimeout(scrollInertia.timer);
    scrollInertia = null;
  }

  function startScrollInertia(g) {
    stopScrollInertia();
    const now = performance.now();
    if (!g || g.scrollMode !== 'scroll' || !g.scrollArmed) return;
    // Synchronous/very short flicks are treated as direct scroll only; avoids
    // synthetic test events (same timestamp) and accidental micro-flicks.
    if (now - g.t0 < 80) return;
    const samples = (g.scrollSamples || []).filter((s) => now - s.t <= 120);
    if (samples.length < 2) return;
    const first = samples[0], last = samples[samples.length - 1];
    // 手指在松手前已经停住：按精准停住处理，不把之前的滑动速度当成甩动。
    if (now - last.t > 45) return;
    const span = last.t - first.t;
    if (span < 30) return;
    let vx = (last.x - first.x) / span;
    let vy = (last.y - first.y) / span;
    if (g.scrollAxis === 'x') vy = 0;
    else if (g.scrollAxis === 'y') vx = 0;
    if (Math.hypot(vx, vy) < SCROLL_INERTIA_MIN_SPEED) return;
    const info = {
      vx, vy, accX: 0, accY: 0, axis: g.scrollAxis,
      lastT: now, startT: now, timer: null,
    };
    scrollInertia = info;
    const tick = () => {
      if (scrollInertia !== info) return;
      const t = performance.now();
      const dt = Math.min(32, Math.max(1, t - info.lastT));
      info.lastT = t;
      info.accX += info.vx * dt;
      info.accY += info.vy * dt;
      let sx = Math.trunc(info.accX / SCROLL_STEP);
      let sy = Math.trunc(info.accY / SCROLL_STEP);
      if (info.axis === 'x') sy = 0;
      else if (info.axis === 'y') sx = 0;
      if (sx || sy) {
        info.accX -= sx * SCROLL_STEP;
        info.accY -= sy * SCROLL_STEP;
        fire('mouse.scroll', { dx: sx, dy: sy });
      }
      const decay = Math.pow(SCROLL_INERTIA_DECAY, dt / 16);
      info.vx *= decay; info.vy *= decay;
      if (t - info.startT >= SCROLL_INERTIA_MAX_MS
          || Math.hypot(info.vx, info.vy) < SCROLL_INERTIA_STOP_SPEED) {
        scrollInertia = null;
        return;
      }
      info.timer = setTimeout(tick, 16);
    };
    info.timer = setTimeout(tick, 16);
  }

  function startPinch() {
    if (pinchCtrlDown) return;
    if (fire('keyboard.key', { key: 'ctrl', action: 'press' })) pinchCtrlDown = true;
  }

  function stopPinch() {
    if (!pinchCtrlDown) return;
    pinchCtrlDown = false;
    fire('keyboard.key', { key: 'ctrl', action: 'release' });
  }

  function resetPairState(g) {
    if (!g) return;
    if (g.scrollMode === 'pinch') stopPinch();
    g.inertia = null;
    g.pairAvg = null;
    g.scrollStartAvg = null;
    g.scrollArmed = false;
    g.scrollMode = null;
    g.scrollAxis = null;
    g.scrollAccX = 0;
    g.scrollAccY = 0;
    g.scrollSamples = [];
    g.pinchStartDist = null;
    g.pinchPrevDist = null;
    g.pinchAccum = 0;
  }

  function initPairBaseline(g) {
    if (!g || pointers.size !== 2) return;
    const pts = Array.from(pointers.values());
    const avg = { x: (pts[0].x + pts[1].x) / 2, y: (pts[0].y + pts[1].y) / 2 };
    const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    g.scrollStartAvg = avg;
    g.pairAvg = avg;
    g.pinchStartDist = dist;
    g.pinchPrevDist = dist;
  }

  function padAccelGain(g, dx, dy, now) {
    if (!g) return 1;
    const rawDt = now - (g.lastMoveT || now);
    const paused = rawDt > 80;
    // 停顿后重新起手按新鲜采样计算，避免旧停顿把首帧速度稀释成低速。
    const dt = paused ? 16 : Math.min(250, Math.max(8, rawDt));
    g.lastMoveT = now;
    const speed = Math.hypot(dx, dy) / dt;
    const span = PAD_ACCEL_FAST_SPEED - PAD_ACCEL_SLOW_SPEED;
    const t = Math.min(1, Math.max(0, (speed - PAD_ACCEL_SLOW_SPEED) / span));
    const target = PAD_ACCEL_MIN + (PAD_ACCEL_MAX - PAD_ACCEL_MIN) * t;
    g.accelSpeed = (!g.accelSpeed || paused) ? target : (g.accelSpeed * 0.7 + target * 0.3);
    return g.accelSpeed;
  }

  function syncPadDragClasses() {
    pad.classList.toggle('dragging', !!state.dragLocked);
    pad.classList.toggle('tap-dragging', !!state.tapDragging);
  }

  function clearTapDragHoldTimer() {
    if (tapDragHoldTimer !== null) {
      clearTimeout(tapDragHoldTimer);
      tapDragHoldTimer = null;
    }
  }

  function cancelPendingTap() {
    if (!pendingTap) return;
    clearTimeout(pendingTap.timer);
    pendingTap = null;
  }

  function flushPendingTap() {
    if (!pendingTap) return;
    clearTimeout(pendingTap.timer);
    pendingTap = null;
    if (state.dragLocked || state.dragPending || state.tapDragging) return;
    if (!state.authed || !state.conn || !state.conn.open) return;
    buzz(8);
    req('mouse.click', { button: 'left' }).catch((err) => toast(err.message, true));
  }

  function startTapDrag() {
    clearTapDragHoldTimer();
    if (!gesture || gesture.tapDrag !== 'armed') return false;
    if (state.dragLocked || state.dragPending || state.tapDragging) {
      gesture.tapDrag = null;
      return false;
    }
    if (!fire('mouse.down', { button: 'left' })) {
      gesture.tapDrag = null;
      return false;
    }
    state.tapDragging = true;
    gesture.tapDrag = 'active';
    gesture.moved = true;
    syncPadDragClasses();
    buzz(12);
    return true;
  }

  function endTapDrag(flushPendingMove = false) {
    clearTapDragHoldTimer();
    if (gesture && gesture.tapDrag) gesture.tapDrag = null;
    if (!state.tapDragging) return false;
    if (flushPendingMove) flushMove();
    else { pendingMoveX = 0; pendingMoveY = 0; }
    state.tapDragging = false;
    fire('mouse.up', { button: 'left' });
    syncPadDragClasses();
    return true;
  }

  function readPadRect() { padRect = pad.getBoundingClientRect(); }
  window.addEventListener('resize', () => { readPadRect(); }, { passive: true });
  window.addEventListener('orientationchange', () => setTimeout(readPadRect, 350));

  function flushMove() {
    moveScheduled = false;
    const ix = Math.trunc(pendingMoveX), iy = Math.trunc(pendingMoveY);
    pendingMoveX -= ix; pendingMoveY -= iy;
    if (ix || iy) fire('mouse.move_rel', { dx: ix, dy: iy });
  }
  function queueMove(dx, dy) {
    pendingMoveX += dx; pendingMoveY += dy;
    if (!moveScheduled) { moveScheduled = true; requestAnimationFrame(flushMove); }
  }

  function onPadDown(e) {
    e.preventDefault();
    stopScrollInertia();
    if (!padRect) readPadRect();
    try { pad.setPointerCapture(e.pointerId); } catch {}
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, lastX: e.clientX, lastY: e.clientY });
    const now = performance.now();
    if (pointers.size === 1) {
      stopPinch();
      let tapDrag = null;
      if (pendingTap) {
        const dt = now - pendingTap.tUp;
        const dist = Math.hypot(e.clientX - pendingTap.x, e.clientY - pendingTap.y);
        if (!state.dragLocked && !state.dragPending && !state.tapDragging
            && dt <= TAP_DRAG_WINDOW_MS && dist <= TAP_DRAG_MAX_DIST) {
          // Second touch near the first tap in time/space: it may become tap-then-drag.
          cancelPendingTap();
          tapDrag = 'armed';
        } else {
          // A tap elsewhere (or too late): emit the first click immediately and continue normally.
          flushPendingTap();
        }
      }
      gesture = {
        startX: e.clientX, startY: e.clientY, t0: now,
        lastMoveT: now, accelSpeed: 0,
        moved: false, maxPointers: 1, scrollAccX: 0, scrollAccY: 0, pairAvg: null,
        scrollStartAvg: null, scrollArmed: false, scrollMode: null, scrollAxis: null,
        scrollSamples: [], suppressSingle: false, inertia: null,
        pinchStartDist: null, pinchPrevDist: null, pinchAccum: 0,
        tapDrag,
      };
      if (tapDrag === 'armed') {
        clearTapDragHoldTimer();
        tapDragHoldTimer = setTimeout(() => {
          tapDragHoldTimer = null;
          if (pointers.size === 1 && gesture && gesture.tapDrag === 'armed') {
            startTapDrag();
          }
        }, TAP_DRAG_HOLD_MS);
      }
      pad.classList.add('active');
    } else if (gesture) {
      // Any second finger cancels pending tap / armed tap-drag, and releases an active drag immediately.
      cancelPendingTap();
      clearTapDragHoldTimer();
      if (state.tapDragging) {
        endTapDrag(false);
        gesture.moved = true;
      } else if (gesture.tapDrag === 'armed') {
        gesture.tapDrag = null;
      }
      gesture.maxPointers = Math.max(gesture.maxPointers, pointers.size);
      resetPairState(gesture);
      // 真实触屏在第一根手指移动前不会先发一个 pointermove 基线事件；
      // 第二指落下时就以当前两指位置建基线，避免把首次移动整段当成基线吞掉。
      initPairBaseline(gesture);
    }
  }

  function onPadMove(e) {
    const p = pointers.get(e.pointerId);
    if (!p) return;
    e.preventDefault();
    if (!padRect) readPadRect();
    const now = performance.now();
    const nowX = e.clientX, nowY = e.clientY;
    if (pointers.size === 1) {
      const dx = nowX - p.lastX, dy = nowY - p.lastY;
      p.x = p.lastX = nowX; p.y = p.lastY = nowY;
      // 双指手势抬起一根手指后，剩余手指不再移动光标（避免收尾滑一下）。
      if (gesture && gesture.suppressSingle) {
        if (Math.hypot(nowX - gesture.startX, nowY - gesture.startY) > TAP_MOVE_PX) gesture.moved = true;
        return;
      }
      if (gesture && gesture.tapDrag === 'armed') {
        const dist = Math.hypot(nowX - gesture.startX, nowY - gesture.startY);
        if (dist < TAP_DRAG_START_PX) return; // wait before issuing down/moves so drag starts at the tap point
        if (startTapDrag()) {
          const w = padRect.width || 320, h = padRect.height || 320;
          const scaleX = (state.screen.width / w) * padSens;
          const scaleY = (state.screen.height / h) * padSens;
          queueMove((nowX - gesture.startX) * scaleX, (nowY - gesture.startY) * scaleY);
        }
        return;
      }
      if (gesture) {
        const dist = Math.hypot(nowX - gesture.startX, nowY - gesture.startY);
        if (dist > TAP_MOVE_PX) gesture.moved = true;
      }
      if (dx || dy) {
        const w = padRect.width || 320, h = padRect.height || 320;
        const scaleX = (state.screen.width / w) * padSens;
        const scaleY = (state.screen.height / h) * padSens;
        const gain = padAccelGain(gesture, dx, dy, now);
        queueMove(dx * scaleX * gain, dy * scaleY * gain);
      }
    } else if (pointers.size >= 2) {
      p.x = nowX; p.y = nowY; p.lastX = nowX; p.lastY = nowY;
      if (!gesture) return;
      if (pointers.size !== 2) {
        // 三指及以上不触发滚轮/缩放，避免手掌/第三指误触。
        resetPairState(gesture);
        return;
      }
      let sumX = 0, sumY = 0, n = 0;
      const pts = [];
      for (const q of pointers.values()) {
        sumX += q.x; sumY += q.y; n += 1; pts.push(q);
      }
      const avg = { x: sumX / n, y: sumY / n };
      const dist = pts.length >= 2 ? Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y) : 0;
      if (!gesture.scrollMode) {
        if (!gesture.scrollStartAvg) {
          gesture.scrollStartAvg = avg;
          gesture.pairAvg = avg;
          gesture.pinchStartDist = dist;
          gesture.pinchPrevDist = dist;
          return;
        }
        const avgDist = Math.hypot(avg.x - gesture.scrollStartAvg.x, avg.y - gesture.scrollStartAvg.y);
        const pinchChangedPx = Math.abs(dist - gesture.pinchStartDist);
        const pinchRatio = gesture.pinchStartDist > 0 ? dist / gesture.pinchStartDist : 1;
        const wantsScroll = avgDist >= SCROLL_DEADZONE;
        const wantsPinch = pinchChangedPx >= PINCH_DEADZONE_PX
          && Math.abs(pinchRatio - 1) >= PINCH_DEADZONE_RATIO;
        // 单手拇指锚定、另一指张开时，平均位移也可能越过滚动死区；
        // 捏合变化明显大于整体平移时优先判为捏合，避免错误锁进滚动。
        if (wantsPinch && (!wantsScroll || pinchChangedPx > avgDist * 1.2)) {
          gesture.scrollMode = 'pinch';
          gesture.moved = true;
          gesture.pinchPrevDist = dist;
          gesture.pinchAccum = 0;
          startPinch();
          return;
        }
        if (wantsScroll) {
          // 超过启动死区才进入滚轮，并从当前点重新累计，避免刚越线就跳一格。
          gesture.scrollMode = 'scroll';
          gesture.scrollArmed = true;
          gesture.moved = true;
          const adx = Math.abs(avg.x - gesture.scrollStartAvg.x);
          const ady = Math.abs(avg.y - gesture.scrollStartAvg.y);
          if (adx > ady * SCROLL_AXIS_LOCK_RATIO) gesture.scrollAxis = 'x';
          else if (ady > adx * SCROLL_AXIS_LOCK_RATIO) gesture.scrollAxis = 'y';
          gesture.pairAvg = avg;
          gesture.scrollSamples = [{ t: now, x: avg.x, y: avg.y }];
          return;
        }
        if (avgDist > TAP_MOVE_PX || pinchChangedPx > TAP_MOVE_PX) gesture.moved = true;
        gesture.pairAvg = avg;
        return;
      }
      if (gesture.scrollMode === 'pinch') {
        if (dist > 0 && gesture.pinchPrevDist > 0) {
          gesture.pinchAccum += Math.log(dist / gesture.pinchPrevDist) / PINCH_LOG_STEP;
          gesture.pinchPrevDist = dist;
          const steps = Math.trunc(gesture.pinchAccum);
          if (steps) {
            gesture.pinchAccum -= steps;
            fire('mouse.scroll', { dy: steps });
          }
        }
        gesture.pairAvg = avg;
        return;
      }
      if (gesture.pairAvg) {
        let ddx = avg.x - gesture.pairAvg.x, ddy = avg.y - gesture.pairAvg.y;
        if (gesture.scrollAxis === 'x') ddy = 0;
        else if (gesture.scrollAxis === 'y') ddx = 0;
        gesture.scrollSamples.push({ t: now, x: avg.x, y: avg.y });
        while (gesture.scrollSamples.length > 1 && now - gesture.scrollSamples[0].t > 120) {
          gesture.scrollSamples.shift();
        }
        if (gesture.scrollSamples.length > 48) gesture.scrollSamples.shift();
        gesture.scrollAccX += ddx; gesture.scrollAccY += ddy;
        const sx = Math.trunc(gesture.scrollAccX / SCROLL_STEP);
        const sy = Math.trunc(gesture.scrollAccY / SCROLL_STEP);
        if (sx || sy) {
          gesture.scrollAccX -= sx * SCROLL_STEP; gesture.scrollAccY -= sy * SCROLL_STEP;
          gesture.moved = true;
          fire('mouse.scroll', { dx: sx, dy: sy });
        }
      }
      gesture.pairAvg = avg;
    }
  }

  function onPadUp(e) {
    if (!pointers.has(e.pointerId)) return;
    e.preventDefault();
    const isCancel = e.type === 'pointercancel' || e.type === 'lostpointercapture';
    const up = pointers.get(e.pointerId);
    pointers.delete(e.pointerId);
    try { pad.releasePointerCapture(e.pointerId); } catch {}
    if (pointers.size === 1) {
      // One of two fingers lifted: reset remaining pointer anchor; a tap can
      // still complete only if nothing moved, otherwise gesture.moved is set.
      const rem = pointers.values().next().value;
      rem.lastX = rem.x; rem.lastY = rem.y;
      if (gesture) {
        // 重新以剩余手指为单指起点，避免两根手指的间距被误当成位移。
        gesture.startX = rem.x;
        gesture.startY = rem.y;
        // 只有正常抬手才保留滚动惯性快照；pointercancel/lostpointercapture
        // 说明手势已被系统打断（或捕获丢失），不能再补发惯性或误判右键。
        const keepInertia = !isCancel && gesture.scrollMode === 'scroll'
          ? {
            scrollMode: 'scroll', scrollArmed: true, scrollAxis: gesture.scrollAxis,
            scrollSamples: gesture.scrollSamples.slice(), t0: gesture.t0,
          }
          : null;
        gesture.suppressSingle = true;
        resetPairState(gesture);
        gesture.inertia = keepInertia;
        if (isCancel) gesture.moved = true;
      }
    } else if (pointers.size === 2 && gesture) {
      // 3 -> 2 fingers: rebaseline the remaining pair so it cannot inherit an old scroll vector.
      resetPairState(gesture);
      initPairBaseline(gesture);
    }
    if (pointers.size === 0) {
      pad.classList.remove('active');
      clearTapDragHoldTimer();
      stopPinch();
      const g = gesture;
      gesture = null;
      if (state.tapDragging) {
        endTapDrag(!isCancel);
        return;
      }
      if (isCancel || !g) return;
      if (g.scrollMode === 'scroll') startScrollInertia(g);
      else if (g.inertia) startScrollInertia(g.inertia);
      if (g.tapDrag === 'armed') {
        // Second tap released without moving or holding long enough: native double-click.
        if (state.dragLocked || state.dragPending) return;
        buzz(10);
        req('mouse.click', { button: 'left', count: 2 }).catch((err) => toast(err.message, true));
        return;
      }
      const dur = performance.now() - g.t0;
      if (!g.moved && dur < TAP_MAX_MS) {
        if (state.dragLocked && g.maxPointers === 1) {
          // While drag-lock is active a single tap releases the held left button.
          buzz(12);
          toggleDrag();
        } else if (g.maxPointers === 2) {
          buzz(8);
          req('mouse.click', { button: 'right' }).catch((err) => toast(err.message, true));
        } else if (g.maxPointers === 1 && !state.dragPending) {
          cancelPendingTap();
          const upX = typeof e.clientX === 'number' ? e.clientX : up.x;
          const upY = typeof e.clientY === 'number' ? e.clientY : up.y;
          pendingTap = {
            x: upX, y: upY, tUp: performance.now(),
            timer: setTimeout(flushPendingTap, TAP_DRAG_WINDOW_MS),
          };
        }
      }
    }
  }

  pad.addEventListener('pointerdown', onPadDown);
  pad.addEventListener('pointermove', onPadMove);
  pad.addEventListener('pointerup', onPadUp);
  pad.addEventListener('pointercancel', onPadUp);
  pad.addEventListener('lostpointercapture', onPadUp);
  pad.addEventListener('contextmenu', (e) => e.preventDefault());

  function cancelPadGesture() {
    cancelPendingTap();
    endTapDrag(false);
    clearTapDragHoldTimer();
    stopScrollInertia();
    stopPinch();
    pointers.clear();
    gesture = null;
    pendingMoveX = 0; pendingMoveY = 0;
    pad.classList.remove('active');
  }
  const repeatStops = new Set();
  function stopAllRepeats() {
    for (const stop of Array.from(repeatStops)) {
      try { stop(); } catch {}
    }
  }
  function releaseHeldButtons() {
    cancelPendingTap();
    endTapDrag(false);
    stopAllRepeats();
    resetKeyboardMods();
    if (state.dragLocked || state.dragPending) {
      state.dragPending = false;
      fire('mouse.up', { button: 'left' });
      resetDragUI();
    }
  }
  window.addEventListener('blur', () => { cancelPadGesture(); releaseHeldButtons(); });
  window.addEventListener('pagehide', () => { cancelPadGesture(); releaseHeldButtons(); });
  window.addEventListener('pointerup', stopAllRepeats, true);
  window.addEventListener('pointercancel', stopAllRepeats, true);
  if (typeof document !== 'undefined' && document.addEventListener) {
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) { cancelPadGesture(); releaseHeldButtons(); }
    });
  }

  $('padSensitivity').addEventListener('input', (e) => {
    padSens = Number(e.target.value) / 100;
    $('padSensVal').textContent = padSens.toFixed(1) + '×';
  });

  function resetDragUI() {
    if (state.dragLocked) {
      state.dragLocked = false;
      const btn = $('btn-drag');
      btn.classList.remove('drag-on');
      btn.textContent = '拖动锁定：关';
    }
    syncPadDragClasses();
  }

  async function toggleDrag() {
    cancelPendingTap();
    stopScrollInertia();
    if (state.tapDragging) endTapDrag(false);
    const btn = $('btn-drag');
    if (!state.dragLocked) {
      if (state.dragPending) return;
      state.dragPending = true;
      try {
        await req('mouse.down', { button: 'left' });
        if (!state.dragPending || !state.authed) {
          fire('mouse.up', { button: 'left' });
          resetDragUI();
          return;
        }
        state.dragPending = false;
        state.dragLocked = true;
        syncPadDragClasses();
        btn.classList.add('drag-on');
        btn.textContent = '拖动锁定：开';
        toast('拖动已锁定（左键按住）');
      } catch (err) {
        state.dragPending = false;
        toast(err.message, true);
      }
    } else {
      state.dragPending = false;
      try { await req('mouse.up', { button: 'left' }); } catch {}
      resetDragUI();
      toast('拖动已解锁');
    }
  }

  function clickButton(button) {
    cancelPendingTap();
    stopScrollInertia();
    if (state.tapDragging) endTapDrag(false);
    req('mouse.click', { button }).catch((err) => toast(err.message, true));
    buzz(8);
  }
  $('btn-left').addEventListener('click', () => clickButton('left'));
  $('btn-middle').addEventListener('click', () => clickButton('middle'));
  $('btn-right').addEventListener('click', () => clickButton('right'));
  $('btn-drag').addEventListener('click', toggleDrag);

  function bindRepeat(button, fn, initialDelay = 0) {
    let timer = null, holdTimer = null, maxTimer = null, activePointer = null;
    const stop = () => {
      clearInterval(timer); clearTimeout(holdTimer); clearTimeout(maxTimer);
      timer = holdTimer = maxTimer = null;
      button.classList.remove('pressed');
      if (activePointer !== null) {
        const id = activePointer;
        activePointer = null;
        try { button.releasePointerCapture(id); } catch {}
      }
      repeatStops.delete(stop);
    };
    button.addEventListener('pointerdown', (e) => {
      e.preventDefault();
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      stopScrollInertia();
      stop();
      repeatStops.add(stop);
      activePointer = e.pointerId;
      try { button.setPointerCapture(e.pointerId); } catch {}
      button.classList.add('pressed');
      // Hard safety cap: even if the browser never delivers pointerup/cancel,
      // the wheel must never keep scrolling forever.
      maxTimer = setTimeout(stop, 15000);
      const tick = () => { fn(); };
      tick();
      if (initialDelay > 0) holdTimer = setTimeout(() => { holdTimer = null; timer = setInterval(tick, 85); }, initialDelay);
      else timer = setInterval(tick, 85);
    });
    ['pointerup', 'pointercancel', 'pointerleave', 'lostpointercapture', 'contextmenu'].forEach((ev) => {
      button.addEventListener(ev, stop);
    });
    button.addEventListener('click', (e) => e.preventDefault());
  }
  bindRepeat($('btn-wheel-up'), () => { req('mouse.scroll', { dy: 1 }).catch(() => {}); }, 320);
  bindRepeat($('btn-wheel-down'), () => { req('mouse.scroll', { dy: -1 }).catch(() => {}); }, 320);

  // ---------------- Google Pinyin style keyboard ----------------
  const modStrip = $('modStrip');
  const keyboardEl = $('keyboard');
  let symLayer = false;
  let shiftOn = false;
  const stickyMods = new Set(); // ctrl / alt / cmd / shift

  // 参考 Termux extra-keys 键盘：紧凑功能键条直接贴在主键盘上方，
  // 行高 38px 与普通软键盘一致；左侧按全键盘左缘排列
  // Esc / Tab / Shift / Ctrl Win Alt，右侧导航六键位于凸字形方向键上方。
  const MOD_KEYS = [
    { token: 'esc', label: 'Esc', key: 'esc', area: 'esc' },
    { token: 'tab', label: 'Tab', key: 'tab', area: 'tab' },
    { token: 'shift', label: 'Shift', mod: 'shift', area: 'shift' },
    { token: 'ctrl', label: 'Ctrl', mod: 'ctrl', area: 'ctrl' },
    { token: 'cmd', label: 'Win', mod: 'cmd', area: 'win' },
    { token: 'alt', label: 'Alt', mod: 'alt', area: 'alt' },
    { token: 'insert', label: 'Ins', key: 'insert', area: 'ins' },
    { token: 'home', label: 'Home', key: 'home', area: 'home' },
    { token: 'page_up', label: 'PgUp', key: 'page_up', area: 'pgup' },
    { token: 'delete', label: 'Del', key: 'delete', area: 'del' },
    { token: 'end', label: 'End', key: 'end', area: 'end' },
    { token: 'page_down', label: 'PgDn', key: 'page_down', area: 'pgdn' },
    { token: 'up', label: '↑', key: 'up', area: 'up' },
    { token: 'left', label: '←', key: 'left', area: 'left' },
    { token: 'down', label: '↓', key: 'down', area: 'down' },
    { token: 'right', label: '→', key: 'right', area: 'right' },
  ];

  const LAYOUT_MAIN = [
    ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'],
    ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'],
    ['@shift', 'z', 'x', 'c', 'v', 'b', 'n', 'm', '@bksp'],
    ['@sym', '，', '@space', '。', '@enter'],
  ];
  // Google 拼音/Gboard 符号页式排布：数字行，第二行以 @ 开头（普通符号键样式），
  // 不把字面量 @ 误当成 @sym/@bksp 这类内部特殊 token。
  const LAYOUT_SYM = [
    ['1', '2', '3', '4', '5', '6', '7', '8', '9', '0'],
    ['@', '#', '$', '_', '&', '-', '+', '(', ')', '/'],
    ['*', '"', "'", ':', ';', '!', '?', ',', '.', '@bksp'],
    ['@sym', '，', '@space', '。', '@enter'],
  ];

  function renderModStrip() {
    modStrip.textContent = '';
    for (const item of MOD_KEYS) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = item.label;
      if (item.area) b.style.gridArea = item.area;
      if (item.mod) {
        b.classList.toggle('on', stickyMods.has(item.mod));
        b.addEventListener('click', () => {
          if (stickyMods.has(item.mod)) stickyMods.delete(item.mod);
          else stickyMods.add(item.mod);
          renderModStrip();
        });
      } else {
        b.addEventListener('click', () => sendKeyToken(item.key));
      }
      modStrip.appendChild(b);
    }
  }

  function clearStickyMods() {
    if (!stickyMods.size) return;
    stickyMods.clear();
    renderModStrip();
  }

  function resetKeyboardMods() {
    clearStickyMods();
    if (shiftOn) {
      shiftOn = false;
      renderKeyboard();
    }
  }

  async function pasteChar(ch) {
    try { await req('keyboard.paste', { text: ch }, { timeout: 5000 }); }
    catch (err) { toast(err.message, true); }
  }

  function sendKeyToken(key) {
    if (stickyMods.size) {
      const keys = [...stickyMods, key];
      stickyMods.clear(); renderModStrip();
      req('keyboard.chord', { keys, hold_ms: 35 }).catch((err) => toast(err.message, true));
      return;
    }
    req('keyboard.key', { key }).catch((err) => toast(err.message, true));
  }

  function tapChar(ch) {
    // 符号/标点全部走剪贴板粘贴：Windows 中文输入法/不同键盘布局下，
    // Unicode 符号的 key 注入经常丢字符，粘贴能稳定输入任意符号。
    if (!/^[a-zA-Z0-9]$/.test(ch)) { resetKeyboardMods(); pasteChar(ch); return; }
    if (stickyMods.size) {
      const keys = [...stickyMods, ch];
      stickyMods.clear(); renderModStrip();
      req('keyboard.chord', { keys, hold_ms: 35 }).catch((err) => toast(err.message, true));
      return;
    }
    if (shiftOn && /^[a-z]$/.test(ch)) {
      shiftOn = false;
      renderKeyboard();
      req('keyboard.chord', { keys: ['shift', ch], hold_ms: 25 }).catch((err) => toast(err.message, true));
      return;
    }
    if (shiftOn && /^[0-9]$/.test(ch) === false && ch.length === 1 && /[a-z]/i.test(ch)) shiftOn = false;
    sendKeyToken(ch);
    if (shiftOn) { shiftOn = false; renderKeyboard(); }
  }

  function onKeyToken(token) {
    if (token === '@shift') { shiftOn = !shiftOn; renderKeyboard(); return; }
    if (token === '@sym') { symLayer = !symLayer; renderKeyboard(); return; }
    if (token === '@bksp') { sendKeyToken('backspace'); return; }
    if (token === '@enter') { sendKeyToken('enter'); return; }
    if (token === '@space') { sendKeyToken('space'); return; }
    tapChar(token);
  }

  function keyLabel(token, isShift) {
    if (token === '@shift') return '⇧';
    if (token === '@bksp') return '⌫';
    if (token === '@sym') return symLayer ? 'ABC' : '?123';
    if (token === '@space') return '空格';
    if (token === '@enter') return '回车';
    if (isShift && /^[a-z]$/.test(token)) return token.toUpperCase();
    return token;
  }

  function keyClass(token) {
    if (token === '@shift' || token === '@enter') return 'key wide';
    if (token === '@bksp' || token === '@sym') return 'key fn';
    if (token === '@space') return 'key space';
    if (token === '，' || token === '。') return 'key comma';
    return 'key';
  }

  function renderKeyboard() {
    keyboardEl.textContent = '';
    const rows = symLayer ? LAYOUT_SYM : LAYOUT_MAIN;
    rows.forEach((row, idx) => {
      const rowEl = document.createElement('div');
      rowEl.className = `kbd-row ${symLayer ? 'sym' : 'main'}-row-${idx}`;
      if (!symLayer && idx === 1) {
        const spacer = document.createElement('div');
        spacer.className = 'kbd-spacer';
        rowEl.appendChild(spacer);
      }
      row.forEach((token) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = keyClass(token);
        b.textContent = keyLabel(token, shiftOn);
        if (token === '@shift' && shiftOn) b.classList.add('shift-on');
        b.addEventListener('click', () => onKeyToken(token));
        rowEl.appendChild(b);
      });
      keyboardEl.appendChild(rowEl);
    });
  }

  // ---------------- text tab ----------------
  const textInput = $('textInput');
  const textStatus = $('textStatus');
  const textHistoryEl = $('textHistory');
  const TEXT_HISTORY_MAX = 30;
  let textHistory = [];
  function setTextStatus(s) { textStatus.textContent = s; }
  function textHistoryKey() { return `kuuki_text_history_v1:${state.room || 'default'}`; }
  function loadTextHistory() {
    try {
      const raw = localStorage.getItem(textHistoryKey());
      const arr = JSON.parse(raw || '[]');
      textHistory = Array.isArray(arr)
        ? arr.filter((it) => it && typeof it.text === 'string').slice(0, TEXT_HISTORY_MAX)
        : [];
    } catch { textHistory = []; }
  }
  function saveTextHistory() {
    try { localStorage.setItem(textHistoryKey(), JSON.stringify(textHistory)); } catch {}
  }
  function renderTextHistory() {
    if (!textHistoryEl) return;
    textHistoryEl.textContent = '';
    if (!textHistory.length) {
      const empty = document.createElement('div');
      empty.className = 'text-history-empty';
      empty.textContent = '暂无历史记录';
      textHistoryEl.appendChild(empty);
      return;
    }
    textHistory.forEach((item) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'text-history-item';
      const d = new Date(item.ts || Date.now());
      const hh = String(d.getHours()).padStart(2, '0');
      const mm = String(d.getMinutes()).padStart(2, '0');
      b.textContent = `${hh}:${mm}  ${item.text}`;
      b.addEventListener('click', () => {
        textInput.value = item.text;
        setTextStatus('已载入历史记录');
        try { textInput.focus({ preventScroll: true }); } catch { textInput.focus(); }
      });
      textHistoryEl.appendChild(b);
    });
  }
  function addTextHistory(text) {
    const value = String(text || '');
    if (!value.trim()) return;
    textHistory = [{ text: value, ts: Date.now() }, ...textHistory.filter((it) => it.text !== value)]
      .slice(0, TEXT_HISTORY_MAX);
    saveTextHistory();
    renderTextHistory();
  }

  $('btn-send-text').addEventListener('click', async () => {
    const text = textInput.value;
    if (!text) { toast('文本框是空的'); return; }
    const btn = $('btn-send-text');
    btn.disabled = true;
    setTextStatus('正在发送…');
    try {
      const res = await req('keyboard.paste', { text }, { timeout: 12000, deadline_ms: 10000 });
      addTextHistory(text);
      setTextStatus(`已粘贴 ${res.pasted} 个字符到电脑`);
      textInput.value = '';
      toast('已发送到电脑');
    } catch (err) {
      setTextStatus('发送失败：' + err.message);
      toast(err.message, true);
    } finally { btn.disabled = false; }
  });

  $('btn-set-clipboard').addEventListener('click', async () => {
    const text = textInput.value;
    if (!text) { toast('文本框是空的'); return; }
    try {
      const res = await req('clipboard.set_text', { text });
      setTextStatus(`已设为电脑剪贴板（${res.chars} 字符）`);
    } catch (err) { setTextStatus('失败：' + err.message); toast(err.message, true); }
  });

  $('btn-read-clipboard').addEventListener('click', async () => {
    try {
      const res = await req('clipboard.get_text');
      textInput.value = res.text || '';
      setTextStatus(`已读取电脑剪贴板（${res.chars} 字符）`);
    } catch (err) { setTextStatus('失败：' + err.message); toast(err.message, true); }
  });

  $('btn-clear-text').addEventListener('click', () => {
    textInput.value = '';
    setTextStatus('');
    textInput.focus();
  });

  $('btn-text-enter').addEventListener('click', () => {
    req('keyboard.key', { key: 'enter' })
      .then(() => setTextStatus('已发送回车'))
      .catch((err) => { setTextStatus('失败：' + err.message); toast(err.message, true); });
  });

  $('btn-clear-text-history').addEventListener('click', () => {
    textHistory = [];
    saveTextHistory();
    renderTextHistory();
    textInput.focus();
  });

  // ---------------- optional air mouse: Mahony attitude (ported from attitude.py/app.py) ----------------
  const vec3 = (x, y, z) => ({ x, y, z });
  function norm3(v) {
    const l = Math.hypot(v.x, v.y, v.z) || 1;
    return { x: v.x / l, y: v.y / l, z: v.z / l };
  }
  function qMul(a, b) {
    return {
      w: a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z,
      x: a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
      y: a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x,
      z: a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w,
    };
  }
  function qConj(q) { return { x: -q.x, y: -q.y, z: -q.z, w: q.w }; }
  function qNorm(q) {
    const l = Math.sqrt(q.x * q.x + q.y * q.y + q.z * q.z + q.w * q.w) || 1;
    return { x: q.x / l, y: q.y / l, z: q.z / l, w: q.w / l };
  }
  function qRotate(q, v) {
    const r = qMul(qMul(q, { x: v.x, y: v.y, z: v.z, w: 0 }), qConj(q));
    return { x: r.x, y: r.y, z: r.z };
  }
  function matFromQuat(q) {
    const x = q.x, y = q.y, z = q.z, w = q.w;
    const x2 = x + x, y2 = y + y, z2 = z + z;
    const xx = x * x2, xy = x * y2, xz = x * z2;
    const yy = y * y2, yz = y * z2, zz = z * z2;
    const wx = w * x2, wy = w * y2, wz = w * z2;
    return [
      1 - (yy + zz), xy - wz, xz + wy,
      xy + wz, 1 - (xx + zz), yz - wx,
      xz - wy, yz + wx, 1 - (xx + yy),
    ];
  }
  function quatFromMat(m) {
    const t = m[0] + m[4] + m[8];
    let q;
    if (t > 0) {
      const s = Math.sqrt(t + 1) * 2;
      q = { w: 0.25 * s, x: (m[7] - m[5]) / s, y: (m[2] - m[6]) / s, z: (m[3] - m[1]) / s };
    } else if (m[0] > m[4] && m[0] > m[8]) {
      const s = Math.sqrt(1 + m[0] - m[4] - m[8]) * 2;
      q = { w: (m[7] - m[5]) / s, x: 0.25 * s, y: (m[1] + m[3]) / s, z: (m[2] + m[6]) / s };
    } else if (m[4] > m[8]) {
      const s = Math.sqrt(1 + m[4] - m[0] - m[8]) * 2;
      q = { w: (m[2] - m[6]) / s, x: (m[1] + m[3]) / s, y: 0.25 * s, z: (m[5] + m[7]) / s };
    } else {
      const s = Math.sqrt(1 + m[8] - m[0] - m[4]) * 2;
      q = { w: (m[3] - m[1]) / s, x: (m[2] + m[6]) / s, y: (m[5] + m[7]) / s, z: 0.25 * s };
    }
    return qNorm(q);
  }
  function w3cMatrix(alphaDeg, betaDeg, gammaDeg) {
    const ca = Math.cos(alphaDeg * DEG), sa = Math.sin(alphaDeg * DEG);
    const cb = Math.cos(betaDeg * DEG), sb = Math.sin(betaDeg * DEG);
    const cg = Math.cos(gammaDeg * DEG), sg = Math.sin(gammaDeg * DEG);
    return [
      ca * cg - sa * sb * sg, -sa * cb, ca * sg + sa * sb * cg,
      sa * cg + ca * sb * sg, ca * cb, sa * sg - ca * sb * cg,
      -cb * sg, sb, cb * cg,
    ];
  }
  function quatFromDeviceEuler(a, b, g) { return quatFromMat(w3cMatrix(a, b, g)); }
  function eulerFromQuat(q) {
    const m = matFromQuat(q);
    const beta = Math.asin(clamp(m[7], -1, 1)) / DEG;
    let alpha = Math.atan2(-m[1], m[4]) / DEG; alpha = ((alpha % 360) + 360) % 360;
    let gamma = Math.atan2(-m[6], m[8]) / DEG; gamma = ((gamma % 360) + 540) % 360 - 180;
    return { alpha, beta, gamma };
  }
  function shortestArc(f, t) {
    f = norm3(f); t = norm3(t);
    const d = f.x * t.x + f.y * t.y + f.z * t.z;
    if (d > 1 - 1e-10) return { x: 0, y: 0, z: 0, w: 1 };
    if (d < -1 + 1e-10) {
      const ax = Math.abs(f.x) < 0.9 ? { x: 1, y: 0, z: 0 } : { x: 0, y: 1, z: 0 };
      const c = norm3({ x: f.y * ax.z - f.z * ax.y, y: f.z * ax.x - f.x * ax.z, z: f.x * ax.y - f.y * ax.x });
      return { x: c.x, y: c.y, z: c.z, w: 0 };
    }
    const s = Math.sqrt((1 + d) * 2);
    const v = {
      x: (f.y * t.z - f.z * t.y) / s,
      y: (f.z * t.x - f.x * t.z) / s,
      z: (f.x * t.y - f.y * t.x) / s,
    };
    return qNorm({ x: v.x, y: v.y, z: v.z, w: s / 2 });
  }
  function quatFromAccel(accel) {
    const n = Math.hypot(accel.x, accel.y, accel.z);
    if (n < 0.1) return { x: 0, y: 0, z: 0, w: 1 };
    // W3C: accelerationIncludingGravity points toward world "up" in the device
    // frame (at rest, screen up -> +Z). Using -accel here initialized Mahony
    // upside-down (gamma=180), which inverted up/down and caused drift.
    const u = { x: accel.x / n, y: accel.y / n, z: accel.z / n };
    const e = eulerFromQuat(shortestArc(u, { x: 0, y: 0, z: 1 }));
    return quatFromDeviceEuler(0, e.beta, e.gamma);
  }
  class Mahony {
    constructor(kp = 0.5, ki = 0.1) {
      this.kp = kp; this.ki = ki;
      this.q = { x: 0, y: 0, z: 0, w: 1 };
      this.eInt = { x: 0, y: 0, z: 0 };
    }
    setOrientation(q) { this.q = qNorm(q); this.eInt = { x: 0, y: 0, z: 0 }; }
    update(dt, gyro, accel) {
      let ax = accel.x, ay = accel.y, az = accel.z;
      const an = Math.hypot(ax, ay, az);
      if (an > 0.1) { ax /= an; ay /= an; az /= an; } else { ax = ay = az = 0; }
      const x = this.q.x, y = this.q.y, z = this.q.z, w = this.q.w;
      const vx = 2 * (x * z - w * y);
      const vy = 2 * (w * x + y * z);
      const vz = w * w - x * x - y * y + z * z;
      const ex = ay * vz - az * vy;
      const ey = az * vx - ax * vz;
      const ez = ax * vy - ay * vx;
      this.eInt.x += ex * this.ki * dt;
      this.eInt.y += ey * this.ki * dt;
      this.eInt.z += ez * this.ki * dt;
      const gx = gyro.x + this.kp * ex + this.eInt.x;
      const gy = gyro.y + this.kp * ey + this.eInt.y;
      const gz = gyro.z + this.kp * ez + this.eInt.z;
      const dq = {
        x: 0.5 * dt * (w * gx + y * gz - z * gy),
        y: 0.5 * dt * (w * gy - x * gz + z * gx),
        z: 0.5 * dt * (w * gz + x * gy - y * gx),
        w: 0.5 * dt * (-x * gx - y * gy - z * gz),
      };
      this.q = qNorm({ x: x + dq.x, y: y + dq.y, z: z + dq.z, w: w + dq.w });
    }
  }

  const AIR = {
    enabled: false, mah: new Mahony(0.5, 0.1), inited: false,
    lastTs: 0, gyroLive: false, stillSince: null,
    lastAz: null, lastEl: null, refAz: null, refEl: null,
    pos: { x: 0, y: 0 }, lastSend: 0, sens: 1.0,
    lastReadout: 0, motionHandler: null,
    orientationHandler: null, absoluteOrientationHandler: null,
    deviceQ: null, deviceQAbs: false,
  };
  const AIR_JUMP_GUARD = 90, AIR_DEADZONE = 0.05, AIR_STILL_GYRO = 0.05, AIR_STILL_TIME = 0.10, AIR_GYRO_LIVE = 0.02;

  function airAngles(q = (AIR.deviceQ || AIR.mah.q)) {
    const v = norm3(qRotate(q, { x: 0, y: 1, z: 0 }));
    const el = Math.asin(clamp(v.z, -1, 1)) / DEG;
    const az = Math.atan2(v.x, v.y) / DEG;
    return [az, el];
  }
  function wrapDeg(a) { return ((a % 360) + 540) % 360 - 180; }
  function renderAirReadout(accel, az, el, gyro) {
    const now = performance.now();
    if (now - AIR.lastReadout < 90) return;
    AIR.lastReadout = now;
    const src = AIR.deviceQ
      ? (AIR.deviceQAbs ? 'deviceorientation(abs)' : 'deviceorientation')
      : 'mahony';
    $('airReadout').textContent =
      `accel: (${accel.x.toFixed(2)}, ${accel.y.toFixed(2)}, ${accel.z.toFixed(2)}) m/s²\n` +
      `az: ${az.toFixed(1)}°  el: ${el.toFixed(1)}°  src: ${src}\n` +
      `gyro: (${gyro.x.toFixed(2)}, ${gyro.y.toFixed(2)}, ${gyro.z.toFixed(2)}) rad/s`;
  }

  // beatrift / sword 姿态来源：deviceorientation 的系统融合四元数直接作为姿态，
  // 偏航全程锚定，不靠陀螺积分；没有 orientation 事件时才回退到 Mahony。
  function onDeviceOrientation(e, fromAbsoluteEvent = false) {
    if (!AIR.enabled || !e) return;
    const a = e.alpha, b = e.beta, g = e.gamma;
    if (a == null || b == null || g == null) return;
    const isAbs = fromAbsoluteEvent || e.absolute === true;
    if (fromAbsoluteEvent && e.absolute !== true) return;
    if (AIR.deviceQAbs && !isAbs) return; // 已有绝对姿态后，不让相对姿态覆盖
    const q = quatFromDeviceEuler(a, b, g);
    const first = !AIR.deviceQ;
    if (first && AIR.inited) {
      // 从 Mahony 切到系统姿态时保持当前光标相对位置不跳变
      const [oldAz, oldEl] = airAngles(AIR.mah.q);
      const [newAz, newEl] = airAngles(q);
      if (AIR.refAz != null) {
        const dAz = wrapDeg(oldAz - AIR.refAz);
        const dEl = oldEl - AIR.refEl;
        AIR.refAz = wrapDeg(newAz - dAz);
        AIR.refEl = newEl - dEl;
      } else {
        AIR.refAz = newAz; AIR.refEl = newEl;
      }
      AIR.lastAz = newAz; AIR.lastEl = newEl;
    }
    AIR.deviceQ = q;
    AIR.deviceQAbs = isAbs;
    AIR.mah.setOrientation(q);
  }
  function onDeviceMotion(e) {
    if (!AIR.enabled) return;
    const g = e.accelerationIncludingGravity;
    if (!g || (g.x == null && g.y == null && g.z == null)) return;
    const accel = { x: g.x || 0, y: g.y || 0, z: g.z || 0 };
    const r = e.rotationRate || {};
    const gyro = { x: (r.alpha || 0) * DEG, y: (r.beta || 0) * DEG, z: (r.gamma || 0) * DEG };
    const now = performance.now() / 1000;
    let dt = AIR.lastTs ? now - AIR.lastTs : 1 / 60;
    dt = clamp(dt, 1e-4, 0.1);
    AIR.lastTs = now;
    const mag = Math.hypot(gyro.x, gyro.y, gyro.z);
    if (mag > AIR_GYRO_LIVE) AIR.gyroLive = true;

    if (!AIR.inited) {
      AIR.mah.setOrientation(AIR.deviceQ || quatFromAccel(accel));
      AIR.inited = true;
      const [az, el] = airAngles();
      AIR.lastAz = az; AIR.lastEl = el;
      if (AIR.refAz == null) { AIR.refAz = az; AIR.refEl = el; }
      renderAirReadout(accel, az, el, gyro);
      return;
    }
    if (!AIR.deviceQ) AIR.mah.update(dt, gyro, accel);
    const [az, el] = airAngles();
    AIR.lastAz = az; AIR.lastEl = el;
    renderAirReadout(accel, az, el, gyro);

    // Still-freeze: hand steady -> no cursor drift, re-anchor baseline.
    if (AIR.gyroLive && mag < AIR_STILL_GYRO) {
      if (AIR.stillSince == null) AIR.stillSince = now;
      if (now - AIR.stillSince >= AIR_STILL_TIME) {
        AIR.refAz = az; AIR.refEl = el;
        return;
      }
    } else {
      AIR.stillSince = null;
    }

    if (AIR.refAz == null) { AIR.refAz = az; AIR.refEl = el; return; }
    let dAz = wrapDeg(az - AIR.refAz);
    let dEl = el - AIR.refEl;
    if (Math.abs(dAz) > AIR_JUMP_GUARD || Math.abs(dEl) > AIR_JUMP_GUARD) {
      AIR.refAz = az; AIR.refEl = el; return;
    }
    if (Math.abs(dAz) < AIR_DEADZONE) dAz = 0;
    if (Math.abs(dEl) < AIR_DEADZONE) dEl = 0;

    const w = state.screen.width || 1920, h = state.screen.height || 1080;
    const cx = w / 2, cy = h / 2;
    const gainX = (w / 90.0) * AIR.sens;
    const gainY = (h / 60.0) * AIR.sens;
    const tx = clamp(cx + dAz * gainX, 0, w - 1);
    const ty = clamp(cy - dEl * gainY, 0, h - 1);

    if (now - AIR.lastSend >= 0.025) {
      const dx = Math.round(tx - AIR.pos.x), dy = Math.round(ty - AIR.pos.y);
      if (dx || dy) {
        fire('mouse.move_rel', { dx, dy });
        AIR.pos.x += dx; AIR.pos.y += dy;
      }
      AIR.lastSend = now;
    }
  }

  async function requestMotionPermission() {
    if (!window.DeviceMotionEvent) return { ok: false, why: '此浏览器不支持 DeviceMotion 传感器' };
    const withTimeout = (p) => Promise.race([p, new Promise((r) => setTimeout(() => r('timeout'), 1500))]);
    try {
      // iOS 要求权限请求发生在用户手势的瞬态激活内：两个 requestPermission
      // 必须在同一个同步 tick 内一起发起，不能先 await 完一个再请求另一个。
      const asks = [];
      if (typeof window.DeviceMotionEvent.requestPermission === 'function') {
        asks.push(withTimeout(window.DeviceMotionEvent.requestPermission()).then((r) => ['运动传感器', r]));
      }
      if (window.DeviceOrientationEvent && typeof window.DeviceOrientationEvent.requestPermission === 'function') {
        asks.push(withTimeout(window.DeviceOrientationEvent.requestPermission()).then((r) => ['姿态传感器', r]));
      }
      let orientationGranted = true;
      for (const [label, r] of await Promise.all(asks)) {
        if (r === 'granted') continue;
        if (label === '姿态传感器') { orientationGranted = false; continue; }
        return { ok: false, why: `${label}权限被拒绝` };
      }
      return { ok: true, orientationGranted };
    } catch (err) {
      return { ok: false, why: '传感器权限请求失败: ' + (err && err.message || err) };
    }
  }

  async function startAir() {
    const perm = await requestMotionPermission();
    if (!perm.ok) {
      $('airToggle').checked = false;
      $('airStatus').textContent = perm.why;
      toast(perm.why, true);
      return;
    }
    try {
      const p = await req('mouse.position', {}, { timeout: 1500 });
      AIR.pos.x = p.x; AIR.pos.y = p.y;
    } catch { AIR.pos.x = state.screen.width / 2; AIR.pos.y = state.screen.height / 2; }
    AIR.enabled = true;
    AIR.inited = false;
    AIR.lastTs = 0;
    AIR.gyroLive = false;
    AIR.stillSince = null;
    AIR.lastAz = null; AIR.lastEl = null; AIR.refAz = null; AIR.refEl = null;
    AIR.lastSend = 0;
    AIR.mah = new Mahony(0.5, 0.1);
    AIR.deviceQ = null; AIR.deviceQAbs = false;
    AIR.motionHandler = (e) => onDeviceMotion(e);
    AIR.orientationHandler = (e) => onDeviceOrientation(e, false);
    AIR.absoluteOrientationHandler = (e) => onDeviceOrientation(e, true);
    window.addEventListener('devicemotion', AIR.motionHandler, true);
    window.addEventListener('deviceorientation', AIR.orientationHandler, true);
    window.addEventListener('deviceorientationabsolute', AIR.absoluteOrientationHandler, true);
    $('btn-air-calibrate').disabled = false;
    $('airStatus').textContent = perm.orientationGranted === false
      ? '已开启（姿态权限未授予，使用加速度计回退），等待传感器数据…'
      : '已开启，等待传感器数据…';
    if (!window.isSecureContext) {
      $('airStatus').textContent = '已开启，等待传感器数据…（非 HTTPS：部分浏览器可能禁传感器）';
    }
  }

  function stopAir() {
    AIR.enabled = false;
    if (AIR.motionHandler) {
      window.removeEventListener('devicemotion', AIR.motionHandler, true);
      AIR.motionHandler = null;
    }
    if (AIR.orientationHandler) {
      window.removeEventListener('deviceorientation', AIR.orientationHandler, true);
      AIR.orientationHandler = null;
    }
    if (AIR.absoluteOrientationHandler) {
      window.removeEventListener('deviceorientationabsolute', AIR.absoluteOrientationHandler, true);
      AIR.absoluteOrientationHandler = null;
    }
    AIR.inited = false;
    AIR.deviceQ = null; AIR.deviceQAbs = false;
    $('btn-air-calibrate').disabled = true;
    $('airStatus').textContent = '未开启';
    $('airReadout').textContent = 'accel: -\norient: -';
  }

  $('airToggle').addEventListener('change', async (e) => {
    if (e.target.checked) await startAir();
    else stopAir();
  });

  $('btn-air-calibrate').addEventListener('click', async () => {
    if (!AIR.enabled) return;
    if (AIR.lastAz == null) { toast('还没有收到传感器数据，稍等一下再校准'); return; }
    AIR.refAz = AIR.lastAz; AIR.refEl = AIR.lastEl;
    try {
      const p = await req('mouse.position', {}, { timeout: 1500 });
      AIR.pos.x = p.x; AIR.pos.y = p.y;
    } catch {}
    const cx = (state.screen.width || 1920) / 2, cy = (state.screen.height || 1080) / 2;
    const dx = Math.round(cx - AIR.pos.x), dy = Math.round(cy - AIR.pos.y);
    if (dx || dy) {
      fire('mouse.move_rel', { dx, dy });
      AIR.pos.x += dx; AIR.pos.y += dy;
    }
    $('airStatus').textContent = '已校准，基准已重设为当前指向';
    toast('空气鼠标已校准');
  });

  $('airSensitivity').addEventListener('input', (e) => {
    AIR.sens = Number(e.target.value) / 100;
    $('airSensitivityVal').textContent = AIR.sens.toFixed(1) + '×';
  });

  // ---------------- tabs / boot ----------------
  document.querySelectorAll('.tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      const name = tab.dataset.tab;
      document.querySelectorAll('.tab').forEach((t) => t.classList.toggle('active', t === tab));
      document.querySelectorAll('.view').forEach((v) => v.classList.toggle('active', v.id === 'view-' + name));
      if (name !== 'mouse') {
        cancelPadGesture();
      }
      if (name !== 'keys') {
        resetKeyboardMods();
      }
      if (name === 'text') {
        // 必须在点击事件里同步 focus，手机浏览器才会把它当作用户手势直接弹出键盘。
        try { textInput.focus({ preventScroll: true }); } catch { textInput.focus(); }
      } else {
        try { textInput.blur(); } catch {}
      }
    });
  });

  renderModStrip();
  renderKeyboard();

  const pairing = parsePairing();
  state.room = pairing.room;
  authToken = pairing.token;
  loadTextHistory();
  renderTextHistory();
  if (location.hash) {
    if (pairing.room) storePairing(pairing);
    try {
      const cleanPath = (location.pathname || '/') + (location.search || '');
      history.replaceState(null, '', cleanPath);
    } catch {}
  }
  readPadRect();
  if (WS_MODE) {
    setStatus('正在连接本机 WS…');
  } else if (!state.room) {
    setStatus('缺少房间码');
  } else {
    setStatus('正在连接 PeerJS…');
  }
  connect();

  // Opt-in CDP/browser verification surface; no token is stored on state.
  if (new URLSearchParams(location.search || '').get('debug') === '1') {
    window.__kuukiPad = {
      state, req, fire, connect, peerSend, feedChunk,
      handleFrame,
      clickButton, toggleDrag, onKeyToken, sendKeyToken, tapChar,
      addTextHistory, renderTextHistory, loadTextHistory,
      clearStickyMods, resetKeyboardMods, releaseHeldButtons,
      cancelPadGesture, endTapDrag, flushPendingTap,
      air: AIR,
      airAngles, onDeviceMotion, onDeviceOrientation,
      quatFromDeviceEuler, quatFromAccel,
    };
  }

  // PWA: register same-origin service worker (required for Chrome/Edge installability).
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('./sw.js', { scope: './' }).catch(() => {});
    }, { once: true });
  }
})();