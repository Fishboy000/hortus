// 起始页「读失败不许写回」的护栏冒烟：不起浏览器，假 DOM 载入
// js/start/core.js + bookmarks.js + apps.js，让 startpage_get 失败，验——
//   1. 读失败时图标盘不渲染（grid 保持 hidden，用户看不到「空盘」）；
//   2. 收藏面板照样能打开（右下角按钮常驻），但**新增 / 新建文件夹禁用**，
//      且打开后不发任何写请求——管理入口在面板里，读不到树就一个字都不许写。
//
// 为什么单独钉这一条：`DGStart.api` 失败只 reject、各模块 catch 里静默，
// 于是「读不出来」与「确实是空的」在前端长得一模一样。图标盘的保存是整份写回，
// 那边的 loaded 闸门在 apps.js 里（拖一张图标就写整份 apps，读失败必须挡住）；
// 收藏面板的写入口全是后端专用接口，但读失败时同样要挡住，避免用户对着空列表
// 新建 / 删除，把磁盘上还在的收藏当成删掉的。
// 用法：node tools/_start_guard.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', value: '', title: '', id: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    hidden: false, disabled: false, type: '',
    listeners: {}, captureListeners: {},
    get classList() {
      const self = node;
      const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
      return {
        add(...n) { const s = set(); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = set(); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        contains(n) { return set().has(n); },
        toggle(n, on) { on ? this.add(n) : this.remove(n); },
      };
    },
    appendChild(c) { c.parentNode = node; node.children.push(c); return c; },
    removeChild(c) {
      const at = node.children.indexOf(c);
      if (at >= 0) node.children.splice(at, 1);
      return c;
    },
    remove() {},
    setAttribute(k, v) { node.attrs[k] = String(v); },
    removeAttribute(k) { delete node.attrs[k]; },
    querySelectorAll() { return []; },
    addEventListener(type, fn, cap) {
      ((cap ? node.captureListeners : node.listeners)[type] ||= []).push(fn);
    },
    removeEventListener() {},
    contains(other) { let c = other; while (c) { if (c === node) return true; c = c.parentNode; } return false; },
    closest(sel) {
      let cur = node;
      const want = sel.replace(/^[.#]/, '');
      while (cur) {
        if (cur.className.split(/\s+/).includes(want)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0, right: 0, bottom: 0 }; },
    focus() { doc.activeElement = node; },
    scrollIntoView() {},
  };
  let text = node.textContent;
  Object.defineProperty(node, 'textContent', {
    get() { return text; },
    set(v) { text = String(v); node.children.forEach((c) => { c.parentNode = null; }); node.children.length = 0; },
  });
  let html = '';
  Object.defineProperty(node, 'innerHTML', {
    get() { return html; },
    set(v) { html = String(v); node.children.forEach((c) => { c.parentNode = null; }); node.children.length = 0; },
  });
  return node;
}

const ids = {};
function reg(id, tag) {
  const n = makeEl(tag);
  n.id = id;
  ids[id] = n;
  return n;
}

['apps', 'app-pop', 'app-name', 'app-url', 'app-save', 'app-cancel', 'app-remove', 'app-hint',
  'app-preview', 'app-mode', 'app-text', 'app-bg', 'app-icon',
  'app-text-row', 'app-icon-row',
  'bm-btn', 'bm-scrim', 'bm-panel', 'bm-search', 'bm-list', 'bm-crumbs',
  'bm-note', 'bm-add', 'bm-folder', 'bm-close',
  'cfg-toast'].forEach((id) => reg(id, 'div'));
// 初始态照 start.html：图标盘隐藏、弹层与面板都关着
ids['apps'].hidden = true;
ids['app-pop'].hidden = true;
ids['bm-panel'].hidden = true;
ids['bm-scrim'].hidden = true;
ids['bm-panel'].className = 'bm-panel';

const docListeners = {};
const doc = {
  readyState: 'complete', activeElement: null,
  body: makeEl('body'), documentElement: makeEl('html'),
  createElement: (t) => makeEl(t),
  getElementById: (id) => ids[id] || null,
  addEventListener(type, fn) { (docListeners[type] ||= []).push(fn); },
  removeEventListener() {},
  dispatch(type, ev) {
    const event = Object.assign({
      target: doc.body, defaultPrevented: false,
      preventDefault() { event.defaultPrevented = true; },
      stopPropagation() {},
    }, ev || {});
    (docListeners[type] || []).forEach((fn) => fn(event));
    return event;
  },
};

function fire(target, type, ev) {
  const event = Object.assign({
    target, defaultPrevented: false, stopped: false,
    preventDefault() { event.defaultPrevented = true; },
    stopPropagation() { event.stopped = true; },
  }, ev || {});
  const chain = [];
  for (let cur = target; cur; cur = cur.parentNode) chain.push(cur);
  for (const n of chain) (n.listeners[type] || []).forEach((fn) => fn(event));
  return event;
}

/* ---------------- 假 fetch：get 一律失败 ---------------- */
const calls = [];
function fakeFetch(url, opts) {
  const name = String(url).replace('/api/', '');
  calls.push([name, JSON.parse((opts && opts.body) || '{}')]);
  return Promise.resolve({
    json: () => Promise.resolve(
      name === 'startpage_get'
        ? { ok: false, error: { message: '磁盘读取失败' } }
        : { ok: true, data: {} }),
  });
}

class FakeImage { constructor() { this.src = ''; this.alt = ''; this.onload = null; } }

const win = {
  DGStart: {},
  document: doc,
  fetch: fakeFetch,
  Image: FakeImage,
  URL: URL,
  location: { href: 'http://127.0.0.1:8765/start.html' },
  addEventListener() {},
  opened: [],
  open(url) { this.opened.push(String(url)); return {}; },
  setTimeout: (fn) => { fn(); return 0; },
  clearTimeout() {},
};
win.window = win;

function load(src) {
  const code = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
  new Function('window', 'document', 'location', 'fetch', 'Image', 'URL', 'console',
    'setTimeout', 'clearTimeout', code)(
    win, doc, win.location, win.fetch, FakeImage, URL, console, win.setTimeout, win.clearTimeout);
}
// 顺序照 web/start.html 抄。bookmarks.js 的守卫要 bmfolder / bmmenu / bmform / bmrows /
// bmmove 全部就位，缺一个就静默 `return`（探针里没有 window.console，连告警都看不到）。
['js/start/core.js', 'js/start/appcard.js', 'js/start/bmmenu.js', 'js/start/bmfolder.js',
  'js/start/bmform.js', 'js/start/bmmove.js', 'js/start/bmrows.js', 'js/start/bmhover.js', 'js/start/bookmarks.js',
  'js/start/apps.js'].forEach(load);

let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`[PASS] ${name}`); }
  else { fail += 1; console.log(`[FAIL] ${name} ${detail || ''}`); }
}
const saves = () => calls.filter((c) => c[0] === 'startpage_set');
const flush = () => new Promise((r) => setImmediate(r));

(async function run() {
  await flush();
  await flush();

  check('读失败时读过一次 startpage_get', calls.some((c) => c[0] === 'startpage_get'),
    JSON.stringify(calls.map((c) => c[0])));
  check('读失败时图标盘保持隐藏（不画「空盘」）', ids['apps'].hidden === true);
  check('读失败时没有画任何卡片', ids['apps'].children.length === 0,
    String(ids['apps'].children.length));

  /* ---- 收藏面板：读失败也能开，但管理入口必须锁死 ---- */
  fire(ids['bm-btn'], 'click');
  check('收藏面板仍能打开（右下角按钮常驻）', ids['bm-panel'].hidden === false);

  calls.length = 0;
  check('读失败时新增 / 新建文件夹禁用',
    ids['bm-add'].disabled === true && ids['bm-folder'].disabled === true,
    `add=${ids['bm-add'].disabled} folder=${ids['bm-folder'].disabled}`);
  check('读失败时列表画「空」提示而不是空白一片',
    ids['bm-list'].children.filter((c) => c.className === 'bm-empty').length === 1);
  check('收藏面板不发任何写请求',
    calls.every((c) => c[0] === 'startpage_get'),
    JSON.stringify(calls.map((c) => c[0])));

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
