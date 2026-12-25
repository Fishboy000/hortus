window.Garden = window.Garden || {};
(function (G) {
'use strict';
const { api } = G.api;

/* 工具栏「历史」按钮的应用页侧。面板画在网页里（`web/js/bm/history-panel.js`），
   这里只做三件事：
   1. **推数据**：`hostHistory(开合, JSON)`，条目与上限的唯一真相在这边；
   2. **执行动作**：面板的删 / 清 / 打开走 `reportHistory` → 宿主转回 `onHostAction`；
   3. **记访问**：盯 `browser-tabs.js` 推来的标签状态，加载完成且地址驻留 1 秒才上报。

   为什么要驻留 1 秒：宿主一收到 `reportUrl` 就记的话，重定向、SPA 路由连跳、刷新
   会在一秒内写进来三四条同源记录，历史面板看起来像被灌了水。地址在 1 秒内再变，
   这条就作废——与 Chrome 那条「刚访问的降权」是同一个问题的两端。

   没有宿主桥时按钮只提示一句（浏览器里直接开 index.html 的调试场景）。 */

const HOLD_MS = 90000;
const RESIDE_MS = 1000;               // 地址驻留多久才算「访问过」
const TYPED_MS = 15000;               // 地址栏输入到落地之间，多久内还算「手敲」
const INTERNAL = ['/', '/index.html', '/start.html', '/preview', '/history.html',
  '/bookmarks.html', '/browser-error.html'];

let opened = false;
let items = [];
let limits = { days: 30, max: 200 };
let saving = false;

const pending = new Map();            // 标签 id → {url, timer}
const recorded = new Map();           // 标签 id → 已上报的地址
let lastInput = { text: '', at: 0 };

const live = () => typeof window.hostHistory === 'function';

function push() {
  if (!live() || !opened) { return; }
  try {
    window.hostHistory(true, JSON.stringify({ items, limits }));
  } catch (err) {
    G.ui.toast('历史没打开，稍后再试', true);
  }
}

function refresh() {
  return api.browserHistoryGet().then((data) => {
    if (!data) { return null; }
    items = data.entries || [];
    limits = data.limits || limits;
    push();
    return data;
  }).catch(() => {
    G.ui.toast('历史读取失败，稍后再试', true);
  });
}

/* 写请求的超时闸门：面板连点删除时不允许第二次请求挤进来。 */
function afterWrite(make, okText) {
  if (saving) { return Promise.resolve(); }
  saving = true;
  let timer = 0;
  let promise;
  try { promise = make(); } catch (err) { saving = false; return Promise.reject(err); }
  return Promise.race([promise, new Promise((_, rej) => {
    timer = setTimeout(() => rej(new Error('timeout')), HOLD_MS);
  })]).then(() => refresh().then(() => {
    if (okText) { G.ui.toast(okText); }
  })).catch((err) => {
    G.ui.toast((err && err.message) || '操作失败，稍后再试', true);
    return refresh();
  }).then(() => { saving = false; clearTimeout(timer); });
}

/* ---------------- 开合 ---------------- */

function closeOthers() {
  if (G.browserbm && G.browserbm.close) { G.browserbm.close(); }
  if (G.browserfav && G.browserfav.closePanel) { G.browserfav.closePanel(); }
}

function open() {
  if (opened) { return; }
  if (!live()) {
    G.ui.toast('历史只在桌面窗口里可用');
    return;
  }
  closeOthers();
  opened = true;
  window.hostHistory(true, '{}');     // 先亮骨架：读数据要一个来回
  refresh();
}

function close() {
  if (!opened) { return; }
  opened = false;
  if (live()) { window.hostHistory(false, ''); }
}

function toggle() { if (opened) { close(); } else { open(); } }

/* ---------------- 面板发来的动作 ---------------- */

function parse(payload) {
  let msg = payload;
  if (typeof msg === 'string') {
    try { msg = JSON.parse(msg); } catch (err) { return null; }
  }
  return (msg && typeof msg === 'object') ? msg : null;
}

function onHostAction(payload) {
  const msg = parse(payload);
  if (!msg) { return; }
  if (msg.act === 'close') { opened = false; return; }
  if (msg.act === 'open') {
    /* 从历史里点一条：当前标签打开它（Chrome 的历史页也是这个行为）。
       搜索条目没有地址，交回原关键词让宿主自己走搜索路由。 */
    const url = String(msg.url || '');
    if (url && typeof window.hostGo === 'function') { window.hostGo(url); }
    return;
  }
  if (msg.act === 'search') {
    const q = String(msg.query || '');
    if (q && typeof window.hostGo === 'function') { window.hostGo(q); }
    return;
  }
  if (msg.act === 'remove') { remove(String(msg.id || '')); return; }
  if (msg.act === 'clear') { clear(String(msg.range || 'all')); }
}

function remove(id) {
  if (!id || saving) { return; }
  const before = items;
  items = items.filter((one) => String(one.id) !== id);
  push();                              // 乐观：先摘行
  saving = true;
  let timer = 0;
  const timeout = new Promise((_, rej) => {
    timer = setTimeout(() => rej(new Error('timeout')), HOLD_MS);
  });
  Promise.race([api.browserHistoryRemove(id), timeout]).then(() => refresh())
    .catch((err) => {
      /* 失败回滚成整份快照，再让下一次 refresh 对齐后端——不拿本地数组当真相。 */
      items = before;
      push();
      G.ui.toast((err && err.message) || '删除失败，稍后再试', true);
    })
    .then(() => { saving = false; clearTimeout(timer); });
}

function clear(range) {
  afterWrite(() => api.browserHistoryClear(range), '已清除');
}

/* 网页导航了：注入的面板随旧文档一起没了（宿主在 loaded 里叫这一声） */
function onHostGone() { opened = false; }

/* ---------------- 记录访问 ---------------- */

function visibleUrl(url) {
  const text = String(url || '');
  if (!text) { return false; }
  const lower = text.toLowerCase();
  if (lower.startsWith('about:') || lower.startsWith('data:')
      || lower.startsWith('javascript:') || lower.startsWith('chrome-error:')) {
    return false;
  }
  if (lower.startsWith('file:')) { return true; }
  try {
    const parsed = new URL(text);
    if (parsed.origin !== location.origin) { return true; }
    return INTERNAL.indexOf(parsed.pathname) < 0;
  } catch (err) {
    return false;
  }
}

function resembles(url, input) {
  const text = String(input || '').trim();
  if (!text) { return false; }
  if (text === url) { return true; }
  const strip = (one) => String(one).replace(/^https?:\/\//, '')
    .replace(/^www\./, '').replace(/\/$/, '');
  const left = strip(url);
  const right = strip(text);
  return left.indexOf(right) === 0 || right.indexOf(left) === 0;
}

function looksLikeAddress(text) {
  const value = String(text || '').trim();
  if (!value || /\s/.test(value)) { return false; }
  if (/^(https?:|file:)/i.test(value)) { return true; }
  if (/^[a-zA-Z]:[\\/]/.test(value) || value.indexOf('\\\\') === 0) { return true; }
  return value.indexOf('.') > 0 || value.startsWith('localhost');
}

function noteInput(text) {
  const value = String(text || '').trim();
  if (!value) { return; }
  lastInput = { text: value, at: Date.now() };
  if (!live() || looksLikeAddress(value)) { return; }
  /* 搜索词立刻记：搜索页自己的地址不会再记一条（服务层按 search_url 过滤），
     所以这里记的是「用户搜了什么」，不是「打开了哪个搜索页」。 */
  api.browserHistoryAdd({ kind: 'search', query: value, input: value });
}

function cancel(id, url) {
  const one = pending.get(id);
  if (one) { clearTimeout(one.timer); pending.delete(id); }
  const done = recorded.get(id);
  if (url !== undefined && done && done !== url) { recorded.delete(id); }
}

function observe(state) {
  if (!state || !Array.isArray(state.tabs)) { return; }
  const alive = new Set(state.tabs.map((one) => one.id));
  Array.from(pending.keys()).forEach((id) => { if (!alive.has(id)) { cancel(id); } });
  Array.from(recorded.keys()).forEach((id) => { if (!alive.has(id)) { recorded.delete(id); } });
  state.tabs.forEach((tab) => { watch(tab, state.loading); });
}

function watch(tab, loadingList) {
  const url = String(tab.url || '');
  const loading = Array.isArray(loadingList) && loadingList.indexOf(tab.id) >= 0;
  if (loading) {
    /* 新一轮加载开始：等它落地再记。把已记标记也清掉，刷新 / 重进同一地址
       才算一次新的访问——否则「刷新」永远不进历史。 */
    cancel(tab.id);
    recorded.delete(tab.id);
    return;
  }
  if (!url || !visibleUrl(url)) { cancel(tab.id, url); return; }
  if (recorded.get(tab.id) === url) { return; }
  const one = pending.get(tab.id);
  if (one && one.url === url) { return; }
  cancel(tab.id, url);
  const timer = setTimeout(() => { commit(tab.id, url, String(tab.name || '')); },
    RESIDE_MS);
  pending.set(tab.id, { url: url, timer: timer });
}

function commit(id, url, title) {
  if (pending.has(id)) { clearTimeout(pending.get(id).timer); pending.delete(id); }
  if (recorded.get(id) === url) { return; }
  recorded.set(id, url);
  const typed = Date.now() - lastInput.at <= TYPED_MS && resembles(url, lastInput.text);
  api.browserHistoryAdd({
    kind: 'page', url: url, title: title, typed: typed,
    input: typed ? lastInput.text : '',
  });
}

G.browserhistory = {
  open, close, toggle, isOpen: () => opened, refresh,
  onHostAction, onHostGone, observe, noteInput,
};
})(window.Garden);
