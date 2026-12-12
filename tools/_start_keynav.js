// 起始页「键盘导航」的冒烟：不起浏览器，给一套假 DOM 载入
// js/start/core.js + keynav.js + apps.js，验这几条口径——
//   1. 方向键把光标放到对的格子（单行←→、跨行↓↑、边界钳住）；
//   2. 光标跟焦点一起走，Enter 打开的是高亮那张，不是上一个持有焦点的；
//   3. 焦点在输入框里时方向键一律不接管（否则搜索框没法改字）；
//   4. 图标编辑器开着时不接管；
//   5. Delete 第一次只上红框、不发保存，窗口内第二次才真删；超时作废；
//   6. 删除后重画，光标留在原格（后一张补位），不甩回第一格；
//   7. 高亮不许粘住：鼠标按下、焦点离开列表、窗口失焦、页面被隐、回车打开都收。
// 用法：node tools/_start_keynav.js   （退出码 0 = 全过）
'use strict';
const fs = require('fs');
const path = require('path');
const ROOT = path.join(__dirname, '..');

/* ---------------- 假 DOM ----------------
   比 _start_drag.js 多的：querySelectorAll、按列换行的 rect、可控定时器。 */
const COLS = 3;         // 网格列数：4 张卡片是 3 + 1，能测跨行
const CELL = 88;
const SIZE = 52;

function makeEl(tag, grid) {
  const matches = (el, sel) => {
    const m = /^([a-zA-Z]*)((?:\.[\w-]+)*)$/.exec(sel);
    if (!m) return false;
    if (m[1] && el.tagName !== m[1].toUpperCase()) return false;
    const own = el.className.split(/\s+/);
    return m[2].split('.').filter(Boolean).every((c) => own.includes(c));
  };

  const node = {
    tagName: String(tag || 'div').toUpperCase(),
    className: '', textContent: '', value: '', title: '',
    style: {}, dataset: {}, attrs: {}, children: [], parentNode: null,
    disabled: false, hidden: false, type: '', href: '', target: '', rel: '', draggable: true,
    clicked: 0, isContentEditable: false,
    listeners: {}, captureListeners: {},
    get firstChild() { return node.children[0] || null; },
    get classList() {
      const self = node;
      const set = () => new Set(self.className.split(/\s+/).filter(Boolean));
      return {
        add(...n) { const s = set(); n.forEach((x) => s.add(x)); self.className = [...s].join(' '); },
        remove(...n) { const s = set(); n.forEach((x) => s.delete(x)); self.className = [...s].join(' '); },
        contains(n) { return set().has(n); },
      };
    },
    appendChild(c) {
      if (c.parentNode) c.parentNode.removeChild(c);
      c.parentNode = node;
      node.children.push(c);
      return c;
    },
    insertBefore(c, ref) {
      if (!ref) return node.appendChild(c);
      if (c.parentNode) c.parentNode.removeChild(c);
      const at = node.children.indexOf(ref);
      c.parentNode = node;
      node.children.splice(at < 0 ? node.children.length : at, 0, c);
      return c;
    },
    removeChild(c) {
      const at = node.children.indexOf(c);
      if (at >= 0) node.children.splice(at, 1);
      c.parentNode = null;
      return c;
    },
    remove() { if (node.parentNode) node.parentNode.removeChild(node); },
    setAttribute(k, v) { node.attrs[k] = String(v); },
    getAttribute(k) { return node.attrs[k] === undefined ? null : node.attrs[k]; },
    addEventListener(type, fn, capture) {
      const box = capture ? node.captureListeners : node.listeners;
      (box[type] = box[type] || []).push(fn);
    },
    removeEventListener(type, fn) {
      [node.listeners, node.captureListeners].forEach((box) => {
        const list = box[type] || [];
        const at = list.indexOf(fn);
        if (at >= 0) list.splice(at, 1);
      });
    },
    contains(other) { let cur = other; while (cur) { if (cur === node) return true; cur = cur.parentNode; } return false; },
    closest(sel) {
      let cur = node;
      while (cur) {
        if (matches(cur, sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    },
    querySelector(sel) { return node.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
      const out = [];
      const walk = (n) => {
        for (const c of n.children) {
          if (matches(c, sel)) out.push(c);
          walk(c);
        }
      };
      walk(node);
      return out;
    },
    // 按列换行摆格子：colsOf 靠 top 判断列数，单行的话这个测试就白做了
    getBoundingClientRect() {
      const at = grid ? grid.children.indexOf(node) : 0;
      const col = ((at % COLS) + COLS) % COLS;
      const row = Math.floor(at / COLS);
      const left = col * CELL;
      const top = row * CELL;
      return { left, top, width: SIZE, height: SIZE, right: left + SIZE, bottom: top + SIZE };
    },
    focus() { doc.activeElement = node; },
    scrollIntoView() {},
    click() { node.clicked += 1; fire(node, 'click'); },
  };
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

let doc;
const ids = {};
function reg(id, tag) {
  const n = makeEl(tag);
  ids[id] = n;
  return n;
}

const grid = reg('apps', 'section');
reg('app-pop', 'div'); reg('app-name', 'input'); reg('app-url', 'input');
reg('app-save', 'button'); reg('app-cancel', 'button');
reg('app-remove', 'button'); reg('app-hint', 'span');
/* apps.js 编辑器升了级（预览/模式切换/文字图标/底色），boot 会给这些元素绑事件；
   缺一个就 null.addEventListener，整段 keynav 探针连初始化都过不去。 */
reg('app-preview', 'div'); reg('app-mode', 'div');
reg('app-text', 'input'); reg('app-bg', 'input'); reg('app-icon', 'input');
reg('app-text-row', 'label'); reg('app-icon-row', 'label');
ids['app-pop'].hidden = true;

/* 可控定时器：二次确认的 1.8 秒窗口不许一按就过，得手动放行 */
const timers = [];
function fakeSetTimeout(fn) { timers.push(fn); return timers.length; }
function fakeClearTimeout(id) { if (id) timers[id - 1] = null; }
function runTimers() { timers.forEach((fn) => fn && fn()); }

const docListeners = {};
doc = {
  readyState: 'complete', activeElement: null, hidden: false,
  body: makeEl('body'), documentElement: makeEl('html'),
  createElement: (t) => makeEl(t, grid),
  getElementById: (id) => ids[id] || null,
  addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
  removeEventListener(type, fn) {
    const list = docListeners[type] || [];
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  },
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
    target, button: 0,
    defaultPrevented: false, stopped: false,
    preventDefault() { event.defaultPrevented = true; },
    stopPropagation() { event.stopped = true; },
  }, ev || {});
  const path = [];
  for (let cur = target; cur; cur = cur.parentNode) path.push(cur);
  path.reverse().forEach((n) => (n.captureListeners[type] || []).forEach((fn) => fn(event)));
  for (const n of path) {
    if (event.stopped) break;
    (n.listeners[type] || []).forEach((fn) => fn(event));
  }
  return event;
}

/* ---------------- 假 fetch ---------------- */
const APPS = [
  { id: 'a1', name: '哔哩哔哩', url: 'https://www.bilibili.com/' },
  { id: 'a2', name: 'GitHub', url: 'https://github.com/' },
  { id: 'a3', name: 'MDN', url: 'https://developer.mozilla.org/' },
  { id: 'a4', name: '菜谱', url: 'https://cook.example.com/' },
];
const calls = [];
function fakeFetch(url, opts) {
  const name = String(url).replace('/api/', '');
  const body = JSON.parse((opts && opts.body) || '{}');
  calls.push([name, body]);
  if (name === 'startpage_get') {
    return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: { apps: APPS, bookmarks: [] } }) });
  }
  return Promise.resolve({ json: () => Promise.resolve({ ok: true, data: { apps: body.patch.apps } }) });
}

class FakeImage {
  constructor() { this.src = ''; this.alt = ''; this.onload = null; }
}

const winListeners = {};
const win = {
  DGStart: {},
  document: doc,
  fetch: fakeFetch,
  Image: FakeImage,
  URL: URL,
  location: { href: 'http://127.0.0.1:8765/start.html' },
  // 窗口级监听要能收到：keynav 用 window 的 blur 收高亮，noop 版本测不出来
  addEventListener(type, fn) { (winListeners[type] = winListeners[type] || []).push(fn); },
  removeEventListener(type, fn) {
    const list = winListeners[type] || [];
    const at = list.indexOf(fn);
    if (at >= 0) list.splice(at, 1);
  },
  setTimeout: fakeSetTimeout,
  clearTimeout: fakeClearTimeout,
};
win.window = win;
const fireWin = (type) => (winListeners[type] || []).forEach((fn) => fn({ type }));

function load(src) {
  const code = fs.readFileSync(path.join(ROOT, 'web', src), 'utf8');
  new Function('window', 'document', 'location', 'fetch', 'Image', 'URL', 'console', 'setTimeout', 'clearTimeout', code)(
    win, doc, win.location, win.fetch, FakeImage, URL, console, fakeSetTimeout, fakeClearTimeout);
}
/* appcard.js 与 core.js 一样是 apps.js 的硬依赖（卡片 DOM 工厂已从 apps.js 拆出）；
   缺了它 render 里 appCard.card 抛错、被 boot 的 catch 吞掉，表现为一张卡都画不出。 */
['js/start/core.js', 'js/start/appcard.js', 'js/start/keynav.js', 'js/start/apps.js'].forEach(load);

/* ---------------- 断言 ---------------- */
let pass = 0;
let fail = 0;
function check(name, ok, detail) {
  if (ok) { pass += 1; console.log(`[PASS] ${name}`); }
  else { fail += 1; console.log(`[FAIL] ${name} ${detail || ''}`); }
}
const cls = (n) => (n.className || '').split(/\s+/);
const cards = () => grid.children.filter((c) => cls(c).includes('app') && !cls(c).includes('app-add'));
const cardIds = () => cards().map((c) => c.dataset.id);
const saves = () => calls.filter((c) => c[0] === 'startpage_set');
const flush = () => new Promise((r) => setImmediate(r));
const onNav = () => cards().map((c, i) => (cls(c).includes('nav-on') ? i : -1)).filter((i) => i >= 0);
// 真实浏览器里 keydown 的 target 就是焦点元素；靶子给错会测出「Enter 打偏」的假阳性
const key = (k, target, extra) => doc.dispatch('keydown', Object.assign({
  key: k, target: target || doc.activeElement || doc.body }, extra || {}));

(async function run() {
  await flush();
  await flush();

  check('画出 4 张卡片 + 末尾「+」', cards().length === 4, cardIds().join(','));
  check('布局是 3 列（4 张 → 第二行 1 张）',
    cards()[3].getBoundingClientRect().top > cards()[0].getBoundingClientRect().top);

  /* ---- 首次按键：落第一格，焦点跟过去 ---- */
  let ev = key('ArrowRight');
  check('首次按方向键不报错、也不吃事件以外的东西', ev.defaultPrevented === true);
  check('首次按键落在第一格', onNav().join(',') === '0', onNav().join(','));
  check('光标把焦点一起带过去（否则 Enter 会打偏）', doc.activeElement === cards()[0]);

  /* ---- 网格内移动 ---- */
  key('ArrowRight');
  check('→ 到第二格', onNav().join(',') === '1', onNav().join(','));
  key('ArrowRight');
  key('ArrowRight');
  check('→ 越过行尾继续走到第二行第一格', onNav().join(',') === '3', onNav().join(','));
  key('ArrowRight');
  check('→ 在最后一格钳住', onNav().join(',') === '3', onNav().join(','));
  key('ArrowUp');
  check('↑ 跨一行（3 → 0）', onNav().join(',') === '0', onNav().join(','));
  key('ArrowDown');
  check('↓ 跨一行（0 → 3）', onNav().join(',') === '3', onNav().join(','));

  /* ---- Enter ---- */
  cards().forEach((c) => { c.clicked = 0; });
  ev = key('Enter');
  check('Enter 打开当前高亮那张', cards()[3].clicked === 1 && ev.defaultPrevented === true,
    `clicked=${cards().map((c) => c.clicked).join(',')}`);

  // 焦点被 Tab / 鼠标挪到别的卡片上时，Enter 认焦点，不认旧光标
  cards()[1].focus();
  ev = key('Enter');
  check('Enter 认「焦点所在」，不认旧光标', cards()[1].clicked === 1 && cards()[3].clicked === 1,
    `clicked=${cards().map((c) => c.clicked).join(',')}`);

  /* ---- 输入框里不接管 ---- */
  const before = onNav().join(',');
  ev = key('ArrowDown', ids['app-name']);
  check('焦点在输入框时方向键不接管', onNav().join(',') === before && ev.defaultPrevented === false,
    `${before} -> ${onNav().join(',')}`);

  /* ---- 编辑器开着不接管 ---- */
  ids['app-pop'].hidden = false;
  ev = key('ArrowRight', doc.body);
  check('编辑器弹层开着时不接管', onNav().join(',') === before && ev.defaultPrevented === false,
    `${before} -> ${onNav().join(',')}`);
  ids['app-pop'].hidden = true;

  /* ---- Delete：两次确认 ---- */
  key('ArrowRight');                        // 光标从 1 走到 2
  const target = cards()[2].dataset.id;
  calls.length = 0;
  key('Delete');
  check('第一次 Delete 只上红框', cls(cards()[2]).includes('nav-ask'), cards()[2].className);
  check('第一次 Delete 不写数据', saves().length === 0, `got ${saves().length}`);

  key('Delete');
  await flush();
  check('窗口内第二次 Delete 真删', saves().length === 1, `got ${saves().length}`);
  check('删的正是光标那一张（' + target + '）',
    JSON.stringify((saves()[0][1].patch.apps || []).map((a) => a.id)) === '["a1","a2","a4"]',
    JSON.stringify(saves()[0][1].patch.apps));
  check('删完只剩 3 张', cards().length === 3, cardIds().join(','));
  // 口径变了：删完不再把光标甩回第一格，而是留在原格（这时是后一张 a4）。
  // 连删几条的键盘用户不用每次重新按十几下 ↓。
  const afterDel = onNav();
  check('删完光标留在原格（现在是 a4）',
    afterDel.length === 1 && cardIds()[afterDel[0]] === 'a4',
    `nav=${afterDel.join(',')} ids=${cardIds().join(',')}`);

  /* ---- 超时作废 ---- */
  key('ArrowRight');
  calls.length = 0;
  key('Delete');
  const armedAt = onNav()[0];
  check('重新按 Delete 又能上红框', cards()[armedAt] && cls(cards()[armedAt]).includes('nav-ask'));
  runTimers();                              // 放过 1.8 秒
  check('超时后红框自己消失', !cls(cards()[armedAt]).includes('nav-ask'), cards()[armedAt].className);
  key('Delete');
  check('超时后再按只是重新起算，不删', saves().length === 0, `got ${saves().length}`);

  /* ---- 高亮不许粘住：鼠标 / 焦点 / 窗口 / 打开，四个口子都得能收 ----
     旧行为只有 Esc 与调用方重画会清 `.nav-on`，于是「按过一次方向键」之后
     那圈框点哪都不走，最后只能拖一下卡片（松手会重画）才消失。 */
  const relight = () => { cards()[0].focus(); key('ArrowRight'); };

  relight();
  check('高亮前置：点亮第二张', onNav().length === 1 && cardIds()[onNav()[0]] === 'a2',
    `nav=${onNav().join(',')} ids=${cardIds().join(',')}`);

  doc.dispatch('pointerdown', { target: doc.body });
  check('鼠标按下空白处就收掉高亮', onNav().length === 0, onNav().join(','));

  relight();
  fire(cards()[1], 'focusout', { relatedTarget: ids['app-name'] });
  check('焦点离开列表就收掉高亮', onNav().length === 0, onNav().join(','));

  relight();
  fire(cards()[1], 'focusout', { relatedTarget: cards()[2] });
  check('焦点在列表内部换一张不收（roving focus 每步都会 focusout）',
    onNav().length === 1, onNav().join(','));

  relight();
  fire(cards()[1], 'focusout', { relatedTarget: null });
  check('焦点丢给系统（relatedTarget 为空）也收', onNav().length === 0, onNav().join(','));

  relight();
  fireWin('blur');
  check('窗口失焦就收掉高亮', onNav().length === 0, onNav().join(','));

  relight();
  doc.hidden = true;
  doc.dispatch('visibilitychange');
  check('页面被隐藏时也收（宿主收起浮层不一定发 blur）', onNav().length === 0, onNav().join(','));
  doc.hidden = false;

  relight();
  cards().forEach((c) => { c.clicked = 0; });
  key('Enter');
  check('回车打开后不留高亮', onNav().length === 0 && cards()[1].clicked === 1,
    `nav=${onNav().join(',')} clicked=${cards().map((c) => c.clicked).join(',')}`);

  relight();
  key('Escape');
  check('Esc 这个原有口子不许回退', onNav().length === 0, onNav().join(','));

  /* ---- 带修饰键的不是移光标：Alt+← 在内置浏览器里是「返回」，不许点亮隔壁卡片 ---- */
  relight();
  ev = key('ArrowLeft', null, { altKey: true });
  check('Alt+← 不接管（不点亮、不吃事件）',
    onNav().join(',') === '1' && ev.defaultPrevented === false,
    `nav=${onNav().join(',')} prevented=${ev.defaultPrevented}`);
  ev = key('ArrowRight', null, { ctrlKey: true });
  check('Ctrl+→ 也不接管', onNav().join(',') === '1' && ev.defaultPrevented === false,
    `nav=${onNav().join(',')} prevented=${ev.defaultPrevented}`);

  /* ---- 单列（收藏那种）不抢 ←→ ---- */
  const nav = win.DGStart.keynav;
  check('单列时 ←→ 判定为不归自己管', nav.moveIndex(1, 'ArrowRight', 1, 5) === -1);

  console.log(`\n${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
})();
