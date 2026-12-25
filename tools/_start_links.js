// 起始页「点图标开网页」的口径冒烟：不起浏览器，给一套假 DOM 载入
// js/start/core.js + apps.js + bookmarks.js，验两件事——
//   1. 站点链接一律 `target="_blank"`（另开标签，起始页不被顶掉）；
//   2. 点卡片本身不 preventDefault、不碰 location（就地导航的老毛病不许回来）。
// 真 WebView2 那一层由 tools/_tabs_probe.py 说话：`_blank` → NewWindowRequested
// → 宿主另开标签，这条链与搜索结果链接同源，已有 15 项断言钉着。
// 用法：node tools/_start_links.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

/* ---------------- 够用的假 DOM ---------------- */
function makeEl(tag) {
  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    disabled: false, hidden: false, type: '', href: '', target: '', rel: '',
    listeners: {},
    get firstChild() { return node.children[0] || null; },
    get classList() {
      const self = node;
      return {
        add(...n) { const s = new Set(self.className.split(/\s+/).filter(Boolean)); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = new Set(self.className.split(/\s+/).filter(Boolean)); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        contains(n) { return self.className.split(/\s+/).includes(n); },
        toggle(n, on) { on ? this.add(n) : this.remove(n); },
      };
    },
    appendChild(c) { c.parentNode = node; node.children.push(c); return c; },
    remove() { if (node.parentNode) node.parentNode.removeChild(node); },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    removeAttribute(k) { delete node.attrs[k]; },
    querySelectorAll() { return []; },
    addEventListener(type, fn) { (node.listeners[type] = node.listeners[type] || []).push(fn); },
    contains(other) { let cur = other; while (cur) { if (cur === node) return true; cur = cur.parentNode; } return false; },
    dispatch(type, ev) {
      const event = Object.assign({
        target: node, defaultPrevented: false,
        preventDefault() { event.defaultPrevented = true; },
        stopPropagation() {},
      }, ev || {});
      let cur = node;
      while (cur) {
        (cur.listeners[type] || []).forEach((fn) => fn(event));
        cur = cur.parentNode;
      }
      return event;
    },
    focus() { doc.activeElement = node; },
  };
  // innerHTML = '' 在真 DOM 里会清空子节点；渲染函数靠它重画，假 DOM 得跟上，
  // 否则「删一条」的断言会把旧节点一起数进去。
  let html = '';
  Object.defineProperty(node, 'innerHTML', {
    get() { return html; },
    set(v) {
      html = String(v);
      node.children.forEach((c) => { c.parentNode = null; });
      node.children.length = 0;
    },
  });
  return node;
}

const ids = {};
function reg(id, tag) {
  const n = makeEl(tag);
  ids[id] = n;
  return n;
}
// apps.js 要的那几个
reg('apps', 'section');
reg('app-pop', 'div'); reg('app-name', 'input'); reg('app-url', 'input');
reg('app-save', 'button'); reg('app-cancel', 'button');
reg('app-remove', 'button'); reg('app-hint', 'span');
reg('app-preview', 'div'); reg('app-mode', 'div');
reg('app-text', 'input'); reg('app-bg', 'input'); reg('app-icon', 'input');
reg('app-text-row', 'label'); reg('app-icon-row', 'label');
// bookmarks.js 要的那几个（面板现在可管理：新增 / 文件夹 / 关闭三个按钮）
reg('bm-btn', 'button'); reg('bm-scrim', 'div'); reg('bm-panel', 'div');
reg('bm-search', 'input'); reg('bm-list', 'div'); reg('bm-crumbs', 'div');
reg('bm-note', 'div'); reg('bm-add', 'button'); reg('bm-folder', 'button');
reg('bm-close', 'button');

ids['app-pop'].hidden = true;
ids['bm-panel'].hidden = true;
ids['bm-scrim'].hidden = true;

const docListeners = {};
const doc = {
  readyState: 'complete', activeElement: null,
  body: makeEl('body'), documentElement: makeEl('html'),
  createElement: (t) => makeEl(t),
  getElementById: (id) => ids[id] || null,
  addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
  removeEventListener() {},
};

/* 假 fetch：/api/startpage_get 回一份站点 + 收藏，其余按「原样存回」回执 */
const APPS = [
  { id: 'a1', name: '哔哩哔哩', url: 'https://www.bilibili.com/' },
  { id: 'a2', name: 'GitHub', url: 'https://github.com/' },
];
const BOOKMARKS = [
  { id: 'b1', name: 'MDN', url: 'https://developer.mozilla.org/' },
];
const calls = [];
function fakeFetch(url, opts) {
  const name = String(url).replace('/api/', '');
  const body = JSON.parse((opts && opts.body) || '{}');
  calls.push([name, body]);
  const data = name === 'startpage_get'
    ? { apps: APPS, bookmarks: BOOKMARKS }
    : { apps: (body.patch && body.patch.apps) || APPS, bookmarks: (body.patch && body.patch.bookmarks) || BOOKMARKS };
  return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: data }) });
}

/* 假 Image：不真加载，只记 src */
class FakeImage {
  constructor() { this.src = ''; this.alt = ''; this.onload = null; }
}

const navs = [];
const win = {
  DGStart: {},
  document: doc,
  location: {
    href: 'http://127.0.0.1:8765/start.html',
    assign(u) { navs.push(['assign', u]); },
    replace(u) { navs.push(['replace', u]); },
  },
  fetch: fakeFetch,
  Image: FakeImage,
  URL: URL,
  addEventListener() {},
  setTimeout: (fn) => { fn(); return 0; },
  clearTimeout() {},
};
win.window = win;

function load(src) {
  const code = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
  new Function('window', 'document', 'location', 'fetch', 'Image', 'URL', 'console',
    'setTimeout', 'clearTimeout', code)(
    win, doc, win.location, win.fetch, FakeImage, URL, console,
    win.setTimeout, win.clearTimeout);
}
// 顺序照 web/start.html 抄：bookmarks.js 起手就取 bmfolder / bmmenu / bmform / bmrows /
// bmmove，缺任何一个都会 `return`（且探针里没有 window.console，告警是静默的）——
// 少装一个 bmmove 就是「一行都画不出来」，查半天以为是渲染坏了。
['js/start/core.js', 'js/start/appcard.js', 'js/start/apps.js', 'js/start/bmmenu.js',
  'js/start/bmfolder.js', 'js/start/bmform.js', 'js/start/bmmove.js', 'js/start/bmrows.js', 'js/start/bmhover.js',
  'js/start/bookmarks.js'].forEach(load);

/* ---------------- 断言 ---------------- */
let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`[PASS] ${name}`); }
  else { fail += 1; console.log(`[FAIL] ${name} ${detail || ''}`); }
}
const cls = (n) => (n.className || '').split(/\s+/);
const cards = () => ids['apps'].children.filter((c) => cls(c).includes('app'));
const bmRows = () => ids['bm-list'].children
  .filter((c) => cls(c).includes('bm-row'))
  .map((r) => r.children.find((c) => cls(c).includes('bm-item')))
  .filter(Boolean);

function flush() { return new Promise((r) => setImmediate(r)); }

(async function run() {
  await flush();                                   // 等 startpage_get 的 Promise 落地
  await flush();

  /* ---- 图标盘 ---- */
  check('图标盘画出两个站点', cards().length === 2, `cards=${cards().length}`);
  // href 走 setAttribute（dragorder 摘还 href 需要 get/setAttribute 口径），假 DOM 里读 attrs
  check('卡片是链接，href 指站点', cards().every((c) => c.tagName === 'A'
    && /^https:\/\//.test(c.getAttribute('href') || '')));
  check('卡片 target=_blank（另开标签）', cards().every((c) => c.target === '_blank'),
    cards().map((c) => `${c.href}->${c.target || '(空)'}`).join(' '));
  check('卡片带 rel=noopener', cards().every((c) => /noopener/.test(c.rel)));

  // 点卡片：不许 preventDefault（不然 _blank 不生效），也不许自己跳
  navs.length = 0;
  let ev = cards()[0].dispatch('click', { button: 0 });
  check('点卡片不拦默认行为', ev.defaultPrevented === false);
  check('点卡片不自己导航', navs.length === 0, JSON.stringify(navs));

  // 卡片上不挂「× / ⋯」：编辑与删除在右键菜单里（apps.js 2026-11 起的口径）
  const marks = cards()[0].children.filter((c) => cls(c).includes('app-del')
    || cls(c).includes('app-more'));
  check('卡片不挂删除 / 更多角标', marks.length === 0,
    marks.map((c) => c.className).join(' '));


  /* ---- 收藏夹 ---- */
  check('收藏夹画出一行', bmRows().length === 1, `got ${bmRows().length}`);
  check('收藏条目 target=_blank', bmRows().every((r) => r.target === '_blank'),
    bmRows().map((r) => r.target || '(空)').join(' '));
  check('收藏条目带 rel=noopener', bmRows().every((r) => /noopener/.test(r.rel)));
  navs.length = 0;
  ev = bmRows()[0].dispatch('click', { button: 0 });
  check('点收藏不拦默认行为', ev.defaultPrevented === false);
  check('点收藏不自己导航', navs.length === 0, JSON.stringify(navs));

  // 收藏条目是链接，管理动作已收拢进右键菜单（bmrows.js 2026-11 撤掉行尾 ⋯）：
  // 行上不许留任何就地角标，点链接本身也不许被接管。
  ev = bmRows()[0].dispatch('click', { button: 0 });
  check('点收藏不拦默认行为（第二次确认仍是链接）', ev.defaultPrevented === false);
  const bmMarks = bmRows()[0].parentNode.children.filter((c) =>
    cls(c).includes('bm-more') || cls(c).includes('bm-del'));
  check('收藏行无就地管理角标（编辑/删除走右键菜单）', bmMarks.length === 0,
    bmMarks.map((c) => c.className).join(' '));

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
