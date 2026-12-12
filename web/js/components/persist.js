window.Garden = window.Garden || {};
(function (G) {
'use strict';
/* UI 偏好持久化层：localStorage 先行（立即生效），后端 ui_state 异步合并（重启恢复）。

   为什么需要两层：壳模式 private_mode=True 是硬要求（持久 user data folder 会让
   WebView2 起不来），localStorage 每次启动都清空——只存 localStorage 的偏好
   重启必丢。这里写 localStorage 的同时 debounce 推给后端 data/ui_state.json，
   启动时再拉回来覆盖。键名沿用旧的 localStorage 键，迁移零成本。 */

const api = G.api.api;
const mem = {};                        // 全部已知偏好（含后端拉回的）
let dirty = false;
let timer = 0;
let loaded = false;

function lsGet(key) {
  try { return localStorage.getItem(key); } catch (err) { return null; }
}

function lsSet(key, value) {
  try { localStorage.setItem(key, value); } catch (err) { /* 隐私模式照常跑 */ }
}

/* 启动调用一次：后端值合并进 mem。不覆盖本次会话里已写入的键。 */
async function load() {
  const data = await api.uiStateGet();
  for (const [k, v] of Object.entries(data || {})) {
    if (!(k in mem)) mem[k] = v;
  }
  loaded = true;
  return mem;
}

function get(key, fallback) {
  if (key in mem) return mem[key];
  return fallback;
}

function set(key, value) {
  mem[key] = value;
  lsSet(key, typeof value === 'string' ? value : JSON.stringify(value));
  flush();
}

/* 读：localStorage 优先（本会话最新），mem 兜底（后端恢复的）。 */
function readStr(key, fallback) {
  const raw = lsGet(key);
  if (raw !== null) return raw;
  const v = mem[key];
  return v === undefined ? fallback : (typeof v === 'string' ? v : JSON.stringify(v));
}

function readJSON(key, fallback) {
  // 只读一次盘：localStorage 是同步 API，旧写法对同一 key 连读两次白付一次阻塞。
  const saved = lsGet(key);
  const raw = saved !== null ? saved : (mem[key] !== undefined ? JSON.stringify(mem[key]) : null);
  if (raw === null) return fallback;
  try { return JSON.parse(raw); } catch (err) { return fallback; }
}

/* 关窗前的最后一跳：把防抖里还没发出去的那笔直接递走。
   fetch 在页面卸载时会被掐断，sendBeacon 仍会送达；没有 Beacon 就退回普通请求。 */
function flushSync() {
  if (timer) { clearTimeout(timer); timer = 0; }
  if (!dirty) return;
  dirty = false;
  try {
    const blob = new Blob([JSON.stringify({ patch: { ...mem } })], { type: 'application/json' });
    if (typeof navigator.sendBeacon === 'function' && navigator.sendBeacon('/api/ui_state_set', blob)) return;
  } catch (err) { /* 没 Blob / 没 Beacon 就走下面那条 */ }
  api.uiStateSet({ ...mem }).catch(() => {});
}

function flush() {
  dirty = true;
  if (timer) return;
  timer = setTimeout(() => {
    timer = 0;
    if (!dirty) return;
    dirty = false;
    api.uiStateSet({ ...mem }).catch(() => {});
  }, 800);
}

/* 会话级偏好：只在这次运行里有效（刷新页面仍在，关软件即清）。附件展开状态
   走这里——不进 localStorage / 后端 ui_state，重启回到收起。 */
function readSession(key, fallback) {
  try {
    const raw = sessionStorage.getItem(key);
    return raw === null ? fallback : raw;
  } catch (err) {
    return fallback;
  }
}

function writeSession(key, value) {
  try {
    sessionStorage.setItem(key, value);
  } catch (err) {
    /* 隐私模式照常跑 */
  }
}

G.persist = { load, get, set, readStr, readJSON, readSession, writeSession, flushSync, loaded: () => loaded };
})(window.Garden);
