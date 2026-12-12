/* 桥接层：前端唯一的后端调用入口。
   铁律（照生产项目范式）：
     1. 方法名扁平，显式白名单 —— 不做动态查表
     2. 任何失败（未就绪 / 无此方法 / 调用异常）一律降级为 null，绝不抛
     3. 就绪用事件 + 等待队列，超时也一定回调，绝不让界面永远卡住
   上层组件只认 G.bridge，永不直接碰 window.pywebview / WebSocket。

   三条传输，按优先级：
     pywebview.api  壳内直连（有就用，最快）
     WebSocket      /ws 同端口升级：请求-响应 + 服务端推送（主路径）
     HTTP POST      /api/<name> 兜底：ws 没连上/断开时无缝降级，不丢请求
*/

window.Garden = window.Garden || {};
(function (G) {
'use strict';

const READY_EVENT = 'pywebviewready';
const READY_TIMEOUT_MS = 2000;
const WS_TIMEOUT_MS = 15000;
const WS_RETRY_MS = [1000, 2000, 4000, 8000, 15000];

const HTTP_MODE = location.protocol === 'http:' || location.protocol === 'https:';
const HTTP_BASE = '/api/';
const WS_PATH = '/ws';

let _api = null;
let _settled = false;
let _ok = false;
const _wait = [];
const _errors = [];
const _warned = new Set();

let _ws = null;
let _wsOpen = false;
let _wsTries = 0;
let _seq = 0;
const _pending = new Map();

const caps = {
  bridge: false,
  http: false,
  ws: false,
  window: true,
  editor: true,
  tags: true,
  search: true,
};

function _record(err) {
  const msg = (err && err.message) || String(err);
  _errors.push(msg);
  if (window.console && console.error) console.error('[bridge]', err);
}

function _warnOnce(key, message) {
  if (_warned.has(key)) return;
  _warned.add(key);
  if (window.console && console.warn) console.warn('[bridge]', message);
}

function _settle(ok) {
  if (_settled) return;
  _settled = true;
  _ok = ok;
  if (ok && window.pywebview && window.pywebview.api) _api = window.pywebview.api;
  const queue = _wait.splice(0);
  for (const cb of queue) {
    try { cb(ok); } catch (err) { _record(err); }
  }
}

function _tryAttach() {
  if (window.pywebview && window.pywebview.api) {
    _api = window.pywebview.api;
    caps.bridge = true;
    _settle(true);
    return true;
  }
  return false;
}

/* ---------------- WebSocket ---------------- */
function _wsUrl() {
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  return proto + '//' + location.host + WS_PATH;
}

function _resolvePending(id, value) {
  const job = _pending.get(id);
  if (!job) return;
  _pending.delete(id);
  clearTimeout(job.timer);
  job.resolve(value);
}

function _onWsMessage(ev) {
  let msg;
  try {
    msg = JSON.parse(ev.data);
  } catch (err) {
    _record(err);
    return;
  }
  if (msg && msg.ev) {                       // 服务端推送
    if (window.__bus && typeof window.__bus.emit === 'function') {
      try { window.__bus.emit(msg.ev, msg.p || {}); } catch (err) { _record(err); }
    }
    return;
  }
  if (msg && msg.id !== undefined && msg.id !== null) {
    const id = String(msg.id);
    const body = { ok: msg.ok === true };
    if (body.ok) body.data = msg.data;
    else body.error = msg.error || { code: 'UNKNOWN', message: '未知错误' };
    _resolvePending(id, body);
  }
}

function _connectWs() {
  if (!HTTP_MODE || !window.WebSocket) return;
  let sock;
  try {
    sock = new WebSocket(_wsUrl());
  } catch (err) {
    _record(err);
    return;
  }
  _ws = sock;
  sock.onopen = () => {
    _wsOpen = true;
    _wsTries = 0;
    caps.ws = true;
    // 重连成功后让界面重拉一次，避免停在断线前的旧状态
    if (window.__bus && typeof window.__bus.emit === 'function') {
      try { window.__bus.emit('tree:reloaded', {}); } catch (err) { _record(err); }
    }
  };
  sock.onmessage = _onWsMessage;
  sock.onerror = () => { _wsOpen = false; };
  sock.onclose = () => {
    _wsOpen = false;
    caps.ws = false;
    for (const id of [..._pending.keys()]) _resolvePending(id, null);
    const delay = WS_RETRY_MS[Math.min(_wsTries, WS_RETRY_MS.length - 1)];
    _wsTries += 1;
    window.setTimeout(_connectWs, delay);
  };
}

function _wsCall(name, params) {
  return new Promise((resolve) => {
    const id = String(++_seq);
    const timer = window.setTimeout(() => {
      _pending.delete(id);
      resolve(null);
    }, WS_TIMEOUT_MS);
    _pending.set(id, { resolve, timer });
    try {
      _ws.send(JSON.stringify({ id, m: name, p: params || {} }));
    } catch (err) {
      _record(err);
      _resolvePending(id, null);
    }
  });
}

/* ---------------- HTTP 兜底 ---------------- */
/* 必须有自己的超时：后端进程活着但线程卡住时，fetch 会一直挂着，
   api.call 里的 await 永远不返回，界面就停在「加载中」。
   口径与 WS 一致（15s）；超时按失败降级为 null，和断线同一条路。 */
function _httpCall(name, params) {
  const ctrl = window.AbortController ? new AbortController() : null;
  const timer = ctrl ? window.setTimeout(() => ctrl.abort(), WS_TIMEOUT_MS) : 0;
  return fetch(HTTP_BASE + encodeURIComponent(name), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(params || {}),
    signal: ctrl ? ctrl.signal : undefined,
  })
    .then((res) => res.json())
    .catch((err) => { _record(err); return null; })
    .finally(() => { if (timer) window.clearTimeout(timer); });
}

/* 启动时先尝试壳；没有壳就走 http 同源（ws 随后自动连） */
if (!_tryAttach()) {
  if (HTTP_MODE) {
    caps.http = true;
    _settle(true);
    _connectWs();
  } else {
    window.addEventListener(READY_EVENT, () => { _tryAttach() || _settle(false); }, { once: true });
    window.setTimeout(() => {
      if (!_settled) {
        _tryAttach();
        if (!_settled) _settle(false);
      }
    }, READY_TIMEOUT_MS);
  }
}

function ready(cb) {
  if (_settled) {
    try { cb(_ok); } catch (err) { _record(err); }
    return;
  }
  _wait.push(cb);
}

function isReady() { return _settled && _ok; }

function missing(name) {
  if (caps.http) return false;      // HTTP 模式无法预判，交给服务端回错误信封
  return !_api || typeof _api[name] !== 'function';
}

/* 核心：永不抛。拿不到接口或调用出错都返回 null，调用方必须容忍 null。 */
function call(name, ...args) {
  // 三条传输的契约不一样：pywebview 的 js_api 支持多参，而 WS/HTTP 只送 args[0]
  // （后端每个方法都只收一个 params 对象）。现在所有调用点都是单参，这里留一句
  // 告警，免得将来有人写 call(name, a, b) 后只在壳模式下正常、换传输就静默丢参。
  if (args.length > 1) {
    _warnOnce(`${name}:multi-arg`, `后端 ${name}() 只收一个参数，多出的 ${args.length - 1} 个会被丢弃`);
  }
  if (_api && typeof _api[name] === 'function') {
    try {
      const passed = args.filter((x) => x !== undefined);
      const out = passed.length ? _api[name](...passed) : _api[name]();
      return Promise.resolve(out).catch((err) => { _record(err); return null; });
    } catch (err) {
      _record(err);
      return Promise.resolve(null);
    }
  }
  const params = (args.length && args[0] && typeof args[0] === 'object') ? args[0] : {};
  if (_wsOpen) return _wsCall(name, params);
  if (caps.http) return _httpCall(name, params);
  _warnOnce(name, `后端未提供接口 ${name}()`);
  return Promise.resolve(null);
}

G.bridge = {
  caps, ready, isReady, call, missing,
  errors: () => _errors.slice(),
  READY_EVENT,
  wsOpen: () => _wsOpen,
};
})(window.Garden);
